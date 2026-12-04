# -*- coding: utf-8 -*-
"""交接简报：任何新 session / 新同事，跑这一条就够。

输出：版本、git 状态与最近提交、服务状态、缓存规模、最近一篇会话记录、
      PROJECT_STATE 的「进行中 / 下一步」段落。

用法：python scripts/agent_brief.py
"""
from __future__ import annotations

import re
import socket
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PORT = 8773


def sh(*args, timeout=10) -> str:
    try:
        cp = subprocess.run(args, capture_output=True, text=True, timeout=timeout,
                            cwd=str(ROOT), encoding="utf-8", errors="replace")
        out = (cp.stdout or cp.stderr or "").strip()
        if "not a git repository" in out:
            return ""
        return out
    except Exception as e:
        return f"(不可用：{e})"


def section(title: str) -> None:
    print("\n" + "─" * 60)
    print(title)
    print("─" * 60)


def main() -> int:
    ver = (ROOT / "VERSION").read_text(encoding="utf-8").strip() if (ROOT / "VERSION").exists() else "?"

    print("=" * 60)
    print(f" assistant-trading-system · 交接简报    v{ver}")
    print(f" 根目录：{ROOT}")
    print("=" * 60)

    section("1. 这是什么 / 从哪读起")
    print("  读 AGENTS.md（铁律+命令+代码地图）→ PROJECT_STATE.md（当前状态）")
    print("  文档：docs/02_系统架构.md · docs/03_数据源与取数链路.md · docs/05_运维手册.md")

    section("2. git")
    print("  分支：" + (sh("git", "rev-parse", "--abbrev-ref", "HEAD") or "?"))
    print("  最近提交：")
    for line in sh("git", "log", "--oneline", "-5").splitlines() or ["  (无)"]:
        print("    " + line)
    st = sh("git", "status", "--porcelain")
    print("  未提交改动：" + ("无" if not st else f"{len(st.splitlines())} 个"))
    if st:
        for line in st.splitlines()[:8]:
            print("    " + line)
    tag = sh("git", "describe", "--tags", "--abbrev=0")
    if tag:
        print("  最近 tag：" + tag)

    section("3. 服务")
    up = False
    with socket.socket() as s:
        s.settimeout(1.0)
        up = s.connect_ex(("127.0.0.1", PORT)) == 0
    print(f"  端口 {PORT}：" + ("在跑 ✅" if up else "未启动（用 scripts\\start.bat）"))
    if up:
        try:
            o = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with o.open(f"http://127.0.0.1:{PORT}/", timeout=10) as r:
                print(f"  首页：HTTP {r.status}")
        except Exception as e:
            print(f"  首页：访问失败 {e}")

    section("4. 数据")
    cf = list((ROOT / "apps" / "fenshi" / "cache" / "fenshi").glob("*.json"))
    print(f"  分时磁盘缓存：{len(cf)} 个文件")
    if cf:
        newest = max(cf, key=lambda p: p.stat().st_mtime)
        import datetime as dt
        print(f"  最新一份：{newest.name} ({dt.datetime.fromtimestamp(newest.stat().st_mtime):%Y-%m-%d %H:%M})")

    section("5. 会话记录（最近 3 篇）")
    sess = sorted((ROOT / "docs" / "sessions").glob("*.md"), key=lambda p: p.name, reverse=True)
    sess = [p for p in sess if p.name != "README.md"][:3]
    for p in sess:
        print(f"  · {p.name}")
    if not sess:
        print("  (还没有)")

    section("6. 当前进度（摘自 PROJECT_STATE.md）")
    ps = ROOT / "PROJECT_STATE.md"
    if ps.exists():
        txt = ps.read_text(encoding="utf-8")
        for head in ("## 2. 进行中", "## 3. 下一步"):
            m = re.search(re.escape(head) + r"(.*?)(?=\n## |\Z)", txt, re.S)
            if m:
                print(f"  {head[3:]}")
                for line in m.group(1).strip().splitlines()[:12]:
                    print("   " + line)
    print("\n" + "=" * 60)
    print(" 下一步：读 AGENTS.md 第 5 节「常见任务怎么做」，然后开始。")
    print("=" * 60)
    return 0


if __name__ == "__main__":
    sys.exit(main())
