#!/usr/bin/env python3
"""把某一期行情快照(data/<日期>/)算成涨跌幅表, 输出 Markdown。

用法: python3 tools/snapshot_stats.py data/2026-12-02
只依赖标准库。
"""
import csv
import sys
from pathlib import Path


def pct(a, b):
    return (a / b - 1) * 100


def fmt(x, digits=1):
    if round(x, digits) == 0:
        return f"{0:.{digits}f}%"
    return f"{x:+.{digits}f}%"


def num(x):
    if abs(x) >= 1000:
        return f"{x:,.0f}"
    if abs(x) >= 20:
        return f"{x:,.2f}"
    return f"{x:.4g}"


def monthly(path):
    rows = list(csv.DictReader(path.open(encoding="utf-8")))
    print("| 资产 | 代码 | 最新 | 年初至今 | 较8月底 | 11月单月 | 较年内高点 | 较年内低点 |")
    print("|---|---|---:|---:|---:|---:|---:|---:|")
    group = None
    for r in rows:
        if r["group"] != group:
            group = r["group"]
            print(f"| **{group}** | | | | | | | |")
        v = {k: float(r[k]) for k in ("last", "close_2025", "close_aug", "close_oct", "close_nov", "high_ytd", "low_ytd")}
        print(
            f"| {r['name']} | {r['symbol']} | {num(v['last'])} | {fmt(pct(v['last'], v['close_2025']))} "
            f"| {fmt(pct(v['last'], v['close_aug']))} | {fmt(pct(v['close_nov'], v['close_oct']))} "
            f"| {fmt(pct(v['last'], v['high_ytd']))} | {fmt(pct(v['last'], v['low_ytd']))} |"
        )


def quotes(path):
    rows = list(csv.DictReader(path.open(encoding="utf-8")))
    print("| 资产 | 代码 | 最新 | 较50日均线 | 较200日均线 | 较52周高点 | 较52周低点 |")
    print("|---|---|---:|---:|---:|---:|---:|")
    for r in rows:
        last = float(r["last"])

        def rel(key):
            return fmt(pct(last, float(r[key]))) if r[key] else "—"

        print(
            f"| {r['name']} | {r['symbol']} | {num(last)} | {rel('ma50')} | {rel('ma200')} "
            f"| {rel('high_52w')} | {rel('low_52w')} |"
        )


if __name__ == "__main__":
    d = Path(sys.argv[1])
    monthly(d / "monthly_bars.csv")
    print()
    quotes(d / "index_quotes.csv")
