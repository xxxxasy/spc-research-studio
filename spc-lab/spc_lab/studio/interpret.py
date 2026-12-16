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
        self.extra: Dict[str, Any] = {}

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

    def say(self, kind: str, key: str, i: int = 0, **kw: Any) -> None:
        """从表述库取第 i 种说法加到 kind 段（中英文同时）。"""
        zh, en = phrase(key, i, **kw)
        self.add(kind, zh, en)

    def alt(self, zh: str, en: str) -> None:
        """“另一种说法”：同一结果换个角度的表述（方便写论文时换着说）。"""
        self.extra.setdefault("alt", {"zh": [], "en": []})
        self.extra["alt"]["zh"].append(zh)
        self.extra["alt"]["en"].append(en)

    def alts(self, key: str, skip: int = 0, **kw: Any) -> None:
        """把表述库里某个术语除第 skip 种以外的说法都放进“另一种说法”。"""
        for i in range(len(PHRASES[key]["zh"])):
            if i != skip:
                self.alt(*phrase(key, i, **kw))

    def out(self) -> Dict[str, Any]:
        res = {"level": self.level, **self.d}
        alt = self.extra.get("alt")
        if alt and alt["zh"]:  # 只有写了“另一种说法”时才多出 alt 字段，旧结果的结构不变
            for lang in ("zh", "en"):
                res[lang] = dict(res[lang], alt=list(dict.fromkeys(alt[lang])))
        return res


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


# ---------------------------------------------------------------- SPC 术语和表述库（改版方案 6.2）
# 每个术语给出几种中英文说法（同一意思、不同角度），解读里用第 0 种，其余放进“另一种说法”，写论文时可以换着用。
# 说法里可以有 {占位符}，由 phrase(key, i, **kw) 填入数字。
PHRASES: Dict[str, Dict[str, List[str]]] = {
    "arl0_high": {
        "zh": ["ARL₀ 高，在控时误报少", "在控状态下平均要隔更久才误报一次，方案更稳健", "误报率低（≈ 1/ARL₀），虚警少"],
        "en": ["a high ARL₀ means few false alarms while in control", "in control it runs longer on average before a false alarm, i.e. it is more robust",
               "a low false-alarm rate (≈ 1/ARL₀)"]},
    "arl1_small": {
        "zh": ["ARL₁ 小，检测延迟短", "检出速度快，失控后平均更早报警", "对该故障更灵敏"],
        "en": ["a small ARL₁ means a short detection delay", "faster detection: it signals sooner after the process goes out of control",
               "more sensitive to this fault"]},
    "fair_compare": {
        "zh": ["各方法先校准到相同 ARL₀，再比较 ARL₁ 才公平", "只在误报水平相同的前提下比较检出速度", "固定 ARL₀ 后，ARL₁ 越小的方法越好"],
        "en": ["calibrate every method to the same ARL₀ before comparing ARL₁", "compare detection speed only at an equal false-alarm level",
               "at a fixed ARL₀, the method with the smaller ARL₁ is better"]},
    "sdrl_large": {
        "zh": ["SDRL 大，游程长度波动大，检出时间不稳定", "运行长度分布很分散，平均值（ARL）不足以概括表现", "同样的 ARL 下，SDRL 越小检出越可预期"],
        "en": ["a large SDRL means run lengths vary widely, so detection time is unstable", "the run-length distribution is very spread out and the ARL alone does not summarise it",
               "at equal ARL, a smaller SDRL means more predictable detection"]},
    "ced": {
        "zh": ["CED 是故障在 τ 时刻才发生时的条件检测延迟（稳态表现）", "只统计故障发生前没有误报的运行，更接近实际监控", "CED 避免了 EWMA / CUSUM 在零状态下过于乐观的 ARL₁"],
        "en": ["CED is the conditional detection delay when the fault starts at τ (steady-state performance)", "it counts only runs with no false alarm before the fault, closer to real monitoring",
               "CED avoids the over-optimistic zero-state ARL₁ of EWMA / CUSUM"]},
    "zero_state": {
        "zh": ["零状态：故障从监控一开始就存在", "零状态 ARL₁ 假设统计量从初值出发就遇到偏移"],
        "en": ["zero-state: the fault is present from the start of monitoring", "zero-state ARL₁ assumes the shift hits a statistic at its starting value"]},
    "steady_state": {
        "zh": ["稳态：过程先在控运行一段时间后才发生故障", "稳态表现更接近实际，记忆型控制图的优势可能变小"],
        "en": ["steady-state: the process runs in control for a while before the fault", "steady-state performance is closer to practice; memory-based charts may lose some of their edge"]},
    "small_shift": {
        "zh": ["小偏移（约 0.5–1σ）下 EWMA / CUSUM 类优于 Shewhart 类", "累积历史信息的控制图对小而持续的偏移更灵敏"],
        "en": ["for small shifts (about 0.5–1σ) EWMA / CUSUM-type charts beat Shewhart-type charts", "charts that accumulate past information are more sensitive to small persistent shifts"]},
    "large_shift": {
        "zh": ["大偏移（≥ 2–3σ）下 Shewhart 类最快", "大偏移时单点越限即可检出，记忆型图的“惯性”反而稍慢"],
        "en": ["for large shifts (≥ 2–3σ) Shewhart-type charts are fastest", "with a large shift a single point crosses the limit, while the inertia of memory-based charts makes them slightly slower"]},
    "phase1": {
        "zh": ["第一阶段（Phase I）：回顾性分析历史数据，确认在控并估计参数、定控制限", "Phase I 用于建立在控基准"],
        "en": ["Phase I: retrospective analysis of historical data to confirm control, estimate parameters and set limits", "Phase I establishes the in-control baseline"]},
    "phase2": {
        "zh": ["第二阶段（Phase II）：用定好的控制限在线监控新数据", "Phase II 评价的是检出速度和误报"],
        "en": ["Phase II: monitoring new data online with the established limits", "Phase II is where detection speed and false alarms are evaluated"]},
    "phase1_estimation": {
        "zh": ["第一阶段样本有限时，参数估计误差会让条件 ARL₀ 偏离目标", "不同的第一阶段样本会给出很不一样的实际误报率"],
        "en": ["with a limited Phase I, estimation error moves the conditional ARL₀ away from target", "different Phase I samples give very different actual false-alarm rates"]},
    "cpk": {
        "zh": ["Cpk 衡量过程在考虑中心偏离后满足规格的能力，≥ 1.33 通常视为达标", "Cpk 低于 Cp 说明过程中心偏离规格中心", "Cpk = 1 时最近一侧规格限恰好在均值 3σ 处"],
        "en": ["Cpk measures capability allowing for an off-centre mean; ≥ 1.33 is usually considered capable", "Cpk below Cp means the process is off the specification centre",
               "Cpk = 1 puts the nearer specification limit exactly 3σ from the mean"]},
    "cp_vs_pp": {
        "zh": ["Cp / Cpk 用组内（短期）σ，Pp / Ppk 用整体（长期）σ", "两者差距大说明组间波动大，过程可能不稳定"],
        "en": ["Cp / Cpk use within (short-term) σ; Pp / Ppk use overall (long-term) σ", "a big gap between them means large between-subgroup variation and possible instability"]},
    "autocorr_false_alarm": {
        "zh": ["正自相关使移动极差低估 σ、控制限偏窄，虚警增多", "观测不独立时，按独立假设设计的控制图实际 ARL₀ 远低于名义值", "自相关下“连续若干点”类判异规则的误报概率不再是名义值"],
        "en": ["positive autocorrelation makes the moving range underestimate σ, so limits are too narrow and false alarms rise", "with dependent observations the actual ARL₀ of a chart designed for independence is far below nominal",
               "under autocorrelation the false-alarm probability of run rules is no longer nominal"]},
    "nonnormal_false_alarm": {
        "zh": ["偏态或厚尾时，正态理论下的控制限一侧误报偏多", "非正态会让实际 ARL₀ 偏离设计值"],
        "en": ["with skew or heavy tails, normal-theory limits give extra false alarms on one side", "non-normality moves the actual ARL₀ away from its design value"]},
    "outlier_phase1": {
        "zh": ["第一阶段的离群点会抬高 σ 估计、放宽控制限，降低第二阶段灵敏度", "受污染的基准会掩盖后续的真实偏移"],
        "en": ["Phase I outliers inflate σ, widen the limits and reduce Phase II sensitivity", "a contaminated baseline masks later real shifts"]},
    "collinear_pca": {
        "zh": ["变量高度相关时协方差矩阵接近奇异，宜用 PCA 的 T² 与 SPE 监控", "主成分 T² 监控主要变化方向，SPE 监控相关结构是否被打破"],
        "en": ["with strongly correlated variables the covariance matrix is near-singular, so monitor PCA T² and SPE", "PCA T² watches the main directions of variation; SPE watches whether the correlation structure breaks"]},
    "count_attribute": {
        "zh": ["计数数据宜用 C / U 图，二值或比例数据宜用 P / NP 图", "计数型控制图的控制限来自泊松 / 二项分布，而不是正态"],
        "en": ["counts call for C / U charts and binary or proportion data for P / NP charts", "attribute-chart limits come from the Poisson / binomial distribution, not the normal"]},
    "change_point": {
        "zh": ["均值在某个时刻发生了阶段性变化", "过程在该时刻前后处于不同的状态（工况）"],
        "en": ["the mean shifted at some point in time", "the process was in different states (regimes) before and after that time"]},
    "stationary": {
        "zh": ["第一阶段要求过程平稳（统计受控）", "有趋势或单位根时，估计的均值和 σ 不代表在控过程"],
        "en": ["Phase I requires a stationary (in-control) process", "with a trend or unit root the estimated mean and σ do not describe the in-control process"]},
}

# 术语表（中英对照与一句话解释），供界面和论文导出查阅
TERMS: List[Dict[str, str]] = [
    {"zh": "平均运行长度 ARL₀", "en": "in-control average run length ARL₀", "explain_zh": "过程在控时平均多少个点误报一次；越大误报越少。", "explain_en": "Average number of points to a false alarm while in control; larger means fewer false alarms."},
    {"zh": "失控平均运行长度 ARL₁", "en": "out-of-control average run length ARL₁", "explain_zh": "失控后平均多少个点报警；越小检出越快。", "explain_en": "Average number of points to a signal after the process goes out of control; smaller means faster detection."},
    {"zh": "运行长度标准差 SDRL", "en": "standard deviation of run length SDRL", "explain_zh": "运行长度的波动；越小检出时间越稳定。", "explain_en": "Spread of run lengths; smaller means more predictable detection."},
    {"zh": "条件期望延迟 CED", "en": "conditional expected delay CED", "explain_zh": "故障在 τ 时刻发生、此前无误报时的平均检出延迟。", "explain_en": "Mean detection delay given the fault starts at τ with no earlier false alarm."},
    {"zh": "零状态 / 稳态", "en": "zero-state / steady-state", "explain_zh": "故障从一开始就有 / 在控运行一段时间后才发生。", "explain_en": "Fault present from the start / occurring after a period in control."},
    {"zh": "第一阶段 / 第二阶段", "en": "Phase I / Phase II", "explain_zh": "回顾性建立基准并定限 / 在线监控新数据。", "explain_en": "Retrospective baseline and limits / online monitoring of new data."},
    {"zh": "过程能力 Cp / Cpk", "en": "process capability Cp / Cpk", "explain_zh": "规格宽度相对过程波动（Cpk 还考虑中心偏离）；≥ 1.33 常视为达标。", "explain_en": "Specification width relative to process spread (Cpk also allows for an off-centre mean); ≥ 1.33 is commonly capable."},
    {"zh": "过程性能 Pp / Ppk", "en": "process performance Pp / Ppk", "explain_zh": "用整体（长期）标准差计算的能力指数。", "explain_en": "Capability indices computed with the overall (long-term) standard deviation."},
    {"zh": "自相关", "en": "autocorrelation", "explain_zh": "相邻观测不独立；会使常规控制图虚警增多。", "explain_en": "Successive observations are dependent; inflates false alarms of standard charts."},
    {"zh": "Ljung–Box 检验", "en": "Ljung–Box test", "explain_zh": "检验前 m 阶自相关是否同时为 0。", "explain_en": "Tests whether the first m autocorrelations are jointly zero."},
    {"zh": "单位根 / ADF 检验", "en": "unit root / ADF test", "explain_zh": "检验序列是否像随机游走一样不平稳。", "explain_en": "Tests whether a series is non-stationary like a random walk."},
    {"zh": "条件数", "en": "condition number", "explain_zh": "相关矩阵最大与最小特征值之比；大则共线严重。", "explain_en": "Ratio of the largest to smallest eigenvalue of the correlation matrix; large means severe collinearity."},
    {"zh": "平方预测误差 SPE（Q 统计量）", "en": "squared prediction error SPE (Q statistic)", "explain_zh": "PCA 残差空间的距离，监控相关结构是否被打破。", "explain_en": "Distance in the PCA residual space; monitors breaks in the correlation structure."},
    {"zh": "理性子组", "en": "rational subgroup", "explain_zh": "在相近条件下采集的一组观测，组内只含随机波动。", "explain_en": "Observations taken under near-identical conditions so that within-group variation is pure noise."},
    {"zh": "过度离散", "en": "overdispersion", "explain_zh": "计数的方差大于泊松（或二项）假设，常规 C / P 图限过窄。", "explain_en": "Count variance exceeding the Poisson (or binomial) assumption; standard C / P limits are too narrow."},
]


def phrase(key: str, i: int = 0, **kw: Any) -> tuple:
    """(中文, 英文)：术语 key 的第 i 种说法（超出范围时取最后一种），并填入占位符。"""
    item = PHRASES[key]
    zh, en = item["zh"][min(i, len(item["zh"]) - 1)], item["en"][min(i, len(item["en"]) - 1)]
    if kw:
        zh, en = zh.format(**kw), en.format(**kw)
    return zh, en


def term_table() -> List[Dict[str, str]]:
    return [dict(t) for t in TERMS]


def angles(b: "_B", conclusion: tuple, basis: List[tuple], alt_keys: List[str], advice: List[tuple],
           level: Optional[str] = None) -> None:
    """按“结论 → 依据 → 另一种说法 → 建议”四段写一份解读（改版方案 6.1）。
    conclusion = (zh, en)；basis = [(ok, zh, en)]；alt_keys = 表述库的键；advice = [(zh, en)]。"""
    b.headline(conclusion[0], conclusion[1], level)
    for ok, zh, en in basis:
        b.check(ok, zh, en)
    for k in alt_keys:
        b.alts(k, skip=-1)
    for zh, en in advice:
        b.add("next", zh, en)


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
    if cpk is not None:
        b.alts("cpk", skip=-1)
    if cpk is not None and ppk is not None:
        b.alts("cp_vs_pp", skip=-1)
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
    for f in r.get("failed") or []:
        b.level = "warn"
        b.add("cautions", f"{f.get('name')} 没有结果：{f.get('error')}",
              f"{f.get('name')} has no result: {(f.get('info') or {}).get('message_en') or f.get('error')}")
    for x in res:
        if x.get("ml"):
            b.add("cautions", f"{x['name']}：{x['ml']['note']}", f"{x['name']}: {x['ml']['note_en']}")
    b.add("next", "用“单条路径演示”看一条具体数据上各图何时报警；用相同种子可以复现这组结果。",
          "Use the single-path demo to see when each chart alarms on one series; the same seed reproduces these results.")
    b.alts("arl1_small", skip=-1)
    b.alts("fair_compare", skip=-1)
    if ced:
        b.alts("ced", skip=-1)
    if len(deltas) > 1 and not common:
        b.alt(*phrase("small_shift"))
        b.alt(*phrase("large_shift"))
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


# ---------------------------------------------------------------- 经典控制图
_TEST_TXT = {
    1: ("1 个点落在 3σ 控制限外", "1 point beyond 3σ"),
    2: ("连续 9 点落在中心线同一侧", "9 points in a row on one side of the centre line"),
    3: ("连续 6 点持续上升或下降", "6 points in a row steadily increasing or decreasing"),
    4: ("连续 14 点上下交替", "14 points in a row alternating up and down"),
    5: ("3 点中有 2 点落在同侧 2σ 外", "2 of 3 points beyond 2σ on the same side"),
    6: ("5 点中有 4 点落在同侧 1σ 外", "4 of 5 points beyond 1σ on the same side"),
    7: ("连续 15 点落在 ±1σ 以内", "15 points in a row within ±1σ"),
    8: ("连续 8 点落在 ±1σ 以外", "8 points in a row beyond ±1σ"),
}
_TEST_MEANING = {
    1: ("通常是突发的特殊原因（换料、设备故障、测量错误）", "usually a sudden special cause (material change, equipment fault, measurement error)"),
    2: ("过程均值可能已经偏移", "the process mean has probably shifted"),
    3: ("可能有逐渐的漂移，如刀具磨损、温度变化", "a gradual drift such as tool wear or temperature change"),
    4: ("可能是两台设备或两个来源交替，或过度调整", "two alternating machines or sources, or over-adjustment"),
    5: ("中等大小的偏移", "a moderate shift"),
    6: ("较小但持续的偏移", "a small but sustained shift"),
    7: ("波动比控制限所假设的小，常见于分层抽样或控制限算错", "less variation than the limits assume, often stratified sampling or wrong limits"),
    8: ("数据可能来自两个不同的分布（混合）", "the data may come from two different distributions (a mixture)"),
}


def _lbls(items: List[Dict[str, Any]], k: int = 6) -> str:
    s = "第 " + "、".join(str(it["label"]) for it in items[:k])
    return s + (f" 等 {len(items)} 个点" if len(items) > k else " 点")


def _lbls_en(items: List[Dict[str, Any]], k: int = 6) -> str:
    s = ("points " if len(items) > 1 else "point ") + ", ".join(str(it["label"]) for it in items[:k])
    return s + (f" and {len(items) - k} more" if len(items) > k else "")


def _rule_txt(p: Dict[str, Any], t: int) -> tuple:
    for d in p.get("tests_text") or []:
        if d.get("t") == t:
            return d["zh"], d["en"]
    return _TEST_TXT[t]


_ATTR = ("p", "np", "u", "c", "laney_p", "laney_u")
_RARE = ("g", "t")


def control_chart(r: Dict[str, Any]) -> Dict[str, Any]:
    chart = r.get("chart")
    if chart == "run":
        return _run_chart(r)
    if chart == "pareto":
        return _pareto(r)
    b = _B()
    panels = r.get("panels") or []
    est = r.get("estimates") or {}
    m = est.get("phase1")
    excluded = set(r.get("excluded_points") or [])
    any1 = any("1" in p["violations"] for p in panels)
    anyf = any(p["n_flagged"] for p in panels)
    first = [(p, p["flagged"][0]) for p in panels if p["flagged"]]
    unit = "子组" if (r.get("axis") or {}).get("unit") == "子组" else "点"
    unit_en = "subgroups" if unit == "子组" else "points"
    if not anyf:
        npts = len(panels[0]["y"]) if panels else 0
        b.headline(f"过程处于统计受控状态：{npts} 个{unit}都没有触发所选判异规则。",
                   f"The process is in statistical control: none of the {npts} {unit_en} triggered the selected rules.", "good")
    else:
        p0, it = min(first, key=lambda t: t[1]["i"])
        if any1:
            k = sum(len(p["violations"].get("1", [])) for p in panels)
            b.headline(f"过程失控：共有 {k} 处超出控制限，最早的信号在第 {it['label']} 点（{p0['zh']}图）。",
                       f"Out of control: {k} point(s) beyond the control limits; the first signal is at point {it['label']} ({p0['en']} chart).", "bad")
        else:
            b.headline(f"没有点超出控制限，但有非随机模式，最早在第 {it['label']} 点（{p0['zh']}图）。",
                       f"No point is beyond the limits, but there are non-random patterns, first at point {it['label']} ({p0['en']} chart).", "warn")
    # 判断依据：每个面板实际套用的规则
    rules = r.get("rules_set")
    for p in panels:
        tt = p.get("tests") or []
        if not tt:
            continue
        if p.get("custom_rule"):
            zh, en = _rule_txt(p, 1)
            b.check(None, f"{p['zh']}图的报警规则：{zh}", f"{p['en']} chart alarm rule: {en}")
            continue
        names_zh = "；".join(f"{t}. {_rule_txt(p, t)[0]}" for t in tt)
        names_en = "; ".join(f"{t}. {_rule_txt(p, t)[1]}" for t in tt)
        note_zh = note_en = ""
        if p["key"] in ("R", "S", "MR") or chart in _ATTR:
            note_zh, note_en = "（极差、标准差、移动极差和计数型图只做规则 1–4 中所选的几条）", " (range, SD, moving-range and attribute charts use only the selected rules among 1–4)"
        if p.get("tests_note"):
            note_zh, note_en = "（" + p["tests_note"][0] + "）", " (" + p["tests_note"][1] + ")"
        b.check(None, f"{p['zh']}图套用的判异规则：{names_zh}{note_zh}", f"{p['en']} chart rules applied: {names_en}{note_en}")
    if est.get("sigma") is not None and chart not in _ATTR:
        b.check(None, f"中心线 {_f(est.get('mean'), 4)}，σ = {_f(est.get('sigma'), 4)}（{est.get('sigma_method')}）",
                f"Centre {_f(est.get('mean'), 4)}, σ = {_f(est.get('sigma'), 4)} ({est.get('sigma_method_en')})")
    elif est.get("center") is not None:
        b.check(None, f"中心线 {est.get('center_label')} = {_f(est.get('center'), 4)}",
                f"Centre line {est.get('center_label')} = {_f(est.get('center'), 4)}")
    for p in panels:
        if p["n_flagged"]:
            b.check(False, f"{p['zh']}图：{p['n_flagged']} 个点触发规则", f"{p['en']} chart: {p['n_flagged']} point(s) flagged")
        else:
            b.check(True, f"{p['zh']}图：没有异常", f"{p['en']} chart: no signals")
    # 主要发现
    for p in panels:
        for t in sorted(int(k) for k in p["violations"]):
            items = [f for f in p["flagged"] if t in f["tests"]]
            zh, en = _rule_txt(p, t)
            if p.get("custom_rule"):
                b.add("findings", f"{p['zh']}图（{zh}）：{_lbls(items)}。", f"{p['en']} chart ({en}): {_lbls_en(items)}.")
                continue
            mz, me = _TEST_MEANING[t]
            b.add("findings", f"{p['zh']}图 规则 {t}（{zh}）：{_lbls(items)}。{mz}。",
                  f"{p['en']} chart, rule {t} ({en}): {_lbls_en(items)}. Possible cause: {me}.")
    if m:
        for p in panels:
            a = sum(1 for f in p["flagged"] if f["i"] < m)
            c = p["n_flagged"] - a
            if p["n_flagged"]:
                b.add("findings", f"{p['zh']}图：用前 {m} 个{unit}估计控制限（第一阶段），其中 {a} 个异常；之后的第二阶段（监控）有 {c} 个。",
                      f"{p['en']} chart: limits estimated from the first {m} {unit_en} (phase I), with {a} flagged; {c} flagged in phase II (monitoring).")
    disp = [p for p in panels[1:] if p["n_flagged"] and p["key"] in ("R", "S", "MR")]
    if disp and len(panels) > 1 and chart in ("xbar_r", "xbar_s", "imr_r", "imr_s"):
        b.add("findings", "离散程度图（R 或 S）有异常：组内波动本身不稳定时，均值图的控制限也不可靠，应先找离散程度变化的原因。",
              "The spread chart (R or S) shows signals: when within-subgroup variation is unstable, the mean chart's limits are unreliable too, so investigate the spread first.")
    _cc_extra(b, r, panels, est)
    # 第一阶段：剔除、迭代、分阶段
    if excluded:
        pts = sorted(excluded)
        shown = "、".join(str(v) for v in pts[:12]) + (" 等" if len(pts) > 12 else "")
        b.add("findings", f"剔除了 {len(pts)} 个{unit}（第 {shown} 个）：它们仍画在图上（空心标记），但不参与估计控制限。",
              f"{len(pts)} {unit_en} were excluded (no. {', '.join(str(v) for v in pts[:12])}{' …' if len(pts) > 12 else ''}): still plotted (hollow markers) but not used to estimate the limits.")
    rounds = r.get("rounds") or []
    if len(rounds) > 1:
        n_new = sum(len(x.get("excluded_new", [])) for x in rounds[1:])
        last = rounds[-1]
        b.add("findings", f"自动迭代剔除做了 {len(rounds) - 1} 轮，共剔除 {n_new} 个失控{unit}；"
                          + ("最后一轮之后第一阶段已没有新的失控点。" if anyf is False or not _phase1_signals(panels, m, excluded) else "达到轮数上限时仍有失控点。"),
              f"Iterative exclusion ran {len(rounds) - 1} round(s), removing {n_new} out-of-control {unit_en}; "
              + ("no new phase I signals remain." if anyf is False or not _phase1_signals(panels, m, excluded) else "signals remained when the round limit was reached."))
        if last.get("error"):
            b.add("cautions", f"迭代在第 {last['round']} 轮停止：{last['error']}", f"Iteration stopped at round {last['round']}: {last['error']}")
        b.add("cautions", "只在找到并消除了原因的点上剔除才合理；不问原因地反复剔除会让控制限越来越窄、误报变多（Montgomery 第 6.2 节）。",
              "Exclude points only when their cause has been found and removed; dropping points blindly narrows the limits and raises false alarms (Montgomery §6.2).")
    stg = r.get("stages") or []
    if stg:
        names = "、".join(s["name"] for s in stg[:8])
        b.add("findings", f"分 {len(stg)} 个阶段（{names}{' 等' if len(stg) > 8 else ''}）各自估计控制限，图上的台阶就是阶段之间控制限的变化。",
              f"{len(stg)} stages ({', '.join(s['name'] for s in stg[:8])}{' …' if len(stg) > 8 else ''}) each have their own limits; the steps in the limits mark the stage changes.")
        mus = [s["estimates"].get("mean", s["estimates"].get("center")) for s in stg]
        if all(v is not None for v in mus) and len(mus) >= 2:
            b.add("findings", "各阶段的中心线：" + "；".join(f"{s['name']} {_f(v, 4)}" for s, v in zip(stg, mus)) + "。",
                  "Centre line by stage: " + "; ".join(f"{s['name']} {_f(v, 4)}" for s, v in zip(stg, mus)) + ".")
    sg = r.get("subgroups") or {}
    if sg.get("dropped"):
        d = sg["dropped"]
        b.add("cautions", f"有 {len(d)} 个子组只有 1 个有效值，没有画进图里（子组 {', '.join(x['label'] for x in d[:6])}）。"
                          "如果想保留，可以把“不完整的子组”改成“保留（子组大小可变）”。",
              f"{len(d)} subgroup(s) had a single valid value and were left out (subgroup {', '.join(x['label'] for x in d[:6])}). "
              "To keep them, set 'incomplete subgroups' to 'keep (variable size)'.")
    lp = sg.get("last_partial")
    if lp and lp.get("kept") and lp["n"] < lp["size"]:
        b.add("cautions", f"最后一个子组只有 {lp['n']} 个值（不足 {lp['size']} 个），按较小的子组大小画（控制限更宽）。",
              f"The last subgroup has only {lp['n']} values (fewer than {lp['size']}), so it is plotted with its own wider limits.")
    tr = r.get("transform")
    if tr:
        if tr.get("kind") == "boxcox":
            b.add("findings", f"画图前做了 Box-Cox 变换（λ = {_f(tr['lambda_used'], 3)}，极大似然估计 {_f(tr['lambda_mle'], 3)}），控制限和规则都在变换后的尺度上。",
                  f"Data were Box-Cox transformed first (λ = {_f(tr['lambda_used'], 3)}, MLE {_f(tr['lambda_mle'], 3)}); limits and rules are on the transformed scale.")
        else:
            fam = tr.get("family", "")
            pa = tr.get("p_after")
            pz = f"，变换后 Anderson-Darling 正态性检验 p = {_f(pa, 3)}" if pa is not None else ""
            pe = f"; Anderson-Darling p = {_f(pa, 3)} after transforming" if pa is not None else ""
            b.add("findings", f"画图前做了 Johnson {fam} 变换{pz}，控制限和规则都在变换后的尺度上。",
                  f"Data were Johnson {fam} transformed first{pe}; limits and rules are on the transformed scale.")
            if tr.get("ok") is False:
                b.add("cautions", "Johnson 变换后的数据仍不够接近正态（p 值低于 0.10），控制限的误报率可能与名义值不同；可考虑非参数控制图。",
                      "Even after the Johnson transform the data are not close to normal (p below 0.10), so the false-alarm rate may differ from nominal; consider a nonparametric chart.")
    # 注意事项
    lag = est.get("lag1")
    if lag is not None and abs(lag) >= 0.3:
        b.add("cautions", f"数据有明显自相关（一阶自相关 {_f(lag, 2)}）。控制图假设各点独立，正自相关会使误报增多、负自相关会漏报。建议到“预测”页用 ARIMA 模型拟合，再看它的残差控制图（基于模型的残差图）。",
              f"The data are clearly autocorrelated (lag-1 autocorrelation {_f(lag, 2)}). Control charts assume independent points: positive autocorrelation causes extra false alarms, negative causes missed signals. Fit an ARIMA model on the Forecast page and use its residual control chart.")
    if anyf and not m and not excluded and not est.get("sigma_known") and not est.get("p_known") and not stg:
        b.add("cautions", "控制限是用含异常点的全部数据估计的。找到并消除原因后，剔除这些点（点图上的点或用“剔除失控点后重算”）重新计算，控制限会更准。",
              "The limits were estimated from all data, including the flagged points. After finding the causes, exclude those points (click them on the chart or use 'exclude signals and recompute') and recompute.")
    npts = est.get("n_subgroups") or est.get("n_points") or 0
    base_n = est.get("n_base") or m or npts
    if chart in ("xbar_r", "xbar_s", "imr_r", "imr_s", "t2", "gv") and base_n < 20:
        b.add("cautions", f"只用 {base_n} 个子组估计控制限，少于常用的 20–25 个，控制限误差较大。",
              f"Only {base_n} subgroups were used to estimate the limits, fewer than the usual 20–25, so the limits are imprecise.")
    elif chart not in ("xbar_r", "xbar_s", "imr_r", "imr_s", "t2", "gv") and base_n < 25 and not est.get("sigma_known"):
        b.add("cautions", f"只用 {base_n} 个点估计控制限，少于常用的 25 个，控制限误差较大。",
              f"Only {base_n} points were used to estimate the limits, fewer than the usual 25, so the limits are imprecise.")
    a0 = r.get("arl0")
    if a0 and a0.get("arl"):
        how = "解析值" if a0.get("method") == "exact" else f"模拟估计，标准误 {_f(a0.get('se'), 2)}"
        how_en = "exact" if a0.get("method") == "exact" else f"simulated, SE {_f(a0.get('se'), 2)}"
        ts = "、".join(str(t) for t in a0.get("tests", []))
        b.add("cautions", f"规则越多，误报越多：{_ARL_PANEL.get(a0.get('panel'), ('位置', 'location'))[0]}图用规则 {ts} 时，在控时平均约每 {_f(a0['arl'], 1)} 个点误报一次（{how}；正态、参数已知、各点独立）。",
              f"More rules mean more false alarms: with rules {', '.join(str(t) for t in a0.get('tests', []))} on the {_ARL_PANEL.get(a0.get('panel'), ('位置', 'location'))[1]} chart, a false alarm occurs about every {_f(a0['arl'], 1)} points when in control ({how_en}; normal data, known parameters, independent points).")
        if len(a0.get("tests", [])) >= 6:
            b.add("cautions", "规则开得多适合第一阶段找问题；长期监控建议少用几条。",
                  "Many rules suit phase I studies; use fewer rules for routine monitoring.")
    elif rules == "nelson" and chart in _ATTR:
        b.add("cautions", "计数型图只做规则 1–4，Nelson 预设在这里等于规则 1–4。",
              "Attribute charts use only rules 1–4, so the Nelson preset means rules 1–4 here.")
    disp_ratio = est.get("dispersion")
    if disp_ratio is not None:
        if disp_ratio > 1.5:
            b.add("cautions", f"批与批之间的波动比二项/泊松分布预期的大（离散比 $\\sigma_z$ ≈ {_f(disp_ratio, 2)}），普通 P/U 图会误报很多，建议改用 Laney P′/U′ 图。",
                  f"Batch-to-batch variation exceeds what the binomial/Poisson model expects (dispersion $\\sigma_z$ ≈ {_f(disp_ratio, 2)}), so a plain P/U chart will raise many false alarms; consider a Laney P′/U′ chart.")
        elif disp_ratio < 0.67:
            b.add("cautions", f"波动比二项/泊松分布预期的小（离散比 $\\sigma_z$ ≈ {_f(disp_ratio, 2)}），控制限偏宽，可能漏报；也可改用 Laney 图。",
                  f"Variation is smaller than the binomial/Poisson model expects (dispersion $\\sigma_z$ ≈ {_f(disp_ratio, 2)}), so the limits are too wide; a Laney chart may fit better.")
    if est.get("sigma_z") is not None:
        b.add("findings", f"Laney 调整系数 $\\sigma_z$ = {_f(est['sigma_z'], 3)}：控制限按它放宽（>1）或收窄（<1）。$\\sigma_z$ 接近 1 时普通 P/U 图就够了。",
              f"Laney adjustment $\\sigma_z$ = {_f(est['sigma_z'], 3)}: the limits are widened (>1) or narrowed (<1) by this factor. If $\\sigma_z$ is close to 1, a plain P/U chart is enough.")
    if chart in ("p", "np", "laney_p") and est.get("center") is not None:
        nmin = (est.get("size_range") or [None])[0]
        if nmin and est["center"] * nmin < 5:
            b.add("cautions", f"n·p̄ 小于 5（约 {_f(est['center'] * nmin, 2)}），正态近似不太准，下限常被截为 0，对改善（不合格率下降）不敏感。",
                  f"n·p̄ is below 5 (about {_f(est['center'] * nmin, 2)}), so the normal approximation is rough and the lower limit is often 0, making improvements hard to detect.")
    if chart in ("c", "u", "laney_u") and est.get("center") is not None:
        nmin = (est.get("size_range") or [1])[0] or 1
        if est["center"] * nmin < 5:
            b.add("cautions", "平均缺陷数小于 5，泊松分布偏态明显，3σ 控制限的误报率与名义值差别较大；缺陷很少时可以改用 G 图或 T 图。",
                  "The average count is below 5, so the Poisson distribution is skewed and the 3σ limits' false-alarm rate differs from nominal; for rare defects consider a G or T chart.")
    if est.get("mean_known") or est.get("sigma_known") or est.get("p_known") or est.get("theta0_known"):
        b.add("cautions", "控制限用的是你给定的历史或标准参数（没有从这批数据估计），整张图都是第二阶段（监控）；请确认这些参数来自稳定时期。",
              "The limits use the historical or standard parameters you entered (not estimated from these data), so the whole chart is phase II monitoring; make sure the parameters come from a stable period.")
    # 下一步
    if anyf:
        b.add("next", "在生产记录里查异常点前后发生了什么（换班、换料、调机），把原因记下来；可以点图上的点加标注。",
              "Check production records around the flagged points (shift change, new material, adjustments) and note the causes; click a point to annotate it.")
        b.add("next", "找到原因后剔除这些点重新估计控制限（“剔除失控点后重算”），直到第一阶段数据受控，再用这组控制限做第二阶段监控。",
              "After removing points with known causes, re-estimate the limits ('exclude signals and recompute') until the phase I data are in control, then use those limits for phase II monitoring.")
    else:
        if chart in ("imr", "xbar_r", "xbar_s", "imr_r", "imr_s"):
            b.add("next", "过程受控后可以到“统计分析”页做过程能力分析，看是否满足规格。",
                  "Now that the process is in control, run a capability analysis on the Analysis page against the specs.")
        if chart in ("imr", "xbar_r", "xbar_s", "zmr"):
            b.add("next", "Shewhart 图对小于 1.5σ 的偏移反应慢；如果关心小偏移，可以在本页改画 EWMA 或 CUSUM 图，或在“模拟与 ARL”页比较它们的检测速度。",
                  "Shewhart charts react slowly to shifts below about 1.5σ; to catch small shifts, draw an EWMA or CUSUM chart on this page, or compare them on the Simulation page.")
    return b.out()


_ARL_PANEL = {"I": ("单值", "individuals"), "Xbar": ("均值", "mean"), "Z": ("标准化值", "standardized")}


def _phase1_signals(panels, m, excluded) -> bool:
    for p in panels:
        for f in p["flagged"]:
            if (not m or f["i"] < m) and (f["i"] + 1) not in excluded:
                return True
    return False


def _cc_extra(b: "_B", r: Dict[str, Any], panels: List[Dict[str, Any]], est: Dict[str, Any]) -> None:
    """各种新图特有的解读。"""
    chart = r.get("chart")
    if chart == "ewma":
        b.add("findings", f"EWMA 参数 λ = {_f(est.get('lam'), 3)}、L = {_f(est.get('L'), 3)}：在控 ARL₀ ≈ {_f(est.get('arl0'), 1)}（{est.get('arl0_method')}）。λ 越小越能发现小偏移，但对大偏移反应变慢。",
              f"EWMA with λ = {_f(est.get('lam'), 3)}, L = {_f(est.get('L'), 3)}: in-control ARL₀ ≈ {_f(est.get('arl0'), 1)} (Brook & Evans Markov chain, steady-state limits). Smaller λ catches smaller shifts but reacts more slowly to large ones.")
        b.add("cautions", "EWMA 的相邻点高度相关，只用“超出控制限”判异，不套用连串类规则。",
              "Successive EWMA values are strongly correlated, so only 'beyond the limits' is used, not run rules.")
    if chart == "cusum":
        b.add("findings", f"CUSUM 参数 k = {_f(est.get('k'), 3)}、h = {_f(est.get('h'), 3)}（$\\sigma_{{\\bar{{x}}}}$ 单位）{'，FIR 起点 ' + _f(est.get('fir'), 2) + 'h' if est.get('fir') else ''}：在控 ARL₀ ≈ {_f(est.get('arl0'), 1)}（Siegmund 近似）。k 约取要检测偏移量的一半。",
              f"CUSUM with k = {_f(est.get('k'), 3)}, h = {_f(est.get('h'), 3)} ($\\sigma_{{\\bar{{x}}}}$ units){', FIR head start ' + _f(est.get('fir'), 2) + 'h' if est.get('fir') else ''}: in-control ARL₀ ≈ {_f(est.get('arl0'), 1)} (Siegmund approximation). Choose k about half the shift to detect.")
        sh = [s for p in panels for s in p.get("shifts", [])]
        if sh:
            s0 = sh[0]
            dz = "上升" if s0["side"] == "up" else "下降"
            b.add("findings", f"第一次报警在第 {s0['label']} 点（均值{dz}），累积和从第 {s0['start']} 点开始增长，可能就是偏移开始的位置；偏移后的均值估计约 {_f(s0['mean_est'], 4)}（Montgomery 式 9.6）。",
                  f"The first alarm is at point {s0['label']} (mean {'increase' if s0['side'] == 'up' else 'decrease'}); the sum started rising at point {s0['start']}, the likely start of the shift; the shifted mean is estimated at {_f(s0['mean_est'], 4)} (Montgomery eq. 9.6).")
    if chart == "ma":
        b.add("cautions", "移动平均图的相邻点相关，只用“超出控制限”判异。", "Successive moving averages are correlated, so only 'beyond the limits' is used.")
    if chart in ("imr_r", "imr_s") and est.get("sigma_within") is not None:
        b.add("findings", f"组内 σ = {_f(est['sigma_within'], 4)}，组间 σ ≈ {_f(est.get('sigma_between'), 4)}，组间/组内合成 σ = {_f(est.get('sigma_bw_total'), 4)}。组间波动明显时，普通 X̄ 图的控制限过窄、会误报很多，这时 I-MR-R/S 图更合适。",
              f"Within σ = {_f(est['sigma_within'], 4)}, between σ ≈ {_f(est.get('sigma_between'), 4)}, between/within σ = {_f(est.get('sigma_bw_total'), 4)}. When the between-subgroup variation is large, an ordinary X̄ chart's limits are too narrow; the I-MR-R/S chart is the better choice.")
    if chart in ("t2", "gv"):
        for p in panels:
            for c in (p.get("contributions") or [])[:3]:
                top = "、".join(f"{t['var']}（{_f(100 * (t.get('share') or 0), 0)}%）" for t in c["top"])
                top_en = ", ".join(f"{t['var']} ({_f(100 * (t.get('share') or 0), 0)}%)" for t in c["top"])
                b.add("findings", f"第 {c['label']} 个子组的 T² 主要来自：{top}。", f"T² of subgroup {c['label']} comes mainly from: {top_en}.")
        b.add("cautions", "多元子组图假设各变量联合正态、子组之间独立；变量太多而子组太少时 T² 的控制限误差很大。",
              "Multivariate subgroup charts assume joint normality and independent subgroups; with many variables and few subgroups the T² limits are imprecise.")
    if chart in _RARE:
        hi = sum(1 for p in panels for f in p["flagged"] if f["value"] is not None and f["value"] > (p["ucl"][f["i"]] or 0))
        lo = sum(1 for p in panels for f in p["flagged"] if 1 in f["tests"]) - hi
        if hi:
            b.add("findings", f"{hi} 个点高于上限：两次事件之间隔得特别久，是好的变化（事件变少），值得找出原因并保持。",
                  f"{hi} point(s) above the UCL: unusually long gaps between events, a favourable change worth understanding and keeping.")
        if lo > 0:
            b.add("findings", f"{lo} 个点低于下限：事件来得特别密，过程可能变差。", f"{lo} point(s) below the LCL: events came unusually close together; the process may have deteriorated.")
        b.add("cautions", "G 图、T 图适合很少发生的事件（如不良、事故、停机）；控制限是按几何 / Weibull 等分布算的概率限，不对称，中心线是中位数。",
              "G and T charts suit rare events (defects, incidents, stoppages); the limits are asymmetric probability limits from the geometric / Weibull distribution and the centre line is the median.")
    if chart in ("np_sign", "np_wilcoxon"):
        b.add("findings", f"非参数图不要求正态。控制限按精确分布取，名义误报率 {_f(est.get('alpha_target'), 4)}，离散分布下实际误报率 {_f(est.get('alpha_actual'), 4)}，即在控 ARL₀ ≈ {_f(est.get('arl0'), 1)}。",
              f"Nonparametric charts need no normality. The limits use the exact distribution: nominal false-alarm rate {_f(est.get('alpha_target'), 4)}, actual {_f(est.get('alpha_actual'), 4)} because the statistic is discrete, i.e. in-control ARL₀ ≈ {_f(est.get('arl0'), 1)}.")
        if not est.get("theta0_known"):
            b.add("cautions", f"目标中位数 θ₀ 用第一阶段数据的中位数 {_f(est.get('theta0'), 4)} 估计，这时误报率只是近似的分布无关；有标准值时请填写。",
                  f"The target median θ₀ was estimated from the phase I data ({_f(est.get('theta0'), 4)}), so the chart is only approximately distribution-free; enter a standard value if you have one.")


def _run_chart(r: Dict[str, Any]) -> Dict[str, Any]:
    b = _B()
    mr, ud = r.get("median_runs") or {}, r.get("updown_runs") or {}
    tests = [("p_clustering", mr, "聚集", "clustering", "数据成段聚在中位线一侧，可能有均值偏移或批次效应", "points bunch on one side of the median: a shift or batch effect"),
             ("p_mixtures", mr, "混合", "mixtures", "数据在中位线两侧来回跳，可能来自两个来源", "points flip across the median too often: data may come from two sources"),
             ("p_trends", ud, "趋势", "trends", "上下游程太少，存在持续上升或下降的趋势", "too few up/down runs: a sustained trend"),
             ("p_oscillation", ud, "振荡", "oscillation", "上下游程太多，数据快速振荡", "too many up/down runs: rapid oscillation")]
    sig = [(zh, en, mz, me, d[k]) for k, d, zh, en, mz, me in tests if d.get(k) is not None and d[k] < ALPHA_DEFAULT]
    if sig:
        b.headline("数据不像随机波动：" + "、".join(s[0] for s in sig) + "检验显著。",
                   "The data do not look random: significant " + ", ".join(s[1] for s in sig) + ".", "warn")
    else:
        b.headline("没有发现非随机模式（聚集、混合、趋势、振荡都不显著）。",
                   "No non-random pattern (clustering, mixtures, trends and oscillation are all non-significant).", "good")
    for k, d, zh, en, mz, me in tests:
        p = d.get(k)
        if p is not None:
            b.check(p >= ALPHA_DEFAULT, f"{zh}：{_pe(p)}", f"{en.capitalize()}: {_pe(p)}")
    if mr:
        b.add("findings", f"围绕中位数 {_f(r.get('median'), 4)} 的游程数 {mr['observed']}（随机时期望 {_f(mr['expected'], 1)}）。",
              f"Runs about the median ({_f(r.get('median'), 4)}): {mr['observed']} (expected {_f(mr['expected'], 1)} if random).")
    if ud:
        b.add("findings", f"上下游程数 {ud['observed']}（期望 {_f(ud['expected'], 1)}）。",
              f"Runs up or down: {ud['observed']} (expected {_f(ud['expected'], 1)}).")
    for zh, en, mz, me, p in sig:
        b.add("findings", mz + "。", me.capitalize() + ".")
    b.add("cautions", "运行图不需要控制限，也不要求正态，适合在画控制图之前先看数据有没有明显的模式；p 值用正态近似，点数少于 20 时只作参考。",
          "A run chart needs no control limits or normality and is a good first look before a control chart; p-values use a normal approximation, so treat them as rough below 20 points.")
    b.add("next", "没有模式时可以接着画 I-MR 图；有模式时先找原因。", "If there is no pattern, go on to an I-MR chart; otherwise look for the cause first.")
    return b.out()


def _pareto(r: Dict[str, Any]) -> Dict[str, Any]:
    b = _B()
    bars = r.get("bars") or []
    k = r.get("vital_few") or 0
    nc = r.get("n_categories") or len(bars)
    top = bars[:k]
    names_zh = "、".join(x["name"] if not x.get("other") else "其他" for x in top)
    names_en = ", ".join(x["name"] if not x.get("other") else "Other" for x in top)
    cum = top[-1]["cum_pct"] if top else 0
    even = k > max(3, nc * 0.5)
    if even:
        b.headline(f"各类占比接近，前 {k} 类才达到 {_f(cum, 1)}%，没有明显的“少数关键类”。",
                   f"The categories are fairly even: it takes the top {k} to reach {_f(cum, 1)}%, so there is no clear vital few.", "info")
    else:
            b.headline(f"前 {k} 类（{names_zh}）占全部的 {_f(cum, 1)}%，应优先处理。",
                   f"The top {k} categor{'y' if k == 1 else 'ies'} ({names_en}) account for {_f(cum, 1)}% of the total; tackle these first.",
                   "info")
    b.check(None, f"共 {nc} 类，合计 {_f(r.get('total'), 6)}", f"{nc} categories, total {_f(r.get('total'), 6)}")
    for x in bars[:5]:
        nm = x["name"] if not x.get("other") else "其他"
        nme = x["name"] if not x.get("other") else "Other"
        b.add("findings", f"{nm}：{_f(x['count'], 6)}（{_f(x['pct'], 1)}%，累计 {_f(x['cum_pct'], 1)}%）",
              f"{nme}: {_f(x['count'], 6)} ({_f(x['pct'], 1)}%, cumulative {_f(x['cum_pct'], 1)}%)")
    if even:
        b.add("cautions", "各类占比比较平均，没有明显的“少数关键类”；可以换一种分类方式（按工序、设备、原因）再看。",
              "The categories are fairly even, with no clear vital few; try another breakdown (by process step, machine or cause).")
    b.add("cautions", "帕累托图按频数排序；如果各类缺陷的损失差别很大，可以把“频数列”换成成本再画一次。",
          "Bars are ranked by frequency; if defect types differ greatly in cost, redraw with cost as the count column.")
    b.add("next", "针对前几类做原因分析（鱼骨图、5 个为什么），改进后再画一次比较。",
          "Analyse causes for the top categories (fishbone, 5 whys), then redraw after improvement to compare.")
    return b.out()


# ---------------------------------------------------------------- 多图对比
def compare(r: Dict[str, Any]) -> Dict[str, Any]:
    if r.get("mode") == "labeled":
        return _compare_labeled(r)
    b = _B()
    res = r.get("results") or []
    if not res:
        b.headline("没有结果。", "No results.", "info")
        return b.out()
    target, W = r.get("target_arl0"), r.get("window")
    ced = r.get("metric") == "ced"
    mz, me = ("CED", "CED") if ced else ("ARL₁", "ARL₁")
    bad = [x["name"] for x in res if x.get("status") == "off_target"]
    for f in r.get("failed") or []:
        b.add("cautions", f"{f.get('display') or f['name']} 没有结果：{f['error']}",
              f"{f.get('display') or f['name']} has no result: {(f.get('info') or {}).get('message_en') or f['error']}")
    for x in res:
        st = x.get("status")
        b.check(st == "ok" if st != "imprecise" else None,
                f"{x['name']}：ARL₀ = {_f(x.get('arl0'), 1)} ± {_f(x.get('arl0_mcse'), 1)}，为目标 {_f(target, 0)} 的 {_f(x.get('arl0_ratio'), 3)} 倍",
                f"{x['name']}: ARL₀ = {_f(x.get('arl0'), 1)} ± {_f(x.get('arl0_mcse'), 1)}, {_f(x.get('arl0_ratio'), 3)} × the target {_f(target, 0)}")
    best = r.get("best") or []
    names = [bb["best"] for bb in best if bb.get("best")]
    for j, bb in enumerate(best):
        if not bb.get("best"):
            continue
        i = next(k for k, x in enumerate(res) if x["name"] == bb["best"])
        o = res[i]["oc"][j]
        v = o.get("ced") if ced else o.get("arl")
        tie = bb.get("ties") or []
        dr = o.get("detect_rate")
        zh = f"δ = {_f(bb['delta'], 2)}：{bb['best']} 最快，{mz} = {_f(v, 3)}，{W} 个点内检出 {_pct(dr)}"
        en = f"δ = {_f(bb['delta'], 2)}: {bb['best']} is fastest, {me} = {_f(v, 3)}, detects {_pct(dr)} within {W} points"
        if tie:
            zh += "；" + "、".join(tie) + " 与它的差别在成对比较中不显著，可视为相当。"
            en += "; " + ", ".join(tie) + (" is" if len(tie) == 1 else " are") + " not significantly different in the paired comparison."
        else:
            zh += "，成对比较显著优于其他图。"
            en += ", significantly better than the others in the paired comparison."
        b.add("findings", zh, en)
    if names and len(set(names)) == 1:
        b.headline(f"{names[0]} 在所有偏移量下都最快；各图的 ARL₀ 已校准到同一目标 {_f(target, 0)}。",
                   f"{names[0]} is fastest at every shift size; all charts were calibrated to the same ARL₀ target {_f(target, 0)}.",
                   "good" if not bad else "warn")
    elif names:
        small, large = names[0], names[-1]
        b.headline(f"小偏移时 {small} 最快，大偏移时 {large} 最快，没有一张图处处最好。",
                   f"{small} is fastest for small shifts and {large} for large ones; no chart is best everywhere.",
                   "good" if not bad else "warn")
    fa = [x for x in res if x.get("p_false_in_window") is not None]
    if fa:
        worst = max(fa, key=lambda x: x["p_false_in_window"])
        b.add("findings", f"在控时前 {W} 个点内误报的概率约为 {_pct(worst['p_false_in_window'])}（{worst['name']} 最高），每点误报率约 1/ARL₀。",
              f"In control, the chance of a false alarm within the first {W} points is about {_pct(worst['p_false_in_window'])} (highest for {worst['name']}); the per-point false-alarm rate is about 1/ARL₀.")
    if ced:
        hi = [x["name"] for x in res if any((o.get("p_false_before_tau") or 0) > 0.2 for o in x["oc"])]
        b.add("findings", f"故障从第 τ = {r['tau']} 个点开始，延迟只统计故障前没有误报的运行。",
              f"The fault starts at τ = {r['tau']}; delays count only runs without a false alarm before it.")
        if hi:
            b.add("cautions", "这些图在故障发生前就有超过 20% 的运行误报，实际使用时要考虑：" + "、".join(hi),
                  "These charts false-alarm in over 20% of runs before the fault starts: " + ", ".join(hi))
    loc = r.get("localization")
    if loc:
        if loc.get("trivial"):
            b.add("cautions", "所有变量同时偏移，任何一个变量都算“定位正确”，定位准确率没有参考价值。把偏移方向设为“只移动第 1 个变量”可以评价定位。",
                  "All variables shift together, so any variable counts as correct and localization accuracy is not informative. Set the shift to the first variable only to evaluate localization.")
        else:
            for d in loc["by_delta"]:
                accs = [(c.get("accuracy"), res[i]["name"]) for i, c in enumerate(d["charts"]) if c.get("accuracy") is not None]
                if accs:
                    lo_, hi_ = min(accs), max(accs)
                    b.add("findings", f"δ = {_f(d['delta'], 2)}：报警后判断偏移变量（真实为 x{','.join(map(str, loc['true_vars']))}）的准确率 {_pct(lo_[0])}–{_pct(hi_[0])}，{hi_[1]} 最高。",
                          f"δ = {_f(d['delta'], 2)}: after the alarm, the shifted variable (truly x{','.join(map(str, loc['true_vars']))}) is identified correctly {_pct(lo_[0])}–{_pct(hi_[0])} of the time, best for {hi_[1]}.")
            b.check(None, f"定位方法：报警前各变量 EWMA（λ=0.2）的{'条件' if loc['method'] == 'conditional' else '边际'}标准化值取最大者，{loc['n_paths']} 条路径",
                    f"Localization: largest {'conditional' if loc['method'] == 'conditional' else 'marginal'} standardized EWMA (λ=0.2) before the alarm, {loc['n_paths']} paths")
            if loc["n_paths"] < 200:
                b.add("cautions", f"定位只用了 {loc['n_paths']} 条路径，准确率的误差约 ±{_pct(0.5 / (loc['n_paths'] ** 0.5) * 2)}。",
                      f"Localization used only {loc['n_paths']} paths; accuracy is uncertain by about ±{_pct(0.5 / (loc['n_paths'] ** 0.5) * 2)}.")
    if bad:
        b.level = "warn"
        b.add("cautions", "这些图的 ARL₀ 偏离目标，和其他图比较不公平：" + "、".join(bad),
              "These charts missed the ARL₀ target, so comparing them is unfair: " + ", ".join(bad))
    cens = [x["name"] for x in res if any((o.get("censored") or 0) > 0 for o in x["oc"])]
    if cens:
        b.add("cautions", "有运行到最大长度仍未报警，表中是受限均值：" + "、".join(cens),
              "Some runs reached the maximum length without an alarm; the table shows restricted means: " + ", ".join(cens))
    if any(x.get("status") == "imprecise" for x in res):
        b.add("next", "有图的 ARL₀ 验证精度不足（相对误差超过 3%）：把精度调到“标准”或“精细”再跑。",
              "Some ARL₀ checks are imprecise (relative error above 3%): rerun with the standard or fine precision.")
    n_oc = (r.get("sizes") or {}).get("n_oc", 0)
    if n_oc and n_oc < 2000:
        b.add("next", f"现在每个偏移只跑了 {n_oc} 次，正式写论文前把重复次数调大再跑一次。",
              f"Only {n_oc} runs per shift so far; increase the number of runs before reporting results.")
    b.add("next", "同一个种子可以完全复现这张表；在“模拟”页改过程、故障或控制图后回到这里重新对比。",
          "The same seed reproduces this table exactly; change the process, fault or charts on the Simulation page and compare again.")
    return b.out()


def _pct(v: Any) -> str:
    if v is None:
        return "—"
    return f"{100 * float(v):.1f}%"


def labeled_winner(top: Dict[str, Any], others: List[Dict[str, Any]]):
    """带标签数据的胜者判定：top 胜过某图，当且仅当
       故障段检出率的 95% 区间分开（top 下限 > 对方上限），或检出率区间重叠但平均延迟区间分开（top 上限 < 对方下限）
       且 top 的误报率区间不在对方之上（top 下限 ≤ 对方上限）。
    返回 (是否胜过全部, 区间重叠、无法区分的图)。没有区间的旧结果按点估计比较。"""
    close = []
    for x in others:
        st, sx = top.get("segment_rate_ci"), x.get("segment_rate_ci")
        dt, dx = top.get("mean_delay_ci"), x.get("mean_delay_ci")
        ft, fx = top.get("false_alarm_ci"), x.get("false_alarm_ci")
        if st is None or sx is None:
            continue
        if st[0] > sx[1]:
            continue
        fa_ok = ft is None or fx is None or ft[0] <= fx[1]
        if dt and dx and dt[1] < dx[0] and fa_ok:
            continue
        close.append(x)
    return (not close), close


def _compare_labeled(r: Dict[str, Any]) -> Dict[str, Any]:
    b = _B()
    res = r.get("results") or []
    if not res:
        b.headline("没有结果。", "No results.", "info")
        return b.out()
    b.check(None, f"用前 {r['phase1']} 行正常数据估计均值和{'协方差' if len(r['columns']) > 1 else '标准差'}，之后 {r['n_ic']} 个正常点、{r['n_oc']} 个故障点（{r['n_segments']} 段故障）用于评价",
            f"The first {r['phase1']} normal rows estimate the mean and {'covariance' if len(r['columns']) > 1 else 'SD'}; the remaining {r['n_ic']} normal points and {r['n_oc']} fault points ({r['n_segments']} fault segments) are used for evaluation")
    b.check(None, "控制限" + ("按目标 ARL₀ 用蒙特卡洛校准（假设标准化后近似独立正态）" if r["calibration"] == "simulated" else "取第一阶段统计量的 1 − 1/ARL₀ 分位数"),
            "Limits " + ("calibrated by Monte Carlo to the ARL₀ target (assuming roughly independent normal data after standardizing)" if r["calibration"] == "simulated" else "set at the 1 − 1/ARL₀ quantile of the phase I statistics"))

    def score(x):
        return ((x.get("segments_detected") or 0), -(x.get("mean_delay") or 1e9), -(x.get("false_alarm_rate") or 0))
    ranked = sorted(res, key=score, reverse=True)
    top = ranked[0]
    target = r.get("target_arl0") or 370
    nm = lambda x: x.get("display") or x["name"]
    ci_txt = lambda c, pct: (f"（95% 区间 {_pct(c[0])}–{_pct(c[1])}）" if pct else f"（95% 区间 {_f(c[0], 3)}–{_f(c[1], 3)}）") if c else ""
    ci_en = lambda c, pct: (f" (95% CI {_pct(c[0])}–{_pct(c[1])})" if pct else f" (95% CI {_f(c[0], 3)}–{_f(c[1], 3)})") if c else ""
    for x in res:
        far = x.get("false_alarm_rate")
        b.add("findings",
              f"{nm(x)}：检出 {x['segments_detected']}/{x['n_segments']} 段故障{ci_txt(x.get('segment_rate_ci'), True)}，平均延迟 {_f(x.get('mean_delay'), 3)} 点{ci_txt(x.get('mean_delay_ci'), False)}，故障点检出率 {_pct(x.get('detect_rate_points'))}，正常点误报率 {_pct(far)}（{x['false_alarms']} 次）{ci_txt(x.get('false_alarm_ci'), True)}。",
              f"{nm(x)}: detects {x['segments_detected']}/{x['n_segments']} fault segments{ci_en(x.get('segment_rate_ci'), True)}, mean delay {_f(x.get('mean_delay'), 3)} points{ci_en(x.get('mean_delay_ci'), False)}, {_pct(x.get('detect_rate_points'))} of fault points flagged, {_pct(far)} false alarms on normal points ({x['false_alarms']}){ci_en(x.get('false_alarm_ci'), True)}.")
    hi_fa = [nm(x) for x in res if (x.get("false_alarm_rate") or 0) > 3.0 / target and x["false_alarms"] >= 3]
    level = "good" if top["segments_detected"] == top["n_segments"] and not hi_fa else "warn"
    clear, close = labeled_winner(top, [x for x in res if x is not top])
    if len(res) == 1:
        b.headline(f"{nm(top)}：检出 {top['segments_detected']}/{top['n_segments']} 段故障，平均延迟 {_f(top.get('mean_delay'), 3)} 点。",
                   f"{nm(top)}: detects {top['segments_detected']}/{top['n_segments']} fault segments with a mean delay of {_f(top.get('mean_delay'), 3)} points.", level)
    elif clear:
        b.headline(f"{nm(top)} 综合最好，且 95% 区间与其他图分开：检出 {top['segments_detected']}/{top['n_segments']} 段故障，平均延迟 {_f(top.get('mean_delay'), 3)} 点。",
                   f"{nm(top)} does best overall and its 95% intervals separate from the other charts: detects {top['segments_detected']}/{top['n_segments']} fault segments with a mean delay of {_f(top.get('mean_delay'), 3)} points.", level)
    else:
        b.headline(f"差异不显著：{nm(top)} 排在第一，但与 {'、'.join(nm(x) for x in close)} 的检出率和延迟区间重叠，不能判定谁更好。",
                   f"No significant difference: {nm(top)} ranks first, but its detection-rate and delay intervals overlap with {', '.join(nm(x) for x in close)}, so no winner can be declared.", "warn")
    if r.get("ci_note"):
        b.add("cautions", r["ci_note"]["zh"], r["ci_note"]["en"])
    if hi_fa:
        b.add("cautions", "这些图在正常数据上的误报率明显高于 1/ARL₀，说明第一阶段数据不能很好代表正常状态，或数据有自相关、非正态：" + "、".join(hi_fa),
              "These charts false-alarm on normal data far more often than 1/ARL₀, so phase I may not represent normal operation well, or the data are autocorrelated or non-normal: " + ", ".join(hi_fa))
    if r.get("lag1") is not None and abs(r["lag1"]) >= 0.3:
        b.add("cautions", f"第一阶段数据的一阶自相关为 {_f(r['lag1'], 2)}，按独立数据校准的控制限会误报偏多；可以考虑残差图或改用经验校准。",
              f"Phase I data have lag-1 autocorrelation {_f(r['lag1'], 2)}; limits calibrated for independent data will false-alarm too often. Consider residual charts or empirical calibration.")
    if r["phase1"] < 100:
        b.add("cautions", f"第一阶段只有 {r['phase1']} 行，参数估计误差会让实际误报率偏离目标。",
              f"Phase I has only {r['phase1']} rows; estimation error will make the actual false-alarm rate differ from the target.")
    if r.get("has_ml"):
        b.add("cautions", "机器学习控制图是用模拟的标准正态数据训练的，不是用你的第一阶段数据训练的。",
              "Machine-learning charts were trained on simulated standard normal data, not on your phase I data.")
    if r.get("calibration") == "empirical" and r["phase1"] < 5 * target:
        b.add("cautions", f"经验校准用第一阶段统计量的分位数，第一阶段只有 {r['phase1']} 行，少于 5 × ARL₀，控制限不太稳定。",
              f"Empirical calibration uses a quantile of phase I statistics; phase I has only {r['phase1']} rows, under 5 × ARL₀, so the limits are unstable.")
    locs = [(x["name"], x["localization"]) for x in res if x.get("localization")]
    if locs:
        chk = [(n, l) for n, l in locs if l.get("accuracy") is not None]
        if chk:
            n_, l_ = max(chk, key=lambda t: t[1]["accuracy"])
            b.add("findings", f"故障定位：按故障变量列核对，{n_} 报警后判对的比例最高，为 {_pct(l_['accuracy'])}（{l_['checked']} 段）。",
                  f"Fault localization checked against the cause column: {n_} is right most often, {_pct(l_['accuracy'])} ({l_['checked']} segments).")
        else:
            b.add("next", "如果数据里有一列写明每段故障是哪个变量引起的，选为“故障变量列”就能评价定位准确率。",
                  "If the data have a column naming the variable behind each fault, choose it as the cause column to score localization.")
    if r.get("dropped"):
        b.add("cautions", f"有 {r['dropped']} 行因缺失值或标签为空被去掉。", f"{r['dropped']} rows with missing values or empty labels were dropped.")
    return b.out()


# ---------------------------------------------------------------- 预测模型
def forecast(r: Dict[str, Any]) -> Dict[str, Any]:
    """拟合好坏看 MAPE；残差白不白看 Ljung-Box；残差控制图有报警说明可能有特殊原因
    （基于模型的残差控制图：先用模型去掉自相关和趋势，再对残差判异）。"""
    b = _B()
    model = r.get("model")
    name = r.get("name") or {}
    nzh, nen = name.get("zh", model), name.get("en", model)
    m = r.get("metrics") or {}
    lb = r.get("ljung_box") or {}
    mape, lbp = m.get("mape"), lb.get("p")
    rc = r.get("residual_chart") or {}
    panel = (rc.get("panels") or [{}])[0] if rc else {}
    nflag = panel.get("n_flagged") or 0
    first = panel.get("first_flag")

    white = lbp is None or lbp >= ALPHA_DEFAULT
    good_fit = mape is not None and mape < 10
    if model == "gm11":
        g = r.get("gm11") or {}
        ok = (g.get("C") is not None and g["C"] < 0.5) and (g.get("P") or 0) >= 0.8
        b.headline(f"{nzh} 精度等级：{g.get('grade', '—')}（后验差比 C = {_f(g.get('C'))}，小误差概率 P = {_f(g.get('P'))}）",
                   f"{nen} accuracy: {g.get('grade_en', '—')} (posterior variance ratio C = {_f(g.get('C'))}, "
                   f"small-error probability P = {_f(g.get('P'))})", "good" if ok else "warn")
    elif white and nflag == 0:
        b.headline(f"{nzh} 拟合后残差像白噪声，也没有报警，模型基本可用",
                   f"After fitting {nen}, the residuals look like white noise with no alarms; the model is usable",
                   "good" if (good_fit or mape is None) else "info")
    elif not white:
        b.headline(f"{nzh} 的残差里还剩自相关（Ljung-Box {_pe(lbp)}），模型还没把规律提干净",
                   f"Residuals of {nen} still show autocorrelation (Ljung-Box {_pe(lbp)}); the model has not captured all structure",
                   "warn")
    else:
        b.headline(f"{nzh} 的残差像白噪声，但残差控制图有 {nflag} 个报警点，可能存在特殊原因",
                   f"Residuals of {nen} look like white noise, but the residual chart flags {nflag} point(s): possible special causes",
                   "warn")

    if mape is not None:
        lvl_zh = "很好" if mape < 5 else "较好" if mape < 10 else "一般" if mape < 20 else "较差"
        lvl_en = "very good" if mape < 5 else "good" if mape < 10 else "fair" if mape < 20 else "poor"
        b.add("findings", f"样本内平均绝对百分比误差 MAPE = {_f(mape, 2)}%（{lvl_zh}），RMSE = {_f(m.get('rmse'))}",
              f"In-sample MAPE = {_f(mape, 2)}% ({lvl_en}), RMSE = {_f(m.get('rmse'))}")
    elif m.get("rmse") is not None:
        b.add("findings", f"样本内 RMSE = {_f(m.get('rmse'))}，MAE = {_f(m.get('mae'))}（数据含 0，无法算 MAPE）",
              f"In-sample RMSE = {_f(m.get('rmse'))}, MAE = {_f(m.get('mae'))} (data contain zeros, so no MAPE)")

    if model == "regression":
        g = r.get("regression") or {}
        b.add("findings", f"R² = {_f(g.get('r2'))}，调整 R² = {_f(g.get('adj_r2'))}，整体 F 检验 {_pe(g.get('F_p'))}",
              f"R² = {_f(g.get('r2'))}, adjusted R² = {_f(g.get('adj_r2'))}, overall F test {_pe(g.get('F_p'))}")
        sig = [p["name"] for p in r.get("params", []) if p.get("p") is not None and p["p"] < ALPHA_DEFAULT and p["name"] != "截距"]
        sig_en = [p.get("name_en", p["name"]) for p in r.get("params", [])
                  if p.get("p") is not None and p["p"] < ALPHA_DEFAULT and p["name"] != "截距"]
        if sig:
            b.add("findings", "显著的项：" + "、".join(sig[:6]) + ("等" if len(sig) > 6 else ""),
                  "Significant terms: " + ", ".join(sig_en[:6]) + (" …" if len(sig_en) > 6 else ""))
        dw = g.get("durbin_watson")
        if dw is not None:
            ok = 1.5 <= dw <= 2.5
            b.check(ok, f"Durbin-Watson = {_f(dw)}（1.5–2.5 之间大致说明残差无一阶自相关）",
                    f"Durbin-Watson = {_f(dw)} (1.5–2.5 roughly means no lag-1 residual autocorrelation)")
            if not ok:
                b.add("next", "残差有自相关，回归的标准误和区间会偏乐观，可改用 ARIMA 或指数平滑",
                      "Residuals are autocorrelated, so regression standard errors and intervals are optimistic; try ARIMA or exponential smoothing")
    elif model == "arima":
        g = r.get("arima") or {}
        o = g.get("order") or [0, 0, 0]
        b.add("findings", f"模型 ARIMA({o[0]},{o[1]},{o[2]})，AIC = {_f(g.get('aic'), 2)}" + ("（自动选阶）" if g.get("auto") else ""),
              f"Model ARIMA({o[0]},{o[1]},{o[2]}), AIC = {_f(g.get('aic'), 2)}" + (" (order chosen automatically)" if g.get("auto") else ""))
        if o[1] >= 1:
            b.add("findings", f"做了 {o[1]} 阶差分，说明原序列有趋势或随机游走成分，单纯用 Shewhart 图监控会频繁误报",
                  f"{o[1]} order(s) of differencing were needed, so the raw series trends or wanders; a plain Shewhart chart on it would raise frequent false alarms")
    elif model == "holt_winters":
        g = r.get("holt_winters") or {}
        b.add("findings", f"模型：{g.get('kind', '—')}，AIC = {_f(g.get('aic'), 2)}",
              f"Model: {g.get('kind_en', '—')}, AIC = {_f(g.get('aic'), 2)}")
        alpha = next((p["estimate"] for p in r.get("params", []) if p["name"].startswith("α")), None)
        if alpha is not None and alpha > 0.9:
            b.add("cautions", f"α = {_f(alpha)} 接近 1，预测几乎只看最后一个点，序列可能接近随机游走",
                  f"α = {_f(alpha)} is close to 1, so forecasts follow the last point; the series may be near a random walk")
    elif model == "gm11":
        g = r.get("gm11") or {}
        a = g.get("a")
        b.add("findings", f"发展系数 a = {_f(a, 4)}，平均相对误差 {_f(g.get('mean_rel_error'), 2)}%",
              f"Development coefficient a = {_f(a, 4)}, mean relative error {_f(g.get('mean_rel_error'), 2)}%")
        if a is not None:
            ok = abs(a) <= 0.3
            b.check(ok, "|a| ≤ 0.3，适合做中长期预测" if ok else "|a| > 0.3，只宜做短期预测",
                    "|a| ≤ 0.3: suitable for medium- to long-term forecasts" if ok else "|a| > 0.3: use for short-term forecasts only")
        ro = g.get("ratio_ok")
        if ro is not None:
            b.check(ro >= 1, f"级比检验：{_f(ro * 100, 0)}% 的级比落在可容区间内",
                    f"Level-ratio check: {_f(ro * 100, 0)}% of ratios fall inside the admissible range")
        b.add("cautions", "GM(1,1) 适合样本少、近似指数增长的正值数据；样本多时更推荐 ARIMA 或指数平滑",
              "GM(1,1) suits short, positive, roughly exponential series; with more data, ARIMA or exponential smoothing is preferable")

    if lbp is not None:
        b.check(white, f"残差 Ljung-Box 检验（{lb.get('lags')} 阶）{_pe(lbp)}" + ("，没有发现剩余自相关" if white else "，残差仍有自相关"),
                f"Residual Ljung-Box test ({lb.get('lags')} lags) {_pe(lbp)}" + (": no remaining autocorrelation" if white else ": residuals still autocorrelated"))
        if not white:
            b.add("next", "可提高 ARIMA 阶数、加季节项，或换一种模型再比较",
                  "Try higher ARIMA orders, add a seasonal term, or compare another model")
    if rc:
        b.check(nflag == 0, "残差控制图没有报警" if nflag == 0 else f"残差控制图有 {nflag} 个报警点，第一个在第 {first} 点",
                "No alarms on the residual chart" if nflag == 0 else f"{nflag} alarm(s) on the residual chart, first at point {first}")
        if nflag:
            b.add("next", "去现场核对报警点对应的时间，看是否有换料、换班、设备调整等特殊原因",
                  "Check what happened at the flagged times (material change, shift change, equipment adjustment, …)")

    fc = r.get("forecast") or {}
    mean, lo, hi = fc.get("mean") or [], fc.get("lo"), fc.get("hi")
    if mean:
        if lo and hi and lo[-1] is not None and hi[-1] is not None:
            b.add("findings", f"向后预测 {len(mean)} 期，最后一期预测 {_f(mean[-1])}，{_f(fc.get('level', 0) * 100, 1)}% 预测区间 [{_f(lo[-1])}, {_f(hi[-1])}]",
                  f"Forecast {len(mean)} periods ahead; last forecast {_f(mean[-1])}, {_f(fc.get('level', 0) * 100, 1)}% prediction interval [{_f(lo[-1])}, {_f(hi[-1])}]")
            b.add("cautions", "预测区间随步数变宽，越远的预测越不确定",
                  "Prediction intervals widen with the horizon; distant forecasts are less certain")
        else:
            b.add("findings", f"向后预测 {len(mean)} 期，最后一期预测 {_f(mean[-1])}",
                  f"Forecast {len(mean)} periods ahead; last forecast {_f(mean[-1])}")
    for nt in r.get("notes") or []:
        if isinstance(nt, dict):
            b.add("cautions", nt.get("zh", ""), nt.get("en", ""))
    if r.get("n", 0) < 30 and model != "gm11":
        b.add("cautions", f"只有 {r.get('n')} 个数据点，参数估计不稳定，结论仅供参考",
              f"Only {r.get('n')} points, so estimates are unstable; treat conclusions as indicative")
    return b.out()


# ---------------------------------------------------------------- 控制图优化设计
def optimize(r: Dict[str, Any]) -> Dict[str, Any]:
    b = _B()
    runs = [x for x in r.get("runs") or [] if x.get("x")]
    best = r.get("best")
    econ = r.get("problem") == "economic"
    unit_zh, unit_en = ("每小时期望费用", "expected cost per hour") if econ else ("ARL1", "ARL1")
    if not best:
        b.headline("没有找到满足约束的设计，请放宽约束或扩大参数范围",
                   "No design met the constraints; relax them or widen the parameter ranges", "bad")
        return b.out()
    bx = best["x"]
    xs = "，".join(f"{k} = {_f(v, 4)}" for k, v in bx.items())
    xs_en = ", ".join(f"{k} = {_f(v, 4)}" for k, v in bx.items())
    mz, me = best["name"]["zh"], best["name"]["en"]
    eq = r.get("equivalence") or {}
    tied = [x for x in runs if x["method"] in (eq.get("tied") or [])]
    if len(tied) >= 2:
        tz = "、".join(x["name"]["zh"] for x in tied)
        te = ", ".join(x["name"]["en"] for x in tied)
        b.headline(f"最优设计：{xs}，{unit_zh} = {_f(best['objective'], 4)}（{len(tied)} 种方法得到等价设计：{tz}）",
                   f"Best design: {xs_en}, {unit_en} = {_f(best['objective'], 4)} ({len(tied)} methods reached equivalent designs: {te})",
                   "good")
    else:
        b.headline(f"最优设计：{xs}，{unit_zh} = {_f(best['objective'], 4)}（{mz}找到）",
                   f"Best design: {xs_en}, {unit_en} = {_f(best['objective'], 4)} (found by {me})", "good")

    vals = [x["objective"] for x in runs if x.get("feasible")]
    if len(vals) >= 2:
        spread = (max(vals) - min(vals)) / min(vals) * 100 if min(vals) else 0
        b.add("findings", f"{len(vals)} 种方法都找到了可行解，最好与最差相差 {_f(spread, 2)}%",
              f"{len(vals)} methods found feasible designs; best and worst differ by {_f(spread, 2)}%")
        tol = eq.get("tol_numeric")
        if tol is not None:
            b.add("findings", f"相差在数值误差（{_f(100 * tol, 2)}%）以内的设计视为等价，不区分哪个算法“更优”："
                              f"表中的值都是按显示的（取整后的）参数重新计算的"
                              + ("，ARL 用细网格马尔可夫链（误差估计见表）" if r.get("markov_states") or r.get("chart") in ("ewma", "cusum") else "")
                              + "。",
                  f"Designs within the numerical error ({_f(100 * tol, 2)}%) are treated as equivalent; no algorithm is called "
                  "'better' on that basis. Table values are recomputed from the displayed (rounded) parameters"
                  + (", with ARLs from a fine Markov chain (error estimates in the table)" if r.get("markov_states") or r.get("chart") in ("ewma", "cusum") else "")
                  + ".")
        if spread < 1:
            b.add("findings", "各方法结果几乎一致，说明这个问题的最优点比较明确，用哪种算法差别不大",
                  "The methods agree closely, so the optimum is well defined and the choice of algorithm matters little")
        grid = next((x for x in runs if x["method"] == "grid" and x.get("feasible")), None)
        if grid and grid is not best and best["objective"] < grid["objective"] and not grid.get("equivalent"):
            gain = (grid["objective"] - best["objective"]) / grid["objective"] * 100
            who_z = "其他方法" if len(tied) >= 2 else mz
            who_e = "the other methods" if len(tied) >= 2 else me
            b.add("findings", f"相同评价次数下，{who_z}比网格搜索好 {_f(gain, 2)}%",
                  f"With the same number of evaluations, {who_e} beat{'s' if len(tied) < 2 else ''} grid search by {_f(gain, 2)}%")
    bad = [x for x in r.get("runs") or [] if not x.get("feasible")]
    for x in bad:
        b.add("cautions", f"{x['name']['zh']}在预算内没有找到满足约束的解，可增加评价次数",
              f"{x['name']['en']} found no feasible design within the budget; try more evaluations")
    # 高斯过程代理模型（贝叶斯优化、GP 辅助 GA / PSO）：评价次数和代理模型拟合得好不好
    for x in r.get("runs") or []:
        sur = x.get("surrogate") or {}
        loo = sur.get("loo") or {}
        if not loo:
            continue
        r2 = loo.get("r2_log")
        if x["method"] == "bo" and x.get("feasible"):
            b.add("findings", f"{x['name']['zh']}只评价了 {x.get('evals')} 次（高斯过程代理模型，适合每次评价很贵的问题）",
                  f"{x['name']['en']} used only {x.get('evals')} evaluations (Gaussian-process surrogate, meant for expensive evaluations)")
        if r2 is not None and r2 < 0.5:
            b.add("cautions", f"{x['name']['zh']}的代理模型留一法 R² 只有 {_f(r2, 2)}，对目标函数拟合得不好，它给出的剖面图仅供参考",
                  f"The surrogate of {x['name']['en']} has a leave-one-out R² of only {_f(r2, 2)}; its slices are only indicative")

    ref = r.get("reference")
    if econ:
        d = r.get("detail") or {}
        b.check(True, f"最优设计 ARL0 = {_f(d.get('arl0'), 1)}，ARL1 = {_f(d.get('arl1'), 2)}，每个生产周期平均误报 {_f(d.get('false_alarms_per_cycle'), 3)} 次",
                f"Optimal design: ARL0 = {_f(d.get('arl0'), 1)}, ARL1 = {_f(d.get('arl1'), 2)}, {_f(d.get('false_alarms_per_cycle'), 3)} false alarms per cycle on average")
        cons = r.get("constraints") or {}
        if cons.get("min_arl0") is not None:
            b.check(d.get("arl0", 0) >= cons["min_arl0"] * (1 - 1e-9), f"统计约束 ARL0 ≥ {_f(cons['min_arl0'])}",
                    f"Statistical constraint ARL0 ≥ {_f(cons['min_arl0'])}")
        if cons.get("max_arl1") is not None:
            b.check(d.get("arl1", 1e9) <= cons["max_arl1"] * (1 + 1e-9), f"统计约束 ARL1 ≤ {_f(cons['max_arl1'])}",
                    f"Statistical constraint ARL1 ≤ {_f(cons['max_arl1'])}")
        parts = [("quality", "质量损失", "quality loss"), ("sampling", "抽样检测", "sampling"),
                 ("repair", "查找修复", "search and repair"), ("false_alarm", "误报", "false alarms")]
        tot = d.get("cost") or 0
        if tot:
            big = max(parts, key=lambda p_: d.get(p_[0]) or 0)
            b.add("findings", f"费用中占比最大的是{big[1]}（{_f((d.get(big[0]) or 0) / tot * 100, 1)}%）",
                  f"The largest cost component is {big[2]} ({_f((d.get(big[0]) or 0) / tot * 100, 1)}%)")
        if ref and ref.get("cost"):
            save = (ref["cost"] - best["objective"]) / ref["cost"] * 100
            rx = "、".join(f"{k} = {_f(v, 4)}" for k, v in ref["x"].items())
            rx_en = ", ".join(f"{k} = {_f(v, 4)}" for k, v in ref["x"].items())
            b.add("findings", f"与常用设计 {rx}（h 以小时计，每小时 {_f(ref['cost'], 4)}，ARL0 = {_f(ref.get('arl0'), 1)}）相比，每小时费用降低 {_f(save, 2)}%",
                  f"Compared with the common design {rx_en} (h in hours; {_f(ref['cost'], 4)} per hour, ARL0 = {_f(ref.get('arl0'), 1)}), the hourly cost falls by {_f(save, 2)}%")
        if r.get("chart") in ("ewma", "cusum"):
            cz = r.get("chart_name") or {}
            b.add("findings", f"{cz.get('zh', '')}的经济设计同样用 Lorenzen–Vance 模型，ARL 由马尔可夫链计算，子组均值的偏移按 δ√n 计；"
                              "与 X̄ 图的经济设计比较费用，可以看记忆型控制图在这组费用参数下是否值得。",
                  f"The {cz.get('en', '')} economic design uses the same Lorenzen–Vance model with Markov-chain ARLs and a subgroup-mean "
                  "shift of δ√n; compare its cost with the X̄ economic design to see whether a memory chart pays off for these costs.")
        if (d.get("arl0") or 1e9) < 200 and not (r.get("constraints") or {}).get("min_arl0"):
            b.add("cautions", "纯经济设计的 ARL0 偏低，误报会比较频繁；可以加 ARL0 下限做经济统计设计",
                  "The purely economic design has a low ARL0 and will raise frequent false alarms; add an ARL0 lower bound (economic-statistical design)")
        b.add("cautions", "费用参数对结果影响很大，请用本厂实际数据；可以改几个参数看最优设计是否稳定",
              "Results depend heavily on the cost inputs; use your plant's figures and vary a few to check that the optimum is stable")
    else:
        tgt = r.get("arl0_target")
        b.check(best.get("arl0", 0) >= tgt * (1 - 1e-9), f"ARL0 = {_f(best.get('arl0'), 1)}，满足 ≥ {_f(tgt)} 的约束",
                f"ARL0 = {_f(best.get('arl0'), 1)}, meeting the constraint ≥ {_f(tgt)}")
        if r.get("delta_hi"):
            b.add("findings", f"目标是偏移 {_f(r['delta'])}σ 到 {_f(r['delta_hi'])}σ 之间 8 个点的平均 ARL1，兼顾大小偏移",
                  f"The objective is the mean ARL1 over 8 shifts from {_f(r['delta'])}σ to {_f(r['delta_hi'])}σ, balancing small and large shifts")
        if ref:
            imp = (ref["arl1"] - best["arl1"]) / ref["arl1"] * 100
            rx = "，".join(f"{k} = {_f(v, 4)}" for k, v in ref["x"].items())
            rx_en = ", ".join(f"{k} = {_f(v, 4)}" for k, v in ref["x"].items())
            if imp > 0:
                b.add("findings", f"与同一 ARL0 下的常用设计（{rx}，ARL1 = {_f(ref['arl1'], 3)}）相比，ARL1 缩短 {_f(imp, 2)}%",
                      f"Against the conventional design at the same ARL0 ({rx_en}, ARL1 = {_f(ref['arl1'], 3)}), ARL1 is {_f(imp, 2)}% shorter")
            else:
                b.add("findings", f"同一 ARL0 下的常用设计（{rx}，ARL1 = {_f(ref['arl1'], 3)}）在这里已经是最优或非常接近最优，优化结果与它相差 {_f(-imp, 2)}%",
                      f"The conventional design at the same ARL0 ({rx_en}, ARL1 = {_f(ref['arl1'], 3)}) is already optimal or nearly so here; the optimized design differs by {_f(-imp, 2)}%")
            if 0 < imp < 3:
                b.add("findings", "改进不大：常用参数在这个偏移下已经接近最优",
                      "The gain is small: the conventional parameters are already near optimal for this shift")
        if r.get("chart") == "cusum" and not r.get("delta_hi"):
            k = best["x"].get("k")
            if k is not None:
                b.add("findings", f"最优 k = {_f(k, 3)}，理论上针对 δ 的最优 k 约为 δ/2 = {_f(r['delta'] / 2, 3)}，可以用来核对",
                      f"Optimal k = {_f(k, 3)}; theory puts the best k near δ/2 = {_f(r['delta'] / 2, 3)}, a useful check")
        if any(x.get("polished") for x in runs):
            b.add("cautions", "各方法找到的解都做了约束修复：保持第一个参数不变，把第二个参数校准到 ARL0 恰好等于目标；原始结果在表里可以看到",
                  "Each method's design was repaired: the first parameter was kept and the second calibrated so ARL0 equals the target; raw results are in the table")
        ms = r.get("markov_states")
        ms = ms.get("report") if isinstance(ms, dict) else ms
        b.add("cautions", "ARL 用马尔可夫链近似：搜索时用粗网格，表中的值按显示的参数用细网格"
                          + (f"（{ms} 个状态）" if ms else "") + "重算，并给出离散化误差估计；可勾选“蒙特卡洛核对”再用模拟（带标准误）确认",
              "ARLs use a Markov chain approximation: a coarse grid during the search, then the table values are recomputed from the "
              "displayed parameters on a fine grid" + (f" ({ms} states)" if ms else "") + " with a discretisation-error estimate; "
              "tick the Monte Carlo check to confirm by simulation (with standard errors)")
        for v in r.get("verify") or []:
            if v.get("arl_mc") and v.get("arl_markov"):
                diff = abs(v["arl_mc"] - v["arl_markov"]) / v["arl_markov"] * 100
                ok = abs(v["arl_mc"] - v["arl_markov"]) <= 3 * (v.get("se") or 0) + 0.01 * v["arl_markov"]
                b.check(ok, f"δ = {_f(v['delta'])} 时蒙特卡洛 ARL = {_f(v['arl_mc'], 2)}（标准误 {_f(v['se'], 2)}），马尔可夫链 {_f(v['arl_markov'], 2)}，相差 {_f(diff, 1)}%",
                        f"At δ = {_f(v['delta'])}: Monte Carlo ARL = {_f(v['arl_mc'], 2)} (SE {_f(v['se'], 2)}), Markov chain {_f(v['arl_markov'], 2)}, {_f(diff, 1)}% apart")
    b.add("next", "可以换几个随机种子重跑，看各算法是否稳定地找到同一个解",
          "Rerun with a few seeds to see whether each algorithm finds the same design reliably")
    if not econ:
        b.add("next", "把最优参数填到“模拟与 ARL”页做完整的蒙特卡洛比较，或在“多图对比”页与其他控制图比",
              "Enter the optimal parameters on the Simulation & ARL page for a full Monte Carlo study, or compare charts on the Multi-chart page")
    return b.out()


# ====================================================================== 第 7 批：多元控制图、量具 R&R、方差分析
def multivariate(r: Dict[str, Any]) -> Dict[str, Any]:
    b = _B()
    names = r.get("names") or []
    p, m = r.get("p"), r.get("m")
    ph2 = r.get("phase") == "phase2" or r.get("ref_rows") is not None
    pca = r.get("method") == "pca"
    if pca:
        nf = len({f["i"] for f in r.get("flagged") or []})
        tag_zh, tag_en = f"PCA（{r['k']} 个主成分）", f"PCA ({r['k']} components)"
    else:
        nf = r.get("n_flagged", 0)
        tag_zh, tag_en = "T² 图", "The T² chart"
    if ph2:
        new = r.get("n_flagged_new") if not pca else r.get("n_flag_new")
        n_new = r.get("n_new") or (r["n"] - r["ref_rows"])
        if new:
            first = r.get("first_new_label")
            first_zh = f"，第一次在 {first}" if first is not None else ""
            first_en = f", first at {first}" if first is not None else ""
            b.headline(f"{tag_zh}在 {n_new} 个新观测中报警 {new} 次{first_zh}", f"{tag_en} flags {new} of {n_new} new observations{first_en}", "warn")
        else:
            b.headline(f"{tag_zh}在 {n_new} 个新观测中没有报警，过程与参考数据一致", f"{tag_en} flags none of the {n_new} new observations; the process matches the reference data", "good")
        ref_flag = r.get("n_flagged_ref") if not pca else r.get("n_flag_ref")
        exp = (r.get("alpha") or 0) * m
        b.check(ref_flag <= max(2, 3 * exp), f"参考数据 {m} 行中有 {ref_flag} 个点超限（按 α 预计约 {_f(exp, 1)} 个）",
                f"{ref_flag} of the {m} reference rows exceed the limit (about {_f(exp, 1)} expected from α)")
        if ref_flag and ref_flag > max(2, 3 * exp):
            b.add("cautions", "参考数据本身可能不全是受控状态，建议先用第一阶段检查并剔除异常点，再作为基准",
                  "The reference data may not be fully in control; check it in Phase I and remove special causes before using it as the baseline")
    else:
        exp = (r.get("alpha") or 0) * r["n"]
        if nf > max(2, 3 * exp):
            b.headline(f"第一阶段检查：{nf} 个点超出控制限（按 α 预计约 {_f(exp, 1)} 个），数据里可能有特殊原因",
                       f"Phase I check: {nf} points exceed the limit (about {_f(exp, 1)} expected from α); special causes are likely", "warn")
        else:
            b.headline(f"第一阶段检查：{nf} 个点超出控制限，与随机误报的预计数（约 {_f(exp, 1)} 个）相当，可视为受控",
                       f"Phase I check: {nf} points exceed the limit, in line with chance (about {_f(exp, 1)} expected); the data look in control", "good")
        if r.get("removed"):
            b.add("findings", f"迭代剔除了 {len(r['removed'])} 个报警点后重估均值和协方差（共 {len(r['rounds'])} 轮）",
                  f"{len(r['removed'])} flagged points were removed and the mean and covariance re-estimated ({len(r['rounds'])} rounds)")
    if not pca:
        b.add("findings", f"{p} 个变量，用 {m} 行估计均值和{'逐差' if r.get('cov') == 'successive' else '样本'}协方差；"
                          f"控制限 UCL = {_f(r['ucl_phase1'] if not ph2 else r['ucl_phase2'], 3)}（α = {r['alpha']}）",
              f"{p} variables; mean and {'successive-difference' if r.get('cov') == 'successive' else 'sample'} covariance from {m} rows; "
              f"UCL = {_f(r['ucl_phase1'] if not ph2 else r['ucl_phase2'], 3)} (α = {r['alpha']})")
        if nf:
            lead = r.get("lead_count") or []
            if lead and max(lead) > 0:
                j = max(range(len(lead)), key=lambda i: lead[i])
                b.add("findings", f"报警点中贡献最大的变量最常是「{names[j]}」（{lead[j]}/{nf} 次）；可在下方表格逐点查看前三位贡献变量",
                      f"Among flagged points, “{names[j]}” most often contributes most ({lead[j]}/{nf}); see the table below for the top three per point")
            b.add("cautions", "贡献值 = (x−均值)·[S⁻¹(x−均值)]，可以为负；某变量贡献大但单变量 t² 不大，说明问题在于变量之间的关系被破坏，而不是这个变量本身越界",
                  "Contribution = (x−mean)·[S⁻¹(x−mean)] and can be negative; a large contribution with a small univariate t² means the relationship between variables broke, not that this variable alone is out of range")
        corr = r.get("corr") or []
        strong = [(names[i], names[j], corr[i][j]) for i in range(len(corr)) for j in range(i + 1, len(corr)) if abs(corr[i][j] or 0) >= 0.9]
        if strong:
            a, c, v = strong[0]
            b.add("cautions", f"「{a}」与「{c}」高度相关（ρ = {_f(v, 2)}），协方差矩阵可能不稳，可考虑 PCA",
                  f"“{a}” and “{c}” are highly correlated (ρ = {_f(v, 2)}); the covariance matrix may be unstable, consider PCA")
        if m and p and m < max(20, 5 * p):
            b.add("cautions", f"估计参数只用了 {m} 行，对 {p} 个变量偏少（建议至少 {max(20, 5 * p)} 行），控制限和贡献都不太稳",
                  f"Only {m} rows for {p} variables (at least {max(20, 5 * p)} recommended); limits and contributions are unstable")
        if r.get("cov") == "successive":
            b.add("cautions", "逐差协方差下的控制限沿用了普通公式，是近似值", "With the successive-difference covariance the limit uses the usual formula and is approximate")
    else:
        b.add("findings", f"保留 {r['k']} 个主成分，解释 {_f(100 * r['cumulative'][r['k'] - 1], 1)}% 的方差；T² 报警 {r['n_flag_t2']} 次，SPE 报警 {r['n_flag_spe']} 次",
              f"{r['k']} components kept, explaining {_f(100 * r['cumulative'][r['k'] - 1], 1)}% of variance; T² flags {r['n_flag_t2']}, SPE flags {r['n_flag_spe']}")
        b.add("findings", "T² 报警说明观测在主成分方向上偏离（变量一起变大或变小）；SPE 报警说明变量之间的相关结构被破坏",
              "A T² alarm means a move along the main directions (variables shifting together); an SPE alarm means the correlation structure broke")
        b.add("cautions", "SPE 控制限用 Jackson–Mudholkar 近似；主成分个数会影响两张图的分工，可以换个数比较",
              "The SPE limit uses the Jackson–Mudholkar approximation; the number of components changes how the two charts share the work, so try other values")
    if r.get("missing_rows"):
        b.add("cautions", f"{r['missing_rows']} 行有缺失值，未参与计算", f"{r['missing_rows']} rows have missing values and were skipped")
    b.add("cautions", "T² 假定各行相互独立且近似多元正态；有自相关时误报会增多", "T² assumes independent rows and approximate multivariate normality; autocorrelation inflates false alarms")
    if not ph2:
        b.add("next", "确认参考数据受控后，改用第二阶段，用前若干行做基准监控新数据",
              "Once the reference data are in control, switch to Phase II and monitor new data against the first rows")
    if not pca:
        b.add("next", "想更快发现小的持续偏移，可在“模拟与 ARL”页比较 MEWMA、MCUSUM 与 T²",
              "To catch small sustained shifts faster, compare MEWMA, MCUSUM and T² on the Simulation & ARL page")
    return b.out()


def gauge(r: Dict[str, Any]) -> Dict[str, Any]:
    b = _B()
    sv, ct, tol, ndc = r.get("pct_study_grr"), r.get("pct_contrib_grr"), r.get("pct_tol_grr"), r.get("ndc")
    key = tol if tol is not None else sv
    basis_zh = "%公差" if tol is not None else "%研究变异"
    basis_en = "%tolerance" if tol is not None else "%study variation"
    if key is None:
        b.headline("无法计算量具变异占比", "Gauge share of variation could not be computed", "warn")
        return b.out()
    if key < 10:
        b.headline(f"测量系统可以接受：量具 R&R 占 {_f(key, 1)}%（{basis_zh}，< 10%）",
                   f"Measurement system acceptable: gauge R&R is {_f(key, 1)}% ({basis_en}, < 10%)", "good")
    elif key <= 30:
        b.headline(f"测量系统勉强可用：量具 R&R 占 {_f(key, 1)}%（{basis_zh}，10%–30%），视用途和改进成本决定",
                   f"Measurement system marginal: gauge R&R is {_f(key, 1)}% ({basis_en}, 10%–30%); acceptability depends on use and cost", "warn")
    else:
        b.headline(f"测量系统不可接受：量具 R&R 占 {_f(key, 1)}%（{basis_zh}，> 30%）",
                   f"Measurement system unacceptable: gauge R&R is {_f(key, 1)}% ({basis_en}, > 30%)", "bad")
    b.add("findings", f"{r['n_parts']} 个零件 × {r['n_operators']} 名操作员 × {r['replicates']} 次重复，共 {r['n']} 个测量值",
          f"{r['n_parts']} parts × {r['n_operators']} operators × {r['replicates']} replicates, {r['n']} measurements")
    comps = {c["source_en"]: c for c in r["components"]}
    rep, repro = comps.get("Repeatability"), comps.get("Reproducibility")
    if rep and repro:
        if (rep["var"] or 0) >= (repro["var"] or 0):
            b.add("findings", f"重复性（同一人重复测量的差异）是量具变异的主要部分（%贡献 {_f(rep['pct_contribution'], 1)}% 对 {_f(repro['pct_contribution'], 1)}%）：多半是量具本身、夹具或测量方法的问题",
                  f"Repeatability (same operator, repeated measurements) dominates ({_f(rep['pct_contribution'], 1)}% vs {_f(repro['pct_contribution'], 1)}% contribution): look at the gauge, fixture or method")
        else:
            b.add("findings", f"再现性（不同操作员之间的差异）是量具变异的主要部分（%贡献 {_f(repro['pct_contribution'], 1)}% 对 {_f(rep['pct_contribution'], 1)}%）：多半需要统一操作方法或培训",
                  f"Reproducibility (differences between operators) dominates ({_f(repro['pct_contribution'], 1)}% vs {_f(rep['pct_contribution'], 1)}% contribution): standardise the procedure or train operators")
    b.check(sv is not None and sv < 30, f"%研究变异 = {_f(sv, 1)}%（AIAG：< 10% 好，10%–30% 勉强，> 30% 不可接受）",
            f"%study variation = {_f(sv, 1)}% (AIAG: < 10% good, 10%–30% marginal, > 30% unacceptable)")
    b.check(ct is not None and ct < 9, f"%贡献 = {_f(ct, 2)}%（< 1% 好，1%–9% 勉强）", f"%contribution = {_f(ct, 2)}% (< 1% good, 1%–9% marginal)")
    if tol is not None:
        b.check(tol < 30, f"%公差 = {_f(tol, 1)}%", f"%tolerance = {_f(tol, 1)}%")
    if ndc is not None:
        b.check(ndc >= 5, f"可区分类别数 ndc = {ndc}（AIAG 建议 ≥ 5）", f"Number of distinct categories ndc = {ndc} (AIAG recommends ≥ 5)")
        if ndc < 2:
            b.add("cautions", "ndc < 2：这个测量系统分不出零件之间的差异，不能用于过程控制",
                  "ndc < 2: the gauge cannot tell parts apart and cannot be used for process control")
    if r.get("n_operators", 1) > 1:
        pi = r.get("p_interaction")
        if r.get("interaction_kept"):
            b.add("findings", f"零件 × 操作员交互作用显著（{_pe(pi)}）：不同操作员测不同零件时的偏差不一样，看交互作用图找出是谁、哪些零件",
                  f"Part × operator interaction is significant ({_pe(pi)}): operators disagree differently on different parts; check the interaction plot")
        elif pi is not None:
            b.add("findings", f"交互作用不显著（{_pe(pi)} > {r['alpha_int']}），已并入重复性误差", f"Interaction not significant ({_pe(pi)} > {r['alpha_int']}); pooled into repeatability")
        tab = r.get("anova") or []
        op = next((t for t in tab if t.get("source_en") == "Operator"), None)
        if op and op.get("p") is not None and op["p"] < 0.05:
            ms = [o["mean"] for o in r.get("by_operator") or []]
            b.add("findings", f"操作员之间的平均读数有显著差异（{_pe(op['p'])}），读数范围 {_f(min(ms), 4)}–{_f(max(ms), 4)}",
                  f"Operators differ significantly on average ({_pe(op['p'])}); mean readings {_f(min(ms), 4)}–{_f(max(ms), 4)}")
    xr = r.get("xbar_r") or {}
    if xr:
        if xr.get("r_out"):
            b.add("cautions", f"极差图上有 {len(xr['r_out'])} 个组合超出上限：这些零件的重复测量不一致，先查这些测量是否读错或零件有问题",
                  f"{len(xr['r_out'])} part–operator ranges exceed the R chart limit: check those readings or parts first")
        pct = xr.get("pct_x_outside")
        if pct is not None:
            b.check(pct >= 50, f"均值图上 {_f(pct, 0)}% 的点落在控制限外（希望多数点在外，说明量具分得清零件）",
                    f"{_f(pct, 0)}% of points fall outside the X̄ chart limits (most should, showing the gauge separates parts)")
    if r.get("total_from") == "process":
        b.add("findings", "总变异用的是给定的过程标准差，零件间变异 = 总变异 − 量具变异", "Total variation uses the given process standard deviation; part-to-part = total − gauge")
    if r["n_parts"] < 10:
        b.add("cautions", f"只用了 {r['n_parts']} 个零件（AIAG 建议 10 个，并覆盖过程的实际范围）；零件差异小会让 %研究变异 偏大",
              f"Only {r['n_parts']} parts (AIAG suggests 10 spanning the process range); a narrow part range inflates %study variation")
    if r.get("k") not in (6, 6.0):
        b.add("findings", f"研究变异按 {_f(r['k'], 2)} 倍标准差计算", f"Study variation uses {_f(r['k'], 2)} standard deviations")
    b.add("next", "改进测量系统后重新做一次 R&R，再用这个量具的数据做控制图和能力分析",
          "After improving the gauge, repeat the study before using its data for control charts or capability")
    return b.out()


def glm(r: Dict[str, Any]) -> Dict[str, Any]:
    b = _B()
    a = r.get("alpha", 0.05)
    terms = [t for t in r.get("table") or [] if t.get("term")]
    sig = [t for t in terms if t.get("significant")]
    resp = r.get("response") or "响应"
    if sig:
        names = "、".join(f"「{t['source']}」" for t in sig)
        names_en = ", ".join(f"“{t['source']}”" for t in sig)
        b.headline(f"{names}对{resp}有显著影响（α = {a}）", f"{names_en} significantly affect {resp} (α = {a})", "info")
    else:
        b.headline(f"没有发现哪个因子对{resp}有显著影响（α = {a}）", f"No factor significantly affects {resp} (α = {a})", "info")
    for t in terms:
        b.add("findings", f"{t['source']}：F = {_f(t['f'], 3)}，{_pe(t['p'])}", f"{t['source']}: F = {_f(t['f'], 3)}, {_pe(t['p'])}")
    b.add("findings", f"模型解释了 {_f(100 * (r['r2'] or 0), 1)}% 的波动（调整 R² = {_f(100 * (r['r2_adj'] or 0), 1)}%，S = {_f(r['s'], 4)}）",
          f"The model explains {_f(100 * (r['r2'] or 0), 1)}% of the variation (adjusted R² = {_f(100 * (r['r2_adj'] or 0), 1)}%, S = {_f(r['s'], 4)})")
    inter_sig = [t for t in sig if len(t["term"]) > 1]
    if inter_sig:
        b.add("cautions", f"交互作用「{inter_sig[0]['source']}」显著：一个因子的效果取决于另一个因子的水平，单看主效应可能误导，请看交互作用图",
              f"The interaction “{inter_sig[0]['source']}” is significant: one factor's effect depends on the other's level, so main effects alone can mislead; see the interaction plot")
    for e in r.get("effects") or []:
        tk = e.get("tukey")
        term = next((t for t in terms if t["term"] == [e["factor"]]), None)
        if not tk or not term or not term.get("significant"):
            continue
        grp = tk["groups"]
        best, worst = grp[0], grp[-1]
        nsig = sum(1 for pr in tk["pairs"] if pr["significant"])
        b.add("findings", f"「{e['factor']}」各水平中均值最高的是 {best['level']}（{_f(best['mean'], 4)}），最低的是 {worst['level']}（{_f(worst['mean'], 4)}）；"
                          f"Tukey 比较中 {nsig}/{len(tk['pairs'])} 对差异显著，不共享字母的水平之间差异显著",
              f"For “{e['factor']}” the highest mean is {best['level']} ({_f(best['mean'], 4)}) and the lowest {worst['level']} ({_f(worst['mean'], 4)}); "
              f"{nsig}/{len(tk['pairs'])} Tukey pairs differ, and levels not sharing a letter differ")
    nl = r.get("n_large_resid") or 0
    b.check(nl <= max(1, 0.05 * r["n"]), f"标准化残差绝对值 > 2 的点有 {nl} 个（约 5% 属正常）",
            f"{nl} standardised residuals exceed 2 in absolute value (about 5% is normal)")
    if (r.get("max_abs_std_resid") or 0) > 3.5:
        b.add("cautions", f"最大标准化残差 {_f(r['max_abs_std_resid'], 2)}，可能有异常值，请核对", f"Largest standardised residual is {_f(r['max_abs_std_resid'], 2)}; check for outliers")
    if not r.get("balanced"):
        b.add("cautions", "各组合的数据个数不相等（不平衡），表中为调整平方和；Tukey 比较用的是原始均值，只是近似",
              "Cell counts differ (unbalanced); the table uses adjusted sums of squares and Tukey uses raw means, which is approximate")
    if r.get("df_error", 0) < 10:
        b.add("cautions", f"误差自由度只有 {r['df_error']}，检验功效低；增加重复可以提高发现差异的能力",
              f"Only {r['df_error']} error degrees of freedom, so power is low; more replicates help")
    b.add("cautions", "方差分析假定残差独立、近似正态、各组方差相近；可在“统计分析”页对残差做正态性检验和等方差检验",
          "ANOVA assumes independent, roughly normal residuals with similar variances; test them on the Statistical analysis page")
    if r.get("n_dropped"):
        b.add("cautions", f"{r['n_dropped']} 行有缺失，未参与计算", f"{r['n_dropped']} rows with missing values were skipped")
    b.add("next", "确认显著因子后，可以用实验设计（DOE）进一步寻找最优的水平组合", "Once the key factors are known, a designed experiment (DOE) can locate the best settings")
    return b.out()


def alarm(r: Dict[str, Any]) -> Dict[str, Any]:
    """可解释报警：从什么时候开始、是什么样的变化、哪个变量、像哪类旧故障。"""
    b = _B()
    names = r.get("names") or []
    p = r.get("p") or len(names)
    bi = r.get("best_info") or {}
    best = r.get("best")
    models = r.get("models") or []
    bm = next((m for m in models if m.get("model") == best), {})
    w = bm.get("weight") or 0
    al_lab = r.get("alarm_label")
    meth = {"shewhart": ("Shewhart 单值图", "Shewhart chart"), "ewma": ("EWMA 图", "EWMA chart"),
            "cusum": ("CUSUM 图", "CUSUM chart"), "t2": ("Hotelling T² 图", "Hotelling T² chart")}.get(r.get("method"), ("控制图", "control chart"))
    found_zh = "自动找到的" if r.get("alarm_auto") else "指定的"
    found_en = "detected" if r.get("alarm_auto") else "selected"
    if best == "none":
        b.headline(f"第 {al_lab} 行的报警看不出持续的变化，更像偶然误报",
                   f"The alarm at row {al_lab} shows no sustained change; it looks like a false alarm", "info")
    elif best == "outlier":
        b.headline(f"第 {al_lab} 行更像单个异常点，而不是过程发生了持续变化（证据份额 {_f(w * 100, 0)}%）",
                   f"The alarm at row {al_lab} looks like a single outlier rather than a sustained change ({_f(w * 100, 0)}% of the evidence)", "warn")
    else:
        ci = bm.get("ci_labels") or [bi.get("change_label"), bi.get("change_label")]
        ci_zh = f"（大致在第 {ci[0]}–{ci[1]} 行之间）" if ci[0] != ci[1] else ""
        ci_en = f" (roughly rows {ci[0]}–{ci[1]})" if ci[0] != ci[1] else ""
        b.headline(f"变化很可能从第 {bi.get('change_label')} 行开始{ci_zh}，类型是{bm.get('name')}，"
                   f"比报警早 {bi.get('delay')} 个点（证据份额 {_f(w * 100, 0)}%）",
                   f"The change most likely began at row {bi.get('change_label')}{ci_en}: {str(bm.get('name_en', '')).lower()}, "
                   f"{bi.get('delay')} points before the alarm ({_f(w * 100, 0)}% of the evidence)", "bad" if w >= 0.6 else "warn")
    b.add("findings", f"{meth[0]}在{found_zh}第 {al_lab} 行报警；参考数据为前 {r.get('ref_rows')} 行，之后共报警 {r.get('n_alarms')} 次",
          f"The {meth[1]} alarm {found_en} at row {al_lab}; reference data are the first {r.get('ref_rows')} rows, with {r.get('n_alarms')} alarms after them")
    cal = r.get("calibration") or {}
    used = next((rw for rw in cal.get("rows") or [] if rw.get("used")), None)
    if used:
        b.add("findings", f"控制限校准到在控 ARL0 = {_f(r.get('arl0'), 1)}（{used['params']}，按此参数 ARL0 = {_f(used['arl0'], 1)}）；"
                          "其他方法也校准到同一 ARL0，换方法时误报水平不变，见校准表。",
              f"Control limits are calibrated to an in-control ARL0 = {_f(r.get('arl0'), 1)} ({used['params']}, giving ARL0 = "
              f"{_f(used['arl0'], 1)}); the other methods are calibrated to the same ARL0, so switching methods keeps the "
              "false-alarm rate fixed (see the calibration table).")
    # 偏移大小
    if best in ("step", "step_variance", "outlier") and bi.get("shift_sd"):
        parts = sorted(zip(names, bi["shift_sd"]), key=lambda t: -abs(t[1] or 0))[:3]
        txt_zh = "、".join(f"{nm} {'+' if v >= 0 else ''}{_f(v, 2)}σ" for nm, v in parts)
        txt_en = ", ".join(f"{nm} {'+' if v >= 0 else ''}{_f(v, 2)}σ" for nm, v in parts)
        b.add("findings", f"变化后的平均偏移（以参考标准差 σ 计）：{txt_zh}", f"Average shift after the change (in reference SDs): {txt_en}")
    if best == "drift" and bi.get("total_drift_sd"):
        parts = sorted(zip(names, bi["total_drift_sd"]), key=lambda t: -abs(t[1] or 0))[:3]
        txt_zh = "、".join(f"{nm} {'+' if v >= 0 else ''}{_f(v, 2)}σ" for nm, v in parts)
        txt_en = ", ".join(f"{nm} {'+' if v >= 0 else ''}{_f(v, 2)}σ" for nm, v in parts)
        b.add("findings", f"从变点到报警，均值线性漂移了：{txt_zh}（缓慢变化，常见于磨损、结垢、传感器老化）",
              f"From the change point to the alarm the mean drifted by: {txt_en} (a slow change, typical of wear, fouling or sensor ageing)")
    if best in ("variance", "step_variance") and bi.get("sd_ratio"):
        b.add("findings", f"波动约是平时的 {_f(bi['sd_ratio'], 2)} 倍", f"Variability is about {_f(bi['sd_ratio'], 2)} times the usual level")
    # 哪个变量
    lead = r.get("lead") or []
    rb = r.get("relation_broken") or []
    if p > 1:
        if lead:
            b.add("findings", f"MYT 分解显示主要是「{'、'.join(lead)}」出了问题，建议先查{'它' if len(lead) == 1 else '它们'}", 
                  f"The MYT decomposition points mainly to {', '.join(lead)}; check these first")
        else:
            b.add("findings", "MYT 分解里没有哪个变量单独显著，变化可能分散在多个变量上",
                  "No single variable is significant in the MYT decomposition; the change may be spread over several variables")
        if rb:
            b.add("findings", f"「{'、'.join(rb)}」单看没有明显偏离，但和其他变量的正常关系被打破了（条件项大、无条件项小）",
                  f"{', '.join(rb)} looks normal on its own, but its usual relationship with the other variables is broken (large conditional, small unconditional term)")
    # 像哪类旧故障
    sim = r.get("similar")
    if sim is not None:
        if sim:
            top = sim[0]
            s = top.get("similarity") or 0
            rl = top.get("row_labels") or [top["rows"][0] + 1, top["rows"][1] + 1]
            if s >= 0.8:
                b.add("findings", f"偏移方向和历史故障「{top['label']}」（第 {rl[0]}–{rl[1]} 行）很像，相似度 {s:.2f}",
                      f"The shift pattern closely matches the past fault “{top['label']}” (rows {rl[0]}–{rl[1]}), similarity {s:.2f}")
            elif s >= 0.5:
                b.add("findings", f"最接近的历史故障是「{top['label']}」，相似度 {s:.2f}，只算部分相似",
                      f"The closest past fault is “{top['label']}”, similarity {s:.2f}, only a partial match")
            else:
                b.add("findings", f"和 {r.get('n_cases')} 段历史故障记录都不太像（最高相似度 {s:.2f}），可能是新的故障类型",
                      f"None of the {r.get('n_cases')} past fault records is a close match (best similarity {s:.2f}); this may be a new kind of fault")
        else:
            b.add("findings", "标签列里没有可比对的历史故障段（需要连续至少 3 行相同的非正常标签）",
                  "The label column has no past fault segments to compare with (at least 3 consecutive rows with the same non-normal label are needed)")
        if r.get("label_at_alarm"):
            b.add("findings", f"标签列在报警行记录的是「{r['label_at_alarm']}」", f"The label column records “{r['label_at_alarm']}” at the alarm row")
    # 检查与注意
    n_after = (r.get("shift") or {}).get("n_after") or 0
    ws = {m.get("model"): m.get("weight") or 0 for m in models}
    b.check(r.get("ref_rows", 0) >= max(50, 5 * p), f"参考数据 {r.get('ref_rows')} 行（建议至少 {max(50, 5 * p)} 行，参数才估得稳）",
            f"{r.get('ref_rows')} reference rows (at least {max(50, 5 * p)} recommended for stable estimates)")
    b.check(n_after >= 5, f"变点之后有 {n_after} 个点用于估计偏移", f"{n_after} points after the change point are used to estimate the shift")
    if best in ("step", "drift") and abs(ws.get("step", 0) - ws.get("drift", 0)) < 0.3:
        b.add("cautions", f"阶跃和漂移的证据接近（{_f(ws.get('step', 0) * 100, 0)}% 对 {_f(ws.get('drift', 0) * 100, 0)}%），变点之后的点少时两者很难区分",
              f"Step and drift have similar support ({_f(ws.get('step', 0) * 100, 0)}% vs {_f(ws.get('drift', 0) * 100, 0)}%); they are hard to tell apart with few points after the change")
    if n_after < 5 and best not in ("none", "outlier"):
        b.add("cautions", "变点之后的点很少，偏移大小和方向的估计不确定性较大", "Few points follow the change point, so the size and direction of the shift are uncertain")
    if r.get("window_cut_by_alarm"):
        b.add("cautions", f"分析窗口从第 {r.get('window_start', 0) + 1} 行开始，以免把上一段报警混进来",
              f"The analysis window starts at row {r.get('window_start', 0) + 1} so that the previous alarm episode is left out")
    b.add("cautions", "计算把参考数据的均值和协方差当作真值；参考数据本身若不受控，结论会偏",
          "The reference mean and covariance are treated as known; if the reference data were not in control the conclusions will be biased")
    if sim:
        b.add("cautions", "和历史故障的相似度只是一个提示，不能代替现场排查", "Similarity to past faults is a hint, not a diagnosis; confirm on site")
    # 下一步
    if best not in ("none",):
        b.add("next", f"到第 {bi.get('change_label', al_lab)} 行前后查看操作记录、换料、维护和传感器校准",
              f"Check operating logs, material changes, maintenance and sensor calibration around row {bi.get('change_label', al_lab)}")
    if p > 1 and lead:
        b.add("next", f"在“质量控制图”页对「{lead[0]}」单独画图，确认偏移", f"Plot {lead[0]} alone on the Control charts page to confirm the shift")
    if best == "outlier":
        b.add("next", "如果之后几个点仍在报警，说明是持续变化：把报警行往后填几行再解释一次",
              "If the next few points also alarm, the change is sustained: enter a later alarm row and explain again")
    b.add("next", "排除原因后，用“从第几行起找”跳过这次报警，继续解释下一次", "After resolving it, set “search from row” past this alarm to explain the next one")
    return b.out()


# ---------------------------------------------------------------- 数据体检与实证建议
_HEALTH_ALT = {"autocorr": "autocorr_false_alarm", "normality": "nonnormal_false_alarm", "outliers": "outlier_phase1",
               "collinearity": "collinear_pca", "discrete": "count_attribute", "change": "change_point",
               "stationarity": "stationary", "phase1": "phase1_estimation"}
_HEALTH_ISSUE = {"autocorr": ("自相关", "autocorrelation"), "normality": ("非正态", "non-normality"),
                 "outliers": ("离群点", "outliers"), "collinearity": ("共线", "collinearity"),
                 "discrete": ("计数 / 离散数据", "count / discrete data"), "change": ("阶段性变化", "a regime change"),
                 "stationarity": ("趋势或不平稳", "trend / non-stationarity"), "missing": ("缺失值", "missing values"),
                 "constant": ("常数列", "constant columns"), "size": ("样本量不足", "a small sample"),
                 "phase1": ("第一阶段偏短", "a short Phase I"), "time": ("时间顺序 / 子组", "time order / subgroups")}


def health(r: Dict[str, Any], advice: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """数据体检的解读：结论（能否直接套用常规控制图）→ 依据（每项检查）→ 另一种说法 → 下一步（来自建议规则）。"""
    b = _B()
    checks = r.get("checks") or []
    bad = [c for c in checks if c["status"] == "bad"]
    warn = [c for c in checks if c["status"] == "warn"]
    level = "bad" if bad else ("warn" if warn else "good")
    issues = [c["key"] for c in bad + warn if c["key"] in _HEALTH_ISSUE]
    if not issues:
        concl = ("数据基本满足常规控制图的假设（观测独立、近似正态、平稳、无明显异常），可以直接进入第一阶段分析。",
                 "The data broadly meet the assumptions of standard control charts (independent, roughly normal, stationary, "
                 "no notable anomalies); you can go straight to Phase I analysis.")
    else:
        zh = "、".join(_HEALTH_ISSUE[k][0] for k in issues[:4])
        en = ", ".join(_HEALTH_ISSUE[k][1] for k in issues[:4])
        if bad:
            concl = (f"发现 {zh}，不宜直接套用独立、正态假设下的常规控制图，先按下面的建议处理。",
                     f"Found {en}; standard charts that assume independent normal data should not be applied as is. "
                     "Follow the recommendations below first.")
        else:
            concl = (f"数据大体可用，但要注意 {zh}。", f"The data are broadly usable, but watch out for {en}.")
    basis = [(True if c["status"] == "ok" else (False if c["status"] == "bad" else None),
              f"{c['name']['zh']}：{c['value']['zh']}", f"{c['name']['en']}: {c['value']['en']}") for c in checks]
    alt_keys = [_HEALTH_ALT[k] for k in issues if k in _HEALTH_ALT]
    recs = (advice or {}).get("rules") or []
    top = [a for a in recs if a.get("priority") == 1][:5] or recs[:3]
    angles(b, concl, basis, alt_keys + ["fair_compare"], [(a["zh"]["title"], a["en"]["title"]) for a in top], level)
    p1 = r.get("phase1") or {}
    n, p = r.get("n_rows"), r.get("dim")
    b.add("findings", f"{n} 行、{p} 个数值列；建议第一阶段为第 1–{p1.get('end')} 行（{p1.get('length')} 个可用观测），其余作为第二阶段。",
          f"{n} rows, {p} numeric columns; suggested Phase I = rows 1–{p1.get('end')} ({p1.get('length')} usable "
          "observations), the rest as Phase II.")
    b.say("findings", "phase1")
    meta = r.get("meta") or {}
    if meta.get("frac_autocorr") and meta.get("frac_changepoint"):
        b.add("cautions", "自相关与阶段性变化会互相“伪装”：均值突变会让 ACF 拖尾，强自相关也会造成假变化点；请结合工艺记录判断。",
              "Autocorrelation and regime changes mimic each other: a mean step makes the ACF decay slowly and strong "
              "autocorrelation creates spurious change points; use process records to decide.")
    if (n or 0) > 2000:
        b.add("cautions", f"样本有 {n} 行，检验对很小的偏离也会显著；状态主要按偏度、峰度、自相关的大小判断。",
              f"With {n} rows tests flag tiny departures; statuses rely mainly on the size of skewness, kurtosis and "
              "autocorrelation.")
    if meta.get("missing_rate"):
        b.add("cautions", "时间序列统计量（ACF、趋势、变化点）在去掉缺失值后计算，缺口两侧被当作相邻时刻。",
              "Time-series statistics (ACF, trend, change points) are computed after dropping missing values, so the "
              "two sides of a gap are treated as adjacent.")
    b.add("cautions", "体检给出的是提示而不是定论：阈值是常用惯例（如 Ljung–Box p < 0.01、条件数 > 30），请结合工艺知识核对。",
          "The check gives hints, not verdicts: thresholds are common conventions (e.g. Ljung–Box p < 0.01, condition "
          "number > 30); confirm with process knowledge.")
    if advice and advice.get("layer_used") == "rules+knn" and advice.get("knn"):
        b.add("findings", f"kNN 元学习器根据 {advice.get('n_cases')} 条历史案例另外推荐了 {len(advice['knn'])} 项（见建议列表中标“案例”的条目）。",
              f"The kNN meta-learner, using {advice.get('n_cases')} saved cases, adds {len(advice['knn'])} more suggestions "
              "(marked 'cases' in the list).")
    return b.out()
