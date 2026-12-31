#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""无 Flask 依赖的 SQLite 存取层，供 GitHub Actions 采集与静态导出共用"""
import csv
import os
import sqlite3
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.environ.get("XIAOZHU_ROOT") or os.path.dirname(HERE)
DB_DIR = os.path.join(ROOT, "board", "data")
DB_PATH = os.path.join(DB_DIR, "board.db")

if HERE not in sys.path:
    sys.path.insert(0, HERE)
import collect_sku_stats as collector  # noqa: E402


def connect():
    os.makedirs(DB_DIR, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with connect() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS sku(
            key TEXT PRIMARY KEY, name TEXT NOT NULL, keywords TEXT,
            must_include TEXT, pattern TEXT, region_pattern TEXT,
            exclude_pattern TEXT, price_max REAL, status TEXT, note TEXT,
            sort_order INTEGER NOT NULL DEFAULT 0, dewu_days REAL,
            category TEXT NOT NULL DEFAULT 'long')""")
        c.execute("""CREATE TABLE IF NOT EXISTS daily(
            date TEXT NOT NULL, sku_key TEXT NOT NULL, sku_name TEXT NOT NULL,
            stall_num INTEGER, cnt INTEGER, mode REAL, median REAL,
            avg REAL, low REAL, high REAL, updated_at TEXT,
            PRIMARY KEY(date, sku_key))""")
        c.execute("""CREATE TABLE IF NOT EXISTS deal_notes(
            id INTEGER PRIMARY KEY AUTOINCREMENT, sku_key TEXT NOT NULL,
            deal_time TEXT NOT NULL, buyer TEXT NOT NULL DEFAULT '',
            qty REAL NOT NULL, price REAL NOT NULL,
            created_at TEXT NOT NULL)""")
        c.execute("CREATE INDEX IF NOT EXISTS idx_notes_sku ON deal_notes(sku_key)")
        c.execute("""CREATE TABLE IF NOT EXISTS detail(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            date TEXT NOT NULL, sku_key TEXT NOT NULL,
            stall_no TEXT, stall_name TEXT, price REAL NOT NULL,
            goods_name TEXT, update_time TEXT, shop_id TEXT, goods_id TEXT)""")
        c.execute("CREATE INDEX IF NOT EXISTS idx_detail_sku_date ON detail(sku_key, date)")
        c.execute("""CREATE TABLE IF NOT EXISTS bundles(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL, items TEXT NOT NULL, created_at TEXT NOT NULL)""")


def sync_skus():
    skus = collector.load_skus()
    with connect() as c:
        for s in skus:
            c.execute("INSERT OR IGNORE INTO sku(key, name) VALUES(?, ?)", (s["key"], s["name"]))
            c.execute(
                """UPDATE sku SET name=?, keywords=?, must_include=?, pattern=?,
                   region_pattern=?, exclude_pattern=?, price_max=?, status=?, note=?,
                   category=? WHERE key=?""",
                (
                    s["name"], "、".join(s.get("keywords", [])),
                    "、".join(s.get("must_include", [])), s.get("pattern", ""),
                    s.get("region_pattern", ""), s.get("exclude_pattern", ""),
                    s.get("price_max"), "监控中",
                    "；".join([
                        s.get("region_pattern") and "渠道:" + s["region_pattern"] or "",
                        s.get("exclude_pattern") and "排除:" + s["exclude_pattern"] or "",
                        s.get("price_min") and "价格下限:" + str(s["price_min"]) or "",
                        s.get("price_max") and "价格上限:" + str(s["price_max"]) or "",
                        s.get("allow_unknown_region") and "允许未标渠道" or "",
                    ]).strip("；"),
                    s.get("category", "long"), s["key"],
                ),
            )


def store_daily(result):
    """把当日采集结果写入 SQLite（幂等）"""
    init_db()
    sync_skus()
    date, updated = result["date"], result["updated_at"]
    with connect() as c:
        for s in result["skus"]:
            c.execute(
                "INSERT OR REPLACE INTO daily VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (date, s["key"], s["name"], s["stall_num"], s["count"],
                 s["mode"], s["median"], s["avg"], s["low"], s["high"], updated),
            )
    import_detail(result)


def import_detail(result):
    date = result["date"]
    with connect() as c:
        for s in result["skus"]:
            key = s["key"]
            path = os.path.join(collector.DATA_DIR, f"detail_{key}_{date}.csv")
            if not os.path.exists(path):
                continue
            c.execute("DELETE FROM detail WHERE date=? AND sku_key=?", (date, key))
            with open(path, newline="", encoding="utf-8-sig") as f:
                for row in csv.DictReader(f):
                    try:
                        price = float(row["价格"])
                    except (TypeError, ValueError):
                        continue
                    c.execute(
                        """INSERT INTO detail(date,sku_key,stall_no,stall_name,price,
                           goods_name,update_time,shop_id,goods_id)
                           VALUES(?,?,?,?,?,?,?,?,?)""",
                        (date, key, row.get("档口号"), row.get("档口名"), price,
                         row.get("品名"), row.get("更新时间戳"),
                         row.get("shop_id"), row.get("goods_id")),
                    )
