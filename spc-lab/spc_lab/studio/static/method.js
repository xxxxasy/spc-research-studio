"use strict";
// 方法论：定义新统计量（公式 / 代码 / 和 AI 对话），验证、保存到控制图库，接入 ARL₀ 校准与偏移扫描，生成“方法”章节；
// 上传方案文档得到模拟设计建议，并一键填到“模拟”页。
// 用法：页面里放 <div id="methodBox"></div>，调用 methodInit()（找到 #methodBox 时也会自己启动）。
// 依赖 common.js（$、el、post、busy、fail、table、figure、linePlot、color、goPage）；
// 与 sim.js 协作（METHODS、chartRow、syncForm、syncTargetDefault），不存在时跳过。
// 其他页面可调用 window.methodChartSpec(编号) 取得自定义统计量的控制图设置。

let METHOD_INITED = false, METHOD_LIST = [], METHOD_KIND = "formula", METHOD_EDIT_ID = null, METHOD_PLAN = null;

const METHOD_TEMPLATES = {
  formula: "param lam = 0.1   # 平滑系数 λ\ninit z = 0\nz = lam*x + (1-lam)*z_prev\nstat = abs(z)/sqrt(lam/(2-lam))",
  code: [
    "def init(n, p, params):",
    "    # 返回初始状态：每条路径一份（n 条路径同时模拟）",
    "    return {\"z\": np.zeros(n)}",
    "",
    "def statistic(x, state, params):",
    "    # x：单变量为长度 n 的数组（已标准化），多元为 n×p；返回 (统计量, 新状态)",
    "    lam = params[\"lam\"]",
    "    z = lam * x + (1 - lam) * state[\"z\"]",
    "    return np.abs(z) / np.sqrt(lam / (2 - lam)), {\"z\": z}",
  ].join("\n"),
};
const METHOD_FORMULA_HELP = "每行一个赋值，最后一行 stat = …。名字_prev 表示上一时刻的值；param 名字 = 默认值 声明参数，init 名字 = 初值 设初值（缺省 0）。" +
  "可用 x（当前观测）、t、p、pi；函数 abs sqrt exp log tanh sign square sum mean max min norm mahal white clip where；乘方用 **。" +
  "多元时 x 是向量：mahal(v) = vᵀΣ⁻¹v，white(v) = L⁻¹v，sum/mean/max/min(v) 对各变量汇总，x[0] 取第 1 个分量。";
const METHOD_CODE_HELP = "写一个 statistic(x, state, params) 函数（可选 init(n, p, params)），一次处理所有路径（向量化）。只提供 np 的常用函数、mahal、white；" +
  "不能 import、不能用 while、lambda、推导式、以下划线开头的名字或属性；单步超过 2 秒会中止。" +
  "这只是帮你及早发现写错的代码的便利检查，不是安全沙箱：请只运行你自己写的或读过的代码。";

function methodStyle() {
  if ($("method-style")) return;
  const s = el("style", { id: "method-style" });
  s.textContent = `
.method-tabs{display:flex;gap:6px;margin:4px 0 10px;flex-wrap:wrap}
.method-tabs button{border-radius:999px;padding:5px 14px}
.method-tabs button.on{background:var(--accent,#2f6f4f);color:#fff;border-color:transparent}
.method-text{width:100%;min-height:170px;font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:13px;line-height:1.5;tab-size:4;white-space:pre}
.method-params td input{width:100%;min-width:60px}
.method-params td:last-child{width:32px}
.method-errs{color:var(--bad,#b3261e);margin:6px 0;padding-left:18px}
.method-warns{color:#8a5a00;margin:6px 0;padding-left:18px}
.method-latex{font-family:ui-monospace,Menlo,Consolas,monospace;font-size:12px;background:#f6f8f6;border:1px solid #e3e8e4;border-radius:6px;padding:8px;white-space:pre-wrap;word-break:break-all}
.method-row{display:flex;gap:10px;flex-wrap:wrap;align-items:flex-end}
.method-row>div{flex:1;min-width:140px}
.method-actions{display:flex;gap:6px;flex-wrap:wrap;margin-top:8px}
.method-out textarea{width:100%;min-height:200px;font-family:ui-monospace,Menlo,Consolas,monospace;font-size:12px}
.method-tag{display:inline-block;font-size:12px;border-radius:999px;padding:1px 8px;margin:2px 4px 2px 0;background:#eef4f0;border:1px solid #d7e3da}
.method-list td .btn-small{margin:1px 2px}
.method-q{margin:4px 0;padding-left:18px}
.method-hidden{display:none}
`;
  document.head.append(s);
}

// ---------------------------------------------------------------- 小工具
function methodCopy(text, btn) {
  const done = () => { const t = btn.textContent; btn.textContent = "已复制"; setTimeout(() => { btn.textContent = t; }, 1200); };
  if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(text).then(done).catch(() => fallback());
  else fallback();
  function fallback() {
    const ta = el("textarea"); ta.value = text; document.body.append(ta); ta.select();
    try { document.execCommand("copy"); done(); } catch (e) { /* 浏览器不允许时让用户手动复制 */ }
    ta.remove();
  }
}
function methodField(label, input, id) {
  const d = el("div"); d.append(el("label", id ? { for: id } : {}, label), input); return d;
}
function methodSelect(id, opts, value) {
  const s = el("select", { id }); opts.forEach(([v, t]) => s.append(el("option", { value: v }, t))); s.value = value; return s;
}

// ---------------------------------------------------------------- 参数表
function methodParamRow(p = {}) {
  const tr = el("tr");
  const name = el("input", { type: "text", value: p.name || "", placeholder: "lam" });
  const dflt = el("input", { type: "number", step: "any", value: p.default ?? "" });
  const label = el("input", { type: "text", value: p.label || "", placeholder: "中文说明" });
  const del = el("button", { class: "x", title: "删除" }, "×");
  del.onclick = () => tr.remove();
  [name, dflt, label].forEach(i => { const td = el("td"); td.append(i); tr.append(td); });
  const td = el("td"); td.append(del); tr.append(td);
  tr.read = () => ({ name: name.value.trim(), default: dflt.value === "" ? "" : +dflt.value, label: label.value.trim() });
  $("methodParamBody").append(tr);
  return tr;
}
function methodReadParams() {
  return [...$("methodParamBody").children].map(r => r.read()).filter(p => p.name);
}
function methodSetParams(list) {
  $("methodParamBody").innerHTML = "";
  (list || []).forEach(p => methodParamRow(p));
}

function methodDefinition() {
  return {
    kind: METHOD_KIND === "ai" ? "formula" : METHOD_KIND,
    text: $("methodText").value, params: methodReadParams(), direction: $("methodDir").value,
    dim: +$("methodDim").value || 1, name: $("methodName").value.trim(), description: $("methodDesc").value.trim(),
  };
}

function methodSwitch(kind) {
  if (METHOD_KIND !== "ai" && kind !== "ai" && kind !== METHOD_KIND) {
    // 切换写法前记住各自的文字
    $("methodText").dataset[METHOD_KIND] = $("methodText").value;
    $("methodText").value = $("methodText").dataset[kind] ?? METHOD_TEMPLATES[kind];
  }
  METHOD_KIND = kind;
  document.querySelectorAll("#methodBox .method-tabs button").forEach(b => b.classList.toggle("on", b.dataset.kind === kind));
  $("methodEditor").classList.toggle("method-hidden", kind === "ai");
  $("methodAi").classList.toggle("method-hidden", kind !== "ai");
  $("methodHelp").textContent = kind === "code" ? METHOD_CODE_HELP : METHOD_FORMULA_HELP;
}

// ---------------------------------------------------------------- 验证
function methodRenderValidation(res, out) {
  out.innerHTML = "";
  if (res.errors && res.errors.length) {
    const ul = el("ul", { class: "method-errs" }); res.errors.forEach(e => ul.append(el("li", {}, e))); out.append(ul);
    if (res.missing_params && res.missing_params.length) {
      const b = el("button", { class: "btn-small" }, "把 " + res.missing_params.join("、") + " 加到参数表（再填默认值）");
      b.onclick = () => { res.missing_params.forEach(n => methodParamRow({ name: n, default: "" })); b.remove(); };
      out.append(b);
    }
    return;
  }
  out.append(el("p", { class: "msg ok" }, `试运行通过：${res.ic_summary.n} 条在控路径 × ${res.ic_summary.T} 步，用时 ${res.seconds} 秒。` +
    (res.needs_incontrol ? "（用到了在控协方差 Σ）" : "")));
  if (res.warnings && res.warnings.length) {
    const ul = el("ul", { class: "method-warns" }); res.warnings.forEach(w => ul.append(el("li", {}, w))); out.append(ul);
  }
  if (res.latex && res.latex.length) {
    out.append(el("div", { class: "small" }, "公式排版（LaTeX，可直接放进论文）："), el("div", { class: "method-latex" }, res.latex.join("\n")));
  }
  const ic = res.ic_summary, oc = res.oc_summary;
  out.append(table(["", "均值", "标准差", "中位数", "95% 分位", "99% 分位", "最大"], [
    ["在控（后半段）", ic.mean, ic.sd, ic.median, ic.q95, ic.q99, ic.max],
    [`偏移 ${oc.shift}σ 后`, oc.mean, oc.sd, oc.median, oc.q95, oc.q99, oc.max],
  ], { digits: 3 }));
  const pv = res.preview;
  if (pv && typeof linePlot === "function") {
    out.append(figure("在控路径上的统计量（预览）", linePlot(pv.ic, { height: 150, color: color(0) })));
    out.append(figure(`偏移 ${pv.shift}σ（从 τ=${pv.tau} 起）路径上的统计量（预览）`, linePlot(pv.oc, { tau: pv.tau, height: 150, color: color(1) })));
    out.append(el("p", { class: "small" }, "预览只是看统计量的形状；真正的控制限 h 要在“ARL₀ 校准与偏移扫描”里按目标 ARL₀ 校准。"));
  }
}

async function methodValidate() {
  const btn = $("methodValidateBtn"), msg = $("methodMsg");
  busy(btn, msg, "正在编译并试运行……");
  try {
    const res = await post("/api/method/validate", methodDefinition());
    btn.disabled = false; msg.textContent = "";
    if (res.params && res.ok) methodSetParams(res.params);
    methodRenderValidation(res, $("methodValOut"));
  } catch (e) { fail(btn, msg, e); }
}

async function methodSave() {
  const btn = $("methodSaveBtn"), msg = $("methodMsg");
  busy(btn, msg, "正在验证并保存……");
  try {
    const body = methodDefinition();
    if (METHOD_EDIT_ID) body.id = METHOD_EDIT_ID;
    const res = await post("/api/method/save", body);
    btn.disabled = false;
    METHOD_EDIT_ID = res.method.id;
    msg.className = "msg ok";
    msg.textContent = `已保存到控制图库：“${res.method.name}”。现在可以在“模拟”“多图对比”“偏移扫描”里选它。`;
    methodRenderValidation(res.validation, $("methodValOut"));
    METHOD_LIST = res.methods; methodRenderList();
    await methodRefreshSimMethods();
  } catch (e) { fail(btn, msg, e); }
}

// 让“模拟”页的控制图下拉框立刻出现新统计量
async function methodRefreshSimMethods() {
  try {
    const j = await getJSON("/api/methods");
    if (typeof METHODS !== "undefined") { METHODS.length = 0; j.methods.forEach(m => METHODS.push(m)); }
  } catch (e) { /* 取不到时下次打开页面再说 */ }
}

// ---------------------------------------------------------------- 已保存列表
async function methodLoadList() {
  try { const res = await post("/api/method/list", {}); METHOD_LIST = res.methods; methodRenderList(res.errors); }
  catch (e) { const b = $("methodList"); if (b) { b.innerHTML = ""; b.append(el("p", { class: "msg err" }, e.message)); } }
}

function methodRenderList(errors) {
  const box = $("methodList"); if (!box) return;
  box.innerHTML = "";
  (errors || []).forEach(e => box.append(el("p", { class: "msg err" }, "有一个保存的统计量载入失败：" + e)));
  if (!METHOD_LIST.length) { box.append(el("p", { class: "small" }, "还没有保存的统计量。写好公式或代码、验证通过后按“保存到控制图库”。")); return; }
  const rows = METHOD_LIST.map(m => {
    const ops = el("span");
    const mk = (label, fn, cls = "btn-small") => { const b = el("button", { class: cls }, label); b.onclick = () => fn(m, b); ops.append(b); };
    mk("编辑", methodEdit);
    mk("用它做 ARL 校准与扫描", methodToSweep);
    mk("生成方法章节", methodMethodsText);
    mk("删除", methodDelete);
    const params = (m.params || []).map(p => `${p.name}=${p.default}`).join(", ") || "—";
    return [m.name, m.kind === "code" ? "代码" : "公式", m.family === "multivariate" ? `多元（p=${m.dim}）` : "单变量",
            m.direction === "two_sided" ? "双侧" : "单侧上限", params, ops];
  });
  const t = table(["名称", "写法", "类型", "方向", "参数", "操作"], rows);
  t.classList.add("method-list");
  box.append(t);
}

function methodEdit(m) {
  METHOD_EDIT_ID = m.id;
  methodSwitch(m.kind);
  $("methodText").value = m.text; $("methodName").value = m.name; $("methodDesc").value = m.description || "";
  $("methodDir").value = m.direction; $("methodDim").value = m.dim || (m.family === "multivariate" ? 3 : 1);
  methodSetParams(m.params);
  $("methodMsg").className = "msg"; $("methodMsg").textContent = `正在编辑“${m.name}”，保存时会覆盖原来的版本。`;
  $("methodText").scrollIntoView({ behavior: "smooth", block: "center" });
}

async function methodDelete(m, btn) {
  if (!confirm(`删除“${m.name}”？删除后它不再出现在控制图库里（已完成的结果不受影响）。`)) return;
  btn.disabled = true;
  try {
    const res = await post("/api/method/delete", { id: m.id });
    if (METHOD_EDIT_ID === m.id) METHOD_EDIT_ID = null;
    METHOD_LIST = res.methods; methodRenderList();
    await methodRefreshSimMethods();
    if ($("charts")) [...$("charts").children].forEach(r => { try { const c = r.read(); if (c.method === m.id) r.remove(); } catch (e) { /* 忽略 */ } });
  } catch (e) { btn.disabled = false; alert(e.message); }
}

function methodChartSpec(id) {
  const m = METHOD_LIST.find(x => x.id === id);
  return m ? JSON.parse(JSON.stringify(m.chart_spec)) : null;
}
window.methodChartSpec = methodChartSpec;

async function methodToSweep(m) {
  await methodRefreshSimMethods();
  const spec = methodChartSpec(m.id);
  if (!spec) return;
  if ($("dim") && $("charts") && typeof chartRow === "function") {
    const mv = m.family === "multivariate", cur = +$("dim").value;
    let reset = false;
    if (mv && cur < 2) { $("dim").value = m.dim || 3; reset = true; }
    if (!mv && cur > 1) { $("dim").value = 1; reset = true; }
    if (reset) {
      $("dim").dispatchEvent(new Event("change"));
      $("charts").innerHTML = "";
      const baseline = mv ? [{ type: "library", method: "hotelling_t2", params: {} }, { type: "library", method: "mewma", params: {} }]
        : [{ type: "ewma", lambda: 0.1 }, { type: "cusum", k: 0.5 }];
      baseline.forEach(c => chartRow(c));
    }
    const has = [...$("charts").children].some(r => { try { return r.read().method === m.id; } catch (e) { return false; } });
    if (!has) chartRow(spec);
    if (typeof syncForm === "function") syncForm();
  }
  if (typeof sweepDefaultTarget === "function") sweepDefaultTarget();
  if (typeof goPage === "function") goPage("sweep");
  if (typeof sweepSummary === "function") sweepSummary();
}

async function methodMethodsText(m, btn) {
  const out = $("methodTextOut"); out.innerHTML = "";
  btn.disabled = true;
  try {
    const res = await post("/api/method/methods_text", { id: m.id });
    btn.disabled = false;
    out.append(el("h3", {}, `“${m.name}”的方法章节草稿`));
    out.append(el("p", { class: "small" }, `控制限一段按目标 ARL₀ = ${res.target_arl0} 的蒙特卡洛校准来写；做完校准后把 h 和验证结果填进去。草稿会在“报告与项目”页继续完善。`));
    for (const [lang, label] of [["zh", "中文"], ["en", "English"]]) {
      const ta = el("textarea", { readonly: "readonly" }); ta.value = res[lang];
      const cp = el("button", { class: "btn-small" }, "复制" + label);
      cp.onclick = () => methodCopy(res[lang], cp);
      const d = el("div", { class: "method-out" }); d.append(el("div", { class: "small" }, label), ta, cp);
      out.append(d);
    }
    out.scrollIntoView({ behavior: "smooth", block: "start" });
  } catch (e) { btn.disabled = false; out.append(el("p", { class: "msg err" }, e.message)); }
}

// ---------------------------------------------------------------- 和 AI 对话
async function methodAiDraft() {
  const btn = $("methodAiBtn"), msg = $("methodAiMsg"), out = $("methodAiOut");
  busy(btn, msg, "AI 正在起草，并在本机试运行（不通过会自动让 AI 修改，最多 3 次）……");
  out.innerHTML = "";
  try {
    const res = await post("/api/method/ai_draft", { description: $("methodAiDesc").value, dim: +$("methodDim").value || 1, kind: $("methodAiKind").value });
    btn.disabled = false; msg.textContent = res.note || `试运行通过（AI 共写了 ${res.attempts.length} 版）。请检查后再采用。`;
    msg.className = res.note ? "msg err" : "msg ok";
    const d = res.draft;
    out.append(el("h3", {}, d.name + (d.kind === "code" ? "（代码）" : "（公式）")));
    if (d.description) out.append(el("p", {}, d.description));
    out.append(el("div", { class: "method-latex" }, d.text));
    if ((d.params || []).length) out.append(el("p", { class: "small" }, "参数：" + d.params.map(p => `${p.name} = ${p.default}（${p.label || ""}）`).join("；")));
    if (res.explanation) { out.append(el("div", { class: "small" }, "AI 的说明：")); out.append(el("div", { class: "method-latex" }, res.explanation)); }
    if (res.questions.length) {
      out.append(el("div", { class: "small" }, "AI 希望你确认的细节（改好描述后可以再起草一次）："));
      const ul = el("ul", { class: "method-q" }); res.questions.forEach(q => ul.append(el("li", {}, q))); out.append(ul);
    }
    const use = el("button", { class: "primary" }, "采用这个草稿（到编辑区检查后再保存）");
    use.onclick = () => {
      METHOD_EDIT_ID = null;
      methodSwitch(d.kind);
      $("methodText").value = d.text;
      $("methodName").value = d.name; $("methodDesc").value = d.description || ""; $("methodDir").value = d.direction;
      methodSetParams(Array.isArray(d.params) ? d.params : Object.entries(d.params || {}).map(([name, v]) => ({ name, default: v })));
      $("methodValOut").innerHTML = "";
      if (res.validation) methodRenderValidation(res.validation, $("methodValOut"));
    };
    out.append(el("div", { class: "method-actions" })); out.lastChild.append(use);
  } catch (e) { fail(btn, msg, e); }
}

// ---------------------------------------------------------------- 方案文档 → 模拟设计
async function methodPlanFile(file) {
  const msg = $("methodPlanMsg");
  if (!file) return;
  if (!/\.(txt|md|markdown)$/i.test(file.name)) {
    msg.className = "msg err";
    msg.textContent = "暂不支持直接读取 PDF / Word：请另存为 .txt 或 .md，或把文字复制粘贴到下面的文本框。";
    return;
  }
  if (file.size > 2 * 1024 * 1024) { msg.className = "msg err"; msg.textContent = "文件超过 2 MB，请只保留方案正文。"; return; }
  $("methodPlanText").value = await file.text();
  $("methodPlanText").dataset.filename = file.name;
  msg.className = "msg"; msg.textContent = `已读入 ${file.name}（只在本机读取）。`;
}

async function methodPlan() {
  const btn = $("methodPlanBtn"), msg = $("methodPlanMsg"), out = $("methodPlanOut");
  const useAi = $("methodPlanAi").checked;
  busy(btn, msg, useAi ? "正在按规则抽取，并请你配置的 AI 细化……" : "正在按规则抽取……");
  out.innerHTML = "";
  try {
    const res = await post("/api/method/plan_upload", { text: $("methodPlanText").value, use_ai: useAi, filename: $("methodPlanText").dataset.filename || "" });
    btn.disabled = false; msg.textContent = "";
    METHOD_PLAN = res.design;
    if (res.detected.length) {
      const p = el("p", { class: "small" }, "识别到：");
      res.detected.forEach(d => p.append(el("span", { class: "method-tag", title: d.note }, d.note.split(" → ")[0])));
      out.append(p);
    } else out.append(el("p", { class: "small" }, "没有识别到特别的关键词，给出常用的单变量设计。"));
    if (res.ai && res.ai.summary) { out.append(el("div", { class: "small" }, "AI 的概括：")); out.append(el("div", { class: "method-latex" }, res.ai.summary)); }
    if (res.ai && res.ai.truncated) out.append(el("p", { class: "small" }, "方案较长，只把前 12000 字交给了 AI。"));
    out.append(table(["项目", "建议", "依据"], res.table));
    res.notes.forEach(n => out.append(el("p", { class: "small" }, "提示：" + n)));
    const apply = el("button", { class: "primary" }, "应用到“模拟”页");
    apply.onclick = () => methodApplyDesign(METHOD_PLAN);
    const act = el("div", { class: "method-actions" }); act.append(apply); out.append(act);
  } catch (e) { fail(btn, msg, e); }
}

function methodApplyDesign(d) {
  if (!d || !$("model")) { alert("找不到“模拟”页，无法应用。"); return; }
  const set = (id, v) => { if ($(id) && v !== undefined && v !== null) $(id).value = v; };
  const p = d.process, f = d.fault;
  set("model", p.model); set("phi", p.phi); set("noise", p.noise); set("df", p.df); set("gamma_shape", p.gamma_shape);
  set("dim", p.dim); set("corr", p.corr); set("corr_type", p.corr_type); set("shift_dir", p.shift_dir);
  set("ftype", f.type); set("tau", f.tau); set("drift_period", f.drift_period);
  set("deltas", (d.deltas || []).join(", ")); set("seed", d.seed);
  ["model", "noise", "dim", "ftype"].forEach(id => { if ($(id)) $(id).dispatchEvent(new Event("change")); });
  if (f.vars) { const inp = document.querySelector('#faultExtra [data-fkey="vars"]'); if (inp) inp.value = f.vars.map(v => v + 1).join(", "); }
  if ($("target")) { $("target").value = d.target_arl0; $("target").dataset.touched = "1"; }
  if ($("swTarget")) { $("swTarget").value = d.target_arl0; $("swTarget").dataset.touched = "1"; }
  if ($("charts") && typeof chartRow === "function") { $("charts").innerHTML = ""; d.charts.forEach(c => chartRow(c)); }
  if (typeof syncForm === "function") syncForm();
  if (typeof goPage === "function") goPage("sim");
}

// ---------------------------------------------------------------- 页面
function methodInit() {
  const box = $("methodBox");
  if (!box || METHOD_INITED) return;
  METHOD_INITED = true;
  methodStyle();
  box.innerHTML = "";

  // 1. 定义统计量
  const p1 = el("div", { class: "panel" });
  p1.append(el("h2", {}, "定义新统计量"));
  const tabs = el("div", { class: "method-tabs" });
  [["formula", "公式"], ["code", "代码"], ["ai", "和 AI 对话"]].forEach(([k, t]) => {
    const b = el("button", { "data-kind": k }, t); b.onclick = () => methodSwitch(k); tabs.append(b);
  });
  p1.append(tabs);

  const row = el("div", { class: "method-row" });
  row.append(methodField("名称", el("input", { id: "methodName", type: "text", value: "我的统计量", maxlength: "60" }), "methodName"),
    methodField("变量个数 p（1 = 单变量）", el("input", { id: "methodDim", type: "number", min: "1", max: "20", step: "1", value: "1" }), "methodDim"),
    methodField("报警方向", methodSelect("methodDir", [["upper", "单侧上限：S_t > h"], ["two_sided", "双侧：|S_t| > h"]], "upper"), "methodDir"));
  p1.append(row);
  p1.append(methodField("一句话说明（检测什么变化，写进图库和方法章节）", el("input", { id: "methodDesc", type: "text", maxlength: "600", placeholder: "例如：对小幅均值偏移更敏感的加权统计量" }), "methodDesc"));

  // 编辑区（公式 / 代码）
  const ed = el("div", { id: "methodEditor" });
  ed.append(el("p", { class: "small", id: "methodHelp" }));
  const ta = el("textarea", { id: "methodText", class: "method-text", spellcheck: "false" });
  ta.value = METHOD_TEMPLATES.formula;
  ta.addEventListener("keydown", e => {  // Tab 键插入 4 个空格（写代码方便）
    if (e.key === "Tab" && !e.shiftKey) { e.preventDefault(); const s = ta.selectionStart; ta.setRangeText("    ", s, ta.selectionEnd, "end"); }
  });
  ed.append(ta);
  ed.append(el("h3", {}, "参数"));
  const pt = el("table", { class: "method-params" }), hr = el("tr");
  ["参数名", "默认值", "说明", ""].forEach(h => hr.append(el("th", { class: "left" }, h)));
  pt.append(hr);
  const body = el("tbody", { id: "methodParamBody" }); pt.append(body);
  ed.append(pt);
  const addP = el("button", { class: "btn-small" }, "+ 添加参数");
  addP.onclick = () => methodParamRow({});
  ed.append(addP);
  ed.append(el("p", { class: "small" }, "公式里用 param 声明的参数会自动出现在参数表；参数表里的默认值优先。"));
  const act = el("div", { class: "method-actions" });
  const vb = el("button", { id: "methodValidateBtn" }, "验证（试运行）");
  vb.onclick = methodValidate;
  const sb = el("button", { id: "methodSaveBtn", class: "primary" }, "保存到控制图库");
  sb.onclick = methodSave;
  const nb = el("button", { class: "btn-small" }, "新建");
  nb.onclick = () => {
    METHOD_EDIT_ID = null; $("methodText").value = METHOD_TEMPLATES[METHOD_KIND] || METHOD_TEMPLATES.formula;
    $("methodName").value = "我的统计量"; $("methodDesc").value = ""; methodSetParams([]); $("methodValOut").innerHTML = "";
    $("methodMsg").className = "msg"; $("methodMsg").textContent = "";
  };
  act.append(vb, sb, nb);
  ed.append(act, el("div", { id: "methodMsg", class: "msg" }), el("div", { id: "methodValOut" }));
  p1.append(ed);

  // AI 对话
  const ai = el("div", { id: "methodAi", class: "method-hidden" });
  ai.append(el("p", { class: "small" }, "用中文描述你的想法（单侧还是双侧、参数个数和范围、分布假设、子组还是单值），AI 会写成公式或代码，并在本机试运行；" +
    "不通过时自动把错误交给 AI 修改，最多 3 次。只使用你在“AI 助手”页配置的密钥，只发送这段描述。草稿要你确认后才会用。"));
  const ad = el("textarea", { id: "methodAiDesc", class: "method-text", style: "min-height:110px;white-space:pre-wrap", placeholder: "例如：我想把 EWMA 的平滑系数改成随残差大小自适应：残差小时用 0.05，残差大时逐渐增大到 0.5。双侧检测。" });
  ai.append(ad);
  const ar = el("div", { class: "method-row" });
  ar.append(methodField("写法", methodSelect("methodAiKind", [["auto", "AI 自己选"], ["formula", "公式"], ["code", "代码"]], "auto"), "methodAiKind"));
  ai.append(ar);
  const ab = el("button", { id: "methodAiBtn", class: "primary" }, "让 AI 起草");
  ab.onclick = methodAiDraft;
  const aa = el("div", { class: "method-actions" }); aa.append(ab);
  ai.append(aa, el("div", { id: "methodAiMsg", class: "msg" }), el("div", { id: "methodAiOut" }));
  p1.append(ai);
  box.append(p1);

  // 2. 已保存的统计量
  const p2 = el("div", { class: "panel" });
  p2.append(el("h2", {}, "我的控制图库（自定义统计量）"));
  p2.append(el("p", { class: "small" }, "保存后它和 EWMA、MEWMA 等内置图用同一接口：可在“模拟”“多图对比”“ARL₀ 校准与偏移扫描”里选择，用同一套方法校准到目标 ARL₀ 后公平比较。"));
  p2.append(el("div", { id: "methodList" }), el("div", { id: "methodTextOut" }));
  box.append(p2);

  // 3. 上传方案文档
  const p3 = el("div", { class: "panel" });
  p3.append(el("h2", {}, "上传方案文档 → 模拟设计建议"));
  p3.append(el("p", { class: "small" }, "上传本地写好的研究思路（.txt / .md；PDF、Word 请先另存为文本或直接粘贴）。控制台先按关键词抽取研究对象、故障、对比方法和指标，" +
    "给出一份模拟设计建议，你确认后一键填到“模拟”页。文档只在本机读取；只有勾选“让 AI 细化”时才把这段文字发给你自己配置的 AI 接口。"));
  const fi = el("input", { type: "file", id: "methodPlanFile", accept: ".txt,.md,.markdown,text/plain,text/markdown" });
  fi.onchange = () => methodPlanFile(fi.files[0]);
  p3.append(methodField("选择文件", fi, "methodPlanFile"));
  const pta = el("textarea", { id: "methodPlanText", class: "method-text", style: "min-height:120px;white-space:pre-wrap", placeholder: "或把方案文字粘贴到这里……" });
  pta.addEventListener("input", () => { delete pta.dataset.filename; });
  p3.append(pta);
  const aiL = el("label", { style: "display:flex;gap:6px;align-items:center;margin:6px 0" });
  const aiC = el("input", { type: "checkbox", id: "methodPlanAi", style: "width:auto" });
  aiL.append(aiC, document.createTextNode("让 AI 细化（需要先在“AI 助手”页配置密钥）"));
  p3.append(aiL);
  const pb = el("button", { id: "methodPlanBtn", class: "primary" }, "生成模拟设计建议");
  pb.onclick = methodPlan;
  const pa = el("div", { class: "method-actions" }); pa.append(pb);
  p3.append(pa, el("div", { id: "methodPlanMsg", class: "msg" }), el("div", { id: "methodPlanOut" }));
  box.append(p3);

  methodSwitch("formula");
  methodLoadList();
}
window.methodInit = methodInit;

(function methodAuto() {
  const auto = () => { if (!METHOD_INITED && document.getElementById("methodBox")) methodInit(); };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", auto); else auto();
  document.addEventListener("pageshown", e => { if (e.detail && e.detail.name === "method") auto(); });
})();
