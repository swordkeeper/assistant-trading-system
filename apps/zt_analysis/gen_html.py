# -*- coding: utf-8 -*-
"""生成最终网页: 涨停股票全景表（概念拆分 + 点击筛选）"""
import json, html, re, os

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(BASE, "data")
REPORTS = os.path.join(BASE, "reports")
for _d in (DATA, REPORTS):
    os.makedirs(_d, exist_ok=True)

OUT = DATA
data = json.load(open(f"{OUT}/merged.json", encoding="utf-8"))
days = data["days"]
val = data["validation"]
stocks = data["stocks"]

SEP = re.compile(r"[+＋.．·、,，;；/|｜]+")

# 通达信原因中的股性/风格标签，非涨停题材，过滤掉
NOISE = {
    "微小盘股", "活跃小盘非融", "小盘股", "微盘股", "活跃股", "周期股", "绩差股", "低价股",
    "次新股", "标普道琼斯A股", "富时罗素概念", "MSCI概念", "融资融券", "深股通", "沪股通",
    "机构重仓", "基金重仓", "QFII重仓", "社保重仓", "国家队", "预亏预减", "高送转预期",
    "ST板块", "举牌概念", "股权转让", "超跌反弹",
}

def split_concepts(s):
    if not s:
        return []
    out = []
    for p in SEP.split(s):
        p = p.strip(" ·-+")
        if p and p not in out and p not in NOISE:
            out.append(p)
    return out

def board_of(code):
    if code[:2] == "68": return "科创板"
    if code[:2] == "30": return "创业板"
    return "主板"

rows = []
for code, s in sorted(stocks.items()):
    name = s["name"]
    for e in s["events"]:
        ths = split_concepts(e.get("ths_reason", ""))
        tdx = [c for c in split_concepts(e.get("tdx_reason", "")) if c not in ths]
        verified = 3 if (e.get("tdx_reason") or e.get("tdx_lianban")) else 2
        rows.append({
            "code": code, "name": name, "board": board_of(code),
            "date": e["date"], "lianban": e.get("ths_lianban") or str(e.get("tdx_lianban") or ""),
            "pct": e.get("pct_limit_day"),
            "ths": ths, "tdx": tdx,
            "detail": e.get("tdx_detail") or "",
            "verified": verified,
            "series": s["series"],
        })

payload = json.dumps({"days": days, "rows": rows}, ensure_ascii=False)

page = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>A股涨停全景 · 近30个交易日双源交叉验证</title>
<style>
:root{
  --bg:#0d1117;--panel:#161b22;--panel2:#1c2330;--border:#2d3748;
  --txt:#e6edf3;--dim:#8b949e;--red:#f8514d;--green:#3fb950;--gold:#e3b341;--blue:#58a6ff;
}
*{margin:0;padding:0;box-sizing:border-box}
body{background:var(--bg);color:var(--txt);font-family:"Segoe UI","Microsoft YaHei",system-ui,sans-serif;padding:24px}
.wrap{max-width:1560px;margin:0 auto}
h1{font-size:24px;font-weight:700;letter-spacing:.5px}
h1 .accent{color:var(--red)}
.sub{color:var(--dim);font-size:13px;margin-top:6px;line-height:1.7}
.stats{display:flex;gap:14px;margin:18px 0;flex-wrap:wrap}
.card{background:var(--panel);border:1px solid var(--border);border-radius:12px;padding:14px 20px;min-width:130px}
.card .num{font-size:26px;font-weight:700}
.card .lbl{font-size:12px;color:var(--dim);margin-top:2px}
.card.red .num{color:var(--red)} .card.gold .num{color:var(--gold)}
.card.blue .num{color:var(--blue)} .card.green .num{color:var(--green)}
.toolbar{display:flex;gap:10px;margin:6px 0 14px;flex-wrap:wrap;align-items:center}
.toolbar input,.toolbar select{background:var(--panel2);border:1px solid var(--border);color:var(--txt);
  border-radius:8px;padding:8px 12px;font-size:13px;outline:none}
.toolbar input{width:270px}
.toolbar input:focus{border-color:var(--blue)}
.count{color:var(--dim);font-size:13px;margin-left:auto}
.tbl-wrap{background:var(--panel);border:1px solid var(--border);border-radius:12px;overflow:auto;max-height:76vh}
table{width:100%;border-collapse:collapse;font-size:13px}
thead th{position:sticky;top:0;background:var(--panel2);padding:10px 12px;text-align:left;font-weight:600;
  border-bottom:1px solid var(--border);white-space:nowrap;z-index:3;cursor:pointer;user-select:none}
thead th:hover{color:var(--blue)}
tbody td{padding:8px 12px;border-bottom:1px solid #21262d;vertical-align:top}
tbody tr:hover{background:#1a2130}
code.sym{color:var(--blue);font-family:Consolas,monospace;font-size:12.5px}
.bname{font-weight:600}
.board{font-size:11px;color:var(--dim);border:1px solid var(--border);border-radius:4px;padding:1px 6px;margin-left:6px}
.dt{white-space:nowrap;font-family:Consolas,monospace}
.lb{color:var(--gold);white-space:nowrap}
.pct{font-family:Consolas,monospace;font-weight:700}
.pct.up{color:var(--red)} .pct.down{color:var(--green)}
.tag{display:inline-block;font-size:12px;background:#21283a;border:1px solid #303b52;color:#a5c8ff;
  border-radius:6px;padding:2px 8px;margin:2px 4px 2px 0;cursor:pointer;transition:all .12s;user-select:none}
.tag:hover{background:#2b3752;border-color:var(--blue);color:#fff;transform:translateY(-1px)}
.tag.tdx{background:#2a2333;border-color:#4a3b5c;color:#d2a8ff}
.tag.tdx:hover{background:#3a2f47;border-color:#a371f7;color:#fff}
.tag.on{background:var(--blue);border-color:var(--blue);color:#0d1117;font-weight:700}
.tag.on.tdx{background:#a371f7;border-color:#a371f7}
.vbadge{font-size:11px;padding:2px 8px;border-radius:10px;white-space:nowrap}
.v3{background:#12261a;color:var(--green);border:1px solid #1f4d2e}
.v2{background:#2b2413;color:var(--gold);border:1px solid #5c4d1f}
.spark{white-space:nowrap}
.foot{color:var(--dim);font-size:12px;margin-top:16px;line-height:1.8}
.legend{display:inline-flex;align-items:center;gap:4px;margin-right:14px}
.dot{width:10px;height:10px;border-radius:2px;display:inline-block}
tr.hidden{display:none}
.empty{display:none;text-align:center;color:var(--dim);padding:40px}
.filterbar{display:none;align-items:center;gap:8px;background:#17203a;border:1px solid #2f4270;
  border-radius:10px;padding:8px 14px;margin-bottom:12px;font-size:13px}
.filterbar.show{display:flex}
.filterbar b{color:var(--blue)}
.clearbtn{cursor:pointer;color:var(--dim);border:1px solid var(--border);border-radius:6px;
  padding:2px 10px;font-size:12px;margin-left:6px}
.clearbtn:hover{color:#fff;border-color:var(--red)}
</style>
</head>
<body>
<div class="wrap">
  <h1>📈 A股涨停全景表 <span class="accent">近30个交易日 · 双源交叉验证</span></h1>
  <div class="sub">数据区间：<b>__D0__ ~ __D1__</b>（30 个交易日）｜ 数据源：同花顺（涨停池 + 日线接口）× 通达信（条件选股引擎）｜
    口径：主板 ±10%、创业板/科创板 ±20%｜ 已剔除 ST、*ST、退市股及无涨跌幅限制新股</div>

  <div class="stats">
    <div class="card red"><div class="num" id="stStock">-</div><div class="lbl">涨停股票数（唯一）</div></div>
    <div class="card gold"><div class="num" id="stEvent">-</div><div class="lbl">涨停事件总数（股票×日期）</div></div>
    <div class="card blue"><div class="num" id="stBoth">-</div><div class="lbl">同花顺池 ∩ 价格复算 双源确认</div></div>
    <div class="card green"><div class="num" id="stTdx">-</div><div class="lbl">通达信名单同步确认率</div></div>
    <div class="card"><div class="num">__DROP__</div><div class="lbl">剔除异常数据（除权/新股等）</div></div>
  </div>

  <div class="toolbar">
    <input id="q" type="text" placeholder="🔍 搜索 代码 / 名称 / 概念关键词…">
    <select id="fDate"><option value="">全部涨停日期</option></select>
    <select id="fBoard"><option value="">全部板块</option><option>主板</option><option>创业板</option><option>科创板</option></select>
    <span class="legend"><span class="dot" style="background:var(--red)"></span>涨 <span class="dot" style="background:var(--green)"></span>跌（中国习惯）</span>
    <span class="count" id="cnt"></span>
  </div>

  <div class="filterbar" id="filterbar">
    <span>当前概念筛选：<b id="curConcept"></b></span>
    <span class="clearbtn" id="clearConcept">清除 ✕</span>
  </div>

  <div class="tbl-wrap">
  <table id="tbl">
    <thead><tr>
      <th data-k="code">代码</th><th data-k="name">名称</th><th data-k="date">涨停日期 ↕</th>
      <th data-k="lianban">连板</th><th data-k="pct">当日涨跌幅 ↕</th>
      <th>涨停概念（点击标签筛选 👆）</th><th>验证</th><th>近30日每日涨跌幅</th>
    </tr></thead>
    <tbody id="tbody"></tbody>
  </table>
  <div class="empty" id="empty">没有符合条件的记录</div>
  </div>

  <div class="foot">
    <b>交叉验证说明：</b>① 涨停判定 = 同花顺涨停池官方名单 ∩ 交易所涨停价规则复算（前收×1.1/1.2 四舍五入比对收盘价），双源一致后才收录；
    ② 「验证」列 <span class="vbadge v3">三源确认</span> 表示同花顺 + 价格复算 + 通达信选股引擎均收录，<span class="vbadge v2">双源确认</span> 表示通达信名单未收录该条；
    ③ 概念标签：【蓝】= 同花顺当日涨停原因，【紫】= 通达信涨停原因，已按 + / · / 、 等分隔符拆分为独立概念；
    ④ 点击任一概念标签，表格只显示含该概念的股票；再次点击或点「清除」恢复全部；⑤ 迷你柱状图为该股近30个交易日每日涨跌幅%，红涨绿跌。
  </div>
</div>

<script>
const DATA = __PAYLOAD__;
const tbody = document.getElementById('tbody');
const RED='#f8514d', GREEN='#3fb950', DIM='#39414d';
const esc = s => String(s).replace(/[&<>"']/g, m => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[m]));
function fmtPct(p){ if(p==null) return '<span class="pct">-</span>';
  const cls=p>=0?'up':'down'; return `<span class="pct ${cls}">${p>=0?'+':''}${p.toFixed(2)}%</span>`;}
function spark(series){
  if(!series||!series.length) return '';
  const w=280,h=34,n=series.length,bw=w/n-2;
  let s='<svg width="'+w+'" height="'+h+'" style="vertical-align:middle">';
  series.forEach((d,i)=>{
    const v=d[1]==null?0:d[1];
    const max=22, hh=Math.min(Math.abs(v),max)/max*(h/2-2);
    const x=i*(w/n)+1, y=v>=0? h/2-hh : h/2;
    s+=`<rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${bw.toFixed(1)}" height="${Math.max(hh,0.5).toFixed(1)}" rx="0.8" fill="${v>=0?RED:GREEN}" opacity="0.9"/>`;
  });
  s+='<line x1="0" y1="'+h/2+'" x2="'+w+'" y2="'+h/2+'" stroke="'+DIM+'" stroke-width="0.5"/>';
  return s+'</svg>';
}
function vbadge(v){ return v>=3?'<span class="vbadge v3">三源确认</span>':'<span class="vbadge v2">双源确认</span>';}
function chips(arr, cls){
  return arr.map(c=>`<span class="tag ${cls}" data-c="${esc(c)}">${esc(c)}</span>`).join('');
}

// 渲染
DATA.rows.forEach((r,i)=>{
  const tr=document.createElement('tr');
  tr.dataset.search=(r.code+' '+r.name+' '+r.ths.join(' ')+' '+r.tdx.join(' ')).toLowerCase();
  tr.dataset.date=r.date; tr.dataset.board=r.board; tr.dataset.pct=(r.pct==null?-999:r.pct);
  tr.dataset.code=r.code; tr.dataset.name=r.name; tr.dataset.lianban=r.lianban||'';
  tr.dataset.concepts=[...r.ths,...r.tdx].join('\u0001');
  tr.innerHTML=`
    <td><code class="sym">${r.code}</code></td>
    <td><span class="bname">${esc(r.name)}</span><span class="board">${r.board}</span></td>
    <td class="dt">${r.date}</td>
    <td class="lb">${esc(r.lianban||'')}</td>
    <td>${fmtPct(r.pct)}</td>
    <td style="max-width:430px">${chips(r.ths,'ths')}${chips(r.tdx,'tdx')}
      ${r.detail?`<div style="color:var(--dim);font-size:11px;margin-top:3px">${esc(r.detail)}</div>`:''}</td>
    <td>${vbadge(r.verified)}</td>
    <td class="spark">${spark(r.series)}</td>`;
  tbody.appendChild(tr);
});

// 日期下拉
const dsel=document.getElementById('fDate');
[...new Set(DATA.rows.map(r=>r.date))].sort().reverse().forEach(d=>{
  const o=document.createElement('option');o.value=d;o.textContent=d;dsel.appendChild(o);});

// 筛选状态
let activeConcept=null;
function apply(){
  const q=document.getElementById('q').value.trim().toLowerCase();
  const fd=dsel.value, fb=document.getElementById('fBoard').value;
  let n=0;
  tbody.querySelectorAll('tr').forEach(tr=>{
    const ok=(!q||tr.dataset.search.includes(q))&&(!fd||tr.dataset.date===fd)&&(!fb||tr.dataset.board===fb)
      &&(!activeConcept||tr.dataset.concepts.split('\u0001').includes(activeConcept));
    tr.classList.toggle('hidden',!ok); if(ok)n++;});
  document.getElementById('cnt').textContent='共 '+n+' 条涨停事件';
  document.getElementById('empty').style.display=n?'none':'block';
}
function setConcept(c){
  activeConcept = (activeConcept===c)? null : c;
  document.getElementById('filterbar').classList.toggle('show', !!activeConcept);
  document.getElementById('curConcept').textContent = activeConcept||'';
  document.querySelectorAll('.tag').forEach(t=>t.classList.toggle('on', !!activeConcept && t.dataset.c===activeConcept));
  apply();
}
// 概念点击（事件委托）
tbody.addEventListener('click', ev=>{
  const t=ev.target.closest('.tag');
  if(t){ ev.stopPropagation(); setConcept(t.dataset.c); }
});
document.getElementById('clearConcept').addEventListener('click',()=>{
  activeConcept=null;
  document.getElementById('filterbar').classList.remove('show');
  document.querySelectorAll('.tag.on').forEach(t=>t.classList.remove('on'));
  apply();
});
document.getElementById('q').addEventListener('input',apply);
dsel.addEventListener('change',apply);
document.getElementById('fBoard').addEventListener('change',apply);

// 排序
let sortKey=null,sortAsc=false;
document.querySelectorAll('th[data-k]').forEach(th=>{
  th.addEventListener('click',()=>{
    const k=th.dataset.k; sortAsc=(sortKey===k)?!sortAsc:true; sortKey=k;
    const trs=[...tbody.querySelectorAll('tr')];
    trs.sort((a,b)=>{ let va=a.dataset[k], vb=b.dataset[k];
      if(k==='pct'){va=+va;vb=+vb;} return (va<vb?-1:va>vb?1:0)*(sortAsc?1:-1);});
    trs.forEach(t=>tbody.appendChild(t));
  });
});

// 统计
const uniq=new Set(DATA.rows.map(r=>r.code));
document.getElementById('stStock').textContent=uniq.size;
document.getElementById('stEvent').textContent=DATA.rows.length;
document.getElementById('stBoth').textContent=__BOTH__;
const t=document.getElementById('stTdx');
t.textContent=__TDXRATE__+'%'; t.parentNode.title='通达信选股引擎名单中同步收录的涨停事件占比';
apply();
</script>
</body>
</html>"""

d0, d1 = days[0], days[-1]
uniq = len({r["code"] for r in rows})
tdx_n = sum(1 for r in rows if r["verified"] >= 3)
page = (page.replace("__PAYLOAD__", payload)
            .replace("__D0__", d0).replace("__D1__", d1)
            .replace("__BOTH__", str(val["both"]))
            .replace("__DROP__", str(val["only_calc"] + val["only_pool"]))
            .replace("__TDXRATE__", str(round(tdx_n / max(len(rows), 1) * 100, 1))))
open(os.path.join(REPORTS, "涨停全景表.html"), "w", encoding="utf-8").write(page)

allc = {}
for r in rows:
    for c in r["ths"] + r["tdx"]:
        allc[c] = allc.get(c, 0) + 1
print(f"HTML 生成完成: {uniq} 只股票 / {len(rows)} 事件 / 独立概念 {len(allc)} 个, 三源确认 {tdx_n} 条")
print("高频概念TOP10:", sorted(allc.items(), key=lambda x: -x[1])[:10])
