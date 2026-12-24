"""主流程 e：导出。

导入数据 → 画 I-MR 图 → “＋ 加入报告” → 报告页导出 Word、导出网页文件 → 数据页导出 CSV →
右上角“项目文件 → 保存项目” → 导出项目页“导出全部（zip）”。
每个文件都检查真的下载下来、能打开（docx / zip 能解压、html 里有图、CSV 的数和原文件一致、项目文件是 JSON）。
最后在新的浏览器窗口里删掉这份数据集，再“项目文件 → 打开项目”把项目文件导回去：数据集和报告内容都回来。
"""
from __future__ import annotations

import csv
import io
import json
import re
import zipfile

import numpy as np
from playwright.sync_api import expect

from conftest import DOWNLOADS, OUT, open_ui
from data_files import make_cc_file, read_column
from helpers import choose_chart, panel, click, fill, ds_option, nav, select_by_text, tab
from test_02_control_charts import _import_cc


def _download(ui, click, label, timeout=60000):
    with ui.page.expect_download(timeout=timeout) as d:
        click()
    dl = d.value
    path = DOWNLOADS / f"{ui.name}--{label}--{dl.suggested_filename}"
    dl.save_as(str(path))
    ui.check(dl.failure() is None, f"{label}：下载失败 {dl.failure()}")
    ui.check(path.exists() and path.stat().st_size > 0, f"{label}：下载的文件是空的")
    return path


def test_export_report_csv_project(ui, browser, console):
    """导出 Word / 网页报告、CSV、项目文件和 zip，文件能打开；项目文件导回后数据集和报告都回来"""
    src = make_cc_file(OUT / "inputs")
    name = "E2E-导出-直径"
    _import_cc(ui, src, name)
    nav(ui, "质量控制图")
    t = tab(ui)
    cp = panel(t, "数据与控制图")
    select_by_text(cp.get_by_label("数据集", exact=True), ds_option(name))
    choose_chart(ui, cp, "I-MR")
    select_by_text(cp.get_by_label("数据列", exact=True), "直径")
    click(t.get_by_role("button", name="画控制图", exact=True))
    out = t.locator("#ccOut")
    expect(out.locator(".figure svg").first).to_be_visible(timeout=30000)
    add = t.get_by_role("button", name=re.compile("加入报告")).first
    expect(add).to_be_enabled()
    add.click()
    expect(t.get_by_role("button", name=re.compile("已加入报告"))).to_be_visible(timeout=10000)

    # 报告：Word 和网页文件
    nav(ui, "报告与项目")
    t = tab(ui)
    fill(t.get_by_label("报告标题"), "E2E 导出测试报告")
    docx = _download(ui, lambda: click(t.get_by_role("button", name="导出 Word", exact=True)), "报告Word", 120000)
    try:
        with zipfile.ZipFile(docx) as z:
            doc = z.read("word/document.xml").decode("utf-8")
            media = [n for n in z.namelist() if n.startswith("word/media/")]
        ui.check("E2E 导出测试报告" in doc, "Word 报告里没有报告标题")
        ui.check("I-MR" in doc or "直径" in doc, "Word 报告里没有加入的控制图结果文字")
        ui.check(len(media) >= 1, "Word 报告里没有图片")
    except zipfile.BadZipFile:
        ui.check(False, f"导出的 Word 文件打不开（不是有效的 docx）：{docx.name}")
    html = _download(ui, lambda: click(t.get_by_role("button", name="导出网页文件", exact=True)), "报告网页")
    h = html.read_text(encoding="utf-8", errors="replace")
    ui.check("E2E 导出测试报告" in h, "网页报告里没有报告标题")
    ui.check("<svg" in h or "<img" in h, "网页报告里没有图")
    ui.shot("报告页")

    # 数据：导出 CSV，数和原文件一致
    nav(ui, "数据")
    t = tab(ui)
    row = t.locator("#dsList tr").filter(has_text=name).first
    c = _download(ui, lambda: row.get_by_role("button", name="导出 CSV", exact=True).click(), "数据CSV")
    text = c.read_text(encoding="utf-8-sig")
    rows = list(csv.DictReader(io.StringIO(text)))
    ui.check(len(rows) == 100, f"导出的 CSV 有 {len(rows)} 行，应为 100")
    if rows and "直径" in rows[0]:
        got = np.array([float(r["直径"]) for r in rows])
        ui.check(np.allclose(got, read_column(src, "直径"), atol=1e-9), "导出的 CSV 里“直径”的数和原文件不一致")
    else:
        ui.check(False, f"导出的 CSV 没有“直径”列：{list(rows[0]) if rows else '空'}")

    # 项目文件：右上角“项目文件 → 保存项目”
    ui.page.get_by_role("button", name="项目文件").click()
    proj = _download(ui, lambda: ui.page.get_by_role("menuitem", name="保存项目").click(), "项目文件")
    try:
        pj = json.loads(proj.read_text(encoding="utf-8"))
        names = [d.get("name") for d in pj.get("datasets", [])]
        ui.check(name in names, f"项目文件里没有数据集 {name}：{names}")
        ui.check(len((pj.get("report") or {}).get("items", [])) >= 1, "项目文件里没有报告内容")
    except json.JSONDecodeError:
        ui.check(False, "项目文件不是有效的 JSON")
    expect(ui.page.get_by_text(re.compile("已保存项目："))).to_be_visible(timeout=10000)

    # 导出项目页：导出全部（zip）
    nav(ui, "导出项目")
    t = tab(ui)
    z = _download(ui, lambda: click(t.get_by_role("button", name="导出全部（zip）", exact=True)), "导出全部zip", 180000)
    try:
        with zipfile.ZipFile(z) as zz:
            nl = zz.namelist()
        ui.check(any(n.lower().endswith(".csv") for n in nl), f"zip 里没有数据 CSV：{nl[:30]}")
        ui.check(any(n.lower().endswith((".svg", ".png")) for n in nl), f"zip 里没有图：{nl[:30]}")
    except zipfile.BadZipFile:
        ui.check(False, "导出全部的 zip 打不开")
    ui.shot("导出项目页")

    # 新窗口：删掉数据集，再打开项目文件
    ui2 = open_ui(browser, console, "zh", ui.name + "-重新打开")
    try:
        nav(ui2, "数据")
        t2 = tab(ui2)
        rows2 = t2.locator("#dsList tr").filter(has_text=name)
        for _ in range(5):
            if not rows2.count():
                break
            rows2.first.get_by_role("button", name="删除", exact=True).click()
            ui2.page.wait_for_timeout(500)
        expect(t2.locator("#dsList").get_by_text(name, exact=True)).to_have_count(0, timeout=10000)
        ui2.page.get_by_role("button", name="项目文件").click()
        with ui2.page.expect_file_chooser() as fc:
            ui2.page.get_by_role("menuitem", name="打开项目").click()
        fc.value.set_files(str(proj))
        expect(ui2.page.get_by_text(re.compile("已打开项目：放回 \\d+ 份数据集"))).to_be_visible(timeout=30000)
        nav(ui2, "数据")
        expect(tab(ui2).locator("#dsList").get_by_text(name, exact=True).first).to_be_visible(timeout=15000)
        nav(ui2, "报告与项目")
        titles = tab(ui2).locator("input").evaluate_all("els => els.map(e => e.value || '')")   # 报告条目的标题在可编辑的输入框里
        ui2.check(any(v.startswith("质量控制图") for v in titles), f"打开项目后报告页里没有原来加入的控制图结果：{[v for v in titles if v][:5]}")
        ui2.shot("重新打开项目后")
    finally:
        ui.checks += [f"（重新打开的窗口）{c}" for c in ui2.checks]
        ui.problems += ui2.problems
        ui.shots += ui2.shots
        ui2.ctx.close()
