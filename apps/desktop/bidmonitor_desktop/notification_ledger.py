"""SQLite notification-ledger migration behind the desktop application Interface."""
import os
import shutil
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path


class NotificationLedgerError(RuntimeError):
    """A ledger migration failed without silently changing its state semantics."""


class NotificationMigrationRequired(NotificationLedgerError):
    """The old boolean ledger must be explicitly migrated before notification writes."""


_STATUS_COLUMNS = {
    "status", "contact_name", "failure_reason", "receipt_id", "delivered_at",
}


def _table_exists(connection, name):
    return connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,),
    ).fetchone() is not None


def migration_required(connection):
    if not _table_exists(connection, "deliveries"):
        return False
    columns = {row[1] for row in connection.execute("PRAGMA table_info(deliveries)")}
    return bool(_STATUS_COLUMNS - columns)


def read_ledger(connection):
    """Read old rows conservatively without treating historical success as delivered."""
    if not _table_exists(connection, "deliveries"):
        return []
    columns = {row[1] for row in connection.execute("PRAGMA table_info(deliveries)")}
    if _STATUS_COLUMNS - columns:
        rows = connection.execute("""
            SELECT d.bid_id, b.title, b.url, d.channel, d.recipient, '',
                   CASE WHEN d.success = 1 THEN 'submitted' ELSE 'failed' END,
                   d.attempts, '', NULL, NULL, d.updated_at
            FROM deliveries d JOIN bids b ON b.unique_id = d.bid_id
            ORDER BY d.updated_at, d.bid_id, d.channel, d.recipient
        """).fetchall()
    else:
        rows = connection.execute("""
            SELECT d.bid_id, b.title, b.url, d.channel, d.recipient, d.contact_name,
                   d.status, d.attempts, d.failure_reason, d.receipt_id,
                   d.delivered_at, d.updated_at
            FROM deliveries d JOIN bids b ON b.unique_id = d.bid_id
            ORDER BY d.updated_at, d.bid_id, d.channel, d.recipient
        """).fetchall()
    keys = (
        "bid_id", "title", "url", "channel", "recipient_hash", "contact_name",
        "status", "attempts", "failure_reason", "receipt_id", "delivered_at",
        "updated_at",
    )
    return [dict(zip(keys, row)) for row in rows]


def _snapshot_database(source_file, destination):
    source = sqlite3.connect(
        Path(source_file).resolve().as_uri() + "?mode=ro", uri=True, timeout=30)
    with closing(source):
        target = sqlite3.connect(destination)
        with closing(target):
            source.backup(target)
            target.execute("PRAGMA journal_mode=DELETE").fetchone()
    with closing(sqlite3.connect(destination)) as connection:
        if connection.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise NotificationLedgerError("迁移前 SQLite 备份完整性校验失败")


def _apply_schema(database_file):
    with closing(sqlite3.connect(database_file, timeout=30)) as connection:
        with connection:
            connection.execute(
                "ALTER TABLE deliveries ADD COLUMN status TEXT NOT NULL DEFAULT 'failed'")
            connection.execute(
                "ALTER TABLE deliveries ADD COLUMN contact_name TEXT NOT NULL DEFAULT ''")
            connection.execute(
                "ALTER TABLE deliveries ADD COLUMN failure_reason TEXT NOT NULL DEFAULT ''")
            connection.execute("ALTER TABLE deliveries ADD COLUMN receipt_id TEXT")
            connection.execute("ALTER TABLE deliveries ADD COLUMN delivered_at TEXT")
            connection.execute("""
                UPDATE deliveries SET
                    status = CASE WHEN success = 1 THEN 'submitted' ELSE 'failed' END,
                    contact_name = '', failure_reason = '', receipt_id = NULL,
                    delivered_at = NULL
            """)


def _legacy_rows(database_file):
    with closing(sqlite3.connect(database_file)) as connection:
        return connection.execute("""
            SELECT bid_id, channel, recipient, success, attempts, updated_at
            FROM deliveries ORDER BY bid_id, channel, recipient
        """).fetchall()


def _verify_migration(backup_file, candidate_file):
    expected = _legacy_rows(backup_file)
    with closing(sqlite3.connect(candidate_file)) as connection:
        if connection.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise NotificationLedgerError("迁移后的 SQLite 完整性校验失败")
        columns = {row[1] for row in connection.execute("PRAGMA table_info(deliveries)")}
        if _STATUS_COLUMNS - columns:
            raise NotificationLedgerError("迁移后的通知账本字段不完整")
        actual = connection.execute("""
            SELECT bid_id, channel, recipient, success, attempts, updated_at,
                   status, receipt_id, delivered_at
            FROM deliveries ORDER BY bid_id, channel, recipient
        """).fetchall()
    if len(actual) != len(expected):
        raise NotificationLedgerError("迁移前后通知目标数量不一致")
    for old, new in zip(expected, actual):
        if old != new[:6]:
            raise NotificationLedgerError("迁移改变了历史目标、尝试次数或时间")
        expected_status = "submitted" if old[3] == 1 else "failed"
        if new[6] != expected_status or new[7] is not None or new[8] is not None:
            raise NotificationLedgerError("历史成功只能迁移为已提交，且不能伪造送达回执")


def _remove_sidecars(database_file):
    for suffix in ("-wal", "-shm"):
        database_file.with_name(database_file.name + suffix).unlink(missing_ok=True)


def _restore_backup(backup_file, database_file):
    descriptor, name = tempfile.mkstemp(
        prefix=database_file.name + ".notification-rollback-", suffix=".tmp",
        dir=database_file.parent)
    os.close(descriptor)
    staged = Path(name)
    try:
        shutil.copyfile(backup_file, staged)
        os.replace(staged, database_file)
        _remove_sidecars(database_file)
    finally:
        staged.unlink(missing_ok=True)


def migrate(database_file):
    """Back up, migrate and verify a copy, then atomically publish the new ledger."""
    database_file = Path(database_file).expanduser().resolve()
    database_file.parent.mkdir(parents=True, exist_ok=True)
    backup_descriptor, backup_name = tempfile.mkstemp(
        prefix=database_file.stem + ".notification-ledger-", suffix=".db",
        dir=database_file.parent)
    os.close(backup_descriptor)
    backup = Path(backup_name)
    staged_descriptor, staged_name = tempfile.mkstemp(
        prefix=database_file.name + ".notification-migration-", suffix=".tmp",
        dir=database_file.parent)
    os.close(staged_descriptor)
    staged = Path(staged_name)
    published = False
    backup_verified = False
    try:
        _snapshot_database(database_file, backup)
        backup_verified = True
        shutil.copyfile(backup, staged)
        _apply_schema(staged)
        _verify_migration(backup, staged)
        os.replace(staged, database_file)
        published = True
        _remove_sidecars(database_file)
        _verify_migration(backup, database_file)
    except Exception as error:
        if not backup_verified:
            try:
                backup.unlink(missing_ok=True)
            except OSError:
                raise NotificationLedgerError(
                    "通知账本迁移前备份失败；原数据库未改动，未开始迁移。"
                    f"不完整文件不得用作备份，请手工删除：{backup}"
                ) from None
            raise NotificationLedgerError(
                "通知账本迁移前备份失败；原数据库未改动，未开始迁移。"
                f"不完整备份已删除。原因：{type(error).__name__}"
            ) from None
        if published:
            try:
                _restore_backup(backup, database_file)
            except Exception:
                raise NotificationLedgerError(
                    f"通知账本迁移失败且自动恢复未完成；请勿继续写入。恢复前备份保留在 {backup}"
                ) from None
            message = "通知账本迁移失败，已从迁移前备份恢复；请排除故障后重试"
        else:
            message = "通知账本迁移在替换前失败；原数据库未改动，迁移前备份已保留"
        raise NotificationLedgerError(f"{message}：{backup}。原因：{type(error).__name__}") from None
    finally:
        staged.unlink(missing_ok=True)
    with closing(sqlite3.connect(database_file)) as connection:
        entry_count = len(read_ledger(connection))
    return {
        "status": "migrated",
        "backup_file": str(backup),
        "entry_count": entry_count,
        "message": "通知账本已备份并迁移；历史成功仅记为已提交，未推定为已送达。",
    }
