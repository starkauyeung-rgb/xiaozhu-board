#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""看板共享数据维护入口：代加/代删备忘、套组、得物天数，操作后自动重新导出静态 JSON"""
import argparse
import datetime
import json
import os
import sqlite3
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import db_store  # noqa: E402
import export_static  # noqa: E402

PWD = "168861"


def resolve_sku(c, q):
    rows = [dict(r) for r in c.execute("SELECT key,name,category FROM sku ORDER BY sort_order,rowid")]
    for r in rows:
        if r["key"] == q or r["name"] == q:
            return r
    sub = [r for r in rows if q.lower() in r["name"].lower() or q.lower() in r["key"].lower()]
    if len(sub) == 1:
        return sub[0]
    raise SystemExit("SKU 不唯一或不存在：" + q + "\n候选：\n" +
                     "\n".join("  %s | %s | %s" % (r["key"], r["name"], r["category"]) for r in sub[:20]))


def export():
    export_static.main()


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("skus")
    p.add_argument("--cat", default="")

    p = sub.add_parser("list-notes")
    p.add_argument("--sku", default="")

    p = sub.add_parser("add-note")
    p.add_argument("--sku", required=True)
    p.add_argument("--date", required=True)
    p.add_argument("--buyer", default="")
    p.add_argument("--qty", required=True, type=float)
    p.add_argument("--price", required=True, type=float)

    p = sub.add_parser("del-note")
    p.add_argument("--id", required=True, type=int)
    p.add_argument("--password", required=True)

    p = sub.add_parser("set-dewu")
    p.add_argument("--sku", required=True)
    p.add_argument("--days", required=True, type=float)
    p.add_argument("--password", required=True)

    p = sub.add_parser("add-bundle")
    p.add_argument("--name", required=True)
    p.add_argument("--item", action="append", required=True, help="key:qty，可多次传")

    p = sub.add_parser("del-bundle")
    p.add_argument("--id", required=True, type=int)

    args = ap.parse_args()
    with db_store.connect() as c:
        if args.cmd == "skus":
            rows = c.execute("SELECT key,name,category FROM sku ORDER BY sort_order,rowid")
            for r in rows:
                if not args.cat or r["category"] == args.cat:
                    print("%s | %s | %s" % (r["key"], r["name"], r["category"]))
            return
        if args.cmd == "list-notes":
            if args.sku:
                s = resolve_sku(c, args.sku)
                rows = c.execute("SELECT * FROM deal_notes WHERE sku_key=? ORDER BY deal_time,id", (s["key"],))
            else:
                rows = c.execute("SELECT * FROM deal_notes ORDER BY deal_time,id")
            for r in rows:
                print("%s | %s | %s | %s件 | ¥%s | %s" %
                      (r["id"], r["deal_time"], r["sku_key"], r["qty"], r["price"], r["buyer"]))
            return
        if args.cmd == "add-note":
            s = resolve_sku(c, args.sku)
            if not (len(args.date) == 10 and args.date[4] == "-" and args.date[7] == "-"):
                raise SystemExit("日期格式应为 YYYY-MM-DD")
            datetime.date.fromisoformat(args.date)
            if args.qty <= 0 or args.price <= 0:
                raise SystemExit("数量和单价须大于 0")
            cur = c.execute("SELECT MAX(id) FROM deal_notes").fetchone()[0] or 0
            nid = cur + 1
            c.execute(
                "INSERT INTO deal_notes(id,sku_key,deal_time,buyer,qty,price,created_at) VALUES(?,?,?,?,?,?,?)",
                (nid, s["key"], args.date, args.buyer.strip()[:60], args.qty, args.price,
                 datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
            )
            print("ADDED id=%s %s | %s | %s | %s件 | ¥%s" %
                  (nid, s["name"], args.date, args.buyer.strip(), args.qty, args.price))
        elif args.cmd == "del-note":
            if args.password != PWD:
                raise SystemExit("密码错误")
            n = c.execute("SELECT * FROM deal_notes WHERE id=?", (args.id,)).fetchone()
            if not n:
                raise SystemExit("备忘不存在：id=%s" % args.id)
            c.execute("DELETE FROM deal_notes WHERE id=?", (args.id,))
            print("DELETED id=%s | %s | %s | %s件 | ¥%s" %
                  (n["id"], n["deal_time"], n["sku_key"], n["qty"], n["price"]))
        elif args.cmd == "set-dewu":
            if args.password != PWD:
                raise SystemExit("密码错误")
            s = resolve_sku(c, args.sku)
            days = round(args.days, 1)
            if not (1 <= days <= 3650):
                raise SystemExit("天数须在 1–3650 之间")
            c.execute("UPDATE sku SET dewu_days=? WHERE key=?", (days, s["key"]))
            print("SET dewu %s = %s 天" % (s["name"], days))
        elif args.cmd == "add-bundle":
            items = []
            for it in args.item:
                k, _, q = it.rpartition(":")
                s = resolve_sku(c, k)
                qty = int(q)
                if qty <= 0:
                    raise SystemExit("数量须大于 0")
                items.append({"key": s["key"], "qty": qty})
            cur = c.execute("SELECT MAX(id) FROM bundles").fetchone()[0] or 0
            bid = cur + 1
            c.execute("INSERT INTO bundles(id,name,items,created_at) VALUES(?,?,?,?)",
                      (bid, args.name.strip()[:60], json.dumps(items, ensure_ascii=False),
                       datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
            print("ADDED bundle id=%s %s | %d items" % (bid, args.name.strip(), len(items)))
        elif args.cmd == "del-bundle":
            b = c.execute("SELECT * FROM bundles WHERE id=?", (args.id,)).fetchone()
            if not b:
                raise SystemExit("套组不存在：id=%s" % args.id)
            c.execute("DELETE FROM bundles WHERE id=?", (args.id,))
            print("DELETED bundle id=%s %s" % (b["id"], b["name"]))
    export()


if __name__ == "__main__":
    main()
