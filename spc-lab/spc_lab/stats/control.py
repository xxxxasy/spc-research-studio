"""经典（Shewhart 型）控制图：计量型 I-MR、MR、Xbar-R、Xbar-S、Z-MR，计数型 P、NP、U、C、Laney P′/U′，
以及运行图、帕累托图和 8 条判异规则。

约定与 Minitab、Montgomery《统计质量控制导论》一致：
  - 控制限为中心线 ± 3σ（σ 为所画统计量的标准差）；下限小于 0 的计数型、离散型统计量截为 0。
  - 单值图 σ = MR̄ / d₂(2)；Xbar-R 图 σ = Σ(Rᵢ/d₂(nᵢ))/k；Xbar-S 图 σ = Σ(sᵢ/c₄(nᵢ))/k（也可选合并标准差）。
  - 子组大小不等时，Xbar、R、S、P、U 图的控制限逐点计算。
  - 可以只用前 m 个点（子组）估计参数（第一阶段），其余点按这组控制限监控（第二阶段）；
    也可以直接给出已知的均值和标准差。
每张图返回若干"面板"（如 Xbar 与 R），每个面板逐点给出统计量、中心线、上下控制限和触发的规则。
"""
from __future__ import annotations

import math
from collections import OrderedDict
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from ._util import StatsError, r
from .capability import c4, d2
from .dist import norm_cdf, norm_sf

# 极差标准差常数 d₃(n) = sd(R/σ)，n = 2…25（ASTM E2587 / Montgomery 附表 VI）。测试用蒙特卡洛核对。
D3_TABLE = {2: 0.853, 3: 0.888, 4: 0.880, 5: 0.864, 6: 0.848, 7: 0.833, 8: 0.820, 9: 0.808, 10: 0.797,
            11: 0.787, 12: 0.778, 13: 0.770, 14: 0.763, 15: 0.756, 16: 0.750, 17: 0.744, 18: 0.739,
            19: 0.734, 20: 0.729, 21: 0.724, 22: 0.720, 23: 0.716, 24: 0.712, 25: 0.708}

MAX_POINTS = 5000

# 判异规则（Nelson 1984；Minitab 的 8 项检验，默认参数）
TESTS = OrderedDict([
    (1, {"zh": "1 个点落在 3σ 控制限外", "en": "1 point beyond 3σ"}),
    (2, {"zh": "连续 9 点落在中心线同一侧", "en": "9 points in a row on one side of the centre line"}),
    (3, {"zh": "连续 6 点持续上升或下降", "en": "6 points in a row steadily increasing or decreasing"}),
    (4, {"zh": "连续 14 点上下交替", "en": "14 points in a row alternating up and down"}),
    (5, {"zh": "3 点中有 2 点落在同侧 2σ 外", "en": "2 of 3 points beyond 2σ on the same side"}),
    (6, {"zh": "5 点中有 4 点落在同侧 1σ 外", "en": "4 of 5 points beyond 1σ on the same side"}),
    (7, {"zh": "连续 15 点落在 ±1σ 以内", "en": "15 points in a row within ±1σ"}),
    (8, {"zh": "连续 8 点落在 ±1σ 以外（两侧均可）", "en": "8 points in a row beyond ±1σ (either side)"}),
])
RULE_SETS = {"1": [1], "we": [1, 2, 5, 6], "nelson": [1, 2, 3, 4, 5, 6, 7, 8]}
DISPERSION_TESTS = (1, 2, 3, 4)    # 极差、标准差、计数型图只做前 4 项（与 Minitab 一致）

CHARTS = OrderedDict([
    ("imr", {"zh": "I-MR 图（单值-移动极差）", "en": "I-MR chart", "kind": "variable"}),
    ("mr", {"zh": "MR 图（移动极差）", "en": "MR chart", "kind": "variable"}),
    ("xbar_r", {"zh": "Xbar-R 图（均值-极差）", "en": "Xbar-R chart", "kind": "subgroup"}),
    ("xbar_s", {"zh": "Xbar-S 图（均值-标准差）", "en": "Xbar-S chart", "kind": "subgroup"}),
    ("zmr", {"zh": "Z-MR 图（标准化单值，多品种短批次）", "en": "Z-MR chart", "kind": "variable"}),
    ("p", {"zh": "P 图（不合格品率）", "en": "P chart", "kind": "attribute"}),
    ("np", {"zh": "NP 图（不合格品数）", "en": "NP chart", "kind": "attribute"}),
    ("u", {"zh": "U 图（单位缺陷数）", "en": "U chart", "kind": "attribute"}),
    ("c", {"zh": "C 图（缺陷数）", "en": "C chart", "kind": "attribute"}),
    ("laney_p", {"zh": "Laney P′ 图（过度离散的不合格品率）", "en": "Laney P′ chart", "kind": "attribute"}),
    ("laney_u", {"zh": "Laney U′ 图（过度离散的单位缺陷数）", "en": "Laney U′ chart", "kind": "attribute"}),
    ("run", {"zh": "运行图（游程检验）", "en": "Run chart", "kind": "other"}),
    ("pareto", {"zh": "帕累托图", "en": "Pareto chart", "kind": "other"}),
])


def d3(n: int) -> float:
    if n < 2:
        raise StatsError("子组大小至少为 2")
    if n not in D3_TABLE:
        raise StatsError("极差图的子组大小不能超过 25，请改用 Xbar-S 图")
    return D3_TABLE[n]


# ------------------------------------------------------------------ 判异规则
def _runs(flags: np.ndarray, k: int) -> np.ndarray:
    """flags 连续为真的长度达到 k 的位置（标在第 k 个及之后的点上）。"""
    out = np.zeros(len(flags), bool)
    c = 0
    for i, f in enumerate(flags):
        c = c + 1 if f else 0
        if c >= k:
            out[i] = True
    return out


def _m_of_k(flags: np.ndarray, m: int, k: int) -> np.ndarray:
    """最近 k 点中至少 m 点为真，且当前点为真。"""
    out = np.zeros(len(flags), bool)
    for i in range(len(flags)):
        if flags[i] and i >= k - 1 and flags[i - k + 1:i + 1].sum() >= m:
            out[i] = True
        elif flags[i] and i < k - 1 and flags[:i + 1].sum() >= m:
            out[i] = True
    return out


def run_rules(y: Sequence, cl: Sequence, sig: Sequence, tests: Sequence[int],
              upper: Optional[Sequence] = None, lower: Optional[Sequence] = None) -> Dict[int, List[int]]:
    """对统计量 y 套用判异规则。sig 为逐点的 σ（统计量的标准差）；upper/lower 为实际控制限
    （下限被截为 0 时用实际限判断规则 1）。缺失点（NaN）打断连续计数。返回 {规则号: [点下标]}。"""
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
    up = np.asarray(upper, float)[idx] if upper is not None else cl[idx] + 3 * sig[idx]
    lo = np.asarray(lower, float)[idx] if lower is not None else cl[idx] - 3 * sig[idx]
    yy = y[idx]
    d = np.sign(np.diff(yy))
    for t in tests:
        if t == 1:
            hit = (yy > up + 1e-12) | (yy < lo - 1e-12)
        elif t == 2:
            hit = _runs(zz > 0, 9) | _runs(zz < 0, 9)
        elif t == 3:
            inc = np.concatenate([[False], d > 0])
            dec = np.concatenate([[False], d < 0])
            hit = _runs(inc, 5) | _runs(dec, 5)
        elif t == 4:
            alt = np.zeros(len(zz), bool)
            if len(d) >= 2:
                alt[2:] = (d[1:] * d[:-1]) < 0
            hit = _runs(alt, 12)
        elif t == 5:
            hit = _m_of_k(zz > 2, 2, 3) | _m_of_k(zz < -2, 2, 3)
        elif t == 6:
            hit = _m_of_k(zz > 1, 4, 5) | _m_of_k(zz < -1, 4, 5)
        elif t == 7:
            hit = _runs(np.abs(zz) < 1, 15)
        elif t == 8:
            hit = _runs(np.abs(zz) > 1, 8)
        else:
            raise StatsError(f"没有第 {t} 条判异规则")
        if hit.any():
            res[t] = [int(i) for i in idx[hit]]
    return res


# ------------------------------------------------------------------ 公共部分
def _tests(rules: Any, dispersion: bool = False) -> List[int]:
    if isinstance(rules, str):
        if rules not in RULE_SETS:
            raise StatsError("判异规则须为 1、we 或 nelson，或规则编号列表")
        t = RULE_SETS[rules]
    else:
        try:
            t = sorted({int(v) for v in rules})
        except (TypeError, ValueError):
            raise StatsError("判异规则编号须为 1–8 的整数")
        if any(v not in TESTS for v in t):
            raise StatsError("判异规则编号须为 1–8")
    return [v for v in t if v in DISPERSION_TESTS] if dispersion else list(t)


def _panel(key: str, zh: str, en: str, y, cl, ucl, lcl, sig, tests: List[int],
           labels: Sequence, phase1: Optional[int], clip_low: Optional[float] = None) -> Dict[str, Any]:
    y = np.asarray(y, float)
    n = len(y)
    cl = np.broadcast_to(np.asarray(cl, float), (n,)).copy()
    ucl = np.broadcast_to(np.asarray(ucl, float), (n,)).copy()
    lcl = np.broadcast_to(np.asarray(lcl, float), (n,)).copy()
    sig = np.broadcast_to(np.asarray(sig, float), (n,)).copy()
    if clip_low is not None:
        lcl = np.maximum(lcl, clip_low)
    viol = run_rules(y, cl, sig, tests, ucl, lcl)
    points: Dict[int, List[int]] = {}
    for t, ii in viol.items():
        for i in ii:
            points.setdefault(i, []).append(t)
    flagged = sorted(points)
    return {
        "key": key, "zh": zh, "en": en,
        "y": [r(v) for v in y], "cl": [r(v) for v in cl], "ucl": [r(v) for v in ucl], "lcl": [r(v) for v in lcl],
        "x": [str(v) for v in labels],
        "constant_limits": bool(np.allclose(ucl[np.isfinite(ucl)], ucl[np.isfinite(ucl)][0])) if np.isfinite(ucl).any() else True,
        "tests": tests,
        "violations": {str(t): ii for t, ii in viol.items()},
        "flagged": [{"i": i, "label": str(labels[i]), "value": r(y[i]), "tests": points[i]} for i in flagged],
        "n_flagged": len(flagged),
        "first_flag": flagged[0] if flagged else None,
        "phase1": phase1,
    }


def _phase(n: int, phase1: Any) -> Optional[int]:
    if phase1 in (None, "", 0):
        return None
    try:
        m = int(phase1)
    except (TypeError, ValueError):
        raise StatsError("“用前几个点估计控制限”须为整数")
    if m < 2 or m > n:
        raise StatsError(f"“用前几个点估计控制限”须在 2 到 {n} 之间")
    return None if m == n else m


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
                mr_only: bool = False) -> Dict[str, Any]:
    x = np.asarray(x, float)
    keep = np.isfinite(x)
    lab = _labels(labels, len(x))
    x = x[keep]
    lab = [l for l, k in zip(lab, keep) if k]
    n = x.size
    if n < 3:
        raise StatsError("单值图至少需要 3 个有效值")
    _limit_n(n)
    m = _phase(n, phase1)
    base = x[:m] if m else x
    mr_all = np.concatenate([[np.nan], np.abs(np.diff(x))])
    mrbar = float(np.mean(np.abs(np.diff(base))))
    est_sigma = mrbar / d2(2)
    sig = float(sigma) if sigma is not None else est_sigma
    if not sig > 0:
        raise StatsError("标准差估计为 0（数据全部相同？），无法画控制图")
    center = float(mu) if mu is not None else float(base.mean())
    mr_cl = d2(2) * sig
    mr_sd = d3(2) * sig
    panels = []
    if not mr_only:
        panels.append(_panel("I", "单值", "Individuals", x, center, center + 3 * sig, center - 3 * sig, sig,
                             _tests(rules), lab, m))
    panels.append(_panel("MR", "移动极差", "Moving range", mr_all, mr_cl, mr_cl + 3 * mr_sd, mr_cl - 3 * mr_sd,
                         mr_sd, [1], lab, m, clip_low=0.0))
    return {"panels": panels, "estimates": {
        "mean": r(center), "sigma": r(sig), "sigma_estimated": r(est_sigma), "mrbar": r(mrbar),
        "sigma_method": "已知 σ" if sigma is not None else "MR̄ / 1.128",
        "sigma_method_en": "known σ" if sigma is not None else "MR̄ / 1.128",
        "mean_known": mu is not None, "sigma_known": sigma is not None,
        "n_points": n, "phase1": m, "lag1": r(_lag1(x)) if _lag1(x) is not None else None}}


def _subgroups(x, groups: Optional[Sequence], size: Optional[int]) -> Tuple[List[np.ndarray], List[Any]]:
    x = np.asarray(x, float)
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
    subs = [(k, s) for k, s in subs if s.size >= 2]
    if len(subs) < 2:
        raise StatsError("至少需要 2 个子组，且每个子组至少 2 个有效值")
    return [s for _, s in subs], [k for k, _ in subs]


def xbar_chart(x, groups: Optional[Sequence] = None, size: Optional[int] = None, spread: str = "r",
               rules: Any = "we", phase1: Any = None, mu: Optional[float] = None,
               sigma: Optional[float] = None, method: str = "auto") -> Dict[str, Any]:
    """spread = "r"（Xbar-R）或 "s"（Xbar-S）。method：auto（R 图用 R̄，S 图用 S̄）、rbar、sbar、pooled。"""
    subs, lab = _subgroups(x, groups, size)
    k = len(subs)
    _limit_n(k)
    m = _phase(k, phase1)
    base = subs[:m] if m else subs
    ns = np.array([s.size for s in subs])
    means = np.array([s.mean() for s in subs])
    ranges = np.array([np.ptp(s) for s in subs])
    sds = np.array([np.std(s, ddof=1) for s in subs])
    if spread == "r" and ns.max() > 25:
        raise StatsError("子组大小超过 25，请改用 Xbar-S 图")
    if method == "auto":
        method = "rbar" if spread == "r" else "sbar"
    if method == "rbar":
        est = float(np.mean([np.ptp(s) / d2(s.size) for s in base]))
        lbl = ("R̄ / d₂", "R̄ / d₂")
    elif method == "sbar":
        est = float(np.mean([np.std(s, ddof=1) / c4(s.size) for s in base]))
        lbl = ("S̄ / c₄", "S̄ / c₄")
    elif method == "pooled":
        dfs = sum(s.size - 1 for s in base)
        sp = math.sqrt(sum(float(np.sum((s - s.mean()) ** 2)) for s in base) / dfs)
        est = sp / c4(dfs + 1)
        lbl = ("合并标准差 Sp / c₄", "pooled SD Sp / c₄")
    else:
        raise StatsError("标准差估计方法须为 auto、rbar、sbar 或 pooled")
    sig = float(sigma) if sigma is not None else est
    if not sig > 0:
        raise StatsError("标准差估计为 0（数据全部相同？），无法画控制图")
    bn = np.array([s.size for s in base])
    center = float(mu) if mu is not None else float(np.sum([s.sum() for s in base]) / bn.sum())
    se = sig / np.sqrt(ns)
    panels = [_panel("Xbar", "子组均值", "Subgroup mean", means, center, center + 3 * se, center - 3 * se, se,
                     _tests(rules), lab, m)]
    if spread == "r":
        d2n = np.array([d2(int(v)) for v in ns])
        d3n = np.array([d3(int(v)) for v in ns])
        panels.append(_panel("R", "子组极差", "Subgroup range", ranges, d2n * sig, (d2n + 3 * d3n) * sig,
                             (d2n - 3 * d3n) * sig, d3n * sig, _tests(rules, True), lab, m, clip_low=0.0))
    else:
        c4n = np.array([c4(int(v)) for v in ns])
        ssd = np.sqrt(1 - c4n ** 2) * sig
        panels.append(_panel("S", "子组标准差", "Subgroup SD", sds, c4n * sig, c4n * sig + 3 * ssd,
                             c4n * sig - 3 * ssd, ssd, _tests(rules, True), lab, m, clip_low=0.0))
    return {"panels": panels, "estimates": {
        "mean": r(center), "sigma": r(sig), "sigma_estimated": r(est),
        "sigma_method": "已知 σ" if sigma is not None else lbl[0],
        "sigma_method_en": "known σ" if sigma is not None else lbl[1],
        "mean_known": mu is not None, "sigma_known": sigma is not None,
        "n_subgroups": k, "subgroup_size": int(ns[0]) if ns.min() == ns.max() else None,
        "subgroup_size_range": [int(ns.min()), int(ns.max())], "n_points": int(ns.sum()), "phase1": m}}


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
              p0: Optional[float] = None, labels: Optional[Sequence] = None) -> Dict[str, Any]:
    """chart = p / np / u / c / laney_p / laney_u。counts 为不合格品数或缺陷数，sizes 为样本量（检验单位数）。
    p0：已知的不合格品率或单位缺陷数（不估计）。"""
    c, s, idx = _counts_sizes(counts, sizes)
    lab_all = _labels(labels, len(np.asarray(counts)))
    lab = [lab_all[i] for i in idx]
    n = c.size
    _limit_n(n)
    m = _phase(n, phase1)
    cb, sb = (c[:m], s[:m]) if m else (c, s)
    tests = _tests(rules, True)
    est: Dict[str, Any] = {"n_points": n, "phase1": m, "p_known": p0 is not None}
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
            sdn = sd * s
            panel = _panel("NP", "不合格品数", "Defectives", c, pbar * s, pbar * s + 3 * sdn, pbar * s - 3 * sdn,
                           sdn, tests, lab, m, clip_low=0.0)
        else:
            y = c / s
            sz = 1.0
            if chart == "laney_p":
                sz = _sigma_z((cb / sb - pbar) / np.sqrt(pbar * (1 - pbar) / sb))
                est["sigma_z"] = r(sz)
            panel = _panel("P", "不合格品率" if chart == "p" else "不合格品率（Laney 调整）",
                           "Proportion defective" if chart == "p" else "Proportion (Laney adjusted)",
                           y, pbar, np.minimum(pbar + 3 * sd * sz, 1.0), pbar - 3 * sd * sz, sd * sz, tests, lab, m,
                           clip_low=0.0)
        if chart != "laney_p":
            est["dispersion"] = r(_sigma_z((cb / sb - pbar) / np.sqrt(pbar * (1 - pbar) / sb)))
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
                           tests, lab, m, clip_low=0.0)
        else:
            sz = 1.0
            if chart == "laney_u":
                sz = _sigma_z((cb / sb - ubar) / np.sqrt(ubar / sb))
                est["sigma_z"] = r(sz)
            panel = _panel("U", "单位缺陷数" if chart == "u" else "单位缺陷数（Laney 调整）",
                           "Defects per unit" if chart == "u" else "Defects per unit (Laney adjusted)",
                           c / s, ubar, ubar + 3 * sd * sz, ubar - 3 * sd * sz, sd * sz, tests, lab, m, clip_low=0.0)
        if chart != "laney_u":
            est["dispersion"] = r(_sigma_z((cb / sb - ubar) / np.sqrt(ubar / sb)))
    else:
        raise StatsError("计数型控制图须为 p、np、u、c、laney_p 或 laney_u")
    est["size_range"] = [r(s.min()), r(s.max())]
    return {"panels": [panel], "estimates": est}


def _sigma_z(z: np.ndarray) -> float:
    """Laney 的 σ_z = 标准化值的平均移动极差 / 1.128（衡量批间额外波动；≈1 表示没有过度离散）。"""
    z = z[np.isfinite(z)]
    if z.size < 2:
        return 1.0
    return float(np.mean(np.abs(np.diff(z)))) / d2(2)


# ------------------------------------------------------------------ 运行图与帕累托图
def run_chart(x, labels: Optional[Sequence] = None) -> Dict[str, Any]:
    """运行图：数据与中位线，附游程检验（围绕中位数的游程数检验聚集/混合，上下游程数检验趋势/振荡），
    正态近似，与 Minitab 运行图相同。"""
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
    for i, cat in enumerate(categories):
        if cat is None or cat == "":
            continue
        w = 1.0
        if counts is not None:
            w = counts[i]
            if w is None or not math.isfinite(float(w)):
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
    return {"bars": rows, "total": r(total), "n_categories": len(items), "vital_few": vital}
