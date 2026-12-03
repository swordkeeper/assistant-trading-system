# -*- coding: utf-8 -*-
"""通达信数据源采集: 全市场股票列表 + 近50个日K + 概念板块成分"""
import json, time, random, threading, sys, os

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(BASE, "data")
REPORTS = os.path.join(BASE, "reports")
for _d in (DATA, REPORTS):
    os.makedirs(_d, exist_ok=True)
from pytdx.hq import TdxHq_API

OUT_DIR = DATA
N_THREADS = 4

HOSTS = [
    ("119.147.212.81", 7709), ("115.238.90.165", 7709), ("218.108.98.244", 7709),
    ("218.75.126.9", 7709), ("124.160.88.183", 7709), ("60.12.136.250", 7709),
    ("115.238.56.198", 7709), ("180.153.18.170", 7709), ("180.153.18.171", 7709),
    ("202.108.253.130", 7709), ("202.108.253.131", 7709), ("114.80.63.12", 7709),
    ("114.80.63.35", 7709), ("180.153.39.51", 7709), ("106.14.201.131", 7709),
    ("180.166.57.34", 7709), ("61.135.142.73", 7709), ("119.97.185.59", 7709),
]

def connect():
    hosts = HOSTS[:]
    random.shuffle(hosts)
    for ip, port in hosts:
        api = TdxHq_API()
        try:
            if api.connect(ip, port, time_out=6):
                return api, ip
        except Exception:
            continue
    raise RuntimeError("无法连接任何通达信行情服务器")

def get_all_stocks(api):
    stocks = []
    for market in (0, 1):
        cnt = api.get_security_count(market)
        start = 0
        while start < cnt:
            lst = api.get_security_list(market, start)
            if not lst:
                break
            for s in lst:
                code = s["code"]
                pre = code[:2]
                if market == 1 and pre in ("60", "68"):
                    pass
                elif market == 0 and pre in ("00", "30"):
                    pass
                else:
                    continue
                name = s["name"].strip()
                # 剔除 ST / 退市
                if "st" in name.lower() or "退" in name:
                    continue
                stocks.append({"c": code, "m": market, "n": name})
            start += 1000
    return stocks

def get_bars(api, m, code, count=50):
    out = []
    try:
        bars = api.get_security_bars(9, m, code, 0, count)  # 9=日线,不复权
    except Exception:
        return None
    if bars:
        for b in bars:
            d = "%04d-%02d-%02d" % (b["year"], b["month"], b["day"])
            out.append([d, b["open"], b["close"], b["high"], b["low"], b["vol"], b["amount"]])
    return out

def worker(stocks, wid, log):
    api, ip = connect()
    log(f"[w{wid}] connected {ip}, {len(stocks)} stocks")
    fp = open(f"{OUT_DIR}/tdx_bars_{wid}.jsonl", "w", encoding="utf-8")
    done = 0
    for s in stocks:
        bars = get_bars(api, s["m"], s["c"])
        if bars is None:
            # 断线重连一次
            try:
                api.disconnect()
            except Exception:
                pass
            api, ip = connect()
            bars = get_bars(api, s["m"], s["c"])
        if bars:
            fp.write(json.dumps({"c": s["c"], "m": s["m"], "n": s["n"], "b": bars}, ensure_ascii=False) + "\n")
        done += 1
        if done % 200 == 0:
            fp.flush()
            log(f"[w{wid}] {done}/{len(stocks)}")
        time.sleep(0.02)
    fp.close()
    log(f"[w{wid}] DONE")

def main():
    logf = open(f"{OUT_DIR}/tdx_fetch.log", "a", encoding="utf-8")
    def log(msg):
        print(msg)
        logf.write(msg + "\n")
        logf.flush()

    api, ip = connect()
    log(f"主连接: {ip}")
    stocks = get_all_stocks(api)
    log(f"股票总数(已剔除ST/退): {len(stocks)}")

    # 上证指数 -> 交易日历
    idx = api.get_index_bars(9, 1, "999999", 0, 40)
    days = ["%04d-%02d-%02d" % (b["year"], b["month"], b["day"]) for b in idx]
    json.dump(days, open(f"{OUT_DIR}/tdx_days.json", "w"))
    log(f"交易日历: {days[0]} ~ {days[-1]} 共{len(days)}日")

    # 概念板块成分 (block_gn.dat)
    try:
        gn = api.get_and_parse_block_info("block_gn.dat")
        json.dump(gn, open(f"{OUT_DIR}/tdx_gn.json", "w", encoding="utf-8"), ensure_ascii=False)
        log(f"通达信概念板块: {len(gn)} 个")
    except Exception as e:
        log(f"概念板块获取失败: {e}")

    try:
        api.disconnect()
    except Exception:
        pass

    # 多线程拉K线
    chunks = [stocks[i::N_THREADS] for i in range(N_THREADS)]
    threads = []
    for i, ch in enumerate(chunks):
        t = threading.Thread(target=worker, args=(ch, i, log))
        t.start()
        threads.append(t)
        time.sleep(0.5)
    for t in threads:
        t.join()
    log("ALL DONE")

if __name__ == "__main__":
    main()
