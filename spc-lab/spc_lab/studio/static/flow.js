"use strict";
// 一键流程：把几步分析串起来一次跑完。内置几套常用流程，也可以把最近做过的分析存成自己的流程，换一份数据重放。
// 每一步都调用和各页相同的接口，用各页相同的画法显示结果和智能解读；某一步出错时显示原因，接着跑下一步。

const FLOW_STORE = "spcFlows.v1";
const fEn = () => typeof LANG !== "undefined" && LANG === "en";
let FLOWS = [];             // 自己保存的流程：{ id, name, created, steps: [{ title, api, request }] }
let FLOW_RESULT = null;     // 最近一次运行：{ name, steps: [{ title, ok, headline, level, error }] }

const FLOW_KIND = {
  "/api/stats/normality": "normality", "/api/stats/capability": "capability", "/api/stats/test": "hypothesis",
  "/api/stats/chart": "control_chart", "/api/compare": "compare", "/api/arl": "arl_study", "/api/path": "path_demo",
};
const FLOW_STEP_NAMES = {
  "/api/stats/normality": "正态性检验", "/api/stats/capability": "过程能力分析", "/api/stats/test": "假设检验",
  "/api/stats/chart": "质量控制图", "/api/compare": "多图对比", "/api/stats/forecast": "预测模型", "/api/optimize": "控制图优化设计",
  "/api/stats/t2": "多元控制图", "/api/stats/gage": "量具 R&R", "/api/stats/glm": "方差分析", "/api/stats/alarm": "可解释报警",
  "/api/arl": "蒙特卡洛 ARL 比较", "/api/path": "单条路径演示",
};

// 画一步的结果：有自己画法的用各页的画法，其余只显示智能解读
function flowRender(api, r, out) {
  const self = {   // 这些画法自己会放智能解读
    "/api/stats/forecast": renderForecast, "/api/optimize": renderOpt, "/api/stats/gage": renderGauge,
    "/api/stats/glm": renderGlm, "/api/stats/alarm": renderAlarm, "/api/stats/t2": renderMultivariate,
  };
  const other = {
    "/api/stats/normality": renderNormality, "/api/stats/capability": renderCapability, "/api/stats/test": renderTest,
    "/api/stats/chart": renderCc, "/api/compare": (x, o) => (x.mode === "simulation" ? renderSim(x, o) : renderLabeled(x, o)),
  };
  if (self[api]) { self[api](r, out); return; }
  if (other[api]) other[api](r, out);
  else out.append(el("p", { class: "small" }, tr("这一步的图表请到对应页面查看；这里只显示智能解读。")));
  if (r.interpretation) out.prepend(insightBlock(r.interpretation, FLOW_KIND[api] || "compare", r));
}

// ---------------------------------------------------------------- 内置流程
const FLOW_TEMPLATES = [
  { id: "uni", name: "单变量过程体检", sample: "均值偏移",
    desc: "正态性检验 → I-MR 控制图（西电规则）→ 过程能力（填了规格限才做）。适合一列按时间顺序采集的单值数据。",
    fields: [{ key: "column", label: "数据列", kind: "number", def: "x" },
             { key: "lsl", label: "规格下限 LSL（可不填）", kind: "num" }, { key: "usl", label: "规格上限 USL（可不填）", kind: "num" }],
    steps: p => [
      { title: "正态性检验", api: "/api/stats/normality", request: { dataset: p.dataset, column: p.column } },
      { title: "I-MR 控制图", api: "/api/stats/chart", request: { dataset: p.dataset, chart: "imr", column: p.column, rules: "we" } },
      (p.lsl !== "" || p.usl !== "") && { title: "过程能力", api: "/api/stats/capability",
        request: { dataset: p.dataset, column: p.column, lsl: p.lsl === "" ? null : +p.lsl, usl: p.usl === "" ? null : +p.usl } },
    ] },
  { id: "sub", name: "子组数据过程体检", sample: "轴径",
    desc: "X̄-R 控制图（先看过程是否稳定）→ 正态性检验 → 按子组估计组内波动的过程能力。",
    fields: [{ key: "column", label: "测量值列", kind: "number", def: "diameter" },
             { key: "by", label: "子组列", kind: "any", def: "subgroup" },
             { key: "lsl", label: "规格下限 LSL（可不填）", kind: "num", def: "9.95" }, { key: "usl", label: "规格上限 USL（可不填）", kind: "num", def: "10.05" }],
    steps: p => [
      { title: "X̄-R 控制图", api: "/api/stats/chart", request: { dataset: p.dataset, chart: "xbar_r", column: p.column, by: p.by, rules: "we" } },
      { title: "正态性检验", api: "/api/stats/normality", request: { dataset: p.dataset, column: p.column } },
      (p.lsl !== "" || p.usl !== "") && { title: "过程能力", api: "/api/stats/capability",
        request: { dataset: p.dataset, column: p.column, lsl: p.lsl === "" ? null : +p.lsl, usl: p.usl === "" ? null : +p.usl, subgroup: { column: p.by } } },
    ] },
  { id: "mv", name: "多元过程监控 + 报警解释", sample: "历史故障",
    desc: "Hotelling T² 图（第二阶段监控）→ PCA 的 T² 与 SPE 图 → 解释第一次报警（变点、变化类型、带头变量、像哪类旧故障）。",
    fields: [{ key: "columns", label: "变量列（按住 ⌘ 或 Ctrl 多选）", kind: "multi", def: ["temperature", "pressure", "flow", "purity"] },
             { key: "ref_rows", label: "参考数据行数（前多少行受控）", kind: "num", def: "300" },
             { key: "label", label: "历史故障记录列（可不选）", kind: "optional", def: "fault_log" },
             { key: "after", label: "从第几行起找报警（可不填，填 1301 看最后一次故障）", kind: "num", def: "" }],
    steps: p => [
      { title: "Hotelling T² 图", api: "/api/stats/t2", request: { dataset: p.dataset, columns: p.columns, method: "hotelling", phase: "phase2", ref_rows: Number(p.ref_rows) } },
      { title: "PCA 监控（T² 与 SPE）", api: "/api/stats/t2", request: { dataset: p.dataset, columns: p.columns, method: "pca", phase: "phase2", ref_rows: Number(p.ref_rows) } },
      { title: "解释第一次报警", api: "/api/stats/alarm", request: Object.assign({ dataset: p.dataset, columns: p.columns, ref_rows: Number(p.ref_rows), method: "auto" },
        p.label ? { label: p.label } : {}, p.after !== "" ? { after: +p.after } : {}) },
    ] },
  { id: "doe", name: "试验数据分析", sample: "收率试验",
    desc: "一般线性模型方差分析（含两因子交互和 Tukey 比较）→ 响应的正态性检验。",
    fields: [{ key: "column", label: "响应列", kind: "number", def: "yield" },
             { key: "factors", label: "因子列（1–3 个，按住 ⌘ 或 Ctrl 多选）", kind: "multiany", def: ["temperature", "catalyst"] }],
    steps: p => [
      { title: "方差分析", api: "/api/stats/glm", request: { dataset: p.dataset, column: p.column, factors: p.factors, interactions: "two" } },
      { title: "响应的正态性", api: "/api/stats/normality", request: { dataset: p.dataset, column: p.column } },
    ] },
  { id: "fc", name: "预测 + 残差监控", sample: "月度产量",
    desc: "Holt-Winters（或其他模型）拟合并预测，再用单值控制图看残差里有没有异常点 → 原始序列的正态性检验（供参考）。",
    fields: [{ key: "column", label: "序列列", kind: "number", def: "output" },
             { key: "model", label: "模型", kind: "choice", def: "holt_winters",
               choices: [["holt_winters", "Holt-Winters 指数平滑"], ["arima", "ARIMA（自动定阶）"], ["regression", "趋势回归"], ["gm11", "灰色 GM(1,1)"]] },
             { key: "period", label: "季节周期（无季节填 0）", kind: "num", def: "12" }, { key: "h", label: "预测步数", kind: "num", def: "12" }],
    steps: p => {
      // 空着才用默认值；填 0 就是 0（以前的写法会把 0 换成默认的 12），非法值由后端说明
      const per = p.period === "" ? 0 : Number(p.period);
      const req = { dataset: p.dataset, column: p.column, model: p.model, h: p.h === "" ? 12 : Number(p.h), period: per || null };
      if (p.model === "holt_winters") req.seasonal = per ? "add" : "none";
      if (p.model === "regression") req.trend = "linear";
      return [{ title: "预测与残差监控", api: "/api/stats/forecast", request: req },
              { title: "原始序列的正态性", api: "/api/stats/normality", request: { dataset: p.dataset, column: p.column } }];
    } },
];

// ---------------------------------------------------------------- 选流程、填参数
function flowLoad() {
  try { const v = JSON.parse(localStorage.getItem(FLOW_STORE) || "[]"); if (Array.isArray(v)) FLOWS = v.filter(f => f && Array.isArray(f.steps)); }
  catch (e) { FLOWS = []; }
}
function flowSave() {
  try { localStorage.setItem(FLOW_STORE, JSON.stringify(FLOWS)); } catch (e) { /* 存不下时只在本次打开期间保留 */ }
}
function flowPickList() {
  const sel = $("flowPick"), keep = sel.value;
  sel.innerHTML = "";
  const g1 = el("optgroup", { label: tr("内置流程") });
  FLOW_TEMPLATES.forEach(t => g1.append(el("option", { value: "t:" + t.id }, tr(t.name))));
  sel.append(g1);
  if (FLOWS.length) {
    const g2 = el("optgroup", { label: tr("我保存的流程") });
    FLOWS.forEach(f => g2.append(el("option", { value: "u:" + f.id }, f.name)));
    sel.append(g2);
  }
  if ([...sel.options].some(o => o.value === keep)) sel.value = keep;
}
function flowCurrent() {
  const v = $("flowPick").value || "";
  if (v.startsWith("t:")) return { tpl: FLOW_TEMPLATES.find(t => t.id === v.slice(2)) };
  if (v.startsWith("u:")) return { user: FLOWS.find(f => f.id === v.slice(2)) };
  return {};
}
function flowDs() { return DATASETS.find(d => d.id === $("flowDs").value); }

// reset：用户刚换了流程，字段回到这个流程的默认值；换了数据集时也回到默认值（规格限、列名属于那份数据）；
// 其他时候（切回本页、数据集列表变化）保留已经填的值和选的列
function flowFields(reset) {
  const box = $("flowFields");
  const pickNow = $("flowPick").value, dsNow = ($("flowDs") || {}).value || "";
  const sameDs = box.dataset.ds === undefined || box.dataset.ds === dsNow;
  const prev = {};
  if (!reset && box.dataset.flow === pickNow && sameDs) box.querySelectorAll("input, select").forEach(e => {
    if (!String(e.id || "").startsWith("flowF_")) return;
    prev[e.id] = e.multiple ? [...e.selectedOptions].map(o => o.value) : e.value;
  });
  const keepDsBox = $("flowKeepDs"), keepDs = !reset && box.dataset.flow === pickNow && keepDsBox ? keepDsBox.checked : null;
  box.innerHTML = ""; box.dataset.flow = pickNow; box.dataset.ds = dsNow;
  const { tpl, user } = flowCurrent();
  $("flowDelete").classList.toggle("hidden", !user);
  if (user) {
    const chain = user.steps.map(s => tr(s.title)).join(" → ");
    $("flowDesc").textContent = (fEn() ? `A saved flow with ${user.steps.length} steps: ${chain}. ` : `自己保存的流程，共 ${user.steps.length} 步：${chain}。`) +
      tr("可以换一个数据集重放：各步的数据集都换成上面选的这个，列名要相同。");
    const lab = el("label", { class: "check" }); const cb = el("input", { type: "checkbox", id: "flowKeepDs" });
    cb.checked = keepDs === null ? true : keepDs; lab.append(cb, document.createTextNode(" " + tr("用保存时的数据集（不勾选则换成上面选的数据集）")));
    box.append(lab);
    return;
  }
  if (!tpl) return;
  $("flowDesc").textContent = tr(tpl.desc);
  const ds = flowDs();
  tpl.fields.forEach(f => {
    const id = "flowF_" + f.key;
    box.append(el("label", { for: id }, tr(f.label)));
    let inp;
    const had = Object.prototype.hasOwnProperty.call(prev, id) ? prev[id] : undefined;
    if (f.kind === "num") { inp = el("input", { id, type: "number", step: "any" }); inp.value = had !== undefined ? had : (f.def ?? ""); }
    else if (f.kind === "choice") { inp = el("select", { id }); f.choices.forEach(([v, t]) => inp.append(el("option", { value: v }, tr(t))));
      inp.value = had !== undefined && f.choices.some(c => c[0] === had) ? had : f.def; }
    else {
      const multi = f.kind === "multi" || f.kind === "multiany";
      inp = el("select", multi ? { id, multiple: "", size: "5" } : { id });
      // 默认列名不在这份数据里时按列角色挑（测量值列只挑测量列、子组列只挑分组列），没有合适的就留空让用户选；
      // 不再退回第一列（常是时间 / 序号）
      const role = f.kind === "number" ? "measure" : f.kind === "any" ? "group" : f.kind === "optional" ? "label" : null;
      columnSelect(inp, ds, { kind: (f.kind === "number" || f.kind === "multi") ? "number" : "any", allowNone: f.kind === "optional", multiple: multi, role: multi ? null : role });
      const opts = [...inp.options].map(o => o.value);
      const keepPrev = had !== undefined && (Array.isArray(had) ? had.some(v => opts.includes(v)) : opts.includes(had));
      const want = keepPrev ? (Array.isArray(had) ? had : [had]) : (Array.isArray(f.def) ? f.def : [f.def]);
      if (multi) [...inp.options].forEach(o => { o.selected = want.includes(o.value); });
      else if (want.some(v => opts.includes(v))) inp.value = want.find(v => opts.includes(v));
      else if (f.kind === "optional") inp.value = "";
    }
    box.append(inp);
  });
}
function flowParams(tpl) {
  const p = { dataset: $("flowDs").value };
  tpl.fields.forEach(f => {
    const e = $("flowF_" + f.key);
    p[f.key] = e.multiple ? [...e.selectedOptions].map(o => o.value) : e.value.trim();
  });
  // 必选的列、必填的数字没填，或同一列既当数据又当子组 / 因子 / 标签：报错贴到对应的框（和各页的同列检查一样）
  const bad = (text, key) => { const e = new Error(tr(text)); e.field = "flowF_" + key; e.input = $("flowF_" + key); throw e; };
  const lab = (key) => { const f = tpl.fields.find(x => x.key === key); return f ? tr(f.label).replace(/[（(].*$/, "").trim() : key; };
  tpl.fields.forEach(f => {
    const v = p[f.key];
    if ((f.kind === "number" || f.kind === "any") && !v) bad((fEn() ? "Choose " : "请选择") + lab(f.key), f.key);
    if ((f.kind === "multi" || f.kind === "multiany") && !(v && v.length)) bad((fEn() ? "Choose " : "请选择") + lab(f.key), f.key);
  });
  if (p.by && p.by === p.column) bad("数据列和子组列选了同一列：同一列不能既当数据又当子组。请另选一列作子组列。", "by");
  if (Array.isArray(p.factors) && p.factors.includes(p.column)) bad("响应列也被选成了因子列：请在因子列里取消它。", "factors");
  if (p.label && Array.isArray(p.columns) && p.columns.includes(p.label)) bad("历史故障记录列也在变量列里：请在变量列里取消它，或另选记录列。", "label");
  if (tpl.id === "mv" && p.ref_rows === "") bad(fEn() ? "Fill in the reference rows" : "请填写参考数据行数", "ref_rows");
  return p;
}
// 示例数据只在用户点“用内置数据试一下”（load 为真）时载入这个流程要用的那一份；换流程时，已载入的示例里有对应的一份就选中它，
// 用户自己选了自己的数据时不换。
// 正在打开项目时不动（项目里存的数据集和列由 report.js / projectx.js 放回）；数据集已经由用户或项目选定时，
// 第一次打开本页也不再改成示例（以前打开项目后第一次进本页，数据集被换成模板的示例、列变成 x）
let FLOW_DS_CHOSEN = false;
async function flowPickSample(load, picked) {
  if (typeof window !== "undefined" && window.PROJECT_RESTORING) return;
  if (!load && !picked && FLOW_DS_CHOSEN) return;
  const cur = flowDs();
  if (picked && FLOW_DS_CHOSEN && cur && !String(cur.name).startsWith("示例")) return;
  const { tpl } = flowCurrent();
  if (!tpl || !tpl.sample) return;
  let d = exampleDs(tpl.sample);
  if (!d && load && typeof loadSampleData === "function") {
    try { await loadSampleData({ match: tpl.sample }); } catch (e) { return; }
    d = exampleDs(tpl.sample);
  }
  if (d) flowSetDs(d.id);
}
// “用内置数据试一下”：载入当前流程要用的那份示例、参数回到默认值，然后运行（ux.js 的空状态按钮调用）
async function flowTryExample() {
  if (!flowCurrent().tpl) $("flowPick").value = "t:" + FLOW_TEMPLATES[0].id;
  await flowPickSample(true);
  flowFields(true);
  if (!exampleDs(flowCurrent().tpl.sample)) throw new Error(zhEn("示例数据没有载入成功，请再试一次。", "The sample data could not be loaded. Please try again."));
  await flowRun();
}

// 程序换数据集：已有的流程结果标旧（没有派发事件）
function flowSetDs(id) {
  const s = $("flowDs"); if (!s || s.value === id) return;
  s.value = id;
  if (typeof ResultState !== "undefined" && ResultState.touched) ResultState.touched(s);
}

// ---------------------------------------------------------------- 运行
function flowSteps() {
  const { tpl, user } = flowCurrent();
  if (tpl) return { name: tr(tpl.name), steps: tpl.steps(flowParams(tpl)).filter(Boolean) };
  if (user) {
    const keep = !$("flowKeepDs") || $("flowKeepDs").checked, ds = $("flowDs").value;
    return { name: user.name, steps: user.steps.map(s => ({ title: s.title, api: s.api,
      request: keep ? s.request : remapAllDatasets(s.request, ds) })) };
  }
  return { name: "", steps: [] };
}
function remapAllDatasets(obj, ds) {
  if (Array.isArray(obj)) return obj.map(x => remapAllDatasets(x, ds));
  if (obj && typeof obj === "object") {
    const o = {};
    for (const [k, v] of Object.entries(obj)) o[k] = (k === "dataset" && typeof v === "string") ? ds : remapAllDatasets(v, ds);
    return o;
  }
  return obj;
}

async function flowRun() {
  const btn = $("flowRun"), msg = $("flowMsg"), out = $("flowOut");
  const mine = flowCurrent().user;   // 自己保存的流程里只有模拟、不用数据集时，照常运行
  if (!(mine && !JSON.stringify(mine.steps).includes('"dataset"')) && needData("flowDs", btn, msg, zhEn("还没有数据：先导入一份，或点“用内置数据试一下”。", "No data yet: import a file first, or click “Try it with built-in data”."))) return;
  let plan;
  try { plan = flowSteps(); } catch (e) { return fail(btn, msg, e); }
  if (!plan.steps.length) return fail(btn, msg, new Error(tr("这个流程没有可运行的步骤。")));
  busy(btn, msg, tr("正在运行流程…"));
  out.innerHTML = "";
  out.append(el("h2", {}, plan.name));
  const sum = el("ol", { class: "flowsum" }); out.append(sum);
  const result = { name: plan.name, steps: [] };
  FLOW_SHOWN.length = 0;
  const lis = plan.steps.map(s => { const li = el("li", {}, `${tr(s.title)}：${tr("等待中")}`); sum.append(li); return li; });
  for (let i = 0; i < plan.steps.length; i++) {
    const s = plan.steps[i];
    msg.textContent = fEn() ? `Running step ${i + 1} of ${plan.steps.length}: ${tr(s.title)}…` : `正在运行第 ${i + 1} / ${plan.steps.length} 步：${s.title}…`;
    const box = el("div", { class: "flowstep" });
    box.append(el("h3", {}, fEn() ? `Step ${i + 1}  ${tr(s.title)}` : `第 ${i + 1} 步　${s.title}`));
    const sub = el("div", { class: "flowbody", id: `flowStep${i + 1}` }); box.append(sub); out.append(box);
    if (typeof Plates !== "undefined") Plates.watch(sub.id);
    try {
      const r = await post(s.api, s.request);
      flowRender(s.api, r, sub);
      FLOW_SHOWN.push({ s, r, i, box, sub, li: lis[i] });
      const it = r.interpretation, d = it ? (it[LANG === "en" ? "en" : "zh"] || it.zh) : null;
      mathInto(lis[i], `${tr(s.title)}：${d ? d.headline : tr("已完成")}`, { live: false });   // 结论里可能有 $...$ 公式
      lis[i].className = it ? it.level : "";
      result.steps.push({ title: s.title, ok: true, headline: d ? d.headline : "", level: it ? it.level : null });
    } catch (e) {
      sub.append(el("p", { class: "msg err" }, e.message));
      lis[i].textContent = `${tr(s.title)}：${tr("出错")}——${e.message}`; lis[i].className = "bad";
      result.steps.push({ title: s.title, ok: false, error: e.message });
    }
  }
  out.append(el("p", { class: "small" }, fEn()
    ? `Flow "${plan.name}", ${plan.steps.length} steps, run at ${new Date().toLocaleString("en")}. Each step can be recomputed on its own page to check it.`
    : `流程“${plan.name}”共 ${plan.steps.length} 步，${new Date().toLocaleString("zh-CN")} 运行。各步设置可在对应页面重算核对。`));
  FLOW_RESULT = result;
  const bad = result.steps.filter(x => !x.ok).length;
  btn.disabled = false; msg.className = bad ? "msg err" : "msg ok";
  msg.textContent = bad ? (fEn() ? `The flow finished; ${bad} step(s) failed, with the reason shown under each.` : `流程跑完了，其中 ${bad} 步出错，原因写在对应步骤里。`)
    : tr("流程跑完了。各步结果和智能解读在右边，可以整份加入报告。");
}
function FLOW_LAST() { return FLOW_RESULT; }
// 换语言：已经算好的各步用新语言重画（不重新计算）
const FLOW_SHOWN = [];
document.addEventListener("langchange", () => FLOW_SHOWN.forEach(({ s, r, i, box, sub, li }) => {
  if (!sub.isConnected) return;
  const h = box.querySelector("h3"); if (h) h.textContent = fEn() ? `Step ${i + 1}  ${tr(s.title)}` : `第 ${i + 1} 步　${s.title}`;
  sub.innerHTML = ""; flowRender(s.api, r, sub);
  const it = r.interpretation, d = it ? (it[LANG === "en" ? "en" : "zh"] || it.zh) : null;
  mathInto(li, `${tr(s.title)}：${d ? d.headline : tr("已完成")}`, { live: false });
}));

// ---------------------------------------------------------------- 把最近做过的分析存成流程
function flowFromRecent() {
  return Object.values(LAST_CALLS).filter(c => c && FLOW_STEP_NAMES[c.api])
    .sort((a, b) => (a.time < b.time ? -1 : 1))
    .map(c => ({ title: FLOW_STEP_NAMES[c.api], api: c.api, request: JSON.parse(JSON.stringify(c.request)) }));
}
function flowSaveRecent() {
  const msg = $("flowMsg");
  const steps = flowFromRecent();
  if (!steps.length) { msg.className = "msg err"; msg.textContent = tr("还没有做过可以存的分析：先在各页算一次，再回来保存。"); return; }
  const name = (prompt(tr("给这个流程起个名字：") + "\n" + steps.map(s => tr(s.title)).join(" → "), tr("我的流程")) || "").trim();
  if (!name) return;
  const f = { id: Date.now().toString(36), name: name.slice(0, 60), created: new Date().toISOString(), steps };
  FLOWS.push(f); flowSave(); flowPickList(); $("flowPick").value = "u:" + f.id; flowFields(true);
  msg.className = "msg ok"; msg.textContent = fEn() ? `Saved flow "${f.name}" with ${steps.length} steps.` : `已保存流程“${f.name}”，${steps.length} 步。`;
}
function flowDelete() {
  const { user } = flowCurrent();
  if (!user || !confirm(tr("删除这个保存的流程？"))) return;
  FLOWS = FLOWS.filter(f => f.id !== user.id); flowSave(); flowPickList(); flowFields(true);
}

function flowInit() {
  flowLoad(); flowPickList();
  datasetSelect($("flowDs"), () => flowFields());
  $("flowDs").addEventListener("change", () => { FLOW_DS_CHOSEN = true; });   // 用户选的或打开项目时放回的
  $("flowPick").addEventListener("change", () => { flowPickSample(false, true); flowFields(true); });
  $("flowRun").onclick = flowRun;
  $("flowSaveRecent").onclick = flowSaveRecent;
  $("flowDelete").onclick = flowDelete;
  document.addEventListener("pageshown", ev => {
    if (ev.detail.name !== "flow") return;
    if (ev.detail.first) flowPickSample();
    flowFields();
  });
  if (typeof PROJECT_HOOKS !== "undefined") {
    PROJECT_HOOKS.flow = {
      save: () => ({ flows: FLOWS }),
      load: (s, mapping) => {
        if (!s || !Array.isArray(s.flows)) return;
        const have = new Set(FLOWS.map(f => f.id));
        s.flows.forEach(f => { if (f && Array.isArray(f.steps) && !have.has(f.id)) FLOWS.push(mapping && typeof remapIds === "function" ? remapIds(f, mapping) : f); });
        flowSave(); flowPickList();
      },
    };
  }
}

if (typeof module !== "undefined") module.exports = { FLOW_TEMPLATES, flowFromRecent, remapAllDatasets, flowRender };
