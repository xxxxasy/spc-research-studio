"""数据中心“用代码处理数据”：在真实浏览器里写一段代码整理台账，结果存成新数据集。

台账（CSV）：件号、直径（毫米）。其中 4 行读数为 0（没测到），2 行小数点错了一位（读数是真值的 10 倍）。
代码：去掉读数为 0 的行，把大于 100 的读数除以 10，换成微米，再加一列 5 点移动平均。
检查：
- 提示里写生成 1 份新数据集；打印的文字和测试里自己用 numpy 算的一致（保留行数、改了几处）；
- 新数据集的预览表每行的数值和 numpy 算的一致，原来的台账行数不变；
- 运行记录里有这一次（你运行的、输入是台账、生成了新数据集），“放回代码框”能把代码和输入放回去，
  “下载成 .py 文件”下载的文件里是这段代码；
- 想读文件、import os 的代码被拦下，页面上说明原因，不生成数据集；
- “允许 AI 助手写代码处理数据”关掉以后刷新页面仍是关的，再打开。
中文、英文界面各一遍。
"""
from __future__ import annotations

import csv
import re

import numpy as np
import pytest
from playwright.sync_api import expect

from conftest import OUT
from helpers import click, tab, table_rows
from test_01_import import _import

EN = {"打开代码框": "Open the code editor", "代码": "Code", "新数据集名称前缀（可不填）": "Prefix for new dataset names (optional)",
      "运行代码": "Run code", "允许 AI 助手写代码处理数据": "Allow the AI assistant to write code to process data",
      "放回代码框": "Put back in the editor", "下载成 .py 文件": "Download as .py", "填入示例代码": "Insert example code"}

CODE = """d = data[0]
x = d["直径"]
keep = x != 0
y = x[keep]
fix = y > 100                      # 小数点错一位
y = np.where(fix, y / 10, y)
um = y * 1000
ma = np.convolve(um, np.ones(5) / 5, mode="same")
save_dataset("直径微米", {"件号": [p for p, k in zip(d["件号"], keep) if k], "直径_um": um, "移动平均": ma})
print("保留", int(keep.sum()), "行；改了", int(fix.sum()), "处")
"""


def L(lang, zh):
    return EN.get(zh, zh) if lang == "en" else zh


def _make(path, seed):
    rng = np.random.default_rng(seed)
    x = np.round(rng.normal(12.0, 0.02, 40), 4)
    x[[3, 11, 25, 33]] = 0.0
    x[[7, 20]] *= 10
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["件号", "直径"])
        for i, v in enumerate(x):
            w.writerow([f"P{i + 1:03d}", repr(float(v))])
    keep = x != 0
    y = x[keep]
    fix = y > 100
    y = np.where(fix, y / 10, y)
    um = y * 1000
    ma = np.convolve(um, np.ones(5) / 5, mode="same")
    return {"rows": int(keep.sum()), "fixed": int(fix.sum()), "um": um, "ma": ma,
            "ids": [f"P{i + 1:03d}" for i in range(40) if keep[i]]}


@pytest.mark.parametrize("lang", ["zh", "en"], indirect=True)
def test_code_cleans_a_ledger(ui, lang):
    """写代码去掉 0 读数、改正小数点错位、换成微米并加移动平均：新数据集的每个值和 numpy 一致，原数据不变"""
    d = OUT / "inputs"
    d.mkdir(parents=True, exist_ok=True)
    src = d / f"feat1_code_{lang}.csv"
    exp = _make(src, 21 if lang == "zh" else 22)
    name = f"E2E-代码台账-{lang}"
    _import(ui, src, name)
    ui.page.keyboard.press("Escape")
    t = tab(ui)
    box = t.locator("#dcPanel")
    summ = box.get_by_text(L(lang, "打开代码框"), exact=True)
    summ.scroll_into_view_if_needed()
    summ.click()
    cb = box.locator("#dcInputs label").filter(has_text=name).locator("input")
    expect(cb).to_be_visible(timeout=10000)
    cb.check()
    expect(box.locator("#dcOrder")).to_contain_text(f"data[0] = {name}")
    box.locator("#dcCode").fill(CODE)
    box.get_by_label(L(lang, "新数据集名称前缀（可不填）"), exact=True).fill(f"E2E-{lang}")
    ui.shot("代码框填好", full_page=True)
    click(box.get_by_role("button", name=L(lang, "运行代码"), exact=True))
    msg = box.locator("#dcMsg")
    expect(msg).to_contain_text(re.compile("1"), timeout=60000)
    expect(box.locator("#dcResult")).to_contain_text("保留", timeout=60000)
    ui.check("err" not in (msg.get_attribute("class") or ""), f"运行报错：{msg.inner_text()}")
    printed = box.locator("#dcResult pre").first.inner_text()
    ui.check(f"保留 {exp['rows']} 行；改了 {exp['fixed']} 处" in printed, f"打印的文字应为保留 {exp['rows']} 行、改了 {exp['fixed']} 处：{printed}")
    ui.shot("代码运行结果", full_page=True)

    # 新数据集的预览表
    new_name = f"E2E-{lang}：直径微米"
    pv = ui.page.locator("#dsPreview")
    expect(pv.locator("h2", has_text=new_name)).to_be_visible(timeout=20000)
    tbl = pv.locator(".dpx-table")
    expect(tbl).to_be_visible(timeout=20000)
    grid = table_rows(tbl)
    head = [re.sub(r"\s*[↕▲▼]\s*$", "", h) for h in grid[0]]
    col = {h: i for i, h in enumerate(head)}
    rows = grid[1:]
    for need in ("件号", "直径_um", "移动平均"):
        ui.check(need in col, f"预览表里没有列 {need}：{head}")
    shown = min(len(rows), exp["rows"])
    ui.check(shown >= 10, f"预览表至少应显示 10 行，实际 {len(rows)} 行")
    if all(n in col for n in ("件号", "直径_um", "移动平均")):
        for k in range(shown):
            r = rows[k]
            ui.check(r[col["件号"]] == exp["ids"][k], f"第 {k + 1} 行件号 {r[col['件号']]}，应为 {exp['ids'][k]}")
            # 预览表按 6 位有效数字显示：和 numpy 的值之差不超过显示的最后一位的一半
            for c, key in (("直径_um", "um"), ("移动平均", "ma")):
                txt = r[col[c]].strip()
                dec = len(txt.split(".")[1]) if "." in txt else 0
                ui.check(abs(float(txt) - exp[key][k]) <= 0.5 * 10 ** -dec + 1e-9,
                         f"第 {k + 1} 行{c}显示 {txt}，numpy 算得 {exp[key][k]:.4f}（按显示的位数四舍五入应一致）")
    lst = t.locator("#dsList")
    ui.check(lst.locator("tr").filter(has_text=new_name).filter(has_text=str(exp["rows"])).count() >= 1,
             f"数据集列表里应有 {new_name}（{exp['rows']} 行）")
    ui.check(lst.locator("tr").filter(has_text=name).filter(has_text="40").count() >= 1, "原来的台账（40 行）应还在列表里")

    # 运行记录：最新的一条是这次
    runs = box.locator("#dcRuns details.dc-run")
    expect(runs.first).to_be_visible(timeout=20000)
    first = runs.first
    ui.check(name in first.inner_text() and new_name in first.inner_text(), f"运行记录应写输入和生成的数据集：{first.inner_text()[:200]}")
    first.locator("summary").click()
    ui.check("save_dataset" in first.locator("pre.dc-code").inner_text(), "运行记录里应有代码原文")
    with ui.page.expect_download(timeout=30000) as dl:
        click(first.get_by_role("button", name=L(lang, "下载成 .py 文件"), exact=True))
    path = dl.value.path()
    text = open(path, encoding="utf-8").read() if path else ""
    ui.check("np.convolve(um, np.ones(5) / 5" in text and "def save_dataset" in text, "下载的 .py 文件里应有这段代码和 save_dataset")
    box.locator("#dcCode").fill("")
    cb.uncheck()
    click(first.get_by_role("button", name=L(lang, "放回代码框"), exact=True))
    ui.check(box.locator("#dcCode").input_value().strip() == CODE.strip(), "“放回代码框”应把代码放回去")
    ui.check(cb.is_checked(), "“放回代码框”应把当时的输入数据集勾上")

    # 想读文件、import os：被拦下，不生成数据集
    n_before = lst.locator("tr").count()
    box.locator("#dcCode").fill("import os\nprint(open('/etc/hosts').read())")
    click(box.get_by_role("button", name=L(lang, "运行代码"), exact=True))
    expect(box.locator("#dcResult .dc-err")).to_be_visible(timeout=60000)
    err = box.locator("#dcResult .dc-err").inner_text()
    ui.check("import os" in err and "open" in err, f"应说明不允许 import os、不允许 open：{err}")
    ui.check("err" in (msg.get_attribute("class") or ""), "出错时提示应标成错误")
    ui.check(lst.locator("tr").count() == n_before, "被拦下的代码不应生成数据集")
    ui.shot("被拦下的代码", full_page=True)

    # “允许 AI 助手写代码处理数据”：关掉以后刷新页面仍是关的，再打开
    allow = box.get_by_label(L(lang, "允许 AI 助手写代码处理数据"), exact=True)
    ui.check(allow.is_checked(), "默认应允许 AI 写代码处理数据")
    allow.uncheck()
    expect(msg).to_contain_text(re.compile("关掉|Turned off"), timeout=10000)
    ui.page.reload()
    t = tab(ui)
    box = t.locator("#dcPanel")
    box.get_by_text(L(lang, "打开代码框"), exact=True).click()
    allow = box.get_by_label(L(lang, "允许 AI 助手写代码处理数据"), exact=True)
    expect(allow).not_to_be_checked(timeout=10000)
    allow.check()
    expect(box.locator("#dcMsg")).to_contain_text(re.compile("可以写代码|may now write"), timeout=10000)
    if lang == "en":
        from helpers import cjk_leaks
        leaks = [x for x in cjk_leaks(box) if "E2E" not in x and "代码台账" not in x and "直径" not in x and "保留" not in x
                 and "件号" not in x and "save_dataset" not in x and "data[" not in x]
        ui.check(not leaks, f"英文界面的“用代码处理数据”里还有中文：{leaks[:8]}")
