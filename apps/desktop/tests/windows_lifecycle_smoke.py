"""Issue #13 真实 Windows 生命周期黑盒；非 Windows 只能显式功能调试。

Windows 默认使用真实 pystray 后端和 HKCU 的 BidMonitor 专用 Run 值。
托盘菜单通过 SystemTray.show()/quit() 这一与菜单相同的公共回调入口触发；
不宣称自动化了操作系统通知区域的鼠标点击。所有业务结果经 DesktopApplication 查询。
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
from unittest import mock

from apps.desktop.bidmonitor_desktop.application import DesktopApplication
from apps.desktop.bidmonitor_desktop.utils.system import AutoStart, SystemTray
from apps.desktop.tests.windows_gui_smoke import (
    NoNetworkNotifications, find_by_text, find_toplevel, visible_text,
    prepare_windows_dpi_awareness, walk_widgets, windows_window_dpi,
)


def utc_now():
    return datetime.now(timezone.utc).isoformat()


class BlockingCrawler:
    name = "生命周期隔离来源"
    last_status = "ok"
    last_error = ""

    def __init__(self):
        self.started = threading.Event()

    def crawl(self, stop_event=None):
        self.started.set()
        if stop_event is not None:
            stop_event.wait(10)
        return []


class FunctionalTray:
    """仅供 --functional-only；从不构成 Windows 托盘证据。"""

    def __init__(self):
        self.running = False
        self.stopping = False
        self.starts = 0
        self.on_show = None
        self.on_quit = None

    def set_callbacks(self, on_show, on_quit):
        self.on_show = on_show
        self.on_quit = on_quit

    def start(self):
        self.starts += 1
        self.running = True
        self.stopping = False
        return True

    def stop(self):
        self.stopping = True
        self.running = False

    def update_title(self, title):
        pass

    def show(self):
        if self.on_show:
            self.on_show()

    def quit(self):
        self.stop()
        if self.on_quit:
            self.on_quit()


class UnavailableTray(FunctionalTray):
    def start(self):
        self.starts += 1
        self.running = False
        raise RuntimeError("确定性托盘不可用")


class FunctionalAutoStart:
    def __init__(self):
        self.value = None

    def read(self):
        return self.value

    def set_enabled(self, enabled):
        self.value = '"functional-BidMonitor"' if enabled else None

    def restore(self, value):
        self.value = value


def send_wm_close(root):
    """Windows 发送真实 WM_CLOSE；功能调试调用 Tk 已注册的同一协议命令。"""
    if os.name == "nt":
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.SendMessageTimeoutW.argtypes = [
            ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_size_t,
            ctypes.c_uint, ctypes.c_uint, ctypes.POINTER(ctypes.c_size_t),
        ]
        user32.SendMessageTimeoutW.restype = ctypes.c_size_t
        result = ctypes.c_size_t()
        sent = user32.SendMessageTimeoutW(
            ctypes.c_void_p(root.winfo_id()), 0x0010, 0, 0, 0x0003, 5000,
            ctypes.byref(result),
        )
        if not sent:
            raise AssertionError(f"WM_CLOSE 发送失败：Win32 {ctypes.get_last_error()}")
        return
    command = root.tk.call("wm", "protocol", root._w, "WM_DELETE_WINDOW")
    if not command:
        raise AssertionError("Tk 根窗口没有 WM_DELETE_WINDOW 协议")
    root.tk.call(command)


def capture(root, widget, evidence_dir, evidence, name):
    from PIL import ImageGrab
    root.update_idletasks()
    filename = f"{len(evidence['screenshots']) + 1:02d}-{name}.png"
    path = evidence_dir / filename
    bounds = (
        widget.winfo_rootx(), widget.winfo_rooty(),
        widget.winfo_rootx() + widget.winfo_width(),
        widget.winfo_rooty() + widget.winfo_height(),
    )
    image = ImageGrab.grab(bbox=bounds, all_screens=True)
    if all(low == high for low, high in image.getextrema()):
        raise AssertionError("截图为纯色，不作为 GUI 证据")
    image.save(path)
    evidence["screenshots"].append({
        "path": filename, "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "width": image.width, "height": image.height,
    })
    return path


def reveal(root, widget, evidence):
    import tkinter as tk
    root.update_idletasks()
    canvas = getattr(widget, "master", None)
    while canvas is not None and not isinstance(canvas, tk.Canvas):
        canvas = getattr(canvas, "master", None)
    if canvas is not None:
        bbox = canvas.bbox("all")
        if bbox:
            content_top = widget.winfo_rooty() - canvas.winfo_rooty() + canvas.canvasy(0)
            if (widget.winfo_rooty() < canvas.winfo_rooty() or
                    widget.winfo_rooty() + widget.winfo_height() >
                    canvas.winfo_rooty() + canvas.winfo_height()):
                canvas.yview_moveto(max(0.0, (content_top - 20) / max(1, bbox[3])))
                root.update_idletasks()
    left, top = widget.winfo_rootx(), widget.winfo_rooty()
    right, bottom = left + widget.winfo_width(), top + widget.winfo_height()
    if canvas is not None:
        view_left, view_top = canvas.winfo_rootx(), canvas.winfo_rooty()
        view_right = view_left + canvas.winfo_width()
        view_bottom = view_top + canvas.winfo_height()
    else:
        toplevel = widget.winfo_toplevel()
        view_left, view_top = toplevel.winfo_rootx(), toplevel.winfo_rooty()
        view_right = view_left + toplevel.winfo_width()
        view_bottom = view_top + toplevel.winfo_height()
    fully_visible = (left >= view_left and top >= view_top and
                     right <= view_right and bottom <= view_bottom)
    geometry = {
        "text": str(widget.cget("text")), "width": widget.winfo_width(),
        "height": widget.winfo_height(), "mapped": bool(widget.winfo_ismapped()),
        "fully_visible_in_viewport": fully_visible,
    }
    evidence["controls"].append(geometry)
    if (not geometry["mapped"] or geometry["width"] <= 1 or
            geometry["height"] <= 1 or not fully_visible):
        raise AssertionError(f"关键控件不在完整可视区域：{geometry}")
    return geometry


def button(root, text):
    import tkinter as tk
    from tkinter import ttk
    return find_by_text(root, text, (tk.Button, ttk.Button))


def checkbutton(root, text, parent=None):
    import tkinter as tk
    from tkinter import ttk
    return find_by_text(parent or root, text, (tk.Checkbutton, ttk.Checkbutton))


def validate_close_control(dialog, widget, geometry):
    """高缩放下必须容纳完整文字行，9px 的残余按钮不能接受。"""
    import tkinter as tk
    import tkinter.font as tkfont
    from tkinter import ttk
    style_name = "TCheckbutton" if isinstance(widget, (tk.Checkbutton, ttk.Checkbutton)) else "TButton"
    font_spec = ttk.Style(dialog).lookup(style_name, "font")
    font = (tkfont.Font(root=dialog, font=font_spec) if font_spec else
            tkfont.nametofont("TkDefaultFont", root=dialog))
    linespace = font.metrics("linespace")
    minimum_height = max(20, linespace + 4) if style_name == "TCheckbutton" else max(30, linespace + 12)
    geometry.update({"font_linespace": linespace, "minimum_height": minimum_height})
    if geometry["height"] < minimum_height:
        raise AssertionError(f"关闭控件高度不足，文字可能不可见：{geometry}")


def verify_close_text_pixels(dialog, screenshot, controls):
    """直接检查截图中控件内部是否有跨足够高度的文字像素，而非只看 Tk 状态。"""
    from PIL import Image
    image = Image.open(screenshot).convert("L")
    origin_x, origin_y = dialog.winfo_rootx(), dialog.winfo_rooty()
    for widget, geometry in controls:
        left = widget.winfo_rootx() - origin_x + 2
        top = widget.winfo_rooty() - origin_y + 2
        right = widget.winfo_rootx() - origin_x + widget.winfo_width() - 2
        bottom = widget.winfo_rooty() - origin_y + widget.winfo_height() - 2
        if right <= left or bottom <= top:
            raise AssertionError(f"关闭控件截图裁剪为空：{geometry}")
        crop = image.crop((left, top, right, bottom))
        histogram = crop.histogram()
        total = max(1, crop.width * crop.height)
        background = next(
            value for value in range(255, -1, -1)
            if sum(histogram[value:]) >= total * 0.5
        )
        threshold = max(30, min(150, background - 60))
        pixels = crop.load()
        rows = [
            y for y in range(crop.height) for x in range(crop.width)
            if pixels[x, y] < threshold
        ]
        pixel_count = len(rows)
        vertical_span = max(rows) - min(rows) + 1 if rows else 0
        minimum_span = max(3, geometry["font_linespace"] // 3)
        geometry.update({
            "screenshot_text_pixels": pixel_count,
            "screenshot_text_vertical_span": vertical_span,
            "minimum_text_vertical_span": minimum_span,
        })
        if pixel_count < len(geometry["text"]) or vertical_span < minimum_span:
            raise AssertionError(f"关闭控件截图中没有完整文字像素：{geometry}")


def invoke_menu_entry(callback):
    """从非 Tk 线程进入同一菜单回调，验证队列而非后台直接调用 Tk。"""
    worker = threading.Thread(target=callback, name="TrayMenuTestEntry")
    worker.start()
    worker.join(5)
    if worker.is_alive():
        raise AssertionError("托盘菜单公共回调入口未在 5 秒内返回")


def label_containing(root, fragment):
    import tkinter as tk
    from tkinter import ttk
    matches = [
        widget for widget in walk_widgets(root)
        if isinstance(widget, (tk.Label, ttk.Label)) and fragment in visible_text(widget, root)
    ]
    if len(matches) != 1:
        raise AssertionError(f"包含 {fragment!r} 的可见状态标签应唯一，实际 {len(matches)} 个")
    return matches[0]


class Scenario:
    def __init__(self, view, application, crawler, args, evidence):
        self.view = view
        self.root = view.root
        self.application = application
        self.crawler = crawler
        self.args = args
        self.evidence = evidence
        self.deadline = time.monotonic() + args.timeout
        self.failure = None

    def schedule(self, callback, delay=60):
        def guarded():
            if self.failure is not None:
                return
            try:
                callback()
            except Exception as error:
                self.failure = error
                self.application.stop()
                try:
                    self.view.tray.stop()
                finally:
                    self.root.destroy()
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

    def start_monitor(self, next_step):
        self.root.update_idletasks()
        button(self.root, "▶ 启动监控").invoke()
        self.wait_until(self.crawler.started.is_set, next_step, "持续监控 Adapter 已开始")

    def close_with_choice(self, action, remember, next_step=None, screenshot=None):
        def complete_dialog():
            dialog = find_toplevel(self.root, "关闭窗口")
            remember_control = checkbutton(self.root, "记住本次关闭选择", dialog)
            tray_control = button(dialog, "后台到托盘")
            exit_control = button(dialog, "停止并退出")
            cancel = button(dialog, "取消")
            controls = []
            for control in (remember_control, tray_control, exit_control, cancel):
                geometry = reveal(self.root, control, self.evidence)
                validate_close_control(dialog, control, geometry)
                controls.append((control, geometry))
            if screenshot:
                path = capture(self.root, dialog, self.args.evidence_dir, self.evidence, screenshot)
                verify_close_text_pixels(dialog, path, controls)
            if remember:
                remember_control.invoke()
            action_control = tray_control if action == "tray" else exit_control
            if next_step:
                self.schedule(next_step, 180)
            action_control.invoke()

        self.schedule(complete_dialog, 150)
        send_wm_close(self.root)

    def run(self, first_step):
        self.schedule(first_step, 100)
        self.root.mainloop()
        if self.failure:
            raise self.failure


def initial_config():
    return {
        "keywords": "无人机", "exclude": "", "must_contain": "", "interval": 60,
        "enabled_sites": [],
        "custom_sites": [{"name": BlockingCrawler.name, "url": "https://example.test/lifecycle"}],
        "use_selenium": False,
        "contacts": [{"name": "生命周期 dummy", "enabled": True,
                      "email": {"address": "lifecycle@example.test"}}],
        "email_enabled": True, "sms_enabled": False,
        "wechat_enabled": False, "voice_enabled": False,
        "ai": {"enable": False, "base_url": "", "api_key": "", "model": ""},
    }


def cleanup_probe_autostart(autostart, confirmed_absent):
    """只有本次确实从 absent 开始才允许清理；拒绝/读取失败均不动既有值。"""
    if not confirmed_absent:
        return "skipped_precondition_not_met"
    if autostart.read() is not None:
        autostart.restore(None)
    if autostart.read() is not None:
        raise AssertionError("本次新增的 BidMonitor 自启动值清理失败")
    return "verified_absent"


def wait_idle(application):
    deadline = time.monotonic() + 5
    while application.lifecycle_status()["busy"] and time.monotonic() < deadline:
        time.sleep(0.02)
    if application.lifecycle_status()["busy"]:
        raise AssertionError(f"真正退出后 Module 仍未进入空闲状态：{application.lifecycle_status()}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scale", type=int, choices=(100, 150), required=True)
    parser.add_argument("--evidence-dir", type=Path, required=True)
    parser.add_argument("--timeout", type=float, default=60)
    parser.add_argument("--functional-only", action="store_true")
    args = parser.parse_args(argv)
    if os.name != "nt" and not args.functional_only:
        parser.error("Windows 生命周期验收只能在 Windows 10/11 运行")
    args.evidence_dir.mkdir(parents=True, exist_ok=True)
    prepare_windows_dpi_awareness()
    import tkinter as tk
    original_tk = tk.Tk
    if args.functional_only:
        def scaled_tk(*arguments, **kwargs):
            root = original_tk(*arguments, **kwargs)
            root.tk.call("tk", "scaling", (96 / 72) * args.scale / 100)
            return root
        tk.Tk = scaled_tk
    evidence = {
        "schema_version": 1, "issue": 13,
        "mode": "functional_only" if args.functional_only else "windows_lifecycle_acceptance",
        "status": "running", "windows_acceptance": "not_run",
        "requested_scale_percent": args.scale, "platform": platform.platform(),
        "python": sys.version, "started_at": utc_now(), "actions": [],
        "controls": [], "screenshots": [], "functional_tk_scaling": [],
        "menu_entry": "SystemTray.show()/quit() called from a dedicated non-Tk thread; OS tray mouse click not automated",
        "external_effects": {
            "network": "none; deterministic blocking crawler",
            "notifications": "none; no-network Adapter",
            "credentials": "none",
            "autostart": "in-memory functional Adapter" if args.functional_only else
                         "HKCU Run\\BidMonitor only; absent precondition; delete-on-cleanup",
            "other_run_values": "not read, not enumerated, not modified",
        },
    }
    output = args.evidence_dir / f"lifecycle-smoke-{args.scale}.json"
    temporary = tempfile.TemporaryDirectory(prefix="lifecycle-data-", dir=args.evidence_dir)
    views = []
    autostart = FunctionalAutoStart() if args.functional_only else AutoStart
    original_autostart = None

    def make_view(name, tray=None):
        crawler = BlockingCrawler()
        home = Path(temporary.name) / name
        app = DesktopApplication(
            home=home, crawler_factory=lambda config: [crawler],
            notification_factory=NoNetworkNotifications(),
            autostart_adapter=autostart,
        )
        app.save_config(initial_config())
        from apps.desktop.bidmonitor_desktop.gui import MonitorGUI
        view = MonitorGUI(application=app, tray_adapter=tray)
        views.append(view)
        view.root.geometry("720x920+0+0")
        view.root.update_idletasks()
        if args.functional_only:
            evidence["functional_tk_scaling"].append(float(view.root.tk.call("tk", "scaling")))
        if not args.functional_only:
            actual = windows_window_dpi(view.root)
            expected = args.scale * 96 // 100
            evidence.setdefault("window_dpi", []).append({"scenario": name, "actual_dpi": actual})
            if actual != expected:
                raise AssertionError(f"{name} 实际 DPI={actual}，要求={expected}")
        return view, app, crawler

    try:
        original_autostart = autostart.read()
        if original_autostart is not None:
            raise AssertionError(
                "运行前已存在 HKCU Run\\BidMonitor；为避免改动既有设置，本测试拒绝继续")
        evidence["autostart_precondition"] = "BidMonitor value absent; no other values queried"

        # 1. 真实自启动启用/禁用读回，然后空闲 WM_CLOSE 退出。
        view, app, crawler = make_view("idle-and-autostart")
        scenario = Scenario(view, app, crawler, args, evidence)

        def autostart_steps():
            control = checkbutton(view.root, "开机自动启动")
            reveal(view.root, control, evidence)
            control.invoke()
            enabled = app.autostart_status()
            actual = autostart.read()
            if not enabled["enabled"] or actual is None:
                raise AssertionError("主动启用后实际专用值或界面状态未启用")
            scenario.checkpoint("用户主动启用自启动并读回实际专用值", actual_enabled=True)
            control.invoke()
            disabled = app.autostart_status()
            if disabled["enabled"] or autostart.read() is not None:
                raise AssertionError("主动禁用后实际专用值或界面状态未禁用")
            scenario.checkpoint("用户主动禁用自启动并读回实际专用值", actual_enabled=False)
            capture(view.root, view.root, args.evidence_dir, evidence, "autostart-and-system-status")
            send_wm_close(view.root)

        scenario.run(autostart_steps)
        wait_idle(app)
        if crawler.started.is_set():
            raise AssertionError("空闲关闭不应启动监控")
        scenario.checkpoint("空闲真实关闭协议直接退出，无关闭选择对话框", close_protocol="WM_CLOSE" if os.name == "nt" else "Tk protocol")

        # 2. 运行中记住托盘，显示窗口，再次使用记忆，托盘菜单真正退出。
        tray = FunctionalTray() if args.functional_only else SystemTray(app_name="Issue13Probe")
        view, app, crawler = make_view("remember-tray", tray=tray)
        scenario = Scenario(view, app, crawler, args, evidence)

        def verify_background():
            if view.root.state() != "withdrawn" or not tray.running:
                raise AssertionError("选择托盘后窗口未隐藏或真实后端未保持可见")
            if not app.lifecycle_status()["busy"]:
                raise AssertionError("后台后监控业务状态丢失")
            scenario.checkpoint("运行中关闭进入已启动托盘且监控继续", remembered=True,
                                real_backend=not args.functional_only)
            scenario.schedule(show_from_tray, 100)

        def show_from_tray():
            invoke_menu_entry(tray.show)
            scenario.schedule(verify_shown, 150)

        def verify_shown():
            if view.root.state() == "withdrawn" or not app.lifecycle_status()["busy"]:
                raise AssertionError("托盘显示窗口未恢复窗口或错误停止监控")
            scenario.checkpoint("托盘显示窗口恢复且监控继续")
            scenario.schedule(verify_remembered_background, 250)
            send_wm_close(view.root)

        def verify_remembered_background():
            if view.root.state() != "withdrawn" or not tray.running:
                raise AssertionError("记住的托盘选择未生效")
            scenario.checkpoint("再次关闭复用托盘记忆且不显示询问")
            invoke_menu_entry(tray.quit)

        unexpected_quit_prompts = []
        with mock.patch(
                "apps.desktop.bidmonitor_desktop.gui.messagebox.showerror",
                side_effect=lambda title, message, **kwargs: unexpected_quit_prompts.append(
                    {"title": title, "message": message})):
            scenario.run(lambda: scenario.start_monitor(
                lambda: scenario.close_with_choice(
                    "tray", True, verify_background, "close-choice-tray-remember")))
        wait_idle(app)
        if unexpected_quit_prompts:
            raise AssertionError(f"正常托盘显示/退出不得误报后端不可用：{unexpected_quit_prompts}")
        saved = app.lifecycle_status()
        if not saved["close_action_remembered"] or saved["close_action"] != "tray":
            raise AssertionError("托盘关闭选择未跨关闭保存")
        scenario.checkpoint("托盘退出菜单经 Module 停止并退出主循环", state="idle")

        # 3. 运行中选择停止并退出并记住，不能依赖托盘。
        tray = FunctionalTray() if args.functional_only else None
        view, app, crawler = make_view("remember-exit", tray=tray)
        scenario = Scenario(view, app, crawler, args, evidence)
        scenario.run(lambda: scenario.start_monitor(
            lambda: scenario.close_with_choice(
                "exit", True, screenshot="close-choice-stop-exit")))
        wait_idle(app)
        saved = app.lifecycle_status()
        if not saved["close_action_remembered"] or saved["close_action"] != "exit":
            raise AssertionError("停止退出选择未保存")
        scenario.checkpoint("运行中停止并退出经 Module 中断且选择已记住", state="idle")

        # 4. 专用失败 Adapter 模拟后台期后端消失；看护必须恢复真实窗口。
        disappearing = FunctionalTray()
        view, app, crawler = make_view("tray-disappears", tray=disappearing)
        scenario = Scenario(view, app, crawler, args, evidence)
        disappearance_prompts = []

        def lose_backend():
            if view.root.state() != "withdrawn" or not disappearing.running:
                raise AssertionError("后端消失前置场景未进入后台")
            disappearing.running = False
            scenario.schedule(verify_restored_after_loss, 1300)

        def verify_restored_after_loss():
            restored_label = label_containing(view.root, "系统托盘后端已停止")
            if view.root.state() == "withdrawn" or not app.lifecycle_status()["busy"]:
                raise AssertionError("托盘消失后窗口未恢复或监控被错误停止")
            if not disappearance_prompts:
                raise AssertionError("托盘消失后没有明确错误提示")
            reveal(view.root, restored_label, evidence)
            capture(view.root, view.root, args.evidence_dir, evidence, "tray-disappeared-window-restored")
            scenario.checkpoint("后台期托盘消失自动恢复窗口并撤销假后台",
                                adapter="deterministic runtime loss only")
            scenario.close_with_choice("exit", False)

        with mock.patch(
                "apps.desktop.bidmonitor_desktop.gui.messagebox.showerror",
                side_effect=lambda title, message, **kwargs: disappearance_prompts.append(
                    {"title": title, "message": message})):
            scenario.run(lambda: scenario.start_monitor(
                lambda: scenario.close_with_choice("tray", False, lose_backend)))
        wait_idle(app)

        # 5. 仅启动不可用分支使用确定性失败 Adapter；真实窗口保持可见并显示错误。
        unavailable = UnavailableTray()
        view, app, crawler = make_view("tray-unavailable", tray=unavailable)
        scenario = Scenario(view, app, crawler, args, evidence)
        prompts = []

        def verify_unavailable():
            error_label = label_containing(view.root, "窗口仍保持打开")
            message = visible_text(error_label, view.root)
            if view.root.state() == "withdrawn" or "窗口仍保持打开" not in message:
                raise AssertionError("托盘失败后窗口被隐藏或缺少明确提示")
            if not app.lifecycle_status()["busy"] or not prompts:
                raise AssertionError("托盘失败后监控停止或错误提示未触发")
            reveal(view.root, error_label, evidence)
            capture(view.root, view.root, args.evidence_dir, evidence, "tray-unavailable-visible-error")
            scenario.checkpoint("托盘不可用明确提示且无虚假后台", adapter="deterministic failure only")
            scenario.close_with_choice("exit", False)

        with mock.patch(
                "apps.desktop.bidmonitor_desktop.gui.messagebox.showerror",
                side_effect=lambda title, message, **kwargs: prompts.append({"title": title, "message": message})):
            scenario.run(lambda: scenario.start_monitor(
                lambda: scenario.close_with_choice("tray", False, verify_unavailable)))
        wait_idle(app)

        evidence["status"] = "passed"
        evidence["windows_acceptance"] = (
            "not_run_functional_only" if args.functional_only else f"scale_{args.scale}_passed")
        evidence["autostart_cleanup"] = "not_needed; disabled before scenarios"
    except Exception as error:
        evidence["status"] = "failed"
        evidence["windows_acceptance"] = "not_passed"
        evidence["error"] = {"type": type(error).__name__, "message": str(error),
                              "traceback": traceback.format_exc()}
    finally:
        for view in reversed(views):
            try:
                view.application.stop()
                view.tray.stop()
                view.root.destroy()
            except Exception:
                pass
        if not args.functional_only:
            try:
                evidence["autostart_cleanup"] = cleanup_probe_autostart(
                    AutoStart,
                    confirmed_absent=bool(evidence.get("autostart_precondition")),
                )
                evidence["autostart_final_absent"] = (
                    True if evidence["autostart_cleanup"] == "verified_absent" else None
                )
            except Exception as cleanup_error:
                evidence["status"] = "failed"
                evidence["windows_acceptance"] = "not_passed"
                evidence["autostart_cleanup_error"] = str(cleanup_error)
        tk.Tk = original_tk
        for handler in logging.getLogger().handlers[:]:
            logging.getLogger().removeHandler(handler)
            try:
                handler.close()
            except Exception:
                pass
        evidence["completed_at"] = utc_now()
        output.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.cleanup()
    print(json.dumps({"status": evidence["status"],
                      "windows_acceptance": evidence["windows_acceptance"],
                      "evidence": str(output)}, ensure_ascii=False))
    active_threads = [thread.name for thread in threading.enumerate() if thread is not threading.main_thread()]
    evidence["remaining_threads_at_return"] = active_threads
    output.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
    print("剩余线程：" + repr(active_threads), flush=True)
    return 0 if evidence["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
