"""界面设计系统（tokens.css 和各样式文件）：没有真浏览器，这里检查规则本身。

- tokens.css 第一个加载，定义整套变量（间距、圆角、字号、字重、行高、控件高度、阴影、层级、动效、颜色）；深色模式重新定义同一组颜色变量；
- 界面样式（各 .css 文件、脚本注入的 <style>、行内 style）里不再直接写颜色值，只用变量（图表“纸面”配色、导出文件里的样式例外，逐条列出）；
- 正文类颜色对比度按 WCAG 2.1 公式现算：浅色、深色两套都 ≥ 4.5:1（AA）；
- 所有可操作的元素都有键盘焦点样式；按钮、输入框的高度由变量算出来正好是 32px / 28px；
- 计算中的按钮转圈（aria-busy）、表格疏密、跳到正文、侧栏当前页在 node 里用假 DOM 跑一遍。
"""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

STATIC = Path(__file__).resolve().parents[1] / "spc_lab" / "studio" / "static"
HAVE_NODE = bool(shutil.which("node"))
UI_CSS = ("console.css", "ux.css", "uxextra.css", "align.css", "canvaskit.css", "figstyle.css", "plates.css")
COLOR = re.compile(r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(")


def read(name):
    return (STATIC / name).read_text(encoding="utf-8")


def strip_comments(css):
    return re.sub(r"/\*[\s\S]*?\*/", "", css)


def block(css, selector):
    """取出某个选择器（精确匹配）后面花括号里的声明。"""
    m = re.search(r"(?:^|\n|\})\s*" + re.escape(selector) + r"\s*\{([^{}]*)\}", css)
    return m.group(1) if m else None


def decls(body):
    out = {}
    for part in body.split(";"):
        if ":" in part:
            k, v = part.split(":", 1)
            out[k.strip()] = v.strip()
    return out


def token_sets():
    """tokens.css 的浅色（:root）和深色（:root[data-theme="dark"]）两套变量。"""
    css = strip_comments(read("tokens.css"))
    light = decls(block(css, ":root"))
    dark = dict(light)
    dark.update(decls(block(css, ':root[data-theme="dark"]')))
    return light, dark


def resolve(tokens, name, depth=0):
    v = tokens[name]
    m = re.fullmatch(r"var\((--[\w-]+)(?:\s*,[^)]*)?\)", v)
    if m and depth < 12:
        return resolve(tokens, m.group(1), depth + 1)
    return v


def luminance(hex_):
    h = hex_.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    rgb = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contrast(a, b):
    la, lb = sorted([luminance(a), luminance(b)], reverse=True)
    return (la + 0.05) / (lb + 0.05)


class TokenFileTests(unittest.TestCase):
    def test_tokens_css_loads_first(self):
        for page in ("index.html", "login.html"):
            links = re.findall(r'<link rel="stylesheet" href="/static/([\w.]+)">', read(page))
            self.assertEqual(links[:2], ["tokens.css", "console.css"], page)

    def test_every_token_group_is_defined(self):
        light, _ = token_sets()
        groups = {
            "间距": ["--sp1", "--sp2", "--sp3", "--sp4", "--sp5", "--sp6", "--sp7", "--sp8"],
            "圆角": ["--r-xs", "--r-sm", "--r-md", "--r-lg", "--r-pill"],
            "字号": ["--fs-2xs", "--fs-xs", "--fs-sm", "--fs-md", "--fs-lg", "--fs-xl", "--fs-2xl"],
            "字重": ["--fw-regular", "--fw-medium", "--fw-semibold", "--fw-bold"],
            "行高": ["--lh-tight", "--lh-snug", "--lh-base", "--lh-control"],
            "字体": ["--font-sans", "--font-mono"],
            "控件高度": ["--h-xs", "--h-sm", "--h-md", "--h-lg"],
            "阴影": ["--shadow-xs", "--shadow-1", "--shadow-2", "--shadow-3", "--shadow-4"],
            "层级": ["--z-sticky", "--z-sidebar", "--z-dropdown", "--z-tooltip", "--z-modal", "--z-overlay", "--z-popover", "--z-toast", "--z-top"],
            "动效": ["--dur-fast", "--dur-base", "--dur-slow", "--ease", "--ease-out"],
            "文字": ["--text", "--text-strong", "--text-2", "--text-muted", "--text-on-accent", "--text-link"],
            "底色": ["--surface-page", "--surface", "--surface-subtle", "--surface-sunken", "--surface-hover", "--surface-selected"],
            "边框": ["--border", "--border-strong", "--focus-ring", "--focus-outline"],
            "主色": ["--accent", "--accent-hover", "--accent-active", "--accent-subtle", "--accent-text"],
            "语义色": [f"--{k}{s}" for k in ("success", "warning", "danger", "info") for s in ("", "-text", "-bg", "-border")],
        }
        for group, names in groups.items():
            for n in names:
                self.assertIn(n, light, f"{group}：{n}")

    def test_spacing_is_on_a_4px_grid(self):
        light, _ = token_sets()
        for i in range(1, 9):
            px = int(light[f"--sp{i}"].rstrip("px"))
            self.assertEqual(px % 4, 0, f"--sp{i}={px}")
        for k in ("--h-xs", "--h-sm", "--h-md", "--h-lg", "--r-xs", "--r-sm", "--r-md", "--r-lg"):
            self.assertEqual(int(light[k].rstrip("px")) % 2, 0, k)

    def test_reduced_motion_zeroes_durations(self):
        css = read("tokens.css")
        m = re.search(r"@media \(prefers-reduced-motion: reduce\) \{\s*:root \{([^}]*)\}", css)
        self.assertIsNotNone(m)
        for k in ("--dur-fast", "--dur-base", "--dur-slow"):
            self.assertIn(k + ":0ms", m.group(1).replace(" ", ""))

    def test_dark_mode_redefines_every_colour_role(self):
        css = strip_comments(read("tokens.css"))
        dark = decls(block(css, ':root[data-theme="dark"]'))
        roles = ["--text", "--text-strong", "--text-2", "--text-muted", "--text-link", "--text-on-accent", "--surface-page", "--surface",
                 "--surface-subtle", "--surface-sunken", "--surface-hover", "--surface-selected", "--border", "--border-strong",
                 "--accent", "--accent-hover", "--accent-subtle", "--accent-text", "--focus-ring", "--overlay"]
        roles += [f"--{k}{s}" for k in ("success", "warning", "danger", "info") for s in ("", "-text", "-bg", "-border")]
        roles += ["--shadow-1", "--shadow-2", "--shadow-3", "--shadow-4"]
        for r in roles:
            self.assertIn(r, dark, r)
        # 深色模式只在 tokens.css 里换变量：ux.css 不再逐个元素覆盖背景色（原来的长列表会把主按钮也盖成面板色）
        ux = read("ux.css")
        self.assertNotRegex(ux, r':root\[data-theme="dark"\] button[,\s]')
        self.assertNotRegex(ux, r':root\[data-theme="dark"\] \{[^}]*--ink:')

    def test_legacy_names_point_at_tokens(self):
        light, _ = token_sets()
        for old, new in (("--green", "--accent"), ("--ink", "--text"), ("--muted", "--text-muted"), ("--line", "--border"),
                         ("--panel", "--surface"), ("--bg", "--surface-page"), ("--bad", "--danger"), ("--warn", "--warning"),
                         ("--good", "--success"), ("--radius", "--r-md"), ("--shadow", "--shadow-1")):
            self.assertEqual(light[old], f"var({new})", old)
        # 这些名字只在 tokens.css 的 :root 里定义（figstyle.css 在图里局部改 --green 等是让图例和图同色，不算）
        for f in UI_CSS:
            css = strip_comments(read(f))
            for root in re.findall(r":root(?:\[[^\]]*\])?\s*\{([^{}]*)\}", css):
                for old in ("--green", "--ink", "--muted", "--line", "--panel", "--mint", "--sp2", "--fs-sm", "--bg", "--accent"):
                    self.assertNotRegex(root, r"(?<![\w-])" + re.escape(old) + r"\s*:", f"{f} 又定义了 {old}")

    def test_every_variable_used_is_defined(self):
        defined = set()
        for f in STATIC.glob("*.css"):
            defined |= set(re.findall(r"(--[\w-]+)\s*:", f.read_text(encoding="utf-8")))
        dynamic = {"--c", "--sw", "--mc", "--ml", "--field-min", "--formw", "--anchor-top", "--anchor-right", "--cell-py", "--cell-px",
                   "--fs-c", "--fs-cN", "--fs-grad1", "--fs-grad2"}
        missing = {}
        for f in list(STATIC.glob("*.css")) + list(STATIC.glob("*.js")):
            if f.name == "i18n.js":
                continue
            for v in re.findall(r"var\((--[\w-]+)", f.read_text(encoding="utf-8")):
                if v not in defined and v not in dynamic:
                    missing.setdefault(f.name, set()).add(v)
        self.assertEqual(missing, {})


class NoHardCodedColourTests(unittest.TestCase):
    def test_ui_css_files_use_tokens_only(self):
        allowed = set()
        for f in ("console.css", "ux.css", "uxextra.css", "align.css", "canvaskit.css", "plates.css"):
            css = strip_comments(read(f))
            css = re.sub(r'url\("data:[^"]*"\)', "url()", css)          # 内嵌 SVG（下拉箭头、折叠箭头的遮罩）
            for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
                sel = sel.strip().split("\n")[-1].strip()
                if COLOR.search(body) and (f, sel) not in allowed:
                    self.fail(f"{f}：{sel} 里写了颜色值：{COLOR.findall(body)}")

    def test_figstyle_only_keeps_figure_palettes(self):
        css = strip_comments(read("figstyle.css"))
        for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
            sel = sel.strip()
            if not COLOR.search(body):
                continue
            if sel == ":root":     # --fs-* 图表样式变量（导出的论文图用）
                self.assertTrue(all(k.startswith("--fs-") for k, v in decls(body).items() if COLOR.search(v)), body)
                continue
            self.assertRegex(sel, r"^(html\.fs-|\.fs-thumb)", f"figstyle.css：{sel} 是界面元素，应使用 tokens.css 的变量")

    def test_injected_and_inline_styles_use_tokens(self):
        # 导出文件（独立的报告网页、导出的 SVG）和图本身的绘制（数据配色）不算界面样式
        skip_files = {"i18n.js", "report.js", "diagstyle.js", "figstyle.js", "simfigs.js"}
        allowed = [("common.js", "fill:#4a564f"),             # 导出 SVG 里的文字颜色（离开界面也要能看）
                   ("explainability.js", "--sw:#bbbbbb"),      # 图例色块 = 图里“交互 / 未分配”那一段的颜色
                   ("structviz.js", "stroke:#fff")]            # 图里文字的白色描边（纸面上）
        bad = []
        for f in sorted(STATIC.glob("*.js")):
            if f.name in skip_files:
                continue
            src = f.read_text(encoding="utf-8")
            for m in re.finditer(r"`[^`]*`|\"(?:[^\"\\\n]|\\.)*\"|'(?:[^'\\\n]|\\.)*'", src):
                s = m.group(0)
                for d in re.finditer(r"([a-zA-Z-]+)\s*:\s*([^;{}`\"']*(?:#[0-9a-fA-F]{3,8}\b|rgba?\()[^;{}`\"']*)", s):
                    frag = d.group(0)
                    if any(f.name == af and a in frag for af, a in allowed):
                        continue
                    bad.append(f"{f.name}: {frag[:80]}")
            # 行内颜色：el.style.color = "#…" 之类
            for m in re.finditer(r"\.style\.(?:color|background|backgroundColor|borderColor|border)\s*=\s*([^;\n]+)", src):
                if COLOR.search(m.group(1)) and "diverging" not in m.group(1):
                    bad.append(f"{f.name}: {m.group(0)[:80]}")
        self.assertEqual(bad, [])

    def test_no_colour_fallbacks_left_in_scripts(self):
        # var(--x, #色值) 的兜底色已经没有必要（tokens.css 总是先加载），留着会和变量对不上
        for f in sorted(STATIC.glob("*.js")):
            if f.name in ("i18n.js", "report.js", "explainability.js"):
                continue
            self.assertNotRegex(f.read_text(encoding="utf-8"), r"var\(--[\w-]+,\s*#[0-9a-fA-F]", f.name)
        for f in UI_CSS:
            self.assertNotRegex(read(f), r"var\(--[\w-]+,\s*#[0-9a-fA-F]", f)


class ContrastTests(unittest.TestCase):
    PAIRS = [
        ("--text", "--surface"), ("--text", "--surface-page"), ("--text", "--surface-subtle"), ("--text", "--surface-hover"),
        ("--text-strong", "--surface"), ("--text-2", "--surface"), ("--text-2", "--surface-subtle"),
        ("--text-muted", "--surface"), ("--text-muted", "--surface-page"), ("--text-muted", "--surface-subtle"),
        ("--text-muted", "--surface-sunken"), ("--text-muted", "--surface-hover"),
        ("--text-link", "--surface"), ("--text-link", "--surface-page"),
        ("--accent-text", "--accent-subtle"), ("--accent-text", "--surface-selected"), ("--accent-text", "--surface-hover"),
        ("--text-on-accent", "--accent"), ("--text-on-accent", "--accent-hover"), ("--text-on-accent", "--accent-active"),
        ("--text-on-accent", "--danger"),
        ("--success-text", "--success-bg"), ("--warning-text", "--warning-bg"), ("--danger-text", "--danger-bg"), ("--info-text", "--info-bg"),
        ("--success-text", "--surface"), ("--warning", "--surface"), ("--danger-text", "--surface"), ("--info-text", "--surface"),
        ("--purple-text", "--purple-bg"), ("--neutral-text", "--neutral-bg"), ("--text-inverse", "--surface-inverse"),
        ("--text-on-module", "--m0"), ("--text-on-module", "--m1"), ("--text-on-module", "--m2"), ("--text-on-module", "--m3"),
        ("--text-on-module", "--m4"), ("--text-on-module", "--m5"),
        ("--m0", "--m0l"), ("--m1", "--m1l"), ("--m2", "--m2l"), ("--m3", "--m3l"), ("--m4", "--m4l"), ("--m5", "--m5l"),
        ("--code-kw", "--surface"), ("--code-def", "--surface"), ("--code-str", "--surface"), ("--code-num", "--surface"),
        ("--code-comment", "--surface"), ("--code-var", "--surface"), ("--code-op", "--surface"),
    ]

    def check(self, tokens, label):
        low = []
        for fg, bg in self.PAIRS:
            a, b = resolve(tokens, fg), resolve(tokens, bg)
            self.assertRegex(a, r"^#[0-9a-fA-F]{3,6}$", f"{label} {fg}")
            self.assertRegex(b, r"^#[0-9a-fA-F]{3,6}$", f"{label} {bg}")
            r = contrast(a, b)
            if r < 4.5:
                low.append(f"{fg} {a} 在 {bg} {b} 上只有 {r:.2f}")
        self.assertEqual(low, [], label)

    def test_light_theme_meets_aa(self):
        self.check(token_sets()[0], "浅色")

    def test_dark_theme_meets_aa(self):
        self.check(token_sets()[1], "深色")

    def test_focus_colour_is_visible(self):
        # 焦点框（非文字元素）至少 3:1（WCAG 1.4.11）
        for tokens, label in zip(token_sets(), ("浅色", "深色")):
            for bg in ("--surface", "--surface-page"):
                self.assertGreaterEqual(contrast(resolve(tokens, "--focus-color"), resolve(tokens, bg)), 3, f"{label} {bg}")


class ControlTests(unittest.TestCase):
    def setUp(self):
        self.tokens = token_sets()[0]
        self.css = strip_comments(read("console.css"))

    def px(self, v):
        v = v.strip()
        m = re.fullmatch(r"var\((--[\w-]+)(?:,[^)]*)?\)", v)
        if m:
            v = resolve(self.tokens, m.group(1))
        return float(v.rstrip("px"))

    def height_of(self, selector):
        d = decls(block(self.css, selector))
        pad = d["padding"].split()
        return 2 * self.px(pad[0]) + self.px(d["line-height"]) + 2   # 上下内边距 + 行高 + 上下各 1px 边框

    def test_buttons_and_fields_have_token_heights(self):
        self.assertEqual(self.height_of("button"), self.px("var(--h-md)"))
        self.assertEqual(self.height_of(".btn-small"), self.px("var(--h-sm)"))
        self.assertEqual(self.height_of("input, select, textarea"), self.px("var(--h-md)"))
        # 顶栏的小按钮（align.css）和 .btn-small 一样高
        root = decls(block(strip_comments(read("align.css")), ":root"))
        self.assertEqual(root["--ctl-h-sm"], "var(--h-sm, 28px)")

    def test_button_hierarchy_and_states(self):
        for sel in ("button.primary", "button.primary:hover", "button.primary:active", "button.ghost", "button.danger",
                    "button.primary.danger", "button:disabled, button:disabled:hover", 'button[aria-busy="true"]',
                    'button[aria-busy="true"]::after', ".segmented", ".segmented > button:hover"):
            self.assertIsNotNone(block(self.css, sel), sel)
        busy = decls(block(self.css, 'button[aria-busy="true"]'))
        self.assertIn("transparent", busy["color"])        # 文字还在（撑住宽度），只是看不见：转圈时按钮不变宽也不变窄
        self.assertEqual(busy["position"], "relative")
        self.assertIn("prefers-reduced-motion", self.css[self.css.index("@keyframes btnspin"):][:300])

    def test_every_interactive_element_has_a_focus_style(self):
        ux = strip_comments(read("ux.css"))
        m = re.search(r"([^{}]*button:focus-visible[^{}]*)\{([^{}]*)\}", ux)
        self.assertIsNotNone(m)
        sel, body = m.group(1), m.group(2)
        for need in ("button:focus-visible", "a:focus-visible", "[tabindex]:focus-visible", "summary:focus-visible",
                     '[role="button"]:focus-visible', '[role="tab"]:focus-visible', '[role="menuitem"]:focus-visible',
                     "input[type=checkbox]:focus-visible", "input[type=radio]:focus-visible", "input[type=range]:focus-visible"):
            self.assertIn(need, sel)
        self.assertIn("outline:var(--focus-outline)", body)
        self.assertIsNotNone(block(ux, "input:focus-visible, select:focus-visible, textarea:focus-visible"))
        # 去掉了浏览器自带焦点框的地方都另有替代
        for f in list(STATIC.glob("*.css")) + list(STATIC.glob("*.js")):
            if f.name == "i18n.js":
                continue
            src = f.read_text(encoding="utf-8")
            for sel2, body2 in re.findall(r"([^{}`\"]+)\{([^{}]*outline:\s*(?:none|0)\b[^{}]*)\}", src):
                sel2 = sel2.strip().split("\n")[-1].strip()
                # 正文区本身（跳到正文后获得焦点，不需要框）、代码编辑框（整个框用 :focus-within 显示焦点，见下）
                ok = "box-shadow" in body2 or sel2 in ("main.content:focus", ".method-code textarea")
                self.assertTrue(ok, f"{f.name}: {sel2} 去掉了焦点框却没有替代")
        self.assertIn(".method-code:focus-within{border-color:var(--accent);box-shadow:var(--focus-ring)}", read("method.js"))

    def test_tables_use_tabular_figures_and_density(self):
        t = decls(block(self.css, "table"))
        self.assertEqual(t["font-variant-numeric"], "tabular-nums")
        cell = decls(block(self.css, "th, td"))
        self.assertEqual(cell["text-align"], "right")                     # 数字列右对齐，第一列左对齐
        self.assertIn("var(--cell-py", cell["padding"])
        self.assertIsNotNone(block(self.css, 'table.compact, :root[data-density="compact"] table'))
        self.assertIn("position:sticky", block(self.css, ".tablewrap th, .swtable-wrap th"))

    def test_sticky_run_bar_on_long_settings(self):
        html = read("index.html")
        for rid in ("anRun", "msaRun", "optRun", "fcRun"):
            self.assertIn(f'<div class="actions sticky"><button class="primary" id="{rid}">', html)
        self.assertIn("position:sticky; bottom:0", block(self.css, ".actions.sticky"))

    def test_stale_banner_is_calm(self):
        ux = strip_comments(read("ux.css"))
        d = decls(block(ux, ".uxstale"))
        self.assertEqual(d["background"], "var(--warning-bg)")
        self.assertEqual(d["color"], "var(--warning-text)")
        self.assertIn("var(--warning-solid)", d["border-left"])
        self.assertIn("var(--danger-bg)", block(ux, '.rsnote[data-state="failed"]'))


class ChromeTests(unittest.TestCase):
    def test_skip_link_and_main_landmark(self):
        html = read("index.html")
        body = html[html.index("<body>"):]
        self.assertTrue(body.split("\n")[1].startswith('<a class="skiplink" href="#main">'))
        self.assertIn('<main class="content" id="main" tabindex="-1">', html)
        css = strip_comments(read("console.css"))
        self.assertIsNotNone(block(css, ".skiplink:focus, .skiplink:focus-visible"))

    def test_page_header_can_hold_actions(self):
        css = strip_comments(read("console.css"))
        self.assertIsNotNone(block(css, ".pagehead > .pagehead-actions"))
        self.assertIn("var(--fs-2xl)", block(css, ".pagehead h1"))


FAKE = r"""
const attrs = (o) => ({ _a: {}, setAttribute(k, v) { this._a[k] = String(v); }, getAttribute(k) { return k in this._a ? this._a[k] : null; },
  removeAttribute(k) { delete this._a[k]; }, hasAttribute(k) { return k in this._a; } });
const observers = [];
global.MutationObserver = class { constructor(cb) { this.cb = cb; observers.push(this); } observe(t) { this.t = t; } disconnect() { this.off = true; } };
global.ResultState = undefined;
"""


@unittest.skipUnless(HAVE_NODE, "需要 node")
class BehaviourTests(unittest.TestCase):
    def run_js(self, code):
        r = subprocess.run(["node", "-e", code], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout.strip().splitlines()[-1])

    def test_busy_button_spins_until_enabled_again(self):
        js = read("common.js")
        src = re.search(r"function busy\(btn, msgEl, text\) \{[\s\S]*?\n\}\n// 按钮在计算期间[\s\S]*?function busyMark\(btn\) \{[\s\S]*?\n\}\nfunction fail\(btn, msgEl, e\) \{[\s\S]*?\n\}", js).group(0)
        out = self.run_js(FAKE + src + r"""
const b = Object.assign(attrs(), { disabled: false }), m = { className: "", textContent: "" };
busy(b, m, "…"); const during = b.getAttribute("aria-busy");
b.disabled = false; observers.forEach(o => { if (!o.off) o.cb(); }); const after = b.getAttribute("aria-busy");
busy(b, m, "…"); fail(b, m, new Error("x")); const failed = b.getAttribute("aria-busy");
console.log(JSON.stringify({ during, after, failed, cls: m.className }));
""")
        self.assertEqual(out, {"during": "true", "after": None, "failed": None, "cls": "msg err"})

    def test_density_toggle(self):
        src = re.search(r"const UX_DENSITY_KEY = \"spc-density\";[\s\S]*?\nif \(typeof lsGet", read("ux.js")).group(0)[:-len("\nif (typeof lsGet")]
        out = self.run_js(r"""
const store = {}; global.lsSet = (k, v) => { store[k] = v; };
global.document = { documentElement: { dataset: {} } };
""" + src + r"""
uxSetDensity("compact"); const a = document.documentElement.dataset.density;
uxSetDensity("normal"); const b = document.documentElement.dataset.density;
console.log(JSON.stringify({ a, b: b === undefined ? null : b, saved: store["spc-density"] }));
""")
        self.assertEqual(out, {"a": "compact", "b": None, "saved": "normal"})
        self.assertIn('["表格：紧凑", "table", () => uxSetDensity("compact")]', read("ux.js"))

    def test_nav_marks_current_page(self):
        src = re.search(r"function uxNavCurrent\(\) \{[\s\S]*?\n\}", read("ux.js")).group(0)
        out = self.run_js(FAKE + r"""
const btns = ["home", "sim", "cc"].map(t => Object.assign(attrs(), { dataset: { tab: t } }));
let handler = null;
global.document = { querySelectorAll: () => btns, querySelector: () => btns[1], addEventListener: (k, f) => { handler = f; } };
""" + src + r"""
uxNavCurrent(); const first = btns.map(b => b.getAttribute("aria-current"));
handler({ detail: { name: "cc" } }); const second = btns.map(b => b.getAttribute("aria-current"));
console.log(JSON.stringify({ first, second }));
""")
        self.assertEqual(out, {"first": [None, "page", None], "second": [None, None, "page"]})

    def test_no_page_hidden_behind_a_more_button(self):
        """左侧目录默认只展开当前模块（行为见 test_home_page.py）；展开后列出它的全部页面，没有“更多”再藏一层"""
        read = lambda n: (STATIC / n).read_text(encoding="utf-8")
        self.assertIn("navSetOpen(mod, st[mod.dataset.mod] === true);", read("common.js"))
        for f in ("ux.js", "ux.css", "plates.css"):
            self.assertNotIn("navextra", read(f))
            self.assertNotIn("navmore", read(f))

    def test_change_settings_button_stays_usable_on_stale_result(self):
        """结果过期时“改设置”仍可点（不归到导出按钮里一起停用），否则收起的设置栏打不开"""
        js = (STATIC / "resultstate.js").read_text(encoding="utf-8")
        body = js[js.index("function isExport(b) {"):js.index("function syncButtons(u) {")]
        self.assertLess(body.index('contains("setbtn")) return false'), body.index("rsoff) return true"))

    def test_home_auto_figures_skip_undrawable_data_without_failed_request(self):
        """“当前项目”页自动挑图：一列全相同的数据画不了，返回原因而不是请求出错；正常数据的结果和不带这个选项时一样"""
        import numpy as np
        from spc_lab.studio import analysis
        from spc_lab.studio.store import STORE
        ds = STORE.add("常数列", {"x": np.full(20, 5.0), "y": np.array([1.0, 2.0, 1.5, 2.2, 1.1, 1.9, 1.4, 2.1, 1.3, 1.8] * 2)}, "test")
        q = {"dataset": ds.id, "chart": "imr", "column": "x", "limits_from": "estimate"}
        with self.assertRaises(ValueError):
            analysis.control_chart(q)
        self.assertIn("标准差", analysis.control_chart({**q, "try_only": True})["error"])
        ok = {**q, "column": "y"}
        self.assertEqual(analysis.control_chart(ok)["panels"], analysis.control_chart({**ok, "try_only": True})["panels"])


if __name__ == "__main__":
    unittest.main()
