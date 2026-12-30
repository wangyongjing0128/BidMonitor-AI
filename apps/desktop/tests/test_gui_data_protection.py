import json
import logging
import os
import tempfile
import unittest
from pathlib import Path
from tkinter import TclError
from unittest.mock import patch

from apps.desktop.tests.test_backup_restore import BackupCrawler
from apps.desktop.tests.test_credentials import IsolatedCredentialStore
from apps.desktop.bidmonitor_desktop.application import DesktopApplication


@unittest.skipUnless(os.name == "nt" or os.environ.get("DISPLAY"),
                     "需要真实 Tk 显示；Windows CI 或显式 Xvfb 功能调试执行")
class GuiDataProtectionTest(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.home = Path(self.temporary_directory.name) / "gui-data"
        self.store = IsolatedCredentialStore()
        self.secret = "issue-8-gui-isolated-secret"
        self.application = DesktopApplication(
            home=self.home,
            credential_store=self.store,
            crawler_factory=lambda config: [BackupCrawler()],
        )
        self.application.save_config({
            "keywords": "备份恢复", "exclude": "", "must_contain": "",
            "enabled_sites": [], "custom_sites": [{
                "name": BackupCrawler.name, "url": "https://example.test/notices",
            }],
            "use_selenium": False, "contacts": [], "email_enabled": False,
            "sms_enabled": False, "wechat_enabled": False, "voice_enabled": False,
            "ai": {"enable": False, "api_key": self.secret, "prompt": "GUI 普通筛选标准"},
            "theme": {"bg": "#102030"},
        })
        result = self.application.run_once(self.application.snapshot())
        self.assertEqual(1, result["new_count"])
        self.view = None

    def tearDown(self):
        if self.view is not None:
            try:
                self.view.root.destroy()
            except Exception:
                pass
        self.application.close()
        for handler in logging.getLogger().handlers[:]:
            logging.getLogger().removeHandler(handler)
            handler.close()
        self.temporary_directory.cleanup()

    def create_view(self):
        from apps.desktop.bidmonitor_desktop.gui import MonitorGUI
        self.view = MonitorGUI(application=self.application)
        return self.view

    def invoke_data_menu(self, label):
        index = self.view.menubar.index("数据管理")
        menu = self.view.menubar.nametowidget(self.view.menubar.entrycget(index, "menu"))
        menu.invoke(menu.index(label))

    def test_gui_backup_restore_and_diagnostic_entries_use_module(self):
        self.create_view()
        backup = self.home.parent / "gui-backup.zip"
        diagnostics = self.home.parent / "gui-diagnostics.json"
        with patch("apps.desktop.bidmonitor_desktop.gui.filedialog.asksaveasfilename",
                   return_value=str(backup)), \
                patch("apps.desktop.bidmonitor_desktop.gui.messagebox.showinfo"):
            self.invoke_data_menu("创建并验证备份")
        self.assertEqual("valid", self.application.verify_backup(backup)["status"])
        self.assertEqual(1, self.application.query_history()[0])

        with patch("apps.desktop.bidmonitor_desktop.gui.filedialog.asksaveasfilename",
                   return_value=str(diagnostics)), \
                patch("apps.desktop.bidmonitor_desktop.gui.messagebox.showinfo"):
            self.invoke_data_menu("导出诊断")
        self.assertNotIn(self.secret, diagnostics.read_text(encoding="utf-8"))
        self.assertEqual("***已遮蔽***", json.loads(
            diagnostics.read_text(encoding="utf-8"))["configuration"]["ai"]["api_key"])
        self.assertEqual(1, self.application.query_history()[0])

        changed = self.application.load_config()
        changed["keywords"] = "恢复前 GUI 设置"
        self.application.save_config(changed)
        before = self.application.config_file.read_bytes()
        with patch("apps.desktop.bidmonitor_desktop.gui.filedialog.askopenfilename",
                   return_value=str(backup)), \
                patch("apps.desktop.bidmonitor_desktop.gui.messagebox.askyesno",
                      return_value=False):
            self.invoke_data_menu("验证并恢复备份")
        self.assertEqual(before, self.application.config_file.read_bytes())
        original_destroy = None
        if self.view is not None:
            original_destroy = self.view.root.destroy

        def assert_lifecycle_shutdown_before_destroy():
            self.assertTrue(self.view._closing)
            open_logs = [
                handler for handler in logging.getLogger().handlers
                if isinstance(handler, logging.FileHandler)
                and os.path.realpath(handler.baseFilename) == os.path.realpath(
                    self.application.log_file)
                and handler.stream is not None
            ]
            self.assertEqual([], open_logs)
            return original_destroy()

        with patch("apps.desktop.bidmonitor_desktop.gui.filedialog.askopenfilename",
                   return_value=str(backup)), \
                patch("apps.desktop.bidmonitor_desktop.gui.messagebox.askyesno",
                      return_value=True), \
                patch.object(self.view.root, "destroy",
                             side_effect=assert_lifecycle_shutdown_before_destroy), \
                patch("apps.desktop.bidmonitor_desktop.gui.messagebox.showinfo") as shown:
            self.invoke_data_menu("验证并恢复备份")
        self.assertEqual("备份恢复", self.application.load_config()["keywords"])
        self.assertEqual(1, self.application.query_history()[0])
        self.assertIn("重新授权", shown.call_args.args[1])
        with self.assertRaises(TclError):
            self.view.root.winfo_exists()

    def test_gui_delete_uses_independent_exact_phrase_and_closes_only_after_delete(self):
        self.create_view()
        other_home = self.home.parent / "other-context"
        other_home.mkdir()
        sentinel = other_home / "keep.txt"
        sentinel.write_text("不得修改", encoding="utf-8")

        with patch("apps.desktop.bidmonitor_desktop.gui.simpledialog.askstring",
                   return_value="删除"), \
                patch("apps.desktop.bidmonitor_desktop.gui.messagebox.showwarning"):
            self.invoke_data_menu("彻底删除数据")
        self.assertTrue(self.home.exists())
        self.assertTrue(self.view.root.winfo_exists())
        active_logs = [
            handler for handler in logging.getLogger().handlers
            if isinstance(handler, logging.FileHandler)
            and os.path.realpath(handler.baseFilename) == os.path.realpath(self.application.log_file)
            and handler.stream is not None
        ]
        self.assertEqual(1, len(active_logs))

        original_delete = self.application.delete_all_data

        def refuse_only_confirmed_delete(confirmation=None):
            if confirmation is None:
                return original_delete()
            raise RuntimeError("deterministic delete refusal")

        with patch("apps.desktop.bidmonitor_desktop.gui.simpledialog.askstring",
                   return_value="彻底删除桌面数据"), \
                patch.object(self.application, "delete_all_data",
                             side_effect=refuse_only_confirmed_delete), \
                patch("apps.desktop.bidmonitor_desktop.gui.messagebox.showerror") as shown_error:
            self.invoke_data_menu("彻底删除数据")
        shown_error.assert_called_once()
        self.assertTrue(self.home.exists())
        reopened_logs = [
            handler for handler in logging.getLogger().handlers
            if isinstance(handler, logging.FileHandler)
            and os.path.realpath(handler.baseFilename) == os.path.realpath(self.application.log_file)
            and handler.stream is not None
        ]
        self.assertEqual(1, len(reopened_logs))

        def assert_log_closed_before_delete(confirmation=None):
            if confirmation == "彻底删除桌面数据":
                open_data_logs = [
                    handler for handler in logging.getLogger().handlers
                    if isinstance(handler, logging.FileHandler)
                    and Path(handler.baseFilename).resolve() == self.application.log_file
                    and handler.stream is not None
                ]
                self.assertEqual([], open_data_logs)
            return original_delete(confirmation=confirmation)

        with patch("apps.desktop.bidmonitor_desktop.gui.simpledialog.askstring",
                   return_value="彻底删除桌面数据") as asked, \
                patch.object(self.application, "delete_all_data",
                             side_effect=assert_log_closed_before_delete), \
                patch("apps.desktop.bidmonitor_desktop.gui.messagebox.showerror") as shown_error, \
                patch("apps.desktop.bidmonitor_desktop.gui.messagebox.showinfo"):
            self.invoke_data_menu("彻底删除数据")
        self.assertIn(str(self.home.resolve()), asked.call_args.kwargs["prompt"])
        self.assertFalse(self.home.exists())
        self.assertEqual("不得修改", sentinel.read_text(encoding="utf-8"))
        with self.assertRaises(TclError):
            self.view.root.winfo_exists()


if __name__ == "__main__":
    unittest.main()
