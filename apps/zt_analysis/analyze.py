# -*- coding: utf-8 -*-
"""合并三路数据交叉验证: THS涨停池 + THS日线自算涨停 + 通达信涨停名单"""
import json, glob, os

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(BASE, "data")
REPORTS = os.path.join(BASE, "reports")
for _d in (DATA, REPORTS):
    os.makedirs(_d, exist_ok=True)
from decimal import Decimal, ROUND_HALF_UP

OUT = DATA

def is_bad_name(n):
    u = n.upper()
    return "ST" in u or "退" in u

def limit_ratio(code):
    if code[:2] in ("30", "68"):
        return Decimal("0.20")
    return Decimal("0.10")  # 60/00 主板

def limit_up_price(prev_close, ratio):
    return float((Decimal(str(prev_close)) * (1 + ratio)).quantize(Decimal("0.01"), ROUND_HALF_UP))

days = json.load(open(f"{OUT}/ths_days.json"))
pool = json.load(open(f"{OUT}/ths_pool.json", encoding="utf-8"))
bars = json.load(open(f"{OUT}/ths_bars.json", encoding="utf-8"))

# ---------- 1. THS 日线自算涨停 ----------
win = set(days)
computed = {}   # code -> {date: pct}
names = {}      # code -> name
pct_series = {} # code -> [[date, pct], ...] 30天
limit_days_by_code = {}  # code -> [dates]
for c, rows in bars.items():
    rows = sorted(rows, key=lambda r: r["date"])
    # 找窗口起点
    idxs = [i for i, r in enumerate(rows) if r["date"] in win]
    if not idxs:
        continue
    start = idxs[0]
    name = ""
    ld = []
    series = []
    for i in range(start, len(rows)):
        d, close = rows[i]["date"], float(rows[i]["close"])
        if i > 0:
            prev = float(rows[i - 1]["close"])
            pct = round((close / prev - 1) * 100, 2)
            lp = limit_up_price(prev, limit_ratio(c))
            if close >= lp - 0.001:
                ld.append(d)
        else:
            pct = None
        series.append([d, pct])
    pct_series[c] = series
    if ld:
        limit_days_by_code[c] = ld

print(f"THS日线自算: {len(limit_days_by_code)} 只股票在窗口内有涨停")

# ---------- 2. THS 涨停池 (剔除ST/退) ----------
ths_pool_sd = {}  # (code, date) -> record
for d in days:
    for r in pool.get(d, []):
        if is_bad_name(r.get("name", "")):
            continue
        ths_pool_sd[(r["code"], d)] = r
print(f"THS涨停池(剔ST): {len(ths_pool_sd)} 条 stock-day")

# ---------- 3. 通达信名单 ----------
tdx_pool_sd = {}
tdx_files = sorted(glob.glob(f"{OUT}/tdx_pool/2*.json"))
for fp in tdx_files:
    try:
        j = json.load(open(fp, encoding="utf-8"))
    except Exception:
        continue
    dnorm = (j.get("date", "") or "").replace("-", "")
    for r in j.get("records", []):
        code = str(r.get("code", "")).zfill(6)
        if is_bad_name(r.get("name", "")):
            continue
        tdx_pool_sd[(code, dnorm)] = r
print(f"通达信名单(剔ST): {len(tdx_pool_sd)} 条 stock-day, 覆盖 {len(set(d for _,d in tdx_pool_sd))}/30 天")

# ---------- 4. 交叉验证 ----------
ths_pool_codes = {c for c, _ in ths_pool_sd}
computed_sd = {(c, d) for c, lds in limit_days_by_code.items() for d in lds}

both = computed_sd & set(ths_pool_sd)
only_pool = set(ths_pool_sd) - computed_sd      # 池里有但价格不满足 -> 剔除
only_calc = computed_sd - set(ths_pool_sd)      # 价格满足但池里没有 -> 观察

# 名称补全(含ST, 用于过滤)
for d in days:
    for r in pool.get(d, []):
        names.setdefault(r["code"], r["name"])
for (c, d), r in tdx_pool_sd.items():
    names.setdefault(c, r.get("name", ""))

# 自算结果过滤: ST/退市 以及 无涨跌幅限制的新股(池中标记is_new)
only_calc = {(c, d) for (c, d) in only_calc
             if not is_bad_name(names.get(c, ""))}
new_codes = set()
for d in days:
    for r in pool.get(d, []):
        if r.get("is_new"):
            new_codes.add(r["code"])
only_calc = {(c, d) for (c, d) in only_calc if c not in new_codes}

in_tdx = both & set(tdx_pool_sd)
print(f"双源一致(自算∩THS池): {len(both)}")
print(f"  其中通达信也确认: {len(in_tdx)} ({len(in_tdx)/max(len(both),1)*100:.1f}%)")
print(f"仅THS池有(价格不满足,剔除): {len(only_pool)}")
print(f"仅自算有(池没有,剔ST/新股后): {len(only_calc)} -> {sorted(only_calc)[:15]}")

# ---------- 5. 最终结果 ----------
final = {}  # code -> {dates: [...], ...}
for (c, d) in sorted(both):
    ths_r = ths_pool_sd[(c, d)]
    tdx_r = tdx_pool_sd.get((c, d))
    pct = None
    for dd, p in pct_series.get(c, []):
        if dd == d:
            pct = p
            break
    ev = {
        "date": d,
        "ths_reason": ths_r.get("reason_type", ""),
        "ths_lianban": (ths_r.get("high_days") or ""),
        "tdx_reason": (tdx_r or {}).get("reason", ""),
        "tdx_detail": (tdx_r or {}).get("detail", ""),
        "tdx_lianban": (tdx_r or {}).get("lianban", ""),
        "board": (tdx_r or {}).get("board", ""),
        "pct_limit_day": pct,
    }
    final.setdefault(c, {"name": names.get(c, ""), "events": [], "series": pct_series.get(c, [])})
    final[c]["events"].append(ev)

for c in final:
    final[c]["events"].sort(key=lambda e: e["date"])

json.dump({"days": days,
           "validation": {"both": len(both), "in_tdx": len(in_tdx),
                          "only_pool": len(only_pool), "only_calc": len(only_calc)},
           "stocks": final},
          open(f"{OUT}/merged.json", "w", encoding="utf-8"), ensure_ascii=False)
print(f"最终: {len(final)} 只股票, {sum(len(v['events']) for v in final.values())} 次涨停事件 -> merged.json")
