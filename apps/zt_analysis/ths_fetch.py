# -*- coding: utf-8 -*-
"""同花顺数据源采集: 近30个交易日每日涨停池(含涨停原因) + 每只涨停股30日日线涨跌幅"""
import requests, json, time, re, sys, os

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(BASE, "data")
REPORTS = os.path.join(BASE, "reports")
for _d in (DATA, REPORTS):
    os.makedirs(_d, exist_ok=True)

OUT = DATA
UA = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
    "Referer": "https://data.10jqka.com.cn/datacenterph/limitup/limtupInfo.html",
}

def log(msg):
    print(msg, flush=True)
    with open(f"{OUT}/ths_fetch.log", "a", encoding="utf-8") as f:
        f.write(msg + "\n")

def get(url, params=None, retry=4):
    for i in range(retry):
        try:
            r = requests.get(url, params=params, headers=UA, timeout=12)
            if r.status_code == 200:
                return r
        except Exception:
            pass
        time.sleep(1.2 * (i + 1))
    return None

# ---------- 1. 交易日历: 用上证指数日K ----------
def parse_lastjs(code):
    r = get(f"https://d.10jqka.com.cn/v6/line/hs_{code}/01/last.js")
    if not r:
        return None
    t = r.text
    try:
        j = json.loads(t[t.find("{"):t.rfind("}") + 1])
    except Exception:
        return None
    rows = []
    for seg in (j.get("data") or "").split(";"):
        f = seg.split(",")
        if len(f) >= 8 and re.match(r"^20\d{6}$", f[0]):
            rows.append({"date": f[0], "open": f[1], "close": f[4],
                         "pct": f[7]})  # pct=涨跌幅%
    return rows

idx_rows = parse_lastjs("1A0001")
days = [r["date"] for r in (idx_rows or [])][-30:]
log(f"交易日: {days[0]} ~ {days[-1]} 共{len(days)}天")
json.dump(days, open(f"{OUT}/ths_days.json", "w"))

# ---------- 2. 每日涨停池 ----------
pool = {}  # date -> [records]
codes = set()
for d in days:
    recs, page = [], 1
    while True:
        r = get("https://data.10jqka.com.cn/dataapi/limit_up/limit_up_pool", params={
            "page": page, "limit": 200,
            "field": "199112,10,9001,330323,330324,330325,9002,330329,133971,133970,1968584,3475914,9003,9004",
            "filter": "HS,GEM2STAR", "order_field": "330324", "order_type": 0, "date": d})
        if not r:
            break
        try:
            j = r.json()
        except Exception:
            break
        info = (j.get("data") or {}).get("info") or []
        recs.extend(info)
        total = ((j.get("data") or {}).get("page") or {}).get("total", 0)
        if len(recs) >= total or not info:
            break
        page += 1
        time.sleep(0.3)
    pool[d] = recs
    for x in recs:
        codes.add(x["code"])
    log(f"{d}: 涨停 {len(recs)} 只")
    time.sleep(0.4)
json.dump(pool, open(f"{OUT}/ths_pool.json", "w", encoding="utf-8"), ensure_ascii=False)
log(f"涨停池完成, 唯一股票数: {len(codes)}")

# ---------- 3. 每只股票30日日线(不复权) ----------
bars = {}
fail = []
for i, c in enumerate(sorted(codes)):
    rows = parse_lastjs(c)
    if rows:
        bars[c] = rows
    else:
        fail.append(c)
    if (i + 1) % 50 == 0:
        log(f"日线进度 {i+1}/{len(codes)}")
    time.sleep(0.25)
json.dump(bars, open(f"{OUT}/ths_bars.json", "w", encoding="utf-8"))
log(f"日线完成 {len(bars)}, 失败 {len(fail)}: {fail[:20]}")
log("THS ALL DONE")
