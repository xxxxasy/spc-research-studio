"""主流程 b：质量控制图。

导入一份 100 个直径观测的 CSV → 质量控制图页选数据集和列 → 画 I-MR、X̄-R（每 5 行一个子组）、EWMA、CUSUM →
读图上标出的 CL / UCL / LCL 数字，和测试里用 numpy 按教科书公式（Montgomery《统计质量控制导论》第 6、9 章，
常数 d₂、A₂、D₃、D₄ 取教材附表）独立算的值对照 → 换数据集后旧结果要变灰、标“旧结果”。
"""
from __future__ import annotations

import re

import numpy as np
import pytest
from playwright.sync_api import expect

from conftest import OUT
from data_files import make_cc_file, read_column
from helpers import choose_chart, panel, click, fill, ds_option, nav, select_by_text, tab, tr, wait_done
from test_01_import import _dialog

# 教材附表（Montgomery, Introduction to Statistical Quality Control, Appendix VI）
D2 = {2: 1.128, 5: 2.326}
A2 = {5: 0.577}
D3 = {2: 0.0, 5: 0.0}
D4 = {2: 3.267, 5: 2.114}


def expected_limits(x: np.ndarray):
    """按教科书公式独立计算四种图的 CL / UCL / LCL（σ 用移动极差或平均极差估计，全部数据当第一阶段）。"""
    mr = np.abs(np.diff(x))
    mrbar = mr.mean()
    sig_i = mrbar / D2[2]
    xbar = x.mean()
    out = {}
    out["imr"] = [{"CL": xbar, "UCL": xbar + 3 * sig_i, "LCL": xbar - 3 * sig_i},
                  {"CL": mrbar, "UCL": D4[2] * mrbar, "LCL": D3[2] * mrbar}]
    g = x.reshape(-1, 5)
    xb, rb = g.mean(axis=1).mean(), (g.max(axis=1) - g.min(axis=1)).mean()
    out["xbar_r"] = [{"CL": xb, "UCL": xb + A2[5] * rb, "LCL": xb - A2[5] * rb},
                     {"CL": rb, "UCL": D4[5] * rb, "LCL": D3[5] * rb}]
    lam, L, n = 0.2, 3.0, len(x)
    w = L * sig_i * np.sqrt(lam / (2 - lam) * (1 - (1 - lam) ** (2 * n)))   # 最后一个点的时变限
    out["ewma"] = [{"CL": xbar, "UCL": xbar + w, "LCL": xbar - w}]
    k, h = 0.5, 4.0
    out["cusum"] = [{"CL": 0.0, "UCL": h * sig_i, "LCL": -h * sig_i}]
    return out


def read_figures(out):
    """结果区里每张图：标题和图上标出的 CL / UCL / LCL 数字（按屏幕上显示的文字读）。"""
    return out.evaluate("""o => [...o.querySelectorAll('.figure')].map(f => {
        const t = (f.querySelector('.ftitle') || {}).textContent || '';
        const lab = {};
        f.querySelectorAll('svg text').forEach(s => { const m = (s.textContent || '').match(/^(UCL|LCL|CL)=([-−]?[\\d.]+(?:e[-+]?\\d+)?)/);
          if (m) lab[m[1]] = parseFloat(m[2].replace('−', '-')); });
        return { title: t.trim(), labels: lab }; })""")


CHARTS = [  # (键, 选项文字开头, 子组方式)
    ("imr", "I-MR", None),
    ("xbar_r", "X̄-R", ("每几行一个子组", "Rows per subgroup")),
    ("ewma", "EWMA", ("不分子组（单值）", "No subgroups (individuals)")),
    ("cusum", "CUSUM", ("不分子组（单值）", "No subgroups (individuals)")),
]


def _import_cc(ui, path, name):
    nav(ui, "数据")
    tab(ui).get_by_role("button", name=tr(ui, "导入文件")).click()
    dlg = _dialog(ui)
    dlg.locator("input[type=file]").set_input_files(str(path))
    fill(dlg.get_by_label(tr(ui, "数据集名称（可不填）")), name)
    dlg.get_by_role("button", name=tr(ui, "导入为数据集")).click()
    expect(dlg.get_by_text(re.compile(("已导入“" if ui.lang == "zh" else "Imported “") + re.escape(name)))).to_be_visible(timeout=30000)
    ui.page.keyboard.press("Escape")
    expect(dlg).to_be_hidden()


@pytest.mark.parametrize("lang", ["zh", "en"], indirect=True)
def test_control_charts_limits_and_stale(ui, lang):
    """I-MR / X̄-R / EWMA / CUSUM 的控制限与教科书公式一致；换数据集后旧结果变灰并提示过期"""
    path = make_cc_file(OUT / "inputs")
    x = read_column(path, "直径")
    exp = expected_limits(x)
    name = f"E2E-{lang}-直径"
    _import_cc(ui, path, name)
    other = f"E2E-{lang}-直径-另一份"
    _import_cc(ui, path, other)

    nav(ui, "质量控制图")
    t = tab(ui)
    out = t.locator("#ccOut")
    cp = panel(t, "Data and chart" if lang == "en" else "数据与控制图")
    select_by_text(cp.get_by_label(tr(ui, "数据集"), exact=True), ds_option(name))
    for key, opt, sub in CHARTS:
        choose_chart(ui, cp, opt)
        select_by_text(cp.get_by_label(tr(ui, "数据列"), exact=True), "直径")
        if sub:
            select_by_text(cp.get_by_label(tr(ui, "子组"), exact=True), sub[1] if lang == "en" else sub[0], exact=True)
        if key == "xbar_r":
            fill(cp.get_by_label(tr(ui, "子组大小"), exact=True), "5")
        btn = t.get_by_role("button", name=tr(ui, "画控制图"), exact=True)
        click(btn)
        wait_done(btn, 60)
        expect(out.locator(".figure").first).to_be_visible(timeout=30000)
        err = t.locator("#ccMsg")
        if "err" in (err.get_attribute("class") or ""):
            ui.check(False, f"{key}：画图报错：{err.inner_text()}")
            continue
        figs = read_figures(out)
        ui.shot(f"控制图-{key}")
        want = exp[key]
        if not ui.check(len(figs) >= len(want), f"{key}：应有 {len(want)} 张图，结果区只有 {len(figs)} 张：{figs}"):
            continue
        for j, w in enumerate(want):
            got = figs[j]["labels"]
            half = abs(w["UCL"] - w["CL"]) or 1.0
            for lab in ("CL", "UCL", "LCL"):
                if lab not in got:
                    if not (lab == "LCL" and w["LCL"] == 0.0):   # 极差图 LCL = 0 时可以不标
                        ui.check(False, f"{key} 第 {j + 1} 张图（{figs[j]['title']}）上没有标出 {lab}")
                    continue
                tol = 0.003 * half + 2e-4
                ui.check(abs(got[lab] - w[lab]) <= tol,
                         f"{key} 第 {j + 1} 张图（{figs[j]['title']}）：{lab} 显示 {got[lab]}，教科书公式算得 {w[lab]:.5f}（容差 {tol:.5f}）")

    # 换数据集：先关掉“自动重算”（开着时会马上自动重画，旧结果只闪一下），旧结果要变灰、写“旧结果”，“加入报告”不可点
    auto = t.get_by_label("自动重算" if lang == "zh" else "Auto-recalculate")
    if auto.count() and auto.first.is_checked():
        auto.first.uncheck()
    stale_txt = "旧结果：参数已改，尚未重算。" if lang == "zh" else "Old result: the settings have changed"
    select_by_text(cp.get_by_label(tr(ui, "数据集"), exact=True), ds_option(other))
    note = t.get_by_role("status").filter(has_text=stale_txt)
    ui.check(note.count() > 0 and note.first.is_visible(), "换数据集后结果上方没有出现“旧结果：参数已改，尚未重算。”")
    dimmed = out.evaluate("o => o.classList.contains('rs-stale') || parseFloat(getComputedStyle(o).opacity) < 1 || getComputedStyle(o).filter !== 'none'")
    ui.check(bool(dimmed), "换数据集后旧结果没有变灰")
    add = t.get_by_role("button", name=tr(ui, "加入报告"))
    if add.count():
        ui.check(add.first.is_disabled(), "结果已过期，“加入报告”按钮仍然可点")
    ui.page.wait_for_timeout(1500)     # 等一会儿：关了自动重算，旧结果标记要一直在
    ui.check(note.count() > 0 and note.first.is_visible(), "换数据集 1.5 秒后“旧结果”提示不见了（关了自动重算也被自动重画？）")
    ui.shot("换数据集后-旧结果")
    # 再打开“自动重算”：改了参数应自动重画，“旧结果”提示消失、结果标题写新数据集
    if auto.count():
        auto.first.check()
        select_by_text(cp.get_by_label(tr(ui, "数据集"), exact=True), ds_option(name))
        expect(t.get_by_role("status").filter(has_text=stale_txt)).to_be_hidden(timeout=20000)
        ui.shot("自动重算后")
    if lang == "en":
        from helpers import cjk_leaks
        leaks = [s for s in cjk_leaks(t) if "直径" not in s and "零件号" not in s and "E2E" not in s]
        ui.check(not leaks, f"英文界面的控制图页里还有中文：{leaks[:8]}")
