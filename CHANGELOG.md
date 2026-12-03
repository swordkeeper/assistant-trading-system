# 版本记录（项目级）

格式：版本号 · 日期 · 一句话主题。细节见对应 `docs/sessions/*_复盘.md` 与应用内 `apps/fenshi/CHANGELOG.md`。

版本规则（SemVer 简化版）：

- **主版本 x.0.0**：架构/目录/接口有破坏性变化，或重大阶段交付（如本次迁入 E 盘）
- **次版本 0.x.0**：新增功能
- **修订 0.0.x**：修 bug、调文案、改样式

---

## v2.1.0 — 2026-12-03 · 接入大盘盘面与涨停复盘两个模块

从 C 盘旧工作目录补迁三个模块，项目从「单一分时工具」变成「盘面 + 个股 + 盘后复盘」三件套。

**新增应用**

| 模块 | 位置 | 能力 | 入口 |
|---|---|---|---|
| 大盘盘面 | `apps/market/` | 6 指数分时、全市场涨跌家数、两市成交额、涨跌停/一字/炸板、三条趋势序列 | `scripts\start_market.bat` → 8771 |
| 盘后复盘 | `apps/zt_analysis/` | 涨停池三源交叉验证、涨停全景表、概念周期曲线、异动解析报告 | `python analyze.py` 链路 |
| 竞价采样 | `apps/market/auction.py` | 09:15–09:25 逐秒采虚拟匹配价/量（东财 trends2 采不到） | `python auction.py 002685` |

**关键改造**

- `zt_analysis` 六个脚本原本全部硬编码 `C:/Users/.../zt_analysis` 绝对路径，迁机器必崩 → 统一改为 `BASE = os.path.dirname(os.path.abspath(__file__))` + `data/` / `reports/` 相对目录。
- 数据与产物分层：中间数据进 `data/`（14MB，不入 git），报告进 `reports/`（`*.md` 入库留样本，`*.html` 不入库）。
- `scripts\stop.bat` / `status.bat` 改为同时管理 8771 与 8773 两个端口。

**明确不迁**

- `stock_fenshi`（288K）：`fenshi.py/html` 已被 `apps/fenshi` 完全取代，仅 `auction.py` 有独立价值，已单独取出。
- 其余非交易工具（`pdf_scanify` / `stamp_maker` / `ink_extract` / `tools_suite` / `whiteboard_app` / `skill_installers`）与交易系统无关，留在原位。
- `tdx_abnormal` 的通达信 DLL 函数源码与异动公式笔记 → 作为参考资料放 `docs/reference/tdx_abnormal/`。

**验证**：8771 页面 200 / 85KB，`/api/overview` 200（6 指数、总成交额 18182.76 亿、休市态正确）；`zt_analysis` 全链路跑通，产出 926 只股票 / 1613 次涨停 / 2653 概念，双源一致率 89.9%。

---

## v2.0.0 — 2026-12-03 · 迁入 E 盘 + 建立工程体系

**这是架构里程碑，功能与 v1.4 等价**（页面多显示 v2.0.0）。

- 项目整体迁到 `E:\辅助交易系统`，原 `C:\Users\...\工具制作\tdx_quant` 降级为只读备份。
- 目录重构：`apps/` 放应用、`docs/` 放文档、`scripts/` 放运维、`archive/` 放历史归档、`logs/` 放运行日志。
- 建立三层文档：人读（README + docs）、AI 读（AGENTS.md + PROJECT_STATE.md + 项目级记忆）、历史（docs/sessions）。
- 新增 7 个脚本：`start / stop / status / health_check / backup / agent_brief / session_log`。
- 启用 git 版本控制，首次提交即 v2.0.0，此后所有改动可追溯、可回滚。
- 本 session 全程对话与执行记录归档到 `docs/sessions/`（对话 76 轮 + 工具执行 1043 次）。
- 页面版本号改为跟随项目版本。

**验证**：E 盘启动后 `/` 200 / 114KB，`/api/fenshi` 200（241 点，昨收 7.43），迁移缓存命中，`health_check.py` 全绿。

---

## 历史版本（v1.x，应用层，已在 `apps/fenshi/CHANGELOG.md` 保留原文）

| 版本 | 日期 | 主题 |
|---|---|---|
| v1.0 | 2026-12-02 | 里程碑：分时复盘可用（主图 / 自选股 / 秒开 / 搜索 / 自动刷新 / 历史复盘），并打独立可运行归档 |
| v1.1 | 2026-12-02 | 叠加对比（拖拽、按涨跌幅对齐、6 只、颜色唯一、浮窗同分钟涨幅） |
| v1.1.1 | 2026-12-02 | 修「拖不进来」（`effectAllowed` 与 `dropEffect` 冲突；监听移到 document；加 `+` 按钮） |
| v1.2 | 2026-12-02 | 纵轴坐标切换（`;` 键，自适应铺满 / 涨跌停为界） |
| v1.3 | 2026-12-03 | 数据源兜底（腾讯备用源）与盘前回落 |
| v1.4 | 2026-12-03 | 纵轴改三档：铺满 / ±10% / ±20% |

> v1.0 可独立运行包：`archive/分时复盘_v1.0_20261202.zip`（解压即用，自带缓存）
