"""第一次打开时数据集列表是空的：各页点计算按钮要说清下一步，不发空编号的请求；示例只在用户要时载入需要的那一份。

在 node 里用 test_stale_results 的假 DOM 跑真实的页面脚本，后端接口换成桩。"""
import re
import shutil
import unittest

from test_stale_results import STATIC, run_ui

from spc_lab.studio import samples

HAVE_NODE = bool(shutil.which("node"))

COMMON = r"""
const sent = [];
const EX = { "轴径": { id: "ex1", name: "示例（模拟）：轴径，25 组 × 5 件", rows: 125, cols: 2, columns: ["diameter", "subgroup"], numeric: ["diameter", "subgroup"], roles: { diameter: "measure", subgroup: "group" }, meta: { sample: true } },
  "均值偏移": { id: "ex2", name: "示例（模拟）：均值偏移 1σ，从第 101 点开始", rows: 200, cols: 2, columns: ["t", "x"], numeric: ["t", "x"], roles: { t: "time", x: "measure" }, meta: { sample: true } },
  "月度产量": { id: "ex3", name: "示例（模拟）：月度产量（趋势+季节）", rows: 96, cols: 2, columns: ["month", "output"], numeric: ["month", "output"], roles: { month: "time", output: "measure" }, meta: { sample: true } } };
let server = [];
global.fetch = (url, opt) => {
  const body = opt && opt.body ? JSON.parse(opt.body) : {};
  sent.push([url, body]);
  let j = { ok: 1, interpretation: null };
  if (url === "/api/data/samples") {
    const add = Object.entries(EX).filter(([k]) => !body.match || EX[k].name.includes(body.match)).map(e => e[1]).filter(d => !server.some(s => s.id === d.id));
    server = [...add, ...server]; j = { added: add.map(d => d.name), datasets: server };
  } else if (url === "/api/data/evicted") j = { evicted: [] };
  return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(j) });
};
"""


@unittest.skipUnless(HAVE_NODE, "需要 node")
class EmptyStartUiTests(unittest.TestCase):
    def test_run_button_without_data_says_next_step(self):
        r = run_ui(COMMON + r"""
(async () => {
const out = {};
const P = page("forecast", [["fcDs", "数据集", "", "select"], ["fcCol", "列", "", "select"], ["fcModel", "模型", "arima"], ["fcPeriod", "周期", "12"], ["fcH", "期数", "12"], ["fcSeasonal", "季节", "add"]], "fcRun", "fcMsg", "fcOut");
loadLoose(["forecast.js"]);
$("fcRun").onclick = fcRun;
$("fcRun").click(); await settle();
out.msg = P.msg.textContent; out.cls = P.msg.className; out.disabled = !!P.btn.disabled; out.sent = sent.length;
LANG = "en"; $("fcRun").click(); await settle(); out.en = P.msg.textContent;
console.log(JSON.stringify(out));
})().catch(e => { console.error(e.stack); process.exit(1); });
""")
        self.assertEqual(r["msg"], "还没有数据：先导入一份，或点“运行示例”。")
        self.assertIn("err", r["cls"])
        self.assertFalse(r["disabled"])
        self.assertEqual(r["sent"], 0)                 # 没有发空编号的请求
        self.assertIn("No data yet", r["en"])

    def test_every_page_checks_for_data_first(self):
        for f, sel in (("cc", "ccDs"), ("analysis", "anDs"), ("msa", "msaDs"), ("forecast", "fcDs"), ("alarm", "alDs"),
                       ("cmp", "cmpDs"), ("flow", "flowDs"), ("mlcc", "mlccDs"), ("nnarch", "nnDs"), ("explainability", "xplDataset")):
            self.assertIn(f'needData("{sel}"', (STATIC / f"{f}.js").read_text("utf-8"), f)

    def test_flow_try_example_loads_one_and_runs(self):
        r = run_ui(COMMON + r"""
(async () => {
const out = {};
const sec = el("section", { class: "tab", id: "tab-flow" }); document.body.append(sec);
["flowPick", "flowDs"].forEach(id => sec.append(el("select", { id })));
["flowFields", "flowDesc", "flowMsg", "flowOut"].forEach(id => sec.append(el("div", { id })));
["flowRun", "flowDelete", "flowSaveRecent"].forEach(id => sec.append(el("button", { id })));
loadLoose(["flow.js"]);
flowRender = (api, res, box) => { box.append(el("p", {}, "图")); };
setDatasets([]); flowInit();
await flowRun(); out.empty = $("flowMsg").textContent; out.sent0 = sent.length;
$("flowPick").value = "t:sub"; $("flowPick").dispatchEvent(new Event("change", { bubbles: true })); await settle();
out.pickLoads = sent.length;                        // 只是换流程：不载入示例
await flowTryExample(); await settle();
out.names = DATASETS.map(d => d.name); out.ds = $("flowDs").value; out.apis = sent.map(s => s[0]);
out.reqDs = sent.filter(s => s[0].startsWith("/api/stats")).map(s => s[1].dataset); out.msg = $("flowMsg").className;
// 用户选了自己的数据再换流程：不换成示例
setDatasets([{ id: "me", name: "我的数据", rows: 9, columns: ["x"], numeric: ["x"], roles: { x: "measure" }, meta: {} }, ...DATASETS]);
$("flowDs").value = "me"; $("flowDs").dispatchEvent(new Event("change", { bubbles: true }));
$("flowPick").value = "t:uni"; $("flowPick").dispatchEvent(new Event("change", { bubbles: true })); await settle();
out.mine = $("flowDs").value;
console.log(JSON.stringify(out));
})().catch(e => { console.error(e.stack); process.exit(1); });
""")
        self.assertIn("还没有数据", r["empty"])
        self.assertEqual(r["sent0"], 0)
        self.assertEqual(r["pickLoads"], 0)
        self.assertEqual(r["names"], ["示例（模拟）：轴径，25 组 × 5 件"])
        self.assertEqual(r["ds"], "ex1")
        self.assertEqual(set(r["reqDs"]), {"ex1"})
        self.assertIn("ok", r["msg"])
        self.assertEqual(r["mine"], "me")

    def test_explainer_and_tutorial_load_only_what_they_need(self):
        r = run_ui(COMMON + r"""
(async () => {
const out = {}; global.module = undefined;
page("cc", [["ccDs", "数据集", "", "select"]], "ccRun", "ccMsg", "ccOut");
datasetSelect($("ccDs"), () => {});
let clicks = 0; $("ccRun").onclick = () => { clicks++; };
loadLoose(["explainers.js", "help.js"]);
// 自己的数据名称里也有“轴径”：不能拿它当示例
server = [{ id: "me", name: "轴径 车间一", rows: 9, cols: 1, columns: ["d"], numeric: ["d"], meta: {} }]; setDatasets(server);
const res = await explainerRunSteps([["ds", "ccDs", "轴径"], ["click", "ccRun"]]);
out.ok = res.ok; out.clicks = clicks; out.sel = $("ccDs").value; out.names = DATASETS.map(d => d.name);
out.picks = {};
["cc", "msa", "alarm", "forecast", "cmp", "analysis", "opt"].forEach(p => { out.picks[p] = !!explainerPick(p); });
const opened = []; global.useDataset = (id, p) => opened.push([id, p]); goPage = (p) => opened.push([null, p]);
await helpOpen(TUTORIALS.zh.find(t => t.id === "forecast"));
await helpOpen(TUTORIALS.zh.find(t => t.id === "import"));
await helpOpen(TUTORIALS.en.find(t => t.id === "start"));
out.opened = opened; out.matches = sent.filter(s => s[0] === "/api/data/samples").map(s => s[1].match);
out.loads = [TUTORIALS.zh, TUTORIALS.en].map(l => l.map(t => (t.load || []).join()));
console.log(JSON.stringify(out));
})().catch(e => { console.error(e.stack); process.exit(1); });
""")
        self.assertTrue(r["ok"])
        self.assertEqual(r["clicks"], 1)
        self.assertEqual(r["sel"], "ex1")
        self.assertEqual(sorted(r["names"]), ["示例（模拟）：轴径，25 组 × 5 件", "轴径 车间一"])
        self.assertTrue(all(r["picks"].values()), r["picks"])
        self.assertEqual(r["opened"], [["ex3", "forecast"], [None, "data"], ["ex1", "cc"]])
        self.assertEqual(r["matches"], ["轴径", "月度产量"])      # 已经有的不再载入
        self.assertEqual(r["loads"][0], r["loads"][1])
        for part in filter(None, r["loads"][0]):
            self.assertEqual(len([n for n in samples.AUTO_NAMES if part in n]), 1, part)

    def test_example_names_in_scripts_match_one_sample(self):
        parts = set(re.findall(r'\["ds", "\w+", "([^"]+)"\]', (STATIC / "explainers.js").read_text("utf-8")))
        parts |= set(re.findall(r'sample: "([^"]+)"', (STATIC / "flow.js").read_text("utf-8")))
        self.assertGreaterEqual(len(parts), 6)
        for part in parts:
            self.assertEqual(len([n for n in samples.AUTO_NAMES if part in n]), 1, part)

    def test_data_page_empty_state(self):
        r = run_ui(COMMON + r"""
(async () => {
const out = {};
const sec = el("section", { class: "tab", id: "tab-data" }); document.body.append(sec);
const card = el("div", { class: "panel dp-empty hidden", id: "dpEmpty" }); card.append(el("button", { id: "dpEmptyImport" }), el("button", { id: "dpEmptySamples" })); sec.append(card);
["dpList"].forEach(id => { const d = el("details", { class: "panel dp-sec", id }); d.append(el("div", { id: "dsList" }), el("div", { id: "dsPreview" }), el("span", { id: "dpListSum" })); sec.append(d); });
["simProc", "simFault", "simDelta", "simTau", "simLen", "simMean", "simSd", "simSeed", "simName"].forEach(id => sec.append(el("input", { id })));
loadLoose(["data.js"]);
setDatasets([]); await settle();
out.emptyCard = !card.classList.contains("hidden"); out.listHidden = $("dpList").classList.contains("hidden"); out.tables = $("dsList").querySelectorAll("table").length;
$("dpEmptySamples").click(); await settle(); await settle();
out.sent = sent.filter(s => s[0] === "/api/data/samples").map(s => s[1]);
out.card2 = card.classList.contains("hidden"); out.list2 = !$("dpList").classList.contains("hidden"); out.n = DATASETS.length;
out.text = $("dsList").textContent;
console.log(JSON.stringify(out));
})().catch(e => { console.error(e.stack); process.exit(1); });
""")
        self.assertTrue(r["emptyCard"])
        self.assertTrue(r["listHidden"])
        self.assertEqual(r["tables"], 0)
        self.assertEqual(r["sent"], [{}])
        self.assertTrue(r["card2"])
        self.assertTrue(r["list2"])
        self.assertEqual(r["n"], 3)
        self.assertIn("示例数据（3）", r["text"])
        self.assertIn("移除全部示例", r["text"])


if __name__ == "__main__":
    unittest.main()
