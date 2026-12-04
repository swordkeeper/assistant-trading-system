---
name: 获取大红球数据
description: "同花顺 Level2 大单（大红球）原始数据的获取能力，含两个互不混用的功能：①定点功能——收盘后定时或手动把当天全市场 A 股大单原始数据全量抓取，原样按日期归档到项目 data/大单数据/<日期>/；②临时功能——盘中按调用方需求抓取指定股票，数据只放进程内存、不落盘，供调用方直接取用。触发词：获取大红球数据、大单数据、抓大单、定点抓取、盘中取大单、全市场大单归档。"
agent_created: true
version: 1.0.0
---

# 获取大红球数据

两个功能彼此独立，**不要混用、不要把临时数据写成文件**。

## 铁律

1. **定点功能**：抓**当天全市场 A 股所有股票**，存的是接口**原始响应文本，不做任何加工/筛选/汇总**；一票一文件，文件名 = 6 位代码；按日期分目录。
2. **临时功能**：只在**盘中**按调用方给的代码抓，**结果只放进程内存**（`bigorder.py` 的 `_mem`，TTL 45 秒），**绝不写磁盘**，直接把 dict 返回给调用方。
3. 限速纪律（压测结论）：并发 2~4、总速率约 2 次/秒、单股内存缓存 30~60 秒、失败指数退避。**不要并发拉满、不要多股票逗号/分号拼接**（接口会拒）。
4. 定点功能当天**只跑一次**：`_meta.json` 里 `complete=true` 就直接跳过。用户手动跑过，当天自动任务不再重复跑。
5. 接口只返回**当天**数据。用探针票 `000001` 的 `pricechange[0]["1"]` 前 8 位校验日期，非交易日/数据未就绪直接跳过，不写空目录数据。

## 路径

| 用途 | 路径 |
|---|---|
| 项目根 | `E:\assistant-trading-system` |
| 核心脚本 | `E:\assistant-trading-system\skills\获取大红球数据\scripts\bigorder.py` |
| 归档目录 | `E:\assistant-trading-system\data\大单数据\<YYYY-MM-DD>\` |
| 股票池 | `E:\assistant-trading-system\apps\fenshi\data\stocks.json`（只读；原始 5933 只，过滤退市/PT 后实际抓取约 5773 只） |
| 数据源 | `https://vaserviece.10jqka.com.cn/Level2/index.php?op=mainMonitorDetail&stockcode=<6位代码>` |

## 功能一：定点功能（收盘后 / 手动）

```bash
python "E:\assistant-trading-system\skills\获取大红球数据\scripts\bigorder.py" scheduled
```

- 默认抓今天全部 A 股；`--date YYYY-MM-DD` 指定日期（接口只给当天，历史日期会跳过）。
- 手动双击 `运行定点抓取.bat` 等价。
- `--limit N` 冒烟测试（只抓前 N 只，不标记完成，不阻塞正式跑）；`--dry-run` 只抓不写；`--force` 强制重抓。
- 定时任务：每天 15:30 自动触发同一命令，命中 `complete=true` 即跳过。

## 功能二：临时功能（盘中按需，只内存）

命令行（输出 JSON 到 stdout，不落盘）：

```bash
python "E:\assistant-trading-system\skills\获取大红球数据\scripts\bigorder.py" temp 600722 002771
```

被其它模块调用（推荐，数据留在调用方进程内存）：

```python
import importlib.util
spec = importlib.util.spec_from_file_location(
    "bigorder", r"E:\assistant-trading-system\skills\获取大红球数据\scripts\bigorder.py")
bo = importlib.util.module_from_spec(spec); spec.loader.exec_module(bo)

data = bo.fetch_temp(["600722", "002771"])   # dict: code -> 原始解析结果，不写文件
raw  = data["600722"]["list"]                # 大单逐笔
pct  = data["600722"]["pricechange"]         # 逐分钟涨跌幅
```

`fetch_temp(codes, ttl=45, force=False)` 自带 TTL 内存缓存；同一只票 45 秒内重复取不会重复请求。

## 状态查询

```bash
python "...\bigorder.py" status --date 2026-12-04
python "...\bigorder.py" stocks
```

## 参考

- `references/数据源与字段.md` —— 接口、字段释义、限流结论
- `references/存储约定.md` —— 目录与文件命名约定
- `data/大单数据/README.md` —— 归档目录说明
