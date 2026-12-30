import unittest
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[3]
WORKFLOW = ROOT / ".github" / "workflows" / "desktop-windows-release.yml"
UI_WORKFLOW = ROOT / ".github" / "workflows" / "desktop-windows-ui.yml"


class DesktopReleaseWorkflowTest(unittest.TestCase):
    def setUp(self):
        self.text = WORKFLOW.read_text(encoding="utf-8")
        self.workflow = yaml.safe_load(self.text)
        self.triggers = self.workflow.get("on", self.workflow.get(True))

    def test_only_explicit_rc_and_stable_tags_trigger_the_release_pipeline(self):
        from apps.desktop.bidmonitor_desktop import version as version_module

        self.assertEqual(["push"], list(self.triggers))
        self.assertEqual({"v1.8.0", "v1.8.0-rc.*"}, set(self.triggers["push"]["tags"]))
        self.assertIn(f"v{version_module.VERSION}", self.triggers["push"]["tags"],
                      "version.py VERSION 变更时必须同步发布工作流标签过滤器")
        self.assertIn(f"v{version_module.VERSION}-rc.*", self.triggers["push"]["tags"])
        self.assertNotIn("branches", self.triggers["push"])
        self.assertNotIn("pull_request", self.triggers)
        self.assertNotIn("workflow_dispatch", self.triggers)
        for other in ROOT.joinpath(".github/workflows").glob("desktop-windows-*.yml"):
            if other == WORKFLOW:
                continue
            self.assertNotIn("gh release create", other.read_text(encoding="utf-8").lower())

    def test_build_records_the_real_os_and_requires_native_package_acceptance(self):
        build = self.workflow["jobs"]["build"]
        self.assertEqual("windows-latest", build["runs-on"])
        self.assertEqual("read", build["permissions"]["contents"])
        steps = build["steps"]
        commands = "\n".join(str(step.get("run", "")) for step in steps)
        for contract in (
                "Get-CimInstance Win32_OperatingSystem", "build-environment.json",
                "release.py plan", "--release-tag $env:GITHUB_REF_NAME",
                "python -m unittest discover -s apps/desktop/tests -v",
                "build_portable.py", "installer_package.py build", "check_portable.py",
                "check_installer.py", "--previous-version 1.7.9-dev",
                "release.py finalize", "release.py verify", "SHA256SUMS.txt",
        ):
            self.assertIn(contract, commands)
        for step in steps:
            if any(token in str(step.get("run", "")) for token in (
                    "release.py plan", "unittest discover", "build_portable.py",
                    "installer_package.py build", "check_portable.py", "check_installer.py",
                    "release.py finalize", "release.py verify",
            )):
                self.assertIsNot(True, step.get("continue-on-error"))
        uploads = "\n".join(
            str(step.get("with", {}).get("path", "")) for step in steps
            if "upload-artifact" in str(step.get("uses", ""))
        )
        self.assertIn("dist/release/*", uploads)
        self.assertIn("build-environment.json", uploads)
        self.assertIn("live-public-source.json", uploads)
        self.assertNotIn("release-previous", uploads)
        self.assertNotIn("*.log", uploads)
        self.assertIn("standard-user-install.log", uploads)
        for log_name in (
                "01-fresh-install.log", "02-upgrade.log", "03-failed-upgrade.log",
                "04-reinstall.log", "05-old-version-install.log", "06-cross-version-upgrade.log"):
            self.assertIn(f"dist/release-evidence/{log_name}", uploads)
        delivery_upload = next(
            step for step in steps
            if step.get("name") == "Upload the complete verified delivery without previous-version or runtime data"
        )
        self.assertEqual("dist/release/*", delivery_upload["with"]["path"])

    def test_release_runs_required_live_public_source_acceptance_without_softening_failures(self):
        build = self.workflow["jobs"]["build"]
        live_steps = [
            step for step in build["steps"]
            if "--mode live" in str(step.get("run", ""))
        ]
        self.assertEqual(1, len(live_steps))
        live = live_steps[0]
        self.assertIsNot(True, live.get("continue-on-error"))
        self.assertNotIn("if", live)
        for token in ("check_portable.py", "--require-windows-gui", "--source-url", "--keyword",
                      "--source-name", "标签发布实时验收", "--evidence-dir"):
            self.assertIn(token, live["run"])
        self.assertNotIn("workflow_dispatch 显式验收", live["run"])

    def test_all_python_steps_in_release_build_have_explicit_exit_code_guards(self):
        build = self.workflow["jobs"]["build"]
        python_steps = [
            step for step in build["steps"]
            if "python " in str(step.get("run", ""))
        ]
        self.assertGreaterEqual(len(python_steps), 8)
        for step in python_steps:
            self.assertEqual("pwsh", step.get("shell"), step.get("name"))
            self.assertIn("if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }", step["run"], step.get("name"))

    def test_release_sha256sum_loop_uses_match_branch_for_matches(self):
        finalize = next(
            step for step in self.workflow["jobs"]["build"]["steps"]
            if step.get("id") == "finalize"
        )
        self.assertIn("if ($line -match ", finalize["run"])
        self.assertNotIn("-notmatch", finalize["run"])
        self.assertIn("else", finalize["run"])

    def test_release_waits_for_real_ui_and_reverifies_the_exact_delivery_before_create(self):
        ui = self.workflow["jobs"]["ui"]
        self.assertEqual("./.github/workflows/desktop-windows-ui.yml", ui["uses"])
        self.assertEqual("both", ui["with"]["scale"])
        self.assertFalse(ui["with"]["self_hosted"])
        publish = self.workflow["jobs"]["publish"]
        self.assertEqual({"build", "ui"}, set(publish["needs"]))
        self.assertEqual("write", publish["permissions"]["contents"])
        self.assertEqual("read", publish["permissions"]["actions"])
        self.assertNotIn("always()", str(publish.get("if", "")))
        self.assertIn("github.ref_type == 'tag'", publish["if"])
        commands = "\n".join(str(step.get("run", "")) for step in publish["steps"])
        self.assertIn("gh run download", commands)
        self.assertLess(commands.index("release.py verify"), commands.index("gh release create"))
        self.assertIn("$GITHUB_SHA", commands)
        self.assertIn("$GITHUB_REF_NAME", commands)
        self.assertIn("--prerelease", commands)
        self.assertIn("--notes-file", commands)
        self.assertIn("--verify-tag", commands)
        for step in publish["steps"]:
            self.assertIsNone(step.get("continue-on-error"))

        ui_text = UI_WORKFLOW.read_text(encoding="utf-8")
        ui_workflow = yaml.safe_load(ui_text)
        ui_triggers = ui_workflow.get("on", ui_workflow.get(True))
        self.assertIn("workflow_call", ui_triggers)
        self.assertIn("tags-ignore", ui_triggers["push"])
        self.assertIn("*", ui_triggers["push"]["tags-ignore"])
        self.assertIn("**", ui_triggers["push"]["branches"])
        self.assertEqual("both", ui_triggers["workflow_call"]["inputs"]["scale"]["default"])
        gui = ui_workflow["jobs"]["gui-smoke"]
        self.assertIn("[100, 150]", gui["strategy"]["matrix"]["scale"])
        smoke = "\n".join(str(step.get("run", "")) for step in gui["steps"])
        self.assertNotIn("--functional-only", smoke)

    def test_windows_release_steps_declare_explicit_powershell_shell(self):
        build = self.workflow["jobs"]["build"]
        for step in build["steps"]:
            if any(token in str(step.get("run", "")) for token in (
                    "release.py plan", "unittest discover", "build_portable.py",
                    "installer_package.py build", "check_portable.py", "check_installer.py",
                    "release.py finalize",
            )):
                self.assertEqual("pwsh", step.get("shell"), step.get("name"))

    def test_reusable_ui_workflow_honours_scale_and_dpi_inputs_for_workflow_call(self):
        ui_workflow = yaml.safe_load(UI_WORKFLOW.read_text(encoding="utf-8"))
        inputs = ui_workflow.get("on", ui_workflow.get(True))["workflow_call"]["inputs"]
        self.assertEqual("both", inputs["scale"]["default"])
        self.assertTrue(inputs["write_dpi_registry"]["default"])
        gui = ui_workflow["jobs"]["gui-smoke"]
        self.assertIn("inputs.self_hosted", gui["runs-on"])
        matrix_scale = gui["strategy"]["matrix"]["scale"]
        self.assertIn("inputs.scale == '100'", matrix_scale)
        self.assertIn("inputs.scale == '150'", matrix_scale)
        self.assertNotIn("github.event_name == 'workflow_dispatch' && inputs.scale", matrix_scale)
        checkout = next(step for step in gui["steps"] if str(step.get("uses", "")).startswith("actions/checkout@"))
        self.assertNotIn("ref", checkout.get("with", {}))
        dpi_step = next(
            step for step in gui["steps"]
            if "WRITE_DPI_REGISTRY" in str(step.get("env", {}))
        )
        self.assertEqual("${{ inputs.write_dpi_registry }}", dpi_step["env"]["WRITE_DPI_REGISTRY"])
        self.assertIn('$env:WRITE_DPI_REGISTRY -ne "false"', dpi_step["run"])
        self.assertNotIn('github.event_name !=', dpi_step["run"])


if __name__ == "__main__":
    unittest.main()
