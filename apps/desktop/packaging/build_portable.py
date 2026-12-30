"""用当前 Windows Python 环境真实构建 PyInstaller onedir，再调用公开打包命令。"""
import argparse
import os
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
PACKAGING = Path(__file__).resolve().parent
ENTRY = PACKAGING / "portable_entry.py"
PACKAGE_COMMAND = PACKAGING / "portable_package.py"


class CommandError(RuntimeError):
    pass


def run(command, environment):
    completed = subprocess.run(command, cwd=ROOT, env=environment)
    if completed.returncode:
        raise CommandError(f"命令失败（退出码 {completed.returncode}）：{command[0]} {command[1]}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--work-dir", type=Path, required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--base-version", default="1.8.0")
    parser.add_argument("--run-id", default="local")
    parser.add_argument("--run-attempt", default="1")
    parser.add_argument("--source-date-epoch", type=int,
                        default=os.environ.get("SOURCE_DATE_EPOCH"))
    args = parser.parse_args(argv)
    if not ENTRY.is_file():
        parser.error(f"缺少真实打包入口：{ENTRY}")
    work = args.work_dir.resolve()
    spec = work / "spec"
    spec.mkdir(parents=True, exist_ok=True)
    environment = os.environ.copy()
    environment.pop("BIDMONITOR_DESKTOP_HOME", None)
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    environment["PYTHONHASHSEED"] = "0"
    try:
        run([
            sys.executable, "-m", "PyInstaller",
            "--noconfirm", "--clean", "--noupx", "--onedir", "--console",
            "--name", "BidMonitorDesktop",
            "--distpath", str(work / "dist"),
            "--workpath", str(work / "pyinstaller"),
            "--specpath", str(spec),
            "--contents-directory", "_internal",
            "--paths", str(ROOT),
            "--hidden-import", "pystray._win32",
            "--exclude-module", "apps.desktop.tests",
            "--exclude-module", "pytest",
            str(ENTRY),
        ], environment)
        command = [
            sys.executable, "-P", str(PACKAGE_COMMAND), "build",
            "--onedir", str(work / "dist" / "BidMonitorDesktop"),
            "--output-dir", str(args.output_dir.resolve()),
            "--commit", args.commit,
            "--base-version", args.base_version,
            "--run-id", str(args.run_id),
            "--run-attempt", str(args.run_attempt),
        ]
        if args.source_date_epoch is not None:
            command.extend(["--source-date-epoch", str(args.source_date_epoch)])
        run(command, environment)
        return 0
    except (CommandError, OSError) as error:
        print(f"错误：{error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
