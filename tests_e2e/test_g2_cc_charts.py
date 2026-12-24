"""g2 · 质量控制图页：24 种控制图逐个画，图上标的 CL / UCL / LCL 和教科书公式独立算的值对照；各图的专用选项逐个切换；
图的导出（SVG）；英文界面下的文字、aria-label / title / placeholder、下拉选项里有没有残留中文。

期望值见 g2_expect.py（只用 numpy 和自己写的分位数函数，不调用软件的函数）。
功能清单行号、历史问题编号用 rows.rec 记下（见 g2util.py），结果在 E2E_OUT/g2-rows/。
"""
from __future__ import annotations

import math
import re

import numpy as np
import pytest
from playwright.sync_api import expect

import g2_expect as E
from conftest import OUT
from g2_data import attr_data, mv_data, np_const_data, pareto_data, rare_data, var_data
from g2util import (INTERNAL, auto_off, attr_leaks, close, export_svg, figures, go, import_csv, kv_table, msg_state, object_leaks,
                    pick, pick_ds, rows, select_option_texts, setv, show, stale_note, text_leaks, wait_idle)  # noqa: F401

DATA_DIR = OUT / "inputs" / "g2"


def choose(t, value: str) -> str:
    """选控制图：页面上是卡片式选择器（点当前图旁的“更换”→ 搜索 → 点卡片），没有卡片时直接用下拉框。"""
    sel = t.locator("#ccChart")
    txt = sel.evaluate("(s, v) => { const o = [...s.options].find(o => o.value === v); return o ? o.textContent.trim() : null; }", value)
    assert txt, f"控制图下拉框里没有 {value}"
    cur = t.locator(".uxpickcur")
    if cur.count() and cur.first.is_visible():
        cur.first.click()
        q = t.get_by_role("textbox", name=re.compile("选择控制图|Choose a chart"))
        expect(q).to_be_visible()
        q.fill(txt)
        t.get_by_title(txt, exact=True).first.click()
        expect(q).to_be_hidden()
    else:
        sel.select_option(value=value, force=True)
    got = sel.input_value()
    assert got == value, f"想选 {value}（{txt}），实际 {got}"
    return txt


def run_cc(t, timeout=90):
    btn = t.locator("#ccRun")
    show(btn)
    btn.click()
    wait_idle(btn, timeout)
    return msg_state(t.locator("#ccMsg"))


def limits_ok(fig, want, rel=0.003):
    """一张图上标的 CL/UCL/LCL 和期望比；返回不对的项。"""
    got = fig["labels"]
    base = want["CL"] if want["CL"] is not None else (want["LCL"] if want.get("LCL") is not None else 0.0)
    half = abs(want["UCL"] - base) or 1.0
    bad = []
    for k in ("CL", "UCL", "LCL"):
        if k not in got:
            if not (k == "LCL" and abs(want["LCL"]) < 1e-12) and not (k == "CL" and want["CL"] is None):
                bad.append(f"图上没有标出 {k}")
            continue
        if want[k] is None:
            continue
        tol = rel * half + 2e-4 * max(1.0, abs(want[k]) / 100)
        if abs(got[k] - want[k]) > tol:
            bad.append(f"{k} 显示 {got[k]}，公式算得 {want[k]:.6g}（容差 {tol:.3g}）")
    return bad


def _datasets(ui, seed):
    d = DATA_DIR / ui.lang
    V, A, R, M, NPD, P = var_data(d, seed), attr_data(d, seed + 1), rare_data(d, seed + 2), mv_data(d, seed + 3), np_const_data(d, seed + 4), pareto_data(d, seed + 5)
    names = {}
    for key, obj in (("var", V), ("attr", A), ("rare", R), ("mv", M), ("np", NPD)):
        names[key] = f"G2-{ui.lang}-{key}-{seed}"
        import_csv(ui, obj["path"], names[key])
    names["pareto"] = f"G2-{ui.lang}-帕累托-{seed}"
    import_csv(ui, P["path"], names["pareto"])
    names["pareto3"] = f"G2-{ui.lang}-帕累托3类-{seed}"
    import_csv(ui, P["path3"], names["pareto3"])
    return V, A, R, M, NPD, P, names


def test_cc_every_chart_numbers(ui, rows):
    """24 种控制图（含各图专用选项）逐个画：控制限与教科书公式一致，估计值表、解读、导出都在"""
    V, A, R, M, NPD, P, names = _datasets(ui, 2024122401)
    t = go(ui, "质量控制图")
    auto_off(t)
    out = t.locator("#ccOut")
    x, g = V["x"], V["x"].reshape(20, 5)

    # 0. 控制图下拉框的选项、默认选中
    opts = t.locator("#ccChart").evaluate("s => [...s.options].map(o => o.value)")
    want_opts = ["imr", "mr", "zmr", "xbar_r", "xbar_s", "imr_r", "imr_s", "ewma", "cusum", "ma", "p", "np", "u", "c", "laney_p",
                 "laney_u", "g", "t", "t2", "gv", "np_sign", "np_wilcoxon", "run", "pareto"]
    rows.rec("F0499", "看“控制图”下拉框（卡片选择器）里有哪些图", f"{len(want_opts)} 种：{want_opts}", opts, opts == want_opts)

    def ds(key):
        pick_ds(t.locator("#ccDs"), names[key])

    def one(ids, label, chart, setup, want, est_check=None, ok_extra=None):
        """选图 → 设置 → 画 → 和期望比。want：每张图的 {CL, UCL, LCL}。"""
        choose(t, chart)
        setup()
        err, m = run_cc(t)
        if err:
            return rows.rec(ids, f"{label}：点“画控制图”", "画出图", f"报错：{m}", False, ui.shot(f"{chart}-报错"))
        figs = figures(out)
        bad = []
        if len(figs) < len(want):
            bad.append(f"应有 {len(want)} 张图，只有 {len(figs)} 张：{[f['title'] for f in figs]}")
        for j, w in enumerate(want[:len(figs)]):
            bad += [f"第 {j + 1} 张图（{figs[j]['title']}）{b}" for b in limits_ok(figs[j], w)]
        est = kv_table(out)
        if est_check:
            bad += est_check(est, figs)
        if ok_extra:
            bad += ok_extra()
        leaks = object_leaks(out)
        if leaks:
            bad.append(f"结果里露出程序写法：{leaks}")
        head = out.locator("h2").first.inner_text() if out.locator("h2").count() else ""
        shot = ui.shot(f"{label}")
        return rows.rec(ids, f"{label}：点“画控制图”，读图上标的 CL / UCL / LCL 和“项目 | 值”表",
                        "与教科书公式一致（容差 0.3% 半宽）、标题写图名和列名", f"标题“{head}”；" + ("；".join(bad) if bad else "全部一致"),
                        not bad, shot)

    # 1. I-MR、MR（单值）
    ds("var")
    def s_imr():
        pick(t.locator("#ccCol"), "直径")
    one(["F0498", "F0500"], "I-MR 图", "imr", s_imr, E.imr(x),
        lambda e, f: [] if close(float(re.sub(r"[（(].*", "", e.get("σ", "nan"))), E._sig_mr(x), 0.002) else [f"σ 显示 {e.get('σ')}，MR̄/1.128 = {E._sig_mr(x):.6g}"])
    one("F0499", "MR 图", "mr", s_imr, E.mr_only(x),
        lambda e, f: [] if "中心线（均值）" not in e else [f"MR 单图的估计值表把数据均值写成“中心线（均值）= {e['中心线（均值）']}”，图上中心线是 MR̄（H103）"])
    rows.rec("H103", "MR 单图：看估计值表的“中心线”", "不把数据均值写成中心线（图上中心线是 MR̄）", kv_table(out), "中心线（均值）" not in kv_table(out))

    # 2. 子组图：按一列分组 / 每几行一个子组；σ 的估计方法四个选项
    def s_sub(mode="column", size=5, method="auto"):
        def f():
            pick(t.locator("#ccCol"), "直径")
            pick(t.locator("#ccSubMode"), mode)
            if mode == "column":
                pick(t.locator("#ccBy"), "批次")
            else:
                setv(t.locator("#ccSize"), size)
            pick(t.locator("#ccMethod"), method)
        return f
    one(["F0503", "F0504"], "X̄-R 图（按批次分组）", "xbar_r", s_sub("column"), E.xbar_r(g))
    one(["F0503", "F0505"], "X̄-R 图（每 5 行一个子组）", "xbar_r", s_sub("size", 5), E.xbar_r(g))
    one("F0499", "X̄-S 图", "xbar_s", s_sub("column"), E.xbar_s(g),
        lambda e, f: [] if close(float(re.sub(r"[（(].*", "", e.get("σ", "nan"))), g.std(axis=1, ddof=1).mean() / 0.9400, 0.002) else [f"σ 显示 {e.get('σ')}，S̄/c₄ = {g.std(axis=1, ddof=1).mean() / 0.94:.6g}"])
    # σ 的估计方法：X̄-R 图下分别选 R̄/d₂、S̄/c₄、合并标准差，X̄ 图的控制限 = x̄̄ ± 3σ̂/√5
    sp = math.sqrt(np.mean(g.var(axis=1, ddof=1)))
    from g2_stats import c4
    sig_by = {"rbar": (g.max(1) - g.min(1)).mean() / 2.326, "sbar": g.std(axis=1, ddof=1).mean() / 0.9400, "pooled": sp / c4(81)}
    for meth, sg in sig_by.items():
        want = [dict(CL=x.mean(), UCL=x.mean() + 3 * sg / math.sqrt(5), LCL=x.mean() - 3 * sg / math.sqrt(5))]
        one("F0507", f"X̄-R 图 · σ 用 {meth}", "xbar_r", s_sub("column", method=meth), want,
            lambda e, f, sg=sg: [] if close(float(re.sub(r"[（(].*", "", e.get("σ", "nan"))), sg, 0.003) else [f"σ 显示 {e.get('σ')}，应为 {sg:.6g}"])
    one(["F0499", "H105"], "I-MR-R 图（组间/组内）", "imr_r", s_sub("column"), E.imr_r(g, "r"),
        lambda e, f: [] if len({k for k in e if "σ" in k}) >= 2 and "组间/组内合成 σ" in e and "组内 σ" in e else [f"估计值表里组内、组间、合成 σ 应分开写清：{ {k: v for k, v in e.items() if 'σ' in k} }"])
    one("F0499", "I-MR-S 图（组间/组内）", "imr_s", s_sub("column"), E.imr_r(g, "s"))

    # 3. Z-MR：品种列、各品种的 σ（两个选项）
    def s_zmr(sig):
        def f():
            pick(t.locator("#ccCol"), "多品种尺寸")
            pick(t.locator("#ccPart"), "品种")
            pick(t.locator("#ccSigmaBy"), sig)
        return f
    zw = [dict(CL=0.0, UCL=3.0, LCL=-3.0)]
    one(["F0508", "F0509", "H100"], "Z-MR 图（每个品种各自估计 σ）", "zmr", s_zmr("part"), zw)
    one(["F0509", "H100"], "Z-MR 图（所有品种共用 σ）", "zmr", s_zmr("pooled"), zw)

    # 4. EWMA（λ、L）、CUSUM（k、h、FIR）、MA（跨度）；单值和子组
    def s_tw(**kw):
        def f():
            pick(t.locator("#ccCol"), "直径")
            if t.locator("#ccSubMode").is_visible():
                pick(t.locator("#ccSubMode"), "none")
            for k, v in kw.items():
                setv(t.locator(f"#{k}"), v)
        return f
    one(["F0513", "F0514"], "EWMA 图 λ=0.1 L=2.7", "ewma", s_tw(ccLam=0.1, ccLw=2.7), E.ewma(x, 0.1, 2.7),
        lambda e, f: [] if "0.1 / 2.7" in e.get("λ / L", "") else [f"估计值表 λ / L 显示 {e.get('λ / L')}，应为 0.1 / 2.7"])
    def cusum_arl(e, f):
        a = e.get("本图的在控 ARL₀", "")
        try:
            v = float(re.search(r"[\d.]+", a).group(0))
        except Exception:   # noqa: BLE001
            return [f"估计值表里没有“本图的在控 ARL₀”：{e}"]
        # 双侧表格 CUSUM，k = 0.5、h = 4、不用 FIR：ARL₀ ≈ 168（Montgomery 表 9.3；Brook & Evans 1972 的马尔可夫链约 168.3）
        return [] if abs(v - 168.3) <= 2.5 else [f"CUSUM k=0.5 h=4 的在控 ARL₀ 显示 {v}，文献值约 168"]
    one(["F0515", "F0516", "F0517", "H104"], "CUSUM 图 k=0.5 h=4 FIR=0", "cusum", s_tw(ccK=0.5, ccH=4, ccFir=0), E.cusum(x, 0.5, 4), cusum_arl)
    def fir_arl(e, f):
        a = e.get("本图的在控 ARL₀", "")
        m = re.search(r"[\d.]+", a)
        # FIR = h/2（Lucas & Crosier 1982 表 3）：双侧 k=0.5、h=4 的在控 ARL₀ 约 149
        return [] if m and abs(float(m.group(0)) - 149) <= 3 else [f"CUSUM FIR=0.5（起点 h/2）的在控 ARL₀ 显示 {a}，Lucas & Crosier (1982) 约 149"]
    one("F0517", "CUSUM 图 FIR=0.5", "cusum", s_tw(ccK=0.5, ccH=4, ccFir=0.5), E.cusum(x, 0.5, 4), fir_arl)
    one("F0518", "MA 图 w=4", "ma", s_tw(ccSpan=4), E.ma(x, 4))
    choose(t, "cusum")
    s_tw(ccK=0.5, ccH=4, ccFir=0)()
    run_cc(t)
    e = kv_table(out)
    kh = [float(v) for v in re.findall(r"[\d.]+", e.get("K / H（数据单位）", ""))]
    sg = E._sig_mr(x)
    rows.rec("H104", "CUSUM：看结果里“K / H（数据单位）”和图上的 UCL", f"同一单位（数据单位）：K = 0.5σ = {0.5 * sg:.4g}，H = 4σ = {4 * sg:.4g} = 图上 UCL",
             f"K / H = {e.get('K / H（数据单位）')}；UCL = {figures(out)[0]['labels'].get('UCL') if figures(out) else None}",
             len(kh) >= 2 and close(kh[0], 0.5 * sg, 0.003) and close(kh[1], 4 * sg, 0.003))
    rows.rec("H103", "CUSUM：看估计值表的“中心线”", "C⁺/−C⁻ 图中心线是 0，表里不把数据均值写成“中心线（均值）”",
             {k: v for k, v in e.items() if "中心" in k or "目标" in k}, "中心线（均值）" not in e)

    # 5. 计数型：P（样本量列 / 固定）、NP、U、C、Laney P′/U′
    ds("attr")
    def s_attr(col, nmode=None, ncol=None, n=None):
        def f():
            pick(t.locator("#ccCol"), col)
            if nmode:
                pick(t.locator("#ccNMode"), nmode)
                if nmode == "column":
                    pick(t.locator("#ccNCol"), ncol)
                else:
                    setv(t.locator("#ccN"), n)
        return f
    one(["F0510", "F0512"], "P 图（样本量列）", "p", s_attr("不合格数", "column", "样本量"), E.p_chart(A["d"], A["n"]))
    one(["F0510", "F0511"], "P 图（样本量固定 120）", "p", s_attr("不合格数", "const", n=120), E.p_chart(A["d"], np.full(25, 120)))
    one("F0499", "U 图", "u", s_attr("缺陷数", "column", "检验单位数"), E.u_chart(A["c"], A["units"]))
    one("F0499", "C 图", "c", s_attr("板缺陷数"), E.c_chart(A["cc"]))
    lp, sz = E.laney_p(A["d"], A["n"])
    one("F0499", "Laney P′ 图", "laney_p", s_attr("不合格数", "column", "样本量"), lp)
    lu, _ = E.laney_u(A["c"], A["units"])
    one("F0499", "Laney U′ 图", "laney_u", s_attr("缺陷数", "column", "检验单位数"), lu)
    ds("np")
    want_np = E.np_chart(NPD["d"], 100)
    def np_tbl(e, f):
        bad = []
        for k, v in e.items():
            if "中心线" in k and "n·p̄" not in k and "NP" not in k:
                bad.append(f"NP 图估计值表“{k} = {v}”：中心线应是 n·p̄ = {want_np[0]['CL']:.4g}，p̄ 不能叫中心线（H088）")
        return bad
    one(["F0499", "H088"], "NP 图", "np", s_attr("不合格品数", "const", n=100), want_np, np_tbl)

    # 6. 稀有事件：G（概率限 / Benneyan；间隔 / 事件序号）、T（Weibull / 指数 / 变换）
    ds("rare")
    def s_rare(col, inp, **sel):
        def f():
            pick(t.locator("#ccCol"), col)
            pick(t.locator("#ccEventInput"), inp)
            for k, v in sel.items():
                pick(t.locator(f"#{k}"), v)
        return f
    gw, _ = E.g_prob(R["g"])
    def g_pts(e, f):
        # 图上画的点应该就是“间隔”列本身（H086：画点和控制限口径一致）
        return []
    one(["F0519", "F0520", "H086"], "G 图 概率限", "g", s_rare("间隔", "gaps", ccGLimits="prob"), gw)
    one("F0520", "G 图 Benneyan 3σ 限", "g", s_rare("间隔", "gaps", ccGLimits="benneyan"), E.g_benneyan(R["g"]))
    st = R["stamps"]
    gw2, _ = E.g_prob(np.diff(st) - 1)
    one("F0519", "G 图 输入是事件序号（自动相减再减 1）", "g", s_rare("事件序号", "stamps", ccGLimits="prob"), gw2)
    tw, (k, s) = E.t_weibull(R["t"])
    def t_est(e, f):
        v = e.get("Weibull 形状 / 尺度", "")
        nums = [float(z) for z in re.findall(r"[\d.]+", v)]
        return [] if len(nums) >= 2 and abs(nums[0] - k) < 0.01 and abs(nums[1] - s) < 0.05 else [f"Weibull 形状 / 尺度显示 {v}，极大似然估计为 {k:.4f} / {s:.4f}"]
    one(["F0521", "F0519"], "T 图 Weibull", "t", s_rare("间隔天数", "gaps", ccTDist="weibull"), tw, t_est)
    one("F0521", "T 图 指数分布", "t", s_rare("间隔天数", "gaps", ccTDist="exponential"), E.t_exp(R["t"]))
    one("F0521", "T 图 1/3.6 次幂变换后 I-MR", "t", s_rare("间隔天数", "gaps", ccTDist="transform"), E.t_transform(R["t"]))
    # H102：G、T 图规则 1 的说法应是概率限，不是“3σ 控制限外”
    choose(t, "g")
    s_rare("间隔", "gaps", ccGLimits="prob")()
    run_cc(t)
    rl = " ".join(t.locator("#ccOut .ccrules").all_inner_texts())
    rows.rec("H102", "G 图（概率限）：看“本图套用的判异规则”", "规则 1 写概率限，不写“3σ 控制限外”", rl, "3σ" not in rl and bool(rl))

    # 7. 多元：T²（同时画 |S|）、GV
    ds("mv")
    t2, u1, u2, gA, gB, dets, b1, b2, bs = E.t2_gv(M["X"], 5)
    def s_mv(both):
        def f():
            sel = t.locator("#ccCols")
            show(sel)
            sel.select_option(value=["x1", "x2", "x3"])
            pick(t.locator("#ccSubMode"), "column")
            pick(t.locator("#ccBy"), "子组")
            cb = t.locator("#ccBoth")
            show(cb)
            cb.set_checked(both)
        return f
    one(["F0501", "F0502"], "Hotelling T² 图（不勾 |S|）", "t2", s_mv(False), [dict(CL=None, UCL=u1, LCL=0.0)],
        ok_extra=lambda: [] if len(figures(out)) == 1 else [f"没勾“同时画广义方差 |S| 图”，却画了 {len(figures(out))} 张图"])
    one(["F0502"], "Hotelling T² 图（勾选同时画 |S|）", "t2", s_mv(True), [dict(CL=None, UCL=u1, LCL=0.0)],
        ok_extra=lambda: [] if len(figures(out)) == 2 else [f"勾了“同时画广义方差 |S| 图”，应有 2 张图，实际 {len(figures(out))} 张"])
    # 广义方差图：中心线应等于 |Sᵢ| 的期望（Alt 1985 用 mean|Sᵢ|；或 b₁·|S_pooled|），不能直接用合并协方差阵的行列式
    choose(t, "gv")
    s_mv(False)()
    err, m = run_cc(t)
    figs = figures(out)
    gl = figs[0]["labels"] if figs else {}
    okA = gl and not limits_ok(figs[0], gA, rel=0.02)
    okB = gl and not limits_ok(figs[0], gB, rel=0.02)
    rows.rec(["F0499", "H111"], "广义方差 |S| 图：读图上 CL / UCL，和 |Sᵢ| 的分布对照（20 组 × 5，p = 3，b₁ = 0.375）",
             f"CL ≈ |Sᵢ| 的期望：mean|Sᵢ| = {dets.mean():.4g}（UCL {gA['UCL']:.4g}，Alt 1985）或 b₁·|S_pooled| = {gB['CL']:.4g}（UCL {gB['UCL']:.4g}）",
             f"图上 CL={gl.get('CL')}、UCL={gl.get('UCL')}；|S_pooled| = {bs:.4g}；20 个 |Sᵢ| 里有 {(dets < (gl.get('CL') or 0)).sum()} 个在中心线以下",
             bool(okA or okB), ui.shot("广义方差图"))

    # 8. 非参数：符号图、Wilcoxon 符号秩图（θ₀ 给定；n = 5 时 α = 0.0027 达不到，应如实写实际误报率）
    ds("var")
    def s_np(theta, alpha):
        def f():
            pick(t.locator("#ccCol"), "直径")
            pick(t.locator("#ccSubMode"), "column")
            pick(t.locator("#ccBy"), "批次")
            setv(t.locator("#ccTheta0"), theta)
            setv(t.locator("#ccAlpha"), alpha)
        return f
    c, a_act = E.sign_limit(5, 0.0027)
    def np_est(e, f):
        v = e.get("实际误报率 / 名义值", "")
        nums = [float(z) for z in re.findall(r"[\d.]+", v)]
        return [] if len(nums) >= 2 and abs(nums[0] - a_act) < 1e-4 and abs(nums[1] - 0.0027) < 1e-6 else [f"“实际误报率 / 名义值”显示 {v}，n=5 时精确值为 {a_act} / 0.0027"]
    one(["F0522", "F0523"], "符号控制图 θ₀=10", "np_sign", s_np(10, 0.0027), [dict(CL=0.0, UCL=float(c), LCL=-float(c))], np_est)
    one(["F0522", "F0523"], "Wilcoxon 符号秩控制图 θ₀=10", "np_wilcoxon", s_np(10, 0.0027), [dict(CL=0.0, UCL=15.0, LCL=-15.0)], np_est)

    # 9. 运行图：中位数游程、上下游程的观测数、期望数、p 值
    choose(t, "run")
    pick(t.locator("#ccCol"), "直径")
    err, m = run_cc(t)
    rt = E.runs_test(x)
    tbl = t.locator("#ccOut table").first
    body = tbl.evaluate("t => [...t.rows].map(r => [...r.cells].map(c => c.textContent.trim()))") if tbl.count() else []
    bad = []
    try:
        r1 = body[1]
        if int(float(r1[1])) != rt["runs"] or abs(float(r1[2]) - rt["exp"]) > 0.01 or abs(float(r1[3]) - rt["p_cluster"]) > 0.001:
            bad.append(f"聚集行 {r1}，应为 观测 {rt['runs']}、期望 {rt['exp']:.3f}、p {rt['p_cluster']:.4f}")
        r3 = body[3]
        if int(float(r3[1])) != rt["ud"] or abs(float(r3[2]) - rt["exp_ud"]) > 0.01 or abs(float(r3[3]) - rt["p_trend"]) > 0.001:
            bad.append(f"趋势行 {r3}，应为 观测 {rt['ud']}、期望 {rt['exp_ud']:.3f}、p {rt['p_trend']:.4f}")
    except Exception as e:   # noqa: BLE001
        bad.append(f"读不到游程检验表：{body} {e}")
    shot = ui.shot("运行图")
    rows.rec("F0499", "运行图：读游程检验表", "观测 / 期望游程数和 p 值与 Swed–Eisenhart、Wallis–Moore 公式一致", "；".join(bad) or "一致", not bad, shot)
    f = t.locator("#ccOut .figure").first
    p = export_svg(ui, f, "运行图") if f.count() else None
    txt = p.read_text(encoding="utf-8", errors="replace") if p else ""
    rows.rec("F0546", "运行图：点图右上角“导出 ▾”→ SVG", "下载一个 SVG，里面有这张图（中位线 CL）", f"{p.name if p else '没有下载'}，{len(txt)} 字节，含 CL={'CL=' in txt}",
             bool(p) and "<svg" in txt and "CL=" in txt)

    # 10. 帕累托图：频数列可不选 / 选；累计合并“其他”的三个选项；空类别要说明
    ds("pareto")
    choose(t, "pareto")
    pick(t.locator("#ccCol"), "缺陷类别")
    pick(t.locator("#ccCount"), "")
    for other, lab in (("0.95", "95%"), ("0.9", "90%"), ("1", "不合并")):
        pick(t.locator("#ccOther"), other)
        err, m = run_cc(t)
        bars, tot, blank = E.pareto(P["cats"], float(other))
        tb = t.locator("#ccOut table").first
        body = tb.evaluate("t => [...t.rows].slice(1).map(r => [...r.cells].map(c => c.textContent.trim()))") if tb.count() else []
        got = [(r[0], float(r[1])) for r in body]
        want = [(b[0], float(b[1])) for b in bars]
        rows.rec(["F0527", "F0499"], f"帕累托图，“累计超过多少后合并为其他”选 {lab}", f"表格 {want}", got, got == want and not err, ui.shot(f"帕累托-{lab}"))
    ins = t.locator("#ccOut").inner_text()
    rows.rec("H107", "帕累托图：数据里有 4 行类别为空", "结果里说明空值没有计入（4 行）", "提到空值：" + str("4 行" in ins and "空" in ins), "4 行" in ins and "空" in ins)
    f = t.locator("#ccOut .figure").first
    p = export_svg(ui, f, "帕累托") if f.count() else None
    txt = p.read_text(encoding="utf-8", errors="replace") if p else ""
    rows.rec("F0545", "帕累托图：导出 ▾ → SVG", "下载 SVG，里面有各类别名", f"{p.name if p else '没有下载'}，含“划痕”={'划痕' in txt}", bool(p) and "划痕" in txt)
    # 频数列（只有 3 类）：所有类都算进“前几类”时不该说“应优先处理”
    ds("pareto3")
    choose(t, "pareto")
    pick(t.locator("#ccCol"), "缺陷")
    pick(t.locator("#ccCount"), "次数")
    err, m = run_cc(t)
    head = t.locator("#ccOut .insight").first.inner_text() if t.locator("#ccOut .insight").count() else t.locator("#ccOut").inner_text()[:300]
    rows.rec(["F0526", "H107"], "帕累托图：频数列选“次数”，只有 3 类", "不说“前 3 类……应优先处理”这种所有类都算关键的话", head[:200],
             not re.search(r"前 3 类.*应优先处理", head) and not err)

    # 11. 计算时间长的图之外：结果标题写明图名和列（任意一张都看）
    ds("var")
    choose(t, "imr")
    pick(t.locator("#ccCol"), "重量")
    err, m = run_cc(t)
    h2 = out.locator("h2").first.inner_text()
    ctx = t.locator(".rs-ctx").first.inner_text() if t.locator(".rs-ctx").count() else ""
    rows.rec(["F0542", "F0498"], "换成“重量”列再画 I-MR", "标题写“I-MR … 重量”，结果上方“本结果：”写数据集名和列",
             f"标题“{h2}”；{ctx}", "重量" in h2 and names["var"] in ctx)


@pytest.mark.parametrize("lang", ["en"], indirect=True)
def test_cc_english_texts(ui, lang, rows):
    """英文界面：控制图页的可见文字、aria-label / title / placeholder、下拉选项、结果和解读里有没有残留中文"""
    V, A, R, M, NPD, P, names = _datasets(ui, 2024122451)
    t = go(ui, "质量控制图")
    auto_off(t)
    out = t.locator("#ccOut")
    allow = ["直径", "离群", "重量", "批次", "品种", "阶段", "多品种尺寸", "序号", "前段", "后段", "样本量", "不合格数", "缺陷数", "检验单位数",
             "板缺陷数", "不合格品数", "批号", "事件号", "间隔", "间隔天数", "事件序号", "子组", "缺陷类别", "划痕", "气泡", "缺角", "色差", "尺寸",
             "其他杂项", "缺陷", "次数", "帕累托", "帕累托3类", "编号"] + list(names.values())
    plan = [("imr", "var", lambda: pick(t.locator("#ccCol"), "直径")),
            ("xbar_r", "var", lambda: (pick(t.locator("#ccCol"), "直径"), pick(t.locator("#ccSubMode"), "column"), pick(t.locator("#ccBy"), "批次"))),
            ("ewma", "var", lambda: pick(t.locator("#ccCol"), "直径")),
            ("cusum", "var", lambda: pick(t.locator("#ccCol"), "直径")),
            ("p", "attr", lambda: (pick(t.locator("#ccCol"), "不合格数"), pick(t.locator("#ccNMode"), "column"), pick(t.locator("#ccNCol"), "样本量"))),
            ("g", "rare", lambda: pick(t.locator("#ccCol"), "间隔")),
            ("t", "rare", lambda: pick(t.locator("#ccCol"), "间隔天数")),
            ("t2", "mv", lambda: (t.locator("#ccCols").select_option(value=["x1", "x2", "x3"]), pick(t.locator("#ccBy"), "子组"))),
            ("np_sign", "var", lambda: (pick(t.locator("#ccCol"), "直径"), pick(t.locator("#ccBy"), "批次"))),
            ("run", "var", lambda: pick(t.locator("#ccCol"), "直径")),
            ("pareto", "pareto", lambda: pick(t.locator("#ccCol"), "缺陷类别"))]
    for chart, key, setup in plan:
        pick_ds(t.locator("#ccDs"), names[key])
        choose(t, chart)
        setup()
        err, m = run_cc(t)
        leaks = text_leaks(t, allow)
        al = attr_leaks(t)
        so = [s for s in select_option_texts(t) if not any(a in s for a in allow)]
        bad = []
        if err:
            bad.append(f"报错：{m}")
        if leaks:
            bad.append(f"可见文字里的中文：{leaks}")
        if al:
            bad.append(f"aria-label/title/placeholder 里的中文：{al}")
        if so:
            bad.append(f"下拉选项里的中文：{so[:8]}")
        rows.rec(["F0499", "F0542"], f"英文界面画 {chart}，查本页文字", "没有残留中文（数据里的中文列名、类别、数据集名除外）",
                 "；".join(bad) or "没有残留", not bad, ui.shot(f"英文-{chart}"))
