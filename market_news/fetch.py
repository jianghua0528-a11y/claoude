"""
抓取 + 解析  ·  fetch.py
RSS/Atom 走通用解析; 国内 7x24 快讯各有一个小适配器, 能按时间往回翻页。
并发抓全部源, 单个源挂了不影响其他源 —— 失败原因记在 FetchReport 里。
"""
import gzip
import io
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime
from email.utils import parsedate_to_datetime

from .models import UTC, NewsItem, clean, from_cst, from_epoch, make_uid, split_headline
from .sources import SOURCES

UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/126.0 Safari/537.36")
MAX_BYTES = 8 * 1024 * 1024   # 单个响应上限
SUMMARY_MAX = 600             # 有的 RSS 把全文塞进 description, 存库前截断
MAX_PAGES = 60                # 快讯翻页的硬上限 (金十一页只有 20 条)
_ISO_START = re.compile(r"\d{4}-\d\d-\d\d")


@dataclass
class FetchReport:
    key: str
    name: str
    count: int
    seconds: float
    error: str = ""


# ── HTTP ──────────────────────────────────────────────────────────────
def http_get(url: str, headers=(), timeout: float = 20, retries: int = 1) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*", **dict(headers)})
    for attempt in range(retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = resp.read(MAX_BYTES + 1)
            break
        except urllib.error.HTTPError as e:
            if e.code < 500 or attempt == retries:   # 4xx 重试也没用
                raise
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            if attempt == retries:
                raise
        time.sleep(1.5)
    if body[:2] == b"\x1f\x8b":   # 没要 gzip 但有的站照发
        body = gzip.GzipFile(fileobj=io.BytesIO(body)).read(MAX_BYTES + 1)
    if len(body) > MAX_BYTES:
        raise ValueError("响应超过大小上限")
    return body


def _json(url: str, src, timeout: float):
    return json.loads(http_get(url, src.headers, timeout))


def parse_date(s):
    """RFC 822 (RSS) / ISO 8601 (Atom) / 'YYYY-MM-DD HH:MM:SS' → UTC; 认不出返回 None。"""
    s = (s or "").strip()
    if not s:
        return None
    try:
        if _ISO_START.match(s):
            dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        else:
            dt = parsedate_to_datetime(s)
    except (TypeError, ValueError):
        return None
    if dt.tzinfo is None:   # 不带时区的按 UTC (Investing.com 就是)
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


# ── RSS / Atom ────────────────────────────────────────────────────────
def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def parse_feed(body: bytes, src) -> list:
    out = []
    for el in ET.fromstring(body).iter():
        if _local(el.tag) not in ("item", "entry"):
            continue
        f = {}
        for c in el:
            k = _local(c.tag)
            if k == "link" and c.get("href"):   # Atom: <link rel="alternate" href="…"/>
                if c.get("rel", "alternate") != "alternate":
                    continue
                f.setdefault(k, c.get("href"))
            else:
                f.setdefault(k, (c.text or "").strip())
        published = parse_date(f.get("pubDate") or f.get("published") or f.get("updated")
                               or f.get("date"))
        title = clean(f.get("title"))
        if not title or not published:
            continue
        summary = clean(f.get("description") or f.get("summary") or f.get("encoded")
                        or f.get("content"))
        publisher = clean(f.get("source"))
        if publisher:   # Google News: 标题带 " - 媒体名" 后缀, description 只是一串链接
            if title.endswith(" - " + publisher):
                title = title[:-len(publisher) - 3]
            summary = ""
        if summary == title:
            summary = ""
        out.append(NewsItem(
            src.key, src.name, src.lang, title, summary[:SUMMARY_MAX], f.get("link", ""), published,
            uid=make_uid(src.key, f.get("guid") or f.get("id") or f.get("link") or title)))
    return out


# ── 国内快讯适配器: page_fn(src, cursor, timeout) → (条目, 下一页游标 | None) ──
def _sina(src, cursor, timeout):
    page = cursor or 1
    rows = _json(src.url.format(page=page), src, timeout)["result"]["data"]["feed"]["list"]
    items = []
    for r in rows:
        title, body = split_headline(r.get("rich_text"))
        if not title:
            continue
        try:
            stocks = json.loads(r.get("ext") or "{}").get("stocks") or []
        except ValueError:
            stocks = []
        items.append(NewsItem(
            src.key, src.name, src.lang, title, body[:SUMMARY_MAX], r.get("docurl") or "",
            from_cst(r["create_time"]),
            flagged=any(t.get("name") == "焦点" for t in r.get("tag") or []),
            symbols=[s["key"] for s in stocks if s.get("key")],
            uid=make_uid(src.key, r["id"])))
    return items, (page + 1 if rows else None)


def _eastmoney(src, cursor, timeout):
    data = _json(src.url.format(cursor=cursor or ""), src, timeout).get("data") or {}
    items = []
    for r in data.get("fastNewsList") or []:
        head, body = split_headline(r.get("summary"))
        title = clean(r.get("title")) or head
        if not title:
            continue
        items.append(NewsItem(
            src.key, src.name, src.lang, title, body[:SUMMARY_MAX],
            f"https://finance.eastmoney.com/a/{r['code']}.html", from_cst(r["showTime"]),
            flagged=bool(r.get("titleColor")),   # 网站上标红的
            uid=make_uid(src.key, r["code"])))
    return items, (data.get("sortEnd") or None)


def _jin10_data_release(d: dict) -> str:
    """经济数据发布 → "美国11月季调后非农就业人口: 实际 -0.6万人 · 预期 5 · 前值 1.9"。"""
    unit = d.get("unit") or ""
    parts = [f"实际 {d.get('actual')}{unit}"]
    if d.get("consensus") not in (None, ""):
        parts.append(f"预期 {d['consensus']}")
    if d.get("previous") not in (None, ""):
        parts.append(f"前值 {d['previous']}")
    return f"{d.get('country', '')}{d.get('time_period') or ''}{d.get('name', '')}: " + " · ".join(parts)


def _jin10(src, cursor, timeout):
    url = src.url + (f"&max_time={urllib.parse.quote_plus(cursor)}" if cursor else "")
    rows = _json(url, src, timeout).get("data") or []
    items = []
    for r in rows:
        d = r.get("data") or {}
        if (r.get("extras") or {}).get("ad") or d.get("lock"):   # 广告 / VIP 锁定条目没正文
            continue
        tags = []
        if r.get("type") == 1 and d.get("name") and d.get("actual") is not None:
            title, body, tags = _jin10_data_release(d), "", ["macro"]
            flagged = bool(r.get("important")) or (d.get("star") or 0) >= 3
        elif d.get("content"):
            title, body = split_headline(d.get("content"), d.get("title"))
            flagged = bool(r.get("important"))
        else:
            continue
        items.append(NewsItem(
            src.key, src.name, src.lang, title, body[:SUMMARY_MAX],
            d.get("source_link") or f"https://flash.jin10.com/detail/{r['id']}",
            from_cst(r["time"]), flagged=flagged, tags=tags, uid=make_uid(src.key, r["id"])))
    return items, (rows[-1]["time"] if rows else None)


def _wallstreetcn(src, cursor, timeout):
    url = src.url + (f"&cursor={urllib.parse.quote_plus(str(cursor))}" if cursor else "")
    data = _json(url, src, timeout).get("data") or {}
    items = []
    for r in data.get("items") or []:
        title, body = split_headline(r.get("content_text"), r.get("title"))
        if not title:
            continue
        items.append(NewsItem(
            src.key, src.name, src.lang, title, body[:SUMMARY_MAX], r.get("uri") or "",
            from_epoch(r["display_time"]), flagged=(r.get("score") or 0) >= 2,
            uid=make_uid(src.key, r["id"])))
    return items, (data.get("next_cursor") or None)


def _gelonghui(src, cursor, timeout):
    items = []
    for r in _json(src.url, src, timeout).get("result") or []:
        text = r.get("content") or ""
        prefix = r.get("contentPrefix") or ""   # "格隆汇12月5日｜"
        if prefix and text.startswith(prefix):
            text = text[len(prefix):]
        title, body = split_headline(text, r.get("title"))
        if not title:
            continue
        items.append(NewsItem(
            src.key, src.name, src.lang, title, body[:SUMMARY_MAX], r.get("route") or "",
            from_epoch(r["createTimestamp"]),
            symbols=[s["name"] for s in r.get("relatedStocks") or [] if s.get("name")],
            uid=make_uid(src.key, r["id"])))
    return items, None   # 只取最新一页


_PAGERS = {"sina": _sina, "eastmoney": _eastmoney, "jin10": _jin10,
           "wallstreetcn": _wallstreetcn, "gelonghui": _gelonghui}


# ── 入口 ──────────────────────────────────────────────────────────────
def fetch_source(src, since=None, max_items: int = 1000, timeout: float = 20) -> list:
    """抓一个源。给了 since 时, 快讯源会一直往回翻到 since (最多攒 max_items 条)。"""
    if src.parser == "rss":
        items = parse_feed(http_get(src.url, src.headers, timeout), src)
    else:
        page_fn, items, cursor = _PAGERS[src.parser], [], None
        for _ in range(MAX_PAGES):
            batch, cursor = page_fn(src, cursor, timeout)
            items += batch
            if (not batch or cursor is None or since is None or len(items) >= max_items
                    or min(i.published for i in batch) < since):
                break
    for it in items:
        it.tags = list(dict.fromkeys([*src.hint, *it.tags]))
    if since is not None:
        items = [i for i in items if i.published >= since]
    return items


def _describe(e: Exception) -> str:
    if isinstance(e, urllib.error.HTTPError):
        return f"HTTP {e.code}"
    if isinstance(e, urllib.error.URLError):
        return f"连接失败: {e.reason}"
    return f"{type(e).__name__}: {e}"[:160]


def fetch_all(sources=None, since=None, max_items: int = 1000, timeout: float = 20,
              workers: int = 8) -> tuple:
    """并发抓多个源 → (全部条目, [FetchReport])。"""
    sources = list(SOURCES if sources is None else sources)

    def one(src):
        t0 = time.monotonic()
        try:
            items, err = fetch_source(src, since, max_items, timeout), ""
        except Exception as e:   # 第三方接口什么错都可能出; 记下来, 别拖垮其他源
            items, err = [], _describe(e)
        return items, FetchReport(src.key, src.name, len(items), time.monotonic() - t0, err)

    if not sources:
        return [], []
    with ThreadPoolExecutor(max_workers=min(workers, len(sources))) as pool:
        results = list(pool.map(one, sources))
    return [i for batch, _ in results for i in batch], [r for _, r in results]
