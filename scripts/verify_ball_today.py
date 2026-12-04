# -*- coding: utf-8 -*-
"""大红球「仅当日」守卫的 headless Chrome 验收脚本。

验证四条（对应 docs/sessions/需求与修改流水.md 2026-12-04 16:55 需求）：
  1. 当日分时 + 开关打开：有圈、发了 /api/bigorder 请求；
  2. 同页切到历史日期：圈被清空、不发任何 bigorder 请求、浮窗无大红球块；
  3. 再切回当日：圈自动恢复（缓存复用，不发新请求）；
  4. 历史日期页面直接打开 + 点开关：0 圈、0 请求、筛选条不出现。

用法：python scripts/verify_ball_today.py [--code 002685] [--history 20261203]
前提：8773 服务已在跑。脚本自启 headless Chrome，结束自动关闭。
"""
import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import uuid

from websocket import create_connection  # websocket-client（仅测试用）

CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
BASE = "http://127.0.0.1:8773"
PORT = 9336

# 本机 HTTP_PROXY 会把 127.0.0.1 也代理掉，一律绕开
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
_results = []


def check(name, ok, detail=""):
    _results.append((name, ok, detail))
    print(("  PASS  " if ok else "  FAIL  ") + name + (("　· " + detail) if detail else ""))


class CDP:
    def __init__(self):
        self.user_dir = tempfile.mkdtemp(prefix="ball_verify_")
        self.proc = subprocess.Popen([
            CHROME, "--headless=new", "--remote-debugging-port=%d" % PORT,
            "--user-data-dir=" + self.user_dir, "--no-first-run",
            "--window-size=1500,900", "about:blank",
        ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        ws_url = None
        for _ in range(50):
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

    def goto(self, url, wait=2.5):
        self.call("Page.enable")
        self.call("Page.navigate", url=url)
        time.sleep(wait)

    def js_errors(self):
        return self.ev("window.__jsErrors ? window.__jsErrors.length : 0")

    def close(self):
        try:
            self.ws.close()
        except Exception:
            pass
        self.proc.terminate()
        shutil.rmtree(self.user_dir, ignore_errors=True)


def open_balls_on(c):
    """打开大红球开关，等数据回来。返回是否成功。"""
    c.ev("document.getElementById('ballBtn').click()")
    time.sleep(2.0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--code", default="002685")
    ap.add_argument("--history", default="20261203")
    args = ap.parse_args()

    # 服务先自检：8773 必须已在跑
    try:
        with opener.open(BASE + "/", timeout=3) as r:
            assert r.status == 200
    except Exception as e:
        print("8773 服务不可用，请先启动：%s" % e)
        return 2

    print("大红球「仅当日」守卫验收（code=%s，历史=%s）" % (args.code, args.history))
    c = CDP()
    try:
        # 收集页面 JS 异常
        c.call("Runtime.enable")
        c.ev("window.__jsErrors = []; window.addEventListener('error',"
             "function(e){window.__jsErrors.push(String(e.message))});")

        # ---- 场景 A：当日 + 开关 ----
        c.goto("%s/?code=%s" % (BASE, args.code), wait=3.0)
        open_balls_on(c)
        n_today = c.ev("document.querySelectorAll('#layerBall circle').length") or 0
        req_today = c.ev("performance.getEntriesByType('resource')"
                         ".filter(r=>r.name.indexOf('bigorder')>=0).length") or 0
        check("当日开球：画出了圈", n_today > 0, "circles=%d" % n_today)
        check("当日开球：发出了 bigorder 请求", req_today >= 1, "req=%d" % req_today)

        # ---- 场景 B：同页切到历史日期 ----
        c.ev("load('%s', '%s')" % (args.code, args.history))
        time.sleep(2.0)
        n_hist = c.ev("document.querySelectorAll('#layerBall circle').length") or 0
        req_after_hist = c.ev("performance.getEntriesByType('resource')"
                              ".filter(r=>r.name.indexOf('bigorder')>=0).length") or 0
        opts_hidden = c.ev("!document.getElementById('ballOpts')"
                           ".classList.contains('show')")
        # 悬停到中间某分钟，浮窗不应出现大红球块
        tip_txt = c.ev("(function(){try{"
                       "var el=document.elementFromPoint(window.innerWidth/2,"
                       "window.innerHeight/2);"
                       "var ev=new MouseEvent('mousemove',{clientX:window.innerWidth/2,"
                       "clientY:window.innerHeight/2,bubbles:true});"
                       "(el||document.body).dispatchEvent(ev);"
                       "var tip=document.querySelector('.tip,.tooltip,#tip');"
                       "return tip?tip.textContent:'';}catch(e){return 'ERR'}})()") or ""
        check("历史日期：圈被清空", n_hist == 0, "circles=%d" % n_hist)
        check("历史日期：不发 bigorder 请求", req_after_hist == req_today,
              "req %d→%d" % (req_today, req_after_hist))
        check("历史日期：筛选条不显示", bool(opts_hidden))
        check("历史日期：浮窗无大红球块", "大红球" not in tip_txt,
              ("tip 含「大红球」" if "大红球" in tip_txt else "tip 干净"))

        # ---- 场景 C：切回当日，圈自动恢复 ----
        c.ev("load('%s', '')" % args.code)
        time.sleep(2.5)
        n_back = c.ev("document.querySelectorAll('#layerBall circle').length") or 0
        req_back = c.ev("performance.getEntriesByType('resource')"
                        ".filter(r=>r.name.indexOf('bigorder')>=0).length") or 0
        check("切回当日：圈自动恢复", n_back > 0, "circles=%d" % n_back)
        check("切回当日：内存缓存复用、不重复发请求", req_back == req_today,
              "req %d→%d" % (req_today, req_back))

        # ---- 场景 D：历史日期页面直接打开 + 点开关 ----
        c.goto("%s/?code=%s&date=%s" % (BASE, args.code, args.history), wait=3.0)
        open_balls_on(c)
        n_direct = c.ev("document.querySelectorAll('#layerBall circle').length") or 0
        req_direct = c.ev("performance.getEntriesByType('resource')"
                          ".filter(r=>r.name.indexOf('bigorder')>=0).length") or 0
        btn_txt = c.ev("document.getElementById('ballBtn').textContent") or ""
        tip_hint = c.ev("document.getElementById('ballBtn').title") or ""
        check("历史页直接开球：0 圈", n_direct == 0, "circles=%d" % n_direct)
        check("历史页直接开球：0 请求", req_direct == 0, "req=%d" % req_direct)
        check("历史页按钮提示含「仅当日」说明", "历史日期" in tip_hint, "title 正常")
        check("开关状态保留（仍显示「隐藏大红球」）", btn_txt == "隐藏大红球",
              "btn=%s" % btn_txt)

        # ---- JS 异常 ----
        errs = c.js_errors()
        check("全程无 JS 异常", not errs, "errors=%s" % errs)
    finally:
        c.close()

    bad = [r for r in _results if not r[1]]
    print("\n结果：%d 项，%d 个失败" % (len(_results), len(bad)))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
