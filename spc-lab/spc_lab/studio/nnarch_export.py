"""神经网络结构图的排版与导出：论文风格的“从左到右的层块图”（与网页上的编辑器同一套坐标）、
draw.io（可继续编辑）、PowerPoint（原生形状和连接线）、PyTorch 代码、numpy（本项目引擎）代码。

配色取自 diagstyle（和技术路线图同一套主题）；PPT 的文件骨架复用 roadmap.pptx_parts。
"""
from __future__ import annotations

import datetime as _dt
import io
import json
import zipfile
from typing import Any, Dict, List, Optional, Tuple
from xml.sax.saxutils import escape

from . import diagstyle as DS
from . import nnarch

BW, BH, GAP, M = 112.0, 84.0, 34.0, 24.0
TITLE_H, LEVEL_H, ARC_PAD = 30.0, 16.0, 14.0
COLOR_OF = {"input": "gray", "dense": "blue", "activation": "green", "dropout": "white", "batchnorm": "purple",
            "conv1d": "orange", "lstm": "red", "flatten": "white", "head": "accent", "stat": "teal"}
ACT_NAME = {"relu": "ReLU", "tanh": "tanh", "sigmoid": "sigmoid", "gelu": "GELU"}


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


def _levels(spans: List[Tuple[int, int]]) -> List[int]:
    """残差弧的高度层：区间重叠的弧放到不同层（贪心，短的在下）。"""
    order = sorted(range(len(spans)), key=lambda k: (spans[k][1] - spans[k][0], spans[k][0]))
    used: List[List[Tuple[int, int]]] = []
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


def layout(info: Dict[str, Any], lang: str = "zh", theme: Any = None, title: Optional[str] = None) -> Dict[str, Any]:
    """排版：输入块、各层、自动输出层、统计量块从左到右一行；残差连接画成上方的弧线。坐标单位 px。"""
    en = lang == "en"
    tid = DS.theme_id(theme)
    th = DS.theme(tid)
    a = info["arch"]
    blocks: List[Dict[str, Any]] = []

    def add(bid, kind, typ, title_, shape, params, explain):
        fill, stroke = DS.node_colors(tid, COLOR_OF[typ])
        lines = [title_, _shape(shape) if shape is not None else ""]
        if params:
            lines.append((f"{params:,} params" if en else f"参数 {params:,}"))
        blocks.append({"id": bid, "kind": kind, "type": typ, "lines": [x for x in lines if x], "fill": fill, "stroke": stroke,
                       "accent": typ == "head", "dashed": typ == "dropout", "explain": explain})
    add("input", "input", "input", "Input" if en else "输入", info["input_shape"], 0, info.get("input_explain", ""))
    for r in info["layers"]:
        add(r["id"], "layer", r["type"], block_title(r["spec"], lang), r["out_shape"], r["params"], r["explain"])
    if info.get("head"):
        hd = info["head"]
        add("head", "head", "head", "Output (auto)" if en else "输出层（自动）", hd["out_shape"], hd["params"], hd["explain"])
    ae = a["task"] == "autoencoder"
    stat_txt = ("Reconstruction error" if en else "重构误差") if ae else ("Prediction residual" if en else "预测残差")
    fill, stroke = DS.node_colors(tid, COLOR_OF["stat"])
    blocks.append({"id": "stat", "kind": "stat", "type": "stat", "lines": ["Statistic" if en else "监控统计量", stat_txt, "> h ⇒ alarm" if en else "> h 报警"],
                   "fill": fill, "stroke": stroke, "accent": False, "dashed": False,
                   "explain": ("mean of r²/v over the outputs; ≈ 1 in control; alarm when above the calibrated limit h"
                               if en else "各输出的 r²/v 的平均；在控时约为 1；超过校准的控制限 h 就报警")})
    pos = {b["id"]: k for k, b in enumerate(blocks)}
    spans = [(pos[r["from"]], pos[r["to"]]) for r in a["residuals"] if r["from"] in pos and r["to"] in pos]
    lev = _levels(spans)
    n_lev = (max(lev) + 1) if lev else 0
    ttl = title if title is not None else (
        (f"{'Autoencoder' if ae else 'One-step predictor'}: input {_shape(info['input_shape'])}, {info['total_params']:,} parameters")
        if en else f"{'自编码器' if ae else '一步预测网络'}：输入 {_shape(info['input_shape'])}，参数 {info['total_params']:,} 个")
    top = M + (TITLE_H if ttl else 0) + (n_lev * LEVEL_H + ARC_PAD if n_lev else 0)
    for k, b in enumerate(blocks):
        b.update({"x": M + k * (BW + GAP), "y": top, "w": BW, "h": BH})
    edges = []
    for k in range(len(blocks) - 1):
        a_, b_ = blocks[k], blocks[k + 1]
        edges.append({"src": a_["id"], "dst": b_["id"], "kind": "seq",
                      "points": [[a_["x"] + BW, top + BH / 2], [b_["x"], top + BH / 2]]})
    for (i, j), L in zip(spans, lev):
        ya = top - ARC_PAD + 4 - L * LEVEL_H
        xa = blocks[i]["x"] + BW / 2 + 10
        xb = blocks[j]["x"] + BW / 2 - 10
        edges.append({"src": blocks[i]["id"], "dst": blocks[j]["id"], "kind": "res", "level": L,
                      "points": [[xa, top], [xa, ya], [xb, ya], [xb, top]]})
    width = 2 * M + len(blocks) * BW + (len(blocks) - 1) * GAP
    width = max(width, DS.text_width(ttl, DS.METRICS["title_px"]) + 2 * M)
    return {"title": ttl, "theme": tid, "width": round(width, 1), "height": round(top + BH + M, 1), "blocks": blocks,
            "edges": edges, "font": "Helvetica, Arial, 'PingFang SC', 'Microsoft YaHei', sans-serif",
            "colors": {"ink": th["ink"], "body": th["body"], "muted": th["muted"], "edge": th["edge"], "accent": th["accent"]}}


# ====================================================================== draw.io
def to_drawio(lay: Dict[str, Any]) -> str:
    attr = lambda s: escape(s, {'"': "&quot;", "\n": "&#10;"})  # noqa: E731
    col = lay["colors"]
    cells = ['<mxCell id="0"/>', '<mxCell id="1" parent="0"/>']
    if lay["title"]:
        cells.append(f'<mxCell id="title" value="{attr(escape(lay["title"]))}" style="text;html=1;align=left;verticalAlign=middle;'
                     f'whiteSpace=nowrap;fontFamily=Helvetica;fontSize=15;fontStyle=1;fontColor={col["ink"]};" vertex="1" parent="1">'
                     f'<mxGeometry x="{M:.1f}" y="{M - 4:.1f}" width="{max(200, lay["width"] - 2 * M):.1f}" height="26" as="geometry"/></mxCell>')
    for b in lay["blocks"]:
        lines = b["lines"]
        label = f"<b>{escape(lines[0])}</b>" + "".join(f"<br><span style=\"font-size:10px;color:{col['body']}\">{escape(x)}</span>"
                                                       for x in lines[1:])
        style = (f"rounded=1;arcSize=12;whiteSpace=wrap;html=1;fillColor={b['fill']};strokeColor={b['stroke']};"
                 f"strokeWidth={1.6 if b['accent'] else 1.1};fontFamily=Helvetica;fontSize=12;fontColor={col['ink']};"
                 + ("dashed=1;dashPattern=4 3;" if b["dashed"] else ""))
        cells.append(f'<mxCell id="b_{b["id"]}" value="{attr(label)}" style="{style}" vertex="1" parent="1">'
                     f'<mxGeometry x="{b["x"]:.1f}" y="{b["y"]:.1f}" width="{b["w"]:.1f}" height="{b["h"]:.1f}" as="geometry"/></mxCell>')
    for k, e in enumerate(lay["edges"]):
        if e["kind"] == "seq":
            style = (f"endArrow=block;endFill=1;endSize=5;html=1;strokeColor={col['edge']};strokeWidth=1.3;"
                     "exitX=1;exitY=0.5;exitDx=0;exitDy=0;entryX=0;entryY=0.5;entryDx=0;entryDy=0;")
            cells.append(f'<mxCell id="e{k}" value="" style="{style}" edge="1" parent="1" source="b_{e["src"]}" target="b_{e["dst"]}">'
                         '<mxGeometry relative="1" as="geometry"/></mxCell>')
        else:
            p = e["points"]
            src = next(b for b in lay["blocks"] if b["id"] == e["src"])
            dst = next(b for b in lay["blocks"] if b["id"] == e["dst"])
            ex = (p[0][0] - src["x"]) / src["w"]
            nx = (p[-1][0] - dst["x"]) / dst["w"]
            way = "".join(f'<mxPoint x="{x:.1f}" y="{y:.1f}"/>' for x, y in p[1:-1])
            style = (f"edgeStyle=orthogonalEdgeStyle;rounded=1;html=1;endArrow=block;endFill=1;endSize=5;strokeColor={col['accent']};"
                     f"strokeWidth=1.3;dashed=1;dashPattern=5 3;exitX={ex:.3f};exitY=0;exitDx=0;exitDy=0;entryX={nx:.3f};entryY=0;"
                     f"entryDx=0;entryDy=0;fontSize=11;fontColor={col['accent']};labelBackgroundColor=#FFFFFF;")
            cells.append(f'<mxCell id="e{k}" value="+" style="{style}" edge="1" parent="1" source="b_{e["src"]}" target="b_{e["dst"]}">'
                         f'<mxGeometry relative="1" as="geometry"><Array as="points">{way}</Array></mxGeometry></mxCell>')
    w, h = int(lay["width"]) + 1, int(lay["height"]) + 1
    now = _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            f'<mxfile host="SPC-Research-Studio" modified="{now}" type="device">'
            f'<diagram id="nnarch" name="{attr(lay["title"] or "network")}">'
            f'<mxGraphModel dx="{w}" dy="{h}" grid="1" gridSize="10" guides="1" tooltips="1" connect="1" arrows="1" fold="1" '
            f'page="1" pageScale="1" pageWidth="{max(w, 827)}" pageHeight="{max(h, 583)}" math="0" shadow="0">'
            f'<root>{"".join(cells)}</root></mxGraphModel></diagram></mxfile>\n')


# ====================================================================== PowerPoint
def _polyline(sid: int, name: str, pts: List[Tuple[int, int]], color: str, line_w: int) -> str:
    """一条带箭头的折线（自定义几何），残差连接用。"""
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    x0, y0 = min(xs), min(ys)
    w, h = max(max(xs) - x0, 1), max(max(ys) - y0, 1)
    path = f'<a:moveTo><a:pt x="{pts[0][0] - x0}" y="{pts[0][1] - y0}"/></a:moveTo>' + "".join(
        f'<a:lnTo><a:pt x="{x - x0}" y="{y - y0}"/></a:lnTo>' for x, y in pts[1:])
    return (f'<p:sp><p:nvSpPr><p:cNvPr id="{sid}" name="{escape(name)}"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr>'
            f'<p:spPr><a:xfrm><a:off x="{x0}" y="{y0}"/><a:ext cx="{w}" cy="{h}"/></a:xfrm>'
            f'<a:custGeom><a:avLst/><a:gdLst/><a:ahLst/><a:cxnLst/><a:rect l="0" t="0" r="r" b="b"/>'
            f'<a:pathLst><a:path w="{w}" h="{h}" fill="none">{path}</a:path></a:pathLst></a:custGeom><a:noFill/>'
            f'<a:ln w="{line_w}"><a:solidFill><a:srgbClr val="{color}"/></a:solidFill><a:prstDash val="dash"/><a:round/>'
            '<a:tailEnd type="triangle" w="sm" len="sm"/></a:ln></p:spPr>'
            '<p:txBody><a:bodyPr/><a:lstStyle/><a:p><a:endParaRPr lang="zh-CN"/></a:p></p:txBody></p:sp>')


def slide_xml(lay: Dict[str, Any]) -> str:
    from . import roadmap as R
    hx = R._hex
    col = lay["colors"]
    margin = 380000
    title_h = 520000 if lay["title"] else 0
    avail_w, avail_h = R.SLIDE_W - 2 * margin, R.SLIDE_H - 2 * margin - title_h
    s = min(avail_w / lay["width"], avail_h / lay["height"], R.EMU_PER_PX * 1.6)
    offx = margin + (avail_w - lay["width"] * s) / 2
    offy = margin + title_h + (avail_h - lay["height"] * s) / 2
    X = lambda v: int(round(offx + v * s))  # noqa: E731
    Y = lambda v: int(round(offy + v * s))  # noqa: E731
    L = lambda v: int(round(v * s))  # noqa: E731
    pt = lambda px: max(500, min(2400, int(round(px * s / 12700 * 100))))  # noqa: E731
    lw = lambda px: max(6350, min(28575, int(px * s)))  # noqa: E731
    shapes, sid, ids = [], 2, {}
    if lay["title"]:
        shapes.append(R._sp(sid, "标题", margin, margin - 40000, avail_w, 520000, "rect", None, None,
                            R._paras(lay["title"], 2000, 2000, "l", ink=hx(col["ink"])), txbox=True, ins=0))
        sid += 1
    for b in lay["blocks"]:
        body = R._paras("\n".join(b["lines"]), pt(12.5), pt(10.5), ink=hx(col["ink"]), body=hx(col["body"]))
        shapes.append(R._sp(sid, f"层 {b['id']}", X(b["x"]), Y(b["y"]), L(b["w"]), L(b["h"]), "roundRect", hx(b["fill"]),
                            hx(b["stroke"]), body, line_w=lw(1.6 if b["accent"] else 1.1), dash=b["dashed"], ins=36000, adj=12000))
        ids[b["id"]] = sid
        sid += 1
    for e in lay["edges"]:
        pts = [(X(x), Y(y)) for x, y in e["points"]]
        if e["kind"] == "seq":
            shapes.append(R._connector(sid, f"箭头 {e['src']}→{e['dst']}", pts, True, (ids[e["src"]], 3), (ids[e["dst"]], 1),
                                       False, hx(col["edge"]), lw(1.3)))
        else:
            shapes.append(_polyline(sid, f"残差 {e['src']}→{e['dst']}", pts, hx(col["accent"]), lw(1.3)))
            sid += 1
            mx, my = (e["points"][1][0] + e["points"][2][0]) / 2, e["points"][1][1]
            shapes.append(R._sp(sid, f"残差标记 {e['src']}→{e['dst']}", X(mx - 8), Y(my - 8), L(16), L(16), "ellipse", "FFFFFF",
                                hx(col["accent"]), R._paras("+", pt(11), pt(11), ink=hx(col["accent"])), line_w=lw(1.0), ins=0))
        sid += 1
    return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<p:sld xmlns:a="{R.NS_A}" xmlns:r="{R.NS_R}" xmlns:p="{R.NS_P}">'
            '<p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
            '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
            + "".join(shapes) +
            '</p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sld>')


def to_pptx(lay: Dict[str, Any]) -> bytes:
    from . import roadmap as R
    parts = R.pptx_parts({"title": (lay["title"] or "Network")[:80], "theme": lay["theme"], "nodes": [], "lanes": [], "edges": []})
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
