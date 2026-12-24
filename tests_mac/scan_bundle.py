"""扫描打包好的 .app：列出包里所有文件、打进去的 Python 模块，找私有插件代码、像密钥的字符串、个人数据文件。

    python tests_mac/scan_bundle.py "<path>/SPC 科研控制台.app" <输出目录>

输出：scan.json（汇总）、bundle_files.txt（文件和大小）、bundle_modules.txt（PYZ 里的模块名）、
bundle_tokens.txt（所有模块代码里出现的标识符和短字符串，排序去重；用来在别处对照私有插件的类名、函数名）。
命中任何一项返回 1，否则 0。
"""
from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import types
from pathlib import Path

MARK = re.compile(r"stat_?line|stats[_-]line|统计线", re.I)
SECRET = [re.compile(p) for p in (r"sk-ant-[A-Za-z0-9_-]{20,}", r"\bsk-[A-Za-z0-9]{32,}", r"\bghp_[A-Za-z0-9]{30,}",
                                  r"\bgithub_pat_[A-Za-z0-9_]{30,}", r"\bAKIA[0-9A-Z]{16}\b", r"\bAIza[0-9A-Za-z_-]{35}\b")]
PERSONAL = re.compile(r"(^|/)(assistant\.json|desktop\.json|desktop\.log[.\d]*|[0-9]+\.token|\.spc-lab|window-storage)(/|$)")
TEXT_EXT = {".py", ".js", ".html", ".htm", ".css", ".md", ".txt", ".json", ".csv", ".yaml", ".yml", ".toml", ".cfg", ".ini", ".tex", ".bib"}
TOK = re.compile(r"[A-Za-z_][A-Za-z0-9_]{3,60}")


def code_tokens(co, out: set) -> None:
    out.update(co.co_names)
    out.update(co.co_varnames)
    out.add(co.co_name)
    for c in co.co_consts:
        if isinstance(c, types.CodeType):
            code_tokens(c, out)
        elif isinstance(c, str) and len(c) <= 4000:
            out.update(TOK.findall(c))
            if MARK.search(c):
                out.add("<<MARK>>" + c[:200])


def main() -> int:
    app, outdir = Path(sys.argv[1]), Path(sys.argv[2])
    outdir.mkdir(parents=True, exist_ok=True)
    findings = {"plugin_module_names": [], "plugin_file_names": [], "marker_in_text": [], "marker_in_code": [],
                "secret_like": [], "personal_files": [], "errors": []}
    files = []
    for root, _dirs, names in os.walk(app):
        for n in names:
            p = Path(root) / n
            rel = str(p.relative_to(app))
            try:
                size = p.lstat().st_size
            except OSError:
                size = -1
            files.append((rel, size, p.is_symlink()))
            if MARK.search(rel):
                findings["plugin_file_names"].append(rel)
            if PERSONAL.search(rel):
                findings["personal_files"].append(rel)
            if p.is_symlink() or size > 50_000_000:
                continue
            if p.suffix.lower() in TEXT_EXT:
                try:
                    t = p.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                for m in MARK.finditer(t):
                    line = t[:m.start()].count("\n") + 1
                    ctx = t[max(0, m.start() - 40):m.end() + 40].replace("\n", " ")
                    findings["marker_in_text"].append(f"{rel}:{line}: …{ctx}…")
                for rx in SECRET:
                    for m in rx.finditer(t):
                        findings["secret_like"].append(f"{rel}: {m.group(0)[:12]}…")
    (outdir / "bundle_files.txt").write_text("\n".join(f"{s}\t{'L' if l else ''}\t{r}" for r, s, l in sorted(files)), encoding="utf-8")

    modules, tokens = [], set()
    exe = app / "Contents" / "MacOS" / "spc-console"
    try:
        from PyInstaller.archive.readers import CArchiveReader, ZlibArchiveReader
        arch = CArchiveReader(str(exe))
        for name, entry in arch.toc.items():
            typecode = entry[-1]
            if typecode == "z":   # PYZ：所有纯 Python 模块
                try:
                    pyz = arch.open_embedded_archive(name)
                except Exception:   # noqa: BLE001 —— 旧版本没有这个方法
                    with tempfile.NamedTemporaryFile(suffix=".pyz", delete=False) as fh:
                        fh.write(arch.extract(name))
                    pyz = ZlibArchiveReader(fh.name)
                for mod in pyz.toc:
                    modules.append(mod)
                    if MARK.search(mod):
                        findings["plugin_module_names"].append(mod)
                    try:
                        co = pyz.extract(mod)
                    except Exception as e:   # noqa: BLE001
                        findings["errors"].append(f"解不开模块 {mod}：{type(e).__name__}: {e}")
                        continue
                    if isinstance(co, types.CodeType):
                        before = {t for t in tokens if t.startswith("<<MARK>>")}
                        code_tokens(co, tokens)
                        for t in {t for t in tokens if t.startswith("<<MARK>>")} - before:
                            findings["marker_in_code"].append(f"{mod}: {t[8:]}")
            elif typecode in ("s", "m", "M"):   # 入口脚本
                modules.append("<script>" + name)
                try:
                    import marshal
                    data = arch.extract(name)
                    co = marshal.loads(data) if typecode == "s" else None
                    if isinstance(co, types.CodeType):
                        code_tokens(co, tokens)
                except Exception as e:   # noqa: BLE001
                    findings["errors"].append(f"读不了脚本 {name}：{e}")
    except Exception as e:   # noqa: BLE001
        findings["errors"].append(f"读不了程序里的 PyInstaller 归档：{type(e).__name__}: {e}")
    for t in tokens:
        for rx in SECRET:
            if rx.search(t):
                findings["secret_like"].append(f"代码常量: {t[:12]}…")
    (outdir / "bundle_modules.txt").write_text("\n".join(sorted(modules)), encoding="utf-8")
    (outdir / "bundle_tokens.txt").write_text("\n".join(sorted(t for t in tokens if not t.startswith("<<MARK>>"))), encoding="utf-8")
    spc = sorted(m for m in modules if m.startswith("spc_lab"))
    res = {"n_files": len(files), "n_modules": len(modules), "n_spc_lab_modules": len(spc), "n_tokens": len(tokens),
           "findings": findings}
    (outdir / "scan.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(res, ensure_ascii=False, indent=1)[:20000])
    hard = any(findings[k] for k in ("plugin_module_names", "plugin_file_names", "secret_like", "personal_files"))
    return 1 if hard else 0


if __name__ == "__main__":
    sys.exit(main())
