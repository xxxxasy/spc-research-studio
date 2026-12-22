"""界面修复第 4 批（用户 2026-12-21 实测 U1–U10）的回归用例。

U1 参数区响应式换行、U2 长结果不撑宽页面（各组明细纵向表）、U3 弹出面板往上开、U4 列角色、U5 同列保护、
U6 “[object …]” 标题、U7 旧结果（因果页、知识库问答、导出按钮）、U8 结果写明实际方法设置、U9 报错不露内部字段名、
U10 知识库（公式排版、筛选收起详情、EWMA 识别、问答阈值、规则状态刷新）。

没有真浏览器：版式只能做静态检查（CSS 规则在、类名用上了），交互在 node 的假 DOM 里跑真实页面脚本。"""
import importlib
import re
import shutil
import unittest
from collections import OrderedDict
from pathlib import Path

import numpy as np

from test_panels import STATIC
from test_stale_results import run_ui

HAVE_NODE = bool(shutil.which("node"))


def read(name):
    return (STATIC / name).read_text(encoding="utf-8")


def css_rule(css, selector):
    m = re.search(re.escape(selector) + r"\s*\{([^}]*)\}", css)
    return m.group(1) if m else ""


# ---------------------------------------------------------------- U1 / U2 / U3：版式（静态）
class LayoutCssTests(unittest.TestCase):
    def setUp(self):
        self.css = read("console.css")

    def test_u1_rows_wrap_with_min_field_width(self):
        row = css_rule(self.css, ".row")
        self.assertIn("flex-wrap:wrap", row)
        field = css_rule(self.css, ".row > div")
        self.assertIn("min-width:min(var(--field-min, 92px), 100%)", field)
        self.assertIn("flex:1 1 var(--field-min, 92px)", field)
        self.assertNotIn(".row > div { flex:1; min-width:0; }", self.css, "旧规则：字段可以被挤到 0 宽，只剩微调箭头")

    def test_u1_param_grid_auto_fill(self):
        g = css_rule(self.css, ".pgrid")
        self.assertIn("display:grid", g)
        self.assertIn("repeat(auto-fill, minmax(min(var(--field-min, 128px), 100%), 1fr))", g)
        self.assertIn(".row input[type=number], .pgrid input[type=number] { min-width:84px; }", self.css)
        self.assertIn('class: "pgrid", id: "mlccParams"', read("mlcc.js"), "机器学习的参数区（随机森林 9 个字段）用参数网格")

    def test_u1_fixed_number_widths_fit_small_values(self):
        # 0.0027、1e-4（显示为 0.0001）这类值：输入框至少约 84–96px 才放得下数字和微调箭头
        self.assertIn(".chart-item input[type=number] { width:96px; min-width:84px; }", self.css)
        nn = read("nnarch.js")
        self.assertIn("#nnBox .nn-bar input[type=number]{width:96px}", nn)
        self.assertIn("#nnBox .nn-insp input[type=number]{width:96px}", nn)

    def test_u2_results_never_widen_page(self):
        self.assertIn(".grid2 > * { min-width:0; }", self.css)
        out = css_rule(self.css, '[id$="Out"], .result-box')
        for need in ("min-width:0", "max-width:100%", "overflow-x:auto"):
            self.assertIn(need, out)
        det = css_rule(self.css, ".grp-detail")
        self.assertIn("max-height:340px", det)
        self.assertIn("overflow:auto", det)
        self.assertIn("position:sticky", css_rule(self.css, ".grp-detail th"))

    def test_u2_no_single_line_join_of_group_arrays(self):
        js = read("analysis.js")
        body = js[js.index("function renderTest("):js.index('$("anRun").onclick')]
        for bad in ('r.means.map(v => fmt(v)).join', 'r.sds.map(v => fmt(v)).join', 'r.medians.map(v => fmt(v)).join',
                    'r.props.map(v => fmt(v)).join', 'inp.groups.join("，")'):
            self.assertNotIn(bad, body)

    def test_u3_popups_open_upward_or_cap_height(self):
        self.assertIn(".uxpickpane.uxup { top:auto; bottom:calc(100% + 6px); }", read("ux.css"))
        self.assertIn("uxFitPane(cur, pane)", read("ux.js"))
        self.assertIn("max-height:calc(100vh - 16px); overflow:auto;", read("figstyle.css"))
        fs = read("figstyle.js")
        self.assertIn("spaceBelow >= spaceAbove", fs)
        self.assertIn("pop.style.maxHeight", fs)


# ---------------------------------------------------------------- U4：列角色（后端）
class ColumnRoleTests(unittest.TestCase):
    def test_classify_user_cases(self):
        from spc_lab.studio.colroles import classify
        sub = np.repeat(np.arange(1, 26), 5).astype(float)
        dia = np.random.default_rng(1).normal(10, 0.02, 125)
        self.assertEqual(classify("subgroup", sub), "group")
        self.assertEqual(classify("diameter", dia), "measure")
        self.assertEqual(classify("wafer_id", np.arange(1, 26.0)), "id")
        self.assertEqual(classify("defects", np.random.default_rng(2).poisson(4, 25).astype(float)), "count")
        self.assertEqual(classify("时间", np.arange(1, 5.0)), "time")
        self.assertEqual(classify("t", np.arange(1, 301.0)), "time")
        self.assertEqual(classify("测量", np.array([1.2, 1.3, np.nan, 1.5])), "measure")
        self.assertEqual(classify("fault_type", [""] * 10 + ["a"] * 5), "label")
        # 名字看不出来时看取值：逐行递增的整数 = 编号，成块重复的整数 = 子组，0/1 = 事件标签
        self.assertEqual(classify("c1", np.arange(1, 50.0)), "id")
        self.assertEqual(classify("c2", sub), "group")
        self.assertEqual(classify("c3", np.array([0, 1, 1, 0, 1, 0.0])), "label")

    def test_dataset_info_carries_roles(self):
        from spc_lab.studio.store import STORE
        ds = STORE.add("角色测试", OrderedDict([("wafer_id", np.arange(1, 26.0)), ("defects", np.arange(25.0) % 7)]), "imported")
        try:
            info = ds.info()
            self.assertEqual(info["roles"], {"wafer_id": "id", "defects": "count"})
        finally:
            STORE.remove(ds.id)

    def test_prop_test_needs_event_on_continuous_column(self):
        from spc_lab.studio import analysis
        from spc_lab.studio.api import InputError
        from spc_lab.studio.store import STORE
        rng = np.random.default_rng(3)
        ds = STORE.add("比例测试", OrderedDict([("diameter", rng.normal(10, 0.02, 125)), ("ok", (rng.random(125) < 0.3).astype(float))]),
                       "imported")
        try:
            with self.assertRaises(InputError) as cm:
                analysis.hypothesis_test({"dataset": ds.id, "test": "prop_one", "column": "diameter", "p0": 0.5})
            self.assertEqual(cm.exception.field, "event")
            self.assertIn("不是 0/1 事件列", str(cm.exception))
            r = analysis.hypothesis_test({"dataset": ds.id, "test": "prop_one", "column": "ok", "p0": 0.5})
            k = int(np.sum(ds.numeric("ok") == 1))
            self.assertEqual(r["input"]["event_counts"], [[k, 125]])
            self.assertEqual(r["input"]["event"], "ok = 1")
        finally:
            STORE.remove(ds.id)


# ---------------------------------------------------------------- U5：同列保护（后端）
class SameColumnGuardTests(unittest.TestCase):
    def setUp(self):
        from spc_lab.studio.store import STORE
        self.STORE = STORE
        self.ds = STORE.add("同列测试", OrderedDict([("时间", np.array([1, 2, 3, 4.0])), ("测量", np.array([1.2, 1.3, np.nan, 1.5])),
                                                 ("g", np.array([1, 1, 2, 2.0]))]), "imported")

    def tearDown(self):
        self.STORE.remove(self.ds.id)

    def call(self, **req):
        from spc_lab.studio import analysis
        return analysis.hypothesis_test({"dataset": self.ds.id, **req})

    def test_two_group_tests_reject_same_column(self):
        from spc_lab.studio.api import InputError
        for kind in ("t_two", "var_two", "mann_whitney", "prop_two"):
            with self.assertRaises(InputError, msg=kind) as cm:
                self.call(test=kind, column="时间", column2="时间", event="1")
            self.assertIn("两组选了同一列", str(cm.exception))
            self.assertEqual(cm.exception.field, "col2")

    def test_paired_tests_reject_same_column(self):
        from spc_lab.studio.api import InputError
        for kind in ("t_paired", "wilcoxon"):
            with self.assertRaises(InputError, msg=kind) as cm:
                self.call(test=kind, column="测量", column2="测量")
            self.assertIn("配对差全为 0", str(cm.exception))

    def test_data_and_group_column_same(self):
        from spc_lab.studio.api import InputError
        for kind in ("t_two", "anova", "levene", "mann_whitney"):
            with self.assertRaises(InputError, msg=kind) as cm:
                self.call(test=kind, column="g", by="g")
            self.assertIn("数据列和分组列选了同一列", str(cm.exception))
            self.assertEqual(cm.exception.field, "by")

    def test_multi_columns_duplicate(self):
        from spc_lab.studio.api import InputError
        with self.assertRaises(InputError) as cm:
            self.call(test="anova", columns=["时间", "时间"])
        self.assertIn("重复", str(cm.exception))

    def test_different_columns_still_work(self):
        r = self.call(test="t_two", column="时间", column2="测量", equal_var=False)
        self.assertAlmostEqual(r["statistic"]["value"], 1.7908, places=3)


# ---------------------------------------------------------------- U9：报错不露内部字段名（后端）
class FieldLabelTests(unittest.TestCase):
    def test_reported_messages(self):
        from spc_lab.studio.api import InputError, _num
        cases = [({"sigma0": 0}, "sigma0", 1.0, 1e-300, None, "假设标准差 σ₀ 须大于 0"),
                 ({"bw_scale": 0}, "bw_scale", 1.0, 0.05, None, "核密度带宽倍数须不小于 0.05")]
        for d, key, default, lo, hi, want in cases:
            with self.assertRaises(InputError) as cm:
                _num(d, key, default, lo, hi)
            self.assertEqual(str(cm.exception), want)
            self.assertNotIn("None", str(cm.exception))

    def test_ml_messages(self):
        from spc_lab.charts import get_chart
        with self.assertRaises(ValueError) as cm:
            get_chart("kde", {"bw_scale": 0})
        self.assertEqual(str(cm.exception), "核密度带宽倍数须不小于 0.05")

    def test_every_num_key_has_a_label(self):
        """所有 _num(…, "key", …) 调用：要么写了 label=，要么 FIELD_LABELS 里有，要么本身就是界面上的数学符号。"""
        from spc_lab.studio.api import FIELD_LABELS
        root = STATIC.parent
        symbols = {"k", "h", "L", "p", "n", "d", "df", "m"}
        missing = []
        for f in sorted(root.glob("*.py")):
            src = f.read_text(encoding="utf-8")
            if "from .api import" not in src and f.name != "api.py":
                continue
            for m in re.finditer(r'_num\(\s*\w+(?:\.\w+)?(?:\[[^\]]*\])?,\s*"([A-Za-z0-9_]+)"([^\n]*)', src):
                key, rest = m.group(1), m.group(2)
                if "label=" in rest or key in FIELD_LABELS or key in symbols:
                    continue
                missing.append(f"{f.name}:{key}")
        self.assertEqual(missing, [])

    def test_helpers_use_field_names(self):
        root = STATIC.parent
        for f in ("health_api.py", "method_api.py", "cc_api.py", "analysis.py", "simfigs.py"):
            src = (root / f).read_text(encoding="utf-8")
            self.assertIsNone(re.search(r'InputError\(f"\{key\} ', src), f)


# ---------------------------------------------------------------- U10：知识库（后端）
class KnowledgeBackendTests(unittest.TestCase):
    def test_ewma_names_detected(self):
        from spc_lab.studio.knowledge.features import CHARTS, _hits
        for t in ("We propose an ewma chart", "EWMA图的平滑参数", "EWMAs are popular", "指数加权移动平均控制图",
                  "an exponentially weighted moving average", "Ewma-based"):
            self.assertIn("ewma", _hits(t, CHARTS), t)
        self.assertEqual(_hits("MEWMA only", CHARTS), ["mewma"])
        self.assertIn("cusum", _hits("a cusum statistic", CHARTS))
        self.assertNotIn("cusum", _hits("MCUSUM", CHARTS))

    def test_unrelated_question_gets_no_generic_summary(self):
        A = importlib.import_module("spc_lab.studio.knowledge.ask")
        for q in ("Ciao, come stai?", "hello", "今天天气怎么样"):
            r = A.local_answer(q)
            self.assertTrue(r.get("no_match"), q)
            self.assertIn("知识库里没有能回答这个问题的内容", r["text"])
            self.assertEqual(r["cited"], [])
        r = A.local_answer("多元自相关数据，我该和哪些方法比较、ARL₀ 怎么设？")
        self.assertFalse(r.get("no_match"))
        self.assertTrue(r["cited"])


# ---------------------------------------------------------------- 前端：假 DOM 里跑真实脚本
SCEN_RENDER_TEST = r"""
global.Node = Node;
(async () => {
const out = {};
loadLoose(["analysis.js"]);
const box = el("div", { id: "anOut" }); document.body.append(box);
const k = 25, groups = Array.from({ length: k }, (_, i) => String(i + 1));
const r = { name: "单因子方差分析", hypothesis: "各组均值相等", statistic: { name: "F", value: 1.472 }, p: 0.0952, df: [24, 100], conf: 0.95,
  n: groups.map(() => 5), means: groups.map((_, i) => 10 + i / 1000), sds: groups.map(() => 0.02), input: { groups }, notes: [] };
renderTest(r, box);
const tables = box.querySelectorAll("table");
out.first = tables[0].classList.contains("an-scalars");
out.scalars = tables[0].textContent;
out.detailRows = box.querySelector(".grp-detail") ? box.querySelector(".grp-detail").querySelectorAll("tr").length : 0;
out.detailHead = box.querySelector(".grp-detail").querySelector("tr").textContent;
out.longest = Math.max(...box.querySelectorAll("td").map(td => td.textContent.length));
out.text = box.textContent;
// 两组：样本量照常写在标量表里
const box2 = el("div"); renderTest({ name: "双样本 t", hypothesis: "", statistic: { name: "t", value: 1.79 }, p: 0.168, df: 3.11, n: [4, 3],
  means: [2.5, 1.333], input: { groups: ["时间", "测量"] }, notes: [] }, box2);
out.two = box2.querySelector(".an-scalars").textContent;
out.twoDetail = box2.querySelector(".grp-detail").querySelectorAll("tr").length;
// U5：同列保护（前端，发请求之前）
const guard = (test, req) => { try { sameColumnGuard(test, TEST_FORM[test], req); return ""; } catch (e) { return e.field + "|" + e.message; } };
out.g = {
  t2same: guard("t_two", { column: "时间", column2: "时间" }), t2ok: guard("t_two", { column: "时间", column2: "测量" }),
  t2empty: guard("t_two", { column: "时间" }),
  paired: guard("t_paired", { column: "测量", column2: "测量" }), wil: guard("wilcoxon", { column: "测量", column2: "测量" }),
  wilOne: guard("wilcoxon", { column: "测量" }), byself: guard("anova", { column: "diameter", by: "diameter" }),
  byEmpty: guard("levene", { column: "diameter", by: "" }), multiDup: guard("anova", { columns: ["a", "a"] }),
  prop2: guard("prop_two", { column: "x", column2: "x" }), summary: guard("prop_two", { summary: { k1: 1 } }),
};
console.log(JSON.stringify(out));
})().catch(e => { console.error(e.stack); process.exit(1); });
"""

SCEN_ROLES = r"""
global.Node = Node;
(async () => {
const out = {};
const mk = (id, multiple) => { const s = el("select", multiple ? { id, multiple: "" } : { id }); document.body.append(s); return s; };
const shaft = { id: "d1", columns: ["diameter", "subgroup"], numeric: ["diameter", "subgroup"], roles: { diameter: "measure", subgroup: "group" } };
const wafer = { id: "d2", columns: ["wafer_id", "defects"], numeric: ["wafer_id", "defects"], roles: { wafer_id: "id", defects: "count" } };
const synth = { id: "d3", columns: ["时间", "测量"], numeric: ["时间", "测量"], roles: { "时间": "time", "测量": "measure" } };
const by = mk("by"), col = mk("col"), n = mk("n"), ev = mk("ev"), c2 = mk("c2");
columnSelect(by, shaft, { kind: "all", role: "group" }); out.shaftBy = by.value;
columnSelect(col, shaft, { role: "measure" }); out.shaftCol = col.value;
out.tagged = col.options.map(o => o.textContent);
columnSelect(col, wafer, { role: "measure" }); out.waferCol = col.value;
columnSelect(n, wafer, { role: "size" }); out.waferN = n.value; out.waferNFirst = n.options[0].textContent;
columnSelect(by, wafer, { kind: "all", role: "group" }); out.waferBy = by.value;
columnSelect(ev, shaft, { kind: "all", role: "event" }); out.shaftEvent = ev.value;
columnSelect(col, synth, { role: "measure" }); out.synthCol = col.value;
columnSelect(c2, synth, { allowNone: true, noneText: "（选择一列）" }); out.synthC2 = c2.value;
// 用户自己选的列：重新填充时保留，不按角色改掉
col.value = "时间"; col.dispatchEvent(new Event("change", { bubbles: true }));
columnSelect(col, synth, { role: "measure" }); out.userKept = col.value;
// 没有角色信息（旧数据）时按列名猜
const old = { id: "d4", columns: ["id", "x"], numeric: ["id", "x"] };
columnSelect(col, old, { role: "measure" }); out.oldCol = col.value;
console.log(JSON.stringify(out));
})().catch(e => { console.error(e.stack); process.exit(1); });
"""

SCEN_OBJECT_TEXT = r"""
global.Node = Node;
(async () => {
const out = {};
const a = el("summary", {}, el("h2", { style: "display:inline" }, "机器学习监控"));
out.summary = a.textContent; out.child = a.children[0].tagName;
const tr = el("tr", {}, el("th", {}, "插件"), el("th", {}, "版本"), "文字");
out.tr = tr.textContent; out.trKids = tr.children.length;
out.plain = el("p", {}, 0).textContent + "|" + el("p", {}, "x").textContent + "|" + el("p").textContent;
// 机器学习监控面板整个画出来，文字里不能有 “[object ”
global.getJSON = () => Promise.resolve({ methods: [{ key: "kernel_pca", family: "ml", title: "核 PCA", detects: "非线性", note: "说明", reference: "文献",
  params: [{ name: "stat", label: "统计量", kind: "choice", choices: ["t2", "spe", "max"], default: "max" },
           { name: "width", label: "高斯核宽度 s", kind: "float", default: 0, lo: 0, hi: 100 }] },
  { key: "nn_custom", family: "ml", title: "自定义神经网络", detects: "", note: "", reference: "",
  params: [{ name: "template", label: "网络模板", kind: "choice", choices: ["mlp_ae", "cnn_ae"], default: "mlp_ae" },
           { name: "arch", label: "网络结构（JSON）", kind: "text", default: "" }] }] });
global.datasetSelect = () => {};
loadLoose(["mlcc.js"]);
const host = el("div", { id: "mlccHost" }); document.body.append(host);
mlccBuild(host); await tick(); await tick();
out.mlccText = host.textContent.includes("[object ");
out.paramIds = [...$("mlccParams").children].map(w => w.input.getAttribute("id"));
out.labelFor = [...$("mlccParams").children].map(w => w.querySelector("label").getAttribute("for"));
// U8：结果标题写明实际统计量；自定义神经网络写明模板 / 结构
const o = el("div", { id: "mlccOutX" }); document.body.append(o);
global.figure = (t, n) => el("div", { class: "figure" }, t); global.linePlot = () => el("svg");
const base = { title: "核主成分分析图（KPCA T² / SPE）", columns: ["x1", "x2"], calibration: {}, phase1: 60, n: 100, n_train: 42, n_hold: 18, h: 3,
  target_arl0: 200, lam: 1, alarms: [], phase1_exceed: [], stat: [], note: "说明", reference: "文献", seed: 1 };
mlccRender({ ...base, settings: { params: [{ name: "stat", label: "统计量", kind: "choice", value: "spe" }, { name: "width", label: "高斯核宽度 s（0 = 自动）", kind: "float", value: 0 }] } }, o);
out.kpcaHead = o.querySelector("h3").textContent; out.kpcaSettings = o.querySelector(".mlcc-settings").textContent;
mlccRender({ ...base, title: "自定义神经网络控制图", settings: { params: [], nn: { source: "template", template: "cnn_ae", template_title: "一维卷积自编码器", task: "reconstruct", window: 8, layers: ["conv1d", "dense"], n_layers: 2 } } }, o);
out.nnHead = o.querySelector("h3").textContent; out.nnText = o.textContent;
mlccRender({ ...base, title: "自定义神经网络控制图", settings: { params: [], nn: { source: "json", template: "mlp_ae", template_title: "MLP", task: "predict", window: 4, layers: ["lstm", "dense"], n_layers: 2, arch_hash: "ab12cd" } } }, o);
out.nnJson = o.querySelector("h3").textContent + "｜" + o.textContent;
// 模板和 JSON 冲突时的提示
$("mlccMethod").value = "nn_custom"; $("mlccMethod").onchange();
const arch = [...$("mlccParams").children].find(w => w.pname === "arch");
const note = () => document.querySelector(".mlcc-nnnote");
out.noteHidden0 = note().classList.contains("hidden");
arch.input.value = '{"layers": []}'; arch.input.dispatchEvent(new Event("input", { bubbles: true }));
out.noteShown = !note().classList.contains("hidden") && note().textContent.includes("模板“mlp_ae”不起作用");
note().querySelector("button").click();
out.cleared = arch.input.value === "" && note().classList.contains("hidden");
console.log(JSON.stringify(out));
})().catch(e => { console.error(e.stack); process.exit(1); });
"""

SCEN_EXPORT_STALE = r"""
global.Node = Node;
(async () => {
const out = {};
const P = page("analysis", [["anConf", "置信水平", "0.95"]], "anRun", "anMsg", "anOut");
$("anRun").onclick = () => { busy($("anRun"), $("anMsg"), "…"); setTimeout(() => {
  const o = $("anOut"); o.innerHTML = ""; o.append(el("table"));
  const f = el("div", { class: "figure" }); const ex = el("button", { class: "btn-small fs-expbtn" }, "导出"); f.append(ex); o.append(f);
  o.append(el("button", {}, "下载 CSV"), el("button", {}, "复制 LaTeX"), el("button", { id: "other" }, "看下一个报警"));
  $("anRun").disabled = false; }, 5); };
$("anRun").click(); await settle();
const btns = () => $("anOut").querySelectorAll("button").map(b => [b.textContent, !!b.disabled]);
out.fresh = btns();
typeIn("anConf", 0.9);
out.stale = btns(); out.state = ResultState.state("anOut");
out.title = $("anOut").querySelectorAll("button")[1].getAttribute("title");
$("anRun").click(); await settle();
out.again = btns(); out.state2 = ResultState.state("anOut");
console.log(JSON.stringify(out));
})().catch(e => { console.error(e.stack); process.exit(1); });
"""

SCEN_KB = r"""
global.Node = Node;
// 假 DOM 补一个 select.remove(下标)（真浏览器里有）
Element.prototype.remove = function (i) { if (this.tagName === "SELECT" && typeof i === "number") { const o = this.options[i]; if (o) Node.prototype.remove.call(o); return; }
  return Node.prototype.remove.call(this); };
(async () => {
const out = {};
const kb = el("div", { id: "knowledgeBox" }); document.body.append(kb);
reply({ "/api/knowledge/ask": (b) => ({ local: { text: b.question.includes("ARL") ? "**ARL₀**\n- 370 [c1]" : "知识库里没有能回答这个问题的内容。" }, cards: [] }),
        "/api/knowledge/list": () => ({ cards: [{ id: "c1", title: "EWMA $\\lambda$ 选择", year: 2020, authors: "A", topics: [], charts: ["ewma"], chart_labels: ["EWMA"],
            data_type: "univariate", data_type_label: "单变量", source: "builtin", builtin: true },
          { id: "u1", title: "上传的卡片", year: 2021, authors: "B", topics: [], charts: [], chart_labels: [], data_type: "univariate", data_type_label: "单变量", source: "upload" }],
          facets: { charts: [], data_types: [], years: [], sources: ["builtin", "upload"] }, sections: [], total: 2, n_builtin: 1, n_user: 1, user_dir: "/x",
          builtin_dir_found: true, distilled: { built: "2026-12-21", stale: false } }),
        "/api/knowledge/get": () => ({ card: { id: "c1", title: "EWMA $\\lambda$ 选择", sections: { "方法": "平滑参数 $\\lambda \\le 0.2$，统计量 $Z_t$" }, builtin: true, features: {} }, markdown: "" }) });
loadLoose(["mathtext.js", "knowledge.js"]); await settle();
// 知识库问答：问题改了，旧回答标旧；“问 AI”不可点
$("kbQuestion").value = "ARL0 怎么设"; $("kbAskBtn").click(); await settle();
out.q1 = { state: ResultState.state("kbAskOut"), text: $("kbAskOut").textContent, ai: !!$("kbAskAiBtn").disabled };
typeIn("kbQuestion", "Ciao");
out.q2 = { state: ResultState.state("kbAskOut"), ai: !!$("kbAskAiBtn").disabled, dim: $("kbAskOut").classList.contains("rs-stale") };
$("kbAskBtn").click(); await settle();
out.q3 = { state: ResultState.state("kbAskOut"), text: $("kbAskOut").textContent };
out.boundary = !!document.querySelector(".kb-boundary");
// 卡片：公式排版 + 查看源码；按来源筛选后收起不在结果里的卡片
kbShowTab("cards"); await settle();
out.listInfo = $("kbListInfo").textContent;
await kbOpen("c1"); await settle();
const sec = $("kbViewer").querySelector(".kb-sec");
out.math = { rendered: !!sec.querySelector(".kb-math"), hasDollar: sec.textContent.includes("$"), src: $("kbViewer").querySelector(".kb-src").textContent };
const srcBtn = $("kbViewer").querySelectorAll("button").find(b => b.textContent === "查看源码");
out.srcBtn = !!srcBtn;
srcBtn.click(); out.srcShown = !$("kbViewer").querySelector(".kb-src").classList.contains("hidden");
$("kbFSource").value = "upload"; kbRenderList();
out.filtered = { viewer: $("kbViewer").textContent, current: KB.current };
console.log(JSON.stringify(out));
})().catch(e => { console.error(e.stack); process.exit(1); });
"""

SCEN_CAUSAL = r"""
global.Node = Node;
(async () => {
const out = {};
let parseFails = false;
const model = (text) => ({ text, nodes: [{ name: "x1" }, { name: "x2" }], edges: [{ from: "x1", to: "x2", coef: 0.5, lag: 0 }], layout: { x1: { x: 90, y: 70 }, x2: { x: 240, y: 70 } },
  kind: "static", linear: true, max_lag: 0, variables: ["x1", "x2"], order: ["x1", "x2"], equations: {} });
reply({ "/api/causal/templates": () => ({ templates: [], fault_types: [{ key: "mean_shift", name: "均值偏移" }] }),
  "/api/causal/parse": (b) => parseFails ? { status: 400, json: { error: "同期方程有环：x1 → x2 → x1" } } : model(b.text),
  "/api/causal/preview": (b) => parseFails ? { status: 400, json: { error: "同期方程有环：x1 → x2 → x1" } }
    : { n: 300, seed: 1, series: { x1: [0, 1, 0], x2: [1, 0, 1] }, corr: { names: ["x1", "x2"], matrix: [[1, 0.5], [0.5, 1]] }, labels: {}, model: model(b.text) } });
loadLoose(["causal.js"]);
const tab = el("section", { class: "tab", id: "tab-causal" }); const cb = el("div", { id: "causalBox" }); tab.append(cb); document.body.append(tab);
await causalInit(); await settle();
$("causalText").value = "x1 = e1\nx2 = 0.5*x1 + e2";
$("causalParse").click(); await settle(); await settle();
out.p1 = { state: ResultState.state("causalGraph"), order: $("causalOrder").textContent.includes("生成顺序") };
typeIn("causalText", "x1 = 0.3*x2 + e1\nx2 = 0.5*x1 + e2");
out.p2 = { state: ResultState.state("causalGraph"), orderDim: $("causalOrder").classList.contains("rs-stale"), prevDim: $("causalPreview").classList.contains("rs-stale") };
parseFails = true;
$("causalParse").click(); await settle(); await settle();
const bar = $("causalGraph").previousSibling;
out.p3 = { state: ResultState.state("causalGraph"), note: bar && bar.classList.contains("rsbar") ? bar.textContent : "", msg: $("causalMsg").textContent,
  orderDim: $("causalOrder").classList.contains("rs-stale") };
// 方程没解析成功前改种子：预览即使更新了，图仍是旧的
parseFails = false;
typeIn("causalSeed", 2); await new Promise(r => setTimeout(r, 450)); await settle();
out.p4 = ResultState.state("causalGraph");
$("causalParse").click(); await settle(); await settle();
out.p5 = ResultState.state("causalGraph");
console.log(JSON.stringify(out));
})().catch(e => { console.error(e.stack); process.exit(1); });
"""

SCEN_MLCC_STALE = r"""
global.Node = Node;
(async () => {
const out = {};
global.getJSON = () => Promise.resolve({ methods: [
  { key: "isolation_forest", family: "ml", title: "孤立森林", detects: "", note: "", reference: "", params: [{ name: "n_trees", label: "树的棵数", kind: "int", default: 100, lo: 10, hi: 1000 }] },
  { key: "knn", family: "ml", title: "kNN", detects: "", note: "", reference: "", params: [{ name: "k", label: "近邻数 k", kind: "int", default: 5, lo: 1, hi: 50 }] }] });
global.datasetSelect = (sel, cb) => { sel.append(el("option", { value: "d1" }, "三变量过程（300 行）")); cb({ id: "d1", columns: ["x1", "x2"], numeric: ["x1", "x2"] }); };
global.figure = (t, n) => el("div", { class: "figure" }, t); global.linePlot = () => el("svg");
loadLoose(["mlcc.js"]);
const host = el("div", { id: "mlccHost" }); document.body.append(host);
mlccBuild(host); await settle();
[...$("mlccCols").options].forEach(o => { o.selected = true; });
let fails = false;
reply({ "/api/ml/monitor": (b) => fails ? { status: 400, json: { error: "近邻数 k须不大于 50", field: "k" } }
  : { title: "孤立森林图", columns: b.columns, calibration: {}, phase1: 150, n: 300, n_train: 105, n_hold: 45, h: 0.6, target_arl0: 200, lam: 1,
      alarms: [], phase1_exceed: [], stat: [0.1, 0.2], note: "", reference: "", seed: 1, settings: { params: [] } } });
$("mlccRun").click(); await settle();
out.s1 = ResultState.state("mlccOut");
$("mlccMethod").value = "knn"; $("mlccMethod").dispatchEvent(new Event("change", { bubbles: true }));
out.s2 = ResultState.state("mlccOut");
fails = true; $("mlccRun").click(); await settle();
out.s3 = ResultState.state("mlccOut");
out.field = !!$("mlccPK").classList.contains("rs-badfield");
console.log(JSON.stringify(out));
})().catch(e => { console.error(e.stack); process.exit(1); });
"""

SCEN_FITPANE = r"""
global.Node = Node;
global.innerHeight = 800;
loadLoose(["ux.js"]);
const a = el("button"), p = el("div"); p.scrollHeight = 500;
a.getBoundingClientRect = () => ({ top: 700, bottom: 730 });
const r1 = uxFitPane(a, p);
const out = { r1, up: p.classList.contains("uxup"), mh: p.style.maxHeight };
a.getBoundingClientRect = () => ({ top: 100, bottom: 130 });
out.r2 = uxFitPane(a, p); out.up2 = p.classList.contains("uxup"); out.mh2 = p.style.maxHeight;
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(HAVE_NODE, "需要 node")
class FrontendTests(unittest.TestCase):
    def test_node_check_touched_files(self):
        import subprocess
        for name in ("analysis.js", "cc.js", "common.js", "resultstate.js", "mlcc.js", "causal.js", "knowledge.js", "ux.js",
                     "figstyle.js", "nnarch.js", "sim.js", "i18n.js"):
            r = subprocess.run(["node", "--check", str(STATIC / name)], capture_output=True, text=True, timeout=30)
            self.assertEqual(r.returncode, 0, name + r.stderr)

    def test_u2_many_groups_vertical_table_scalars_first(self):
        r = run_ui(SCEN_RENDER_TEST)
        self.assertTrue(r["first"], "统计量、p 值的表在最上面")
        for need in ("F", "1.4720", "p 值", "0.0952", "自由度", "24，100", "25 组，共 125"):
            self.assertIn(need, r["scalars"])
        self.assertEqual(r["detailRows"], 26, "25 组 + 表头，纵向表")
        self.assertEqual(r["detailHead"], "组n均值标准差")
        self.assertLess(r["longest"], 40, "没有把 25 个组的数拼成一长行")
        self.assertNotIn("[object ", r["text"])
        self.assertIn("4，3", r["two"])
        self.assertEqual(r["twoDetail"], 3)

    def test_u5_frontend_guard(self):
        g = run_ui(SCEN_RENDER_TEST)["g"]
        self.assertTrue(g["t2same"].startswith("col2|两组选了同一列"), g)
        self.assertEqual(g["t2ok"], "")
        self.assertTrue(g["t2empty"].startswith("col2|请选择第 2 列"))
        self.assertTrue(g["paired"].startswith("col2|两列相同，配对差全为 0"))
        self.assertTrue(g["wil"].startswith("col2|两列相同"))
        self.assertEqual(g["wilOne"], "", "Wilcoxon 只填一列时是单样本，不报错")
        self.assertTrue(g["byself"].startswith("by|数据列和分组列选了同一列"))
        self.assertTrue(g["byEmpty"].startswith("by|请选择分组列"))
        self.assertTrue(g["multiDup"].startswith("cols|"))
        self.assertTrue(g["prop2"].startswith("col2|两组选了同一列"))
        self.assertEqual(g["summary"], "")

    def test_u5_switching_test_clears_second_column(self):
        js = read("analysis.js")
        i = js.index('$("anTest").addEventListener("change"')
        self.assertIn('c2.value = ""; c2._userCol = undefined;', js[i:i + 400])

    def test_u4_roles_pick_right_columns(self):
        r = run_ui(SCEN_ROLES)
        self.assertEqual(r["shaftBy"], "subgroup")
        self.assertEqual(r["shaftCol"], "diameter")
        self.assertEqual(r["tagged"], ["diameter · 测量", "subgroup · 分组"])
        self.assertEqual(r["waferCol"], "defects", "不拿编号列 wafer_id 当测量值")
        self.assertEqual(r["waferN"], "", "没有像样本量的列：留空，不拿 wafer_id")
        self.assertEqual(r["waferNFirst"], "（请选择样本量列）")
        self.assertEqual(r["waferBy"], "", "没有分组列时留空")
        self.assertEqual(r["shaftEvent"], "", "连续测量列不会被当成事件列")
        self.assertEqual(r["synthCol"], "测量", "不拿时间列当测量值")
        self.assertEqual(r["synthC2"], "")
        self.assertEqual(r["userKept"], "时间", "用户自己选的列保留")
        self.assertEqual(r["oldCol"], "x")

    def test_u4_pages_use_roles(self):
        an, cc = read("analysis.js"), read("cc.js")
        for need in ('columnSelect($("anBy"), ds, { kind: "all", role: "group" })', 'columnSelect($("anSubCol"), ds, { kind: "all", role: "group" })',
                     'role: propCol ? "event" : "measure"'):
            self.assertIn(need, an)
        for need in ('columnSelect($("ccBy"), ds, { kind: "all", role: "group" })', 'columnSelect($("ccNCol"), ds, { role: "size" })',
                     'role: ccColRole(chart)', '"请选择样本量列（每个点的样本量或检验单位数）"', '"请选择子组列（或改成“每几行一个子组”）"'):
            self.assertIn(need, cc)

    def test_u6_no_object_text_and_u8_settings(self):
        r = run_ui(SCEN_OBJECT_TEXT)
        self.assertEqual(r["summary"], "机器学习监控")
        self.assertEqual(r["child"], "H2")
        self.assertEqual((r["tr"], r["trKids"]), ("插件版本文字", 2))
        self.assertEqual(r["plain"], "0|x|")
        self.assertFalse(r["mlccText"])
        self.assertEqual(r["paramIds"], ["mlccPStat", "mlccPWidth"])
        self.assertEqual(r["labelFor"], r["paramIds"])
        self.assertIn("统计量：SPE", r["kpcaHead"])
        self.assertIn("高斯核宽度 s = 0", r["kpcaSettings"])
        self.assertIn("模板：一维卷积自编码器", r["nnHead"])
        self.assertIn("conv1d → dense", r["nnText"])
        self.assertIn("结构：自己写的 JSON（2 层）", r["nnJson"])
        self.assertIn("来自结构 JSON，指纹 ab12cd", r["nnJson"])
        self.assertTrue(r["noteHidden0"] and r["noteShown"] and r["cleared"], r)

    def test_u6_known_sites_fixed(self):
        self.assertIn("function el(tag, attrs = {}, text, ...more)", read("common.js"))

    def test_u7_export_buttons_disabled_while_stale(self):
        r = run_ui(SCEN_EXPORT_STALE)
        self.assertTrue(all(not d for _, d in r["fresh"]), r)
        self.assertEqual(r["state"], "stale")
        st = dict(r["stale"])
        self.assertTrue(st["导出"] and st["下载 CSV"] and st["复制 LaTeX"], r)
        self.assertFalse(st["看下一个报警"], "不是导出的按钮照常可点")
        self.assertIn("先重算，再导出", r["title"])
        self.assertEqual(r["state2"], "fresh")
        self.assertTrue(all(not d for _, d in r["again"]), r)

    def test_u7_causal_cycle_marks_stale(self):
        r = run_ui(SCEN_CAUSAL)
        self.assertEqual(r["p1"]["state"], "fresh")
        self.assertTrue(r["p1"]["order"])
        self.assertEqual(r["p2"], {"state": "stale", "orderDim": True, "prevDim": True})
        self.assertEqual(r["p3"]["state"], "failed")
        self.assertIn("上一次输入的结果", r["p3"]["note"])
        self.assertIn("有环", r["p3"]["msg"])
        self.assertTrue(r["p3"]["orderDim"])
        self.assertNotEqual(r["p4"], "fresh", "方程改了还没解析成功：改种子刷新预览后图仍算旧")
        self.assertEqual(r["p5"], "fresh")

    def test_u7_u10_knowledge(self):
        r = run_ui(SCEN_KB)
        self.assertEqual(r["q1"]["state"], "fresh")
        self.assertFalse(r["q1"]["ai"])
        self.assertEqual(r["q2"], {"state": "stale", "ai": True, "dim": True})
        self.assertEqual(r["q3"]["state"], "fresh")
        self.assertIn("没有能回答", r["q3"]["text"])
        self.assertTrue(r["boundary"])
        self.assertNotIn("还没有提炼规则", r["listInfo"])
        self.assertTrue(r["math"]["rendered"], r)
        self.assertFalse(r["math"]["hasDollar"], "公式排好了，不再显示 $ 和反斜杠")
        self.assertIn("$\\lambda \\le 0.2$", r["math"]["src"], "源码原样保留")
        self.assertTrue(r["srcBtn"] and r["srcShown"])
        self.assertIn("不在当前筛选结果里", r["filtered"]["viewer"])
        self.assertIsNone(r["filtered"]["current"])

    def test_u7_ml_method_switch_and_failure(self):
        r = run_ui(SCEN_MLCC_STALE)
        self.assertEqual((r["s1"], r["s2"], r["s3"]), ("fresh", "stale", "failed"), r)
        self.assertTrue(r["field"], "机器学习参数的报错贴到对应输入框旁")

    def test_u3_fit_pane(self):
        r = run_ui(SCEN_FITPANE)
        self.assertEqual((r["r1"], r["up"]), ("up", True))
        self.assertEqual(r["mh"], "686px")
        self.assertEqual((r["r2"], r["up2"]), ("down", False))
        self.assertEqual(r["mh2"], "656px")

    def test_i18n_has_new_strings(self):
        d = read("i18n.js")
        for s in ("各组明细", "（请选择分组列）", "（请选择样本量列）", "清空 JSON，改用模板", "两列相同，配对差全为 0，无法检验。请选择另一列作为第 2 列。"):
            self.assertIn(f'"{s}"', d)
        self.assertIn('"查看源码": "View source"', read("knowledge.js"))


if __name__ == "__main__":
    unittest.main()
