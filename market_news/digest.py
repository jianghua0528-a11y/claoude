"""
简报渲染  ·  digest.py
把 rank 之后的条目排成一页 Markdown: 先 "重点", 再按主题分组。
人能扫读, 也方便整段贴给 Claude 一起分析。
"""
import os
from datetime import timedelta, timezone

from .rank import OTHER, THEME_NAMES, THEMES, stars

try:
    from zoneinfo import ZoneInfo
except ImportError:   # pragma: no cover
    ZoneInfo = None


def display_tz():
    """展示用时区: 环境变量 MARKET_NEWS_TZ, 默认 Asia/Kuala_Lumpur (UTC+8, 同北京时间)。"""
    name = os.getenv("MARKET_NEWS_TZ", "Asia/Kuala_Lumpur")
    try:
        return ZoneInfo(name)
    except Exception:   # 精简镜像可能没装 tzdata
        return timezone(timedelta(hours=8))


def _offset_label(dt) -> str:
    hours = dt.utcoffset().total_seconds() / 3600
    return f"UTC{hours:+g}"


def _cut(text: str, n: int) -> str:
    return text if len(text) <= n else text[:n].rstrip() + "…"


def format_line(item, now, tz, summary_len: int = 120, links: bool = False,
                show_theme: bool = True) -> str:
    local = item.published.astimezone(tz)
    when = local.strftime("%H:%M" if local.date() == now.astimezone(tz).date() else "%m-%d %H:%M")
    parts = [when]
    if stars(item):
        parts.append("★" * stars(item))
    if show_theme:
        parts.append("[" + "/".join(THEME_NAMES.get(t, t).split("·")[0] for t in item.tags[:3]) + "]")
    parts.append(item.title)
    line = " ".join(parts)
    if item.summary and summary_len > 0:
        line += " — " + _cut(item.summary, summary_len)
    src = item.source_name + (f" +{len(item.also)}家: {'/'.join(item.also[:4])}" if item.also else "")
    line += f" 〔{src}〕"
    if item.symbols:
        line += " #" + " #".join(item.symbols[:5])
    if links and item.url:
        line += f" <{item.url}>"
    return line


def render_markdown(items, reports, hours: float, now, raw_count: int = 0, top_limit: int = 40,
                    theme_limit: int = 15, summary_len: int = 120, links: bool = False) -> str:
    """items: rank_items() 的输出 (已按时间倒序)。reports: fetch_all 的 FetchReport 列表 (可为空)。"""
    tz = display_tz()
    local_now = now.astimezone(tz)
    out = [f"# 市场新闻简报 · {local_now:%Y-%m-%d %H:%M} {_offset_label(local_now)} · 近 {hours:g} 小时", ""]

    if reports:
        ok = [r for r in reports if not r.error]
        out.append(f"- 新闻源 {len(ok)}/{len(reports)} 可用; 抓到 {sum(r.count for r in ok)} 条")
        failed = [f"{r.name} ({r.error})" for r in reports if r.error]
        if failed:
            out.append("- 抓取失败: " + "; ".join(failed))
    top = sorted((i for i in items if stars(i) >= 2), key=lambda i: (i.score, i.published),
                 reverse=True)[:top_limit]
    top.sort(key=lambda i: i.published, reverse=True)
    out.append(f"- 时间窗内 {raw_count or len(items)} 条 → 合并去重后 {len(items)} 条, 其中重点 {len(top)} 条")

    by_theme = {}
    for it in items:
        by_theme.setdefault(it.tags[0] if it.tags else OTHER[0], []).append(it)
    order = [k for k, *_ in THEMES] + [OTHER[0]]
    out.append("- 主题分布: " + " | ".join(
        f"{THEME_NAMES[k]} {len(by_theme[k])}" for k in order if k in by_theme))
    out.append("- 图例: ★★★/★★/★ = 重要度 (源站标重要 + 高冲击词 + 多家同报); +N家 = 还有几家媒体在报同一件事")

    if top:
        out += ["", "## 重点 (★★ 及以上, 新的在前)", ""]
        out += ["- " + format_line(i, now, tz, max(summary_len, 160), links) for i in top]

    shown = {id(i) for i in top}
    for key in order:
        rest = [i for i in by_theme.get(key, []) if id(i) not in shown]
        if not rest:
            continue
        rest.sort(key=lambda i: (stars(i), i.published), reverse=True)
        out += ["", f"## {THEME_NAMES[key]} ({len(rest)} 条)", ""]
        out += ["- " + format_line(i, now, tz, summary_len, links, show_theme=False)
                for i in rest[:theme_limit]]
        if len(rest) > theme_limit:
            out.append(f"- … 另有 {len(rest) - theme_limit} 条未显示 (--theme {key} --theme-limit 0 看全部)")
    return "\n".join(out) + "\n"
