"""用真实 Inno Setup 编译每用户 onedir 安装器，并核验 SHA-256 与最小部署清单。"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
PACKAGING = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from apps.desktop.bidmonitor_desktop import version as version_module
from apps.desktop.bidmonitor_desktop.version import BuildVersion
from apps.desktop.packaging.release_identity import ReleaseTagError, validate_release_tag_for_build
from apps.desktop.packaging.portable_package import (
    PRODUCT, collect_files, json_bytes, reject_excluded_content, sha256_file,
    validate_commit,
)


SCRIPT = PACKAGING / "installer.iss"
MARKER = PACKAGING / "installed.marker"
DATA_HOME = r"%LOCALAPPDATA%\BidMonitor\Desktop"


class CommandError(RuntimeError):
    pass


def find_iscc(explicit=None):
    if explicit:
        candidate = Path(explicit).expanduser().resolve()
        if not candidate.is_file():
            raise CommandError(f"Inno Setup 编译器不存在：{candidate}")
        return candidate
    found = shutil.which("ISCC.exe") or shutil.which("ISCC")
    candidates = [Path(found)] if found else [
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
        / "Inno Setup 6" / "ISCC.exe",
        Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
        / "Inno Setup 6" / "ISCC.exe",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()
    raise CommandError("未找到 Inno Setup 6 ISCC；请安装后重试或用 --iscc 指定公开编译器")


def read_build_version(onedir, commit, base_version, release_tag=None):
    build_info_path = onedir / "BUILD-INFO.json"
    try:
        info = json.loads(build_info_path.read_text(encoding="utf-8"))
        if not isinstance(info, dict):
            raise ValueError("BUILD-INFO.json 必须是对象")
        build = BuildVersion(
            commit=info.get("commit", ""),
            channel=info.get("release_channel"),
            candidate=info.get("release_candidate"),
            base_version=info.get("base_version", version_module.VERSION),
        )
    except (OSError, ValueError, TypeError) as error:
        raise CommandError(f"onedir 缺少可信 BUILD-INFO.json：{error}") from None
    expected_formal = build.release_channel == "stable"
    if info.get("formal_release") is not expected_formal:
        raise CommandError("onedir formal_release 与发布通道不一致")
    try:
        validate_release_tag_for_build(release_tag, build)
        validate_release_tag_for_build(info.get("release_tag"), build)
    except ReleaseTagError as error:
        raise CommandError(f"onedir 发布标签不一致：{error}") from None
    if (release_tag != info.get("release_tag")
            or build.commit != commit or build.base_version != base_version
            or info.get("version") != build.display_version
            or info.get("base_version") != build.base_version):
        raise CommandError("onedir 版本身份、发布标签、完整提交与安装器命令不一致")
    return build


def installer_name(build):
    return f"{PRODUCT}-Setup-{build.display_version}.{build.commit[:12]}-windows-x64.exe"


def build_installer(args):
    commit = validate_commit(args.commit)
    onedir = args.onedir.resolve()
    files = collect_files(onedir)
    reject_excluded_content(onedir, files)
    base_version = version_module.VERSION if args.base_version is None else args.base_version
    build = read_build_version(onedir, commit, base_version, args.release_tag)
    if not SCRIPT.is_file() or not MARKER.is_file():
        raise CommandError("缺少 Inno Setup 脚本或安装模式标记")
    iscc = find_iscc(args.iscc)
    output = args.output_dir.resolve()
    output.mkdir(parents=True, exist_ok=True)
    name = installer_name(build)
    numeric_version = build.base_version + ".0"
    command = [
        str(iscc), "/Qp",
        f"/DSourceDir={onedir}",
        f"/DRepositoryRoot={ROOT}",
        f"/DOutputDir={output}",
        f"/DOutputBaseFilename={Path(name).stem}",
        f"/DDisplayVersion={build.display_version}",
        f"/DReleaseChannel={build.release_channel}",
        f"/DBuildCommit={commit}",
        f"/DFileVersion={numeric_version}",
        str(SCRIPT),
    ]
    if build.candidate is not None:
        command.insert(-1, f"/DReleaseCandidate={build.candidate}")
    if args.sign_tool:
        command.insert(1, f"/DSignToolName={args.sign_tool}")
    completed = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if completed.returncode:
        raise CommandError(
            f"Inno Setup 编译失败（{completed.returncode}）："
            f"{(completed.stderr or completed.stdout)[-3000:]}")
    installer = output / name
    if not installer.is_file() or installer.stat().st_size == 0:
        raise CommandError("ISCC 返回成功但没有生成预期安装器")

    digest = sha256_file(installer)
    checksum = Path(str(installer) + ".sha256")
    checksum.write_text(f"{digest} *{installer.name}\n", encoding="ascii")
    entries = [{
        "path": path.relative_to(onedir).as_posix(),
        "size_bytes": path.stat().st_size,
        "sha256": sha256_file(path),
    } for path in files]
    manifest = {
        "schema_version": 1,
        "installer": installer.name,
        "installer_sha256": digest,
        "installer_size_bytes": installer.stat().st_size,
        "version": build.display_version,
        "base_version": build.base_version,
        "release_channel": build.release_channel,
        "release_candidate": build.candidate,
        "release_tag": args.release_tag,
        "commit": commit,
        "github_run_id": str(args.run_id),
        "github_run_attempt": str(args.run_attempt),
        "formal_release": build.release_channel == "stable",
        "packaging": "inno-setup-pyinstaller-onedir",
        "install_scope": "current-user",
        "requires_administrator": False,
        "privileges_required": "lowest",
        "data_home": DATA_HOME,
        "upgrade_backup": "verified-ordinary-config-and-sqlite-before-file-replacement",
        "uninstall_default": "retain",
        "uninstall_delete_confirmation": "彻底删除桌面数据",
        "file_count": len(entries),
        "total_onedir_bytes": sum(entry["size_bytes"] for entry in entries),
        "included": [
            "安装所需的 PyInstaller onedir 主程序、_internal 运行文件和安装标记",
            "应用 MIT LICENSE.txt 与同源版本身份；不包含秘密配置",
        ],
        "excluded": [
            "源码仓库、测试、测试文档、构建缓存、用户数据、日志、数据库与凭据",
        ],
        "files": entries,
    }
    manifest_path = Path(str(installer) + ".manifest.json")
    manifest_path.write_bytes(json_bytes(manifest))
    verify_installer(argparse.Namespace(installer=installer, checksum=checksum, manifest=manifest_path))
    return installer


def read_expected_checksum(installer, checksum):
    line = checksum.read_text(encoding="ascii").strip()
    match = re.fullmatch(r"([0-9a-fA-F]{64}) [ *]" + re.escape(installer.name), line)
    if not match:
        raise CommandError("安装器 SHA-256 文件格式或目标文件名不正确")
    return match.group(1).lower()


def verify_installer(args):
    return verify_installer_paths(args.installer, args.checksum, args.manifest)


def verify_installer_paths(installer, checksum=None, manifest=None):
    installer = Path(installer).resolve()
    checksum = Path(checksum) if checksum else Path(str(installer) + ".sha256")
    manifest_path = Path(manifest) if manifest else Path(str(installer) + ".manifest.json")
    expected = read_expected_checksum(installer, checksum)
    actual = sha256_file(installer)
    if actual != expected:
        raise CommandError(f"安装器 SHA-256 不匹配：期望 {expected}，实际 {actual}")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise CommandError(f"安装器清单无效：{error}") from None
    if not isinstance(manifest, dict):
        raise CommandError("安装器清单必须是 JSON 对象")
    commit = validate_commit(manifest.get("commit", ""))
    build = BuildVersion(
        commit=commit, channel=manifest.get("release_channel"),
        candidate=manifest.get("release_candidate"),
        base_version=manifest.get("base_version"),
    )
    expected_formal = build.release_channel == "stable"
    release_tag = manifest.get("release_tag")
    try:
        validate_release_tag_for_build(release_tag, build)
    except ReleaseTagError as error:
        raise CommandError(str(error)) from None
    if (installer.name != installer_name(build) or manifest.get("installer") != installer.name
            or manifest.get("installer_sha256") != actual
            or manifest.get("installer_size_bytes") != installer.stat().st_size
            or manifest.get("version") != build.display_version
            or manifest.get("base_version") != build.base_version
            or manifest.get("formal_release") is not expected_formal
            or manifest.get("packaging") != "inno-setup-pyinstaller-onedir"
            or manifest.get("install_scope") != "current-user"
            or manifest.get("requires_administrator") is not False
            or manifest.get("privileges_required") != "lowest"
            or manifest.get("data_home") != DATA_HOME
            or manifest.get("uninstall_default") != "retain"
            or manifest.get("uninstall_delete_confirmation") != "彻底删除桌面数据"):
        raise CommandError("安装器文件名、哈希、版本或每用户/数据保留契约不一致")
    files = manifest.get("files")
    if not isinstance(files, list) or manifest.get("file_count") != len(files):
        raise CommandError("安装器 onedir 文件清单或数量无效")
    seen_paths = set()
    for entry in files:
        if (not isinstance(entry, dict) or set(entry) != {"path", "size_bytes", "sha256"}
                or not isinstance(entry["path"], str) or entry["path"] in seen_paths
                or type(entry["size_bytes"]) is not int or entry["size_bytes"] < 0
                or not isinstance(entry["sha256"], str)
                or not re.fullmatch(r"[0-9a-f]{64}", entry["sha256"])):
            raise CommandError("安装器 onedir 清单包含无效或重复项目")
        seen_paths.add(entry["path"])
    if (type(manifest.get("total_onedir_bytes")) is not int
            or manifest["total_onedir_bytes"] != sum(entry["size_bytes"] for entry in files)):
        raise CommandError("安装器 onedir 清单总体积无效")
    return {
        "status": "passed", "installer": str(installer), "sha256": actual,
        "version": build.display_version, "release_channel": build.release_channel,
        "requires_administrator": False, "uninstall_default": "retain",
    }


def parser():
    command = argparse.ArgumentParser(description=__doc__)
    commands = command.add_subparsers(dest="command", required=True)
    build = commands.add_parser("build", help="调用真实 ISCC 构建安装器")
    build.add_argument("--onedir", type=Path, required=True)
    build.add_argument("--output-dir", type=Path, required=True)
    build.add_argument("--iscc")
    build.add_argument("--commit", required=True)
    build.add_argument("--base-version", default=None,
                       help="默认取 version.py 的 VERSION；必须与 onedir 基础版本一致")
    build.add_argument("--release-tag", help="必须与 onedir 中经确认的发布标签一致")
    build.add_argument("--run-id", default="local")
    build.add_argument("--run-attempt", default="1")
    build.add_argument(
        "--sign-tool",
        help="可选：Inno 已配置的签名工具名称；默认不签名，不读取或生成证书",
    )
    verify = commands.add_parser("verify", help="核验安装器 SHA-256 和每用户最小部署清单")
    verify.add_argument("--installer", type=Path, required=True)
    verify.add_argument("--checksum", type=Path)
    verify.add_argument("--manifest", type=Path)
    return command


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        result = build_installer(args) if args.command == "build" else verify_installer(args)
        if isinstance(result, Path):
            result = {"status": "passed", "installer": str(result)}
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (CommandError, OSError, ValueError, KeyError, TypeError) as error:
        print(f"错误：{error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
