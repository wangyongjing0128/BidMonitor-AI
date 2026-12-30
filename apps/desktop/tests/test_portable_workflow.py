import unittest
import yaml
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
WORKFLOW = ROOT / ".github" / "workflows" / "desktop-windows-portable.yml"
UI_WORKFLOW = ROOT / ".github" / "workflows" / "desktop-windows-ui.yml"


class PortableWorkflowTest(unittest.TestCase):
    def setUp(self):
        self.text = WORKFLOW.read_text(encoding="utf-8")
        self.workflow = yaml.safe_load(self.text)
        self.triggers = self.workflow.get("on", self.workflow.get(True))
        self.job = self.workflow["jobs"]["portable"]

    def test_independent_windows_workflow_has_required_triggers_and_no_release(self):
        self.assertEqual("windows-latest", self.job["runs-on"])
        self.assertEqual("read", self.workflow["permissions"]["contents"])
        self.assertIn("desktop", self.triggers["push"]["branches"])
        self.assertIn("integration/desktop-1.8.0", self.triggers["push"]["branches"])
        self.assertIn("issue/3-windows-portable", self.triggers["push"]["branches"])
        self.assertIn("issue/6-version-update", self.triggers["push"]["branches"])
        self.assertIn("issue/7-credential-manager", self.triggers["push"]["branches"])
        self.assertIn("issue/8-backup-restore", self.triggers["push"]["branches"])
        self.assertIn("issue/9-ai-transparency", self.triggers["push"]["branches"])
        self.assertIn("issue/10-notification-ledger", self.triggers["push"]["branches"])
        self.assertIn("issue/11-ai-review-states", self.triggers["push"]["branches"])
        self.assertIn("issue/13-tray-lifecycle", self.triggers["push"]["branches"])
        self.assertIn("issue/12-channel-evidence", self.triggers["push"]["branches"])
        self.assertIn("pull_request", self.triggers)
        self.assertNotIn("paths", self.triggers["push"])
        self.assertNotIn("paths", self.triggers["pull_request"])
        dispatch = self.triggers["workflow_dispatch"]["inputs"]
        self.assertFalse(dispatch["live_public_source"]["default"])
        self.assertIn("source_url", dispatch)
        self.assertIn("source_keyword", dispatch)
        self.assertNotIn("release", self.triggers)
        lowered = self.text.lower()
        self.assertNotIn("gh release", lowered)
        self.assertNotIn("create-release", lowered)
        self.assertNotIn("upload-release", lowered)
        self.assertNotIn("softprops/", lowered)

    def test_workflow_runs_tests_real_build_and_packed_acceptance_before_success(self):
        steps = self.job["steps"]
        commands = "\n".join(str(step.get("run", "")) for step in steps)
        self.assertIn("python -m unittest discover -s apps/desktop/tests -v", commands)
        self.assertIn("PyInstaller", commands)
        self.assertIn("apps/desktop/packaging/build_portable.py", commands)
        self.assertIn("apps/desktop/packaging/check_portable.py", commands)
        self.assertIn("--mode controlled", commands)
        self.assertIn("--require-windows-gui", commands)
        acceptance_source = (ROOT / "apps/desktop/packaging/check_portable.py").read_text(encoding="utf-8")
        self.assertIn('"--tray-dependencies"', acceptance_source)
        self.assertIn("--mode live", commands)
        self.assertIn("--source-url", commands)
        live_steps = [step for step in steps if "--mode live" in str(step.get("run", ""))]
        self.assertEqual(1, len(live_steps))
        self.assertIn("inputs.live_public_source", live_steps[0]["if"])
        self.assertIn("--require-windows-gui", live_steps[0]["run"])
        required_steps = [
            step for step in steps
            if any(token in str(step.get("run", "")) for token in (
                "unittest discover", "build_portable.py", "check_portable.py",
            ))
        ]
        self.assertGreaterEqual(len(required_steps), 4)
        for step in required_steps:
            self.assertNotEqual(True, step.get("continue-on-error"))
        self.assertIn(".zip", commands)
        self.assertIn(".sha256", commands)
        self.assertIn(".manifest.json", commands)


    def test_desktop_dialogs_run_in_real_windows_both_scales_and_upload_issue9_pngs(self):
        text = UI_WORKFLOW.read_text(encoding="utf-8")
        workflow = yaml.safe_load(text)
        job = workflow["jobs"]["gui-smoke"]
        self.assertIn("[100, 150]", job["strategy"]["matrix"]["scale"])
        smoke = next(
            step for step in job["steps"]
            if step.get("name") == "Run the real Tk UI smoke with isolated adapters"
        )
        self.assertIn("apps.desktop.tests.windows_gui_smoke", smoke["run"])
        self.assertNotIn("--functional-only", smoke["run"])
        upload = next(
            step for step in job["steps"]
            if step.get("name") == "Upload real DPI JSON and PNG evidence"
        )
        self.assertIn("artifacts/issue-9/scale-", upload["with"]["path"])
        self.assertIn("*.png", upload["with"]["path"])
        self.assertIn("*.json", upload["with"]["path"])
        self.assertNotIn("artifacts/issue-5", text)

    def test_ui_workflow_retains_real_isolated_windows_credential_verification(self):
        workflow = yaml.safe_load(UI_WORKFLOW.read_text(encoding="utf-8"))
        steps = workflow["jobs"]["gui-smoke"]["steps"]
        names = [step.get("name") for step in steps]
        self.assertIn("Allocate a unique CI-only credential namespace", names)
        self.assertIn("Verify the isolated current-user Windows Credential Manager Adapter", names)
        self.assertIn("Always delete the unique CI credential item", names)
        commands = "\n".join(str(step.get("run", "")) for step in steps)
        self.assertIn("windows_credential_integration", commands)
        self.assertIn("--cleanup-only", commands)
        self.assertIn("BIDMONITOR_CI_CREDENTIAL_NAMESPACE", commands)

    def test_controlled_upload_requires_tests_and_an_actual_acceptance_attempt(self):
        steps = self.job["steps"]
        tests = next(step for step in steps if step.get("name") == "Run deterministic desktop tests")
        controlled = next(step for step in steps if step.get("name") == (
            "Accept the unpacked exe with an isolated controlled source and GUI restart"))
        upload = next(step for step in steps if step.get("name") == (
            "Upload controlled packaged acceptance evidence, including failures"))

        self.assertEqual("desktop_tests", tests.get("id"))
        self.assertEqual("controlled_acceptance", controlled.get("id"))
        condition = upload.get("if", "")
        self.assertIn("always()", condition)
        self.assertIn("steps.desktop_tests.conclusion == 'success'", condition)
        self.assertIn("steps.controlled_acceptance.outcome != 'skipped'", condition)
        self.assertNotEqual(True, tests.get("continue-on-error"))
        self.assertNotEqual(True, controlled.get("continue-on-error"))

    def test_desktop_workflows_use_utf8_and_ui_upload_does_not_mask_test_failure(self):
        for workflow_path in (WORKFLOW, UI_WORKFLOW):
            with self.subTest(workflow=workflow_path.name):
                workflow = yaml.safe_load(workflow_path.read_text(encoding="utf-8"))
                self.assertEqual("1", workflow["env"]["PYTHONUTF8"])
                self.assertEqual("utf-8", workflow["env"]["PYTHONIOENCODING"])

        ui = yaml.safe_load(UI_WORKFLOW.read_text(encoding="utf-8"))
        steps = ui["jobs"]["gui-smoke"]["steps"]
        test_step = next(step for step in steps if step.get("name") == "Run deterministic desktop Interface tests")
        self.assertEqual("desktop_tests", test_step["id"])
        upload = next(step for step in steps if step.get("name") == "Upload real DPI JSON and PNG evidence")
        self.assertIn("always()", upload["if"])
        self.assertIn("steps.desktop_tests.conclusion == 'success'", upload["if"])
        self.assertEqual("error", upload["with"]["if-no-files-found"])
        commands = "\n".join(str(step.get("run", "")) for step in steps)
        self.assertIn("apps.desktop.tests.windows_lifecycle_smoke", commands)
        self.assertIn("artifacts\\issue-13\\scale-$env:SCALE", commands)
        paths = upload["with"]["path"]
        self.assertIn("artifacts/issue-13/scale-${{ matrix.scale }}/*.json", paths)
        self.assertIn("artifacts/issue-13/scale-${{ matrix.scale }}/*.png", paths)


if __name__ == "__main__":
    unittest.main()
