"""界面对齐：图标居中、角上的按钮相对框定位、弹出层不出窗口、对话框居中（align.css 和相关脚本）。

这里没有真浏览器，只能检查规则本身：
- 每个线条图标的几何包围盒（含描边）在 24×24 画布里居中（svg_bbox.py 现算）；
- 图标按钮、角上的 ×、顶栏按钮用 inline-flex 居中、固定正方形尺寸，都用 align.css 里的同一组尺寸变量；
- 不再用“×”“▸”“▾”字符画按钮；图标相关的规则里没有负外边距和浮动；悬停 / 按下不改边框粗细、内边距、位置；
- 提示框、选择面板、导入弹出框的定位函数在 node 里用假窗口跑一遍，确认贴边翻转、不伸出窗口。
"""
import json
import re
import subprocess
import unittest
from pathlib import Path

from svg_bbox import bbox

STATIC = Path(__file__).resolve().parents[1] / "spc_lab" / "studio" / "static"


def read(name):
    return (STATIC / name).read_text(encoding="utf-8")


def icon_tables():
    """common.js 的 ICONS、ux.js 补进去的图标、canvaskit.js 的按钮图标：名字 → SVG 内容。"""
    out = {}
    blocks = re.findall(r"const ICONS = \{([\s\S]*?)\n\};", read("common.js"))
    blocks += re.findall(r"Object\.assign\(ICONS, \{([\s\S]*?)\n\}\);", read("ux.js"))
    blocks += re.findall(r"const ICONS = \{([\s\S]*?)\n  \};", read("canvaskit.js"))
    for b in blocks:
        for name, body in re.findall(r"^\s*([a-z_]+):\s*'([^']*)'", b, re.M):
            out[name] = body
    return out


def css_rules(text):
    """粗略拆出“选择器 { 声明 }”（够用来查对齐规则；@media 里的规则也会拆出来）。"""
    text = re.sub(r"/\*[\s\S]*?\*/", "", text)
    return [(sel.strip(), body) for sel, body in re.findall(r"([^{}@;]+)\{([^{}]*)\}", text)]


def injected_css():
    """各脚本运行时写进 <style> 的样式（模板字符串或字符串拼接）。"""
    parts = []
    for f in ("common.js", "projectx.js", "exportall.js", "causal.js", "tour.js", "health.js", "cc.js"):
        js = read(f)
        parts += re.findall(r"textContent\s*=\s*`([\s\S]*?)`;", js)
        for m in re.finditer(r"textContent\s*=\s*((?:\"(?:[^\"\\]|\\.)*\"\s*\+?\s*)+);", js):
            parts.append("".join(re.findall(r"\"((?:[^\"\\]|\\.)*)\"", m.group(1))))
    return "\n".join(parts)


ALL_CSS = lambda: "\n".join(read(f) for f in ("console.css", "figstyle.css", "canvaskit.css", "uxextra.css", "ux.css", "align.css", "plates.css")) + "\n" + injected_css()


def run_node(code):
    r = subprocess.run(["node", "-e", code], capture_output=True, text=True, timeout=60)
    if r.returncode:
        raise AssertionError(r.stderr)
    return json.loads(r.stdout.strip().splitlines()[-1])


class IconGeometryTests(unittest.TestCase):
    def test_every_icon_is_centred_in_its_canvas(self):
        icons = icon_tables()
        self.assertGreater(len(icons), 45)
        for name, body in icons.items():
            x0, y0, x1, y1 = bbox(body)
            cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
            # 0.5 个画布单位 = 18px 图标里不到 0.4 像素
            self.assertLessEqual(abs(cx - 12), 0.5, f"{name} 横向偏了：中心 x={cx:.2f}")
            self.assertLessEqual(abs(cy - 12), 0.5, f"{name} 竖向偏了：中心 y={cy:.2f}")
            self.assertTrue(x0 >= 0 and y0 >= 0 and x1 <= 24 and y1 <= 24, f"{name} 描边伸出画布：{(x0, y0, x1, y1)}")

    def test_svg_icons_are_square_and_block(self):
        js = read("common.js")
        self.assertIn('viewBox="0 0 24 24" width="18" height="18"', js)
        css = read("console.css")
        self.assertRegex(css, r"\.ico \{ display:inline-flex; align-items:center; justify-content:center; width:18px; height:18px; flex:none; \}")
        self.assertIn(".ico svg.icon, svg.icon { width:18px; height:18px; display:block; }", css)
        self.assertIn(".ico { line-height:0; vertical-align:middle; }", read("align.css"))


class IconButtonTests(unittest.TestCase):
    def test_tokens_defined_once_in_align_css(self):
        css = read("align.css")
        root = re.search(r":root \{([^}]*)\}", css).group(1)
        for tok in ("--icon-xs", "--icon-sm", "--icon-md", "--icon-lg", "--ibtn-xs", "--ibtn-sm", "--ibtn-md", "--ibtn-lg",
                    "--ctl-h-sm", "--icon-gap", "--corner-sm", "--corner-md", "--corner-lg", "--float-gap", "--pop-gap", "--vp-pad"):
            self.assertIn(tok + ":", root, tok)

    def test_align_css_is_loaded_last(self):
        links = re.findall(r'<link rel="stylesheet" href="/static/([\w.]+)">', read("index.html"))
        self.assertEqual(links[-3:], ["ux.css", "align.css", "plates.css"])   # plates.css：期刊图版的版式，盖在最上面

    def test_iconbtn_is_a_centred_square(self):
        rules = dict(css_rules(read("align.css")))
        r = rules[".iconbtn"]
        for need in ("display:inline-flex", "align-items:center", "justify-content:center", "width:var(--ibtn-md)",
                     "height:var(--ibtn-md)", "padding:0", "margin:0", "border:1px solid transparent", "line-height:0"):
            self.assertIn(need, r, need)
        # 悬停只换颜色：边框宽度不变（还是 1px 透明边框），不位移
        hover = rules[".iconbtn:hover"]
        self.assertNotRegex(hover, r"border(-width)?:\s*\d|padding|transform|margin")

    def test_panel_toggle_and_close_are_squares(self):
        css = injected_css()
        self.assertRegex(css, r"\.pu-toggle, \.pu-close \{ display:inline-flex; align-items:center; justify-content:center;")
        self.assertIn("width:var(--ibtn-sm,24px); height:var(--ibtn-sm,24px); padding:0;", css)
        self.assertIn("transform-origin:50% 50%", css)
        self.assertNotIn("float:right", css)

    def test_no_text_glyph_buttons(self):
        # 关闭、删除、展开按钮不用“×”“▸”“▾”字符（字符在各字体里位置不一样，看着不居中）
        for f in sorted(STATIC.glob("*.js")):
            if f.name == "i18n.js":
                continue
            js = f.read_text(encoding="utf-8")
            self.assertNotRegex(js, r'el\("button",[^\n]*\}, (?:it\.collapsed \? )?"[×▸▾✕]"', f.name)
            self.assertNotRegex(js, r'\.textContent = "[×✕]"', f.name)
        self.assertNotIn(">×</button>", read("index.html"))

    def test_icon_buttons_have_accessible_names(self):
        for f in sorted(STATIC.glob("*.js")):
            js = f.read_text(encoding="utf-8")
            for m in re.finditer(r"iconButton\(\"[a-z]+\", \{([^}]*)\}(, [^)]+)?\)", js):
                attrs, label = m.group(1), m.group(2)
                self.assertTrue("title:" in attrs or '"aria-label"' in attrs or label, f"{f.name}: {m.group(0)}")

    def test_icon_rules_have_no_negative_margins_or_floats(self):
        for sel, body in css_rules(ALL_CSS()):
            if not re.search(r"\bico\b|icon|-x\b|close|caret|toggle|iconbtn|\.x\b|fbtns", sel):
                continue
            self.assertNotRegex(body, r"margin[-a-z]*:\s*[^;]*-\d", sel)
            self.assertNotRegex(body, r"\bfloat:", sel)

    def test_hover_active_focus_do_not_shift_layout(self):
        for sel, body in css_rules(ALL_CSS()):
            if not re.search(r":hover|:active|:focus", sel):
                continue
            self.assertNotRegex(body, r"border-width|padding|margin|transform:\s*translate|(?<![-\w])top:|(?<![-\w])left:", sel)


class TopbarTests(unittest.TestCase):
    def test_topbar_buttons_share_height_and_centre_icons(self):
        rules = dict(css_rules(read("align.css")))
        r = rules[".topactions > button:not(.uxsearch), .topactions > .helpmenu > button"]
        for need in ("display:inline-flex", "align-items:center", "gap:var(--icon-gap)", "height:var(--ctl-h-sm)", "line-height:1"):
            self.assertIn(need, r)
        self.assertIn("height:var(--ctl-h-sm)", rules[".topactions > .uxsearch"])
        self.assertIn("width:var(--icon-sm)", rules[".topactions .ico, .topactions svg.icon"])

    def test_top_menus_anchor_right_edge_and_fit_window(self):
        px = read("projectx.js")
        self.assertIn(".helpmenu-list{position:absolute;right:0;top:calc(100% + var(--pop-gap,4px))", px)
        self.assertIn("max-height:calc(100vh - var(--topbar-h,64px) - 16px)", px)
        self.assertNotIn("top:56px;right:16px", px)
        self.assertIn("px-toast", px)
        self.assertIn(".px-toast { position:fixed; top:calc(var(--topbar-h) + var(--sp2, 8px)); right:var(--page-pad-x);", read("align.css"))


class CornerTests(unittest.TestCase):
    def test_corner_close_is_absolute_in_a_relative_box(self):
        css = injected_css()
        self.assertIn(":where(.pu-hascorner) { position:relative; }", css)
        self.assertIn(".pu-corner { position:absolute; top:var(--corner-sm,6px); right:var(--corner-sm,6px);", css)
        js = read("common.js")
        self.assertIn("function cornerClose(box, btn)", js)
        self.assertIn("else box.append(cornerClose(box, c.button));", js)          # makeClosable 没有标题行时
        self.assertIn("aiBox.append(cornerClose(aiBox, closeButton(", js)
        self.assertIn("box.append(cornerClose(box, closeButton(() => { hideEditor();", read("causal.js"))
        self.assertIn("cornerClose(aiBox, closeButton(", read("health.js"))

    def test_dialog_close_aligned_with_title_row(self):
        rules = dict(css_rules(read("align.css")))
        x = rules[".dp-modal-box > .dp-x"]
        self.assertIn("top:var(--corner-lg); right:var(--corner-lg); width:var(--ibtn-md); height:var(--ibtn-md)", x)
        h = rules[".dp-modal-box > h2:first-of-type"]
        self.assertIn("min-height:var(--ibtn-md)", h)
        self.assertIn("padding-right:calc(var(--ibtn-md) + var(--corner-lg))", h)
        self.assertIn("padding-top:var(--corner-lg)", rules[".dp-modal-box"])
        self.assertIn('class="dp-x iconbtn" id="importClose"', read("index.html"))

    def test_floating_corner_uses_one_gap(self):
        rules = dict(css_rules(read("align.css")))
        self.assertIn("right:var(--float-gap); bottom:var(--float-gap)", rules[".dockfab"])
        self.assertIn("right:var(--float-gap); bottom:var(--float-gap)", rules[".dock"])
        self.assertIn("bottom:calc(var(--float-gap) + var(--fab-h) + var(--sp3, 12px))", rules[".save-notice, .alog-toast"])
        # 提示框里的 × 和第一行文字同一中线：上内边距 10px、行高 20px
        self.assertIn("top:calc(10px + (20px - var(--ibtn-sm)) / 2); right:var(--corner-sm)", rules[".save-notice-x"])

    def test_form_toggle_sits_in_panel_header_row(self):
        rules = dict(css_rules(read("align.css")))
        t = rules[".uxformtog"]
        self.assertIn("top:calc(var(--panel-pad-y) + 1px); right:calc(var(--panel-pad-x) + 1px)", t)
        self.assertIn("padding-right:calc(var(--ibtn-sm) + var(--sp2, 8px))", rules[".uxleft > .panel:first-child > :is(.pu-head, h2:first-child)"])
        c = rules[".grid2.formcollapsed .uxformtog"]
        self.assertIn("top:calc((40px - 2px - var(--ibtn-sm)) / 2); right:calc((36px - 2px - var(--ibtn-sm)) / 2)", c)


class DialogTests(unittest.TestCase):
    def test_plain_dialogs_are_centred(self):
        rules = dict(css_rules(read("align.css")))
        self.assertIn("align-items:center; justify-content:center", rules[".dp-modal.dp-center"])
        self.assertIn("max-height:calc(100vh - 48px)", rules[".dp-modal.dp-center > .dp-modal-box"])
        self.assertIn('class: "dp-modal dp-center hidden", id: "privacyModal"', read("privacy.js"))
        self.assertIn('class: "dp-modal dp-center hidden", id: "updModal"', read("update.js"))
        self.assertIn("align-items:center", rules[".uxback.uxcenter"])
        self.assertIn('back.classList.add("uxcenter")', read("ux.js"))
        self.assertIn("(vh - ch) / 2) + \"px\"", read("tour.js"))
        xa = read("exportall.js")
        self.assertIn("display: flex; align-items: center; justify-content: center;", xa)
        self.assertIn("max-width: 96vw; max-height: 96vh;", xa)

    def test_import_sheet_anchors_to_its_button(self):
        js = read("data.js")
        src = re.search(r"function dpAnchorModal\(m, btn\) \{[\s\S]*?\n\}", js).group(0)
        r = run_node("""
const props = {};
const m = { style: { setProperty: (k, v) => { props[k] = v; }, removeProperty: (k) => { delete props[k]; } } };
global.window = { innerWidth: 1280, innerHeight: 800 };
""" + src + """
dpAnchorModal(m, { getBoundingClientRect: () => ({ left: 1000, right: 1100, top: 90, bottom: 122, width: 100, height: 32 }) });
const a = Object.assign({}, props);
dpAnchorModal(m, { getBoundingClientRect: () => ({ left: 1200, right: 1290, top: 90, bottom: 122, width: 90, height: 32 }) });
const b = Object.assign({}, props);
dpAnchorModal(m, null);
console.log(JSON.stringify({ a, b, c: props }));
""")
        self.assertEqual(r["a"], {"--anchor-top": "130px", "--anchor-right": "180px"})   # 按钮下 8px，右沿对齐
        self.assertEqual(r["b"]["--anchor-right"], "16px")                                # 按钮贴窗口右边：至少留 16px
        self.assertEqual(r["c"], {})
        css = dict(css_rules(read("align.css")))
        self.assertIn("var(--anchor-top", css[".dp-modal"])
        self.assertIn("var(--anchor-right", css[".dp-modal"])


class PopoverTests(unittest.TestCase):
    def test_tooltip_flips_inside_window(self):
        src = re.search(r"function uxPlaceTip\(tip, x, y\) \{[\s\S]*?\n\}", read("ux.js")).group(0)
        r = run_node("""
global.window = { innerWidth: 1000, innerHeight: 700 };
""" + src + """
const tip = { offsetWidth: 200, offsetHeight: 80, style: {} };
const at = (x, y) => { uxPlaceTip(tip, x, y); return [tip.style.left, tip.style.top]; };
console.log(JSON.stringify({ mid: at(100, 100), right: at(950, 100), bottom: at(100, 680), corner: at(990, 690) }));
""")
        self.assertEqual(r["mid"], ["114px", "114px"])
        self.assertEqual(r["right"], ["736px", "114px"])      # 右边放不下：翻到指针左边
        self.assertEqual(r["bottom"], ["114px", "586px"])     # 下边放不下：翻到指针上面
        self.assertEqual(r["corner"], ["776px", "596px"])

    def test_picker_pane_shifts_left_instead_of_overflowing(self):
        src = re.search(r"function uxFitPane\(anchor, pane, gap = 6\) \{[\s\S]*?\n\}", read("ux.js")).group(0)
        r = run_node("""
global.window = { innerWidth: 1000, innerHeight: 800 };
global.document = { documentElement: { clientHeight: 800, clientWidth: 1000 } };
""" + src + """
const mk = (left) => ({ getBoundingClientRect: () => ({ left, right: left + 300, top: 100, bottom: 140 }) });
const pane = () => ({ scrollHeight: 300, offsetWidth: 560, style: {}, classList: { toggle() {} } });
const p1 = pane(); uxFitPane(mk(200), p1);
const p2 = pane(); uxFitPane(mk(700), p2);
console.log(JSON.stringify({ fits: p1.style.left, shifted: p2.style.left }));
""")
        self.assertEqual(r["fits"], "")
        self.assertEqual(r["shifted"], "-268px")   # 700 + 560 − (1000 − 8) = 268

    def test_figure_menu_clamped_both_ways(self):
        js = read("figstyle.js")
        self.assertIn("Math.max(8, Math.min(window.innerHeight - h2 - 8, top0))", js)
        self.assertIn("Math.max(8, Math.min(window.innerWidth - pw - 8, r.right - pw))", js)
        self.assertIn("max-width:min(440px, calc(100vw - 16px))", read("figstyle.css"))


class FormControlTests(unittest.TestCase):
    def test_checkboxes_centred_with_labels(self):
        rules = dict(css_rules(read("align.css")))
        r = rules["input[type=checkbox], input[type=radio]"]
        for need in ("width:auto", "padding:0", "margin-top:0", "margin-bottom:0", "vertical-align:middle"):
            self.assertIn(need, r)

    def test_section_chevron_is_a_square_svg(self):
        rules = dict(css_rules(read("align.css")))
        r = rules["details.dp-sec > summary::before"]
        self.assertIn('content:""', r)
        self.assertIn("width:var(--icon-xs); height:var(--icon-xs)", r)
        self.assertIn("transform-origin:50% 50%", r)
        self.assertIn("-webkit-mask:", r)


if __name__ == "__main__":
    unittest.main()
