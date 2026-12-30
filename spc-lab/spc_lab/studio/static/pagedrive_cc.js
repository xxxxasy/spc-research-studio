"use strict";
// AI 操作页面：质量控制图页（全部控制图、判异规则 ARL₀、机器学习监控）、“预测”页、“可解释报警”页怎么填、怎么点。
// 服务器一侧的参数清单：control_chart 在 spc_lab/studio/page_drive.py（CC_PARAMS），其余在 page_specs/g_cc.py。
// 用 pagedrive.js 里的 adGo / adSet / adReset / adCheck / adClickWait 等；填不上时 throw adErr(原因, true)（改在后台算），
// 页面报错时 throw adErr(页面上的报错)（和用户自己点一样的报错）。每次运行前，这次没说的设置先回到页面默认。

// 多选下拉框：只选中给的这几项（没有某一项时说明填不上）
function ccdSel(id, values) {
  const n = $(id); if (!n) throw adErr(adT(`页面上找不到输入框 ${id}`, `Field ${id} is not on the page`), true);
  const want = (values || []).map(String), have = [...n.options].map(o => o.value);
  const miss = want.filter(v => !have.includes(v));
  if (miss.length) throw adErr(adT(`“${id}”里没有 ${miss.join("、")}`, `“${id}” has no ${miss.join(", ")}`), true);
  [...n.options].forEach(o => { o.selected = want.includes(o.value); });
  n.dispatchEvent(new Event("change", { bubbles: true }));
  adMark(n);
}
function ccdTick(id, on) {
  const n = $(id); if (!n) throw adErr(adT(`页面上找不到勾选框 ${id}`, `Checkbox ${id} is not on the page`), true);
  if (n.checked !== !!on) { n.checked = !!on; n.dispatchEvent(new Event("change", { bubbles: true })); }
  if (on) adMark(n);
}
// 要数值的列不是数值列：和用户在页面上选不到这一列一样，直接说明
function ccdNumeric(ds, cols) {
  if (!ds || !Array.isArray(ds.numeric)) return;
  for (const c of (cols || []).filter(Boolean)) {
    if (!ds.numeric.includes(c)) throw adErr(adT(`数据集“${ds.name}”的“${c}”列不是数值列`, `Column “${c}” of dataset “${ds.name}” is not numeric`));
  }
}
const ccdOr = (v, d) => (v === undefined || v === null ? d : v);

// 判异规则：预设或逐条勾选（规则编号列表 → “自选规则”），规则参数没给的回到这个预设的默认值
function ccdRules(rules, rp) {
  const custom = Array.isArray(rules);
  const preset = custom ? "custom" : String(rules || "we");
  adSet("ccRules", preset);
  if (!custom && typeof syncTicksFromPreset === "function") syncTicksFromPreset();
  if (custom) for (let t = 1; t <= 8; t++) { const cb = $(`ccR${t}`); if (cb) cb.checked = rules.map(Number).includes(t); }
  for (let t = 1; t <= 8; t++) Object.keys(RULE_PARAMS[t]).forEach(k => {
    const inp = $(`ccR${t}_${k}`); if (!inp) return;
    const g = rp && rp[String(t)] ? rp[String(t)][k] : undefined;
    inp.value = String(g !== undefined && g !== null ? g : ruleDefault(t, k, preset));
    if (g !== undefined && g !== null) adMark(inp);
  });
  if (custom || (rp && Object.keys(rp).length)) adOpen("ccRuleDetails");
}

// 质量控制图页的其余设置回到页面刚打开时的值（index.html 里的默认值）
const CCD_DEFAULTS = [["ccSize", "5"], ["ccPartial", "drop"], ["ccMethod", "auto"], ["ccSigmaBy", "part"], ["ccNMode", "const"],
  ["ccN", "100"], ["ccLam", "0.2"], ["ccLw", "3"], ["ccK", "0.5"], ["ccH", "4"], ["ccFir", "0"], ["ccSpan", "3"],
  ["ccEventInput", "gaps"], ["ccGLimits", "prob"], ["ccTDist", "weibull"], ["ccTheta0", ""], ["ccAlpha", "0.0027"],
  ["ccTransform", "none"], ["ccLambda", ""], ["ccCount", ""], ["ccOther", "0.95"], ["ccLabel", ""], ["ccRowFrom", ""], ["ccRowTo", ""],
  ["ccLimSrc", "estimate"], ["ccPhase1", ""], ["ccStage", ""], ["ccExclude", ""], ["ccAutoRounds", "0"], ["ccAutoRules", "1"],
  ["ccMu", ""], ["ccSigma", ""], ["ccP0", ""]];
function ccdReset() {
  CCD_DEFAULTS.forEach(([id, v]) => adReset(id, v));
  if ($("ccBoth")) $("ccBoth").checked = false;
  if (typeof CC !== "undefined") CC.missing = "break";
}
const ccdHas = (p, k) => p[k] !== undefined && p[k] !== null;

Object.assign(AI_DRIVERS, {
  // 质量控制图页：下拉框里的全部控制图和页面上的全部设置
  async control_chart(act) {
    const p = act.params, kind = typeof CC_KIND !== "undefined" ? CC_KIND[p.chart] : "";
    // 先核对数据集和列（不对时不切页，直接说明）
    const ds = adDataset(p.dataset, [p.column, ...(p.columns || []), p.by, p.size_column, p.count_column, p.label, p.stage]);
    if (kind !== "pareto") ccdNumeric(ds, [p.column, ...(p.columns || []), p.size_column]);
    else ccdNumeric(ds, [p.count_column]);
    adGo("cc");
    if (p.dataset) adSet("ccDs", p.dataset);
    adSet("ccChart", p.chart);
    ccdReset();
    if (typeof syncCcForm === "function") syncCcForm();
    if (kind === "mv") { ccdSel("ccCols", p.columns || []); ccdTick("ccBoth", !!p.both); }
    else if (p.column) adSet("ccCol", p.column);
    if (["sub", "mv", "np", "tw"].includes(kind)) {   // 子组：给了子组列按列分，给了大小按大小分；EWMA / CUSUM / MA 都没给时按单值画
      if (p.by) { adSet("ccSubMode", "column"); adSet("ccBy", p.by); }
      else if (p.size) { adSet("ccSubMode", "size"); adSet("ccSize", p.size); }
      else adSet("ccSubMode", kind === "tw" ? "none" : "size");
      if (p.partial) adSet("ccPartial", p.partial);
      if (p.method) adSet("ccMethod", p.method);
    }
    if (kind === "zmr") { if (p.by) adSet("ccPart", p.by); adSet("ccSigmaBy", ccdOr(p.sigma_by, "part")); }
    if (kind === "attr" && p.chart !== "c") {
      if (p.size_column) { adSet("ccNMode", "column"); adSet("ccNCol", p.size_column); }
      else { adSet("ccNMode", "const"); adSet("ccN", p.size); }
    }
    if (p.chart === "ewma") { adSet("ccLam", p.lam); adSet("ccLw", p.L); }
    if (p.chart === "cusum") { adSet("ccK", p.k); adSet("ccH", p.h); adSet("ccFir", p.fir); }
    if (p.chart === "ma") adSet("ccSpan", p.span);
    if (kind === "rare") {
      adSet("ccEventInput", ccdOr(p.event_input, "gaps"));
      if (p.chart === "g") adSet("ccGLimits", ccdOr(p.g_limits, "prob")); else adSet("ccTDist", ccdOr(p.t_dist, "weibull"));
    }
    if (kind === "np") { adSet("ccTheta0", ccdOr(p.theta0, "")); adSet("ccAlpha", ccdOr(p.alpha, 0.0027)); }
    if (p.transform) adSet("ccTransform", p.transform);
    if (ccdHas(p, "lambda")) adSet("ccLambda", p.lambda);
    if (kind === "pareto") { adSet("ccCount", ccdOr(p.count_column, "")); adSet("ccOther", String(ccdOr(p.other_after, 0.95))); }
    if (p.label) adSet("ccLabel", p.label);
    if (ccdHas(p, "row_from")) adSet("ccRowFrom", p.row_from);
    if (ccdHas(p, "row_to")) adSet("ccRowTo", p.row_to);
    if (kind !== "run" && kind !== "pareto") {
      ccdRules(p.rules, p.rule_params);
      const known = p.limits_from === "known";
      adSet("ccLimSrc", known ? "known" : "estimate");
      if (known) {
        if (ccdHas(p, "mu")) adSet("ccMu", p.mu);
        if (ccdHas(p, "sigma")) adSet("ccSigma", p.sigma);
        if (ccdHas(p, "p0")) adSet("ccP0", p.p0);
      }
      if (ccdHas(p, "phase1")) adSet("ccPhase1", p.phase1);
      if (p.stage) adSet("ccStage", p.stage);
      if (Array.isArray(p.exclude) && p.exclude.length) adSet("ccExclude", typeof formatExcl === "function" ? formatExcl(p.exclude) : p.exclude.join(", "));
      if (p.auto_exclude) { adSet("ccAutoRounds", p.auto_exclude); adSet("ccAutoRules", ccdOr(p.auto_rules, "1")); }
    }
    if (p.missing === "connect" && typeof CC !== "undefined") CC.missing = "connect";
    if (typeof syncCcForm === "function") syncCcForm();
    // 填好以后按页面自己的读法读一遍，和要求的参数核对（填不上的不运行，改在后台算）
    let req;
    try { req = ccRequest(); } catch (e) { throw adErr(e.message); }
    const keys = ["dataset", "chart", "column", "by", "size", "size_column", "partial", "method", "sigma_by", "lam", "L", "k", "h", "fir",
      "span", "event_input", "g_limits", "t_dist", "theta0", "alpha", "transform", "lambda", "count_column", "other_after", "label",
      "row_from", "row_to", "phase1", "stage", "mu", "sigma", "p0", "limits_from", "auto_exclude", "auto_rules"];
    const want = {}; keys.forEach(k => { if (ccdHas(p, k)) want[k] = p[k]; });
    for (const k of Object.keys(want)) if (!(k in req)) throw adErr(adT(`页面上没填上 ${k}`, `Could not fill ${k}`), true);
    adCheck(want, req);
    if (kind === "mv" && JSON.stringify(req.columns) !== JSON.stringify(p.columns)) throw adErr(adT("变量列没选对", "Could not select the variables"), true);
    if (kind !== "run" && kind !== "pareto" && JSON.stringify(req.rules) !== JSON.stringify(p.rules)) throw adErr(adT("判异规则没填上", "Could not set the rules"), true);
    adMark("ccRun"); adRunStart("ccRun");
    const before = CC.last;
    await ccRunNow();
    if ($("ccMsg").classList.contains("err")) throw adErr($("ccMsg").textContent);
    if (CC.last === before) throw adErr(adT("页面没有画出新图", "The page did not draw a new chart"));
    const out = $("ccOut"); if (out && out.scrollIntoView) out.scrollIntoView({ block: "start" });
  },

  // 质量控制图页“判异规则”一块：所选规则组合的在控 ARL₀（页面在规则改动后自己估计，这里直接让它估计一次并等结果）
  async rules_arl(act) {
    const p = act.params;
    adGo("cc");
    ccdRules(p.rules, p.rule_params);
    let rq;
    try { rq = rulesRequest(); } catch (e) { throw adErr(e.message); }
    if (JSON.stringify(rq.rules) !== JSON.stringify(p.rules)) throw adErr(adT("判异规则没填上", "Could not set the rules"), true);
    clearTimeout(CC.arlTimer);
    const box = $("ccArl");
    await updateArl();
    const txt = ((box && box.textContent) || "").trim();
    if (!/ARL₀ ≈/.test(txt)) throw adErr(txt || adT("页面上没有估计出 ARL₀", "The page gave no ARL₀"));
    adMark(box);
    const pan = $("ccRulesPanel"); if (pan && pan.scrollIntoView) pan.scrollIntoView({ block: "start" });
  },

  // “预测”页
  async forecast(act) {
    const p = act.params;
    const ds = adDataset(p.dataset, [p.column]);
    ccdNumeric(ds, [p.column]);
    adGo("forecast");
    if (p.dataset) adSet("fcDs", p.dataset);
    if (p.column) adSet("fcCol", p.column);
    adSet("fcModel", p.model);
    adSet("fcTrend", ccdOr(p.trend, "linear"));
    adSet("fcP", String(ccdOr(p.p, "auto"))); adSet("fcD", String(ccdOr(p.d, "auto"))); adSet("fcQ", String(ccdOr(p.q, "auto")));
    adSet("fcMax", String(ccdOr(p.max_order, 2))); adSet("fcIc", ccdOr(p.ic, "bic"));
    adSet("fcHwTrend", p.trend_hw === false ? "0" : "1"); adSet("fcSeasonal", ccdOr(p.seasonal, "add"));
    ["alpha", "beta", "gamma"].forEach(k => adSet("fc_" + k, ccdOr(p[k], "")));
    if (["alpha", "beta", "gamma"].some(k => ccdHas(p, k))) {
      const d = $("fc_alpha") && $("fc_alpha").closest("details"); if (d) d.open = true;
    }
    adSet("fcPeriod", ccdOr(p.period, "")); adSet("fcH", p.h); adSet("fcLevel", ccdOr(p.level, 0.95));
    adSet("fcLast", ccdOr(p.last, "")); adSet("fcRules", ccdOr(p.rules, "we"));
    if (typeof fcShow === "function") fcShow();
    let req;
    try { req = fcRequest(); } catch (e) { throw adErr(e.message); }
    const want = {};
    ["dataset", "column", "model", "h", "level", "rules", "trend", "p", "d", "q", "max_order", "ic", "trend_hw", "seasonal", "period",
      "last", "alpha", "beta", "gamma"].forEach(k => { if (ccdHas(p, k)) want[k] = p[k]; });
    for (const k of Object.keys(want)) if (!(k in req)) throw adErr(adT(`页面上没填上 ${k}`, `Could not fill ${k}`), true);
    adCheck(want, req);
    const out = $("fcOut"), before = out.firstElementChild;
    await adClickWait("fcRun", { msg: "fcMsg", done: () => out.firstElementChild !== before && !!out.querySelector("h2") });
    if (out.scrollIntoView) out.scrollIntoView({ block: "start" });
  },

  // “可解释报警”页
  async explain_alarm(act) {
    const p = act.params;
    const ds = adDataset(p.dataset, [...(p.columns || []), p.label]);
    ccdNumeric(ds, p.columns || []);
    adGo("alarm");
    if (p.dataset) adSet("alDs", p.dataset);   // 换数据集时页面会按示例数据预填几项：下面全部重新填
    ccdSel("alCols", p.columns || []);
    adSet("alRef", p.ref_rows); adSet("alMethod", p.method);
    adSet("alAlarm", ccdOr(p.alarm, "")); adSet("alAfter", ccdOr(p.after, ""));
    adSet("alWindow", p.window);
    adSet("alArl0", p.arl0);
    if (!act.args || !ccdHas(act.args, "arl0")) delete $("alArl0").dataset.userSet;   // 用的是页面默认：以后换变量照旧自动切换
    adSet("alLabel", ccdOr(p.label, ""));
    if ($("alSimCheck")) $("alSimCheck").checked = !!p.similar_check;
    const groups = Object.entries(p.label_groups || {}).map(([k, v]) => `${k} = ${v}`).join("\n");
    if ($("alGroups")) $("alGroups").value = groups;
    if (p.similar_check || groups) adOpen("alSimBox");
    if (typeof alMethodHint === "function") alMethodHint();
    let req;
    try { req = alRequest(); alCheckColumns(req); } catch (e) { throw adErr(e.message); }
    const want = {};
    ["dataset", "ref_rows", "method", "arl0", "window", "alarm", "after", "label"].forEach(k => { if (ccdHas(p, k)) want[k] = p[k]; });
    for (const k of Object.keys(want)) if (!(k in req)) throw adErr(adT(`页面上没填上 ${k}`, `Could not fill ${k}`), true);
    adCheck(want, req);
    if (JSON.stringify(req.columns) !== JSON.stringify(p.columns)) throw adErr(adT("变量列没选对", "Could not select the variables"), true);
    const lg = p.label_groups && Object.keys(p.label_groups).length ? p.label_groups : null;
    if (!!req.similar_check !== !!p.similar_check || JSON.stringify(req.label_groups || null) !== JSON.stringify(lg))
      throw adErr(adT("旧故障比对的设置没填上", "Could not set the past-fault options"), true);
    const out = $("alOut"), before = out.firstElementChild;
    await adClickWait("alRun", { msg: "alMsg", done: () => out.firstElementChild !== before && !!out.querySelector("h2") });
    if (out.scrollIntoView) out.scrollIntoView({ block: "start" });
  },

  // 质量控制图页下方“机器学习监控”一块
  async ml_monitor(act) {
    const p = act.params;
    const ds = adDataset(p.dataset, p.columns || []);
    ccdNumeric(ds, p.columns || []);
    adGo("cc");
    adOpen("mlccPanel");
    for (let i = 0; i < 100 && !(typeof MLCC_METHODS !== "undefined" && MLCC_METHODS.length); i++) await adWait(100);
    const m = (typeof MLCC_METHODS !== "undefined" ? MLCC_METHODS : []).find(x => x.key === p.method);
    if (!m) throw adErr(adT(`“机器学习监控”的方法列表里没有 ${p.method}`, `${p.method} is not in the machine-learning method list`), true);
    if (p.dataset) adSet("mlccDs", p.dataset);
    ccdSel("mlccCols", p.columns || []);
    adSet("mlccMethod", p.method);      // 换方法时页面按这种方法的默认值重建参数框
    const given = p.params || {};
    [...$("mlccParams").children].forEach(w => {
      if (!w.pname || !w.input) return;
      const spec = (m.params || []).find(q => q.name === w.pname) || {};
      const v = given[w.pname] !== undefined ? given[w.pname] : spec.default;
      if (w.input.type === "checkbox") w.input.checked = !!v;
      else w.input.value = v === undefined || v === null ? "" : String(v);
      if (given[w.pname] !== undefined) adMark(w.input);
    });
    adSet("mlccPhase1", ccdOr(p.phase1, "")); adSet("mlccHold", p.holdout); adSet("mlccArl0", ccdOr(p.target_arl0, ""));
    adSet("mlccPaths", p.n_paths); adSet("mlccSeed", p.seed);
    let req;
    try { req = mlccRequest(); } catch (e) { throw adErr(e.message); }
    const want = {};
    ["dataset", "method", "phase1", "holdout", "target_arl0", "n_paths", "seed"].forEach(k => { if (ccdHas(p, k)) want[k] = p[k]; });
    for (const k of Object.keys(want)) if (!(k in req)) throw adErr(adT(`页面上没填上 ${k}`, `Could not fill ${k}`), true);
    adCheck(want, req);
    for (const k of Object.keys(given)) if (!(k in (req.params || {}))) throw adErr(adT(`页面上没有方法参数 ${k}`, `No method setting ${k} on the page`), true);
    adCheck(given, req.params || {}, adT("方法参数", "method settings"));
    if (JSON.stringify(req.columns) !== JSON.stringify(p.columns)) throw adErr(adT("变量列没选对", "Could not select the variables"), true);
    const out = $("mlccOut"), before = out.firstElementChild;
    await adClickWait("mlccRun", { msg: "mlccMsg", done: () => out.firstElementChild !== before && !!out.querySelector("h3") });
    if (out.scrollIntoView) out.scrollIntoView({ block: "start" });
  },
});
