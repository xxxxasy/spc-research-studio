"""阶段 2 新布局：五个模块导航、统一图标、真正的首页、右侧“推荐下一步”、方法论占位页、中英切换。"""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

from spc_lab.studio import server

STATIC = Path(server.__file__).resolve().parent / "static"
OLD_TABS = ["home", "sim", "sweep", "causal", "data", "cc", "analysis", "cmp", "forecast", "opt", "msa", "alarm",
            "flow", "diagram", "ai", "report", "notebook", "help"]
MODULE_ORDER = ["数据中心", "方法设计", "仿真实验", "案例应用", "项目导出", "工具箱"]


def read(name):
    return (STATIC / name).read_text(encoding="utf-8")


class LayoutHtmlTests(unittest.TestCase):
    def setUp(self):
        self.html = read("index.html")
        self.nav = self.html[self.html.index('<nav class="nav" id="mainNav">'):self.html.index("</nav>")]

    def test_five_modules_in_order(self):
        heads = re.findall(r'<button class="modhead"[^>]*>(?:<span[^>]*>(?:</span>)?[^<]*</span>)?([^<]+)<', self.nav)
        self.assertEqual([h.strip() for h in heads], MODULE_ORDER)
        nums = re.findall(r'<span class="modnum">(\d)</span>', self.nav)
        self.assertEqual(nums, ["1", "2", "3", "4", "5"])

    def test_pages_grouped_in_research_order(self):
        tabs = re.findall(r'data-tab="([a-z]+)"', self.nav)
        self.assertEqual(tabs, ["home", "now", "data", "causal", "method", "nn", "explain", "knowledge", "cc", "opt", "sim", "sweep", "cmp",
                                "cases", "analysis", "msa", "alarm", "forecast", "project", "paper", "report", "diagram",
                                "flow", "ai", "notebook", "profile", "help", "guide"])

    def test_every_old_tab_still_present(self):
        for t in OLD_TABS:
            self.assertEqual(self.html.count(f'data-tab="{t}"'), 1, t)
            self.assertIn(f'id="tab-{t}"', self.html, t)
        self.assertIn('id="repBadge"', self.nav)

    def test_method_placeholder(self):
        self.assertIn('<section class="tab hidden" id="tab-method">', self.html)
        sec = self.html[self.html.index('id="tab-method"'):]
        sec = sec[:sec.index("</section>")]
        self.assertIn('id="methodBox"', sec)

    def test_no_text_glyph_icons_left(self):
        self.assertNotRegex(self.html, r'<span class="ico">[^<]+</span>')
        names = set(re.findall(r'data-icon="([a-z]+)"', self.html))
        icons = set(re.findall(r"^  ([a-z]+): '", read("common.js"), re.M))
        self.assertTrue(names, names)
        self.assertEqual(sorted(names - icons), [])

    def test_next_panel_and_home_parts(self):
        for need in ('id="nextPanel"', 'id="nextBtn"', 'id="nextClose"', 'id="nextList"', 'id="homeQuick"',
                     'id="homeModules"', 'id="homeHero"', 'id="methodCats"'):
            self.assertIn(need, self.html, need)
        home = self.html[self.html.index('<section class="tab" id="tab-home">'):self.html.index('id="tab-now"')]
        now = self.html[self.html.index('id="tab-now"'):]
        now = now[:now.index("</section>")]
        self.assertIn("<h1 id=\"homeTitle\">SPC 科研控制台</h1>", home)
        self.assertRegex(home, r'<details class="allmethods">\s*<summary>')      # 全部功能默认收起
        self.assertNotIn('id="homeRecent"', home)
        for need in ('id="nowLead"', 'id="nowPlate"', 'id="homeRecent"'):      # “最近打开的页面”在当前项目页
            self.assertIn(need, now, need)


class CommonJsTests(unittest.TestCase):
    def setUp(self):
        self.js = read("common.js")

    def test_icons_defined(self):
        self.assertIn("const ICONS = {", self.js)
        self.assertIn("function fillIcons(", self.js)
        self.assertIn('stroke="currentColor"', self.js)

    def test_next_rules_cover_key_pages(self):
        body = self.js[self.js.index("const NEXT_STEPS = {"):self.js.index("const NEXT_KEY")]
        pages = re.findall(r"^  ([a-z]+): \[", body, re.M)
        for p in ("sim", "sweep", "causal", "data", "cmp", "report"):
            self.assertIn(p, pages, p)
        html = read("index.html")
        for p in pages:
            self.assertIn(f'id="tab-{p}"', html, p)
        for go in re.findall(r'go: "([a-z]+)"', body):
            self.assertIn(f'id="tab-{go}"', html, go)
        # 跳过去后要滚到的元素必须存在（写在页面里或由页面脚本创建）
        corpus = html + "".join(read(f) for f in ("sim.js", "sweep.js", "data.js"))
        for fid in re.findall(r'focus: "([A-Za-z]+)"', body):
            self.assertTrue(f'id="{fid}"' in corpus or f'"{fid}"' in corpus, fid)

    def test_page_titles_cover_tabs(self):
        for t in OLD_TABS + ["method"]:
            self.assertRegex(self.js, rf"\b{t}: \"", t)


class HomeJsTests(unittest.TestCase):
    def test_quick_starts(self):
        js = read("home.js")
        quick = js[js.index("const HOME_QUICK"):js.index("const HOME_MODULES")]
        self.assertEqual(re.findall(r'\{ t: "([^"]+)"', quick), ["先用示例画一张图", "导入我的数据"])
        self.assertIn("primary: true, run: () => homeTryChart()", quick)
        self.assertIn('step: { go: "data", focus: "importPanel" }', quick)
        self.assertIn('id="importPanel"', read("index.html") + read("data.js") + read("datapreview.js"))
        self.assertIn("recentPages()", js)
        self.assertIn('go: "notebook"', js)   # 全部功能（按类别）还在

    def test_help_has_layout_tutorial(self):
        js = read("help.js")
        self.assertIn('{ id: "layout", title: "界面怎么用"', js)
        self.assertIn('{ id: "layout", title: "Finding your way around"', js)


FAKE_DOM = r"""
const fs = require('fs'), vm = require('vm');
const dir = process.argv[1];
const byId = {}, handlers = {}, store = {};
global.byId = byId; global.store = store;
class El {
  constructor(tag) { this.tagName = tag; this.children = []; this.attrs = {}; this.dataset = {}; this._text = "";
    const cls = new Set(); this._cls = cls;
    this.classList = { add: (...c) => c.forEach(x => cls.add(x)), remove: (...c) => c.forEach(x => cls.delete(x)),
      contains: c => cls.has(c), toggle: (c, on) => { const v = on === undefined ? !cls.has(c) : !!on; v ? cls.add(c) : cls.delete(c); return v; } }; }
  setAttribute(k, v) { this.attrs[k] = String(v); if (k === "id") byId[v] = this; if (k === "class") { this._cls.clear(); String(v).split(/\s+/).filter(Boolean).forEach(c => this._cls.add(c)); }
    if (k.startsWith("data-")) this.dataset[k.slice(5)] = String(v); }
  getAttribute(k) { return this.attrs[k]; }
  append(...ns) { ns.forEach(n => this.children.push(typeof n === "string" ? { nodeType: 3, textContent: n } : n)); }
  appendChild(n) { this.append(n); return n; }
  set textContent(t) { this._text = t; this.children = []; }
  get textContent() { return this._text + this.children.map(c => c.textContent || "").join(""); }
  set innerHTML(h) { this.children = []; this._html = h; }
  get childElementCount() { return this.children.length; }
  querySelector() { return null; } querySelectorAll() { return []; }
  addEventListener() {} scrollIntoView() {} matches() { return false; }
}
for (const id of ["homeQuick", "homeModules", "homeHero", "homeRecent", "methodCats", "nowPlate", "nowLead",
                  "nextPanel", "nextBtn", "nextClose", "nextList", "nextCtx", "crumb"]) { const e = new El("div"); e.setAttribute("id", id); }
byId.nextPanel.classList.add("hidden");
const po = new El("div"); po.setAttribute("id", "pathOut"); po.append(new El("div"));   // 模拟页已有结果，不再自动演示
global.window = global;
global.document = { createElement: t => new El(t), createTextNode: t => ({ nodeType: 3, textContent: t }),
  createElementNS: (_, t) => new El(t), getElementById: id => byId[id] || null, querySelectorAll: () => [],
  addEventListener: (n, f) => (handlers[n] = handlers[n] || []).push(f),
  dispatchEvent: ev => (handlers[ev.type] || []).forEach(f => f(ev)), body: new El("body"), documentElement: new El("html") };
global.CustomEvent = class { constructor(type, o) { this.type = type; this.detail = o && o.detail; } };
global.Event = class { constructor(type) { this.type = type; } };
global.MutationObserver = class { observe() {} };
global.localStorage = { getItem: k => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = String(v); } };
global.matchMedia = () => ({ matches: false });
global.history = { replaceState() {} };
global.scrollTo = () => {};
global.location = { hash: "" };
global.fetch = () => Promise.reject(new Error("offline"));
global.getComputedStyle = () => ({ getPropertyValue: () => "" });
for (const f of ["i18n.js", "i18n_more.js", "common.js", "home.js"]) vm.runInThisContext(fs.readFileSync(dir + "/" + f, "utf8"), { filename: f });
vm.runInThisContext(`
  initTabs();
  const out = {};
  out.quick = byId.homeQuick.children.length;
  out.modules = byId.homeModules.children.length;
  out.panelOpen = !byId.nextPanel.classList.contains("hidden");
  out.homeNext = byId.nextList.children.length;
  goPage("sim");
  out.simNext = byId.nextList.children.map(b => b.children[1].children[0].textContent);
  goPage("causal"); goPage("now");
  out.recent = byId.homeRecent.children.map(b => b.children[1].textContent);
  byId.nextBtn.onclick();
  out.closedSaved = store["spc-next-open"];
  LANG = "en";
  out.titles = [PAGE_TITLES.causal, PAGE_TITLES.sim];
  out.en = [tr("推荐下一步"), tr("方法设计"), tr("当前项目"), tr("先用示例画一张图"), tr("一键 ARL 对比")];
  console.log(JSON.stringify(out));
`);
"""


@unittest.skipUnless(shutil.which("node"), "需要 node")
class FrontendLayoutTests(unittest.TestCase):
    def test_home_and_next_panel_render(self):
        out = subprocess.run(["node", "-e", FAKE_DOM, str(STATIC)], capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        r = json.loads(out.stdout.strip().splitlines()[-1])
        self.assertEqual((r["quick"], r["modules"]), (2, 5))
        self.assertTrue(r["panelOpen"])
        self.assertGreaterEqual(r["homeNext"], 2)
        self.assertEqual(r["simNext"][0], "校准到同一 ARL₀ 并做偏移扫描")
        self.assertTrue(2 <= len(r["simNext"]) <= 4)
        self.assertEqual(r["recent"], r["titles"])      # 最近打开的在前，不记首页
        self.assertEqual(r["closedSaved"], "false")
        self.assertEqual(r["en"], ["Next steps", "Method Design", "Current project", "Try it with an example", "One-click ARL comparison"])

    def test_language_toggle_round_trip_new_string(self):
        script = r"""
const fs=require('fs'),vm=require('vm');
global.MutationObserver=class{observe(){}};
global.document={addEventListener(){},documentElement:{},getElementById(){return null},dispatchEvent(){},body:null};
global.CustomEvent=class{};global.localStorage={setItem(){},getItem(){return "zh"}};
vm.runInThisContext(fs.readFileSync(process.argv[1],'utf8')+`
const node={nodeType:3,nodeValue:"推荐下一步",parentElement:{closest:()=>null}};
const body={nodeType:1,matches:()=>false,hasAttribute:()=>false,childNodes:[node]};
const out=[]; for (const l of ["en","zh","en","zh"]) { LANG=l; i18nNode(body); out.push(node.nodeValue); }
console.log(out.join("|"));`);
"""
        out = subprocess.run(["node", "-e", script, str(STATIC / "i18n.js")], capture_output=True, text=True, timeout=30)
        self.assertEqual(out.stdout.strip(), "Next steps|推荐下一步|Next steps|推荐下一步", out.stderr)


if __name__ == "__main__":
    unittest.main()
