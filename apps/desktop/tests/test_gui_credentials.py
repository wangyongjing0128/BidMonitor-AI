import json
import logging
import os
import tempfile
import time
import unittest
import tkinter as tk
from pathlib import Path
from unittest.mock import Mock, patch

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

    def test_gui_edits_ai_criteria_and_regular_save_preserves_it_without_plaintext_secret(self):
        self.create_view(consent=True)
        criteria = "只保留用户明确需要的光伏巡检服务；排除设备采购。"
        self.view.ai_url_var.set("https://user-ai.example.test/v1/chat/completions")
        self.view.ai_key_var.set("ci-gui-new-key-not-a-real-credential")
        self.view.ai_model_combo.config(values=["deterministic-model"])
        self.view.ai_model_var.set("deterministic-model")
        self.view.ai_prompt_text.delete("1.0", "end")
        self.view.ai_prompt_text.insert("1.0", criteria)

        def widgets(root):
            yield root
            for child in root.winfo_children():
                yield from widgets(child)
        save = [widget for widget in widgets(self.view.root)
                if widget.winfo_class() == "TButton"
                and widget.cget("text") == "保存 AI 配置"]
        self.assertEqual(1, len(save))
        save[0].invoke()

        loaded = self.application.load_config()
        self.assertEqual(criteria, loaded["ai"]["prompt"])
        self.assertFalse(loaded["ai"]["enable"])
        self.assertEqual(
            "ci-gui-new-key-not-a-real-credential", self.store.read("ai.api_key"))
        self.assertNotIn(
            "ci-gui-new-key-not-a-real-credential",
            self.config_file.read_text(encoding="utf-8"))

    def test_gui_ordinary_save_preserves_confirmed_ai_even_with_blank_unloaded_widgets(self):
        self.create_view(consent=True)
        criteria = "已确认且必须保留的筛选标准"
        key = "ci-preserved-ai-key-not-a-real-credential"
        self.view.ai_url_var.set("https://user-ai.example.test/v1/chat/completions")
        self.view.ai_key_var.set(key)
        self.view.ai_model_combo.config(values=["deterministic-model"])
        self.view.ai_model_var.set("deterministic-model")
        self.view.ai_prompt_text.insert("1.0", criteria)
        self.view.ai_enable_var.set(True)
        with patch("apps.desktop.bidmonitor_desktop.gui.AITransparencyDialog") as dialog:
            dialog.return_value.show.return_value = True
            self.view._save_ai_config()
        acknowledged = self.application.load_config()["ai"]

        # Simulate a later ordinary save after an AI panel load failure/blank widgets.
        self.view.ai_prompt_text.delete("1.0", "end")
        self.view.ai_key_var.set("")
        self.view.keywords_var.set("普通保存的新关键词")
        with patch("apps.desktop.bidmonitor_desktop.gui.AITransparencyDialog") as dialog, \
                patch("apps.desktop.bidmonitor_desktop.gui.messagebox.showerror"):
            self.assertTrue(self.view._save_config())
            dialog.assert_not_called()

        loaded = self.application.load_config()
        self.assertEqual("普通保存的新关键词", loaded["keywords"])
        self.assertEqual(acknowledged, loaded["ai"])
        self.assertEqual(key, self.store.read("ai.api_key"))
        self.assertTrue(self.application.ai_disclosure()["enabled"])
        self.assertFalse(self.application.ai_disclosure()["confirmation_required"])

    def test_gui_first_enable_shows_full_disclosure_and_honours_cancellation(self):
        self.create_view(consent=True)
        endpoint = "https://user-ai.example.test/v1/chat/completions"
        criteria = "完整可见的自定义筛选标准"
        self.view.ai_url_var.set(endpoint)
        self.view.ai_model_combo.config(values=["deterministic-model"])
        self.view.ai_model_var.set("deterministic-model")
        self.view.ai_prompt_text.delete("1.0", "end")
        self.view.ai_prompt_text.insert("1.0", criteria)
        self.view.ai_enable_var.set(True)

        def widgets(root):
            yield root
            for child in root.winfo_children():
                yield from widgets(child)
        save = [widget for widget in widgets(self.view.root)
                if widget.winfo_class() == "TButton"
                and widget.cget("text") == "保存 AI 配置"][0]

        with patch("apps.desktop.bidmonitor_desktop.gui.AITransparencyDialog") as dialog, \
                patch("apps.desktop.bidmonitor_desktop.gui.messagebox.showerror") as error:
            dialog.return_value.show.return_value = False
            save.invoke()
            self.assertFalse(self.application.load_config()["ai"]["enable"])

            dialog.return_value.show.return_value = True
            save.invoke()
            error.assert_not_called()

        disclosure = dialog.call_args[0][1]
        self.assertEqual(endpoint, disclosure["endpoint"])
        self.assertEqual(criteria, disclosure["criteria"])
        self.assertTrue(disclosure["complete_title"])
        self.assertEqual(800, disclosure["content_character_limit"])
        self.assertIn("用户承担", disclosure["fee_notice"])
        self.assertTrue(self.application.load_config()["ai"]["enable"])
        self.assertFalse(self.application.ai_disclosure()["confirmation_required"])

    def test_gui_model_test_confirms_cost_uses_module_and_does_not_enable_ai(self):
        self.create_view(consent=True)
        self.view.ai_url_var.set("https://user-ai.example.test/v1/chat/completions")
        self.view.ai_key_var.set("ci-gui-test-key-not-a-real-credential")
        self.view.ai_model_combo.config(values=["deterministic-model"])
        self.view.ai_model_var.set("deterministic-model")
        self.view.ai_prompt_text.delete("1.0", "end")
        self.view.ai_prompt_text.insert("1.0", "可见筛选标准")
        self.view.ai_enable_var.set(False)

        class ImmediateThread:
            def __init__(self, target, daemon):
                self.target = target

            def start(self):
                self.target()

        with patch.object(
                self.application, "test_ai_model",
                return_value={"status": "passed", "message": "确定性测试通过"}) as module_test, \
                patch("apps.desktop.bidmonitor_desktop.ai_api.test_model",
                      side_effect=AssertionError("GUI 不得绕过 Module")), \
                patch("apps.desktop.bidmonitor_desktop.gui.threading.Thread", ImmediateThread), \
                patch("apps.desktop.bidmonitor_desktop.gui.AITransparencyDialog") as dialog:
            dialog.return_value.show.return_value = True
            self.view._run_ai_api_action("test")
            deadline = time.monotonic() + 2
            while self.view._ai_api_busy and time.monotonic() < deadline:
                self.view.root.update()
                time.sleep(0.01)

        self.assertFalse(self.view._ai_api_busy)
        module_test.assert_called_once()
        self.assertIs(True, module_test.call_args.kwargs["consent"])
        self.assertFalse(module_test.call_args.args[0]["ai"]["enable"])
        self.assertFalse(self.view.ai_enable_var.get())
        self.assertFalse(self.application.load_config()["ai"]["enable"])
        dialog.return_value.show.assert_called_once()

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
            "name": "测试联系人", "enabled": False, "phone": "",
            "wechat_token": "ci-contact-token-not-a-real-credential", "email": None,
        }]
        self.config_file.write_text(json.dumps(self.legacy), encoding="utf-8")
        self.create_view(consent=True)
        before = self.config_file.read_bytes()
        self.store.fail_writes.add("contacts.0.wechat_token")
        self.view.contacts[0]["wechat_token"] = "ci-contact-new-value-that-fails-to-save"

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


@unittest.skipUnless(os.name == "nt" or os.environ.get("DISPLAY"),
                     "需要真实 Tk 显示；Windows CI 或显式 Xvfb 功能调试执行")
class GuiRunSnapshotTest(unittest.TestCase):
    def setUp(self):
        from apps.desktop.tests.test_ai_transparency import DeterministicAIAdapter, StaticCrawler
        from apps.desktop.tests.test_lifecycle import FakeAutoStart

        self.temporary_directory = tempfile.TemporaryDirectory()
        self.home = Path(self.temporary_directory.name)
        self.ai = DeterministicAIAdapter()
        self.store = IsolatedCredentialStore()
        self.application = DesktopApplication(
            home=self.home, credential_store=self.store, ai_adapter=self.ai,
            crawler_factory=lambda config: [StaticCrawler()], autostart_adapter=FakeAutoStart())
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

    def create_view(self, ai_enabled=True, contacts=None):
        from apps.desktop.bidmonitor_desktop.gui import MonitorGUI
        from apps.desktop.tests.test_ai_transparency import StaticCrawler

        config = {
            "keywords": "无人机", "enabled_sites": [], "use_selenium": False,
            "custom_sites": [{"name": StaticCrawler.name, "url": StaticCrawler.source_url}],
            "contacts": list(contacts or []), "email_enabled": False, "sms_enabled": False,
            "wechat_enabled": False, "voice_enabled": False,
            "ai": {
                "enable": ai_enabled,
                "base_url": "https://user-ai.example.test/v1/chat/completions",
                "api_key": "issue-18-gui-isolated-key", "model": "deterministic-model",
                "prompt": "仅保留无人机巡检服务；排除设备采购。",
            },
        }
        self.application.save_config(config, ai_consent=True)
        with patch("apps.desktop.bidmonitor_desktop.gui.messagebox.showinfo"), \
                patch("apps.desktop.bidmonitor_desktop.gui.messagebox.showwarning"), \
                patch("apps.desktop.bidmonitor_desktop.gui.messagebox.showerror"):
            self.view = MonitorGUI(application=self.application, tray_adapter=Mock())
        return self.view

    def test_unchecking_ai_before_single_run_disables_the_snapshot_and_makes_no_request(self):
        view = self.create_view()
        self.assertTrue(view.ai_enable_var.get())
        view.ai_enable_var.set(False)
        snapshots = []
        start_single_run = self.application.start_single_run

        def capture_snapshot(snapshot, **callbacks):
            snapshots.append(snapshot.config())
            return start_single_run(snapshot, **callbacks)

        def widgets(root):
            yield root
            for child in root.winfo_children():
                yield from widgets(child)

        run_button = next(widget for widget in widgets(view.root)
                          if isinstance(widget, tk.Button)
                          and widget.cget("text") == "🔍 立即检索")
        with patch.object(
                self.application, "start_single_run", side_effect=capture_snapshot), \
                patch("apps.desktop.bidmonitor_desktop.gui.messagebox.showinfo"), \
                patch("apps.desktop.bidmonitor_desktop.gui.messagebox.showwarning"), \
                patch("apps.desktop.bidmonitor_desktop.gui.messagebox.showerror"):
            run_button.invoke()
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                view.root.update()
                if snapshots and self.application.lifecycle_status()["state"] == "idle":
                    break
                time.sleep(0.01)

        self.assertEqual(1, len(snapshots))
        self.assertFalse(snapshots[0]["ai"]["enable"])
        self.assertFalse(self.application.load_config()["ai"]["enable"])
        self.assertEqual([], self.ai.requests)
        self.assertEqual(1, self.application.query_history()[0])

    @staticmethod
    def _walk_widgets(root):
        yield root
        for child in root.winfo_children():
            yield from GuiRunSnapshotTest._walk_widgets(child)

    def _run_button(self, view):
        return next(widget for widget in self._walk_widgets(view.root)
                    if isinstance(widget, tk.Button)
                    and widget.cget("text") == "🔍 立即检索")

    def _answer_real_disclosure_dialog(self, view, button_text, captured):
        """Operate the real modal disclosure dialog like a user clicking its button."""
        def poll(attempt=0):
            dialog = next((
                widget for widget in view.root.winfo_children()
                if isinstance(widget, tk.Toplevel) and widget.winfo_exists()
                and widget.title() == "AI 数据外发与费用确认"), None)
            if dialog is not None:
                captured["text"] = "\n".join(
                    widget.get("1.0", "end-1c")
                    for widget in self._walk_widgets(dialog)
                    if isinstance(widget, tk.Text))
                buttons = [
                    widget for widget in self._walk_widgets(dialog)
                    if widget.winfo_class() in ("Button", "TButton")
                    and widget.cget("text") == button_text]
                if buttons:
                    captured["clicked"] = True
                    buttons[0].invoke()
                    return
            if attempt < 300:
                view.root.after(20, lambda: poll(attempt + 1))

        captured["clicked"] = False
        view.root.after(20, poll)

    def _pump_ui(self, view, predicate, timeout=10):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            view.root.update()
            if predicate():
                return True
            time.sleep(0.01)
        return False

    def test_first_enable_from_run_checkbox_shows_disclosure_and_cancel_never_starts(self):
        view = self.create_view(ai_enabled=False)
        view.ai_enable_var.set(True)
        captured = {}
        self._answer_real_disclosure_dialog(view, "取消", captured)

        with patch("apps.desktop.bidmonitor_desktop.gui.messagebox.showinfo"), \
                patch("apps.desktop.bidmonitor_desktop.gui.messagebox.showwarning"), \
                patch("apps.desktop.bidmonitor_desktop.gui.messagebox.showerror"):
            self._run_button(view).invoke()
            self._pump_ui(view, lambda: False, timeout=0.4)

        self.assertTrue(captured["clicked"], "首次勾选后启动未展示真实 AI 披露对话框")
        for expected in (
                "https://user-ai.example.test/v1/chat/completions", "完整标题",
                "正文前 800 字符", "仅保留无人机巡检服务；排除设备采购。", "费用"):
            self.assertIn(expected, captured["text"])
        self.assertIn("已取消启用", view.ai_status_var.get())
        self.assertFalse(self.application.load_config()["ai"]["enable"])
        self.assertFalse(view.ai_enable_var.get())
        self.assertEqual("idle", self.application.lifecycle_status()["state"])
        self.assertEqual([], self.ai.requests)
        self.assertEqual(0, self.application.query_history()[0])

    def test_first_enable_from_run_checkbox_after_confirmation_matches_enabled_snapshot(self):
        view = self.create_view(ai_enabled=False)
        view.ai_enable_var.set(True)
        captured = {}
        self._answer_real_disclosure_dialog(view, "确认并启用 AI", captured)

        with patch("apps.desktop.bidmonitor_desktop.gui.messagebox.showinfo"), \
                patch("apps.desktop.bidmonitor_desktop.gui.messagebox.showwarning"), \
                patch("apps.desktop.bidmonitor_desktop.gui.messagebox.showerror"):
            self._run_button(view).invoke()
            finished = self._pump_ui(
                view,
                lambda: (self.application.lifecycle_status()["state"] == "idle"
                         and self.application.query_history()[0] == 1),
                timeout=10,
            )

        self.assertTrue(captured["clicked"])
        self.assertIn("正文前 800 字符", captured["text"])
        self.assertTrue(finished, "确认首次启用后单次检索未完成")
        self.assertTrue(self.application.load_config()["ai"]["enable"])
        self.assertTrue(view.ai_enable_var.get())
        self.assertEqual(1, len(self.ai.requests))
        self.assertEqual("https://user-ai.example.test/v1/chat/completions",
                         self.ai.requests[0]["url"])
        self.assertEqual(1, self.application.query_history()[0])

    def test_unchecking_ai_before_monitor_start_uses_disabled_snapshot(self):
        view = self.create_view(ai_enabled=True)
        view.interval_var.set("60")
        view.ai_enable_var.set(False)

        with patch("apps.desktop.bidmonitor_desktop.gui.messagebox.showinfo"), \
                patch("apps.desktop.bidmonitor_desktop.gui.messagebox.showwarning"), \
                patch("apps.desktop.bidmonitor_desktop.gui.messagebox.showerror"):
            view.start_btn.invoke()
            running = self._pump_ui(
                view,
                lambda: self.application.lifecycle_status()["state"] == "monitoring",
                timeout=10,
            )
            self.assertTrue(running, "持续监控未在 Module 中进入轮间监控状态")
            self.assertFalse(self.application.load_config()["ai"]["enable"])
            self.assertEqual([], self.ai.requests)
            self.assertEqual(1, self.application.query_history()[0])

            view.stop_btn.invoke()
            stopped = self._pump_ui(
                view, lambda: self.application.lifecycle_status()["state"] == "idle",
                timeout=10)

        self.assertTrue(stopped)
        self.assertEqual([], self.ai.requests)

    def test_ordinary_save_preserves_persisted_ai_even_if_checkbox_is_unchecked(self):
        contact = {"name": "普通保存开关联系人", "enabled": False, "phone": ""}
        view = self.create_view(ai_enabled=True, contacts=[contact])
        # Simulate AI panel switch off/unloaded while an unrelated contact toggle saves.
        view.ai_enable_var.set(False)
        toggles = [
            widget for widget in self._walk_widgets(view.root)
            if widget.winfo_class() == "TCheckbutton"
            and contact["name"] in str(widget.cget("text"))
        ]
        self.assertEqual(1, len(toggles))

        with patch("apps.desktop.bidmonitor_desktop.gui.messagebox.showwarning"), \
                patch("apps.desktop.bidmonitor_desktop.gui.messagebox.showerror"):
            toggles[0].invoke()

        loaded = self.application.load_config()
        self.assertTrue(loaded["contacts"][0]["enabled"], "真实普通保存开关未写入")
        self.assertTrue(loaded["ai"]["enable"])
        self.assertEqual("仅保留无人机巡检服务；排除设备采购。", loaded["ai"]["prompt"])


if __name__ == "__main__":
    unittest.main()
