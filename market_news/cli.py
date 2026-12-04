"""
命令行  ·  cli.py
    python -m market_news digest  [--hours 6] [--theme macro,crypto] [--lang zh] [--min-stars 1]
    python -m market_news watch   [--interval 60] [--theme ...] [--min-stars 1]
    python -m market_news sources [--check]
"""
import argparse
import json
import sys
import time
from collections import deque
from datetime import datetime, timedelta

from .digest import display_tz, format_line, render_markdown
from .fetch import fetch_all
from .models import UTC
from .rank import THEME_NAMES, is_duplicate, rank_items, stars
from .sources import SOURCES, select
from .store import Store


def _csv(s: str) -> set:
    return {x.strip() for x in (s or "").split(",") if x.strip()}


def _keep(item, themes: set, lang: str, min_stars: int) -> bool:
    return ((not themes or themes & set(item.tags)) and (not lang or item.lang == lang)
            and stars(item) >= min_stars)


def _themes(spec: str) -> set:
    themes = _csv(spec)
    unknown = themes - set(THEME_NAMES)
    if unknown:
        raise ValueError(f"未知主题: {', '.join(sorted(unknown))} (可选: {', '.join(THEME_NAMES)})")
    return themes


# ── digest ────────────────────────────────────────────────────────────
def cmd_digest(args) -> int:
    sources, themes = select(args.sources), _themes(args.theme)
    now = datetime.now(UTC)
    since = now - timedelta(hours=args.hours)
    store = Store(args.db)
    reports = []
    if not args.no_fetch:
        fetched, reports = fetch_all(sources, since, max_items=args.max_items, timeout=args.timeout)
        store.save(fetched)
    raw = store.load(since, sources=[s.key for s in sources])
    store.close()
    items = [i for i in rank_items(raw) if _keep(i, themes, args.lang, args.min_stars)]

    if args.json:
        text = json.dumps({
            "generated": now.isoformat(timespec="seconds"), "hours": args.hours,
            "sources": [vars(r) for r in reports], "items": [i.to_dict() for i in items],
        }, ensure_ascii=False, indent=1)
    else:
        text = render_markdown(items, reports, args.hours, now, raw_count=len(raw),
                               top_limit=args.top, theme_limit=args.theme_limit or 10**9,
                               summary_len=args.summary, links=args.links)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(text)
        print(f"已写入 {args.out}: {len(items)} 条", file=sys.stderr)
    else:
        print(text)
    return 1 if reports and all(r.error for r in reports) else 0


# ── watch ─────────────────────────────────────────────────────────────
def cmd_watch(args) -> int:
    sources, themes = select(args.sources), _themes(args.theme)
    fast = [s for s in sources if s.tier == "flash"]
    slow_every = max(1, round(300 / args.interval))   # 非快讯源 5 分钟轮一次就够
    store, tz, recent = Store(args.db), display_tz(), deque(maxlen=400)
    print(f"盯盘中: {len(sources)} 个源, 每 {args.interval} 秒刷新快讯, Ctrl+C 退出", file=sys.stderr)
    cycle = 0
    try:
        while True:
            now = datetime.now(UTC)
            batch = sources if cycle % slow_every == 0 or not fast else fast
            fetched, reports = fetch_all(batch, now - timedelta(minutes=args.lookback),
                                         max_items=200, timeout=args.timeout)
            for r in reports:
                if r.error and cycle == 0:
                    print(f"  ! {r.name}: {r.error}", file=sys.stderr)
            for it in reversed(rank_items(store.save(fetched))):   # 旧的先打
                if any(is_duplicate(it, seen) for seen in recent):
                    continue   # 别家刚报过同一件事
                recent.append(it)
                if _keep(it, themes, args.lang, args.min_stars):
                    print(format_line(it, now, tz, args.summary, args.links), flush=True)
            cycle += 1
            time.sleep(args.interval)
    except KeyboardInterrupt:
        return 0
    finally:
        store.close()


# ── sources ───────────────────────────────────────────────────────────
def cmd_sources(args) -> int:
    sources = select(args.sources)
    if not args.check:
        for s in sources:
            print(f"{s.key:14} {s.tier:9} {s.lang}  {s.name}")
        return 0
    now = datetime.now(UTC)
    items, reports = fetch_all(sources, timeout=args.timeout)
    newest = {}
    for it in items:
        newest[it.source] = max(newest.get(it.source, it.published), it.published)
    for r in reports:
        if r.error:
            status = f"失败  {r.error}"
        elif r.key in newest:
            age = (now - newest[r.key]).total_seconds() / 60
            status = f"正常  {r.count:3} 条, 最新一条 {age:.0f} 分钟前"
        else:
            status = "正常  但没有带时间的条目"
        print(f"{r.key:14} {r.seconds:5.1f}s  {status}")
    return 1 if any(r.error for r in reports) else 0


# ── 入口 ──────────────────────────────────────────────────────────────
def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(prog="python -m market_news", description="多源实时财经新闻聚合")
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp):
        sp.add_argument("--sources", default="", help="源 key 或类别(flash/media/crypto/official), 逗号分隔; 默认全部")
        sp.add_argument("--timeout", type=float, default=20, help="单次请求超时秒数")
        sp.add_argument("--db", default="", help="SQLite 路径 (默认 data/market_news.db)")

    def filters(sp):
        sp.add_argument("--theme", default="", help="只看这些主题: " + ",".join(THEME_NAMES))
        sp.add_argument("--lang", default="", choices=["", "zh", "en"], help="只看中文/英文")
        sp.add_argument("--min-stars", type=int, default=0, choices=[0, 1, 2, 3], help="最低星级")
        sp.add_argument("--summary", type=int, default=120, help="摘要截断长度, 0 = 只要标题")
        sp.add_argument("--links", action="store_true", help="带原文链接")

    d = sub.add_parser("digest", help="抓取并输出简报")
    common(d); filters(d)
    d.add_argument("--hours", type=float, default=6, help="看最近几小时 (默认 6)")
    d.add_argument("--top", type=int, default=40, help="重点区最多几条")
    d.add_argument("--theme-limit", type=int, default=15, help="每个主题最多几条, 0 = 不限")
    d.add_argument("--max-items", type=int, default=1000, help="每个快讯源最多往回翻多少条")
    d.add_argument("--no-fetch", action="store_true", help="不联网, 只用本地已存的")
    d.add_argument("--json", action="store_true", help="输出 JSON")
    d.add_argument("--out", default="", help="写到文件")
    d.set_defaults(fn=cmd_digest)

    w = sub.add_parser("watch", help="实时盯盘, 只打印新消息")
    common(w); filters(w)
    w.add_argument("--interval", type=int, default=60, help="刷新间隔秒数 (最小 20)")
    w.add_argument("--lookback", type=int, default=30, help="启动时回看几分钟")
    w.set_defaults(fn=cmd_watch)

    s = sub.add_parser("sources", help="列出新闻源 / 体检")
    common(s)
    s.add_argument("--check", action="store_true", help="逐个联网测试")
    s.set_defaults(fn=cmd_sources)

    args = p.parse_args(argv)
    if getattr(args, "interval", 60) < 20:
        p.error("--interval 最小 20 秒, 别把人家接口刷挂了")
    try:
        return args.fn(args)
    except ValueError as e:   # 源名/主题名写错
        p.error(str(e))
