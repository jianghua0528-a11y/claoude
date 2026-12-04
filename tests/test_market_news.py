"""
market_news 单元测试 (不联网)。
    python -m unittest discover -s tests -v
"""
import io
import json
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from unittest import mock

from market_news import cli, fetch, rank
from market_news.digest import render_markdown
from market_news.models import UTC, NewsItem, from_cst, split_headline
from market_news.sources import BY_KEY, SOURCES, select
from market_news.store import Store

T0 = datetime(2026, 12, 4, 13, 30, tzinfo=UTC)


def item(title, source="sina", minutes=0, lang="zh", summary="", flagged=False, tags=None):
    return NewsItem(source, BY_KEY[source].name, lang, title, summary, f"https://x/{title}",
                    T0 + timedelta(minutes=minutes), flagged=flagged, tags=list(tags or []),
                    uid=f"{source}-{title}")


RSS = b"""<?xml version="1.0"?>
<rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/"><channel>
<item><title>Stocks slide as jobs data miss &amp; yields fall - Reuters</title>
  <link>https://example.com/a</link><guid>g1</guid>
  <pubDate>Fri, 04 Dec 2026 21:28:00 GMT</pubDate>
  <description>&lt;a href="x"&gt;Stocks slide&lt;/a&gt; Reuters</description>
  <source url="https://reuters.com">Reuters</source></item>
<item><title>No timezone date</title><link>https://example.com/b</link>
  <pubDate>2026-12-04 23:24:17</pubDate>
  <description>&lt;p&gt;Body &lt;b&gt;text&lt;/b&gt;&lt;/p&gt;</description></item>
<item><title>Undated item is dropped</title><link>https://example.com/c</link></item>
</channel></rss>"""

ATOM = b"""<feed xmlns="http://www.w3.org/2005/Atom">
<entry><title>Fed statement</title><id>tag:fed,1</id>
  <link rel="self" href="https://example.com/self"/>
  <link rel="alternate" href="https://example.com/fed"/>
  <updated>2026-12-04T19:00:00Z</updated><summary>Rates unchanged</summary></entry></feed>"""


class ParsingTest(unittest.TestCase):
    def test_split_headline(self):
        self.assertEqual(split_headline("【比特币跌破43000美元】日内跌超16%。"),
                         ("比特币跌破43000美元", "日内跌超16%。"))
        self.assertEqual(split_headline("正文", "显式标题"), ("显式标题", "正文"))
        title, body = split_headline("特朗普：我们必须降低利率。美联储的思维方式是错误的。")
        self.assertEqual(title, "特朗普：我们必须降低利率")
        self.assertIn("思维方式", body)
        self.assertEqual(split_headline("<p>短讯</p>"), ("短讯", ""))

    def test_dates_normalised_to_utc(self):
        self.assertEqual(from_cst("2026-12-05 07:32:18"), datetime(2026, 12, 4, 23, 32, 18, tzinfo=UTC))
        self.assertEqual(fetch.parse_date("Fri, 04 Dec 2026 14:00:00 +0100"),
                         datetime(2026, 12, 4, 13, 0, tzinfo=UTC))
        self.assertEqual(fetch.parse_date("2026-12-04T23:24:17Z"),
                         datetime(2026, 12, 4, 23, 24, 17, tzinfo=UTC))
        self.assertIsNone(fetch.parse_date("not a date"))
        self.assertIsNone(fetch.parse_date(""))

    def test_rss(self):
        items = fetch.parse_feed(RSS, BY_KEY["reuters"])
        self.assertEqual([i.title for i in items],
                         ["Stocks slide as jobs data miss & yields fall", "No timezone date"])
        self.assertEqual(items[0].summary, "")            # Google News 的链接列表不要
        self.assertEqual(items[1].summary, "Body text")   # HTML 去掉
        self.assertEqual(items[1].published, datetime(2026, 12, 4, 23, 24, 17, tzinfo=UTC))
        self.assertNotEqual(items[0].uid, items[1].uid)

    def test_atom_uses_alternate_link(self):
        (it,) = fetch.parse_feed(ATOM, BY_KEY["fed"])
        self.assertEqual((it.title, it.url, it.summary),
                         ("Fed statement", "https://example.com/fed", "Rates unchanged"))

    def _adapter(self, key, payload, cursor=None):
        with mock.patch.object(fetch, "http_get", return_value=json.dumps(payload).encode()) as get:
            items, nxt = fetch._PAGERS[BY_KEY[key].parser](BY_KEY[key], cursor, 5)
        return items, nxt, get.call_args[0][0]

    def test_sina(self):
        row = {"id": 1, "rich_text": "【非农负增长】美国11月非农 -0.6万人", "create_time": "2026-12-04 21:30:00",
               "tag": [{"name": "焦点"}], "docurl": "https://sina/1",
               "ext": json.dumps({"stocks": [{"key": "英伟达"}]})}
        items, nxt, url = self._adapter("sina", {"result": {"data": {"feed": {"list": [row]}}}})
        self.assertEqual((items[0].title, items[0].flagged, items[0].symbols, nxt),
                         ("非农负增长", True, ["英伟达"], 2))
        self.assertIn("page=1&", url)

    def test_eastmoney(self):
        row = {"code": "c1", "title": "比特币跌破43000美元", "summary": "【比特币跌破43000美元】日内跌超16%。",
               "showTime": "2026-12-05 07:08:00", "titleColor": 3}
        items, nxt, _ = self._adapter("eastmoney", {"data": {"sortEnd": "99", "fastNewsList": [row]}})
        self.assertEqual((items[0].title, items[0].summary, items[0].flagged, nxt),
                         ("比特币跌破43000美元", "日内跌超16%。", True, "99"))

    def test_jin10_text_data_release_and_locked(self):
        rows = [
            {"id": "a", "type": 0, "important": 1, "time": "2026-12-04 21:31:19",
             "data": {"content": "美元指数<b>短线跳水</b>40余点。", "title": ""}},
            {"id": "b", "type": 1, "important": 0, "time": "2026-12-04 21:30:03",
             "data": {"country": "美国", "time_period": "11月", "name": "失业率", "actual": 4, "unit": "%",
                      "consensus": "4.10", "previous": "4.10", "star": 3}},
            {"id": "c", "type": 0, "important": 0, "time": "2026-12-04 21:29:00",
             "data": {"content": "", "lock": True, "vip_title": "VIP专享"}},
        ]
        items, nxt, url = self._adapter("jin10", {"data": rows}, cursor="2026-12-04 21:32:00")
        self.assertEqual([i.title for i in items],
                         ["美元指数 短线跳水 40余点", "美国11月失业率: 实际 4% · 预期 4.10 · 前值 4.10"])
        self.assertEqual([i.flagged for i in items], [True, True])
        self.assertEqual(items[1].tags, ["macro"])
        self.assertEqual(nxt, "2026-12-04 21:29:00")
        self.assertIn("max_time=2026-12-04+21%3A32%3A00", url)

    def test_wallstreetcn_and_gelonghui(self):
        ws = {"data": {"next_cursor": "123", "items": [
            {"id": 9, "title": "", "content_text": "F-16战机在伊朗附近坠毁。飞行员获救。",
             "display_time": 1796400000, "score": 2, "uri": "https://ws/9"}]}}
        items, nxt, _ = self._adapter("wallstreetcn", ws)
        self.assertEqual((items[0].title, items[0].flagged, nxt), ("F-16战机在伊朗附近坠毁", True, "123"))
        glh = {"result": [{"id": 3, "title": "", "content": "格隆汇12月5日｜英伟达推迟提交10-Q报告。",
                           "contentPrefix": "格隆汇12月5日｜", "createTimestamp": 1796400000,
                           "route": "https://glh/3", "relatedStocks": [{"name": "英伟达"}]}]}
        items, nxt, _ = self._adapter("gelonghui", glh)
        self.assertEqual((items[0].title, items[0].symbols, nxt), ("英伟达推迟提交10-Q报告", ["英伟达"], None))


class FetchTest(unittest.TestCase):
    def test_pages_back_until_since_then_filters(self):
        src = BY_KEY["sina"]
        pages = {None: ([item("新1", minutes=0), item("新2", minutes=-30)], 2),
                 2: ([item("边界内", minutes=-50), item("太旧", minutes=-120)], 3),
                 3: ([item("不该抓到这页", minutes=-200)], 4)}
        calls = []

        def pager(_src, cursor, _timeout):
            calls.append(cursor)
            return pages[cursor]

        with mock.patch.dict(fetch._PAGERS, {"sina": pager}):
            got = fetch.fetch_source(src, since=T0 - timedelta(minutes=60))
            self.assertEqual([i.title for i in got], ["新1", "新2", "边界内"])
            self.assertEqual(calls, [None, 2])
            calls.clear()
            fetch.fetch_source(src)                      # 不给 since 只抓一页
            self.assertEqual(calls, [None])

    def test_source_hint_becomes_first_tag(self):
        with mock.patch.object(fetch, "http_get", return_value=ATOM):
            (it,) = fetch.fetch_source(BY_KEY["fed"])
        self.assertEqual(it.tags, ["macro"])

    def test_one_broken_source_does_not_sink_the_rest(self):
        def fake(url, headers=(), timeout=20, retries=1):
            if "federalreserve" in url:
                raise TimeoutError("timed out")
            return ATOM

        with mock.patch.object(fetch, "http_get", side_effect=fake):
            items, reports = fetch.fetch_all([BY_KEY["fed"], BY_KEY["ecb"]])
        self.assertEqual([i.source for i in items], ["ecb"])
        self.assertEqual({r.key: bool(r.error) for r in reports}, {"fed": True, "ecb": False})

    def test_select(self):
        self.assertEqual(select(""), SOURCES)
        self.assertEqual({s.tier for s in select("flash")}, {"flash"})
        self.assertEqual([s.key for s in select("fed, jin10")], ["jin10", "fed"])
        with self.assertRaises(ValueError):
            select("nope")
        self.assertEqual(len({s.key for s in SOURCES}), len(SOURCES))


class RankTest(unittest.TestCase):
    def test_tagging(self):
        cases = {
            "美联储下周加息25个基点的概率升至94.9%": "macro",
            "比特币跌破43000美元": "crypto",
            "现货黄金突破3780美元/盎司": "commodity",
            "F-16战机在伊朗附近坠毁": "geo",
            "英伟达股价收盘下跌7.8%": "tech",
            "沪指收涨0.5% 两市成交额破万亿": "china",
            "Dollar slides after payrolls miss": "macro",
            "Bitcoin ETF sees record outflows": "crypto",
            "复联5预售票房破5000万": "other",
        }
        for title, want in cases.items():
            lang = "zh" if any(ord(c) > 0x2E80 for c in title) else "en"
            self.assertEqual(rank.tag(item(title, lang=lang)).tags[0], want, title)
        # 金额里的"美元"、"billion-dollar" 不算外汇; 英文缩写不误伤更长的词
        self.assertNotIn("fx", rank.tag(item("Covenant以40亿美元估值完成融资")).tags)
        self.assertNotIn("fx", rank.tag(item("A billion-dollar chip deal", lang="en")).tags)
        self.assertNotIn("tech", rank.tag(item("AIG发布季度业绩")).tags)
        self.assertEqual(rank.tag(item("比特币ETF获批", tags=["macro"])).tags[:2], ["macro", "crypto"])

    def test_same_story_across_sources_merges(self):
        got = rank.rank_items([
            item("特朗普：美联储必须降低利率", "sina", 0),
            item("美国总统特朗普表示：美联储必须降低利率", "eastmoney", 2, flagged=True),
            item("特朗普：美联储必须降息", "jin10", 3),
            item("Trump says the Fed must lower rates", "reuters", 3, lang="en"),
        ])
        zh = [i for i in got if i.lang == "zh"]
        self.assertEqual(len(got), 2)
        self.assertEqual(zh[0].source, "eastmoney")       # 留源站标重要的那条
        self.assertEqual(sorted(zh[0].also), ["新浪财经7x24", "金十数据"])
        self.assertEqual((zh[0].score, rank.stars(zh[0])), (4, 2))   # 标重要 2 + 另两家同报 2

    def test_different_wording_same_numbers_merges(self):
        got = rank.rank_items([
            item("据Markit数据，甲骨文5年期信用违约互换扩大至新高，上升21.27个基点，报384.87", "sina"),
            item("Markit数据显示，甲骨文(ORCL.N)5年期信贷违约掉期（CDS）扩大至新高，上涨21.27个基点至384.87", "jin10", 2),
        ])
        self.assertEqual(len(got), 1)

    def test_distinct_data_points_stay_apart(self):
        got = rank.rank_items([
            item("美国11月CPI年率 3.2%，预期3.1%", "sina"),
            item("美国11月核心CPI年率 3.0%，预期3.1%", "sina", 1),
            item("美国11月失业率 4%，预期4.10%", "sina", 1),
        ])
        self.assertEqual(len(got), 3)

    def test_price_tick_series_keeps_latest(self):
        got = rank.rank_items([
            item("现货黄金突破3760美元/盎司，日内涨0.76%", "sina", 0),
            item("现货黄金突破3760美元/盎司，日内涨0.76%", "jin10", 0),
            item("现货黄金突破3770美元/盎司，日内涨1.00%", "sina", 30),
            item("现货黄金突破3780美元/盎司，日内涨1.32%", "sina", 140),
            item("现货白银突破45美元/盎司，日内涨2.10%", "sina", 141),
        ])
        self.assertEqual([i.title[:10] for i in got], ["现货白银突破45美元", "现货黄金突破3780"])
        self.assertEqual(got[1].also, ["金十数据"])

    def test_merge_window_and_watch_duplicates(self):
        a, b = item("英伟达推迟提交季度10-Q文件", "sina"), item("英伟达推迟提交季度10-Q文件", "jin10", 5)
        late = item("英伟达推迟提交季度10-Q文件", "jin10", 60 * 4)
        self.assertTrue(rank.is_duplicate(a, b))
        self.assertFalse(rank.is_duplicate(a, late))
        self.assertEqual(len(rank.rank_items([a, late])), 2)
        self.assertFalse(rank.is_duplicate(item("现货黄金突破3760美元/盎司"), item("现货黄金突破3770美元/盎司", minutes=5)))

    def test_score_levels(self):
        plain, hot = item("某公司召开年度股东大会"), item("比特币暴跌 跌破43000美元")
        flagged = item("美联储宣布加息25个基点", flagged=True)
        self.assertEqual([rank.stars(rank.score(rank.tag(i))) for i in (plain, hot, flagged)], [0, 1, 2])


class StoreTest(unittest.TestCase):
    def test_roundtrip_and_new_detection(self):
        store = Store(":memory:")
        a = item("甲", "sina", 0, summary="正文", flagged=True, tags=["macro"])
        a.symbols = ["英伟达"]
        b = item("乙", "fed", -90, lang="en")
        self.assertEqual(len(store.save([a, b])), 2)
        self.assertEqual(store.save([a]), [])             # 重复入库不算新
        got = store.load(T0 - timedelta(hours=1))
        self.assertEqual(len(got), 1)
        self.assertEqual((got[0].title, got[0].summary, got[0].flagged, got[0].tags, got[0].symbols,
                          got[0].published), ("甲", "正文", True, ["macro"], ["英伟达"], a.published))
        self.assertEqual([i.title for i in store.load(T0 - timedelta(hours=2), sources=["fed"])], ["乙"])
        self.assertEqual(store.load(T0 - timedelta(hours=2), until=T0 - timedelta(hours=1))[0].title, "乙")


class DigestAndCliTest(unittest.TestCase):
    def setUp(self):
        self.now = T0 + timedelta(minutes=10)
        self.raw = [
            item("美联储宣布加息25个基点", "sina", 0, summary="符合市场预期。", flagged=True),
            item("美联储宣布加息25个基点", "jin10", 1),
            item("比特币跌破43000美元", "eastmoney", -30),
            item("Oil jumps after Hormuz incident", "reuters", -26 * 60, lang="en"),
            item("某地举办民航论坛", "sina", -5),
        ]

    def test_markdown_layout(self):
        reports = [fetch.FetchReport("sina", "新浪财经7x24", 3, 0.1),
                   fetch.FetchReport("ft", "Financial Times", 0, 0.1, "HTTP 403")]
        with mock.patch.dict("os.environ", {"MARKET_NEWS_TZ": "Asia/Kuala_Lumpur"}):
            md = render_markdown(rank.rank_items(self.raw), reports, 48, self.now, raw_count=5)
        self.assertIn("2026-12-04 21:40 UTC+8 · 近 48 小时", md)
        self.assertIn("新闻源 1/2 可用", md)
        self.assertIn("Financial Times (HTTP 403)", md)
        self.assertIn("5 条 → 合并去重后 4 条, 其中重点 1 条", md)
        top = md.split("## 重点")[1].split("##")[0]
        self.assertIn("21:30 ★★ [宏观] 美联储宣布加息25个基点 — 符合市场预期。 〔新浪财经7x24 +1家: 金十数据〕", top)
        self.assertIn("## 加密货币 (1 条)", md)
        self.assertIn("- 12-03 19:30 ★ Oil jumps after Hormuz incident 〔Reuters〕", md)   # 跨天带日期
        self.assertEqual(md.count("美联储宣布加息25个基点"), 1)                              # 重点里出现过就不重复

    def _run(self, *argv):
        buf = io.StringIO()
        fake_now = mock.Mock(wraps=datetime)
        fake_now.now.return_value = self.now
        with mock.patch.object(cli, "fetch_all", return_value=(self.raw, [])), \
                mock.patch.object(cli, "datetime", fake_now), redirect_stdout(buf):
            code = cli.main(["digest", "--db", ":memory:", *argv])
        return code, buf.getvalue()

    def test_cli_digest_filters(self):
        code, out = self._run("--hours", "6")
        self.assertEqual(code, 0)
        self.assertIn("比特币跌破43000美元", out)
        self.assertNotIn("Oil jumps", out)                 # 超出时间窗
        _, out = self._run("--hours", "6", "--theme", "crypto", "--json")
        self.assertEqual([i["title"] for i in json.loads(out)["items"]], ["比特币跌破43000美元"])
        _, out = self._run("--hours", "6", "--min-stars", "2", "--json")
        (only,) = json.loads(out)["items"]
        self.assertEqual((only["title"], only["also"], only["tags"][0]),
                         ("美联储宣布加息25个基点", ["金十数据"], "macro"))
        _, out = self._run("--hours", "48", "--lang", "en", "--json")
        self.assertEqual([i["source"] for i in json.loads(out)["items"]], ["reuters"])

    def test_cli_rejects_unknown_names(self):
        for argv in (["digest", "--theme", "nope"], ["digest", "--sources", "nope"],
                     ["watch", "--interval", "5"]):
            with self.assertRaises(SystemExit), mock.patch("sys.stderr", io.StringIO()):
                cli.main([*argv, "--db", ":memory:"])


if __name__ == "__main__":
    unittest.main()
