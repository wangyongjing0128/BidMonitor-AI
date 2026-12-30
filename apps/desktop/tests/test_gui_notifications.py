import logging
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from apps.desktop.bidmonitor_desktop.application import DesktopApplication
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

    def application(self, home):
        application = DesktopApplication(
            home=home,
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
        self.assertTrue(new_view._save_config())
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
        application = self.application(self.home / "dialog")
        view = self.view(application)
        config = {
            "smtp_server": "smtp.example.test", "smtp_port": 465,
            "use_ssl": True, "sender": "sender@example.test",
            "receiver": "receiver@example.test", "password": "isolated-dialog-secret",
        }
        refreshed = unittest.mock.Mock()
        dialog = EmailConfigDialog(
            view.root, [config], application=application, on_tested=refreshed)
        dialog.email_listbox.selection_set(0)
        result = {
            "ok": True, "status": "submitted", "status_label": "已提交",
            "message": "测试通知请求已提交；服务受理不代表已送达。",
        }

        pending = {
            "ok": False, "status": "consent_required", "status_label": "需要明确同意",
            "message": "真实测试可能产生费用；受理不代表送达。",
        }
        with patch.object(application, "test_notification", side_effect=[pending, result]) as test,                 patch("apps.desktop.bidmonitor_desktop.notifier.email.smtplib.SMTP_SSL",
                      side_effect=AssertionError("GUI 不得绕过 Module 直接连接 SMTP")),                 patch("apps.desktop.bidmonitor_desktop.gui.messagebox.askyesno",
                      return_value=True) as confirm,                 patch("apps.desktop.bidmonitor_desktop.gui.messagebox.showerror"),                 patch("apps.desktop.bidmonitor_desktop.gui.messagebox.showinfo") as info:
            dialog._test()

        self.assertEqual(2, test.call_count)
        self.assertEqual(unittest.mock.call("email", config), test.call_args_list[0])
        self.assertEqual(
            unittest.mock.call("email", config, consent=True), test.call_args_list[1])
        confirm.assert_called_once()
        refreshed.assert_called_once_with()
        self.assertIn("可能产生费用", confirm.call_args.args[1])
        self.assertIn("已提交", info.call_args.args[1])
        self.assertNotIn("请查收", info.call_args.args[1])
        dialog.destroy()


    def test_email_dialog_rejected_consent_never_sends(self):
        from apps.desktop.bidmonitor_desktop.gui import EmailConfigDialog
        application = self.application(self.home / "cancel-consent")
        view = self.view(application)
        config = {
            "smtp_server": "smtp.example.test", "smtp_port": 465,
            "use_ssl": True, "sender": "sender@example.test",
            "receiver": "receiver@example.test", "password": "isolated-dialog-secret",
        }
        dialog = EmailConfigDialog(view.root, [config], application=application)
        dialog.email_listbox.selection_set(0)
        pending = {
            "ok": False, "status": "consent_required", "status_label": "需要明确同意",
            "message": "真实测试可能产生费用；受理不代表送达。",
        }

        with patch.object(application, "test_notification", return_value=pending) as test,                 patch("apps.desktop.bidmonitor_desktop.notifier.email.smtplib.SMTP_SSL",
                      side_effect=AssertionError("拒绝同意后不得连接 SMTP")),                 patch("apps.desktop.bidmonitor_desktop.gui.messagebox.askyesno",
                      return_value=False) as confirm,                 patch("apps.desktop.bidmonitor_desktop.gui.messagebox.showerror") as error,                 patch("apps.desktop.bidmonitor_desktop.gui.messagebox.showinfo") as info:
            dialog._test()

        test.assert_called_once_with("email", config)
        confirm.assert_called_once()
        error.assert_not_called()
        info.assert_not_called()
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

        with patch("apps.desktop.bidmonitor_desktop.gui.messagebox.askyesno",
                   return_value=True) as confirm:
            self.view(application)

        confirm.assert_called_once()
        self.assertIn("已提交", confirm.call_args.args[1])
        self.assertFalse(application.notification_status()["migration_required"])
        self.assertEqual(
            "submitted", application.notification_status()["entries"][0]["status"])
        data_index = self.views[-1].menubar.index("数据管理")
        menu = self.views[-1].menubar.nametowidget(
            self.views[-1].menubar.entrycget(data_index, "menu"))
        self.assertIsNotNone(menu.index("迁移旧通知账本"))


if __name__ == "__main__":
    unittest.main()
