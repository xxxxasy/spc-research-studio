"""多元控制图的实测数据分析（第 7 批）：Hotelling T²（第一阶段 / 第二阶段）、变量贡献，PCA 的 T² 与 SPE。

只用 numpy。数据是单个观测（每行一个时刻、每列一个变量），不处理子组。

控制限
- 第一阶段（用同一批数据估计均值和协方差，再回头检查这批数据）：
  UCL = (m−1)² / m · Beta_{1−α}(p/2, (m−p−1)/2)            Tracy, Young & Mason (1992)
- 第二阶段（用前 m 行参考数据估计，监控之后的新观测）：
  UCL = p(m+1)(m−1) / (m(m−p)) · F_{1−α}(p, m−p)
- 协方差可选“逐差估计” S₂ = VᵀV / (2(m−1))（V 为相邻两行之差，Sullivan & Woodall 1996），
  第一阶段数据里有持续偏移时比普通 S 更不容易被“稀释”；这时控制限仍用上面的公式，是近似值。
- 变量贡献：cⱼ = (xⱼ − x̄ⱼ)·[S⁻¹(x − x̄)]ⱼ，各变量贡献之和正好等于 T²；另给单变量 tⱼ² = (xⱼ − x̄ⱼ)²/sⱼⱼ。
- PCA：在相关矩阵上做主成分，T² 只看前 k 个主成分（控制限同上，p 换成 k），SPE（Q 统计量）看
  残差，控制限用 Jackson & Mudholkar (1979) 的近似。
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence

import numpy as np

from ._util import StatsError, r
from .dist import beta_ppf, f_ppf, norm_ppf

MAX_VARS = 30
MAX_ROWS = 20000


def _matrix(X: Any, names: Sequence[str]) -> np.ndarray:
    A = np.asarray(X, dtype=float)
    if A.ndim != 2 or A.shape[1] != len(names):
        raise StatsError("数据须为二维表：每行一个时刻，每列一个变量")
    if not 2 <= A.shape[1] <= MAX_VARS:
        raise StatsError(f"变量须在 2 到 {MAX_VARS} 个之间")
    if A.shape[0] > MAX_ROWS:
        raise StatsError(f"最多 {MAX_ROWS} 行")
    return A


def _cov(A: np.ndarray, method: str) -> np.ndarray:
    m = A.shape[0]
    if method == "successive":
        V = np.diff(A, axis=0)
        return V.T @ V / (2 * (m - 1))
    if method == "classic":
        return np.cov(A, rowvar=False, ddof=1)
    raise StatsError("协方差估计须为 classic 或 successive")


def _inv(S: np.ndarray, names: Sequence[str]) -> np.ndarray:
    d = np.sqrt(np.diag(S))
    if np.any(d <= 0):
        bad = [n for n, v in zip(names, d) if v <= 0]
        raise StatsError(f"变量「{'、'.join(bad)}」在参考数据里没有波动")
    R = S / np.outer(d, d)
    cond = np.linalg.cond(R)
    if not math.isfinite(cond) or cond > 1e10:
        raise StatsError("变量之间几乎完全线性相关（协方差矩阵接近奇异），请去掉重复或可由其他列算出的变量，或改用 PCA")
    return np.linalg.inv(S)


def _ucl_phase1(m: int, p: int, alpha: float) -> float:
    return (m - 1) ** 2 / m * beta_ppf(1 - alpha, p / 2, (m - p - 1) / 2)


def _ucl_phase2(m: int, p: int, alpha: float) -> float:
    return p * (m + 1) * (m - 1) / (m * (m - p)) * float(f_ppf(1 - alpha, p, m - p))


def _contrib(D: np.ndarray, Sinv: np.ndarray, S: np.ndarray) -> Dict[str, np.ndarray]:
    W = D @ Sinv                       # 每行 S⁻¹(x − x̄)
    c = D * W                          # 各变量贡献，按行求和 = T²
    t2 = np.einsum("ij,ij->i", D, W)
    uni = D ** 2 / np.diag(S)          # 单变量 t²
    return {"t2": t2, "contrib": c, "uni": uni}


def hotelling(X: Any, names: Sequence[str], phase: str = "phase1", ref_rows: Optional[int] = None,
              alpha: float = 0.0027, cov: str = "classic", iterate: int = 0,
              labels: Optional[Sequence[Any]] = None) -> Dict[str, Any]:
    """Hotelling T² 控制图。phase1：全部行既估计又检查，可迭代剔除报警点后重估（最多 iterate 轮）；
    phase2：前 ref_rows 行为参考数据，估计参数后监控其余各行（参考行也画出，作为第一阶段检查）。"""
    A = _matrix(X, names)
    ok = np.all(np.isfinite(A), axis=1)
    n, p = A.shape
    if not 0 < alpha < 0.5:
        raise StatsError("α 须在 0 到 0.5 之间")
    if phase not in ("phase1", "phase2"):
        raise StatsError("阶段须为 phase1 或 phase2")
    idx = np.arange(n)
    if phase == "phase2":
        if ref_rows is None:
            raise StatsError("第二阶段需要指定参考数据的行数")
        ref_rows = int(ref_rows)
        if n - 1 < p + 2:   # 数据本身太少：不说“须在 5 到 0 之间”这种自相矛盾的话
            raise StatsError(f"数据只有 {n} 行，太少：{p} 个变量的第二阶段至少要 {p + 3} 行（参考数据 {p + 2} 行，之后还要有监控数据）")
        if not p + 2 <= ref_rows < n:
            raise StatsError(f"参考数据行数须在 {p + 2} 到 {n - 1} 之间")
        ref_mask = (idx < ref_rows) & ok
    else:
        ref_mask = ok.copy()
    m = int(ref_mask.sum())
    if m < p + 2:
        raise StatsError(f"完整的参考行只有 {m} 行，{p} 个变量至少需要 {p + 2} 行（建议 ≥ {max(20, 5 * p)} 行）")
    if not 0 <= int(iterate) <= 10:
        raise StatsError("重估轮数须在 0 到 10 之间")

    removed: List[int] = []
    rounds: List[Dict[str, Any]] = []
    use = ref_mask.copy()
    for k in range(int(iterate) + 1):
        Ar = A[use]
        mu = Ar.mean(axis=0)
        S = _cov(Ar, cov)
        Sinv = _inv(S, names)
        m = int(use.sum())
        if m < p + 2:
            raise StatsError("剔除报警点后剩下的参考行太少")
        ucl1 = _ucl_phase1(m, p, alpha)
        D = A - mu
        D[~ok] = 0.0
        t2_ref = _contrib(D[use], Sinv, S)["t2"]
        out_ref = np.flatnonzero(use)[t2_ref > ucl1]
        rounds.append({"round": k + 1, "m": m, "ucl": r(ucl1), "flagged": int(out_ref.size)})
        if phase == "phase2" or k == int(iterate) or out_ref.size == 0:
            break
        removed.extend(int(i) for i in out_ref)
        use[out_ref] = False

    parts = _contrib(D, Sinv, S)
    t2 = np.where(ok, parts["t2"], np.nan)
    ucl2 = _ucl_phase2(m, p, alpha) if phase == "phase2" else None
    ucl_each = np.where(idx < (ref_rows if phase == "phase2" else n), ucl1, ucl2 if ucl2 is not None else ucl1)
    flag = ok & (t2 > ucl_each)
    lab = list(labels) if labels is not None and len(labels) == n else [i + 1 for i in range(n)]

    flagged = []
    for i in np.flatnonzero(flag)[:500]:
        c = parts["contrib"][i]
        order = np.argsort(-c)
        share = c / t2[i] if t2[i] > 0 else c * 0
        flagged.append({"i": int(i), "label": lab[i], "t2": r(t2[i]), "ucl": r(ucl_each[i]),
                        "top": [{"var": names[j], "contrib": r(c[j]), "share": r(share[j], 4),
                                 "uni_t2": r(parts["uni"][i, j]), "z": r(D[i, j] / math.sqrt(S[j, j]), 4)}
                                for j in order[:3]]})
    # 报警点的平均贡献占比：看哪个变量最常“背锅”
    if flag.any():
        sh = parts["contrib"][flag] / t2[flag][:, None]
        mean_share = np.clip(sh, 0, None).mean(axis=0)
        lead = np.bincount(np.argmax(parts["contrib"][flag], axis=1), minlength=p)
    else:
        mean_share = np.zeros(p)
        lead = np.zeros(p, int)
    lead_new = None
    if phase == "phase2":
        fn = flag & (idx >= ref_rows)
        lead_new = (np.bincount(np.argmax(parts["contrib"][fn], axis=1), minlength=p) if fn.any()
                    else np.zeros(p, int))

    sd = np.sqrt(np.diag(S))
    corr = S / np.outer(sd, sd)
    first_ph2 = None
    if phase == "phase2":
        f2 = np.flatnonzero(flag & (idx >= ref_rows))
        first_ph2 = int(f2[0]) if f2.size else None
    return {
        "method": "hotelling", "phase": phase, "cov": cov, "alpha": alpha, "p": p, "n": n, "m": m,
        "ref_rows": ref_rows, "names": list(names), "labels": lab,
        "t2": [r(v) for v in t2], "ucl": r(ucl1) if phase == "phase1" else None,
        "ucl_phase1": r(ucl1), "ucl_phase2": r(ucl2) if ucl2 is not None else None,
        "flags": [int(i) for i in np.flatnonzero(flag)], "n_flagged": int(flag.sum()),
        "n_flagged_ref": int((flag & (idx < (ref_rows if phase == "phase2" else n))).sum()),
        "n_flagged_new": int((flag & (idx >= ref_rows)).sum()) if phase == "phase2" else None,
        "n_new": int(n - ref_rows) if phase == "phase2" else None,
        "first_new_flag": first_ph2, "first_new_label": lab[first_ph2] if first_ph2 is not None else None,
        "flagged": flagged, "removed": removed, "rounds": rounds,
        "mean": [r(v) for v in mu], "sd": [r(v) for v in sd],
        "corr": [[r(v, 4) for v in row] for row in corr],
        "mean_share": [r(v, 4) for v in mean_share], "lead_count": [int(v) for v in lead],
        "lead_count_new": [int(v) for v in lead_new] if lead_new is not None else None,
        "missing_rows": int((~ok).sum()),
        "contrib": [[r(v, 5) for v in parts["contrib"][i]] for i in range(n)] if n <= 3000 else None,
    }


def _spe_limit(lam_rest: np.ndarray, alpha: float) -> float:
    """Jackson & Mudholkar (1979) 的 SPE 控制限。"""
    t1, t2, t3 = (float(np.sum(lam_rest ** k)) for k in (1, 2, 3))
    if t1 <= 0:
        return 0.0
    h0 = 1 - 2 * t1 * t3 / (3 * t2 ** 2)
    if h0 <= 0:   # 极端情形退回到 Box 的 χ² 近似
        g, h = t2 / t1, t1 ** 2 / t2
        from .dist import chi2_ppf
        return g * float(chi2_ppf(1 - alpha, h))
    z = float(norm_ppf(1 - alpha))
    return t1 * (z * math.sqrt(2 * t2 * h0 ** 2) / t1 + 1 + t2 * h0 * (h0 - 1) / t1 ** 2) ** (1 / h0)


def pca_monitor(X: Any, names: Sequence[str], ref_rows: Optional[int] = None, n_components: Optional[int] = None,
                var_target: float = 0.85, alpha: float = 0.0027, labels: Optional[Sequence[Any]] = None) -> Dict[str, Any]:
    """PCA 监控：参考数据（前 ref_rows 行，不给则全部）标准化后在相关矩阵上做主成分。"""
    A = _matrix(X, names)
    n, p = A.shape
    ok = np.all(np.isfinite(A), axis=1)
    if not 0 < alpha < 0.5:
        raise StatsError("α 须在 0 到 0.5 之间")
    m0 = n if ref_rows is None else int(ref_rows)
    if n < p + 2:
        raise StatsError(f"数据只有 {n} 行，太少：{p} 个变量至少要 {p + 2} 行")
    if not p + 2 <= m0 <= n:
        raise StatsError(f"参考数据行数须在 {p + 2} 到 {n} 之间")
    ref = (np.arange(n) < m0) & ok
    m = int(ref.sum())
    Ar = A[ref]
    mu, sd = Ar.mean(axis=0), Ar.std(axis=0, ddof=1)
    if np.any(sd <= 0):
        raise StatsError("有变量在参考数据里没有波动")
    Z = (A - mu) / sd
    Z[~ok] = 0.0
    R = np.corrcoef(Ar, rowvar=False)
    lam, P = np.linalg.eigh(R)
    order = np.argsort(lam)[::-1]
    lam, P = np.clip(lam[order], 0, None), P[:, order]
    cum = np.cumsum(lam) / lam.sum()
    if n_components is None:
        if not 0.5 <= var_target < 1:
            raise StatsError("累计方差目标须在 0.5 到 1 之间")
        k_req = int(np.searchsorted(cum, var_target - 1e-12) + 1)
    else:
        k_req = int(n_components)
    # 为了给 SPE 留下残差空间，主成分最多取 p − 1 个；被压回时把这件事和实际累计比例一起报告
    k = max(1, min(k_req, p - 1))
    k_capped = k_req > p - 1
    T = Z @ P[:, :k]
    t2 = np.sum(T ** 2 / lam[:k], axis=1)
    E = Z - T @ P[:, :k].T
    spe = np.sum(E ** 2, axis=1)
    ucl_t2 = _ucl_phase1(m, k, alpha) if ref_rows is None else _ucl_phase2(m, k, alpha)
    # 参考行本身参与了估计：它们按第一阶段的 Beta 限判断（以前给了参考行数时参考行也按第二阶段 F 限判断）
    ucl_t2_ref = _ucl_phase1(m, k, alpha)
    ucl_t2_row = np.where(np.arange(n) < m0, ucl_t2_ref, ucl_t2)
    ucl_spe = _spe_limit(lam[k:], alpha)
    pca_notes = ["T² 的 Beta / F 限把保留的主成分得分当作独立正态，SPE 限用 Jackson–Mudholkar 近似：两者都是近似的，"
                 "参考数据少时第二阶段的实际误报率可能明显偏离名义 α。",
                 ]
    tie_tol = 0.05 * float(lam[0])
    if k < p and abs(float(lam[k - 1]) - float(lam[k])) <= tie_tol:
        pca_notes.append(f"第 {k} 和第 {k + 1} 个特征值几乎相等（{lam[k - 1]:.3g} 与 {lam[k]:.3g}）：保留与舍弃的方向在样本间不稳定，"
                         "T² 与 SPE 的误报率会偏离名义值（模拟：重特征值时 SPE 约为名义值的 1.8 倍，T² 约为 0.55 倍）；"
                         "可以改保留主成分数，或直接用 Hotelling T² 图。")
    f_t2 = ok & (t2 > ucl_t2_row)
    f_spe = ok & (spe > ucl_spe)
    lab = list(labels) if labels is not None and len(labels) == n else [i + 1 for i in range(n)]
    flagged = []
    for i in np.flatnonzero(f_t2 | f_spe)[:500]:
        ce = E[i] ** 2
        ct = Z[i] * (P[:, :k] @ (T[i] / lam[:k]))   # 各变量对 T² 的贡献（Westerhuis 等），求和等于 T²
        top_spe = np.argsort(-ce)[:3]
        flagged.append({"i": int(i), "label": lab[i], "t2": r(t2[i]), "spe": r(spe[i]),
                        "in_t2": bool(f_t2[i]), "in_spe": bool(f_spe[i]),
                        "top_spe": [{"var": names[j], "share": r(ce[j] / spe[i] if spe[i] > 0 else 0, 4)} for j in top_spe],
                        "top_t2": [{"var": names[j], "contrib": r(ct[j])} for j in np.argsort(-ct)[:3]]})
    # 超限计数按段给出：参考段（估计参数用的行）和监控段（之后的行），T²、SPE、任一（联合）三项同一范围
    rows = np.arange(n)
    seg_ref = ok & (rows < m0)
    seg_mon = ok & (rows >= m0)
    cnt = lambda seg: {"rows": int(seg.sum()), "t2": int((f_t2 & seg).sum()), "spe": int((f_spe & seg).sum()),
                       "joint": int(((f_t2 | f_spe) & seg).sum())}
    joint_rate = 1.0 - (1.0 - alpha) ** 2          # 两图任一超限的名义概率（按两图独立近似）
    return {
        "method": "pca", "alpha": alpha, "p": p, "n": n, "m": m, "k": k, "ref_rows": ref_rows, "names": list(names),
        "k_requested": k_req, "k_capped": bool(k_capped), "var_target": None if n_components is not None else var_target,
        "achieved_var": r(float(cum[k - 1]), 6),
        "target_met": None if n_components is not None else bool(cum[k - 1] >= var_target - 1e-12),
        "counts": {"ref": cnt(seg_ref), "monitor": cnt(seg_mon) if ref_rows is not None else None},
        "joint_alpha": r(joint_rate, 6), "expected_ref_joint": r(joint_rate * int(seg_ref.sum()), 4),
        "labels": lab, "eigen": [r(v) for v in lam], "explained": [r(v, 4) for v in lam / lam.sum()],
        "cumulative": [r(v, 4) for v in cum],
        "loadings": [[r(v, 4) for v in P[j, :k]] for j in range(p)],
        "t2": [r(v) if ok[i] else None for i, v in enumerate(t2)], "spe": [r(v) if ok[i] else None for i, v in enumerate(spe)],
        "ucl_t2": r(ucl_t2), "ucl_spe": r(ucl_spe),
        "ucl_t2_ref": r(ucl_t2_ref) if ref_rows is not None else None, "notes": pca_notes,
        "flags_t2": [int(i) for i in np.flatnonzero(f_t2)], "flags_spe": [int(i) for i in np.flatnonzero(f_spe)],
        "n_flag_t2": int(f_t2.sum()), "n_flag_spe": int(f_spe.sum()), "flagged": flagged,
        "n_flag_ref": int(((f_t2 | f_spe) & ref).sum()),
        "n_flag_new": int(((f_t2 | f_spe) & ~(np.arange(n) < m0)).sum()) if ref_rows is not None else None,
        "missing_rows": int((~ok).sum()),
    }
