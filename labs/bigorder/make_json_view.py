# -*- coding: utf-8 -*-
"""
大单数据 · 可折叠 JSON 查看器生成器

用法:
    python make_json_view.py                     # 默认 002685
    python make_json_view.py --code 600252

产出（全部在 labs/bigorder/ 内）:
    data/bigorder_<code>_<日期>_<时分>.json     当日盘中实时快照（落盘）
    data_查看器_<code>.html                      自包含单文件，双击即看，可逐节点折叠

不启动任何服务，不改 apps/fenshi，不动 8773。
"""
import argparse
import html
import json
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

BASE = Path(__file__).resolve().parent
DATA = BASE / "data"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "Chrome/120.0 Safari/537.36")
BIG_URL = "https://vaserviece.10jqka.com.cn/Level2/index.php?op=mainMonitorDetail&stockcode={}"


def curl(url: str) -> bytes:
    r = subprocess.run(
        ["curl.exe", "-4", "-sS", "-m", "25", "--compressed", "--noproxy", "*",
         "-H", "User-Agent: " + UA,
         "-H", "Referer: https://vaserviece.10jqka.com.cn/Level2/index.php",
         url],
        capture_output=True,
    )
    if r.returncode != 0 or not r.stdout:
        raise RuntimeError("curl 失败: " + r.stderr.decode("utf-8", "ignore")[:160])
    return r.stdout


def fetch_live(code: str):
    """同花顺偶发返回截断/非 JSON，重试并校验完整性。"""
    last = ""
    for k in range(5):
        try:
            raw = curl(BIG_URL.format(code))
            d = json.loads(raw.decode("utf-8", "ignore"))
            if d.get("errorcode") != 0:
                raise RuntimeError("errorcode=%s msg=%s" % (d.get("errorcode"), d.get("msg")))
            if not isinstance(d.get("list"), list) or not d.get("pricechange"):
                raise RuntimeError("缺少 list / pricechange（可能是截断数据）")
            return d, raw
        except Exception as e:
            last = str(e)[:120]
            time.sleep(0.8 * (k + 1))
    raise RuntimeError("重试 5 次仍失败：" + last)


def scan_lines(lines):
    """逐字符扫描 pretty JSON，为每行标注：起始深度、是否为容器起点、配对闭合行。"""
    stack = []
    pairs = {}
    depths = {}
    opens = set()
    for idx, ln in enumerate(lines):
        in_str = False
        esc = False
        for ch in ln:
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
            else:
                if ch == '"':
                    in_str = True
                elif ch in "{[":
                    depths[idx] = len(stack)
                    opens.add(idx)
                    stack.append(idx)
                elif ch in "}]":
                    if stack:
                        oi = stack.pop()
                        pairs[oi] = idx
    return opens, pairs, depths


def brief(d, label, source, fetched):
    t = d.get("title") or {}
    lst = d.get("list") or []
    pc = d.get("pricechange") or []
    def tm(x, key="1"):
        v = str(x.get(key, ""))[-4:]
        return v[:2] + ":" + v[2:] if len(v) == 4 else str(x.get(key, ""))
    ctimes = sorted(str(x.get("ctime", "")) for x in lst if x.get("ctime"))
    return {
        "label": label,
        "source": source,
        "fetched": fetched,
        "name": t.get("stockname", "?"),
        "code": t.get("stockcode", "?"),
        "price": t.get("price", "-"),
        "profit": t.get("profit", "-"),
        "mainbuy": t.get("mainbuy", "-"),
        "mainsell": t.get("mainsell", "-"),
        "istrade": t.get("istrade", "-"),
        "listLen": len(lst),
        "listRange": (ctimes[0] + " ~ " + ctimes[-1]) if ctimes else "-",
        "pcLen": len(pc),
        "pcRange": (tm(pc[0]) + " ~ " + tm(pc[-1])) if pc else "-",
        "pcFirst": pc[0].get("2525646", "-") if pc else "-",
        "pcLast": pc[-1].get("2525646", "-") if pc else "-",
        "lines": json.dumps(d, ensure_ascii=False, indent=2).split("\n"),
    }


def build_payload(ds):
    out = []
    for d in ds:
        lines = d["lines"]
        opens, pairs, depths = scan_lines(lines)
        node_rows = []
        for i in sorted(opens):
            node_rows.append({"open": i, "close": pairs.get(i, i), "depth": depths.get(i, 0)})
        out.append({
            "meta": {k: v for k, v in d.items() if k != "lines"},
            "lines": lines,
            "nodes": node_rows,
        })
    return out


HTML = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>大单数据 · 可折叠 JSON 查看器</title>
<style>
  :root{
    --bg:#0d1117; --panel:#151b24; --line:#242c38; --txt:#d8dee9; --sub:#8692a5;
    --faint:#4d5867; --key:#7fb0ff; --str:#a8d8a0; --num:#e3b778; --bool:#c792ea;
    --null:#7a8699; --punct:#6f7b8c; --accent:#4c8dff; --up:#f0616d; --down:#3fc08a;
    --hover:#1b2330; --sel:#233043;
  }
  *{box-sizing:border-box}
  body{margin:0;background:var(--bg);color:var(--txt);
    font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif;
    font-size:13px;line-height:1.55}
  header{position:sticky;top:0;z-index:20;background:var(--panel);border-bottom:1px solid var(--line);
    padding:12px 18px;display:flex;flex-wrap:wrap;gap:10px;align-items:center}
  h1{font-size:15px;margin:0 8px 0 0;font-weight:650;white-space:nowrap}
  .sub{color:var(--sub);font-size:12px;margin-right:6px}
  select,button,input{background:#1b2330;color:var(--txt);border:1px solid var(--line);
    border-radius:7px;padding:5px 10px;font-size:12.5px;outline:none;font-family:inherit}
  select:hover,button:hover{border-color:#3a4c66;background:#222c3c}
  button{cursor:pointer}
  button.primary{background:#21406e;border-color:#2f5da0;color:#dbe9ff}
  input[type=search]{width:170px}
  input[type=search]:focus{border-color:var(--accent)}
  .spacer{flex:1}
  .info{background:var(--panel);border-bottom:1px solid var(--line);padding:12px 18px;
    display:grid;grid-template-columns:repeat(auto-fit,minmax(148px,1fr));gap:10px 18px}
  .kv{min-width:0}
  .kv .k{color:var(--sub);font-size:11.5px;letter-spacing:.3px}
  .kv .v{font-size:14px;font-weight:600;margin-top:2px;font-variant-numeric:tabular-nums;
    white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  .v.red{color:var(--up)} .v.green{color:var(--down)} .v.blue{color:var(--key)}
  .codewrap{padding:14px 0 80px;overflow-x:auto}
  .row{display:flex;min-height:20px;white-space:pre;font-family:ui-monospace,SFMono-Regular,Consolas,
    "Liberation Mono",monospace;font-size:12.5px;line-height:20px}
  .row:hover{background:var(--hover)}
  .row.hit{background:var(--sel)}
  .ln{width:58px;flex:none;text-align:right;padding-right:12px;color:var(--faint);
    user-select:none;border-right:1px solid var(--line);margin-right:10px}
  .tg{width:20px;flex:none;text-align:center;color:var(--accent);cursor:pointer;user-select:none}
  .tg:hover{color:#fff}
  .tg.empty{color:transparent;cursor:default}
  .code{flex:none;padding-right:24px}
  .key{color:var(--key)} .str{color:var(--str)} .num{color:var(--num)}
  .bool{color:var(--bool)} .null{color:var(--null)} .punct{color:var(--punct)}
  .fold{color:var(--faint);font-style:italic;margin-left:10px;font-family:inherit;font-size:11.5px}
  .hidden{display:none}
  mark{background:#8a6d1f;color:#ffe9a8;border-radius:2px}
  footer{position:fixed;bottom:0;left:0;right:0;background:var(--panel);border-top:1px solid var(--line);
    padding:7px 18px;color:var(--sub);font-size:11.5px;display:flex;gap:18px;flex-wrap:wrap}
  footer b{color:var(--txt);font-weight:600}
</style>
</head>
<body>
<header>
  <h1>大单数据 · 可折叠查看器</h1>
  <span class="sub">原始 JSON 原样，只加缩进 / 行号 / 折叠，未做任何加工</span>
  <select id="ds"></select>
  <button id="bTop">只展开顶层</button>
  <button id="bL2">展开到第 2 层</button>
  <button id="bAll">全部展开</button>
  <button id="bFold" class="primary">全部折叠</button>
  <button id="jTitle">↓ title</button>
  <button id="jList">↓ list</button>
  <button id="jPc">↓ pricechange</button>
  <span class="spacer"></span>
  <input type="search" id="q" placeholder="搜索字段 / 数值…">
  <button id="bClr">清除</button>
</header>

<div class="info" id="info"></div>
<div class="codewrap" id="codewrap"></div>

<footer>
  <span>点击行首 <b>▾ / ▸</b> 折叠或展开该节点</span>
  <span><b>第 N 层</b> = 括号嵌套深度，顶层为第 0 层；默认展开到第 2 层</span>
  <span>折叠后行尾 <b>⋯ N 行</b> 是被收起的行数</span>
  <span><b>↓ 按钮</b> = 直接跳到该顶层键并展开它</span>
  <span id="stat"></span>
</footer>

<script type="application/json" id="payload">__PAYLOAD__</script>
<script>
const DS = JSON.parse(document.getElementById('payload').textContent);
let cur = 0, collapsed = new Set(), rows = [], keyword = '';

const esc = s => s.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
function hl(line){
  let out = '', i = 0;
  const re = /("(?:\\.|[^"\\])*")(\s*:)?|(-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)|\b(true|false)\b|\b(null)\b/g;
  let m;
  while((m = re.exec(line))){
    out += esc(line.slice(i, m.index));
    if(m[1] !== undefined){
      if(m[2] !== undefined) out += '<span class="key">' + esc(m[1]) + '</span><span class="punct">' + esc(m[2]) + '</span>';
      else out += '<span class="str">' + esc(m[1]) + '</span>';
    } else if(m[3] !== undefined) out += '<span class="num">' + esc(m[3]) + '</span>';
    else if(m[4] !== undefined) out += '<span class="bool">' + esc(m[4]) + '</span>';
    else out += '<span class="null">' + esc(m[5]) + '</span>';
    i = re.lastIndex;
  }
  out += esc(line.slice(i));
  if(keyword){
    try{
      const rx = new RegExp('(' + keyword.replace(/[.*+?^${}()|[\]\\]/g,'\\$&') + ')','gi');
      out = out.replace(rx, '<mark>$1</mark>');
    }catch(e){}
  }
  return out;
}

function render(){
  const d = DS[cur];
  const nodes = d.nodes;
  const byOpen = new Map(nodes.map(n => [n.open, n]));
  const wrap = document.getElementById('codewrap');
  const parts = [];
  let visible = 0;
  for(let i = 0; i < d.lines.length; i++){
    let hide = false, owner = null;
    for(const c of collapsed){
      const n = byOpen.get(c);
      if(n && i > c && i <= n.close){ hide = true; owner = n; break; }
    }
    let foldTip = '';
    if(!hide && byOpen.has(i) && collapsed.has(i)){
      foldTip = '<span class="fold">⋯ ' + (byOpen.get(i).close - i) + ' 行</span>';
    }
    if(hide) continue;
    visible++;
    const n = byOpen.get(i);
    const isNode = !!n;
    const isCollapsed = isNode && collapsed.has(i);
    const tg = isNode
      ? '<span class="tg" data-i="' + i + '">' + (isCollapsed ? '▸' : '▾') + '</span>'
      : '<span class="tg empty">·</span>';
    const hit = keyword && d.lines[i].toLowerCase().includes(keyword.toLowerCase()) ? ' hit' : '';
    parts.push('<div class="row' + hit + '"><span class="ln">' + (i+1) + '</span>' + tg +
               '<span class="code">' + hl(d.lines[i]) + foldTip + '</span></div>');
  }
  wrap.innerHTML = parts.join('');
  wrap.querySelectorAll('.tg[data-i]').forEach(el => {
    el.onclick = () => {
      const i = +el.dataset.i;
      if(collapsed.has(i)) collapsed.delete(i); else collapsed.add(i);
      render();
    };
  });
  document.getElementById('stat').innerHTML =
    '<b>' + visible + '</b> / ' + d.lines.length + ' 行可见 · ' + collapsed.size + ' 个节点折叠';
}

function level(n){
  collapsed = new Set();
  for(const x of DS[cur].nodes) if(x.depth >= n) collapsed.add(x.open);
  render();
}
function info(){
  const m = DS[cur].meta;
  const cls = v => String(v).startsWith('-') ? 'green' : (String(v).startsWith('+') ? 'red' : '');
  const items = [
    ['数据源', m.source], ['抓取时刻', m.fetched], ['股票', m.name + ' ' + m.code],
    ['最新价', m.price], ['涨跌幅', m.profit, cls(m.profit)],
    ['主力买入', m.mainbuy], ['主力卖出', m.mainsell], ['istrade', String(m.istrade)],
    ['list 笔数', m.listLen], ['list 时间范围', m.listRange],
    ['pricechange 点数', m.pcLen], ['pricechange 范围', m.pcRange],
    ['首点涨跌幅', m.pcFirst + '%'], ['末点涨跌幅', m.pcLast + '%'],
  ];
  document.getElementById('info').innerHTML = items.map(([k,v,c]) =>
    '<div class="kv"><div class="k">' + k + '</div><div class="v ' + (c||'') + '">' + esc(String(v)) + '</div></div>'
  ).join('');
}

const sel = document.getElementById('ds');
DS.forEach((d,i) => {
  const o = document.createElement('option');
  o.value = i; o.textContent = d.meta.label; sel.appendChild(o);
});
sel.onchange = () => { cur = +sel.value; collapsed = new Set(); info(); render(); };
document.getElementById('bTop').onclick  = () => level(1);
document.getElementById('bL2').onclick   = () => level(2);
document.getElementById('bAll').onclick  = () => { collapsed = new Set(); render(); };
document.getElementById('bFold').onclick = () => level(0);
document.getElementById('bClr').onclick  = () => { keyword=''; document.getElementById('q').value=''; render(); };
function jump(key){
  const d = DS[cur];
  const target = d.lines.findIndex(l => l.includes('"' + key + '"'));
  if(target < 0) return;
  for(const x of d.nodes) if(x.open <= target && x.close >= target) collapsed.delete(x.open);
  render();
  const ln = [...document.querySelectorAll('.row .ln')].find(e => e.textContent === String(target + 1));
  if(ln){
    ln.parentElement.scrollIntoView({block:'center'});
    ln.parentElement.style.background = '#2a3a55';
  }
}
document.getElementById('jTitle').onclick = () => jump('title');
document.getElementById('jList').onclick  = () => jump('list');
document.getElementById('jPc').onclick    = () => jump('pricechange');
let timer;
document.getElementById('q').oninput = e => {
  clearTimeout(timer);
  timer = setTimeout(() => { keyword = e.target.value.trim(); render(); }, 180);
};
info();
level(2);
</script>
</body>
</html>
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--code", default="002685")
    ap.add_argument("--no-fetch", action="store_true",
                    help="不重新抓数，复用 data/ 里最新的一份已落盘实时快照")
    args = ap.parse_args()
    code = args.code
    DATA.mkdir(exist_ok=True)
    now = datetime.now()
    stamp = now.strftime("%Y%m%d_%H%M")

    ds = []
    # 1) 当日盘中实时
    if args.no_fetch:
        cands = sorted(DATA.glob("bigorder_%s_2*.json" % code),
                       key=lambda p: p.stat().st_mtime)
        if cands:
            lp = cands[-1]
            d = json.loads(lp.read_bytes().decode("utf-8", "ignore"))
            mt = datetime.fromtimestamp(lp.stat().st_mtime)
            ds.append(brief(d, "%s 盘中实时（%s 抓取）" % (mt.strftime("%m-%d %H:%M"), mt.strftime("%H:%M")),
                            "同花顺 Level2 mainMonitorDetail · 当日实时快照（已落盘）",
                            mt.strftime("%Y-%m-%d %H:%M:%S")))
            print("OK 复用快照: %s (list=%d 笔, pricechange=%d 点)" %
                  (lp.name, len(d["list"]), len(d["pricechange"])))
        else:
            print("! --no-fetch 但没找到已落盘快照")
    else:
        try:
            d, raw = fetch_live(code)
            live_path = DATA / ("bigorder_%s_%s.json" % (code, stamp))
            live_path.write_bytes(raw)
            ds.append(brief(d, "%s 盘中实时（%s 抓取）" % (now.strftime("%m-%d %H:%M"), now.strftime("%H:%M")),
                            "同花顺 Level2 mainMonitorDetail · 当日实时快照",
                            now.strftime("%Y-%m-%d %H:%M:%S")))
            print("OK 实时抓取: list=%d 笔, pricechange=%d 点 -> %s" %
                  (len(d["list"]), len(d["pricechange"]), live_path.name))
        except Exception as e:
            print("! 今日实时抓取失败: %s" % e)

    # 2) 已留存的历史全天快照
    hist = DATA / ("bigorder_%s.json" % code)
    if hist.exists():
        try:
            hd = json.loads(hist.read_text(encoding="utf-8"))
            ds.append(brief(hd, "历史全天快照（%s）" % hist.name,
                            "项目内已留存 · 收盘后全天数据",
                            "留存文件 " + hist.name))
            print("OK 载入历史: %s" % hist.name)
        except Exception as e:
            print("! 历史快照读取失败: %s" % e)

    if not ds:
        print("没有任何可用数据，退出")
        sys.exit(1)

    payload = json.dumps(build_payload(ds), ensure_ascii=False, separators=(",", ":"))
    payload = payload.replace("</", "<\\/")
    out = BASE / ("data_查看器_%s.html" % code)
    out.write_text(HTML.replace("__PAYLOAD__", payload), encoding="utf-8")
    print("OK 查看器: %s (%d 字节)" % (out, out.stat().st_size))
    print("OUT=" + str(out))


if __name__ == "__main__":
    main()
