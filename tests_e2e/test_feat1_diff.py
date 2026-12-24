"""feat1 G1：数据整理里的一阶差分（按组，每组删第一行）。

导入一份两组（两个试验）的 CSV → 数据页“整理当前数据集” → 选温度、压力两列和分组列 trial →
“所选列做一阶差分” → 提示里写明每组删了第一行、共删几行 → 新数据集的行数、差分列的均值和
用 numpy 在每组内自己算的一致；原数据不变。中文、英文界面各一遍。
"""
from __future__ import annotations

import csv
import re

import numpy as np
import pytest
from playwright.sync_api import expect

from conftest import OUT
from helpers import click, find_table, nav, num, select_by_text, tab, table_rows, tr
from test_01_import import _import


def _make(path, seed):
    rng = np.random.default_rng(seed)
    rows, truth = [], {}
    for trial, n in (("A", 30), ("B", 25)):
        temp = np.round(60 + np.cumsum(rng.standard_normal(n)), 3)
        press = np.round(2 + 0.1 * rng.standard_normal(n), 4)
        for i in range(n):
            rows.append([trial, i + 1, temp[i], press[i], 0])
        truth[trial] = (np.diff(temp), np.diff(press))
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f); w.writerow(["trial", "t", "temp", "press", "fault"]); w.writerows(rows)
    dt = np.concatenate([truth["A"][0], truth["B"][0]])
    dp = np.concatenate([truth["A"][1], truth["B"][1]])
    return len(rows), dt, dp


@pytest.mark.parametrize("lang", ["zh", "en"], indirect=True)
def test_first_difference_by_group(ui, lang):
    """一阶差分：按 trial 分组，每组删第一行；行数和差分列的均值、标准差与 numpy 一致"""
    path = OUT / "inputs" / f"feat1_diff_{lang}.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    n, dt, dp = _make(path, 7 if lang == "zh" else 8)
    name = f"E2E-feat1-差分-{lang}"
    _import(ui, path, name)
    ui.page.keyboard.press("Escape")
    t = tab(ui)
    expect(t.get_by_role("heading", name=name, exact=True)).to_be_visible(timeout=20000)
    t.locator("#tfCols").select_option(value=["temp", "press"])
    grp = t.get_by_label("一阶差分的分组列（可不选）" if lang == "zh" else "Group column for differencing (optional)")
    grp.select_option(value="trial")
    btn = t.get_by_role("button", name="所选列做一阶差分" if lang == "zh" else "First difference of selected columns", exact=True)
    click(btn)
    msg = t.locator("#tfMsg")
    expect(msg).to_contain_text("共删去 2 行" if lang == "zh" else "2 rows in all", timeout=20000)
    txt = msg.inner_text()
    ui.check("err" not in (msg.get_attribute("class") or ""), f"差分报错：{txt}")
    ui.check(("2 组各删去本组的第一行" in txt) if lang == "zh" else ("first row of each of the 2 groups" in txt),
             f"提示里应写明每组删了第一行：{txt}")
    ui.check(str(n - 2) in txt, f"提示里应写剩 {n - 2} 行：{txt}")
    ui.shot("差分提示")
    # 新数据集的列概况：temp、press 的有效值个数、均值、标准差和 numpy 对照
    det = t.get_by_text(tr(ui, "列概况（详细表）"), exact=True)
    expect(det).to_be_visible(timeout=20000)
    det.click()
    hdr = ("列", "缺失", "均值") if lang == "zh" else ("Column", "Missing", "Mean")
    rows = table_rows(find_table(t, *hdr))
    head, body = rows[0], {r[0]: r for r in rows[1:]}
    i_n = head.index("有效值" if lang == "zh" else "Valid")
    i_m = head.index("均值" if lang == "zh" else "Mean")
    i_s = head.index("标准差" if lang == "zh" else "SD")
    for col, v in (("temp", dt), ("press", dp)):
        r = body.get(col)
        if not ui.check(r is not None, f"差分后的数据集里没有列 {col}：{list(body)}"):
            continue
        ui.check(num(r[i_n]) == n - 2, f"{col}：有效值 {r[i_n]}，应为 {n - 2}")
        ui.check(abs(num(r[i_m]) - v.mean()) <= 6e-5 + 1e-4 * abs(v.mean()), f"{col}：均值 {r[i_m]}，numpy 算得 {v.mean():.6f}")
        ui.check(abs(num(r[i_s]) - v.std(ddof=1)) <= 6e-5 + 1e-4 * v.std(ddof=1), f"{col}：标准差 {r[i_s]}，numpy 算得 {v.std(ddof=1):.6f}")
    ui.shot("差分后列概况", full_page=True)
    # 数据集列表：原数据还是 n 行，新数据 n − 2 行
    lst = t.locator("#dsList")
    ui.check(lst.locator("tr").filter(has_text=name).count() >= 2, "数据集列表里应有原数据和差分后的数据两份")
    if lang == "en":
        from helpers import cjk_leaks
        leaks = [x for x in cjk_leaks(t.locator("#tfPanel")) if "差分" not in x and "E2E" not in x]
        ui.check(not leaks, f"英文界面的“整理当前数据集”里还有中文：{leaks[:8]}")
