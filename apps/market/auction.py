# -*- coding: utf-8 -*-
"""开盘集合竞价（9:15-9:25）实时采样

公开行情接口不提供竞价的逐秒历史（trends2 只从 9:30 起，收盘竞价能靠分钟点反推，
开盘竞价不行），所以这段曲线只能"当场攒"：竞价时段每 2 秒读一次快照的
虚拟匹配价 f43 / 匹配量 f47，落盘成序列，事后再画进分时图左侧的竞价区。

用法:
  python auction.py 000819                # 采到 09:26 自动停
  python auction.py 000819 --secs 2       # 采样间隔
  python auction.py 000819 --stop 09:26   # 停止时刻
"""
from __future__ import annotations

import json
import sys
import time
from datetime import datetime, time as dtime
from pathlib import Path

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE.parent / "daily_market"))
import market_server as ms  # noqa: E402

DATA = BASE / "data"
DATA.mkdir(exist_ok=True)


def secid(code: str):
    c = code.strip().upper()
    num = c[2:] if c.startswith(("SH", "SZ")) else c
    mkt = "SH" if (c.startswith("SH") or num[:1] in ("6", "5", "9")) else "SZ"
    return ("1." if mkt == "SH" else "0.") + num, num


def snapshot(sid: str):
    url = ("https://push2.eastmoney.com/api/qt/stock/get?secid=" + sid +
           "&fields=f43,f44,f45,f46,f47,f48,f50,f57,f58,f60,f86,f19,f20,f39,f40")
    j = ms.http_json(url, retry=2, timeout=5)
    d = j.get("data") or {}
    return {
        "ts": d.get("f86"),
        "p": (d.get("f43") or 0) / 100.0,     # 竞价期间的虚拟匹配价
        "v": d.get("f47") or 0,               # 虚拟匹配量（手）
        "bid": (d.get("f19") or 0) / 100.0,
        "ask": (d.get("f39") or 0) / 100.0,
        "pre": (d.get("f60") or 0) / 100.0,
    }


def main():
    code = sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith("-") else "000819"
    secs = 2.0
    stop = dtime(9, 26)
    for i, a in enumerate(sys.argv):
        if a == "--secs":
            secs = float(sys.argv[i + 1])
        if a == "--stop":
            h, m = sys.argv[i + 1].split(":")
            stop = dtime(int(h), int(m))

    sid, num = secid(code)
    rows, seen = [], set()
    print("采集 %s → %s，间隔 %.1fs，停止 %s" % (num, DATA, secs, stop.strftime("%H:%M")))
    while True:
        now = datetime.now()
        if now.time() >= stop:
            break
        if now.time() < dtime(9, 15):
            time.sleep(1.0)
            continue
        try:
            s = snapshot(sid)
            key = (s["ts"], s["p"], s["v"])
            if key not in seen and s["p"] > 0:
                seen.add(key)
                rows.append({"t": now.strftime("%H:%M:%S"),
                             "p": s["p"], "v": s["v"],
                             "bid": s["bid"], "ask": s["ask"]})
                print("  %s  %8.2f  %8d 手" % (rows[-1]["t"], s["p"], s["v"]))
        except Exception as e:
            print("  采样失败:", e)
        time.sleep(secs)

    out = DATA / ("auction_%s_%s.json" % (num, datetime.now().strftime("%Y-%m-%d")))
    out.write_text(json.dumps({"code": num, "date": datetime.now().strftime("%Y-%m-%d"),
                               "points": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
    print("完成 %d 个采样点 -> %s" % (len(rows), out))


if __name__ == "__main__":
    main()
