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


if __name__ == "__main__":
    unittest.main()
