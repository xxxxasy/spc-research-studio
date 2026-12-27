"""首页、当前项目、侧栏默认收起、密码锁入口（在 node 里跑真的前端代码）。

首页打开时不发任何计算请求；示意图的报警点和文字用 Python 独立核对；侧栏默认收起、记住用户自己点开和收起的模块。
"""
import json
import math
import re
import shutil
import subprocess
import unittest
from pathlib import Path

STATIC = Path(__file__).resolve().parents[1] / "spc_lab" / "studio" / "static"


def read(name):
    return (STATIC / name).read_text(encoding="utf-8")


# 极简页面：元素能嵌套、按 id 和 class 找；侧栏按 index.html 里真实的模块和按钮搭起来；fetch 只记账
DOM = r"""
const fs = require("fs"), vm = require("vm"), dir = process.argv[1], arg = JSON.parse(process.argv[2] || "{}");
const byId = {}, on = {}, store = Object.assign({}, arg.store), calls = [];
class El {
  constructor(tag) { this.tagName = String(tag).toUpperCase(); this.nodeType = 1; this.children = []; this.parentElement = null; this.attrs = {}; this.dataset = {}; this.style = {}; this.on = {}; this.clientWidth = arg.width || 0; this._c = new Set();
    const c = this._c; this.classList = { add: (...x) => x.forEach(k => c.add(k)), remove: (...x) => x.forEach(k => c.delete(k)), contains: k => c.has(k),
      toggle: (k, v) => { v = v === undefined ? !c.has(k) : !!v; v ? c.add(k) : c.delete(k); return v; } }; }
  get id() { return this.attrs.id || ""; } get className() { return [...this._c].join(" "); } set className(v) { this._c.clear(); String(v).split(/\s+/).filter(Boolean).forEach(k => this._c.add(k)); }
  setAttribute(k, v) { this.attrs[k] = String(v); if (k === "id") byId[v] = this; if (k === "class") this.className = v; if (k === "value") this.value = String(v); if (k.startsWith("data-")) this.dataset[k.slice(5)] = String(v); }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; } removeAttribute(k) { delete this.attrs[k]; }
  append(...a) { a.forEach(n => { n = typeof n === "string" ? { nodeType: 3, textContent: n } : n; n.parentElement = this; this.children.push(n); }); }
  appendChild(n) { this.append(n); return n; } prepend(...a) { const old = this.children; this.children = []; this.append(...a); this.children.push(...old); }
  replaceChildren(...a) { this.children = []; this.append(...a); }
  get firstChild() { return this.children[0] || null; }
  set textContent(v) { this.children = v === "" ? [] : [{ nodeType: 3, textContent: String(v) }]; } get textContent() { return this.children.map(c => c.textContent || "").join(""); }
  set innerHTML(v) { this.children = []; } get innerHTML() { return ""; }
  all(f) { const o = []; const w = n => (n.children || []).forEach(c => { if (c.nodeType === 1) { if (f(c)) o.push(c); w(c); } }); w(this); return o; }
  querySelectorAll(q) { const m = /^(?:\.modbody )?(\w*)(?:\.([\w-]+))?(\[data-tab\])?$/.exec(q); if (!m) return [];
    return this.all(e => (!m[1] || e.tagName === m[1].toUpperCase()) && (!m[2] || e._c.has(m[2])) && (!m[3] || "tab" in e.dataset)); }
  querySelector(q) { return this.querySelectorAll(q)[0] || null; }
  addEventListener(k, f) { (this.on[k] = this.on[k] || []).push(f); } dispatchEvent(e) { (this.on[e.type] || []).forEach(f => f(e)); }
  scrollIntoView() {} matches() { return false; } closest() { return null; } getBoundingClientRect() { return { top: 0, bottom: 0, left: 0, right: 0, width: 0, height: 0 }; }
  click() { if (this.onclick) this.onclick({ stopPropagation() {} }); }
}
const mkEl = (tag, a, ...k) => { const e = new El(tag); for (const x in a) e.setAttribute(x, a[x]); e.append(...k); return e; };
for (const id of ["homeQuick", "homeModules", "homeHero", "homeRecent", "methodCats", "nowPlate", "nowLead", "nextPanel", "nextBtn", "nextClose", "nextList", "nextCtx", "crumb"]) mkEl("div", { id });
// 侧栏：照 index.html 搭
const html = fs.readFileSync(dir + "/index.html", "utf8"), nav = html.slice(html.indexOf('id="mainNav"'), html.indexOf("</nav>")), sidebar = mkEl("aside", { class: "sidebar" });
let cur = null;
for (const m of nav.matchAll(/<div class="(navmod[^"]*)" data-mod="(\w+)">|<button class="modhead"[^>]*aria-expanded="(\w+)"|data-tab="(\w+)"/g)) {
  if (m[1]) { cur = mkEl("div", { class: m[1], "data-mod": m[2] }); sidebar.append(cur); }
  else if (m[3]) cur.append(mkEl("button", { class: "modhead", "aria-expanded": m[3] }));
  else { const b = mkEl("button", { "data-tab": m[4] }); (cur || sidebar).append(b); }
}
const tabs = [...html.matchAll(/<section class="(tab[^"]*)" id="(tab-\w+)"/g)].map(m => mkEl("section", { class: m[1], id: m[2] }));
const mods = sidebar.all(e => e._c.has("navmod")), navBtns = sidebar.all(e => "tab" in e.dataset);
Object.assign(globalThis, { Node: El, window: globalThis, innerWidth: 1400, innerHeight: 900, scrollTo() {}, location: { hash: arg.hash || "", href: "http://127.0.0.1/" }, history: { replaceState() {} },
  matchMedia: () => ({ matches: false }), getComputedStyle: () => ({ getPropertyValue: () => "" }), MutationObserver: class { observe() {} },
  CustomEvent: class { constructor(type, o) { this.type = type; this.detail = o && o.detail; } }, Event: class { constructor(type) { this.type = type; } },
  localStorage: { getItem: k => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = String(v); } },
  addEventListener() {}, fetch: (u, o) => { calls.push([(o && o.method) || "GET", String(u)]); return Promise.reject(new Error("offline")); } });
globalThis.document = { createElement: t => new El(t), createElementNS: (_, t) => new El(t), createTextNode: t => ({ nodeType: 3, textContent: t }), getElementById: id => byId[id] || null,
  querySelectorAll: q => q === ".navmod" ? mods : q === "section.tab" ? tabs : q.startsWith(".sidebar button") ? navBtns : [], querySelector: () => null,
  addEventListener: (k, f) => (on[k] = on[k] || []).push(f), dispatchEvent: e => (on[e.type] || []).forEach(f => f(e)), body: mkEl("body", {}), documentElement: mkEl("html", {}) };
const load = (...f) => f.forEach(n => vm.runInThisContext(fs.readFileSync(dir + "/" + n, "utf8"), { filename: n }));
const run = s => vm.runInThisContext(s);
const opened = () => mods.filter(m => !m._c.has("collapsed")).map(m => m.dataset.mod), aria = () => mods.filter(m => m.querySelector(".modhead").getAttribute("aria-expanded") === "true").map(m => m.dataset.mod);
const head = id => mods.find(m => m.dataset.mod === id).querySelector(".modhead");
"""


@unittest.skipUnless(shutil.which("node"), "需要 node")
class NodeCase(unittest.TestCase):
    def run_js(self, body, **arg):
        r = subprocess.run(["node", "-e", DOM + body, str(STATIC), json.dumps(arg)], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr[-1800:])
        return json.loads(r.stdout.strip().splitlines()[-1])


class SidebarTests(NodeCase):
    START = 'load("i18n.js", "common.js"); run("initTabs()"); const out = [];\n'

    def test_html_ships_every_module_collapsed(self):
        """脚本还没运行时就是收起的样子，不会先全部展开再收回去"""
        html = read("index.html")
        mods = re.findall(r'<div class="(navmod[^"]*)" data-mod="(\w+)">\s*<button class="modhead" type="button" aria-expanded="(\w+)"', html)
        self.assertEqual([m[1] for m in mods], ["data", "method", "sim", "empirical", "export", "tools"])
        for cls, name, aria in mods:
            self.assertIn("collapsed", cls.split(), name)
            self.assertEqual(aria, "false", name)

    def test_default_all_collapsed_on_home(self):
        out = self.run_js(self.START + "console.log(JSON.stringify([opened(), aria(), store['spc-nav-open'] || null]));")
        self.assertEqual(out, [[], [], None])

    def test_old_key_is_ignored(self):
        """旧版本默认全部展开，旧键里只记着收起过哪些：不能当成“其余的想展开”"""
        out = self.run_js(self.START + "console.log(JSON.stringify(opened()));", store={"spc-nav-collapsed": '{"sim":true,"data":false}'})
        self.assertEqual(out, [])
        self.assertNotIn('"spc-nav-collapsed"', read("common.js"))

    def test_current_module_opens_and_folds_again(self):
        out = self.run_js(self.START + """
run('goPage("cc")'); out.push(opened()); run('goPage("data")'); out.push(opened()); run('goPage("home")'); out.push(opened());
out.push(aria()); out.push(store["spc-nav-open"] || null); console.log(JSON.stringify(out));""")
        self.assertEqual(out, [["method"], ["data"], [], [], None])

    def test_every_page_has_its_module_open(self):
        """每一页都在菜单里有自己的一项，打开它时所在的模块展开着"""
        out = self.run_js(self.START + """
for (const b of navBtns) { b.click(); const own = b.parentElement.dataset.mod || ""; out.push([b.dataset.tab, own, opened().join(), b._c.has("on")]); }
console.log(JSON.stringify(out));""")
        self.assertEqual(len(out), 28)
        for tab, own, opened, on in out:
            self.assertEqual(opened, own, tab)
            self.assertTrue(on, tab)

    def test_opened_module_is_remembered(self):
        """自己点开的：离开那个模块也不收，下次打开还开着；自己收起的：下次还收着"""
        out = self.run_js(self.START + """
head("sim").click(); out.push(opened()); run('goPage("cc")'); out.push(opened()); run('goPage("home")'); out.push(opened()); out.push(JSON.parse(store["spc-nav-open"]));
run("navInit()"); run('navMark("home")'); out.push(opened());                 // 下次打开
head("sim").click(); out.push(opened()); out.push(JSON.parse(store["spc-nav-open"])); run("navInit()"); run('navMark("home")'); out.push(opened());
console.log(JSON.stringify(out));""")
        self.assertEqual(out, [["sim"], ["method", "sim"], ["sim"], {"sim": True}, ["sim"], [], {"sim": False}, []])

    def test_closed_current_module_reopens_on_navigation(self):
        out = self.run_js(self.START + """
run('goPage("cc")'); head("method").click(); out.push(opened()); run('goPage("opt")'); out.push(opened()); run('goPage("home")'); out.push(opened()); console.log(JSON.stringify(out));""")
        self.assertEqual(out, [[], ["method"], []])

    def test_toolbox_is_a_module_and_footer_row_has_only_theme(self):
        html, ux = read("index.html"), read("ux.js")
        tools = html[html.index('data-mod="tools"'):html.index("</nav>")]
        self.assertEqual(re.findall(r'data-tab="(\w+)"', tools), ["flow", "ai", "notebook", "profile", "help", "guide"])
        fn = ux[ux.index("function uxNav() {"):]
        fn = fn[:fn.index("\n}\n")]
        self.assertEqual(fn.count('el("button"'), 1)
        self.assertIn('id: "uxThemeBtn"', fn)
        self.assertEqual(re.findall(r"row\.append\((\w+)\)", fn), ["th"])


class HomePageTests(NodeCase):
    START = 'load("i18n.js", "i18n_more.js", "common.js", "plates.js", "home.js"); run("initTabs()");\n'

    def test_opens_without_any_post(self):
        """打开首页不请求任何计算；内容当场画好，不等后端"""
        out = self.run_js(self.START + """
setTimeout(() => console.log(JSON.stringify({ posts: calls.filter(c => c[0] !== "GET"), gets: calls.map(c => c[1]), quick: byId.homeQuick.children.map(b => b.textContent), first: byId.homeQuick.children[0]._c.has("primary"),
  mods: byId.homeModules.children.map(b => b.querySelector("b").textContent), hero: byId.homeHero.all(e => e.tagName === "CIRCLE").length, say: byId.homeSay.textContent, now: byId.nowPlate.children.length })), 300);""", width=1000)
        self.assertEqual(out["posts"], [])
        self.assertFalse([u for u in out["gets"] if "/api/compare" in u or "/api/stats" in u], out["gets"])
        self.assertEqual(len(out["quick"]), 2)
        self.assertTrue(out["quick"][0].startswith("先用示例画一张图"))
        self.assertTrue(out["quick"][1].startswith("导入我的数据"))
        self.assertTrue(out["first"])
        self.assertEqual(out["mods"], ["1数据中心", "2方法设计", "3仿真实验", "4案例应用", "5项目导出"])
        self.assertEqual(out["hero"], 60)
        self.assertIn("39", out["say"])
        self.assertEqual(out["now"], 0)      # 当前项目页还没打开，不画

    def test_module_blocks_open_one_page_each(self):
        out = self.run_js(self.START + """
const went = []; for (const b of byId.homeModules.children) { b.click(); went.push(tabs.find(t => !t._c.has("hidden")).attrs.id); run('goPage("home")'); }
console.log(JSON.stringify(went));""", width=1000)
        self.assertEqual(out, ["tab-data", "tab-cc", "tab-sweep", "tab-cases", "tab-project"])

    def test_first_alarm_and_text(self):
        """第一个报警点、平均报警点数：和 Python 独立算的一致"""
        z = [float(v) for v in re.search(r"const HOME_Z = \[([^\]]+)\]", read("home.js")).group(1).split(",")]
        self.assertEqual(len(z), 60)
        deltas = [k * 0.25 for k in range(13)]

        def first(d):
            return next((i + 1 for i, v in enumerate(z) if abs(v + (d if i >= 30 else 0)) > 3), 0)

        def avg(d):
            up = lambda x: 0.5 * math.erfc(x / math.sqrt(2))
            return 1 / (up(3 - d) + up(3 + d))
        out = self.run_js(self.START + f"console.log(JSON.stringify({deltas}.map(d => [run(`homeFirst(${{d}})`), run(`homeSay(${{d}})`)])));", width=1000)
        self.assertEqual(out[6][0], 39)      # δ = 1.5
        self.assertEqual(out[0][0], 0)       # δ = 0：60 个点都不报警
        for d, (at, say) in zip(deltas, out):
            self.assertEqual(at, first(d), d)
            nums = [float(v) for v in re.findall(r"平均(?:要)? ([\d.]+) 个点", say)]
            self.assertEqual(len(nums), 1, say)
            self.assertAlmostEqual(nums[0], avg(d), delta=0.51 if d < 2 else 0.051, msg=say)
            self.assertEqual(f"第 {at} 个点报警" in say, bool(at), say)
        self.assertIn("过程正常", out[0][1])
        self.assertIn("偏移太小", out[1][1])

    def test_slider_redraws_text_and_figure(self):
        out = self.run_js(self.START + """
const inp = byId.homeDelta, line = () => byId.homeHero.all(e => e._c.has("hh-line"))[0].attrs.d, bad = () => byId.homeHero.all(e => e._c.has("hh-bad")).length, out = [];
const set = v => { inp.value = String(v); inp.dispatchEvent({ type: "input" }); out.push([byId.homeSay.textContent, bad(), line()]); };
out.push([byId.homeSay.textContent, bad(), line()]); set(0); set(3); console.log(JSON.stringify({ out, posts: calls.filter(c => c[0] !== "GET").length }));""", width=1000)
        a, b, c = out["out"]
        self.assertEqual((b[1], a[1] > 0, c[1] > a[1]), (0, True, True))
        self.assertEqual(len({a[0], b[0], c[0]}), 3)
        self.assertEqual(len({a[2], b[2], c[2]}), 3)
        self.assertEqual(out["posts"], 0)

    def test_english_home_has_no_chinese(self):
        out = self.run_js(self.START + """
run('LANG = "en"'); document.dispatchEvent(new CustomEvent("langchange"));
const hero = byId.homeHero.textContent + byId.homeHero.all(e => e.attrs["aria-label"]).map(e => e.attrs["aria-label"]).join();
const toEn = s => run(`tr(${JSON.stringify(s)})`), leaf = (n, o = []) => { (n.children || []).forEach(c => c.nodeType === 3 ? o.push(c.textContent) : leaf(c, o)); return o; };
const words = ["SPC 科研控制台", "当前项目", "最近打开的页面", ...leaf(byId.homeQuick), ...leaf(byId.homeModules)].map(toEn);
console.log(JSON.stringify([hero, words, [0, .5, 1.5, 3].map(d => run(`homeSay(${d})`))]));""", width=1000)
        for t in [out[0], *out[1], *out[2]]:
            self.assertNotRegex(t, r"[\u4e00-\u9fff]")

    def test_current_project_empty_state(self):
        """没有数据时：一句话、两个按钮，不发请求"""
        out = self.run_js(self.START + """
globalThis.ccPlot = () => new El("svg"); run('goPage("now")'); setTimeout(() => console.log(JSON.stringify([byId.nowLead.textContent, byId.nowPlate.all(e => e.tagName === "BUTTON").map(b => b.textContent), calls.filter(c => c[0] !== "GET")])), 100);""", width=1000)
        self.assertIn("还没有数据", out[0])
        self.assertEqual(out[1:], [["导入我的数据", "载入示例数据"], []])

    def test_current_project_draws_at_most_four_and_only_when_opened(self):
        """有 6 份数据：停在首页时一张也不画；打开当前项目页才画，最多 4 张，都不写进分析记录"""
        out = self.run_js(self.START + """
globalThis.ccPlot = () => new El("svg"); globalThis.phaseMode = () => ""; if (typeof colRole === "undefined") globalThis.colRole = () => "measure";
const sent = []; globalThis.fetch = (u, o) => { sent.push([String(u), JSON.parse(o.body)]); return Promise.resolve({ ok: true, json: () => Promise.resolve({ panels: [{ y: [1, 2, 3], flagged: [{ i: 1 }], zh: "单值", en: "Individuals" }], input: {} }) }); };
globalThis.LIST = [1, 2, 3, 4, 5, 6].map(i => ({ id: "d" + i, name: "数据" + i, columns: ["x"], numeric: ["x"], rows: 30, meta: {} }));
run("setDatasets(LIST)"); const before = sent.length; run('goPage("now")');
setTimeout(() => console.log(JSON.stringify({ before, sent, figs: byId.nowPlate.all(e => e._c.has("figure")).length, lead: byId.nowLead.textContent })), 200);""", width=1000)
        self.assertEqual(out["before"], 0)
        self.assertEqual([q[1]["dataset"] for q in out["sent"]], ["d6", "d5", "d4", "d3"])      # 最近的在前
        self.assertTrue(all(q[0] == "/api/stats/chart" and q[1]["try_only"] is True for q in out["sent"]))
        self.assertEqual(out["figs"], 4)
        self.assertIn("6 份数据", out["lead"])

    def test_old_home_blocks_are_gone(self):
        text = read("index.html") + read("home.js")
        for old in ("homeTools", "homePlate", "statDs", "statCharts"):
            self.assertNotIn(old, text)
        self.assertNotIn("/api/compare", read("home.js"))
        for bad in ('$("runPath").click()', '$("anRun").click()'):
            self.assertNotIn(bad, text)


class LockButtonTests(NodeCase):
    """左下角：本机版一个“密码锁”按钮，写明有没有设密码；多账号的服务器版保留账号菜单"""

    def render(self, **status):
        js = read("account.js")
        a, b = js.index("  function renderTop() {"), js.index("  // 打开“我的偏好”页并停在")
        mk = re.search(r"  const mk = \(tag.*", js).group(0)
        return self.run_js("const foot = globalThis.document && new El('div'); document.querySelector = q => q === '.sidefoot' ? foot : null; let went = 0;\n"
                           "const t = (zh, en) => arg.lang === 'en' ? en : zh, openSettings = () => went++, logout = () => {}, STATUS = arg.status;\n" + mk + "\n" + js[a:b] + """
renderTop(); renderTop();      // 重画不会多出一个
const btns = foot.all(e => e.tagName === "BUTTON"), main = byId.acctBtn; main.click();
console.log(JSON.stringify({ n: btns.length, text: main.children.map(c => c.textContent), state: byId.lockState ? byId.lockState.textContent : null, went, menu: foot.all(e => e._c.has("acctmenu")).length }));""", **status)

    def test_password_not_set(self):
        out = self.render(status={"mode": "local", "password_set": False})
        self.assertEqual(out, {"n": 1, "text": ["密码锁", "未设置"], "state": "未设置", "went": 1, "menu": 0})

    def test_password_set(self):
        out = self.render(status={"mode": "local", "password_set": True, "logged_in": True})
        self.assertEqual(out, {"n": 1, "text": ["密码锁", "已设置"], "state": "已设置", "went": 1, "menu": 0})

    def test_english(self):
        self.assertEqual(self.render(status={"mode": "local", "password_set": False}, lang="en")["text"], ["Password lock", "Not set"])

    def test_multiuser_keeps_menu(self):
        out = self.render(status={"mode": "multiuser", "username": "u1", "logged_in": True})
        self.assertEqual((out["menu"], out["state"], out["went"]), (1, None, 0))      # 先弹菜单，不直接跳页


if __name__ == "__main__":
    unittest.main()
