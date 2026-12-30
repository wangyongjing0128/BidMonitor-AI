"""黑盒核验便携 ZIP；常规来源为本机受控 HTTP，实时来源必须显式选择。"""
import argparse
import ctypes
import hashlib
import ipaddress
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import zipfile
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from apps.desktop.bidmonitor_desktop.version import BuildVersion


PRODUCT = "BidMonitorDesktop"
PACKAGE_COMMAND = Path(__file__).with_name("portable_package.py")
NOTICE_TITLE = "无人机巡检服务采购公告"
CONTROLLED_HTML = f'''<!doctype html><html lang="zh-CN"><body>
<a href="/notice/1">{NOTICE_TITLE}</a>
<a href="/notice/2">普通设备维护公告</a>
</body></html>'''


class AcceptanceError(RuntimeError):
    pass


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def sha256_file(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def initial_config(keyword):
    return {
        "keywords": keyword,
        "exclude": "",
        "must_contain": "",
        "interval": 20,
        "enabled_sites": [],
        "custom_sites": [],
        "use_selenium": False,
        "crawler": {
            "enabled_sites": [], "use_selenium": False,
            "request_delay": 0, "timeout": 30, "max_retries": 1,
        },
        "contacts": [],
        "email_enabled": False,
        "sms_enabled": False,
        "wechat_enabled": False,
        "voice_enabled": False,
        "ai": {"enable": False, "base_url": "", "api_key": "", "model": ""},
    }


def isolated_environment(home):
    """仅转发进程启动所需变量，不转发 runner 秘密、代理或应用配置。"""
    allowed = {
        "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "PATH", "PATHEXT", "COMSPEC", "OS",
        "PROCESSOR_ARCHITECTURE", "PROCESSOR_IDENTIFIER", "NUMBER_OF_PROCESSORS",
        "LANG", "LC_ALL", "TZ",
    }
    environment = {
        key: value for key, value in os.environ.items() if key.upper() in allowed
    }
    directories = {
        "HOME": home / "home",
        "USERPROFILE": home / "home",
        "APPDATA": home / "appdata-roaming",
        "LOCALAPPDATA": home / "appdata-local",
        "TEMP": home / "temp",
        "TMP": home / "temp",
    }
    for variable, directory in directories.items():
        directory.mkdir(parents=True, exist_ok=True)
        environment[variable] = str(directory)
    environment.update({
        "BIDMONITOR_DESKTOP_HOME": str(home),
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
        "NO_PROXY": "127.0.0.1,localhost",
    })
    return environment, sorted(environment)


def application_command(executable, arguments):
    if os.name == "nt":
        return [str(executable), *arguments]
    # 非 Windows 仅用于公开命令的脚本夹具测试；不能构成 Windows 验收。
    return [sys.executable, "-P", str(executable), *arguments]


def run_application(executable, arguments, environment, cwd, evidence, timeout):
    started = time.monotonic()
    process = subprocess.Popen(
        application_command(executable, arguments), cwd=cwd, env=environment,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", errors="replace",
    )
    record = {
        "pid": process.pid,
        "arguments": arguments,
        "started_at": utc_now(),
        "executable_kind": "packaged-windows-exe" if os.name == "nt" else "script-fixture-only",
    }
    evidence["application_processes"].append(record)
    try:
        stdout, stderr = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired as error:
        process.kill()
        stdout, stderr = process.communicate()
        record.update({"exit_code": process.returncode, "status": "timeout"})
        raise AcceptanceError(f"构建后应用命令超时：{arguments}") from error
    record.update({
        "exit_code": process.returncode,
        "duration_seconds": round(time.monotonic() - started, 3),
        "stdout": stdout[-8000:],
        "stderr": stderr[-8000:],
        "status": "exited" if process.returncode == 0 else "failed",
    })
    if process.returncode:
        raise AcceptanceError(
            f"构建后应用命令失败（{process.returncode}）：{arguments}；{stderr[-1000:]}")
    return stdout


def start_and_close_windows_gui(executable, environment, cwd, evidence, timeout, phase,
                                expected_title=None):
    """直接启动解压后的 Windows exe，找到其可见窗口并发送正常关闭消息。"""
    if os.name != "nt":
        raise AcceptanceError("Windows GUI 验收只能在 Windows 上运行")
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    window_type = ctypes.c_void_p
    enum_callback = ctypes.WINFUNCTYPE(ctypes.c_bool, window_type, ctypes.c_size_t)
    user32.EnumWindows.argtypes = [enum_callback, ctypes.c_size_t]
    user32.EnumWindows.restype = ctypes.c_bool
    user32.GetWindowThreadProcessId.argtypes = [window_type, ctypes.POINTER(ctypes.c_ulong)]
    user32.GetWindowThreadProcessId.restype = ctypes.c_ulong
    user32.IsWindowVisible.argtypes = [window_type]
    user32.IsWindowVisible.restype = ctypes.c_bool
    user32.GetWindowTextLengthW.argtypes = [window_type]
    user32.GetWindowTextLengthW.restype = ctypes.c_int
    user32.GetWindowTextW.argtypes = [window_type, ctypes.c_wchar_p, ctypes.c_int]
    user32.GetWindowTextW.restype = ctypes.c_int
    user32.SendMessageTimeoutW.argtypes = [
        window_type, ctypes.c_uint, ctypes.c_size_t, ctypes.c_size_t,
        ctypes.c_uint, ctypes.c_uint, ctypes.POINTER(ctypes.c_size_t),
    ]
    user32.SendMessageTimeoutW.restype = ctypes.c_size_t

    process = None
    record = {}
    with tempfile.TemporaryFile(mode="w+", encoding="utf-8") as output:
        try:
            # GUI 轮询期间不读取管道；直接写临时文件，避免 stdout/stderr 管道写满。
            process = subprocess.Popen(
                [str(executable)], cwd=cwd, env=environment,
                stdout=output, stderr=subprocess.STDOUT,
            )
            record = {
                "pid": process.pid, "arguments": [], "phase": phase,
                "started_at": utc_now(), "executable_kind": "packaged-windows-exe",
                "status": "running",
            }
            evidence["application_processes"].append(record)
            deadline = time.monotonic() + timeout

            def output_tail():
                output.flush()
                position = output.tell()
                output.seek(0)
                content = output.read()
                output.seek(position)
                return content[-8000:]

            def application_window():
                matches = []

                def visit(window, _):
                    process_id = ctypes.c_ulong()
                    user32.GetWindowThreadProcessId(window, ctypes.byref(process_id))
                    if process_id.value != process.pid or not user32.IsWindowVisible(window):
                        return True
                    length = user32.GetWindowTextLengthW(window)
                    buffer = ctypes.create_unicode_buffer(length + 1)
                    user32.GetWindowTextW(window, buffer, len(buffer))
                    if "招标信息监控系统" in buffer.value:
                        matches.append((window, buffer.value))
                    return True

                callback = enum_callback(visit)
                user32.EnumWindows(callback, 0)
                return matches

            while True:
                if process.poll() is not None:
                    record.update({"exit_code": process.returncode, "output": output_tail(),
                                   "status": "failed"})
                    raise AcceptanceError(f"构建后 GUI 在窗口出现前退出（{process.returncode}）")
                matches = application_window()
                if len(matches) == 1:
                    window, title = matches[0]
                    break
                if len(matches) > 1:
                    raise AcceptanceError("构建后 GUI 出现多个同名主窗口，无法唯一验收")
                if time.monotonic() >= deadline:
                    raise AcceptanceError("等待构建后 GUI 可见主窗口超时")
                time.sleep(0.2)
            if expected_title is not None and title != expected_title:
                raise AcceptanceError(
                    f"构建后窗口标题与包内版本身份不一致：期望 {expected_title!r}，实际 {title!r}")
            record["window_title"] = title
            record["expected_window_title"] = expected_title
            record["window_started"] = True
            result = ctypes.c_size_t()
            # WM_CLOSE + SMTO_ABORTIFHUNG | SMTO_BLOCK；发送成功不代表退出，随后仍等待进程。
            sent = user32.SendMessageTimeoutW(window, 0x0010, 0, 0, 0x0003, 5000, ctypes.byref(result))
            if not sent:
                raise AcceptanceError(f"向构建后 GUI 发送 WM_CLOSE 失败：Win32 {ctypes.get_last_error()}")
            try:
                process.wait(timeout=min(timeout, 30))
            except subprocess.TimeoutExpired as error:
                process.kill()
                process.wait()
                record.update({"exit_code": process.returncode, "output": output_tail(),
                               "status": "timeout"})
                raise AcceptanceError("构建后 GUI 收到 WM_CLOSE 后未退出") from error
            record.update({
                "exit_code": process.returncode, "output": output_tail(),
                "status": "exited" if process.returncode == 0 else "failed",
                "wm_close_sent": True,
            })
            if process.returncode:
                raise AcceptanceError(f"构建后 GUI 正常关闭后退出码为 {process.returncode}")
            evidence.setdefault("gui_checkpoints", []).append({
                "phase": phase, "window_visible": True, "wm_close": True, "exit_code": 0,
            })
        except Exception:
            if process is not None and process.poll() is None:
                process.kill()
                process.wait()
                record["status"] = "failed_after_cleanup"
            raise


class ControlledSource:
    def __init__(self):
        verifier = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path != "/notices":
                    self.send_error(404)
                    return
                content = CONTROLLED_HTML.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
                self.wfile.write(content)
                verifier.requests.append(self.path)

            def log_message(self, format, *args):
                pass

        self.requests = []
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.server.server_port}/notices"

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)


def verify_package(archive, checksum, manifest):
    completed = subprocess.run(
        [
            sys.executable, "-P", str(PACKAGE_COMMAND), "verify",
            "--archive", str(archive), "--checksum", str(checksum),
            "--manifest", str(manifest),
        ], capture_output=True, text=True, timeout=60,
    )
    if completed.returncode:
        raise AcceptanceError(f"便携 ZIP 前置核验失败：{completed.stderr[-1000:]}")


def validate_live_url(value):
    if not value:
        raise AcceptanceError("live 模式必须显式提供 --source-url")
    parsed = urlsplit(value)
    hostname = parsed.hostname or ""
    if parsed.scheme != "https" or not hostname:
        raise AcceptanceError("实时公开来源必须使用完整的 HTTPS URL")
    if parsed.username is not None or parsed.password is not None:
        raise AcceptanceError("实时公开来源 URL 不允许携带用户信息或凭据")
    if hostname.lower() == "localhost" or hostname.lower().endswith(".local"):
        raise AcceptanceError("实时公开来源不能是本机或本地域名")
    try:
        address = ipaddress.ip_address(hostname)
    except ValueError:
        pass
    else:
        if not address.is_global:
            raise AcceptanceError("实时公开来源不能使用私有、回环或保留 IP")
    return value


def run_core_flow(args, evidence):
    source = ControlledSource() if args.mode == "controlled" else None
    source_url = source.url if source else validate_live_url(args.source_url)
    source_name = "确定性本机 HTTP 来源" if source else args.source_name
    try:
        evidence["source"] = {"name": source_name, "url": source_url}
        evidence["source_kind"] = "controlled_local" if args.mode == "controlled" else "live_public"
        with tempfile.TemporaryDirectory(prefix="portable-acceptance-", dir=args.evidence_dir) as directory:
            root = Path(directory)
            private = root / "private-data"
            private.mkdir()
            cwd = root / "isolated-cwd"
            cwd.mkdir()
            unpacked = root / "unpacked"
            verify_package(args.archive, args.checksum, args.manifest)
            evidence["package_verification"] = "passed"
            with zipfile.ZipFile(args.archive) as package:
                package.extractall(unpacked)
            executable = unpacked / PRODUCT / f"{PRODUCT}.exe"
            if not executable.is_file():
                raise AcceptanceError("解压后的 onedir 缺少主程序")
            evidence["executable_sha256"] = sha256_file(executable)
            evidence["executable_source"] = "extracted-from-verified-zip"
            build_info = json.loads(
                executable.with_name("BUILD-INFO.json").read_text(encoding="utf-8"))
            packaged_version = BuildVersion(
                commit=build_info["commit"],
                channel=build_info["release_channel"],
                candidate=build_info.get("release_candidate"),
                base_version=build_info.get("base_version"),
            )
            expected_window_title = packaged_version.as_dict()["window_title"]
            evidence["package_version_identity"] = {
                "version": build_info["version"],
                "base_version": build_info["base_version"],
                "release_channel": build_info["release_channel"],
                "commit": build_info["commit"],
                "expected_window_title": expected_window_title,
            }
            environment, variables = isolated_environment(private)
            evidence["environment_allowlist"] = variables
            evidence["isolation_strategy"] = "allowlisted_environment_and_absolute_isolated_paths"
            dependency_output = run_application(
                executable, ["--tray-dependencies"], environment, cwd, evidence, args.timeout,
            )
            try:
                dependencies = json.loads(dependency_output.strip())
            except json.JSONDecodeError as error:
                raise AcceptanceError("构建后托盘依赖诊断没有返回 JSON") from error
            if not all(dependencies.get(key) is True for key in ("pystray", "pillow", "importable")):
                raise AcceptanceError(f"构建后托盘依赖实际导入失败：{dependencies}")
            evidence["tray_dependencies"] = dependencies
            config_file = private / "user_config.json"
            evidence["resolved_home"] = str(private.resolve())
            evidence["resolved_config"] = str(config_file.resolve())
            config_file.write_text(
                json.dumps(initial_config(args.keyword), ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            if args.require_windows_gui:
                start_and_close_windows_gui(
                    executable, environment, cwd, evidence, args.timeout, "initial",
                    expected_title=expected_window_title)
            config_arguments = ["--config", str(config_file)]
            run_application(
                executable, [*config_arguments, "--add-source", source_name, source_url],
                environment, cwd, evidence, args.timeout,
            )
            if args.mode == "live":
                evidence["live_public_source"] = "attempted"
            crawl_output = run_application(
                executable, [*config_arguments, "--crawl-once"], environment, cwd, evidence, args.timeout,
            )
            match = re.search(r"本次新增 (\d+) 条；本次初始化采集器 (\d+) 个", crawl_output)
            if not match:
                raise AcceptanceError("无法从构建后 CLI 确认采集计数")
            new_count, crawler_count = map(int, match.groups())
            valid_count = new_count == 1 if args.mode == "controlled" else new_count >= 1
            if crawler_count != 1 or not valid_count:
                raise AcceptanceError(
                    f"核心流程来源/新增计数不合格：来源={crawler_count}，新增={new_count}")
            evidence["crawl"] = {"new_count": new_count, "total_crawlers": crawler_count}
            history_output = run_application(
                executable, [*config_arguments, "--history"], environment, cwd, evidence, args.timeout,
            )
            history_match = re.search(r"历史结果共 (\d+) 条", history_output)
            if not history_match:
                raise AcceptanceError("无法从重启后的构建后 CLI 确认历史总数")
            total = int(history_match.group(1))
            titles = [line.split(" | ", 1)[0] for line in history_output.splitlines()[1:] if line.strip()]
            expected_notice_title = NOTICE_TITLE if args.mode == "controlled" else args.keyword
            title_found = (expected_notice_title in titles if args.mode == "controlled"
                           else any(args.keyword in title for title in titles))
            if total < 1 or not title_found:
                raise AcceptanceError(f"重启后历史保留失败：total={total}, titles={titles}")
            evidence["history_restart"] = {"total": total, "titles": titles}
            if args.require_windows_gui:
                start_and_close_windows_gui(
                    executable, environment, cwd, evidence, args.timeout, "restart",
                    expected_title=expected_window_title)
                post_gui_output = run_application(
                    executable, [*config_arguments, "--history"], environment, cwd, evidence, args.timeout,
                )
                post_gui_match = re.search(r"历史结果共 (\d+) 条", post_gui_output)
                post_gui_titles = [
                    line.split(" | ", 1)[0] for line in post_gui_output.splitlines()[1:] if line.strip()
                ]
                post_gui_total = int(post_gui_match.group(1)) if post_gui_match else -1
                post_gui_title_found = (
                    NOTICE_TITLE in post_gui_titles if args.mode == "controlled"
                    else any(args.keyword in title for title in post_gui_titles)
                )
                if post_gui_total != total or not post_gui_title_found:
                    raise AcceptanceError("GUI 重启后的新 CLI 进程未能再次确认历史保留")
                evidence["history_after_gui_restart"] = {
                    "total": post_gui_total, "titles": post_gui_titles,
                }
                evidence["windows_gui_acceptance"] = "passed"
                if args.mode == "live":
                    evidence["full_issue_3_acceptance"] = "passed"
            if source:
                if source.requests != ["/notices"]:
                    raise AcceptanceError(f"受控来源请求次数异常：{source.requests}")
                evidence["controlled_source_requests"] = list(source.requests)
            else:
                evidence["live_public_source"] = "passed"
            evidence["status"] = "passed"
    finally:
        if source:
            source.close()
    return evidence


def parser():
    command = argparse.ArgumentParser(description=__doc__)
    command.add_argument("--archive", type=Path, required=True)
    command.add_argument("--checksum", type=Path)
    command.add_argument("--manifest", type=Path)
    command.add_argument("--evidence-dir", type=Path, required=True)
    command.add_argument("--mode", choices=("controlled", "live"), default="controlled")
    command.add_argument("--source-url", help="仅 live：显式 HTTPS 公开来源列表页")
    command.add_argument("--source-name", default="真实公开来源（workflow_dispatch 显式验收）")
    command.add_argument("--keyword", default="无人机")
    command.add_argument("--timeout", type=float, default=120)
    command.add_argument("--require-windows-gui", action="store_true",
                         help="同时要求真实 Windows GUI 启动/关闭；缺少此步骤不算完整 #3 验收")
    return command


def main(argv=None):
    args = parser().parse_args(argv)
    args.archive = args.archive.resolve()
    args.checksum = (args.checksum or Path(str(args.archive) + ".sha256")).resolve()
    args.manifest = (args.manifest or Path(str(args.archive) + ".manifest.json")).resolve()
    args.evidence_dir = args.evidence_dir.resolve()
    args.evidence_dir.mkdir(parents=True, exist_ok=True)
    evidence = {
        "schema_version": 1,
        "issue": 3,
        "mode": args.mode,
        "scope": "packaged-cli-core-flow",
        "status": "running",
        "started_at": utc_now(),
        "package_verification": "not_run",
        "windows_gui_acceptance": "required" if args.require_windows_gui else "not_requested",
        "full_issue_3_acceptance": (
            "not_passed_live_pending" if args.mode == "controlled"
            else "running" if args.require_windows_gui else "not_passed_windows_gui_pending"
        ),
        "external_network": "not_used" if args.mode == "controlled" else "explicit_live_public_source",
        "live_public_source": "not_requested" if args.mode == "controlled" else "not_run",
        "application_processes": [],
    }
    output = args.evidence_dir / ("controlled-core-flow.json" if args.mode == "controlled" else "live-public-source.json")
    try:
        if args.require_windows_gui and os.name != "nt":
            raise AcceptanceError("--require-windows-gui 只能在 Windows 上执行")
        run_core_flow(args, evidence)
    except Exception as error:
        evidence["status"] = "failed"
        if args.mode == "live" and evidence["live_public_source"] != "not_run":
            evidence["live_public_source"] = "failed"
        evidence["full_issue_3_acceptance"] = "not_passed"
        evidence["error"] = {
            "type": type(error).__name__, "message": str(error),
            "traceback": traceback.format_exc(),
        }
        evidence["completed_at"] = utc_now()
        output.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"错误：{error}", file=sys.stderr)
        return 1
    evidence["completed_at"] = utc_now()
    output.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({
        "status": evidence["status"], "scope": evidence["scope"],
        "windows_gui_acceptance": evidence["windows_gui_acceptance"],
        "full_issue_3_acceptance": evidence["full_issue_3_acceptance"],
        "evidence": str(output),
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
