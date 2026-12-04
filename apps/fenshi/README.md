# apps/fenshi · 分时复盘

本目录是这个应用的**全部代码**，可直接独立运行：

```bat
cd /d E:\assistant-trading-system\apps\fenshi
python server.py --port 8773 --code 002685
```

推荐从项目根统一启动（带日志）：`E:\assistant-trading-system\scripts\start.bat`。

## 文件

| 文件 | 作用 |
|---|---|
| `server.py` | HTTP 服务、路由、两级缓存、取数编排、盘中采样线程 |
| `template.html` | 全部前端（原生 JS + 手写 SVG），单文件 |
| `em_source.py` | 东方财富源 |
| `tx_source.py` | 腾讯财经源（东财挂时兜底） |
| `tdxquant_source.py` | 通达信本地源（TQ / HTTP 17709） |
| `live_collect.py` | 盘中逐分钟采样落盘 |
| `tdx_fenshi.py` | 命令行取数/出图 |
| `cache/` | 分时磁盘缓存（不入 git，**不要删**） |
| `CHANGELOG.md` | 应用层版本记录（v1.0 → v2.0.0） |

## 文档

项目级文档在 `E:\assistant-trading-system\docs\`，先看 `02_系统架构.md` 与 `03_数据源与取数链路.md`。
接手/协作约定见根目录 `AGENTS.md`。
