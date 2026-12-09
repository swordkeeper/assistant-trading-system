# -*- coding: utf-8 -*-
"""通达信内嵌通信的 headless 验收脚本。

只验证“通信方式”这一件事（不涉及功能/样式）：
  1. 地址栏注入 ##600000##浦发银行 → 页面加载 600000（而非服务端默认票）；
  2. 原 ?code=002685 入口不受影响（回归）；
  3. 页内改变井号段（模拟通达信切票）→ 轮询在 ~2 秒内联动到新代码。

用法：python scripts/verify_tdx_embed.py
前提：8773 服务已在跑。脚本自启 headless Chrome，结束自动关闭。
"""
import json
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import uuid

from websocket import create_connection

CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
BASE = "http://127.0.0.1:8773"
PORT = 9337

opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
_results = []


def check(name, ok, detail=""):
    _results.append((name, ok, detail))
    print(("  PASS  " if ok else "  FAIL  ") + name + (("  · " + detail) if detail else ""))


class CDP:
    def __init__(self):
        self.user_dir = tempfile.mkdtemp(prefix="cdp_tdx_")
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

    def close(self):
        try:
            self.ws.close()
        except Exception:
            pass
        self.proc.terminate()
        shutil.rmtree(self.user_dir, ignore_errors=True)


def current_code(c):
    # DATA.code 带市场后缀（如 600000.SH），只取 6 位代码比较
    return (c.ev("(typeof DATA!=='undefined' && DATA) ? String(DATA.code).slice(0,6) : ''") or "")


def main():
    try:
        with opener.open(BASE + "/", timeout=3) as r:
            assert r.status == 200
    except Exception as e:
        print("8773 服务不可用，请先启动：%s" % e)
        return 2

    print("通达信内嵌通信验收")
    c = CDP()
    try:
        c.call("Runtime.enable")

        # ---- 场景 1：注入 ##600000##浦发银行 ----
        c.goto(BASE + "/##600000##浦发银行", wait=3.2)
        code1 = current_code(c)
        title1 = c.ev("(document.querySelector('h1,.ttl,#name')||{}).textContent || ''") or ""
        check("注入 ##600000##浦发银行 → 加载 600000", code1 == "600000", "DATA.code=%s" % code1)

        # ---- 场景 2：原 ?code= 回归 ----
        c.goto(BASE + "/?code=002685", wait=3.0)
        code2 = current_code(c)
        check("原 ?code=002685 仍正常", code2 == "002685", "DATA.code=%s" % code2)

        # ---- 场景 2b：大红球默认打开 ----
        ball = c.ev("(typeof BALL_ON!=='undefined') ? BALL_ON : null")
        btn = c.ev("(document.getElementById('ballBtn')||{}).textContent || ''") or ""
        check("大红球默认打开", ball is True, "BALL_ON=%s 按钮=%s" % (ball, btn))

        # ---- 场景 3：页内改井号段，轮询联动 ----
        c.goto(BASE + "/##600000##浦发银行", wait=3.0)
        before = current_code(c)
        c.ev("location.hash = '#000001#平安银行'")
        # 轮询间隔 1.2s，给 2.5s 观察
        piv = None
        for _ in range(10):
            time.sleep(0.3)
            piv = current_code(c)
            if piv == "000001":
                break
        check("改写井号段后轮询联动到 000001",
              before == "600000" and piv == "000001",
              "before=%s after=%s" % (before, piv))

        # ---- 场景 4：井号里没有 6 位代码时不误触发 ----
        c.goto(BASE + "/?code=002685##xxxxxx##名称", wait=2.5)
        code4 = current_code(c)
        check("占位符未替换(xxxxxx)时不覆盖正常票", code4 == "002685", "DATA.code=%s" % code4)

        # ---- 场景 5：磁盘实体页（file://）——这才是通达信实际要配置的形态 ----
        fbase = ("file:///E:/assistant-trading-system/apps/fenshi/embed.html")
        c.goto(fbase + "?##600000##浦发银行", wait=5.0)
        code5 = current_code(c)
        npts = c.ev("(typeof DATA!=='undefined' && DATA && DATA.points) ? DATA.points.length : -1")
        check("实体页 file:// 打开 → 加载 600000 且有分时数据",
              code5 == "600000" and isinstance(npts, int) and npts > 0,
              "DATA.code=%s points=%s" % (code5, npts))

        # ---- 场景 6：实体页在 file:// 下的切股联动 ----
        c.ev("location.hash = '#000001#平安银行'")
        piv = None
        for _ in range(12):
            time.sleep(0.3)
            piv = current_code(c)
            if piv == "000001":
                break
        check("实体页 file:// 下改井号 → 联动到 000001", piv == "000001", "after=%s" % piv)

        # ---- 场景 7：通达信极简信号页 ----
        try:
            with opener.open(BASE + "/tdx", timeout=3) as r:
                pg = r.read().decode("utf-8")
            check("极简信号页 /tdx 可访问", "等待切股" in pg, "len=%d" % len(pg))
        except Exception as e:
            check("极简信号页 /tdx 可访问", False, repr(e))

        # ---- 场景 8：服务器推送切股（/api/switch → SSE → 页面只换数据）----
        c.goto(BASE + "/?code=600000", wait=3.5)
        c.ev("fetch('/api/switch?code=000001',{cache:'no-store'}).then(r=>r.text())")
        piv2 = None
        for _ in range(12):
            time.sleep(0.3)
            piv2 = current_code(c)
            if piv2 == "000001":
                break
        check("推送切股 → 页面换到 000001（不重载）", piv2 == "000001", "after=%s" % piv2)
    finally:
        c.close()

    print("=" * 52)
    passed = sum(1 for _, ok, _ in _results if ok)
    total = len(_results)
    print("结果：%d/%d 通过" % (passed, total))
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
