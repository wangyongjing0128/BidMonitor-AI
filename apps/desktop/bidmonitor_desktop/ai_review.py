"""AI three-state schema inspection and conservative legacy-pending migration."""
import json
import os
import shutil
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path



AI_REVIEW_MAX_ATTEMPTS = 3
AI_REVIEW_DELAY_SECONDS = 60
_AI_COLUMNS = {
    "ai_state": "TEXT",
    "ai_reason": "TEXT NOT NULL DEFAULT ''",
    "ai_attempt_count": "INTEGER NOT NULL DEFAULT 0",
    "ai_next_retry_at": "TEXT",
    "ai_updated_at": "TEXT",
    "ai_correction_reason": "TEXT NOT NULL DEFAULT ''",
    "ai_corrected_at": "TEXT",
}


class AIReviewMigrationRequired(RuntimeError):
    pass


def _table_exists(connection, name):
    return connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,),
    ).fetchone() is not None


def _legacy_pending(connection):
    if not _table_exists(connection, "ai_pending"):
        return []
    return connection.execute(
        "SELECT unique_id, bid_json, reason, updated_at FROM ai_pending ORDER BY unique_id",
    ).fetchall()


def inspect(connection):
    exists = _table_exists(connection, "bids")
    columns = ({row[1] for row in connection.execute("PRAGMA table_info(bids)")}
               if exists else set())
    pending = _legacy_pending(connection)
    return {
        "required": exists and bool(set(_AI_COLUMNS) - columns),
        "bids_present": exists,
        "legacy_pending_count": len(pending),
    }


def _snapshot(source_file, destination):
    source = sqlite3.connect(
        Path(source_file).resolve().as_uri() + "?mode=ro", uri=True, timeout=30)
    with closing(source):
        target = sqlite3.connect(destination)
        with closing(target):
            source.backup(target)
            target.execute("PRAGMA journal_mode=DELETE").fetchone()
    with closing(sqlite3.connect(destination)) as connection:
        if connection.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise RuntimeError("AI 三态迁移前 SQLite 备份完整性校验失败")


def _all_rows(connection, table):
    if not _table_exists(connection, table):
        return None
    return connection.execute(f"SELECT * FROM {table}").fetchall()


def _pending_bid(row):
    from .storage.storage import BidInfo
    unique_id, payload, reason, updated_at = row
    data = json.loads(payload)
    if not isinstance(data, dict):
        raise ValueError("旧待复核公告不是对象")
    bid = BidInfo(**data)
    if bid.unique_id != unique_id:
        raise ValueError("旧待复核公告身份与 URL 不一致")
    if not isinstance(reason, str):
        raise ValueError("旧待复核原因不是文本")
    return bid, reason, updated_at


def _apply(database_file):
    with closing(sqlite3.connect(database_file, timeout=30)) as connection:
        with connection:
            columns = {row[1] for row in connection.execute("PRAGMA table_info(bids)")}
            for name, definition in _AI_COLUMNS.items():
                if name not in columns:
                    connection.execute(f"ALTER TABLE bids ADD COLUMN {name} {definition}")
            existing = {row[0] for row in connection.execute("SELECT unique_id FROM bids")}
            created = 0
            reused = 0
            for row in _legacy_pending(connection):
                bid, reason, updated_at = _pending_bid(row)
                if bid.unique_id in existing:
                    reused += 1
                else:
                    created += 1
                    existing.add(bid.unique_id)
                connection.execute("""
                    INSERT INTO bids (
                        unique_id, title, url, publish_date, source, content, purchaser,
                        notified, ai_state, ai_reason, ai_attempt_count,
                        ai_next_retry_at, ai_updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 0, 'pending', ?, 0, ?, ?)
                    ON CONFLICT(unique_id) DO UPDATE SET
                        ai_state = 'pending', ai_reason = excluded.ai_reason,
                        ai_attempt_count = 0,
                        ai_next_retry_at = excluded.ai_next_retry_at,
                        ai_updated_at = excluded.ai_updated_at
                """, (
                    bid.unique_id, bid.title, bid.url, bid.publish_date, bid.source,
                    bid.content, bid.purchaser, reason, updated_at, updated_at,
                ))
    return created, reused


def _verify(backup_file, candidate_file):
    with closing(sqlite3.connect(backup_file)) as old:
        old_pending = _legacy_pending(old)
        old_bids = _all_rows(old, "bids") or []
        old_deliveries = _all_rows(old, "deliveries")
        old_ids = {row[1] for row in old_bids}
    with closing(sqlite3.connect(candidate_file)) as new:
        if new.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise RuntimeError("AI 三态迁移后的 SQLite 完整性校验失败")
        columns = {row[1] for row in new.execute("PRAGMA table_info(bids)")}
        if set(_AI_COLUMNS) - columns:
            raise RuntimeError("AI 三态迁移后的公告字段不完整")
        new_bids = _all_rows(new, "bids")
        new_deliveries = _all_rows(new, "deliveries")
        rows = new.execute("""
            SELECT unique_id, url, ai_state, ai_reason FROM bids
        """).fetchall()
        by_id = {row[0]: row for row in rows}
        expected_ids = old_ids | {row[0] for row in old_pending}
        if set(by_id) != expected_ids:
            raise RuntimeError("AI 三态迁移改变或重复了公告身份")
        for pending in old_pending:
            bid, reason, _updated_at = _pending_bid(pending)
            actual = by_id[bid.unique_id]
            if actual[1] != bid.url or actual[2] != "pending" or actual[3] != reason:
                raise RuntimeError("旧待复核公告的身份、状态或原因未完整保留")
    if old_deliveries != new_deliveries:
        raise RuntimeError("AI 三态迁移不得改写既有通知账本")


def _remove_sidecars(database_file):
    for suffix in ("-wal", "-shm"):
        database_file.with_name(database_file.name + suffix).unlink(missing_ok=True)


def _restore(backup_file, database_file):
    descriptor, name = tempfile.mkstemp(
        prefix=database_file.name + ".ai-review-rollback-", suffix=".tmp",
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
    """Migrate a verified copy, retain the backup, and never call AI or notifications."""
    database_file = Path(database_file).expanduser().resolve()
    backup_descriptor, backup_name = tempfile.mkstemp(
        prefix=database_file.stem + ".ai-review-", suffix=".db",
        dir=database_file.parent)
    os.close(backup_descriptor)
    backup = Path(backup_name)
    staged_descriptor, staged_name = tempfile.mkstemp(
        prefix=database_file.name + ".ai-review-migration-", suffix=".tmp",
        dir=database_file.parent)
    os.close(staged_descriptor)
    staged = Path(staged_name)
    published = False
    backup_verified = False
    try:
        _snapshot(database_file, backup)
        backup_verified = True
        shutil.copyfile(backup, staged)
        created, reused = _apply(staged)
        _verify(backup, staged)
        os.replace(staged, database_file)
        published = True
        _remove_sidecars(database_file)
        _verify(backup, database_file)
    except Exception as error:
        if not backup_verified:
            backup.unlink(missing_ok=True)
            raise RuntimeError(
                f"AI 三态迁移前备份失败；原数据库未改动，未开始迁移。原因：{type(error).__name__}"
            ) from None
        if published:
            try:
                _restore(backup, database_file)
            except Exception:
                raise RuntimeError(
                    f"AI 三态迁移失败且自动恢复未完成；请勿继续写入。恢复前备份：{backup}"
                ) from None
            message = "AI 三态迁移失败，已从迁移前备份恢复"
        else:
            message = "AI 三态迁移在替换前失败；原数据库未改动"
        raise RuntimeError(
            f"{message}；备份保留在 {backup}。原因：{type(error).__name__}"
        ) from None
    finally:
        staged.unlink(missing_ok=True)
    return {
        "status": "migrated",
        "backup_file": str(backup),
        "created_notice_count": created,
        "reused_notice_count": reused,
        "historical_rejections_recoverable": False,
        "message": (
            "已有待复核记录已保留并迁移，未调用 AI 或通知，也未重复生成公告。"
            "过去已被丢弃、从未入库的 AI 筛除公告无法恢复；本迁移不会伪称找回。"
        ),
    }
