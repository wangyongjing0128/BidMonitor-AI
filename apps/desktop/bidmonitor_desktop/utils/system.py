"""
系统工具模块
- 系统托盘
- 开机自启动
"""
import os
import subprocess
import sys
import threading
import logging
from .. import paths

try:
    import winreg
except ImportError:
    winreg = None  # 非 Windows 平台

PYSTRAY_AVAILABLE = False
PILLOW_AVAILABLE = False
TRAY_IMPORT_ERRORS = []
try:
    from pystray import Icon, MenuItem, Menu
    PYSTRAY_AVAILABLE = True
except Exception as error:
    # pystray 的 Linux 后端可能在 import 时连接显示器；无显示服务不是可启动托盘。
    Icon = MenuItem = Menu = None
    TRAY_IMPORT_ERRORS.append(f"pystray: {type(error).__name__}: {error}")
try:
    from PIL import Image, ImageDraw
    PILLOW_AVAILABLE = True
except Exception as error:
    Image = ImageDraw = None
    TRAY_IMPORT_ERRORS.append(f"Pillow: {type(error).__name__}: {error}")
TRAY_AVAILABLE = PYSTRAY_AVAILABLE and PILLOW_AVAILABLE
TRAY_IMPORT_ERROR = "；".join(TRAY_IMPORT_ERRORS)


def tray_dependency_diagnostics():
    """只读报告当前进程的真实导入结果；不探测其他应用或用户数据。"""
    return {
        "pystray": PYSTRAY_AVAILABLE,
        "pillow": PILLOW_AVAILABLE,
        "importable": TRAY_AVAILABLE,
    }


class AutoStartError(RuntimeError):
    """当前 Windows 用户自启动设置不可用或未按请求生效。"""


class AutoStart:
    """只读写当前 Windows 用户的专用 BidMonitor Run 值。"""

    REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
    APP_NAME = "BidMonitor"

    @classmethod
    def _require_windows(cls):
        if os.name != "nt" or winreg is None:
            raise AutoStartError("开机自启动仅支持当前 Windows 用户")

    @classmethod
    def command(cls):
        """返回本实例启动命令；调用本身不读其他值，也不修改注册表。"""
        cls._require_windows()
        arguments = ([sys.executable] if getattr(sys, "frozen", False) else
                     [sys.executable, str(paths.project_root() / "run_original.py")])
        return subprocess.list2cmdline(arguments)

    @classmethod
    def read(cls):
        """读取专用值；不存在返回 None，权限等真实错误不得伪装成未启用。"""
        cls._require_windows()
        try:
            with winreg.OpenKey(
                    winreg.HKEY_CURRENT_USER, cls.REG_PATH, 0, winreg.KEY_READ) as key:
                try:
                    value, _ = winreg.QueryValueEx(key, cls.APP_NAME)
                    return str(value)
                except FileNotFoundError:
                    return None
        except FileNotFoundError:
            return None
        except OSError as error:
            raise AutoStartError(f"无法读取当前 Windows 用户自启动设置：{error}") from error

    @classmethod
    def _write(cls, value):
        cls._require_windows()
        try:
            with winreg.CreateKeyEx(
                    winreg.HKEY_CURRENT_USER, cls.REG_PATH, 0, winreg.KEY_SET_VALUE) as key:
                winreg.SetValueEx(key, cls.APP_NAME, 0, winreg.REG_SZ, value)
        except OSError as error:
            raise AutoStartError(f"无法写入当前 Windows 用户自启动设置：{error}") from error

    @classmethod
    def _delete(cls):
        cls._require_windows()
        try:
            with winreg.OpenKey(
                    winreg.HKEY_CURRENT_USER, cls.REG_PATH, 0, winreg.KEY_SET_VALUE) as key:
                try:
                    winreg.DeleteValue(key, cls.APP_NAME)
                except FileNotFoundError:
                    pass
        except FileNotFoundError:
            pass
        except OSError as error:
            raise AutoStartError(f"无法删除当前 Windows 用户自启动设置：{error}") from error

    @classmethod
    def set_enabled(cls, enabled):
        expected = cls.command() if enabled else None
        if enabled:
            cls._write(expected)
        else:
            cls._delete()
        actual = cls.read()
        if actual != expected:
            raise AutoStartError("Windows 自启动设置写入后读回不一致")
        logging.info("[AutoStart] 当前用户 BidMonitor 自启动已%s", "启用" if enabled else "禁用")

    @classmethod
    def restore(cls, value):
        """只恢复本类的专用值；测试和失败回滚不得波及其他 Run 项。"""
        if value is None:
            cls._delete()
        else:
            cls._write(value)
        if cls.read() != value:
            raise AutoStartError("Windows 自启动原设置恢复后读回不一致")

    @classmethod
    def is_enabled(cls):
        try:
            return cls.read() is not None
        except AutoStartError:
            return False

    @classmethod
    def enable(cls, exe_path=None):
        """兼容旧调用；新代码通过 DesktopApplication 执行并处理失败回滚。"""
        try:
            if exe_path is None:
                cls.set_enabled(True)
            else:
                cls._write(exe_path)
                if cls.read() != exe_path:
                    raise AutoStartError("Windows 自启动设置写入后读回不一致")
            return True
        except AutoStartError as error:
            logging.error("[AutoStart] 启用失败: %s", error)
            return False

    @classmethod
    def disable(cls):
        try:
            cls.set_enabled(False)
            return True
        except AutoStartError as error:
            logging.error("[AutoStart] 禁用失败: %s", error)
            return False


class SystemTray:
    """真实 pystray 托盘；只有后端显示握手成功才报告已启动。"""

    def __init__(self, app_name="招标监控", on_show=None, on_quit=None):
        self.app_name = app_name
        self.on_show = on_show
        self.on_quit = on_quit
        self.icon = None
        self._running = False
        self._stopping = False
        self._tray_thread = None
        self._ready = threading.Event()
        self._startup_error = None

    def set_callbacks(self, on_show, on_quit):
        """由 GUI 组合根统一接线，测试 Adapter 也走同一生产路径。"""
        self.on_show = on_show
        self.on_quit = on_quit

    @property
    def stopping(self):
        """区分主动菜单退出/显示停止与后台期意外消失。"""
        return self._stopping

    @property
    def running(self):
        return bool(
            self._running and self._tray_thread and self._tray_thread.is_alive()
            and self.icon and self.icon.visible
        )

    def _create_icon_image(self):
        size = 64
        image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        draw = ImageDraw.Draw(image)
        draw.ellipse([4, 4, size - 4, size - 4], fill=(66, 133, 244, 255))
        draw.ellipse([20, 20, size - 20, size - 20], fill=(255, 255, 255, 255))
        return image

    def show(self, icon=None, item=None):
        """托盘“显示窗口”菜单的公共回调入口。"""
        if self.on_show:
            self.on_show()

    def quit(self, icon=None, item=None):
        """托盘“退出”菜单的公共回调入口；不是隐藏窗口。"""
        self.stop()
        if self.on_quit:
            self.on_quit()

    def start(self):
        """同步等待真实后端可见；失败时抛出原因，调用者不得隐藏窗口。"""
        if self.running:
            return True
        if not TRAY_AVAILABLE:
            detail = f"（{TRAY_IMPORT_ERROR}）" if TRAY_IMPORT_ERROR else ""
            raise RuntimeError(f"pystray/Pillow 或系统托盘后端不可用{detail}")
        self.stop()
        self._stopping = False
        self._ready = threading.Event()
        self._startup_error = None
        menu = Menu(
            MenuItem("显示窗口", self.show, default=True),
            MenuItem("退出", self.quit),
        )
        self.icon = Icon(
            name=self.app_name,
            icon=self._create_icon_image(),
            title=self.app_name,
            menu=menu,
        )

        def setup(icon):
            try:
                icon.visible = True
            except Exception as error:
                self._startup_error = error
            finally:
                self._ready.set()

        def run():
            try:
                self.icon.run(setup=setup)
            except Exception as error:
                self._startup_error = error
                self._ready.set()
            finally:
                self._running = False

        self._tray_thread = threading.Thread(
            target=run, daemon=True, name="BidMonitorSystemTray")
        self._tray_thread.start()
        if not self._ready.wait(8):
            self.stop()
            raise RuntimeError("等待系统托盘后端启动超时")
        if self._startup_error is not None:
            error = self._startup_error
            self.stop()
            raise RuntimeError(f"系统托盘后端错误：{error}") from error
        if not self._tray_thread.is_alive() or not self.icon.visible:
            self.stop()
            raise RuntimeError("系统托盘后端未保持运行")
        self._running = True
        logging.info("[SystemTray] 托盘后端已完成可见握手")
        return True

    def stop(self):
        self._stopping = True
        self._running = False
        icon = self.icon
        if icon is not None:
            try:
                icon.stop()
            except Exception as error:
                logging.warning("[SystemTray] 停止托盘后端失败: %s", error)
        thread = self._tray_thread
        if thread and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=3)
        self._tray_thread = None

    def update_title(self, title):
        if self.running:
            self.icon.title = title
