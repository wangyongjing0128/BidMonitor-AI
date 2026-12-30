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


    def test_iscc_help_probe_checks_content_not_blind_exit_code_and_preserves_real_gates(self):
        workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
        steps = workflow["jobs"]["installer"]["steps"]
        resolve = next(step for step in steps if step.get("id") == "inno_setup")
        command = resolve["run"]

        self.assertIn("$helpExitCode = $LASTEXITCODE", command)
        self.assertIn("$helpText = $help | Out-String", command)
        self.assertIn('(?i)Inno Setup', command)
        self.assertIn('(?i)(usage|命令行|options)', command)
        self.assertIn("if (-not $helpContentValid)", command)
        self.assertIn("help_exit_code = $helpExitCode", command)
        self.assertIn("help_content_validated = $helpContentValid", command)
        self.assertIn("raw output omitted", command)
        self.assertNotIn("help_first_line", command)
        self.assertNotIn("$help | Select-Object -First 8 | Write-Host", command)
        self.assertNotIn('throw "Selected ISCC.exe did not accept the public help command', command)

        for step_id in ("installer_build", "installer_acceptance"):
            step = next(item for item in steps if item.get("id") == step_id)
            self.assertIsNone(step.get("if"))
            self.assertIsNot(True, step.get("continue-on-error"))
        self.assertIn("installer_package.py build", next(
            item for item in steps if item.get("id") == "installer_build")["run"])
        self.assertIn("check_installer.py", next(
            item for item in steps if item.get("id") == "installer_acceptance")["run"])


    def test_program_files_precedes_path_shim_and_help_probe_disables_native_stop(self):
        workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
        steps = workflow["jobs"]["installer"]["steps"]
        command = next(step for step in steps if step.get("id") == "inno_setup")["run"]

        program_files = command.index('Join-Path ${env:ProgramFiles(x86)} "Inno Setup 6\\ISCC.exe"')
        path_shim = command.index("Get-Command ISCC.exe")
        self.assertLess(program_files, path_shim)

        preference = "$PSNativeCommandUseErrorActionPreference = $false"
        self.assertIn(preference, command)
        preference_index = command.index(preference)
        self.assertLess(preference_index, command.index("$help = @(& $compiler /? 2>&1)"))
        self.assertLess(command.index("$help = @(& $compiler /? 2>&1)"), command.index("$helpExitCode = $LASTEXITCODE"))
        self.assertIn("$previousNativePreference = $PSNativeCommandUseErrorActionPreference", command)
        self.assertIn("$PSNativeCommandUseErrorActionPreference = $previousNativePreference", command)


if __name__ == "__main__":
    unittest.main()
