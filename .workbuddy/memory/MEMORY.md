# 辅助交易系统 · 项目记忆

> 这份文件会随工作区自动注入到会话里，只放「必须记住的」。
> 完整说明看 `AGENTS.md`；当前状态看 `PROJECT_STATE.md`。

## 项目根

**`E:\辅助交易系统`** —— 用户 2026-12-03 明确要求：以后所有操作都在这里，不再用 WorkBuddy 推荐的本地工作目录（`C:\Users\...\workbuddy\工具制作\...`）。旧目录只作备份。

## 怎么跑

```bat
E:\辅助交易系统\scripts\start.bat          :: 个股分时 8773，开浏览器
E:\辅助交易系统\scripts\start_market.bat   :: 大盘盘面 8771
E:\辅助交易系统\scripts\stop.bat           :: 两个端口一起停
python E:\辅助交易系统\scripts\health_check.py
python E:\辅助交易系统\scripts\agent_brief.py   :: 交接简报
```

## 三个模块

| 模块 | 位置 | 入口 | 说明 |
|---|---|---|---|
| 大盘盘面 | `apps\market\` | 8771 | 6 指数分时 + 涨跌家数 + 成交额 + 涨跌停/炸板 + 趋势序列（原 `daily_market`） |
| 个股分时 | `apps\fenshi\` | 8773 | 自选股 + 1 分钟分时 + 叠加 + 三档纵轴（原 `tdx_quant`） |
| 盘后复盘 | `apps\zt_analysis\` | 无端口 | 涨停三源验证 → 全景表 / 周期曲线 / 异动解析（原 `zt_analysis`） |

`apps\market\auction.py` = 开盘竞价逐秒采样（东财 trends2 从 09:30 起，拿不到竞价）。
`docs\reference\tdx_abnormal\` = 通达信 DLL 源码 + 异动公式笔记（参考资料，不是应用）。

## 必须记住的坑

- **改 `template.html` 要重启服务**（模板只在启动时读一次）。
- **本机有全局代理** `127.0.0.1:54327`，会代理本机请求：脚本一律 `ProxyHandler({})` / `curl --noproxy "*"`；页面数据由服务端注入而不是前端 fetch（ADR-0003）。
- **东财早间常整段断连**，已自动降级腾讯，页脚会显示真实来源，这是预期行为不是 bug。
- **东财 `push2his` 必须强制 IPv4**（代码里已锁 `allowed_gai_family=AF_INET`，curl 加 `-4`），否则表现为 `curl empty`。
- **通达信当日分钟线基本没有**（普通 L2 只能盘后下载），历史日完整；`pytdx` 在本机不可用。
- **`apps/fenshi/cache/` 不要删**：断网兜底 + 交易日列表最后来源。
- **`localStorage` 键名不能改**（`dm_scale` / `dm_autoref` / `dm_days` / 自选股），改了用户偏好丢失。
- **盘前（09:15–09:30）数据源只回 1 个竞价点**：`phase_of()` 此时返回 `am`，**历史交易日缓存不能被 10 秒 TTL 判过期**（`fs_get` 已对非当日无条件复用）；`latest_cached` 必须严格 `<` 不能 `<=`，否则返回当日自己 → 接口 502。已修（2026-12-03）。
- **`apps\zt_analysis` 脚本不许写死绝对路径**：统一 `BASE = os.path.dirname(os.path.abspath(__file__))` 派生 `data/`、`reports/`。
- **`apps\market\cache_store.json`、`zt_analysis\data\`、`reports\*.html` 不入 git**（可重建/体积大）；`bootstrap.js` 例外必须入库（断网双击要能出图）。

## 用户的工作方式

- 一次只提一小块需求，**只改这一块**，不要顺手重构或扩展功能。
- 会真机验收，交付前必须自己在真实浏览器点一遍。
- 偏好：中文界面、纯黑深色、红涨绿跌（A 股习惯）。
- 会新开 session 继续 → 上下文靠仓库文档，改完必须更新 `PROJECT_STATE.md` + 写 `docs/sessions/*_复盘.md`。

## 版本

当前 **v2.1.0**。发版流程：改 `VERSION` + `CHANGELOG.md` → commit → `git tag`。见 `docs/06_开发规范.md`。
