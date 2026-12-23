"""汇总安装包里实际打包的第三方组件的版权与许可文本（THIRD_PARTY_LICENSES.txt）。

BSD、MIT、Apache、PSF 等许可都允许再分发，但要求随二进制附上版权和许可文本。
这里不手写许可名称，而是在打包机器上读实际安装的包：
- Python 自身的 LICENSE（含它自带的 OpenSSL、zlib、libffi、expat、Tcl/Tk 等的说明，在 python.org / setup-python
  提供的 LICENSE 文件里）；
- 从 ROOTS（numpy、cryptography、pywebview、pyinstaller 的引导程序）出发，按依赖关系找到的每个包：
  名称、版本、许可声明（License-Expression / License / 分类器）和 dist-info 里附带的全部许可文件原文。
pyinstaller.spec 打包时调用 write()，把结果放进程序的资源文件夹；仓库根目录的 THIRD_PARTY_NOTICES.md 是给人看的摘要。

    python desktop/third_party.py 输出文件.txt      # 单独生成（调试用）
"""
from __future__ import annotations

import re
import sys
from importlib import metadata
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Set

# 打进安装包的第三方包（见 build-desktop.yml 的安装步骤和 pyinstaller.spec）；它们的依赖自动跟进
ROOTS = ("numpy", "cryptography", "pywebview", "pyinstaller")
# pyinstaller 本身不进安装包，只有它的引导程序（bootloader）进：GPL-2.0-or-later 加引导程序例外，打包出的程序不受 GPL 约束
BUILD_ONLY = {"pyinstaller", "pyinstaller-hooks-contrib", "altgraph", "macholib", "pefile", "packaging", "setuptools",
              "pywin32-ctypes"}

_LICENSE_FILE = re.compile(r"(^|/)(LICEN[CS]E|COPYING|NOTICE|AUTHORS)[^/]*$", re.I)


def _norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _requires(dist: metadata.Distribution) -> List[str]:
    out = []
    for r in dist.requires or []:
        name, _, marker = r.partition(";")
        if "extra ==" in marker:
            continue
        if marker.strip():
            try:
                from packaging.markers import Marker
                if not Marker(marker.strip()).evaluate():
                    continue
            except Exception:
                pass     # 没有 packaging：保守地都算上（多列一个包不违规）
        m = re.match(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)", name)
        if m:
            out.append(m.group(1))
    return out


def closure(roots: Iterable[str] = ROOTS) -> List[metadata.Distribution]:
    seen: Set[str] = set()
    out: List[metadata.Distribution] = []
    todo = list(roots)
    while todo:
        n = _norm(todo.pop())
        if n in seen:
            continue
        seen.add(n)
        try:
            d = metadata.distribution(n)
        except metadata.PackageNotFoundError:
            continue
        out.append(d)
        todo += _requires(d)
    return sorted(out, key=lambda d: _norm(d.metadata["Name"]))


def license_of(d: metadata.Distribution) -> str:
    md = d.metadata
    expr = md.get("License-Expression")
    if expr:
        return expr
    lic = (md.get("License") or "").strip()
    if lic and len(lic) < 120 and "\n" not in lic:
        return lic
    cls = [c.split("::")[-1].strip() for c in md.get_all("Classifier") or [] if c.startswith("License ::")]
    return "; ".join(cls) or "见下面附带的许可文件 / see the license files below"


def license_texts(d: metadata.Distribution) -> List[tuple]:
    """dist-info 里的许可文件，以及包里别处（例如 pywebview 自带的微软 WebView2 组件旁）附带的许可文件，内容相同的只收一份。"""
    out, seen = [], set()
    files = sorted(d.files or [], key=lambda f: (".dist-info/" not in str(f).replace("\\", "/"), str(f)))
    for f in files:
        s = str(f).replace("\\", "/")
        if not _LICENSE_FILE.search(s) or s.endswith((".py", ".pyc", ".pyi")):
            continue
        try:
            text = Path(d.locate_file(f)).read_text("utf-8", errors="replace")
        except OSError:
            continue
        key = hash(text.strip())
        if key in seen:
            continue
        seen.add(key)
        out.append((s, text))
    if not out:
        lic = (d.metadata.get("License") or "").strip()
        if lic and "\n" in lic:
            out.append(("METADATA License", lic))
    return out


def python_license() -> Optional[str]:
    for base in (sys.base_prefix, sys.prefix, str(Path(sys.executable).resolve().parent)):
        for rel in ("LICENSE.txt", "LICENSE", f"lib/python{sys.version_info[0]}.{sys.version_info[1]}/LICENSE.txt"):
            p = Path(base) / rel
            if p.is_file():
                return p.read_text("utf-8", errors="replace")
    return None


def render(roots: Iterable[str] = ROOTS) -> str:
    dists = closure(roots)
    lines = ["SPC 科研控制台 安装包里的第三方组件 / Third-party components bundled with SPC Research Console",
             "=" * 100, "",
             "本文件由 desktop/third_party.py 在打包时根据实际安装的包自动生成。",
             "Generated at build time by desktop/third_party.py from the packages actually installed.", "",
             f"Python {sys.version.split()[0]}  —  PSF License Agreement (PSF-2.0); 见下文 / see below", ""]
    for d in dists:
        n = d.metadata["Name"]
        tag = "（只有引导程序进安装包 / bootloader only）" if _norm(n) == "pyinstaller" else \
            "（打包工具，不进安装包 / build tool, not bundled）" if _norm(n) in BUILD_ONLY else ""
        lines.append(f"{n} {d.version}  —  {license_of(d)} {tag}".rstrip())
    lines += ["", "=" * 100, ""]
    py = python_license()
    lines += ["Python " + sys.version.split()[0], "-" * 100,
              py if py else "（打包机器上没找到 Python 的 LICENSE 文件 / LICENSE file of Python not found on the build machine: "
                            "https://docs.python.org/3/license.html）", ""]
    for d in dists:
        if _norm(d.metadata["Name"]) in BUILD_ONLY and _norm(d.metadata["Name"]) != "pyinstaller":
            continue
        lines += ["=" * 100, f"{d.metadata['Name']} {d.version}  —  {license_of(d)}", "=" * 100]
        texts = license_texts(d)
        if not texts:
            lines.append("（包里没有附带许可文件 / no license file shipped in the package）")
        for name, text in texts:
            lines += [f"--- {name} ---", text.rstrip(), ""]
        lines.append("")
    return "\n".join(lines) + "\n"


def write(path: Path, roots: Iterable[str] = ROOTS) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render(roots), encoding="utf-8")
    return path


if __name__ == "__main__":
    out = write(Path(sys.argv[1] if len(sys.argv) > 1 else "THIRD_PARTY_LICENSES.txt"))
    print(out)
