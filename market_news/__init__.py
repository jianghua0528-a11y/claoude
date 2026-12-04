"""
市场新闻聚合  ·  market_news
多源实时财经快讯/新闻 → 统一结构 → 去重合并 → 主题打标 + 重要度评分 → 简报。
只用标准库, 不依赖 cgroup, 不需要任何 API key。

    python -m market_news digest --hours 6      # 抓取 + 出简报
    python -m market_news watch                 # 实时盯盘, 只打印新消息
    python -m market_news sources --check       # 各新闻源体检
"""
from .models import NewsItem
from .sources import SOURCES, Source
from .fetch import fetch_all
from .rank import rank_items
from .digest import render_markdown

__all__ = ["NewsItem", "Source", "SOURCES", "fetch_all", "rank_items", "render_markdown"]
