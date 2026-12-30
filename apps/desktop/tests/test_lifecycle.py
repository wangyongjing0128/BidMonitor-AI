import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from pathlib import Path

import yaml

TEST_TIMEOUT_SECONDS = 10

from apps.desktop.bidmonitor_desktop.application import DesktopApplication
from apps.desktop.bidmonitor_desktop.storage.storage import BidInfo


class BlockingCrawler:
    name = "可停止来源"
    last_status = "ok"
    last_error = ""

    def __init__(self, start_delay=0):
        self.started = threading.Event()
        self.start_delay = start_delay

    def crawl(self, stop_event=None):
        if self.start_delay:
            time.sleep(self.start_delay)
        self.started.set()
        stop_event.wait(TEST_TIMEOUT_SECONDS)
        return []


class ImmediateCrawler(BlockingCrawler):
    def crawl(self, stop_event=None):
        self.started.set()
        return []


class FakeTray:
    def __init__(self, error=None, result=True):
        self.error = error
        self.result = result
        self.starts = 0
        self.stops = 0

    def start(self):
        self.starts += 1
        if self.error:
            raise self.error
        return self.result

    def stop(self):
        self.stops += 1


class FakeAutoStart:
    def __init__(self):
        self.value = None
        self.writes = []

    def read(self):
        return self.value

    def set_enabled(self, enabled):
        self.writes.append(enabled)
        self.value = f'"BidMonitor-{enabled}"' if enabled else None

    def restore(self, value):
        self.value = value


class FailingAutoStart(FakeAutoStart):
    def set_enabled(self, enabled):
        self.writes.append(enabled)
        self.value = '"BidMonitor-partial"' if enabled else None
        raise RuntimeError("确定性 Windows 写入失败")


class ReadFlakyAutoStart(FakeAutoStart):
    def __init__(self):
        super().__init__()
        self.reads = 0

    def read(self):
        self.reads += 1
        if self.reads == 2:
            raise RuntimeError("确定性第二次读取失败")
        return self.value


class DesktopLifecycleTest(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.home = Path(self.temporary_directory.name)
        self.applications = []
        self.workers = []

    def tearDown(self):
        # Stop every owned Module before joining any worker. Never remove SQLite while
        # a failing test's background thread can still hold or reopen its handles.
        cleanup_errors = []
        for application in self.applications:
            for operation in (application.stop, application.close):
                try:
                    operation()
                except Exception as error:
                    cleanup_errors.append(error)
        workers = list(self.workers)
        for application in self.applications:
            monitor = application._monitor_thread
            if monitor is not None:
                workers.append(monitor)
        # DesktopApplication does not expose its single-run thread; its stable dedicated
        # name lets this sequential unittest class reclaim only application-owned workers.
        for worker in threading.enumerate():
            if worker.name in ("BidMonitorSingleRun", "BidMonitorMonitoring"):
                workers.append(worker)
        seen = set()
        for worker in workers:
            if worker is threading.current_thread() or worker in seen:
                continue
            # Thread identifiers can be reused after a worker exits; object identity cannot.
            seen.add(worker)
            worker.join(TEST_TIMEOUT_SECONDS)
            self.assertFalse(
                worker.is_alive(),
                f"后台线程 {worker.name} 在 {TEST_TIMEOUT_SECONDS} 秒内未停止；保留现场，不清理其数据库",
            )
        if cleanup_errors:
            raise AssertionError("生命周期测试应用清理失败") from cleanup_errors[0]
        self.temporary_directory.cleanup()

    def start_blocking_run(self, application, crawler, save=True):
        if save:
            application.save_config({
                "keywords": "无人机",
                "enabled_sites": [],
                "custom_sites": [{"name": crawler.name, "url": "https://example.test/notices"}],
                "use_selenium": False,
                "ai": {"enable": False},
            })
        outcome = {}
        worker = threading.Thread(
            target=lambda: outcome.setdefault(
                "result", application.run_once(application.snapshot())),
            daemon=True,
        )
        self.workers.append(worker)
        worker.start()
        self.assertTrue(
            crawler.started.wait(TEST_TIMEOUT_SECONDS),
            f"crawler 未在 {TEST_TIMEOUT_SECONDS} 秒有界超时内启动",
        )
        return worker, outcome

    def application(self, **kwargs):
        kwargs.setdefault("home", self.home)
        application = DesktopApplication(**kwargs)
        self.applications.append(application)
        return application

    def test_idle_close_exits_without_creating_a_close_preference(self):
        application = self.application()

        result = application.request_close()

        self.assertEqual("exit", result["action"])
        self.assertEqual("idle", application.lifecycle_status()["state"])
        self.assertFalse(application.config_file.exists())

    def test_active_close_asks_then_stop_choice_interrupts_through_module(self):
        crawler = BlockingCrawler()
        application = self.application(crawler_factory=lambda config: [crawler])
        worker, outcome = self.start_blocking_run(application, crawler)

        self.assertEqual("ask", application.request_close()["action"])
        result = application.request_close("exit")
        worker.join(TEST_TIMEOUT_SECONDS)

        self.assertEqual("exit", result["action"])
        self.assertFalse(worker.is_alive())
        self.assertTrue(outcome["result"]["stopped"])
        self.assertEqual("idle", application.lifecycle_status()["state"])

    def test_delayed_crawler_start_uses_bounded_timeout_and_stops_cleanly(self):
        crawler = BlockingCrawler(start_delay=1.25)
        application = self.application(crawler_factory=lambda config: [crawler])

        worker, outcome = self.start_blocking_run(application, crawler)
        result = application.request_close("exit")
        worker.join(TEST_TIMEOUT_SECONDS)

        self.assertEqual("exit", result["action"])
        self.assertFalse(worker.is_alive())
        self.assertTrue(outcome["result"]["stopped"])


    def test_active_close_can_enter_a_started_tray_without_stopping(self):
        crawler = BlockingCrawler()
        tray = FakeTray()
        application = self.application(crawler_factory=lambda config: [crawler])
        worker, outcome = self.start_blocking_run(application, crawler)

        result = application.request_close("tray", tray_adapter=tray)

        self.assertEqual("background", result["action"])
        self.assertEqual(1, tray.starts)
        self.assertEqual("running", application.lifecycle_status()["state"])
        self.assertFalse(outcome)
        application.request_close("exit")
        worker.join(TEST_TIMEOUT_SECONDS)
        self.assertFalse(worker.is_alive())

    def test_unavailable_tray_keeps_the_active_run_visible_without_fake_background(self):
        crawler = BlockingCrawler()
        tray = FakeTray(error=RuntimeError("确定性托盘失败"))
        application = self.application(crawler_factory=lambda config: [crawler])
        worker, outcome = self.start_blocking_run(application, crawler)

        result = application.request_close("tray", tray_adapter=tray)

        self.assertEqual("error", result["action"])
        self.assertEqual("TRAY_UNAVAILABLE", result["error_code"])
        self.assertIn("窗口仍保持打开", result["message"])
        self.assertNotIn("后台", result.get("state", ""))
        self.assertEqual("running", application.lifecycle_status()["state"])
        self.assertFalse(outcome)
        application.request_close("exit")
        worker.join(TEST_TIMEOUT_SECONDS)
        self.assertFalse(worker.is_alive())

    def test_remembered_stop_choice_is_reused_after_restart(self):
        first_crawler = BlockingCrawler()
        application = self.application(crawler_factory=lambda config: [first_crawler])
        worker, _ = self.start_blocking_run(application, first_crawler)
        result = application.request_close("exit", remember=True)
        worker.join(TEST_TIMEOUT_SECONDS)
        self.assertEqual("exit", result["action"])

        second_crawler = BlockingCrawler()
        restarted = self.application(crawler_factory=lambda config: [second_crawler])
        second_worker, second_outcome = self.start_blocking_run(restarted, second_crawler, save=False)
        remembered = restarted.lifecycle_status()
        second_result = restarted.request_close()
        second_worker.join(TEST_TIMEOUT_SECONDS)

        self.assertTrue(remembered["close_action_remembered"])
        self.assertEqual("exit", remembered["close_action"])
        self.assertEqual("exit", second_result["action"])
        self.assertFalse(second_worker.is_alive())
        self.assertTrue(second_outcome["result"]["stopped"])

    def test_remembered_tray_choice_is_reused_only_after_tray_starts(self):
        tray = FakeTray()
        first_crawler = BlockingCrawler()
        application = self.application(crawler_factory=lambda config: [first_crawler])
        worker, _ = self.start_blocking_run(application, first_crawler)
        result = application.request_close("tray", remember=True, tray_adapter=tray)
        self.assertEqual("background", result["action"])
        application.request_close("exit")
        worker.join(TEST_TIMEOUT_SECONDS)

        second_crawler = BlockingCrawler()
        restarted = self.application(crawler_factory=lambda config: [second_crawler])
        second_worker, _ = self.start_blocking_run(restarted, second_crawler, save=False)
        second_result = restarted.request_close(tray_adapter=tray)

        self.assertTrue(result["remembered"])
        self.assertEqual("background", second_result["action"])
        self.assertEqual(2, tray.starts)
        self.assertEqual("running", restarted.lifecycle_status()["state"])
        restarted.request_close("exit")
        second_worker.join(TEST_TIMEOUT_SECONDS)
        self.assertFalse(second_worker.is_alive())

    def test_continuous_monitor_remains_busy_between_runs_and_stops(self):
        crawler = ImmediateCrawler()
        application = self.application(crawler_factory=lambda config: [crawler])
        application.save_config({
            "keywords": "无人机", "interval": 60,
            "enabled_sites": [],
            "custom_sites": [{"name": crawler.name, "url": "https://example.test/notices"}],
            "use_selenium": False, "ai": {"enable": False},
        })
        first_result = threading.Event()
        stopped = threading.Event()

        application.start_monitoring(
            application.snapshot(),
            result_callback=lambda result: first_result.set(),
            finished_callback=stopped.set,
        )

        self.assertTrue(first_result.wait(TEST_TIMEOUT_SECONDS))
        self.assertEqual("monitoring", application.lifecycle_status()["state"])
        self.assertEqual("exit", application.request_close("exit")["action"])
        self.assertTrue(stopped.wait(TEST_TIMEOUT_SECONDS))
        self.assertEqual("idle", application.lifecycle_status()["state"])

    def test_autostart_defaults_off_and_only_explicit_user_action_changes_state(self):
        adapter = FakeAutoStart()
        application = self.application(autostart_adapter=adapter)

        initial = application.autostart_status()
        refused = application.set_autostart(True)

        self.assertFalse(initial["enabled"])
        self.assertEqual([], adapter.writes)
        self.assertFalse(refused["ok"])
        self.assertEqual("USER_ACTION_REQUIRED", refused["error_code"])
        self.assertEqual([], adapter.writes)

        enabled = application.set_autostart(True, user_initiated=True)
        restarted = self.application(autostart_adapter=adapter)
        disabled = restarted.set_autostart(False, user_initiated=True)

        self.assertTrue(enabled["ok"])
        self.assertEqual([True, False], adapter.writes)
        self.assertIsNone(adapter.value)
        self.assertTrue(disabled["ok"])
        self.assertFalse(disabled["enabled"])

    def test_autostart_enable_and_disable_failures_restore_the_actual_value(self):
        for before, requested in ((None, True), ('"BidMonitor-old"', False)):
            with self.subTest(before=before, requested=requested):
                adapter = FailingAutoStart()
                adapter.value = before
                application = self.application(autostart_adapter=adapter)

                result = application.set_autostart(requested, user_initiated=True)

                self.assertFalse(result["ok"])
                self.assertEqual("AUTOSTART_UPDATE_FAILED", result["error_code"])
                self.assertTrue(result["rolled_back"])
                self.assertEqual(before, adapter.value)
                self.assertEqual(before is not None, result["enabled"])
                self.assertIn("已恢复操作前", result["message"])
                self.assertEqual(before is not None,
                                 application.autostart_status()["enabled"])

    def test_user_can_forget_a_close_choice_without_losing_other_settings(self):
        application = self.application()
        application.save_config({
            "keywords": "无人机", "close_action": "tray",
            "remember_close_action": True,
        })

        result = application.clear_close_preference()
        status = application.lifecycle_status()

        self.assertTrue(result["ok"])
        self.assertFalse(status["close_action_remembered"])
        self.assertIsNone(status["close_action"])
        self.assertEqual({
            "keywords": "无人机", "close_action": None,
            "remember_close_action": False,
        }, application.load_config())

    def test_continuous_close_stop_interrupts_an_active_adapter(self):
        crawler = BlockingCrawler()
        application = self.application(crawler_factory=lambda config: [crawler])
        application.save_config({
            "keywords": "无人机", "interval": 60,
            "enabled_sites": [],
            "custom_sites": [{"name": crawler.name, "url": "https://example.test/notices"}],
            "use_selenium": False, "ai": {"enable": False},
        })
        stopped = threading.Event()
        results = []
        application.start_monitoring(
            application.snapshot(), result_callback=results.append,
            finished_callback=stopped.set,
        )
        self.assertTrue(crawler.started.wait(TEST_TIMEOUT_SECONDS))

        result = application.request_close("exit")

        self.assertEqual("exit", result["action"])
        self.assertTrue(stopped.wait(TEST_TIMEOUT_SECONDS))
        self.assertTrue(results[0]["stopped"])
        self.assertEqual("idle", application.lifecycle_status()["state"])

    def test_saved_autostart_flag_does_not_override_or_write_actual_state(self):
        adapter = FakeAutoStart()
        application = self.application(autostart_adapter=adapter)
        application.save_config({"auto_start": True})

        status = application.autostart_status()

        self.assertFalse(status["enabled"])
        self.assertEqual([], adapter.writes)
        self.assertTrue(application.load_config()["auto_start"])

    def test_windows_probe_never_cleans_a_value_without_confirmed_absent_precondition(self):
        from apps.desktop.tests.windows_lifecycle_smoke import cleanup_probe_autostart

        adapter = FakeAutoStart()
        adapter.value = '"runner-existing-BidMonitor"'

        result = cleanup_probe_autostart(adapter, confirmed_absent=False)

        self.assertEqual("skipped_precondition_not_met", result)
        self.assertEqual('"runner-existing-BidMonitor"', adapter.value)
        self.assertEqual([], adapter.writes)


    def test_corrupt_close_preference_cannot_trap_idle_or_active_windows(self):
        application = self.application()
        application.config_file.parent.mkdir(parents=True, exist_ok=True)
        application.config_file.write_text("{broken", encoding="utf-8")

        idle_result = application.request_close()

        self.assertEqual("exit", idle_result["action"])
        crawler = BlockingCrawler()
        # #7 禁止保存覆盖损坏配置；用独立目录布置活动中场景，不绕过该保护。
        application = self.application(
            home=self.home / "active", crawler_factory=lambda config: [crawler])
        worker, _ = self.start_blocking_run(application, crawler)
        application.config_file.write_text("{broken-again", encoding="utf-8")

        active_result = application.request_close()
        exit_result = application.request_close("exit")
        worker.join(TEST_TIMEOUT_SECONDS)

        self.assertEqual("ask", active_result["action"])
        self.assertEqual("exit", exit_result["action"])
        self.assertFalse(worker.is_alive())

    def test_corrupt_yaml_close_diagnostic_redacts_authentication_material(self):
        secret = "ci-close-yaml-secret-not-a-real-credential"
        config_file = self.home / "config" / "config.yaml"
        config_file.parent.mkdir(parents=True)
        # The unterminated quote makes PyYAML include this source line in its error.
        config_file.write_text(f'ai:\n  api_key: "{secret}\n', encoding="utf-8")
        application = self.application(home=self.home, config_file=config_file)

        with patch(
                "apps.desktop.bidmonitor_desktop.application.yaml.safe_load",
                side_effect=yaml.YAMLError(f'api_key: "{secret}"')):
            status = application.lifecycle_status()
            close_result = application.request_close()

        self.assertTrue(status["close_preference_error"])
        self.assertNotIn(secret, status["close_preference_error"])
        self.assertIn("已遮蔽", status["close_preference_error"])
        self.assertEqual("exit", close_result["action"])

    def test_tray_start_must_return_true_instead_of_none(self):
        crawler = BlockingCrawler()
        tray = FakeTray(result=None)
        application = self.application(crawler_factory=lambda config: [crawler])
        worker, _ = self.start_blocking_run(application, crawler)

        result = application.request_close("tray", tray_adapter=tray)

        self.assertEqual("error", result["action"])
        self.assertEqual("TRAY_UNAVAILABLE", result["error_code"])
        self.assertTrue(application.lifecycle_status()["busy"])
        application.request_close("exit")
        worker.join(TEST_TIMEOUT_SECONDS)

    def test_idle_race_after_dialog_still_remembers_the_explicit_choice(self):
        application = self.application()
        application.save_config({"keywords": "无人机"})

        result = application.request_close("tray", remember=True)
        status = application.lifecycle_status()

        self.assertEqual("exit", result["action"])
        self.assertTrue(result["remembered"])
        self.assertTrue(status["close_action_remembered"])
        self.assertEqual("tray", status["close_action"])

    def test_autostart_read_failure_during_update_is_rolled_back_not_raised(self):
        adapter = ReadFlakyAutoStart()
        application = self.application(autostart_adapter=adapter)

        result = application.set_autostart(True, user_initiated=True)

        self.assertFalse(result["ok"])
        self.assertTrue(result["rolled_back"])
        self.assertFalse(result["enabled"])
        self.assertIsNone(adapter.value)
        self.assertIn("已恢复操作前", result["message"])


    def test_single_run_is_registered_before_its_worker_can_enter_the_adapter(self):
        crawler = BlockingCrawler()
        application = self.application(crawler_factory=lambda config: [crawler])
        application.save_config({
            "keywords": "无人机", "enabled_sites": [],
            "custom_sites": [{"name": crawler.name, "url": "https://example.test/single"}],
            "use_selenium": False, "ai": {"enable": False},
        })
        results = []
        finished = threading.Event()

        application.start_single_run(
            application.snapshot(), result_callback=results.append,
            finished_callback=finished.set,
        )
        immediate_status = application.lifecycle_status()
        close_result = application.request_close()
        exit_result = application.request_close("exit")

        self.assertTrue(immediate_status["busy"])
        self.assertEqual("running", immediate_status["state"])
        self.assertEqual("ask", close_result["action"])
        self.assertEqual("exit", exit_result["action"])
        self.assertTrue(finished.wait(TEST_TIMEOUT_SECONDS))
        self.assertTrue(results[0]["stopped"])
        self.assertEqual("idle", application.lifecycle_status()["state"])


    def test_continuous_adapter_exception_finishes_with_visible_error_and_idle_state(self):
        application = self.application(
            crawler_factory=lambda config: (_ for _ in ()).throw(RuntimeError("确定性循环异常")))
        application.save_config({
            "keywords": "无人机", "interval": 60, "enabled_sites": [],
            "custom_sites": [{"name": "异常来源", "url": "https://example.test/error"}],
            "use_selenium": False, "ai": {"enable": False},
        })
        results = []
        finished = threading.Event()

        application.start_monitoring(
            application.snapshot(), result_callback=results.append,
            finished_callback=finished.set,
        )

        self.assertTrue(finished.wait(TEST_TIMEOUT_SECONDS))
        self.assertEqual("MONITOR_RUNTIME_ERROR", results[0]["error_code"])
        self.assertIn("确定性循环异常", results[0]["source_error"])
        self.assertEqual("idle", application.lifecycle_status()["state"])


    def test_legacy_tray_setting_is_preserved_as_monitoring_close_choice(self):
        application = self.application()
        for legacy_value, expected in ((True, "tray"), (False, "exit")):
            with self.subTest(legacy_value=legacy_value):
                application.save_config({"minimize_to_tray": legacy_value, "keywords": "无人机"})

                status = application.lifecycle_status()

                self.assertTrue(status["close_action_remembered"])
                self.assertEqual(expected, status["close_action"])


    def test_autostart_read_error_is_not_mislabeled_as_missing_user_consent(self):
        class BrokenReadAutoStart(FakeAutoStart):
            def read(self):
                raise RuntimeError("确定性读取拒绝")

        adapter = BrokenReadAutoStart()
        application = self.application(autostart_adapter=adapter)

        result = application.set_autostart(True)

        self.assertFalse(result["ok"])
        self.assertEqual("AUTOSTART_READ_FAILED", result["error_code"])
        self.assertIn("确定性读取拒绝", result["message"])
        self.assertEqual([], adapter.writes)


    def test_lifecycle_preference_read_does_not_resolve_credential_references(self):
        class RejectingCredentialStore:
            def __init__(self):
                self.reads = 0

            def read(self, secret_id):
                self.reads += 1
                raise AssertionError("生命周期查询不得读取凭据存储")

        store = RejectingCredentialStore()
        application = self.application(credential_store=store)
        application.config_file.parent.mkdir(parents=True, exist_ok=True)
        application.config_file.write_text(
            '{"_credential_refs": ["dummy.ref"], "close_action": "exit", '
            '"remember_close_action": true}', encoding="utf-8")

        status = application.lifecycle_status()

        self.assertEqual("exit", status["close_action"])
        self.assertTrue(status["close_action_remembered"])
        self.assertEqual(0, store.reads)

    def test_tray_intentional_stop_is_distinct_from_unexpected_backend_loss(self):
        from apps.desktop.bidmonitor_desktop.utils.system import SystemTray

        tray = SystemTray()
        self.assertFalse(tray.stopping)

        tray.stop()

        self.assertTrue(tray.stopping)
        self.assertFalse(tray.running)


if __name__ == "__main__":
    unittest.main()
