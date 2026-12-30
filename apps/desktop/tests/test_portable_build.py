import json
import ast
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "packaging" / "build_portable.py"
COMMIT = "0123456789abcdef0123456789abcdef01234567"
ENTRY = SCRIPT.with_name("portable_entry.py")
ROOT = SCRIPT.parents[3]
ENTRY_MODULE = "apps.desktop.packaging.portable_entry"
LAUNCHER_MODULE = "apps.desktop.bidmonitor_desktop.launcher"
APPLICATION_MODULE = "apps.desktop.bidmonitor_desktop.application"
CREDENTIALS_MODULE = "apps.desktop.bidmonitor_desktop.credentials"
REDACTION_MODULE = "apps.desktop.bidmonitor_desktop.redaction"
DATA_PROTECTION_MODULE = "apps.desktop.bidmonitor_desktop.data_protection"


def module_path(module):
    base = ROOT.joinpath(*module.split("."))
    for candidate in (base.with_suffix(".py"), base / "__init__.py"):
        if candidate.is_file():
            return candidate
    return None


def repository_imports(module, path):
    """Parse only repository modules; imported symbols are not assumed to be modules."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    package = module if path.name == "__init__.py" else module.rpartition(".")[0]
    candidates = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            candidates.update(alias.name for alias in node.names)
            continue
        if not isinstance(node, ast.ImportFrom):
            continue
        if node.level:
            parts = package.split(".") if package else []
            drop = node.level - 1
            if drop > len(parts):
                continue
            parts = parts[:len(parts) - drop] if drop else parts
        else:
            parts = []
        if node.module:
            parts.extend(node.module.split("."))
        base = ".".join(parts)
        candidates.add(base)
        for alias in node.names:
            if alias.name != "*":
                candidates.add(".".join(part for part in (base, alias.name) if part))
    return {
        candidate for candidate in candidates
        if ((candidate == "apps.desktop" or candidate.startswith("apps.desktop."))
                and module_path(candidate) is not None)
    }


def repository_import_graph():
    graph = {}
    pending = [ENTRY_MODULE]
    while pending:
        module = pending.pop()
        if module in graph:
            continue
        path = module_path(module)
        if path is None:
            raise AssertionError(f"仓库模块不存在：{module}")
        graph[module] = repository_imports(module, path)
        pending.extend(sorted(graph[module] - graph.keys()))
    return graph


class PortableBuildCommandTest(unittest.TestCase):
    def test_entry_import_graph_includes_credential_modules(self):
        graph = repository_import_graph()

        self.assertIn(LAUNCHER_MODULE, graph[ENTRY_MODULE])
        self.assertIn(APPLICATION_MODULE, graph[LAUNCHER_MODULE])
        self.assertIn(CREDENTIALS_MODULE, graph[APPLICATION_MODULE])
        self.assertIn(REDACTION_MODULE, graph[APPLICATION_MODULE])
        self.assertIn(DATA_PROTECTION_MODULE, graph[APPLICATION_MODULE])
        self.assertTrue(all(
            module == "apps.desktop" or module.startswith("apps.desktop.")
            for module in graph
        ))

    def test_public_build_default_base_version_follows_the_single_version_source(self):
        from apps.desktop.bidmonitor_desktop import version as version_module
        from apps.desktop.packaging import build_portable

        with tempfile.TemporaryDirectory() as directory, \
                patch.object(version_module, "VERSION", "9.8.7"), \
                patch.object(build_portable, "run") as run:
            root = Path(directory)
            status = build_portable.main([
                "--output-dir", str(root / "delivery"), "--work-dir", str(root / "work"),
                "--commit", COMMIT,
            ])

        self.assertEqual(0, status)
        self.assertEqual(2, run.call_count)
        package_command = run.call_args_list[1].args[0]
        self.assertEqual("9.8.7", package_command[package_command.index("--base-version") + 1])

    def test_public_build_subprocess_default_base_version_comes_from_version_py(self):
        import zipfile
        from apps.desktop.bidmonitor_desktop.version import VERSION

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            fake_module = root / "fake" / "PyInstaller"
            fake_module.mkdir(parents=True)
            (fake_module / "__init__.py").write_text("", encoding="utf-8")
            (fake_module / "__main__.py").write_text(
                "import sys\n"
                "from pathlib import Path\n"
                "args = sys.argv[1:]\n"
                "value = lambda name: args[args.index(name) + 1]\n"
                "target = Path(value('--distpath')) / value('--name')\n"
                "(target / '_internal').mkdir(parents=True)\n"
                "(target / 'BidMonitorDesktop.exe').write_bytes(b'fake exe')\n"
                "(target / '_internal' / 'python312.dll').write_bytes(b'fake runtime')\n",
                encoding="utf-8",
            )
            environment = os.environ.copy()
            environment["PYTHONPATH"] = str(fake_module.parent)
            environment.update({"PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"})
            output = root / "delivery"

            completed = subprocess.run(
                [
                    sys.executable, "-P", str(SCRIPT),
                    "--output-dir", output, "--work-dir", root / "work",
                    "--commit", COMMIT, "--source-date-epoch", "1767000000",
                ],
                capture_output=True, text=True, encoding="utf-8", timeout=20, env=environment,
            )

            self.assertEqual(0, completed.returncode, completed.stderr)
            archive = output / f"BidMonitorDesktop-{VERSION}-dev.{COMMIT[:12]}-windows-x64.zip"
            self.assertTrue(archive.is_file())
            with zipfile.ZipFile(archive) as package:
                info = json.loads(package.read("BidMonitorDesktop/BUILD-INFO.json"))
            self.assertEqual(VERSION, info["base_version"])
            self.assertEqual(f"{VERSION}-dev", info["version"])
            self.assertEqual("development", info["release_channel"])
            self.assertIsNone(info["release_tag"])
            self.assertFalse(info["formal_release"])

    def test_public_build_rejects_invalid_release_tag_or_base_version_before_pyinstaller(self):
        from apps.desktop.packaging import build_portable

        for extra in (
                ["--release-tag", "v1.7.9"],
                ["--release-tag", "v1.8.0-rc.0"],
                ["--base-version", "1.7.9", "--release-tag", "v1.8.0"],
                ["--base-version", "not-a-version"]):
            with self.subTest(extra=extra), \
                    tempfile.TemporaryDirectory() as directory, \
                    patch.object(build_portable, "run") as run:
                root = Path(directory)
                status = build_portable.main([
                    "--output-dir", str(root / "delivery"), "--work-dir", str(root / "work"),
                    "--commit", COMMIT, *extra,
                ])
                self.assertEqual(1, status)
                run.assert_not_called()

    def test_public_build_command_invokes_onedir_and_packages_confirmed_stable_output(self):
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
                    "--source-date-epoch", "1767000000", "--release-tag", "v1.8.0",
                ],
                capture_output=True, text=True, encoding="utf-8", timeout=20, env=environment,
            )

            self.assertEqual(0, completed.returncode, completed.stderr)
            arguments = json.loads(record.read_text(encoding="utf-8"))
            self.assertIn("--onedir", arguments)
            self.assertNotIn("--onefile", arguments)
            self.assertIn("apps.desktop.tests", arguments)
            self.assertEqual("pystray._win32", arguments[arguments.index("--hidden-import") + 1])
            self.assertNotIn("--collect-submodules", arguments)
            requirements = (SCRIPT.parents[3] / "requirements.txt").read_text(encoding="utf-8")
            self.assertRegex(requirements, r"(?m)^pystray(?:>=|==)")
            self.assertEqual(SCRIPT.with_name("portable_entry.py"), Path(arguments[-1]))
            archive = output / (
                "BidMonitorDesktop-1.8.0.0123456789ab-windows-x64.zip"
            )
            self.assertTrue(archive.is_file())
            self.assertTrue(Path(str(archive) + ".sha256").is_file())


if __name__ == "__main__":
    unittest.main()
