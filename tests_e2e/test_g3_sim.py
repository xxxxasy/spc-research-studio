"""g3 组：仿真实验 › ARL 实验 › 模拟与 ARL（侧栏“ARL 实验”下的第一个分页“单条路径与 ARL”）。

覆盖：场景预设、过程 / 故障 / 控制图设置、单条路径演示（含 CSV 下载、存为数据集、图导出、折叠区）、
蒙特卡洛 ARL（已知参数：控制限和失控 ARL 与马尔可夫链 / 精确公式对照；估计参数；第一阶段样本量建议）、
后台任务的进度和取消、VSI / VSS（固定方案 ARL 和 h 与公式对照）、论文图面板、多元 T² 控制限（χ² 分位数）、
伽马噪声下 EWMA / CUSUM、非法输入、旧结果标记、英文界面残留中文。
每条结果对应的功能清单行号 / 历史问题编号见 g3_ui.Items（写到 E2E_OUT/g3_items/）。
"""
from __future__ import annotations

import csv
import io
import math
import re

import pytest
from playwright.sync_api import expect

import g3_ref as R
from g3_ui import (Items, close, download, dump_dom, export_figure, fig_by_title, figures, field_error, first_num, invalid_fields,
                   is_err, job_progress_and_cancel, msg_text, no_raw_error, numbers, stale_state, table_by_head, text_leaks, attr_leaks,
                   option_leaks, value, wait_btn)
from helpers import arl_subpage, click, fill, nav, reveal, select_by_text, tab, table_rows


@pytest.fixture
def items(ui, request):
    it = Items(ui, ui.name)
    yield it
    it.save()


def _sim(ui):
    arl_subpage(ui, "单条路径与 ARL", "Single path & ARL")
    return tab(ui)


def _lab(t, text):
    return t.get_by_label(text, exact=True)


def _charts(t):
    return t.locator("#charts > .chart-item")


def _set_charts(t, kinds):
    """控制图列表只留 kinds（shewhart / ewma / cusum / lib:xxx），按顺序。"""
    rows = _charts(t)
    reveal(rows.first.locator("select").first)
    while rows.count() < len(kinds):
        t.get_by_role("button", name="＋ 加一个控制图").click()
    while rows.count() > len(kinds):
        rows.nth(rows.count() - 1).get_by_role("button", name=re.compile("删除|Delete|Remove")).click()
    for i, k in enumerate(kinds):
        rows.nth(i).locator("select").first.select_option(k)


def test_g3_sim_settings_and_path(ui, items):
    """模拟与 ARL：预设、过程 / 故障 / 控制图设置，单条路径演示、CSV、存为数据集、图导出、折叠区、页面宽度"""
    t = _sim(ui)
    # ---------- 1. 场景：每个预设都能套用、写出说明
    pre = _lab(t, "预设场景")
    reveal(pre)
    opts = pre.evaluate("s => [...s.options].map(o => o.textContent)")
    bad = []
    for i, name in enumerate(opts):
        pre.select_option(str(i))
        why = t.locator("#why").inner_text().strip()
        n = _charts(t).count()
        if not why or n == 0:
            bad.append(f"{name}：说明“{why[:30]}”、控制图 {n} 张")
    items.check(len(opts) >= 10 and not bad, "F0607", "逐个选“预设场景”的每一项", "每个预设都写出说明、带至少 1 张控制图",
                f"{len(opts)} 个预设；问题：{bad}")
    select_by_text(pre, "独立正态 · 均值小偏移")
    # ---------- 2. 过程：随下拉显示 / 隐藏对应参数
    vis = lambda lab: _lab(t, lab).is_visible()
    reveal(_lab(t, "过程模型"))
    _lab(t, "过程模型").select_option("ar1")
    items.check(vis("φ（自相关系数）"), ["F0608", "F0609"], "过程模型选 AR(1)", "出现 φ 输入框", f"φ 可见={vis('φ（自相关系数）')}")
    _lab(t, "过程模型").select_option("iid")
    items.check(not vis("φ（自相关系数）"), "F0608", "过程模型改回独立同分布", "φ 输入框隐藏", f"φ 可见={vis('φ（自相关系数）')}")
    noise = _lab(t, "噪声分布")
    got = {}
    for v, lab in (("t", "自由度"), ("gamma", "形状 k（越小越偏）"), ("lognormal", "σ（越大越偏）")):
        noise.select_option(v)
        got[v] = vis(lab)
    noise.select_option("normal")
    items.check(all(got.values()) and not vis("自由度"), ["F0610", "F0611", "F0612", "F0613"], "噪声分布依次选 t、伽马、对数正态、正态",
                "各自的参数框出现，选回正态后隐藏", str(got))
    tgt = _lab(t, "目标在控 ARL₀（所有图都校准到这个值，公平比较）")
    reveal(tgt)
    dim = _lab(t, "变量个数 p（1 = 单变量）")
    fill(dim, "3")
    dim.dispatch_event("change")
    mvok = vis("相关系数 ρ") and vis("相关结构") and vis("均值偏移方向")
    items.check(mvok, ["F0614", "F0615", "F0616", "F0617"], "变量个数 p 填 3", "出现相关系数 ρ、相关结构、均值偏移方向", f"可见={mvok}")
    items.check(value(tgt) == "200", "F0623", "p 改成 3（没手动改过目标 ARL₀）", "目标 ARL₀ 自动变成多元默认 200", f"目标 ARL₀ = {value(tgt)}")
    fill(dim, "1")
    dim.dispatch_event("change")
    items.check(value(tgt) == "370", "F0623", "p 改回 1", "目标 ARL₀ 回到单变量默认 370", f"目标 ARL₀ = {value(tgt)}")
    # ---------- 3. 故障
    ft = _lab(t, "故障类型")
    reveal(ft)
    ft.select_option("none")
    hid = not vis("δ（单条演示用）")
    ft.select_option("drift")
    per = vis("漂移周期")
    ft.select_option("mean_shift")
    items.check(hid and per and not vis("漂移周期") and vis("τ（第几个点开始）"), ["F0618", "F0619", "F0620", "F0621"],
                "故障类型依次选 无故障 / 线性漂移 / 均值偏移", "无故障时隐藏 δ、τ；漂移显示漂移周期；均值偏移显示 δ、τ",
                f"无故障时 δ 隐藏={hid}，漂移周期可见={per}")
    # ---------- 4. 控制图：加一张、删一张
    n0 = _charts(t).count()
    t.get_by_role("button", name="＋ 加一个控制图").click()
    n1 = _charts(t).count()
    _charts(t).nth(n1 - 1).get_by_role("button", name=re.compile("删除")).click()
    items.check(n1 == n0 + 1 and _charts(t).count() == n0, "F0622", "点“＋ 加一个控制图”再点新行的删除", "多一行、删掉后恢复",
                f"{n0} → {n1} → {_charts(t).count()}")
    # 下拉框里的控制图名称没有被截断到框外（H129）：选项文字宽于下拉框时要有悬停提示 title
    sel0 = _charts(t).nth(0).locator("select").first
    over = sel0.evaluate("s => s.scrollWidth > s.clientWidth + 2")
    items.check(not over or bool(sel0.get_attribute("title")), "H129", "看第 4 步控制图下拉框", "名称不超出边框（或有悬停全名）",
                f"超出={over}，title={sel0.get_attribute('title')}")
    # ---------- 单条路径演示
    fill(_lab(t, "δ（单条演示用）"), "1.5")
    fill(_lab(t, "τ（第几个点开始）"), "100")
    fill(_lab(t, "序列长度"), "300")
    fill(_lab(t, "随机种子（相同种子结果可复现）"), "4242")
    run = t.get_by_role("button", name="生成数据并画控制图", exact=True)
    click(run)
    wait_btn(run, 120)
    out = t.locator("#pathOut")
    msg = t.locator("#pathMsg")
    expect(out.locator("table").first).to_be_visible(timeout=60000)
    rows = table_by_head(out, "控制图", "控制限 h", "第一次报警") or []
    ui.shot("单条路径")
    sh = next((r for r in rows[1:] if r[0].startswith("Shewhart")), None)
    items.check(not is_err(msg) and len(rows) == 4 and sh is not None, ["F0625", "F0626"], "序列长度 300、δ=1.5、τ=100，点“生成数据并画控制图”",
                "出汇总表（3 张图）和数据图、每张图的统计量图", f"提示“{msg_text(msg)[:80]}”，表 {rows[:4]}")
    if sh:
        h = first_num(sh[1])
        items.check(h is not None and abs(R.shewhart_arl(h) - 370) <= 0.12 * 370, "F0626", "单条路径的 Shewhart 控制限 h",
                    "1/(2Φ(−h)) 与目标 370 相差不超过 12%（路径演示的校准是蒙特卡洛）", f"h = {h}，按 h 算的 ARL₀ = {R.shewhart_arl(h) if h else None}")
        dl = [r for r in rows[1:] if r[2] not in ("无报警",) and first_num(r[2]) and first_num(r[2]) >= 100]
        ok_delay = all(first_num(r[4]) == first_num(r[2]) - 100 + 1 for r in dl if first_num(r[4]) is not None)
        items.check(ok_delay, "F0626", "汇总表的检测延迟", "检测延迟 = 第一次报警 − τ + 1", str(rows[1:]))
    interp = out.locator(".insight").first.inner_text() if out.locator(".insight").count() else ""
    leak = re.findall(r"lambda=|,steady|\(k=|EWMA\(|CUSUM\(", interp)
    items.check(not leak, "H154", "看单条路径的智能解读", "不露内部图名（EWMA(lambda=0.1,steady) 这类）", f"解读里出现 {leak}：{interp[:200]}")
    figs = figures(out)
    items.check(any(f.startswith("模拟数据") for f in figs) and len(figs) >= 4, "F0660", "看结果区的图", "“模拟数据”图 + 每张控制图一张", str(figs))
    ex = export_figure(ui, fig_by_title(out, "模拟数据"))
    items.check(not any(ex.values()), ["F0660", "H127"], "“模拟数据”图右上角“导出 ▾”依次导出 SVG、PNG 300 dpi、PDF 300 dpi",
                "三个文件都下载下来、文件头正确", str(ex))
    # CSV：内容是这次生成的数据；第一行的种子是生成时的种子（H149）
    csvb = t.get_by_role("button", name="下载这条数据（CSV）")
    name, data, _ = download(ui, csvb)
    text = data.decode("utf-8-sig")
    lines = text.splitlines()
    body = list(csv.reader(io.StringIO("\n".join(lines[1:]))))
    head = body[0] if body else []
    items.check(lines[0].startswith("#") and "种子 4242" in lines[0] and len(body) - 1 == 300 and head[:2] == ["t", "x"] and len(head) == 5,
                "F0627", "点“下载这条数据（CSV）”", "第一行写过程、故障、种子 4242 和控制限；300 行数据，列 t、x 和 3 张图的统计量",
                f"文件 {name}，第一行“{lines[0][:120]}”，表头 {head}，数据 {len(body) - 1} 行")
    fill(_lab(t, "随机种子（相同种子结果可复现）"), "777")
    st = stale_state(ui, out)
    csv_dis = csvb.is_disabled()
    if not csv_dis:
        _, data2, _ = download(ui, csvb)
        seed_line = data2.decode("utf-8-sig").splitlines()[0]
    else:
        seed_line = "（按钮已不可点）"
    items.check(st["note"] and (csv_dis or "种子 4242" in seed_line), ["H149", "F0624"], "生成后把种子改成 777、不重算，再看结果区和 CSV",
                "结果标“旧结果”；CSV 不可下载，或下载的仍写生成时的种子 4242", f"旧结果提示={st}，CSV 不可点={csv_dis}，CSV 第一行“{seed_line[:80]}”")
    fill(_lab(t, "随机种子（相同种子结果可复现）"), "4242")
    # 存为数据集
    sv = t.get_by_role("button", name="存为数据集", exact=True)
    sv.click()
    expect(msg).to_contain_text(re.compile("已存为数据集|失败|请"), timeout=30000)
    m = msg_text(msg)
    items.check("已存为数据集" in m and "300 行" in m, "F0628", "点“存为数据集”", "提示已存为数据集（300 行）", m)
    nm = re.search(r"“(.+?)”", m)
    if nm:
        nav(ui, "数据")
        has = tab(ui).get_by_text(nm.group(1), exact=False).count() > 0
        items.check(has, "F0628", "到“数据”页找刚存的数据集", "列表里有这个数据集", f"找“{nm.group(1)}”：{has}")
        t = _sim(ui)
    # 折叠区：过程结构图示、故障预览、故障前后的相关热图
    s1 = t.locator("summary", has_text="过程结构图示").first
    reveal(s1)
    s1.click()
    d1 = s1.locator("xpath=..")
    try:
        expect(d1.locator("svg").first).to_be_visible(timeout=8000)
        items.ok("F0669", "只点开折叠区“过程结构图示”", "展开后有相关热图 / 自相关 / 分布形状图", f"{d1.locator('svg').count()} 张图")
        alone = True
    except AssertionError:
        alone = False
    s2 = t.locator("summary", has_text="故障预览").first
    reveal(s2)
    s2.click()
    d2 = s2.locator("xpath=..")
    try:
        expect(d2.locator("svg").first).to_be_visible(timeout=20000)
        items.ok("F0670", "点开折叠区“故障预览”", "展开后画出有故障与无故障的样本路径", f"{d2.locator('svg').count()} 张图")
    except AssertionError as e:
        items.bad("F0670", "点开折叠区“故障预览”", "展开后画出样本路径", str(e)[:200])
    if not alone:
        later = d1.locator("svg").count()
        items.bad("F0669", "只点开折叠区“过程结构图示”（故障预览还收着）", "展开后就有图",
                  f"8 秒内是空的；打开“故障预览”以后才出现 {later} 张图（过程结构图只在故障预览计算时顺带画）")
    ui.shot("折叠区")
    # 多元的故障前后相关热图（p=3 时才有）：换预设后改一下 δ 触发预览重算
    select_by_text(pre, "多元正态 p=3")
    fill(_lab(t, "δ（单条演示用）"), "1.25")
    hm = t.locator("summary", has_text="故障前后的相关热图")
    try:
        expect(hm.first).to_be_visible(timeout=20000)
        hm.first.click()
        expect(hm.first.locator("xpath=..").locator("svg").first).to_be_visible(timeout=15000)
        items.ok("F0671", "多元预设下点开“故障前后的相关热图”", "展开后有两张热图")
    except Exception as e:   # noqa: BLE001
        items.bad("F0671", "多元预设、故障预览打开时点“故障前后的相关热图”", "出现并展开后有热图", str(e)[:200])
    # 多元路径：每个变量一张“模拟数据 x1…”
    fill(_lab(t, "序列长度"), "200")
    click(run)
    wait_btn(run, 180)
    figs = figures(t.locator("#pathOut"))
    xs = [f for f in figs if re.match(r"模拟数据 x\d", f)]
    items.check(len(xs) == 3, "F0659", "多元 p=3 预设，生成单条路径", "画出“模拟数据 x1/x2/x3”三张图", str(figs))
    if xs:
        ex = export_figure(ui, fig_by_title(t.locator("#pathOut"), "模拟数据 x1"), fmts=("svg",))
        items.check(not ex["svg"], "F0659", "“模拟数据 x1”图导出 SVG", "下载到 SVG 文件", str(ex))
    # 用示例试一下
    tr_btn = ui.page.get_by_role("button", name="用示例试一下")
    if tr_btn.count() and tr_btn.first.is_visible():
        select_by_text(pre, "独立正态 · 均值小偏移")
        tr_btn.first.click()
        try:
            expect(t.locator("#pathOut table").first).to_be_visible(timeout=60000)
            items.ok("F0674", "点页头的“用示例试一下”", "生成一条带故障的路径并出图", "出图")
        except AssertionError as e:
            items.bad("F0674", "点页头的“用示例试一下”", "生成一条带故障的路径并出图", str(e)[:200])
    elif ui.page.locator("#simTryExample").count():
        # 新界面：这一页出过结果后页头收起，“用示例试一下”只在还没有结果时显示。像新用户一样重新打开页面，在出结果前点它
        ui.page.reload()
        ui.page.get_by_role("navigation").wait_for()
        t = _sim(ui)
        tr_btn = ui.page.get_by_role("button", name="用示例试一下")
        if tr_btn.count() and tr_btn.first.is_visible():
            select_by_text(_lab(t, "预设场景"), "独立正态 · 均值小偏移")
            tr_btn.first.click()
            try:
                expect(t.locator("#pathOut table").first).to_be_visible(timeout=60000)
                items.ok("F0674", "重新打开模拟页、还没有结果时点页头的“用示例试一下”", "生成一条带故障的路径并出图", "出图")
            except AssertionError as e:
                items.bad("F0674", "重新打开模拟页、还没有结果时点页头的“用示例试一下”", "生成一条带故障的路径并出图", str(e)[:200])
        else:
            items.bad("F0674", "重新打开模拟页、还没有结果时找页头的“用示例试一下”", "按钮可见", "重新打开后也看不到")
    else:
        items.bad("F0674", "找页头的“用示例试一下”按钮", "按钮可见", "没找到")
    # 页面宽度：1440 / 1000 / 760 像素不出现横向溢出（H126 / H131 / H133）
    over = {}
    for w in (1440, 1000, 760):
        ui.page.set_viewport_size({"width": w, "height": 1000})
        ui.page.wait_for_timeout(400)
        over[w] = ui.page.evaluate("() => document.scrollingElement.scrollWidth - window.innerWidth")
        ui.shot(f"宽{w}", full_page=True)
    ui.page.set_viewport_size({"width": 1600, "height": 1000})
    items.check(all(v <= 2 for v in over.values()), ["H126", "H131", "H133"], "窗口宽 1440 / 1000 / 760 像素各截图",
                "页面没有横向溢出（结果表在自己的框里滚动）", f"页面比窗口宽出的像素：{over}")


def _mc_setup(t, ui, deltas="0.5, 1", prec="标准", tau="1"):
    select_by_text(_lab(t, "预设场景"), "独立正态 · 均值小偏移")
    fill(_lab(t, "τ（第几个点开始）"), tau)
    fill(_lab(t, "目标在控 ARL₀（所有图都校准到这个值，公平比较）"), "370")
    fill(_lab(t, "随机种子（相同种子结果可复现）"), "20261212")
    fill(t.get_by_label("偏移量 δ（逗号分隔）", exact=True), deltas)
    select_by_text(_lab(t, "精度"), prec)


def test_g3_sim_mc_known(ui, items):
    """蒙特卡洛 ARL（已知参数）：h 与失控 ARL 和精确公式 / 马尔可夫链对照；进度与取消；非法输入；循环稳态口径；旧结果"""
    t = _sim(ui)
    _mc_setup(t, ui)
    btn = t.get_by_role("button", name="运行蒙特卡洛", exact=True)
    msg, out = t.locator("#arlMsg"), t.locator("#arlOut")
    # 进度与取消：精细精度下点运行，马上取消
    select_by_text(_lab(t, "精度"), "精细（较慢）")
    info = job_progress_and_cancel(ui, btn, msg, t)
    ui.shot("蒙特卡洛-取消")
    items.check(info["cancel_btn"] and info["cancelled_msg"].startswith(("已取消", "Cancelled")) or "已取消" in info["cancelled_msg"],
                ["F0643", "H132", "H148"], "精度“精细”，点“运行蒙特卡洛”，再点进度旁的“取消”",
                "计算中有“取消”按钮和进度（百分比 / 进度条），取消后提示“已取消”、按钮恢复", str(info))
    items.check(bool(info["pct_text"]) or info["progressbar"], ["H132", "H148"], "看计算中的进度", "显示百分比或进度条", str(info))
    select_by_text(_lab(t, "精度"), "标准")
    click(btn)
    wait_btn(btn, 240)
    expect(out.locator("table").first).to_be_visible(timeout=60000)
    rows = table_by_head(out, "控制图", "验证 ARL₀", "状态") or []
    dump_dom(ui, out, "已知参数")
    ui.shot("蒙特卡洛-表")
    items.check(len(rows) == 4 and not is_err(msg), ["F0629", "F0630", "F0631", "F0643"], "δ=0.5,1，精度标准，参数已知，τ=1，点“运行蒙特卡洛”",
                "结果表三行（Shewhart / EWMA / CUSUM），列 h、验证 ARL₀、状态、δ=0.5、δ=1", f"提示“{msg_text(msg)[:100]}”，表 {rows}")
    head = rows[0] if rows else []
    sline = msg_text(msg)
    raw = re.findall(r"\b(?:iid|ar1|mean_shift|sd_scale|variance_scale|drift)\b|协议哈希", sline)
    items.check(not raw, "F0643", "看蒙特卡洛算完后的状态栏", "过程和故障用界面上的中文名（独立同分布、均值偏移），不露内部代码",
                f"状态栏“{sline}”里有 {raw}")
    exact = {"Shewhart": lambda h, d: R.shewhart_arl(h, d), "EWMA": lambda h, d: R.ewma_arl_markov(0.1, h, d, 301),
             "CUSUM": lambda h, d: R.cusum_arl_markov(0.5, h, d, 121)}
    for r in rows[1:]:
        key = next((k for k in exact if r[0].startswith(k)), None)
        if not key:
            continue
        h = first_num(r[1])
        a0 = numbers(r[2])
        arl0_ex = exact[key](h, 0.0)
        se0 = a0[1] if len(a0) > 1 else 10
        items.check(abs(a0[0] - arl0_ex) <= 4 * se0 + 2 and abs(arl0_ex - 370) <= 0.08 * 370, "F0643",
                    f"{key}：按表里的 h 用精确公式 / 马尔可夫链算 ARL₀", "和表里的验证 ARL₀ 相差不超过 4 倍标准误，且离目标 370 不超过 8%",
                    f"h = {h}，表里 {r[2]}，独立计算 {arl0_ex:.1f}")
        for j, hd in enumerate(head):
            if not hd.startswith("δ="):
                continue
            d = float(hd[2:])
            v = numbers(r[j])
            ex1 = exact[key](h, d)
            items.check(len(v) >= 2 and abs(v[0] - ex1) <= 4 * v[1] + 0.05, "F0643", f"{key}：δ={d} 的零状态失控 ARL",
                        "与精确公式 / 马尔可夫链相差不超过 4 倍蒙特卡洛标准误", f"表里 {r[j]}，独立计算 {ex1:.2f}")
    # 解读和表一致：解读里说“最快 / 最灵敏 / 更好”的图，至少在一个偏移下是粗体（最快或并列）
    bold = out.evaluate("o => { const t = [...o.querySelectorAll('table')].find(x => /验证 ARL₀/.test(x.rows[0].textContent)); if (!t) return [];"
                        " return [...t.rows].slice(1).map(r => [r.cells[0].textContent, [...r.cells].slice(4).map(c => c.style.fontWeight === '700')]); }")
    head_txt = out.locator(".insight .ihl").first.inner_text() if out.locator(".insight .ihl").count() else ""
    claims = [k for k in ("Shewhart", "EWMA", "CUSUM") if re.search(k + r"[^。；]{0,12}(最快|最灵敏|更好|更快)", head_txt)]
    wrong = [k for k in claims if not any(b and any(x) for nm, x in bold for b in [nm.startswith(k)])]
    items.check(not wrong, "H134", "对照智能解读第一句和结果表", "解读说更快 / 最灵敏的图，在表里至少一个偏移下是最快或并列（粗体）",
                f"解读“{head_txt[:150]}”；粗体 {bold}")
    # 零状态 / CED / 稳态的说明（H136）
    hs = t.locator("summary", has_text="零状态 ARL、条件 CED 与稳态 ARL 有什么不同？")
    reveal(hs)
    hs.click()
    help_txt = t.locator("#arlKindHelp").inner_text()
    items.check("偏乐观" not in help_txt and "CUSUM" in help_txt, ["F0644", "H136"], "点开“零状态 ARL、条件 CED 与稳态 ARL 有什么不同？”",
                "展开说明；不再写“零状态 ARL 偏乐观、EWMA/CUSUM 显得偏快”", help_txt[:200])
    # 已知参数要提醒“实际中参数要估计”（H140）
    whole = out.inner_text()
    items.check("估计" in whole, "H140", "看已知参数结果的解读和备注", "提醒实际中参数要估计（可改用“估计参数”）", whole[:300])
    # 改一个输入 → 旧结果
    fill(t.get_by_label("偏移量 δ（逗号分隔）", exact=True), "0.5, 1, 2")
    st = stale_state(ui, out)
    items.check(st["note"] and st["dim"], "F0629", "算完后改偏移量", "结果变灰、标“旧结果”", str(st))
    # 偏移量格式错（H152）：报错贴在“偏移量 δ”框旁
    fill(t.get_by_label("偏移量 δ（逗号分隔）", exact=True), "0.5, abc")
    click(btn)
    ui.page.wait_for_timeout(800)
    fe, inv = field_error(t), invalid_fields(t)
    items.check(is_err(msg) and ("deltas" in inv or "偏移" in fe), ["H152", "F0629"], "偏移量填“0.5, abc”后运行",
                "报错“偏移量请用逗号分隔的数字”贴在偏移量框旁（框标红）", f"提示“{msg_text(msg)}”，贴框红字“{fe}”，标红的框 {inv}")
    st = stale_state(ui, out)
    items.check(st["note"], "F0643", "这次输入有误没有重算", "结果区继续标旧（这是上一次输入的结果）", str(st))
    fill(t.get_by_label("偏移量 δ（逗号分隔）", exact=True), "0.5, 1")
    # 目标 ARL₀ 清空：报“请填写”，不当成 0
    tg = _lab(t, "目标在控 ARL₀（所有图都校准到这个值，公平比较）")
    fill(tg, "")
    click(btn)
    ui.page.wait_for_timeout(800)
    items.check(is_err(msg) and "请填写" in msg_text(msg), "F0623", "目标 ARL₀ 清空后运行", "报“请填写“目标在控 ARL₀””", msg_text(msg))
    fill(tg, "370")
    # 随机种子清空
    sd = _lab(t, "随机种子（相同种子结果可复现）")
    fill(sd, "")
    click(btn)
    ui.page.wait_for_timeout(800)
    items.check(is_err(msg) and "请填写" in msg_text(msg), "F0624", "随机种子清空后运行", "报“请填写“随机种子””，不悄悄换种子", msg_text(msg))
    fill(sd, "20261212")
    # 循环稳态口径（H135）：τ = 50，选循环稳态
    fill(_lab(t, "τ（第几个点开始）"), "50")
    select_by_text(t.get_by_label("τ > 1 时的口径", exact=True), "循环稳态")
    select_by_text(_lab(t, "精度"), "快速")
    click(btn)
    wait_btn(btn, 240)
    whole = out.inner_text()
    ins = out.locator(".insight").first.inner_text() if out.locator(".insight").count() else ""
    items.check("循环稳态" in whole and "条件检测延迟" not in ins and "条件 CED" not in ins, ["F0632", "H135"],
                "τ=50，口径选“循环稳态”后运行", "表下写“表中为循环稳态检测延迟”；智能解读不再说“条件检测延迟 / 条件 CED”", ins[:300])
    # 机器学习图训练重复次数：空着报错
    ml = t.get_by_label("机器学习图：训练样本重复次数", exact=True)
    fill(ml, "")
    click(btn)
    ui.page.wait_for_timeout(800)
    items.check(is_err(msg) and "请填写" in msg_text(msg), "F0633", "机器学习图训练样本重复次数清空后运行", "报“请填写”", msg_text(msg))
    fill(ml, "1")


def test_g3_sim_estimated_and_phase1(ui, items):
    """估计参数模式：第一阶段设置、AARL 调整限的“按构造”说明与独立验证、失控 AARL；第一阶段样本量建议；全部失败时按失败处理"""
    t = _sim(ui)
    _mc_setup(t, ui, deltas="1", prec="快速", tau="1")
    _set_charts(t, ["shewhart"])
    mode = t.get_by_label("参数", exact=True)
    mode.select_option("estimated")
    est = t.locator("#estBox")
    items.check(est.is_visible(), "F0631", "参数选“估计参数（第一阶段样本）”", "出现第一阶段设置", f"可见={est.is_visible()}")
    p1n = t.get_by_label("子组大小 n", exact=True)
    p1est = t.get_by_label("σ 估计", exact=True)
    fill(p1n, "5")
    p1n.dispatch_event("change")
    o5 = p1est.evaluate("s => [...s.options].map(o => o.value)")
    fill(p1n, "1")
    p1n.dispatch_event("change")
    o1 = p1est.evaluate("s => [...s.options].map(o => o.value)")
    items.check(set(o5) == {"sbar", "rbar", "pooled"} and set(o1) == {"mr", "sd"}, ["F0635", "F0636"], "子组大小 n 填 5、再改回 1",
                "σ 估计选项随之变成 S̄/R̄/合并 与 MR̄/S", f"n=5：{o5}；n=1：{o1}")
    fill(t.get_by_label("第一阶段样本量 m（子组数或个体观测数）", exact=True), "50")
    p1est.select_option("sd")
    lim = t.get_by_label("控制限", exact=True)
    lim.select_option("aarl")
    btn = t.get_by_role("button", name="运行蒙特卡洛", exact=True)
    msg, out = t.locator("#arlMsg"), t.locator("#arlOut")
    click(btn)
    wait_btn(btn, 400)
    expect(out.locator("table").first).to_be_visible(timeout=120000)
    dump_dom(ui, out, "估计参数")
    ui.shot("估计参数")
    whole = out.inner_text()
    rows = table_by_head(out, "控制图", "途径", "AARL₀") or []
    items.check(len(rows) >= 2 and not is_err(msg), ["F0634", "F0637", "F0643"], "m=50、n=1、σ 用 S/c4、控制限“调整到 AARL = 目标”，运行",
                "出 AARL₀ / SDARL₀ / 分位数表", f"提示“{msg_text(msg)[:100]}”；表 {rows[:3]}")
    if len(rows) >= 2:
        hd = rows[0]
        a = rows[1][hd.index("AARL₀")] if "AARL₀" in hd else ""
        av = numbers(a)
        notes = " ".join(li.inner_text() for li in out.locator("li").all())
        claims_build = "按构造等于目标" in notes or "按构造" in a
        # 说明里说“表中的在控 AARL₀ 按构造等于目标”时，表里的数就应当等于目标；不等于时说明自相矛盾
        if claims_build:
            items.check(bool(av) and abs(av[0] - 370) <= 0.01 * 370, ["H137", "H145"], "看 AARL 调整限的 AARL₀ 和下面的备注",
                        "备注说“表中的在控 AARL₀ 按构造等于目标”时，表里的 AARL₀ 应当等于 370",
                        f"表里 AARL₀ = {a}；备注：{notes[:260]}")
        else:
            items.check(bool(av) and (abs(av[0] - 370) <= 3 * av[1] if len(av) > 1 else False), ["H137", "H145"], "看 AARL 调整限的 AARL₀",
                        "调整到 AARL = 目标后，表里的 AARL₀ 在 370 的 3 倍标准误以内", a)
        route = rows[1][hd.index("途径")] if "途径" in hd else ""
        setline = out.locator("p.small").nth(1).inner_text() if out.locator("p.small").count() > 1 else ""
        items.check(route and route in setline or "各图的途径见表" in setline, "H137", "对照设置行和表里的“途径”",
                    "设置行写的途径（精确 / 模拟 / 逐份循环）和表里一致", f"设置行“{setline[:160]}”；表里“{route}”")
    val = table_by_head(out, "独立验证份数")
    if val is None and len(rows) >= 2 and "在控样本份数" in rows[0]:      # 主表直接写独立样本上的值，不再另列一张
        nr = numbers(rows[1][rows[0].index("在控样本份数")])
        items.check(bool(nr) and nr[0] >= 2000 and "独立验证" in out.inner_text() and "和求控制限用的样本无关" in out.inner_text(), "H145",
                    "看在控结果是不是独立样本上的值", "写明是全新样本、和求控制限用的样本无关，份数 ≥ 2000", f"份数 {nr}")
    else:
        items.check(val is not None and len(val) >= 2, "H145", "看“独立验证”表", "AARL 调整限另给全新第一阶段样本的独立验证 AARL₀ ± 标准误", str(val))
    if val and len(val) >= 2:
        v = numbers(val[1][2])
        items.check(len(v) >= 2 and abs(v[0] - 370) <= max(4 * v[1], 0.15 * 370), "H145", "独立验证 AARL₀",
                    "在目标 370 附近（4 倍标准误或 15% 以内）", val[1][2])
    oc = table_by_head(out, "控制图", "δ=1")
    oc_txt = " ".join(" ".join(r) for r in (oc or []))
    items.check(oc is not None and ("±" in oc_txt or "标准误" in out.inner_text()), "H139", "看失控 AARL₁ 表",
                "AARL₁ 带标准误（不只是点值和 SDARL）", f"表 {oc}")
    # GICP 的 ε、p：清空报错
    lim.select_option("gicp")
    eps = t.get_by_label("ε", exact=True)
    fill(eps, "")
    click(btn)
    ui.page.wait_for_timeout(800)
    items.check(is_err(msg) and "请填写" in msg_text(msg), "F0638", "控制限选 GICP，ε 清空后运行", "报“请填写”", msg_text(msg))
    fill(eps, "0.1")
    pp = t.get_by_label("p", exact=True)
    fill(pp, "")
    click(btn)
    ui.page.wait_for_timeout(800)
    items.check(is_err(msg) and "请填写" in msg_text(msg), "F0639", "p 清空后运行", "报“请填写”", msg_text(msg))
    fill(pp, "0.1")
    lim.select_option("aarl")
    # 第一阶段样本量建议
    crit = t.get_by_label("样本量建议的准则", exact=True)
    level = t.get_by_label("水平（SDARL 准则用）", exact=True)
    crit.select_option("sdarl")
    fill(level, "0.5")
    sz = t.get_by_role("button", name="第一阶段样本量建议", exact=True)
    click(sz)
    wait_btn(sz, 400)
    ui.shot("样本量建议")
    srows = table_by_head(out, "控制图", "准则", "最小 m") or []
    mval = first_num(srows[1][2]) if len(srows) > 1 else None
    items.check(len(srows) == 2 and mval is not None and mval >= 2 and not is_err(msg), ["F0640", "F0641", "F0642"],
                "准则 SDARL/目标 ≤ 0.5，点“第一阶段样本量建议”", "出表：控制图、准则、最小 m（正整数）、说明、用时", str(srows))
    # 全部控制图都失败时按失败处理（H151）：水平填 0
    fill(level, "0")
    click(sz)
    wait_btn(sz, 120)
    st = stale_state(ui, out)
    items.check(is_err(msg) and st["note"], "H151", "水平填 0（所有控制图都算不成）再点“第一阶段样本量建议”",
                "按失败处理：红字说明原因，旧结果标“这次没算成”，不把一张全是报错的表当新结果", f"提示“{msg_text(msg)}”，状态 {st}")
    r_err = no_raw_error(msg_text(msg))
    items.check(r_err is None, "H151", "看失败时的报错文字", "中文、说人话，不露英文异常和内部名", f"{msg_text(msg)}（{r_err}）")
    mode.select_option("known")


def test_g3_sim_vsi(ui, items):
    """VSI / VSS：Shewhart X̄ 的 h 与固定方案 ARL 和公式对照；EWMA；蒙特卡洛核对；非法输入；改种子标旧"""
    t = _sim(ui)
    p = t.locator("#vsiPanel")
    p.scroll_into_view_if_needed()
    chart = p.get_by_label("控制图", exact=True)
    chart.select_option("xbar")
    items.check(not p.get_by_label("λ", exact=True).is_visible(), ["F0645", "F0646"], "VSI 控制图选 Shewhart X̄", "λ 框隐藏（只有 EWMA 用）",
                f"λ 可见={p.get_by_label('λ', exact=True).is_visible()}")
    fill(p.get_by_label("目标 ARL₀（定 h）", exact=True), "370.4")
    fill(p.get_by_label("固定方案样本量 n0", exact=True), "5")
    fill(p.get_by_label("宽松档 n1", exact=True), "5")
    fill(p.get_by_label("加紧档 n2", exact=True), "5")
    fill(p.get_by_label("偏移 δ（逗号分隔）", exact=True), "0.5, 1")
    fill(p.get_by_label("蒙特卡洛核对（路径数，0 = 不做）", exact=True), "0")
    run = p.get_by_role("button", name="计算 ATS / AATS", exact=True)
    click(run)
    wait_btn(run, 120)
    out, msg = p.locator("#vsiOut"), p.locator("#vsiMsg")
    expect(out.locator("table").first).to_be_visible(timeout=60000)
    ui.shot("VSI")
    txt = out.inner_text()
    h = first_num(re.search(r"h = ([\d.]+)", txt).group(1)) if re.search(r"h = ([\d.]+)", txt) else None
    h_ex = R.shewhart_h_for(370.4)
    items.check(h is not None and abs(h - h_ex) < 0.002, ["F0647", "F0648", "F0649", "F0650", "F0651", "F0652", "F0653", "F0657"],
                "Shewhart X̄、目标 370.4、n0=n1=n2=5，点“计算 ATS / AATS”", f"h = Φ⁻¹(1 − 1/(2·370.4)) = {h_ex:.4f}", f"结果里 h = {h}")
    rows = table_by_head(out, "δ", "ATS", "固定：ARL") or []
    hd = rows[0] if rows else []
    for r in rows[1:]:
        d = float(r[0])
        ex = R.shewhart_arl(h_ex, d, n=5)
        got = first_num(r[hd.index("固定：ARL")])
        items.check(got is not None and abs(got - ex) <= 0.011 * max(1, ex) + 0.01, ["F0655", "F0657"], f"δ={d}：固定方案 ARL",
                    f"1/[Φ(−h+δ√5)+Φ(−h−δ√5)] = {ex:.3f}", str(got))
    # d1 的取法：匹配时在控平均间隔 = 1
    m = re.search(r"在控时平均间隔 ([\d.]+)", txt)
    items.check(m is not None and abs(float(m.group(1)) - 1) < 0.01, "F0654", "d1 取“匹配：在控 ATS 与固定方案相同”",
                "在控时平均抽样间隔 = 1（与固定方案相同）", m.group(0) if m else txt[:200])
    # 蒙特卡洛核对
    fill(p.get_by_label("蒙特卡洛核对（路径数，0 = 不做）", exact=True), "2000")
    click(run)
    wait_btn(run, 180)
    rows = table_by_head(out, "δ", "模拟 ATS ± SE") or []
    ok = True
    for r in rows[1:]:
        hd2 = rows[0]
        a = first_num(r[hd2.index("ATS")])
        s = numbers(r[hd2.index("模拟 ATS ± SE")])
        ok = ok and len(s) >= 2 and abs(s[0] - a) <= 4 * s[1] + 0.05
    items.check(bool(rows) and ok, "F0656", "蒙特卡洛核对填 2000 后再算", "多出“模拟 ATS ± SE”列，与数值解相差在 4 倍标准误内", str(rows))
    # EWMA
    chart.select_option("ewma")
    items.check(p.get_by_label("λ", exact=True).is_visible(), "F0646", "控制图换成 EWMA", "出现 λ 框", "")
    fill(p.get_by_label("蒙特卡洛核对（路径数，0 = 不做）", exact=True), "0")
    click(run)
    wait_btn(run, 180)
    items.check(not is_err(msg) and out.locator("table").count() > 0, "F0645", "EWMA 计算", "出结果表", msg_text(msg))
    # 用我填的 d1
    p.get_by_label("d1 的取法", exact=True).select_option("0")
    fill(p.get_by_label("长间隔 d1", exact=True), "1.5")
    click(run)
    wait_btn(run, 180)
    items.check("d1 = 1.5" in out.inner_text(), ["F0653", "F0654"], "d1 取“用我填的 d1”，填 1.5", "结果里 d1 = 1.5", out.inner_text()[:160])
    # 非法偏移
    fill(p.get_by_label("偏移 δ（逗号分隔）", exact=True), "1, x")
    click(run)
    ui.page.wait_for_timeout(800)
    items.check(is_err(msg) and "vsiDeltas" in invalid_fields(t), "F0655", "偏移 δ 填“1, x”后计算", "报错并贴在偏移框旁",
                f"“{msg_text(msg)}”，标红 {invalid_fields(t)}")
    fill(p.get_by_label("偏移 δ（逗号分隔）", exact=True), "0.5, 1")
    click(run)
    wait_btn(run, 180)
    # 改共享设置里的随机种子 → VSI 结果标旧（H150）
    sd = _lab(t, "随机种子（相同种子结果可复现）")
    reveal(sd)
    fill(sd, "99")
    st = stale_state(ui, out)
    vsi_note = p.get_by_role("status").filter(has_text=re.compile("旧结果")).count() > 0
    dim = out.evaluate("o => o.classList.contains('rs-stale') || !!o.closest('.rs-stale')")
    items.check(vsi_note or dim, ["H150", "F0624"], "VSI 算完后改左侧随机种子", "VSI 结果标“旧结果”", f"VSI 区旧结果提示={vsi_note}，变灰={dim}")
    fill(sd, "20261212")


def test_g3_sim_paper_figures(ui, items):
    """论文图面板：默认几种图、热图与调参曲线、导出、清空、非法偏移"""
    t = _sim(ui)
    select_by_text(_lab(t, "预设场景"), "独立正态 · 均值小偏移")
    pn = ui.page.locator("#simFigsPanel")
    pn.scroll_into_view_if_needed()
    for k in ("heatmap", "tuning"):
        cb = pn.locator(f"input[data-sf={k}]")
        if not cb.is_checked():
            cb.check()
    fill(pn.locator("#sfDeltas"), "0, 0.5, 1, 2")
    pn.locator("#sfPrec").select_option("fast")
    pn.locator("#sfHeat").select_option("lambda_delta")
    pn.locator("#sfTune").select_option("lambda")
    fill(pn.locator("#sfRlDelta"), "1")
    # 面板里的 <label> 没有 for，也不包住输入框：按标签文字找不到这些框（读屏也读不出名字）
    unl = pn.evaluate("p => [...p.querySelectorAll('input:not([type=checkbox]), select')].filter(e => !e.labels || !e.labels.length).map(e => e.id)")
    items.check(not unl, ["F0661", "F0663", "F0664", "F0665", "F0666"], "按标签文字找论文图面板的输入框", "每个输入框都和自己的标签关联（label for）", f"没有关联标签的框：{unl}")
    run = pn.get_by_role("button", name="生成论文图", exact=True)
    click(run)
    wait_btn(run, 600)
    msg, out = pn.locator("#sfMsg"), pn.locator("#sfOut")
    ui.shot("论文图", full_page=True)
    figs = figures(out)
    errs = [e.inner_text() for e in out.locator(".msg.err").all()]
    items.check(len(figs) >= 7 and not errs and not is_err(msg), ["F0661", "F0662", "F0663", "F0664", "F0665", "F0666", "F0667", "H128"],
                "勾上热图和调参曲线、偏移 0,0.5,1,2、快速，点“生成论文图”", "出 ARL 曲线、结果表、热图、调参曲线、运行长度分布、检测延迟、校准收敛等图，没有报错",
                f"提示“{msg_text(msg)}”；图 {figs}；报错 {errs}")
    if figs:
        ex = export_figure(ui, out.locator(".figure").first, fmts=("svg", "pdf"))
        items.check(not any(ex.values()), "F0667", "第一张论文图导出 SVG、PDF", "文件下载成功", str(ex))
    fill(pn.locator("#sfDeltas"), "0, a")
    click(run)
    ui.page.wait_for_timeout(600)
    items.check(is_err(msg) and "逗号" in msg_text(msg), "F0662", "偏移量填“0, a”", "报错“偏移量请用逗号分隔的数字”", msg_text(msg))
    pn.get_by_role("button", name="清空图表", exact=True).click()
    items.check(out.locator(".figure").count() == 0, "F0668", "点“清空图表”", "图全部清掉", f"剩 {out.locator('.figure').count()} 张")


def test_g3_sim_multivariate_t2_and_gamma(ui, items):
    """4 变量 T² 在 ARL₀ = 200 时的控制限 = χ²₀.₉₉₅(4)；伽马噪声下 EWMA / CUSUM 不报看不懂的错"""
    t = _sim(ui)
    select_by_text(_lab(t, "预设场景"), "多元正态 p=3")
    dim = _lab(t, "变量个数 p（1 = 单变量）")
    fill(dim, "4")
    dim.dispatch_event("change")
    rows = _charts(t)
    reveal(rows.first.locator("select").first)
    opt = rows.first.locator("select").first.evaluate("s => [...s.options].find(o => o.value.includes('hotelling'))?.value")
    _set_charts(t, [opt])
    fill(_lab(t, "τ（第几个点开始）"), "1")
    fill(t.get_by_label("偏移量 δ（逗号分隔）", exact=True), "0.25, 1")
    select_by_text(_lab(t, "精度"), "快速")
    tg = _lab(t, "目标在控 ARL₀（所有图都校准到这个值，公平比较）")
    items.check(value(tg) == "200", "F0623", "p=4 时看目标 ARL₀", "默认 200", value(tg))
    btn = t.get_by_role("button", name="运行蒙特卡洛", exact=True)
    t.get_by_label("参数", exact=True).select_option("known")
    click(btn)
    wait_btn(btn, 240)
    out = t.locator("#arlOut")
    rows = table_by_head(out, "控制图", "验证 ARL₀") or []
    ui.shot("T2-p4")
    ex = R.chi2_ppf(1 - 1 / 200, 4)
    if len(rows) >= 2:
        h = first_num(rows[1][1])
        hd = rows[0]
        a1 = first_num(rows[1][hd.index("δ=0.25")]) if "δ=0.25" in hd else None
        items.check(h is not None and abs(h - ex) <= 0.05, ["H130", "F0614", "F0615"], "p=4、ρ=0.5、Hotelling T²、目标 200，运行蒙特卡洛",
                    f"控制限 h = χ²₀.₉₉₅(4) = {ex:.3f}（不是 21.4）", f"h = {h}")
        items.check(a1 is not None and a1 < 200, "H130", "δ=0.25 的 ARL₁", "小于在控 ARL₀ 200", str(a1))
    else:
        items.bad("H130", "p=4 T² 运行蒙特卡洛", "出结果表", f"提示“{msg_text(t.locator('#arlMsg'))}”")
    # 伽马噪声（H138）
    select_by_text(_lab(t, "预设场景"), "右偏 伽马(k=2)")
    _set_charts(t, ["ewma", "cusum"])
    fill(_lab(t, "τ（第几个点开始）"), "1")
    fill(t.get_by_label("偏移量 δ（逗号分隔）", exact=True), "0.5, 1")
    click(btn)
    wait_btn(btn, 240)
    msg = t.locator("#arlMsg")
    fails = [e.inner_text() for e in out.locator(".msg.err").all()]
    errtxt = (msg_text(msg) if is_err(msg) else "") + " ".join(fails)
    items.check(not is_err(msg) and not fails, ["H138", "F0610", "F0612"], "伽马(k=2) 噪声、EWMA + CUSUM，运行蒙特卡洛",
                "两张图都出结果（或给出能看懂的中文说明），不报矩阵奇异之类的英文错误", errtxt[:300] or "两张图都出结果")
    items.check(no_raw_error(errtxt) is None, "H138", "看伽马噪声下的报错文字", "没有英文异常名、内部字段", f"{errtxt[:200] or '没有报错'}（{no_raw_error(errtxt)}）")


@pytest.mark.parametrize("lang", ["en"], indirect=True)
def test_g3_sim_english(ui, items, lang):
    """英文界面：模拟与 ARL 页的文字、下拉选项、aria-label / title / placeholder 没有残留中文；结果区和报错也是英文"""
    arl_subpage(ui, "单条路径与 ARL", "Single path & ARL")
    t = tab(ui)
    reveal(ui.page.locator("#preset"))
    ui.page.locator("#preset").select_option("0")
    ui.page.locator("#length").fill("200")
    ui.page.locator("#runPath").click()
    wait_btn(ui.page.locator("#runPath"), 120)
    reveal(ui.page.locator("#precision"))
    ui.page.locator("#precision").select_option("fast")
    reveal(ui.page.locator("#ftype"))
    ui.page.locator("#ftype").select_option("mean_shift")
    reveal(ui.page.locator("#tau"))
    ui.page.locator("#tau").fill("1")
    reveal(ui.page.locator("#runArl"))
    ui.page.locator("#runArl").click()
    wait_btn(ui.page.locator("#runArl"), 240)
    reveal(ui.page.locator("#runVsi"))
    ui.page.locator("#runVsi").click()
    wait_btn(ui.page.locator("#runVsi"), 120)
    ui.shot("英文-模拟页", full_page=True)
    allow = ("示例", "E2E", "G3")
    tl = text_leaks(t, allow)
    items.check(not tl, "F0607", "英文界面运行单条路径、蒙特卡洛和 VSI 后看整页文字", "没有中文", str(tl[:15]))
    al = attr_leaks(t, allow)
    items.check(not al, "F0622", "英文界面看 aria-label / title / placeholder", "没有中文", str(al[:15]))
    ol = option_leaks(t)
    items.check(not ol, "F0608", "英文界面看各下拉框的选项", "没有中文", str(ol[:15]))
    ui.page.locator("#deltas").fill("1, x")
    ui.page.locator("#runArl").click()
    ui.page.wait_for_timeout(800)
    m = msg_text(ui.page.locator("#arlMsg"))
    items.check(m and not re.search(r"[\u4e00-\u9fff]", m), "H152", "英文界面偏移量填错后运行", "报错是英文", m)
