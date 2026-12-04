"""
新闻源登记表  ·  sources.py
全部是免 key 的公开接口。加源: 往 SOURCES 里加一行; RSS/Atom 一律用 parser="rss"。
注意: 国内快讯(flash)走的是各家网站前端在用的非官方接口, 对方改版可能失效 ——
     用 `python -m market_news sources --check` 体检, 哪个挂了就注释掉或换地址。
"""
from dataclasses import dataclass

_GNEWS = ("https://news.google.com/rss/search?q=site:{site}+"
          "(markets+OR+economy+OR+stocks+OR+fed)+when:1d&hl=en-US&gl=US&ceid=US:en")


@dataclass(frozen=True)
class Source:
    key: str
    name: str
    lang: str            # zh / en
    tier: str            # flash 7x24快讯 / media 媒体 / crypto / official 官方
    url: str
    parser: str = "rss"  # rss / sina / eastmoney / jin10 / wallstreetcn / gelonghui
    hint: tuple = ()     # 该源所有条目默认带的主题, 如加密媒体 → ("crypto",)
    headers: tuple = ()  # 额外请求头 ((k, v), ...)


SOURCES = [
    # ── 国内 7x24 快讯: 最接近"实时", 支持往回翻页 ──
    Source("sina", "新浪财经7x24", "zh", "flash",
           "https://zhibo.sina.com.cn/api/zhibo/feed?page={page}&page_size=100"
           "&zhibo_id=152&tag_id=0&dire=f&dpc=1&type=0", "sina"),
    Source("eastmoney", "东方财富7x24", "zh", "flash",
           "https://np-weblist.eastmoney.com/comm/web/getFastNewsList?client=web&biz=web_724"
           "&fastColumn=102&sortEnd={cursor}&pageSize=100&req_trace=1", "eastmoney"),
    Source("jin10", "金十数据", "zh", "flash",
           "https://flash-api.jin10.com/get_flash_list?channel=-8200&vip=1", "jin10",
           headers=(("x-app-id", "bVBF4FyRTn5NJF5n"), ("x-version", "1.0.0"))),
    Source("wallstreetcn", "华尔街见闻", "zh", "flash",
           "https://api-one-wscn.awtmt.com/apiv1/content/lives?channel=global-channel"
           "&client=pc&limit=100", "wallstreetcn"),
    Source("gelonghui", "格隆汇", "zh", "flash",
           "https://www.gelonghui.com/api/live-channels/all/lives/v4?category=all&limit=15",
           "gelonghui"),

    # ── 英文媒体 ──
    Source("reuters", "Reuters", "en", "media", _GNEWS.format(site="reuters.com")),
    Source("bloomberg", "Bloomberg", "en", "media", _GNEWS.format(site="bloomberg.com")),
    Source("cnbc", "CNBC", "en", "media", _GNEWS.format(site="cnbc.com")),
    Source("wsj", "WSJ Markets", "en", "media",
           "https://feeds.content.dowjones.io/public/rss/RSSMarketsMain"),
    Source("ft", "Financial Times", "en", "media", "https://www.ft.com/markets?format=rss"),
    Source("mw_breaking", "MarketWatch 快讯", "en", "media",
           "https://feeds.content.dowjones.io/public/rss/mw_bulletins"),
    Source("marketwatch", "MarketWatch", "en", "media",
           "https://feeds.content.dowjones.io/public/rss/mw_topstories"),
    Source("investinglive", "investingLive", "en", "media", "https://investinglive.com/feed/news"),
    Source("investing", "Investing.com", "en", "media", "https://www.investing.com/rss/news.rss"),
    Source("seekingalpha", "Seeking Alpha", "en", "media",
           "https://seekingalpha.com/market_currents.xml"),
    Source("bbc", "BBC Business", "en", "media", "https://feeds.bbci.co.uk/news/business/rss.xml"),
    Source("nyt", "NYT Business", "en", "media",
           "https://rss.nytimes.com/services/xml/rss/nyt/Business.xml"),
    Source("scmp", "SCMP Business", "en", "media", "https://www.scmp.com/rss/92/feed",
           hint=("china",)),
    Source("oilprice", "OilPrice", "en", "media", "https://oilprice.com/rss/main",
           hint=("commodity",)),

    # ── 加密 ──
    Source("cointelegraph", "Cointelegraph", "en", "crypto", "https://cointelegraph.com/rss",
           hint=("crypto",)),
    Source("theblock", "The Block", "en", "crypto", "https://www.theblock.co/rss.xml",
           hint=("crypto",)),
    Source("decrypt", "Decrypt", "en", "crypto", "https://decrypt.co/feed", hint=("crypto",)),

    # ── 官方 ──
    Source("fed", "美联储", "en", "official",
           "https://www.federalreserve.gov/feeds/press_all.xml", hint=("macro",)),
    Source("ecb", "欧洲央行", "en", "official", "https://www.ecb.europa.eu/rss/press.html",
           hint=("macro",)),
]

BY_KEY = {s.key: s for s in SOURCES}


def select(spec: str = "") -> list:
    """按逗号分隔的 key 或 tier 选源; 空 = 全部。例: "flash,reuters,fed"。"""
    wanted = {x.strip() for x in spec.split(",") if x.strip()}
    if not wanted:
        return list(SOURCES)
    unknown = wanted - set(BY_KEY) - {s.tier for s in SOURCES}
    if unknown:
        raise ValueError(f"未知新闻源: {', '.join(sorted(unknown))}")
    return [s for s in SOURCES if s.key in wanted or s.tier in wanted]
