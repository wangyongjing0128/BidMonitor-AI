import contextlib
import io
import os
import tempfile
import unittest
from unittest.mock import patch

from apps.desktop.bidmonitor_desktop.launcher import main


class DesktopLauncherTest(unittest.TestCase):
    def test_packaged_entry_dispatches_history_to_the_real_cli(self):
        with tempfile.TemporaryDirectory() as directory:
            output = io.StringIO()
            with patch.dict(os.environ, {"BIDMONITOR_DESKTOP_HOME": directory}):
                with contextlib.redirect_stdout(output):
                    status = main(["--history"])

            self.assertEqual(0, status)
            self.assertIn("历史结果共 0 条", output.getvalue())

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


    def test_cli_reconfigures_ascii_like_streams_before_real_dispatch(self):
        events = []
        configurations = []

        class AsciiLikeStream(io.StringIO):
            def __init__(self, name):
                super().__init__()
                self.name = name
                self._encoding = "ascii"
                self._errors = "strict"

            @property
            def encoding(self):
                return self._encoding

            @property
            def errors(self):
                return self._errors

            def reconfigure(self, **kwargs):
                self._encoding = kwargs["encoding"]
                self._errors = kwargs["errors"]
                configurations.append((self.name, kwargs.copy()))
                events.append((self.name, "configure", self._encoding))

            def write(self, content):
                events.append((self.name, "write", self._encoding))
                return super().write(content)

        stdout = AsciiLikeStream("stdout")
        stderr = AsciiLikeStream("stderr")
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {"BIDMONITOR_DESKTOP_HOME": directory}):
                with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                    status = main(["--history"])

        self.assertEqual(0, status)
        self.assertIn("历史结果共 0 条", stdout.getvalue())
        self.assertEqual([
            ("stdout", "configure", "utf-8"),
            ("stderr", "configure", "utf-8"),
        ], events[:2])
        self.assertIn(("stdout", "write", "utf-8"), events)
        self.assertTrue(all(
            event[2] == "utf-8" for event in events if event[1] == "write"))
        self.assertEqual([
            {"encoding": "utf-8", "errors": "strict"},
            {"encoding": "utf-8", "errors": "strict"},
        ], [configuration for _, configuration in configurations])


if __name__ == "__main__":
    unittest.main()
