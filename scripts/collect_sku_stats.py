#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
小猪找货（z.xiaozhu.live）SKU 当日报价采集脚本

口径：与 2026-12-23 手工核对一致 —— 在商品搜索接口按多个关键词全量拉取、按报价 id 去重后，
      仅保留「品名同时包含 SKU 必需词 + 匹配效期正则」的在架报价；若 SKU 配置了
      min_remaining_days，则解析品名中的效期（只写年份按 expiry_month_if_year_only 月末估算，
      默认 6 月 30 日），按当日动态过滤剩余效期天数，再统计：
      报价档口数 / 报价条数 / 众数 / 中位数 / 平均数 / 最低价 / 最高价

用法：
    python3 collect_sku_stats.py                # 采集全部 SKU，打印 JSON
    python3 collect_sku_stats.py --sku <key>    # 只采一个 SKU
"""
import argparse
import calendar
import collections
import csv
import datetime
import hashlib
import json
import os
import re
import statistics
import sys
import time

import requests

BASE = "https://z.xiaozhu.live"
HEADERS = {
    "content-type": "application/x-www-form-urlencoded",
    "at": "h5",
    "v": "72",
    "pt": "1",
    "system": "ios",
}
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.environ.get("XIAOZHU_ROOT") or os.path.dirname(HERE)
DATA_DIR = os.path.join(ROOT, "data")
SKUS_FILE = os.path.join(HERE, "skus.json")
TZ = datetime.timezone(datetime.timedelta(hours=8))


def load_skus():
    with open(SKUS_FILE, encoding="utf-8") as f:
        return json.load(f)


def new_session():
    s = requests.Session()
    s.headers.update(HEADERS)
    s.get(BASE + "/index.php/app/is_close_applets", timeout=20)
    s.get(BASE + "/index.php?s=app/getIndexShow_v2", timeout=20)  # 该接口下发 s_time（token 依赖它）
    stime = s.cookies.get("s_time")
    if not stime:
        raise RuntimeError("未取得 s_time cookie")
    token = hashlib.md5(("fuck_the_cc" + str(stime)).encode()).hexdigest()
    return s, token


def goods_search(s, token, kw, errors_out=None):
    """按关键词翻页拉取商品搜索接口，返回 (原始报价列表, 是否出现异常)

    注意：接口正常时 code=1；code=0 且带 msg 才是错误提示。
    网络异常/接口异常必须显式记录，绝不能静默当成「无报价」。
    """
    out = []
    failed = False
    for page in range(1, 26):
        r = None
        last_err = None
        for attempt in range(3):
            try:
                r = s.post(
                    BASE + "/index.php/search/goods_v3",
                    data={"kw": kw, "page": page, "row": 50, "token": token},
                    timeout=25,
                ).json()
                last_err = None
                break
            except Exception as exc:
                last_err = exc
                time.sleep(0.5 * (attempt + 1))
        if last_err is not None:
            failed = True
            if errors_out is not None:
                errors_out.append({"kw": kw, "page": page, "error": str(last_err)[:200]})
            break
        data = r.get("data") or {}
        if not isinstance(data, dict):
            failed = True
            if errors_out is not None:
                errors_out.append({"kw": kw, "page": page, "error": "接口返回异常: " + str(r)[:200]})
            break
        if r.get("code") == 0 and r.get("msg"):
            failed = True
            if errors_out is not None:
                errors_out.append({"kw": kw, "page": page, "error": str(r.get("msg"))[:200]})
            break
        goods = data.get("goods", [])
        if not goods:
            break
        out.extend(goods)
        if not data.get("more"):
            break
    return out, failed


EXPIRY_PAT = re.compile(
    r"(20\d{2})\s*年\s*(\d{1,2})\s*月"
    r"|(20\d{2})\s*年"
    r"|(?<!\d)(\d{2})\s*年\s*(\d{1,2})\s*月"
    r"|(?<!\d)(\d{2})\s*年"
    r"|(20\d{2})\s*[.\-/]\s*(\d{1,2})(?!\d)",
    re.I,
)


def parse_expiry(name, month_if_year_only=6):
    """从品名解析效期到期日：只写年份时按指定月份(默认6月)月末估算，带月份按该月月末。"""
    m = EXPIRY_PAT.search(name or "")
    if not m:
        return None
    y4_m, y4_mo, y4, y2_m, y2_mo, y2, y4_dot, y4_dot_mo = m.groups()
    if y4_m and y4_mo:
        year, month = int(y4_m), int(y4_mo)
    elif y4:
        year, month = int(y4), month_if_year_only
    elif y2_m and y2_mo:
        year, month = 2000 + int(y2_m), int(y2_mo)
    elif y2:
        year, month = 2000 + int(y2), month_if_year_only
    elif y4_dot and y4_dot_mo:
        year, month = int(y4_dot), int(y4_dot_mo)
    else:
        return None
    if not (1990 <= year <= 2100 and 1 <= month <= 12):
        return None
    return datetime.date(year, month, calendar.monthrange(year, month)[1])


def match_sku(goods, sku, regex):
    nm = (goods.get("goods_name") or goods.get("msg") or "").strip()
    low = nm.lower()
    for word in sku.get("must_include", []):
        if word.lower() not in low:
            return False
    for pat in sku.get("must_regex", []):
        if not re.search(pat, nm, re.I):
            return False
    for pat in sku.get("exclude_regex", []):
        if re.search(pat, nm, re.I):
            return False
    if sku.get("region_pattern") and not re.search(sku["region_pattern"], nm, re.I):
        if not sku.get("allow_unknown_region"):
            return False
        # 允许未标渠道的报价，但仍排除明确非国柜渠道
        non_domestic = sku.get("non_domestic_pattern", r"韩免|韩版|免税|港版|美版|一般贸易|越南|日版")
        if re.search(non_domestic, nm, re.I):
            return False
    if sku.get("exclude_pattern") and re.search(sku["exclude_pattern"], nm, re.I):
        return False
    return bool(regex.search(nm))


def collect_one(s, token, sku, errors_out=None):
    pool = {}
    kw_failed = 0
    for kw in sku["keywords"]:
        goods, failed = goods_search(s, token, kw, errors_out)
        if failed:
            kw_failed += 1
        for g in goods:
            gid = g.get("id")
            if gid is not None:
                pool[gid] = g
        time.sleep(0.2)  # 礼貌节流
    if kw_failed >= len(sku["keywords"]) and not pool:
        raise RuntimeError("全部关键词搜索均失败，疑似接口或网络异常")

    regex = re.compile(sku["pattern"])
    sel = [g for g in pool.values() if match_sku(g, sku, regex)]
    price_min = sku.get("price_min")
    if price_min:
        sel = [g for g in sel if float(g["price"]) >= price_min]
    price_max = sku.get("price_max")
    if price_max:
        sel = [g for g in sel if float(g["price"]) <= price_max]
    min_days = sku.get("min_remaining_days")
    if min_days:
        today = datetime.datetime.now(TZ).date()
        month_if_year_only = sku.get("expiry_month_if_year_only", 6)
        kept = []
        for g in sel:
            exp = parse_expiry(g.get("goods_name") or g.get("msg") or "", month_if_year_only)
            if exp is not None and (exp - today).days > min_days:
                kept.append(g)
        sel = kept
    exp_year = sku.get("expiry_year")
    if exp_year:
        month_if_year_only = sku.get("expiry_month_if_year_only", 6)
        kept = []
        for g in sel:
            exp = parse_expiry(g.get("goods_name") or g.get("msg") or "", month_if_year_only)
            if exp is not None and exp.year == int(exp_year):
                kept.append(g)
        sel = kept
    max_days = sku.get("max_remaining_days")
    if max_days:
        today = datetime.datetime.now(TZ).date()
        month_if_year_only = sku.get("expiry_month_if_year_only", 6)
        kept = []
        for g in sel:
            exp = parse_expiry(g.get("goods_name") or g.get("msg") or "", month_if_year_only)
            if exp is not None and 0 < (exp - today).days <= max_days:
                kept.append(g)
        sel = kept
    prices = sorted(float(g["price"]) for g in sel)
    stalls = {(g.get("stall_no"), g.get("stall_name")) for g in sel}
    if prices:
        cnt = collections.Counter(prices)
        top = cnt.most_common()
        max_n = top[0][1]
        # 众数并列时取价格较低者，保证可复现
        mode = min(p for p, n in top if n == max_n)
        stats = {
            "count": len(prices),
            "stall_num": len(stalls),
            "mode": round(mode, 2),
            "median": round(statistics.median(prices), 2),
            "avg": round(statistics.mean(prices), 2),
            "low": prices[0],
            "high": prices[-1],
        }
    else:
        stats = {"count": 0, "stall_num": 0, "mode": None, "median": None, "avg": None, "low": None, "high": None}
    detail = [
        {
            "stall_no": g.get("stall_no"),
            "stall_name": g.get("stall_name"),
            "price": float(g.get("price")),
            "goods_name": g.get("goods_name") or g.get("msg"),
            "update_time": g.get("update_time"),
            "shop_id": g.get("shop_id"),
            "goods_id": g.get("id"),
        }
        for g in sorted(sel, key=lambda x: float(x["price"]))
    ]
    return stats, detail


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sku", help="只采集指定 key 的 SKU")
    args = ap.parse_args()

    skus = load_skus()
    if args.sku:
        skus = [x for x in skus if x["key"] == args.sku]
        if not skus:
            raise SystemExit("SKU key 不存在：" + args.sku)
    s, token = new_session()
    now = datetime.datetime.now(TZ)
    today = now.strftime("%Y-%m-%d")
    os.makedirs(DATA_DIR, exist_ok=True)

    result = {
        "date": today, "updated_at": now.strftime("%Y-%m-%d %H:%M:%S"),
        "skus": [], "failed_skus": [], "errors": [],
    }
    for sku in skus:
        errs = []
        try:
            stats, detail = collect_one(s, token, sku, errs)
        except Exception as exc:
            result["failed_skus"].append(sku["key"])
            result["errors"].append(f"{sku['key']}: {exc}")
            print(f"[失败] {sku['name']}: {exc}", file=sys.stderr)
            continue
        for e in errs:
            result["errors"].append(f"{sku['key']}: 关键词[{e['kw']}]第{e['page']}页 {e['error']}")
        item = {"key": sku["key"], "name": sku["name"], **stats, "updated_at": result["updated_at"]}
        result["skus"].append(item)
        # 本地存档：明细 CSV + 每日 JSON
        with open(os.path.join(DATA_DIR, f"detail_{sku['key']}_{today}.csv"), "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["日期", "档口号", "档口名", "价格", "品名", "更新时间戳", "shop_id", "goods_id"])
            for d in detail:
                w.writerow([today, d["stall_no"], d["stall_name"], d["price"], d["goods_name"], d["update_time"], d["shop_id"], d["goods_id"]])
        print(f"[{sku['name']}] 档口 {stats['stall_num']} 家 / 报价 {stats['count']} 条 / 众数 {stats['mode']} / 中位数 {stats['median']} / 平均 {stats['avg']}", file=sys.stderr)

    with open(os.path.join(DATA_DIR, f"daily_{today}.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=1)
    with open(os.path.join(DATA_DIR, "latest.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=1)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
