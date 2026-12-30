"""Issue #11: AI review-state behavior through the desktop Module Interface."""
import contextlib
import io
import json
import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import requests

from apps.desktop.bidmonitor_desktop.application import DesktopApplication
from apps.desktop.bidmonitor_desktop.storage.storage import BidInfo
from apps.desktop.tests.test_ai_transparency import IsolatedCredentialStore
from apps.desktop.tests.test_notification_ledger import DeterministicNotificationAdapter


class ScriptedAIResponse:
    def __init__(self, relevant=None, reason=""):
        self.status_code = 200
        if relevant is None:
            self.result = {"choices": [{"message": {"content": "not-json"}}]}
        else:
            content = json.dumps({"relevant": relevant, "reason": reason})
            self.result = {"choices": [{"message": {"content": content}}]}

    def json(self):
        return self.result


class ScriptedAIAdapter:
    """Deterministic paid-AI boundary: one scripted result per HTTP request."""

    def __init__(self, outcomes=()):
        self.outcomes = list(outcomes)
        self.requests = []

    def request(self, method, url, headers, payload, timeout):
        self.requests.append({
            "method": method, "url": url, "headers": headers,
            "payload": payload, "timeout": timeout,
        })
        outcome = self.outcomes.pop(0) if self.outcomes else ScriptedAIResponse(None)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class ReviewCrawler:
    name = "AI 三态确定性来源"
    source_id = "custom:https://example.test/notices"
    source_url = "https://example.test/notices"
    last_status = "ok"
    last_error = ""

    def __init__(self, bids=()):
        self.bids = list(bids)
        self.calls = 0

    def crawl(self, stop_event=None):
        self.calls += 1
        return list(self.bids)


class MutableClock:
    def __init__(self, value="2026-12-30T10:00:00+00:00"):
        self.value = datetime.fromisoformat(value)

    def __call__(self):
        return self.value.isoformat()

    def advance(self, seconds):
        from datetime import timedelta
        self.value += timedelta(seconds=seconds)


def notice(number, title):
    return BidInfo(
        title=title,
        url=f"https://example.test/notices/{number}",
        publish_date="2026-12-30",
        source=ReviewCrawler.name,
        content=f"公告 {number} 的完整正文",
    )


class AIReviewStatesTest(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.home = Path(self.temporary_directory.name)
        self.credentials = IsolatedCredentialStore()
        self.clock = MutableClock()
        self.applications = []

    def tearDown(self):
        for application in self.applications:
            application.close()
        self.temporary_directory.cleanup()

    def application(self, crawler, ai, notifications=None):
        application = DesktopApplication(
            home=self.home,
            crawler_factory=lambda config: [crawler],
            credential_store=self.credentials,
            ai_adapter=ai,
            notification_adapter=notifications,
            clock=self.clock,
        )
        self.applications.append(application)
        return application

    @staticmethod
    def config(email_enabled=False):
        return {
            "keywords": "无人机", "exclude": "", "must_contain": "",
            "enabled_sites": [],
            "custom_sites": [{
                "name": ReviewCrawler.name, "url": ReviewCrawler.source_url,
            }],
            "use_selenium": False,
            "contacts": [{
                "name": "AI 复核联系人", "enabled": True,
                "email": {"address": "review@example.test"},
            }],
            "email_enabled": email_enabled,
            "sms_enabled": False, "wechat_enabled": False, "voice_enabled": False,
            "ai": {
                "enable": True,
                "base_url": "https://user-ai.example.test/v1/chat/completions",
                "api_key": "issue-11-isolated-key",
                "model": "deterministic-model",
                "prompt": "只保留无人机巡检服务；排除单纯设备采购。",
            },
        }

    def save_enabled(self, application, email_enabled=False):
        application.save_config(self.config(email_enabled), ai_consent=True)

    def test_three_states_survive_restart_and_only_relevant_enters_notification_ledger(self):
        bids = [
            notice(1, "无人机巡检服务采购"),
            notice(2, "无人机设备采购"),
            notice(3, "无人机巡检待判定公告"),
        ]
        crawler = ReviewCrawler(bids)
        ai = ScriptedAIAdapter([
            ScriptedAIResponse(True, "符合巡检服务标准"),
            ScriptedAIResponse(False, "单纯设备采购，不符合"),
            ScriptedAIResponse(None),
        ])
        notifications = DeterministicNotificationAdapter([True])
        application = self.application(crawler, ai, notifications)
        self.save_enabled(application, email_enabled=True)

        result = application.run_once(application.snapshot())

        self.assertEqual(1, result["new_count"])
        self.assertEqual(3, len(ai.requests))
        total, rows = application.query_history()
        self.assertEqual(3, total)
        by_url = {row["url"]: row for row in rows}
        self.assertEqual("relevant", by_url[bids[0].url]["ai_state"])
        self.assertEqual("AI 相关公告", by_url[bids[0].url]["ai_state_label"])
        self.assertEqual("符合巡检服务标准", by_url[bids[0].url]["ai_reason"])
        self.assertEqual("rejected", by_url[bids[1].url]["ai_state"])
        self.assertEqual("已筛除公告", by_url[bids[1].url]["ai_state_label"])
        self.assertEqual("单纯设备采购，不符合", by_url[bids[1].url]["ai_reason"])
        self.assertEqual("pending", by_url[bids[2].url]["ai_state"])
        self.assertEqual("待复核公告", by_url[bids[2].url]["ai_state_label"])
        self.assertIn("AI返回格式无效", by_url[bids[2].url]["ai_reason"])
        for state, expected in (("relevant", bids[0]), ("rejected", bids[1]),
                                ("pending", bids[2])):
            count, filtered = application.query_history(ai_state=state)
            self.assertEqual(1, count)
            self.assertEqual([expected.url], [row["url"] for row in filtered])
        self.assertEqual(1, len(notifications.calls))
        self.assertEqual([bids[0].unique_id], notifications.calls[0]["bid_ids"])
        ledger = application.notification_status()["entries"]
        self.assertEqual([bids[0].unique_id], [entry["bid_id"] for entry in ledger])

        restarted = self.application(ReviewCrawler(bids), ai, notifications)
        self.assertEqual(rows, restarted.query_history()[1])
        restarted.run_once(restarted.snapshot())
        self.assertEqual(3, len(ai.requests))
        self.assertEqual(1, len(notifications.calls))
        self.assertEqual(3, restarted.query_history()[0])


    def test_channel_verification_and_ai_transitions_share_ledger_without_state_conflicts(self):
        bids = [
            notice(70, "无人机巡检服务相关"),
            notice(71, "无人机设备采购筛除"),
            notice(72, "无人机巡检等待复核"),
        ]
        ai = ScriptedAIAdapter([
            ScriptedAIResponse(True, "联合测试：相关"),
            ScriptedAIResponse(False, "联合测试：筛除"),
            ScriptedAIResponse(None),
            ScriptedAIResponse(True, "联合测试：复核后相关"),
        ])
        notifications = DeterministicNotificationAdapter([True, True, True, True])
        application = self.application(ReviewCrawler(bids), ai, notifications)
        self.save_enabled(application, email_enabled=True)
        email = {
            "smtp_server": "smtp.example.test", "smtp_port": 465,
            "sender": "sender@example.test", "receiver": "receiver@example.test",
            "password": "isolated-channel-evidence-secret",
        }
        verified = application.test_notification("email", email, consent=True)
        self.assertEqual("verified", verified["verification_state"])
        self.assertEqual("submitted", verified["evidence"]["status"])

        application.run_once(application.snapshot())

        # The second Adapter call is the first announcement notification, not the channel test.
        self.assertEqual(2, len(notifications.calls))
        self.assertEqual([bids[0].unique_id], notifications.calls[1]["bid_ids"])
        rows = {row["url"]: row for row in application.query_history()[1]}
        self.assertEqual("submitted", rows[bids[0].url]["notification_state"])
        self.assertEqual("ai_rejected", rows[bids[1].url]["notification_state"])
        self.assertEqual("已筛除，默认不通知", rows[bids[1].url]["notification_state_label"])
        self.assertEqual("ai_pending", rows[bids[2].url]["notification_state"])
        self.assertEqual("待复核，暂不通知", rows[bids[2].url]["notification_state_label"])
        self.assertEqual(
            [bids[0].unique_id],
            [entry["bid_id"] for entry in application.notification_status()["entries"]],
        )
        channel = next(item for item in application.notification_channels()["channels"]
                       if item["channel"] == "email")
        self.assertEqual("verified", channel["release_state"])
        self.assertEqual("2026-12-30T10:00:00+00:00", channel["verified_at"])

        corrected = application.correct_ai_rejection(
            bids[1].url, correction_reason="联合测试：人工纠正")
        self.assertEqual("corrected", corrected["status"])
        self.assertEqual(3, len(notifications.calls))
        self.assertEqual([bids[1].unique_id], notifications.calls[2]["bid_ids"])

        retried = application.retry_ai_pending()
        self.assertEqual("completed", retried["status"])
        self.assertEqual(1, retried["relevant"])
        self.assertEqual(4, len(notifications.calls))
        self.assertEqual([bids[2].unique_id], notifications.calls[3]["bid_ids"])
        self.assertEqual(4, len(ai.requests))
        self.assertEqual(3, application.ai_review_status()["relevant"])
        self.assertEqual(0, application.ai_review_status()["rejected"])
        self.assertEqual(0, application.ai_review_status()["pending"])
        ledger = application.notification_status()["entries"]
        self.assertEqual({bid.unique_id for bid in bids},
                         {entry["bid_id"] for entry in ledger})
        self.assertTrue(all(entry["status"] == "submitted" for entry in ledger))
        self.assertTrue(all(entry["attempts"] == 1 for entry in ledger))

        application.correct_ai_rejection(bids[1].url)
        application.retry_ai_pending()
        channel = next(item for item in application.notification_channels()["channels"]
                       if item["channel"] == "email")
        self.assertEqual("verified", channel["release_state"])
        self.assertEqual(4, len(notifications.calls))
        self.assertEqual(4, len(ai.requests))


    def test_user_correction_preserves_reason_respects_switch_and_deduplicates_ledger(self):
        rejected = [notice(10, "无人机设备采购甲"), notice(11, "无人机设备采购乙")]
        crawler = ReviewCrawler(rejected)
        ai = ScriptedAIAdapter([
            ScriptedAIResponse(False, "甲：原 AI 筛除理由"),
            ScriptedAIResponse(False, "乙：原 AI 筛除理由"),
        ])
        notifications = DeterministicNotificationAdapter([True])
        application = self.application(crawler, ai, notifications)
        self.save_enabled(application, email_enabled=False)
        application.run_once(application.snapshot())

        disabled = application.correct_ai_rejection(
            rejected[0].url, correction_reason="人工确认包含巡检服务")

        self.assertEqual("corrected", disabled["status"])
        self.assertFalse(disabled["notification_attempted"])
        self.assertEqual([], notifications.calls)
        self.assertEqual([], application.notification_status()["entries"])
        row = application.query_history(ai_state="relevant")[1][0]
        self.assertEqual(rejected[0].url, row["url"])
        self.assertEqual("甲：原 AI 筛除理由", row["ai_reason"])
        self.assertEqual("人工确认包含巡检服务", row["ai_correction_reason"])
        self.assertIsNotNone(row["ai_corrected_at"])

        enabled_config = application.load_config()
        enabled_config["email_enabled"] = True
        application.save_config(enabled_config)
        enabled = application.correct_ai_rejection(
            rejected[1].url, correction_reason="人工纠正后正常通知")

        self.assertTrue(enabled["notification_attempted"])
        self.assertEqual(1, len(notifications.calls))
        self.assertEqual(
            {rejected[0].unique_id, rejected[1].unique_id},
            set(notifications.calls[0]["bid_ids"]),
        )
        self.assertEqual("submitted", application.notification_status()["entries"][0]["status"])
        repeated = application.correct_ai_rejection(rejected[1].url)
        self.assertEqual("already_relevant", repeated["status"])
        self.assertFalse(repeated["notification_attempted"])

        restarted = self.application(ReviewCrawler(rejected), ai, notifications)
        restarted.run_once(restarted.snapshot())
        self.assertEqual(1, len(notifications.calls))
        self.assertEqual(2, len(ai.requests))
        self.assertEqual(2, restarted.query_history(ai_state="relevant")[0])


    def test_pending_retry_is_delayed_bounded_and_explicitly_restartable(self):
        pending = notice(20, "无人机巡检暂时失败")
        crawler = ReviewCrawler([pending])
        ai = ScriptedAIAdapter([
            ScriptedAIResponse(None), ScriptedAIResponse(None),
            ScriptedAIResponse(None), ScriptedAIResponse(True, "恢复后确认相关"),
        ])
        application = self.application(crawler, ai)
        self.save_enabled(application)
        application.run_once(application.snapshot())
        self.assertEqual(1, len(ai.requests))
        row = application.query_history(ai_state="pending")[1][0]
        self.assertEqual(1, row["ai_attempt_count"])
        self.assertEqual("2026-12-30T10:01:00+00:00", row["ai_next_retry_at"])

        application.run_once(application.snapshot())
        self.assertEqual(1, len(ai.requests), "退避时间前不能形成紧密重试")
        self.clock.advance(61)
        application.run_once(application.snapshot())
        self.assertEqual(2, len(ai.requests))
        self.clock.advance(61)
        application.run_once(application.snapshot())
        self.assertEqual(3, len(ai.requests))
        exhausted = application.query_history(ai_state="pending")[1][0]
        self.assertEqual(3, exhausted["ai_attempt_count"])
        self.assertIsNone(exhausted["ai_next_retry_at"])

        self.clock.advance(3600)
        application.run_once(application.snapshot())
        self.assertEqual(3, len(ai.requests), "自动预算耗尽后不得产生无限费用")
        stopped = threading.Event()
        stopped.set()
        stopped_result = application.retry_ai_pending(stop_event=stopped)
        self.assertTrue(stopped_result["stopped"])
        self.assertEqual(0, stopped_result["attempted"])
        self.assertEqual(3, len(ai.requests))

        manual = application.retry_ai_pending()
        self.assertEqual(1, manual["attempted"])
        self.assertEqual(1, manual["relevant"])
        self.assertEqual(4, len(ai.requests))
        self.assertEqual("relevant", application.query_history()[1][0]["ai_state"])


    def test_legacy_pending_migration_preserves_identity_ledger_and_recovery_truth(self):
        pending_only = notice(30, "旧版仅在旁表的待复核")
        duplicate = notice(31, "旧版已有公告和账本的待复核")
        database = self.home / "legacy-ai.db"
        with closing(sqlite3.connect(database)) as connection, connection:
            connection.execute("""
                CREATE TABLE bids (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    unique_id TEXT UNIQUE NOT NULL,
                    title TEXT NOT NULL, url TEXT NOT NULL,
                    publish_date TEXT, source TEXT, content TEXT, purchaser TEXT,
                    notified INTEGER DEFAULT 0,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                )
            """)
            connection.execute("""
                CREATE TABLE ai_pending (
                    unique_id TEXT PRIMARY KEY, bid_json TEXT NOT NULL,
                    reason TEXT NOT NULL, updated_at TEXT DEFAULT CURRENT_TIMESTAMP
                )
            """)
            connection.execute("""
                CREATE TABLE deliveries (
                    bid_id TEXT NOT NULL, channel TEXT NOT NULL, recipient TEXT NOT NULL,
                    success INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL DEFAULT 'failed',
                    contact_name TEXT NOT NULL DEFAULT '', failure_reason TEXT NOT NULL DEFAULT '',
                    receipt_id TEXT, delivered_at TEXT, attempts INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (bid_id, channel, recipient)
                )
            """)
            connection.execute("""
                INSERT INTO bids (unique_id, title, url, publish_date, source, content, notified)
                VALUES (?, ?, ?, ?, ?, ?, 1)
            """, (duplicate.unique_id, duplicate.title, duplicate.url,
                  duplicate.publish_date, duplicate.source, duplicate.content))
            for bid, reason in ((pending_only, "旧网络超时"), (duplicate, "旧模型限流")):
                connection.execute(
                    "INSERT INTO ai_pending VALUES (?, ?, ?, ?)",
                    (bid.unique_id, json.dumps(bid.__dict__, ensure_ascii=False),
                     reason, "2026-12-29T09:00:00+00:00"),
                )
            connection.execute("""
                INSERT INTO deliveries (
                    bid_id, channel, recipient, success, status, contact_name, attempts
                ) VALUES (?, 'email', 'old-recipient-hash', 1, 'submitted', '旧联系人', 2)
            """, (duplicate.unique_id,))
        before = database.read_bytes()
        ai = ScriptedAIAdapter([
            ScriptedAIResponse(True, "旧待复核甲恢复"),
            ScriptedAIResponse(True, "旧待复核乙恢复"),
        ])
        notifications = DeterministicNotificationAdapter([True])
        application = self.application(ReviewCrawler(), ai, notifications)
        application.database_file = database
        self.save_enabled(application, email_enabled=True)
        before_ledger = application.notification_status()["entries"]
        self.assertTrue(application.ai_review_status()["migration_required"])

        pending = application.migrate_ai_review_states()
        self.assertEqual("confirmation_required", pending["status"])
        self.assertEqual(2, pending["legacy_pending_count"])
        self.assertEqual(before, database.read_bytes())

        migrated = application.migrate_ai_review_states(confirmed=True)
        self.assertEqual("migrated", migrated["status"])
        self.assertEqual(1, migrated["created_notice_count"])
        self.assertEqual(1, migrated["reused_notice_count"])
        self.assertFalse(migrated["historical_rejections_recoverable"])
        self.assertIn("无法恢复", migrated["message"])
        self.assertTrue(Path(migrated["backup_file"]).is_file())
        from apps.desktop.bidmonitor_desktop.main import main
        cli_output = io.StringIO()
        with contextlib.redirect_stdout(cli_output):
            cli_status = main(["--migrate-ai-review", "--yes"], application=application)
        self.assertEqual(0, cli_status)
        self.assertIn("无需迁移", cli_output.getvalue())
        self.assertEqual(before_ledger, application.notification_status()["entries"])
        self.assertEqual(2, application.query_history()[0])
        self.assertEqual(2, application.query_history(ai_state="pending")[0])
        self.assertEqual([], ai.requests)
        self.assertEqual([], notifications.calls)

        restarted = self.application(ReviewCrawler(), ai, notifications)
        restarted.database_file = database
        by_url = {row["url"]: row for row in restarted.query_history()[1]}
        self.assertEqual("旧网络超时", by_url[pending_only.url]["ai_reason"])
        self.assertEqual("旧模型限流", by_url[duplicate.url]["ai_reason"])
        self.assertEqual(2, restarted.query_history()[0])
        self.assertEqual(before_ledger, restarted.notification_status()["entries"])

        reviewed = restarted.retry_ai_pending()
        self.assertEqual(2, reviewed["attempted"])
        self.assertEqual(2, restarted.query_history(ai_state="relevant")[0])
        self.assertEqual(2, restarted.query_history()[0])
        self.assertEqual(1, len(notifications.calls))
        self.assertEqual([pending_only.unique_id], notifications.calls[0]["bid_ids"])
        ledger = restarted.notification_status()["entries"]
        duplicate_entry = next(e for e in ledger if e["bid_id"] == duplicate.unique_id)
        self.assertEqual(2, duplicate_entry["attempts"])
        self.assertEqual(2, len(ledger))


    def test_pending_to_rejected_retains_reason_and_never_notifies(self):
        pending = notice(40, "无人机巡检待复核后筛除")
        ai = ScriptedAIAdapter([
            ScriptedAIResponse(None), ScriptedAIResponse(False, "复核后确认不是服务采购"),
        ])
        notifications = DeterministicNotificationAdapter([True, True])
        application = self.application(ReviewCrawler([pending]), ai, notifications)
        self.save_enabled(application, email_enabled=True)
        application.run_once(application.snapshot())
        self.assertEqual(1, application.ai_review_status()["pending"])
        self.clock.advance(61)

        application.run_once(application.snapshot())

        row = application.query_history(ai_state="rejected")[1][0]
        self.assertEqual("复核后确认不是服务采购", row["ai_reason"])
        self.assertEqual("已筛除，默认不通知", row["notification_state_label"])
        self.assertEqual([], notifications.calls)
        self.assertEqual([], application.notification_status()["entries"])
        self.assertEqual(0, application.query_history(notified="0")[0])
        export = self.home / "ai-review.csv"
        application.export_history(export, ai_state="rejected")
        content = export.read_text(encoding="utf-8-sig")
        self.assertIn("已筛除公告", content)
        self.assertIn("复核后确认不是服务采购", content)

    def test_disabled_ai_has_no_phantom_state_and_keyword_notification_is_unchanged(self):
        keyword_bid = notice(50, "无人机关键词流程公告")
        ai = ScriptedAIAdapter()
        notifications = DeterministicNotificationAdapter([True])
        application = self.application(ReviewCrawler([keyword_bid]), ai, notifications)
        config = self.config(email_enabled=True)
        config["ai"]["enable"] = False
        application.save_config(config)

        result = application.run_once(application.snapshot())

        self.assertEqual(1, result["new_count"])
        self.assertEqual([], ai.requests)
        row = application.query_history()[1][0]
        self.assertIsNone(row["ai_state"])
        self.assertEqual("无 AI 判定", row["ai_state_label"])
        self.assertEqual("", row["ai_reason"])
        self.assertEqual(1, application.query_history(ai_state="none")[0])
        self.assertEqual(1, application.ai_review_status()["unscored"])
        self.assertEqual(1, len(notifications.calls))
        self.assertEqual(keyword_bid.unique_id,
                         application.notification_status()["entries"][0]["bid_id"])


    def test_cli_history_correction_and_retry_use_the_same_module(self):
        from apps.desktop.bidmonitor_desktop.main import main

        bids = [
            notice(80, "无人机巡检 CLI 相关"),
            notice(81, "无人机设备 CLI 筛除"),
            notice(82, "无人机巡检 CLI 待复核"),
        ]
        ai = ScriptedAIAdapter([
            ScriptedAIResponse(True, "CLI 相关理由"),
            ScriptedAIResponse(False, "CLI 筛除理由"),
            ScriptedAIResponse(None),
            ScriptedAIResponse(True, "CLI 重试后相关"),
        ])
        application = self.application(ReviewCrawler(bids), ai)
        self.save_enabled(application)
        application.run_once(application.snapshot())

        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            status = main(["--history"], application=application)
        self.assertEqual(0, status)
        for expected in ("AI 相关公告", "已筛除公告", "待复核公告",
                         "CLI 相关理由", "CLI 筛除理由", "AI返回格式无效"):
            self.assertIn(expected, output.getvalue())
        filtered = io.StringIO()
        with contextlib.redirect_stdout(filtered):
            self.assertEqual(0, main(
                ["--history", "--history-ai-state", "rejected"],
                application=application))
        self.assertIn(bids[1].title, filtered.getvalue())
        self.assertNotIn(bids[0].title, filtered.getvalue())
        self.assertNotIn(bids[2].title, filtered.getvalue())

        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            status = main(["--correct-ai", bids[1].url], application=application)
        self.assertEqual(0, status)
        self.assertIn("AI 相关公告", output.getvalue())
        self.assertEqual(2, application.query_history(ai_state="relevant")[0])

        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            status = main(["--retry-ai"], application=application)
        self.assertEqual(0, status)
        self.assertIn("相关 1 条", output.getvalue())
        self.assertEqual(3, application.query_history(ai_state="relevant")[0])
        self.assertEqual(3, application.query_history()[0])


    def test_migration_rollback_and_reuse_count_include_only_actual_pending_duplicates(self):
        from apps.desktop.bidmonitor_desktop import ai_review

        unrelated = notice(90, "旧版普通公告")
        pending = notice(91, "旧版唯一待复核")
        database = self.home / "legacy-rollback.db"
        with closing(sqlite3.connect(database)) as connection, connection:
            connection.execute("""
                CREATE TABLE bids (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, unique_id TEXT UNIQUE NOT NULL,
                    title TEXT NOT NULL, url TEXT NOT NULL, publish_date TEXT,
                    source TEXT, content TEXT, purchaser TEXT,
                    notified INTEGER DEFAULT 0, created_at TEXT DEFAULT CURRENT_TIMESTAMP
                )
            """)
            connection.execute(
                "CREATE TABLE ai_pending (unique_id TEXT PRIMARY KEY, bid_json TEXT NOT NULL, reason TEXT NOT NULL, updated_at TEXT)"
            )
            connection.execute("""
                INSERT INTO bids (unique_id, title, url, publish_date, source, content, notified)
                VALUES (?, ?, ?, ?, ?, ?, 1)
            """, (unrelated.unique_id, unrelated.title, unrelated.url,
                  unrelated.publish_date, unrelated.source, unrelated.content))
            connection.execute(
                "INSERT INTO ai_pending VALUES (?, ?, ?, ?)",
                (pending.unique_id, json.dumps(pending.__dict__, ensure_ascii=False),
                 "待迁移原因", "2026-12-29T09:00:00+00:00"),
            )
        application = self.application(ReviewCrawler(), ScriptedAIAdapter())
        application.database_file = database
        real_verify = ai_review._verify
        calls = [0]

        def fail_after_publish(backup, candidate):
            calls[0] += 1
            result = real_verify(backup, candidate)
            if calls[0] == 2:
                raise RuntimeError("确定性发布后校验失败")
            return result

        with patch.object(ai_review, "_verify", side_effect=fail_after_publish):
            with self.assertRaisesRegex(RuntimeError, "已从迁移前备份恢复"):
                application.migrate_ai_review_states(confirmed=True)
        self.assertEqual(1, application.query_history()[0])
        self.assertEqual(0, application.query_history(ai_state="pending")[0])
        self.assertTrue(application.ai_review_status()["migration_required"])

        migrated = application.migrate_ai_review_states(confirmed=True)
        self.assertEqual(1, migrated["created_notice_count"])
        self.assertEqual(0, migrated["reused_notice_count"])
        self.assertEqual(2, application.query_history()[0])
        by_url = {row["url"]: row for row in application.query_history()[1]}
        self.assertIsNone(by_url[unrelated.url]["ai_state"])
        self.assertEqual("pending", by_url[pending.url]["ai_state"])
        self.assertEqual("待迁移原因", by_url[pending.url]["ai_reason"])


    def test_network_backoff_is_stoppable_without_a_tight_retry_loop(self):
        class StopAfterFirstRequest(ScriptedAIAdapter):
            def request(self, method, url, headers, payload, timeout):
                self.requests.append({"url": url, "payload": payload})
                stop.set()
                raise requests.ConnectionError("确定性网络中断")

        pending = notice(100, "无人机巡检停止测试")
        ai = StopAfterFirstRequest()
        application = self.application(ReviewCrawler([pending]), ai)
        self.save_enabled(application)
        stop = threading.Event()

        result = application.run_once(application.snapshot(), stop_event=stop)

        self.assertTrue(result["stopped"])
        self.assertEqual(1, len(ai.requests))
        row = application.query_history(ai_state="pending")[1][0]
        self.assertIn("任务已停止", row["ai_reason"])
        self.assertEqual([], application.notification_status()["entries"])


if __name__ == "__main__":
    unittest.main()
