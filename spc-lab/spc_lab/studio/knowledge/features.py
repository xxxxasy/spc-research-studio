"""从卡片头信息或正文抽取结构化特征（控制图、数据类型、故障、ARL₀、重复次数、维数等）。"""
from __future__ import annotations

import re

from collections import OrderedDict
from typing import Any, Dict, List, Optional, Tuple

from ._base import section_key


# ====================================================================== 结构化特征（从头信息或正文抽取）
# 键 → (显示名, 正则, 方法族, 控制台图库键)
CHARTS: "OrderedDict[str, Tuple[str, str, str, Optional[str]]]" = OrderedDict([
    ("hotelling_t2", ("Hotelling T²", r"Hotelling|T\s*²|T\^\{?2\}?|\bT2\b", "classical_multivariate", "hotelling_t2")),
    ("mewma", ("MEWMA", r"MEWMA", "classical_multivariate", "mewma")),
    ("mcusum", ("MCUSUM", r"MCUSUM|\bMC1\b|Crosier|Sum-CUSUM", "classical_multivariate", "mcusum")),
    # EWMA / CUSUM：大小写都认（EWMA、ewma、Ewma 图），也认中英文全称；前面紧挨字母的（MEWMA、MCUSUM、AEWMA）不算
    ("ewma", ("EWMA", r"(?<![A-Za-z\-])[Ee][Ww][Mm][Aa](?:s(?![A-Za-z]))?(?![A-Za-z])|指数加权移动平均|指数加权滑动平均|"
                      r"[Ee]xponentially[\s\-]+[Ww]eighted[\s\-]+[Mm]oving[\s\-]+[Aa]verage", "classical_univariate", "ewma")),
    ("cusum", ("CUSUM", r"(?<![A-Za-z\-])(?:CUSUM|[Cc]usum)(?:s(?![A-Za-z]))?(?![A-Za-z])|累积和控制图|累积和图|累计和控制图|"
                        r"[Cc]umulative[\s\-]+[Ss]um", "classical_univariate", "cusum")),
    ("shewhart", ("Shewhart", r"Shewhart|I-MR|单值图|X̄", "classical_univariate", "shewhart")),
    ("glr", ("GLR", r"\bGLR\b|广义似然比", "classical_univariate", "glr_mean")),
    ("sr", ("Shiryaev–Roberts", r"Shiryaev|\bSR\s*(?:图|统计量|chart|procedure)", "classical_univariate", None)),
    ("pca", ("PCA", r"\bM?F?PCA\b|主成分|\bPCA-", "latent_variable", "pca")),
    ("kpca", ("核 PCA", r"核\s*PCA|[Kk]ernel\s*PCA|\bKPCA\b|K-MSPC|核 MSPC", "latent_variable", "kernel_pca")),
    ("pls", ("PLS", r"\bPLS\b|偏最小二乘", "latent_variable", None)),
    ("knn", ("kNN", r"\bk\s*-?NN\b|k 近邻|k-nearest", "nonparametric", "knn")),
    ("kde", ("KDE", r"\bKDE\b|核密度", "nonparametric", "kde")),
    ("conformal", ("保形 / Conformal", r"[Cc]onformal|保形", "nonparametric", None)),
    ("copula", ("Copula", r"[Cc]opula|C_n|\$C_n\$", "nonparametric", None)),
    ("tree_ensemble", ("树 / 随机森林", r"随机森林|[Rr]andom [Ff]orest|树集成|[Tt]ree [Ee]nsemble", "nonparametric", "rf_contrast")),
    ("svdd", ("SVDD", r"\bSVDD\b|\bOCSVM\b|[Oo]ne-[Cc]lass SVM|一类支持向量", "ml_deep", "svdd")),
    ("isolation_forest", ("孤立森林", r"iForest|[Ii]solation [Ff]orest|孤立森林", "ml_deep", "isolation_forest")),
    ("autoencoder", ("自编码器", r"[Aa]uto-?encoder|自编码|\bC?V?AE\b|LSTM-AE|LSTM-VAE", "ml_deep", "autoencoder")),
    ("graph_nn", ("图神经网络", r"\bGCN\b|\bGAE\b|图自编码|[Gg]raph [Aa]utoencoder|DGSTAE|KDGCN", "ml_deep", None)),
    ("multiple_testing", ("多重检验 / BH", r"e-d-BH|\bBH\b|Benjamini|FDR 控制|MD-FDR", "multi_stream", None)),
])
FAMILIES = {"classical_univariate": ("经典单变量图", "classical univariate charts"),
            "classical_multivariate": ("经典多元图", "classical multivariate charts"),
            "latent_variable": ("潜变量（PCA 类）", "latent-variable (PCA-type)"),
            "nonparametric": ("非参数 / 无分布", "nonparametric / distribution-free"),
            "ml_deep": ("机器学习 / 深度模型", "machine / deep learning"),
            "multi_stream": ("多流定位 / 多重检验", "multi-stream localisation / multiple testing")}

DATA_TYPES = OrderedDict([("profile", "轮廓"), ("multi_stream", "多流"), ("high_dim", "高维"),
                          ("multivariate", "多元"), ("univariate", "单变量"), ("unknown", "未说明")])
DATASETS = OrderedDict([
    ("TEP", ("Tennessee Eastman（TEP）", r"Tennessee|\bTEP\b|田纳西")),
    ("SWaT", ("SWaT", r"\bSWaT\b")), ("WADI", ("WADI", r"\bWADI\b")), ("SMAP", ("SMAP", r"\bSMAP\b")),
    ("MSL", ("MSL", r"\bMSL\b")), ("SECOM", ("SECOM 半导体", r"\bSECOM\b")),
    ("CWRU", ("CWRU 轴承", r"\bCWRU\b")), ("Kaggle-production", ("Kaggle production-quality", r"production-quality")),
    ("water-quality", ("水质数据", r"水质|[Ww]ater quality")), ("thermostat", ("恒温器数据", r"恒温器|thermostat")),
])
FAULT_TYPES = OrderedDict([
    ("mean_shift", ("均值偏移", r"均值偏移|均值变化|均值漂移|[Mm]ean shifts?|shifts? in (?:the )?mean|μ\s*=|\\mu=")),
    ("variance", ("方差 / 尺度变化", r"方差|尺度|[Ss]cale|波动增大|标准差增大")),
    ("covariance", ("相关 / 协方差 / 依赖变化", r"协方差|相关(?:系数|结构|反转)|依赖(?:反转|减弱|变化|结构)|精度矩阵|增加边|删除边")),
    ("drift", ("漂移 / 趋势", r"漂移|[Dd]rift|趋势")),
    ("sparse", ("稀疏偏移（部分变量）", r"稀疏|变化块数|n_\{el\}|\d+\s*(?:或|or)\s*\d+\s*条(?:流)?|条流.{0,8}变化")),
    ("distribution", ("分布形状 / 尾部变化", r"尾部|形状|[Ss]hape|分布变化")),
    ("profile_shape", ("轮廓形状变化", r"失控函数|轮廓.{0,4}变化")),
    ("sensor", ("测量型 / 传感器故障", r"测量型|传感器故障|[Ss]ensor fault")),
    ("propagate", ("沿因果结构传播", r"干预型|传播")),
    ("tep_faults", ("TEP 故障集", r"IDV|故障\s*\d+\s*[、，,–-]")),
])
LIMIT_METHODS = OrderedDict([
    ("bootstrap", ("自助法（bootstrap）", r"bootstrap|自助")), ("permutation", ("置换 p 值", r"置换|[Pp]ermutation|Pesarin")),
    ("monte_carlo", ("蒙特卡洛 / 模拟校准", r"蒙特卡洛|Monte Carlo|(?<!不是)(?<!不需要)模拟校准|mc_bisect|在控序列估计")),
    ("kde_quantile", ("KDE 分位数", r"KDE|核密度")), ("f_dist", ("F 分布", r"F 分布|F_\{|F_\\alpha|F_\{h")),
    ("chi2", ("卡方近似", r"卡方|χ²|\\chi")), ("conformal", ("保形分位数", r"保形|[Cc]onformal")),
    ("constant_threshold", ("解析常数阈值", r"阈值是常数|常数阈值|解析下界|\\log\(d/\\alpha\)|K/\\alpha|1/\\alpha")),
    ("empirical_quantile", ("经验分位数 / 百分位", r"百分位|分位数")),
])
PHASE1 = OrderedDict([
    ("estimation_effect", ("报告估计误差 / 条件 ARL₀", r"条件\s*ARL|估计不确定|估计误差|估计效应|Phase I 样本(?:量|小)")),
    ("bootstrap", ("第一阶段自助重抽样", r"bootstrap|自助")), ("robust", ("稳健估计", r"稳健|[Rr]obust")),
    ("iterative", ("迭代剔除再估计", r"迭代|再估计|重估")),
    ("train_tune_split", ("训练 / 调参集划分", r"训练集|调参集|训练/测试|对半分")),
    ("cleaning", ("先清洗异常点", r"去掉极端值|清洗|去掉检出点")),
    ("known_params", ("参数视为已知", r"参数已知|已知参数|[Kk]nown parameter")),
])
METRICS = OrderedDict([
    ("ARL1", ("ARL₁", r"ARL₁|ARL_1|ARL1|失控 ARL|ARL 随")), ("SDRL", ("SDRL", r"SDRL")), ("CED", ("CED", r"\bCED\b")),
    ("FDR", ("FDR（错误发现率 / 检测率）", r"\bFDR\b")), ("FAR", ("FAR（虚警率）", r"\bFAR\b|虚警率")),
    ("F1", ("F1", r"\bF1\b")), ("HR@k", ("HR@k", r"HR@")), ("delay", ("检测延迟", r"延迟|[Dd]elay")),
])
SHIFT_UNITS = OrderedDict([
    ("sigma", ("σ 倍数", r"σ|\\sigma|标准差倍")), ("mahalanobis", ("马氏距离 / 非中心参数", r"马氏|非中心|[Nn]oncentrality")),
    ("snr", ("信噪比 SNR", r"信噪比|SNR")), ("severity", ("严重度等级", r"严重度|\bSL\b")),
])

ARL0_RE = re.compile(r"ARL(?:₀|_?0|_\{0\}|\s*\(0\))?\s*(?:目标)?\s*(?:≈|=|≥|:|：|为|取)\s*\$?\s*(\d{2,6})"
                     r"((?:\s*(?:[、,，/]|和|或|and)\s*\d{2,6})*)")
ARL0_ALT_RE = re.compile(r"目标\s*ARL(?:₀|_?0)?\s*(?:≈|=|为)?\s*(\d{2,6})")
ALPHA_RE = re.compile(r"99\s*%|95\s*%|α\s*=\s*0\.\d+|\\alpha\s*=\s*0\.\d+|显著性水平\s*0\.\d+|百分位|固定\s*α")
GRID_RE = re.compile(r"(?:δ|\\delta|偏移|SNR|SL|严重度|[Ss]hifts?|n_\{el\}|μ|\\mu)[^。\n]{0,24}?(?:∈|\\in|=|\sin)\s*\\?\{([^{}]{1,80}?)\\?\}")
_INT = r"(\d{1,3}(?:,\d{3})+|\d+)"
REPL_RES = [re.compile(_INT + r"\s*次(?:配对)?(?:重复|运行|模拟|bootstrap)"),
            re.compile(r"(?:重复|replications?)[^。\n]{0,30}?(?<![\d.])" + _INT + r"(?![\d.])\s*次?"),
            re.compile(_INT + r"\s*条(?:样本)?路径"),
            re.compile(_INT + r"\s*(?:independent\s+)?(?:replications|repetitions|replicates|simulation runs|Monte Carlo runs)")]
DIM_RES = [re.compile(r"(\d{1,5})\s*维"), re.compile(r"\$?\b[pdK]\s*=\s*(\d{1,5})\b"),
           re.compile(r"(\d{1,5})\s*个[\u4e00-\u9fff]{0,3}(?:变量|传感器|单元)"), re.compile(r"(\d{1,5})\s*条(?:独立)?(?:高斯)?流")]


def _hits(text: str, table: "OrderedDict[str, Tuple]") -> List[str]:
    return [k for k, v in table.items() if re.search(v[1], text)]


def canonical_chart(name: str) -> Optional[str]:
    for k, v in CHARTS.items():
        if k == name or re.search(v[1], name):
            return k
    return None


def _num_list(m_first: str, rest: str) -> List[int]:
    out = [int(m_first)]
    out += [int(x) for x in re.findall(r"\d{2,6}", rest or "")]
    return out


def extract_arl0(text: str) -> List[int]:
    vals: List[int] = []
    for m in ARL0_RE.finditer(text):
        # 不要 ARL₁ 之类：正则只认 ₀ / 0 / 无下标
        vals += _num_list(m.group(1), m.group(2))
    for m in ARL0_ALT_RE.finditer(text):
        vals.append(int(m.group(1)))
    ok = [v for v in vals if 20 <= v <= 100000]
    return sorted(set(ok))


def extract_replications(text: str) -> Optional[int]:
    best = None
    for rx in REPL_RES:
        for m in rx.finditer(text):
            try:
                v = int(m.group(1).replace(",", ""))
            except ValueError:
                continue
            if 10 <= v <= 10_000_000 and (best is None or v > best):
                best = v
    return best


def extract_dimension(text: str) -> Optional[int]:
    for rx in DIM_RES:
        m = rx.search(text)
        if m:
            v = int(m.group(1))
            if 1 <= v <= 100000:
                return v
    return None


def _data_type(text: str, dim: Optional[int]) -> str:
    if re.search(r"轮廓|[Pp]rofile", text):
        return "profile"
    if re.search(r"多流|multi-stream|多条流|\d+\s*条(?:独立)?(?:高斯)?流", text):
        return "multi_stream"
    if re.search(r"高维|high-dim|[Hh]igh[- ]dimensional", text) or (dim or 0) >= 50:
        return "high_dim"
    if re.search(r"多元|多变量|[Mm]ultivariate|\d+\s*维|传感器", text) or (dim or 0) > 1:
        return "multivariate"
    if re.search(r"单变量|[Uu]nivariate", text):
        return "univariate"
    return "unknown"


def _autocorr(text: str) -> str:
    if re.search(r"时间独立|时间上独立|(?:ε|\\varepsilon)[^。\n]{0,30}独立|观测独立|独立同分布|i\.i\.d|假设[^。\n]{0,12}独立|自相关[^。\n]{0,14}(?:未来工作|未处理|不考虑|留作)|不考虑自相关", text):
        return "no"
    if re.search(r"有自相关|自相关（|含滞后|滞后|时间序列|动态|AR\(1\)|VAR\(", text):
        return "yes"
    return "unknown"


def _nonnormal(text: str) -> bool:
    return bool(re.search(r"非正态|不假设正态|重尾|偏态|[Nn]on-?normal|[Nn]onparametric|非参数|无分布|分布自由|[Dd]istribution-free", text))


def _str_items(v: Any, limit: int = 30, size: int = 120) -> List[str]:
    if isinstance(v, str):
        v = [x for x in re.split(r"[;,，、；\n]+", v) if x.strip()]
    if not isinstance(v, (list, tuple)):
        return []
    out = []
    for x in v[:limit]:
        if isinstance(x, (int, float)) and not isinstance(x, bool):
            x = str(x)
        if isinstance(x, str) and x.strip():
            out.append(" ".join(x.split())[:size])
    return list(dict.fromkeys(out))


def _baselines_from_text(text: str) -> List[str]:
    """“对比：A、B（…）、C”这样的句子里的方法名。"""
    names: List[str] = []
    segs = [m.group(1) for m in re.finditer(r"(?:对比|比较|对照组|基线|[Bb]aselines?)[^：:\n]{0,12}[：:]([^。\n]{1,300})", text)]
    segs += [m.group(1) for m in re.finditer(r"对比\s*([A-Z][^。；;\n]{1,250})", text)]
    for seg in segs:
        seg = re.sub(r"（[^）]*）|\([^)]*\)", "", seg)
        for part in re.split(r"[、,，;；]|以及|和(?=[A-Z])", seg):
            p = part.strip(" .：:；;")
            if not 1 < len(p) <= 40 or re.search(r"文中未说明|没有|无$|本文|[$=]|\d\s*次|^\d", p):
                continue
            if canonical_chart(p) or re.search(r"[A-Z]", p) or re.search(r"(?:图|法|模型|统计量|检验)$", p):
                names.append(p)
    return list(dict.fromkeys(names))[:20]


def features(card: Dict[str, Any]) -> Dict[str, Any]:
    """一张卡片的结构化特征：头信息里有的用头信息，没有的从正文按规则抽取。"""
    f = card.get("front") or {}
    secs = card.get("sections") or {}

    def sec(*keys: str) -> str:
        return "\n".join(v for k, v in secs.items() if section_key(k) in keys)

    full = "\n".join(secs.values())
    ds_text = sec("data_structure") + "\n" + " ".join(_str_items(f.get("topics"))) + "\n" + str(f.get("title", ""))
    lim_sim = sec("limits", "simulation")
    sim_emp = sec("simulation", "empirical")

    dim = f.get("dimension")
    try:
        dim = int(str(dim).split()[0]) if dim not in (None, "") else None
    except ValueError:
        dim = None
    if dim is None:
        dim = extract_dimension(sec("data_structure") or full)

    dtype = str(f.get("data_type") or "").strip()
    if dtype not in DATA_TYPES or dtype == "unknown":
        dtype = _data_type(ds_text, dim)

    ac = str(f.get("autocorrelation") or "").strip().lower()
    if ac not in ("yes", "no"):
        ac = _autocorr(sec("data_structure") or full)
    nn = f.get("nonnormal")
    nonnormal = (nn is True or str(nn).lower() in ("yes", "true")) if nn not in (None, "") else _nonnormal(ds_text)

    charts_raw = _str_items(f.get("charts"))
    charts = [c for c in (canonical_chart(x) for x in charts_raw) if c]
    if not charts:   # 方法段里没有写到控制图名时，再在全文里找（规则提取的卡片常常没有切出方法段）
        charts = _hits(sec("method", "innovation") or "", CHARTS) or _hits(full or "", CHARTS)
    bl_raw = _str_items(f.get("baselines")) or _baselines_from_text(sim_emp)
    baselines = []
    for b in bl_raw:
        k = canonical_chart(b)
        baselines.append(k or b)
    baselines = list(dict.fromkeys(baselines))

    arl0 = [int(x) for x in (f.get("arl0") or []) if isinstance(x, (int, float)) and 20 <= x <= 100000] \
        if isinstance(f.get("arl0"), list) else []
    if not arl0:
        arl0 = extract_arl0(lim_sim)
    lim_text = sec("limits")
    style = _str_items(f.get("limit_style"))
    if not style:
        style = (["arl0"] if arl0 else []) + (["alpha"] if ALPHA_RE.search(lim_text) else [])
    lm = [x for x in _str_items(f.get("limit_methods")) if x in LIMIT_METHODS] or _hits(lim_text, LIMIT_METHODS)

    grids = _str_items(f.get("shift_grid")) or ["{" + g.strip() + "}" for g in GRID_RE.findall(sim_emp)][:6]
    units = [x for x in _str_items(f.get("shift_units")) if x in SHIFT_UNITS] or _hits(sec("simulation"), SHIFT_UNITS)
    faults = [x for x in _str_items(f.get("fault_types")) if x in FAULT_TYPES] or _hits(sim_emp, FAULT_TYPES)
    grid2d = "sparse" in faults and bool(grids or re.search(r"幅度|严重度|偏移", sec("simulation")))

    rep = f.get("replications")
    if isinstance(rep, str):
        rep = extract_replications(rep) if re.search(r"\d", rep) else None
    elif not isinstance(rep, (int, float)) or isinstance(rep, bool):
        rep = None
    if rep is None:
        rep = extract_replications(sec("simulation", "limits"))
    sim = sec("simulation")
    has_sim = bool(sim) and not re.match(r"^\s*(?:没有|无)(?:蒙特卡洛|模拟)", sim)
    rep_unstated = has_sim and rep is None

    metrics = [x for x in _str_items(f.get("metrics")) if x in METRICS] or _hits(sim_emp, METRICS)
    ds_raw = _str_items(f.get("datasets"))
    datasets = []
    for d in ds_raw:
        k = next((key for key, v in DATASETS.items() if key == d or re.search(v[1], d)), None)
        datasets.append(k or d)
    if not ds_raw:
        datasets = _hits(sec("empirical", "data_structure"), DATASETS)
    datasets = list(dict.fromkeys(datasets))
    phase1 = [x for x in _str_items(f.get("phase1")) if x in PHASE1] or _hits(sec("limits", "empirical", "method", "simulation"), PHASE1)

    code = str(f.get("code_available") or "").strip().lower()
    code = "yes" if code.startswith("yes") else ("no" if code.startswith("no") else "unknown")
    topics = _str_items(f.get("topics"))
    localisation = any(t in ("fault-localization", "root-cause-localization", "causal-rca", "fault-diagnosis")
                       for t in topics) or bool(re.search(r"定位|根因", sec("problem", "innovation")))
    fams = list(dict.fromkeys(CHARTS[c][2] for c in charts if c in CHARTS))
    lib = list(dict.fromkeys(CHARTS[c][3] for c in charts + [b for b in baselines if b in CHARTS]
                             if c in CHARTS and CHARTS[c][3]))
    return {"data_type": dtype, "dimension": dim, "autocorrelation": ac, "nonnormal": bool(nonnormal),
            "charts": charts, "families": fams, "baselines": baselines, "library_charts": lib,
            "arl0": arl0, "limit_style": style, "limit_methods": lm, "shift_grid": grids, "shift_units": units,
            "fault_types": faults, "grid2d": grid2d, "replications": rep, "replications_unstated": rep_unstated,
            "metrics": metrics, "datasets": datasets, "phase1": phase1, "code_available": code,
            "topics": topics, "localisation": localisation, "has_simulation": has_sim}
