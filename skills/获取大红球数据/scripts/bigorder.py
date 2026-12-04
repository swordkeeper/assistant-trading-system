# -*- coding: utf-8 -*-
"""获取大红球数据 —— 同花顺 Level2 大单原始数据。

两个功能：
  scheduled  定点功能：收盘后把当天全市场 A 股的大单原始数据全量抓下，
             一票一文件原样归档到 data/大单数据/<日期>/
  temp       临时功能：盘中按需抓指定股票，结果只放进程内存，绝不落盘

被其它模块调用时直接 import 本文件用 fetch_temp() / run_scheduled()。
"""
from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import gzip
import json
import re
import sys
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DATA_ROOT = ROOT / "data" / "大单数据"
STOCKS_JSON = ROOT / "apps" / "fenshi" / "data" / "stocks.json"
URL_TPL = "https://vaserviece.10jqka.com.cn/Level2/index.php?op=mainMonitorDetail&stockcode={code}"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
    "Referer": "https://www.10jqka.com.cn/",
    "Accept-Encoding": "gzip",
}

DEFAULT_CONCURRENCY = 3      # 压测结论：2~4 并发
DEFAULT_RATE = 2.0           # 压测结论：总速率约 2 次/秒
MEM_TTL = 45.0               # 压测结论：单股缓存 30~60 秒
PROBE_CODE = "000001"        # 用平安银行探测当天是否为交易日

_mem: dict[str, tuple[float, dict]] = {}
_mem_lock = threading.Lock()


class RateLimiter:
    """全局令牌间隔限速，所有线程共用，保证总速率不越界。"""

    def __init__(self, rate: float):
        self.interval = 1.0 / max(rate, 0.01)
        self._lock = threading.Lock()
        self._next = 0.0

    def wait(self) -> None:
        with self._lock:
            now = time.monotonic()
            if now < self._next:
                time.sleep(self._next - now)
                now = self._next
            self._next = now + self.interval


def _decode(raw: bytes) -> str:
    for enc in ("utf-8", "gbk"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def fetch_one(code: str, limiter: RateLimiter | None = None,
              retries: int = 2, timeout: float = 12.0) -> dict:
    """抓一只票，返回原始响应文本 + 解析后的 dict。失败退避重试。"""
    url = URL_TPL.format(code=code)
    req = urllib.request.Request(url, headers=HEADERS)
    last = None
    for attempt in range(retries + 1):
        if limiter:
            limiter.wait()
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
                if (resp.headers.get("Content-Encoding") or "").lower() == "gzip":
                    raw = gzip.decompress(raw)
            text = _decode(raw)
            data = json.loads(text)
            if str(data.get("errorcode", "0")) != "0":
                raise ValueError("errorcode=%s msg=%s" % (data.get("errorcode"), data.get("msg")))
            return {"ok": True, "code": code, "raw_text": text, "data": data}
        except Exception as exc:                       # noqa: BLE001 - 网络异常统一退避
            last = exc
            if attempt < retries:
                time.sleep(0.6 * (2 ** attempt))
    return {"ok": False, "code": code,
            "error": "%s: %s" % (type(last).__name__, last) if last else "unknown"}


def load_pool() -> list[tuple[str, str]]:
    """复用项目内全市场 A 股对照表，剔除明显退市/PT 名称。"""
    obj = json.loads(STOCKS_JSON.read_text(encoding="utf-8"))
    pool = []
    for item in obj.get("items", []):
        if len(item) < 2:
            continue
        code, name = str(item[0]).strip(), str(item[1]).replace(" ", "").strip()
        if not re.fullmatch(r"\d{6}", code):
            continue
        if "退" in name or name.startswith("PT"):
            continue
        pool.append((code, name))
    return pool


def probe_trading_day(date: str, limiter: RateLimiter) -> tuple[bool | None, str]:
    """接口只返回当天数据。用探针票的 pricechange 首点日期校验交易日。"""
    res = fetch_one(PROBE_CODE, limiter)
    if not res["ok"]:
        return None, "探针失败：" + str(res.get("error"))
    pc = res["data"].get("pricechange") or []
    if not pc:
        return None, "探针无分时数据"
    stamp = str(pc[0].get("1", ""))[:8]
    return stamp == date.replace("-", ""), stamp


def run_scheduled(date: str | None = None, limit: int | None = None,
                  force: bool = False, concurrency: int = DEFAULT_CONCURRENCY,
                  rate: float = DEFAULT_RATE, dry_run: bool = False) -> dict:
    """定点功能：全市场原始数据归档。当天已完成则跳过（手动跑过就不再自动跑）。"""
    date = date or dt.date.today().isoformat()
    day_dir = DATA_ROOT / date
    day_dir.mkdir(parents=True, exist_ok=True)
    meta_path = day_dir / "_meta.json"

    if meta_path.exists() and not force:
        try:
            old = json.loads(meta_path.read_text(encoding="utf-8"))
            if old.get("complete"):
                return {"status": "skipped", "date": date,
                        "reason": "当天定点抓取已完成（手动或自动），不重复运行",
                        "meta": old}
        except (json.JSONDecodeError, OSError):
            pass

    limiter = RateLimiter(rate)
    is_day, stamp = probe_trading_day(date, limiter)
    if is_day is not True:
        return {"status": "skipped", "date": date,
                "reason": "非交易日或当日数据未就绪（接口日期 %s）" % stamp}

    pool = load_pool()
    total = len(pool)
    if limit and limit > 0:
        pool = pool[:limit]

    started = dt.datetime.now().isoformat(timespec="seconds")
    success: list[str] = []
    empty: list[str] = []
    failed: list[dict] = []

    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, concurrency)) as ex:
        futures = [ex.submit(fetch_one, code, limiter) for code, _ in pool]
        for i, fut in enumerate(concurrent.futures.as_completed(futures), 1):
            res = fut.result()
            code = res["code"]
            if not res["ok"]:
                failed.append({"code": code, "error": res.get("error")})
            else:
                data = res["data"]
                if not (data.get("pricechange") or data.get("list")):
                    empty.append(code)          # 停牌/无活跃大单，不落盘
                else:
                    if not dry_run:
                        (day_dir / (code + ".json")).write_text(res["raw_text"], encoding="utf-8")
                    success.append(code)
            if i % 200 == 0:
                print("[scheduled] %d/%d 成功=%d 空=%d 失败=%d"
                      % (i, len(pool), len(success), len(empty), len(failed)),
                      file=sys.stderr, flush=True)

    meta = {
        "date": date,
        "source": URL_TPL,
        "started_at": started,
        "finished_at": dt.datetime.now().isoformat(timespec="seconds"),
        "pool": total,
        "attempted": len(pool),
        "success": len(success),
        "empty": len(empty),
        "failed": len(failed),
        "failed_codes": [f["code"] for f in failed],
        "rate": rate,
        "concurrency": concurrency,
        "complete": (limit is None or limit <= 0) and not dry_run,
        "sample": bool(limit and limit > 0) or dry_run,
        "note": "同花顺接口原始响应文本，未经任何加工；一票一文件，文件名为 6 位代码",
    }
    if not dry_run:
        meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    return {"status": "ok", "date": date, "dir": str(day_dir),
            "attempted": len(pool), "success": len(success), "empty": len(empty),
            "failed": len(failed), "meta": meta}


def fetch_temp(codes, ttl: float = MEM_TTL, force: bool = False,
               limiter: RateLimiter | None = None) -> dict:
    """临时功能：只放进程内存，不写任何文件。返回值直接供调用方使用。"""
    codes = [str(c).strip().zfill(6) for c in codes]
    now = time.monotonic()
    out: dict[str, dict] = {}
    miss: list[str] = []
    with _mem_lock:
        for code in codes:
            hit = _mem.get(code)
            if hit and not force and now - hit[0] < ttl:
                out[code] = hit[1]
            else:
                miss.append(code)
    if miss:
        limiter = limiter or RateLimiter(DEFAULT_RATE)
        for code in miss:
            res = fetch_one(code, limiter)
            data = res["data"] if res["ok"] else {"error": res.get("error")}
            with _mem_lock:
                _mem[code] = (time.monotonic(), data)
            out[code] = data
    return out


def status(date: str | None = None) -> dict:
    date = date or dt.date.today().isoformat()
    day_dir = DATA_ROOT / date
    meta = None
    meta_path = day_dir / "_meta.json"
    if meta_path.exists():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            meta = None
    files = len(list(day_dir.glob("[0-9][0-9][0-9][0-9][0-9][0-9].json"))) if day_dir.exists() else 0
    return {"date": date, "dir": str(day_dir), "exists": day_dir.exists(),
            "stock_files": files, "complete": bool(meta and meta.get("complete")), "meta": meta}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="获取大红球数据")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("scheduled", help="定点功能：全市场原始数据按日期归档")
    p.add_argument("--date", help="YYYY-MM-DD，默认今天")
    p.add_argument("--limit", type=int, help="只抓前 N 只（冒烟测试，不标记完成）")
    p.add_argument("--force", action="store_true", help="忽略当天已完成标记，强制重抓")
    p.add_argument("--concurrency", type=int, default=DEFAULT_CONCURRENCY)
    p.add_argument("--rate", type=float, default=DEFAULT_RATE)
    p.add_argument("--dry-run", action="store_true", help="只抓不写文件")

    p = sub.add_parser("temp", help="临时功能：按需抓取，只放内存不落盘")
    p.add_argument("codes", nargs="+", help="6 位股票代码，可多只")
    p.add_argument("--ttl", type=float, default=MEM_TTL, help="内存缓存秒数")
    p.add_argument("--force", action="store_true", help="跳过内存缓存强制重抓")

    p = sub.add_parser("status", help="查看某天归档状态")
    p.add_argument("--date")

    sub.add_parser("stocks", help="打印股票池数量")

    args = ap.parse_args(argv)

    if args.cmd == "scheduled":
        result = run_scheduled(args.date, args.limit, args.force,
                               args.concurrency, args.rate, args.dry_run)
    elif args.cmd == "temp":
        data = fetch_temp(args.codes, args.ttl, args.force)
        result = {"mode": "temp", "in_memory": True, "written_to_disk": False,
                  "ttl": args.ttl, "count": len(data), "data": data}
    elif args.cmd == "status":
        result = status(args.date)
    else:
        result = {"pool": len(load_pool()), "source": str(STOCKS_JSON)}

    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
