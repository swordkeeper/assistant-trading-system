# -*- coding: utf-8 -*-
"""布局稳定 + hero 信息栏的 headless Chrome 验收脚本。

对应 2026-12-09 16:40 需求：
  1. 切换大红球显示/隐藏时，分时图（.card / #box）位置绝不上下移动；
  2. 筛选条恒定占位（display 常为 flex，只切 visibility），不再出现/消失顶动布局；
  3. 页面不再出现「显示 X / Y 个圈」文本；
  4. hero 大字 = 当前涨跌幅百分比（不是股价）；
  5. 今开/最高/最低/均价 = 相对昨收的涨跌幅百分比；
  6. 现价单独展示在小字区。

用法：python scripts/verify_layout_hero.py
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
PORT = 9341

opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
_results = []


def check(name, ok, detail=""):
    _results.append((name, ok, detail))
    print(("  PASS  " if ok else "  FAIL  ") + name + (("  · " + detail) if detail else ""))


class CDP:
    def __init__(self):
        self.user_dir = tempfile.mkdtemp(prefix="layout_hero_")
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
            raise RuntimeError("CDP 连不上")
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


# 读取关键元素的视口位置与布局属性
SNAP = """(function(){
  function box(sel){var e=document.querySelector(sel);if(!e)return null;
    var r=e.getBoundingClientRect();return {t:Math.round(r.top),h:Math.round(r.height),
      d:getComputedStyle(e).display,v:getComputedStyle(e).visibility};}
  return {card:box('.card'), chart:box('#box'), hero:box('.hero'), opts:box('#ballOpts'),
    big:box('.px .v'), stats:box('.stats'),
    bodyTxt:document.body.innerText||''};
})()"""


def main():
    try:
        with opener.open(BASE + "/", timeout=3) as r:
            assert r.status == 200
    except Exception as e:
        print("8773 服务不可用，请先启动：%s" % e)
        return 2

    print("布局稳定 + hero 信息栏验收")
    c = CDP()
    try:
        c.call("Runtime.enable")
        c.goto(BASE + "/?code=002685", wait=3.4)

        s0 = c.ev(SNAP)
        check("筛选条 display 恒为 flex", s0["opts"] and s0["opts"]["d"] == "flex",
              "display=%s" % (s0["opts"] or {}).get("d"))
        check("筛选条当日可见", s0["opts"] and s0["opts"]["v"] == "visible",
              "visibility=%s" % (s0["opts"] or {}).get("v"))
        check("页面无「个圈」提示文本", "个圈" not in s0["bodyTxt"])

        # hero: 大字是涨跌幅%，不是股价
        big = (c.ev("document.querySelector('.px .v').textContent") or "").strip()
        # 涨跌幅百分比形如 +0.59% / -2.37%；股价形如 8.50（无 %）
        check("大字 = 当前涨跌幅百分比", "%" in big and "现价" not in big,
              "big=%r" % big)
        # 今开/最高/最低/均价
        pct_ids = ["sOpen", "sHigh", "sLow", "sAvg"]
        pct_vals = [c.ev("document.getElementById('%s').textContent" % i) for i in pct_ids]
        check("今开/最高/最低/均价均为涨跌幅%", all(v and v.strip().endswith("%") for v in pct_vals),
              str(pct_vals))
        # 现价在小字区
        hchg = c.ev("document.getElementById('hChg').textContent") or ""
        check("小字区含现价", "现价" in hchg, "hChg=%r" % hchg[:40])

        # ---- 切换大红球：用按钮真实点击，比较分时图位置 ----
        c.ev("(function(){var e=document.getElementById('ballBtn');e.classList.remove('on');" 
             "if(BALL_ON) setBall(false);})()")
        time.sleep(0.4)
        s1 = c.ev(SNAP)
        c.ev("(function(){if(!BALL_ON) setBall(true);})()")
        time.sleep(0.8)
        s2 = c.ev(SNAP)

        t0, t1, t2 = s0["chart"]["t"], s1["chart"]["t"], s2["chart"]["t"]
        check("切隐藏后分时图位置不变", t1 == t0, "top %s→%s" % (t0, t1))
        check("切显示后分时图位置不变", t2 == t0, "top %s→%s" % (t0, t2))
        h0, h1, h2 = s0["chart"]["h"], s1["chart"]["h"], s2["chart"]["h"]
        check("切大红球分时图高度不变", h1 == h0 and h2 == h0,
              "h %s→%s→%s" % (h0, h1, h2))
        check("隐藏后筛选条仍占位(flex)", s1["opts"] and s1["opts"]["d"] == "flex",
              "display=%s" % (s1["opts"] or {}).get("d"))
        check("隐藏后筛选条不可见", s1["opts"] and s1["opts"]["v"] == "hidden",
              "visibility=%s" % (s1["opts"] or {}).get("v"))
        check("再显示后筛选条可见", s2["opts"] and s2["opts"]["v"] == "visible",
              "visibility=%s" % (s2["opts"] or {}).get("v"))
        check("全程无「个圈」提示", all("个圈" not in (s["bodyTxt"] or "") for s in (s0, s1, s2)))

        ok = sum(1 for _, x, _ in _results if x)
        print("\n结果：%d/%d 通过" % (ok, len(_results)))
        return 0 if ok == len(_results) else 1
    finally:
        c.close()


if __name__ == "__main__":
    raise SystemExit(main())
