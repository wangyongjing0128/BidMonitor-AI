import unittest
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[3]
WORKFLOW = ROOT / ".github" / "workflows" / "desktop-windows-installer.yml"


class InstallerWorkflowTest(unittest.TestCase):
    def test_real_windows_inno_build_and_native_blackbox_are_required_without_release(self):
        text = WORKFLOW.read_text(encoding="utf-8")
        workflow = yaml.safe_load(text)
        triggers = workflow.get("on", workflow.get(True))
        job = workflow["jobs"]["installer"]

        self.assertEqual("windows-latest", job["runs-on"])
        self.assertEqual("read", workflow["permissions"]["contents"])
        self.assertIn("issue/14-per-user-installer", triggers["push"]["branches"])
        self.assertIn("pull_request", triggers)
        self.assertIn("workflow_dispatch", triggers)
        commands = "\n".join(str(step.get("run", "")) for step in job["steps"])
        self.assertIn("python -m unittest discover -s apps/desktop/tests -v", commands)
        self.assertIn("choco install innosetup", commands)
        self.assertIn("apps/desktop/packaging/build_portable.py", commands)
        self.assertIn("apps/desktop/packaging/installer_package.py", commands)
        self.assertIn("apps/desktop/packaging/check_installer.py", commands)
        self.assertNotIn("build_installer_fake", commands)
        self.assertNotIn("gh release", text.lower())
        self.assertNotIn("softprops/", text.lower())
        self.assertNotIn("create-release", text.lower())
        self.assertNotIn("release", triggers)
        required = [
            step for step in job["steps"]
            if any(token in str(step.get("run", "")) for token in (
                "unittest discover", "build_portable.py", "installer_package.py build",
                "check_installer.py",
            ))
        ]
        self.assertGreaterEqual(len(required), 4)
        self.assertTrue(all(step.get("continue-on-error") is not True for step in required))
        uploads = [step for step in job["steps"] if "upload-artifact" in str(step.get("uses", ""))]
        upload_text = "\n".join(str(step.get("with", {}).get("path", "")) for step in uploads)
        self.assertIn("dist/issue-14/delivery/*.exe", upload_text)
        self.assertIn("dist/issue-14/delivery/*.exe.sha256", upload_text)
        self.assertIn("dist/issue-14/delivery/*.exe.manifest.json", upload_text)
        self.assertIn("installer-blackbox.json", upload_text)
        self.assertNotIn("apps/desktop", upload_text)


    def test_existing_newer_inno_is_selected_before_fixed_fallback_and_version_is_recorded(self):
        workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
        steps = workflow["jobs"]["installer"]["steps"]
        resolve = next(
            step for step in steps
            if step.get("name") == "Resolve existing Inno Setup or install only when absent"
        )
        compile_step = next(
            step for step in steps if "installer_package.py build" in str(step.get("run", ""))
        )
        command = resolve["run"]

        self.assertLess(steps.index(resolve), steps.index(compile_step))
        self.assertIn("Get-Command ISCC.exe", command)
        self.assertIn('Join-Path ${env:ProgramFiles(x86)} "Inno Setup 6\\ISCC.exe"', command)
        self.assertIn('Join-Path $env:ProgramFiles "Inno Setup 6\\ISCC.exe"', command)
        self.assertIn("VersionInfo.FileVersion", command)
        self.assertRegex(
            command,
            r"(?s)if \(\$null -eq \$compiler\).*?choco install innosetup --version=6\.4\.3",
        )
        self.assertIn("Add-Content -Path $env:GITHUB_ENV", command)
        self.assertIn("ISCC_PATH", command)
        self.assertIn("ISCC_VERSION", command)
        self.assertIn("inno-compiler.json", command)
        self.assertIn("GITHUB_STEP_SUMMARY", command)
        self.assertNotIn("6.7.1", command)
        self.assertIn("--iscc $env:ISCC_PATH", compile_step["run"])
        self.assertNotIn('--iscc "C:\\Program Files', compile_step["run"])
        uploads = "\n".join(
            str(step.get("with", {}).get("path", "")) for step in steps
            if "upload-artifact" in str(step.get("uses", ""))
        )
        self.assertIn("dist/issue-14/evidence/inno-compiler.json", uploads)


    def test_compiler_metadata_probe_has_no_help_command_and_preserves_real_gates(self):
        workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
        steps = workflow["jobs"]["installer"]["steps"]
        command = next(step for step in steps if step.get("id") == "inno_setup")["run"]

        self.assertIn("Test-Path -LiteralPath", command)
        self.assertIn("VersionInfo.FileVersion", command)
        for forbidden in (
                "/?", "$help", "$helpExitCode", "PSNativeCommandUseErrorActionPreference",
                "help_exit_code", "help_content_validated", "help_output_summary"):
            self.assertNotIn(forbidden, command)

        for step_id in ("installer_build", "installer_acceptance"):
            step = next(item for item in steps if item.get("id") == step_id)
            self.assertIsNone(step.get("if"))
            self.assertIsNot(True, step.get("continue-on-error"))
        self.assertIn("installer_package.py build", next(
            item for item in steps if item.get("id") == "installer_build")["run"])
        self.assertIn("check_installer.py", next(
            item for item in steps if item.get("id") == "installer_acceptance")["run"])


    def test_program_files_precedes_path_shim_without_a_native_help_probe(self):
        workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
        steps = workflow["jobs"]["installer"]["steps"]
        command = next(step for step in steps if step.get("id") == "inno_setup")["run"]

        program_files = command.index('Join-Path ${env:ProgramFiles(x86)} "Inno Setup 6\\ISCC.exe"')
        path_shim = command.index("Get-Command ISCC.exe")
        self.assertLess(program_files, path_shim)
        self.assertNotIn("/?", command)


    def test_standard_user_uses_real_credentials_without_recording_password_and_cleans_owned_data(self):
        script = (ROOT / "apps/desktop/packaging/standard_user_acceptance.ps1").read_text(encoding="utf-8")
        for required in (
                "New-LocalUser", "Start-Process", "-Credential $credential", "-LoadUserProfile",
                "RandomNumberGenerator", "IsInRole", "--data-paths", "--build-info",
                "Remove-LocalUser", "Win32_UserProfile", "password_recorded = $false"):
            self.assertIn(required, script)
        self.assertNotIn("Write-Host $plainPassword", script)
        self.assertNotIn("Write-Host $securePassword", script)
        self.assertNotIn("ConvertTo-Json", script.split("$credential =", 1)[0])


    def test_ci_builds_real_previous_installer_and_collects_standard_user_evidence(self):
        workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
        steps = workflow["jobs"]["installer"]["steps"]
        previous = next(step for step in steps if step.get("id") == "previous_installer_build")
        acceptance = next(step for step in steps if step.get("id") == "installer_acceptance")

        self.assertIn("--base-version 1.7.9", previous["run"])
        self.assertIn("build/issue-14-previous", previous["run"])
        self.assertIn("dist/issue-14/previous-delivery", previous["run"])
        self.assertIn("installer_package.py build", previous["run"])
        self.assertIn("--previous-installer", acceptance["run"])
        self.assertIn("--previous-version 1.7.9-dev", acceptance["run"])
        upload = next(
            step for step in steps
            if step.get("name") == "Upload native black-box evidence, including actual failures")
        self.assertIn("standard-user.json", upload["with"]["path"])


    def test_standard_user_has_stage_codes_scoped_acl_and_single_cim_enumeration(self):
        script = (ROOT / "apps/desktop/packaging/standard_user_acceptance.ps1").read_text(encoding="utf-8")
        for required in (
                "ProgramData", "/inheritance:r", "profile_resolve", "profile_initialize",
                "installer_read", "program_write", "native_install", "data_paths",
                "failure_stage", "child_error_type", "cleanup_errors"):
            self.assertIn(required, script)
        self.assertEqual(1, script.count("Get-CimInstance Win32_UserProfile"))
        self.assertNotIn("$remainingProfile =", script)
        self.assertNotIn("$state.error = $message", script)


    def test_standard_user_native_install_uses_real_process_exit_and_launch_error_evidence(self):
        script = (ROOT / "apps/desktop/packaging/standard_user_acceptance.ps1").read_text(encoding="utf-8")
        child = script.split("@'", 1)[1].split("'@", 1)[0]

        self.assertIn("Start-Process -FilePath $Installer", child)
        self.assertIn("-Wait -PassThru", child)
        self.assertIn("$installerProcess.ExitCode", child)
        self.assertIn("installer_exit_code", child)
        self.assertIn("launch_error_type", child)
        self.assertIn("install_log_verify", child)
        self.assertNotIn("& $Installer /VERYSILENT", child)
        self.assertIn('"/VERYSILENT"', child)
        self.assertIn('"/SUPPRESSMSGBOXES"', child)
        self.assertIn('"/NORESTART"', child)
        self.assertIn('"/SP-"', child)


    def test_standard_user_data_paths_use_utf8_and_exact_normalized_path_with_evidence(self):
        script = (ROOT / "apps/desktop/packaging/standard_user_acceptance.ps1").read_text(encoding="utf-8")
        child = script.split("@'", 1)[1].split("'@", 1)[0]

        self.assertIn("[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)", child)
        self.assertIn('$env:PYTHONUTF8 = "1"', child)
        self.assertIn('$env:PYTHONIOENCODING = "utf-8"', child)
        self.assertIn("data_paths_exit_code", child)
        self.assertIn("expected_data_home", child)
        self.assertIn("actual_data_home", child)
        self.assertIn("data_paths_output", child)
        self.assertIn("OrdinalIgnoreCase", child)
        self.assertNotIn("$pathText.Contains", child)


if __name__ == "__main__":
    unittest.main()
