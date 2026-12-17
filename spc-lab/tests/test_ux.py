"""第五轮界面改进：命令面板、侧栏、卡片选图、设置栏、自动重算、悬停提示、深色模式、空状态。

这里只能做静态检查（没有浏览器）：文件在、标签顺序对、各个钩子在、没有重名的全局变量。
"""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parents[1] / "spc_lab" / "studio" / "static"


def read(name):
    return (STATIC / name).read_text(encoding="utf-8")


def script_order():
    return re.findall(r'<script src="/static/([\w.]+)"></script>', read("index.html"))


def test_new_files_exist():
    for f in ["ux.js", "ux.css", "canvaskit.js", "canvaskit.css", "analysislog.js", "datapreview.js", "uxextra.css"]:
        assert (STATIC / f).exists(), f


def test_stylesheets_linked_after_figstyle():
    html = read("index.html")
    links = re.findall(r'<link rel="stylesheet" href="/static/([\w.]+)">', html)
    i = links.index("figstyle.css")
    assert links[i + 1:i + 4] == ["canvaskit.css", "uxextra.css", "ux.css"]


def test_script_order():
    order = script_order()
    assert order.index("canvaskit.js") == order.index("figstyle.js") + 1
    # ux.js 要在 report/projectx/update 之后、页面初始化（initTabs）之前，侧栏新加的按钮才会被绑定
    assert order[-3:] == ["datapreview.js", "analysislog.js", "ux.js"]
    html = read("index.html")
    assert html.index('src="/static/ux.js"') < html.index('"initTabs"')


TOP = re.compile(r"^(?:const|let|var|function\*?|class|async function)\s+([A-Za-z_$][\w$]*)", re.M)


def test_no_duplicate_top_level_names():
    """普通 <script> 共用一个全局作用域：两个文件里同名的顶层 const/let 会让后加载的文件整个失效。"""
    seen = {}
    dups = []
    for f in script_order():
        for name in TOP.findall(read(f)):
            if name in seen and seen[name] != f:
                dups.append((name, seen[name], f))
            seen.setdefault(name, f)
    assert not dups, dups


def test_cc_show_renamed():
    cc = read("cc.js")
    assert not re.search(r"^const show\b", cc, re.M)
    assert "const ccVis" in cc


def test_hover_metadata_on_charts():
    assert "svg._hv" in read("cc.js")
    assert "svg._hv" in read("common.js")
    ux = read("ux.js")
    assert "_hv" in ux and "uxcross" in ux and "uxtip" in ux


def test_export_forces_light_theme():
    fs = read("figstyle.js")
    m = re.search(r"function serialize\([^)]*\)\s*\{(.*?)\n  \}", fs, re.S)
    body = m.group(1) if m else fs
    assert 'dataset.theme' in body and '"light"' in body and "finally" in body


def test_palette_and_shortcuts():
    ux = read("ux.js")
    for key in ["uxPalette", "uxCommands", "uxShowKeys", "metaKey", "ctrlKey"]:
        assert key in ux, key
    assert 'e.key === "?"' in ux or "'?'" in ux or '"?"' in ux


def test_theme_and_dark_css():
    ux, css = read("ux.js"), read("ux.css")
    assert "spc-theme" in ux and "data-theme" in ux or "dataset.theme" in ux
    assert ':root[data-theme="dark"]' in css
    # 深色模式下图表仍是白底“纸面”
    assert re.search(r':root\[data-theme="dark"\] \.figure \{ background:#fff', css)


def test_reduced_motion_guard():
    assert "prefers-reduced-motion" in read("ux.css")


def test_form_column_resizable_and_collapsible():
    ux, css = read("ux.js"), read("ux.css")
    assert "spc-form-width" in ux and "spc-form-collapsed" in ux
    assert ".grid2[data-uxgrid]" in css and "formcollapsed" in css
    assert "max-width:1000px" in css


def test_auto_recalc_and_stale():
    ux = read("ux.js")
    assert "spc-auto-recalc" in ux and "uxstale" in ux and "UX_RUN" in ux


def test_every_run_button_exists():
    ux = read("ux.js")
    m = re.search(r"const UX_RUN = \{(.*?)\};", ux, re.S)
    assert m
    ids = set(re.findall(r'btn: "(\w+)"', m.group(1)))
    assert {"ccRun", "anRun", "msaRun", "fcRun"} <= ids
    html = read("index.html")
    for i in ids:
        assert f'id="{i}"' in html, i


def test_card_picker_keeps_select():
    ux, css = read("ux.js"), read("ux.css")
    assert "uxCardPick" in ux and "uxsrc" in ux
    assert "select.uxsrc" in css
    assert 'id="ccChart"' in read("index.html")


@pytest.mark.skipif(shutil.which("node") is None, reason="没有 node")
def test_new_js_parses():
    for f in ["ux.js", "cc.js", "common.js", "figstyle.js", "canvaskit.js", "analysislog.js", "datapreview.js"]:
        r = subprocess.run(["node", "--check", str(STATIC / f)], capture_output=True, text=True)
        assert r.returncode == 0, (f, r.stderr)
