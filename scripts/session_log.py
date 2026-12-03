# -*- coding: utf-8 -*-
"""WorkBuddy 会话日志转换器：*.jsonl → 可读 Markdown。

为什么需要它：WorkBuddy 的会话记录是 11MB 的 jsonl（含工具调用与结果），人没法直接读。
这个脚本把它压成一份「谁在什么时候说了什么、调了什么工具」的时间线，
用于项目归档和交接复盘；原始 jsonl 仍原样保存在 docs/sessions/raw/。

用法：
  python scripts/session_log.py <输入.jsonl> [-o 输出.md] [--results] [--reasoning]

  --results    附带工具返回结果（默认只留 300 字摘要）
  --reasoning  附带模型思考片段（默认丢弃，量大）
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import re
import sys
from pathlib import Path

# 这些标签块是宿主注入的上下文，不是用户真正说的话，转档时整段丢掉
DROP_BLOCKS = [
    "cb_summary",        # 上下文压缩摘要，内容与真实对话重复，转档时丢掉
    "system-reminder",
    "task-notification",
    "identity_context",
    "user_info",
    "available_skills",
    "working_memory_content",
    "memory_system",
    "content_policy",
    "personal_files_safety",
    "regional_conventions",
    "working_modes",
    "agent_loop",
    "result_presentation",
    "final_answer_instructions",
    "automations",
    "tool_use",
    "search_routing",
    "agent_mail",
    "instructions_for_visualizer",
    "visualizer_examples",
    "task_management",
    "asking_questions",
    "tool_usage_policy",
    "agent_skills",
    "library_routing",
    "app_development_routing",
    "office_skill_routing",
    "browser_use",
    "plugin_recommendation",
    "expert_management",
    "mcp_configuration",
    "html_validation",
    "response_language",
    "additional-data",
    "craft_mode",
    "current-expert",
    "user-context",
]

_TAG_RE = re.compile(r"<(/?)([a-zA-Z_][\w-]*)[^>]*>")
_KEEP_IN_SUMMARY = ("<cb_summary>", "Summary of the conversation so far")


def _strip_tags(text: str) -> str:
    """按配对的 XML 标签整段删除注入块，留下真正的话。"""
    out, depth, drop = [], [], False
    pos = 0
    for m in _TAG_RE.finditer(text):
        if not drop:
            out.append(text[pos:m.start()])
        name = m.group(2)
        closing, selfclose = m.group(1) == "/", m.group(0).endswith("/>")
        if name in DROP_BLOCKS:
            if not closing and not selfclose:
                depth.append(name)
                drop = True
            elif closing and depth and depth[-1] == name:
                depth.pop()
                drop = bool(depth)
        pos = m.end()
    if not drop:
        out.append(text[pos:])
    return "".join(out)


def _clean(text: str) -> str:
    text = _strip_tags(text or "")
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text


def _ts(ms) -> str:
    try:
        return _dt.datetime.fromtimestamp(int(ms) / 1000).strftime("%H:%M:%S")
    except Exception:
        return "--:--:--"


def _brief_args(raw: str, limit: int = 220) -> str:
    try:
        obj = json.loads(raw) if isinstance(raw, str) else (raw or {})
    except Exception:
        return str(raw)[:limit]
    if not isinstance(obj, dict):
        return str(obj)[:limit]
    parts = []
    for k in ("file_path", "path", "command", "query", "url", "code", "pattern",
              "task_id", "description", "skill", "toolName"):
        if k in obj and obj[k] not in (None, ""):
            v = str(obj[k]).replace("\n", " ⏎ ")
            parts.append(f"{k}={v[:120]}")
    if not parts:
        parts = [f"{k}={str(v)[:60]}" for k, v in list(obj.items())[:3]]
    s = " · ".join(parts)
    return s[:limit]


def convert(src: Path, dst: Path, with_results: bool = False,
            with_reasoning: bool = False, mode: str = "full") -> dict:
    lines: list[str] = []
    stats = {"user": 0, "assistant": 0, "tool": 0, "reasoning": 0}
    title_done = False
    last_key = None

    for raw in src.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            o = json.loads(raw)
        except Exception:
            continue
        t = o.get("type")

        if t == "message":
            if mode == "tools":      # 只导出执行记录时跳过对话正文
                continue
            role = o.get("role")
            content = o.get("content")
            texts = []
            if isinstance(content, str):
                texts.append(content)
            elif isinstance(content, list):
                for b in content:
                    if isinstance(b, dict) and b.get("type") in ("input_text", "output_text", "text"):
                        texts.append(b.get("text", ""))
            text = _clean("\n".join(texts))
            if not text:
                continue
            if not title_done:
                lines.append(f"# 会话记录 · {src.stem}\n")
                lines.append("> 由 `scripts/session_log.py` 从 WorkBuddy 原始 jsonl 转换，"
                             "已剥掉宿主注入的上下文块，只保留实际对话与工具动作。\n")
                title_done = True
            who = "🧑 用户" if role == "user" else "🤖 助手"
            stats["user" if role == "user" else "assistant"] += 1
            lines.append(f"\n### {_ts(o.get('timestamp'))} · {who}\n")
            lines.append(text + "\n")
            last_key = None

        elif t == "function_call":
            if mode == "dialog":     # 只导出对话时跳过工具动作
                continue
            if not title_done:
                lines.append(f"# 会话记录 · {src.stem}\n")
                title_done = True
            name = o.get("name") or "tool"
            key = (name, _brief_args(o.get("arguments", "")))
            if key == last_key:      # 连续同名同参的重复调用只留一条
                continue
            last_key = key
            stats["tool"] += 1
            lines.append(f"- `{_ts(o.get('timestamp'))}` 🛠 **{name}** — {key[1]}\n")

        elif t == "function_call_result" and with_results:
            res = o.get("result") or o.get("content") or o.get("output") or ""
            s = res if isinstance(res, str) else json.dumps(res, ensure_ascii=False)
            s = re.sub(r"\s+", " ", s)[:300]
            if s:
                lines.append(f"  - ↳ `{_ts(o.get('timestamp'))}` 返回：{s}\n")

        elif t == "reasoning" and with_reasoning:
            r = o.get("content") or ""
            r = re.sub(r"\s+", " ", str(r))[:300]
            if r:
                stats["reasoning"] += 1
                lines.append(f"\n> 🧠 `{_ts(o.get('timestamp'))}` {r}\n")

    if not title_done:
        lines.append(f"# 会话记录 · {src.stem}\n")
    text = "".join(lines)
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(text, encoding="utf-8")
    stats["chars"] = len(text)
    return stats


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("-o", "--out")
    ap.add_argument("--results", action="store_true")
    ap.add_argument("--reasoning", action="store_true")
    ap.add_argument("--mode", choices=["full", "dialog", "tools"], default="full",
                    help="full=对话+工具（默认）；dialog=只留对话；tools=只留执行记录")
    a = ap.parse_args(argv)
    src = Path(a.src)
    dst = Path(a.out) if a.out else src.with_suffix(".md")
    st = convert(src, dst, a.results, a.reasoning, a.mode)
    print(f"写入 {dst}  用户 {st['user']} 条 / 助手 {st['assistant']} 条 / "
          f"工具 {st['tool']} 次 / {st['chars']} 字")
    return 0


if __name__ == "__main__":
    sys.exit(main())
