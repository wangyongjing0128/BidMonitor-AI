import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from apps.desktop.bidmonitor_desktop.application import DesktopApplication
from apps.desktop.bidmonitor_desktop.main import main
from apps.desktop.tests.test_application import StaticCrawler


class DesktopCliTest(unittest.TestCase):
    def test_source_single_crawl_and_history_share_the_application_interface(self):
        with tempfile.TemporaryDirectory() as directory:
            application = DesktopApplication(
                home=Path(directory),
                crawler_factory=lambda config: [StaticCrawler()],
            )
            application.save_config({
                "keywords": "无人机",
                "exclude": "",
                "must_contain": "",
                "enabled_sites": [],
                "custom_sites": [],
                "use_selenium": False,
                "contacts": [],
                "email_enabled": False,
                "sms_enabled": False,
                "wechat_enabled": False,
                "voice_enabled": False,
                "ai": {"enable": False},
            })
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    register_status = main([
                        "--add-source", "确定性公开来源", "https://example.test/notices",
                    ], application=application)
                    crawl_status = main(["--crawl-once"], application=application)
                    output = io.StringIO()
                    with contextlib.redirect_stdout(output):
                        history_status = main(["--history"], application=application)

                self.assertEqual(0, register_status)
                self.assertEqual(0, crawl_status)
                self.assertEqual(0, history_status)
                self.assertIn("无人机巡检服务采购公告", output.getvalue())
            finally:
                application.close()


if __name__ == "__main__":
    unittest.main()
