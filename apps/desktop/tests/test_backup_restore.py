import base64
import contextlib
import hashlib
import io
import json
import os
import shutil
import tempfile
import threading
import unittest
import zipfile
import warnings
from pathlib import Path
from unittest.mock import patch

import yaml

from apps.desktop.bidmonitor_desktop.application import DesktopApplication
from apps.desktop.bidmonitor_desktop.main import main
from apps.desktop.bidmonitor_desktop.storage.storage import BidInfo
from apps.desktop.tests.test_ai_transparency import DeterministicAIAdapter
from apps.desktop.tests.test_application import BlockingCrawler
from apps.desktop.tests.test_lifecycle import ImmediateCrawler
from apps.desktop.tests.test_credentials import IsolatedCredentialStore


class BackupCrawler:
    name = "备份公开来源"
    last_status = "ok"
    last_error = ""

    def crawl(self, stop_event=None):
        return [BidInfo(
            title="备份恢复验收公告",
            url="https://example.test/notices/backup-8",
            publish_date="2026-12-29",
            source=self.name,
        )]


class CurrentCrawler:
    name = "当前公开来源"
    last_status = "ok"
    last_error = ""

    def crawl(self, stop_event=None):
        return [BidInfo(
            title="恢复前当前公告",
            url="https://example.test/notices/current-8",
            publish_date="2026-12-29",
            source=self.name,
        )]


class DesktopBackupRestoreTest(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_directory.name)
        self.home = self.root / "desktop-data"
        self.store = IsolatedCredentialStore()
        self.applications = []

    def tearDown(self):
        for application in self.applications:
            application.close()
        self.temporary_directory.cleanup()

    def application(self, home=None, store=None, crawler_factory=None, ai_adapter=None):
        application = DesktopApplication(
            home=home or self.home,
            credential_store=store or self.store,
            crawler_factory=crawler_factory or (lambda config: [BackupCrawler()]),
            clock=lambda: "2026-12-29T10:00:00+00:00",
            ai_adapter=ai_adapter,
        )
        self.applications.append(application)
        return application

    def config(self):
        return {
            "keywords": "无人机,备份恢复",
            "exclude": "",
            "must_contain": "",
            "interval": 35,
            "enabled_sites": [],
            "custom_sites": [{
                "name": BackupCrawler.name,
                "url": "https://example.test/notices",
            }],
            "use_selenium": False,
            "contacts": [],
            "email_enabled": False,
            "sms_enabled": False,
            "wechat_enabled": False,
            "voice_enabled": False,
            "ai": {
                "enable": False,
                "base_url": "https://ai.example.test/v1",
                "api_key": "issue-8-isolated-ai-secret",
                "prompt": "保留这条普通 AI 筛选标准",
            },
            "theme": {"bg": "#102030"},
        }

    def populate(self, application):
        application.save_config(self.config())
        result = application.run_once(application.snapshot())
        self.assertEqual(1, result["new_count"], result)

    def test_create_and_verify_backup_contains_consistent_data_but_no_credentials(self):
        application = self.application()
        self.populate(application)
        destination = self.root / "desktop-backup.zip"
        secret = self.config()["ai"]["api_key"]

        created = application.create_backup(destination)
        verified = application.verify_backup(destination)

        self.assertEqual(str(destination.resolve()), created["backup_file"])
        self.assertEqual("valid", verified["status"])
        self.assertTrue(destination.is_file())
        with zipfile.ZipFile(destination) as archive:
            self.assertEqual(
                {"manifest.json", "config.json", "bids.db"}, set(archive.namelist()))
            manifest_bytes = archive.read("manifest.json")
            config_bytes = archive.read("config.json")
            database_bytes = archive.read("bids.db")
        manifest = json.loads(manifest_bytes)
        ordinary = json.loads(config_bytes)
        self.assertFalse(manifest["contains_credentials"])
        self.assertTrue(manifest["requires_reauthorization"])
        self.assertNotIn("api_key", ordinary["ai"])
        self.assertNotIn("_credential_refs", ordinary)
        self.assertEqual(self.config()["ai"]["prompt"], ordinary["ai"]["prompt"])
        self.assertEqual(self.config()["theme"], ordinary["theme"])
        for payload in (manifest_bytes, config_bytes, database_bytes):
            self.assertNotIn(secret.encode("utf-8"), payload)
            self.assertNotIn(base64.b64encode(secret.encode("utf-8")), payload)
        self.assertEqual("bids.db", verified["database"]["file"])
        self.assertEqual(1, verified["database"]["notice_count"])

    def current_target(self, name):
        target_home = self.root / name
        store = IsolatedCredentialStore()
        target = self.application(
            home=target_home, store=store,
            crawler_factory=lambda config: [CurrentCrawler()],
        )
        current = self.config()
        current["keywords"] = "当前"
        current["custom_sites"] = [{
            "name": CurrentCrawler.name, "url": "https://example.test/current",
        }]
        current["ai"]["api_key"] = "current-secret-for-" + name
        target.save_config(current)
        self.assertEqual(1, target.run_once(target.snapshot())["new_count"])
        return target, current, store

    def test_rollback_failure_retains_recoverable_originals_and_never_claims_success(self):
        source = self.application()
        self.populate(source)
        backup = self.root / "rollback-failure.zip"
        source.create_backup(backup)
        target, current, store = self.current_target("rollback-failure-target")
        before_config = target.config_file.read_bytes()
        before_credentials = dict(store.values)
        real_replace = os.replace
        database_attempts = []

        def apply_then_fail_and_fail_rollback(source_path, destination_path):
            if Path(destination_path) == target.database_file:
                database_attempts.append((source_path, destination_path))
                if len(database_attempts) == 1:
                    real_replace(source_path, destination_path)
                raise OSError("deterministic apply/rollback failure")
            return real_replace(source_path, destination_path)

        with patch(
                "apps.desktop.bidmonitor_desktop.data_protection.os.replace",
                side_effect=apply_then_fail_and_fail_rollback):
            with self.assertRaisesRegex(Exception, "自动回滚未完成") as caught:
                target.restore_backup(backup, confirmed=True)

        self.assertEqual(2, len(database_attempts))
        self.assertNotIn("已恢复", str(caught.exception))
        protection = list(target.home.glob(".restore-protection-*"))
        self.assertEqual(1, len(protection))
        original_config = protection[0] / "config.original"
        original_database = protection[0] / "database.original.sqlite"
        self.assertEqual(before_config, original_config.read_bytes())
        self.assertTrue(original_database.is_file())
        self.assertEqual(before_credentials, store.values)
        self.assertEqual(current, target.load_config())
        self.assertEqual(["备份恢复验收公告"], [
            row["title"] for row in target.query_history()[1]
        ])

        # Simulate the documented manual repair using the retained safety copy.
        shutil.copyfile(original_database, target.database_file)
        for suffix in ("-wal", "-shm"):
            target.database_file.with_name(target.database_file.name + suffix).unlink(
                missing_ok=True)
        self.assertEqual(["恢复前当前公告"], [
            row["title"] for row in target.query_history()[1]
        ])

    def test_failure_before_any_replace_says_untouched_not_rolled_back(self):
        source = self.application()
        self.populate(source)
        backup = self.root / "before-replace.zip"
        source.create_backup(backup)
        target = self.application(home=self.root / "corrupt-current")
        target.save_config(self.config())
        target.database_file.parent.mkdir(parents=True)
        target.database_file.write_bytes(b"not-a-sqlite-database")
        before_config = target.config_file.read_bytes()
        before_database = target.database_file.read_bytes()

        with self.assertRaisesRegex(Exception, "替换前|未开始替换") as caught:
            target.restore_backup(backup, confirmed=True)

        self.assertNotIn("已回滚", str(caught.exception))
        self.assertEqual(before_config, target.config_file.read_bytes())
        self.assertEqual(before_database, target.database_file.read_bytes())
        self.assertEqual([], list(target.home.glob(".restore-protection-*")))

    def test_new_application_loads_current_secrets_before_verifying_free_text(self):
        application = self.application()
        self.populate(application)
        original = self.root / "known-secret-original.zip"
        application.create_backup(original)
        with zipfile.ZipFile(original) as archive:
            payloads = {name: archive.read(name) for name in archive.namelist()}
        ordinary = json.loads(payloads["config.json"])
        ordinary["diagnostic_note"] = self.config()["ai"]["api_key"]
        payloads["config.json"] = json.dumps(ordinary).encode("utf-8")
        manifest = json.loads(payloads["manifest.json"])
        manifest["files"]["config.json"] = {
            "sha256": hashlib.sha256(payloads["config.json"]).hexdigest(),
            "size": len(payloads["config.json"]),
        }
        payloads["manifest.json"] = json.dumps(manifest).encode("utf-8")
        tampered = self.root / "known-secret-free-text.zip"
        with zipfile.ZipFile(tampered, "w") as archive:
            for name, payload in payloads.items():
                archive.writestr(name, payload)
        application.close()
        restarted = self.application()
        with self.assertRaisesRegex(Exception, "秘密|普通配置"):
            restarted.verify_backup(tampered)
        with self.assertRaisesRegex(Exception, "秘密|普通配置"):
            restarted.restore_backup(tampered, confirmed=True)

    def test_partial_delete_failure_is_honest_and_does_not_touch_other_context(self):
        selected = self.application()
        self.populate(selected)
        other = self.root / "delete-other-context"
        other.mkdir()
        sentinel = other / "keep.txt"
        sentinel.write_text("保留", encoding="utf-8")

        def delete_one_then_fail(path):
            (Path(path) / "data" / "bids.db").unlink()
            raise OSError("deterministic recursive delete failure")

        with patch(
                "apps.desktop.bidmonitor_desktop.data_protection.shutil.rmtree",
                side_effect=delete_one_then_fail):
            with self.assertRaisesRegex(Exception, "已删除项目|部分") as caught:
                selected.delete_all_data(confirmation="彻底删除桌面数据")

        self.assertIn("未完成", str(caught.exception))
        self.assertTrue(selected.home.is_dir())
        self.assertFalse(selected.database_file.exists())
        self.assertTrue(selected.config_file.is_file())
        self.assertEqual("保留", sentinel.read_text(encoding="utf-8"))
        self.assertEqual([], list(self.root.glob(".desktop-data.delete-*")))

    def test_delete_refuses_active_files_outside_home_and_shared_program_or_user_roots(self):
        home = self.root / "bounded-home"
        external = self.root / "external-config.json"
        home.mkdir()
        application = DesktopApplication(
            home=home, config_file=external, credential_store=IsolatedCredentialStore())
        self.applications.append(application)
        application.save_config(self.config())
        before = external.read_bytes()

        with patch("apps.desktop.bidmonitor_desktop.data_protection.os.replace") as moved, \
                patch("apps.desktop.bidmonitor_desktop.data_protection.shutil.rmtree") as removed:
            with self.assertRaisesRegex(Exception, "越界|未删除"):
                application.delete_all_data(confirmation="彻底删除桌面数据")
        moved.assert_not_called()
        removed.assert_not_called()
        self.assertEqual(before, external.read_bytes())
        self.assertTrue(home.exists())

        for name in ("fake-user-home", "fake-program-root"):
            candidate = self.root / name
            candidate.mkdir()
            guarded = self.application(home=candidate)
            if name == "fake-user-home":
                context = patch("pathlib.Path.home", return_value=candidate)
            else:
                context = patch(
                    "apps.desktop.bidmonitor_desktop.paths.project_root",
                    return_value=candidate)
            with context, patch(
                    "apps.desktop.bidmonitor_desktop.data_protection.os.replace") as renamed, \
                    patch("apps.desktop.bidmonitor_desktop.data_protection.shutil.rmtree") as removed:
                with self.assertRaisesRegex(Exception, "安全删除|桌面专属"):
                    guarded.delete_all_data(confirmation="彻底删除桌面数据")
            renamed.assert_not_called()
            removed.assert_not_called()
            self.assertTrue(candidate.is_dir())

    def test_delete_refuses_project_ancestors_and_shared_runtime_parent(self):
        for name in ("project-ancestor", "shared-runtime"):
            with self.subTest(name=name):
                context_root = self.root / name
                if name == "project-ancestor":
                    home = context_root
                    project = home / "program"
                else:
                    project = context_root / "program"
                    home = project / "runtime"
                other = home / "workbench" if name == "shared-runtime" else project
                other.mkdir(parents=True)
                sentinel = other / "keep.txt"
                sentinel.write_text("其他上下文", encoding="utf-8")
                application = self.application(home=home)
                with patch(
                        "apps.desktop.bidmonitor_desktop.paths.project_root",
                        return_value=project), patch(
                            "apps.desktop.bidmonitor_desktop.data_protection.os.replace") as moved, \
                        patch("apps.desktop.bidmonitor_desktop.data_protection.shutil.rmtree") as removed:
                    with self.assertRaisesRegex(Exception, "共享|上级|桌面专属"):
                        application.delete_all_data(confirmation="彻底删除桌面数据")
                moved.assert_not_called()
                removed.assert_not_called()
                self.assertEqual("其他上下文", sentinel.read_text(encoding="utf-8"))

    def test_delete_guards_normalize_windows_aliases_before_any_move(self):
        for kind in ("project-ancestor", "shared-runtime"):
            with self.subTest(kind=kind):
                canonical_root = self.root / f"canonical-{kind}"
                if kind == "project-ancestor":
                    home = canonical_root
                    project = canonical_root / "program"
                    other = project
                else:
                    project = canonical_root / "program"
                    home = project / "runtime"
                    other = home / "workbench"
                other.mkdir(parents=True)
                sentinel = other / "keep.txt"
                sentinel.write_text("不得移动或删除", encoding="utf-8")
                application = self.application(home=home)
                real_resolve = Path.resolve
                canonical_project = real_resolve(project)
                alias_project = self.root / f"ALIAS~1-{kind}" / "program"
                alias_identity = os.path.normcase(os.fspath(alias_project))

                def resolve_alias(value, *args, **kwargs):
                    if os.path.normcase(os.fspath(value)) == alias_identity:
                        return canonical_project
                    return real_resolve(value, *args, **kwargs)

                with patch(
                        "apps.desktop.bidmonitor_desktop.paths.project_root",
                        return_value=alias_project), patch.object(
                            Path, "resolve", autospec=True,
                            side_effect=resolve_alias), patch(
                                "apps.desktop.bidmonitor_desktop.data_protection.os.replace"
                            ) as moved:
                    with self.assertRaisesRegex(Exception, "共享|上级|桌面专属"):
                        application.delete_all_data(confirmation="彻底删除桌面数据")
                moved.assert_not_called()
                self.assertEqual("不得移动或删除", sentinel.read_text(encoding="utf-8"))

    def test_missing_current_credentials_do_not_block_secret_free_restore(self):
        application = self.application()
        self.populate(application)
        backup = self.root / "credential-outage.zip"
        application.create_backup(backup)
        application.close()
        # Simulate a new application whose referenced current-user items are unavailable.
        self.store.values.clear()
        restarted = self.application()

        self.assertEqual("valid", restarted.verify_backup(backup)["status"])
        self.assertEqual("restored", restarted.restore_backup(
            backup, confirmed=True)["status"])
        effective = restarted.load_config()
        self.assertEqual(self.config()["keywords"], effective["keywords"])
        self.assertNotIn("api_key", effective["ai"])
        self.assertEqual({}, self.store.values)

    def test_both_json_and_yaml_use_documented_json_priority_and_yaml_fallback(self):
        home = self.root / "both-configs"
        yaml_file = home / "config" / "config.yaml"
        json_file = home / "user_config.json"
        yaml_file.parent.mkdir(parents=True)
        yaml_file.write_text("keywords: YAML 旧值\nai:\n  enable: false\n", encoding="utf-8")
        json_file.write_text(json.dumps({
            "keywords": "JSON 当前值", "ai": {"enable": False},
        }), encoding="utf-8")
        environment = {
            "BIDMONITOR_DESKTOP_HOME": str(home),
            "BIDMONITOR_DESKTOP_MODE": "portable",
        }

        with patch.dict(os.environ, environment, clear=True):
            selected = DesktopApplication(credential_store=IsolatedCredentialStore())
            self.applications.append(selected)
            self.assertTrue(json_file.samefile(selected.config_file))
            self.assertEqual("JSON 当前值", selected.load_config()["keywords"])
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                self.assertEqual(0, main(["--data-paths"]))
            self.assertIn(str(json_file.resolve()), output.getvalue())
            json_file.unlink()
            fallback = DesktopApplication(credential_store=IsolatedCredentialStore())
            self.applications.append(fallback)
            self.assertTrue(yaml_file.samefile(fallback.config_file))
            self.assertEqual("YAML 旧值", fallback.load_config()["keywords"])

    def test_default_cli_and_gui_share_existing_config_for_backup_and_restore(self):
        application = self.application()
        ordinary = self.config()
        ordinary["ai"] = {"enable": False, "prompt": "默认入口普通设置"}
        application.save_config(ordinary)
        self.assertEqual(
            (self.home / "user_config.json").resolve(), application.config_file)
        self.assertEqual(1, application.run_once(application.snapshot())["new_count"])
        backup = self.root / "default-entry.zip"
        environment = {
            "BIDMONITOR_DESKTOP_HOME": str(self.home),
            "BIDMONITOR_DESKTOP_MODE": "portable",
        }

        errors = io.StringIO()
        with patch.dict(os.environ, environment, clear=True), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(errors):
            status = main(["--backup", str(backup)])
        self.assertEqual(0, status, errors.getvalue())
        with zipfile.ZipFile(backup) as archive:
            archived = json.loads(archive.read("config.json"))
        self.assertEqual(ordinary["keywords"], archived["keywords"])
        self.assertEqual("默认入口普通设置", archived["ai"]["prompt"])

        changed = application.load_config()
        changed["keywords"] = "恢复前默认入口设置"
        application.save_config(changed)
        with patch.dict(os.environ, environment, clear=True), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(0, main(["--restore-backup", str(backup), "--yes"]))
            history_output = io.StringIO()
            with contextlib.redirect_stdout(history_output):
                self.assertEqual(0, main(["--history"]))
        self.assertIn("备份恢复验收公告", history_output.getvalue())
        application.close()
        restarted = self.application()
        self.assertEqual(
            (self.home / "user_config.json").resolve(), restarted.config_file)
        self.assertEqual(ordinary["keywords"], restarted.load_config()["keywords"])
        self.assertEqual("默认入口普通设置", restarted.load_config()["ai"]["prompt"])

    def test_missing_or_empty_configuration_cannot_be_published_as_valid_backup(self):
        for content in (None, "{}"):
            with self.subTest(content=content):
                home = self.root / ("missing" if content is None else "empty")
                store = IsolatedCredentialStore()
                application = self.application(home=home, store=store)
                self.populate(application)
                if content is None:
                    application.config_file.unlink()
                else:
                    application.config_file.write_text(content, encoding="utf-8")
                destination = self.root / ("missing.zip" if content is None else "empty.zip")

                with self.assertRaisesRegex(Exception, "普通配置.*不存在|普通配置.*为空"):
                    application.create_backup(destination)
                self.assertFalse(destination.exists())

    def test_backup_beside_live_database_uses_exclusive_staging_and_preserves_source(self):
        application = self.application()
        self.populate(application)
        destination = application.database_file.parent / "beside-live-database.zip"

        application.create_backup(destination)

        self.assertEqual("valid", application.verify_backup(destination)["status"])
        total, rows = application.query_history()
        self.assertEqual(1, total)
        self.assertEqual(["备份恢复验收公告"], [row["title"] for row in rows])

    def test_corrupted_backup_is_rejected_without_replacing_current_data(self):
        application = self.application()
        self.populate(application)
        backup = self.root / "valid-before-corruption.zip"
        application.create_backup(backup)
        with zipfile.ZipFile(backup) as archive:
            payloads = {name: archive.read(name) for name in archive.namelist()}
        payloads["bids.db"] = b"corrupted-sqlite-content"
        manifest = json.loads(payloads["manifest.json"])
        manifest["files"]["bids.db"] = {
            "sha256": hashlib.sha256(payloads["bids.db"]).hexdigest(),
            "size": len(payloads["bids.db"]),
        }
        payloads["manifest.json"] = json.dumps(manifest).encode("utf-8")
        corrupted = self.root / "corrupted.zip"
        with zipfile.ZipFile(corrupted, "w") as archive:
            for name, payload in payloads.items():
                archive.writestr(name, payload)
        before_config = application.config_file.read_bytes()
        before_database = application.database_file.read_bytes()

        with self.assertRaisesRegex(Exception, "SQLite|数据库|损坏"):
            application.verify_backup(corrupted)
        with self.assertRaisesRegex(Exception, "SQLite|数据库|损坏"):
            application.restore_backup(corrupted, confirmed=True)

        self.assertEqual(before_config, application.config_file.read_bytes())
        self.assertEqual(before_database, application.database_file.read_bytes())
        self.assertEqual(1, application.query_history()[0])

    def test_archive_rejects_extra_duplicate_and_encrypted_members(self):
        application = self.application()
        self.populate(application)
        original = self.root / "member-validation.zip"
        application.create_backup(original)
        with zipfile.ZipFile(original) as archive:
            payloads = {name: archive.read(name) for name in archive.namelist()}

        for kind in ("extra", "duplicate", "encrypted"):
            with self.subTest(kind=kind):
                candidate = self.root / f"member-{kind}.zip"
                if kind == "encrypted":
                    content = bytearray(original.read_bytes())
                    offset = 0
                    found = 0
                    while True:
                        offset = content.find(b"PK\x01\x02", offset)
                        if offset < 0:
                            break
                        content[offset + 8] |= 1
                        offset += 4
                        found += 1
                    self.assertEqual(3, found)
                    candidate.write_bytes(content)
                else:
                    with warnings.catch_warnings():
                        warnings.simplefilter("ignore", UserWarning)
                        with zipfile.ZipFile(candidate, "w") as archive:
                            for name, payload in payloads.items():
                                archive.writestr(name, payload)
                            if kind == "extra":
                                archive.writestr("unexpected.txt", "不得接受")
                            else:
                                archive.writestr("config.json", payloads["config.json"])
                with self.assertRaisesRegex(Exception, "备份|加密"):
                    application.verify_backup(candidate)

    def test_verifier_rejects_auth_fields_even_when_tampered_hashes_are_recomputed(self):
        application = self.application()
        self.populate(application)
        original = self.root / "auth-free.zip"
        application.create_backup(original)
        with zipfile.ZipFile(original) as archive:
            payloads = {name: archive.read(name) for name in archive.namelist()}
        ordinary = json.loads(payloads["config.json"])
        ordinary["ai"]["api_key"] = "unknown-auth-material-must-be-rejected"
        ordinary["_credential_refs"] = ["ai.api_key"]
        payloads["config.json"] = json.dumps(ordinary).encode("utf-8")
        manifest = json.loads(payloads["manifest.json"])
        manifest["files"]["config.json"] = {
            "sha256": hashlib.sha256(payloads["config.json"]).hexdigest(),
            "size": len(payloads["config.json"]),
        }
        payloads["manifest.json"] = json.dumps(manifest).encode("utf-8")
        tampered = self.root / "auth-material.zip"
        with zipfile.ZipFile(tampered, "w") as archive:
            for name, payload in payloads.items():
                archive.writestr(name, payload)

        with self.assertRaisesRegex(Exception, "秘密|认证|普通配置"):
            application.verify_backup(tampered)

    def test_restore_requires_confirmation_and_restart_sees_only_backup_data(self):
        source = self.application()
        self.populate(source)
        backup = self.root / "restore.zip"
        source.create_backup(backup)

        target_home = self.root / "target-data"
        target_store = IsolatedCredentialStore()
        target = self.application(
            home=target_home,
            store=target_store,
            crawler_factory=lambda config: [CurrentCrawler()],
        )
        current = self.config()
        current["keywords"] = "恢复前关键词"
        current["theme"] = {"bg": "#ffffff"}
        current["custom_sites"] = [{
            "name": CurrentCrawler.name, "url": "https://example.test/current",
        }]
        current["ai"]["api_key"] = "target-secret-must-not-be-restored"
        target.save_config(current)
        target.run_once(target.snapshot())
        before_config = target.config_file.read_bytes()
        before_database = target.database_file.read_bytes()
        before_credentials = dict(target_store.values)

        pending = target.restore_backup(backup)

        self.assertEqual("confirmation_required", pending["status"])
        self.assertEqual(before_config, target.config_file.read_bytes())
        self.assertEqual(before_database, target.database_file.read_bytes())
        self.assertEqual(before_credentials, target_store.values)

        restored = target.restore_backup(backup, confirmed=True)

        self.assertEqual("restored", restored["status"])
        self.assertTrue(restored["restart_required"])
        self.assertTrue(restored["reauthorization_required"])
        self.assertIn("重新授权", restored["message"])
        self.assertEqual(before_credentials, target_store.values)
        target.close()
        restarted_store = IsolatedCredentialStore()
        restarted = self.application(
            home=target_home,
            store=restarted_store,
            crawler_factory=lambda config: [CurrentCrawler()],
        )
        effective = restarted.load_config()
        total, rows = restarted.query_history()
        self.assertEqual(self.config()["keywords"], effective["keywords"])
        self.assertEqual(self.config()["theme"], effective["theme"])
        self.assertEqual(self.config()["ai"]["prompt"], effective["ai"]["prompt"])
        self.assertNotIn("api_key", effective["ai"])
        self.assertNotIn("_credential_refs", restarted.config_file.read_text(encoding="utf-8"))
        self.assertEqual({}, restarted_store.values)
        self.assertEqual(1, total)
        self.assertEqual(["备份恢复验收公告"], [row["title"] for row in rows])
        source_status = restarted.source_status()
        self.assertEqual(1, source_status["verified_count"])
        self.assertEqual("verified", source_status["sources"][0]["state"])
        self.assertEqual(BackupCrawler.name, source_status["sources"][0]["name"])

    def test_restore_failure_after_config_replace_rolls_back_database_config_and_credentials(self):
        source = self.application()
        self.populate(source)
        backup = self.root / "rollback.zip"
        source.create_backup(backup)

        target_home = self.root / "rollback-target"
        target_store = IsolatedCredentialStore()
        target = self.application(
            home=target_home,
            store=target_store,
            crawler_factory=lambda config: [CurrentCrawler()],
        )
        current = self.config()
        current["keywords"] = "当前"
        current["custom_sites"] = [{
            "name": CurrentCrawler.name, "url": "https://example.test/current",
        }]
        current["ai"]["api_key"] = "current-secret-survives-failed-restore"
        target.save_config(current)
        target.run_once(target.snapshot())
        before_credentials = dict(target_store.values)
        import os
        real_replace = os.replace
        database_replacements = []

        def fail_first_database_replace(source_path, destination_path):
            if Path(destination_path) == target.database_file:
                database_replacements.append((source_path, destination_path))
                if len(database_replacements) == 1:
                    raise OSError("deterministic database replace failure")
            return real_replace(source_path, destination_path)

        with patch(
                "apps.desktop.bidmonitor_desktop.data_protection.os.replace",
                side_effect=fail_first_database_replace):
            with self.assertRaisesRegex(Exception, "已回滚"):
                target.restore_backup(backup, confirmed=True)

        self.assertEqual(current, target.load_config())
        self.assertEqual(before_credentials, target_store.values)
        total, rows = target.query_history()
        self.assertEqual(1, total)
        self.assertEqual(["恢复前当前公告"], [row["title"] for row in rows])
        self.assertEqual([], list(target_home.glob(".restore-protection-*")))
        self.assertEqual("restored", target.restore_backup(backup, confirmed=True)["status"])

    def test_running_collection_blocks_restore_and_delete_without_changes(self):
        source = self.application()
        self.populate(source)
        backup = self.root / "running.zip"
        source.create_backup(backup)
        blocker = BlockingCrawler()
        target = self.application(
            home=self.root / "running-target",
            crawler_factory=lambda config: [blocker],
        )
        current = self.config()
        current["custom_sites"] = [{
            "name": blocker.name, "url": "https://example.test/blocking",
        }]
        target.save_config(current)
        outcome = []
        thread = threading.Thread(target=lambda: outcome.append(
            target.run_once(target.snapshot())))
        thread.start()
        try:
            self.assertTrue(blocker.started.wait(10))
            before_config = target.config_file.read_bytes()
            before_database = target.database_file.read_bytes()
            with self.assertRaisesRegex(Exception, "停止采集"):
                target.restore_backup(backup, confirmed=True)
            with self.assertRaisesRegex(Exception, "停止采集"):
                target.delete_all_data(confirmation="彻底删除桌面数据")
            self.assertEqual(before_config, target.config_file.read_bytes())
            self.assertEqual(before_database, target.database_file.read_bytes())
            self.assertTrue(target.home.is_dir())
        finally:
            target.stop()
            thread.join(10)
        self.assertFalse(thread.is_alive())
        self.assertEqual(1, len(outcome))

    def test_continuous_monitoring_wait_blocks_restore_and_delete(self):
        source = self.application()
        self.populate(source)
        backup = self.root / "monitoring-wait.zip"
        source.create_backup(backup)
        for operation in ("restore", "delete"):
            with self.subTest(operation=operation):
                crawler = ImmediateCrawler()
                target = self.application(
                    home=self.root / f"monitoring-wait-{operation}",
                    crawler_factory=lambda config: [crawler],
                )
                current = self.config()
                current["interval"] = 60
                current["custom_sites"] = [{
                    "name": crawler.name, "url": "https://example.test/waiting",
                }]
                target.save_config(current)
                first_result = threading.Event()
                finished = threading.Event()
                target.start_monitoring(
                    target.snapshot(), result_callback=lambda result: first_result.set(),
                    finished_callback=finished.set,
                )
                try:
                    self.assertTrue(first_result.wait(10))
                    self.assertEqual("monitoring", target.lifecycle_status()["state"])
                    before_config = target.config_file.read_bytes()
                    before_database = target.database_file.read_bytes()
                    if operation == "restore":
                        with self.assertRaisesRegex(Exception, "停止采集|停止监控"):
                            target.restore_backup(backup, confirmed=True)
                    else:
                        with self.assertRaisesRegex(Exception, "停止采集|停止监控"):
                            target.delete_all_data(confirmation="彻底删除桌面数据")
                    self.assertEqual(before_config, target.config_file.read_bytes())
                    self.assertEqual(before_database, target.database_file.read_bytes())
                    self.assertTrue(target.home.is_dir())
                finally:
                    target.request_close("exit")
                    self.assertTrue(finished.wait(10))

    def test_delete_all_data_requires_separate_phrase_and_touches_only_selected_home(self):
        selected_store = IsolatedCredentialStore()
        selected = self.application(store=selected_store)
        self.populate(selected)
        selected.log_file.write_text("选定的日志", encoding="utf-8")
        nested = selected.home / "nested" / "private.txt"
        nested.parent.mkdir()
        nested.write_text("选定的其他桌面数据", encoding="utf-8")
        outside_backup = self.root / "outside-backup.zip"
        selected.create_backup(outside_backup)

        other_home = self.root / "other-desktop-context"
        other_store = IsolatedCredentialStore()
        other = self.application(home=other_home, store=other_store)
        self.populate(other)
        other_before = {
            str(path.relative_to(other_home)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in other_home.rglob("*") if path.is_file()
        }
        selected_credentials = dict(selected_store.values)
        other_credentials = dict(other_store.values)

        for confirmation in (None, "删除", "恢复备份"):
            with self.subTest(confirmation=confirmation):
                pending = selected.delete_all_data(confirmation=confirmation)
                self.assertEqual("confirmation_required", pending["status"])
                self.assertTrue(selected.home.is_dir())
        self.assertEqual(str(selected.home), pending["data_home"])
        self.assertEqual("彻底删除桌面数据", pending["required_confirmation"])

        deleted = selected.delete_all_data(confirmation="彻底删除桌面数据")

        self.assertEqual("deleted", deleted["status"])
        self.assertEqual(str(selected.home), deleted["data_home"])
        self.assertFalse(selected.home.exists())
        self.assertTrue(outside_backup.is_file())
        self.assertEqual(selected_credentials, selected_store.values)
        self.assertEqual(other_credentials, other_store.values)
        self.assertEqual(other_before, {
            str(path.relative_to(other_home)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in other_home.rglob("*") if path.is_file()
        })
        self.assertEqual(1, other.query_history()[0])
        self.assertEqual((0, []), selected.query_history())

    def test_ai_acknowledged_criteria_survive_backup_restore_without_api_key(self):
        adapter = DeterministicAIAdapter()
        application = self.application(ai_adapter=adapter)
        self.populate(application)
        enabled = application.load_config()
        enabled["ai"].update({
            "enable": True,
            "base_url": "https://user-ai.example.test/v1/chat/completions",
            "api_key": "issue-9-backup-isolated-secret",
            "model": "deterministic-model",
            "prompt": "仅保留无人机巡检服务；排除单纯设备采购。",
        })
        application.save_config(enabled, ai_consent=True)
        expected_ack = application.load_config()["ai"]["transparency_acknowledgement"]
        backup = self.root / "ai-acknowledged.zip"
        application.create_backup(backup)
        with zipfile.ZipFile(backup) as archive:
            payloads = {name: archive.read(name) for name in archive.namelist()}
        ordinary = json.loads(payloads["config.json"])
        self.assertEqual(enabled["ai"]["prompt"], ordinary["ai"]["prompt"])
        self.assertEqual(expected_ack, ordinary["ai"]["transparency_acknowledgement"])
        self.assertNotIn("api_key", ordinary["ai"])
        self.assertNotIn("_credential_refs", ordinary)
        for payload in payloads.values():
            self.assertNotIn(b"issue-9-backup-isolated-secret", payload)

        changed = application.load_config()
        changed["ai"]["prompt"] = "恢复前不应保留的另一套标准"
        changed["theme"] = {"bg": "#ffffff"}
        application.save_config(changed, ai_consent=True)
        self.assertEqual("restored", application.restore_backup(
            backup, confirmed=True)["status"])
        application.close()

        restarted_store = IsolatedCredentialStore()
        restarted_adapter = DeterministicAIAdapter()
        restarted = self.application(
            store=restarted_store, ai_adapter=restarted_adapter)
        effective = restarted.load_config()
        self.assertEqual(enabled["ai"]["prompt"], effective["ai"]["prompt"])
        self.assertEqual(enabled["theme"], effective["theme"])
        self.assertEqual(expected_ack, effective["ai"]["transparency_acknowledgement"])
        self.assertNotIn("api_key", effective["ai"])
        self.assertFalse(restarted.ai_disclosure()["confirmation_required"])
        self.assertEqual(1, restarted.query_history()[0])

        effective["ai"]["api_key"] = "issue-9-explicitly-reauthorized-secret"
        restarted.save_config(effective)
        self.assertEqual(
            "issue-9-explicitly-reauthorized-secret", restarted_store.read("ai.api_key"))
        raw = restarted.config_file.read_text(encoding="utf-8")
        self.assertNotIn("issue-9-explicitly-reauthorized-secret", raw)
        self.assertNotIn("issue-9-backup-isolated-secret", raw)
        self.assertFalse(restarted.ai_disclosure()["confirmation_required"])
        self.assertEqual([], adapter.requests)
        self.assertEqual([], restarted_adapter.requests)

    def test_yaml_restore_restarts_without_old_refs_and_allows_explicit_reauthorization(self):
        config_file = self.home / "config" / "config.yaml"
        application = DesktopApplication(
            home=self.home, config_file=config_file, credential_store=self.store,
            crawler_factory=lambda config: [BackupCrawler()],
        )
        self.applications.append(application)
        self.populate(application)
        backup = self.root / "yaml-backup.zip"
        application.create_backup(backup)
        changed = application.load_config()
        changed["keywords"] = "恢复前 YAML 设置"
        application.save_config(changed)

        self.assertEqual("restored", application.restore_backup(
            backup, confirmed=True)["status"])
        application.close()
        restarted_store = IsolatedCredentialStore()
        restarted = DesktopApplication(
            home=self.home, config_file=config_file, credential_store=restarted_store,
            crawler_factory=lambda config: [BackupCrawler()],
        )
        self.applications.append(restarted)
        effective = restarted.load_config()
        self.assertEqual(self.config()["keywords"], effective["keywords"])
        self.assertEqual(1, restarted.query_history()[0])
        raw = yaml.safe_load(config_file.read_text(encoding="utf-8"))
        self.assertNotIn("_credential_refs", raw)
        self.assertNotIn("api_key", raw["ai"])

        effective["ai"]["api_key"] = "explicitly-reauthorized-after-restart"
        restarted.save_config(effective)
        self.assertEqual(
            "explicitly-reauthorized-after-restart", restarted_store.read("ai.api_key"))
        self.assertNotIn(
            "explicitly-reauthorized-after-restart", config_file.read_text(encoding="utf-8"))
        self.assertEqual(
            "explicitly-reauthorized-after-restart", restarted.load_config()["ai"]["api_key"])

    def test_cli_exposes_backup_verify_restore_and_independent_delete_through_module(self):
        application = self.application()
        self.populate(application)
        backup = self.root / "cli-backup.zip"
        output = io.StringIO()
        errors = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            created = main(["--backup", str(backup)], application=application)
            verified = main(["--verify-backup", str(backup)], application=application)
        self.assertEqual(0, created)
        self.assertEqual(0, verified)
        self.assertIn("不含 Windows 凭据", output.getvalue())
        self.assertIn("备份有效", output.getvalue())
        diagnostics = self.root / "cli-diagnostics.json"
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            exported = main([
                "--export-diagnostics", str(diagnostics),
            ], application=application)
        self.assertEqual(0, exported)
        self.assertNotIn(
            self.config()["ai"]["api_key"], diagnostics.read_text(encoding="utf-8"))
        self.assertEqual(1, application.query_history()[0])

        changed = self.config()
        changed["keywords"] = "恢复前 CLI 设置"
        application.save_config(changed)
        before = application.config_file.read_bytes()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(errors):
            pending = main(["--restore-backup", str(backup)], application=application)
        self.assertEqual(2, pending)
        self.assertEqual(before, application.config_file.read_bytes())
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            restored = main([
                "--restore-backup", str(backup), "--yes",
            ], application=application)
        self.assertEqual(0, restored)
        self.assertEqual(self.config()["keywords"], application.load_config()["keywords"])

        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(errors):
            refused = main(["--delete-all-data", "删除"], application=application)
        self.assertEqual(2, refused)
        self.assertTrue(self.home.exists())
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            deleted = main([
                "--delete-all-data", "彻底删除桌面数据",
            ], application=application)
        self.assertEqual(0, deleted)
        self.assertFalse(self.home.exists())


if __name__ == "__main__":
    unittest.main()
