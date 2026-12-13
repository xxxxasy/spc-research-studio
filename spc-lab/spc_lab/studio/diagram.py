"""流程图、技术路线图和工程示意图：把简单的文字写法排成图（只用标准库）。

写法（每行一句，# 开头是注释）::

    方向 上下            # 或 左右（也可写 TB / LR）
    布局 路线图          # 可选：每个分组排成一列（左右）或一行（上下），适合技术路线图
    分组 问题提出        # 分组开始，到"结束"为止；分组里的节点画在同一个框里
      a[文献调研]         # 方框；其他形状：(圆角) ([开始/结束]) {判断} [(数据库)] ((圆)) [/输入输出/]
      b(研究问题)
    结束
    a -> b               # 箭头；--> 虚线，==> 粗线；a -> b -> c 可以连写
    b -> c : 标签        # 冒号后面是箭头上的文字，也可写 b -->|标签| c
    c: 只写文字也行      # 等同 c[只写文字也行]
    样式 c 橙            # 节点颜色：绿 蓝 橙 红 紫 灰，或 #RRGGBB；# 在行首或空格后才算注释

排版是自己实现的分层布局（不依赖任何第三方绘图库）：先按箭头方向分层、去掉回边，
再按上一层的平均位置调整每层内的顺序，减少交叉；路线图布局则按分组顺序排列。
返回每个节点、箭头、分组框的坐标，由网页画成 SVG，可导出 SVG / PNG / PDF 或加入报告。
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any, Dict, List, Tuple

from .api import InputError

MAX_TEXT = 20000
MAX_NODES = 150
MAX_EDGES = 300
MAX_GROUPS = 30
FONT = 13.0
LINE_H = 18.0
WRAP_EM = 10.0       # 每行最多约 10 个汉字宽

COLORS = {
    "绿": ("#E8F1EB", "#276650"), "green": ("#E8F1EB", "#276650"),
    "蓝": ("#EAF0F8", "#3A6EA5"), "blue": ("#EAF0F8", "#3A6EA5"),
    "橙": ("#FBF1E6", "#B7791F"), "orange": ("#FBF1E6", "#B7791F"),
    "红": ("#F8ECEA", "#C0392B"), "red": ("#F8ECEA", "#C0392B"),
    "紫": ("#F2ECF7", "#8E5BA8"), "purple": ("#F2ECF7", "#8E5BA8"),
    "灰": ("#F0F2F1", "#5F6B66"), "gray": ("#F0F2F1", "#5F6B66"), "grey": ("#F0F2F1", "#5F6B66"),
}
SHAPE_COLORS = {
    "rect": ("#FFFFFF", "#276650"), "round": ("#FFFFFF", "#276650"), "stadium": ("#E8F1EB", "#276650"),
    "diamond": ("#FFF6E5", "#B7791F"), "database": ("#EAF0F8", "#3A6EA5"), "circle": ("#E8F1EB", "#276650"),
    "io": ("#F2ECF7", "#8E5BA8"),
}
GROUP_COLORS = [("#F2F7F3", "#9DBBA8"), ("#EFF3F9", "#9FB4CF"), ("#FCF5EC", "#D9B88A"),
                ("#F6F1FA", "#BCA3CF"), ("#FAF0EF", "#D6A39C"), ("#F1F3F2", "#A9B3AE")]
# 括号写法 → 形状（先匹配长的）
BRACKETS = [("[(", ")]", "database"), ("((", "))", "circle"), ("([", "])", "stadium"), ("[/", "/]", "io"),
            ("[", "]", "rect"), ("(", ")", "round"), ("{", "}", "diamond")]
ID_RE = re.compile(r"[A-Za-z0-9_一-鿿㐀-䶿]+")
ARROW_RE = re.compile(r"(-\.->|-->|==>|->)(?:\|([^|]*)\|)?")
HEX_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")
NO_START = set("，。、；：！？）」』》,.;:!?)%")
BREAK_AFTER = set("，。、；：！？）」』》")


def _err(line_no: int, msg: str):
    raise InputError(f"第 {line_no} 行：{msg}")


def _clean(s: str) -> str:
    s = s.replace("<br>", "\n").replace("<br/>", "\n").replace("\\n", "\n")
    s = "".join(ch for ch in s if ch == "\n" or unicodedata.category(ch)[0] != "C")
    return s.strip()[:200]


def _node_token(s: str, i: int, ln: int) -> Tuple[str, str, str, int]:
    """从 s[i] 读一个节点：返回 (编号, 文字或 None, 形状或 None, 下一个位置)。"""
    m = ID_RE.match(s, i)
    if not m:
        _err(ln, f"这里应是节点编号（字母、数字、下划线或汉字）：「{s[i:i + 12]}」")
    nid, j = m.group(0), m.end()
    for op, cl, shape in BRACKETS:
        if s.startswith(op, j):
            k = s.find(cl, j + len(op))
            if k < 0:
                _err(ln, f"节点 {nid} 的括号没有闭合（缺少 {cl}）")
            return nid, _clean(s[j + len(op):k]), shape, k + len(cl)
    return nid, None, None, j


def parse(text: str) -> Dict[str, Any]:
    if not isinstance(text, str):
        raise InputError("图的内容须为文字")
    if len(text) > MAX_TEXT:
        raise InputError(f"内容太长（上限 {MAX_TEXT} 字）")
    nodes: Dict[str, Dict[str, Any]] = {}
    edges: List[Dict[str, Any]] = []
    groups: List[Dict[str, Any]] = []
    cur_group = None
    direction, layout, title = "TB", "flow", ""
    styles: Dict[str, Tuple[str, str]] = {}

    def node(nid, label, shape, ln):
        if nid not in nodes:
            if len(nodes) >= MAX_NODES:
                _err(ln, f"节点太多（上限 {MAX_NODES} 个）")
            nodes[nid] = {"id": nid, "label": nid, "shape": "rect", "group": None, "order": len(nodes), "defined": False}
        n = nodes[nid]
        if label is not None:
            n["label"], n["shape"], n["defined"] = label or nid, shape, True
        if cur_group is not None and n["group"] is None and (label is not None or not n["defined"]):
            n["group"] = cur_group
        return n

    for ln, raw in enumerate(text.splitlines(), 1):
        # “#”在行首或空格后面才算注释（节点文字里的 # 保留）；样式行里的 #RRGGBB 是颜色
        if re.match(r"^\s*(样式|style)\b", raw, re.I):
            line = re.split(r"\s#(?![0-9A-Fa-f]{6}\b)", raw, 1)[0].strip()
        else:
            line = re.split(r"(?:^|\s)#", raw, 1)[0].strip()
        if not line:
            continue
        if re.match(r"^(样式|style)\b", line, re.I):
            m = re.match(r"^(?:样式|style)\s+(\S+)\s+(\S+)\s*$", line, re.I)
            if not m:
                _err(ln, "样式的写法是：样式 节点编号 颜色（绿 蓝 橙 红 紫 灰，或 #RRGGBB）")
            col = m.group(2)
            if col.lower() in COLORS or col in COLORS:
                styles[m.group(1)] = COLORS.get(col, COLORS.get(col.lower()))
            elif HEX_RE.match(col):
                styles[m.group(1)] = ("#FFFFFF", col)
            else:
                _err(ln, f"不认识的颜色「{col}」")
            continue
        m = re.match(r"^(?:方向|direction)\s*[:：]?\s*(\S+)$", line, re.I)
        if m:
            v = m.group(1).upper()
            direction = {"左右": "LR", "LR": "LR", "上下": "TB", "TB": "TB", "TD": "TB"}.get(m.group(1), {"LR": "LR", "TB": "TB", "TD": "TB"}.get(v))
            if not direction:
                _err(ln, "方向只能是 上下 或 左右")
            continue
        m = re.match(r"^(?:布局|layout)\s*[:：]?\s*(\S+)$", line, re.I)
        if m:
            v = m.group(1).lower()
            layout = "roadmap" if v in ("路线图", "roadmap", "阶段") else "flow" if v in ("流程图", "flow", "自动") else None
            if not layout:
                _err(ln, "布局只能是 流程图 或 路线图")
            continue
        m = re.match(r"^(?:标题|title)\s*[:：]\s*(.+)$", line, re.I)
        if m:
            title = _clean(m.group(1))
            continue
        m = re.match(r"^(?:分组|阶段|group|subgraph)\s*[:：]?\s*(.+)$", line, re.I)
        if m:
            if cur_group is not None:
                _err(ln, "分组不能嵌套：上一个分组还没有“结束”")
            if len(groups) >= MAX_GROUPS:
                _err(ln, f"分组太多（上限 {MAX_GROUPS} 个）")
            groups.append({"id": len(groups), "label": _clean(m.group(1))})
            cur_group = len(groups) - 1
            continue
        if re.match(r"^(?:结束|end)$", line, re.I):
            if cur_group is None:
                _err(ln, "多了一个“结束”")
            cur_group = None
            continue
        # 简单写法：编号: 文字
        m = re.match(r"^([A-Za-z0-9_一-鿿㐀-䶿]+)\s*[:：]\s*(.+)$", line)
        if m and not ARROW_RE.search(line):
            node(m.group(1), _clean(m.group(2)), "rect", ln)
            continue
        # 节点或箭头链
        i, chain, pending = 0, [], None
        while True:
            while i < len(line) and line[i] == " ":
                i += 1
            nid, label, shape, i = _node_token(line, i, ln)
            n = node(nid, label, shape, ln)
            if pending is not None:
                if len(edges) >= MAX_EDGES:
                    _err(ln, f"箭头太多（上限 {MAX_EDGES} 条）")
                edges.append({"src": pending[0], "dst": n["id"], "style": pending[1], "label": pending[2]})
            chain.append(n["id"])
            while i < len(line) and line[i] == " ":
                i += 1
            if i >= len(line):
                break
            am = ARROW_RE.match(line, i)
            if am:
                style = {"->": "solid", "-->": "dashed", "-.->": "dashed", "==>": "thick"}[am.group(1)]
                pending = (n["id"], style, _clean(am.group(2) or ""))
                i = am.end()
                continue
            if line[i] in ":：" and pending is not None:
                edges[-1]["label"] = _clean(line[i + 1:])
                break
            _err(ln, f"看不懂这里：「{line[i:i + 16]}」（箭头写作 ->、-->、==>）")
        if pending is not None and len(chain) < 2:
            _err(ln, "箭头后面缺少节点")
    if cur_group is not None:
        raise InputError(f"分组「{groups[cur_group]['label']}」没有写“结束”")
    for nid, col in styles.items():
        if nid not in nodes:
            raise InputError(f"样式里的节点 {nid} 不存在")
        nodes[nid]["color"] = col
    if not nodes:
        raise InputError("还没有节点：例如写一行  a[开始] -> b[结束]")
    return {"nodes": nodes, "edges": edges, "groups": groups, "direction": direction, "layout": layout, "title": title}


# ---------------------------------------------------------------- 尺寸
def _w(ch: str) -> float:
    return 1.0 if unicodedata.east_asian_width(ch) in ("W", "F") else 0.56


def _wrap_para(para: str, limit: float) -> List[str]:
    out, line, width = [], "", 0.0
    for ch in para:
        cw = _w(ch)
        if width + cw > limit and line:
            sp = line.rfind(" ")      # 英文尽量在空格处断开
            if ch != " " and sp > 0 and _w(ch) < 1 and all(_w(c) < 1 for c in line[sp:]):
                out.append(line[:sp])
                line = line[sp + 1:]
                width = sum(_w(c) for c in line)
            elif ch in NO_START:          # 标点不放在行首
                out.append(line + ch)
                line, width = "", 0.0
                continue
            else:
                cut = max((k for k in range(max(1, len(line) - 4), len(line)) if line[k - 1] in BREAK_AFTER), default=0)
                if cut and _w(ch) >= 1:      # 优先在顿号、逗号后面断行
                    out.append(line[:cut])
                    line = line[cut:]
                    width = sum(_w(c) for c in line)
                else:
                    out.append(line)
                    line, width = "", 0.0
                    if ch == " ":
                        continue
        line += ch
        width += cw
    out.append(line)
    return out


def _wrap(label: str) -> List[str]:
    out = []
    for para in label.split("\n"):
        wide = sum(1 for c in para if _w(c) >= 1)
        limit = WRAP_EM if wide * 2 >= len(para) else WRAP_EM * 1.3   # 以英文为主的文字行可以长一些
        lines = _wrap_para(para, limit)
        if len(lines) > 1:            # 各行长度尽量均匀，避免最后一行只剩一两个字
            total = sum(_w(c) for c in para)
            target = total / len(lines) + 0.6
            for extra in (0.0, 0.5, 1.0, 1.5, 2.0):
                again = _wrap_para(para, target + extra)
                if len(again) <= len(lines):
                    lines = again
                    break
        out.extend(lines)
    return out[:8] or [""]


def _size(n: Dict[str, Any]) -> None:
    lines = _wrap(n["label"])
    tw = max(sum(_w(c) for c in ln) for ln in lines) * FONT
    th = len(lines) * LINE_H
    w, h = max(72.0, tw + 26), th + 16
    s = n["shape"]
    if s == "diamond":
        w, h = max(96.0, tw * 1.45 + 30), th * 1.5 + 26
    elif s == "circle":
        w = h = max(w, h, 64.0)
    elif s == "database":
        h += 14
    elif s == "io":
        w += 20
    elif s == "stadium":
        w += 12
    n["lines"], n["w"], n["h"] = lines, round(w, 1), round(h, 1)


# ---------------------------------------------------------------- 布局
def _ranks(ids: List[str], edges: List[Dict[str, Any]]) -> Tuple[Dict[str, int], set]:
    succ: Dict[str, List[str]] = {i: [] for i in ids}
    for k, e in enumerate(edges):
        succ[e["src"]].append((e["dst"], k))
    state, back = {}, set()

    def dfs(u):                      # 迭代 DFS 找回边（按书写顺序）
        stack = [(u, iter(succ[u]))]
        state[u] = 1
        while stack:
            v, it = stack[-1]
            nxt = next(it, None)
            if nxt is None:
                state[v] = 2
                stack.pop()
                continue
            w, k = nxt
            if state.get(w) == 1:
                back.add(k)
            elif w not in state:
                state[w] = 1
                stack.append((w, iter(succ[w])))
    indeg = {i: 0 for i in ids}
    for e in edges:
        indeg[e["dst"]] += 1
    for i in [i for i in ids if indeg[i] == 0] + ids:
        if i not in state:
            dfs(i)
    rank = {i: 0 for i in ids}
    fwd = [e for k, e in enumerate(edges) if k not in back and e["src"] != e["dst"]]
    for _ in range(len(ids)):            # 最长路径分层
        changed = False
        for e in fwd:
            if rank[e["dst"]] < rank[e["src"]] + 1:
                rank[e["dst"]] = rank[e["src"]] + 1
                changed = True
        if not changed:
            break
    return rank, back


def _flow(g: Dict[str, Any]) -> None:
    nodes, edges = g["nodes"], g["edges"]
    ids = sorted(nodes, key=lambda i: nodes[i]["order"])
    rank, back = _ranks(ids, edges)
    g["back"] = back
    nr = max(rank.values()) + 1
    layers = [[i for i in ids if rank[i] == r] for r in range(nr)]
    preds = {i: [] for i in ids}
    succs = {i: [] for i in ids}
    for k, e in enumerate(edges):
        if k in back or e["src"] == e["dst"]:
            continue
        preds[e["dst"]].append(e["src"])
        succs[e["src"]].append(e["dst"])
    pos = {i: float(k) for layer in layers for k, i in enumerate(layer)}
    gkey = lambda i: -1 if nodes[i]["group"] is None else nodes[i]["group"]  # noqa: E731
    for sweep in range(6):                   # 重心法减少交叉
        seq = range(1, nr) if sweep % 2 == 0 else range(nr - 2, -1, -1)
        for r in seq:
            nb = preds if sweep % 2 == 0 else succs
            layer = layers[r]
            bary = {i: (sum(pos[p] for p in nb[i]) / len(nb[i])) if nb[i] else pos[i] for i in layer}
            layer.sort(key=lambda i: (gkey(i), bary[i], nodes[i]["order"]))
            for k, i in enumerate(layer):
                pos[i] = float(k)
    lr = g["direction"] == "LR"
    main = (lambda n: n["w"]) if lr else (lambda n: n["h"])     # 沿箭头方向的尺寸
    cross = (lambda n: n["h"]) if lr else (lambda n: n["w"])
    gap_main, gap_cross = (70.0, 26.0) if lr else (54.0, 30.0)
    # 每层在交叉方向上居中，先算各节点的交叉坐标（按上一层重心微调，再保证不重叠）
    group_gap = 64.0     # 不同分组的节点之间留出分组框的边距和标题

    def gap(a, b):
        ga, gb = nodes[a]["group"], nodes[b]["group"]
        return gap_cross + (group_gap if ga != gb and (ga is not None or gb is not None) else 0.0)

    cpos: Dict[str, float] = {}
    for r, layer in enumerate(layers):
        total = sum(cross(nodes[i]) for i in layer) + sum(gap(layer[k], layer[k + 1]) for k in range(len(layer) - 1))
        x = -total / 2
        want = []
        for k, i in enumerate(layer):
            c = x + cross(nodes[i]) / 2
            x += cross(nodes[i]) + (gap(i, layer[k + 1]) if k + 1 < len(layer) else 0.0)
            ps = [cpos[p] for p in preds[i] if p in cpos]
            want.append(sum(ps) / len(ps) if ps and r > 0 else c)
        # 尽量放在想要的位置，同时保持顺序与间距
        placed = []
        for k, i in enumerate(layer):
            c = want[k]
            if placed:
                prev_i, prev_c = placed[-1]
                c = max(c, prev_c + (cross(nodes[prev_i]) + cross(nodes[i])) / 2 + gap(prev_i, i))
            placed.append((i, c))
        shift = (sum(c for _, c in placed) / len(placed)) - (sum(want) / len(want)) if placed else 0
        for i, c in placed:
            cpos[i] = c - shift
    used = []
    for i in ids:
        if nodes[i]["group"] not in used:
            used.append(nodes[i]["group"])
    if sum(1 for u in used if u is not None) >= 2:
        # 有两个以上分组时，每个分组占一条带，分组框就不会互相压住
        c0 = 0.0
        for u in used:
            per_layer = [[i for i in layer if nodes[i]["group"] == u] for layer in layers]
            ext = [sum(cross(nodes[i]) for i in L) + gap_cross * (len(L) - 1) for L in per_layer if L]
            band = max(ext)
            for L in per_layer:
                if not L:
                    continue
                x = c0 + (band - (sum(cross(nodes[i]) for i in L) + gap_cross * (len(L) - 1))) / 2
                for i in L:
                    cpos[i] = x + cross(nodes[i]) / 2
                    x += cross(nodes[i]) + gap_cross
            c0 += band + gap_cross + group_gap
    mpos, m = {}, 0.0
    for layer in layers:
        span = max(main(nodes[i]) for i in layer)
        for i in layer:
            mpos[i] = m + span / 2
        m += span + gap_main
    for i in ids:
        n = nodes[i]
        n["x"], n["y"] = (mpos[i], cpos[i]) if lr else (cpos[i], mpos[i])
        n["rank"] = rank[i]


def _roadmap(g: Dict[str, Any]) -> None:
    """路线图：每个分组一列（左右）或一行（上下），组内节点按书写顺序排开；不在分组里的节点各占一列。"""
    nodes = g["nodes"]
    ids = sorted(nodes, key=lambda i: nodes[i]["order"])
    units, seen = [], set()
    for i in ids:
        gid = nodes[i]["group"]
        key = ("g", gid) if gid is not None else ("n", i)
        if key not in seen:
            seen.add(key)
            units.append((key, [j for j in ids if nodes[j]["group"] == gid] if gid is not None else [i]))
    lr = g["direction"] == "LR"
    gap_item, gap_unit, head = 18.0, 56.0, 24.0
    m = 0.0
    spans = []
    for key, members in units:
        thick = max((nodes[j]["w"] if lr else nodes[j]["h"]) for j in members)
        length = sum((nodes[j]["h"] if lr else nodes[j]["w"]) for j in members) + gap_item * (len(members) - 1)
        spans.append((key, members, thick, length))
    longest = max(s[3] for s in spans)
    for k, (key, members, thick, length) in enumerate(spans):
        c = -length / 2
        for j in members:
            n = nodes[j]
            along = n["h"] if lr else n["w"]
            mid = c + along / 2
            if lr:
                n["x"], n["y"] = m + thick / 2, mid
            else:
                n["x"], n["y"] = mid, m + thick / 2
            n["rank"] = k
            c += along + gap_item
        if key[0] == "g":
            grp = g["groups"][key[1]]
            grp["box"] = (m, -longest / 2, thick, longest) if lr else (-longest / 2, m, longest, thick)
        m += thick + gap_unit + (0 if lr else head)
    g["back"] = set()
    g["uniform"] = True


def _port(n, side):
    x, y, w, h = n["x"], n["y"], n["w"], n["h"]
    return {"top": (x, y - h / 2), "bottom": (x, y + h / 2), "left": (x - w / 2, y), "right": (x + w / 2, y)}[side]


def _edges(g: Dict[str, Any]) -> List[Dict[str, Any]]:
    nodes, lr, out = g["nodes"], g["direction"] == "LR", []
    ys = [n["y"] for n in nodes.values()]
    xs = [n["x"] for n in nodes.values()]
    cy_mid, cx_mid = (min(ys) + max(ys)) / 2, (min(xs) + max(xs)) / 2
    for k, e in enumerate(g["edges"]):
        a, b = nodes[e["src"]], nodes[e["dst"]]
        ra, rb = a["rank"], b["rank"]
        if e["src"] == e["dst"]:                      # 指向自己：在一侧画个小环
            x, y = _port(a, "right" if not lr else "bottom")
            d = (f"M{x:.1f},{y - 8:.1f} C{x + 40:.1f},{y - 30:.1f} {x + 40:.1f},{y + 30:.1f} {x:.1f},{y + 8:.1f}" if not lr else
                 f"M{x - 8:.1f},{y:.1f} C{x - 30:.1f},{y + 40:.1f} {x + 30:.1f},{y + 40:.1f} {x + 8:.1f},{y:.1f}")
            lx, ly = (x + 34, y) if not lr else (x, y + 34)
        elif rb > ra:                                  # 正向
            (x1, y1), (x2, y2) = (_port(a, "right"), _port(b, "left")) if lr else (_port(a, "bottom"), _port(b, "top"))
            if lr:
                dx = max(30.0, (x2 - x1) / 2)
                d = f"M{x1:.1f},{y1:.1f} C{x1 + dx:.1f},{y1:.1f} {x2 - dx:.1f},{y2:.1f} {x2:.1f},{y2:.1f}"
            else:
                dy = max(24.0, (y2 - y1) / 2)
                d = f"M{x1:.1f},{y1:.1f} C{x1:.1f},{y1 + dy:.1f} {x2:.1f},{y2 - dy:.1f} {x2:.1f},{y2:.1f}"
            lx, ly = (x1 + x2) / 2, (y1 + y2) / 2
        elif rb == ra:                                 # 同一层：从侧面连
            if lr:
                s1, s2 = ("bottom", "top") if a["y"] < b["y"] else ("top", "bottom")
                (x1, y1), (x2, y2) = _port(a, s1), _port(b, s2)
                d = f"M{x1:.1f},{y1:.1f} L{x2:.1f},{y2:.1f}"
            else:
                s1, s2 = ("right", "left") if a["x"] < b["x"] else ("left", "right")
                (x1, y1), (x2, y2) = _port(a, s1), _port(b, s2)
                d = f"M{x1:.1f},{y1:.1f} L{x2:.1f},{y2:.1f}"
            lx, ly = (x1 + x2) / 2, (y1 + y2) / 2 - 6
        elif g.get("uniform"):                         # 路线图里指回前面分组的箭头：从近的一侧直接连过去
            (x1, y1), (x2, y2) = (_port(a, "left"), _port(b, "right")) if lr else (_port(a, "top"), _port(b, "bottom"))
            if lr:
                dx = min(-30.0, (x2 - x1) / 2)
                d = f"M{x1:.1f},{y1:.1f} C{x1 + dx:.1f},{y1:.1f} {x2 - dx:.1f},{y2:.1f} {x2:.1f},{y2:.1f}"
            else:
                dy = min(-24.0, (y2 - y1) / 2)
                d = f"M{x1:.1f},{y1:.1f} C{x1:.1f},{y1 + dy:.1f} {x2:.1f},{y2 - dy:.1f} {x2:.1f},{y2:.1f}"
            lx, ly = (x1 + x2) / 2, (y1 + y2) / 2
        else:                                          # 回边：从离外侧近的一边绕过去
            if lr:
                up = b["y"] < cy_mid
                s1 = "top" if up else "bottom"
                (x1, y1), (x2, y2) = _port(a, s1), _port(b, s1)
                yy = (min(y1, y2) - 46) if up else (max(y1, y2) + 46)
                d = f"M{x1:.1f},{y1:.1f} C{x1:.1f},{yy:.1f} {x2:.1f},{yy:.1f} {x2:.1f},{y2:.1f}"
                lx, ly = (x1 + x2) / 2, 0.75 * yy + 0.125 * (y1 + y2) + (-10 if up else 10)
            else:
                left = b["x"] < cx_mid
                s1 = "left" if left else "right"
                (x1, y1), (x2, y2) = _port(a, s1), _port(b, s1)
                xx = (min(x1, x2) - 56) if left else (max(x1, x2) + 56)
                d = f"M{x1:.1f},{y1:.1f} C{xx:.1f},{y1:.1f} {xx:.1f},{y2:.1f} {x2:.1f},{y2:.1f}"
                lx, ly = 0.75 * xx + 0.125 * (x1 + x2) + (-14 if left else 14), (y1 + y2) / 2
        out.append({"src": e["src"], "dst": e["dst"], "path": d, "style": e["style"], "label": e["label"],
                    "lx": round(lx, 1), "ly": round(ly, 1)})
    return out


def layout(g: Dict[str, Any]) -> Dict[str, Any]:
    for n in g["nodes"].values():
        _size(n)
    if g["layout"] == "roadmap":
        _roadmap(g)
    else:
        _flow(g)
    nodes = g["nodes"]
    pad, head = 16.0, 24.0
    boxes = []
    for k, grp in enumerate(g["groups"]):
        mem = [n for n in nodes.values() if n["group"] == k]
        fill, stroke = GROUP_COLORS[k % len(GROUP_COLORS)]
        if not mem:
            continue
        if "box" in grp:
            x, y, w, h = grp["box"]
            boxes.append({"label": grp["label"], "x": x - pad, "y": y - pad - head,
                          "w": w + 2 * pad, "h": h + 2 * pad + head, "fill": fill, "stroke": stroke})
        else:
            x0 = min(n["x"] - n["w"] / 2 for n in mem) - pad
            x1 = max(n["x"] + n["w"] / 2 for n in mem) + pad
            y0 = min(n["y"] - n["h"] / 2 for n in mem) - pad - head
            y1 = max(n["y"] + n["h"] / 2 for n in mem) + pad
            boxes.append({"label": grp["label"], "x": x0, "y": y0, "w": x1 - x0, "h": y1 - y0, "fill": fill, "stroke": stroke})
    warnings = []
    for i in range(len(boxes)):
        for j in range(i + 1, len(boxes)):
            a, b = boxes[i], boxes[j]
            if a["x"] < b["x"] + b["w"] and b["x"] < a["x"] + a["w"] and a["y"] < b["y"] + b["h"] and b["y"] < a["y"] + a["h"]:
                warnings.append(f"分组「{a['label']}」和「{b['label']}」的框有重叠，可试试“布局 路线图”或调整书写顺序")
    edges = _edges(g)
    # 整体平移到正坐标
    xs = [n["x"] - n["w"] / 2 for n in nodes.values()] + [b["x"] for b in boxes]
    ys = [n["y"] - n["h"] / 2 for n in nodes.values()] + [b["y"] for b in boxes]
    xe = [n["x"] + n["w"] / 2 for n in nodes.values()] + [b["x"] + b["w"] for b in boxes]
    ye = [n["y"] + n["h"] / 2 for n in nodes.values()] + [b["y"] + b["h"] for b in boxes]
    for e in edges:                 # 箭头的弯曲部分和文字也要在画布内
        pts = [tuple(map(float, m)) for m in re.findall(r"(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?)", e["path"])]
        # 三次贝塞尔曲线不会超出它的控制点围成的范围
        for (px, py) in pts:
            xs.append(px); xe.append(px); ys.append(py); ye.append(py)
        if e["label"]:
            half = sum(_w(c) for c in e["label"]) * (FONT - 1.5) / 2 + 6
            xs.append(e["lx"] - half); xe.append(e["lx"] + half); ys.append(e["ly"] - 10); ye.append(e["ly"] + 10)
    margin = 20.0
    ox, oy = margin - min(xs), margin - min(ys)
    W = max(xe) - min(xs) + 2 * margin
    H = max(ye) - min(ys) + 2 * margin

    def mv(path):
        def f(m):
            return f"{float(m.group(1)) + ox:.1f},{float(m.group(2)) + oy:.1f}"
        return re.sub(r"(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?)", f, path)

    out_nodes = []
    for n in sorted(nodes.values(), key=lambda n: n["order"]):
        fill, stroke = n.get("color") or SHAPE_COLORS[n["shape"]]
        out_nodes.append({"id": n["id"], "lines": n["lines"], "shape": n["shape"], "x": round(n["x"] + ox, 1),
                          "y": round(n["y"] + oy, 1), "w": n["w"], "h": n["h"], "fill": fill, "stroke": stroke,
                          "group": n["group"]})
    for b in boxes:
        b.update(x=round(b["x"] + ox, 1), y=round(b["y"] + oy, 1), w=round(b["w"], 1), h=round(b["h"], 1))
    for e in edges:
        e["path"] = mv(e["path"])
        e["lx"], e["ly"] = round(e["lx"] + ox, 1), round(e["ly"] + oy, 1)
    return {"width": round(W, 1), "height": round(H, 1), "title": g["title"], "direction": g["direction"],
            "layout": g["layout"], "nodes": out_nodes, "edges": edges, "groups": boxes, "font": FONT, "line_height": LINE_H,
            "warnings": warnings}


def diagram_api(req: Dict[str, Any]) -> Dict[str, Any]:
    return layout(parse(req.get("text", "")))


def templates_api(req: Dict[str, Any] = None) -> Dict[str, Any]:
    return {"templates": TEMPLATES}


# ---------------------------------------------------------------- 模板（本项目自己写的内容）
TEMPLATES = [
    {"key": "roadmap", "title": "技术路线图（论文 / 开题）", "text": """标题: 研究技术路线图
方向 左右
布局 路线图
分组 问题提出
  p1[工程背景与需求]
  p2[文献综述]
  p3(研究问题：\\n小偏移、自相关、多变量)
结束
分组 方法构建
  m1[统计量设计]
  m2[控制限与 ARL₀ 校准]
  m3[可解释报警与故障定位]
结束
分组 仿真验证
  s1[(蒙特卡洛仿真)]
  s2[ARL₁ / CED 对比]
  s3{是否优于基准图？}
结束
分组 实证应用
  a1[(真实过程数据)]
  a2[第一阶段建模]
  a3[第二阶段监控]
结束
分组 结论
  c1([结论与展望])
结束
p1 -> m1
p2 -> m1
p3 -> m2
m1 -> s1
m2 -> s1
m3 -> s2
s1 -> s2 -> s3
s3 -> a1 : 是
s3 --> m1 : 否，改进
a1 -> a2 -> a3
a3 -> c1
"""},
    {"key": "spc_flow", "title": "SPC 监控流程（第一、二阶段）", "text": """标题: 统计过程监控流程
方向 上下
start([开始])
d1[/采集过程数据/]
p1[第一阶段：剔除异常点，估计均值与协方差]
p2[确定控制限（按目标 ARL₀ 校准）]
p3[第二阶段：在线计算监控统计量]
q1{超出控制限？}
diag[故障诊断：定位贡献最大的变量]
cause[查找原因并采取纠正措施]
ok[过程受控，继续监控]
start -> d1 -> p1 -> p2 -> p3 -> q1
q1 -> diag : 是
q1 -> ok : 否
diag -> cause
cause --> p3 : 恢复后继续
ok --> p3
样式 diag 红
样式 ok 绿
"""},
    {"key": "simulation", "title": "蒙特卡洛仿真设计", "text": """标题: 控制图性能比较的仿真设计
方向 上下
分组 设定
  s1[过程模型：分布、自相关、维数]
  s2[故障类型与偏移量 δ]
  s3[候选控制图与参数]
结束
c1[按目标 ARL₀ 校准控制限 h]
c2{独立验证 ARL₀ 达标？}
r1[(成对随机路径：失控仿真)]
m1[计算 ARL₁ / CED、检出率、误报率]
m2[成对比较与标准误]
out([结果表、ARL 曲线与智能解读])
s1 -> c1
s2 -> r1
s3 -> c1
c1 -> c2
c2 -> r1 : 是
c2 --> c1 : 否，加大校准样本
r1 -> m1 -> m2 -> out
"""},
    {"key": "process", "title": "工程背景示意图（生产线与监控）", "text": """标题: 工程背景：生产线与在线监控
方向 左右
分组 生产线
  raw([原料])
  op1[工序 1：成型]
  op2[工序 2：热处理]
  qc[在线检测]
  out([成品])
结束
分组 数据与监控
  db[(数据库)]
  spc[SPC 控制台：多元控制图]
  alarm{报警？}
  act[调整工艺参数]
结束
raw -> op1 -> op2 -> qc -> out
op1 --> db : 温度、压力
op2 --> db : 炉温曲线
qc --> db : 尺寸、缺陷
db -> spc -> alarm
alarm -> act : 是
act ==> op2 : 反馈
样式 alarm 橙
"""},
    {"key": "explain", "title": "可解释报警框架", "text": """标题: 可解释报警框架
方向 上下
x[/多元过程数据/]
t2[监控统计量（T²、MEWMA 等）]
a{报警？}
dec[统计量分解：各变量贡献]
loc[故障定位：最可能偏移的变量]
txt[生成解释：哪个变量、偏离多少、何时开始]
user([工程师确认与处置])
x -> t2 -> a
a -> dec : 是
a --> x : 否
dec -> loc -> txt -> user
"""},
    {"key": "blank", "title": "空白（从头写）", "text": """方向 上下
a([开始]) -> b[步骤一] -> c{判断？}
c -> d[步骤二] : 是
c --> b : 否
d -> e([结束])
"""},
]

# 英文界面用的同款模板（写法关键字中英文都认）
TEMPLATES_EN = {
    "roadmap": """title: Research roadmap
direction LR
layout roadmap
group Problem
  p1[Engineering background]
  p2[Literature review]
  p3(Research questions:\\nsmall shifts, autocorrelation, multivariate)
end
group Method
  m1[Monitoring statistic]
  m2[Control limit and ARL₀ calibration]
  m3[Explainable alarms and fault localization]
end
group Simulation
  s1[(Monte Carlo simulation)]
  s2[ARL₁ / CED comparison]
  s3{Better than benchmark charts?}
end
group Case study
  a1[(Real process data)]
  a2[Phase I modelling]
  a3[Phase II monitoring]
end
group Conclusion
  c1([Conclusions and outlook])
end
p1 -> m1
p2 -> m1
p3 -> m2
m1 -> s1
m2 -> s1
m3 -> s2
s1 -> s2 -> s3
s3 -> a1 : yes
s3 --> m1 : no, improve
a1 -> a2 -> a3
a3 -> c1
""",
    "spc_flow": """title: Statistical process monitoring
direction TB
start([Start])
d1[/Collect process data/]
p1[Phase I: remove outliers, estimate mean and covariance]
p2[Set control limits (calibrated to target ARL₀)]
p3[Phase II: compute the statistic online]
q1{Beyond the limit?}
diag[Diagnosis: variables contributing most]
cause[Find the cause and correct it]
ok[In control, keep monitoring]
start -> d1 -> p1 -> p2 -> p3 -> q1
q1 -> diag : yes
q1 -> ok : no
diag -> cause
cause --> p3 : resume
ok --> p3
style diag red
style ok green
""",
    "simulation": """title: Simulation design for comparing charts
direction TB
group Settings
  s1[Process model: distribution, autocorrelation, dimension]
  s2[Fault type and shift size δ]
  s3[Candidate charts and parameters]
end
c1[Calibrate limit h to target ARL₀]
c2{Independent check: ARL₀ on target?}
r1[(Paired random paths: out-of-control runs)]
m1[ARL₁ / CED, detection rate, false alarms]
m2[Paired comparison and standard errors]
out([Tables, ARL curves and interpretation])
s1 -> c1
s2 -> r1
s3 -> c1
c1 -> c2
c2 -> r1 : yes
c2 --> c1 : no, more calibration runs
r1 -> m1 -> m2 -> out
""",
    "process": """title: Engineering context: production line and monitoring
direction LR
group Production line
  raw([Raw material])
  op1[Step 1: forming]
  op2[Step 2: heat treatment]
  qc[Inline inspection]
  out([Product])
end
group Data and monitoring
  db[(Database)]
  spc[SPC console: multivariate charts]
  alarm{Alarm?}
  act[Adjust process settings]
end
raw -> op1 -> op2 -> qc -> out
op1 --> db : temperature, pressure
op2 --> db : furnace profile
qc --> db : size, defects
db -> spc -> alarm
alarm -> act : yes
act ==> op2 : feedback
style alarm orange
""",
    "explain": """title: Explainable alarm framework
direction TB
x[/Multivariate process data/]
t2[Monitoring statistic (T², MEWMA, ...)]
a{Alarm?}
dec[Decompose the statistic: contribution of each variable]
loc[Localize: most likely shifted variables]
txt[Explain: which variable, how far, since when]
user([Engineer confirms and acts])
x -> t2 -> a
a -> dec : yes
a --> x : no
dec -> loc -> txt -> user
""",
    "blank": """direction TB
a([Start]) -> b[Step one] -> c{Check?}
c -> d[Step two] : yes
c --> b : no
d -> e([End])
""",
}
for _t in TEMPLATES:
    _t["text_en"] = TEMPLATES_EN.get(_t["key"], _t["text"])
