import json
import tempfile
from email import message_from_string
from email.header import decode_header, make_header
from datetime import datetime as RealDatetime
import unittest
from pathlib import Path
from unittest.mock import patch

import contextlib
import io
import os
import threading

from apps.desktop.bidmonitor_desktop.application import BackupError, DesktopApplication
from apps.desktop.bidmonitor_desktop.main import main
from apps.desktop.tests.test_application import StaticCrawler
from apps.desktop.tests.test_credentials import IsolatedCredentialStore
from apps.desktop.tests.test_notification_ledger import DeterministicNotificationAdapter


def prepare_mismatched_restore_with_verified_email_setup(application):
    """Create a config-B backup and leave the live instance on config A (unverified yet)."""
    config_b = {
        "keywords": "无人机B",
        "enabled_sites": [],
        "custom_sites": [{"name": "来源B", "url": "https://example.test/source-b"}],
        "use_selenium": False,
        "email_enabled": False,
        "contacts": [{
            "name": "备份目标B", "enabled": True,
            "email": {"address": "b-target@example.test"},
        }],
        "ai": {"enable": False},
    }
    application.save_config(config_b)
    application.clear_history()  # Public Module entry that initializes real SQLite.
    backup_b = application.home / "backup-config-b.zip"
    application.create_backup(backup_b)

    config_a = dict(config_b, keywords="无人机A", email_enabled=True)
    config_a["contacts"] = [{
        "name": "当前目标A", "enabled": True,
        "email": {"address": "a-target@example.test"},
    }]
    application.save_config(config_a)
    email_cfg_a = {
        "smtp_server": "smtp.example.test", "smtp_port": 465,
        "sender": "sender@example.test", "receiver": "a-target@example.test",
        "password": "issue-18-isolated-smtp-secret",
    }
    return backup_b, email_cfg_a


class NotificationChannelEvidenceTest(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.home = Path(self.temporary_directory.name)
        self.applications = []

    def tearDown(self):
        for application in self.applications:
            application.close()
        self.temporary_directory.cleanup()

    def application(self, adapter=None, clock=None, **kwargs):
        application = DesktopApplication(
            home=self.home,
            notification_adapter=adapter,
            credential_store=IsolatedCredentialStore(),
            clock=clock or (lambda: "2026-12-30T01:30:00+00:00"),
            **kwargs,
        )
        self.applications.append(application)
        return application

    def test_release_state_lists_four_unverified_and_two_disabled_channels(self):
        status = self.application().notification_channels()
        channels = {channel["channel"]: channel for channel in status["channels"]}

        self.assertEqual({
            "email", "pushplus", "aliyun_sms", "aliyun_voice",
            "tencent_sms", "enterprise_wechat",
        }, set(channels))
        self.assertEqual({
            "verified": [],
            "unverified": ["邮件", "PushPlus", "阿里云短信", "阿里云语音"],
            "disabled": ["腾讯云短信", "企业微信"],
        }, status["release_notes"])
        for channel_id in ("email", "pushplus", "aliyun_sms", "aliyun_voice"):
            channel = channels[channel_id]
            self.assertEqual("submission", channel["capability"])
            self.assertEqual("unverified", channel["verification_state"])
            self.assertIsNone(channel["verified_at"])
            self.assertEqual("not_run", channel["evidence"]["status"])
            self.assertFalse(channel["enabled"])
            self.assertNotIn("已验证", channel["support_statement"])
        for channel_id in ("tencent_sms", "enterprise_wechat"):
            channel = channels[channel_id]
            self.assertEqual("disabled", channel["capability"])
            self.assertEqual("disabled", channel["release_state"])
            self.assertFalse(channel["enabled"])
            self.assertTrue(channel["disabled_reason"])
        self.assertNotIn("已验证渠道：邮件", status["summary"])


    def test_real_verification_requires_consent_and_failure_never_becomes_verified(self):
        adapter = DeterministicNotificationAdapter([False])
        application = self.application(adapter)
        config = {
            "provider": "aliyun",
            "access_key_id": "ci-sms-access-id",
            "access_key_secret": "ci-sms-access-secret",
            "sign_name": "隔离测试签名",
            "template_code": "ISOLATED_TEMPLATE",
        }
        recipient = "13800000000"

        pending = application.test_notification("sms", config, recipient)

        self.assertEqual("consent_required", pending["status"])
        self.assertFalse(pending["ok"])
        self.assertIn("可能产生费用", pending["message"])
        self.assertEqual([], adapter.calls)
        self.assertFalse((self.home / "notification-channel-evidence.json").exists())

        result = application.test_notification(
            "sms", config, recipient, consent=True)

        self.assertFalse(result["ok"])
        self.assertEqual("failed", result["status"])
        channels = {
            channel["channel"]: channel
            for channel in application.notification_channels()["channels"]
        }
        record = channels["aliyun_sms"]
        self.assertEqual("failed", record["verification_state"])
        self.assertEqual("unverified", record["release_state"])
        self.assertIsNone(record["verified_at"])
        self.assertEqual("2026-12-30T01:30:00+00:00", record["last_attempt_at"])
        self.assertEqual("failed", record["evidence"]["status"])
        persisted = (self.home / "notification-channel-evidence.json").read_text(
            encoding="utf-8")
        for private_value in (
                "ci-sms-access-id", "ci-sms-access-secret", recipient,
                "ISOLATED_TEMPLATE"):
            self.assertNotIn(private_value, persisted)
        self.assertNotIn("sha256:", persisted)
        self.assertNotIn("recipient_hash", persisted)


    def test_legacy_switches_remain_visible_but_simulated_providers_stay_disabled(self):
        application = self.application(config_file=self.home / "legacy.yaml")
        application.save_config({
            "keywords": {"include": ["无人机"], "exclude": []},
            "email": {
                "smtp_server": "smtp.example.test", "smtp_port": 465,
                "sender": "sender@example.test", "receiver": "receiver@example.test",
                "password": "isolated-email-secret",
            },
            "sms_enabled": True,
            "sms_config": {"provider": "tencent"},
            "wechat_enabled": True,
            "wechat_config": {"provider": "enterprise"},
            "voice_enabled": True,
            "ai": {"enable": False},
        })

        channels = {
            channel["channel"]: channel
            for channel in application.notification_channels()["channels"]
        }

        self.assertTrue(channels["email"]["enabled"])
        self.assertEqual("unverified", channels["email"]["release_state"])
        self.assertTrue(channels["aliyun_voice"]["enabled"])
        self.assertEqual("unverified", channels["aliyun_voice"]["release_state"])
        self.assertFalse(channels["aliyun_sms"]["enabled"])
        self.assertFalse(channels["tencent_sms"]["enabled"])
        self.assertEqual("disabled", channels["tencent_sms"]["release_state"])
        self.assertFalse(channels["pushplus"]["enabled"])
        self.assertFalse(channels["enterprise_wechat"]["enabled"])
        self.assertEqual("disabled", channels["enterprise_wechat"]["release_state"])


    def test_tencent_placeholder_and_enterprise_wechat_never_enter_automatic_flow(self):
        adapter = DeterministicNotificationAdapter([True, True])
        application = self.application(
            adapter, crawler_factory=lambda config: [StaticCrawler()])
        application.save_config({
            "keywords": "无人机", "exclude": "", "must_contain": "",
            "enabled_sites": [],
            "custom_sites": [{
                "name": "确定性公开来源", "url": "https://example.test/notices",
            }],
            "use_selenium": False,
            "contacts": [{
                "name": "隔离联系人", "enabled": True,
                "phone": "13800000000", "wechat_token": "isolated-pushplus-token",
            }],
            "email_enabled": False,
            "sms_enabled": True, "sms_config": {"provider": "tencent"},
            "wechat_enabled": True, "wechat_config": {"provider": "enterprise"},
            "voice_enabled": False,
            "ai": {"enable": False},
        })

        application.run_once(application.snapshot())

        self.assertEqual([], adapter.calls)
        self.assertEqual([], application.notification_status()["entries"])
        self.assertEqual(
            "disabled",
            application.test_notification(
                "sms", {"provider": "tencent"}, "13800000000", consent=True)["status"],
        )
        self.assertEqual(
            "disabled",
            application.test_notification(
                "wechat", {"provider": "enterprise"}, consent=True)["status"],
        )
        self.assertEqual([], adapter.calls)


    def test_email_adapter_covers_smtp_request_acceptance_refusal_and_state_mapping(self):
        requests = []

        class LocalSMTP:
            refused = {}

            def __init__(self, host, port, context=None, timeout=None):
                self.request = {
                    "host": host, "port": port, "timeout": timeout,
                    "ssl_context_present": context is not None,
                }
                requests.append(self.request)

            def login(self, sender, password):
                self.request["login"] = (sender, password)

            def sendmail(self, sender, receiver, message):
                self.request["sendmail"] = (sender, receiver, message)
                return dict(self.refused)

            def quit(self):
                self.request["quit"] = True

        application = self.application()
        config = {
            "smtp_server": "smtp.example.test", "smtp_port": 465, "use_ssl": True,
            "sender": "sender@example.test", "receiver": "receiver@example.test",
            "password": "isolated-smtp-secret",
        }

        with self.assertLogs("notifier.email", level="INFO") as email_logs:
            with patch(
                    "apps.desktop.bidmonitor_desktop.notifier.email.smtplib.SMTP_SSL",
                    LocalSMTP):
                accepted = application.test_notification("email", config, consent=True)

        self.assertNotIn("receiver@example.test", "\n".join(email_logs.output))
        self.assertTrue(accepted["ok"])
        self.assertEqual("submitted", accepted["status"])
        self.assertEqual("2026-12-30T01:30:00+00:00", accepted["verified_at"])
        self.assertEqual("smtp_acceptance", accepted["evidence"]["kind"])
        self.assertEqual(465, requests[0]["port"])
        self.assertEqual(30, requests[0]["timeout"])
        self.assertTrue(requests[0]["ssl_context_present"])
        self.assertEqual(
            ("sender@example.test", "isolated-smtp-secret"), requests[0]["login"])
        sender, receiver, message = requests[0]["sendmail"]
        self.assertEqual("sender@example.test", sender)
        self.assertEqual("receiver@example.test", receiver)
        parsed = message_from_string(message)
        self.assertEqual(
            "Test Email - Bid Monitor System",
            str(make_header(decode_header(parsed["Subject"]))),
        )
        record = next(channel for channel in application.notification_channels()["channels"]
                      if channel["channel"] == "email")
        self.assertEqual("verified", record["verification_state"])
        self.assertEqual("submitted", record["evidence"]["status"])
        self.assertNotEqual("delivered", record["evidence"]["status"])
        self.assertEqual(["邮件"], application.notification_channels()["release_notes"]["verified"])
        restarted = self.application()
        restarted_record = next(
            channel for channel in restarted.notification_channels()["channels"]
            if channel["channel"] == "email")
        self.assertEqual(record, restarted_record)

        LocalSMTP.refused = {"receiver@example.test": (550, b"isolated refusal")}
        with patch(
                "apps.desktop.bidmonitor_desktop.notifier.email.smtplib.SMTP_SSL",
                LocalSMTP):
            refused = application.test_notification("email", config, consent=True)

        self.assertFalse(refused["ok"])
        self.assertEqual("failed", refused["status"])
        record = next(channel for channel in application.notification_channels()["channels"]
                      if channel["channel"] == "email")
        self.assertEqual("failed", record["verification_state"])
        self.assertEqual("unverified", record["release_state"])
        self.assertIsNone(record["verified_at"])
        self.assertEqual([], application.notification_channels()["release_notes"]["verified"])


    def test_pushplus_adapter_covers_request_response_failure_and_submission_only(self):
        calls = []
        responses = [
            {"code": 200, "msg": "accepted"},
            {"code": 999, "msg": "token=isolated-pushplus-secret"},
        ]

        class Response:
            def __init__(self, payload):
                self.payload = payload

            def json(self):
                return self.payload

        def post(url, json, timeout):
            calls.append({"url": url, "json": json, "timeout": timeout})
            return Response(responses.pop(0))

        application = self.application()
        config = {"provider": "pushplus", "token": "isolated-pushplus-secret"}
        with patch(
                "apps.desktop.bidmonitor_desktop.notifier.wechat.requests.post",
                side_effect=post):
            accepted = application.test_notification("wechat", config, consent=True)

        self.assertTrue(accepted["ok"])
        self.assertEqual("submitted", accepted["status"])
        self.assertEqual("2026-12-30T01:30:00+00:00", accepted["verified_at"])
        self.assertEqual("pushplus_code_200", accepted["evidence"]["kind"])
        self.assertEqual("https://www.pushplus.plus/send", calls[0]["url"])
        self.assertEqual(10, calls[0]["timeout"])
        self.assertEqual("isolated-pushplus-secret", calls[0]["json"]["token"])
        self.assertEqual("html", calls[0]["json"]["template"])
        self.assertEqual("Bid Monitor 渠道验证", calls[0]["json"]["title"])
        self.assertNotIn("测试成功", calls[0]["json"]["content"])
        self.assertEqual(
            ["PushPlus"],
            application.notification_channels()["release_notes"]["verified"],
        )

        with patch(
                "apps.desktop.bidmonitor_desktop.notifier.wechat.requests.post",
                side_effect=post):
            failed = application.test_notification("wechat", config, consent=True)

        self.assertFalse(failed["ok"])
        self.assertEqual("failed", failed["status"])
        self.assertNotIn(
            "PushPlus", application.notification_channels()["release_notes"]["verified"])
        failed_record = next(
            channel for channel in application.notification_channels()["channels"]
            if channel["channel"] == "pushplus")
        self.assertEqual("unverified", failed_record["release_state"])
        self.assertIsNone(failed_record["verified_at"])
        persisted = (self.home / "notification-channel-evidence.json").read_text(
            encoding="utf-8")
        self.assertNotIn("isolated-pushplus-secret", persisted)


    def test_aliyun_sms_adapter_covers_signed_request_response_failure_and_provider_evidence(self):
        calls = []
        responses = [
            {"Code": "OK", "BizId": "isolated-sms-biz-id"},
            {"Code": "isv.TEST_FAILURE", "Message": "ci-sms-access-secret"},
        ]

        class Response:
            def __init__(self, payload):
                self.payload = payload

            def json(self):
                return self.payload

        def post(url, data, timeout):
            calls.append({"url": url, "data": dict(data), "timeout": timeout})
            return Response(responses.pop(0))

        application = self.application()
        config = {
            "provider": "aliyun", "access_key_id": "ci-sms-access-id",
            "access_key_secret": "ci-sms-access-secret", "sign_name": "隔离签名",
            "template_code": "ISOLATED_TEMPLATE",
        }
        with patch(
                "apps.desktop.bidmonitor_desktop.notifier.sms.requests.post",
                side_effect=post), patch(
                "apps.desktop.bidmonitor_desktop.notifier.sms.time.time",
                return_value=1767127200.0), patch(
                "apps.desktop.bidmonitor_desktop.notifier.sms.datetime") as channel_clock:
            channel_clock.utcnow.return_value = RealDatetime(2026, 12, 30, 1, 0, 0)
            with self.assertLogs("sms.aliyun", level="INFO") as sms_logs:
                accepted = application.test_notification(
                    "sms", config, "13800000000", consent=True)

        self.assertNotIn("13800000000", "\n".join(sms_logs.output))
        self.assertTrue(accepted["ok"])
        self.assertEqual("submitted", accepted["status"])
        self.assertEqual("2026-12-30T01:30:00+00:00", accepted["verified_at"])
        self.assertEqual("aliyun_send_sms_ok", accepted["evidence"]["kind"])
        self.assertEqual("BizId", accepted["evidence"]["provider_request_type"])
        self.assertNotIn("provider_request_hash", accepted["evidence"])
        request = calls[0]
        self.assertEqual("https://dysmsapi.aliyuncs.com/", request["url"])
        self.assertEqual(30, request["timeout"])
        self.assertEqual("SendSms", request["data"]["Action"])
        self.assertEqual("13800000000", request["data"]["PhoneNumbers"])
        self.assertEqual("隔离签名", request["data"]["SignName"])
        self.assertEqual("ISOLATED_TEMPLATE", request["data"]["TemplateCode"])
        self.assertEqual(
            {"count": "5", "source": "测试来源"},
            json.loads(request["data"]["TemplateParam"]),
        )
        self.assertEqual("2026-12-30T01:00:00Z", request["data"]["Timestamp"])
        self.assertEqual("1767127200.0", request["data"]["SignatureNonce"])
        self.assertTrue(request["data"]["Signature"])
        persisted = (self.home / "notification-channel-evidence.json").read_text(
            encoding="utf-8")
        for value in (
                "isolated-sms-biz-id", "ci-sms-access-id", "ci-sms-access-secret",
                "13800000000"):
            self.assertNotIn(value, persisted)

        with patch(
                "apps.desktop.bidmonitor_desktop.notifier.sms.requests.post",
                side_effect=post):
            failed = application.test_notification(
                "sms", config, "13800000000", consent=True)

        self.assertFalse(failed["ok"])
        self.assertEqual("failed", failed["status"])
        record = next(channel for channel in application.notification_channels()["channels"]
                      if channel["channel"] == "aliyun_sms")
        self.assertEqual("unverified", record["release_state"])
        self.assertIsNone(record["verified_at"])
        self.assertIsNone(record["evidence"]["provider_request_type"])


    def test_aliyun_voice_adapter_covers_signed_request_response_failure_and_provider_evidence(self):
        calls = []
        responses = [
            {"Code": "OK", "CallId": "isolated-voice-call-id"},
            {"Code": "isv.TEST_FAILURE", "Message": "ci-voice-access-secret"},
        ]

        class Response:
            def __init__(self, payload):
                self.payload = payload

            def json(self):
                return self.payload

        def get(url, params, timeout):
            calls.append({"url": url, "params": dict(params), "timeout": timeout})
            return Response(responses.pop(0))

        application = self.application()
        config = {
            "provider": "aliyun", "access_key_id": "ci-voice-access-id",
            "access_key_secret": "ci-voice-access-secret", "tts_code": "ISOLATED_TTS",
            "called_show_number": "96000",
        }
        with patch(
                "apps.desktop.bidmonitor_desktop.notifier.voice._pre_resolve_dns",
                return_value=True), patch(
                "apps.desktop.bidmonitor_desktop.notifier.voice.requests.get",
                side_effect=get), patch(
                "apps.desktop.bidmonitor_desktop.notifier.voice.uuid.uuid4",
                return_value="isolated-nonce"), patch(
                "apps.desktop.bidmonitor_desktop.notifier.voice.datetime") as channel_clock:
            channel_clock.utcnow.return_value = RealDatetime(2026, 12, 30, 1, 5, 0)
            with self.assertLogs(level="INFO") as voice_logs:
                accepted = application.test_notification(
                    "voice", config, "13800000000", consent=True)

        self.assertNotIn("13800000000", "\n".join(voice_logs.output))
        self.assertTrue(accepted["ok"])
        self.assertEqual("submitted", accepted["status"])
        self.assertEqual("2026-12-30T01:30:00+00:00", accepted["verified_at"])
        self.assertEqual("aliyun_single_call_by_tts_ok", accepted["evidence"]["kind"])
        self.assertEqual("CallId", accepted["evidence"]["provider_request_type"])
        self.assertNotIn("provider_request_hash", accepted["evidence"])
        request = calls[0]
        self.assertEqual("https://dyvmsapi.aliyuncs.com/", request["url"])
        self.assertEqual(30, request["timeout"])
        self.assertEqual("SingleCallByTts", request["params"]["Action"])
        self.assertEqual("13800000000", request["params"]["CalledNumber"])
        self.assertEqual("96000", request["params"]["CalledShowNumber"])
        self.assertEqual("ISOLATED_TTS", request["params"]["TtsCode"])
        self.assertEqual(
            {"count": "99", "source": "测试"},
            json.loads(request["params"]["TtsParam"]),
        )
        self.assertEqual("isolated-nonce", request["params"]["SignatureNonce"])
        self.assertEqual("2026-12-30T01:05:00Z", request["params"]["Timestamp"])
        self.assertTrue(request["params"]["Signature"])
        persisted = (self.home / "notification-channel-evidence.json").read_text(
            encoding="utf-8")
        for value in (
                "isolated-voice-call-id", "ci-voice-access-id", "ci-voice-access-secret",
                "13800000000", "96000"):
            self.assertNotIn(value, persisted)

        with patch(
                "apps.desktop.bidmonitor_desktop.notifier.voice._pre_resolve_dns",
                return_value=True), patch(
                "apps.desktop.bidmonitor_desktop.notifier.voice.requests.get",
                side_effect=get):
            failed = application.test_notification(
                "voice", config, "13800000000", consent=True)

        self.assertFalse(failed["ok"])
        self.assertEqual("failed", failed["status"])
        record = next(channel for channel in application.notification_channels()["channels"]
                      if channel["channel"] == "aliyun_voice")
        self.assertEqual("unverified", record["release_state"])
        self.assertIsNone(record["verified_at"])
        self.assertIsNone(record["evidence"]["provider_request_type"])


    def test_invalid_configuration_never_calls_adapter_or_records_a_pass(self):
        adapter = DeterministicNotificationAdapter([True, True, True])
        application = self.application(adapter)
        email = {
            "smtp_server": "smtp.example.test", "smtp_port": 0,
            "sender": "sender@example.test", "receiver": "receiver@example.test",
            "password": "isolated-secret",
        }
        voice = {
            "provider": "unknown", "access_key_id": "isolated-id",
            "access_key_secret": "isolated-secret", "tts_code": "TEMPLATE",
        }

        for channel, config, recipient in (
                ("wechat", {"provider": "pushplus", "token": ""}, None),
                ("email", email, None),
                ("voice", voice, "13800000000")):
            with self.subTest(channel=channel):
                result = application.test_notification(
                    channel, config, recipient, consent=True)
                self.assertFalse(result["ok"])
                self.assertEqual("invalid_configuration", result["status"])

        self.assertEqual([], adapter.calls)
        self.assertTrue((self.home / "notification-channel-evidence.json").exists())
        channels = {
            channel["channel"]: channel
            for channel in application.notification_channels()["channels"]
        }
        for channel_id in ("pushplus", "email", "aliyun_voice"):
            self.assertEqual("failed", channels[channel_id]["verification_state"])
            self.assertIsNone(channels[channel_id]["verified_at"])
        self.assertEqual([], application.notification_channels()["release_notes"]["verified"])


    def test_unsubstantiated_or_unsafe_persisted_delivery_evidence_is_not_publicly_verified(self):
        evidence_file = self.home / "notification-channel-evidence.json"
        evidence_file.write_text(json.dumps({
            "schema_version": 1,
            "channels": {
                "email": {
                    "verification_state": "verified",
                    "verified_at": "2026-12-30T00:00:00+00:00",
                    "last_attempt_at": "2026-12-30T00:00:00+00:00",
                    "evidence": {
                        "status": "delivered",
                        "summary": "person@example.test",
                        "recipient_hash": "person@example.test",
                        "receipt_hash": None,
                        "receipt_type": None,
                    },
                },
            },
        }), encoding="utf-8")

        status = self.application().notification_channels()
        record = next(channel for channel in status["channels"]
                      if channel["channel"] == "email")

        self.assertEqual("unverified", record["release_state"])
        self.assertEqual("unverified", record["verification_state"])
        self.assertIsNone(record["verified_at"])
        self.assertNotIn("person@example.test", json.dumps(status, ensure_ascii=False))
        self.assertNotIn("邮件", status["release_notes"]["verified"])


    def test_channel_delivery_evidence_requires_a_real_receipt_and_stores_only_its_type(self):
        adapter = DeterministicNotificationAdapter([
            {"status": "delivered", "receipt_id": "isolated-delivery-receipt"},
            {"status": "delivered"},
        ])
        application = self.application(adapter)
        config = {
            "smtp_server": "smtp.example.test", "smtp_port": 465,
            "sender": "sender@example.test", "receiver": "receiver@example.test",
            "password": "isolated-smtp-secret",
        }

        delivered = application.test_notification("email", config, consent=True)

        self.assertEqual("delivered", delivered["status"])
        self.assertEqual("verified", delivered["verification_state"])
        self.assertEqual("structured_receipt", delivered["evidence"]["receipt_type"])
        self.assertNotIn("receipt_hash", delivered["evidence"])
        persisted = (self.home / "notification-channel-evidence.json").read_text(
            encoding="utf-8")
        self.assertNotIn("isolated-delivery-receipt", persisted)
        self.assertNotIn("receiver@example.test", persisted)

        unproven = application.test_notification("email", config, consent=True)

        self.assertFalse(unproven["ok"])
        self.assertEqual("failed", unproven["status"])
        self.assertEqual("unverified", unproven["release_state"])
        self.assertIsNone(unproven["verified_at"])
        self.assertEqual([], application.notification_channels()["release_notes"]["verified"])


    def test_invalid_attempt_and_module_config_change_invalidate_prior_verification(self):
        adapter = DeterministicNotificationAdapter([True, True])
        application = self.application(adapter)
        config = {
            "smtp_server": "smtp.example.test", "smtp_port": 465,
            "sender": "sender@example.test", "receiver": "receiver@example.test",
            "password": "isolated-smtp-secret",
        }
        application.save_config({
            "email_enabled": False, "email_configs": [config], "ai": {"enable": False},
        })
        application.test_notification("email", config, consent=True)
        self.assertEqual(
            ["邮件"], application.notification_channels()["release_notes"]["verified"])

        invalid = dict(config, smtp_port=0)
        rejected = application.test_notification("email", invalid, consent=True)

        self.assertEqual("invalid_configuration", rejected["status"])
        record = next(channel for channel in application.notification_channels()["channels"]
                      if channel["channel"] == "email")
        self.assertEqual("failed", record["verification_state"])
        self.assertEqual("unverified", record["release_state"])
        self.assertIsNone(record["verified_at"])
        self.assertEqual(1, len(adapter.calls))

        application.test_notification("email", config, consent=True)
        self.assertEqual(
            ["邮件"], application.notification_channels()["release_notes"]["verified"])
        changed = application.load_config()
        changed["email_configs"][0]["receiver"] = "new-recipient@example.test"
        application.save_config(changed)

        record = next(channel for channel in application.notification_channels()["channels"]
                      if channel["channel"] == "email")
        self.assertEqual("unverified", record["verification_state"])
        self.assertEqual("unverified", record["release_state"])
        self.assertIsNone(record["verified_at"])
        self.assertEqual([], application.notification_channels()["release_notes"]["verified"])
        self.assertEqual(2, len(adapter.calls))


    def test_unknown_voice_provider_is_disabled_consistently_in_status_and_automatic_flow(self):
        adapter = DeterministicNotificationAdapter([True])
        application = self.application(
            adapter, crawler_factory=lambda config: [StaticCrawler()])
        voice = {
            "provider": "unknown", "access_key_id": "isolated-id",
            "access_key_secret": "isolated-secret", "tts_code": "TEMPLATE",
        }
        application.save_config({
            "keywords": "无人机", "exclude": "", "must_contain": "",
            "enabled_sites": [],
            "custom_sites": [{
                "name": "确定性公开来源", "url": "https://example.test/notices",
            }],
            "use_selenium": False,
            "contacts": [{"name": "隔离联系人", "phone": "13800000000"}],
            "voice_enabled": True, "voice_config": voice,
            "ai": {"enable": False},
        })

        application.run_once(application.snapshot())
        result = application.test_notification(
            "voice", voice, "13800000000", consent=True)
        record = next(channel for channel in application.notification_channels()["channels"]
                      if channel["channel"] == "aliyun_voice")

        self.assertEqual([], adapter.calls)
        self.assertEqual([], application.notification_status()["entries"])
        self.assertEqual("invalid_configuration", result["status"])
        self.assertFalse(record["enabled"])
        self.assertEqual("已禁用", record["enabled_label"])


    def test_non_writable_data_gate_blocks_request_before_adapter(self):
        adapter = DeterministicNotificationAdapter([True])
        application = self.application(adapter)
        config = {
            "smtp_server": "smtp.example.test", "smtp_port": 465,
            "sender": "sender@example.test", "receiver": "receiver@example.test",
            "password": "isolated-smtp-secret",
        }

        with patch.object(
                application, "_require_writable_data",
                side_effect=RuntimeError("隔离的待迁移写入闸门")):
            with self.assertRaisesRegex(RuntimeError, "待迁移"):
                application.test_notification("email", config, consent=True)

        self.assertEqual([], adapter.calls)
        self.assertFalse((self.home / "notification-channel-evidence.json").exists())


    def test_post_request_evidence_failure_is_visible_but_never_changes_submitted_to_failure(self):
        adapter = DeterministicNotificationAdapter([True])
        application = self.application(adapter)
        config = {
            "smtp_server": "smtp.example.test", "smtp_port": 465,
            "sender": "sender@example.test", "receiver": "receiver@example.test",
            "password": "isolated-smtp-secret",
        }

        with patch(
                "apps.desktop.bidmonitor_desktop.application.record_evidence",
                side_effect=OSError("isolated full disk")):
            result = application.test_notification("email", config, consent=True)

        self.assertEqual(1, len(adapter.calls))
        self.assertEqual("submitted", result["status"])
        self.assertFalse(result["ok"])
        self.assertEqual("evidence_error", result["verification_state"])
        self.assertEqual("unverified", result["release_state"])
        self.assertIsNone(result["verified_at"])
        self.assertIn("已提交", result["message"])
        self.assertIn("证据保存失败", result["message"])
        self.assertIn("不要直接重复", result["message"])
        self.assertNotIn("isolated full disk", result["message"])
        self.assertEqual([], application.notification_channels()["release_notes"]["verified"])


    def test_evidence_preflight_failure_blocks_the_channel_request(self):
        adapter = DeterministicNotificationAdapter([True])
        application = self.application(adapter)
        config = {
            "smtp_server": "smtp.example.test", "smtp_port": 465,
            "sender": "sender@example.test", "receiver": "receiver@example.test",
            "password": "isolated-smtp-secret",
        }

        with patch(
                "apps.desktop.bidmonitor_desktop.application.begin_verification",
                side_effect=OSError("isolated read-only directory")):
            result = application.test_notification("email", config, consent=True)

        self.assertFalse(result["ok"])
        self.assertEqual("evidence_unavailable", result["status"])
        self.assertIn("未创建第三方请求", result["message"])
        self.assertNotIn("isolated read-only directory", result["message"])
        self.assertEqual([], adapter.calls)


    def test_restore_invalidates_stale_channel_evidence_only_after_successful_restore(self):
        adapter = DeterministicNotificationAdapter([True])
        application = self.application(adapter)
        backup_b, email_cfg_a = prepare_mismatched_restore_with_verified_email_setup(application)

        verified = application.test_notification("email", email_cfg_a, consent=True)
        self.assertEqual("verified", verified["verification_state"])
        email_record = next(item for item in application.notification_channels()["channels"]
                            if item["channel"] == "email")
        self.assertEqual("verified", email_record["release_state"])
        self.assertTrue((self.home / "notification-channel-evidence.json").is_file())

        corrupt = self.home / "corrupt-not-a-backup.zip"
        corrupt.write_bytes(b"not-a-zip")
        with self.assertRaises(Exception):
            application.restore_backup(corrupt, confirmed=True)

        # Failed restore left config A in place, so config A's matching evidence remains valid.
        still_verified = next(item for item in application.notification_channels()["channels"]
                              if item["channel"] == "email")
        self.assertEqual("verified", still_verified["release_state"])

        restored = application.restore_backup(backup_b, confirmed=True)

        self.assertEqual("restored", restored["status"])
        self.assertEqual(
            "b-target@example.test",
            application.load_config()["contacts"][0]["email"]["address"])
        catalog = application.notification_channels()
        email = next(item for item in catalog["channels"] if item["channel"] == "email")
        self.assertEqual("unverified", email["release_state"])
        self.assertEqual("unverified", email["verification_state"])
        self.assertIsNone(email["verified_at"])
        self.assertEqual("not_run", email["evidence"]["status"])
        self.assertNotIn("已验证本次", email["support_statement"])
        self.assertEqual([], catalog["release_notes"]["verified"])

        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            cli_status = main(["--notification-channels"], application=application)
        self.assertEqual(0, cli_status)
        self.assertIn("邮件 | 发布状态：未验证", output.getvalue())
        self.assertNotIn("邮件 | 发布状态：已验证", output.getvalue())

        restarted = DesktopApplication(
            home=self.home, credential_store=IsolatedCredentialStore(),
            notification_adapter=adapter,
        )
        self.applications.append(restarted)
        restarted_email = next(
            item for item in restarted.notification_channels()["channels"]
            if item["channel"] == "email")
        self.assertEqual("unverified", restarted_email["release_state"])

    def test_restore_aborts_before_replacing_data_when_evidence_file_is_locked(self):
        adapter = DeterministicNotificationAdapter([True])
        application = self.application(adapter)
        backup_b, email_cfg_a = prepare_mismatched_restore_with_verified_email_setup(application)
        application.test_notification("email", email_cfg_a, consent=True)
        before_config = application.config_file.read_bytes()
        evidence_file = (self.home / "notification-channel-evidence.json").resolve()

        real_replace = os.replace
        real_unlink = Path.unlink

        def locked_replace(source, destination):
            if (Path(source).resolve() == evidence_file
                    or Path(destination).resolve() == evidence_file):
                raise PermissionError("deterministic locked evidence file")
            return real_replace(source, destination)

        def locked_unlink(path_obj, *args, **kwargs):
            if path_obj.resolve() == evidence_file:
                raise PermissionError("deterministic locked evidence file")
            return real_unlink(path_obj, *args, **kwargs)

        with patch("os.replace", side_effect=locked_replace), patch.object(
                Path, "unlink", autospec=True, side_effect=locked_unlink):
            with self.assertRaisesRegex(BackupError, "证据"):
                application.restore_backup(backup_b, confirmed=True)

        self.assertEqual(before_config, application.config_file.read_bytes())
        email_record = next(item for item in application.notification_channels()["channels"]
                            if item["channel"] == "email")
        self.assertEqual("verified", email_record["release_state"])

    def test_restore_refuses_while_channel_verification_is_in_flight(self):
        class BlockingAdapter:
            def __init__(self):
                self.entered = threading.Event()
                self.release = threading.Event()
                self.calls = 0

            def send(self, channel, address, bids, config):
                self.calls += 1
                self.entered.set()
                self.release.wait(10)
                return True

        adapter = BlockingAdapter()
        application = self.application(adapter)
        backup_b, email_cfg_a = prepare_mismatched_restore_with_verified_email_setup(application)

        results = []
        worker = threading.Thread(
            target=lambda: results.append(
                application.test_notification("email", email_cfg_a, consent=True)),
            daemon=True,
        )
        worker.start()
        self.assertTrue(adapter.entered.wait(5), "渠道验证未进入外部请求阶段")
        try:
            with self.assertRaisesRegex(RuntimeError, "渠道验证"):
                application.restore_backup(backup_b, confirmed=True)
            self.assertEqual(
                "a-target@example.test",
                application.load_config()["contacts"][0]["email"]["address"])
        finally:
            adapter.release.set()
            worker.join(5)

        self.assertFalse(worker.is_alive())
        self.assertEqual(1, len(results))
        self.assertEqual("verified", results[0]["verification_state"])
        email_during = next(item for item in application.notification_channels()["channels"]
                            if item["channel"] == "email")
        self.assertEqual("verified", email_during["release_state"])

        restored = application.restore_backup(backup_b, confirmed=True)
        self.assertEqual("restored", restored["status"])
        email_after = next(item for item in application.notification_channels()["channels"]
                           if item["channel"] == "email")
        self.assertEqual("unverified", email_after["release_state"])
        self.assertEqual([], list(self.home.glob(".notification-evidence-*.retire")))

    def test_incomplete_restore_rollback_does_not_restore_mismatched_evidence(self):
        adapter = DeterministicNotificationAdapter([True])
        application = self.application(adapter)
        backup_b, email_cfg_a = prepare_mismatched_restore_with_verified_email_setup(application)
        application.test_notification("email", email_cfg_a, consent=True)
        evidence_file = self.home / "notification-channel-evidence.json"

        real_replace = os.replace
        config_replace_calls = []

        def partial_replace_failure(source, destination):
            dst = Path(destination).resolve()
            if dst == application.config_file.resolve():
                config_replace_calls.append(1)
                if len(config_replace_calls) > 1:
                    raise OSError("deterministic config rollback replace failure")
                return real_replace(source, destination)
            if dst == application.database_file.resolve():
                raise OSError("deterministic database replace failure")
            return real_replace(source, destination)

        with patch("os.replace", side_effect=partial_replace_failure):
            with self.assertRaisesRegex(BackupError, "自动回滚未完成"):
                application.restore_backup(backup_b, confirmed=True)

        # Config on disk is now backup B's config, not config A's.
        self.assertEqual(
            "b-target@example.test",
            application.load_config()["contacts"][0]["email"]["address"])
        self.assertFalse(evidence_file.exists(), "回滚不完整却放回与现配置不匹配的旧证据")
        email = next(item for item in application.notification_channels()["channels"]
                     if item["channel"] == "email")
        self.assertEqual("unverified", email["release_state"])
        self.assertIsNone(email["verified_at"])
        self.assertEqual([], list(self.home.glob(".notification-evidence-*.retire")))


if __name__ == "__main__":
    unittest.main()
