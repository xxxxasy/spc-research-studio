"use strict";
// AI 操作页面：“多元与测量系统”页（msa.js）怎么填、怎么点（服务器一侧的参数清单在 spc_lab/studio/page_specs/g_msa.py）。
// 每个工具：核对数据集和列 → 切到这一页 → 选分析类型 → 选数据集 → 把这次的参数填进页面（没说的回到页面默认，可选的列选“不用”）→
// 按页面自己的读法 msaRequest() 读一遍核对 → 点“开始分析”，等页面画出新结果。
// 填不上时 throw adErr(原因, true)（改在后台算），页面报错时 throw adErr(页面上的报错)（和用户自己点一样）。

// 单选的列：没给时选“不用”（只用于可选的列）；给了的列不在下拉框里（例如测量值列只列数值列）时说明原因，不运行
function msaAdCol(id, col, zh, en) {
  const n = $(id); if (!n) throw adErr(adT(`页面上找不到输入框 ${id}`, `Field ${id} is not on the page`), true);
  const v = col === undefined || col === null ? "" : String(col);
  if (![...n.options].some(o => o.value === v)) {
    if (v === "") throw adErr(adT(`“${zh}”不能不选，请指明一列`, `“${en}” cannot be left empty; name a column`));
    throw adErr(adT(`“${zh}”里没有“${v}”这一列（例如它不是数值列）`, `“${en}” does not list column “${v}” (for example, it is not numeric)`));
  }
  adSet(id, v);
}
// 多选的列（变量列、因子列）
function msaAdMulti(id, cols, zh, en) {
  const n = $(id); if (!n) throw adErr(adT(`页面上找不到输入框 ${id}`, `Field ${id} is not on the page`), true);
  const want = (cols || []).map(String), opts = [...n.options];
  const miss = want.filter(c => !opts.some(o => o.value === c));
  if (miss.length) throw adErr(adT(`“${zh}”里没有这些列：${miss.join("、")}（例如它们不是数值列）`,
    `“${en}” does not list ${miss.join(", ")} (for example, they are not numeric)`));
  opts.forEach(o => { o.selected = want.includes(o.value); });
  n.dispatchEvent(new Event("input", { bubbles: true }));
  n.dispatchEvent(new Event("change", { bubbles: true }));
  adMark(n);
}
const msaAdV = (v, def) => (v === undefined || v === null ? (def === undefined || def === null ? "" : def) : v);

// 读出来的请求和要求的核对：数字按数值比，列表按集合比（多选框按数据集里列的顺序读出），want 里为 null 的项要求页面上空着
function msaAdCheck(want, got) {
  const bad = [];
  for (const [k, v] of Object.entries(want)) {
    if (v === undefined) continue;
    const g = got[k];
    let same;
    if (v === null) same = g === undefined || g === null || g === "";
    else if (Array.isArray(v)) same = Array.isArray(g) && JSON.stringify([...g].map(String).sort()) === JSON.stringify([...v].map(String).sort());
    else if (typeof v === "number") same = g !== undefined && g !== null && g !== "" && adNum(g, v);
    else if (typeof v === "boolean") same = g === v;
    else same = String(g ?? "") === String(v);
    if (!same) bad.push(`${k}: ${JSON.stringify(g)} ≠ ${JSON.stringify(v)}`);
  }
  if (bad.length) throw adErr(adT("页面上没填对：", "Could not fill: ") + bad.join("；"), true);
}

// 公共流程：kind 是“分析类型”下拉框的值；fill(p) 填这一类的输入框；want(p) 是要核对的请求项
async function msaAdRun(act, kind, cols, fill, want) {
  const p = act.params;
  adDataset(p.dataset, cols);
  adGo("msa");
  adSet("msaKind", kind);        // 先选分析类型（换类型时页面可能顺手换成对应的示例数据），再选数据集
  adSet("msaDs", p.dataset);     // 选数据集时页面按列名重新挑默认列，下面再按这次的参数填
  fill(p);
  if (typeof msaShow === "function") msaShow();
  let req;
  try { req = msaRequest()[1]; } catch (e) { throw adErr(e.message); }
  msaAdCheck(want(p), req);
  // 结果区里放一个记号：页面画出新结果时先清空结果区，记号不在了就说明出了新结果
  const out = $("msaOut");
  const mark = el("span", { hidden: "", "data-ai-drive": act.id });
  out.append(mark);
  adMark("msaRun"); adRunStart("msaRun");
  await $("msaRun").onclick();
  const msg = $("msaMsg");
  if (msg.classList.contains("err")) { mark.remove(); throw adErr(msg.textContent.trim() || adT("页面报错", "The page reported an error")); }
  if (mark.isConnected) { mark.remove(); throw adErr(adT("页面没有画出新结果", "The page did not show a new result")); }
  if (out.scrollIntoView) out.scrollIntoView({ block: "start" });
}

Object.assign(AI_DRIVERS, {
  // 多元控制图：Hotelling T² / PCA（T² + SPE）
  async multivariate_chart(act) {
    const p = act.params, method = p.method === "pca" ? "pca" : "hotelling";
    await msaAdRun(act, method, [...(p.columns || []), p.label], (q) => {
      msaAdMulti("msaCols", q.columns, "变量列", "Variable columns");
      adSet("msaPhase", q.phase);
      adSet("msaRef", msaAdV(q.ref_rows, 600));
      adSet("msaIter", msaAdV(q.iterate, 0));
      adSet("msaP1Rows", msaAdV(q.phase1_rows, ""));
      adSet("msaAlpha", q.alpha);
      msaAdCol("msaLabel", q.label, "行标签列", "Row label column");
      adSet("msaCov", msaAdV(q.cov, "classic"));
      adSet("msaNc", String(msaAdV(q.n_components, "auto")));
      adSet("msaVar", msaAdV(q.var_target, 0.85));
    }, (q) => {
      const w = { dataset: q.dataset, method, columns: q.columns, phase: q.phase, alpha: q.alpha, label: q.label ?? null };
      if (q.phase === "phase2") w.ref_rows = q.ref_rows; else w.phase1_rows = q.phase1_rows ?? null;
      if (method === "hotelling") { w.cov = q.cov; if (q.phase === "phase1") w.iterate = q.iterate; }
      else { w.n_components = String(msaAdV(q.n_components, "auto")); w.var_target = msaAdV(q.var_target, 0.85); }
      return w;
    });
  },

  // 量具 R&R（交叉研究）
  async gauge_rr(act) {
    const p = act.params;
    await msaAdRun(act, "gauge", [p.column, p.part, p.operator], (q) => {
      msaAdCol("msaGy", q.column, "测量值列", "Measurement column");
      msaAdCol("msaGpart", q.part, "零件列", "Part column");
      msaAdCol("msaGop", q.operator, "操作员列", "Operator column");
      adSet("msaGtol", msaAdV(q.tolerance, ""));     // 选“量具”示例时页面会顺手填公差 0.3：这次没说就清空
      adSet("msaGsd", msaAdV(q.process_sd, ""));
      adSet("msaGk", q.k);
      adSet("msaGint", q.alpha_int);
    }, (q) => ({ dataset: q.dataset, column: q.column, part: q.part, operator: q.operator || "", k: q.k, alpha_int: q.alpha_int,
                 tolerance: q.tolerance ?? null, process_sd: q.process_sd ?? null }));
  },

  // 量具 R&R（嵌套研究，破坏性试验）
  async gauge_nested(act) {
    const p = act.params;
    await msaAdRun(act, "gage_nested", [p.column, p.part, p.operator], (q) => {
      msaAdCol("msaGy", q.column, "测量值列", "Measurement column");
      msaAdCol("msaGpart", q.part, "零件列", "Part column");
      msaAdCol("msaGop", q.operator, "操作员列", "Operator column");
      adSet("msaGtol", msaAdV(q.tolerance, ""));
      adSet("msaGsd", msaAdV(q.process_sd, ""));
      adSet("msaGk", q.k);
      adReset("msaGint", "0.25");                     // 嵌套研究用不到（框藏着）：回到页面默认
    }, (q) => ({ dataset: q.dataset, column: q.column, part: q.part, operator: q.operator, k: q.k,
                 tolerance: q.tolerance ?? null, process_sd: q.process_sd ?? null }));
  },

  // 属性一致性分析
  async attribute_agreement(act) {
    const p = act.params;
    await msaAdRun(act, "attribute", [p.column, p.sample, p.appraiser, p.standard], (q) => {
      msaAdCol("msaTy", q.column, "评级列", "Rating column");
      msaAdCol("msaTs", q.sample, "样品列", "Sample column");
      msaAdCol("msaTa", q.appraiser, "检验员列", "Appraiser column");
      msaAdCol("msaTstd", q.standard, "标准列", "Standard column");
      adSet("msaTord", q.ordinal ? "1" : "0");
      adSet("msaTconf", q.conf);
    }, (q) => ({ dataset: q.dataset, column: q.column, sample: q.sample, appraiser: q.appraiser, standard: q.standard ?? null,
                 ordinal: !!q.ordinal, conf: q.conf }));
  },

  // 量具线性与偏倚
  async gauge_linearity(act) {
    const p = act.params;
    await msaAdRun(act, "linearity", [p.column, p.reference, p.part], (q) => {
      msaAdCol("msaLy", q.column, "测量值列", "Measurement column");
      msaAdCol("msaLref", q.reference, "参考值列", "Reference column");
      msaAdCol("msaLpart", q.part, "零件列", "Part column");
      adSet("msaLpv", msaAdV(q.process_var, ""));
    }, (q) => ({ dataset: q.dataset, column: q.column, reference: q.reference, part: q.part ?? null, process_var: q.process_var ?? null }));
  },

  // 类型 1 量具研究
  async gauge_type1(act) {
    const p = act.params;
    await msaAdRun(act, "type1", [p.column], (q) => {
      msaAdCol("msaOy", q.column, "测量值列", "Measurement column");
      adSet("msaOref", msaAdV(q.reference, ""));
      adSet("msaOtol", msaAdV(q.tolerance, ""));
      adSet("msaOlsl", msaAdV(q.lsl, ""));
      adSet("msaOusl", msaAdV(q.usl, ""));
      adSet("msaOres", msaAdV(q.resolution, ""));
      adSet("msaOk", q.k_pct);
      adSet("msaOw", String(Number(q.width)));
    }, (q) => ({ dataset: q.dataset, column: q.column, reference: q.reference, tolerance: q.tolerance ?? null, lsl: q.lsl ?? null,
                 usl: q.usl ?? null, resolution: q.resolution ?? null, k_pct: q.k_pct, width: Number(q.width) }));
  },

  // 方差分析（一般线性模型）
  async anova_glm(act) {
    const p = act.params;
    await msaAdRun(act, "glm", [p.column, ...(p.factors || [])], (q) => {
      msaAdCol("msaAy", q.column, "响应列", "Response column");
      msaAdMulti("msaAf", q.factors, "因子列", "Factor columns");
      adSet("msaAint", q.interactions);
      adSet("msaAalpha", q.alpha);
    }, (q) => ({ dataset: q.dataset, column: q.column, factors: q.factors, interactions: q.interactions, alpha: q.alpha }));
  },
});
