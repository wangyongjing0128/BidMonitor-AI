import json
import logging
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from apps.desktop.bidmonitor_desktop.application import DesktopApplication
from apps.desktop.tests.test_credentials import IsolatedCredentialStore


@unittest.skipUnless(os.name == "nt" or os.environ.get("DISPLAY"),
                     "需要真实 Tk 显示；Windows CI 或显式 Xvfb 功能调试执行")
class GuiCredentialMigrationTest(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.home = Path(self.temporary_directory.name)
        self.store = IsolatedCredentialStore()
        self.secret = "ci-gui-legacy-secret-not-a-real-credential"
        self.legacy = {
            "keywords": "无人机", "exclude": "", "must_contain": "", "interval": 20,
            "enabled_sites": [], "custom_sites": [], "use_selenium": False,
            "contacts": [], "email_enabled": False, "sms_enabled": False,
            "wechat_enabled": False, "voice_enabled": False,
            "ai": {"enable": False, "base_url": "", "api_key": self.secret, "model": ""},
        }
        self.config_file = self.home / "user_config.json"
        self.config_file.write_text(json.dumps(self.legacy), encoding="utf-8")
        self.application = DesktopApplication(home=self.home, credential_store=self.store)
        self.view = None

    def tearDown(self):
        if self.view is not None:
            self.view.root.destroy()
        self.application.close()
        root_logger = logging.getLogger()
        for handler in root_logger.handlers[:]:
            root_logger.removeHandler(handler)
            handler.close()
        self.temporary_directory.cleanup()

    def create_view(self, consent):
        from apps.desktop.bidmonitor_desktop.gui import MonitorGUI
        with patch("apps.desktop.bidmonitor_desktop.gui.messagebox.askyesno",
                   return_value=consent) as ask, \
                patch("apps.desktop.bidmonitor_desktop.gui.messagebox.showinfo"), \
                patch("apps.desktop.bidmonitor_desktop.gui.messagebox.showwarning"), \
                patch("apps.desktop.bidmonitor_desktop.gui.messagebox.showerror") as show_error:
            self.view = MonitorGUI(application=self.application)
            self._show_error = show_error
            self._ask = ask
        return self.view

    def test_gui_consent_runs_migration_and_cleans_legacy_plaintext(self):
        self.create_view(consent=True)

        self._ask.assert_called_once()
        self.assertEqual(self.secret, self.store.read("ai.api_key"))
        self.assertNotIn(self.secret, self.config_file.read_text(encoding="utf-8"))
        backups = list(self.home.glob("*.credential-migration-*"))
        self.assertEqual(1, len(backups))
        self.assertNotIn(self.secret, backups[0].read_text(encoding="utf-8"))

    def test_contact_toggle_failure_rolls_back_ui_and_has_no_success_log(self):
        self.legacy["contacts"] = [{
            "name": "测试联系人", "enabled": False, "phone": "", "wechat_token": "", "email": None,
        }]
        self.config_file.write_text(json.dumps(self.legacy), encoding="utf-8")
        self.create_view(consent=True)
        before = self.config_file.read_bytes()
        self.store.fail_writes.add("ai.api_key")
        self.view.ai_key_var.set("ci-new-value-that-fails-to-save")

        def widgets(root):
            yield root
            for child in root.winfo_children():
                yield from widgets(child)

        toggles = [widget for widget in widgets(self.view.root)
                   if widget.winfo_class() == "TCheckbutton"
                   and "测试联系人" in widget.cget("text")]
        self.assertEqual(1, len(toggles))
        with patch("apps.desktop.bidmonitor_desktop.gui.messagebox.showerror"):
            toggles[0].invoke()

        self.assertFalse(self.view.contacts[0]["enabled"])
        self.assertEqual(before, self.config_file.read_bytes())
        log_text = self.view.log_text.get("1.0", "end")
        self.assertNotIn("联系人 测试联系人 已启用", log_text)

    def test_gui_menu_allows_migration_after_initial_refusal(self):
        self.create_view(consent=False)
        before = self.config_file.read_bytes()
        self.assertEqual({}, self.store.values)

        with patch("apps.desktop.bidmonitor_desktop.gui.messagebox.askyesno", return_value=True), \
                patch("apps.desktop.bidmonitor_desktop.gui.messagebox.showinfo"):
            index = self.view.menubar.index("秘密凭据迁移")
            self.view.menubar.invoke(index)

        self.assertEqual(self.secret, self.store.read("ai.api_key"))
        self.assertNotEqual(before, self.config_file.read_bytes())
        self.assertNotIn(self.secret, self.config_file.read_text(encoding="utf-8"))

    def test_gui_refusal_preserves_legacy_file_and_blocks_later_save(self):
        before = self.config_file.read_bytes()
        self.create_view(consent=False)

        self._ask.assert_called_once()
        self.assertEqual({}, self.store.values)
        self.assertEqual(before, self.config_file.read_bytes())
        def widgets(root):
            yield root
            for child in root.winfo_children():
                yield from widgets(child)

        save_buttons = [widget for widget in widgets(self.view.root)
                        if widget.winfo_class() == "TButton"
                        and widget.cget("text") == "保存 AI 配置"]
        self.assertEqual(1, len(save_buttons))
        with patch("apps.desktop.bidmonitor_desktop.gui.messagebox.showerror") as show_error:
            save_buttons[0].invoke()
        show_error.assert_called_once()
        self.assertEqual(before, self.config_file.read_bytes())
        self.assertEqual({}, self.store.values)


if __name__ == "__main__":
    unittest.main()
