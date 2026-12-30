"""桌面应用 Module：GUI、CLI 与自动化测试共用的业务 Interface。"""
import copy
import hashlib
import json
import os
import sqlite3
import tempfile
import threading
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote, urlsplit

import yaml

from . import paths
from .ai_api import (
    RequestsAIAdapter, chat_endpoint, list_models, model_list_endpoint, test_model,
)
from .ai_config import (
    AIConsentRequired, AIConfigurationError, ai_disclosure as build_ai_disclosure,
    prepare_ai_save, validate_enabled_ai,
)
from .browser import SystemChromeAdapter
from .credentials import (
    CREDENTIAL_REFS_KEY, CredentialRecoveryError, CredentialStoreError, WindowsCredentialStore,
    contains_secret_value, get_secret, iter_secret_values, namespace_for_config, public_config,
    remove_secret, set_secret, validate_no_embedded_credentials,
)
from .data_protection import (
    BackupError, create_backup_archive, delete_data_directory, restore_backup_archive,
    verify_backup_archive,
)
from .history import History
from .monitor_core import MonitorCore, get_default_sites
from .notifier.service import NotificationService
from .process_lock import DesktopOperationLock
from .redaction import redact_structure, redact_text
from .storage.storage import Storage
from .updates import (
    GitHubReleasesAdapter, InvalidReleaseResponse, REPOSITORY, UpdateNetworkError,
    is_release_url_for_tag,
)
from .utils.system import AutoStart
from .version import BuildVersion, is_newer_version, normalize_version


@dataclass(frozen=True)
class RunSnapshot:
    """一次运行独占的配置快照；调用者后续修改不会影响本轮运行。"""

    _config: dict
    legacy_email_enabled: bool = False

    @classmethod
    def capture(cls, config, legacy_email_enabled=False):
        return cls(copy.deepcopy(config), legacy_email_enabled)

    @property
    def interval(self):
        return int(self._config.get("interval", 20))

    def config(self):
        return copy.deepcopy(self._config)


class DesktopApplication:
    """通过一个小型 Interface 组合配置、采集、存储、历史和通知。"""

    def __init__(self, home=None, config_file=None, database_file=None,
                 crawler_factory=None, notification_factory=NotificationService, clock=None,
                 browser_adapter=None, build_version=None, update_adapter=None,
                 credential_store=None, autostart_adapter=None, ai_adapter=None,
                 operation_lock=None):
        paths.configured_mode()  # 即使显式 home 优先，也不能静默忽略非法模式配置。
        selected = paths.paths_for_home(home) if home is not None else paths.select_data_paths()
        self.home = selected.home
        self.config_file = (Path(config_file).expanduser().resolve()
                            if config_file is not None else paths.prefer_existing_config_file(
                                selected.config_file))
        self.database_file = (Path(database_file).expanduser().resolve()
                              if database_file is not None else selected.database_file)
        self.log_file = selected.log_file
        self._path_selection = selected.selection
        self._path_mode = selected.mode
        self._legacy_home = selected.legacy_home
        self._migration_required = selected.migration_required
        self._path_message = paths.migration_message(selected)
        self._database_read_only = (selected.database_read_only and
                                    self.database_file == selected.database_file)
        self._crawler_factory = crawler_factory
        self._ai_adapter = ai_adapter if ai_adapter is not None else RequestsAIAdapter()
        self._notification_factory = notification_factory
        self._clock = clock or (lambda: datetime.now(timezone.utc).isoformat())
        self._browser_adapter = browser_adapter or SystemChromeAdapter()
        self._build_version = build_version or BuildVersion.current()
        self._update_adapter = update_adapter or GitHubReleasesAdapter()
        self._last_update_result = None
        self._last_downloaded_installer = None
        self._credential_store = credential_store or WindowsCredentialStore(
            namespace_for_config(self.config_file))
        self._known_secrets = set()
        self._autostart_adapter = autostart_adapter or AutoStart
        self._operation_lock = operation_lock or DesktopOperationLock()
        self._state_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._running = False
        self._monitoring = False
        self._single_pending = None
        self._monitor_thread = None
        self._monitor_stop_event = None

    def version_info(self):
        """窗口、关于、更新检查和打包共用的只读版本身份。"""
        return self._build_version.as_dict()

    def _update_failure(self, status, error):
        messages = {
            "network_error": "更新检查请求失败，无法确认是否有新版本。请检查网络连接；如遇 HTTP 错误或限流，请稍后主动重试。",
            "invalid_response": "更新检查收到非法响应，无法确认是否有新版本。请稍后重试或联系发布方。",
        }
        return {
            "status": status,
            "current_version": self.version_info()["display_version"],
            "repository": REPOSITORY,
            "error": str(error),
            "message": messages[status],
        }

    @staticmethod
    def _release_installer(release, raw_tag, latest):
        """Return one unambiguous current-user installer asset with an independent digest."""
        assets = release.get("assets", [])
        if not isinstance(assets, list):
            return None
        candidates = []
        for asset in assets:
            if not isinstance(asset, dict):
                continue
            name = asset.get("name")
            if not isinstance(name, str):
                continue
            prefix = "BidMonitorDesktop-Setup-"
            suffix = "-windows-x64.exe"
            if not name.startswith(prefix) or not name.endswith(suffix):
                continue
            identity = name[len(prefix):-len(suffix)]
            try:
                display, commit = identity.rsplit(".", 1)
                if (len(commit) != 12 or any(c not in "0123456789abcdef" for c in commit)
                        or normalize_version(display) != latest):
                    continue
                digest = asset.get("digest")
                size = asset.get("size")
                if (not isinstance(digest, str) or len(digest) != 71
                        or not digest.startswith("sha256:")
                        or any(c not in "0123456789abcdef" for c in digest[7:])
                        or type(size) is not int or not 0 < size <= 512 * 1024 * 1024):
                    continue
                url = asset.get("browser_download_url")
                parsed = urlsplit(url)
                expected_path = f"/{REPOSITORY}/releases/download/{raw_tag}/{name}"
                if (parsed.scheme != "https" or parsed.netloc != "github.com"
                        or parsed.query or parsed.fragment
                        or unquote(parsed.path) != expected_path):
                    continue
            except (TypeError, ValueError):
                continue
            candidates.append({
                "name": name, "url": url, "size": size, "sha256": digest[7:],
            })
        return candidates[0] if len(candidates) == 1 else None

    def check_for_updates(self):
        """主动查询固定 Fork；构造应用和读取版本不会调用此入口。"""
        self._last_update_result = None
        self._last_downloaded_installer = None
        try:
            release = self._update_adapter.fetch_latest_release()
        except UpdateNetworkError as error:
            return self._update_failure("network_error", error)
        except InvalidReleaseResponse as error:
            return self._update_failure("invalid_response", error)
        try:
            if not isinstance(release, dict):
                raise ValueError("Release 响应不是对象")
            raw_tag = release.get("tag_name")
            latest = normalize_version(raw_tag)
            notes = release.get("body")
            release_url = release.get("html_url")
            if notes is not None and not isinstance(notes, str):
                raise ValueError("Release 更新说明不是文本")
            if not is_release_url_for_tag(release_url, raw_tag):
                raise ValueError("Release 页面不属于发布方 Fork 或与版本标签不一致")
        except (TypeError, ValueError) as error:
            return self._update_failure("invalid_response", error)
        current = self.version_info()["display_version"]
        installer = self._release_installer(release, raw_tag, latest)
        result = {
            "current_version": current,
            "latest_version": latest,
            "installer_available": installer is not None,
            "installer": installer,
            "release_notes": notes.strip() if notes and notes.strip() else "发布方未提供更新说明。",
            "release_url": release_url,
            "repository": REPOSITORY,
        }
        if is_newer_version(latest, current):
            result.update({
                "status": "update_available",
                "message": f"发现新版本：{latest}\n当前版本：{current}",
            })
            self._last_update_result = copy.deepcopy(result)
        else:
            result.update({
                "status": "no_update",
                "message": f"没有发现新版本。\n当前版本：{current}\n发布方最新版本：{latest}",
            })
        return result

    def download_update_installer(self, destination, consent=False, release_url=None):
        """Download only after consent, then publish a size- and SHA-256-verified installer."""
        if consent is not True:
            return {"status": "consent_required", "message": "下载安装器需要用户明确确认。"}
        checked = self._last_update_result
        if checked is None or release_url != checked["release_url"]:
            return {"status": "stale_confirmation", "message": "更新确认已失效，请重新检查更新。"}
        asset = checked.get("installer")
        if not asset:
            return {
                "status": "installer_unavailable",
                "message": "该 Release 没有可自动校验的每用户安装器；可打开 Release 页面手动选择。",
            }
        directory = Path(destination).expanduser().resolve()
        directory.mkdir(parents=True, exist_ok=True)
        destination_file = directory / asset["name"]
        if destination_file.exists():
            if (destination_file.is_file()
                    and hashlib.sha256(destination_file.read_bytes()).hexdigest() == asset["sha256"]):
                temporary = None
            else:
                raise InvalidReleaseResponse("下载目录已有同名但哈希不同的文件；为避免覆盖，已停止")
        else:
            descriptor, temporary_name = tempfile.mkstemp(
                prefix=asset["name"] + ".", suffix=".download", dir=directory)
            os.close(descriptor)
            temporary = Path(temporary_name)
        try:
            if temporary is not None:
                self._update_adapter.download_installer(
                    asset["url"], temporary, asset["size"])
                if (temporary.stat().st_size != asset["size"]
                        or hashlib.sha256(temporary.read_bytes()).hexdigest() != asset["sha256"]):
                    raise InvalidReleaseResponse("安装器 SHA-256 与 Release 资产摘要不匹配；未运行该文件")
                os.replace(temporary, destination_file)
                temporary = None
            actual = hashlib.sha256(destination_file.read_bytes()).hexdigest()
            if actual != asset["sha256"]:
                raise InvalidReleaseResponse("安装器发布后 SHA-256 复核失败；未运行该文件")
            result = {
                "status": "installer_ready",
                "installer_file": str(destination_file),
                "sha256": actual,
                "release_url": release_url,
                "latest_version": checked["latest_version"],
                "message": "安装器已下载并通过 SHA-256 校验；启动安装仍需再次明确确认。",
            }
            self._last_downloaded_installer = copy.deepcopy(result)
            return result
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def run_update_installer(self, installer, consent=False, release_url=None):
        """Launch only the exact verified download after a separate user confirmation."""
        downloaded = self._last_downloaded_installer
        if consent is not True or downloaded is None or release_url != downloaded["release_url"]:
            return False
        installer = Path(installer).expanduser().resolve()
        if (installer != Path(downloaded["installer_file"]) or not installer.is_file()
                or hashlib.sha256(installer.read_bytes()).hexdigest() != downloaded["sha256"]):
            return False
        return bool(self._update_adapter.launch_installer(installer))

    def open_update_download(self, consent=False, release_url=None):
        """确认后只打开用户所见的 Release 入口；不下载、不安装或修改数据。"""
        if (consent is not True or self._last_update_result is None or
                release_url != self._last_update_result["release_url"]):
            return False
        return bool(self._update_adapter.open_release(release_url))

    def data_diagnostics(self):
        """返回实际生效的路径；只读诊断不会创建目录或迁移数据。"""
        return {
            "mode": self._path_mode,
            "selection": self._path_selection,
            "data_home": str(self.home),
            "config_file": str(self.config_file),
            "database_file": str(self.database_file),
            "log_file": str(self.log_file),
            "legacy_home": str(self._legacy_home) if self._legacy_home else "",
            "migration_required": self._migration_required,
            "message": self._path_message,
            "database_read_only": self._database_read_only,
        }

    def resolve_log_file(self, log_file):
        """把配置的日志路径归入同一数据根，并保护安装目录。"""
        log_file = Path(log_file).expanduser()
        if not log_file.is_absolute():
            log_file = self.home / log_file
        log_file = log_file.resolve()
        if self._path_mode == 'installed':
            try:
                log_file.relative_to(paths.project_root())
            except ValueError:
                pass
            else:
                raise ValueError("安装模式的日志不能写入程序安装目录；请使用相对路径或安装目录外的路径")
        return log_file

    def _require_writable_data(self):
        if self._migration_required:
            raise RuntimeError(self._path_message)

    @property
    def _yaml_config(self):
        return self.config_file.suffix.lower() in (".yaml", ".yml")

    def _load_raw_config(self):
        if not self.config_file.exists():
            return {}
        with self.config_file.open("r", encoding="utf-8") as stream:
            return (yaml.safe_load(stream) if self._yaml_config else json.load(stream)) or {}

    def _safe_credential_reason(self, error, secrets=()):
        known = set(self._known_secrets)
        known.update(value for value in secrets if value is not None)
        reason = redact_text(str(error), known).strip() or type(error).__name__
        return reason[:300]

    def load_config(self):
        raw = self._load_raw_config()
        refs = sorted(self._credential_refs(raw))
        local_secrets = [value for _key, value in iter_secret_values(raw)]
        try:
            for secret_id in refs:
                value = self._credential_store.read(secret_id)
                if value is None:
                    raise CredentialStoreError(
                        f"凭据管理器中缺少已引用秘密 {secret_id}；请重新配置该项")
                set_secret(raw, secret_id, value)
        except Exception as error:
            reason = self._safe_credential_reason(error, local_secrets)
            raise CredentialStoreError(
                f"读取凭据失败：{reason}；不会回退读取或写入明文") from None
        self._known_secrets.update(value for _key, value in iter_secret_values(raw))
        return public_config(raw)

    def redact_sensitive(self, message):
        """Return display/log-safe text without known or derived authentication material."""
        return redact_text(message, self._known_secrets)

    def export_diagnostics(self, destination):
        """Export redacted configuration and paths, never credential values or blobs."""
        configuration = self.load_config()
        diagnostics = {
            "data": self.data_diagnostics(),
            "configuration": configuration,
            "credential_storage": {
                "adapter": type(self._credential_store).__name__,
                "stored_count": len(self._credential_refs(self._load_raw_config())),
                "legacy_plaintext_present": any(iter_secret_values(self._load_raw_config())),
            },
        }
        safe = redact_structure(diagnostics, self._known_secrets)
        destination = Path(destination).expanduser().resolve()
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(
            json.dumps(safe, ensure_ascii=False, indent=2), encoding="utf-8")
        return destination

    def _create_backup(self, destination, allow_missing_credentials=False):
        if not self.config_file.is_file():
            raise BackupError("普通配置文件不存在；为避免发布空配置备份，未创建备份")
        credentials_available = True
        try:
            configuration = self.load_config()
        except CredentialStoreError:
            if not allow_missing_credentials:
                raise
            # The archive format never imports references or plaintext secrets. A missing OS
            # credential therefore cannot block a secret-free upgrade safety backup.
            configuration = self._load_raw_config()
            credentials_available = False
        if not isinstance(configuration, dict) or not configuration:
            raise BackupError("普通配置为空或格式无效；为避免发布空配置备份，未创建备份")
        secrets = set(self._known_secrets)
        secrets.update(value for _key, value in iter_secret_values(configuration))
        verified = create_backup_archive(
            configuration,
            self.database_file,
            destination,
            created_at=self._clock(),
            application_version=self.version_info()["display_version"],
            secrets=secrets,
            database_read_only=self._database_read_only,
        )
        return verified, credentials_available

    def create_backup(self, destination):
        """Create and independently verify a local config/SQLite archive without secrets."""
        verified, _credentials_available = self._create_backup(destination)
        return verified

    def operation_guard(self):
        """Serialize the real GUI and installer preparation across processes on Windows."""
        return self._operation_lock.guard()

    @staticmethod
    def _atomic_write_text(destination, content):
        destination = Path(destination).expanduser().resolve()
        destination.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=destination.name + ".", suffix=".tmp", dir=destination.parent)
        temporary = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, destination)
            temporary = None
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def prepare_upgrade(self, receipt_file=None):
        """在旧程序仍完整时自动备份；需要时把旧数据受控迁入安装数据目录。"""
        with self.operation_guard():
            result = self._prepare_upgrade_while_locked()
            if receipt_file is not None:
                backup_file = result.get("backup_file") or ""
                if any(character in backup_file for character in "\r\n"):
                    raise BackupError("升级回执不能包含换行路径")
                self._atomic_write_text(receipt_file, (
                    "[upgrade]\n"
                    f"status={result['status']}\n"
                    f"verified={1 if result.get('verified') else 0}\n"
                    f"migration={result['migration']}\n"
                    f"backup_file={backup_file}\n"
                ))
            return result

    def _prepare_upgrade_while_locked(self):
        with self._state_lock:
            if self._running or self._monitoring or self._single_pending is not None:
                raise RuntimeError("请先停止采集或监控，再准备升级")
        if not self.config_file.is_file() and not self.database_file.is_file():
            return {
                "status": "not_required", "verified": False,
                "migration": "not_required", "backup_file": None,
                "message": "没有发现需要备份的普通配置和数据库。",
            }
        if self._path_selection == "conflict":
            raise BackupError(self._path_message)

        directory = self.home / "backups" / "upgrades"
        directory.mkdir(parents=True, exist_ok=True)
        stamp = "".join(character if character.isalnum() else "-" for character in self._clock())
        for index in range(1000):
            destination = directory / f"upgrade-{stamp}-{os.getpid()}-{index}.zip"
            if not destination.exists():
                break
        else:
            raise BackupError("无法分配唯一的升级备份文件名；程序和数据未改动")
        verified, credentials_available = self._create_backup(
            destination, allow_missing_credentials=True)
        migration = "not_required"
        restart_required = False
        reauthorization_required = False
        message = "升级前普通配置和数据库备份已创建并验证。"
        if self._migration_required:
            target_config = self.home / paths.config_relative_path(
                "yaml" if self._yaml_config else "json")
            restore_backup_archive(
                destination,
                config_file=target_config,
                database_file=self.home / "data" / "bids.db",
                data_home=self.home,
                yaml_config=self._yaml_config,
                secrets=self._known_secrets,
            )
            receipt = self.home / "legacy-migration.json"
            target_database = self.home / "data" / "bids.db"
            try:
                self._atomic_write_text(receipt, json.dumps({
                    "format": "bidmonitor-desktop-legacy-migration",
                    "format_version": 1,
                    "legacy_home": str(self._legacy_home.resolve()),
                    "config_file": str(target_config.resolve()),
                    "database_file": str(target_database.resolve()),
                    "backup_file": str(destination.resolve()),
                    "backup_sha256": hashlib.sha256(destination.read_bytes()).hexdigest(),
                    "contains_credentials": False,
                }, ensure_ascii=False, indent=2) + "\n")
            except Exception as error:
                rollback_errors = []
                for created in (target_config, target_database):
                    try:
                        created.unlink(missing_ok=True)
                    except OSError:
                        rollback_errors.append(str(created))
                for suffix in ("-wal", "-shm"):
                    target_database.with_name(target_database.name + suffix).unlink(missing_ok=True)
                if rollback_errors:
                    raise BackupRecoveryError(
                        f"迁移回执发布失败且目标撤回不完整：{rollback_errors}；"
                        f"旧目录和已验证备份仍保留在 {self._legacy_home}、{destination}") from None
                raise BackupError(
                    f"迁移回执发布失败（{type(error).__name__}）；本次目标配置和数据库已撤回，"
                    f"旧目录未改动，已验证备份保留在 {destination}") from None
            migration = "migrated"
            restart_required = True
            reauthorization_required = True
            message += "旧数据已受控迁入安装数据目录并通过校验；旧目录保持只读且未删除。"
        return {
            "status": "backed_up",
            "verified": True,
            "migration": migration,
            "restart_required": restart_required,
            "reauthorization_required": reauthorization_required,
            "backup_file": verified["backup_file"],
            "notice_count": verified["database"]["notice_count"],
            "contains_credentials": False,
            "credentials_available": credentials_available,
            "message": message + ("" if credentials_available else
                "当前部分 Windows 凭据不可读；备份未包含秘密，请在恢复后重新授权。"),
        }

    def _refresh_secrets_for_backup_validation(self):
        """Load known values for free-text scans; malformed old config must not block recovery."""
        try:
            self.load_config()
        except (CredentialStoreError, OSError, ValueError, TypeError, yaml.YAMLError):
            # Unavailable old secrets cannot be imported by this secret-free format.
            # Keep strict archive checks, but do not make them block data recovery.
            return

    def verify_backup(self, backup_file):
        """Validate archive structure, hashes, ordinary config and real SQLite integrity."""
        self._refresh_secrets_for_backup_validation()
        return verify_backup_archive(backup_file, self._known_secrets)

    def restore_backup(self, backup_file, confirmed=False):
        """Restore only after explicit confirmation; never import or rebind OS secrets."""
        if confirmed is not True:
            return {
                "status": "confirmation_required",
                "message": "恢复会替换当前普通配置和数据库。明确确认后才会验证备份并保护、替换现有数据。",
            }
        self._require_writable_data()
        self._refresh_secrets_for_backup_validation()
        with self._state_lock:
            if self._running or self._monitoring or self._single_pending is not None:
                raise RuntimeError("请先停止采集或监控，再恢复备份")
            return restore_backup_archive(
                backup_file,
                config_file=self.config_file,
                database_file=self.database_file,
                data_home=self.home,
                yaml_config=self._yaml_config,
                secrets=self._known_secrets,
            )

    def delete_all_data(self, confirmation=None):
        """Delete the selected desktop home only after its independent exact phrase."""
        required = "彻底删除桌面数据"
        if confirmation != required:
            return {
                "status": "confirmation_required",
                "data_home": str(self.home),
                "required_confirmation": required,
                "message": f"彻底删除只作用于 {self.home}；此操作与恢复确认相互独立。",
            }
        self._require_writable_data()
        data_home = Path(self.home).expanduser().resolve()
        # Resolve every operand before any quarantine/move/delete; fail as one preflight.
        for label, selected_file in (
                ("配置", self.config_file), ("数据库", self.database_file), ("日志", self.log_file)):
            selected_file = Path(selected_file).expanduser().resolve()
            try:
                selected_file.relative_to(data_home)
            except ValueError:
                raise RuntimeError(
                    f"当前{label}路径不在选定桌面数据目录内；为避免越界，未删除任何内容") from None
        with self._state_lock:
            if self._running or self._monitoring or self._single_pending is not None:
                raise RuntimeError("请先停止采集或监控，再彻底删除桌面数据")
            return delete_data_directory(data_home)

    @staticmethod
    def _credential_refs(config):
        refs = config.get(CREDENTIAL_REFS_KEY, [])
        if not isinstance(refs, list) or not all(isinstance(ref, str) for ref in refs):
            raise CredentialStoreError("普通配置中的凭据引用无效；不会回退为明文")
        return set(refs)

    def _write_config_file(self, config_file, config):
        config_file.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=config_file.name + ".", suffix=".tmp", dir=config_file.parent)
        temporary = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                if config_file.suffix.lower() in (".yaml", ".yml"):
                    yaml.safe_dump(config, stream, allow_unicode=True, sort_keys=False)
                else:
                    json.dump(config, stream, ensure_ascii=False, indent=2)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, config_file)
        finally:
            temporary.unlink(missing_ok=True)

    def _write_config_bytes(self, content):
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=self.config_file.name + ".", suffix=".tmp", dir=self.config_file.parent)
        temporary = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.config_file)
        finally:
            temporary.unlink(missing_ok=True)

    def _write_raw_config(self, config):
        self._write_config_file(self.config_file, config)

    def _create_credential_backup(self, ordinary, secrets=()):
        ordinary = redact_structure(ordinary, secrets)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        for counter in range(1000):
            suffix = f"-{counter}" if counter else ""
            backup = self.config_file.with_name(
                f"{self.config_file.stem}.credential-migration-{stamp}{suffix}"
                f"{self.config_file.suffix}")
            if not backup.exists():
                try:
                    self._write_config_file(backup, ordinary)
                except Exception:
                    raise CredentialStoreError(
                        "普通配置备份创建失败，未开始凭据迁移；旧配置保持不变") from None
                return backup
        raise CredentialStoreError("无法创建唯一的普通配置迁移备份；未开始凭据迁移")

    def migrate_legacy_credentials(self, consent=False):
        """Migrate legacy plaintext only after explicit consent and a secret-free backup."""
        raw = self._load_raw_config()
        legacy_values = dict(iter_secret_values(raw))
        if not legacy_values:
            return {"status": "not_required", "secret_count": 0, "backup_file": None}
        self._known_secrets.update(legacy_values.values())
        if consent is not True:
            return {
                "status": "consent_required",
                "secret_count": len(legacy_values),
                "backup_file": None,
                "message": "检测到旧版明文凭据；只有明确同意后才会创建无秘密普通配置备份并迁移。",
            }
        self._require_writable_data()
        validate_no_embedded_credentials(raw)
        previous_refs = self._credential_refs(raw)
        effective = copy.deepcopy(raw)
        # Preserve already-migrated values if an interrupted old installation has mixed state.
        for secret_id in sorted(previous_refs - set(legacy_values)):
            value = self._credential_store.read(secret_id)
            if value is None:
                raise CredentialStoreError("旧配置引用的凭据缺失，迁移未开始；请重新配置该秘密")
            set_secret(effective, secret_id, value)
            legacy_values[secret_id] = value
        ordinary = copy.deepcopy(effective)
        for secret_id, _value in list(iter_secret_values(ordinary, include_empty=True)):
            remove_secret(ordinary, secret_id)
        ordinary.pop(CREDENTIAL_REFS_KEY, None)
        ordinary = redact_structure(ordinary, legacy_values.values())
        backup = self._create_credential_backup(ordinary, legacy_values.values())
        with backup.open("r", encoding="utf-8") as stream:
            backup_config = yaml.safe_load(stream) if self._yaml_config else json.load(stream)
        if contains_secret_value(backup_config, legacy_values.values()):
            try:
                backup.unlink()
            except OSError:
                raise CredentialStoreError(
                    "普通配置备份的无秘密验证失败，且不合格备份删除失败；请手工检查备份目录") from None
            raise CredentialStoreError(
                "普通配置备份的无秘密验证失败，不合格备份已删除；未开始凭据迁移")
        ordinary[CREDENTIAL_REFS_KEY] = sorted(legacy_values)

        def verify_migration():
            # Verify through the same public read path used after a restart.
            loaded = self.load_config()
            for secret_id, expected in legacy_values.items():
                if get_secret(loaded, secret_id) != expected:
                    raise CredentialStoreError("凭据迁移后的读取验证失败")
            cleaned = self._load_raw_config()
            if any(iter_secret_values(cleaned)):
                raise CredentialStoreError("旧普通配置中的明文清理验证失败")
            if contains_secret_value(cleaned, legacy_values.values()):
                raise CredentialStoreError("旧普通配置的自由文本秘密清理验证失败")

        try:
            self._save_with_credentials(
                ordinary, legacy_values, previous_refs, verify=verify_migration)
        except CredentialRecoveryError as error:
            reason = self._safe_credential_reason(error, legacy_values.values())
            raise CredentialStoreError(
                f"凭据迁移失败且自动恢复未完成；请勿继续保存或采集，并检查配置与凭据存储。"
                f"无秘密普通备份保留在 {backup}。原因：{reason}") from None
        except CredentialStoreError as error:
            reason = self._safe_credential_reason(error, legacy_values.values())
            raise CredentialStoreError(
                f"凭据迁移失败，已恢复旧配置与原凭据且未保留新明文；无秘密普通备份保留在 {backup}。"
                f"请排除故障后重试。原因：{reason}") from None
        return {
            "status": "migrated", "secret_count": len(legacy_values),
            "backup_file": str(backup),
            "message": "凭据已迁入当前用户凭据存储，已验证读取并清理普通配置中的旧明文。",
        }

    def _save_with_credentials(self, ordinary, secret_values, previous_refs, verify=None):
        desired_refs = set(secret_values)
        all_refs = sorted(previous_refs | desired_refs)
        previous = {}
        attempted = []
        config_existed = self.config_file.exists()
        original_config = self.config_file.read_bytes() if config_existed else None
        config_write_attempted = False
        try:
            for secret_id in all_refs:
                previous[secret_id] = self._credential_store.read(secret_id)
            for secret_id in all_refs:
                desired = secret_values.get(secret_id)
                if desired == previous[secret_id]:
                    continue
                # The current attempt may take effect before an Adapter raises.
                attempted.append(secret_id)
                if desired is None:
                    self._credential_store.delete(secret_id)
                else:
                    self._credential_store.write(secret_id, desired)
            for secret_id in all_refs:
                if self._credential_store.read(secret_id) != secret_values.get(secret_id):
                    raise CredentialStoreError("凭据写入后验证失败；不会保存明文配置")
            config_write_attempted = True
            self._write_raw_config(ordinary)
            if verify is not None:
                verify()
        except Exception as error:
            reason = self._safe_credential_reason(
                error, list(secret_values.values()) + list(previous.values()))
            rollback_failed = False
            if config_write_attempted:
                try:
                    if config_existed:
                        self._write_config_bytes(original_config)
                        if self.config_file.read_bytes() != original_config:
                            rollback_failed = True
                    else:
                        self.config_file.unlink(missing_ok=True)
                        if self.config_file.exists():
                            rollback_failed = True
                except Exception:
                    rollback_failed = True
            for secret_id in reversed(attempted):
                try:
                    original = previous[secret_id]
                    if original is None:
                        self._credential_store.delete(secret_id)
                    else:
                        self._credential_store.write(secret_id, original)
                    if self._credential_store.read(secret_id) != original:
                        rollback_failed = True
                except Exception:
                    rollback_failed = True
            if rollback_failed:
                raise CredentialRecoveryError(
                    "凭据操作失败且自动恢复未完成；请检查配置与 Windows 凭据管理器。"
                    f"原因：{reason}") from None
            raise CredentialStoreError(
                "凭据操作失败，已恢复原配置与原凭据；未保留新明文，请排除故障后重试。"
                f"原因：{reason}") from None

    def ai_disclosure(self, config=None):
        """Return the complete outbound/cost disclosure before enabling AI."""
        effective = self.load_config() if config is None else copy.deepcopy(config)
        return build_ai_disclosure(effective, self._load_raw_config())

    def ai_model_list_disclosure(self, config=None):
        effective = self.load_config() if config is None else config
        ai = effective.get("ai", {})
        endpoint = model_list_endpoint(ai.get("base_url", ""))
        message = (
            "获取模型列表会向以下完整地址发送一次 GET 请求：\n"
            f"{endpoint}\n\n"
            "请求会在 Authorization 中携带用户填写的 API Key，不发送公告或筛选标准。"
            "服务提供方可能计费或记录请求，相关责任与费用由用户承担。"
            "该操作不会自动启用正式 AI 筛选，也不会保存或修改启用状态。"
        )
        return {"endpoint": endpoint, "message": message}

    def list_ai_models(self, config=None, consent=False):
        """Disclose the exact models URL and key use before user-initiated discovery."""
        effective = self.load_config() if config is None else config
        disclosure = self.ai_model_list_disclosure(effective)
        if consent is not True:
            raise AIConsentRequired(disclosure["message"])
        ai = effective.get("ai", {})
        return list_models(
            chat_endpoint(ai.get("base_url", "")), ai.get("api_key", ""),
            adapter=self._ai_adapter,
        )

    def ai_model_test_disclosure(self, config=None):
        effective = self.load_config() if config is None else config
        ai = effective.get("ai", {})
        endpoint = chat_endpoint(ai.get("base_url", ""))
        message = (
            "模型测试会向以下用户端点发送一次简短请求：\n"
            f"{endpoint}\n\n"
            "请求文本仅为“Reply with OK only.”，最多请求 64 个输出 token；"
            "不包含公告标题、正文或 AI 筛选标准。\n"
            "该请求可能产生费用，费用由用户承担。测试不会自动启用正式 AI 筛选，"
            "也不会保存或修改启用状态。"
        )
        return {"endpoint": endpoint, "message": message}

    def test_ai_model(self, config=None, consent=False):
        """Run one disclosed short test without saving or enabling formal screening."""
        effective = self.load_config() if config is None else config
        disclosure = self.ai_model_test_disclosure(effective)
        if consent is not True:
            return {"status": "consent_required", **disclosure}
        ai = effective.get("ai", {})
        test_model(
            disclosure["endpoint"], ai.get("api_key", ""), ai.get("model", ""),
            adapter=self._ai_adapter,
        )
        return {
            "status": "passed",
            "message": "模型简短测试已通过；正式 AI 筛选启用状态未改变。",
        }

    def save_config(self, config, ai_consent=False, preserve_ai=False):
        self._require_writable_data()
        current = self._load_raw_config()
        if any(iter_secret_values(current)):
            raise CredentialStoreError(
                "检测到旧版明文凭据；保存前必须创建无秘密备份并经明确同意迁移，未继续写入")
        effective = public_config(copy.deepcopy(config))
        if preserve_ai and self.config_file.exists():
            # Ordinary/source saves never submit AI edits or require AI consent.
            current_effective = self.load_config()
            if "ai" in current_effective:
                effective["ai"] = copy.deepcopy(current_effective["ai"])
            else:
                effective.pop("ai", None)
        validate_no_embedded_credentials(effective)
        if not preserve_ai:
            prepare_ai_save(effective, current, consent=ai_consent)
        ordinary = copy.deepcopy(effective)
        previous_refs = self._credential_refs(current)
        secret_values = dict(iter_secret_values(ordinary))
        for secret_id, _value in list(iter_secret_values(ordinary, include_empty=True)):
            remove_secret(ordinary, secret_id)
        ordinary = redact_structure(ordinary, secret_values.values())
        if secret_values:
            ordinary[CREDENTIAL_REFS_KEY] = sorted(secret_values)
        else:
            ordinary.pop(CREDENTIAL_REFS_KEY, None)
        self._save_with_credentials(ordinary, secret_values, previous_refs)
        self._known_secrets.update(secret_values.values())
        # Return the effective form of what was actually persisted, not the pre-redaction input.
        effective = public_config(copy.deepcopy(ordinary))
        for secret_id, value in secret_values.items():
            set_secret(effective, secret_id, value)
        return effective

    @staticmethod
    def _validate_source(name, url):
        name = str(name or "").strip()
        url = str(url or "").strip()
        parsed = urlsplit(url)
        if not name:
            raise ValueError("来源名称不能为空")
        if parsed.scheme.lower() not in ("http", "https") or not parsed.hostname:
            raise ValueError("列表页 URL 无效，请填写完整的 http:// 或 https:// 地址")
        return name, url

    def register_source(self, name, url):
        name, url = self._validate_source(name, url)
        config = self.load_config()
        if not config:
            config = {
                "keywords": {"include": ["无人机"], "exclude": []}
                if self._yaml_config else "无人机",
                "crawler": {"enabled_sites": [], "use_selenium": False},
                "custom_sites": [],
            }
        sources = copy.deepcopy(config.get("custom_sites", []))
        if any(str(site.get("url", "")).strip() == url for site in sources if isinstance(site, dict)):
            raise ValueError("该来源 URL 已登记")
        sources.append({"name": name, "url": url})
        config["custom_sites"] = sources
        return self.save_config(config, preserve_ai=True)

    def save_sources(self, enabled_sites, custom_sites):
        """保存 GUI 的整组来源；与 CLI 共用名称、URL 和重复校验。"""
        sources = []
        seen_urls = set()
        for site in copy.deepcopy(custom_sites or []):
            if not isinstance(site, dict):
                raise ValueError("来源配置格式错误，请重新添加")
            name, url = self._validate_source(site.get("name"), site.get("url"))
            if url in seen_urls:
                raise ValueError("该来源 URL 已登记")
            seen_urls.add(url)
            site["name"], site["url"] = name, url
            sources.append(site)
        config = self.load_config()
        if not config:
            config = {
                "keywords": {"include": ["无人机"], "exclude": []}
                if self._yaml_config else "无人机",
                "crawler": {"enabled_sites": [], "use_selenium": False},
                "custom_sites": [],
            }
        config["enabled_sites"] = list(dict.fromkeys(
            str(site) for site in (enabled_sites or [])))
        config["custom_sites"] = sources
        return self.save_config(config, preserve_ai=True)

    def browser_status(self):
        """返回可选浏览器环境；此检测不影响普通采集，也不等于来源验证。"""
        return copy.deepcopy(self._browser_adapter.detect())

    def open_chrome_download(self, consent=False):
        """只有调用者传入用户明确同意时才打开系统 Chrome 官方下载页。"""
        if consent is not True:
            return False
        return bool(self._browser_adapter.open_download_page())

    def _registered_sources(self, config):
        """保留全部已登记条目及其有效性；有效性与实际验证严格分离。"""
        sources = []
        enabled = config.get("enabled_sites", [])
        if not isinstance(enabled, list):
            enabled = []
        defaults = get_default_sites()
        for raw_key in enabled:
            key = str(raw_key)
            if key in defaults:
                site = defaults[key]
                sources.append({
                    "source_id": f"builtin:{key}", "name": site["name"],
                    "url": site["url"], "valid": True, "configuration_error": "",
                })
            else:
                sources.append({
                    "source_id": f"builtin:{key}", "name": key or "未命名内置来源",
                    "url": "", "valid": False,
                    "configuration_error": "未识别的网站标识，请重新选择来源",
                })
        custom_sites = config.get("custom_sites", [])
        if not isinstance(custom_sites, list):
            custom_sites = []
        for index, site in enumerate(custom_sites, 1):
            if not isinstance(site, dict):
                sources.append({
                    "source_id": f"custom:index:{index}", "name": f"自定义网站 {index}",
                    "url": "", "valid": False,
                    "configuration_error": "来源配置格式错误，请重新添加",
                })
                continue
            raw_url = str(site.get("url") or "").strip()
            name = str(site.get("name") or "").strip() or f"自定义网站 {index}"
            try:
                name, url = self._validate_source(site.get("name"), site.get("url"))
            except ValueError as error:
                sources.append({
                    "source_id": f"custom:{raw_url}" if raw_url else f"custom:index:{index}",
                    "name": name, "url": raw_url, "valid": False,
                    "configuration_error": str(error),
                })
                continue
            sources.append({
                "source_id": f"custom:{url}", "name": name, "url": url,
                "valid": True, "configuration_error": "",
            })
        return sources

    def _read_source_states(self):
        if not self.database_file.exists():
            return {}
        try:
            # 与历史查询共用只读 WAL/immutable 策略，不为旧样本创建 sidecar。
            with closing(self._history().connect()) as connection:
                rows = connection.execute("""
                    SELECT source_id, state, last_attempt_at, last_verified_at, last_error
                    FROM source_states
                """).fetchall()
        except sqlite3.OperationalError as error:
            if "no such table" in str(error).lower():
                return {}
            raise
        return {row[0]: {
            "state": row[1], "last_attempt_at": row[2],
            "last_verified_at": row[3], "last_error": row[4],
        } for row in rows}

    def source_status(self):
        """公开已登记、配置有效性、实际验证及最近结果，不暗示完整覆盖。"""
        sources = self._registered_sources(self.snapshot().config())
        states = self._read_source_states()
        for source in sources:
            state = states.get(source["source_id"], {})
            raw_state = state.get("state", "unverified")
            last_verified = state.get("last_verified_at")
            last_error = state.get("last_error", "")
            public_state = raw_state if raw_state in (
                "unverified", "verified", "partial", "stopped") else (
                    "failed" if raw_state else "unverified")
            source.update({
                "state": public_state,
                "last_attempt_at": state.get("last_attempt_at"),
                "last_verified_at": last_verified,
                "last_error": last_error,
            })
            verification = f"最近验证：{last_verified}" if last_verified else "尚无验证成功记录"
            if not source["valid"]:
                source["state"] = "invalid"
                source["message"] = f"来源配置无效：{source['configuration_error']}"
            elif public_state == "failed":
                source["message"] = f"最近采集失败：{last_error or '未知错误'}；{verification}"
            elif public_state == "partial":
                source["message"] = f"最近仅完成部分采集：{last_error or '结果可能不完整'}；{verification}"
            elif public_state == "stopped":
                source["message"] = f"最近采集已停止，未记为验证成功；{verification}"
            elif public_state == "verified":
                source["message"] = f"最近采集成功；{verification}。不代表以后持续可用或完整覆盖"
            else:
                source["message"] = "已登记，尚未通过实际采集验证"
        valid_count = sum(source["valid"] for source in sources)
        verified_count = sum(
            source["valid"] and bool(source["last_verified_at"]) for source in sources)
        invalid_count = sum(not source["valid"] for source in sources)
        failed_count = sum(source["state"] == "failed" for source in sources)
        partial_count = sum(source["state"] == "partial" for source in sources)
        summary = (
            f"已登记来源 {len(sources)} 个（有效 {valid_count} 个）；"
            f"已验证来源 {verified_count} 个。登记不代表实际可用或完整覆盖。"
        )
        if invalid_count:
            summary += f"无效登记 {invalid_count} 个，请按来源明细修正。"
        if failed_count:
            summary += f"最近来源失败 {failed_count} 个，结果可能不完整。"
        if partial_count:
            summary += f"最近部分采集 {partial_count} 个，结果可能不完整。"
        current_successes = sum(source["state"] == "verified" for source in sources)
        stopped_count = sum(source["state"] == "stopped" for source in sources)
        attempted_valid = any(
            source["valid"] and source["last_attempt_at"] for source in sources)
        if invalid_count and not attempted_valid:
            collection_state = "invalid"
        elif invalid_count or partial_count or (failed_count and current_successes):
            collection_state = "partial"
        elif failed_count:
            collection_state = "failed"
        elif stopped_count:
            collection_state = "stopped"
        elif current_successes:
            collection_state = "verified"
        else:
            collection_state = "unverified"
        return {
            "registered_count": len(sources),
            "selected_count": len(sources),
            "valid_count": valid_count,
            "verified_count": verified_count,
            "collection_state": collection_state,
            "sources": sources,
            "summary": summary,
        }

    def snapshot(self, config=None):
        config = copy.deepcopy(self.load_config() if config is None else config)
        keyword_config = config.get("keywords", {})
        legacy_email_enabled = isinstance(keyword_config, dict) and isinstance(config.get("email"), dict)
        if isinstance(keyword_config, dict):
            config["keywords"] = keyword_config.get("include", [])
            config["exclude"] = config.get("exclude", keyword_config.get("exclude", []))
        for key in ("keywords", "exclude", "must_contain"):
            config[key] = self._words(config.get(key, ""))
        crawler_config = config.get("crawler", {})
        config["enabled_sites"] = config.get(
            "enabled_sites", crawler_config.get("enabled_sites", []))
        config["use_selenium"] = config.get(
            "use_selenium", crawler_config.get("use_selenium", False))
        return RunSnapshot.capture(config, legacy_email_enabled)

    def validate_run(self, snapshot):
        """启动前返回结构化配置错误；有效配置返回 None，且不启动 Adapter/存储。"""
        if not isinstance(snapshot, RunSnapshot):
            raise TypeError("validate_run 需要 snapshot() 创建的运行配置快照")
        config = snapshot.config()
        try:
            validate_enabled_ai(config)
        except AIConfigurationError as error:
            message = str(error)
            return {
                "error_code": "AI_CONFIGURATION_ERROR",
                "configuration_error": message,
                "source_error": message,
            }
        if build_ai_disclosure(config)["confirmation_required"]:
            message = (
                "AI 端点和筛选标准尚未经用户明确确认；本轮不会创建 AI 请求。"
                "请在 AI 设置中查看完整披露并确认。"
            )
            return {
                "error_code": "AI_CONFIRMATION_REQUIRED",
                "configuration_error": message,
                "source_error": message,
            }
        sources = self._registered_sources(config)
        if not any(source["valid"] for source in sources):
            invalid_details = "；".join(
                f"{source['name']}：{source['configuration_error']}"
                for source in sources if not source["valid"]
            )
            message = "没有有效的采集来源，本轮未抓取网站。"
            if invalid_details:
                message += f"无效登记：{invalid_details}。"
            message += "请在网站源管理中添加并保存自定义网站，或启用内置网站；已登记不代表已验证或完整覆盖。"
            return {
                "error_code": "NO_VALID_SOURCES",
                "source_error": message,
            }
        if config.get("use_selenium"):
            browser = self.browser_status()
            if not browser["available"]:
                return {
                    "error_code": "BROWSER_UNAVAILABLE",
                    "source_error": browser["message"] + "请完成环境检测，或关闭浏览器模式后使用普通采集。",
                    "browser": browser,
                }
        return None

    def run_once(self, snapshot, progress_callback=None, log_callback=None, stop_event=None):
        if not isinstance(snapshot, RunSnapshot):
            raise TypeError("run_once 需要 snapshot() 创建的运行配置快照")
        self._require_writable_data()
        with self._state_lock:
            pending_other_single = (self._single_pending is not None and
                                    self._single_pending is not stop_event)
            active_other_monitor = (self._monitoring and
                                    self._monitor_stop_event is not stop_event)
            if self._running or pending_other_single or active_other_monitor:
                raise RuntimeError("已有采集或监控任务正在运行")
            if self._single_pending is stop_event:
                self._single_pending = None
            self._running = True
            # GUI 在启动请求时创建令牌；即使用户在线程进入本方法前停止，
            # 该令牌也不会被新 Event 覆盖。无令牌的独立运行仍可在 idle stop 后开始。
            self._stop_event = stop_event if stop_event is not None else threading.Event()
            stop_event = self._stop_event
        storage = None
        try:
            config = snapshot.config()
            configuration_error = self.validate_run(snapshot)
            if configuration_error:
                return {
                    "new_count": 0,
                    "failed_sites": [],
                    "total_crawlers": 0,
                    **configuration_error,
                    "ai_stats": {},
                    "stopped": stop_event.is_set(),
                }
            storage = Storage(self.database_file)
            keywords = self._words(config.get("keywords", ""))
            exclude = self._words(config.get("exclude", ""))
            must_contain = self._words(config.get("must_contain", ""))
            core_config = copy.deepcopy(config)
            crawler_config = copy.deepcopy(core_config.get("crawler", {}))
            crawler_config["enabled_sites"] = list(config.get("enabled_sites", []))
            crawler_config["use_selenium"] = bool(config.get("use_selenium", False))
            core_config["crawler"] = crawler_config
            legacy_email = config.get("email") if snapshot.legacy_email_enabled else None
            core = MonitorCore(
                keywords=keywords,
                exclude_keywords=exclude,
                must_contain_keywords=must_contain,
                notify_method="email" if legacy_email else None,
                email=legacy_email.get("receiver", "") if legacy_email else "",
                email_config=legacy_email,
                log_callback=log_callback,
                ai_config=config.get("ai"),
                storage=storage,
                config=core_config,
                crawler_factory=self._crawler_factory,
                ai_adapter=self._ai_adapter,
            )
            result = core.run_once(
                progress_callback=progress_callback,
                stop_event=stop_event,
            )
            configured_sources = self._registered_sources(config)
            by_name = {}
            for source in configured_sources:
                by_name.setdefault(source["name"], []).append(source)
                if source["source_id"].startswith("builtin:"):
                    # 旧的专用 Adapter 以来源键作为 name；公共状态仍使用稳定来源 ID。
                    key = source["source_id"].split(":", 1)[1]
                    by_name.setdefault(key, []).append(source)
            used = set()
            states = []
            attempted_at = str(self._clock())
            for source_result in result.get("source_results", []):
                source = next((item for item in configured_sources
                               if item["source_id"] == source_result.get("source_id")
                               and item["source_id"] not in used), None)
                if source is None and source_result.get("url"):
                    source = next((item for item in configured_sources
                                   if item["url"] == source_result["url"]
                                   and item["source_id"] not in used), None)
                if source is None:
                    # 旧测试/第三方 Adapter 没有来源 ID 时保留名称兼容路径。
                    source = next((item for item in by_name.get(source_result["name"], [])
                                   if item["source_id"] not in used), None)
                if source is None:
                    continue
                used.add(source["source_id"])
                state = copy.deepcopy(source)
                state.update({
                    "state": source_result["state"],
                    "last_attempt_at": attempted_at,
                    "last_verified_at": attempted_at if source_result["verified"] else None,
                    "last_error": source_result.get("error", ""),
                })
                states.append(state)
            storage.record_source_states(states)
            if not stop_event.is_set() and not legacy_email:
                self._notification_factory(storage, log_callback).send_pending(config, stop_event)
            result["stopped"] = stop_event.is_set()
            return result
        finally:
            if storage is not None:
                storage.close()
            with self._state_lock:
                self._running = False

    def autostart_status(self):
        """读取当前用户的真实专用设置；普通配置中的旧布尔值不是事实源。"""
        try:
            value = self._autostart_adapter.read()
        except Exception as error:
            return {
                "ok": False, "state_known": False, "enabled": None,
                "error_code": "AUTOSTART_READ_FAILED",
                "message": f"无法读取 Windows 实际自启动状态：{error}",
            }
        enabled = value is not None
        return {
            "ok": True, "state_known": True, "enabled": enabled,
            "message": "当前 Windows 用户已启用 BidMonitor 自启动" if enabled
                       else "当前 Windows 用户未启用 BidMonitor 自启动",
        }

    def set_autostart(self, enabled, user_initiated=False):
        """只有显式用户操作才写设置；失败时恢复专用值并返回真实读回状态。"""
        enabled = bool(enabled)
        if user_initiated is not True:
            result = self.autostart_status()
            result["rolled_back"] = False
            if result["state_known"]:
                result.update({
                    "ok": False, "error_code": "USER_ACTION_REQUIRED",
                    "message": "只有用户主动操作才能修改 Windows 自启动设置",
                })
            return result
        try:
            before = self._autostart_adapter.read()
        except Exception as error:
            return {
                "ok": False, "state_known": False, "enabled": None,
                "error_code": "AUTOSTART_READ_FAILED", "rolled_back": False,
                "message": f"无法读取 Windows 实际自启动状态，未修改设置：{error}",
            }
        previous_enabled = before is not None
        if previous_enabled == enabled:
            return {
                "ok": True, "state_known": True, "enabled": enabled,
                "rolled_back": False,
                "message": "当前 Windows 用户已启用 BidMonitor 自启动" if enabled
                           else "当前 Windows 用户未启用 BidMonitor 自启动",
            }
        try:
            self._autostart_adapter.set_enabled(enabled)
            actual = self._autostart_adapter.read()
            if (actual is not None) != enabled:
                raise RuntimeError("设置后的实际状态与请求不一致")
            return {
                "ok": True, "state_known": True, "enabled": enabled,
                "rolled_back": False,
                "message": "已启用当前 Windows 用户的 BidMonitor 自启动" if enabled
                           else "已禁用当前 Windows 用户的 BidMonitor 自启动",
            }
        except Exception as error:
            rollback_error = None
            actual = None
            state_known = False
            try:
                self._autostart_adapter.restore(before)
                actual = self._autostart_adapter.read()
                state_known = True
            except Exception as restore_error:
                rollback_error = restore_error
                try:
                    actual = self._autostart_adapter.read()
                    state_known = True
                except Exception:
                    pass
            rolled_back = state_known and actual == before
            message = f"Windows 自启动设置失败：{error}。"
            message += ("已恢复操作前的 BidMonitor 专用设置。" if rolled_back else
                        "原设置恢复失败，请检查 Windows 实际状态后重试。")
            if rollback_error is not None:
                message += f"恢复错误：{rollback_error}"
            return {
                "ok": False, "state_known": state_known,
                "enabled": (actual is not None) if state_known else None,
                "error_code": "AUTOSTART_UPDATE_FAILED", "rolled_back": rolled_back,
                "message": message,
            }

    @staticmethod
    def _runtime_failure(error, stop_event, monitoring=False):
        operation = "监控" if monitoring else "检索"
        return {
            "new_count": 0, "failed_sites": [], "total_crawlers": 0,
            "error_code": "MONITOR_RUNTIME_ERROR" if monitoring else "RUN_RUNTIME_ERROR",
            "source_error": f"{operation}异常终止：{error}",
            "stopped": stop_event.is_set(),
        }

    def start_single_run(self, snapshot, progress_callback=None, log_callback=None,
                         result_callback=None, finished_callback=None):
        """异步单次运行也在创建线程前登记，关闭窗口不会遇到假空闲竞态。"""
        if not isinstance(snapshot, RunSnapshot):
            raise TypeError("start_single_run 需要 snapshot() 创建的运行配置快照")
        with self._state_lock:
            if self._monitoring or self._running or self._single_pending is not None:
                raise RuntimeError("已有采集或监控任务正在运行")
            stop_event = threading.Event()
            self._single_pending = stop_event
            self._stop_event = stop_event
            worker = threading.Thread(
                target=self._single_run_loop,
                args=(snapshot, stop_event, progress_callback, log_callback,
                      result_callback, finished_callback),
                daemon=True,
                name="BidMonitorSingleRun",
            )
            worker.start()

    def _single_run_loop(self, snapshot, stop_event, progress_callback, log_callback,
                         result_callback, finished_callback):
        try:
            try:
                result = self.run_once(
                    snapshot,
                    progress_callback=progress_callback,
                    log_callback=log_callback,
                    stop_event=stop_event,
                )
            except Exception as error:
                result = self._runtime_failure(error, stop_event)
            if result_callback is not None:
                result_callback(result)
        finally:
            with self._state_lock:
                if self._single_pending is stop_event:
                    self._single_pending = None
            if finished_callback is not None:
                finished_callback()

    def start_monitoring(self, snapshot, progress_callback=None, log_callback=None,
                         result_callback=None, finished_callback=None):
        """启动持续监控；等待下一轮期间仍保持可查询、可停止的运行状态。"""
        if not isinstance(snapshot, RunSnapshot):
            raise TypeError("start_monitoring 需要 snapshot() 创建的运行配置快照")
        with self._state_lock:
            if self._monitoring or self._running or self._single_pending is not None:
                raise RuntimeError("已有采集或监控任务正在运行")
            stop_event = threading.Event()
            self._monitoring = True
            self._stop_event = stop_event
            self._monitor_stop_event = stop_event
            worker = threading.Thread(
                target=self._monitoring_loop,
                args=(snapshot, stop_event, progress_callback, log_callback,
                      result_callback, finished_callback),
                daemon=True,
                name="BidMonitorMonitoring",
            )
            self._monitor_thread = worker
            worker.start()

    def _monitoring_loop(self, snapshot, stop_event, progress_callback, log_callback,
                         result_callback, finished_callback):
        try:
            while not stop_event.is_set():
                try:
                    result = self.run_once(
                        snapshot,
                        progress_callback=progress_callback,
                        log_callback=log_callback,
                        stop_event=stop_event,
                    )
                except Exception as error:
                    result = self._runtime_failure(error, stop_event, monitoring=True)
                    if result_callback is not None:
                        result_callback(result)
                    break
                if result_callback is not None:
                    result_callback(result)
                if result.get("source_error"):
                    break
                if stop_event.wait(snapshot.interval * 60):
                    break
        finally:
            with self._state_lock:
                self._monitoring = False
                self._monitor_thread = None
            if finished_callback is not None:
                finished_callback()

    def lifecycle_status(self):
        """返回关闭决策所需的实际运行状态；空闲与持续监控严格区分。"""
        preference_error = ""
        try:
            # 周期状态查询只读普通偏好；不得因 #7 的引用而访问 Windows 凭据管理器。
            config = self._load_raw_config()
        except Exception as error:
            # 配置记忆损坏不能阻止用户关闭窗口；本次活动中关闭重新询问。
            config = {}
            preference_error = self.redact_sensitive(str(error))
        if "remember_close_action" in config:
            close_action = config.get("close_action")
            remembered = (bool(config.get("remember_close_action")) and
                          close_action in ("tray", "exit"))
        elif "minimize_to_tray" in config:
            # 旧版显式托盘偏好只映射到“监控中”的选择；空闲退出仍遵循新规格。
            close_action = "tray" if bool(config.get("minimize_to_tray")) else "exit"
            remembered = True
        else:
            close_action = None
            remembered = False
        with self._state_lock:
            state = ("running" if self._running or self._single_pending is not None else
                     "monitoring" if self._monitoring else "idle")
        return {
            "state": state, "busy": state != "idle",
            "close_action": close_action if remembered else None,
            "close_action_remembered": remembered,
            "close_preference_error": preference_error,
        }

    def _remember_close_choice(self, result, action, remember):
        result["remembered"] = False
        if not remember:
            return result
        try:
            config = self.load_config()
            config["close_action"] = action
            config["remember_close_action"] = True
            self.save_config(config, preserve_ai=True)
            result["remembered"] = True
        except Exception as error:
            result["warning"] = f"关闭选择已执行，但记忆保存失败：{error}"
        return result

    def clear_close_preference(self):
        """用户主动清除记忆；不影响其他配置或 Windows 自启动。"""
        config = self.load_config()
        config["close_action"] = None
        config["remember_close_action"] = False
        self.save_config(config, preserve_ai=True)
        return {"ok": True, "message": "已清除关闭选择记忆；监控中关闭时将重新询问"}

    def request_close(self, action=None, remember=False, tray_adapter=None):
        """处理关闭决策；空闲时始终停止并退出，不沿用托盘偏好。"""
        if action not in (None, "tray", "exit"):
            raise ValueError("关闭选择必须是 tray 或 exit")
        status = self.lifecycle_status()
        if not status["busy"]:
            self.stop()
            result = {"action": "exit", "message": "已退出"}
            if action is not None:
                # 用户在对话框停留期间任务可能结束；退出仍应保存其显式记忆。
                return self._remember_close_choice(result, action, remember)
            return result
        if action is None and status["close_action_remembered"]:
            action = status["close_action"]
        if action == "exit":
            self.stop()
            return self._remember_close_choice(
                {"action": "exit", "message": "监控已停止，应用退出"}, action, remember)
        if action == "tray":
            adapter = tray_adapter
            if adapter is None:
                return {
                    "action": "error", "error_code": "TRAY_UNAVAILABLE",
                    "message": "系统托盘不可用；窗口仍保持打开，监控未转入后台。",
                }
            try:
                started = adapter.start()
            except Exception as error:
                return {
                    "action": "error", "error_code": "TRAY_UNAVAILABLE",
                    "message": f"系统托盘启动失败：{error}；窗口仍保持打开，监控未转入后台。",
                }
            if started is not True:
                return {
                    "action": "error", "error_code": "TRAY_UNAVAILABLE",
                    "message": "系统托盘不可用；窗口仍保持打开，监控未转入后台。",
                }
            return self._remember_close_choice(
                {"action": "background", "message": "监控已在系统托盘中继续运行"},
                action, remember,
            )
        return {"action": "ask", "message": "监控正在运行，请选择后台运行或停止并退出"}

    def stop(self):
        with self._state_lock:
            self._stop_event.set()
            if self._monitor_stop_event is not None:
                self._monitor_stop_event.set()

    def _history(self):
        return History(
            self.database_file,
            forbid_wal_sidecar=self._database_read_only,
        )

    def history_sources(self):
        return self._history().sources()

    def query_history(self, **filters):
        return self._history().query(**filters)

    def export_history(self, path, **filters):
        return self._history().export(path, **filters)

    def clear_history(self):
        self._require_writable_data()
        with self._state_lock:
            if self._running:
                raise RuntimeError("请先停止采集，再清除历史")
        storage = Storage(self.database_file)
        try:
            storage.clear_all()
        finally:
            storage.close()

    def close(self):
        self.stop()

    @staticmethod
    def _words(value):
        if isinstance(value, str):
            return [word.strip() for word in value.replace("，", ",").split(",") if word.strip()]
        return [str(word).strip() for word in (value or []) if str(word).strip()]
