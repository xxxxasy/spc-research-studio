"""g1 · 全局：服务器对异常请求的回答（浏览器拿到的都要是中文 JSON，能显示给用户），以及项目文件大小上限在页面上的提示。

覆盖：历史问题 H015、H016、H322、H331、H332。
请求用页面同一个登录状态（Playwright 的 page.request）直接发，等同于浏览器发出的请求。
"""
from __future__ import annotations

import json
import re

from conftest import OUT
from g1_support import g1rec, g1_val400_final, row  # noqa: F401


def _cn_json(resp):
    try:
        j = resp.json()
    except Exception:   # noqa: BLE001
        return None, resp.text()[:200]
    return j, json.dumps(j, ensure_ascii=False)[:200]


def test_bad_requests_and_limits(ui):
    """不合法的 JSON、不支持的请求方式、没有的接口、超过 25 MB 的请求体、超过 120 MB 的项目文件"""
    page, base = ui.page, ui.console.base
    rq = page.request
    r = rq.post(base + "/api/data/simulate", headers={"Content-Type": "application/json"}, data="{这不是 JSON")
    j, t = _cn_json(r)
    row(ui, "H331", "向 /api/data/simulate 发一个不是合法 JSON 的请求体", "返回 400，JSON 里是中文的 error", r.status == 400 and bool(j) and bool(re.search(r"[\u4e00-\u9fff]", str(j.get("error", "")))), f"{r.status} {t}")
    for m in ("PUT", "DELETE", "PATCH", "OPTIONS"):
        r = rq.fetch(base + "/api/data/list", method=m)
        j, t = _cn_json(r)
        row(ui, "H332", f"{m} /api/data/list", "返回 405（不是 501 英文网页），JSON 里有中文说明，带 Allow 头", r.status == 405 and bool(j) and "不支持" in str(j.get("error", "")) and "allow" in {k.lower() for k in r.headers},
            f"{r.status} {t}")
    r = rq.fetch(base + "/", method="HEAD")
    row(ui, "H332", "HEAD /", "返回 200，没有正文", r.status == 200 and r.body() == b"", f"{r.status}，正文 {len(r.body())} 字节")
    r = rq.post(base + "/api/没有这个接口", headers={"Content-Type": "application/json"}, data="{}")
    j, t = _cn_json(r)
    row(ui, "H322", "POST 一个不存在的接口", "404，中文“没有这个接口”", r.status == 404 and bool(j) and "没有" in str(j.get("error", "")), f"{r.status} {t}")
    big = b"x\n" + b"1.2345678\n" * 2_700_000
    try:
        r = rq.post(base + "/api/data/upload", headers={"Content-Type": "application/octet-stream", "X-Filename": "big.csv"}, data=big, timeout=60000)
        j, t = _cn_json(r)
        row(ui, ["H016", "H025"], "直接向 /api/data/upload 发 27 MB 的请求体（绕过网页里的大小检查）", "浏览器收到 413 和中文提示（不是连接被重置），提示说的是导入数据的办法",
            r.status == 413 and bool(j) and "25 MB" in str(j.get("error", "")) and not re.search("图", str(j.get("error", ""))), f"{r.status} {t}")
    except Exception as e:   # noqa: BLE001
        row(ui, ["H016", "H025"], "直接发 27 MB 的上传请求", "收到 413 和中文提示", False, f"请求失败：{str(e)[:200]}")
    r = rq.post(base + "/api/data/simulate", headers={"Content-Type": "application/json"}, data=json.dumps({"length": "abc"}))
    j, t = _cn_json(r)
    bad = re.search(r"Traceback|KeyError|TypeError|ValueError|NoneType|float\(\)|int\(\)", str(j))
    row(ui, "H322", "生成模拟数据时行数传一个字（abc）", "400，中文说明哪一项不对，不露 Python 异常", r.status == 400 and bool(j) and not bad and bool(re.search(r"[\u4e00-\u9fff]", str(j.get("error", "")))), f"{r.status} {t}")
    # 项目文件超过 120 MB：页面上直接说清楚（H015 担心的是读进内存涨到几 GB，内存这里量不了）
    p = OUT / "inputs" / "g1" / "太大的项目.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "wb") as f:
        f.write(b'{"format":"spc-lab-project","pad":"')
        chunk = b"0" * (1 << 20)
        for _ in range(121):
            f.write(chunk)
        f.write(b'"}')
    page.locator("#projMenuBtn").click()
    with page.expect_file_chooser() as fc:
        page.locator("#topProjOpen").click()
    fc.value.set_files(str(p))
    txt = ""
    for _ in range(40):   # 顶栏“打开项目”的提示在顶栏下面的 #pxToast（不是右下角浮层）
        page.wait_for_timeout(250)
        txt = " ".join(page.locator("#pxToast, #floatStack").all_inner_texts())
        if "MB" in txt or "项目" in txt:
            break
    row(ui, "H015", "打开一个 121 MB 的项目文件", "马上说“项目文件超过 120 MB”，不往服务器传", "120 MB" in txt, txt[:160], ui.shot("项目太大"))
    p.unlink()
