"""三个画布编辑器共用的交互（canvaskit.js）：点阵背景、右下角缩放按钮、小地图、吸附网格、框选、撤销 / 重做快捷键。

静态检查：帮助文件和样式表存在、三个编辑器都懒加载并调用 CanvasKit.attach、导出前（figstyle.js 的 serialize）
调用 CanvasKit.exportPrep 去掉点阵和选中高亮。
node 假 DOM（test_panels.py）：在因果图里框选两个变量 → 一起拖动（吸附到 10 px）→ Delete 删除 → Ctrl+Z 撤销两次
→ Ctrl+Y 重做；放大后导出用的仍是整张图的 viewBox，且不含点阵。"""
import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_panels import HAVE_NODE, STATIC, run_node  # noqa: E402


def read(name):
    return (STATIC / name).read_text(encoding="utf-8")


class CanvasKitStaticTests(unittest.TestCase):
    def test_helper_and_styles_exist(self):
        js = read("canvaskit.js")
        for frag in ("root.CanvasKit = { attach, exportPrep", "function exportPrep(", "prefers-reduced-motion",
                     'class: "ck-controls"', 'class: "ck-minimap"', "ck-dots", "patternUnits", "spcCanvasKit.v1",
                     '"Delete"', 'k === "y"', "ev.shiftKey) this.redo()", "snap(v, ev)", "ev.altKey", "gesturechange"):
            self.assertIn(frag, js)
        css = read("canvaskit.css")
        for frag in (".ck-controls", ".ck-minimap", ".ck-band", ".ck-sel", "prefers-reduced-motion", "right: 8px", "bottom: 8px"):
            self.assertIn(frag, css)

    def test_editors_attach_lazily(self):
        for name, frag in (("causal.js", "S.ck = CK.attach("), ("roadmap.js", "RM.ck = CK.attach("), ("nnarch.js", "NN.ck = CK.attach(")):
            js = read(name)
            self.assertIn("window.CanvasKit", js, name)
            self.assertIn(frag, js, name)
            self.assertIn("typeof CK.attach !== \"function\"", js, name)     # 没加载时跳过
            self.assertIn(".apply()", js, name)
        self.assertIn("S.ck.snap(v, ev)", read("causal.js"))
        self.assertIn("RM.ck.snapOn ? RM.ck.grid", read("roadmap.js"))
        nn = read("nnarch.js")
        self.assertIn("function nnRedo(", nn)
        self.assertIn("undo: nnUndo, redo: nnRedo", nn)
        # 流程图（diagram.js）是文字自动排版、不可拖动的静态图，不接画布交互
        self.assertNotIn("CanvasKit", read("diagram.js"))

    def test_export_strips_overlays(self):
        fs = read("figstyle.js")
        self.assertIn("window.CanvasKit.exportPrep(svg)", fs)
        self.assertRegex(fs, r"try \{ return serializeAttached\(svg, opts\); \} finally \{ if \(ck\) ck\(\);")
        js = read("canvaskit.js")
        prep = js[js.index("function exportPrep("):js.index("root.CanvasKit =")]
        for frag in ('querySelectorAll(".ck-ui")', 'classList.remove("ck-sel")', 'svg.setAttribute("viewBox", fit)',
                     'removeAttribute("data-ck-fit")'):
            self.assertIn(frag, prep)
        # 缩放按钮和小地图是 SVG 外面的 HTML（document.createElement），不会进到导出的 SVG 里
        self.assertIn('htmlNode("div", { class: "ck-controls"', js)
        self.assertIn('htmlNode("div", { class: "ck-minimap"', js)

    def test_english(self):
        js = read("canvaskit.js")
        dict_part = js[js.index("Object.assign(I18N_DICT"):]
        code = js[:js.index("Object.assign(I18N_DICT")]
        code = "\n".join(l for l in code.split("\n") if not l.strip().startswith("//"))
        for s in set(re.findall(r'T\("([^"\n]*[一-鿿][^"\n]*)"\)', code)):
            self.assertIn(json.dumps(s, ensure_ascii=False) + ":", dict_part, s)
        self.assertIn('"已撤销。":', dict_part)

    @unittest.skipUnless(HAVE_NODE, "需要 node")
    def test_syntax(self):
        for name in ("canvaskit.js", "causal.js", "roadmap.js", "nnarch.js", "figstyle.js"):
            r = subprocess.run(["node", "--check", str(STATIC / name)], capture_output=True, text=True, timeout=30)
            self.assertEqual(r.returncode, 0, name + r.stderr)


SCENARIO = r"""
vm.runInThisContext(fs.readFileSync(dir + "/canvaskit.js", "utf8"), { filename: "canvaskit.js" });
vm.runInThisContext(fs.readFileSync(dir + "/causal.js", "utf8"), { filename: "causal.js" });
// 假后端：/api/causal/parse 按 “名字 = …” 的每一行给出变量
const fetch0 = global.fetch;
global.fetch = (url, opt) => {
  if (url !== "/api/causal/parse") return fetch0(url, opt);
  const body = JSON.parse(opt.body);
  const names = body.text.split("\n").map(l => l.split("=")[0].trim()).filter(Boolean);
  const nodes = names.map(n => ({ name: n, noise_sd: 1, noise: "normal", df: 5, noise_coef: 1, const: 0, extra: "" }));
  const res = { text: body.text, nodes, edges: [], layout: {}, kind: "static", linear: true, max_lag: 0, equations: {}, variables: names };
  return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(res) });
};
const tab = el("section", { class: "tab", id: "tab-causal" }); const cb = el("div", { id: "causalBox" }); tab.append(cb); document.body.append(tab);
const ev = (type, target, o) => { const e = new Event(type, Object.assign({ bubbles: true, pointerId: 1 }, o)); (target || document).dispatchEvent(e); return e; };
const svgOf = () => $("causalGraph").querySelector("svg");
const nodeEl = (n) => svgOf().querySelector(`[data-node=${n}]`);
const cx = (n) => nodeEl(n) ? +nodeEl(n).querySelector("circle").getAttribute("cx") : null;
const graphPosts = () => posted.filter(p => p.url === "/api/causal/from_graph");
const sleep = (ms) => new Promise(r => setTimeout(r, ms));
(async () => {
  await causalInit(); await tick();
  const out = {};
  for (let i = 0; i < 3; i++) { $("causalAddVar").click(); await tick(); }
  key("Escape");                                         // 退出连边模式（加变量后自动进入）
  await tick();
  const host = svgOf().parentNode;
  out.attached = host.classList.contains("ck-host") && !!host.querySelector(".ck-controls") && !!host.querySelector(".ck-minimap");
  out.buttons = host.querySelectorAll(".ck-btn").map(b => b.getAttribute("data-ck"));
  out.dots = !!svgOf().querySelector(".ck-dots");
  out.start = [cx("x1"), cx("x2"), cx("x3")];
  // 框选 x1、x2（从空白处拖出一个框）
  const bg = svgOf().querySelector("[data-ck-bg]");
  ev("pointerdown", bg, { clientX: 40, clientY: 20, button: 0 });
  ev("pointermove", document, { clientX: 150, clientY: 100 });
  ev("pointermove", document, { clientX: 300, clientY: 120 });
  ev("pointerup", document, { clientX: 300, clientY: 120 });
  await tick();
  out.selected = svgOf().querySelectorAll(".ck-sel").map(n => n.getAttribute("data-node")).sort();
  // 一起拖动：按 x1 往右 23 px → 吸附成 20 px
  ev("pointerdown", nodeEl("x1"), { clientX: 90, clientY: 70, button: 0 });
  ev("pointermove", document, { clientX: 105, clientY: 70 });
  ev("pointermove", document, { clientX: 113, clientY: 71 });
  ev("pointerup", document, { clientX: 113, clientY: 71 });
  await tick();
  out.moved = [cx("x1"), cx("x2"), cx("x3")];
  // Delete 删除选中的两个
  const n0 = graphPosts().length;
  key("Delete"); await tick(); await tick();
  out.deletedPost = graphPosts().length === n0 + 1 ? graphPosts().slice(-1)[0].body.nodes.map(n => n.name) : null;
  out.afterDelete = svgOf().querySelectorAll("[data-node]").map(n => n.getAttribute("data-node"));
  // Ctrl+Z：先恢复删除，再恢复拖动；Ctrl+Y 重做拖动
  ev("keydown", document, { key: "z", ctrlKey: true }); await tick(); await tick();
  out.undo1 = [cx("x1"), cx("x2"), cx("x3")];
  ev("keydown", document, { key: "z", ctrlKey: true }); await tick(); await tick();
  out.undo2 = [cx("x1"), cx("x2"), cx("x3")];
  ev("keydown", document, { key: "y", ctrlKey: true }); await tick(); await tick();
  out.redo = [cx("x1"), cx("x2"), cx("x3")];
  // 放大后：viewBox 变小，导出前 exportPrep 换回整张图并去掉点阵，之后放回
  const fit = svgOf().getAttribute("viewBox");
  host.querySelector('.ck-btn[data-ck="in"]').click(); await sleep(300);
  const zoomed = svgOf().getAttribute("viewBox");
  out.zoomed = zoomed !== fit && +zoomed.split(" ")[2] < +fit.split(" ")[2];
  const restore = CanvasKit.exportPrep(svgOf());
  out.prepView = svgOf().getAttribute("viewBox") === svgOf().getAttribute("data-ck-fit") || svgOf().getAttribute("viewBox") === fit;
  out.prepNoDots = !svgOf().querySelector(".ck-ui") && !svgOf().hasAttribute("data-ck-fit");
  restore();
  out.restored = svgOf().getAttribute("viewBox") === zoomed && !!svgOf().querySelector(".ck-dots");
  host.querySelector('.ck-btn[data-ck="fit"]').click(); await sleep(300);
  out.fitBack = svgOf().getAttribute("viewBox") === fit;
  console.log(JSON.stringify(out));
})().catch(e => { console.error(e.stack); process.exit(1); });
"""


@unittest.skipUnless(HAVE_NODE, "需要 node")
class CanvasKitCausalNodeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = run_node(SCENARIO)

    def test_attached(self):
        self.assertTrue(self.r["attached"], self.r)
        self.assertEqual(self.r["buttons"], ["in", "out", "fit", "snap", "map", "hand"])
        self.assertTrue(self.r["dots"])

    def test_box_select_drag_snap(self):
        r = self.r
        self.assertEqual(r["start"], [90, 240, 390])
        self.assertEqual(r["selected"], ["x1", "x2"])
        self.assertEqual(r["moved"], [110, 260, 390])        # 23 px 吸附成 20 px；x3 没选中，不动

    def test_delete_and_undo_redo(self):
        r = self.r
        self.assertEqual(r["deletedPost"], ["x3"])
        self.assertEqual(r["afterDelete"], ["x3"])
        self.assertEqual(r["undo1"], [110, 260, 390])
        self.assertEqual(r["undo2"], [90, 240, 390])
        self.assertEqual(r["redo"], [110, 260, 390])

    def test_zoom_and_export_prep(self):
        r = self.r
        self.assertTrue(r["zoomed"], r)
        self.assertTrue(r["prepView"] and r["prepNoDots"], r)
        self.assertTrue(r["restored"], r)
        self.assertTrue(r["fitBack"], r)


ROADMAP = r"""
for (const f of ["diagstyle.js", "canvaskit.js", "roadmap.js"]) vm.runInThisContext(fs.readFileSync(dir + "/" + f, "utf8"), { filename: f });
const mb = el("div", { id: "methodBox" }); document.body.append(mb);
const ev = (type, target, o) => { const e = new Event(type, Object.assign({ bubbles: true, pointerId: 1 }, o)); (target || document).dispatchEvent(e); return e; };
(async () => {
  await tick(); roadmapInit(); await tick();
  setRoadmapState({ version: 2, template: "lr", flow: "LR", theme: DiagStyle.DATA.default, title: "", subtitle: "", legend: [], steps: false, lanes: [],
    nodes: [{ id: "n1", text: "A", shape: "round", color: "white", lane: null, x: 30, y: 30, w: 100, h: 40 },
            { id: "n2", text: "B", shape: "round", color: "white", lane: null, x: 200, y: 30, w: 100, h: 40 },
            { id: "n3", text: "C", shape: "round", color: "white", lane: null, x: 400, y: 30, w: 100, h: 40 }],
    edges: [{ id: "e1", src: "n1", dst: "n2", label: "", dashed: false }], width: 540, height: 120 });
  await tick();
  const out = {};
  const box = $("rmCanvas"), svg = () => box.querySelector("svg");
  out.host = box.classList.contains("ck-host") && !!box.querySelector(".ck-controls");
  out.vb = svg().getAttribute("viewBox"); out.fit = svg().getAttribute("data-ck-fit");
  const st0 = getRoadmapState().nodes.map(n => [n.x, n.y]);
  // 假 DOM 里 innerHTML 只是字符串，没有子元素：直接调用画布交互的框选和编辑器给它的回调
  const k = CanvasKit._kits.find(x => x.host === box);
  k.pick({ x: 0, y: 0 }, { x: 320, y: 100 }, null, true);
  out.sel = k.selected();
  k.o.moveStart(); k.o.move({ n1: { x: 40, y: 50 }, n2: { x: 210, y: 50 } }); k.o.moveEnd(true);
  out.after = getRoadmapState().nodes.map(n => [n.x, n.y]);
  rmUndo(); out.undo = getRoadmapState().nodes.map(n => [n.x, n.y]);
  k.o.remove(["n1", "n2"]); out.del = getRoadmapState().nodes.map(n => n.id) ; out.edges = getRoadmapState().edges.length;
  out.st0 = st0;
  console.log(JSON.stringify(out));
})().catch(e => { console.error(e.stack); process.exit(1); });
"""

NNARCH = r"""
for (const f of ["nnarch_draw.js", "canvaskit.js", "nnarch.js"]) vm.runInThisContext(fs.readFileSync(dir + "/" + f, "utf8"), { filename: f });
const ev = (type, target, o) => { const e = new Event(type, Object.assign({ bubbles: true, pointerId: 1 }, o)); (target || document).dispatchEvent(e); return e; };
(async () => {
  const out = {};
  const box = el("div", { id: "nnBox" }); const diag = el("div", { id: "nnDiag" }); box.append(diag); document.body.append(box);
  vm.runInThisContext("nnValidateSoon = function () {};");
  vm.runInThisContext(`NN.arch = nnFallbackArch(); NN.info = { layout: { width: 600, height: 200, blocks: [
    { id: "input", hit: [10, 10, 40, 100] }, { id: "L1", hit: [60, 10, 40, 100] }, { id: "L2", hit: [110, 10, 40, 100] }, { id: "L3", hit: [160, 10, 40, 100] } ] } };`);
  const svg = svgEl("svg", { viewBox: "0 0 600 200", class: "nn-svg" });
  const bg = svgEl("rect", { x: 0, y: 0, width: 600, height: 200, fill: "#ffffff" }); svg.append(svgEl("defs", {}), bg);
  ["L1", "L2", "L3"].forEach(id => { const g = svgEl("g", { "data-id": id }); g.append(svgEl("rect", {})); svg.append(g); });
  diag.append(svg);
  const k = nnKit(diag);
  out.attached = !!k && diag.classList.contains("ck-host") && !diag.querySelector('[data-ck="snap"]');
  out.dotsAfterBg = svg.children.indexOf(svg.querySelector(".ck-dots")) === svg.children.indexOf(bg) + 1;
  k.pick({ x: 55, y: 0 }, { x: 155, y: 50 }, null, false);
  out.marked = svg.querySelectorAll(".ck-sel").map(n => n.getAttribute("data-id"));
  const before = vm.runInThisContext("NN.arch.layers.map(l => l.id)");
  vm.runInThisContext("NN.info = null"); // 避免 nnRender 用到页面上不存在的元素
  k.o.remove(["L1", "L2", "input"]);
  out.after = vm.runInThisContext("NN.arch.layers.map(l => l.id)");
  vm.runInThisContext("nnUndo()"); out.undo = vm.runInThisContext("NN.arch.layers.map(l => l.id)");
  vm.runInThisContext("nnRedo()"); out.redo = vm.runInThisContext("NN.arch.layers.map(l => l.id)");
  out.before = before;
  console.log(JSON.stringify(out));
})().catch(e => { console.error(e.stack); process.exit(1); });
"""


@unittest.skipUnless(HAVE_NODE, "需要 node")
class CanvasKitRoadmapNNTests(unittest.TestCase):
    def test_roadmap(self):
        r = run_node(ROADMAP)
        self.assertTrue(r["host"], r)
        self.assertEqual(r["vb"], r["fit"])                   # 没有缩放时显示整张图
        self.assertEqual(r["sel"], ["n1", "n2"])
        self.assertEqual(r["after"], [[40, 50], [210, 50], [400, 30]])
        self.assertEqual(r["undo"], r["st0"])                 # 一起拖动算一步撤销（沿用路线图自己的撤销栈）
        self.assertEqual(r["del"], ["n3"])
        self.assertEqual(r["edges"], 0)

    def test_nnarch(self):
        r = run_node(NNARCH)
        self.assertTrue(r["attached"], r)                     # 层由服务器排版、不能拖动：没有吸附开关
        self.assertTrue(r["dotsAfterBg"], r)
        self.assertEqual(r["marked"], ["L1", "L2"])
        self.assertEqual(r["after"], r["before"][2:])         # 输入层不能删
        self.assertEqual(r["undo"], r["before"])
        self.assertEqual(r["redo"], r["before"][2:])


if __name__ == "__main__":
    unittest.main()
