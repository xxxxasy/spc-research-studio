"""2026-12-22 系统复查前端问题（第十三到二十四节，以及“加入报告”记错页面、导出“已导出”不看保存结果）的回归用例。

动态检查在 node 里用 test_panels.FAKE_DOM + test_stale_results.PRELUDE 跑真实的页面脚本，只把后端接口和画图换成桩；
CSS 和少数难在假 DOM 里跑的地方用静态检查。"""
import re
import unittest

from test_panels import STATIC
from test_stale_results import HAVE_NODE, run_ui


def read(name):
    return (STATIC / name).read_text(encoding="utf-8")


# ---------------------------------------------------------------- 0-4 / 19-1：加入报告、问 AI 只用本页发起的调用
SCEN_CALLS_BY_PAGE = r"""
(async () => {
const out = {};
loadLoose(["aidock.js"]);
const show = (name) => document.querySelectorAll("section.tab").forEach(s => s.classList.toggle("hidden", s.id !== "tab-" + name));
const C = page("cc", [["ccCol", "数据列", "x"]], "ccRun", "ccMsg", "ccOut");
const F = page("flow", [], "flowRun", "flowMsg", "flowOut");
show("cc");
let release = null;
reply({ "/api/stats/chart": (b) => ({ chart: b.chart, interpretation: { level: "good", zh: { headline: "受控" } } }) });
await post("/api/stats/chart", { dataset: "d1", chart: "xbar_r", column: "diameter" });
// 在一键流程页又算了一次同一个接口（I-MR、别的数据集）
show("flow");
await post("/api/stats/chart", { dataset: "d2", chart: "imr", column: "x" });
// 控制图页的计算发起后、结果回来前换了页：仍算控制图页的
show("cc");
const slow = new Promise(r => { release = r; });
const realFetch = global.fetch;
global.fetch = (url, opt) => slow.then(() => realFetch(url, opt));
const p = post("/api/stats/chart", { dataset: "d1", chart: "xbar_s", column: "diameter" });
show("flow");
release(); await p; global.fetch = realFetch;
show("cc");
C.out.innerHTML = ""; C.out.append(el("div", { class: "insight good" }, "受控"), el("table"));
addToReport("ccOut");
out.ccConfig = REPORT.items[REPORT.items.length - 1].config.request;
out.lastAny = LAST_CALLS["/api/stats/chart"].request.chart;
out.byPage = { cc: CALLS_BY_PAGE.cc["/api/stats/chart"].request.chart, flow: CALLS_BY_PAGE.flow["/api/stats/chart"].request.chart };
out.dockCc = dockContext("cc").request.chart;
// 分析记录读同一份
const info = alogPageInfo($("ccOut"), "ccOut");
out.alog = info.call ? info.call.request.chart : null;
// 旧项目文件恢复的、没写页面的记录：照旧可用；按页面重建索引
Object.keys(CALLS_BY_PAGE).forEach(k => delete CALLS_BY_PAGE[k]);
LAST_CALLS["/api/stats/forecast"] = { api: "/api/stats/forecast", request: { model: "arima" }, time: "2026-01-01T00:00:00Z" };
LAST_CALLS["/api/stats/chart"].page = "cc";
repIndexCalls();
out.legacy = lastCallFor(REP_TARGETS.fcOut, "fcOut") ? "found" : "none";
out.reindexed = CALLS_BY_PAGE.cc && CALLS_BY_PAGE.cc["/api/stats/chart"] ? CALLS_BY_PAGE.cc["/api/stats/chart"].request.chart : null;
// 别页根本没有算过时，不拿别页的
Object.keys(CALLS_BY_PAGE).forEach(k => delete CALLS_BY_PAGE[k]);
CALLS_BY_PAGE.flow = { "/api/stats/chart": { api: "/api/stats/chart", request: { chart: "imr" }, time: "2026-01-02T00:00:00Z", page: "flow" } };
out.noBorrow = lastCallFor(REP_TARGETS.ccOut, "ccOut");
console.log(JSON.stringify(out));
})();
"""

# ---------------------------------------------------------------- 19-2 / 19-3：没内容时有反馈；Word 报告按保存结果写提示
SCEN_REPORT_SAVE = r"""
(async () => {
const out = {};
const R = page("cc", [], "ccRun", "ccMsg", "ccOut");
const b = el("button"); b.textContent = "＋ 加入报告";
R.out.innerHTML = ""; R.out.append(el("p", {}, ""));
out.emptyRet = addToReport("ccOut", b);
out.emptyBtn = b.textContent;
// 一键流程的报告条目记下各步的请求（以前没有计算设置）
const FL = page("flow", [], "flowRun", "flowMsg", "flowOut");
FL.out.innerHTML = ""; FL.out.append(el("div", { class: "insight good" }, "流程"), el("table"));
global.FLOW_LAST = () => ({ name: "单变量过程体检", steps: [{ title: "正态性检验", ok: true, api: "/api/stats/normality", request: { dataset: "d1", column: "x" } }] });
addToReport("flowOut");
const fc = REPORT.items[REPORT.items.length - 1].config;
out.flowCfg = fc ? { api: fc.api, n: fc.request.steps.length, col: fc.request.steps[0].request.column } : null;
["repTitle", "repAuthor", "repSummary", "repBody"].forEach(id => { const e = el("input", { id }); document.body.append(e); });
const ap = el("input", { id: "repAppendix", type: "checkbox" }); document.body.append(ap);
const docx = el("button", { id: "repDocx" }), msg = el("div", { id: "repMsg", class: "msg" }); document.body.append(docx, msg);
REPORT.items = [{ title: "t", page: "p", time: "", note: "", blocks: [{ type: "paragraph", text: "x" }], config: null }];
reply({ "/api/report/docx": () => ({ base64: btoa("PK"), mime: "application/zip", filename: "r.docx", bytes: 4096 }) });
global.saveFile = async () => ({ ok: false, cancelled: true, name: "r.docx" });
await repDocx();
out.cancel = { cls: msg.className, text: msg.textContent };
global.saveFile = async () => ({ ok: true, mode: "dialog", path: "/Users/me/r.docx", name: "r.docx" });
await repDocx();
out.saved = { cls: msg.className, text: msg.textContent };
global.saveFile = async () => ({ ok: false, error: "磁盘已满", name: "r.docx" });
await repDocx();
out.failed = { cls: msg.className, text: msg.textContent };
console.log(JSON.stringify(out));
})();
"""

# ---------------------------------------------------------------- 17：知识库
SCEN_KNOWLEDGE = r"""
(async () => {
const out = {};
loadLoose(["knowledge.js"]);
["kbCardMsg", "kbViewer", "kbPatOut", "kbPatMsg", "kbDistOut", "kbDistMsg", "kbListInfo", "kbList", "kbAskOut"].forEach(id => document.body.append(el("div", { id })));
["kbFChart", "kbFType", "kbFYear", "kbFSource"].forEach(id => { const s = el("select", { id }); s.append(el("option", { value: "" }, "全部")); document.body.append(s); });
document.body.append(el("input", { id: "kbQ" }));
const pb = el("button", { id: "kbPatBtn" }), db = el("button", { id: "kbDistBtn" }); document.body.append(pb, db);
let cards = [{ id: "A", title: "Paper A", charts: [], topics: [], chart_labels: [], authors: "", data_type: "x" }, { id: "B", title: "Paper B", charts: [], topics: [], chart_labels: [], authors: "", data_type: "x" }];
const list = () => ({ cards, facets: { charts: [], data_types: [], years: [], sources: [] }, sections: [], total: cards.length, n_builtin: 0, n_user: cards.length, user_dir: "~", builtin_dir_found: true, distilled: { built: true, stale: false } });
reply({
  "/api/knowledge/list": list,
  "/api/knowledge/get": (b) => (b.id === "A" ? { card: { id: "A", title: "Paper A", sections: {}, features: {} }, markdown: "" } : { status: 404, json: { error: "没有这张卡片" } }),
  "/api/knowledge/patterns": () => ({ n_cards: cards.length, observations: [{ zh: "观察" }], facets: {} }),
  "/api/knowledge/distill": () => ({ built: "刚才", card_ids: cards.map(c => c.id), rules: [], meta_table: [], path: "~" }),
  "/api/knowledge/exclude": (b) => { cards = cards.map(c => (c.id === b.id ? { ...c, excluded: b.excluded } : c)); return { excluded: b.excluded }; },
  "/api/knowledge/export": () => ({ base64: btoa("PK"), name: "cards.zip", count: 2 }),
});
await kbLoadList(); await settle();
// 17-2：打开 A 成功，再打开不存在的 B：查看器里不再是 A
await kbOpen("A"); await settle();
out.openA = $("kbViewer").textContent.includes("Paper A");
await kbOpen("B"); await settle();
out.openFail = { stillA: $("kbViewer").textContent.includes("Paper A"), text: $("kbViewer").textContent, current: KB.current };
// 17-1：汇总、提炼之后标“测试/排除”：两处都标旧，并带重算按钮；重算后去掉
await kbPatterns(); await kbDistill(true); await settle();
out.freshBefore = $("kbPatOut").classList.contains("rs-stale") || $("kbDistOut").classList.contains("rs-stale");
await kbSetExcluded("A", true); await settle();
const note = (id) => { const f = $(id).firstElementChild; return f && f.classList.contains("kb-stalenote") ? f.textContent : ""; };
out.afterExclude = { pat: $("kbPatOut").classList.contains("rs-stale"), dist: $("kbDistOut").classList.contains("rs-stale"), patNote: note("kbPatOut"), distNote: note("kbDistOut") };
await kbPatterns(); await settle();
out.afterRerun = { pat: $("kbPatOut").classList.contains("rs-stale"), note: note("kbPatOut"), dist: $("kbDistOut").classList.contains("rs-stale") };
// 列表在别处变了（导入了一张新卡片）：也标旧
await kbDistill(true); await settle();
cards = cards.concat([{ id: "C", title: "Paper C", charts: [], topics: [], chart_labels: [], authors: "", data_type: "x" }]);
await kbLoadList(); await settle();
out.afterImport = $("kbDistOut").classList.contains("rs-stale");
// 17-3：导出时取消保存：不写“已导出”
global.saveFile = async () => ({ ok: false, cancelled: true, name: "cards.zip" });
await kbExport(); await settle();
out.exportCancel = { text: $("kbCardMsg").textContent, cls: $("kbCardMsg").className };
global.saveFile = async () => ({ ok: true, mode: "dialog", path: "/tmp/cards.zip", name: "cards.zip" });
await kbExport(); await settle();
out.exportOk = $("kbCardMsg").textContent;
console.log(JSON.stringify(out));
})();
"""

# ---------------------------------------------------------------- 20-2 / 20-3 / 20-4：一键流程的字段
SCEN_FLOW = r"""
(async () => {
const out = {};
["flowPick", "flowDs"].forEach(id => document.body.append(el("select", { id })));
["flowFields", "flowDesc", "flowMsg", "flowOut"].forEach(id => document.body.append(el("div", { id })));
["flowRun", "flowDelete", "flowSaveRecent"].forEach(id => document.body.append(el("button", { id })));
loadLoose(["flow.js"]);
setDatasets([{ id: "d1", name: "我的数据", rows: 50, columns: ["序号", "diameter2", "batch"], numeric: ["序号", "diameter2"] },
             { id: "d2", name: "月度", rows: 40, columns: ["t", "output"], numeric: ["t", "output"] }]);
flowInit();
$("flowDs").value = "d1";
$("flowPick").value = "t:sub"; $("flowPick").dispatchEvent(new Event("change")); await settle();
$("flowDs").value = "d1"; $("flowDs").dispatchEvent(new Event("change")); await settle();
out.defaults = { column: $("flowF_column").value, by: $("flowF_by").value, lsl: $("flowF_lsl").value };
// 用户填了规格限、换了列，再切回本页 / 数据集列表变了：保留
$("flowF_lsl").value = "9.9"; $("flowF_usl").value = "10.1";
document.dispatchEvent(new CustomEvent("pageshown", { detail: { name: "flow", first: false } }));
setDatasets(DATASETS.concat([{ id: "d3", name: "别的", rows: 3, columns: ["a"], numeric: ["a"] }]));
out.kept = { lsl: $("flowF_lsl").value, usl: $("flowF_usl").value, column: $("flowF_column").value, ds: $("flowDs").value };
// 换了数据集才回到默认值
$("flowDs").value = "d2"; $("flowDs").dispatchEvent(new Event("change")); await settle();
out.resetOnDs = $("flowF_lsl").value;
// 测量列和子组列选成同一列：不发请求，报错
$("flowDs").value = "d1"; $("flowDs").dispatchEvent(new Event("change")); await settle();
const posted = [];
reply({ "/api/stats/chart": (b) => { posted.push(b); return {}; }, "/api/stats/normality": (b) => { posted.push(b); return {}; } });
$("flowF_by").append(el("option", { value: "diameter2" }, "diameter2")); $("flowF_by").value = "diameter2";
await flowRun(); await settle();
out.same = { posted: posted.length, msg: $("flowMsg").textContent, cls: $("flowMsg").className };
// 20-4：预测步数填 0 照样发 0（由后端拒绝），周期空着 = 无季节
$("flowPick").value = "t:fc"; $("flowPick").dispatchEvent(new Event("change")); await settle();
$("flowDs").value = "d2"; $("flowDs").dispatchEvent(new Event("change")); await settle();
$("flowF_h").value = "0"; $("flowF_period").value = "";
const plan = flowSteps();
out.fc = { h: plan.steps[0].request.h, period: plan.steps[0].request.period, column: plan.steps[0].request.column };
console.log(JSON.stringify(out));
})();
"""

# ---------------------------------------------------------------- 15-1 / 16-1：按角色选列 + 同列检查
SCEN_COLUMNS = r"""
(async () => {
const out = {};
const sels = ["msaDs", "msaKind", "msaPhase", "msaCols", "msaLabel", "msaGy", "msaGpart", "msaGop", "msaAy", "msaAf", "msaTy", "msaTs", "msaTa", "msaTstd", "msaLy", "msaLref", "msaLpart", "msaOy",
  "alDs", "alCols", "alLabel", "alMethod"];
sels.forEach(id => { const s = el("select", { id }); if (["msaCols", "msaAf", "alCols"].includes(id)) s.setAttribute("multiple", ""); document.body.append(s); });
["msaGtol", "alRef", "alAfter", "alAlarm", "alArl0", "alWindow"].forEach(id => document.body.append(el("input", { id })));
["alHelp"].forEach(id => document.body.append(el("div", { id })));
// select 多选的 selected 状态：PRELUDE 的 value 只管单选，这里够用
loadLoose(["msa.js", "alarm.js"]);
const ds = { id: "g", name: "我的量具数据", rows: 60, columns: ["序号", "time", "零件", "操作员", "测量值", "参考值", "rating", "样品", "检验员"],
  numeric: ["序号", "time", "测量值", "参考值"] };
msaPick(ds);
out.msa = { gy: $("msaGy").value, part: $("msaGpart").value, op: $("msaGop").value, ts: $("msaTs").value, ta: $("msaTa").value, ty: $("msaTy").value,
  ly: $("msaLy").value, lref: $("msaLref").value, cols: [...$("msaCols").selectedOptions].map(o => o.value) };
const err = (url, req) => { try { msaCheckColumns(url, req); return ""; } catch (e) { return e.message + "|" + e.field; } };
out.msaSame = err("/api/stats/gage", { column: "测量值", part: "零件", operator: "零件" });
out.msaOk = err("/api/stats/gage", { column: "测量值", part: "零件", operator: "操作员" });
out.attrSame = err("/api/stats/attribute", { column: "rating", sample: "样品", appraiser: "样品" });
out.linSame = err("/api/stats/gage_linearity", { column: "测量值", reference: "测量值" });
out.glmSame = err("/api/stats/glm", { column: "y", factors: ["a", "y"] });
const ads = { id: "a", name: "我的过程数据", rows: 100, columns: ["序号", "time", "temp", "pres", "fault_log"], numeric: ["序号", "time", "temp", "pres"] };
alPick(ads);
out.alCols = [...$("alCols").selectedOptions].map(o => o.value);
const aerr = (req) => { try { alCheckColumns(req); return ""; } catch (e) { return e.message + "|" + e.field; } };
out.alSame = aerr({ columns: ["temp", "fault_log"], label: "fault_log" });
out.alNone = aerr({ columns: [] });
console.log(JSON.stringify(out));
})();
"""

# ---------------------------------------------------------------- 21-1：流程图文字写错时旧图标旧
SCEN_DIAGRAM = r"""
(async () => {
const out = {};
const P = page("diagram", [["diagText", "图的内容", "a -> b", "textarea"]], "diagNone", "diagMsg", "diagOut");
global.DiagStyle = { DATA: { themes: {}, default: "academic" }, themeIds: () => [] };
loadLoose(["diagram.js"]);
drawDiagram = () => el("svg");
reply({ "/api/diagram": (b) => (b.text.includes("->") && !b.text.includes("((") ? { title: "图", nodes: [1, 2], edges: [1], warnings: [] } : { status: 400, json: { error: "第 1 行：括号没有配对" } }) });
await diagRender(); await settle();
attachRepBar("diagOut");
$("diagOut").prepend(repBar("diagOut"));
out.first = { fig: !!$("diagOut").querySelector(".figure"), stale: $("diagOut").classList.contains("rs-stale") };
$("diagText").value = "a -> ((b";
await diagRender(); await settle();
const btns = $("diagOut").querySelectorAll("button").filter(b => !b.classList.contains("linkish"));
out.bad = { stale: $("diagOut").classList.contains("rs-stale"), note: ($("diagStaleNote") || { textContent: "" }).textContent,
  disabled: btns.length > 0 && btns.every(b => b.disabled), add: addToReport("diagOut"), items: REPORT.items.length, msg: $("diagMsg").textContent };
$("diagText").value = "a -> c";
await diagRender(); await settle();
out.fixed = { stale: $("diagOut").classList.contains("rs-stale"), note: !!$("diagStaleNote") };
console.log(JSON.stringify(out));
})();
"""

# ---------------------------------------------------------------- 0-5（项目导出部分）/ 18-3：旧结果不进项目包和论文
SCEN_STALE_EXPORTS = r"""
(async () => {
const out = {};
loadLoose(["aidock.js", "projectx.js", "paper.js"]);
svgString = (s) => "<svg id='" + (s.getAttribute("data-k") || "") + "'/>";
const A = page("analysis", [["anCol", "数据列", "x"]], "anRun", "anMsg", "anOut");
const C = page("cc", [["ccCol", "数据列", "x"]], "ccRun", "ccMsg", "ccOut");
const fig = (k) => { const f = el("div", { class: "figure" }); const s = el("svg", { viewBox: "0 0 760 300", "data-k": k }); f.append(el("div", { class: "ftitle" }), s); return f; };
A.out.innerHTML = ""; A.out.append(fig("fresh"));
C.out.innerHTML = ""; C.out.append(fig("old")); C.out.classList.add("rs-stale");
const figs = pxCollectFigures();
out.px = { n: figs.length, svg: figs.map(f => f.svg), skipped: PX_STALE_SKIPPED };
// 论文“从统计分析结果填入”：控制图页结果已标旧 → 跳过，只取统计分析页的
const show = (name) => document.querySelectorAll("section.tab").forEach(s => s.classList.toggle("hidden", s.id !== "tab-" + name));
reply({ "/api/stats/normality": () => ({ input: { column: "x" }, interpretation: { level: "good", zh: { headline: "正态" } } }),
        "/api/stats/chart": () => ({ chart_name: "I-MR", input: { column: "x" }, interpretation: { level: "good", zh: { headline: "受控" } } }) });
show("analysis"); $("anRun").click(); await post("/api/stats/normality", { column: "x" });
show("cc"); await post("/api/stats/chart", { chart: "imr" });
ResultState.done("ccOut"); ResultState.stale("ccOut");
const r = paperAnalysisPicks();
out.paper = { picks: r.picks.map(p => p.a), skipped: r.skipped };
console.log(JSON.stringify(out));
})();
"""


@unittest.skipUnless(HAVE_NODE, "需要 node")
class F22UiNodeTests(unittest.TestCase):
    def test_report_and_dock_use_calls_of_the_result_page(self):
        r = run_ui(SCEN_CALLS_BY_PAGE)
        self.assertEqual(r["ccConfig"]["chart"], "xbar_s", r)            # 控制图页最近一次（中途换页也记在控制图页）
        self.assertEqual(r["lastAny"], "xbar_s")
        self.assertEqual(r["byPage"], {"cc": "xbar_s", "flow": "imr"})
        self.assertEqual(r["dockCc"], "xbar_s")
        self.assertEqual(r["alog"], "xbar_s")
        self.assertEqual(r["legacy"], "found")
        self.assertEqual(r["reindexed"], "xbar_s")
        self.assertIsNone(r["noBorrow"])

    def test_report_feedback_and_docx_save_result(self):
        r = run_ui(SCEN_REPORT_SAVE)
        self.assertIs(r["emptyRet"], False)
        self.assertIn("还没有可加入", r["emptyBtn"])
        self.assertEqual(r["flowCfg"], {"api": "flow", "n": 1, "col": "x"})
        self.assertNotIn("已生成", r["cancel"]["text"])
        self.assertIn("取消", r["cancel"]["text"])
        self.assertNotIn("ok", r["cancel"]["cls"])
        self.assertIn("已生成 Word 报告", r["saved"]["text"])
        self.assertIn("/Users/me/r.docx", r["saved"]["text"])
        self.assertIn("ok", r["saved"]["cls"])
        self.assertIn("err", r["failed"]["cls"])
        self.assertIn("磁盘已满", r["failed"]["text"])

    def test_knowledge_open_fail_stale_rules_and_export(self):
        r = run_ui(SCEN_KNOWLEDGE)
        self.assertTrue(r["openA"])
        self.assertFalse(r["openFail"]["stillA"], r)
        self.assertIn("没打开卡片 B", r["openFail"]["text"])
        self.assertIn("A", r["openFail"]["text"])                       # 说明之前那张已收起
        self.assertIsNone(r["openFail"]["current"])
        self.assertFalse(r["freshBefore"])
        self.assertTrue(r["afterExclude"]["pat"] and r["afterExclude"]["dist"], r)
        self.assertIn("测试/排除", r["afterExclude"]["patNote"])
        self.assertIn("重新提炼", r["afterExclude"]["distNote"])
        self.assertFalse(r["afterRerun"]["pat"])
        self.assertEqual(r["afterRerun"]["note"], "")
        self.assertTrue(r["afterRerun"]["dist"])                          # 规则还没重新提炼
        self.assertTrue(r["afterImport"])
        self.assertNotIn("已导出", r["exportCancel"]["text"])
        self.assertIn("取消", r["exportCancel"]["text"])
        self.assertIn("已导出 2 张卡片", r["exportOk"])
        self.assertIn("/tmp/cards.zip", r["exportOk"])

    def test_flow_fields_roles_keep_values_and_numbers(self):
        r = run_ui(SCEN_FLOW)
        self.assertEqual(r["defaults"]["column"], "diameter2", r)        # 不选“序号”
        self.assertEqual(r["defaults"]["by"], "batch")                    # 子组列选分组列，不选测量列
        self.assertEqual(r["kept"], {"lsl": "9.9", "usl": "10.1", "column": "diameter2", "ds": "d1"})
        self.assertEqual(r["resetOnDs"], "9.95")
        self.assertEqual(r["same"]["posted"], 0, r)
        self.assertIn("同时被选作", r["same"]["msg"])
        self.assertIn("err", r["same"]["cls"])
        self.assertEqual(r["fc"]["h"], 0)                                 # 填 0 不再变成 12
        self.assertIsNone(r["fc"]["period"])
        self.assertEqual(r["fc"]["column"], "output")

    def test_msa_and_alarm_columns_by_role_and_distinct(self):
        r = run_ui(SCEN_COLUMNS)
        m = r["msa"]
        self.assertEqual((m["gy"], m["part"], m["op"]), ("测量值", "零件", "操作员"), r)
        self.assertEqual((m["ts"], m["ta"]), ("样品", "检验员"))
        self.assertEqual(m["ty"], "rating")
        self.assertEqual((m["ly"], m["lref"]), ("测量值", "参考值"))
        self.assertEqual(m["cols"], ["测量值", "参考值"])                  # 不含序号、时间
        self.assertIn("操作员列和零件列选了同一列", r["msaSame"])
        self.assertTrue(r["msaSame"].endswith("|Gop"))
        self.assertEqual(r["msaOk"], "")
        self.assertIn("同一列", r["attrSame"])
        self.assertIn("同一列", r["linSame"])
        self.assertTrue(r["glmSame"].endswith("|Af"))
        self.assertEqual(r["alCols"], ["temp", "pres"])
        self.assertTrue(r["alSame"].endswith("|Label"))
        self.assertIn("至少选一个", r["alNone"])

    def test_diagram_keeps_old_figure_marked_when_text_is_wrong(self):
        r = run_ui(SCEN_DIAGRAM)
        self.assertTrue(r["first"]["fig"])
        self.assertFalse(r["first"]["stale"])
        self.assertTrue(r["bad"]["stale"], r)
        self.assertIn("旧图", r["bad"]["note"])
        self.assertTrue(r["bad"]["disabled"])
        self.assertIs(r["bad"]["add"], False)
        self.assertEqual(r["bad"]["items"], 0)
        self.assertIn("括号", r["bad"]["msg"])
        self.assertEqual(r["fixed"], {"stale": False, "note": False})

    def test_project_zip_and_paper_fill_skip_stale_results(self):
        r = run_ui(SCEN_STALE_EXPORTS)
        self.assertEqual(r["px"]["n"], 1, r)
        self.assertIn("fresh", r["px"]["svg"][0])
        self.assertEqual(r["px"]["skipped"], 1)
        self.assertEqual(r["paper"]["picks"], ["/api/stats/normality"], r)
        self.assertEqual(len(r["paper"]["skipped"]), 1)


class F22UiStaticTests(unittest.TestCase):
    def test_exports_wait_for_save_result(self):
        self.assertIn('columnSelect($("fcCol"), ds, { role: "measure" })', read("forecast.js"))
        nb = read("notebook.js")
        self.assertNotRegex(nb, r"function saveFile\(")                 # 不再遮住公共 saveFile
        self.assertIn("window.saveFile(blob, name)", nb)
        pf = read("profile.js")
        self.assertIn("await saveFile(blob, name, { notice: false })", pf)
        px = read("projectx.js")
        self.assertIn("await downloadBlob(b64ToBlob(r.base64, \"application/zip\"), r.filename, { notice: false })", px)
        self.assertNotIn("已下载 ${r.filename}", px)
        pp = read("paper.js")
        self.assertIn("const sv = await saveB64(r.base64, r.filename, r.mime)", pp)
        ri = read("refimport.js")
        self.assertEqual(ri.count("kbSaidSaved(m, sv,"), 2)
        self.assertNotIn("a.click(); a.remove();\n    const label", ri)

    def test_dock_close_has_accessible_name_and_narrow_width(self):
        self.assertIn('iconButton("close", { id: "dockClose", title: tr("收起（Esc）") }, tr("收起“问 AI”"))', read("aidock.js"))
        css = read("align.css")
        self.assertRegex(css, r"@media \(max-width:760px\) \{ body \.dock \{ width:auto; left:var\(--float-gap\); max-width:none; \} \}")

    def test_guide_card_in_flow_not_overlay(self):
        js = read("help.js")
        body = js[js.index("function guideShow("):js.index("function guideOnPage(")]
        self.assertNotIn("height:0", body)
        self.assertNotIn("position:absolute;top:2px", body)
        self.assertIn('role: "region"', body)
        self.assertIn("if (hadFocus && nx.focus) nx.focus();", body)

    def test_topbar_and_figure_title_wrap(self):
        css = read("align.css")
        self.assertIn(".figure .ftitle { flex-wrap:wrap;", css)
        self.assertIn(".figure .ftitle > .fbtns { margin-left:auto; }", css)
        m = re.search(r"@media \(max-width:1200px\) \{(.*?)\n\}", css, re.S)
        self.assertTrue(m)
        self.assertIn("font-size:0", m.group(1))
        self.assertIn(":not(#langBtn)", m.group(1))
        self.assertRegex(css, r"@media \(max-width:600px\) \{\n  \.topbar \{ height:auto;")

    def test_new_strings_in_i18n(self):
        i18n = read("i18n.js")
        for s in ("这里还没有可加入的结果", "Word 报告已生成，正在保存…", "文件没有存成。", "收起“问 AI”", "重新汇总", "重新提炼",
                  "旧图：图的文字有误，没能重画；下面是上一次排好的图。改正文字后会自动重画。"):
            self.assertIn(f'"{s}"', i18n, s)


if __name__ == "__main__":
    unittest.main()
