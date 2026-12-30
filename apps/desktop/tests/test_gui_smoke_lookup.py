import time
import tkinter as tk
import unittest
from tkinter import ttk

from apps.desktop.tests import windows_gui_smoke as smoke_module


class _StubMixin:
    def _init_stub(self, master=None, text="", title="", exists=True, mapped=True, viewable=True,
                  width=120, height=24):
        self._master = master
        self._text = text
        self._title = title
        self._exists = exists
        self._mapped = mapped
        self._viewable = viewable
        self._width = width
        self._height = height
        self._children = []
        if master is not None:
            master._children.append(self)

    def winfo_exists(self):
        if self._exists is False:
            return 0
        return 1

    def winfo_ismapped(self):
        if not self._exists:
            raise tk.TclError(f"bad window path name '{self._w}'")
        return 1 if self._mapped else 0

    def winfo_viewable(self):
        if not self._exists:
            raise tk.TclError(f"bad window path name '{self._w}'")
        return 1 if self._viewable else 0

    def winfo_children(self):
        if not self._exists:
            raise tk.TclError(f"bad window path name '{self._w}'")
        return [child for child in self._children if child._exists]

    @property
    def master(self):
        return self._master

    def winfo_width(self):
        return self._width

    def winfo_height(self):
        return self._height

    def winfo_rootx(self):
        return 10

    def winfo_rooty(self):
        return 10

    def cget(self, option):
        if option in ("text", "label"):
            return self._text
        return ""

    def title(self):
        if not self._exists:
            raise tk.TclError("bad window path name")
        return self._title

    def update_idletasks(self):
        self.__dict__["_idle_calls"] = self.__dict__.get("_idle_calls", 0) + 1


class StubRoot(_StubMixin, tk.Tk):
    def __init__(self):
        pass  # no Tk display initialization


class StubToplevel(_StubMixin, tk.Toplevel):
    def __init__(self, master=None, **kwargs):
        self._init_stub(master=master, **kwargs)


class StubLabel(_StubMixin, ttk.Label):
    def __init__(self, master=None, **kwargs):
        self._init_stub(master=master, **kwargs)


class StubButton(_StubMixin, ttk.Button):
    def __init__(self, master=None, command=None, **kwargs):
        self._init_stub(master=master, **kwargs)
        self._command = command
        self.invocations = 0

    def invoke(self):
        self.invocations += 1
        if self._command is not None:
            return self._command()
        return None


def make_root(mapped=True, viewable=True):
    root = object.__new__(StubRoot)
    root._init_stub(master=None, exists=True, mapped=mapped, viewable=viewable)
    root.after_queue = []
    root.after = lambda delay, callback: root.after_queue.append(callback)
    return root


def make_smoke(root):
    smoke = object.__new__(smoke_module.GuiSmoke)
    smoke.root = root
    smoke.tk = tk
    smoke.ttk = ttk
    smoke.finished = False
    smoke.deadline = time.monotonic() + 5
    smoke.revealed = []
    smoke.reveal = lambda widget: smoke.revealed.append(widget) or {"widget": widget}
    smoke.activate = lambda widget: widget.invoke()
    smoke.fail = lambda error: (_ for _ in ()).throw(error)
    return smoke


class MappedWindowLookupTest(unittest.TestCase):
    def test_is_mapped_visible_rejects_withdrawn_unmapped_and_dead_ancestors(self):
        root = make_root()
        top = StubToplevel(master=root)
        label = StubLabel(master=top, text="状态")
        self.assertTrue(smoke_module.is_mapped_visible(label))

        top._mapped = False
        top._viewable = False
        label._mapped = True
        self.assertFalse(smoke_module.is_mapped_visible(label), "祖先 Toplevel 未映射时子孙不得算可见")

        top._mapped = True
        top._viewable = True
        label._viewable = False
        self.assertFalse(smoke_module.is_mapped_visible(label))

        label._viewable = True
        label._exists = False
        self.assertFalse(smoke_module.is_mapped_visible(label))

    def test_walk_widgets_and_find_toplevel_skip_destroyed_widgets_without_tcl_error(self):
        root = make_root()
        dead_top = StubToplevel(master=root, title="检查更新", exists=False)
        broken_top = StubToplevel(master=root, title="检查更新", exists=True)
        broken_top.winfo_children = lambda: (_ for _ in ()).throw(tk.TclError("bad window path name"))
        live_top = StubToplevel(master=root, title="检查更新", exists=True, mapped=True, viewable=True)

        walked = list(smoke_module.walk_widgets(root))
        self.assertIn(root, walked)
        self.assertIn(live_top, walked)
        self.assertNotIn(dead_top, walked)
        self.assertNotIn(broken_top, walked)
        self.assertIs(smoke_module.find_toplevel(root, "检查更新"), live_top)

    def test_find_toplevel_only_matches_mapped_visible_windows_and_keeps_uniqueness(self):
        root = make_root()
        withdrawn = StubToplevel(master=root, title="检查更新", mapped=False, viewable=False)
        not_yet_mapped = StubToplevel(master=root, title="检查更新", mapped=False, viewable=True)
        visible = StubToplevel(master=root, title="检查更新", mapped=True, viewable=True)

        self.assertEqual(1, withdrawn.winfo_exists(), "withdrawn 窗口 winfo_exists 仍为 1")
        self.assertEqual(1, not_yet_mapped.winfo_exists(), "尚未映射窗口 winfo_exists 仍为 1")
        self.assertIs(smoke_module.find_toplevel(root, "检查更新"), visible)

        with self.assertRaises(AssertionError):
            smoke_module.find_toplevel(_root_with(withdrawn), "检查更新")
        with self.assertRaises(AssertionError):
            smoke_module.find_toplevel(_root_with(not_yet_mapped), "检查更新")

        second_visible = StubToplevel(master=root, title="检查更新", mapped=True, viewable=True)
        with self.assertRaises(AssertionError):
            smoke_module.find_toplevel(root, "检查更新")
        self.assertIsNot(second_visible, visible)

    def test_find_by_text_ignores_unmapped_and_pack_forgotten_buttons(self):
        root = make_root()
        hidden_top = StubToplevel(master=root, title="旧弹窗", mapped=False, viewable=False)
        StubButton(master=hidden_top, text="关闭")
        top = StubToplevel(master=root, title="当前弹窗")
        packed_forget = StubButton(master=top, text="关闭", mapped=False, viewable=False)
        visible_button = StubButton(master=top, text="关闭", mapped=True, viewable=True)

        self.assertIs(smoke_module.find_by_text(root, "关闭", (tk.Button, ttk.Button)), visible_button)
        only_hidden = make_root()
        StubButton(master=only_hidden, text="关闭", mapped=False, viewable=False)
        with self.assertRaises(AssertionError):
            smoke_module.find_by_text(only_hidden, "关闭", (tk.Button, ttk.Button))
        self.assertEqual(0, packed_forget.winfo_ismapped())

    def test_visible_label_ignores_stale_and_unmapped_labels_and_keeps_exact_one_assertion(self):
        root = make_root()
        stale_top = StubToplevel(master=root, title="检查更新", mapped=False, viewable=False)
        stale_label = StubLabel(
            master=stale_top, text="更新检查请求失败，无法确认是否有新版本",
            mapped=False, viewable=False, width=1, height=1,
        )
        live_top = StubToplevel(master=root, title="检查更新", mapped=True, viewable=True)
        live_label = StubLabel(
            master=live_top, text="更新检查请求失败，无法确认是否有新版本。请稍后重试。",
            mapped=True, viewable=True,
        )
        smoke = make_smoke(root)

        result = smoke.visible_label("无法确认是否有新版本")
        self.assertEqual(live_label, smoke.revealed[-1])
        self.assertEqual(live_label, result["widget"])
        self.assertNotIn(stale_label, smoke.revealed)

        only_stale = make_root()
        stale_dialog = StubToplevel(master=only_stale, title="检查更新", mapped=False, viewable=False)
        StubLabel(master=stale_dialog, text="无法确认是否有新版本", mapped=False, viewable=False, width=1, height=1)
        smoke_stale = make_smoke(only_stale)
        with self.assertRaises(AssertionError):
            smoke_stale.visible_label("无法确认是否有新版本")
        self.assertEqual([], smoke_stale.revealed)

        StubLabel(master=live_top, text="第二条无法确认是否有新版本", mapped=True, viewable=True)
        with self.assertRaises(AssertionError):
            smoke.visible_label("无法确认是否有新版本")

    def test_wait_for_update_text_requires_mapped_dialog_and_mapped_label(self):
        root = make_root()
        top = StubToplevel(master=root, title="检查更新", mapped=False, viewable=False)
        label = StubLabel(
            master=top, text="更新检查请求失败，无法确认是否有新版本",
            mapped=False, viewable=False,
        )
        smoke = make_smoke(root)
        captured = []
        smoke.wait_until = lambda predicate, callback, description: captured.append(predicate)
        callback = lambda: None
        smoke.wait_for_update_text("更新检查请求失败", callback)

        self.assertEqual(1, len(captured))
        self.assertFalse(captured[0](), "未映射窗口的文本配置存在不等于用户当前可见")

        top._mapped = True
        top._viewable = True
        label._mapped = True
        label._viewable = True
        self.assertTrue(captured[0](), "窗口与标签真实映射后谓词才应通过")


def _root_with(*widgets):
    root = make_root()
    root._children = list(widgets)
    for widget in widgets:
        widget._master = root
    return root


def _pump(root, steps=None):
    count = 0
    while root.after_queue and (steps is None or count < steps):
        root.after_queue.pop(0)()
        count += 1
    return count


class CloseAndWaitTest(unittest.TestCase):
    def test_close_and_wait_waits_for_real_destroy_and_all_same_title_windows_gone(self):
        root = make_root()
        dialog = StubToplevel(master=root, title="检查更新")
        other = StubToplevel(master=root, title="检查更新", mapped=False, viewable=False)
        state = {"dialog_ticks": 3, "other_ticks": 5}
        calls_at_done = []

        def on_close():
            dialog._mapped = False
            dialog._viewable = False

            def tick():
                state["dialog_ticks"] -= 1
                if state["dialog_ticks"] <= 0:
                    dialog._exists = False
                else:
                    root.after(10, tick)
            root.after(10, tick)

            def other_tick():
                state["other_ticks"] -= 1
                if state["other_ticks"] <= 0:
                    other._exists = False
                else:
                    root.after(10, other_tick)
            root.after(10, other_tick)

        close_button = StubButton(master=dialog, text="关闭", command=on_close)
        smoke = make_smoke(root)
        smoke.button = lambda text, parent=None: close_button
        smoke.close_and_wait(dialog, "关闭", lambda: calls_at_done.append(
            (dialog.winfo_exists(), other.winfo_exists())))

        self.assertEqual(1, close_button.invocations)
        self.assertEqual([], calls_at_done)
        # Pump one tick at a time and assert next_step never fires before both are destroyed.
        # next_step 回调内部记录的存活状态必须为 (0, 0)，证明从未在销毁前提前执行。
        for _ in range(50):
            if not root.after_queue:
                break
            _pump(root, 1)
        self.assertEqual([(0, 0)], calls_at_done)
        self.assertEqual([], root.after_queue, "next_step 只应触发一次，无残留轮询")

    def test_close_and_wait_fails_closed_when_dialog_already_destroyed(self):
        root = make_root()
        dialog = StubToplevel(master=root, title="检查更新", exists=False, mapped=False, viewable=False)
        button = StubButton(master=dialog, text="关闭")
        smoke = make_smoke(root)
        smoke.button = lambda text, parent=None: button
        done = []
        with self.assertRaises(AssertionError):
            smoke.close_and_wait(dialog, "关闭", lambda: done.append(True))
        self.assertEqual(0, button.invocations)
        self.assertEqual([], done)

    def test_assert_download_unavailable_keeps_original_ismapped_strictness(self):
        root = make_root()
        dialog = StubToplevel(master=root, title="检查更新", mapped=True, viewable=True)
        # Simulated widget reporting itself mapped (winfo_ismapped==1) while not viewable via ancestor/property.
        button = StubButton(master=dialog, text="打开下载页面", mapped=True, viewable=False)
        smoke = make_smoke(root)
        self.assertTrue(button.winfo_ismapped())
        self.assertFalse(smoke_module.is_mapped_visible(button))
        with self.assertRaises(AssertionError):
            smoke.assert_download_unavailable(dialog)



class WaitForToplevelTest(unittest.TestCase):
    def test_wait_for_toplevel_ignores_unmapped_and_fires_once_when_mapped(self):
        root = make_root()
        top = StubToplevel(master=root, title="关于", mapped=False, viewable=False)
        smoke = make_smoke(root)
        done = []
        smoke.wait_for_toplevel("关于", lambda: done.append(True))

        _pump(root, 2)
        self.assertEqual([], done, "尚未映射的同名 Toplevel 不得触发回调")
        top._mapped = True
        top._viewable = True
        _pump(root)
        self.assertEqual([True], done)
        self.assertEqual([], root.after_queue)

    def test_wait_for_toplevel_keeps_uniqueness_until_only_one_mapped_remains(self):
        root = make_root()
        first = StubToplevel(master=root, title="关于", mapped=True, viewable=True)
        second = StubToplevel(master=root, title="关于", mapped=True, viewable=True)
        smoke = make_smoke(root)
        done = []
        smoke.wait_for_toplevel("关于", lambda: done.append(True))

        _pump(root, 3)
        self.assertEqual([], done, "同名可见窗口多于 1 个时不得继续进入唯一性回调")
        second._exists = False
        second._mapped = False
        second._viewable = False
        _pump(root)
        self.assertEqual([True], done)
        self.assertIsNotNone(first)

class LayoutFlushAndPrimaryErrorTest(unittest.TestCase):
    def test_wait_for_toplevel_flushes_idle_map_tasks_before_checking_visibility(self):
        root = make_root()
        root.idle_flushes = 0

        def fake_idle():
            root.__dict__["idle_flushes"] = root.__dict__.get("idle_flushes", 0) + 1
            # Simulate Tk idle map tasks: Toplevel mapped but child buttons map on later idle pass
            top._mapped = True
            top._viewable = True

        root.update_idletasks = fake_idle
        top = StubToplevel(master=root, title="网站源管理", mapped=False, viewable=False)
        smoke = make_smoke(root)
        done = []
        smoke.wait_for_toplevel("网站源管理", lambda: done.append(True))

        _pump(root)
        self.assertGreaterEqual(root.idle_flushes, 1, "poll 必须先 flush 待处理的映射 idle 任务再判定可见性")
        self.assertEqual([True], done)

    def test_fail_preserves_primary_failure_traceback_instead_of_overwriting(self):
        root = make_root()
        root.idle_tasks = []
        root.after_idle = lambda callback: root.idle_tasks.append(callback)
        root.destroy = lambda: None
        smoke = make_smoke(root)
        smoke.fail = lambda error: smoke_module.GuiSmoke.fail(smoke, error)
        smoke.args = type("Args", (), {"functional_only": True})()
        smoke.capture = lambda name, window=None: None
        smoke.evidence = {"actions": [], "controls": [], "screenshots": []}

        try:
            raise AssertionError("PRIMARY_ROOT_CAUSE")
        except AssertionError as error:
            smoke.fail(error)
        try:
            raise AssertionError("SECONDARY_CASCADE_ASSERT")
        except AssertionError as error:
            smoke.fail(error)

        self.assertEqual("AssertionError", smoke.evidence["error"]["type"])
        self.assertIn("PRIMARY_ROOT_CAUSE", smoke.evidence["error"]["message"])
        self.assertIn("PRIMARY_ROOT_CAUSE", smoke.evidence["error"]["traceback"])
        self.assertNotIn("SECONDARY_CASCADE_ASSERT", smoke.evidence["error"]["message"])
        self.assertEqual("failed", smoke.evidence["status"])
        self.assertEqual(1, smoke.exit_code)


if __name__ == "__main__":
    unittest.main()
