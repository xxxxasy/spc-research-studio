"""测试用：界面线条图标（24×24 画布）的几何包围盒。

只依赖标准库：解析 path（含相对坐标、弧线、贝塞尔曲线）、circle、rect、ellipse、line，
以及最外层的 <g transform="translate(dx dy)">；包围盒按描边宽度向外扩一半。
test_ui_alignment.py 用它检查每个图标在画布里是否居中。"""
import math, re

def _arc_pts(x1, y1, rx, ry, phi, fa, fs, x2, y2, n=24):
    if rx == 0 or ry == 0:
        return [(x2, y2)]
    phi = math.radians(phi); c, s = math.cos(phi), math.sin(phi)
    dx, dy = (x1 - x2) / 2, (y1 - y2) / 2
    x1p, y1p = c * dx + s * dy, -s * dx + c * dy
    rx, ry = abs(rx), abs(ry)
    lam = x1p ** 2 / rx ** 2 + y1p ** 2 / ry ** 2
    if lam > 1:
        rx *= math.sqrt(lam); ry *= math.sqrt(lam)
    num = rx * rx * ry * ry - rx * rx * y1p * y1p - ry * ry * x1p * x1p
    den = rx * rx * y1p * y1p + ry * ry * x1p * x1p
    co = math.sqrt(max(0, num / den)) if den else 0
    if fa == fs: co = -co
    cxp, cyp = co * rx * y1p / ry, -co * ry * x1p / rx
    cx, cy = c * cxp - s * cyp + (x1 + x2) / 2, s * cxp + c * cyp + (y1 + y2) / 2
    ang = lambda ux, uy, vx, vy: math.atan2(ux * vy - uy * vx, ux * vx + uy * vy)
    t1 = ang(1, 0, (x1p - cxp) / rx, (y1p - cyp) / ry)
    dt = ang((x1p - cxp) / rx, (y1p - cyp) / ry, (-x1p - cxp) / rx, (-y1p - cyp) / ry)
    if not fs and dt > 0: dt -= 2 * math.pi
    if fs and dt < 0: dt += 2 * math.pi
    out = []
    for i in range(1, n + 1):
        t = t1 + dt * i / n
        out.append((cx + rx * math.cos(t) * c - ry * math.sin(t) * s, cy + rx * math.cos(t) * s + ry * math.sin(t) * c))
    return out

_NUM = re.compile(r"\s*,?\s*(-?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)")
_FLAG = re.compile(r"\s*,?\s*([01])")
_CMD = re.compile(r"\s*([MmLlHhVvCcSsQqTtAaZz])")

def path_points(d):
    pts, pos, cmd = [], 0, None
    x = y = sx = sy = 0.0; lc = None
    def num(flag=False):
        nonlocal pos
        m = (_FLAG if flag else _NUM).match(d, pos)
        if not m: raise ValueError(f"bad path at {pos}: {d[pos:pos+12]!r}")
        pos = m.end(); return float(m.group(1))
    while True:
        rest = d[pos:].strip()
        if not rest: break
        m = _CMD.match(d, pos)
        if m:
            cmd = m.group(1); pos = m.end()
            if cmd in "Zz":
                x, y = sx, sy; pts.append((x, y)); continue
        rel = cmd.islower(); C = cmd.upper()
        ox, oy = (x, y) if rel else (0, 0)
        if C == "M":
            x, y = ox + num(), oy + num(); sx, sy = x, y; pts.append((x, y)); cmd = "l" if rel else "L"
        elif C == "L":
            x, y = ox + num(), oy + num(); pts.append((x, y))
        elif C == "H":
            x = (x if rel else 0) + num(); pts.append((x, y))
        elif C == "V":
            y = (y if rel else 0) + num(); pts.append((x, y))
        elif C in "CSQT":
            k = {"C": 3, "S": 2, "Q": 2, "T": 1}[C]
            ctrl = [(ox + num(), oy + num()) for _ in range(k)]
            p0 = (x, y)
            if C == "C": c1, c2, p3 = ctrl
            elif C == "S": c1 = (2 * x - lc[0], 2 * y - lc[1]) if lc else p0; c2, p3 = ctrl
            elif C == "Q":
                q, p3 = ctrl
                c1 = (p0[0] + 2 / 3 * (q[0] - p0[0]), p0[1] + 2 / 3 * (q[1] - p0[1]))
                c2 = (p3[0] + 2 / 3 * (q[0] - p3[0]), p3[1] + 2 / 3 * (q[1] - p3[1]))
            else: p3 = ctrl[0]; c1 = c2 = p0
            for t in [j / 24 for j in range(1, 25)]:
                u = 1 - t
                pts.append((u ** 3 * p0[0] + 3 * u * u * t * c1[0] + 3 * u * t * t * c2[0] + t ** 3 * p3[0],
                            u ** 3 * p0[1] + 3 * u * u * t * c1[1] + 3 * u * t * t * c2[1] + t ** 3 * p3[1]))
            lc = c2; x, y = p3; continue
        elif C == "A":
            rx, ry, ph = num(), num(), num()
            fa, fs = num(True), num(True)
            nx, ny = ox + num(), oy + num()
            pts.extend(_arc_pts(x, y, rx, ry, ph, int(fa), int(fs), nx, ny)); x, y = nx, ny
        lc = None
    return pts

def attrs(tag):
    return {k: v for k, v in re.findall(r'([\w-]+)="([^"]*)"', tag)}

def shape_points(svgbody):
    pts = []
    for m in re.finditer(r"<(path|circle|rect|ellipse|line|polyline|polygon)\b([^>]*)/?>", svgbody):
        t, a = m.group(1), attrs(m.group(2))
        f = lambda k, dflt=0.0: float(a.get(k, dflt))
        if t == "path": pts += path_points(a.get("d", ""))
        elif t == "circle": pts += [(f("cx") - f("r"), f("cy") - f("r")), (f("cx") + f("r"), f("cy") + f("r"))]
        elif t == "ellipse": pts += [(f("cx") - f("rx"), f("cy") - f("ry")), (f("cx") + f("rx"), f("cy") + f("ry"))]
        elif t == "rect": pts += [(f("x"), f("y")), (f("x") + f("width"), f("y") + f("height"))]
        elif t == "line": pts += [(f("x1"), f("y1")), (f("x2"), f("y2"))]
    return pts

_G = re.compile(r'^\s*<g transform="translate\(\s*(-?[\d.]+)[\s,]+(-?[\d.]+)\s*\)">(.*)</g>\s*$', re.S)


def bbox(svgbody, stroke=1.8):
    dx = dy = 0.0
    m = _G.match(svgbody)
    if m:
        dx, dy, svgbody = float(m.group(1)), float(m.group(2)), m.group(3)
    pts = [(x + dx, y + dy) for x, y in shape_points(svgbody)]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    h = stroke / 2
    return (min(xs) - h, min(ys) - h, max(xs) + h, max(ys) + h)
