"""生成“浏览器打开就能用”的在线演示站（纯静态网页，不需要服务器）。只用 Python 标准库。

    python3 deploy/demo/build_demo.py --out deploy/demo/site
    python3 deploy/demo/build_demo.py --out /tmp/site --pyodide-version v314.0.8

生成的文件夹可以放到任何静态网站（GitHub Pages 等）上：
  index.html                 控制台原样的页面（静态文件改成相对路径，最前面插入演示垫片，精度默认“快速”）
  static/*.js, *.css         控制台原样的界面文件
  static/demo-config.js      Pyodide 下载地址、接口清单、仓库地址
  static/demo-shim.js        拦截页面的 /api 请求，转给后台计算线程
  static/demo-worker.js      后台计算线程：Pyodide + numpy 运行控制台的 Python 代码
  static/spc_demo_bundle.zip spc-lab/spc_lab 程序包 + datasets/ 公开示例数据 + docs/knowledge/papers 内置知识卡
  .nojekyll                  让 GitHub Pages 原样发布文件
本地预览：cd 生成的文件夹 && python3 -m http.server 8000，然后打开 http://127.0.0.1:8000/
（不能直接双击 index.html 打开：浏览器不允许从本地文件启动后台计算线程。）

接口清单从 spc_lab.studio.server 的 ROUTES / GET_ROUTES 读取，所以生成时需要能导入控制台（要有 numpy）；
没有 numpy 时可以加 --no-routes，清单留空（垫片仍会把所有 /api 请求交给 Python 处理）。
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import time
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
LAB = REPO / "spc-lab"
PKG = LAB / "spc_lab"
STATIC = PKG / "studio" / "static"

DEFAULT_PYODIDE = "v314.0.8"
REPO_URL = "https://github.com/xxxxasy/spc-research-studio"
SHIM_FILES = ("demo-shim.js", "demo-worker.js")
BUNDLE = "spc_demo_bundle.zip"
# 不放进演示包的内容（演示里用不到，或只在本机有意义）
SKIP_DIRS = {"__pycache__", "tests", ".pytest_cache"}
SKIP_SUFFIX = {".pyc", ".pyo"}
STATIC_KEEP = "README.txt"   # server.py 导入时要列出 static 文件夹，演示包里放一个占位文件即可


def routes() -> dict:
    """接口清单（网页服务里有的每个 POST / GET 网址），给垫片核对和测试用。"""
    if str(LAB) not in sys.path:
        sys.path.insert(0, str(LAB))
    from spc_lab.studio import server
    return {"post": sorted(set(server.ROUTES) | {"/api/data/upload"}), "get": sorted(server.GET_ROUTES)}


def rewrite_index(html: str) -> str:
    """页面里的 /static/ 改成相对路径（演示站在 GitHub Pages 的子目录下），最前面插入配置和垫片，精度默认“快速”。"""
    html = html.replace('"/static/', '"static/')
    inject = ('<script src="static/demo-config.js"></script>\n'
              '<script src="static/demo-shim.js"></script>\n')
    # 插在 <meta charset> 之后（字符集声明要在最前面），没有就插在 <head> 之后
    m = re.search(r"<meta\s+charset=[^>]*>", html, re.I) or re.search(r"<head[^>]*>", html, re.I)
    if m is None:
        raise SystemExit("index.html 里没有 <head>，无法插入演示垫片")
    html = html[:m.end()] + "\n" + inject + html[m.end():]

    def fast(sel: re.Match) -> str:
        s = sel.group(0)
        if 'value="fast"' not in s:
            return s
        s = re.sub(r"(<option[^>]*?)\s+selected(?=[\s>])", r"\1", s)
        return s.replace('<option value="fast"', '<option value="fast" selected', 1)
    html = re.sub(r"<select\b[^>]*>.*?</select>", fast, html, flags=re.S | re.I)
    return html


def _add_tree(z: zipfile.ZipFile, src: Path, arc: str, suffixes=None) -> int:
    n = 0
    for f in sorted(src.rglob("*")):
        rel = f.relative_to(src)
        if any(part in SKIP_DIRS for part in rel.parts) or f.suffix in SKIP_SUFFIX or not f.is_file():
            continue
        if suffixes is not None and f.suffix not in suffixes:
            continue
        z.write(f, f"{arc}/{rel.as_posix()}")
        n += 1
    return n


def make_bundle(path: Path) -> dict:
    """spc_lab（不含网页文件和测试）+ datasets/data + datasets/download.py + docs/knowledge/papers。

    包里的目录结构与仓库相同（spc-lab/spc_lab、datasets、docs），所以按“源码目录往上找”的代码在浏览器里也能找到资源。
    """
    counts = {}
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        n = 0
        for f in sorted(PKG.rglob("*")):
            rel = f.relative_to(PKG)
            if not f.is_file() or any(p in SKIP_DIRS for p in rel.parts) or f.suffix in SKIP_SUFFIX:
                continue
            if rel.parts[:2] == ("studio", "static"):
                continue
            z.write(f, f"spc-lab/spc_lab/{rel.as_posix()}")
            n += 1
        z.writestr(f"spc-lab/spc_lab/studio/static/{STATIC_KEEP}", "在线演示：网页文件由静态网站直接提供。\n")
        counts["spc_lab"] = n
        data = REPO / "datasets" / "data"
        counts["datasets"] = _add_tree(z, data, "datasets/data") if data.is_dir() else 0
        dl = REPO / "datasets" / "download.py"
        if dl.is_file():
            z.write(dl, "datasets/download.py")
        papers = REPO / "docs" / "knowledge" / "papers"
        counts["knowledge"] = _add_tree(z, papers, "docs/knowledge/papers", {".md"}) if papers.is_dir() else 0
        manual = REPO / "docs" / "使用手册.md"   # “使用指南”页显示的使用手册
        if manual.is_file():
            z.write(manual, "docs/使用手册.md")
    return counts


def build(out: Path, pyodide_version: str = DEFAULT_PYODIDE, with_routes: bool = True, clean: bool = True) -> dict:
    if not re.fullmatch(r"v?\d+(\.\d+){1,3}([a-z0-9.]*)", pyodide_version):
        raise SystemExit(f"Pyodide 版本号格式不对：{pyodide_version}")
    ver = pyodide_version if pyodide_version.startswith("v") else "v" + pyodide_version
    out = Path(out)
    if clean and out.exists():
        if not (out / "index.html").is_file() and any(out.iterdir()):
            raise SystemExit(f"{out} 不是空文件夹，也不像之前生成的演示站，为安全起见不覆盖")
        shutil.rmtree(out)
    (out / "static").mkdir(parents=True, exist_ok=True)

    for f in STATIC.iterdir():
        if f.is_file() and f.suffix in (".js", ".css"):
            shutil.copy2(f, out / "static" / f.name)
    (out / "index.html").write_text(rewrite_index((STATIC / "index.html").read_text(encoding="utf-8")),
                                    encoding="utf-8")
    for name in SHIM_FILES:
        shutil.copy2(HERE / name, out / "static" / name)

    table = routes() if with_routes else {"post": [], "get": []}
    cfg = {"pyodide": f"https://cdn.jsdelivr.net/pyodide/{ver}/full/", "routes": table, "repo": REPO_URL,
           "built": time.strftime("%Y-%m-%d")}
    (out / "static" / "demo-config.js").write_text(
        "// 由 deploy/demo/build_demo.py 生成，请勿手改\nwindow.SPC_DEMO_CONFIG = "
        + json.dumps(cfg, ensure_ascii=False, indent=1) + ";\n", encoding="utf-8")
    counts = make_bundle(out / "static" / BUNDLE)
    (out / ".nojekyll").write_text("", encoding="utf-8")
    return {"out": str(out), "pyodide": cfg["pyodide"], "routes": {k: len(v) for k, v in table.items()},
            "bundle_bytes": (out / "static" / BUNDLE).stat().st_size, **counts}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="生成 SPC 科研控制台的在线演示站（纯静态网页）")
    ap.add_argument("--out", default=str(HERE / "site"), help="输出文件夹（默认 deploy/demo/site）")
    ap.add_argument("--pyodide-version", default=DEFAULT_PYODIDE, help=f"Pyodide 版本（默认 {DEFAULT_PYODIDE}）")
    ap.add_argument("--no-routes", action="store_true", help="不导入控制台生成接口清单（没有 numpy 时用）")
    args = ap.parse_args(argv)
    info = build(Path(args.out), args.pyodide_version, with_routes=not args.no_routes)
    print(json.dumps(info, ensure_ascii=False, indent=1))
    print(f"完成。本地预览：cd \"{info['out']}\" && python3 -m http.server 8000")
    return 0


if __name__ == "__main__":
    sys.exit(main())
