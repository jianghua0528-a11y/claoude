"""
本地存档  ·  store.py
SQLite 存原始条目 (去重前)。两个用处:
  1. 知道哪些是"新"的 —— watch 模式只推新消息
  2. 攒历史 —— RSS 只留最近几十条, 存下来才能回看前几天
库文件默认 data/market_news.db, 可用环境变量 MARKET_NEWS_DB 改。
"""
import json
import os
import sqlite3
from datetime import datetime
from pathlib import Path

from .models import UTC, NewsItem, from_epoch

_SCHEMA = """
CREATE TABLE IF NOT EXISTS news (
    uid TEXT PRIMARY KEY,
    source TEXT NOT NULL, source_name TEXT NOT NULL, lang TEXT NOT NULL,
    title TEXT NOT NULL, summary TEXT NOT NULL, url TEXT NOT NULL,
    published INTEGER NOT NULL, fetched INTEGER NOT NULL,
    flagged INTEGER NOT NULL, tags TEXT NOT NULL, symbols TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_news_published ON news (published);
"""


def default_path() -> str:
    return os.getenv("MARKET_NEWS_DB", "data/market_news.db")


class Store:
    def __init__(self, path: str = ""):
        path = path or default_path()
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.executescript(_SCHEMA)

    def save(self, items) -> list:
        """入库, 返回这次真正新增的条目 (已存在的跳过)。"""
        now = int(datetime.now(UTC).timestamp())
        fresh = []
        with self.db:
            for it in items:
                cur = self.db.execute(
                    "INSERT OR IGNORE INTO news VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    (it.uid, it.source, it.source_name, it.lang, it.title, it.summary, it.url,
                     int(it.published.timestamp()), now, int(it.flagged),
                     json.dumps(it.tags, ensure_ascii=False),
                     json.dumps(it.symbols, ensure_ascii=False)))
                if cur.rowcount:
                    fresh.append(it)
        return fresh

    def load(self, since: datetime, until: datetime = None, sources=None) -> list:
        sql, args = "SELECT * FROM news WHERE published >= ?", [int(since.timestamp())]
        if until is not None:
            sql += " AND published <= ?"
            args.append(int(until.timestamp()))
        if sources:
            sql += f" AND source IN ({','.join('?' * len(sources))})"
            args += list(sources)
        rows = self.db.execute(sql + " ORDER BY published DESC", args).fetchall()
        return [NewsItem(source=r[1], source_name=r[2], lang=r[3], title=r[4], summary=r[5],
                         url=r[6], published=from_epoch(r[7]), flagged=bool(r[9]),
                         tags=json.loads(r[10]), symbols=json.loads(r[11]), uid=r[0])
                for r in rows]

    def close(self):
        self.db.close()
