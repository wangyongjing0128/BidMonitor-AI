"""Issue #5 的真实 Tk GUI 冒烟；保留 Issue #2 全流程与 Windows 缩放证据。

默认模式只在 Windows 10/11 上运行，并要求系统实际 DPI 与 --scale 一致。
--functional-only 仅用于其他桌面环境调试，永远不会把结果记为 Windows 验收。
业务结果只通过 DesktopApplication Interface 查询；采集与通知 Adapter 均无网络。
"""
import argparse
import ctypes
import hashlib
import json
import logging
import os
import platform
import sys
import tempfile
import threading
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path

from apps.desktop.bidmonitor_desktop.application import DesktopApplication
from apps.desktop.bidmonitor_desktop.storage.storage import BidInfo


SOURCE_NAME = "确定性 UI 来源"
SOURCE_URL = "https://example.test/notices"
NOTICE_TITLES = ("无人机巡检服务采购公告", "无人机设备采购公告")


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def walk_widgets(widget):
    yield widget
    for child in widget.winfo_children():
        yield from walk_widgets(child)


def visible_text(widget, root):
    for option in ("text", "label"):
        try:
            value = str(widget.cget(option))
            if value:
                return value
        except Exception:
            pass
    try:
        variable = str(widget.cget("textvariable"))
        if variable:
            return str(root.getvar(variable))
    except Exception:
        pass
    return ""


def find_by_text(root, text, classes):
    matches = [
        widget for widget in walk_widgets(root)
        if isinstance(widget, classes) and visible_text(widget, root) == text
    ]
    if len(matches) != 1:
        raise AssertionError(f"可见控件 {text!r} 应恰好有一个，实际 {len(matches)} 个")
    return matches[0]


def find_toplevel(root, title):
    import tkinter as tk
    matches = [
        widget for widget in walk_widgets(root)
        if isinstance(widget, tk.Toplevel) and widget.winfo_exists() and widget.title() == title
    ]
    if len(matches) != 1:
        raise AssertionError(f"窗口 {title!r} 应恰好有一个，实际 {len(matches)} 个")
    return matches[0]


class ControlledCrawler:
    name = SOURCE_NAME
    last_status = "ok"
    last_error = ""

    def __init__(self):
        self.calls = 0
        self.blocking_started = threading.Event()

    def crawl(self, stop_event=None):
        self.calls += 1
        if self.calls == 1:
            return [self.notice(1)]
        if self.calls == 2:
            self.blocking_started.set()
            if stop_event is not None:
                stop_event.wait(10)
            return []
        if self.calls == 3:
            return [self.notice(2)]
        if self.calls == 4:
            self.last_status = "partial"
            self.last_error = "只读取到部分公告"
            return []
        self.last_status = "fetch_failed"
        self.last_error = "确定性 UI 实时失败"
        return None

    @staticmethod
    def notice(number):
        return BidInfo(
            title=NOTICE_TITLES[number - 1],
            url=f"https://example.test/notices/{number}",
            publish_date="2026-12-29",
            source=SOURCE_NAME,
        )


class SmokeCredentialStore:
    """Process-local test Adapter; never touches Windows or developer credentials."""

    def __init__(self):
        self.values = {}

    def read(self, secret_id):
        return self.values.get(secret_id)

    def write(self, secret_id, value):
        self.values[secret_id] = value

    def delete(self, secret_id):
        self.values.pop(secret_id, None)


class NoNetworkNotifications:
    """保持生产通知调用边界，但绝不访问外部服务。"""

    def __init__(self):
        self.calls = 0

    def __call__(self, storage, log_callback=None):
        return self

    def send_pending(self, config, stop_event=None):
        self.calls += 1


class GuiSmoke:
    def __init__(self, root, view, application, crawler, notifications, args, evidence):
        import tkinter as tk
        from tkinter import ttk

        self.tk = tk
        self.ttk = ttk
        self.root = root
        self.view = view
        self.application = application
        self.crawler = crawler
        self.notifications = notifications
        self.args = args
        self.evidence = evidence
        self.finished = False
        self.screenshot_number = 0
        self.deadline = time.monotonic() + args.timeout

    def schedule(self, callback, delay=50):
        def guarded():
            if self.finished:
                return
            try:
                callback()
            except Exception as error:
                self.fail(error)
        self.root.after(delay, guarded)

    def wait_until(self, predicate, callback, description):
        def poll():
            if predicate():
                callback()
            elif time.monotonic() > self.deadline:
                raise AssertionError(f"等待超时：{description}")
            else:
                self.schedule(poll, 50)
        self.schedule(poll)

    def checkpoint(self, name, **details):
        self.evidence["actions"].append({"name": name, "status": "passed", **details})

    def reveal(self, widget):
        """通过真实 Canvas 滚动使控件进入视口，再记录其可见几何。"""
        self.root.update_idletasks()
        canvas = getattr(widget, "master", None)
        while canvas is not None and not isinstance(canvas, self.tk.Canvas):
            canvas = getattr(canvas, "master", None)
        if canvas is not None:
            bbox = canvas.bbox("all")
            if bbox:
                content_top = widget.winfo_rooty() - canvas.winfo_rooty() + canvas.canvasy(0)
                if (widget.winfo_rooty() < canvas.winfo_rooty() or
                        widget.winfo_rooty() + widget.winfo_height() >
                        canvas.winfo_rooty() + canvas.winfo_height()):
                    canvas.yview_moveto(max(0.0, (content_top - 20) / max(1, bbox[3])))
                    self.root.update_idletasks()
            left = max(widget.winfo_rootx(), canvas.winfo_rootx())
            top = max(widget.winfo_rooty(), canvas.winfo_rooty())
            right = min(widget.winfo_rootx() + widget.winfo_width(),
                        canvas.winfo_rootx() + canvas.winfo_width())
            bottom = min(widget.winfo_rooty() + widget.winfo_height(),
                         canvas.winfo_rooty() + canvas.winfo_height())
            visible = right > left and bottom > top
        else:
            visible = bool(widget.winfo_ismapped() and widget.winfo_width() > 0 and widget.winfo_height() > 0)
        geometry = {
            "text": visible_text(widget, self.root),
            "x": widget.winfo_rootx(), "y": widget.winfo_rooty(),
            "width": widget.winfo_width(), "height": widget.winfo_height(),
            "visible_in_scroll_viewport": visible,
        }
        self.evidence["controls"].append(geometry)
        if not visible:
            raise AssertionError(f"关键控件未进入可视区域：{geometry['text']}")
        return geometry

    def activate(self, widget):
        self.reveal(widget)
        widget.invoke()
        self.root.update_idletasks()

    def button(self, text, parent=None):
        return find_by_text(parent or self.root, text, (self.tk.Button, self.ttk.Button))

    def visible_label(self, *fragments):
        matches = [
            widget for widget in walk_widgets(self.root)
            if isinstance(widget, (self.tk.Label, self.ttk.Label)) and
            all(fragment in visible_text(widget, self.root) for fragment in fragments)
        ]
        if len(matches) != 1:
            raise AssertionError(f"状态文本 {fragments!r} 应恰好有一个可见标签，实际 {len(matches)} 个")
        return self.reveal(matches[0])

    def capture(self, name):
        from PIL import ImageGrab
        self.root.update_idletasks()
        self.screenshot_number += 1
        filename = f"{self.screenshot_number:02d}-{name}.png"
        path = Path(self.args.evidence_dir) / filename
        bounds = (
            self.root.winfo_rootx(), self.root.winfo_rooty(),
            self.root.winfo_rootx() + self.root.winfo_width(),
            self.root.winfo_rooty() + self.root.winfo_height(),
        )
        image = ImageGrab.grab(bbox=bounds, all_screens=True)
        if all(low == high for low, high in image.getextrema()):
            raise AssertionError("截图为纯色，可能存在非交互桌面或采集失败，不作为 GUI 证据")
        image.save(path)
        self.evidence["screenshots"].append({
            "path": filename,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        })

    def start(self):
        actual_dpi = windows_window_dpi(self.root) if os.name == "nt" else None
        self.evidence["actual_dpi"] = actual_dpi
        if not self.args.functional_only:
            expected_dpi = self.args.scale * 96 // 100
            if actual_dpi != expected_dpi:
                raise AssertionError(
                    f"Windows 实际 DPI 为 {actual_dpi}，{self.args.scale}% 缩放要求 {expected_dpi}；"
                    "请调整系统显示缩放并重新登录后运行")
        width = min(720, max(640, self.root.winfo_screenwidth() - 40))
        height = min(920, max(600, self.root.winfo_screenheight() - 80))
        self.root.geometry(f"{width}x{height}+0+0")
        self.root.update_idletasks()
        self.evidence["window"] = {
            "width": self.root.winfo_width(), "height": self.root.winfo_height(),
            "screen_width": self.root.winfo_screenwidth(),
            "screen_height": self.root.winfo_screenheight(),
            "tk_scaling": float(self.root.tk.call("tk", "scaling")),
        }
        self.capture("ready")
        self.schedule(self.save_secret_through_gui, 150)

    def save_secret_through_gui(self):
        secret = "ci-gui-ai-key-not-a-real-credential"
        entries = [widget for widget in walk_widgets(self.root)
                   if isinstance(widget, self.ttk.Entry)
                   and str(widget.cget("textvariable")) == str(self.view.ai_key_var)]
        assert len(entries) == 1
        entries[0].delete(0, self.tk.END)
        entries[0].insert(0, secret)
        save_button = self.button("保存 AI 配置")
        self.reveal(save_button)
        self.activate(save_button)
        assert secret not in self.application.config_file.read_text(encoding="utf-8")
        assert self.application.load_config()["ai"]["api_key"] == secret
        derived = "ci-derived-signature-not-a-real-credential"
        self.view.log(f"Authorization: Bearer {secret}")
        logging.getLogger("credential-smoke").error(f"Signature={derived}")
        log_text = self.application.log_file.read_text(encoding="utf-8")
        assert secret not in log_text
        assert derived not in log_text
        self.checkpoint("GUI 新 AI Key 经 Module 进入隔离凭据 Adapter，日志保持遮蔽")
        self.capture("credential-saved")
        self.schedule(self.run_empty_source, 150)

    def run_empty_source(self):
        self.activate(self.button("🔍 立即检索"))
        self.wait_until(
            lambda: str(self.button("🔍 立即检索").cget("state")) == "normal",
            self.empty_source_finished, "空来源配置错误已显示且控件恢复")

    def empty_source_finished(self):
        assert self.crawler.calls == 0
        self.visible_label("没有有效的采集来源", "网站源管理")
        self.checkpoint("GUI 空来源启动前配置错误可见", crawler_calls=self.crawler.calls)
        self.capture("empty-source-error")
        self.schedule(self.open_source_manager)

    def open_source_manager(self):
        self.schedule(self.complete_source_manager, 150)
        self.activate(self.button("⚙️ 管理监控网站 (内置/自定义)"))
        config = self.application.load_config()
        assert config["custom_sites"] == [{"name": SOURCE_NAME, "url": SOURCE_URL}]
        assert config["enabled_sites"] == []
        source_status = self.application.source_status()
        assert source_status["registered_count"] == 1
        assert source_status["verified_count"] == 0
        self.visible_label("已登记来源 1 个", "已验证来源 0 个")
        self.checkpoint("GUI 保存一个来源并区分未验证状态", source=SOURCE_URL)
        self.capture("source-saved")
        self.schedule(self.run_success)

    def complete_source_manager(self):
        dialog = find_toplevel(self.root, "网站源管理")
        # 保留原有操作和断言，同时记录同弹窗其他关键操作的真实几何。
        self.reveal(self.button("✅ 全选", dialog))
        self.reveal(self.button("❌ 取消全选", dialog))
        self.reveal(self.button("取消", dialog))
        notebooks = [w for w in walk_widgets(dialog) if isinstance(w, self.ttk.Notebook)]
        assert len(notebooks) == 1
        notebook = notebooks[0]
        for tab in notebook.tabs():
            if notebook.tab(tab, "text") == "自定义网站":
                notebook.select(tab)
                break
        else:
            raise AssertionError("找不到“自定义网站”页")
        self.root.update_idletasks()
        self.reveal(self.button("✏️ 编辑", dialog))
        self.reveal(self.button("❌ 删除", dialog))
        self.schedule(self.complete_custom_source, 150)
        self.activate(self.button("➕ 添加", dialog))
        self.activate(self.button("保存并关闭", dialog))

    def complete_custom_source(self):
        dialog = find_toplevel(self.root, "自定义网站")
        entries = [w for w in walk_widgets(dialog) if isinstance(w, (self.tk.Entry, self.ttk.Entry))]
        assert len(entries) == 2
        for entry, value in zip(entries, (SOURCE_NAME, SOURCE_URL)):
            entry.delete(0, self.tk.END)
            entry.insert(0, value)
        self.reveal(self.button("取消", dialog))
        self.activate(self.button("确定", dialog))

    def run_success(self):
        self.activate(self.button("🔍 立即检索"))
        self.wait_until(
            lambda: self.crawler.calls == 1 and str(self.button("🔍 立即检索").cget("state")) == "normal",
            self.success_finished, "首次单次采集完成")

    def success_finished(self):
        total, rows = self.application.query_history()
        assert total == 1 and rows[0]["title"] == NOTICE_TITLES[0]
        status = self.application.source_status()
        assert status["verified_count"] == 1
        self.first_verified_at = status["sources"][0]["last_verified_at"]
        assert self.first_verified_at
        self.visible_label("最近验证：", self.first_verified_at)
        self.checkpoint("GUI 单次采集、最近验证时间可见并由 Interface 查看结果", history_total=total)
        self.capture("first-result")
        self.schedule(self.run_stop)

    def run_stop(self):
        self.activate(self.button("🔍 立即检索"))
        self.wait_until(self.crawler.blocking_started.is_set, self.stop_active_run, "阻塞来源已开始")

    def stop_active_run(self):
        self.activate(self.button("■ 停止"))
        self.wait_until(
            lambda: str(self.button("🔍 立即检索").cget("state")) == "normal",
            self.stop_finished, "停止后运行控件恢复")

    def stop_finished(self):
        total, _ = self.application.query_history()
        assert self.crawler.calls == 2 and total == 1
        self.checkpoint("GUI 停止运行且控件恢复", history_total=total)
        self.capture("stopped")
        self.schedule(self.run_exception)

    def run_exception(self):
        self.activate(self.button("🔍 立即检索"))
        self.wait_until(
            lambda: str(self.button("🔍 立即检索").cget("state")) == "normal",
            self.exception_finished, "异常后运行控件恢复")

    def exception_finished(self):
        status_labels = [
            visible_text(w, self.root) for w in walk_widgets(self.root)
            if isinstance(w, (self.tk.Label, self.ttk.Label))
        ]
        if not any("检索失败" in text for text in status_labels):
            raise AssertionError("Adapter 异常后界面未显示“检索失败”状态")
        self.checkpoint("GUI 异常状态可见且控件恢复")
        self.capture("exception")
        self.schedule(self.run_recovery)

    def run_recovery(self):
        self.activate(self.button("🔍 立即检索"))
        self.wait_until(
            lambda: self.crawler.calls == 3 and str(self.button("🔍 立即检索").cget("state")) == "normal",
            self.recovery_finished, "异常后的再次采集完成")

    def recovery_finished(self):
        total, _ = self.application.query_history()
        assert total == 2
        self.latest_verified_at = self.application.source_status()["sources"][0]["last_verified_at"]
        assert self.latest_verified_at
        self.checkpoint("异常后无需重启即可再次采集", history_total=total)
        self.schedule(self.run_partial)

    def run_partial(self):
        self.activate(self.button("🔍 立即检索"))
        self.wait_until(
            lambda: self.crawler.calls == 4 and str(self.button("🔍 立即检索").cget("state")) == "normal",
            self.partial_finished, "部分采集状态已显示")

    def partial_finished(self):
        status = self.application.source_status()
        assert status["collection_state"] == "partial"
        assert status["verified_count"] == 1
        assert status["sources"][0]["last_verified_at"] == self.latest_verified_at
        self.visible_label("最近部分采集 1 个")
        self.visible_label("只读取到部分公告")
        self.checkpoint("GUI 部分采集及不完整结果提示可见")
        self.capture("partial-source")
        self.schedule(self.run_source_failure)

    def run_source_failure(self):
        self.activate(self.button("🔍 立即检索"))
        self.wait_until(
            lambda: self.crawler.calls == 5 and str(self.button("🔍 立即检索").cget("state")) == "normal",
            self.source_failure_finished, "实时来源失败状态已显示")

    def source_failure_finished(self):
        status = self.application.source_status()
        assert status["collection_state"] == "failed"
        assert status["verified_count"] == 1
        assert status["sources"][0]["last_verified_at"] == self.latest_verified_at
        self.visible_label("最近来源失败 1 个")
        self.visible_label("确定性 UI 实时失败", self.latest_verified_at)
        self.checkpoint("GUI 实时失败可见且不刷新最近验证时间")
        self.capture("source-failure")
        self.schedule(self.open_history)

    def open_history(self):
        menu = self.root.nametowidget(self.root.cget("menu"))
        for index in range(menu.index("end") + 1):
            if menu.type(index) == "command" and menu.entrycget(index, "label") == "历史结果":
                menu.invoke(index)
                break
        else:
            raise AssertionError("找不到“历史结果”菜单")
        self.schedule(self.verify_history, 200)

    def verify_history(self):
        dialog = find_toplevel(self.root, "历史结果 · 查询与导出")
        trees = [w for w in walk_widgets(dialog) if isinstance(w, self.ttk.Treeview)]
        assert len(trees) == 1
        visible_values = [trees[0].item(item, "values") for item in trees[0].get_children()]
        titles = {str(values[0]) for values in visible_values if values}
        assert set(NOTICE_TITLES).issubset(titles)
        self.checkpoint("历史窗口可见两条采集结果", visible_titles=sorted(titles))
        self.capture("history")
        total, rows = self.application.query_history()
        self.evidence["history"] = {"total": total, "titles": [row["title"] for row in rows]}
        self.evidence["notification_adapter_calls"] = self.notifications.calls
        self.evidence["status"] = "passed"
        self.evidence["windows_acceptance"] = (
            "not_run_functional_only" if self.args.functional_only else f"scale_{self.args.scale}_passed")
        self.finish(0)

    def fail(self, error):
        self.evidence["status"] = "failed"
        self.evidence["windows_acceptance"] = "not_passed"
        self.evidence["error"] = {"type": type(error).__name__, "message": str(error),
                                  "traceback": traceback.format_exc()}
        try:
            self.capture("failure")
        except Exception as capture_error:
            self.evidence["screenshot_error"] = str(capture_error)
        self.finish(1)

    def finish(self, exit_code):
        if self.finished:
            return
        self.finished = True
        self.exit_code = exit_code
        self.evidence["completed_at"] = utc_now()
        self.root.after_idle(self.root.destroy)


def windows_window_dpi(root):
    if os.name != "nt":
        return None
    get_dpi = ctypes.windll.user32.GetDpiForWindow
    get_dpi.argtypes = [ctypes.c_void_p]
    get_dpi.restype = ctypes.c_uint
    return int(get_dpi(ctypes.c_void_p(root.winfo_id())))


def prepare_windows_dpi_awareness():
    if os.name != "nt":
        return
    # PER_MONITOR_AWARE_V2; must be set before Tk creates its first window.
    try:
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except (AttributeError, OSError):
        pass


def initial_config():
    return {
        "keywords": "无人机", "exclude": "", "must_contain": "",
        "interval": 20, "enabled_sites": [], "custom_sites": [],
        "use_selenium": False,
        "contacts": [{"name": "UI 测试联系人", "enabled": True,
                      "email": {"address": "ui-smoke@example.test"}}],
        "email_enabled": True, "sms_enabled": False,
        "wechat_enabled": False, "voice_enabled": False,
        "ai": {"enable": False, "base_url": "", "api_key": "", "model": ""},
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scale", type=int, choices=(100, 150), required=True)
    parser.add_argument("--evidence-dir", type=Path, required=True)
    parser.add_argument("--timeout", type=float, default=45)
    parser.add_argument("--functional-only", action="store_true",
                        help="非 Windows 桌面调试；结果不算 Windows 缩放验收")
    args = parser.parse_args(argv)
    if os.name != "nt" and not args.functional_only:
        parser.error("Windows 验收必须在 Windows 10/11 运行；其他桌面只能显式使用 --functional-only")
    args.evidence_dir.mkdir(parents=True, exist_ok=True)
    prepare_windows_dpi_awareness()
    evidence = {
        "schema_version": 2, "issue": 5,
        "mode": "functional_only" if args.functional_only else "windows_gui_acceptance",
        "status": "running", "windows_acceptance": "not_run",
        "requested_scale_percent": args.scale, "platform": platform.platform(),
        "python": sys.version, "started_at": utc_now(), "actions": [],
        "controls": [], "screenshots": [],
        "external_effects": {
            "network": "none; deterministic crawler",
            "notifications": "none; in-memory no-network Adapter",
            "credentials": "process-local isolated Adapter only; no OS/private credential reads",
            "ai": False,
        },
    }
    evidence_path = args.evidence_dir / f"gui-smoke-{args.scale}.json"

    def write_evidence():
        evidence_path.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")

    with tempfile.TemporaryDirectory(prefix="isolated-data-", dir=args.evidence_dir) as directory:
        crawler = ControlledCrawler()
        notifications = NoNetworkNotifications()
        credentials = SmokeCredentialStore()
        factory_calls = []

        def crawler_factory(config):
            factory_calls.append(config)
            if len(factory_calls) == 3:
                raise RuntimeError("确定性 GUI Adapter 异常")
            return [crawler]

        application = DesktopApplication(
            home=Path(directory), crawler_factory=crawler_factory,
            notification_factory=notifications,
            credential_store=credentials,
        )
        application.save_config(initial_config())
        from apps.desktop.bidmonitor_desktop.gui import MonitorGUI
        view = MonitorGUI(application=application)
        smoke = GuiSmoke(view.root, view, application, crawler, notifications, args, evidence)
        try:
            smoke.schedule(smoke.start, 100)
            view.root.mainloop()
            exit_code = getattr(smoke, "exit_code", 1)
        except Exception as error:
            evidence["status"] = "failed"
            evidence["windows_acceptance"] = "not_passed"
            evidence["error"] = {"type": type(error).__name__, "message": str(error),
                                 "traceback": traceback.format_exc()}
            exit_code = 1
        finally:
            application.close()
            # Windows cannot remove the isolated directory while GUI log handlers
            # still own output_log.txt. This script owns this process's handlers.
            root_logger = logging.getLogger()
            for handler in root_logger.handlers[:]:
                root_logger.removeHandler(handler)
                try:
                    handler.close()
                except Exception:
                    pass
        write_evidence()
    print(json.dumps({"status": evidence["status"],
                      "windows_acceptance": evidence["windows_acceptance"],
                      "evidence": str(evidence_path)}, ensure_ascii=False))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
