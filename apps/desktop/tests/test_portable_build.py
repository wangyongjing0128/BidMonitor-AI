import json
import modulefinder
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "packaging" / "build_portable.py"
COMMIT = "0123456789abcdef0123456789abcdef01234567"
ENTRY = SCRIPT.with_name("portable_entry.py")
ROOT = SCRIPT.parents[3]


class PortableBuildCommandTest(unittest.TestCase):
    def test_entry_import_graph_includes_credential_modules(self):
        finder = modulefinder.ModuleFinder(path=[str(ROOT)] + sys.path)
        finder.run_script(str(ENTRY))

        self.assertIn("apps.desktop.bidmonitor_desktop.credentials", finder.modules)
        self.assertIn("apps.desktop.bidmonitor_desktop.redaction", finder.modules)

    def test_public_build_command_invokes_onedir_and_packages_its_output(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            fake_module = root / "fake" / "PyInstaller"
            fake_module.mkdir(parents=True)
            (fake_module / "__init__.py").write_text("", encoding="utf-8")
            (fake_module / "__main__.py").write_text(
                "import json, os, sys\n"
                "from pathlib import Path\n"
                "args = sys.argv[1:]\n"
                "value = lambda name: args[args.index(name) + 1]\n"
                "Path(os.environ['FAKE_PYINSTALLER_RECORD']).write_text(json.dumps(args))\n"
                "target = Path(value('--distpath')) / value('--name')\n"
                "(target / '_internal').mkdir(parents=True)\n"
                "(target / 'BidMonitorDesktop.exe').write_bytes(b'fake exe')\n"
                "(target / '_internal' / 'python312.dll').write_bytes(b'fake runtime')\n",
                encoding="utf-8",
            )
            record = root / "pyinstaller-args.json"
            environment = os.environ.copy()
            environment["PYTHONPATH"] = str(fake_module.parent)
            environment["FAKE_PYINSTALLER_RECORD"] = str(record)
            environment.update({"PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"})
            output = root / "delivery"

            completed = subprocess.run(
                [
                    sys.executable, "-P", str(SCRIPT),
                    "--output-dir", output, "--work-dir", root / "work",
                    "--commit", COMMIT, "--run-id", "12345", "--run-attempt", "1",
                    "--source-date-epoch", "1767000000",
                ],
                capture_output=True, text=True, encoding="utf-8", timeout=20, env=environment,
            )

            self.assertEqual(0, completed.returncode, completed.stderr)
            arguments = json.loads(record.read_text(encoding="utf-8"))
            self.assertIn("--onedir", arguments)
            self.assertNotIn("--onefile", arguments)
            self.assertIn("apps.desktop.tests", arguments)
            self.assertEqual(SCRIPT.with_name("portable_entry.py"), Path(arguments[-1]))
            archive = output / (
                "BidMonitorDesktop-1.8.0-dev.0123456789ab-windows-x64.zip"
            )
            self.assertTrue(archive.is_file())
            self.assertTrue(Path(str(archive) + ".sha256").is_file())


if __name__ == "__main__":
    unittest.main()
