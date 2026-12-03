# apps/zt_analysis · 盘后涨停 / 异动复盘

把「近 30 个交易日谁涨停了、为什么涨停、概念怎么轮动」整理成三份可交付报告。**纯离线脚本，不起服务**。

- **原位置**：`C:\Users\Administrator\workbuddy\工具制作\zt_analysis`（2026-12-03 迁入）
- **输出目录**：`reports/`
- **数据目录**：`data/`（大文件，不进 git）

---

## 一条链路三个产物

```bat
cd /d E:\辅助交易系统\apps\zt_analysis

python analyze.py            :: ① 三路数据交叉验证 -> data/merged.json
python gen_html.py           :: ② reports/涨停全景表.html（概念拆分 + 点击筛选）
python gen_cycle.py          :: ③ reports/股票周期曲线.html（概念标签池 + 涨停时间线）
python gen_yidong_report.py 20261111   :: ④ reports/股票异动解析_<日期>.html / .md
```

实测产出（2026-12-03 在 E 盘首跑）：**926 只股票 / 1613 次涨停事件 / 2653 个独立概念**，双源一致率 89.9%（1450/1613）。

---

## 脚本职责

| 脚本 | 作用 | 输入 | 输出 |
|---|---|---|---|
| `ths_fetch.py` | 同花顺采集：近 30 交易日每日涨停池（含涨停原因）+ 每只涨停股 30 日日线 | 同花顺公开接口 | `data/ths_days.json`、`ths_pool.json`、`ths_bars.json` |
| `tdx_fetch.py` | 通达信采集：全市场股票列表 + 近 50 日K + 概念板块成分 | pytdx 连行情服务器 | `data/tdx_bars_*.jsonl`、`tdx_days.json`、`tdx_gn.json` |
| `analyze.py` | **三路交叉验证**：THS 涨停池 ∩ THS 日线自算涨停 ∩ 通达信涨停名单；剔除 ST / 退市 / 新股 | 上面两份 + `data/tdx_pool/` | `data/merged.json` |
| `gen_html.py` | 涨停全景表：概念拆分 + 点击筛选 | `merged.json` | `reports/涨停全景表.html` |
| `gen_cycle.py` | 周期曲线：概念标签池 + 按时间倒序的涨停列表 | `merged.json` + `ths_bars.json` | `reports/股票周期曲线.html` |
| `gen_yidong_report.py` | 涨停股「异动解析」汇总（韭研公社原文 + 通达信原因兜底） | `data/zt_list_<日期>.json` + `data/yidong_<日期>_batch*.json` | `reports/股票异动解析_<日期>.html / .md` |

**尖叫提醒**：`analyze.py` 里的「仅自算有、池里没有」的 13 条会被剔除并列出来，这是刻意设计（价格不满足涨停条件的假信号），不要「修」成全部保留。

---

## 数据目录约定（v2.1.0 起改为相对路径）

所有脚本顶部统一：

```python
BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(BASE, "data")
REPORTS = os.path.join(BASE, "reports")
```

**不要再写死绝对路径**——迁机器会直接崩。

- `data/`：采集与中间数据（~14MB，`.gitignore` 已排除，可重采）
- `reports/`：生成的 HTML / MD（`.html` 不入库，`.md` 入库留作历史样本）

---

## 已知限制

| 问题 | 说明 |
|---|---|
| `pytdx` 在本机已不可用 | 协议与新行情服务器不匹配（价格/成交量为负）。`tdx_fetch.py` 跑不通属已知，不影响 `analyze.py`——它读的是历史落盘的 `data/tdx_pool/` |
| 异动解析数据靠人工/半自动采集 | `data/zt_list_<日期>.json` + `yidong_*_batch*.json` 是韭研公社原文的结构化结果，`gen_yidong_report.py` 只负责合并排版 |
| 依赖 `requests` | 除标准库外唯一第三方依赖 |

## 重启后的追数流程

```bat
:: 1) 有网时先抓同花顺（近 30 日涨停池 + 日线）
python ths_fetch.py

:: 2) 通达信名单若 pytdx 不可用，跳过；沿用已有 data/tdx_pool/
:: 3) 重新跑合并与出图
python analyze.py && python gen_html.py && python gen_cycle.py
```
