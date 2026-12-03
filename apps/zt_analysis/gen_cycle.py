# -*- coding: utf-8 -*-
"""生成「股票周期曲线」页面：概念标签池 + 点击筛选 + 按时间倒序的涨停股票列表"""
import json, re, html, os

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(BASE, "data")
REPORTS = os.path.join(BASE, "reports")
for _d in (DATA, REPORTS):
    os.makedirs(_d, exist_ok=True)

OUT = DATA
OUT_HTML = os.path.join(REPORTS, "股票周期曲线.html")

data = json.load(open(f"{OUT}/merged.json", encoding="utf-8"))
days = data["days"]
stocks = data["stocks"]
# 日线原始数据（含开盘价）：用来算「当日开盘相对前收的涨跌幅」，供 K 线实体使用
try:
    BARS = json.load(open(f"{OUT}/ths_bars.json", encoding="utf-8"))
except Exception:
    BARS = {}

SEP = re.compile(r"[+＋.．·、,，;；/|｜]+")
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
    if code[:2] == "68":
        return "科创板"
    if code[:2] == "30":
        return "创业板"
    if code[:1] in ("4", "8") and code[:2] in ("43", "83", "87", "88", "92"):
        return "北交所"
    return "主板"


cn_names, cn_idx = [], {}


def cid_of(n):
    if n not in cn_idx:
        cn_idx[n] = len(cn_names)
        cn_names.append(n)
    return cn_idx[n]


st_meta, ev = {}, []
for code, s in sorted(stocks.items()):
    pct_map = {}
    for row in s.get("series") or []:
        try:
            pct_map[row[0]] = row[1]
        except Exception:
            pass
    # 当日开盘相对前收的涨跌幅（去掉上下影线后，实体两端就是「开盘累计」与「收盘累计」）
    bmap = {b.get("date"): b for b in (BARS.get(code) or [])}
    oarr = []
    for d in days:
        b = bmap.get(d)
        p = pct_map.get(d)
        if not b or p is None:
            oarr.append(None)
            continue
        try:
            op = float(b["open"]); cl = float(b["close"])
        except Exception:
            oarr.append(None)
            continue
        prev = cl / (1 + p / 100) if cl > 0 and (1 + p / 100) > 0 else 0     # 用收盘＋当日涨跌幅反推前收
        oarr.append(round((op / prev - 1) * 100, 3) if prev > 0 else None)
    st_meta[code] = {
        "n": s["name"],
        "b": board_of(code),
        "s": [pct_map.get(d) for d in days],
        "o": oarr,
    }
    for e in s["events"]:
        ths = split_concepts(e.get("ths_reason", ""))
        tdx = [c for c in split_concepts(e.get("tdx_reason", "")) if c not in ths]
        ev.append({
            "c": code,
            "d": e["date"],
            "ln": e.get("ths_lianban") or "",
            "p": e.get("pct_limit_day"),
            "t": [cid_of(x) for x in ths],
            "x": [cid_of(x) for x in tdx],
        })

# 连板 = 连续两个及以上交易日收盘涨停。
# 直接在交易日序列上数连续段，不依赖两源的「N天M板」标注（"14天9板"其实不是 9 连板）。
_day_order = {d: i for i, d in enumerate(days)}
_by_code = {}
for r in ev:
    _by_code.setdefault(r["c"], []).append(r)
for rs in _by_code.values():
    rs.sort(key=lambda r: _day_order.get(r["d"], -1))
    _run = 0
    for _i, r in enumerate(rs):
        _prev_same = _i and _day_order.get(r["d"], -1) == _day_order.get(rs[_i - 1]["d"], -1) + 1
        _run = _run + 1 if _prev_same else 1
        r["l"] = _run                     # 该日的连板高度
    _best = max(r["l"] for r in rs)
    for r in rs:
        r["L"] = _best                    # 区间内最高连板，供曲线入选判断

# 按时间倒序（最新在前），同日按连板高→低
ev.sort(key=lambda r: (r["d"], r["l"]), reverse=True)

# 概念统计
cnt = [0] * len(cn_names)
for e in ev:
    for i in e["t"] + e["x"]:
        cnt[i] += 1

MAXA_CONST = 12      # 同屏最多几路 K 线；20 只时单根实体只有 1.5px，看不出形态
payload = json.dumps({
    "days": days,
    "cn": cn_names,
    "st": st_meta,
    "ev": ev,
    "cnt": cnt,
}, ensure_ascii=False, separators=(",", ":"))

TPL = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>股票周期曲线 · 概念驱动的涨停周期</title>
<style>
:root{
  --bg:#0b0f16;--panel:#151b25;--panel2:#1b2331;--border:#28323f;
  --txt:#e8eef6;--dim:#8494a7;--red:#f04a45;--green:#2fbf6b;--gold:#e0b341;--blue:#4d9dff;--purple:#a97bff;
}
*{margin:0;padding:0;box-sizing:border-box}
body{background:radial-gradient(1200px 600px at 15% -10%,#16202e 0%,transparent 60%),radial-gradient(900px 500px at 90% 0%,#1a1524 0%,transparent 55%),var(--bg);
  color:var(--txt);font-family:"Segoe UI","PingFang SC","Microsoft YaHei",system-ui,sans-serif;padding:22px}
.wrap{max-width:1800px;margin:0 auto}
header{display:flex;justify-content:space-between;align-items:flex-end;gap:20px;flex-wrap:wrap}
h1{font-size:25px;font-weight:800;letter-spacing:.5px}
h1 span{color:var(--red)}
.sub{color:var(--dim);font-size:12.5px;margin-top:7px;line-height:1.7}
.hint{font-size:12px;color:var(--dim);border:1px dashed var(--border);border-radius:9px;padding:7px 12px;background:#111823}
.stats{display:flex;gap:12px;margin:16px 0 14px;flex-wrap:wrap}
.layout{display:grid;grid-template-columns:minmax(0,1fr) 468px;gap:16px;align-items:start}
.main{min-width:0}
.side{position:sticky;top:14px;display:flex;flex-direction:column;gap:12px;max-height:calc(100vh - 26px)}
.card{background:linear-gradient(180deg,#161d28,#131922);border:1px solid var(--border);border-radius:12px;padding:12px 18px;min-width:120px}
.card .num{font-size:23px;font-weight:800;line-height:1.1}
.card .lbl{font-size:11.5px;color:var(--dim);margin-top:4px}
.card.red .num{color:var(--red)}.card.gold .num{color:var(--gold)}
.card.blue .num{color:var(--blue)}.card.pur .num{color:var(--purple)}

/* ===== 概念标签池 ===== */
.poolbox{background:linear-gradient(180deg,#141b25,#111721);border:1px solid var(--border);border-radius:16px;padding:15px 16px 14px;position:relative;overflow:hidden;
  display:flex;flex-direction:column;min-height:0;flex:1 1 auto}
.poolbox::before{content:"";position:absolute;inset:0;background:radial-gradient(600px 260px at 50% 0%,rgba(240,74,69,.07),transparent 70%);pointer-events:none}
.poolhead{display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:10px;position:relative}
.pooltitle{font-size:13.5px;font-weight:700;letter-spacing:.3px;display:flex;align-items:center;gap:7px;white-space:nowrap}
.pooltitle i{width:8px;height:8px;border-radius:50%;background:var(--red);box-shadow:0 0 10px var(--red);display:inline-block}
.pooltitle small{color:var(--dim);font-weight:400;font-size:11.5px}
.pooltools{display:flex;gap:6px;align-items:center;flex:0 0 auto}
.pooltools input{background:#0e141d;border:1px solid var(--border);color:var(--txt);border-radius:9px;padding:6px 10px;font-size:12px;outline:none;width:132px}
.pooltools input:focus{border-color:#3c68a8;box-shadow:0 0 0 3px rgba(77,157,255,.12)}
.btn{background:#1c2532;border:1px solid var(--border);color:var(--dim);border-radius:9px;padding:6px 9px;font-size:11.5px;cursor:pointer;transition:.18s;white-space:nowrap}
.btn:hover{color:var(--txt);border-color:#3c4b5e;background:#222d3c}
.btn.on{background:rgba(240,74,69,.14);border-color:rgba(240,74,69,.5);color:#ff8b87}
.pool{display:flex;flex-wrap:wrap;gap:7px;align-items:flex-start;align-content:flex-start;justify-content:flex-start;
  flex:1 1 auto;min-height:320px;overflow-y:auto;padding:6px 2px 2px;position:relative}
.pool::-webkit-scrollbar{width:7px}.pool::-webkit-scrollbar-thumb{background:#2b3644;border-radius:4px}
.bub{flex:0 0 auto;display:inline-flex;align-items:center;gap:5px;border-radius:999px;
  background:#19222e;border:1px solid #2a3644;color:#b0c0d2;
  cursor:pointer;padding:5px 11px;font-size:12px;line-height:1.3;white-space:nowrap;
  transition:background .16s,color .16s,border-color .16s,opacity .2s,filter .2s,box-shadow .16s,transform .16s;user-select:none}
.bub .bt{overflow:hidden;text-overflow:ellipsis;max-width:180px}
.bub .n{font-size:10px;font-weight:700;color:#5c7085;letter-spacing:-.2px}
.bub.lv3{background:#1e2b3b;border-color:#3a5069;color:#dbe8f6}
.bub.lv2{background:#1a2531;border-color:#2e3d4f;color:#b6c6d8}
.bub:hover{color:#fff;border-color:#4f6a88;background:#22303f;transform:translateY(-1px)}
.pool.has-sel .bub:not(.sel){opacity:.34;filter:grayscale(1)}
.pool.has-sel .bub:not(.sel):hover{opacity:.65;filter:grayscale(.35)}
.bub.sel{background:linear-gradient(180deg,#f5605a,#cf2f29);border-color:#ff8f86;color:#fff;font-weight:700;
  box-shadow:0 0 0 2px rgba(240,74,69,.22),0 4px 16px rgba(240,74,69,.38);transform:none}
.bub.sel .n{color:rgba(255,255,255,.72)}

/* ===== 概念详情 ===== */
.detail{background:linear-gradient(180deg,#18202c,#131a24);border:1px solid var(--border);border-radius:14px;padding:14px 18px 12px;margin-bottom:12px;position:relative;overflow:hidden;
  box-shadow:inset 0 1px 0 rgba(255,255,255,.03)}
.detail::before{content:"";position:absolute;inset:0;background:radial-gradient(520px 160px at 20% 0%,rgba(240,74,69,.08),transparent 70%);pointer-events:none}
.detail .dname{font-size:17px}
.detail .dmeta{gap:22px;font-size:12px;margin-top:9px}
@keyframes fade{from{opacity:0;transform:translateY(-6px)}to{opacity:1;transform:none}}
.dhead{display:flex;justify-content:space-between;align-items:center;gap:14px;flex-wrap:wrap}
.dname{font-size:19px;font-weight:800;color:#ff8b87;display:flex;align-items:center;gap:10px}
.dname em{font-style:normal;font-size:12px;font-weight:400;color:var(--dim);background:#0f161f;border:1px solid var(--border);padding:3px 9px;border-radius:20px}
.dmeta{display:flex;gap:20px;flex-wrap:wrap;margin-top:11px;font-size:12.5px;color:var(--dim)}
.dmeta b{color:var(--txt);font-weight:700;font-size:14px;margin-left:4px}
.rhythm{margin-top:11px}
.rhythm .lab{font-size:11.5px;color:var(--dim);margin-bottom:6px;letter-spacing:.3px}
.bars{display:flex;align-items:flex-end;gap:4px;height:92px;border-bottom:1px solid #221c22;padding-bottom:2px}
.bars .bar{flex:1;background:linear-gradient(180deg,#f0554f,#8a2420);border-radius:2px 2px 0 0;min-height:2px;position:relative;transition:.3s}
.bars .bar:hover{filter:brightness(1.4)}
.bars .bar.zero{background:#1e2635}
.bars .bar.peak{background:linear-gradient(180deg,#ffd166,#e07a2c);box-shadow:0 0 10px rgba(255,209,102,.35)}
.bars .bar span{display:none}
.axis{display:flex;justify-content:space-between;font-size:10.5px;color:#5b6a7c;margin-top:5px}

/* ===== 列表 ===== */
.listhead{display:flex;justify-content:space-between;align-items:center;gap:12px;margin:0 0 10px;flex-wrap:wrap}
.listhead .t{font-size:14px;font-weight:700}
.listhead .t small{color:var(--dim);font-weight:400;font-size:12px;margin-left:8px}
.tblwrap{background:#121822;border:1px solid var(--border);border-radius:14px;overflow-y:auto;overflow-x:hidden;position:relative}
.tblwrap::-webkit-scrollbar{width:9px}.tblwrap::-webkit-scrollbar-thumb{background:#2b3644;border-radius:5px}
.tblwrap::-webkit-scrollbar-thumb:hover{background:#3a4859}
table{width:100%;border-collapse:collapse;font-size:12.8px}
thead th{position:sticky;top:0;background:#182231;color:var(--dim);font-weight:600;font-size:11.5px;letter-spacing:.5px;
  text-align:left;padding:11px 12px;border-bottom:1px solid var(--border);white-space:nowrap;z-index:3}
tbody tr{border-bottom:1px solid #1b232e;transition:.12s}
tbody tr:hover{background:#18202c}
tbody td{padding:10px 12px;vertical-align:middle}
.dt{font-family:"Consolas",monospace;color:#9fb3c8;white-space:nowrap}
.dt .d{color:var(--txt);font-weight:600}
.dt .w{font-size:10.5px;color:#5f6f80;margin-left:5px}
.code{font-family:"Consolas",monospace;color:#7f8fa3;font-size:12px}
.nm{font-weight:700;white-space:nowrap}
.bd{font-size:10.5px;padding:2px 7px;border-radius:5px;background:#1b2431;border:1px solid #2b3646;color:#93a5b8;white-space:nowrap}
.bd.gem{color:#ffb0d0;border-color:#4a2b3c;background:#261a24}
.bd.star{color:#b6a3ff;border-color:#312b52;background:#1c1930}
.lb{font-weight:700;color:var(--gold);white-space:nowrap}
.lb.first{color:#7c8b9d;font-weight:600}
.pct{font-family:"Consolas",monospace;font-weight:700;color:var(--red);white-space:nowrap}
.chips{display:flex;flex-wrap:wrap;gap:5px;max-width:560px}
.chip{font-size:11px;padding:2.5px 8px;border-radius:20px;background:rgba(77,157,255,.1);border:1px solid rgba(77,157,255,.3);color:#8dc0ff;
  cursor:pointer;transition:.15s;white-space:nowrap}
.chip.tdx{background:rgba(169,123,255,.09);border-color:rgba(169,123,255,.3);color:#c3a6ff}
.chip:hover{filter:brightness(1.35)}
.chip.hit{background:var(--red);border-color:#ff8f86;color:#fff;font-weight:700;box-shadow:0 0 12px rgba(240,74,69,.45)}
.spark{width:120px;height:32px;display:block}
.tip{position:fixed;background:#0c121b;border:1px solid #33414f;border-radius:8px;padding:7px 10px;font-size:11.5px;
  color:#d7e2ee;pointer-events:none;z-index:99;display:none;box-shadow:0 10px 26px rgba(0,0,0,.6);white-space:pre;font-family:"Consolas",monospace}
.empty{padding:46px;text-align:center;color:var(--dim);font-size:13px}
.more{padding:12px;text-align:center;color:var(--dim);font-size:12px;background:#111823}

/* ===== 走势曲线（仿对局结算图） ===== */
.trend{margin:2px 0 16px;background:linear-gradient(180deg,#11161e,#0c1117);border:1px solid var(--border);border-radius:16px;overflow:hidden;
  box-shadow:0 18px 46px rgba(0,0,0,.4)}
.tabs{display:flex;background:#0e131a;border-bottom:1px solid var(--border)}
.tab{flex:1;padding:13px 8px;background:transparent;border:0;border-right:1px solid #1a222c;color:#7b8ea3;font-size:12.5px;font-weight:600;
  letter-spacing:.4px;cursor:pointer;transition:.16s;font-family:inherit;white-space:nowrap;position:relative}
.tab:last-child{border-right:0}
.tab:hover{color:#c3d3e3;background:#141b24}
.tab.on{background:linear-gradient(180deg,#e6ecf4,#cfd8e4);color:#101720;box-shadow:inset 0 -2px 0 var(--red)}
.tab small{display:block;font-size:10px;font-weight:400;opacity:.62;margin-top:3px;letter-spacing:0}
.tab.on small{opacity:.7}
.tab.blank{opacity:.34;cursor:default;background:repeating-linear-gradient(135deg,#101720,#101720 7px,#121922 7px,#121922 14px)}
.tab.blank:hover{color:#7b8ea3;background:repeating-linear-gradient(135deg,#101720,#101720 7px,#121922 7px,#121922 14px)}
.cempty{position:absolute;inset:0;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:10px;pointer-events:none}
.cempty .ce1{font-size:14px;font-weight:700;color:#7d8fa3;letter-spacing:2px}
.cempty .ce2{font-size:12px;color:#5b6a7c;max-width:760px;text-align:center;line-height:1.7}
.chead{display:flex;justify-content:space-between;align-items:center;gap:14px;padding:11px 18px 0;flex-wrap:wrap}
.chead .ct{font-size:13px;font-weight:700;letter-spacing:.3px;display:flex;align-items:center;gap:8px}
.chead .ct i{width:8px;height:8px;border-radius:50%;background:var(--gold);box-shadow:0 0 10px var(--gold);display:inline-block}
.chead .cs{font-size:11.5px;color:var(--dim);flex:1;min-width:0}
/* 只看连板（忽略首板）勾选框 */
.copt{display:flex;align-items:center;gap:7px;font-size:11.5px;color:#9fb0c4;cursor:pointer;user-select:none;
  border:1px solid #2b3644;border-radius:7px;padding:4px 10px;background:#121a24;white-space:nowrap;transition:.15s}
.copt:hover{color:#dce8f4;border-color:#3e4d60}
.copt.on{color:#ffd88a;border-color:rgba(224,179,65,.45);background:rgba(224,179,65,.08)}
.copt input{appearance:none;-webkit-appearance:none;width:13px;height:13px;border-radius:3px;border:1.5px solid #46586c;
  background:#0d141c;cursor:pointer;position:relative;flex:0 0 auto;margin:0}
.copt input:checked{background:var(--gold);border-color:var(--gold)}
.copt input:checked::after{content:'';position:absolute;left:3.5px;top:0.5px;width:4px;height:8px;
  border:solid #10161d;border-width:0 2px 2px 0;transform:rotate(42deg)}
/* 右侧阈值滑杆 */
.thr{position:absolute;right:6px;width:26px;display:none;cursor:ns-resize;z-index:4;touch-action:none}
.thr svg{display:block;width:26px;overflow:visible}
.thrv{position:absolute;right:30px;top:0;font-size:10.5px;font-family:Consolas,monospace;
  color:#ffd88a;background:rgba(11,17,24,.94);border:1px solid rgba(224,179,65,.38);border-radius:5px;
  padding:1px 6px;white-space:nowrap;pointer-events:none;display:none}
.chartwrap{position:relative;height:640px;margin:2px 6px 0;cursor:crosshair}
.chartwrap svg{display:block;width:100%;height:100%;overflow:visible}
.cross{position:absolute;width:1px;background:linear-gradient(180deg,rgba(190,214,240,.1),rgba(190,214,240,.62),rgba(190,214,240,.1));
  pointer-events:none;display:none;z-index:3}
.timebub{position:absolute;transform:translateX(-50%);background:#0a1017;border:1px solid #3d4d61;border-radius:5px;padding:3px 9px;
  font-size:11.5px;font-family:Consolas,monospace;color:#d6e5f5;display:none;z-index:5;white-space:nowrap;box-shadow:0 6px 18px rgba(0,0,0,.6)}
.board{position:absolute;top:40px;width:268px;background:rgba(9,13,19,.94);border:1px solid #2c3947;border-radius:11px;padding:6px;
  display:none;backdrop-filter:blur(8px);box-shadow:0 18px 44px rgba(0,0,0,.66);z-index:6;pointer-events:none}
.board .bh{display:flex;justify-content:space-between;padding:4px 8px 6px;font-size:10.5px;color:#6b7d90;border-bottom:1px solid #1e2836;margin-bottom:4px;letter-spacing:.4px}
.brow{display:flex;align-items:center;gap:8px;padding:3px 8px;border-radius:6px;margin-bottom:1px}
.brow .cb{width:4px;height:15px;border-radius:2px;flex:0 0 auto}
.brow .nm{flex:1;font-size:12px;color:#dce8f4;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.brow .d1{font-size:10.5px;font-family:Consolas,monospace;width:54px;text-align:right;flex:0 0 auto}
.brow .d2{font-size:12px;font-family:Consolas,monospace;font-weight:700;width:66px;text-align:right;flex:0 0 auto}
.legend{display:flex;flex-wrap:wrap;gap:5px 16px;padding:8px 20px 12px;border-top:1px solid #1a222c;margin-top:2px}
.lg{display:flex;align-items:center;gap:6px;font-size:11.5px;color:#b9c9dc;cursor:pointer;padding:2px 6px;border-radius:6px;transition:.15s}
.lg:hover{color:#fff;background:#1a2431}
.lg i{width:16px;height:3px;border-radius:2px;display:inline-block;flex:0 0 auto}
.lg b{font-family:Consolas,monospace;font-weight:700;font-size:10.5px;color:#8fa3b8}
.lg s{text-decoration:none;font-size:9.5px;font-weight:700;padding:1px 4px;border-radius:4px;flex:0 0 auto;letter-spacing:.2px}
.lg s.lbn{color:#ffd27a;background:rgba(224,179,65,.16)}
.lg s.rcn{color:#8fc3ff;background:rgba(77,157,255,.15)}
.lg.sel{color:#fff;background:rgba(240,74,69,.13)}
.lg.sel b{color:#ff8b87}
.lgnote{margin-left:auto;display:flex;align-items:center;gap:7px;font-size:11px;color:#71849a;
  padding:2px 2px 0 14px;white-space:nowrap}
.lgnote i{width:26px;height:6px;border-radius:3px;flex:0 0 auto;
  background:linear-gradient(90deg,rgba(147,184,212,.06),#dfeaf5,rgba(147,184,212,.06));
  box-shadow:0 0 8px rgba(200,225,245,.45)}

@media(max-width:1320px){.layout{grid-template-columns:minmax(0,1fr) 400px}}
@media(max-width:1080px){.layout{grid-template-columns:1fr}.side{position:static;max-height:none}
  .pool{max-height:300px}.main{order:2}.side{order:1}.chartwrap{height:520px}}
@media(max-width:900px){.chips{max-width:100%}}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1>股票<span>周期</span>曲线</h1>
      <div class="sub">近 30 个交易日（__D0__ ~ __D1__）· 概念标签池驱动 · 同花顺 × 通达信双源交叉验证 · 数据含 __NSTOCK__ 只涨停股 / __NEV__ 次涨停</div>
    </div>
    <div class="hint">未选概念时默认展示全市场连板高度 TOP__MAXA__ · 点右侧标签池切成单概念 · 曲线每点＝当日收盘累计涨幅，红点涨/绿点跌、金圈＝涨停；连板股自首次连板当天起画、首板自封板当天起画（起点前一天记 0%）· 列表与日历仍是该概念全部涨停事件</div>
  </header>

  <div class="stats">
    <div class="card pur"><div class="num" id="s1">0</div><div class="lbl">概念总数</div></div>
    <div class="card red"><div class="num" id="s2">0</div><div class="lbl">涨停股票</div></div>
    <div class="card gold"><div class="num" id="s3">0</div><div class="lbl">涨停事件</div></div>
    <div class="card blue"><div class="num" id="s4">0</div><div class="lbl">交易日</div></div>
  </div>

  <!-- ===== 概念高度曲线（顶部通栏） ===== -->
  <section class="trend">
    <div class="tabs" id="tabs">
      <button class="tab on" data-m="chgt">概念高度<small>只画连板股 + 最近交易日首板</small></button>
      <button class="tab blank" disabled></button>
      <button class="tab blank" disabled></button>
      <button class="tab blank" disabled></button>
    </div>
    <div class="chead">
      <div class="ct"><i></i><span id="ctitle">概念高度</span></div>
      <div class="cs" id="csub">点击右侧概念标签，画出该概念下个股的累计涨幅曲线</div>
      <label class="copt" id="copt"><input type="checkbox" id="ignoreFirst"><span>忽略最近交易日首板</span></label>
    </div>
    <div class="chartwrap" id="chartwrap">
      <svg id="csvg"></svg>
      <div class="thr" id="thr" title="拖动滑杆：只显示最终累计涨幅高于阈值的曲线，往下拉恢复"><svg id="thrsvg"></svg><div class="thrv" id="thrv"></div></div>
      <div class="cempty" id="cempty">
        <div class="ce1" id="ce1">未选择概念</div>
        <div class="ce2" id="ce2">在右侧概念标签池点选一个概念，这里会画出该概念下涨停股的走势曲线</div>
      </div>
      <div class="cross" id="cross"></div>
      <div class="timebub" id="timebub"></div>
      <div class="board" id="board"></div>
    </div>
    <div class="legend" id="legend"></div>
  </section>

  <div class="layout">
  <main class="main">
  <div class="detail" id="detail">
    <div class="dhead">
      <div class="dname" id="dname">全市场 · 涨停日历</div>
      <div class="dmeta" id="dmeta"></div>
    </div>
    <div class="rhythm">
      <div class="lab" id="rlab"></div>
      <div class="bars" id="bars"></div>
      <div class="axis"><span id="ax0"></span><span id="ax1"></span></div>
    </div>
  </div>

  <div class="listhead">
    <div class="t" id="ltitle">全部涨停事件</div>
    <div style="font-size:12px;color:var(--dim)" id="lcount"></div>
  </div>
  <div class="tblwrap">
    <table>
      <thead><tr>
        <th style="width:118px">涨停日期</th>
        <th style="width:82px">代码</th>
        <th style="width:96px">名称</th>
        <th style="width:78px">板块</th>
        <th style="width:84px">连板</th>
        <th style="width:86px">当日涨幅</th>
        <th>涨停概念</th>
        <th style="width:130px">30日周期曲线</th>
      </tr></thead>
      <tbody id="tbody"></tbody>
    </table>
    <div class="more" id="more"></div>
  </div>
  </main>

  <aside class="side">
  <div class="poolbox">
    <div class="poolhead">
      <div class="pooltitle"><i></i>概念标签池 <small id="poolcnt"></small></div>
      <div class="pooltools">
        <input id="q" placeholder="搜索…" autocomplete="off">
        <button class="btn" id="toggleAll">全部</button>
        <button class="btn" id="clearSel" style="display:none">清除 ✕</button>
      </div>
    </div>
    <div class="pool" id="pool"></div>
  </div>

  </aside>
  </div>

</div>
<div class="tip" id="tip"></div>

<script>
const DATA = __PAYLOAD__;
const {days, cn, st, ev, cnt} = DATA;

const WD = ['日','一','二','三','四','五','六'];
function wd(d){const t=new Date(+d.slice(0,4),+d.slice(4,6)-1,+d.slice(6,8));return '周'+WD[t.getDay()];}
function fmt(d){return d.slice(0,4)+'-'+d.slice(4,6)+'-'+d.slice(6,8);}

/* 概念索引 -> 事件里的概念集合 */
const evAll = ev.map(e => ({...e, all: e.t.concat(e.x)}));

/* 统计 */
document.getElementById('s1').textContent = cn.length;
document.getElementById('s2').textContent = Object.keys(st).length;
document.getElementById('s3').textContent = ev.length;
document.getElementById('s4').textContent = days.length;

/* ===== 标签池 ===== */
const order = cnt.map((c,i)=>i).sort((a,b)=>cnt[b]-cnt[a]);
const poolEl = document.getElementById('pool');
let sel = -1, showAll = false, q = '';
const TOPN = 320;

/* 支持用 #概念名 直接定位（便于分享） */
(function(){
  const h = decodeURIComponent((location.hash || '').slice(1));
  if(h){ const i = cn.indexOf(h); if(i >= 0) sel = i; }
})();

function lv(cls){ return cls >= 100 ? ' lv3' : (cls >= 25 ? ' lv2' : ''); }
function renderPool(){
  let ids = order.filter(i => cnt[i] > 0);
  if(q) ids = ids.filter(i => cn[i].indexOf(q) >= 0);
  else if(!showAll) ids = ids.slice(0, TOPN);
  poolEl.innerHTML = '';
  const frag = document.createDocumentFragment();
  ids.forEach(i => {
    const name = cn[i], c = cnt[i];
    const b = document.createElement('button');
    b.className = 'bub' + lv(c) + (i === sel ? ' sel' : '');
    b.title = name + ' · ' + c + ' 次涨停';
    b.dataset.i = i;
    const s = document.createElement('span');
    s.className = 'bt';
    s.textContent = name;
    b.appendChild(s);
    if(c >= 15){                       // 高频概念带次数，长尾不加，避免噪杂
      const n = document.createElement('span');
      n.className = 'n';
      n.textContent = c;
      b.appendChild(n);
    }
    frag.appendChild(b);
  });
  poolEl.appendChild(frag);
  poolEl.classList.toggle('has-sel', sel >= 0);
  document.getElementById('poolcnt').textContent = ids.length + (q ? ' 个结果' : ' / ' + cn.length) + (showAll || q ? '' : ' · 高频');
}
poolEl.addEventListener('click', e => {
  const b = e.target.closest('.bub');
  if(!b) return;
  const i = +b.dataset.i;
  sel = (sel === i) ? -1 : i;
  renderPool();
  renderAll();
});

document.getElementById('q').addEventListener('input', e => {
  q = e.target.value.trim();
  renderPool();
});
document.getElementById('toggleAll').addEventListener('click', e => {
  showAll = !showAll;
  e.target.textContent = showAll ? '高频' : '全部';
  e.target.classList.toggle('on', showAll);
  renderPool();
});
document.getElementById('clearSel').addEventListener('click', () => {
  sel = -1;
  renderPool();
  renderAll();
});

/* ===== 迷你曲线 ===== */
function sparkline(series){
  const vals = series.map(v => (v===null||v===undefined||isNaN(v)) ? null : +v);
  let nav = 100, pts = [], hi = 100, lo = 100, started = false;
  vals.forEach((v,i) => {
    if(v === null){ pts.push(null); return; }
    nav *= (1 + v/100); started = true;
    pts.push(nav); hi = Math.max(hi, nav); lo = Math.min(lo, nav);
  });
  if(!started) return '<svg class="spark" viewBox="0 0 120 32"></svg>';
  const W = 120, H = 32, P = 2;
  const span = Math.max(hi - lo, 2);
  const xs = i => P + i * (W - 2*P) / Math.max(vals.length - 1, 1);
  const ys = v => H - P - (v - lo) / span * (H - 2*P);
  let d = '', pen = false;
  pts.forEach((v,i) => {
    if(v === null){ pen = false; return; }
    d += (pen ? 'L' : 'M') + xs(i).toFixed(1) + ' ' + ys(v).toFixed(1) + ' ';
    pen = true;
  });
  const last = pts.filter(v => v !== null).pop() || 100;
  const up = last >= 100;
  const col = up ? '#f04a45' : '#2fbf6b';
  const base = ys(100);
  return '<svg class="spark" viewBox="0 0 120 32" preserveAspectRatio="none">'
    + '<line x1="0" y1="' + base.toFixed(1) + '" x2="120" y2="' + base.toFixed(1) + '" stroke="#2a3442" stroke-width=".7" stroke-dasharray="2 2"/>'
    + '<path d="' + d + '" fill="none" stroke="' + col + '" stroke-width="1.5" stroke-linejoin="round" stroke-linecap="round"/>'
    + '</svg>';
}

/* ===== 列表渲染 ===== */
const PAGE = 300;
let shown = PAGE;

function hitEvent(e){
  return sel < 0 || e.all.indexOf(sel) >= 0;
}
function conceptSet(){
  // 选中概念时，该概念为命中，其余照常显示
  return sel;
}

function chipsHTML(list, isTdx){
  return list.map(i => {
    const cls = 'chip' + (isTdx ? ' tdx' : '') + (i === sel ? ' hit' : '');
    return '<span class="' + cls + '" data-i="' + i + '" title="筛选：' + cn[i] + '">' + cn[i] + '</span>';
  }).join('');
}

function renderList(){
  const tbody = document.getElementById('tbody');
  const wrap = document.querySelector('.tblwrap');
  const keepTop = wrap ? wrap.scrollTop : 0;
  const rows = evAll.filter(hitEvent);
  document.getElementById('lcount').textContent = '共 ' + rows.length + ' 条' + (rows.length > LIST_ROWS ? ' · 框内滚动查看' : '');
  document.getElementById('ltitle').innerHTML = sel < 0
    ? '全部涨停事件 <small>时间倒序 · 最新在前</small>'
    : '「' + cn[sel] + '」涨停股票 <small>时间倒序 · 最新在前</small>';

  const slice = rows.slice(0, shown);
  tbody.innerHTML = slice.map(e => {
    const m = st[e.c];
    const bd = m.b === '创业板' ? 'bd gem' : (m.b === '科创板' ? 'bd star' : 'bd');
    const lb = e.ln || (e.l ? e.l + '连板' : '');
    const lbCls = (lb.indexOf('首') >= 0 || e.l <= 1) ? 'lb first' : 'lb';
    const pct = (e.p === null || e.p === undefined) ? '—' : e.p.toFixed(2) + '%';
    const chips = (e.t.length || e.x.length)
      ? chipsHTML(e.t, false) + chipsHTML(e.x, true)
      : '<span style="color:#5f6f80;font-size:11.5px">—</span>';
    return '<tr>'
      + '<td class="dt"><span class="d">' + fmt(e.d) + '</span><span class="w">' + wd(e.d) + '</span></td>'
      + '<td class="code">' + e.c + '</td>'
      + '<td class="nm">' + m.n + '</td>'
      + '<td><span class="' + bd + '">' + m.b + '</span></td>'
      + '<td class="' + lbCls + '">' + (lb || '—') + '</td>'
      + '<td class="pct">' + pct + '</td>'
      + '<td><div class="chips">' + chips + '</div></td>'
      + '<td>' + sparkline(m.s) + '</td>'
      + '</tr>';
  }).join('');

  const rest = rows.length - slice.length;
  const moreEl = document.getElementById('more');
  moreEl.textContent = rest > 0 ? ('还有 ' + rest + ' 条 · 滚动到底自动加载（或点击）') : '';
  moreEl.style.cursor = rest > 0 ? 'pointer' : 'default';
  moreEl.onclick = () => { if(rest > 0){ shown += 400; renderList(); } };
  if(wrap) wrap.scrollTop = keepTop;
  layoutFit();
  requestAnimationFrame(layoutFit);   // 二次校正：等 SVG/字体布局稳定后再量一次
}

/* 列表框高度锁定：最多显示 8 条，超出在框内滚动；右栏高度与列表底部齐平 */
const LIST_ROWS = 8;
function layoutFit(){
  const wrap = document.querySelector('.tblwrap');
  if(!wrap) return;
  const rows = wrap.querySelectorAll('tbody tr');
  const head = wrap.querySelector('thead tr');
  const headH = head ? head.offsetHeight : 40;
  if(!rows.length){
    wrap.style.maxHeight = 'none';
  } else {
    const n = Math.min(LIST_ROWS, rows.length);
    const bodyH = (rows[n-1].offsetTop + rows[n-1].offsetHeight) - rows[0].offsetTop;
    wrap.style.maxHeight = Math.ceil(bodyH + headH + 3) + 'px';
  }

  // 右栏与左侧列表底部对齐，超出部分在池内滚动
  const side = document.querySelector('.side');
  if(!side) return;
  if(window.innerWidth < 1080){ side.style.maxHeight = 'none'; return; }
  const wrapBottom = wrap.getBoundingClientRect().bottom + window.scrollY;
  const keep = side.style.position;
  side.style.position = 'static';                 // 临时解除 sticky，量静态位置
  const sideTop = side.getBoundingClientRect().top + window.scrollY;
  side.style.position = keep;
  const h = Math.max(200, Math.round(wrapBottom - sideTop));
  side.style.maxHeight = Math.min(h, window.innerHeight - 28) + 'px';
}

/* 滚动到底自动加载更多 */
const moreObserver = new IntersectionObserver(ents => {
  const el = document.getElementById('more');
  if(ents[0].isIntersecting && el.textContent.indexOf('还有') === 0){
    shown += 400; renderList();
  }
}, {rootMargin: '300px'});
moreObserver.observe(document.getElementById('more'));

/* 概念详情 + 节奏曲线 */
function renderDetail(){
  const cb = document.getElementById('clearSel');
  cb.style.display = sel >= 0 ? '' : 'none';

  // 未选概念时展示全市场日历，选中后展示该概念日历 —— 卡片常驻，不依赖点击
  const rows = sel < 0 ? evAll : evAll.filter(hitEvent);
  const codes = new Set(rows.map(r => r.c));
  const per = {}; days.forEach(d => per[d] = 0);
  rows.forEach(r => per[r.d]++);
  const mx = Math.max(...days.map(d => per[d]), 1);
  let peak = days[0];
  days.forEach(d => { if(per[d] > per[peak]) peak = d; });
  const dset = [...new Set(rows.map(r => r.d))].sort();

  if(sel < 0){
    document.getElementById('dname').innerHTML = '全市场 · 涨停日历 <em>未筛选</em>';
    document.getElementById('dmeta').innerHTML =
      '<span>涨停股票<b>' + codes.size + '</b></span>'
      + '<span>涨停事件<b>' + rows.length + '</b></span>'
      + '<span>日均<b>' + (rows.length / days.length).toFixed(1) + ' 家</b></span>';
    document.getElementById('rlab').textContent = '每个交易日的涨停家数 · 峰值 ' + mx + ' 家（' + fmt(peak) + '）';
  } else {
    document.getElementById('dname').innerHTML = cn[sel] + ' <em>' + cnt[sel] + ' 次涨停</em>';
    document.getElementById('dmeta').innerHTML =
      '<span>涉及个股<b>' + codes.size + '</b></span>'
      + '<span>涨停事件<b>' + rows.length + '</b></span>'
      + '<span>首个<b>' + fmt(dset[0]) + '</b></span>'
      + '<span>最近<b>' + fmt(dset[dset.length-1]) + '</b></span>';
    document.getElementById('rlab').textContent = '该概念每个交易日的涨停家数 · 峰值 ' + mx + ' 家（' + fmt(peak) + '）';
  }

  document.getElementById('bars').innerHTML = days.map(d => {
    const c = per[d];
    const h = c ? Math.max(4, Math.round(c / mx * 84)) : 2;
    const hot = (d === peak && c > 0) ? ' peak' : '';
    return '<div class="bar' + (c ? hot : ' zero') + '" style="height:' + h + 'px" title="' + fmt(d) + ' · ' + c + ' 家"></div>';
  }).join('');
  document.getElementById('ax0').textContent = fmt(days[0]);
  document.getElementById('ax1').textContent = fmt(days[days.length-1]);
}

function renderAll(){
  shown = PAGE;
  try{ history.replaceState(null, '', sel >= 0 ? '#' + encodeURIComponent(cn[sel]) : location.pathname + location.search); }catch(err){}
  renderDetail(); renderList(); drawTrend();
}

/* 表格内概念标签点击 -> 切换筛选 */
document.getElementById('tbody').addEventListener('click', e => {
  const c = e.target.closest('.chip');
  if(!c) return;
  const i = +c.dataset.i;
  sel = (sel === i) ? -1 : i;
  renderPool();
  renderAll();
  const lh = document.querySelector('.listhead');
  if(lh && lh.getBoundingClientRect().top < 0) window.scrollTo({top: lh.offsetTop + lh.parentElement.offsetTop - 12, behavior:'smooth'});
});


/* ===== 走势曲线（仿对局结算图） ===== */
const MAXA = __MAXA__;
/* 配色：最初的高饱和色板（12 色循环使用），亮、撞色明显、在深底上最醒目 */
const PAL = ['#ff5a52','#ffc23c','#3ee07f','#4d9dff','#b487ff','#ff7ad9',
             '#22d3d8','#ff9f45','#8ce65a','#7b8cff','#e0b341','#ff5f9e'];
const TITLES = {
  chgt:['概念高度','只看当前选中概念 · 连板股从首次连板当天起画、首板从封板当天起画（起点前一天记 0%）· 鼠标横向滑动查看每日排名']
};

const dayEv = {};
evAll.forEach(e => { (dayEv[e.d] = dayEv[e.d] || []).push(e); });
const winCnt = {};
evAll.forEach(e => { winCnt[e.c] = (winCnt[e.c] || 0) + 1; });

/* ===== 曲线入选限制：出现过连板 + 最近交易日的首板 ===== */
const LASTDAY = days[days.length - 1];                    // 最近交易日
const md = d => d.slice(4, 6) + '-' + d.slice(6, 8);      // 20261030 -> 10-30
const maxLB = {};                                        // 个股区间内最高连板数
evAll.forEach(e => { const v = Math.max(e.L || 0, e.l || 0); if(v > (maxLB[e.c] || 0)) maxLB[e.c] = v; });
const firstLast = new Set();                             // 最近交易日当天首板（只 1 个板）的票
evAll.forEach(e => { if(e.d === LASTDAY && (e.l || 1) <= 1) firstLast.add(e.c); });
const isLianban = c => (maxLB[c] || 0) >= 2;
const isHot = c => isLianban(c) || firstLast.has(c);     // 曲线入选资格

/* ===== 每只股票的曲线起点 ===== */
const dayIdx = {};
days.forEach((d, i) => { dayIdx[d] = i; });
/* 涨停日索引：画曲线时据此给「因涨停而上涨」的那一段加亮光外壳 */
const ztHit = {};
evAll.forEach(e => {
  const k = dayIdx[e.d];
  if(k === undefined) return;
  (ztHit[e.c] || (ztHit[e.c] = new Set())).add(k);
});
const evByCode = {};
evAll.forEach(e => { (evByCode[e.c] = evByCode[e.c] || []).push(e); });
/* 起点规则：
   连板股 → 它「第一次连板」那一段的第一天（事件日 idx 减去 l-1）；
   其余（最近交易日首板）→ 最近交易日的封板当天。
   两种情况都约定：起点前一天为 0%，起点之前不出点。 */
function startIdxOf(code){
  let s = Infinity;
  (evByCode[code] || []).forEach(e => {
    if((e.l || 0) >= 2 && dayIdx[e.d] !== undefined){
      const st0 = dayIdx[e.d] - (e.l - 1);
      if(st0 < s) s = st0;
    }
  });
  if(isFinite(s)) return Math.max(0, s);
  const k = dayIdx[LASTDAY];
  return k === undefined ? 0 : k;
}

let _mem = null;
function conceptMembers(){
  if(_mem) return _mem;
  _mem = new Map();
  evAll.forEach(e => e.all.forEach(i => {
    let z = _mem.get(i);
    if(!z){ z = new Set(); _mem.set(i, z); }
    z.add(e.c);
  }));
  return _mem;
}

const SC = new Map();
function seriesFor(kind, key){
  if(kind === 'chgt') kind = 'snav';
  const ck = kind + '|' + key;
  if(SC.has(ck)) return SC.get(ck);
  const cum = [], day = [], cumO = [];
  if(kind === 'cnav'){
    const ms = conceptMembers().get(key) || new Set();
    let nav = 1;
    days.forEach((d, k) => {
      let sum = 0, n = 0;
      ms.forEach(c => {
        const arr = st[c] && st[c].s; if(!arr) return;
        const v = arr[k];
        if(v !== null && v !== undefined && !isNaN(v)){ sum += +v; n++; }
      });
      if(n){ day.push(sum / n); nav *= 1 + (sum / n) / 100; }
      else { day.push(null); }
      cum.push((nav - 1) * 100);
    });
  } else if(kind === 'ccnt'){
    let acc = 0;
    days.forEach(d => {
      let n = 0;
      (dayEv[d] || []).forEach(e => { if(e.all.indexOf(key) >= 0) n++; });
      acc += n; day.push(n); cum.push(acc);
    });
  } else if(kind === 'snav'){
    /* 每只股票从自己的起点开始画：
       连板股 → 第一次连板那一段的第一天；最近交易日首板 → 封板当天。
       起点前一天锚 0%，起点之前不出点（null）。 */
    const s0 = startIdxOf(key);
    const oarr = (st[key] && st[key].o) || [];
    let nav = 1;
    days.forEach((d, k) => {
      const arr = st[key] && st[key].s;
      const v = arr ? arr[k] : null;
      const has = !(v === null || v === undefined || isNaN(v));
      if(k < s0){
        day.push(has ? +v : null);
        cum.push(k === s0 - 1 ? 0 : null);
        cumO.push(k === s0 - 1 ? 0 : null);
      } else {
        let navO = nav;
        if(has){
          day.push(+v);
          const ov = oarr[k];
          const hasO = !(ov === null || ov === undefined || isNaN(ov));
          navO = nav * (1 + (hasO ? +ov : +v) / 100);      // 当日开盘价对应净值（无开盘数据则退回收盘）
          nav *= 1 + (+v) / 100;
        } else day.push(null);
        cum.push((nav - 1) * 100);
        cumO.push(has ? (navO - 1) * 100 : null);          // 停牌日不出实体
      }
    });
  } else {
    let acc = 0;
    days.forEach(d => {
      let n = 0;
      (dayEv[d] || []).forEach(e => { if(e.c === key) n++; });
      acc += n; day.push(n); cum.push(acc);
    });
  }
  if(cumO.length !== days.length){ cumO.length = 0; days.forEach(() => cumO.push(null)); }
  const o = {cum, day, cumO};
  SC.set(ck, o);
  return o;
}

function pickActors(mode, ignoreFirst){
  /* 概念高度：未选概念不出曲线；选了概念后先按「连板股 + 最近交易日首板」筛掉杂线，
     勾选「忽略最近交易日首板」后再把非连板的剔掉；
     然后按 连板高度 → 最近交易日首板 → 区间涨幅 排序取前 MAXA 只（列表不受此限制） */
  if(mode === 'chgt'){
    /* 未选概念时给一组「全市场」默认曲线：区间内连板高度最高的票，保证首屏就有图 */
    let codes = sel < 0
      ? Object.keys(st)
      : Array.from(conceptMembers().get(sel) || []);
    codes = codes.filter(isHot);
    if(ignoreFirst === undefined ? IGNORE_FIRST : ignoreFirst) codes = codes.filter(isLianban);
    const lastCum = c => { const o = seriesFor('snav', c); return o.cum[o.cum.length - 1] || 0; };
    codes.sort((a, b) =>
      (maxLB[b] || 0) - (maxLB[a] || 0)
      || (firstLast.has(b) ? 1 : 0) - (firstLast.has(a) ? 1 : 0)
      || lastCum(b) - lastCum(a)
      || (winCnt[b] || 0) - (winCnt[a] || 0));
    return codes.slice(0, MAXA);
  }
  const codes = sel >= 0 ? Array.from(conceptMembers().get(sel) || []) : Object.keys(st);
  codes.sort((a, b) => (winCnt[b] || 0) - (winCnt[a] || 0) || a.localeCompare(b));
  return codes.slice(0, MAXA);
}

/* 阈值滑杆：只保留「最终累计涨幅 > THR」的曲线；THR = 0 表示全部显示 */
let THR = 0, IGNORE_FIRST = false, COL = {};

function renderThr(g){
  const wrap = document.getElementById('thr');
  const svg = document.getElementById('thrsvg');
  const bub = document.getElementById('thrv');
  if(!wrap || !svg) return;
  if(!g){ wrap.style.display = 'none'; if(bub) bub.style.display = 'none'; return; }
  const H = g.plotH;
  wrap.style.display = 'block';
  wrap.style.top = g.padT + 'px';
  wrap.style.height = H + 'px';
  const yv = v => g.yOf(v) - g.padT;
  const hy = Math.max(0, Math.min(H, yv(THR)));
  let s = '<line x1="13" y1="0" x2="13" y2="' + H + '" stroke="#26313d" stroke-width="2"/>';
  /* 阈值以下的「剔除区」用红底提示 */
  if(THR > 0 && hy < H - 0.5){
    s += '<rect x="10" y="' + hy.toFixed(1) + '" width="6" height="' + (H - hy).toFixed(1)
      + '" fill="rgba(240,74,69,.22)" rx="3"/>';
  }
  (g.tk || []).forEach(v => {
    const y = yv(v);
    if(y < -0.5 || y > H + 0.5) return;
    s += '<line x1="7" y1="' + y.toFixed(1) + '" x2="11" y2="' + y.toFixed(1) + '" stroke="#3a4757" stroke-width="1"/>';
  });
  s += '<rect x="4" y="' + (hy - 5).toFixed(1) + '" width="18" height="10" rx="5" fill="#e0b341" stroke="#ffe6a6" stroke-width="1"/>';
  svg.setAttribute('viewBox', '0 0 26 ' + H);
  svg.setAttribute('height', H);
  svg.innerHTML = s;
  if(bub){
    bub.style.display = 'block';
    bub.textContent = THR > 0 ? '滑杆 ≥' + THR + '%' : '滑杆 0% · 全部显示';
  }
}

(function initThr(){
  const svg = document.getElementById('thrsvg');
  if(!svg) return;
  let dragging = false;
  const setFromY = clientY => {
    const g = TREND.geo; if(!g) return;
    const r = svg.getBoundingClientRect();
    const y = Math.max(0, Math.min(g.plotH, clientY - r.top));
    let v = g.lo + (g.plotH - y) / g.plotH * (g.hi - g.lo);
    v = Math.min(Math.max(g.hi, 0), Math.max(0, Math.round(v)));
    if(v === THR) return;
    THR = v;
    drawTrend();
  };
  svg.addEventListener('pointerdown', e => {
    dragging = true;
    try{ svg.setPointerCapture(e.pointerId); }catch(err){}
    setFromY(e.clientY); e.preventDefault();
  });
  svg.addEventListener('pointermove', e => { if(dragging) setFromY(e.clientY); });
  ['pointerup','pointercancel'].forEach(t => svg.addEventListener(t, () => { dragging = false; }));
})();

(function initIgnore(){
  const cb = document.getElementById('ignoreFirst'), lab = document.getElementById('copt');
  if(!cb) return;
  cb.addEventListener('change', () => {
    IGNORE_FIRST = cb.checked;
    if(lab) lab.classList.toggle('on', IGNORE_FIRST);
    drawTrend();
  });
})();

function niceStep(span, n){
  const raw = span / n;
  const mag = Math.pow(10, Math.floor(Math.log10(raw) || 0));
  const norm = raw / mag;
  const m = norm <= 1 ? 1 : norm <= 2 ? 2 : norm <= 2.5 ? 2.5 : norm <= 5 ? 5 : 10;
  return m * mag;
}
function hexA(h, a){
  const n = parseInt(h.slice(1), 16);
  return 'rgba(' + ((n >> 16) & 255) + ',' + ((n >> 8) & 255) + ',' + (n & 255) + ',' + a + ')';
}
function fmtPct(v, dig){
  if(v === null || v === undefined || isNaN(v)) return '—';
  dig = dig === undefined ? 1 : dig;
  return (v > 0 ? '+' : '') + (+v).toFixed(dig) + '%';
}
function pctCol(v){
  if(v === null || v === undefined) return '#5f6f80';
  return v > 0 ? '#ff8b84' : (v < 0 ? '#4fd08a' : '#8494a7');
}
function fmtTick(v, isCnt){
  if(isCnt) return Math.round(v) + ' 次';
  const t = Math.abs(v) >= 10 ? Math.round(v) : +v.toFixed(1);
  return (t > 0 ? '+' : '') + t + '%';
}

const TREND = {mode:'chgt', geo:null, actors:[], S:[], idx:-1};
let hiAct = -1;                     // 图例点选的高亮股票（按代码，不是概念索引）

function drawTrend(){
  const box = document.getElementById('chartwrap');
  const svg = document.getElementById('csvg');
  if(!box || !svg) return;
  const mode = TREND.mode, kind = (mode === 'chgt' ? 'snav' : mode);
  const isCnt = kind.slice(-3) === 'cnt', isCn = kind[0] === 'c';
  const W = box.clientWidth || 1200, H = box.clientHeight || 440;
  const cand = pickActors(mode);
  const emptyEl = document.getElementById('cempty');
  const ttl = document.getElementById('ctitle'), sub = document.getElementById('csub');
  const ce1 = document.getElementById('ce1'), ce2 = document.getElementById('ce2');

  // 未选概念 / 没有候选：清空曲线，只留空状态提示
  if(!cand.length){
    svg.innerHTML = '';
    TREND.geo = null; TREND.actors = []; TREND.S = []; TREND.idx = -1;
    document.getElementById('legend').innerHTML = '';
    ['cross','timebub','board'].forEach(id => { const el = document.getElementById(id); if(el) el.style.display = 'none'; });
    if(emptyEl) emptyEl.style.display = 'flex';
    renderThr(null);
    if(sel >= 0){
      const mem = Array.from(conceptMembers().get(sel) || new Set());
      const total = mem.length;
      const fbOnly = mem.filter(c => firstLast.has(c) && !isLianban(c)).length;
      ttl.textContent = TITLES[mode][0] + ' · ' + cn[sel];
      if(IGNORE_FIRST && fbOnly > 0){
        if(ce1) ce1.textContent = '都首板 · 已被勾选忽略';
        if(ce2) ce2.textContent = '「' + cn[sel] + '」共 ' + total + ' 只涨停股，其中连板 0 只、最近交易日首板 ' + fbOnly
          + ' 只；已勾选「忽略最近交易日首板」，取消勾选即可看到这 ' + fbOnly + ' 条曲线';
        sub.textContent = '曲线只画「连板股 + 最近交易日首板」，勾选忽略首板后该概念无剩余曲线';
      } else {
        if(ce1) ce1.textContent = '该概念暂无可画曲线的股票';
        if(ce2) ce2.textContent = '「' + cn[sel] + '」共 ' + total + ' 只涨停股，其中没有出现过连板（连续两个交易日涨停），'
          + '最近交易日（' + md(LASTDAY) + '）也没有首板涨停的股票；下方列表仍完整列出该概念全部涨停事件';
        sub.textContent = '曲线只画「连板股 + 最近交易日首板」，该概念 ' + total + ' 只涨停股均不符合';
      }
    } else {
      ttl.textContent = TITLES[mode][0];
      if(ce1) ce1.textContent = '未选择概念';
      if(ce2) ce2.textContent = '在右侧概念标签池点选一个概念，这里会画出该概念下涨停股的走势曲线';
      sub.textContent = TITLES[mode][1];
    }
    return;
  }

  COL = {};                                                  // 配色按候选顺序固定，拖动滑杆时颜色不跳
  cand.forEach((c, i) => { COL[c] = PAL[i % PAL.length]; });
  const SO = cand.map(a => seriesFor(kind, a));               // 候选全量：用来定标尺，保证拖动滑杆时刻度不跳
  const finalOf = o => { const v = o.cum[o.cum.length - 1]; return (v === null || v === undefined || isNaN(v)) ? -1e9 : v; };
  const keep = cand.map((a, i) => i).filter(i => THR <= 0 || finalOf(SO[i]) > THR);
  const actors = keep.map(i => cand[i]);
  const S = keep.map(i => SO[i]);

  // 标题
  const scopeName = sel >= 0 ? cn[sel] : '全部概念';
  const memSet = sel >= 0 ? (conceptMembers().get(sel) || new Set()) : new Set(Object.keys(st));
  ttl.textContent = TITLES[mode][0] + ' · ' + scopeName;
  const total = memSet.size;
  const hotN = Array.from(memSet).filter(isHot).length;
  const lbN = Array.from(memSet).filter(isLianban).length;
  const fbN = Array.from(memSet).filter(c => firstLast.has(c) && !isLianban(c)).length;
  sub.textContent = (sel >= 0
      ? TITLES[mode][1] + ' · 该概念 '
      : '未选概念 · 默认展示全市场连板高度 TOP' + MAXA + '，点右侧标签池切换单概念 · 全市场 ')
    + total + ' 只涨停股，符合条件 ' + hotN
    + ' 只（连板 ' + lbN + ' 只 + 最近交易日首板 ' + fbN + ' 只）'
    + (IGNORE_FIRST ? '，已勾选忽略首板（剔除 ' + Math.max(0, pickActors(mode, false).length - cand.length) + ' 只）' : '')
    + (hotN > cand.length
        ? '，按 连板高度 → 最近交易日首板 → 区间涨幅 取前 ' + cand.length + ' 只'
        : '，全部入选')
    + (THR > 0 ? '；滑杆剔除最终涨幅 ≤' + THR + '% 的 ' + (cand.length - actors.length) + ' 只，现存 ' + actors.length + ' 只' : '');

  let dmin = Infinity, dmax = -Infinity;
  SO.forEach(o => [o.cum, o.cumO].forEach(arr => arr && arr.forEach(v => {
    if(v === null || v === undefined || isNaN(v)) return;
    if(v > dmax) dmax = v; if(v < dmin) dmin = v;
  })));
  if(!isFinite(dmin)){ dmin = 0; dmax = 1; }
  let lo = Math.min(0, dmin);
  // 若所有曲线都远离 0，底部会空一大块 —— 此时贴住数据下沿
  if(dmin - lo > (dmax - dmin) * 0.42) lo = dmin - (dmax - dmin) * 0.10;
  let hi = dmax;
  if(hi - lo < 1e-6) hi = lo + (isCnt ? 1 : 5);
  hi = hi + (hi - lo) * 0.12;

  const padL = 18, padR = 96, padT = 32, padB = 44;
  const plotW = Math.max(10, W - padL - padR);
  const plotH = Math.max(10, H - padT - padB);
  const stepX = plotW / Math.max(days.length - 1, 1);
  const yOf = v => padT + plotH - (v - lo) / (hi - lo) * plotH;
  const xOf = i => padL + i * stepX;

  const nWant = Math.max(6, Math.min(9, Math.round(plotH / 64)));   // 画布越高，横向网格越多
  const step = niceStep(hi - lo, nWant);
  // 下沿仅在损失很小时才对齐到刻度，否则底部会空出一大块
  const loAl = Math.floor(lo / step) * step;
  if(lo - loAl < step * 0.35) lo = loAl;
  hi = Math.ceil(hi / step) * step;
  let ticks = [];
  for(let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) ticks.push(+v.toFixed(6));
  if(ticks.length > 11) ticks = ticks.filter((v, i) => i % 2 === 0);

  let g = '';
  ticks.forEach(v => {
    const y = yOf(v);
    if(y < padT - 1.5 || y > padT + plotH + 1.5) return;
    g += '<line x1="' + padL + '" y1="' + y.toFixed(1) + '" x2="' + (padL + plotW) + '" y2="' + y.toFixed(1)
      + '" stroke="' + (v === 0 ? '#3a4a5c' : '#1f2937') + '" stroke-width="1"/>';
    g += '<text x="' + (padL + plotW + 12) + '" y="' + (y + 4).toFixed(1)
      + '" fill="#7d90a4" font-size="11.5" font-family="Consolas,monospace">' + fmtTick(v, isCnt) + '</text>';
  });

  g += '<line x1="' + padL + '" y1="' + (padT + plotH) + '" x2="' + (padL + plotW) + '" y2="' + (padT + plotH)
    + '" stroke="#33414f" stroke-width="1"/>';

  const xt = [0, 6, 12, 18, 24, days.length - 1].filter((v, i, a) => v < days.length && a.indexOf(v) === i);
  xt.forEach(i => {
    const x = xOf(i);
    g += '<line x1="' + x.toFixed(1) + '" y1="' + (padT + plotH) + '" x2="' + x.toFixed(1) + '" y2="' + (padT + plotH + 5)
      + '" stroke="#2a3644" stroke-width="1"/>';
    g += '<text x="' + x.toFixed(1) + '" y="' + (padT + plotH + 21)
      + '" fill="#71839a" font-size="11.5" text-anchor="middle" font-family="Consolas,monospace">'
      + days[i].slice(4,6) + '-' + days[i].slice(6,8) + '</text>';
  });

  const geo = {W, H, padL, padR, padT, padB, plotW, plotH, stepX, xOf, yOf, isCnt, isCn, actors, S, tk:ticks, lo, hi};

  /* 滑杆把线全滤掉时：保留刻度与滑杆，只提示 */
  if(!actors.length){
    svg.setAttribute('viewBox', '0 0 ' + W + ' ' + H);
    svg.innerHTML = g;
    TREND.geo = geo; TREND.actors = []; TREND.S = []; TREND.idx = -1;
    document.getElementById('legend').innerHTML = '';
    ['cross','timebub','board'].forEach(id => { const el = document.getElementById(id); if(el) el.style.display = 'none'; });
    if(emptyEl) emptyEl.style.display = 'flex';
    if(ce1) ce1.textContent = '滑杆把曲线全滤掉了';
    if(ce2) ce2.textContent = '当前阈值「最终涨幅 > ' + THR + '%」，这 ' + cand.length + ' 只都不满足；把右侧金色滑块往下拉即可恢复';
    renderThr(geo);
    return;
  }
  if(emptyEl) emptyEl.style.display = 'none';

  const hiIdx = (!isCn && hiAct >= 0) ? actors.indexOf(hiAct) : -1;

  /* ===== 折线 + 每日圆点 =====
     每只股票在每个交易日占一个固定横向槽位（第 i 只 → 第 i 槽，与图例顺序一致）。
     线：该股收盘累计涨幅，颜色按个股区分（PAL 循环）。
     点：每日一个，红＝当日上涨、绿＝当日下跌；当日涨停的再套一圈金色高亮环。 */
  const nA = actors.length;
  const slotW = Math.max(1, Math.min(10, stepX / Math.max(nA, 1)));
  const C_UP = '#f0453f', C_DN = '#22b573', C_ZT = '#ffc83c';

  // ① 折线
  for(let i = 0; i < nA; i++){
    const o = S[i];
    const isHi = i === hiIdx, dim = hiIdx >= 0 && !isHi;
    const col = COL[actors[i]] || PAL[i % PAL.length];
    const cxBase = (i - (nA - 1) / 2) * slotW;
    let d = '', pen = false;
    for(let k = 0; k < days.length; k++){
      const v = o.cum[k];
      if(v === null || v === undefined || isNaN(v)){ pen = false; continue; }
      d += (pen ? 'L' : 'M') + (xOf(k) + cxBase).toFixed(1) + ' ' + yOf(v).toFixed(1);
      pen = true;
    }
    if(!d) continue;
    g += '<path d="' + d + '" fill="none" stroke="' + col + '" stroke-width="' + (isHi ? 2.6 : 1.55)
      + '" stroke-linejoin="round" stroke-linecap="round" opacity="' + (dim ? 0.15 : (isHi ? 1 : 0.85)).toFixed(2)
      + '"/>';
  }

  // ② 圆点：红涨 / 绿跌，涨停外加金圈
  for(let i = 0; i < nA; i++){
    const o = S[i];
    const isHi = i === hiIdx, dim = hiIdx >= 0 && !isHi;
    const alpha = dim ? 0.16 : 1;
    const zt = ztHit[actors[i]] || null;
    const cxBase = (i - (nA - 1) / 2) * slotW;

    for(let k = 0; k < days.length; k++){
      const v = o.cum[k], dv = o.day[k];
      if(v === null || v === undefined || isNaN(v)) continue;
      const cx = (xOf(k) + cxBase).toFixed(1);
      const cy = yOf(v).toFixed(1);
      const up = !(dv === null || dv === undefined || isNaN(dv)) && dv >= 0;
      const hot = !!(zt && zt.has(k));

      if(hot){
        // 金色高亮：外发光 + 金环 + 内点
        g += '<circle cx="' + cx + '" cy="' + cy + '" r="' + (isHi ? 8.6 : 6.8)
          + '" fill="' + C_ZT + '" opacity="' + (alpha * 0.13).toFixed(2) + '"/>';
        g += '<circle cx="' + cx + '" cy="' + cy + '" r="' + (isHi ? 5.2 : 4.4)
          + '" fill="none" stroke="' + C_ZT + '" stroke-width="' + (isHi ? 2 : 1.5)
          + '" opacity="' + alpha.toFixed(2) + '"/>';
        g += '<circle cx="' + cx + '" cy="' + cy + '" r="' + (isHi ? 2.9 : 2.5)
          + '" fill="' + C_UP + '" opacity="' + alpha.toFixed(2) + '"/>';
      } else {
        g += '<circle cx="' + cx + '" cy="' + cy + '" r="' + (isHi ? 3.6 : 3)
          + '" fill="' + (up ? C_UP : C_DN) + '" opacity="' + (alpha * 0.98).toFixed(2) + '"'
          + ' stroke="#0b1117" stroke-width="0.9"/>';
      }
    }
  }



  svg.setAttribute('viewBox', '0 0 ' + W + ' ' + H);
  svg.innerHTML = g;

  TREND.geo = geo;
  TREND.actors = actors; TREND.S = S;
  renderLegend();
  renderThr(geo);
  if(TREND.idx >= 0) paint(TREND.idx);
}

function paint(idx){
  const g = TREND.geo; if(!g) return;
  idx = Math.max(0, Math.min(days.length - 1, idx));
  TREND.idx = idx;
  const d = days[idx], x = g.xOf(idx);

  const cross = document.getElementById('cross');
  cross.style.display = 'block';
  cross.style.left = x.toFixed(1) + 'px';
  cross.style.top = (g.padT - 12) + 'px';
  cross.style.height = (g.plotH + 12) + 'px';

  const tb = document.getElementById('timebub');
  tb.style.display = 'block';
  tb.textContent = fmt(d) + ' ' + wd(d);
  tb.style.left = x.toFixed(1) + 'px';
  tb.style.top = '4px';

  const raw = g.actors.map((a, i) => ({a, i, v: TREND.S[i].cum[idx], dv: TREND.S[i].day[idx]}));
  // 曲线尚未开始（起点在该日之后）的票排到末尾，显示「未起」
  const rows = raw.filter(r => r.v !== null && r.v !== undefined && !isNaN(r.v)).sort((p, q) => q.v - p.v)
    .concat(raw.filter(r => r.v === null || r.v === undefined || isNaN(r.v)));
  const box = document.getElementById('board');
  box.innerHTML = '<div class="bh"><span>' + (g.isCn ? '概念排名' : '个股排名') + '</span><span>'
    + (g.isCnt ? '累计板数' : '累计涨幅') + '</span></div>'
    + rows.map(r => {
      const col = COL[r.a] || PAL[r.i % PAL.length];   // 与图上连线同色
      const nm = g.isCn ? cn[r.a] : ((st[r.a] && st[r.a].n) || r.a);
      const none = (r.v === null || r.v === undefined || isNaN(r.v));
      const d1 = (none || r.dv === null) ? '—' : (g.isCnt ? '+' + r.dv + '次' : fmtPct(r.dv, 2));
      const d2 = none ? '未起' : (g.isCnt ? (r.v + ' 次') : fmtPct(r.v, 1));
      return '<div class="brow" style="background:linear-gradient(90deg,' + hexA(col, .17) + ',rgba(255,255,255,0))">'
        + '<span class="cb" style="background:' + col + '"></span>'
        + '<span class="nm">' + nm + '</span>'
        + '<span class="d1" style="color:' + pctCol(r.dv) + '">' + d1 + '</span>'
        + '<span class="d2" style="color:' + (none ? '#5f6f80' : col) + '">' + d2 + '</span></div>';
    }).join('');
  box.style.display = 'block';
  const bw = 268;
  let left = x + 14;
  if(left + bw > g.W - 4) left = Math.max(4, x - bw - 14);
  box.style.left = left.toFixed(0) + 'px';
  box.style.maxHeight = Math.max(180, g.plotH - 6) + 'px';
  box.style.overflowY = 'auto';
  box.style.top = (g.padT + 8) + 'px';
}

function hideTrend(){
  TREND.idx = -1;
  ['cross','timebub','board'].forEach(id => { const el = document.getElementById(id); if(el) el.style.display = 'none'; });
}

function renderLegend(){
  const g = TREND.geo; if(!g) return;
  const el = document.getElementById('legend');
  el.innerHTML = g.actors.map((a, i) => {
    const col = COL[a] || PAL[i % PAL.length];      // 色块＝该股的连线颜色
    const nm = g.isCn ? cn[a] : ((st[a] && st[a].n) || a);
    const last = TREND.S[i].cum[TREND.S[i].cum.length - 1];
    const on = (!g.isCn && hiAct === a) ? ' sel' : '';
    const v = g.isCnt ? (last + '次') : fmtPct(last, 1);
    /* 标明入选原因：连板高度 优先，其次「最近交易日首板」 */
    let tag = '';
    if(!g.isCn){
      if(isLianban(a)) tag = '<s class="lbn">' + maxLB[a] + '连板</s>';
      else if(firstLast.has(a)) tag = '<s class="rcn">' + md(LASTDAY) + ' 首板</s>';
    }
    return '<div class="lg' + on + '" data-i="' + i + '"><i style="background:' + col + '"></i>' + nm + tag
      + '<b>' + v + '</b></div>';
  }).join('') + '<div class="lgnote"><i></i>每日圆点：<b style="color:#f0453f">红＝涨</b> / <b style="color:#22b573">绿＝跌</b> · <b style="color:#ffc83c">金圈＝当日涨停</b> · 线＝该股收盘累计涨幅</div>';
}

(function initTrend(){
  const box = document.getElementById('chartwrap');
  if(!box) return;
  box.addEventListener('mousemove', ev => {
    const g = TREND.geo; if(!g) return;
    const r = box.getBoundingClientRect();
    const x = ev.clientX - r.left;
    if(x < g.padL - 10 || x > g.padL + g.plotW + 10){ hideTrend(); return; }
    paint(Math.round((x - g.padL) / g.stepX));
  });
  box.addEventListener('mouseleave', hideTrend);

  document.getElementById('tabs').addEventListener('click', ev => {
    const b = ev.target.closest('.tab'); if(!b) return;
    TREND.mode = b.dataset.m;
    Array.prototype.forEach.call(document.querySelectorAll('.tab'), x => x.classList.toggle('on', x === b));
    hideTrend();
    drawTrend();
  });

  document.getElementById('legend').addEventListener('click', ev => {
    const el = ev.target.closest('.lg'); if(!el) return;
    const a = TREND.actors[+el.dataset.i]; if(a === undefined) return;
    hiAct = (hiAct === a) ? -1 : a;          // 再点一次取消高亮
    drawTrend();
  });
})();


window.addEventListener('resize', () => { layoutFit(); drawTrend(); });

renderPool();
renderAll();
layoutFit();
drawTrend();
</script>
</body>
</html>"""

page = (TPL
        .replace("__PAYLOAD__", payload)
        .replace("__MAXA__", str(MAXA_CONST))
        .replace("__D0__", f"{days[0][:4]}-{days[0][4:6]}-{days[0][6:8]}")
        .replace("__D1__", f"{days[-1][:4]}-{days[-1][4:6]}-{days[-1][6:8]}")
        .replace("__NSTOCK__", str(len(st_meta)))
        .replace("__NEV__", f"{len(ev):,}"))

open(OUT_HTML, "w", encoding="utf-8").write(page)
print(f"ok -> {OUT_HTML}")
print(f"概念 {len(cn_names)} / 股票 {len(st_meta)} / 事件 {len(ev)} / 体积 {len(page)/1024:.0f}KB")
_top = sorted(range(len(cn_names)), key=lambda i: -cnt[i])[:10]
print("TOP10:", [(cn_names[i], cnt[i]) for i in _top])
