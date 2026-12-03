# -*- coding: utf-8 -*-
"""腾讯行情数据源（备用）。

东方财富整段连不上时（实测有过 http/https 全部秒断的情况），用腾讯的分钟接口
顶上。返回结构与 EmSource.fenshi() 完全一致，服务端/模板不用区分。

接口：https://web.ifzq.gtimg.cn/appstock/app/minute/query?code=sz002685
返回：data.<code>.data.data = ["0930 7.43 65709 48821787.00", ...]
      每行是「时间 价格 累计成交量(手) 累计成交额(元)」，要自己差分出每分钟量额。
      data.<code>.qt.<code> = 快照数组，[1]=名称 [3]=现价 [4]=昨收 [5]=今开 [6]=成交量(手)
"""
from __future__ import annotations

import time
from datetime import datetime

import requests

from tdxquant_source import TdxError, normalize_code

MIN_URL = "https://web.ifzq.gtimg.cn/appstock/app/minute/query"
DAY_URL = "https://web.ifzq.gtimg.cn/appstock/app/day/query"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")


def _prefix(code: str) -> str:
    """6 位代码 → 腾讯的 sh/sz/bj 前缀。"""
    c = str(code)[:6]
    if c.startswith(("60", "68", "51", "58", "56", "50", "11", "13")):
        return "sh"
    if c.startswith(("43", "83", "87", "92", "88")):
        return "bj"
    return "sz"


def _i_of(hhmm: str) -> int:
    """HHMM → 分时序号（0 = 09:30，240 = 15:00）。"""
    h, m = int(hhmm[:2]), int(hhmm[2:])
    t = h * 60 + m
    if t <= 570:          # 09:25 集合竞价并到第 0 根
        return 0
    if t <= 690:          # 09:30-11:30
        return t - 570
    return 120 + max(0, t - 780)   # 13:00 起接着排


class TxSource:
    backend = "tencent"

    def __init__(self, timeout: float = 8.0):
        self.timeout = timeout
        self._s = requests.Session()
        self._s.trust_env = False          # 本机系统代理会把请求带歪
        self._s.headers.update({"User-Agent": UA, "Referer": "https://gu.qq.com/"})

    # ---------------- 基础请求 ---------------- #
    def _json(self, url: str, params: dict) -> dict:
        try:
            r = self._s.get(url, params=params, timeout=self.timeout)
            if r.status_code != 200:
                raise TdxError("腾讯接口返回 %d" % r.status_code)
            j = r.json()
        except TdxError:
            raise
        except Exception as e:  # noqa: BLE001
            raise TdxError("腾讯接口连不上：%r" % (e,)) from e
        if not isinstance(j, dict) or j.get("code") not in (0, "0"):
            raise TdxError("腾讯接口返回异常")
        return j

    # ---------------- 分时 ---------------- #
    def fenshi(self, code: str, date: str | None = None) -> dict:
        full = normalize_code(code)
        c6 = full[:6]
        key = _prefix(c6) + c6

        j = self._json(MIN_URL, {"code": key})
        node = ((j.get("data") or {}).get(key) or {})
        dd = node.get("data") or {}
        lines = dd.get("data") or []
        if not lines:
            raise TdxError("腾讯没有 %s 的分钟数据" % c6)
        day = str(dd.get("date") or "")
        want = (date or "").replace("-", "")
        if want and day and want != day:
            raise TdxError("腾讯只有最近一个交易日（%s）的分时" % day)

        qt = (node.get("qt") or {}).get(key) or []
        name = (qt[1] if len(qt) > 1 else "") or c6
        pre = float(qt[4]) if len(qt) > 4 and qt[4] else 0.0
        openp = float(qt[5]) if len(qt) > 5 and qt[5] else 0.0

        # 逐行解析 → 按分钟序号去重（09:25 与 09:30 都落在 0）
        rows: dict[int, tuple] = {}
        for ln in lines:
            parts = str(ln).split()
            if len(parts) < 4:
                continue
            hhmm, px, cv, ca = parts[0], float(parts[1]), float(parts[2]), float(parts[3])
            rows[_i_of(hhmm)] = (hhmm, px, cv * 100.0, ca)   # 手 → 股

        # 深市 15:05-15:30 是盘后定价交易，超出分时横轴范围，丢掉
        # （成交量/额取到 15:00 为止的累计值，跟图上的柱子自洽）
        rows = {i: r for i, r in rows.items() if 0 <= i <= 240}

        points = []
        prev_v = prev_a = 0.0
        for i in sorted(rows):
            hhmm, px, cv, ca = rows[i]
            v = max(0.0, cv - prev_v)
            a = max(0.0, ca - prev_a)
            prev_v, prev_a = cv, ca
            points.append({
                "i": i, "t": "%s:%s" % (hhmm[:2], hhmm[2:]),
                "p": px,
                "avg": (ca / cv) if cv > 0 else px,
                "v": v, "a": a,
                "o": px, "h": px, "l": px,
            })
        if not points:
            raise TdxError("腾讯分时数据解析为空")

        ps = [p["p"] for p in points]
        avgs = [p["avg"] for p in points]
        last = points[-1]
        today = time.strftime("%Y%m%d")
        now_hm = datetime.now().hour * 60 + datetime.now().minute
        live = (day == today) and (9 * 60 + 15 <= now_hm <= 15 * 60)

        note = ""
        if day != today:
            note = ("今天（%s月%s日）还没有完整分时，先展示最近交易日 %s 的走势。"
                    % (today[4:6].lstrip("0"), today[6:8].lstrip("0"), day))

        return {
            "code": full,
            "name": name,
            "market": {"sh": "上海", "sz": "深圳", "bj": "北京"}[_prefix(c6)],
            "date": day,
            "date_text": ("%s-%s-%s" % (day[:4], day[4:6], day[6:8])) if len(day) == 8 else day,
            "pre_close": pre or ps[0],
            "open": openp or ps[0],
            "high": max(ps + avgs),
            "low": min(ps + avgs),
            "close": last["p"],
            "avg": last["avg"],
            "volume": prev_v,
            "amount": prev_a,
            "points": points,
            "partial": live,
            "note": note,
            "live": live,
            "source": {"backend": "tencent",
                       "doc": "https://gu.qq.com/",
                       "fetched_at": time.strftime("%Y-%m-%d %H:%M:%S")},
        }

    # ---------------- 交易日 ---------------- #
    def recent_days(self, code: str, n: int = 10) -> list[str]:
        """腾讯没有顺手的交易日列表，日线接口能拿到；拿不到就交给上层兜底。"""
        c6 = str(code)[:6]
        key = _prefix(c6) + c6
        j = self._json(DAY_URL, {"code": key})
        node = ((j.get("data") or {}).get(key) or {})
        rows = node.get("data") or []
        days = []
        for r in rows:
            d = str(r.get("date") or "").replace("-", "")
            if len(d) == 8:
                days.append(d)
        return sorted(set(days), reverse=True)[:n]

    # ---------------- 快照（自选股侧栏用） ---------------- #
    def snapshot(self, code: str) -> dict:
        data = self.fenshi(code)
        return {
            "code": data["code"], "name": data["name"],
            "price": data["close"], "pre_close": data["pre_close"],
        }

    def batch(self, codes: list[str]) -> dict[str, dict]:
        """一次请求拿一批快照（qt.gtimg.cn 支持逗号拼接，比逐只快得多）。"""
        keys = []
        for c in codes:
            c6 = str(c)[:6]
            if len(c6) == 6 and c6.isdigit():
                keys.append(_prefix(c6) + c6)
        if not keys:
            return {}
        try:
            r = self._s.get("https://qt.gtimg.cn/q=" + ",".join(keys), timeout=self.timeout)
            r.encoding = "gbk"
            text = r.text
        except Exception as e:  # noqa: BLE001
            raise TdxError("腾讯批量快照失败：%r" % (e,)) from e
        out: dict[str, dict] = {}
        for line in text.split(";"):
            if "=" not in line or '"' not in line:
                continue
            body = line.split('="', 1)[1].rstrip('"')
            f = body.split("~")
            if len(f) < 6:
                continue
            try:
                out[f[2]] = {
                    "code": f[2],
                    "name": f[1],
                    "price": float(f[3] or 0),
                    "pre_close": float(f[4] or 0),
                }
            except Exception:  # noqa: BLE001
                continue
        return out
