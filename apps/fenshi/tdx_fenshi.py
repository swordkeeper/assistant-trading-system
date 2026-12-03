# -*- coding: utf-8 -*-
"""通达信分时（CLI）

用法：
  python tdx_fenshi.py 000001                      # 最近完整交易日
  python tdx_fenshi.py 600519 --date 20261201       # 指定交易日
  python tdx_fenshi.py 000001 --today               # 强制当日（盘中可能不完整）
  python tdx_fenshi.py 000001 -o 平安银行分时.html    # 指定输出文件
  python tdx_fenshi.py 000001 --no-open             # 不自动打开浏览器
"""
from __future__ import annotations

import argparse
import json
import sys
import webbrowser
from datetime import datetime
from pathlib import Path

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))

from tdxquant_source import TdxError, TdxSource, normalize_code  # noqa: E402
from em_source import EmSource  # noqa: E402

TEMPLATE = BASE / "template.html"


def build_html(data: dict) -> str:
    tpl = TEMPLATE.read_text(encoding="utf-8")
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    if "/*__DATA__*/ null" not in tpl:
        raise RuntimeError("模板占位符缺失：template.html")
    return tpl.replace("/*__DATA__*/ null", payload, 1)


def main(argv=None):
    ap = argparse.ArgumentParser(description="通达信 TdxQuant 分时图")
    ap.add_argument("code", help="证券代码，如 000001 / 600519 / 000001.SZ")
    ap.add_argument("--date", default="", help="交易日 YYYYMMDD 或 YYYY-MM-DD")
    ap.add_argument("--today", action="store_true", help="强制取当日（盘中可能不完整）")
    ap.add_argument("-o", "--out", default="", help="输出 HTML 路径")
    ap.add_argument("--json", action="store_true", help="只打印 JSON 数据")
    ap.add_argument("--csv", default="", help="把分时明细导出成 CSV（时间,最新价,均价,涨跌幅,成交量,成交额）")
    ap.add_argument("--auction", action="store_true", help="只看集合竞价结果（开盘价/竞价量/竞价额）")
    ap.add_argument("--no-open", action="store_true", help="生成后不自动打开")
    ap.add_argument("--home", default="", help="通达信客户端目录（默认自动探测）")
    ap.add_argument("--source", choices=["tdx", "em"], default="tdx",
                    help="数据源：tdx=通达信本地 TQ（默认，历史日完整）；em=东方财富公开接口（当日盘中完整）")
    a = ap.parse_args(argv)

    code = normalize_code(a.code)
    day = a.date.replace("-", "")
    if a.today:
        day = datetime.now().strftime("%Y%m%d")
    if a.source == "em" and not day:
        day = datetime.now().strftime("%Y%m%d")   # 东财接口主用途就是当天盘中

    src = EmSource() if a.source == "em" else TdxSource(home=a.home or None)
    if a.auction and a.source == "tdx":
        try:
            auc = src.auction(code)
        except TdxError as e:
            print("✗ %s" % e, file=sys.stderr)
            return 2
        finally:
            pass
        print(json.dumps(auc, ensure_ascii=False, indent=2))
        src.close()
        return 0
    try:
        data = src.fenshi(code, date=day or None)
        data["days"] = src.recent_days(code, 10)
    except TdxError as e:
        print("✗ %s" % e, file=sys.stderr)
        return 2
    finally:
        pass

    if a.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        src.close()
        return 0

    out = Path(a.out) if a.out else (base_dir() / ("%s_%s_分时.html" % (data["name"] or code, data["date"])))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(build_html(data), encoding="utf-8")

    if a.csv:
        cp = Path(a.csv)
        cp.parent.mkdir(parents=True, exist_ok=True)
        pre = data["pre_close"] or 0
        lines = ["时间,最新价,均价,涨跌幅(%),成交量(手),成交额(元)"]
        for p in data["points"]:
            pct = (p["p"] - pre) / pre * 100 if pre else 0.0
            lines.append("%s,%.3f,%.4f,%.2f,%.0f,%.0f"
                         % (p["t"], p["p"], p["avg"], pct, p["v"] / 100.0, p["a"]))
        cp.write_text("\n".join(lines) + "\n", encoding="utf-8-sig")
        print("  CSV：%s（%d 行）" % (cp, len(data["points"])))

    chg = data["close"] - data["pre_close"]
    pct = chg / data["pre_close"] * 100 if data["pre_close"] else 0
    print("✓ %s %s  %s  %s %+.2f (%+.2f%%)  分时点 %d"
          % (data["name"], data["code"], data["date_text"],
             "%.2f" % data["close"], chg, pct, len(data["points"])))
    print("  数据源：%s  %s" % (data["source"]["backend"], data["source"]["client"]))
    if data.get("note"):
        print("  提示：%s" % data["note"])
    print("  输出：%s" % out)

    src.close()
    if not a.no_open:
        webbrowser.open(out.as_uri())
    return 0


def base_dir() -> Path:
    return BASE


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    raise SystemExit(main())
