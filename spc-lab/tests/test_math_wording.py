"""界面措辞与数学排版（第 4 轮）：
1. 用户看得到的地方不再写“与 Minitab 相同 / as Minitab”之类的话（界面、翻译表、解读文字、统计模块、用户文档）；
2. mathtext.js / mathui.js 能把常见写法排成真正的上下标（x 带下标 t，而不是“x_t”原文）；
3. 界面文字（index.html、翻译表、改过的脚本和解读）里不再有 $...$ 之外的“x_t”式原文。"""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LAB = ROOT / "spc-lab"
PKG = LAB / "spc_lab"
STATIC = PKG / "studio" / "static"
HAVE_NODE = shutil.which("node") is not None

# 只在开发者文档里保留的对比（不进界面）：改版方案里的竞品对照表
MINITAB_ALLOWED = {ROOT / "docs" / "改版方案.md"}

# 有意保留原文的字符串：输入语法示例（用户就是要照这个格式输入），以及别的模块负责的结构图说明
RAW_ALLOW = (
    "各时刻相互独立", "Independent over time",   # 结构图示（structviz.js 负责）
    "每行一个公式，例如",                        # 方法设计页：LaTeX 输入框的占位示例
    "也可写 e 或 e_x2",                          # 因果图：方程输入语法
    "param lam = 0.1",                           # 方法设计页：公式写法的代码模板
)
RAW_RE = re.compile(r"(?<![A-Za-z0-9_.$\\])(?:[A-Za-z]|[σμλφθρδαβγεκτψω])_(?:\{|[A-Za-z0-9])|\bXbar\b|\bX-bar\b|x ?杠")


def outside_math(s):
    """去掉 $...$ 里的内容（\\$ 是普通美元符号）。"""
    out, inside, i = [], False, 0
    while i < len(s):
        c = s[i]
        if c == "\\" and i + 1 < len(s) and s[i + 1] == "$":
            i += 2
            continue
        if c == "$":
            inside = not inside
        elif not inside:
            out.append(c)
        i += 1
    return "".join(out)


def strip_fields(s):
    """f 字符串：去掉 {表达式} 占位（LaTeX 的花括号写成 {{ }}，先保护起来）。"""
    s = s.replace("{{", "\x01").replace("}}", "\x02")
    s = re.sub(r"\{[^{}]*\}", "0", s)
    return s.replace("\x01", "{").replace("\x02", "}")


STR_RE = re.compile(r'"(?:[^"\\\n]|\\.)*"|\'(?:[^\'\\\n]|\\.)*\'|`(?:[^`\\]|\\.)*`')


def visible_strings(src):
    """脚本里像界面文字的字符串字面量（含中文或空格）。"""
    for m in STR_RE.finditer(src):
        s = m.group(0)[1:-1]
        if re.search(r"[一-鿿]| ", s):
            yield src.count("\n", 0, m.start()) + 1, s


class NoMinitabWording(unittest.TestCase):
    def files(self):
        fs = [STATIC / "index.html", ROOT / "README.md"]
        fs += sorted(STATIC.glob("*.js"))
        fs += sorted((PKG / "studio").glob("*.py")) + sorted((PKG / "stats").glob("*.py"))
        fs += sorted((ROOT / "docs").glob("*.md"))
        return [f for f in fs if f.is_file() and f not in MINITAB_ALLOWED]

    def test_no_minitab_anywhere_user_facing(self):
        bad = []
        for f in self.files():
            for i, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
                if "Minitab" in line:
                    bad.append(f"{f.relative_to(ROOT)}:{i}")
        self.assertEqual(bad, [], "这些地方还写着 Minitab：\n" + "\n".join(bad))

    def test_sigma_method_option_is_short_and_standard(self):
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        m = re.search(r'<option value="auto">([^<]*)</option>', html)
        self.assertIsNotNone(m)
        self.assertEqual(m.group(1), "默认：X̄-R 用 R̄/d₂，X̄-S 用 S̄/c₄，EWMA、CUSUM、MA 用合并标准差")
        i18n = (STATIC / "i18n.js").read_text(encoding="utf-8")
        self.assertIn('"默认：X̄-R 用 R̄/d₂，X̄-S 用 S̄/c₄，EWMA、CUSUM、MA 用合并标准差": "Default: R̄/d₂ for X̄-R', i18n)
        self.assertIn("Montgomery", html[html.index('id="ccMethod"') - 10:html.index('id="ccMethod"') + 200])


class NoRawMathInUi(unittest.TestCase):
    def check(self, label, items):
        bad = []
        for where, s in items:
            if any(a in s for a in RAW_ALLOW):
                continue
            if RAW_RE.search(outside_math(s)):
                bad.append(f"{label}:{where}: {s[:90]}")
        return bad

    def test_index_html_visible_text(self):
        from html.parser import HTMLParser
        found = []

        class P(HTMLParser):
            stack = []

            def handle_starttag(self, tag, attrs):
                self.stack.append(tag)
                for k, v in attrs:
                    if k in ("title", "placeholder", "aria-label", "data-math", "label") and v:
                        found.append((self.getpos()[0], v))

            def handle_endtag(self, tag):
                if self.stack and self.stack[-1] == tag:
                    self.stack.pop()

            def handle_data(self, d):
                if not (self.stack and self.stack[-1] in ("script", "style")) and d.strip():
                    found.append((self.getpos()[0], d))

        P().feed((STATIC / "index.html").read_text(encoding="utf-8"))
        self.assertEqual(self.check("index.html", found), [])

    def test_i18n_and_converted_scripts(self):
        bad = []
        for name in ("i18n.js", "cc.js", "cases.js", "help.js", "home.js", "tour.js", "explainers.js", "quality.js",
                     "method.js", "causal.js", "common.js", "report.js", "flow.js", "guide.js"):
            bad += self.check(name, visible_strings((STATIC / name).read_text(encoding="utf-8")))
        self.assertEqual(bad, [], "\n".join(bad))

    def test_interpretation_texts(self):
        bad = []
        interp = sorted(f"studio/interpret/{f.name}" for f in (PKG / "studio" / "interpret").glob("*.py"))
        for rel in (*interp, "studio/quality_interpret.py", "studio/samples.py", "studio/realcases.py"):
            src = (PKG / rel).read_text(encoding="utf-8")
            # 只看 b.add / b.check / b.headline 等调用里的字面量和 zh/en 说明，不看文档字符串
            items = [(ln, strip_fields(s)) for ln, s in visible_strings(src) if not s.startswith('""')]
            bad += self.check(rel, items)
        self.assertEqual(bad, [], "\n".join(bad))

    def test_chart_names_use_xbar_symbol(self):
        from spc_lab.stats import control
        self.assertEqual(control.CHARTS["xbar_r"]["zh"], "X̄-R 图（均值-极差）")
        self.assertEqual(control.CHARTS["xbar_s"]["en"], "X̄-S chart")


class MathRendererWiring(unittest.TestCase):
    def test_script_order_and_hooks(self):
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        a, b, c = (html.index(f'src="/static/{n}"') for n in ("mathtext.js", "mathui.js", "common.js"))
        self.assertLess(a, b)
        self.assertLess(b, c)
        self.assertLess(html.index('src="/static/i18n.js"'), b)
        common = (STATIC / "common.js").read_text(encoding="utf-8")
        self.assertIn('mathInto(el("div", { class: "ihl" }), d.headline, { live: false })', common)
        self.assertIn("if (typeof mathInto !== \"function\") var mathInto", common)   # 单独跑脚本的测试里退化成纯文字
        report = (STATIC / "report.js").read_text(encoding="utf-8")
        self.assertIn("dataset.plain", report)
        # 静态 HTML 的公式标签：data-math 源文要有英文译文，且带 data-noi18n
        self.assertIn('data-noi18n data-math="控制限宽度 $L$（$\\sigma_z$ 的倍数）"', html)
        i18n = (STATIC / "i18n.js").read_text(encoding="utf-8")
        self.assertIn('"控制限宽度 $L$（$\\\\sigma_z$ 的倍数）": "Limit width $L$ (multiples of $\\\\sigma_z$)"', i18n)

    def test_interpretation_strings_carry_math(self):
        src = "".join(f.read_text(encoding="utf-8") for f in sorted((PKG / "studio" / "interpret").glob("*.py")))
        self.assertIn("$\\\\sigma_z$", src)
        self.assertIn("$\\\\sigma_{{\\\\bar{{x}}}}$", src)
        from spc_lab.stats import control_ext
        self.assertIn("$\\\\pm", (PKG / "stats" / "control_ext.py").read_text(encoding="utf-8"))
        self.assertTrue(control_ext)


class ReportDocxMath(unittest.TestCase):
    def test_insight_math_becomes_word_equation(self):
        import io
        import xml.dom.minidom
        import zipfile
        from spc_lab.studio import report
        rep = {"title": "t", "items": [{"title": "x", "page": "cc", "time": "", "blocks": [
            {"type": "insight", "level": "warn", "label": "需注意", "headline": "离散比 σ_z ≈ 1.2",
             "headline_tex": "离散比 $\\sigma_z$ ≈ 1.2",
             "sections": [{"title": "主要发现", "items": [
                 {"ok": None, "text": "Laney σ_z = 1.2", "tex": "Laney 调整系数 $\\sigma_z$ = 1.2"},
                 {"ok": True, "text": "没有公式的一句"}]}]}]}]}
        d = zipfile.ZipFile(io.BytesIO(report.build_docx(rep))).read("word/document.xml").decode("utf-8")
        xml.dom.minidom.parseString(d)
        self.assertEqual(d.count("<m:oMath"), 2)
        self.assertNotIn("σ_z", d)
        self.assertIn("没有公式的一句", d)


@unittest.skipUnless(HAVE_NODE, "需要 node")
class MathTextNode(unittest.TestCase):
    def run_js(self, body):
        js = ("const vm = require('vm'), fs = require('fs'); global.window = global;"
              f"const dir = {json.dumps(str(STATIC))};"
              "global.LANG = 'zh'; global.I18N = {}; global.tr = (s) => (LANG === 'en' && I18N[String(s).trim()] !== undefined ? I18N[String(s).trim()] : s);"
              "for (const f of ['mathtext.js', 'mathui.js']) vm.runInThisContext(fs.readFileSync(dir + '/' + f, 'utf8'), { filename: f });"
              + body)
        out = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        return json.loads(out.stdout)

    def test_main_patterns(self):
        r = self.run_js(r"""
const M = require(dir + '/mathtext.js');
console.log(JSON.stringify({
  xt: M.html('$x_t$'), at1: M.html('$a_{t-1}$'), sig: M.html('$\\sigma_z$'), xbar: M.html('$\\bar{X}$'),
  hat: M.html('$\\hat{\\sigma}=\\bar{R}/d_2$'), t2: M.html('$T^2$'), mixed: M.html('各时刻相互独立：$x_t$ 只由当期噪声 $a_t$ 决定'),
  esc: M.html('<b>$x_t$</b>'),
  p_xt: M.plain('$x_t$'), p_at1: M.plain('$a_{t-1}$'), p_d2: M.plain('$\\bar{R}/d_2$'), p_t2: M.plain('$T^2$'),
  p_mu0: M.plain('$\\mu_0$'), p_sig0: M.plain('$\\sigma_0$'),
  ui: mathHtml('离散比 $\\sigma_z$（≈1 正常）'), uiPlain: mathPlain('$x_{t-1}$'),
}));""")
        self.assertIn("<i>x</i><sub><i>t</i></sub>", r["xt"])
        self.assertIn("<i>a</i><sub><i>t</i>−1</sub>", r["at1"])
        self.assertIn("<i>σ</i><sub><i>z</i></sub>", r["sig"])
        self.assertIn('class="mt-bar"', r["xbar"])
        self.assertIn('data-acc="^"', r["hat"])
        self.assertIn("<sub>2</sub>", r["hat"])
        self.assertIn("<sup>2</sup>", r["t2"])
        self.assertNotIn("x_t", r["mixed"])
        self.assertIn("各时刻相互独立", r["mixed"])
        self.assertIn("&lt;b&gt;", r["esc"])          # $ 外面的文字照样转义
        self.assertEqual(r["p_xt"], "xₜ")
        self.assertEqual(r["p_at1"], "aₜ₋₁")
        self.assertEqual(r["p_d2"], "R̄/d₂")
        self.assertEqual(r["p_t2"], "T²")
        self.assertEqual(r["p_mu0"], "μ₀")
        self.assertEqual(r["p_sig0"], "σ₀")
        self.assertIn("<sub><i>z</i></sub>", r["ui"])
        self.assertEqual(r["uiPlain"], "xₜ₋₁")

    def test_math_into_attributes(self):
        r = self.run_js(r"""
const mk = () => { const a = {}; return { attrs: a, dataset: {}, innerHTML: "", textContent: "",
  setAttribute(k, v) { a[k] = String(v); }, getAttribute(k) { return k in a ? a[k] : null; },
  hasAttribute(k) { return k in a; }, removeAttribute(k) { delete a[k]; } }; };
const n = mk(); mathInto(n, '离散比 $\\sigma_z$');
const live = { html: n.innerHTML, attrs: { ...n.attrs }, plain: n.dataset.plain, tex: n.dataset.tex };
mathInto(n, '普通文字');
const back = { text: n.textContent, attrs: { ...n.attrs }, plain: n.dataset.plain };
const k = mk(); k.setAttribute('data-noi18n', '1'); mathInto(k, '$x_t$', { live: false }); mathInto(k, '无公式', { live: false });
console.log(JSON.stringify({ live, back, keep: { ...k.attrs } }));""")
        self.assertIn("<sub><i>z</i></sub>", r["live"]["html"])
        self.assertEqual(r["live"]["attrs"]["data-math"], "离散比 $\\sigma_z$")
        self.assertIn("data-noi18n", r["live"]["attrs"])
        self.assertEqual(r["live"]["tex"], "离散比 $\\sigma_z$")
        self.assertEqual(r["back"]["text"], "普通文字")
        self.assertEqual(r["back"]["attrs"], {})                  # 自己加的 data-math / data-noi18n 都拿掉，交回 i18n 翻译
        self.assertEqual(r["keep"], {"data-noi18n": "1"})         # 调用方原有的 data-noi18n 保留

    def test_translate_then_render(self):
        r = self.run_js(r"""
LANG = 'en'; I18N['控制限宽度 $L$（$\\sigma_z$ 的倍数）'] = 'Limit width $L$ (multiples of $\\sigma_z$)';
console.log(JSON.stringify({ en: mathHtml('控制限宽度 $L$（$\\sigma_z$ 的倍数）') }));""")
        self.assertTrue(r["en"].startswith("Limit width "))
        self.assertIn("<sub><i>z</i></sub>", r["en"])


if __name__ == "__main__":
    unittest.main()
