"""把服务器版演示站需要的文件整理成一个文件夹，上传到 Hugging Face Spaces（Docker 方式）即可运行。只用标准库。

    python3 deploy/huggingface/prepare_space.py --out ~/spc-space

文件夹里有：README.md（Space 的说明和设置：sdk: docker、app_port: 7860）、Dockerfile、run_demo.py、
spc-lab/spc_lab（控制台程序，不含测试）、datasets/（公开示例数据和目录）、docs/knowledge/papers（内置知识卡）。
上传方法见 deploy/README.md。
"""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]

SPACE_README = """---
title: SPC 科研控制台（在线演示）
emoji: 📈
colorFrom: green
colorTo: blue
sdk: docker
app_port: 7860
pinned: false
---

# SPC 科研控制台 · 在线演示

统计过程控制（SPC）的控制图、过程能力、蒙特卡洛 ARL 模拟等功能的在线试用版。

- 所有访客共用同一份数据，每小时自动清空；请不要上传私密数据。
- AI 助手、联网查文献、Zotero / Obsidian 等功能只在本机版提供。
- 计算规模比本机版小。完整功能请下载本机版：https://github.com/xxxxasy/spc-research-studio
"""

IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", "tests", ".DS_Store", "downloads")


def prepare(out: Path) -> Path:
    out = Path(out).expanduser()
    if out.exists():
        if any(out.iterdir()) and not (out / "run_demo.py").is_file():
            raise SystemExit(f"{out} 不是空文件夹，为安全起见不覆盖")
        shutil.rmtree(out)
    out.mkdir(parents=True)
    shutil.copy2(HERE / "Dockerfile", out / "Dockerfile")
    shutil.copy2(HERE / "run_demo.py", out / "run_demo.py")
    (out / "README.md").write_text(SPACE_README, encoding="utf-8")
    shutil.copytree(REPO / "spc-lab" / "spc_lab", out / "spc-lab" / "spc_lab", ignore=IGNORE)
    (out / "datasets").mkdir()
    shutil.copytree(REPO / "datasets" / "data", out / "datasets" / "data", ignore=IGNORE)
    if (REPO / "datasets" / "download.py").is_file():
        shutil.copy2(REPO / "datasets" / "download.py", out / "datasets" / "download.py")
    shutil.copytree(REPO / "docs" / "knowledge" / "papers", out / "docs" / "knowledge" / "papers", ignore=IGNORE)
    if (REPO / "docs" / "使用手册.md").is_file():   # “使用指南”页显示的使用手册
        shutil.copy2(REPO / "docs" / "使用手册.md", out / "docs" / "使用手册.md")
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="整理 Hugging Face Spaces 用的演示站文件夹")
    ap.add_argument("--out", required=True, help="输出文件夹")
    args = ap.parse_args(argv)
    out = prepare(Path(args.out))
    print(f"完成：{out}\n把这个文件夹里的全部文件上传到你的 Space（Docker 方式），见 deploy/README.md。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
