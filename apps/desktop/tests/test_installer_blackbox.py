import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "packaging" / "check_installer.py"


from apps.desktop.packaging import check_installer


@unittest.skipIf(os.name == "nt", "Windows 只运行真实安装器/应用黑盒，不执行非 Windows 守卫夹具")
class InstallerBlackboxCommandTest(unittest.TestCase):
    def test_public_blackbox_command_never_substitutes_python_on_non_windows(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            evidence = root / "evidence"
            completed = subprocess.run(
                [
                    sys.executable, "-P", str(SCRIPT),
                    "--installer", root / "not-an-installer.exe",
                    "--evidence-dir", evidence,
                ], capture_output=True, text=True, encoding="utf-8", timeout=20,
            )

            self.assertNotEqual(0, completed.returncode)
            self.assertIn("真实 Windows", completed.stderr)
            result = json.loads((evidence / "installer-blackbox.json").read_text(encoding="utf-8"))
            self.assertEqual("not_run_non_windows", result["windows_acceptance"])
            self.assertEqual("not_passed", result["full_issue_14_acceptance"])
            self.assertEqual([], result["processes"])
            self.assertFalse(result["real_native_installer_and_application"])
            self.assertFalse(result["python_simulated_installer_or_application"])


class InstallerUninstallOrchestrationTest(unittest.TestCase):
    """Recorded-trace orchestration only; never counted as native installer acceptance."""

    def test_uninstall_settlement_waits_for_registry_and_old_native_files_to_disappear(self):
        with tempfile.TemporaryDirectory() as directory:
            program = Path(directory) / "program"
            program.mkdir()
            executable = program / "BidMonitorDesktop.exe"
            old_uninstaller = program / "unins000.exe"
            old_database = program / "unins000.dat"
            for path in (executable, old_uninstaller, old_database):
                path.write_bytes(b"native-trace-state-fixture")
            calls = []

            def registration_exists():
                calls.append(1)
                if len(calls) == 1:
                    return True
                for path in (executable, old_uninstaller, old_database):
                    path.unlink(missing_ok=True)
                return False

            with patch.object(check_installer.time, "sleep", return_value=None):
                result = check_installer.wait_for_uninstall_to_settle(
                    program, timeout=5, stable_polls=2, poll_interval=0,
                    registration_exists=registration_exists,
                )

            self.assertEqual(3, len(calls))
            self.assertTrue(result["registry_absent"])
            self.assertEqual([], result["remaining_program_artifacts"])

    def test_reinstall_trace_uses_new_registered_unins001_instead_of_stale_unins000(self):
        with tempfile.TemporaryDirectory() as directory:
            program = Path(directory) / "program"
            program.mkdir()
            current = program / "unins001.exe"
            current.write_bytes(b"recorded native reinstall trace fixture")
            registration = {
                "install_location": str(program),
                "display_version": "1.8.0-dev",
                "uninstall_string": f'"{current}"',
            }

            with patch.object(
                    check_installer, "read_uninstall_registration", return_value=registration), \
                    patch.object(check_installer.time, "sleep", return_value=None):
                resolved, observed = check_installer.wait_for_installed_uninstaller(
                    program, timeout=5, stable_polls=2, poll_interval=0)

            self.assertEqual(current.resolve(), resolved)
            self.assertEqual("unins001.exe", observed["uninstaller_name"])
            self.assertFalse((program / "unins000.exe").exists())
            self.assertGreater(observed["size_bytes"], 0)

    def test_native_sequence_settles_reinstalls_rebinds_and_retains_wrong_confirmation(self):
        source = Path(check_installer.__file__).read_text(encoding="utf-8")
        default = source.index('"uninstaller-default-retain"')
        settled = source.index("retain_settlement = wait_for_uninstall_to_settle")
        reinstall = source.index('"installer-reinstall"')
        rebound = source.index("uninstaller, reinstall_uninstaller = wait_for_installed_uninstaller")
        wrong = source.index('"uninstaller-wrong-delete-confirmation"')
        wrong_stable = source.index("wrong_uninstaller, wrong_stability = wait_for_installed_uninstaller")
        wrong_release = source.index("wrong_handle_release = wait_for_uninstall_handles_released")
        explicit = source.index('"uninstaller-explicit-delete"')
        deleted = source.index("delete_settlement = wait_for_uninstall_to_settle")

        self.assertLess(default, settled)
        self.assertLess(settled, reinstall)
        self.assertLess(reinstall, rebound)
        self.assertLess(rebound, wrong)
        self.assertLess(wrong, wrong_stable)
        self.assertLess(wrong_stable, wrong_release)
        self.assertLess(wrong_release, explicit)
        self.assertLess(explicit, deleted)

    def test_timeout_kills_native_tree_and_waits_for_uninstall_handles(self):
        class TimedOutProcess:
            pid = 2740
            returncode = 1

            def __init__(self):
                self.calls = 0

            def kill(self):
                self.returncode = 1

            def communicate(self, timeout=None):
                self.calls += 1
                if self.calls == 1:
                    raise subprocess.TimeoutExpired("unins000.exe", timeout)
                return "", ""

        process = TimedOutProcess()
        evidence = {"processes": []}
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(check_installer.subprocess, "Popen", return_value=process), \
                patch.object(check_installer, "terminate_process_tree", create=True) as terminate, \
                patch.object(
                    check_installer, "wait_for_uninstall_handles_released", create=True) as released:
            with self.assertRaises(check_installer.AcceptanceError):
                check_installer.run_process(
                    Path(directory) / "unins000.exe", ["/DELETEDATA=错误短语"], {},
                    evidence, "uninstaller-wrong-delete-confirmation", 1,
                    expected_exit=None,
                )

        terminate.assert_called_once()
        released.assert_called_once()
        self.assertEqual("timeout", evidence["processes"][0]["status"])


    def test_full_pass_requires_real_standard_user_and_cross_version_scenarios(self):
        complete = {
            name: {"status": "passed"} for name in (
                "fresh_install", "installed_data_paths", "upgrade", "failed_upgrade_recovery",
                "uninstall_retain", "reinstall", "uninstall_wrong_confirmation",
                "uninstall_explicit_delete", "cross_version_upgrade", "standard_user",
            )
        }
        self.assertEqual("passed", check_installer.overall_acceptance_status(complete))
        for missing in ("cross_version_upgrade", "standard_user"):
            partial = dict(complete)
            partial.pop(missing)
            self.assertNotEqual("passed", check_installer.overall_acceptance_status(partial))


if __name__ == "__main__":
    unittest.main()
