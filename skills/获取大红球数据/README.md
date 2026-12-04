# 获取大红球数据

项目 `E:\assistant-trading-system` 内的数据采集 Skill。名称固定为「获取大红球数据」。

## 两个功能

| 功能 | 运行时机 | 抓什么 | 数据去向 |
|---|---|---|---|
| 定点功能 `scheduled` | 收盘后定时（每天 15:30）或手动点击 | 当天**全市场 A 股所有股票** | **原始响应文本**按日期落盘到 `data/大单数据/<日期>/<代码>.json` |
| 临时功能 `temp` | 盘中按需 | 调用方指定的一只或几只 | **只放进程内存**，不写任何文件，直接返回给调用方 |

## 快速使用

```bash
REM 手动触发定点全量抓取（收盘后）
"E:\assistant-trading-system\skills\获取大红球数据\运行定点抓取.bat"

REM 或者命令行
python "E:\assistant-trading-system\skills\获取大红球数据\scripts\bigorder.py" scheduled

REM 盘中临时取数（只内存）
python "E:\assistant-trading-system\skills\获取大红球数据\scripts\bigorder.py" temp 600722 002771

REM 查看归档状态
python "E:\assistant-trading-system\skills\获取大红球数据\scripts\bigorder.py" status
```

## 去重逻辑

定点功能每次先看当天目录的 `_meta.json`：

- `complete=true` → 直接跳过（用户手动跑过，当天自动任务不再重复跑）
- 否则正常抓取，跑完写回 `complete=true`
- 需要重抓用 `--force`

## 限速

默认 3 并发、2 次/秒，失败指数退避 2 次。这是压测后确认的安全档位，不要随意调高。
股票池过滤退市/PT 后约 5773 只，一次全量约 45~50 分钟。

## 目录结构

```
E:\assistant-trading-system\
├─ data\大单数据\
│  ├─ README.md
│  └─ 2026-12-04\           ← 按日期分
│     ├─ _meta.json         ← 本次抓取元信息 / 完成标记
│     ├─ 000001.json        ← 原始响应，一票一文件
│     ├─ 600722.json
│     └─ ...
└─ skills\获取大红球数据\
   ├─ SKILL.md
   ├─ README.md
   ├─ 运行定点抓取.bat
   ├─ scripts\bigorder.py
   └─ references\
```
