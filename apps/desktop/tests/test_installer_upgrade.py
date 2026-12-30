import contextlib
import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from apps.desktop.bidmonitor_desktop.application import DesktopApplication
from apps.desktop.bidmonitor_desktop.data_protection import BackupRecoveryError
from apps.desktop.bidmonitor_desktop.main import main
from apps.desktop.tests.test_application import StaticCrawler
from apps.desktop.tests.test_credentials import IsolatedCredentialStore


class InstallerUpgradeTest(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        # Windows temp paths can be 8.3 aliases; match production's canonical path semantics.
        self.root = Path(self.temporary_directory.name).expanduser().resolve()
        self.home = self.root / "installed-data"
        self.applications = []

    def tearDown(self):
        for application in self.applications:
            application.close()
        self.temporary_directory.cleanup()

    def application(self, home=None):
        application = DesktopApplication(
            home=home or self.home,
            crawler_factory=lambda config: [StaticCrawler()],
            credential_store=IsolatedCredentialStore(),
            clock=lambda: "2026-12-29T14:00:00+00:00",
        )
        self.applications.append(application)
        return application

    @staticmethod
    def config():
        return {
            "keywords": "无人机",
            "exclude": "",
            "must_contain": "",
            "enabled_sites": [],
            "custom_sites": [{"name": StaticCrawler.name, "url": "https://example.test/notices"}],
            "use_selenium": False,
            "contacts": [],
            "email_enabled": False,
            "sms_enabled": False,
            "wechat_enabled": False,
            "voice_enabled": False,
            "ai": {"enable": False},
            "logging": {"file": "output_log.txt"},
        }

    def populate(self, application):
        application.save_config(self.config())
        self.assertEqual(1, application.run_once(application.snapshot())["new_count"])

    def test_prepare_upgrade_creates_and_verifies_backup_without_changing_live_data(self):
        application = self.application()
        self.populate(application)
        before_config = application.config_file.read_bytes()
        before_database = hashlib.sha256(application.database_file.read_bytes()).hexdigest()

        result = application.prepare_upgrade()

        self.assertEqual("backed_up", result["status"])
        self.assertTrue(result["verified"])
        self.assertEqual("not_required", result["migration"])
        backup = Path(result["backup_file"])
        self.assertEqual(application.home / "backups" / "upgrades", backup.parent)
        self.assertTrue(backup.is_file())
        self.assertEqual("valid", application.verify_backup(backup)["status"])
        self.assertEqual(before_config, application.config_file.read_bytes())
        self.assertEqual(
            before_database, hashlib.sha256(application.database_file.read_bytes()).hexdigest())
        self.assertEqual(["无人机巡检服务采购公告"], [
            row["title"] for row in application.query_history()[1]
        ])


    def test_legacy_install_data_is_backed_up_migrated_and_readable_after_restart(self):
        program = self.root / "program"
        legacy = program / "original_desktop"
        local_app_data = self.root / "local-app-data"
        program.mkdir()
        (program / ".bidmonitor-installed").write_text("installed\n", encoding="utf-8")
        old = self.application(home=legacy)
        self.populate(old)
        old.close()
        legacy_before = {
            str(path.relative_to(legacy)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in legacy.rglob("*") if path.is_file()
        }

        environment = {
            "LOCALAPPDATA": str(local_app_data),
            "BIDMONITOR_DESKTOP_MODE": "installed",
        }
        with patch.dict(os.environ, environment, clear=True), \
                patch.object(sys, "executable", str(program / "BidMonitorDesktop.exe")), \
                patch.object(sys, "frozen", True, create=True):
            upgrading = DesktopApplication(
                crawler_factory=lambda config: [StaticCrawler()],
                credential_store=IsolatedCredentialStore(),
                clock=lambda: "2026-12-29T14:00:00+00:00",
            )
            self.applications.append(upgrading)
            self.assertTrue(upgrading.data_diagnostics()["migration_required"])

            result = upgrading.prepare_upgrade()

            self.assertEqual("backed_up", result["status"])
            self.assertEqual("migrated", result["migration"])
            self.assertTrue(result["restart_required"])
            expected_home = local_app_data / "BidMonitor" / "Desktop"
            self.assertEqual("valid", upgrading.verify_backup(result["backup_file"])["status"])
            upgrading.close()
            restarted = DesktopApplication(
                crawler_factory=lambda config: [StaticCrawler()],
                credential_store=IsolatedCredentialStore(),
            )
            self.applications.append(restarted)
            self.assertEqual("installed", restarted.data_diagnostics()["selection"])
            self.assertFalse(restarted.data_diagnostics()["migration_required"])
            self.assertEqual(str(expected_home.resolve()), restarted.data_diagnostics()["data_home"])
            self.assertEqual("无人机", restarted.load_config()["keywords"])
            self.assertEqual(["无人机巡检服务采购公告"], [
                row["title"] for row in restarted.query_history()[1]
            ])
            receipt_file = expected_home / "legacy-migration.json"
            receipt_value = json.loads(receipt_file.read_text(encoding="utf-8"))
            receipt_value["backup_sha256"] = "0" * 64
            receipt_file.write_text(json.dumps(receipt_value), encoding="utf-8")
            rejected = DesktopApplication(
                crawler_factory=lambda config: [StaticCrawler()],
                credential_store=IsolatedCredentialStore(),
            )
            self.applications.append(rejected)
            self.assertEqual("conflict", rejected.data_diagnostics()["selection"])

        legacy_after = {
            str(path.relative_to(legacy)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in legacy.rglob("*") if path.is_file()
        }
        self.assertEqual(legacy_before, legacy_after)


    def test_failed_legacy_migration_rolls_back_target_and_can_retry_from_verified_backup(self):
        program = self.root / "failed-program"
        legacy = program / "original_desktop"
        local_app_data = self.root / "failed-local"
        program.mkdir()
        (program / ".bidmonitor-installed").write_text("installed\n", encoding="utf-8")
        old = self.application(home=legacy)
        self.populate(old)
        old.close()
        before = {
            str(path.relative_to(legacy)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in legacy.rglob("*") if path.is_file()
        }
        environment = {
            "LOCALAPPDATA": str(local_app_data),
            "BIDMONITOR_DESKTOP_MODE": "installed",
        }
        with patch.dict(os.environ, environment, clear=True), \
                patch.object(sys, "executable", str(program / "BidMonitorDesktop.exe")), \
                patch.object(sys, "frozen", True, create=True):
            upgrading = DesktopApplication(
                crawler_factory=lambda config: [StaticCrawler()],
                credential_store=IsolatedCredentialStore(),
                clock=lambda: "2026-12-29T14:00:00+00:00",
            )
            self.applications.append(upgrading)
            target_home = (local_app_data / "BidMonitor" / "Desktop").expanduser().resolve()
            real_replace = os.replace
            injected_failures = []

            def fail_database_replace(source, destination):
                candidate = Path(destination).expanduser().resolve()
                expected = (target_home / "data" / "bids.db").expanduser().resolve()
                if candidate == expected:
                    injected_failures.append((source, destination))
                    raise OSError("确定性升级迁移失败")
                return real_replace(source, destination)

            with patch(
                    "apps.desktop.bidmonitor_desktop.data_protection.os.replace",
                    side_effect=fail_database_replace):
                with self.assertRaisesRegex(Exception, "已回滚"):
                    upgrading.prepare_upgrade()

            self.assertEqual(1, len(injected_failures), "数据库替换故障必须实际命中生产路径")
            backups = list((target_home / "backups" / "upgrades").glob("*.zip"))
            self.assertEqual(1, len(backups))
            self.assertEqual("valid", upgrading.verify_backup(backups[0])["status"])
            self.assertFalse((target_home / "user_config.json").exists())
            self.assertFalse((target_home / "data" / "bids.db").exists())
            self.assertFalse((target_home / "legacy-migration.json").exists())
            self.assertEqual(before, {
                str(path.relative_to(legacy)): hashlib.sha256(path.read_bytes()).hexdigest()
                for path in legacy.rglob("*") if path.is_file()
            })

            retried = upgrading.prepare_upgrade()
            self.assertEqual("migrated", retried["migration"])
            upgrading.close()
            restarted = DesktopApplication(
                crawler_factory=lambda config: [StaticCrawler()],
                credential_store=IsolatedCredentialStore(),
            )
            self.applications.append(restarted)
            self.assertEqual(1, restarted.query_history()[0])


    def test_public_prepare_upgrade_command_returns_machine_readable_verified_backup(self):
        application = self.application()
        self.populate(application)
        output = io.StringIO()
        receipt = self.root / "upgrade-receipt.ini"

        with contextlib.redirect_stdout(output):
            status = main(
                ["--prepare-upgrade", "--upgrade-receipt", str(receipt)],
                application=application,
            )

        self.assertEqual(0, status)
        result = json.loads(output.getvalue())
        self.assertEqual("backed_up", result["status"])
        self.assertTrue(result["verified"])
        self.assertEqual("valid", application.verify_backup(result["backup_file"])["status"])
        receipt_text = receipt.read_text(encoding="utf-8")
        self.assertIn("status=backed_up", receipt_text)
        self.assertIn("verified=1", receipt_text)
        self.assertIn("backup_file=" + result["backup_file"], receipt_text)
        errors = io.StringIO()
        with contextlib.redirect_stderr(errors):
            rejected = main(
                ["--prepare-upgrade", "--crawl-once"], application=application)
        self.assertNotEqual(0, rejected)
        self.assertIn("单独", errors.getvalue())


    def test_missing_credentials_do_not_block_a_secret_free_upgrade_backup(self):
        store = IsolatedCredentialStore()
        application = DesktopApplication(
            home=self.home, credential_store=store,
            crawler_factory=lambda config: [StaticCrawler()],
            clock=lambda: "2026-12-29T14:00:00+00:00",
        )
        self.applications.append(application)
        config = self.config()
        secret = "issue-14-missing-at-upgrade"
        config["ai"] = {
            "enable": False, "base_url": "https://ai.example.test/v1",
            "api_key": secret, "prompt": "保留普通筛选标准",
        }
        self.populate(application)
        application.save_config(config)
        store.values.clear()
        before = application.config_file.read_bytes()

        result = application.prepare_upgrade()

        self.assertEqual("backed_up", result["status"])
        self.assertFalse(result["credentials_available"])
        with zipfile.ZipFile(result["backup_file"]) as archive:
            ordinary = json.loads(archive.read("config.json"))
            self.assertNotIn("api_key", ordinary["ai"])
            self.assertNotIn("_credential_refs", ordinary)
            self.assertNotIn(secret.encode("utf-8"), archive.read("config.json"))
        self.assertEqual(before, application.config_file.read_bytes())
        self.assertEqual("valid", application.verify_backup(result["backup_file"])["status"])


    def test_upgrade_backup_requires_the_shared_gui_operation_lock(self):
        class OccupiedLock:
            @contextlib.contextmanager
            def guard(self):
                raise RuntimeError("另一个桌面实例仍在运行")
                yield

        application = DesktopApplication(
            home=self.home, credential_store=IsolatedCredentialStore(),
            crawler_factory=lambda config: [StaticCrawler()],
            operation_lock=OccupiedLock(),
        )
        self.applications.append(application)
        self.populate(application)
        before = application.config_file.read_bytes()

        with self.assertRaisesRegex(RuntimeError, "另一个桌面实例"):
            application.prepare_upgrade()

        self.assertEqual(before, application.config_file.read_bytes())
        self.assertFalse((self.home / "backups" / "upgrades").exists())


    def test_public_target_installed_command_migrates_a_portable_legacy_tree(self):
        program = self.root / "portable-program"
        legacy = program / "runtime" / "desktop"
        local_app_data = self.root / "target-local"
        old = self.application(home=legacy)
        self.populate(old)
        old.close()
        output = io.StringIO()
        receipt = self.root / "portable-upgrade.ini"

        with patch.dict(os.environ, {"LOCALAPPDATA": str(local_app_data)}, clear=True), \
                patch.object(sys, "executable", str(program / "BidMonitorDesktop.exe")), \
                patch.object(sys, "frozen", True, create=True), \
                contextlib.redirect_stdout(output):
            status = main([
                "--prepare-upgrade", "--target-installed",
                "--upgrade-receipt", str(receipt),
            ])

        self.assertEqual(0, status)
        result = json.loads(output.getvalue())
        self.assertEqual("migrated", result["migration"])
        self.assertEqual("valid", DesktopApplication(
            home=local_app_data / "BidMonitor" / "Desktop",
            credential_store=IsolatedCredentialStore(),
        ).verify_backup(result["backup_file"])["status"])
        self.assertTrue((local_app_data / "BidMonitor" / "Desktop" / "data" / "bids.db").is_file())
        self.assertTrue((legacy / "data" / "bids.db").is_file())


    def test_receipt_publish_failure_withdraws_new_target_and_preserves_retry(self):
        program = self.root / "receipt-program"
        legacy = program / "original_desktop"
        local_app_data = self.root / "receipt-local"
        program.mkdir()
        (program / ".bidmonitor-installed").write_text("installed\n", encoding="utf-8")
        old = self.application(home=legacy)
        self.populate(old)
        old.close()
        environment = {
            "LOCALAPPDATA": str(local_app_data),
            "BIDMONITOR_DESKTOP_MODE": "installed",
        }
        with patch.dict(os.environ, environment, clear=True), \
                patch.object(sys, "executable", str(program / "BidMonitorDesktop.exe")), \
                patch.object(sys, "frozen", True, create=True):
            upgrading = DesktopApplication(
                crawler_factory=lambda config: [StaticCrawler()],
                credential_store=IsolatedCredentialStore(),
                clock=lambda: "2026-12-29T14:00:00+00:00",
            )
            self.applications.append(upgrading)
            target_home = (local_app_data / "BidMonitor" / "Desktop").expanduser().resolve()
            real_replace = os.replace
            injected_failures = []

            def fail_receipt(source, destination):
                candidate = Path(destination).expanduser().resolve()
                expected = (target_home / "legacy-migration.json").expanduser().resolve()
                if candidate == expected:
                    injected_failures.append((source, destination))
                    raise OSError("确定性回执发布失败")
                return real_replace(source, destination)

            with patch(
                    "apps.desktop.bidmonitor_desktop.application.os.replace",
                    side_effect=fail_receipt):
                with self.assertRaisesRegex(Exception, "回执发布失败"):
                    upgrading.prepare_upgrade()

            self.assertEqual(1, len(injected_failures), "回执发布故障必须实际命中原子替换屏障")
            self.assertFalse((target_home / "user_config.json").exists())
            self.assertFalse((target_home / "data" / "bids.db").exists())
            backups = list((target_home / "backups" / "upgrades").glob("*.zip"))
            self.assertEqual(1, len(backups))
            self.assertEqual("valid", upgrading.verify_backup(backups[0])["status"])
            self.assertTrue((legacy / "data" / "bids.db").is_file())
            self.assertEqual("migrated", upgrading.prepare_upgrade()["migration"])
            upgrading.close()
            restarted = DesktopApplication(
                crawler_factory=lambda config: [StaticCrawler()],
                credential_store=IsolatedCredentialStore(),
            )
            self.applications.append(restarted)
            self.assertEqual(1, restarted.query_history()[0])


    def test_upgrade_with_only_config_creates_verifies_and_restores_without_wiping_db(self):
        application = self.application()
        config = self.config()
        config["ai"] = {
            "enable": False, "api_key": "issue-18-only-config-secret",
            "prompt": "仅配置升级备份保留的标准",
        }
        application.save_config(config)
        self.assertTrue(application.config_file.is_file())
        self.assertFalse(application.database_file.exists())

        receipt = self.root / "config-only-receipt.ini"
        prepared = application.prepare_upgrade(receipt_file=receipt)

        self.assertEqual("backed_up", prepared["status"])
        self.assertTrue(prepared["verified"])
        backup = Path(prepared["backup_file"])
        self.assertTrue(backup.is_file())
        self.assertEqual("valid", application.verify_backup(backup)["status"])
        receipt_text = receipt.read_text(encoding="utf-8")
        self.assertIn("status=backed_up", receipt_text)
        self.assertIn("verified=1", receipt_text)
        self.assertIn("backup_file=" + str(backup), receipt_text)
        with zipfile.ZipFile(backup) as archive:
            names = set(archive.namelist())
            self.assertIn("config.json", names)
            self.assertIn("manifest.json", names)
            self.assertNotIn("bids.db", names)
            for name in names:
                self.assertNotIn(b"issue-18-only-config-secret", archive.read(name))

        verify_output = io.StringIO()
        with contextlib.redirect_stdout(verify_output):
            verify_status = main(
                ["--verify-backup", str(backup)], application=application)
        self.assertEqual(0, verify_status)
        self.assertIn("备份有效", verify_output.getvalue())

        # A database created after the config-only backup must survive its restore.
        application.run_once(application.snapshot())
        self.assertEqual(1, application.query_history()[0])
        changed = application.load_config()
        changed["keywords"] = "升级过程中改动的关键词"
        application.save_config(changed)

        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            restore_status = main(
                ["--restore-backup", str(backup), "--yes"], application=application)

        self.assertEqual(0, restore_status)
        restored_config = application.load_config()
        self.assertEqual(config["keywords"], restored_config["keywords"])
        self.assertEqual(config["ai"]["prompt"], restored_config["ai"]["prompt"])
        self.assertNotIn("api_key", restored_config["ai"])
        self.assertEqual(1, application.query_history()[0])

    def test_upgrade_with_only_database_creates_verifies_and_restores_database(self):
        application = self.application()
        self.populate(application)
        application.config_file.unlink()
        self.assertFalse(application.config_file.exists())
        self.assertTrue(application.database_file.is_file())

        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            cli_status = main(["--prepare-upgrade"], application=application)

        self.assertEqual(0, cli_status, output.getvalue())
        prepared = json.loads(output.getvalue())
        self.assertEqual("backed_up", prepared["status"])
        self.assertTrue(prepared["verified"])
        backup = Path(prepared["backup_file"])
        self.assertEqual("valid", application.verify_backup(backup)["status"])
        with zipfile.ZipFile(backup) as archive:
            names = set(archive.namelist())
            self.assertIn("bids.db", names)
            self.assertIn("manifest.json", names)
            self.assertNotIn("config.json", names)

        verify_output = io.StringIO()
        with contextlib.redirect_stdout(verify_output):
            verify_status = main(
                ["--verify-backup", str(backup)], application=application)
        self.assertEqual(0, verify_status)
        self.assertIn("备份有效", verify_output.getvalue())
        self.assertIn("公告 1 条", verify_output.getvalue())

        pending = application.restore_backup(backup)
        self.assertEqual("confirmation_required", pending["status"])
        self.assertIn("备份中包含", pending["message"])
        self.assertEqual(1, application.query_history()[0])

        application.clear_history()
        self.assertEqual(0, application.query_history()[0])

        restored = application.restore_backup(backup, confirmed=True)

        self.assertEqual("restored", restored["status"])
        self.assertEqual(1, application.query_history()[0])
        self.assertEqual(
            ["无人机巡检服务采购公告"],
            [row["title"] for row in application.query_history()[1]])
        self.assertFalse(application.config_file.exists())

        # Even if config now exists on disk, a DB-only archive never overwrites it.
        application.save_config(self.config())
        application.restore_backup(backup, confirmed=True)
        self.assertEqual(self.config()["keywords"], application.load_config()["keywords"])
        self.assertEqual(1, application.query_history()[0])

    def test_legacy_partial_install_migration_restores_only_backed_up_members(self):
        for kind in ("config_only", "db_only"):
            with self.subTest(kind=kind):
                program = self.root / f"partial-program-{kind}"
                legacy = program / "original_desktop"
                local_app_data = self.root / f"partial-local-{kind}"
                program.mkdir()
                (program / ".bidmonitor-installed").write_text("installed\n", encoding="utf-8")
                old = self.application(home=legacy)
                self.populate(old)
                old.close()
                if kind == "config_only":
                    for suffix in ("", "-wal", "-shm"):
                        (legacy / "data" / f"bids.db{suffix}").unlink(missing_ok=True)
                else:
                    (legacy / "user_config.json").unlink()
                legacy_before = {
                    str(path.relative_to(legacy)): hashlib.sha256(path.read_bytes()).hexdigest()
                    for path in legacy.rglob("*") if path.is_file()
                }

                environment = {
                    "LOCALAPPDATA": str(local_app_data),
                    "BIDMONITOR_DESKTOP_MODE": "installed",
                }
                with patch.dict(os.environ, environment, clear=True), \
                        patch.object(sys, "executable", str(program / "BidMonitorDesktop.exe")), \
                        patch.object(sys, "frozen", True, create=True):
                    upgrading = DesktopApplication(
                        crawler_factory=lambda config: [StaticCrawler()],
                        credential_store=IsolatedCredentialStore(),
                        clock=lambda: "2026-12-29T14:00:00+00:00",
                    )
                    self.applications.append(upgrading)
                    self.assertTrue(upgrading.data_diagnostics()["migration_required"])

                    result = upgrading.prepare_upgrade()

                    self.assertEqual("backed_up", result["status"])
                    self.assertEqual("migrated", result["migration"])
                    self.assertTrue(result["verified"])
                    self.assertEqual(
                        "valid", upgrading.verify_backup(result["backup_file"])["status"])
                    upgrading.close()

                    restarted = DesktopApplication(
                        crawler_factory=lambda config: [StaticCrawler()],
                        credential_store=IsolatedCredentialStore(),
                    )
                    self.applications.append(restarted)
                    self.assertEqual("installed", restarted.data_diagnostics()["selection"])
                    self.assertFalse(restarted.data_diagnostics()["migration_required"])
                    target_home = (local_app_data / "BidMonitor" / "Desktop").resolve()
                    if kind == "config_only":
                        self.assertEqual("无人机", restarted.load_config()["keywords"])
                        self.assertFalse((target_home / "data" / "bids.db").exists())
                    else:
                        self.assertEqual(1, restarted.query_history()[0])
                        self.assertFalse((target_home / "user_config.json").exists())

                self.assertEqual(legacy_before, {
                    str(path.relative_to(legacy)): hashlib.sha256(path.read_bytes()).hexdigest()
                    for path in legacy.rglob("*") if path.is_file()
                })

    def test_legacy_migration_failure_preserves_existing_channel_evidence(self):
        program = self.root / "receipt-evidence-program"
        legacy = program / "original_desktop"
        local_app_data = self.root / "receipt-evidence-local"
        program.mkdir()
        (program / ".bidmonitor-installed").write_text("installed\n", encoding="utf-8")
        old = self.application(home=legacy)
        self.populate(old)
        old.close()

        target_home = (local_app_data / "BidMonitor" / "Desktop").resolve()
        target_home.mkdir(parents=True)
        evidence_file = target_home / "notification-channel-evidence.json"
        evidence_bytes = b'{"schema_version": 1, "channels": {}}\n'
        evidence_file.write_bytes(evidence_bytes)

        environment = {
            "LOCALAPPDATA": str(local_app_data),
            "BIDMONITOR_DESKTOP_MODE": "installed",
        }
        with patch.dict(os.environ, environment, clear=True), \
                patch.object(sys, "executable", str(program / "BidMonitorDesktop.exe")), \
                patch.object(sys, "frozen", True, create=True):
            upgrading = DesktopApplication(
                crawler_factory=lambda config: [StaticCrawler()],
                credential_store=IsolatedCredentialStore(),
                clock=lambda: "2026-12-29T14:00:00+00:00",
            )
            self.applications.append(upgrading)
            self.assertTrue(upgrading.data_diagnostics()["migration_required"])
            real_replace = os.replace

            def fail_receipt(source, destination):
                if Path(destination).resolve() == (target_home / "legacy-migration.json").resolve():
                    raise OSError("确定性回执发布失败")
                return real_replace(source, destination)

            with patch(
                    "apps.desktop.bidmonitor_desktop.application.os.replace",
                    side_effect=fail_receipt):
                with self.assertRaisesRegex(Exception, "回执发布失败"):
                    upgrading.prepare_upgrade()

            self.assertTrue(evidence_file.is_file(), "迁移失败回滚后原有渠道证据丢失")
            self.assertEqual(evidence_bytes, evidence_file.read_bytes())
            self.assertFalse((target_home / "user_config.json").exists())
            self.assertFalse((target_home / "data" / "bids.db").exists())
            self.assertTrue((legacy / "user_config.json").is_file())
            self.assertTrue((legacy / "data" / "bids.db").is_file())

    def test_upgrade_backup_with_only_secret_config_file_degrades_to_database_backup(self):
        application = self.application()
        self.populate(application)
        secret_only = json.dumps({"password": "top-level-only-secret"}).encode("utf-8")
        application.config_file.write_bytes(secret_only)

        result = application.prepare_upgrade()

        self.assertEqual("backed_up", result["status"])
        self.assertTrue(result["verified"])
        backup = Path(result["backup_file"])
        verified = application.verify_backup(backup)
        self.assertEqual("valid", verified["status"])
        self.assertIsNone(verified["configuration"])
        self.assertEqual(1, verified["database"]["notice_count"])
        with zipfile.ZipFile(backup) as archive:
            names = set(archive.namelist())
            self.assertIn("bids.db", names)
            self.assertNotIn("config.json", names)
            for name in names:
                self.assertNotIn(b"top-level-only-secret", archive.read(name))

        restored = application.restore_backup(backup, confirmed=True)
        self.assertEqual("restored", restored["status"])
        self.assertEqual(secret_only, application.config_file.read_bytes())
        self.assertEqual(1, application.query_history()[0])

    def test_incomplete_receipt_rollback_has_recovery_diagnostic_and_can_retry(self):
        program = self.root / "incomplete-receipt-program"
        legacy = program / "original_desktop"
        local_app_data = self.root / "incomplete-receipt-local"
        program.mkdir()
        (program / ".bidmonitor-installed").write_text("installed\n", encoding="utf-8")
        old = self.application(home=legacy)
        self.populate(old)
        old.close()
        legacy_before = {
            str(path.relative_to(legacy)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in legacy.rglob("*") if path.is_file()
        }
        environment = {
            "LOCALAPPDATA": str(local_app_data),
            "BIDMONITOR_DESKTOP_MODE": "installed",
        }
        with patch.dict(os.environ, environment, clear=True), \
                patch.object(sys, "executable", str(program / "BidMonitorDesktop.exe")), \
                patch.object(sys, "frozen", True, create=True):
            upgrading = DesktopApplication(
                crawler_factory=lambda config: [StaticCrawler()],
                credential_store=IsolatedCredentialStore(),
                clock=lambda: "2026-12-29T14:00:00+00:00",
            )
            self.applications.append(upgrading)
            target_home = Path(upgrading.data_diagnostics()["data_home"])
            target_config = target_home / "user_config.json"
            target_sidecar = target_home / "data" / "bids.db-wal"
            receipt = target_home / "legacy-migration.json"
            real_replace = os.replace
            real_unlink = Path.unlink
            receipt_publish_failed = False

            def fail_receipt_publish(source, destination):
                nonlocal receipt_publish_failed
                if Path(destination).expanduser().resolve() == receipt.resolve():
                    receipt_publish_failed = True
                    raise OSError("确定性回执发布失败")
                return real_replace(source, destination)

            def fail_target_withdrawal(path, *args, **kwargs):
                if (receipt_publish_failed and Path(path).expanduser().resolve() in (
                        target_config.resolve(), target_sidecar.resolve())):
                    raise OSError("确定性目标文件撤回失败")
                return real_unlink(path, *args, **kwargs)

            with patch(
                    "apps.desktop.bidmonitor_desktop.application.os.replace",
                    side_effect=fail_receipt_publish), \
                    patch.object(Path, "unlink", new=fail_target_withdrawal):
                with self.assertRaises(BackupRecoveryError) as caught:
                    upgrading.prepare_upgrade()

            message = str(caught.exception)
            self.assertIn("迁移回执发布失败且目标撤回不完整", message)
            self.assertIn("未撤回目标文件：", message)
            self.assertIn(str(target_config), message)
            self.assertIn(str(target_sidecar), message)
            self.assertNotIn("['", message)
            self.assertIn("OSError", message)
            self.assertIn("旧目录和已验证备份仍保留", message)
            self.assertNotIn("NameError", message)
            self.assertTrue(target_config.is_file())
            self.assertFalse((target_home / "data" / "bids.db").exists())
            backups = list((target_home / "backups" / "upgrades").glob("*.zip"))
            self.assertEqual(1, len(backups))
            self.assertEqual("valid", upgrading.verify_backup(backups[0])["status"])
            self.assertEqual(legacy_before, {
                str(path.relative_to(legacy)): hashlib.sha256(path.read_bytes()).hexdigest()
                for path in legacy.rglob("*") if path.is_file()
            })

            self.assertEqual("migrated", upgrading.prepare_upgrade()["migration"])
            self.assertEqual(1, upgrading.query_history()[0])


    def test_incomplete_migration_withdrawal_does_not_restore_stale_evidence(self):
        program = self.root / "incomplete-withdrawal-evidence-program"
        legacy = program / "original_desktop"
        local_app_data = self.root / "incomplete-withdrawal-evidence-local"
        program.mkdir()
        (program / ".bidmonitor-installed").write_text("installed\n", encoding="utf-8")
        old = self.application(home=legacy)
        self.populate(old)
        old.close()

        target_home = (local_app_data / "BidMonitor" / "Desktop").resolve()
        target_home.mkdir(parents=True)
        evidence_file = target_home / "notification-channel-evidence.json"
        evidence_file.write_bytes(b'{"schema_version": 1, "channels": {}}\n')

        environment = {
            "LOCALAPPDATA": str(local_app_data),
            "BIDMONITOR_DESKTOP_MODE": "installed",
        }
        with patch.dict(os.environ, environment, clear=True), \
                patch.object(sys, "executable", str(program / "BidMonitorDesktop.exe")), \
                patch.object(sys, "frozen", True, create=True):
            upgrading = DesktopApplication(
                crawler_factory=lambda config: [StaticCrawler()],
                credential_store=IsolatedCredentialStore(),
                clock=lambda: "2026-12-29T14:00:00+00:00",
            )
            self.applications.append(upgrading)
            self.assertTrue(upgrading.data_diagnostics()["migration_required"])
            target_config = target_home / "user_config.json"
            target_sidecar = target_home / "data" / "bids.db-wal"
            receipt = target_home / "legacy-migration.json"
            real_replace = os.replace
            real_unlink = Path.unlink
            receipt_publish_failed = False

            def fail_receipt_publish(source, destination):
                nonlocal receipt_publish_failed
                if Path(destination).expanduser().resolve() == receipt.resolve():
                    receipt_publish_failed = True
                    raise OSError("确定性回执发布失败")
                return real_replace(source, destination)

            def fail_target_withdrawal(path, *args, **kwargs):
                if (receipt_publish_failed and Path(path).expanduser().resolve() in (
                        target_config.resolve(), target_sidecar.resolve())):
                    raise OSError("确定性目标文件撤回失败")
                return real_unlink(path, *args, **kwargs)

            with patch(
                    "apps.desktop.bidmonitor_desktop.application.os.replace",
                    side_effect=fail_receipt_publish), \
                    patch.object(Path, "unlink", new=fail_target_withdrawal):
                with self.assertRaises(BackupRecoveryError):
                    upgrading.prepare_upgrade()

            # Incomplete withdrawal left target_config on disk; old evidence must not return.
            self.assertTrue(target_config.is_file())
            self.assertFalse(evidence_file.exists(), "撤回不完整却放回迁移前渠道证据")
            self.assertEqual([], list(target_home.glob(".notification-evidence-*.retire")))

    def test_partial_upgrade_archives_reject_tampering_and_extra_members(self):
        application = self.application()
        self.populate(application)
        application.config_file.unlink()
        db_only = Path(application.prepare_upgrade()["backup_file"])

        application.save_config(self.config())
        config_only = Path(application.prepare_upgrade()["backup_file"])

        def rewrite_archive(source, mutate):
            with zipfile.ZipFile(source) as archive:
                payloads = {name: archive.read(name) for name in archive.namelist()}
            mutate(payloads)
            target = self.root / f"tampered-{self._tamper_seq[0]}.zip"
            self._tamper_seq[0] += 1
            with zipfile.ZipFile(target, "w") as archive:
                for name, payload in payloads.items():
                    archive.writestr(name, payload)
            return target

        self._tamper_seq = [0]

        def bad_config_hash(payloads):
            payloads["config.json"] = payloads["config.json"] + b" "

        def extra_member(payloads):
            payloads["extra.txt"] = b"unexpected"

        def manifest_member_mismatch(payloads):
            manifest = json.loads(payloads["manifest.json"].decode("utf-8"))
            manifest["files"]["bids.db"] = manifest["files"]["config.json"]
            del manifest["files"]["config.json"]
            payloads["manifest.json"] = json.dumps(manifest).encode("utf-8")

        def corrupted_partial_db(payloads):
            manifest = json.loads(payloads["manifest.json"].decode("utf-8"))
            payloads["bids.db"] = b"not-sqlite"
            manifest["files"]["bids.db"] = {
                "sha256": hashlib.sha256(payloads["bids.db"]).hexdigest(),
                "size": len(payloads["bids.db"]),
            }
            payloads["manifest.json"] = json.dumps(manifest).encode("utf-8")

        candidates = [
            rewrite_archive(config_only, bad_config_hash),
            rewrite_archive(config_only, extra_member),
            rewrite_archive(config_only, manifest_member_mismatch),
            rewrite_archive(db_only, corrupted_partial_db),
        ]
        before_config = application.config_file.read_bytes()
        for candidate in candidates:
            with self.subTest(candidate=candidate.name):
                with self.assertRaises(Exception):
                    application.verify_backup(candidate)
                with self.assertRaises(Exception):
                    application.restore_backup(candidate, confirmed=True)
        self.assertEqual(before_config, application.config_file.read_bytes())
        self.assertEqual(1, application.query_history()[0])

    def test_public_build_info_reports_the_real_running_version_without_other_actions(self):
        application = self.application()
        output = io.StringIO()

        with contextlib.redirect_stdout(output):
            status = main(["--build-info"], application=application)

        self.assertEqual(0, status)
        self.assertEqual(application.version_info(), json.loads(output.getvalue()))
        with contextlib.redirect_stderr(io.StringIO()):
            rejected = main(["--build-info", "--history"], application=application)
        self.assertNotEqual(0, rejected)


if __name__ == "__main__":
    unittest.main()
