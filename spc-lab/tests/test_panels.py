"""面板折叠 / 浮层关闭的统一处理（common.js 的 makeCollapsible / makeClosable / enhancePanels），
以及因果数据集页的连边交互（加完变量自动进连边模式、橡皮筋箭头、Esc 取消、拒绝自环和重复边）。

静态检查：各个面板、浮层、结果区都用了共用的开关，或者有自己的关闭 / 折叠控件。
动态检查：在 node 里用一个小的假 DOM 跑 common.js 和 causal.js。"""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

STATIC = Path(__file__).resolve().parent.parent / "spc_lab" / "studio" / "static"
HAVE_NODE = bool(shutil.which("node"))


def read(name):
    return (STATIC / name).read_text(encoding="utf-8")


# ---------------------------------------------------------------- 静态检查
class PanelAuditStaticTests(unittest.TestCase):
    def test_common_helpers_defined_and_exposed(self):
        js = read("common.js")
        for need in ("function makeCollapsible(", "function makeClosable(", "function closeButton(", "function enhancePanels(",
                     "function panelUiInit(", '"panel-ui"', "Object.assign(window, { makeCollapsible, makeClosable, closeButton, enhancePanels })",
                     ".pu-box.pu-collapsed > :not(.pu-head)", "data-nocollapse"):
            self.assertIn(need, js)
        # 页面加载后自动给面板加开关，新加入页面的面板也会处理
        self.assertRegex(js, r'addEventListener\("DOMContentLoaded", \(\) => \{\n  panelUiInit\(\);')
        self.assertIn("new MutationObserver", js[js.index("function panelUiInit("):])

    # 组件 → 文件 → 必须出现的开关 / 关闭控件
    AUDIT = [
        ("数据体检与实证建议面板（#healthBox）", "health.js", ['makeCollapsible(root, { header: title, key: "health:panel" })',
                                                   "makeCollapsible(ui.resBox", 'closeButton(() => healthClear(ui), "清除结果")',
                                                   "function healthClear("]),
        ("体检 AI 补充文字", "health.js", ["closeButton(() => aiBox.classList.add(\"hidden\"))"]),
        ("体检案例列表", "health.js", ['"收起列表"']),
        ("智能解读（所有页的结果）", "common.js", ["makeCollapsible(box, { header: head })"]),
        ("智能解读里的 AI 文字", "common.js", ["closeButton(() => aiBox.classList.add(\"hidden\"))"]),
        ("推荐下一步（窄窗口时是浮层）", "common.js", ["p._closable = makeClosable(p,", 'id="nextClose"']),
        ("每页“问 AI”抽屉", "aidock.js", ["DOCK_UI = makeClosable(panel", 'id: "dockClose"']),
        ("模块入门引导卡片", "help.js", ["GUIDE_UI = makeClosable(wrap", "x.onclick = guideClose"]),
        ("图片放大浮层", "exportall.js", ["ov._closable = makeClosable(ov", "close.onclick = closeFigureZoom",
                                     'ov.addEventListener("click", e => { if (e.target === ov) closeFigureZoom(); })']),
        ("各页说明（这是做什么的）", "explainers.js", ['el("details", { class: "explainer panel"', "EXPLAINER_CLOSED_KEY"]),
        ("因果图上的边 / 节点编辑框", "causal.js", ["S.editorUi = makeClosable($(\"causalEditor\")", "function editorOpened(",
                                           "closeButton(() => { hideEditor();"]),
    ]

    def test_each_audited_component_has_a_control(self):
        for comp, f, needs in self.AUDIT:
            js = read(f) if f.endswith(".js") else ""
            hay = js + (read("index.html") if any(n.startswith("id=") for n in needs) else "")
            for n in needs:
                self.assertIn(n, hay, f"{comp}（{f}）缺少：{n}")

    def test_static_panels_outside_data_page_are_enhanceable(self):
        # 数据页由另一个分工维护（它可以自己调用 window.makeCollapsible）；其余各页的 .panel 都应能自动加上开关：
        # 第一个子元素是 h2 / h3 / h4，或者面板里只有一个 id 以 Out 结尾的结果区。
        html = read("index.html")
        html = re.sub(r'<section class="tab hidden" id="tab-data">.*?\n</section>', "", html, flags=re.S)
        panels = re.findall(r'<div class="panel[^"]*"[^>]*>\s*(<[^>]+>)', html)
        self.assertGreater(len(panels), 25)
        for first in panels:
            ok = re.match(r"<h[234]\b", first) or re.match(r'<div id="\w+Out"', first)
            self.assertTrue(ok, f"这个面板没有标题行，也不是结果区：{first}")

    # 不需要折叠的工作区面板：研究档案页顶部的一行开关（很短，不是结果）
    NO_HEADING_OK = {("profile.js", "top")}

    def test_js_built_panels_have_heading_or_out(self):
        for f in ("causal.js", "method.js", "knowledge.js", "repro.js", "sweep.js", "profile.js"):
            js = read(f)
            for m in re.finditer(r'const (\w+) = el\("div", \{ class: "panel[^"]*"', js):
                var, rest = m.group(1), js[m.end():m.end() + 400]
                if (f, var) in self.NO_HEADING_OK:
                    continue
                ok = re.search(rf'{var}\.append\(el\("h[234]"', rest) or re.search(rf'{var}\.append\(el\("div", \{{ id: "\w+Out"', rest)
                self.assertTrue(ok, f"{f} 里的面板 {var} 没有标题行")

    def test_causal_edge_mode_ids_kept(self):
        js = read("causal.js")
        for i in ("causalAddVar", "causalAddEdge", "causalRelayout", "causalHint", "causalEditor", "causalGraph", "causalEdgeLag"):
            self.assertIn(f'"{i}"', js)
        for need in ("function setEdgeMode(", "function startBand(", "function cancelBand(", "function finishEdge(",
                     "function handleDown(", 'class: "cband"', "setEdgeMode(true, `已添加变量", "不能从 ${from} 连回它自己",
                     "已经存在", '"pointermove"', '"pointerup"', 'ev.key !== "Escape"'):
            self.assertIn(need, js)

    def test_no_new_css_in_console_css(self):
        # 样式由 common.js 注入（<style id="panel-ui">），不改 console.css，免得和数据页的改动冲突
        self.assertNotIn("pu-collapsed", read("console.css"))


# ---------------------------------------------------------------- node 里的小假 DOM
FAKE_DOM = r"""
const fs = require('fs'), vm = require('vm');
const dir = process.argv[1];
const store = {};
global.localStorage = { getItem: k => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = String(v); }, removeItem: k => { delete store[k]; } };
class Node {
  constructor() { this.parentNode = null; this.childNodes = []; this._ls = {}; }
  get children() { return this.childNodes.filter(c => c.nodeType === 1); }
  get firstElementChild() { return this.children[0] || null; }
  get firstChild() { return this.childNodes[0] || null; }
  get parentElement() { return this.parentNode && this.parentNode.nodeType === 1 ? this.parentNode : null; }
  get previousSibling() { const p = this.parentNode; if (!p) return null; const i = p.childNodes.indexOf(this); return i > 0 ? p.childNodes[i - 1] : null; }
  get isConnected() { let n = this; while (n) { if (n === document) return true; n = n.parentNode; } return false; }
  _adopt(n) { if (typeof n === "string") n = document.createTextNode(n); if (n.parentNode) n.remove(); n.parentNode = this; return n; }
  append(...ns) { ns.forEach(n => this.childNodes.push(this._adopt(n))); }
  appendChild(n) { this.append(n); return n; }
  prepend(...ns) { ns.reverse().forEach(n => this.childNodes.unshift(this._adopt(n))); }
  insertBefore(n, ref) { n = this._adopt(n); const i = ref ? this.childNodes.indexOf(ref) : -1; if (i < 0) this.childNodes.push(n); else this.childNodes.splice(i, 0, n); return n; }
  insertAdjacentElement(where, n) { const p = this.parentNode; const i = p.childNodes.indexOf(this); n = p._adopt(n); p.childNodes.splice(i + 1, 0, n); return n; }
  remove() { const p = this.parentNode; if (p) { const i = p.childNodes.indexOf(this); if (i >= 0) p.childNodes.splice(i, 1); } this.parentNode = null; }
  contains(n) { while (n) { if (n === this) return true; n = n.parentNode; } return false; }
  get textContent() { return this.nodeType === 3 ? this.nodeValue : this.childNodes.map(c => c.textContent).join(""); }
  set textContent(t) { this.childNodes.forEach(c => (c.parentNode = null)); this.childNodes = []; if (t !== "" && t !== undefined && t !== null) this.append(document.createTextNode(String(t))); }
  addEventListener(t, f, o) { (this._ls[t] = this._ls[t] || []).push({ f, cap: o === true || !!(o && o.capture) }); }
  removeEventListener(t, f) { this._ls[t] = (this._ls[t] || []).filter(x => x.f !== f); }
  dispatchEvent(ev) {
    ev.target = ev.target || this;
    const path = []; let n = this; while (n) { path.push(n); n = n.parentNode; }
    if (path[path.length - 1] !== document) path.push(document);
    for (const node of path.slice().reverse()) {             // 捕获阶段
      for (const l of (node._ls[ev.type] || []).filter(x => x.cap)) { ev.currentTarget = node; l.f.call(node, ev); }
      if (ev._stop) return !ev.defaultPrevented;
    }
    for (const node of path) {                                // 冒泡阶段
      for (const l of (node._ls[ev.type] || []).filter(x => !x.cap)) { ev.currentTarget = node; l.f.call(node, ev); }
      if (typeof node["on" + ev.type] === "function") node["on" + ev.type](ev);
      if (ev._stop || ev.bubbles === false) break;
    }
    return !ev.defaultPrevented;
  }
}
class Text extends Node { constructor(t) { super(); this.nodeType = 3; this.nodeValue = String(t); } }
function matchOne(el, sel) {
  sel = sel.trim().split(/\s*>\s*|\s+/).pop();
  const m = sel.match(/^([a-zA-Z0-9]*)((?:[.#][\w-]+|\[[^\]]+\])*)$/); if (!m) return false;
  if (m[1] && el.tagName.toLowerCase() !== m[1].toLowerCase()) return false;
  for (const part of m[2].match(/[.#][\w-]+|\[[^\]]+\]/g) || []) {
    if (part[0] === ".") { if (!el.classList.contains(part.slice(1))) return false; }
    else if (part[0] === "#") { if (el.getAttribute("id") !== part.slice(1)) return false; }
    else { const [k, v] = part.slice(1, -1).split("="); if (!el.hasAttribute(k)) return false; if (v !== undefined && el.getAttribute(k) !== v.replace(/["']/g, "")) return false; }
  }
  return true;
}
class Element extends Node {
  constructor(tag) {
    super(); this.nodeType = 1; this.tagName = tag.toUpperCase(); this.attrs = {}; this.style = {}; this.dataset = {};
    const el = this;
    this.classList = {
      add: (...c) => { const s = el._cls(); c.forEach(x => s.add(x)); el._setCls(s); },
      remove: (...c) => { const s = el._cls(); c.forEach(x => s.delete(x)); el._setCls(s); },
      contains: c => el._cls().has(c),
      toggle: (c, on) => { const s = el._cls(); const v = on === undefined ? !s.has(c) : !!on; v ? s.add(c) : s.delete(c); el._setCls(s); return v; },
    };
  }
  _cls() { return new Set((this.attrs.class || "").split(/\s+/).filter(Boolean)); }
  _setCls(s) { this.attrs.class = [...s].join(" "); }
  get className() { return this.attrs.class || ""; } set className(v) { this.attrs.class = v; }
  get id() { return this.attrs.id || ""; } set id(v) { this.attrs.id = v; }
  setAttribute(k, v) { this.attrs[k] = String(v); if (k.startsWith("data-")) this.dataset[k.slice(5).replace(/-(\w)/g, (_, c) => c.toUpperCase())] = String(v); if (k === "value") this.value = String(v); }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  hasAttribute(k) { return k in this.attrs; }
  removeAttribute(k) { delete this.attrs[k]; }
  set innerHTML(h) { this.childNodes.forEach(c => (c.parentNode = null)); this.childNodes = []; this._html = h; }
  get innerHTML() { return this._html || ""; }
  matches(sel) { return sel.split(",").some(s => matchOne(this, s)); }
  closest(sel) { let n = this; while (n && n.nodeType === 1) { if (n.matches(sel)) return n; n = n.parentNode; } return null; }
  querySelectorAll(sel) { const out = []; const walk = n => n.children.forEach(c => { if (c.matches(sel)) out.push(c); walk(c); }); walk(this); return out; }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
  focus() { document.activeElement = this; } select() {} blur() {} click() { this.dispatchEvent(new Event("click", { bubbles: true })); }
  scrollIntoView() {} getClientRects() { return [1]; }
  get options() { return this.querySelectorAll("option"); }
  get selectedOptions() { return this.options.filter(o => o.selected); }
  // SVG 用到的几个方法：屏幕坐标就是 SVG 坐标
  createSVGPoint() { return { x: 0, y: 0, matrixTransform() { return { x: this.x, y: this.y }; } }; }
  getScreenCTM() { return { inverse: () => ({}) }; }
  setPointerCapture() {}
}
class Doc extends Node {
  constructor() { super(); this.nodeType = 9; this.readyState = "complete"; this.activeElement = null; }
  createElement(t) { return new Element(t); }
  createElementNS(_, t) { return new Element(t); }
  createTextNode(t) { return new Text(t); }
  getElementById(id) { return this.documentElement.querySelectorAll("#" + id)[0] || null; }
  querySelectorAll(s) { return this.documentElement.querySelectorAll(s); }
  querySelector(s) { return this.querySelectorAll(s)[0] || null; }
}
global.document = new Doc();
document.documentElement = new Element("html"); document.append(document.documentElement);
document.head = new Element("head"); document.body = new Element("body");
document.documentElement.append(document.head, document.body);
global.window = global;
// 和浏览器一样：new Event(type) 默认不冒泡（bubbles=false）；用户操作（click() 等）产生的事件才冒泡
global.Event = class { constructor(type, o = {}) { this.type = type; this.bubbles = o.bubbles === true; this.defaultPrevented = false; Object.assign(this, o); }
  preventDefault() { this.defaultPrevented = true; } stopPropagation() { this._stop = true; } };
global.CustomEvent = class extends Event { constructor(t, o = {}) { super(t, o); this.detail = o.detail; } };
global.MutationObserver = class { observe() {} };
global.matchMedia = () => ({ matches: false });
global.history = { replaceState() {} }; global.scrollTo = () => {}; global.location = { hash: "" };
global.getComputedStyle = () => ({ getPropertyValue: () => "#333" });
global.requestAnimationFrame = f => setTimeout(f, 0);
const posted = [];
global.fetch = (url, opt) => {
  const body = opt && opt.body ? JSON.parse(opt.body) : {};
  posted.push({ url, body });
  let res = null;
  if (url === "/api/causal/templates") res = { templates: [], fault_types: [{ key: "mean_shift", name: "均值偏移" }] };
  else if (url === "/api/causal/from_graph") res = { text: body.nodes.map(n => n.name + " = e").join("\n"), nodes: body.nodes, edges: body.edges,
    layout: {}, kind: body.edges.some(e => e.lag) ? "dynamic" : "static", linear: true, max_lag: 0, equations: {}, variables: body.nodes.map(n => n.name) };
  if (!res) return Promise.resolve({ ok: false, status: 500, json: () => Promise.resolve({ error: "离线测试" }) });
  return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(res) });
};
const key = (k, target) => (target || document).dispatchEvent(new Event("keydown", { bubbles: true, key: k }));
const tick = () => new Promise(r => setTimeout(r, 15));
for (const f of ["common.js"]) vm.runInThisContext(fs.readFileSync(dir + "/" + f, "utf8"), { filename: f });
"""


def run_node(scenario):
    out = subprocess.run(["node", "-", str(STATIC)], input="process.argv.splice(1, 1);\n" + FAKE_DOM + scenario, capture_output=True, text=True, timeout=60)
    if out.returncode:
        raise AssertionError(out.stderr or out.stdout)
    return json.loads(out.stdout.strip().splitlines()[-1])


@unittest.skipUnless(HAVE_NODE, "需要 node")
class PanelHelperNodeTests(unittest.TestCase):
    def test_node_check_changed_files(self):
        for name in ("common.js", "health.js", "causal.js", "aidock.js", "help.js", "exportall.js"):
            r = subprocess.run(["node", "--check", str(STATIC / name)], capture_output=True, text=True, timeout=30)
            self.assertEqual(r.returncode, 0, name + r.stderr)

    def test_make_collapsible_toggles_and_persists(self):
        r = run_node(r"""
const sec = el("section", { class: "tab", id: "tab-x" }); document.body.append(sec);
const p = el("div", { class: "panel" }); const h = el("h2", {}, "设置"); const body = el("p", {}, "内容");
const inner = el("button", {}, "标题里的按钮"); h.append(inner);
p.append(h, body); sec.append(p);
const out = {};
const c = makeCollapsible(p, { key: "x:设置" });
out.same = makeCollapsible(p, { key: "x:设置" }) === c;
out.toggles = h.querySelectorAll(".pu-toggle").length;
out.style = !!document.getElementById("panel-ui");
out.open0 = c.isOpen() && !p.classList.contains("pu-collapsed");
c.toggle.click();
out.closed = p.classList.contains("pu-collapsed") && c.toggle.getAttribute("aria-expanded") === "false";
out.saved = JSON.parse(store["spc-panel-collapsed"]);
inner.click(); out.innerNoToggle = p.classList.contains("pu-collapsed");
h.dispatchEvent(new Event("click", { bubbles: true })); out.headerOpens = !p.classList.contains("pu-collapsed");
out.savedAfter = JSON.parse(store["spc-panel-collapsed"]);
c.close();
// 新的同名面板：沿用记住的“收起”
const p2 = el("div", { class: "panel" }); p2.append(el("h2", {}, "设置"), el("p", {}, "b")); sec.append(p2);
out.remembered = makeCollapsible(p2, { key: "x:设置" }).isOpen() === false;
// 标题行被重画：重新挂到新标题行，保留开合状态
const q = el("div"); const qh = el("div", { class: "ihead" }); q.append(qh); const cq = makeCollapsible(q, { header: qh }); cq.close();
q.innerHTML = ""; const qh2 = el("div", { class: "ihead" }); q.append(qh2);
const cq2 = makeCollapsible(q, { header: qh2 });
out.redraw = cq2 !== cq && !cq2.isOpen() && qh2.querySelectorAll(".pu-toggle").length === 1;
// enhancePanels：标题行面板、结果区面板、details、data-nocollapse、没有标题的面板
const a = el("div", { class: "panel" }); a.append(el("h3", {}, "甲"), el("div", {}, "…"));
const b = el("div", { class: "panel" }); b.append(el("div", { id: "fooOut" }));
const d = el("details", { class: "explainer panel" }); d.append(el("summary", {}, "说明"));
const n = el("div", { class: "panel", "data-nocollapse": "" }); n.append(el("h2", {}, "不要开关"));
const w = el("div", { class: "panel" }); w.append(el("div", { id: "editorBox" }));
const dlg = el("div", { role: "dialog" }); const m = el("div", { class: "panel" }); m.append(el("h2", {}, "导入文件")); dlg.append(m);
sec.append(a, b, d, n, w, dlg);
out.enhanced = enhancePanels(document);
out.a = !!a._pu; out.b = !!b._pu && b.firstElementChild.textContent === "结果" && b._pu.key === "x:#fooOut";
out.skipped = !d._pu && !n._pu && !w._pu && !m._pu;
out.again = enhancePanels(document);
out.windowApi = typeof window.makeCollapsible === "function" && typeof window.makeClosable === "function";
console.log(JSON.stringify(out));
""")
        self.assertTrue(r["same"] and r["style"] and r["open0"] and r["closed"], r)
        self.assertEqual(r["toggles"], 1)
        self.assertEqual(r["saved"], {"x:设置": True})
        self.assertTrue(r["innerNoToggle"], "标题行里的其他按钮不应触发折叠")
        self.assertTrue(r["headerOpens"])
        self.assertEqual(r["savedAfter"], {})
        self.assertTrue(r["remembered"] and r["redraw"], r)
        self.assertEqual(r["enhanced"], 2)
        self.assertTrue(r["a"] and r["b"] and r["skipped"], r)
        self.assertEqual(r["again"], 0)
        self.assertTrue(r["windowApi"])

    def test_closable_overlay_esc_close_button_outside(self):
        r = run_node(r"""
const out = {};
const box = el("div", { class: "dock" }); const head = el("div"); box.append(head); document.body.append(box);
let closed = 0;
const c = makeClosable(box, { header: head, onClose: () => { closed++; box.classList.add("hidden"); } });
out.hasX = head.querySelectorAll(".pu-close").length === 1;
c.button.click(); out.xCloses = box.classList.contains("hidden") && closed === 1;
box.classList.remove("hidden"); c.touch();
key("Escape"); out.escCloses = box.classList.contains("hidden") && closed === 2;
key("Escape"); out.escIdle = closed === 2;
// 两个浮层：Esc 只关最上面的一个
const top = el("div"); document.body.append(top);
const ct = makeClosable(top, { button: false });
box.classList.remove("hidden"); c.touch(); ct.touch();
key("Escape"); out.topFirst = top.classList.contains("hidden") && !box.classList.contains("hidden");
key("Escape"); out.thenBottom = box.classList.contains("hidden");
// 点外面关闭（outside:true），点里面不关
const pop = el("div"); const inside = el("button", {}, "里"); pop.append(inside); const other = el("button", {}, "外");
document.body.append(pop, other);
makeClosable(pop, { outside: true, button: false });
inside.dispatchEvent(new Event("pointerdown", { bubbles: true })); out.insideKeeps = !pop.classList.contains("hidden");
other.dispatchEvent(new Event("pointerdown", { bubbles: true })); out.outsideCloses = pop.classList.contains("hidden");
// 别的处理器已经处理过的 Esc 不再处理
const z = el("div"); document.body.append(z); makeClosable(z, { button: false });
const ev = new Event("keydown", { bubbles: true, key: "Escape" }); ev.preventDefault(); document.dispatchEvent(ev);
out.respectsPrevented = !z.classList.contains("hidden");
console.log(JSON.stringify(out));
""")
        for k, v in r.items():
            self.assertTrue(v, k)

    def test_health_results_can_collapse_and_clear(self):
        r = run_node(r"""
vm.runInThisContext(fs.readFileSync(dir + "/health.js", "utf8"), { filename: "health.js" });
const box = el("div", { id: "healthBox" }); document.body.append(box);
healthInit();
const ui = healthInstances[0];
const out = {};
out.panelToggle = !!ui.panelUi && box.querySelector("h2").querySelectorAll(".pu-toggle").length === 1;
out.resHidden0 = ui.resBox.classList.contains("hidden");
ui.res = { checks: [{ status: "ok", name: "样本量", value: "200", explain: "够" }], metrics: { phase1: { end: 100, length: 100 }, n_rows: 200, dim: 1 },
  plots: {}, interpretation: { level: "good", zh: { headline: "可以", findings: [], checks: [], cautions: [], next: [] } }, ai_summary: {},
  advice: { note: "建议", cards_available: true, plan: null, rules: [], knn: [], neighbours: [] }, input: { dataset: "d1" } };
ui.req = { dataset: "d1" };
ui.resUi.close(); ui.panelUi.close();
healthRender(ui);
out.shown = !ui.resBox.classList.contains("hidden") && ui.resUi.isOpen() && ui.panelUi.isOpen();
out.hasAdvice = ui.out.textContent.includes("实证分析建议");
const ins = ui.out.querySelector(".insight"); out.insightToggle = !!(ins && ins._pu);
ui.resHead.querySelector(".pu-toggle").click(); out.resCollapsed = ui.resBox.classList.contains("pu-collapsed");
box.querySelector("h2").dispatchEvent(new Event("click", { bubbles: true })); out.panelCollapsed = box.classList.contains("pu-collapsed");
out.panelSaved = JSON.parse(store["spc-panel-collapsed"])["health:panel"] === true;
ui.resHead.querySelector(".pu-close").click();
out.cleared = ui.resBox.classList.contains("hidden") && ui.res === null && ui.out.childNodes.length === 0;
console.log(JSON.stringify(out));
""")
        for k, v in r.items():
            self.assertTrue(v, k)


@unittest.skipUnless(HAVE_NODE, "需要 node")
class CausalEdgeModeNodeTests(unittest.TestCase):
    def test_edge_mode_rubber_band(self):
        r = run_node(r"""
vm.runInThisContext(fs.readFileSync(dir + "/causal.js", "utf8"), { filename: "causal.js" });
const tab = el("section", { class: "tab", id: "tab-causal" }); const cb = el("div", { id: "causalBox" }); tab.append(cb); document.body.append(tab);
const P = (type, target, x, y) => { const ev = new Event(type, { bubbles: true, clientX: x, clientY: y, pointerId: 1 }); target.dispatchEvent(ev); };
const svgOf = () => $("causalGraph").querySelector("svg");
const nodeEl = (n) => svgOf().querySelector(`[data-node=${n}]`);
const handleEl = (n) => svgOf().querySelector(`[data-handle=${n}]`);
const graphPosts = () => posted.filter(p => p.url === "/api/causal/from_graph");
(async () => {
  await causalInit(); await tick();
  const out = {};
  out.offAtStart = !$("causalAddEdge").classList.contains("on");
  $("causalAddVar").click(); await tick();
  out.edgeModeAfterAdd = $("causalAddEdge").classList.contains("on") && $("causalAddEdge").getAttribute("aria-pressed") === "true"
    && $("causalGraph").classList.contains("edgemode") && $("causalHint").textContent.includes("连边模式");
  $("causalAddVar").click(); await tick();
  out.nodes = svgOf().querySelectorAll(".cnode").length;
  // x1 在 (90,70)，x2 在 (240,70)。点 x1 → 箭头跟着鼠标 → 点 x2
  P("pointerdown", nodeEl("x1").querySelector("circle"), 90, 70);
  P("pointerup", svgOf(), 90, 70);
  P("pointermove", svgOf(), 170, 110);
  const band = svgOf().querySelector(".cband");
  out.bandFollows = !!band && band.getAttribute("x2") === "170.0" && band.getAttribute("y2") === "110.0";
  out.srcHint = $("causalHint").textContent.startsWith("起点：x1");
  P("pointerdown", nodeEl("x2").querySelector("circle"), 240, 70);
  await tick();
  const last = graphPosts().slice(-1)[0];
  out.edge = last && last.body.edges.find(e => e.from === "x1" && e.to === "x2");
  out.bandGone = !svgOf().querySelector(".cband");
  out.editorOpen = !$("causalEditor").classList.contains("hidden") && $("causalEditor").textContent.includes("x1 → x2");
  out.stillEdgeMode = $("causalAddEdge").classList.contains("on");
  // Esc：先关编辑框；拉着箭头时先取消箭头；最后退出连边模式
  key("Escape");
  out.escClosesEditor = $("causalEditor").classList.contains("hidden") && $("causalAddEdge").classList.contains("on");
  P("pointerdown", nodeEl("x2"), 240, 70); P("pointerup", svgOf(), 240, 70);
  out.band2 = !!svgOf().querySelector(".cband");
  key("Escape");
  out.escCancelsBand = !svgOf().querySelector(".cband") && $("causalAddEdge").classList.contains("on");
  key("Escape");
  out.escExitsMode = !$("causalAddEdge").classList.contains("on") && !$("causalGraph").classList.contains("edgemode");
  // 点空白处取消
  $("causalAddEdge").click();
  P("pointerdown", nodeEl("x1"), 90, 70); P("pointerup", svgOf(), 90, 70);
  P("pointerdown", svgOf().querySelector("rect"), 400, 200);
  out.bgCancels = !svgOf().querySelector(".cband") && $("causalHint").textContent.includes("已取消");
  // 自环（同期）被拒绝；重复的边被拒绝
  const n0 = graphPosts().length;
  P("pointerdown", nodeEl("x1"), 90, 70); P("pointerup", svgOf(), 90, 70);
  P("pointerdown", nodeEl("x1"), 90, 70);
  await tick();
  out.selfRejected = graphPosts().length === n0 && $("causalHint").textContent.includes("不能从 x1 连回它自己")
    && $("causalHint").classList.contains("causal-hint-err");
  P("pointerdown", nodeEl("x1"), 90, 70); P("pointerup", svgOf(), 90, 70);
  P("pointerdown", nodeEl("x2"), 240, 70);
  await tick();
  out.dupRejected = graphPosts().length === n0 && $("causalHint").textContent.includes("已经存在");
  // 拖拽方式：从 x2 右侧的小圆点按住拖到 x1 松开（新边滞后 1 期）
  key("Escape"); key("Escape");
  $("causalEdgeLag").value = "1";
  P("pointerdown", handleEl("x2").querySelector("circle"), 264, 70);
  P("pointermove", svgOf(), 150, 70);
  P("pointermove", svgOf(), 92, 71);
  P("pointerup", svgOf(), 92, 71);
  await tick();
  const l2 = graphPosts().slice(-1)[0];
  out.dragEdge = graphPosts().length === n0 + 1 && !!l2.body.edges.find(e => e.from === "x2" && e.to === "x1" && e.lag === 1);
  out.dragNoMode = !$("causalAddEdge").classList.contains("on");
  // 滞后 ≥ 1 时可以连回自己（自反馈）
  $("causalAddEdge").click();
  P("pointerdown", nodeEl("x1"), 90, 70); P("pointerup", svgOf(), 90, 70); P("pointerdown", nodeEl("x1"), 90, 70);
  await tick();
  out.selfLagOk = !!graphPosts().slice(-1)[0].body.edges.find(e => e.from === "x1" && e.to === "x1" && e.lag === 1);
  console.log(JSON.stringify(out));
})().catch(e => { console.error(e.stack); process.exit(1); });
""")
        self.assertTrue(r["offAtStart"], r)
        self.assertTrue(r["edgeModeAfterAdd"], "加完变量应自动进入连边模式")
        self.assertEqual(r["nodes"], 2)
        self.assertTrue(r["bandFollows"] and r["srcHint"], r)
        self.assertEqual(r["edge"], {"from": "x1", "to": "x2", "lag": 0, "coef": 0.5, "nonlinear": False})
        self.assertTrue(r["bandGone"] and r["editorOpen"] and r["stillEdgeMode"], r)
        self.assertTrue(r["band2"] and r["escCancelsBand"] and r["escClosesEditor"] and r["escExitsMode"], r)
        self.assertTrue(r["bgCancels"], r)
        self.assertTrue(r["selfRejected"], r)
        self.assertTrue(r["dupRejected"], r)
        self.assertTrue(r["dragEdge"] and r["dragNoMode"], r)
        self.assertTrue(r["selfLagOk"], r)


if __name__ == "__main__":
    unittest.main()
