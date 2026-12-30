"""从已核验的便携包和安装器形成完整 RC/正式 Release 目录，并公开复核。"""
import argparse
import hashlib
import json
import re
import shutil
import sys
import zipfile
import zlib
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from apps.desktop.packaging.release_identity import identity_for_tag, public_plan
from apps.desktop.packaging import installer_package, portable_package


RELEASE_DOCS = ROOT / "apps" / "desktop" / "docs" / "release"
DOCUMENTS = {
    "USER-GUIDE.zh-CN.md": RELEASE_DOCS / "USER-GUIDE.zh-CN.md",
    "RELEASE-NOTES.md": RELEASE_DOCS / "RELEASE-NOTES.md",
    "SMARTSCREEN.md": RELEASE_DOCS / "SMARTSCREEN.md",
    "LICENSE.txt": ROOT / "LICENSE",
}
DELIVERY_MANIFEST = "RELEASE-MANIFEST.json"
CHECKSUMS = "SHA256SUMS.txt"


class ReleaseCommandError(RuntimeError):
    pass


def _one_file(directory, suffix):
    files = sorted(path for path in Path(directory).glob("*" + suffix) if path.is_file())
    if len(files) != 1:
        raise ReleaseCommandError(f"{directory} 必须恰含一个 {suffix} 产物，实际 {len(files)} 个")
    return files[0]


def _read_json(path):
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ReleaseCommandError(f"清单必须是 JSON 对象：{path.name}")
    return value


def _verify_package_identity(manifest, identity, kind):
    expected_fields = {
        "commit": identity["commit"],
        "release_tag": identity["tag"],
        "version": identity["version"],
        "base_version": identity["base_version"],
        "release_channel": identity["release_channel"],
        "release_candidate": identity["release_candidate"],
        "formal_release": identity["formal_release"],
    }
    for key, expected in expected_fields.items():
        if manifest.get(key) != expected:
            raise ReleaseCommandError(f"{kind}清单字段 {key} 与确认的发布标签不一致")


def canonical_document_bytes(source):
    """发布文档统一规范为 UTF-8 LF 字节，避免 Windows checkout CRLF 造成跨平台字节漂移。"""
    return Path(source).read_bytes().replace(b"\r\n", b"\n")


def _asset(path):
    return {
        "size_bytes": path.stat().st_size,
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
    }


def _write_checksums(delivery):
    paths = sorted(
        (path for path in delivery.iterdir() if path.is_file() and path.name != CHECKSUMS),
        key=lambda path: path.name,
    )
    content = "".join(f"{_asset(path)['sha256']} *{path.name}\n" for path in paths)
    (delivery / CHECKSUMS).write_text(content, encoding="ascii", newline="\n")


def finalize_delivery(tag, commit, portable_dir, installer_dir, output_dir):
    identity = identity_for_tag(tag, commit)
    archive = _one_file(portable_dir, ".zip")
    installer = _one_file(installer_dir, ".exe")
    archive_manifest_path = Path(str(archive) + ".manifest.json")
    installer_manifest_path = Path(str(installer) + ".manifest.json")

    # Complete both package verifications before creating any publishable directory.
    portable_package.verify_archive_paths(
        archive, checksum=Path(str(archive) + ".sha256"), manifest=archive_manifest_path,
    )
    installer_package.verify_installer_paths(
        installer, checksum=Path(str(installer) + ".sha256"), manifest=installer_manifest_path,
    )
    _verify_package_identity(_read_json(archive_manifest_path), identity, "便携包")
    _verify_package_identity(_read_json(installer_manifest_path), identity, "安装器")
    canonical_docs = {}
    for name, source in DOCUMENTS.items():
        if not source.is_file():
            raise ReleaseCommandError(f"缺少非空发布文档：{name}")
        # Precheck once into memory before creating output so failures leave no half-created directory.
        data = canonical_document_bytes(source)
        if not data.strip() or b"\r" in data:
            raise ReleaseCommandError(f"发布文档包含非规范 CR 字节或为空：{name}")
        try:
            data.decode("utf-8")
        except UnicodeDecodeError as error:
            raise ReleaseCommandError(f"发布文档不是有效 UTF-8：{name}：{error}") from None
        canonical_docs[name] = data

    output = Path(output_dir).resolve()
    if output.exists():
        raise ReleaseCommandError("发布输出目录必须不存在，拒绝覆盖或混入旧资产")
    output.mkdir(parents=True)
    package_sources = {
        archive.name: archive,
        archive_manifest_path.name: archive_manifest_path,
        Path(str(archive) + ".sha256").name: Path(str(archive) + ".sha256"),
        installer.name: installer,
        installer_manifest_path.name: installer_manifest_path,
        Path(str(installer) + ".sha256").name: Path(str(installer) + ".sha256"),
    }
    for name, source in package_sources.items():
        shutil.copyfile(source, output / name)
    for name, data in canonical_docs.items():
        (output / name).write_bytes(data)
    asset_names = sorted(set(package_sources) | set(DOCUMENTS))
    assets = {name: _asset(output / name) for name in asset_names}
    manifest = {
        "schema_version": 1,
        "product": "BidMonitorDesktop",
        "release_tag": identity["tag"],
        "version": identity["version"],
        "base_version": identity["base_version"],
        "release_channel": identity["release_channel"],
        "release_candidate": identity["release_candidate"],
        "prerelease": identity["prerelease"],
        "formal_release": identity["formal_release"],
        "commit": identity["commit"],
        "platform": "windows-x64",
        "assets": assets,
    }
    (output / DELIVERY_MANIFEST).write_bytes(portable_package.json_bytes(manifest))
    _write_checksums(output)
    return verify_delivery(output, expected_tag=tag, expected_commit=commit)


def verify_delivery(delivery, expected_tag=None, expected_commit=None):
    delivery = Path(delivery).resolve()
    if not delivery.is_dir():
        raise ReleaseCommandError("发布目录不存在")
    paths = list(delivery.iterdir())
    if any(path.is_symlink() or not path.is_file() for path in paths):
        raise ReleaseCommandError("发布目录只允许普通文件，不允许子目录或符号链接")
    actual_names = {path.name for path in paths}
    if DELIVERY_MANIFEST not in actual_names or CHECKSUMS not in actual_names:
        raise ReleaseCommandError("发布目录缺少汇总清单或 SHA256SUMS.txt")
    manifest = _read_json(delivery / DELIVERY_MANIFEST)
    identity = identity_for_tag(manifest.get("release_tag"), manifest.get("commit"))
    if expected_tag is not None and identity["tag"] != expected_tag:
        raise ReleaseCommandError("发布目录标签与预期标签不一致")
    if expected_commit is not None and identity["commit"] != expected_commit.lower():
        raise ReleaseCommandError("发布目录提交与预期提交不一致")
    expected_fields = {
        "version": identity["version"],
        "base_version": identity["base_version"],
        "release_channel": identity["release_channel"],
        "release_candidate": identity["release_candidate"],
        "prerelease": identity["prerelease"],
        "formal_release": identity["formal_release"],
        "platform": "windows-x64",
    }
    for key, expected in expected_fields.items():
        if manifest.get(key) != expected:
            raise ReleaseCommandError(f"汇总清单字段 {key} 与发布身份不一致")

    assets = manifest.get("assets")
    if not isinstance(assets, dict) or not assets:
        raise ReleaseCommandError("汇总清单缺少资产")
    expected_assets = actual_names - {DELIVERY_MANIFEST, CHECKSUMS}
    if set(assets) != expected_assets or not set(DOCUMENTS).issubset(assets):
        raise ReleaseCommandError("发布文件集合、文档或汇总清单不一致")
    for name in DOCUMENTS:
        doc_bytes = (delivery / name).read_bytes()
        if b"\r" in doc_bytes or not doc_bytes.strip():
            raise ReleaseCommandError(f"发布文档不是规范 UTF-8 LF 非空文本：{name}")
        doc_bytes.decode("utf-8")
    for name, entry in assets.items():
        if (Path(name).name != name or not isinstance(entry, dict)
                or set(entry) != {"size_bytes", "sha256"}
                or type(entry.get("size_bytes")) is not int
                or not isinstance(entry.get("sha256"), str)
                or not re.fullmatch(r"[0-9a-f]{64}", entry["sha256"])):
            raise ReleaseCommandError(f"汇总资产条目无效：{name}")
        path = delivery / name
        if _asset(path) != entry:
            raise ReleaseCommandError(f"发布资产大小或 SHA-256 不一致：{name}")

    archives = [name for name in assets if name.endswith(".zip")]
    installers = [name for name in assets if name.endswith(".exe")]
    if len(archives) != 1 or len(installers) != 1:
        raise ReleaseCommandError("发布目录必须恰含一个便携 ZIP 和一个安装器 EXE")
    for package in (*archives, *installers):
        for suffix in (".sha256", ".manifest.json"):
            if package + suffix not in assets:
                raise ReleaseCommandError(f"产物缺少旁置 {suffix}：{package}")
    archive = delivery / archives[0]
    installer = delivery / installers[0]
    portable_package.verify_archive_paths(
        archive, checksum=Path(str(archive) + ".sha256"),
        manifest=Path(str(archive) + ".manifest.json"),
    )
    installer_package.verify_installer_paths(
        installer, checksum=Path(str(installer) + ".sha256"),
        manifest=Path(str(installer) + ".manifest.json"),
    )
    _verify_package_identity(
        _read_json(Path(str(archive) + ".manifest.json")), identity, "便携包",
    )
    _verify_package_identity(
        _read_json(Path(str(installer) + ".manifest.json")), identity, "安装器",
    )

    checksum_lines = (delivery / CHECKSUMS).read_text(encoding="ascii").splitlines()
    observed = {}
    for line in checksum_lines:
        match = re.fullmatch(r"([0-9a-f]{64}) \*([^/\\]+)", line)
        if match is None or match.group(2) in observed:
            raise ReleaseCommandError("SHA256SUMS.txt 格式、路径或重复条目无效")
        observed[match.group(2)] = match.group(1)
    if set(observed) != actual_names - {CHECKSUMS}:
        raise ReleaseCommandError("SHA256SUMS.txt 未精确覆盖发布目录文件")
    for name, digest in observed.items():
        if _asset(delivery / name)["sha256"] != digest:
            raise ReleaseCommandError(f"SHA256SUMS.txt 校验失败：{name}")
    return {
        "status": "passed",
        "delivery_dir": str(delivery),
        "release_tag": identity["tag"],
        "version": identity["version"],
        "release_channel": identity["release_channel"],
        "prerelease": identity["prerelease"],
        "formal_release": identity["formal_release"],
        "commit": identity["commit"],
        "asset_count": len(assets),
    }


def parser():
    command = argparse.ArgumentParser(description=__doc__)
    commands = command.add_subparsers(dest="command", required=True)
    plan = commands.add_parser("plan", help="输出与发布标签完全一致的 RC/正式构建身份")
    plan.add_argument("--tag", required=True)
    plan.add_argument("--commit", required=True)
    finalize = commands.add_parser("finalize", help="核验两个真实产物并形成最小完整 Release 目录")
    finalize.add_argument("--tag", required=True)
    finalize.add_argument("--commit", required=True)
    finalize.add_argument("--portable-dir", type=Path, required=True)
    finalize.add_argument("--installer-dir", type=Path, required=True)
    finalize.add_argument("--output-dir", type=Path, required=True)
    verify = commands.add_parser("verify", help="公开复核发布目录、标签、包内容、清单和全部哈希")
    verify.add_argument("--delivery-dir", type=Path, required=True)
    verify.add_argument("--tag")
    verify.add_argument("--commit")
    return command


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        if args.command == "plan":
            result = public_plan(identity_for_tag(args.tag, args.commit))
        elif args.command == "finalize":
            result = finalize_delivery(
                args.tag, args.commit, args.portable_dir, args.installer_dir, args.output_dir,
            )
        else:
            result = verify_delivery(args.delivery_dir, args.tag, args.commit)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (ReleaseCommandError, portable_package.CommandError,
            installer_package.CommandError, OSError, ValueError,
            zipfile.BadZipFile, NotImplementedError, zlib.error) as error:
        print(f"错误：{error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
