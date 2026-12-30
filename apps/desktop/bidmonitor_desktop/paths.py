"""Desktop resource and private runtime locations, independent of process CWD."""
import hashlib
import json
import os
import sys
import zipfile
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Optional


MIGRATION_REQUIRED_MESSAGE = (
    "检测到安装目录中的旧版数据；为避免写入安装目录，当前仅允许只读查看。"
    "保存、采集或清除历史前必须进入明确的受控迁移流程；"
    "程序不会自动移动、复制、覆盖或删除旧数据。"
)

MIGRATION_CONFLICT_MESSAGE = (
    "检测到旧版数据目录和安装数据目录并存。为避免覆盖或静默合并，保存、采集和清除历史已暂停；"
    "当前仅读取安装数据目录。请进入明确的受控迁移流程处理旧数据；"
    "程序不会自动移动、复制、覆盖或删除任何一方。"
)


PENDING_WAL_MESSAGE = (
    "旧版数据库包含尚未检查点的 WAL。为避免在安装目录创建或修改 SQLite sidecar，"
    "已停止本次只读查询。请关闭旧程序并进入明确的受控迁移流程；"
    "程序不会自动移动、复制、覆盖或删除旧数据。"
)


@dataclass(frozen=True)
class DataPaths:
    """一次路径选择的结果；只计算路径，不创建或修改任何文件。"""

    mode: str
    selection: str
    home: Path
    config_file: Path
    database_file: Path
    log_file: Path
    legacy_home: Optional[Path] = None
    migration_required: bool = False
    database_read_only: bool = False


def migration_message(selected) -> str:
    if not selected.migration_required:
        return ''
    if selected.selection == 'conflict':
        return MIGRATION_CONFLICT_MESSAGE
    return MIGRATION_REQUIRED_MESSAGE


def project_root() -> Path:
    if getattr(sys, 'frozen', False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[3]


def config_relative_path(config_format='json') -> Path:
    if config_format == 'json':
        return Path('user_config.json')
    if config_format == 'yaml':
        return Path('config') / 'config.yaml'
    raise ValueError("配置格式仅支持 json 或 yaml")


def paths_for_home(home, selection='explicit', config_format='json') -> DataPaths:
    home = Path(home).expanduser().resolve()
    return DataPaths(
        mode=selection,
        selection=selection,
        home=home,
        config_file=home / config_relative_path(config_format),
        database_file=home / 'data' / 'bids.db',
        log_file=home / 'output_log.txt',
    )


def prefer_existing_config_file(config_file) -> Path:
    """Give GUI and CLI one effective file: existing JSON, otherwise existing YAML."""
    config_file = Path(config_file).expanduser().resolve()
    if config_file.suffix.lower() == '.json' and config_file.name == 'user_config.json':
        json_file = config_file
        yaml_file = config_file.parent / 'config' / 'config.yaml'
    elif (config_file.suffix.lower() in ('.yaml', '.yml')
          and config_file.name == 'config.yaml' and config_file.parent.name == 'config'):
        yaml_file = config_file
        json_file = config_file.parent.parent / 'user_config.json'
    else:
        return config_file
    if json_file.is_file():
        return json_file
    if yaml_file.is_file():
        return yaml_file
    return config_file


def configured_mode() -> str:
    configured = os.environ.get('BIDMONITOR_DESKTOP_MODE', '').strip().lower()
    if configured and configured not in ('portable', 'installed'):
        raise ValueError("BIDMONITOR_DESKTOP_MODE 仅支持 portable 或 installed")
    return configured


def runtime_mode(root) -> str:
    configured = configured_mode()
    if configured:
        return configured
    return 'installed' if (Path(root) / '.bidmonitor-installed').is_file() else 'portable'


def installed_home() -> Path:
    local_app_data = os.environ.get('LOCALAPPDATA')
    if not local_app_data:
        raise RuntimeError("安装模式需要当前 Windows 用户的 LOCALAPPDATA；也可显式设置 BIDMONITOR_DESKTOP_HOME")
    return Path(local_app_data).expanduser().resolve() / 'BidMonitor' / 'Desktop'


def completed_legacy_migration(home, legacy_home) -> bool:
    """Only a verified, current migration receipt can retire a legacy source."""
    home = Path(home).expanduser().resolve()
    receipt = home / "legacy-migration.json"
    try:
        value = json.loads(receipt.read_text(encoding="utf-8"))
        if (set(value) != {
                "format", "format_version", "legacy_home", "config_file", "database_file",
                "backup_file", "backup_sha256", "contains_credentials"}
                or value["format"] != "bidmonitor-desktop-legacy-migration"
                or value["format_version"] != 1
                or Path(value["legacy_home"]).resolve() != Path(legacy_home).resolve()
                or value["contains_credentials"] is not False
                or not isinstance(value["backup_sha256"], str)
                or len(value["backup_sha256"]) != 64
                or any(c not in "0123456789abcdef" for c in value["backup_sha256"])):
            return False
        backup = Path(value["backup_file"]).expanduser().resolve()
        config = Path(value["config_file"]).expanduser().resolve()
        database = Path(value["database_file"]).expanduser().resolve()
        allowed_configs = {
            home / "user_config.json", home / "config" / "config.yaml",
        }
        if (backup.parent != home / "backups" / "upgrades"
                or config not in allowed_configs or database != home / "data" / "bids.db"
                or not backup.is_file()):
            return False
        from .data_protection import (
            CONFIG_MEMBER, DATABASE_MEMBER, archived_backup_members,
        )

        members = archived_backup_members(backup)
        # Partial upgrade backups restore only the members they actually archived.
        if ((CONFIG_MEMBER not in members and DATABASE_MEMBER not in members)
                or (CONFIG_MEMBER in members and not config.is_file())
                or (DATABASE_MEMBER in members and not database.is_file())):
            return False
        digest = hashlib.sha256()
        with backup.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
        return digest.hexdigest() == value["backup_sha256"]
    except (OSError, ValueError, TypeError, AttributeError, zipfile.BadZipFile):
        return False


def select_data_paths(config_format='json') -> DataPaths:
    root = project_root()
    mode = runtime_mode(root)
    override = os.environ.get('BIDMONITOR_DESKTOP_HOME')
    if override:
        return paths_for_home(override, config_format=config_format)
    legacy = root / 'original_desktop'
    legacy_names = ('user_config.json', 'config/config.yaml', 'data/bids.db', 'output_log.txt')
    if mode == 'installed' and not any((legacy / name).is_file() for name in legacy_names):
        previous_default = root / 'runtime' / 'desktop'
        if any((previous_default / name).is_file() for name in legacy_names):
            legacy = previous_default
    if any((legacy / name).is_file() for name in legacy_names):
        if mode == 'installed':
            installed = installed_home()
            if completed_legacy_migration(installed, legacy):
                selected = paths_for_home(installed, selection='installed', config_format=config_format)
                return replace(
                    selected,
                    config_file=prefer_existing_config_file(selected.config_file),
                )
        selected = paths_for_home(legacy, selection='legacy', config_format=config_format)
        if mode == 'portable':
            return replace(selected, mode=mode, legacy_home=legacy)
        home = installed_home()
        migration_required = any((legacy / name).is_file() for name in legacy_names[:3])
        has_installed_data = any((home / name).is_file() for name in legacy_names[:3])
        if migration_required and has_installed_data:
            selected = paths_for_home(home, selection='conflict', config_format=config_format)
            config_file = selected.config_file
            if not config_file.is_file():
                other_format = 'yaml' if config_format == 'json' else 'json'
                other_config = home / config_relative_path(other_format)
                if other_config.is_file():
                    config_file = other_config
            return replace(
                selected,
                mode=mode,
                config_file=config_file,
                legacy_home=legacy,
                migration_required=True,
            )
        config_relative = config_relative_path(config_format)
        legacy_config = legacy / config_relative
        if not legacy_config.is_file():
            other_format = 'yaml' if config_format == 'json' else 'json'
            other_config = legacy / config_relative_path(other_format)
            if other_config.is_file():
                legacy_config = other_config
        return DataPaths(
            mode=mode,
            selection='legacy',
            home=home,
            config_file=legacy_config if legacy_config.is_file() else home / config_relative,
            database_file=(legacy / 'data' / 'bids.db' if (legacy / 'data' / 'bids.db').is_file()
                           else home / 'data' / 'bids.db'),
            log_file=home / 'output_log.txt',
            legacy_home=legacy,
            migration_required=migration_required,
            database_read_only=(legacy / 'data' / 'bids.db').is_file(),
        )
    home = installed_home() if mode == 'installed' else root / 'runtime' / 'desktop'
    return paths_for_home(home, selection=mode, config_format=config_format)


def runtime_home() -> Path:
    return select_data_paths().home


def database_path() -> Path:
    return select_data_paths().database_file


def config_path() -> Path:
    return select_data_paths().config_file


def cli_config_path() -> Path:
    selected = select_data_paths(config_format='yaml')
    return prefer_existing_config_file(selected.config_file)
