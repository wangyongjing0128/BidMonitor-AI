import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from apps.desktop.bidmonitor_desktop.desktop_tools import show_history


class DesktopHistoryToolsTest(unittest.TestCase):
    def test_pending_wal_rejection_is_shown_as_a_chinese_history_error(self):
        with patch("apps.desktop.bidmonitor_desktop.desktop_tools.tk.Toplevel") as window_class, \
                patch("apps.desktop.bidmonitor_desktop.desktop_tools.ttk.Frame"), \
                patch("apps.desktop.bidmonitor_desktop.desktop_tools.ttk.Label"), \
                patch("apps.desktop.bidmonitor_desktop.desktop_tools.ttk.Entry"), \
                patch("apps.desktop.bidmonitor_desktop.desktop_tools.ttk.Combobox"), \
                patch("apps.desktop.bidmonitor_desktop.desktop_tools.tk.StringVar"), \
                patch("apps.desktop.bidmonitor_desktop.desktop_tools.messagebox.showerror") as show_error:
            application = SimpleNamespace()
            application.history_sources = Mock(
                side_effect=RuntimeError("旧版数据库包含 WAL；请进入受控迁移流程"))
            gui = SimpleNamespace(root=object(), application=application)

            show_history(gui)

        window_class.return_value.destroy.assert_called_once_with()
        self.assertEqual("历史结果不可用", show_error.call_args.args[0])
        self.assertIn("WAL", show_error.call_args.args[1])
        self.assertIn("受控迁移", show_error.call_args.args[1])


if __name__ == "__main__":
    unittest.main()
