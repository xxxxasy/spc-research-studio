"""feat1：一次超过 8 张图时加图那一刻就提示；因果数据设计的结构方程模型当作多图对比的模拟过程。

1. （中文、英文）“单条路径与 ARL”页的“4. 控制图”：预设带 3 张图，点“＋ 加一个控制图”加到 9 张 → 马上出现
   “一次最多比较 8 张”的提示；删掉一张（剩 8 张）→ 提示消失。
2. （中文）多图对比 → 蒙特卡洛 → 模拟用的过程选“因果数据设计的因果模型”→ 模板“链式”（x1→x2→x3→x4，系数 0.8）→
   监控 4 个变量、故障加在 x2 上（过程故障、均值偏移）、δ = 1, 2 → 开始对比。
   核对：T² 的控制限 h 和 χ²₄ 的 1 − 1/ARL₀ 分位数一致；T² 的 ARL₁ 和非中心 χ² 的理论值一致
   （故障加在 x2 的方程里：创新只在 x2 上多了 δ 个噪声标准差，非中心参数 λ = δ²）；解读写明过程和故障加在哪。
"""
from __future__ import annotations

import math
import re

import pytest
from playwright.sync_api import expect

from helpers import arl_subpage, click, fill, find_table, num, reveal, select_by_text, tab, table_rows, wait_done


@pytest.mark.parametrize("lang", ["zh", "en"], indirect=True)
def test_more_than_eight_charts_warned_when_added(ui, lang):
    """加到第 9 张图时马上提示一次最多比较 8 张；删回 8 张提示消失"""
    arl_subpage(ui, "单条路径与 ARL", "Single path & ARL")
    t = tab(ui)
    select_by_text(t.get_by_label("预设场景" if lang == "zh" else "Preset scenario"), re.compile(r"独立正态 · 均值小偏移|i\.i\.d\. normal · small mean shift"))   # 新界面英文下预设名也译成英文
    box = t.locator("#charts")
    reveal(box.locator("select").first)
    items = box.locator(":scope > div")
    add = t.get_by_role("button", name=re.compile("加一个控制图" if lang == "zh" else "Add a chart"))
    hint = t.get_by_role("alert").filter(has_text=re.compile("一次最多比较 8 张" if lang == "zh" else "at most 8 can be compared"))
    while items.count() < 8:
        add.click()
    ui.check(hint.count() == 0, "只有 8 张图时不应出现超过上限的提示")
    add.click()
    expect(hint).to_be_visible(timeout=5000)
    txt = hint.inner_text()
    ui.check(("9 张" in txt) if lang == "zh" else ("9 charts" in txt), f"提示里应写现在有 9 张：{txt}")
    ui.shot("超过8张提示")
    items.last.get_by_role("button", name=re.compile("删除|Delete")).click()
    expect(hint).to_have_count(0, timeout=5000)
    ui.shot("删回8张")


def _gamma_q(a, x):
    lx = math.log(x)
    if abs(a - round(a)) < 1e-12:
        return sum(math.exp(-x + i * lx - math.lgamma(i + 1)) for i in range(int(round(a))))
    n = int(a - 0.5)
    s = math.erfc(math.sqrt(x))
    for i in range(1, n + 1):
        s += math.exp(-x + (i - 0.5) * lx - math.lgamma(i + 0.5))
    return min(1.0, s)


def chi2_sf(h, k):
    return _gamma_q(k / 2, h / 2)


def ncx2_sf(h, k, lam):
    tot, w = 0.0, math.exp(-lam / 2)
    for j in range(120):
        tot += w * chi2_sf(h, k + 2 * j)
        w *= (lam / 2) / (j + 1)
    return tot


def chi2_ppf(p, k):
    lo, hi = 0.0, 200.0
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        lo, hi = (mid, hi) if 1 - chi2_sf(mid, k) < p else (lo, mid)
    return 0.5 * (lo + hi)


def test_causal_model_as_simulated_process(ui):
    """因果模型（链式模板）当作模拟过程：T² 的 h 与 χ² 分位数、ARL₁ 与非中心 χ² 理论值一致，解读写明故障加在 x2 上"""
    arl_subpage(ui, "单条路径与 ARL", "Single path & ARL")
    t = tab(ui)
    select_by_text(t.get_by_label("预设场景"), "多元正态 p=3 · 均值偏移")       # T²、MEWMA、MCUSUM、MC1
    target = num(t.get_by_label(re.compile("^目标在控 ARL₀")).input_value())
    arl_subpage(ui, "多图对比与故障定位", "Multi-chart comparison & fault localization")
    t = tab(ui)
    t.locator("#cmpMode").select_option(value="simulation")
    t.get_by_label("模拟用的过程").select_option(value="causal")
    cb = t.locator("#cmpCausalBox")
    model = cb.get_by_label("因果模型", exact=True)
    expect(model).to_be_visible()
    select_by_text(model, "模板：链式")
    cols = cb.get_by_label("监控的变量（可多选）")
    expect(cols.locator("option")).to_have_count(4, timeout=15000)
    cols.select_option(value=["x1", "x2", "x3", "x4"])
    cb.get_by_label("故障加在哪个变量上（根因）").select_option(value="x2")
    cb.get_by_label("故障类型", exact=True).select_option(value="mean_shift")
    cb.get_by_label("故障方式").select_option(value="propagate")
    fill(t.get_by_label("偏移量（逗号分隔）"), "1, 2")
    summ = t.locator("#cmpCharts").inner_text()
    ui.check("因果模型" in summ and "x2" in summ, f"上方摘要应写过程是因果模型、故障加在 x2：{summ}")
    ui.shot("因果模型过程设置", full_page=True)
    btn = t.get_by_role("button", name="开始对比", exact=True)
    click(btn)
    wait_done(btn, 900)
    msg = t.locator("#cmpMsg")
    if not ui.check("err" not in (msg.get_attribute("class") or ""), f"对比报错：{msg.inner_text()}"):
        return
    out = t.locator("#cmpOut")
    expect(out.locator("table").first).to_be_visible(timeout=60000)
    ui.shot("因果模型过程结果", full_page=True)
    ic = table_rows(find_table(out, "控制图", "控制限 h"))
    head = ic[0]
    t2 = next((r for r in ic[1:] if r[0].startswith(("T²", "Hotelling"))), None)
    if not ui.check(t2 is not None, f"结果里没有 T² 图：{[r[0] for r in ic[1:]]}"):
        return
    h = num(t2[head.index("控制限 h")])
    want_h = chi2_ppf(1 - 1 / target, 4)
    ui.check(abs(h - want_h) < 0.5, f"T² 的控制限 h = {h}，χ²₄ 的 1 − 1/{target:g} 分位数 = {want_h:.3f}")
    # 新界面把每个偏移的完整表收在“完整数字……”折叠区里：像用户一样先点开
    more = out.locator("details", has=ui.page.locator("summary", has_text=re.compile("完整数字|Full numbers")))
    if more.count() and not more.first.evaluate("d => d.open"):
        more.first.locator("summary").first.click()
    for d in (1, 2):
        hh = out.get_by_role("heading", name=f"δ = {d}", exact=True)
        if not ui.check(hh.count() > 0, f"没有 δ = {d} 的结果表"):
            continue
        tb = hh.first.locator("xpath=following::table[1]")   # 新界面的表外面包了一层可横向滚动的框，不再是标题的兄弟节点
        rows = table_rows(tb)
        r = next((x for x in rows[1:] if re.sub(r"^★\s*", "", x[0]).startswith(("T²", "Hotelling"))), None)
        if not ui.check(r is not None, f"δ = {d} 的表里没有 T²"):
            continue
        cell = r[1]
        arl, se = num(cell), (num(cell.split("±")[1]) if "±" in cell else 0.0)
        want = 1 / ncx2_sf(h, 4, d * d)
        ui.check(abs(arl - want) <= 4 * se + 0.03 * want, f"δ = {d}：T² 的 ARL₁ = {cell}，非中心 χ²₄(λ = {d * d}) 的理论值 {want:.2f}")
    txt = out.text_content()
    ui.check("故障「均值偏移」加在 x2 上" in txt, "解读的“检查”里应写明故障加在 x2 上")
    ui.check("因果模型" in txt, "结果里应写明过程是因果模型")
