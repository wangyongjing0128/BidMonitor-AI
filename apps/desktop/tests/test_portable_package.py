import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from unittest.mock import patch
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "packaging" / "portable_package.py"
COMMIT = "0123456789abcdef0123456789abcdef01234567"


class PortablePackageCommandTest(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_directory.name)
        self.onedir = self.root / "pyinstaller" / "BidMonitorDesktop"
        (self.onedir / "_internal").mkdir(parents=True)
        (self.onedir / "BidMonitorDesktop.exe").write_bytes(b"synthetic windows executable")
        (self.onedir / "_internal" / "python312.dll").write_bytes(b"synthetic runtime")
        (self.onedir / "_internal" / "certifi").mkdir()
        (self.onedir / "_internal" / "certifi" / "cacert.pem").write_bytes(b"public CA certificates")
        self.output = self.root / "delivery"

    def tearDown(self):
        self.temporary_directory.cleanup()

    def command(self, *arguments):
        environment = os.environ.copy()
        environment.update({"PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"})
        return subprocess.run(
            [sys.executable, "-P", str(SCRIPT), *map(str, arguments)],
            capture_output=True, text=True, encoding="utf-8", timeout=20, env=environment,
        )

    def build(self):
        return self.command(
            "build", "--onedir", self.onedir, "--output-dir", self.output,
            "--commit", COMMIT, "--run-id", "12345", "--run-attempt", "2",
            "--source-date-epoch", "1767000000",
        )

    def test_build_and_verify_public_commands_create_a_development_zip(self):
        completed = self.build()

        self.assertEqual(0, completed.returncode, completed.stderr)
        archive = self.output / (
            "BidMonitorDesktop-1.8.0-dev.0123456789ab-windows-x64.zip"
        )
        checksum = Path(str(archive) + ".sha256")
        manifest_path = Path(str(archive) + ".manifest.json")
        self.assertTrue(archive.is_file())
        self.assertTrue(checksum.is_file())
        self.assertTrue(manifest_path.is_file())
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        self.assertEqual(f"{digest} *{archive.name}\n", checksum.read_text(encoding="ascii"))

        with zipfile.ZipFile(archive) as package:
            names = set(package.namelist())
            self.assertIn("BidMonitorDesktop/BidMonitorDesktop.exe", names)
            self.assertIn("BidMonitorDesktop/_internal/python312.dll", names)
            self.assertIn("BidMonitorDesktop/LICENSE.txt", names)
            build_info = json.loads(package.read("BidMonitorDesktop/BUILD-INFO.json"))
            self.assertEqual("1.8.0-development-milestone", build_info["milestone"])
            self.assertFalse(build_info["formal_release"])
            self.assertEqual(COMMIT, build_info["commit"])
            self.assertEqual("12345", build_info["github_run_id"])
            self.assertEqual("2", build_info["github_run_attempt"])

        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual("1.8.0-dev", manifest["version"])
        self.assertEqual(COMMIT, manifest["commit"])
        self.assertEqual(digest, manifest["archive_sha256"])
        self.assertEqual(archive.stat().st_size, manifest["archive_size_bytes"])
        self.assertEqual(len(manifest["files"]), manifest["file_count"])
        self.assertGreater(manifest["total_uncompressed_bytes"], 0)

        verified = self.command(
            "verify", "--archive", archive, "--checksum", checksum,
            "--manifest", manifest_path,
        )
        self.assertEqual(0, verified.returncode, verified.stderr)
        self.assertIn('"status": "passed"', verified.stdout)


    def test_build_rejects_repository_private_data_tests_docs_and_caches(self):
        excluded_paths = (
            ".git/config",
            "user_config.json",
            "data/bids.db",
            "output_log.txt",
            ".env",
            "config/config.yaml",
            "credentials/service.key",
            "tests/test_application.py",
            "docs/usage.md",
            "__pycache__/gui.pyc",
            "unexpected-root.txt",
            "_internal/settings.json",
            "_internal/token.txt",
            "_internal/private.pem",
            "_internal/private.ppk",
            "_internal/data.db3",
        )
        for relative in excluded_paths:
            with self.subTest(relative=relative):
                unwanted = self.onedir / relative
                unwanted.parent.mkdir(parents=True, exist_ok=True)
                unwanted.write_bytes(b"must not be delivered")

                completed = self.build()

                self.assertNotEqual(0, completed.returncode)
                self.assertIn("排除", completed.stderr)
                self.assertEqual([], list(self.output.glob("*.zip")))
                unwanted.unlink()


    def test_verify_rechecks_final_zip_exclusions_even_if_hashes_are_rewritten(self):
        completed = self.build()
        self.assertEqual(0, completed.returncode, completed.stderr)
        archive = self.output / (
            "BidMonitorDesktop-1.8.0-dev.0123456789ab-windows-x64.zip"
        )
        checksum = Path(str(archive) + ".sha256")
        manifest_path = Path(str(archive) + ".manifest.json")
        unwanted = b"unrelated documentation"
        with zipfile.ZipFile(archive, "a", zipfile.ZIP_DEFLATED) as package:
            package.writestr("BidMonitorDesktop/docs/unrelated.md", unwanted)
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["files"].append({
            "path": "BidMonitorDesktop/docs/unrelated.md",
            "size_bytes": len(unwanted),
            "sha256": hashlib.sha256(unwanted).hexdigest(),
        })
        manifest["file_count"] = len(manifest["files"])
        manifest["total_uncompressed_bytes"] += len(unwanted)
        manifest["archive_sha256"] = hashlib.sha256(archive.read_bytes()).hexdigest()
        manifest["archive_size_bytes"] = archive.stat().st_size
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        checksum.write_text(
            f"{manifest['archive_sha256']} *{archive.name}\n", encoding="ascii",
        )

        verified = self.command(
            "verify", "--archive", archive, "--checksum", checksum,
            "--manifest", manifest_path,
        )

        self.assertNotEqual(0, verified.returncode)
        self.assertIn("排除", verified.stderr)


    def test_public_build_command_distinguishes_release_candidate_from_development(self):
        completed = self.command(
            "build", "--onedir", self.onedir, "--output-dir", self.output,
            "--commit", COMMIT, "--source-date-epoch", "1767000000",
            "--release-tag", "v1.8.0-rc.2",
        )

        self.assertEqual(0, completed.returncode, completed.stderr)
        archive = self.output / (
            "BidMonitorDesktop-1.8.0-rc.2.0123456789ab-windows-x64.zip"
        )
        self.assertTrue(archive.is_file())
        with zipfile.ZipFile(archive) as package:
            info = json.loads(package.read("BidMonitorDesktop/BUILD-INFO.json"))
        self.assertEqual("1.8.0-rc.2", info["version"])
        self.assertEqual("release-candidate", info["release_channel"])
        self.assertEqual(2, info["release_candidate"])
        self.assertNotIn("development", info["milestone"])


    def test_public_build_command_binds_rc_and_stable_packages_to_release_tags(self):
        cases = (
            ("v1.8.0-rc.3", "1.8.0-rc.3", "release-candidate", 3, False),
            ("v1.8.0", "1.8.0", "stable", None, True),
        )
        for tag, version, channel, candidate, formal in cases:
            with self.subTest(tag=tag):
                output = self.root / ("delivery-" + tag)
                completed = self.command(
                    "build", "--onedir", self.onedir, "--output-dir", output,
                    "--commit", COMMIT, "--source-date-epoch", "1767000000",
                    "--release-tag", tag,
                )
                self.assertEqual(0, completed.returncode, completed.stderr)
                archive = output / (
                    f"BidMonitorDesktop-{version}.{COMMIT[:12]}-windows-x64.zip"
                )
                with zipfile.ZipFile(archive) as package:
                    info = json.loads(package.read("BidMonitorDesktop/BUILD-INFO.json"))
                manifest = json.loads(Path(str(archive) + ".manifest.json").read_text(encoding="utf-8"))
                for observed in (info, manifest):
                    self.assertEqual(version, observed["version"])
                    self.assertEqual(channel, observed["release_channel"])
                    self.assertEqual(candidate, observed["release_candidate"])
                    self.assertEqual(tag, observed["release_tag"])
                    self.assertEqual(formal, observed["formal_release"])
                verified = self.command("verify", "--archive", archive)
                self.assertEqual(0, verified.returncode, verified.stderr)


    def test_verify_rejects_manifest_release_tag_or_formal_flag_tampering(self):
        built = self.command(
            "build", "--onedir", self.onedir, "--output-dir", self.output,
            "--commit", COMMIT, "--source-date-epoch", "1767000000",
            "--release-tag", "v1.8.0-rc.3",
        )
        self.assertEqual(0, built.returncode, built.stderr)
        archive = self.output / f"BidMonitorDesktop-1.8.0-rc.3.{COMMIT[:12]}-windows-x64.zip"
        manifest_path = Path(str(archive) + ".manifest.json")
        original = manifest_path.read_text(encoding="utf-8")
        for change in (
                {"release_tag": "v1.8.0-rc.4"},
                {"release_tag": "v1.8.0"},
                {"formal_release": True},
                {"release_channel": "development", "release_candidate": None}):
            with self.subTest(change=change):
                manifest = json.loads(original)
                manifest.update(change)
                manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
                verified = self.command("verify", "--archive", archive)
                self.assertNotEqual(0, verified.returncode)
                self.assertNotIn('"status": "passed"', verified.stdout)
        manifest_path.write_text(original, encoding="utf-8")

    def test_untagged_build_forces_development_channel_even_if_version_module_says_rc(self):
        import argparse
        from apps.desktop.bidmonitor_desktop import version as version_module
        from apps.desktop.packaging import portable_package

        with patch.object(version_module, "RELEASE_CHANNEL", "release-candidate"):
            archive = portable_package.build_archive(argparse.Namespace(
                onedir=self.onedir, output_dir=self.root / "forced-dev",
                commit=COMMIT, base_version=None, release_tag=None,
                run_id="local", run_attempt="1", source_date_epoch=1767000000,
            ))

        self.assertTrue(archive.is_file())
        with zipfile.ZipFile(archive) as package:
            info = json.loads(package.read("BidMonitorDesktop/BUILD-INFO.json"))
        self.assertEqual("development", info["release_channel"])
        self.assertEqual("1.8.0-dev", info["version"])
        self.assertIsNone(info["release_tag"])
        self.assertFalse(info["formal_release"])

    def test_verify_archive_paths_public_function_verifies_without_argparse_namespace(self):
        from apps.desktop.packaging.portable_package import verify_archive_paths

        built = self.command(
            "build", "--onedir", self.onedir, "--output-dir", self.output,
            "--commit", COMMIT, "--source-date-epoch", "1767000000",
            "--release-tag", "v1.8.0",
        )
        self.assertEqual(0, built.returncode, built.stderr)
        archive = self.output / f"BidMonitorDesktop-1.8.0.{COMMIT[:12]}-windows-x64.zip"
        result = verify_archive_paths(archive)
        self.assertEqual("passed", result["status"])

    def test_verify_rejects_malformed_file_entries_in_self_consistent_tamper(self):
        built = self.command(
            "build", "--onedir", self.onedir, "--output-dir", self.output,
            "--commit", COMMIT, "--source-date-epoch", "1767000000",
        )
        self.assertEqual(0, built.returncode, built.stderr)
        archive = next(self.output.glob("*.zip"))
        manifest_path = Path(str(archive) + ".manifest.json")
        checksum_path = Path(str(archive) + ".sha256")
        original_manifest = manifest_path.read_text(encoding="utf-8")
        original_checksum = checksum_path.read_text(encoding="ascii")

        manifest = json.loads(original_manifest)
        for bad_files in (["not-a-dict"], [{"path": "a"}], [{"path": "a", "size_bytes": 1, "sha256": "x"}]):
            with self.subTest(files=bad_files):
                tampered = dict(manifest, files=bad_files, file_count=len(bad_files))
                manifest_path.write_text(json.dumps(tampered), encoding="utf-8")
                digest = hashlib.sha256(archive.read_bytes()).hexdigest()
                checksum_path.write_text(f"{digest} *{archive.name}\n", encoding="ascii")
                manifest["archive_sha256"] = digest
                manifest["files"] = bad_files
                manifest["file_count"] = len(bad_files)
                manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
                verified = self.command("verify", "--archive", archive)
                self.assertNotEqual(0, verified.returncode)
                self.assertIn("错误：", verified.stderr)
                self.assertNotIn("Traceback", verified.stderr)
        manifest_path.write_text(original_manifest, encoding="utf-8")
        checksum_path.write_text(original_checksum, encoding="ascii")

    def test_public_build_command_accepts_controlled_previous_base_version(self):
        completed = self.command(
            "build", "--onedir", self.onedir, "--output-dir", self.output,
            "--commit", COMMIT, "--source-date-epoch", "1767000000",
            "--base-version", "1.7.9",
        )

        self.assertEqual(0, completed.returncode, completed.stderr)
        archive = self.output / (
            "BidMonitorDesktop-1.7.9-dev.0123456789ab-windows-x64.zip"
        )
        self.assertTrue(archive.is_file())
        with zipfile.ZipFile(archive) as package:
            info = json.loads(package.read("BidMonitorDesktop/BUILD-INFO.json"))
        self.assertEqual("1.7.9", info["base_version"])
        self.assertEqual("1.7.9-dev", info["version"])


if __name__ == "__main__":
    unittest.main()
