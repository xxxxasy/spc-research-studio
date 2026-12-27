"""实证分析建议·第一层：明确的规则库（改版方案 7.7）。

输入是数据体检（health.py）的结果与元特征，输出一组可执行的建议：
  预处理（缺失、常数列、离群点、自相关、非正态、趋势、计数数据……）、
  要对比的基准控制图（取自控制台图库，运行时按 api.methods() 核对名称）、
  第一 / 第二阶段划分、控制限如何定（单变量 ARL₀ = 370，多元 ARL₀ = 200；在第一阶段上用模拟 / 自助法校准）、
  如何评价（模拟用 ARL / SDRL / CED；有标签的实证数据用检测延迟与误报）。
每条规则带简短理由；有文献依据的给出知识卡编号（docs/knowledge/papers/<id>.md），
运行时读取卡片头信息（题目、年份）。找不到 docs 文件夹时引用自动略去，不影响建议本身。
不调用任何 AI，不联网。
"""
from __future__ import annotations

import os
import re
import threading
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

TARGET_ARL0 = {"univariate": 370, "multivariate": 200}

# 控制图页（cc）的图名
CC_CHARTS = {
    "imr": ("I-MR 图", "I-MR chart"), "xbar_r": ("X̄-R 图", "X̄-R chart"), "xbar_s": ("X̄-S 图", "X̄-S chart"),
    "p": ("P 图", "P chart"), "np": ("NP 图", "NP chart"), "c": ("C 图", "C chart"), "u": ("U 图", "U chart"),
    "laney_p": ("Laney P′ 图", "Laney P′ chart"), "laney_u": ("Laney U′ 图", "Laney U′ chart"),
    "run": ("运行图", "run chart"),
}

PAGE_NAMES = {"cc": ("质量控制图", "Control charts"), "msa": ("多元与测量系统", "Multivariate & MSA"),
              "forecast": ("预测模型", "Forecasting"), "analysis": ("统计分析", "Statistical analysis"),
              "sweep": ("校准与偏移扫描", "Calibration & shift sweep"), "sim": ("单条路径与 ARL", "Single path & ARL"),
              "cmp": ("多图对比与故障定位", "Multi-chart comparison & fault localization"), "alarm": ("可解释报警", "Explainable alarms"),
              "data": ("数据", "Data")}

CATEGORIES = {"preprocess": ("预处理", "Preprocessing"), "charts": ("对比的控制图", "Charts to compare"),
              "phase": ("第一 / 第二阶段", "Phase I / II"), "limits": ("控制限", "Control limits"),
              "evaluation": ("评价方式", "Evaluation")}


# ====================================================================== 知识卡
_CARDS: Optional[Dict[str, Dict[str, Any]]] = None
_CARDS_DIR: Optional[str] = None
_LOCK = threading.Lock()


def knowledge_dir() -> Optional[Path]:
    """知识卡目录：环境变量 SPC_LAB_KNOWLEDGE，否则在仓库的 docs/knowledge/papers（从本文件往上找）。"""
    env = os.environ.get("SPC_LAB_KNOWLEDGE")
    if env:
        p = Path(env)
        return p if p.is_dir() else None
    here = Path(__file__).resolve()
    for up in here.parents:
        cand = up / "docs" / "knowledge" / "papers"
        if cand.is_dir():
            return cand
    return None


def _front_matter(text: str) -> Dict[str, str]:
    if not text.startswith("---"):
        return {}
    end = text.find("\n---", 3)
    if end < 0:
        return {}
    out = {}
    for line in text[3:end].splitlines():
        m = re.match(r"^([A-Za-z_]+):\s*(.*)$", line.strip())
        if m:
            v = m.group(2).strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
                v = v[1:-1]
            out[m.group(1)] = v
    return out


def load_cards(refresh: bool = False) -> Dict[str, Dict[str, Any]]:
    """{id: {id, title, year, topics, confidence}}；目录不存在时返回空字典。"""
    global _CARDS, _CARDS_DIR
    d = knowledge_dir()
    key = str(d) if d else None
    with _LOCK:
        if _CARDS is not None and not refresh and key == _CARDS_DIR:
            return _CARDS
        cards: Dict[str, Dict[str, Any]] = {}
        if d is not None:
            for f in sorted(d.glob("*.md")):
                try:
                    fm = _front_matter(f.read_text(encoding="utf-8")[:4000])
                except (OSError, UnicodeDecodeError):
                    continue
                cid = fm.get("id") or f.stem
                year = fm.get("year")
                cards[cid] = {"id": cid, "title": fm.get("title", ""),
                              "year": int(year) if year and year.isdigit() else year,
                              "topics": [t.strip() for t in fm.get("topics", "").strip("[]").split(",") if t.strip()],
                              "confidence": fm.get("card_confidence")}
        _CARDS, _CARDS_DIR = cards, key
        return cards


def resolve(ids: List[str]) -> List[Dict[str, Any]]:
    cards = load_cards()
    return [{"id": i, "title": cards[i]["title"], "year": cards[i]["year"]} for i in ids if i in cards]


# ====================================================================== 图库名称
def chart_titles() -> Dict[str, str]:
    try:
        from ..charts import list_methods
        return {m["key"]: m.get("title", m["key"]) for m in list_methods()}
    except Exception:  # 图库加载失败时不影响建议
        return {}


# ====================================================================== 规则
class Rule:
    def __init__(self, rid: str, category: str, priority: int, when: Callable[[Dict[str, Any], Dict[str, Any]], bool],
                 text: Callable[[Dict[str, Any], Dict[str, Any]], Dict[str, Dict[str, str]]],
                 charts: Optional[List[str]] = None, cc: Optional[List[str]] = None,
                 pages: Optional[List[str]] = None, cites: Optional[List[str]] = None,
                 tags: Optional[List[str]] = None):
        self.id, self.category, self.priority = rid, category, priority
        self.when, self.text = when, text
        self.charts, self.cc, self.pages = charts or [], cc or [], pages or []
        self.cites, self.tags = cites or [], tags or []


def _t(zh_title, zh_action, zh_why, en_title, en_action, en_why):
    return {"zh": {"title": zh_title, "action": zh_action, "why": zh_why},
            "en": {"title": en_title, "action": en_action, "why": en_why}}


def _cols(res: Dict[str, Any], key: str) -> List[str]:
    for c in res.get("checks", []):
        if c["key"] == key:
            return c.get("columns") or []
    return []


def _names(cols: List[str], k: int = 4) -> str:
    return "、".join(cols[:k]) + (f" 等 {len(cols)} 列" if len(cols) > k else "")


def _names_en(cols: List[str], k: int = 4) -> str:
    return ", ".join(cols[:k]) + (f" and {len(cols) - k} more" if len(cols) > k else "")


def _cp_index(res: Dict[str, Any]) -> Any:
    """最显著的变化点位置（1 起算）。"""
    best = None
    for c in _cols(res, "change"):
        m = ((res["per_column"].get(c) or {}).get("change") or {}).get("main")
        if m and (best is None or m["stat"] > best["stat"]):
            best = m
    return best["index"] if best else "?"


def _uni(m):
    return m["p"] == 1


def _continuous(m):
    return m["frac_count"] + m["frac_binary"] + m["frac_proportion"] < 0.5


RULES: List[Rule] = [
    # ------------------------------------------------------------ 预处理
    Rule("missing_scattered", "preprocess", 2,
         lambda m, r: 0 < m["missing_rate"] < 0.05 and not m["missing_block"],
         lambda m, r: _t("零散缺失：删行或时间插值",
                         f"缺失只占 {100 * m['missing_rate']:.1f}%，且多为零散缺失（{_names(_cols(r, 'missing'))}）。"
                         "单值 / EWMA 类图可用前后值线性插值保持时间间隔；只做分布或能力分析时可直接删去含缺失的行（“数据”页 → 删去缺失行）。",
                         "零散缺失对参数估计影响小，但删行会把不相邻的时刻拼在一起，改变移动极差和自相关。",
                         "Scattered gaps: drop rows or interpolate in time",
                         f"Only {100 * m['missing_rate']:.1f}% missing, mostly scattered ({_names_en(_cols(r, 'missing'))}). "
                         "For individuals / EWMA charts interpolate linearly to keep the time spacing; for distribution or "
                         "capability work just drop incomplete rows (Data page → drop rows with missing values).",
                         "Scattered gaps barely affect estimation, but dropping rows splices non-adjacent times and changes "
                         "moving ranges and autocorrelation."),
         pages=["data"], tags=["missing"]),
    Rule("missing_block", "preprocess", 1,
         lambda m, r: m["missing_rate"] >= 0.05 or m["missing_block"] or m["missing_rows_all"] > 0,
         lambda m, r: _t("成段或大量缺失：先查原因，分段处理",
                         "缺失较多或成段出现（如停机、传感器掉线）。先确认缺失机制；整段缺失处把数据分成几段分别分析，"
                         "不要跨缺口计算移动极差或 EWMA；多元数据可在第一阶段用完整行估计均值和协方差，"
                         "缺失少的列用条件均值插补（控制台暂无该功能，需在外部完成并注明）。",
                         "成段缺失往往不是随机缺失，删行或简单插补会引入偏差，且会把缺口两侧的不同工况当成连续过程。",
                         "Block or heavy missingness: find the cause, analyse in segments",
                         "Many values are missing or they come in blocks (downtime, sensor drop-outs). Establish the "
                         "missingness mechanism first; split the series at long gaps and analyse segments separately, never "
                         "computing moving ranges or EWMA across a gap. For multivariate data estimate the mean and "
                         "covariance from complete Phase I rows and impute sparse gaps by conditional means (not built into "
                         "the console; do it outside and report it).",
                         "Block gaps are rarely missing at random; deletion or naive imputation biases estimates and treats "
                         "different operating regimes on either side of a gap as one continuous process."),
         pages=["data"], tags=["missing"]),
    Rule("drop_constant", "preprocess", 1,
         lambda m, r: m["n_constant"] + m["n_near_constant"] > 0,
         lambda m, r: _t("剔除常数 / 近似常数列",
                         f"剔除 {_names(_cols(r, 'constant'))}（“数据”页 → 只保留所选列）。近似常数列先检查测量分辨率。",
                         "常数列 σ = 0，单变量图无法计算；多元时会使协方差矩阵奇异、T² 无法求逆。",
                         "Drop constant / near-constant columns",
                         f"Drop {_names_en(_cols(r, 'constant'))} (Data page → keep selected columns). Check measurement "
                         "resolution for near-constant ones.",
                         "A constant column has σ = 0, so univariate charts fail and the covariance matrix becomes "
                         "singular, so T² cannot be inverted."),
         pages=["data", "msa"], tags=["constant"]),
    Rule("robust_phase1", "preprocess", 1,
         lambda m, r: m["outlier_rate"] >= 0.001 and m["frac_nonnormal_bad"] < 1.0,
         lambda m, r: _t("第一阶段有离群点：查明原因后剔除，或用稳健估计",
                         f"离群点集中在 {_names(_cols(r, 'outliers'))}。先在第一阶段控制图上逐个查明原因，"
                         "剔除有可归因原因的点后重新估计（迭代 Phase I）；无法判断时用稳健估计：中位数代替均值，"
                         "MAD 或移动极差中位数代替标准差，多元用稳健协方差。",
                         "受污染的第一阶段会抬高 σ 估计、放宽控制限，第二阶段检出变慢；参数估计误差还会让条件 ARL₀ 偏离目标。",
                         "Outliers in Phase I: remove assignable causes or estimate robustly",
                         f"Outliers concentrate in {_names_en(_cols(r, 'outliers'))}. Investigate them on a Phase I chart, "
                         "remove points with an assignable cause and re-estimate (iterative Phase I); if unsure, estimate "
                         "robustly: median for the mean, MAD or median moving range for σ, a robust covariance for "
                         "multivariate data.",
                         "A contaminated Phase I inflates σ, widens the limits and slows Phase II detection; estimation "
                         "error also moves the conditional ARL₀ away from target."),
         cc=["imr"], pages=["cc", "analysis"], cites=["2611.23820"], tags=["outliers", "phase1"]),
    Rule("autocorr_residuals", "preprocess", 1,
         lambda m, r: m["frac_autocorr"] > 0 and _uni(m),
         lambda m, r: _t("有自相关：先建时间序列模型，对残差画控制图",
                         f"{_names(_cols(r, 'autocorr'))} 的 Ljung–Box 检验显著（最大 |r₁| = {m['max_abs_r1']:.2f}）。"
                         "可选：①在“预测模型”页拟合 AR(1) / ARIMA，对一步预测残差画 I-MR、EWMA 或 CUSUM 图；"
                         "②用批均值（每 b 个点取均值，b 取到批均值的自相关可忽略）后再画图；"
                         "③直接监控原数据时，在“ARL₀ 校准”页用 AR(1) 过程（φ 取估计值）重新校准控制限，而不是用独立假设下的公式。",
                         "自相关使移动极差低估 σ、控制限偏窄，独立假设下的判异规则（如连续若干点）虚警大增。",
                         "Autocorrelation: model the series and chart the residuals",
                         f"Ljung–Box is significant for {_names_en(_cols(r, 'autocorr'))} (max |r₁| = {m['max_abs_r1']:.2f}). "
                         "Options: (1) fit AR(1) / ARIMA on the Forecasting page and chart the one-step residuals with "
                         "I-MR, EWMA or CUSUM; (2) use batch means (batch size large enough that batch means are nearly "
                         "uncorrelated); (3) if you monitor the raw data, recalibrate the limits on the ARL₀ calibration "
                         "page under an AR(1) process with the estimated φ instead of independence-based formulas.",
                         "Autocorrelation makes the moving range underestimate σ, so limits are too narrow, and run rules "
                         "derived under independence give many false alarms."),
         charts=["ewma", "cusum", "shewhart"], cc=["imr"], pages=["forecast", "sweep"],
         cites=["2412.14492", "2206.15033"], tags=["autocorr"]),
    Rule("autocorr_multivariate", "preprocess", 1,
         lambda m, r: m["frac_autocorr"] > 0 and not _uni(m),
         lambda m, r: _t("多元数据有自相关：用 VAR / 动态模型残差，或在 VAR(1) 下校准",
                         f"{_names(_cols(r, 'autocorr'))} 有显著自相关。可对各变量拟合 AR 模型（或整体 VAR(1)）后监控残差的 T² / MEWMA；"
                         "或保留原数据，在“ARL₀ 校准”页用 AR(1) 多元过程重新校准 MEWMA / PCA 控制限。若要做根因分析，"
                         "带滞后的因果图能把自相关纳入模型。",
                         "多数多元方法假设观测独立；自相关下按独立公式定的 T² 限会让实际 ARL₀ 远低于 200。",
                         "Multivariate autocorrelation: chart VAR / dynamic-model residuals or calibrate under VAR(1)",
                         f"{_names_en(_cols(r, 'autocorr'))} are autocorrelated. Fit AR models per variable (or a VAR(1)) "
                         "and monitor residual T² / MEWMA, or keep the raw data and recalibrate MEWMA / PCA limits under a "
                         "multivariate AR(1) process on the ARL₀ calibration page. For root-cause work, a causal graph with "
                         "lags builds the autocorrelation into the model.",
                         "Most multivariate methods assume independence; T² limits set that way give an actual ARL₀ far "
                         "below 200 under autocorrelation."),
         charts=["mewma", "pca", "hotelling_t2"], pages=["forecast", "sweep", "msa"],
         cites=["2206.15033", "2602.03004"], tags=["autocorr"]),
    Rule("nonnormal", "preprocess", 1,
         lambda m, r: m["frac_nonnormal_bad"] > 0 and _continuous(m),
         lambda m, r: _t("明显非正态：变换、非参数或自助法控制限",
                         f"{_names(_cols(r, 'normality'))} 明显偏离正态（最大 |偏度| = {m['max_abs_skew']:.2f}，"
                         f"最大超额峰度 = {m['max_abs_kurt']:.2f}）。可选：①Box-Cox 变换后再画图、算能力（“统计分析”页）；"
                         "②用小 λ（0.05–0.1）的 EWMA，它对非正态较稳健；③用自助法 / 经验分位数定控制限，"
                         "或改用无分布方法（KDE、kNN 距离、保形 p 值）；④多元非正态时 T² 的 F / χ² 限不再准确，用模拟校准。",
                         "正态理论下的控制限在偏态 / 厚尾时一侧误报偏多、实际 ARL₀ 低于名义值；用经验分布定限可以纠正。",
                         "Clearly non-normal: transform, go nonparametric or bootstrap the limits",
                         f"{_names_en(_cols(r, 'normality'))} depart clearly from normality (max |skewness| = "
                         f"{m['max_abs_skew']:.2f}, max excess kurtosis = {m['max_abs_kurt']:.2f}). Options: (1) Box-Cox "
                         "transform before charting and capability analysis (Statistical analysis page); (2) EWMA with "
                         "small λ (0.05–0.1), which is fairly robust; (3) bootstrap / empirical-quantile limits or "
                         "distribution-free charts (KDE, kNN distance, conformal p-values); (4) for multivariate data T² "
                         "F / χ² limits are no longer accurate, so calibrate by simulation.",
                         "Normal-theory limits give extra false alarms on one side under skew or heavy tails and an actual "
                         "ARL₀ below nominal; limits from the empirical distribution correct this."),
         charts=["ewma", "kde", "knn"], pages=["analysis", "sweep"],
         cites=["2407.10721", "2512.23602", "2611.23820"], tags=["nonnormal"]),
    Rule("nonnormal_mild", "preprocess", 3,
         lambda m, r: 0 < m["frac_nonnormal"] and m["frac_nonnormal_bad"] == 0 and _continuous(m),
         lambda m, r: _t("轻度偏离正态：先看概率图，影响通常不大",
                         "检验显著但偏度、峰度都不大（常见于样本较大时）。在“统计分析”页看正态概率图；"
                         "单值图可保留，同时用 EWMA 作稳健对照。",
                         "大样本下正态性检验对轻微偏离也会显著，实际影响要看偏度、峰度和尾部。",
                         "Mild non-normality: check the probability plot; usually minor",
                         "The test is significant but skewness and kurtosis are small (typical with large samples). Look at "
                         "the normal probability plot on the Statistical analysis page; keep the individuals chart and add "
                         "an EWMA as a robust check.",
                         "With large samples normality tests flag trivial departures; practical impact depends on the size "
                         "of skewness, kurtosis and the tails."),
         charts=["ewma"], pages=["analysis"], tags=["nonnormal"]),
    Rule("trend_nonstationary", "preprocess", 1,
         lambda m, r: m["frac_trend"] > 0,
         lambda m, r: _t("有趋势或可能不平稳：先确认第一阶段处于稳态",
                         f"{_names(_cols(r, 'stationarity'))} 有趋势 / 漂移或方差变化迹象。第一阶段只取稳定的一段；"
                         "若趋势是工艺固有的（如刀具磨损），在“预测模型”页拟合趋势 / 差分后对残差监控；"
                         "ADF 不能拒绝单位根时，原数据不宜直接画常规控制图。",
                         "控制限的前提是在控过程平稳；用含趋势的数据估计 σ 会使限过宽，且把正常的漂移当作失控。",
                         "Trend or non-stationarity: make sure Phase I is in a steady state",
                         f"{_names_en(_cols(r, 'stationarity'))} show trend / drift or changing variance. Use only a stable "
                         "stretch for Phase I; if the trend is inherent (e.g. tool wear), fit the trend or difference on the "
                         "Forecasting page and monitor residuals; if ADF cannot reject a unit root, do not chart the raw data "
                         "with standard limits.",
                         "Control limits presume a stationary in-control process; estimating σ from trending data widens "
                         "the limits and treats normal drift as out-of-control."),
         charts=["ewma"], pages=["forecast", "cc"], tags=["trend"]),
    Rule("regime_change", "phase", 1,
         lambda m, r: m["frac_changepoint"] > 0,
         lambda m, r: _t("发现可能的阶段性变化：用变化点之前的数据作第一阶段",
                         f"{_names(_cols(r, 'change'))} 在第 {_cp_index(r)} 个点附近有均值变化（最大约 {m['max_shift_sd']:.2f}σ）。查找该时刻的可归因原因；"
                         "若变化前的数据稳定，就以它估计参数，变化后的数据作为第二阶段检验；在“可解释报警”页看变化发生在哪些变量。",
                         "把含阶段变化的数据当作第一阶段，会同时估偏均值和 σ，控制限失去意义。",
                         "Possible regime change: use the data before it as Phase I",
                         f"{_names_en(_cols(r, 'change'))} show a mean change near point {_cp_index(r)} (up to about {m['max_shift_sd']:.2f}σ). Look "
                         "for an assignable cause at that time; if the data before it are stable, estimate the parameters "
                         "there and use the rest as Phase II; the Explainable alarms page shows which variables moved.",
                         "Using data with a regime change as Phase I biases both the mean and σ, so the limits lose their "
                         "meaning."),
         pages=["alarm", "cc"], tags=["change", "phase1"]),
    Rule("collinear_pca", "preprocess", 1,
         lambda m, r: not _uni(m) and (m["log_cond"] > 1.5 or m["max_abs_corr"] > 0.8 or m["rank_deficient"]),
         lambda m, r: _t("高度相关 / 共线：用 PCA 的 T² 与 SPE 监控",
                         f"相关矩阵条件数很大（log₁₀ ≈ {m['log_cond']:.1f}），最大 |r| = {m['max_abs_corr']:.2f}。"
                         f"在“多元与测量系统”页用 PCA 监控：保留约 {m.get('n_pc90') or '?'} 个主成分（解释 90% 方差）画 T²，"
                         "残差空间画 SPE（Q 统计量）；同时检查是否有重复或可由其他列算出的变量。非线性关系明显时可考虑核 PCA。",
                         "共线时协方差矩阵接近奇异，T² 中的逆矩阵被极小特征值放大，小样本下误报与漏报都会变多。",
                         "Strong correlation / collinearity: monitor with PCA T² and SPE",
                         f"The correlation matrix is ill-conditioned (log₁₀ ≈ {m['log_cond']:.1f}), max |r| = "
                         f"{m['max_abs_corr']:.2f}. Use PCA on the Multivariate & MSA page: keep about {m.get('n_pc90') or '?'} "
                         "components (90% of variance) for T² and chart SPE (Q) on the residual space; also check for "
                         "duplicated or derived variables. Consider kernel PCA if relations are clearly nonlinear.",
                         "Near-singular covariance makes the inverse in T² blow up along tiny eigen-directions, increasing "
                         "both false and missed alarms with small samples."),
         charts=["pca", "hotelling_t2"], pages=["msa"], cites=["2412.14492", "2406.13664", "2505.01556"],
         tags=["collinear"]),
    Rule("count_attribute", "preprocess", 1,
         lambda m, r: m["frac_count"] > 0,
         lambda m, r: _t("计数数据：用 C / U 图（过度离散用 Laney U′）",
                         "检测到非负整数的计数列。缺陷数且检验单位固定用 C 图，单位不固定用 U 图；"
                         + ("方差 / 均值 > 1.5，存在过度离散，泊松限过窄，改用 Laney U′ 图。" if m["overdispersed"] else
                            "若方差明显大于均值（过度离散），改用 Laney U′ 图。")
                         + "均值很大时也可按计量型数据处理。",
                         "计数服从（近似）泊松分布，均值小时明显偏态且只取整数，正态理论下的单值图误报率不对。",
                         "Count data: use C / U charts (Laney U′ if overdispersed)",
                         "Non-negative integer counts detected. Use a C chart for defects per constant inspection unit and "
                         "a U chart when the unit size varies; "
                         + ("variance/mean > 1.5 indicates overdispersion, so Poisson limits are too narrow; use Laney U′. "
                            if m["overdispersed"] else "switch to Laney U′ if the variance clearly exceeds the mean. ")
                         + "With large means variables charts are also acceptable.",
                         "Counts are (roughly) Poisson: skewed and integer-valued at small means, so normal-theory "
                         "individuals charts have the wrong false-alarm rate."),
         cc=["c", "u", "laney_u"], pages=["cc"], tags=["count"]),
    Rule("binary_attribute", "preprocess", 1,
         lambda m, r: m["frac_binary"] > 0 or m["frac_proportion"] > 0,
         lambda m, r: _t("二值 / 比例数据：用 P / NP 图",
                         "检测到只取两个值的列或 0–1 之间的比例。合格 / 不合格记录按子组汇总后用 P 图（子组大小可变）或 NP 图（大小固定）；"
                         "比例过度离散时用 Laney P′。",
                         "二项数据的方差由比例决定（p(1−p)/n），不能用正态单值图的移动极差估计。",
                         "Binary / proportion data: use P / NP charts",
                         "Columns with two values or proportions in 0–1 detected. Aggregate pass / fail records by subgroup "
                         "and use a P chart (variable subgroup size) or NP chart (constant size); use Laney P′ if "
                         "proportions are overdispersed.",
                         "Binomial variance is set by the proportion (p(1−p)/n), not by the moving range of an "
                         "individuals chart."),
         cc=["p", "np", "laney_p"], pages=["cc"], tags=["binary"]),
    Rule("low_resolution_msa", "preprocess", 2,
         lambda m, r: m["frac_lowres"] > 0,
         lambda m, r: _t("取值很少：先做测量系统分析",
                         "连续测量只出现少数几个不同取值，通常是量具分辨率不足（可区分类别数 ndc 太小）。"
                         "在“多元与测量系统”页做量具 R&R；分辨率不足时移动极差多为 0 或一个台阶，单值图控制限不可靠。",
                         "测量分辨率低会把过程波动“量化”掉，σ 估计偏差大，控制图出现大量相同点和假报警。",
                         "Few distinct values: run a measurement-system analysis",
                         "A continuous measurement shows only a few distinct values, usually inadequate gauge resolution "
                         "(small number of distinct categories, ndc). Run a gauge R&R on the Multivariate & MSA page; with poor "
                         "resolution moving ranges are mostly 0 or one step and individuals limits are unreliable.",
                         "Low resolution quantises away process variation, biasing σ and producing ties and spurious "
                         "signals."),
         pages=["msa"], tags=["lowres"]),
    Rule("subgroups", "preprocess", 2,
         lambda m, r: m["has_subgroups"],
         lambda m, r: _t("同一时刻有多个观测：按理性子组用 X̄-R / X̄-S 图",
                         f"时间列存在重复，可视为理性子组（子组大小约 {m.get('subgroup_size') or '不等'}）。"
                         "子组大小 ≤ 8 用 X̄-R，较大用 X̄-S；组内标准差估计短期波动，组间变化用于检出均值偏移。",
                         "理性子组把短期（组内）波动与组间变化分开，控制限基于组内 σ，对均值偏移更灵敏。",
                         "Several observations per time: use X̄-R / X̄-S on rational subgroups",
                         f"The time column repeats, so treat the rows as rational subgroups (size about "
                         f"{m.get('subgroup_size') or 'varying'}). Use X̄-R for subgroup size ≤ 8 and X̄-S for larger ones; "
                         "within-subgroup σ captures short-term noise and between-subgroup changes reveal mean shifts.",
                         "Rational subgroups separate short-term (within) variation from between-group change; limits based "
                         "on within-σ are more sensitive to mean shifts."),
         cc=["xbar_r", "xbar_s"], pages=["cc"], tags=["subgroups"]),
    Rule("time_sort", "preprocess", 1,
         lambda m, r: m["time_unsorted"],
         lambda m, r: _t("数据没有按时间排序：先排序",
                         "控制图、自相关和变化点都按行的先后计算。请先按时间列排序后再体检和画图。",
                         "顺序错乱时一切依赖时间的统计量（移动极差、EWMA、ACF）都失去意义。",
                         "Rows are not in time order: sort first",
                         "Control charts, autocorrelation and change points use row order. Sort by the time column, then "
                         "rerun the check and the charts.",
                         "Out-of-order rows make every time-dependent statistic (moving range, EWMA, ACF) meaningless."),
         pages=["data"], tags=["time"]),

    # ------------------------------------------------------------ 对比的控制图
    Rule("bench_univariate", "charts", 1,
         lambda m, r: _uni(m) and _continuous(m),
         lambda m, r: _t("单变量基准：Shewhart、EWMA、CUSUM（加上你的方法）",
                         "建议至少对比：Shewhart 单值图（大偏移灵敏）、EWMA（λ = 0.1 或 0.2，小偏移灵敏）、"
                         "双侧 CUSUM（k = 0.5，针对 1σ 偏移最优）；关心波动变化时加 EWMS。全部先校准到相同 ARL₀，再比较 ARL₁。",
                         "经典结论：小偏移下 EWMA / CUSUM 优于 Shewhart，大偏移下相反；三者覆盖了不同偏移范围，是审稿人期望的基准。",
                         "Univariate benchmarks: Shewhart, EWMA, CUSUM (plus your method)",
                         "Compare at least: Shewhart individuals (sensitive to large shifts), EWMA (λ = 0.1 or 0.2, small "
                         "shifts) and two-sided CUSUM (k = 0.5, optimal for a 1σ shift); add EWMS if variance changes matter. "
                         "Calibrate all to the same ARL₀ before comparing ARL₁.",
                         "Classic result: EWMA / CUSUM beat Shewhart for small shifts and the reverse for large ones; together "
                         "they span the shift range reviewers expect."),
         charts=["shewhart", "ewma", "cusum", "ewma_variance"], cc=["imr"], pages=["sweep", "cc"], tags=["bench"]),
    Rule("bench_multivariate", "charts", 1,
         lambda m, r: not _uni(m) and _continuous(m),
         lambda m, r: _t("多元基准：Hotelling T²、MEWMA、MCUSUM" + ("、PCA" if m["log_cond"] > 1.5 or m["p"] >= 10 else ""),
                         "建议至少对比 Hotelling T²（大偏移）、MEWMA（λ = 0.1，小偏移）、MCUSUM（Crosier）"
                         + ("，并加 PCA（T² + SPE），因为变量较多或高度相关" if m["log_cond"] > 1.5 or m["p"] >= 10 else "")
                         + "；非正态或非线性明显时加 kNN / KDE 等无分布方法。偏移网格建议二维：幅度 δ × 受影响变量数。",
                         "多元比较中只有同时报告小、大偏移和不同稀疏度，才能说明方法的适用范围。",
                         "Multivariate benchmarks: Hotelling T², MEWMA, MCUSUM" + (", PCA" if m["log_cond"] > 1.5 or m["p"] >= 10 else ""),
                         "Compare at least Hotelling T² (large shifts), MEWMA (λ = 0.1, small shifts) and MCUSUM (Crosier)"
                         + (", plus PCA (T² + SPE) since there are many or strongly correlated variables"
                            if m["log_cond"] > 1.5 or m["p"] >= 10 else "")
                         + "; add distribution-free kNN / KDE charts when data are non-normal or nonlinear. Use a 2-D shift "
                         "grid: magnitude δ × number of affected variables.",
                         "Only results over small and large shifts and different sparsity levels establish where a "
                         "multivariate method works."),
         charts=["hotelling_t2", "mewma", "mcusum", "pca", "knn"], pages=["sweep", "msa"],
         cites=["2603.05274", "2611.23820"], tags=["bench"]),
    Rule("localisation", "evaluation", 2,
         lambda m, r: not _uni(m) and m["p"] >= 5,
         lambda m, r: _t("变量较多：报警后做故障定位，并控制误定位",
                         "报警后在“多图对比与故障定位”或“可解释报警”页看哪些变量变化；变量多时注意多重比较——"
                         "定位的错误发现率要单独报告，有真值的模拟里可用 HR@k、误识别概率等指标。",
                         "多流监控中“报警”与“定位”是两个问题，定位若不控制错误率，最坏情况下 FDR 可接近 1。",
                         "Many variables: localise faults after an alarm and control mis-localisation",
                         "After an alarm use the Multi-chart comparison & fault localization or Explainable alarms page to see which "
                         "variables moved. With many variables beware of multiplicity: report the false-discovery rate of "
                         "localisation separately; in simulations with ground truth use HR@k or mis-identification "
                         "probability.",
                         "In multi-stream monitoring detection and localisation are different problems; without error "
                         "control the localisation FDR can approach 1 in the worst case."),
         pages=["cmp", "alarm"], cites=["2501.04130", "2511.03967"], tags=["localise"]),

    # ------------------------------------------------------------ 第一 / 第二阶段
    Rule("phase_label", "phase", 1,
         lambda m, r: m["has_label"] and (m["first_fault"] or 0) > 1,
         lambda m, r: _t(f"按标签划分：第 1–{r['phase1']['end']} 行作第一阶段",
                         f"首个故障在第 {m['first_fault']} 行：用第 1–{r['phase1']['end']} 行估计参数、定控制限（第一阶段），"
                         "其余作为第二阶段；第一阶段内也要先画图确认没有未标注的异常。可留出第一阶段末尾一部分在控数据估计误报率。",
                         "标签给出了真实的故障起点，按它划分可以同时评价误报（故障前）与检测延迟（故障后）。",
                         f"Split by the label: rows 1–{r['phase1']['end']} as Phase I",
                         f"The first fault is at row {m['first_fault']}: estimate parameters and limits on rows "
                         f"1–{r['phase1']['end']} (Phase I) and use the rest as Phase II; chart Phase I first to rule out "
                         "unlabelled anomalies. Hold out the tail of the in-control data to estimate the false-alarm rate.",
                         "The label gives the true fault onset, so you can evaluate both false alarms (before) and detection "
                         "delay (after)."),
         pages=["cc", "cmp"], tags=["phase1"]),
    Rule("phase_label_none", "phase", 1,
         lambda m, r: m["has_label"] and m["first_fault"] == 1,
         lambda m, r: _t("第一行就是故障：没有干净的第一阶段",
                         "标签显示数据一开始就处于故障状态。需要另找一段在控数据（同一工况的历史数据）估计参数，"
                         "或者检查标签的编码（0 / 1 是否反了）。",
                         "没有在控参考数据，任何控制限都无从谈起。",
                         "Faulty from the first row: no clean Phase I",
                         "The label says the data start in a faulty state. Find separate in-control data (history from the "
                         "same operating condition) to estimate the parameters, or check whether the 0 / 1 coding is "
                         "reversed.",
                         "Without in-control reference data no control limit can be justified."),
         pages=["data"], tags=["phase1"]),
    Rule("phase_unlabelled", "phase", 2,
         lambda m, r: not m["has_label"] and m["frac_changepoint"] == 0,
         lambda m, r: _t(f"没有标签：先以第 1–{r['phase1']['end']} 行作试探性第一阶段",
                         f"用前 {r['phase1']['end']} 行画第一阶段控制图，剔除有可归因原因的报警点后重估，直到稳定；"
                         "其余数据作为第二阶段监控。",
                         "无标签时第一阶段的“在控”只能靠回顾性控制图逐步确认（迭代 Phase I）。",
                         f"No label: use rows 1–{r['phase1']['end']} as a tentative Phase I",
                         f"Draw a Phase I chart on the first {r['phase1']['end']} rows, remove alarms with an assignable "
                         "cause and re-estimate until stable; monitor the rest as Phase II.",
                         "Without a label, being in control in Phase I can only be established retrospectively (iterative "
                         "Phase I)."),
         cc=["imr"], pages=["cc"], tags=["phase1"]),
    Rule("phase1_short", "limits", 1,
         lambda m, r: m["phase1_len"] < (100 if _uni(m) else max(100, 10 * m["p"])),
         lambda m, r: _t("第一阶段偏短：考虑估计误差，用自助法或修正的控制限",
                         f"第一阶段只有约 {m['phase1_len']} 个可用观测（建议 ≥ {100 if _uni(m) else max(100, 10 * m['p'])}）。"
                         "按估计参数直接套公式，实际（条件）ARL₀ 会因数据集不同而差很多、通常偏低。可用自助法定限、"
                         "按估计误差修正控制限，或在论文中报告条件 ARL₀ 的分布。",
                         "参数估计误差会让条件 ARL₀ 系统性偏离目标（多元时更明显）。",
                         "Short Phase I: account for estimation error with bootstrap or adjusted limits",
                         f"Phase I has only about {m['phase1_len']} usable observations (aim for ≥ "
                         f"{100 if _uni(m) else max(100, 10 * m['p'])}). Plugging estimates into textbook formulas makes the "
                         "actual (conditional) ARL₀ vary widely between data sets and usually fall short. Use bootstrap "
                         "limits, estimation-adjusted limits, or report the distribution of the conditional ARL₀.",
                         "Parameter-estimation error shifts the conditional ARL₀ away from target, more so for "
                         "multivariate charts."),
         pages=["sweep"], cites=["2611.23820", "2407.10721"], tags=["phase1", "limits"]),

    # ------------------------------------------------------------ 控制限
    Rule("limits_calibrate", "limits", 1,
         lambda m, r: True,
         lambda m, r: _t(f"控制限：统一校准到 ARL₀ = {TARGET_ARL0['univariate'] if _uni(m) else TARGET_ARL0['multivariate']}",
                         f"{'单变量' if _uni(m) else '多元'}比较的常用目标是 ARL₀ = "
                         f"{TARGET_ARL0['univariate'] if _uni(m) else TARGET_ARL0['multivariate']}"
                         f"{'（相当于 3σ Shewhart 的误报率 0.27%）' if _uni(m) else ''}。在第一阶段估计的分布上用模拟（数据接近正态时）"
                         "或自助法（非正态 / 有自相关时按块抽样）校准每张图的控制限 h，使各方法 ARL₀ 相同后再比较 ARL₁。"
                         "过程工程类论文常用固定 α（如 99% 限），与 ARL₀ 定限的“误报”不能直接比较。",
                         "只有在相同 ARL₀ 下比较 ARL₁ 才公平；固定检出率而不固定误报率会高估方法优势。",
                         f"Limits: calibrate everything to ARL₀ = {TARGET_ARL0['univariate'] if _uni(m) else TARGET_ARL0['multivariate']}",
                         f"A common target for {'univariate' if _uni(m) else 'multivariate'} comparisons is ARL₀ = "
                         f"{TARGET_ARL0['univariate'] if _uni(m) else TARGET_ARL0['multivariate']}"
                         f"{' (the false-alarm rate 0.27% of a 3σ Shewhart chart)' if _uni(m) else ''}. Calibrate each "
                         "chart's limit h on the distribution estimated from Phase I, by simulation (near-normal data) or "
                         "bootstrap (block resampling for non-normal / autocorrelated data), so all methods share the same "
                         "ARL₀, then compare ARL₁. Process-engineering papers often use a fixed α (e.g. 99% limits), which "
                         "is not comparable with ARL₀-based false alarms.",
                         "ARL₁ comparisons are only fair at equal ARL₀; comparing detection rates without fixing the "
                         "false-alarm rate overstates a method's advantage."),
         pages=["sweep"], cites=["2602.03004", "2407.10721"], tags=["limits"]),

    # ------------------------------------------------------------ 评价
    Rule("eval_simulation", "evaluation", 2,
         lambda m, r: True,
         lambda m, r: _t("模拟评价：ARL₁ / SDRL（零状态）与 CED（稳态）",
                         "以第一阶段估计的过程为基础做蒙特卡洛：报告各偏移下的 ARL₁ 与 SDRL（零状态，故障从第 1 点开始），"
                         "以及故障在 τ > 1 时的条件检测延迟 CED（稳态，更接近实际）；偏移以 σ 为单位并注明，"
                         "多元时扫描“幅度 × 受影响变量数”；每个设置给出蒙特卡洛标准误。",
                         "ARL₁ 小 = 检测延迟短；SDRL 反映检出时间是否稳定；CED 避免 EWMA / CUSUM 零状态下的过度乐观。",
                         "Simulation: ARL₁ / SDRL (zero-state) and CED (steady-state)",
                         "Run Monte Carlo on the process estimated from Phase I: report ARL₁ and SDRL per shift (zero-state, "
                         "fault from point 1) and the conditional expected delay CED for τ > 1 (steady-state, closer to "
                         "practice); state shift units (σ) and, for multivariate data, sweep magnitude × number of affected "
                         "variables; give Monte Carlo standard errors.",
                         "Smaller ARL₁ means shorter detection delay; SDRL shows how stable detection times are; CED avoids "
                         "the zero-state optimism of EWMA / CUSUM."),
         pages=["sweep", "sim"], cites=["2603.05274"], tags=["eval"]),
    Rule("eval_labelled", "evaluation", 1,
         lambda m, r: m["has_label"] and m["fault_rate"] > 0,
         lambda m, r: _t("有标签的实证评价：检测延迟、误报率、漏检",
                         "在第二阶段上报告：首个故障后的检测延迟（点数或时间）、故障前的误报次数 / 误报率、"
                         "故障段是否被检出（检出率），多段故障分别统计；控制限先在第一阶段上按相同 ARL₀（或相同误报率）定好。"
                         "实证数据通常只有一条序列，结果没有重复，需要谨慎表述。",
                         "实证数据上没有 ARL 可算，检测延迟与误报是最直接、可复核的指标；固定误报水平后比较才公平。",
                         "Labelled empirical evaluation: detection delay, false-alarm rate, missed detection",
                         "On Phase II report the detection delay after the first fault (points or time), false alarms / "
                         "false-alarm rate before it, and whether each fault episode is detected; set all limits on Phase I "
                         "at the same ARL₀ (or false-alarm rate) first. Empirical data usually give one series without "
                         "replication, so word conclusions cautiously.",
                         "ARL cannot be computed on one empirical series; detection delay and false alarms are the most "
                         "direct and checkable measures, and comparisons are fair only at a fixed false-alarm level."),
         pages=["cmp", "cc"], cites=["2602.03004"], tags=["eval"]),
    Rule("root_cause", "evaluation", 2,
         lambda m, r: not _uni(m) and m["has_label"] and m["fault_rate"] > 0,
         lambda m, r: _t("报警后的根因分析：贡献图之外考虑传播结构",
                         "多元故障报警后，贡献最大的变量不一定是根因（下游症状变量常排在前面）。可在“可解释报警”页看贡献与变化时间先后；"
                         "若知道（或能估计）变量间的因果图，用“因果数据集”页生成带根因标签的模拟数据检验定位方法。",
                         "贡献图有拖尾效应；利用因果 / 传播结构是近期文献修正根因误判的共同方向。",
                         "After an alarm: root-cause analysis beyond contribution plots",
                         "The largest contributor after a multivariate alarm is not necessarily the root cause (downstream "
                         "symptom variables often rank first). Use the Explainable alarms page for contributions and timing; "
                         "if a causal graph is known or can be estimated, simulate data with root-cause labels on the Causal "
                         "datasets page to test localisation.",
                         "Contribution plots smear; exploiting causal / propagation structure is the common fix in recent "
                         "work."),
         pages=["alarm"], cites=["2206.15033", "2406.13664", "2602.03004"], tags=["rootcause"]),
]

RULE_INDEX = {r.id: r for r in RULES}


def evaluate(res: Dict[str, Any], lang_both: bool = True) -> List[Dict[str, Any]]:
    """对一份体检结果运行全部规则，返回触发的建议（按类别、优先级排序）。"""
    m = res["meta"]
    titles = chart_titles()
    out = []
    order = list(CATEGORIES)
    for rule in RULES:
        try:
            if not rule.when(m, res):
                continue
            text = rule.text(m, res)
        except (KeyError, TypeError, ValueError, ZeroDivisionError):
            continue
        charts = [{"key": k, "title": titles.get(k, k)} for k in rule.charts if not titles or k in titles]
        cc = [{"key": k, "title": CC_CHARTS[k][0], "title_en": CC_CHARTS[k][1]} for k in rule.cc if k in CC_CHARTS]
        out.append({"id": rule.id, "category": rule.category,
                    "category_name": {"zh": CATEGORIES[rule.category][0], "en": CATEGORIES[rule.category][1]},
                    "priority": rule.priority, "layer": "rules", **text,
                    "charts": charts, "cc_charts": cc,
                    "pages": [{"key": p, "zh": PAGE_NAMES[p][0], "en": PAGE_NAMES[p][1]} for p in rule.pages if p in PAGE_NAMES],
                    "cite_ids": list(rule.cites), "cites": resolve(rule.cites), "tags": list(rule.tags)})
    out.sort(key=lambda a: (order.index(a["category"]), a["priority"]))
    return out


def rule_title(rid: str, res: Dict[str, Any]) -> Dict[str, str]:
    """规则的标题（不论是否触发；文字里的数字按这份体检结果填）。"""
    rule = RULE_INDEX.get(rid)
    if rule is None:
        return {"zh": rid, "en": rid}
    try:
        t = rule.text(res["meta"], res)
        return {"zh": t["zh"]["title"], "en": t["en"]["title"]}
    except (KeyError, TypeError, ValueError, ZeroDivisionError):
        return {"zh": rid, "en": rid}


def plan(res: Dict[str, Any], recs: List[Dict[str, Any]]) -> Dict[str, Any]:
    """把建议汇总成一张简表：第一阶段、ARL₀ 目标、基准图、评价指标。"""
    m = res["meta"]
    uni = m["p"] == 1
    charts: List[str] = []
    for a in recs:
        if a["category"] in ("charts", "preprocess"):
            for c in a["charts"]:
                if c["key"] not in charts:
                    charts.append(c["key"])
    cc: List[str] = []
    for a in recs:
        for c in a["cc_charts"]:
            if c["key"] not in cc:
                cc.append(c["key"])
    return {"phase1": [1, res["phase1"]["end"]], "phase1_source": res["phase1"]["source"],
            "phase2": [res["phase1"]["end"] + 1, res["n_rows"]] if res["phase1"]["end"] < res["n_rows"] else None,
            "target_arl0": TARGET_ARL0["univariate" if uni else "multivariate"],
            "benchmarks": charts, "cc_charts": cc,
            "metrics": (["detection_delay", "false_alarm_rate", "missed_detection"] if m["has_label"] and m["fault_rate"] > 0
                        else []) + ["ARL1", "SDRL", "CED"]}


def catalog() -> List[Dict[str, Any]]:
    """规则清单（编号、类别、优先级、引用的知识卡），供文档与界面显示。"""
    return [{"id": r.id, "category": r.category, "priority": r.priority, "charts": r.charts, "cc_charts": r.cc,
             "pages": r.pages, "cite_ids": r.cites, "tags": r.tags} for r in RULES]
