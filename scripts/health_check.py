# -*- coding: utf-8 -*-
"""辅助交易系统 · 自检

用法：
  python scripts/health_check.py            # 全量（含联网探测，10~40s）
  python scripts/health_check.py --fast     # 跳过联网探测（3s）
  python scripts/health_check.py --code 300750

判定：全部通过退出码 0；有 ❌ 退出码 1；只有 ⚠️ 仍算通过。
"""
from __future__ import annotations

import argparse
import json
import socket
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "apps" / "fenshi"
PORT = 8773
MARKET = ROOT / "apps" / "market"
MARKET_PORT = 8771
ZT = ROOT / "apps" / "zt_analysis"

OK, WARN, BAD = "✅", "⚠️ ", "❌"
results: list[tuple[str, str]] = []


def add(level: str, name: str, detail: str = "") -> None:
    results.append((level, name, detail))
    print(f"{level} {name}" + (f" — {detail}" if detail else ""))


def _opener():
    """本机有全局代理（127.0.0.1:54327），必须绕过，否则自检自己会 502。"""
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def http(path: str, timeout: float = 30, port: int = PORT) -> tuple[int, bytes]:
    with _opener().open(f"http://127.0.0.1:{port}{path}", timeout=timeout) as r:
        return r.status, r.read()


def port_open(port: int = PORT) -> bool:
    with socket.socket() as s:
        s.settimeout(1.0)
        return s.connect_ex(("127.0.0.1", port)) == 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--code", default="002685", help="用于取数抽查的股票代码")
    ap.add_argument("--fast", action="store_true", help="跳过联网/数据源探测")
    a = ap.parse_args(argv)

    print("=" * 56)
    print(" 辅助交易系统 · 自检    root=%s" % ROOT)
    print("=" * 56)

    # 1. 目录与版本
    ver = (ROOT / "VERSION").read_text(encoding="utf-8").strip() if (ROOT / "VERSION").exists() else "?"
    add(OK if ver != "?" else BAD, "版本文件", "v" + ver if ver != "?" else "VERSION 缺失")
    for rel in ("apps/fenshi/server.py", "apps/fenshi/template.html",
                "apps/market/market_server.py", "apps/market/index.html",
                "apps/zt_analysis/analyze.py",
                "docs/01_需求规格.md", "AGENTS.md", "PROJECT_STATE.md"):
        p = ROOT / rel
        add(OK if p.exists() else BAD, "必需文件", rel + ("" if p.exists() else " 缺失"))

    # 2. Python 依赖
    try:
        import requests  # noqa: F401
        add(OK, "依赖 requests", requests.__version__)
    except Exception:
        add(WARN, "依赖 requests", "未安装：pip install requests（东财取数会降级）")

    # 3. 代码可编译
    bad = []
    for app in (APP, MARKET, ZT):
        for py in app.glob("*.py"):
            try:
                compile(py.read_text(encoding="utf-8"), str(py), "exec")
            except SyntaxError as e:
                bad.append(f"{app.name}/{py.name}:{e.lineno}")
    add(OK if not bad else BAD, "Python 语法", "全部通过" if not bad else ", ".join(bad))

    # 4. 端口
    up = port_open()
    add(OK if up else BAD, "端口 %d" % PORT, "监听中" if up else "未启动：scripts\\start.bat")

    # 5. 页面与接口
    if up:
        try:
            st, body = http("/")
            html = body.decode("utf-8", "replace")
            ok = st == 200 and "分时" in html and "__DATA__" not in html.split("<script")[-1][:200]
            add(OK if ok else BAD, "首页渲染", f"HTTP {st}, {len(body)} 字节")
        except Exception as e:
            add(BAD, "首页渲染", repr(e)[:120])

        if not a.fast:
            try:
                st, body = http(f"/api/fenshi?code={a.code}&source=auto", 60)
                d = json.loads(body)
                pts = len(d.get("points") or [])
                pre = d.get("pre_close") or 0
                bk = (d.get("source") or {}).get("backend", "?")
                ok = st == 200 and pts >= 200 and pre > 0
                add(OK if ok else BAD, "分时接口 %s" % a.code,
                    f"{pts} 点 / 昨收 {pre} / 源 {bk}")
                if pts < 240:
                    add(WARN, "分时点数", "少于 240，可能是盘中未走完或降级源")
            except Exception as e:
                add(BAD, "分时接口", repr(e)[:160])

            try:
                st, body = http(f"/api/days?code={a.code}")
                d = json.loads(body)
                if isinstance(d, list):
                    days = d
                elif isinstance(d, dict):
                    days = d.get("days") or d.get("list") or []
                else:
                    days = []
                add(OK if days else WARN, "交易日列表", f"{len(days)} 天")
            except Exception as e:
                add(WARN, "交易日列表", repr(e)[:120])

            try:
                st, body = http("/api/search?q=%E5%B9%B3%E5%AE%89")
                d = json.loads(body)
                items = d.get("items") or d.get("list") or []
                add(OK if items else WARN, "名称搜索", f"「平安」命中 {len(items)} 条")
            except Exception as e:
                add(WARN, "名称搜索", repr(e)[:120])
    else:
        add(WARN, "接口抽查", "服务未启动，已跳过")

    # 5b. 大盘盘面（8771）
    mup = port_open(MARKET_PORT)
    add(OK if mup else WARN, "端口 %d（盘面）" % MARKET_PORT,
        "监听中" if mup else "未启动：scripts\\start_market.bat（不影响分时）")
    if mup:
        try:
            st, body = http("/", port=MARKET_PORT)
            html = body.decode("utf-8", "replace")
            ok = st == 200 and "指数" in html
            add(OK if ok else BAD, "盘面首页", f"HTTP {st}, {len(body)} 字节")
        except Exception as e:
            add(BAD, "盘面首页", repr(e)[:120])
        if not a.fast:
            try:
                st, body = http("/api/overview", 40, port=MARKET_PORT)
                d = json.loads(body)
                n = len(d.get("indexes") or [])
                amt = (d.get("total") or {}).get("amount") or 0
                add(OK if st == 200 and n >= 5 else WARN, "盘面接口",
                    f"{n} 个指数 / 总成交额 {amt / 1e8:.2f} 亿 / {d.get('status', '?')}")
            except Exception as e:
                add(WARN, "盘面接口", repr(e)[:140])

    # 5c. 盘后复盘产物
    rep = sorted((ZT / "reports").glob("*.html")) if (ZT / "reports").exists() else []
    add(OK if rep else WARN, "复盘产物", f"{len(rep)} 个 HTML 报告" if rep
        else "未生成：cd apps/zt_analysis && python analyze.py && python gen_html.py")

    # 6. 缓存
    cf = list((APP / "cache" / "fenshi").glob("*.json")) if (APP / "cache" / "fenshi").exists() else []
    add(OK if cf else WARN, "磁盘缓存", f"{len(cf)} 个分时文件")

    # 7. git
    try:
        cp = subprocess.run(["git", "-C", str(ROOT), "status", "--porcelain"],
                            capture_output=True, text=True, timeout=10)
        dirty = [l for l in cp.stdout.splitlines() if l.strip()]
        add(OK if not dirty else WARN, "git 工作区",
            "干净" if not dirty else f"{len(dirty)} 个未提交改动")
    except Exception:
        add(WARN, "git", "不可用或未初始化为仓库")

    nbad = sum(1 for lv, *_ in results if lv == BAD)
    nwarn = sum(1 for lv, *_ in results if lv == WARN)
    print("-" * 56)
    print(f"结果：{len(results)} 项，{nbad} 个错误，{nwarn} 个提示")
    print("=" * 56)
    return 0 if nbad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
