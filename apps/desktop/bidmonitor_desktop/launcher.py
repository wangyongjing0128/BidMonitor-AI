"""桌面版统一入口：无参数启动 GUI，有参数时提供同一应用的 CLI。"""
import sys
from contextlib import ExitStack


def _configure_standard_streams():
    """冻结 Windows 程序不能仅依赖环境变量；在任一入口输出中文前固定 UTF-8。"""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            reconfigure(encoding="utf-8", errors="strict")


def main(argv=None):
    _configure_standard_streams()
    arguments = list(argv or [])
    if arguments:
        from .main import main as cli_main
        return cli_main(arguments)

    try:
        # 路径选择在创建任何 Tk 根窗口之前完成；主循环异常不在这里误标为启动失败。
        from .application import DesktopApplication
        application = DesktopApplication()
    except (OSError, ValueError, RuntimeError) as error:
        print(f"桌面版启动失败：{error}", file=sys.stderr)
        try:
            import tkinter as tk
            from tkinter import messagebox
            root = tk.Tk()
            root.withdraw()
            messagebox.showerror("桌面版启动失败", str(error), parent=root)
            root.destroy()
        except Exception:
            # 无显示服务等环境下保留上面的中文 stderr，不用第二个异常覆盖根因。
            pass
        return 1

    stack = ExitStack()
    try:
        stack.enter_context(application.operation_guard())
    except RuntimeError as error:
        print(f"桌面版启动失败：{error}", file=sys.stderr)
        stack.close()
        return 1
    try:
        from .gui import MonitorGUI
        app = MonitorGUI(application=application)
        return app.run()
    finally:
        stack.close()
        application.close()
