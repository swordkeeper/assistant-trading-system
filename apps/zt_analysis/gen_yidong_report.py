# -*- coding: utf-8 -*-
"""合并涨停股「股票异动解析」数据，生成 HTML + Markdown 报告
用法: python gen_yidong_report.py <YYYYMMDD>
数据文件: zt_list_<date>.json + yidong_<date>_batch{1,2,3}.json + yidong_<date>_retry.json
zt_list 行格式: [code, name] 或 [code, name, 涨停原因, 几天几板, 原因揭秘]
"""
import json, re, os, html, sys

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(BASE, "data")
REPORTS = os.path.join(BASE, "reports")
for _d in (DATA, REPORTS):
    os.makedirs(_d, exist_ok=True)
DATE = sys.argv[1] if len(sys.argv) > 1 else "20261109"

# 20261109 专用兜底（旧名单只有两列）
LEGACY_FALLBACK = {
    "000530": {"reason": "核电核能.储能.通用设备", "lianban": "8天4板",
        "detail": "冰雪旅游将迎来旺季：1、冷热产业链综合方案服务提供商；掌握全球先进的二氧化碳跨临界冷热“五合一”零碳技术，为北京冬奥会多个比赛及配套冰场、哈尔滨亚冬会三个冰上场馆提供制冷设备；2、公司主要研究数据中心液冷的冷源部分，着重研发干冷器、氟泵系统、冷水系统，部分产品已实现小批量交付"},
    "688585": {"reason": "人形机器人.风电.机器人概念", "lianban": "1天1板",
        "detail": "苹果发布机器人自主控制系统HALO：公司推出面向个人及家庭场景的启元Q1消费级人形机器人和启元T1可变形机器人"},
    "600715": {"reason": "国企改革.影视院线.影院.网络直播.冬奥纪念品", "lianban": "14天7板",
        "detail": "AI短剧出海及商业化提速：公司影院业务推行“一店一策”创新和“影院+”业态，探索VR观影提升非票房收入，五棵松旗舰店为全国单店票房冠军"},
    "603683": {"reason": "人形机器人.电商概念", "lianban": "1天1板",
        "detail": "苹果发布机器人自主控制系统HALO：1、公司柔性触觉传感器适配人形机器人灵巧手等场景，相关产品已实现小批量量产，并与多家具身智能、灵巧手领域头部企业开展合作；2、公司为电池组装过程提供各类胶带，已成熟运用于软包电池、半固态电池；3、公司已实现在折叠屏手机应用场景上的产品突破并实现量产"},
    "600776": {"reason": "国企改革.AI智能体.信创.华为概念.信息安全.通信设备", "lianban": "1天1板",
        "detail": "中国商业航天首个星座出海项目签约，合作金额创历史纪录：公司开拓了星网卫星互联网网络维护项目，承接低轨卫星星座建设催生的地面站维护需求"},
    "603389": {"reason": "股东减持.电商概念.新零售.家居用品", "lianban": "1天1板",
        "detail": "公司主要从事中高端海派艺术家具产品的生产，参股子公司亚振钻石（持股30%）主要从事CVD大尺寸金刚石制造销售，最终产品包括金刚石衬底基片、光学透镜和大颗粒培育钻石"},
    "301226": {"reason": "人形机器人.微小盘股", "lianban": "1天1板",
        "detail": "苹果发布机器人自主控制系统HALO：1、公司电机有应用到功能型机器人产品，如泳池清洁机器人；公司有机器人关节电机的研发计划，目前没有市场应用；2、公司主营电机、风机，下游覆盖HVACR、交通车辆、通信系统、医疗健康、风电等领域；3、公司与华为在通信基站与数据中心等项目有合作"},
    "301718": {"reason": "粤港澳.CPO概念.华为概念.物联网.业绩预增.通信设备", "lianban": "1天1板",
        "detail": "公司目前涉及光通信产品，主要包括光传输终端（ONT）、PON等有线宽带接入产品，主要应用于家庭上网、政企办公等场景"},
    "603920": {"reason": "人形机器人.国企改革", "lianban": "1天1板",
        "detail": "多只行业龙头三季报业绩大增：特斯拉汽车、人形机器人PCB供货商，产品包括高精密互连HDI，软板（FPC）等"},
    "301010": {"reason": "微小盘股.回购计划.装饰建材", "lianban": "1天1板",
        "detail": "冰雪旅游迎来旺季：1、公司聚焦冰雪场馆围护系统核心需求，以金属面节能隔热保温夹芯板为核心产品，产品广泛应用于室内滑雪场、冰雪大世界的墙体与屋顶建设；2、公司参与了阿里飞天云数据中心等项目"},
    "001388": {"reason": "核电核能.芯片.人工智能", "lianban": "1天1板",
        "detail": "苹果发布机器人自主控制系统HALO：1、防冰治冰机器人以及智能巡检四足机器人是公司结合电力智能运维数字化和智能化转型需求，推出的新一代机器人产品，是公司空天地立体化协同巡检系统方案的重要组成部分；2、公司拟1.6亿元投资阜时科技，标的公司为国家级专精特新“小巨人”，专注物理AI空间感知SPAD-SoC芯片研发；3、公司通过自建与租赁并行模式构建算力体系，能够满足大规模模型训练需求；4、公司专注于电力智能化改造相关业务，输电线路智能巡检系统、变电站智能辅控系统等产品已广泛应用于国家电网"},
}

def load_fallback():
    """从 zt_list_<date>.json 生成兜底数据（5列行）；无则用 LEGACY_FALLBACK"""
    path = os.path.join(DATA, f"zt_list_{DATE}.json")
    fb = {}
    try:
        with open(path, encoding="utf-8") as f:
            rows = json.load(f)
        if rows and len(rows[0]) >= 5:
            for code, name, reason, lianban, detail in rows:
                # 触发事件与个股内容以孤立 I 分隔（形如 "事件I1、..."）
                m = re.match(r'^([^I]{8,}?)I(?=[\d\u4e00-\u9fff])', detail)
                if m:
                    detail = "【触发事件】" + m.group(1) + "\n" + detail[m.end():]
                fb[code] = {"reason": reason, "lianban": lianban, "detail": detail}
            return fb
    except FileNotFoundError:
        pass
    return {k: {"reason": v["reason"], "lianban": v["lianban"], "detail": v["detail"]}
            for k, v in LEGACY_FALLBACK.items()}

FALLBACK = load_fallback()

def load():
    items = []
    for i in (1, 2, 3):
        p = os.path.join(DATA, f"yidong_{DATE}_batch{i}.json")
        if os.path.exists(p):
            with open(p, encoding="utf-8") as f:
                items.extend(json.load(f))
    rp = os.path.join(DATA, f"yidong_{DATE}_retry.json")
    if os.path.exists(rp):
        with open(rp, encoding="utf-8") as f:
            retry = json.load(f)
        for r in retry:
            if r.get("found"):
                for it in items:
                    if it["code"] == r["code"] and not it.get("found"):
                        it.update(r)
                        break
    order_path = os.path.join(BASE, f"zt_list_{DATE}.json")
    with open(order_path, encoding="utf-8") as f:
        order = json.load(f)
    pos = {row[0]: i for i, row in enumerate(order)}
    items.sort(key=lambda x: pos.get(x["code"], 99))
    # 补齐名单中缺失的股票（如接口配额不足未查询），标记 pending
    seen = {it["code"] for it in items}
    for row in order:
        if row[0] not in seen:
            items.append({"code": row[0], "name": row[1], "found": False, "pending": True})
    items.sort(key=lambda x: pos.get(x["code"], 99))
    return items

NUM_RE = re.compile(r'(?:^|(?<=[\s。；]))([1-9][0-9]{0,1})、')

def clean_article(content):
    """把摘要中错乱的段落重排为：板块异动原因 -> 个股异动解析 -> 1、2、3... -> 来源"""
    if not content:
        return content
    text = content.replace("\r", "\n").strip()
    src = "来源：韭研公社APP 韭菜团子"
    text = re.sub(r'来源[:：][^\n]*', '', text)
    m_bk = re.search(r'板块异动原因[:：]([^个]*?)(?=个股异动解析|$)', text, re.S)
    bk = "板块异动原因：" + m_bk.group(1).strip() if m_bk else ""
    m_gg = re.search(r'个股异动解析[:：](.*)', text, re.S)
    rest = m_gg.group(1) if m_gg else text
    matches = list(NUM_RE.finditer(rest))
    segs = []
    if matches:
        head = rest[:matches[0].start()].strip()
        if head:
            segs.append((0, "个股异动解析：" + head))
        for i, m in enumerate(matches):
            end = matches[i + 1].start() if i + 1 < len(matches) else len(rest)
            segs.append((int(m.group(1)), rest[m.end():end].strip()))
    else:
        segs.append((0, rest.strip()))
    best = {}
    for n, t in segs:
        if n not in best or len(t) > len(best[n]):
            best[n] = t
    lines = []
    if bk:
        lines.append(bk)
    for n in sorted(best):
        t = re.sub(r'[ \t]+', ' ', best[n]).strip()
        if t:
            lines.append(f"{n}、{t}" if n else t)
    lines.append(src)
    return "\n".join(lines)

def gen_html(items, path):
    found_n = sum(1 for x in items if x.get("found"))
    cards = []
    for i, it in enumerate(items, 1):
        code, name = it["code"], it["name"]
        if it.get("found"):
            body = clean_article(it.get("content", ""))
            paras = "".join(f"<p>{html.escape(l)}</p>" for l in body.split("\n") if l.strip())
            src_html = f'<a href="{html.escape(it.get("url") or "", quote=True)}" target="_blank">查看原文 ↗</a>' if it.get("url") else ""
            tag = '<span class="tag ok">韭研公社·异动解析</span>'
            title = html.escape(it.get("title") or "")
        else:
            fb = FALLBACK.get(code, {})
            paras = (f'<p class="bk">{html.escape(fb.get("lianban","") + "　" + fb.get("reason",""))}</p>'
                     f"<p>{html.escape(fb.get('detail',''))}</p>"
                     f'<p class="note">※ {"因数据接口配额限制暂未查询" if it.get("pending") else "该股当日暂无韭研公社《股票异动解析》原文"}，以上为通达信涨停原因数据。</p>')
            src_html = ""
            tag = '<span class="tag miss">待补抓·通达信涨停原因</span>' if it.get("pending") else '<span class="tag miss">通达信涨停原因</span>'
            title = f"{DATE[4:6]}月{DATE[6:]}日{name}（{code}）涨停原因（通达信）"
        cards.append(f'''
<section class="card">
  <div class="head"><span class="idx">{i}</span>
    <h3>{html.escape(name)} <small>{code}</small></h3>
    {tag}</div>
  <div class="title">{title}</div>
  <div class="body">{paras}</div>
  <div class="foot">{src_html}</div>
</section>''')
    doc = f'''<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{DATE[4:6]}月{DATE[6:]}日涨停股·股票异动解析汇总</title>
<style>
:root{{--bg:#f5f6fa;--card:#fff;--ink:#222;--muted:#888;--line:#e3e5ec;--accent:#c0392b;--ok:#e8f6ee;--okink:#1e7a46;--miss:#fff4e5;--missink:#b26a00}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--ink);font:15px/1.75 "Microsoft YaHei","PingFang SC",sans-serif}}
.wrap{{max-width:920px;margin:0 auto;padding:28px 16px 60px}}
h1{{font-size:24px;margin:0 0 6px}}.sub{{color:var(--muted);font-size:13px;margin-bottom:22px}}
.stat{{display:flex;gap:12px;margin-bottom:24px;flex-wrap:wrap}}
.stat div{{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:10px 18px;font-size:13px}}
.stat b{{font-size:20px;color:var(--accent);margin-right:4px}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:12px;margin-bottom:18px;overflow:hidden}}
.head{{display:flex;align-items:center;gap:10px;padding:12px 18px;border-bottom:1px solid var(--line);background:#fafbfd}}
.idx{{width:26px;height:26px;border-radius:50%;background:var(--accent);color:#fff;display:flex;align-items:center;justify-content:center;font-size:13px;flex:none}}
.head h3{{margin:0;font-size:16px}}.head small{{color:var(--muted);font-weight:400}}
.tag{{margin-left:auto;font-size:12px;padding:3px 10px;border-radius:20px;white-space:nowrap}}
.tag.ok{{background:var(--ok);color:var(--okink)}}.tag.miss{{background:var(--miss);color:var(--missink)}}
.title{{padding:10px 18px 0;font-size:13px;color:var(--muted)}}
.body{{padding:8px 18px 14px}}
.body p{{margin:8px 0;white-space:pre-wrap}}
.body p.bk{{font-weight:600;color:#8a2b1d}}
.note{{color:var(--missink);font-size:13px}}
.foot{{padding:0 18px 14px;font-size:13px}}.foot a{{color:#2563c4;text-decoration:none}}
</style></head><body><div class="wrap">
<h1>{DATE[4:6]}月{DATE[6:]}日 涨停股·股票异动解析汇总</h1>
<div class="sub">数据来源：韭研公社APP（经通达信综合资讯检索） ｜ 兜底：通达信涨停原因 ｜ 每张卡片按涨停股名单顺序排列，含连板信息</div>
<div class="stat">
  <div><b>{len(items)}</b>涨停（A股）</div>
  <div><b>{found_n}</b>有韭研公社异动解析</div>
  <div><b>{len(items)-found_n}</b>仅通达信涨停原因</div>
</div>
{''.join(cards)}
</div></body></html>'''
    with open(path, "w", encoding="utf-8") as f:
        f.write(doc)

def gen_md(items, path):
    found_n = sum(1 for x in items if x.get("found"))
    out = [f"# {DATE[4:6]}月{DATE[6:]}日 涨停股·股票异动解析汇总\n",
           f"- 涨停（A股）：{len(items)} 只", f"- 有韭研公社异动解析：{found_n} 只",
           f"- 仅通达信涨停原因：{len(items)-found_n} 只\n"]
    for i, it in enumerate(items, 1):
        code, name = it["code"], it["name"]
        out.append(f"\n---\n\n## {i}. {name}（{code}）\n")
        if it.get("found"):
            out.append(f"**{it.get('title','')}**  ")
            if it.get("url"):
                out.append(f"[原文链接]({it['url']})\n")
            else:
                out.append("\n")
            out.append(clean_article(it.get("content", "")) + "\n")
        else:
            fb = FALLBACK.get(code, {})
            out.append(f"**{fb.get('lianban','')}｜涨停原因（通达信）**：{fb.get('reason','')}\n")
            out.append(fb.get("detail", "") + "\n")
            out.append("> ※ " + ("因数据接口配额限制暂未查询" if it.get("pending") else "该股当日暂无韭研公社《股票异动解析》原文") + "。\n")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(out))

if __name__ == "__main__":
    items = load()
    merged = []
    for it in items:
        d = dict(it)
        if d.get("found"):
            d["content_clean"] = clean_article(d.get("content", ""))
        else:
            d["fallback"] = FALLBACK.get(d["code"], {})
        merged.append(d)
    with open(os.path.join(DATA, f"yidong_{DATE}_merged.json"), "w", encoding="utf-8") as f:
        json.dump(merged, f, ensure_ascii=False, indent=1)
    gen_html(items, os.path.join(REPORTS, f"股票异动解析_{DATE}.html"))
    gen_md(items, os.path.join(REPORTS, f"股票异动解析_{DATE}.md"))
    print("done. total:", len(items), "found:", sum(1 for x in items if x.get("found")))
