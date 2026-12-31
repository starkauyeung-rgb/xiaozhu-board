#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从仓库内 SQLite 导出与看板接口同构的静态 JSON"""
import json
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import db_store  # noqa: E402

ROOT = db_store.ROOT
SITE = os.path.join(ROOT, "site")
DATA = os.path.join(SITE, "data")
HIST_DIR = os.path.join(DATA, "history")
DETAIL_DIR = os.path.join(DATA, "detail")


def dump(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))


def main():
    # 清理旧导出目录，避免残留过期 SKU/日期文件
    for d in (DATA, HIST_DIR, DETAIL_DIR):
        if os.path.isdir(d):
            shutil.rmtree(d)
        os.makedirs(d, exist_ok=True)

    with db_store.connect() as c:
        skus = [dict(r) for r in c.execute("SELECT * FROM sku ORDER BY sort_order ASC, rowid ASC")]
        notes = [dict(r) for r in c.execute("SELECT * FROM deal_notes ORDER BY deal_time ASC, id ASC")]
        bundles = [dict(r) for r in c.execute("SELECT * FROM bundles ORDER BY id ASC")]
        for b in bundles:
            try:
                b["items"] = json.loads(b["items"])
            except Exception:
                b["items"] = []

        by_sku = {}
        for n in notes:
            by_sku.setdefault(n["sku_key"], []).append(n)

        items = []
        for s in skus:
            key = s["key"]
            row = c.execute("SELECT * FROM daily WHERE sku_key=? ORDER BY date DESC LIMIT 1", (key,)).fetchone()
            ndays = c.execute("SELECT COUNT(*) FROM daily WHERE sku_key=?", (key,)).fetchone()[0]
            modes = {r[0]: r[1] for r in c.execute("SELECT date, mode FROM daily WHERE sku_key=?", (key,))}
            prev = None
            if row:
                prev = c.execute(
                    "SELECT * FROM daily WHERE sku_key=? AND date<? ORDER BY date DESC LIMIT 1",
                    (key, row["date"]),
                ).fetchone()
            items.append({
                "key": key,
                "name": s["name"],
                "note": s.get("note") or "",
                "latest": dict(row) if row else None,
                "prev": dict(prev) if prev else None,
                "days": ndays,
                "dewu_days": s.get("dewu_days"),
                "category": s.get("category") or "long",
                "modes": modes,
                "notes": by_sku.get(key, []),
            })

            hist = c.execute("SELECT * FROM daily WHERE sku_key=? ORDER BY date ASC", (key,)).fetchall()
            dump(os.path.join(HIST_DIR, key + ".json"),
                 {"sku": dict(s), "rows": [dict(r) for r in hist]})

            # 明细弹层只展示该 SKU 最新一日，故仅导出当日明细
            if row:
                drows = [dict(r) for r in c.execute(
                    """SELECT stall_no, stall_name, price, goods_name, update_time
                       FROM detail WHERE sku_key=? AND date=? ORDER BY price ASC, id ASC""",
                    (key, row["date"]),
                )]
                stalls = {(r["stall_no"], r["stall_name"]) for r in drows}
                dump(os.path.join(DETAIL_DIR, key + ".json"), {
                    "sku": key, "name": s["name"], "date": row["date"],
                    "stall_num": len(stalls), "count": len(drows), "rows": drows,
                })

        dates = [r[0] for r in c.execute("SELECT DISTINCT date FROM daily ORDER BY date DESC")]

    overview = {
        "date": dates[0] if dates else "",
        "skus": items,
        "seed": {
            "notes": notes,
            "bundles": bundles,
            "dewu_days": {s["key"]: s["dewu_days"] for s in skus if s.get("dewu_days") is not None},
            "order": [s["key"] for s in skus],
        },
    }
    dump(os.path.join(DATA, "overview.json"), overview)
    print("EXPORT_OK date=%s skus=%d history=%d detail=%d notes=%d bundles=%d"
          % (overview["date"], len(items), len(os.listdir(HIST_DIR)),
             len(os.listdir(DETAIL_DIR)), len(notes), len(bundles)))


if __name__ == "__main__":
    main()
