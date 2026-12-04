# C组 自动报单系统

报单群消息 → 机器人抓取 → Claude 解析 → **审核后台人工确认** → 落库 + 看板。
另接财务群抓 收款/预支/支出。

## 模块状态 (全部完成)

| 模块 | 状态 |
|------|------|
| `core/settlement.py` 账务引擎 | ✅ 5例验证·闭环0·全归艺人模式 |
| `db/models.py` 数据库(12表) | ✅ |
| `db/migrate.py` 字典+历史导入 | ✅ 351单·5月精确对平旧库 |
| `web/app.py` 审核后台 | ✅ 看板/导入/审核队列/登录 |
| `parser/parse.py` 解析引擎 | ✅ Claude API·规则+字典 |
| `bot/main.py` Telegram机器人 | ✅ 报单群+财务群 |

## 部署 (Railway)

1. 代码传 GitHub 私库
2. Railway → Deploy from GitHub repo
3. + New → Database → PostgreSQL (自动注入 DATABASE_URL)
4. web 服务 Variables 设引用 `DATABASE_URL=${{Postgres.DATABASE_URL}}`
5. 两个进程 = 两个服务(同一个库):
   - **web** = 审核后台 (Procfile web)
   - **worker** = 机器人 (Procfile worker)
6. 环境变量(见 .env.example): `ADMIN_PASSWORD` `TELEGRAM_BOT_TOKEN` `ANTHROPIC_API_KEY` `REPORT_GROUP_ID` `FINANCE_GROUP_ID` `ADMIN_USER_IDS`

## 上线后

1. 开 web 网址 → 登录(admin + 密码) → 「导入数据」上传旧主文件 → 351单+字典灌上库
2. @BotFather 建机器人拿 token；机器人加进两个群、关隐私模式或设群管理员
3. 每个艺人对机器人点一次 /start (否则收不到私发月报)
4. 报单群发报单 → 机器人解析进审核队列 → 后台确认入库

## 日常

机器人自动抓单解析 → 你在审核后台 改/确认 → 入库 → 看板看账。

---

# 市场新闻聚合 `market_news`

和报单系统互不依赖的独立模块：多源实时财经新闻 → 去重合并 → 主题打标 + 重要度 → 一页简报。
只用标准库，不需要任何 API key，不动现有部署。

```bash
python -m market_news digest --hours 6               # 抓最近 6 小时, 出 Markdown 简报
python -m market_news digest --hours 12 --theme macro,crypto --min-stars 2
python -m market_news digest --hours 24 --json --out news.json
python -m market_news watch --min-stars 1            # 实时盯盘, 只打印新消息 (Ctrl+C 退出)
python -m market_news sources --check                # 24 个新闻源逐个体检
python -m unittest discover -s tests                 # 单元测试 (不联网)
```

| 类别 | 新闻源 |
|------|--------|
| `flash` 国内 7x24 快讯 | 新浪财经、东方财富、金十数据、华尔街见闻、格隆汇 |
| `media` 英文媒体 | Reuters / Bloomberg / CNBC (经 Google News)、WSJ、FT、MarketWatch、investingLive、Investing.com、Seeking Alpha、BBC、NYT、SCMP、OilPrice |
| `crypto` 加密 | Cointelegraph、The Block、Decrypt |
| `official` 官方 | 美联储、欧洲央行 |

- **主题**: `macro` 宏观·央行 / `geo` 地缘·政策 / `crypto` / `commodity` 大宗 / `fx` 外汇 / `tech` AI·科技 / `china` 中国市场 / `stocks` 美股·海外 / `company` 公司·财报 / `other`
- **星级**: 源站编辑标重要 +2，每多一家媒体同报 +1 (封顶 3)，每个高冲击词 +1 (封顶 2)；≥5 分 ★★★，≥3 分 ★★，≥1 分 ★。全是规则、不调模型 —— 只负责把上千条压成能读的一页，判断留给人。
- **去重**: 3 小时内多家报同一件事合并成一条 (`+N家`)；"金价突破 3770 → 3780" 这类行情连报只留最新一条。
- **存档**: 原始条目存 `data/market_news.db` (SQLite，环境变量 `MARKET_NEWS_DB` 可改)，所以能回看 RSS 已经滚掉的旧新闻；`--no-fetch` 只读本地。
- **时区**: 展示时间默认 UTC+8，`MARKET_NEWS_TZ` 可改。
- **加源**: `market_news/sources.py` 的 `SOURCES` 加一行，RSS/Atom 直接用。国内快讯走的是各网站前端的非官方接口，改版会失效，挂了用 `sources --check` 能看出来。
