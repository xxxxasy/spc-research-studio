"""项目文件里夹带的 HTML / SVG 不能在页面里运行（全面检查报告 2.1 第 1 条）。

- sanitize.js：按白名单清理，去掉脚本、事件属性、危险链接、iframe/object/embed、foreignObject、带 url() 的样式；
- analysislog.js：分析记录读回时只经 sanitize.js 放进页面，不再用 innerHTML；
- server.py：页面安全策略的 script-src 不带 'unsafe-inline'；
- index.html：没有内嵌脚本、没有 on*= 事件属性；所有 static 里的 HTML 字符串也不用 on*= 事件属性。
"""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

from minidom_js import MINI_DOM

STATIC = Path(__file__).resolve().parents[1] / "spc_lab" / "studio" / "static"
HAVE_NODE = bool(shutil.which("node"))


def run_node(script: str):
    src = MINI_DOM + "\n" + (STATIC / "sanitize.js").read_text("utf-8") + "\n" + script
    out = subprocess.run(["node", "-"], input=src, capture_output=True, text=True, timeout=60)
    if out.returncode:
        raise AssertionError(out.stderr or out.stdout)
    return json.loads(out.stdout.strip().splitlines()[-1])


EVIL = {
    "img": '<img src=x onerror=alert(1)><p>正文</p>',
    "svgscript": '<svg><script>alert(1)</script><rect width="5" height="5"/></svg>',
    "slash": '<svg/onload=alert(1)><image/onerror=alert(1) href="x"/></svg>',
    "jsurl": '<a href="javascript:alert(1)">a</a><a href="JaVaScRiPt&#58;alert(1)">b</a><a href=" java&#x09;script:alert(1)">c</a>',
    "frames": '<iframe srcdoc="<script>alert(1)</script>"></iframe><object data="x.swf"></object><embed src="x"><p>留下</p>',
    "fo": '<svg><foreignObject><img src=x onerror=alert(1)><b>fo</b></foreignObject><circle r="2"/></svg>',
    "style": '<div style="background:url(http://evil.example/x)">a</div><div style="color:red">b</div>'
             '<div style="width:expression(alert(1))">c</div><div style="background:u\\72l(http://e/x)">d</div>',
    "anim": '<svg><animate attributeName="href" to="javascript:alert(1)"/><set attributeName="onload" to="alert(1)"/>'
            '<a href="#ok"><text>t</text></a></svg>',
    "form": '<form action="http://evil"><button formaction="x">b</button><input value="1"></form><p>p</p>',
    "meta": '<base href="http://evil/"><meta http-equiv="refresh" content="0;url=http://evil"><link rel="stylesheet" href="http://evil/a.css">'
            '<style>body{background:url(http://evil)}</style><p>m</p>',
    "data": '<img src="data:image/png;base64,iVBORw0KGgo="><img src="data:image/svg+xml;base64,PHN2Zz4=">'
            '<a href="data:text/html,<script>alert(1)</script>">d</a>',
    "tmpl": '<template><img src=x onerror=alert(1)></template><noscript><img src=x onerror=1></noscript><p>t</p>',
    "math": '<math><mi>x</mi><mo>=</mo><mn>1</mn><annotation-xml encoding="text/html"><img src=x onerror=1></annotation-xml></math>',
}


@unittest.skipUnless(HAVE_NODE, "需要 node")
class SanitizerTests(unittest.TestCase):
    def setUp(self):
        self.r = run_node("""
const evil = %s;
const out = {};
for (const [k, v] of Object.entries(evil)) { const box = mdoc.createElement("div"); SafeHTML.setHtml(box, v); out[k] = outer(box); }
const ok = mdoc.createElement("div");
SafeHTML.setHtml(ok, '<div class="figure"><div class="ftitle">均值图</div><div class="alog-figslot" data-fig="0"></div></div>'
  + '<table><thead><tr><th colspan="2">k</th></tr></thead><tbody><tr><td>ARL</td><td>370</td></tr></tbody></table>'
  + '<div class="insight good" id="repMsg"><div class="ihl">过程受控 <span class="mt"><i>x</i><sub>1</sub></span></div><ul><li>没有点出界</li></ul></div>'
  + '<details open><summary>说明</summary><p>文字 &lt;b&gt;</p></details><a href="https://example.org/a">链接</a>');
out.ok = outer(ok);
const svg = '<svg viewBox="0 0 10 10" width="10" xmlns:xlink="http://www.w3.org/1999/xlink"><defs><marker id="m" refX="1"><path d="M0 0"/></marker>'
  + '<linearGradient id="g"><stop offset="0" stop-color="#fff"/></linearGradient></defs>'
  + '<path d="M0 0L5 5" marker-end="url(#m)" fill="url(#g)" style="fill:url(&quot;http://127.0.0.1:8765/#g&quot;);stroke:red"/>'
  + '<use xlink:href="#m"/><use href="http://evil.example/#x"/><text x="1" class="lbl">均值</text><title>提示</title>'
  + '<style>text{font-size:11px}</style><style>@import url(http://evil)</style></svg>';
out.svg = outer((() => { const b = mdoc.createElement("div"); SafeHTML.setSvg(b, svg); return b; })());
out.svgStr = SafeHTML.svgString(svg);
out.svgStrEvil = SafeHTML.svgString('<p>x</p><svg onload="alert(1)"><script>alert(1)</script><image href="data:image/png;base64,AAAA" onerror="x"/></svg><svg>2</svg>');
out.svgNone = SafeHTML.svgString('<img src=x onerror=alert(1)>');
console.log(JSON.stringify(out));
""" % json.dumps(EVIL))

    def assertInert(self, s, *extra):
        low = s.lower()
        for bad in ("<script", "onerror", "onload", "javascript", "<iframe", "<object", "<embed", "foreignobject",
                    "<form", "<button", "<input", "<base", "<meta", "<link", "<animate", "<set", "srcdoc", "evil", "expression",
                    "<template", "<noscript", "annotation-xml") + extra:
            self.assertNotIn(bad, low, s)

    def test_malicious_entries_are_inert(self):
        for k, s in self.r.items():
            if k in ("ok",):
                continue
            with self.subTest(k=k):
                self.assertInert(s)

    def test_keeps_text_and_safe_parts(self):
        r = self.r
        self.assertIn("<p>正文</p>", r["img"])
        self.assertIn("<img></img>", r["img"])                         # 图片本身留下，src=x 被去掉
        self.assertIn("<rect", r["svgscript"])
        self.assertIn("<p>留下</p>", r["frames"])
        self.assertNotIn("<b>", r["fo"])                         # foreignObject 整个不要
        self.assertIn("<circle", r["fo"])
        self.assertIn('style="color:red"', r["style"])
        self.assertEqual(r["style"].count("style="), 1)          # 带 url / expression / 转义的样式都去掉
        self.assertIn('<a href="#ok">', r["anim"])
        self.assertIn("<p>p</p>", r["form"])
        self.assertIn("<p>m</p>", r["meta"])
        self.assertIn('src="data:image/png;base64,iVBORw0KGgo="', r["data"])
        self.assertNotIn("svg+xml", r["data"])
        self.assertNotIn("data:text", r["data"])
        self.assertIn("<mi>x</mi>", r["math"])
        self.assertIn('<a rel="noopener noreferrer" target="_blank">', r["jsurl"])

    def test_normal_result_html_survives(self):
        ok = self.r["ok"]
        for need in ('class="alog-figslot"', 'data-fig="0"', '<th colspan="2">', "<td>370</td>", 'class="insight good"',
                     "<sub>1</sub>", "<details open=\"\">", "文字 &lt;b&gt;", 'href="https://example.org/a"'):
            self.assertIn(need, ok)
        self.assertNotIn('id="repMsg"', ok)                      # HTML 里的 id 去掉，免得和页面元素撞车

    def test_svg_keeps_figure_features(self):
        s = self.r["svg"]
        for need in ('viewBox="0 0 10 10"', 'id="m"', 'refX="1"', 'marker-end="url(#m)"', 'fill="url(#g)"',
                     'style="fill:url(#g);stroke:red"', '<use href="#m">', "<text", "<title>提示</title>", "text{font-size:11px}"):
            self.assertIn(need, s)
        self.assertNotIn("@import", s)
        self.assertEqual(s.count("<use"), 2)
        self.assertIn("<use></use>", s)                          # 外部链接的 use 去掉了 href
        st = self.r["svgStr"]
        self.assertTrue(st.startswith('<svg xmlns="http://www.w3.org/2000/svg"'), st)
        self.assertNotIn("xlink", st)
        ev = self.r["svgStrEvil"]
        self.assertInert(ev)
        self.assertTrue(ev.startswith("<svg"))
        self.assertNotIn("<p>", ev)
        self.assertIn('href="data:image/png;base64,AAAA"', ev)
        self.assertNotIn(">2<", ev)                               # 只取第一个 svg
        self.assertEqual(self.r["svgNone"], "")


ALOG_HARNESS = r"""
const I18N_DICT = {}; let LANG = "zh"; const tr = (s) => s;
const store = {}; globalThis.localStorage = { getItem: k => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = String(v); }, removeItem: k => { delete store[k]; } };
class CustomEvent { constructor(t, o) { this.type = t; } }
class MutationObserver { observe() {} }
const requestAnimationFrame = () => 0;
mdoc.body = mdoc.createElement("body"); mdoc.addEventListener = () => {}; mdoc.dispatchEvent = () => {}; mdoc.querySelectorAll = () => [];
function el(tag, attrs = {}, text) { const e = mdoc.createElement(tag); for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  if (text !== undefined) e.textContent = text; e.onclick = null; return e; }
const $ = () => null; const table = () => el("table");
const PROJECT_HOOKS = {}; const PX_STORAGE_SKIP = [];
""" + "\n"


@unittest.skipUnless(HAVE_NODE, "需要 node")
class AnalysisLogRenderTests(unittest.TestCase):
    def test_project_log_entries_render_inert(self):
        js = (STATIC / "analysislog.js").read_text("utf-8")
        r = run_node(ALOG_HARNESS + js + r"""
const it = { id: "x1", html: '<div class="figure"><div class="ftitle">图 1</div><div class="alog-figslot" data-fig="0"></div></div>'
    + '<img src=x onerror="fetch(\'/api/plugins/import\',{method:\'POST\'})"><script>alert(1)</script><iframe src="/api/x"></iframe><p>结论</p>',
  figs: ['<svg viewBox="0 0 4 4" onload="alert(1)"><script>alert(2)</script><g id="a"><path d="M0 0" marker-end="url(#a)"/></g>'
    + '<foreignObject><img src=x onerror=1></foreignObject></svg>'], blocks: [] };
const box = alogResultNode(it);
const it2 = { id: "x2", blocks: [{ type: "figure", title: "图", svg: '<svg onload="alert(1)"><circle r="1"/><script>1</script></svg>' }] };
const box2 = alogResultNode(it2);
const rep = alogExpandBlocks({ blocks: [{ type: "figure", title: "t", fig: 0 }], figs: it.figs });
console.log(JSON.stringify({ a: outer(box), b: outer(box2), rep: rep[0].svg }));
""")
        for k in ("a", "b", "rep"):
            low = r[k].lower()
            for bad in ("<script", "onerror", "onload", "<iframe", "foreignobject", "/api/"):
                self.assertNotIn(bad, low, (k, r[k]))
        self.assertIn("<p>结论</p>", r["a"])
        self.assertIn('id="alx1_0_a"', r["a"])                  # 图里的 id 照常加前缀
        self.assertIn('marker-end="url(#alx1_0_a)"', r["a"])
        self.assertIn("<circle", r["b"])
        self.assertTrue(r["rep"].startswith("<svg"))

    def test_analysislog_uses_no_innerhtml(self):
        js = (STATIC / "analysislog.js").read_text("utf-8")
        self.assertEqual(re.findall(r"\.innerHTML\s*=(?!\s*\"\"\s*;)[^;]+", js), [])
        self.assertIn("SafeHTML.setHtml", js)
        self.assertIn("SafeHTML.setSvg", js)


class PaperSvgTests(unittest.TestCase):
    """论文预览会在系统浏览器里打开（那里没有本页的安全策略）：服务器端的 SVG 清理不能被绕过。"""
    def test_known_bypasses_removed(self):
        from spc_lab.studio.paper import clean_svg
        for evil in ('<svg><image/onerror=alert(1) href="x"/></svg>', '<svg><rect x="1"onload="a()"/></svg>',
                     '<svg><a href="JaVa&#115;cript:alert(1)"><text>t</text></a></svg>', '<svg><iframe src="x"></iframe></svg>',
                     '<svg><set attributeName="href" to="javascript:1"/></svg>', '<svg><script>alert(1)',
                     '<svg><use href="http://evil.example/a.svg#x"/></svg>'):
            out = clean_svg(evil).lower()
            for bad in ("onerror", "onload", "cript:", "<iframe", "<set", "<script", "evil"):
                self.assertNotIn(bad, out, (evil, out))
        keep = clean_svg('<svg><use xlink:href="#m"/><path marker-end="url(#m)"/></svg>')
        self.assertIn('xlink:href="#m"', keep)
        self.assertIn("url(#m)", keep)


class PagePolicyTests(unittest.TestCase):
    def test_csp_has_no_unsafe_inline_scripts(self):
        from spc_lab.studio import server
        csp = server.CSP
        directives = {d.split()[0]: d.split()[1:] for d in csp.split(";") if d.strip()}
        self.assertIn("script-src", directives)
        self.assertEqual(directives["script-src"], ["'self'"])
        self.assertNotIn("'unsafe-eval'", csp)
        self.assertEqual(directives.get("object-src"), ["'none'"])
        src = (STATIC.parent / "server.py").read_text("utf-8")
        self.assertIn('send_header("Content-Security-Policy", CSP)', src)

    def test_html_pages_have_no_inline_scripts_or_handlers(self):
        for name in ("index.html", "login.html"):
            html = (STATIC / name).read_text("utf-8")
            for m in re.finditer(r"<script\b([^>]*)>(.*?)</script>", html, re.S | re.I):
                self.assertIn("src=", m.group(1), name)
                self.assertEqual(m.group(2).strip(), "", name)
            self.assertEqual(re.findall(r"<[^>]+\son[a-z]+\s*=", html, re.I), [], name)
            self.assertNotIn("javascript:", html.lower(), name)
        html = (STATIC / "index.html").read_text("utf-8")
        scripts = re.findall(r'<script src="/static/([\w.]+)"></script>', html)
        self.assertLess(scripts.index("sanitize.js"), scripts.index("report.js"))
        self.assertLess(scripts.index("sanitize.js"), scripts.index("figstyle.js"))
        self.assertEqual(scripts[-1], "boot.js")

    def test_static_js_builds_no_inline_handlers(self):
        # 内嵌事件属性在新的安全策略下不会执行：页面代码里拼的 HTML 字符串也不能依赖它们
        for f in STATIC.glob("*.js"):
            src = f.read_text("utf-8")
            self.assertEqual(re.findall(r"""<[a-zA-Z][^<>]*\son(?:click|change|input|load|error|submit|mouse\w+|key\w+)\s*=""", src), [], f.name)
            self.assertNotIn('setAttribute("on', src, f.name)
            self.assertNotIn("href=\"javascript:", src, f.name)


if __name__ == "__main__":
    unittest.main()
