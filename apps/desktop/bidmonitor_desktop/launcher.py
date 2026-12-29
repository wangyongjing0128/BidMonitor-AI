"""Desktop GUI launch entry point."""
import sys


def main():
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

    from .gui import MonitorGUI
    app = MonitorGUI(application=application)
    return app.run()
