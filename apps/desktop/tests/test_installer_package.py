import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "packaging" / "installer_package.py"
COMMIT = "0123456789abcdef0123456789abcdef01234567"


class InstallerPackageCommandTest(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_directory.name)
        self.onedir = self.root / "onedir" / "BidMonitorDesktop"
        (self.onedir / "_internal").mkdir(parents=True)
        (self.onedir / "BidMonitorDesktop.exe").write_bytes(b"synthetic onedir executable")
        (self.onedir / "_internal" / "python312.dll").write_bytes(b"synthetic runtime")
        (self.onedir / "BUILD-INFO.json").write_text(json.dumps({
            "version": "1.8.0-dev",
            "base_version": "1.8.0",
            "release_channel": "development",
            "release_candidate": None,
            "commit": COMMIT,
            "formal_release": False,
        }), encoding="utf-8")
        (self.onedir / "LICENSE.txt").write_text("MIT fixture\n", encoding="utf-8")
        self.output = self.root / "delivery"
        self.record = self.root / "iscc-arguments.json"
        fake_python = self.root / "fake_iscc.py"
        fake_python.write_text(
            "import json, os, sys\n"
            "from pathlib import Path\n"
            "Path(os.environ['FAKE_ISCC_RECORD']).write_text(json.dumps(sys.argv[1:]))\n"
            "defines = dict(arg[2:].split('=', 1) for arg in sys.argv[1:] if arg.startswith('/D'))\n"
            "output = Path(defines['OutputDir']) / (defines['OutputBaseFilename'] + '.exe')\n"
            "output.parent.mkdir(parents=True, exist_ok=True)\n"
            "output.write_bytes(b'fake compiler output; not installer acceptance')\n",
            encoding="utf-8",
        )
        if os.name == "nt":
            self.iscc = self.root / "fake-iscc.cmd"
            self.iscc.write_text(
                f'@"{sys.executable}" -P "%~dp0fake_iscc.py" %*\n', encoding="utf-8")
        else:
            self.iscc = self.root / "fake-iscc"
            self.iscc.write_text(
                "#!" + sys.executable + " -P\n"
                + 'import runpy; runpy.run_path("' + str(fake_python) + '", run_name="__main__")\n',
                encoding="utf-8",
            )
            self.iscc.chmod(self.iscc.stat().st_mode | stat.S_IXUSR)

    def tearDown(self):
        self.temporary_directory.cleanup()

    def command(self, *arguments):
        environment = os.environ.copy()
        environment.update({
            "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8",
            "FAKE_ISCC_RECORD": str(self.record),
        })
        return subprocess.run(
            [sys.executable, "-P", str(SCRIPT), *map(str, arguments)],
            capture_output=True, text=True, encoding="utf-8", timeout=20, env=environment,
        )

    def build(self):
        return self.command(
            "build", "--onedir", self.onedir, "--output-dir", self.output,
            "--iscc", self.iscc, "--commit", COMMIT,
            "--run-id", "12345", "--run-attempt", "1",
        )

    def test_public_build_and_verify_commands_produce_hashed_per_user_development_installer(self):
        completed = self.build()

        self.assertEqual(0, completed.returncode, completed.stderr)
        installer = self.output / (
            "BidMonitorDesktop-Setup-1.8.0-dev.0123456789ab-windows-x64.exe"
        )
        checksum = Path(str(installer) + ".sha256")
        manifest_path = Path(str(installer) + ".manifest.json")
        self.assertTrue(installer.is_file())
        digest = hashlib.sha256(installer.read_bytes()).hexdigest()
        self.assertEqual(f"{digest} *{installer.name}\n", checksum.read_text(encoding="ascii"))
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual("1.8.0-dev", manifest["version"])
        self.assertEqual("development", manifest["release_channel"])
        self.assertFalse(manifest["formal_release"])
        self.assertFalse(manifest["requires_administrator"])
        self.assertEqual("%LOCALAPPDATA%\\BidMonitor\\Desktop", manifest["data_home"])
        self.assertEqual("retain", manifest["uninstall_default"])
        self.assertEqual(COMMIT, manifest["commit"])
        self.assertGreater(manifest["file_count"], 2)
        arguments = json.loads(self.record.read_text(encoding="utf-8"))
        self.assertTrue(any(arg.startswith("/DSourceDir=") for arg in arguments))
        self.assertTrue(any(arg.startswith("/DDisplayVersion=1.8.0-dev") for arg in arguments))
        self.assertFalse(any(arg == "/DReleaseCandidate=" for arg in arguments))

        verified = self.command(
            "verify", "--installer", installer, "--checksum", checksum,
            "--manifest", manifest_path,
        )
        self.assertEqual(0, verified.returncode, verified.stderr)
        self.assertIn('"status": "passed"', verified.stdout)


    def test_inno_public_build_input_requires_backup_before_upgrade_and_bounded_uninstall_delete(self):
        completed = self.build()
        self.assertEqual(0, completed.returncode, completed.stderr)
        arguments = json.loads(self.record.read_text(encoding="utf-8"))
        script = Path(arguments[-1]).read_text(encoding="utf-8")

        app_id = re.search(r"(?m)^AppId=(.+)$", script).group(1)
        self.assertRegex(
            app_id,
            r"^\{\{[0-9A-F]{8}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{12}\}$",
        )
        self.assertIn("PrivilegesRequired=lowest", script)
        self.assertNotIn("PrivilegesRequiredOverridesAllowed", script)
        self.assertIn("DefaultDirName={localappdata}\\Programs\\BidMonitor\\Desktop", script)
        self.assertIn("function PrepareToInstall", script)
        self.assertIn("--prepare-upgrade", script)
        self.assertIn("--upgrade-receipt", script)
        self.assertIn("--target-installed", script)
        self.assertIn("GetIniString", script)
        self.assertNotIn("BackupDirectory :=", script)
        self.assertIn("function InitializeUninstall", script)
        self.assertIn("{param:DELETEDATA|}", script)
        self.assertIn("--delete-all-data", script)
        self.assertIn("彻底删除桌面数据", script)
        self.assertIn("UninstallSilent", script)
        self.assertIn("MB_DEFBUTTON2", script)
        setup_section = script.split("[Setup]", 1)[1].split("\n[", 1)[0]
        self.assertIn("SignTool={#SignToolName}", setup_section)
        self.assertIn("SignedUninstaller=yes", setup_section)
        self.assertIn("#ifdef SignToolName", setup_section)


    def test_build_rejects_private_data_before_invoking_the_compiler(self):
        (self.onedir / "user_config.json").write_text(
            '{"api_key": "must-not-be-packaged"}', encoding="utf-8")

        completed = self.build()

        self.assertNotEqual(0, completed.returncode)
        self.assertIn("排除", completed.stderr)
        self.assertFalse(self.record.exists())
        self.assertEqual([], list(self.output.glob("*.exe")))

    def test_verify_rejects_a_changed_installer_even_with_an_old_valid_checksum(self):
        completed = self.build()
        self.assertEqual(0, completed.returncode, completed.stderr)
        installer = next(self.output.glob("*.exe"))
        installer.write_bytes(installer.read_bytes() + b"tampered")

        verified = self.command("verify", "--installer", installer)

        self.assertNotEqual(0, verified.returncode)
        self.assertIn("SHA-256", verified.stderr)
        self.assertNotIn('"status": "passed"', verified.stdout)


    def test_wrong_delete_confirmation_never_shows_a_blocking_dialog_when_silent(self):
        script = SCRIPT.with_name("installer.iss").read_text(encoding="utf-8")
        branch = script.split("if RequestedConfirmation <> '彻底删除桌面数据' then", 1)[1]
        branch = branch.split("DeleteConfirmed := True", 1)[0]

        self.assertIn("if not UninstallSilent then", branch)
        self.assertLess(branch.index("if not UninstallSilent then"), branch.index("MsgBox("))
        self.assertIn("exit;", branch)


    def test_public_build_and_verify_bind_a_stable_installer_to_the_release_tag(self):
        info_path = self.onedir / "BUILD-INFO.json"
        info = json.loads(info_path.read_text(encoding="utf-8"))
        info.update({
            "version": "1.8.0", "release_channel": "stable",
            "release_tag": "v1.8.0", "formal_release": True,
        })
        info_path.write_text(json.dumps(info), encoding="utf-8")

        completed = self.command(
            "build", "--onedir", self.onedir, "--output-dir", self.output,
            "--iscc", self.iscc, "--commit", COMMIT, "--release-tag", "v1.8.0",
        )

        self.assertEqual(0, completed.returncode, completed.stderr)
        installer = self.output / (
            "BidMonitorDesktop-Setup-1.8.0.0123456789ab-windows-x64.exe"
        )
        manifest = json.loads(Path(str(installer) + ".manifest.json").read_text(encoding="utf-8"))
        self.assertEqual("1.8.0", manifest["version"])
        self.assertEqual("stable", manifest["release_channel"])
        self.assertEqual("v1.8.0", manifest["release_tag"])
        self.assertTrue(manifest["formal_release"])
        arguments = json.loads(self.record.read_text(encoding="utf-8"))
        self.assertIn("/DDisplayVersion=1.8.0", arguments)
        self.assertIn("/DReleaseChannel=stable", arguments)
        verified = self.command("verify", "--installer", installer)
        self.assertEqual(0, verified.returncode, verified.stderr)


    def test_public_build_and_verify_bind_an_rc_installer_to_its_release_tag(self):
        info_path = self.onedir / "BUILD-INFO.json"
        info = json.loads(info_path.read_text(encoding="utf-8"))
        info.update({
            "version": "1.8.0-rc.2", "release_channel": "release-candidate",
            "release_candidate": 2, "release_tag": "v1.8.0-rc.2", "formal_release": False,
        })
        info_path.write_text(json.dumps(info), encoding="utf-8")

        completed = self.command(
            "build", "--onedir", self.onedir, "--output-dir", self.output,
            "--iscc", self.iscc, "--commit", COMMIT, "--release-tag", "v1.8.0-rc.2",
        )

        self.assertEqual(0, completed.returncode, completed.stderr)
        installer = self.output / (
            "BidMonitorDesktop-Setup-1.8.0-rc.2.0123456789ab-windows-x64.exe"
        )
        manifest = json.loads(Path(str(installer) + ".manifest.json").read_text(encoding="utf-8"))
        self.assertEqual("1.8.0-rc.2", manifest["version"])
        self.assertEqual("release-candidate", manifest["release_channel"])
        self.assertEqual(2, manifest["release_candidate"])
        self.assertEqual("v1.8.0-rc.2", manifest["release_tag"])
        self.assertFalse(manifest["formal_release"])
        arguments = json.loads(self.record.read_text(encoding="utf-8"))
        self.assertIn("/DDisplayVersion=1.8.0-rc.2", arguments)
        self.assertIn("/DReleaseChannel=release-candidate", arguments)
        self.assertIn("/DReleaseCandidate=2", arguments)
        verified = self.command("verify", "--installer", installer)
        self.assertEqual(0, verified.returncode, verified.stderr)

    def test_verify_rejects_installer_manifest_release_tag_or_formal_flag_tampering(self):
        info_path = self.onedir / "BUILD-INFO.json"
        info = json.loads(info_path.read_text(encoding="utf-8"))
        info.update({
            "version": "1.8.0", "release_channel": "stable",
            "release_tag": "v1.8.0", "formal_release": True,
        })
        info_path.write_text(json.dumps(info), encoding="utf-8")
        built = self.command(
            "build", "--onedir", self.onedir, "--output-dir", self.output,
            "--iscc", self.iscc, "--commit", COMMIT, "--release-tag", "v1.8.0",
        )
        self.assertEqual(0, built.returncode, built.stderr)
        installer = self.output / f"BidMonitorDesktop-Setup-1.8.0.{COMMIT[:12]}-windows-x64.exe"
        manifest_path = Path(str(installer) + ".manifest.json")
        original = manifest_path.read_text(encoding="utf-8")
        for change in (
                {"release_tag": "v1.8.0-rc.1"},
                {"release_tag": None},
                {"formal_release": False},
                {"release_channel": "development", "release_candidate": None}):
            with self.subTest(change=change):
                manifest = json.loads(original)
                manifest.update(change)
                manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
                verified = self.command("verify", "--installer", installer)
                self.assertNotEqual(0, verified.returncode)
                self.assertNotIn('"status": "passed"', verified.stdout)
        manifest_path.write_text(original, encoding="utf-8")

    def test_build_rejects_installer_tag_mismatch_with_onedir_before_compiler(self):
        info_path = self.onedir / "BUILD-INFO.json"
        info = json.loads(info_path.read_text(encoding="utf-8"))
        info.update({
            "version": "1.8.0-rc.2", "release_channel": "release-candidate",
            "release_candidate": 2, "release_tag": "v1.8.0-rc.2", "formal_release": False,
        })
        info_path.write_text(json.dumps(info), encoding="utf-8")

        for extra in ((), ("--release-tag", "v1.8.0"), ("--release-tag", "v1.8.0-rc.3")):
            with self.subTest(extra=extra):
                if self.record.exists():
                    self.record.unlink()
                completed = self.command(
                    "build", "--onedir", self.onedir, "--output-dir", self.output,
                    "--iscc", self.iscc, "--commit", COMMIT, *extra,
                )
                self.assertNotEqual(0, completed.returncode)
                self.assertFalse(self.record.exists())


    def test_verify_installer_paths_public_function_verifies_without_argparse_namespace(self):
        from apps.desktop.packaging.installer_package import verify_installer_paths

        built = self.build()
        self.assertEqual(0, built.returncode, built.stderr)
        installer = self.output / f"BidMonitorDesktop-Setup-1.8.0-dev.{COMMIT[:12]}-windows-x64.exe"
        result = verify_installer_paths(installer)
        self.assertEqual("passed", result["status"])

    def test_public_build_command_packages_controlled_previous_version(self):
        info_path = self.onedir / "BUILD-INFO.json"
        info = json.loads(info_path.read_text(encoding="utf-8"))
        info.update({"base_version": "1.7.9", "version": "1.7.9-dev"})
        info_path.write_text(json.dumps(info), encoding="utf-8")

        completed = self.command(
            "build", "--onedir", self.onedir, "--output-dir", self.output,
            "--iscc", self.iscc, "--commit", COMMIT, "--base-version", "1.7.9",
        )

        self.assertEqual(0, completed.returncode, completed.stderr)
        installer = self.output / (
            "BidMonitorDesktop-Setup-1.7.9-dev.0123456789ab-windows-x64.exe"
        )
        self.assertTrue(installer.is_file())
        manifest = json.loads(Path(str(installer) + ".manifest.json").read_text(encoding="utf-8"))
        self.assertEqual("1.7.9-dev", manifest["version"])
        self.assertEqual("1.7.9", manifest["base_version"])


if __name__ == "__main__":
    unittest.main()
