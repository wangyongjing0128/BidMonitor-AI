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

    def query(self, keyword='', source='', notified='', start='', end='', limit=100, offset=0):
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
            total = db.execute('SELECT COUNT(*) FROM bids' + where, args).fetchone()[0]
            sql = 'SELECT title,publish_date,source,purchaser,notified,url,created_at FROM bids' + where + ' ORDER BY created_at DESC,id DESC'
            if limit is not None:
                sql += ' LIMIT ? OFFSET ?'
                args.extend([max(1, int(limit)), max(0, int(offset))])
            return total, [dict(r) for r in db.execute(sql, args)]

    def export(self, path, **filters):
        total, rows = self.query(**filters, limit=None)

        def safe(value):
            value = str(value or '')
            return "'" + value if value.lstrip().startswith(('=', '+', '-', '@')) else value

        with open(path, 'w', encoding='utf-8-sig', newline='') as stream:
            writer = csv.writer(stream)
            writer.writerow(['标题', '发布日期', '来源', '采购单位', '通知状态', '原文链接', '入库时间'])
            for row in rows:
                row['notified'] = '已完成通知' if row['notified'] else '待通知'
                writer.writerow([safe(row[k]) for k in ('title', 'publish_date', 'source', 'purchaser', 'notified', 'url', 'created_at')])
        return total
