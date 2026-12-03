#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""盘中实时采集：按秒轮询通达信快照，把当日分时逐分钟补齐。

本地 TQ 模式当天分钟线不落盘（官方文档：普通 Level2 需非交易时间下载对齐），
所以当天走势只能靠"实时采样"重建——这和通达信客户端自己画分时是同一原理。

用法：
    python live_collect.py 002771                  # 每 3 秒采一次，直到 15:00 收盘
    python live_collect.py 002771 000001 --interval 2
    python live_collect.py 002771 --once           # 只采一个点
"""
from __future__ import annotations

import argparse
import sys
import time
from datetime import datetime

from tdxquant_source import TdxSource, normalize_code

CLOSE_HHMM = 1502  # 15:02 之后不再采样（留出收盘集合竞价的收尾）


def market_open(now: datetime | None = None) -> bool:
    now = now or datetime.now()
    if now.weekday() >= 5:
        return False
    hm = now.hour * 100 + now.minute
    return (915 <= hm <= 1132) or (1258 <= hm <= CLOSE_HHMM)


def main() -> int:
    ap = argparse.ArgumentParser(description="通达信盘中分时实时采集")
    ap.add_argument("codes", nargs="+", help="股票代码，如 002771")
    ap.add_argument("--interval", type=float, default=3.0, help="采样间隔秒，默认 3")
    ap.add_argument("--until", default="", help="停止时间 HH:MM，默认 15:02")
    ap.add_argument("--once", action="store_true", help="只采一个点就退出")
    ap.add_argument("--quiet", action="store_true", help="静默模式")
    a = ap.parse_args()

    codes = [normalize_code(c) for c in a.codes]
    until_hm = CLOSE_HHMM
    if a.until:
        hh, mm = a.until.split(":")
        until_hm = int(hh) * 100 + int(mm)

    src = TdxSource()
    src.connect()

    def log(msg: str) -> None:
        if not a.quiet:
            print("[%s] %s" % (datetime.now().strftime("%H:%M:%S"), msg), flush=True)

    log("开始采集 %s，间隔 %.1fs，停止时间 %02d:%02d"
        % ("、".join(codes), a.interval, until_hm // 100, until_hm % 100))

    n = 0
    last_minute = ""
    try:
        while True:
            now = datetime.now()
            hm = now.hour * 100 + now.minute
            if not a.once and not market_open(now):
                log("非交易时段，采集结束")
                break
            if not a.once and hm >= until_hm and now.second > 2:
                log("到达停止时间，采集结束")
                break

            for code in codes:
                try:
                    rec = src.record_live(code)
                    n += 1
                    cur_min = now.strftime("%H:%M")
                    if cur_min != last_minute and rec:
                        last_minute = cur_min
                        log("%s %s 价 %.2f 均价 %.2f 累计 %.0f 手"
                            % (code, cur_min, rec["p"], rec["avg"], rec["vh"]))
                except Exception as e:  # 单只失败不影响其他
                    log("%s 采集失败 %s" % (code, repr(e)[:80]))
            if a.once:
                break
            time.sleep(max(0.5, a.interval))
    except KeyboardInterrupt:
        log("收到中断，退出")
    finally:
        log("共采样 %d 次" % n)
        src.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
