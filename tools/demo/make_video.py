"""把录制脚本按时间戳截下的帧（frames.json + frames/*.jpg）合成一段真实节奏的 MP4。

用法：python tools/demo/make_video.py <录制输出目录> <输出.mp4> [--crf 18] [--fps 10] [--scale 1600]
每一帧显示到下一帧的时间戳为止，所以视频的节奏和真实操作一致；之后再用 compose_final.py 加速等待段。
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("out")
    ap.add_argument("--crf", type=int, default=18)
    ap.add_argument("--fps", type=int, default=10)
    ap.add_argument("--scale", type=int, default=0, help="输出宽度（像素），0 表示不缩放")
    ap.add_argument("--preset", default="veryfast")
    a = ap.parse_args()
    src = Path(a.src)
    meta = json.loads((src / "frames.json").read_text(encoding="utf-8"))
    frames = meta["frames"]
    if not frames:
        print("没有帧")
        return 1
    lst = src / "concat.txt"
    lines = []
    for i, f in enumerate(frames):
        nxt = frames[i + 1]["t"] if i + 1 < len(frames) else f["t"] + 1.0 / meta.get("fps", 5)
        dur = max(0.02, nxt - f["t"])
        lines.append(f"file 'frames/{f['file']}'\nduration {dur:.4f}\n")
    lines.append(f"file 'frames/{frames[-1]['file']}'\n")
    lst.write_text("".join(lines), encoding="utf-8")
    vf = [f"fps={a.fps}"]
    if a.scale:
        vf.append(f"scale={a.scale}:-2:flags=lanczos")
    vf.append("format=yuv420p")
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst),
           "-vf", ",".join(vf), "-c:v", "libx264", "-preset", a.preset, "-crf", str(a.crf),
           "-movflags", "+faststart", a.out]
    print(" ".join(cmd))
    r = subprocess.run(cmd)
    if r.returncode == 0:
        print(f"共 {len(frames)} 帧，时长约 {frames[-1]['t']:.1f} 秒 → {a.out}")
    return r.returncode


if __name__ == "__main__":
    sys.exit(main())
