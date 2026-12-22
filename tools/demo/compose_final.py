"""把录制结果合成最终的演示视频：按时间戳保持真实节奏，只把“等计算结果”的长等待段加速。

用法：python tools/demo/compose_final.py <录制结果目录（含 frames/、frames.json、events.json）> <输出目录>
       [--speed 4] [--min-wait 4] [--keep 1.2]
输出：
  演示视频.mp4        原始分辨率（约 1600×1000），H.264 / yuv420p
  演示视频-小.mp4     1280 宽，体积更小
  timeline.json       每条字幕、每张截图在最终视频里的时间点（写讲稿用）
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path


def build_map(events, speed, min_wait, keep):
    """返回 (段列表, 映射函数)：等待段 [a, b] 里除了开头和结尾各 keep 秒，中间按 speed 倍加速。"""
    segs = []
    start = None
    for e in events:
        if e["kind"] == "waitStart":
            start = e.get("vt")
        elif e["kind"] == "waitEnd" and start is not None:
            a, b = start + keep, e.get("vt", start) - keep
            if b - a >= min_wait:
                segs.append((a, b))
            start = None
    segs.sort()

    def f(t):
        out = t
        for a, b in segs:
            if t <= a:
                break
            cut = min(t, b) - a
            out -= cut * (1 - 1 / speed)
        return out
    return segs, f


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("out")
    ap.add_argument("--speed", type=float, default=4.0)
    ap.add_argument("--min-wait", type=float, default=4.0)
    ap.add_argument("--keep", type=float, default=1.2)
    ap.add_argument("--fps", type=int, default=10)
    a = ap.parse_args()
    src, out = Path(a.src), Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    frames = json.loads((src / "frames.json").read_text(encoding="utf-8"))["frames"]
    events = json.loads((src / "events.json").read_text(encoding="utf-8"))
    segs, f = build_map(events, a.speed, a.min_wait, a.keep)
    times = [f(fr["t"]) for fr in frames]
    if (src / "frames").is_dir():
        # 有帧序列：每帧显示到下一帧的（映射后）时间戳
        lst = src / "concat_final.txt"
        lines = []
        for i, fr in enumerate(frames):
            nxt = times[i + 1] if i + 1 < len(frames) else times[i] + 0.2
            lines.append(f"file 'frames/{fr['file']}'\nduration {max(0.02, nxt - times[i]):.4f}\n")
        lines.append(f"file 'frames/{frames[-1]['file']}'\n")
        lst.write_text("".join(lines), encoding="utf-8")
        inp, pre = ["-f", "concat", "-safe", "0", "-i", str(lst)], ""
    else:
        # 只有真实节奏的 master.mp4：用 setpts 按同一映射改时间戳（等待段中间加速），再按 fps 重采样
        k = 1 - 1 / a.speed
        expr = "T" + "".join(f"-{k:.6f}*clip(T-{x0:.3f},0,{x1 - x0:.3f})" for x0, x1 in segs)
        inp, pre = ["-i", str(src / "master.mp4")], f"setpts='({expr})/TB',"

    def enc(name, width, crf):
        vf = pre + f"fps={a.fps}" + (f",scale={width}:-2:flags=lanczos" if width else "") + ",format=yuv420p"
        cmd = ["ffmpeg", "-y", "-loglevel", "error", *inp, "-an", "-vf", vf,
               "-c:v", "libx264", "-preset", "slow", "-crf", str(crf), "-tune", "stillimage",
               "-movflags", "+faststart", str(out / name)]
        print(" ".join(cmd))
        subprocess.run(cmd, check=True)
        print(name, round((out / name).stat().st_size / 1e6, 1), "MB")

    enc("演示视频.mp4", 0, 22)
    enc("演示视频-小.mp4", 1280, 27)
    tl = {"duration_real": frames[-1]["t"], "duration_final": times[-1], "sped_segments": segs,
          "captions": [{"t": round(f(e["vt"]), 1), "step": e.get("step"), "text": e.get("text")} for e in events if e["kind"] == "caption"],
          "shots": [{"t": round(f(e["vt"]), 1), "file": e.get("file")} for e in events if e["kind"] == "shot"]}
    (out / "timeline.json").write_text(json.dumps(tl, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"真实时长 {frames[-1]['t']:.1f} 秒 → 成片 {times[-1]:.1f} 秒；加速了 {len(segs)} 段等待")
    return 0


if __name__ == "__main__":
    sys.exit(main())
