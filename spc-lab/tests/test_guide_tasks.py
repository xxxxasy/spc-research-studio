"""使用指南页（选一件想做的事 → 看那几步）和教程页（一行一个，点开看步骤）。

任务表：每件事都有中英文、3–6 步，按钮打开的页面、引用的教程、手册标题和示例数据都存在；步骤里加引号的名字都能在界面源码里找到。
页面行为用一个很小的假 DOM 在 node 里跑：默认选中第一件、点选、搜索（任务 + 手册标题）、打开手册再返回、切换语言、教程全部收起。
"""
import json
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
STATIC = ROOT / "spc_lab" / "studio" / "static"
DOCS = ROOT.parent / "docs"

DOM = r"""
const fs = require('fs'), vm = require('vm'), dir = process.argv[1];
class E {
  constructor(t) { this.tagName = t.toUpperCase(); this.children = []; this.attrs = {}; this.ls = {}; this._t = ""; this.style = {}; this.value = ""; this.open = false; this.parent = null; const me = this;
    this.classList = { list: () => (me.attrs.class || "").split(/\s+/).filter(Boolean), contains(c) { return this.list().includes(c); },
      toggle(c, on) { const s = new Set(this.list()); if (on === undefined) on = !s.has(c); on ? s.add(c) : s.delete(c); me.attrs.class = [...s].join(" "); } }; }
  setAttribute(k, v) { this.attrs[k] = String(v); if (k === "id") this.id = String(v); } getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; } removeAttribute(k) { delete this.attrs[k]; }
  append(...n) { n.forEach(x => { if (typeof x === "string") x = { textContent: x, children: [] }; x.parent = this; this.children.push(x); }); } appendChild(x) { this.append(x); return x; }
  addEventListener(k, f) { this.ls[k] = f; } fire(k) { return this.ls[k] && this.ls[k]({ preventDefault() {} }); } click() { return this.onclick ? this.onclick() : this.fire("click"); }
  focus() { global.focused = this; } scrollIntoView() { global.jumped = this.id; }
  set innerHTML(v) { this.children = []; } set textContent(t) { this._t = String(t); this.children = []; } get textContent() { return this._t + this.children.map(c => c.textContent || "").join(""); }
  all(f, out = []) { this.children.forEach(c => { if (c.all) { if (f(c)) out.push(c); c.all(f, out); } }); return out; }
}
const root = new E("body"), docLs = {};
for (const id of ["guideBox", "helpBody"]) { const b = new E("div"); b.setAttribute("id", id); root.append(b); }
const byId = id => root.all(e => e.id === id)[0] || null;
global.document = { createElement: t => new E(t), createTextNode: t => ({ textContent: t, children: [] }), getElementById: byId, head: new E("head"), body: root,
  querySelector: () => null, querySelectorAll: () => [], addEventListener: (k, f) => { (docLs[k] = docLs[k] || []).push(f); } };
global.$ = byId;
global.el = (tag, attrs = {}, text) => { const e = new E(tag); for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v); if (text !== undefined) e.textContent = text; return e; };
global.LANG = "zh"; global.localStorage = { getItem: () => null, setItem() {} };
global.narrow = false; global.matchMedia = () => ({ matches: narrow, addEventListener() {} });
global.opened = []; global.goPage = p => opened.push(p); global.useDataset = (id, p) => opened.push([id, p]);
global.exampleDs = part => ({ id: "ex:" + part }); global.PAGE_TITLES = new Proxy({}, { get: (o, k) => "页:" + String(k) });
global.MODULES = [{ id: "data", pages: ["data"] }];
global.posts = []; const fire = (k, d) => (docLs[k] || []).forEach(f => f({ detail: d }));
const manual = { zh: "# 手册\n\n## 3. 各页说明\n\n#### 数据\n\n文字\n\n#### 可解释报警\n\n文字\n", en: "# Quick start\n\n## First steps\n\ntext\n\n## Pages\n\ntext\n" };
global.post = async (u, b) => { posts.push([u, b.lang]); return { found: true, text: manual[b.lang], lang: b.lang }; };
global.module = undefined;
for (const f of ["help.js", "guide.js"]) vm.runInThisContext(fs.readFileSync(dir + "/" + f, "utf8"), f);
const tick = () => new Promise(r => setTimeout(r, 5));
const items = () => byId("guideTasks").all(e => (e.attrs.class || "").startsWith("gt-item"));
const cur = () => items().filter(e => e.getAttribute("aria-current")).map(e => e.getAttribute("data-task"));
const title = () => byId("guideDetail").children[0].textContent;
const shown = id => !byId(id).classList.contains("hidden");
"""


def node(body, *args):
    script = DOM + "(async () => { const out = {};\n" + body + "\nconsole.log(JSON.stringify(out)); })().catch(e => { console.error(e.stack); process.exit(1); });"
    r = subprocess.run(["node", "-e", script, str(STATIC), *args], capture_output=True, text=True, timeout=60)
    if r.returncode:
        raise AssertionError(r.stderr)
    return json.loads(r.stdout.strip().splitlines()[-1])


@unittest.skipUnless(shutil.which("node"), "需要 node")
class GuideTaskTable(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = node("out.groups = GUIDE_GROUPS; out.zh = GUIDE_TASKS.map(t => guideTask(t, false)); out.en = GUIDE_TASKS.map(t => guideTask(t, true)); out.raw = GUIDE_TASKS;")
        cls.html = (STATIC / "index.html").read_text("utf-8")

    def test_size_and_groups(self):
        zh = self.data["zh"]
        self.assertTrue(12 <= len(zh) <= 16, len(zh))
        self.assertEqual(len({t["id"] for t in zh}), len(zh))
        self.assertEqual([g[1] for g in self.data["groups"]], ["数据中心", "方法设计", "仿真实验", "案例应用", "项目导出", "其他"])
        self.assertEqual({t["group"] for t in zh}, {g[0] for g in self.data["groups"]})     # 每组都有事可选
        for want in ("画第一张控制图", "比较几种控制图谁发现得更快", "生成带故障的模拟数据", "设计自己的统计量", "用真实数据做案例分析",
                     "报警后找是哪个变量", "导出报告", "把整个项目带走", "设置密码锁", "让 AI 帮忙"):
            self.assertIn(want, [t["title"] for t in zh])

    def test_every_task_is_complete_in_both_languages(self):
        for zh, en in zip(self.data["zh"], self.data["en"]):
            with self.subTest(zh["id"]):
                for t in (zh, en):
                    self.assertTrue(t["title"] and t["when"] and t["man"])
                    self.assertTrue(3 <= len(t["steps"]) <= 6, len(t["steps"]))
                    self.assertTrue(t["act"] if t.get("act") else t["page"])
                self.assertEqual(len(zh["steps"]), len(en["steps"]))
                self.assertEqual((zh.get("page"), zh["load"]), (en.get("page"), en["load"]))
                self.assertNotRegex(en["title"] + en["when"] + "".join(en["steps"]), r"[一-鿿]")
                if zh.get("page"):
                    self.assertIn(f'id="tab-{zh["page"]}"', self.html)

    def test_sample_data_exist(self):
        src = (ROOT / "spc_lab" / "studio" / "samples.py").read_text("utf-8")
        names = set(re.findall(r'"name": "(示例（模拟）：[^"]+)"', src))
        for t in self.data["zh"]:
            for part in t["load"]:
                self.assertEqual(len([n for n in names if part in n]), 1, part)

    def test_quoted_names_are_on_the_pages(self):
        skip = {"guide.js", "help.js", "i18n.js", "i18n_more.js"}
        corpus = self.html + "".join(f.read_text("utf-8") for f in sorted(STATIC.glob("*.js")) if f.name not in skip)
        en_corpus = corpus + "".join((STATIC / f).read_text("utf-8") for f in ("i18n.js", "i18n_more.js"))
        own = {t["id"] for t in self.data["raw"] if not t.get("tut")}
        for lang, text in (("zh", corpus), ("en", en_corpus)):
            quoted = {(t["id"], q) for t in self.data[lang] if t["id"] in own for s in t["steps"] for q in re.findall(r"“([^”]+)”", s)}
            self.assertGreater(len(quoted), 25)
            self.assertEqual(sorted(x for x in quoted if x[1] not in text), [], lang)

    def test_manual_headings_exist(self):
        for i, name in ((0, "使用手册.md"), (1, "quickstart-en.md")):
            heads = re.findall(r"^#{2,6} (.+)$", (DOCS / name).read_text("utf-8"), re.M)
            for t in self.data["raw"]:
                want = t["man"][i]
                self.assertTrue(any(h == want or h.startswith(want) for h in heads), f"{t['id']}：{name} 里没有“{want}”")


@unittest.skipUnless(shutil.which("node"), "需要 node")
class GuidePage(unittest.TestCase):
    def test_pick_search_manual_and_language(self):
        r = node(r"""
fire("pageshown", { name: "guide" });
out.first = [cur(), title(), byId("guidePick").open, shown("guideTasks"), shown("guideManualWrap")];
await tick(); out.posts = posts.slice();
const by = id => items().find(b => b.getAttribute("data-task") === id);
by("alarm").click(); out.picked = [cur(), title(), byId("guideDetail").textContent.includes("解释报警")];
await byId("guideGo").click(); by("first").click(); await byId("guideGo").click(); by("lock").click(); await byId("guideGo").click(); out.opened = opened.slice();
out.lockBtn = byId("guideGo").textContent;
const q = byId("guideSearch"); q.value = "报警"; q.fire("input");
out.found = items().map(b => b.textContent);
items().find(b => b.attrs.class.includes("gt-head")).click(); await tick();
out.manual = [shown("guideTasks"), shown("guideManualWrap"), jumped];
byId("guideBack").click(); out.back = [shown("guideTasks"), shown("guideManualWrap")];
q.value = "没有这个zzz"; q.fire("input"); out.none = [items().length, byId("guideTasks").textContent.includes("没有找到")];
q.value = ""; q.fire("input"); out.all = items().length;
by("import").click(); byId("guideMore").click(); await tick(); out.more = jumped;
byId("guideFull").click(); await tick(); LANG = "en"; fire("langchange"); await tick(); await tick();
out.en = [title(), shown("guideManualWrap"), byId("guideBack").textContent, byId("guideLangNote") !== null, posts.length];
""")
        self.assertEqual(r["first"], [["import"], "导入自己的数据", True, True, False])
        self.assertEqual(r["posts"], [["/api/guide/manual", "zh"]])
        self.assertEqual(r["picked"], [["alarm"], "报警后找是哪个变量", True])
        self.assertEqual(r["opened"], [["ex:历史故障", "alarm"], ["ex:轴径", "cc"], "profile"])
        self.assertEqual(r["lockBtn"], "打开“密码锁”")
        self.assertIn("报警后找是哪个变量", r["found"])
        self.assertEqual(r["found"][-1], "可解释报警")                 # 手册里的标题也列出来
        self.assertEqual(r["manual"], [False, True, "g-可解释报警"])
        self.assertEqual(r["back"], [True, False])
        self.assertEqual(r["none"], [0, True])
        self.assertTrue(12 <= r["all"] <= 16)
        self.assertEqual(r["more"], "g-数据")
        self.assertEqual(r["en"], ["Import my own data", True, "Back", True, 2])

    def test_narrow_window_folds_the_list(self):
        r = node(r"""
narrow = true; fire("pageshown", { name: "guide" });
out.closed = byId("guidePick").open;
byId("guidePick").open = true; items().find(b => b.getAttribute("data-task") === "report").click();
out.after = [byId("guidePick").open, title(), focused.textContent];
""")
        self.assertFalse(r["closed"])
        self.assertEqual(r["after"], [False, "导出报告", "导出报告"])

    def test_tutorials_are_folded_rows(self):
        r = node(r"""
helpRender();
const rows = byId("helpBody").all(e => e.tagName === "DETAILS");
out.ids = rows.map(e => e.id || e.getAttribute("class")); out.open = rows.filter(e => e.open).length;
out.want = TUTORIALS.zh.map(t => "help-" + t.id);
const b = byId("help-start").all(e => e.tagName === "BUTTON")[0]; out.label = b.textContent; await b.click(); out.opened = opened;
""")
        n = len(r["want"])
        self.assertEqual(r["ids"][:n], r["want"])
        self.assertEqual(r["ids"][n], "help-guides")
        self.assertIn("arlguide", r["ids"][n + 1])
        self.assertEqual(r["ids"][n + 2], "help-faq")
        self.assertEqual(r["open"], 0)
        self.assertEqual(r["label"], "打开“页:cc”")
        self.assertEqual(r["opened"], [["ex:轴径", "cc"]])


if __name__ == "__main__":
    unittest.main()
