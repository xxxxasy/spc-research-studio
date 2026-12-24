"""g3 组：仿真实验 › ARL 实验 › ARL₀ 校准与偏移扫描。

一键校准并扫描：校准表（h、独立验证 ARL₀、通过带）、各偏移下的 ARL 表（Shewhart 与精确公式、EWMA / CUSUM 与马尔可夫链对照）、
ARL 曲线（导出）、CSV / LaTeX 下载内容、三种校准方法、后台进度与取消、目标 ARL₀ 随维数改默认值时标旧、控制图多时图例不溢出。
"""
from __future__ import annotations

import csv
import io
import re

import pytest
from playwright.sync_api import expect

import g3_ref as R
from g3_ui import (Items, attr_leaks, download, dump_dom, export_figure, fig_by_title, figures, first_num, invalid_fields, is_err,
                   job_progress_and_cancel, msg_text, no_raw_error, numbers, option_leaks, stale_state, table_by_head, text_leaks, value, wait_btn)
from helpers import arl_subpage, click, fill, reveal, select_by_text, tab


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


def _sweep(ui):
    arl_subpage(ui, "ARL₀ 校准与偏移扫描", "ARL₀ calibration & shift sweep")
    return tab(ui)


def _grid(t, a, b, s):
    fill(t.get_by_label("δ 起点", exact=True), str(a))
    fill(t.get_by_label("δ 终点", exact=True), str(b))
    fill(t.get_by_label("步长", exact=True), str(s))


def test_g3_sweep_calibrate_and_sweep(ui, items):
    """一键校准并扫描：校准通过、ARL 与精确公式 / 马尔可夫链一致；曲线导出；CSV / LaTeX；进度与取消"""
    _preset(ui, "独立正态 · 均值小偏移")
    t = _sweep(ui)
    summ = t.locator("#swSummary").inner_text()
    items.check("3 个控制图" in summ and "种子 20261212" in summ, ["H165", "F0672"], "打开扫描页看“当前设置”一行",
                "写明沿用“模拟”页的过程、3 个控制图、种子", summ)
    fill(t.get_by_label("目标 ARL₀（单变量 370、多元 200）", exact=True), "370")
    fill(t.get_by_label("相对容差（% 目标）", exact=True), "5")
    band = t.locator("#swBand").inner_text()
    items.check("5% × 目标" in band and "18.5" in band, ["F0679", "H158"], "相对容差填 5（%）", "下方写出通过判据 max(5% × 目标, 3·SE)，至少 ±18.5", band)
    t.locator("#swMethod").select_option("mc_bisect")
    t.locator("#swFault").select_option("sim")
    t.locator("#swTau").select_option("1")
    _grid(t, 0, 2, 0.5)
    run = t.get_by_role("button", name="一键校准并扫描", exact=True)
    msg, out = t.locator("#swMsg"), t.locator("#swOut")
    # 进度与取消（H168）
    t.locator("#swPrecision").select_option("fine")
    info = job_progress_and_cancel(ui, run, msg, t, wait_progress_s=15, past_zero=True)
    ui.shot("扫描-取消")
    items.check(info["cancel_btn"] and "已取消" in info["cancelled_msg"] and info["btn_back"], ["F0673", "H168", "H163"],
                "精度“精细”，点“一键校准并扫描”后点“取消”", "有“取消”按钮和进度；取消后 30 秒内提示“已取消”，按钮恢复", str(info))
    pv = [float(v) for v in (info.get("progress_values") or []) if v not in (None, "")]
    items.check(bool(info["pct_text"]) and (any(v > 0 for v in pv) or re.search(r"[1-9]\d*%", info["pct_text"])), "H168",
                "看 15 秒内的进度", "进度不一直停在 0%", f"进度文字“{info['pct_text']}”，进度条 {pv}")
    t.locator("#swPrecision").select_option("std")
    click(run)
    wait_btn(run, 600)
    expect(out.locator(".figure svg").first).to_be_visible(timeout=60000)
    dump_dom(ui, out, "扫描")
    ui.shot("扫描结果", full_page=True)
    cal = table_by_head(out, "控制图", "控制限 h", "最终独立验证 ARL₀") or []
    items.check(len(cal) == 4 and all("通过" in r[3] and "未通过" not in r[3] for r in cal[1:]),
                ["F0673", "F0678", "F0685", "F0686"], "目标 370、容差 5%、蒙特卡洛二分、标准精度，点“一键校准并扫描”",
                "校准表三张图都“✓ 通过”", str(cal))
    exact = {"Shewhart": lambda h, d: R.shewhart_arl(h, d), "EWMA": lambda h, d: R.ewma_arl_markov(0.1, h, d, 301),
             "CUSUM": lambda h, d: R.cusum_arl_markov(0.5, h, d, 121)}
    hs = {}
    for r in cal[1:]:
        k = next((k for k in exact if r[0].startswith(k)), None)
        if not k:
            continue
        h = first_num(r[1])
        hs[k] = h
        a = numbers(r[2])
        ex0 = exact[k](h, 0)
        items.check(len(a) >= 2 and abs(a[0] - ex0) <= 4 * a[1] + 2, "F0673", f"{k}：按校准表的 h 独立算 ARL₀",
                    "与“最终独立验证 ARL₀”相差不超过 4 倍标准误", f"h = {h}，表里 {r[2]}，独立计算 {ex0:.1f}")
    main = table_by_head(out, "δ") or []
    main = next((tb for tb in [table_by_head(out, "δ", "Shewhart")] if tb), main)
    if main:
        hd = main[0]
        for row in main[1:]:
            d = 0.0 if row[0].startswith("0") and "在控" in row[0] else float(row[0])
            for j, nm in enumerate(hd[1:], 1):
                k = next((k for k in exact if nm.startswith(k)), None)
                if not k or k not in hs:
                    continue
                v = numbers(row[j])
                ex = exact[k](hs[k], d)
                items.check(len(v) >= 2 and abs(v[0] - ex) <= 4 * v[1] + 0.1, ["F0682", "F0683", "F0684"], f"{nm}：δ={d} 的 ARL",
                            "与精确公式 / 马尔可夫链相差不超过 4 倍标准误", f"表里 {row[j]}，独立计算 {ex:.2f}")
    items.check(len(main) == 6, ["F0682", "F0683", "F0684"], "δ 起点 0、终点 2、步长 0.5", "主表 5 行：0（在控）、0.5、1、1.5、2", str([r[0] for r in main[1:]]))
    ins = out.locator(".insight").first.inner_text() if out.locator(".insight").count() else ""
    # H143：解读里“校准 ARL₀ = …”应是校准值，独立验证值另写成“独立随机数复核 …”，两者数值不同
    cal = [float(x) for x in re.findall(r"校准 ARL₀ = ([\d.]+)", ins)]
    ind = [float(x) for x in re.findall(r"复核在控 ARL₀ = ([\d.]+)", ins)]
    items.check(bool(cal) and bool(ind) and not (set(cal) & set(ind)), "H143", "看智能解读里的两个 ARL₀",
                "校准值叫“校准 ARL₀”，独立验证值单独写成“独立随机数复核”，不把独立值叫成校准值", f"校准 {cal}；独立复核 {ind}；{ins[:200]}")
    leak = re.findall(r"lambda=|,steady|EWMA\(|CUSUM\(", ins + msg_text(msg))
    items.check(not leak, "H164", "对照表头、解读和状态栏里的图名", "都用同一套显示名（不露 EWMA(lambda=0.1,steady)）", f"出现 {leak}")
    # 曲线：对数刻度开关、导出
    logc = out.get_by_label("纵轴用对数刻度")
    before = out.locator(".figure svg").first.inner_html()
    logc.uncheck()
    after = out.locator(".figure svg").first.inner_html()
    items.check(before != after, "F0675", "取消“纵轴用对数刻度”", "曲线重画成线性刻度", "重画了" if before != after else "没变")
    ex = export_figure(ui, fig_by_title(out, "ARL 曲线"))
    items.check(not any(ex.values()), "F0675", "ARL 曲线“导出 ▾”SVG / PNG / PDF", "三个文件都下载下来", str(ex))
    # CSV
    name, data, _ = download(ui, out.get_by_role("button", name="下载 CSV", exact=True))
    txt = data.decode("utf-8-sig")
    rows = list(csv.reader(io.StringIO("\n".join(l for l in txt.splitlines() if not l.startswith("#")))))
    head = [h.lower() for h in rows[0]] if rows else []
    items.check(len(rows) - 1 == 3 * 5 and any("delta" in h or "δ" in h for h in head), "F0676", "点“下载 CSV”",
                "长表：每行一个控制图 × 偏移，共 15 行", f"文件 {name}，表头 {rows[0] if rows else None}，{len(rows) - 1} 行")
    meta = txt.lower()
    items.check(("seed" in meta or "种子" in meta) and ("tau" in meta or "τ" in meta), "H162", "看 CSV 里有没有种子和 τ",
                "有种子、τ（列或注释行）", f"表头 {rows[0] if rows else None}；注释 {[l for l in txt.splitlines() if l.startswith('#')][:2]}")
    name, data, _ = download(ui, out.get_by_role("button", name="下载 LaTeX 表", exact=True))
    tex = data.decode("utf-8")
    cap = re.search(r"\\caption\{(.+?)\}\s*$", tex, re.S | re.M)
    cap_t = cap.group(1) if cap else tex[:400]
    items.check("\\toprule" in tex and "\\bottomrule" in tex, "F0677", "点“下载 LaTeX 表”", "booktabs 三线表", f"文件 {name}")
    items.check(all(re.search(p, cap_t, re.I) for p in (r"τ|tau", r"种子|seed", r"\d{3,}\s*(次|runs|replications)|运行次数|n\s*=")) and re.search("零状态|CED|稳态|zero", cap_t, re.I),
                "H162", "看 LaTeX 表标题", "写 ARL 口径、τ、运行次数和种子", cap_t[:300])
    # 加入报告（H160）
    add = t.get_by_role("button", name=re.compile("加入报告"))
    items.check(add.count() > 0 and add.first.is_enabled(), "H160", "扫描结果上方找“＋ 加入报告”", "有按钮、可点", f"{add.count()} 个")
    # 改目标 ARL₀ → 旧结果
    fill(t.get_by_label("目标 ARL₀（单变量 370、多元 200）", exact=True), "380")
    st = stale_state(ui, out)
    items.check(st["note"] and st["dim"] and st["add_disabled"] in (True, None), "F0678", "算完后改目标 ARL₀", "结果标旧、“加入报告”不可点", str(st))
    fill(t.get_by_label("目标 ARL₀（单变量 370、多元 200）", exact=True), "370")
    # 非法输入：步长 0、终点空
    fill(t.get_by_label("步长", exact=True), "0")
    click(run)
    wait_btn(run, 30)
    items.check(is_err(msg) and ("swStep" in invalid_fields(t) or "步长" in msg_text(msg)), "F0684", "步长填 0 后扫描",
                "报错说明步长要大于 0，并贴在步长框旁", f"“{msg_text(msg)}”，标红 {invalid_fields(t)}")
    fill(t.get_by_label("步长", exact=True), "0.5")
    fill(t.get_by_label("δ 终点", exact=True), "")
    click(run)
    wait_btn(run, 30)
    items.check(is_err(msg) and "请填写" in msg_text(msg), "F0683", "δ 终点清空后扫描", "报“请填写“δ 终点””", msg_text(msg))
    fill(t.get_by_label("δ 终点", exact=True), "2")
    # 去模拟页按钮
    t.get_by_role("button", name="去“模拟”页改过程、故障或控制图").click()
    on_sim = ui.page.locator("#tab-sim").is_visible()
    items.check(on_sim, "F0672", "点“去“模拟”页改过程、故障或控制图”", "跳到“单条路径与 ARL”分页", f"模拟页可见={on_sim}")


def test_g3_sweep_methods_fault_tau(ui, items):
    """三种校准方法、故障类型、τ 口径；目标 ARL₀ 随维数自动换默认并标旧；控制图多时图例不溢出"""
    _preset(ui, "独立正态 · 均值小偏移")
    t = _sweep(ui)
    run = t.get_by_role("button", name="一键校准并扫描", exact=True)
    msg, out = t.locator("#swMsg"), t.locator("#swOut")
    t.locator("#swPrecision").select_option("fast")
    _grid(t, 0, 1, 0.5)
    res = {}
    for m in ("markov_chain", "robbins_monro"):
        t.locator("#swMethod").select_option(m)
        note = t.locator("#swMethodNote").inner_text()
        click(run)
        wait_btn(run, 600)
        cal = table_by_head(out, "控制图", "控制限 h") or []
        res[m] = (msg_text(msg)[:80], [r[3] for r in cal[1:]], note[:40])
        items.check(not is_err(msg) and len(cal) == 4 and all("通过" in r[3] and "未通过" not in r[3] for r in cal[1:]), "F0685",
                    f"校准方法选“{m}”，快速精度，扫描", "三张图都校准通过，方法说明随之变化", str(res[m]))
    # 故障类型 / τ 口径
    t.locator("#swMethod").select_option("markov_chain")
    t.locator("#swFault").select_option("sd_scale")
    t.locator("#swTau").select_option("cyclic")
    click(run)
    wait_btn(run, 600)
    txt = out.inner_text()
    items.check(not is_err(msg) and re.search("标准差放大|sd_scale", msg_text(msg)) and "循环稳态" in txt, ["F0680", "F0681"],
                "故障类型选“标准差放大”、故障起点选“循环稳态”，扫描", "状态栏写故障 sd_scale，主表标题写循环稳态检测延迟", f"“{msg_text(msg)[:100]}”")
    t.locator("#swFault").select_option("sim")
    t.locator("#swTau").select_option("1")
    # 维数 → 默认目标 200，已有结果标旧（H166）
    reveal(t.get_by_label("变量个数 p（1 = 单变量）", exact=True))
    dim = t.get_by_label("变量个数 p（1 = 单变量）", exact=True)
    dim.fill("3")
    dim.dispatch_event("change")
    tg = value(t.locator("#swTarget"))
    st = stale_state(ui, out)
    items.check(tg == "200" and st["note"], ["H166", "F0678"], "扫描后在共用设置里把变量个数改成 3（没手动改过目标）",
                "目标 ARL₀ 自动换成 200，已有结果标旧", f"目标 {tg}，状态 {st}")
    dim.fill("1")
    dim.dispatch_event("change")
    # 16 张图：软件一次最多比较 8 张（H167 图例溢出因此不会出现）；先看 16 张时的提示，再用 8 张看图例
    ch = t.locator("#charts > .chart-item")
    reveal(ch.first.locator("select").first)
    while ch.count() < 16:
        t.get_by_role("button", name="＋ 加一个控制图").click()
    for i in range(3, 16):
        ch.nth(i).locator("input[type=number]").first.fill(f"{0.13 + 0.02 * i:.2f}")
    click(run)
    wait_btn(run, 900)
    m16 = msg_text(msg)
    items.check(is_err(msg) and "8" in m16 and no_raw_error(m16) is None, "H167", "加到 16 张控制图后扫描",
                "拦下并用中文说清一次最多几张", m16[:120])
    while ch.count() > 8:
        ch.nth(ch.count() - 1).get_by_role("button", name=re.compile("删除")).click()
    click(run)
    wait_btn(run, 900)
    fig = fig_by_title(out, "ARL 曲线")
    ui.shot("8 张图的图例", full_page=True)
    over = fig.locator("svg").evaluate("""s => { const vb = s.viewBox.baseVal; const bad = [];
        s.querySelectorAll('text').forEach(t => { const b = t.getBBox(); if (b.y + b.height > vb.height + 1 || b.x + b.width > vb.width + 1) bad.push(t.textContent); });
        return bad; }""")
    if is_err(msg) and "重复" in msg_text(msg):
        items.skip("H167", "8 张控制图（上限）扫描后看 ARL 曲线", f"脚本加的几张图参数撞成了重复（{msg_text(msg)[:60]}），没出图，图例没看成")
    else:
        items.check(not is_err(msg) and not over, "H167", "8 张控制图（上限）扫描后看 ARL 曲线", "图例都在图框内", f"超出的文字 {over[:6]}；提示 {msg_text(msg)[:80]}")
    while ch.count() > 3:
        ch.nth(ch.count() - 1).get_by_role("button", name=re.compile("删除")).click()


@pytest.mark.parametrize("lang", ["en"], indirect=True)
def test_g3_sweep_english(ui, items, lang):
    """英文界面：扫描页的文字、选项、属性没有残留中文"""
    arl_subpage(ui, "ARL₀ 校准与偏移扫描", "ARL₀ calibration & shift sweep")
    t = tab(ui)
    t.locator("#swPrecision").select_option("fast")
    t.locator("#swMethod").select_option("markov_chain")
    t.locator("#swRun").click()
    wait_btn(t.locator("#swRun"), 300)
    ui.shot("英文-扫描", full_page=True)
    allow = ("E2E", "G3")
    items.check(not text_leaks(t, allow), "F0673", "英文界面扫描后看整页文字", "没有中文", str(text_leaks(t, allow)[:15]))
    items.check(not attr_leaks(t, allow), "F0678", "英文界面看属性", "没有中文", str(attr_leaks(t, allow)[:15]))
    items.check(not option_leaks(t), "F0685", "英文界面看下拉选项", "没有中文", str(option_leaks(t)[:15]))
