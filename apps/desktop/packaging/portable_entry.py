"""PyInstaller 的真实入口；无参数 GUI，有参数 CLI。"""
from apps.desktop.bidmonitor_desktop.launcher import main


if __name__ == "__main__":
    raise SystemExit(main())
