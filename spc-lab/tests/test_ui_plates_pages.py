"""期刊图版：过程 / 故障代号的中文名、三页顶上的图版、英文界面第二张对照表（在 node 里跑真的前端代码）。"""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

STATIC = Path(__file__).resolve().parents[1] / "spc_lab" / "studio" / "static"
NODE = shutil.which("node")
DOM = r"""
const fs = require("fs"), vm = require("vm"), S = process.argv[2];
class N { constructor(t) { this.tagName = String(t || "").toUpperCase(); this.nodeType = 1; this.children = []; this.attrs = {}; this.on = {}; this.classList = { add: (...c) => { this.attrs.class = ((this.attrs.class || "") + " " + c.join(" ")).trim(); } }; this.style = {}; }
  setAttribute(k, v) { this.attrs[k] = String(v); if (k === "id") this.id = v; } getAttribute(k) { return this.attrs[k] ?? null; }
  append(...a) { a.forEach(x => this.children.push(x)); } prepend(...a) { this.children.unshift(...a); } replaceChildren(...a) { this.children = a; } after() {}
  addEventListener(k, f) { this.on[k] = f; } querySelector() { return new N("i"); }
  set textContent(v) { this.children = [String(v)]; } get textContent() { return this.children.map(c => typeof c === "string" ? c : c.textContent || "").join(""); }
  find(f) { const o = []; const w = n => { if (n instanceof N) { if (f(n)) o.push(n); n.children.forEach(w); } }; w(this); return o; } }
function ctx(lang) {
  const c = { console, LANG: lang, Node: N, module: undefined, document: { createTextNode: t => t, addEventListener() {}, getElementById: () => null } };
  c.el = (t, a = {}, ...k) => { const e = new N(t); for (const x in a) e.setAttribute(x, a[x]); k.forEach(x => x !== undefined && e.append(x)); return e; };
  c.svgEl = (t, a = {}) => c.el(t, a); c.$ = id => c.box && c.box.find(n => n.id === id)[0] || null; c.zhEn = (a, b) => lang === "en" ? b : a; c.trEn = s => s;
  c.figure = (t, s) => { const f = c.el("div", { class: "figure" }, t); f.append(s); return f; }; c.Plates = { plate: (f, cap) => { const p = c.el("div", { class: "plate" }); p.append(...f, cap); return p; } };
  c.goPage = p => { c.went = p; }; return vm.createContext(c);
}
"""


@unittest.skipUnless(NODE, "没有 node")
class PlatePages(unittest.TestCase):
    def run_js(self, body):
        r = subprocess.run([NODE, "-e", DOM.replace("process.argv[2]", json.dumps(str(STATIC))) + body], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        return json.loads(r.stdout)

    def test_codes_become_names(self):
        out = self.run_js("""
const src = fs.readFileSync(S + "/common.js", "utf8"), a = src.indexOf("function procLabel"), code = src.slice(a, src.indexOf("const PANEL_KEY"));
const c = ctx("zh"); c.document.getElementById = () => ({ options: [{ value: "mean_shift", textContent: "均值偏移 x+δ" }, { value: "corr_change", textContent: "相关性改变（多元）" }] });
vm.runInContext(code + ";out = [procLabel('iid'), procLabel('AR1(phi=0.5)-t5'), procLabel('MV(p=3,equi rho=0.5)'), faultLabel('IC'), faultLabel('mean_shift'), faultLabel('mean_shift(delta=1)'), faultLabel('mean_shift(delta=1,tau=100)'), faultLabel('corr_change(rho_new=0.9)'), procLabel('x?')]", c);
console.log(JSON.stringify(c.out));""")
        self.assertEqual(out, ["独立同分布", "AR(1) 自相关 φ=0.5，t 分布噪声（自由度 5）", "3 个变量，相关系数 ρ=0.5", "无故障", "均值偏移", "均值偏移（δ=1）",
                               "均值偏移（δ=1，从第 100 点开始）", "相关性改变（ρ→0.9）", "x?"])

    def test_plates_only_draw_what_is_stored(self):
        out = self.run_js("""
const code = fs.readFileSync(S + "/pageplates.js", "utf8") + ";globalThis.PP = PagePlates;", res = {};
const run = f => { const c = ctx("zh"); vm.runInContext(code, c); c.box = c.el("div"); f(c); return c; };
const heads = c => c.box.find(n => /concl/.test(n.attrs.class || "")).map(n => n.textContent), figs = c => c.box.find(n => n.attrs.class === "figure").length;
let c = run(c => c.PP.knowledge(c.box, [], {})); res.kbEmpty = [heads(c)[0], figs(c)];
const cards = [{ id: "a", year: 2020, title: "A", charts: ["ewma"], chart_labels: ["EWMA"] }, { id: "b", year: 2020, title: "B", charts: ["ewma", "t2"], chart_labels: ["EWMA", "T²"] }, { id: "c", year: 2024, title: "C", charts: [], chart_labels: [], excluded: true }];
let hit = []; c = run(c => c.PP.knowledge(c.box, cards, { open: i => hit.push(i), filter: k => hit.push(k) })); res.kb = [heads(c)[0], figs(c), c.box.find(n => n.tagName === "CIRCLE").length];
let stopped = 0; const ev = { stopPropagation() { stopped++; }, preventDefault() {} };
c.box.find(n => n.tagName === "CIRCLE")[1].on.click(ev); c.box.find(n => n.tagName === "G")[0].on.click(ev); res.hit = hit; res.stopped = stopped;
const kinds = [{ k: "plan", t: "研究方案" }, { k: "task", t: "待办" }], st = [{ name: "研究设计", progress: 0 }];
c = run(c => c.PP.notebook(c.box, { project: { stages: st }, entries: [] }, kinds)); res.nbEmpty = [heads(c)[0], figs(c)];
const w = vm.runInContext("PP.weeks([{ kind: 'plan', created: '2026-12-22 10:00' }, { kind: 'task', created: '2026-12-01 09:00' }, { kind: 'task', created: '2025-01-01 09:00' }], [{ k: 'plan', t: 'p' }, { k: 'task', t: 't' }], new Date(2026, 11, 24)).total", c); res.weeks = w;
c = run(c => c.PP.profile(c.box, { sequences: [{ from: "data", to: "cc", count: 3 }], params: [{}] }, {}, { params: "常用参数", sequences: "常用操作顺序" })); res.pf = [heads(c)[0], figs(c)];
console.log(JSON.stringify(res));""")
        self.assertEqual(out["kbEmpty"][1], 0)
        self.assertEqual(out["kb"], ["2 篇文献，2020 年；讲得最多的是 EWMA（2 篇）", 2, 2])      # 排除的卡片不算
        self.assertEqual(out["hit"], ["b", "ewma"])
        self.assertEqual(out["stopped"], 2)      # 点图里的一项不会顺带把整张图放大
        self.assertEqual(out["nbEmpty"], ["笔记本还是空的：先写一份研究方案", 0])
        self.assertEqual(out["weeks"], 2)        # 只算近 12 周
        self.assertEqual(out["pf"], ["你最常从“data”去“cc”（3 次）；档案里记着 1 条你的习惯", 2])

    def test_second_table_translates_whole_sentences_only(self):
        out = self.run_js("""
const c = vm.createContext({ console, window: { addEventListener() {} }, localStorage: { getItem: () => "en", setItem() {} }, navigator: { language: "en" }, CustomEvent: class {}, MutationObserver: class { observe() {} }, setTimeout() {},
  document: { addEventListener() {}, getElementById: () => null, documentElement: {}, body: null, querySelectorAll: () => [], querySelector: () => null, dispatchEvent() {}, readyState: "loading" } });
vm.runInContext(fs.readFileSync(S + "/i18n.js", "utf8") + "\\n" + fs.readFileSync(S + "/i18n_more.js", "utf8") + ";globalThis.t = trEn;", c);
const L = ["预测区间置信水平须在 0.5–0.999 之间", "用时 1.9 秒 · 独立同分布 · 故障：均值偏移，从第 100 点开始", "内置：工业机器温度，含灾难性故障（NAB）", "有缺失值：温度 缺 3 个。计算时会跳过缺失值，结果里会注明用了多少个观测。", "我自己写的一句没有译文的话。"];
console.log(JSON.stringify(L.map(x => c.t(x))));""")
        self.assertEqual(out[0], "Prediction interval level must be between 0.5 and 0.999")
        self.assertEqual(out[1], "1.9 s · i.i.d. · fault: mean shift, starting at point 100")
        self.assertRegex(out[2], r"^[\x20-\x7e]+$")
        self.assertTrue(out[3].startswith("Missing values: 温度: 3. Missing values are skipped"))
        self.assertEqual(out[4], "我自己写的一句没有译文的话。")      # 没有整句译文就原样显示，不拼成半中半英


if __name__ == "__main__":
    unittest.main()
