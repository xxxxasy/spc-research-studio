"""生成 SPC 科研控制台的程序图标：绿色圆角方块上画一张小控制图（中心线、上下控制限、折线，最后一点越过上限）。

PNG/ICO 编码只用 Python 标准库（zlib + struct）；画图用 numpy（控制台本来就依赖它）。

    python3 desktop/make_icon.py --iconset 输出目录/AppIcon.iconset   # macOS：再用 iconutil 转成 .icns
    python3 desktop/make_icon.py --ico 输出目录/spc-console.ico        # Windows 快捷方式图标
    python3 desktop/make_icon.py --png icon.png --size 512             # 单张 PNG
"""
from __future__ import annotations

import argparse
import struct
import zlib
from pathlib import Path
from typing import Iterable, List, Tuple

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"

# macOS .iconset 需要的文件名和像素尺寸
ICONSET = [("icon_16x16.png", 16), ("icon_16x16@2x.png", 32), ("icon_32x32.png", 32),
           ("icon_32x32@2x.png", 64), ("icon_128x128.png", 128), ("icon_128x128@2x.png", 256),
           ("icon_256x256.png", 256), ("icon_256x256@2x.png", 512), ("icon_512x512.png", 512),
           ("icon_512x512@2x.png", 1024)]
ICO_SIZES = (16, 24, 32, 48, 64, 128, 256)


# ---------------------------------------------------------------------------- PNG / ICO 编码（只用标准库）
def _chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)


def png_bytes(width: int, height: int, rgba: bytes) -> bytes:
    """把 RGBA 像素（每像素 4 字节，逐行从上到下）编码成 PNG。"""
    if width <= 0 or height <= 0 or len(rgba) != width * height * 4:
        raise ValueError("像素数据的长度与宽高不符")
    stride = width * 4
    raw = b"".join(b"\x00" + rgba[y * stride:(y + 1) * stride] for y in range(height))   # 每行滤波方式 0
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)   # 8 位 RGBA
    return PNG_SIGNATURE + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", zlib.compress(raw, 9)) + _chunk(b"IEND", b"")


def write_png(path, width: int, height: int, rgba: bytes) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(png_bytes(width, height, rgba))
    return path


def ico_bytes(images: Iterable[Tuple[int, bytes]]) -> bytes:
    """把若干 (尺寸, PNG 字节) 打包成 .ico（Windows Vista 起支持内嵌 PNG）。"""
    images = list(images)
    head = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    entries, blobs = b"", b""
    for size, data in images:
        entries += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(data), offset)
        blobs += data
        offset += len(data)
    return head + entries + blobs


# ---------------------------------------------------------------------------- 画图标（numpy）
def _mix(top, bottom, t):
    import numpy as np
    return np.stack([top[i] + (bottom[i] - top[i]) * t for i in range(3)], axis=-1)


def render_icon(size: int) -> bytes:
    """画一张 size×size 的图标，返回 RGBA 字节。坐标用 0–1 的比例，抗锯齿按像素距离算。"""
    import numpy as np

    px = 1.0 / size
    c = (np.arange(size) + 0.5) * px
    u, v = np.meshgrid(c, c)                      # u 向右，v 向下
    img = np.zeros((size, size, 3))
    alpha = np.zeros((size, size))

    def cover(dist, half_width=0.0, min_px=0.0):
        """距离场 → 覆盖率（边缘 1 像素过渡）。"""
        hw = max(half_width, min_px * px)
        return np.clip((hw - dist) / px + 0.5, 0.0, 1.0)

    def paint(color, cov, a=1.0):
        nonlocal img, alpha
        k = (cov * a)[..., None]
        col = np.asarray(color, dtype=float) / 255.0
        col = col if col.ndim == 3 else col.reshape(1, 1, 3)
        img = img * (1 - k) + col * k
        alpha[:] = alpha + (1 - alpha) * k[..., 0]

    # 1. 圆角方块（按 macOS 图标网格：四周留白约 10%），竖向渐变的绿色
    m, r = 100 / 1024, 185 / 1024
    half = 0.5 - m
    qx, qy = np.abs(u - 0.5) - (half - r), np.abs(v - 0.5) - (half - r)
    box = np.hypot(np.maximum(qx, 0), np.maximum(qy, 0)) + np.minimum(np.maximum(qx, qy), 0) - r
    inside = cover(box)
    t = np.clip((v - m) / (1 - 2 * m), 0, 1)
    paint(_mix((52, 178, 112), (20, 112, 74), t), inside)

    def seg_dist(ax, ay, bx, by):
        dx, dy = bx - ax, by - ay
        h = np.clip(((u - ax) * dx + (v - ay) * dy) / (dx * dx + dy * dy), 0, 1)
        return np.hypot(u - ax - h * dx, v - ay - h * dy)

    x0, x1 = 0.22, 0.80
    # 2. 中心线（实线）和上下控制限（虚线）
    paint((255, 255, 255), cover(seg_dist(x0, 0.56, x1, 0.56), 0.009, 0.5) * inside, 0.55)
    dash = (np.sin((u - x0) * 2 * np.pi / 0.06) > -0.2) if size >= 48 else np.ones_like(u, bool)
    for y in (0.34, 0.76):
        paint((255, 255, 255), cover(seg_dist(x0, y, x1, y), 0.008, 0.5) * inside * dash, 0.45)

    # 3. 观测值折线，最后一点越过上控制限（报警）
    ys = [0.60, 0.50, 0.63, 0.47, 0.57, 0.44, 0.26]
    xs = [x0 + (x1 - x0) * i / (len(ys) - 1) for i in range(len(ys))]
    line = np.full((size, size), np.inf)
    for i in range(len(ys) - 1):
        line = np.minimum(line, seg_dist(xs[i], ys[i], xs[i + 1], ys[i + 1]))
    paint((255, 255, 255), cover(line, 0.016, 0.7) * inside)
    if size >= 32:
        for x, y in zip(xs[:-1], ys[:-1]):
            paint((255, 255, 255), cover(np.hypot(u - x, v - y), 0.030))
    ax_, ay_ = xs[-1], ys[-1]
    d_last = np.hypot(u - ax_, v - ay_)
    paint((255, 255, 255), cover(d_last, 0.052, 1.5))
    paint((232, 72, 72), cover(d_last, 0.036, 1.0))

    img = img / np.maximum(alpha, 1e-6)[..., None]   # 上面按预乘透明度叠加，这里还原成普通 RGBA
    rgba = np.concatenate([img, alpha[..., None]], axis=-1)
    return (np.clip(rgba, 0, 1) * 255 + 0.5).astype(np.uint8).tobytes()


def icon_png(size: int) -> bytes:
    return png_bytes(size, size, render_icon(size))


def write_iconset(folder) -> List[Path]:
    """写出 macOS 的 AppIcon.iconset（10 张 PNG），之后用 `iconutil -c icns` 转换。"""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    cache = {}
    out = []
    for name, size in ICONSET:
        if size not in cache:
            cache[size] = icon_png(size)
        p = folder / name
        p.write_bytes(cache[size])
        out.append(p)
    return out


def write_ico(path, sizes: Iterable[int] = ICO_SIZES) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(ico_bytes((s, icon_png(s)) for s in sizes))
    return path


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="生成 SPC 科研控制台的图标")
    ap.add_argument("--iconset", help="写出 macOS .iconset 文件夹")
    ap.add_argument("--ico", help="写出 Windows .ico 文件")
    ap.add_argument("--png", help="写出单张 PNG")
    ap.add_argument("--size", type=int, default=512, help="--png 的边长（像素）")
    args = ap.parse_args(argv)
    if not (args.iconset or args.ico or args.png):
        ap.error("请至少指定 --iconset、--ico 或 --png 之一")
    if args.iconset:
        print(f"图标集：{write_iconset(args.iconset)[0].parent}")
    if args.ico:
        print(f"Windows 图标：{write_ico(args.ico)}")
    if args.png:
        print(f"PNG：{write_png(args.png, args.size, args.size, render_icon(args.size))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
