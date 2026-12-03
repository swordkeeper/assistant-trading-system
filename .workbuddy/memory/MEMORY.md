# 辅助交易系统 · 项目记忆

> 这份文件会随工作区自动注入到会话里，只放「必须记住的」。
> 完整说明看 `AGENTS.md`；当前状态看 `PROJECT_STATE.md`。

## 项目根

**`E:\辅助交易系统`** —— 用户 2026-12-03 明确要求：以后所有操作都在这里，不再用 WorkBuddy 推荐的本地工作目录（`C:\Users\...\workbuddy\工具制作\...`）。旧目录只作备份。

## 怎么跑

```bat
E:\辅助交易系统\scripts\start.bat          :: 起服务，8773，开浏览器
E:\辅助交易系统\scripts\stop.bat
python E:\辅助交易系统\scripts\health_check.py
python E:\辅助交易系统\scripts\agent_brief.py   :: 交接简报
```

应用在 `apps\fenshi\`（原 `tdx_quant`）。页面 `http://127.0.0.1:8773/`。

## 必须记住的坑

- **改 `template.html` 要重启服务**（模板只在启动时读一次）。
- **本机有全局代理** `127.0.0.1:54327`，会代理本机请求：脚本一律 `ProxyHandler({})` / `curl --noproxy "*"`；页面数据由服务端注入而不是前端 fetch（ADR-0003）。
- **东财早间常整段断连**，已自动降级腾讯，页脚会显示真实来源，这是预期行为不是 bug。
- **东财 `push2his` 必须强制 IPv4**（代码里已锁 `allowed_gai_family=AF_INET`，curl 加 `-4`），否则表现为 `curl empty`。
- **通达信当日分钟线基本没有**（普通 L2 只能盘后下载），历史日完整；`pytdx` 在本机不可用。
- **`apps/fenshi/cache/` 不要删**：断网兜底 + 交易日列表最后来源。
- **`localStorage` 键名不能改**（`dm_scale` / `dm_autoref` / `dm_days` / 自选股），改了用户偏好丢失。

## 用户的工作方式

- 一次只提一小块需求，**只改这一块**，不要顺手重构或扩展功能。
- 会真机验收，交付前必须自己在真实浏览器点一遍。
- 偏好：中文界面、纯黑深色、红涨绿跌（A 股习惯）。
- 会新开 session 继续 → 上下文靠仓库文档，改完必须更新 `PROJECT_STATE.md` + 写 `docs/sessions/*_复盘.md`。

## 版本

当前 **v2.0.0**。发版流程：改 `VERSION` + `CHANGELOG.md` → commit → `git tag`。见 `docs/06_开发规范.md`。
