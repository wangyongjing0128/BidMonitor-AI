import json
import logging
import os
import sqlite3
import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from apps.desktop.bidmonitor_desktop.application import DesktopApplication
from apps.desktop.tests.test_application import StaticCrawler
from apps.desktop.tests.test_credentials import IsolatedCredentialStore
from apps.desktop.tests.test_lifecycle import FakeAutoStart
from apps.desktop.tests.test_notification_channels import (
    prepare_mismatched_restore_with_verified_email_setup,
)
from apps.desktop.tests.test_notification_ledger import DeterministicNotificationAdapter


@unittest.skipUnless(os.name == "nt" or os.environ.get("DISPLAY"),
                     "需要真实 Tk 显示；Windows CI 或显式 Xvfb 功能调试执行")
class GuiNotificationTest(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.home = Path(self.temporary_directory.name)
        self.views = []
        self.applications = []

    def tearDown(self):
        for view in self.views:
            try:
                view.root.destroy()
            except Exception:
                pass
        for application in self.applications:
            application.close()
        for handler in logging.getLogger().handlers[:]:
            logging.getLogger().removeHandler(handler)
            handler.close()
        self.temporary_directory.cleanup()

    def application(self, home, notification_adapter=None):
        application = DesktopApplication(
            home=home,
            crawler_factory=lambda config: [StaticCrawler()],
            notification_adapter=notification_adapter,
            credential_store=IsolatedCredentialStore(),
            autostart_adapter=FakeAutoStart(),
        )
        self.applications.append(application)
        return application

    def view(self, application):
        from apps.desktop.bidmonitor_desktop.gui import MonitorGUI
        with patch("apps.desktop.bidmonitor_desktop.gui.messagebox.showinfo"), \
                patch("apps.desktop.bidmonitor_desktop.gui.messagebox.showwarning"), \
                patch("apps.desktop.bidmonitor_desktop.gui.messagebox.showerror"):
            view = MonitorGUI(application=application)
        self.views.append(view)
        return view

    @staticmethod
    def switches(view):
        return {
            "email": view.email_enabled.get(),
            "sms": view.sms_enabled.get(),
            "wechat": view.wechat_enabled.get(),
            "voice": view.voice_enabled.get(),
        }

    @staticmethod
    def enterprise_wechat_config():
        return {
            "keywords": "无人机", "exclude": "", "must_contain": "",
            "enabled_sites": [],
            "custom_sites": [{
                "name": StaticCrawler.name, "url": "https://example.test/notices",
            }],
            "use_selenium": False,
            "contacts": [{
                "name": "企业微信禁用回归", "enabled": True,
                "wechat_token": "isolated-contact-push-token",
            }],
            "email_enabled": False, "sms_enabled": False,
            "wechat_enabled": True, "voice_enabled": False,
            "wechat_config": {
                "provider": "enterprise",
                "webhook_url": "https://example.test/isolated-enterprise-webhook",
            },
            "notification": {
                "legacy_transport_policy": {"mode": "conservative", "max_attempts": 4},
            },
            "ai": {"enable": False},
        }

    def wait_until_idle(self, view, application):
        deadline = time.monotonic() + 10
        while application.lifecycle_status()["busy"] and time.monotonic() < deadline:
            view.root.update()
            time.sleep(0.01)
        view.root.update()
        self.assertFalse(application.lifecycle_status()["busy"], "真实 GUI 单次检索未结束")

    def walk_widgets(self, root):
        yield root
        for child in root.winfo_children():
            yield from self.walk_widgets(child)

    def invoke_button(self, root, text):
        buttons = [
            widget for widget in self.walk_widgets(root)
            if widget.winfo_class() in ("Button", "TButton") and widget.cget("text") == text
        ]
        self.assertEqual(1, len(buttons), f"应找到唯一公共按钮：{text}")
        buttons[0].invoke()

    def test_enterprise_wechat_stays_disabled_for_cli_and_real_gui_run(self):
        cli_adapter = DeterministicNotificationAdapter([True])
        cli = self.application(self.home / "cli", notification_adapter=cli_adapter)
        cli.save_config(self.enterprise_wechat_config())
        cli.run_once(cli.snapshot())
        self.assertEqual([], cli_adapter.calls)
        self.assertEqual([], cli.notification_status()["entries"])

        gui_adapter = DeterministicNotificationAdapter([True])
        gui = self.application(self.home / "gui", notification_adapter=gui_adapter)
        gui.save_config(self.enterprise_wechat_config())
        view = self.view(gui)

        with patch("apps.desktop.bidmonitor_desktop.gui.messagebox.showwarning"), \
                patch("apps.desktop.bidmonitor_desktop.gui.messagebox.showerror"):
            view.once_btn.invoke()
            self.wait_until_idle(view, gui)

        self.assertEqual(1, gui.query_history()[0])
        self.assertEqual([], gui_adapter.calls)
        self.assertEqual([], gui.notification_status()["entries"])
        self.assertEqual(
            gui.load_config()["notification"],
            view.run_config.config()["notification"],
        )

    def test_gui_ordinary_save_preserves_legacy_fields_and_referenced_credentials(self):
        application = self.application(self.home / "ordinary-save")
        config = self.enterprise_wechat_config()
        config["wechat_enabled"] = False
        config["contacts"][0]["enabled"] = False
        config["email"] = {
            "sender": "legacy-sender@example.test",
            "receiver": "legacy-receiver@example.test",
            "password": "isolated-legacy-email-secret",
            "legacy_timeout_seconds": 17,
        }
        config["notification"] = {
            "auth_code": "isolated-legacy-notification-secret",
            "legacy_retry_policy": {"maximum": 7},
        }
        config["legacy_upgrade_field"] = {"retain": ["完整旧配置"]}
        application.save_config(config)
        view = self.view(application)
        view.keywords_var.set("普通保存只覆盖显式控件")

        toggles = [
            widget for widget in self.walk_widgets(view.root)
            if widget.winfo_class() == "TCheckbutton"
            and "企业微信禁用回归" in widget.cget("text")
        ]
        self.assertEqual(1, len(toggles))
        with patch("apps.desktop.bidmonitor_desktop.gui.messagebox.showerror"):
            toggles[0].invoke()

        loaded = application.load_config()
        self.assertEqual("普通保存只覆盖显式控件", loaded["keywords"])
        self.assertTrue(loaded["contacts"][0]["enabled"])
        self.assertEqual(config["legacy_upgrade_field"], loaded["legacy_upgrade_field"])
        self.assertEqual(config["email"], loaded["email"])
        self.assertEqual(config["notification"], loaded["notification"])
        self.assertEqual(config["wechat_config"], loaded["wechat_config"])
        diagnostics = self.home / "ordinary-save-diagnostics.json"
        application.export_diagnostics(diagnostics)
        self.assertEqual(4, json.loads(diagnostics.read_text(
            encoding="utf-8"))["credential_storage"]["stored_count"])

    def test_new_install_all_channels_off_and_saved_enabled_states_survive(self):
        new_application = self.application(self.home / "new")
        new_view = self.view(new_application)

        self.assertEqual({
            "email": False, "sms": False, "wechat": False, "voice": False,
        }, self.switches(new_view))
        self.assertIn(
            "已验证 0 个；未验证 4 个；禁用 2 个",
            new_view.notification_channel_status_var.get(),
        )
        self.assertIn("腾讯云短信", new_view.notification_channel_status_var.get())
        self.assertIn("企业微信", new_view.notification_channel_status_var.get())
        with patch("apps.desktop.bidmonitor_desktop.gui.messagebox.showwarning"), \
                patch("apps.desktop.bidmonitor_desktop.gui.messagebox.showerror"):
            new_view.once_btn.invoke()
            self.wait_until_idle(new_view, new_application)
        self.assertEqual(1, new_application.query_history()[0])
        self.assertEqual([], new_application.notification_status()["entries"])
        self.assertEqual({
            "email_enabled": False, "sms_enabled": False,
            "wechat_enabled": False, "voice_enabled": False,
        }, {
            key: new_application.load_config()[key]
            for key in ("email_enabled", "sms_enabled", "wechat_enabled", "voice_enabled")
        })

        new_view.root.destroy()
        for handler in logging.getLogger().handlers[:]:
            logging.getLogger().removeHandler(handler)
            handler.close()

        legacy_application = self.application(self.home / "legacy")
        legacy_application.save_config({
            "keywords": "无人机", "enabled_sites": [], "custom_sites": [],
            "use_selenium": False, "contacts": [],
            "email_enabled": True, "sms_enabled": True,
            "wechat_enabled": True, "voice_enabled": True,
            "ai": {"enable": False},
        })
        legacy_view = self.view(legacy_application)

        self.assertEqual({
            "email": True, "sms": True, "wechat": True, "voice": True,
        }, self.switches(legacy_view))

    def test_restored_other_target_config_is_not_shown_as_verified_channel(self):
        adapter = DeterministicNotificationAdapter([True])
        application = DesktopApplication(
            home=self.home / "evidence-gui",
            credential_store=IsolatedCredentialStore(),
            autostart_adapter=FakeAutoStart(),
            notification_adapter=adapter,
        )
        self.applications.append(application)
        backup_b, email_cfg_a = prepare_mismatched_restore_with_verified_email_setup(application)
        self.assertEqual(
            "verified",
            application.test_notification("email", email_cfg_a, consent=True)["verification_state"])

        before_view = self.view(application)
        self.assertIn("邮件：已验证", before_view.notification_channel_status_var.get())
        before_view.root.destroy()

        application.restore_backup(backup_b, confirmed=True)
        after_view = self.view(application)

        text = after_view.notification_channel_status_var.get()
        self.assertIn("邮件：未验证", text)
        self.assertNotIn("邮件：已验证", text)


    def test_email_dialog_uses_module_for_explicit_test_send(self):
        from apps.desktop.bidmonitor_desktop.gui import EmailConfigDialog
        adapter = DeterministicNotificationAdapter([True])
        application = self.application(self.home / "dialog", notification_adapter=adapter)
        view = self.view(application)
        config = {
            "smtp_server": "smtp.example.test", "smtp_port": 465,
            "use_ssl": True, "sender": "sender@example.test",
            "receiver": "receiver@example.test", "password": "isolated-dialog-secret",
        }
        channel_status_refreshes = []

        def record_refresh():
            channel_status_refreshes.append("refreshed")

        dialog = EmailConfigDialog(
            view.root, [config], application=application, on_tested=record_refresh)
        dialog.email_listbox.selection_set(0)
        consent_prompts = []
        submitted_notices = []

        def accept_consent(*args, **kwargs):
            consent_prompts.append(args[1])
            return True

        with patch(
                "apps.desktop.bidmonitor_desktop.notifier.email.smtplib.SMTP_SSL",
                side_effect=AssertionError("GUI 不得绕过 Module 直接连接 SMTP")), \
                patch("apps.desktop.bidmonitor_desktop.gui.messagebox.askyesno",
                      side_effect=accept_consent), \
                patch("apps.desktop.bidmonitor_desktop.gui.messagebox.showerror"), \
                patch("apps.desktop.bidmonitor_desktop.gui.messagebox.showinfo",
                      side_effect=lambda *args, **kwargs: submitted_notices.append(args[1])):
            self.invoke_button(dialog, "📧 测试发送")

        self.assertEqual("receiver@example.test", adapter.calls[0]["address"])
        self.assertEqual(1, len(channel_status_refreshes))
        channel = next(item for item in application.notification_channels()["channels"]
                       if item["channel"] == "email")
        self.assertEqual("verified", channel["release_state"])
        self.assertEqual("submitted", channel["evidence"]["status"])
        self.assertIn("可能产生费用", "\n".join(consent_prompts))
        self.assertIn("已提交", "\n".join(submitted_notices))
        self.assertNotIn("请查收", "\n".join(submitted_notices))
        dialog.destroy()


    def test_email_dialog_rejected_consent_never_sends(self):
        from apps.desktop.bidmonitor_desktop.gui import EmailConfigDialog
        adapter = DeterministicNotificationAdapter([True])
        application = self.application(
            self.home / "cancel-consent", notification_adapter=adapter)
        view = self.view(application)
        config = {
            "smtp_server": "smtp.example.test", "smtp_port": 465,
            "use_ssl": True, "sender": "sender@example.test",
            "receiver": "receiver@example.test", "password": "isolated-dialog-secret",
        }
        channel_status_refreshes = []
        dialog = EmailConfigDialog(
            view.root, [config], application=application,
            on_tested=lambda: channel_status_refreshes.append("refreshed"))
        dialog.email_listbox.selection_set(0)

        with patch(
                "apps.desktop.bidmonitor_desktop.notifier.email.smtplib.SMTP_SSL",
                side_effect=AssertionError("拒绝同意后不得连接 SMTP")), \
                patch("apps.desktop.bidmonitor_desktop.gui.messagebox.askyesno",
                      return_value=False), \
                patch("apps.desktop.bidmonitor_desktop.gui.messagebox.showerror"), \
                patch("apps.desktop.bidmonitor_desktop.gui.messagebox.showinfo"):
            self.invoke_button(dialog, "📧 测试发送")

        self.assertEqual([], adapter.calls)
        self.assertEqual([], channel_status_refreshes)
        channel = next(item for item in application.notification_channels()["channels"]
                       if item["channel"] == "email")
        self.assertEqual("unverified", channel["release_state"])
        self.assertEqual("not_run", channel["evidence"]["status"])
        dialog.destroy()


    def test_gui_offers_confirmed_legacy_ledger_migration(self):
        home = self.home / "migration"
        home.mkdir()
        database = home / "bids.db"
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
                VALUES ('gui-legacy', 'GUI 旧公告', 'https://legacy.test/gui')
            """)
            connection.execute("""
                INSERT INTO deliveries (bid_id, channel, recipient, success, attempts)
                VALUES ('gui-legacy', 'email', 'hash', 1, 1)
            """)
        application = DesktopApplication(
            home=home, database_file=database,
            credential_store=IsolatedCredentialStore(),
            autostart_adapter=FakeAutoStart(),
        )
        self.applications.append(application)

        migration_prompts = []

        def accept_migration(*args, **kwargs):
            migration_prompts.append(args[1])
            return True

        with patch("apps.desktop.bidmonitor_desktop.gui.messagebox.askyesno",
                   side_effect=accept_migration):
            self.view(application)

        self.assertEqual(1, len(migration_prompts))
        self.assertIn("已提交", migration_prompts[0])
        self.assertFalse(application.notification_status()["migration_required"])
        self.assertEqual(
            "submitted", application.notification_status()["entries"][0]["status"])
        data_index = self.views[-1].menubar.index("数据管理")
        menu = self.views[-1].menubar.nametowidget(
            self.views[-1].menubar.entrycget(data_index, "menu"))
        self.assertIsNotNone(menu.index("迁移旧通知账本"))


if __name__ == "__main__":
    unittest.main()
