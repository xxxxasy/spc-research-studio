"""2026-12-22 系统复查（前端，F22-ui-a）的回归用例：〇 公共问题、一–十二 各页。

UI 行为在 node 里用 test_panels.FAKE_DOM（和浏览器一样 new Event 默认不冒泡）跑真实的页面脚本；
后端的整数检查直接调用 Python 接口。"""
import re
import shutil
import subprocess
import unittest

from test_panels import FAKE_DOM, STATIC
from test_stale_results import PRELUDE, run_ui

HAVE_NODE = bool(shutil.which("node"))


def read(name):
    return (STATIC / name).read_text(encoding="utf-8")


# ---------------------------------------------------------------- 0-1 程序里派发的 change 也让旧结果标旧
SCEN_BUBBLE = r"""
(async () => {
const out = {};
out.defaultBubbles = new Event("change").bubbles;
const P = page("forecast", [["fcCol", "数据列", "x"], ["fcH", "向后预测几期", "12"]], "fcRun", "fcMsg", "fcOut");
const ds = el("select", { id: "fcDs" }); ds.append(el("option", { value: "d1" }, "A（10 行）"), el("option", { value: "d2" }, "B（10 行）")); ds.value = "d1";
P.sec.querySelector(".panel").prepend(ds);
P.btn.onclick = () => { busy(P.btn, P.msg, "x"); setTimeout(() => { P.out.innerHTML = ""; P.out.append(el("table")); P.btn.disabled = false; }, 0); };
P.btn.click(); await settle();
out.after = ResultState.state("fcOut");
ds.value = "d2"; ds.dispatchEvent(new Event("change"));          // 浏览器里默认不冒泡
out.afterProgrammaticSwitch = ResultState.state("fcOut");
P.btn.click(); await settle();
out.again = ResultState.state("fcOut");
ResultState.touched(ds);                                       // 程序改值、没有派发事件
out.afterTouched = ResultState.state("fcOut");
console.log(JSON.stringify(out));
})().catch(e => { console.error(e.stack); process.exit(1); });
"""

# ---------------------------------------------------------------- 0-2 收起的面板里的出错框：展开、聚焦
SCEN_COLLAPSED = r"""
(async () => {
const out = {};
const P = page("analysis", [["anLsl", "规格下限", "-3"], ["anUsl", "规格上限", "3"]], "anRun", "anMsg", "anOut");
// 第二个设置面板（默认收起），出错的框在里面
const left = P.sec.querySelector(".grid2").children[0];
const p2 = el("div", { class: "panel" }); p2.append(el("h2", {}, "规格"));
const d = el("div"); const inp = el("input", { id: "anTarget" }); d.append(el("label", { for: "anTarget" }, "目标值"), inp); p2.append(d);
left.append(p2);
makeCollapsible(p2, { header: p2.firstElementChild, open: false });
out.collapsedBefore = p2.classList.contains("pu-collapsed");
const det = el("details", { class: "panel" }); const inp2 = el("input", { id: "anTol" }); det.append(el("summary", {}, "更多"), el("label", { for: "anTol" }, "公差"), inp2); left.append(det);
P.btn.onclick = () => { busy(P.btn, P.msg, "x"); const e = new Error("目标值须在规格限之间"); e.field = "target"; setTimeout(() => fail(P.btn, P.msg, e), 0); };
P.btn.click(); await settle();
out.collapsedAfter = p2.classList.contains("pu-collapsed");
out.focused = document.activeElement === inp;
out.badField = inp.classList.contains("rs-badfield");
// numReq：空着的必填框报“请填写 xx”，红字贴到框旁、<details> 展开
P.btn.onclick = () => { busy(P.btn, P.msg, "x"); try { numReq("anTol"); } catch (e) { fail(P.btn, P.msg, e); return; } P.btn.disabled = false; };
P.btn.click(); await settle();
out.reqMsg = P.msg.textContent; out.detOpen = !!det.open; out.tolBad = inp2.classList.contains("rs-badfield");
// 藏起来的框（这次用不到）不检查
const hid = el("div", { class: "hidden" }); const inp3 = el("input", { id: "anHidden" }); hid.append(inp3); left.append(hid);
out.hiddenVal = numReq("anHidden") === undefined; out.hiddenDef = numReq("anHidden", 5);
inp3.value = "0"; out.zeroKept = numReq("anHidden");
console.log(JSON.stringify(out));
})().catch(e => { console.error(e.stack); process.exit(1); });
"""

# ---------------------------------------------------------------- 0-3 机器学习监控：结果不进左栏
SCEN_MLCC = r"""
(async () => {
const out = {};
const sec = el("section", { class: "tab", id: "tab-cc" }); document.body.append(sec);
load(["mlcc.js"]);
mlccBuild(sec);
await settle();
const grid = $("mlccPanel").querySelector(".grid2");
$("mlccOut").innerHTML = ""; $("mlccOut").append(el("div", { class: "figure" }), el("table"));
ResultState.begin("mlcc"); ResultState.done("mlcc"); await settle();
ResultState.stale("mlcc");
out.gridKids = grid.children.length;
out.outParentIsGrid = $("mlccOut").parentNode === grid;
out.barInRight = !!grid.children[1].querySelector(".rsbar");
// 没选数据集：走 fail()，已有结果标“这次没算成”
await mlccRun(); await settle();
out.noDsState = ResultState.state("mlcc");
out.noDsMsg = $("mlccMsg").textContent;
// 空的参数框 = 默认值（不发），不当成 0
$("mlccHold").value = ""; out.hold = mlccRequest().holdout;
// 通用保护：结果容器直接放在 grid2 里时，提示条不会变成网格的一格
const P = page("opt", [["optProblem", "问题", "statistical"]], "optRun", "optMsg", "optOut");
const g = P.sec.querySelector(".grid2"); const o = $("optOut"); g.append(o);
o.innerHTML = ""; o.append(el("table"));
ResultState.begin("opt"); ResultState.done("opt"); await settle(); ResultState.stale("opt");
out.guard = { barInGrid: g.children.some(c => c.classList.contains("rsbar")), wrapped: o.parentNode !== g && o.parentNode.classList.contains("rs-cell") };
console.log(JSON.stringify(out));
})().catch(e => { console.error(e.stack); process.exit(1); });
"""

# ---------------------------------------------------------------- 0-4 加入报告的设置是这份结果自己的请求；0-10 本结果写全
SCEN_OWN_REQUEST = r"""
(async () => {
const out = {};
setDatasets([{ id: "d1", name: "轴径", rows: 100, columns: ["x", "sg"], numeric: ["x"] }]);
const P = page("cc", [["ccCol", "数据列", "x"]], "ccRun", "ccMsg", "ccOut");
const ds = el("select", { id: "ccDs" }); ds.append(el("option", { value: "d1" }, "轴径（100 行）")); ds.value = "d1"; P.sec.querySelector(".panel").prepend(ds);
const ch = el("select", { id: "ccChart" }); ch.append(el("option", { value: "xbar_r" }, "X̄-R 图")); ch.value = "xbar_r"; P.sec.querySelector(".panel").prepend(ch);
reply({ "/api/stats/chart": (b) => ({ ok: 1 }) });
P.btn.onclick = async () => { busy(P.btn, P.msg, "x");
  try { await post("/api/stats/chart", { dataset: "d1", chart: "xbar_r", column: "x", by: "sg", phase1: 20, limits_from: "known", mu: 10 });
    P.out.innerHTML = ""; P.out.append(el("table"), el("p", { class: "small" }, "X̄-R")); P.btn.disabled = false; } catch (e) { fail(P.btn, P.msg, e); } };
P.btn.click(); await settle();
// 案例页 / 一键流程也调用同一个接口（换了数据和图）
await post("/api/stats/chart", { dataset: "d9", chart: "imr", column: "y" });
attachRepBar("ccOut");
addToReport("ccOut");
const it = REPORT.items[REPORT.items.length - 1];
out.cfg = it && it.config ? it.config.request : null;
out.ctx = ResultState.context("ccOut");
console.log(JSON.stringify(out));
})().catch(e => { console.error(e.stack); process.exit(1); });
"""

# ---------------------------------------------------------------- 0-8 右下角提示不互相覆盖；表格换行列
SCEN_NOTICES = r"""
(async () => {
const out = {};
showSaveNotice({ ok: true, mode: "dialog", path: "/Users/me/Downloads/a.csv", name: "a.csv" });
showHintNotice("这一页还没有结果");
const st = $("floatStack");
out.stack = st ? st.children.map(c => c.id) : [];
out.saveKept = $("saveNotice").textContent.includes("/Users/me/Downloads/a.csv");
const t = table(["项目", "值"], [["σ", "很长的说明文字"]], { wrap: [1] });
out.wrap = t.querySelectorAll("td").map(td => td.className);
console.log(JSON.stringify(out));
})().catch(e => { console.error(e.stack); process.exit(1); });
"""

# ---------------------------------------------------------------- 二十（〇 里的严重项）一键流程：标旧、保留已填的值、不默认第一列
SCEN_FLOW = r"""
(async () => {
const out = {};
const DS_LIST = [{ id: "d1", name: "均值偏移", rows: 100, columns: ["t", "x", "y"], numeric: ["t", "x", "y"], roles: { t: "time", x: "measure", y: "measure" } },
                   { id: "d2", name: "别的数据", rows: 50, columns: ["序号", "w"], numeric: ["序号", "w"], roles: { "序号": "id", w: "measure" } }];
const sec = el("section", { class: "tab", id: "tab-flow" }); document.body.append(sec);
const g = el("div", { class: "grid2" }); sec.append(g);
const left = el("div"), lp = el("div", { class: "panel" }); left.append(lp);
["flowPick", "flowDs"].forEach(id => { lp.append(el("label", { for: id }, id), el("select", { id })); });
lp.append(el("p", { id: "flowDesc" }), el("div", { id: "flowFields" }), el("button", { id: "flowRun" }, "运行流程"), el("button", { id: "flowDelete" }), el("button", { id: "flowSaveRecent" }), el("div", { id: "flowMsg", class: "msg" }));
const right = el("div"), rp = el("div", { class: "panel" }); rp.append(el("div", { id: "flowOut" })); right.append(rp); g.append(left, right);
global.LAST_CALLS = global.LAST_CALLS || {};
loadLoose(["flow.js"]);
["renderNormality", "renderCapability", "renderTest", "renderCc", "renderSim", "renderLabeled", "renderForecast", "renderOpt", "renderGauge", "renderGlm", "renderAlarm", "renderMultivariate"].forEach(n => { global[n] = (r, o) => o.append(el("table")); });
global.mathInto = (n, t) => { n.textContent = t; };
flowInit();
setDatasets(DS_LIST);
$("flowPick").value = "t:uni"; $("flowDs").value = "d1"; flowFields(true);
out.col0 = $("flowF_column").value;
$("flowF_lsl").value = "9.9"; $("flowF_column").value = "y";
// 切回本页、数据集列表变化：重建字段，但保留已填的值
document.dispatchEvent(new CustomEvent("pageshown", { detail: { name: "flow", first: false } }));
out.keptLsl = $("flowF_lsl").value; out.keptCol = $("flowF_column").value;
setDatasets(DS_LIST.slice());
out.keptLsl2 = $("flowF_lsl").value;
// 换一份数据：默认列名不在里面时按角色挑测量列，不挑第一列（序号）
$("flowDs").value = "d2"; $("flowDs").dispatchEvent(new Event("change"));
out.colD2 = $("flowF_column").value;
$("flowDs").value = "d1"; $("flowDs").dispatchEvent(new Event("change"));
reply({ "/api/stats/normality": () => ({ interpretation: null }), "/api/stats/chart": () => ({ interpretation: null }), "/api/stats/capability": () => ({ interpretation: null }) });
$("flowRun").click(); for (let i = 0; i < 12; i++) await tick();
out.ran = ResultState.state("flowOut");
$("flowF_usl").value = "10.1"; $("flowF_usl").dispatchEvent(new Event("input", { bubbles: true }));
out.afterEdit = ResultState.state("flowOut");
attachRepBar("flowOut");
out.addRefused = addToReport("flowOut") === false;
// 换流程：回到默认值
$("flowPick").value = "t:fc"; $("flowPick").dispatchEvent(new Event("change")); await settle();
$("flowPick").value = "t:uni"; $("flowPick").dispatchEvent(new Event("change")); await settle();
out.resetLsl = $("flowF_lsl").value;
// 预测流程：预测步数填 0 就是 0（不再被 || 12 换掉）
$("flowPick").value = "t:fc"; flowFields(true); out.fcCol = $("flowF_column").value; $("flowF_h").value = "0";
out.h0 = flowSteps().steps[0].request.h;
$("flowF_h").value = ""; out.hEmpty = flowSteps().steps[0].request.h;
console.log(JSON.stringify(out));
})().catch(e => { console.error(e.stack); process.exit(1); });
"""


@unittest.skipUnless(HAVE_NODE, "需要 node")
class CommonUiTests(unittest.TestCase):
    def test_0_1_programmatic_change_marks_stale(self):
        r = run_ui(SCEN_BUBBLE)
        self.assertFalse(r["defaultBubbles"], "FAKE_DOM 的 Event 应和浏览器一样默认不冒泡")
        self.assertEqual(r["after"], "fresh")
        self.assertEqual(r["afterProgrammaticSwitch"], "stale", r)
        self.assertEqual(r["again"], "fresh")
        self.assertEqual(r["afterTouched"], "stale")

    def test_0_2_error_in_collapsed_panel_is_revealed(self):
        r = run_ui(SCEN_COLLAPSED)
        self.assertTrue(r["collapsedBefore"])
        self.assertFalse(r["collapsedAfter"], r)
        self.assertTrue(r["focused"] and r["badField"], r)
        self.assertIn("请填写“公差”", r["reqMsg"])
        self.assertTrue(r["detOpen"] and r["tolBad"], r)
        self.assertTrue(r["hiddenVal"])
        self.assertEqual(r["hiddenDef"], 5)
        self.assertEqual(r["zeroKept"], 0)

    def test_0_3_ml_result_not_squeezed_into_left_column(self):
        r = run_ui(SCEN_MLCC)
        self.assertEqual(r["gridKids"], 2, r)
        self.assertFalse(r["outParentIsGrid"])
        self.assertTrue(r["barInRight"])
        self.assertEqual(r["noDsState"], "failed")
        self.assertIn("请先选择数据集", r["noDsMsg"])
        self.assertEqual(r["hold"], 0.3)
        self.assertEqual(r["guard"], {"barInGrid": False, "wrapped": True})

    def test_0_4_report_config_is_the_results_own_request(self):
        r = run_ui(SCEN_OWN_REQUEST)
        self.assertIsNotNone(r["cfg"])
        self.assertEqual(r["cfg"]["dataset"], "d1")
        self.assertEqual(r["cfg"]["chart"], "xbar_r")
        for need in ("轴径", "x", "X̄-R", "第一阶段 = 20", "分组 / 子组列 sg", "控制限来自给定参数", "μ = 10"):
            self.assertIn(need, r["ctx"])

    def test_0_8_notices_stack_and_table_wrap(self):
        r = run_ui(SCEN_NOTICES)
        self.assertEqual(sorted(r["stack"]), ["hintNotice", "saveNotice"])
        self.assertTrue(r["saveKept"])
        self.assertEqual(r["wrap"], ["left", "wrap"])

    def test_flow_stale_and_keeps_fields(self):
        r = run_ui(SCEN_FLOW)
        self.assertEqual(r["col0"], "x")
        self.assertEqual((r["keptLsl"], r["keptCol"], r["keptLsl2"]), ("9.9", "y", "9.9"))
        self.assertEqual(r["colD2"], "w")
        self.assertEqual(r["ran"], "fresh")
        self.assertEqual(r["afterEdit"], "stale")
        self.assertTrue(r["addRefused"])
        self.assertEqual(r["resetLsl"], "")
        self.assertEqual(r["h0"], 0)
        self.assertEqual(r["hEmpty"], 12)


class CommonStaticTests(unittest.TestCase):
    def test_0_1_listeners_capture_and_dispatches_bubble(self):
        rs = read("resultstate.js")
        self.assertIn('document.addEventListener("input", onEdit, true)', rs)
        self.assertIn('document.addEventListener("change", onEdit, true)', rs)
        bad = []
        for p in sorted(STATIC.glob("*.js")):
            for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
                if re.search(r'new Event\("(change|input)"\)', line):
                    bad.append(f"{p.name}:{n}")
        self.assertEqual(bad, [], "派发 change/input 要写 { bubbles: true }")
        # “用它分析”只改目标页的下拉框
        self.assertIn('document.getElementById("tab-" + page)', read("data.js"))

    def test_0_5_page_export_skips_old_results(self):
        js = read("exportall.js")
        self.assertIn('closest(".rs-stale, .rs-busy")', js)
        self.assertIn("没有打包的旧结果", js)
        self.assertIn("pageStates(page)", read("resultstate.js"))

    def test_0_6_save_feedback_uses_save_result(self):
        for f, need in (("exportall.js", "saveResultText(r.saved)"), ("repro.js", "await reproDownload("), ("nnarch.js", "saveResultText(saved)"),
                        ("data.js", "saveResultText(res)"), ("figstyle.js", "return saveFile(blob, name, opts || {})")):
            self.assertIn(need, read(f), f)
        self.assertNotIn('b.textContent = T("已下载", "Downloaded")', read("simfigs.js"))

    def test_0_7_no_plus_value_reads_in_request_builders(self):
        # 计算请求里不再用 +$("x").value（空框 = 0）；只剩显示用的维数判断
        # 允许：显示用的维数 / 预设判断、显示文字，以及同一行先判断了“不为空”才读的
        allowed = re.compile(r'\+\$\("(dim|preset|p1n)"\)\.value')
        bad = []
        for f in ("sim.js", "cc.js", "cmp.js", "sweep.js", "analysis.js", "causal.js", "data.js", "alarm.js", "msa.js", "opt.js", "forecast.js", "mlcc.js", "nnarch.js"):
            for n, line in enumerate(read(f).splitlines(), 1):
                for m in re.finditer(r'\+\$\("(\w+)"\)\.value|\+nnVal\("(\w+)"\)|\+inp\.value', line):
                    i = m.group(1) or m.group(2) or ""
                    guarded = i and (f'$("{i}").value !== ""' in line or f'if ($("{i}").value)' in line or f'nnVal("{i}") !== ""' in line
                                     or f'&& $("{i}").value)' in line)
                    if not allowed.match(m.group(0)) and not guarded and "先预热" not in line:
                        bad.append(f"{f}:{n}: {m.group(0)}")
        self.assertEqual(bad, [])
        self.assertNotIn("|| 12", read("flow.js"))
        self.assertIn("function numReq(", read("common.js"))

    def test_0_9_form_toggle_has_aria_label(self):
        self.assertIn('"aria-label": uxT("收起左侧设置")', read("ux.js"))

    def test_units_for_new_result_areas(self):
        rs = read("resultstate.js")
        for key in ("flow", "methodVal", "methodAi", "methodText", "repro"):
            self.assertIn(f'key: "{key}"', rs)
        self.assertIn('also: ["csv"]', rs)
        self.assertIn('also: ["cmpCsv"]', rs)
        self.assertIn('forms: ["vsiPanel", "seed"]', rs)
        self.assertIn("ResultState.register", read("health.js"))
        self.assertIn('ResultState.stale("nn")', read("nnarch.js"))

    def test_same_column_guards(self):
        for f in ("cc.js", "cases.js", "flow.js"):
            self.assertRegex(read(f), r"同一列不能既当数据又当", f)
        self.assertIn("故障标签列也在监控列里", read("cmp.js"))

    def test_role_based_auto_picks(self):
        self.assertIn('role: "measure"', read("nnarch.js"))
        self.assertIn('(r === "measure" || r === "count")', read("explainability.js"))
        self.assertIn('columnSelect($("cmpLabel"), ds, { kind: "all", role: "label" })', read("cmp.js"))
        self.assertIn('"data-role": role(c)', read("health.js"))

    def test_cc_known_mode_draws_no_phase_split(self):
        js = read("cc.js")
        self.assertIn('if (mode !== "known" && p.phase1 && p.phase1 < n)', js)
        self.assertIn('if (e.phase1 && phaseMode(r) !== "known")', js)
        self.assertIn('min="0.000001" max="0.2"', read("index.html"))


class PageItemStaticTests(unittest.TestCase):
    """一–十二 各页的小项：代码里有对应的处理（行为在上面的 node 用例和真实浏览器里核对）。"""
    CHECKS = [
        ("1-4 导入弹窗 Tab 循环", "data.js", "function dpTrapTab("),
        ("1-5 删除数据集后下拉框换掉也标旧", "common.js", "ResultState.touched(sel)"),
        ("2-3 复现表格填错有提示", "repro.js", "function reproMark("),
        ("2-3 复现结果标旧", "repro.js", 'ResultState.stale("repro")'),
        ("3-3 窗口 / 变量个数超范围报错", "nnarch.js", "function nnIntIn("),
        ("3-4 每层表换行并可横向滚动", "nnarch.js", "wrap: [5]"),
        ("5-3 样本量建议全部失败按失败处理", "sim.js", "if (!nOk) return fail("),
        ("5-4 偏移量报错贴框", "sim.js", 'simFieldErr("偏移量请用逗号分隔的数字", "deltas")'),
        ("6-1 默认目标改了标旧", "sweep.js", "ResultState.touched(t)"),
        ("6-2 图例多时加高", "sweep.js", "17 * ((res.charts || []).length + 1)"),
        ("8-4 判异规则参数非数字报错", "cc.js", "ruleValue(t, k, true)"),
        ("11-1 案例标题按这次的计划写", "resultstate.js", 'headAt: "done"'),
        ("11-3 重新分析后折叠框保持打开", "cases.js", "adv.open = true"),
        ("12-2 假设值空着报错", "analysis.js", 'req[h0Key] = numReq("anH0")'),
        ("9-2 保留比例 0 的含义", "mlcc.js", "保留比例填 0"),
        ("0-6 CSV 交给 saveFile", "sim.js", 'saveFile(blob, "spc_simulated_path.csv")'),
    ]

    def test_items_present(self):
        for item, f, need in self.CHECKS:
            self.assertIn(need, read(f), item)


class BackendIntegerTests(unittest.TestCase):
    def test_int_fields_reject_fractions(self):
        from spc_lab.studio.api import InputError, _num
        self.assertEqual(_num({"k": 3.0}, "k", 1, 0, 10, int), 3)
        self.assertEqual(_num({"k": "4"}, "k", 1, 0, 10, int), 4)
        for bad in (2.7, "2.5", True, None):
            with self.assertRaises(InputError):
                _num({"k": bad}, "k", 1, 0, 10, int)

    def test_causal_and_profile_reject_fractions(self):
        from spc_lab.engine import causal
        self.assertTrue(hasattr(causal, "CausalError"))
        src = (STATIC.parent.parent / "engine" / "causal.py").read_text(encoding="utf-8")
        self.assertIn("not f.is_integer()", src)
        prof = (STATIC.parent / "profile.py").read_text(encoding="utf-8")
        self.assertIn("须为整数", prof)

    def test_compare_phase1_zero_not_silently_replaced(self):
        src = (STATIC.parent / "compare.py").read_text(encoding="utf-8")
        self.assertIn('phase1 in (None, "")', src)
        self.assertNotIn('phase1 in (None, "", 0)', src)

    def test_path_returns_seed(self):
        from spc_lab.studio.api import path_demo
        r = path_demo({"process": {"model": "iid"}, "charts": [{"type": "shewhart"}], "length": 30, "seed": 7, "n_cal": 200, "target_arl0": 20})
        self.assertEqual(r["seed"], 7)


if __name__ == "__main__":
    unittest.main()
