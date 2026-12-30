import copy
import hashlib
import http.client
import io
import json
import sqlite3
import sys
import tempfile
import threading
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

from apps.desktop.bidmonitor_desktop.application import DesktopApplication
from apps.desktop.bidmonitor_desktop.browser import SystemChromeAdapter
from apps.desktop.bidmonitor_desktop.crawler.base import BaseCrawler
from apps.desktop.bidmonitor_desktop.storage.storage import BidInfo
from apps.desktop.bidmonitor_desktop.updates import (
    GitHubReleasesAdapter, InvalidReleaseResponse, UpdateNetworkError,
)
from apps.desktop.bidmonitor_desktop.version import BuildVersion


class StaticCrawler:
    name = "确定性公开来源"
    last_status = "ok"
    last_error = ""

    def crawl(self, stop_event=None):
        return [BidInfo(
            title="无人机巡检服务采购公告",
            url="https://example.test/notices/1",
            publish_date="2026-12-29",
            source=self.name,
        )]


class BlockingCrawler:
    name = "可停止来源"
    last_status = "ok"
    last_error = ""

    def __init__(self):
        self.started = threading.Event()

    def crawl(self, stop_event=None):
        self.started.set()
        stop_event.wait(5)
        return []


class StaticUpdateAdapter:
    def __init__(self, release=None, error=None):
        self.release = release
        self.error = error
        self.calls = 0
        self.opened = []
        self.downloads = []
        self.launched = []
        self.installer_content = b"deterministic real installer payload"

    def fetch_latest_release(self):
        self.calls += 1
        if self.error is not None:
            raise self.error
        return copy.deepcopy(self.release)

    def open_release(self, url):
        self.opened.append(url)
        return True

    def download_installer(self, url, destination, expected_size):
        self.downloads.append((url, Path(destination), expected_size))
        Path(destination).write_bytes(self.installer_content)

    def launch_installer(self, installer):
        self.launched.append(Path(installer))
        return True


class DesktopApplicationTest(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.home = Path(self.temporary_directory.name)
        self.applications = []
        self.workers = []

    def tearDown(self):
        for application in self.applications:
            application.stop()
            application.close()
        for worker in self.workers:
            worker.join(10)
            self.assertFalse(worker.is_alive(), "run_once 工作线程未在 10 秒内停止")
        self.temporary_directory.cleanup()

    def application(self, crawler_factory=None, config_file=None, database_file=None,
                    update_adapter=None, build_version=None):
        application = DesktopApplication(
            home=self.home,
            config_file=config_file,
            database_file=database_file,
            crawler_factory=crawler_factory or (lambda config: [StaticCrawler()]),
            update_adapter=update_adapter,
            build_version=build_version,
        )
        self.applications.append(application)
        return application

    def config(self):
        return {
            "keywords": "无人机,巡检",
            "exclude": "",
            "must_contain": "",
            "interval": 20,
            "enabled_sites": [],
            "custom_sites": [],
            "use_selenium": False,
            "contacts": [],
            "email_enabled": False,
            "sms_enabled": False,
            "wechat_enabled": False,
            "voice_enabled": False,
            "ai": {"enable": False},
        }

    def test_version_identity_is_shared_and_development_build_has_full_commit(self):
        application = self.application()

        version = application.version_info()

        self.assertEqual("1.8.0", version["version"])
        self.assertEqual("1.8.0-dev", version["display_version"])
        self.assertEqual("development", version["release_channel"])
        self.assertTrue(version["development"])
        self.assertRegex(version["commit"], r"^[0-9a-f]{40}$")
        self.assertEqual(
            f"招标信息监控系统 · 1.8.0-dev · 开发构建 · {version['commit']}",
            version["window_title"],
        )

    def test_frozen_application_reads_the_same_packaged_version_and_full_commit(self):
        executable = self.home / "BidMonitorDesktop.exe"
        executable.write_bytes(b"fixture")
        commit = "0123456789abcdef0123456789abcdef01234567"
        executable.with_name("BUILD-INFO.json").write_text(json.dumps({
            "version": "1.8.0-dev",
            "base_version": "1.8.0",
            "release_channel": "development",
            "commit": commit,
        }), encoding="utf-8")

        with patch.object(sys, "frozen", True, create=True), \
                patch.object(sys, "executable", str(executable)):
            application = DesktopApplication(home=self.home)
            self.applications.append(application)
            version = application.version_info()

        self.assertEqual("1.8.0", version["version"])
        self.assertEqual("1.8.0-dev", version["display_version"])
        self.assertEqual(commit, version["commit"])
        self.assertIn(commit, version["window_title"])

    def test_corrupt_frozen_build_metadata_degrades_without_startup_traceback(self):
        executable = self.home / "BidMonitorDesktop.exe"
        executable.write_bytes(b"fixture")
        build_info = executable.with_name("BUILD-INFO.json")
        for content in ("[]", '{"commit": 123}', "{not-json"):
            with self.subTest(content=content):
                build_info.write_text(content, encoding="utf-8")
                with patch.object(sys, "frozen", True, create=True), \
                        patch.object(sys, "executable", str(executable)):
                    application = DesktopApplication(home=self.home)
                    self.applications.append(application)
                    version = application.version_info()

                self.assertEqual("", version["commit"])
                self.assertEqual("1.8.0-dev", version["display_version"])
                self.assertIn("提交未知", version["window_title"])

    @staticmethod
    def release(version="v1.8.1", notes="修复来源状态并改进 Windows 便携包。"):
        return {
            "tag_name": version,
            "body": notes,
            "html_url": (
                "https://github.com/wangyongjing0128/BidMonitor-AI/"
                f"releases/tag/{version}"
            ),
        }

    def test_manual_check_finds_release_notes_and_download_requires_consent(self):
        adapter = StaticUpdateAdapter(release=self.release())
        application = self.application(update_adapter=adapter)

        self.assertEqual(0, adapter.calls)
        self.assertEqual(0, adapter.calls, application.version_info())
        result = application.check_for_updates()

        self.assertEqual(1, adapter.calls)
        self.assertEqual("update_available", result["status"])
        self.assertEqual("1.8.0-dev", result["current_version"])
        self.assertEqual("1.8.1", result["latest_version"])
        self.assertEqual("修复来源状态并改进 Windows 便携包。", result["release_notes"])
        self.assertEqual(self.release()["html_url"], result["release_url"])
        self.assertIn("发现新版本", result["message"])
        self.assertIn("1.8.1", result["message"])
        self.assertFalse(application.open_update_download())
        self.assertFalse(application.open_update_download(consent=False))
        self.assertEqual([], adapter.opened)
        self.assertTrue(application.open_update_download(
            consent=True, release_url=result["release_url"]))
        self.assertEqual([self.release()["html_url"]], adapter.opened)


    def test_installer_download_and_launch_require_separate_consent_and_valid_sha256(self):
        content = b"deterministic signed-or-unsigned Windows installer bytes"
        release = self.release("v1.8.1")
        name = "BidMonitorDesktop-Setup-1.8.1.0123456789ab-windows-x64.exe"
        release["assets"] = [{
            "name": name,
            "browser_download_url": (
                "https://github.com/wangyongjing0128/BidMonitor-AI/"
                f"releases/download/v1.8.1/{name}"
            ),
            "size": len(content),
            "digest": "sha256:" + hashlib.sha256(content).hexdigest(),
        }]
        adapter = StaticUpdateAdapter(release=release)
        adapter.installer_content = content
        application = self.application(update_adapter=adapter)
        checked = application.check_for_updates()
        self.assertEqual("update_available", checked["status"])
        self.assertTrue(checked["installer_available"])
        downloads = self.home / "downloads"

        self.assertEqual(
            "consent_required",
            application.download_update_installer(downloads)["status"],
        )
        self.assertEqual([], adapter.downloads)
        downloaded = application.download_update_installer(
            downloads, consent=True, release_url=checked["release_url"])
        installer = Path(downloaded["installer_file"])
        self.assertEqual("installer_ready", downloaded["status"])
        self.assertEqual(content, installer.read_bytes())
        self.assertEqual(hashlib.sha256(content).hexdigest(), downloaded["sha256"])
        self.assertEqual(1, len(adapter.downloads))
        self.assertFalse(application.run_update_installer(installer))
        self.assertFalse(application.run_update_installer(
            installer, consent=False, release_url=checked["release_url"]))
        self.assertEqual([], adapter.launched)

        self.assertTrue(application.run_update_installer(
            installer, consent=True, release_url=checked["release_url"]))
        self.assertEqual([installer], adapter.launched)

        installer.write_bytes(b"tampered installer")
        self.assertFalse(application.run_update_installer(
            installer, consent=True, release_url=checked["release_url"]))
        self.assertEqual(1, len(adapter.launched))

    def test_download_consent_is_bound_to_the_exact_release_url_user_confirmed(self):
        adapter = StaticUpdateAdapter(release=self.release("v1.8.1"))
        application = self.application(update_adapter=adapter)
        first = application.check_for_updates()
        adapter.release = self.release("v1.8.2")
        second = application.check_for_updates()

        self.assertFalse(application.open_update_download(
            consent=True, release_url=first["release_url"]))
        self.assertEqual([], adapter.opened)
        self.assertTrue(application.open_update_download(
            consent=True, release_url=second["release_url"]))
        self.assertEqual([second["release_url"]], adapter.opened)

    def test_fork_release_url_accepts_equivalent_percent_encoding_only(self):
        release = self.release("v1.8.1+build")
        release["html_url"] = (
            "https://github.com/wangyongjing0128/BidMonitor-AI/"
            "releases/tag/v1.8.1%2Bbuild"
        )
        adapter = StaticUpdateAdapter(release=release)
        application = self.application(update_adapter=adapter)

        result = application.check_for_updates()

        self.assertEqual("update_available", result["status"])
        self.assertEqual("1.8.1", result["latest_version"])
        self.assertTrue(application.open_update_download(
            consent=True, release_url=release["html_url"]))
        self.assertEqual([release["html_url"]], adapter.opened)

    def test_update_network_failure_is_real_and_clears_stale_download_consent(self):
        adapter = StaticUpdateAdapter(release=self.release())
        application = self.application(update_adapter=adapter)
        self.assertEqual("update_available", application.check_for_updates()["status"])

        adapter.error = UpdateNetworkError("确定性 DNS 失败")
        result = application.check_for_updates()

        self.assertEqual("network_error", result["status"])
        self.assertNotEqual("no_update", result["status"])
        self.assertIn("网络", result["message"])
        self.assertIn("无法确认是否有新版本", result["message"])
        self.assertIn("确定性 DNS 失败", result["error"])
        self.assertFalse(application.open_update_download(consent=True))
        self.assertEqual([], adapter.opened)

    def test_invalid_update_responses_are_distinct_and_cannot_open_a_download(self):
        upstream = self.release()
        upstream["html_url"] = "https://github.com/zhiqianzheng/BidMonitor-AI/releases/tag/v1.8.1"
        cases = (
            ("adapter json", None, InvalidReleaseResponse("确定性 JSON 非法")),
            ("not an object", [], None),
            ("bad version", self.release("v1.8.0.1"), None),
            ("bad notes", self.release(notes={"unexpected": True}), None),
            ("upstream page", upstream, None),
        )
        for name, release, error in cases:
            with self.subTest(name=name):
                adapter = StaticUpdateAdapter(release=release, error=error)
                application = self.application(update_adapter=adapter)

                result = application.check_for_updates()

                self.assertEqual("invalid_response", result["status"])
                self.assertNotEqual("no_update", result["status"])
                self.assertIn("非法响应", result["message"])
                self.assertIn("无法确认是否有新版本", result["message"])
                self.assertTrue(result["error"])
                self.assertFalse(application.open_update_download(consent=True))
                self.assertEqual([], adapter.opened)

    def test_update_comparison_distinguishes_no_update_development_and_numeric_versions(self):
        cases = (
            (True, "v1.8.0-dev", "no_update"),
            (True, "v1.8.0", "update_available"),
            (False, "v1.8.0", "no_update"),
            (False, "v1.7.9", "no_update"),
            (False, "v1.10.0", "update_available"),
            (False, "v1.8.0-rc.2", "no_update"),
            (True, "v1.8.0-rc.2", "update_available"),
        )
        for development, latest, expected in cases:
            with self.subTest(development=development, latest=latest):
                adapter = StaticUpdateAdapter(release=self.release(latest))
                application = self.application(
                    update_adapter=adapter,
                    build_version=BuildVersion(
                        commit="0123456789abcdef0123456789abcdef01234567",
                        development=development,
                    ),
                )

                self.assertEqual(0, adapter.calls)
                result = application.check_for_updates()

                self.assertEqual(expected, result["status"])
                self.assertEqual(latest.lstrip("vV"), result["latest_version"])
                if expected == "no_update":
                    self.assertIn("没有发现新版本", result["message"])
                    self.assertFalse(application.open_update_download(consent=True))
                    self.assertEqual([], adapter.opened)

    def test_production_update_adapter_uses_only_fork_with_deterministic_transport(self):
        requests = []
        opened = []

        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *arguments):
                return False

            def read(self, limit=-1):
                return json.dumps(
                    self_release, ensure_ascii=False,
                ).encode("utf-8")[:limit]

        self_release = self.release("v1.8.1", "确定性中文更新说明")

        def transport(request, timeout):
            requests.append((request, timeout))
            return Response()

        adapter = GitHubReleasesAdapter(
            transport=transport,
            opener=lambda url, new=0: opened.append((url, new)) or True,
        )
        application = self.application(update_adapter=adapter)

        self.assertEqual([], requests)
        application.version_info()
        self.assertEqual([], requests)
        result = application.check_for_updates()

        self.assertEqual("update_available", result["status"])
        self.assertEqual("确定性中文更新说明", result["release_notes"])
        self.assertEqual(1, len(requests))
        request, timeout = requests[0]
        self.assertEqual(
            "https://api.github.com/repos/wangyongjing0128/BidMonitor-AI/releases/latest",
            request.full_url,
        )
        self.assertEqual(10, timeout)
        self.assertEqual("application/vnd.github+json", request.get_header("Accept"))
        self.assertEqual([], opened)
        self.assertTrue(application.open_update_download(
            consent=True, release_url=result["release_url"]))
        self.assertEqual([(self_release["html_url"], 2)], opened)


    def test_production_installer_adapter_streams_verified_asset_and_starts_without_arguments(self):
        content = b"production-adapter-installer-fixture"
        name = "BidMonitorDesktop-Setup-1.8.1.0123456789ab-windows-x64.exe"
        release = self.release("v1.8.1")
        release["assets"] = [{
            "name": name,
            "browser_download_url": (
                "https://github.com/wangyongjing0128/BidMonitor-AI/"
                f"releases/download/v1.8.1/{name}"
            ),
            "size": len(content),
            "digest": "sha256:" + hashlib.sha256(content).hexdigest(),
        }]
        requests = []

        def transport(request, timeout):
            requests.append(request.full_url)
            if request.full_url.endswith("/releases/latest"):
                return io.BytesIO(json.dumps(release).encode("utf-8"))
            return io.BytesIO(content)

        adapter = GitHubReleasesAdapter(transport=transport)
        application = self.application(update_adapter=adapter)
        checked = application.check_for_updates()
        downloaded = application.download_update_installer(
            self.home / "production-download", consent=True,
            release_url=checked["release_url"])
        installer = Path(downloaded["installer_file"])
        self.assertEqual(content, installer.read_bytes())
        self.assertEqual([release["assets"][0]["browser_download_url"]], requests[1:])

        with patch("os.startfile", create=True) as startfile:
            self.assertTrue(application.run_update_installer(
                installer, consent=True, release_url=checked["release_url"]))
        startfile.assert_called_once_with(str(installer))

        with self.assertRaises(InvalidReleaseResponse):
            adapter.download_installer(
                "https://example.test/installer.exe", self.home / "evil.exe", len(content))

        class NonBytesResponse:
            def __enter__(self):
                return self
            def __exit__(self, *arguments):
                return False
            def read(self, limit):
                return "not bytes"

        bad_adapter = GitHubReleasesAdapter(transport=lambda request, timeout: NonBytesResponse())
        with self.assertRaises(InvalidReleaseResponse):
            bad_adapter.download_installer(
                release["assets"][0]["browser_download_url"],
                self.home / "not-bytes.exe", len(content))

    def test_production_adapter_maps_transport_and_malformed_json_without_network(self):
        cases = (
            (OSError("确定性传输失败"), "network_error", "确定性传输失败"),
            (b"{not-json", "invalid_response", "UTF-8 JSON"),
            (b"[]", "invalid_response", "不是对象"),
        )
        for response_or_error, expected_status, expected_error in cases:
            with self.subTest(expected_status=expected_status, response=response_or_error):
                class Response:
                    def __enter__(self):
                        return self

                    def __exit__(self, *arguments):
                        return False

                    def read(self, limit=-1):
                        return response_or_error[:limit]

                def transport(request, timeout):
                    if isinstance(response_or_error, Exception):
                        raise response_or_error
                    return Response()

                application = self.application(
                    update_adapter=GitHubReleasesAdapter(transport=transport))
                result = application.check_for_updates()

                self.assertEqual(expected_status, result["status"])
                self.assertIn(expected_error, result["error"])
                self.assertIn("无法确认是否有新版本", result["message"])

    def test_http_protocol_failure_and_non_bytes_response_stay_in_four_result_contract(self):
        class IncompleteResponse:
            def __enter__(self):
                return self

            def __exit__(self, *arguments):
                return False

            def read(self, limit=-1):
                raise http.client.IncompleteRead(b"partial", 100)

        class TextResponse:
            def __enter__(self):
                return self

            def __exit__(self, *arguments):
                return False

            def read(self, limit=-1):
                return "not bytes"

        cases = (
            (IncompleteResponse(), "network_error"),
            (TextResponse(), "invalid_response"),
        )
        for response, expected_status in cases:
            with self.subTest(expected_status=expected_status):
                application = self.application(
                    update_adapter=GitHubReleasesAdapter(
                        transport=lambda request, timeout: response))

                result = application.check_for_updates()

                self.assertEqual(expected_status, result["status"])
                self.assertIn("无法确认是否有新版本", result["message"])
                self.assertTrue(result["error"])

    def test_http_error_is_a_truthful_request_failure_not_no_update(self):
        def transport(request, timeout):
            raise urllib.error.HTTPError(
                request.full_url, 503, "Service Unavailable", None, None)

        application = self.application(
            update_adapter=GitHubReleasesAdapter(transport=transport))
        result = application.check_for_updates()

        self.assertEqual("network_error", result["status"])
        self.assertIn("HTTP 503", result["error"])
        self.assertIn("请求失败", result["message"])
        self.assertNotIn("网络失败", result["message"])
        self.assertNotEqual("no_update", result["status"])

    def test_registered_source_is_crawled_and_available_in_history(self):
        application = self.application()
        application.save_config(self.config())
        saved = application.register_source(
            "确定性公开来源", "https://example.test/notices")

        result = application.run_once(application.snapshot())
        total, rows = application.query_history()

        self.assertEqual("确定性公开来源", saved["custom_sites"][0]["name"])
        self.assertEqual(1, result["new_count"])
        self.assertEqual(1, total)
        self.assertEqual("无人机巡检服务采购公告", rows[0]["title"])
        export_file = self.home / "history.csv"
        self.assertEqual(1, application.export_history(export_file))
        self.assertIn("无人机巡检服务采购公告", export_file.read_text(encoding="utf-8-sig"))

        application.close()
        restarted = self.application()
        total_after_restart, rows_after_restart = restarted.query_history()
        self.assertEqual(1, total_after_restart)
        self.assertEqual(rows[0]["url"], rows_after_restart[0]["url"])

    def test_empty_sources_return_actionable_error_before_adapter_or_storage(self):
        factory_calls = []

        def factory(config):
            factory_calls.append(config)
            return []

        application = self.application(crawler_factory=factory)
        application.save_config(self.config())

        result = application.run_once(application.snapshot())

        self.assertEqual("NO_VALID_SOURCES", result["error_code"])
        self.assertEqual(0, result["new_count"])
        self.assertEqual(0, result["total_crawlers"])
        self.assertIn("网站源管理", result["source_error"])
        self.assertIn("添加并保存自定义网站，或启用内置网站", result["source_error"])
        self.assertEqual([], factory_calls)
        self.assertFalse(application.database_file.exists())

    def test_source_status_distinguishes_registered_and_verified_sources(self):
        application = DesktopApplication(
            home=self.home,
            crawler_factory=lambda config: [StaticCrawler()],
            clock=lambda: "2026-12-29T10:00:00+00:00",
        )
        self.applications.append(application)
        application.save_config(self.config())
        application.register_source("确定性公开来源", "https://example.test/notices")

        before = application.source_status()
        application.run_once(application.snapshot())
        after = application.source_status()

        self.assertEqual(1, before["registered_count"])
        self.assertEqual(1, before["selected_count"])
        self.assertEqual(0, before["verified_count"])
        self.assertEqual("unverified", before["sources"][0]["state"])
        self.assertIsNone(before["sources"][0]["last_verified_at"])
        self.assertIn("已登记来源 1 个", before["summary"])
        self.assertIn("已验证来源 0 个", before["summary"])
        self.assertIn("不代表实际可用或完整覆盖", before["summary"])
        self.assertEqual(1, after["verified_count"])
        self.assertEqual("verified", after["sources"][0]["state"])
        self.assertEqual(
            "2026-12-29T10:00:00+00:00",
            after["sources"][0]["last_attempt_at"],
        )
        self.assertEqual(
            "2026-12-29T10:00:00+00:00",
            after["sources"][0]["last_verified_at"],
        )
        restarted = DesktopApplication(home=self.home)
        self.applications.append(restarted)
        self.assertEqual(after, restarted.source_status())

    def test_real_time_failure_is_visible_without_refreshing_verification(self):
        class FlakyCrawler(StaticCrawler):
            def __init__(self):
                self.calls = 0

            def crawl(self, stop_event=None):
                self.calls += 1
                if self.calls == 1:
                    return super().crawl(stop_event=stop_event)
                self.last_status = "fetch_failed"
                self.last_error = "确定性实时失败"
                return None

        times = iter(("2026-12-29T10:00:00+00:00", "2026-12-29T11:00:00+00:00"))
        crawler = FlakyCrawler()
        application = DesktopApplication(
            home=self.home,
            crawler_factory=lambda config: [crawler],
            clock=lambda: next(times),
        )
        self.applications.append(application)
        application.save_config(self.config())
        application.register_source("确定性公开来源", "https://example.test/notices")
        application.run_once(application.snapshot())
        verified = application.source_status()["sources"][0]

        failed_result = application.run_once(application.snapshot())
        failed = application.source_status()

        self.assertEqual(1, len(failed_result["failed_sites"]))
        self.assertEqual("failed", failed["sources"][0]["state"])
        self.assertEqual("2026-12-29T10:00:00+00:00", verified["last_verified_at"])
        self.assertEqual(verified["last_verified_at"], failed["sources"][0]["last_verified_at"])
        self.assertEqual("2026-12-29T11:00:00+00:00", failed["sources"][0]["last_attempt_at"])
        self.assertEqual("确定性实时失败", failed["sources"][0]["last_error"])
        self.assertIn("最近来源失败 1 个", failed["summary"])
        self.assertIn("最近采集失败", failed["sources"][0]["message"])
        self.assertIn("最近验证", failed["sources"][0]["message"])

    def test_partial_collection_is_visible_and_is_not_a_new_verification(self):
        class PartialCrawler(StaticCrawler):
            name = "部分来源"
            last_status = "partial"
            last_error = "只读取到部分公告"

            def crawl(self, stop_event=None):
                return [BidInfo(
                    title="无人机备件采购公告",
                    url="https://example.test/notices/partial",
                    publish_date="2026-12-29",
                    source=self.name,
                )]

        application = DesktopApplication(
            home=self.home,
            crawler_factory=lambda config: [StaticCrawler(), PartialCrawler()],
            clock=lambda: "2026-12-29T12:00:00+00:00",
        )
        self.applications.append(application)
        application.save_config(self.config())
        application.register_source("确定性公开来源", "https://example.test/notices")
        application.register_source("部分来源", "https://example.test/partial")

        result = application.run_once(application.snapshot())
        status = application.source_status()
        by_name = {source["name"]: source for source in status["sources"]}

        self.assertEqual(2, result["new_count"])
        self.assertEqual(2, status["registered_count"])
        self.assertEqual(1, status["verified_count"])
        self.assertEqual("partial", status["collection_state"])
        self.assertEqual("verified", by_name["确定性公开来源"]["state"])
        self.assertEqual("partial", by_name["部分来源"]["state"])
        self.assertIsNone(by_name["部分来源"]["last_verified_at"])
        self.assertEqual("只读取到部分公告", by_name["部分来源"]["last_error"])
        self.assertIn("最近部分采集 1 个", status["summary"])
        self.assertIn("结果可能不完整", status["summary"])
        self.assertIn("部分采集", by_name["部分来源"]["message"])

    def test_normal_collection_completes_without_system_chrome(self):
        class MissingChrome:
            def detect(self):
                return {
                    "available": False,
                    "system_chrome_installed": False,
                    "chrome_path": None,
                    "selenium_available": False,
                    "code": "NO_CHROME",
                    "message": "未检测到系统 Chrome；普通采集无需 Chrome。",
                    "download_url": "https://www.google.cn/chrome/",
                }

        application = DesktopApplication(
            home=self.home,
            crawler_factory=lambda config: [StaticCrawler()],
            browser_adapter=MissingChrome(),
            clock=lambda: "2026-12-29T13:00:00+00:00",
        )
        self.applications.append(application)
        application.save_config(self.config())
        application.register_source("确定性公开来源", "https://example.test/notices")

        browser = application.browser_status()
        result = application.run_once(application.snapshot())

        self.assertFalse(browser["available"])
        self.assertEqual("NO_CHROME", browser["code"])
        self.assertIn("系统 Chrome", browser["message"])
        self.assertEqual(1, result["new_count"])
        self.assertEqual("", result["source_error"])
        self.assertEqual(1, application.source_status()["verified_count"])

    def test_browser_collection_reports_missing_chrome_before_adapter_execution(self):
        factory_calls = []

        class MissingChrome:
            def detect(self):
                return {
                    "available": False, "system_chrome_installed": False,
                    "chrome_path": None, "selenium_available": False,
                    "code": "NO_CHROME",
                    "message": "未检测到系统 Chrome；普通采集无需 Chrome。",
                    "download_url": "https://www.google.cn/chrome/",
                }

        application = DesktopApplication(
            home=self.home,
            crawler_factory=lambda config: factory_calls.append(config),
            browser_adapter=MissingChrome(),
        )
        self.applications.append(application)
        config = self.config()
        config["use_selenium"] = True
        application.save_config(config)
        application.register_source("浏览器来源", "https://example.test/browser")

        result = application.run_once(application.snapshot())

        self.assertEqual("BROWSER_UNAVAILABLE", result["error_code"])
        self.assertIn("系统 Chrome", result["source_error"])
        self.assertIn("普通采集", result["source_error"])
        self.assertIn("关闭浏览器模式", result["source_error"])
        self.assertEqual([], factory_calls)
        self.assertFalse(application.database_file.exists())
        self.assertEqual(0, application.source_status()["verified_count"])

    def test_chrome_download_page_requires_explicit_user_consent(self):
        opened = []
        browser = SystemChromeAdapter(opener=lambda url: opened.append(url) or True)
        application = DesktopApplication(home=self.home, browser_adapter=browser)
        self.applications.append(application)

        self.assertFalse(application.open_chrome_download())
        self.assertFalse(application.open_chrome_download(consent=False))
        self.assertEqual([], opened)
        self.assertTrue(application.open_chrome_download(consent=True))
        self.assertEqual(["https://www.google.cn/chrome/"], opened)

    def test_builtin_source_verification_uses_stable_source_identity(self):
        class BuiltinCrawler(StaticCrawler):
            name = "chinabidding"

        application = self.application(crawler_factory=lambda config: [BuiltinCrawler()])
        config = self.config()
        config["enabled_sites"] = ["chinabidding"]
        application.save_config(config)

        result = application.run_once(application.snapshot())
        status = application.source_status()

        self.assertEqual(1, result["new_count"])
        self.assertEqual("builtin:chinabidding", status["sources"][0]["source_id"])
        self.assertEqual("中国采购与招标网", status["sources"][0]["name"])
        self.assertEqual("verified", status["sources"][0]["state"])
        self.assertEqual(1, status["verified_count"])

    def test_public_preflight_rejects_empty_sources_without_starting_a_run(self):
        factory_calls = []
        application = self.application(
            crawler_factory=lambda config: factory_calls.append(config))
        application.save_config(self.config())

        error = application.validate_run(application.snapshot())

        self.assertEqual("NO_VALID_SOURCES", error["error_code"])
        self.assertIn("网站源管理", error["source_error"])
        self.assertEqual([], factory_calls)
        self.assertFalse(application.database_file.exists())
        application.register_source("确定性公开来源", "https://example.test/notices")
        self.assertIsNone(application.validate_run(application.snapshot()))
        self.assertEqual([], factory_calls)
        self.assertFalse(application.database_file.exists())

    def test_builtin_browser_partial_load_never_becomes_verified(self):
        class PartialBrowser:
            last_status = "partial_load"
            last_error = "动态公告列表未确认加载完成"

            def fetch(self, url, stop_event=None):
                return "<html><body>已加载部分内容</body></html>"

        class BrowserBuiltinCrawler(BaseCrawler):
            name = "chinabidding"

            def get_list_urls(self):
                return ["https://example.test/dynamic"]

            def parse(self, html):
                return [BidInfo(
                    title="无人机动态页面采购公告",
                    url="https://example.test/dynamic/1",
                    publish_date="2026-12-29",
                    source=self.name,
                )]

        class AvailableBrowser:
            def detect(self):
                return {
                    "available": True, "system_chrome_installed": True,
                    "chrome_path": "C:/deterministic/chrome.exe",
                    "selenium_available": True, "code": "OK",
                    "message": "确定性浏览器环境",
                    "download_url": "https://www.google.cn/chrome/",
                }

        def factory(config):
            crawler = BrowserBuiltinCrawler(config)
            crawler._browser = PartialBrowser()
            return [crawler]

        application = DesktopApplication(
            home=self.home, crawler_factory=factory, browser_adapter=AvailableBrowser(),
            clock=lambda: "2026-12-29T14:00:00+00:00",
        )
        self.applications.append(application)
        config = self.config()
        config.update({"enabled_sites": ["chinabidding"], "use_selenium": True})
        application.save_config(config)

        result = application.run_once(application.snapshot())
        status = application.source_status()

        self.assertEqual(1, result["new_count"])
        self.assertEqual("partial_load", result["failed_sites"][0]["status"])
        self.assertEqual("partial", status["collection_state"])
        self.assertEqual(0, status["verified_count"])
        self.assertIsNone(status["sources"][0]["last_verified_at"])
        self.assertIn("动态公告列表未确认加载完成", status["sources"][0]["message"])

    def test_invalid_registered_sources_keep_identity_and_actionable_reasons(self):
        application = self.application()
        config = self.config()
        config["enabled_sites"] = ["unknown-legacy-source"]
        config["custom_sites"] = [{"name": "旧损坏来源", "url": "https://"}]
        application.save_config(config)

        error = application.validate_run(application.snapshot())
        status = application.source_status()

        self.assertEqual("NO_VALID_SOURCES", error["error_code"])
        self.assertIn("unknown-legacy-source", error["source_error"])
        self.assertIn("未识别的网站标识", error["source_error"])
        self.assertIn("旧损坏来源", error["source_error"])
        self.assertIn("列表页 URL 无效", error["source_error"])
        self.assertEqual(2, status["registered_count"])
        self.assertEqual(0, status["valid_count"])
        self.assertEqual(0, status["verified_count"])
        self.assertEqual({"invalid"}, {source["state"] for source in status["sources"]})
        self.assertTrue(all(source["message"].startswith("来源配置无效：")
                            for source in status["sources"]))
        self.assertIn("已登记来源 2 个（有效 0 个）", status["summary"])

    def test_same_name_sources_are_attributed_by_stable_source_id(self):
        class SecondIdentifiedCrawler(StaticCrawler):
            name = "同名来源"
            source_id = "custom:https://example.test/two"
            source_url = "https://example.test/two"

        application = self.application(
            crawler_factory=lambda config: [SecondIdentifiedCrawler()])
        application.save_config(self.config())
        application.register_source("同名来源", "https://example.test/one")
        application.register_source("同名来源", "https://example.test/two")

        application.run_once(application.snapshot())
        status = application.source_status()
        by_url = {source["url"]: source for source in status["sources"]}

        self.assertEqual("unverified", by_url["https://example.test/one"]["state"])
        self.assertEqual("verified", by_url["https://example.test/two"]["state"])
        self.assertEqual(1, status["verified_count"])

    def test_run_uses_an_explicit_snapshot_of_one_source(self):
        observed_configs = []

        def factory(config):
            observed_configs.append(copy.deepcopy(config))
            return [StaticCrawler()]

        application = self.application(crawler_factory=factory)
        config = self.config()
        config["custom_sites"] = [{
            "name": "快照来源", "url": "https://snapshot.test/notices",
        }]
        snapshot = application.snapshot(config)
        config["keywords"] = "已修改关键词"
        config["custom_sites"][0]["url"] = "https://changed.test/notices"

        application.run_once(snapshot)

        self.assertEqual(["无人机", "巡检"], observed_configs[0]["keywords"])
        self.assertEqual([{
            "name": "快照来源", "url": "https://snapshot.test/notices",
        }], observed_configs[0]["custom_sites"])
        self.assertEqual([], observed_configs[0]["crawler"]["enabled_sites"])
        self.assertNotIn("_legacy_email", snapshot.config())
        self.assertNotIn("_legacy_email", observed_configs[0])

    def test_source_replacement_validates_and_preserves_existing_configuration(self):
        application = self.application()
        original = self.config()
        original["theme"] = {"mode": "color", "accent": "#123456"}
        application.save_config(original)
        before = application.config_file.read_bytes()

        with self.assertRaisesRegex(ValueError, "列表页 URL 无效"):
            application.save_sources([], [{"name": "空主机", "url": "https://"}])
        with self.assertRaisesRegex(ValueError, "该来源 URL 已登记"):
            application.save_sources([], [
                {"name": "来源一", "url": "https://duplicate.test/notices"},
                {"name": "来源二", "url": "https://duplicate.test/notices"},
            ])
        self.assertEqual(before, application.config_file.read_bytes())

        saved = application.save_sources(
            ["chinabidding"],
            [{"name": "GUI 来源", "url": "https://gui.test/notices"}],
        )

        self.assertEqual(["chinabidding"], saved["enabled_sites"])
        self.assertEqual("GUI 来源", saved["custom_sites"][0]["name"])
        self.assertEqual(original["keywords"], saved["keywords"])
        self.assertEqual(original["theme"], saved["theme"])

    def test_pre_stopped_run_token_prevents_adapter_execution(self):
        calls = []

        class CountingCrawler(StaticCrawler):
            def crawl(self, stop_event=None):
                calls.append("crawl")
                return super().crawl(stop_event=stop_event)

        application = self.application(crawler_factory=lambda config: [CountingCrawler()])
        application.save_config(self.config())
        application.register_source("预停止来源", "https://pre-stop.test/notices")
        stop_event = threading.Event()
        stop_event.set()

        result = application.run_once(application.snapshot(), stop_event=stop_event)

        self.assertTrue(result["stopped"])
        self.assertEqual(0, result["new_count"])
        self.assertEqual([], calls)
        self.assertEqual((0, []), application.query_history())

    def test_stop_interrupts_the_active_crawler_and_is_idempotent(self):
        crawler = BlockingCrawler()
        application = self.application(crawler_factory=lambda config: [crawler])
        application.save_config(self.config())
        application.register_source("可停止来源", "https://stop.test/notices")
        outcome = {}
        worker = threading.Thread(
            target=lambda: outcome.setdefault(
                "result", application.run_once(application.snapshot())),
            daemon=True,
        )
        self.workers.append(worker)
        worker.start()
        self.assertTrue(crawler.started.wait(10))

        application.stop()
        application.stop()
        worker.join(10)

        self.assertFalse(worker.is_alive())
        self.assertTrue(outcome["result"]["stopped"])
        self.assertEqual(0, outcome["result"]["new_count"])

    def test_adapter_initialization_failure_does_not_block_a_later_run(self):
        attempts = []

        def factory(config):
            attempts.append(config)
            if len(attempts) == 1:
                raise RuntimeError("确定性 Adapter 初始化失败")
            return [StaticCrawler()]

        application = self.application(crawler_factory=factory)
        application.save_config(self.config())
        application.register_source("异常恢复来源", "https://recovery.test/notices")

        with self.assertRaisesRegex(RuntimeError, "确定性 Adapter 初始化失败"):
            application.run_once(application.snapshot())
        result = application.run_once(application.snapshot())
        total, rows = application.query_history()

        self.assertEqual(2, len(attempts))
        self.assertEqual(1, result["new_count"])
        self.assertEqual(1, total)
        self.assertEqual("无人机巡检服务采购公告", rows[0]["title"])

    def test_storage_initialization_failure_does_not_block_a_later_run(self):
        application = self.application()
        application.save_config(self.config())
        application.register_source("重试来源", "https://retry.test/notices")
        application.database_file.mkdir(parents=True)
        with self.assertRaises(sqlite3.Error):
            application.run_once(application.snapshot())

        application.database_file.rmdir()
        result = application.run_once(application.snapshot())

        self.assertEqual(1, result["new_count"])

    def test_legacy_gui_json_is_read_without_modification(self):
        config_file = self.home / "user_config.json"
        config_file.write_text(
            '{\n'
            '  "keywords": "无人机,巡检",\n'
            '  "enabled_sites": [],\n'
            '  "custom_sites": [{"name": "旧来源", "url": "https://legacy.test/list"}],\n'
            '  "ai": {"enable": false}\n'
            '}\n',
            encoding="utf-8",
        )
        before = hashlib.sha256(config_file.read_bytes()).digest()
        application = self.application(config_file=config_file)

        snapshot = application.snapshot()

        self.assertEqual(["无人机", "巡检"], snapshot.config()["keywords"])
        self.assertEqual("旧来源", snapshot.config()["custom_sites"][0]["name"])
        self.assertEqual(before, hashlib.sha256(config_file.read_bytes()).digest())

    def test_legacy_yaml_and_database_are_read_without_modification(self):
        config_file = self.home / "config" / "config.yaml"
        config_file.parent.mkdir(parents=True)
        config_file.write_text(
            "keywords:\n"
            "  include: ['无人机']\n"
            "  exclude: ['培训']\n"
            "crawler:\n"
            "  enabled_sites: ['chinabidding']\n"
            "  use_selenium: false\n",
            encoding="utf-8",
        )
        database_file = self.home / "data" / "bids.db"
        database_file.parent.mkdir(parents=True)
        with sqlite3.connect(database_file) as connection:
            connection.execute("PRAGMA journal_mode=WAL")
            connection.execute("""
                CREATE TABLE bids (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    unique_id TEXT UNIQUE NOT NULL,
                    title TEXT NOT NULL,
                    url TEXT NOT NULL,
                    publish_date TEXT,
                    source TEXT,
                    content TEXT,
                    purchaser TEXT,
                    notified INTEGER DEFAULT 0,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                )
            """)
            connection.execute("""
                INSERT INTO bids (unique_id, title, url, publish_date, source, content, purchaser)
                VALUES ('legacy-1', '旧版无人机采购公告', 'https://legacy.test/1',
                        '2026-12-01', '旧来源', '', '旧采购单位')
            """)
        connection.close()
        before = {
            path: hashlib.sha256(path.read_bytes()).digest()
            for path in (config_file, database_file)
        }
        before_files = {
            path.relative_to(self.home): hashlib.sha256(path.read_bytes()).digest()
            for path in self.home.rglob("*") if path.is_file()
        }
        application = self.application(config_file=config_file)

        snapshot = application.snapshot()
        total, rows = application.query_history()
        source_status = application.source_status()

        self.assertEqual(["无人机"], snapshot.config()["keywords"])
        self.assertEqual(["chinabidding"], snapshot.config()["enabled_sites"])
        self.assertEqual(1, source_status["registered_count"])
        self.assertEqual(0, source_status["verified_count"])
        self.assertEqual(1, total)
        self.assertEqual("旧版无人机采购公告", rows[0]["title"])
        self.assertEqual(before, {
            path: hashlib.sha256(path.read_bytes()).digest()
            for path in (config_file, database_file)
        })
        self.assertEqual(before_files, {
            path.relative_to(self.home): hashlib.sha256(path.read_bytes()).digest()
            for path in self.home.rglob("*") if path.is_file()
        })


if __name__ == "__main__":
    unittest.main()


class InstallerVersionIdentityTest(unittest.TestCase):

    def test_controlled_previous_base_version_uses_the_same_build_identity_module(self):
        previous = BuildVersion(
            commit="0123456789abcdef0123456789abcdef01234567",
            channel="development", base_version="1.7.9",
        )

        self.assertEqual("1.7.9", previous.as_dict()["version"])
        self.assertEqual("1.7.9-dev", previous.as_dict()["display_version"])
        self.assertIn("1.7.9-dev", previous.as_dict()["window_title"])

    def test_release_candidate_and_development_identity_share_one_base_version(self):
        candidate = BuildVersion(
            commit="0123456789abcdef0123456789abcdef01234567",
            channel="release-candidate", candidate=1,
        )
        development = BuildVersion(
            commit="0123456789abcdef0123456789abcdef01234567", channel="development",
        )

        self.assertEqual("1.8.0", candidate.as_dict()["version"])
        self.assertEqual("1.8.0-rc.1", candidate.as_dict()["display_version"])
        self.assertEqual("release-candidate", candidate.as_dict()["release_channel"])
        self.assertFalse(candidate.as_dict()["development"])
        self.assertEqual(1, candidate.as_dict()["release_candidate"])
        self.assertNotEqual(
            development.as_dict()["display_version"], candidate.as_dict()["display_version"])
