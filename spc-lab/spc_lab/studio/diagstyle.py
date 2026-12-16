"""流程图 / 技术路线图共用的配色主题和图标（Python 端）。

数据只有一份：写在 ``static/diagstyle.js`` 里两个注释标记之间的 JSON（网页直接用）。这里读取同一份 JSON，
供 roadmap.py 导出 draw.io / PowerPoint、diagram.py 排版时使用，保证导出的文件和屏幕上的颜色、图标一致。
只用标准库。
"""
from __future__ import annotations

import base64
import json
import math
import re
from pathlib import Path
from typing import Any, Dict, List, Tuple

_SRC = Path(__file__).resolve().parent / "static" / "diagstyle.js"
_HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")


def _load() -> Dict[str, Any]:
    text = _SRC.read_text(encoding="utf-8")
    m = re.search(r"/\*DIAGSTYLE-JSON-BEGIN\*/(.*?)/\*DIAGSTYLE-JSON-END\*/", text, re.S)
    if not m:
        raise RuntimeError("diagstyle.js 里找不到主题数据")
    return json.loads(m.group(1))


DATA = _load()
THEMES: Dict[str, Dict[str, Any]] = DATA["themes"]
DEFAULT = DATA["default"]
METRICS: Dict[str, float] = DATA["metrics"]
ICONS: Dict[str, str] = {k: v["d"] for k, v in DATA["icons"].items()}
ICON_NAMES: Dict[str, Tuple[str, str]] = {k: (v["zh"], v["en"]) for k, v in DATA["icons"].items()}
ICON_SHAPES = ("rect", "round", "stadium", "io")
COLOR_KEYS = ("blue", "green", "orange", "purple", "red", "teal", "gray", "white", "accent")


def theme(tid: Any) -> Dict[str, Any]:
    return THEMES.get(tid) if isinstance(tid, str) and tid in THEMES else THEMES[DEFAULT]


def mix(a: str, b: str, t: float) -> str:
    """两个颜色按 t 混合（与 diagstyle.js 的 mix 一致，四舍五入用 floor(x + 0.5)）。"""
    a = a if _HEX.match(a or "") else "#888888"
    b = b if _HEX.match(b or "") else "#FFFFFF"
    pa = [int(a[i:i + 2], 16) for i in (1, 3, 5)]
    pb = [int(b[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{math.floor(x * (1 - t) + y * t + 0.5):02X}" for x, y in zip(pa, pb))


def text_on(bg: str, th: Dict[str, Any]) -> str:
    if not _HEX.match(bg or ""):
        return th["ink"]
    r, g, b = (int(bg[i:i + 2], 16) / 255 for i in (1, 3, 5))
    return th["ink"] if 0.2126 * r + 0.7152 * g + 0.0722 * b > 0.62 else "#FFFFFF"


def node_colors(tid: Any, key: Any) -> Tuple[str, str]:
    t = theme(tid)
    f, s = t["node"].get(key) or t["node"]["white"]
    return f, s


def lane_colors(tid: Any, key: Any) -> Tuple[str, str]:
    t = theme(tid)
    f, s = t["lane"].get(key) or t["lane"]["gray"]
    return f, s


def has_icon(n: Dict[str, Any]) -> bool:
    return bool(n.get("icon") in ICONS and (n.get("shape") or "round") in ICON_SHAPES)


def badge_order(state: Dict[str, Any]) -> Dict[str, int]:
    """步骤编号：按阶段先后；同一阶段里泳道路线图从左到右，其他模板从上到下（与 diagstyle.js 的 badgeOrder 一致）。"""
    lanes, nodes = state.get("lanes") or [], state.get("nodes") or []
    li = {ln["id"]: i for i, ln in enumerate(lanes)}
    horiz = state.get("template") == "lanes"
    rnd = lambda v: math.floor(float(v or 0) + 0.5)  # noqa: E731
    keyed = [(li.get(n.get("lane"), 999), rnd(n["x"] if horiz else n["y"]), rnd(n["y"] if horiz else n["x"]), i, n["id"])
             for i, n in enumerate(nodes)]
    keyed.sort()
    return {k[4]: i + 1 for i, k in enumerate(keyed)}


# ---------------------------------------------------------------- 图标的几种输出形式
def icon_svg(name: str, stroke: str, chip: str) -> str:
    """24×24 的独立 SVG（圆角底块 + 线条图标），与网页上画的一样。"""
    d = ICONS[name]
    s = 24 * 0.72 / 24
    return ('<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24">'
            f'<rect x="0" y="0" width="24" height="24" rx="6.2" fill="{chip}"/>'
            f'<path d="{d}" transform="translate(3.4,3.4) scale({s:.4f})" fill="none" stroke="{stroke}" stroke-width="1.8" '
            'stroke-linecap="round" stroke-linejoin="round"/></svg>')


def icon_data_uri(name: str, stroke: str, chip: str) -> str:
    """draw.io 图片样式用的写法：data:image/svg+xml,<base64>（draw.io 的样式里不能出现分号，所以不写 ;base64）。"""
    return "data:image/svg+xml," + base64.b64encode(icon_svg(name, stroke, chip).encode("utf-8")).decode("ascii")


def path_commands(d: str) -> List[Tuple[str, List[Tuple[float, float]]]]:
    """把只含 M L C Z 的路径拆成 [(命令, [点…])]。"""
    out: List[Tuple[str, List[Tuple[float, float]]]] = []
    for cmd, args in re.findall(r"([MLCZ])([^MLCZ]*)", d):
        nums = [float(v) for v in re.findall(r"-?\d+(?:\.\d+)?", args)]
        pts = list(zip(nums[0::2], nums[1::2]))
        out.append((cmd, pts))
    return out


def icon_custgeom(name: str) -> str:
    """PowerPoint 的自定义几何（a:custGeom），坐标放大 100 倍取整；只描边不填充。"""
    parts = []
    for cmd, pts in path_commands(ICONS[name]):
        p = "".join(f'<a:pt x="{int(round(x * 100))}" y="{int(round(y * 100))}"/>' for x, y in pts)
        if cmd == "M":
            parts.append(f"<a:moveTo>{p}</a:moveTo>")
        elif cmd == "L":
            parts.append(f"<a:lnTo>{p}</a:lnTo>")
        elif cmd == "C":
            parts.append(f"<a:cubicBezTo>{p}</a:cubicBezTo>")
        else:
            parts.append("<a:close/>")
    return ('<a:custGeom><a:avLst/><a:gdLst/><a:ahLst/><a:cxnLst/><a:rect l="0" t="0" r="r" b="b"/>'
            f'<a:pathLst><a:path w="2400" h="2400" fill="none">{"".join(parts)}</a:path></a:pathLst></a:custGeom>')
