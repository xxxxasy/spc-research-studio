"""feat3：放宽“多图对比·带故障标签的数据集”的规模上限（60 列、10 万行、行数 × 列数 500 万格）。

1. 33 列 × 21,000 行（超过以前的 20 列、2 万行）：监控列自动全选 33 列；“监控的数值列”下面出现规模提示（行数、列数、大约要算多久）；
   对比能做完，结果里写“数据较大 … 这次计算用了”；T² 的控制限是 χ²(33) 的 0.995 分位数 57.648（参数已知、正态时的精确值，表值），
   图上标的 h 与它一致；每段故障都检出。
2. 61 列：提示“超过上限”，点“开始对比”后服务器报“最多监控 60 列，现在选了 61 列”。
数据：独立标准正态；第一阶段 1000 行，之后每 1000 行里第 301–600 行为故障（x1–x3 偏移 +3），共 20 段。
"""
from __future__ import annotations

import csv
import re

import numpy as np
from playwright.sync_api import expect

from conftest import OUT
from g3_ui import import_csv, is_err, msg_text, pick_ds, select_multi, selected, wait_btn
from helpers import arl_subpage, click, reveal, select_by_text, tab

CHI2_33_995 = 57.648      # χ²₀.₀₀₅(33)：上侧 0.5% 分位数（卡方分布表）


def _write(path, p, n, seed, fault=True):
    rng = np.random.default_rng(seed)
    X = np.round(rng.standard_normal((n, p)), 3)
    lab = np.zeros(n, dtype=int)
    if fault:
        for a in range(1000, n, 1000):
            lo, hi = a + 300, min(a + 600, n)
            X[lo:hi, :3] += 3.0
            lab[lo:hi] = 1
    else:
        lab[n - 20:] = 1
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow([f"x{j + 1}" for j in range(p)] + ["fault"])
        for i in range(n):
            w.writerow(list(X[i]) + [lab[i]])
    return X, lab


def _two_charts(ui):
    """“单条路径与 ARL”页选多元预设，只留 T² 和 MEWMA（控制计算量）。"""
    arl_subpage(ui, "单条路径与 ARL", "Single path & ARL")
    t = tab(ui)
    select_by_text(t.get_by_label("预设场景", exact=True), "多元正态 p=3")
    ch = t.locator("#charts > .chart-item")
    reveal(ch.first.locator("select").first)
    while ch.count() > 2:
        ch.nth(ch.count() - 1).get_by_role("button", name=re.compile("删除")).click()


def test_feat3_labeled_33_columns_21000_rows(ui):
    """33 列 × 21,000 行：自动选 33 列、规模提示、能做完、T² 的 h = χ²(33) 0.995 分位数、每段都检出"""
    path = OUT / "inputs" / "feat3_33x21000.csv"
    _write(path, 33, 21000, 20261225)
    name = "E2E-feat3-33列"
    import_csv(ui, path, name)
    _two_charts(ui)
    arl_subpage(ui, "多图对比与故障定位", "Multi-chart comparison & fault localization")
    t = tab(ui)
    t.locator("#cmpMode").select_option("labeled")
    pick_ds(t.get_by_label("数据集", exact=True), name)
    cols = t.locator("#cmpCols")
    sc = selected(cols)
    ui.check(len(sc) == 33, f"监控列应自动全选 33 列（以前超过 20 列不自动选），实际选了 {len(sc)} 列")
    if len(sc) != 33:
        select_multi(cols, [f"x{j + 1}" for j in range(33)])
        cols.dispatch_event("change")
    note = t.get_by_role("status").filter(has_text="数据较大")
    expect(note).to_be_visible(timeout=10000)
    nt = note.inner_text()
    ui.check("21,000 行 × 33 列" in nt and "大约要算" in nt, f"规模提示应写行数、列数和大约用时，实际：{nt}")
    ui.shot("规模提示")
    run = t.get_by_role("button", name="开始对比", exact=True)
    msg, out = t.locator("#cmpMsg"), t.locator("#cmpOut")
    click(run)
    # 等结果出来（结果里的“这次计算用了”），不靠按钮恢复：上一次云端运行结果已画完、按钮却一直不可点，这里单独记下按钮的状态
    expect(out.get_by_text(re.compile("这次计算用了"))).to_be_visible(timeout=900000)
    ui.page.wait_for_timeout(1500)
    st = ui.page.evaluate("""() => { const b = document.getElementById('cmpRun');
        return {disabled: b.disabled, busy: b.getAttribute('aria-busy'), jobs: typeof JOB_RUNNING !== 'undefined' ? JOB_RUNNING.size : -1,
                msg: (document.getElementById('cmpMsg') || {}).textContent || ''}; }""")
    ui.check(not st["disabled"], f"结果出来后“开始对比”按钮应恢复可点，实际：{st}")
    ui.check(not is_err(msg), f"对比报错：{msg_text(msg)}")
    txt = out.inner_text()
    ui.check(re.search(r"数据较大（21,000 行 × 33 列），这次计算用了", txt) is not None, "结果里应写明数据较大和实际用时")
    ui.check("每 10 行取 1 点" in txt, "结果里应写明统计量曲线每 10 行取 1 点画出")
    hs = [float(v) for v in re.findall(r"h=([\d.]+)", out.locator("svg").first.text_content() or "")]
    ui.check(bool(hs) and abs(hs[0] - CHI2_33_995) < 0.1, f"T² 图上的 h 应为 χ²(33) 0.995 分位数 {CHI2_33_995}，图上是 {hs}")
    det = re.findall(r"(\d+)/(\d+)（", txt)
    ui.check(len(det) >= 2 and all(a == b == "20" for a, b in det[:2]), f"T²、MEWMA 都应检出 20/20 段，表里是 {det[:2]}")
    ui.shot("33 列结果", full_page=True)


def test_feat3_labeled_61_columns_rejected(ui):
    """61 列：提示超过上限；运行时服务器报“最多监控 60 列，现在选了 61 列”"""
    path = OUT / "inputs" / "feat3_61x400.csv"
    _write(path, 61, 400, 7, fault=False)
    name = "E2E-feat3-61列"
    import_csv(ui, path, name)
    _two_charts(ui)
    arl_subpage(ui, "多图对比与故障定位", "Multi-chart comparison & fault localization")
    t = tab(ui)
    t.locator("#cmpMode").select_option("labeled")
    pick_ds(t.get_by_label("数据集", exact=True), name)
    cols = t.locator("#cmpCols")
    ui.check(len(selected(cols)) != 61, "61 列超过上限，监控列不应自动全选 61 列")
    select_multi(cols, [f"x{j + 1}" for j in range(61)])
    cols.dispatch_event("change")
    note = t.get_by_role("status").filter(has_text="超过上限")
    expect(note).to_be_visible(timeout=10000)
    ui.check("最多监控 60 列（现在选了 61 列）" in note.inner_text(), f"提示应写明最多 60 列、选了 61 列，实际：{note.inner_text()}")
    run = t.get_by_role("button", name="开始对比", exact=True)
    msg = t.locator("#cmpMsg")
    click(run)
    wait_btn(run, 120)
    ui.check(is_err(msg) and "最多监控 60 列，现在选了 61 列" in msg_text(msg), f"应报“最多监控 60 列，现在选了 61 列”，实际：{msg_text(msg)}")
    ui.shot("61 列报错")
