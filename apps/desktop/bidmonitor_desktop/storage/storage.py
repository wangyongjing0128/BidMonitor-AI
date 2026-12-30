"""
数据存储模块 - 使用 SQLite 存储招标信息

优化说明（v1.1.1）：
- 使用线程本地存储复用数据库连接，提升性能
- 所有公开方法签名保持不变，完全向后兼容
"""
import sqlite3
import hashlib
import os
import threading
import json
from datetime import datetime
from typing import List, Optional
from dataclasses import dataclass, asdict
from contextlib import closing
from .. import paths
from ..notification_ledger import (
    NotificationMigrationRequired, migration_required as notification_migration_required,
)
from .. import ai_review


@dataclass
class BidInfo:
    """招标信息数据类"""
    title: str
    url: str
    publish_date: str
    source: str
    content: str = ""
    purchaser: str = ""
    
    @property
    def unique_id(self) -> str:
        """生成唯一标识（基于URL的MD5）"""
        return hashlib.md5(self.url.encode()).hexdigest()


class Storage:
    """SQLite 数据存储类
    
    使用线程本地存储管理数据库连接，每个线程复用同一个连接，
    避免频繁创建和关闭连接带来的性能开销。
    """
    
    def __init__(self, db_path: str = None):
        if db_path is None:
            selected = paths.select_data_paths()
            if selected.migration_required:
                raise RuntimeError(paths.migration_message(selected))
            db_path = selected.database_file
        self.db_path = db_path
        # 线程本地存储，用于复用数据库连接
        self._local = threading.local()
        # 确保目录存在
        db_dir = os.path.dirname(db_path)
        if db_dir:  # 处理相对路径情况
            os.makedirs(db_dir, exist_ok=True)
        self._init_db()
    
    def _get_connection(self) -> sqlite3.Connection:
        """获取当前线程的数据库连接（复用机制）"""
        if not hasattr(self._local, 'conn') or self._local.conn is None:
            self._local.conn = sqlite3.connect(self.db_path, timeout=30)
        return self._local.conn
    
    def close(self):
        """关闭当前线程的数据库连接（用于清理资源）"""
        if hasattr(self._local, 'conn') and self._local.conn is not None:
            try:
                self._local.conn.close()
            except:
                pass
            self._local.conn = None
    
    def _init_db(self):
        """初始化数据库表"""
        with closing(sqlite3.connect(self.db_path, timeout=30)) as conn:
            if notification_migration_required(conn):
                raise NotificationMigrationRequired(
                    "旧通知账本仍需明确迁移；请先通过桌面 Module 备份并迁移")
            if ai_review.inspect(conn)["required"]:
                raise ai_review.AIReviewMigrationRequired(
                    "旧公告或待复核记录仍需明确迁移；请先通过桌面 Module 备份并迁移")
            conn.execute("PRAGMA journal_mode=WAL")
            cursor = conn.cursor()
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS bids (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    unique_id TEXT UNIQUE NOT NULL,
                    title TEXT NOT NULL,
                    url TEXT NOT NULL,
                    publish_date TEXT,
                    source TEXT,
                    content TEXT,
                    purchaser TEXT,
                    notified INTEGER DEFAULT 0,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    ai_state TEXT,
                    ai_reason TEXT NOT NULL DEFAULT '',
                    ai_attempt_count INTEGER NOT NULL DEFAULT 0,
                    ai_next_retry_at TEXT,
                    ai_updated_at TEXT,
                    ai_correction_reason TEXT NOT NULL DEFAULT '',
                    ai_corrected_at TEXT
                )
            """)
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_unique_id ON bids(unique_id)
            """)
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_notified ON bids(notified)
            """)
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_created_at ON bids(created_at)
            """)
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS deliveries (
                    bid_id TEXT NOT NULL,
                    channel TEXT NOT NULL,
                    recipient TEXT NOT NULL,
                    success INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'failed',
                    contact_name TEXT NOT NULL DEFAULT '',
                    failure_reason TEXT NOT NULL DEFAULT '',
                    receipt_id TEXT,
                    delivered_at TEXT,
                    attempts INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (bid_id, channel, recipient)
                )
            """)
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS source_states (
                    source_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    url TEXT NOT NULL,
                    state TEXT NOT NULL,
                    last_attempt_at TEXT,
                    last_verified_at TEXT,
                    last_error TEXT NOT NULL DEFAULT ''
                )
            """)
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS ai_pending (
                    unique_id TEXT PRIMARY KEY,
                    bid_json TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
                )
            """)
            conn.commit()
    
    def exists(self, bid: BidInfo) -> bool:
        """检查招标信息是否已存在"""
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute(
            "SELECT 1 FROM bids WHERE unique_id = ?",
            (bid.unique_id,)
        )
        return cursor.fetchone() is not None
    
    def save(self, bid: BidInfo, notified: bool = False) -> bool:
        """保存招标信息，返回是否成功（新记录为True，重复为False）"""
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute("""
            INSERT OR IGNORE INTO bids (unique_id, title, url, publish_date, source, content, purchaser, notified)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            bid.unique_id,
            bid.title,
            bid.url,
            bid.publish_date,
            bid.source,
            bid.content,
            bid.purchaser,
            1 if notified else 0
        ))
        conn.commit()
        return cursor.rowcount == 1
    
    def mark_notified(self, bids):
        """标记招标信息已发送通知
        
        Args:
            bids: 可以是单个BidInfo、BidInfo列表、或URL列表
        """
        conn = self._get_connection()
        cursor = conn.cursor()
        
        # 处理不同输入类型
        if hasattr(bids, 'unique_id'):
            # 单个BidInfo对象
            cursor.execute(
                "UPDATE bids SET notified = 1 WHERE unique_id = ?",
                (bids.unique_id,)
            )
        elif isinstance(bids, list) and len(bids) > 0:
            if hasattr(bids[0], 'unique_id'):
                # BidInfo列表
                for bid in bids:
                    cursor.execute(
                        "UPDATE bids SET notified = 1 WHERE unique_id = ?",
                        (bid.unique_id,)
                    )
            elif isinstance(bids[0], str):
                # URL列表
                for url in bids:
                    unique_id = hashlib.md5(url.encode()).hexdigest()
                    cursor.execute(
                        "UPDATE bids SET notified = 1 WHERE unique_id = ?",
                        (unique_id,)
                    )
        
        conn.commit()
    
    def get_unnotified(self) -> List[BidInfo]:
        """获取未通知的招标信息"""
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute("""
            SELECT title, url, publish_date, source, content, purchaser
            FROM bids WHERE notified = 0
              AND (ai_state IS NULL OR ai_state = 'relevant')
        """)
        rows = cursor.fetchall()
        return [
            BidInfo(
                title=row[0],
                url=row[1],
                publish_date=row[2],
                source=row[3],
                content=row[4],
                purchaser=row[5]
            )
            for row in rows
        ]
    
    def get_recent(self, days: int = 7) -> List[BidInfo]:
        """获取最近几天的招标信息"""
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute("""
            SELECT title, url, publish_date, source, content, purchaser
            FROM bids 
            WHERE datetime(created_at) > datetime('now', ?)
            ORDER BY created_at DESC
        """, (f'-{days} days',))
        rows = cursor.fetchall()
        return [
            BidInfo(
                title=row[0],
                url=row[1],
                publish_date=row[2],
                source=row[3],
                content=row[4],
                purchaser=row[5]
            )
            for row in rows
        ]
    
    def get_all(self) -> List[BidInfo]:
        """获取所有招标信息"""
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute("""
            SELECT title, url, publish_date, source, content, purchaser
            FROM bids 
            ORDER BY created_at DESC
        """)
        rows = cursor.fetchall()
        return [
            BidInfo(
                title=row[0],
                url=row[1],
                publish_date=row[2],
                source=row[3],
                content=row[4],
                purchaser=row[5]
            )
            for row in rows
        ]
    
    def count_all(self) -> int:
        """获取总记录数"""
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) FROM bids")
        return cursor.fetchone()[0]

    def clear_all(self):
        """清空所有数据"""
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute("DELETE FROM bids")
        cursor.execute("DELETE FROM deliveries")
        cursor.execute("DELETE FROM ai_pending")
        conn.commit()

    def delivered_ids(self, channel: str, recipient: str):
        rows = self._get_connection().execute("""
            SELECT d.bid_id FROM deliveries d JOIN bids b ON b.unique_id = d.bid_id
            WHERE d.channel = ? AND d.recipient = ?
              AND d.status IN ('submitted', 'delivered') AND b.notified = 0
        """, (channel, recipient))
        return {row[0] for row in rows}

    def failed_delivery_ids(self):
        """Failures remain outstanding even while their channel is temporarily disabled."""
        rows = self._get_connection().execute(
            "SELECT DISTINCT bid_id FROM deliveries WHERE status = 'failed'").fetchall()
        return {row[0] for row in rows}

    def record_delivery(self, bids, channel: str, recipient: str, success: bool):
        """Compatibility for old callers: a boolean success proves submission only."""
        self.record_delivery_state(
            bids, channel, recipient, "submitted" if success else "failed")

    def record_delivery_state(self, bids, channel: str, recipient: str, status: str,
                              contact_name: str = "", failure_reason: str = "",
                              receipt_id: str = None):
        """Persist one real attempt; delivered requires a non-empty receipt identity."""
        if status not in ("failed", "submitted", "delivered"):
            raise ValueError("未知通知账本状态")
        if status == "delivered" and not str(receipt_id or "").strip():
            raise ValueError("已送达必须有真实回执标识")
        success = int(status in ("submitted", "delivered"))
        delivered_at = "CURRENT_TIMESTAMP" if status == "delivered" else "NULL"
        conn = self._get_connection()
        with conn:
            for bid in bids:
                conn.execute(f"""
                    INSERT INTO deliveries (
                        bid_id, channel, recipient, success, status, contact_name,
                        failure_reason, receipt_id, delivered_at, attempts
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, {delivered_at}, 1)
                    ON CONFLICT(bid_id, channel, recipient) DO UPDATE SET
                        success = CASE
                            WHEN deliveries.status = 'delivered' OR excluded.status = 'delivered'
                            THEN 1 ELSE MAX(deliveries.success, excluded.success) END,
                        status = CASE
                            WHEN deliveries.status = 'delivered' OR excluded.status = 'delivered'
                            THEN 'delivered'
                            WHEN deliveries.status = 'submitted' OR excluded.status = 'submitted'
                            THEN 'submitted' ELSE 'failed' END,
                        contact_name = excluded.contact_name,
                        failure_reason = excluded.failure_reason,
                        receipt_id = COALESCE(excluded.receipt_id, deliveries.receipt_id),
                        delivered_at = COALESCE(excluded.delivered_at, deliveries.delivered_at),
                        attempts = deliveries.attempts + 1,
                        updated_at = CURRENT_TIMESTAMP
                """, (
                    bid.unique_id, channel, recipient, success, status, contact_name,
                    failure_reason, receipt_id,
                ))

    def save_pending_ai(self, bid: BidInfo, reason: str):
        conn = self._get_connection()
        with conn:
            conn.execute("""
                INSERT INTO ai_pending (unique_id, bid_json, reason) VALUES (?, ?, ?)
                ON CONFLICT(unique_id) DO UPDATE SET bid_json = excluded.bid_json,
                    reason = excluded.reason, updated_at = CURRENT_TIMESTAMP
            """, (bid.unique_id, json.dumps(asdict(bid), ensure_ascii=False), reason))

    def save_ai_result(self, bid: BidInfo, state: str, reason: str,
                       attempt_count: int, next_retry_at, updated_at: str) -> bool:
        """Persist one AI state without changing any existing delivery evidence."""
        if state not in ("relevant", "rejected", "pending"):
            raise ValueError("未知 AI 复核状态")
        created = not self.exists(bid)
        conn = self._get_connection()
        with conn:
            conn.execute("""
                INSERT INTO bids (
                    unique_id, title, url, publish_date, source, content, purchaser,
                    notified, ai_state, ai_reason, ai_attempt_count,
                    ai_next_retry_at, ai_updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?)
                ON CONFLICT(unique_id) DO UPDATE SET
                    title = excluded.title,
                    url = excluded.url,
                    publish_date = excluded.publish_date,
                    source = excluded.source,
                    content = excluded.content,
                    purchaser = excluded.purchaser,
                    ai_state = excluded.ai_state,
                    ai_reason = excluded.ai_reason,
                    ai_attempt_count = excluded.ai_attempt_count,
                    ai_next_retry_at = excluded.ai_next_retry_at,
                    ai_updated_at = excluded.ai_updated_at
            """, (
                bid.unique_id, bid.title, bid.url, bid.publish_date, bid.source,
                bid.content, bid.purchaser, state, reason, attempt_count,
                next_retry_at, updated_at,
            ))
        return created

    def correct_ai_rejection(self, url: str, correction_reason: str, corrected_at: str):
        """Correct only a rejected row; retain the original AI and human reasons separately."""
        conn = self._get_connection()
        with conn:
            row = conn.execute(
                "SELECT ai_state FROM bids WHERE url = ?", (url,),
            ).fetchone()
            if row is None:
                raise ValueError("找不到要纠正的本机公告")
            if row[0] == "relevant":
                return "already_relevant"
            if row[0] != "rejected":
                raise ValueError("只有已筛除公告可以纠正为 AI 相关公告")
            conn.execute("""
                UPDATE bids SET ai_state = 'relevant', ai_attempt_count = 0,
                    ai_next_retry_at = NULL, ai_correction_reason = ?,
                    ai_corrected_at = ?, ai_updated_at = ?
                WHERE url = ? AND ai_state = 'rejected'
            """, (correction_reason, corrected_at, corrected_at, url))
        return "corrected"

    def get_pending_ai_results(self, urls=None):
        selected = set(urls or []) or None
        rows = self._get_connection().execute("""
            SELECT title, url, publish_date, source, content, purchaser, ai_attempt_count
            FROM bids WHERE ai_state = 'pending' ORDER BY ai_updated_at, id
        """).fetchall()
        return [(BidInfo(*row[:6]), row[6]) for row in rows
                if selected is None or row[1] in selected]

    def get_due_ai(self, due_at: str):
        """Future and exhausted retries stay at rest until an explicit user action."""
        rows = self._get_connection().execute("""
            SELECT title, url, publish_date, source, content, purchaser, ai_attempt_count
            FROM bids
            WHERE ai_state = 'pending' AND ai_next_retry_at IS NOT NULL
              AND ai_next_retry_at <= ?
            ORDER BY ai_updated_at, id
        """, (due_at,)).fetchall()
        return [(BidInfo(*row[:6]), row[6]) for row in rows]

    def get_pending_ai(self):
        return [BidInfo(**json.loads(row[0])) for row in
                self._get_connection().execute("SELECT bid_json FROM ai_pending ORDER BY updated_at")]

    def remove_pending_ai(self, bid: BidInfo):
        conn = self._get_connection()
        with conn:
            conn.execute("DELETE FROM ai_pending WHERE unique_id = ?", (bid.unique_id,))

    def record_source_states(self, states):
        """记录本轮实际来源结果；失败或部分采集不会刷新历史验证时间。"""
        with self._get_connection() as conn:
            conn.executemany("""
                INSERT INTO source_states (
                    source_id, name, url, state, last_attempt_at,
                    last_verified_at, last_error
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(source_id) DO UPDATE SET
                    name = excluded.name,
                    url = excluded.url,
                    state = excluded.state,
                    last_attempt_at = excluded.last_attempt_at,
                    last_verified_at = COALESCE(
                        excluded.last_verified_at, source_states.last_verified_at),
                    last_error = excluded.last_error
            """, [(
                state["source_id"], state["name"], state["url"], state["state"],
                state["last_attempt_at"], state.get("last_verified_at"),
                state.get("last_error", ""),
            ) for state in states])

    def get_page(self, limit: int = 50, offset: int = 0):
        rows = self._get_connection().execute("""
            SELECT title, url, publish_date, source, content, purchaser FROM bids
            ORDER BY publish_date DESC, id DESC LIMIT ? OFFSET ?
        """, (limit, offset))
        return [BidInfo(*row) for row in rows]

    def count_today(self):
        return self._get_connection().execute("""
            SELECT COUNT(*) FROM bids
            WHERE created_at >= datetime(date('now', 'localtime'), 'utc')
              AND created_at < datetime(date('now', 'localtime', '+1 day'), 'utc')
        """).fetchone()[0]
