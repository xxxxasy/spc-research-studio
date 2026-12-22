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
        request: { dataset: p.dataset, column: p.column, lsl: flowNum(p.lsl, null, "lsl"), usl: flowNum(p.usl, null, "usl") } },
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
        request: { dataset: p.dataset, column: p.column, lsl: flowNum(p.lsl, null, "lsl"), usl: flowNum(p.usl, null, "usl"), subgroup: { column: p.by } } },
    ] },
  { id: "mv", name: "多元过程监控 + 报警解释", sample: "历史故障",
    desc: "Hotelling T² 图（第二阶段监控）→ PCA 的 T² 与 SPE 图 → 解释第一次报警（变点、变化类型、带头变量、像哪类旧故障）。",
    fields: [{ key: "columns", label: "变量列（按住 ⌘ 或 Ctrl 多选）", kind: "multi", def: ["temperature", "pressure", "flow", "purity"] },
             { key: "ref_rows", label: "参考数据行数（前多少行受控）", kind: "num", def: "300" },
             { key: "label", label: "历史故障记录列（可不选）", kind: "optional", def: "fault_log" },
             { key: "after", label: "从第几行起找报警（可不填，填 1301 看最后一次故障）", kind: "num", def: "" }],
    steps: p => [
      { title: "Hotelling T² 图", api: "/api/stats/t2", request: { dataset: p.dataset, columns: p.columns, method: "hotelling", phase: "phase2", ref_rows: flowNum(p.ref_rows, 300, "ref_rows") } },
      { title: "PCA 监控（T² 与 SPE）", api: "/api/stats/t2", request: { dataset: p.dataset, columns: p.columns, method: "pca", phase: "phase2", ref_rows: flowNum(p.ref_rows, 300, "ref_rows") } },
      { title: "解释第一次报警", api: "/api/stats/alarm", request: Object.assign({ dataset: p.dataset, columns: p.columns, ref_rows: flowNum(p.ref_rows, 300, "ref_rows"), method: "auto" },
        p.label ? { label: p.label } : {}, p.after !== "" ? { after: flowNum(p.after, null, "after") } : {}) },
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
      // 空着才用默认值（周期 0、步数 12）；填了什么就按填的发给后端，0 或小数由后端拒绝并说明，不再悄悄换成 12
      const per = flowNum(p.period, 0, "period"), h = flowNum(p.h, 12, "h");
      const req = { dataset: p.dataset, column: p.column, model: p.model, h, period: per || null };
      if (p.model === "holt_winters") req.seasonal = per ? "add" : "none";
      if (p.model === "regression") req.trend = "linear";
      return [{ title: "预测与残差监控", api: "/api/stats/forecast", request: req },
              { title: "原始序列的正态性", api: "/api/stats/normality", request: { dataset: p.dataset, column: p.column } }];
    } },
];

// 模板里的数字：空着用默认值；填的不是数字就报错并指向那个框（不把空当 0、不把 0 换成默认值）
function flowNum(v, def, key) {
  const t = String(v ?? "").trim().replace("−", "-");
  if (t === "") return def;
  const x = Number(t);
  if (!Number.isFinite(x)) {
    const tpl = flowCurrent().tpl, f = tpl && tpl.fields.find(z => z.key === key);
    const lab = f ? tr(f.label).replace(/[（(].*$/, "").trim() : key;
    const e = new Error(fEn() ? `${lab}: “${t}” is not a number.` : `${lab}：“${t}”不是数字。`); e.field = "F_" + key; throw e;
  }
  return x;
}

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

// 每个字段的列角色：按角色自动选列（不把序号 / 时间列当测量值，不把测量列当子组列）
const FLOW_FIELD_ROLE = { column: "measure", by: "group", label: "event", factors: "category" };
// 重建字段时保留用户已填的值：同一个流程、同一份数据集（例如切回本页、导入了别的数据集）时原样放回；
// 只有换了流程或换了数据集才回到默认值
function flowFieldsSnapshot(box) {
  const vals = {};
  box.querySelectorAll("input, select").forEach(e => {
    if (!e.id) return;
    if (e.type === "checkbox") vals[e.id] = { checked: !!e.checked };
    else if (e.multiple) vals[e.id] = { multi: [...e.selectedOptions].map(o => o.value) };
    else vals[e.id] = { value: e.value };
  });
  return vals;
}
function flowFields(opts = {}) {
  const box = $("flowFields");
  const { tpl, user } = flowCurrent();
  const sig = (tpl ? "t:" + tpl.id : user ? "u:" + user.id : "") + "|" + $("flowDs").value;
  const prev = !opts.reset && box.dataset.sig === sig ? flowFieldsSnapshot(box) : null;
  box.innerHTML = ""; box.dataset.sig = sig;
  $("flowDelete").classList.toggle("hidden", !user);
  if (user) {
    const chain = user.steps.map(s => tr(s.title)).join(" → ");
    $("flowDesc").textContent = (fEn() ? `A saved flow with ${user.steps.length} steps: ${chain}. ` : `自己保存的流程，共 ${user.steps.length} 步：${chain}。`) +
      tr("可以换一个数据集重放：各步的数据集都换成上面选的这个，列名要相同。");
    const lab = el("label", { class: "check" }); const cb = el("input", { type: "checkbox", id: "flowKeepDs" });
    cb.checked = prev && prev.flowKeepDs ? prev.flowKeepDs.checked : true;
    lab.append(cb, document.createTextNode(" " + tr("用保存时的数据集（不勾选则换成上面选的数据集）")));
    box.append(lab);
    return;
  }
  if (!tpl) return;
  $("flowDesc").textContent = tr(tpl.desc);
  const ds = flowDs();
  tpl.fields.forEach(f => {
    const id = "flowF_" + f.key, old = prev ? prev[id] : null;
    box.append(el("label", { for: id }, tr(f.label)));
    let inp;
    if (f.kind === "num") { inp = el("input", { id, type: "number", step: "any" }); inp.value = old ? old.value : (f.def ?? ""); }
    else if (f.kind === "choice") {
      inp = el("select", { id }); f.choices.forEach(([v, t]) => inp.append(el("option", { value: v }, tr(t))));
      inp.value = old && f.choices.some(([v]) => v === old.value) ? old.value : f.def;
    } else {
      const multi = f.kind === "multi" || f.kind === "multiany";
      inp = el("select", multi ? { id, multiple: "", size: "5" } : { id });
      const role = multi ? null : (FLOW_FIELD_ROLE[f.key] || (f.kind === "any" ? "group" : "measure"));
      columnSelect(inp, ds, { kind: (f.kind === "number" || f.kind === "multi") ? "number" : "any", allowNone: f.kind === "optional", multiple: multi, role });
      const has = (v) => [...inp.options].some(o => o.value === v);
      if (multi) {
        const want = old ? old.multi : (Array.isArray(f.def) ? f.def : [f.def]).filter(has);
        // 默认列名不在这份数据里：多元变量预选测量列（不选序号 / 时间列）；因子列留给用户自己选
        const pickCols = want.length || old ? want
          : (f.kind === "multi" && ds ? ds.numeric.filter(c => ["measure", "count"].includes(colRole(ds, c))).slice(0, 4) : []);
        [...inp.options].forEach(o => { o.selected = pickCols.includes(o.value); });
      } else if (old && has(old.value)) inp.value = old.value;
      else if (f.def !== undefined && has(f.def)) inp.value = f.def;
      // 其余情况保留 columnSelect 按角色挑的列；没有合适的列就是“（请选择…）”，由用户自己选
    }
    box.append(inp);
  });
}
// 同一列不能同时当两种用途（测量值列和子组列、响应列和因子列、监控变量和故障记录列）
const FLOW_DISTINCT = [["column", "by"], ["column", "factors"], ["columns", "label"]];
function flowParams(tpl) {
  const p = { dataset: $("flowDs").value };
  tpl.fields.forEach(f => {
    const e = $("flowF_" + f.key);
    p[f.key] = e.multiple ? [...e.selectedOptions].map(o => o.value) : e.value.trim();
  });
  const label = (k) => { const f = tpl.fields.find(x => x.key === k); return f ? tr(f.label).replace(/[（(].*$/, "").trim() : k; };
  const err = (text, key) => { const e = new Error(text); e.field = "F_" + key; return e; };
  tpl.fields.forEach(f => {
    const v = p[f.key];
    if (["number", "any"].includes(f.kind) && !v) throw err(fEn() ? `Please choose the ${label(f.key)}.` : `请选择${label(f.key)}。`, f.key);
    if (["multi", "multiany"].includes(f.kind) && !v.length) throw err(fEn() ? `Please choose at least one column for ${label(f.key)}.` : `请至少选一列${label(f.key)}。`, f.key);
  });
  FLOW_DISTINCT.forEach(([a, b]) => {
    if (!(a in p) || !(b in p)) return;
    const A = [].concat(p[a]).filter(Boolean), B = [].concat(p[b]).filter(Boolean);
    const both = A.filter(x => B.includes(x));
    if (both.length) throw err(fEn() ? `Column ${both.join(", ")} is used both as ${label(a)} and as ${label(b)}; choose different columns.`
      : `列 ${both.join("、")} 同时被选作${label(a)}和${label(b)}，请换一列。`, b);
  });
  return p;
}
// load 为真（用户刚选了模板）时：示例数据被隐藏或删掉了，就临时放回这一份（不改隐藏名单）
async function flowPickSample(load) {
  const { tpl } = flowCurrent();
  if (!tpl || !tpl.sample) return;
  let d = DATASETS.find(x => x.name.includes(tpl.sample));
  if (!d && load && typeof loadSampleData === "function") {
    try { await loadSampleData({ match: tpl.sample }); } catch (e) { return; }
    d = DATASETS.find(x => x.name.includes(tpl.sample));
    if (d) { $("flowDs").value = d.id; flowFields(); }
    return;
  }
  if (d) $("flowDs").value = d.id;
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
  let plan;
  try { plan = flowSteps(); } catch (e) { return fail(btn, msg, e); }
  if (!plan.steps.length) { msg.className = "msg err"; msg.textContent = tr("这个流程没有可运行的步骤。"); return; }
  busy(btn, msg, tr("正在运行流程…"));
  out.innerHTML = "";
  out.append(el("h2", {}, plan.name));
  const sum = el("ol", { class: "flowsum" }); out.append(sum);
  const result = { name: plan.name, steps: [] };
  const lis = plan.steps.map(s => { const li = el("li", {}, `${tr(s.title)}：${tr("等待中")}`); sum.append(li); return li; });
  for (let i = 0; i < plan.steps.length; i++) {
    const s = plan.steps[i];
    msg.textContent = fEn() ? `Running step ${i + 1} of ${plan.steps.length}: ${tr(s.title)}…` : `正在运行第 ${i + 1} / ${plan.steps.length} 步：${s.title}…`;
    const box = el("div", { class: "flowstep" });
    box.append(el("h3", {}, fEn() ? `Step ${i + 1}  ${tr(s.title)}` : `第 ${i + 1} 步　${s.title}`));
    const sub = el("div", { class: "flowbody", id: `flowStep${i + 1}` }); box.append(sub); out.append(box);
    try {
      const r = await post(s.api, s.request);
      flowRender(s.api, r, sub);
      const it = r.interpretation, d = it ? (it[LANG === "en" ? "en" : "zh"] || it.zh) : null;
      mathInto(lis[i], `${tr(s.title)}：${d ? d.headline : tr("已完成")}`, { live: false });   // 结论里可能有 $...$ 公式
      lis[i].className = it ? it.level : "";
      result.steps.push({ title: s.title, ok: true, headline: d ? d.headline : "", level: it ? it.level : null, api: s.api, request: s.request });
    } catch (e) {
      sub.append(el("p", { class: "msg err" }, e.message));
      lis[i].textContent = `${tr(s.title)}：${tr("出错")}——${e.message}`; lis[i].className = "bad";
      result.steps.push({ title: s.title, ok: false, error: e.message, api: s.api, request: s.request });
    }
  }
  out.append(el("p", { class: "small" }, fEn()
    ? `Flow "${plan.name}", ${plan.steps.length} steps, run at ${new Date().toLocaleString()}. Each step can be recomputed on its own page to check it.`
    : `流程“${plan.name}”共 ${plan.steps.length} 步，${new Date().toLocaleString()} 运行。各步设置可在对应页面重算核对。`));
  FLOW_RESULT = result;
  const bad = result.steps.filter(x => !x.ok).length;
  btn.disabled = false; msg.className = bad ? "msg err" : "msg ok";
  msg.textContent = bad ? (fEn() ? `The flow finished; ${bad} step(s) failed, with the reason shown under each.` : `流程跑完了，其中 ${bad} 步出错，原因写在对应步骤里。`)
    : tr("流程跑完了。各步结果和智能解读在右边，可以整份加入报告。");
}
function FLOW_LAST() { return FLOW_RESULT; }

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
  FLOWS.push(f); flowSave(); flowPickList(); $("flowPick").value = "u:" + f.id; flowFields();
  msg.className = "msg ok"; msg.textContent = fEn() ? `Saved flow "${f.name}" with ${steps.length} steps.` : `已保存流程“${f.name}”，${steps.length} 步。`;
}
function flowDelete() {
  const { user } = flowCurrent();
  if (!user || !confirm(tr("删除这个保存的流程？"))) return;
  FLOWS = FLOWS.filter(f => f.id !== user.id); flowSave(); flowPickList(); flowFields();
}

function flowInit() {
  flowLoad(); flowPickList();
  datasetSelect($("flowDs"), () => flowFields());
  $("flowPick").addEventListener("change", () => { flowPickSample(true); flowFields({ reset: true }); });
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
