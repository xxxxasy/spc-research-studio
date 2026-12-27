"""数据页（第二轮反馈）：内置数据集 / 示例数据的说明是否完整、公开数据集目录的许可和链接、页面顺序、导入入口，
以及内置数据集能直接载入并通过“数据体检”。"""
import re
import shutil
import subprocess
import unittest
from pathlib import Path

from spc_lab.studio import health_api, samples, server
from spc_lab.studio.api import InputError
from spc_lab.studio.store import STORE

STATIC = Path(server.__file__).resolve().parent / "static"
HTML = (STATIC / "index.html").read_text(encoding="utf-8")
HAVE_REPO = (samples.DATA_DIR / "nist_lithography" / "lithography.csv").is_file()


def tab_data() -> str:
    a = HTML.index('<section class="tab hidden" id="tab-data">')
    return HTML[a:HTML.index("</section>", a)]


def tab_cases() -> str:
    a = HTML.index('<section class="tab hidden" id="tab-cases">')
    return HTML[a:HTML.index("</section>", a)]


class MetadataTests(unittest.TestCase):
    def check_item(self, it, where):
        self.assertTrue(it["purpose"].strip(), where)
        self.assertTrue(it["purpose_en"].strip(), where)
        self.assertTrue(2 <= len(it["steps"]) <= 4, where)
        self.assertEqual(len(it["steps"]), len(it["steps_en"]), where)
        self.assertTrue(it["pages"], where)
        for p in it["pages"]:
            self.assertIn(p, samples.PAGES, where)
        self.assertNotIn("示例", it.get("name", "") if where.startswith("builtin") else "", where)

    def test_builtins_complete(self):
        self.assertGreaterEqual(len(samples.BUILTINS), 10)
        keys = [b["key"] for b in samples.BUILTINS]
        self.assertEqual(len(keys), len(set(keys)))
        for b in samples.BUILTINS:
            self.check_item(b, f"builtin {b['key']}")
            self.assertTrue(b["name"].startswith(samples.BUILTIN_PREFIX))
            self.assertTrue(b["name_en"])
            self.assertTrue(b["columns"])

    def test_examples_complete(self):
        self.assertTrue(samples.EXAMPLES)
        for e in samples.EXAMPLES:
            self.check_item(e, f"example {e['name']}")
            self.assertIn("示例", e["name"])
        # 示例数据的名称必须和生成函数里一致（教程、各页按名称里的关键词找它们）
        src = Path(samples.__file__).read_text(encoding="utf-8")
        for e in samples.EXAMPLES:
            self.assertIn(f'"{e["name"]}"', src.split("EXAMPLES: List")[0] + src.split("def _shaft")[1])

    @unittest.skipUnless(HAVE_REPO, "没有仓库的 datasets 目录")
    def test_builtin_files_exist_and_in_catalog(self):
        cat = samples._catalog_by_name()
        for b in samples.BUILTINS:
            self.assertTrue((samples.DATA_DIR / b["file"]).is_file(), b["file"])
            self.assertIn(b["key"], cat)
            self.assertTrue(cat[b["key"]]["in_repo"], b["key"])
            self.assertTrue(cat[b["key"]]["license"])
            self.assertTrue(cat[b["key"]]["attribution"])


@unittest.skipUnless(HAVE_REPO, "没有仓库的 datasets 目录")
class CatalogTests(unittest.TestCase):
    def tearDown(self):
        STORE.clear()

    def test_catalog_entries(self):
        r = samples.catalog_api()
        self.assertGreaterEqual(len(r["datasets"]), 25)
        for d in r["datasets"]:
            with self.subTest(d["name"]):
                self.assertTrue(d["license"])
                self.assertTrue(d["size"])
                self.assertTrue(d["title_zh"])
                self.assertTrue(d["use"])
                self.assertTrue(d["source_page"].startswith("https://"))
                self.assertTrue(d["link"].startswith("https://"))
                self.assertTrue(d["citation"])
                # 要么已在仓库（有文件），要么给出下载链接 / 下载命令
                if d["in_repo"]:
                    self.assertTrue(d["available"])
                else:
                    self.assertTrue(d["link"])
                    self.assertFalse(d["available"] and d["manual"])
        names = {d["name"] for d in r["datasets"]}
        for want in ("nab_machine_temperature", "skab", "nasa_cmapss", "uci_secom", "tep_braatz", "nist_heat_flow_meter"):
            self.assertIn(want, names)
        self.assertEqual(len(r["builtin"]), len(samples.BUILTINS))
        self.assertEqual(len(r["examples"]), len(samples.EXAMPLES))

    def test_sites(self):
        sites = samples.catalog_api()["sites"]
        self.assertGreaterEqual(len(sites), 8)
        names = " ".join(s["name"] for s in sites)
        for want in ("UCI", "Kaggle", "PHM", "NASA", "Dataverse", "Zenodo", "OpenML"):
            self.assertIn(want, names)
        for s in sites:
            self.assertTrue(s["url"].startswith("https://"), s)
            self.assertTrue(s["zh"].strip(), s)

    def test_app_download_only_where_allowed(self):
        for d in samples.catalog_api()["datasets"]:
            if d["app_download"]:
                self.assertFalse(d["manual"], d["name"])
                self.assertFalse(d["in_repo"], d["name"])
                self.assertTrue(re.search(r"GPL|CC BY", d["license"]), d["name"])
        # 许可不明的不开放网页下载
        bad = {d["name"]: d for d in samples.catalog_api()["datasets"]}
        for name in ("tep_braatz", "cwru_bearing", "tep_rieth", "nasa_cmapss"):
            self.assertFalse(bad[name]["app_download"], name)
        with self.assertRaises(InputError):
            samples.load_public_api({"name": "tep_braatz", "download": True})

    def test_catalog_json_in_sync(self):
        mod = samples._download_script()
        self.assertIsNotNone(mod)
        import json
        on_disk = json.loads((samples.DATA_DIR / "catalog.json").read_text(encoding="utf-8"))
        self.assertEqual(on_disk, json.loads(json.dumps(mod.catalog_json())),
                         "datasets/data/catalog.json 过期了：运行 python3 datasets/download.py --write-json")

    def test_builtins_load_and_pass_health_check(self):
        for b in samples.BUILTINS:
            with self.subTest(b["key"]):
                added = samples.load_public_api({"name": b["key"]})["added"]
                self.assertEqual(added, [b["name"]])
                self.assertEqual(samples.load_builtin(b["key"]), [])      # 不重复放
                ds = next(d for d in STORE.list() if d["name"] == b["name"])
                self.assertTrue(ds["meta"]["builtin"])
                self.assertFalse(ds["meta"]["sample"])
                for c in b["columns"] + [x for x in (b.get("time_col"), b.get("label_col")) if x]:
                    self.assertIn(c, ds["columns"])
                req = {"dataset": ds["id"], "columns": b["columns"]}
                if b.get("time_col"):
                    req["time_col"] = b["time_col"]
                if b.get("label_col"):
                    req["label_col"] = b["label_col"]
                res = health_api.ROUTES["/api/health/check"](req)
                self.assertTrue(res["checks"])
                self.assertIn("advice", res)
        cat = {d["name"]: d for d in samples.catalog_api()["datasets"]}
        self.assertTrue(all(cat[b["key"]]["loaded"] for b in samples.BUILTINS))

    def test_nab_labels(self):
        samples.load_builtin("nab_machine_temperature")
        d = next(x for x in STORE.list() if x["meta"].get("builtin") == "nab_machine_temperature")
        ds = STORE.get(d["id"])
        self.assertEqual(d["rows"], samples.NAB_ROWS)
        self.assertEqual(int(sum(ds.numeric("in_anomaly_window"))), 4 * 567)   # 4 段窗口，每段 567 个点
        self.assertEqual(int(ds.numeric("in_anomaly_window")[2126]), 1)       # 第 2127 行是第一段的开始

    def test_load_examples_has_builtins_and_simulated(self):
        names = samples.load_examples()
        self.assertTrue(any(n.startswith(samples.BUILTIN_PREFIX) for n in names))
        self.assertTrue(any("轴径" in n for n in names))
        self.assertFalse(any(n.startswith("示例（NIST") for n in names))


class LayoutTests(unittest.TestCase):
    def test_order(self):
        t = tab_data()
        order = [t.index(x) for x in ('id="importOpen"', 'id="dpSim"', 'id="dsList"', 'id="dpRealPointer"',
                                       'id="libraryBox"', 'id="sampleBox"')]
        self.assertEqual(order, sorted(order))
        # 真实数据（内置数据集、公开数据集目录和网站）搬到了“案例应用 → 真实数据集”
        for moved in ('id="builtinBox"', 'id="dpBuiltin"', 'id="dsCatalog"', 'id="dsSites"', 'id="dpCatalog"'):
            self.assertNotIn(moved, t)
        self.assertIn('data-goto="cases"', t)
        c = tab_cases()
        self.assertLess(c.index('id="casesBox"'), c.index('id="dsCatalog"'))
        self.assertLess(c.index('id="dsCatalog"'), c.index('id="dsSites"'))
        # 导入入口在页头，生成模拟数据是第一部分
        self.assertLess(t.index('id="importOpen"'), t.index("<details"))
        self.assertEqual(re.findall(r'<details class="panel dp-sec" id="(\w+)"', t)[0], "dpSim")

    def test_old_ids_kept(self):
        t = tab_data()
        for i in ("dsCatalog", "dsSites", "dsCatalogSum"):          # 公开数据集目录在“真实数据集”页，id 不变
            self.assertEqual(len(re.findall(rf'id="{i}"', HTML)), 1, i)
            self.assertIn(f'id="{i}"', tab_cases(), i)
        for i in ("dsList", "healthBox", "libraryBox", "importPanel", "file", "impBox", "sheetBox", "sheet",
                  "skip", "hasHeader", "impName", "impNote", "rawPreview", "doImport", "impMsg", "simLen", "simMean",
                  "simSd", "simSeed", "simName", "simDs", "simDsMsg", "dsPreview", "tfPanel", "tfCols", "tfSelect",
                  "tfDrop", "tfStack", "tfSize", "tfSub", "tfMsg"):
            self.assertEqual(len(re.findall(rf'id="{i}"', HTML)), 1, i)
            self.assertIn(f'id="{i}"', t, i)

    def test_import_is_a_closable_popup(self):
        t = tab_data()
        modal = t[t.index('id="importModal"'):t.index("</div>\n</div>", t.index('id="importModal"'))]
        self.assertIn('role="dialog"', t)
        self.assertIn('id="importPanel"', modal)
        self.assertIn('id="file"', modal)
        self.assertIn('id="importClose"', modal)
        js = (STATIC / "data.js").read_text(encoding="utf-8")
        self.assertIn('"Escape"', js)
        self.assertIn("ev.target === modal", js)     # 点框外关闭
        self.assertIn("dpCloseImport", js)

    def test_sections_collapsible(self):
        t = tab_data()
        secs = re.findall(r'<details class="panel dp-sec" id="(\w+)"( open)?>', t)
        self.assertGreaterEqual(len(secs), 5)
        self.assertEqual(dict(secs)["dpSim"], " open")
        csecs = dict(re.findall(r'<details class="panel dp-sec" id="(\w+)"( open)?>', tab_cases()))
        self.assertEqual(csecs["dpCatalog"], "")          # 公开数据集目录（在“真实数据集”页）默认收起


@unittest.skipUnless(shutil.which("node"), "需要 node")
class FrontendSyntaxTests(unittest.TestCase):
    def test_node_check(self):
        for f in ("data.js", "library.js"):
            out = subprocess.run(["node", "--check", str(STATIC / f)], capture_output=True, text=True, timeout=30)
            self.assertEqual(out.returncode, 0, out.stderr)


if __name__ == "__main__":
    unittest.main()


DATA_FAKE_DOM = r"""
class FakeEl {
  constructor(tag, id) { this.tagName = String(tag).toUpperCase(); this.children = []; this.attrs = {}; this._text = ""; this.id = id || "";
    this.handlers = {}; this.parentElement = null; this.open = false; this.disabled = false; this.value = ""; this.style = {};
    const cls = new Set(); this._cls = cls;
    this.classList = { add: c => cls.add(c), remove: c => cls.delete(c), contains: c => cls.has(c),
                       toggle: (c, on) => { const v = on === undefined ? !cls.has(c) : on; v ? cls.add(c) : cls.delete(c); return v; } }; }
  set className(v) { this._cls.clear(); String(v).split(/\s+/).filter(Boolean).forEach(c => this._cls.add(c)); }
  get className() { return [...this._cls].join(" "); }
  setAttribute(k, v) { this.attrs[k] = String(v); if (k === "id") this.id = String(v); if (k === "class") this.className = v; }
  getAttribute(k) { return this.attrs[k] ?? null; }
  append(...xs) { xs.forEach(x => { if (x === null || x === undefined) return; if (typeof x === "string") { const t = new FakeEl("#text"); t._text = x; x = t; }
    x.parentElement = this; this.children.push(x); }); }
  set innerHTML(v) { this.children = []; }
  get innerHTML() { return ""; }
  set textContent(v) { this._text = String(v); this.children = []; }
  get textContent() { return this._text + this.children.map(c => c.textContent).join(""); }
  all() { return [this, ...this.children.flatMap(c => c.all())]; }
  querySelector(sel) { if (sel.startsWith("#")) return this.all().slice(1).find(e => e.id === sel.slice(1)) || null;
    if (sel === ":scope > .msg") return this.children.find(c => c.classList.contains("msg")) || null; return null; }
  querySelectorAll() { return []; }
  closest(sel) { for (let p = this; p; p = p.parentElement) { if (sel.startsWith("#") ? p.id === sel.slice(1) : p.tagName === sel.toUpperCase()) return p; } return null; }
  addEventListener(t, f) { (this.handlers[t] = this.handlers[t] || []).push(f); }
  fire(t, ev = {}) { (this.handlers[t] || []).forEach(f => f({ target: this, stopPropagation() {}, ...ev })); }
  focus() { document.activeElement = this; }
  scrollIntoView() { this.scrolled = (this.scrolled || 0) + 1; }
}
const REG = {};
const docHandlers = {};
const document = { activeElement: null, readyState: "complete",
  createElement: t => new FakeEl(t), createTextNode: t => { const e = new FakeEl("#text"); e._text = t; return e; },
  getElementById: id => REG[id] || (REG[id] = new FakeEl(id.startsWith("dp") && id !== "dpFoldAll" && id !== "dpListSum" ? "details" : "div", id)),
  querySelectorAll: sel => sel === "#tab-data details.dp-sec" ? ["dpSim", "dpList", "dpLibrary", "dpSamples"].map(i => document.getElementById(i)) : [],
  addEventListener: (t, f) => { (docHandlers[t] = docHandlers[t] || []).push(f); } };
const localStorage = { _s: {}, getItem(k) { return this._s[k] ?? null; }, setItem(k, v) { this._s[k] = String(v); } };
function el(tag, attrs = {}, text) { const e = new FakeEl(tag); for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v); if (text !== undefined) e.textContent = text; return e; }
const $ = id => document.getElementById(id);
function table(h, rows) { const t = new FakeEl("table"); h.forEach(x => t.append(el("th", {}, x))); rows.forEach(r => { const tr = new FakeEl("tr"); r.forEach(v => tr.append(typeof v === "object" ? v : el("td", {}, String(v)))); t.append(tr); }); return t; }
let DATASETS = [];
const listeners = []; function onDatasets(f) { listeners.push(f); } function setDatasets(l) { DATASETS = l; listeners.forEach(f => f(l)); }
const calls = [];
let CATALOG = null;
async function getJSON(url) { calls.push(url); return CATALOG; }
async function post(url, body) { calls.push(url + " " + JSON.stringify(body));
  if (url === "/api/data/catalog") return CATALOG;     // 目录接口只有 POST
  if (url === "/api/data/load_public") return { added: ["x"], datasets: [...DATASETS, { id: "d9", name: CATALOG.builtin.find(b => b.key === body.name).name, source: "imported", rows: 1, cols: 1, meta: { builtin: body.name } }] };
  return { datasets: DATASETS }; }
function busy() {} function fail() {} function goPage(p) { calls.push("go " + p); }
let healthUsed = null; function healthUseDataset(id) { healthUsed = id; }
// common.js 里按界面语言取字段的小函数（中文界面：取 key 本身）
function UI_EN() { return false; }
function pickLang(o, key) { return o ? (o[key] ?? o[key + "_zh"] ?? "") : ""; }
"""


@unittest.skipUnless(shutil.which("node") and HAVE_REPO, "需要 node 和仓库的 datasets 目录")
class DataJsBehaviourTests(unittest.TestCase):
    def test_modal_sections_and_catalog_render(self):
        import json
        import os
        import tempfile
        import textwrap
        cat = samples.catalog_api()
        harness = textwrap.dedent("""
            const fs = require("fs"), vm = require("vm");
            const ctx = { console, setTimeout, JSON, Promise };
            vm.createContext(ctx);
            vm.runInContext(fs.readFileSync(process.argv[2], "utf8") + "\\nCATALOG = " + fs.readFileSync(process.argv[4], "utf8") + ";\\n"
              + fs.readFileSync(process.argv[3], "utf8") + `
              ;(async () => {
                const out = {};
                const modal = $("importModal"); modal.classList.add("hidden");
                $("dsCatalog").parentElement = $("dpCatalog"); $("importPanel").parentElement = modal;
                $("importOpen").onclick(); out.opened = !modal.classList.contains("hidden");
                docHandlers.keydown.forEach(f => f({ key: "Escape", stopPropagation() {} })); out.escClosed = modal.classList.contains("hidden");
                $("importOpen").onclick(); modal.fire("mousedown"); out.outsideClosed = modal.classList.contains("hidden");
                $("importOpen").onclick(); $("importClose").onclick(); out.xClosed = modal.classList.contains("hidden");
                $("importPanel").scrollIntoView(); out.focusOpensImport = !modal.classList.contains("hidden"); $("importClose").onclick();
                $("dpCatalog").open = false; $("dsCatalog").scrollIntoView(); out.revealCatalog = $("dpCatalog").open;
                $("dpSim").open = true; $("dpFoldAll").onclick(); out.foldAll = !$("dpSim").open && !$("dpSamples").open;
                await renderCatalog();
                out.builtin = $("builtinBox").textContent; out.samples = $("sampleBox").textContent;
                out.catalog = $("dsCatalog").textContent; out.sites = $("dsSites").textContent; out.sum = $("dsCatalogSum").textContent;
                const card = $("builtinBox").children[0];
                const loadBtn = card.all().find(e => e.tagName === "BUTTON");
                await loadBtn.onclick(); await new Promise(r => setTimeout(r, 5));
                out.loaded = DATASETS.length === 1;
                const hb = card.all().find(e => e.tagName === "BUTTON" && e.textContent === "数据体检");
                await (hb && hb.onclick()); out.health = healthUsed;
                console.log(JSON.stringify({ out, calls }));
              })().catch(e => { console.error(e.stack); process.exit(1); });`, ctx);
        """)
        tmp = tempfile.mkdtemp()
        try:
            dom, hf, cj = (os.path.join(tmp, n) for n in ("dom.js", "h.js", "cat.json"))
            Path(dom).write_text(DATA_FAKE_DOM, "utf-8")
            Path(hf).write_text(harness, "utf-8")
            Path(cj).write_text(json.dumps(cat, ensure_ascii=False), "utf-8")
            res = subprocess.run(["node", hf, dom, str(STATIC / "data.js"), cj], capture_output=True, text=True, timeout=30)
            self.assertEqual(res.returncode, 0, res.stderr)
            r = json.loads(res.stdout.strip().splitlines()[-1])
            o = r["out"]
            for k in ("opened", "escClosed", "outsideClosed", "xClosed", "focusOpensImport", "revealCatalog", "foldAll", "loaded"):
                self.assertTrue(o[k], k)
            self.assertIn("光刻线宽", o["builtin"])
            self.assertIn("怎么用", o["builtin"])
            self.assertIn("X̄-S", o["builtin"])
            self.assertNotIn("示例", o["builtin"])
            self.assertIn("轴径", o["samples"])
            self.assertIn("下载到我的电脑", o["catalog"])
            self.assertIn("下载链接", o["catalog"])
            self.assertIn("Zenodo", o["sites"])
            self.assertIn("个公开数据集", o["sum"])
            self.assertEqual(o["health"], "d9")
            self.assertTrue(any(c.startswith('/api/data/load_public {"name":"nist_lithography"') for c in r["calls"]))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
