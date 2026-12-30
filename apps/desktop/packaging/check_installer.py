"""真实 Windows 每用户安装器黑盒：安装、升级、失败恢复、卸载保留与明确删除。"""
import argparse
import ctypes
import getpass
import hashlib
import json
import ntpath
import os
import re
import subprocess
import sys
import tempfile
import time
import traceback
try:
    import winreg
except ImportError:
    winreg = None
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from apps.desktop.packaging.check_portable import ControlledSource, initial_config
from apps.desktop.packaging.portable_package import sha256_file


PACKAGE_COMMAND = Path(__file__).with_name("installer_package.py")
PRODUCT = "BidMonitorDesktop"
APP_ID = "{B7A4A0F5-72B4-4D5B-9F65-8D8E14A0C001}"
UNINSTALL_KEY = "Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\" + APP_ID + "_is1"
DELETE_PHRASE = "彻底删除桌面数据"


class AcceptanceError(RuntimeError):
    pass


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def isolated_environment(root):
    """No runner secrets, proxies, explicit desktop home or private configuration are inherited."""
    allowed = {
        "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "PATH", "PATHEXT", "COMSPEC", "OS",
        "PROCESSOR_ARCHITECTURE", "PROCESSOR_IDENTIFIER", "NUMBER_OF_PROCESSORS",
        "LANG", "LC_ALL", "TZ",
    }
    environment = {
        key: value for key, value in os.environ.items() if key.upper() in allowed
    }
    for variable, relative in (
            ("HOME", "home"), ("USERPROFILE", "home"),
            ("APPDATA", "appdata-roaming"), ("LOCALAPPDATA", "appdata-local"),
            ("TEMP", "temp"), ("TMP", "temp")):
        directory = root / relative
        directory.mkdir(parents=True, exist_ok=True)
        environment[variable] = str(directory.resolve())
    environment.update({
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
        "NO_PROXY": "127.0.0.1,localhost",
    })
    environment.pop("BIDMONITOR_DESKTOP_HOME", None)
    environment.pop("BIDMONITOR_DESKTOP_MODE", None)
    return environment, sorted(environment)


def terminate_process_tree(process, environment):
    """Terminate the actual Windows parent/child tree; never treat kill(parent) as sufficient."""
    if os.name != "nt":
        process.kill()
        return {"method": "process.kill", "status": "issued"}
    completed = subprocess.run(
        ["taskkill", "/PID", str(process.pid), "/T", "/F"],
        env=environment, capture_output=True, text=True, encoding="utf-8",
        errors="replace", timeout=30,
    )
    if completed.returncode and process.poll() is None:
        process.kill()
    # Do not copy taskkill output: it is unnecessary evidence and can expose host details.
    return {
        "method": "taskkill-tree", "status": "issued",
        "exit_code": completed.returncode, "output": "omitted",
    }


def wait_for_uninstall_handles_released(program, timeout=30, poll_interval=0.25):
    """Wait until native uninstall files can be reopened exclusively or no longer exist."""
    if os.name != "nt":
        return {"status": "not_applicable_non_windows"}
    program = Path(program).expanduser().resolve()
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    create_file = kernel32.CreateFileW
    create_file.argtypes = [
        ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p,
        ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p,
    ]
    create_file.restype = ctypes.c_void_p
    invalid = ctypes.c_void_p(-1).value
    deadline = time.monotonic() + timeout
    stable = 0
    while True:
        pending = set()
        for pattern in ("unins*.exe", "unins*.dat", "unins*.tmp", "_iu*.tmp"):
            pending.update(path for path in program.glob(pattern) if path.is_file())
        blocked = []
        for path in sorted(pending):
            handle = create_file(
                str(path), 0x80000000 | 0x40000000, 0, None, 3, 0x80, None)
            if handle == invalid:
                code = ctypes.get_last_error()
                if code in (2, 32, 33):
                    if code in (32, 33):
                        blocked.append(path.name)
                    continue
                raise AcceptanceError(f"无法核验卸载文件句柄释放：{path.name}，Win32 {code}")
            kernel32.CloseHandle(ctypes.c_void_p(handle))
        stable = stable + 1 if not blocked else 0
        if stable >= 2:
            return {"status": "released", "stable_polls": stable, "blocked_files": []}
        if time.monotonic() >= deadline:
            raise AcceptanceError(f"卸载父子进程仍持有文件句柄：{blocked}")
        time.sleep(poll_interval)


def run_process(executable, arguments, environment, evidence, kind, timeout,
                expected_exit=0, cwd=None):
    """Always execute the supplied native artifact; there is intentionally no script fallback."""
    started = time.monotonic()
    record = {
        "kind": kind,
        "executable": str(executable),
        "arguments": list(arguments),
        "started_at": utc_now(),
        "status": "running",
    }
    evidence["processes"].append(record)
    process = subprocess.Popen(
        [str(executable), *map(str, arguments)],
        cwd=str(cwd or Path(executable).resolve().parent), env=environment,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", errors="replace",
    )
    record["pid"] = process.pid
    try:
        stdout, stderr = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        cleanup = terminate_process_tree(process, environment)
        try:
            stdout, stderr = process.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            stdout, stderr = process.communicate()
        record.update({
            "status": "timeout", "exit_code": process.returncode,
            "stdout": stdout[-6000:], "stderr": stderr[-6000:],
            "tree_cleanup": cleanup,
        })
        if kind.startswith("uninstaller-"):
            record["handle_release"] = wait_for_uninstall_handles_released(
                Path(executable).resolve().parent, timeout=30)
        raise AcceptanceError(f"真实 {kind} 进程超时，已请求进程树清理：{arguments}") from None
    record.update({
        "status": "exited", "exit_code": process.returncode,
        "duration_seconds": round(time.monotonic() - started, 3),
        "stdout": stdout[-6000:], "stderr": stderr[-6000:],
    })
    if expected_exit is not None and process.returncode != expected_exit:
        raise AcceptanceError(
            f"真实 {kind} 进程退出码 {process.returncode}，期望 {expected_exit}："
            f"{(stderr or stdout)[-1500:]}")
    return stdout


def verify_delivery(installer, checksum, manifest):
    completed = subprocess.run(
        [
            sys.executable, "-P", str(PACKAGE_COMMAND), "verify",
            "--installer", str(installer), "--checksum", str(checksum),
            "--manifest", str(manifest),
        ], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90,
    )
    if completed.returncode:
        raise AcceptanceError(f"安装器公开 verify 命令失败：{completed.stderr[-1500:]}")
    return json.loads(completed.stdout)


def installer_arguments(installer, program, log_file):
    return [
        "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-",
        f"/DIR={program}", f"/LOG={log_file}",
    ]



def refuse_existing_installation():
    """Never overwrite a real user's registration when this reusable test is run locally."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY):
            pass
    except FileNotFoundError:
        return
    except OSError as error:
        raise AcceptanceError(f"无法确认 runner 是否已有桌面安装：{error}") from None
    raise AcceptanceError(f"当前用户已存在 {APP_ID} 安装注册；为保护既有安装，拒绝黑盒执行")


def read_uninstall_registration():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY) as key:
            location, _ = winreg.QueryValueEx(key, "InstallLocation")
            version, _ = winreg.QueryValueEx(key, "DisplayVersion")
            uninstaller, _ = winreg.QueryValueEx(key, "UninstallString")
    except OSError as error:
        raise AcceptanceError(f"当前用户卸载注册表项不可用：{error}") from None
    if not uninstaller:
        raise AcceptanceError("当前用户卸载注册表项缺少 UninstallString")
    return {
        "install_location": location, "display_version": version,
        "uninstall_string": uninstaller,
    }


def _uninstall_registration_exists():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY):
            return True
    except FileNotFoundError:
        return False
    except OSError as error:
        raise AcceptanceError(f"无法读取卸载注册稳定状态：{error}") from None


def _remaining_uninstall_artifacts(program):
    program = Path(program)
    pending = {
        program / f"{PRODUCT}.exe", program / ".bidmonitor-installed",
    }
    if program.exists():
        for pattern in ("unins*.exe", "unins*.dat", "unins*.tmp", "_iu*.tmp"):
            pending.update(path for path in program.glob(pattern) if path.is_file())
    return sorted(path.name for path in pending if path.exists())


def wait_for_uninstall_to_settle(program, timeout=240, stable_polls=2, poll_interval=0.25,
                                 registration_exists=None):
    """Inno's first uninstaller may spawn a child; wait for observable native completion."""
    program = Path(program).expanduser().resolve()
    registration_exists = registration_exists or _uninstall_registration_exists
    deadline = time.monotonic() + timeout
    stable = 0
    started = time.monotonic()
    while True:
        registered = bool(registration_exists())
        remaining = _remaining_uninstall_artifacts(program)
        if not registered and not remaining:
            stable += 1
        else:
            stable = 0
        if stable >= stable_polls:
            return {
                "status": "settled", "registry_absent": True,
                "remaining_program_artifacts": remaining,
                "stable_polls": stable,
                "duration_seconds": round(time.monotonic() - started, 3),
            }
        if time.monotonic() >= deadline:
            raise AcceptanceError(
                "等待 Inno 卸载真实完成超时：注册仍存在={}，剩余程序文件={}".format(
                    registered, remaining))
        time.sleep(poll_interval)


def _registered_uninstaller(program, registration):
    raw = registration.get("uninstall_string", "")
    if not isinstance(raw, str) or not raw.strip():
        raise AcceptanceError("重装后的卸载注册缺少 UninstallString")
    raw = raw.strip()
    if raw.startswith('"'):
        match = re.match(r'^"([^"]+)"(?:\s|$)', raw)
        if not match:
            raise AcceptanceError("重装后的 UninstallString 引号或参数格式无效")
        raw = match.group(1)
    candidate = Path(raw).expanduser().resolve()
    program = Path(program).expanduser().resolve()
    if (candidate.parent != program
            or not re.fullmatch(r"unins\d+\.exe", candidate.name, re.IGNORECASE)):
        raise AcceptanceError(f"注册的卸载器不在当前隔离安装目录或命名无效：{candidate.name}")
    return candidate


def wait_for_installed_uninstaller(program, timeout=240, stable_polls=2, poll_interval=0.25):
    """Resolve the current uninsNNN.exe from HKCU and require stable registration and file data."""
    program = Path(program).expanduser().resolve()
    deadline = time.monotonic() + timeout
    started = time.monotonic()
    previous = None
    stable = 0
    last_error = "尚未读取注册"
    while True:
        try:
            registration = read_uninstall_registration()
            candidate = _registered_uninstaller(program, registration)
            stat = candidate.stat()
            if not candidate.is_file() or stat.st_size <= 0:
                raise AcceptanceError("注册的卸载程序不存在或为空")
            signature = (str(candidate), stat.st_size, stat.st_mtime_ns,
                         registration["display_version"])
            stable = stable + 1 if signature == previous else 1
            previous = signature
            last_error = "卸载器仍在变化"
            if stable >= stable_polls:
                return candidate, {
                    "status": "stable", "uninstaller_name": candidate.name,
                    "uninstaller_file": str(candidate), "size_bytes": stat.st_size,
                    "mtime_ns": stat.st_mtime_ns, "display_version": registration["display_version"],
                    "stable_polls": stable,
                    "duration_seconds": round(time.monotonic() - started, 3),
                }
        except (AcceptanceError, OSError, ValueError, KeyError) as error:
            previous = None
            stable = 0
            last_error = str(error)
        if time.monotonic() >= deadline:
            raise AcceptanceError(f"等待重装后的注册卸载器及文件稳定超时：{last_error}")
        time.sleep(poll_interval)


def tree_hashes(root):
    root = Path(root)
    if not root.exists():
        return {}
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in root.rglob("*") if path.is_file()
    }


def assert_minimal_installed_program(program, manifest):
    forbidden_parts = {
        ".git", ".github", "tests", "test", "docs", "doc", "evidence",
        "__pycache__", "runtime", "original_desktop", "build", "dist",
    }
    forbidden_names = {"user_config.json", "config.yaml", "output_log.txt"}
    for path in program.rglob("*"):
        if not path.is_file():
            continue
        relative = path.relative_to(program)
        lowered = relative.as_posix().lower()
        if (set(part.lower() for part in relative.parts) & forbidden_parts
                or path.name.lower() in forbidden_names
                or path.suffix.lower() in {".db", ".sqlite", ".log", ".pyc", ".md"}
                or lowered.endswith(('.exe.sha256', '.exe.manifest.json'))):
            raise AcceptanceError(f"安装目录含非最小运行文件或用户数据：{relative}")
    for entry in manifest["files"]:
        installed = program.joinpath(*entry["path"].split("/"))
        if not installed.is_file() or sha256_file(installed) != entry["sha256"]:
            raise AcceptanceError(f"安装后的 onedir 文件缺失或哈希变化：{entry['path']}")
    if not (program / ".bidmonitor-installed").is_file():
        raise AcceptanceError("安装目录缺少安装模式标记")


def write_current_valid_database(database_file):
    """Create a valid deterministic post-failure state; restoration itself uses the real app."""
    import sqlite3
    database_file.parent.mkdir(parents=True, exist_ok=True)
    database_file.unlink(missing_ok=True)
    for suffix in ("-wal", "-shm"):
        database_file.with_name(database_file.name + suffix).unlink(missing_ok=True)
    with sqlite3.connect(database_file) as connection:
        connection.execute("""
            CREATE TABLE bids (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                unique_id TEXT UNIQUE NOT NULL,
                title TEXT NOT NULL,
                url TEXT NOT NULL,
                publish_date TEXT,
                source TEXT,
                content TEXT,
                purchaser TEXT,
                notified INTEGER DEFAULT 0,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)
        connection.execute(
            "INSERT INTO bids (unique_id, title, url, source) VALUES (?, ?, ?, ?)",
            ("failed-upgrade", "升级失败后的错误公告", "https://example.test/failed", "失败夹具"),
        )


def lock_file_without_sharing(path):
    """Hold a real Win32 deny-share handle so ISCC fails only after PrepareToInstall."""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    create_file = kernel32.CreateFileW
    create_file.argtypes = [
        ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p,
        ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p,
    ]
    create_file.restype = ctypes.c_void_p
    handle = create_file(str(path), 0x80000000 | 0x40000000, 0, None, 3, 0x80, None)
    invalid = ctypes.c_void_p(-1).value
    if handle == invalid:
        raise AcceptanceError(f"无法建立确定性升级失败文件锁：Win32 {ctypes.get_last_error()}")
    return kernel32, handle


def native_build_info(executable, environment, evidence, kind, timeout):
    output = run_process(
        executable, ["--build-info"], environment, evidence, kind, timeout)
    try:
        result = json.loads(output.strip())
    except json.JSONDecodeError as error:
        raise AcceptanceError(f"真实应用 --build-info 没有返回 JSON：{kind}") from error
    if not isinstance(result, dict) or not result.get("display_version"):
        raise AcceptanceError(f"真实应用版本诊断缺少 display_version：{kind}")
    return result


def run_cross_version_upgrade(args, evidence):
    """Install a real controlled 1.7.9 build, then upgrade it with the current installer."""
    previous = args.previous_installer
    if previous is None:
        raise AcceptanceError("完整验收需要 --previous-installer 指向真实受控旧版安装器")
    previous_verification = verify_delivery(
        previous, Path(str(previous) + ".sha256"), Path(str(previous) + ".manifest.json"))
    previous_manifest = json.loads(Path(str(previous) + ".manifest.json").read_text(encoding="utf-8"))
    if (previous_manifest["version"] != args.previous_version
            or previous_manifest["version"] == evidence["version"]):
        raise AcceptanceError("旧版安装器版本身份不符合受控跨版本输入")
    source = ControlledSource()
    try:
        with tempfile.TemporaryDirectory(prefix="cross-version-run-", dir=args.evidence_dir) as directory:
            root = Path(directory)
            program = root / "program" / "BidMonitorDesktop"
            executable = program / f"{PRODUCT}.exe"
            environment, _variables = isolated_environment(root)
            expected_home = Path(environment["LOCALAPPDATA"]) / "BidMonitor" / "Desktop"
            run_process(
                previous,
                installer_arguments(previous, program, args.evidence_dir / "05-old-version-install.log"),
                environment, evidence, "installer-old-1.7.9", args.timeout,
            )
            old_info = native_build_info(
                executable, environment, evidence, "application-old-build-info", args.timeout)
            if old_info["display_version"] != args.previous_version:
                raise AcceptanceError(f"旧版真实应用版本不正确：{old_info['display_version']}")
            expected_home.mkdir(parents=True, exist_ok=True)
            config_file = expected_home / "user_config.json"
            config = initial_config("无人机")
            config_file.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
            run_process(
                executable, ["--add-source", "跨版本受控来源", source.url],
                environment, evidence, "application-old-add-source", args.timeout,
            )
            run_process(
                executable, ["--crawl-once"], environment, evidence,
                "application-old-crawl", args.timeout,
            )
            backup_directory = expected_home / "backups" / "upgrades"
            before = set(backup_directory.glob("*.zip")) if backup_directory.exists() else set()
            run_process(
                args.installer,
                installer_arguments(args.installer, program, args.evidence_dir / "06-cross-version-upgrade.log"),
                environment, evidence, "installer-cross-version-upgrade", args.timeout,
            )
            created = sorted(set(backup_directory.glob("*.zip")) - before)
            if len(created) != 1:
                raise AcceptanceError("真实跨版本升级没有恰好创建一个自动备份")
            backup_output = run_process(
                executable, ["--verify-backup", str(created[0])], environment, evidence,
                "application-cross-version-backup", args.timeout,
            )
            if "备份有效" not in backup_output or "公告 1 条" not in backup_output:
                raise AcceptanceError("跨版本升级备份未被当前真实应用验证")
            current_info = native_build_info(
                executable, environment, evidence, "application-current-build-info", args.timeout)
            if current_info["display_version"] != evidence["version"]:
                raise AcceptanceError("升级后真实应用版本不是当前构建")
            history = run_process(
                executable, ["--history"], environment, evidence,
                "application-cross-version-history", args.timeout,
            )
            if "历史结果共 1 条" not in history or "无人机巡检服务采购公告" not in history:
                raise AcceptanceError("真实跨版本升级后历史未保留")
            uninstaller, registration = wait_for_installed_uninstaller(program, timeout=args.timeout)
            run_process(
                uninstaller, ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"],
                environment, evidence, "uninstaller-cross-version-cleanup", args.timeout,
            )
            settlement = wait_for_uninstall_to_settle(program, timeout=args.timeout)
            evidence["scenarios"]["cross_version_upgrade"] = {
                "status": "passed", "previous_version": old_info["display_version"],
                "current_version": current_info["display_version"],
                "actual_version_change": True, "backup_created": True,
                "backup_verified": True, "history_preserved": True,
                "previous_delivery": previous_verification,
                "registered_uninstaller": registration, "cleanup": settlement,
            }
    finally:
        source.close()


def run_standard_user_acceptance(args, evidence):
    """Run real native artifacts under a disposable standard user; never capture its password."""
    script = Path(__file__).with_name("standard_user_acceptance.ps1")
    completed = subprocess.run(
        [
            "pwsh", "-NoProfile", "-File", str(script),
            "-InstallerPath", str(args.installer),
            "-EvidenceDirectory", str(args.evidence_dir),
            "-TimeoutSeconds", str(args.timeout),
        ], capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=max(600, args.timeout * 2),
    )
    evidence_file = args.evidence_dir / "standard-user.json"
    try:
        result = json.loads(evidence_file.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as error:
        raise AcceptanceError("标准用户原生验收没有生成可核验证据") from error
    result["orchestrator_exit_code"] = completed.returncode
    result["orchestrator_output"] = "omitted_to_protect_credentials_and_environment"
    evidence["scenarios"]["standard_user"] = result
    native = result.get("native_result", {})
    expected_home = ntpath.join(native.get("local_app_data", ""), "BidMonitor", "Desktop")
    if (completed.returncode != 0 or result.get("status") != "passed"
            or result.get("user_created") is not True
            or result.get("user_deleted") is not True
            or result.get("owned_data_removed") is not True
            or result.get("child_exit_code") != 0
            or native.get("is_administrator") is not False
            or native.get("current_user_registry") is not True
            or native.get("data_paths_exit_code") != 0
            or ntpath.normcase(ntpath.normpath(native.get("data_home", ""))) != ntpath.normcase(ntpath.normpath(expected_home))
            or ntpath.normcase(ntpath.normpath(native.get("actual_data_home", ""))) != ntpath.normcase(ntpath.normpath(native.get("expected_data_home", "")))
            or native.get("build_info", {}).get("display_version") != evidence["version"]):
        raise AcceptanceError(
            f"一次性标准用户原生验收未通过或被安全策略阻止：{result.get('status')}")


def overall_acceptance_status(scenarios):
    required = {
        "fresh_install", "installed_data_paths", "upgrade", "failed_upgrade_recovery",
        "uninstall_retain", "reinstall", "uninstall_wrong_confirmation",
        "uninstall_explicit_delete", "cross_version_upgrade", "standard_user",
    }
    if all(scenarios.get(name, {}).get("status") == "passed" for name in required):
        return "passed"
    return "pending_main_acceptance_cross_version_boundary"


def run_blackbox(args, evidence):
    if os.name != "nt" or sys.platform != "win32":
        raise AcceptanceError("安装器黑盒只能在真实 Windows 上运行；没有 Python 安装器/应用替代路径")
    if args.installer.suffix.lower() != ".exe" or not args.installer.is_file():
        raise AcceptanceError("--installer 必须指向真实安装器 .exe")
    refuse_existing_installation()
    is_admin = bool(ctypes.windll.shell32.IsUserAnAdmin())
    evidence["execution_token"] = {
        "is_admin": is_admin,
        "standard_user_acceptance": "not_run_admin_runner" if is_admin else "passed_current_standard_user",
        "no_admin_evidence": "inno_lowest_contract_and_hkcu_only",
    }

    verification = verify_delivery(args.installer, args.checksum, args.manifest)
    evidence["delivery_verification"] = verification
    evidence["installer_sha256"] = sha256_file(args.installer)
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    evidence["version"] = manifest["version"]
    evidence["release_channel"] = manifest["release_channel"]
    evidence["commit"] = manifest["commit"]
    evidence["current_user"] = getpass.getuser()
    evidence["environment_strategy"] = "allowlist_without_explicit_home_or_runner_secrets"

    with tempfile.TemporaryDirectory(prefix="installer-blackbox-run-", dir=args.evidence_dir) as directory:
        root = Path(directory)
        program = root / "program" / "BidMonitorDesktop"
        evidence_root = args.evidence_dir.resolve()
        environment, variables = isolated_environment(root)
        evidence["environment_allowlist"] = variables
        expected_home = Path(environment["LOCALAPPDATA"]) / "BidMonitor" / "Desktop"
        executable = program / f"{PRODUCT}.exe"
        source = ControlledSource()
        try:
            evidence["source"] = {"kind": "controlled_local", "url": source.url}
            run_process(
                args.installer,
                installer_arguments(args.installer, program, evidence_root / "01-fresh-install.log"),
                environment, evidence, "installer-fresh", args.timeout,
            )
            assert_minimal_installed_program(program, manifest)
            registration = read_uninstall_registration()
            if registration["display_version"] != manifest["version"]:
                raise AcceptanceError("关于同源版本的安装注册信息与安装器清单不一致")
            evidence["scenarios"]["fresh_install"] = {
                "status": "passed", "current_user_registry": True,
                "requires_administrator_contract_only": True,
                "standard_user_acceptance": evidence["execution_token"]["standard_user_acceptance"],
                "registration": registration,
            }

            output = run_process(
                executable, ["--data-paths"], environment, evidence,
                "application-data-paths", args.timeout,
            )
            match = re.search(r"^数据目录：(.+)$", output, re.MULTILINE)
            if not match or Path(match.group(1).strip()) != expected_home:
                raise AcceptanceError(f"安装版没有使用确认的 LOCALAPPDATA 桌面数据目录：{output}")
            program_before = tree_hashes(program)
            expected_home.mkdir(parents=True, exist_ok=True)
            config_file = expected_home / "user_config.json"
            config = initial_config("无人机")
            config["logging"] = {"level": "INFO", "file": "output_log.txt"}
            config_file.write_text(
                json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")
            run_process(
                executable, ["--add-source", "安装黑盒受控来源", source.url],
                environment, evidence, "application-add-source", args.timeout,
            )
            crawl = run_process(
                executable, ["--crawl-once"], environment, evidence,
                "application-crawl", args.timeout,
            )
            if "本次新增 1 条" not in crawl:
                raise AcceptanceError(f"安装后真实应用没有完成受控采集：{crawl}")
            history = run_process(
                executable, ["--history"], environment, evidence,
                "application-history-fresh", args.timeout,
            )
            if "历史结果共 1 条" not in history or "无人机巡检服务采购公告" not in history:
                raise AcceptanceError("安装后真实应用历史查询失败")
            if not (expected_home / "output_log.txt").is_file():
                raise AcceptanceError("安装后普通日志没有写入安装数据目录")
            if tree_hashes(program) != program_before:
                raise AcceptanceError("普通配置、数据库或日志运行写改变了程序安装目录")
            evidence["scenarios"]["installed_data_paths"] = {
                "status": "passed", "data_home": str(expected_home),
                "program_tree_unchanged": True, "notice_count": 1,
            }

            backup_directory = expected_home / "backups" / "upgrades"
            before_upgrades = set(backup_directory.glob("*.zip")) if backup_directory.exists() else set()
            run_process(
                args.installer,
                installer_arguments(args.installer, program, evidence_root / "02-upgrade.log"),
                environment, evidence, "installer-upgrade", args.timeout,
            )
            after_upgrades = set(backup_directory.glob("*.zip"))
            new_backups = sorted(after_upgrades - before_upgrades)
            if len(new_backups) != 1:
                raise AcceptanceError(f"真实升级没有恰好创建一个自动备份：{new_backups}")
            upgrade_backup = new_backups[0]
            verified = run_process(
                executable, ["--verify-backup", str(upgrade_backup)], environment, evidence,
                "application-verify-upgrade-backup", args.timeout,
            )
            if "备份有效" not in verified or "公告 1 条" not in verified:
                raise AcceptanceError("真实应用未能独立验证升级前普通配置和数据库备份")
            upgraded_history = run_process(
                executable, ["--history"], environment, evidence,
                "application-history-upgraded", args.timeout,
            )
            if "历史结果共 1 条" not in upgraded_history:
                raise AcceptanceError("真实升级后历史未保留")
            evidence["scenarios"]["upgrade"] = {
                "status": "passed", "scope": "same_version_overinstall",
                "backup_created": True, "backup_verified": True,
                "backup_sha256": sha256_file(upgrade_backup), "history_preserved": True,
            }

            before_failure = set(backup_directory.glob("*.zip"))
            kernel32, handle = lock_file_without_sharing(program / "LICENSE.txt")
            try:
                run_process(
                    args.installer,
                    installer_arguments(args.installer, program, evidence_root / "03-failed-upgrade.log")
                    + ["/NOCLOSEAPPLICATIONS"],
                    environment, evidence, "installer-expected-failure", args.timeout,
                    expected_exit=None,
                )
                failure_record = evidence["processes"][-1]
                if failure_record["exit_code"] == 0:
                    raise AcceptanceError("锁定程序文件后真实安装器仍成功，失败场景没有成立")
            finally:
                kernel32.CloseHandle(ctypes.c_void_p(handle))
            failure_backups = sorted(set(backup_directory.glob("*.zip")) - before_failure)
            if len(failure_backups) != 1:
                raise AcceptanceError("失败的真实升级没有在文件替换前留下一个新备份")
            failure_backup = failure_backups[0]
            actual_failure_hashes = {
                "config_sha256": sha256_file(config_file),
                "database_sha256": sha256_file(expected_home / "data" / "bids.db"),
            }
            run_process(
                executable, ["--verify-backup", str(failure_backup)], environment, evidence,
                "application-verify-failure-backup", args.timeout,
            )

            # A valid but wrong deterministic post-migration state makes recovery observable.
            damaged = dict(config)
            damaged["keywords"] = "升级失败后的错误配置"
            config_file.write_text(json.dumps(damaged, ensure_ascii=False), encoding="utf-8")
            write_current_valid_database(expected_home / "data" / "bids.db")
            run_process(
                executable, ["--restore-backup", str(failure_backup), "--yes"],
                environment, evidence, "application-failure-recovery", args.timeout,
            )
            recovered = run_process(
                executable, ["--history"], environment, evidence,
                "application-history-recovered", args.timeout,
            )
            if "历史结果共 1 条" not in recovered or "无人机巡检服务采购公告" not in recovered:
                raise AcceptanceError("失败升级后的真实应用恢复没有还原原公告")
            recovered_config = json.loads(config_file.read_text(encoding="utf-8"))
            if recovered_config.get("keywords") != "无人机":
                raise AcceptanceError("失败升级后的真实应用恢复没有还原普通配置")
            evidence["scenarios"]["failed_upgrade_recovery"] = {
                "status": "passed", "installer_failed_as_injected": True,
                "actual_post_failure_data_hashes": actual_failure_hashes,
                "backup_created_before_failure": True, "backup_verified": True,
                "deterministic_valid_wrong_state_restored_by_real_application": True,
            }

            uninstaller = program / "unins000.exe"
            if not uninstaller.is_file():
                raise AcceptanceError("真实安装器没有提供卸载器")
            run_process(
                uninstaller, ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"],
                environment, evidence, "uninstaller-default-retain", args.timeout,
            )
            # Inno may return from the first process while its copied child finishes.
            # Do not reinstall until HKCU and all old uninsNNN/program artifacts are stable.
            retain_settlement = wait_for_uninstall_to_settle(program, timeout=args.timeout)
            if executable.exists():
                raise AcceptanceError("默认卸载后程序入口仍存在")
            if not config_file.is_file() or not (expected_home / "data" / "bids.db").is_file():
                raise AcceptanceError("默认卸载没有保留普通配置和数据库")
            if not failure_backup.is_file():
                raise AcceptanceError("默认卸载没有保留升级备份")
            evidence["scenarios"]["uninstall_retain"] = {
                "status": "passed", "config_database_logs_and_backups_retained": True,
                "native_settlement": retain_settlement,
            }

            run_process(
                args.installer,
                installer_arguments(args.installer, program, evidence_root / "04-reinstall.log"),
                environment, evidence, "installer-reinstall", args.timeout,
            )
            # A reinstall can legitimately produce unins001.exe, not the old unins000.exe.
            # Resolve the actual current HKCU registration and require stable file metadata.
            uninstaller, reinstall_uninstaller = wait_for_installed_uninstaller(
                program, timeout=args.timeout)
            retained_history = run_process(
                executable, ["--history"], environment, evidence,
                "application-history-reinstalled", args.timeout,
            )
            if "历史结果共 1 条" not in retained_history:
                raise AcceptanceError("默认保留后重装无法读取历史")
            evidence["scenarios"]["reinstall"] = {
                "status": "passed", "history_preserved": True,
                "registered_uninstaller": reinstall_uninstaller,
            }
            other_context = Path(environment["LOCALAPPDATA"]) / "BidMonitor" / "Workbench"
            other_context.mkdir(parents=True, exist_ok=True)
            sentinel = other_context / "keep.txt"
            sentinel.write_text("其他上下文保持不变", encoding="utf-8")

            wrong = run_process(
                uninstaller,
                ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/DELETEDATA=错误短语"],
                environment, evidence, "uninstaller-wrong-delete-confirmation", args.timeout,
                expected_exit=None,
            )
            del wrong
            if evidence["processes"][-1]["exit_code"] == 0 or not expected_home.is_dir():
                raise AcceptanceError("错误删除确认没有中止卸载或数据目录已变化")
            wrong_uninstaller, wrong_stability = wait_for_installed_uninstaller(
                program, timeout=args.timeout)
            if wrong_uninstaller != uninstaller:
                raise AcceptanceError("错误确认场景前后注册卸载器发生意外变化")
            wrong_handle_release = wait_for_uninstall_handles_released(
                program, timeout=min(30, args.timeout))
            evidence["scenarios"]["uninstall_wrong_confirmation"] = {
                "status": "passed", "nonzero_exit": True, "data_retained": True,
                "registered_uninstaller": wrong_stability,
                "handle_release": wrong_handle_release,
            }
            run_process(
                uninstaller,
                ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", f"/DELETEDATA={DELETE_PHRASE}"],
                environment, evidence, "uninstaller-explicit-delete", args.timeout,
            )
            delete_settlement = wait_for_uninstall_to_settle(program, timeout=args.timeout)
            if expected_home.exists():
                raise AcceptanceError("独立精确确认后选定桌面数据目录仍存在")
            if sentinel.read_text(encoding="utf-8") != "其他上下文保持不变":
                raise AcceptanceError("明确删除越界影响了其他应用上下文")
            evidence["scenarios"]["uninstall_explicit_delete"] = {
                "status": "passed", "exact_separate_confirmation": True,
                "selected_home_deleted": True, "other_context_unchanged": True,
                "native_settlement": delete_settlement,
            }
        finally:
            source.close()

    run_cross_version_upgrade(args, evidence)
    run_standard_user_acceptance(args, evidence)
    evidence["status"] = "passed"
    evidence["windows_acceptance"] = "passed_native_scenarios"
    evidence["full_issue_14_acceptance"] = overall_acceptance_status(evidence["scenarios"])
    evidence["real_native_installer_and_application"] = True
    evidence["python_simulated_installer_or_application"] = False


def parser():
    command = argparse.ArgumentParser(description=__doc__)
    command.add_argument("--installer", type=Path, required=True)
    command.add_argument("--checksum", type=Path)
    command.add_argument("--manifest", type=Path)
    command.add_argument("--previous-installer", type=Path)
    command.add_argument("--previous-version", default="1.7.9-dev")
    command.add_argument("--evidence-dir", type=Path, required=True)
    command.add_argument("--timeout", type=int, default=240)
    return command


def main(argv=None):
    args = parser().parse_args(argv)
    args.installer = args.installer.resolve()
    args.checksum = (args.checksum or Path(str(args.installer) + ".sha256")).resolve()
    args.manifest = (args.manifest or Path(str(args.installer) + ".manifest.json")).resolve()
    if args.previous_installer is not None:
        args.previous_installer = args.previous_installer.resolve()
    args.evidence_dir = args.evidence_dir.resolve()
    args.evidence_dir.mkdir(parents=True, exist_ok=True)
    evidence = {
        "schema_version": 1,
        "started_at": utc_now(),
        "status": "running",
        "windows_acceptance": "in_progress",
        "full_issue_14_acceptance": "not_passed",
        "real_native_installer_and_application": False,
        "python_simulated_installer_or_application": False,
        "processes": [],
        "scenarios": {},
    }
    evidence_path = args.evidence_dir / "installer-blackbox.json"
    try:
        run_blackbox(args, evidence)
        return 0
    except Exception as error:
        evidence.update({
            "status": "failed", "windows_acceptance": "failed" if os.name == "nt" else "not_run_non_windows",
            "full_issue_14_acceptance": "not_passed",
            "error": str(error), "traceback": traceback.format_exc(),
        })
        print(f"错误：{error}", file=sys.stderr)
        return 1
    finally:
        evidence["finished_at"] = utc_now()
        evidence_path.write_text(
            json.dumps(evidence, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({
            "status": evidence["status"],
            "windows_acceptance": evidence["windows_acceptance"],
            "evidence": str(evidence_path),
        }, ensure_ascii=False))


if __name__ == "__main__":
    raise SystemExit(main())
