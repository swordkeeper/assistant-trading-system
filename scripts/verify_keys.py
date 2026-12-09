# -*- coding: utf-8 -*-
"""键盘行为的 headless Chrome 验收脚本。

对应 2026-12-09 16:31 需求：
  1. 焦点不在输入框时，敲数字/字母 → 落到股票代码搜索框 #q（键盘精灵）；
  2. 焦点在 #q 时，标点、加减等单字符被吞，不落到框里；数字/字母照常输入；
  3. 功能键（Backspace/Enter/方向/Esc）与组合键在 #q 里不被误伤；
  4. ` 全页面切大红球显示/隐藏，来回切换；中文输入法组字期间不误触。
  5. ; 切坐标、Ctrl+Z / Delete 既有快捷键回归不受影响。

用法：python scripts/verify_keys.py
前提：8773 服务已在跑。脚本自启 headless Chrome，结束自动关闭。
"""
import json
import shutil
import subprocess
import tempfile
import time
import urllib.request

from websocket import create_connection

CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
BASE = "http://127.0.0.1:8773"
PORT = 9338

opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
_results = []


def check(name, ok, detail=""):
    _results.append((name, ok, detail))
    print(("  PASS  " if ok else "  FAIL  ") + name + (("  · " + detail) if detail else ""))


class CDP:
    def __init__(self):
        self.user_dir = tempfile.mkdtemp(prefix="keys_verify_")
        self.proc = subprocess.Popen([
            CHROME, "--headless=new", "--disable-gpu", "--no-first-run",
            "--no-default-browser-check", "--remote-debugging-port=%d" % PORT,
            "--user-data-dir=" + self.user_dir,
            "--window-size=1500,900", "about:blank",
        ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        ws_url = None
        for _ in range(60):
            try:
                with opener.open("http://127.0.0.1:%d/json" % PORT, timeout=2) as r:
                    tabs = json.loads(r.read().decode("utf-8"))
                for t in tabs:
                    if t.get("type") == "page":
                        ws_url = t["webSocketDebuggerUrl"]
                        break
                if ws_url:
                    break
            except Exception:
                time.sleep(0.2)
        if not ws_url:
            raise RuntimeError("CDP 连不上（chrome headless 未就绪）")
        self.ws = create_connection(ws_url, timeout=20, http_no_proxy=["127.0.0.1"])
        self._id = 0

    def call(self, method, **params):
        self._id += 1
        mid = self._id
        self.ws.send(json.dumps({"id": mid, "method": method, "params": params}))
        deadline = time.time() + 20
        while time.time() < deadline:
            msg = json.loads(self.ws.recv())
            if msg.get("id") == mid:
                return msg.get("result", {})
        raise RuntimeError("CDP 响应超时: " + method)

    def ev(self, expr):
        r = self.call("Runtime.evaluate", expression=expr, returnByValue=True,
                      awaitPromise=True)
        return r.get("result", {}).get("value")

    def goto(self, url, wait=3.0):
        self.call("Page.enable")
        self.call("Page.navigate", url=url)
        time.sleep(wait)

    def key(self, key, code=None, vk=None, text=None, modifiers=0):
        """发一次真实 keydown/keyup（走 capture 阶段监听），text 让输入框真正收到字符。"""
        p = {"key": key, "windowsVirtualKeyCode": vk or 0,
             "nativeVirtualKeyCode": vk or 0, "modifiers": modifiers}
        if code:
            p["code"] = code
        if text is not None:
            p["text"] = text
        self.call("Input.dispatchKeyEvent", type="keyDown", **p)
        self.call("Input.dispatchKeyEvent", type="keyUp", **p)
        time.sleep(0.12)

    def close(self):
        try:
            self.ws.close()
        except Exception:
            pass
        self.proc.terminate()
        shutil.rmtree(self.user_dir, ignore_errors=True)


def qval(c):
    return c.ev("(document.getElementById('q')||{}).value || ''") or ""


def setq(c, v):
    c.ev("var q=document.getElementById('q');q.value=%s;q.dispatchEvent(new Event('input',{bubbles:true}));" % json.dumps(v))


def blur(c):
    c.ev("document.activeElement && document.activeElement.blur()")


def main():
    try:
        with opener.open(BASE + "/", timeout=3) as r:
            assert r.status == 200
    except Exception as e:
        print("8773 服务不可用，请先启动：%s" % e)
        return 2

    print("键盘行为验收（数字/字母落框、标点吞掉、` 切大红球）")
    c = CDP()
    try:
        c.call("Runtime.enable")
        c.goto(BASE + "/?code=002685", wait=3.2)

        # ---- 1. 焦点不在输入框，敲数字落到 #q ----
        blur(c)
        setq(c, "")
        blur(c)
        c.key("6", "Digit6", 54, "6")
        v1 = qval(c)
        check("焦点不在框时敲数字 → 落到 #q", v1 == "6", "#q=%r" % v1)

        # ---- 2. 焦点在 #q，数字/字母照常追加 ----
        c.ev("document.getElementById('q').focus()")
        setq(c, "60")
        c.ev("document.getElementById('q').focus()")
        c.key("0", "Digit0", 48, "0")
        v2 = qval(c)
        check("焦点在 #q 时数字照常输入", v2 == "600", "#q=%r" % v2)

        # ---- 3. 焦点在 #q，标点/加减被吞 ----
        setq(c, "600")
        c.ev("document.getElementById('q').focus()")
        c.key("+", "Equal", 187, "+")
        c.key("-", "Minus", 189, "-")
        c.key("，", "Comma", 188, "，")
        c.key(".", "Period", 190, ".")
        c.key("/", "Slash", 191, "/")
        v3 = qval(c)
        check("焦点在 #q 时标点/加减不落框", v3 == "600", "#q=%r" % v3)

        # ---- 4. 功能键不受误伤：Backspace 删一个字符 ----
        setq(c, "600")
        c.ev("var q=document.getElementById('q');q.focus();q.setSelectionRange(3,3)")
        c.key("Backspace", "Backspace", 8)
        v4 = qval(c)
        check("Backspace 在 #q 里照常删字符", v4 == "60", "#q=%r" % v4)

        # ---- 5. Enter 仍能提交（回车后 code 变化或没报错即可确认未吞） ----
        setq(c, "000001")
        c.ev("document.getElementById('q').focus()")
        c.key("Enter", "Enter", 13)
        time.sleep(2.5)
        code5 = c.ev("(typeof DATA!=='undefined'&&DATA)?String(DATA.code).slice(0,6):''") or ""
        check("Enter 在 #q 里照常提交搜索", code5 == "000001", "DATA.code=%s" % code5)

        # ---- 6. ` 切大红球：显示→隐藏→显示 ----
        b0 = c.ev("(typeof BALL_ON!=='undefined') ? BALL_ON : null")
        btn0 = c.ev("(document.getElementById('ballBtn')||{}).textContent || ''") or ""
        blur(c)
        c.key("`", "Backquote", 192, "`")
        b1 = c.ev("typeof BALL_ON!=='undefined' ? BALL_ON : null")
        btn1 = c.ev("(document.getElementById('ballBtn')||{}).textContent || ''") or ""
        c.key("`", "Backquote", 192, "`")
        b2 = c.ev("typeof BALL_ON!=='undefined' ? BALL_ON : null")
        btn2 = c.ev("(document.getElementById('ballBtn')||{}).textContent || ''") or ""
        check("` 两次切换大红球显示/隐藏（焦点不在框）",
              b0 is True and b1 is False and b2 is True
              and "显示大红球" in btn1 and "隐藏大红球" in btn2,
              "BALL_ON %s→%s→%s 按钮 %r/%r/%r" % (b0, b1, b2, btn0, btn1, btn2))

        # ---- 7. 焦点在 #q 时 ` 也能切，且不把反引号输入框里 ----
        setq(c, "000")
        c.ev("document.getElementById('q').focus()")
        b3 = c.ev("typeof BALL_ON!=='undefined' ? BALL_ON : null")
        c.key("`", "Backquote", 192, "`")
        b4 = c.ev("typeof BALL_ON!=='undefined' ? BALL_ON : null")
        v7 = qval(c)
        check("焦点在 #q 时 ` 仍能切大红球且不输入反引号",
              b3 is True and b4 is False and v7 == "000",
              "BALL_ON %s→%s #q=%r" % (b3, b4, v7))
        c.key("`", "Backquote", 192, "`")  # 复原

        # ---- 8. 组字期间（isComposing/229）` 不误触 ----
        c.ev("document.getElementById('q').focus()")
        b5 = c.ev("typeof BALL_ON!=='undefined' ? BALL_ON : null")
        c.call("Input.dispatchKeyEvent", type="keyDown", key="`", code="Backquote",
               windowsVirtualKeyCode=229, nativeVirtualKeyCode=229, isComposing=True, text="`")
        c.call("Input.dispatchKeyEvent", type="keyUp", key="`", code="Backquote",
               windowsVirtualKeyCode=229, nativeVirtualKeyCode=229, isComposing=True)
        time.sleep(0.15)
        b6 = c.ev("typeof BALL_ON!=='undefined' ? BALL_ON : null")
        check("中文输入法组字时 ` 不误触开关", b5 == b6, "BALL_ON %s→%s" % (b5, b6))

        # ---- 9. ; 切坐标回归 ----
        idx0 = c.ev("(typeof SCALE_IDX!=='undefined') ? SCALE_IDX : null")
        c.ev("document.getElementById('q').focus()")
        c.key(";", "Semicolon", 186, ";")
        idx1 = c.ev("typeof SCALE_IDX!=='undefined' ? SCALE_IDX : null")
        check("; 切坐标快捷键回归（焦点在 #q 也生效）",
              isinstance(idx0, int) and isinstance(idx1, int) and idx0 != idx1,
              "SCALE_IDX %s→%s" % (idx0, idx1))

        # ---- 10. 数字/字母之外的单字符（焦点不在框）不落框 ----
        blur(c)
        setq(c, "")
        blur(c)
        c.key("+", "Equal", 187, "+")
        c.key("-", "Minus", 189, "-")
        v10 = qval(c)
        check("焦点不在框时标点也不落框", v10 == "", "#q=%r" % v10)

    finally:
        c.close()

    ok = sum(1 for _, o, _ in _results if o)
    print("\n结果：%d/%d 通过" % (ok, len(_results)))
    return 0 if ok == len(_results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
