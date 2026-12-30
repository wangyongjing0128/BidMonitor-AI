"""Internal local-backup implementation behind the DesktopApplication Interface."""
import hashlib
import json
import os
import shutil
import sqlite3
import tempfile
import zipfile
from contextlib import closing
from pathlib import Path

import yaml

from .credentials import (
    contains_secret_value, is_secret_key, iter_secret_values, validate_no_embedded_credentials,
)
from .redaction import redact_structure


BACKUP_FORMAT = "bidmonitor-desktop-backup"
BACKUP_VERSION = 1
MANIFEST_MEMBER = "manifest.json"
CONFIG_MEMBER = "config.json"
DATABASE_MEMBER = "bids.db"
BACKUP_MEMBERS = {MANIFEST_MEMBER, CONFIG_MEMBER, DATABASE_MEMBER}


class BackupError(RuntimeError):
    """A local backup operation could not be completed safely."""


class BackupValidationError(BackupError):
    """The selected archive is not a valid secret-free desktop backup."""


class BackupRecoveryError(BackupError):
    """Restore failed and rollback was incomplete; the safety copy is retained."""


def _digest(payload):
    return hashlib.sha256(payload).hexdigest()


def _strip_secret_fields(config, secrets=()):
    def strip(value):
        if isinstance(value, dict):
            return {
                key: strip(child) for key, child in value.items()
                if key != "_credential_refs" and not is_secret_key(key)
            }
        if isinstance(value, list):
            return [strip(child) for child in value]
        return value

    return redact_structure(strip(config), secrets)


def _ordinary_config(config, secrets=()):
    """Remove secret fields and credential bookkeeping, then mask copied secret text."""
    ordinary = _strip_secret_fields(config, secrets)
    if not isinstance(ordinary, dict) or not ordinary:
        raise BackupValidationError("普通配置为空或移除秘密后无普通设置；备份无效")
    validate_no_embedded_credentials(ordinary)
    if any(iter_secret_values(ordinary, include_empty=True)):
        raise BackupValidationError("普通配置仍含秘密字段；备份未创建")
    if contains_secret_value(ordinary, secrets):
        raise BackupValidationError("普通配置仍含已知秘密；备份未创建")
    return ordinary


def _validate_manifest(manifest):
    if not isinstance(manifest, dict):
        raise BackupValidationError("备份清单不是 JSON 对象")
    expected = {
        "format", "format_version", "created_at", "application_version", "files",
        "contains_credentials", "requires_reauthorization",
    }
    if set(manifest) != expected:
        raise BackupValidationError("备份清单字段缺失或包含未授权内容")
    if manifest["format"] != BACKUP_FORMAT or manifest["format_version"] != BACKUP_VERSION:
        raise BackupValidationError("备份格式或版本不受支持")
    if not isinstance(manifest["created_at"], str) or not manifest["created_at"]:
        raise BackupValidationError("备份清单时间无效")
    if not isinstance(manifest["application_version"], str):
        raise BackupValidationError("备份清单应用版本无效")
    if manifest["contains_credentials"] is not False:
        raise BackupValidationError("备份清单未明确排除凭据")
    if manifest["requires_reauthorization"] is not True:
        raise BackupValidationError("备份清单未明确要求恢复后重新授权")
    files = manifest["files"]
    if (not isinstance(files, dict) or not files
            or not set(files).issubset({CONFIG_MEMBER, DATABASE_MEMBER})):
        raise BackupValidationError("备份清单必须登记普通配置或数据库中的至少一项，且不得包含其他文件")
    for name, item in files.items():
        if (not isinstance(item, dict) or set(item) != {"sha256", "size"}
                or not isinstance(item["sha256"], str)
                or len(item["sha256"]) != 64
                or any(character not in "0123456789abcdef" for character in item["sha256"])
                or type(item["size"]) is not int or item["size"] < 0):
            raise BackupValidationError(f"备份清单中的 {name} 校验信息无效")


def _check_known_secrets(name, payload, secrets):
    for secret in secrets:
        if secret is None or not str(secret):
            continue
        raw = str(secret).encode("utf-8")
        if raw in payload or raw.decode("utf-8").encode("utf-16le") in payload:
            raise BackupValidationError(f"{name} 含已知秘密；备份无效")


def _verify_database(payload, secrets=()):
    if not payload.startswith(b"SQLite format 3\x00"):
        raise BackupValidationError("数据库不是有效的 SQLite 文件")
    _check_known_secrets("数据库", payload, secrets)
    with tempfile.TemporaryDirectory(prefix="bidmonitor-backup-check-") as directory:
        candidate = Path(directory) / DATABASE_MEMBER
        candidate.write_bytes(payload)
        try:
            connection = sqlite3.connect(
                candidate.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)
            with closing(connection):
                checks = connection.execute("PRAGMA integrity_check").fetchall()
                if checks != [("ok",)]:
                    raise BackupValidationError("数据库 SQLite 完整性校验失败")
                table = connection.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='bids'").fetchone()
                if table is None:
                    raise BackupValidationError("数据库缺少公告表")
                notice_count = connection.execute("SELECT COUNT(*) FROM bids").fetchone()[0]
        except sqlite3.Error:
            raise BackupValidationError("数据库损坏或无法读取") from None
    return notice_count


def _read_valid_backup(backup_file, secrets=()):
    """Fully validate archive, manifest membership, hashes and present config/SQLite."""
    backup_file = Path(backup_file).expanduser().resolve()
    try:
        with zipfile.ZipFile(backup_file, "r") as archive:
            infos = archive.infolist()
            names = [info.filename for info in infos]
            if len(names) != len(set(names)) or not set(names).issubset(BACKUP_MEMBERS):
                raise BackupValidationError("备份包含未授权成员或重复成员")
            if MANIFEST_MEMBER not in names:
                raise BackupValidationError("备份缺少清单文件")
            if any(info.flag_bits & 0x1 for info in infos):
                raise BackupValidationError("加密备份不受支持，因为无法验证其不含秘密")
            payloads = {}
            for info in infos:
                try:
                    payloads[info.filename] = archive.read(info)
                except (OSError, RuntimeError, zipfile.BadZipFile):
                    raise BackupValidationError(f"备份成员 {info.filename} 损坏或无法读取") from None
    except BackupValidationError:
        raise
    except (OSError, ValueError, zipfile.BadZipFile):
        raise BackupValidationError("备份文件损坏或不是受支持的 ZIP") from None

    for name, payload in payloads.items():
        _check_known_secrets(name, payload, secrets)
    try:
        manifest = json.loads(payloads[MANIFEST_MEMBER].decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise BackupValidationError("备份清单不是有效 UTF-8 JSON") from None
    _validate_manifest(manifest)
    if set(names) != {MANIFEST_MEMBER} | set(manifest["files"]):
        raise BackupValidationError("备份成员与清单登记不一致")
    for name, item in manifest["files"].items():
        payload = payloads[name]
        if len(payload) != item["size"] or _digest(payload) != item["sha256"]:
            raise BackupValidationError(f"备份成员 {name} 的大小或 SHA-256 不匹配")
    has_config = CONFIG_MEMBER in payloads
    has_database = DATABASE_MEMBER in payloads
    config = None
    if has_config:
        try:
            config = json.loads(payloads[CONFIG_MEMBER].decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise BackupValidationError("普通配置不是有效 UTF-8 JSON") from None
        if not isinstance(config, dict):
            raise BackupValidationError("普通配置必须是 JSON 对象")
        try:
            cleaned = _ordinary_config(config, secrets)
            if cleaned != config:
                raise BackupValidationError("普通配置含秘密字段、凭据引用或未遮蔽认证材料")
        except Exception:
            raise BackupValidationError("普通配置含秘密、认证 URL 或无法安全验证") from None
    if contains_secret_value(manifest, secrets):
        raise BackupValidationError("备份清单含已知秘密")
    notice_count = _verify_database(payloads[DATABASE_MEMBER], secrets) if has_database else None
    return {
        "status": "valid",
        "backup_file": str(backup_file),
        "created_at": manifest["created_at"],
        "application_version": manifest["application_version"],
        "configuration": {"file": CONFIG_MEMBER} if has_config else None,
        "database": {"file": DATABASE_MEMBER, "notice_count": notice_count} if has_database else None,
        "contains_credentials": False,
        "requires_reauthorization": True,
    }, payloads, config


def archived_backup_members(backup_file):
    """Return the archive's member names so callers share backup format ownership."""
    with zipfile.ZipFile(Path(backup_file).expanduser().resolve(), "r") as archive:
        return set(archive.namelist())


def verify_backup_archive(backup_file, secrets=()):
    result, _payloads, _config = _read_valid_backup(backup_file, secrets)
    return result


def create_backup_archive(config, database_file, destination, *, created_at,
                          application_version, secrets=(), database_read_only=False,
                          allow_partial=False):
    """Create a consistent SQLite snapshot and publish only a fully verified archive.

    Full backups (allow_partial=False) keep the original config+database contract;
    upgrade safety backups may carry only whichever member exists on disk.
    """
    database_file = (Path(database_file).expanduser().resolve()
                     if database_file is not None else None)
    destination = Path(destination).expanduser().resolve()
    if destination.exists():
        raise BackupError("备份目标已存在；请选择新文件名，未覆盖现有文件")
    database_present = database_file is not None and database_file.is_file()
    if not allow_partial:
        if not database_present:
            raise BackupError("数据库不存在，未创建不完整备份")
        ordinary = _ordinary_config(config, secrets)
    else:
        ordinary = None
        if config is not None and not isinstance(config, dict):
            raise BackupValidationError("普通配置不是有效的字典")
        if isinstance(config, dict) and _strip_secret_fields(config, secrets):
            # Non-empty ordinary settings go through every strict secret check;
            # configs that strip to nothing simply omit config.json from the upgrade copy.
            ordinary = _ordinary_config(config, secrets)
        if ordinary is None and not database_present:
            raise BackupError("普通配置和数据库均不存在或为空；未创建空备份")
    config_bytes = (
        (json.dumps(ordinary, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        if ordinary is not None else None)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    staged_database = None
    try:
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=destination.name + ".", suffix=".tmp", dir=destination.parent)
        os.close(descriptor)
        temporary = Path(temporary_name)
        database_bytes = None
        if database_present:
            database_descriptor, database_name = tempfile.mkstemp(
                prefix=destination.name + ".", suffix=".sqlite.tmp", dir=destination.parent)
            os.close(database_descriptor)
            staged_database = Path(database_name)
            if database_read_only:
                wal = database_file.with_name(database_file.name + "-wal")
                if wal.exists() and wal.stat().st_size:
                    raise BackupError("旧数据库包含待处理 WAL；请关闭旧程序并先完成受控迁移")
                uri = database_file.as_uri() + "?mode=ro&immutable=1"
            else:
                uri = database_file.as_uri() + "?mode=ro"
            try:
                source = sqlite3.connect(uri, uri=True, timeout=30)
                with closing(source):
                    target = sqlite3.connect(staged_database)
                    with closing(target):
                        source.backup(target)
                        target.execute("PRAGMA journal_mode=DELETE").fetchone()
            except sqlite3.Error:
                raise BackupError("数据库一致性快照创建失败；未发布备份") from None
            database_bytes = staged_database.read_bytes()
            _check_known_secrets("数据库", database_bytes, secrets)
        files = {}
        if config_bytes is not None:
            files[CONFIG_MEMBER] = {
                "sha256": _digest(config_bytes), "size": len(config_bytes)}
        if database_bytes is not None:
            files[DATABASE_MEMBER] = {
                "sha256": _digest(database_bytes), "size": len(database_bytes)}
        manifest = {
            "format": BACKUP_FORMAT,
            "format_version": BACKUP_VERSION,
            "created_at": str(created_at),
            "application_version": str(application_version),
            "files": files,
            "contains_credentials": False,
            "requires_reauthorization": True,
        }
        manifest_bytes = (json.dumps(
            manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr(MANIFEST_MEMBER, manifest_bytes)
            if config_bytes is not None:
                archive.writestr(CONFIG_MEMBER, config_bytes)
            if database_bytes is not None:
                archive.writestr(DATABASE_MEMBER, database_bytes)
        verified = verify_backup_archive(temporary, secrets)
        os.replace(temporary, destination)
        temporary = None
        verified["backup_file"] = str(destination)
        return verified
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
        if staged_database is not None:
            staged_database.unlink(missing_ok=True)


def _stage_bytes(destination, payload):
    destination.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=destination.name + ".restore-", suffix=".tmp", dir=destination.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        return temporary
    except Exception:
        temporary.unlink(missing_ok=True)
        raise


def _remove_database_sidecars(database_file):
    for suffix in ("-wal", "-shm"):
        database_file.with_name(database_file.name + suffix).unlink(missing_ok=True)


def _snapshot_existing_database(database_file, snapshot):
    if not database_file.exists():
        return False
    source = sqlite3.connect(database_file.resolve().as_uri() + "?mode=ro", uri=True, timeout=30)
    with closing(source):
        target = sqlite3.connect(snapshot)
        with closing(target):
            source.backup(target)
            target.execute("PRAGMA journal_mode=DELETE").fetchone()
    _verify_database(snapshot.read_bytes())
    return True


def _rollback_file(path, attempted, existed, payload=None):
    if not attempted:
        return
    if existed:
        temporary = _stage_bytes(path, payload)
        os.replace(temporary, path)
    else:
        path.unlink(missing_ok=True)


def restore_backup_archive(backup_file, *, config_file, database_file, data_home,
                           yaml_config=False, secrets=()):
    """Validate, protect, stage and restore config/SQLite with verified best-effort rollback."""
    verified, payloads, ordinary = _read_valid_backup(backup_file, secrets)
    has_config = CONFIG_MEMBER in payloads
    has_database = DATABASE_MEMBER in payloads
    config_file = Path(config_file).expanduser().resolve()
    database_file = Path(database_file).expanduser().resolve()
    data_home = Path(data_home).expanduser().resolve()
    config_bytes = None
    if has_config:
        if yaml_config:
            config_bytes = yaml.safe_dump(
                ordinary, allow_unicode=True, sort_keys=False).encode("utf-8")
        else:
            config_bytes = (json.dumps(
                ordinary, ensure_ascii=False, indent=2) + "\n").encode("utf-8")

    data_home.mkdir(parents=True, exist_ok=True)
    safety = Path(tempfile.mkdtemp(prefix=".restore-protection-", dir=data_home))
    config_existed = config_file.exists() if has_config else False
    database_existed = False
    original_config = config_file.read_bytes() if config_existed else None
    staged_config = None
    staged_database = None
    config_attempted = False
    database_attempted = False
    try:
        if config_existed:
            (safety / "config.original").write_bytes(original_config)
        if has_database:
            database_existed = _snapshot_existing_database(
                database_file, safety / "database.original.sqlite")
        # Finish all potentially failing staging and the current-data snapshot first.
        if has_config:
            staged_config = _stage_bytes(config_file, config_bytes)
        if has_database:
            staged_database = _stage_bytes(database_file, payloads[DATABASE_MEMBER])

        if has_config:
            config_attempted = True
            os.replace(staged_config, config_file)
        if has_database:
            database_attempted = True
            os.replace(staged_database, database_file)
            _remove_database_sidecars(database_file)

        if has_config:
            with config_file.open("r", encoding="utf-8") as stream:
                actual_config = yaml.safe_load(stream) if yaml_config else json.load(stream)
            if actual_config != ordinary:
                raise BackupError("恢复后普通配置读取校验失败")
        if has_database:
            actual_count = _verify_database(database_file.read_bytes())
            if actual_count != verified["database"]["notice_count"]:
                raise BackupError("恢复后数据库公告数量校验失败")
    except Exception as error:
        if not config_attempted and not database_attempted:
            try:
                shutil.rmtree(safety)
            except OSError:
                pass
            raise BackupError(
                "恢复在替换前失败；现有普通配置和数据库未改动。"
                f"故障类型：{type(error).__name__}。请排除故障后重试。"
            ) from None
        rollback_errors = []
        try:
            _rollback_file(
                config_file, config_attempted, config_existed, original_config)
        except Exception:
            rollback_errors.append("普通配置")
        try:
            _rollback_file(
                database_file, database_attempted, database_existed,
                (safety / "database.original.sqlite").read_bytes()
                if database_existed else None,
            )
            if database_attempted:
                _remove_database_sidecars(database_file)
        except Exception:
            rollback_errors.append("数据库")
        if rollback_errors:
            raise BackupRecoveryError(
                "恢复失败且自动回滚未完成（{}）；请勿继续写入。"
                "恢复前数据保护副本保留在 {}。".format("、".join(rollback_errors), safety)
            ) from None
        try:
            shutil.rmtree(safety)
        except OSError:
            pass
        raise BackupError(
            "恢复失败，已回滚恢复前的普通配置和数据库；未留下部分覆盖。"
            "请排除文件系统故障后重试。"
        ) from None
    finally:
        if staged_config is not None:
            staged_config.unlink(missing_ok=True)
        if staged_database is not None:
            staged_database.unlink(missing_ok=True)

    retained = False
    try:
        shutil.rmtree(safety)
    except OSError:
        retained = True
    if has_config and has_database:
        summary = "普通配置和数据库已恢复并通过校验"
    elif has_config:
        summary = "普通配置已恢复并通过校验（备份不含数据库，现有数据库未改动）"
    else:
        summary = "数据库已恢复并通过校验（备份不含普通配置，现有配置未改动）"
    message = summary + "；请重启应用查看。秘密不在备份中，请按界面说明重新授权。"
    if retained:
        message += f"恢复前保护副本清理失败，仍保留在 {safety}。"
    return {
        "status": "restored",
        "backup_file": verified["backup_file"],
        "restart_required": True,
        "reauthorization_required": True,
        "notice_count": verified["database"]["notice_count"] if has_database else None,
        "contains_credentials": False,
        "protection_copy_retained": retained,
        "message": message,
    }


def delete_data_directory(data_home):
    """Delete only the resolved desktop home, using a same-filesystem quarantine rename."""
    from . import paths

    data_home = Path(data_home).expanduser().resolve()
    # Normalize both operands before ancestry checks; Windows 8.3 aliases must not bypass gates.
    project = Path(paths.project_root()).expanduser().resolve()
    forbidden = {Path(data_home.anchor).resolve(), Path.home().resolve(), project}
    shared_or_ancestors = set(project.parents)
    desktop_home = project / "runtime" / "desktop"
    shared_or_ancestors.update(desktop_home.parents)
    for context_home in (
            project / "runtime" / "workbench", project / "runtime" / "legacy_web"):
        forbidden.add(context_home)
        shared_or_ancestors.update(context_home.parents)
    try:
        installed = Path(paths.installed_home()).expanduser().resolve()
    except RuntimeError:
        pass
    else:
        # LOCALAPPDATA、BidMonitor 及更高层均可能包含其他应用/上下文。
        shared_or_ancestors.update(installed.parents)
    if data_home in forbidden or data_home in shared_or_ancestors:
        raise BackupError(
            "选定目录是共享目录、程序目录或其他上下文的上级，不是可安全删除的桌面专属数据目录；"
            "未删除任何内容")
    if not data_home.exists():
        return {
            "status": "not_present",
            "data_home": str(data_home),
            "message": "选定桌面数据目录已经不存在；未触及其他目录或凭据。",
        }
    if not data_home.is_dir():
        raise BackupError("选定桌面数据路径不是目录；未删除")
    container = Path(tempfile.mkdtemp(
        prefix="." + data_home.name + ".delete-", dir=data_home.parent))
    quarantine = container / "selected-desktop-data"
    try:
        os.replace(data_home, quarantine)
    except Exception:
        container.rmdir()
        raise BackupError("无法隔离选定桌面数据目录；未删除任何内容") from None
    try:
        shutil.rmtree(quarantine)
        container.rmdir()
    except Exception:
        try:
            if quarantine.exists() and not data_home.exists():
                os.replace(quarantine, data_home)
            container.rmdir()
        except Exception:
            raise BackupRecoveryError(
                f"彻底删除未完成，且剩余数据无法移回原路径；剩余内容保留在 {container}。"
                "其他应用上下文和凭据未被操作。"
            ) from None
        raise BackupError(
            "彻底删除未完成；已将剩余目录移回原路径，但已删除项目无法恢复；这不是完整恢复。"
            "其他应用上下文和凭据未被操作。"
        ) from None
    return {
        "status": "deleted",
        "data_home": str(data_home),
        "message": "仅选定的桌面数据目录已彻底删除；其他应用上下文和 Windows 凭据未被操作。",
    }
