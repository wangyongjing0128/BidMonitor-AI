import base64
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

from apps.desktop.bidmonitor_desktop.application import DesktopApplication
from apps.desktop.bidmonitor_desktop.credentials import iter_secret_values


class IsolatedCredentialStore:
    """Deterministic Adapter: only this test instance owns these values."""

    def __init__(self):
        self.values = {}
        self.writes = []
        self.deletes = []
        self.fail_writes = set()
        self.fail_deletes = set()
        self.read_hook = None

    def read(self, secret_id):
        if self.read_hook is not None:
            self.read_hook(secret_id)
        return self.values.get(secret_id)

    def write(self, secret_id, value):
        if secret_id in self.fail_writes:
            raise RuntimeError(f"isolated write failure for {value}")
        self.values[secret_id] = value
        self.writes.append(secret_id)

    def delete(self, secret_id):
        if secret_id in self.fail_deletes:
            raise RuntimeError("isolated delete failure")
        self.values.pop(secret_id, None)
        self.deletes.append(secret_id)


class DesktopCredentialTest(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.home = Path(self.temporary_directory.name)
        self.store = IsolatedCredentialStore()
        self.application = DesktopApplication(
            home=self.home,
            credential_store=self.store,
            crawler_factory=lambda config: [],
        )

    def tearDown(self):
        self.application.close()
        self.temporary_directory.cleanup()

    def complete_config(self):
        return {
            "keywords": "无人机,巡检",
            "custom_sites": [{"name": "保留来源", "url": "https://example.test/notices"}],
            "enabled_sites": ["chinabidding"],
            "use_selenium": False,
            "email_enabled": False,
            "sms_enabled": True,
            "wechat_enabled": False,
            "voice_enabled": True,
            "ai": {
                "enable": False,
                "base_url": "https://ai.example.test/v1",
                "api_key": "new-ai-key-7",
                "model": "deterministic-model",
                "prompt": "保留用户筛选标准",
            },
            "email_configs": [{
                "sender": "sender@example.test", "receiver": "receiver@example.test",
                "smtp_server": "smtp.example.test", "smtp_port": 465,
                "password": "new-email-authorization-code-7", "use_ssl": True,
            }],
            "contacts": [{
                "name": "保留联系人", "enabled": False, "phone": "10000",
                "wechat_token": "new-contact-push-token-7",
                "email": {"address": "contact@example.test", "password": "new-contact-mail-code-7"},
            }],
            "sms_config": {
                "provider": "aliyun", "access_key_id": "new-sms-access-id-7",
                "access_key_secret": "new-sms-access-secret-7", "sign_name": "保留签名",
                "template_code": "SMS_TEMPLATE",
            },
            "wechat_config": {
                "provider": "enterprise", "token": "new-global-push-token-7",
                "webhook_url": "https://example.test/robot?key=new-webhook-secret-7",
            },
            "voice_config": {
                "provider": "aliyun", "access_key_id": "new-voice-access-id-7",
                "access_key_secret": "new-voice-access-secret-7", "tts_code": "TTS_TEMPLATE",
            },
            "theme": {"mode": "color", "bg": "#ffffff"},
        }

    def test_failed_secret_save_rolls_back_and_can_be_retried_without_plaintext(self):
        original = self.complete_config()
        self.application.save_config(original)
        before = self.application.config_file.read_bytes()
        stored_before = dict(self.store.values)
        updated = self.complete_config()
        updated["keywords"] = "失败回滚后保留的新普通配置"
        updated["ai"]["api_key"] = "updated-ai-key-that-must-be-rolled-back"
        updated["sms_config"]["access_key_secret"] = "updated-sms-secret-that-fails"
        self.store.fail_writes.add("sms_config.access_key_secret")

        with self.assertRaisesRegex(Exception, "凭据") as caught:
            self.application.save_config(updated)

        self.assertEqual(before, self.application.config_file.read_bytes())
        self.assertEqual(stored_before, self.store.values)
        self.assertNotIn(updated["ai"]["api_key"], str(caught.exception))
        self.assertNotIn(updated["sms_config"]["access_key_secret"], str(caught.exception))

        self.store.fail_writes.clear()
        self.application.save_config(updated)
        raw_text = self.application.config_file.read_text(encoding="utf-8")
        self.assertEqual(updated, self.application.load_config())
        self.assertNotIn(updated["ai"]["api_key"], raw_text)
        self.assertNotIn(updated["sms_config"]["access_key_secret"], raw_text)

    def test_legacy_plaintext_requires_consent_backs_up_without_secrets_and_verifies_migration(self):
        legacy = self.complete_config()
        legacy["email"] = {
            "sender": "legacy@example.test", "receiver": "legacy@example.test",
            "smtp_server": "smtp.example.test", "smtp_port": 465,
            "password": "legacy-top-level-mail-code-7",
        }
        legacy["contacts"][0]["email_password"] = "legacy-flat-contact-mail-code-7"
        legacy["notification"] = {"auth_code": "legacy-notification-auth-code-7"}
        self.application.config_file.write_text(
            json.dumps(legacy, ensure_ascii=False, indent=2), encoding="utf-8")
        before = self.application.config_file.read_bytes()

        pending = self.application.migrate_legacy_credentials()

        self.assertEqual("consent_required", pending["status"])
        self.assertEqual(before, self.application.config_file.read_bytes())
        self.assertEqual({}, self.store.values)
        self.assertEqual([], list(self.home.glob("*.credential-migration-*")))

        result = self.application.migrate_legacy_credentials(consent=True)

        self.assertEqual("migrated", result["status"])
        backup_file = Path(result["backup_file"])
        self.assertTrue(backup_file.is_file())
        backup_text = backup_file.read_text(encoding="utf-8")
        raw_text = self.application.config_file.read_text(encoding="utf-8")
        for _secret_id, value in iter_secret_values(legacy):
            self.assertNotIn(value, backup_text)
            self.assertNotIn(value, raw_text)
        self.assertEqual(legacy, self.application.load_config())
        self.assertEqual("legacy-top-level-mail-code-7", self.store.read("email.password"))
        self.assertEqual(
            "legacy-notification-auth-code-7", self.store.read("notification.auth_code"))
        self.assertEqual(
            "legacy-flat-contact-mail-code-7", self.store.read("contacts.0.email_password"))
        backup = json.loads(backup_text)
        self.assertEqual(legacy["custom_sites"], backup["custom_sites"])
        self.assertEqual(legacy["enabled_sites"], backup["enabled_sites"])
        self.assertEqual(legacy["theme"], backup["theme"])
        self.assertEqual(legacy["ai"]["prompt"], backup["ai"]["prompt"])
        self.assertFalse(backup["email_enabled"])
        self.assertTrue(backup["sms_enabled"])
        self.assertFalse(backup["wechat_enabled"])
        self.assertTrue(backup["voice_enabled"])
        self.assertFalse(backup["ai"]["enable"])
        self.assertFalse(backup["contacts"][0]["enabled"])

        repeated = self.application.migrate_legacy_credentials(consent=True)
        self.assertEqual("not_required", repeated["status"])
        backups = list(self.home.glob("*.credential-migration-*"))
        self.assertEqual(1, len(backups))
        # Windows may expose the same file through its 8.3 alias (RUNNER~1).
        # Compare file identity, not path spelling; retain count/content/migration checks.
        self.assertTrue(backup_file.samefile(backups[0]))

    def test_post_cleanup_read_failure_restores_legacy_configuration_and_allows_retry(self):
        legacy = self.complete_config()
        self.application.config_file.write_text(
            json.dumps(legacy, ensure_ascii=False, indent=2), encoding="utf-8")
        before = self.application.config_file.read_bytes()

        def fail_once_after_cleanup(secret_id):
            raw = json.loads(self.application.config_file.read_text(encoding="utf-8"))
            if secret_id == "ai.api_key" and "_credential_refs" in raw:
                self.store.read_hook = None
                raise RuntimeError("post-cleanup read failure: " + legacy["ai"]["api_key"])

        self.store.read_hook = fail_once_after_cleanup
        with self.assertRaisesRegex(Exception, "迁移失败") as caught:
            self.application.migrate_legacy_credentials(consent=True)

        self.assertEqual(before, self.application.config_file.read_bytes())
        self.assertEqual({}, self.store.values)
        self.assertNotIn(legacy["ai"]["api_key"], str(caught.exception))
        backups = list(self.home.glob("*.credential-migration-*"))
        self.assertEqual(1, len(backups))
        self.assertNotIn(legacy["ai"]["api_key"], backups[0].read_text(encoding="utf-8"))

        retried = self.application.migrate_legacy_credentials(consent=True)
        self.assertEqual("migrated", retried["status"])
        self.assertEqual(legacy, self.application.load_config())

    def test_diagnostic_export_and_log_text_mask_secrets_and_derived_authentication_material(self):
        config = self.complete_config()
        self.application.save_config(config)
        destination = self.home / "diagnostics.json"

        self.application.export_diagnostics(destination)
        text = destination.read_text(encoding="utf-8")
        diagnostic = json.loads(text)
        ai_key = config["ai"]["api_key"]
        encoded_key = base64.b64encode(ai_key.encode()).decode()
        signature = "derived-hmac-signature-7"
        log_text = self.application.redact_sensitive(
            f"Authorization: Bearer {ai_key}; Signature={signature}; "
            f"AUTH PLAIN {encoded_key}; webhook={config['wechat_config']['webhook_url']}")

        for _secret_id, value in iter_secret_values(config):
            self.assertNotIn(value, text)
            self.assertNotIn(value, log_text)
        self.assertNotIn(encoded_key, log_text)
        self.assertNotIn(signature, log_text)
        self.assertNotIn("Bearer " + ai_key, log_text)
        self.assertEqual("***已遮蔽***", diagnostic["configuration"]["ai"]["api_key"])
        self.assertEqual(config["custom_sites"], diagnostic["configuration"]["custom_sites"])
        self.assertEqual(config["enabled_sites"], diagnostic["configuration"]["enabled_sites"])
        self.assertFalse(diagnostic["configuration"]["email_enabled"])
        self.assertTrue(diagnostic["configuration"]["sms_enabled"])
        self.assertFalse(diagnostic["configuration"]["wechat_enabled"])
        self.assertTrue(diagnostic["configuration"]["voice_enabled"])

    def test_backup_secret_verification_failure_prevents_credential_writes(self):
        legacy = self.complete_config()
        legacy["diagnostic_note"] = "copied=" + legacy["ai"]["api_key"]
        self.application.config_file.write_text(json.dumps(legacy), encoding="utf-8")
        before = self.application.config_file.read_bytes()

        with patch("apps.desktop.bidmonitor_desktop.application.redact_structure",
                   side_effect=lambda config, secrets=(): config):
            with self.assertRaisesRegex(Exception, "备份.*验证|验证.*备份"):
                self.application.migrate_legacy_credentials(consent=True)

        self.assertEqual(before, self.application.config_file.read_bytes())
        self.assertEqual({}, self.store.values)
        self.assertEqual([], list(self.home.glob("*.credential-migration-*")))

    def test_backup_failure_prevents_all_migration_writes(self):
        legacy = self.complete_config()
        self.application.config_file.write_text(
            json.dumps(legacy, ensure_ascii=False, indent=2), encoding="utf-8")
        before = self.application.config_file.read_bytes()

        with patch("apps.desktop.bidmonitor_desktop.application.os.replace",
                   side_effect=OSError("isolated backup failure")):
            with self.assertRaisesRegex(Exception, "备份") as caught:
                self.application.migrate_legacy_credentials(consent=True)

        self.assertIn("失败", str(caught.exception))
        self.assertEqual(before, self.application.config_file.read_bytes())
        self.assertEqual({}, self.store.values)

    def test_legacy_cli_yaml_is_migrated_without_losing_nested_settings(self):
        config_file = self.home / "config" / "config.yaml"
        config_file.parent.mkdir(parents=True)
        legacy = self.complete_config()
        legacy["keywords"] = {"include": ["无人机"], "exclude": ["培训"]}
        legacy["crawler"] = {"enabled_sites": ["chinabidding"], "use_selenium": False}
        legacy[7] = "YAML 数字键必须保真"
        config_file.write_text(yaml.safe_dump(legacy, allow_unicode=True), encoding="utf-8")
        application = DesktopApplication(
            home=self.home, config_file=config_file, credential_store=self.store)
        self.addCleanup(application.close)

        result = application.migrate_legacy_credentials(consent=True)

        self.assertEqual("migrated", result["status"])
        self.assertEqual(legacy, application.load_config())
        backup_text = Path(result["backup_file"]).read_text(encoding="utf-8")
        for _secret_id, value in iter_secret_values(legacy):
            self.assertNotIn(value, backup_text)
        self.assertIn("include:", backup_text)
        self.assertIn("chinabidding", backup_text)

    def test_backup_also_masks_legacy_secret_copied_into_free_text(self):
        secret = "ci-legacy-secret-copied-into-note"
        derived = "ci-legacy-derived-signature-in-note"
        legacy = self.complete_config()
        legacy["ai"]["api_key"] = secret
        legacy["diagnostic_note"] = f"Authorization: Bearer {secret}; Signature={derived}"
        self.application.config_file.write_text(json.dumps(legacy), encoding="utf-8")

        result = self.application.migrate_legacy_credentials(consent=True)

        backup_text = Path(result["backup_file"]).read_text(encoding="utf-8")
        self.assertNotIn(secret, backup_text)
        self.assertNotIn(derived, backup_text)
        current_text = self.application.config_file.read_text(encoding="utf-8")
        self.assertNotIn(secret, current_text)
        self.assertNotIn(derived, current_text)
        cleaned_note = self.application.load_config()["diagnostic_note"]
        self.assertNotEqual(legacy["diagnostic_note"], cleaned_note)
        self.assertIn("已遮蔽", cleaned_note)

    def test_migration_never_claims_recovery_when_rollback_itself_fails(self):
        class RollbackFailureStore(IsolatedCredentialStore):
            def write(self, secret_id, value):
                if secret_id == "sms_config.access_key_secret":
                    self.fail_deletes.add("ai.api_key")
                    raise RuntimeError("stop after the first credential changed")
                return super().write(secret_id, value)

        store = RollbackFailureStore()
        application = DesktopApplication(home=self.home, credential_store=store)
        self.addCleanup(application.close)
        legacy = self.complete_config()
        application.config_file.write_text(json.dumps(legacy), encoding="utf-8")
        before = application.config_file.read_bytes()

        with self.assertRaisesRegex(Exception, "恢复未完成") as caught:
            application.migrate_legacy_credentials(consent=True)

        message = str(caught.exception)
        self.assertNotIn("已恢复旧配置与原凭据", message)
        self.assertNotIn(legacy["ai"]["api_key"], message)
        self.assertEqual(before, application.config_file.read_bytes())

    def test_attempted_write_that_takes_effect_before_raising_is_also_rolled_back(self):
        class ApplyThenFailStore(IsolatedCredentialStore):
            def write(self, secret_id, value):
                super().write(secret_id, value)
                if secret_id == "ai.api_key":
                    raise RuntimeError("write committed before this deterministic failure")

        store = ApplyThenFailStore()
        application = DesktopApplication(home=self.home, credential_store=store)
        self.addCleanup(application.close)

        with self.assertRaisesRegex(Exception, "已恢复原配置与原凭据"):
            application.save_config(self.complete_config())

        self.assertEqual({}, store.values)
        self.assertFalse(application.config_file.exists())

    def test_attempted_delete_that_takes_effect_before_raising_is_also_rolled_back(self):
        original = self.complete_config()
        self.application.save_config(original)
        before = self.application.config_file.read_bytes()
        stored_before = dict(self.store.values)

        class ApplyThenFailDeleteStore(IsolatedCredentialStore):
            def __init__(self, inner):
                super().__init__()
                self.values = inner

            def delete(self, secret_id):
                self.values.pop(secret_id, None)
                if secret_id == "ai.api_key":
                    raise RuntimeError("delete committed before this deterministic failure")

        store = ApplyThenFailDeleteStore(dict(stored_before))
        application = DesktopApplication(home=self.home, credential_store=store)
        self.addCleanup(application.close)
        updated = self.complete_config()
        updated["ai"]["api_key"] = ""

        with self.assertRaisesRegex(Exception, "已恢复原配置与原凭据"):
            application.save_config(updated)

        self.assertEqual(stored_before, store.values)
        self.assertEqual(before, application.config_file.read_bytes())

    def test_config_replace_that_takes_effect_before_raising_is_restored(self):
        import apps.desktop.bidmonitor_desktop.application as application_module
        real_replace = os.replace
        failed = []

        def replace_then_fail(source, destination):
            real_replace(source, destination)
            if Path(destination) == self.application.config_file and not failed:
                failed.append(True)
                raise OSError("configuration replaced before this deterministic failure")

        with patch.object(application_module.os, "replace", side_effect=replace_then_fail):
            with self.assertRaisesRegex(Exception, "已恢复原配置与原凭据"):
                self.application.save_config(self.complete_config())

        self.assertFalse(self.application.config_file.exists())
        self.assertEqual({}, self.store.values)

    def test_first_secret_save_failure_never_creates_a_plaintext_configuration(self):
        config = self.complete_config()
        self.store.fail_writes.add("ai.api_key")

        with self.assertRaisesRegex(Exception, "凭据"):
            self.application.save_config(config)

        self.assertFalse(self.application.config_file.exists())
        self.assertEqual({}, self.store.values)

    def test_removed_or_empty_secrets_delete_only_their_owned_adapter_entries(self):
        config = self.complete_config()
        self.application.save_config(config)
        updated = self.complete_config()
        updated["ai"]["api_key"] = ""
        updated["contacts"] = []
        del updated["voice_config"]

        self.application.save_config(updated)

        self.assertIsNone(self.store.read("ai.api_key"))
        self.assertIsNone(self.store.read("contacts.0.email.password"))
        self.assertIsNone(self.store.read("contacts.0.wechat_token"))
        self.assertIsNone(self.store.read("voice_config.access_key_id"))
        self.assertIsNone(self.store.read("voice_config.access_key_secret"))
        self.assertEqual("new-sms-access-secret-7", self.store.read("sms_config.access_key_secret"))
        raw_text = self.application.config_file.read_text(encoding="utf-8")
        self.assertNotIn("api_key", raw_text)
        self.assertNotIn("contacts.0", raw_text)
        self.assertNotIn("voice_config.access_key", raw_text)

    def test_auth_code_suffix_camel_case_and_chinese_secret_keys_are_not_left_in_config(self):
        config = self.complete_config()
        config["email"] = {
            "sender": "sender@example.test", "smtp_password": "ci-smtp-password-alias"}
        config["notification"] = {
            "auth_code": "ci-auth-code-alias", "clientSecret": "ci-client-secret-camel",
            "授权码": "ci-chinese-authorization-code",
        }

        self.application.save_config(config)

        self.assertEqual("ci-smtp-password-alias", self.store.read("email.smtp_password"))
        self.assertEqual("ci-auth-code-alias", self.store.read("notification.auth_code"))
        self.assertEqual("ci-client-secret-camel", self.store.read("notification.clientSecret"))
        self.assertEqual("ci-chinese-authorization-code", self.store.read("notification.授权码"))
        raw_text = self.application.config_file.read_text(encoding="utf-8")
        self.assertNotIn("ci-smtp-password-alias", raw_text)
        self.assertNotIn("ci-auth-code-alias", raw_text)
        self.assertNotIn("ci-client-secret-camel", raw_text)
        self.assertNotIn("ci-chinese-authorization-code", raw_text)
        loaded = self.application.load_config()
        self.assertEqual(config["notification"], loaded["notification"])

    def test_url_embedded_authentication_is_rejected_before_save_or_backup(self):
        config = self.complete_config()
        config["ai"]["base_url"] = "https://user:ci-url-password@ai.example.test/v1?api_key=ci-url-key"

        with self.assertRaisesRegex(Exception, "URL") as caught:
            self.application.save_config(config)

        self.assertNotIn("ci-url-password", str(caught.exception))
        self.assertNotIn("ci-url-key", str(caught.exception))
        self.assertFalse(self.application.config_file.exists())
        self.assertEqual({}, self.store.values)
        self.assertEqual([], list(self.home.glob("*.credential-migration-*")))

    @unittest.skipIf(os.name == "nt", "Windows CI 必须使用隔离 Adapter，不能触碰默认用户存储")
    def test_non_windows_failure_keeps_actionable_safe_reason(self):
        application = DesktopApplication(home=self.home)
        self.addCleanup(application.close)
        config = self.complete_config()

        with self.assertRaisesRegex(Exception, "仅在 Windows 上可用") as caught:
            application.save_config(config)

        self.assertNotIn(config["ai"]["api_key"], str(caught.exception))
        self.assertFalse(application.config_file.exists())

    def test_missing_credential_error_identifies_the_nonsecret_reference(self):
        config = self.complete_config()
        self.application.save_config(config)
        secret = config["ai"]["api_key"]
        self.store.values.pop("ai.api_key")

        with self.assertRaisesRegex(Exception, "缺少.*ai.api_key|ai.api_key.*缺少") as caught:
            self.application.load_config()

        self.assertNotIn(secret, str(caught.exception))

    def test_cli_migration_requires_explicit_yes_and_uses_the_same_module(self):
        from apps.desktop.bidmonitor_desktop.main import main

        legacy = self.complete_config()
        self.application.config_file.write_text(json.dumps(legacy), encoding="utf-8")
        before = self.application.config_file.read_bytes()

        self.assertEqual(2, main(["--migrate-credentials"], application=self.application))
        self.assertEqual(before, self.application.config_file.read_bytes())
        self.assertEqual({}, self.store.values)

        self.assertEqual(0, main(
            ["--migrate-credentials", "--yes"], application=self.application))
        self.assertEqual(legacy, self.application.load_config())
        self.assertNotIn(legacy["ai"]["api_key"],
                         self.application.config_file.read_text(encoding="utf-8"))

    def test_public_source_query_codes_survive_save_and_legacy_migration(self):
        source_url = "https://example.test/notices?code=1101&key=public-category&page=2"
        config = self.complete_config()
        config["custom_sites"] = [{"name": "公开分类来源", "url": source_url}]

        self.application.save_config(config)
        self.assertEqual(source_url, self.application.load_config()["custom_sites"][0]["url"])

        legacy_application = DesktopApplication(
            home=self.home / "legacy", credential_store=IsolatedCredentialStore())
        self.addCleanup(legacy_application.close)
        legacy_application.config_file.parent.mkdir(parents=True, exist_ok=True)
        legacy_application.config_file.write_text(json.dumps(config), encoding="utf-8")
        result = legacy_application.migrate_legacy_credentials(consent=True)
        self.assertEqual("migrated", result["status"])
        self.assertEqual(source_url,
                         legacy_application.load_config()["custom_sites"][0]["url"])

    def test_secret_equal_to_nonsecret_key_or_number_does_not_block_migration(self):
        legacy = self.complete_config()
        legacy["ai"]["api_key"] = "7"
        legacy["7"] = "同文字的非秘密键名"
        legacy["numeric_value"] = 7
        self.application.config_file.write_text(json.dumps(legacy), encoding="utf-8")

        result = self.application.migrate_legacy_credentials(consent=True)

        self.assertEqual("migrated", result["status"])
        loaded = self.application.load_config()
        self.assertEqual("同文字的非秘密键名", loaded["7"])
        self.assertEqual(7, loaded["numeric_value"])
        self.assertEqual("7", self.store.read("ai.api_key"))

    def test_save_return_value_matches_the_redacted_file_and_reload(self):
        config = self.complete_config()
        config["diagnostic_note"] = "copied=" + config["ai"]["api_key"]

        saved = self.application.save_config(config)
        loaded = self.application.load_config()

        self.assertEqual(loaded, saved)
        self.assertNotIn(config["ai"]["api_key"], saved["diagnostic_note"])
        self.assertIn("已遮蔽", saved["diagnostic_note"])

    def test_compact_access_key_aliases_are_stored_not_masked_into_oblivion(self):
        config = self.complete_config()
        config["legacy_notification"] = {
            "accesskeyid": "ci-compact-access-key-id",
            "accesskeysecret": "ci-compact-access-key-secret",
        }

        saved = self.application.save_config(config)

        self.assertEqual("ci-compact-access-key-id",
                         self.store.read("legacy_notification.accesskeyid"))
        self.assertEqual("ci-compact-access-key-secret",
                         self.store.read("legacy_notification.accesskeysecret"))
        self.assertEqual(config["legacy_notification"], saved["legacy_notification"])
        raw = self.application.config_file.read_text(encoding="utf-8")
        self.assertNotIn("ci-compact-access-key-id", raw)
        self.assertNotIn("ci-compact-access-key-secret", raw)

    def test_long_legacy_secret_used_as_a_dict_key_is_cleaned_without_short_value_false_positive(self):
        legacy = self.complete_config()
        secret = "ci-long-secret-used-as-name"
        legacy["ai"]["api_key"] = secret
        legacy[secret] = "秘密键名必须清理"
        self.application.config_file.write_text(json.dumps(legacy), encoding="utf-8")

        result = self.application.migrate_legacy_credentials(consent=True)

        self.assertEqual("migrated", result["status"])
        raw = self.application.config_file.read_text(encoding="utf-8")
        backup = Path(result["backup_file"]).read_text(encoding="utf-8")
        self.assertNotIn(secret, raw)
        self.assertNotIn(secret, backup)
        self.assertEqual(secret, self.application.load_config()["ai"]["api_key"])

    def test_new_secrets_use_the_adapter_and_never_enter_ordinary_configuration(self):
        original = self.complete_config()

        saved = self.application.save_config(original)
        raw_text = self.application.config_file.read_text(encoding="utf-8")
        raw = json.loads(raw_text)
        loaded = self.application.load_config()

        self.assertEqual(original, saved)
        self.assertEqual(original, loaded)
        self.assertEqual("new-ai-key-7", self.store.read("ai.api_key"))
        self.assertEqual(
            "new-email-authorization-code-7", self.store.read("email_configs.0.password"))
        self.assertEqual(
            "new-contact-mail-code-7", self.store.read("contacts.0.email.password"))
        self.assertEqual("new-contact-push-token-7", self.store.read("contacts.0.wechat_token"))
        self.assertEqual("new-sms-access-id-7", self.store.read("sms_config.access_key_id"))
        self.assertEqual("new-sms-access-secret-7", self.store.read("sms_config.access_key_secret"))
        self.assertEqual("new-global-push-token-7", self.store.read("wechat_config.token"))
        self.assertEqual(
            original["wechat_config"]["webhook_url"], self.store.read("wechat_config.webhook_url"))
        self.assertEqual("new-voice-access-id-7", self.store.read("voice_config.access_key_id"))
        self.assertEqual("new-voice-access-secret-7", self.store.read("voice_config.access_key_secret"))
        for secret_id, value in self.store.values.items():
            self.assertNotIn(value, raw_text, secret_id)
        self.assertNotIn("api_key", raw["ai"])
        self.assertNotIn("password", raw["email_configs"][0])
        self.assertNotIn("password", raw["contacts"][0]["email"])
        self.assertNotIn("wechat_token", raw["contacts"][0])
        self.assertEqual(original["custom_sites"], raw["custom_sites"])
        self.assertEqual(original["enabled_sites"], raw["enabled_sites"])
        self.assertEqual(original["theme"], raw["theme"])
        self.assertEqual(original["ai"]["prompt"], raw["ai"]["prompt"])
        self.assertFalse(raw["email_enabled"])
        self.assertTrue(raw["sms_enabled"])
        self.assertFalse(raw["wechat_enabled"])
        self.assertTrue(raw["voice_enabled"])
        self.assertFalse(raw["ai"]["enable"])
        self.assertFalse(raw["contacts"][0]["enabled"])

        restarted = DesktopApplication(home=self.home, credential_store=self.store)
        self.addCleanup(restarted.close)
        self.assertEqual(original, restarted.load_config())


if __name__ == "__main__":
    unittest.main()
