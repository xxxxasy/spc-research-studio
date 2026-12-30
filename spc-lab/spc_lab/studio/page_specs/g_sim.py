"""AI 操作页面 · 仿真实验组：“单条路径与 ARL”页（data-tab="sim"，页面在 static/sim.js）上要填参数、点运行的功能。

- run_arl_study：右侧“蒙特卡洛 ARL 比较”，参数选“已知（理想情形）”，点“运行蒙特卡洛”
- arl_estimated：同一块，参数选“估计参数（第一阶段样本）”，点“运行蒙特卡洛”
- phase1_size：同一块估计参数模式下的“第一阶段样本量建议”
- vsi_study：“可变抽样间隔 / 可变样本量 (VSI/VSS)”一块，点“计算 ATS / AATS”
（单条路径 run_path_demo 在 page_drive.py 里；过程、故障、控制图三块输入框四个功能共用，补默认值和检查也共用。）

页面默认值：页面刚打开时套用第一个预设场景“独立正态 · 均值小偏移”（presets.py PRESETS[0]，sim.js applyPreset）：
故障均值偏移、δ 0.5、τ 100，控制图 Shewhart、EWMA（λ=0.1）、CUSUM（k=0.5），偏移量 0.25, 0.5, 0.75, 1, 1.5, 2, 3；
其余见 index.html 的 tab-sim（精度“标准”、参数“已知”、第一阶段 m 50、n 1、ε 0.1、p 0.1、VSI 一块 X̄ 图、w 0.67、
目标 370.4、n0 = n1 = n2 = 5、d2 0.1、d1 1.9、匹配、偏移 0.25, 0.5, 1, 2、模拟 0 条）。
"""
from __future__ import annotations

import json
import math
from typing import Any, Dict, List, Optional, Tuple

from .. import page_drive as PD          # 载入时 page_drive 还没定义完：函数里用 PD.xxx（运行时都已定义）
from ..page_drive import (_p, SIM_PROCESS_PARAMS, SIM_FAULT_EXTRA, SIM_FAULT_NAMES, SIM_TARGET, SIM_SEED,
                          SIM_DEFAULT_CHARTS)

TITLE = "单条路径与 ARL"
# 页面“精度”三档对应的重复次数（sim.js SIZES：校准、在控验证、每个偏移）
SIZES = {"fast": (2000, 2000, 1000), "std": (5000, 5000, 3000), "fine": (20000, 20000, 10000)}
PREC_NAMES = {"fast": "快速估计（粗估）", "std": "标准", "fine": "精细（较慢）"}
ARL_DELTAS = [0.25, 0.5, 0.75, 1.0, 1.5, 2.0, 3.0]       # 预设场景的偏移量（页面“偏移量 δ”框的默认内容）
VSI_DELTAS = [0.25, 0.5, 1.0, 2.0]                        # VSI 一块“偏移 δ”框的默认内容
SIGMA_EST = {"mr": "MR̄/d2（平均移动极差）", "sd": "S/c4（样本标准差）", "sbar": "S̄/c4（子组标准差平均）",
             "rbar": "R̄/d2（子组极差平均）", "pooled": "合并标准差 Sp/c4"}
LIMITS = {"known": "代入法（把估计值当真值）", "aarl": "调整到 AARL = 目标", "gicp": "GICP 调整",
          "bootstrap": "自助法调整（Shewhart）"}
ARL_FAULTS = {k: v for k, v in SIM_FAULT_NAMES.items() if k != "none"}


def _fault_common(tau_hi: int) -> List[Dict[str, Any]]:
    return [
        _p("fault.type", "故障", "mean_shift", kind="choice", choices=ARL_FAULTS),
        _p("fault.deltas", "偏移量 δ（逗号分隔）", ARL_DELTAS, kind="list"),
        _p("fault.tau", "故障从第几个点开始 τ", 100, kind="int", hard=(1, tau_hi, True, True)),
    ] + SIM_FAULT_EXTRA


def _phase1(limits_default: Optional[str]) -> List[Dict[str, Any]]:
    return [
        _p("phase1.m", "第一阶段样本量 m", 50, kind="int", hard=(2, 20000, True, True), warn=(20, 5000)),
        _p("phase1.n", "子组大小 n", 1, kind="int", hard=(1, 25, True, True)),
        _p("phase1.sigma_est", "σ 估计", kind="choice", choices=SIGMA_EST),            # 默认随 n 变（见 _extra_phase1）
        _p("phase1.limits", "控制限", limits_default, kind="choice", choices=LIMITS),  # None：随控制图张数变
        _p("phase1.eps", "ε", 0.1, hard=(0, 1, True, False), warn=(0, 0.9)),
        _p("phase1.p", "p", 0.1, hard=(0, 0.5, False, False), warn=(0.01, 0.49)),
    ]


def _has_ml(a: Dict[str, Any]) -> bool:
    cs = a.get("charts") if isinstance(a.get("charts"), list) else []
    if not any(isinstance(c, dict) and c.get("type") == "library" for c in cs):
        return False
    lib = PD._lib_methods()
    return any(isinstance(c, dict) and (lib.get(str(c.get("method"))) or {}).get("family") == "ml" for c in cs)


ARL_PARAMS = SIM_PROCESS_PARAMS + _fault_common(10 ** 5) + [
    SIM_TARGET, SIM_SEED,
    _p("n_cal", "校准重复次数", kind="int", hard=(500, 20000, True, True), when=lambda a: False),
    _p("n_val", "在控验证重复次数", kind="int", hard=(500, 20000, True, True), when=lambda a: False),
    _p("n_oc", "每个偏移的重复次数", kind="int", hard=(200, 20000, True, True), when=lambda a: False),
    _p("steady", "τ > 1 时的口径", "conditional", kind="choice",
       choices={"conditional": "条件 CED（只计 τ 前没有误报的运行）", "cyclic": "循环稳态（τ 前误报后重置继续）"},
       when=lambda a: int(((a.get("fault") or {}).get("tau")) or 1) > 1),
    _p("ml_reps", "机器学习图：训练样本重复次数", 1, kind="int", hard=(1, 20, True, True), warn=(1, 10), when=_has_ml),
]
EST_PARAMS = SIM_PROCESS_PARAMS + _fault_common(2000) + [
    SIM_TARGET, SIM_SEED,
    _p("precision", "精度", "std", kind="choice", choices=PREC_NAMES),
] + _phase1(None)
P1_PARAMS = SIM_PROCESS_PARAMS + [
    SIM_TARGET, SIM_SEED,
    _p("precision", "精度", "std", kind="choice", choices=PREC_NAMES),
] + _phase1("known") + [
    _p("criterion", "样本量建议的准则", "sdarl", kind="choice",
       choices={"sdarl": "SDARL / 目标 ≤ 水平", "prob": "P(CARL₀ ≥ (1−ε)目标) ≥ 1−p"}),
    _p("level", "水平（SDARL 准则用）", 0.1, hard=(0.01, 1, True, True), when=lambda a: a.get("criterion", "sdarl") == "sdarl"),
    _p("m_max", "搜索上限 m", kind="int", hard=(10, 20000, True, True), when=lambda a: False),
]


def _is_ewma(a):
    return a.get("chart", "xbar") == "ewma"


VSI_PARAMS = [
    _p("chart", "控制图", "xbar", kind="choice", choices={"xbar": "Shewhart X̄", "ewma": "EWMA"}),
    _p("lam", "λ", 0.1, hard=(0, 1, False, True), warn=(0.05, 0.3), when=_is_ewma),
    _p("w", "警戒限 w", 0.67, hard=(0, 1e6, False, True)),
    _p("target_arl0", "目标 ARL₀（定 h）", 370.4, hard=(10, 2000, True, True), warn=(50, 2000)),
    _p("n0", "固定方案样本量 n0", 5, kind="int", hard=(1, 100, True, True)),
    _p("n1", "宽松档 n1", 5, kind="int", hard=(1, 100, True, True)),
    _p("n2", "加紧档 n2", 5, kind="int", hard=(1, 100, True, True)),
    _p("d2", "短间隔 d2", 0.1, hard=(0, 100, False, True)),
    _p("d1", "长间隔 d1", 1.9, hard=(0, 100, False, True), when=lambda a: a.get("match", True) is False),
    _p("match", "d1 的取法（匹配在控 ATS）", True, kind="bool"),
    _p("deltas", "偏移 δ（逗号分隔）", VSI_DELTAS, kind="list"),
    _p("n_sim", "蒙特卡洛核对（路径数）", 0, kind="int", hard=(0, 20000, True, True), warn=(0, 5000)),
    SIM_SEED,
]


# ---------------------------------------------------------------- 补默认值之后的整理
def _deltas(v: Any, label: str, lo: float = -10, hi: float = 10) -> List[float]:
    if not isinstance(v, list) or not 1 <= len(v) <= 12:
        raise PD.PageInputError(f"{label}须为 1–12 个数字的列表")
    q = _p("deltas", label + "里的值", hard=(lo, hi, True, True))
    return [PD._check_value(q, x)[0] for x in v]


def _used_set(used: List[Dict[str, Any]], name: str, label: str, value: Any, text: str) -> None:
    used[:] = [u for u in used if u["name"] != name]
    used.append({"name": name, "label": label, "value": value, "text": text})


def _extra_fault(a, full, used, warns):
    f = full.setdefault("fault", {})
    f["deltas"] = _deltas(f.get("deltas"), "偏移量 δ")
    for u in used:
        if u["name"] == "fault.deltas":
            u["text"] = ", ".join(PD._fmt(float(x)) for x in f["deltas"])
    f.pop("delta", None)                  # 蒙特卡洛不用“δ（单条演示用）”


def _extra_phase1(a, full, used, warns, n_charts: int):
    p1 = full.setdefault("phase1", {})
    n = int(p1.get("n") or 1)
    given = (a.get("phase1") or {}) if isinstance(a.get("phase1"), dict) else {}
    if given.get("sigma_est") is None:
        p1["sigma_est"] = "mr" if n == 1 else "sbar"      # 页面：σ 估计下拉框的第一项随 n 变
        _used_set(used, "phase1.sigma_est", "σ 估计", p1["sigma_est"], SIGMA_EST[p1["sigma_est"]])
    elif n == 1 and p1["sigma_est"] not in ("mr", "sd"):
        raise PD.PageInputError("个体值（n = 1）的 σ 只能用 mr（平均移动极差）或 sd（样本标准差）估计")
    elif n > 1 and p1["sigma_est"] not in ("sbar", "rbar", "pooled"):
        raise PD.PageInputError("子组（n > 1）的 σ 用 sbar、rbar 或 pooled 估计")
    if p1.get("limits") is None:
        p1["limits"] = "aarl" if n_charts >= 2 else "known"   # 页面：比较两张以上的图时默认调整到 AARL = 目标
        _used_set(used, "phase1.limits", "控制限", p1["limits"],
                  LIMITS[p1["limits"]] + ("（比较两张以上的图时页面默认）" if n_charts >= 2 else ""))
    m = int(p1.get("m") or 50)
    if m * n > 50000:
        raise PD.PageInputError(f"第一阶段观测总数 m × n = {m * n} 没法计算：不能超过 50000，这一步没有运行")
    dim = PD._sim_dim(full)
    if dim > 1 and m * n <= dim + 1:
        raise PD.PageInputError(f"{dim} 维过程的第一阶段至少需要 {dim + 2} 个观测才能估计协方差矩阵（现在 m × n = {m * n}），这一步没有运行")


def _arl_extra(a, full, used, warns):
    PD.resolve_sim_extra(a, full, used, warns)
    _extra_fault(a, full, used, warns)
    full["charts"] = PD.resolve_sim_charts(a.get("charts"), full, used, warns, default=SIM_DEFAULT_CHARTS)
    given = {k: a.get(k) for k in ("n_cal", "n_val", "n_oc") if a.get(k) is not None}
    pick = next((k for k in ("std", "fast", "fine") if all(SIZES[k][i] == given[n] for i, n in
                                                         enumerate(("n_cal", "n_val", "n_oc")) if n in given)), None)
    base = SIZES[pick or "std"]
    for i, n in enumerate(("n_cal", "n_val", "n_oc")):
        if n not in given:
            full[n] = base[i]
    if not given:
        used.append({"name": "precision", "label": "精度", "value": "std",
                     "text": "标准（校准 5000、在控验证 5000、每个偏移 3000 次）"})
    elif pick and len(given) < 3:
        used.append({"name": "precision", "label": "精度", "value": pick,
                     "text": f"{PREC_NAMES[pick]}（校准 {full['n_cal']}、在控验证 {full['n_val']}、每个偏移 {full['n_oc']} 次）"})
    tau = int(full["fault"].get("tau") or 1)
    if full.get("steady") == "cyclic":
        if tau <= 1:
            raise PD.PageInputError("循环稳态口径需要故障起点 τ > 1，这一步没有运行")
        if tau < 50:
            warns.append(f"循环稳态口径建议 τ ≥ 50（现在 τ = {tau}），已照你的值运行")


def _est_extra(a, full, used, warns):
    PD.resolve_sim_extra(a, full, used, warns)
    _extra_fault(a, full, used, warns)
    full["charts"] = PD.resolve_sim_charts(a.get("charts"), full, used, warns, default=SIM_DEFAULT_CHARTS)
    _extra_phase1(a, full, used, warns, len(full["charts"]))
    if full.get("precision") == "fast":
        warns.append("精度选了“快速估计（粗估）”：结果误差较大，标“粗估”的图不要当正式数字引用")


def _p1_extra(a, full, used, warns):
    PD.resolve_sim_extra(a, full, used, warns)
    ch = a.get("chart")
    if not isinstance(ch, dict):
        raise PD.PageInputError("第一阶段样本量建议要指定一张控制图（chart，写法同 charts 里的一项）")
    full["chart"] = PD.resolve_sim_charts([ch], full, used, warns, name="chart")[0]
    for u in used:
        if u["name"].startswith("chart[0]."):
            u["name"] = "chart." + u["name"][len("chart[0]."):]
    _extra_phase1(a, full, used, warns, 1)


def _vsi_extra(a, full, used, warns):
    if not isinstance(full.get("match"), bool):
        raise PD.PageInputError(f"d1 的取法 match 须为 true（匹配在控 ATS）或 false（用给的 d1），收到“{full.get('match')}”")
    if not full["match"] and a.get("d1") is None:
        full["d1"] = 1.9
        _used_set(used, "d1", "长间隔 d1", 1.9, "1.9")
    full["deltas"] = _deltas(full.get("deltas"), "偏移 δ", -1e6, 1e6)
    for u in used:
        if u["name"] == "deltas":
            u["text"] = ", ".join(PD._fmt(float(x)) for x in full["deltas"])
        if u["name"] == "match":
            u["text"] = "匹配：在控 ATS 与固定方案相同"
    if full["n1"] > full["n2"]:
        raise PD.PageInputError(f"样本量须满足 n1 ≤ n2（现在 n1 = {full['n1']}，n2 = {full['n2']}），这一步没有运行")
    d1 = full.get("d1", 1.9)
    if full["d2"] > d1:
        raise PD.PageInputError(f"抽样间隔须满足 d2 ≤ d1（现在 d2 = {PD._fmt(full['d2'])}，d1 = {PD._fmt(d1)}"
                                + ("，d1 是页面默认值" if a.get("d1") is None else "") + "），这一步没有运行")


# ---------------------------------------------------------------- 页面填不了的情形
def _arl_drivable(params):
    why = PD.sim_drivable(params)
    if why:
        return why
    trip = tuple(params.get(k) for k in ("n_cal", "n_val", "n_oc"))
    if trip not in SIZES.values():
        return ("“单条路径与 ARL”页只有“精度”三档（快速 2000/2000/1000、标准 5000/5000/3000、精细 20000/20000/10000 次），"
                f"填不了校准 {trip[0]}、验证 {trip[1]}、每个偏移 {trip[2]} 次")
    return None


def _p1_drivable(params):
    why = PD.sim_drivable(params)
    if why:
        return why
    if params.get("precision") == "fine":
        return "“单条路径与 ARL”页的第一阶段样本量建议只有快速、标准两档（精度选“精细”时页面也按标准算）"
    if params.get("m_max") is not None:
        return "“单条路径与 ARL”页没有“搜索上限 m”这个输入框"
    return None


def _vsi_drivable(params):
    extra = [k for k in ("h", "start", "states") if params.get(k) is not None]
    if extra:
        return "VSI / VSS 一块没有这些输入框：" + "、".join(extra) + "（页面按目标 ARL₀ 定 h，从稳态档位开始，用 201 个状态）"
    return None


# ---------------------------------------------------------------- 页面请求和要求的参数核对
def _deep_bad(want: Any, got: Any, path: str, bad: List[str], must: Tuple[str, ...]) -> None:
    if isinstance(want, dict):
        if not isinstance(got, dict):
            bad.append(f"{path} 页面上不是一组设置")
            return
        for k, v in want.items():
            p = f"{path}.{k}" if path else k
            if v is None:
                continue
            if k not in got:
                if any(p == m or p.startswith(m + ".") or p.startswith(m + "[") for m in must):
                    bad.append(f"页面上没有填 {p}")
                continue
            _deep_bad(v, got[k], p, bad, must)
        return
    if isinstance(want, list):
        if not isinstance(got, list) or len(got) != len(want):
            bad.append(f"{path} 要 {json.dumps(want, ensure_ascii=False)}，页面上是 {json.dumps(got, ensure_ascii=False)}")
            return
        for i, (x, y) in enumerate(zip(want, got)):
            _deep_bad(x, y, f"{path}[{i}]", bad, must)
        return
    if not PD._same(want, got):
        bad.append(f"{path} 要 {PD._fmt(want)}，页面上是 {PD._fmt(got)}")


def _checker(must: Tuple[str, ...], skip: Tuple[str, ...] = ()):
    def check(params, req):
        bad: List[str] = []
        want = {k: v for k, v in params.items() if k not in skip}
        _deep_bad(want, req if isinstance(req, dict) else {}, "", bad, must)
        return bad
    return check


# ---------------------------------------------------------------- 一句话（数字和页面上显示的位数一致）
def _f(v: Any, d: int) -> str:
    """和页面 common.js 的 fmt(v, d) 一样的写法（整数原样，其余保留 d 位小数）。"""
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return "—"
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return str(v)
    if float(v).is_integer():
        return str(int(v))
    if 1e5 <= abs(v) < 1e15:
        return f"{v:.10g}"
    if abs(v) >= 1e15 or abs(v) < 1e-3:
        return f"{v:.3e}"
    return f"{v:.{d}f}"


def _name(r: Dict[str, Any]) -> str:
    return str(r.get("display") or r.get("name") or "")


def _arl_summary(req, res):
    tau = int(res.get("tau") or 1)
    cyc = res.get("steady") == "cyclic"
    ced = tau > 1
    key = "steady_ced" if cyc else ("ced" if ced else "arl")
    kind = "循环稳态检测延迟" if cyc else ("条件检测延迟 CED" if ced else "ARL₁")
    rows = res.get("results") or []
    ok = [r for r in rows if r.get("status") == "ok"]
    status = {"imprecise": "精度不足", "off_target": "偏离目标"}
    ic = "；".join(f"{_name(r)} {r.get('arl0', 0):.1f}"
                  + ("" if r.get("status") == "ok" else f"（{status.get(r.get('status'), r.get('status'))}）") for r in rows)
    best = []
    if rows:
        for j, o in enumerate(rows[0].get("oc") or []):
            cand = [(r["oc"][j].get(key), _name(r)) for r in rows if r.get("status") != "off_target"
                    and j < len(r.get("oc") or []) and r["oc"][j].get(key) is not None]
            if cand:
                v, nm = min(cand)
                best.append(f"δ={PD._fmt(o.get('delta'))} {nm} {v:.2f}")
    prec = next((PREC_NAMES[k] for k, t in SIZES.items() if t == (req.get("n_cal"), req.get("n_val"), req.get("n_oc"))), "")
    line = (f"在“{TITLE}”页做了蒙特卡洛 ARL 比较（参数已知，目标 ARL₀ {_f(res.get('target_arl0'), 1)}"
            + (f"，精度{prec}" if prec else "") + (f"，故障从第 {tau} 个点开始" if tau > 1 else "") + "）："
            + f"验证 ARL₀ {ic}" + ("" if len(ok) == len(rows) else f"（{len(rows) - len(ok)} 张没达标）")
            + (f"；各偏移下最快（{kind}）：" + "，".join(best) if best else "")
            + (f"；{len(res['failed'])} 张图没算成" if res.get("failed") else ""))
    out = {k: res.get(k) for k in ("process", "fault_type", "tau", "target_arl0", "steady", "seconds", "protocol_hash",
                                   "warnings", "failed")}
    out["results"] = [{"name": _name(r), "h": r.get("h"), "arl0": r.get("arl0"), "arl0_mcse": r.get("arl0_mcse"),
                       "status": r.get("status"),
                       "oc": [{k: o.get(k) for k in ("delta", "arl", "mcse", "ced", "ced_mcse", "steady_ced", "steady_ced_se")
                               if o.get(k) is not None} for o in r.get("oc") or []]} for r in rows]
    out["shown_on_page"] = kind
    out["used_settings"] = {k: req.get(k) for k in ("process", "fault", "charts", "target_arl0", "seed", "n_cal", "n_val",
                                                    "n_oc", "steady", "ml_reps")}
    if isinstance(res.get("interpretation"), dict):
        out["interpretation"] = res["interpretation"]
    return out, line


def _est_summary(req, res):
    st = res.get("settings") or {}
    rows = res.get("results") or []
    ic = "；".join(f"{_name(r)} AARL₀ {_f((r.get('ic') or {}).get('aarl'), 1)}、SDARL₀ {_f((r.get('ic') or {}).get('sdarl'), 1)}"
                  for r in rows)
    best = []
    if rows and any(d != 0 for d in res.get("deltas") or []):
        for j, o in enumerate(rows[0].get("oc") or []):
            cand = [((r["oc"][j] or {}).get("aarl"), _name(r)) for r in rows if j < len(r.get("oc") or [])
                    and (r["oc"][j] or {}).get("aarl") is not None]
            if cand:
                v, nm = min(cand)
                best.append(f"δ={PD._fmt(o.get('delta'))} {nm} {_f(v, 2)}")
    lim = {"known": "代入法", "aarl": "AARL 调整", "gicp": "GICP 调整", "bootstrap": "自助法调整"}.get(st.get("limits"), st.get("limits"))
    ced = res.get("oc_kind") == "CED"
    line = (f"在“{TITLE}”页做了估计参数下的 ARL（第一阶段 m = {st.get('m')}"
            + (f"、n = {st.get('n')}" if (st.get("n") or 1) > 1 else "") + f"，{lim}，精度{PREC_NAMES.get(st.get('precision'), st.get('precision'))}，"
            + f"目标 ARL₀ {_f(res.get('target_arl0'), 1)}）：{ic}"
            + (f"；各偏移下最快（{'平均条件检测延迟 CED' if ced else 'AARL₁'}）：" + "，".join(best) if best else "")
            + ("；标“粗估”的图误差较大" if any(r.get("rough") for r in rows) else "")
            + (f"；{len(res['failed'])} 张图没算成" if res.get("failed") else ""))
    out = {k: res.get(k) for k in ("settings", "target_arl0", "deltas", "process", "fault_type", "tau_fault", "oc_kind",
                                   "seconds", "failed")}
    out["results"] = [{"name": _name(r), "h": r.get("h"), "limits": r.get("limits"), "route": r.get("route"),
                       "rough": r.get("rough"),
                       "ic": {k: (r.get("ic") or {}).get(k) for k in ("aarl", "aarl_se", "sdarl", "q10", "q50", "q90",
                                                                     "p_below", "p_below_se", "n_reps")},
                       "oc": [{k: o.get(k) for k in ("delta", "aarl", "aarl_se", "sdarl")} for o in r.get("oc") or []]}
                      for r in rows]
    out["used_settings"] = {k: req.get(k) for k in ("process", "fault", "charts", "target_arl0", "seed", "precision", "phase1")}
    if isinstance(res.get("interpretation"), dict):
        out["interpretation"] = res["interpretation"]
    return out, line


def _p1_summary(req, res):
    m = res.get("m")
    nm = res.get("chart") or ""
    line = (f"在“{TITLE}”页算了第一阶段样本量建议（{res.get('criterion_zh')}）：{nm} "
            + (f"最少要 m = {m}" + (" 个个体观测" if (res.get("n") or 1) == 1 else f" 个子组（每组 {res.get('n')} 个）")
               if m else f"没有找到满足的样本量（{res.get('note')}）"))
    out = {k: res.get(k) for k in ("criterion", "criterion_zh", "m", "n", "route", "note", "seconds", "chart", "limits")}
    out["searched"] = [{k: t.get(k) for k in ("m", "aarl", "sdarl", "p_below", "ok")} for t in (res.get("table") or [])[:30]]
    out["used_settings"] = {k: req.get(k) for k in ("process", "chart", "target_arl0", "seed", "precision", "phase1",
                                                    "criterion", "level")}
    return out, line


def _vsi_summary(req, res):
    s = res.get("settings") or {}
    rows = [r for r in res.get("rows") or [] if r.get("delta") != 0]
    parts = "，".join(f"δ={PD._fmt(r.get('delta'))} AATS {_f(r.get('aats'), 2)}（固定 {_f(r.get('fsi_aats'), 2)}）" for r in rows)
    line = (f"在“{TITLE}”页算了 VSI / VSS（{'EWMA' if s.get('chart') == 'ewma' else 'X̄ 图'}，h = {_f(s.get('h'), 4)}，"
            f"w = {_f(s.get('w'), 3)}，d1 = {_f(s.get('d1'), 4)}，d2 = {_f(s.get('d2'), 3)}，n1 = {s.get('n1')}，n2 = {s.get('n2')}）："
            + parts)
    out = {"settings": s, "ic_mean_interval": res.get("ic_mean_interval"), "ic_mean_n": res.get("ic_mean_n"),
           "rows": [{k: r.get(k) for k in ("delta", "anss", "anos", "ats", "aats", "fsi_anss", "fsi_aats", "sim_ats",
                                            "sim_ats_se", "sim_aats", "sim_aats_se") if r.get(k) is not None}
                    for r in res.get("rows") or []],
           "notes": res.get("notes"),
           "used_settings": {k: req.get(k) for k in ("chart", "lam", "w", "target_arl0", "n0", "n1", "n2", "d1", "d2",
                                                     "match", "deltas", "n_sim", "seed")}}
    return out, line


NOTE_SIM = ("过程、故障、控制图三块和“单条路径”共用；没给 charts 时用页面默认的 Shewhart、EWMA（λ=0.1）、CUSUM（k=0.5）；"
            "fault.tau 页面默认 100（τ > 1 时失控结果是条件检测延迟 CED，要零状态 ARL₁ 请给 tau=1）。")

SPECS = {
    "run_arl_study": {
        "page": "sim", "title": TITLE, "api": ("job:arl", "/api/arl"), "params": ARL_PARAMS,
        "resolve_extra": _arl_extra, "drivable": _arl_drivable, "summarize": _arl_summary,
        "check": _checker(("charts", "fault.deltas", "fault.type", "target_arl0", "seed", "n_cal", "n_val", "n_oc")),
        "what": "蒙特卡洛 ARL 比较",
        "catalog_note": NOTE_SIM + "重复次数只能是页面“精度”三档之一：n_cal/n_val/n_oc = 2000/2000/1000（快速）、"
                                   "5000/5000/3000（标准，默认）、20000/20000/10000（精细）。",
    },
    "arl_estimated": {
        "page": "sim", "title": TITLE, "api": ("job:arl_estimated", "/api/arl_estimated"), "params": EST_PARAMS,
        "resolve_extra": _est_extra, "drivable": lambda p: PD.sim_drivable(p), "summarize": _est_summary,
        "check": _checker(("charts", "fault.deltas", "fault.type", "phase1", "precision", "target_arl0", "seed")),
        "what": "估计参数下的 ARL",
        "catalog_note": NOTE_SIM + "phase1.sigma_est 默认随 n 变（n = 1 为 mr，n > 1 为 sbar）；phase1.limits 比较两张以上的图时默认 aarl，"
                                   "一张图时默认 known。",
    },
    "phase1_size": {
        "page": "sim", "title": TITLE, "api": ("job:phase1_size", "/api/phase1_size"), "params": P1_PARAMS,
        "resolve_extra": _p1_extra, "drivable": _p1_drivable, "summarize": _p1_summary,
        "check": _checker(("chart", "phase1", "precision", "criterion", "target_arl0", "seed")),
        "what": "第一阶段样本量建议",
        "catalog_note": "chart 是一张图（写法同 charts 的一项）；precision 页面上只有 fast、std 两档；phase1.limits 默认 known。",
    },
    "vsi_study": {
        "page": "sim", "title": TITLE, "api": "/api/vsi", "params": VSI_PARAMS,
        "resolve_extra": _vsi_extra, "drivable": _vsi_drivable, "summarize": _vsi_summary,
        "check": _checker(("chart", "w", "target_arl0", "n0", "n1", "n2", "d2", "match", "deltas", "n_sim", "seed")),
        "what": "VSI / VSS 计算",
        "catalog_note": "seed 用的是“单条路径与 ARL”页的随机种子框（默认 20261212）；match=true 时 d1 由控制台按匹配条件算出。",
    },
}
