import hashlib
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from apps.desktop.bidmonitor_desktop.application import DesktopApplication
from apps.desktop.tests.test_application import StaticCrawler
from apps.desktop.tests.test_credentials import IsolatedCredentialStore


def tree_state(root):
    root = Path(root)
    if not root.exists():
        return {}
    return {
        str(path.relative_to(root)): "<目录>" if path.is_dir()
        else hashlib.sha256(path.read_bytes()).hexdigest()
        for path in root.rglob("*")
    }


def write_history_database(path, unique_id, title):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as connection:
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
        connection.execute(
            "INSERT INTO bids (unique_id, title, url, source) VALUES (?, ?, ?, ?)",
            (unique_id, title, f"https://history.test/{unique_id}", "历史来源"),
        )
    connection.close()


class DesktopDataPathsTest(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_directory.name)
        self.program = self.root / "program"
        self.program.mkdir()
        self.local_app_data = self.root / "local-app-data"
        self.applications = []

    def tearDown(self):
        for application in self.applications:
            application.close()
        self.temporary_directory.cleanup()

    @contextmanager
    def environment(self, mode=None, home=None):
        values = {"LOCALAPPDATA": str(self.local_app_data)}
        if mode is not None:
            values["BIDMONITOR_DESKTOP_MODE"] = mode
        if home is not None:
            values["BIDMONITOR_DESKTOP_HOME"] = str(home)
        with patch.dict(os.environ, values, clear=True), \
                patch.object(sys, "executable", str(self.program / "BidMonitor.exe")), \
                patch.object(sys, "frozen", True, create=True):
            yield

    def application(self, home=None):
        application = DesktopApplication(
            home=home,
            crawler_factory=lambda config: [StaticCrawler()],
        )
        self.applications.append(application)
        return application

    def config(self):
        return {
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
        }

    def test_explicit_home_overrides_mode_and_legacy_and_survives_restart(self):
        explicit = self.root / "explicit"
        legacy = self.program / "original_desktop"
        legacy.mkdir()
        (legacy / "user_config.json").write_text('{"keywords": "旧数据"}\n', encoding="utf-8")
        legacy_before = tree_state(legacy)

        with self.environment(mode="installed", home=explicit):
            application = self.application()
            diagnostics = application.data_diagnostics()

            self.assertEqual("explicit", diagnostics["selection"])
            self.assertEqual(str(explicit.resolve()), diagnostics["data_home"])
            self.assertEqual(str((explicit / "user_config.json").resolve()), diagnostics["config_file"])
            self.assertEqual(str((explicit / "data" / "bids.db").resolve()), diagnostics["database_file"])
            self.assertEqual(str((explicit / "output_log.txt").resolve()), diagnostics["log_file"])
            self.assertFalse(diagnostics["migration_required"])

            application.save_config(self.config())
            application.register_source("显式来源", "https://explicit.test/notices")
            result = application.run_once(application.snapshot())
            self.assertEqual(1, result["new_count"])
            application.close()

            restarted = self.application()
            self.assertEqual(diagnostics, restarted.data_diagnostics())
            self.assertEqual(1, restarted.query_history()[0])

        self.assertEqual(legacy_before, tree_state(legacy))
        self.assertFalse((self.local_app_data).exists())

    def test_installed_mode_uses_local_app_data_and_never_writes_program_directory(self):
        (self.program / ".bidmonitor-installed").write_text("installed\n", encoding="utf-8")
        program_before = tree_state(self.program)

        with self.environment():
            application = self.application()
            diagnostics = application.data_diagnostics()
            expected_home = self.local_app_data / "BidMonitor" / "Desktop"

            self.assertEqual("installed", diagnostics["mode"])
            self.assertEqual("installed", diagnostics["selection"])
            self.assertEqual(str(expected_home.resolve()), diagnostics["data_home"])
            self.assertEqual(str((expected_home / "user_config.json").resolve()), diagnostics["config_file"])
            self.assertEqual(str((expected_home / "data" / "bids.db").resolve()), diagnostics["database_file"])
            self.assertEqual(str((expected_home / "output_log.txt").resolve()), diagnostics["log_file"])
            self.assertFalse(diagnostics["migration_required"])

            application.save_config(self.config())
            application.register_source("安装来源", "https://installed.test/notices")
            self.assertEqual(1, application.run_once(application.snapshot())["new_count"])
            application.close()

            restarted = self.application()
            self.assertEqual(diagnostics, restarted.data_diagnostics())
            self.assertEqual(1, restarted.query_history()[0])

        self.assertEqual(program_before, tree_state(self.program))
        self.assertTrue((expected_home / "user_config.json").is_file())
        self.assertTrue((expected_home / "data" / "bids.db").is_file())

    def test_portable_mode_uses_program_private_directory_and_survives_restart(self):
        with self.environment():
            application = self.application()
            diagnostics = application.data_diagnostics()
            expected_home = self.program / "runtime" / "desktop"

            self.assertEqual("portable", diagnostics["mode"])
            self.assertEqual("portable", diagnostics["selection"])
            self.assertEqual(str(expected_home.resolve()), diagnostics["data_home"])
            self.assertEqual(str((expected_home / "user_config.json").resolve()), diagnostics["config_file"])
            self.assertEqual(str((expected_home / "data" / "bids.db").resolve()), diagnostics["database_file"])
            self.assertEqual(str((expected_home / "output_log.txt").resolve()), diagnostics["log_file"])
            self.assertFalse(diagnostics["migration_required"])

            application.save_config(self.config())
            application.register_source("便携来源", "https://portable.test/notices")
            self.assertEqual(1, application.run_once(application.snapshot())["new_count"])
            application.close()

            restarted = self.application()
            self.assertEqual(diagnostics, restarted.data_diagnostics())
            self.assertEqual(1, restarted.query_history()[0])

        self.assertFalse(self.local_app_data.exists())
        self.assertTrue((expected_home / "user_config.json").is_file())
        self.assertTrue((expected_home / "data" / "bids.db").is_file())

    def test_installed_legacy_sample_is_read_only_until_controlled_migration(self):
        (self.program / ".bidmonitor-installed").write_text("installed\n", encoding="utf-8")
        legacy = self.program / "original_desktop"
        legacy.mkdir()
        (legacy / "user_config.json").write_text(
            '{\n  "keywords": "无人机,巡检",\n'
            '  "custom_sites": [{"name": "旧来源", "url": "https://legacy.test/list"}]\n}\n',
            encoding="utf-8",
        )
        database_file = legacy / "data" / "bids.db"
        database_file.parent.mkdir()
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
                VALUES ('legacy-4', '旧版无人机公告', 'https://legacy.test/4',
                        '2026-12-04', '旧来源', '', '旧采购单位')
            """)
        connection.close()
        program_before = tree_state(self.program)
        expected_home = self.local_app_data / "BidMonitor" / "Desktop"

        with self.environment():
            application = self.application()
            diagnostics = application.data_diagnostics()

            self.assertEqual("installed", diagnostics["mode"])
            self.assertEqual("legacy", diagnostics["selection"])
            self.assertEqual(str(expected_home.resolve()), diagnostics["data_home"])
            self.assertEqual(str((legacy / "user_config.json").resolve()), diagnostics["config_file"])
            self.assertEqual(str(database_file.resolve()), diagnostics["database_file"])
            self.assertEqual(str((expected_home / "output_log.txt").resolve()), diagnostics["log_file"])
            self.assertEqual(str(legacy.resolve()), diagnostics["legacy_home"])
            self.assertTrue(diagnostics["migration_required"])

            snapshot = application.snapshot()
            self.assertEqual(["无人机", "巡检"], snapshot.config()["keywords"])
            self.assertEqual("旧来源", snapshot.config()["custom_sites"][0]["name"])
            total, rows = application.query_history()
            self.assertEqual(1, total)
            self.assertEqual("旧版无人机公告", rows[0]["title"])

            with self.assertRaisesRegex(RuntimeError, "受控迁移"):
                application.save_config(self.config())
            with self.assertRaisesRegex(RuntimeError, "受控迁移"):
                application.run_once(snapshot)
            with self.assertRaisesRegex(RuntimeError, "受控迁移"):
                application.clear_history()
            with self.assertRaisesRegex(RuntimeError, "受控迁移"):
                application.restore_backup(self.root / "unused.zip", confirmed=True)
            with self.assertRaisesRegex(RuntimeError, "受控迁移"):
                application.delete_all_data(confirmation="彻底删除桌面数据")
            backup = self.root / "installed-legacy-read-only.zip"
            application.create_backup(backup)
            self.assertEqual(1, application.verify_backup(backup)["database"]["notice_count"])
            application.close()

            restarted = self.application()
            self.assertEqual(diagnostics, restarted.data_diagnostics())
            self.assertEqual("旧版无人机公告", restarted.query_history()[1][0]["title"])

        self.assertEqual(program_before, tree_state(self.program))
        self.assertFalse(expected_home.exists())

    def test_portable_legacy_home_remains_selected_without_migration(self):
        legacy = self.program / "original_desktop"
        legacy.mkdir()
        (legacy / "user_config.json").write_text(
            '{"keywords": "无人机", "custom_sites": []}\n', encoding="utf-8")
        before = tree_state(legacy)

        with self.environment(mode="portable"):
            application = self.application()
            diagnostics = application.data_diagnostics()

            self.assertEqual("portable", diagnostics["mode"])
            self.assertEqual("legacy", diagnostics["selection"])
            self.assertEqual(str(legacy.resolve()), diagnostics["data_home"])
            self.assertEqual(str(legacy.resolve()), diagnostics["legacy_home"])
            self.assertFalse(diagnostics["migration_required"])
            self.assertEqual(["无人机"], application.snapshot().config()["keywords"])
            application.close()

            restarted = self.application()
            self.assertEqual(diagnostics, restarted.data_diagnostics())
            self.assertEqual(["无人机"], restarted.snapshot().config()["keywords"])

        self.assertEqual(before, tree_state(legacy))
        self.assertFalse(self.local_app_data.exists())

    def test_installed_mode_recognizes_previous_runtime_desktop_as_read_only(self):
        legacy = self.program / "runtime" / "desktop"
        legacy.mkdir(parents=True)
        (legacy / "user_config.json").write_text(
            '{"keywords": "上一版配置", "custom_sites": []}\n', encoding="utf-8")
        before = tree_state(legacy)
        expected_home = self.local_app_data / "BidMonitor" / "Desktop"

        with self.environment(mode="installed"):
            application = self.application()
            diagnostics = application.data_diagnostics()

            self.assertEqual("legacy", diagnostics["selection"])
            self.assertEqual(str(expected_home.resolve()), diagnostics["data_home"])
            self.assertEqual(str((legacy / "user_config.json").resolve()), diagnostics["config_file"])
            self.assertEqual(str(legacy.resolve()), diagnostics["legacy_home"])
            self.assertTrue(diagnostics["migration_required"])
            self.assertEqual(["上一版配置"], application.snapshot().config()["keywords"])
            with self.assertRaisesRegex(RuntimeError, "受控迁移"):
                application.save_config(self.config())

        self.assertEqual(before, tree_state(legacy))
        self.assertFalse(expected_home.exists())

    def test_installed_mode_never_falls_back_when_local_app_data_is_missing(self):
        with self.environment(mode="installed"):
            del os.environ["LOCALAPPDATA"]
            with self.assertRaisesRegex(RuntimeError, "LOCALAPPDATA"):
                self.application()

        explicit = self.root / "explicit-without-local"
        with self.environment(mode="installed", home=explicit):
            del os.environ["LOCALAPPDATA"]
            application = self.application()
            self.assertEqual(str(explicit.resolve()), application.data_diagnostics()["data_home"])

        self.assertEqual({}, tree_state(self.program))
        self.assertFalse(explicit.exists())


    def test_installed_legacy_pending_wal_never_creates_sidecars(self):
        (self.program / ".bidmonitor-installed").write_text("installed\n", encoding="utf-8")
        source = self.root / "wal-source"
        source.mkdir()
        source_db = source / "bids.db"
        with sqlite3.connect(source_db) as connection:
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
        connection.close()

        writer = sqlite3.connect(source_db)
        try:
            writer.execute("PRAGMA journal_mode=WAL")
            writer.execute("PRAGMA wal_autocheckpoint=0")
            writer.execute("""
                INSERT INTO bids (unique_id, title, url, publish_date, source)
                VALUES ('wal-4', 'WAL 中的无人机公告', 'https://legacy.test/wal-4',
                        '2026-12-29', '旧来源')
            """)
            writer.commit()
            self.assertGreater((source / "bids.db-wal").stat().st_size, 0)

            legacy = self.program / "original_desktop"
            legacy.mkdir(parents=True, exist_ok=True)
            (legacy / "user_config.json").write_text(
                '{"keywords":"旧配置","custom_sites":[]}', encoding="utf-8")
            database_file = legacy / "data" / "bids.db"
            database_file.parent.mkdir(parents=True)
            shutil.copyfile(source_db, database_file)
            shutil.copyfile(source / "bids.db-wal", Path(str(database_file) + "-wal"))
        finally:
            writer.close()

        before = tree_state(legacy)
        self.assertNotIn("data/bids.db-shm", before)
        with self.environment(mode="installed"):
            application = self.application()
            outcomes = {}
            for name, action in (
                    ("history", application.query_history),
                    ("source_status", application.source_status),
                    ("backup", lambda: application.create_backup(
                        self.root / "pending-wal.zip"))):
                try:
                    action()
                    outcomes[name] = None
                except Exception as error:
                    outcomes[name] = error
            after = tree_state(legacy)

        self.assertEqual(before, after)
        for name, outcome in outcomes.items():
            with self.subTest(action=name):
                self.assertIsInstance(outcome, RuntimeError)
                self.assertIn("WAL", str(outcome))
                self.assertIn("受控迁移", str(outcome))
        self.assertFalse((self.root / "pending-wal.zip").exists())


    def test_invalid_mode_is_rejected_even_with_explicit_home(self):
        explicit = self.root / "explicit-invalid-mode"
        for constructor_home in (False, True):
            with self.subTest(constructor_home=constructor_home):
                home_argument = explicit if constructor_home else None
                environment_home = None if constructor_home else explicit
                with self.environment(mode="installd", home=environment_home):
                    with self.assertRaisesRegex(ValueError, "BIDMONITOR_DESKTOP_MODE"):
                        self.application(home=home_argument)

        self.assertFalse(explicit.exists())


    def test_existing_installed_data_and_legacy_data_require_controlled_resolution(self):
        (self.program / ".bidmonitor-installed").write_text("installed\n", encoding="utf-8")
        legacy = self.program / "original_desktop"
        legacy.mkdir()
        (legacy / "user_config.json").write_text(
            '{"keywords": "旧配置"}\n', encoding="utf-8")
        write_history_database(legacy / "data" / "bids.db", "old", "旧库公告")

        installed = self.local_app_data / "BidMonitor" / "Desktop"
        installed.mkdir(parents=True)
        (installed / "user_config.json").write_text(
            '{"keywords": "安装配置"}\n', encoding="utf-8")
        write_history_database(installed / "data" / "bids.db", "new", "安装库公告")
        before = {"legacy": tree_state(legacy), "installed": tree_state(installed)}

        with self.environment(mode="installed"):
            application = self.application()
            diagnostics = application.data_diagnostics()

            self.assertEqual("conflict", diagnostics["selection"])
            self.assertEqual(str(installed.resolve()), diagnostics["data_home"])
            self.assertEqual(str((installed / "user_config.json").resolve()), diagnostics["config_file"])
            self.assertEqual(str((installed / "data" / "bids.db").resolve()), diagnostics["database_file"])
            self.assertEqual(str(legacy.resolve()), diagnostics["legacy_home"])
            self.assertTrue(diagnostics["migration_required"])
            self.assertIn("并存", diagnostics["message"])
            self.assertIn("受控迁移", diagnostics["message"])
            self.assertEqual(["安装配置"], application.snapshot().config()["keywords"])
            total, rows = application.query_history()
            self.assertEqual(1, total)
            self.assertEqual("安装库公告", rows[0]["title"])
            with self.assertRaisesRegex(RuntimeError, "受控迁移"):
                application.save_config(self.config())
            with self.assertRaisesRegex(RuntimeError, "受控迁移"):
                application.run_once(application.snapshot())

        self.assertEqual(before["legacy"], tree_state(legacy))
        self.assertEqual(before["installed"], tree_state(installed))


    def test_installed_legacy_yaml_is_read_by_module_when_json_is_absent(self):
        legacy = self.program / "original_desktop"
        yaml_file = legacy / "config" / "config.yaml"
        yaml_file.parent.mkdir(parents=True)
        yaml_file.write_text(
            "keywords:\n  include: ['旧 YAML']\n"
            "crawler:\n  enabled_sites: ['chinabidding']\n",
            encoding="utf-8",
        )
        before = tree_state(legacy)

        with self.environment(mode="installed"):
            application = self.application()
            diagnostics = application.data_diagnostics()

            self.assertEqual(str(yaml_file.resolve()), diagnostics["config_file"])
            snapshot = application.snapshot()
            self.assertEqual(["旧 YAML"], snapshot.config()["keywords"])
            self.assertEqual(["chinabidding"], snapshot.config()["enabled_sites"])
            self.assertTrue(diagnostics["migration_required"])

        self.assertEqual(before, tree_state(legacy))

    def test_secret_migration_preserves_the_installed_legacy_write_gate(self):
        (self.program / ".bidmonitor-installed").write_text("installed\n", encoding="utf-8")
        legacy = self.program / "original_desktop"
        legacy.mkdir()
        config_file = legacy / "user_config.json"
        config_file.write_text(
            '{"keywords":"旧配置","ai":{"enable":false,"api_key":"ci-gated-legacy-secret"}}',
            encoding="utf-8")
        before = tree_state(legacy)
        store = IsolatedCredentialStore()

        with self.environment():
            application = DesktopApplication(credential_store=store)
            self.applications.append(application)
            self.assertTrue(application.data_diagnostics()["migration_required"])
            with self.assertRaisesRegex(RuntimeError, "受控迁移"):
                application.migrate_legacy_credentials(consent=True)

        self.assertEqual(before, tree_state(legacy))
        self.assertEqual({}, store.values)
        self.assertFalse(self.local_app_data.exists())

    def test_portable_legacy_secret_migration_creates_a_secret_free_backup(self):
        legacy = self.program / "original_desktop"
        legacy.mkdir()
        config_file = legacy / "user_config.json"
        config_file.write_text(
            '{"keywords":"便携旧配置","email_enabled":false,'
            '"custom_sites":[{"name":"旧来源","url":"https://legacy.test/notices"}],'
            '"ai":{"enable":false,"api_key":"ci-portable-legacy-secret"}}',
            encoding="utf-8")
        store = IsolatedCredentialStore()

        with self.environment(mode="portable"):
            application = DesktopApplication(credential_store=store)
            self.applications.append(application)
            result = application.migrate_legacy_credentials(consent=True)
            backup_text = Path(result["backup_file"]).read_text(encoding="utf-8")
            current_text = config_file.read_text(encoding="utf-8")

        self.assertEqual("migrated", result["status"])
        self.assertNotIn("ci-portable-legacy-secret", backup_text)
        self.assertNotIn("ci-portable-legacy-secret", current_text)
        self.assertIn("旧来源", backup_text)
        self.assertIn('"email_enabled": false', backup_text)

    def test_installed_home_secret_migration_creates_a_secret_free_backup(self):
        (self.program / ".bidmonitor-installed").write_text("installed\n", encoding="utf-8")
        home = self.local_app_data / "BidMonitor" / "Desktop"
        home.mkdir(parents=True)
        config_file = home / "user_config.json"
        config_file.write_text(
            '{"keywords":"安装旧配置","voice_enabled":true,'
            '"sms_config":{"provider":"aliyun","access_key_secret":"ci-installed-legacy-secret"}}',
            encoding="utf-8")
        store = IsolatedCredentialStore()
        program_before = tree_state(self.program)

        with self.environment():
            application = DesktopApplication(credential_store=store)
            self.applications.append(application)
            result = application.migrate_legacy_credentials(consent=True)
            backup_text = Path(result["backup_file"]).read_text(encoding="utf-8")
            current_text = config_file.read_text(encoding="utf-8")

        self.assertEqual("migrated", result["status"])
        self.assertNotIn("ci-installed-legacy-secret", backup_text)
        self.assertNotIn("ci-installed-legacy-secret", current_text)
        self.assertIn("安装旧配置", backup_text)
        self.assertIn('"voice_enabled": true', backup_text)
        self.assertEqual(program_before, tree_state(self.program))


if __name__ == "__main__":
    unittest.main()
