#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""GitHub Actions 每日采集入口：复用已加固的采集逻辑，写入仓库内 SQLite"""
import contextlib
import io
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import collect_sku_stats as collector  # noqa: E402
import db_store  # noqa: E402

collector.DATA_DIR = db_store.DB_DIR


def main():
    expected = len(collector.load_skus())
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        collector.main()
    result = json.loads(buf.getvalue())
    if result.get("failed_skus") or len(result.get("skus", [])) != expected:
        raise SystemExit(
            "采集校验失败：目标 %d 个 SKU，成功 %d 个，失败 %s"
            % (expected, len(result.get("skus", [])), result.get("failed_skus"))
        )
    db_store.store_daily(result)
    print(
        "OK date=%s skus=%d detail_csv=%d errors=%d"
        % (result["date"], len(result["skus"]), sum(s["count"] for s in result["skus"]), len(result.get("errors", [])))
    )
    for e in result.get("errors", [])[:10]:
        print("WARN " + e, file=sys.stderr)


if __name__ == "__main__":
    main()
