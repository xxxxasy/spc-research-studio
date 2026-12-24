"""主流程 c：仿真比较（ARL 实验）。

“单条路径与 ARL”分页：预设“独立正态 · 均值小偏移”（Shewhart、EWMA λ=0.1、CUSUM k=0.5 三张图），
目标 ARL₀ = 370，运行蒙特卡洛 → 结果表里每张图的验证 ARL₀ 在通过带内、状态“达标”；
控制限 h 和文献值对照：Shewhart 3σ 的 ARL₀ = 1/(2Φ(−3)) ≈ 370.4；EWMA λ=0.1 稳态限 L ≈ 2.70
（Lucas & Saccucci 1990）；CUSUM k=0.5 在 ARL₀≈370 时 h ≈ 4.77（Montgomery 第 9 章；Siegmund 近似）；
Shewhart 的验证 ARL₀ 还和按显示的 h 精确算的 1/(2Φ(−h)) 对照（差不超过 4 倍蒙特卡洛标准误）。
“ARL₀ 校准与偏移扫描”分页：一键校准并扫描 → 校准表全部“通过”、ARL 曲线图画出来。
"""
from __future__ import annotations

import math
import re

from playwright.sync_api import expect

from helpers import reveal, click, fill, arl_subpage, find_table, num, select_by_text, tab, table_rows, wait_done

LIT_H = {"Shewhart": (3.0, 0.07), "EWMA": (2.70, 0.08), "CUSUM": (4.77, 0.12)}


def _phi_upper(h):
    return 0.5 * math.erfc(h / math.sqrt(2))


def test_arl_compare_same_arl0(ui):
    """三张图在同一 ARL₀ = 370 下校准比较：结果表、ARL₀ 在容差内、控制限与文献值一致；偏移扫描出表和图"""
    arl_subpage(ui, "单条路径与 ARL", "Single path & ARL")
    t = tab(ui)
    select_by_text(t.get_by_label("预设场景"), "独立正态 · 均值小偏移")
    charts_box = t.locator("#charts")
    reveal(charts_box.locator("select").first)      # “4. 控制图”面板默认收起：像用户一样点“展开”
    expect(charts_box.locator("select").first).to_be_visible()
    rows = charts_box.locator(":scope > div")
    ui.check(rows.count() == 3, f"预设场景应带 3 张控制图，实际 {rows.count()} 张")
    fill(t.get_by_label(re.compile("^目标在控 ARL₀")), "370")
    fill(t.get_by_label("偏移量 δ（逗号分隔）"), "0.5, 1")
    select_by_text(t.get_by_label("精度", exact=True), "标准")
    btn = t.get_by_role("button", name="运行蒙特卡洛", exact=True)
    click(btn)
    wait_done(btn, 240)
    out = t.locator("#arlOut")
    expect(out.locator("table").first).to_be_visible(timeout=60000)
    msg = t.locator("#arlMsg")
    ui.check("err" not in (msg.get_attribute("class") or ""), f"蒙特卡洛报错：{msg.inner_text()}")
    tbl = find_table(out, "控制图", "验证 ARL₀", "状态")
    rows = table_rows(tbl)
    head = rows[0]
    i_h, i_a, i_s = head.index("h"), head.index("验证 ARL₀"), head.index("状态")
    ui.shot("蒙特卡洛ARL表")
    seen = set()
    for r in rows[1:]:
        name, h = r[0], num(r[i_h])
        a_txt = r[i_a]
        arl0 = num(a_txt)
        se = num(a_txt.split("±")[1]) if "±" in a_txt else 0.0
        band = re.search(r"±\s*([\d.]+)", r[i_s])
        band = float(band.group(1)) if band else max(0.05 * 370, 3 * se)
        ui.check("达标" in r[i_s], f"{name}：ARL₀ 状态“{r[i_s]}”，应为达标")
        ui.check(abs(arl0 - 370) <= band, f"{name}：验证 ARL₀ = {arl0}，离目标 370 超出通过带 ±{band}")
        for k, (lit, tol) in LIT_H.items():
            if name.startswith(k):
                seen.add(k)
                ui.check(abs(h - lit) <= tol, f"{name}：控制限 h = {h}，文献值约 {lit}（容差 ±{tol}）")
                if k == "Shewhart":
                    exact = 1 / (2 * _phi_upper(h))
                    ui.check(abs(arl0 - exact) <= 4 * max(se, 1.0),
                             f"Shewhart：h = {h} 时精确 ARL₀ = {exact:.1f}，表里验证 ARL₀ = {arl0} ± {se}，差超过 4 倍标准误")
    ui.check(seen == set(LIT_H), f"结果表里应有 Shewhart、EWMA、CUSUM 三行，实际：{[r[0] for r in rows[1:]]}")
    # 失控 ARL：δ 越大越快；小偏移下 EWMA / CUSUM 比 Shewhart 快
    di = [i for i, h in enumerate(head) if h.startswith("δ=")]
    by = {r[0].split("(")[0].split("（")[0]: [num(r[i]) for i in di] for r in rows[1:]}
    for k, v in by.items():
        ui.check(all(a >= b for a, b in zip(v, v[1:])), f"{k}：失控 ARL 随 δ 增大应变小，实际 {v}")
    sh = next((v for k, v in by.items() if k.startswith("Shewhart")), None)
    ew = next((v for k, v in by.items() if k.startswith("EWMA")), None)
    if sh and ew:
        ui.check(ew[0] < sh[0], f"δ=0.5 时 EWMA 的 CED（{ew[0]}）应明显小于 Shewhart（{sh[0]}）")

    # 偏移扫描分页：同一套设置，一键校准并扫描
    arl_subpage(ui, "ARL₀ 校准与偏移扫描", "ARL₀ calibration & shift sweep")
    t = tab(ui)
    fill(t.get_by_label("目标 ARL₀（单变量 370、多元 200）"), "370")
    run = t.get_by_role("button", name="一键校准并扫描", exact=True)
    click(run)
    wait_done(run, 400)
    out = t.locator("#swOut")
    expect(out.locator(".figure svg").first).to_be_visible(timeout=60000)
    cal = find_table(out, "控制图", "控制限 h", "最终独立验证 ARL₀")
    crow = table_rows(cal)
    for r in crow[1:]:
        ui.check("通过" in r[3] and "未通过" not in r[3], f"扫描页校准：{r[0]} 的结果“{r[3]}”，应为通过")
        a = num(r[2])
        ui.check(abs(a - 370) <= 0.1 * 370, f"扫描页校准：{r[0]} 的 ARL₀ = {a}，离 370 超过 10%")
    ui.check(len(crow) - 1 == 3, f"扫描页校准表应有 3 张图，实际 {len(crow) - 1}")
    ui.shot("偏移扫描", full_page=True)
