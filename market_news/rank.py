"""
打标 + 去重 + 评分  ·  rank.py
  tag     关键词 → 主题 (一条可多个主题, 第一个是主主题, 简报按它分组)
  cluster 多家报同一件事 → 合并成一条, 记下还有谁在报 (几家同报本身就是热度信号)
  score   源站标重要 + 高冲击关键词 + 多源同报 → 重要度 → 星级
全是规则, 不调模型 —— 目的是把几百条压成能读的简报, 真正的判断留给人和 Claude。
"""
import re

# (key, 名称, 英文关键词[整词匹配], 中文关键词[子串匹配])  顺序 = 主主题优先级
THEMES = [
    ("macro", "宏观·央行",
     r"fed|fomc|powell|federal reserve|rate cuts?|rate hikes?|interest rates?|cpi|pce|ppi|"
     r"inflation|deflation|payrolls|nonfarm|jobs report|jobless|unemployment|gdp|pmi|ism|"
     r"recession|stagflation|ecb|boj|boe|pboc|central banks?|treasury yields?|treasuries|"
     r"bond yields?|yield curve|retail sales|consumer confidence|debt ceiling|lagarde",
     "美联储|鲍威尔|降息|加息|利率|通胀|通缩|CPI|PCE|PPI|非农|失业率|就业|GDP|PMI|央行|人民银行|"
     "逆回购|MLF|LPR|降准|国债|美债|收益率|衰退|滞胀|财政部|议息|褐皮书|点阵图|零售销售|社融|M2|欧元区|"
     "工资|薪资|消费者信心|ADP|初请"),
    ("geo", "地缘·政策",
     r"tariffs?|sanctions?|war|missiles?|airstrikes?|ceasefire|iran|israel|gaza|russia|ukraine|"
     r"taiwan|north korea|trade war|trade deal|export controls?|geopolitical|military|nato|"
     r"houthis?|hormuz|shutdown|election|white house|trump|congress|pentagon",
     "关税|制裁|战争|导弹|空袭|停火|伊朗|以色列|加沙|俄罗斯|乌克兰|台海|朝鲜|贸易战|贸易协议|"
     "出口管制|地缘|军事|北约|胡塞|霍尔木兹|停摆|大选|白宫|特朗普|国会|五角大楼|袭击"),
    ("crypto", "加密货币",
     r"bitcoin|btc|ethereum|eth|ether|crypto|cryptocurrenc(?:y|ies)|stablecoins?|solana|xrp|"
     r"binance|coinbase|defi|altcoins?|blockchain|memecoins?",
     "比特币|以太坊|加密|稳定币|币安|区块链|数字货币|虚拟货币|山寨币|USDT"),
    ("commodity", "大宗商品",
     r"gold|silver|oil|crude|brent|wti|opec|copper|natural gas|lng|iron ore|commodit(?:y|ies)|"
     r"platinum|palladium|wheat|corn|soybeans?|lithium|uranium|bullion",
     "黄金|白银|原油|油价|布伦特|WTI|欧佩克|OPEC|铜价|沪铜|伦铜|天然气|铁矿石|大宗商品|金价|银价|"
     "贵金属|螺纹钢|碳酸锂|现货金|沪金|沪银|期金|期银|主力合约|NYMEX|COMEX|LME|取暖油|燃料油|焦煤"),
    ("fx", "外汇",
     r"(?<!-)dollar|dxy|greenback|yen|euro|sterling|yuan|renminbi|forex|currenc(?:y|ies)|"
     r"[a-z]{3}/[a-z]{3}",
     "兑[美日欧澳加]元|[美日欧澳加]元兑|兑英镑|英镑兑|美元指数|美指|汇率|外汇|人民币中间价|"
     "离岸人民币|在岸人民币|升值|贬值"),
    ("tech", "AI·科技",
     r"ai|artificial intelligence|chips?|semiconductors?|nvidia|openai|tsmc|amd|intel|"
     r"data cent(?:er|re)s?|gpus?|anthropic|quantum|sk hynix|samsung|micron|broadcom|asml",
     "人工智能|AI|芯片|半导体|英伟达|台积电|算力|大模型|数据中心|光刻|存储|机器人|量子|OpenAI|"
     "海力士|三星|黄仁勋|甲骨文|Anthropic"),
    ("china", "中国市场",
     r"china|chinese|hong kong|hang seng|shanghai|shenzhen|csi 300|beijing|a-shares|alibaba|"
     r"tencent|byd",
     "A股|沪指|上证|深成指|深证|创业板|科创板|北交所|港股|恒指|恒生|北向资金|南向资金|证监会|沪深|"
     "两市|涨停|跌停|国常会|国务院|发改委|商务部|政治局|上交所|深交所|港交所|中概股|A50|人民币|"
     "腾讯|阿里巴巴|美团|小米|比亚迪|茅台|宁德时代|华为"),
    ("stocks", "美股·海外股市",
     r"s&p(?: 500)?|nasdaq|dow|wall street|russell 2000|stocks?|equities|shares|nyse|apple|"
     r"microsoft|amazon|alphabet|google|meta|tesla|nikkei|stoxx|dax|ftse",
     "美股|纳指|标普|道指|纳斯达克|道琼斯|华尔街|罗素2000|苹果|微软|亚马逊|谷歌|特斯拉|Meta|纽交所|"
     "三大股指|欧股|日经|日股|韩股|DAX|股指|股市"),
    ("company", "公司·财报",
     r"earnings|revenue|guidance|profit|ipo|merger|acquisition|acquires?|buyback|dividend|"
     r"layoffs|bankruptcy|10-q|10-k|quarterly results|ceo",
     "财报|营收|净利润|业绩|回购|并购|收购|IPO|上市|分红|裁员|破产|减持|增持|季报|年报|中标|定增|重组|"
     "目标价|评级|融资|估值|股权"),
]
OTHER = ("other", "其他")
THEME_NAMES = {k: name for k, name, _, _ in THEMES} | dict([OTHER])

# 高冲击词: 命中一个加 1 分, 封顶 2
_HOT_EN = (r"breaking|urgent|emergency|crash(?:es|ed)?|plunges?d?|plummets?|tumbles?d?|surges?d?|"
           r"soars?|record high|all-time high|record low|sell-?off|rout|circuit breaker|defaults?|"
           r"bankruptcy|downgrades?d?|rate cut|rate hike|rate decision|fomc|nonfarm|payrolls|cpi|"
           r"tariffs?|sanctions?|shot down|shoot-down|attacks?|invasion|halts?|halted|probes?|"
           r"resigns?|intervention|unexpectedly|surprise|slump|slides?|jumps?|spikes?")
_HOT_ZH = ("突发|紧急|重磅|暴跌|暴涨|大跌|大涨|跳水|飙升|熔断|崩盘|历史新高|历史新低|创纪录|跌破|突破|"
           "违约|破产|下调评级|上调评级|降息|加息|利率决议|议息|非农|CPI|关税|制裁|击落|袭击|开战|"
           "停牌|立案调查|启动调查|辞职|干预|意外|超预期|不及预期|新高|新低")


def _ascii_bounded(word: str) -> str:
    """中文词表里的 AI / CPI 这类英文缩写, 前后不能再连字母, 否则 "AIG" 也会命中。"""
    return rf"(?<![A-Za-z]){word}(?![A-Za-z])" if word.isascii() and word.isalnum() else word


def _compile(en: str, zh: str):
    zh = "|".join(_ascii_bounded(w) for w in zh.split("|"))
    return re.compile(rf"\b(?:{en})\b|{zh}", re.I)


_THEME_RE = [(key, _compile(en, zh)) for key, _, en, zh in THEMES]
_HOT_RE = _compile(_HOT_EN, _HOT_ZH)


# ── 打标 ──────────────────────────────────────────────────────────────
def tag(item):
    text = f"{item.title} {item.summary}"
    matched = [key for key, rx in _THEME_RE if rx.search(text)]
    item.tags = list(dict.fromkeys([*item.tags, *matched])) or [OTHER[0]]
    return item


# ── 去重合并 ──────────────────────────────────────────────────────────
_NON_WORD = re.compile(r"[\W_]+")
_NUM = re.compile(r"\d+(?:\.\d+)?")
_DIGITS = re.compile(r"\d+")
_EN_STOP = frozenset("the and for with from that this are was has have its his her their will "
                     "after over into amid says said new not but you can more than who what why "
                     "how about could would".split())
WINDOW_SECONDS = 3 * 3600   # 只把 3 小时内的相似条目当成同一件事
SAME, SERIES = 1, 2


def _grams(s: str) -> frozenset:
    return frozenset(s[i:i + 2] for i in range(len(s) - 1))


def _signature(item) -> tuple:
    """(语言, 指纹, 数字集合, 抹掉数字后的指纹)。中文用标题前 50 字的二字组, 英文用实词集合。"""
    title = item.title.lower()
    nums = frozenset(_NUM.findall(title))
    if item.lang == "zh":
        s = _NON_WORD.sub("", title)[:50]
        return item.lang, _grams(s), nums, _grams(_DIGITS.sub("#", s))
    words = frozenset(w for w in _NON_WORD.sub(" ", title).split()
                      if len(w) > 2 and w not in _EN_STOP)
    return item.lang, words, nums, None


def _relation(a: tuple, b: tuple) -> int:
    """0 无关 / SAME 同一件事 / SERIES 同一类行情播报, 只是数字变了 ("金价突破3770" → "突破3780")。"""
    if a[0] != b[0]:
        return 0
    ga, gb = a[1], b[1]
    small = min(len(ga), len(gb))
    if small < 4:
        return 0
    # 两边都有数字且互不包含 → 不是同一件事 ("CPI年率3.2%" vs "核心CPI年率3.0%")
    if a[2] and b[2] and not (a[2] <= b[2] or b[2] <= a[2]):
        ma, mb = a[3], b[3]
        if ma and mb and len(ma & mb) / len(ma | mb) >= 0.9:
            return SERIES
        return 0
    inter = len(ga & gb)
    if inter / small >= 0.75 or inter / (len(ga) + len(gb) - inter) >= 0.5:
        return SAME
    # 两家译法不同但数字全对得上 ("上升21.27个基点，报384.87") → 文字相似度要求放低
    return SAME if len(a[2] & b[2]) >= 2 and inter / small >= 0.4 else 0


def is_duplicate(a, b) -> bool:
    return (abs((a.published - b.published).total_seconds()) <= WINDOW_SECONDS
            and _relation(_signature(a), _signature(b)) == SAME)


def cluster(items) -> list:
    """相似条目合并成一条, 其余的源名记进 also。
    同一件事: 留源站标重要的, 其次最早的; 行情连报: 留最新的 (只关心价格走到哪了)。"""
    clusters = []   # [最新成员时间戳, [(sig, item), ...], 是否行情连报]
    for it in sorted(items, key=lambda i: i.published):
        sig, ts = _signature(it), it.published.timestamp()
        for c in reversed(clusters):
            if ts - c[0] > WINDOW_SECONDS:
                continue
            rel = max(_relation(sig, s) for s, _ in c[1])
            if rel:
                c[0], c[2] = ts, c[2] or rel == SERIES
                c[1].append((sig, it))
                break
        else:
            clusters.append([ts, [(sig, it)], False])
    out = []
    for _, members, series in clusters:
        group = [m for _, m in members]
        if series:
            rep = max(group, key=lambda i: i.published)
        else:
            rep = min(group, key=lambda i: (not i.flagged, i.published))
        rep.flagged = any(m.flagged for m in group)
        rep.also = list(dict.fromkeys(m.source_name for m in group
                                      if m.source_name != rep.source_name))
        rep.tags = list(dict.fromkeys(t for m in [rep, *group] for t in m.tags))
        rep.symbols = list(dict.fromkeys(s for m in [rep, *group] for s in m.symbols))
        if len(rep.tags) > 1 and OTHER[0] in rep.tags:
            rep.tags.remove(OTHER[0])
        out.append(rep)
    return out


# ── 评分 ──────────────────────────────────────────────────────────────
def score(item):
    """源站编辑标重要 +2, 每多一家同报 +1 (封顶 3), 每个高冲击词 +1 (封顶 2)。"""
    hot = len({m.lower() for m in _HOT_RE.findall(f"{item.title} {item.summary}")})
    item.score = 2 * item.flagged + min(len(item.also), 3) + min(hot, 2)
    return item


def stars(item) -> int:
    return 3 if item.score >= 5 else 2 if item.score >= 3 else 1 if item.score >= 1 else 0


def rank_items(items) -> list:
    """打标 → 合并 → 评分 → 按时间倒序。"""
    merged = cluster([tag(i) for i in items])
    return sorted((score(i) for i in merged), key=lambda i: i.published, reverse=True)
