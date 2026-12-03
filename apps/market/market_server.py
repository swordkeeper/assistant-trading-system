# -*- coding: utf-8 -*-
"""每日行情分析 · 本地数据服务

数据源分层（页面会如实标注）:
  1) 指数实时快照: 已连接的同花顺金融数据 CLI (index.snapshot) —— 优先
  2) 分钟级分时 / 历史日线: 东方财富公开行情接口 —— CLI 未覆盖分钟级数据，降级补齐
  3) 实时快照兜底: 东方财富 push2 ulist

所有数据只在本地加工，不上传任何内容。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import traceback
import uuid
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

BASE = Path(__file__).resolve().parent
PORT = int(os.environ.get("MARKET_PORT", "8771"))
TZ = timezone(timedelta(hours=8))

# 展示顺序由用户指定：全A → 情绪 → 上证 → 深证 → 创业板 → 科创50
# 同花顺自有指数的页面名称按要求去掉「同花顺」三字
INDEXES = [
    {"key": "qa", "name": "全A指数", "code": "883421", "cli": "883421.TI", "ths": "bk_883421", "market": "沪深全A", "tag": "ALL-A", "color": "#3fd0c9", "kind": "ths"},
    {"key": "emo", "name": "情绪指数", "code": "883404", "cli": "883404.TI", "ths": "bk_883404", "market": "市场情绪", "tag": "MOOD", "color": "#ff8a5b", "kind": "ths"},
    {"key": "sh", "name": "上证指数", "code": "000001", "cli": "000001.SH", "secid": "1.000001", "ths": "hs_1A0001", "market": "沪市", "tag": "SH", "color": "#ff6b6b", "kind": "em"},
    {"key": "sz", "name": "深证成指", "code": "399001", "cli": "399001.SZ", "secid": "0.399001", "ths": "hs_399001", "market": "深市", "tag": "SZ", "color": "#5b9dff", "kind": "em"},
    {"key": "cyb", "name": "创业板指", "code": "399006", "cli": "399006.SZ", "secid": "0.399006", "ths": "hs_399006", "market": "创业板", "tag": "GEM", "color": "#b48cff", "kind": "em"},
    {"key": "kc", "name": "科创50", "code": "000688", "cli": "000688.SH", "secid": "1.000688", "ths": "hs_1B0688", "market": "科创板", "tag": "STAR", "color": "#e3b341", "kind": "em"},
]
KEYS = {i["key"]: i for i in INDEXES}

UA = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
    "Referer": "https://quote.eastmoney.com/",
}

_cache: dict = {}
_lock = threading.Lock()
_bootstrap_lock = threading.Lock()
_bootstrap_written_at = 0.0


def log(msg: str) -> None:
    print("[market] " + msg, flush=True)


def now_bj() -> datetime:
    return datetime.now(TZ)


def today_str() -> str:
    return now_bj().strftime("%Y-%m-%d")


def cached(key: str, ttl: float, fn):
    with _lock:
        hit = _cache.get(key)
        if hit and time.time() - hit[0] < ttl:
            return hit[1]
    try:
        val = fn()
    except Exception as e:
        with _lock:
            hit = _cache.get(key)
        if hit:
            log("stale cache used for %s (%s)" % (key, e))
            return hit[1]
        raise
    with _lock:
        _cache[key] = (time.time(), val)
    return val


# 磁盘兜底：本机代理偶发断流时，用上一次成功取到的真实历史数据，绝不编造
DISK_CACHE = BASE / "cache_store.json"
_disk_lock = threading.Lock()
_disk_written: dict = {}


def disk_get(key: str):
    try:
        if not DISK_CACHE.is_file():
            return None
        j = json.loads(DISK_CACHE.read_text(encoding="utf-8"))
        hit = j.get(key)
        return hit.get("data") if isinstance(hit, dict) else None
    except Exception:
        return None


def disk_set(key: str, val, throttle: float = 0):
    now = time.time()
    if throttle and now - _disk_written.get(key, 0) < throttle:
        return
    with _disk_lock:
        try:
            j = json.loads(DISK_CACHE.read_text(encoding="utf-8")) if DISK_CACHE.is_file() else {}
        except Exception:
            j = {}
        j[key] = {"ts": now, "data": val}
        try:
            DISK_CACHE.write_text(json.dumps(j, ensure_ascii=False), encoding="utf-8")
            _disk_written[key] = now
        except Exception as e:
            log("disk cache write failed: %s" % e)


_SESSION = None


def http_body(url: str, timeout: float = 10.0, retry: int = 4, headers=None) -> str:
    # 东方财富对 urllib 默认握手会断连；本机代理偶发断流，直连 -> 代理 -> 系统 curl 三通道
    import requests
    global _SESSION
    if _SESSION is None:
        _SESSION = requests.Session()
        _SESSION.trust_env = False
        _SESSION.headers.update(UA)
    h = headers or UA
    last = None
    for attempt in range(retry):
        try:
            resp = requests.get(url, headers=h, timeout=timeout) if headers else _SESSION.get(url, timeout=timeout)
            resp.raise_for_status()
            return resp.text
        except Exception as e:
            last = e
            if attempt >= 1:
                try:
                    resp = requests.get(url, headers=h, timeout=timeout)
                    resp.raise_for_status()
                    return resp.text
                except Exception:
                    pass
                try:
                    curl = shutil.which("curl")
                    if curl:
                        proc = subprocess.run(
                            [curl, "-s", "--compressed", "--max-time", str(int(timeout)),
                             "-H", "User-Agent: " + h["User-Agent"],
                             "-H", "Referer: " + h.get("Referer", ""), url],
                            capture_output=True, timeout=timeout + 4)
                        body = proc.stdout.decode("utf-8", "replace").strip()
                        if body and "<html" not in body[:200].lower() and "502 bad gateway" not in body[:200].lower():
                            return body
                except Exception:
                    pass
            time.sleep(0.4 * (attempt + 1))
    raise last  # type: ignore


def http_json(url: str, timeout: float = 10.0, retry: int = 4, headers=None):
    return json.loads(http_body(url, timeout, retry, headers))


# ---------------------------------------------------------------- 数据源 1: 同花顺 CLI

def cli_snapshot():
    exe = shutil.which("hithink-finance")
    if not exe:
        raise RuntimeError("hithink-finance CLI not found")
    args = [exe, "index", "snapshot", "--thscodes",
            ",".join(i["cli"] for i in INDEXES), "--format", "json"]
    shell_needed = exe.lower().endswith((".cmd", ".bat"))
    cmd = subprocess.list2cmdline(args) if shell_needed else args
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30,
                          encoding="utf-8", errors="replace", shell=shell_needed)
    raw = (proc.stdout or "").strip()
    a, b = raw.find("{"), raw.rfind("}")
    if a < 0 or b < 0:
        raise RuntimeError("CLI returned no json")
    j = json.loads(raw[a:b + 1])
    if not j.get("ok"):
        raise RuntimeError("CLI error: %s" % j.get("error", {}).get("message"))
    data = j["data"]
    by_code = {x["thscode"]: x for x in data.get("item", [])}
    out = {}
    for idx in INDEXES:
        x = by_code.get(idx["cli"])
        if not x:
            continue
        out[idx["key"]] = {
            "price": float(x["last_price"]),
            "pct": float(x["price_change_ratio_pct"]),
            "change": float(x["price_change"]),
            "pre": float(x["prev_price"]),
            "open": float(x["open_price"]),
            "high": float(x["high_price"]),
            "low": float(x["low_price"]),
            # CLI volume 单位是股，统一换算成手
            "volume": float(x["volume"]) / 100.0,
            "amount": float(x["turnover"]),
        }
    if len(out) < 4:
        raise RuntimeError("CLI snapshot incomplete")
    ts = data.get("timestamp")
    qt = datetime.fromtimestamp(ts / 1000, TZ).strftime("%Y-%m-%d %H:%M:%S") if ts else now_bj().strftime("%Y-%m-%d %H:%M:%S")
    return out, qt, "同花顺金融数据 CLI · index.snapshot", True


# ---------------------------------------------------------------- 数据源 2: 东方财富

def em_snapshot():
    em_idx = [i for i in INDEXES if i["kind"] == "em"]
    secids = ",".join(i["secid"] for i in em_idx)
    url = ("https://push2.eastmoney.com/api/qt/ulist.np/get?fltt=2&invt=2&secids=" + secids +
           "&fields=f2,f3,f4,f5,f6,f12,f14,f15,f16,f17,f18,f124")
    j = http_json(url)
    rows = ((j.get("data") or {}).get("diff") or [])
    by_code = {str(x.get("f12")): x for x in rows}
    out = {}
    for idx in em_idx:
        x = by_code.get(idx["code"])
        if not x:
            continue
        def num(k, default=0.0):
            v = x.get(k)
            return float(v) if isinstance(v, (int, float)) else default
        out[idx["key"]] = {
            "price": num("f2"), "pct": num("f3"), "change": num("f4"),
            "pre": num("f18"), "open": num("f17"), "high": num("f15"), "low": num("f16"),
            "volume": num("f5"), "amount": num("f6"),  # 手 / 元
        }
    if len(out) != len(em_idx):
        raise RuntimeError("EM snapshot incomplete")
    qt = now_bj().strftime("%Y-%m-%d %H:%M:%S")
    return out, qt, "东方财富行情接口 · push2 ulist（备用源）", False


def get_snapshot():
    def work():
        try:
            return cli_snapshot()
        except Exception as e:
            log("CLI snapshot unavailable -> fallback (%s)" % e)
            return em_snapshot()
    return cached("snapshot", 15, work)


def em_daily(idx):
    tail = ("?secid=" + idx["secid"] + "&klt=101&fqt=0&lmt=140&end=20500101"
            "&fields1=f1,f2,f3,f4,f5,f6&fields2=f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61")
    rows = []
    for host in ("https://push2his.eastmoney.com", "https://push2.eastmoney.com", "http://push2his.eastmoney.com"):
        try:
            cand = ((http_json(host + "/api/qt/stock/kline/get" + tail, retry=2).get("data") or {}).get("klines") or [])
            if cand:
                rows = cand
                break
        except Exception:
            continue
    if not rows:
        raise RuntimeError("EM daily empty for " + idx["key"])
    out = {}
    for row in rows:
        p = row.split(",")
        if len(p) < 10:
            continue
        try:
            out[p[0]] = {
                "open": float(p[1]), "close": float(p[2]), "high": float(p[3]), "low": float(p[4]),
                "volume": float(p[5]), "amount": float(p[6]),
                "amplitude": float(p[7]), "pct": float(p[8]), "change": float(p[9]),
            }
        except (ValueError, IndexError):
            continue
    if not out:
        raise RuntimeError("EM daily empty for " + idx["key"])
    return out


def cli_daily(idx):
    """同花顺自有指数(883421/883404)的历史日线：CLI index.history，涨跌幅由相邻收盘价计算"""
    exe = shutil.which("hithink-finance")
    if not exe:
        raise RuntimeError("hithink-finance CLI not found")
    now = now_bj()
    start_ms = int((now - timedelta(days=420)).timestamp() * 1000)
    end_ms = int(now.timestamp() * 1000)
    args = [exe, "index", "history", "--thscode", idx["cli"],
            "--start-ms", str(start_ms), "--end-ms", str(end_ms), "--format", "json"]
    shell_needed = exe.lower().endswith((".cmd", ".bat"))
    cmd = subprocess.list2cmdline(args) if shell_needed else args
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30,
                          encoding="utf-8", errors="replace", shell=shell_needed)
    raw = (proc.stdout or "").strip()
    a, b = raw.find("{"), raw.rfind("}")
    j = json.loads(raw[a:b + 1])
    if not j.get("ok"):
        raise RuntimeError("CLI index.history failed")
    items = (j.get("data") or {}).get("item") or []
    out, prev = {}, None
    for x in items:
        date = datetime.fromtimestamp(float(x["date_ms"]) / 1000, TZ).strftime("%Y-%m-%d")
        close = float(x["close_price"])
        high = float(x["high_price"])
        low = float(x["low_price"])
        op = float(x["open_price"])
        if prev:
            pct = (close - prev) / prev * 100
            change = close - prev
            amp = (high - low) / prev * 100
        else:
            pct, change, amp = 0.0, 0.0, (high - low) / close * 100 if close else 0.0
        out[date] = {
            "open": op, "close": close, "high": high, "low": low,
            "volume": float(x["volume"]) / 100.0, "amount": float(x["turnover"]),
            "amplitude": amp, "pct": pct, "change": change,
        }
        prev = close
    if not out:
        raise RuntimeError("CLI daily empty for " + idx["key"])
    return out


def get_daily(idx):
    """日K只需每天更新一次：优先用本机缓存，避免每次刷新都去撞已断流的东财接口"""
    key = "daily:" + idx["key"]
    with _lock:
        hit = _cache.get(key)
    if hit and time.time() - hit[0] < 1800:
        return hit[1]
    stale = disk_get(key)
    if isinstance(stale, dict) and len(stale) > 30 and today_str() in stale:
        with _lock:
            _cache[key] = (time.time(), stale)
        return stale
    fn = (lambda: cli_daily(idx)) if idx["kind"] == "ths" else (lambda: em_daily(idx))
    try:
        val = cached(key, 1800, fn)
        disk_set(key, val, throttle=60)
        return val
    except Exception as e:
        if isinstance(stale, dict) and stale:
            log("disk daily cache used for %s (%s)" % (idx["key"], e))
            with _lock:
                _cache[key] = (time.time(), stale)
            return stale
        raise


def em_trends(idx):
    url = ("https://push2his.eastmoney.com/api/qt/stock/trends2/get?secid=" + idx["secid"] +
           "&fields1=f1,f2,f3,f4,f5,f6,f7,f8"
           "&fields2=f51,f52,f53,f54,f55,f56,f57,f58&ndays=5&iscr=0&iscca=0")
    j = http_json(url, timeout=8, retry=2)
    rows = ((j.get("data") or {}).get("trends") or [])
    by_date = {}
    for row in rows:
        p = row.split(",")
        if len(p) < 7:
            continue
        dt = p[0].split(" ")
        if len(dt) < 2:
            continue
        try:
            price = float(p[2])
            if price <= 0:
                continue
            item = {"t": dt[1][:5], "p": price, "v": float(p[5]), "a": float(p[6])}
            if len(p) > 7:
                item["avg"] = float(p[7])
            by_date.setdefault(dt[0], []).append(item)
        except (ValueError, IndexError):
            continue
    return by_date


THS_HEADERS = {"User-Agent": UA["User-Agent"], "Referer": "https://d.10jqka.com.cn/"}


def ths_trends(idx):
    """同花顺自有指数当日分时（v6/time/bk_xxx）：HHMM,价,分钟成交额(元),?,分钟成交量(股)"""
    url = "https://d.10jqka.com.cn/v6/time/%s/last.js" % idx["ths"]
    raw = http_body(url, timeout=7, retry=2, headers=THS_HEADERS)
    a, b = raw.find("{"), raw.rfind("}")
    j = json.loads(raw[a:b + 1])
    d = j[list(j.keys())[0]]
    rd = str(d.get("date") or "")
    if len(rd) != 8:
        raise RuntimeError("ths trend missing date")
    date = rd[:4] + "-" + rd[4:6] + "-" + rd[6:8]
    arr = []
    for seg in (d.get("data") or "").split(";"):
        p = seg.split(",")
        if len(p) < 5:
            continue
        try:
            price, amount, vol = float(p[1]), float(p[2]), float(p[4]) / 100.0
        except (ValueError, IndexError):
            continue
        hm = p[0].strip()
        if len(hm) != 4 or price <= 0:
            continue
        arr.append({"t": hm[:2] + ":" + hm[2:], "p": price, "v": vol, "a": amount})
    return {date: arr}


BREADTH_QUERY = ("/api/qt/ulist.np/get?fltt=2"
                 "&secids=1.000001,0.399001,0.899050&fields=f12,f14,f104,f105,f106")
# push2 主域名经常 RemoteDisconnected，把实测稳定的 push2his 放首位
BREADTH_HOSTS = ["https://push2his.eastmoney.com", "https://push2delay.eastmoney.com",
                 "https://push2.eastmoney.com"]


def em_breadth():
    """全市场涨跌家数：沪市 + 深市 + 北交所，东财 f104/f105/f106 官方统计；主域名断流时自动换备用域名"""
    last = None
    for host in BREADTH_HOSTS:
        try:
            j = http_json(host + BREADTH_QUERY, timeout=4, retry=1)
            rows = ((j.get("data") or {}).get("diff") or [])
            up = down = flat = 0
            markets = []
            for x in rows:
                u, d, f = x.get("f104"), x.get("f105"), x.get("f106")
                if not all(isinstance(v, (int, float)) for v in (u, d, f)):
                    continue
                up += u
                down += d
                flat += f
                markets.append({"name": x.get("f14", ""), "up": int(u),
                                "down": int(d), "flat": int(f)})
            if markets:
                return {"up": int(up), "down": int(down), "flat": int(flat),
                        "total": int(up + down + flat), "markets": markets}
            raise RuntimeError("breadth empty")
        except Exception as e:
            last = e
    raise last  # type: ignore


_breadth_cooldown = 0.0


def get_breadth():
    """涨跌家数：东财 f104/f105/f106 优先（含北交所、有平盘）。
    东财偶发断流，一旦失败 90 秒内直接走开盘啦实时兜底，避免每次刷新都卡十几秒；
    两者都拿不到才沿用同一交易日的本机缓存，不跨日复用"""
    global _breadth_cooldown
    if time.time() >= _breadth_cooldown:
        try:
            val = cached("breadth", 20, em_breadth)
            disk_set("breadth", {"date": today_str(), "value": val})
            return val
        except Exception as e:
            _breadth_cooldown = time.time() + 90
            log("em breadth unavailable (%s), kpl realtime fallback for 90s" % e)
    try:
        rt = kpl_breadth_realtime()
        if rt:
            disk_set("breadth", {"date": today_str(), "value": rt})
            return rt
    except Exception as e:
        log("kpl realtime breadth unavailable (%s)" % e)
    hit = disk_get("breadth")
    if isinstance(hit, dict) and hit.get("date") == today_str() and isinstance(hit.get("value"), dict):
        log("disk breadth cache used")
        return hit["value"]
    raise RuntimeError("涨跌家数暂时取不到")


# ---------------------------------------------------------------- 历史涨跌家数（开盘啦）
# 东方财富 f104/f105/f106 只有当日快照，历史序列改用开盘啦 HisHomeDingPan（沪深京 A 股口径）
KPL_HIST_URL = "https://apphis.longhuvip.com/w1/api/index.php"
KPL_RT_URL = "https://apphwhq.longhuvip.com/w1/api/index.php"
KPL_PARAMS = {"apiv": "w42", "PhoneOSNew": "1", "VerSion": "5.21.0.2"}
KPL_HEADERS = {
    "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
    "User-Agent": "Dalvik/2.1.0 (Linux; U; Android 9; SHARK PRS-A0 Build/PQ3A.190605.01141736)",
    "Connection": "Keep-Alive", "Accept-Encoding": "gzip",
}
_kpl_session = None
_kpl_lock = threading.Lock()


def kpl_post(url: str, extra: dict, timeout: float = 8.0, retry: int = 2):
    global _kpl_session
    with _kpl_lock:
        if _kpl_session is None:
            import requests
            _kpl_session = requests.Session()
            _kpl_session.trust_env = False
            _kpl_session.headers.update(KPL_HEADERS)
    data = {"PhoneOSNew": "1", "DeviceID": str(uuid.uuid4()),
            "VerSion": "5.21.0.2", "apiv": "w42"}
    data.update(extra)
    last = None
    for attempt in range(retry):
        try:
            r = _kpl_session.post(url, params=KPL_PARAMS, data=data, timeout=timeout)
            r.raise_for_status()
            return r.json()
        except Exception as e:
            last = e
            time.sleep(0.2 * (attempt + 1))
    raise last  # type: ignore


def kpl_num(v):
    """开盘啦把家数返回成字符串（'765'），统一转成整数；空值返回 None"""
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return int(v)
    try:
        return int(float(str(v).strip()))
    except (ValueError, TypeError):
        return None


def kpl_breadth_day(date: str):
    j = kpl_post(KPL_HIST_URL, {"Day": date, "a": "HisZhangFuDetail", "c": "HisHomeDingPan"})
    info = j.get("info") or {}
    up, down = kpl_num(info.get("SZJS")), kpl_num(info.get("XDJS"))
    if up is None or down is None:
        return None
    flat = kpl_num(info.get("0"))
    return {"date": j.get("date") or date, "up": up, "down": down, "flat": flat,
            "total": up + down + (flat or 0),
            "source": "开盘啦 HisHomeDingPan"}


def kpl_breadth_realtime():
    j = kpl_post(KPL_RT_URL, {"a": "MoodNumCount", "c": "MarketMood"})
    info = j.get("list") or {}
    up, down = kpl_num(info.get("SZJS")), kpl_num(info.get("XDJS"))
    if up is None or down is None:
        return None
    return {"up": up, "down": down, "flat": None, "total": up + down,
            "source": "开盘啦 MarketMood（实时）"}


def get_breadth_history(dates):
    """已收盘交易日的涨跌家数不会变，按日落盘缓存；取不到的日子留空，不编数"""
    store = disk_get("breadth_history") or {}
    if not isinstance(store, dict):
        store = {}
    need = [d for d in dates if d not in store]
    if need:
        def fetch(d):
            try:
                return d, kpl_breadth_day(d)
            except Exception as e:
                log("kpl breadth error %s (%s)" % (d, e))
                return d, None

        with ThreadPoolExecutor(max_workers=6) as pool:
            for d, val in pool.map(fetch, need):
                if val:
                    store[d] = val
                else:
                    log("kpl breadth unavailable %s" % d)
        disk_set("breadth_history", store, throttle=20)
    out = []
    for d in dates:
        v = store.get(d)
        if v and v.get("total") is None:   # 旧缓存没有 total 字段，就地补齐
            v = dict(v)
            v["total"] = v["up"] + v["down"] + (v.get("flat") or 0)
            store[d] = v
        out.append(v)
    return out


# ---------------------------------------------------------------- 涨停 / 跌停 / 一字 / 炸板（东财涨跌停池）
# 涨跌停池接口支持指定历史交易日（date=YYYYMMDD），当日即实时池；四个口径同源，历史与今日不会打架
EM_POOL_BASE = "https://push2ex.eastmoney.com/"
EM_POOL_UT = "ut=7eea3edcaed734bea9cbfc24409ed989"
POOL_HEADERS = {
    "User-Agent": UA["User-Agent"],
    "Referer": "https://quote.eastmoney.com/",
    "Accept": "*/*",
}


def em_pool(endpoint: str, compact_date: str, sort: str = "fbt%3Aasc"):
    """返回 list（可以为空 = 当日真的 0 家）；None = 取数失败，避免把失败显示成 0"""
    url = "%s%s?%s&dpt=wz.ztzt&Pageindex=0&pagesize=500&sort=%s&date=%s" % (
        EM_POOL_BASE, endpoint, EM_POOL_UT, sort, compact_date)
    try:
        j = http_json(url, timeout=10, headers=POOL_HEADERS)
    except Exception as e:
        log("limit pool %s %s failed (%s)" % (endpoint, compact_date, e))
        return None
    data = j.get("data")
    if not isinstance(data, dict):
        return None
    return data.get("pool") or []


def _pool_rows(items, kind: str):
    """池子明细压成前端好用的短字段：c 代码 / n 名称 / p 价格 / z 涨跌幅 / b 板块，
    kind: zt 涨停（多 l=连板数）、dt 跌停（多 d=连续跌停天数）、zb 炸板（多 k=炸板次数）"""
    rows = []
    for x in items or []:
        try:
            price = round((x.get("p") or 0) / 1000.0, 2)
        except Exception:
            price = None
        try:
            pct = round(float(x.get("zdp") or 0), 2)
        except Exception:
            pct = None
        row = {"c": str(x.get("c") or ""), "n": x.get("n") or "", "p": price, "z": pct,
               "b": x.get("hybk") or ""}
        if kind == "zt":
            row["l"] = x.get("lbc") or 1
        elif kind == "dt":
            row["d"] = x.get("days") or 1
        elif kind == "zb":
            row["k"] = x.get("zbc") or 1
        rows.append(row)
    return rows


def limit_day(date: str):
    """涨停 / 跌停 / 炸板 / 一字板家数 + 四类个股名单。
    一字板口径：集合竞价即封涨停且全天未开板（首次封板 09:25、炸板次数 0），是最严格的一字板定义"""
    compact = date.replace("-", "")
    zt = em_pool("getTopicZTPool", compact)
    dt = em_pool("getTopicDTPool", compact, "fund%3Aasc")
    zb = em_pool("getTopicZBPool", compact)
    if zt is None or dt is None or zb is None:
        return None
    if not zt and not dt and not zb:
        # 三个池同时为空几乎不可能是真实行情，按「该日数据源未提供」处理，避免把缺失画成 0 家
        return None
    yz_items = [x for x in zt if x.get("fbt") == 92500 and x.get("zbc") == 0]
    # 涨停按连板数从高到低（同板数按首封时间），跌停按连续跌停天数从高到低，龙头排前面
    zt_sorted = sorted(zt, key=lambda x: (-(x.get("lbc") or 1), x.get("fbt") or 235959))
    yz_sorted = sorted(yz_items, key=lambda x: (-(x.get("lbc") or 1), x.get("fbt") or 235959))
    dt_sorted = sorted(dt, key=lambda x: (-(x.get("days") or 1), -(x.get("fund") or 0)))
    names = {"zt": _pool_rows(zt_sorted, "zt"), "dt": _pool_rows(dt_sorted, "dt"),
             "yz": _pool_rows(yz_sorted, "zt"), "zb": _pool_rows(zb, "zb")}
    return {"date": date, "zt": len(zt), "dt": len(dt), "zb": len(zb), "yz": len(yz_items),
            "names": names,
            "source": "东方财富涨停池 / 跌停池 / 炸板池"}


LIMIT_NAMES_KEEP = 40


def names_put(date: str, names: dict) -> None:
    """个股名单单独落盘（只留最近 40 个交易日），避免把长名单塞进家数缓存"""
    if not names:
        return
    store = disk_get("limit_names") or {}
    if not isinstance(store, dict):
        store = {}
    store[date] = names
    if len(store) > LIMIT_NAMES_KEEP:
        for k in sorted(store)[:len(store) - LIMIT_NAMES_KEEP]:
            store.pop(k, None)
    disk_set("limit_names", store, throttle=10)


def get_limit_history(dates):
    """已收盘交易日按日落盘缓存；取不到的日子留 None，不插值、不补 0"""
    store = disk_get("limit_history") or {}
    if not isinstance(store, dict):
        store = {}
    need = [d for d in dates if d not in store]
    if need:
        def fetch(d):
            try:
                return d, limit_day(d)
            except Exception as e:
                log("limit pool error %s (%s)" % (d, e))
                return d, None

        with ThreadPoolExecutor(max_workers=6) as pool:
            for d, val in pool.map(fetch, need):
                # 取不到的日子记一个否定标记，避免每次刷新都重试一遍；有数据后会自然覆盖
                if val:
                    names_put(d, val.get("names"))
                    store[d] = {k: v for k, v in val.items() if k != "names"}
                else:
                    store[d] = {"na": True}
        disk_set("limit_history", store, throttle=15)
    out = []
    for d in dates:
        v = store.get(d)
        out.append(None if (not v or v.get("na")) else v)
    return out


def get_limit(date: str, live: bool = False):
    info = None
    if live:
        try:
            info = cached("limit_live:" + date, 20, lambda: limit_day(date))
        except Exception as e:
            log("limit live unavailable (%s)" % e)
    if info and info.get("names"):
        names_put(date, info["names"])
    if info is None:
        vals = get_limit_history([date])
        info = vals[0] if vals else None
    if info is not None and not info.get("names"):
        # 老缓存 / 家数缓存里没有名单：单独补一次（历史日 300s、当日 20s），不改变任何统计口径
        store = disk_get("limit_names") or {}
        nm = store.get(date) if isinstance(store, dict) else None
        if not nm:
            try:
                full = cached("limit_full:" + date, 20 if live else 300, lambda: limit_day(date))
                nm = (full or {}).get("names")
            except Exception as e:
                log("limit names unavailable %s (%s)" % (date, e))
                nm = None
            if nm:
                names_put(date, nm)
        if nm:
            info = dict(info, names=nm)
    return info


def build_series(date, mode, trading_days, daily, total_amount, breadth, days, limit=None):
    """近 N 个交易日趋势：两市成交额（沪+深日K，今日用实时）+ 全市场涨跌家数（历史开盘啦，今日用东财实时）
    + 涨停 / 跌停 / 一字 / 炸板家数（东财涨跌停池，历史与今日同口径）"""
    days = max(3, min(120, int(days or 15)))
    end = trading_days.index(date) if date in trading_days else len(trading_days) - 1
    dates = trading_days[max(0, end - days + 1):end + 1]
    sh, sz = daily["sh"], daily["sz"]

    amount = []
    for d in dates:
        a = sh.get(d, {}).get("amount", 0) + sz.get(d, {}).get("amount", 0)
        amount.append({"date": d, "value": round(a, 0) if a > 0 else None,
                       "source": "东方财富日K（沪市 + 深市）"})

    is_live_today = mode == "live" and date == today_str()
    if is_live_today and amount:
        amount[-1]["value"] = round(total_amount, 0)
        amount[-1]["source"] = "指数实时快照（盘中累计）"
        amount[-1]["live"] = True

    hist_dates = dates[:-1] if is_live_today else dates
    hist = get_breadth_history(hist_dates)
    bseries = []
    for d, v in zip(hist_dates, hist):
        bseries.append({"date": d, "up": v["up"], "down": v["down"], "flat": v["flat"],
                        "source": v["source"]} if v else
                       {"date": d, "up": None, "down": None, "flat": None, "source": None})
    if is_live_today:
        if breadth:
            bseries.append({"date": date, "up": breadth["up"], "down": breadth["down"],
                            "flat": breadth["flat"], "source": "东方财富实时统计（与页首同源）", "live": True})
        else:
            try:
                rt = kpl_breadth_realtime()
            except Exception as e:
                log("kpl realtime unavailable (%s)" % e)
                rt = None
            bseries.append({"date": date, "up": rt["up"] if rt else None,
                            "down": rt["down"] if rt else None, "flat": None,
                            "source": "开盘啦 MarketMood（实时）" if rt else None, "live": True})

    # 涨停 / 跌停 / 一字 / 炸板：历史日与今日同源同口径
    lh = get_limit_history(hist_dates)
    lseries = []
    for d, v in zip(hist_dates, lh):
        lseries.append({"date": d, "zt": v["zt"], "dt": v["dt"], "yz": v["yz"], "zb": v["zb"],
                        "source": v["source"]} if v else
                       {"date": d, "zt": None, "dt": None, "yz": None, "zb": None, "source": None})
    if is_live_today:
        lseries.append({"date": date,
                        "zt": limit["zt"] if limit else None,
                        "dt": limit["dt"] if limit else None,
                        "yz": limit["yz"] if limit else None,
                        "zb": limit["zb"] if limit else None,
                        "source": "东方财富涨停池 / 跌停池 / 炸板池（当日实时）" if limit else None,
                        "live": True})

    return {
        "days": days, "dates": dates, "amount": amount, "breadth": bseries, "limit": lseries,
        "amount_source": "沪市 + 深市指数日K成交额相加；今日点为实时快照累计值",
        "breadth_source": ("历史交易日：开盘啦 HisHomeDingPan（沪深京 A 股口径）；今日点：东方财富实时统计"
                           if is_live_today else
                           "开盘啦 HisHomeDingPan（沪深京 A 股口径，所选区间全部交易日同口径）"),
        "limit_source": "东方财富涨停池 / 跌停池 / 炸板池；一字板 = 集合竞价即封涨停且全天未开板（首封 09:25、炸板 0 次）",
        "note": "三图的今日点都用发光实心圆标注；切到历史日期时高亮的是所选交易日。各图有独立纵轴，互不可直接比较。",
    }


_em_trends_cooldown = 0.0


def combined_trends(idx):
    """东财 trends2 负责近 5 日历史分时；同花顺 v6/time 负责当日分时。
    东财断流时熔断 90 秒，避免一轮请求把 4 个指数的失败重试串行叠成几十秒。"""
    global _em_trends_cooldown
    result = {}
    if idx["kind"] == "em" and idx.get("secid") and time.time() >= _em_trends_cooldown:
        try:
            result = em_trends(idx)
            _em_trends_cooldown = 0.0
        except Exception as e:
            _em_trends_cooldown = time.time() + 90
            log("em trends unavailable %s (%s), cooldown 90s" % (idx["key"], e))
    try:
        for d, arr in ths_trends(idx).items():
            if arr and (d not in result or not result[d]):
                result[d] = arr
    except Exception as e:
        log("ths trends unavailable %s (%s)" % (idx["key"], e))
    if not result:
        raise RuntimeError("no trends for " + idx["key"])
    return result


def trend_prior(idx):
    """合并本机所有分时缓存，较少的「只有当日」结果绝不覆盖已有的历史全日曲线"""
    prior = {}
    for pk in ("trends:" + idx["key"], "trends:hist:" + idx["key"], "trends:live:" + idx["key"]):
        v = disk_get(pk)
        if isinstance(v, dict):
            for d, arr in v.items():
                if arr and (d not in prior or len(arr) > len(prior[d])):
                    prior[d] = arr
    return prior


def get_trends(idx, need_history=False, date=None):
    """实时模式只取同花顺当日分时（快）；切历史交易日才去取东财近 5 日分时（慢且常断流）。
    已缓存该日全日分时则直接复用，既不等待也不丢弃历史曲线。"""
    key = "trends:" + ("hist:" if need_history else "live:") + idx["key"]
    prior = trend_prior(idx)
    if need_history and date and len(prior.get(date) or []) >= 100:
        return prior
    fn = (lambda: combined_trends(idx)) if need_history else (lambda: ths_trends(idx))
    try:
        fresh = cached(key, 900 if need_history else 20, fn)
    except Exception as e:
        log("disk trend cache used for %s (%s)" % (idx["key"], e))
        return prior or {}
    merged = dict(prior)
    for d, arr in fresh.items():
        if arr and (d not in merged or len(arr) >= len(merged[d])):
            merged[d] = arr
    with _lock:
        _cache[key] = (time.time(), merged)
    disk_set(key, merged, throttle=60)
    return merged


# ---------------------------------------------------------------- 组装

def market_status(now: datetime, is_trading_day: bool) -> str:
    if not is_trading_day:
        return "休市"
    hm = now.hour * 60 + now.minute
    if hm < 9 * 60 + 15:
        return "盘前"
    if hm < 9 * 60 + 30:
        return "集合竞价"
    if hm < 11 * 60 + 30:
        return "盘中"
    if hm < 13 * 60:
        return "午间休市"
    if hm < 15 * 60:
        return "盘中"
    return "已收盘"


def build_overview(requested: str | None = None, days: int = 15) -> dict:
    today = today_str()
    req = requested or today
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", req):
        req = today

    daily = {i["key"]: get_daily(i) for i in INDEXES}
    trading_days = sorted(daily["sh"].keys())

    if req in trading_days:
        date = req
        mode = "live" if req == today else "history"
    else:
        earlier = [d for d in trading_days if d <= req]
        date = earlier[-1] if earlier else trading_days[-1]
        mode = "fallback"

    if mode == "live":
        try:
            quotes, snap_time, snap_source, cli_ok = get_snapshot()
        except Exception as e:
            log("snapshot unavailable, using daily kline (%s)" % e)
            quotes, snap_time, snap_source, cli_ok = {}, now_bj().strftime("%Y-%m-%d %H:%M:%S"), "东方财富日K（快照接口暂不可用）", False
    else:
        # 历史交易日不调用实时快照，避免把当前时刻误标成历史数据的时点
        quotes, snap_time, snap_source, cli_ok = {}, date + " 15:00", "东方财富日K（收盘数据）", False

    is_today = date == today
    status = market_status(now_bj(), is_today and mode == "live") if mode == "live" else (
        "收盘回顾" if mode == "history" else "休市 · 最近交易日")

    # 全市场涨跌家数：当日走东财实时；历史交易日用开盘啦按日落盘的同口径数据
    breadth = None
    if mode == "live":
        try:
            breadth = get_breadth()
        except Exception as e:
            log("breadth unavailable (%s)" % e)
    else:
        try:
            hist_breadth = get_breadth_history([date])
            breadth = hist_breadth[0] if hist_breadth else None
        except Exception as e:
            log("breadth history unavailable (%s)" % e)

    # 涨停 / 跌停 / 一字 / 炸板家数（当日实时池，历史日同源可回溯）
    limit = get_limit(date, live=(mode == "live"))

    # 六个指数的分时并行取，某个域名抖动不会串行拖慢整页
    need_hist = mode != "live"

    def fetch_trend(one):
        try:
            return one["key"], get_trends(one, need_history=need_hist, date=date), False
        except Exception as e:
            log("trend unavailable %s (%s)" % (one["key"], e))
            return one["key"], {}, True

    trend_results, trend_failed_map = {}, {}
    with ThreadPoolExecutor(max_workers=6) as pool:
        for k, tm, failed in pool.map(fetch_trend, INDEXES):
            trend_results[k] = tm
            trend_failed_map[k] = failed

    indexes = []
    quote_time = snap_time
    for idx in INDEXES:
        k = idx["key"]
        trend_map = trend_results.get(k) or {}
        trend_failed = trend_failed_map.get(k, False)

        if mode == "live":
            q = quotes.get(k) or {}
            d = daily[k].get(date, {})
            price = q.get("price") or d.get("close") or 0.0
            pct = q.get("pct", d.get("pct", 0.0))
            change = q.get("change", d.get("change", 0.0))
            pre = q.get("pre") or (price - change)
            row = {
                "open": q.get("open", d.get("open", 0.0)),
                "high": q.get("high", d.get("high", 0.0)),
                "low": q.get("low", d.get("low", 0.0)),
                "volume": q.get("volume", d.get("volume", 0.0)),
                "amount": q.get("amount", d.get("amount", 0.0)),
                "amplitude": d.get("amplitude", 0.0),
            }
        else:
            d = daily[k].get(date, {})
            price = d.get("close", 0.0)
            pct = d.get("pct", 0.0)
            change = d.get("change", 0.0)
            pre = price - change
            row = {
                "open": d.get("open", 0.0), "high": d.get("high", 0.0), "low": d.get("low", 0.0),
                "volume": d.get("volume", 0.0), "amount": d.get("amount", 0.0),
                "amplitude": d.get("amplitude", 0.0),
            }

        trend = trend_map.get(date, [])
        trend_note = ""
        if not trend:
            if trend_failed:
                trend_note = "分时接口暂时未返回数据，请稍后刷新重试"
            elif idx["kind"] == "ths":
                trend_note = "该指数仅提供当日分时，历史日期不绘制分时曲线"
            else:
                trend_note = "该交易日分钟分时暂不可用（数据源断流或超出近 5 个交易日保留范围），此处不绘制分时曲线"
        elif mode == "live" and trend and k == "sh":
            quote_time = "%s %s" % (date, trend[-1]["t"])

        indexes.append({
            "key": k, "name": idx["name"], "code": idx["code"], "market": idx["market"],
            "tag": idx["tag"], "color": idx["color"],
            "price": round(price, 2), "pct": round(pct, 2), "change": round(change, 2),
            "pre": round(pre, 2),
            "open": round(row["open"], 2), "high": round(row["high"], 2), "low": round(row["low"], 2),
            "volume": round(row["volume"], 0),       # 手
            "amount": round(row["amount"], 0),       # 元
            "amplitude": round(row["amplitude"], 2),
            "trend": trend, "trend_note": trend_note,
        })

    sh = next(x for x in indexes if x["key"] == "sh")
    sz = next(x for x in indexes if x["key"] == "sz")
    total_amount = sh["amount"] + sz["amount"]
    total_volume = sh["volume"] + sz["volume"]
    series = build_series(date, mode, trading_days, daily, total_amount, breadth, days, limit)
    return {
        "ok": True,
        "requested_date": req, "date": date, "today": today, "mode": mode, "status": status,
        "generated_at": now_bj().strftime("%Y-%m-%d %H:%M:%S"),
        "quote_time": quote_time,
        "trading_days": trading_days[-120:],
        "source": {
            "snapshot": snap_source,
            "cli_verified": cli_ok,
            "daily": "东方财富日K（沪深指数） + 同花顺金融数据 CLI index.history（883421 / 883404）",
            "trend": "同花顺 v6/time（6 个指数当日分时） + 东方财富 trends2（沪深指数近 5 个交易日历史分时）",
            "breadth": "东方财富市场涨跌家数：沪市 + 深市 + 北交所（f104 / f105 / f106，多域名自动切换）",
            "series_amount": series["amount_source"],
            "series_breadth": series["breadth_source"],
            "series_limit": series["limit_source"],
            "limit": "东方财富涨停池 / 跌停池 / 炸板池（getTopicZTPool / getTopicDTPool / getTopicZBPool），支持按历史交易日回溯",
            "cache": "网络波动时，日线与分时沿用本机最近一次成功取到的真实数据，数据时点见页首",
            "note": ("6 个指数的实时快照优先取已连接的同花顺金融数据 CLI；CLI 未覆盖分钟级分时，沪深指数分时由东方财富补齐，自有指数分时由同花顺 v6/time 补齐"
                     if mode == "live" else
                     "历史交易日：收盘价 / 涨跌幅 / 成交量取自日K；沪深指数分时取自近 5 个交易日缓存，自有指数仅提供当日分时；全市场涨跌家数仅当日可得"),
        },
        "total": {
            "amount": round(total_amount, 0),
            "volume": round(total_volume, 0),
            "breadth": breadth,
            "limit": limit,
        },
        "series": series,
        "indexes": indexes,
    }


def write_bootstrap(force: bool = False) -> None:
    global _bootstrap_written_at
    with _bootstrap_lock:
        if not force and time.time() - _bootstrap_written_at < 60:
            return
        try:
            data = build_overview(today_str())
            payload = "window.__BOOTSTRAP__ = " + json.dumps(data, ensure_ascii=False, separators=(",", ":")) + ";\n"
            (BASE / "bootstrap.js").write_text(payload, encoding="utf-8")
            _bootstrap_written_at = time.time()
            log("bootstrap.js written (%s, %s)" % (data["date"], data["status"]))
        except Exception as e:
            log("bootstrap failed: %s" % e)
            traceback.print_exc()


class Handler(BaseHTTPRequestHandler):
    server_version = "DailyMarket/1.0"

    def log_message(self, fmt, *args):
        pass

    def _cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Cache-Control", "no-store")

    def _send(self, code: int, body: bytes, ctype: str):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self._cors()
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self._send(204, b"", "text/plain; charset=utf-8")

    def do_GET(self):
        u = urlparse(self.path)
        path = u.path
        if path == "/api/overview":
            q = parse_qs(u.query)
            date = (q.get("date") or [""])[0] or None
            try:
                days = int((q.get("days") or ["15"])[0])
            except (TypeError, ValueError):
                days = 15
            try:
                data = build_overview(date, days)
                if data["mode"] == "live":
                    threading.Thread(target=lambda: write_bootstrap(False), daemon=True).start()
                self._send(200, json.dumps(data, ensure_ascii=False).encode("utf-8"),
                           "application/json; charset=utf-8")
            except Exception as e:
                log("overview error: %s" % e)
                traceback.print_exc()
                self._send(200, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False).encode("utf-8"),
                           "application/json; charset=utf-8")
            return
        if path == "/api/health":
            self._send(200, json.dumps({"ok": True, "time": now_bj().strftime("%Y-%m-%d %H:%M:%S")}).encode("utf-8"),
                       "application/json; charset=utf-8")
            return
        name = "index.html" if path in ("/", "") else path.lstrip("/").split("?")[0]
        if ".." in name or name.startswith("/"):
            self._send(403, b"forbidden", "text/plain; charset=utf-8")
            return
        fp = BASE / name
        if not fp.is_file():
            self._send(404, b"not found", "text/plain; charset=utf-8")
            return
        ext = fp.suffix.lower()
        ctype = {".html": "text/html; charset=utf-8", ".js": "application/javascript; charset=utf-8",
                 ".css": "text/css; charset=utf-8", ".png": "image/png", ".svg": "image/svg+xml"}.get(ext, "application/octet-stream")
        self._send(200, fp.read_bytes(), ctype)


def serve():
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    log("serving http://127.0.0.1:%d/" % PORT)
    # 后台预热：让首个页面请求直接命中缓存
    threading.Thread(target=lambda: write_bootstrap(False), daemon=True).start()
    if os.environ.get("MARKET_NO_BROWSER") != "1":
        import webbrowser
        threading.Timer(1.2, lambda: webbrowser.open("http://127.0.0.1:%d/" % PORT)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


if __name__ == "__main__":
    if "--snapshot" in sys.argv:
        write_bootstrap(force=True)
        try:
            d = json.loads((BASE / "bootstrap.js").read_text(encoding="utf-8").split("=", 1)[1].strip().rstrip(";"))
            log("date=%s status=%s quote_time=%s total_amount=%.2f yi" %
                (d["date"], d["status"], d["quote_time"], d["total"]["amount"] / 1e8))
            for x in d["indexes"]:
                log("  %s %s %.2f %+.2f%% vol=%.2f yi shou amount=%.2f yi trend=%d" %
                    (x["name"], x["code"], x["price"], x["pct"], x["volume"] / 1e8, x["amount"] / 1e8, len(x["trend"])))
        except Exception as e:
            log("summary failed: %s" % e)
    else:
        if not (BASE / "bootstrap.js").is_file():
            write_bootstrap(force=True)
        serve()
