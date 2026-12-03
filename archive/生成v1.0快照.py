# -*- coding: utf-8 -*-
"""打 v1.0 里程碑：生成不含「叠加对比」的 v1.0 快照目录。一次性脚本。"""
import re
import shutil
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
OUT = BASE / "_versions" / "v1.0_20261202"

COPY = ["server.py", "em_source.py", "tdxquant_source.py", "tdx_fenshi.py",
        "启动东财分时.bat", "启动盘中采集.bat", "启动通达信分时.bat", "CHANGELOG.md"]

CSS_START = "  /* 拖自选股到图上叠加时的高亮提示 */"
CSS_END = ".toast.show{opacity:1;transform:translateX(-50%) translateY(0)}\n"

JS_START = "/* ---------- 叠加对比 ----------"
JS_END = "/* ---------- 十字光标 ---------- */"

DROP_LINES = [
    '    <div class="ovlbar" id="ovlbar"></div>\n',
    '          <!-- 叠加线裁剪在主图区域内：别的股票振幅更大时，超出部分直接截掉而不是画到量能区 -->\n'
    '          <clipPath id="clipPlot"><rect id="clipRect" x="0" y="0" width="0" height="0"/></clipPath>\n',
    '        <g id="layerOvl" clip-path="url(#clipPlot)"></g>\n',
    '<div class="toast" id="toast"></div>\n',
    "  drawOverlays();   // 坐标系刚更新过，叠加线要按新的 S 重画\n  paintChips();\n",
    "  // 换了股票或换了交易日，叠加的对比对象就没有意义了（坐标基准变了），先清掉\n"
    "  const changed = !DATA || String(DATA.code) !== String(j.code)\n"
    "    || String(DATA.date) !== String(j.date);\n"
    "  if (changed) clearOverlay();\n",
    "  if (ok) refreshOverlays();          // 叠加股跟着一起更新\n",
]


def cut_block(s: str, start: str, end: str, keep_end=True) -> str:
    i = s.index(start)
    j = s.index(end, i)
    return s[:i] + (s[j:] if keep_end else s[j + len(end):])


def main():
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)

    tpl = (BASE / "template.html").read_text(encoding="utf-8")
    # CSS
    i = tpl.index(CSS_START)
    j = tpl.index(CSS_END, i) + len(CSS_END)
    tpl = tpl[:i] + tpl[j:]
    # JS 叠加块
    tpl = cut_block(tpl, JS_START, JS_END)
    # 零散节点 / 钩子
    for frag in DROP_LINES:
        if frag not in tpl:
            print("!! 找不到片段，请检查：", frag[:40].replace("\n", "\\n"))
            return 1
        tpl = tpl.replace(frag, "", 1)

    tpl = tpl.replace('const VER = "v1.1";', 'const VER = "v1.0";', 1)
    (OUT / "template.html").write_text(tpl, encoding="utf-8")

    # strip 后的 JS 语法自检
    js = re.findall(r"<script>(.*?)</script>", tpl, re.S)[-1]
    (OUT / "_chk.js").write_text(js, encoding="utf-8")

    for f in COPY:
        src = BASE / f
        if src.exists():
            shutil.copy2(src, OUT / f)
    for f in ("cache",):
        (OUT / f).mkdir(exist_ok=True)

    left = [k for k in ("drawOverlays", "layerOvl", "ovlbar", "addOverlay", "clipPlot")
            if k in tpl]
    print("残留叠加引用：", left or "无")
    print("v1.0 快照：", OUT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
