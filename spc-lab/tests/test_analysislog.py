"""分析记录（analysislog.js）：结果上方的“＋ 加入分析记录”、记录抽屉、送进报告（走 report.js 的 REPORT）、
本地存储的大小上限、项目文件保存 / 打开，以及中英文词条。"""
import json
import shutil
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

from spc_lab.studio import server

STATIC = Path(server.__file__).resolve().parent / "static"
JS = (STATIC / "analysislog.js").read_text(encoding="utf-8")
CSS = (STATIC / "uxextra.css").read_text(encoding="utf-8")
REPORT_JS = (STATIC / "report.js").read_text(encoding="utf-8")


class AnalysisLogTextTests(unittest.TestCase):
    def test_public_functions(self):
        for name in ("function openAnalysisLog()", "function closeAnalysisLog()", "function addAnalysisLog(outId, btn)",
                     "function analysisLogCount()", "Object.assign(window, { openAnalysisLog"):
            self.assertIn(name, JS)
        self.assertIn('"alogchange"', JS)
        self.assertIn('$("alogBadge")', JS)

    def test_reuses_report_path(self):
        # 按钮挂在 report.js 的 repBar 上；结构化内容用 report.js 的 snapshot；送进报告写 REPORT 并调用 repSave / repRender
        self.assertIn("function repBar(outId)", REPORT_JS)
        self.assertIn("function snapshot(out)", REPORT_JS)
        self.assertIn("const PROJECT_HOOKS = {", REPORT_JS)
        self.assertIn("repBar = function (outId)", JS)
        self.assertIn('typeof snapshot === "function" ? snapshot(out)', JS)
        self.assertIn("REPORT.items.push(", JS)
        self.assertIn("repSave();", JS)
        self.assertIn("PROJECT_HOOKS.alog = {", JS)
        self.assertIn("PX_STORAGE_SKIP.push(ALOG_KEY)", JS)

    def test_local_storage_with_cap(self):
        self.assertIn('const ALOG_KEY = "spcAnalysisLog.v1";', JS)
        self.assertIn("ALOG_MAX_BYTES", JS)
        self.assertIn("localStorage.setItem(ALOG_KEY", JS)

    def test_snapshot_strips_controls_and_ids(self):
        self.assertIn('clone.querySelectorAll("[id]").forEach(n => n.removeAttribute("id"))', JS)
        self.assertIn(".fbtns", JS)
        self.assertIn("/^on/i.test(a.name)", JS)       # 不带进任何内联事件
        self.assertIn('/^ai[A-Z]/.test(e.id)', JS)     # AI 密钥等设置不记进参数摘要
        self.assertIn('"password"', JS)

    def test_i18n_only_adds_missing(self):
        self.assertIn("if (!(zh in I18N_DICT)) I18N_DICT[zh] = e", JS)
        self.assertNotIn("Object.assign(I18N_DICT", JS)
        self.assertIn('add: ["＋ 加入分析记录", "+ Add to analysis log"]', JS)

    def test_styles(self):
        for sel in (".alog-drawer", ".alog-card", ".alog-params", ".alog-acts", ".alog-toast", ".alogbar", "@media print"):
            self.assertIn(sel, CSS)

    def test_new_files_not_in_index_yet_or_after_dependencies(self):
        # index.html 由主线程加标签；加了的话必须排在 report.js、projectx.js（analysislog）和 data.js（datapreview）之后
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        pos = lambda f: html.find(f'<script src="/static/{f}"></script>')
        if pos("analysislog.js") >= 0:
            self.assertGreater(pos("analysislog.js"), pos("report.js"))
            self.assertGreater(pos("analysislog.js"), pos("projectx.js"))
        if pos("datapreview.js") >= 0:
            self.assertGreater(pos("datapreview.js"), pos("data.js"))


HARNESS = r"""
const fs = require("fs"), vm = require("vm");
const ctx = { console, JSON, Promise, setTimeout, clearTimeout };
vm.createContext(ctx);
const stubs = `
  const I18N_DICT = { "参数": "Parameter (kept)" };
  let LANG = "zh"; const tr = (s) => s;
  const store = {}; const localStorage = { getItem: k => (k in store ? store[k] : null), setItem: (k, v) => { if (String(v).length > 4e6) throw new Error("quota"); store[k] = String(v); }, removeItem: k => { delete store[k]; } };
  const events = [];
  class CustomEvent { constructor(t, o) { this.type = t; this.detail = o && o.detail; } }
  class MutationObserver { constructor(f) { this.f = f; } observe() {} }
  const requestAnimationFrame = (f) => 0;
  const document = { body: {}, addEventListener() {}, dispatchEvent: (e) => events.push([e.type, e.detail]), querySelectorAll: () => [] };
  function mk(tag, attrs = {}, text) { const e = { tag, attrs, textContent: text, children: [], classList: { toggle() {}, add() {}, remove() {}, contains: () => false },
    append(...x) { this.children.push(...x); }, insertBefore(x, ref) { const i = ref ? this.children.indexOf(ref) : -1; if (i < 0) this.children.push(x); else this.children.splice(i, 0, x); } }; return e; }
  const el = mk; const $ = () => null;
  function repBar(outId) { const b = mk("div", { class: "repbar" }); b.append(mk("button", {}, "＋ 加入报告"), mk("button", {}, "去报告页")); return b; }
  let REPORT = { items: [] }; let REPORT_STORED = true; let saves = 0;
  function repSave() { saves++; } function repRender() {}
  const PROJECT_HOOKS = { sim: {} }; const PX_STORAGE_SKIP = ["spcReport.v1"];
`;
const test = `
  ;(() => {
    const out = {};
    const bar = repBar("ccOut");
    out.bar = bar.children.map(c => c.textContent);
    out.wrapped = repBar.alogWrapped === true;
    const it = { id: "a1", title: "质量控制图：过程受控", page: "质量控制图", part: "质量控制图", time: "t", lang: "zh", note: "看第 3 点",
      params: [["控制图", "EWMA"], ["λ", "0.2"]], html: "<div class='figure'><div class='alog-figslot' data-fig='0'></div></div>",
      figs: ["<svg id=\\"g\\"><marker id=\\"m\\"/><path marker-end=\\"url(#m)\\"/><use href=\\"#m\\"/></svg>"],
      blocks: [{ type: "insight", level: "good", label: "达标", headline: "过程受控", sections: [{ title: "主要发现", items: [{ ok: null, text: "没有点出界" }] }] },
               { type: "figure", title: "EWMA 图", fig: 0 }, { type: "figure", title: "丢了", fig: 5 },
               { type: "table", headers: ["k", "v"], rows: [["ARL", "370"]] }],
      config: { api: "/api/stats/chart", request: { dataset: "d1" } } };
    ALOG.items.unshift(it); alogSave();
    out.count = analysisLogCount();
    out.event = events[events.length - 1];
    out.stored = JSON.parse(store["spcAnalysisLog.v1"]).items.length;
    out.expanded = alogExpandBlocks(it).map(b => b.type + ":" + (b.svg ? "svg" : ""));
    out.text = alogText(it);
    alogToReport(it);
    const r = REPORT.items[0];
    out.report = { n: REPORT.items.length, title: r.title, note: r.note, page: r.page, config: r.config, saves,
                   types: r.blocks.map(b => b.type), last: r.blocks[r.blocks.length - 1], figsvg: r.blocks[1].svg.slice(0, 4) };
    out.sent = !!it.sent;
    out.prefixed = alogIdPrefix(it.figs[0], "p_");
    // 存储上限：先去掉最旧卡片的 HTML 副本，还不够就不再写进本地
    ALOG.items.push({ id: "old", title: "旧", html: "x".repeat(ALOG_MAX_BYTES), figs: [], blocks: [] });
    alogSave();
    out.dropHtml = !("html" in ALOG.items[1]) && ALOG_STORED && "html" in ALOG.items[0];
    ALOG.items.push({ id: "huge", title: "大", figs: ["y".repeat(ALOG_MAX_BYTES)], blocks: [] });
    alogSave();
    out.notStored = !ALOG_STORED && store["spcAnalysisLog.v1"] === undefined && ALOG.items.length === 3;
    // 项目文件
    out.skip = PX_STORAGE_SKIP.includes("spcAnalysisLog.v1");
    const saved = PROJECT_HOOKS.alog.save();
    out.hookSaved = saved.items.length;
    PROJECT_HOOKS.alog.load({ items: [{ id: "z", title: "来自项目", blocks: [] }, null] });
    out.hookLoaded = ALOG.items.map(x => x.title);
    PROJECT_HOOKS.alog.load(null);
    out.hookKeep = ALOG.items.length;
    ALOG.items = []; out.emptySave = PROJECT_HOOKS.alog.save();
    out.dict = [I18N_DICT["参数"], I18N_DICT["分析记录"], I18N_DICT["＋ 加入分析记录"]];
    console.log(JSON.stringify(out));
  })();
`;
vm.runInContext(stubs + fs.readFileSync(process.argv[2], "utf8") + test, ctx);
"""


@unittest.skipUnless(shutil.which("node"), "需要 node")
class AnalysisLogNodeTests(unittest.TestCase):
    def test_node_check(self):
        out = subprocess.run(["node", "--check", str(STATIC / "analysislog.js")], capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)

    def test_behaviour(self):
        tmp = tempfile.mkdtemp()
        try:
            hf = Path(tmp) / "h.js"
            hf.write_text(textwrap.dedent(HARNESS), "utf-8")
            res = subprocess.run(["node", str(hf), str(STATIC / "analysislog.js")], capture_output=True, text=True, timeout=60)
            self.assertEqual(res.returncode, 0, res.stderr)
            o = json.loads(res.stdout.strip().splitlines()[-1])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        # 按钮插在“＋ 加入报告”和“去报告页”之间
        self.assertEqual(o["bar"], ["＋ 加入报告", "＋ 加入分析记录", "去报告页"])
        self.assertTrue(o["wrapped"])
        self.assertEqual(o["count"], 1)
        self.assertEqual(o["event"], ["alogchange", {"count": 1}])
        self.assertEqual(o["stored"], 1)
        self.assertEqual(o["expanded"], ["insight:", "figure:svg", "table:"])     # 找不到的图不带进报告
        for s in ("质量控制图：过程受控", "控制图: EWMA", "[达标] 过程受控", "  - 没有点出界", "[图] EWMA 图", "ARL\t370", "备注: 看第 3 点"):
            self.assertIn(s, o["text"])
        rep = o["report"]
        self.assertEqual(rep["n"], 1)
        self.assertEqual(rep["title"], "质量控制图：过程受控")
        self.assertEqual(rep["note"], "看第 3 点")
        self.assertEqual(rep["config"], {"api": "/api/stats/chart", "request": {"dataset": "d1"}})
        self.assertGreaterEqual(rep["saves"], 1)
        self.assertEqual(rep["types"], ["insight", "figure", "table", "table"])
        self.assertEqual(rep["last"]["rows"], [["控制图", "EWMA"], ["λ", "0.2"]])   # 参数摘要作为表附在后面
        self.assertEqual(rep["figsvg"], "<svg")
        self.assertTrue(o["sent"])
        self.assertIn('id="p_m"', o["prefixed"])
        self.assertIn("url(#p_m)", o["prefixed"])
        self.assertIn('href="#p_m"', o["prefixed"])
        self.assertTrue(o["dropHtml"])
        self.assertTrue(o["notStored"])
        self.assertTrue(o["skip"])
        self.assertEqual(o["hookSaved"], 3)
        self.assertEqual(o["hookLoaded"], ["来自项目"])
        self.assertEqual(o["hookKeep"], 1)
        self.assertIsNone(o["emptySave"])
        self.assertEqual(o["dict"], ["Parameter (kept)", "Analysis log", "+ Add to analysis log"])


if __name__ == "__main__":
    unittest.main()
