# -*- coding: utf-8 -*-
"""通达信 TdxQuant 数据源（官方接口封装）

官方文档：https://help.tdx.com.cn/quant/docs/markdown/mindoc-1cfsjkbf8f3is/

两种取数通道，都需要本机通达信客户端（TdxW.exe）处于运行状态：
  1) tqcenter    —— 客户端自带的 Python 支撑文件 <TDX_HOME>/PYPlugins/user/tqcenter.py
                    from tqcenter import tq; tq.initialize(__file__); tq.get_market_data(...)
  2) HTTP 17709  —— POST http://127.0.0.1:17709/  {"id":1,"method":..,"params":{..}}

本模块把两者的返回统一成纯 Python 结构，上层不依赖 pandas。
"""
from __future__ import annotations

import json
import os
import re
import socket
import sys
import threading
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

__all__ = [
    "TdxError", "TdxSource", "normalize_code", "find_tdx_home",
    "HTTP_PORT", "AXIS_LEN",
]

HTTP_PORT = 17709
TQ_HTTP = "http://127.0.0.1:%d/" % HTTP_PORT
CACHE_DIR = Path(__file__).resolve().parent / "cache"

# 分时横轴：09:30 -> 11:30 -> 13:00 -> 15:00，共 241 个刻度（11:30 与 13:00 共用一格）
AXIS_LEN = 241
_LOCK = threading.RLock()


class TdxError(RuntimeError):
    """数据源异常（客户端未启动 / 未登录 / 权限不足 / 代码非法等）"""


# --------------------------------------------------------------------------- #
# 代码规范化
# --------------------------------------------------------------------------- #
def normalize_code(user_input: str) -> str:
    """把 '000001' / 'sz000001' / '000001.SZ' 统一成 '000001.SZ'"""
    s = (user_input or "").strip().upper().replace(" ", "")
    if not s:
        raise TdxError("证券代码不能为空")

    m = re.match(r"^(\d{5,6})\.(SZ|SH|BJ)$", s)
    if m:
        return "%s.%s" % (m.group(1), m.group(2))

    m = re.match(r"^(SZ|SH|BJ)(\d{5,6})$", s)
    if m:
        return "%s.%s" % (m.group(2), m.group(1))

    if not s.isdigit():
        raise TdxError("无法识别的证券代码：%s" % user_input)

    if len(s) == 5:  # 港股
        return s + ".HK"
    if len(s) != 6:
        raise TdxError("无法识别的证券代码：%s" % user_input)

    p2, p3 = s[:2], s[:3]
    if p3 in ("600", "601", "603", "605", "688", "689", "900") or p2 in ("50", "51", "56", "58", "11"):
        return s + ".SH"
    if p3 in ("000", "001", "002", "003", "300", "301", "200") or p2 in ("12", "15", "16", "18", "39"):
        return s + ".SZ"
    if p3 in ("430", "830", "831", "832", "833", "834", "835", "836", "837", "838", "839", "870", "871", "872", "873", "920") or s[0] in ("4", "8"):
        return s + ".BJ"
    return s + ".SZ"


def _market_of(code: str) -> str:
    return {"SZ": "深圳", "SH": "上海", "BJ": "北京"}.get(code.split(".")[-1], "")


# --------------------------------------------------------------------------- #
# 定位通达信客户端安装目录
# --------------------------------------------------------------------------- #
def _has_tqcenter(p: Path) -> bool:
    return (p / "PYPlugins" / "user" / "tqcenter.py").is_file()


def find_tdx_home() -> Path | None:
    """按 环境变量 -> 盘根常见目录 -> Program Files 的顺序找客户端根目录"""
    cands: list[Path] = []
    env = os.environ.get("TDX_HOME")
    if env:
        cands.append(Path(env))

    keys = ("tdx", "通达信", "new_tdx", "zd_zsone", "tdxw")
    for drive in ("C:/", "D:/", "E:/", "F:/", "G:/"):
        root = Path(drive)
        if not root.exists():
            continue
        try:
            entries = list(root.iterdir())
        except OSError:
            continue
        for e in entries:
            try:
                if not e.is_dir():
                    continue
            except OSError:
                continue
            n = e.name.lower()
            if any(k in n for k in keys):
                cands.append(e)

    for base in ("C:/Program Files", "C:/Program Files (x86)", "D:/Program Files",
                 "E:/Program Files", "D:/Program Files (x86)"):
        p = Path(base)
        if not p.exists():
            continue
        try:
            for e in p.iterdir():
                if e.is_dir() and any(k in e.name.lower() for k in keys):
                    cands.append(e)
        except OSError:
            pass

    for c in cands:
        try:
            if _has_tqcenter(c):
                return c
        except OSError:
            continue
        # 有些版本在 <home>/new_tdx 下
        sub = c / "new_tdx"
        if _has_tqcenter(sub):
            return sub
    return None


def _port_open(port: int = HTTP_PORT, timeout: float = 0.6) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout):
            return True
    except OSError:
        return False


# --------------------------------------------------------------------------- #
# 时间轴工具
# --------------------------------------------------------------------------- #
def axis_index(hhmm: str) -> int | None:
    """'09:31' -> 1 ; '11:30' -> 120 ; '13:00' -> 120 ; '13:01' -> 121 ; '15:00' -> 240"""
    try:
        hh, mm = hhmm.split(":")[:2]
        mins = int(hh) * 60 + int(mm)
    except Exception:
        return None
    if 9 * 60 + 30 <= mins <= 11 * 60 + 30:
        return mins - (9 * 60 + 30)
    if 13 * 60 <= mins <= 15 * 60:
        return 120 + (mins - 13 * 60)
    return None


def axis_labels() -> list[str]:
    out = []
    for i in range(AXIS_LEN):
        mins = 9 * 60 + 30 + i if i <= 120 else 13 * 60 + (i - 120)
        out.append("%02d:%02d" % (mins // 60, mins % 60))
    return out


# --------------------------------------------------------------------------- #
# 数据源
# --------------------------------------------------------------------------- #
class TdxSource:
    """通达信数据源。优先 tqcenter，导入失败或不可用时自动回退 HTTP 17709。"""

    def __init__(self, home: str | Path | None = None, backend: str = "auto"):
        self.home = Path(home) if home else find_tdx_home()
        self._tq = None
        self._backend = None
        self._want = backend          # auto | tqcenter | http
        self._last_error = ""
        self._names: dict[str, str] = {}

    # ---------------- 连接 ---------------- #
    @property
    def backend(self) -> str:
        if self._backend is None:
            self.connect()
        return self._backend or "none"

    def connect(self) -> str:
        with _LOCK:
            if self._backend:
                return self._backend
            errs = []
            if self._want in ("auto", "tqcenter"):
                try:
                    self._init_tqcenter()
                    self._backend = "tqcenter"
                    return self._backend
                except Exception as e:
                    errs.append("tqcenter: %r" % (e,))
            if self._want in ("auto", "http") and _port_open():
                try:
                    self._http("get_trading_dates", market="AG")
                except Exception as e:
                    errs.append("http: %r" % (e,))
                else:
                    self._backend = "http"
                    return self._backend
            elif self._want in ("auto", "http"):
                errs.append("http: 端口 %d 未监听（客户端未运行？）" % HTTP_PORT)
            self._last_error = " | ".join(errs) or "未找到通达信客户端"
            raise TdxError("连接通达信失败：%s" % self._last_error)

    def _init_tqcenter(self):
        if not self.home:
            raise TdxError("未找到通达信客户端目录（可设置环境变量 TDX_HOME 指向安装目录）")
        user_dir = self.home / "PYPlugins" / "user"
        if not (user_dir / "tqcenter.py").is_file():
            raise TdxError("客户端目录下缺少 PYPlugins/user/tqcenter.py：%s" % self.home)
        p = str(user_dir)
        if p not in sys.path:
            sys.path.insert(0, p)
        from tqcenter import tq  # noqa: WPS433  (运行时按客户端目录导入)

        tq.initialize(str(user_dir / "tdx_probe.py"))
        self._tq = tq

    # ---------------- HTTP 通道 ---------------- #
    def _http(self, method: str, **params) -> dict:
        payload = json.dumps({"id": 1, "method": method, "params": params},
                             ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(TQ_HTTP, data=payload,
                                     headers={"Content-Type": "application/json"})
        # 本机代理会劫持 127.0.0.1，必须显式绕过
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(req, timeout=60) as r:
            j = json.loads(r.read().decode("utf-8", "replace"))
        if "error" in j:
            raise TdxError(str(j["error"]))
        return j.get("result") or {}

    # ---------------- 统一取 K 线 ---------------- #
    def _market_data(self, codes: list[str], period: str, count: int = -1,
                     start: str = "", end: str = "") -> dict:
        """返回 {code: {"t": ["2026-12-01 09:31", ...], "Close": [...], ...}}"""
        self.connect()
        params = dict(stock_list=codes, period=period, count=int(count),
                      start_time=start, end_time=end,
                      dividend_type="none", field_list=[], fill_data=True)
        out: dict[str, dict] = {}

        with _LOCK:
            if self._backend == "tqcenter":
                dfd = self._tq.get_market_data(**params)
                if not isinstance(dfd, dict) or "error" in dfd:
                    raise TdxError("tqcenter 返回异常：%r" % (dfd,))
                cols = [c for c in dfd.keys()]
                if not cols:
                    return out
                # {field: DataFrame(index=时间, columns=代码)}
                idx = list(dfd[cols[0]].index)
                times = [t.strftime("%Y-%m-%d %H:%M") if hasattr(t, "strftime") else str(t)
                         for t in idx]
                for code in codes:
                    d: dict = {"t": times}
                    for f in cols:
                        try:
                            d[f] = [float(x) for x in dfd[f][code].tolist()]
                        except Exception:
                            d[f] = [0.0] * len(times)
                    out[code] = d
            else:
                res = self._http("get_market_data", **params)
                val = (res or {}).get("Value") or {}
                for code in codes:
                    d0 = val.get(code)
                    if not d0:
                        continue
                    dates = d0.get("Date") or []
                    tms = d0.get("Time") or []
                    times = []
                    for i in range(len(dates)):
                        ds = str(dates[i])
                        ts = str(tms[i]).zfill(6)
                        times.append("%s-%s-%s %s:%s" % (ds[:4], ds[4:6], ds[6:8], ts[:2], ts[2:4]))
                    d = {"t": times}
                    for f, vals in d0.items():
                        if f in ("Date", "Time", "ErrorId"):
                            continue
                        try:
                            d[f] = [float(x) for x in vals]
                        except Exception:
                            d[f] = [0.0] * len(times)
                    out[code] = d
        return out

    # ---------------- 基础信息 ---------------- #
    def name_of(self, code: str) -> str:
        code = normalize_code(code)
        if code in self._names:
            return self._names[code]
        name = ""
        try:
            self.connect()
            with _LOCK:
                if self._backend == "tqcenter":
                    info = self._tq.get_stock_info(code) or {}
                else:
                    info = self._http("get_stock_info", stock_code=code) or {}
            name = str(info.get("Name") or "")
        except Exception:
            name = ""
        self._names[code] = name
        return name

    def snapshot(self, code: str) -> dict:
        code = normalize_code(code)
        self.connect()
        with _LOCK:
            if self._backend == "tqcenter":
                s = self._tq.get_market_snapshot(code) or {}
            else:
                s = self._http("get_market_snapshot", stock_code=code, field_list=[]) or {}

        def f(k, d=0.0):
            try:
                return float(s.get(k, d))
            except (TypeError, ValueError):
                return d

        return {
            "code": code,
            "name": s.get("Name") or self.name_of(code),
            "price": f("Now"),
            "pre_close": f("LastClose"),
            "open": f("Open"),
            "high": f("Max"),
            "low": f("Min"),
            "volume_hand": f("Volume"),        # 手
            "amount_yuan": f("Amount") * 10000.0,  # 快照 Amount 为万元
            "avg": f("Average"),
            "time": str(s.get("RefreshNum") or ""),
        }

    def daily_bars(self, code: str, count: int = 12) -> list[dict]:
        code = normalize_code(code)
        d = self._market_data([code], "1d", count=count).get(code)
        if not d:
            return []
        out = []
        n = len(d["t"])
        for i in range(n):
            day = d["t"][i][:10].replace("-", "")
            out.append({"date": day, "close": d.get("Close", [0] * n)[i]})
        return out

    # ---------------- 分时 ---------------- #
    def minute_of_day(self, code: str, date: str) -> list[dict]:
        """取某一天的全部分钟线（date=YYYYMMDD）"""
        code = normalize_code(code)
        d = self._market_data([code], "1m", count=-1, start=date, end=date).get(code)
        if not d:
            return []
        n = len(d["t"])
        get = lambda k: d.get(k) or [0.0] * n   # noqa: E731
        close, op, high, low = get("Close"), get("Open"), get("High"), get("Low")
        vol, amt = get("Volume"), get("Amount")
        out = []
        for i in range(n):
            hhmm = d["t"][i][11:16]
            out.append({
                "t": hhmm,
                "idx": axis_index(hhmm),
                "o": op[i], "c": close[i], "h": high[i], "l": low[i],
                "v": vol[i],          # 股
                "a": amt[i] * 10000.0,  # 万元 -> 元
            })
        out = [b for b in out if b["idx"] is not None]
        out.sort(key=lambda b: b["idx"])
        # 同分钟去重（保留最后一条）
        dedup: dict[int, dict] = {}
        for b in out:
            dedup[b["idx"]] = b
        return [dedup[k] for k in sorted(dedup)]

    def _latest_complete_day(self, code: str, daily: list[dict]) -> str | None:
        now = datetime.now()
        today = now.strftime("%Y%m%d")
        days = [d["date"] for d in daily if d["date"] <= today]
        if not days:
            return None
        last = days[-1]
        if last < today:
            return last
        if now.hour * 100 + now.minute >= 1505:
            return last
        return days[-2] if len(days) > 1 else last

    def recent_days(self, code: str, n: int = 10) -> list[str]:
        code = normalize_code(code)
        daily = self.daily_bars(code, max(n + 2, 12))
        days = [d["date"] for d in daily]
        return days[-n:][::-1]

    # ---------------- 盘中快照采样 ----------------
    def record_live(self, code: str, snap: dict | None = None) -> dict | None:
        """把当前快照按分钟落盘，用于补齐当日分时（本地 TQ 模式盘中分钟线不落盘）。"""
        code = normalize_code(code)
        now = datetime.now()
        idx = axis_index(now.strftime("%H:%M"))
        if idx is None:
            return None
        if snap is None:
            try:
                snap = self.snapshot(code)
            except Exception:
                return None
        if not snap or not snap.get("price"):
            return None

        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        f = CACHE_DIR / ("live_%s.json" % now.strftime("%Y%m%d"))
        data: dict = {}
        if f.exists():
            try:
                data = json.loads(f.read_text("utf-8"))
            except Exception:
                data = {}
        arr = data.get(code) or []
        prev = arr[-1] if arr else None
        vh = snap.get("volume_hand") or 0.0
        amt = snap.get("amount_yuan") or 0.0
        # 首个采样点拿不到区间增量（会等于全天累计），置 0 避免量能柱虚高
        dv = max(0.0, vh - (prev.get("vh") or 0.0)) if prev else 0.0
        da = max(0.0, amt - (prev.get("a") or 0.0)) if prev else 0.0
        rec = {"i": idx, "t": now.strftime("%H:%M"), "p": snap["price"],
               "avg": snap.get("avg") or snap["price"], "vh": vh, "a": amt,
               "dv": dv, "da": da}
        arr = [x for x in arr if x["i"] != idx] + [rec]
        arr.sort(key=lambda x: x["i"])
        data[code] = arr[-320:]
        f.write_text(json.dumps(data, ensure_ascii=False), "utf-8")
        return rec

    def _load_live(self, code: str, day: str) -> list[dict]:
        try:
            code = normalize_code(code)
        except TdxError:
            return []
        f = CACHE_DIR / ("live_%s.json" % day)
        if not f.exists():
            return []
        try:
            data = json.loads(f.read_text("utf-8"))
        except Exception:
            return []
        return data.get(code) or []

    def watched_codes(self, day: str) -> list[str]:
        """当天已采样过的股票（服务重启后可继续采样）"""
        f = CACHE_DIR / ("live_%s.json" % day)
        if not f.exists():
            return []
        try:
            return list(json.loads(f.read_text("utf-8")).keys())
        except Exception:
            return []

    # ---------------- 集合竞价 ----------------
    def more_info(self, code: str) -> dict:
        code = normalize_code(code)
        self.connect()
        with _LOCK:
            if self._backend == "tqcenter":
                return self._tq.get_more_info(code) or {}
            return self._http("get_more_info", stock_code=code, field_list=[]) or {}

    def auction(self, code: str) -> dict:
        """集合竞价结果（09:25 撮合）：开盘价、竞价成交量/额、昨日竞价对比

        通达信 TQ 在 get_more_info 里给出 OpenAmo（开盘集合竞价成交额，元）、
        OpenVolPre1 / OpenAmoPre1（上一交易日的竞价量与竞价额）。
        竞价过程（09:15-09:25 的虚拟撮合价/匹配量）属于 Level2 逐笔委托，TQ 未开放。
        """
        code = normalize_code(code)
        snap = self.snapshot(code)
        mi = self.more_info(code)
        open_px = snap.get("open") or 0.0
        pre = snap.get("pre_close") or 0.0

        def fnum(k, d=0.0):
            try:
                return float(mi.get(k))
            except (TypeError, ValueError):
                return d

        amt = fnum("OpenAmo")                     # 元
        vol_hand = (amt / open_px / 100.0) if open_px else 0.0
        pre1_amt = fnum("OpenAmoPre1") * 10000.0  # 万元 -> 元
        pre1_vol = fnum("OpenVolPre1")            # 手

        return {
            "code": code,
            "name": snap.get("name") or self.name_of(code),
            "date": str(mi.get("HqDate") or datetime.now().strftime("%Y%m%d")),
            "pre_close": round(pre, 4),
            "open": round(open_px, 4),
            "open_pct": round((open_px / pre - 1) * 100, 2) if pre else 0.0,
            "auction_volume_hand": round(vol_hand, 0),
            "auction_amount": round(amt, 2),
            "prev_auction_volume_hand": round(pre1_vol, 0),
            "prev_auction_amount": round(pre1_amt, 2),
            "prev_auction_px": round(pre1_amt / pre1_vol / 100, 4) if pre1_vol else 0.0,
            "limit_up": fnum("ZTPrice"),
            "limit_down": fnum("DTPrice"),
            "source": {"backend": self.backend, "client": str(self.home) if self.home else ""},
        }

    def fenshi(self, code: str, date: str | None = None, auto: bool = True) -> dict:
        """组装一份分时数据包（给前端直接渲染）"""
        code = normalize_code(code)
        self.connect()

        daily = self.daily_bars(code, 12)
        if not daily:
            raise TdxError("取不到 %s 的日线数据（代码是否有效？）" % code)

        today = datetime.now().strftime("%Y%m%d")
        want = (date or "").replace("-", "").strip()
        note = ""
        partial = False

        if not want:
            want = self._latest_complete_day(code, daily) or daily[-1]["date"]
            if want != today:
                # 说清"为什么不是你点的那天"，但别把技术细节甩给用户
                now_hm = datetime.now().hour * 60 + datetime.now().minute
                if now_hm < 9 * 60 + 15:
                    why = "今天（%s月%s日）还没开盘" % (today[4:6].lstrip("0"), today[6:8].lstrip("0"))
                elif now_hm <= 15 * 60:
                    why = "今天（%s月%s日）盘中数据还没走完" % (today[4:6].lstrip("0"), today[6:8].lstrip("0"))
                else:
                    why = "今天（%s月%s日）的分钟线还没同步到本地" % (today[4:6].lstrip("0"), today[6:8].lstrip("0"))
                note = "%s，先展示最近完整交易日 %s 的走势。" % (why, want)

        bars = self.minute_of_day(code, want)
        if not bars and want != today:
            # 回退到上一个交易日
            days = [d["date"] for d in daily if d["date"] < want]
            if days:
                want = days[-1]
                bars = self.minute_of_day(code, want)
                note = "该交易日无分钟数据，已回退到 %s" % want

        if not bars and want != today:
            raise TdxError("%s 在 %s 没有分钟线数据" % (code, want))

        if want == today:
            # 本地模式当日那根"分钟线"其实是占位（收盘价=昨收、无成交量），别当真实数据画进图里
            if len(bars) <= 1 and all((b.get("v") or 0) <= 0 for b in bars):
                bars = []
            partial = len(bars) < 200

        # 昨收
        pre = 0.0
        prev_days = [d for d in daily if d["date"] < want]
        if prev_days:
            pre = prev_days[-1]["close"]
        snap = None
        if want == today:
            try:
                snap = self.snapshot(code)
                if snap.get("pre_close"):
                    pre = snap["pre_close"]
            except Exception:
                snap = None

        # 分钟线 + 盘中采样点（本地 TQ 模式当日分钟线需盘后下载，用采样点补齐）
        today_dt = datetime.now()
        raw = [{"i": b["idx"], "t": b["t"], "p": b["c"], "v": b["v"], "a": b["a"],
                "o": b["o"], "h": b["h"], "l": b["l"]} for b in bars]
        have = {b["i"] for b in raw}
        if want == today:
            for r in self._load_live(code, want):
                if r["i"] in have or not r.get("p"):
                    continue
                dv = r.get("dv") or 0.0
                if r.get("vh") and dv >= (r.get("vh") or 0.0) * 0.9:
                    dv = 0.0   # 首个采样点拿不到区间增量，别把全天量堆到一根柱上
                raw.append({"i": r["i"], "t": r["t"], "p": r["p"], "v": dv * 100.0,
                            "a": r.get("da") or 0.0, "o": r["p"], "h": r["p"], "l": r["p"],
                            "avg": r.get("avg") or r["p"]})
        raw.sort(key=lambda b: b["i"])

        if want == today:
            lives = [r for r in self._load_live(code, want) if r.get("p")]
            if lives:
                note = ("今日实时：官方文档限定 tqcenter 本地模式的分钟线＝客户端盘后下载的条数，"
                        "当日未下载前本机%s。%s 起改用快照逐分钟采样补线（已采样 %d 分钟），"
                        "收盘后在客户端下载当日数据即可换成完整分时。"
                        % ("没有可用分钟线" if not bars else "只有 %d 根" % len(bars),
                           lives[0]["t"], len(lives)))
            else:
                note = ("今日实时：官方文档限定 tqcenter 本地模式分钟线＝客户端盘后下载的条数，"
                        "当日未下载前本机%s，且尚未开始采样（保持本页打开即逐分钟记录）。"
                        % ("没有可用分钟线" if not bars else "只有 %d 根" % len(bars)))

        # 累计均价（分钟线完整时即真实均价；采样点直接用当时快照均价）
        cum_vol = cum_amt = 0.0
        points = []
        for b in raw:
            cum_vol += b["v"]
            cum_amt += b["a"]
            avg = b.get("avg") or ((cum_amt / cum_vol) if cum_vol > 0 else b["p"])
            points.append({"i": b["i"], "t": b["t"], "p": b["p"], "avg": round(avg, 4),
                           "v": b["v"], "a": b["a"], "o": b["o"], "h": b["h"], "l": b["l"]})

        if not points:
            raise TdxError("%s 在 %s 没有可用分时数据" % (code, want))

        # 09:30 开盘点（盘中用快照里的真实竞价开盘价，别拿首个采样价冒充）
        if want == today and snap and snap.get("open"):
            open_px = snap["open"]
        else:
            open_px = points[0]["o"] or points[0]["p"]
        if points[0]["i"] != 0:
            points.insert(0, {"i": 0, "t": "09:30", "p": open_px, "avg": open_px,
                              "v": 0.0, "a": 0.0, "o": open_px, "h": open_px, "l": open_px})

        # 盘中：把当前快照作为最新一点接上
        if want == today and snap and snap.get("price"):
            now_idx = axis_index(today_dt.strftime("%H:%M"))
            if now_idx is not None:
                # 只有当日分钟线基本完整时，快照累计量减已知量才有意义；
                # 否则（本机当日只有几根）会把一整天成交量堆到最后一根柱子上
                if len(bars) >= 200:
                    vol_sum = sum(p["v"] for p in points)
                    amt_sum = sum(p["a"] for p in points)
                    dv = max(0.0, (snap.get("volume_hand") or 0.0) * 100.0 - vol_sum)
                    da = max(0.0, (snap.get("amount_yuan") or 0.0) - amt_sum)
                else:
                    dv = da = 0.0
                cur = {"i": now_idx, "t": today_dt.strftime("%H:%M"), "p": snap["price"],
                       "avg": snap.get("avg") or snap["price"], "v": dv, "a": da,
                       "o": snap["price"], "h": snap["price"], "l": snap["price"]}
                if points[-1]["i"] == now_idx:
                    points[-1] = cur
                elif now_idx > points[-1]["i"]:
                    points.append(cur)

        if not pre:
            pre = points[0]["p"]

        last = points[-1]
        high = max(p["h"] for p in points)
        lows = [p["l"] for p in points if p["l"] > 0]
        low = min(lows) if lows else last["p"]
        close_px = last["p"]
        avg_px = last["avg"]
        vol_all = sum(p["v"] for p in points)
        amt_all = sum(p["a"] for p in points)

        if want == today and snap:
            high = max(high, snap.get("high") or 0.0)
            if snap.get("low"):
                low = min(low, snap["low"])
            close_px = snap.get("price") or close_px
            avg_px = snap.get("avg") or avg_px
            vol_all = (snap.get("volume_hand") or 0.0) * 100.0 or vol_all
            amt_all = snap.get("amount_yuan") or amt_all

        name = self.name_of(code) or (snap or {}).get("name") or code

        return {
            "code": code,
            "name": name,
            "market": _market_of(code),
            "date": want,
            "date_text": "%s-%s-%s" % (want[:4], want[4:6], want[6:8]),
            "pre_close": round(pre, 4),
            "open": round(open_px, 4),
            "high": round(high, 4),
            "low": round(low, 4),
            "close": round(close_px, 4),
            "avg": round(avg_px, 4),
            "volume": vol_all,          # 股
            "amount": amt_all,          # 元
            "points": points,
            "partial": partial,
            "note": note,
            "live": bool(want == today),
            "source": {
                "backend": self.backend,
                "client": str(self.home) if self.home else "",
                "doc": "https://help.tdx.com.cn/quant/docs/markdown/mindoc-1cfsjkbf8f3is/",
                "fetched_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            },
        }

    # ---------------- 关闭 ---------------- #
    def close(self):
        with _LOCK:
            if self._tq is not None:
                try:
                    self._tq.close()
                except Exception:
                    pass
                self._tq = None
            self._backend = None
