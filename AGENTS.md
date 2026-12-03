# AGENTS.md · 给接手的 AI 读的第一份文件

你是接手「辅助交易系统」的 AI。用户可能是新开一个 WorkBuddy 任务、换个电脑、或隔了很久回来。
**读完这份文件（约 3 分钟）你应该已经知道：项目在哪、怎么跑、改哪里、什么不能碰、怎么算做完。**

---

## 0. 铁律（先看这八条）

1. **项目根就是 `E:\辅助交易系统`**。不要再用 `C:\Users\...\workbuddy\工具制作\...` 那个旧目录，它只是备份。
2. **项目范围只限「个股分时 + 叠加对比」**：唯一应用是 `apps/fenshi/`。禁止擅自新增大盘盘面、涨停复盘、竞价采集、其他交易工具或门户；用户明确要求时才可讨论扩展。
3. **不要凭记忆改代码**：先读 `PROJECT_STATE.md` → `docs/02_系统架构.md` → 最近一篇 `docs/sessions/*_复盘.md`。
4. **改 `template.html` 必须重启服务**才生效（模板只在进程启动时读一次）。
5. **不要动这些**：`apps/fenshi/cache/`（历史行情缓存，删了要重新联网抓）、`archive/`（历史归档）、`docs/sessions/raw/`（原始对话，只追加不修改）。
6. **没验证不算完成**：改完必须跑 `python scripts/health_check.py`，涉及页面的改动还要用 headless Chrome 真点一遍（见 `docs/06_开发规范.md` 的验证清单）。
7. **后台服务只开一个**：8773 永远只保留 **1 个**进程。每次改动的固定顺序是 **停掉旧服务 → 改文件 → 启动同一个服务 → 打开页面**；不要叠加启动多个后台服务/任务，也不要换端口。模板只在启动时读一次，所以必须重启，但重启的是「同一个」服务，不是另开一个。
8. **用户每句话都要先记录**：需求、修改意见、bug、**纯提问（只答不改）** 一律先在 `docs/sessions/需求与修改流水.md` 追加一条（用户原话要点 + 我的方案/回答 + 执行结果），再动手或回答；具体改动另写 `docs/sessions/<日期>_<主题>_复盘.md`。所有记录与改动**只发生在 `E:\辅助交易系统` 内**，不要写到 WorkBuddy 推荐的本地工作目录。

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

一个**本机跑的 A 股分时复盘工具**：左侧自选股，右侧 1 分钟分时图，可叠加多只股票比强弱、可切纵轴口径、盘中 30 秒自动刷新。

- 技术栈：Python 标准库 `http.server` + 单个 HTML 模板（原生 JS + 手写 SVG），**无构建、无 npm、无 CDN 依赖**。
- 端口：`127.0.0.1:8773`（唯一服务）。
- 数据源：东方财富 → 腾讯财经 → 通达信本地客户端（`E:\tdx`，TQ 端口 17709），三档自动降级。
- 只有一个应用：`apps/fenshi/`。**不要新增其他应用或模块**；本项目的验收边界就是个股分时、自选股切换、叠加对比、坐标切换与必要的数据源兜底。

---

## 3. 跑起来

```bat
:: 启动（默认开浏览器）
E:\辅助交易系统\scripts\start.bat

:: 只启服务、指定股票
E:\辅助交易系统\scripts\start.bat --no-open --code 002685

:: 停止 / 状态 / 自检
E:\辅助交易系统\scripts\stop.bat
E:\辅助交易系统\scripts\status.bat
python scripts\health_check.py
```

页面：<http://127.0.0.1:8773/?code=002685&source=auto>

**改动后的固定流程**：`scripts\stop.bat`（或按 PID 停）→ 改文件 → 用同一条命令启 1 个 8773 → 打开页面 → 自检。别在旧服务还活着时再启一个。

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
| **用户说任何话**（需求 / 修改 / bug / 纯疑问） | **先在 `docs/sessions/需求与修改流水.md` 追加一条记录**，再执行或回答；一行代码没动也要记 |
| 「加个功能 / 改个样式」 | 先在 `docs/01_需求规格.md` 补需求 → 改 `template.html`（前端）或 `server.py`（数据）→ 停旧服务 → 启同一个 → 打开页面 → 验证 → 更新 `PROJECT_STATE.md` 和 session 日志 |
| 「数据不对 / 报错」 | 先 `python scripts\health_check.py` 看是哪一档数据源挂了；东财常见坑见 `docs/03_数据源与取数链路.md` 的「已知故障」 |
| 「页面打不开」 | 8773 是否只有 1 个进程在监听 → 是否本机代理把 127.0.0.1 也代理了（用 `--noproxy` 测） |
| 「发个版」 | 改 `VERSION` + `CHANGELOG.md` → `git commit` → `git tag vX.Y.Z` |
| 「继续上次没做完的」 | 读 `PROJECT_STATE.md` 的「进行中 / 下一步」+ 最近 session 日志 + 流水账最后几条 |
| 「迁到别的机器」 | 装 Python 3.10+、git clone 或整目录拷贝，跑 `scripts/health_check.py`；通达信源需要本机客户端 |

---

## 6. 绝对不要做

- ❌ 把 `localStorage` 的键名改掉（`dm_autoref` / `dm_scale` / `dm_days` / 自选股数据），用户的选股和偏好都在里面。
- ❌ 在 `template.html` 里引入 CDN / 外链字体 / 打包工具 —— 这个工具要能在断网、内嵌 WebView 里跑。
- ❌ 用 `pyqt`/`playwright`/`npm` 重写前端。手写 SVG 是刻意选择（见 `docs/adr/ADR-0001`）。
- ❌ 把 `cache/`、`logs/`、`*.png` 调试图提交进 git（`.gitignore` 已处理，别 `-f` 强加）。
- ❌ 改东财/腾讯请求时去掉「三通道重试 + IPv4 强制」（本机网络环境特殊，见 ADR 与数据源文档）。
- ❌ 在盘中把缓存 TTL 从 10 秒改大 —— 价格会假。
- ❌ 擅自把其他项目、工具、页面或数据模块塞进本仓库；尤其不要再加入大盘盘面、涨停复盘、竞价采集或统一门户。
- ❌ **同时留着多个 8773 服务**，或改动后不关旧的又启新的。
- ❌ **把项目文件 / 需求记录写到 `E:\辅助交易系统` 之外**（包括 WorkBuddy 推荐的本地工作目录）。

---

## 7. 完成定义（DoD）

一个改动才算做完，必须同时满足：

1. 代码改完，服务重启后页面正常；
2. `python scripts\health_check.py` 全绿；
3. 涉及交互的，headless Chrome 里真操作过（不是只看代码）；
4. `docs/01_需求规格.md` / `PROJECT_STATE.md` 已同步；
5. `docs/sessions/<日期>_<主题>_复盘.md` 记了这次改了什么、踩了什么坑；
6. 有意义的节点已 `git commit`（+ tag）。
7. **`docs/sessions/需求与修改流水.md` 已记这一条**（含用户原话要点与方案），且 8773 只有 1 个服务并已打开页面。

---

## 8. 文档索引（按需要读）

- 想懂**为什么这么设计** → `docs/02_系统架构.md` + `docs/adr/`
- 想看**功能边界和交互细节** → `docs/04_功能手册.md`
- 想**排障** → `docs/05_运维手册.md`
- 想**接手/换人** → `docs/07_交接指南.md`
- 想看**每一步是怎么进化来的（需求 / 疑问 / bug 逐条）** → `docs/sessions/需求与修改流水.md`
- 想看**历史怎么一步步长出来的** → `docs/sessions/`（先读 `_复盘.md`，需要细节再翻 `_对话记录.md`）
