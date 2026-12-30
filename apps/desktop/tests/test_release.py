import json
import os
import subprocess
import sys
import tempfile
import unittest
import hashlib
import stat
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "apps" / "desktop" / "packaging" / "release.py"
COMMIT = "0123456789abcdef0123456789abcdef01234567"


class ReleasePlanCommandTest(unittest.TestCase):

    def command(self, *arguments):
        environment = os.environ.copy()
        environment.update({"PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"})
        return subprocess.run(
            [sys.executable, "-P", str(SCRIPT), *map(str, arguments)],
            capture_output=True, text=True, encoding="utf-8", timeout=20,
            env=environment,
        )

    def test_plan_distinguishes_matching_rc_and_stable_release_tags(self):
        candidate = self.command("plan", "--tag", "v1.8.0-rc.2", "--commit", COMMIT)
        self.assertEqual(0, candidate.returncode, candidate.stderr)
        candidate_plan = json.loads(candidate.stdout)
        self.assertEqual("1.8.0-rc.2", candidate_plan["version"])
        self.assertEqual("release-candidate", candidate_plan["release_channel"])
        self.assertEqual(2, candidate_plan["release_candidate"])
        self.assertTrue(candidate_plan["prerelease"])
        self.assertFalse(candidate_plan["formal_release"])
        self.assertEqual(COMMIT, candidate_plan["commit"])

        stable = self.command("plan", "--tag", "v1.8.0", "--commit", COMMIT)
        self.assertEqual(0, stable.returncode, stable.stderr)
        stable_plan = json.loads(stable.stdout)
        self.assertEqual("1.8.0", stable_plan["version"])
        self.assertEqual("stable", stable_plan["release_channel"])
        self.assertIsNone(stable_plan["release_candidate"])
        self.assertFalse(stable_plan["prerelease"])
        self.assertTrue(stable_plan["formal_release"])

    def test_plan_rejects_unrelated_malformed_and_non_release_tags(self):
        for tag in ("v1.7.9", "v1.8.1", "v1.8.0-rc.0", "v1.8.0-dev", "release-1.8.0"):
            with self.subTest(tag=tag):
                completed = self.command("plan", "--tag", tag, "--commit", COMMIT)
                self.assertNotEqual(0, completed.returncode)
                self.assertNotIn('"status": "passed"', completed.stdout)
                self.assertIn("发布标签", completed.stderr)

    def test_identity_for_tag_reads_version_py_dynamically(self):
        from unittest.mock import patch
        from apps.desktop.bidmonitor_desktop import version as version_module
        from apps.desktop.packaging.release_identity import ReleaseTagError, identity_for_tag

        with patch.object(version_module, "VERSION", "9.8.7"):
            stable = identity_for_tag("v9.8.7", COMMIT)
            self.assertEqual("9.8.7", stable["version"])
            self.assertEqual("stable", stable["release_channel"])
            candidate = identity_for_tag("v9.8.7-rc.4", COMMIT)
            self.assertEqual("9.8.7-rc.4", candidate["version"])
            with self.assertRaises(ReleaseTagError):
                identity_for_tag("v1.8.0", COMMIT)


class ReleaseDeliveryCommandTest(unittest.TestCase):

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)

    def command(self, script, *arguments):
        environment = os.environ.copy()
        environment.update({"PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"})
        return subprocess.run(
            [sys.executable, "-P", str(script), *map(str, arguments)],
            capture_output=True, text=True, encoding="utf-8", timeout=20,
            env=environment,
        )

    def build_packages(self, root, tag, commit=COMMIT):
        onedir = root / "onedir" / "BidMonitorDesktop"
        (onedir / "_internal").mkdir(parents=True)
        (onedir / "BidMonitorDesktop.exe").write_bytes(b"synthetic executable; not native acceptance")
        (onedir / "_internal" / "python312.dll").write_bytes(b"synthetic runtime")
        portable_dir = root / "portable"
        built = self.command(
            ROOT / "apps/desktop/packaging/portable_package.py", "build",
            "--onedir", onedir, "--output-dir", portable_dir, "--commit", commit,
            "--source-date-epoch", "1767000000", "--release-tag", tag,
        )
        self.assertEqual(0, built.returncode, built.stderr)

        fake_python = root / "fake_iscc.py"
        fake_python.write_text(
            "import sys\nfrom pathlib import Path\n"
            "defines = dict(arg[2:].split('=', 1) for arg in sys.argv[1:] if arg.startswith('/D'))\n"
            "output = Path(defines['OutputDir']) / (defines['OutputBaseFilename'] + '.exe')\n"
            "output.parent.mkdir(parents=True, exist_ok=True)\n"
            "output.write_bytes(b'fake compiler output; not installer acceptance')\n",
            encoding="utf-8",
        )
        if os.name == "nt":
            iscc = root / "fake-iscc.cmd"
            iscc.write_text(f'@"{sys.executable}" -P "%~dp0fake_iscc.py" %*\n', encoding="utf-8")
        else:
            iscc = root / "fake-iscc"
            iscc.write_text(
                "#!" + sys.executable + " -P\n"
                + 'import runpy; runpy.run_path("' + str(fake_python) + '", run_name="__main__")\n',
                encoding="utf-8",
            )
            iscc.chmod(iscc.stat().st_mode | stat.S_IXUSR)
        installer_dir = root / "installer"
        installed = self.command(
            ROOT / "apps/desktop/packaging/installer_package.py", "build",
            "--onedir", onedir, "--output-dir", installer_dir, "--iscc", iscc,
            "--commit", commit, "--release-tag", tag,
        )
        self.assertEqual(0, installed.returncode, installed.stderr)
        return portable_dir, installer_dir

    def test_finalize_and_verify_create_a_complete_hashed_rc_and_stable_delivery(self):
        for tag, version, channel, formal in (
                ("v1.8.0-rc.1", "1.8.0-rc.1", "release-candidate", False),
                ("v1.8.0", "1.8.0", "stable", True)):
            with self.subTest(tag=tag):
                case = self.root / tag
                case.mkdir()
                portable, installer = self.build_packages(case, tag)
                delivery = case / "delivery"
                finalized = self.command(
                    SCRIPT, "finalize", "--tag", tag, "--commit", COMMIT,
                    "--portable-dir", portable, "--installer-dir", installer,
                    "--output-dir", delivery,
                )
                self.assertEqual(0, finalized.returncode, finalized.stderr)
                manifest = json.loads((delivery / "RELEASE-MANIFEST.json").read_text(encoding="utf-8"))
                self.assertEqual(tag, manifest["release_tag"])
                self.assertEqual(version, manifest["version"])
                self.assertEqual(channel, manifest["release_channel"])
                self.assertEqual(formal, manifest["formal_release"])
                self.assertEqual(not formal, manifest["prerelease"])
                self.assertEqual(COMMIT, manifest["commit"])
                self.assertEqual(10, len(manifest["assets"]))
                for name in (
                        "USER-GUIDE.zh-CN.md", "RELEASE-NOTES.md", "SMARTSCREEN.md", "LICENSE.txt"):
                    self.assertTrue((delivery / name).is_file(), name)
                    self.assertIn(name, manifest["assets"])
                archives = list(delivery.glob("*.zip"))
                installers = list(delivery.glob("*.exe"))
                self.assertEqual(1, len(archives))
                self.assertEqual(1, len(installers))
                checksums = (delivery / "SHA256SUMS.txt").read_text(encoding="ascii").splitlines()
                observed = {}
                for line in checksums:
                    digest, name = line.split(" *", 1)
                    observed[name] = digest
                expected_names = {path.name for path in delivery.iterdir()} - {"SHA256SUMS.txt"}
                self.assertEqual(expected_names, set(observed))
                for name, digest in observed.items():
                    self.assertEqual(hashlib.sha256((delivery / name).read_bytes()).hexdigest(), digest)
                verified = self.command(
                    SCRIPT, "verify", "--delivery-dir", delivery,
                    "--tag", tag, "--commit", COMMIT,
                )
                self.assertEqual(0, verified.returncode, verified.stderr)
                self.assertIn('"status": "passed"', verified.stdout)
                self.assertEqual(10, json.loads(verified.stdout)["asset_count"])

    def test_verify_rejects_tampering_and_finalize_rejects_another_tags_packages(self):
        case = self.root / "tamper"
        case.mkdir()
        portable, installer = self.build_packages(case, "v1.8.0-rc.1")
        rejected = self.command(
            SCRIPT, "finalize", "--tag", "v1.8.0", "--commit", COMMIT,
            "--portable-dir", portable, "--installer-dir", installer,
            "--output-dir", case / "wrong-delivery",
        )
        self.assertNotEqual(0, rejected.returncode)
        self.assertFalse((case / "wrong-delivery").exists())

        delivery = case / "delivery"
        finalized = self.command(
            SCRIPT, "finalize", "--tag", "v1.8.0-rc.1", "--commit", COMMIT,
            "--portable-dir", portable, "--installer-dir", installer,
            "--output-dir", delivery,
        )
        self.assertEqual(0, finalized.returncode, finalized.stderr)
        (delivery / "USER-GUIDE.zh-CN.md").write_text("tampered\n", encoding="utf-8")
        verified = self.command(SCRIPT, "verify", "--delivery-dir", delivery)
        self.assertNotEqual(0, verified.returncode)
        self.assertNotIn('"status": "passed"', verified.stdout)

    def test_finalize_rejects_lone_cr_before_creating_output_dir_and_allows_retry(self):
        from unittest.mock import patch
        from apps.desktop.packaging import release as release_module

        case = self.root / "lone-cr-precheck"
        case.mkdir()
        portable, installer = self.build_packages(case, "v1.8.0")
        docs_dir = case / "docs"
        docs_dir.mkdir()
        documents = {}
        bad_name = next(iter(release_module.DOCUMENTS))
        for name, source in release_module.DOCUMENTS.items():
            lf_bytes = source.read_bytes().replace(b"\r\n", b"\n")
            if name == bad_name:
                boundary = 5  # ASCII prefix boundary, not adjacent to any \n so \r stays a lone CR
                bad_bytes = lf_bytes[:boundary] + b"\r" + lf_bytes[boundary:]
                self.assertIn(b"\r", bad_bytes.replace(b"\r\n", b"\n"))
                target = docs_dir / name
                target.write_bytes(bad_bytes)
                documents[name] = target
            else:
                documents[name] = source

        delivery = case / "delivery"
        with patch.object(release_module, "DOCUMENTS", documents):
            with self.assertRaises(release_module.ReleaseCommandError):
                release_module.finalize_delivery(
                    "v1.8.0", COMMIT, portable, installer, delivery)
        self.assertFalse(delivery.exists(), "孤立 CR 预检必须在创建输出目录之前拒绝，不能留下半成品目录")

        result = release_module.finalize_delivery(
            "v1.8.0", COMMIT, portable, installer, delivery)
        self.assertEqual("passed", result["status"])

    def test_finalize_normalizes_crlf_source_docs_to_lf_and_verify_rejects_crlf_even_when_rehashed(self):
        from unittest.mock import patch
        from apps.desktop.packaging import release as release_module

        case = self.root / "crlf-docs"
        case.mkdir()
        portable, installer = self.build_packages(case, "v1.8.0")
        crlf_dir = case / "crlf-source-docs"
        crlf_dir.mkdir()
        crlf_documents = {}
        lf_sizes = {}
        crlf_sizes = {}
        for name, source in release_module.DOCUMENTS.items():
            lf_bytes = source.read_bytes().replace(b"\r\n", b"\n")
            crlf_bytes = lf_bytes.replace(b"\n", b"\r\n")
            target = crlf_dir / name
            target.write_bytes(crlf_bytes)
            crlf_documents[name] = target
            lf_sizes[name] = len(lf_bytes)
            crlf_sizes[name] = len(crlf_bytes)
        self.assertLess(sum(lf_sizes.values()), sum(crlf_sizes.values()))

        delivery = case / "delivery"
        with patch.object(release_module, "DOCUMENTS", crlf_documents):
            result = release_module.finalize_delivery(
                "v1.8.0", COMMIT, portable, installer, delivery)
        self.assertEqual("passed", result["status"])
        self.assertEqual(sum(lf_sizes.values()), sum((delivery / n).stat().st_size for n in crlf_documents))
        for name, expected_lf_size in lf_sizes.items():
            data = (delivery / name).read_bytes()
            self.assertEqual(expected_lf_size, len(data), name)
            self.assertNotIn(b"\r", data, name)
        self.assertNotEqual(sum(crlf_sizes.values()),
                            sum((delivery / n).stat().st_size for n in crlf_documents))

        # Replace one delivered doc with CRLF bytes and re-sign all manifests/checksums;
        # verify must still refuse non-LF release documents on semantic grounds.
        victim_name = next(iter(crlf_documents))
        victim = delivery / victim_name
        victim.write_bytes(victim.read_bytes().replace(b"\n", b"\r\n"))
        self._rehash_delivery_metadata(delivery)
        with self.assertRaises(release_module.ReleaseCommandError) as caught:
            release_module.verify_delivery(delivery)
        self.assertIn("LF", str(caught.exception))

    @staticmethod

    def _rehash_delivery_metadata(delivery):
        delivery = Path(delivery)
        summary_path = delivery / "RELEASE-MANIFEST.json"
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
        for name in summary["assets"]:
            target = delivery / name
            summary["assets"][name] = {
                "size_bytes": target.stat().st_size,
                "sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
            }
        summary_path.write_bytes(
            json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True).encode("utf-8") + b"\n")
        checksum_lines = []
        for path in sorted(delivery.iterdir(), key=lambda p: p.name):
            if path.is_file() and path.name != "SHA256SUMS.txt":
                checksum_lines.append(f"{hashlib.sha256(path.read_bytes()).hexdigest()} *{path.name}\n")
        (delivery / "SHA256SUMS.txt").write_text("".join(checksum_lines), encoding="ascii")

    def test_verify_rejects_self_consistently_rehashed_malformed_installer_manifest_cleanly(self):
        case = self.root / "installer-rehashed-tamper"
        case.mkdir()
        portable, installer = self.build_packages(case, "v1.8.0-rc.1")
        delivery = case / "delivery"
        finalized = self.command(
            SCRIPT, "finalize", "--tag", "v1.8.0-rc.1", "--commit", COMMIT,
            "--portable-dir", portable, "--installer-dir", installer,
            "--output-dir", delivery,
        )
        self.assertEqual(0, finalized.returncode, finalized.stderr)

        exe = next(delivery.glob("*.exe"))
        sidecar = Path(str(exe) + ".manifest.json")
        original_manifest = json.loads(sidecar.read_text(encoding="utf-8"))
        zeros = "0" * 64
        for bad_files in (
                [{"path": "a", "size_bytes": 1, "sha256": 123}],
                [{"path": "a", "size_bytes": 1, "sha256": None}],
                [{"path": "a", "size_bytes": "bad", "sha256": zeros}],
                [{"path": "a", "size_bytes": None, "sha256": zeros}]):
            with self.subTest(files=bad_files):
                total = sum(item["size_bytes"] for item in bad_files
                            if type(item["size_bytes"]) is int)
                manifest = dict(
                    original_manifest, files=bad_files,
                    file_count=len(bad_files), total_onedir_bytes=total,
                )
                sidecar.write_bytes(
                    json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True).encode("utf-8") + b"\n")
                self._rehash_delivery_metadata(delivery)
                verified = self.command(SCRIPT, "verify", "--delivery-dir", delivery)
                self.assertNotEqual(0, verified.returncode)
                self.assertNotIn('"status": "passed"', verified.stdout)
                self.assertIn("错误：", verified.stderr)
                self.assertNotIn("Traceback", verified.stderr)

    def test_verify_rejects_unsupported_zip_compression_without_traceback(self):
        import zipfile

        case = self.root / "unsupported-compression"
        case.mkdir()
        portable, installer = self.build_packages(case, "v1.8.0-rc.1")
        delivery = case / "delivery"
        finalized = self.command(
            SCRIPT, "finalize", "--tag", "v1.8.0-rc.1", "--commit", COMMIT,
            "--portable-dir", portable, "--installer-dir", installer,
            "--output-dir", delivery,
        )
        self.assertEqual(0, finalized.returncode, finalized.stderr)

        archive = next(delivery.glob("*.zip"))
        raw = bytearray(archive.read_bytes())
        # Patch local header compression method (offset +8) and central directory (offset +10) to 99 (unsupported).
        with zipfile.ZipFile(archive) as source:
            names = source.namelist()
        self.assertTrue(names)
        for sig, offset in ((b"PK\x03\x04", 8), (b"PK\x01\x02", 10)):
            start = 0
            while True:
                idx = raw.find(sig, start)
                if idx < 0:
                    break
                raw[idx + offset:idx + offset + 2] = (99).to_bytes(2, "little")
                start = idx + 4
        archive.write_bytes(bytes(raw))
        actual_sha = hashlib.sha256(bytes(raw)).hexdigest()

        sidecar = Path(str(archive) + ".manifest.json")
        manifest = json.loads(sidecar.read_text(encoding="utf-8"))
        manifest["archive_sha256"] = actual_sha
        manifest["archive_size_bytes"] = archive.stat().st_size
        sidecar.write_bytes(
            json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True).encode("utf-8") + b"\n")
        Path(str(archive) + ".sha256").write_text(
            f"{actual_sha} *{archive.name}\n", encoding="ascii")
        self._rehash_delivery_metadata(delivery)

        verified = self.command(SCRIPT, "verify", "--delivery-dir", delivery)
        self.assertNotEqual(0, verified.returncode)
        self.assertNotIn('"status": "passed"', verified.stdout)
        self.assertIn("错误：", verified.stderr)
        self.assertNotIn("Traceback", verified.stderr)

    def test_verify_rejects_self_consistently_rehashed_zip_missing_build_info_without_traceback(self):
        import zipfile

        case = self.root / "missing-build-info"
        case.mkdir()
        portable, installer = self.build_packages(case, "v1.8.0-rc.1")
        delivery = case / "delivery"
        finalized = self.command(
            SCRIPT, "finalize", "--tag", "v1.8.0-rc.1", "--commit", COMMIT,
            "--portable-dir", portable, "--installer-dir", installer,
            "--output-dir", delivery,
        )
        self.assertEqual(0, finalized.returncode, finalized.stderr)

        archive = next(delivery.glob("*.zip"))
        removed_member = "BidMonitorDesktop/BUILD-INFO.json"
        rebuilt = archive.with_suffix(".rebuilt.zip")
        with zipfile.ZipFile(archive) as source, zipfile.ZipFile(rebuilt, "w", zipfile.ZIP_DEFLATED) as target:
            for info in source.infolist():
                if info.filename != removed_member:
                    target.writestr(info, source.read(info.filename))
        rebuilt.replace(archive)
        actual_sha = hashlib.sha256(archive.read_bytes()).hexdigest()

        sidecar = Path(str(archive) + ".manifest.json")
        manifest = json.loads(sidecar.read_text(encoding="utf-8"))
        manifest["files"] = [entry for entry in manifest["files"] if entry["path"] != removed_member]
        manifest["file_count"] = len(manifest["files"])
        manifest["total_uncompressed_bytes"] = sum(entry["size_bytes"] for entry in manifest["files"])
        manifest["archive_sha256"] = actual_sha
        manifest["archive_size_bytes"] = archive.stat().st_size
        sidecar.write_bytes(
            json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True).encode("utf-8") + b"\n")
        Path(str(archive) + ".sha256").write_text(
            f"{actual_sha} *{archive.name}\n", encoding="ascii")
        self._rehash_delivery_metadata(delivery)

        verified = self.command(SCRIPT, "verify", "--delivery-dir", delivery)
        self.assertNotEqual(0, verified.returncode)
        self.assertNotIn('"status": "passed"', verified.stdout)
        self.assertIn("错误：", verified.stderr)
        self.assertNotIn("Traceback", verified.stderr)

    def test_verify_rejects_self_consistently_rehashed_malformed_package_manifest_cleanly(self):
        case = self.root / "rehashed-tamper"
        case.mkdir()
        portable, installer = self.build_packages(case, "v1.8.0-rc.1")
        delivery = case / "delivery"
        finalized = self.command(
            SCRIPT, "finalize", "--tag", "v1.8.0-rc.1", "--commit", COMMIT,
            "--portable-dir", portable, "--installer-dir", installer,
            "--output-dir", delivery,
        )
        self.assertEqual(0, finalized.returncode, finalized.stderr)

        archive = next(delivery.glob("*.zip"))
        sidecar = Path(str(archive) + ".manifest.json")
        manifest = json.loads(sidecar.read_text(encoding="utf-8"))
        manifest["files"] = [{"no_path": True}]
        sidecar.write_bytes(
            json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True).encode("utf-8") + b"\n")
        actual_sha = hashlib.sha256(archive.read_bytes()).hexdigest()
        Path(str(archive) + ".sha256").write_text(
            f"{actual_sha} *{archive.name}\n", encoding="ascii")
        self._rehash_delivery_metadata(delivery)

        verified = self.command(SCRIPT, "verify", "--delivery-dir", delivery)
        self.assertNotEqual(0, verified.returncode)
        self.assertNotIn('"status": "passed"', verified.stdout)
        self.assertIn("错误：", verified.stderr)
        self.assertNotIn("Traceback", verified.stderr)


if __name__ == "__main__":
    unittest.main()
