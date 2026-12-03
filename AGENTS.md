# AGENTS.md · 给接手的 AI 读的第一份文件

你是接手「辅助交易系统」的 AI。用户可能是新开一个 WorkBuddy 任务、换个电脑、或隔了很久回来。
**读完这份文件（约 3 分钟）你应该已经知道：项目在哪、怎么跑、改哪里、什么不能碰、怎么算做完。**

---

## 0. 铁律（先看这五条）

1. **项目根就是 `E:\辅助交易系统`**。不要再用 `C:\Users\...\workbuddy\工具制作\...` 那个旧目录，它只是备份。
2. **不要凭记忆改代码**：先读 `PROJECT_STATE.md` → `docs/02_系统架构.md` → 最近一篇 `docs/sessions/*_复盘.md`。
3. **改 `template.html` 必须重启服务**才生效（模板只在进程启动时读一次）。
4. **不要动这些**：`apps/fenshi/cache/`（历史行情缓存，删了要重新联网抓）、`archive/`（历史归档）、`docs/sessions/raw/`（原始对话，只追加不修改）。
5. **没验证不算完成**：改完必须跑 `python scripts/health_check.py`，涉及页面的改动还要用 headless Chrome 真点一遍（见 `docs/06_开发规范.md` 的验证清单）。

---

## 1. 一分钟对齐当前状态

```bat
cd /d E:\辅助交易系统
type PROJECT_STATE.md          :: 版本、端口、正在做什么、待办
git log --oneline -8           :: 最近改了什么
git status                     :: 有没有未提交的改动
```

需要更完整的交接简报：

```bat
python scripts\agent_brief.py
```

它会打印：版本、git 状态、服务是否在跑、缓存条数、最近 5 条提交、最近一篇 session 日志、未完成待办。

---

## 2. 项目是什么

一套**本机跑的 A 股复盘工具集**，三个模块互补：

| 模块 | 位置 | 干什么 | 端口 |
|---|---|---|---|
| 大盘盘面 | `apps/market/` | 6 指数分时 + 涨跌家数 + 两市成交额 + 涨跌停/炸板 + 趋势序列 | **8771** |
| 个股分时 | `apps/fenshi/` | 左侧自选股，右侧 1 分钟分时，可叠加多只比强弱、切纵轴、盘中 30 秒刷新 | **8773** |
| 盘后复盘 | `apps/zt_analysis/` | 近 30 交易日涨停池三源交叉验证 → 涨停全景表 / 概念周期曲线 / 异动解析报告 | 无（离线脚本） |

- 技术栈：Python 标准库 `http.server` + 单个 HTML（原生 JS + 手写 SVG），**无构建、无 npm、无 CDN 依赖**。
- 数据源：东方财富 → 腾讯财经 → 通达信本地客户端（`E:\tdx`，TQ 端口 17709），三档自动降级。
- 加新工具就放 `apps/<名字>/`，按同样规范接入（README + 端口 + 启动 bat + 文档登记）。

---

## 3. 跑起来

```bat
:: 分时复盘（8773，默认开浏览器）
E:\辅助交易系统\scripts\start.bat

:: 大盘盘面（8771）
E:\辅助交易系统\scripts\start_market.bat

:: 只启服务、指定股票
E:\辅助交易系统\scripts\start.bat --no-open --code 002685

:: 停止（两个端口一起停）/ 状态 / 自检
E:\辅助交易系统\scripts\stop.bat
E:\辅助交易系统\scripts\status.bat
python scripts\health_check.py

:: 盘后复盘（离线，不出服务）
cd /d E:\辅助交易系统\apps\zt_analysis
python analyze.py && python gen_html.py && python gen_cycle.py
```

页面：分时 <http://127.0.0.1:8773/?code=002685&source=auto> ｜ 盘面 <http://127.0.0.1:8771/>

---

## 4. 代码地图（改东西先看这里）

| 文件 | 职责 | 改动影响面 |
|---|---|---|
| `apps/fenshi/server.py` | HTTP 服务、路由、两级缓存、CLI、盘中采样线程 | 大，改完必须回归 |
| `apps/fenshi/template.html` | **整个前端**（CSS + 原生 JS + SVG 绘制 + 交互） | 大，单文件 2000+ 行 |
| `apps/fenshi/em_source.py` | 东方财富源：当日分时、历史 1m、搜索、交易日 | 中 |
| `apps/fenshi/tx_source.py` | 腾讯备用源：分钟、批量快照 | 中 |
| `apps/fenshi/tdxquant_source.py` | 通达信 TQ 本地源（tqcenter / HTTP 17709） | 中 |
| `apps/fenshi/live_collect.py` | 盘中逐分钟采样落盘（补当日分时） | 小 |
| `apps/fenshi/tdx_fenshi.py` | 命令行出图 / 取数 | 小 |
| `apps/market/market_server.py` | 盘面服务：全部取数 + 计算 + `/api/overview`（单文件 1150 行） | 大，改完必须回归 |
| `apps/market/index.html` | 盘面整页前端（纯黑深色、手写 SVG） | 大 |
| `apps/market/bootstrap.js` | 首屏数据快照，**离线双击也能出图**（服务运行时会自动重写） | 小 |
| `apps/market/auction.py` | 开盘竞价逐秒采样（复用 `market_server.http_json`，必须同目录） | 小 |
| `apps/zt_analysis/analyze.py` | 涨停三源交叉验证 → `data/merged.json` | 中 |
| `apps/zt_analysis/gen_html.py` / `gen_cycle.py` | 涨停全景表 / 概念周期曲线（输出到 `reports/`） | 中 |
| `apps/zt_analysis/gen_yidong_report.py` | 异动解析合并排版（`python gen_yidong_report.py 20261111`） | 小 |
| `apps/zt_analysis/ths_fetch.py` / `tdx_fetch.py` | 数据采集（**pytdx 本机已不可用**，见模块 README） | 小 |

前端关键函数（在 `template.html` 里搜这些名字）：

- `applyData(D)` —— 唯一渲染入口（标题、走势、量能、叠加、地址栏）
- `load(code, date, silent)` / `goLoad()` —— 取数与局部刷新，带 `LOAD_SEQ` 竞态守卫
- `calcScale(D, mode)` / `SCALE_MODES` —— 纵轴三档口径
- `drawOverlays()` / `addOverlay()` / `refreshOverlays()` —— 叠加对比
- `paintMeta()` / `paintChips()` —— 页头统计与角标

接口：

| 路由 | 作用 |
|---|---|
| `GET /` | 渲染整页（**数据由服务端注入模板**，不是前端再 fetch） |
| `GET /api/fenshi?code=&date=&source=auto\|em\|tdx` | 单只分时 JSON |
| `GET /api/quotes?codes=` | 自选股批量报价 |
| `GET /api/search?q=` | 名称 / 拼音 / 代码搜索 |
| `GET /api/days?code=` | 可选交易日列表 |

---

## 5. 常见任务怎么做

| 用户说 | 你要做 |
|---|---|
| 「加个功能 / 改个样式」 | 先在 `docs/01_需求规格.md` 补需求 → 改 `template.html`（前端）或 `server.py`（数据）→ 重启 → 验证 → 更新 `PROJECT_STATE.md` 和 session 日志 |
| 「数据不对 / 报错」 | 先 `python scripts\health_check.py` 看是哪一档数据源挂了；东财常见坑见 `docs/03_数据源与取数链路.md` 的「已知故障」 |
| 「页面打不开」 | 8773 / 8771 是否监听 → 是否本机代理把 127.0.0.1 也代理了（用 `--noproxy` 测） |
| 「发个版」 | 改 `VERSION` + `CHANGELOG.md` → `git commit` → `git tag vX.Y.Z` |
| 「继续上次没做完的」 | 读 `PROJECT_STATE.md` 的「进行中 / 下一步」+ 最近 session 日志 |
| 「迁到别的机器」 | 装 Python 3.10+、git clone 或整目录拷贝，跑 `scripts/health_check.py`；通达信源需要本机客户端 |

---

## 6. 绝对不要做

- ❌ 把 `localStorage` 的键名改掉（`dm_autoref` / `dm_scale` / `dm_days` / 自选股数据），用户的选股和偏好都在里面。
- ❌ 在 `template.html` 里引入 CDN / 外链字体 / 打包工具 —— 这个工具要能在断网、内嵌 WebView 里跑。
- ❌ 用 `pyqt`/`playwright`/`npm` 重写前端。手写 SVG 是刻意选择（见 `docs/adr/ADR-0001`）。
- ❌ 把 `cache/`、`cache_store.json`、`zt_analysis/data/`、`logs/`、`*.png` 调试图提交进 git（`.gitignore` 已处理，别 `-f` 强加）。
- ❌ 在任何脚本里写死 `C:\...` 或 `E:\...` 绝对路径 —— 一律 `BASE = os.path.dirname(os.path.abspath(__file__))` 派生。
- ❌ 改东财/腾讯请求时去掉「三通道重试 + IPv4 强制」（本机网络环境特殊，见 ADR 与数据源文档）。
- ❌ 在盘中把缓存 TTL 从 10 秒改大 —— 价格会假。

---

## 7. 完成定义（DoD）

一个改动才算做完，必须同时满足：

1. 代码改完，服务重启后页面正常；
2. `python scripts\health_check.py` 全绿；
3. 涉及交互的，headless Chrome 里真操作过（不是只看代码）；
4. `docs/01_需求规格.md` / `PROJECT_STATE.md` 已同步；
5. `docs/sessions/<日期>_<主题>_复盘.md` 记了这次改了什么、踩了什么坑；
6. 有意义的节点已 `git commit`（+ tag）。

---

## 8. 文档索引（按需要读）

- 想懂**为什么这么设计** → `docs/02_系统架构.md` + `docs/adr/`
- 想看**功能边界和交互细节** → `docs/04_功能手册.md`
- 想**排障** → `docs/05_运维手册.md`
- 想**接手/换人** → `docs/07_交接指南.md`
- 想看**历史怎么一步步长出来的** → `docs/sessions/`（先读 `_复盘.md`，需要细节再翻 `_对话记录.md`）
