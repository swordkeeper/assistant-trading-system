# -*- coding: utf-8 -*-
"""偶尔运行一次：把全市场 A 股「代码 ↔ 名称」下载到 data/stocks.json。

用法：python update_stocks.py   （或双击同目录的「更新股票列表.bat」）

代码和名称基本不变，平时完全不用跑；十天半个月跑一次，看看有没有新股票
进来就行。生成的文件由 8773 服务读取，用来做「代码前几位」的自动补全，
服务本身不联网下载这份表。

没有新股票、网络不通或数据太少时都不会把原文件写坏。
"""
from __future__ import annotations

import concurrent.futures as cf
import json
import re
import socket
import subprocess
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlencode

import requests


def _force_ipv4() -> None:
    """东财域名优先返回 AAAA，本机 IPv6 出口不通时会全部超时，锁成 IPv4。"""
    try:
        import urllib3.util.connection as uc
        uc.allowed_gai_family = lambda: socket.AF_INET
    except Exception:
        pass


_force_ipv4()

BASE = Path(__file__).resolve().parent
OUT = BASE / "data" / "stocks.json"
LAST_ERR = [""]

HOSTS = ["push2.eastmoney.com", "82.push2.eastmoney.com", "push2delay.eastmoney.com"]
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")
HEADERS = {"User-Agent": UA, "Referer": "https://quote.eastmoney.com/"}
UT = "fa5fd1943c7b386f172d6893dbfba10b"
# 沪 A / 深 A（主板+创业板）/ 京 A
FS = "m:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23,m:0+t:81+s:2048"


def params(pn: int) -> dict:
    return {
        "pn": str(pn), "pz": "100", "po": "1", "np": "1",
        "fltt": "2", "invt": "2", "fid": "f12", "fs": FS,
        "fields": "f12,f14", "ut": UT,
    }


def fetch_page(pn: int) -> tuple[list, int]:
    """取一页，返回 (行, 全市场总数)。requests 直连 → 换域名 → 系统 curl 兜底。"""
    for host in HOSTS:
        try:
            s = requests.Session()
            s.trust_env = False           # 本机系统代理会把东财请求带歪
            r = s.get("https://%s/api/qt/clist/get" % host,
                      params=params(pn), headers=HEADERS, timeout=9)
            if r.status_code == 200 and r.text.lstrip().startswith("{"):
                d = r.json().get("data") or {}
                return (d.get("diff") or []), int(d.get("total") or 0)
        except Exception as e:
            LAST_ERR[0] = "requests %s: %s" % (host, e)
    for host in HOSTS:
        url = "https://%s/api/qt/clist/get?%s" % (host, urlencode(params(pn)))
        try:
            out = subprocess.run(
                ["curl", "-4", "-sS", "-m", "12", "--noproxy", "*",
                 "-H", "User-Agent: " + UA,
                 "-H", "Referer: https://quote.eastmoney.com/", url],
                capture_output=True, timeout=17)
            txt = out.stdout.decode("utf-8", "ignore").strip()
            if txt.startswith("{"):
                d = json.loads(txt).get("data") or {}
                return (d.get("diff") or []), int(d.get("total") or 0)
        except Exception as e:
            LAST_ERR[0] = "curl %s: %s" % (host, e)
    return [], 0


def one_page(pn: int) -> list:
    return fetch_page(pn)[0]


def main() -> int:
    old = {}
    if OUT.exists():
        try:
            old = {c: n for c, n in
                   (json.loads(OUT.read_text(encoding="utf-8")).get("items") or [])}
        except Exception:
            old = {}

    first, total = fetch_page(1)
    n_pages = max(1, (total + 99) // 100) if total else 60
    n_pages = min(n_pages, 120)            # 安全阀
    print("下载全市场 A 股代码表：共 %d 只，%d 页 …" % (total, n_pages))

    pages = [first]
    if n_pages > 1:
        with cf.ThreadPoolExecutor(max_workers=6) as ex:
            pages += list(ex.map(one_page, range(2, n_pages + 1)))
    # 东财偶发断连：空页最多补 5 轮，每轮换域名重试
    for _ in range(5):
        missing = [i + 1 for i, p in enumerate(pages) if not p]
        if not missing:
            break
        time.sleep(0.6)
        with cf.ThreadPoolExecutor(max_workers=6) as ex:
            retry = list(ex.map(one_page, missing))
        for pn, rows in zip(missing, retry):
            if rows:
                pages[pn - 1] = rows

    tbl = {}
    for p in pages:
        for r in p or []:
            c = str(r.get("f12") or "").strip()
            n = str(r.get("f14") or "").strip()
            if re.fullmatch(r"\d{6}", c) and n:
                tbl[c] = n

    empty = sum(1 for p in pages if not p)
    print("本次抓到 %d 只（%d 页为空）" % (len(tbl), empty))
    if len(tbl) < 3000 and not old:
        print("× 数据太少，可能网络不通；未生成文件，请重跑一次。")
        if LAST_ERR[0]:
            print("  最后一条错误：%s" % LAST_ERR[0][:160])
        return 1

    # 老数据不丢：本次抓到的覆盖同名项，新代码补进来，总数只增不减。
    # 这样偶尔有几页断连也不会把好好的对照表写坏。
    merged = dict(old)
    merged.update(tbl)
    added = sorted(set(merged) - set(old))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({
        "updated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "count": len(merged),
        "items": sorted(merged.items()),
    }, ensure_ascii=False), encoding="utf-8")

    if not old:
        print("✓ 已写入 %s（%d 只）" % (OUT, len(merged)))
    elif added:
        print("✓ 更新完成，共 %d 只；新增 %d 只：" % (len(merged), len(added)))
        for c in added[:20]:
            print("   %s %s" % (c, merged[c]))
        if len(added) > 20:
            print("   … 还有 %d 只" % (len(added) - 20))
    else:
        print("✓ 更新完成，共 %d 只；没有新股票。" % len(merged))
    if empty:
        print("  提示：本次有 %d 页没抓到，已按「原表 + 本次抓到的」合并，不影响使用；可再跑一次补全。" % empty)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
