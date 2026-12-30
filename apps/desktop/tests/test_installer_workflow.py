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


if __name__ == "__main__":
    unittest.main()
