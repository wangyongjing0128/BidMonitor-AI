import contextlib
import hashlib
import io
import json
import logging
import os
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from apps.desktop.bidmonitor_desktop.application import DesktopApplication
from apps.desktop.bidmonitor_desktop.main import main
from apps.desktop.tests.test_application import StaticCrawler
from apps.desktop.tests.test_credentials import IsolatedCredentialStore
from apps.desktop.tests.test_notification_ledger import DeterministicNotificationAdapter


class DesktopCliTest(unittest.TestCase):
    def test_empty_sources_show_the_module_actionable_error_and_status(self):
        with tempfile.TemporaryDirectory() as directory:
            application = DesktopApplication(
                home=Path(directory),
                crawler_factory=lambda config: [StaticCrawler()],
            )
            application.save_config({
                "keywords": "无人机", "enabled_sites": [], "custom_sites": [],
                "use_selenium": False, "ai": {"enable": False},
            })
            output = io.StringIO()
            errors = io.StringIO()
            with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
                status = main(["--crawl-once"], application=application)

            self.assertEqual(2, status)
            self.assertIn("已登记来源 0 个", output.getvalue())
            self.assertIn("已验证来源 0 个", output.getvalue())
            self.assertIn("没有有效的采集来源", errors.getvalue())
            self.assertIn("网站源管理", errors.getvalue())
            self.assertIn("添加并保存自定义网站，或启用内置网站", errors.getvalue())

    def test_scheduler_does_not_start_with_empty_sources(self):
        with tempfile.TemporaryDirectory() as directory:
            crawler = CountingCrawler()
            application = DesktopApplication(
                home=Path(directory),
                crawler_factory=lambda config: [crawler],
            )
            application.save_config({
                "keywords": "无人机", "enabled_sites": [], "custom_sites": [],
                "use_selenium": False, "ai": {"enable": False},
            })
            output = io.StringIO()
            errors = io.StringIO()
            with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
                status = main([], application=application)

            self.assertEqual(2, status)
            self.assertEqual(0, crawler.calls)
            self.assertEqual("idle", application.lifecycle_status()["state"])
            self.assertIn("已登记来源 0 个", output.getvalue())
            self.assertIn("没有有效的采集来源", errors.getvalue())

    def test_source_single_crawl_and_history_share_the_application_interface(self):
        with tempfile.TemporaryDirectory() as directory:
            application = DesktopApplication(
                home=Path(directory),
                crawler_factory=lambda config: [StaticCrawler()],
            )
            application.save_config({
                "keywords": "无人机",
                "exclude": "",
                "must_contain": "",
                "enabled_sites": [],
                "custom_sites": [],
                "use_selenium": False,
                "contacts": [],
                "email_enabled": False,
                "sms_enabled": False,
                "wechat_enabled": False,
                "voice_enabled": False,
                "ai": {"enable": False},
            })
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    register_status = main([
                        "--add-source", "确定性公开来源", "https://example.test/notices",
                    ], application=application)
                    crawl_status = main(["--crawl-once"], application=application)
                    output = io.StringIO()
                    with contextlib.redirect_stdout(output):
                        history_status = main(["--history"], application=application)

                self.assertEqual(0, register_status)
                self.assertEqual(0, crawl_status)
                self.assertEqual(0, history_status)
                self.assertIn("无人机巡检服务采购公告", output.getvalue())
            finally:
                application.close()

    def test_data_paths_are_visible_without_starting_or_writing_data(self):
        with tempfile.TemporaryDirectory() as directory:
            application = DesktopApplication(home=Path(directory))
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                status = main(["--data-paths"], application=application)

            self.assertEqual(0, status)
            self.assertIn("数据目录：", output.getvalue())
            self.assertIn(str(application.home), output.getvalue())
            self.assertIn("配置文件：", output.getvalue())
            self.assertIn(str(application.config_file), output.getvalue())
            self.assertIn("数据库：", output.getvalue())
            self.assertIn(str(application.database_file), output.getvalue())
            self.assertIn("日志文件：", output.getvalue())
            self.assertIn(str(application.log_file), output.getvalue())
            self.assertFalse(application.config_file.exists())
            self.assertFalse(application.database_file.exists())

    def test_relative_cli_log_uses_the_application_data_home(self):
        with tempfile.TemporaryDirectory() as directory, \
                tempfile.TemporaryDirectory() as other_directory:
            home = Path(directory)
            application = DesktopApplication(
                home=home,
                crawler_factory=lambda config: [StaticCrawler()],
            )
            application.save_config({
                "keywords": "无人机",
                "exclude": "",
                "must_contain": "",
                "enabled_sites": [],
                "custom_sites": [],
                "use_selenium": False,
                "contacts": [],
                "email_enabled": False,
                "sms_enabled": False,
                "wechat_enabled": False,
                "voice_enabled": False,
                "ai": {"enable": False},
                "logging": {"file": "logs/cli.log"},
            })
            application.register_source("确定性公开来源", "https://example.test/notices")
            root_logger = logging.getLogger()
            previous_handlers = root_logger.handlers[:]
            previous_level = root_logger.level
            for handler in previous_handlers:
                root_logger.removeHandler(handler)
            try:
                with patch.dict(os.environ, {"BIDMONITOR_DESKTOP_HOME": other_directory}):
                    with contextlib.redirect_stdout(io.StringIO()):
                        status = main(["--crawl-once"], application=application)

                self.assertEqual(0, status)
                self.assertTrue((home / "logs" / "cli.log").is_file())
                self.assertFalse((Path(other_directory) / "logs" / "cli.log").exists())
            finally:
                for handler in root_logger.handlers[:]:
                    if handler not in previous_handlers:
                        handler.close()
                    root_logger.removeHandler(handler)
                for handler in previous_handlers:
                    root_logger.addHandler(handler)
                root_logger.setLevel(previous_level)

    def test_installed_legacy_yaml_is_the_selected_cli_config(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            program = root / "program"
            legacy = program / "original_desktop"
            yaml_file = legacy / "config" / "config.yaml"
            yaml_file.parent.mkdir(parents=True)
            yaml_file.write_text(
                "keywords:\n  include: ['无人机']\n"
                "crawler:\n  enabled_sites: ['chinabidding']\n",
                encoding="utf-8",
            )
            (program / ".bidmonitor-installed").write_text("installed\n", encoding="utf-8")
            before = {
                str(path.relative_to(program)): hashlib.sha256(path.read_bytes()).hexdigest()
                for path in program.rglob("*") if path.is_file()
            }
            environment = {
                "LOCALAPPDATA": str(root / "local-app-data"),
                "BIDMONITOR_DESKTOP_MODE": "installed",
            }
            output = io.StringIO()
            with patch.dict(os.environ, environment, clear=True), \
                    patch.object(sys, "executable", str(program / "BidMonitor.exe")), \
                    patch.object(sys, "frozen", True, create=True), \
                    contextlib.redirect_stdout(output):
                status = main(["--data-paths"])

            self.assertEqual(0, status)
            self.assertIn(f"配置文件：{yaml_file.resolve()}", output.getvalue())
            self.assertIn(f"旧版数据目录：{legacy.resolve()}", output.getvalue())
            self.assertIn("受控迁移", output.getvalue())
            self.assertFalse((root / "local-app-data").exists())
            self.assertEqual(before, {
                str(path.relative_to(program)): hashlib.sha256(path.read_bytes()).hexdigest()
                for path in program.rglob("*") if path.is_file()
            })

    def test_installed_mode_rejects_an_absolute_log_inside_program_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            program = root / "program"
            program.mkdir()
            (program / ".bidmonitor-installed").write_text("installed\n", encoding="utf-8")
            environment = {
                "LOCALAPPDATA": str(root / "local-app-data"),
                "BIDMONITOR_DESKTOP_MODE": "installed",
            }
            root_logger = logging.getLogger()
            previous_handlers = root_logger.handlers[:]
            previous_level = root_logger.level
            for handler in previous_handlers:
                root_logger.removeHandler(handler)
            try:
                with patch.dict(os.environ, environment, clear=True), \
                        patch.object(sys, "executable", str(program / "BidMonitor.exe")), \
                        patch.object(sys, "frozen", True, create=True):
                    application = DesktopApplication(
                        crawler_factory=lambda config: [StaticCrawler()])
                    application.save_config({
                        "keywords": "无人机",
                        "custom_sites": [{
                            "name": "确定性公开来源",
                            "url": "https://example.test/notices",
                        }],
                        "ai": {"enable": False},
                        "logging": {"file": str(program / "output_log.txt")},
                    })
                    before = {
                        str(path.relative_to(program)): hashlib.sha256(path.read_bytes()).hexdigest()
                        for path in program.rglob("*") if path.is_file()
                    }
                    errors = io.StringIO()
                    with contextlib.redirect_stdout(io.StringIO()), \
                            contextlib.redirect_stderr(errors):
                        status = main(["--crawl-once"], application=application)

                self.assertEqual(1, status)
                self.assertIn("安装目录", errors.getvalue())
                self.assertEqual(before, {
                    str(path.relative_to(program)): hashlib.sha256(path.read_bytes()).hexdigest()
                    for path in program.rglob("*") if path.is_file()
                })
            finally:
                for handler in root_logger.handlers[:]:
                    handler.close()
                    root_logger.removeHandler(handler)
                for handler in previous_handlers:
                    root_logger.addHandler(handler)
                root_logger.setLevel(previous_level)


    def test_injected_explicit_application_does_not_resolve_installed_default(self):
        with tempfile.TemporaryDirectory() as directory:
            application = DesktopApplication(home=Path(directory))
            output = io.StringIO()
            with patch.dict(os.environ, {"BIDMONITOR_DESKTOP_MODE": "installed"}, clear=True), \
                    contextlib.redirect_stdout(output):
                status = main(["--data-paths"], application=application)

            self.assertEqual(0, status)
            self.assertIn(f"数据目录：{Path(directory).resolve()}", output.getvalue())


    def test_data_paths_rejects_combination_with_writing_actions(self):
        with tempfile.TemporaryDirectory() as directory:
            application = DesktopApplication(
                home=Path(directory),
                crawler_factory=lambda config: [StaticCrawler()],
            )
            errors = io.StringIO()
            with contextlib.redirect_stdout(io.StringIO()), \
                    contextlib.redirect_stderr(errors):
                status = main(
                    ["--data-paths", "--crawl-once"],
                    application=application,
                )

            self.assertEqual(1, status)
            self.assertIn("只读诊断", errors.getvalue())
            self.assertIn("不能", errors.getvalue())
            self.assertFalse(application.database_file.exists())
            self.assertFalse(application.log_file.exists())


    def test_installed_legacy_json_is_selected_when_cli_yaml_is_absent(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            program = root / "program"
            legacy = program / "original_desktop"
            legacy.mkdir(parents=True)
            json_file = legacy / "user_config.json"
            json_file.write_text('{"keywords": "旧 JSON"}\n', encoding="utf-8")
            (program / ".bidmonitor-installed").write_text("installed\n", encoding="utf-8")
            environment = {
                "LOCALAPPDATA": str(root / "local-app-data"),
                "BIDMONITOR_DESKTOP_MODE": "installed",
            }
            output = io.StringIO()
            with patch.dict(os.environ, environment, clear=True), \
                    patch.object(sys, "executable", str(program / "BidMonitor.exe")), \
                    patch.object(sys, "frozen", True, create=True), \
                    contextlib.redirect_stdout(output):
                status = main(["--data-paths"])

            self.assertEqual(0, status)
            self.assertIn(f"配置文件：{json_file.resolve()}", output.getvalue())
            self.assertNotIn("Desktop/config/config.yaml", output.getvalue())
            self.assertIn("受控迁移", output.getvalue())
            self.assertFalse((root / "local-app-data").exists())

    def test_tray_dependency_diagnostic_is_read_only_and_reports_failure(self):
        for importable, expected in ((True, 0), (False, 3)):
            with self.subTest(importable=importable):
                output = io.StringIO()
                diagnostic = {
                    "pystray": importable, "pillow": True,
                    "importable": importable,
                }
                with patch(
                        "apps.desktop.bidmonitor_desktop.main.tray_dependency_diagnostics",
                        return_value=diagnostic) as probe, patch(
                        "apps.desktop.bidmonitor_desktop.main.DesktopApplication",
                        side_effect=AssertionError("诊断不得创建应用或读取用户数据")),                         contextlib.redirect_stdout(output):
                    status = main(["--tray-dependencies"])

                self.assertEqual(expected, status)
                self.assertEqual(diagnostic, json.loads(output.getvalue()))
                probe.assert_called_once_with()


    def test_email_action_uses_module_adapter_and_reports_submission_not_delivery(self):
        with tempfile.TemporaryDirectory() as directory:
            adapter = DeterministicNotificationAdapter([True])
            application = DesktopApplication(
                home=Path(directory),
                credential_store=IsolatedCredentialStore(),
                notification_adapter=adapter,
            )
            application.save_config({
                "keywords": "无人机",
                "email": {
                    "smtp_server": "smtp.example.test", "smtp_port": 465,
                    "use_ssl": True, "sender": "sender@example.test",
                    "receiver": "receiver@example.test", "password": "isolated-cli-test-secret",
                },
                "ai": {"enable": False},
            })
            denied_output = io.StringIO()
            denied_errors = io.StringIO()
            with contextlib.redirect_stdout(denied_output),                     contextlib.redirect_stderr(denied_errors):
                denied = main(["--test-email"], application=application)

            self.assertEqual(2, denied)
            self.assertEqual([], adapter.calls)
            self.assertIn("--yes", denied_errors.getvalue())
            self.assertFalse((Path(directory) / "notification-channel-evidence.json").exists())

            output = io.StringIO()
            with patch(
                    "apps.desktop.bidmonitor_desktop.notifier.email.smtplib.SMTP_SSL",
                    side_effect=AssertionError("CLI 不得绕过 Module 直接连接 SMTP")),                     contextlib.redirect_stdout(output):
                status = main(["--test-email", "--yes"], application=application)

            self.assertEqual(0, status)
            self.assertEqual(1, len(adapter.calls))
            self.assertEqual("email", adapter.calls[0]["channel"])
            self.assertIn("已提交", output.getvalue())
            self.assertNotIn("测试通知已送达", output.getvalue())
            self.assertNotIn("发送成功", output.getvalue())
            self.assertFalse(application.database_file.exists())


    def test_notification_migration_cli_requires_yes_and_uses_real_module(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            database = home / "legacy.db"
            with contextlib.closing(sqlite3.connect(database)) as connection, connection:
                connection.execute("""
                    CREATE TABLE bids (
                        unique_id TEXT UNIQUE NOT NULL, title TEXT NOT NULL,
                        url TEXT NOT NULL, notified INTEGER DEFAULT 0
                    )
                """)
                connection.execute("""
                    CREATE TABLE deliveries (
                        bid_id TEXT NOT NULL, channel TEXT NOT NULL,
                        recipient TEXT NOT NULL, success INTEGER NOT NULL,
                        attempts INTEGER NOT NULL, updated_at TEXT,
                        PRIMARY KEY (bid_id, channel, recipient)
                    )
                """)
                connection.execute("""
                    INSERT INTO bids (unique_id, title, url) VALUES
                    ('cli-legacy', 'CLI 旧公告', 'https://legacy.test/cli')
                """)
                connection.execute("""
                    INSERT INTO deliveries (
                        bid_id, channel, recipient, success, attempts, updated_at
                    ) VALUES ('cli-legacy', 'email', 'hash', 1, 1, '2026-12-01')
                """)
            application = DesktopApplication(home=home, database_file=database)
            errors = io.StringIO()

            with contextlib.redirect_stderr(errors):
                refused = main(["--migrate-notifications"], application=application)

            self.assertEqual(2, refused)
            self.assertIn("--yes", errors.getvalue())
            self.assertTrue(application.notification_status()["migration_required"])

            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                migrated = main([
                    "--migrate-notifications", "--yes",
                ], application=application)

            self.assertEqual(0, migrated)
            self.assertIn("历史成功仅记为已提交", output.getvalue())
            self.assertFalse(application.notification_status()["migration_required"])
            self.assertEqual(
                "submitted", application.notification_status()["entries"][0]["status"])
            self.assertTrue(list(home.glob("*.notification-ledger-*.db")))


    def test_notification_channel_status_is_read_only_and_lists_release_claims(self):
        with tempfile.TemporaryDirectory() as directory:
            adapter = DeterministicNotificationAdapter([True])
            application = DesktopApplication(
                home=Path(directory),
                credential_store=IsolatedCredentialStore(),
                notification_adapter=adapter,
            )
            output = io.StringIO()

            with contextlib.redirect_stdout(output):
                status = main(["--notification-channels"], application=application)

            self.assertEqual(0, status)
            self.assertEqual([], adapter.calls)
            text = output.getvalue()
            self.assertIn("已验证 0 个；未验证 4 个；禁用 2 个", text)
            for label in ("邮件", "PushPlus", "阿里云短信", "阿里云语音", "腾讯云短信", "企业微信"):
                self.assertIn(label, text)
            self.assertIn("未接入桌面自动通知流程", text)
            self.assertIn("模拟占位实现", text)
            self.assertFalse(application.config_file.exists())
            self.assertFalse(application.database_file.exists())
            self.assertFalse((Path(directory) / "notification-channel-evidence.json").exists())


    def test_yes_help_includes_notification_ledger_migration(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), self.assertRaises(SystemExit) as exit_info:
            main(["--help"])

        self.assertEqual(0, exit_info.exception.code)
        self.assertIn("--migrate-notifications", output.getvalue())
        yes_help = output.getvalue().rsplit("--yes", 1)[1].split(
            "--tray-dependencies", 1)[0]
        self.assertIn("--migrate-notifications", yes_help)


class CountingCrawler:
    name = "CLI 持续监控确定性来源"
    source_url = "https://example.test/cli-monitoring"
    last_status = "ok"
    last_error = ""

    def __init__(self):
        self.calls = 0
        self.started = threading.Event()
        self.stop_observed = threading.Event()

    def crawl(self, stop_event=None):
        self.calls += 1
        self.started.set()
        return []


class BlockingCliCrawler(CountingCrawler):
    def crawl(self, stop_event=None):
        self.calls += 1
        self.started.set()
        if stop_event is not None and stop_event.wait(10):
            self.stop_observed.set()
        return []


class DesktopCliContinuousMonitoringTest(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.home = Path(self.temporary_directory.name)
        self.applications = []
        self.workers = []

    def tearDown(self):
        for application in self.applications:
            application.stop()
        for worker in self.workers:
            worker.join(5)
        for application in self.applications:
            application.close()
        self.temporary_directory.cleanup()

    def _application(self, crawler):
        application = DesktopApplication(
            home=self.home,
            credential_store=IsolatedCredentialStore(),
            crawler_factory=lambda config: [crawler],
        )
        self.applications.append(application)
        application.save_config({
            "keywords": "无人机",
            "interval": 60,
            "enabled_sites": [],
            "custom_sites": [{"name": crawler.name, "url": crawler.source_url}],
            "use_selenium": False,
            "contacts": [],
            "ai": {"enable": False},
        })
        return application

    def _start_cli_thread(self, application):
        outcomes = []
        errors = io.StringIO()

        def run_cli():
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(errors):
                outcomes.append(main([], application=application))

        worker = threading.Thread(target=run_cli, daemon=True, name="Issue18CliMonitorTest")
        self.workers.append(worker)
        worker.start()
        return worker, outcomes, errors

    def test_continuous_monitor_uses_module_lifecycle_and_stop_interrupts_wait(self):
        crawler = CountingCrawler()
        application = self._application(crawler)

        worker, outcomes, errors = self._start_cli_thread(application)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if (crawler.calls >= 1
                    and application.lifecycle_status()["state"] == "monitoring"
                    and worker.is_alive()):
                break
            time.sleep(0.01)

        self.assertTrue(worker.is_alive(), f"CLI 监控未在等待期间保持运行：{errors.getvalue()}")
        self.assertEqual("monitoring", application.lifecycle_status()["state"])
        self.assertEqual(1, crawler.calls)

        application.stop()
        worker.join(5)

        self.assertFalse(worker.is_alive(), "CLI 持续监控在 Module stop 后仍未退出")
        self.assertEqual([0], outcomes, errors.getvalue())
        self.assertEqual("idle", application.lifecycle_status()["state"])
        self.assertEqual(1, crawler.calls, "停止后仍发生了后续采集处理")

    def test_continuous_monitor_in_loop_source_error_exits_two_not_zero(self):
        class FlakyBrowser:
            def __init__(self):
                self.calls = 0

            def detect(self):
                self.calls += 1
                if self.calls == 1:
                    return {"available": True, "message": "初始检测可用"}
                return {"available": False, "message": "运行前 Chrome 已不可用"}

        crawler = CountingCrawler()
        application = DesktopApplication(
            home=self.home,
            credential_store=IsolatedCredentialStore(),
            crawler_factory=lambda config: [crawler],
            browser_adapter=FlakyBrowser(),
        )
        self.applications.append(application)
        application.save_config({
            "keywords": "无人机",
            "interval": 60,
            "enabled_sites": [],
            "custom_sites": [{"name": crawler.name, "url": crawler.source_url}],
            "use_selenium": True,
            "contacts": [],
            "ai": {"enable": False},
        })

        errors = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(errors):
            status = main([], application=application)

        self.assertEqual(2, status)
        self.assertEqual(0, crawler.calls)
        self.assertEqual("idle", application.lifecycle_status()["state"])
        self.assertIn("Chrome", errors.getvalue())

    def test_continuous_monitor_stop_interrupts_active_crawl_via_module(self):
        crawler = BlockingCliCrawler()
        application = self._application(crawler)

        worker, outcomes, errors = self._start_cli_thread(application)
        self.assertTrue(
            crawler.started.wait(3),
            f"CLI 持续监控未通过 Module 启动采集：{errors.getvalue()}")
        self.assertTrue(application.lifecycle_status()["busy"])

        application.stop()
        worker.join(5)

        self.assertFalse(worker.is_alive(), "CLI 监控停止未中断活动采集")
        self.assertTrue(crawler.stop_observed.is_set())
        self.assertEqual("idle", application.lifecycle_status()["state"])
        self.assertEqual(1, crawler.calls)
        self.assertEqual([0], outcomes, errors.getvalue())


if __name__ == "__main__":
    unittest.main()
