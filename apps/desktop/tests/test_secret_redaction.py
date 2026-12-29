import unittest
from unittest.mock import patch

from apps.desktop.bidmonitor_desktop.ai_config import (
    AI_ACKNOWLEDGEMENT_KEY, acknowledgement,
)
from apps.desktop.bidmonitor_desktop.ai_guard import AIGuard
from apps.desktop.bidmonitor_desktop.notifier.email import EmailNotifier
from apps.desktop.bidmonitor_desktop.notifier.wechat import PushPlusNotifier
from apps.desktop.bidmonitor_desktop.notifier.sms import AliyunSMS
from apps.desktop.bidmonitor_desktop.notifier.voice import AliyunVoiceNotifier
from apps.desktop.bidmonitor_desktop.storage.storage import BidInfo


class SecretRedactionTest(unittest.TestCase):
    def test_email_authentication_exception_does_not_log_authorization_code(self):
        password = "ci-email-authorization-code-secret"
        config = {
            "smtp_server": "smtp.example.test", "smtp_port": 465,
            "sender": "sender@example.test", "receiver": "receiver@example.test",
            "password": password, "use_ssl": True,
        }

        class RejectingSMTP:
            def __init__(self, *args, **kwargs):
                pass

            def login(self, _sender, _password):
                raise __import__("smtplib").SMTPAuthenticationError(
                    535, ("AUTH PLAIN " + password).encode())

            def quit(self):
                pass

        with patch("smtplib.SMTP_SSL", RejectingSMTP):
            with self.assertLogs("notifier.email", level="ERROR") as logs:
                result = EmailNotifier(config).send([BidInfo(
                    title="测试公告", url="https://example.test/1", source="测试来源", publish_date="2026-12-29")])

        self.assertFalse(result)
        output = "\n".join(logs.output)
        self.assertNotIn(password, output)

    def test_ai_callback_exception_and_returned_reason_are_redacted(self):
        key = "ci-ai-key-secret"
        derived = "ci-derived-signature-secret"
        endpoint = "https://ai.example.test/v1/chat/completions"
        criteria = "显式筛选标准"

        class FailingAIAdapter:
            def request(self, *args, **kwargs):
                raise RuntimeError(f"Authorization: Bearer {key}; Signature={derived}")

        guard = AIGuard({
            "enable": True, "api_key": key, "base_url": endpoint,
            "model": "test-model", "prompt": criteria,
            AI_ACKNOWLEDGEMENT_KEY: acknowledgement(endpoint, criteria, "test-model"),
        }, adapter=FailingAIAdapter())
        callbacks = []
        guard.log_callback = callbacks.append

        with self.assertLogs("AIGuard", level="INFO") as logs:
            _relevant, reason = guard.check_relevance("测试公告")

        output = "\n".join(logs.output + callbacks + [reason])
        self.assertNotIn(key, output)
        self.assertNotIn(derived, output)

    def test_aliyun_sms_response_does_not_log_access_key_or_signature(self):
        access_id = "ci-aliyun-sms-access-id"
        client = AliyunSMS(access_id, "ci-aliyun-sms-secret", "测试签名", "TEMPLATE")
        captured = {}

        class Response:
            def json(self):
                return {"Code": "FAILED", "Message": str(captured)}

        def post(_url, data, timeout):
            captured.update(data)
            return Response()

        with patch("requests.post", side_effect=post):
            with self.assertLogs("sms.aliyun", level="ERROR") as logs:
                result = client.send("10000", [], {"count": 0, "source": "测试"})

        self.assertFalse(result)
        output = "\n".join(logs.output)
        self.assertNotIn(access_id, output)
        self.assertNotIn(captured["Signature"], output)

    def test_aliyun_voice_response_does_not_log_access_key_or_signature(self):
        access_id = "ci-aliyun-voice-access-id"
        client = AliyunVoiceNotifier(access_id, "ci-aliyun-voice-secret", "TEMPLATE")
        captured = {}

        class Response:
            def json(self):
                return {"Code": "FAILED", "Message": str(captured)}

        def get(_url, params, timeout):
            captured.update(params)
            return Response()

        with patch("apps.desktop.bidmonitor_desktop.notifier.voice._pre_resolve_dns", return_value=True), \
                patch("requests.get", side_effect=get):
            with self.assertLogs("root", level="ERROR") as logs:
                result = client.call("10000")

        self.assertFalse(result)
        output = "\n".join(logs.output)
        self.assertNotIn(access_id, output)
        self.assertNotIn(captured["Signature"], output)

    def test_pushplus_error_response_cannot_echo_token_or_signature_to_logs(self):
        token = "ci-pushplus-token-secret"
        derived = "ci-pushplus-derived-signature"

        class Response:
            def json(self):
                return {"code": 400, "msg": f"token={token}; Signature={derived}"}

        with patch("requests.post", return_value=Response()):
            with self.assertLogs("root", level="ERROR") as logs:
                result = PushPlusNotifier(token).send("测试标题", "测试内容")

        self.assertFalse(result)
        output = "\n".join(logs.output)
        self.assertNotIn(token, output)
        self.assertNotIn(derived, output)


if __name__ == "__main__":
    unittest.main()
