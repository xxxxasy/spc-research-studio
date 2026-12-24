"""图表样式（figstyle.js）与高分辨率导出的检查。

没有浏览器，所以用 node 加载 figstyle.js（给一个最小的假 document），检查：
调色板 / 色图、按颜色和形状识别图元角色、PNG 的分辨率块、纯 JS 写出的单页 PDF 结构是否正确；
再做静态检查：页面引用了新文件，画图的公用函数改为走统一的样式和导出。
"""
import json
import os
import re
import shutil
import struct
import subprocess
import tempfile
import textwrap
import unittest
import zlib
from pathlib import Path

STATIC = Path(__file__).resolve().parents[1] / "spc_lab" / "studio" / "static"
NODE = shutil.which("node")

HARNESS = textwrap.dedent(r"""
const fs = require("fs"), vm = require("vm");
const [src, out] = process.argv.slice(2);
class CL { constructor() { this.s = new Set(); } add(...c) { c.forEach(x => this.s.add(x)); } remove(c) { this.s.delete(c); }
  contains(c) { return this.s.has(c); } toggle(c, on) { on ? this.s.add(c) : this.s.delete(c); } }
class Node_ {
  constructor(tag, attrs = {}) { this.localName = tag; this.namespaceURI = "http://www.w3.org/2000/svg"; this.a = { ...attrs };
    this.classList = new CL(); (attrs.class || "").split(/\s+/).filter(Boolean).forEach(c => this.classList.add(c)); this.style = {}; }
  getAttribute(k) { return k in this.a ? String(this.a[k]) : null; } setAttribute(k, v) { this.a[k] = String(v); }
  removeAttribute(k) { delete this.a[k]; } hasAttribute(k) { return k in this.a; } closest() { return null; }
}
const rootStyle = {}, rootCls = new CL();
const ctx = {
  console, TextEncoder, Blob, Response, CompressionStream, setTimeout, URL,
  localStorage: { getItem: () => null, setItem() {} },
  CustomEvent: class { constructor(t, o) { this.type = t; this.detail = o && o.detail; } },
  document: { readyState: "loading", addEventListener() {}, querySelectorAll: () => [], dispatchEvent() {}, documentElement: { classList: rootCls, style: { setProperty: (k, v) => { rootStyle[k] = v; } } } },
};
ctx.window = { addEventListener() {} };
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(src, "utf8"), ctx);
const F = ctx.window.FigStyle, I = F._internals;
const res = {};
res.api = ["theme", "palette", "color", "cmap", "diverging", "decorate", "errorBar", "band", "annotate", "legend", "panelLabel",
  "serialize", "exportBlob", "download", "exportMenu", "set", "isFormat"].filter(k => typeof F[k] !== "function");
res.presets = Object.keys(F.PRESETS);
res.palettes = Object.fromEntries(Object.entries(F.PALETTES).map(([k, v]) => [k, v.colors]));
res.theme = F.theme();
res.color0 = F.color(0); res.color9 = F.color(9);
res.cmap = [F.cmap(0, "viridis"), F.cmap(1, "viridis"), F.cmap(0.5, "viridis"), F.cmap(-3, "cividis"), F.cmap(0, "inferno")];
res.div = [F.diverging(-1), F.diverging(0), F.diverging(1)];
res.isFormat = ["png", "PDF", "svg", "jpeg", "gif", "", null].map(F.isFormat);
res.pdfText = I.pdfText("图 1");
// 识别图元角色
const vb = [0, 0, 760, 240];
const cases = {
  frame: new Node_("rect", { x: 46, y: 10, width: 668, height: 200, fill: "#fff", stroke: "#dfe5e0" }),
  bg: new Node_("rect", { x: 0, y: 0, width: 760, height: 240, fill: "#ffffff" }),
  grid: new Node_("line", { x1: 46, x2: 714, y1: 50, y2: 50, stroke: "#eef2ef" }),
  zone: new Node_("line", { x1: 46, x2: 714, y1: 60, y2: 60, stroke: "#c9d6cd", "stroke-dasharray": "2 4" }),
  ucl: new Node_("path", { d: "M0,0L1,1", fill: "none", stroke: "var(--bad)", "stroke-dasharray": "6 3" }),
  cl: new Node_("path", { d: "M0,0L1,1", fill: "none", stroke: "var(--green)" }),
  tau: new Node_("line", { stroke: "var(--orange)", "stroke-dasharray": "4 3" }),
  alarm: new Node_("circle", { cx: 5, cy: 5, r: 3, fill: "var(--bad)", stroke: "#fff" }),
  series: new Node_("path", { d: "M0,0L1,1", fill: "none", stroke: F.color(1) }),
  hollow: new Node_("circle", { cx: 5, cy: 5, r: 3, fill: "#fff", stroke: "#7b877e" }),
  tick: new Node_("text", { x: 4, y: 4, fill: "#333" }),
  lbl: new Node_("text", { x: 4, y: 4, class: "lbl", fill: "var(--bad)" }),
  legendText: new Node_("text", { x: 4, y: 4, class: "lbl", fill: F.color(2) }),
};
Object.values(cases).forEach(n => I.retag(n, vb));
res.roles = Object.fromEntries(Object.entries(cases).map(([k, n]) => [k, { cls: [...n.classList.s], a: n.a, style: n.style }]));
// 换样式：调色板变量跟着变
F.set({ preset: "dark" }); res.dark = { color0: F.color(0), cls: [...rootCls.s], plotbg: rootStyle["--fs-plotbg"], c1: rootStyle["--fs-c1"] };
F.set({ preset: "journal", palette: "tol" }); res.journal = { color0: F.color(0), font: rootStyle["--fs-font"], width: F.theme().exportWidthCm };
F.set({ preset: "paper", palette: "auto", widthCm: 8.9 }); res.paper = { width: F.theme().exportWidthCm, color0: F.color(0) };
// PNG 分辨率块
const png = new Uint8Array(45); png.set([137, 80, 78, 71, 13, 10, 26, 10], 0);
res.png = Array.from(I.pngDpi(png, 300));
// 单页 PDF（假画布：3×2 像素）
const W = 3, H = 2, px = new Uint8ClampedArray(W * H * 4).map((_, i) => (i % 4 === 3 ? 255 : (i * 7) & 255));
const canvas = { width: W, height: H, getContext: () => ({ getImageData: () => ({ data: px }) }) };
I.pdfFromCanvas(canvas, 144, 96, "测试图").then(async (b) => {
  fs.writeFileSync(out, Buffer.from(await b.arrayBuffer()));
  res.pdfType = b.type;
  console.log(JSON.stringify(res));
}).catch(e => { console.error(e.stack); process.exit(1); });
""")


@unittest.skipIf(NODE is None, "需要 node")
class FigStyleJsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        hf, cls.pdf = os.path.join(cls.tmp, "h.js"), os.path.join(cls.tmp, "f.pdf")
        Path(hf).write_text(HARNESS, "utf-8")
        p = subprocess.run([NODE, hf, str(STATIC / "figstyle.js"), cls.pdf], capture_output=True, text=True, timeout=60)
        if p.returncode != 0:
            raise AssertionError(p.stderr)
        cls.r = json.loads(p.stdout.strip().splitlines()[-1])

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_api_and_presets(self):
        self.assertEqual(self.r["api"], [])
        self.assertEqual(self.r["presets"], ["plate", "paper", "cv", "journal", "dark"])
        for k in ("okabe", "tol", "tolmuted"):
            self.assertEqual(len(self.r["palettes"][k]), 8)
        self.assertEqual(self.r["palettes"]["okabe"][:3], ["#0072B2", "#D55E00", "#009E73"])
        # 默认是“期刊图版”：墨色和控制限蓝打头；报警的朱红和控制限的蓝分开，且不进调色板
        th = self.r["theme"]
        self.assertEqual(th["id"], "plate")
        self.assertEqual(th["palette"], self.r["palettes"]["plate"])
        self.assertEqual(len(self.r["palettes"]["plate"]), 8)
        self.assertEqual(self.r["color0"], "#111111")
        self.assertNotEqual(th["alarm"], th["limit"])
        self.assertNotIn(th["alarm"], th["palette"])
        self.assertEqual(self.r["color9"], self.r["palettes"]["plate"][1])   # 超出 8 个时循环

    def test_colormaps(self):
        self.assertEqual(self.r["cmap"][0], "#440154")
        self.assertEqual(self.r["cmap"][1], "#fde725")
        self.assertEqual(self.r["cmap"][2], "#21918c")
        self.assertEqual(self.r["cmap"][3], "#00224e")      # t 越界时截断
        self.assertEqual(self.r["cmap"][4], "#000004")
        self.assertEqual(self.r["div"], ["#2166ac", "#f7f7f7", "#b2182b"])

    def test_formats(self):
        self.assertEqual(self.r["isFormat"], [True, True, True, True, False, False, False])
        self.assertEqual(self.r["pdfText"], "<FEFF56FE00200031>")

    def test_role_tagging(self):
        ro = self.r["roles"]
        self.assertIn("fs-frame", ro["frame"]["cls"])
        self.assertIn("fs-bg", ro["bg"]["cls"])
        self.assertIn("fs-grid", ro["grid"]["cls"])
        self.assertNotIn("fs-grid", ro["zone"]["cls"])     # 1σ / 2σ 区的虚线不是网格
        self.assertIn("fs-limit", ro["ucl"]["cls"])
        self.assertIn("fs-center", ro["cl"]["cls"])
        self.assertIn("fs-tau", ro["tau"]["cls"])
        self.assertIn("fs-alarm", ro["alarm"]["cls"])
        self.assertEqual(ro["alarm"]["style"].get("stroke"), "var(--fs-plotbg)")   # 白色光环改成底色
        self.assertEqual(ro["series"]["a"]["stroke"], "var(--fs-c2)")              # 调色板颜色换成变量
        self.assertIn("fs-series", ro["series"]["cls"])
        self.assertEqual(ro["hollow"]["style"].get("fill"), "var(--fs-plotbg)")
        self.assertNotIn("fill", ro["tick"]["a"])                                  # 普通深灰文字交给主题
        self.assertEqual(ro["lbl"]["style"].get("fill"), "var(--bad)")             # 有含义的颜色保留
        self.assertEqual(ro["legendText"]["style"].get("fill"), "var(--fs-c3)")

    def test_switching(self):
        d = self.r["dark"]
        self.assertIn("fs-dark", d["cls"])
        self.assertNotIn("fs-paper", d["cls"])
        self.assertEqual(d["color0"], self.r["palettes"]["neon"][0])
        self.assertEqual(d["c1"], d["color0"])
        self.assertEqual(d["plotbg"], "#161b22")
        j = self.r["journal"]
        self.assertEqual(j["color0"], "#4477AA")
        self.assertIn("Times New Roman", j["font"])
        self.assertEqual(j["width"], 18.2)
        self.assertEqual(self.r["paper"], {"width": 8.9, "color0": "#0072B2"})

    def test_png_dpi_chunk(self):
        b = bytes(self.r["png"])
        self.assertEqual(len(b), 45 + 21)
        self.assertEqual(b[37:41], b"pHYs")
        ppm = struct.unpack(">II", b[41:49])
        self.assertEqual(ppm, (11811, 11811))     # 300 dpi
        self.assertEqual(struct.unpack(">I", b[50:54])[0], zlib.crc32(b[37:50]))

    def test_pdf_structure(self):
        self.assertEqual(self.r["pdfType"], "application/pdf")
        data = Path(self.pdf).read_bytes()
        self.assertTrue(data.startswith(b"%PDF-1.4"))
        self.assertTrue(data.rstrip().endswith(b"%%EOF"))
        sx = int(re.search(rb"startxref\n(\d+)", data).group(1))
        self.assertTrue(data[sx:].startswith(b"xref"))
        offs = [int(m) for m in re.findall(rb"(\d{10}) 00000 n", data)]
        self.assertEqual(len(offs), 6)
        for i, o in enumerate(offs, 1):
            self.assertTrue(data[o:].startswith(f"{i} 0 obj".encode()), i)
        self.assertIn(b"/MediaBox [0 0 144.00 96.00]", data)
        m = re.search(rb"/Width 3 /Height 2 .*?/Filter /FlateDecode /Length (\d+) >>\nstream\n", data)
        self.assertIsNotNone(m)
        raw = zlib.decompress(data[m.end():m.end() + int(m.group(1))])
        self.assertEqual(len(raw), 3 * 2 * 3)
        self.assertEqual(raw[:3], bytes([0, 7, 14]))
        self.assertIn(b"/Title <FEFF", data)


DOM_JS = r"""// 最小的假 DOM：够 figstyle.js 的 decorate / serialize 用
const NS = "http://www.w3.org/2000/svg";
class CL { constructor(el) { this.el = el; } get s() { return new Set((this.el.a.class || "").split(/\s+/).filter(Boolean)); }
  _w(set) { this.el.a.class = [...set].join(" "); } add(...c) { const s = this.s; c.forEach(x => s.add(x)); this._w(s); }
  remove(c) { const s = this.s; s.delete(c); this._w(s); } contains(c) { return this.s.has(c); } toggle(c, on) { on ? this.add(c) : this.remove(c); } }
function match(el, sel) {
  return sel.split(",").map(x => x.trim()).some(x => {
    if (x === "*") return true;
    if (x.startsWith("[")) return el.hasAttribute(x.slice(1, -1));
    const m = /^([\w-]*)((?:\.[\w-]+)*)$/.exec(x); if (!m) return false;
    if (m[1] && el.localName !== m[1]) return false;
    return m[2].split(".").filter(Boolean).every(c => el.classList.contains(c));
  });
}
class El {
  constructor(tag, ns = NS) { this.localName = tag; this.namespaceURI = ns; this.a = {}; this.children = []; this.parentNode = null; this.textContent = "";
    this.classList = new CL(this); const self = this; this.style = new Proxy({}, { set(t, k, v) { t[k] = v; return true; }, get(t, k) { return t[k] || ""; } }); }
  get parentElement() { return this.parentNode; }
  get isConnected() { let n = this; while (n.parentNode) n = n.parentNode; return n === global.__docRoot; }
  get ownerSVGElement() { let n = this.parentNode; while (n && n.localName !== "svg") n = n.parentNode; return n; }
  get nodeType() { return 1; }
  get firstChild() { return this.children[0] || null; }
  get nextSibling() { const p = this.parentNode; if (!p) return null; const i = p.children.indexOf(this); return p.children[i + 1] || null; }
  getAttribute(k) { return k in this.a ? String(this.a[k]) : null; } setAttribute(k, v) { this.a[k] = String(v); }
  removeAttribute(k) { delete this.a[k]; } hasAttribute(k) { return k in this.a; }
  append(...n) { n.forEach(c => { if (c.parentNode) c.remove(); c.parentNode = this; this.children.push(c); }); }
  prepend(c) { if (c.parentNode) c.remove(); c.parentNode = this; this.children.unshift(c); }
  insertBefore(c, ref) { if (c.parentNode) c.remove(); c.parentNode = this; const i = ref ? this.children.indexOf(ref) : -1; i < 0 ? this.children.push(c) : this.children.splice(i, 0, c); }
  remove() { const p = this.parentNode; if (p) { p.children = p.children.filter(x => x !== this); this.parentNode = null; } }
  replaceWith(n) { this.parentNode.insertBefore(n, this); this.remove(); }
  all() { const out = []; const w = (n) => n.children.forEach(c => { out.push(c); w(c); }); w(this); return out; }
  querySelectorAll(sel) {
    if (sel.startsWith(":scope > ")) { const s2 = sel.slice(9); return this.children.filter(c => match(c, s2)); }
    return this.all().filter(c => match(c, sel)); }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
  closest(sel) { let n = this; while (n) { if (n.localName && match(n, sel)) return n; n = n.parentNode; } return null; }
  contains(x) { return x === this || this.all().includes(x); }
  cloneNode(deep) { const c = new El(this.localName, this.namespaceURI); c.a = { ...this.a }; c.textContent = this.textContent;
    if (deep) this.children.forEach(ch => c.append(ch.cloneNode(true))); return c; }
  set innerHTML(v) { this.children.forEach(c => (c.parentNode = null)); this.children = []; this._html = v; }
  addEventListener() {}
}
const esc = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/"/g, "&quot;");
function ser(n) { const at = Object.entries(n.a).map(([k, v]) => ` ${k}="${esc(v)}"`).join("");
  return `<${n.localName}${at}>${esc(n.textContent)}${n._html || ""}${n.children.map(ser).join("")}</${n.localName}>`; }
function computed(el) {   // 计算样式：style > 属性 > 父元素（只够测试用）
  const get = (p) => { let n = el; while (n && n.localName) { const camel = p.replace(/-(\w)/g, (_, c) => c.toUpperCase());
      if (n.style[camel]) return n.style[camel]; if (n.getAttribute(p)) return n.getAttribute(p); n = n.parentNode; } return ""; };
  return { display: "inline", getPropertyValue: (p) => {
    const v = get(p); if (v) return String(v).replace(/var\(--[\w-]+\)/g, "#123456");
    return { fill: "rgb(0, 0, 0)", stroke: "none", "stroke-width": "1px", "font-family": "Helvetica", "font-size": "11px", "font-weight": "400", opacity: "1" }[p] || ""; } };
}
module.exports = { El, ser, computed, NS };
"""

SERIALIZE_JS = r"""const fs = require("fs"), vm = require("vm");
const { El, ser, computed, NS } = require(process.argv[3]);
const src = process.argv[2];
const html = new El("html", "x"), body = new El("body", "x"); html.append(body); global.__docRoot = html;
html.style.setProperty = () => {};
const document = { readyState: "loading", addEventListener() {}, querySelectorAll: () => [], dispatchEvent() {}, documentElement: html, body,
  createElementNS: (ns, t) => new El(t, ns), createElement: (t) => new El(t, "x") };
const ctx = { console, TextEncoder, Blob, Response, CompressionStream, URL, setTimeout, document, getComputedStyle: computed,
  XMLSerializer: class { serializeToString(n) { return ser(n); } }, localStorage: { getItem: () => null, setItem() {} },
  CustomEvent: class {}, window: { addEventListener() {} } };
vm.createContext(ctx); vm.runInContext(fs.readFileSync(src, "utf8"), ctx);
const F = ctx.window.FigStyle;
const mk = (t, a) => { const e = new El(t); Object.entries(a).forEach(([k, v]) => e.setAttribute(k, v)); return e; };
const svg = mk("svg", { viewBox: "0 0 760 200", role: "img" });
svg.append(mk("rect", { x: 46, y: 10, width: 660, height: 160, fill: "#fff", stroke: "#dfe5e0" }),
  mk("line", { x1: 46, x2: 706, y1: 50, y2: 50, stroke: "#eef2ef" }),
  mk("path", { d: "M0,0L5,5", fill: "none", stroke: F.color(0) }),
  mk("circle", { cx: 5, cy: 5, r: 3, fill: "var(--bad)", stroke: "#fff", class: "ccpt" }));
const t = mk("text", { x: 4, y: 12, fill: "#333" }); t.textContent = "1.0 & <x>"; svg.append(t);
const fig = new El("div", "x"); fig.classList.add("figure"); fig.append(svg);
// 1) 不在页面上的图：临时挂上再导出，导完放回原处
const s1 = F.serialize(svg);
const back = svg.parentNode === fig;
// 2) 挂在页面上 + 子图编号
body.append(fig); F.set({ preset: "cv" }); F.decorate(svg); svg.setAttribute("data-fs-panel", "b");
const s2 = F.serialize(svg);
F.exportBlob(svg, "svg", { widthCm: 8.9 }).then(async b => {
  const s3 = await b.text();
  console.log(JSON.stringify({ s1, s2, s3, back, type: b.type }));
}).catch(e => { console.error(e.stack); process.exit(1); });
"""


@unittest.skipIf(NODE is None, "需要 node")
class FigStyleSerializeTest(unittest.TestCase):
    """用一个最小的假 DOM 跑 serialize / exportBlob("svg")：确认导出时样式写进 style 属性、子图编号加在上方、原图放回原处。"""

    def test_serialize_smoke(self):
        tmp = tempfile.mkdtemp()
        try:
            dom, run = os.path.join(tmp, "dom.js"), os.path.join(tmp, "run.js")
            Path(dom).write_text(DOM_JS, "utf-8")
            Path(run).write_text(SERIALIZE_JS, "utf-8")
            p = subprocess.run([NODE, run, str(STATIC / "figstyle.js"), dom], capture_output=True, text=True, timeout=60)
            self.assertEqual(p.returncode, 0, p.stderr)
            r = json.loads(p.stdout.strip().splitlines()[-1])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        self.assertTrue(r["back"])                                   # 不在页面上的图导出后放回原处
        self.assertEqual(r["type"], "image/svg+xml")
        s1, s2, s3 = r["s1"], r["s2"], r["s3"]
        self.assertIn('data-fs-export="plate"', s1)
        self.assertIn('class="fs-export-bg"', s1)
        self.assertNotIn("ccpt", s1)                                 # 页面上点击用的热区不导出
        self.assertNotIn("var(", s1)                                 # 属性里的 CSS 变量都换成实际颜色
        self.assertIn("&amp; &lt;x>", s1)
        self.assertRegex(s1, r'class="fs-frame" style="fill:[^"]*stroke:')
        self.assertIn('viewBox="0 -20 760 220"', s2)                 # 子图编号占上方 20 个单位
        self.assertIn(">(b)</text>", s2)
        self.assertIn("url(#fsg", s2)                                # CV 风格：渐变底色和阴影
        self.assertIn("<linearGradient", s2)
        self.assertIn('width="8.9cm"', s3)


class FigStyleStaticTest(unittest.TestCase):
    def read(self, name):
        return (STATIC / name).read_text("utf-8")

    def test_files_and_references(self):
        for f in ("figstyle.js", "figstyle.css"):
            self.assertTrue((STATIC / f).is_file())
        html = self.read("index.html")
        self.assertIn('href="/static/figstyle.css"', html)
        self.assertLess(html.index('src="/static/common.js"'), html.index('src="/static/figstyle.js"'))
        self.assertLess(html.index('src="/static/figstyle.js"'), html.index('src="/static/report.js"'))

    def test_api_documented(self):
        head = self.read("figstyle.js")[:6000]
        for name in ("FigStyle.theme()", "FigStyle.exportBlob", "window.exportFigure", "FigStyle.cmap", "figstylechange",
                     "FigStyle.errorBar", "FigStyle.band", "FigStyle.annotate", "data-nofs"):
            self.assertIn(name, head)

    def test_shared_helpers_use_figstyle(self):
        common = self.read("common.js")
        self.assertIn("FigStyle.color(i)", common)
        self.assertIn("FigStyle.exportMenu(svg, name)", common)
        self.assertIn("FigStyle.serialize(svg)", common)
        self.assertIn("FigStyle.annotate(", common)
        report = self.read("report.js")
        self.assertIn("FigStyle.exportBlob(svg, name, fmtName || {})", report)
        self.assertIn("FigStyle.download(svg, name, fmtName", report)
        self.assertIn("FigStyle.errorBar", self.read("cmp.js"))
        self.assertIn("ced_mcse", self.read("cmp.js"))
        self.assertIn("FigStyle.errorBar", self.read("sweep.js"))
        self.assertIn("FigStyle.cmap", self.read("opt.js"))
        causal = self.read("causal.js")
        self.assertIn("figstylechange", causal)
        self.assertIn("FigStyle.diverging", causal)

    def test_no_external_resources(self):
        js, css = self.read("figstyle.js"), self.read("figstyle.css")
        for s in (js, css):
            self.assertNotRegex(s, r"https?://(?!www\.w3\.org/2000/svg)")
            self.assertNotIn("@import", s)

    def test_english_strings(self):
        i18n = self.read("i18n.js")
        for s in ("图表样式", "导出这张图", "论文简洁", "CV 论文风", "深色演示", "首次报警"):
            self.assertTrue(f'"{s}"' in i18n, s)


if __name__ == "__main__":
    unittest.main()
