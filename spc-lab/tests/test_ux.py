"""第五轮界面改进：命令面板、侧栏、卡片选图、设置栏、自动重算、悬停提示、深色模式、空状态。

这里只能做静态检查（没有浏览器）：文件在、标签顺序对、各个钩子在、没有重名的全局变量。
"""
import re
import shutil
import subprocess
from pathlib import Path

import unittest

STATIC = Path(__file__).resolve().parents[1] / "spc_lab" / "studio" / "static"


def read(name):
    return (STATIC / name).read_text(encoding="utf-8")


def script_order():
    return re.findall(r'<script src="/static/([\w.]+)"></script>', read("index.html"))


TOP = re.compile(r"^(?:const|let|var|function\*?|class|async function)\s+([A-Za-z_$][\w$]*)", re.M)


class UxStaticTests(unittest.TestCase):
    def test_new_files_exist(self):
        for f in ["ux.js", "ux.css", "canvaskit.js", "canvaskit.css", "analysislog.js", "datapreview.js", "uxextra.css"]:
            assert (STATIC / f).exists(), f


    def test_stylesheets_linked_after_figstyle(self):
        html = read("index.html")
        links = re.findall(r'<link rel="stylesheet" href="/static/([\w.]+)">', html)
        i = links.index("figstyle.css")
        assert links[i + 1:i + 4] == ["canvaskit.css", "uxextra.css", "ux.css"]


    def test_script_order(self):
        order = script_order()
        assert order.index("canvaskit.js") == order.index("figstyle.js") + 1
        # ux.js 要在 report/projectx/update 之后、页面初始化（initTabs）之前，侧栏新加的按钮才会被绑定
        # 页面初始化（initTabs 等）在最后的 boot.js 里（index.html 不再有内嵌脚本）
        assert order[-4:] == ["datapreview.js", "analysislog.js", "ux.js", "boot.js"]
        assert '"initTabs"' in read("boot.js") and '"initTabs"' not in read("index.html")




    def test_no_duplicate_top_level_names(self):
        """普通 <script> 共用一个全局作用域：两个文件里同名的顶层 const/let 会让后加载的文件整个失效。"""
        seen = {}
        dups = []
        for f in script_order():
            for name in TOP.findall(read(f)):
                if name in seen and seen[name] != f:
                    dups.append((name, seen[name], f))
                seen.setdefault(name, f)
        assert not dups, dups


    def test_cc_show_renamed(self):
        cc = read("cc.js")
        assert not re.search(r"^const show\b", cc, re.M)
        assert "const ccVis" in cc


    def test_hover_metadata_on_charts(self):
        assert "svg._hv" in read("cc.js")
        assert "svg._hv" in read("common.js")
        ux = read("ux.js")
        assert "_hv" in ux and "uxcross" in ux and "uxtip" in ux


    def test_export_forces_light_theme(self):
        fs = read("figstyle.js")
        m = re.search(r"function serialize\([^)]*\)\s*\{(.*?)\n  \}", fs, re.S)
        body = m.group(1) if m else fs
        assert 'dataset.theme' in body and '"light"' in body and "finally" in body


    def test_palette_and_shortcuts(self):
        ux = read("ux.js")
        for key in ["uxPalette", "uxCommands", "uxShowKeys", "metaKey", "ctrlKey"]:
            assert key in ux, key
        assert 'e.key === "?"' in ux or "'?'" in ux or '"?"' in ux


    def test_theme_and_dark_css(self):
        ux, css = read("ux.js"), read("ux.css")
        assert "spc-theme" in ux and "data-theme" in ux or "dataset.theme" in ux
        assert ':root[data-theme="dark"]' in css
        # 深色模式：画布类的图、以及除“期刊图版”以外的图表样式仍是白底“纸面”；期刊图版在深色页面上换深底，导出仍是白底（figstyle.js）
        assert re.search(r':root\[data-theme="dark"\]:not\(\.fs-plate\) \.figure, [^{]*:not\(\[data-fs\]\)\) \{ background:var\(--surface-paper\)', css)
        assert 'if (dark) { root.dataset.theme = "light"; applyVars(); }' in (STATIC / "figstyle.js").read_text(encoding="utf-8")


    def test_reduced_motion_guard(self):
        assert "prefers-reduced-motion" in read("ux.css")


    def test_form_column_resizable_and_collapsible(self):
        ux, css = read("ux.js"), read("ux.css")
        assert "spc-form-width" in ux and "spc-form-collapsed" in ux
        assert ".grid2[data-uxgrid]" in css and "formcollapsed" in css
        assert "max-width:1000px" in css


    def test_auto_recalc_and_stale(self):
        ux = read("ux.js")
        assert "spc-auto-recalc" in ux and "uxstale" in ux and "UX_RUN" in ux


    def test_every_run_button_exists(self):
        ux = read("ux.js")
        m = re.search(r"const UX_RUN = \{(.*?)\};", ux, re.S)
        assert m
        ids = set(re.findall(r'btn: "(\w+)"', m.group(1)))
        assert {"ccRun", "anRun", "msaRun", "fcRun"} <= ids
        html = read("index.html")
        for i in ids:
            assert f'id="{i}"' in html, i


    def test_card_picker_keeps_select(self):
        ux, css = read("ux.js"), read("ux.css")
        assert "uxCardPick" in ux and "uxsrc" in ux
        assert "select.uxsrc" in css
        assert 'id="ccChart"' in read("index.html")


    def test_new_js_parses(self):
        if shutil.which("node") is None:
            self.skipTest("没有 node")
        for f in ["ux.js", "cc.js", "common.js", "figstyle.js", "canvaskit.js", "analysislog.js", "datapreview.js"]:
            r = subprocess.run(["node", "--check", str(STATIC / f)], capture_output=True, text=True)
            assert r.returncode == 0, (f, r.stderr)


if __name__ == "__main__":
    unittest.main()
