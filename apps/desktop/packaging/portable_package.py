"""从真实 PyInstaller onedir 创建或核验最小 Windows 便携 ZIP（开发、RC 或正式）。"""
import argparse
import hashlib
import json
import os
import re
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath


ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from apps.desktop.bidmonitor_desktop import version as version_module
from apps.desktop.bidmonitor_desktop.version import BuildVersion
from apps.desktop.packaging.release_identity import (
    ReleaseTagError, identity_for_tag, validate_release_tag_for_build,
)


PRODUCT = "BidMonitorDesktop"


def milestone_for(build):
    if build.release_channel == "development":
        return f"{build.base_version}-development-milestone"
    if build.release_channel == "release-candidate":
        return f"{build.base_version}-rc.{build.candidate}-candidate"
    return f"{build.base_version}-release"


LICENSE_FILE = Path(__file__).with_name("LICENSE.txt")


class CommandError(RuntimeError):
    pass


def sha256_bytes(content):
    return hashlib.sha256(content).hexdigest()


def sha256_file(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")


def source_datetime(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc)


def validate_commit(commit):
    if not isinstance(commit, str) or not re.fullmatch(r"[0-9a-fA-F]{40}", commit):
        raise CommandError("--commit 必须是完整的 40 位 Git 提交 SHA")
    return commit.lower()


def collect_files(onedir):
    if not onedir.is_dir() or onedir.name != PRODUCT:
        raise CommandError(f"--onedir 必须指向名为 {PRODUCT} 的 PyInstaller 目录")
    executable = onedir / f"{PRODUCT}.exe"
    internal = onedir / "_internal"
    if not executable.is_file():
        raise CommandError("onedir 缺少主程序 BidMonitorDesktop.exe")
    if not internal.is_dir() or not any(path.is_file() for path in internal.rglob("*")):
        raise CommandError("onedir 缺少非空 _internal 运行依赖目录；不接受 one-file 替代")
    files = []
    for path in sorted(onedir.rglob("*")):
        if path.is_symlink():
            raise CommandError(f"便携包不允许符号链接：{path.relative_to(onedir)}")
        if path.is_file():
            files.append(path)
    return files


FORBIDDEN_PARTS = {
    ".git", ".github", "__pycache__", "test", "tests", "doc", "docs",
    "evidence", "acceptance", "runtime", "original_desktop", "build", "dist",
}
FORBIDDEN_NAMES = {
    "user_config.json", "server_config.json", "config.yaml", "config.yml",
    "output_log.txt", "credentials.json", "secrets.json", "token.txt",
}
FORBIDDEN_SUFFIXES = {
    ".db", ".db3", ".sqlite", ".sqlite3", ".mdb", ".log", ".pyc", ".pyo", ".spec",
    ".key", ".pfx", ".p12", ".ppk", ".bak", ".tmp", ".md", ".rst",
}


def reject_excluded_name(relative):
    pure = PurePosixPath(relative.as_posix().lower())
    allowed_root_files = {f"{PRODUCT.lower()}.exe", "build-info.json", "license.txt"}
    allowed_public_ca = "_internal/certifi/cacert.pem"
    unexpected_root = (
        not pure.parts or
        (pure.parts[0] != "_internal" and
         (len(pure.parts) != 1 or pure.name not in allowed_root_files))
    )
    private_configuration = pure.suffix in {".json", ".yaml", ".yml"} and pure.as_posix() != "build-info.json"
    private_key = pure.suffix == ".pem" and pure.as_posix() != allowed_public_ca
    if (unexpected_root or private_configuration or private_key or
            set(pure.parts) & FORBIDDEN_PARTS or pure.name in FORBIDDEN_NAMES or
            pure.name == ".env" or pure.name.startswith(".env.") or
            pure.suffix in FORBIDDEN_SUFFIXES):
        raise CommandError(f"最小部署规则要求排除该文件：{relative.as_posix()}")


def reject_excluded_content(onedir, files):
    for path in files:
        reject_excluded_name(path.relative_to(onedir))


def build_archive(args):
    onedir = args.onedir.resolve()
    commit = validate_commit(args.commit)
    base_version = version_module.VERSION if args.base_version is None else args.base_version
    if args.release_tag is None:
        build_version = BuildVersion(
            commit=commit, channel="development", base_version=base_version)
        release_tag = None
        formal_release = False
    else:
        identity = identity_for_tag(args.release_tag, commit)
        build_version = identity["build"]
        if base_version != build_version.base_version:
            raise CommandError("--base-version 必须与发布标签的基础版本一致")
        release_tag = identity["tag"]
        formal_release = identity["formal_release"]
    milestone = milestone_for(build_version)
    output = args.output_dir.resolve()
    output.mkdir(parents=True, exist_ok=True)
    timestamp = source_datetime(args.source_date_epoch)
    build_info = {
        "schema_version": 1,
        "product": PRODUCT,
        "version": build_version.display_version,
        "base_version": build_version.base_version,
        "milestone": milestone,
        "release_channel": build_version.release_channel,
        "release_candidate": build_version.candidate,
        "release_tag": release_tag,
        "formal_release": formal_release,
        "commit": commit,
        "github_run_id": str(args.run_id),
        "github_run_attempt": str(args.run_attempt),
        "built_at": timestamp.isoformat().replace("+00:00", "Z"),
        "platform": "windows-x64",
        "packaging": "pyinstaller-onedir",
    }
    if not LICENSE_FILE.is_file():
        raise CommandError("缺少随包 MIT LICENSE.txt")
    (onedir / "BUILD-INFO.json").write_bytes(json_bytes(build_info))
    (onedir / "LICENSE.txt").write_bytes(LICENSE_FILE.read_bytes())
    files = collect_files(onedir)
    reject_excluded_content(onedir, files)
    archive = output / f"{PRODUCT}-{build_version.display_version}.{commit[:12]}-windows-x64.zip"
    zip_timestamp = timestamp.timetuple()[:6]
    entries = []
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as package:
        for path in files:
            relative = path.relative_to(onedir).as_posix()
            archive_name = f"{PRODUCT}/{relative}"
            content = path.read_bytes()
            info = zipfile.ZipInfo(archive_name, zip_timestamp)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            package.writestr(info, content)
            entries.append({
                "path": archive_name,
                "size_bytes": len(content),
                "sha256": sha256_bytes(content),
            })
    digest = sha256_file(archive)
    checksum = Path(str(archive) + ".sha256")
    checksum.write_text(f"{digest} *{archive.name}\n", encoding="ascii")
    manifest_path = Path(str(archive) + ".manifest.json")
    manifest = {
        "schema_version": 1,
        "archive": archive.name,
        "archive_sha256": digest,
        "archive_size_bytes": archive.stat().st_size,
        "version": build_version.display_version,
        "base_version": build_version.base_version,
        "commit": commit,
        "release_channel": build_version.release_channel,
        "release_candidate": build_version.candidate,
        "release_tag": release_tag,
        "milestone": milestone,
        "formal_release": formal_release,
        "file_count": len(entries),
        "total_uncompressed_bytes": sum(entry["size_bytes"] for entry in entries),
        "included": [
            "PyInstaller onedir 主程序与 _internal 运行依赖",
            "BUILD-INFO.json 发布通道、标签、提交和 Actions run 标识",
            "应用 MIT LICENSE.txt",
        ],
        "excluded": [
            ".git、用户数据、数据库、日志、凭据和私人配置",
            "测试、测试证据、与运行无关的文档、构建目录和开发缓存",
        ],
        "files": entries,
    }
    manifest_path.write_bytes(json_bytes(manifest))
    verify_archive(argparse.Namespace(archive=archive, checksum=checksum, manifest=manifest_path))
    return archive


def read_expected_checksum(archive, checksum):
    line = checksum.read_text(encoding="ascii").strip()
    match = re.fullmatch(r"([0-9a-fA-F]{64}) [ *]" + re.escape(archive.name), line)
    if not match:
        raise CommandError("SHA-256 文件格式或目标文件名不正确")
    return match.group(1).lower()


def verify_archive(args):
    return verify_archive_paths(args.archive, args.checksum, args.manifest)


def verify_archive_paths(archive, checksum=None, manifest=None):
    archive = Path(archive).resolve()
    checksum = Path(checksum) if checksum else Path(str(archive) + ".sha256")
    manifest_path = Path(manifest) if manifest else Path(str(archive) + ".manifest.json")
    expected = read_expected_checksum(archive, checksum)
    actual = sha256_file(archive)
    if actual != expected:
        raise CommandError(f"ZIP SHA-256 不匹配：期望 {expected}，实际 {actual}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(manifest, dict):
        raise CommandError("便携包清单必须是 JSON 对象")
    files = manifest.get("files")
    if not isinstance(files, list) or manifest.get("file_count") != len(files):
        raise CommandError("清单 files 列表或 file_count 无效")
    seen_paths = set()
    for entry in files:
        if (not isinstance(entry, dict) or set(entry) != {"path", "size_bytes", "sha256"}
                or not isinstance(entry["path"], str) or entry["path"] in seen_paths
                or type(entry["size_bytes"]) is not int or entry["size_bytes"] < 0
                or not isinstance(entry["sha256"], str)
                or not re.fullmatch(r"[0-9a-f]{64}", entry["sha256"])):
            raise CommandError("清单 files 包含无效或重复条目")
        seen_paths.add(entry["path"])
    if f"{PRODUCT}/BUILD-INFO.json" not in seen_paths or f"{PRODUCT}/LICENSE.txt" not in seen_paths:
        raise CommandError("便携包清单缺少 BUILD-INFO.json 或 LICENSE.txt")
    if manifest.get("archive") != archive.name or manifest.get("archive_sha256") != actual:
        raise CommandError("清单未对应当前 ZIP 或其 SHA-256")
    manifest_commit = validate_commit(manifest.get("commit", ""))
    manifest_version = BuildVersion(
        commit=manifest_commit,
        channel=manifest.get("release_channel"),
        candidate=manifest.get("release_candidate"),
        base_version=manifest.get("base_version"),
    )
    expected_formal = manifest_version.release_channel == "stable"
    if manifest.get("formal_release") is not expected_formal:
        raise CommandError("产物 formal_release 与发布通道不一致")
    release_tag = manifest.get("release_tag")
    try:
        validate_release_tag_for_build(release_tag, manifest_version)
    except ReleaseTagError as error:
        raise CommandError(str(error)) from None
    milestone = milestone_for(manifest_version)
    if manifest.get("milestone") != milestone:
        raise CommandError("产物缺少与唯一版本来源一致的里程碑标识")
    expected_archive = (
        f"{PRODUCT}-{manifest_version.display_version}."
        f"{manifest_commit[:12]}-windows-x64.zip"
    )
    if (archive.name != expected_archive or
            manifest.get("version") != manifest_version.display_version or
            manifest.get("base_version") != manifest_version.base_version or
            manifest.get("release_channel") != manifest_version.release_channel):
        raise CommandError("清单版本、完整提交与唯一版本来源或 ZIP 文件名不一致")
    with zipfile.ZipFile(archive) as package:
        damaged = package.testzip()
        if damaged:
            raise CommandError(f"ZIP CRC 校验失败：{damaged}")
        names = package.namelist()
        expected_entries = {entry["path"]: entry for entry in files}
        if len(names) != len(set(names)) or set(names) != set(expected_entries):
            raise CommandError("ZIP 文件集合与清单不一致")
        for name in names:
            path = PurePosixPath(name)
            if path.is_absolute() or ".." in path.parts or not name.startswith(PRODUCT + "/"):
                raise CommandError(f"ZIP 含不安全或越界路径：{name}")
            reject_excluded_name(path.relative_to(PRODUCT))
            content = package.read(name)
            entry = expected_entries[name]
            if entry["sha256"] != sha256_bytes(content) or entry["size_bytes"] != len(content):
                raise CommandError(f"ZIP 内容与逐项清单不一致：{name}")
        build_info = json.loads(package.read(f"{PRODUCT}/BUILD-INFO.json"))
        if not isinstance(build_info, dict):
            raise CommandError("包内 BUILD-INFO.json 必须是 JSON 对象")
        build_commit = validate_commit(build_info.get("commit", ""))
        expected_build = BuildVersion(
            commit=build_commit,
            channel=build_info.get("release_channel"),
            candidate=build_info.get("release_candidate"),
            base_version=build_info.get("base_version"),
        )
        if (build_info.get("milestone") != milestone or
                build_info.get("formal_release") is not expected_formal):
            raise CommandError("包内 BUILD-INFO.json 的发布通道或正式标识不一致")
        if (build_commit != manifest_commit or
                build_info.get("version") != expected_build.display_version or
                build_info.get("base_version") != expected_build.base_version or
                build_info.get("release_channel") != expected_build.release_channel or
                build_info.get("release_tag") != release_tag):
            raise CommandError("包内构建版本、发布标签或完整提交与清单不一致")
    if manifest.get("total_uncompressed_bytes") != sum(
            entry["size_bytes"] for entry in files):
        raise CommandError("清单总体积不正确")
    if manifest.get("archive_size_bytes") != archive.stat().st_size:
        raise CommandError("清单 ZIP 体积不正确")
    return {
        "status": "passed",
        "archive": str(archive),
        "sha256": actual,
        "file_count": len(files),
        "total_uncompressed_bytes": manifest["total_uncompressed_bytes"],
    }


def parser():
    command = argparse.ArgumentParser(description=__doc__)
    commands = command.add_subparsers(dest="command", required=True)
    build = commands.add_parser("build", help="打包已生成的 PyInstaller onedir")
    build.add_argument("--onedir", type=Path, required=True)
    build.add_argument("--output-dir", type=Path, required=True)
    build.add_argument("--commit", required=True)
    build.add_argument(
        "--base-version", default=None,
        help="受控原生验收构建输入；默认取 version.py VERSION，仅允许数字 x.y.z",
    )
    build.add_argument(
        "--release-tag",
        help="经确认的 v1.8.0 或 v1.8.0-rc.N；省略时只构建开发通道",
    )
    build.add_argument("--run-id", default="local")
    build.add_argument("--run-attempt", default="1")
    build.add_argument("--source-date-epoch", type=int,
                       default=int(os.environ.get("SOURCE_DATE_EPOCH", str(int(datetime.now(timezone.utc).timestamp())))))
    verify = commands.add_parser("verify", help="核验 ZIP、SHA-256 和逐项清单")
    verify.add_argument("--archive", type=Path, required=True)
    verify.add_argument("--checksum", type=Path)
    verify.add_argument("--manifest", type=Path)
    return command


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        result = build_archive(args) if args.command == "build" else verify_archive(args)
        if isinstance(result, Path):
            result = {"status": "passed", "archive": str(result)}
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (CommandError, OSError, ValueError, KeyError, TypeError, zipfile.BadZipFile) as error:
        print(f"错误：{error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
