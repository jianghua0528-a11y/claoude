#!/usr/bin/env python3
"""把每日快照(data/<日期>/daily_snapshot.csv)算成涨跌幅表, 输出 Markdown。

用法: python3 tools/daily_table.py data/2026-12-04
列含义: base 为上一期完整报告的参考价, prev 为前一交易日收盘, last 为最新价。
只依赖标准库。
"""
import csv
import sys
from pathlib import Path

from snapshot_stats import fmt, num, pct


def main(d):
    rows = list(csv.DictReader((d / "daily_snapshot.csv").open(encoding="utf-8")))
    print("| 资产 | 代码 | 最新 | 当日 | 较上期报告 |")
    print("|---|---|---:|---:|---:|")
    group = None
    for r in rows:
        if r["group"] != group:
            group = r["group"]
            print(f"| **{group}** | | | | |")
        last, prev, base = float(r["last"]), float(r["prev"]), float(r["base"])
        print(f"| {r['name']} | {r['symbol']} | {num(last)} | {fmt(pct(last, prev))} | {fmt(pct(last, base))} |")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
