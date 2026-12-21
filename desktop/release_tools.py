#!/usr/bin/env python3
"""发布用的小工具（只用标准库）：GitHub Actions 在推送 v 标签时调用，本机也能跑。

    python desktop/release_tools.py version                 # 打印版本号（唯一来源：spc-lab/spc_lab/__init__.py）
    python desktop/release_tools.py check-tag v0.3.0        # 标签必须是 v + 版本号，否则报错（防止安装包和程序里的版本对不上）
    python desktop/release_tools.py notes v0.3.0 --out release-notes.md
                                                            # 从 CHANGELOG.md 取出这个版本的一节，加上下载说明，作为发布说明
    python desktop/release_tools.py collect 下载的产物文件夹 release
                                                            # 收集各平台安装包，逐个核对原来的 SHA256，再写一份总的 SHA256SUMS.txt

版本号只写在 spc_lab/__init__.py 的 __version__：pyproject.toml、PyInstaller 的 Info.plist、安装包文件名、
应用里的“关于 / 检查更新”都从那里读。发布新版本的步骤见 desktop/BUILD.md 第 7 节。
"""
from __future__ import annotations

import argparse
import hashlib
import re
import shutil
import sys
from pathlib import Path
from typing import Dict, List, Optional

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
INIT = REPO / "spc-lab" / "spc_lab" / "__init__.py"
CHANGELOG = REPO / "CHANGELOG.md"
INSTALLER_SUFFIXES = (".dmg", ".exe", ".zip")
VERSION_RE = re.compile(r"^\d+\.\d+\.\d+(?:[-.][0-9A-Za-z.]+)?$")

# 每份发布说明最后都附上这一段（系统要求、未签名时怎么打开、怎么校验、怎么更新不丢数据）
NOTES_FOOTER = """
---

### 下载哪个文件

| 电脑 | 文件 |
|---|---|
| Mac（Apple 芯片：M1、M2、M3、M4……） | `SPC-Console-{v}-macOS-arm64.dmg` |
| Mac（Intel 芯片） | `SPC-Console-{v}-macOS-x86_64.dmg` |
| Windows 10 / 11（64 位） | `SPC-Console-{v}-Windows-x64-Setup.exe`（安装版）或 `-portable.zip`（解压即用） |

- **系统要求**：macOS 14（Sonoma）或更新版本；Windows 10 / 11 64 位（Windows 版还没有在真机上完整实测过）。macOS 13 及更早的系统打不开这个版本。
- **第一次打开**：安装包没有购买付费签名，系统会拦一次。Mac：先双击一次，再到“系统设置 → 隐私与安全性”最下面点“仍要打开”；Windows：在蓝色提示里点“更多信息 → 仍要运行”。详见仓库里的 `desktop/README.md`。
- **校验文件**：`SHA256SUMS.txt` 里是每个安装包的 SHA-256。Mac 终端运行 `shasum -a 256 文件名`，Windows PowerShell 运行 `Get-FileHash 文件名`，结果应与表里一致。
- **更新不丢数据**：新旧版本共用 `~/.spc-lab` 文件夹，“我的数据集”、论文初稿、本机插件和设置都会保留。换版本前，先在旧版本“数据中心”里把还没保存的临时数据集逐个“保存到我的数据集”，再退出旧版本、安装新版本。
"""


def read_version(init: Path = INIT) -> str:
    m = re.search(r'^__version__\s*=\s*"([^"]+)"', init.read_text(encoding="utf-8"), re.M)
    if not m:
        raise SystemExit(f"在 {init} 里没有找到 __version__")
    return m.group(1)


def check_tag(tag: str, version: Optional[str] = None) -> str:
    """标签必须正好是 v + __version__；返回版本号。"""
    version = version or read_version()
    tag = (tag or "").strip()
    if tag.startswith("refs/tags/"):
        tag = tag[len("refs/tags/"):]
    if not tag.startswith("v") or not VERSION_RE.match(tag[1:]):
        raise SystemExit(f"标签 {tag!r} 不是 v1.2.3 这样的格式")
    if tag[1:] != version:
        raise SystemExit(f"标签 {tag} 和 spc_lab/__init__.py 里的版本号 {version} 不一致："
                         f"先把 __version__ 改成 {tag[1:]} 并写好 CHANGELOG.md，再打标签")
    return version


def changelog_section(text: str, version: str) -> str:
    """取出 CHANGELOG 里“## [版本]”或“## 版本”这一节的正文（到下一个二级标题为止）。"""
    head = re.compile(r"^##\s+\[?v?" + re.escape(version) + r"\]?(?=[\s(（—-]|$).*$", re.M)
    m = head.search(text)
    if not m:
        raise SystemExit(f"CHANGELOG.md 里没有版本 {version} 的一节（标题写成“## [{version}] — 日期”）")
    rest = text[m.end():]
    nxt = re.search(r"^##\s", rest, re.M)
    body = (rest[:nxt.start()] if nxt else rest).strip()
    if not body:
        raise SystemExit(f"CHANGELOG.md 里版本 {version} 这一节是空的")
    return body


def release_notes(version: str, changelog: Path = CHANGELOG) -> str:
    body = changelog_section(changelog.read_text(encoding="utf-8"), version)
    return body + "\n" + NOTES_FOOTER.format(v=version)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _read_sums(path: Path) -> Dict[str, str]:
    out = {}
    for ln in path.read_text(encoding="utf-8").splitlines():
        if "  " in ln:
            h, name = ln.split("  ", 1)
            out[name.strip().lstrip("*")] = h.strip().lower()
    return out


def collect(src: Path, dest: Path, require: Optional[List[str]] = None) -> List[Path]:
    """把 src 下（各平台产物子文件夹里）的安装包复制到 dest，核对各自 SHA256SUMS.txt，写总的 SHA256SUMS.txt。"""
    src, dest = Path(src), Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    files: List[Path] = []
    seen = set()
    for f in sorted(src.rglob("*")):
        if not f.is_file() or f.suffix.lower() not in INSTALLER_SUFFIXES:
            continue
        if f.name in seen:
            raise SystemExit(f"两个平台产出了同名文件：{f.name}")
        seen.add(f.name)
        sums = f.parent / "SHA256SUMS.txt"
        actual = sha256(f)
        if sums.exists():
            expected = _read_sums(sums).get(f.name)
            if expected and expected != actual:
                raise SystemExit(f"{f.name} 的 SHA-256 和构建时记录的不一致（{expected} ≠ {actual}）")
        target = dest / f.name
        shutil.copy2(f, target)
        files.append(target)
    if not files:
        raise SystemExit(f"{src} 里没有找到安装包（.dmg / .exe / .zip）")
    for pat in require or []:
        if not any(re.search(pat, p.name) for p in files):
            raise SystemExit(f"缺少安装包：没有文件名匹配 {pat}")
    lines = [f"{sha256(p)}  {p.name}" for p in sorted(files, key=lambda p: p.name)]
    (dest / "SHA256SUMS.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return files


# 正式发布必须三个平台都有
REQUIRED_PATTERNS = [r"-macOS-arm64\.dmg$", r"-macOS-x86_64\.dmg$", r"-Windows-x64-Setup\.exe$"]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="SPC 科研控制台的发布小工具")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("version")
    p = sub.add_parser("check-tag"); p.add_argument("tag")
    p = sub.add_parser("notes"); p.add_argument("tag_or_version"); p.add_argument("--out")
    p = sub.add_parser("collect"); p.add_argument("src"); p.add_argument("dest")
    p.add_argument("--no-require", action="store_true", help="不要求三个平台都齐（本机试用）")
    a = ap.parse_args(argv)
    if a.cmd == "version":
        print(read_version())
    elif a.cmd == "check-tag":
        print(check_tag(a.tag))
    elif a.cmd == "notes":
        v = a.tag_or_version[1:] if a.tag_or_version.startswith("v") else a.tag_or_version
        text = release_notes(v)
        if a.out:
            Path(a.out).write_text(text, encoding="utf-8")
        else:
            sys.stdout.write(text)
    elif a.cmd == "collect":
        files = collect(Path(a.src), Path(a.dest), None if a.no_require else REQUIRED_PATTERNS)
        for f in files:
            print(f.name)
    return 0


if __name__ == "__main__":
    sys.exit(main())
