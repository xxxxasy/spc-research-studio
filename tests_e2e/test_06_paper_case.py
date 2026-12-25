"""论文案例（英文界面）：SKAB valve1/1 在真实浏览器里走一遍，保存截图和界面收到的数字（只在临时分支上用）。

数据现场从作者仓库下载（GPL-3.0，校验 SHA-256），不放进本仓库。随机种子等用页面默认值，目标 ARL₀ = 200，第一阶段 399 行。
"""
from __future__ import annotations

import csv
import hashlib
import json
import urllib.request

import numpy as np
from playwright.sync_api import expect

from conftest import OUT
import pytest
import re
from helpers import EN, arl_subpage, cjk_leaks, click, nav, reveal, tab, wait_done

EN.update({"可解释报警": "Explainable alarms", "一键体检": "Check the data"})

URL = "https://raw.githubusercontent.com/waico/SKAB/master/data/valve1/1.csv"
SHA = "fe4493bf805baef4e6dfb864094275d8cc2ea80a16b3735e2752b18b6aefd812"
RAW = ["Accelerometer1RMS", "Accelerometer2RMS", "Current", "Pressure", "Temperature", "Thermocouple", "Voltage", "Volume Flow RateRMS"]
RN = ["Acc1", "Acc2", "Current", "Pressure", "Temp", "Thermo", "Voltage", "Flow"]
DN = ["Acc1", "Acc2", "Current", "Pressure", "dTemp", "dThermo", "Voltage", "Flow"]
G1 = [("hotelling_t2", {}), ("mewma", {}), ("mcusum", {}), ("mc1", {}), ("pca", {"stat": "t2"}), ("pca", {"stat": "spe"})]
G2 = [("pca", {"stat": "max"}), ("knn", {}), ("kde", {}), ("isolation_forest", {}), ("autoencoder", {}), ("kernel_pca", {})]
J = OUT / "json"


def _files():
    b = urllib.request.urlopen(URL, timeout=60).read()
    assert hashlib.sha256(b).hexdigest() == SHA, "SKAB 文件和论文用的不是同一份"
    d = list(csv.DictReader(b.decode("utf-8").splitlines(), delimiter=";"))
    X = np.array([[float(r[c]) for c in RAW] for r in d]); y = [int(float(r["anomaly"])) for r in d]
    Y = np.column_stack([np.diff(X[:, j]) if j in (4, 5) else X[1:, j] for j in range(8)])
    p = OUT / "skab"; p.mkdir(parents=True, exist_ok=True); J.mkdir(parents=True, exist_ok=True)
    for fn, names, A, lab in (("raw.csv", RN, X, y), ("diff.csv", DN, Y, y[1:])):
        with open(p / fn, "w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerows([names + ["anomaly"]] + [[repr(float(v)) for v in a] + [k] for a, k in zip(A, lab)])
    return p / "raw.csv", p / "diff.csv"


def _import(ui, path, name):
    q = ui.page.locator
    nav(ui, "数据")
    q("#importOpen").click()
    q("#file").set_input_files(str(path))
    expect(q("#impBox")).to_be_visible(timeout=20000)
    q("#impName").fill(name)
    q("#doImport").click()
    ui.page.wait_for_timeout(2500)
    ui.note("导入：" + q("#impMsg").inner_text())
    if q("#importClose").is_visible():
        q("#importClose").click()
    ui.page.wait_for_timeout(800)


def _ds(sel, name):
    reveal(sel)
    v = [o.get_attribute("value") for o in sel.locator("option").all() if name in (o.text_content() or "")]
    assert v, f"下拉框里没有 {name}"
    sel.select_option(value=v[0])


def _save(ui, box, name):
    (J / f"{name}.json").write_text(json.dumps(box[-1], ensure_ascii=False, indent=1), encoding="utf-8")


def _top(ui, text):
    """像用户一样往下滚，让以 text 开头的结论停在页面顶栏下面"""
    y = ui.page.evaluate("""t => { const e = [...document.querySelectorAll('main *')].filter(x => x.offsetParent && x.textContent.trim().startsWith(t)).pop();
        const h = document.querySelector('header') || document.querySelector('.topbar'); const hb = h ? h.getBoundingClientRect().bottom : 0;
        if (!e) return -1; window.scrollBy(0, e.getBoundingClientRect().top - Math.max(hb, 64) - 14); return window.scrollY; }""", text)
    ui.note(f"滚动到 {text}：{y}"); ui.page.wait_for_timeout(500)


def _leak(ui, loc, name):
    """英文界面里残留的中文：DOM 文字和图里的文字（按内容去重后全部写出来）"""
    t = loc.evaluate("""e => { const S = new Set(); const w = document.createTreeWalker(e, NodeFilter.SHOW_TEXT);
        while (w.nextNode()) { const s = w.currentNode.textContent.trim(); if (/[\u4e00-\u9fff\u3001\u3002\uff0c\uff1a\uff1b\uff08\uff09]/.test(s)) S.add(s.slice(0, 300)); } return [...S]; }""")
    (J / f"漏译_{name}.json").write_text(json.dumps(t, ensure_ascii=False, indent=1), encoding="utf-8")
    ui.note(f"漏译 {name}：{len(t)}")


def _el(ui, loc, label):
    loc.scroll_into_view_if_needed()
    ui.page.wait_for_timeout(500)
    ui.shot(label)                                    # 当前窗口


@pytest.mark.parametrize("lang", ["en"], indirect=True)
def test_skab_case(ui):
    """论文案例：导入、体检、12 张图比较、报警解释，截图和数字"""
    page, q = ui.page, ui.page.locator
    page.set_viewport_size({"width": 1440, "height": 900})
    jobs, alarms, health = [], [], []

    def on(resp):
        try:
            u = resp.url
            if "/api/jobs/status" in u:
                r = resp.json()
                if isinstance(r, dict) and isinstance(r.get("result"), dict) and r["result"].get("mode") == "labeled":
                    jobs.append(r["result"])
            elif "/api/stats/alarm" in u:
                alarms.append(resp.json())
            elif "/api/health/check" in u:
                health.append(resp.json())
        except Exception:   # noqa: BLE001
            pass
    page.on("response", on)
    raw, dif = _files()
    _import(ui, raw, "SKAB valve1-1 raw")
    _import(ui, dif, "SKAB valve1-1 differenced")

    # 体检原始数据
    box = q("#healthBox")
    reveal(box.locator("select").first)
    sels = box.locator("select")
    _ds(sels.nth(0), "SKAB valve1-1 raw")
    page.wait_for_timeout(500)
    sels.nth(1).select_option(value=RN)
    sels.nth(3).select_option(value="anomaly")
    b = box.get_by_role("button", name=EN["一键体检"], exact=True)
    click(b); wait_done(b, 200); page.wait_for_timeout(1500)
    _save(ui, health, "体检_原始")
    b.scroll_into_view_if_needed(); page.wait_for_timeout(300); ui.shot("体检-窗口")
    box.screenshot(path=str(OUT / "screenshots" / "元素-体检.png"))
    page.set_viewport_size({"width": 1900, "height": 1000}); page.wait_for_timeout(1200)     # 宽窗口：状态列放得下整个词
    box.screenshot(path=str(OUT / "screenshots" / "元素-体检-宽.png"))
    page.set_viewport_size({"width": 1440, "height": 900}); page.wait_for_timeout(500)
    _leak(ui, box, "体检")

    # 比较
    for gi, G in enumerate((G1,), 1):
        arl_subpage(ui, "单条路径与 ARL", "Single path & ARL")
        reveal(q("#dim"))
        if q("#dim").input_value() != "8":
            q("#dim").fill("8"); q("#dim").dispatch_event("change")
        reveal(q("#addChart"))
        while q("#charts > div").count():
            q("#charts > div").first.locator("button.x").click(); page.wait_for_timeout(100)
        for m, par in G:
            q("#addChart").click(); page.wait_for_timeout(150)
            row = q("#charts > div").last
            row.locator("select").first.select_option(value="lib:" + m); page.wait_for_timeout(150)
            for k, v in par.items():
                ok = row.evaluate("""(r, a) => { const w = [...r.querySelectorAll('.param')].find(x => x.pname === a[0]); if (!w) return false;
                    w.input.value = a[1]; w.input.dispatchEvent(new Event('change', {bubbles: true})); return w.input.value === a[1]; }""", [k, v])
                ui.check(ok, f"没设上 {m} 的 {k} = {v}")
        if gi == 1:
            q("#addChart").scroll_into_view_if_needed(); ui.shot("选图-窗口")
        arl_subpage(ui, "多图对比与故障定位", "Chart comparison & fault localization")
        reveal(q("#cmpMode")); q("#cmpMode").select_option(value="labeled")
        _ds(q("#cmpDs"), "SKAB valve1-1 differenced"); page.wait_for_timeout(500)
        q("#cmpCols").select_option(value=DN); q("#cmpLabel").select_option(value="anomaly")
        q("#cmpPhase1").fill("399"); q("#cmpPhase1").dispatch_event("change")
        q("#cmpCalib").select_option(value="simulated")
        ui.note(f"第 {gi} 组：选多列后目标 ARL₀ = {q('#cmpTarget').input_value()}")
        q("#cmpTarget").fill("200"); q("#cmpTarget").dispatch_event("change")
        q("#cmpMode").scroll_into_view_if_needed(); ui.shot(f"比较设置-第{gi}组")
        click(q("#cmpRun"))
        for _ in range(300):                       # 等界面收到本组结果
            if len(jobs) >= gi:
                break
            page.wait_for_timeout(1000)
        ui.check(len(jobs) >= gi, "没有等到比较结果"); page.wait_for_timeout(4000)
        ui.check("err" not in (q("#cmpMsg").get_attribute("class") or ""), "比较报错：" + (q("#cmpMsg").text_content() or ""))
        _save(ui, jobs, f"比较_第{gi}组")
        (J / f"比较_第{gi}组_页面文字.txt").write_text(q("#cmpOut").inner_text(), encoding="utf-8")
        page.evaluate("window.scrollTo(0, 0)"); page.wait_for_timeout(400); ui.shot(f"比较结果-第{gi}组-窗口")
        _top(ui, "No significant difference"); ui.shot(f"比较结果-第{gi}组-从结论起")
        figs = q("#cmpOut .figure")
        ui.note(f"第 {gi} 组图数 {figs.count()}")
        for i in range(min(figs.count(), 10)):
            figs.nth(i).screenshot(path=str(OUT / "screenshots" / f"元素-比较{gi}-图{i + 1}.png"))
        _leak(ui, q("#cmpOut"), f"比较{gi}")
        q("#cmpOut").screenshot(path=str(OUT / "screenshots" / f"元素-比较{gi}-全部.png"))

    # 报警解释
    nav(ui, "可解释报警")
    reveal(q("#alDs")); _ds(q("#alDs"), "SKAB valve1-1 differenced"); page.wait_for_timeout(500)
    q("#alCols").select_option(value=DN)
    for i, v in (("alRef", "399"), ("alAfter", "572"), ("alArl0", "200")):
        q("#" + i).fill(v); q("#" + i).dispatch_event("change")
    q("#alMethod").select_option(value="t2"); q("#alLabel").select_option(value="anomaly")
    ui.shot("报警解释-设置")
    q("#alRun").click()
    expect(q("#alOut")).to_contain_text("MYT decomposition", timeout=300000); page.wait_for_timeout(2500)   # 算完后设置栏连同按钮一起收起，改为等结果出现
    ui.check("err" not in (q("#alMsg").get_attribute("class") or ""), "解释报错：" + (q("#alMsg").text_content() or ""))
    _save(ui, alarms, "报警解释")
    (J / "报警解释_页面文字.txt").write_text(q("#alOut").inner_text(), encoding="utf-8")
    page.evaluate("window.scrollTo(0, 0)"); page.wait_for_timeout(400); ui.shot("报警解释-窗口")
    _leak(ui, q("#alOut"), "报警解释")
    ui.shot("报警解释-整页", full_page=True)
    q("#alOut").screenshot(path=str(OUT / "screenshots" / "元素-报警解释-全部.png"))
    figs = q("#alOut .figure")
    for i in range(min(figs.count(), 8)):
        figs.nth(i).screenshot(path=str(OUT / "screenshots" / f"元素-报警-图{i + 1}.png"))
