"""Real Tk coverage for the Issue #11 review page; business reads use the Module."""
import json
import logging
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from contextlib import closing
from types import SimpleNamespace
from unittest.mock import patch

import tkinter as tk
from tkinter import ttk

from apps.desktop.bidmonitor_desktop.application import DesktopApplication
from apps.desktop.bidmonitor_desktop.desktop_tools import show_history
from apps.desktop.tests.test_ai_review_states import (
    IsolatedCredentialStore, MutableClock, ReviewCrawler, ScriptedAIAdapter,
    ScriptedAIResponse, notice,
)


def widgets(root):
    yield root
    for child in root.winfo_children():
        yield from widgets(child)


class GuiAIReviewTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.home = Path(self.temporary.name)
        try:
            self.root = tk.Tk()
        except tk.TclError as error:
            self.temporary.cleanup()
            self.skipTest(f"Tk display unavailable: {error}")
        self.root.withdraw()
        self.bids = [
            notice(60, "无人机巡检 GUI 相关"),
            notice(61, "无人机设备 GUI 筛除"),
            notice(62, "无人机巡检 GUI 待复核"),
        ]
        self.ai = ScriptedAIAdapter([
            ScriptedAIResponse(True, "GUI 相关理由"),
            ScriptedAIResponse(False, "GUI 原筛除理由"),
            ScriptedAIResponse(None),
        ])
        self.clock = MutableClock()
        self.application = DesktopApplication(
            home=self.home,
            crawler_factory=lambda config: [ReviewCrawler(self.bids)],
            credential_store=IsolatedCredentialStore(),
            ai_adapter=self.ai,
            clock=self.clock,
        )
        config = {
            "keywords": "无人机", "enabled_sites": [], "use_selenium": False,
            "custom_sites": [{"name": ReviewCrawler.name, "url": ReviewCrawler.source_url}],
            "contacts": [], "email_enabled": False, "sms_enabled": False,
            "wechat_enabled": False, "voice_enabled": False,
            "ai": {
                "enable": True,
                "base_url": "https://user-ai.example.test/v1/chat/completions",
                "api_key": "gui-isolated-key", "model": "deterministic-model",
                "prompt": "保留巡检服务，排除设备采购。",
            },
        }
        self.application.save_config(config, ai_consent=True)
        self.application.run_once(self.application.snapshot())
        self.logs = []
        self.gui = SimpleNamespace(
            root=self.root, application=self.application, log=self.logs.append)

    def tearDown(self):
        self.application.close()
        self.root.destroy()
        self.temporary.cleanup()

    def button(self, dialog, text):
        return next(widget for widget in widgets(dialog)
                    if isinstance(widget, ttk.Button) and widget.cget("text") == text)

    def pump_until(self, predicate):
        deadline = time.monotonic() + 5
        while not predicate():
            if time.monotonic() > deadline:
                self.fail(f"Tk 操作超时；logs={self.logs}；states={self.application.ai_review_status()}")
            self.root.update()
            time.sleep(0.01)
        self.root.update()

    @staticmethod
    def select_url(tree, url):
        for item in tree.get_children():
            values = tree.item(item, "values")
            if url in [str(value) for value in values]:
                tree.selection_set(item)
                tree.focus(item)
                tree.event_generate("<<TreeviewSelect>>")
                return
        raise AssertionError(f"历史页没有公告 {url}")

    def test_history_distinguishes_states_and_buttons_use_the_main_interface(self):
        show_history(self.gui)
        self.root.update()
        dialog = next(widget for widget in self.root.winfo_children()
                      if isinstance(widget, tk.Toplevel))
        self.assertEqual("历史结果 · 查询与导出", dialog.title())
        tree = next(widget for widget in widgets(dialog) if isinstance(widget, ttk.Treeview))
        rows = [tree.item(item, "values") for item in tree.get_children()]
        visible = "\n".join("\t".join(map(str, row)) for row in rows)
        for expected in ("AI 相关公告", "已筛除公告", "待复核公告",
                         "GUI 相关理由", "GUI 原筛除理由", "AI返回格式无效"):
            self.assertIn(expected, visible)
        combos = [widget for widget in widgets(dialog) if isinstance(widget, ttk.Combobox)]
        ai_filter = next(widget for widget in combos
                         if "已筛除公告" in widget.cget("values"))
        ai_filter.set("已筛除公告")
        self.button(dialog, "查询 / 刷新").invoke()
        self.root.update()
        self.assertEqual(1, len(tree.get_children()))
        self.assertIn("已筛除公告", str(tree.item(tree.get_children()[0], "values")))
        ai_filter.set("全部 AI 状态")
        self.button(dialog, "查询 / 刷新").invoke()
        self.root.update()

        self.select_url(tree, self.bids[1].url)
        with patch("apps.desktop.bidmonitor_desktop.desktop_tools.messagebox.askyesno",
                   return_value=True):
            self.button(dialog, "纠正选中为 AI 相关").invoke()
        self.pump_until(lambda: self.application.query_history(
            ai_state="relevant")[0] == 2)
        corrected = [row for row in self.application.query_history()[1]
                     if row["url"] == self.bids[1].url][0]
        self.assertEqual("GUI 原筛除理由", corrected["ai_reason"])
        self.assertEqual("用户纠正为 AI 相关公告", corrected["ai_correction_reason"])
        self.pump_until(lambda: str(self.button(
            dialog, "立即重试待复核").cget("state")) == "normal")

        self.ai.outcomes.append(ScriptedAIResponse(True, "GUI 重试后相关"))
        self.select_url(tree, self.bids[2].url)
        retry_button = self.button(dialog, "立即重试待复核")
        self.assertEqual("normal", str(retry_button.cget("state")))
        retry_button.invoke()
        self.pump_until(lambda: self.application.query_history(
            ai_state="relevant")[0] == 3)
        self.assertEqual(0, self.application.query_history(ai_state="pending")[0])
        self.assertEqual(3, self.application.query_history()[0])
        self.pump_until(lambda: any("待复核复核完成" in line for line in self.logs))
        self.assertTrue(any("纠正" in line for line in self.logs))
        self.assertTrue(any("复核" in line for line in self.logs))


class GuiAIReviewMigrationTest(unittest.TestCase):
    def test_startup_and_data_menu_share_the_backed_up_module_migration(self):
        from apps.desktop.bidmonitor_desktop.gui import MonitorGUI
        from apps.desktop.tests.test_lifecycle import FakeAutoStart

        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            database = home / "legacy.db"
            pending = notice(70, "GUI 旧待复核")
            with closing(sqlite3.connect(database)) as connection, connection:
                connection.execute("""
                    CREATE TABLE bids (
                        id INTEGER PRIMARY KEY AUTOINCREMENT, unique_id TEXT UNIQUE NOT NULL,
                        title TEXT NOT NULL, url TEXT NOT NULL, publish_date TEXT,
                        source TEXT, content TEXT, purchaser TEXT,
                        notified INTEGER DEFAULT 0, created_at TEXT DEFAULT CURRENT_TIMESTAMP
                    )
                """)
                connection.execute(
                    "CREATE TABLE ai_pending (unique_id TEXT PRIMARY KEY, bid_json TEXT NOT NULL, reason TEXT NOT NULL, updated_at TEXT)"
                )
                connection.execute(
                    "INSERT INTO ai_pending VALUES (?, ?, ?, ?)",
                    (pending.unique_id, json.dumps(pending.__dict__, ensure_ascii=False),
                     "GUI 旧超时原因", "2026-12-29T09:00:00+00:00"),
                )
            application = DesktopApplication(
                home=home, database_file=database,
                credential_store=IsolatedCredentialStore(), autostart_adapter=FakeAutoStart())
            view = None
            try:
                with patch("apps.desktop.bidmonitor_desktop.gui.messagebox.askyesno",
                           return_value=True) as confirm, \
                        patch("apps.desktop.bidmonitor_desktop.gui.messagebox.showinfo"), \
                        patch("apps.desktop.bidmonitor_desktop.gui.messagebox.showerror") as error:
                    view = MonitorGUI(application=application)
                self.assertEqual(1, confirm.call_count)
                self.assertIn("无法恢复", confirm.call_args.args[1])
                self.assertFalse(error.called)
                self.assertEqual(1, application.query_history(ai_state="pending")[0])
                index = view.menubar.index("数据管理")
                menu = view.menubar.nametowidget(view.menubar.entrycget(index, "menu"))
                self.assertIsNotNone(menu.index("迁移 AI 三态记录"))
            finally:
                if view is not None:
                    view.root.destroy()
                application.close()
                for handler in logging.getLogger().handlers[:]:
                    logging.getLogger().removeHandler(handler)
                    handler.close()


if __name__ == "__main__":
    unittest.main()
