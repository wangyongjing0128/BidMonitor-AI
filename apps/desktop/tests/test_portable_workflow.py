import unittest
import yaml
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
WORKFLOW = ROOT / ".github" / "workflows" / "desktop-windows-portable.yml"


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


if __name__ == "__main__":
    unittest.main()
