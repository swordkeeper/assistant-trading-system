# -*- coding: utf-8 -*-
"""通达信分时 · 本地网页服务（默认 8773）

  python server.py            启动并打开浏览器
  python server.py --port 8773 --no-open
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import re
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))

from tdxquant_source import TdxError, TdxSource  # noqa: E402
from em_source import EmSource  # noqa: E402
from tx_source import TxSource  # noqa: E402

SRC = TdxSource()
EM = EmSource()
TX = TxSource()
TPL = (BASE / "template.html").read_text(encoding="utf-8")
_DAYS_CACHE: dict[str, tuple[float, list[str]]] = {}
_WATCH: dict[str, float] = {}
_LOCK = threading.RLock()
SAMPLE_SEC = 5

# ---------- 分时数据缓存（内存 + 磁盘） ----------
# 复盘时来回切自选股，同一只股票一天要看好几遍。不缓存的话每次点击都要重新
# 走一遍东财/通达信（实测 1.0~1.1 秒），所以：
#   · 盘中（09:15-11:30 / 13:00-15:00）→ 缓存只保 10 秒，保证价格新鲜；
#   · 收盘后 / 午休 / 未开盘 / 周末 → 数据已经定格，缓存一直有效（换交易日自动失效）；
#   · 同时落一份 JSON 到 cache/fenshi/，服务重启后仍然秒开。
FS_DIR = BASE / "cache" / "fenshi"
FS_LIVE_TTL = 10.0
FS_KEEP_DAYS = 5
_FS: dict[tuple[str, str, str], dict] = {}


def sampler_loop():
    """盘中每 5 秒把关注股票的快照按分钟落盘，用于补齐当日分时。"""
    while True:
        time.sleep(SAMPLE_SEC)
        for code in list(_WATCH.keys()):
            try:
                with _LOCK:
                    SRC.record_live(code)
            except Exception:
                pass


def resume_watch():
    """服务重启后接着采样当天已经记录过的股票"""
    try:
        for code in SRC.watched_codes(time.strftime("%Y%m%d")):
            _WATCH[code] = time.time()
    except Exception:
        pass


def phase_of(now=None) -> str:
    """把一天切成 pre / am / noon / pm / after / weekend 六档。

    缓存复用不看"过了多少秒"，而看"这一档里数据会不会变"：
    同一档内（例如都在 15:00 之后）直接复用，跨档就重新取一次。
    """
    n = now or _dt.datetime.now()
    if n.weekday() >= 5:
        return "weekend"
    m = n.hour * 60 + n.minute
    if m < 9 * 60 + 15:
        return "pre"
    if m <= 11 * 60 + 30:
        return "am"
    if m < 13 * 60:
        return "noon"
    if m <= 15 * 60:
        return "pm"
    return "after"


def market_open(now=None) -> bool:
    return phase_of(now) in ("am", "pm")


# ---------- 大红球（同花顺 Level2 大单）临时取数 ----------
# 通过项目内 Skill「获取大红球数据」的临时功能取数：数据只放进程内存，绝不落盘。
#   · 盘中 TTL 45 秒 —— 价格实时变动，允许刷新；
#   · 收盘后 TTL 6 小时 —— 数据已定格，同一只票反复开关/切回来直接复用内存，省带宽、不卡顿。
_BIGORDER_PY = BASE.parents[1] / "skills" / "获取大红球数据" / "scripts" / "bigorder.py"
_BO_MOD = None


def _bo_module():
    global _BO_MOD
    if _BO_MOD is None:
        import importlib.util
        spec = importlib.util.spec_from_file_location("bigorder_skill", str(_BIGORDER_PY))
        if spec is None or spec.loader is None:
            raise RuntimeError("找不到 Skill 脚本：" + str(_BIGORDER_PY))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _BO_MOD = mod
    return _BO_MOD


def minute_index(hms: str):
    """'HH:MM:SS' → 分时图分钟索引 0..240（09:30=0，11:30=120，13:01=121，15:00=240）。"""
    try:
        h, m = int(str(hms)[:2]), int(str(hms)[3:5])
    except (ValueError, TypeError):
        return None
    t = h * 60 + m
    if t < 9 * 60 + 30:
        return None
    if t <= 11 * 60 + 30:
        return t - (9 * 60 + 30)
    if t < 13 * 60:
        return 120
    return max(0, min(240, 121 + (t - (13 * 60 + 1))))


def bigorder_minutes(data: dict) -> list[dict]:
    """按分钟整理大单摘要，供页面十字光标浮窗展示。

    每分钟给出主买/主卖合计与笔数，外加金额最大的 4 笔逐笔明细；
    逐笔只保留紧凑字段，避免一次请求把整天的明细全搬到前端。
    """
    groups: dict[int, list[dict]] = {}
    for row in data.get("list") or []:
        side = str(row.get("tradetype") or "")
        if side not in ("1", "2"):
            continue
        i = minute_index(str(row.get("ctime") or ""))
        if i is None:
            continue
        try:
            amt = float(row.get("money") or 0)
        except (TypeError, ValueError):
            continue
        if amt <= 0:
            continue
        t = str(row.get("ctime") or "")
        groups.setdefault(i, []).append({
            "t": t[:8],
            "sd": int(side),
            "nt": str(row.get("nature") or "").replace("主力", "") or "—",
            "a": round(amt),
            "v": str(row.get("volume") or ""),
            "p": str(row.get("avgprice") or ""),
        })
    out = []
    for i in sorted(groups):
        items = sorted(groups[i], key=lambda x: -x["a"])
        bn = sum(1 for x in items if x["sd"] == 1)
        out.append({
            "i": i,
            "t": items[0]["t"][:5],
            "b": sum(x["a"] for x in items if x["sd"] == 1),
            "s": sum(x["a"] for x in items if x["sd"] == 2),
            "bn": bn, "sn": len(items) - bn,
            "items": items[:4], "more": max(0, len(items) - 4),
        })
    return out


def bigorder_circles(data: dict) -> list[dict]:
    """每分钟只出一个圈：主买>主卖 → 红圈，主卖>主买 → 绿圈，相等则不出圈。

    圈金额取胜出方向的合计（与浮窗里的数字严格一致），n 为该方向笔数；
    前端只需要 i / side / amount / n，不传逐笔明细，减少带宽。
    """
    out = []
    for m in bigorder_minutes(data):
        w = 1 if m["b"] > m["s"] else (2 if m["s"] > m["b"] else 0)
        if not w:
            continue
        out.append({
            "i": m["i"],
            "side": w,
            "amount": m["b"] if w == 1 else m["s"],
            "n": m["bn"] if w == 1 else m["sn"],
        })
    return out


def _fs_key(code: str, day: str, pick: str) -> tuple[str, str, str]:
    return (str(code)[:6] or str(code),
            day or time.strftime("%Y%m%d"),
            pick or "auto")


def _fs_path(key: tuple[str, str, str]) -> Path:
    return FS_DIR / ("%s_%s_%s.json" % key)


def _fs_read_disk(key: tuple[str, str, str]):
    f = _fs_path(key)
    if not f.exists():
        return None
    try:
        ent = json.loads(f.read_text(encoding="utf-8"))
        if isinstance(ent, dict) and isinstance(ent.get("j"), dict):
            return ent
    except Exception:  # noqa: BLE001
        pass
    return None


def fs_get(code: str, day: str, pick: str):
    key = _fs_key(code, day, pick)
    ent = _FS.get(key)
    if ent is None:
        ent = _fs_read_disk(key)
        if ent:
            _FS[key] = ent
    if not ent:
        return None
    # 历史交易日的数据不会变，任何时段都直接复用。
    # （盘中 10 秒 TTL 只该约束「今天」，否则盘前回落取历史日会被误判为过期）
    if key[1] != time.strftime("%Y%m%d"):
        return ent
    ph = phase_of()
    if ph in ("am", "pm"):
        # 交易时段：只复用 10 秒内的，避免来回切看到旧价
        return ent if (time.time() - float(ent.get("at") or 0)) <= FS_LIVE_TTL else None
    # 非交易时段：同一档内数据不会变。收盘后写的("after")对全天复盘都有效
    return ent if ent.get("phase") in ("after", "weekend") or ent.get("phase") == ph else None


def fs_put(code: str, day: str, pick: str, data: dict):
    key = _fs_key(code, day, pick)
    ent = {"at": time.time(), "phase": phase_of(), "j": data}
    _FS[key] = ent
    try:
        FS_DIR.mkdir(parents=True, exist_ok=True)
        f = _fs_path(key)
        tmp = f.with_name(f.name + ".tmp")
        tmp.write_text(json.dumps(ent, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, f)
    except Exception:  # noqa: BLE001
        pass


def prune_fs_disk():
    """清掉几天前的分时缓存，避免无限膨胀（每只每天约 30KB）。"""
    if not FS_DIR.exists():
        return
    cut = time.time() - FS_KEEP_DAYS * 86400
    for f in FS_DIR.glob("*.json"):
        try:
            if f.stat().st_mtime < cut:
                f.unlink()
        except Exception:  # noqa: BLE001
            pass


_SEARCH_CACHE: dict[str, tuple[float, list[dict]]] = {}


def search_stock(kw: str, n: int = 10) -> list[dict]:
    """代码前几位 / 名称 / 拼音首字母 → A 股列表。结果缓存 5 分钟。

    纯数字走项目内全市场代码表做「前缀」匹配（交易软件的键盘精灵语义）；
    东财 suggest 对数字是包含匹配（输 002 会先给 600002），只在不足时补位。
    """
    key = (kw or "").strip().lower()[:24]
    if not key:
        return []
    now = time.time()
    hit = _SEARCH_CACHE.get(key)
    if hit and now - hit[0] < 300:
        return hit[1]

    items: list[dict] = []
    if key.isdigit():
        try:
            tbl = EM.all_stocks()
        except Exception:
            tbl = {}
        codes = sorted(c for c in tbl if c.startswith(key))
        items = [{"code": c, "name": tbl[c]} for c in codes[:n]]
        seen = {it["code"] for it in items}
        if len(key) < 6 and len(items) < n:
            try:
                for it in EM.suggest(key, n):
                    if it["code"] not in seen:
                        items.append(it)
                        seen.add(it["code"])
                    if len(items) >= n:
                        break
            except Exception:
                pass
    else:
        try:
            items = EM.suggest(key, n)
        except Exception:
            items = []

    # 空结果不缓存：偶尔一次网络抖动就会把"没找到"钉死 5 分钟
    if items:
        _SEARCH_CACHE[key] = (now, items)
    return items


def cached_days(code: str, pick: str = "auto") -> list[str]:
    """磁盘缓存里已有的交易日（新→旧）。两个数据源都取不到时，靠它撑住日期下拉。"""
    c6 = str(code)[:6]
    out: list[str] = []
    try:
        for f in FS_DIR.glob("%s_*.json" % c6):
            parts = f.stem.split("_")
            if len(parts) >= 2 and parts[1].isdigit() and len(parts[1]) == 8:
                if len(parts) < 3 or parts[2] == pick:
                    out.append(parts[1])
    except Exception:  # noqa: BLE001
        pass
    return sorted(set(out), reverse=True)


def latest_cached(code: str, pick: str, before: str = "") -> str:
    """最近一个有缓存的交易日（严格早于 before；before 传当日时不会返回当日）。"""
    for d in cached_days(code, pick):
        if not before or d < before:
            return d
    for d in cached_days(code, "auto"):
        if not before or d < before:
            return d
    return ""


def days_of(code: str) -> list[str]:
    now = time.time()
    hit = _DAYS_CACHE.get(code)
    if hit and now - hit[0] < 120:
        return hit[1]
    days: list[str] = []
    try:
        days = SRC.recent_days(code, 10)
    except Exception:  # noqa: BLE001
        days = []
    if not days:
        try:
            days = EM.recent_days(code, 10)
        except Exception:  # noqa: BLE001
            days = []
    if not days:
        try:
            days = TX.recent_days(code, 10)
        except Exception:  # noqa: BLE001
            days = []
    if not days:
        # 数据源都不通（例如盘前接口维护）时，用磁盘缓存里的交易日兜底，
        # 至少日期下拉和「当前显示哪一天」还是准的。
        days = cached_days(code, "auto")[:10]
    if days:
        _DAYS_CACHE[code] = (now, days)
    return days


def _fetch_fenshi(code: str, day: str, pick: str) -> dict:
    """统一取数：当日盘中优先东财（通达信本地模式当天没有分钟线）。"""
    today = time.strftime("%Y%m%d")
    use_em = pick == "em" or (pick == "auto" and (not day or day == today))
    if pick == "tdx":
        use_em = False
    if use_em:
        try:
            data = EM.fenshi(code, date=day or None)
            data["days"] = days_of(data["code"])
            return data
        except TdxError:
            # 东财整段挂掉时（实测有过 http/https 全部秒断），先用腾讯顶上：
            # 它同样给当日完整分钟线，比退回通达信本地库（当天只有 1 根）强得多。
            try:
                data = TX.fenshi(code, date=day or None)
                data["days"] = days_of(data["code"])
                return data
            except TdxError:
                pass
    with _LOCK:
        data = SRC.fenshi(code, date=day or None)
        data["days"] = days_of(data["code"])
        if data.get("live"):
            _WATCH[data["code"]] = time.time()
            SRC.record_live(data["code"])
    return data


def _thin_pre_open(data: dict) -> bool:
    """盘前数据源常只回「1 个竞价点」，画出来是一条点不是走势。

    只有集合竞价（09:15–09:25）会这样；09:30 之后第一个点是真的开盘价，不能当空数据。
    命中时按「当日无分时」处理，走回落最近交易日。
    """
    if data.get("date") != time.strftime("%Y%m%d"):
        return False
    if time.strftime("%H%M") >= "0930":
        return False
    return len(data.get("points") or []) <= 1


def fetch_fenshi(code: str, day: str, pick: str, fresh: bool = False) -> dict:
    """带缓存的分时取数（fresh=True 时强制走网络，手点刷新用）。"""
    pick = pick if pick in ("auto", "em", "tdx") else "auto"
    if not fresh:
        hit = fs_get(code, day, pick)
        if hit and not _thin_pre_open(dict(hit["j"])):
            data = dict(hit["j"])
            data["days"] = days_of(data.get("code") or code) or data.get("days") or []
            data["cached"] = True
            return data
    try:
        data = _fetch_fenshi(code, day, pick)
        if _thin_pre_open(data):
            raise TdxError("盘前只有竞价点（%d 点），按无当日分时处理"
                           % len(data.get("points") or []))
    except TdxError:
        # 当天还没开盘 / 数据源临时不可用：退到最近一个有缓存的交易日，
        # 总比甩一个报错给用户强。页面上会用 note 标明"看的是哪一天"。
        fb = latest_cached(code, pick, day or time.strftime("%Y%m%d"))
        if not fb:
            raise
        hit = fs_get(code, fb, pick) or fs_get(code, fb, "auto")
        if not hit:
            raise
        data = dict(hit["j"])
        data["days"] = days_of(data.get("code") or code) or data.get("days") or cached_days(code)[:10]
        data["cached"] = True
        data["fallback"] = True
        data["note"] = ("%s 还没有分时数据（未开盘或数据源暂时连不上），"
                        "当前显示的是最近交易日 %s 的走势。"
                        % (time.strftime("%m月%d日"), data.get("date_text") or fb))
        return data
    fs_put(code, day, pick, data)
    return data


def render_page(code: str, day: str, pick: str, fresh: bool = False) -> bytes:
    """把数据直接注入 HTML 再返回。

    这样刷新就是一次普通的整页重载，不再依赖前端 fetch，
    也就不会被浏览器的系统代理设置（把 127.0.0.1 也塞进代理）搞成 Failed to fetch。
    """
    html = TPL
    if code:
        try:
            data = fetch_fenshi(code, day, pick, fresh)
            payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
            html = TPL.replace("/*__DATA__*/ null", payload, 1)
        except Exception as e:  # noqa: BLE001
            # 注入失败就让页面自己去 fetch，并带上错误线索
            pass
    return html.encode("utf-8")


class Handler(BaseHTTPRequestHandler):
    server_version = "TdxFenshi/1.0"

    def log_message(self, fmt, *args):  # 静默，避免刷屏
        pass

    def _send(self, body: bytes, code: int = 200, ctype: str = "application/json; charset=utf-8"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        # 允许用 file:// 直接双击打开的成品 HTML 回连本机服务（否则跨域被拦成 Failed to fetch）
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "*")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def _json(self, obj, code: int = 200):
        self._send(json.dumps(obj, ensure_ascii=False).encode("utf-8"), code)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "*")
        self.send_header("Access-Control-Max-Age", "86400")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        u = urlparse(self.path)
        qs = parse_qs(u.query)

        if u.path in ("/", "/index.html"):
            code = (qs.get("code") or [""])[0].strip()
            day = (qs.get("date") or [""])[0].replace("-", "")
            pick = (qs.get("source") or ["auto"])[0].lower()
            fresh = (qs.get("fresh") or ["0"])[0] in ("1", "true", "yes")
            if not code:
                code = "000001"
            return self._send(render_page(code, day, pick, fresh), 200, "text/html; charset=utf-8")

        if u.path == "/api/status":
            try:
                SRC.connect()
                return self._json({
                    "ok": True, "backend": SRC.backend,
                    "client": str(SRC.home) if SRC.home else "",
                })
            except TdxError as e:
                return self._json({"ok": False, "error": str(e)}, 503)

        if u.path == "/api/fenshi":
            code = (qs.get("code") or ["000001"])[0]
            day = (qs.get("date") or [""])[0].replace("-", "")
            pick = (qs.get("source") or ["auto"])[0].lower()
            fresh = (qs.get("fresh") or ["0"])[0] in ("1", "true", "yes")
            try:
                return self._json(fetch_fenshi(code, day, pick, fresh))
            except TdxError as e:
                return self._json({"error": str(e)}, 502)
            except Exception as e:  # noqa: BLE001
                return self._json({"error": "取数异常：%r" % (e,)}, 500)

        if u.path == "/api/bigorder":
            # 走 Skill「获取大红球数据」的临时功能：只放内存、不落盘，盘中可刷新。
            code = re.sub(r"\D", "", (qs.get("code") or [""])[0])[:6]
            if not code:
                return self._json({"error": "缺少 6 位股票代码"}, 400)
            force = (qs.get("force") or ["0"])[0] in ("1", "true", "yes")
            try:
                bo = _bo_module()
                ttl = 45.0 if market_open() else 6 * 3600
                raw = bo.fetch_temp([code], ttl=ttl, force=force)
                d = raw.get(code) or {}
                if d.get("error"):
                    return self._json({"error": str(d["error"])}, 502)
                return self._json({
                    "code": code,
                    "source": "10jqka",
                    "count": len(d.get("list") or []),
                    "circles": bigorder_circles(d),
                    "minutes": bigorder_minutes(d),
                    "market_open": market_open(),
                    "fetched_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                })
            except Exception as e:  # noqa: BLE001
                return self._json({"error": "大红球取数失败：%r" % (e,)}, 502)

        if u.path == "/api/quotes":
            # 自选股侧栏用：一次拿一批代码的名称 + 最新价（盘中/收盘都适用）
            raw = (qs.get("codes") or [""])[0]
            codes = [c.strip() for c in raw.split(",") if c.strip()][:80]
            items = []
            miss: list[str] = []
            for c in codes:
                try:
                    s = SRC.snapshot(c)
                    items.append({
                        "code": str(s.get("code") or c)[:6],
                        "name": s.get("name") or "",
                        "price": s.get("price") or 0,
                        "pre_close": s.get("pre_close") or 0,
                    })
                except Exception:  # noqa: BLE001
                    items.append({"code": c[:6], "name": "", "price": 0, "pre_close": 0})
                    miss.append(c)
            if miss:
                # 通达信没连上时整批补一次腾讯快照，别让侧栏一片 0
                try:
                    got = TX.batch(miss)
                    for it in items:
                        g = got.get(it["code"])
                        if g and not it["price"]:
                            it.update({"name": g["name"] or it["name"],
                                       "price": g["price"],
                                       "pre_close": g["pre_close"]})
                except Exception:  # noqa: BLE001
                    pass
            return self._json({"items": items})

        if u.path == "/api/search":
            # 输入框按名称 / 拼音首字母 / 代码搜 A 股
            kw = (qs.get("q") or [""])[0].strip()
            if not kw:
                return self._json({"items": []})
            try:
                return self._json({"items": search_stock(kw)})
            except Exception as e:  # noqa: BLE001
                return self._json({"items": [], "error": "搜索失败：%r" % (e,)}, 200)

        if u.path == "/api/days":
            code = (qs.get("code") or ["000001"])[0]
            try:
                return self._json({"days": days_of(code)})
            except TdxError as e:
                return self._json({"error": str(e)}, 502)

        self._send(b"not found", 404, "text/plain; charset=utf-8")


class _Tee:
    """把 stdout/stderr 同时写到控制台和日志文件（--log 用）。"""

    def __init__(self, *streams):
        self.streams = streams

    def write(self, s):
        for st in self.streams:
            try:
                st.write(s)
                st.flush()
            except Exception:
                pass
        return len(s)

    def flush(self):
        for st in self.streams:
            try:
                st.flush()
            except Exception:
                pass


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8773)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--no-open", action="store_true")
    ap.add_argument("--code", default="", help="启动后直接打开这只股票，如 002685")
    ap.add_argument("--log", default="", help="同时把运行日志追加写入该文件")
    a = ap.parse_args(argv)
    init_code = re.sub(r"\D", "", a.code or "")[:6]
    if a.log:
        try:
            lf = open(a.log, "a", encoding="utf-8", errors="replace")
            sys.stdout = _Tee(sys.stdout, lf)
            sys.stderr = _Tee(sys.stderr, lf)
            print("\n===== %s 启动 =====" % time.strftime("%Y-%m-%d %H:%M:%S"))
        except Exception as e:
            print("! 日志文件打不开：%s" % e, file=sys.stderr)

    try:
        SRC.connect()
        print("✓ 已连接通达信：%s（通道 %s）" % (SRC.home or "-", SRC.backend))
    except TdxError as e:
        print("! %s" % e, file=sys.stderr)
        print("  仍会启动页面，取数时会报错。", file=sys.stderr)

    threading.Thread(target=sampler_loop, daemon=True).start()
    resume_watch()
    prune_fs_disk()
    srv = ThreadingHTTPServer((a.host, a.port), Handler)
    url = "http://%s:%d/" % (a.host, a.port)
    if init_code:
        url += "?code=" + init_code
    print("  通达信分时已启动：%s" % url)
    print("  Ctrl+C 停止")
    if not a.no_open:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
        SRC.close()
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    raise SystemExit(main())
