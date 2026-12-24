"""经典（Shewhart 型）控制图：计量型 I-MR、MR、X̄-R、X̄-S、Z-MR，计数型 P、NP、U、C、Laney P′/U′，
以及运行图、帕累托图和 8 条判异规则。

约定按 Montgomery《统计质量控制导论》：
  - 控制限为中心线 ± 3σ（σ 为所画统计量的标准差）；下限小于 0 的计数型、离散型统计量截为 0。
  - 单值图 σ = MR̄ / d₂(2)；X̄-R 图默认 Rbar 法、X̄-S 图默认 Sbar 法，也可选合并标准差。
    子组大小不等时按无偏加权公式（Rbar：fᵢ = d₂²/d₃²；Sbar：hᵢ = c₄²/(1−c₄²)；见 sigma.py）。
  - 子组大小不等时，Xbar、R、S、P、U 图的控制限逐点计算。
  - 可以只用前 m 个点（子组）估计参数（第一阶段），其余点按这组控制限监控（第二阶段）；
    也可以直接给出已知（历史或标准给定）的均值和标准差。
  - exclude：剔除的点（下标从 0 数）照样画出、照样判异，但不参与估计控制限（“从计算中省略”）；
    单值图里与被剔除点相邻的移动极差也不参与 MR̄。
  - 判异规则可以自选、可以改参数（见 runrules.py）；改了规则 1 的 k 时控制限画在中心线 ± kσ。
每张图返回若干"面板"（如 Xbar 与 R），每个面板逐点给出统计量、中心线、上下控制限和触发的规则。
"""
from __future__ import annotations

import math
from collections import OrderedDict
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from ._util import StatsError, r
from .constants import TABLE_MAX, c4, d2, d3 as _const_d3
from .dist import norm_cdf, norm_sf
from . import runrules as RR
from .sigma import d3 as _d3_any, sigma_pooled, sigma_rbar, sigma_sbar

MAX_POINTS = 5000

# 判异规则（Nelson 1984 的 8 项检验，默认参数）
TESTS = OrderedDict((t, dict(zip(("zh", "en"), RR.describe(t)))) for t in RR.RULE_DEFAULTS)
RULE_SETS = RR.PRESETS
DISPERSION_TESTS = (1, 2, 3, 4)    # 极差、标准差、计数型图只做前 4 项：西方电气预设在这些图上只剩规则 1、2

CHARTS = OrderedDict([
    ("imr", {"zh": "I-MR 图（单值-移动极差）", "en": "I-MR chart", "kind": "variable"}),
    ("mr", {"zh": "MR 图（移动极差）", "en": "MR chart", "kind": "variable"}),
    ("xbar_r", {"zh": "X̄-R 图（均值-极差）", "en": "X̄-R chart", "kind": "subgroup"}),
    ("xbar_s", {"zh": "X̄-S 图（均值-标准差）", "en": "X̄-S chart", "kind": "subgroup"}),
    ("zmr", {"zh": "Z-MR 图（标准化单值，多品种短批次）", "en": "Z-MR chart", "kind": "variable"}),
    ("p", {"zh": "P 图（不合格品率）", "en": "P chart", "kind": "attribute"}),
    ("np", {"zh": "NP 图（不合格品数）", "en": "NP chart", "kind": "attribute"}),
    ("u", {"zh": "U 图（单位缺陷数）", "en": "U chart", "kind": "attribute"}),
    ("c", {"zh": "C 图（缺陷数）", "en": "C chart", "kind": "attribute"}),
    ("laney_p", {"zh": "Laney P′ 图（过度离散的不合格品率）", "en": "Laney P′ chart", "kind": "attribute"}),
    ("laney_u", {"zh": "Laney U′ 图（过度离散的单位缺陷数）", "en": "Laney U′ chart", "kind": "attribute"}),
    ("ewma", {"zh": "EWMA 图（指数加权移动平均）", "en": "EWMA chart", "kind": "timeweighted"}),
    ("cusum", {"zh": "CUSUM 图（表格累积和）", "en": "CUSUM chart (tabular)", "kind": "timeweighted"}),
    ("ma", {"zh": "MA 图（移动平均）", "en": "Moving average chart", "kind": "timeweighted"}),
    ("imr_r", {"zh": "I-MR-R 图（组间/组内）", "en": "I-MR-R chart (between/within)", "kind": "subgroup"}),
    ("imr_s", {"zh": "I-MR-S 图（组间/组内）", "en": "I-MR-S chart (between/within)", "kind": "subgroup"}),
    ("t2", {"zh": "Hotelling T² 图（多元子组）", "en": "Hotelling T² chart (subgroups)", "kind": "multivariate"}),
    ("gv", {"zh": "广义方差 |S| 图（多元子组）", "en": "Generalized variance |S| chart", "kind": "multivariate"}),
    ("g", {"zh": "G 图（两次稀有事件之间的数量）", "en": "G chart (counts between rare events)", "kind": "rare"}),
    ("t", {"zh": "T 图（两次稀有事件之间的时间）", "en": "T chart (time between rare events)", "kind": "rare"}),
    ("np_sign", {"zh": "符号控制图（非参数）", "en": "Sign chart (nonparametric)", "kind": "nonparametric"}),
    ("np_wilcoxon", {"zh": "Wilcoxon 符号秩控制图（非参数）", "en": "Wilcoxon signed-rank chart (nonparametric)",
                     "kind": "nonparametric"}),
    ("run", {"zh": "运行图（游程检验）", "en": "Run chart", "kind": "other"}),
    ("pareto", {"zh": "帕累托图", "en": "Pareto chart", "kind": "other"}),
])


def d3(n: int) -> float:
    """极差标准差常数 d₃(n)；n ≤ 25 用 ASTM E2587 / Montgomery 附表 VI 的值（见 constants.py）。"""
    if n < 2:
        raise StatsError("子组大小至少为 2")
    if n > TABLE_MAX:
        raise StatsError("极差图的子组大小不能超过 25，请改用 X̄-S 图")
    return float(_const_d3(n))


# ------------------------------------------------------------------ 判异规则
class TestList(list):
    """规则编号列表，另带各规则的参数（params）。普通 list 也可以用，那时用默认参数。"""
    params: Dict[int, Dict[str, float]]

    def __init__(self, items=(), params: Optional[Dict[int, Dict[str, float]]] = None, preset: Optional[str] = None):
        super().__init__(items)
        self.params = params or RR.normalize_params(None, preset=preset)
        self.preset = preset          # 预设名（we 的规则 2 默认 8 点），用于判断哪些参数“改过”


def _params_of(tests: Sequence[int]) -> Dict[int, Dict[str, float]]:
    return getattr(tests, "params", None) or RR.normalize_params(None)


def run_rules(y: Sequence, cl: Sequence, sig: Sequence, tests: Sequence[int],
              upper: Optional[Sequence] = None, lower: Optional[Sequence] = None,
              params: Optional[Dict[int, Dict[str, float]]] = None,
              breaks: Optional[Sequence[int]] = None) -> Dict[int, List[int]]:
    """对统计量 y 套用判异规则。sig 为逐点的 σ（统计量的标准差）；upper/lower 为实际控制限
    （下限被截为 0 时用实际限判断规则 1）。缺失点（NaN）打断连续计数：缺失之后重新开始数“连续 k 点”。
    breaks：另外要断开的位置（点下标；该点前面有被删掉的缺失值），从这一点起重新计数。
    params 为各规则的参数（默认 Nelson 1984 的取值）。返回 {规则号: [点下标]}。"""
    P = params or _params_of(tests)
    y = np.asarray(y, float)
    cl = np.asarray(cl, float)
    sig = np.asarray(sig, float)
    ok = np.isfinite(y) & np.isfinite(cl) & np.isfinite(sig) & (sig > 0)
    z = np.where(ok, (y - cl) / np.where(sig > 0, sig, 1.0), np.nan)
    res: Dict[int, List[int]] = {}
    # 规则按"有效点"的顺序判断（跳过缺失点），结果映射回原下标
    idx = np.flatnonzero(ok)
    zz = z[idx]
    if zz.size == 0:
        return res
    k1 = P[1]["k"]
    up = np.asarray(upper, float)[idx] if upper is not None else cl[idx] + k1 * sig[idx]
    lo = np.asarray(lower, float)[idx] if lower is not None else cl[idx] - k1 * sig[idx]
    up = np.where(np.isfinite(up), up, np.inf)
    lo = np.where(np.isfinite(lo), lo, -np.inf)
    yy = y[idx]
    # 分段：缺失点（idx 不连续）和 breaks 处开始新的一段，各段分别判定（规则 1 逐点判断，不受影响）
    start = np.zeros(idx.size, bool)
    start[0] = True
    start[1:] = np.diff(idx) > 1
    if breaks is not None and len(breaks):
        start |= np.isin(idx, np.asarray(list(breaks), int))
    cuts = np.flatnonzero(start).tolist() + [idx.size]
    for t in tests:
        if t not in RR.RULE_DEFAULTS:
            raise StatsError(f"没有第 {t} 条判异规则")
        hit = np.zeros(idx.size, bool)
        for a, b in zip(cuts[:-1], cuts[1:]):
            hit[a:b] = RR.evaluate(zz[a:b], yy[a:b], up[a:b], lo[a:b], t, P[t])
        if hit.any():
            res[t] = [int(i) for i in idx[hit]]
    return res


def gap_before(keep: np.ndarray) -> np.ndarray:
    """删掉缺失值之后，每个保留的点前面是否紧挨着缺失值（第一个点为 False）。"""
    orig = np.flatnonzero(np.asarray(keep, bool))
    g = np.zeros(orig.size, bool)
    g[1:] = np.diff(orig) > 1
    return g


def missing_note(n_missing: int, missing: str, chart: str = "I-MR") -> Optional[Dict[str, str]]:
    """缺失值处理的说明（界面和智能解读可以直接显示）。"""
    if not n_missing:
        return None
    if missing == "connect":
        return {"zh": f"有 {n_missing} 个缺失值，已跨缺失连接：移动极差和判异规则把缺失两侧的点当作相邻点。",
                "en": f"{n_missing} missing value(s); the series is joined across them (moving ranges and run rules treat the points on either side as adjacent)."}
    return {"zh": f"有 {n_missing} 个缺失值，已在缺失处断开：跨缺失的移动极差不计算，判异规则的连续计数在缺失处重新开始。",
            "en": f"{n_missing} missing value(s); the series is broken at each gap: no moving range spans a gap and run-rule counts restart after it."}


# ------------------------------------------------------------------ 公共部分
def _tests(rules: Any, dispersion: bool = False, params: Any = None) -> List[int]:
    """rules：预设名（1 / we / nelson）、规则编号列表，或 {"tests": [...], "params": {...}}。"""
    preset = None
    if isinstance(rules, dict):
        params = rules.get("params", params)
        preset = rules.get("preset")
        rules = rules.get("tests", "we")
    if isinstance(rules, str):
        if rules not in RULE_SETS:
            raise StatsError("判异规则须为 1、we 或 nelson，或规则编号列表")
        t = RULE_SETS[rules]
        preset = rules
    else:
        try:
            t = sorted({int(v) for v in rules})
        except (TypeError, ValueError):
            raise StatsError("判异规则编号须为 1–8 的整数")
        if any(v not in TESTS for v in t):
            raise StatsError("判异规则编号须为 1–8")
    P = params if isinstance(params, dict) and params and all(isinstance(k, int) for k in params) and \
        set(params) == set(RR.RULE_DEFAULTS) else RR.normalize_params(params, preset=preset)
    return TestList([v for v in t if v in DISPERSION_TESTS] if dispersion else list(t), P, preset)


def _panel(key: str, zh: str, en: str, y, cl, ucl, lcl, sig, tests: List[int],
           labels: Sequence, phase1: Optional[int], clip_low: Optional[float] = None,
           cap_high: Optional[float] = None, exclude: Optional[Sequence[int]] = None,
           breaks: Optional[Sequence[int]] = None) -> Dict[str, Any]:
    y = np.asarray(y, float)
    n = len(y)
    cl = np.broadcast_to(np.asarray(cl, float), (n,)).copy()
    ucl = np.broadcast_to(np.asarray(ucl, float), (n,)).copy()
    lcl = np.broadcast_to(np.asarray(lcl, float), (n,)).copy()
    sig = np.broadcast_to(np.asarray(sig, float), (n,)).copy()
    P = _params_of(tests)
    k1 = P[1]["k"]
    if isinstance(tests, TestList) and abs(k1 - 3.0) > 1e-12:   # 规则 1 改成 kσ：控制限画在 CL ± kσ
        ucl = cl + k1 * sig
        lcl = cl - k1 * sig
    if cap_high is not None:
        ucl = np.minimum(ucl, cap_high)
    if clip_low is not None:
        lcl = np.maximum(lcl, clip_low)
    viol = run_rules(y, cl, sig, tests, ucl, lcl, P, breaks=breaks)
    points: Dict[int, List[int]] = {}
    for t, ii in viol.items():
        for i in ii:
            points.setdefault(i, []).append(t)
    flagged = sorted(points)
    fin = np.isfinite(ucl)
    # 画 1σ、2σ 参考线用的 σ（统计量的标准差，判异规则 5–8 按它分区）：不能按 (UCL − CL)/3 反推——
    # 规则 1 改成 kσ（k ≠ 3）或上限被截断（如 P 图截在 1）时，UCL − CL 不是 3σ。σ 逐点变化时给 None（不画区）
    fs = np.isfinite(sig) & (sig > 0)
    zone_sigma = r(float(sig[fs][0])) if fs.any() and np.allclose(sig[fs], sig[fs][0]) else None
    out = {
        "key": key, "zh": zh, "en": en, "zone_sigma": zone_sigma,
        "y": [r(v) for v in y], "cl": [r(v) for v in cl], "ucl": [r(v) for v in ucl], "lcl": [r(v) for v in lcl],
        "x": [str(v) for v in labels],
        "constant_limits": bool(np.allclose(ucl[fin], ucl[fin][0])) if fin.any() else True,
        "tests": list(tests),
        "violations": {str(t): ii for t, ii in viol.items()},
        "flagged": [{"i": i, "label": str(labels[i]), "value": r(y[i]), "tests": points[i]} for i in flagged],
        "n_flagged": len(flagged),
        "first_flag": flagged[0] if flagged else None,
        "phase1": phase1,
        "excluded": sorted(int(i) for i in (exclude or []) if 0 <= int(i) < n),
    }
    if breaks is not None and len(breaks):
        out["gaps"] = sorted(int(i) for i in breaks)      # 这些点前面有缺失值（画图时可在此断线）
    nd = RR.nondefault(P, tests, getattr(tests, "preset", None))
    if nd:
        out["rule_params"] = nd
    out["tests_text"] = [{"t": t, "zh": RR.describe(t, P[t])[0], "en": RR.describe(t, P[t])[1]} for t in tests]
    return out


def _phase(n: int, phase1: Any, unit: str = "点") -> Optional[int]:
    if phase1 in (None, "", 0):
        return None
    try:
        m = int(phase1)
    except (TypeError, ValueError):
        raise StatsError(f"“用前几个{unit}估计控制限”须为整数")
    if m < 2 or m > n:
        raise StatsError(f"“用前几个{unit}估计控制限”须在 2 到 {n} 之间")
    return None if m == n else m


def _excl(exclude: Optional[Sequence[int]], n: int) -> np.ndarray:
    """剔除标记（布尔数组）。exclude 为点的下标（从 0 数）。"""
    mask = np.zeros(n, bool)
    for v in exclude or []:
        try:
            i = int(v)
        except (TypeError, ValueError):
            raise StatsError("剔除的点须为整数序号")
        if 0 <= i < n:
            mask[i] = True
    return mask


def _base_mask(n: int, m: Optional[int], excl: np.ndarray, need: int = 2, unit: str = "点") -> np.ndarray:
    base = np.ones(n, bool) if not m else np.arange(n) < m
    base &= ~excl
    if base.sum() < need:
        raise StatsError(f"剔除之后用来估计控制限的{unit}只剩 {int(base.sum())} 个，至少需要 {need} 个")
    return base


def _labels(labels: Optional[Sequence], n: int, start: int = 1) -> List[Any]:
    if labels is None:
        return list(range(start, start + n))
    if len(labels) != n:
        raise StatsError("标签数与点数不同")
    return list(labels)


def _limit_n(n: int) -> None:
    if n > MAX_POINTS:
        raise StatsError(f"点数太多（{n}），控制图最多画 {MAX_POINTS} 个点")


def _lag1(x: np.ndarray) -> Optional[float]:
    x = x[np.isfinite(x)]
    if x.size < 10 or np.std(x) == 0:
        return None
    a = x - x.mean()
    return float(np.sum(a[1:] * a[:-1]) / np.sum(a * a))


# ------------------------------------------------------------------ 计量型
def individuals(x, rules: Any = "we", phase1: Any = None, mu: Optional[float] = None,
                sigma: Optional[float] = None, labels: Optional[Sequence] = None,
                mr_only: bool = False, exclude: Optional[Sequence[int]] = None,
                missing: str = "break") -> Dict[str, Any]:
    """单值-移动极差图。缺失值（NaN）不画，保留其余点的原标签。
    missing = "break"（默认）：在缺失处断开，跨缺失的移动极差不计算、不参与 σ 估计，判异规则的连续计数在缺失后重新开始；
    missing = "connect"：把缺失两侧的点当作相邻点（以前的做法）。"""
    if missing not in ("break", "connect"):
        raise StatsError("缺失值处理方式须为 break（在缺失处断开）或 connect（跨缺失连接）")
    x = np.asarray(x, float)
    keep = np.isfinite(x)
    n_missing = int((~keep).sum())
    lab = _labels(labels, len(x))
    x = x[keep]
    lab = [l for l, k in zip(lab, keep) if k]
    n = x.size
    if n < 3:
        raise StatsError("单值图至少需要 3 个有效值")
    _limit_n(n)
    m = _phase(n, phase1)
    ex = _excl(exclude, n)
    base = _base_mask(n, m, ex)
    gap = gap_before(keep) if missing == "break" else np.zeros(n, bool)
    mr_all = np.concatenate([[np.nan], np.abs(np.diff(x))])
    mr_all[gap] = np.nan                  # 跨缺失的移动极差不计算
    mr_ok = base[1:] & base[:-1] & ~gap[1:]   # 两端都参与估计、且中间没有缺失的移动极差（省略点的标准处理）
    if not mr_ok.any():
        raise StatsError("剔除（及在缺失处断开）之后没有相邻的两个点，无法用移动极差估计标准差")
    mrbar = float(np.mean(np.abs(np.diff(x))[mr_ok]))
    est_sigma = mrbar / d2(2)
    sig = float(sigma) if sigma is not None else est_sigma
    if not sig > 0:
        raise StatsError("标准差估计为 0（数据全部相同？），无法画控制图")
    center = float(mu) if mu is not None else float(x[base].mean())
    mr_cl = d2(2) * sig
    mr_sd = d3(2) * sig
    panels = []
    exl = np.flatnonzero(ex).tolist()
    brk = np.flatnonzero(gap).tolist()
    if not mr_only:
        panels.append(_panel("I", "单值", "Individuals", x, center, center + 3 * sig, center - 3 * sig, sig,
                             _tests(rules), lab, m, exclude=exl, breaks=brk))
    panels.append(_panel("MR", "移动极差", "Moving range", mr_all, mr_cl, mr_cl + 3 * mr_sd, mr_cl - 3 * mr_sd,
                         mr_sd, [1], lab, m, clip_low=0.0, exclude=exl, breaks=brk))
    note = missing_note(n_missing, missing)
    return {"panels": panels, "missing": {"n": n_missing, "mode": missing, "note": note} if n_missing else None,
            "notes": [note["zh"]] if note else [], "estimates": {
        "mean": r(center), "sigma": r(sig), "sigma_estimated": r(est_sigma), "mrbar": r(mrbar),
        "sigma_method": "已知 σ" if sigma is not None else "MR̄ / 1.128",
        "sigma_method_en": "known σ" if sigma is not None else "MR̄ / 1.128",
        "mean_known": mu is not None, "sigma_known": sigma is not None,
        "n_points": n, "phase1": m, "n_excluded": int(ex.sum()), "n_base": int(base.sum()), "n_missing": n_missing,
        "lag1": r(_lag1(x)) if _lag1(x) is not None else None}}


def _subgroups(x, groups: Optional[Sequence], size: Optional[int], partial: str = "drop",
               info: Optional[Dict[str, Any]] = None, min_n: int = 2) -> Tuple[List[np.ndarray], List[Any]]:
    """把数据分成子组。partial = drop（默认，只有 1 个有效值的子组不画）或 include（保留，子组大小可变；
    这样的子组没有极差和标准差，不参与 σ 的估计）。info 收集被丢掉 / 不完整的子组，供界面提示。"""
    x = np.asarray(x, float)
    if partial not in ("drop", "include"):
        raise StatsError("不完整子组的处理方式须为 drop 或 include")
    if groups is not None:
        if len(groups) != len(x):
            raise StatsError("子组列与数据列长度不同")
        out: "OrderedDict[Any, list]" = OrderedDict()
        for v, g in zip(x, groups):
            if g is None or g == "" or (isinstance(g, float) and not math.isfinite(g)):
                continue
            out.setdefault(g, []).append(v)
        subs = [(k, np.array(v)) for k, v in out.items()]
    elif size and size >= 2:
        subs = [(i // size + 1, x[i:i + size]) for i in range(0, len(x), size)]
    else:
        raise StatsError("请指定子组：选一列子组标签，或填写子组大小（至少 2）")
    subs = [(k, s[np.isfinite(s)]) for k, s in subs]
    lim = 1 if partial == "include" else min_n
    dropped = [(k, int(s.size)) for k, s in subs if s.size < lim]
    kept = [(k, s) for k, s in subs if s.size >= lim]
    if info is not None:
        info["dropped"] = [{"label": str(k), "n": n} for k, n in dropped]
        if size and subs and subs[-1][1].size < size:
            info["last_partial"] = {"label": str(subs[-1][0]), "n": int(subs[-1][1].size), "size": int(size),
                                    "kept": subs[-1][1].size >= lim}
        info["partial"] = partial
    if sum(1 for _, s in kept if s.size >= 2) < 2:
        raise StatsError("至少需要 2 个子组，且每个子组至少 2 个有效值")
    return [s for _, s in kept], [k for k, _ in kept]


SIGMA_LABEL = {"rbar": ("R̄ / d₂", "Rbar / d₂"), "sbar": ("S̄ / c₄", "Sbar / c₄"),
               "pooled": ("合并标准差 Sp / c₄(d)", "pooled SD Sp / c₄(d)")}


def sigma_label(method: str, unequal: bool) -> Tuple[str, str]:
    zh, en = SIGMA_LABEL[method]
    if unequal and method == "rbar":
        return zh + "（不等子组按 fᵢ = d₂²/d₃² 加权）", en + " (weighted fᵢ = d₂²/d₃²)"
    if unequal and method == "sbar":
        return zh + "（不等子组按 hᵢ = c₄²/(1−c₄²) 加权）", en + " (weighted hᵢ = c₄²/(1−c₄²))"
    return zh, en


def xbar_chart(x, groups: Optional[Sequence] = None, size: Optional[int] = None, spread: str = "r",
               rules: Any = "we", phase1: Any = None, mu: Optional[float] = None,
               sigma: Optional[float] = None, method: str = "auto", exclude: Optional[Sequence[int]] = None,
               partial: str = "drop") -> Dict[str, Any]:
    """spread = "r"（X̄-R）或 "s"（X̄-S）。method：auto（默认：R 图用 Rbar 法，S 图用 Sbar 法）、
    rbar、sbar、pooled。子组大小不等时 Rbar / Sbar 用无偏加权公式（sigma.py）。"""
    info: Dict[str, Any] = {}
    subs, lab = _subgroups(x, groups, size, partial, info)
    k = len(subs)
    _limit_n(k)
    m = _phase(k, phase1, "子组")
    ex = _excl(exclude, k)
    base = _base_mask(k, m, ex, unit="子组")
    bsubs = [s for s, b in zip(subs, base) if b]
    ns = np.array([s.size for s in subs])
    means = np.array([s.mean() for s in subs])
    ranges = np.array([np.ptp(s) if s.size >= 2 else np.nan for s in subs])
    sds = np.array([np.std(s, ddof=1) if s.size >= 2 else np.nan for s in subs])
    if spread == "r" and ns.max() > 25:
        raise StatsError("子组大小超过 25，请改用 X̄-S 图")
    if method == "auto":
        method = "rbar" if spread == "r" else "sbar"
    if method not in SIGMA_LABEL:
        raise StatsError("标准差估计方法须为 auto、rbar、sbar 或 pooled")
    if not any(s.size >= 2 for s in bsubs):
        raise StatsError("用来估计控制限的子组都只有 1 个值，无法估计组内标准差")
    unequal = len({s.size for s in bsubs if s.size >= 2}) > 1
    est = {"rbar": sigma_rbar, "sbar": sigma_sbar, "pooled": sigma_pooled}[method](bsubs)
    lbl = sigma_label(method, unequal)
    sig = float(sigma) if sigma is not None else est
    if not sig > 0:
        raise StatsError("标准差估计为 0（数据全部相同？），无法画控制图")
    bn = np.array([s.size for s in bsubs])
    center = float(mu) if mu is not None else float(np.sum([s.sum() for s in bsubs]) / bn.sum())
    se = sig / np.sqrt(ns)
    exl = np.flatnonzero(ex).tolist()
    panels = [_panel("Xbar", "子组均值", "Subgroup mean", means, center, center + 3 * se, center - 3 * se, se,
                     _tests(rules), lab, m, exclude=exl)]
    nn = np.where(ns >= 2, ns, 2)
    if spread == "r":
        d2n = np.array([d2(int(v)) for v in nn])
        d3n = np.array([d3(int(v)) for v in nn])
        one = ns < 2
        d2n[one] = np.nan
        d3n[one] = np.nan
        panels.append(_panel("R", "子组极差", "Subgroup range", ranges, d2n * sig, (d2n + 3 * d3n) * sig,
                             (d2n - 3 * d3n) * sig, d3n * sig, _tests(rules, True), lab, m, clip_low=0.0, exclude=exl))
    else:
        c4n = np.array([c4(int(v)) for v in nn])
        c4n[ns < 2] = np.nan
        ssd = np.sqrt(1 - c4n ** 2) * sig
        panels.append(_panel("S", "子组标准差", "Subgroup SD", sds, c4n * sig, c4n * sig + 3 * ssd,
                             c4n * sig - 3 * ssd, ssd, _tests(rules, True), lab, m, clip_low=0.0, exclude=exl))
    one = [str(lab[i]) for i in np.flatnonzero(ns < 2)]
    if one:      # 只有 1 个值的子组：均值图按 n = 1 画，极差 / 标准差算不出来（图上留空，不参与判异）
        panels[1]["not_computable"] = one
    return {"panels": panels, "subgroups": info, "estimates": {
        "mean": r(center), "sigma": r(sig), "sigma_estimated": r(est),
        "sigma_method": "已知 σ" if sigma is not None else lbl[0],
        "sigma_method_en": "known σ" if sigma is not None else lbl[1],
        "sigma_method_key": method,
        "mean_known": mu is not None, "sigma_known": sigma is not None,
        "n_subgroups": k, "subgroup_size": int(ns[0]) if ns.min() == ns.max() else None,
        "subgroup_size_range": [int(ns.min()), int(ns.max())], "n_points": int(ns.sum()), "phase1": m,
        "n_excluded": int(ex.sum()), "n_base": int(base.sum()),
        "lag1": r(_lag1(means)) if _lag1(means) is not None else None}}


def zmr(x, parts: Sequence, rules: Any = "we", sigma_by: str = "part") -> Dict[str, Any]:
    """Z-MR 图：按零件（品种）分别标准化后画单值-移动极差图。
    sigma_by = part（每个品种各自估计 σ，用品种内平均移动极差）或 pooled（各品种共用一个 σ，用合并的移动极差）。"""
    x = np.asarray(x, float)
    if len(parts) != len(x):
        raise StatsError("品种列与数据列长度不同")
    keep = [i for i in range(len(x)) if math.isfinite(x[i]) and parts[i] not in (None, "")]
    x = x[keep]
    parts = [parts[i] for i in keep]
    n = x.size
    if n < 3:
        raise StatsError("Z-MR 图至少需要 3 个有效值")
    _limit_n(n)
    by: "OrderedDict[Any, List[int]]" = OrderedDict()
    for i, p in enumerate(parts):
        by.setdefault(p, []).append(i)
    if len(by) > 200:
        raise StatsError("品种太多（超过 200 个），请检查品种列")
    z = np.empty(n)
    info = []
    mrs_all = []
    for p, ii in by.items():
        v = x[ii]
        mrs = np.abs(np.diff(v))
        mrs_all.extend(mrs.tolist())
        info.append((p, ii, v, mrs))
    pooled = float(np.mean(mrs_all)) / d2(2) if mrs_all else float("nan")
    rows = []
    for p, ii, v, mrs in info:
        if sigma_by == "part":
            if mrs.size == 0:
                raise StatsError(f"品种「{p}」只有 1 个值，无法单独估计标准差；请改用“各品种共用 σ”")
            s = float(mrs.mean()) / d2(2)
        elif sigma_by == "pooled":
            s = pooled
        else:
            raise StatsError("σ 的估计方式须为 part 或 pooled")
        if not s > 0:
            raise StatsError(f"品种「{p}」的标准差估计为 0，无法标准化")
        z[ii] = (v - v.mean()) / s
        rows.append({"part": str(p), "n": len(ii), "mean": r(v.mean()), "sigma": r(s)})
    lab = [f"{i + 1}" for i in range(n)]
    mr = np.concatenate([[np.nan], np.abs(np.diff(z))])
    panels = [_panel("Z", "标准化值 Z", "Standardized Z", z, 0.0, 3.0, -3.0, 1.0, _tests(rules), lab, None),
              _panel("MR", "Z 的移动极差", "Moving range of Z", mr, d2(2), d2(2) + 3 * d3(2), 0.0, d3(2), [1],
                     lab, None, clip_low=0.0)]
    return {"panels": panels, "parts": rows, "part_of_point": [str(p) for p in parts],
            "estimates": {"n_points": n, "n_parts": len(by), "sigma_by": sigma_by, "mean": 0.0, "sigma": 1.0,
                          "sigma_method": "每个品种各自的 MR̄ / 1.128" if sigma_by == "part" else "各品种合并的 MR̄ / 1.128",
                          "sigma_method_en": "MR̄ / 1.128 within each part" if sigma_by == "part" else "pooled MR̄ / 1.128",
                          "phase1": None}}


# ------------------------------------------------------------------ 计数型
def _counts_sizes(counts, sizes) -> Tuple[np.ndarray, np.ndarray, List[int]]:
    c = np.asarray(counts, float)
    s = np.broadcast_to(np.asarray(sizes, float), c.shape).astype(float)
    keep = np.isfinite(c) & np.isfinite(s)
    idx = [int(i) for i in np.flatnonzero(keep)]
    c, s = c[keep], s[keep]
    if c.size < 3:
        raise StatsError("至少需要 3 个有效点")
    if (c < 0).any() or (s <= 0).any():
        raise StatsError("计数不能为负，样本量须大于 0")
    if np.any(np.abs(c - np.round(c)) > 1e-9):
        raise StatsError("计数列须为整数")
    return c, s, idx


def attribute(chart: str, counts, sizes=1, rules: Any = "we", phase1: Any = None,
              p0: Optional[float] = None, labels: Optional[Sequence] = None,
              exclude: Optional[Sequence[int]] = None) -> Dict[str, Any]:
    """chart = p / np / u / c / laney_p / laney_u。counts 为不合格品数或缺陷数，sizes 为样本量（检验单位数）。
    p0：已知的不合格品率或单位缺陷数（不估计）。"""
    c, s, idx = _counts_sizes(counts, sizes)
    lab_all = _labels(labels, len(np.asarray(counts)))
    lab = [lab_all[i] for i in idx]
    n = c.size
    _limit_n(n)
    m = _phase(n, phase1)
    ex = _excl(exclude, n)
    base = _base_mask(n, m, ex)
    cb, sb = c[base], s[base]
    tests = _tests(rules, True)
    exl = np.flatnonzero(ex).tolist()
    est: Dict[str, Any] = {"n_points": n, "phase1": m, "p_known": p0 is not None, "n_excluded": int(ex.sum()),
                           "n_base": int(base.sum())}
    if chart in ("p", "np", "laney_p"):
        if (c > s).any():
            raise StatsError("不合格品数不能大于样本量")
        pbar = float(p0) if p0 is not None else float(cb.sum() / sb.sum())
        if not 0 < pbar < 1:
            raise StatsError("平均不合格品率为 0 或 1，无法画控制图")
        sd = np.sqrt(pbar * (1 - pbar) / s)
        est.update(center=r(pbar), center_label="p̄")
        if chart == "np":
            if s.min() != s.max():
                raise StatsError("NP 图要求每次的样本量相同；样本量不等请用 P 图")
            # p̄ 是估计（或给定）的不合格品率；NP 图的中心线是 n·p̄
            est.update(center_label="估计不合格品率 p̄" if p0 is None else "给定不合格品率 p₀",
                       center_label_en="estimated proportion p̄" if p0 is None else "given proportion p₀",
                       np_center=r(pbar * s[0]))
            sdn = sd * s
            panel = _panel("NP", "不合格品数", "Defectives", c, pbar * s, pbar * s + 3 * sdn, pbar * s - 3 * sdn,
                           sdn, tests, lab, m, clip_low=0.0, cap_high=None, exclude=exl)
        else:
            y = c / s
            sz = 1.0
            if chart == "laney_p":
                sz = _sigma_z((c / s - pbar) / np.sqrt(pbar * (1 - pbar) / s), base)
                est["sigma_z"] = r(sz)
            panel = _panel("P", "不合格品率" if chart == "p" else "不合格品率（Laney 调整）",
                           "Proportion defective" if chart == "p" else "Proportion (Laney adjusted)",
                           y, pbar, np.minimum(pbar + 3 * sd * sz, 1.0), pbar - 3 * sd * sz, sd * sz, tests, lab, m,
                           clip_low=0.0, cap_high=1.0, exclude=exl)
        if chart != "laney_p":
            est["dispersion"] = r(_sigma_z((c / s - pbar) / np.sqrt(pbar * (1 - pbar) / s), base))
    elif chart in ("u", "c", "laney_u"):
        ubar = float(p0) if p0 is not None else float(cb.sum() / sb.sum())
        if not ubar > 0:
            raise StatsError("平均缺陷数为 0，无法画控制图")
        sd = np.sqrt(ubar / s)
        est.update(center=r(ubar), center_label="ū" if chart != "c" else "c̄")
        if chart == "c":
            if s.min() != s.max():
                raise StatsError("C 图要求每次检验的单位数相同；单位数不等请用 U 图")
            sdc = sd * s
            panel = _panel("C", "缺陷数", "Defects", c, ubar * s, ubar * s + 3 * sdc, ubar * s - 3 * sdc, sdc,
                           tests, lab, m, clip_low=0.0, exclude=exl)
        else:
            sz = 1.0
            if chart == "laney_u":
                sz = _sigma_z((c / s - ubar) / np.sqrt(ubar / s), base)
                est["sigma_z"] = r(sz)
            panel = _panel("U", "单位缺陷数" if chart == "u" else "单位缺陷数（Laney 调整）",
                           "Defects per unit" if chart == "u" else "Defects per unit (Laney adjusted)",
                           c / s, ubar, ubar + 3 * sd * sz, ubar - 3 * sd * sz, sd * sz, tests, lab, m, clip_low=0.0,
                           exclude=exl)
        if chart != "laney_u":
            est["dispersion"] = r(_sigma_z((c / s - ubar) / np.sqrt(ubar / s), base))
    else:
        raise StatsError("计数型控制图须为 p、np、u、c、laney_p 或 laney_u")
    est["size_range"] = [r(s.min()), r(s.max())]
    return {"panels": [panel], "estimates": est}


def _sigma_z(z: np.ndarray, base: Optional[np.ndarray] = None) -> float:
    """Laney 的 σ_z = 标准化值 zᵢ = (pᵢ − p̄)/√(p̄(1−p̄)/nᵢ) 的平均移动极差 / 1.128（衡量批间额外波动；≈1 表示没有过度离散）。
    base：参与估计的点。只用两端都参与估计的相邻移动极差（与 I-MR 图对剔除点的处理相同，不跨过剔除点相连）。"""
    z = np.asarray(z, float)
    ok = np.isfinite(z) if base is None else (np.asarray(base, bool) & np.isfinite(z))
    pair = ok[1:] & ok[:-1]
    if not pair.any():
        return 1.0
    return float(np.mean(np.abs(np.diff(z))[pair])) / d2(2)


# ------------------------------------------------------------------ 运行图与帕累托图
def run_chart(x, labels: Optional[Sequence] = None) -> Dict[str, Any]:
    """运行图：数据与中位线，附游程检验（围绕中位数的游程数检验聚集/混合，上下游程数检验趋势/振荡），
    正态近似（运行图的标准做法）。"""
    x = np.asarray(x, float)
    keep = np.isfinite(x)
    lab = [l for l, k in zip(_labels(labels, len(x)), keep) if k]
    x = x[keep]
    n = x.size
    if n < 10:
        raise StatsError("运行图至少需要 10 个有效值")
    _limit_n(n)
    med = float(np.median(x))
    side = np.sign(x - med)
    side = side[side != 0]
    n1, n2 = int((side > 0).sum()), int((side < 0).sum())
    out: Dict[str, Any] = {"median": r(med), "n_points": n}
    if n1 and n2:
        runs = 1 + int(np.sum(side[1:] != side[:-1]))
        N = n1 + n2
        e = 2 * n1 * n2 / N + 1
        v = 2 * n1 * n2 * (2 * n1 * n2 - N) / (N * N * (N - 1))
        zr = (runs - e) / math.sqrt(v) if v > 0 else 0.0
        out["median_runs"] = {"observed": runs, "expected": r(e), "p_clustering": r(float(norm_cdf(zr))),
                              "p_mixtures": r(float(norm_sf(zr)))}
    d = np.sign(np.diff(x))
    d = d[d != 0]
    if d.size >= 2:
        ud = 1 + int(np.sum(d[1:] != d[:-1]))
        N = d.size + 1
        e = (2 * N - 1) / 3
        v = (16 * N - 29) / 90
        zu = (ud - e) / math.sqrt(v)
        out["updown_runs"] = {"observed": ud, "expected": r(e), "p_trends": r(float(norm_cdf(zu))),
                              "p_oscillation": r(float(norm_sf(zu)))}
    out["y"] = [r(v) for v in x]
    out["x"] = [str(v) for v in lab]
    return out


def pareto(categories: Sequence, counts: Optional[Sequence] = None, other_after: float = 0.95,
           max_bars: int = 20) -> Dict[str, Any]:
    """帕累托图：按频数从大到小排列，并给出累计百分比；累计超过 other_after 之后的类别合并为"其他"。"""
    tally: "OrderedDict[str, float]" = OrderedDict()
    n_rows, n_blank, n_badcount = 0, 0, 0
    for i, cat in enumerate(categories):
        n_rows += 1
        if cat is None or cat == "":
            n_blank += 1
            continue
        w = 1.0
        if counts is not None:
            w = counts[i]
            if w is None or not math.isfinite(float(w)):
                n_badcount += 1
                continue
            w = float(w)
            if w < 0:
                raise StatsError("频数不能为负")
        tally[str(cat)] = tally.get(str(cat), 0.0) + w
    items = sorted(tally.items(), key=lambda kv: -kv[1])
    total = sum(v for _, v in items)
    if not items or total <= 0:
        raise StatsError("没有可统计的类别")
    if len(items) > 500:
        raise StatsError("类别太多（超过 500 个），请检查类别列")
    if not 0.5 <= other_after <= 1.0:
        raise StatsError("合并为“其他”的累计比例须在 0.5 到 1 之间")
    rows, cum = [], 0.0
    rest = 0.0
    for name, v in items:
        if (cum / total >= other_after and len(rows) >= 1) or len(rows) >= max_bars:
            rest += v
            continue
        cum += v
        rows.append({"name": name, "count": r(v), "pct": r(100 * v / total, 4), "cum_pct": r(100 * cum / total, 4)})
    if rest > 0:
        cum += rest
        rows.append({"name": "其他", "name_en": "Other", "count": r(rest), "pct": r(100 * rest / total, 4),
                     "cum_pct": r(100 * cum / total, 4), "other": True})
    vital = 0
    for row in rows:
        vital += 1
        if row["cum_pct"] >= 80:
            break
    return {"bars": rows, "total": r(total), "n_categories": len(items), "vital_few": vital,
            "n_rows": n_rows, "n_blank": n_blank, "n_count_missing": n_badcount}
