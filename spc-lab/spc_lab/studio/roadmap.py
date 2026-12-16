"""方法设计 → 流程图 / 技术路线图：自动生成、重新排版，导出可编辑的 draw.io（.drawio）和 PowerPoint（.pptx）。

只用 Python 标准库。网页把“方法设计”里定好的结构（统计量定义、参数、模拟设置、因果数据集）发过来，
这里按四种模板排成图：

- ``lanes``：多阶段技术路线图（数据中心 / 方法设计 / 仿真实验 / 案例应用 四条横向泳道，顶上一排阶段列标题）；
- ``lr``：流程总览图（四个阶段各占一列，从左到右，节点带图标，像 CVPR / NeurIPS 论文里的方法总览图）；
- ``framework``：方法框架图（左边输入、中间是方法主体和各个模块、右边是输出）；
- ``vertical``：紧凑竖向流程（从上到下一条主线，适合放进论文单栏）。

配色、图标和画法与网页共用 static/diagstyle.js 里的同一份主题数据（diagstyle.py 读取）：
学术蓝、Nature 灰绿、暖色强调、经典绿四种主题，每种只有一个强调色。

图的状态（state）是一个普通 JSON：节点（左上角坐标、宽高、文字、形状、颜色、所属泳道）、箭头（起点、终点、文字、虚线）
和泳道框。网页里可以拖动、增删、改字改色，再发回来重新排版或导出。导出时：

- draw.io：未压缩的 mxGraph XML，节点、泳道和带箭头的连接线在 diagrams.net 里都能继续编辑；
- PowerPoint：16:9 单页幻灯片，节点是原生形状（文字可编辑），箭头是连在形状上的原生连接线，中文字体设为微软雅黑。

返回的文件以 base64 放在 JSON 里，由网页存成下载文件；不写本机任何文件。
"""
from __future__ import annotations

import base64
import datetime as _dt
import io
import re
import unicodedata
import zipfile
from typing import Any, Dict, List, Optional, Tuple
from xml.sax.saxutils import escape

from . import diagstyle as DS
from .api import InputError

MAX_NODES = 120
MAX_EDGES = 300
MAX_LANES = 8
MAX_TEXT = 300
TEMPLATES = ("vertical", "lanes", "lr", "framework")
TEMPLATE_ERR = "模板只能是 多阶段技术路线图、流程总览图、方法框架图 或 紧凑竖向流程"
SHAPES = ("rect", "round", "stadium", "diamond", "database", "io", "circle")
HEX_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")
ID_RE = re.compile(r"^[A-Za-z0-9_\-]{1,40}$")
NO_START = set("，。、；：！？）」』》,.;:!?)%")

TITLE_PX, BODY_PX = 13.0, 11.5          # 节点第一行（标题，加粗）和其余各行的字号
TITLE_LH, BODY_LH = 17.0, 15.5
NODE_W = {"vertical": 240.0, "lanes": 168.0, "lr": 180.0, "framework": 172.0}
ICON_SPACE = float(DS.METRICS["icon_space"])     # 节点左边放图标时，文字区让出的宽度
ICON_BOX = float(DS.METRICS["icon_box"])
NODE_RADIUS = float(DS.METRICS["node_radius"])
LANE_RADIUS = float(DS.METRICS["lane_radius"])
BADGE_R = float(DS.METRICS["badge_r"])
EDGE_COLOR = "#5F6B66"
FONT_CSS = "Helvetica, Arial, 'PingFang SC', 'Microsoft YaHei', sans-serif"
EA_FONT = "微软雅黑"

# 经典绿主题的配色（底色, 边框）；泳道底色更浅。新图的颜色按所选主题从 diagstyle 取，这里留作颜色名的清单和旧版对照
PALETTE = {
    "blue": ("#EAF1FA", "#3A6EA5"), "green": ("#E8F3EC", "#2E7D57"), "orange": ("#FDF1E3", "#C27C1A"),
    "purple": ("#F2ECF8", "#7E57A8"), "red": ("#FBECEA", "#B8433A"), "gray": ("#F1F3F2", "#5F6B66"),
    "teal": ("#E6F4F3", "#2A8C88"), "white": ("#FFFFFF", "#33413A"), "accent": ("#E8F3EC", "#2E7D57"),
}
LANE_BG = {"blue": ("#F6F9FD", "#BFD0E6"), "green": ("#F5FAF6", "#BCD9C7"), "orange": ("#FEF9F2", "#E8CDA3"),
           "purple": ("#F9F6FC", "#D3C3E6"), "red": ("#FDF7F6", "#E5BDB8"), "gray": ("#F8F9F8", "#CDD3D0"),
           "teal": ("#F4FAFA", "#B5DAD8"), "white": ("#FFFFFF", "#D5DBD7"), "accent": ("#F5FAF6", "#BCD9C7")}

LANES_ZH = [("data", "数据中心", "teal"), ("method", "方法设计", "accent"), ("sim", "仿真实验", "orange"), ("app", "案例应用", "purple")]
LANES_EN = [("data", "Data center", "teal"), ("method", "Method design", "accent"), ("sim", "Simulation", "orange"),
            ("app", "Case study", "purple")]
PHASES_ZH = "一二三四五六七八九十"
TITLES = {"zh": "技术路线图", "en": "Technical roadmap"}

TXT = {
    "zh": {
        "source": "数据来源", "sim_src": "模拟过程：{model}，{noise}噪声，p = {dim}", "causal_src": "因果数据集：{nv} 个变量、{ne} 条因果边",
        "causal": "因果结构", "phase1": "第一阶段估计", "phase1_d": "估计在控均值与{cov}，标准化观测",
        "cov_uni": "标准差", "cov_mv": "协方差矩阵",
        "stat": "统计量构造", "formula": "计算公式", "params": "参数设置", "alarm": "报警判断",
        "upper": "Sₜ > h ？", "two": "|Sₜ| > h ？",
        "calib": "控制限校准", "calib_d": "蒙特卡洛校准 h，使 ARL₀ = {arl}",
        "fault": "故障注入", "fault_d": "{ftype}，τ = {tau}", "deltas": "δ ∈ {{{d}}}",
        "compare": "对比方法", "eval": "性能评价", "eval_d": "失控 ARL₁、SDRL 与稳健性比较",
        "case": "案例数据", "case_d": "第一阶段建模 → 第二阶段在线监控", "explain": "报警解释",
        "explain_d": "定位异常变量与发生时刻", "end": "结论与讨论", "iid": "独立同分布", "ar1": "AR(1) φ = {phi}",
        "noise": {"normal": "正态", "t": "t 分布", "gamma": "伽马", "lognormal": "对数正态"},
        "dataset": "数据集：{name}", "sep": "，", "mine": "我的统计量", "subtitle": "以「{name}」为核心的研究流程",
    },
    "en": {
        "source": "Data source", "sim_src": "Simulated process: {model}, {noise} noise, p = {dim}",
        "causal_src": "Causal dataset: {nv} variables, {ne} causal edges",
        "causal": "Causal structure", "phase1": "Phase I estimation", "phase1_d": "Estimate in-control mean and {cov}; standardize",
        "cov_uni": "standard deviation", "cov_mv": "covariance matrix",
        "stat": "Statistic", "formula": "Formula", "params": "Parameters", "alarm": "Alarm rule",
        "upper": "Sₜ > h ?", "two": "|Sₜ| > h ?",
        "calib": "Control-limit calibration", "calib_d": "Monte Carlo calibration of h to ARL₀ = {arl}",
        "fault": "Fault injection", "fault_d": "{ftype}, τ = {tau}", "deltas": "δ ∈ {{{d}}}",
        "compare": "Benchmarks", "eval": "Performance evaluation", "eval_d": "Out-of-control ARL₁, SDRL and robustness",
        "case": "Case data", "case_d": "Phase I modelling → Phase II monitoring", "explain": "Alarm interpretation",
        "explain_d": "Locate the faulty variables and onset time", "end": "Conclusions", "iid": "i.i.d.", "ar1": "AR(1) φ = {phi}",
        "noise": {"normal": "normal", "t": "t", "gamma": "gamma", "lognormal": "log-normal"},
        "dataset": "Dataset: {name}", "sep": ", ", "mine": "My statistic", "subtitle": "Research workflow built around {name}",
    },
}
# 自动生成的各个节点配的图标（名字见 diagstyle.js 的 icons）
ICON_OF = {"d_src": "database", "d_causal": "network", "d_phase1": "chart", "m_stat": "sigma", "m_formula": "document",
           "m_params": "gear", "s_calib": "target", "s_fault": "bolt", "s_compare": "layers", "s_eval": "flask",
           "a_case": "factory", "a_explain": "magnifier", "a_end": "flag"}
CHART_NAMES = {"ewma": "EWMA", "cusum": "CUSUM", "shewhart": "Shewhart", "xbar": "X̄", "hotelling_t2": "Hotelling T²",
               "mewma": "MEWMA", "mcusum": "MCUSUM", "glr": "GLR", "cc": "CC"}


# ================================================================ 小工具
def _s(v: Any, n: int = MAX_TEXT) -> str:
    """转成一行以内的干净文字（保留换行），去掉控制字符。"""
    s = "" if v is None else str(v)
    s = "".join(c for c in s if c == "\n" or unicodedata.category(c)[0] != "C")
    return s.strip()[:n]


def _num(v: Any, default: float, lo: float = -1e6, hi: float = 1e6) -> float:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return default
    if x != x or x in (float("inf"), float("-inf")):
        return default
    return max(lo, min(hi, x))


def _fmt(v: Any) -> str:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return _s(v, 20)
    return f"{x:g}"


def _short(s: str, n: int) -> str:
    s = re.sub(r"\s+", " ", s or "").strip()
    return s if len(s) <= n else s[:n - 1] + "…"


_SUB = str.maketrans("0123456789+-−=()aehijklmnoprstuvx", "₀₁₂₃₄₅₆₇₈₉₊₋₋₌₍₎ₐₑₕᵢⱼₖₗₘₙₒₚᵣₛₜᵤᵥₓ")
_SUP = str.maketrans("0123456789+-−=()in", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁻⁼⁽⁾ⁱⁿ")
_TEX_SYM = {"lambda": "λ", "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "Delta": "Δ", "epsilon": "ε", "varepsilon": "ε",
            "theta": "θ", "mu": "μ", "sigma": "σ", "Sigma": "Σ", "rho": "ρ", "phi": "φ", "varphi": "φ", "tau": "τ", "omega": "ω",
            "kappa": "κ", "eta": "η", "nu": "ν", "xi": "ξ", "pi": "π", "psi": "ψ", "chi": "χ", "zeta": "ζ", "Gamma": "Γ",
            "Lambda": "Λ", "Omega": "Ω", "Phi": "Φ", "Psi": "Ψ", "Theta": "Θ", "cdot": "·", "times": "×", "le": "≤", "leq": "≤",
            "ge": "≥", "geq": "≥", "ne": "≠", "neq": "≠", "approx": "≈", "sim": "∼", "infty": "∞", "sum": "∑", "prod": "∏",
            "pm": "±", "to": "→", "rightarrow": "→", "in": "∈", "partial": "∂", "nabla": "∇", "top": "ᵀ", "ldots": "…",
            "cdots": "⋯", "max": "max", "min": "min", "log": "log", "exp": "exp", "sup": "sup", "quad": " ", "qquad": "  "}


def tex_to_text(tex: str) -> str:
    """把一行简单的 LaTeX 公式变成可读的 Unicode 文字（放进流程图节点用，不求完美）。"""
    s = _s(tex, 400)

    def group(m_open: int) -> Tuple[str, int]:
        depth, k = 1, m_open + 1
        while k < len(s) and depth:
            depth += {"{": 1, "}": -1}.get(s[k], 0)
            k += 1
        return s[m_open + 1:k - 1], k

    out, i = [], 0
    while i < len(s):
        c = s[i]
        if c == "\\":
            m = re.match(r"\\([A-Za-z]+|.)", s[i:])
            if not m:
                break
            name = m.group(1)
            i += len(m.group(0))
            while i < len(s) and s[i] == " " and name.isalpha():
                i += 1
            if name in ("frac", "dfrac", "tfrac") and i < len(s) and s[i] == "{":
                a, i = group(i)
                b, i = group(i) if i < len(s) and s[i] == "{" else ("", i)
                a, b = tex_to_text(a), tex_to_text(b)
                wrap = lambda t: t if re.fullmatch(r"[\w.]+", t) else f"({t})"  # noqa: E731
                out.append(f"{wrap(a)}/{wrap(b)}")
            elif name == "sqrt" and i < len(s) and s[i] == "{":
                a, i = group(i)
                a = tex_to_text(a)
                out.append("√" + (a if re.fullmatch(r"[\w.]+", a) else f"({a})"))
            elif name in ("left", "right", "big", "Big", "bigl", "bigr", "Bigl", "Bigr", "displaystyle", ",", ";", "!", ":"):
                if name in (",", ";", ":"):
                    out.append(" ")
            elif name in ("mathrm", "text", "operatorname", "mathbf", "boldsymbol", "mathit", "hat", "bar", "tilde", "mathcal",
                          "mathbb", "vec", "overline", "widehat") and i < len(s) and s[i] == "{":
                a, i = group(i)
                a = tex_to_text(a)
                out.append(a + {"hat": "̂", "bar": "̄", "tilde": "̃", "overline": "̄", "widehat": "̂", "vec": "⃗"}.get(name, "")
                           if len(a) == 1 else a)
            elif name in ("{", "}", "|", "_", "%", "&", "#"):
                out.append({"|": "‖"}.get(name, name))
            else:
                out.append(_TEX_SYM.get(name, name))
        elif c in "_^":
            i += 1
            if i < len(s) and s[i] == "{":
                a, i = group(i)
            elif i < len(s) and s[i] == "\\":
                m = re.match(r"\\([A-Za-z]+|.)", s[i:])
                a, i = (m.group(0), i + len(m.group(0))) if m else ("", i + 1)
            else:
                a, i = (s[i] if i < len(s) else ""), i + 1
            a = tex_to_text(a)
            table = _SUB if c == "_" else _SUP
            conv = a.translate(table)
            if c == "^" and a in ("T", "⊤", "ᵀ"):
                conv = "ᵀ"
            ok = all(ch in (_SUB_CHARS if c == "_" else _SUP_CHARS) for ch in conv)
            out.append(conv if ok else ("_" if c == "_" else "^") + (a if len(a) == 1 else f"({a})"))
        elif c in "{}":
            i += 1
        elif c == "~":
            out.append(" ")
            i += 1
        else:
            out.append(c)
            i += 1
    txt = "".join(out).replace("-", "−")
    return re.sub(r"\s+", " ", txt).strip()


_SUB_CHARS = set("₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎ₐₑₕᵢⱼₖₗₘₙₒₚᵣₛₜᵤᵥₓ")
_SUP_CHARS = set("⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁱⁿᵀ")


# ================================================================ 文字尺寸（与网页 roadmap.js 用同一套估算）
def _cw(ch: str) -> float:
    if ch == " ":
        return 0.3
    return 1.0 if unicodedata.east_asian_width(ch) in ("W", "F") else 0.56


def wrap_text(para: str, width_px: float, font_px: float) -> List[str]:
    """按字宽估算把一段文字折成几行（汉字一个字宽，其他约半个字宽）。"""
    limit = max(2.0, width_px / font_px)
    out, line, w = [], "", 0.0
    for ch in para:
        cw = _cw(ch)
        if w + cw > limit and line and ch not in NO_START:     # 标点不放在行首
            sp = line.rfind(" ")
            if ch != " " and sp > 0 and cw < 1 and all(_cw(c) < 1 for c in line[sp:]):
                out.append(line[:sp])
                line = line[sp + 1:]
                w = sum(_cw(c) for c in line)
            else:
                out.append(line)
                line, w = "", 0.0
                if ch == " ":
                    continue
        line += ch
        w += cw
    out.append(line)
    return out


def text_lines(text: str, width_px: float) -> List[Tuple[str, bool]]:
    """节点文字 → [(行, 是否标题行)]；第一段是标题（加粗），其余是说明。"""
    paras = (text or "").split("\n")
    out: List[Tuple[str, bool]] = []
    for k, p in enumerate(paras):
        fs = TITLE_PX if k == 0 else BODY_PX
        for ln in wrap_text(p, width_px, fs):
            out.append((ln, k == 0))
    return out[:12] or [("", True)]


def node_size(text: str, shape: str, width: float, icon: bool = False) -> Tuple[float, float]:
    inner = width - 22 - (ICON_SPACE if icon and shape in DS.ICON_SHAPES else 0.0)
    if shape == "diamond":
        inner = width * 0.62
    elif shape == "circle":
        inner = width * 0.7
    elif shape == "io":
        inner = width - 40
    lines = text_lines(text, inner)
    th = sum(TITLE_LH if t else BODY_LH for _, t in lines)
    h = max(46.0, th + 18)
    w = width
    if shape == "diamond":
        h = max(80.0, th * 1.7 + 26)
    elif shape == "circle":
        w = h = max(width * 0.7, th + 40)
    elif shape == "database":
        h += 14
    return round(w, 1), round(h, 1)


# ================================================================ 从方法结构生成节点
def _lane_defs(lang: str):
    return LANES_EN if lang == "en" else LANES_ZH


def build(structure: Dict[str, Any], lang: str = "zh") -> Dict[str, Any]:
    """方法结构 → 尚未排版的图（节点带 lane / col / row）。"""
    if not isinstance(structure, dict):
        structure = {}
    T = TXT["en" if lang == "en" else "zh"]
    sep = T["sep"]
    method = structure.get("method") if isinstance(structure.get("method"), dict) else {}
    sim = structure.get("sim") if isinstance(structure.get("sim"), dict) else {}
    causal = structure.get("causal") if isinstance(structure.get("causal"), dict) else None
    dataset = _s(structure.get("dataset"), 60)
    dim = int(_num(method.get("dim") or sim.get("dim"), 1, 1, 50))

    nodes: List[Dict[str, Any]] = []

    def add(nid, lane, col, text, shape="round", row=0):
        n = {"id": nid, "lane": lane, "col": col, "row": row, "text": text, "shape": shape, "color": "white"}
        if ICON_OF.get(nid):
            n["icon"] = ICON_OF[nid]
        nodes.append(n)

    # ---- 数据中心
    col = 0
    if causal and (causal.get("variables") or causal.get("text")):
        nv, ne, chain = _causal_summary(causal, sep)
        add("d_src", "data", col, f"{T['source']}\n" + T["causal_src"].format(nv=nv, ne=ne), "database")
        col += 1
        if chain:
            add("d_causal", "data", col, f"{T['causal']}\n{chain}", "round")
            col += 1
    else:
        model = _s(sim.get("model"), 20) or "iid"
        mtxt = T["ar1"].format(phi=_fmt(sim.get("phi", 0.5))) if model == "ar1" else T["iid"]
        noise = T["noise"].get(_s(sim.get("noise"), 20) or "normal", _s(sim.get("noise"), 20) or T["noise"]["normal"])
        src = T["sim_src"].format(model=mtxt, noise=noise, dim=dim)
        if dataset:
            src = T["dataset"].format(name=dataset)
        add("d_src", "data", col, f"{T['source']}\n{src}", "database")
        col += 1
    add("d_phase1", "data", col, f"{T['phase1']}\n" + T["phase1_d"].format(cov=T["cov_mv"] if dim > 1 else T["cov_uni"]))

    # ---- 方法设计
    name = _short(_s(method.get("name"), 60), 30) or T["mine"]
    desc = _short(_s(method.get("description"), 300), 46)
    add("m_stat", "method", 0, f"{T['stat']}\n{name}" + (f"：{desc}" if desc and lang != "en" else f": {desc}" if desc else ""))
    col = 1
    flines = [tex_to_text(t) for t in (method.get("formula_tex") or []) if _s(t)][:3]
    if not flines and _s(method.get("text")) and method.get("kind") != "code":
        flines = [_short(ln.strip(), 48) for ln in _s(method.get("text"), 2000).splitlines()
                  if ln.strip() and not ln.strip().startswith(("#", "param", "init"))][-2:]
    if flines:
        add("m_formula", "method", col, f"{T['formula']}\n" + "\n".join(_short(f, 48) for f in flines))
        col += 1
    params = [p for p in (method.get("params") or []) if isinstance(p, dict) and _s(p.get("name"))][:6]
    if params:
        ptxt = sep.join(f"{_s(p.get('name'), 20)} = {_fmt(p.get('default'))}" for p in params)
        add("m_params", "method", col, f"{T['params']}\n{ptxt}", "io")
        col += 1
    add("m_alarm", "method", col, f"{T['alarm']}\n" + (T["two"] if method.get("direction") == "two_sided" else T["upper"]), "diamond")

    # ---- 仿真实验
    arl = _fmt(_num(sim.get("target"), 370, 2, 1e6))
    add("s_calib", "sim", 0, f"{T['calib']}\n" + T["calib_d"].format(arl=arl))
    ftype = _short(_s(sim.get("fault_name") or sim.get("ftype"), 40), 24)
    deltas = [_fmt(d) for d in (sim.get("deltas") or [])][:6]
    ftxt = T["fault_d"].format(ftype=ftype or "—", tau=_fmt(sim.get("tau", 100)))
    if deltas:
        ftxt += "\n" + T["deltas"].format(d=", ".join(deltas))
    add("s_fault", "sim", 1, f"{T['fault']}\n{ftxt}")
    charts = [_s(c, 30) for c in (sim.get("charts") or []) if _s(c, 30)][:6]
    if charts:
        add("s_compare", "sim", 1, f"{T['compare']}\n" + sep.join(dict.fromkeys(charts)), "round", row=1)
    add("s_eval", "sim", 2, f"{T['eval']}\n{T['eval_d']}")

    # ---- 案例应用
    add("a_case", "app", 0, f"{T['case']}\n{T['case_d']}", "database")
    add("a_explain", "app", 1, f"{T['explain']}\n{T['explain_d']}")
    add("a_end", "app", 2, T["end"], "stadium")

    lanes = [{"id": lid, "label": label, "color": col} for lid, label, col in _lane_defs(lang)]
    edges = _chain_edges(nodes, [ln["id"] for ln in lanes])
    for n in nodes:                 # 核心的统计量用主题的强调色，其余节点白底，靠阶段底色和图标区分
        if n["id"] == "m_stat":
            n["color"] = "accent"
    return {"title": TITLES["en" if lang == "en" else "zh"], "subtitle": T["subtitle"].format(name=name), "lang": lang,
            "lanes": lanes, "nodes": nodes, "edges": edges}


def _causal_summary(causal: Dict[str, Any], sep: str = "，") -> Tuple[int, int, str]:
    variables = [_s(v, 20) for v in (causal.get("variables") or []) if _s(v, 20)]
    edges = [e for e in (causal.get("edges") or []) if isinstance(e, dict)]
    if not variables and causal.get("text"):
        try:          # 网页只给了方程文本时，借因果模块解析一下（解析失败就只数变量）
            from . import causal_api
            r = causal_api.causal_parse({"text": _s(causal.get("text"), 20000)})
            variables, edges = r.get("variables", []), r.get("edges", [])
        except Exception:      # noqa: BLE001 — 解析失败不影响生成路线图
            variables = [ln.split("=")[0].strip() for ln in _s(causal.get("text"), 20000).splitlines() if "=" in ln]
    pairs = [(_s(e.get("from"), 20), _s(e.get("to"), 20)) for e in edges]
    pairs = [p for p in dict.fromkeys(pairs) if p[0] and p[1] and p[0] != p[1]]
    if pairs:
        shown = sep.join(f"{a}→{b}" for a, b in pairs[:4]) + ("…" if len(pairs) > 4 else "")
    else:
        shown = sep.join(variables[:6])
    return len(variables), len(pairs), shown


def _chain_edges(nodes: List[Dict[str, Any]], lane_order: List[str]) -> List[Dict[str, Any]]:
    """同一泳道里相邻两列全部相连；每条泳道最后一列连到下一条泳道的第一列。"""
    edges, seen = [], set()

    def link(a, b):
        if (a, b) not in seen and a != b:
            seen.add((a, b))
            edges.append({"id": f"e{len(edges) + 1}", "src": a, "dst": b, "label": "", "dashed": False})
    cols: Dict[str, Dict[int, List[str]]] = {}
    for n in nodes:
        cols.setdefault(n["lane"], {}).setdefault(n["col"], []).append(n["id"])
    prev_last: Optional[List[str]] = None
    for lid in lane_order:
        if lid not in cols:
            continue
        keys = sorted(cols[lid])
        if prev_last:
            for a in prev_last:
                for b in cols[lid][keys[0]][:1]:
                    link(a, b)
        for k1, k2 in zip(keys, keys[1:]):
            for a in cols[lid][k1]:
                for b in cols[lid][k2]:
                    link(a, b)
        prev_last = cols[lid][keys[-1]]
    return edges


# ================================================================ 排版
def _flow(template: str) -> str:
    return "LR" if template == "lr" else "TB"


def place(g: Dict[str, Any], template: str) -> Dict[str, Any]:
    """按 lane / col / row 给每个节点定坐标，生成泳道框，返回完整的 state。"""
    if template not in TEMPLATES:
        raise InputError("模板只能是 竖向流程、多阶段技术路线图 或 左右流程")
    lanes = [dict(ln) for ln in g.get("lanes", [])]
    nodes = [dict(n) for n in g.get("nodes", [])]
    lane_ids = [ln["id"] for ln in lanes]
    for n in nodes:
        if n.get("lane") not in lane_ids:
            n["lane"] = lane_ids[-1] if lane_ids else None
    width = NODE_W[template]
    for n in nodes:
        fill, stroke = _colors(n)
        n["fill"], n["stroke"] = fill, stroke
        n["w"], n["h"] = node_size(n["text"], n["shape"], width * (1.18 if n["shape"] == "diamond" else 1.0))
    groups: List[Tuple[Optional[str], List[List[Dict[str, Any]]]]] = []
    for lid in (lane_ids or [None]):
        mem = [n for n in nodes if n.get("lane") == lid]
        slots: Dict[int, List[Dict[str, Any]]] = {}
        for n in mem:
            slots.setdefault(int(n.get("col", 0)), []).append(n)
        ordered = [sorted(slots[k], key=lambda n: n.get("row", 0)) for k in sorted(slots)]
        for k, slot in enumerate(ordered):        # 列号、行号压成连续的 0、1、2…
            for r, n in enumerate(slot):
                n["col"], n["row"] = k, r
        groups.append((lid, ordered))
    gap_item, gap_par, pad, head = 34.0, 20.0, 18.0, 30.0
    boxes: Dict[Optional[str], Tuple[float, float, float, float]] = {}
    if template == "vertical":
        content_w = max([sum(n["w"] for n in slot) + gap_par * (len(slot) - 1) for _, sl in groups for slot in sl] or [width])
        y = 0.0
        for lid, slots in groups:
            if not slots:
                continue
            y0 = y
            y += head
            for slot in slots:
                tot = sum(n["w"] for n in slot) + gap_par * (len(slot) - 1)
                x = -tot / 2
                hmax = max(n["h"] for n in slot)
                for n in slot:
                    n["x"], n["y"] = x, y + (hmax - n["h"]) / 2
                    x += n["w"] + gap_par
                y += hmax + gap_item
            y -= gap_item
            boxes[lid] = (-content_w / 2 - pad, y0 - 6, content_w + 2 * pad, y - y0 + pad + 6)
            y += pad + 30
    elif template == "lanes":
        header = 46.0
        lane_rows = []
        for lid, slots in groups:
            hs = [sum(n["h"] for n in slot) + gap_par * (len(slot) - 1) for slot in slots]
            lane_rows.append((lid, slots, max(hs or [60.0])))
        ncols = max([len(sl) for _, sl, _ in lane_rows] or [1])
        col_w = [max([max(n["w"] for n in sl[k]) for _, sl, _ in lane_rows if k < len(sl)] or [width]) for k in range(ncols)]
        gap_col = 46.0
        total_w = header + pad + sum(col_w) + gap_col * (ncols - 1) + pad
        y = 0.0
        for lid, slots, hmax in lane_rows:
            lane_h = hmax + 2 * pad + 8
            x = header + pad
            for k, slot in enumerate(slots):
                tot = sum(n["h"] for n in slot) + gap_par * (len(slot) - 1)
                yy = y + (lane_h - tot) / 2
                for n in slot:
                    n["x"], n["y"] = x + (col_w[k] - n["w"]) / 2, yy
                    yy += n["h"] + gap_par
                x += col_w[k] + gap_col
            boxes[lid] = (0.0, y, total_w, lane_h)
            y += lane_h + 12
    else:   # lr：每个阶段一列
        x = 0.0
        cols = []
        for lid, slots in groups:
            ws = [sum(n["w"] for n in slot) + gap_par * (len(slot) - 1) for slot in slots]
            hs = [max(n["h"] for n in slot) for slot in slots]
            cols.append((lid, slots, max(ws or [width]), sum(hs) + gap_item * max(0, len(hs) - 1)))
        col_h = max([c[3] for c in cols] or [60.0]) + head + 2 * pad
        for lid, slots, cw, ch in cols:
            y = head + pad + (col_h - head - 2 * pad - ch) / 2
            for slot in slots:
                tot = sum(n["w"] for n in slot) + gap_par * (len(slot) - 1)
                xx = x + pad + (cw - tot) / 2
                hmax = max(n["h"] for n in slot)
                for n in slot:
                    n["x"], n["y"] = xx, y + (hmax - n["h"]) / 2
                    xx += n["w"] + gap_par
                y += hmax + gap_item
            boxes[lid] = (x, 0.0, cw + 2 * pad, col_h)
            x += cw + 2 * pad + 40
    out_lanes = []
    for ln in lanes:
        if ln["id"] not in boxes:
            continue
        bx, by, bw, bh = boxes[ln["id"]]
        lf, ls = LANE_BG.get(ln.get("color", "gray"), LANE_BG["gray"])
        out_lanes.append({"id": ln["id"], "label": _s(ln.get("label"), 40), "color": ln.get("color", "gray"),
                          "x": bx, "y": by, "w": bw, "h": bh, "fill": lf, "stroke": ls})
    title = _s(g.get("title"), 80)
    state = {"version": 1, "template": template, "flow": _flow(template), "title": title,
             "lanes": out_lanes, "nodes": nodes, "edges": [dict(e) for e in g.get("edges", [])]}
    return _normalize(state)


def _colors(n: Dict[str, Any]) -> Tuple[str, str]:
    if HEX_RE.match(str(n.get("fill", ""))) and HEX_RE.match(str(n.get("stroke", ""))) and not n.get("color"):
        return n["fill"], n["stroke"]
    return PALETTE.get(n.get("color") or "white", PALETTE["white"])


def _normalize(state: Dict[str, Any]) -> Dict[str, Any]:
    """整体平移到正坐标（留边，标题占顶部一行），算出画布大小，数值取一位小数。"""
    xs, ys, xe, ye = [], [], [], []
    for b in state["lanes"] + state["nodes"]:
        xs.append(b["x"]); ys.append(b["y"]); xe.append(b["x"] + b["w"]); ye.append(b["y"] + b["h"])
    if not xs:
        xs, ys, xe, ye = [0.0], [0.0], [200.0], [100.0]
    margin = 24.0
    top = margin + (34.0 if state.get("title") else 0.0)
    ox, oy = margin - min(xs), top - min(ys)
    for b in state["lanes"] + state["nodes"]:
        b["x"], b["y"] = round(b["x"] + ox, 1), round(b["y"] + oy, 1)
        b["w"], b["h"] = round(b["w"], 1), round(b["h"], 1)
    state["width"] = round(max(xe) - min(xs) + 2 * margin, 1)
    state["height"] = round(max(ye) - min(ys) + top + margin, 1)
    return state


def derive(state: Dict[str, Any]) -> Dict[str, Any]:
    """从当前坐标推回 lane / col / row（用户拖动过以后“整理布局”或换模板时用）。"""
    tpl = state["template"]
    lanes = state["lanes"]
    nodes = [dict(n) for n in state["nodes"]]
    for n in nodes:
        cx, cy = n["x"] + n["w"] / 2, n["y"] + n["h"] / 2
        inside = [ln for ln in lanes if ln["x"] <= cx <= ln["x"] + ln["w"] and ln["y"] <= cy <= ln["y"] + ln["h"]]
        if inside:
            if n.get("lane") not in [ln["id"] for ln in inside]:
                n["lane"] = inside[0]["id"]
        elif lanes and n.get("lane") not in [ln["id"] for ln in lanes]:
            near = min(lanes, key=lambda ln: abs(ln["x"] + ln["w"] / 2 - cx) + abs(ln["y"] + ln["h"] / 2 - cy))
            n["lane"] = near["id"]
    main = (lambda n: n["x"] + n["w"] / 2) if tpl == "lanes" else (lambda n: n["y"] + n["h"] / 2)
    cross = (lambda n: n["y"] + n["h"] / 2) if tpl == "lanes" else (lambda n: n["x"] + n["w"] / 2)
    for lid in {n.get("lane") for n in nodes}:
        mem = sorted([n for n in nodes if n.get("lane") == lid], key=main)
        col, last = -1, None
        slots: List[List[Dict[str, Any]]] = []
        for n in mem:
            if last is None or main(n) - last > 28:
                slots.append([])
                col += 1
            slots[-1].append(n)
            last = main(n)
        for k, slot in enumerate(slots):
            for r, n in enumerate(sorted(slot, key=cross)):
                n["col"], n["row"] = k, r
    return {"title": state.get("title", ""), "lanes": [{"id": ln["id"], "label": ln["label"], "color": ln.get("color", "gray")}
                                                         for ln in lanes], "nodes": nodes, "edges": state["edges"]}


# ================================================================ 校验网页发来的 state
def clean_state(st: Any) -> Dict[str, Any]:
    if not isinstance(st, dict):
        raise InputError("图的内容格式不对")
    tpl = st.get("template") if st.get("template") in TEMPLATES else "lanes"
    lanes_in = st.get("lanes") if isinstance(st.get("lanes"), list) else []
    nodes_in = st.get("nodes") if isinstance(st.get("nodes"), list) else []
    edges_in = st.get("edges") if isinstance(st.get("edges"), list) else []
    if len(nodes_in) > MAX_NODES:
        raise InputError(f"节点太多（上限 {MAX_NODES} 个）")
    if len(edges_in) > MAX_EDGES:
        raise InputError(f"箭头太多（上限 {MAX_EDGES} 条）")
    if len(lanes_in) > MAX_LANES:
        raise InputError(f"泳道太多（上限 {MAX_LANES} 条）")

    def box(d, w0=160.0, h0=50.0):
        return {"x": _num(d.get("x"), 0, -1e5, 1e5), "y": _num(d.get("y"), 0, -1e5, 1e5),
                "w": _num(d.get("w"), w0, 8, 5000), "h": _num(d.get("h"), h0, 8, 5000)}
    lanes, lane_ids = [], set()
    for k, ln in enumerate(lanes_in):
        if not isinstance(ln, dict):
            continue
        lid = str(ln.get("id", "")) if ID_RE.match(str(ln.get("id", ""))) else f"lane{k + 1}"
        if lid in lane_ids:
            continue
        lane_ids.add(lid)
        col = ln.get("color") if ln.get("color") in LANE_BG else "gray"
        lf, ls = LANE_BG[col]
        d = {"id": lid, "label": _s(ln.get("label"), 40), "color": col, **box(ln, 400, 120)}
        d["fill"] = ln["fill"] if HEX_RE.match(str(ln.get("fill", ""))) else lf
        d["stroke"] = ln["stroke"] if HEX_RE.match(str(ln.get("stroke", ""))) else ls
        lanes.append(d)
    nodes, ids = [], set()
    for k, n in enumerate(nodes_in):
        if not isinstance(n, dict):
            continue
        nid = str(n.get("id", "")) if ID_RE.match(str(n.get("id", ""))) else f"n{k + 1}"
        if nid in ids:
            continue
        ids.add(nid)
        shape = n.get("shape") if n.get("shape") in SHAPES else "round"
        color = n.get("color") if n.get("color") in PALETTE else None
        d = {"id": nid, "text": _s(n.get("text"), MAX_TEXT), "shape": shape, "lane": n.get("lane") if n.get("lane") in lane_ids else None,
             "col": int(_num(n.get("col"), 0, 0, 999)), "row": int(_num(n.get("row"), 0, 0, 999)), **box(n)}
        pf, ps = PALETTE.get(color or "white")
        d["fill"] = n["fill"] if HEX_RE.match(str(n.get("fill", ""))) else pf
        d["stroke"] = n["stroke"] if HEX_RE.match(str(n.get("stroke", ""))) else ps
        if color:
            d["color"] = color
        nodes.append(d)
    edges, eids = [], set()
    for k, e in enumerate(edges_in):
        if not isinstance(e, dict) or e.get("src") not in ids or e.get("dst") not in ids or e.get("src") == e.get("dst"):
            continue
        eid = str(e.get("id", "")) if ID_RE.match(str(e.get("id", ""))) else f"e{k + 1}"
        if eid in eids:
            eid = f"e{k + 1}_{len(eids)}"
        eids.add(eid)
        edges.append({"id": eid, "src": e["src"], "dst": e["dst"], "label": _s(e.get("label"), 60), "dashed": bool(e.get("dashed"))})
    out = {"version": 1, "template": tpl, "flow": _flow(tpl), "title": _s(st.get("title"), 80), "lanes": lanes, "nodes": nodes,
           "edges": edges}
    xe = [b["x"] + b["w"] for b in lanes + nodes] or [200.0]
    ye = [b["y"] + b["h"] for b in lanes + nodes] or [100.0]
    out["width"] = round(max(_num(st.get("width"), 0, 0, 1e5), max(xe) + 24), 1)
    out["height"] = round(max(_num(st.get("height"), 0, 0, 1e5), max(ye) + 24), 1)
    return out


# ================================================================ 箭头几何（与 roadmap.js 的 rmRoute 一致）
def route(a: Dict[str, Any], b: Dict[str, Any], flow: str) -> Dict[str, Any]:
    """两个节点之间的折线：选出两端的连接边（上下左右）和中间的拐点。"""
    ax0, ax1, ay0, ay1 = a["x"], a["x"] + a["w"], a["y"], a["y"] + a["h"]
    bx0, bx1, by0, by1 = b["x"], b["x"] + b["w"], b["y"], b["y"] + b["h"]
    ox = min(ax1, bx1) - max(ax0, bx0) > 0
    oy = min(ay1, by1) - max(ay0, by0) > 0
    if oy and not ox:
        horiz = True
    elif ox and not oy:
        horiz = False
    elif not ox and not oy:
        horiz = flow == "LR"
    else:
        horiz = False
    acx, acy, bcx, bcy = (ax0 + ax1) / 2, (ay0 + ay1) / 2, (bx0 + bx1) / 2, (by0 + by1) / 2
    if horiz:
        if bcx >= acx:
            s, t, p1, p2 = "right", "left", (ax1, acy), (bx0, bcy)
        else:
            s, t, p1, p2 = "left", "right", (ax0, acy), (bx1, bcy)
        if abs(p1[1] - p2[1]) < 0.5:
            pts = [p1, p2]
        else:
            mx = (p1[0] + p2[0]) / 2
            pts = [p1, (mx, p1[1]), (mx, p2[1]), p2]
    else:
        if bcy >= acy:
            s, t, p1, p2 = "bottom", "top", (acx, ay1), (bcx, by0)
        else:
            s, t, p1, p2 = "top", "bottom", (acx, ay0), (bcx, by1)
        if abs(p1[0] - p2[0]) < 0.5:
            pts = [p1, p2]
        else:
            my = (p1[1] + p2[1]) / 2
            pts = [p1, (p1[0], my), (p2[0], my), p2]
    return {"horizontal": horiz, "src_side": s, "dst_side": t, "points": pts}


SIDE_XY = {"top": (0.5, 0.0), "bottom": (0.5, 1.0), "left": (0.0, 0.5), "right": (1.0, 0.5)}


# ================================================================ draw.io 导出
def _drawio_style(n: Dict[str, Any]) -> str:
    base = {"rect": "rounded=0;", "round": "rounded=1;arcSize=12;", "stadium": "rounded=1;arcSize=50;",
            "diamond": "rhombus;", "database": "shape=cylinder3;boundedLbl=1;backgroundOutline=1;size=8;",
            "io": "shape=parallelogram;perimeter=parallelogramPerimeter;fixedSize=1;size=12;", "circle": "ellipse;"}[n["shape"]]
    return (base + f"whiteSpace=wrap;html=1;fillColor={n['fill']};strokeColor={n['stroke']};strokeWidth=1.5;"
            f"fontFamily=Helvetica;fontSize={TITLE_PX:g};fontColor=#1F2A24;spacing=6;")


def _html_label(text: str) -> str:
    paras = text.split("\n")
    head = escape(paras[0])
    rest = [escape(p) for p in paras[1:]]
    out = f"<b>{head}</b>" if head else ""
    if rest:
        out += "<br><span style=\"font-size:11px;color:#3D4943\">" + "<br>".join(rest) + "</span>"
    return out


def to_drawio(state: Dict[str, Any]) -> str:
    st = clean_state(state)
    attr = lambda s: escape(s, {'"': "&quot;", "\n": "&#10;"})  # noqa: E731
    cells = ['<mxCell id="0"/>', '<mxCell id="1" parent="0"/>']
    lane_by = {ln["id"]: ln for ln in st["lanes"]}
    horizontal_lanes = st["template"] == "lanes"
    if st["title"]:
        cells.append(f'<mxCell id="title" value="{attr(escape(st["title"]))}" style="text;html=1;fontSize=18;fontStyle=1;'
                     f'align=left;verticalAlign=middle;fontColor=#1F2A24;" vertex="1" parent="1">'
                     f'<mxGeometry x="24" y="16" width="{max(200, st["width"] - 48):.1f}" height="30" as="geometry"/></mxCell>')
    for ln in st["lanes"]:
        style = (f"swimlane;html=1;startSize={40 if horizontal_lanes else 30};rounded=1;arcSize=4;" +
                 ("horizontal=0;" if horizontal_lanes else "") +
                 ("align=left;spacingLeft=12;" if st["template"] == "vertical" else "") +
                 f"fillColor={ln['stroke']};swimlaneFillColor={ln['fill']};strokeColor={ln['stroke']};fontStyle=1;fontSize=14;"
                 "fontColor=#1F2A24;collapsible=0;container=1;")
        cells.append(f'<mxCell id="lane_{ln["id"]}" value="{attr(escape(ln["label"]))}" style="{style}" vertex="1" parent="1">'
                     f'<mxGeometry x="{ln["x"]:.1f}" y="{ln["y"]:.1f}" width="{ln["w"]:.1f}" height="{ln["h"]:.1f}" as="geometry"/></mxCell>')
    pos = {}
    for n in st["nodes"]:
        parent, ox, oy = "1", 0.0, 0.0
        ln = lane_by.get(n.get("lane"))
        cx, cy = n["x"] + n["w"] / 2, n["y"] + n["h"] / 2
        if ln and ln["x"] <= cx <= ln["x"] + ln["w"] and ln["y"] <= cy <= ln["y"] + ln["h"]:
            parent, ox, oy = f"lane_{ln['id']}", ln["x"], ln["y"]
        pos[n["id"]] = n
        cells.append(f'<mxCell id="n_{n["id"]}" value="{attr(_html_label(n["text"]))}" style="{_drawio_style(n)}" vertex="1" '
                     f'parent="{parent}"><mxGeometry x="{n["x"] - ox:.1f}" y="{n["y"] - oy:.1f}" width="{n["w"]:.1f}" '
                     f'height="{n["h"]:.1f}" as="geometry"/></mxCell>')
    for e in st["edges"]:
        r = route(pos[e["src"]], pos[e["dst"]], st["flow"])
        (ex, ey), (nx, ny) = SIDE_XY[r["src_side"]], SIDE_XY[r["dst_side"]]
        style = (f"edgeStyle=orthogonalEdgeStyle;rounded=1;orthogonalLoop=1;jettySize=auto;html=1;endArrow=block;endFill=1;"
                 f"strokeColor={EDGE_COLOR};strokeWidth=1.5;exitX={ex:g};exitY={ey:g};exitDx=0;exitDy=0;entryX={nx:g};entryY={ny:g};"
                 f"entryDx=0;entryDy=0;fontSize=11;fontColor=#3D4943;labelBackgroundColor=#FFFFFF;" + ("dashed=1;" if e["dashed"] else ""))
        cells.append(f'<mxCell id="e_{e["id"]}" value="{attr(escape(e["label"]))}" style="{style}" edge="1" parent="1" '
                     f'source="n_{e["src"]}" target="n_{e["dst"]}"><mxGeometry relative="1" as="geometry"/></mxCell>')
    w, h = int(st["width"]) + 1, int(st["height"]) + 1
    now = _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    name = attr(st["title"] or "技术路线图")
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            f'<mxfile host="SPC-Research-Studio" modified="{now}" type="device">'
            f'<diagram id="roadmap" name="{name}">'
            f'<mxGraphModel dx="{w}" dy="{h}" grid="1" gridSize="10" guides="1" tooltips="1" connect="1" arrows="1" fold="1" '
            f'page="1" pageScale="1" pageWidth="{max(w, 827)}" pageHeight="{max(h, 583)}" math="0" shadow="0">'
            f'<root>{"".join(cells)}</root></mxGraphModel></diagram></mxfile>\n')


# ================================================================ PowerPoint 导出（手写 OOXML）
EMU_PER_PX = 9525           # 96 dpi 下 1 px = 9525 EMU
SLIDE_W, SLIDE_H = 12192000, 6858000      # 16:9（33.867 × 19.05 厘米）
NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS_P = "http://schemas.openxmlformats.org/presentationml/2006/main"
REL_T = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PRST = {"rect": "rect", "round": "roundRect", "stadium": "flowChartTerminator", "diamond": "flowChartDecision",
        "database": "flowChartMagneticDisk", "io": "flowChartInputOutput", "circle": "ellipse"}
# 连接点编号：四个点的形状依次是 上、左、下、右；椭圆有八个点（上 0、左 2、下 4、右 6）
CXN_IDX = {"top": 0, "left": 1, "bottom": 2, "right": 3}
CXN_IDX_ELLIPSE = {"top": 0, "left": 2, "bottom": 4, "right": 6}


def _hex(c: str) -> str:
    return c.lstrip("#").upper() if HEX_RE.match(c or "") else "33413A"


def _run(text: str, sz: int, bold: bool, color: str) -> str:
    b = ' b="1"' if bold else ""
    return (f'<a:r><a:rPr lang="zh-CN" altLang="en-US" sz="{sz}"{b} dirty="0">'
            f'<a:solidFill><a:srgbClr val="{color}"/></a:solidFill><a:latin typeface="Arial"/>'
            f'<a:ea typeface="{EA_FONT}"/><a:cs typeface="Arial"/></a:rPr><a:t>{escape(text)}</a:t></a:r>')


def _paras(text: str, sz_title: int, sz_body: int, algn: str = "ctr", first_bold: bool = True) -> str:
    out = []
    for k, p in enumerate(text.split("\n") or [""]):
        bold = first_bold and k == 0
        sz = sz_title if k == 0 else sz_body
        run = _run(p, sz, bold, "1F2A24" if k == 0 else "3D4943") if p else ""
        out.append(f'<a:p><a:pPr algn="{algn}"/>{run}<a:endParaRPr lang="zh-CN" altLang="en-US" sz="{sz}" dirty="0"/></a:p>')
    return "".join(out)


def _sp(sid: int, name: str, x: int, y: int, w: int, h: int, prst: str, fill: Optional[str], line: Optional[str],
        body: str, *, line_w: int = 19050, dash: bool = False, txbox: bool = False, anchor: str = "ctr", vert: str = "",
        ins: int = 45720) -> str:
    fill_xml = f'<a:solidFill><a:srgbClr val="{fill}"/></a:solidFill>' if fill else "<a:noFill/>"
    line_xml = (f'<a:ln w="{line_w}"><a:solidFill><a:srgbClr val="{line}"/></a:solidFill>' +
                ('<a:prstDash val="dash"/>' if dash else "") + "</a:ln>") if line else "<a:ln><a:noFill/></a:ln>"
    vert_attr = f' vert="{vert}"' if vert else ""
    tb = ' txBox="1"' if txbox else ""
    qname = escape(name, {'"': "&quot;"})
    return (f'<p:sp><p:nvSpPr><p:cNvPr id="{sid}" name="{qname}"/>'
            f'<p:cNvSpPr{tb}/><p:nvPr/></p:nvSpPr>'
            f'<p:spPr><a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{max(w, 1)}" cy="{max(h, 1)}"/></a:xfrm>'
            f'<a:prstGeom prst="{prst}"><a:avLst/></a:prstGeom>{fill_xml}{line_xml}</p:spPr>'
            f'<p:txBody><a:bodyPr wrap="square" lIns="{ins}" tIns="{ins // 2}" rIns="{ins}" bIns="{ins // 2}" rtlCol="0" '
            f'anchor="{anchor}"{vert_attr}><a:noAutofit/></a:bodyPr><a:lstStyle/>{body}</p:txBody></p:sp>')


def _connector(cid: int, name: str, pts: List[Tuple[int, int]], horizontal: bool, src: Tuple[int, int], dst: Tuple[int, int],
               dashed: bool, color: str, line_w: int) -> str:
    """一条连在两个形状上的原生连接线（直线或三段折线），末端带箭头。"""
    (x1, y1), (x2, y2) = pts[0], pts[-1]
    dx, dy = x2 - x1, y2 - y1
    rot = 0
    if len(pts) == 2:
        prst = "straightConnector1"
        flip_h, flip_v = dx < 0, dy < 0
        offx, offy, cx, cy = min(x1, x2), min(y1, y2), abs(dx), abs(dy)
    else:
        prst = "bentConnector3"
        if horizontal:          # 先横、再竖、再横
            flip_h, flip_v = dx < 0, dy < 0
            offx, offy, cx, cy = min(x1, x2), min(y1, y2), abs(dx), abs(dy)
        else:                   # 先竖、再横、再竖：把横向的折线顺时针转 90°
            rot = 5400000
            W, H = abs(dx), abs(dy)
            ccx, ccy = (x1 + x2) / 2, (y1 + y2) / 2
            offx, offy, cx, cy = int(round(ccx - H / 2)), int(round(ccy - W / 2)), H, W
            # 转 90° 以后：不翻转是 右上 → 左下；flipV 左上 → 右下；flipH 右下 → 左上；两者都翻 左下 → 右上
            if dy >= 0:
                flip_h, flip_v = False, dx >= 0
            else:
                flip_h, flip_v = True, dx >= 0
    attrs = (f' rot="{rot}"' if rot else "") + (' flipH="1"' if flip_h else "") + (' flipV="1"' if flip_v else "")
    av = '<a:avLst><a:gd name="adj1" fmla="val 50000"/></a:avLst>' if prst == "bentConnector3" else "<a:avLst/>"
    return (f'<p:cxnSp><p:nvCxnSpPr><p:cNvPr id="{cid}" name="{escape(name)}"/><p:cNvCxnSpPr>'
            f'<a:stCxn id="{src[0]}" idx="{src[1]}"/><a:endCxn id="{dst[0]}" idx="{dst[1]}"/></p:cNvCxnSpPr><p:nvPr/></p:nvCxnSpPr>'
            f'<p:spPr><a:xfrm{attrs}><a:off x="{int(offx)}" y="{int(offy)}"/><a:ext cx="{int(cx)}" cy="{int(cy)}"/></a:xfrm>'
            f'<a:prstGeom prst="{prst}">{av}</a:prstGeom><a:ln w="{line_w}"><a:solidFill><a:srgbClr val="{color}"/></a:solidFill>' +
            ('<a:prstDash val="dash"/>' if dashed else "") +
            '<a:round/><a:tailEnd type="triangle" w="med" len="med"/></a:ln></p:spPr></p:cxnSp>')


def slide_xml(state: Dict[str, Any]) -> str:
    st = clean_state(state)
    margin = 380000
    title_h = 560000 if st["title"] else 0
    avail_w, avail_h = SLIDE_W - 2 * margin, SLIDE_H - 2 * margin - title_h
    # 画布里去掉留白后的实际范围
    boxes = st["lanes"] + st["nodes"]
    x0 = min([b["x"] for b in boxes] or [0]); y0 = min([b["y"] for b in boxes] or [0])
    x1 = max([b["x"] + b["w"] for b in boxes] or [1]); y1 = max([b["y"] + b["h"] for b in boxes] or [1])
    s = min(avail_w / max(x1 - x0, 1), avail_h / max(y1 - y0, 1), EMU_PER_PX * 1.6)   # 每 px 多少 EMU
    offx = margin + (avail_w - (x1 - x0) * s) / 2
    offy = margin + title_h + (avail_h - (y1 - y0) * s) / 2
    X = lambda v: int(round(offx + (v - x0) * s))  # noqa: E731
    Y = lambda v: int(round(offy + (v - y0) * s))  # noqa: E731
    L = lambda v: int(round(v * s))  # noqa: E731
    pt = lambda px: max(600, min(2400, int(round(px * s / 12700 * 100))))   # 字号：px → 百分之一磅  # noqa: E731
    sz_title, sz_body = pt(TITLE_PX), pt(BODY_PX)
    line_w = max(9525, min(28575, int(1.5 * s)))
    shapes, sid = [], 2
    if st["title"]:
        shapes.append(_sp(sid, "标题", margin, margin - 60000, avail_w, title_h, "rect", None, None,
                          _paras(st["title"], 2400, 2400, "l"), txbox=True, anchor="ctr"))
        sid += 1
    horizontal_lanes = st["template"] == "lanes"
    for ln in st["lanes"]:
        lx, ly, lw, lh = X(ln["x"]), Y(ln["y"]), L(ln["w"]), L(ln["h"])
        shapes.append(_sp(sid, f"泳道 {ln['label']}", lx, ly, lw, lh, "rect", _hex(ln["fill"]), _hex(ln["stroke"]), "<a:p><a:endParaRPr lang=\"zh-CN\"/></a:p>",
                          line_w=line_w, dash=True))
        sid += 1
        if horizontal_lanes:     # 左侧竖排标题条
            hw = L(40)
            shapes.append(_sp(sid, f"泳道标题 {ln['label']}", lx, ly, hw, lh, "rect", _hex(ln["stroke"]), None,
                              _paras(ln["label"], pt(14), pt(14)), vert="eaVert", ins=18000))
        else:                    # 顶部标题条（竖向流程靠左写，免得被中间的箭头穿过）
            algn = "l" if st["template"] == "vertical" else "ctr"
            shapes.append(_sp(sid, f"泳道标题 {ln['label']}", lx, ly, lw, L(30), "rect", _hex(ln["stroke"]), None,
                              _paras(ln["label"], pt(14), pt(14), algn), ins=72000))
        sid += 1
    ids: Dict[str, Tuple[int, Dict[str, Any]]] = {}
    for n in st["nodes"]:
        body = _paras(n["text"], sz_title, sz_body)
        shapes.append(_sp(sid, f"节点 {n['id']}", X(n["x"]), Y(n["y"]), L(n["w"]), L(n["h"]), PRST[n["shape"]],
                          _hex(n["fill"]), _hex(n["stroke"]), body, line_w=line_w, ins=54000))
        ids[n["id"]] = (sid, n)
        sid += 1
    labels = []
    for e in st["edges"]:
        (ia, a), (ib, b) = ids[e["src"]], ids[e["dst"]]
        r = route(a, b, st["flow"])
        pts = [(X(px), Y(py)) for px, py in r["points"]]
        ca = (CXN_IDX_ELLIPSE if a["shape"] == "circle" else CXN_IDX)[r["src_side"]]
        cb = (CXN_IDX_ELLIPSE if b["shape"] == "circle" else CXN_IDX)[r["dst_side"]]
        shapes.append(_connector(sid, f"箭头 {e['id']}", pts, r["horizontal"], (ia, ca), (ib, cb), e["dashed"], _hex(EDGE_COLOR), line_w))
        sid += 1
        if e["label"]:
            mx = sum(p[0] for p in r["points"]) / len(r["points"])
            my = sum(p[1] for p in r["points"]) / len(r["points"])
            tw = sum(_cw(c) for c in e["label"]) * BODY_PX + 16
            labels.append(_sp(0, f"箭头文字 {e['id']}", X(mx - tw / 2), Y(my - 10), L(tw), L(20), "rect", "FFFFFF", None,
                              _paras(e["label"], sz_body, sz_body, first_bold=False), txbox=True, ins=0))
    for lab in labels:      # 文字框盖在连接线上
        shapes.append(lab.replace('<p:cNvPr id="0"', f'<p:cNvPr id="{sid}"', 1))
        sid += 1
    return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<p:sld xmlns:a="{NS_A}" xmlns:r="{NS_R}" xmlns:p="{NS_P}">'
            '<p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
            '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
            + "".join(shapes) +
            '</p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sld>')


def _theme() -> str:
    cl = [("dk1", '<a:sysClr val="windowText" lastClr="000000"/>'), ("lt1", '<a:sysClr val="window" lastClr="FFFFFF"/>'),
          ("dk2", '<a:srgbClr val="1F2A24"/>'), ("lt2", '<a:srgbClr val="E8F1EB"/>'), ("accent1", '<a:srgbClr val="2E7D57"/>'),
          ("accent2", '<a:srgbClr val="3A6EA5"/>'), ("accent3", '<a:srgbClr val="C27C1A"/>'), ("accent4", '<a:srgbClr val="7E57A8"/>'),
          ("accent5", '<a:srgbClr val="B8433A"/>'), ("accent6", '<a:srgbClr val="2A8C88"/>'), ("hlink", '<a:srgbClr val="0563C1"/>'),
          ("folHlink", '<a:srgbClr val="954F72"/>')]
    clr = "".join(f"<a:{k}>{v}</a:{k}>" for k, v in cl)
    font = (f'<a:latin typeface="Arial"/><a:ea typeface="{EA_FONT}"/><a:cs typeface="Arial"/>'
            f'<a:font script="Hans" typeface="{EA_FONT}"/>')
    fill = '<a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
    lines = "".join(f'<a:ln w="{w}" cap="flat" cmpd="sng" algn="ctr"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
                    '<a:prstDash val="solid"/><a:miter lim="800000"/></a:ln>' for w in (6350, 12700, 19050))
    return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<a:theme xmlns:a="{NS_A}" name="SPC">'
            f'<a:themeElements><a:clrScheme name="SPC">{clr}</a:clrScheme>'
            f'<a:fontScheme name="SPC"><a:majorFont>{font}</a:majorFont><a:minorFont>{font}</a:minorFont></a:fontScheme>'
            f'<a:fmtScheme name="SPC"><a:fillStyleLst>{fill * 3}</a:fillStyleLst><a:lnStyleLst>{lines}</a:lnStyleLst>'
            '<a:effectStyleLst><a:effectStyle><a:effectLst/></a:effectStyle><a:effectStyle><a:effectLst/></a:effectStyle>'
            '<a:effectStyle><a:effectLst/></a:effectStyle></a:effectStyleLst>'
            f'<a:bgFillStyleLst>{fill * 3}</a:bgFillStyleLst></a:fmtScheme></a:themeElements>'
            '<a:objectDefaults/><a:extraClrSchemeLst/></a:theme>')


_EMPTY_TREE = ('<p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
               '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm>'
               '</p:grpSpPr></p:spTree></p:cSld>')
_HDR = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'


def _rels(items: List[Tuple[str, str, str]]) -> str:
    body = "".join(f'<Relationship Id="{i}" Type="{REL_T}/{t}" Target="{tg}"/>' for i, t, tg in items)
    return f'{_HDR}<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{body}</Relationships>'


def pptx_parts(state: Dict[str, Any]) -> Dict[str, str]:
    title = _s((state or {}).get("title"), 80) or "技术路线图"
    now = _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    ct = (f'{_HDR}<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
          '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
          '<Default Extension="xml" ContentType="application/xml"/>'
          '<Override PartName="/ppt/presentation.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/>'
          '<Override PartName="/ppt/slideMasters/slideMaster1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideMaster+xml"/>'
          '<Override PartName="/ppt/slideLayouts/slideLayout1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml"/>'
          '<Override PartName="/ppt/slides/slide1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>'
          '<Override PartName="/ppt/theme/theme1.xml" ContentType="application/vnd.openxmlformats-officedocument.theme+xml"/>'
          '<Override PartName="/ppt/presProps.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.presProps+xml"/>'
          '<Override PartName="/ppt/viewProps.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.viewProps+xml"/>'
          '<Override PartName="/ppt/tableStyles.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.tableStyles+xml"/>'
          '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
          '<Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/>'
          '</Types>')
    pres = (f'{_HDR}<p:presentation xmlns:a="{NS_A}" xmlns:r="{NS_R}" xmlns:p="{NS_P}" saveSubsetFonts="1">'
            '<p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst>'
            '<p:sldIdLst><p:sldId id="256" r:id="rId2"/></p:sldIdLst>'
            f'<p:sldSz cx="{SLIDE_W}" cy="{SLIDE_H}"/><p:notesSz cx="6858000" cy="9144000"/>'
            '<p:defaultTextStyle><a:defPPr><a:defRPr lang="zh-CN"/></a:defPPr></p:defaultTextStyle></p:presentation>')
    master = (f'{_HDR}<p:sldMaster xmlns:a="{NS_A}" xmlns:r="{NS_R}" xmlns:p="{NS_P}">'
              '<p:cSld><p:bg><p:bgRef idx="1001"><a:schemeClr val="bg1"/></p:bgRef></p:bg>' + _EMPTY_TREE[len("<p:cSld>"):] +
              '<p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" accent3="accent3" '
              'accent4="accent4" accent5="accent5" accent6="accent6" hlink="hlink" folHlink="folHlink"/>'
              '<p:sldLayoutIdLst><p:sldLayoutId id="2147483649" r:id="rId1"/></p:sldLayoutIdLst>'
              '<p:txStyles><p:titleStyle><a:lvl1pPr><a:defRPr sz="2800"/></a:lvl1pPr></p:titleStyle>'
              '<p:bodyStyle><a:lvl1pPr><a:defRPr sz="1800"/></a:lvl1pPr></p:bodyStyle>'
              '<p:otherStyle><a:lvl1pPr><a:defRPr sz="1200"/></a:lvl1pPr></p:otherStyle></p:txStyles></p:sldMaster>')
    layout = (f'{_HDR}<p:sldLayout xmlns:a="{NS_A}" xmlns:r="{NS_R}" xmlns:p="{NS_P}" type="blank" preserve="1">'
              '<p:cSld name="Blank">' + _EMPTY_TREE[len("<p:cSld>"):] +
              '<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sldLayout>')
    return {
        "[Content_Types].xml": ct,
        "_rels/.rels": _rels([("rId1", "officeDocument", "ppt/presentation.xml"),
                              ("rId2", "metadata/core-properties", "docProps/core.xml"),
                              ("rId3", "extended-properties", "docProps/app.xml")]).replace(
            f"{REL_T}/metadata/core-properties", "http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties"),
        "docProps/core.xml": (f'{_HDR}<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
                              'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" '
                              'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
                              f'<dc:title>{escape(title)}</dc:title><dc:creator>SPC 科研控制台</dc:creator>'
                              f'<dcterms:created xsi:type="dcterms:W3CDTF">{now}</dcterms:created>'
                              f'<dcterms:modified xsi:type="dcterms:W3CDTF">{now}</dcterms:modified></cp:coreProperties>'),
        "docProps/app.xml": (f'{_HDR}<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties">'
                             '<Application>SPC Research Studio</Application><Slides>1</Slides></Properties>'),
        "ppt/presentation.xml": pres,
        "ppt/_rels/presentation.xml.rels": _rels([("rId1", "slideMaster", "slideMasters/slideMaster1.xml"),
                                                   ("rId2", "slide", "slides/slide1.xml"), ("rId3", "theme", "theme/theme1.xml"),
                                                   ("rId4", "presProps", "presProps.xml"), ("rId5", "viewProps", "viewProps.xml"),
                                                   ("rId6", "tableStyles", "tableStyles.xml")]),
        "ppt/slideMasters/slideMaster1.xml": master,
        "ppt/slideMasters/_rels/slideMaster1.xml.rels": _rels([("rId1", "slideLayout", "../slideLayouts/slideLayout1.xml"),
                                                                ("rId2", "theme", "../theme/theme1.xml")]),
        "ppt/slideLayouts/slideLayout1.xml": layout,
        "ppt/slideLayouts/_rels/slideLayout1.xml.rels": _rels([("rId1", "slideMaster", "../slideMasters/slideMaster1.xml")]),
        "ppt/slides/slide1.xml": slide_xml(state),
        "ppt/slides/_rels/slide1.xml.rels": _rels([("rId1", "slideLayout", "../slideLayouts/slideLayout1.xml")]),
        "ppt/theme/theme1.xml": _theme(),
        "ppt/presProps.xml": f'{_HDR}<p:presentationPr xmlns:a="{NS_A}" xmlns:r="{NS_R}" xmlns:p="{NS_P}"/>',
        "ppt/viewProps.xml": (f'{_HDR}<p:viewPr xmlns:a="{NS_A}" xmlns:r="{NS_R}" xmlns:p="{NS_P}">'
                              '<p:normalViewPr><p:restoredLeft sz="15620"/><p:restoredTop sz="94660"/></p:normalViewPr>'
                              '<p:gridSpacing cx="72008" cy="72008"/></p:viewPr>'),
        "ppt/tableStyles.xml": (f'{_HDR}<a:tblStyleLst xmlns:a="{NS_A}" def="{{5C22544A-7EE6-4342-B048-85BDC9FD1C3A}}"/>'),
    }


def to_pptx(state: Dict[str, Any]) -> bytes:
    parts = pptx_parts(state)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name in ["[Content_Types].xml"] + [k for k in parts if k != "[Content_Types].xml"]:
            z.writestr(name, parts[name].encode("utf-8"))
    return buf.getvalue()


# ================================================================ 接口
def _fname(title: str) -> str:
    s = re.sub(r'[\\/:*?"<>|\s]+', "_", title or "").strip("_")
    return s[:60] or "roadmap"


def generate_api(req: Dict[str, Any]) -> Dict[str, Any]:
    """{structure, template, lang} → 排好的图（state）。"""
    tpl = req.get("template") or "lanes"
    lang = "en" if req.get("lang") == "en" else "zh"
    g = build(req.get("structure") or {}, lang)
    if _s(req.get("title"), 80):
        g["title"] = _s(req.get("title"), 80)
    return {"state": place(g, tpl)}


def layout_api(req: Dict[str, Any]) -> Dict[str, Any]:
    """{state, template} → 按当前位置推出顺序后重新排版（可同时换模板）。节点文字、颜色、形状和箭头都保留。"""
    st = clean_state(req.get("state"))
    tpl = req.get("template") or st["template"]
    if tpl not in TEMPLATES:
        raise InputError("模板只能是 竖向流程、多阶段技术路线图 或 左右流程")
    g = derive(st)
    return {"state": place(g, tpl)}


def export_api(req: Dict[str, Any]) -> Dict[str, Any]:
    """{state, format: drawio | pptx} → {filename, mime, base64, bytes}。"""
    fmt = req.get("format")
    st = clean_state(req.get("state"))
    if not st["nodes"]:
        raise InputError("图里还没有节点")
    name = _fname(st["title"] or "技术路线图")
    if fmt == "drawio":
        data = to_drawio(st).encode("utf-8")
        mime = "application/vnd.jgraph.mxfile"
    elif fmt == "pptx":
        data = to_pptx(st)
        mime = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
    else:
        raise InputError("导出格式只能是 drawio 或 pptx")
    return {"filename": f"{name}.{fmt}", "mime": mime, "base64": base64.b64encode(data).decode("ascii"), "bytes": len(data)}


ROUTES = {
    "/api/roadmap/generate": generate_api,
    "/api/roadmap/layout": layout_api,
    "/api/roadmap/export": export_api,
}
BIG_BODY = {"/api/roadmap/layout": 2 * 1024 * 1024, "/api/roadmap/export": 2 * 1024 * 1024,
            "/api/roadmap/generate": 512 * 1024}
