#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把现有备忘/套组/得物天数/排序一次性迁移到 Supabase 共享表（幂等）"""
import json
import os
import sys

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OVERVIEW = os.path.join(ROOT, "docs", "data", "overview.json")
URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
KEY = os.environ.get("SUPABASE_KEY", "")
if not URL or not KEY:
    raise SystemExit("请先设置环境变量 SUPABASE_URL 与 SUPABASE_KEY")

HEADERS = {
    "apikey": KEY,
    "Authorization": "Bearer " + KEY,
    "Content-Type": "application/json",
}
BASE = URL + "/rest/v1/"


def req(method, table, query="", body=None, prefer=None):
    h = dict(HEADERS)
    if prefer:
        h["Prefer"] = prefer
    r = requests.request(method, BASE + table + (("?" + query) if query else ""),
                         headers=h, json=body, timeout=30)
    if not r.ok:
        raise SystemExit("Supabase %s %s 失败：%d %s" % (method, table, r.status_code, r.text[:300]))
    return r.json() if r.text.strip() else None


def main():
    seed = json.load(open(OVERVIEW, encoding="utf-8")).get("seed", {})
    existing = req("GET", "board_notes", "select=id&limit=1")
    if existing:
        print("SKIP：board_notes 已有数据，跳过迁移（避免重复写入）")
        return
    notes = seed.get("notes", [])
    bundles = seed.get("bundles", [])
    if notes:
        # bigint identity 列允许显式插入原有 id，保证删除链接稳定
        req("POST", "board_notes", "", notes, "return=representation")
    if bundles:
        req("POST", "board_bundles", "", bundles, "return=representation")
    for k, v in (("dewu", seed.get("dewu_days", {})), ("order", seed.get("order", []))):
        if v:
            req("POST", "board_kv", "", [{"key": k, "value": v}],
                "resolution=merge-duplicates,return=representation")
    print("MIGRATE_OK notes=%d bundles=%d dewu=%d order=%d"
          % (len(notes), len(bundles), len(seed.get("dewu_days", {})), len(seed.get("order", []))))


if __name__ == "__main__":
    main()
