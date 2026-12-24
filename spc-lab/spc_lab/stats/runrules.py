"""判异规则（Nelson 1984 的 8 项检验）：可选规则、可改参数，以及所选规则组合的在控 ARL₀。

规则定义（括号里是默认参数，按 Nelson 1984）：
  1. 1 个点落在中心线 kσ 以外（k = 3，即控制限）
  2. 连续 n 点落在中心线同一侧（n = 9，Nelson 的写法；“西方电气 4 条”预设用手册原文的 8 点）
  3. 连续 n 点持续上升或下降（n = 6）
  4. 连续 n 点上下交替（n = 14）
  5. n 点中有 m 点落在同侧 kσ 以外（2 of 3，k = 2）
  6. n 点中有 m 点落在同侧 kσ 以外（4 of 5，k = 1）
  7. 连续 n 点落在 ±kσ 以内（n = 15，k = 1）
  8. 连续 n 点落在 ±kσ 以外、两侧均可（n = 8，k = 1）
"西方电气 4 条"预设 = 规则 1、2、5、6，规则 2 用 8 点（Western Electric 1956 手册原文；9 点是 Nelson 的写法）。
“Nelson 8 条”预设和自选规则里规则 2 默认 9 点。预设各自的默认参数见 PRESET_PARAMS。

在控 ARL₀（正态、参数已知、各点独立）：
  - 只用规则 1：ARL₀ = 1 / (2Φ(−k))，k = 3 时为 370.4（解析值）。
  - 西方电气 4 条（1、2[8 点]、5、6）：Champ & Woodall (1987, Technometrics 29:393) 的马尔可夫链精确值 91.75；
    本模拟器 20 万次给出 91.4 ± 0.2，吻合。
  - Nelson 8 条：2,000,000 次模拟（种子 20261215，脚本见 tests/test_cc_round3.py 的说明）ARL₀ ≈ 73.5（SE ≈ 0.048，SDRL ≈ 68）。
    作为对照，规则 1、2[9 点]、5、6 的组合（旧版“西方电气 4 条”）同样 200 万次为 109.0（SE ≈ 0.075）。
  - 其他组合（含改过参数的预设）用蒙特卡洛模拟（向量化逐点推进，与 control.run_rules 的判定完全相同），
    默认 20,000 次，给出标准误，并按规则与参数缓存结果。
"""
from __future__ import annotations

import math
from collections import OrderedDict
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from ._util import StatsError
from .dist import norm_sf

RULE_DEFAULTS: "OrderedDict[int, Dict[str, float]]" = OrderedDict([
    (1, {"k": 3.0}),
    (2, {"n": 9}),
    (3, {"n": 6}),
    (4, {"n": 14}),
    (5, {"m": 2, "n": 3, "k": 2.0}),
    (6, {"m": 4, "n": 5, "k": 1.0}),
    (7, {"n": 15, "k": 1.0}),
    (8, {"n": 8, "k": 1.0}),
])
PRESETS = {"1": [1], "we": [1, 2, 5, 6], "nelson": [1, 2, 3, 4, 5, 6, 7, 8]}
# 预设与 RULE_DEFAULTS 不同的默认参数：西方电气手册的规则 2 是连续 8 点（Nelson 用 9 点）
PRESET_PARAMS: Dict[str, Dict[int, Dict[str, float]]] = {"we": {2: {"n": 8}}}

# 预设组合在默认参数下的 ARL₀（见模块说明；规则 1 单独时为解析值）
PRESET_ARL = {"1": {"arl": 370.398, "se": 0.0, "method": "exact"},
              "we": {"arl": 91.75, "se": 0.0, "method": "markov", "source": "Champ & Woodall (1987)"},
              "nelson": {"arl": 73.5, "se": 0.048, "method": "simulation", "reps": 2000000}}


def preset_defaults(preset: Optional[str] = None) -> Dict[int, Dict[str, float]]:
    """预设的完整默认参数（RULE_DEFAULTS 加上 PRESET_PARAMS 里该预设的改动）。"""
    out: Dict[int, Dict[str, float]] = {t: dict(v) for t, v in RULE_DEFAULTS.items()}
    for t, v in PRESET_PARAMS.get(preset or "", {}).items():
        out[t].update(v)
    return out

_N_MIN = {2: 2, 3: 3, 4: 4, 5: 2, 6: 2, 7: 2, 8: 2}


def describe(t: int, p: Optional[Dict[str, Any]] = None) -> Tuple[str, str]:
    """规则 t 在参数 p 下的中英文说明。"""
    q = dict(RULE_DEFAULTS[t])
    q.update(p or {})
    k = f"{q.get('k', 0):g}"
    n, m = int(q.get("n", 0)), int(q.get("m", 0))
    return {
        1: (f"1 个点落在 {k}σ 控制限外", f"1 point beyond {k}σ"),
        2: (f"连续 {n} 点落在中心线同一侧", f"{n} points in a row on one side of the centre line"),
        3: (f"连续 {n} 点持续上升或下降", f"{n} points in a row steadily increasing or decreasing"),
        4: (f"连续 {n} 点上下交替", f"{n} points in a row alternating up and down"),
        5: (f"{n} 点中有 {m} 点落在同侧 {k}σ 外", f"{m} of {n} points beyond {k}σ on the same side"),
        6: (f"{n} 点中有 {m} 点落在同侧 {k}σ 外", f"{m} of {n} points beyond {k}σ on the same side"),
        7: (f"连续 {n} 点落在 ±{k}σ 以内", f"{n} points in a row within ±{k}σ"),
        8: (f"连续 {n} 点落在 ±{k}σ 以外（两侧均可）", f"{n} points in a row beyond ±{k}σ (either side)"),
    }[t]


def _param_err(msg: str, t: int, name: str) -> StatsError:
    """判异规则参数的报错，带出错的参数（field = R{t}_{name}），网页据此贴到那个框旁（g2-05）。"""
    e = StatsError(msg)
    e.field = f"R{t}_{name}"
    return e


def normalize_params(params: Any, tests: Optional[Sequence[int]] = None,
                     preset: Optional[str] = None) -> Dict[int, Dict[str, float]]:
    """把用户给的规则参数 {规则号: {k/n/m: 值}} 检查后补全为完整参数；只返回与默认值不同的规则以外也保留全部。
    preset：预设名（如 "we"）；没给的参数取该预设的默认值（西方电气规则 2 为 8 点）。"""
    out: Dict[int, Dict[str, float]] = preset_defaults(preset)
    if params in (None, "", {}):
        return out
    if not isinstance(params, dict):
        raise StatsError("判异规则参数格式无效")
    for key, val in params.items():
        try:
            t = int(key)
        except (TypeError, ValueError):
            raise StatsError("判异规则编号须为 1–8")
        if t not in RULE_DEFAULTS:
            raise StatsError("判异规则编号须为 1–8")
        if not isinstance(val, dict):
            raise StatsError(f"规则 {t} 的参数格式无效")
        for name, v in val.items():
            if name not in RULE_DEFAULTS[t]:
                raise StatsError(f"规则 {t} 没有参数 {name}")
            if v in (None, ""):
                continue
            try:
                f = float(v)
            except (TypeError, ValueError):
                raise _param_err(f"规则 {t} 的参数 {name} 须为数字", t, name)
            if name == "k":
                if not 0.1 <= f <= 6:
                    raise _param_err(f"规则 {t} 的 σ 倍数须在 0.1 到 6 之间", t, name)
                out[t][name] = f
            else:
                if abs(f - round(f)) > 1e-9 or not 1 <= f <= 50:
                    raise _param_err(f"规则 {t} 的点数须为 1 到 50 的整数", t, name)
                out[t][name] = int(round(f))
        q = out[t]
        if "n" in q and q["n"] < _N_MIN[t]:
            raise _param_err(f"规则 {t} 的连续点数至少为 {_N_MIN[t]}", t, "n")
        if "m" in q and not 1 <= q["m"] <= q["n"]:
            raise _param_err(f"规则 {t}：m 须在 1 到 n 之间", t, "m")
    return out


def nondefault(params: Dict[int, Dict[str, float]], tests: Sequence[int],
               preset: Optional[str] = None) -> Dict[str, Dict[str, float]]:
    """只留下所选规则里改过的参数（输出用；与预设自己的默认值比较）。"""
    base = preset_defaults(preset)
    return {str(t): params[t] for t in tests if params.get(t) != base[t]}


# ------------------------------------------------------------------ 逐点判定（与 control.run_rules 相同）
def _runs(flags: np.ndarray, k: int) -> np.ndarray:
    out = np.zeros(len(flags), bool)
    c = 0
    for i, f in enumerate(flags):
        c = c + 1 if f else 0
        if c >= k:
            out[i] = True
    return out


def _m_of_k(flags: np.ndarray, m: int, k: int) -> np.ndarray:
    """最近 k 点（不足 k 点时用已有的点）中至少 m 点为真，且当前点为真。"""
    out = np.zeros(len(flags), bool)
    for i in range(len(flags)):
        if flags[i] and flags[max(0, i - k + 1):i + 1].sum() >= m:
            out[i] = True
    return out


def evaluate(zz: np.ndarray, yy: np.ndarray, up: np.ndarray, lo: np.ndarray, t: int,
             p: Dict[str, float]) -> np.ndarray:
    """对有效点序列（标准化值 zz、原值 yy、实际上下限 up/lo）判定规则 t，返回逐点布尔数组。"""
    d = np.sign(np.diff(yy))
    if t == 1:
        return (yy > up + 1e-12) | (yy < lo - 1e-12)
    if t == 2:
        return _runs(zz > 0, int(p["n"])) | _runs(zz < 0, int(p["n"]))
    if t == 3:
        inc = np.concatenate([[False], d > 0])
        dec = np.concatenate([[False], d < 0])
        return _runs(inc, int(p["n"]) - 1) | _runs(dec, int(p["n"]) - 1)
    if t == 4:
        alt = np.zeros(len(zz), bool)
        if len(d) >= 2:
            alt[2:] = (d[1:] * d[:-1]) < 0
        return _runs(alt, int(p["n"]) - 2)
    if t in (5, 6):
        k, m, n = p["k"], int(p["m"]), int(p["n"])
        return _m_of_k(zz > k, m, n) | _m_of_k(zz < -k, m, n)
    if t == 7:
        return _runs(np.abs(zz) < p["k"], int(p["n"]))
    if t == 8:
        return _runs(np.abs(zz) > p["k"], int(p["n"]))
    raise StatsError(f"没有第 {t} 条判异规则")


# ------------------------------------------------------------------ 在控 ARL₀ 的模拟
def simulate_arl(tests: Sequence[int], params: Optional[Dict[int, Dict[str, float]]] = None,
                 reps: int = 20000, seed: int = 20261215, max_len: int = 200000,
                 shift: float = 0.0, sampler: Optional[Any] = None) -> Dict[str, Any]:
    """独立 N(shift, 1) 序列上所选规则组合的运行长度（第一次报警所在的点号，从 1 数）。
    所有重复并行推进，逐点更新各规则的状态（游程计数、最近 n 点的标记窗口），与 evaluate 的判定一致。
    sampler(rng, size) 给出时，用它产生标准化值 z（例如泊松计数 (X − c̄)/√c̄），代替正态。"""
    tests = sorted({int(t) for t in tests})
    if not tests:
        raise StatsError("至少选 1 条判异规则")
    P = params or normalize_params(None)
    rng = np.random.default_rng(seed)
    R = int(reps)
    k1 = P[1]["k"]
    alive = np.arange(R)
    rl = np.full(R, np.nan)
    st: Dict[str, np.ndarray] = {}

    def zeros(name, shape=None, dtype=np.int32):
        st[name] = np.zeros(shape if shape else R, dtype)

    for name in ("r2p", "r2n", "r3i", "r3d", "r4", "r7", "r8"):
        zeros(name)
    st["prev"] = np.zeros(R)
    st["pd"] = np.zeros(R)
    for t in (5, 6):
        if t in tests:
            zeros(f"w{t}u", (R, int(P[t]["n"])), bool)
            zeros(f"w{t}d", (R, int(P[t]["n"])), bool)
    step = 0
    while alive.size and step < max_len:
        step += 1
        z = (sampler(rng, alive.size) if sampler is not None else rng.standard_normal(alive.size)) + shift
        sig = np.zeros(alive.size, bool)
        if 1 in tests:
            sig |= np.abs(z) > k1
        if 2 in tests:
            st["r2p"] = np.where(z > 0, st["r2p"] + 1, 0)
            st["r2n"] = np.where(z < 0, st["r2n"] + 1, 0)
            sig |= (st["r2p"] >= P[2]["n"]) | (st["r2n"] >= P[2]["n"])
        d = np.sign(z - st["prev"]) if step > 1 else np.zeros(alive.size)
        if 3 in tests:
            st["r3i"] = np.where(d > 0, st["r3i"] + 1, 0)
            st["r3d"] = np.where(d < 0, st["r3d"] + 1, 0)
            sig |= (st["r3i"] >= P[3]["n"] - 1) | (st["r3d"] >= P[3]["n"] - 1)
        if 4 in tests:
            alt = (d * st["pd"] < 0) if step > 2 else np.zeros(alive.size, bool)
            st["r4"] = np.where(alt, st["r4"] + 1, 0)
            sig |= st["r4"] >= P[4]["n"] - 2
        for t in (5, 6):
            if t in tests:
                k, m = P[t]["k"], P[t]["m"]
                for side, flag in (("u", z > k), ("d", z < -k)):
                    w = st[f"w{t}{side}"]
                    w[:, :-1] = w[:, 1:]
                    w[:, -1] = flag
                    sig |= flag & (w.sum(axis=1) >= m)
        if 7 in tests:
            st["r7"] = np.where(np.abs(z) < P[7]["k"], st["r7"] + 1, 0)
            sig |= st["r7"] >= P[7]["n"]
        if 8 in tests:
            st["r8"] = np.where(np.abs(z) > P[8]["k"], st["r8"] + 1, 0)
            sig |= st["r8"] >= P[8]["n"]
        st["pd"] = d
        st["prev"] = z
        if sig.any():
            rl[alive[sig]] = step
            keep = ~sig
            alive = alive[keep]
            for name, a in st.items():
                st[name] = a[keep]
    truncated = int(alive.size)
    if truncated:
        rl[alive] = max_len
    arl = float(np.mean(rl))
    se = float(np.std(rl, ddof=1) / math.sqrt(R)) if R > 1 else float("nan")
    return {"arl": arl, "se": se, "reps": R, "truncated": truncated, "sdrl": float(np.std(rl, ddof=1)),
            "method": "simulation"}


_CACHE: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()


def in_control_arl(tests: Sequence[int], params: Optional[Dict[int, Dict[str, float]]] = None,
                   reps: int = 20000, seed: int = 20261215) -> Dict[str, Any]:
    """所选规则组合的在控 ARL₀（正态、参数已知）。预设组合且参数为默认值时用高精度预算值，
    只有规则 1 时用解析值，其余模拟（结果缓存）。"""
    tests = sorted({int(t) for t in tests})
    P = params or normalize_params(None)
    used = {t: P[t] for t in tests}
    if tests == [1]:
        p = 2 * float(norm_sf(P[1]["k"]))
        return {"arl": 1.0 / p, "se": 0.0, "method": "exact", "tests": tests}
    for name, ts in PRESETS.items():
        base = preset_defaults(name)
        if tests == ts and name in PRESET_ARL and all(P[t] == base[t] for t in tests):
            return dict(PRESET_ARL[name], tests=tests, preset=name)
    key = repr((tests, sorted((t, sorted(v.items())) for t, v in used.items()), int(reps), seed))
    if key in _CACHE:
        out = dict(_CACHE[key], cached=True)
        return out
    out = simulate_arl(tests, P, reps=reps, seed=seed)
    out["tests"] = tests
    _CACHE[key] = out
    while len(_CACHE) > 200:
        _CACHE.popitem(last=False)
    return dict(out, cached=False)


def preset_note(rules: Any) -> str:
    return {"1": "规则 1", "we": "西方电气 4 条（1、2[8 点]、5、6）", "nelson": "Nelson 8 条"}.get(rules, "自选规则")
