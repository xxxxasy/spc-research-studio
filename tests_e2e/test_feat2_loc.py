"""feat2-loc：多图对比的故障定位比较（首位 / 前三位、网络变量贡献）和因果数据设计的多个故障。

1. （中文）“模拟”页选 MEWMA 和自定义神经网络图 → 多图对比 → 因果模型（链式 x1→x2→x3→x4，系数 0.8）当过程，
   故障加在 x2（过程故障、均值偏移 δ = 2、τ = 50）→ 开始对比。看到“定位方法比较：首位 / 前三位正确率”表，三种方法
   （条件排序、边际排序、网络变量贡献）并排；原定位表多出“前三位正确率”一列，和方法表的条件排序一致。
   独立核对：链式模型里 x2 均值偏移时 Σ⁻¹Δ ∝ (−0.8, 1, 0, 0)，条件排序的长期得分只在 x1、x2 上不为 0，
   所以条件排序的前三位正确率应接近 100%，首位明显高于随机猜的 25%。
2. （中文）因果数据设计页：链式模板（故障 1：x2 均值偏移 τ = 150）→ “＋ 再加一个故障” → 故障 2：x4 传感器故障
   均值偏移 δ = 3、τ = 300 → 图上 x2、x4 都标成根因，预览说明写两个故障 → 生成数据集 → 导出 CSV 用 numpy 核对：
   fault、root_cause（“x2” / “x2,x4”）、affected，回归看 x2 在 150 起多出 ≈ 2、x4 在 300 起多出 ≈ 3。
   坏输入：再加一个故障但根因留空 → 生成时提示“故障 3 还没有选根因变量”；加到 10 个故障按钮变灰，删掉一个恢复。
   再用这份数据做带标签对比（故障变量列 root_cause）：每段故障报警时的前三名和各方法正确率表出现。
3. （英文）因果数据设计页“＋ Add another fault”：新故障的表单是英文，没有露出中文。
"""
from __future__ import annotations

import re

import numpy as np
import pytest
from playwright.sync_api import expect

from g1_support import export_dataset_csv, read_csv_text
from helpers import (arl_subpage, cjk_leaks, click, ds_option, fill, find_table, num, reveal, select_by_text, tab,
                     table_rows, wait_done)



def _charts(t):
    return t.locator("#charts > .chart-item")


def _set_charts(t, kinds):
    rows = _charts(t)
    reveal(rows.first.locator("select").first)
    while rows.count() < len(kinds):
        t.get_by_role("button", name=re.compile("加一个控制图")).click()
    while rows.count() > len(kinds):
        rows.nth(rows.count() - 1).get_by_role("button", name=re.compile("删除|Delete|Remove")).click()
    for i, k in enumerate(kinds):
        rows.nth(i).locator("select").first.select_option(k)


def _go_causal(ui):
    ui.page.locator(".sidebar button[data-tab='causal']:visible").first.click()
    expect(ui.page.locator("#tab-causal")).to_be_visible()
    for sel in ("#causalTpl", "#causalGraph", "#causalRoot"):
        reveal(ui.page.locator(sel))
    tg = ui.page.locator("#tab-causal .pu-toggle[aria-expanded='false']:visible")
    for _ in range(6):
        if not tg.count():
            break
        tg.first.click()
        ui.page.wait_for_timeout(200)
    expect(ui.page.locator("#causalGraph g.cnode").first).to_be_visible(timeout=20000)


def _ols(y, X):
    X = np.column_stack([np.ones(len(y))] + list(X))
    b, *_ = np.linalg.lstsq(X, y, rcond=None)
    return b


def test_compare_localization_methods_top3(ui):
    """多图对比：三种定位方法（含网络变量贡献）在同一报警上并排给出首位 / 前三位正确率"""
    arl_subpage(ui, "单条路径与 ARL", "Single path & ARL")
    t = tab(ui)
    select_by_text(t.get_by_label("预设场景"), "多元正态 p=3 · 均值偏移")
    _set_charts(t, ["lib:mewma", "lib:nn_custom"])
    arl_subpage(ui, "多图对比与故障定位", "Chart comparison & fault localization")
    t = tab(ui)
    t.locator("#cmpMode").select_option(value="simulation")
    t.get_by_label("模拟用的过程").select_option(value="causal")
    cb = t.locator("#cmpCausalBox")
    select_by_text(cb.get_by_label("因果模型", exact=True), "模板：链式")
    cols = cb.get_by_label("监控的变量（可多选）")
    expect(cols.locator("option")).to_have_count(4, timeout=15000)
    cols.select_option(value=["x1", "x2", "x3", "x4"])
    cb.get_by_label("故障加在哪个变量上（根因）").select_option(value="x2")
    cb.get_by_label("故障类型", exact=True).select_option(value="mean_shift")
    cb.get_by_label("故障方式").select_option(value="propagate")
    fill(cb.get_by_label("τ（第几个点开始）"), "50")      # 故障前会有一些误报：这些路径不用于定位
    fill(t.get_by_label("偏移量（逗号分隔）"), "2")
    lb = t.get_by_label("故障定位用的路径数")
    ui.check(lb.is_visible(), "因果模型过程监控 4 个变量时应能设置“故障定位用的路径数”")
    fill(lb, "100")
    meth = t.get_by_label("定位方法", exact=True)
    opts = [o.strip() for o in meth.locator("option").all_text_contents()]
    ui.check(any("网络变量贡献" in o for o in opts), f"定位方法下拉框里应有“网络变量贡献”：{opts}")
    select_by_text(meth, "条件标准化")
    btn = t.get_by_role("button", name="开始对比", exact=True)
    click(btn)
    wait_done(btn, 1500)
    msg = t.locator("#cmpMsg")
    if not ui.check("err" not in (msg.get_attribute("class") or ""), f"对比报错：{msg.inner_text()}"):
        return
    out = t.locator("#cmpOut")
    h = out.get_by_role("heading", name="定位方法比较：首位 / 前三位正确率")
    expect(h).to_be_visible(timeout=60000)
    h.scroll_into_view_if_needed()
    ui.shot("定位方法比较")
    tb = find_table(out, "报警的图", "定位方法", "首位正确率", "前三位正确率")
    rows = table_rows(tb)
    head = rows[0]
    ic, ia, im, i1, i3 = (head.index(x) for x in ("报警的图", "用于定位的报警", "定位方法", "首位正确率", "前三位正确率"))
    vals, cur = {}, None
    for r in rows[1:]:
        if r[ic]:
            cur = r[ic]
            vals[cur] = {}
            n_alarm = num(r[ia])
            n_early = num(r[ia].split("另")[1]) if "另" in r[ia] else 0
            ui.check(0 < n_alarm and n_alarm + n_early <= 100, f"{cur}：用于定位的报警 {r[ia]}，加上故障前误报应不超过 100 条路径")
        key = "cond" if "条件排序" in r[im] else "marg" if "边际排序" in r[im] else "net" if "网络变量贡献" in r[im] else r[im]
        try:
            a, b = num(r[i1]), num(r[i3])
        except AssertionError:
            ui.check(False, f"{cur} {r[im]}：首位 / 前三位应是百分数：{r}")
            continue
        ui.check(0 <= a <= b <= 100, f"{cur} {r[im]}：前三位 {b}% 应不小于首位 {a}%")
        vals[cur][key] = (a, b)
    ui.check(len(vals) == 2, f"方法表应有 MEWMA、神经网络图两张报警图，实际 {list(vals)}")
    for k, v in vals.items():
        ui.check(set(v) == {"cond", "marg", "net"}, f"{k}：方法表应有条件排序、边际排序、网络变量贡献三行，实际 {list(v)}")
    mew = next((v for k, v in vals.items() if "MEWMA" in k), None)
    if ui.check(mew is not None and "cond" in mew, f"方法表里没有 MEWMA 的条件排序：{list(vals)}"):
        a, b = mew["cond"]
        # 独立推导：长期偏移下条件排序的得分只在 x1（0.8/√1.64·δ）和 x2（1/√1.64·δ）上不为 0
        ui.check(b >= 90, f"MEWMA 报警时条件排序的前三位正确率 {b}%，按 Σ⁻¹Δ 只在 x1、x2 上不为 0 应接近 100%")
        ui.check(a >= 40, f"MEWMA 报警时条件排序的首位正确率 {a}%，应明显高于随机猜的 25%")
    # 原定位表：多了前三位正确率，定位准确率与方法表的条件排序首位一致
    lt = find_table(out, "定位准确率", "前三位正确率")
    lr = table_rows(lt)
    r = next((x for x in lr[1:] if "MEWMA" in x[1]), None)
    if ui.check(r is not None, "定位表里没有 MEWMA 一行") and mew and "cond" in mew:
        acc, top3 = num(r[lr[0].index("定位准确率")]), num(r[lr[0].index("前三位正确率")])
        ui.check(abs(acc - mew["cond"][0]) < 0.06 and abs(top3 - mew["cond"][1]) < 0.06,
                 f"定位表 MEWMA 的准确率 {acc}% / 前三位 {top3}% 应与方法表的条件排序 {mew['cond']} 一致")
    det = out.locator("details", has=ui.page.locator("summary", has_text="前三名里各变量出现的次数")).first
    det.locator("summary").click()
    tt = table_rows(det.locator("table").first)
    ui.check(any("x2 进前三" in x for x in tt[0]), f"“进前三”的表头应按变量名：{tt[0]}")
    for x in tt[1:]:
        n_alarm = num(x[2])
        ui.check(sum(num(v) for v in x[3:]) == 3 * n_alarm, f"{x[1]}：各变量进前三的次数之和应为报警次数的 3 倍：{x}")
    txt = out.text_content()
    ui.check("首位 / 前三位正确率" in txt and "网络变量贡献" in txt, "智能解读里应写各方法的首位 / 前三位正确率")
    ui.shot("定位方法比较-完整", full_page=True)


def test_causal_page_two_faults_and_labels(ui):
    """因果数据设计页加第二个故障：标签列标出两个根因；坏输入有提示；10 个上限；带标签对比给出每段前三名"""
    page = ui.page
    _go_causal(ui)
    page.locator("#causalTpl").select_option("chain")
    page.wait_for_timeout(1500)
    t = tab(ui)
    expect(t.get_by_label("根因变量", exact=True).first).to_have_value("x2")
    fill(page.locator("#causalTau"), "150")
    add = t.get_by_role("button", name="＋ 再加一个故障")
    click(add)
    box = t.locator("fieldset").filter(has=page.locator("legend", has_text="故障 2"))
    expect(box).to_be_visible()
    box.get_by_label("根因变量").select_option("x4")
    box.get_by_label("故障类型").select_option("mean_shift")
    fill(box.get_by_label(re.compile("^δ")), "3")
    fill(box.get_by_label(re.compile("^τ")), "300")
    box.get_by_label("故障方式").select_option("sensor")
    page.wait_for_timeout(1500)
    order = page.locator("#causalOrder").inner_text()
    ui.check("2 个故障" in order and "x2（τ=150）" in order and "x4（τ=300）" in order, f"预览说明应写两个故障及各自的 τ：{order[:200]}")
    for v in ("x2", "x4"):
        hl = page.locator(f"#causalGraph g.cnode[data-node='{v}'] circle").first.get_attribute("stroke")
        hl1 = page.locator("#causalGraph g.cnode[data-node='x1'] circle").first.get_attribute("stroke")
        ui.check(hl != hl1, f"图上 {v} 应标成根因（和 x1 的描边颜色不同）：{v}={hl}，x1={hl1}")
    ui.shot("两个故障-设置")

    # 坏输入：第 3 个故障根因留空
    click(add)
    box3 = t.locator("fieldset").filter(has=page.locator("legend", has_text="故障 3"))
    box3.get_by_label("根因变量").select_option("")
    fill(page.locator("#causalN"), "500")
    fill(page.locator("#causalName"), "E2E-feat2-两个故障")
    t.get_by_role("button", name="生成数据集", exact=True).click()
    m = page.locator("#causalMsg")
    expect(m).to_contain_text("故障 3 还没有选根因变量", timeout=15000)
    ui.shot("第3个故障没选根因")
    # 上限 10 个：加到 10 个按钮变灰，删一个恢复
    while t.locator("fieldset.causal-fault").count() < 9:
        add.click()
    expect(add).to_be_disabled()
    ui.check("共 10 个故障（最多 10 个）" in t.locator("#causalFaultCount").inner_text(), "加到 10 个故障时应写“共 10 个故障（最多 10 个）”")
    while t.locator("fieldset.causal-fault").count() > 1:
        t.locator("fieldset.causal-fault").last.get_by_role("button", name="删掉这个故障").click()
    expect(add).to_be_enabled()
    expect(t.locator("fieldset.causal-fault")).to_have_count(1)
    ui.check(t.locator("legend", has_text="故障 2").count() == 1, "删掉其他故障后剩下的应是“故障 2”（x4）")

    btn = t.get_by_role("button", name="生成数据集", exact=True)
    click(btn)
    wait_done(btn, 60)
    expect(m).to_contain_text("已存为数据集「E2E-feat2-两个故障」", timeout=30000)
    ui.shot("两个故障-生成")
    p = export_dataset_csv(ui, "E2E-feat2-两个故障", "两个故障")
    if not ui.check(p is not None, "数据页导出 CSV 没有下载"):
        return
    rr = read_csv_text(p)
    if not ui.check(len(rr) == 500, f"导出的数据应有 500 行，实际 {len(rr)}"):
        return
    rc = [r["root_cause"] for r in rr]
    want = ["" if i < 149 else ("x2" if i < 299 else "x2,x4") for i in range(500)]
    bad = [i + 1 for i in range(500) if rc[i] != want[i]]
    ui.check(not bad, f"root_cause：第 1–149 行空、150–299 行 x2、300 行起 x2,x4；不一致的行 {bad[:10]}（例：{[rc[i - 1] for i in bad[:3]]}）")
    f = np.array([int(float(r["fault"])) for r in rr])
    ui.check(np.array_equal(f, (np.arange(500) >= 149).astype(int)), "fault：第 150 行起为 1")
    aff200, aff400 = rr[199]["affected"], rr[399]["affected"]
    ui.check(set(aff200.split(",")) == {"x2", "x3", "x4"} and set(aff400.split(",")) == {"x2", "x3", "x4"},
             f"affected：x2 的过程故障传到 x3、x4，x4 自己也是根因：第 200 行“{aff200}”，第 400 行“{aff400}”")
    X = {c: np.array([float(r[c]) for r in rr]) for c in ("x1", "x2", "x3", "x4")}
    s150, s300 = (np.arange(500) >= 149).astype(float), (np.arange(500) >= 299).astype(float)
    b2 = _ols(X["x2"], [X["x1"], s150])
    b4 = _ols(X["x4"], [X["x3"], s300])
    b3 = _ols(X["x3"], [X["x2"], s300])
    ui.check(abs(b2[2] - 2) < 0.35 and abs(b4[2] - 3) < 0.4 and abs(b3[2]) < 0.35 and abs(b4[1] - 0.8) < 0.1,
             f"回归：x2 在 150 起多出 {b2[2]:.2f}（应≈2）；x4 在 300 起多出 {b4[2]:.2f}（应≈3，传感器故障）；x3 在 300 起 {b3[2]:.2f}（应≈0）；x4~x3 系数 {b4[1]:.2f}（应≈0.8）")

    # 带标签对比：故障变量列 root_cause，看每段故障报警时的前三名
    arl_subpage(ui, "单条路径与 ARL", "Single path & ARL")
    select_by_text(tab(ui).get_by_label("预设场景"), "多元正态 p=3 · 均值偏移")
    _set_charts(tab(ui), ["lib:mewma"])
    arl_subpage(ui, "多图对比与故障定位", "Chart comparison & fault localization")
    t = tab(ui)
    t.locator("#cmpMode").select_option(value="labeled")
    select_by_text(t.get_by_label("数据集", exact=True), ds_option("E2E-feat2-两个故障"))
    t.get_by_label("监控的数值列（可多选）").select_option(value=["x1", "x2", "x3", "x4"])
    t.get_by_label("故障标签列").select_option(value="fault")
    t.get_by_label("故障变量列（可不选）").select_option(value="root_cause")
    fill(t.locator("#cmpTarget"), "200")
    btn = t.get_by_role("button", name="开始对比", exact=True)
    click(btn)
    wait_done(btn, 600)
    msg = t.locator("#cmpMsg")
    if not ui.check("err" not in (msg.get_attribute("class") or ""), f"带标签对比报错：{msg.inner_text()}"):
        return
    out = t.locator("#cmpOut")
    h = out.get_by_role("heading", name="故障定位：各方法的首位 / 前三位正确率")
    expect(h).to_be_visible(timeout=60000)
    h.scroll_into_view_if_needed()
    ui.shot("带标签-定位")
    mt = table_rows(find_table(out, "核对的故障段", "定位方法", "首位正确率"))
    meths = [r[2] for r in mt[1:]]
    ui.check(len(mt) == 3 and "MEWMA" in mt[1][0] and mt[1][1] == "1" and any("条件排序" in x for x in meths) and any("边际排序" in x for x in meths)
             and all(re.fullmatch(r"[\d.]+%", r[3]) and re.fullmatch(r"[\d.]+%", r[4]) for r in mt[1:]),
             f"各方法正确率表应有 MEWMA 的条件排序、边际排序两行，核对 1 段，正确率是百分数：{mt}")
    st = table_rows(find_table(out, "故障段（行）", "故障变量列"))
    ui.check(len(st) == 2, f"数据里只有一段故障（第 150 行起），每段前三名的表应有 1 行：{st}")
    if len(st) >= 2:
        seg = st[1]
        ui.check(seg[0].startswith("150"), f"故障段应从第 150 行开始：{seg[0]}")
        ui.check(seg[1] in ("x2", "x2,x4"), f"故障变量列应是报警时刻的根因（x2 或 x2,x4）：{seg[1]}")
        top = [v.strip() for v in seg[2].split(">")]
        ui.check(len(top) == 3 and len(set(top)) == 3 and set(top) <= {"x1", "x2", "x3", "x4"}, f"前三名应是 3 个不同的监控变量：{seg[2]}")
    cell = table_rows(find_table(out, "控制图", "定位准确率"))
    ui.check(any("1 段" in c for c in cell[1]), f"主表的定位准确率应按 1 段故障核对：{cell[1]}")


@pytest.mark.parametrize("lang", ["en"], indirect=True)
def test_causal_add_fault_english(ui, lang):
    """英文界面：再加一个故障的表单是英文"""
    page = ui.page
    _go_causal(ui)
    t = tab(ui)
    add = t.get_by_role("button", name="＋ Add another fault")
    click(add)
    box = t.locator("fieldset.causal-fault").first
    expect(box.locator("legend")).to_have_text("Fault 2")
    expect(box.get_by_label("Root-cause variable")).to_be_visible()
    expect(box.get_by_role("button", name="Remove this fault")).to_be_visible()
    ui.check(not cjk_leaks(box), f"新故障的表单里露出中文：{cjk_leaks(box)}")
    ui.check("2 faults" in t.locator("#causalFaultCount").inner_text(), f"应写“2 faults (at most 10)”：{t.locator('#causalFaultCount').inner_text()}")
    ui.shot("英文-再加一个故障")
    box.get_by_role("button", name="Remove this fault").click()
    expect(t.locator("fieldset.causal-fault")).to_have_count(0)
    page.wait_for_timeout(300)
