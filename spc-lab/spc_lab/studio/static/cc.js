"use strict";
// 控制图页：Shewhart 型、EWMA / CUSUM / MA、组间组内、多元子组、G / T、非参数控制图，运行图、帕累托图。
// 计算在本机 Python（/api/stats/chart、/api/stats/rules_arl），这里负责表单、画图和第一阶段的交互：
// 点图上的点 → 剔除 / 恢复、加标注；“剔除失控点后重算”逐轮记录；判异规则逐条勾选、改参数并显示在控 ARL₀。

let ccDs = null;
const CC = { last: null, req: null, annotations: [], annKey: "", log: [], pendingLog: null, arlTimer: null, arlSeq: 0, missing: "break" };
const ccVis = (id, on) => { const e = $(id); if (e) e.classList.toggle("hidden", !on); };
const CC_KIND = { imr: "var", mr: "var", zmr: "zmr", xbar_r: "sub", xbar_s: "sub", imr_r: "sub", imr_s: "sub",
  ewma: "tw", cusum: "tw", ma: "tw", p: "attr", np: "attr", u: "attr", c: "attr", laney_p: "attr", laney_u: "attr",
  g: "rare", t: "rare", t2: "mv", gv: "mv", np_sign: "np", np_wilcoxon: "np", run: "run", pareto: "pareto" };
const CC_HELP = {
  imr: "I-MR 图：每次只测一个值时用（如每批一个化验结果）。上图看单值，下图看相邻两点的差（移动极差）。",
  mr: "MR 图：只看相邻两点的差，用来监控短期波动。",
  zmr: "Z-MR 图：多个品种、每种批量很小时，把每个品种按自己的均值和 σ 标准化后画在同一张图上。",
  xbar_r: "X̄-R 图：每次抽一个小样本（子组，通常 4–5 件）。上图看子组均值，下图看子组极差。子组大于 10 时建议用 X̄-S。",
  xbar_s: "X̄-S 图：子组较大（大于 10）或大小不等时用，下图看子组标准差。",
  imr_r: "I-MR-R 图（组间/组内）：子组之间本来就有一层额外波动（如每批内测几个点）时，普通 X̄ 图的控制限太窄；这张图把子组均值当单值画 I-MR 图，再用 R 图看组内波动。",
  imr_s: "I-MR-S 图（组间/组内）：同 I-MR-R，组内波动用标准差图，适合子组较大时。",
  ewma: "EWMA 图：对历史数据指数加权平均，对 0.5–1.5σ 的小偏移比 Shewhart 图灵敏。λ 越小越灵敏，常用 0.05–0.25。",
  cusum: "CUSUM 图（表格法）：把偏离目标的量累加起来，C⁺ 看上升、C⁻ 看下降，超过 h 报警，还能估计偏移从哪一点开始。",
  ma: "MA 图：最近 w 个点（子组均值）的平均，介于 Shewhart 图和 EWMA 之间。",
  p: "P 图：每次检查一批，记录不合格品个数；样本量可以不同。",
  np: "NP 图：每次检查的件数相同，直接画不合格品个数。",
  u: "U 图：记录缺陷个数（一件可以有多个缺陷），每次检查的单位数可以不同。",
  c: "C 图：每次检查的范围相同（如每块板、每卷布），直接画缺陷个数。",
  laney_p: "Laney P′ 图：样本量很大时普通 P 图会误报很多（批间有额外波动），Laney 图按实际波动调整控制限。",
  laney_u: "Laney U′ 图：缺陷数的批间波动比泊松分布大时使用。",
  g: "G 图：事件很少发生时（如每千件才有 1 件不良、事故、停机），记录两次事件之间经过了多少件（或多少次机会）。高于上限是好事（事件变少）。",
  t: "T 图：记录两次稀有事件之间经过的时间（天、小时）。默认按 Weibull 分布算概率限，也可选指数分布或 $x^{1/3.6}$ 变换后画 I-MR 图。",
  t2: "Hotelling T² 图（多元子组）：同时监控几个相关的变量，每个子组算一个 T²。需要多列数据和子组。",
  gv: "广义方差 |S| 图：监控多个变量的整体波动（协方差矩阵的行列式），常与 T² 图一起用。子组大小须大于变量个数。",
  np_sign: "符号控制图：不要求正态，只看子组里有几个值高于、几个低于目标中位数。适合偏态或有离群值的数据。",
  np_wilcoxon: "Wilcoxon 符号秩控制图：不要求正态，比符号图多用了偏离的大小，检测能力更强。",
  run: "运行图：不要控制限，按时间顺序画数据和中位线，用游程检验看有没有聚集、混合、趋势、振荡。",
  pareto: "帕累托图：把缺陷或问题按类别计数、从多到少排列，找出占大头的少数几类。",
};
const isEn = () => typeof LANG !== "undefined" && LANG === "en";
const T_ = (zh, en) => (isEn() ? en : zh);
const L_ = (v) => isEn() ? v.en : v.zh;
const panelTitle = (p) => isEn() ? `${p.en} chart` : `${p.zh}图`;
function ccSubgrouped(chart) {
  const k = CC_KIND[chart];
  return k === "sub" || k === "mv" || k === "np" || (k === "tw" && $("ccSubMode").value !== "none");
}

function ccStyle() {
  if (typeof document === "undefined" || !document.head || document.getElementById("cc-ui")) return;
  const s = el("style", { id: "cc-ui" });
  s.textContent = `
.rulelist { display:grid; gap:4px; margin:6px 0; }
.rulelist .rrow { display:flex; align-items:center; gap:6px; flex-wrap:wrap; font-size:13px; }
.rulelist .rrow input[type=number] { width:58px; padding:2px 4px; }
.ccpoint { border:1px solid var(--line); border-radius:0; padding:8px 10px; margin:6px 0; background:var(--mint); }
.ccpoint .row2 { display:flex; gap:6px; flex-wrap:wrap; align-items:center; margin-top:6px; }
.ccpoint input[type=text] { flex:1; min-width:160px; }
.ccpoint input[type=number] { width:80px; }
svg .ccpt { cursor:pointer; }
.ccnote { border-left:3px solid var(--orange); padding:4px 8px; margin:6px 0; }
`;
  document.head.append(s);
}

// ---------------------------------------------------------------- 判异规则：逐条勾选、改参数
// 默认参数按 Nelson (1984)；规则 2 默认 9 点。“西方电气 4 条”预设的规则 2 用手册原文的 8 点（与后端 runrules.PRESET_PARAMS 一致）
const RULE_PRESET_PARAMS = { we: { 2: { n: 8 } } };
function ruleDefault(t, name, preset) {
  const pv = preset ?? ($("ccRules") ? $("ccRules").value : "we");
  const over = (RULE_PRESET_PARAMS[pv] || {})[t];
  return over && over[name] !== undefined ? over[name] : RULE_PARAMS[t][name];
}
const RULE_PARAMS = { 1: { k: 3 }, 2: { n: 9 }, 3: { n: 6 }, 4: { n: 14 }, 5: { m: 2, n: 3, k: 2 }, 6: { m: 4, n: 5, k: 1 },
  7: { n: 15, k: 1 }, 8: { n: 8, k: 1 } };
const RULE_PRESETS = { "1": [1], we: [1, 2, 5, 6], nelson: [1, 2, 3, 4, 5, 6, 7, 8] };
const RULE_TPL = {
  1: ["1 个点落在 {k}σ 以外（控制限）", "1 point beyond {k}σ (the control limits)"],
  2: ["连续 {n} 点在中心线同一侧", "{n} points in a row on one side of the centre line"],
  3: ["连续 {n} 点持续上升或下降", "{n} points in a row steadily increasing or decreasing"],
  4: ["连续 {n} 点上下交替", "{n} points in a row alternating up and down"],
  5: ["{n} 点中有 {m} 点在同侧 {k}σ 以外", "{m} of {n} points beyond {k}σ on the same side"],
  6: ["{n} 点中有 {m} 点在同侧 {k}σ 以外", "{m} of {n} points beyond {k}σ on the same side"],
  7: ["连续 {n} 点在 ±{k}σ 以内", "{n} points in a row within ±{k}σ"],
  8: ["连续 {n} 点在 ±{k}σ 以外（两侧均可）", "{n} points in a row beyond ±{k}σ (either side)"],
};
// strict：计算时用。框里填了不是数字的东西（浏览器报 badInput，value 读出来是空串）时报错贴到框旁，不再静默换成默认值；
// 空着才用这条规则的默认值。
function ruleValue(t, name, strict) {
  const e = $(`ccR${t}_${name}`);
  const bad = () => { const err = new Error(T_(`判异规则 ${t} 的参数 ${name} 须为数字`, `Rule ${t}: parameter ${name} must be a number`)); err.field = e.id; err.input = e; throw err; };
  if (e && strict && e.validity && e.validity.badInput) bad();
  if (!e || String(e.value).trim() === "") return ruleDefault(t, name);
  const v = Number(e.value);
  if (!Number.isFinite(v)) { if (strict) bad(); return ruleDefault(t, name); }
  return v;
}
function presetValue() { const v = $("ccRules").value; return RULE_PRESETS[v] ? v : "we"; }
function buildRuleList() {
  const box = $("ccRuleList"); if (!box) return;
  const keep = {};
  for (let t = 1; t <= 8; t++) {
    const cb = $(`ccR${t}`);
    keep[t] = { on: cb ? cb.checked : RULE_PRESETS[presetValue()].includes(t) };
    Object.keys(RULE_PARAMS[t]).forEach(k => { keep[t][k] = ruleValue(t, k); });
  }
  box.innerHTML = "";
  for (let t = 1; t <= 8; t++) {
    const row = el("div", { class: "rrow", "data-noi18n": "1" });
    const cb = el("input", { type: "checkbox", id: `ccR${t}`, "aria-label": T_(`规则 ${t}`, `Rule ${t}`) });
    cb.checked = keep[t].on;
    row.append(cb, el("b", {}, `${t}.`));
    RULE_TPL[t][isEn() ? 1 : 0].split(/(\{[kmn]\})/).forEach(part => {
      const m = part.match(/^\{([kmn])\}$/);
      if (!m) { if (part) row.append(el("span", {}, part)); return; }
      const name = m[1];
      const inp = el("input", { type: "number", id: `ccR${t}_${name}`, step: name === "k" ? "0.1" : "1",
        min: name === "k" ? "0.1" : "1", max: name === "k" ? "6" : "50", "aria-label": T_(`规则 ${t} 的参数 ${name}`, `Rule ${t} parameter ${name}`) });
      inp.value = String(keep[t][name]);
      inp.addEventListener("input", scheduleArl);
      row.append(inp);
    });
    cb.addEventListener("change", () => { syncPresetFromTicks(); scheduleArl(); });
    box.append(row);
  }
}
function tickedRules() { const out = []; for (let t = 1; t <= 8; t++) if ($(`ccR${t}`) && $(`ccR${t}`).checked) out.push(t); return out; }
function syncPresetFromTicks() {
  const ticks = tickedRules().join(",");
  const hit = Object.keys(RULE_PRESETS).find(k => RULE_PRESETS[k].join(",") === ticks);
  $("ccRules").value = hit || "custom";
}
function syncTicksFromPreset() {
  const v = $("ccRules").value;
  if (v === "custom") { if ($("ccRuleDetails")) $("ccRuleDetails").open = true; return; }
  for (let t = 1; t <= 8; t++) if ($(`ccR${t}`)) $(`ccR${t}`).checked = RULE_PRESETS[v].includes(t);
  // 规则 2 的点数跟着预设走（西方电气 8 点、Nelson 9 点）；用户改成别的值时不动
  const n2 = $("ccR2_n");
  if (n2 && [8, 9].includes(Number(n2.value))) n2.value = String(ruleDefault(2, "n", v));
}
// 请求里的判异规则：预设名或勾选的规则号，加上与默认值不同的参数
function rulesRequest() {
  const v = $("ccRules").value;
  const out = { rules: v === "custom" ? tickedRules() : v };
  const params = {};
  for (let t = 1; t <= 8; t++) Object.keys(RULE_PARAMS[t]).forEach(k => {
    const x = ruleValue(t, k, true);
    if (x !== ruleDefault(t, k, v)) (params[t] = params[t] || {})[k] = x;   // 与该预设自己的默认值比较（后端同一口径）
  });
  if (Object.keys(params).length) out.rule_params = params;
  return out;
}
function arlText(a) {
  if (!a || !a.arl) return T_("在控 ARL₀：—", "In-control ARL₀: —");
  const how = a.method === "exact" ? T_("解析值", "exact")
    : a.method === "markov" ? T_("马尔可夫链精确值（Champ & Woodall 1987）", "exact Markov-chain value (Champ & Woodall 1987)")
    : a.reps ? T_(`${Number(a.reps).toLocaleString()} 次模拟，标准误 ${fmt(a.se, 2)}`, `${Number(a.reps).toLocaleString()} simulations, SE ${fmt(a.se, 2)}`)
    : T_(`标准误 ${fmt(a.se, 2)}`, `SE ${fmt(a.se, 2)}`);
  return T_(`在控 ARL₀ ≈ ${fmt(a.arl, 4)}（${how}；用于均值/单值图，假定正态、参数已知、各点独立）`,
    `In-control ARL₀ ≈ ${fmt(a.arl, 4)} (${how}; for mean/individuals charts, assuming normal data, known parameters, independent points)`);
}
function scheduleArl() {
  clearTimeout(CC.arlTimer);
  CC.arlTimer = setTimeout(updateArl, 350);
}
async function updateArl() {
  const box = $("ccArl"); if (!box) return;
  // 参数填错（空着、不是数字、超范围）：在这里写明哪一条，不去估计；点“画控制图”时还会标红那个框
  let rq;
  try { rq = rulesRequest(); } catch (e) { CC.arlSeq++; box.textContent = e.message; return; }
  if (Array.isArray(rq.rules) && !rq.rules.length) { box.textContent = T_("至少勾选 1 条规则。", "Tick at least one rule."); return; }
  const seq = ++CC.arlSeq;
  box.textContent = T_("正在估计在控 ARL₀……", "Estimating the in-control ARL₀…");
  try {
    const a = await post("/api/stats/rules_arl", rq);
    if (seq === CC.arlSeq) box.textContent = arlText(a);
  } catch (e) { if (seq === CC.arlSeq) box.textContent = e.message; }
}

// ---------------------------------------------------------------- 表单
// 下拉框分组标题（optgroup 的 label 属性）不在自动翻译的范围里，这里按语言换
function ccOptgroups() {
  document.querySelectorAll("#ccChart optgroup").forEach(g => {
    if (!g.hasAttribute("data-zh-label")) g.setAttribute("data-zh-label", g.getAttribute("label") || "");
    const zh = g.getAttribute("data-zh-label");
    g.setAttribute("label", isEn() && typeof trEn === "function" ? trEn(zh) : zh);
  });
}
function syncCcForm() {
  const chart = $("ccChart").value, k = CC_KIND[chart];
  const subMode = $("ccSubMode");
  const noneOpt = [...subMode.options].find(o => o.value === "none");
  if (noneOpt) { noneOpt.hidden = k !== "tw"; noneOpt.disabled = k !== "tw"; }
  if (k !== "tw" && subMode.value === "none") subMode.value = "column";
  const sub = k === "sub" || k === "mv" || k === "np" || k === "tw";
  const grouped = sub && subMode.value !== "none";
  ccVis("ccColBox", k !== "mv");
  ccVis("ccColsBox", k === "mv");
  ccVis("ccSubBox", sub);
  ccVis("ccByBox", sub && subMode.value === "column");
  ccVis("ccSizeBox", sub && subMode.value === "size");
  ccVis("ccPartialBox", sub && k !== "mv" && subMode.value === "size");
  ccVis("ccMethodBox", (k === "sub" || k === "tw") && grouped);
  ccVis("ccPartBox", k === "zmr");
  ccVis("ccAttrBox", k === "attr" && chart !== "c");
  ccVis("ccNConstBox", $("ccNMode").value === "const");
  ccVis("ccNColBox", $("ccNMode").value === "column");
  ccVis("ccEwmaBox", chart === "ewma");
  ccVis("ccCusumBox", chart === "cusum");
  ccVis("ccMaBox", chart === "ma");
  ccVis("ccRareBox", k === "rare");
  ccVis("ccGBox", chart === "g");
  ccVis("ccTBox", chart === "t");
  ccVis("ccNpBox", k === "np");
  ccVis("ccTransBox", k === "var" || k === "sub" || k === "tw");
  ccVis("ccLambdaBox", $("ccTransform").value === "boxcox");
  ccVis("ccParetoBox", k === "pareto");
  ccVis("ccRulesPanel", k !== "pareto" && k !== "run");
  ccVis("ccLimWrap", k !== "pareto" && k !== "run");
  ccVis("ccStageBox", k !== "zmr");
  const known = $("ccLimSrc").value === "known";
  ccVis("ccKnownBox", known && (k === "var" || k === "sub" || k === "tw" || chart === "t"));
  ccVis("ccP0Box", known && (k === "attr" || chart === "g"));
  ccVis("ccLabelBox", k === "var" || k === "attr" || k === "rare" || (k === "tw" && !grouped));
  // 子组图按子组数，单值图按点数（第一阶段的单位跟着图走）
  $("ccPhase1Label").textContent = ccSubgrouped(chart) ? "用前几个子组估计控制限（第一阶段）" : "用前几个点估计控制限（第一阶段）";
  $("ccColLabel").textContent = k === "attr" ? (chart.includes("p") ? "不合格品数列" : "缺陷数列") : k === "pareto" ? "类别列"
    : chart === "g" ? "两次事件之间的数量列" : chart === "t" ? "两次事件之间的时间列" : "数据列";
  $("ccNLabel").textContent = chart === "u" || chart === "laney_u" ? "检验单位数" : "样本量";
  mathInto($("ccHelp"), CC_HELP[chart] || "");
  columnSelect($("ccCol"), ccDs, { kind: k === "pareto" ? "all" : "number", role: ccColRole(chart) });
}
// 数据列按图的种类挑角色：计数图优先计数列，帕累托图用类别列，其余用测量列；编号 / 时间列不会被自动选上
function ccColRole(chart) { const k = CC_KIND[chart]; return k === "pareto" ? "category" : k === "attr" ? "count" : "measure"; }

function fillCcColumns(ds) {
  ccDs = ds;
  columnSelect($("ccCol"), ds, { role: ccColRole($("ccChart").value) });
  columnSelect($("ccCols"), ds, { multiple: true });
  // 子组列、品种列只自动选像分组的列；样本量列只自动选像样本量的列（n、size、样本量……），都没有就留空让用户选
  columnSelect($("ccBy"), ds, { kind: "all", role: "group" });
  columnSelect($("ccPart"), ds, { kind: "all", role: "group" });
  columnSelect($("ccNCol"), ds, { role: "size" });
  columnSelect($("ccCount"), ds, { allowNone: true });
  columnSelect($("ccLabel"), ds, { kind: "all", allowNone: true });
  columnSelect($("ccStage"), ds, { kind: "all", allowNone: true, noneText: "（不分阶段）" });
  if (ds) {   // 猜一下常见列名：有名字像子组 / 品种的列就优先选它（用户自己选过的不改）
    const pick = (sel, re) => { if (sel._userCol !== undefined && sel.value === sel._userCol) return;
      const o = [...sel.options].find(o => o.value && re.test(o.value)); if (o) sel.value = o.value; };
    pick($("ccBy"), /subgroup|子组|group|batch|批/i);
    pick($("ccPart"), /part|品种|零件|product/i);
  }
  syncCcForm();
}

function ccRequest() {
  const chart = $("ccChart").value, k = CC_KIND[chart];
  const req = { dataset: ccDs && ccDs.id, chart };
  if (k === "mv") { req.columns = [...$("ccCols").selectedOptions].map(o => o.value); if ($("ccBoth").checked) req.both = true; }
  else req.column = $("ccCol").value;
  if (k !== "pareto" && k !== "run") {
    Object.assign(req, rulesRequest());
    const known = $("ccLimSrc").value === "known";
    req.limits_from = known ? "known" : "estimate";
    // 0 也是填了：交给后端按范围报错（g2-07），不当成没填
    const m = numOrNull("ccPhase1"); if (m !== null) req.phase1 = m;
    if ($("ccStage").value && k !== "zmr") req.stage = $("ccStage").value;
    const ex = $("ccExclude").value.trim(); if (ex) req.exclude = ex;
    const rounds = numOrNull("ccAutoRounds"); if (rounds !== null) { req.auto_exclude = rounds; req.auto_rules = $("ccAutoRules").value; }
    if (known) {
      if (k === "var" || k === "sub" || k === "tw" || chart === "t") { req.mu = numOrNull("ccMu"); req.sigma = numOrNull("ccSigma"); }
      if (k === "attr" || chart === "g") req.p0 = numOrNull("ccP0");
    }
  }
  if (k !== "pareto") {    // 只画一段行（数据比一张图能画的点多时用）；空着就画全部
    const rf = numOrNull("ccRowFrom"), rt = numOrNull("ccRowTo");
    if (rf !== null) req.row_from = rf;
    if (rt !== null) req.row_to = rt;
  }
  const grouped = ccSubgrouped(chart);
  if ($("ccLabel").value && (k === "var" || k === "attr" || k === "rare" || (k === "tw" && !grouped))) req.label = $("ccLabel").value;
  const need = (v, msg, field) => { if (!v) { const e = new Error(msg); e.field = field; throw e; } };
  if (k !== "mv") need(req.column, k === "attr" ? "请选择计数列（不合格品数或缺陷数）" : "请选择数据列", "col");
  if (grouped) {
    if ($("ccSubMode").value === "column") { req.by = $("ccBy").value; need(req.by, "请选择子组列（或改成“每几行一个子组”）", "by"); }
    else { req.size = numReq("ccSize"); if (k !== "mv") req.partial = $("ccPartial").value; }
    if (k === "sub" || k === "tw") req.method = $("ccMethod").value;
  }
  if (k === "var" || k === "sub" || k === "tw") {
    req.transform = $("ccTransform").value;
    if (req.transform === "boxcox" && numOrNull("ccLambda") !== null) req.lambda = numOrNull("ccLambda");
  }
  if (CC.missing === "connect" && !grouped && (k === "var" || k === "tw")) req.missing = "connect";
  // 空框不再当成 0：必填参数空着就报“请填写 xx”并贴到框旁
  if (chart === "ewma") { req.lam = numReq("ccLam"); req.L = numReq("ccLw"); }
  if (chart === "cusum") { req.k = numReq("ccK"); req.h = numReq("ccH"); req.fir = numReq("ccFir"); }
  if (chart === "ma") req.span = numReq("ccSpan");
  if (k === "rare") { req.event_input = $("ccEventInput").value; if (chart === "g") req.g_limits = $("ccGLimits").value; else req.t_dist = $("ccTDist").value; }
  if (k === "np") { const th = numOrNull("ccTheta0"); if (th !== null) req.theta0 = th; req.alpha = numReq("ccAlpha"); }
  if (k === "zmr") { req.by = $("ccPart").value; req.sigma_by = $("ccSigmaBy").value; }
  if (k === "attr" && chart !== "c") {
    if ($("ccNMode").value === "column") { req.size_column = $("ccNCol").value; need(req.size_column, "请选择样本量列（每个点的样本量或检验单位数）", "nCol"); }
    else req.size = numReq("ccN");
  }
  if (k === "zmr") need($("ccPart").value, "请选择品种列", "part");
  if (k === "pareto") { if ($("ccCount").value) req.count_column = $("ccCount").value; req.other_after = numReq("ccOther"); }
  // 同一列不能既当数据列又当子组列 / 品种列 / 样本量列 / 频数列 / 标签列（和统计分析页的同列检查一样，报错贴到后选的那个框）
  const dataCols = req.column ? [req.column] : (req.columns || []);
  const roles = [[req.by, k === "zmr" ? T_("品种列", "part column") : T_("子组列", "subgroup column"), k === "zmr" ? "part" : "by"],
    [req.size_column, T_("样本量列", "sample-size column"), "nCol"], [req.count_column, T_("频数列", "count column"), "count"],
    [req.label, T_("标签列", "label column"), "label"]].filter(r => r[0]);
  roles.forEach(([c, name, field], i) => {
    if (dataCols.includes(c)) { const e = new Error(T_(`数据列和${name}选了同一列“${c}”：同一列不能既当数据又当${name}。请另选一列。`,
      `The data column and the ${name} are the same column “${c}”. One column cannot be both. Choose another column.`)); e.field = field; throw e; }
    const j = roles.findIndex((r, q) => q < i && r[0] === c);
    if (j >= 0) { const e = new Error(T_(`${roles[j][1]}和${name}选了同一列“${c}”：请另选一列。`, `The ${roles[j][1]} and the ${name} are the same column “${c}”. Choose another column.`)); e.field = field; throw e; }
  });
  // 标注和剔除记录跟着同一个数据集、同一列、同一种图走；换了就清空
  const key = [req.dataset, chart, req.column || (req.columns || []).join("+")].join("|");
  if (key !== CC.annKey) { CC.annotations = []; CC.annKey = key; CC.log = []; }
  if (CC.annotations.length) req.annotations = CC.annotations.map(a => ({ ...a }));
  return req;
}

// ---------------------------------------------------------------- 画图
function axisTicks(svg, X, labels, H, B = 24) {
  const n = labels.length;
  const idx = n <= 8 ? labels.map((_, i) => i) : [0, Math.round(n / 4), Math.round(n / 2), Math.round(3 * n / 4), n - 1];
  idx.forEach(i => { const t = svgEl("text", { x: X(i), y: H - B + 15, "text-anchor": "middle" }); t.textContent = labels[i]; svg.append(t); });
}
function stepPath(vals, X, Y) {
  let d = "", open = false;
  vals.forEach((v, i) => {
    if (v === null || v === undefined || !Number.isFinite(v)) { open = false; return; }
    const x0 = X(i - 0.5), x1 = X(i + 0.5), y = Y(v).toFixed(1);
    d += open ? `L${x0.toFixed(1)},${y}L${x1.toFixed(1)},${y}` : `M${x0.toFixed(1)},${y}L${x1.toFixed(1)},${y}`;
    open = true;
  });
  return d;
}
function svgText(svg, attrs, text) { const t = svgEl("text", attrs); t.textContent = text; svg.append(t); return t; }
function svgTitle(node, text) { const t = svgEl("title"); t.textContent = text; node.append(t); }
const clip = (s, n) => (String(s).length > n ? String(s).slice(0, n) + "…" : String(s));

// opts：height；xTitle / yTitle（轴标题，导出的图和报告里也带着）；
//       phase："phase1"（按 p.phase1 分第一/第二阶段）、"known"（全部第二阶段）、"all"（全部第一阶段）；
//       annotations（[{panel, i, i2, text}]，firstPanel 为真时没写 panel 的标注画在这张图上）；onPoint(i)（点击数据点，只在本页交互时给）
function ccPlot(p, opts = {}) {
  const { height = 230 } = opts;
  const plated = typeof Plates !== "undefined";
  const W = opts.width || (plated ? Plates.WIDE : 760), H = height + 16, L = 58, R = plated ? 92 : 78, T = 20, B = 40, n = p.y.length;
  const y2 = p.y2 || [];
  const vals = [...p.y, ...y2, ...(p.ucl || []), ...(p.lcl || []), ...(p.cl || [])].filter(Number.isFinite);
  let lo = vals.length ? Math.min(...vals) : 0, hi = vals.length ? Math.max(...vals) : 1;
  if (hi === lo) { hi += 1; lo -= 1; }
  const pad = (hi - lo) * 0.08; hi += pad; lo -= pad;
  const X = i => L + (W - L - R) * (n === 1 ? 0.5 : (i + 0.5) / n), Y = v => T + (H - T - B) * (1 - (v - lo) / (hi - lo));
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "data-plate": "chart" });
  svg.append(svgEl("rect", { x: L, y: T, width: W - L - R, height: H - T - B, fill: "#fff", stroke: "#dfe5e0" }));
  if (plated) Plates.zones(svg, p, { X, Y, L, R, T, B, W, H, lo, hi });
  const yt5 = plated ? Plates.ticks(lo, hi, H < 210 ? 3 : 5) : [0, 1, 2, 3, 4].map(k => lo + (hi - lo) * k / 4), ystep = yt5.length > 1 ? yt5[1] - yt5[0] : 0;
  yt5.forEach(v => {
    svg.append(svgEl("line", { x1: L, x2: W - R, y1: Y(v), y2: Y(v), stroke: "#eef2ef" }));
    svgText(svg, { x: L - 5, y: Y(v) + 4, "text-anchor": "end" }, plated && ystep && Math.abs(v) < 1e6 ? Plates.tickText(v, ystep) : fmtRes(v, (hi - lo) / 40, 3));
  });
  // 第一阶段 / 第二阶段（图上直接写明）
  const PH = plated ? "var(--fs-text)" : "var(--orange)";
  const mode = opts.phase || "phase1";
  // 给定全部参数（mode = known）时整张图都是第二阶段：即使面板里带着 phase1 也不画分界（以前先看 phase1 再看 mode）
  if (mode !== "known" && p.phase1 && p.phase1 < n) {
    const xb = X(p.phase1 - 0.5);
    svg.append(svgEl("rect", { x: xb, y: T, width: W - R - xb, height: H - T - B, fill: PH, "fill-opacity": 0.06, class: "ccph2" }));
    svg.append(svgEl("line", { x1: xb, x2: xb, y1: T, y2: H - B, stroke: PH, "stroke-dasharray": "4 3" }));
    // 两个阶段的名字写在分界线两侧；第一阶段很短时只写短名，再短就不写（第二阶段的名字和图注里都有）
    const left = xb - L, full = T_("第一阶段（估计控制限）", "Phase I (limits estimated)"), brief = T_("第一阶段", "Phase I"), wide = isEn() ? 150 : 136;
    if (left > 52) svgText(svg, { x: xb - 6, y: T - 7, "text-anchor": "end", class: "lbl", fill: PH }, left > wide ? full : brief);
    const right = W - R - xb;
    svgText(svg, { x: right > 110 ? xb + 6 : W - R, y: T - 7, "text-anchor": right > 110 ? "start" : "end", class: "lbl", fill: PH }, right > 110 ? T_("第二阶段（监控）", "Phase II (monitoring)") : T_("第二阶段", "Phase II"));
  } else if (mode === "known") {
    svgText(svg, { x: L + 4, y: T - 5, class: "lbl", fill: PH }, T_("第二阶段（控制限来自给定参数）", "Phase II (limits from given parameters)"));
  } else if (mode === "all") {
    svgText(svg, { x: L + 4, y: T - 5, class: "lbl", fill: PH }, T_("第一阶段（全部数据用来估计控制限）", "Phase I (all data used to estimate the limits)"));
  }
  // 阶段（Stages）分界与名称
  (p.stages || []).forEach((s, j) => {
    if (j > 0) svg.append(svgEl("line", { x1: X(s.start - 0.5), x2: X(s.start - 0.5), y1: T, y2: H - B, stroke: "#7b877e", "stroke-dasharray": "3 3" }));
    svgText(svg, { x: X(s.start - 0.5) + 3, y: T + 11, class: "lbl", fill: "#7b877e" }, clip(s.name, 14));
  });
  // 1σ、2σ 区（控制限对称且不变时画淡线，方便看规则 5–8）
  if (!plated && p.constant_limits && (p.tests || []).some(t => t >= 5) && p.cl && Number.isFinite(p.cl[0]) && Number.isFinite(p.ucl[0])) {
    const cl = p.cl[0], s = Number.isFinite(p.zone_sigma) ? p.zone_sigma : (p.ucl[0] - cl) / 3;   // 统计量的 σ：规则 1 改成 kσ 或上限被截断时不能反推
    [-2, -1, 1, 2].forEach(z => { const v = cl + z * s; if (v > lo && v < hi)
      svg.append(svgEl("line", { x1: L, x2: W - R, y1: Y(v), y2: Y(v), stroke: "#c9d6cd", "stroke-dasharray": "2 4" })); });
  }
  // 区间标注（画在数据下面）
  const anns = (opts.annotations || []).filter(a => (a.panel ? a.panel === p.key : !!opts.firstPanel));
  anns.filter(a => a.i2 !== undefined && a.i2 !== null && a.i < n).forEach((a, j) => {
    const x0 = X(a.i - 0.5), x1 = X(Math.min(a.i2, n - 1) + 0.5);
    svg.append(svgEl("rect", { x: x0, y: T, width: Math.max(2, x1 - x0), height: H - T - B, fill: "#d98c2b", "fill-opacity": 0.13, class: "ccann" }));
    const t = svgText(svg, { x: x0 + 3, y: T + 24 + 12 * (j % 3), class: "lbl ccann", fill: "#9a5b12" }, clip(a.text, 28));
    svgTitle(t, a.text);
  });
  [["ucl", "var(--bad)", "6 3", "UCL"], ["lcl", "var(--bad)", "6 3", "LCL"], ["cl", "var(--green)", "", "CL"]].forEach(([k, c, dash, name]) => {
    if (!p[k]) return;
    svg.append(svgEl("path", { d: stepPath(p[k], X, Y), fill: "none", stroke: c, "stroke-width": 1.2, "stroke-dasharray": dash }));
    const last = [...p[k]].reverse().find(Number.isFinite);
    if (last !== undefined) svgText(svg, { x: W - R + 4, y: Y(last) + 4, class: "lbl", fill: c }, `${name}=${fmtRes(last, (hi - lo) / 100, 4)}${p.constant_limits ? "" : "*"}`);
  });
  const line = (arr, col) => {
    let d = "", open = false;
    const gaps = new Set(p.gaps || []);   // 这些点前面有缺失值：在此断线（后端默认在缺失处断开）
    arr.forEach((v, i) => { if (!Number.isFinite(v)) { open = false; return; } if (gaps.has(i)) open = false;
      d += `${open ? "L" : "M"}${X(i).toFixed(1)},${Y(v).toFixed(1)}`; open = true; });
    svg.append(svgEl("path", { d, fill: "none", stroke: col, "stroke-width": 1.2, "stroke-linejoin": "round" }));
  };
  if (y2.length) line(y2, color(2));
  line(p.y, color(0));
  const flagged = new Map((p.flagged || []).map(f => [f.i, f.tests]));
  const excluded = new Set(p.excluded || []);
  const big = n <= 150;
  p.y.forEach((v, i) => { if (!Number.isFinite(v)) return;
    const f = flagged.get(i);
    if (excluded.has(i)) svg.append(svgEl("circle", { cx: X(i), cy: Y(v), r: 3.6, fill: "#fff", stroke: f ? "var(--bad)" : "#7b877e", "stroke-width": 1.4, class: "ccex" }));
    else if (plated && f && ((p.ucl && Number.isFinite(p.ucl[i]) && v > p.ucl[i]) || (p.lcl && Number.isFinite(p.lcl[i]) && v < p.lcl[i])))
      Plates.marker(svg, 3, X(i), Y(v), 4.4, "var(--bad)", { stroke: "#fff", "stroke-width": 0.8 });          // 超出控制限：菱形；只触发其他规则：圆点
    else if (f || big) svg.append(svgEl("circle", { cx: X(i), cy: Y(v), r: f ? 3.6 : n > 90 ? 2 : 2.6, fill: f ? "var(--bad)" : color(0), stroke: "#fff", "stroke-width": 0.6 }));
    if (f && !opts.notes && flagged.size <= 40) svgText(svg, { x: X(i), y: Y(v) - 6, "text-anchor": "middle", class: "lbl", fill: "var(--bad)" }, f.join(","));
  });
  if (big) y2.forEach((v, i) => { if (Number.isFinite(v)) svg.append(svgEl("circle", { cx: X(i), cy: Y(v), r: 2, fill: color(2) })); });
  // 点标注：小旗 + 文字（悬停看全文）
  anns.filter(a => (a.i2 === undefined || a.i2 === null) && a.i < n && Number.isFinite(p.y[a.i])).forEach((a, j) => {
    const x = X(a.i), y = Y(p.y[a.i]), up = y - T > 40;
    const ty = up ? y - 22 - 11 * (j % 2) : y + 26 + 11 * (j % 2);
    svg.append(svgEl("path", { d: `M${x.toFixed(1)},${(y + (up ? -5 : 5)).toFixed(1)}L${x.toFixed(1)},${(ty + (up ? 3 : -9)).toFixed(1)}`, stroke: "#9a5b12", "stroke-width": 0.8, class: "ccann" }));
    svg.append(svgEl("path", { d: `M${(x - 4).toFixed(1)},${(y - 8).toFixed(1)}L${x.toFixed(1)},${(y - 4).toFixed(1)}L${(x + 4).toFixed(1)},${(y - 8).toFixed(1)}Z`, fill: "#d98c2b", class: "ccann" }));
    const anchor = x > W - R - 80 ? "end" : x < L + 80 ? "start" : "middle";
    const t = svgText(svg, { x, y: ty, "text-anchor": anchor, class: "lbl ccann", fill: "#9a5b12" }, clip(a.text, 28));
    svgTitle(t, a.text);
  });
  if (plated && opts.notes) Plates.placeMarks(svg, p, opts.notes, { X, Y, L, R, T, B, W, H });
  // 可点击的透明热区（只在本页）
  if (typeof opts.onPoint === "function" && n <= 2000) p.y.forEach((v, i) => { if (!Number.isFinite(v)) return;
    const c = svgEl("circle", { cx: X(i), cy: Y(v), r: 6, fill: "transparent", class: "ccpt", "data-i": i });
    c.addEventListener("click", (ev) => { if (ev && ev.stopPropagation) ev.stopPropagation(); opts.onPoint(i); });
    svg.append(c);
  });
  if (plated) { const at = Plates.ticks(1, n, Math.max(4, Math.round((W - L - R) / 110))).filter(v => v >= 1 && v <= n && Number.isInteger(v));   // 刻度落在整数位置上（5、10、15……）
    at.forEach(v => { const t = svgText(svg, { x: X(v - 1), y: H - B + 16, "text-anchor": "middle" }, clip(p.x && p.x[v - 1] != null ? p.x[v - 1] : v, 12)); svg.append(svgEl("line", { x1: X(v - 1), x2: X(v - 1), y1: H - B, y2: H - B + 4, stroke: "var(--fs-text)" })); void t; });
    svg.append(svgEl("line", { x1: L, x2: W - R, y1: H - B, y2: H - B, stroke: "var(--fs-text)", "stroke-width": 1 })); }
  else axisTicks(svg, X, p.x, H, B);
  // 悬停十字线和数值提示用（ux.js 读取；不进导出文件）
  svg._hv = { n, X, Y, top: T, bottom: H - B, left: L, right: W - R, xLabel: i => (p.x && p.x[i] != null ? p.x[i] : i + 1), flagged, res: (hi - lo) / 1000,
    series: [{ name: T_("统计量", "Statistic"), ys: p.y }, { name: "UCL", ys: p.ucl || [] }, { name: "CL", ys: p.cl || [] }, { name: "LCL", ys: p.lcl || [] }] };
  // 轴标题
  svgText(svg, { x: (L + W - R) / 2, y: H - 4, "text-anchor": "middle", class: "lbl axis-title" }, opts.xTitle || T_("观测序号", "Observation"));
  const yt = opts.yTitle || (isEn() ? p.en : p.zh) || T_("统计量", "Statistic");
  const ym = (T + H - B) / 2;
  svgText(svg, { x: 14, y: ym, "text-anchor": "middle", class: "lbl axis-title", transform: `rotate(-90 14 ${ym})` }, clip(yt, 24));
  return svg;
}

function runPlot(r, opts = {}) {
  const p = { key: "run", zh: "数据", en: "Data", y: r.y, x: r.x, cl: r.y.map(() => r.median), ucl: r.y.map(() => null), lcl: r.y.map(() => null), flagged: [], tests: [], constant_limits: true };
  return ccPlot(p, { ...opts, phase: "none", yTitle: opts.yTitle || (r.input && r.input.column) || T_("数据", "Data") });
}

function paretoPlot(r) {
  const W = 760, H = 296, L = 62, R = 66, T = 14, B = 64, bars = r.bars, n = bars.length;
  const top = r.total;
  const X = i => L + (W - L - R) * i / n, bw = (W - L - R) / n, Y = v => T + (H - T - B) * (1 - v / top), Yp = v => T + (H - T - B) * (1 - v / 100);
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img" });
  svg.append(svgEl("rect", { x: L, y: T, width: W - L - R, height: H - T - B, fill: "#fff", stroke: "#dfe5e0" }));
  // 左轴是频数：刻度取整数，不写 93.75 这种数
  (typeof Plates !== "undefined" ? Plates.ticks(0, top, 5) : [0, top / 2, top]).forEach(v => svgText(svg, { x: L - 5, y: Y(v) + 4, "text-anchor": "end" }, fmt(v, 3)));
  [0, 0.25, 0.5, 0.75, 1].forEach(f => {
    svg.append(svgEl("line", { x1: L, x2: W - R, y1: Y(top * f), y2: Y(top * f), stroke: "#eef2ef" }));
    svgText(svg, { x: W - R + 5, y: Yp(100 * f) + 4 }, `${100 * f}%`);
  });
  svg.append(svgEl("line", { x1: L, x2: W - R, y1: Yp(80), y2: Yp(80), stroke: "var(--orange)", "stroke-dasharray": "4 3" }));
  bars.forEach((b, i) => {
    svg.append(svgEl("rect", { x: X(i) + bw * 0.12, y: Y(b.count), width: bw * 0.76, height: Y(0) - Y(b.count), fill: i < r.vital_few ? color(0) : "#b7c7bd" }));
    svgText(svg, { x: X(i) + bw / 2, y: H - B + 14, "text-anchor": "end", transform: `rotate(-35 ${X(i) + bw / 2} ${H - B + 14})` },
      b.other ? "其他" : (b.name.length > 10 ? b.name.slice(0, 10) + "…" : b.name));
  });
  const d = bars.map((b, i) => `${i ? "L" : "M"}${(X(i) + bw / 2).toFixed(1)},${Yp(b.cum_pct).toFixed(1)}`).join("");
  svg.append(svgEl("path", { d, fill: "none", stroke: "var(--orange)", "stroke-width": 1.6 }));
  bars.forEach((b, i) => svg.append(svgEl("circle", { cx: X(i) + bw / 2, cy: Yp(b.cum_pct), r: 2.6, fill: "var(--orange)" })));
  const ym = (T + H - B) / 2;
  svgText(svg, { x: 14, y: ym, "text-anchor": "middle", class: "lbl axis-title", transform: `rotate(-90 14 ${ym})` }, T_("频数", "Count"));
  svgText(svg, { x: W - 12, y: ym, "text-anchor": "middle", class: "lbl axis-title", transform: `rotate(90 ${W - 12} ${ym})` }, T_("累计百分比", "Cumulative %"));
  return svg;
}

// ---------------------------------------------------------------- 显示结果
// 每个面板下面写明本图实际套用了哪些规则（极差、标准差、计数型图只做 1–4；G、T 只做 1、2；EWMA 等只判控制限）
function rulesLine(p) {
  const tt = p.tests_text || (p.tests || []).map(t => ({ t, zh: `规则 ${t}`, en: `rule ${t}` }));
  if (!tt.length) return null;
  const txt = tt.map(d => (p.custom_rule ? "" : `${d.t}. `) + (isEn() ? d.en : d.zh)).join(isEn() ? "; " : "；");
  let note = "";
  if (p.tests_note) note = isEn() ? ` (${p.tests_note[1]})` : `（${p.tests_note[0]}）`;
  else if (["R", "S", "MR", "P", "NP", "U", "C", "P′", "U′"].includes(p.key)) note = T_("（这类图只做所选规则中的 1–4）", " (this kind of chart uses only the selected rules among 1–4)");
  return mathInto(el("p", { class: "small ccrules", "data-noi18n": "1" }), T_(`本图套用的判异规则：${txt}${note}`, `Rules applied on this chart: ${txt}${note}`), { live: false });
}
function phaseMode(r) {
  const e = r.estimates || {};
  if (r.params_given === "all") return "known";
  if (r.params_given === undefined && (r.limits_from === "known" || e.mean_known || e.sigma_known || e.p_known || e.theta0_known)) return "known";
  return e.phase1 ? "phase1" : "all";
}
const ccUnit = (r) => ((r.axis && r.axis.unit) === "子组" ? "子组" : "点");
const ccUnitEn = (r) => ((r.axis && r.axis.unit) === "子组" ? "subgroups" : "points");
function estRows(r) {
  const e = r.estimates || {}, rows = [];
  const add = (k, v) => { if (v !== undefined && v !== null && v !== "") rows.push([k, v]); };
  const eRes = (e.sigma > 0 ? e.sigma : (e.sigma_within > 0 ? e.sigma_within : 0)) / 1000;   // 位置量按 σ 的尺度显示
  // MR 单图的中心线是 MR̄、CUSUM 的中心线是 0：数据均值不是这两张图的中心线（g2-02）
  const meanLbl = r.chart === "mr" ? T_("过程均值（不画在 MR 图上）", "Process mean (not plotted on the MR chart)")
    : r.chart === "cusum" ? T_("目标值 μ₀（CUSUM 图中心线为 0）", "Target μ₀ (the CUSUM centre line is 0)") : "中心线（均值）";
  if (e.mean !== undefined && e.mean !== null && !["p", "np", "u", "c", "laney_p", "laney_u"].includes(r.chart)) add(meanLbl, fmtRes(e.mean, eRes, 4));
  if (e.center !== undefined) add(e.np_center !== undefined ? pickLang(e, "center_label") : T_(`中心线 ${e.center_label}`, `Centre line ${e.center_label_en || e.center_label}`), e.center);
  if (e.np_center !== undefined) add("NP 图中心线 n·p̄", e.np_center);
  if (e.sigma !== undefined && e.sigma !== null) add("σ", `${fmt(e.sigma)}（${(isEn() && e.sigma_method_en) || e.sigma_method}）`);
  if (e.sigma_within !== undefined) add("组内 σ", `${fmt(e.sigma_within)}（${(isEn() && e.sigma_within_method_en) || e.sigma_within_method}）`);
  if (e.sigma_between !== undefined) add("组间 σ", e.sigma_between);
  if (e.sigma_bw_total !== undefined) add("组间/组内合成 σ", e.sigma_bw_total);
  if (e.lam !== undefined) add("λ / L", `${e.lam} / ${e.L}`);
  if (r.chart === "cusum" && e.k !== undefined) add("k / h / FIR", `${e.k} / ${e.h} / ${e.fir}`);
  if (e.K !== undefined) add("K / H（数据单位）", `${fmt(e.K)} / ${fmt(e.H)}`);
  if (e.span !== undefined) add("跨度 w", e.span);
  if (e.arl0 !== undefined && e.arl0 !== null) add("本图的在控 ARL₀", e.arl0_method ? (isEn() ? `${fmt(e.arl0, 4)} (${e.arl0_method_en || e.arl0_method})` : `${fmt(e.arl0, 4)}（${e.arl0_method}）`) : fmt(e.arl0, 4));
  if (r.arl0 && r.arl0.arl) add("所选判异规则的在控 ARL₀", `${fmt(r.arl0.arl, 4)}${r.arl0.se ? ` ± ${fmt(r.arl0.se, 2)}` : ""}`);
  if (e.p_event !== undefined) add("事件概率 p̂", e.p_event);
  if (e.gbar !== undefined) add("平均间隔 ḡ", e.gbar);
  if (e.shape !== undefined) add("Weibull 形状 / 尺度", `${fmt(e.shape)} / ${fmt(e.scale)}`);
  if (e.mean_time !== undefined) add("平均间隔时间", e.mean_time);
  if (e.limits) add("控制限", (isEn() && e.limits_en) || e.limits);
  if (e.theta0 !== undefined) add("目标中位数 θ₀", `${fmt(e.theta0)}${e.theta0_known ? "" : "（由数据估计）"}`);
  if (e.alpha_theta_estimated !== undefined && e.alpha_theta_estimated !== null)
    add("第二阶段平均误报率（计入 θ₀ 的估计误差）", `${fmt(e.alpha_theta_estimated, 4)}${e.alpha_theta_estimated_note ? `（${e.alpha_theta_estimated_note}）` : ""}`);
  if (e.alpha_actual !== undefined) add(e.alpha_actual_varies ? "平均单点误报率（各子组有效大小不同）/ 名义值" : "实际误报率 / 名义值", `${fmt(e.alpha_actual, 4)} / ${fmt(e.alpha_target, 4)}`);
  if (e.arl0_sequence !== undefined && e.arl0_sequence !== null && (e.arl0 === null || e.arl0 === undefined)) add("在控 ARL₀（按本次各子组有效大小依次循环计算，近似）", fmt(e.arl0_sequence, 4));
  if (e.n_vars) add("变量", (e.variables || []).join("、"));
  if (e.ucl_phase1 !== undefined && r.chart !== "gv") add("T² 上限（第一阶段 / 第二阶段）", `${fmt(e.ucl_phase1)} / ${fmt(e.ucl_phase2)}`);
  if (e.b1 !== undefined) add("b₁ / b₂ / |S̄|", `${fmt(e.b1)} / ${fmt(e.b2)} / ${fmt(e.det_S)}`);
  if (e.n_subgroups) add("子组数", e.n_subgroups);
  if (e.subgroup_size_range) add("子组大小", e.subgroup_size_range[0] === e.subgroup_size_range[1] ? e.subgroup_size_range[0] : e.subgroup_size_range.join("–"));
  if (e.n_points) add("点数", e.n_points);
  if (e.phase1 && phaseMode(r) !== "known") add(ccUnit(r) === "子组" ? "估计控制限所用的子组" : "估计控制限所用的点", `前 ${e.phase1} 个`);
  if (e.n_excluded) add("剔除的点数", e.n_excluded);
  if (e.n_stages) add("阶段数", e.n_stages);
  if (e.lag1 !== undefined && e.lag1 !== null) add(ccUnit(r) === "子组" ? "子组均值的一阶自相关" : "一阶自相关", e.lag1);   // 有子组时算的是子组均值序列的（H109）
  if (e.dispersion !== undefined) add(mathInto(el("span"), "离散比 $\\sigma_z$（≈1 正常）"), e.dispersion);
  if (e.sigma_z !== undefined) add(mathInto(el("span"), "Laney 调整系数 $\\sigma_z$"), e.sigma_z);
  if (e.n_parts) add("品种数", e.n_parts);
  if (r.transform) add("变换", r.transform.kind === "boxcox" ? `Box-Cox λ = ${fmt(r.transform.lambda_used, 4)}`
    : `Johnson ${r.transform.family || ""}${r.transform.p_after !== undefined ? `（AD p = ${fmt(r.transform.p_after, 3)}）` : ""}`);
  return rows;
}

// opts.interactive：本页的结果（可以点点、加标注、剔除）；“一键流程”等其他地方只画图和表
function renderCc(r, out, opts = {}) {
  ccStyle();
  const interactive = !!opts.interactive;
  const name = L_(r.chart_name);
  const col = r.input.column || (r.input.columns || []).join("、") || "";
  out.append(el("h2", {}, `${name}${isEn() ? ": " : "："}${col}`));
  const xTitle = r.axis ? L_(r.axis.x) : T_("观测序号", "Observation");
  if (r.chart === "pareto") {
    out.append(figure("帕累托图", paretoPlot(r)));
    out.append(table(["类别", "频数", "占比 %", "累计 %"], r.bars.map(b => [b.other ? "其他" : b.name, b.count, b.pct, b.cum_pct]), { digits: 2 }));
    return;
  }
  if (r.chart === "run") {
    out.append(figure("运行图", runPlot(r, { xTitle })));
    const mr = r.median_runs || {}, ud = r.updown_runs || {};
    out.append(table(["检验", "观测游程数", "期望游程数", "p 值"], [
      ["聚集（围绕中位数的游程太少）", mr.observed, mr.expected, mr.p_clustering],
      ["混合（围绕中位数的游程太多）", mr.observed, mr.expected, mr.p_mixtures],
      ["趋势（上下游程太少）", ud.observed, ud.expected, ud.p_trends],
      ["振荡（上下游程太多）", ud.observed, ud.expected, ud.p_oscillation]], { digits: 4 }));
    return;
  }
  const lg = el("div", { class: "legend" }); const plated = typeof Plates !== "undefined"; if (!plated) out.append(lg);
  const legend = [["数据点", color(0)], ["中心线 CL", "var(--green)"], ["控制限 UCL / LCL", "var(--bad)"], ["触发规则的点（数字为规则号）", "var(--bad)"]];
  if ((r.excluded_points || []).length) legend.push(["空心点：已剔除，不参与估计控制限", "#7b877e"]);
  if ((r.annotations || []).length) legend.push(["橙色：标注", "#d98c2b"]);
  if (r.panels.some(p => p.y2)) legend.push(["下侧累积和 −C⁻", color(2)]);
  legend.forEach(([t, c]) => { const s = el("span", {}, t); s.style.setProperty("--c", c); lg.append(s); });
  const mode = phaseMode(r);
  const nEx = (r.excluded_points || []).length;
  const phaseTxt = mode === "known"
    ? T_("控制限来自你给定的历史或标准参数：整张图都是第二阶段（监控）。", "Limits come from the historical or standard parameters you entered: the whole chart is phase II (monitoring).")
    : mode === "phase1"
      ? T_(`第一阶段：前 ${r.estimates.phase1} 个${ccUnit(r)}${nEx ? "（剔除的除外）" : ""}估计控制限；之后是第二阶段（用这组控制限监控）。`,
        `Phase I: the first ${r.estimates.phase1} ${ccUnitEn(r)}${nEx ? " (except excluded ones)" : ""} estimate the limits; the rest is phase II (monitoring with those limits).`)
      : T_(`第一阶段（回顾性分析）：全部${ccUnit(r)}${nEx ? "（剔除的除外）" : ""}都用来估计控制限。`,
        `Phase I (retrospective): all ${ccUnitEn(r)}${nEx ? " (except excluded ones)" : ""} are used to estimate the limits.`);
  const partTxt = r.params_given === "partial" ? T_("部分参数用了你给定的值，其余参数从上述数据估计。", " Some parameters use the values you entered; the rest are estimated from the data above.") : "";
  const allTxt = r.phase1_all ? T_(`（“用前 ${r.phase1_all} 个估计控制限”等于全部${ccUnit(r)}数：没有第二阶段（监控段）。要留监控段请填小于 ${r.phase1_all} 的数。）`,
    ` ('First ${r.phase1_all}' equals all ${ccUnitEn(r)}: there is no phase II (monitoring) segment. Enter fewer than ${r.phase1_all} to keep one.)`) : "";
  const ignTxt = r.phase1_ignored ? T_(`（“用前 ${r.phase1_ignored} 个估计控制限”的设置没有用到：不需要估计任何参数。）`, ` (The 'first ${r.phase1_ignored} estimate the limits' setting was not used: nothing needs estimating.)`) : "";
  if (!plated) out.append(el("p", { class: "small", "data-noi18n": "1" }, phaseTxt + allTxt + partTxt + ignTxt + (interactive ? T_(" 点图上的点可以剔除 / 恢复它，或加标注。", " Click a point to exclude / restore it or to annotate it.") : "")));
  const anns = r.annotations || [];
  const notes = plated ? Plates.ruleNotes(r) : null, figs = [], rules = [];
  r.panels.forEach((p, j) => {
    let fig = null;
    const svg = ccPlot(p, { height: plated ? (j === 0 ? (r.panels.length > 1 ? 262 : 300) : 172) : r.panels.length > 1 ? 210 : 250, notes, xTitle, yTitle: isEn() ? p.en : p.zh, phase: mode,
      annotations: anns, firstPanel: j === 0, onPoint: interactive ? (i => ccPointMenu(r, p, i, fig)) : null });
    fig = figure(panelTitle(p), svg);
    const rl = rulesLine(p);
    if (plated) { figs.push({ fig, wide: true }); if (rl) { if (r.panels.length > 1) rl.prepend(`${String.fromCharCode(97 + j)}${isEn() ? ": " : "，"}`); rules.push(rl); } } else { out.append(fig); if (rl) out.append(rl); }
  });
  if (plated) ccPlate(r, out, { figs, rules, notes, xTitle, lead: phaseTxt + allTxt + partTxt + ignTxt, interactive });
  if (r.panels.some(p => !p.constant_limits)) out.append(el("p", { class: "small" }, "控制限随样本量变化（标 * 的数值是最后一个点的控制限）。"));
  ccNotices(r, out, interactive);
  out.append(table(["项目", "值"], estRows(r), { wrap: [1] }));
  const p0 = r.panels[0];
  if (p0 && p0.stages && p0.stages.length > 1) {
    out.append(el("h3", {}, "各阶段的控制限"));
    out.append(table(["阶段名称", "点数", "CL", "UCL", "LCL"], p0.stages.map(s => [s.name, s.end - s.start + 1, s.cl, s.ucl, s.lcl]), { digits: 4 }));
  }
  if (r.parts) out.append(table(["品种", "点数", "均值", "σ"], r.parts.map(q => [q.part, q.n, q.mean, q.sigma])));
  const sh = r.panels.flatMap(p => p.shifts || []);
  if (sh.length) {
    out.append(el("h3", {}, "CUSUM 报警与偏移估计"));
    out.append(table(["报警位置", "方向", "偏移可能开始于", "偏移后均值估计"],
      sh.slice(0, 20).map(s => [s.label, s.side === "up" ? "上升" : "下降", s.start, s.mean_est]), { digits: 4 }));
  }
  const ct = r.panels.flatMap(p => p.contributions || []);
  if (ct.length) {
    out.append(el("h3", {}, "T² 报警的变量贡献（前 3 位）"));
    out.append(table(["子组", "贡献最大的变量（占 T² 的比例）"],
      ct.slice(0, 20).map(c => [c.label, c.top.map(t => `${t.var} ${t.share === null || t.share === undefined ? "—" : fmt(100 * t.share, 3) + "%"}`).join("；")]), { wrap: [1] }));
  }
  ccLogTable(out, interactive ? CC.log : (r.rounds || []).map(x => ({ src: "auto", ...x })));
  if (anns.length) {
    out.append(el("h3", {}, "图上的标注"));
    out.append(table(["图", "点", "标注"], anns.map(a => {
      const p = r.panels.find(q => q.key === a.panel) || r.panels[0];
      const lab = i => (p.x[i] !== undefined ? p.x[i] : i + 1);
      return [panelTitle(p), a.i2 !== undefined && a.i2 !== null ? `${lab(a.i)}–${lab(a.i2)}` : lab(a.i), a.text];
    })));
  }
  const flagRows = [];
  r.panels.forEach(p => (p.flagged || []).forEach(f => flagRows.push([panelTitle(p), f.label, f.value, f.tests.join("、")])));
  if (flagRows.length) {
    out.append(el("h2", { style: "margin-top:var(--sp3)" }, `触发判异规则的点（${flagRows.length}）`));
    out.append(table(["图", "点", "值", "规则"], flagRows.slice(0, 60)));
    if (flagRows.length > 60) out.append(el("p", { class: "small" }, `只列出前 60 个，共 ${flagRows.length} 个。`));
  }
}

// 期刊图版（plates.js）：控制图之后补两张小图（点的分布与控制限、每条规则在哪些点触发），下面一段图注；规则编号放进页边注
function ccPlate(r, out, { figs, rules, notes, xTitle, lead, interactive }) {
  const p0 = r.panels[0], short = p => (isEn() ? p.en : p.zh);
  figs.push(figure(T_(`${short(p0)}的分布与控制限`, `Distribution of ${short(p0)} and the limits`), Plates.distPlot(p0)));
  figs.push(figure(T_("每条规则在哪些点触发", "Where each rule fires"), Plates.rulePlot(r, notes, { xTitle })));
  const two = p0.phase1 && p0.phase1 < p0.y.length && phaseMode(r) === "phase1", letters = (k) => String.fromCharCode(97 + k), k = r.panels.length;
  const sym = !!Plates.sigmaOf(p0);
  const cap = [lead,
    el("p", {}, T_(`蓝色虚线为控制限，灰色实线为中心线${sym ? "；浅蓝带由内到外是离中心线 1–2σ、2–3σ 的范围" : ""}，浅红是控制限以外；朱红菱形为超出控制限的点，朱红圆点为只触发其他规则的点，编号 ①②③ 对应右边的说明。`,
      `Blue dashes: control limits; grey line: centre line${sym ? "; light blue bands: 1–2σ and 2–3σ from the centre" : ""}; light red: beyond the limits; red diamonds: points beyond the limits; red dots: points flagged only by other rules; numbers ①②③ refer to the notes.`)
      + ((r.excluded_points || []).length ? T_("空心点已剔除，不参与估计控制限。", " Open circles are excluded from the estimates.") : "")
      + ((r.annotations || []).length ? T_("赭色文字是你加的标注。", " Ochre text: your annotations.") : "")
      + (r.panels.some(p => p.y2) ? T_("第二条线为下侧累积和 −C⁻。", " Second line: lower cumulative sum −C⁻.") : "")
      + T_(`${letters(k)}，${two ? "灰色为第一阶段的点，深色为第二阶段的点" : "柱高为点数"}${sym ? "，曲线为按控制限的中心和 σ 画的正态密度" : ""}。`,
        ` ${letters(k)}: ${two ? "grey bars, phase I points; dark bars, phase II points" : "bar height, number of points"}${sym ? "; curve, normal density with the centre and σ implied by the limits" : ""}.`)
      + (interactive ? T_("点图上的点可以剔除 / 恢复它，或加标注。", " Click a point to exclude / restore it or to annotate it.") : "")),
    ...rules];
  out.append(Plates.plate(figs, cap));
  const nb = Plates.notesBlock(notes, short); if (nb) out.append(nb);
}

// 不完整子组、自相关：说清楚，并给出下一步的按钮
function ccNotices(r, out, interactive) {
  const rr = r.row_range;
  if (rr && rr.of) out.append(el("p", { class: "small ccnote", "data-noi18n": "1" }, T_(`只画了第 ${rr.from}–${rr.to} 行（数据共 ${rr.of} 行）；横轴是原来的行号。要画别的一段，改“只画这几行”。`,
    `Only rows ${rr.from}–${rr.to} are plotted (the data have ${rr.of} rows); the x axis shows the original row numbers. Change “Plot only these rows” to plot another part.`)));
  const ms = r.missing;
  if (ms && ms.note) {   // 单值数据有缺失值：说明怎么处理的，可以切换“在缺失处断开 / 跨缺失连接”
    const box = el("div", { class: "ccnote small", "data-noi18n": "1" });
    box.append(el("span", {}, T_(ms.note.zh, ms.note.en)));
    if (interactive) {
      const conn = ms.mode === "connect";
      const b = el("button", { class: "btn-small", type: "button" }, conn ? T_("改回在缺失处断开并重算", "Break at gaps and recompute") : T_("改为跨缺失连接并重算", "Join across gaps and recompute"));
      b.onclick = () => { CC.missing = conn ? "break" : "connect"; ccRunNow(); };
      box.append(" ", b);
    }
    out.append(box);
  }
  const sg = r.subgroups || {};
  if (sg.dropped && sg.dropped.length) {
    const box = el("div", { class: "ccnote small", "data-noi18n": "1" });
    const labs = sg.dropped.slice(0, 6).map(d => d.label).join(isEn() ? ", " : "、") + (sg.dropped.length > 6 ? "…" : "");
    box.append(el("span", {}, T_(`有 ${sg.dropped.length} 个子组只有 1 个有效值，没有画进图里（子组 ${labs}）。`,
      `${sg.dropped.length} subgroup(s) had a single valid value and were left out (subgroup ${labs}).`)));
    if (interactive && $("ccPartial") && $("ccSubMode").value === "size") {
      const b = el("button", { class: "btn-small", id: "ccKeepPartial", type: "button" }, T_("保留它们（子组大小可变）并重算", "Keep them (variable size) and recompute"));
      b.onclick = () => { $("ccPartial").value = "include"; ccRunNow(); };
      box.append(" ", b);
    }
    out.append(box);
  } else if (sg.last_partial && sg.last_partial.kept && sg.last_partial.n < sg.last_partial.size) {
    out.append(el("p", { class: "small ccnote", "data-noi18n": "1" }, T_(`最后一个子组只有 ${sg.last_partial.n} 个值（不足 ${sg.last_partial.size} 个），按它自己的子组大小画（控制限更宽）。`,
      `The last subgroup has only ${sg.last_partial.n} values (fewer than ${sg.last_partial.size}); it is plotted with its own, wider limits.`)));
  }
  const lag = (r.estimates || {}).lag1;
  if (lag !== undefined && lag !== null && Math.abs(lag) >= 0.3 && r.input && r.input.column) {
    const box = el("div", { class: "ccnote small", "data-noi18n": "1" });
    const sub = ccUnit(r) === "子组";
    box.append(el("span", {}, T_(`${sub ? "子组均值" : "数据"}有明显自相关（${sub ? "子组均值的" : ""}一阶自相关 ${fmt(lag, 2)}），控制图会误报或漏报。可以先用 ARIMA 模型去掉自相关，再看残差控制图。`,
      `The ${sub ? "subgroup means are" : "data are"} autocorrelated (lag-1 autocorrelation${sub ? " of the subgroup means" : ""} ${fmt(lag, 2)}), so the chart will misfire. Remove the autocorrelation with an ARIMA model first and chart the residuals.`)));
    if (interactive) {
      const b = el("button", { class: "btn-small", id: "ccToForecast", type: "button" }, T_("去“预测”页画 ARIMA 残差控制图", "Open the ARIMA residual chart on the Forecast page"));
      b.onclick = () => ccGoForecast(r);
      box.append(" ", b);
    }
    out.append(box);
  }
}

// 带上数据集和列，切到“预测”页、选 ARIMA 并运行（那里会画残差的 I-MR 控制图）
function ccGoForecast(r) {
  if (!$("fcDs")) return false;
  const ds = ccDs && ccDs.id;
  if (ds && [...$("fcDs").options].some(o => o.value === ds)) { $("fcDs").value = ds; $("fcDs").dispatchEvent(new Event("change", { bubbles: true })); }
  if ($("fcCol") && [...$("fcCol").options].some(o => o.value === r.input.column)) $("fcCol").value = r.input.column;
  if ($("fcModel")) { $("fcModel").value = "arima"; $("fcModel").dispatchEvent(new Event("change", { bubbles: true })); }
  goPage("forecast");
  if ($("fcRun")) setTimeout(() => $("fcRun").click(), 50);
  return true;
}

function ccLogTable(out, rows) {
  if (!rows || !rows.length) return;
  const box = el("div", { class: "panel", id: "ccLogBox" });
  box.append(el("h3", {}, "剔除失控点、重算控制限的记录"));
  box.append(table(["轮次", "新剔除的点", "累计剔除", "控制限（CL / UCL / LCL）"],
    rows.map((x, j) => [x.src === "auto" ? (x.round ? `自动第 ${x.round} 轮` : "剔除前") : (j ? `第 ${j} 次` : "剔除前"),
      (x.excluded_new || []).join("、") || (x.error ? x.error : "—"), x.n_excluded === undefined ? "—" : x.n_excluded,
      (x.limits || []).map(l => { const q = resOf([l.cl, l.ucl, l.lcl], 300);
        return `${l.panel}: ${fmtRes(l.cl, q, 4)} / ${fmtRes(l.ucl, q, 4)} / ${fmtRes(l.lcl, q, 4)}`; }).join("；")])));
  out.append(box);
  if (typeof makeCollapsible === "function") makeCollapsible(box, { key: "cc:log" });
}

// ---------------------------------------------------------------- 点一个点：剔除 / 恢复、加标注
function parseExcl(text) {
  const out = new Set();
  String(text || "").split(/[,，;；\s]+/).forEach(part => {
    const m = part.match(/^(\d+)\s*[-–~～]\s*(\d+)$/);
    if (m) { for (let i = +m[1]; i <= +m[2] && i - +m[1] < 5000; i++) out.add(i); }
    else if (/^\d+$/.test(part)) out.add(+part);
  });
  return [...out].sort((a, b) => a - b);
}
function formatExcl(list) {
  const s = [...new Set(list)].sort((a, b) => a - b), out = [];
  for (let i = 0; i < s.length; i++) {
    let j = i; while (j + 1 < s.length && s[j + 1] === s[j] + 1) j++;
    out.push(j - i >= 2 ? `${s[i]}-${s[j]}` : s.slice(i, j + 1).join(", ")); i = j;
  }
  return out.join(", ");
}
function ccPointMenu(r, p, i, fig) {
  const old = $("ccPointBox"); if (old) old.remove();
  const box = el("div", { class: "ccpoint", id: "ccPointBox", "data-noi18n": "1" });
  const excl = new Set(parseExcl($("ccExclude").value));
  const isEx = excl.has(i + 1);
  box.append(el("b", {}, T_(`第 ${p.x[i]} 点（${panelTitle(p)}，值 ${fmtRes(p.y[i], resOf(p.y), 5)}）`, `Point ${p.x[i]} (${panelTitle(p)}, value ${fmtRes(p.y[i], resOf(p.y), 5)})`)),
    el("span", { class: "small" }, isEx ? T_("　已剔除", "  excluded") : ""));
  const r1 = el("div", { class: "row2" });
  const exOk = !(r.limits_from === "known" || phaseMode(r) === "known");
  const exBtn = el("button", { class: "btn-small", id: "ccPointEx", type: "button" }, isEx ? T_("恢复这个点并重算", "Restore and recompute") : T_("剔除这个点并重算", "Exclude and recompute"));
  if (!exOk) { exBtn.disabled = true; exBtn.title = T_("控制限来自给定参数，剔除点不改变控制限", "Limits come from given parameters; excluding points changes nothing"); }
  exBtn.onclick = () => {
    if (isEx) excl.delete(i + 1); else excl.add(i + 1);
    $("ccExclude").value = formatExcl([...excl]);
    CC.pendingLog = isEx ? { excluded_new: [T_(`恢复 ${p.x[i]}`, `restored ${p.x[i]}`)] } : { excluded_new: [String(p.x[i])] };
    ccRunNow();
  };
  r1.append(exBtn);
  const r2 = el("div", { class: "row2" });
  const txt = el("input", { type: "text", id: "ccAnnText", maxlength: "200", placeholder: T_("标注文字，如：换料、调机、新操作员", "Note, e.g. new material, adjustment, new operator") });
  const to = el("input", { type: "number", id: "ccAnnTo", min: String(i + 2), step: "1", placeholder: T_("到第几点", "to point") });
  const add = el("button", { class: "btn-small primary", id: "ccAnnAdd", type: "button" }, T_("加标注", "Add note"));
  add.onclick = () => {
    const t = String(txt.value || "").trim(); if (!t) { if (txt.focus) txt.focus(); return; }
    const a = { panel: p.key, i, text: t.slice(0, 200) };
    const j = Number(to.value);
    if (String(to.value).trim() !== "" && Number.isFinite(j) && j - 1 > i) a.i2 = Math.min(j - 1, p.y.length - 1);
    ccSetAnnotations([...CC.annotations, a]);
  };
  r2.append(txt, el("span", { class: "small" }, T_("区间标注到第", "Range to point")), to, add);
  box.append(r1, r2);
  CC.annotations.forEach((a, k) => {
    if (a.panel !== p.key || !(a.i === i || (a.i2 !== undefined && a.i2 !== null && a.i <= i && i <= a.i2))) return;
    const row = el("div", { class: "row2 small" });
    const del = el("button", { class: "btn-small", type: "button" }, T_("删除这条标注", "Delete note"));
    del.onclick = () => ccSetAnnotations(CC.annotations.filter((_, q) => q !== k));
    row.append(el("span", {}, `“${a.text}”`), del);
    box.append(row);
  });
  if (fig && fig.parentNode) fig.parentNode.insertBefore(box, fig.nextSibling); else $("ccOut").prepend(box);
  if (typeof makeClosable === "function") makeClosable(box, { onClose: () => box.remove() });
  if (txt.focus) txt.focus();
  return box;
}
// 标注改了：结果、报告用的请求记录、导出用的页面结果都跟着更新，图重画
function ccSetAnnotations(list) {
  CC.annotations = list.map(a => ({ ...a }));
  if (!CC.last) return;
  CC.last.annotations = CC.annotations.map(a => ({ ...a }));
  if (CC.req) {
    CC.req = { ...CC.req };
    if (CC.annotations.length) CC.req.annotations = CC.last.annotations; else delete CC.req.annotations;
    if (typeof recordCall === "function") recordCall("/api/stats/chart", CC.req);
    if (typeof ResultState !== "undefined" && ResultState.setRequest) ResultState.setRequest("cc", "/api/stats/chart", CC.req);
  }
  if (typeof recordResult === "function") recordResult("/api/stats/chart", CC.last);
  if (typeof registerPageResult === "function") registerPageResult("cc", CC.req, CC.last);
  ccShow(CC.last);
}
function ccShow(r) {
  const out = $("ccOut");
  out.innerHTML = "";
  renderCc(r, out, { interactive: true });
  out.prepend(insightBlock(r.interpretation, "control_chart", r));
  $("ccIterate").disabled = !ccPhase1Signals(r).length || phaseMode(r) === "known";
}
// 第一阶段里触发规则、还没剔除的点（下标从 0 起）
function ccPhase1Signals(r, which) {
  const p1 = (r.estimates || {}).phase1, ex = new Set((r.excluded_points || []).map(v => v - 1));
  const w = which || $("ccAutoRules").value;
  const pts = new Set();
  (r.panels || []).forEach(p => (p.flagged || []).forEach(f => {
    if (p1 && f.i >= p1) return;
    if (w === "1" && !f.tests.includes(1)) return;
    if (!ex.has(f.i)) pts.add(f.i);
  }));
  return [...pts].sort((a, b) => a - b);
}
function lastLimits(r) {
  const last = a => [...(a || [])].reverse().find(v => v !== null && v !== undefined);
  return (r.panels || []).map(p => ({ panel: p.key, cl: last(p.cl), ucl: last(p.ucl), lcl: last(p.lcl) }));
}

// “剔除失控点后重算”：把第一阶段里触发规则的点加进剔除列表，重算一次，并记一笔
async function ccIterateOnce() {
  const r = CC.last; if (!r) return;
  const pts = ccPhase1Signals(r);
  if (!pts.length) { $("ccMsg").className = "msg"; $("ccMsg").textContent = T_("第一阶段已经没有新的失控点。", "No new phase I signals."); return; }
  const lab = r.panels[0].x;
  const excl = new Set(parseExcl($("ccExclude").value));
  pts.forEach(i => excl.add(i + 1));
  $("ccExclude").value = formatExcl([...excl]);
  CC.pendingLog = { excluded_new: pts.map(i => String(lab[i])) };
  await ccRunNow();
}

async function ccRunNow() {
  const btn = $("ccRun"), msg = $("ccMsg");
  if (needData("ccDs", btn, msg)) return;
  busy(btn, msg, "正在计算……");
  try {
    let req = ccRequest();
    const prev = CC.last;
    const r = await post("/api/stats/chart", req);
    btn.disabled = false; msg.textContent = "";
    if (r.rounds && r.rounds.length) {
      // 服务器做了自动迭代：把逐轮记录接进来，剔除列表换成最终结果，轮数归零（再点“画控制图”就是同一结果）
      CC.log = r.rounds.map(x => ({ src: "auto", ...x }));
      $("ccExclude").value = formatExcl(r.excluded_points || []);
      $("ccAutoRounds").value = "0";
      const req2 = { ...req }; delete req2.auto_exclude; delete req2.auto_rules;
      if ((r.excluded_points || []).length) req2.exclude = $("ccExclude").value;
      req = req2;
      if (typeof recordCall === "function") recordCall("/api/stats/chart", req);
      if (typeof ResultState !== "undefined" && ResultState.setRequest) ResultState.setRequest("cc", "/api/stats/chart", req);
    } else if (CC.pendingLog) {
      if (!CC.log.length && prev) CC.log.push({ excluded_new: [], n_excluded: (prev.excluded_points || []).length, limits: lastLimits(prev) });
      CC.log.push({ excluded_new: CC.pendingLog.excluded_new, n_excluded: (r.excluded_points || []).length, limits: lastLimits(r) });
    } else if (!req.exclude) CC.log = [];
    CC.pendingLog = null;
    CC.last = r; CC.req = req;
    if (typeof registerPageResult === "function") registerPageResult("cc", req, r);
    ccShow(r);
  } catch (e) { CC.pendingLog = null; fail(btn, msg, e); }
}

$("ccRun").onclick = ccRunNow;
$("ccIterate").onclick = ccIterateOnce;
$("ccResetEx").onclick = () => { $("ccExclude").value = ""; CC.log = []; if (CC.last) ccRunNow(); };
["ccChart", "ccSubMode", "ccNMode", "ccLimSrc", "ccTransform"].forEach(id => $(id).addEventListener("change", syncCcForm));
$("ccRules").addEventListener("change", () => { syncTicksFromPreset(); scheduleArl(); });
datasetSelect($("ccDs"), fillCcColumns);
buildRuleList();
ccOptgroups();
document.addEventListener("langchange", () => {
  buildRuleList(); scheduleArl(); ccOptgroups();
  if (CC.last && $("ccOut").querySelector && $("ccOut").querySelector("svg")) ccShow(CC.last);
});

// 第一次打开时估计一次 ARL₀。页面保持干净：示例图不再自动画，用页面顶部的“运行示例”按钮或新手引导（tour.js）
document.addEventListener("pageshown", (ev) => {
  if (ev.detail.name !== "cc" || !ev.detail.first) return;
  scheduleArl();
});

if (typeof module !== "undefined") module.exports = { ccPlot, renderCc, ccRequest, rulesRequest, parseExcl, formatExcl, ccPointMenu,
  ccSetAnnotations, ccPhase1Signals, ccIterateOnce, ccRunNow, syncCcForm, CC, arlText, buildRuleList, ccGoForecast, CC_KIND };
