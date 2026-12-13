"""智能解读：根据控制台算出的数字，按固定规则写出中英文两份解读。

不联网、不需要 API 密钥。每份解读包含：
  level     总体判断：good（达标）/ warn（需注意）/ bad（不达标）/ info（中性）
  zh / en   {"headline": 一句话结论, "findings": [主要发现], "checks": [[是否通过, 说明]],
             "cautions": [注意事项], "next": [建议的下一步]}
所有数字都取自计算结果本身，规则里的阈值（例如 Cpk ≥ 1.33）是常用惯例，写在解读里供核对。
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

ALPHA_DEFAULT = 0.05


class _B:
    """同时写中英文两份解读的小工具。"""

    def __init__(self) -> None:
        self.level = "info"
        self.d = {lang: {"headline": "", "findings": [], "checks": [], "cautions": [], "next": []} for lang in ("zh", "en")}

    def headline(self, zh: str, en: str, level: Optional[str] = None) -> None:
        self.d["zh"]["headline"], self.d["en"]["headline"] = zh, en
        if level:
            self.level = level

    def add(self, kind: str, zh: str, en: str) -> None:
        self.d["zh"][kind].append(zh)
        self.d["en"][kind].append(en)

    def check(self, ok: Optional[bool], zh: str, en: str) -> None:
        self.d["zh"]["checks"].append([ok, zh])
        self.d["en"]["checks"].append([ok, en])

    def out(self) -> Dict[str, Any]:
        return {"level": self.level, **self.d}


def _f(v: Any, d: int = 3) -> str:
    if v is None:
        return "—"
    if isinstance(v, (int,)) and not isinstance(v, bool):
        return str(v)
    try:
        x = float(v)
    except (TypeError, ValueError):
        return str(v)
    if x != 0 and (abs(x) < 1e-3 or abs(x) >= 1e5):
        return f"{x:.2e}"
    return f"{x:.{d}f}".rstrip("0").rstrip(".") if "." in f"{x:.{d}f}" else f"{x:.{d}f}"


def _p(p: Optional[float]) -> str:
    if p is None:
        return "—"
    return "< 0.001" if p < 0.001 else f"{p:.3f}"


def _pe(p: Optional[float]) -> str:
    """写成 "p = 0.114" 或 "p < 0.001"。"""
    if p is None:
        return "p = —"
    return "p < 0.001" if p < 0.001 else f"p = {p:.3f}"


# ---------------------------------------------------------------- 正态性
def normality(r: Dict[str, Any]) -> Dict[str, Any]:
    b = _B()
    sw, ad, ds = r.get("shapiro_wilk") or {}, r.get("anderson_darling") or {}, r.get("describe") or {}
    n = ds.get("n") or ad.get("n") or 0
    p_sw, p_ad = sw.get("p"), ad.get("p")
    ps = [p for p in (p_sw, p_ad) if p is not None]
    reject = any(p < ALPHA_DEFAULT for p in ps)
    if not ps:
        b.headline("样本太少，无法检验正态性。", "Too few values to test normality.", "warn")
    elif reject:
        b.headline("数据很可能不服从正态分布。", "The data are probably not normally distributed.", "warn")
    else:
        b.headline("没有发现偏离正态的证据，可以按正态处理。",
                   "No evidence against normality; treating the data as normal is reasonable.", "good")
    if p_sw is not None:
        b.check(p_sw >= ALPHA_DEFAULT, f"Shapiro-Wilk {_pe(p_sw)}（≥ 0.05 视为正态）",
                f"Shapiro-Wilk {_pe(p_sw)} (≥ 0.05 treated as normal)")
    if p_ad is not None:
        b.check(p_ad >= ALPHA_DEFAULT, f"Anderson-Darling {_pe(p_ad)}", f"Anderson-Darling {_pe(p_ad)}")
    sk, ku = ds.get("skewness"), ds.get("kurtosis")
    if sk is not None:
        if abs(sk) >= 1:
            b.add("findings", f"偏度 {_f(sk, 2)}，分布明显{'右' if sk > 0 else '左'}偏。",
                  f"Skewness {_f(sk, 2)}: clearly {'right' if sk > 0 else 'left'}-skewed.")
        elif abs(sk) >= 0.5:
            b.add("findings", f"偏度 {_f(sk, 2)}，有轻度{'右' if sk > 0 else '左'}偏。",
                  f"Skewness {_f(sk, 2)}: mildly {'right' if sk > 0 else 'left'}-skewed.")
        else:
            b.add("findings", f"偏度 {_f(sk, 2)}，大致对称。", f"Skewness {_f(sk, 2)}: roughly symmetric.")
    if ku is not None and abs(ku) >= 1:
        b.add("findings", f"超额峰度 {_f(ku, 2)}，尾部比正态{'更厚' if ku > 0 else '更薄'}。",
              f"Excess kurtosis {_f(ku, 2)}: tails are {'heavier' if ku > 0 else 'lighter'} than normal.")
    if n and n < 20:
        b.add("cautions", f"样本只有 {n} 个，检验的把握度低：“没有拒绝”不等于“证明是正态”。",
              f"Only {n} values: the test has little power, so 'not rejected' does not prove normality.")
    if n and n > 2000:
        b.add("cautions", f"样本有 {n} 个，很小的偏离也会显著；请结合概率图看偏离是否有实际影响。",
              f"With {n} values even tiny departures are significant; check the probability plot for practical impact.")
    b.add("cautions", "如果数据有时间顺序，先看控制图：过程不稳定（有偏移、漂移或自相关）时，正态性检验的结论没有意义。",
          "If the data are time-ordered, check a control chart first: when the process is unstable (shifts, drift, autocorrelation), a normality test is not meaningful.")
    if reject:
        b.add("next", "算过程能力时选“Box-Cox 变换”，或改用非参数检验。",
              "For capability analysis choose the Box-Cox transform, or use nonparametric tests.")
        b.add("next", "画单值控制图时注意误报会增多；EWMA 对非正态更稳健。",
              "Individuals charts give more false alarms on non-normal data; EWMA is more robust.")
    else:
        b.add("next", "可以直接做过程能力分析或 t 检验。", "You can go on to capability analysis or t-tests.")
    return b.out()


# ---------------------------------------------------------------- 过程能力
def _cap_grade(v: float) -> tuple:
    if v >= 1.67:
        return "good", "很好（≥ 1.67）", "excellent (≥ 1.67)"
    if v >= 1.33:
        return "good", "达标（≥ 1.33）", "capable (≥ 1.33)"
    if v >= 1.0:
        return "warn", "勉强（1.00–1.33）", "marginal (1.00–1.33)"
    return "bad", "不达标（< 1.00）", "not capable (< 1.00)"


def capability(r: Dict[str, Any]) -> Dict[str, Any]:
    b = _B()
    w, o = r.get("within") or {}, r.get("overall") or {}
    cpk, ppk, cp, pp = w.get("Cpk"), o.get("Ppk"), w.get("Cp"), o.get("Pp")
    main = cpk if cpk is not None else ppk
    if main is None:
        b.headline("没有规格限，无法计算能力指数。", "No specification limits, so no capability index.", "info")
        return b.out()
    lvl, gz, ge = _cap_grade(main)
    name = "Cpk" if cpk is not None else "Ppk"
    if lvl == "good":
        b.headline(f"过程能力{gz[:2]}：{name} = {_f(main, 2)}。", f"The process is capable: {name} = {_f(main, 2)}.", lvl)
    elif lvl == "warn":
        b.headline(f"过程能力勉强：{name} = {_f(main, 2)}，低于常用的 1.33。",
                   f"Capability is marginal: {name} = {_f(main, 2)}, below the usual 1.33.", lvl)
    else:
        b.headline(f"过程能力不足：{name} = {_f(main, 2)}，会产生较多不合格品。",
                   f"The process is not capable: {name} = {_f(main, 2)}; expect many nonconforming parts.", lvl)
    if cpk is not None:
        g = _cap_grade(cpk)
        b.check(cpk >= 1.33, f"Cpk（组内，短期）= {_f(cpk, 2)}，{g[1]}", f"Cpk (within, short-term) = {_f(cpk, 2)}, {g[2]}")
    if ppk is not None:
        g = _cap_grade(ppk)
        ci = o.get("Ppk_ci")
        cz = f"，95% 置信区间 {_f(ci[0], 2)}–{_f(ci[1], 2)}" if ci else ""
        ce = f", 95% CI {_f(ci[0], 2)}–{_f(ci[1], 2)}" if ci else ""
        b.check(ppk >= 1.33, f"Ppk（整体，长期）= {_f(ppk, 2)}，{g[1]}{cz}", f"Ppk (overall, long-term) = {_f(ppk, 2)}, {g[2]}{ce}")
        if ci and ci[0] < 1.33 <= ppk:
            b.add("cautions", "Ppk 的点估计达标，但置信区间下限低于 1.33，样本还不足以确认达标。",
                  "The Ppk estimate meets 1.33 but its lower confidence limit does not; more data are needed to confirm.")
    if cp is not None and cpk is not None and cp - cpk > 0.2:
        b.add("findings", f"Cp = {_f(cp, 2)} 明显高于 Cpk = {_f(cpk, 2)}：过程均值偏离规格中心。把均值调回中心，Cpk 最多可升到 {_f(cp, 2)}。",
              f"Cp = {_f(cp, 2)} is well above Cpk = {_f(cpk, 2)}: the mean is off-center. Re-centering could raise Cpk up to {_f(cp, 2)}.")
    elif cp is not None and cpk is not None:
        b.add("findings", "过程基本居中（Cp 与 Cpk 接近）；要提高能力需要减小波动。",
              "The process is roughly centered (Cp ≈ Cpk); improving capability means reducing variation.")
    if cpk and ppk and ppk < 0.85 * cpk:
        b.add("findings", f"Ppk（{_f(ppk, 2)}）比 Cpk（{_f(cpk, 2)}）低很多：长期波动大于短期波动，过程可能有偏移或漂移。",
              f"Ppk ({_f(ppk, 2)}) is much lower than Cpk ({_f(cpk, 2)}): long-term variation exceeds short-term, suggesting shifts or drift.")
        b.add("next", "先用控制图检查过程是否稳定，找到并消除偏移原因后再评价能力。",
              "Check stability with a control chart first; remove the causes of shifts before judging capability.")
    ppm = (r.get("ppm") or {}).get("expected_overall") or {}
    if ppm.get("total") is not None:
        b.add("findings", f"按整体正态模型预计不合格品率约 {_f(ppm['total'], 1)} PPM（每百万件）。",
              f"Expected nonconforming rate (overall normal model): about {_f(ppm['total'], 1)} PPM.")
    obs = (r.get("ppm") or {}).get("observed") or {}
    if obs.get("total"):
        b.add("findings", f"样本中实际超出规格的比例折合 {_f(obs['total'], 1)} PPM。",
              f"Observed out-of-spec rate in the sample: {_f(obs['total'], 1)} PPM.")
    norm = r.get("normality") or {}
    p = norm.get("p")
    transformed = bool(r.get("boxcox"))
    if p is not None:
        b.check(p >= ALPHA_DEFAULT, f"{'变换后' if transformed else ''}正态性（{norm.get('test', 'AD')}）{_pe(p)}",
                f"Normality{' after transform' if transformed else ''} ({norm.get('test', 'AD')}) {_pe(p)}")
        if p < ALPHA_DEFAULT:
            b.add("cautions", "数据不服从正态，能力指数和 PPM 可能不准。" + ("" if transformed else "可以选“Box-Cox 变换”重算。"),
                  "The data are not normal, so the indices and PPM may be inaccurate." + ("" if transformed else " Try the Box-Cox transform."))
    if transformed:
        lam = (r.get("boxcox") or {}).get("lambda_used")
        b.add("findings", f"已做 Box-Cox 变换（λ = {_f(lam, 2)}），指数在变换后的尺度上计算。",
              f"Box-Cox transform applied (λ = {_f(lam, 2)}); indices are on the transformed scale.")
    n = r.get("n") or 0
    if n and n < 100:
        b.add("cautions", f"样本只有 {n} 个，能力指数的不确定性较大，常用建议是至少 100 个数据。",
              f"Only {n} values: the indices are uncertain; at least 100 is a common recommendation.")
    spec = r.get("spec") or {}
    if (spec.get("lsl") is None) != (spec.get("usl") is None):
        b.add("cautions", "只给了单侧规格限，所以没有 Cp / Pp，只看单侧指数。",
              "Only one specification limit, so Cp/Pp are not defined; read the one-sided index.")
    if lvl != "good":
        b.add("next", "找出波动的主要来源（量具、原料、设备、班次），用假设检验或方差分析比较各因素。",
              "Look for the main sources of variation (gauge, material, machine, shift) and compare them with tests or ANOVA.")
    b.add("next", "导出报告前确认数据来自稳定的过程。", "Before reporting, confirm the data come from a stable process.")
    return b.out()


# ---------------------------------------------------------------- 假设检验
TEST_EN = {
    "t_one": "one-sample t-test", "t_two": "two-sample t-test", "t_paired": "paired t-test",
    "prop_one": "one-proportion test", "prop_two": "two-proportion test", "var_one": "one-variance test",
    "var_two": "two-variance test", "anova": "one-way ANOVA", "levene": "test for equal variances",
    "sign": "sign test", "wilcoxon": "Wilcoxon signed-rank test", "mann_whitney": "Mann-Whitney test",
}


def hypothesis(r: Dict[str, Any]) -> Dict[str, Any]:
    b = _B()
    tid = (r.get("input") or {}).get("test") or ""
    name_zh, name_en = r.get("name") or tid, TEST_EN.get(tid, tid)
    p = r.get("p")
    conf = r.get("conf") or 0.95
    alpha = round(1 - conf, 4) if 0 < conf < 1 else ALPHA_DEFAULT
    if p is None:
        b.headline(f"{name_zh}没有得到 p 值。", f"The {name_en} returned no p-value.", "info")
        return b.out()
    sig = p < alpha
    hyp = r.get("hypothesis") or ""
    if sig:
        b.headline(f"在 {alpha:g} 水平上拒绝原假设：差异有统计学意义（{_pe(p)}）。",
                   f"Reject the null hypothesis at the {alpha:g} level: the difference is statistically significant ({_pe(p)}).", "warn")
    else:
        b.headline(f"在 {alpha:g} 水平上不能拒绝原假设（{_pe(p)}）：没有足够证据说明存在差异。",
                   f"Fail to reject the null hypothesis at the {alpha:g} level ({_pe(p)}): not enough evidence of a difference.", "info")
    if hyp:
        b.add("findings", f"检验：{name_zh}；{hyp}", f"Test: {name_en}; {hyp}")
    st = r.get("statistic") or {}
    if st.get("value") is not None:
        b.add("findings", f"统计量 {st.get('name', '')} = {_f(st['value'])}" + (f"，自由度 {_f(r['df'])}" if r.get("df") is not None else ""),
              f"Statistic {st.get('name', '')} = {_f(st['value'])}" + (f", df = {_f(r['df'])}" if r.get("df") is not None else ""))
    ci = r.get("ci")
    if isinstance(ci, (list, tuple)) and len(ci) == 2:
        b.add("findings", f"{int(conf * 100)}% 置信区间：{_f(ci[0])} 到 {_f(ci[1])}。",
              f"{int(conf * 100)}% confidence interval: {_f(ci[0])} to {_f(ci[1])}.")
    b.check(not sig, f"{_pe(p)}，显著性水平 α = {alpha:g}", f"{_pe(p)}, significance level α = {alpha:g}")
    n = r.get("n")
    if tid in ("t_one", "t_two", "t_paired", "anova") and isinstance(n, int) and n < 30:
        b.add("cautions", f"样本较小（n = {n}），t 检验和方差分析要求数据近似正态；可先做正态性检验，或改用非参数检验。",
              f"Small sample (n = {n}): t-tests and ANOVA assume approximate normality; check normality or use a nonparametric test.")
    if tid in ("var_one", "var_two"):
        b.add("cautions", "卡方和 F 检验对非正态很敏感；数据不正态时请看 Levene / Brown-Forsythe 的结果。",
              "Chi-square and F tests are very sensitive to non-normality; rely on Levene/Brown-Forsythe if the data are not normal.")
    if tid == "anova" and sig:
        b.add("next", "方差分析只说明“至少有一组不同”；要知道是哪几组，请两两比较并校正多重比较。",
              "ANOVA only says at least one group differs; use pairwise comparisons with a multiple-comparison correction to find which.")
    if tid == "anova":
        b.add("next", "用“等方差检验”确认各组方差相近。", "Use the equal-variances test to confirm similar group variances.")
    if sig:
        b.add("cautions", "统计显著不等于实际重要：请看估计值和置信区间，判断差异是否大到有工程意义。",
              "Statistical significance is not practical importance: judge from the estimate and interval whether the difference matters in practice.")
    else:
        b.add("cautions", "“不能拒绝”不等于“证明相同”；样本小时检验的把握度可能不够。",
              "Failing to reject is not proof of equality; with small samples the test may lack power.")
    return b.out()


# ---------------------------------------------------------------- 蒙特卡洛 ARL
def arl_study(r: Dict[str, Any]) -> Dict[str, Any]:
    b = _B()
    res = r.get("results") or []
    if not res:
        b.headline("没有结果。", "No results.", "info")
        return b.out()
    target = r.get("target_arl0")
    ced = (r.get("tau") or 1) > 1
    metric_zh, metric_en = ("条件检测延迟 CED", "conditional expected delay (CED)") if ced else ("失控 ARL₁", "out-of-control ARL₁")
    bad = [x for x in res if x.get("status") == "off_target"]
    imp = [x for x in res if x.get("status") == "imprecise"]
    for x in res:
        a0, se = x.get("arl0"), x.get("arl0_mcse") or 0
        st = x.get("status")
        b.check(st == "ok" if st != "imprecise" else None,
                f"{x['name']}：验证 ARL₀ = {_f(a0, 1)} ± {_f(se, 1)}（目标 {_f(target, 0)}）" + {"ok": "，达标", "imprecise": "，精度不足", "off_target": "，偏离目标"}.get(st, ""),
                f"{x['name']}: validated ARL₀ = {_f(a0, 1)} ± {_f(se, 1)} (target {_f(target, 0)})" + {"ok": ", on target", "imprecise": ", imprecise", "off_target": ", off target"}.get(st, ""))
    deltas = [o["delta"] for o in res[0].get("oc", [])]
    winners = []
    for j, d in enumerate(deltas):
        vals = []
        for x in res:
            o = x["oc"][j] if j < len(x.get("oc", [])) else {}
            v = o.get("ced") if ced else o.get("arl")
            if v is not None:
                vals.append((v, x["name"], (o.get("ced_mcse") if ced else o.get("mcse")) or 0))
        if not vals:
            continue
        vals.sort()
        best, second = vals[0], (vals[1] if len(vals) > 1 else None)
        tied = second is not None and second[0] - best[0] <= 2 * (best[2] + second[2])
        winners.append({best[1], second[1]} if tied else {best[1]})
        if tied:
            b.add("findings", f"δ = {_f(d, 2)}：{best[1]}（{_f(best[0], 2)}）与 {second[1]}（{_f(second[0], 2)}）相差在蒙特卡洛误差内，视为相当。",
                  f"δ = {_f(d, 2)}: {best[1]} ({_f(best[0], 2)}) and {second[1]} ({_f(second[0], 2)}) are within Monte Carlo error; treat them as tied.")
        else:
            b.add("findings", f"δ = {_f(d, 2)}：{best[1]} 最快，{metric_zh} = {_f(best[0], 2)}。",
                  f"δ = {_f(d, 2)}: {best[1]} is fastest, {metric_en} = {_f(best[0], 2)}.")
    common = set.intersection(*winners) if winners else set()
    if common:
        top = sorted(common)[0]
        b.headline(f"在所有偏移量下 {top} 都最快或并列最快（{metric_zh}最小）。",
                   f"{top} is fastest or tied for fastest at every shift size (smallest {metric_en}).", "good" if not bad else "warn")
    elif winners:
        b.headline("没有一张图在所有偏移下都最好：小偏移和大偏移的最佳方法不同。",
                   "No single chart is best at every shift: the best method differs between small and large shifts.", "good" if not bad else "warn")
    if bad:
        b.level = "warn"
        b.add("cautions", "有控制图的验证 ARL₀ 偏离目标，它的 ARL₁ 不能和其他图公平比较：" + "、".join(x["name"] for x in bad),
              "Some charts missed the ARL₀ target, so their ARL₁ is not a fair comparison: " + ", ".join(x["name"] for x in bad))
    if imp:
        b.add("next", "有图的 ARL₀ 精度不足：把“精度”调到“精细”再跑一次。",
              "Some ARL₀ estimates are imprecise: rerun with the 'fine' precision setting.")
    if ced:
        b.add("findings", f"故障从第 τ = {r['tau']} 个点开始，表中是条件检测延迟（只统计故障前没有误报的运行）。",
              f"The fault starts at τ = {r['tau']}; the table shows conditional expected delay (runs without a false alarm before τ).")
    cens = [x["name"] for x in res if any((o.get("censored") or 0) > 0 for o in x.get("oc", []))]
    if cens:
        b.add("cautions", "部分运行到最大长度仍未报警（截断），表中是受限均值，真实 ARL₁ 会更大：" + "、".join(cens),
              "Some runs hit the maximum length without an alarm (censored); the table shows restricted means and the true ARL₁ is larger: " + ", ".join(cens))
    b.add("next", "用“单条路径演示”看一条具体数据上各图何时报警；用相同种子可以复现这组结果。",
          "Use the single-path demo to see when each chart alarms on one series; the same seed reproduces these results.")
    return b.out()


# ---------------------------------------------------------------- 单条路径
def path_demo(r: Dict[str, Any]) -> Dict[str, Any]:
    b = _B()
    tau = r.get("tau")
    rows = []
    for c in r.get("charts") or []:
        fa = c.get("first_alarm")
        if fa is None:
            b.add("findings", f"{c['name']}：整段没有报警。", f"{c['name']}: no alarm in the whole series.")
            rows.append((None, c["name"]))
        elif tau and fa < tau:
            b.add("findings", f"{c['name']}：第 {fa} 点报警，在故障开始（τ = {tau}）之前，属于误报。",
                  f"{c['name']}: alarm at point {fa}, before the fault starts (τ = {tau}): a false alarm.")
            rows.append((None, c["name"]))
        elif tau:
            delay = fa - tau + 1
            b.add("findings", f"{c['name']}：第 {fa} 点报警，故障开始后第 {delay} 个点发现。",
                  f"{c['name']}: alarm at point {fa}, {delay} points after the fault started.")
            rows.append((delay, c["name"]))
        else:
            b.add("findings", f"{c['name']}：第 {fa} 点报警（数据无故障，属于误报）。",
                  f"{c['name']}: alarm at point {fa} (no fault in the data, so a false alarm).")
    hits = sorted([x for x in rows if x[0] is not None])
    if tau and hits:
        first = [x[1] for x in hits if x[0] == hits[0][0]]
        if len(first) > 1:
            b.headline(f"这条数据上 {'、'.join(first)} 同时最先发现故障（延迟 {hits[0][0]} 个点）。",
                       f"On this series {', '.join(first)} tied for first detection ({hits[0][0]} points after the fault began).", "good")
        else:
            b.headline(f"这条数据上 {first[0]} 最先发现故障（延迟 {hits[0][0]} 个点）。",
                       f"On this series {first[0]} detected the fault first ({hits[0][0]} points after it began).", "good")
    elif tau:
        b.headline("这条数据上没有控制图在故障后及时报警。", "No chart alarmed after the fault on this series.", "warn")
    else:
        b.headline("这是一条无故障数据，报警都是误报。", "This series has no fault, so any alarm is false.", "info")
    b.add("cautions", "这只是一条随机路径，报警早晚有偶然性；要比较方法，请看蒙特卡洛 ARL。",
          "This is one random path, so alarm times vary by chance; compare methods with the Monte Carlo ARL study.")
    b.add("next", "换几个随机种子看看结论是否稳定，或运行蒙特卡洛比较。",
          "Try a few seeds to see if the picture holds, or run the Monte Carlo comparison.")
    return b.out()
