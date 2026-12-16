"""神经网络结构图的论文风格排版（纯几何，网页、SVG/PNG/PDF、draw.io、PowerPoint 共用同一份坐标）。

三种画法（style）：
  blocks3d  立体块：每层一块斜投影的“板”，高度随时刻数 / 宽度（对数）变，厚度随通道数变（类似常见的 CNN 结构图）；
  nodes     神经元：每层一列圆点（最多画 7 个，多的用 ⋮ 省略，个数写在下面），层间画细连线；
            全连接是全连，卷积是局部连，激活 / 归一化 / Dropout 是一对一（Dropout 画出被丢掉的单元）；
  flat      扁平块：紧凑的圆角矩形，名字写在块里。
按层的类型上色（一套低饱和度的期刊配色），残差连接画成从主线分出、从上方绕过去的圆角弧线，汇入 ⊕ 加法节点；
每层下面写名字和维数（数学写成 $...$，网页用 MathText 排版）；图例在最下面。层太多时自动换行（不会重叠）。
图里不放说明句子：说明（caption）作为单独字段返回，网页放在图下方的 HTML 里。
"""
from __future__ import annotations

import math
import re
from typing import Any, Dict, List, Optional, Tuple

from . import diagstyle as DS

STYLES = ("blocks3d", "nodes", "flat")
DEFAULT_STYLE = "blocks3d"

# 期刊风格的低饱和配色：(填充, 描边)
PALETTE: Dict[str, Tuple[str, str]] = {
    "input": ("#E3E3E3", "#7A7A7A"),
    "dense": ("#A9C6E0", "#3F6E96"),
    "conv1d": ("#F2C6A0", "#B5692F"),
    "lstm": ("#C9BCDD", "#68549A"),
    "batchnorm": ("#B7DCC8", "#3E8763"),
    "dropout": ("#F4F4F4", "#9A9A9A"),
    "activation": ("#F1E0A0", "#A3871F"),
    "flatten": ("#D8DCE2", "#6A7381"),
    "head": ("#A9D5CD", "#2E7D70"),
    "stat": ("#FFFFFF", "#3A3A3A"),
    "add": ("#FFFFFF", "#B5443E"),
}
INK, BODY, MUTED, EDGE, RES, LINK = "#222222", "#444444", "#808080", "#4A4A4A", "#B5443E", "#A3A9B0"
FONT = "Helvetica, Arial, 'PingFang SC', 'Microsoft YaHei', sans-serif"

NAMES = {  # (中文, English)
    "input": ("输入", "Input"), "dense": ("全连接", "Dense"), "conv1d": ("一维卷积", "Conv1D"), "lstm": ("LSTM", "LSTM"),
    "batchnorm": ("批归一化", "BatchNorm"), "dropout": ("Dropout", "Dropout"), "flatten": ("摊平", "Flatten"),
    "head": ("输出层", "Output"), "stat": ("统计量", "Statistic"),
}
LEGEND_NAMES = {
    "input": ("输入", "Input"), "dense": ("全连接层", "Dense"), "conv1d": ("卷积层", "Convolution"), "lstm": ("LSTM 层", "LSTM"),
    "batchnorm": ("归一化", "Normalization"), "dropout": ("Dropout", "Dropout"), "activation": ("激活函数", "Activation"),
    "flatten": ("摊平", "Flatten"), "head": ("输出层", "Output"), "stat": ("监控统计量", "Monitoring statistic"),
    "add": ("残差相加", "Residual add"),
}
LEGEND_ORDER = ["input", "dense", "conv1d", "lstm", "batchnorm", "dropout", "activation", "flatten", "head", "stat", "add"]
ACT_NAME = {"relu": "ReLU", "tanh": "tanh", "sigmoid": "Sigmoid", "gelu": "GELU"}
OPS = ("activation", "dropout", "batchnorm")

# 几何常数（px）
M = 22.0                    # 外边距
W_MAX = 1000.0              # 一行内容的最大宽度，超过就换行
GAP = {"blocks3d": 26.0, "nodes": 30.0, "flat": 20.0}
OX, OY = 12.0, -9.0         # 立体块的斜投影偏移（所有块相同）
ADD_R = 7.0                 # ⊕ 半径
LEV = 11.0                  # 残差弧每层的高度差
NEU_R, NEU_PITCH, NEU_MAX = 5.5, 15.0, 8
LAB1, LAB2 = 10.5, 10.0     # 标签字号
TITLE_H = 30.0


# ---------------------------------------------------------------------- 文字
def plain(s: str) -> str:
    """$...$ 里的 LaTeX 子集 → 纯文字（量宽度、draw.io 以外的纯文本导出用）。"""
    def conv(m):
        t = m.group(1)
        t = t.replace("\\times", "×").replace("\\cdot", "·").replace("\\le", "≤").replace("\\ge", "≥")
        t = re.sub(r"\\([A-Za-z]+)", r"\1", t)
        t = re.sub(r"[_^]\{([^}]*)\}", r"\1", t)
        t = re.sub(r"[_^](.)", r"\1", t)
        return t.replace("{", "").replace("}", "")
    return re.sub(r"\$([^$]*)\$", conv, s or "")


_SUB = {"t": "ₜ", "i": "ᵢ", "j": "ⱼ", "k": "ₖ", "0": "₀", "1": "₁", "2": "₂", "3": "₃", "n": "ₙ", "p": "ₚ"}


def unicode_text(s: str) -> str:
    """$...$ → Unicode 文字（简单下标换成下标字符），PowerPoint 用。"""
    def conv(m):
        t = m.group(1).replace("\\times", "×").replace("\\cdot", "·")
        t = re.sub(r"_\{?([A-Za-z0-9])\}?", lambda k: _SUB.get(k.group(1), k.group(1)), t)
        t = re.sub(r"\\([A-Za-z]+)", r"\1", t)
        return t.replace("{", "").replace("}", "")
    return re.sub(r"\$([^$]*)\$", conv, s or "")


def math_html(s: str) -> str:
    """$...$ → draw.io 的 HTML 标签：变量斜体、真正的下标（<sub>）。"""
    from xml.sax.saxutils import escape
    out = []
    for k, part in enumerate(re.split(r"\$", s or "")):
        if k % 2 == 0:
            out.append(escape(part))
            continue
        t = part.replace("\\times", "×").replace("\\cdot", "·")
        i, buf = 0, []
        while i < len(t):
            c = t[i]
            if c in "_^" and i + 1 < len(t):
                tag = "sub" if c == "_" else "sup"
                if t[i + 1] == "{":
                    j = t.find("}", i + 2)
                    j = len(t) if j < 0 else j
                    arg, i = t[i + 2:j], j + 1
                else:
                    arg, i = t[i + 1], i + 2
                buf.append(f"<{tag}>" + "".join(f"<i>{escape(ch)}</i>" if ch.isalpha() else escape(ch) for ch in arg) + f"</{tag}>")
                continue
            if c == "\\":
                m = re.match(r"\\([A-Za-z]+)", t[i:])
                buf.append(escape(m.group(1)) if m else "")
                i += len(m.group(0)) if m else 1
                continue
            buf.append(f"<i>{escape(c)}</i>" if c.isalpha() else escape(c))
            i += 1
        out.append("".join(buf))
    return "".join(out)


def tw(s: str, px: float) -> float:
    return DS.text_width(plain(s), px)


# ---------------------------------------------------------------------- 小工具
def _clamp(v, lo, hi):
    return max(lo, min(hi, v))


def size_of(v: float) -> float:
    """一个维数 → 高度（对数刻度）：1 → 16，8 → 52，64 → 88。"""
    return _clamp(16 + 12 * math.log2(max(v, 1)), 16, 92)


def thick_of(c: float) -> float:
    """通道数 → 立体块的厚度。"""
    return _clamp(4 + 4.5 * math.log2(max(c, 1)), 6, 30)


def dims_text(shape) -> str:
    if not shape:
        return "?"
    return "×".join(str(int(v)) for v in shape)


def rounded_path(pts: List[List[float]], r: float = 10.0) -> str:
    """折线 → 拐角处为圆角的 SVG path。"""
    if not pts:
        return ""
    d = [f"M{pts[0][0]:.1f},{pts[0][1]:.1f}"]
    for k in range(1, len(pts) - 1):
        (ax, ay), (px, py), (bx, by) = pts[k - 1], pts[k], pts[k + 1]
        la, lb = math.hypot(px - ax, py - ay), math.hypot(bx - px, by - py)
        rr = min(r, la / 2, lb / 2)
        if rr < 0.5 or la == 0 or lb == 0:
            d.append(f"L{px:.1f},{py:.1f}")
            continue
        x1, y1 = px + (ax - px) * rr / la, py + (ay - py) * rr / la
        x2, y2 = px + (bx - px) * rr / lb, py + (by - py) * rr / lb
        d.append(f"L{x1:.1f},{y1:.1f}Q{px:.1f},{py:.1f} {x2:.1f},{y2:.1f}")
    d.append(f"L{pts[-1][0]:.1f},{pts[-1][1]:.1f}")
    return "".join(d)


def levels(spans: List[Tuple[float, float]]) -> List[int]:
    """弧线的高度层：区间重叠的放到不同层（贪心，短的在下）。"""
    order = sorted(range(len(spans)), key=lambda k: (spans[k][1] - spans[k][0], spans[k][0]))
    used: List[List[Tuple[float, float]]] = []
    lev = [0] * len(spans)
    for k in order:
        a, b = spans[k]
        for L, occ in enumerate(used):
            if all(b <= c or a >= d for c, d in occ):
                occ.append((a, b))
                lev[k] = L
                break
        else:
            used.append([(a, b)])
            lev[k] = len(used) - 1
    return lev


def break_rows(widths: List[float], gap: float, max_width: float, spans: List[Tuple[int, int]]) -> List[List[int]]:
    """把一串宽度分成若干行：行数最少；其次尽量不在残差连接中间换行；再其次各行一样长（平方和最小）。
    spans：残差连接的 (起点组, 终点组)，在 k 和 k+1 之间换行时 s <= k < t 的连接会跨行。"""
    n = len(widths)
    if n == 0:
        return []
    pre = [0.0]
    for w in widths:
        pre.append(pre[-1] + w)
    row_w = lambda i, j: pre[j] - pre[i] + gap * (j - i - 1)  # noqa: E731   第 i..j-1 组
    INF = float("inf")
    best = [INF] * (n + 1)
    back = [0] * (n + 1)
    best[0] = 0.0
    for j in range(1, n + 1):
        for i in range(j - 1, -1, -1):
            w = row_w(i, j)
            if w > max_width and i < j - 1:
                break
            cross = sum(1 for s, t in spans if s <= j - 1 < t) if j < n else 0
            c = best[i] + 1e8 + w * w + 2e5 * cross
            if c < best[j]:
                best[j], back[j] = c, i
    rows, j = [], n
    while j > 0:
        i = back[j]
        rows.append(list(range(i, j)))
        j = i
    return rows[::-1]


def colors_of(typ: str) -> Dict[str, str]:
    fill, stroke = PALETTE.get(typ, PALETTE["flatten"])
    return {"fill": fill, "stroke": stroke, "top": DS.mix(fill, "#FFFFFF", 0.45), "side": DS.mix(fill, "#000000", 0.16)}


# ---------------------------------------------------------------------- 每一块的内容
def _items(info: Dict[str, Any], lang: str) -> List[Dict[str, Any]]:
    en = lang == "en"
    nm = lambda k: NAMES[k][1 if en else 0]  # noqa: E731
    items = [{"id": "input", "kind": "input", "type": "input", "shape": info.get("input_shape"), "name": nm("input"),
              "extra": "", "params": 0, "explain": info.get("input_explain", "")}]
    for r in info["layers"]:
        sp, t = r["spec"], r["type"]
        extra = ""
        if t == "activation":
            name = ACT_NAME.get(sp.get("fn"), sp.get("fn", ""))
        else:
            name = nm(t)
        if t == "conv1d":
            extra = f"$k={sp['kernel']}$" + (" valid" if sp.get("padding") == "valid" else "")
        elif t == "dropout":
            extra = f"$p={sp['rate']:g}$"
        elif t == "lstm" and sp.get("return_sequences"):
            extra = "seq" if en else "序列"
        items.append({"id": r["id"], "kind": "layer", "type": t, "shape": r.get("out_shape"), "name": name, "extra": extra,
                      "params": r.get("params", 0), "explain": r.get("explain", ""), "spec": sp})
    if info.get("head"):
        hd = info["head"]
        items.append({"id": "head", "kind": "head", "type": "head", "shape": hd.get("out_shape"), "name": nm("head"),
                      "extra": "", "params": hd.get("params", 0), "explain": hd.get("explain", "")})
    items.append({"id": "stat", "kind": "stat", "type": "stat", "shape": None, "name": nm("stat"),
                  "extra": "", "params": 0,
                  "explain": ("mean of r²/v over the outputs; ≈ 1 in control; alarm when above the calibrated limit h"
                              if en else "各输出的 r²/v 的平均；在控时约为 1；超过校准的控制限 h 就报警")})
    return items


def _label_lines(it: Dict[str, Any], style: str, lang: str) -> Tuple[str, List[str]]:
    """（块里的字, 块下面的几行标签）"""
    en = lang == "en"
    t = it["type"]
    if t == "stat":
        return "$T_t$", [it["name"], ("alarm: $T_t>h$" if en else "$T_t>h$ 报警")]
    if t in OPS:
        under = it["extra"]
    else:
        under = dims_text(it["shape"]) + (", " + it["extra"] if it["extra"] else "")
    if style == "flat":
        return it["name"], [under] if under else []
    return "", [it["name"]] + ([under] if under else [])


def _neuron_count(shape) -> int:
    if not shape:
        return 1
    n = 1
    for v in shape:
        n *= int(v)
    return max(1, n)


# ---------------------------------------------------------------------- 排版
def layout(info: Dict[str, Any], lang: str = "zh", theme: Any = None, title: Optional[str] = None,
           style: Optional[str] = None, max_width: float = W_MAX) -> Dict[str, Any]:
    style = style if style in STYLES else DEFAULT_STYLE
    en = lang == "en"
    tid = DS.theme_id(theme)
    a = info["arch"]
    items = _items(info, lang)
    gap = GAP[style]
    pos = {it["id"]: k for k, it in enumerate(items)}
    res = [(r["from"], r["to"]) for r in a.get("residuals", []) if r.get("from") in pos and r.get("to") in pos
           and pos[r["from"]] < pos[r["to"]]]
    add_to = []
    for _, t in res:
        if t not in add_to:
            add_to.append(t)
    inline_add = style != "nodes"

    # ---- 每块的尺寸
    for it in items:
        it["inner"], it["under"] = _label_lines(it, style, lang)
        t, shp = it["type"], it["shape"]
        it["col"] = colors_of(t)
        if t == "stat":
            w = max(40.0, tw(it["inner"], 13) + 18)
            it.update(geo="stat", w=w, h=28.0, vw=w, up=14.0, down=14.0)
        elif style == "blocks3d":
            if shp and len(shp) == 2:
                h, w = size_of(shp[0]), thick_of(shp[1])
            else:
                h, w = size_of(shp[0] if shp else 1), 8.0
            if t in OPS:
                w = 5.0
            elif t == "flatten":
                w = 6.0
            it.update(geo="slab", w=w, h=h, vw=w + OX, up=h / 2 - OY, down=h / 2)
        elif style == "flat":
            w = max(30.0, tw(it["inner"], 11) + 16)
            it.update(geo="box", w=w, h=30.0, vw=w, up=15.0, down=15.0)
        else:  # nodes
            n = _neuron_count(shp)
            k = n if n <= NEU_MAX else 7
            ch = (k - 1) * NEU_PITCH + 2 * NEU_R
            up = ch / 2 + (2 * ADD_R + 8 if it["id"] in add_to else 0)
            down = ch / 2 + (13 if t == "lstm" else 0)
            it.update(geo="column", w=2 * NEU_R, h=ch, vw=2 * NEU_R, up=up, down=down, n=n, k=k)
        lw = max([tw(s, LAB1 if j == 0 and style != "flat" else LAB2) for j, s in enumerate(it["under"])] + [0]) + 8
        it["slot"] = max(it["vw"], lw)

    # ---- 分组（块 + 后面的 ⊕）并换行
    groups = []
    for k, it in enumerate(items):
        has_add = inline_add and it["id"] in add_to
        gw = it["slot"] + (gap + 2 * ADD_R if has_add else 0)
        groups.append({"k": k, "w": gw, "add": has_add})
    gres = [(pos[f], pos[t]) for f, t in res]
    rows = break_rows([groups[g]["w"] for g in range(len(groups))], gap, max_width, gres)
    row_of = {}
    for r, gs in enumerate(rows):
        for g in gs:
            row_of[g] = r

    # ---- 横向坐标
    adds: Dict[str, Dict[str, Any]] = {}
    row_right = []
    for r, gs in enumerate(rows):
        x = M
        for g in gs:
            it = items[groups[g]["k"]]
            it["row"] = r
            it["sx"] = x
            it["cx"] = x + it["slot"] / 2
            it["x0"] = it["cx"] - it["vw"] / 2
            x += it["slot"]
            it["gx1"] = x
            if groups[g]["add"]:
                x += gap
                adds[it["id"]] = {"id": "add:" + it["id"], "to": it["id"], "cx": x + ADD_R, "r": ADD_R, "row": r}
                x += 2 * ADD_R
                it["gx1"] = x
            x += gap
        row_right.append(x - gap)
    if not inline_add:
        for t in add_to:
            it = items[pos[t]]
            adds[t] = {"id": "add:" + t, "to": t, "cx": it["cx"], "r": ADD_R - 1, "row": it["row"]}

    # ---- 残差弧：每行一段的区间（跨行的拆开）→ 高度层
    def branch_x(it):
        if not inline_add:
            return it["cx"] + (NEU_R + 5 if it["id"] in add_to else 0)
        return it["gx1"] + gap / 2 if it["gx1"] < row_right[it["row"]] - 1 else row_right[it["row"]] + 8
    arcs = []
    for f, t in res:
        fi, ti = items[pos[f]], items[pos[t]]
        bx, ax_ = branch_x(fi), adds[t]["cx"]
        arcs.append({"src": f, "dst": t, "r0": fi["row"], "r1": ti["row"], "bx": bx, "ax": ax_})
    cross = [k for k, c in enumerate(arcs) if c["r1"] > c["r0"]]
    lane_of = {k: j for j, k in enumerate(cross)}
    max_right = max(row_right)
    n_lev = [0] * len(rows)
    for r in range(len(rows)):
        spans, who = [], []
        for k, c in enumerate(arcs):
            if c["r0"] == c["r1"] == r:
                spans.append((c["bx"], c["ax"]))
            elif c["r0"] == r and c["r1"] > r:
                spans.append((c["bx"], 1e9))
            elif c["r1"] == r and c["r0"] < r:
                spans.append((c["ax"], 1e9))
            else:
                continue
            who.append((k, "a" if c["r0"] == r else "b"))
        lv = levels(spans)
        for (k, part), L in zip(who, lv):
            arcs[k]["lev_" + part] = L
        n_lev[r] = (max(lv) + 1) if lv else 0

    # ---- 纵向坐标
    y = M + (TITLE_H if title else 0)
    row_geo = []
    for r, gs in enumerate(rows):
        its = [items[groups[g]["k"]] for g in gs]
        up = max(it["up"] for it in its)
        down = max(it["down"] for it in its)
        arc_h = n_lev[r] * LEV + 10 if n_lev[r] else 0
        axis = y + arc_h + up
        ay = axis + OY / 2 if style == "blocks3d" else axis
        top = axis - up
        bottom = axis + down
        end = bottom + 44
        row_geo.append({"axis": axis, "ay": ay, "top": top, "bottom": bottom, "end": end, "y": y})
        y = end + 12
    content_end = y - 12

    # ---- 块的最终坐标、标签
    blocks = []
    for it in items:
        rg = row_geo[it["row"]]
        axis, ay = rg["axis"], rg["ay"]
        b = {"id": it["id"], "kind": it["kind"], "type": it["type"], "geo": it["geo"], "row": it["row"],
             "fill": it["col"]["fill"], "stroke": it["col"]["stroke"], "top": it["col"]["top"], "side": it["col"]["side"],
             "dashed": it["type"] == "dropout", "accent": it["type"] == "head", "inner": it["inner"],
             "explain": it["explain"], "params": it["params"]}
        if it["geo"] == "slab":
            b.update(x=it["x0"], y=axis - it["h"] / 2, w=it["w"], h=it["h"], ox=OX, oy=OY,
                     out=[it["x0"] + it["w"] + OX / 2, ay], inp=[it["x0"], ay])
        elif it["geo"] in ("box", "stat"):
            b.update(x=it["x0"], y=axis - it["h"] / 2, w=it["w"], h=it["h"], out=[it["x0"] + it["w"], ay], inp=[it["x0"], ay])
        else:
            k, cx = it["k"], it["cx"]
            y0 = axis - (k - 1) * NEU_PITCH / 2
            neurons, dots = [], None
            for j in range(k):
                cy = y0 + j * NEU_PITCH
                if it["n"] > NEU_MAX and j == 3:
                    dots = [cx, cy]
                    continue
                dropped = it["type"] == "dropout" and j in (1, 4) and k > 2
                neurons.append([round(cx, 1), round(cy, 1), 1 if dropped else 0])
            b.update(x=cx - NEU_R, y=axis - it["h"] / 2, w=2 * NEU_R, h=it["h"], neurons=neurons, dots=dots,
                     r=NEU_R, loop=it["type"] == "lstm", out=[cx + NEU_R + 3, ay], inp=[cx - NEU_R - 3, ay])
        ly = rg["bottom"] + 14
        labels = []
        for j, s in enumerate(it["under"]):
            big = j == 0 and style != "flat" and it["type"] != "stat" or (it["type"] == "stat" and j == 0)
            labels.append([s, round(it["cx"], 1), round(ly + 13 * j, 1), LAB1 if big else LAB2, 600 if big else 400,
                           INK if big else BODY])
        b["labels"] = labels
        b["id_pos"] = [round(it["cx"], 1), round(rg["bottom"] + 41, 1)]
        b["hit"] = [round(it["sx"] - 2, 1), round(rg["top"] - 4, 1), round(it["slot"] + 4, 1), round(rg["bottom"] + 34 - rg["top"], 1)]
        b["cx"] = round(it["cx"], 1)
        b["lines"] = [plain(it["name"]), dims_text(it["shape"]) if it["type"] != "stat" else plain(it["under"][1])] + (
            [f"{it['params']:,} params" if en else f"参数 {it['params']:,}"] if it["params"] else [])
        for key in ("x", "y", "w", "h"):
            b[key] = round(b[key], 1)
        blocks.append(b)
    bmap = {b["id"]: b for b in blocks}
    for t, ad in adds.items():
        rg = row_geo[ad["row"]]
        if inline_add:
            ad["cy"] = rg["ay"]
        else:
            ad["cy"] = bmap[t]["y"] - 8 - ad["r"]
        ad["cx"], ad["cy"] = round(ad["cx"], 1), round(ad["cy"], 1)

    # ---- 主线箭头（同一行相邻的块；中间有 ⊕ 时经过 ⊕）、换行连线
    edges: List[Dict[str, Any]] = []

    def seq(p, q, src, dst, kind="seq"):
        edges.append({"kind": kind, "src": src, "dst": dst, "points": [p, q], "d": rounded_path([p, q]), "arrow": True})
    order = [items[groups[g]["k"]]["id"] for gs in rows for g in gs]
    for k, bid in enumerate(order):
        b = bmap[bid]
        out = b["out"]
        if bid in adds and inline_add:
            ad = adds[bid]
            seq(out, [ad["cx"] - ad["r"], ad["cy"]], bid, ad["id"])
            out = [ad["cx"] + ad["r"], ad["cy"]]
            src = ad["id"]
        else:
            src = bid
        if k + 1 >= len(order):
            break
        nb = bmap[order[k + 1]]
        if style == "nodes" and nb["row"] == b["row"]:
            continue   # 神经元画法：层间是连线，不画箭头
        if nb["row"] == b["row"]:
            seq(out, nb["inp"], src, nb["id"])
        else:
            rg = row_geo[b["row"]]
            xr = row_right[b["row"]] + 16
            ym = rg["end"] + 6
            xl = M - 8
            pts = [out, [xr, out[1]], [xr, ym], [xl, ym], [xl, nb["inp"][1]], nb["inp"]]
            edges.append({"kind": "row", "src": src, "dst": nb["id"], "points": pts, "d": rounded_path(pts, 9), "arrow": True})
    if style == "nodes":   # ⊕ 到它所在那一列的顶上
        for t, ad in adds.items():
            b = bmap[t]
            seq([ad["cx"], ad["cy"] + ad["r"]], [ad["cx"], b["y"] - 1], ad["id"], t, "res_tail")

    # ---- 残差弧
    for k, c in enumerate(arcs):
        r0, r1 = c["r0"], c["r1"]
        g0, g1 = row_geo[r0], row_geo[r1]
        ad = adds[c["dst"]]
        end = [ad["cx"], ad["cy"] - ad["r"]]
        if inline_add:
            start = [c["bx"], g0["ay"]]
        else:
            fb = bmap[c["src"]]
            start = [c["bx"], fb["y"] - (2 if c["src"] not in adds else -4)]
        pa = g0["top"] - 9 - c.get("lev_a", 0) * LEV
        if r0 == r1:
            pts = [start, [c["bx"], pa], [c["ax"], pa], end]
        else:
            xl = max_right + 30 + lane_of[k] * 10
            pb = g1["top"] - 9 - c.get("lev_b", 0) * LEV
            pts = [start, [c["bx"], pa], [xl, pa], [xl, pb], [c["ax"], pb], end]
        pts = [[round(x, 1), round(y_, 1)] for x, y_ in pts]
        edges.append({"kind": "res", "src": c["src"], "dst": c["dst"], "points": pts, "d": rounded_path(pts, 12),
                      "arrow": True, "branch": inline_add, "level": c.get("lev_a", 0)})

    # ---- 神经元之间的连线
    links: List[List[float]] = []
    if style == "nodes":
        seqs = [bid for bid in order]
        for k in range(len(seqs) - 1):
            A, B = bmap[seqs[k]], bmap[seqs[k + 1]]
            if A["row"] != B["row"]:
                continue
            ra = A.get("r", NEU_R)
            if B["geo"] == "stat":
                for x, yv, dr in A.get("neurons", []):
                    if not dr:
                        links.append([round(x + ra, 1), yv, B["x"], round(B["y"] + B["h"] / 2, 1)])
                continue
            na, nb_ = A.get("neurons", []), B.get("neurons", [])
            if not na or not nb_:
                continue
            tt = B["type"]
            mode = "full" if tt in ("dense", "head", "lstm") else ("local" if tt == "conv1d" else "one")
            kern = 1
            if tt == "conv1d":
                spec = items[pos[B["id"]]].get("spec") or {}
                kern = max(1, min(2, int(spec.get("kernel", 3)) // 2))
            for i, (xb, yb, db) in enumerate(nb_):
                for j, (xa, ya, da) in enumerate(na):
                    if da or db:
                        continue
                    c = i * (len(na) - 1) / max(1, len(nb_) - 1)
                    if mode == "one" and abs(j - c) > 0.5 + 1e-9:
                        continue
                    if mode == "local" and abs(j - c) > kern + 0.5:
                        continue
                    links.append([round(xa + ra, 1), ya, round(xb - B.get("r", NEU_R), 1), yb])

    # ---- 图例
    present = []
    for it in items:
        if it["type"] not in present:
            present.append(it["type"])
    if adds:
        present.append("add")
    legend = []
    lx, ly, leg_right = M, content_end + 14, 0.0
    right_lim = max(max_right, 360.0)
    for key in LEGEND_ORDER:
        if key not in present:
            continue
        lab = LEGEND_NAMES[key][1 if en else 0]
        wid = 22 + tw(lab, LAB2) + 16
        if lx + wid > right_lim + M and lx > M:
            lx, ly = M, ly + 20
        c = colors_of(key)
        legend.append({"type": key, "label": lab, "x": round(lx, 1), "y": round(ly, 1), **c})
        leg_right = max(leg_right, lx + wid - 16)
        lx += wid
    height = ly + 10 + M

    width = max_right + M + (16 if len(rows) > 1 else 0) + (30 + 10 * len(cross) if cross else 0)
    width = max(width, leg_right + M)
    if title:
        width = max(width, tw(title, 15) + 2 * M)
    ae = a.get("task") == "autoencoder"
    T_, p = (info.get("input_shape") or [0, 0])[:2] if info.get("input_shape") else (0, 0)
    n_layers = len(info["layers"])
    if en:
        caption = (f"{'Autoencoder' if ae else 'One-step predictor'} with input window $w={T_}$ and $p={p}$ variables "
                   f"(input {T_}×{p}); {n_layers} layers plus an automatic output layer; {info['total_params']:,} parameters. "
                   + ("The monitoring statistic $T_t$ is the scaled reconstruction error." if ae else
                      "The monitoring statistic $T_t$ is the scaled one-step prediction residual."))
    else:
        caption = (f"{'自编码器' if ae else '一步预测网络'}：输入窗口 $w={T_}$、变量 $p={p}$（输入 {T_}×{p}），"
                   f"{n_layers} 层加自动输出层，参数 {info['total_params']:,} 个；监控统计量 $T_t$ 为标准化后的"
                   + ("重构误差。" if ae else "一步预测残差。"))
    return {"style": style, "styles": list(STYLES), "theme": tid, "title": title or "", "caption": caption,
            "width": round(width, 1), "height": round(height, 1), "font": FONT, "rows": len(rows),
            "blocks": blocks, "adds": list(adds.values()), "edges": edges, "links": links, "legend": legend,
            "colors": {"ink": INK, "body": BODY, "muted": MUTED, "edge": EDGE, "accent": RES, "link": LINK}}
