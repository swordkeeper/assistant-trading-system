# -*- coding: utf-8 -*-
"""项目备份：代码 + 文档 + 配置打成 zip，放到 backups/。

不含：cache/（可重新抓）、logs/、.git/、docs/sessions/raw/（大文件）。
用法：
  python scripts/backup.py            # 按当前版本与日期命名
  python scripts/backup.py --full     # 连缓存和原始会话一起（体积大）
"""
from __future__ import annotations

import argparse
import os
import sys
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXCLUDE_DIRS = {".git", "logs", "backups", "__pycache__", "cache", "raw", ".idea", ".vscode"}
EXCLUDE_EXT = {".pyc", ".pyo", ".tmp", ".log"}


def collect(full: bool) -> list[Path]:
    files = []
    for base, dirs, names in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in EXCLUDE_DIRS]
        if full and Path(base).name == "raw":
            dirs[:] = []
        for n in names:
            p = Path(base) / n
            if p.suffix.lower() in EXCLUDE_EXT:
                continue
            if not full and p.stat().st_size > 30 * 1024 * 1024:
                continue
            files.append(p)
    return files


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--full", action="store_true", help="包含缓存与原始会话记录")
    a = ap.parse_args(argv)

    ver = (ROOT / "VERSION").read_text(encoding="utf-8").strip() if (ROOT / "VERSION").exists() else "0.0.0"
    stamp = time.strftime("%Y%m%d_%H%M")
    outdir = ROOT / "backups"
    outdir.mkdir(exist_ok=True)
    out = outdir / f"assistant-trading-system_v{ver}_{stamp}{'_full' if a.full else ''}.zip"

    files = collect(a.full)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for p in files:
            z.write(p, p.relative_to(ROOT).as_posix())
    size = out.stat().st_size / 1024 / 1024
    print(f"已备份 {len(files)} 个文件 → {out}  ({size:.2f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
