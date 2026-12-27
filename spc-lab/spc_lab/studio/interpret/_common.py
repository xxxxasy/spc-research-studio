"""智能解读的公共部分：解读构造器 _B、数字格式、SPC 术语和表述库。"""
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
        # 解读文字只用 Unicode：报告、AI 摘要、复制出去的纯文本里不会出现 $\sigma_z$ 这样的 LaTeX 源码（第 45 条）
        for lang in self.d.values():
            lang["headline"] = plain_math(lang["headline"])
            for k in ("findings", "cautions", "next"):
                lang[k] = [plain_math(x) for x in lang[k]]
            lang["checks"] = [[ok, plain_math(t)] for ok, t in lang["checks"]]
        alt = self.extra.get("alt")
        if alt:
            for k in alt:
                alt[k] = [plain_math(x) for x in alt[k]]
        res = {"level": self.level, **self.d}
        alt = self.extra.get("alt")
        if alt and alt["zh"]:  # 只有写了“另一种说法”时才多出 alt 字段，旧结果的结构不变
            for lang in ("zh", "en"):
                res[lang] = dict(res[lang], alt=list(dict.fromkeys(alt[lang])))
        return res


_GREEK = {"alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "epsilon": "ε", "varepsilon": "ε", "zeta": "ζ", "eta": "η",
          "theta": "θ", "kappa": "κ", "lambda": "λ", "mu": "μ", "nu": "ν", "xi": "ξ", "pi": "π", "rho": "ρ", "sigma": "σ",
          "tau": "τ", "phi": "φ", "varphi": "φ", "chi": "χ", "psi": "ψ", "omega": "ω", "Gamma": "Γ", "Delta": "Δ",
          "Theta": "Θ", "Lambda": "Λ", "Sigma": "Σ", "Phi": "Φ", "Psi": "Ψ", "Omega": "Ω",
          "pm": "±", "times": "×", "cdot": "·", "le": "≤", "leq": "≤", "ge": "≥", "geq": "≥", "ne": "≠", "neq": "≠",
          "approx": "≈", "infty": "∞", "to": "→", "sqrt": "√", "ldots": "…", "dots": "…"}
_SUB = dict(zip("0123456789+-=()aehijklmnoprstuvx", "₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎ₐₑₕᵢⱼₖₗₘₙₒₚᵣₛₜᵤᵥₓ"))
_SUP = dict(zip("0123456789+-=()in", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁱⁿ"))


def _tex_plain(t: str) -> str:
    import re
    t = re.sub(r"\\(mathrm|mathbf|text|operatorname|boldsymbol|mathit)\{([^{}]*)\}", r"\2", t)
    t = re.sub(r"\\bar\{([^{}]*)\}", lambda m: m.group(1) + "\u0304", t)
    t = re.sub(r"\\hat\{([^{}]*)\}", lambda m: m.group(1) + "\u0302", t)
    t = re.sub(r"\\tilde\{([^{}]*)\}", lambda m: m.group(1) + "\u0303", t)
    t = re.sub(r"\\([A-Za-z]+)", lambda m: _GREEK.get(m.group(1), m.group(1)), t)

    def script(m, table, mark):
        body = m.group(1) if m.group(1) is not None else m.group(2)
        core = body.replace("\u0304", "").replace("\u0302", "").replace("\u0303", "")
        if core and all(ch in table for ch in core):
            return "".join(table[ch] for ch in core) + body[len(core):] if body.startswith(core) else body
        return mark + body
    t = re.sub(r"_\{([^{}]*)\}|_([A-Za-z0-9])", lambda m: script(m, _SUB, "_"), t)
    t = re.sub(r"\^\{([^{}]*)\}|\^([A-Za-z0-9])", lambda m: script(m, _SUP, "^"), t)
    t = t.replace("{", "").replace("}", "").replace("\\,", " ").replace("\\ ", " ")
    return re.sub(r"(?<=[±×·]) +", "", t)


def plain_math(s: Any) -> Any:
    """把文字里的 $…$ 行内公式换成 Unicode 纯文本（$\\sigma_z$ → σ_z，$\\pm 3\\sigma_z$ → ±3σ_z，$\\sigma_{\\bar{x}}$ → σₓ̄）。
    没有 $ 的文字原样返回。"""
    if not isinstance(s, str) or "$" not in s:
        return s
    import re
    return re.sub(r"(?<!\\)\$([^$]+)\$", lambda m: _tex_plain(m.group(1)), s)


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


def pct_text(v: Any, d: int = 1) -> str:
    """比例写成百分数：一般保留 d 位小数；很小的正数（显示出来会是 0.0%）改为 2 位有效数字，
    例如 0.000401 → 0.040%，不再显示成 0.0%（第 40、46 条）。"""
    if v is None:
        return "—"
    x = 100 * float(v)
    if x != x:
        return "—"
    if 0 < abs(x) < 0.5 * 10 ** (-d):
        return "< 0.0001%" if abs(x) < 1e-4 else f"{x:#.2g}%"
    return f"{x:.{d}f}%"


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
        "zh": ["CED 是故障在 τ 时刻才发生时的条件检测延迟（稳态表现）", "只统计故障发生前没有误报的运行，更接近实际监控", "零状态 ARL₁、条件 CED 和循环稳态延迟数值不同，大小关系因图而异（从 0 起步的 CUSUM 零状态反而可能更慢），要写明口径"],
        "en": ["CED is the conditional detection delay when the fault starts at τ (steady-state performance)", "it counts only runs with no false alarm before the fault, closer to real monitoring",
               "zero-state ARL₁, conditional CED and cyclic steady-state delay differ, and which is larger depends on the chart (a CUSUM starting at 0 can be slower in the zero state), so state which one you report"]},
    "zero_state": {
        "zh": ["零状态：故障从监控一开始就存在", "零状态 ARL₁ 假设统计量从初值出发就遇到偏移"],
        "en": ["zero-state: the fault is present from the start of monitoring", "zero-state ARL₁ assumes the shift hits a statistic at its starting value"]},
    "steady_state": {
        "zh": ["稳态：过程先在控运行一段时间后才发生故障", "稳态反映故障在长期运行中途发生的情形，数值与零状态不同，哪个更大因图而异"],
        "en": ["steady-state: the process runs in control for a while before the fault", "steady state reflects a fault that starts partway through long-run monitoring; its value differs from the zero state, and which is larger depends on the chart"]},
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


# ---------------------------------------------------------------------- 英文解读里的图名
def _name_pairs(obj: Any, out: Dict[str, str], depth: int = 0) -> None:
    if depth > 6:
        return
    if isinstance(obj, dict):
        zh, en = obj.get("display"), obj.get("display_en")
        if isinstance(zh, str) and isinstance(en, str) and zh and en and zh != en:
            out[zh] = en
        for v in obj.values():
            if isinstance(v, (dict, list)):
                _name_pairs(v, out, depth + 1)
    elif isinstance(obj, list):
        for v in obj[:500]:
            _name_pairs(v, out, depth + 1)


def english_names(interp: Dict[str, Any], result: Dict[str, Any]) -> Dict[str, Any]:
    """解读的英文那份里，把中文界面的图名（display）换成英文界面的图名（display_en）。
    各解读规则按 display 写图名（中英两份共用一个名字），这里统一换，英文界面就不会夹着“自定义神经网络控制图（结构编辑器）”。"""
    pairs: Dict[str, str] = {}
    _name_pairs(result, pairs)
    if not pairs or not isinstance(interp, dict) or not isinstance(interp.get("en"), dict):
        return interp
    keys = sorted(pairs, key=len, reverse=True)

    def fix(s: Any) -> Any:
        if isinstance(s, str):
            for k in keys:
                if k in s:
                    s = s.replace(k, pairs[k])
            return s
        if isinstance(s, list):
            return [fix(x) for x in s]
        return s
    interp["en"] = {k: fix(v) for k, v in interp["en"].items()}
    return interp


def with_english_names(fn):
    """装饰解读函数：输出的英文解读里用英文图名。"""
    import functools

    @functools.wraps(fn)
    def run(r, *a, **kw):
        return english_names(fn(r, *a, **kw), r)
    return run


def known_params_caution(b: "_B") -> None:
    """参数已知的 ARL 结果都加这一句（g3-08，H140）：实际中在控均值、标准差要从第一阶段数据估计。"""
    b.add("cautions", "这些结果假设在控均值和标准差（多元时是协方差矩阵）已知。实际中这些参数要用第一阶段数据估计，"
                      "估计误差会让实际误报更多或更少、检出变慢，第一阶段样本少时差别很大；想看估计误差的影响，"
                      "在“单条路径与 ARL”页把参数选成“估计参数”，看 AARL₀ 和 SDARL₀。",
          "These results assume the in-control mean and standard deviation (the covariance matrix for multivariate charts) are known. "
          "In practice they are estimated from Phase I data, and the estimation error changes the actual false-alarm rate and slows detection, "
          "a lot when the Phase I sample is small; to see this effect, choose “Estimated parameters” on the Single path & ARL page and look at AARL₀ and SDARL₀.")
