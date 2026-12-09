# -*- coding: utf-8 -*-
"""自选股 / 自定义板块落盘持久化的 headless Chrome 验收脚本。

对应 2026-12-09 16:55 需求：
  1. 自选股 + 每个板块各自一个 txt 落在 apps/fenshi/data/blocks/，按文件里的顺序存 代码|名称；
  2. 页面加股 / 删股 / 新建板块 / 移动 / 改名 / 删板块 → 磁盘文件同步；
  3. 关页面关服务后仍在：重启服务、新开浏览器仍加载回同样的板块与顺序；
  4. 「自选股」板块永远存在（空也有 自选股.txt），文件名非法字符被安全化。

用法：
  python scripts/verify_blocks.py                # 主体验收：UI 操作 → 磁盘 → 新浏览器加载
  （由外部按项目规矩 stop → start 重启同一个 8773）
  python scripts/verify_blocks.py --check-reload  # 重启后验证：磁盘快照仍被新页面完整加载
前提：8773 服务已在跑。脚本自启 headless Chrome，结束自动关闭。
     主模式保留测试快照供 --check-reload 验证，check-reload 结束会把目录还原为空。
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from websocket import create_connection

CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
BASE = "http://127.0.0.1:8773"
ROOT = Path(__file__).resolve().parent.parent
BLOCKS = ROOT / "apps" / "fenshi" / "data" / "blocks"
PORT = 9343

opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
_results = []
_BACKUP = None


def check(name, ok, detail=""):
    _results.append((name, ok, detail))
    print(("  PASS  " if ok else "  FAIL  ") + name + (("  · " + detail) if detail else ""))


def api_get():
    with opener.open(BASE + "/api/blocks", timeout=5) as r:
        return json.loads(r.read().decode("utf-8"))


def api_post(store):
    req = urllib.request.Request(
        BASE + "/api/blocks",
        data=json.dumps(store, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"}, method="POST")
    with opener.open(req, timeout=5) as r:
        return json.loads(r.read().decode("utf-8"))


def wait_disk(pred, timeout=6.0):
    end = time.time() + timeout
    while time.time() < end:
        try:
            if pred():
                return True
        except Exception:
            pass
        time.sleep(0.15)
    return False


class CDP:
    def __init__(self, tag):
        self.user_dir = tempfile.mkdtemp(prefix="blocks_verify_%s_" % tag)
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


def store_js(c):
    return c.ev("JSON.stringify(wDiskSnapshot())")


def main():
    global _BACKUP
    try:
        with opener.open(BASE + "/", timeout=3) as r:
            assert r.status == 200
    except Exception as e:
        print("8773 服务不可用，请先启动：%s" % e)
        return 2

    print("自选股 / 板块落盘持久化验收")
    # 备份当前磁盘快照，测完还原
    try:
        _BACKUP = api_get()
    except Exception:
        _BACKUP = {"root": [], "folders": []}

    c = CDP("a")
    try:
        c.call("Runtime.enable")
        c.goto(BASE + "/?code=002685", wait=3.4)

        # 起点：清空前端 + 磁盘，保证从零开始
        c.ev("STORE={v:2,root:[],folders:[]};wFlat();wSave();wRender();")
        api_post({"root": [], "folders": []})
        time.sleep(0.3)
        check("起点：自选股.txt 永远存在", (BLOCKS / "自选股.txt").exists())

        # ---- 1. 加两只自选（按顺序） ----
        c.ev("wAdd('600000','浦发银行');wAdd('000001','平安银行');")
        ok = wait_disk(lambda: (BLOCKS / "自选股.txt").read_text(encoding="utf-8").strip() ==
                       "600000|浦发银行\n000001|平安银行")
        txt = (BLOCKS / "自选股.txt").read_text(encoding="utf-8")
        check("加股：自选股.txt 按顺序落盘", ok, repr(txt))

        # ---- 2. 新建板块「算力板块」并移入一只 ----
        c.ev("(function(){STORE.folders.push({id:'f1',name:'算力板块',open:true,items:[]});"
             "wSave();wRender();})()")
        c.ev("wAdd('002685','华东重机');wMove('002685','f1')")
        ok = wait_disk(lambda: (BLOCKS / "算力板块.txt").exists() and
                       "002685|" in (BLOCKS / "算力板块.txt").read_text(encoding="utf-8"))
        txt = (BLOCKS / "算力板块.txt").read_text(encoding="utf-8") if (BLOCKS / "算力板块.txt").exists() else ""
        check("建板块：算力板块.txt 文件被建出", (BLOCKS / "算力板块.txt").exists(), repr(txt))
        check("移动：股票写进板块文件", "002685|" in txt, repr(txt))
        check("移动：原自选里已移除", "002685" not in (BLOCKS / "自选股.txt").read_text(encoding="utf-8"))

        # ---- 3. 板块改名为「测试/板块」：文件名安全化，旧文件删掉 ----
        c.ev("(function(){var f=STORE.folders.find(x=>x.id==='f1');f.name='测试/板块';wSave();wRender();})()")
        ok = wait_disk(lambda: (BLOCKS / "测试_板块.txt").exists() and not (BLOCKS / "算力板块.txt").exists())
        check("改名：新文件名生成", (BLOCKS / "测试_板块.txt").exists())
        check("改名：非法字符 / 被安全化", not (BLOCKS / "算力板块.txt").exists())
        check("改名：股票仍在板块里",
              "002685|" in (BLOCKS / "测试_板块.txt").read_text(encoding="utf-8"))

        # ---- 4. 删板块 → 删文件 ----
        c.ev("(function(){STORE.folders=STORE.folders.filter(x=>x.id!=='f1');wSave();wRender();})()")
        ok = wait_disk(lambda: not (BLOCKS / "测试_板块.txt").exists())
        check("删板块：对应文件被删除", not (BLOCKS / "测试_板块.txt").exists())

        # ---- 5. 重启服务 + 新浏览器 → 自动加载回自选股 ----
        expected = c.ev("JSON.stringify(wDiskSnapshot())")
        # ---- 5. 关掉浏览器、开一个全新 profile（localStorage 全空）→ 必须从磁盘加载回来 ----
        c.close()
        c = CDP("b")
        c.call("Runtime.enable")
        c.goto(BASE + "/?code=002685", wait=3.8)
        actual = store_js(c)
        check("新浏览器：磁盘快照被完整加载", actual == expected,
              "exp=%s got=%s" % (expected[:80], actual[:80]))
        check("新浏览器：自选股仍在且顺序不变",
              "600000" in actual and "000001" in actual and
              actual.index("600000") < actual.index("000001"))
        check("新浏览器：_index.json 存在", (BLOCKS / "_index.json").exists())

        # 存一份期望快照 + 测试前备份，供 --check-reload 用；主模式不还原
        (ROOT / "scripts" / "_blocks_verify_state.json").write_text(json.dumps({
            "expected": json.loads(expected),
            "backup": {"root": _BACKUP.get("root", []), "folders": _BACKUP.get("folders", [])}
        }, ensure_ascii=False), encoding="utf-8")

        ok = sum(1 for _, x, _ in _results if x)
        print("\n结果：%d/%d 通过（快照已留盘，供外部重启后 --check-reload）" % (ok, len(_results)))
        return 0 if ok == len(_results) else 1
    finally:
        if c is not None:
            c.close()


def check_reload():
    """外部按规矩重启服务后跑：验证磁盘快照经历服务重启仍被新页面完整加载。"""
    state_path = ROOT / "scripts" / "_blocks_verify_state.json"
    try:
        st = json.loads(state_path.read_text(encoding="utf-8"))
    except Exception as e:
        print("没有可校验的快照，请先跑主模式：%s" % e)
        return 2
    print("服务重启后的持久化校验")
    c = None
    try:
        c = CDP("reload")
        c.call("Runtime.enable")
        c.goto(BASE + "/?code=002685", wait=3.8)
        actual = json.loads(store_js(c))
        check("重启后：磁盘快照完整加载", actual == st["expected"],
              "exp=%s" % json.dumps(st["expected"], ensure_ascii=False)[:80])
        check("重启后：_index.json 存在", (BLOCKS / "_index.json").exists())
        ok = sum(1 for _, x, _ in _results if x)
        print("\n结果：%d/%d 通过" % (ok, len(_results)))
        return 0 if ok == len(_results) else 1
    finally:
        if c is not None:
            c.close()
        # 还原测试前磁盘状态，不污染用户真实数据
        try:
            api_post({"root": st["backup"].get("root", []),
                      "folders": st["backup"].get("folders", [])})
        except Exception:
            pass
        try:
            state_path.unlink()
        except Exception:
            pass


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--check-reload":
        raise SystemExit(check_reload())
    raise SystemExit(main())
