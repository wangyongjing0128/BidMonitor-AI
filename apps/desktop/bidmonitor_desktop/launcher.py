"""桌面版统一入口：无参数启动 GUI，有参数时提供同一应用的 CLI。"""
import sys


def main(argv=None):
    arguments = list(sys.argv[1:] if argv is None else argv)
    if arguments:
        from .main import main as cli_main
        return cli_main(arguments)

    from .gui import main as gui_main
    return gui_main()
