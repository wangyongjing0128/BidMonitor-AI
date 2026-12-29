import copy
import hashlib
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path

from apps.desktop.bidmonitor_desktop.application import DesktopApplication
from apps.desktop.bidmonitor_desktop.storage.storage import BidInfo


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


class DesktopApplicationTest(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.home = Path(self.temporary_directory.name)
        self.applications = []

    def tearDown(self):
        for application in self.applications:
            application.close()
        self.temporary_directory.cleanup()

    def application(self, crawler_factory=None, config_file=None, database_file=None):
        application = DesktopApplication(
            home=self.home,
            config_file=config_file,
            database_file=database_file,
            crawler_factory=crawler_factory or (lambda config: [StaticCrawler()]),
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
        worker.start()
        self.assertTrue(crawler.started.wait(1))

        application.stop()
        application.stop()
        worker.join(1)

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

        self.assertEqual(["无人机"], snapshot.config()["keywords"])
        self.assertEqual(["chinabidding"], snapshot.config()["enabled_sites"])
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
