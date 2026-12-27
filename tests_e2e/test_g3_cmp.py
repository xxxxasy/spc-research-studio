"""g3 组：仿真实验 › 多图对比与故障定位。

蒙特卡洛对比（多元 p=3：T² 控制限 = χ²₀.₉₉₅(3)、在控表、各偏移表、故障定位、曲线导出、CSV、快速填入偏移网格、旧结果时 CSV 不可点），
带故障标签的数据集（默认列按角色挑、同一列不能两用、第一阶段行数 0 / 空、评价点数和故障段数与数据一致、两种校准、结果标题写数据集和列）。
"""
from __future__ import annotations

import csv
import io
import re

import pytest
from playwright.sync_api import expect

import g3_data as D
import g3_ref as R
from g3_ui import (Items, attr_leaks, download, dump_dom, export_figure, fig_by_title, figures, first_num, import_csv, invalid_fields, is_err,
                   msg_text, numbers, option_leaks, pick_ds, select_multi, selected, stale_state, table_by_head, text_leaks, value, wait_btn)
from helpers import arl_subpage, click, fill, reveal, select_by_text, tab
from conftest import OUT


@pytest.fixture
def items(ui, request):
    it = Items(ui, ui.name)
    yield it
    it.save()


def _preset(ui, name):
    arl_subpage(ui, "单条路径与 ARL", "Single path & ARL")
    t = tab(ui)
    select_by_text(t.get_by_label("预设场景", exact=True), name)
    fill(t.get_by_label("随机种子（相同种子结果可复现）", exact=True), "20261212")
    fill(t.get_by_label("τ（第几个点开始）", exact=True), "1")
    return t


def _cmp(ui):
    arl_subpage(ui, "多图对比与故障定位", "Multi-chart comparison & fault localization")
    return tab(ui)


def test_g3_cmp_simulation(ui, items):
    """蒙特卡洛对比：多元 T² 的 h、在控表、各偏移表、故障定位、曲线导出、CSV、偏移网格按钮、旧结果"""
    t = _preset(ui, "多元正态 p=3")
    ch = t.locator("#charts > .chart-item")
    reveal(ch.first.locator("select").first)
    while ch.count() > 2:      # 只留 T² 和 MEWMA：控制计算量
        ch.nth(ch.count() - 1).get_by_role("button", name=re.compile("删除")).click()
    t = _cmp(ui)
    mode = t.locator("#cmpMode")
    mode.select_option("simulation")
    desc = t.locator("#cmpCharts").inner_text()
    items.check("3 维" in desc and desc.count("、") >= 1, ["F0687", "H169"], "对比方式选蒙特卡洛，看“参与对比的控制图”一行",
                "列出来自“单条路径与 ARL”页的 2 张图和 3 维过程", desc)
    t.get_by_role("button", name="0.5σ 到 3σ，步长 0.5").click()
    d50 = value(t.locator("#cmpDeltas"))
    t.get_by_role("button", name="0.25σ 到 3σ，步长 0.25").click()
    d25 = value(t.locator("#cmpDeltas"))
    items.check(d50 == "0.5, 1, 1.5, 2, 2.5, 3" and d25.startswith("0.25, 0.5, 0.75") and d25.endswith("2.75, 3") and d25.count(",") == 11,
                ["F0690", "F0691", "H171"], "点两个“快速填入”按钮", "偏移量填成 0.5…3 步长 0.5、0.25…3 步长 0.25", f"{d50} | {d25}")
    fill(t.get_by_label("偏移量（逗号分隔）", exact=True), "1, 2")
    fill(t.get_by_label("检出窗口：故障后几个点内算检出", exact=True), "10")
    t.get_by_label("精度", exact=True).select_option("fast")
    fill(t.get_by_label("故障定位用的路径数", exact=True), "40")
    t.get_by_label("定位方法", exact=True).select_option("conditional")
    run = t.get_by_role("button", name="开始对比", exact=True)
    msg, out = t.locator("#cmpMsg"), t.locator("#cmpOut")
    click(run)
    wait_btn(run, 600)
    expect(out.locator("table").first).to_be_visible(timeout=60000)
    dump_dom(ui, out, "蒙特卡洛对比")
    ui.shot("对比-蒙特卡洛", full_page=True)
    ic = table_by_head(out, "控制图", "控制限 h", "ARL₀ ± 误差") or []
    items.check(len(ic) == 3 and all(r[4] == "达标" for r in ic[1:]), ["F0704", "F0692", "F0693", "H169"], "偏移 1,2、窗口 10、快速，点“开始对比”",
                "在控性能表两张图都达标", str(ic))
    t2 = next((r for r in ic[1:] if "T²" in r[0] or "hotelling" in r[0].lower()), None)
    ex = R.chi2_ppf(1 - 1 / 200, 3)
    items.check(t2 is not None and abs(first_num(t2[1]) - ex) <= 0.05, "F0704", "看 Hotelling T² 的控制限 h",
                f"已知参数下 h = χ²₀.₉₉₅(3) = {ex:.3f}", str(t2))
    for d in ("1", "2"):
        tb = table_by_head(out, "控制图", "ARL₁ ± 误差", "SDRL", "延迟中位数")
        items.check(tb is not None and f"δ = {d}" in out.evaluate("o => o.textContent"), ["F0689", "H172"], f"看 δ = {d} 的表",
                    "有 ARL₁ ± 误差、SDRL、延迟中位数（τ = 1 时为运行长度中位数）、检出率、与最优者之差", str(tb[:1] if tb else None))
    loc = table_by_head(out, "偏移", "控制图", "报警次数", "定位准确率") or []
    items.check(len(loc) == 1 + 2 * 2, ["F0694", "F0695"], "看故障定位表", "每个偏移 × 每张图一行，有定位准确率和“判为 x1/x2/x3”的次数", str(loc))
    if len(loc) > 1:
        hd = loc[0]
        # 只加“判为 xj”那几列（定位表后来多了“前三位正确率”一列，不能再从第 5 列起全加）
        pick = [i for i, h in enumerate(hd) if str(h).startswith("判为")]
        tot = [sum(int(first_num(r[i]) or 0) for i in pick if i < len(r)) for r in loc[1:]]
        n_al = [int(first_num(r[2]) or 0) for r in loc[1:]]
        items.check(tot == n_al, "F0694", "各行“判为 x1/x2/x3”之和", "等于报警次数", f"{tot} 对 {n_al}")
    figs = figures(out)
    items.check(any(("各偏移量下的检测速度" in f or "随偏移量变化" in f) for f in figs), ["F0706", "H170"], "看对比图", "有“各偏移量下的检测速度”曲线", str(figs))
    exf = export_figure(ui, fig_by_title(out, "随偏移量变化"))
    items.check(not any(exf.values()), "F0706", "“各偏移量下的检测速度”导出 SVG / PNG / PDF", "三个文件都下载下来", str(exf))
    csvb = t.get_by_role("button", name="下载对比表 CSV", exact=True)
    name, data, _ = download(ui, csvb)
    txt = data.decode("utf-8-sig")
    lines = txt.splitlines()
    rows = list(csv.reader(io.StringIO("\n".join(lines[1:]))))
    items.check(lines[0].startswith("#") and rows and rows[0][:3] == ["chart", "h", "arl0"] and len(rows) - 1 == 2 * 2, "F0705",
                "点“下载对比表 CSV”", "第一行是设置（JSON），之后每张图 × 每个偏移一行（4 行）", f"{name}：{lines[:2]}，{len(rows) - 1} 行")
    # 改一个输入：结果标旧、CSV 不可点（H175）
    fill(t.get_by_label("偏移量（逗号分隔）", exact=True), "1, 2, 3")
    st = stale_state(ui, out)
    items.check(st["note"] and csvb.is_disabled(), ["H175", "F0705"], "算完后改偏移量", "结果标旧，“下载对比表 CSV”不可点",
                f"{st}，CSV 不可点={csvb.is_disabled()}")
    fill(t.get_by_label("偏移量（逗号分隔）", exact=True), "1, x")
    click(run)
    ui.page.wait_for_timeout(800)
    items.check(is_err(msg) and "cmpDeltas" in invalid_fields(t), "F0689", "偏移量填“1, x”后对比", "报错贴在偏移量框旁",
                f"“{msg_text(msg)}”，标红 {invalid_fields(t)}")
    items.check(csvb.is_disabled(), "H175", "这次失败后看 CSV 按钮", "不能下载上一份", f"不可点={csvb.is_disabled()}")
    fill(t.get_by_label("偏移量（逗号分隔）", exact=True), "1, 2")
    fill(t.get_by_label("检出窗口：故障后几个点内算检出", exact=True), "")
    click(run)
    ui.page.wait_for_timeout(800)
    items.check(is_err(msg) and "请填写" in msg_text(msg), "F0692", "检出窗口清空后对比", "报“请填写”", msg_text(msg))
    fill(t.get_by_label("检出窗口：故障后几个点内算检出", exact=True), "10")
    t.get_by_role("button", name="去“单条路径与 ARL”页修改过程、故障或控制图").click()
    items.check(ui.page.locator("#tab-sim").is_visible(), "F0688", "点“去“单条路径与 ARL”页修改过程、故障或控制图”", "跳到模拟页",
                f"模拟页可见={ui.page.locator('#tab-sim').is_visible()}")


def test_g3_cmp_labeled(ui, items):
    """带故障标签的数据集：默认列、同列两用拦截、第一阶段行数、评价点数与故障段数、两种校准、结果标题"""
    d = D.labeled(OUT / "g3_data")
    name = "G3-带标签"
    import_csv(ui, d["path"], name)
    _preset(ui, "独立正态 · 均值小偏移")
    t = _cmp(ui)
    t.locator("#cmpMode").select_option("labeled")
    items.check(t.locator("#cmpLabBox").is_visible() and not t.locator("#cmpSimBox").is_visible(), "F0687", "对比方式选“带故障标签的数据集”",
                "显示数据集、监控列、标签列等，隐藏偏移量设置", "")
    pick_ds(t.get_by_label("数据集", exact=True), name)
    lab, cols, cause = t.locator("#cmpLabel"), t.locator("#cmpCols"), t.locator("#cmpCause")
    items.check(value(lab) == "fault", ["F0698", "H176"], "选刚导入的数据集（第一列是“时间”）", "故障标签列默认选 fault（不是第一列“时间”）", value(lab))
    sc = selected(cols)
    items.check(set(sc) == {"x1", "x2"}, ["F0697", "H176"], "看监控列的自动选择", "只选测量列 x1、x2（不选时间、fault）", str(sc))
    items.check(value(t.locator("#cmpTarget")) == "200", ["F0702", "H181"], "两列监控时看目标 ARL₀", "自动为多元默认 200", value(t.locator("#cmpTarget")))
    select_multi(cols, ["x1"])
    cols.dispatch_event("change")
    items.check(value(t.locator("#cmpTarget")) == "370", "F0702", "只监控 x1", "目标 ARL₀ 自动为 370", value(t.locator("#cmpTarget")))
    run = t.get_by_role("button", name="开始对比", exact=True)
    msg, out = t.locator("#cmpMsg"), t.locator("#cmpOut")
    # 同一列两用（H176）
    select_multi(cols, ["x1", "fault"])
    click(run)
    ui.page.wait_for_timeout(600)
    items.check(is_err(msg) and "标签" in msg_text(msg), ["H176", "F0697"], "监控列里也选上标签列 fault 后对比", "拦下并说明同一列不能既当标签又当监控变量", msg_text(msg))
    select_multi(cols, ["x1"])
    cause.select_option("x1")
    click(run)
    ui.page.wait_for_timeout(600)
    items.check(is_err(msg) and "故障变量" in msg_text(msg), ["F0703", "H176"], "故障变量列选成监控列 x1", "拦下并说明", msg_text(msg))
    cause.select_option("")
    # 第一阶段行数 0（H177）
    p1 = t.get_by_label("第一阶段行数（估计参数用）", exact=True)
    fill(p1, "0")
    click(run)
    wait_btn(run, 120)
    m0 = msg_text(msg)
    head0 = out.inner_text()[:200]
    items.check(is_err(msg) and ("第一阶段" in m0), ["H177", "F0700"], "第一阶段行数填 0 后对比", "明确报错（不悄悄改成“到第一个故障为止”）", f"提示“{m0}”；结果 {head0}")
    fill(p1, "")
    click(run)
    wait_btn(run, 300)
    txt = out.inner_text()
    m = re.search(r"第一阶段 (\d+) 行", txt)
    items.check(m is not None and m.group(1) == "400", ["F0700", "F0699"], "第一阶段行数空着", "用到第一个故障为止：第一阶段 400 行", txt[:200])
    fill(p1, "300")
    t.locator("#cmpCalib").select_option("simulated")
    fill(t.get_by_label("代表“正常”的取值", exact=True), "0")
    click(run)
    wait_btn(run, 300)
    expect(out.locator("table").first).to_be_visible(timeout=60000)
    dump_dom(ui, out, "带标签")
    ui.shot("对比-带标签", full_page=True)
    txt = out.inner_text()
    m = re.search(r"第一阶段 (\d+) 行 · 评价用 (\d+) 个正常点、(\d+) 个故障点（(\d+) 段）", txt)
    items.check(m is not None and m.groups() == ("300", "400", "100", "2"), ["F0696", "F0699", "F0700", "F0701", "F0704"],
                "第一阶段 300 行、正常值 0、按目标 ARL₀ 蒙特卡洛校准，对比", "写明第一阶段 300 行、评价用 400 个正常点、100 个故障点（2 段）",
                m.group(0) if m else txt[:200])
    res = table_by_head(out, "控制图", "检出段数", "平均延迟") or []
    # 按表头找“检出段数”那一列（第 2 列是“校准 ARL₀”，以前读错了列）
    k = next((j for j, h in enumerate(res[0]) if h.startswith("检出段数")), 1) if res else 1
    items.check(len(res) == 4 and all(r[k].startswith(("0/2", "1/2", "2/2")) for r in res[1:]), "F0704", "看结果表", "三张图都有“检出段数 / 2”等",
                str(res))
    # Wilson 下限显示成 0.0%（H174）：只有比例本身不是 0 时，下限 0.0% 才是错的；0/400 的 Wilson 区间本来就是 0–0.95%
    bad_lo = [m.group(0) for m in re.finditer(r"(\d+\.\d)%（0\.0%–[\d.]+%）", txt) if float(m.group(1)) > 0]
    items.check(not bad_lo, "H174", "看比例的置信区间", "比例不为 0 时 Wilson 下限不显示成 0.0%", bad_lo[:3] or "只有 0 次误报时下限是 0.0%（正确）")
    # 独立核对：0/400 的 Wilson 上限 = z²/(n+z²)；2/2 段的 Clopper–Pearson 下限 = 0.025^(1/2)
    z2 = 1.959964 ** 2
    w_up = 100 * z2 / (400 + z2)
    cp_lo = 100 * 0.025 ** 0.5
    items.check(f"0.0%（0.0%–{w_up:.1f}%）" in txt or f"0.0%–{w_up:.1f}%" in txt, "H174", "0 次误报 / 400 个正常点的 95% 区间",
                f"Wilson 区间 0.0%–{w_up:.1f}%（自己按公式算）", re.findall(r"0\.0%（[^）]*）", txt)[:2])
    if "2/2" in txt:
        items.check(f"{cp_lo:.1f}%–100.0%" in txt, "H174", "检出 2/2 段的 95% 区间", f"Clopper–Pearson 区间 {cp_lo:.1f}%–100.0%",
                    re.findall(r"2/2（[^）]*）", txt)[:2])
    items.check("检测延迟 = 第一次报警的行 − 故障开始的行 + 1" in txt, "H174", "看延迟的说明", "写清延迟怎么数", "")
    seg = table_by_head(out, "故障段（行）", "长度") or []
    items.check([r[0] for r in seg[1:]] == ["401–450", "601–650"] and all(r[1] == "50" for r in seg[1:]), "F0704", "看“每段故障的检测延迟”",
                "两段：401–450、601–650，各 50 行", str(seg))
    ctx = t.locator(".rs-ctx").first.inner_text() if t.locator(".rs-ctx").count() else ""
    items.check(name in ctx and "x1" in ctx, ["H178", "F0696"], "看结果上方“本结果：”", "写数据集名和监控列", ctx)
    # 自助法校准
    t.locator("#cmpCalib").select_option("empirical")
    click(run)
    wait_btn(run, 300)
    items.check(not is_err(msg) and out.locator("table").count() > 0, "F0701", "控制限校准换成“从第一阶段数据重抽样（自助法）”", "出结果", msg_text(msg)[:200])
    cn = out.inner_text()
    items.check("自助" in cn or "重抽样" in cn or "第一阶段" in cn, "H181", "看校准说明", "写明自助法校准的口径和局限", cn[:200])
    # 换数据集：旧结果
    pick_ds(t.get_by_label("数据集", exact=True), "示例（模拟）：三变量过程，带故障标签")
    st = stale_state(ui, out)
    items.check(st["note"] and t.get_by_role("button", name="下载对比表 CSV").is_disabled(), ["F0696", "H175"], "对比完换数据集", "结果标旧、CSV 不可点", str(st))
    # 示例三变量数据：标签列 fault、故障变量列 cause 自动选
    items.check(value(lab) == "fault" and value(cause) == "cause", ["F0698", "F0703"], "换成示例三变量数据集", "标签列 fault、故障变量列 cause 自动选好",
                f"标签 {value(lab)}，故障变量 {value(cause)}")


@pytest.mark.parametrize("lang", ["en"], indirect=True)
def test_g3_cmp_english(ui, items, lang):
    """英文界面：多图对比页没有残留中文"""
    arl_subpage(ui, "多图对比与故障定位", "Multi-chart comparison & fault localization")
    t = tab(ui)
    t.locator("#cmpPrec").select_option("fast")
    t.locator("#cmpDeltas").fill("1")
    t.locator("#cmpRun").click()
    wait_btn(t.locator("#cmpRun"), 300)
    ui.shot("英文-对比", full_page=True)
    allow = ("E2E", "G3")
    items.check(not text_leaks(t, allow), "F0704", "英文界面对比后看整页文字", "没有中文", str(text_leaks(t, allow)[:15]))
    items.check(not attr_leaks(t, allow), "F0689", "英文界面看属性（placeholder 等）", "没有中文", str(attr_leaks(t, allow)[:15]))
    items.check(not option_leaks(t), "F0687", "英文界面看下拉选项", "没有中文", str(option_leaks(t)[:15]))
