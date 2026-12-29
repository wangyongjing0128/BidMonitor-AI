import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from apps.desktop.bidmonitor_desktop.application import (
    AIConfigurationError, AIConsentRequired, DesktopApplication,
)
from apps.desktop.bidmonitor_desktop.ai_config import LEGACY_AI_FILTER_CRITERIA
from apps.desktop.bidmonitor_desktop.ai_guard import AIGuard
from apps.desktop.bidmonitor_desktop.storage.storage import BidInfo


class DeterministicAIAdapter:
    """No-network AI Adapter which records the complete production request."""

    def __init__(self):
        self.requests = []

    def __len__(self):
        # An empty recording Adapter is falsey; injection must never select real network.
        return len(self.requests)

    def request(self, method, url, headers, payload, timeout):
        self.requests.append({
            "method": method,
            "url": url,
            "headers": headers,
            "payload": payload,
            "timeout": timeout,
        })
        if method == "GET":
            return DeterministicAIResponse({"data": [{"id": "deterministic-model"}]})
        if payload and payload.get("max_tokens") == 64:
            return DeterministicAIResponse({"choices": [{"message": {"content": "OK"}}]})
        return DeterministicAIResponse()


class DeterministicAIResponse:
    status_code = 200

    def __init__(self, result=None):
        self.result = result or {
            "choices": [{"message": {"content": '{"relevant": true, "reason": "确定性相关"}'}}]
        }

    def json(self):
        return self.result


class IsolatedCredentialStore:
    def __init__(self):
        self.values = {}

    def read(self, secret_id):
        return self.values.get(secret_id)

    def write(self, secret_id, value):
        self.values[secret_id] = value

    def delete(self, secret_id):
        self.values.pop(secret_id, None)


class StaticCrawler:
    name = "AI 确定性来源"
    source_id = "custom:https://example.test/notices"
    source_url = "https://example.test/notices"
    last_status = "ok"
    last_error = ""

    def crawl(self, stop_event=None):
        return [BidInfo(
            title="完整公告标题：无人机巡检服务采购",
            url="https://example.test/notices/1",
            publish_date="2026-12-29",
            source=self.name,
            content="正文" * 500,
        )]


class AITransparencyTest(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.home = Path(self.temporary_directory.name)
        self.ai_adapter = DeterministicAIAdapter()
        self.credential_store = IsolatedCredentialStore()
        self.applications = []

    def tearDown(self):
        for application in self.applications:
            application.close()
        self.temporary_directory.cleanup()

    def application(self):
        application = DesktopApplication(
            home=self.home,
            crawler_factory=lambda config: [StaticCrawler()],
            credential_store=self.credential_store,
            ai_adapter=self.ai_adapter,
        )
        self.applications.append(application)
        return application

    def config(self):
        return {
            "keywords": "无人机",
            "exclude": "",
            "must_contain": "",
            "custom_sites": [{
                "name": "AI 确定性来源", "url": "https://example.test/notices",
            }],
            "enabled_sites": [],
            "use_selenium": False,
            "email_enabled": False,
            "sms_enabled": False,
            "wechat_enabled": False,
            "voice_enabled": False,
            "ai": {"enable": False},
        }

    def enabled_config(self):
        config = self.config()
        config["ai"] = {
            "enable": True,
            "base_url": "https://user-ai.example.test/v1/chat/completions",
            "api_key": "ci-ai-key-not-a-real-credential",
            "model": "deterministic-model",
            "prompt": "仅保留无人机巡检服务；排除单纯设备采购。",
        }
        return config

    def test_missing_ai_section_has_no_phantom_legacy_criteria(self):
        application = self.application()

        disclosure = application.ai_disclosure({})

        self.assertEqual("", disclosure["criteria"])
        self.assertEqual("empty", disclosure["criteria_source"])
        self.assertFalse(disclosure["confirmation_required"])

    def test_guard_without_acknowledgement_never_calls_adapter_outside_module(self):
        ai_config = self.enabled_config()["ai"]
        guard = AIGuard(ai_config, adapter=self.ai_adapter)

        relevant, reason = guard.check_relevance("完整公告标题", "正文")

        self.assertIsNone(relevant)
        self.assertIn("尚未确认", reason)
        self.assertEqual([], self.ai_adapter.requests)

    def test_first_enable_discloses_every_outbound_field_and_requires_consent(self):
        application = self.application()
        config = self.enabled_config()

        with self.assertRaises(AIConsentRequired):
            application.save_config(config)

        self.assertFalse(application.config_file.exists())
        self.assertEqual([], self.ai_adapter.requests)
        disclosure = application.ai_disclosure(config)
        self.assertEqual(config["ai"]["base_url"], disclosure["endpoint"])
        self.assertEqual(config["ai"]["prompt"], disclosure["criteria"])
        self.assertTrue(disclosure["complete_title"])
        self.assertEqual(800, disclosure["content_character_limit"])
        self.assertTrue(disclosure["confirmation_required"])
        self.assertIn("用户承担", disclosure["fee_notice"])
        for expected in (
                config["ai"]["base_url"], config["ai"]["prompt"],
                "完整标题", "正文前 800 字符", "费用"):
            self.assertIn(expected, disclosure["message"])

        saved = application.save_config(config, ai_consent=True)

        self.assertTrue(saved["ai"]["enable"])
        self.assertEqual(config["ai"]["prompt"], saved["ai"]["prompt"])
        self.assertFalse(application.ai_disclosure()["confirmation_required"])
        self.assertEqual([], self.ai_adapter.requests)

    def test_main_interface_sends_only_disclosed_fields_to_the_exact_endpoint(self):
        application = self.application()
        config = self.enabled_config()
        application.save_config(config, ai_consent=True)
        title = "完整公告标题：无人机巡检服务采购"
        content = "正文" * 500
        expected_payload = {
            "model": "deterministic-model",
            "messages": [
                {"role": "system", "content": config["ai"]["prompt"]},
                {"role": "user", "content": (
                    "项目标题: " + title + "\n项目内容: " + "正文" * 400
                )},
            ],
            "temperature": 0.1,
            "max_tokens": 300,
        }

        def real_request_forbidden(*args, **kwargs):
            raise AssertionError("测试禁止真实 AI 网络请求")

        with patch("requests.post", side_effect=real_request_forbidden), \
                patch("requests.request", side_effect=real_request_forbidden):
            result = application.run_once(application.snapshot())

        self.assertEqual(1, result["new_count"])
        self.assertEqual(1, len(self.ai_adapter.requests))
        self.assertEqual({
            "method": "POST",
            "url": "https://user-ai.example.test/v1/chat/completions",
            "headers": {
                "Content-Type": "application/json",
                "Authorization": "Bearer ci-ai-key-not-a-real-credential",
            },
            "payload": expected_payload,
            "timeout": (10, 45),
        }, self.ai_adapter.requests[0])

    def test_native_messages_contract_is_also_exact_and_no_network(self):
        application = self.application()
        config = self.enabled_config()
        config["ai"]["base_url"] = "https://user-ai.example.test/v1/messages"
        application.save_config(config, ai_consent=True)

        def real_request_forbidden(*args, **kwargs):
            raise AssertionError("测试禁止真实 AI 网络请求")
        with patch("requests.post", side_effect=real_request_forbidden), \
                patch("requests.request", side_effect=real_request_forbidden):
            result = application.run_once(application.snapshot())

        self.assertEqual(1, result["new_count"])
        self.assertEqual({
            "method": "POST",
            "url": "https://user-ai.example.test/v1/messages",
            "headers": {
                "Content-Type": "application/json",
                "Authorization": "Bearer ci-ai-key-not-a-real-credential",
                "x-api-key": "ci-ai-key-not-a-real-credential",
                "anthropic-version": "2023-06-01",
            },
            "payload": {
                "model": "deterministic-model",
                "system": config["ai"]["prompt"],
                "messages": [{"role": "user", "content": (
                    "项目标题: 完整公告标题：无人机巡检服务采购\n项目内容: "
                    + "正文" * 400
                )}],
                "temperature": 0.1,
                "max_tokens": 300,
            },
            "timeout": (10, 45),
        }, self.ai_adapter.requests[0])

    def test_enabled_ai_without_explicit_endpoint_returns_configuration_error(self):
        application = self.application()
        config = self.enabled_config()
        config["ai"]["base_url"] = ""

        with self.assertRaisesRegex(AIConfigurationError, "端点"):
            application.save_config(config, ai_consent=True)
        self.assertFalse(application.config_file.exists())

        # Reproduce an old enabled file without going through the new save gate.
        application.config_file.write_text(
            json.dumps(config, ensure_ascii=False), encoding="utf-8")
        before = application.config_file.read_bytes()
        error = application.validate_run(application.snapshot())
        self.assertEqual("AI_CONFIGURATION_ERROR", error["error_code"])
        self.assertIn("端点", error["configuration_error"])

        result = application.run_once(application.snapshot())

        self.assertEqual("AI_CONFIGURATION_ERROR", result["error_code"])
        self.assertEqual([], self.ai_adapter.requests)
        self.assertFalse(application.database_file.exists())
        self.assertEqual(before, application.config_file.read_bytes())

    def test_legacy_implicit_industry_criteria_are_visible_and_blocked_until_confirmed(self):
        application = self.application()
        legacy = self.enabled_config()
        del legacy["ai"]["prompt"]
        application.config_file.write_text(
            json.dumps(legacy, ensure_ascii=False), encoding="utf-8")
        before = application.config_file.read_bytes()

        disclosure = application.ai_disclosure()
        self.assertEqual(LEGACY_AI_FILTER_CRITERIA, disclosure["criteria"])
        self.assertEqual("legacy_implicit", disclosure["criteria_source"])
        self.assertIn(LEGACY_AI_FILTER_CRITERIA, disclosure["message"])
        self.assertTrue(disclosure["confirmation_required"])
        error = application.validate_run(application.snapshot())
        self.assertEqual("AI_CONFIRMATION_REQUIRED", error["error_code"])

        result = application.run_once(application.snapshot())
        self.assertEqual("AI_CONFIRMATION_REQUIRED", result["error_code"])
        self.assertEqual([], self.ai_adapter.requests)
        self.assertFalse(application.database_file.exists())
        self.assertEqual(before, application.config_file.read_bytes())

        # Credential migration stays independent and does not itself confirm AI criteria.
        migration = application.migrate_legacy_credentials(consent=True)
        self.assertEqual("migrated", migration["status"])
        self.assertNotIn("prompt", application.load_config()["ai"])
        self.assertTrue(application.ai_disclosure()["confirmation_required"])

        application.save_config(application.load_config(), ai_consent=True)
        raw = json.loads(application.config_file.read_text(encoding="utf-8"))
        self.assertEqual(LEGACY_AI_FILTER_CRITERIA, raw["ai"]["prompt"])
        self.assertNotIn("api_key", raw["ai"])

        def real_request_forbidden(*args, **kwargs):
            raise AssertionError("测试禁止真实 AI 网络请求")
        with patch("requests.post", side_effect=real_request_forbidden), \
                patch("requests.request", side_effect=real_request_forbidden):
            confirmed_result = application.run_once(application.snapshot())

        self.assertEqual(1, confirmed_result["new_count"])
        self.assertEqual(1, len(self.ai_adapter.requests))
        self.assertEqual(
            LEGACY_AI_FILTER_CRITERIA,
            self.ai_adapter.requests[0]["payload"]["messages"][0]["content"])

    def test_model_test_explains_cost_requires_consent_and_never_enables_screening(self):
        application = self.application()
        config = self.enabled_config()
        config["ai"]["enable"] = False
        application.save_config(config)
        before = application.config_file.read_bytes()

        def real_request_forbidden(*args, **kwargs):
            raise AssertionError("测试禁止真实 AI 网络请求")
        with patch("requests.post", side_effect=real_request_forbidden), \
                patch("requests.request", side_effect=real_request_forbidden):
            disclosure = application.ai_model_test_disclosure(config)
            self.assertIn("简短请求", disclosure["message"])
            self.assertIn("费用", disclosure["message"])
            self.assertIn("不会自动启用", disclosure["message"])
            self.assertEqual(config["ai"]["base_url"], disclosure["endpoint"])

            consent_required = application.test_ai_model(config)
            self.assertEqual("consent_required", consent_required["status"])
            self.assertEqual([], self.ai_adapter.requests)

            passed = application.test_ai_model(config, consent=True)

        self.assertEqual("passed", passed["status"])
        self.assertFalse(application.load_config()["ai"]["enable"])
        self.assertEqual(before, application.config_file.read_bytes())
        self.assertEqual(1, len(self.ai_adapter.requests))
        self.assertEqual({
            "method": "POST",
            "url": "https://user-ai.example.test/v1/chat/completions",
            "headers": {
                "Authorization": "Bearer ci-ai-key-not-a-real-credential",
                "Content-Type": "application/json",
            },
            "payload": {
                "model": "deterministic-model",
                "messages": [{"role": "user", "content": "Reply with OK only."}],
                "max_tokens": 64,
            },
            "timeout": (8, 35),
        }, self.ai_adapter.requests[0])

    def test_source_save_preserves_unconfirmed_legacy_ai_without_blocking(self):
        application = self.application()
        config = self.enabled_config()
        application.save_config(config, ai_consent=True)
        raw = json.loads(application.config_file.read_text(encoding="utf-8"))
        del raw["ai"]["prompt"]
        del raw["ai"]["transparency_acknowledgement"]
        application.config_file.write_text(
            json.dumps(raw, ensure_ascii=False), encoding="utf-8")
        before_ai = application.load_config()["ai"]
        stored_key = self.credential_store.read("ai.api_key")

        saved = application.register_source(
            "另一公开来源", "https://example.test/notices/2")

        self.assertEqual(before_ai, saved["ai"])
        self.assertNotIn("prompt", saved["ai"])
        self.assertTrue(application.ai_disclosure()["confirmation_required"])
        self.assertEqual(stored_key, self.credential_store.read("ai.api_key"))
        self.assertEqual([], self.ai_adapter.requests)
        self.assertEqual(2, len(saved["custom_sites"]))

    def test_model_list_discloses_derived_endpoint_key_and_requires_consent(self):
        application = self.application()
        config = self.enabled_config()
        config["ai"]["enable"] = False
        application.save_config(config)
        before = application.config_file.read_bytes()

        disclosure = application.ai_model_list_disclosure(config)
        self.assertEqual(
            "https://user-ai.example.test/v1/models", disclosure["endpoint"])
        self.assertIn("API Key", disclosure["message"])
        self.assertIn("费用", disclosure["message"])
        with self.assertRaises(AIConsentRequired):
            application.list_ai_models(config)
        self.assertEqual([], self.ai_adapter.requests)

        def real_request_forbidden(*args, **kwargs):
            raise AssertionError("测试禁止真实 AI 网络请求")
        with patch("requests.post", side_effect=real_request_forbidden), \
                patch("requests.request", side_effect=real_request_forbidden):
            models = application.list_ai_models(config, consent=True)

        self.assertEqual(["deterministic-model"], models)
        self.assertEqual(before, application.config_file.read_bytes())
        self.assertFalse(application.load_config()["ai"]["enable"])
        self.assertEqual({
            "method": "GET",
            "url": "https://user-ai.example.test/v1/models",
            "headers": {
                "Authorization": "Bearer ci-ai-key-not-a-real-credential",
                "Content-Type": "application/json",
            },
            "payload": None,
            "timeout": (8, 35),
        }, self.ai_adapter.requests[0])

    def test_model_change_requires_a_new_disclosure_acknowledgement(self):
        application = self.application()
        application.save_config(self.enabled_config(), ai_consent=True)
        before = application.config_file.read_bytes()
        changed = application.load_config()
        changed["ai"]["model"] = "different-cost-model"

        disclosure = application.ai_disclosure(changed)
        self.assertIn("different-cost-model", disclosure["message"])
        self.assertTrue(disclosure["confirmation_required"])
        with self.assertRaises(AIConsentRequired):
            application.save_config(changed)
        self.assertEqual(before, application.config_file.read_bytes())

        application.save_config(changed, ai_consent=True)
        self.assertFalse(application.ai_disclosure()["confirmation_required"])
        self.assertEqual([], self.ai_adapter.requests)

    def test_close_preference_saves_preserve_unconfirmed_legacy_ai(self):
        application = self.application()
        application.save_config(self.enabled_config(), ai_consent=True)
        raw = json.loads(application.config_file.read_text(encoding="utf-8"))
        del raw["ai"]["prompt"]
        del raw["ai"]["transparency_acknowledgement"]
        application.config_file.write_text(
            json.dumps(raw, ensure_ascii=False), encoding="utf-8")
        before_ai = application.load_config()["ai"]
        stored_key = self.credential_store.read("ai.api_key")

        application.clear_close_preference()
        cleared = application.load_config()
        self.assertEqual(before_ai, cleared["ai"])
        self.assertFalse(cleared["remember_close_action"])

        result = application.request_close(action="exit", remember=True)

        self.assertTrue(result["remembered"])
        remembered = application.load_config()
        self.assertEqual(before_ai, remembered["ai"])
        self.assertEqual("exit", remembered["close_action"])
        self.assertTrue(remembered["remember_close_action"])
        self.assertEqual(stored_key, self.credential_store.read("ai.api_key"))
        self.assertTrue(application.ai_disclosure()["confirmation_required"])
        self.assertEqual([], self.ai_adapter.requests)

    def test_disabled_ai_keeps_keyword_flow_and_creates_no_request(self):
        application = self.application()
        application.save_config(self.config())

        def real_request_forbidden(*args, **kwargs):
            raise AssertionError("测试禁止真实 AI 网络请求")
        with patch("requests.post", side_effect=real_request_forbidden), \
                patch("requests.request", side_effect=real_request_forbidden):
            result = application.run_once(application.snapshot())

        self.assertEqual(1, result["new_count"])
        self.assertEqual([], self.ai_adapter.requests)
        self.assertEqual([], result["ai_stats"]["ai_approved"])
        self.assertEqual([], result["ai_stats"]["ai_rejected"])
        self.assertEqual([], result["ai_stats"]["ai_pending"])


if __name__ == "__main__":
    unittest.main()
