"""流程图 / 技术路线图共用的配色主题、图标和排版尺寸（Python 端）。

数据只有一份：写在 ``static/diagstyle.js`` 里两个注释标记之间的 JSON（网页直接用）。这里读取同一份 JSON，
供 roadmap.py 导出 draw.io / PowerPoint、diagram.py 排版时使用，保证导出的文件和屏幕上的颜色、图标一致。

``static`` 文件夹不一定在：在线演示把程序包单独打包，网页文件由静态网站提供，包里没有 diagstyle.js。
所以这里还带了一份同样的数据（``_EMBEDDED``）作后备；测试检查两份完全一致（改主题时两处一起改，
可以运行 ``python -m spc_lab.studio.diagstyle`` 重新生成这份副本）。只用标准库。
"""
from __future__ import annotations

import base64
import json
import math
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

_SRC = Path(__file__).resolve().parent / "static" / "diagstyle.js"
_HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")
_MARK = re.compile(r"/\*DIAGSTYLE-JSON-BEGIN\*/(.*?)/\*DIAGSTYLE-JSON-END\*/", re.S)

# diagstyle.js 里那份 JSON 的副本（紧凑写法、键已排序）
_EMBEDDED = (
    '{"default":"academic","icons":{"bell":{"d":"M6.5,16.5 L6.5,11 C6.5,7.6 8.9,5 12,5 C15.1,5 17.5,7.6 1'
    '7.5,11 L17.5,16.5 L19,18 L5,18 Z M10,20.3 C10.4,21.2 11.1,21.6 12,21.6 C12.9,21.6 13.6,21.2 14,20.3 '
    'M12,3 L12,5","en":"Alarm","zh":"报警"},"bolt":{"d":"M13.5,2.8 L5.8,13.4 L11.5,13.4 L10.5,21.2 L18.2,10'
    '.6 L12.5,10.6 Z","en":"Fault","zh":"故障 / 冲击"},"chart":{"d":"M4,3.5 L4,20 L20.5,20 M7.5,15.5 L11,11.5'
    ' L14,14 L19,7.5","en":"Chart","zh":"图表 / 估计"},"check":{"d":"M3.8,12 C3.8,7.47 7.47,3.8 12,3.8 C16.53'
    ',3.8 20.2,7.47 20.2,12 C20.2,16.53 16.53,20.2 12,20.2 C7.47,20.2 3.8,16.53 3.8,12 Z M8,12.3 L10.8,15'
    ' L16.2,9.3","en":"Check","zh":"完成 / 验证"},"database":{"d":"M5,6 C5,4.56 8.13,3.4 12,3.4 C15.87,3.4 19'
    ',4.56 19,6 C19,7.44 15.87,8.6 12,8.6 C8.13,8.6 5,7.44 5,6 Z M5,6 L5,18 M19,6 L19,18 M5,12 C5,13.44 8'
    '.13,14.6 12,14.6 C15.87,14.6 19,13.44 19,12 M5,18 C5,19.44 8.13,20.6 12,20.6 C15.87,20.6 19,19.44 19'
    ',18","en":"Data","zh":"数据"},"document":{"d":"M6,3.5 L14,3.5 L18.5,8 L18.5,20.5 L6,20.5 Z M14,3.5 L14'
    ',8 L18.5,8 M9,12 L15.5,12 M9,15.5 L15.5,15.5","en":"Document","zh":"文档 / 公式"},"factory":{"d":"M3.5,2'
    '0.5 L3.5,10.5 L8.5,13.5 L8.5,10.5 L13.5,13.5 L13.5,4 L18.5,4 L18.5,20.5 Z M7,17 L9,17 M12,17 L14,17"'
    ',"en":"Factory","zh":"工厂 / 案例"},"flag":{"d":"M6,21 L6,3.5 M6,4.5 L18,4.5 L15.3,8.5 L18,12.5 L6,12.5"'
    ',"en":"Conclusion","zh":"结论"},"flask":{"d":"M9,3.5 L15,3.5 M10.5,3.5 L10.5,9.5 L5.2,18.4 C4.6,19.4 5'
    '.3,20.5 6.4,20.5 L17.6,20.5 C18.7,20.5 19.4,19.4 18.8,18.4 L13.5,9.5 L13.5,3.5 M7.4,14.8 L16.6,14.8"'
    ',"en":"Experiment","zh":"实验"},"gear":{"d":"M5.6,12 C5.6,8.47 8.47,5.6 12,5.6 C15.53,5.6 18.4,8.47 18'
    '.4,12 C18.4,15.53 15.53,18.4 12,18.4 C8.47,18.4 5.6,15.53 5.6,12 Z M9.4,12 C9.4,10.56 10.56,9.4 12,9'
    '.4 C13.44,9.4 14.6,10.56 14.6,12 C14.6,13.44 13.44,14.6 12,14.6 C10.56,14.6 9.4,13.44 9.4,12 Z M12,5'
    '.6 L12,3.1 M16.53,7.47 L18.29,5.71 M18.4,12 L20.9,12 M16.53,16.53 L18.29,18.29 M12,18.4 L12,20.9 M7.'
    '47,16.53 L5.71,18.29 M5.6,12 L3.1,12 M7.47,7.47 L5.71,5.71","en":"Settings","zh":"参数 / 设置"},"layers"'
    ':{"d":"M12,4 L20.5,8.5 L12,13 L3.5,8.5 Z M3.5,12.5 L12,17 L20.5,12.5 M3.5,16.5 L12,21 L20.5,16.5","e'
    'n":"Layers","zh":"对比 / 多方法"},"magnifier":{"d":"M4.2,10.5 C4.2,7.02 7.02,4.2 10.5,4.2 C13.98,4.2 16.8'
    ',7.02 16.8,10.5 C16.8,13.98 13.98,16.8 10.5,16.8 C7.02,16.8 4.2,13.98 4.2,10.5 Z M15.2,15.2 L20.5,20'
    '.5","en":"Analysis","zh":"分析 / 解释"},"network":{"d":"M9.8,5.2 C9.8,3.98 10.78,3 12,3 C13.22,3 14.2,3.'
    '98 14.2,5.2 C14.2,6.42 13.22,7.4 12,7.4 C10.78,7.4 9.8,6.42 9.8,5.2 Z M3,18 C3,16.78 3.98,15.8 5.2,1'
    '5.8 C6.42,15.8 7.4,16.78 7.4,18 C7.4,19.22 6.42,20.2 5.2,20.2 C3.98,20.2 3,19.22 3,18 Z M16.6,18 C16'
    '.6,16.78 17.58,15.8 18.8,15.8 C20.02,15.8 21,16.78 21,18 C21,19.22 20.02,20.2 18.8,20.2 C17.58,20.2 '
    '16.6,19.22 16.6,18 Z M10.9,7.1 L6.3,16.1 M13.1,7.1 L17.7,16.1 M7.4,18 L16.6,18","en":"Network","zh":'
    '"网络 / 因果"},"sigma":{"d":"M17.5,5 L6.5,5 L12.5,12 L6.5,19 L17.5,19","en":"Statistic","zh":"统计量"},"tar'
    'get":{"d":"M3.8,12 C3.8,7.47 7.47,3.8 12,3.8 C16.53,3.8 20.2,7.47 20.2,12 C20.2,16.53 16.53,20.2 12,'
    '20.2 C7.47,20.2 3.8,16.53 3.8,12 Z M7.4,12 C7.4,9.46 9.46,7.4 12,7.4 C14.54,7.4 16.6,9.46 16.6,12 C1'
    '6.6,14.54 14.54,16.6 12,16.6 C9.46,16.6 7.4,14.54 7.4,12 Z M10.8,12 C10.8,11.34 11.34,10.8 12,10.8 C'
    '12.66,10.8 13.2,11.34 13.2,12 C13.2,12.66 12.66,13.2 12,13.2 C11.34,13.2 10.8,12.66 10.8,12 Z","en":'
    '"Target","zh":"校准 / 目标"}},"metrics":{"accent_w":1.6,"badge_r":9,"edge_w":1.3,"icon_box":24,"icon_spa'
    'ce":30,"lane_radius":12,"legend_gap":20,"legend_h":30,"legend_px":11.5,"legend_sw":16,"node_radius":'
    '10,"node_w":1.1,"step_r":8,"subtitle_h":20,"subtitle_px":12.5,"title_h":30,"title_px":19},"themes":{'
    '"academic":{"accent":"#3A6BB5","accent_soft":"#EAF1FB","body":"#4A5468","edge":"#6B7588","ink":"#1D2'
    '433","lane":{"accent":["#EEF3FB","#3A6BB5"],"blue":["#F3F6FB","#5B7DB8"],"gray":["#F5F6F8","#7D8696"'
    '],"green":["#F1F7F4","#5B9A80"],"orange":["#FBF6EF","#C38A4D"],"purple":["#F5F3FA","#8478B4"],"red":'
    '["#FBF3F2","#B86862"],"teal":["#EFF6F7","#4C96A0"],"white":["#FFFFFF","#9AA4B4"]},"muted":"#7F899B",'
    '"name":"学术蓝","name_en":"Academic blue","node":{"accent":["#EAF1FB","#3A6BB5"],"blue":["#EDF2FA","#7C'
    '9ACB"],"gray":["#F1F3F6","#9AA3B2"],"green":["#ECF5F0","#7AAE98"],"orange":["#FBF1E5","#D09D67"],"pu'
    'rple":["#F1EFF8","#9D93C6"],"red":["#FAEDEC","#C98480"],"teal":["#E9F4F5","#73AEB6"],"white":["#FFFF'
    'FF","#C9D1DE"]},"phase":["#E9EEF6","#2D4B7C"],"shadow":true},"classic":{"accent":"#2E7D57","accent_s'
    'oft":"#E8F3EC","body":"#3D4943","edge":"#5F6B66","ink":"#1F2A24","lane":{"accent":["#F5FAF6","#2E7D5'
    '7"],"blue":["#F6F9FD","#3A6EA5"],"gray":["#F8F9F8","#5F6B66"],"green":["#F5FAF6","#2E7D57"],"orange"'
    ':["#FEF9F2","#C27C1A"],"purple":["#F9F6FC","#7E57A8"],"red":["#FDF7F6","#B8433A"],"teal":["#F4FAFA",'
    '"#2A8C88"],"white":["#FFFFFF","#33413A"]},"muted":"#66736B","name":"经典绿（旧版配色）","name_en":"Classic gr'
    'een (previous colors)","node":{"accent":["#E8F3EC","#2E7D57"],"blue":["#EAF1FA","#3A6EA5"],"gray":["'
    '#F1F3F2","#5F6B66"],"green":["#E8F3EC","#2E7D57"],"orange":["#FDF1E3","#C27C1A"],"purple":["#F2ECF8"'
    ',"#7E57A8"],"red":["#FBECEA","#B8433A"],"teal":["#E6F4F3","#2A8C88"],"white":["#FFFFFF","#33413A"]},'
    '"phase":["#E8F1EB","#1F4D36"],"shadow":true},"nature":{"accent":"#2E7D6B","accent_soft":"#E7F2EE","b'
    'ody":"#4B5550","edge":"#6C7570","ink":"#1E2622","lane":{"accent":["#EDF5F2","#2E7D6B"],"blue":["#F3F'
    '6F7","#64808F"],"gray":["#F5F5F4","#7C837E"],"green":["#F1F6F3","#5C8C74"],"orange":["#F8F5EE","#A88'
    '858"],"purple":["#F5F4F7","#857E99"],"red":["#F8F2F1","#A6716C"],"teal":["#EEF5F4","#4C8A82"],"white'
    '":["#FFFFFF","#A9B1AC"]},"muted":"#7E8883","name":"Nature 灰绿","name_en":"Nature grey-green","node":{'
    '"accent":["#E7F2EE","#2E7D6B"],"blue":["#EEF3F5","#8CA3AF"],"gray":["#F2F3F2","#A2A9A4"],"green":["#'
    'ECF3EE","#86A895"],"orange":["#F6F1E7","#BFA57E"],"purple":["#F1F0F4","#A39DB4"],"red":["#F5ECEB","#'
    'BE9490"],"teal":["#E9F2F1","#7FAAA4"],"white":["#FFFFFF","#C7CEC9"]},"phase":["#E8EEEB","#2F4A40"],"'
    'shadow":false},"warm":{"accent":"#D2602A","accent_soft":"#FCEEE5","body":"#5A514A","edge":"#7A716A",'
    '"ink":"#2A2420","lane":{"accent":["#FDF1EA","#D2602A"],"blue":["#F4F6F8","#6B7D96"],"gray":["#F6F5F3'
    '","#888179"],"green":["#F3F6F2","#768F70"],"orange":["#FCF5EE","#C9824A"],"purple":["#F6F3F6","#927A'
    '90"],"red":["#FBF2EF","#C46F5C"],"teal":["#F0F6F5","#679590"],"white":["#FFFFFF","#B9B1A8"]},"muted"'
    ':"#8C837B","name":"暖色强调","name_en":"Warm accent","node":{"accent":["#FCEEE5","#D2602A"],"blue":["#EF'
    'F2F6","#97A6BB"],"gray":["#F3F2F0","#AFA89F"],"green":["#EFF4EE","#9DB098"],"orange":["#FBF0E5","#D9'
    'A87F"],"purple":["#F3EFF3","#B3A1B1"],"red":["#FAEDE9","#D39A8C"],"teal":["#ECF4F3","#94B6B2"],"whit'
    'e":["#FFFFFF","#D6CEC5"]},"phase":["#F6EEE8","#7A3B1C"],"shadow":true}},"version":1}'
)


def _from_js(path: Path = _SRC) -> Optional[Dict[str, Any]]:
    try:
        m = _MARK.search(path.read_text(encoding="utf-8"))
        return json.loads(m.group(1)) if m else None
    except (OSError, ValueError):
        return None


def _load() -> Tuple[Dict[str, Any], str]:
    data = _from_js()
    if data and isinstance(data.get("themes"), dict) and data.get("default") in data["themes"]:
        return data, "static/diagstyle.js"
    return json.loads(_EMBEDDED), "embedded"


DATA, SOURCE = _load()

THEMES: Dict[str, Dict[str, Any]] = DATA["themes"]
DEFAULT = DATA["default"]
METRICS: Dict[str, float] = DATA["metrics"]
ICONS: Dict[str, str] = {k: v["d"] for k, v in DATA["icons"].items()}
ICON_NAMES: Dict[str, Tuple[str, str]] = {k: (v["zh"], v["en"]) for k, v in DATA["icons"].items()}
ICON_SHAPES = ("rect", "round", "stadium", "io")
COLOR_KEYS = ("blue", "green", "orange", "purple", "red", "teal", "gray", "white", "accent")


def find_theme(tid: Any) -> Optional[str]:
    """按编号或中英文名（如“Nature 灰绿”“学术蓝”“classic”）找主题；找不到返回 None。"""
    if isinstance(tid, str):
        t = tid.strip()
        if t in THEMES:
            return t
        low = re.sub(r"\s+", "", t).lower()
        for k, v in THEMES.items():
            names = {k, re.sub(r"\s+", "", v["name"]).lower(), re.sub(r"\s+", "", v["name_en"]).lower()}
            names |= {re.sub(r"[（(].*$", "", n) for n in names}
            if low in names:
                return k
    return None


def theme_id(tid: Any) -> str:
    """主题编号；不认识的换成默认主题。"""
    return find_theme(tid) or DEFAULT


def theme(tid: Any) -> Dict[str, Any]:
    return THEMES[theme_id(tid)]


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


def lane_border(phase: str) -> str:
    """阶段面板的虚线细框颜色（与 diagstyle.js 的 laneBorder 一致）。"""
    return mix(phase, "#FFFFFF", 0.55)


def cw(ch: str) -> float:
    """字宽估算：汉字等宽字符 1 个字号宽，空格 0.3，其他 0.56（与 diagstyle.js 的 cw 一致）。"""
    if ch == " ":
        return 0.3
    c = ord(ch)
    wide = (0x1100 <= c <= 0x115F or (0x2E80 <= c <= 0xA4CF and c != 0x303F) or 0xAC00 <= c <= 0xD7A3 or 0xF900 <= c <= 0xFAFF
            or 0xFE30 <= c <= 0xFE4F or 0xFF00 <= c <= 0xFF60 or 0xFFE0 <= c <= 0xFFE6 or 0x20000 <= c <= 0x3FFFD)
    return 1.0 if wide else 0.56


def text_width(s: str, px: float) -> float:
    return sum(cw(c) for c in (s or "")) * px


def title_height(title: str, subtitle: str) -> float:
    """图标题和副标题占的高度（与 diagstyle.js 的 titleHeight 一致）。"""
    return ((METRICS["title_h"] if title else 0) + (METRICS["subtitle_h"] if subtitle else 0) + (8 if title or subtitle else 0))


LEGEND_KINDS = ("node", "edge", "dashed", "thick")


def legend_items(items: Any, tid: Any) -> List[Dict[str, Any]]:
    """清理图例条目：[{kind, key, label}]，节点类带上主题颜色（与 diagstyle.js 的 legendItems 一致）。"""
    out = []
    th = theme(tid)
    for it in (items if isinstance(items, list) else [])[:20]:
        if not isinstance(it, dict):
            continue
        label = re.sub(r"[\x00-\x1f\x7f]", "", str(it.get("label") or "")).strip()[:40]
        if not label:
            continue
        kind = it.get("kind") if it.get("kind") in LEGEND_KINDS else "node"
        key = it.get("key") or it.get("color") or "white"
        key = key if isinstance(key, str) else "white"
        d = {"kind": kind, "label": label, "key": key}
        if kind == "node":
            if key not in th["node"] and _HEX.match(str(it.get("fill") or "")) and _HEX.match(str(it.get("stroke") or "")):
                d["fill"], d["stroke"] = it["fill"], it["stroke"]
            else:
                d["key"] = key if key in th["node"] else "white"
                d["fill"], d["stroke"] = th["node"][d["key"]]
        out.append(d)
        if len(out) >= 8:
            break
    return out


def legend_item_width(it: Dict[str, Any]) -> float:
    return METRICS["legend_sw"] + 6 + text_width(it["label"], METRICS["legend_px"])


def legend_size(items: List[Dict[str, Any]]) -> Tuple[float, float]:
    if not items:
        return 0.0, 0.0
    w = sum(legend_item_width(it) for it in items) + METRICS["legend_gap"] * (len(items) - 1)
    return w, float(METRICS["legend_h"])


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


def embedded_source() -> str:
    """按 diagstyle.js 的数据重新生成 _EMBEDDED 那一段（改了主题以后运行本模块，把输出贴回去）。"""
    data = _from_js()
    if data is None:
        raise SystemExit("读不到 static/diagstyle.js")
    compact = json.dumps(data, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    return "_EMBEDDED = (\n" + "\n".join("    " + repr(compact[i:i + 100]) for i in range(0, len(compact), 100)) + "\n)\n"


if __name__ == "__main__":
    print(embedded_source())
