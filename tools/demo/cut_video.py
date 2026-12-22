"""剪辑录好的原始节奏视频：去掉不需要的片段，前后加片头片尾，输出两个清晰度，并写出字幕/截图在成片里的时间点。

用法：
  python tools/demo/cut_video.py <录制结果目录（含 master.mp4、events.json）> <输出目录> \
      --keep "0-147.1,155.3-278.5,348.6-end" [--title "…"] [--subtitle "…"] [--outro "…"]
输出：演示视频.mp4（原始分辨率）、演示视频-小.mp4（1280 宽）、timeline.json
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

FONT = "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc"


def probe_duration(p: Path) -> float:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(p)],
                       capture_output=True, text=True, check=True)
    return float(r.stdout.strip())


def esc(s: str) -> str:
    return s.replace("\\", "\\\\").replace(":", "\\:").replace("'", "\u2019").replace("%", "\\%")


def card(lines, dur, size, out: Path):
    """深绿底色的文字卡片（片头 / 片尾）。lines = [(文字, 字号, y 相对位置)]"""
    w, h = size
    dt = ",".join(f"drawtext=fontfile={FONT}:text='{esc(t)}':fontcolor=white:fontsize={fs}:x=(w-text_w)/2:y=h*{y}-text_h/2"
                  for t, fs, y in lines)
    vf = f"{dt},fade=t=in:st=0:d=0.4,fade=t=out:st={dur - 0.4}:d=0.4,format=yuv420p"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"color=c=0x1f4d3f:s={w}x{h}:r=10:d={dur}",
                    "-vf", vf, "-c:v", "libx264", "-preset", "slow", "-crf", "16", str(out)], check=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("out")
    ap.add_argument("--keep", required=True)
    ap.add_argument("--title", default="SPC 科研控制台 · 项目演示")
    ap.add_argument("--subtitle", default="项目开始 → 统计量设计 → 数据设计 → 模拟仿真 → 实证分析 → 项目导出")
    ap.add_argument("--outro", default="全部在本机运行 · 数据不出电脑 · 结果可复现")
    ap.add_argument("--card", type=float, default=3.5)
    a = ap.parse_args()
    src, out = Path(a.src), Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    master = src / "master.mp4"
    total = probe_duration(master)
    keeps = []
    for part in a.keep.split(","):
        x, y = part.split("-")
        keeps.append((float(x), total if y == "end" else float(y)))
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                        "-of", "csv=p=0", str(master)], capture_output=True, text=True, check=True)
    w, h = map(int, r.stdout.strip().split(",")[:2])
    tmp = out / "_tmp"
    tmp.mkdir(exist_ok=True)
    card([(a.title, 64, 0.42), (a.subtitle, 30, 0.56)], a.card, (w, h), tmp / "intro.mp4")
    card([("谢谢观看", 64, 0.42), (a.outro, 30, 0.56)], a.card, (w, h), tmp / "outro.mp4")
    # 剪出保留段（重新编码，切点精确到帧）
    parts = [tmp / "intro.mp4"]
    for i, (x, y) in enumerate(keeps):
        p = tmp / f"keep{i}.mp4"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{x:.2f}", "-to", f"{y:.2f}", "-i", str(master),
                        "-vf", "fps=10,format=yuv420p", "-c:v", "libx264", "-preset", "slow", "-crf", "16", str(p)], check=True)
        parts.append(p)
    parts.append(tmp / "outro.mp4")
    lst = tmp / "list.txt"
    lst.write_text("".join(f"file '{p.name}'\n" for p in parts), encoding="utf-8")
    joined = tmp / "joined.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(joined)], check=True)
    for name, width, crf in (("演示视频.mp4", 0, 20), ("演示视频-小.mp4", 1280, 26)):
        vf = (f"scale={width}:-2:flags=lanczos," if width else "") + "format=yuv420p"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(joined), "-vf", vf, "-c:v", "libx264", "-preset", "slow",
                        "-crf", str(crf), "-tune", "stillimage", "-movflags", "+faststart", str(out / name)], check=True)
        print(name, round((out / name).stat().st_size / 1e6, 1), "MB", round(probe_duration(out / name), 1), "秒")

    def remap(t):
        acc = a.card
        for x, y in keeps:
            if x <= t < y:
                return round(acc + t - x, 1)
            acc += y - x
        return None
    events = json.loads((src / "events.json").read_text(encoding="utf-8"))
    caps = [e for e in events if e["kind"] == "caption"]
    shown, acc = [], a.card
    for x, y in keeps:
        # 段首画面上已经显示的那条字幕，加上段内新出现的字幕（段尾 0.3 秒内出现的不算）
        before = [e for e in caps if e["vt"] <= x]
        if before and before[-1].get("text"):
            shown.append({"t": round(acc, 1), "step": before[-1].get("step"), "text": before[-1].get("text")})
        for e in caps:
            if x < e["vt"] < y - 0.3 and e.get("text"):
                shown.append({"t": round(acc + e["vt"] - x, 1), "step": e.get("step"), "text": e.get("text")})
        acc += y - x
    tl = {"intro": a.card, "keeps": keeps, "duration": round(acc + a.card, 1), "captions": shown,
          "shots": [{"t": remap(e["vt"]), "file": e.get("file")} for e in events if e["kind"] == "shot"]}
    (out / "timeline.json").write_text(json.dumps(tl, ensure_ascii=False, indent=1), encoding="utf-8")
    for p in tmp.iterdir():
        p.unlink()
    tmp.rmdir()
    return 0


if __name__ == "__main__":
    sys.exit(main())
