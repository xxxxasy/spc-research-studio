"""神经网络结构图的导出：论文风格的结构图（排版在 nnarch_draw.py，网页上的编辑器、SVG / PNG / PDF 用同一份坐标）、
draw.io（可继续编辑；颜色、形状与屏幕一致）、PowerPoint（原生形状）、PyTorch 代码、numpy（本项目引擎）代码。

三种画法在 draw.io 里的对应：立体块 → draw.io 自带的立方体形状（shape=cube，水平翻转成向右上方的厚度；厚度方向的
斜度与屏幕上略有不同）；神经元 → 圆（ellipse）加无箭头的细连线；扁平块 → 圆角矩形。⊕ 用 orEllipse（圆里一个加号）。
PowerPoint 里立体块用预设的立方体（cube），其余同上。数学（$T_t$ 等）在 draw.io 里写成 HTML 的斜体和下标，
在 PowerPoint 里写成 Unicode 下标字符。
"""
from __future__ import annotations

import datetime as _dt
import io
import json
import zipfile
from typing import Any, Dict, List, Optional, Tuple
from xml.sax.saxutils import escape

from . import nnarch_draw as D

ACT_NAME = {"relu": "ReLU", "tanh": "tanh", "sigmoid": "sigmoid", "gelu": "GELU"}
STYLES = D.STYLES


def _shape(s) -> str:
    return "(" + ", ".join(str(v) for v in s) + ")" if s else "?"


def block_title(spec: Dict[str, Any], lang: str = "zh") -> str:
    en = lang == "en"
    t = spec["type"]
    if t == "dense":
        return f"{'Dense' if en else '全连接'} {spec['units']}"
    if t == "activation":
        return ACT_NAME[spec["fn"]]
    if t == "dropout":
        return f"Dropout {spec['rate']:g}"
    if t == "batchnorm":
        return "BatchNorm" if en else "批归一化"
    if t == "conv1d":
        return f"{'Conv1D' if en else '卷积'} {spec['filters']}@k{spec['kernel']}" + (" valid" if spec["padding"] == "valid" else "")
    if t == "lstm":
        return f"LSTM {spec['units']}" + ((" (seq)" if en else " 序列") if spec["return_sequences"] else "")
    return "Flatten" if en else "摊平"


def layout(info: Dict[str, Any], lang: str = "zh", theme: Any = None, title: Optional[str] = None,
           style: Optional[str] = None) -> Dict[str, Any]:
    """结构图排版（见 nnarch_draw.layout）。style：blocks3d（默认）/ nodes / flat。"""
    return D.layout(info, lang, theme, title, style)


# ====================================================================== draw.io
def _attr(s: str) -> str:
    return escape(s, {'"': "&quot;", "\n": "&#10;"})


def to_drawio(lay: Dict[str, Any]) -> str:
    col = lay["colors"]
    style = lay.get("style", D.DEFAULT_STYLE)
    cells = ['<mxCell id="0"/>', '<mxCell id="1" parent="0"/>']
    n = [0]

    def nid(prefix="c"):
        n[0] += 1
        return f"{prefix}{n[0]}"

    def vertex(cid, value, st, x, y, w, h):
        cells.append(f'<mxCell id="{cid}" value="{_attr(value)}" style="{st}" vertex="1" parent="1">'
                     f'<mxGeometry x="{x:.1f}" y="{y:.1f}" width="{max(w, 1):.1f}" height="{max(h, 1):.1f}" as="geometry"/></mxCell>')

    def edge(pts, color, width, arrow=True, dashed=False):
        (x1, y1), (x2, y2) = pts[0], pts[-1]
        way = "".join(f'<mxPoint x="{x:.1f}" y="{y:.1f}"/>' for x, y in pts[1:-1])
        st = (f"edgeStyle=none;rounded=1;html=1;strokeColor={color};strokeWidth={width};"
              + ("endArrow=block;endFill=1;endSize=5;" if arrow else "endArrow=none;") + "startArrow=none;"
              + ("dashed=1;" if dashed else ""))
        cells.append(f'<mxCell id="{nid("e")}" value="" style="{st}" edge="1" parent="1"><mxGeometry relative="1" as="geometry">'
                     f'<mxPoint x="{x1:.1f}" y="{y1:.1f}" as="sourcePoint"/><mxPoint x="{x2:.1f}" y="{y2:.1f}" as="targetPoint"/>'
                     + (f'<Array as="points">{way}</Array>' if way else "") + "</mxGeometry></mxCell>")

    def text_cell(s, x, y, size, weight, color, anchor="middle"):
        w = D.tw(s, size) + 10
        x0 = x - w / 2 if anchor == "middle" else x
        st = (f"text;html=1;align={'center' if anchor == 'middle' else 'left'};verticalAlign=middle;whiteSpace=nowrap;"
              f"fontFamily=Helvetica;fontSize={size:g};fontColor={color};" + ("fontStyle=1;" if weight >= 600 else ""))
        vertex(nid("t"), D.math_html(s), st, x0, y - size - 1, w, size + 6)

    def cube(cid, x, y, w, h, ox, oy, b, dashed=False):
        s_ = max(4.0, (abs(ox) + abs(oy)) / 2)
        st = (f"shape=cube;whiteSpace=wrap;html=1;flipH=1;size={s_:.0f};darkOpacity=0.05;darkOpacity2=0.12;"
              f"fillColor={b['fill']};strokeColor={b['stroke']};strokeWidth=0.8;" + ("dashed=1;dashPattern=3 2;" if dashed else ""))
        vertex(cid, "", st, x, y + oy, w + ox, h - oy)

    if lay.get("title"):
        text_cell(lay["title"], D.M, D.M + 18, 15, 700, col["ink"], "start")
    for lk in lay.get("links", []):
        edge([lk[:2], lk[2:]], col["link"], 0.5, arrow=False)
    for e in lay["edges"]:
        color = col["accent"] if e["kind"] in ("res", "res_tail") else col["edge"]
        edge(e["points"], color, 1.2)
        if e.get("branch"):
            x, y = e["points"][0]
            vertex(nid("d"), "", f"ellipse;fillColor={col['edge']};strokeColor=none;", x - 2.3, y - 2.3, 4.6, 4.6)
    for b in lay["blocks"]:
        cid = f"b_{b['id']}"
        if b["geo"] == "slab":
            cube(cid, b["x"], b["y"], b["w"], b["h"], b["ox"], b["oy"], b, b["dashed"])
        elif b["geo"] in ("box", "stat"):
            fill = "#FFFFFF" if b["geo"] == "stat" else b["fill"]
            st = (f"rounded=1;arcSize={20 if b['geo'] == 'stat' else 14};whiteSpace=wrap;html=1;fillColor={fill};strokeColor={b['stroke']};"
                  f"strokeWidth=0.9;fontFamily=Helvetica;fontSize={13 if b['geo'] == 'stat' else 11};fontColor={col['ink']};"
                  + ("dashed=1;dashPattern=3 2;" if b["dashed"] else ""))
            vertex(cid, D.math_html(b.get("inner", "")), st, b["x"], b["y"], b["w"], b["h"])
        else:
            r = b.get("r", D.NEU_R)
            for k, (x, y, dropped) in enumerate(b.get("neurons", [])):
                st = (f"ellipse;html=1;fillColor={'#FFFFFF' if dropped else b['fill']};strokeColor={b['stroke']};strokeWidth=0.8;"
                      + ("dashed=1;dashPattern=2 2;" if dropped else ""))
                vertex(f"{cid}_{k}", "×" if dropped else "", st + f"fontSize=8;fontColor={b['stroke']};", x - r, y - r, 2 * r, 2 * r)
            if b.get("dots"):
                for dy in (-4.5, 0, 4.5):
                    vertex(nid("d"), "", f"ellipse;fillColor={col['muted']};strokeColor=none;",
                           b["dots"][0] - 1.25, b["dots"][1] + dy - 1.25, 2.5, 2.5)
        for s_, x, y, size, weight, color in b.get("labels", []):
            text_cell(s_, x, y, size, weight, color)
    for a in lay.get("adds", []):
        vertex(f"add_{a['to']}", "", f"shape=orEllipse;perimeter=ellipsePerimeter;html=1;fillColor=#FFFFFF;strokeColor={col['accent']};strokeWidth=1.1;",
               a["cx"] - a["r"], a["cy"] - a["r"], 2 * a["r"], 2 * a["r"])
    for it in lay.get("legend", []):
        x, y = it["x"], it["y"] - 4
        if it["type"] == "add":
            vertex(nid("l"), "", f"shape=orEllipse;perimeter=ellipsePerimeter;fillColor=#FFFFFF;strokeColor={it['stroke']};", x, y - 5.5, 11, 11)
        elif it["type"] == "stat":
            vertex(nid("l"), "", f"rounded=1;fillColor=#FFFFFF;strokeColor={it['stroke']};", x, y - 5, 13, 10)
        elif style == "blocks3d":
            cube(nid("l"), x + 1, y - 6, 6, 11, 5, -3.5, it, it["type"] == "dropout")
        elif style == "nodes":
            vertex(nid("l"), "", f"ellipse;fillColor={it['fill']};strokeColor={it['stroke']};", x + 1, y - 5, 10, 10)
        else:
            vertex(nid("l"), "", f"rounded=1;fillColor={it['fill']};strokeColor={it['stroke']};", x, y - 5, 14, 10)
        text_cell(it["label"], it["x"] + 20, it["y"], 10, 400, col["body"], "start")
    w, h = int(lay["width"]) + 1, int(lay["height"]) + 1
    now = _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            f'<mxfile host="SPC-Research-Studio" modified="{now}" type="device">'
            f'<diagram id="nnarch" name="{_attr(lay.get("title") or "network")}">'
            f'<mxGraphModel dx="{w}" dy="{h}" grid="1" gridSize="10" guides="1" tooltips="1" connect="1" arrows="1" fold="1" '
            f'page="1" pageScale="1" pageWidth="{max(w, 827)}" pageHeight="{max(h, 583)}" math="0" shadow="0">'
            f'<root>{"".join(cells)}</root></mxGraphModel></diagram></mxfile>\n')


# ====================================================================== PowerPoint
def _polyline(sid: int, name: str, pts: List[Tuple[int, int]], color: str, line_w: int, arrow: bool = True,
              dash: bool = False) -> str:
    """一条折线（自定义几何）；pts 可以是多段：[[(x, y), ...], ...] 时每段单独起笔（神经元连线合成一个形状）。"""
    segs = pts if pts and isinstance(pts[0], list) else [pts]
    xs = [p[0] for sg in segs for p in sg]
    ys = [p[1] for sg in segs for p in sg]
    x0, y0 = min(xs), min(ys)
    w, h = max(max(xs) - x0, 1), max(max(ys) - y0, 1)
    path = "".join(f'<a:moveTo><a:pt x="{sg[0][0] - x0}" y="{sg[0][1] - y0}"/></a:moveTo>' + "".join(
        f'<a:lnTo><a:pt x="{x - x0}" y="{y - y0}"/></a:lnTo>' for x, y in sg[1:]) for sg in segs)
    return (f'<p:sp><p:nvSpPr><p:cNvPr id="{sid}" name="{escape(name)}"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr>'
            f'<p:spPr><a:xfrm><a:off x="{x0}" y="{y0}"/><a:ext cx="{w}" cy="{h}"/></a:xfrm>'
            f'<a:custGeom><a:avLst/><a:gdLst/><a:ahLst/><a:cxnLst/><a:rect l="0" t="0" r="r" b="b"/>'
            f'<a:pathLst><a:path w="{w}" h="{h}" fill="none">{path}</a:path></a:pathLst></a:custGeom><a:noFill/>'
            f'<a:ln w="{line_w}"><a:solidFill><a:srgbClr val="{color}"/></a:solidFill>'
            + ('<a:prstDash val="dash"/>' if dash else "") + '<a:round/>'
            + ('<a:tailEnd type="triangle" w="sm" len="sm"/>' if arrow else "") + '</a:ln></p:spPr>'
            '<p:txBody><a:bodyPr/><a:lstStyle/><a:p><a:endParaRPr lang="zh-CN"/></a:p></p:txBody></p:sp>')


def slide_xml(lay: Dict[str, Any]) -> str:
    from . import roadmap as R
    hx = R._hex
    col = lay["colors"]
    style = lay.get("style", D.DEFAULT_STYLE)
    margin = 380000
    title_h = 520000 if lay.get("title") else 0
    avail_w, avail_h = R.SLIDE_W - 2 * margin, R.SLIDE_H - 2 * margin - title_h
    s = min(avail_w / lay["width"], avail_h / lay["height"], R.EMU_PER_PX * 1.6)
    offx = margin + (avail_w - lay["width"] * s) / 2
    offy = margin + title_h + (avail_h - lay["height"] * s) / 2
    X = lambda v: int(round(offx + v * s))  # noqa: E731
    Y = lambda v: int(round(offy + v * s))  # noqa: E731
    L = lambda v: max(1, int(round(v * s)))  # noqa: E731
    pt = lambda px: max(500, min(2400, int(round(px * s / 12700 * 100))))  # noqa: E731
    lw = lambda px: max(3175, min(28575, int(px * s)))  # noqa: E731
    empty = '<a:p><a:endParaRPr lang="zh-CN"/></a:p>'
    shapes: List[str] = []
    sid = [2]

    def nxt():
        sid[0] += 1
        return sid[0] - 1

    def label(s_, x, y, size, weight, color, anchor="middle"):
        txt = D.unicode_text(s_)
        w = D.tw(s_, size) + 12
        x0 = x - w / 2 if anchor == "middle" else x
        run = R._paras(txt, pt(size), pt(size), "ctr" if anchor == "middle" else "l", first_bold=weight >= 600, ink=hx(color))
        shapes.append(R._sp(nxt(), f"文字 {txt[:20]}", X(x0), Y(y - size - 1), L(w), L(size + 6), "rect", None, None, run,
                            txbox=True, ins=0))

    def cube(x, y, w, h, ox, oy, b, name, dashed=False):
        W, H = w + ox, h - oy
        adj = int(100000 * ((abs(ox) + abs(oy)) / 2) / max(min(W, H), 1))
        shapes.append(R._sp(nxt(), name, X(x), Y(y + oy), L(W), L(H), "cube", hx(b["fill"]), hx(b["stroke"]), empty,
                            line_w=lw(0.8), dash=dashed, ins=0, adj=min(adj, 100000)))

    if lay.get("title"):
        shapes.append(R._sp(nxt(), "标题", margin, margin - 40000, avail_w, 520000, "rect", None, None,
                            R._paras(lay["title"], 2000, 2000, "l", ink=hx(col["ink"])), txbox=True, ins=0))
    if lay.get("links"):
        segs = [[(X(a), Y(b)), (X(c), Y(d))] for a, b, c, d in lay["links"]]
        shapes.append(_polyline(nxt(), "神经元连线", segs, hx(col["link"]), lw(0.5), arrow=False))
    for e in lay["edges"]:
        color = col["accent"] if e["kind"] in ("res", "res_tail") else col["edge"]
        shapes.append(_polyline(nxt(), f"{'残差' if e['kind'] == 'res' else '箭头'} {e['src']}→{e['dst']}",
                                [(X(x), Y(y)) for x, y in e["points"]], hx(color), lw(1.2)))
        if e.get("branch"):
            x, y = e["points"][0]
            shapes.append(R._sp(nxt(), "分支点", X(x - 2.3), Y(y - 2.3), L(4.6), L(4.6), "ellipse", hx(col["edge"]), None, empty, ins=0))
    for b in lay["blocks"]:
        name = f"层 {b['id']}"
        if b["geo"] == "slab":
            cube(b["x"], b["y"], b["w"], b["h"], b["ox"], b["oy"], b, name, b["dashed"])
        elif b["geo"] in ("box", "stat"):
            fill = "FFFFFF" if b["geo"] == "stat" else hx(b["fill"])
            body = R._paras(D.unicode_text(b.get("inner", "")), pt(13 if b["geo"] == "stat" else 11), pt(11), first_bold=False,
                            ink=hx(col["ink"]))
            shapes.append(R._sp(nxt(), name, X(b["x"]), Y(b["y"]), L(b["w"]), L(b["h"]), "roundRect", fill, hx(b["stroke"]), body,
                                line_w=lw(0.9), dash=b["dashed"], ins=0, adj=18000))
        else:
            r = b.get("r", D.NEU_R)
            for x, y, dropped in b.get("neurons", []):
                shapes.append(R._sp(nxt(), name, X(x - r), Y(y - r), L(2 * r), L(2 * r), "ellipse",
                                    "FFFFFF" if dropped else hx(b["fill"]), hx(b["stroke"]), empty, line_w=lw(0.8), dash=bool(dropped), ins=0))
            if b.get("dots"):
                for dy in (-4.5, 0, 4.5):
                    shapes.append(R._sp(nxt(), "省略", X(b["dots"][0] - 1.25), Y(b["dots"][1] + dy - 1.25), L(2.5), L(2.5), "ellipse",
                                        hx(col["muted"]), None, empty, ins=0))
        for s_, x, y, size, weight, color in b.get("labels", []):
            label(s_, x, y, size, weight, color)
    for a in lay.get("adds", []):
        shapes.append(R._sp(nxt(), f"残差相加 {a['to']}", X(a["cx"] - a["r"]), Y(a["cy"] - a["r"]), L(2 * a["r"]), L(2 * a["r"]),
                            "flowChartOr", "FFFFFF", hx(col["accent"]), empty, line_w=lw(1.1), ins=0))
    for it in lay.get("legend", []):
        x, y = it["x"], it["y"] - 4
        if it["type"] == "add":
            shapes.append(R._sp(nxt(), "图例", X(x), Y(y - 5.5), L(11), L(11), "flowChartOr", "FFFFFF", hx(it["stroke"]), empty, ins=0))
        elif it["type"] == "stat":
            shapes.append(R._sp(nxt(), "图例", X(x), Y(y - 5), L(13), L(10), "roundRect", "FFFFFF", hx(it["stroke"]), empty, ins=0))
        elif style == "blocks3d":
            cube(x + 1, y - 6, 6, 11, 5, -3.5, it, "图例", it["type"] == "dropout")
        else:
            shapes.append(R._sp(nxt(), "图例", X(x + (1 if style == "nodes" else 0)), Y(y - 5), L(10 if style == "nodes" else 14), L(10),
                                "ellipse" if style == "nodes" else "roundRect", hx(it["fill"]), hx(it["stroke"]), empty, ins=0))
        label(it["label"], it["x"] + 20, it["y"], 10, 400, col["body"], "start")
    return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<p:sld xmlns:a="{R.NS_A}" xmlns:r="{R.NS_R}" xmlns:p="{R.NS_P}">'
            '<p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
            '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
            + "".join(shapes) +
            '</p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sld>')


def to_pptx(lay: Dict[str, Any]) -> bytes:
    from . import roadmap as R
    parts = R.pptx_parts({"title": (lay.get("title") or "Network")[:80], "theme": lay["theme"], "nodes": [], "lanes": [], "edges": []})
    parts["ppt/slides/slide1.xml"] = slide_xml(lay)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name in ["[Content_Types].xml"] + [k for k in parts if k != "[Content_Types].xml"]:
            z.writestr(name, parts[name].encode("utf-8"))
    return buf.getvalue()


# ====================================================================== 代码
TORCH_ACT = {"relu": "torch.relu(h)", "tanh": "torch.tanh(h)", "sigmoid": "torch.sigmoid(h)",
             "gelu": 'F.gelu(h, approximate="tanh")'}


def pytorch_code(info: Dict[str, Any], train: Optional[Dict[str, Any]] = None) -> str:
    """生成等价的 PyTorch 模型（nn.Module）、监控统计量和训练函数。只写结构，不含训练好的权重。"""
    a, p = info["arch"], info["p"]
    T = a["window"]
    tr = dict(train or {})
    sources = {r["from"] for r in a["residuals"]}
    into: Dict[str, List[str]] = {}
    for r in a["residuals"]:
        into.setdefault(r["to"], []).append(r["from"])
    init, fwd = [], ["        o_input = x", "        h = x"]
    for r in info["layers"]:
        L, t, nm = r["spec"], r["type"], "l_" + r["id"]
        C = r["in_shape"][-1]
        seq = len(r["in_shape"]) == 2
        if t == "dense":
            init.append(f"        self.{nm} = nn.Linear({C}, {L['units']})")
            fwd.append(f"        h = self.{nm}(h)")
        elif t == "activation":
            fwd.append(f"        h = {TORCH_ACT[L['fn']]}")
        elif t == "dropout":
            init.append(f"        self.{nm} = nn.Dropout({L['rate']:g})")
            fwd.append(f"        h = self.{nm}(h)")
        elif t == "batchnorm":
            init.append(f"        self.{nm} = nn.BatchNorm1d({C}, eps=1e-5, momentum=0.1)")
            fwd.append(f"        h = self.{nm}(h.transpose(1, 2)).transpose(1, 2)" if seq else f"        h = self.{nm}(h)")
        elif t == "conv1d":
            pad = '"same"' if L["padding"] == "same" else "0"
            init.append(f"        self.{nm} = nn.Conv1d({C}, {L['filters']}, kernel_size={L['kernel']}, padding={pad})")
            fwd.append(f"        h = self.{nm}(h.transpose(1, 2)).transpose(1, 2)   # Conv1d 要 (batch, 通道, 时刻)")
        elif t == "lstm":
            init.append(f"        self.{nm} = nn.LSTM({C}, {L['units']}, batch_first=True)")
            fwd.append(f"        h, _ = self.{nm}(h)" + ("" if L["return_sequences"] else "\n        h = h[:, -1]   # 只取最后时刻的隐状态"))
        else:
            fwd.append("        h = h.flatten(1)")
        for src in into.get(r["id"], []):
            fwd.append(f"        h = h + o_{src}   # 残差连接 {src} → {r['id']}")
        if r["id"] in sources:
            fwd.append(f"        o_{r['id']} = h")
    hd = info["head"]
    in_dim = 1
    for v in hd["in_shape"]:
        in_dim *= v
    if a["task"] == "autoencoder" and not hd["reshape"]:
        init.append(f"        self.head = nn.Linear({hd['in_shape'][-1]}, {p})   # 输出层（逐时刻）")
        fwd.append("        return self.head(h)")
    elif a["task"] == "autoencoder":
        init.append(f"        self.head = nn.Linear({in_dim}, {T * p})   # 输出层")
        fwd.append(f"        return self.head(h.flatten(1) if h.dim() > 2 else h).view(-1, WINDOW, P)")
    else:
        init.append(f"        self.head = nn.Linear({in_dim}, {p})   # 输出层：预测当前时刻")
        fwd.append("        return self.head(h.flatten(1) if h.dim() > 2 else h)")
    task_zh = "自编码器（重构最近 WINDOW 个时刻）" if a["task"] == "autoencoder" else "一步预测（用前 WINDOW 个时刻预测当前时刻）"
    ep, lr, bs = int(tr.get("epochs", 60)), float(tr.get("lr", 0.003)), int(tr.get("batch", 64))
    wd, pat = float(tr.get("weight_decay", 1e-4)), int(tr.get("patience", 10))
    arch_json = json.dumps(a, ensure_ascii=False)
    lines = [
        '"""SPC 监控用神经网络（PyTorch 版），由 SPC 科研控制台的“神经网络结构”编辑器生成。',
        "",
        f"任务：{task_zh}。输入 x 的形状 (batch, WINDOW, P)，已用第一阶段的均值、标准差标准化。",
        f"参数个数：{info['total_params']}（与控制台里的 numpy 实现相同）。",
        "监控统计量：每个输出元素的平方误差除以第一阶段的平均平方误差 v，再对元素取平均（在控时约为 1）；",
        "控制限 h 按目标 ARL0 校准（控制台里可直接完成，或用这里的 statistic() 在模拟的在控序列上二分）。",
        "注意：torch 的 Adam(weight_decay) 对全部参数加 L2，控制台的实现只对权重矩阵加，结果会略有不同。",
        f"结构 JSON：{arch_json}",
        '"""',
        "import torch",
        "import torch.nn as nn",
        "import torch.nn.functional as F",
        "",
        f"WINDOW, P = {T}, {p}",
        f'TASK = "{a["task"]}"',
        "",
        "",
        "class SPCNet(nn.Module):",
        "    def __init__(self):",
        "        super().__init__()",
        *(init or ["        pass"]),
        "",
        "    def forward(self, x):",
        *fwd,
        "",
        "",
        "def make_xy(z):",
        '    """z: (m, P) 标准化的第一阶段序列 → (输入, 目标)。"""',
        "    m = z.shape[0]",
        '    if TASK == "autoencoder":',
        "        x = torch.stack([z[t:t + WINDOW] for t in range(m - WINDOW + 1)])",
        "        return x, x",
        "    x = torch.stack([z[t:t + WINDOW] for t in range(m - WINDOW)])",
        "    return x, z[WINDOW:]",
        "",
        "",
        "def statistic(model, x, y, v):",
        '    """监控统计量：mean(r² / v)；v 为第一阶段（训练集）上每个输出元素的平均平方误差。"""',
        "    model.eval()",
        "    with torch.no_grad():",
        "        r = model(x) - y",
        "    return (r * r / v).flatten(1).mean(dim=1)",
        "",
        "",
        f"def train(model, x, y, epochs={ep}, lr={lr:g}, batch={bs}, weight_decay={wd:g}, patience={pat}, seed=1):",
        '    """小批量 Adam，随机留 20% 验证，验证损失 patience 轮不降就停，取验证最好时的参数。"""',
        "    torch.manual_seed(seed)",
        "    n = x.shape[0]",
        "    perm = torch.randperm(n)",
        "    nv = int(round(0.2 * n)) if n >= 50 else 0",
        "    va, tr = perm[:nv], perm[nv:]",
        "    opt = torch.optim.Adam(model.parameters(), lr=lr, weight_decay=weight_decay)",
        "    best, best_state, wait = float('inf'), None, 0",
        "    for ep in range(epochs):",
        "        model.train()",
        "        order = tr[torch.randperm(tr.numel())]",
        "        for s in range(0, order.numel(), batch):",
        "            idx = order[s:s + batch]",
        "            opt.zero_grad()",
        "            loss = F.mse_loss(model(x[idx]), y[idx])",
        "            loss.backward()",
        "            opt.step()",
        "        if nv:",
        "            model.eval()",
        "            with torch.no_grad():",
        "                v = F.mse_loss(model(x[va]), y[va]).item()",
        "            if v < best - 1e-9:",
        "                best, best_state, wait = v, {k: t.clone() for k, t in model.state_dict().items()}, 0",
        "            else:",
        "                wait += 1",
        "                if wait >= patience:",
        "                    break",
        "    if best_state is not None:",
        "        model.load_state_dict(best_state)",
        "    model.eval()",
        "    with torch.no_grad():",
        "        r = model(x) - y",
        "    return (r * r).mean(dim=0).clamp_min(1e-8)   # v：每个输出元素的在控平均平方误差",
        "",
        "",
        'if __name__ == "__main__":',
        "    torch.manual_seed(0)",
        "    z = torch.randn(600, P)",
        "    x, y = make_xy(z)",
        "    model = SPCNet()",
        "    v = train(model, x, y)",
        "    print(model)",
        "    print('参数个数', sum(t.numel() for t in model.parameters()))",
        "    print('在控统计量均值（约为 1）', statistic(model, x, y, v).mean().item())",
        "",
    ]
    return "\n".join(lines)


def numpy_code(info: Dict[str, Any], train: Optional[Dict[str, Any]] = None, h: Optional[float] = None) -> str:
    """用本项目纯 numpy 引擎重新训练、监控的脚本（同一随机种子结果与控制台完全一致）。"""
    a = info["arch"]
    tr = {k: v for k, v in (train or {}).items() if k in ("epochs", "lr", "batch", "patience", "weight_decay", "n_train", "smooth", "seed")}
    arch_json = json.dumps(a, ensure_ascii=False, indent=1)
    h_line = f"H = {float(h):.6g}   # 控制台里按目标 ARL0 校准得到的控制限" if h else "H = None   # 先在控制台里校准，或用 calibrate() 校准"
    return "\n".join([
        '"""SPC 监控用神经网络（纯 numpy，本项目引擎），由 SPC 科研控制台的“神经网络结构”编辑器生成。',
        "",
        "在 spc-lab 目录下运行：python 本文件.py。同一随机种子得到完全相同的网络和统计量。",
        "fit() 用第一阶段在控数据训练（自动标准化），monitor() 在第二阶段数据上计算统计量并报警。",
        '"""',
        "import json",
        "",
        "import numpy as np",
        "",
        "from spc_lab.charts import get_chart",
        "from spc_lab.engine.calibrate import calibrate",
        "from spc_lab.engine.charts import ChartSpec",
        "from spc_lab.engine.process import ProcessSpec",
        "",
        f"ARCH = json.loads(r'''{arch_json}''')",
        f"TRAIN = {json.dumps(tr, ensure_ascii=False)}",
        h_line,
        "",
        "",
        "def make_chart():",
        '    return get_chart("nn_custom", arch=json.dumps(ARCH), **TRAIN)',
        "",
        "",
        "def calibrate_on_simulated(target_arl0=370.0, dim=1, seed=1, n_runs=1000):",
        '    """在模拟的在控过程（独立标准正态）上训练并校准控制限，与控制台“模拟”数据源相同。"""',
        '    spec = ChartSpec(type="library", method="nn_custom", params=dict(TRAIN, arch=json.dumps(ARCH)))',
        "    proc = ProcessSpec(dim=dim) if dim > 1 else ProcessSpec()",
        "    return calibrate(proc, spec, target_arl0, tolerance=max(1.0, 0.02 * target_arl0), seed=seed,",
        "                     n_runs=n_runs, max_runs=2 * n_runs)",
        "",
        "",
        'if __name__ == "__main__":',
        "    rng = np.random.default_rng(1)",
        f"    p = {info['p']}",
        "    phase1 = rng.standard_normal((600, p))",
        "    phase2 = rng.standard_normal((200, p))",
        "    phase2[100:] += 2.0                 # 第 101 个点起均值偏移 2σ",
        "    chart = make_chart().fit(phase1)",
        "    h = H if H else calibrate_on_simulated(dim=p)['h']",
        "    res = chart.monitor(phase2, h)",
        "    print('控制限 h =', round(h, 4), '；首次报警：', res['first_alarm'])",
        "",
    ])
