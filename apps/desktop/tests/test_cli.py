import contextlib
import io
import tempfile
import unittest
from unittest import mock
from pathlib import Path

from apps.desktop.bidmonitor_desktop.application import DesktopApplication
from apps.desktop.bidmonitor_desktop.main import main
from apps.desktop.tests.test_application import StaticCrawler


class DesktopCliTest(unittest.TestCase):
    def test_empty_sources_show_the_module_actionable_error_and_status(self):
        with tempfile.TemporaryDirectory() as directory:
            application = DesktopApplication(
                home=Path(directory),
                crawler_factory=lambda config: [StaticCrawler()],
            )
            application.save_config({
                "keywords": "无人机", "enabled_sites": [], "custom_sites": [],
                "use_selenium": False, "ai": {"enable": False},
            })
            output = io.StringIO()
            errors = io.StringIO()
            with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
                status = main(["--crawl-once"], application=application)

            self.assertEqual(2, status)
            self.assertIn("已登记来源 0 个", output.getvalue())
            self.assertIn("已验证来源 0 个", output.getvalue())
            self.assertIn("没有有效的采集来源", errors.getvalue())
            self.assertIn("网站源管理", errors.getvalue())
            self.assertIn("添加并保存自定义网站，或启用内置网站", errors.getvalue())

    def test_scheduler_does_not_start_with_empty_sources(self):
        with tempfile.TemporaryDirectory() as directory:
            application = DesktopApplication(
                home=Path(directory),
                crawler_factory=lambda config: [StaticCrawler()],
            )
            application.save_config({
                "keywords": "无人机", "enabled_sites": [], "custom_sites": [],
                "use_selenium": False, "ai": {"enable": False},
            })
            output = io.StringIO()
            errors = io.StringIO()
            with mock.patch("apps.desktop.bidmonitor_desktop.main.Scheduler") as scheduler:
                with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
                    status = main([], application=application)

            self.assertEqual(2, status)
            scheduler.assert_not_called()
            self.assertIn("已登记来源 0 个", output.getvalue())
            self.assertIn("没有有效的采集来源", errors.getvalue())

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
