# -*- coding: utf-8 -*-
"""东方财富公开行情接口（分时）数据源

只用公开的 push2his / push2 接口，不需要账号、不需要客户端：
  · 当日分时（含集合竞价）：push2his/api/qt/stock/trends2/get  (ndays=1..5)
  · 历史某日分时（1 分钟）：push2his/api/qt/stock/kline/get    (klt=1)
  · 实时快照（兜底）：       push2/api/qt/stock/get

返回结构与 tdxquant_source.TdxSource.fenshi() 完全一致，模板可直接复用。
"""
from __future__ import annotations

import json
import re
import socket
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import urlencode

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))

from tdxquant_source import TdxError, axis_index, normalize_code  # noqa: E402


# ---- 强制 IPv4 ----
# push2his.eastmoney.com 的 DNS 会优先返回 IPv6（trafficmanager 的 AAAA），
# 本机 IPv6 出口不通时 requests/curl 会直接连超时，表现为"接口取数失败 curl empty"。
# 这里把连接族锁成 AF_INET，拿 A 记录即可稳定连通。
def _force_ipv4() -> None:
    """把 urllib3 的连接族锁成 AF_INET（只影响 requests 这条链路）。"""
    try:
        import urllib3.util.connection as _uc

        def _allowed_gai_family():
            return socket.AF_INET

        _uc.allowed_gai_family = _allowed_gai_family
    except Exception:  # noqa: BLE001
        pass


_force_ipv4()

UT = "fa5fd1943c7b386f172d6893dbfba10b"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")
REFERER = "https://quote.eastmoney.com/"
TRENDS = "https://push2his.eastmoney.com/api/qt/stock/trends2/get"
KLINE = "https://push2his.eastmoney.com/api/qt/stock/kline/get"
SNAP = "https://push2.eastmoney.com/api/qt/stock/get"
SUGGEST = "https://searchapi.eastmoney.com/api/suggest/get"


def secid(code: str) -> str:
    """002771 -> 0.002771 ; 600519 -> 1.600519 ; 8/4 开头按北交所"""
    c = normalize_code(code)
    num = c.split(".")[0]
    mk = c.split(".")[1]
    prefix = "1" if mk == "SH" else "0"
    return "%s.%s" % (prefix, num)


def _http_json(url: str, params: dict, timeout: float = 10.0) -> dict:
    """三通道取数：requests 直连 → 环境代理 → 系统 curl。

    东财对部分网络环境下 urllib/默认代理会直接断连，所以按顺序退让。
    """
    full = url + "?" + urlencode(params)
    last = None

    # ① requests 直连（绕开环境代理）
    try:
        import requests
        s = requests.Session()
        s.trust_env = False
        r = s.get(full, timeout=timeout, headers={"User-Agent": UA, "Referer": REFERER})
        if r.status_code == 200 and r.text.strip().startswith("{"):
            return r.json()
        last = "http %s" % r.status_code
    except Exception as e:  # noqa: BLE001
        last = repr(e)[:120]

    # ② requests 走系统代理
    try:
        import requests
        r = requests.get(full, timeout=timeout, headers={"User-Agent": UA, "Referer": REFERER})
        if r.status_code == 200 and r.text.strip().startswith("{"):
            return r.json()
        last = "http %s (proxy)" % r.status_code
    except Exception as e:  # noqa: BLE001
        last = repr(e)[:120]

    # ③ 系统 curl（-4 强制 IPv4；东财该域名 AAAA 记录常连不通）
    bases = ["push2his.eastmoney.com", "1.push2his.eastmoney.com",
             "82.push2his.eastmoney.com", "push2.eastmoney.com"]
    for host in bases:
        u2 = full.replace("push2his.eastmoney.com", host).replace(
            "push2.eastmoney.com/api/qt/stock/trends2", host + "/api/qt/stock/trends2")
        if host == "push2.eastmoney.com" and "push2his" in full:
            u2 = full.replace("push2his.eastmoney.com", host)
        try:
            out = subprocess.run(
                ["curl", "-4", "-sS", "-m", str(int(timeout)), "--noproxy", "*",
                 "-H", "User-Agent: " + UA, "-H", "Referer: " + REFERER, u2],
                capture_output=True, timeout=timeout + 5,
            )
            txt = out.stdout.decode("utf-8", "ignore").strip()
            if txt.startswith("{"):
                return json.loads(txt)
            last = "curl empty(%s)" % host
        except Exception as e:  # noqa: BLE001
            last = repr(e)[:120]

    raise TdxError("东财接口取数失败：%s（%s）" % (last, url))


def _f(x, default=0.0) -> float:
    try:
        v = float(x)
        return v
    except Exception:
        return default


class EmSource:
    """东方财富公开行情数据源（分时）"""

    backend = "eastmoney"
    client = "push2his.eastmoney.com"

    def __init__(self, **_kw):
        self._name_cache: dict[str, str] = {}

    # ---------------- 工具 ---------------- #
    @staticmethod
    def _parse_date(date: str | None) -> str:
        if not date:
            return datetime.now().strftime("%Y%m%d")
        d = str(date).replace("-", "").strip()
        if len(d) != 8 or not d.isdigit():
            raise TdxError("日期格式应为 YYYYMMDD 或 YYYY-MM-DD：%s" % date)
        return d

    @staticmethod
    def _axis(t: str) -> int | None:
        """'09:31' -> 1 ... '15:00' -> 240；'09:30'（竞价）-> 0"""
        return axis_index(t)

    # ---------------- 名称/代码联想 ---------------- #
    def suggest(self, kw: str, n: int = 10) -> list[dict]:
        """按股票名称、简称首字母或 6 位代码搜 A 股。

        东财的 suggest 接口自带拼音（"zgpa" → 中国平安），比自己维护一份
        全市场名称表省事，而且不会因为新增股票而过期。
        """
        kw = (kw or "").strip()
        if not kw:
            return []
        j = _http_json(SUGGEST, {
            "input": kw, "type": "14", "token": UT, "count": str(max(1, min(20, n))),
        }, timeout=6.0)
        rows = ((j or {}).get("QuotationCodeTable") or {}).get("Data") or []
        out, seen = [], set()
        for it in rows:
            code = str(it.get("Code") or "").strip()
            name = str(it.get("Name") or "").strip()
            typ = str(it.get("SecurityTypeName") or "")
            if not re.fullmatch(r"\d{6}", code) or not name:
                continue
            if typ not in ("沪A", "深A", "京A"):     # 排除 B 股/港股/基金/三板/期货
                continue
            if code in seen:
                continue
            seen.add(code)
            out.append({"code": code, "name": name})
            if len(out) >= n:
                break
        return out

    # ---------------- 全市场 A 股代码表（只读本地文件） ---------------- #
    # 代码↔名称基本不变，由独立的 update_stocks.py 偶尔手动更新一次即可。
    # 服务进程只读这份文件，不联网、不下载、不预热。
    STOCK_FILE = BASE / "data" / "stocks.json"

    def all_stocks(self) -> dict[str, str]:
        """返回 {6 位代码: 名称}；文件不存在/损坏时返回空表（前端退回名称联想）。"""
        try:
            j = json.loads(self.STOCK_FILE.read_text(encoding="utf-8"))
            return {c: n for c, n in (j.get("items") or [])
                    if isinstance(c, str) and re.fullmatch(r"\d{6}", c)}
        except Exception:
            return {}

    # ---------------- 当日/近几日分时 ---------------- #
    def trends(self, code: str, ndays: int = 1) -> dict:
        c = normalize_code(code)
        j = _http_json(TRENDS, {
            "secid": secid(c),
            "fields1": "f1,f2,f3,f4,f5,f6,f7,f8,f9,f10,f11,f12,f13",
            "fields2": "f51,f52,f53,f54,f55,f56,f57,f58",
            "iscr": "0", "ndays": str(max(1, min(5, ndays))), "ut": UT,
        })
        d = j.get("data")
        if not d:
            raise TdxError("东财 trends2 无数据：%s" % c)
        return {
            "name": d.get("name") or c,
            "code": d.get("code") or c.split(".")[0],
            "pre_close": _f(d.get("preClose")),
            "rows": d.get("trends") or [],
        }

    # ---------------- 历史某日 1 分钟 ---------------- #
    def day_kline(self, code: str, day: str) -> list[str]:
        c = normalize_code(code)
        j = _http_json(KLINE, {
            "secid": secid(c),
            "fields1": "f1,f2,f3,f4,f5,f6",
            "fields2": "f51,f52,f53,f54,f55,f56,f57",
            "klt": "1", "fqt": "0", "beg": day, "end": day, "ut": UT, "lmt": "600",
        })
        d = j.get("data") or {}
        kl = d.get("klines") or []
        # 东财 1 分钟 K 线只保留最近几天，且 beg/end 经常被忽略 → 必须再按日期过滤，
        # 否则会静默返回"今天"的数据冒充历史数据（之前踩过这个坑）
        return [r for r in kl if r.split(",")[0].replace("-", "")[:8] == day]

    # ---------------- 交易日列表 ---------------- #
    def recent_days(self, code: str, n: int = 10) -> list[str]:
        c = normalize_code(code)
        try:
            j = _http_json(KLINE, {
                "secid": secid(c),
                "fields1": "f1,f2,f3",
                "fields2": "f51,f53",
                "klt": "101", "fqt": "0", "beg": "0", "end": "20500101",
                "ut": UT, "lmt": str(max(n, 5)),
            }, timeout=8)
            kl = (j.get("data") or {}).get("klines") or []
            days = [r.split(",")[0].replace("-", "") for r in kl]
            return days[-n:][::-1]
        except Exception:  # noqa: BLE001
            return []

    # ---------------- 组装成分时结构 ---------------- #
    def fenshi(self, code: str, date: str | None = None, auto: bool = True) -> dict:
        c = normalize_code(code)
        want = self._parse_date(date)
        today = datetime.now().strftime("%Y%m%d")

        # 先看 near-day 接口覆盖不覆盖这一天（近 5 个交易日）
        tr = self.trends(c, 5)
        rows = tr["rows"]
        pts_raw = []
        hit = False
        for r in rows:
            parts = r.split(",")
            if len(parts) < 7:
                continue
            ts = parts[0]
            if ts.replace("-", "")[:8] != want:
                continue
            hit = True
            pts_raw.append(parts)

        source_note = ""
        if not hit:
            if want == today:
                raise TdxError("%s 今日暂无分时数据（未开盘或停牌）" % c)
            # 历史日期走 1 分钟 K 线
            kl = self.day_kline(c, want)
            if not kl:
                raise TdxError("%s 在 %s 没有分时数据：东财逐笔分时只覆盖最近 5 个交易日，"
                               "更早的日期请用 --source tdx（本地通达信历史分钟线是完整的）" % (c, want))
            rows = kl
            source_note = "历史分时取自东财 1 分钟 K 线"
        else:
            rows = [r for r in rows if r.split(",")[0].replace("-", "")[:8] == want]

        points = []
        cum_vol = cum_amt = 0.0
        for r in rows:
            p = r.split(",")
            ts = p[0]                                   # 2026-12-02 09:30
            hhmm = ts[11:16]
            idx = self._axis(hhmm)
            if idx is None:
                continue
            o = _f(p[1]); cl = _f(p[2]); hi = _f(p[3]); lo = _f(p[4])
            vol = _f(p[5]) * 100.0                      # 手 -> 股
            amt = _f(p[6])                              # 元
            avg = _f(p[7]) if len(p) > 7 and _f(p[7]) > 0 else 0.0
            cum_vol += vol
            cum_amt += amt
            if avg <= 0:
                avg = (cum_amt / cum_vol) if cum_vol > 0 else cl
            points.append({
                "i": idx, "t": hhmm, "p": round(cl, 4), "avg": round(avg, 4),
                "v": vol, "a": amt, "o": o, "h": hi, "l": lo,
            })

        if not points:
            raise TdxError("%s 在 %s 没有可用分时数据" % (c, want))

        points.sort(key=lambda x: x["i"])
        # 09:30 竞价点缺失时补零点（保持横轴从 09:30 起）
        if points[0]["i"] != 0:
            o0 = points[0]["o"] or points[0]["p"]
            points.insert(0, {"i": 0, "t": "09:30", "p": o0, "avg": o0,
                              "v": 0.0, "a": 0.0, "o": o0, "h": o0, "l": o0})

        pre = tr["pre_close"] if want == today else 0.0
        if not pre:
            # 历史日：用前一日收盘（trends 里首点的 open 不可靠，退而取日线）
            days = self.recent_days(c, 30)
            if want in days:
                k = days.index(want)
                if k + 1 < len(days):
                    try:
                        j = _http_json(KLINE, {
                            "secid": secid(c), "fields1": "f1,f2", "fields2": "f51,f53",
                            "klt": "101", "fqt": "0",
                            "beg": days[k + 1], "end": days[k + 1], "ut": UT,
                        }, timeout=8)
                        kl = (j.get("data") or {}).get("klines") or []
                        if kl:
                            pre = _f(kl[0].split(",")[1])
                    except Exception:  # noqa: BLE001
                        pre = 0.0
        if not pre:
            pre = points[0]["p"]

        last = points[-1]
        highs = [p["h"] for p in points if p["h"] > 0]
        lows = [p["l"] for p in points if p["l"] > 0]
        vol_all = sum(p["v"] for p in points)
        amt_all = sum(p["a"] for p in points)
        partial = want == today and len(points) < 230

        note = ""
        if want == today:
            note = ("东方财富 push2his 实时分时（%s 起共 %d 点），盘中随行情刷新；"
                    "09:30 那一点是集合竞价成交，量额与通达信竞价数据一致。"
                    % (points[0]["t"], len(points)))
        elif source_note:
            note = source_note + "（东财只提供近 5 个交易日的逐笔分时，更早日期用 1 分钟 K 线还原）"

        return {
            "code": c,
            "name": tr["name"],
            "market": c.split(".")[1],
            "date": want,
            "date_text": "%s-%s-%s" % (want[:4], want[4:6], want[6:8]),
            "pre_close": round(pre, 4),
            "open": round(points[0]["o"] or points[0]["p"], 4),
            "high": round(max(highs) if highs else last["p"], 4),
            "low": round(min(lows) if lows else last["p"], 4),
            "close": round(last["p"], 4),
            "avg": round(last["avg"], 4),
            "volume": vol_all,          # 股
            "amount": amt_all,          # 元
            "points": points,
            "partial": partial,
            "note": note,
            "live": bool(want == today),
            "source": {
                "backend": "eastmoney",
                "client": "push2his.eastmoney.com / trends2 · kline",
                "doc": "https://quote.eastmoney.com/",
                "fetched_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            },
        }

    def close(self):
        pass
