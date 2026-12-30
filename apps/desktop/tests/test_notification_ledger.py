import os
import sqlite3
import threading
from contextlib import closing, contextmanager
import tempfile
import unittest

import socket
import requests
import yaml
from pathlib import Path
from unittest.mock import patch

from apps.desktop.bidmonitor_desktop.application import DesktopApplication
from apps.desktop.bidmonitor_desktop.history import History
from apps.desktop.bidmonitor_desktop.storage.storage import BidInfo
from apps.desktop.tests.test_application import StaticCrawler
from apps.desktop.tests.test_credentials import IsolatedCredentialStore


class DeterministicNotificationAdapter:
    """A no-network channel Adapter with explicit, deterministic outcomes."""

    def __init__(self, outcomes=()):
        self.outcomes = list(outcomes)
        self.calls = []

    def send(self, channel, address, bids, config):
        self.calls.append({
            "channel": channel,
            "address": address,
            "bid_ids": [bid.unique_id for bid in bids],
        })
        return self.outcomes.pop(0) if self.outcomes else False


@contextmanager
def fail_post_publish_database_read(database_file):
    """在迁移原子发布目标库后，让活动库连接经公共 SQLite/OS seam 失败。"""
    database_file = Path(database_file).resolve()
    real_connect = sqlite3.connect
    real_replace = os.replace
    published = False

    def tracked_replace(source, destination, *args, **kwargs):
        nonlocal published
        result = real_replace(source, destination, *args, **kwargs)
        if Path(destination).resolve() == database_file:
            published = True
        return result

    def connect_after_publish(target, *args, **kwargs):
        if published and isinstance(target, (str, os.PathLike)):
            raw_target = os.fspath(target)
            if (not raw_target.startswith("file:")
                    and Path(raw_target).resolve() == database_file):
                raise sqlite3.OperationalError("deterministic post-publish read failure")
        return real_connect(target, *args, **kwargs)

    with patch.object(os, "replace", tracked_replace), \
            patch.object(sqlite3, "connect", connect_after_publish):
        yield


class NotificationLedgerTest(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.home = Path(self.temporary_directory.name)
        self.applications = []

    def tearDown(self):
        for application in self.applications:
            application.close()
        self.temporary_directory.cleanup()

    def application(self, adapter=None, **kwargs):
        kwargs.setdefault("credential_store", IsolatedCredentialStore())
        application = DesktopApplication(
            home=self.home,
            crawler_factory=lambda config: [StaticCrawler()],
            notification_adapter=adapter,
            **kwargs,
        )
        self.applications.append(application)
        return application

    @staticmethod
    def config(**changes):
        config = {
            "keywords": "无人机",
            "exclude": "",
            "must_contain": "",
            "enabled_sites": [],
            "custom_sites": [{
                "name": "确定性公开来源",
                "url": "https://example.test/notices",
            }],
            "use_selenium": False,
            "contacts": [{
                "name": "测试联系人",
                "enabled": True,
                "email": {"address": "person@example.test", "password": ""},
            }],
            "ai": {"enable": False},
        }
        config.update(changes)
        return config

    def test_new_install_defaults_off_but_explicit_legacy_enable_is_preserved(self):
        new_adapter = DeterministicNotificationAdapter([True])
        new_install = self.application(new_adapter)
        new_config = self.config()
        new_config["contacts"][0].update({
            "phone": "13800000000", "wechat_token": "isolated-ui-token",
        })
        new_install.save_config(new_config)

        new_install.run_once(new_install.snapshot())

        self.assertEqual([], new_adapter.calls)

        legacy_home = self.home / "legacy"
        legacy_adapter = DeterministicNotificationAdapter([True, True, True, True])
        legacy = DesktopApplication(
            home=legacy_home,
            crawler_factory=lambda config: [StaticCrawler()],
            notification_adapter=legacy_adapter,
            credential_store=IsolatedCredentialStore(),
        )
        self.applications.append(legacy)
        legacy_config = self.config(
            email_enabled=True, sms_enabled=True, wechat_enabled=True,
            voice_enabled=True)
        legacy_config["contacts"][0].update({
            "phone": "13800000000", "wechat_token": "isolated-legacy-token",
        })
        legacy.save_config(legacy_config)

        legacy.run_once(legacy.snapshot())

        self.assertEqual(4, len(legacy_adapter.calls))
        self.assertEqual(
            {"email", "sms", "voice", "wechat"},
            {call["channel"] for call in legacy_adapter.calls},
        )
        self.assertTrue(all(legacy.load_config()[key] for key in (
            "email_enabled", "sms_enabled", "wechat_enabled", "voice_enabled")))
        self.assertEqual(4, legacy.notification_status()["summary"]["submitted"])


    def test_submission_and_real_delivery_receipt_have_distinct_states_and_logs(self):
        adapter = DeterministicNotificationAdapter([
            {"status": "submitted"},
            {"status": "delivered", "receipt_id": "deterministic-receipt-1"},
            {"status": "delivered"},
        ])
        application = self.application(adapter)
        config = self.config(email_enabled=True)
        config["contacts"] = [
            {"name": "仅受理", "email": {"address": "accepted@example.test"}},
            {"name": "有回执", "email": {"address": "receipt@example.test"}},
            {"name": "无证据", "email": {"address": "unproven@example.test"}},
        ]
        application.save_config(config)
        logs = []

        application.run_once(application.snapshot(), log_callback=logs.append)

        status = application.notification_status()
        self.assertFalse(status["migration_required"])
        self.assertEqual(3, len(status["entries"]))
        by_recipient = {
            entry["contact_name"]: entry for entry in status["entries"]
        }
        self.assertEqual("submitted", by_recipient["仅受理"]["status"])
        self.assertEqual("已提交", by_recipient["仅受理"]["status_label"])
        self.assertIsNone(by_recipient["仅受理"]["receipt_id"])
        self.assertEqual("delivered", by_recipient["有回执"]["status"])
        self.assertEqual("已送达", by_recipient["有回执"]["status_label"])
        self.assertEqual(
            "deterministic-receipt-1", by_recipient["有回执"]["receipt_id"])
        self.assertEqual("failed", by_recipient["无证据"]["status"])
        self.assertEqual("失败", by_recipient["无证据"]["status_label"])
        self.assertEqual(
            {"failed": 1, "submitted": 1, "delivered": 1}, status["summary"])
        self.assertTrue(any("仅受理" in line and "已提交" in line for line in logs))
        self.assertTrue(any("有回执" in line and "已送达" in line for line in logs))
        self.assertTrue(any("无证据" in line and "失败" in line for line in logs))
        self.assertFalse(any("通知成功" in line or "发送成功" in line for line in logs))


    def test_legacy_success_migrates_only_to_submitted_after_confirmed_backup(self):
        database = self.home / "legacy.db"
        # sqlite connection __exit__ commits but does not close; closing is required on Windows.
        with closing(sqlite3.connect(database)) as connection, connection:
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
                CREATE TABLE deliveries (
                    bid_id TEXT NOT NULL,
                    channel TEXT NOT NULL,
                    recipient TEXT NOT NULL,
                    success INTEGER NOT NULL DEFAULT 0,
                    attempts INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (bid_id, channel, recipient)
                )
            """)
            for bid_id, title in (("old-accepted", "历史已受理"),
                                  ("old-failed", "历史失败")):
                connection.execute("""
                    INSERT INTO bids (unique_id, title, url, publish_date, source)
                    VALUES (?, ?, ?, '2026-12-01', '旧来源')
                """, (bid_id, title, f"https://legacy.test/{bid_id}"))
            connection.execute("""
                INSERT INTO deliveries (bid_id, channel, recipient, success, attempts)
                VALUES ('old-accepted', 'email', 'accepted-hash', 1, 2),
                       ('old-failed', 'sms', 'failed-hash', 0, 3)
            """)
        original = database.read_bytes()
        application = self.application(database_file=database)

        legacy_status = application.notification_status()
        self.assertTrue(legacy_status["migration_required"])
        self.assertEqual(
            {"failed": 1, "submitted": 1, "delivered": 0},
            legacy_status["summary"],
        )
        self.assertEqual(original, database.read_bytes())

        pending = application.migrate_notification_ledger()

        self.assertEqual("confirmation_required", pending["status"])
        self.assertEqual(original, database.read_bytes())
        self.assertEqual([], list(self.home.glob("*.notification-ledger-*.db")))

        migrated = application.migrate_notification_ledger(confirmed=True)

        self.assertEqual("migrated", migrated["status"])
        self.assertEqual(2, migrated["entry_count"])
        backup = Path(migrated["backup_file"])
        self.assertTrue(backup.is_file())
        with closing(sqlite3.connect(backup)) as connection:
            columns = {row[1] for row in connection.execute("PRAGMA table_info(deliveries)")}
            self.assertNotIn("status", columns)
            self.assertEqual(
                [("old-accepted", 1, 2), ("old-failed", 0, 3)],
                connection.execute("""
                    SELECT bid_id, success, attempts FROM deliveries ORDER BY bid_id
                """).fetchall(),
            )
        status = application.notification_status()
        self.assertFalse(status["migration_required"])
        entries = {entry["bid_id"]: entry for entry in status["entries"]}
        self.assertEqual("submitted", entries["old-accepted"]["status"])
        self.assertEqual(2, entries["old-accepted"]["attempts"])
        self.assertIsNone(entries["old-accepted"]["receipt_id"])
        self.assertEqual("failed", entries["old-failed"]["status"])
        self.assertEqual(3, entries["old-failed"]["attempts"])
        self.assertEqual(
            {"failed": 1, "submitted": 1, "delivered": 0}, status["summary"])

        restarted = self.application(database_file=database)
        self.assertEqual(status, restarted.notification_status())
        backups_before = set(self.home.glob("*.notification-ledger-*.db"))
        self.assertEqual("not_required", restarted.migrate_notification_ledger()["status"])
        self.assertEqual(backups_before, set(self.home.glob("*.notification-ledger-*.db")))


    def test_smtp_recipient_refusal_is_a_failed_target_through_the_main_interface(self):
        class RefusingSMTP:
            def __init__(self, *args, **kwargs):
                self.refusals = {}

            def login(self, sender, password):
                return None

            def sendmail(self, sender, receiver, message):
                self.refusals = {receiver: (550, b"deterministic recipient refusal")}
                return self.refusals

            def quit(self):
                return None

        application = self.application()
        config = self.config(email_enabled=True)
        config["contacts"][0]["email"].update({
            "smtp_server": "smtp.example.test",
            "smtp_port": 465,
            "use_ssl": True,
        })
        application.save_config(config)

        with patch(
                "apps.desktop.bidmonitor_desktop.notifier.email.smtplib.SMTP_SSL",
                RefusingSMTP):
            application.run_once(application.snapshot())

        status = application.notification_status()
        self.assertEqual(1, len(status["entries"]))
        self.assertEqual("failed", status["entries"][0]["status"])
        self.assertEqual(1, status["summary"]["failed"])
        self.assertEqual(0, status["summary"]["submitted"])
        self.assertEqual(0, status["summary"]["delivered"])


    def test_simulated_tencent_sms_is_disabled_without_requests_or_ledger_entries(self):
        application = self.application()
        config = self.config(sms_enabled=True)
        config["contacts"] = [{"name": "腾讯模拟目标", "phone": "13800000000"}]
        config["sms_config"] = {
            "provider": "tencent",
            "secret_id": "",
            "secret_key": "",
            "app_id": "",
            "sign_name": "",
            "template_id": "",
        }
        application.save_config(config)

        def network_forbidden(*args, **kwargs):
            raise AssertionError("模拟腾讯短信不得产生真实网络请求")

        with patch(
                "apps.desktop.bidmonitor_desktop.notifier.sms.requests.post",
                side_effect=network_forbidden) as request:
            application.run_once(application.snapshot())

        request.assert_not_called()
        status = application.notification_status()
        self.assertEqual([], status["entries"])
        self.assertEqual(0, status["summary"]["failed"])
        self.assertEqual(0, status["summary"]["submitted"])
        self.assertEqual(0, status["summary"]["delivered"])


    def test_retry_resends_only_failed_targets_and_settled_targets_stay_deduplicated(self):
        adapter = DeterministicNotificationAdapter([False, True, True])
        application = self.application(adapter)
        config = self.config(email_enabled=True)
        config["contacts"] = [
            {"name": "首次失败", "email": {"address": "retry@example.test"}},
            {"name": "首次受理", "email": {"address": "settled@example.test"}},
        ]
        application.save_config(config)

        application.run_once(application.snapshot())

        first = application.notification_status()
        first_entries = {entry["contact_name"]: entry for entry in first["entries"]}
        self.assertEqual("failed", first_entries["首次失败"]["status"])
        self.assertEqual("submitted", first_entries["首次受理"]["status"])
        self.assertEqual(
            ["retry@example.test", "settled@example.test"],
            [call["address"] for call in adapter.calls],
        )

        application.run_once(application.snapshot())

        second = application.notification_status()
        second_entries = {entry["contact_name"]: entry for entry in second["entries"]}
        self.assertEqual("submitted", second_entries["首次失败"]["status"])
        self.assertEqual(2, second_entries["首次失败"]["attempts"])
        self.assertEqual("submitted", second_entries["首次受理"]["status"])
        self.assertEqual(1, second_entries["首次受理"]["attempts"])
        self.assertEqual(3, len(adapter.calls))
        self.assertEqual("retry@example.test", adapter.calls[-1]["address"])

        application.run_once(application.snapshot())

        self.assertEqual(3, len(adapter.calls))
        self.assertEqual(second, application.notification_status())


    def test_stop_halts_later_targets_and_resume_does_not_repeat_submission(self):
        class StopAfterFirstAdapter(DeterministicNotificationAdapter):
            stop_event = None

            def send(self, channel, address, bids, config):
                result = super().send(channel, address, bids, config)
                self.stop_event.set()
                return result

        adapter = StopAfterFirstAdapter([True, True])
        application = self.application(adapter)
        config = self.config(email_enabled=True)
        config["contacts"] = [
            {"name": "停止前受理", "email": {"address": "first@example.test"}},
            {"name": "停止后处理", "email": {"address": "second@example.test"}},
        ]
        application.save_config(config)
        first_stop = threading.Event()
        adapter.stop_event = first_stop

        first_result = application.run_once(
            application.snapshot(), stop_event=first_stop)

        self.assertTrue(first_result["stopped"])
        self.assertEqual(1, len(adapter.calls))
        self.assertEqual("first@example.test", adapter.calls[0]["address"])
        stopped = application.notification_status()
        self.assertEqual(["停止前受理"], [
            entry["contact_name"] for entry in stopped["entries"]])
        self.assertEqual("submitted", stopped["entries"][0]["status"])
        total, history = application.query_history()
        self.assertEqual(1, total)
        self.assertEqual(0, history[0]["notified"])
        self.assertEqual("pending", history[0]["notification_state"])
        self.assertIn("部分目标已提交", history[0]["notification_state_label"])
        self.assertIn("待通知", history[0]["notification_state_label"])

        second_stop = threading.Event()
        adapter.stop_event = second_stop
        application.run_once(application.snapshot(), stop_event=second_stop)

        self.assertEqual(2, len(adapter.calls))
        self.assertEqual("second@example.test", adapter.calls[1]["address"])
        resumed = application.notification_status()
        entries = {entry["contact_name"]: entry for entry in resumed["entries"]}
        self.assertEqual("submitted", entries["停止前受理"]["status"])
        self.assertEqual(1, entries["停止前受理"]["attempts"])
        self.assertEqual("submitted", entries["停止后处理"]["status"])
        self.assertEqual(1, entries["停止后处理"]["attempts"])


    def test_post_publish_migration_failure_restores_backup_and_can_be_retried(self):
        database = self.home / "rollback.db"
        with closing(sqlite3.connect(database)) as connection, connection:
            connection.execute("""
                CREATE TABLE bids (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    unique_id TEXT UNIQUE NOT NULL, title TEXT NOT NULL,
                    url TEXT NOT NULL, publish_date TEXT, source TEXT,
                    content TEXT, purchaser TEXT, notified INTEGER DEFAULT 0,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                )
            """)
            connection.execute("""
                CREATE TABLE deliveries (
                    bid_id TEXT NOT NULL, channel TEXT NOT NULL,
                    recipient TEXT NOT NULL, success INTEGER NOT NULL DEFAULT 0,
                    attempts INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (bid_id, channel, recipient)
                )
            """)
            connection.execute("""
                INSERT INTO bids (unique_id, title, url) VALUES
                ('legacy-rollback', '回滚公告', 'https://legacy.test/rollback')
            """)
            connection.execute("""
                INSERT INTO deliveries (bid_id, channel, recipient, success, attempts)
                VALUES ('legacy-rollback', 'email', 'legacy-hash', 1, 4)
            """)
        application = self.application(database_file=database)

        with fail_post_publish_database_read(database):
            with self.assertRaisesRegex(RuntimeError, "已从迁移前备份恢复"):
                application.migrate_notification_ledger(confirmed=True)

        backups = list(self.home.glob("*.notification-ledger-*.db"))
        self.assertEqual(1, len(backups))
        restored = application.notification_status()
        self.assertTrue(restored["migration_required"])
        self.assertEqual("submitted", restored["entries"][0]["status"])
        self.assertEqual(4, restored["entries"][0]["attempts"])
        with closing(sqlite3.connect(database)) as connection:
            columns = {row[1] for row in connection.execute("PRAGMA table_info(deliveries)")}
            self.assertNotIn("status", columns)

        result = application.migrate_notification_ledger(confirmed=True)

        self.assertEqual("migrated", result["status"])
        self.assertFalse(application.notification_status()["migration_required"])
        self.assertEqual(
            "submitted", application.notification_status()["entries"][0]["status"])


    def test_history_and_csv_display_failure_submission_and_delivery_semantics(self):
        cases = (
            (False, "failed", "失败"),
            (True, "submitted", "已提交"),
            ({"status": "delivered", "receipt_id": "history-receipt"},
             "delivered", "已送达"),
        )
        for outcome, state, label in cases:
            with self.subTest(state=state):
                home = self.home / state
                adapter = DeterministicNotificationAdapter([outcome])
                application = DesktopApplication(
                    home=home,
                    crawler_factory=lambda config: [StaticCrawler()],
                    notification_adapter=adapter,
                )
                self.applications.append(application)
                application.save_config(self.config(email_enabled=True))
                application.run_once(application.snapshot())

                total, rows = application.query_history()
                export = home / "history.csv"
                application.export_history(export)

                self.assertEqual(1, total)
                self.assertEqual(state, rows[0]["notification_state"])
                self.assertEqual(label, rows[0]["notification_state_label"])
                csv_text = export.read_text(encoding="utf-8-sig")
                self.assertIn(label, csv_text)
                self.assertNotIn("已完成通知", csv_text)


    def test_legacy_yaml_explicitly_disabled_email_never_opens_smtp(self):
        config_file = self.home / "config" / "config.yaml"
        config_file.parent.mkdir(parents=True)
        config_file.write_text(yaml.safe_dump({
            "keywords": {"include": ["无人机"], "exclude": []},
            "crawler": {"enabled_sites": [], "use_selenium": False},
            "custom_sites": [{
                "name": "旧 YAML 来源", "url": "https://example.test/notices",
            }],
            "email_enabled": False,
            "email": {
                "smtp_server": "smtp.example.test", "smtp_port": 465,
                "use_ssl": True, "sender": "sender@example.test",
                "receiver": "receiver@example.test",
                "password": "isolated-legacy-yaml-secret",
            },
            "ai": {"enable": False},
        }, allow_unicode=True, sort_keys=False), encoding="utf-8")
        application = self.application(config_file=config_file)

        with patch(
                "apps.desktop.bidmonitor_desktop.notifier.email.smtplib.SMTP_SSL") as smtp:
            smtp.return_value.sendmail.return_value = {}
            application.run_once(application.snapshot())

        smtp.assert_not_called()
        self.assertEqual([], application.notification_status()["entries"])


    def test_failed_target_remains_retryable_after_temporary_channel_disable(self):
        adapter = DeterministicNotificationAdapter([False, True, True])
        application = self.application(adapter)
        config = self.config(email_enabled=True, sms_enabled=True)
        config["contacts"] = [{
            "name": "跨渠道重试", "email": {"address": "retry@example.test"},
            "phone": "13800000000",
        }]
        application.save_config(config)
        application.run_once(application.snapshot())
        self.assertEqual(
            {"failed": 1, "submitted": 1, "delivered": 0},
            application.notification_status()["summary"],
        )

        disabled = application.load_config()
        disabled["email_enabled"] = False
        application.save_config(disabled)
        application.run_once(application.snapshot())

        self.assertEqual(2, len(adapter.calls))
        self.assertEqual(0, application.query_history()[1][0]["notified"])

        enabled = application.load_config()
        enabled["email_enabled"] = True
        application.save_config(enabled)
        application.run_once(application.snapshot())

        self.assertEqual(3, len(adapter.calls))
        self.assertEqual("email", adapter.calls[-1]["channel"])
        entries = {
            entry["channel"]: entry
            for entry in application.notification_status()["entries"]
        }
        self.assertEqual("submitted", entries["email"]["status"])
        self.assertEqual(2, entries["email"]["attempts"])
        self.assertEqual(1, entries["sms"]["attempts"])


    def test_legacy_yaml_email_uses_the_same_deterministic_adapter_and_submitted_state(self):
        config_file = self.home / "config" / "config.yaml"
        config_file.parent.mkdir(parents=True)
        config_file.write_text(yaml.safe_dump({
            "keywords": {"include": ["无人机"], "exclude": []},
            "crawler": {"enabled_sites": [], "use_selenium": False},
            "custom_sites": [{
                "name": "旧 YAML 来源", "url": "https://example.test/notices",
            }],
            "email": {
                "smtp_server": "smtp.example.test", "smtp_port": 465,
                "use_ssl": True, "sender": "sender@example.test",
                "receiver": "receiver@example.test", "password": "",
            },
            "ai": {"enable": False},
        }, allow_unicode=True, sort_keys=False), encoding="utf-8")
        adapter = DeterministicNotificationAdapter([True])
        application = self.application(adapter=adapter, config_file=config_file)

        with patch(
                "apps.desktop.bidmonitor_desktop.monitor_core.EmailNotifier",
                side_effect=AssertionError("旧 YAML 也不得构造生产通知器")):
            application.run_once(application.snapshot())

        self.assertEqual(1, len(adapter.calls))
        self.assertEqual("email", adapter.calls[0]["channel"])
        entry = application.notification_status()["entries"][0]
        self.assertEqual("submitted", entry["status"])
        self.assertEqual("旧版邮件配置", entry["contact_name"])


    def test_history_export_respects_small_sqlite_variable_limits(self):
        class ManyCrawler:
            name = "确定性公开来源"
            last_status = "ok"
            last_error = ""

            def crawl(self, stop_event=None):
                return [BidInfo(
                    title=f"无人机采购公告 {index}",
                    url=f"https://example.test/notices/{index}",
                    publish_date="2026-12-29",
                    source=self.name,
                ) for index in range(101)]

        adapter = DeterministicNotificationAdapter([True] * 11)
        application = DesktopApplication(
            home=self.home,
            crawler_factory=lambda config: [ManyCrawler()],
            notification_adapter=adapter,
            credential_store=IsolatedCredentialStore(),
        )
        self.applications.append(application)
        application.save_config(self.config(email_enabled=True))
        application.run_once(application.snapshot())
        self.assertEqual(101, application.query_history()[0])
        original_connect = History.connect

        def limited_connect(instance):
            connection = original_connect(instance)
            connection.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 100)
            return connection

        export = self.home / "limited-history.csv"
        with patch.object(History, "connect", limited_connect):
            count = application.export_history(export)

        self.assertEqual(101, count)
        self.assertEqual(102, len(export.read_text(encoding="utf-8-sig").splitlines()))


    def test_incomplete_migration_backup_is_not_claimed_or_retained_as_valid(self):
        database = self.home / "backup-failure.db"
        # Commit and close the fixture before migration; SQLite __exit__ alone does not close.
        with closing(sqlite3.connect(database)) as connection, connection:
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
                INSERT INTO bids (unique_id, title, url)
                VALUES ('backup-failure', '备份失败公告', 'https://legacy.test/backup')
            """)
            connection.execute("""
                INSERT INTO deliveries (bid_id, channel, recipient, success, attempts)
                VALUES ('backup-failure', 'email', 'hash', 1, 1)
            """)
        original = database.read_bytes()
        application = self.application(database_file=database)

        real_connect = sqlite3.connect

        # 在公开 sqlite3.connect seam 包装备份连接，避免绑定生产私有函数名。
        class InterruptedBackupConnection:
            def __init__(self, connection):
                self.connection = connection

            def __getattr__(self, name):
                return getattr(self.connection, name)

            def backup(self, target, *args, **kwargs):
                target.execute("CREATE TABLE partial_backup (id INTEGER)")
                target.commit()
                raise sqlite3.OperationalError("deterministic snapshot failure")

        def connect_with_interrupted_backup(target, *args, **kwargs):
            return InterruptedBackupConnection(real_connect(target, *args, **kwargs))

        with patch.object(
                sqlite3, "connect", side_effect=connect_with_interrupted_backup):
            with self.assertRaisesRegex(RuntimeError, "备份失败.*未开始迁移"):
                application.migrate_notification_ledger(confirmed=True)

        self.assertEqual(original, database.read_bytes())
        self.assertEqual([], list(self.home.glob("*.notification-ledger-*.db")))
        self.assertTrue(application.notification_status()["migration_required"])
        self.assertEqual(
            "submitted", application.notification_status()["entries"][0]["status"])


    def test_legacy_yaml_production_email_preserves_sender_and_receiver(self):
        config_file = self.home / "config" / "config.yaml"
        config_file.parent.mkdir(parents=True)
        config_file.write_text(yaml.safe_dump({
            "keywords": {"include": ["无人机"], "exclude": []},
            "crawler": {"enabled_sites": [], "use_selenium": False},
            "custom_sites": [{
                "name": "旧 YAML 来源", "url": "https://example.test/notices",
            }],
            "email": {
                "smtp_server": "smtp.example.test", "smtp_port": 465,
                "use_ssl": True, "sender": "sender@example.test",
                "receiver": "receiver@example.test",
                "password": "isolated-legacy-production-secret",
            },
            "ai": {"enable": False},
        }, allow_unicode=True, sort_keys=False), encoding="utf-8")
        application = self.application(config_file=config_file)

        with patch(
                "apps.desktop.bidmonitor_desktop.notifier.email.smtplib.SMTP_SSL") as smtp:
            smtp.return_value.sendmail.return_value = {}
            application.run_once(application.snapshot())

        smtp.return_value.login.assert_called_once_with(
            "sender@example.test", "isolated-legacy-production-secret")
        sendmail = smtp.return_value.sendmail.call_args
        self.assertEqual("sender@example.test", sendmail.args[0])
        self.assertEqual("receiver@example.test", sendmail.args[1])
        self.assertEqual(
            "submitted", application.notification_status()["entries"][0]["status"])

    def _voice_config(self):
        config = self.config(
            voice_enabled=True,
            voice_config={
                "provider": "aliyun", "access_key_id": "ci-voice-access-id",
                "access_key_secret": "ci-voice-access-secret", "tts_code": "TTS_ISOLATED",
            },
        )
        config["contacts"] = [
            {"name": "语音目标一", "enabled": True, "phone": "13800000001"},
            {"name": "语音目标二", "enabled": True, "phone": "13800000002"},
        ]
        return config

    class _ImmediateEvent(threading.Event):
        """Event double whose timed waits never sleep in real time."""

        def wait(self, timeout=None):
            return self.is_set()

    def test_stop_interrupts_production_voice_backoff_and_keeps_ledger_truthful(self):
        # Default notification_factory is production NotificationService -> VoiceNotifier.
        # Only external network transport boundaries (stdlib DNS and requests.get) are
        # replaced with deterministic results, never Module or voice internals.
        application = self.application()
        application.save_config(self._voice_config())

        http_calls = []
        fail_mode = {"fail": True}
        first_failed = threading.Event()
        finished = threading.Event()
        results = []

        class VoiceResponse:
            def json(self):
                return {"Code": "OK", "CallId": "isolated-call-after-resume"}

        def fake_get(url, params, timeout):
            http_calls.append({"url": url, "phone": params.get("CalledNumber")})
            if fail_mode["fail"]:
                first_failed.set()
                raise requests.exceptions.ConnectionError("deterministic voice connection reset")
            return VoiceResponse()

        original_timeout = socket.getdefaulttimeout()
        try:
            with patch("socket.gethostbyname", return_value="203.0.113.1"), patch(
                    "requests.get", side_effect=fake_get):
                application.start_single_run(
                    application.snapshot(), result_callback=results.append,
                    finished_callback=finished.set,
                )
                self.assertTrue(first_failed.wait(5), "首次语音请求未进入确定性失败路径")
                application.stop()
                stopped_promptly = finished.wait(1.5)
                if not stopped_promptly:
                    # Bounded cleanup if a regression reintroduces real uninterruptible sleeps.
                    finished.wait(25)

                self.assertFalse(application.lifecycle_status()["busy"])
                self.assertTrue(stopped_promptly, "停止未能中断生产阿里云语音内部退避")
                self.assertEqual(1, len(http_calls), "停止后生产语音仍发出了后续请求")
                self.assertEqual(["13800000001"], [call["phone"] for call in http_calls])
                self.assertTrue(results[0]["stopped"])

                status = application.notification_status()
                self.assertEqual(
                    {"failed": 1, "submitted": 0, "delivered": 0}, status["summary"])
                self.assertEqual(1, len(status["entries"]))
                self.assertEqual("failed", status["entries"][0]["status"])
                self.assertEqual("voice", status["entries"][0]["channel"])
                self.assertIsNone(status["entries"][0]["receipt_id"])
                self.assertIn("停止", status["entries"][0]["failure_reason"])

                # A later non-stopped round retries only the unaccepted targets and never
                # upgrades submission to delivery without a real receipt.
                fail_mode["fail"] = False
                application.run_once(application.snapshot())

                self.assertEqual(3, len(http_calls), "恢复后未重试未完成目标")
                resumed = application.notification_status()
                self.assertEqual(
                    {"failed": 0, "submitted": 2, "delivered": 0}, resumed["summary"])
                by_name = {entry["contact_name"]: entry for entry in resumed["entries"]}
                self.assertEqual(2, by_name["语音目标一"]["attempts"])
                self.assertEqual(1, by_name["语音目标二"]["attempts"])
                self.assertTrue(all(entry["status"] == "submitted" for entry in resumed["entries"]))
        finally:
            socket.setdefaulttimeout(original_timeout)

    def test_stop_before_any_voice_request_records_no_phantom_delivery_failure(self):
        application = self.application()
        application.save_config(self._voice_config())

        stop_event = threading.Event()
        http_calls = []

        def dns_in_progress_then_stop(hostname):
            # User presses Stop while DNS resolution is in flight; resolver then returns.
            stop_event.set()
            return "203.0.113.1"

        def http_forbidden(*args, **kwargs):
            http_calls.append((args, kwargs))
            return None

        original_timeout = socket.getdefaulttimeout()
        try:
            with patch("socket.gethostbyname", side_effect=dns_in_progress_then_stop), patch(
                    "requests.get", side_effect=http_forbidden):
                result = application.run_once(application.snapshot(), stop_event=stop_event)
        finally:
            socket.setdefaulttimeout(original_timeout)

        self.assertTrue(result["stopped"])
        self.assertEqual([], http_calls, "停止后仍发出了语音 HTTP 请求")
        status = application.notification_status()
        self.assertEqual([], status["entries"], "未发出任何请求却把停止记成了渠道失败账本")
        self.assertEqual({"failed": 0, "submitted": 0, "delivered": 0}, status["summary"])
        total, rows = application.query_history()
        self.assertEqual(1, total)
        self.assertEqual("pending", rows[0]["notification_state"])
        self.assertIn("待通知", rows[0]["notification_state_label"])

    def test_voice_last_attempt_stop_and_dns_exhaustion_record_ledger_truthfully(self):
        application = self.application()
        application.save_config(self._voice_config())

        # Phase 1: user stops during the 5th (last) DNS attempt; no HTTP ever leaves.
        stop_event = self._ImmediateEvent()
        dns_calls = []
        http_calls = []

        def dns_fail_and_stop_on_fifth(hostname):
            dns_calls.append(hostname)
            if len(dns_calls) == 5:
                stop_event.set()
            raise socket.gaierror("deterministic dns failure")

        def record_http(*args, **kwargs):
            http_calls.append((args, kwargs))
            return None

        original_timeout = socket.getdefaulttimeout()
        try:
            with patch("socket.gethostbyname", side_effect=dns_fail_and_stop_on_fifth), patch(
                    "requests.get", side_effect=record_http):
                first = application.run_once(
                    application.snapshot(), stop_event=stop_event)
        finally:
            socket.setdefaulttimeout(original_timeout)

        self.assertEqual(5, len(dns_calls))
        self.assertTrue(first["stopped"])
        self.assertEqual([], http_calls)
        self.assertEqual([], application.notification_status()["entries"])

        # Phase 2: non-stopped DNS exhaustion still reports a failed channel attempt,
        # but its failure reason truthfully says no HTTP request was issued.
        application.clear_history()
        dns_calls.clear()
        never_stop = self._ImmediateEvent()
        original_timeout = socket.getdefaulttimeout()
        try:
            with patch("socket.gethostbyname", side_effect=socket.gaierror("dns down")), patch(
                    "requests.get", side_effect=record_http):
                application.run_once(application.snapshot(), stop_event=never_stop)
        finally:
            socket.setdefaulttimeout(original_timeout)

        self.assertEqual([], http_calls)
        status = application.notification_status()
        self.assertEqual(
            {"failed": 2, "submitted": 0, "delivered": 0}, status["summary"])
        self.assertEqual(2, len(status["entries"]))
        self.assertTrue(all(entry["status"] == "failed" for entry in status["entries"]))
        self.assertTrue(
            all("未发出请求" in entry["failure_reason"] for entry in status["entries"]))


if __name__ == "__main__":
    unittest.main()
