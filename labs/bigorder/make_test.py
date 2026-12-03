# -*- coding: utf-8 -*-
"""
独立测试：同花顺 Level2 大单 → 分时线上画圈（先不融合进 apps/fenshi）

用法：  python make_test.py             # 抓默认 3 只票，生成自包含 index.html
        python make_test.py --code 600519

数据全部落在 labs/bigorder/data/，生成的 index.html 用 file:// 双击即可看，
不需要新起服务，也不改现有 8773 分时工具。
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
DATA = BASE / "data"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "Chrome/120.0 Safari/537.36")
BIG_URL = "https://vaserviece.10jqka.com.cn/Level2/index.php?op=mainMonitorDetail&stockcode={}"
FS_URL = "http://127.0.0.1:8773/api/fenshi?code={}"
DEFAULT_CODES = ["002685", "600252", "300750"]


def curl(url: str) -> bytes:
    """curl 直连（本机对 urllib/默认代理会断连；东财/同花顺都要 -4 锁 IPv4、--noproxy）"""
    r = subprocess.run(
        ["curl.exe", "-4", "-sS", "-m", "25", "--noproxy", "*",
         "-H", "User-Agent: " + UA,
         "-H", "Referer: https://vaserviece.10jqka.com.cn/Level2/index.php",
         url],
        capture_output=True,
    )
    if r.returncode != 0 or not r.stdout:
        raise RuntimeError("curl 失败: " + r.stderr.decode("utf-8", "ignore")[:160])
    return r.stdout


def fetch_big(code: str) -> dict:
    # 同花顺偶发返回空 / 非 JSON，重试几次即可
    last = ""
    for k in range(3):
        try:
            raw = curl(BIG_URL.format(code))
            d = json.loads(raw.decode("utf-8", "ignore"))
            if d.get("errorcode") != 0:
                raise RuntimeError("errorcode=%s msg=%s" % (d.get("errorcode"), d.get("msg")))
            (DATA / ("bigorder_%s.json" % code)).write_bytes(raw)
            return d
        except Exception as e:
            last = str(e)[:100]
            import time
            time.sleep(0.6 * (k + 1))
    raise RuntimeError("重试 3 次仍失败：%s" % last)


def fetch_fenshi(code: str, big: dict) -> dict:
    """
    分时线优先用本项目的 8773 接口（与将来融合的是同一条线）；
    服务没起时，退回同花顺自带的 pricechange 涨跌幅序列，仍可出图。
    """
    try:
        raw = curl(FS_URL.format(code))
        f = json.loads(raw.decode("utf-8", "ignore"))
        pts = f.get("points") or []
        if len(pts) < 100:
            raise RuntimeError("分时点太少")
        (DATA / ("fenshi_%s.json" % code)).write_bytes(raw)
        return {
            "axis": "price",
            "pre_close": float(f.get("pre_close") or pts[0]["p"]),
            "series": [{"i": int(p["i"]), "t": p["t"], "p": float(p["p"])} for p in pts],
            "fs_source": (f.get("source") or {}).get("backend", "?"),
            "date": f.get("date_text") or f.get("date") or "",
        }
    except Exception as e:
        print("  ! 8773 分时接口不可用(%s)，改用 pricechange 兜底" % str(e)[:70])
        pc = big.get("pricechange") or []
        series = []
        for idx, row in enumerate(pc):
            tm, val = None, None
            for k, v in row.items():
                if k == "1":
                    tm = str(v)[-4:]
                else:
                    val = float(v)
            if tm is None or val is None:
                continue
            series.append({"i": idx, "t": tm[:2] + ":" + tm[2:], "p": val})
        return {
            "axis": "pct",
            "pre_close": 0.0,
            "series": series,
            "fs_source": "同花顺 pricechange(兜底)",
            "date": "",
        }


def build_bundle(code: str) -> dict:
    big = fetch_big(code)
    fs = fetch_fenshi(code, big)
    title = big.get("title") or {}
    lst = big.get("list") or []

    # 时刻 HH:MM -> 分时点索引 i
    idx_of = {}
    for s in fs["series"]:
        idx_of[s["t"]] = s["i"]
    sorted_t = sorted(idx_of)

    def to_i(hhmm):
        if hhmm in idx_of:
            return idx_of[hhmm]
        # 落在休市或缺失分钟：归到最近的前一个交易分钟
        prev = [t for t in sorted_t if t <= hhmm]
        return idx_of[prev[-1]] if prev else idx_of[sorted_t[0]]

    # 同一分钟 + 同一方向 聚合为一个圈；金额相加、笔数累计、明细保留
    groups = {}
    for r in lst:
        money = float(r.get("money") or 0)
        if money <= 0:
            continue
        direction = 1 if str(r.get("tradetype")) == "1" else 2   # 1=买(红) 2=卖(绿)
        hhmm = str(r.get("ctime") or "")[:5]
        if len(hhmm) < 5:
            continue
        i = to_i(hhmm)
        key = (i, direction)
        g = groups.setdefault(key, {"i": i, "t": hhmm, "dir": direction,
                                    "money": 0.0, "count": 0, "items": []})
        g["money"] += money
        g["count"] += 1
        g["items"].append({
            "time": str(r.get("ctime") or ""),
            "nature": r.get("nature") or "",
            "money": money,
            "volume": r.get("volume") or "",
            "price": r.get("avgprice") or "",
        })

    circles = []
    for g in groups.values():
        # 圆心 y 用该分钟分时线的价格点
        p = fs["series"][min(g["i"], len(fs["series"]) - 1)]["p"]
        circles.append({**g, "p": p})

    circles.sort(key=lambda c: c["i"])
    fs["circles"] = circles
    fs["code"] = code
    fs["name"] = title.get("stockname") or code
    fs["price"] = title.get("price") or ""
    fs["mainbuy"] = title.get("mainbuy") or ""
    fs["mainsell"] = title.get("mainsell") or ""
    fs["ntime"] = (big.get("notice") or {}).get("ntime") or ""
    fs["raw_count"] = len(lst)
    print("  %s %s 大单 %d 笔 → 聚合 %d 个圈 (买 %d / 卖 %d)" % (
        code, fs["name"], len(lst), len(circles),
        sum(1 for c in circles if c["dir"] == 1),
        sum(1 for c in circles if c["dir"] == 2)))
    return fs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--code", action="append", help="股票代码，可重复；不给则用默认 3 只")
    a = ap.parse_args()
    codes = a.code or DEFAULT_CODES
    DATA.mkdir(parents=True, exist_ok=True)

    bundles = []
    for c in codes:
        c = "".join(ch for ch in c if ch.isdigit())[:6]
        print("抓取 %s ..." % c)
        try:
            bundles.append(build_bundle(c))
        except Exception as e:
            print("  × 失败：%s" % e)

    if not bundles:
        print("没有可用数据，退出")
        return 1

    tpl = (BASE / "template.html").read_text(encoding="utf-8")
    payload = json.dumps(bundles, ensure_ascii=False, separators=(",", ":"))
    marker = "/*__DATA__*/ null"
    if marker not in tpl:
        print("× 模板里找不到数据占位符")
        return 1
    out = BASE / "index.html"
    out.write_text(tpl.replace(marker, payload), encoding="utf-8")
    print("✓ 生成 %s（%d 只票，自包含，双击可看）" % (out, len(bundles)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
