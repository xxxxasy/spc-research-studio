"use strict";
// 结果区的“新 / 旧 / 计算中 / 这次没算成”状态（所有出结果的页面共用一套）。
//
// 规则：
//   · 左侧设置里任何输入一改，右侧已有的结果立刻变灰并标“旧结果：参数已改，尚未重算”（不管开没开自动重算）；
//   · 点了计算按钮、正在算的时候标“计算中”；
//   · 只有这次计算成功并画出新结果，才去掉旧结果标记；这次失败或输入不合法时，继续标旧：
//     “这是上一次输入的结果（这次输入有误，没有重算）”；
//   · 结果是旧的或正在算时，“加入报告”“加入分析记录”按钮不可点（addToReport / addAnalysisLog 也会拒绝）；
//   · 结果上方写明这份结果用的数据集、列和关键参数；
//   · 报错尽量贴着对应的输入框显示，输入一改就清掉红字。
//
// 页面不需要改动大多数代码：common.js 的 busy() / fail() 会通知这里；计算按钮从“不可点”恢复成“可点”且这次没有调用
// fail() 时，就当作成功。页面没有用 busy() 时，可以直接调用 ResultState.begin / done / failed。
// 依赖 common.js 的 $、el。对外：window.ResultState。

// 后端报错带的字段名 → 页面上输入框的 id（g2-05）。后端字段名和框 id 对不上（L ↔ ccLw、size ↔ ccN）时查这张表；
// 同一个字段名在不同页面对应不同的框，列在一起，只在出错的那一块里找、并且只找看得见的框。
// 表里没有的按 rsFieldMatch 的规则自动对：框 id 去掉页面前缀（cc、nn、mlcc……）后和字段名相同、互为前缀（lam ↔ Lambda、
// length ↔ Len、holdout ↔ Hold）或等于字段名的第一段（ref_rows ↔ Ref、max_order ↔ Max）。
const RS_FIELD_IDS = {
  L: ["ccLw"], lam: ["ccLam"], lambda: ["ccLambda", "anLam"], size: ["ccSize", "ccN", "anSubSize"], auto_exclude: ["ccAutoRounds"],
  size_column: ["ccNCol"], count_column: ["ccCount"], other_after: ["ccOther"], column: ["ccCol", "anCol", "fcCol", "msaGy", "msaAy", "msaLy", "msaOy", "msaTy"],
  columns: ["ccCols", "mlccCols", "msaCols", "nnCols", "anCols", "alCols", "cmpCols"], dataset: ["ccDs", "mlccDs", "nnDs", "alDs", "fcDs", "msaDs", "flowDs", "cmpDs", "anDs"],
  length: ["nnLen", "xplLen", "simLen"], target_arl0: ["cmpTarget", "nnTarget", "swTarget", "mlccArl0", "alArl0", "target", "vsiTarget"],
  arl0: ["alArl0", "xplArl0", "mlccArl0"], n_paths: ["mlccPaths"], holdout: ["mlccHold"], train_frac: ["nnFrac"], weight_decay: ["nnWd"],
  part: ["msaGpart", "msaLpart", "ccPart"], operator: ["msaGop"], reference: ["msaLref", "msaOref"], tolerance: ["msaGtol", "msaOtol"],
  process_sd: ["msaGsd"], process_var: ["msaLpv"], n_components: ["msaNc"], var_target: ["msaVar"], k: ["ccK", "msaGk", "anK1"], k_pct: ["msaOk"],
  lsl: ["msaOlsl"], usl: ["msaOusl"], resolution: ["msaOres"], width: ["msaOw"], conf: ["msaTconf"], sample: ["msaTs"], standard: ["msaTstd"],
  ref_rows: ["alRef"], max_order: ["fcMax"], rel_tol: ["swTol"], tolerance_pct: ["reproTol", "reproTol2"], n_sim: ["vsiSim"],
  m: ["p1m"], n: ["p1n", "anN1"], eps: ["p1eps"], p: ["p1p"], budget: ["optBudget", "reproBudget", "nnBudget"], n_max: ["optNmax"],
  phase1: ["ccPhase1", "mlccPhase1", "nnPhase1", "cmpPhase1", "xplPhase1"], dim: ["methodDim", "xplDim", "dim"],
  ci_bound: ["anCapBound"], column2: ["anCol2"], equal_var: ["anEq"], coldstart: ["xplSlCold"], m_confirm: ["xplSlConfirm"],
  trend: ["fcTrend"], trend_hw: ["fcHwTrend"], formula_tex: ["methodTex"], alpha_int: ["msaGint"], appraiser: ["msaTa"],
  factors: ["msaAf"], interactions: ["msaAint"], ordinal: ["msaTord"],
};
function rsFieldMatch(field, ids) {
  // ids：这一块里看得见的输入框 id（按页面上的先后）；返回最合适的一个，没有就返回 null
  if (!field) return null;
  const f = String(field);
  if (ids.includes(f)) return f;                                   // 前端自己查出的错误直接给框 id
  const tab = RS_FIELD_IDS[f];
  if (tab) { const hit = tab.find(i => ids.includes(i)); if (hit) return hit; }
  const norm = (x) => String(x || "").toLowerCase().replace(/_/g, "");
  const k = norm(f);
  if (!k) return null;
  // 原来的规则：id 以字段名结尾、而且在大小写分界处（ccLam ↔ lam、ccRowFrom ↔ row_from、ccR1_k ↔ R1_k）
  const suf = ids.find(id => {
    const flat = id.replace(/_/g, ""), low = flat.toLowerCase();
    if (!low.endsWith(k)) return false;
    const c = flat.charAt(flat.length - k.length);
    return low.length === k.length || c !== c.toLowerCase();
  });
  if (suf) return suf;
  const tok = norm(f.split("_")[0]);
  let best = null, bestScore = Infinity;
  ids.forEach(id => {
    const m = id.match(/^[a-z0-9]+(?=[A-Z])/);
    if (!m) return;
    const rest = norm(id.slice(m[0].length));
    let ok = rest === k || rest === tok || (rest.length >= 3 && k.startsWith(rest)) || (k.length >= 3 && rest.startsWith(k));
    if (!ok) return;
    const score = Math.abs(rest.length - k.length);
    if (score < bestScore) { best = id; bestScore = score; }
  });
  return best;
}

const ResultState = (() => {
  const en = () => typeof LANG !== "undefined" && LANG === "en";
  const tx = (zh, e) => (en() ? e : zh);
  const S = {
    stale: ["旧结果：参数已改，尚未重算。", "Old result: the settings have changed and it has not been recalculated."],
    busy: ["计算中……下面仍是上一次的结果。", "Calculating… the result below is still the previous one."],
    failed: ["这是上一次输入的结果（这次输入有误，没有重算）。改正输入后再算。",
             "This is the result of the previous input (this input is invalid, so nothing was recalculated). Correct the input and run again."],
    rerun: ["点这里重算", "Recalculate"],
    ctx: ["本结果：", "This result: "],
    blocked: ["结果是旧的或正在计算，不能加入", "The result is out of date or still calculating"],
    blockedExport: ["结果是旧的或正在计算：先重算，再导出", "The result is out of date or still calculating: recalculate before exporting"],
  };
  const t = (k) => tx(S[k][0], S[k][1]);

  // ---------------------------------------------------------------- 各页的结果区
  // out：结果容器；btns：会产生这份结果的按钮；forms：哪些区域里的输入算“这份结果的设置”（不写时按页面布局自动找）；
  // also：结果容器以外、也要一起变灰的元素；head：结果标题里写的数据集、列和关键参数（计算开始时读取）。
  const opt = (id) => {
    const s = $(id); if (!s) return "";
    const o = (s.selectedOptions && s.selectedOptions[0]) || (s.options ? [...s.options].find(x => x.value === s.value) : null);
    return o ? o.textContent.trim() : String(s.value || "");
  };
  const dsName = (id) => opt(id).replace(/[（(]\d+\s*行[）)]$/, "").replace(/\(\d+ rows\)$/, "").trim();
  const val = (id) => { const e = $(id); return e ? String(e.value || "").trim() : ""; };
  // 列名之间：中文用顿号，英文用逗号加空格（漏译清单第 5 条：英文界面里 “This result” 一行露出顿号）
  const LIST = () => tx("、", ", ");
  const multi = (id) => { const s = $(id); return s ? [...s.selectedOptions].map(o => o.value).join(LIST()) : ""; };
  const join = (parts) => parts.filter(Boolean).join(" · ");
  const vis = (id) => { const e = $(id); if (!e) return false; for (let n = e; n && n.nodeType === 1; n = n.parentNode) if (n.classList.contains("hidden")) return false; return true; };
  const UNITS = [
    { key: "cc", page: "cc", out: "ccOut", btns: ["ccRun"],
      head: () => join([dsName("ccDs"), vis("ccColsBox") ? multi("ccCols") : val("ccCol"), opt("ccChart")]) },
    { key: "analysis", page: "analysis", out: "anOut", btns: ["anRun"],
      head: () => {
        const kind = val("anKind"), what = kind === "test" ? opt("anTest") : opt("anKind");
        const spec = vis("anSpecRow") ? [val("anLsl") !== "" ? "LSL = " + val("anLsl") : "", val("anUsl") !== "" ? "USL = " + val("anUsl") : ""].filter(Boolean).join(tx("，", ", ")) : "";
        return join([dsName("anDs"), vis("anColBox") ? val("anCol") : "", what, spec]);
      }, headSkip: ["dataset", "column"] },   // 第 2 列、分组列、多选的各列从请求里补（reqHead）
    { key: "msa", page: "msa", out: "msaOut", btns: ["msaRun"], head: () => join([dsName("msaDs"), opt("msaKind")]), headSkip: ["dataset"] },
    { key: "forecast", page: "forecast", out: "fcOut", btns: ["fcRun"],
      head: () => join([dsName("fcDs"), val("fcCol"), opt("fcModel"), tx("预测 ", "horizon ") + val("fcH") + tx(" 期", ""),
                        vis("fcLevelBox") ? tx("区间水平 ", "level ") + val("fcLevel") : ""]) },
    // “下载对比表 CSV”在结果区外面：一起变灰、旧结果时不可点；本结果写明数据集和列（来自请求，见 reqHead）
    { key: "cmp", page: "cmp", out: "cmpOut", btns: ["cmpRun"], forms: [null, "simSettings"], also: ["cmpCsv"], head: () => opt("cmpMode"), headSkip: [] },
    { key: "opt", page: "opt", out: "optOut", btns: ["optRun"], head: () => opt("optProblem"), headSkip: [] },
    { key: "alarm", page: "alarm", out: "alOut", btns: ["alRun"],
      head: () => join([dsName("alDs"), multi("alCols"), tx("参考 ", "reference ") + val("alRef") + tx(" 行", " rows"), opt("alMethod")]) },
    // “下载这条数据（CSV）”在结果区外面：一起变灰、旧结果时不可点
    { key: "path", page: "sim", out: "pathOut", btns: ["runPath"], forms: [null, "simSettings"], also: ["csv"] },
    { key: "arl", page: "sim", out: "arlOut", btns: ["runArl", "runP1Size"], forms: [null, "simSettings"] },
    // VSI 只用共享设置里的随机种子：改种子也让 VSI 结果标旧（其余共享设置和 VSI 无关）
    { key: "vsi", page: "sim", out: "vsiOut", btns: ["runVsi"], forms: ["vsiPanel", "seed"] },
    { key: "sweep", page: "sweep", out: "swOut", btns: ["swRun"], forms: [null, "simSettings"] },
    { key: "mlcc", page: "cc", out: "mlccOut", btns: ["mlccRun"], head: () => join([dsName("mlccDs"), multi("mlccCols"), opt("mlccMethod")]) },
    { key: "xplCheck", page: "explain", out: "xplCheckOut", btns: ["xplCheckBtn"], forms: ["xplCheckPanel"] },
    { key: "xplDec", page: "explain", out: "xplDecOut", btns: ["xplDecBtn"], headSkip: [], head: () => join([opt("xplSource"), opt("xplMethod")]), forms: ["xplDecPanel", "xplCheckPanel", "xplDataPanel"] },
    { key: "xplModel", page: "explain", out: "xplModelOut", btns: ["xplModelBtn"], forms: ["xplModelPanel", "xplCheckPanel", "xplDataPanel"] },
    { key: "xplSl", page: "explain", out: "xplSlOut", btns: ["xplSlBtn"], forms: ["xplSlPanel", "xplCheckPanel", "xplDataPanel"] },
    // 神经网络：结构和训练数据来源（nnarch.js nnResultHead，训练完成时取），数据集名已写在里面，其余从请求补（g2 H065）
    { key: "nn", page: "nn", out: "nnResult", btns: ["nnTrainBtn"], headSkip: ["dataset"], headAt: "done", head: () => (typeof nnResultHead === "function" ? nnResultHead() : "") },
    // 因果数据集页：方程改了（或解析失败、方程有环）时，图、生成顺序、相关预览一起标旧
    { key: "causal", page: "causal", out: "causalGraph", btns: ["causalParse"], forms: ["causalLeft"], also: ["causalOrder", "causalPreview", "causalWarn"],
      head: () => join([val("causalTpl") ? opt("causalTpl") : "", "n = " + val("causalN"), tx("种子 ", "seed ") + val("causalSeed")]) },
    // 文献知识库的本地问答：问题改了，旧回答标旧
    { key: "kbqa", page: "knowledge", out: "kbAskOut", btns: ["kbAskBtn"], forms: ["kbQuestion"], also: ["kbAskAi"],
      head: () => tx("问题：", "Question: ") + val("kbQuestion").slice(0, 60) },
    { key: "cases", page: "cases", out: "caseChartOut", btns: ["csRerun"], forms: [".cs-settings"], also: [".cs-steps"],
      // 标题在计算完成后按这次的计划（后端回传的 plan）写：开始时 CS.plan 还是上一次的，设置面板也可能是上一份数据的
      head: () => join([CASE_HEAD()]), headAt: "done", reqHead: false },
    // 方法设计页：“试运行通过”和统计量分布表跟着代码框、参数表、变量个数、报警方向走；保存（会重新试运行）也算这份结果
    { key: "methodVal", page: "method", out: "methodValOut", btns: ["methodValidateBtn", "methodSaveBtn", "methodSaveSweepBtn"],
      forms: ["methodCodeBox", "methodParamBody", "methodDim", "methodDir"] },
    // AI 草稿：一句话说明或给 AI 的说明改了，草稿标旧
    { key: "methodAi", page: "method", out: "methodAiOut", btns: ["methodAiGenBtn"], forms: ["methodDesc", "methodNotes"] },
    // 复现论文：提取结果（表格里的数字、图名、偏移）改了，下面的结果、对比和导出标旧（reproDirty 里调用 stale）
    { key: "repro", page: "method", out: "reproResults", btns: ["reproRunBtn"], forms: [] },
    // 已保存统计量的方法章节草稿：重新保存（统计量改了）后标旧
    { key: "methodText", page: "method", out: "methodTextOut", btns: [], forms: [] },
    // 一键流程：换流程、换数据集、改字段后，右边上一次流程的全部图表标旧，“加入报告”不可点
    { key: "flow", page: "flow", out: "flowOut", btns: ["flowRun"], head: () => join([opt("flowPick"), dsName("flowDs")]), reqHead: false },
    // 只有报错、没有结果区的表单：报错贴着输入框显示，改了输入就清掉
    { key: "datagen", page: "data", out: null, btns: ["simDs"], forms: ["dpSim", "simSettings"] },
  ];
  // 从这份结果自己的请求生成“本结果：”后半段（数据集、所有用到的列、阶段 / 子组设置和关键参数）。
  // skip：页面自己的 head 已经写了的项（例如数据集、数据列），不重复。
  const REQ_COLS = [["column2", ["第 2 列", "2nd column"]], ["by", ["分组 / 子组列", "by"]], ["part", ["零件 / 品种列", "part"]],
    ["operator", ["操作员列", "operator"]], ["appraiser", ["检验员列", "appraiser"]], ["sample", ["样品列", "sample"]],
    ["reference", ["参考值列", "reference"]], ["standard", ["标准值列", "standard"]], ["label", ["标签列", "label"]],
    ["size_column", ["样本量列", "size column"]], ["count_column", ["频数列", "count column"]], ["cause_column", ["故障变量列", "cause column"]]];
  const REQ_NUMS = [["size", ["子组大小", "subgroup size"]], ["phase1", ["第一阶段", "Phase I"]], ["ref_rows", ["参考行数", "reference rows"]],
    ["mu", ["μ", "μ"]], ["sigma", ["σ", "σ"]], ["p0", ["p₀", "p₀"]], ["theta0", ["θ₀", "θ₀"]], ["lam", ["λ", "λ"]], ["L", ["L", "L"]],
    ["k", ["k", "k"]], ["h", ["h", "h"]], ["alpha", ["α", "α"]], ["target_arl0", ["目标 ARL₀", "target ARL₀"]], ["arl0", ["目标 ARL₀", "target ARL₀"]],
    ["length", ["长度", "length"]], ["seed", ["种子", "seed"]], ["tolerance", ["公差", "tolerance"]], ["window", ["窗口", "window"]]];
  function reqHead(req, skip = []) {
    if (!req || typeof req !== "object") return "";
    if (req.data && typeof req.data === "object" && !Array.isArray(req.data)) req = { ...req.data, ...req, data: undefined };   // 可解释性页：数据来源在 data 里
    const parts = [], sk = new Set(skip);
    if (req.dataset && !sk.has("dataset") && typeof DATASETS !== "undefined") {
      const d = (DATASETS || []).find(x => x.id === req.dataset); if (d) parts.push(d.name);
    }
    if (!sk.has("columns")) {
      const cols = [sk.has("column") ? null : req.column, ...(Array.isArray(req.columns) ? req.columns : [])].filter(Boolean);
      if (cols.length) parts.push(cols.join(LIST()));
    }
    REQ_COLS.forEach(([k, n]) => { if (req[k] && typeof req[k] === "string" && !sk.has(k)) parts.push(tx(n[0], n[1]) + " " + req[k]); });
    if (req.process && typeof req.process === "object" && !sk.has("process")) {
      const p = req.process;
      parts.push((p.dim > 1 ? tx(`${p.dim} 维`, `${p.dim}-variable`) : tx("单变量", "univariate")) + (p.model === "ar1" ? ` AR(1) φ=${p.phi}` : "") + (p.noise && p.noise !== "normal" ? " · " + p.noise : ""));
    }
    if (Array.isArray(req.charts) && !sk.has("charts")) parts.push(tx(`${req.charts.length} 个控制图`, `${req.charts.length} chart(s)`));
    if (req.fault && typeof req.fault === "object" && !sk.has("fault")) {
      const f = req.fault, d = Array.isArray(f.deltas) ? f.deltas.join(", ") : f.delta;
      if (f.type && f.type !== "none") parts.push(tx("故障：", "fault: ") + (typeof faultLabel === "function" ? faultLabel(f.type) : f.type) + (d !== undefined && d !== null && d !== "" ? ` δ=${d}` : "") + (f.tau ? ` τ=${f.tau}` : ""));
    }
    if (req.limits_from === "known" && !sk.has("limits_from")) parts.push(tx("控制限来自给定参数", "limits from given parameters"));
    REQ_NUMS.forEach(([k, n]) => { const v = req[k]; if ((typeof v === "number" || (typeof v === "string" && v !== "" && v.length < 20)) && !sk.has(k)) parts.push(`${tx(n[0], n[1])} = ${v}`); });
    return parts.slice(0, 12).join(" · ");
  }
  function CASE_HEAD() {
    const c = typeof CS !== "undefined" && CS && CS.plan ? CS.plan : null;
    if (!c) return "";
    const r = typeof CS !== "undefined" && CS ? CS.last : null;
    const cn = r && r.result && r.result.chart_name ? (en() ? r.result.chart_name.en : r.result.chart_name.zh) : (c.chart || "");
    return [c.dataset_name, c.column, c.by ? tx("子组列 ", "subgroups by ") + c.by : "", c.size ? tx(`每 ${c.size} 点一组`, `groups of ${c.size}`) : "",
      cn, c.phase1 ? tx("第一阶段 ", "Phase I ") + c.phase1 : ""].filter(Boolean).join(" · ");
  }
  const byKey = {};
  UNITS.forEach(u => { byKey[u.key] = u; u.state = "none"; });

  const node = (ref) => (typeof ref === "string" ? (ref[0] === "." ? document.querySelector(ref) : $(ref)) : ref);
  const outOf = (u) => (u.out ? $(u.out) : null);
  function unitOfBtn(btn) {
    if (!btn) return null;
    const id = btn.id || (btn.getAttribute && btn.getAttribute("id"));
    return id ? UNITS.find(u => u.btns.includes(id)) || null : null;
  }
  // 这份结果的设置区：指定了就用指定的；null 表示“按布局自动找”：按钮所在 grid2 的左栏，按钮不在左栏时再加上按钮所在的面板
  function formsOf(u) {
    const list = [];
    const auto = () => {
      const btn = u.btns.map(b => $(b)).find(Boolean); if (!btn) return;
      const g = btn.closest && btn.closest(".grid2");
      if (g && g.children.length > 1) {
        list.push(g.children[0]);
        if (!g.children[0].contains(btn)) { const p = btn.closest(".panel"); if (p) list.push(p); }
      } else { const p = btn.closest && (btn.closest(".panel") || btn.closest("section")); if (p) list.push(p); }
    };
    (u.forms || [null]).forEach(f => { if (f === null) auto(); else { const n = node(f); if (n) list.push(n); } });
    return list.filter(Boolean);
  }
  function hasResult(u) {
    const o = outOf(u);
    return !!(o && o.querySelector(".figure, table, .insight, svg, canvas, .rs-result"));
  }

  // ---------------------------------------------------------------- 结果上方的提示条
  function bar(u) {
    const o = outOf(u); if (!o || !o.parentNode) return null;
    // 结果容器直接是 .grid2 的一个格子时，提示条插在它前面会变成网格的一格、把结果挤到下一行：先给结果容器包一层
    if (o.parentNode.classList && o.parentNode.classList.contains("grid2")) {
      const wrap = el("div", { class: "rs-cell" });
      o.parentNode.insertBefore(wrap, o); wrap.append(o);
    }
    if (u.bar && u.bar.parentNode === o.parentNode && o.previousSibling === u.bar) return u.bar;
    if (u.bar) u.bar.remove();
    const b = el("div", { class: "rsbar", "data-rs": u.key });
    const ctx = el("div", { class: "rs-ctx small hidden" });
    const note = el("div", { class: "uxstale rsnote hidden", role: "status" });
    const txt = el("span", { class: "rs-text" });
    const re = el("button", { type: "button", class: "btn-small rs-rerun" }, t("rerun"));
    re.onclick = () => { const btn = u.btns.map(x => $(x)).find(x => x && !x.disabled && x.offsetParent !== null) || $(u.btns[0]); if (btn && !btn.disabled) btn.click(); };
    note.append(txt, re);
    b.append(ctx, note);
    o.parentNode.insertBefore(b, o);
    u.bar = b; u.ctxEl = ctx; u.noteEl = note; u.textEl = txt; u.rerunEl = re;
    return b;
  }
  const alsoOf = (u) => (u.also || []).map(node).filter(Boolean);
  function paint(u) {
    const o = outOf(u); if (!o) return;
    const show = hasResult(u) && ["stale", "busy", "failed"].includes(u.state);
    const b = bar(u);
    const dim = show;
    [o, ...alsoOf(u)].forEach(n => { n.classList.toggle("rs-stale", dim && u.state !== "busy"); n.classList.toggle("rs-busy", dim && u.state === "busy"); });
    if (b) {
      u.noteEl.classList.toggle("hidden", !show);
      u.noteEl.setAttribute("data-state", show ? u.state : "");
      u.textEl.textContent = show ? t(u.state) : "";
      u.rerunEl.classList.toggle("hidden", u.state === "busy");
      u.ctxEl.textContent = u.ctx ? t("ctx") + u.ctx : "";
      u.ctxEl.classList.toggle("hidden", !u.ctx || !hasResult(u));
    }
    syncButtons(u);
  }
  // 结果上方的“加入报告”“加入分析记录”，以及结果里的导出按钮（CSV、LaTeX、图片……）：旧结果或计算中时不可点
  const EXPORT_RE = /CSV|LaTeX|TeX|SVG|PNG|PDF|JSON|Word|导出|下载|复制|图片|加入报告|加入分析记录|Export|Download|Copy/i;
  const exportButtons = (root) => [...root.querySelectorAll("button")].filter(isExport);
  function isExport(b) {
    if (b.classList.contains("setbtn")) return false;   // “改设置”不是导出：旧结果时也要能点，否则设置栏收起后就打不开了
    if (b.dataset && b.dataset.rsoff) return true;
    if (b.classList.contains("linkish") || b.classList.contains("rs-rerun") || (b.closest && b.closest(".rsbar"))) return false;
    if (b.closest && b.closest(".repbar")) return true;
    if (b.classList.contains("fs-expbtn") || b.hasAttribute("data-fname") || b.hasAttribute("data-export")) return true;
    return EXPORT_RE.test(b.textContent || "") || EXPORT_RE.test(b.getAttribute("title") || "");
  }
  function syncButtons(u) {
    const o = outOf(u); if (!o) return;
    const block = blocked(u);
    [o, ...alsoOf(u)].flatMap(r => (r.tagName === "BUTTON" ? (isExport(r) ? [r] : []) : exportButtons(r))).forEach(b => {
      if (b.classList.contains("linkish")) return;
      if (block) { if (!b.dataset.rsoff) { b.dataset.rsoff = "1"; b.dataset.rswas = b.disabled ? "1" : ""; b.dataset.rstitle = b.getAttribute("title") || ""; } b.disabled = true;
        b.setAttribute("title", t(b.closest && b.closest(".repbar") ? "blocked" : "blockedExport")); }
      else if (b.dataset.rsoff) { b.disabled = b.dataset.rswas === "1"; delete b.dataset.rsoff; delete b.dataset.rswas; if (b.dataset.rstitle) b.setAttribute("title", b.dataset.rstitle); else b.removeAttribute("title"); }
    });
  }
  const blocked = (u) => !!u && ["stale", "busy", "failed"].includes(u.state);

  function set(u, state) { u.state = state; paint(u); }

  // ---------------------------------------------------------------- 计算开始 / 成功 / 失败
  function begin(u) {
    if (!u) return;
    u.failedRun = false; u.editedRun = false; u.running = true; u.pendingCalls = [];
    try { u.pendingCtx = u.head && u.headAt !== "done" ? u.head() : ""; } catch (e) { u.pendingCtx = ""; }
    set(u, hasResult(u) ? "busy" : "none");
  }
  function done(u) {
    if (!u || !u.running || u.failedRun) return;
    u.running = false;
    u.calls = u.pendingCalls || [];
    // 页面的 head 只写了数据集、列等几项时，用这份结果自己的请求补上其余的设置（阶段、子组、给定参数、第 2 列、分组列……）
    if (u.head && u.headAt === "done") { try { u.pendingCtx = u.head(); } catch (e) { u.pendingCtx = ""; } }
    const last = u.calls.length ? u.calls[u.calls.length - 1].request : null;
    if (last && u.reqHead !== false) {
      try {
        const extra = reqHead(last, u.head ? (u.headSkip || ["dataset", "columns"]) : []);
        if (extra) u.pendingCtx = [u.pendingCtx, extra].filter(Boolean).join(" · ");
      } catch (e) { /* 只是说明文字 */ }
    }
    if (u.editedRun) { u.ctx = u.pendingCtx || u.ctx; set(u, hasResult(u) ? "stale" : "none"); return; }
    u.ctx = u.pendingCtx || "";
    set(u, hasResult(u) ? "fresh" : "none");
  }
  function failed(u) {
    if (!u) return;
    u.failedRun = true; u.running = false;
    set(u, hasResult(u) ? "failed" : "none");
  }
  // 按钮的 disabled 属性：从“不可点”变回“可点”、这次又没调用 fail() 时，等页面把结果画完（下一轮事件循环）再记为成功
  function watch(btn, u) {
    if (!btn || btn._rsWatch) return;
    btn._rsWatch = true;
    let d = null;
    for (let p = Object.getPrototypeOf(btn); p && !d; p = Object.getPrototypeOf(p)) d = Object.getOwnPropertyDescriptor(p, "disabled") || null;
    if (d && !d.set) d = null;
    let own = !!btn.disabled;
    try {
      Object.defineProperty(btn, "disabled", {
        configurable: true, enumerable: true,
        get() { return d ? d.get.call(this) : own; },
        set(v) {
          const was = d ? d.get.call(this) : own;
          if (d) d.set.call(this, v); else own = !!v;
          if (!was && v && u.clicked && !u.running) { u.clicked = false; begin(u); }
          else if (was && !v && u.running && !u.failedRun) setTimeout(() => done(u), 0);
        },
      });
    } catch (e) { /* 改不了就只靠 busy() / fail() */ }
  }

  // ---------------------------------------------------------------- 报错：贴着输入框显示，改了输入就清掉
  const ERRS = [];
  const shown = (x) => { for (let n = x; n && n.nodeType === 1; n = n.parentNode) if (n.classList.contains("hidden") || n.classList.contains("xpl-hidden")) return false; return true; };
  const labelCore = (s) => String(s || "").replace(/[（(].*$/s, "").replace(/[:：]\s*$/, "").replace(/^或/, "").trim();
  function fieldFor(forms, e) {
    const ins = [];
    forms.forEach(f => f.querySelectorAll("input, select, textarea").forEach(x => { if (x.type !== "hidden" && x.type !== "file") ins.push(x); }));
    if (e && e.field) {
      const vis = ins.filter(x => x.id && shown(x));
      const id = rsFieldMatch(e.field, vis.map(x => x.id));
      if (id) return vis.find(x => x.id === id);
    }
    const msg = String((e && e.message) || "");
    let best = null, bestLen = 1;
    forms.forEach(f => f.querySelectorAll("label").forEach(l => {
      const forId = l.getAttribute("for");
      const target = forId ? $(forId) : l.querySelector("input, select, textarea");
      if (!target || !ins.includes(target) || !shown(target)) return;
      const span = l.querySelector("span");
      const txt = forId ? l.textContent : (span ? span.textContent : l.textContent);
      // “φ（自相关系数）”这样名字只有一个符号的框：括号里的说明（自相关系数）也拿来和报错对照
      const inner = (String(txt || "").match(/[（(]([^（）()]{2,20})[）)]/) || [])[1] || "";
      [labelCore(txt), inner.trim()].forEach(core => {
        if (core.length > bestLen && msg.includes(core)) { best = target; bestLen = core.length; }
      });
    }));
    return best;
  }
  function clearFieldErr(x) {
    if (!x) return;
    x.classList.remove("rs-badfield");
    x.removeAttribute("aria-invalid");
    const n = x._rsErr; if (n) { n.remove(); x._rsErr = null; }
  }
  function showFieldErr(x, text) {
    clearFieldErr(x);
    x.classList.add("rs-badfield");
    x.setAttribute("aria-invalid", "true");
    const n = el("div", { class: "rs-fielderr", role: "alert" }, text);
    const host = x.closest && x.closest("label") && !x.closest("label").getAttribute("for") ? x.closest("label") : x;
    host.insertAdjacentElement("afterend", n);
    x._rsErr = n;
  }
  // 出错的输入框可能在“默认收起”的设置面板、<details> 或收起的左栏里：先把它们展开，再滚过去、把焦点放到这个框上
  function reveal(x) {
    if (!x) return;
    for (let n = x.parentNode; n && n.nodeType === 1; n = n.parentNode) {
      if (n.classList.contains("pu-collapsed")) { if (n._pu && typeof n._pu.set === "function") n._pu.set(true, false); else n.classList.remove("pu-collapsed"); }
      if ((n.tagName || "").toUpperCase() === "DETAILS" && !n.open) { n.open = true; if (n.setAttribute) n.setAttribute("open", ""); }
      if (n.classList.contains("formcollapsed")) {
        if (typeof uxSetForm === "function") { try { uxSetForm(n, false); } catch (err) { n.classList.remove("formcollapsed"); } } else n.classList.remove("formcollapsed");
      }
    }
  }
  function goTo(x) {
    reveal(x);
    try { if (x.scrollIntoView) x.scrollIntoView({ block: "center", behavior: "smooth" }); } catch (err) { /* 老浏览器 */ }
    try { if (x.focus) x.focus({ preventScroll: true }); } catch (err) { /* 有些控件不能聚焦 */ }
  }
  function onFail(btn, msgEl, e) {
    const u = unitOfBtn(btn) || UNITS.find(x => msgEl && formsOf(x).some(f => f.contains(msgEl)));
    if (u) failed(u);
    const forms = u ? formsOf(u) : [(msgEl && (msgEl.closest(".panel") || msgEl.parentNode))].filter(Boolean);
    // 前端自己查出的空框（common.js numReq）带着这个框本身
    const field = (e && e.input && e.input.nodeType === 1 && e.input.isConnected !== false ? e.input : null) || fieldFor(forms, e);
    if (msgEl) reveal(msgEl);
    if (field) { showFieldErr(field, (e && e.message) || ""); goTo(field); }
    ERRS.push({ msgEl, forms, field, text: msgEl ? msgEl.textContent : "" });
  }
  function clearErrorsFor(target, u) {
    for (let i = ERRS.length - 1; i >= 0; i--) {
      const r = ERRS[i];
      if (!r.forms.some(f => f.contains(target))) continue;
      if (r.msgEl && r.msgEl.classList.contains("err")) { r.msgEl.textContent = ""; r.msgEl.className = "msg"; }
      clearFieldErr(r.field);
      ERRS.splice(i, 1);
    }
    if (u) formsOf(u).forEach(f => {
      f.querySelectorAll(".msg.err").forEach(m => { m.textContent = ""; m.className = "msg"; });
      // 只清这里自己标的；复现表格、网络结构面板自己标的框由它们自己判断（不然刚标红、一离开格子就没了）
      f.querySelectorAll(".rs-badfield").forEach(x => { if (x._rsErr) clearFieldErr(x); });
    });
  }

  // ---------------------------------------------------------------- 改了输入：标旧、清红字
  function isParam(t) {
    if (!t || !t.tagName || !/^(INPUT|SELECT|TEXTAREA)$/.test(t.tagName)) return false;
    if (["file", "password", "button", "submit"].includes(t.type)) return false;
    if (t.closest && (t.closest("[data-noauto]") || t.closest(".repbar") || t.closest(".uxpick .uxpickq"))) return false;
    return true;
  }
  function onEdit(ev) {
    const tg = ev.target;
    if (!isParam(tg)) return;
    if (ev.type === "input" && (tg.tagName === "SELECT" || tg.type === "checkbox" || tg.type === "radio")) return;
    // 结果区里的控件（例如“报警时刻”选择框）只是换个角度看同一份结果，不算改设置
    if (UNITS.some(u => { const o = outOf(u); return o && o.contains(tg); }) || (tg.closest && tg.closest(".rsbar"))) return;
    let touched = false;
    UNITS.forEach(u => {
      const forms = formsOf(u);
      if (!forms.some(f => f.contains(tg))) return;
      touched = true;
      clearErrorsFor(tg, u);
      if (u.running) { u.editedRun = true; if (hasResult(u)) set(u, "busy"); return; }
      if (hasResult(u)) set(u, "stale");
    });
    if (!touched) clearErrorsFor(tg, null);
  }
  function onClick(ev) {
    const b = ev.target && ev.target.closest ? ev.target.closest("button") : null;
    const u = unitOfBtn(b);
    if (!u || b.disabled) return;
    watch(b, u);
    u.clicked = true;
    setTimeout(() => { u.clicked = false; }, 0);
  }
  if (typeof document !== "undefined" && document.addEventListener) {
    // 捕获阶段：程序里派发的 派发的非冒泡 change 事件（浏览器里 new Event 默认不冒泡）也会经过 document，旧结果照样标旧
    document.addEventListener("input", onEdit, true);
    document.addEventListener("change", onEdit, true);
    document.addEventListener("click", onClick, true);
  }

  const unit = (ref) => (typeof ref === "string" ? byKey[ref] || UNITS.find(u => u.out === ref) : unitOfBtn(ref));
  return {
    UNITS,
    // 页面运行时才建出来的结果区（例如数据页的体检面板，一页可能有几个）：建好后登记，规则和上面的单元一样
    register(def) {
      if (!def || !def.key || byKey[def.key]) return byKey[def && def.key] || null;
      const u = Object.assign({ btns: [], state: "none" }, def);
      UNITS.push(u); byKey[u.key] = u;
      return u;
    },
    // common.js 的 busy() / fail() 调用
    onBusy(btn) { const u = unitOfBtn(btn); if (!u) return; watch(btn, u); u.clicked = false; begin(u); },
    onFail,
    // 页面直接调用（没有用 busy() 的页面）；ref 是单元名、结果容器 id 或按钮
    begin(ref) { begin(unit(ref)); },
    done(ref) { done(unit(ref)); },
    failed(ref) { failed(unit(ref)); },
    stale(ref) { const u = unit(ref); if (u && hasResult(u)) set(u, "stale"); },
    // 页面在别的流程里（例如 AI 生成后自动试运行）画了这份结果的新内容：直接记为新结果
    fresh(ref, ctx) { const u = unit(ref); if (!u) return; u.running = false; u.failedRun = false; u.editedRun = false; if (ctx !== undefined) u.ctx = ctx; set(u, hasResult(u) ? "fresh" : "none"); },
    // 程序里改了某个设置控件的值、又没有派发 change 事件时（例如删掉数据集后下拉框换成别的、页面改默认值），当作用户改了设置
    touched(x) { if (x) onEdit({ type: "change", target: x }); },
    // 这份结果自己的计算请求：计算进行中发出的请求（common.js post() → report.js recordCall）记在正在算的单元上，
    // 成功后成为这份结果的请求。“加入报告/分析记录”写进 config 的是它，不再按接口名找“最近一次”（可能来自别的页面）。
    noteCall(url, body) {
      let copy; try { copy = JSON.parse(JSON.stringify(body)); } catch (e) { return; }
      UNITS.forEach(u => { if (u.running) (u.pendingCalls = u.pendingCalls || []).push({ api: url, request: copy, time: new Date().toISOString() }); });
    },
    // 页面在结果画好之后又改了这份结果的请求（例如控制图加标注）：直接换掉
    setRequest(ref, url, body) {
      const u = unit(ref); if (!u) return;
      let copy; try { copy = JSON.parse(JSON.stringify(body)); } catch (e) { return; }
      u.calls = (u.calls || []).filter(c => c.api !== url).concat([{ api: url, request: copy, time: new Date().toISOString() }]);
    },
    // undefined：这个结果区不归本文件管（调用方可退回旧办法）；null：归本文件管，但这份结果没有对应接口的请求
    callFor(ref, apis) {
      const u = unit(ref); if (!u) return undefined;
      if (Array.isArray(apis) && !apis.length) return null;   // 这个结果区没有单一的计算请求（例如一键流程有好几步）
      const list = (u.calls || []).filter(c => !apis || apis.includes(c.api));
      return list.length ? list[list.length - 1] : null;
    },
    // 某一页（或全部页）各结果区的状态：导出、论文“从结果填入”、项目导出前用它跳过或提示旧结果
    pageStates(page) { return UNITS.filter(u => u.out && (!page || u.page === page)).map(u => ({ key: u.key, page: u.page, out: u.out, state: u.state, has: hasResult(u) })); },
    isOld(ref) { const u = unit(ref); return blocked(u); },
    request(ref) { const u = unit(ref); const c = u && u.calls && u.calls.length ? u.calls[u.calls.length - 1] : null; return c ? c.request : null; },
    state(ref) { const u = unit(ref); return u ? u.state : "none"; },
    context(ref) { const u = unit(ref); return u && u.ctx ? u.ctx : ""; },
    contextLine(ref) { const u = unit(ref); return u && u.ctx ? tx("数据与设置：", "Data and settings: ") + u.ctx : ""; },
    // 加入报告 / 分析记录前问一声：结果是旧的或正在算时返回 false
    canCollect(outId) { const u = unit(outId); return !blocked(u); },
    blockedText: () => t("blocked"),
    refresh(ref) { const u = unit(ref); if (u) paint(u); },
    labelCore,
  };
})();
if (typeof window !== "undefined") window.ResultState = ResultState;
