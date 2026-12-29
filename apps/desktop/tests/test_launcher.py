import contextlib
import io
import os
import tempfile
import unittest
from unittest.mock import patch

from apps.desktop.bidmonitor_desktop.launcher import main


class DesktopLauncherTest(unittest.TestCase):
    def test_path_configuration_failure_is_reported_in_chinese(self):
        errors = io.StringIO()
        with patch.dict(
                os.environ, {"BIDMONITOR_DESKTOP_MODE": "installed"}, clear=True), \
                patch("tkinter.Tk") as root_class, \
                patch("tkinter.messagebox.showerror") as show_error, \
                contextlib.redirect_stderr(errors):
            status = main()

        self.assertEqual(1, status)
        self.assertIn("桌面版启动失败", errors.getvalue())
        self.assertIn("LOCALAPPDATA", errors.getvalue())
        self.assertNotIn("Traceback", errors.getvalue())
        root_class.return_value.withdraw.assert_called_once_with()
        root_class.return_value.destroy.assert_called_once_with()
        self.assertEqual("桌面版启动失败", show_error.call_args.args[0])
        self.assertIn("LOCALAPPDATA", show_error.call_args.args[1])


    def test_mainloop_error_is_not_mislabeled_as_a_startup_error(self):
        with tempfile.TemporaryDirectory() as directory, \
                patch.dict(
                    os.environ, {"BIDMONITOR_DESKTOP_HOME": directory}, clear=True), \
                patch("apps.desktop.bidmonitor_desktop.gui.MonitorGUI") as monitor_gui, \
                patch("tkinter.Tk") as root_class, \
                patch("tkinter.messagebox.showerror") as show_error:
            monitor_gui.return_value.run.side_effect = RuntimeError("运行期故障")
            with self.assertRaisesRegex(RuntimeError, "运行期故障"):
                main()

        root_class.assert_not_called()
        show_error.assert_not_called()


if __name__ == "__main__":
    unittest.main()
