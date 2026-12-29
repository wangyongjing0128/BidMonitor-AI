import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


PACKAGING = Path(__file__).resolve().parents[1] / "packaging"
PACKAGE_SCRIPT = PACKAGING / "portable_package.py"
ACCEPTANCE_SCRIPT = PACKAGING / "check_portable.py"
COMMIT = "0123456789abcdef0123456789abcdef01234567"

FAKE_EXECUTABLE = r'''import json
import os
import re
import sys
import urllib.request
from pathlib import Path


def main(arguments):
    home = Path(os.environ["BIDMONITOR_DESKTOP_HOME"])
    if os.environ.get("RUNNER_PRIVATE_TOKEN"):
        return 91
    if (Path(os.environ["HOME"]) / "user_config.json").exists():
        return 92
    if arguments == ["--tray-dependencies"]:
        importable = not Path(__file__).parent.joinpath("_internal", "FAIL_TRAY").exists()
        print(json.dumps({"pystray": importable, "pillow": True, "importable": importable}))
        return 0 if importable else 3
    if arguments[:1] != ["--config"] or len(arguments) < 3:
        return 93
    config_path = Path(arguments[1])
    if config_path != home / "user_config.json":
        return 94
    arguments = arguments[2:]
    config = json.loads(config_path.read_text(encoding="utf-8"))
    if arguments[:1] == ["--add-source"] and len(arguments) == 3:
        config["custom_sites"].append({"name": arguments[1], "url": arguments[2]})
        config_path.write_text(json.dumps(config), encoding="utf-8")
        print(f"已登记来源：{arguments[1]} | {arguments[2]}")
        return 0
    if arguments == ["--crawl-once"]:
        if Path(__file__).parent.joinpath("_internal", "FAIL_CRAWL").exists():
            print("来源失败：确定性失败", file=sys.stderr)
            return 1
        source = config["custom_sites"][0]["url"]
        with urllib.request.urlopen(source, timeout=5) as response:
            html = response.read().decode("utf-8")
        titles = [title for _, title in re.findall(r'<a[^>]+href="([^"]+)"[^>]*>([^<]+)</a>', html)]
        matched = [title for title in titles if config["keywords"] in title]
        history_file = home / "history.json"
        history = json.loads(history_file.read_text(encoding="utf-8")) if history_file.exists() else []
        for title in matched:
            if title not in history:
                history.append(title)
        history_file.write_text(json.dumps(history), encoding="utf-8")
        print(f"本次新增 {len(matched)} 条；本次初始化采集器 1 个")
        return 0
    if arguments == ["--history"]:
        history_file = home / "history.json"
        history = json.loads(history_file.read_text(encoding="utf-8")) if history_file.exists() else []
        print(f"历史结果共 {len(history)} 条")
        for title in history:
            print(title)
        return 0
    return 2


    def test_live_source_failure_is_recorded_as_failure_not_success(self):
        archive = self.archive(fail_crawl=True)
        evidence = self.root / "live-evidence"

        completed = subprocess.run(
            [
                sys.executable, "-P", str(ACCEPTANCE_SCRIPT),
                "--archive", archive, "--evidence-dir", evidence,
                "--mode", "live", "--source-url", "https://public.test/notices",
                "--keyword", "开标",
            ], capture_output=True, text=True, encoding="utf-8", timeout=30, env=utf8_environment(),
        )

        self.assertNotEqual(0, completed.returncode)
        result = json.loads((evidence / "live-public-source.json").read_text(encoding="utf-8"))
        self.assertEqual("failed", result["status"])
        self.assertEqual("failed", result["live_public_source"])
        self.assertEqual("not_passed", result["full_issue_3_acceptance"])
        self.assertNotEqual("passed", result.get("live_public_source"))


    def test_live_url_rejects_userinfo_before_recording_or_launching(self):
        archive = self.archive(fail_crawl=True)
        evidence = self.root / "credential-evidence"

        completed = subprocess.run(
            [
                sys.executable, "-P", str(ACCEPTANCE_SCRIPT),
                "--archive", archive, "--evidence-dir", evidence,
                "--mode", "live", "--source-url",
                "https://user:plain-secret@public.test/notices",
                "--keyword", "开标",
            ], capture_output=True, text=True, encoding="utf-8", timeout=30, env=utf8_environment(),
        )

        self.assertNotEqual(0, completed.returncode)
        content = (evidence / "live-public-source.json").read_text(encoding="utf-8")
        self.assertNotIn("plain-secret", content)
        self.assertNotIn("plain-secret", completed.stderr)
        result = json.loads(content)
        self.assertEqual("failed", result["status"])
        self.assertEqual([], result["application_processes"])


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
'''


def utf8_environment():
    environment = os.environ.copy()
    environment.update({"PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"})
    return environment


@unittest.skipIf(os.name == "nt", "Python 脚本夹具仅在非 Windows 验证编排；Windows 必须运行真实打包 exe 验收")
class PortableAcceptanceCommandTest(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_directory.name)

    def tearDown(self):
        self.temporary_directory.cleanup()

    def archive(self, fail_crawl=False, fail_tray=False):
        onedir = self.root / "onedir" / "BidMonitorDesktop"
        (onedir / "_internal").mkdir(parents=True)
        (onedir / "BidMonitorDesktop.exe").write_text(FAKE_EXECUTABLE, encoding="utf-8")
        (onedir / "_internal" / "python312.dll").write_bytes(b"runtime fixture")
        if fail_tray:
            (onedir / "_internal" / "FAIL_TRAY").write_text("deterministic failure", encoding="utf-8")
        if fail_crawl:
            (onedir / "_internal" / "FAIL_CRAWL").write_text("deterministic failure", encoding="utf-8")
        archive = self.root / "delivery" / (
            "BidMonitorDesktop-1.8.0-dev.0123456789ab-windows-x64.zip"
        )
        completed = subprocess.run(
            [
                sys.executable, "-P", str(PACKAGE_SCRIPT), "build",
                "--onedir", onedir, "--output-dir", archive.parent,
                "--commit", COMMIT, "--source-date-epoch", "1767000000",
            ], capture_output=True, text=True, encoding="utf-8", timeout=20, env=utf8_environment(),
        )
        self.assertEqual(0, completed.returncode, completed.stderr)
        return archive

    def test_controlled_core_flow_uses_only_the_unpacked_executable_and_isolation(self):
        archive = self.archive()
        private_home = self.root / "runner-private"
        private_home.mkdir()
        (private_home / "user_config.json").write_text('{"secret": "must-not-read"}', encoding="utf-8")
        evidence = self.root / "evidence"
        environment = utf8_environment()
        environment.update({
            "HOME": str(private_home), "USERPROFILE": str(private_home),
            "RUNNER_PRIVATE_TOKEN": "must-not-reach-the-application",
        })

        completed = subprocess.run(
            [
                sys.executable, "-P", str(ACCEPTANCE_SCRIPT),
                "--archive", archive, "--evidence-dir", "evidence",
                "--mode", "controlled",
            ],
            capture_output=True, text=True, encoding="utf-8", timeout=30, env=environment, cwd=self.root,
        )

        self.assertEqual(0, completed.returncode, completed.stderr)
        result = json.loads((evidence / "controlled-core-flow.json").read_text(encoding="utf-8"))
        self.assertEqual("passed", result["status"])
        self.assertEqual(
            {"pystray": True, "pillow": True, "importable": True},
            result["tray_dependencies"],
        )
        self.assertEqual("not_requested", result["windows_gui_acceptance"])
        self.assertEqual("not_passed_live_pending", result["full_issue_3_acceptance"])
        self.assertEqual("not_used", result["external_network"])
        self.assertEqual("passed", result["package_verification"])
        self.assertTrue(Path(result["resolved_home"]).is_absolute())
        self.assertTrue(Path(result["resolved_config"]).is_absolute())
        self.assertEqual(Path(result["resolved_home"]), Path(result["resolved_config"]).parent)
        self.assertEqual("allowlisted_environment_and_absolute_isolated_paths", result["isolation_strategy"])
        self.assertEqual(4, len(result["application_processes"]))
        self.assertEqual([0, 0, 0, 0], [item["exit_code"] for item in result["application_processes"]])
        self.assertEqual(["--tray-dependencies"], result["application_processes"][0]["arguments"])
        self.assertEqual(1, result["crawl"]["new_count"])
        self.assertEqual(1, result["history_restart"]["total"])
        self.assertIn("无人机巡检服务采购公告", result["history_restart"]["titles"])


    def test_packaged_tray_dependency_failure_stops_acceptance_before_crawling(self):
        archive = self.archive(fail_tray=True)
        evidence = self.root / "dependency-failure-evidence"

        completed = subprocess.run(
            [
                sys.executable, "-P", str(ACCEPTANCE_SCRIPT),
                "--archive", archive, "--evidence-dir", evidence,
                "--mode", "controlled",
            ], capture_output=True, text=True, encoding="utf-8", timeout=30, env=utf8_environment(),
        )

        self.assertNotEqual(0, completed.returncode)
        result = json.loads((evidence / "controlled-core-flow.json").read_text(encoding="utf-8"))
        self.assertEqual("failed", result["status"])
        self.assertEqual(1, len(result["application_processes"]))
        self.assertEqual(["--tray-dependencies"], result["application_processes"][0]["arguments"])
        self.assertEqual(3, result["application_processes"][0]["exit_code"])
        self.assertNotIn("crawl", result)


    def test_live_source_failure_is_recorded_as_failure_not_success(self):
        archive = self.archive(fail_crawl=True)
        evidence = self.root / "live-evidence"

        completed = subprocess.run(
            [
                sys.executable, "-P", str(ACCEPTANCE_SCRIPT),
                "--archive", archive, "--evidence-dir", evidence,
                "--mode", "live", "--source-url", "https://public.test/notices",
                "--keyword", "开标",
            ], capture_output=True, text=True, encoding="utf-8", timeout=30, env=utf8_environment(),
        )

        self.assertNotEqual(0, completed.returncode)
        result = json.loads((evidence / "live-public-source.json").read_text(encoding="utf-8"))
        self.assertEqual("failed", result["status"])
        self.assertEqual("failed", result["live_public_source"])
        self.assertEqual("not_passed", result["full_issue_3_acceptance"])
        self.assertNotEqual("passed", result.get("live_public_source"))


    def test_live_url_rejects_userinfo_before_recording_or_launching(self):
        archive = self.archive(fail_crawl=True)
        evidence = self.root / "credential-evidence"

        completed = subprocess.run(
            [
                sys.executable, "-P", str(ACCEPTANCE_SCRIPT),
                "--archive", archive, "--evidence-dir", evidence,
                "--mode", "live", "--source-url",
                "https://user:plain-secret@public.test/notices",
                "--keyword", "开标",
            ], capture_output=True, text=True, encoding="utf-8", timeout=30, env=utf8_environment(),
        )

        self.assertNotEqual(0, completed.returncode)
        content = (evidence / "live-public-source.json").read_text(encoding="utf-8")
        self.assertNotIn("plain-secret", content)
        self.assertNotIn("plain-secret", completed.stderr)
        result = json.loads(content)
        self.assertEqual("failed", result["status"])
        self.assertEqual([], result["application_processes"])


if __name__ == "__main__":
    unittest.main()
