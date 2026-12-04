"""
统一新闻结构  ·  models.py
不管源站是 RSS 还是各家私有 JSON, 进来都压成同一个 NewsItem。
"""
import hashlib
import html
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

UTC = timezone.utc
CST = timezone(timedelta(hours=8))  # 国内快讯源给的都是北京时间

_TAG = re.compile(r"<[^>]+>")
_WS = re.compile(r"\s+")
_HEADLINE = re.compile(r"^\s*【([^】]{2,80})】\s*(.*)$", re.S)
_SENTENCE_END = re.compile(r"[。！？!?；;\n]")


@dataclass
class NewsItem:
    source: str               # 源 key, 如 "jin10"
    source_name: str          # 展示名, 如 "金十数据"
    lang: str                 # zh / en
    title: str
    summary: str
    url: str
    published: datetime       # 带时区, 统一 UTC
    flagged: bool = False     # 源站自己标了"重要"
    tags: list = field(default_factory=list)      # 主题 key, 第一个是主主题
    symbols: list = field(default_factory=list)   # 源站给的相关标的
    score: int = 0            # 重要度, rank.tag_and_score 填
    also: list = field(default_factory=list)      # 同一件事还有哪些源在报 (去重合并后)
    uid: str = ""

    def to_dict(self) -> dict:
        return {
            "uid": self.uid, "source": self.source, "source_name": self.source_name,
            "lang": self.lang, "title": self.title, "summary": self.summary, "url": self.url,
            "published": self.published.astimezone(UTC).isoformat(timespec="seconds"),
            "flagged": self.flagged, "tags": self.tags, "symbols": self.symbols,
            "score": self.score, "also": self.also,
        }


def make_uid(source: str, native_id) -> str:
    return hashlib.sha1(f"{source}|{native_id}".encode("utf-8")).hexdigest()[:16]


def clean(text) -> str:
    """去 HTML 标签/实体, 压空白。"""
    if not text:
        return ""
    text = html.unescape(_TAG.sub(" ", str(text)))
    return _WS.sub(" ", text).strip()


def split_headline(text: str, title: str = "") -> tuple:
    """快讯常见 "【标题】正文" 或干脆没标题 → 拆成 (标题, 正文)。"""
    text, title = clean(text), clean(title)
    if title:
        return title, ("" if text == title else text)
    m = _HEADLINE.match(text)
    if m:
        return m.group(1).strip(), m.group(2).strip()
    # 没标题: 取第一句当标题, 太长就截断
    cut = _SENTENCE_END.search(text)
    head = text[:cut.start()] if cut and cut.start() >= 8 else text
    if len(head) > 70:
        head = head[:70] + "…"
    return head, ("" if head == text else text)


def from_cst(s: str) -> datetime:
    """'2026-12-05 07:32:18' (北京时间) → UTC。"""
    return datetime.strptime(s, "%Y-%m-%d %H:%M:%S").replace(tzinfo=CST).astimezone(UTC)


def from_epoch(ts) -> datetime:
    return datetime.fromtimestamp(int(ts), UTC)
