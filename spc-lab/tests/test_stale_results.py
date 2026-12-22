"""结果区的旧结果标记、报错写法和“填 0 被悄悄换成默认值”（用户 2026-12-21 实测的回归用例）。

UI 行为在 node 里用 test_panels.FAKE_DOM 跑真实的页面脚本（common.js、resultstate.js、report.js、analysislog.js 和各页的 js），
只把画图函数和后端接口换成桩；后端的报错写法和范围检查直接调用 Python 接口。"""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

import numpy as np

from test_panels import FAKE_DOM, STATIC

HAVE_NODE = bool(shutil.which("node"))

PRELUDE = r"""
Object.defineProperty(Element.prototype, "value", { configurable: true,
  get() { if (this.tagName === "SELECT") { const os = this.querySelectorAll("option"); if (this._value !== undefined && os.some(o => o.value === this._value)) return this._value;
      const s = os.find(o => o.selected) || os[0]; return s ? s.value : (this._value ?? ""); }
    if (this.tagName === "OPTION") return this._value ?? (this.getAttribute("value") ?? this.textContent);
    return this._value ?? ""; },
  set(v) { this._value = String(v); if (this.tagName === "SELECT") this.querySelectorAll("option").forEach(o => { o.selected = o.value === this._value; }); } });
Object.defineProperty(Node.prototype, "lastChild", { get() { return this.childNodes[this.childNodes.length - 1] || null; } }); Object.defineProperty(Node.prototype, "lastElementChild", { get() { const c = this.children; return c[c.length - 1] || null; } }); Object.defineProperty(Node.prototype, "nextSibling", { get() { const p = this.parentNode; if (!p) return null; const i = p.childNodes.indexOf(this); return p.childNodes[i + 1] || null; } });
{ const _ce = document.createElement.bind(document), _cns = document.createElementNS.bind(document); const fix = e => { e.style.setProperty = function (k, v) { this[k] = v; }; e.style.removeProperty = function (k) { delete this[k]; }; return e; }; document.createElement = t => fix(_ce(t)); document.createElementNS = (n, t) => fix(_cns(n, t)); }
global.LANG = "zh"; global.tr = s => s; global.I18N_DICT = {}; global.alert = () => {};
const realGet = document.getElementById.bind(document);
const loadLoose = (files) => { document.getElementById = (id) => realGet(id) || new Element("div");
  try { for (const f of files) vm.runInThisContext(fs.readFileSync(dir + "/" + f, "utf8"), { filename: f }); } finally { document.getElementById = realGet; } };
const load = (files) => { for (const f of files) vm.runInThisContext(fs.readFileSync(dir + "/" + f, "utf8"), { filename: f }); };
loadLoose(["resultstate.js", "report.js", "analysislog.js"]);
// 页面骨架：grid2 > [左：设置面板，右：结果面板]
function page(name, fields, btnId, msgId, outId) {
  const sec = el("section", { class: "tab", id: "tab-" + name }); document.body.append(sec);
  const g = el("div", { class: "grid2" }); sec.append(g);
  const left = el("div"), lp = el("div", { class: "panel" }); left.append(lp);
  fields.forEach(([id, label, value, tag]) => { const d = el("div"); const inp = el(tag || "input", { id }); inp.value = value === undefined ? "" : String(value);
    d.append(el("label", { for: id }, label), inp); lp.append(d); });
  const btn = el("button", { id: btnId }, "计算"); const msg = el("div", { id: msgId, class: "msg" });
  lp.append(btn, msg);
  const right = el("div"), rp = el("div", { class: "panel" }), out = el("div", { id: outId }); out.append(el("p", { class: "small" }, "点按钮出结果")); rp.append(out); right.append(rp);
  g.append(left, right);
  return { sec, btn, msg, out };
}
const typeIn = (id, v) => { const e = $(id); e.value = String(v); e.dispatchEvent(new Event("input", { bubbles: true })); e.dispatchEvent(new Event("change", { bubbles: true })); };
const settle = async () => { for (let i = 0; i < 6; i++) await tick(); };
const bar = (outId) => { const o = $(outId); const b = o.previousSibling; return b && b.classList.contains("rsbar") ? b : null; };
const noteText = (outId) => { const b = bar(outId); if (!b) return ""; const n = b.querySelector(".rsnote"); return n.classList.contains("hidden") ? "" : n.textContent; };
const addBtns = (outId) => $(outId).querySelectorAll(".repbar button").filter(b => !b.classList.contains("linkish"));
const reply = (handlers) => { global.fetch = (url, opt) => { const body = opt && opt.body ? JSON.parse(opt.body) : {}; const h = handlers[url];
  const r = h ? h(body) : { status: 500, json: { error: "离线测试" } };
  const st = r.status || 200; return Promise.resolve({ ok: st < 400, status: st, json: () => Promise.resolve(r.json || r) }); }; };

"""


def run_ui(scenario):
    src = "process.argv.splice(1, 1);\n" + FAKE_DOM + PRELUDE + scenario
    out = subprocess.run(["node", "-", str(STATIC)], input=src, capture_output=True, text=True, timeout=90)
    if out.returncode:
        raise AssertionError(out.stderr or out.stdout)
    return json.loads(out.stdout.strip().splitlines()[-1])


SCEN_GAUGE_RR = r"""
(async () => {
const out = {};
const P = page("msa", [["msaKind", "分析类型", "gauge"], ["msaGy", "测量值列", "measurement"], ["msaGpart", "零件列", "part"], ["msaGop", "操作员列", "operator"],
  ["msaGk", "研究变异的倍数", "6"], ["msaGint", "交互作用阈值", "0.25"], ["msaGtol", "公差（规格上限 − 下限，可不填）", "0.3"], ["msaGsd", "过程标准差", ""]], "msaRun", "msaMsg", "msaOut");
load(["msa.js"]);
const ds = el("select", { id: "msaDs" }); ds.value = "d1"; P.sec.querySelector(".panel").prepend(ds);
renderGauge = (r, o) => { o.innerHTML = ""; o.append(el("div", { class: "insight" }, `R&R 占公差 ${r.pct}%`), el("table")); };
["renderGageNested", "renderAttribute", "renderLinearity", "renderType1"].forEach(n => { global[n] = () => {}; });
$("msaRun").onclick = msaRun;
const reqs = [];
reply({ "/api/stats/gage": (b) => { reqs.push(b); return b.tolerance > 0 ? { pct: 14.6 } : { status: 400, json: { error: "公差须为正数（规格上限 − 下限）" } }; } });
$("msaRun").click(); await settle();
attachRepBar("msaOut");
out.first = { m: $("msaMsg").textContent, text: $("msaOut").textContent, state: ResultState.state("msaOut"), note: noteText("msaOut"), add: addBtns("msaOut").map(b => !!b.disabled) };
out.addOk = addToReport("msaOut") !== false && REPORT.items.length === 1;
typeIn("msaGtol", 0);
out.staleNow = { state: ResultState.state("msaOut"), note: noteText("msaOut"), dim: $("msaOut").classList.contains("rs-stale"), add: addBtns("msaOut").map(b => !!b.disabled) };
$("msaRun").click(); await settle();
out.afterFail = { state: ResultState.state("msaOut"), note: noteText("msaOut"), dim: $("msaOut").classList.contains("rs-stale"), msg: $("msaMsg").textContent,
  err: $("msaMsg").className, still: $("msaOut").textContent.includes("14.6"), add: addBtns("msaOut").map(b => !!b.disabled),
  field: $("msaGtol").classList.contains("rs-badfield"), fieldMsg: ($("msaGtol").parentNode.querySelector(".rs-fielderr") || { textContent: "" }).textContent,
  sentTol: reqs[reqs.length - 1].tolerance };
out.addRefused = addToReport("msaOut") === false && REPORT.items.length === 1;
out.logRefused = addAnalysisLog("msaOut") === null;
typeIn("msaGtol", 0.3);
out.cleared = { msg: $("msaMsg").textContent, err: $("msaMsg").className, field: $("msaGtol").classList.contains("rs-badfield"), fieldMsg: !!$("msaGtol").parentNode.querySelector(".rs-fielderr"), state: ResultState.state("msaOut") };
$("msaRun").click(); await settle();
out.again = { state: ResultState.state("msaOut"), note: noteText("msaOut"), dim: $("msaOut").classList.contains("rs-stale"), add: addBtns("msaOut").map(b => !!b.disabled) };
console.log(JSON.stringify(out));
})().catch(e => { console.error(e.stack); process.exit(1); });
"""

SCEN_FORECAST = r"""
(async () => {
const out = {};
// ---------- 预测
global.isEn = () => false; global.L_ = (v) => v.zh;
const F = page("forecast", [["fcModel", "模型", "holt_winters"], ["fcCol", "数据列", "output"], ["fcH", "向后预测几期", "12"],
  ["fcLevel", "预测区间置信水平", "0.95"], ["fcRules", "判异规则", "we"], ["fcLast", "只用最后几个点", ""], ["fcPeriod", "季节周期", "12"],
  ["fcHwTrend", "趋势", "1"], ["fcSeasonal", "季节", "additive"], ["fc_alpha", "α", ""], ["fc_beta", "β", ""], ["fc_gamma", "γ", ""]], "fcRun", "fcMsg", "fcOut");
load(["forecast.js"]);
const fds = el("select", { id: "fcDs" }); fds.append(el("option", { value: "d1" }, "月度产量（144 行）")); fds.value = "d1"; F.sec.querySelector(".panel").prepend(fds);
fcPlot = () => svgEl("svg");
$("fcRun").onclick = fcRun;
const sent = [];
reply({ "/api/stats/forecast": (b) => { sent.push(b);
  if (!(b.level >= 0.5 && b.level <= 0.999)) return { status: 400, json: { error: "预测区间置信水平须在 0.5–0.999 之间", field: "level" } };
  const h = b.h, mean = Array.from({ length: h }, (_, i) => 100 + i);
  return { name: { zh: "Holt-Winters", en: "Holt-Winters" }, n: 144, input: { column: "output", h, level: b.level },
    forecast: h ? { mean, lo: mean.map(v => v - 5), hi: mean.map(v => v + 5), index: mean.map((_, i) => 145 + i), level: b.level } : { mean: [], index: [] } }; } });
$("fcRun").click(); await settle();
out.fc1 = { m: $("fcMsg").textContent, state: ResultState.state("fcOut"), has95: $("fcOut").textContent.includes("95% 预测区间"), ctx: ResultState.context("fcOut") };
typeIn("fcLevel", 1);
out.fcStaleNow = ResultState.state("fcOut");
$("fcRun").click(); await settle();
out.fc2 = { state: ResultState.state("fcOut"), note: noteText("fcOut"), still95: $("fcOut").textContent.includes("95% 预测区间"), msg: $("fcMsg").textContent,
  dim: $("fcOut").classList.contains("rs-stale"), field: $("fcLevel").classList.contains("rs-badfield"), sentLevel: sent[sent.length - 1].level };
typeIn("fcLevel", 0.95); out.fcMsgCleared = $("fcMsg").textContent === "" && !$("fcLevel").classList.contains("rs-badfield");
typeIn("fcH", 0); $("fcRun").click(); await settle();
out.fc3 = { state: ResultState.state("fcOut"), h0: !!$("fcOut").querySelector(".fc-h0"), h0text: ($("fcOut").querySelector(".fc-h0") || { textContent: "" }).textContent, sentH: sent[sent.length - 1].h };
typeIn("fcH", ""); out.emptyH = fcRequest().h;
console.log(JSON.stringify(out));
})().catch(e => { console.error(e.stack); process.exit(1); });
"""

SCEN_CAPABILITY = r"""
(async () => {
const out = {};
const A = page("analysis", [["anLsl", "规格下限", "-3"], ["anUsl", "规格上限", "3"]], "anRun", "anMsg", "anOut");
const lp = A.sec.querySelector(".panel");
const mkSel = (id, label, opts, v) => { const s = el("select", { id }); opts.forEach(([val, t]) => s.append(el("option", { value: val }, t))); s.value = v; const d = el("div"); d.append(el("label", { for: id }, label), s); lp.prepend(d); return s; };
mkSel("anKind", "分析方法", [["normality", "正态性检验"], ["capability", "过程能力分析"]], "capability");
const colBox = el("div", { id: "anColBox" }); lp.prepend(colBox);
const col = el("select", { id: "anCol" }); col.append(el("option", { value: "x" }, "x")); col.value = "x"; colBox.append(el("label", { for: "anCol" }, "数据列"), col);
$("anLsl").parentNode.setAttribute("id", "anSpecRow");
loadLoose(["analysis.js"]);
const ds = $("anDs") || el("select", { id: "anDs" }); ds.innerHTML = ""; ds.append(el("option", { value: "dB" }, "B（200 行）")); ds.value = "dB"; if (!ds.parentNode) lp.prepend(ds);
analysisRequest = () => ["/api/stats/capability", { dataset: "dB", column: "x", lsl: numIn("anLsl", null), usl: numIn("anUsl", null) }];
["renderNonnormal", "renderSixpack", "renderRational", "renderTolerance"].forEach(n => { global[n] = () => {}; });
renderCapability = (r, o) => o.append(el("h2", {}, "过程能力：x"), el("table"), el("p", { class: "small" }, "Cpk = " + r.cpk));
reply({ "/api/stats/capability": (b) => b.lsl < b.usl ? { cpk: 1.19, interpretation: null } : { status: 400, json: { error: "规格下限须小于规格上限" } } });
$("anRun").click(); await settle();
attachRepBar("anOut");
out.a1 = { m: $("anMsg").textContent, state: ResultState.state("anOut"), cpk: $("anOut").textContent.includes("Cpk = 1.19"), ctx: ResultState.context("anOut"), add: addBtns("anOut").map(b => !!b.disabled) };
typeIn("anUsl", -4);
out.a2 = { state: ResultState.state("anOut"), add: addBtns("anOut").map(b => !!b.disabled) };
$("anRun").click(); await settle();
out.a3 = { state: ResultState.state("anOut"), note: noteText("anOut"), cpk: $("anOut").textContent.includes("Cpk = 1.19"), msg: $("anMsg").textContent, add: addBtns("anOut").map(b => !!b.disabled),
  report: addToReport("anOut"), items: REPORT.items.length, field: $("anUsl").classList.contains("rs-badfield") };
typeIn("anUsl", 3); $("anRun").click(); await settle();
out.a4 = { state: ResultState.state("anOut"), report: addToReport("anOut") !== false, items: REPORT.items.length, firstBlock: REPORT.items.length ? REPORT.items[0].blocks[0] : null };
console.log(JSON.stringify(out));
})().catch(e => { console.error(e.stack); process.exit(1); });
"""

SCEN_NN = r"""
(async () => {
const out = {};
const sec = el("section", { class: "tab", id: "tab-nn" }); const box = el("div", { id: "nnBox" }); sec.append(box); document.body.append(sec);
reply({ "/api/nn/validate": () => ({ ok: true, arch: {}, layers: [], errors: [], warnings: [], tips: [], layout: { width: 10, height: 10, blocks: [] } }) });
load(["nnarch_draw.js", "canvaskit.js", "nnarch.js"]);
vm.runInThisContext("nnValidateSoon = function () {}; nnValidate = async function () {};");
try { nnBuildPage(); } catch (e) { out.buildErr = String(e.stack).slice(0, 300); }
vm.runInThisContext("NN.info = { ok: true, est_seconds: 1 }; NN.arch = nnFallbackArch();");
nnRenderResult = () => { const b = $("nnResult"); b.innerHTML = ""; b.append(el("table"), el("p", {}, "训练窗口 " + NN.result.train.n_train)); };
const sent = [];
reply({ "/api/nn/train": (b) => { sent.push(b.train.n_train);
  return b.train.n_train >= 50 && b.train.n_train <= 5000 ? { train: { n_train: b.train.n_train - 7 } } : { status: 400, json: { error: "训练样本 N 须在 50–5000 之间", field: "n_train" } }; } });
if (!$("nnTrainBtn")) { console.log(JSON.stringify(out)); return; }
$("nnTrainBtn").disabled = false;
$("nnTrainBtn").click(); await settle();
out.n1 = { state: ResultState.state("nnResult"), text: $("nnResult").textContent, m: $("nnTrainMsg").textContent };
typeIn("nnNTrain", 7);
out.n2 = ResultState.state("nnResult");
$("nnTrainBtn").click(); await settle();
const fe = $("nnNTrain").closest("label") ? $("nnNTrain").closest("label").parentNode.querySelector(".rs-fielderr") : $("nnNTrain").parentNode.querySelector(".rs-fielderr");
out.n3 = { state: ResultState.state("nnResult"), note: noteText("nnResult"), still: $("nnResult").textContent.includes("593"), msg: $("nnTrainMsg").textContent,
  field: $("nnNTrain").classList.contains("rs-badfield"), fieldMsg: fe ? fe.textContent : "", sent: sent.slice() };
typeIn("nnNTrain", 600);
out.n4 = { msg: $("nnTrainMsg").textContent, cls: $("nnTrainMsg").className, field: $("nnNTrain").classList.contains("rs-badfield"), state: ResultState.state("nnResult") };
$("nnTrainBtn").click(); await settle();
out.n5 = { state: ResultState.state("nnResult"), note: noteText("nnResult") };
console.log(JSON.stringify(out));
})().catch(e => { console.error(e.stack); process.exit(1); });
"""

SCEN_EXPLAIN_EPOCHS = r"""
(async () => {
const out = {};
const sec = el("section", { class: "tab", id: "tab-explain" }); const box = el("div", { id: "explainBox" }); sec.append(box); document.body.append(sec);
reply({});
load(["explainability.js"]);
try { explainInit(); } catch (e) { out.initErr = String(e.stack).slice(0, 400); }
const sent = [];
const model = (b) => { sent.push(b.params.epochs);
  if (!(b.params.epochs >= 50)) return { status: 400, json: { error: "训练轮数须不小于 50" } };
  return { model: b.model, title: "变量注意力预测器", n_train: 2000, h_note: "按目标 ARL₀ 校准", epochs: b.params.epochs, epochs_run: b.params.epochs,
    weights: { kind: "group_norms", input_norm: [1, 0.5], pruned: [] }, names: ["x1", "x2"], stat: [1, 2, 3], h: 2.5, t: [1, 2, 3], alarms: [3],
    contrib: [[0.5, 0.5], [1, 1], [2, 1]], at_alarm: [], data: { source: "sim", tau: 2 }, notes: [] }; };
reply({ "/api/interpret/model": model });
$("xplModel").value = "attn_pred";
$("xplEpochs").value = "800";
$("xplModelBtn").click(); await settle();
out.e1 = { state: ResultState.state("xplModelOut"), m: $("xplModelMsg").textContent, ep: ($("xplModelOut").querySelector(".xpl-epochs") || { textContent: "" }).textContent };
typeIn("xplEpochs", 0);
out.e2 = ResultState.state("xplModelOut");
$("xplModelBtn").click(); await settle();
out.e3 = { state: ResultState.state("xplModelOut"), msg: $("xplModelMsg").textContent, sent: sent.slice(), field: $("xplEpochs").classList.contains("rs-badfield") };
typeIn("xplEpochs", 300); $("xplModelBtn").click(); await settle();
out.e4 = { state: ResultState.state("xplModelOut"), ep: ($("xplModelOut").querySelector(".xpl-epochs") || { textContent: "" }).textContent, sent: sent.slice() };
console.log(JSON.stringify(out));
})().catch(e => { console.error(e.stack); process.exit(1); });
"""

SCEN_ALARM = r"""
(async () => {
const out = {};
// ---------- 可解释报警
const A = page("alarm", [["alRef", "参考数据行数（前多少行是受控数据）", "300"], ["alMethod", "用哪种控制图找报警", "auto"], ["alAfter", "从第几行起找报警（可不填）", ""],
  ["alAlarm", "或直接指定报警所在的行", ""], ["alWindow", "往前看多少个点（分析窗口）", "200"], ["alArl0", "各方法共同的在控 ARL0", "370"], ["alLabel", "历史故障记录列", ""]], "alRun", "alMsg", "alOut");
const cols = el("select", { id: "alCols", multiple: "" }); ["temperature", "pressure"].forEach(c => { const o = el("option", { value: c }, c); o.selected = true; cols.append(o); });
A.sec.querySelector(".panel").prepend(cols);
load(["alarm.js"]);
const ds = el("select", { id: "alDs" }); ds.append(el("option", { value: "d1" }, "带历史故障记录的过程（1500 行）")); A.sec.querySelector(".panel").prepend(ds);
renderAlarm = (r, o) => { o.innerHTML = ""; o.append(el("div", { class: "insight" }, `第 ${r.alarm} 行报警`), el("table")); };
$("alRun").onclick = alRun;
const sent = [];
reply({ "/api/stats/alarm": (b) => { sent.push(b);
  if (b.alarm !== undefined && !(b.alarm >= 301 && b.alarm <= 1500)) return { status: 400, json: { error: "报警所在的行须在 301–1500 之间（前 300 行是参考数据，数据共 1500 行）", field: "alarm" } };
  return { alarm: b.alarm || 1391 }; } });
$("alRun").click(); await settle();
out.r1 = { state: ResultState.state("alOut"), text: $("alOut").textContent };
typeIn("alAlarm", 1501);
out.r2 = { state: ResultState.state("alOut"), dim: $("alOut").classList.contains("rs-stale") };
$("alRun").click(); await settle();
out.r3 = { state: ResultState.state("alOut"), note: noteText("alOut"), dim: $("alOut").classList.contains("rs-stale"), msg: $("alMsg").textContent,
  field: $("alAlarm").classList.contains("rs-badfield"), still: $("alOut").textContent.includes("1391"), canCollect: ResultState.canCollect("alOut") };
// 等一会儿：按钮恢复可点以后，旧结果也不能“恢复正常亮度”
await settle();
out.r4 = { state: ResultState.state("alOut"), dim: $("alOut").classList.contains("rs-stale") };
typeIn("alAlarm", ""); typeIn("alArl0", 0); out.arl0Zero = alRequest().arl0;
typeIn("alArl0", ""); out.arl0Empty = alRequest().arl0;
console.log(JSON.stringify(out));
})().catch(e => { console.error(e.stack); process.exit(1); });
"""

SCEN_DATAGEN = r"""
(async () => {
const out = {};
// ---------- 数据中心 → 生成模拟数据
const sec = el("section", { class: "tab", id: "tab-data" }); document.body.append(sec);
const det = el("details", { class: "panel dp-sec", id: "dpSim" }); sec.append(det);
[["simLen", "行数", "200"], ["simMean", "均值", "0"], ["simSd", "标准差", "1"], ["simSeed", "随机种子", "1"], ["simName", "名称（可不填）", ""]].forEach(([id, l, v]) => {
  const d = el("div"); const i = el("input", { id }); i.value = v; d.append(el("label", { for: id }, l), i); det.append(d); });
det.append(el("button", { id: "simDs" }, "生成数据集"), el("div", { id: "simDsMsg", class: "msg" }));
{ const dl = el("input", { id: "delta" }); dl.value = "1"; sec.append(dl); }
global.base = () => ({ process: {}, charts: [] }); global.faultBase = () => ({ type: "none" });
loadLoose(["data.js"]);
const sent = [];
reply({ "/api/data/simulate": (b) => { sent.push(b.sd);
  return b.sd > 0 ? { dataset: { id: "d9", name: "模拟" }, datasets: [] } : { status: 400, json: { error: "标准差须大于 0（标准差为 0 时数据全相同，没法做控制图和能力分析）", field: "sd" } }; } });
typeIn("simSd", 0);
$("simDs").click(); await settle();
const fe = $("simSd").parentNode.querySelector(".rs-fielderr");
out.d1 = { msg: $("simDsMsg").textContent, err: $("simDsMsg").className, field: $("simSd").classList.contains("rs-badfield"), fieldMsg: fe ? fe.textContent : "", sent: sent.slice() };
typeIn("simSd", 1);
out.d2 = { msg: $("simDsMsg").textContent, err: $("simDsMsg").className, field: $("simSd").classList.contains("rs-badfield"), fieldErr: !!$("simSd").parentNode.querySelector(".rs-fielderr") };
console.log(JSON.stringify(out));
})().catch(e => { console.error(e.stack); process.exit(1); });
"""

SCEN_CASES = r"""
(async () => {
const out = {};
const sec = el("section", { class: "tab", id: "tab-cases" }); document.body.append(sec);
const sum = el("div", { id: "caseSummary" }), chart = el("div", { id: "caseChartOut", class: "hidden" }); sec.append(sum, chart);
load(["cases.js"]);
global.renderCc = (res, box) => { box.append(el("table"), el("p", {}, "CL = " + res.cl)); };
vm.runInThisContext('CS.ds = { id: "d1", name: "晶圆缺陷数", numeric: ["defects"], columns: ["defects"] };');
const plan = (p1) => ({ dataset_name: "晶圆缺陷数", column: "defects", chart: "c", by: null, size: null, phase1: p1, units: 25, subgrouped: false, reasons: [], preset: "" });
const sent = [];
reply({ "/api/case/run": (b) => { sent.push(b.phase1);
  if (b.phase1 !== undefined && !(b.phase1 >= 2 && b.phase1 <= 25)) return { status: 400, json: { error: "第一阶段点数须在 2–25 之间（本数据共 25 个点；填 25 表示没有第二阶段）", field: "phase1" } };
  const p1 = b.phase1 || 15;
  return { plan: plan(p1), request: {}, result: { chart_name: { zh: "C 图", en: "c chart" }, cl: p1 === 15 ? 15.7333 : 15.9, interpretation: null }, next: [], arl0: null }; } });
await csRun({}); await settle();
out.c1 = { state: ResultState.state("caseChartOut"), cl: $("caseChartOut").textContent, label: ($("csPhase1") && $("csPhase1").parentNode.querySelector("label") || { textContent: "" }).textContent, max: $("csPhase1") && $("csPhase1").getAttribute("max") };
typeIn("csPhase1", 100);
out.c2 = { state: ResultState.state("caseChartOut"), dim: $("caseChartOut").classList.contains("rs-stale") };
$("csRerun").click(); await settle();
out.c3 = { state: ResultState.state("caseChartOut"), note: noteText("caseChartOut"), msg: $("csRunMsg").textContent, field: $("csPhase1").classList.contains("rs-badfield"),
  still: $("caseChartOut").textContent.includes("15.7333"), phase1Field: $("csPhase1").value, steps: (document.querySelector(".cs-steps") || { textContent: "" }).textContent.includes("前 15") };
typeIn("csPhase1", 0); $("csRerun").click(); await settle();
out.c4 = { state: ResultState.state("caseChartOut"), msg: $("csRunMsg").textContent };
typeIn("csPhase1", ""); $("csRerun").click(); await settle();
out.c5 = { state: ResultState.state("caseChartOut"), sent: sent.slice() };
console.log(JSON.stringify(out));
})().catch(e => { console.error(e.stack); process.exit(1); });
"""

FAILED_NOTE = "这次输入有误"


@unittest.skipUnless(HAVE_NODE, "需要 node")
class StaleResultUiTests(unittest.TestCase):
    """回归用例 D1–D8 里的界面部分。"""

    def test_d1_gauge_rr_tolerance_zero_keeps_old_result_marked_and_not_addable(self):
        r = run_ui(SCEN_GAUGE_RR)
        self.assertEqual(r["first"]["state"], "fresh")
        self.assertIn("14.6", r["first"]["text"])
        self.assertEqual(r["first"]["add"], [False, False])
        self.assertTrue(r["addOk"])
        # 一改公差就标旧（不管开没开自动重算），加入按钮不可点
        self.assertEqual(r["staleNow"]["state"], "stale")
        self.assertIn("旧结果", r["staleNow"]["note"])
        self.assertTrue(r["staleNow"]["dim"])
        self.assertEqual(r["staleNow"]["add"], [True, True])
        # 公差 0：报错，旧的 14.6% 仍在但继续标旧，不能加入报告或分析记录
        a = r["afterFail"]
        self.assertEqual(a["state"], "failed")
        self.assertIn(FAILED_NOTE, a["note"])
        self.assertTrue(a["dim"] and a["still"])
        self.assertIn("公差", a["msg"])
        self.assertEqual(a["err"], "msg err")
        self.assertEqual(a["add"], [True, True])
        self.assertTrue(a["field"], "报错应贴到公差输入框旁")
        self.assertIn("公差", a["fieldMsg"])
        self.assertEqual(a["sentTol"], 0)
        self.assertTrue(r["addRefused"])
        self.assertTrue(r["logRefused"])
        # 改回 0.3：红字立刻消失，结果仍标旧，直到重算成功
        self.assertEqual(r["cleared"], {"msg": "", "err": "msg", "field": False, "fieldMsg": False, "state": "stale"})
        self.assertEqual(r["again"]["state"], "fresh")
        self.assertFalse(r["again"]["dim"])
        self.assertEqual(r["again"]["note"], "")

    def test_d2_forecast_level_one_marks_old_chart_and_horizon_zero_says_fit_only(self):
        r = run_ui(SCEN_FORECAST)
        self.assertEqual(r["fc1"]["state"], "fresh")
        self.assertTrue(r["fc1"]["has95"])
        self.assertIn("月度产量", r["fc1"]["ctx"])
        self.assertEqual(r["fcStaleNow"], "stale")
        f = r["fc2"]
        self.assertEqual(f["state"], "failed")
        self.assertIn(FAILED_NOTE, f["note"])
        self.assertTrue(f["still95"] and f["dim"])
        self.assertIn("预测区间置信水平", f["msg"])     # 界面上的名字，不是内部字段名 level
        self.assertNotIn("level", f["msg"])
        self.assertTrue(f["field"])
        self.assertEqual(f["sentLevel"], 1)
        self.assertTrue(r["fcMsgCleared"])
        self.assertEqual(r["fc3"]["state"], "fresh")
        self.assertTrue(r["fc3"]["h0"])
        self.assertIn("只显示拟合", r["fc3"]["h0text"])
        self.assertEqual(r["fc3"]["sentH"], 0)
        self.assertEqual(r["emptyH"], 12)

    def test_d3_capability_bad_usl_marks_old_cpk_and_disables_add(self):
        r = run_ui(SCEN_CAPABILITY)
        self.assertEqual(r["a1"]["state"], "fresh")
        self.assertTrue(r["a1"]["cpk"])
        self.assertEqual(r["a1"]["ctx"], "B · x · 过程能力分析 · LSL = -3，USL = 3")
        self.assertEqual(r["a1"]["add"], [False, False])
        self.assertEqual(r["a2"], {"state": "stale", "add": [True, True]})
        a = r["a3"]
        self.assertEqual(a["state"], "failed")
        self.assertIn(FAILED_NOTE, a["note"])
        self.assertTrue(a["cpk"])
        self.assertEqual(a["add"], [True, True])
        self.assertIs(a["report"], False)
        self.assertEqual(a["items"], 0)
        self.assertEqual(r["a4"]["state"], "fresh")
        self.assertTrue(r["a4"]["report"])
        self.assertEqual(r["a4"]["items"], 1)
        self.assertEqual(r["a4"]["firstBlock"], {"type": "paragraph", "text": "数据与设置：B · x · 过程能力分析 · LSL = -3，USL = 3"})

    def test_d4_nn_bad_n_train_marks_old_result_and_error_clears_on_fix(self):
        r = run_ui(SCEN_NN)
        self.assertEqual(r["n1"]["state"], "fresh")
        self.assertEqual(r["n2"], "stale")
        n = r["n3"]
        self.assertEqual(n["state"], "failed")
        self.assertIn(FAILED_NOTE, n["note"])
        self.assertTrue(n["still"])
        self.assertIn("训练样本 N", n["msg"])
        self.assertTrue(n["field"])
        self.assertIn("训练样本 N", n["fieldMsg"])
        self.assertEqual(n["sent"], [600, 7])
        self.assertEqual(r["n4"], {"msg": "", "cls": "msg", "field": False, "state": "stale"})
        self.assertEqual(r["n5"], {"state": "fresh", "note": ""})

    def test_d5_explain_epochs_zero_is_sent_and_rejected_not_silently_800(self):
        r = run_ui(SCEN_EXPLAIN_EPOCHS)
        self.assertEqual(r["e1"]["state"], "fresh")
        self.assertIn("实际训练 800 轮", r["e1"]["ep"])
        self.assertEqual(r["e2"], "stale")
        self.assertEqual(r["e3"]["state"], "failed")
        self.assertEqual(r["e3"]["sent"], [800, 0], "0 轮应原样发给后端，不能悄悄换成 800")
        self.assertIn("训练轮数", r["e3"]["msg"])
        self.assertTrue(r["e3"]["field"])
        self.assertEqual(r["e4"]["state"], "fresh")
        self.assertIn("实际训练 300 轮", r["e4"]["ep"])

    def test_d6_alarm_row_out_of_range_gives_range_and_stays_stale(self):
        r = run_ui(SCEN_ALARM)
        self.assertEqual(r["r1"]["state"], "fresh")
        self.assertEqual(r["r2"], {"state": "stale", "dim": True})
        a = r["r3"]
        self.assertEqual(a["state"], "failed")
        self.assertIn(FAILED_NOTE, a["note"])
        self.assertTrue(a["dim"] and a["still"] and a["field"])
        self.assertIn("301–1500", a["msg"])
        self.assertFalse(a["canCollect"])
        self.assertEqual(r["r4"], {"state": "failed", "dim": True}, "失败后按钮恢复可点，旧结果也不能恢复成正常亮度")
        self.assertEqual(r["arl0Zero"], 0)
        self.assertEqual(r["arl0Empty"], 200, "选了 2 个变量列：空着时按多元默认 ARL0 = 200（单变量才是 370）")

    def test_d7_datagen_sd_zero_readable_and_clears(self):
        r = run_ui(SCEN_DATAGEN)
        d = r["d1"]
        self.assertIn("标准差须大于 0", d["msg"])
        self.assertNotIn("1e-12", d["msg"])
        self.assertEqual(d["err"], "msg err")
        self.assertTrue(d["field"])
        self.assertIn("标准差", d["fieldMsg"])
        self.assertEqual(r["d2"], {"msg": "", "err": "msg", "field": False, "fieldErr": False})

    def test_d8_case_phase1_out_of_range_rejected_not_silently_12(self):
        r = run_ui(SCEN_CASES)
        self.assertEqual(r["c1"]["state"], "fresh")
        self.assertIn("2–25", r["c1"]["label"])          # 和质量控制图页同一个有效范围 2–N
        self.assertEqual(r["c1"]["max"], "25")
        self.assertEqual(r["c2"], {"state": "stale", "dim": True})
        c = r["c3"]
        self.assertEqual(c["state"], "failed")
        self.assertIn(FAILED_NOTE, c["note"])
        self.assertIn("2–25", c["msg"])
        self.assertTrue(c["field"] and c["still"] and c["steps"])
        self.assertEqual(c["phase1Field"], "100", "字段不能被悄悄改掉")
        self.assertEqual(r["c4"]["state"], "failed")
        self.assertEqual(r["c5"]["state"], "fresh")
        self.assertEqual(r["c5"]["sent"], [None, 100, 0, None], "0 要原样发给后端；空着才用默认值")


@unittest.skipUnless(HAVE_NODE, "需要 node")
class ResultStateWiringTests(unittest.TestCase):
    def test_sim_settings_edit_marks_path_result_stale(self):
        r = run_ui(r"""
(async () => {
const out = {};
const sec = el("section", { class: "tab", id: "tab-sim" }); document.body.append(sec);
const g = el("div", { class: "grid2" }); sec.append(g);
const left = el("section"), set = el("div", { id: "simSettings" }), p = el("div", { class: "panel" });
const d = el("input", { id: "delta" }); d.value = "1"; p.append(el("label", { for: "delta" }, "δ"), d); set.append(p); left.append(set);
const right = el("section"), rp = el("div", { class: "panel" });
const len = el("input", { id: "length" }); len.value = "300";
rp.append(el("label", { for: "length" }, "序列长度"), len, el("button", { id: "runPath" }, "生成"), el("div", { id: "pathMsg", class: "msg" }), el("div", { id: "pathOut" }));
right.append(rp); g.append(left, right);
$("runPath").onclick = async () => { const b = $("runPath"), m = $("pathMsg"); busy(b, m, "…");
  try { await new Promise(r => setTimeout(r, 5)); if (+$("length").value < 10) throw new Error("length 太短"); b.disabled = false; $("pathOut").innerHTML = ""; $("pathOut").append(el("table")); }
  catch (e) { fail(b, m, e); } };
$("runPath").click(); await settle();
out.s1 = ResultState.state("pathOut");
typeIn("delta", 2); out.s2 = ResultState.state("pathOut");
$("runPath").click(); out.busy = ResultState.state("pathOut"); await settle(); out.s3 = ResultState.state("pathOut");
// 计算中又改了参数：算完的结果对应旧参数，仍标旧
$("runPath").click(); typeIn("length", 400); await settle(); out.s4 = ResultState.state("pathOut");
out.ctxBar = !!$("pathOut").previousSibling && $("pathOut").previousSibling.classList.contains("rsbar");
console.log(JSON.stringify(out));
})().catch(e => { console.error(e.stack); process.exit(1); });
""")
        self.assertEqual(r, {"s1": "fresh", "s2": "stale", "busy": "busy", "s3": "fresh", "s4": "stale", "ctxBar": True})

    def test_every_unit_button_and_output_exists(self):
        src = (STATIC / "resultstate.js").read_text(encoding="utf-8")
        units = re.findall(r'\{ key: "(\w+)", page: "\w+", out: (null|"\w+"), btns: \[([^\]]*)\]', src)
        self.assertGreaterEqual(len(units), 19)
        keys = {u[0] for u in units}
        for need in ("cc", "analysis", "msa", "forecast", "cmp", "opt", "alarm", "path", "arl", "sweep", "xplModel", "nn", "cases", "mlcc"):
            self.assertIn(need, keys)
        corpus = "".join(p.read_text(encoding="utf-8") for p in STATIC.glob("*.js")) + (STATIC / "index.html").read_text(encoding="utf-8")
        for key, out, btns in units:
            ids = re.findall(r'"(\w+)"', btns) + ([out.strip('"')] if out != "null" else [])
            for i in ids:
                self.assertTrue(f'id="{i}"' in corpus or f'id: "{i}"' in corpus, (key, i))

    def test_script_order_and_hooks(self):
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        order = re.findall(r'<script src="/static/([\w.]+)"></script>', html)
        self.assertEqual(order.index("resultstate.js"), order.index("common.js") + 1)
        common = (STATIC / "common.js").read_text(encoding="utf-8")
        self.assertIn("ResultState.onBusy", common)
        self.assertIn("ResultState.onFail", common)
        self.assertIn("canCollect", (STATIC / "report.js").read_text(encoding="utf-8"))
        self.assertIn("canCollect", (STATIC / "analysislog.js").read_text(encoding="utf-8"))
        for f in ("resultstate.js", "common.js", "ux.js", "report.js", "analysislog.js", "cases.js", "forecast.js", "explainability.js",
                  "nnarch.js", "msa.js", "opt.js", "alarm.js", "mlcc.js", "method.js", "repro.js", "causal.js"):
            r = subprocess.run(["node", "--check", str(STATIC / f)], capture_output=True, text=True, timeout=30)
            self.assertEqual(r.returncode, 0, f + r.stderr)


class NoSilentDefaultTests(unittest.TestCase):
    """前端：读数字输入框时不再用 “|| 默认值”（0 会被当成没填）。"""

    # 先转成数字再 “|| 默认值”：0 会被当成没填（字符串 “value || 默认值” 只在空着时生效，不算）
    PAT = re.compile(r'(?:\+\s*\$\("\w+"\)\.value|\+\s*nnVal\("\w+"\)|xplNumVal\("\w+"\)|reproNum\([^)]*\)|Math\.round\(\+\$\("\w+"\)\.value\))\s*\)?\s*\|\|\s*-?\d')

    def test_no_value_or_number_default(self):
        bad = []
        for p in sorted(STATIC.glob("*.js")):
            if p.name in ("i18n.js",):
                continue
            for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
                if self.PAT.search(line) and 'skip' not in line:
                    bad.append(f"{p.name}:{n}: {line.strip()[:120]}")
        self.assertEqual(bad, [])


class BackendMessageTests(unittest.TestCase):
    """后端：报错用界面上的名字、数字写成普通写法；不合法就拒绝，不悄悄改值。"""

    def setUp(self):
        from spc_lab.studio import api
        self.api = api

    def test_range_text_readable(self):
        rt = self.api.range_text
        self.assertEqual(rt(1e-12, 1e9), "须大于 0、不超过 10 亿")
        self.assertEqual(rt(50, 5000), "须在 50–5000 之间")
        self.assertEqual(rt(0.5, 0.999), "须在 0.5–0.999 之间")
        self.assertEqual(rt(1, 1000000000.0), "须在 1–10 亿 之间")
        self.assertEqual(rt(10, None), "须不小于 10")
        self.assertEqual(self.api.num_text(1000000.0), "100 万")

    def test_num_uses_label_and_field(self):
        with self.assertRaises(self.api.InputError) as cm:
            self.api._num({"sd": -1}, "sd", 1.0, 1e-12, 1e9, label="标准差")
        self.assertEqual(str(cm.exception), "标准差须大于 0、不超过 10 亿")
        self.assertEqual(cm.exception.field, "sd")
        with self.assertRaises(self.api.InputError) as cm:
            self.api._num({"n": 0}, "n", 5, 1, 5000, int)
        self.assertNotIn("1e", str(cm.exception))
        self.assertNotIn(".0", str(cm.exception))

    def test_d7_data_simulate_sd_zero(self):
        for sd, want in ((0, "标准差须大于 0"), (-1, "标准差须大于 0、不超过 10 亿")):
            with self.assertRaises(self.api.InputError) as cm:
                self.api.data_simulate({"process": {}, "fault": {"type": "none"}, "length": 50, "sd": sd})
            msg = str(cm.exception)
            self.assertIn(want, msg)
            self.assertNotIn("1e-12", msg)
            self.assertNotIn("sd", msg)
            self.assertEqual(cm.exception.field, "sd")

    def test_d2_forecast_level_label(self):
        from spc_lab.studio import analysis
        ds = self.api.STORE.add("月度", {"output": np.arange(48.0) + np.sin(np.arange(48.0))}, "imported", {})
        with self.assertRaises(self.api.InputError) as cm:
            analysis.forecast({"dataset": ds.id, "column": "output", "model": "holt_winters", "h": 12, "level": 1})
        self.assertIn("预测区间置信水平须在 0.5–0.999 之间", str(cm.exception))
        self.assertEqual(cm.exception.field, "level")
        r = analysis.forecast({"dataset": ds.id, "column": "output", "model": "holt_winters", "h": 0, "level": 0.95})
        self.assertEqual(r["input"]["h"], 0)

    def test_d4_nn_n_train_label(self):
        from spc_lab.studio import nnarch_api
        with self.assertRaises(self.api.InputError) as cm:
            from spc_lab.studio import nnarch
            arch = next(iter(nnarch.TEMPLATES.values()))
            arch = arch.get("arch", arch)
            nnarch_api._train_params({"train": {"n_train": 7}}, arch, {"epochs": 200})
        self.assertEqual(str(cm.exception), "训练样本 N 须在 50–5000 之间")

    def test_d5_param_messages_use_label(self):
        from spc_lab.charts import get_chart
        for m in ("attn_pred", "sparse_ae"):
            with self.assertRaises(ValueError) as cm:
                get_chart(m, {"epochs": 0})
            self.assertEqual(str(cm.exception), "训练轮数须不小于 50")

    def test_d6_alarm_row_range(self):
        from spc_lab.studio import analysis
        from spc_lab.stats import alarm as al
        rng = np.random.default_rng(1)
        ds = self.api.STORE.add("报警", {"a": rng.normal(size=1500), "b": rng.normal(size=1500)}, "imported", {})
        with self.assertRaises(self.api.InputError) as cm:
            analysis.explain_alarm({"dataset": ds.id, "columns": ["a", "b"], "ref_rows": 300, "alarm": 1501})
        self.assertIn("301–1500", str(cm.exception))
        self.assertEqual(cm.exception.field, "alarm")
        with self.assertRaises(self.api.InputError) as cm:
            analysis.explain_alarm({"dataset": ds.id, "columns": ["a", "b"], "ref_rows": 300, "alarm": 200})
        self.assertIn("301–1500", str(cm.exception))
        X = rng.normal(size=(1500, 2))
        with self.assertRaises(Exception) as cm:
            al.explain(X, ["a", "b"], 300, alarm=1500)
        self.assertIn("301–1500", str(cm.exception))

    def test_d8_case_phase1_rejected_with_range(self):
        from spc_lab.studio import realcases
        ds = self.api.STORE.add("缺陷", {"defects": (np.arange(25.0) * 7) % 11 + 10}, "imported", {})
        for bad in (100, 0, 26, 1):
            with self.assertRaises(self.api.InputError) as cm:
                realcases.run_api({"dataset": ds.id, "chart": "c", "phase1": bad})
            self.assertIn("2–25", str(cm.exception), bad)
            self.assertEqual(cm.exception.field, "phase1")
        self.assertEqual(realcases.run_api({"dataset": ds.id, "chart": "c", "phase1": 15})["plan"]["phase1"], 15)
        self.assertEqual(realcases.run_api({"dataset": ds.id, "chart": "c", "phase1": 24})["plan"]["phase1"], 24)
        full = realcases.run_api({"dataset": ds.id, "chart": "c", "phase1": 25})     # 全部：没有第二阶段，明确写出
        self.assertEqual(full["plan"]["phase1"], 25)
        self.assertTrue(any("没有第二阶段" in t for t in full["plan"]["reasons"]))
        self.assertEqual(realcases.run_api({"dataset": ds.id, "chart": "c"})["plan"]["phase1"], 12)   # 空着：默认值

    def test_d5_model_reports_epochs(self):
        from spc_lab.studio import interpret_api
        r = interpret_api.model_api({"model": "attn_pred", "params": {"epochs": 60}, "dim": 3, "corr": 0.5,
                                     "data": {"source": "sim", "length": 120, "tau": 61, "delta": 2, "seed": 3}, "arl0": 50})
        self.assertEqual(r["epochs"], 60)
        self.assertEqual(r["epochs_run"], 60)
        with self.assertRaises(self.api.InputError) as cm:
            interpret_api.model_api({"model": "attn_pred", "params": {"epochs": 0}, "dim": 3,
                                     "data": {"source": "sim", "length": 120, "tau": 61, "delta": 2, "seed": 3}})
        self.assertIn("训练轮数", str(cm.exception))

    def test_server_sends_field(self):
        # 分发层统一用 errmap.classify：带 field 的输入错误把字段名一起回给网页
        from spc_lab.studio import errmap
        code, obj = errmap.classify(self.api.InputError("须为正数", field="phase1"), "/api/x")
        self.assertEqual((code, obj.get("field")), (400, "phase1"))


if __name__ == "__main__":
    unittest.main()
