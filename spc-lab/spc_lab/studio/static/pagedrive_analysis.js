"use strict";
// AI 操作页面：“统计分析”页怎么填、怎么点（服务器一侧的参数清单在 spc_lab/studio/page_specs/g_analysis.py）。
// 七个工具都在这一页：先在“分析”下拉框里选好分析，填数据集、列和各项设置，点“计算”（页面自己的 anRun）。
// 每次先把这次没说的设置回到页面默认（页面刚打开时的值），不沿用上一次留下的规格限、子组、置信水平等。
// 填好以后按页面自己的读法（analysis.js 的 analysisRequest）读一遍核对；填不上时 throw adErr(原因, true)（改在后台算），
// 页面上算的时候报错（包括页面自己的检查，例如两列相同）时照原文交回，和用户自己点一样。

// 页面刚打开、什么都不改时这些输入框里的值（index.html 的 tab-analysis）
const AN_DEFAULTS = {
  anLsl: "", anUsl: "", anTarget: "", anSubMode: "none", anSubSize: "5", anWithin: "auto", anTransform: "none", anLam: "",
  anCapConf: "0.95", anCapBound: "two", anDist: "auto", anTolP: "0.90", anTolConf: "0.95", anTolSides: "two",
  anTolMethod: "exact", anAlt: "two-sided", anConf: "0.95", anEq: "0", anSum: "0", anLayout: "by", anEvent: "",
  anMethod: "exact", anK1: "7", anN1: "20", anK2: "12", anN2: "20",
};
const AN_H0 = { t_one: "mu0", t_two: "diff0", t_paired: "diff0", prop_one: "p0", var_one: "sigma0", sign: "m0", wilcoxon: "m0" };

// 切到统计分析页、选数据集和分析，其余设置回到页面默认
async function anStart(kind, p, cols) {
  if (p.dataset && typeof DATASETS !== "undefined" && !DATASETS.some(d => d.id === p.dataset) && typeof refreshDatasets === "function") {
    try { await refreshDatasets(); } catch (e) { /* 读不到列表时下面照常报“没有这个数据集” */ }
  }
  if (p.dataset) adDataset(p.dataset, cols);     // 数据集或列不对：不切页，直接说明
  adGo("analysis");
  if (p.dataset) adSet("anDs", p.dataset);
  adSet("anKind", kind);
  for (const [id, v] of Object.entries(AN_DEFAULTS)) adReset(id, v);
  if (typeof syncAnalysisForm === "function") syncAnalysisForm();
}

// 子组：给了子组列按列分，给了大小按大小分，都没给按单值数据
function anSetSub(p) {
  if (p.subgroup_column) { adSet("anSubMode", "column"); adSet("anSubCol", p.subgroup_column); }
  else if (p.subgroup_size !== undefined && p.subgroup_size !== null) { adSet("anSubMode", "size"); adSet("anSubSize", p.subgroup_size); }
  else adSet("anSubMode", "none");
}
const anSubReq = (p) => p.subgroup_column ? { column: p.subgroup_column }
  : (p.subgroup_size !== undefined && p.subgroup_size !== null ? { size: p.subgroup_size } : null);

// 多选下拉框（各组所在的列）
function anSetMulti(id, cols) {
  const s = $(id); if (!s) throw adErr(adT(`页面上找不到输入框 ${id}`, `Field ${id} is not on the page`), true);
  const vals = (cols || []).map(String);
  for (const c of vals) if (![...s.options].some(o => o.value === c)) throw adErr(adT(`“${id}”没有“${c}”这个选项`, `“${id}” has no option “${c}”`), true);
  [...s.options].forEach(o => { o.selected = vals.includes(o.value); });
  s.dispatchEvent(new Event("input", { bubbles: true }));
  s.dispatchEvent(new Event("change", { bubbles: true }));
  adMark(s);
}

// 核对页面读出的请求：want 里每一项要一样；strict 里的项 want 为空时请求里也须为空（不沿用上一次的值）
function anSame(v, g) {
  if (v && typeof v === "object" && !Array.isArray(v)) return !!g && typeof g === "object" && Object.keys(v).every(k => anSame(v[k], g[k])) && Object.keys(g).every(k => k in v);
  if (Array.isArray(v)) return Array.isArray(g) && JSON.stringify(g.map(String).sort()) === JSON.stringify(v.map(String).sort());
  if (typeof v === "boolean" || typeof g === "boolean") return v === g;
  if (typeof v === "number" || typeof g === "number") return g !== null && g !== undefined && g !== "" && adNum(g, v);
  return String(g) === String(v);
}
function anCheck(want, got, strict = []) {
  const bad = [];
  for (const [k, v] of Object.entries(want)) {
    const g = got ? got[k] : undefined;
    if (v === null || v === undefined) {
      if (strict.includes(k) && g !== null && g !== undefined && g !== "") bad.push(`${k}: ${JSON.stringify(g)} ≠ —`);
      continue;
    }
    if (!anSame(v, g)) bad.push(`${k}: ${JSON.stringify(g)} ≠ ${JSON.stringify(v)}`);
  }
  if (bad.length) throw adErr(adT("页面上没填对：", "Could not fill: ") + bad.join("；"), true);
}

// 按页面自己的读法读一遍并核对；页面自己的检查报错时不核对，照样点“计算”，让页面像用户点的时候一样报出来
function anVerify(fn) {
  let req = null;
  try { req = analysisRequest()[1]; } catch (e) { return; }
  fn(req);
}

// 点“计算”并等它算完；页面上报错时照原文交回；没有出新结果时说明
async function anRun() {
  const out = $("anOut");
  const mark = document.createElement("span");      // 结果区出新结果时页面会清空它（out.innerHTML = ""）
  mark.hidden = true; mark.setAttribute("data-ai-old", "1");
  if (out) out.append(mark);
  try {
    await adClickWait("anRun", { msg: "anMsg" });
  } catch (e) { mark.remove(); throw e; }
  if (mark.isConnected) { mark.remove(); throw adErr(adT("页面没有算出新结果", "The page produced no new result")); }
  if (out && out.scrollIntoView) out.scrollIntoView({ block: "start" });
}

// 和 page_specs/g_analysis.py 的 test_page_request 同一种写法
function anTestWant(p) {
  const t = p.test, f = TEST_FORM[t] || {};
  const want = { test: t, alternative: p.alternative ?? "two-sided", conf: p.conf ?? 0.95 };
  const multiCols = f.multi && p.columns && !p.by;
  if (p.summary) want.summary = p.summary;
  else {
    want.dataset = p.dataset;
    if (!multiCols) want.column = p.column;
    if ((f.col2 && !f.optPaired) && p.by) want.by = p.by;
    else if (f.multi) want.columns = p.columns;
    else if (f.col2 || f.paired || f.optPaired) want.column2 = p.column2;
  }
  if (f.prop) { if (!p.summary) want.event = p.event ?? ""; want.method = p.method ?? "exact"; }   // 汇总数时页面不带“事件”
  if (f.eq) want.equal_var = !!p.equal_var;
  if (AN_H0[t]) want[AN_H0[t]] = p[AN_H0[t]];
  return want;
}

Object.assign(AI_DRIVERS, {
  // 正态性检验
  async normality_test(act) {
    const p = act.params;
    await anStart("normality", p, [p.column]);
    adSet("anCol", p.column);
    anVerify(req => anCheck({ dataset: p.dataset, column: p.column }, req));
    await anRun();
  },

  // 过程能力（Cp、Cpk、Pp、Ppk）
  async capability_analysis(act) {
    const p = act.params;
    await anStart("capability", p, [p.column, p.subgroup_column]);
    adSet("anCol", p.column);
    adSet("anLsl", p.lsl ?? ""); adSet("anUsl", p.usl ?? ""); adSet("anTarget", p.target ?? "");
    anSetSub(p);
    adSet("anWithin", p.within); adSet("anTransform", p.transform);
    if (p.transform === "boxcox") adSet("anLam", p.lambda ?? "");
    adSet("anCapConf", p.conf); adSet("anCapBound", p.ci_bound);
    anVerify(req => anCheck({ dataset: p.dataset, column: p.column, lsl: p.lsl, usl: p.usl, target: p.target,
      subgroup: anSubReq(p), within: p.within, transform: p.transform, lambda: p.lambda, conf: p.conf, ci_bound: p.ci_bound },
    req, ["lsl", "usl", "target", "subgroup", "lambda"]));
    await anRun();
  },

  // 假设检验（每种检验都接：两组、配对、多组、比例的汇总数）
  async hypothesis_test(act) {
    const p = act.params, t = p.test, f = TEST_FORM[t];
    if (!f) throw adErr(adT(`页面上没有“${t}”这种检验`, `The page has no test “${t}”`), true);
    const summ = p.summary;
    const cols = summ ? [] : [p.column, p.column2, p.by, ...(Array.isArray(p.columns) ? p.columns : [])];
    await anStart("test", p, cols);
    adSet("anTest", t);                         // 页面换检验时把假设值填成这种检验的默认、第 2 列清空
    if (f.prop) adSet("anSum", summ ? "1" : "0");
    if (summ) {
      adSet("anK1", t === "prop_one" ? summ.k : summ.k1); adSet("anN1", t === "prop_one" ? summ.n : summ.n1);
      if (t === "prop_two") { adSet("anK2", summ.k2); adSet("anN2", summ.n2); }
    } else if (f.col2 || f.paired || f.optPaired) {
      if (p.by && !f.paired && !f.optPaired) { adSet("anLayout", "by"); adSet("anCol", p.column); adSet("anBy", p.by); }
      else {
        if (!f.paired && !f.optPaired) adSet("anLayout", "cols");
        if (f.multi) anSetMulti("anCols", p.columns);
        else { adSet("anCol", p.column); adSet("anCol2", p.column2 ?? ""); }
      }
    } else adSet("anCol", p.column);
    if (AN_H0[t]) adSet("anH0", p[AN_H0[t]]);
    adSet("anAlt", p.alternative ?? "two-sided");
    adSet("anConf", p.conf ?? 0.95);
    if (f.eq) adSet("anEq", p.equal_var ? "1" : "0");
    if (f.prop) { adSet("anEvent", p.event ?? ""); if (t === "prop_one") adSet("anMethod", p.method ?? "exact"); }
    anVerify(req => {
      const want = anTestWant(p);
      anCheck(want, req, f.optPaired ? ["column2"] : []);
      const extra = (summ ? ["summary"] : ["by", "columns", "column2", "summary"]).filter(k => !(k in want) && req[k] !== undefined && req[k] !== "" && req[k] !== null);
      if (extra.length) throw adErr(adT("页面上多填了：", "Unexpected fields on the page: ") + extra.join("、"), true);
    });
    await anRun();
  },

  // 非正态过程能力（页面上是后台任务：有进度、可取消）
  async capability_nonnormal(act) {
    const p = act.params;
    await anStart("nonnormal", p, [p.column]);
    adSet("anCol", p.column);
    adSet("anLsl", p.lsl ?? ""); adSet("anUsl", p.usl ?? "");
    adSet("anDist", p.dist);
    anVerify(req => anCheck({ dataset: p.dataset, column: p.column, lsl: p.lsl, usl: p.usl, dist: p.dist }, req, ["lsl", "usl"]));
    await anRun();
  },

  // 能力六合图
  async capability_sixpack(act) {
    const p = act.params;
    await anStart("sixpack", p, [p.column, p.subgroup_column]);
    adSet("anCol", p.column);
    adSet("anLsl", p.lsl ?? ""); adSet("anUsl", p.usl ?? ""); adSet("anTarget", p.target ?? "");
    anSetSub(p);
    adSet("anWithin", p.within); adSet("anCapConf", p.conf);
    anVerify(req => anCheck({ dataset: p.dataset, column: p.column, lsl: p.lsl, usl: p.usl, target: p.target,
      subgroup: anSubReq(p), within: p.within, conf: p.conf }, req, ["lsl", "usl", "target", "subgroup"]));
    await anRun();
  },

  // 容差区间
  async tolerance_interval(act) {
    const p = act.params;
    await anStart("tolerance", p, [p.column]);
    adSet("anCol", p.column);
    adSet("anTolP", p.p); adSet("anTolConf", p.conf); adSet("anTolSides", p.sides);
    adSet("anTolMethod", p.method ?? "exact");
    anVerify(req => anCheck({ dataset: p.dataset, column: p.column, p: p.p, conf: p.conf, sides: p.sides,
      method: p.sides === "two" ? p.method : undefined }, req));
    await anRun();
  },

  // 合理子组检验
  async rational_subgroup(act) {
    const p = act.params;
    await anStart("rational", p, [p.column, p.subgroup_column]);
    adSet("anCol", p.column);
    anSetSub(p);
    anVerify(req => anCheck({ dataset: p.dataset, column: p.column, subgroup: anSubReq(p) }, req, ["subgroup"]));
    await anRun();
  },
});
