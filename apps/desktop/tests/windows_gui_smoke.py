"""Issue #9 的真实 Tk GUI 冒烟；保留 #2–#7 全流程并验证 AI 透明配置。

默认模式只在 Windows 10/11 上运行，并要求系统实际 DPI 与 --scale 一致。
--functional-only 仅用于其他桌面环境调试，永远不会把结果记为 Windows 验收。
业务结果只通过 DesktopApplication Interface 查询；采集、通知和更新 Adapter 均无网络。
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
from unittest.mock import patch

from apps.desktop.bidmonitor_desktop.application import DesktopApplication
from apps.desktop.bidmonitor_desktop.storage.storage import BidInfo
from apps.desktop.bidmonitor_desktop.updates import InvalidReleaseResponse, UpdateNetworkError


SOURCE_NAME = "确定性 UI 来源"
SOURCE_URL = "https://example.test/notices"
NOTICE_TITLES = ("无人机巡检服务采购公告", "无人机设备采购公告")
AI_REVIEW_TITLES = (
    "AI 相关：无人机巡检服务采购",
    "AI 已筛除：无人机设备采购",
    "AI 待复核：无人机巡检临时异常",
)
AI_ENDPOINT = "https://user-ai.example.test/v1/chat/completions"
AI_CRITERIA = "只保留无人机巡检服务；排除单纯设备采购。"
UPDATE_URL = "https://github.com/wangyongjing0128/BidMonitor-AI/releases/tag/v1.8.1"
UPDATE_NOTES = (
    "桌面版 1.8.1 更新说明\n"
    "1. 统一窗口、关于与便携包版本。\n"
    "2. 修复来源失败状态的可追溯性。\n"
    "3. 保留用户数据，不自动下载或安装。"
)


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def walk_widgets(widget):
    import tkinter as tk
    try:
        if not widget.winfo_exists():
            return
        children = widget.winfo_children()
    except tk.TclError:
        # 查找途中被销毁的 Toplevel/控件不再属于当前可视控件树。
        return
    yield widget
    for child in children:
        yield from walk_widgets(child)


def is_mapped_visible(widget):
    """只有自身与所有祖先窗口当前均已映射可见时才视为可见控件。"""
    import tkinter as tk
    try:
        current = widget
        while current is not None:
            if (not current.winfo_exists() or not current.winfo_ismapped()
                    or not current.winfo_viewable()):
                return False
            current = getattr(current, "master", None)
        return True
    except tk.TclError:
        return False


def _safe_toplevel_title(widget):
    import tkinter as tk
    try:
        if not widget.winfo_exists():
            return None
        return str(widget.title())
    except tk.TclError:
        return None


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
        if isinstance(widget, classes) and is_mapped_visible(widget)
        and visible_text(widget, root) == text
    ]
    if len(matches) != 1:
        raise AssertionError(f"可见控件 {text!r} 应恰好有一个，实际 {len(matches)} 个")
    return matches[0]


def find_toplevel(root, title):
    import tkinter as tk
    matches = [
        widget for widget in walk_widgets(root)
        if isinstance(widget, tk.Toplevel) and is_mapped_visible(widget)
        and _safe_toplevel_title(widget) == title
    ]
    if len(matches) != 1:
        raise AssertionError(f"窗口 {title!r} 应恰好有一个已映射可见窗口，实际 {len(matches)} 个")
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
        if self.calls == 6:
            self.last_status = "ok"
            return [self.review_notice(number) for number in range(3)]
        self.last_status = "fetch_failed"
        self.last_error = "确定性 UI 实时失败"
        return None

    @staticmethod
    def review_notice(number):
        return BidInfo(
            title=AI_REVIEW_TITLES[number],
            url=f"https://example.test/notices/ai-{number + 1}",
            publish_date="2026-12-30",
            source=SOURCE_NAME,
            content="用于 AI 三态界面验收的确定性正文",
        )

    @staticmethod
    def notice(number):
        return BidInfo(
            title=NOTICE_TITLES[number - 1],
            url=f"https://example.test/notices/{number}",
            publish_date="2026-12-29",
            source=SOURCE_NAME,
        )


class ControlledAIResponse:
    status_code = 200

    def __init__(self, content="OK"):
        self.content = content

    def json(self):
        return {"choices": [{"message": {"content": self.content}}]}


class ControlledAI:
    """Deterministic AI Adapter; no request can reach a real or paid endpoint."""

    def __init__(self):
        self.requests = []
        self.resolve_pending = False

    def request(self, method, url, headers, payload, timeout):
        self.requests.append({
            "method": method, "url": url, "headers": headers,
            "payload": payload, "timeout": timeout,
        })
        if payload and payload.get("max_tokens") == 64:
            return ControlledAIResponse()
        content = str((payload or {}).get("messages", [{}])[-1].get("content", ""))
        if "AI 已筛除" in content:
            return ControlledAIResponse(
                '{"relevant": false, "reason": "界面可见的原始筛除理由"}')
        if "AI 待复核" in content and not self.resolve_pending:
            return ControlledAIResponse("invalid-json")
        reason = "人工重试后确认相关" if "AI 待复核" in content else "界面可见的 AI 相关理由"
        import json as json_module
        return ControlledAIResponse(json_module.dumps(
            {"relevant": True, "reason": reason}, ensure_ascii=False))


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


class ControlledUpdates:
    """四种用户可见结果的内存 Releases Adapter；打开页面也只记录。"""
    def __init__(self):
        self.calls = 0
        self.opened = []
        self.responses = (
            {"tag_name": "v1.8.1", "body": UPDATE_NOTES, "html_url": UPDATE_URL},
            {
                "tag_name": "v1.8.0-dev", "body": "与当前开发构建同版",
                "html_url": (
                    "https://github.com/wangyongjing0128/BidMonitor-AI/"
                    "releases/tag/v1.8.0-dev"
                ),
            },
            UpdateNetworkError("确定性 DNS 失败"),
            InvalidReleaseResponse("确定性非法 JSON"),
        )

    def fetch_latest_release(self):
        response = self.responses[self.calls]
        self.calls += 1
        if isinstance(response, Exception):
            raise response
        return dict(response)

    def open_release(self, url):
        self.opened.append(url)
        return True


class GuiSmoke:
    def __init__(self, root, view, application, crawler, notifications, updates, ai, args, evidence):
        import tkinter as tk
        from tkinter import ttk

        self.tk = tk
        self.ttk = ttk
        self.root = root
        self.view = view
        self.application = application
        self.crawler = crawler
        self.notifications = notifications
        self.updates = updates
        self.ai = ai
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
            visible = right > left and bottom > top and is_mapped_visible(widget)
        else:
            visible = bool(
                is_mapped_visible(widget)
                and widget.winfo_width() > 0 and widget.winfo_height() > 0
            )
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

    def wait_for_toplevel(self, title, callback):
        """先 flush 布局/映射 idle 任务，再等同名已映射可见 Toplevel 恰好一个出现时回调。"""
        def exactly_one_mapped():
            try:
                # SiteManagerDialog 等构造先映射 Toplevel 外壳再创建内部控件；只查外壳会把
                # 尚未映射的子控件挡在 find_by_text 外。flush idle 映射任务不做定时器重入。
                self.root.update_idletasks()
            except self.tk.TclError:
                return False
            matches = [
                widget for widget in walk_widgets(self.root)
                if isinstance(widget, self.tk.Toplevel) and is_mapped_visible(widget)
                and _safe_toplevel_title(widget) == title
            ]
            return len(matches) == 1

        self.wait_until(exactly_one_mapped, callback, f"窗口已映射可见：{title}")

    def close_and_wait(self, dialog, button_text, next_step):
        """点击指定按钮后等待该弹窗及同名 Toplevel 真正销毁，再执行下一步。"""
        title = _safe_toplevel_title(dialog)
        if title is None:
            raise AssertionError("close_and_wait 目标弹窗在点击前已销毁或不存在，拒绝静默跳过关闭动作")
        self.activate(self.button(button_text, dialog))

        def fully_destroyed():
            return not any(
                isinstance(widget, self.tk.Toplevel) and _safe_toplevel_title(widget) == title
                for widget in walk_widgets(self.root)
            )

        self.wait_until(fully_destroyed, next_step, f"弹窗销毁完成：{title}")

    def visible_label(self, *fragments):
        matches = [
            widget for widget in walk_widgets(self.root)
            if isinstance(widget, (self.tk.Label, self.ttk.Label)) and is_mapped_visible(widget)
            and all(fragment in visible_text(widget, self.root) for fragment in fragments)
        ]
        if len(matches) != 1:
            raise AssertionError(f"状态文本 {fragments!r} 应恰好有一个可见标签，实际 {len(matches)} 个")
        return self.reveal(matches[0])

    def capture(self, name, window=None):
        from PIL import ImageGrab
        target = window or self.root
        target.update_idletasks()
        self.screenshot_number += 1
        filename = f"{self.screenshot_number:02d}-{name}.png"
        path = Path(self.args.evidence_dir) / filename
        bounds = (
            target.winfo_rootx(), target.winfo_rooty(),
            target.winfo_rootx() + target.winfo_width(),
            target.winfo_rooty() + target.winfo_height(),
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
        version = self.application.version_info()
        assert self.root.title() == version["window_title"]
        assert version["development"] and len(version["commit"]) == 40
        self.checkpoint("窗口标题使用统一开发版本和完整提交", version=version)
        self.capture("ready")
        self.schedule(self.open_about, 150)

    def open_about(self):
        menu = self.root.nametowidget(self.root.cget("menu"))
        for index in range(menu.index("end") + 1):
            if menu.type(index) == "command" and menu.entrycget(index, "label") == "关于":
                menu.invoke(index)
                break
        else:
            raise AssertionError("找不到“关于”菜单")
        self.wait_for_toplevel("关于", self.verify_about)

    def verify_about(self):
        dialog = find_toplevel(self.root, "关于")
        version = self.application.version_info()
        labels = [
            visible_text(widget, self.root) for widget in walk_widgets(dialog)
            if isinstance(widget, (self.tk.Label, self.ttk.Label))
        ]
        for expected in (version["display_version"], "开发构建", version["commit"]):
            if not any(expected in text for text in labels):
                raise AssertionError(f"关于窗口缺少统一版本身份：{expected}")
        self.reveal(self.button("关闭", dialog))
        self.checkpoint("关于窗口展示统一版本、开发标识和完整提交")
        self.capture("about-version", dialog)
        self.close_and_wait(dialog, "关闭", self.finish_about_closed)

    def finish_about_closed(self):
        assert self.updates.calls == 0
        self.check_new_update()

    def invoke_menu(self, label):
        menu = self.root.nametowidget(self.root.cget("menu"))
        for index in range(menu.index("end") + 1):
            if menu.type(index) == "command" and menu.entrycget(index, "label") == label:
                menu.invoke(index)
                return
        raise AssertionError(f"找不到菜单：{label}")

    def wait_for_update_text(self, text, callback):
        def visible():
            dialog = next(
                (widget for widget in walk_widgets(self.root)
                 if isinstance(widget, self.tk.Toplevel) and is_mapped_visible(widget)
                 and _safe_toplevel_title(widget) == "检查更新"),
                None,
            )
            return dialog is not None and any(
                text in visible_text(widget, self.root)
                for widget in walk_widgets(dialog)
                if isinstance(widget, (self.tk.Label, self.ttk.Label)) and is_mapped_visible(widget)
            )
        self.wait_until(visible, callback, f"更新结果可见：{text}")

    def assert_download_unavailable(self, dialog):
        assert not any(
            visible_text(widget, self.root) == "打开下载页面" and widget.winfo_ismapped()
            for widget in walk_widgets(dialog)
            if isinstance(widget, (self.tk.Button, self.ttk.Button))
        )

    def check_new_update(self):
        assert self.updates.calls == 0
        self.invoke_menu("检查更新")
        self.wait_for_update_text("发现新版本：1.8.1", self.verify_new_update)

    def verify_new_update(self):
        dialog = find_toplevel(self.root, "检查更新")
        version = self.application.version_info()
        self.reveal(self.button("打开下载页面", dialog))
        self.reveal(self.button("关闭", dialog))
        labels = [
            visible_text(widget, self.root) for widget in walk_widgets(dialog)
            if isinstance(widget, (self.tk.Label, self.ttk.Label))
        ]
        assert any(version["display_version"] in text for text in labels)
        assert any(version["commit"] in text for text in labels)
        notes = [
            widget.get("1.0", "end-1c") for widget in walk_widgets(dialog)
            if isinstance(widget, self.tk.Text)
        ]
        assert any(UPDATE_NOTES in text for text in notes)
        assert self.updates.opened == []
        self.checkpoint("新版弹窗展示版本、完整提交、说明和可达操作", update_calls=self.updates.calls)
        self.capture("update-available", dialog)
        self.activate(self.button("打开下载页面", dialog))
        self.wait_for_toplevel("确认打开下载页面", self.cancel_update_download)

    def cancel_update_download(self):
        dialog = find_toplevel(self.root, "确认打开下载页面")
        self.reveal(self.button("确认打开", dialog))
        self.reveal(self.button("取消", dialog))
        self.capture("update-download-confirmation", dialog)
        self.close_and_wait(dialog, "取消", self.finish_cancel_download)

    def finish_cancel_download(self):
        assert self.updates.opened == []
        self.checkpoint("取消下载入口确认不产生外部行为")
        self.reopen_update_download()

    def reopen_update_download(self):
        update_dialog = find_toplevel(self.root, "检查更新")
        self.activate(self.button("打开下载页面", update_dialog))
        self.wait_for_toplevel("确认打开下载页面", self.confirm_update_download)

    def confirm_update_download(self):
        dialog = find_toplevel(self.root, "确认打开下载页面")
        self.activate(self.button("确认打开", dialog))
        assert self.updates.opened == [UPDATE_URL]
        assert self.updates.calls == 1
        self.checkpoint("用户二次确认后仅打开 Fork Release 入口", opened=self.updates.opened)
        update_dialog = find_toplevel(self.root, "检查更新")
        self.close_and_wait(update_dialog, "关闭", self.check_no_update)

    def check_no_update(self):
        self.invoke_menu("检查更新")
        self.wait_for_update_text("没有发现新版本", self.verify_no_update)

    def verify_no_update(self):
        dialog = find_toplevel(self.root, "检查更新")
        self.reveal(self.button("关闭", dialog))
        self.assert_download_unavailable(dialog)
        assert self.updates.opened == [UPDATE_URL]
        self.checkpoint("无新版与新版结果不同且不提供下载按钮")
        self.capture("update-none", dialog)
        self.close_and_wait(dialog, "关闭", self.check_update_network_error)

    def check_update_network_error(self):
        self.invoke_menu("检查更新")
        self.wait_for_update_text("更新检查请求失败", self.verify_update_network_error)

    def verify_update_network_error(self):
        dialog = find_toplevel(self.root, "检查更新")
        self.visible_label("无法确认是否有新版本")
        self.visible_label("确定性 DNS 失败")
        self.reveal(self.button("关闭", dialog))
        self.assert_download_unavailable(dialog)
        self.checkpoint("网络失败与无新版结果不同且原因真实")
        self.capture("update-network-error", dialog)
        self.close_and_wait(dialog, "关闭", self.check_update_invalid_response)

    def check_update_invalid_response(self):
        self.invoke_menu("检查更新")
        self.wait_for_update_text("非法响应", self.verify_update_invalid_response)

    def verify_update_invalid_response(self):
        dialog = find_toplevel(self.root, "检查更新")
        self.visible_label("无法确认是否有新版本")
        self.visible_label("确定性非法 JSON")
        self.reveal(self.button("关闭", dialog))
        self.assert_download_unavailable(dialog)
        assert self.updates.calls == 4
        assert self.updates.opened == [UPDATE_URL]
        self.checkpoint("非法响应与网络失败、无新版结果不同")
        self.capture("update-invalid-response", dialog)
        # 先完成 #6 更新弹窗销毁，再验证 #7 保存，随后进入既有空来源流程。
        self.close_and_wait(dialog, "关闭", self.save_secret_through_gui)

    def save_secret_through_gui(self):
        secret = "ci-gui-ai-key-not-a-real-credential"
        entries = [widget for widget in walk_widgets(self.root)
                   if isinstance(widget, self.ttk.Entry)
                   and str(widget.cget("textvariable")) == str(self.view.ai_key_var)]
        assert len(entries) == 1
        self.view.ai_url_var.set(AI_ENDPOINT)
        entries[0].delete(0, self.tk.END)
        entries[0].insert(0, secret)
        self.view.ai_model_combo.config(values=["deterministic-model"])
        self.view.ai_model_var.set("deterministic-model")
        self.view.ai_prompt_text.delete("1.0", self.tk.END)
        self.view.ai_prompt_text.insert("1.0", AI_CRITERIA)
        assert not self.view.ai_enable_var.get()
        save_button = self.button("保存 AI 配置")
        self.activate(save_button)
        loaded = self.application.load_config()
        assert loaded["ai"]["api_key"] == secret
        assert loaded["ai"]["prompt"] == AI_CRITERIA
        assert not loaded["ai"]["enable"]
        assert secret not in self.application.config_file.read_text(encoding="utf-8")
        derived = "ci-derived-signature-not-a-real-credential"
        self.view.log(f"Authorization: Bearer {secret}")
        logging.getLogger("credential-smoke").error(f"Signature={derived}")
        log_text = self.application.log_file.read_text(encoding="utf-8")
        assert secret not in log_text
        assert derived not in log_text
        self.checkpoint("GUI 筛选标准与 AI Key 经 Module 分别保存，日志保持遮蔽")
        self.reveal(self.view.ai_prompt_text)
        self.root.update()
        self.capture("ai-criteria-visible", self.view.ai_prompt_text)
        self.schedule(self.open_model_test_confirmation, 150)

    def open_model_test_confirmation(self):
        self.wait_for_toplevel("模型简短请求与费用确认", self.verify_model_test_confirmation)
        self.activate(self.button("测试可用性"))
        self.wait_until(
            lambda: (not self.view._ai_api_busy and
                     "正式 AI 筛选启用状态未改变" in self.view.ai_status_var.get()),
            self.verify_model_test_finished, "模型简短测试完成且正式筛选未启用")

    def verify_model_test_confirmation(self):
        dialog = find_toplevel(self.root, "模型简短请求与费用确认")
        content = "\n".join(
            widget.get("1.0", self.tk.END) for widget in walk_widgets(dialog)
            if isinstance(widget, self.tk.Text))
        for expected in (AI_ENDPOINT, "简短请求", "Reply with OK only.",
                         "费用", "不会自动启用"):
            assert expected in content
        self.reveal(self.button("确认并发送简短测试", dialog))
        self.capture("ai-model-test-disclosure", dialog)
        self.activate(self.button("确认并发送简短测试", dialog))

    def verify_model_test_finished(self):
        assert len(self.ai.requests) == 1
        request = self.ai.requests[0]
        assert request["url"] == AI_ENDPOINT
        assert request["payload"] == {
            "model": "deterministic-model",
            "messages": [{"role": "user", "content": "Reply with OK only."}],
            "max_tokens": 64,
        }
        assert not self.view.ai_enable_var.get()
        assert not self.application.load_config()["ai"]["enable"]
        self.checkpoint("模型测试已说明费用，短请求经确定性 Adapter 且不自动启用正式筛选")
        self.capture("ai-model-test-finished")
        self.schedule(self.open_ai_enable_disclosure, 150)

    def open_ai_enable_disclosure(self):
        toggle = find_by_text(
            self.root, "启用 AI 智能分析 (二次筛选)", (self.ttk.Checkbutton,))
        self.activate(toggle)
        assert self.view.ai_enable_var.get()
        self.wait_for_toplevel("AI 数据外发与费用确认", self.verify_ai_enable_disclosure)
        self.activate(self.button("保存 AI 配置"))
        loaded = self.application.load_config()
        assert loaded["ai"]["enable"]
        assert loaded["ai"]["prompt"] == AI_CRITERIA
        assert not self.application.ai_disclosure()["confirmation_required"]
        assert len(self.ai.requests) == 1
        self.checkpoint("首次启用完整展示端点、完整标题、正文前 800 字符、标准和费用责任")
        self.reveal(self.view.ai_prompt_text)
        self.root.update()
        self.capture("ai-enabled-after-confirmation", self.view.ai_prompt_text)

        # 后续既有采集继续以 AI 关闭运行，不制造公告外发。
        self.view.ai_enable_var.set(False)
        self.activate(self.button("保存 AI 配置"))
        assert not self.application.load_config()["ai"]["enable"]
        assert self.application.load_config()["ai"]["prompt"] == AI_CRITERIA
        self.checkpoint("普通保存保留自定义标准；后续采集保持 AI 关闭")
        self.schedule(self.run_empty_source, 150)

    def verify_ai_enable_disclosure(self):
        dialog = find_toplevel(self.root, "AI 数据外发与费用确认")
        content = "\n".join(
            widget.get("1.0", self.tk.END) for widget in walk_widgets(dialog)
            if isinstance(widget, self.tk.Text))
        for expected in (AI_ENDPOINT, "完整标题", "正文前 800 字符",
                         AI_CRITERIA, "费用由用户承担"):
            assert expected in content
        self.reveal(self.button("确认并启用 AI", dialog))
        self.capture("ai-enable-disclosure", dialog)
        self.activate(self.button("确认并启用 AI", dialog))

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
        self.wait_for_toplevel("网站源管理", self.complete_source_manager)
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
        self.wait_for_toplevel("自定义网站", self.complete_custom_source)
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
        self.schedule(self.run_review_states)

    def run_review_states(self):
        self.view.ai_enable_var.set(True)
        # 再启用仍须遵守 #9：若确认摘要要求再次披露，就操作真实对话框而非绕过。
        self.wait_for_toplevel("AI 数据外发与费用确认", self.verify_ai_enable_disclosure)
        self.activate(self.button("保存 AI 配置"))
        assert self.application.load_config()["ai"]["enable"] is True
        self.activate(self.button("🔍 立即检索"))
        self.wait_until(
            lambda: self.crawler.calls == 6 and str(
                self.button("🔍 立即检索").cget("state")) == "normal",
            self.review_states_finished, "AI 三态采集完成")

    def review_states_finished(self):
        total, _rows = self.application.query_history()
        assert total == 5
        assert self.application.query_history(ai_state="relevant")[0] == 1
        assert self.application.query_history(ai_state="rejected")[0] == 1
        assert self.application.query_history(ai_state="pending")[0] == 1
        assert self.application.query_history(ai_state="none")[0] == 2
        self.checkpoint("GUI 实际启用 AI 并采集三种复核状态", history_total=total)
        self.schedule(self.open_history)

    def open_history(self):
        menu = self.root.nametowidget(self.root.cget("menu"))
        for index in range(menu.index("end") + 1):
            if menu.type(index) == "command" and menu.entrycget(index, "label") == "历史结果":
                menu.invoke(index)
                break
        else:
            raise AssertionError("找不到“历史结果”菜单")
        self.wait_for_toplevel("历史结果 · 查询与导出", self.verify_history)

    def verify_history(self):
        dialog = find_toplevel(self.root, "历史结果 · 查询与导出")
        trees = [w for w in walk_widgets(dialog) if isinstance(w, self.ttk.Treeview)]
        assert len(trees) == 1
        tree = trees[0]
        visible_values = [tree.item(item, "values") for item in tree.get_children()]
        titles = {str(values[0]) for values in visible_values if values}
        assert set(NOTICE_TITLES + AI_REVIEW_TITLES).issubset(titles)
        visible = "\n".join("\t".join(map(str, values)) for values in visible_values)
        for expected in ("无 AI 判定", "AI 相关公告", "已筛除公告", "待复核公告",
                         "界面可见的原始筛除理由", "AI返回格式无效"):
            assert expected in visible, expected
        self.reveal(self.button("纠正选中为 AI 相关", dialog))
        self.reveal(self.button("立即重试待复核", dialog))
        self.reveal(self.button("停止复核", dialog))
        total, rows = self.application.query_history()
        self.evidence["ai_review"] = {
            "before": [{
                "url": row["url"], "state": row["ai_state"], "reason": row["ai_reason"],
            } for row in rows],
        }
        self.checkpoint(
            "历史窗口明确展示无 AI 判定与 AI 相关、已筛除、待复核及理由",
            visible_titles=sorted(titles))
        self.capture("history-ai-three-states", dialog)
        self.select_notice(tree, "https://example.test/notices/ai-2")
        self.capture("history-ai-rejected-reason", dialog)
        with patch("apps.desktop.bidmonitor_desktop.desktop_tools.messagebox.askyesno",
                   return_value=True):
            self.activate(self.button("纠正选中为 AI 相关", dialog))
        self.wait_until(
            lambda: self.application.query_history(ai_state="rejected")[0] == 0 and
                    str(self.button("立即重试待复核", dialog).cget("state")) == "normal",
            lambda: self.retry_history_pending(dialog),
            "历史页纠正已筛除公告")

    def select_notice(self, tree, url):
        for item in tree.get_children():
            values = tree.item(item, "values")
            if url in [str(value) for value in values]:
                tree.selection_set(item)
                tree.focus(item)
                tree.event_generate("<<TreeviewSelect>>")
                self.root.update()
                return
        raise AssertionError(f"历史页未找到 {url}")

    def retry_history_pending(self, dialog):
        tree = next(w for w in walk_widgets(dialog) if isinstance(w, self.ttk.Treeview))
        corrected = self.application.query_history()[1]
        assert any(row["url"] == "https://example.test/notices/ai-2" and
                   row["ai_state"] == "relevant" and
                   row["ai_reason"] == "界面可见的原始筛除理由" and
                   row["ai_correction_reason"] for row in corrected)
        self.checkpoint("历史页按钮经 Module 纠正筛除且保留原理由与人工理由")
        self.capture("history-ai-corrected", dialog)
        self.select_notice(tree, "https://example.test/notices/ai-3")
        self.ai.resolve_pending = True
        self.activate(self.button("立即重试待复核", dialog))
        self.wait_until(
            lambda: self.application.query_history(ai_state="pending")[0] == 0 and
                    str(self.button("立即重试待复核", dialog).cget("state")) == "normal",
            lambda: self.finish_history(dialog), "历史页待复核显式重试完成")

    def finish_history(self, dialog):
        total, rows = self.application.query_history()
        assert total == 5
        assert self.application.query_history(ai_state="relevant")[0] == 3
        assert self.application.query_history(ai_state="rejected")[0] == 0
        assert self.application.query_history(ai_state="pending")[0] == 0
        assert self.application.query_history(ai_state="none")[0] == 2
        self.evidence["ai_review"]["after"] = [{
            "url": row["url"], "state": row["ai_state"], "reason": row["ai_reason"],
            "correction_reason": row["ai_correction_reason"],
        } for row in rows]
        self.checkpoint("历史页显式重试完成，公告总数不变且两种 AI 关闭记录未被改写")
        self.capture("history-ai-correction-retry", dialog)
        self.evidence["history"] = {"total": total, "titles": [row["title"] for row in rows]}
        self.evidence["notification_adapter_calls"] = self.notifications.calls
        self.evidence["update_adapter_calls"] = self.updates.calls
        self.evidence["update_opened"] = list(self.updates.opened)
        self.evidence["status"] = "passed"
        self.evidence["windows_acceptance"] = (
            "not_run_functional_only" if self.args.functional_only else f"scale_{self.args.scale}_passed")
        self.finish(0)

    def fail(self, error):
        if self.finished:
            return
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
        "schema_version": 5, "issue": 11,
        "merged_issues": [2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 13],
        "mode": "functional_only" if args.functional_only else "windows_gui_acceptance",
        "status": "running", "windows_acceptance": "not_run",
        "requested_scale_percent": args.scale, "platform": platform.platform(),
        "python": sys.version, "started_at": utc_now(), "actions": [],
        "controls": [], "screenshots": [],
        "external_effects": {
            "network": "none; deterministic crawler and Releases Adapters",
            "notifications": "none; in-memory no-network Adapter",
            "updates": "none; four deterministic results and in-memory page opener",
            "credentials": "process-local isolated Adapter only; no OS/private credential reads",
            "ai": "deterministic Adapter only; no real model endpoint",
        },
    }
    evidence_path = args.evidence_dir / f"gui-smoke-{args.scale}.json"

    def write_evidence():
        evidence_path.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")

    with tempfile.TemporaryDirectory(prefix="isolated-data-", dir=args.evidence_dir) as directory:
        crawler = ControlledCrawler()
        notifications = NoNetworkNotifications()
        updates = ControlledUpdates()
        ai = ControlledAI()
        credentials = SmokeCredentialStore()
        factory_calls = []

        def crawler_factory(config):
            factory_calls.append(config)
            if len(factory_calls) == 3:
                raise RuntimeError("确定性 GUI Adapter 异常")
            return [crawler]

        application = DesktopApplication(
            home=Path(directory), crawler_factory=crawler_factory,
            notification_factory=notifications, update_adapter=updates,
            credential_store=credentials, ai_adapter=ai,
        )
        application.save_config(initial_config())
        from apps.desktop.bidmonitor_desktop.gui import MonitorGUI
        view = MonitorGUI(application=application)
        smoke = GuiSmoke(
            view.root, view, application, crawler, notifications, updates, ai, args, evidence)
        try:
            smoke.schedule(smoke.start, 100)
            def real_request_forbidden(*request_args, **request_kwargs):
                raise AssertionError("Windows GUI 冒烟禁止真实网络请求")
            with patch("requests.request", side_effect=real_request_forbidden), \
                    patch("requests.post", side_effect=real_request_forbidden):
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
