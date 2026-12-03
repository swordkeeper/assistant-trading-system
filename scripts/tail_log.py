# -*- coding: utf-8 -*-
"""打印日志尾部若干行（status.bat 用，避免依赖 PowerShell）。"""
import sys
from pathlib import Path

p = Path(sys.argv[1]) if len(sys.argv) > 1 else None
n = int(sys.argv[2]) if len(sys.argv) > 2 else 12
if not p or not p.exists():
    print("  今天没有日志")
else:
    lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
    for line in lines[-n:]:
        print("  " + line)
