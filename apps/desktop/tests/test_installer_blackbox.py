import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "packaging" / "check_installer.py"


@unittest.skipIf(os.name == "nt", "Windows 只运行真实安装器/应用黑盒，不执行非 Windows 守卫夹具")
class InstallerBlackboxCommandTest(unittest.TestCase):
    def test_public_blackbox_command_never_substitutes_python_on_non_windows(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            evidence = root / "evidence"
            completed = subprocess.run(
                [
                    sys.executable, "-P", str(SCRIPT),
                    "--installer", root / "not-an-installer.exe",
                    "--evidence-dir", evidence,
                ], capture_output=True, text=True, encoding="utf-8", timeout=20,
            )

            self.assertNotEqual(0, completed.returncode)
            self.assertIn("真实 Windows", completed.stderr)
            result = json.loads((evidence / "installer-blackbox.json").read_text(encoding="utf-8"))
            self.assertEqual("not_run_non_windows", result["windows_acceptance"])
            self.assertEqual("not_passed", result["full_issue_14_acceptance"])
            self.assertEqual([], result["processes"])
            self.assertFalse(result["real_native_installer_and_application"])
            self.assertFalse(result["python_simulated_installer_or_application"])


if __name__ == "__main__":
    unittest.main()
