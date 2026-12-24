"""g3 组：案例应用 › 分析（统计分析页）。

正态性、过程能力（四种组内 σ、Box-Cox、单侧下限、目标值）、非正态能力（后台任务）、六合图、合理子组、容差区间、13 种假设检验。
关键数字（W / p、Cp / Cpk / Pp / Ppk 和置信区间、t / F / χ² / U / W⁺、k 因子）用 g3_ref（numpy + scipy，教科书公式）独立核对；
异常输入（假设值清空、σ₀ = 0、同一列两用、规格上限填错、全部相同、每组 2 个值、极小尺度）、默认选列（第一列是序号 / 时间）、旧结果标记、英文界面。
"""
from __future__ import annotations

import math
import re

import numpy as np
import pytest
from playwright.sync_api import expect

import g3_data as D
import g3_ref as R
from conftest import OUT
from g3_ui import (Items, go, attr_leaks, close, dump_dom, export_figure, fig_by_title, figures, first_num, import_csv, invalid_fields, is_err,
                   kv_table, msg_text, no_raw_error, numbers, option_leaks, pick_ds, select_multi, stale_state, table_by_head, text_leaks,
                   value, wait_btn)
from helpers import click, fill, nav, reveal, select_by_text, tab

NAME = "G3-分析数据"


@pytest.fixture
def items(ui, request):
    it = Items(ui, ui.name)
    yield it
    it.save()


@pytest.fixture(scope="module")
def mdata():
    return D.measure(OUT / "g3_data")


def _page(ui, ds=NAME):
    go(ui, "analysis")
    t = tab(ui)
    pick_ds(t.get_by_label("数据集", exact=True), ds)
    return t


def _kind(t, v):
    sel = t.get_by_label("分析", exact=True)
    reveal(sel)
    sel.select_option(v)


def _run(t, timeout=120):
    btn = t.get_by_role("button", name="计算", exact=True)
    click(btn)
    wait_btn(btn, timeout)
    return t.locator("#anMsg"), t.locator("#anOut")


def test_g3_analysis_normality_capability(ui, items, mdata):
    """正态性（W、p 与 scipy 一致）、过程能力（Cp/Cpk/Pp/Ppk、置信区间、四种组内 σ、Box-Cox、单侧下限、目标值）、旧结果"""
    import_csv(ui, mdata["path"], NAME)
    t = _page(ui)
    x, life = mdata["x"], mdata["life"]
    col = t.get_by_label("数据列", exact=True)
    items.check(value(col) == "x", ["F0720", "F0724", "H193"], "选数据集（第一列是“序号”）", "数据列默认选测量列 x，不选序号", value(col))
    _kind(t, "normality")
    msg, out = _run(t)
    rows = table_by_head(out, "检验", "统计量", "p 值") or []
    ui.shot("正态性")
    sw = R.shapiro(x)
    sw_row = next((r for r in rows if r[0] == "Shapiro-Wilk"), None)
    if sw and sw_row:
        items.check(close(first_num(sw_row[1]), sw["W"], abs_=2e-4) and close(first_num(sw_row[2]), sw["p"], abs_=2e-3), ["F0721", "F0755"],
                    "分析选正态性检验，数据列 x，点“计算”", f"Shapiro-Wilk W = {sw['W']:.4f}、p = {sw['p']:.4f}（scipy）", str(sw_row))
    else:
        items.bad(["F0721", "F0755"], "正态性检验", "出 Shapiro-Wilk 行", str(rows))
    concl = " ".join(r[-1] for r in rows[1:])
    items.check("相容" in concl and not re.search(r"是正态|服从正态", concl), "H194", "p ≥ 0.05 时看结论", "写“与正态分布相容”，不说“是正态分布”", concl)
    desc = table_by_head(out, "n", "缺失", "均值", "标准差") or []
    if len(desc) > 1:
        hd = desc[0]
        items.check(desc[1][hd.index("n")] == "40" and close(first_num(desc[1][hd.index("均值")]), x.mean(), abs_=1e-3) and
                    close(first_num(desc[1][hd.index("标准差")]), x.std(ddof=1), abs_=1e-3), "F0721", "看描述统计", f"n = 40、均值 {x.mean():.4f}、标准差 {x.std(ddof=1):.4f}", str(desc[1]))
    ex = export_figure(ui, fig_by_title(out, "正态概率图"))
    items.check(not any(ex.values()), "F0756", "“正态概率图”导出 SVG / PNG / PDF", "三个文件都下载下来", str(ex))
    # 拒绝正态时：检查项不能写“没有拒绝正态”（H229）
    select_by_text(col, re.compile(r"^寿命"))
    msg, out = _run(t)
    chk = " ".join(li.inner_text() for li in out.locator(".insight li").all())
    rows = table_by_head(out, "检验", "统计量", "p 值") or []
    items.check(any("不像正态" in r[-1] for r in rows[1:]) and "没有拒绝正态" not in chk, "H229", "对右偏的“寿命”列做正态性检验",
                "结论“不像正态分布”，智能解读的检查项不写“没有拒绝正态”", f"{rows[1:]}；检查项 {chk[:200]}")
    # ---------------- 过程能力
    select_by_text(col, re.compile(r"^x(\s|$)"))
    _kind(t, "capability")
    fill(t.get_by_label("规格下限", exact=True), "8.5")
    fill(t.get_by_label("规格上限", exact=True), "12")
    fill(t.get_by_label("目标值", exact=True), "")
    t.get_by_label("子组", exact=True).select_option("none")
    t.get_by_label("组内标准差的估计方法", exact=True).select_option("auto")
    t.get_by_label("非正态处理", exact=True).select_option("none")
    fill(t.get_by_label("能力指数置信水平", exact=True), "0.95")
    t.get_by_label("置信区间", exact=True).select_option("two")
    msg, out = _run(t)
    dump_dom(ui, out, "过程能力")
    ui.shot("过程能力")
    ref = R.capability_individuals(x, 8.5, 12)
    sw_ex = ref["sd_within"] * 1.128 / 1.128379   # d₂(2) = 2/√π = 1.128379（精确值）
    cap = {r[0]: r[1:] for r in (table_by_head(out, "组内（Cp 系列）", "整体（Pp 系列）") or [])[1:]}
    m = sw_ex
    want = {"Cp": 3.5 / (6 * m), "Cpk": min(12 - ref["mean"], ref["mean"] - 8.5) / (3 * m), "Pp": ref["Pp"], "Ppk": ref["Ppk"]}
    got = {"Cp": first_num((cap.get("Cp / Pp") or ["", ""])[0]), "Pp": first_num((cap.get("Cp / Pp") or ["", ""])[1]),
           "Cpk": first_num((cap.get("Cpk / Ppk") or ["", ""])[0]), "Ppk": first_num((cap.get("Cpk / Ppk") or ["", ""])[1])}
    items.check(all(close(got[k], want[k], abs_=0.0015) for k in want), ["F0721", "F0739", "F0740", "F0742", "F0745", "F0755"],
                "过程能力，LSL 8.5、USL 12、单值数据、组内 σ 默认（MR̄/d₂）", "Cp、Cpk、Pp、Ppk 与 Montgomery 公式一致（组内 σ = MR̄/1.1284，整体 σ = S）",
                f"显示 {got}，独立计算 { {k: round(v, 4) for k, v in want.items()} }")
    para = out.inner_text()
    ci = re.search(r"Ppk 的 95% 置信区间 \[([\d.]+), ([\d.]+)\]", para)
    n = len(x)
    se = math.sqrt(1 / (9 * n) + want["Ppk"] ** 2 / (2 * (n - 1)))
    z = R.norm_ppf(0.975)
    items.check(ci is not None and close(float(ci.group(1)), want["Ppk"] - z * se, abs_=0.003) and close(float(ci.group(2)), want["Ppk"] + z * se, abs_=0.003),
                ["F0748", "F0749"], "看 Ppk 的 95% 置信区间", f"Bissell 近似 [{want['Ppk'] - z * se:.4f}, {want['Ppk'] + z * se:.4f}]", ci.group(0) if ci else para[:200])
    ex = export_figure(ui, fig_by_title(out, "能力直方图"), fmts=("svg", "png"))
    items.check(not any(ex.values()), "F0757", "“能力直方图”导出", "下载成功", str(ex))
    # 单侧下限
    t.get_by_label("置信区间", exact=True).select_option("lower")
    msg, out = _run(t)
    lw = table_by_head(out, "指数", "估计值", "下限", "方法") or []
    pk = next((r for r in lw if r[0] == "Ppk"), None)
    items.check(pk is not None and close(first_num(pk[2]), want["Ppk"] - R.norm_ppf(0.95) * se, abs_=0.003) and "单侧" in out.inner_text(), "F0749",
                "置信区间选“单侧下限”", f"表头写单侧置信下限，Ppk 下限 = {want['Ppk'] - R.norm_ppf(0.95) * se:.4f}", str(pk))
    t.get_by_label("置信区间", exact=True).select_option("two")
    # 四种组内 σ
    for mode, lab, size, want_sd in (("median_mr", "单值：移动极差中位数", None, np.median(np.abs(np.diff(x))) / 0.954),
                                      ("rbar", "有子组：平均极差", 5, (x.reshape(8, 5).max(1) - x.reshape(8, 5).min(1)).mean() / 2.326),
                                      ("sbar", "有子组：平均标准差", 5, x.reshape(8, 5).std(1, ddof=1).mean() / R.c4(5)),
                                      ("auto", "默认（有子组：合并标准差）", 5, math.sqrt(x.reshape(8, 5).var(1, ddof=1).mean()) / R.c4(33))):
        if size:
            t.get_by_label("子组", exact=True).select_option("size")
            fill(t.get_by_label("子组大小", exact=True), str(size))
        else:
            t.get_by_label("子组", exact=True).select_option("none")
        t.get_by_label("组内标准差的估计方法", exact=True).select_option(mode)
        msg, out = _run(t)
        sd = cap_sd = first_num(({r[0]: r[1:] for r in (table_by_head(out, "组内（Cp 系列）") or [])[1:]}.get("标准差") or [""])[0])
        items.check(not is_err(msg) and sd is not None and close(sd, want_sd, rel=0.002, abs_=2e-4), ["F0745", "F0742", "F0744"],
                    f"组内 σ 选“{lab}”{'，每 5 行一个子组' if size else ''}", f"组内标准差 = {want_sd:.5f}", f"显示 {sd}；{msg_text(msg)[:80]}")
    # 按一列分组：子组列默认挑分组列（不挑测量列，H197）
    t.get_by_label("子组", exact=True).select_option("column")
    sc = value(t.get_by_label("子组列", exact=True))
    items.check(sc in ("组别", "批次"), ["F0743", "H197"], "子组选“按一列分组”", "子组列默认挑分组列（批次 / 组别），不挑测量列 x", sc)
    t.get_by_label("子组", exact=True).select_option("none")
    t.get_by_label("组内标准差的估计方法", exact=True).select_option("auto")
    # Box-Cox（寿命列）
    select_by_text(col, re.compile(r"^寿命"))
    fill(t.get_by_label("规格下限", exact=True), "")
    fill(t.get_by_label("规格上限", exact=True), "15")
    t.get_by_label("非正态处理", exact=True).select_option("boxcox")
    items.check(t.get_by_label("λ（空着则自动估计）", exact=True).is_visible(), ["F0746", "F0747"], "非正态处理选 Box-Cox", "出现 λ 框", "")
    msg, out = _run(t)
    bc = re.search(r"最大似然 λ = ([-\d.]+)", out.inner_text())
    lam = float(bc.group(1)) if bc else None
    lam_ref = None
    try:
        from scipy import stats as st
        lam_ref = float(st.boxcox_normmax(life, method="mle"))
    except Exception:   # noqa: BLE001
        pass
    items.check(bc is not None and (lam_ref is None or abs(lam - lam_ref) < 0.01), ["F0746", "F0747"], "“寿命”列，USL 15，Box-Cox，λ 空着",
                f"写出最大似然 λ（scipy boxcox_normmax = {lam_ref}）", bc.group(0) if bc else out.inner_text()[:200])
    fill(t.get_by_label("λ（空着则自动估计）", exact=True), "0")
    msg, out = _run(t)
    items.check("本次使用 λ = 0" in out.inner_text().replace("0.000", "0"), "F0747", "λ 填 0", "按填的 λ = 0（对数变换）计算", re.findall(r"本次使用 λ = [-\d.]+", out.inner_text()))
    t.get_by_label("非正态处理", exact=True).select_option("johnson")
    msg, out = _run(t)
    jt = out.inner_text()
    items.check(not is_err(msg) and "Johnson" in jt, "F0746", "非正态处理选 Johnson", "写出 Johnson 族和变换前后的正态性 p", msg_text(msg) or jt[:150])
    ins = out.locator(".insight").first.inner_text() if out.locator(".insight").count() else ""
    items.check("变换" in ins, "H214", "Johnson 变换后看智能解读", "识别为“已变换”的数据", ins[:200])
    t.get_by_label("非正态处理", exact=True).select_option("none")
    # 目标值远离规格（H235）：要么很快算完，要么马上说明填错
    select_by_text(col, re.compile(r"^x(\s|$)"))
    fill(t.get_by_label("规格下限", exact=True), "8.5")
    fill(t.get_by_label("规格上限", exact=True), "12")
    fill(t.get_by_label("目标值", exact=True), "74")
    import time as _t
    t0 = _t.time()
    msg, out = _run(t, 60)
    dt = _t.time() - t0
    items.check(dt < 10 and is_err(msg) and "目标" in msg_text(msg), ["F0741", "H235"], "目标值填 74（远在规格外）", "10 秒内说明目标值不在规格之间",
                f"用时 {dt:.1f} 秒，提示“{msg_text(msg)}”")
    fill(t.get_by_label("目标值", exact=True), "10.3")
    msg, out = _run(t, 60)
    cpm = re.search(r"Cpm = ([\d.]+)", out.inner_text())
    tau2 = (x.std(ddof=1)) ** 2 + (x.mean() - 10.3) ** 2   # Minitab：Cpm 的 σ 用 √(S² + (x̄ − T)²)
    want_cpm = 3.5 / (6 * math.sqrt(tau2))
    items.check(cpm is not None and abs(float(cpm.group(1)) - want_cpm) <= 0.006, "F0741", "目标值填 10.3", f"Cpm ≈ (USL−LSL)/(6√(S²+(x̄−T)²)) = {want_cpm:.3f}",
                cpm.group(0) if cpm else "没有 Cpm")
    fill(t.get_by_label("目标值", exact=True), "")
    # 规格上限填 -4（H195）：报错 + 旧结果不能当新的
    fill(t.get_by_label("规格上限", exact=True), "-4")
    msg, out = _run(t)
    st_ = stale_state(ui, out)
    items.check(is_err(msg) and st_["note"] and st_["add_disabled"] in (True, None), ["H195", "F0740"], "规格上限改成 -4 后计算",
                "报错；右侧旧的 Cpk 标“这是上一次输入的结果”、加入报告不可点", f"提示“{msg_text(msg)}”，状态 {st_}")
    fill(t.get_by_label("规格上限", exact=True), "12")
    msg, out = _run(t)
    _kind(t, "normality")
    st_ = stale_state(ui, out)
    items.check(st_["note"], "H195", "算完过程能力后把分析换成正态性", "右侧能力结果标旧", str(st_))
    # 置信水平填 1：报错贴框
    _kind(t, "capability")
    fill(t.get_by_label("能力指数置信水平", exact=True), "1")
    msg, out = _run(t)
    items.check(is_err(msg) and no_raw_error(msg_text(msg)) is None and "anCapConf" in invalid_fields(t), "F0748", "能力指数置信水平填 1",
                "中文报错（范围）贴在框旁", f"“{msg_text(msg)}”，标红 {invalid_fields(t)}")
    fill(t.get_by_label("能力指数置信水平", exact=True), "0.95")


def test_g3_analysis_nonnormal_sixpack_rational_tolerance(ui, items, mdata):
    """非正态能力（后台任务）、六合图、合理子组（方差分析 F 与 numpy 一致）、容差区间（k 因子与 Howe / 精确 / 非中心 t 一致）"""
    import_csv(ui, mdata["path"], NAME)
    t = _page(ui)
    x, life = mdata["x"], mdata["life"]
    col = t.get_by_label("数据列", exact=True)
    _kind(t, "nonnormal")
    select_by_text(col, re.compile(r"^寿命"))
    fill(t.get_by_label("规格下限", exact=True), "")
    fill(t.get_by_label("规格上限", exact=True), "15")
    t.get_by_label("分布", exact=True).select_option("auto")
    import time as _t
    t0 = _t.time()
    msg, out = _run(t, 180)
    dt = _t.time() - t0
    ui.shot("非正态能力")
    txt = out.inner_text()
    rk = table_by_head(out, "分布", "AD", "p 值") or []
    items.check(not is_err(msg) and len(rk) >= 5 and dt < 60, ["F0721", "F0750", "H237"], "非正态能力，“寿命”列，USL 15，分布“自动”",
                "60 秒内出分布识别表和百分位法 Ppk", f"用时 {dt:.1f} 秒；{len(rk) - 1} 个分布；{msg_text(msg)[:80]}")
    items.check(bool(rk) and rk[1][0] in ("对数正态", "三参数对数正态", "3 参数对数正态"), "F0750", "看自动选出的分布", "对数正态类排第一（数据是对数正态生成的）",
                str([r[0] for r in rk[1:4]]))
    t.get_by_label("分布", exact=True).select_option("normal")
    msg, out = _run(t, 120)
    pi = {r[0]: r[1] for r in (table_by_head(out, "指数", "百分位法") or [])[1:]}
    m, s = life.mean(), life.std(ddof=1)
    ppu = (15 - m) / (3 * s)
    items.check(pi.get("PPU") is not None and close(first_num(pi["PPU"]), ppu, abs_=0.003), "F0750", "分布选“正态”", f"百分位法 PPU = (USL − x̄)/(3s) = {ppu:.3f}", str(pi))
    # 六合图
    select_by_text(col, re.compile(r"^x(\s|$)"))
    _kind(t, "sixpack")
    fill(t.get_by_label("规格下限", exact=True), "8.5")
    fill(t.get_by_label("规格上限", exact=True), "12")
    t.get_by_label("子组", exact=True).select_option("size")
    fill(t.get_by_label("子组大小", exact=True), "5")
    msg, out = _run(t)
    figs = figures(out)
    ui.shot("六合图", full_page=True)
    items.check(not is_err(msg) and len(figs) >= 5, ["F0721", "F0742", "F0744"], "能力六合图，每 5 行一个子组", "画出 X̄ 图、R/S 图、最后几个子组、直方图、概率图、能力图",
                f"{figs}；{msg_text(msg)[:80]}")
    # 合理子组
    _kind(t, "rational")
    msg, out = _run(t)
    an = table_by_head(out, "来源", "自由度", "平方和", "均方", "F") or []
    g = [x[i * 5:(i + 1) * 5] for i in range(8)]
    ref = R.anova_oneway(g)
    fb = next((r for r in an if r[0] == "子组间"), None)
    items.check(fb is not None and close(first_num(fb[4]), ref["F"], abs_=2e-3) and close(first_num(fb[5]), ref["p"], abs_=2e-3), ["F0721", "F0744"],
                "合理子组检验，每 5 行一组", f"子组间 F = {ref['F']:.4f}、p = {ref['p']:.4f}（单因子方差分析）", str(fb))
    t.get_by_label("子组", exact=True).select_option("size")
    fill(t.get_by_label("子组大小", exact=True), "1")
    msg, out = _run(t)
    items.check(is_err(msg) and no_raw_error(msg_text(msg)) is None, "F0744", "子组大小填 1", "中文报错（至少 2）", msg_text(msg))
    fill(t.get_by_label("子组大小", exact=True), "5")
    # 容差区间
    _kind(t, "tolerance")
    fill(t.get_by_label("覆盖比例 p", exact=True), "0.9")
    fill(t.locator("#anTolConf"), "0.95")
    t.get_by_label("区间", exact=True).select_option("two")
    t.get_by_label("双侧 k 因子", exact=True).select_option("exact")
    msg, out = _run(t, 120)
    ui.shot("容差区间")
    txt = out.inner_text()
    kk = re.search(r"双侧 k：精确 ([\d.]+)，Howe ([\d.]+)，Guenther ([\d.]+)", txt)
    howe = R.tolerance_k_howe(40, 0.9, 0.95)
    ex = R.tolerance_k_exact(40, 0.9, 0.95)
    items.check(kk is not None and abs(float(kk.group(2)) - howe) < 2e-4 and (ex is None or abs(float(kk.group(1)) - ex) < 5e-4),
                ["F0751", "F0752", "F0753", "F0754"], "容差区间 p = 0.9、置信 0.95、双侧、精确", f"Howe k = {howe:.4f}；精确 k = {ex}（数值积分）",
                kk.group(0) if kk else txt[:200])
    nrow = next((r for r in (table_by_head(out, "方法", "下限", "上限") or []) if r[0].startswith("正态")), None)
    if kk and nrow:
        k = float(kk.group(1))
        items.check(close(first_num(nrow[1]), x.mean() - k * x.std(ddof=1), abs_=2e-4) and close(first_num(nrow[2]), x.mean() + k * x.std(ddof=1), abs_=2e-4),
                    "F0753", "正态容差区间的上下限", "x̄ ∓ k·s", str(nrow))
    npr = next((r for r in (table_by_head(out, "方法", "下限", "上限") or []) if r[0].startswith("非参数")), None)
    conf_np = 1 - 40 * 0.9 ** 39 + 39 * 0.9 ** 40
    items.check(npr is not None and npr[1] == "—" and "46" in npr[3], "F0753", "非参数容差区间（n = 40）",
                f"用最小、最大值时实际置信水平只有 {conf_np:.3f} < 0.95，应说明样本不足（至少 46 个）", str(npr))
    t.get_by_label("区间", exact=True).select_option("lower")
    msg, out = _run(t, 120)
    kl = re.search(r"正态（k = ([\d.]+)）", out.inner_text())
    k1 = R.tolerance_k_one_sided(40, 0.9, 0.95)
    items.check(kl is not None and (k1 is None or abs(float(kl.group(1)) - k1) < 5e-4), "F0753", "区间选“单侧下限”", f"k = 非中心 t 分位数 / √n = {k1}",
                kl.group(0) if kl else out.inner_text()[:200])
    t.get_by_label("区间", exact=True).select_option("two")
    t.get_by_label("双侧 k 因子", exact=True).select_option("howe")
    msg, out = _run(t, 120)
    kh = re.search(r"正态（k = ([\d.]+)）", out.inner_text())
    items.check(kh is not None and abs(float(kh.group(1)) - howe) < 2e-4, "F0754", "双侧 k 因子选 Howe", f"k = {howe:.4f}", kh.group(0) if kh else "")
    # 正态性被拒绝（寿命）：标题不能还给正态区间当结论（H231）
    select_by_text(col, re.compile(r"^寿命"))
    t.get_by_label("双侧 k 因子", exact=True).select_option("exact")
    msg, out = _run(t, 120)
    ins = out.locator(".insight .ihl").first.inner_text() if out.locator(".insight .ihl").count() else ""
    items.check("不像正态" in ins or "不可信" in ins, "H231", "对右偏的“寿命”列算容差区间", "智能解读标题说明正态区间不可信，不直接给正态区间", ins)
    # 覆盖比例 1.5：报错
    fill(t.get_by_label("覆盖比例 p", exact=True), "1.5")
    msg, out = _run(t)
    items.check(is_err(msg) and no_raw_error(msg_text(msg)) is None, "F0751", "覆盖比例 p 填 1.5", "中文报错说明范围", msg_text(msg))


def _test(t, v):
    _kind(t, "test")
    sel = t.get_by_label("检验", exact=True)
    sel.select_option(v)


def _scal(out):
    return kv_table(out, "项目", "值")


def test_g3_analysis_hypothesis_tests(ui, items, mdata):
    """13 种假设检验：统计量、自由度、p 值与教科书公式一致；单侧界、置信水平、汇总数；异常输入"""
    import_csv(ui, mdata["path"], NAME)
    sp = D.special(OUT / "g3_data")
    import_csv(ui, sp["path"], "G3-异常数据")
    t = _page(ui)
    x, y, grp, batch, ok = mdata["x"], mdata["y"], mdata["grp"], mdata["batch"], mdata["ok"]
    col = t.get_by_label("数据列", exact=True)
    alt, conf = t.get_by_label("备择假设", exact=True), t.locator("#anConf")

    def run_and_read():
        msg, out = _run(t)
        return msg, out, _scal(out)

    def stat(sc):
        """检验结果表的第一行就是统计量（t、F、χ²、W、U、事件数……）。"""
        return first_num(next(iter(sc.values()))) if sc else None

    # 单样本 t
    _test(t, "t_one")
    select_by_text(col, re.compile(r"^x(\s|$)"))
    fill(t.get_by_label("假设均值 μ₀", exact=True), "10")
    alt.select_option("two-sided")
    fill(conf, "0.95")
    msg, out, sc = run_and_read()
    e = R.t_one(x, 10)
    ui.shot("t 检验")
    items.check(close(stat(sc), e["t"], abs_=2e-3) and close(first_num(sc.get("p 值")), e["p"], abs_=2e-4) and close(first_num(sc.get("自由度")), 39, abs_=0),
                ["F0722", "F0735", "F0737", "F0738"], "单样本 t，μ₀ = 10，双侧，95%", f"t = {e['t']:.4f}、df = 39、p = {e['p']:.5f}", str(sc))
    ciw = R.t_ppf(0.975, 39) * x.std(ddof=1) / math.sqrt(40)
    cis = next((v for k, v in sc.items() if "置信区间" in k), "")
    cv = numbers(cis)
    items.check(len(cv) >= 2 and close(cv[0], x.mean() - ciw, abs_=2e-3) and close(cv[1], x.mean() + ciw, abs_=2e-3), "F0738", "看 95% 置信区间",
                f"[{x.mean() - ciw:.4f}, {x.mean() + ciw:.4f}]", cis)
    alt.select_option("greater")
    msg, out, sc = run_and_read()
    cis = next((v for k, v in sc.items() if "置信" in k), "")
    items.check(close(first_num(sc.get("p 值")), R.t_sf(e["t"], 39), abs_=2e-4) and "单侧下限" in cis and "—" not in cis, ["F0737", "H196"],
                "备择假设选“大于”", f"p = {R.t_sf(e['t'], 39):.5f}；置信界写“单侧下限”，另一端写参数范围而不是“—”", f"p {sc.get('p 值')}，置信界 {cis}")
    alt.select_option("two-sided")
    fill(conf, "0.9")
    msg, out, sc = run_and_read()
    verdict = out.locator("p").filter(has_text=re.compile("原假设")).first.inner_text()
    items.check("0.1" in verdict and ("10%" in verdict or "90" in verdict) and "0.05" not in verdict, ["H213", "F0738"], "置信水平改成 0.90", "结论句按 α = 0.1 写（不写死 0.05）", verdict)
    fill(conf, "0.95")
    # 假设值清空（H234）
    fill(t.get_by_label("假设均值 μ₀", exact=True), "")
    msg, out = _run(t)
    items.check(is_err(msg) and "请填写" in msg_text(msg), ["H234", "F0735"], "假设均值清空后计算", "报“请填写”，不按 μ₀ = 0 检验", msg_text(msg))
    fill(t.get_by_label("假设均值 μ₀", exact=True), "10")
    # 双样本 t（一列 + 分组列）
    _test(t, "t_two")
    lay = t.get_by_label("两组数据的格式", exact=True)
    lay.select_option("by")
    by = t.get_by_label("分组列", exact=True)
    items.check(value(by) in ("组别", "批次"), ["F0726", "H200"], "双样本 t，格式“一列数据 + 一列分组”", "分组列默认挑文字分组列，不和数据列 x 同一列", value(by))
    by.select_option("组别")
    t.get_by_label("方差", exact=True).select_option("0")
    fill(t.get_by_label("假设的均值差 μ₁ − μ₂", exact=True), "0")
    msg, out, sc = run_and_read()
    e = R.welch(x[grp == "A"], x[grp == "B"])
    items.check(close(stat(sc), e["t"], abs_=2e-3) and close(first_num(sc.get("p 值")), e["p"], abs_=2e-4) and close(first_num(sc.get("自由度")), e["df"], abs_=0.01),
                ["F0722", "F0725", "F0726", "F0736"], "双样本 t（Welch），x 按组别", f"t = {e['t']:.4f}、df = {e['df']:.2f}、p = {e['p']:.5f}", str(sc))
    hyp = out.inner_text()
    items.check(re.search(r"第 1 组[^。]*A|μ₁[^。]*A|A[^。]{0,8}第 1 组", hyp) is not None, "H224", "看双样本检验的说明", "写明第 1 组 / μ₁ 是哪一组（A）", hyp[:300])
    ctx = t.locator(".rs-ctx").first.inner_text() if t.locator(".rs-ctx").count() else ""
    items.check("组别" in ctx, "H233", "看结果上方“本结果：”", "写出分组列（组别）", ctx)
    t.get_by_label("方差", exact=True).select_option("1")
    msg, out, sc = run_and_read()
    e = R.pooled_t(x[grp == "A"], x[grp == "B"])
    items.check(close(first_num(sc.get("p 值")), e["p"], abs_=2e-4) and close(first_num(sc.get("自由度")), 38, abs_=0), "F0736", "方差选“假定相等”",
                f"合并方差 t：df = 38、p = {e['p']:.5f}", str(sc))
    by.select_option("x")
    msg, out = _run(t)
    items.check(is_err(msg) and "同一列" in msg_text(msg), ["H200", "F0726"], "分组列也选 x", "拦下：同一列不能既当数值又当分组", msg_text(msg))
    by.select_option("组别")
    lay.select_option("cols")
    c2 = t.get_by_label("第 2 列", exact=True)
    c2.select_option("x")
    msg, out = _run(t)
    items.check(is_err(msg) and "同一列" in msg_text(msg), ["H208", "H204", "F0727"], "格式“每组一列”，第 2 列也选 x", "拦下并说明两组选了同一列", msg_text(msg))
    c2.select_option("y")
    msg, out, sc = run_and_read()
    e = R.welch(x, y) if value(t.get_by_label("方差", exact=True)) == "0" else R.pooled_t(x, y)
    items.check(close(first_num(sc.get("p 值")), e["p"], abs_=2e-4), "F0727", "每组一列：x 对 y", f"p = {e['p']:.5f}", str(sc))
    # 配对 t
    _test(t, "t_paired")
    t.get_by_label("第 2 列", exact=True).select_option("y")
    fill(t.get_by_label("假设的平均差（第 1 列 − 第 2 列）", exact=True), "0")
    msg, out, sc = run_and_read()
    e = R.t_one(x - y, 0)
    items.check(close(stat(sc), e["t"], abs_=2e-3) and close(first_num(sc.get("p 值")), e["p"], abs_=2e-4), "F0722", "配对 t：x − y", f"t = {e['t']:.4f}、p = {e['p']:.5f}", str(sc))
    # 方差分析 / Welch / Levene（按批次 3 组）
    gs = [x[batch == b] for b in "PQR"]
    for test, ref, nm in (("anova", R.anova_oneway(gs), "单因子方差分析"), ("welch_anova", R.welch_anova(gs), "Welch 方差分析"), ("levene", R.levene_bf(gs), "多组 Levene")):
        _test(t, test)
        t.get_by_label("两组数据的格式", exact=True).select_option("by")
        t.get_by_label("分组列", exact=True).select_option("批次")
        msg, out, sc = run_and_read()
        items.check(close(stat(sc), ref["F"], abs_=2e-3) and close(first_num(sc.get("p 值")), ref["p"], abs_=2e-4), "F0722", f"{nm}：x 按批次（3 组）",
                    f"统计量 = {ref['F']:.4f}、p = {ref['p']:.5f}", str(sc))
        if test == "anova":
            g_rows = table_by_head(out, "组", "n", "均值") or []
            items.check(len(g_rows) == 4, "H207", "看方差分析的各组明细", "纵向表（每组一行），不拼成一长行", str(g_rows[:2]))
        if test == "levene":
            items.check("方差" in out.inner_text() and not ("样本太少" in out.inner_text()), "H226", "看 Levene 的结论", "写“方差”，40 个数据时不说“可能是样本太少”",
                        out.locator(".insight").first.inner_text()[:200] if out.locator(".insight").count() else "")
    # 多组：每组一列（多选）
    _test(t, "anova")
    t.get_by_label("两组数据的格式", exact=True).select_option("cols")
    select_multi(t.get_by_label("各组所在的列（按住 ⌘ 多选）", exact=True), ["x", "y"])
    msg, out, sc = run_and_read()
    e = R.anova_oneway([x, y])
    items.check(close(first_num(sc.get("p 值")), e["p"], abs_=2e-4), "F0728", "方差分析，每组一列，多选 x、y", f"p = {e['p']:.5f}", str(sc))
    # 比例
    _test(t, "prop_one")
    t.get_by_label("数据来源", exact=True).select_option("0")
    select_by_text(col, re.compile(r"^合格"))
    fill(t.get_by_label("“事件”对应的值（0/1 列默认 1，其他列须填写）", exact=True), "1")
    fill(t.get_by_label("假设比例 p₀", exact=True), "0.5")
    t.get_by_label("计算方法", exact=True).select_option("exact")
    msg, out, sc = run_and_read()
    k = int(ok.sum())
    pe = R.binom_two_sided_p(k, 40, 0.5)
    items.check(close(stat(sc), k, abs_=0) and close(first_num(sc.get("p 值")), pe, abs_=2e-4), ["F0722", "F0723", "F0729", "F0734"],
                "单比例，“合格”列，事件 = 1，p₀ = 0.5，精确", f"事件数 {k}、精确二项 p = {pe:.5f}", str(sc))
    select_by_text(col, re.compile(r"^x(\s|$)"))
    fill(t.get_by_label("“事件”对应的值（0/1 列默认 1，其他列须填写）", exact=True), "")
    msg, out = _run(t)
    items.check(is_err(msg), "H199", "单比例选连续的 x 列、事件值空着", "要求填写事件值，不自动当成 1 给出显著结论", msg_text(msg) or out.inner_text()[:150])
    t.get_by_label("数据来源", exact=True).select_option("1")
    fill(t.get_by_label("事件数", exact=True), "7")
    fill(t.get_by_label("试验数", exact=True), "20")
    msg, out, sc = run_and_read()
    lo, hi = R.beta_ppf(0.025, 7, 14), R.beta_ppf(0.975, 8, 13)
    cis = next((v for kk, v in sc.items() if "置信" in kk), "")
    cv = numbers(cis)
    items.check(close(first_num(sc.get("p 值")), R.binom_two_sided_p(7, 20, 0.5), abs_=2e-4) and len(cv) >= 2 and close(cv[0], lo, abs_=2e-3) and close(cv[1], hi, abs_=2e-3),
                ["F0723", "F0730", "F0731"], "数据来源选“直接填汇总数”，7 / 20", f"p = {R.binom_two_sided_p(7, 20, 0.5):.4f}；Clopper–Pearson [{lo:.4f}, {hi:.4f}]", f"{sc}")
    t.get_by_label("计算方法", exact=True).select_option("normal")
    msg, out, sc = run_and_read()
    zz = (0.35 - 0.5) / math.sqrt(0.25 / 20)
    items.check(close(first_num(sc.get("p 值")), 2 * R.norm_sf(abs(zz)), abs_=0.02), "F0734", "计算方法选“正态近似”", f"p ≈ {2 * R.norm_sf(abs(zz)):.4f}（不带连续性校正时）", str(sc))
    _test(t, "prop_two")
    t.get_by_label("数据来源", exact=True).select_option("1")
    fill(t.get_by_label("事件数", exact=True), "7")
    fill(t.get_by_label("试验数", exact=True), "20")
    fill(t.get_by_label("第 2 组事件数", exact=True), "12")
    fill(t.get_by_label("第 2 组试验数", exact=True), "20")
    msg, out, sc = run_and_read()
    pp = 19 / 40
    z2 = (0.35 - 0.6) / math.sqrt(pp * (1 - pp) * (1 / 20 + 1 / 20))
    items.check(close(stat(sc), z2, abs_=2e-3), ["F0732", "F0733"], "双比例 7/20 对 12/20", f"合并比例 z = {z2:.4f}", str(sc))
    fill(t.get_by_label("事件数", exact=True), "0")
    fill(t.get_by_label("试验数", exact=True), "10")
    fill(t.get_by_label("第 2 组事件数", exact=True), "0")
    msg, out, sc = run_and_read()
    cis = next((v for kk, v in sc.items() if "置信" in kk), "")
    zs = next((v for kk, v in sc.items() if kk.startswith("z")), "")
    items.check("[0, 0]" not in cis.replace(".0000", "") and not (zs.strip() in ("0", "0.0000")), ["H200", "H223"], "双比例 0/10 对 0/20",
                "区间不塌缩成 [0, 0]；z 无定义时不显示“z = 0”", f"置信区间 {cis}；z {zs}")
    # 方差
    _test(t, "var_one")
    select_by_text(col, re.compile(r"^x(\s|$)"))
    fill(t.get_by_label("假设标准差 σ₀", exact=True), "0.5")
    msg, out, sc = run_and_read()
    e = R.var_one(x, 0.5)
    items.check(close(stat(sc), e["chi2"], abs_=2e-3) and close(first_num(sc.get("p 值")), e["p"], abs_=2e-4), "F0722", "单方差 σ₀ = 0.5",
                f"χ² = {e['chi2']:.4f}、p = {e['p']:.5f}", str(sc))
    fill(t.get_by_label("假设标准差 σ₀", exact=True), "0")
    msg, out = _run(t)
    items.check(is_err(msg) and no_raw_error(msg_text(msg)) is None and "None" not in msg_text(msg) and "1e-300" not in msg_text(msg), "H205",
                "假设标准差填 0", "中文报错“须大于 0”，不露内部名和 None", msg_text(msg))
    fill(t.get_by_label("假设标准差 σ₀", exact=True), "0.5")
    _test(t, "var_two")
    t.get_by_label("两组数据的格式", exact=True).select_option("by")
    t.get_by_label("分组列", exact=True).select_option("组别")
    msg, out, sc = run_and_read()
    e = R.var_two(x[grp == "A"], x[grp == "B"])
    bf = R.levene_bf([x[grp == "A"], x[grp == "B"]])
    items.check(close(stat(sc), e["F"], abs_=2e-3) and close(first_num(sc.get("p 值")), e["p"], abs_=2e-4) and
                close(first_num(sc.get("Brown-Forsythe（Levene）p 值")), bf["p"], abs_=2e-4), "F0722", "双方差（F 与 Levene），x 按组别",
                f"F = {e['F']:.4f}、p = {e['p']:.4f}；Brown–Forsythe p = {bf['p']:.4f}", str(sc))
    # 非参数
    _test(t, "sign")
    fill(t.get_by_label("假设中位数", exact=True), "10")
    msg, out, sc = run_and_read()
    e = R.sign_test(x, 10)
    items.check(close(first_num(sc.get("p 值")), e["p"], abs_=2e-4) and sc.get("大于 / 小于 / 等于假设值", "").startswith(f"{e['above']} / {e['below']}"),
                "F0722", "符号检验，中位数 10", f"{e['above']} / {e['below']}、p = {e['p']:.5f}", str(sc))
    _test(t, "wilcoxon")
    fill(t.get_by_label("假设中位数（填了第 2 列则为配对差的中位数）", exact=True), "10")
    t.get_by_label("第 2 列（配对时填，可不填）", exact=True).select_option("")
    msg, out, sc = run_and_read()
    e = R.wilcoxon_signed(x, 10)
    est = next((kk for kk in sc if kk.startswith("估计值")), "")
    items.check(close(stat(sc), e["W"], abs_=0.01) and abs(first_num(sc.get("p 值")) - e["p_normal"]) < 0.003 and "Hodges" in est,
                ["F0722", "H202", "H221"], "Wilcoxon 符号秩，中位数 10", f"W⁺ = {e['W']}、p ≈ {e['p_normal']:.4f}（正态近似对照）；估计值标明 Hodges–Lehmann",
                f"{sc}")
    items.check(any("置信" in kk for kk in sc), "H221", "Wilcoxon 的估计", "给出 HL 估计的置信区间", str(list(sc)))
    _test(t, "mann_whitney")
    t.get_by_label("两组数据的格式", exact=True).select_option("by")
    t.get_by_label("分组列", exact=True).select_option("组别")
    msg, out, sc = run_and_read()
    e = R.mann_whitney(x[grp == "A"], x[grp == "B"])
    ex_p = None
    try:
        from scipy import stats as st
        ex_p = float(st.mannwhitneyu(x[grp == "A"], x[grp == "B"], method="exact").pvalue)
    except Exception:   # noqa: BLE001
        pass
    items.check(close(stat(sc), e["U"], abs_=0.01) and (ex_p is None or close(first_num(sc.get("p 值")), ex_p, abs_=2e-4)), ["F0722", "H221"],
                "Mann-Whitney，x 按组别", f"U = {e['U']}、精确 p = {ex_p}", str(sc))
    # 全部相同（H217）、每组只有 2 个值（H218）、极小尺度（H219）
    pick_ds(t.get_by_label("数据集", exact=True), "G3-异常数据")
    _test(t, "mann_whitney")
    select_by_text(col, re.compile(r"^全同"))
    t.get_by_label("两组数据的格式", exact=True).select_option("by")
    t.get_by_label("分组列", exact=True).select_option("分组")
    msg, out = _run(t)
    items.check(is_err(msg) and no_raw_error(msg_text(msg)) is None and "相同" in msg_text(msg), "H217", "Mann-Whitney：两组所有值都相同",
                "可读的中文说明（值都相同，无法检验），不崩溃", msg_text(msg))
    _test(t, "var_two")
    select_by_text(col, re.compile(r"^两两"))
    t.get_by_label("两组数据的格式", exact=True).select_option("by")
    t.get_by_label("分组列", exact=True).select_option("两两组")
    msg, out, sc = run_and_read()
    items.check(not is_err(msg) and close(stat(sc), 0.25, abs_=1e-3), "H218", "双方差：两组各 2 个值", "仍给出 F 检验（F = 0.25），只省略 Brown–Forsythe",
                f"{msg_text(msg)} {sc}")
    _kind(t, "normality")
    select_by_text(col, re.compile(r"^大数"))
    msg, out = _run(t)
    rows = table_by_head(out, "检验", "统计量", "p 值") or []
    sw = R.shapiro(sp["big"] - 1e9)
    items.check(not is_err(msg) and len(rows) == 3 and "相同" not in out.inner_text()[:300], "H219", "1e9 量级、波动 1e-4 的数据做正态性检验",
                f"正常给出 W、p（scipy 对去掉 1e9 后的数据：{sw}），不误判为“全部相同”", f"{msg_text(msg)} {rows}")


def test_g3_analysis_defaults_and_stale(ui, items):
    """第一列是时间索引 t 的自相关数据：默认选测量列；换数据集后结果标旧"""
    d = D.ar_series(OUT / "g3_data")
    import_csv(ui, d["path"], "G3-自相关序列")
    t = _page(ui, "G3-自相关序列")
    _kind(t, "normality")
    col = t.get_by_label("数据列", exact=True)
    items.check(value(col) == "x", ["H193", "F0724"], "选第一列是时间 t 的数据集", "数据列默认 x，不选时间索引 t", value(col))
    msg, out = _run(t)
    _kind(t, "capability")
    fill(t.get_by_label("规格下限", exact=True), "45")
    fill(t.get_by_label("规格上限", exact=True), "55")
    msg, out = _run(t)
    ins = out.inner_text()
    items.check(re.search("自相关|不稳定|失控|稳定性", ins) is not None, "H209", "AR(1)（φ = 0.6）数据做过程能力", "提醒自相关 / 稳定性，不只说“能力很好”",
                out.locator(".insight").first.inner_text()[:300] if out.locator(".insight").count() else ins[:200])
    pick_ds(t.get_by_label("数据集", exact=True), "示例（模拟）：轴径，25 组 × 5 件")
    st = stale_state(ui, out)
    items.check(st["note"] and st["add_disabled"] in (True, None), ["F0720", "H195"], "算完后换数据集", "结果标旧、加入报告不可点", str(st))


@pytest.mark.parametrize("lang", ["en"], indirect=True)
def test_g3_analysis_english(ui, items, lang):
    """英文界面：分析页（正态性、能力、t 检验、Mann-Whitney）的文字和属性没有中文；解读和结论是英文（H220）"""
    go(ui, "analysis")
    t = tab(ui)
    sel = ui.page.locator("#anDs")
    opt = sel.evaluate("s => [...s.options].find(o => /25/.test(o.textContent))?.value")
    if opt:
        sel.select_option(opt)
    allow = ("示例", "轴径", "E2E", "G3")
    leaks = {}
    for kind, test in (("normality", None), ("capability", None), ("test", "t_one"), ("test", "mann_whitney")):
        ui.page.locator("#anKind").select_option(kind)
        if kind == "capability":
            ui.page.locator("#anLsl").fill("9.95")
            ui.page.locator("#anUsl").fill("10.05")
        if test:
            ui.page.locator("#anTest").select_option(test)
            if test == "t_one":
                ui.page.locator("#anH0").fill("10")
            if test == "mann_whitney":
                ui.page.locator("#anLayout").select_option("by")
                o = ui.page.locator("#anBy").evaluate("s => [...s.options].find(o => o.value)?.value")
                if o:
                    ui.page.locator("#anBy").select_option(o)
        ui.page.locator("#anRun").click()
        wait_btn(ui.page.locator("#anRun"), 120)
        leaks[f"{kind}/{test}"] = text_leaks(t, allow)[:10]
        ui.shot(f"英文-{kind}-{test}")
    items.check(not any(leaks.values()), ["F0721", "F0722", "H220"], "英文界面依次算正态性、能力、单样本 t、Mann-Whitney", "整页文字（含解读、结论）没有中文", str(leaks))
    items.check(not attr_leaks(t, allow), "F0735", "英文界面看属性（placeholder、title、aria-label）", "没有中文", str(attr_leaks(t, allow)[:12]))
    items.check(not option_leaks(t), "F0722", "英文界面看下拉选项", "没有中文", str(option_leaks(t)[:12]))
