"""桌面历史公告的只读查询与 CSV 导出。"""
import csv
import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path

from . import paths


class History:
    def __init__(self, path=None, forbid_wal_sidecar=None):
        if path is None:
            selected = paths.select_data_paths()
            path = selected.database_file
            if forbid_wal_sidecar is None:
                forbid_wal_sidecar = selected.database_read_only
        self.path = Path(path).resolve()
        self.forbid_wal_sidecar = bool(forbid_wal_sidecar)

    def connect(self):
        from .crawler.listing import is_notice_noise
        uri = self.path.as_uri() + '?mode=ro'
        wal_path = self.path.with_name(self.path.name + '-wal')
        # A dormant/checkpointed database must remain a truly read-only sample:
        # plain mode=ro can still create WAL/SHM sidecars beside an old WAL DB.
        # A non-empty WAL needs normal read-only WAL processing so recent commits
        # remain visible while the application is collecting.
        try:
            has_pending_wal = wal_path.stat().st_size > 0
        except FileNotFoundError:
            has_pending_wal = False
        if has_pending_wal and self.forbid_wal_sidecar:
            raise RuntimeError(paths.PENDING_WAL_MESSAGE)
        if not has_pending_wal:
            uri += '&immutable=1'
        db = sqlite3.connect(uri, uri=True, timeout=10)
        db.create_function('notice_noise', 2, is_notice_noise, deterministic=True)
        return db

    def sources(self):
        if not self.path.exists():
            return []
        with closing(self.connect()) as db:
            return [r[0] for r in db.execute("SELECT DISTINCT source FROM bids WHERE source<>'' AND NOT notice_noise(title,url) ORDER BY source")]

    @staticmethod
    def _add_notification_states(connection, rows):
        """Aggregate target evidence without presenting binary notified as delivery."""
        labels = {
            "pending": "待通知", "failed": "失败",
            "submitted": "已提交", "delivered": "已送达",
        }
        table = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='deliveries'"
        ).fetchone()
        by_url = {}
        if table and rows:
            columns = {
                row[1] for row in connection.execute("PRAGMA table_info(deliveries)")
            }
            state_sql = "d.status" if "status" in columns else (
                "CASE WHEN d.success = 1 THEN 'submitted' ELSE 'failed' END")
            variable_limit = connection.getlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER)
            chunk_size = min(500, variable_limit) if variable_limit > 0 else 500
            for start in range(0, len(rows), chunk_size):
                chunk = rows[start:start + chunk_size]
                placeholders = ",".join("?" for _row in chunk)
                targets = connection.execute(f"""
                    SELECT b.url, {state_sql} FROM deliveries d
                    JOIN bids b ON b.unique_id = d.bid_id WHERE b.url IN ({placeholders})
                """, [row["url"] for row in chunk]).fetchall()
                for url, state in targets:
                    if state not in ("failed", "submitted", "delivered"):
                        raise ValueError("未知通知账本状态")
                    by_url.setdefault(url, []).append(state)
        for row in rows:
            states = by_url.get(row["url"], [])
            if any(state == "failed" for state in states):
                state = "failed"
                label = labels[state]
            elif not row["notified"]:
                # A submitted subset must not hide targets never attempted after stop.
                state = "pending"
                if states and all(state == "delivered" for state in states):
                    label = "部分目标已送达，其余待通知"
                elif states:
                    label = "部分目标已提交，其余待通知"
                else:
                    label = labels[state]
            elif states and all(state == "delivered" for state in states):
                state = "delivered"
                label = labels[state]
            else:
                # Old notified=1 and old success=1 prove at most submission.
                state = "submitted"
                label = labels[state]
            row["notification_state"] = state
            row["notification_state_label"] = label
            if row.get("ai_state") == "rejected":
                row["notification_state"] = "ai_rejected"
                row["notification_state_label"] = "已筛除，默认不通知"
            elif row.get("ai_state") == "pending":
                row["notification_state"] = "ai_pending"
                row["notification_state_label"] = "待复核，暂不通知"

    def query(self, keyword='', source='', notified='', start='', end='', limit=100, offset=0,
              ai_state=''):
        if ai_state not in ('', 'relevant', 'rejected', 'pending', 'none'):
            raise ValueError('未知 AI 复核状态')
        for value in (start, end):
            if value:
                date.fromisoformat(value)
        if start and end and start > end:
            raise ValueError('开始日期不能晚于结束日期')
        clauses, args = ['NOT notice_noise(title,url)'], []
        for term in keyword.split():
            term = term.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
            clauses.append(r"(title LIKE ? ESCAPE '\' OR content LIKE ? ESCAPE '\' OR purchaser LIKE ? ESCAPE '\')")
            args.extend(['%' + term + '%'] * 3)
        if source:
            clauses.append('source=?')
            args.append(source)
        if notified != '':
            if str(notified) not in ('0', '1'):
                raise ValueError('未知通知状态')
            clauses.append('notified=?')
            args.append(int(notified))
        if start or end:
            clauses.append("substr(publish_date,1,10) GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'")
        for value, operator in ((start, '>='), (end, '<=')):
            if value:
                clauses.append('substr(publish_date,1,10)' + operator + '?')
                args.append(value)
        if not self.path.exists():
            return 0, []
        where = ' WHERE ' + ' AND '.join(clauses) if clauses else ''
        with closing(self.connect()) as db:
            db.row_factory = sqlite3.Row
            db.execute('BEGIN')
            bid_columns = {row[1] for row in db.execute('PRAGMA table_info(bids)')}
            has_ai = 'ai_state' in bid_columns
            if str(notified) == '0' and has_ai:
                clauses.append("(ai_state IS NULL OR ai_state = 'relevant')")
            if ai_state:
                if not has_ai:
                    return 0, []
                clauses.append('ai_state IS NULL' if ai_state == 'none' else 'ai_state=?')
                if ai_state != 'none':
                    args.append(ai_state)
            where = ' WHERE ' + ' AND '.join(clauses) if clauses else ''
            total = db.execute('SELECT COUNT(*) FROM bids' + where, args).fetchone()[0]
            ai_columns = ('ai_state,ai_reason,ai_attempt_count,ai_next_retry_at,ai_updated_at,'
                          'ai_correction_reason,ai_corrected_at') if has_ai else (
                              "NULL ai_state,'' ai_reason,0 ai_attempt_count,"
                              "NULL ai_next_retry_at,NULL ai_updated_at,"
                              "'' ai_correction_reason,NULL ai_corrected_at")
            sql = ('SELECT title,publish_date,source,purchaser,notified,url,created_at,'
                   + ai_columns + ' FROM bids' + where +
                   ' ORDER BY created_at DESC,id DESC')
            if limit is not None:
                sql += ' LIMIT ? OFFSET ?'
                args.extend([max(1, int(limit)), max(0, int(offset))])
            rows = [dict(r) for r in db.execute(sql, args)]
            labels = {'relevant': 'AI 相关公告', 'rejected': '已筛除公告',
                      'pending': '待复核公告'}
            for row in rows:
                row['ai_state_label'] = labels.get(row['ai_state'], '无 AI 判定')
            self._add_notification_states(db, rows)
            return total, rows

    def export(self, path, **filters):
        total, rows = self.query(**filters, limit=None)

        def safe(value):
            value = str(value or '')
            return "'" + value if value.lstrip().startswith(('=', '+', '-', '@')) else value

        with open(path, 'w', encoding='utf-8-sig', newline='') as stream:
            writer = csv.writer(stream)
            writer.writerow([
                '标题', '发布日期', '来源', '采购单位', 'AI 判定', 'AI 理由',
                'AI 复核轮次', '下次复核时间', '人工纠正理由', '通知状态', '原文链接', '入库时间',
            ])
            keys = (
                'title', 'publish_date', 'source', 'purchaser', 'ai_state_label',
                'ai_reason', 'ai_attempt_count', 'ai_next_retry_at',
                'ai_correction_reason', 'notification_state_label', 'url', 'created_at',
            )
            for row in rows:
                writer.writerow([safe(row[k]) for k in keys])
        return total
