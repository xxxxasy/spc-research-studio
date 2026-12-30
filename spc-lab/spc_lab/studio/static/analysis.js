"use strict";
// 分析页：正态性、过程能力、假设检验（非正态能力、六合图、合理子组、容差区间的结果显示在 quality.js）。计算都在本机 Python 里完成，这里只负责表单和画图。

let anDs = null;
const show = (id, on) => $(id).classList.toggle("hidden", !on);
// 计算时读选填的数字框：填了读不成数字（“1e”、abc）就报错贴到框旁，不当成没填（g2-06；控制图页也用它）
const numOrNull = (id) => { const v = numOpt(id, null); return v === null || v === undefined ? null : v; };

// 每个检验需要哪些输入：col2 = 两组（by 或两列），paired = 两列配对，multi = 多组，h0 = 假设值的说明
const TEST_FORM = {
  t_one: { h0: "假设均值 μ₀", alt: true },
  t_two: { col2: true, h0: "假设的均值差 μ₁ − μ₂", alt: true, eq: true },
  t_paired: { paired: true, h0: "假设的平均差（第 1 列 − 第 2 列）", alt: true },
  anova: { col2: true, multi: true },
  prop_one: { prop: true, h0: "假设比例 p₀", h0Default: 0.5, alt: true },
  prop_two: { prop: true, col2: true, alt: true },
  var_one: { h0: "假设标准差 σ₀", h0Default: 1, alt: true },
  var_two: { col2: true, alt: true },
  levene: { col2: true, multi: true },
  welch_anova: { col2: true, multi: true },
  sign: { h0: "假设中位数", alt: true },
  wilcoxon: { h0: "假设中位数（填了第 2 列则为配对差的中位数）", alt: true, optPaired: true },
  mann_whitney: { col2: true, alt: true },
};

function syncAnalysisForm() {
  const kind = $("anKind").value, test = $("anTest").value, f = kind === "test" ? TEST_FORM[test] : {};
  const summary = kind === "test" && f.prop && $("anSum").value === "1";
  const capLike = ["capability", "nonnormal", "sixpack", "rational"].includes(kind);
  show("anTestBox", kind === "test");
  show("anCapBox", capLike);
  show("anSpecRow", capLike && kind !== "rational");
  show("anTargetBox", kind === "capability" || kind === "sixpack");
  show("anSubBox", capLike && kind !== "nonnormal");
  show("anWithinBox", kind === "capability" || kind === "sixpack");
  show("anTransformRow", kind === "capability");
  show("anCapCiRow", kind === "capability" || kind === "sixpack");
  show("anCapBoundBox", kind === "capability");   // 六合图只用置信水平，不分双侧 / 单侧下限（以前也显示这个框，改了没作用）
  show("anDistBox", kind === "nonnormal");
  show("anTolBox", kind === "tolerance");
  show("anSumBox", kind === "test" && !!f.prop);
  show("anColBox", !summary);
  const two = kind === "test" && (f.col2 || f.paired || f.optPaired) && !summary;
  show("anCol2Box", two);
  if (two) {
    const fixedCols = f.paired || f.optPaired;
    if (fixedCols) $("anLayout").value = "cols";
    $("anLayout").disabled = !!fixedCols;
    const byMode = $("anLayout").value === "by";
    show("anByBox", byMode);
    show("anC2Box", !byMode && !f.multi);
    show("anColsBox", !byMode && !!f.multi);
    $("anCol2Label").textContent = f.optPaired ? "第 2 列（配对时填，可不填）" : "第 2 列";
    $("anColLabel").textContent = byMode ? "数据列" : (f.multi ? "数据列（不用）" : "第 1 列");
    show("anColBox", byMode || !f.multi);
  } else {
    $("anColLabel").textContent = "数据列";
  }
  show("anPropBox", kind === "test" && !!f.prop);
  show("anEventBox", !summary);
  show("anCountBox", summary);
  show("anCount2", summary && test === "prop_two");
  show("anMethodBox", test === "prop_one");
  show("anH0Box", kind === "test" && !!f.h0);
  if (f.h0) $("anH0Label").textContent = f.h0;
  show("anEqBox", kind === "test" && !!f.eq);
  show("anAltBox", kind === "test" && !!f.alt);
  show("anSubColBox", capLike && $("anSubMode").value === "column");
  show("anSubSizeBox", capLike && $("anSubMode").value === "size");
  show("anLamBox", kind === "capability" && $("anTransform").value === "boxcox");
  // 文字列也能作为比例检验的数据列
  const propCol = kind === "test" && f.prop;
  columnSelect($("anCol"), anDs, { kind: propCol ? "all" : "number", role: propCol ? "event" : "measure" });
}

function fillAnalysisColumns(ds) {
  anDs = ds;
  columnSelect($("anCol"), ds, { role: "measure" });
  columnSelect($("anCol2"), ds, { allowNone: true, noneText: "（选择一列）" });
  columnSelect($("anCols"), ds, { multiple: true });
  // 分组列 / 子组列：只自动选像分组的列（subgroup、batch、文字类别……），不拿测量列或编号列；没有就留空让用户选
  columnSelect($("anBy"), ds, { kind: "all", role: "group" });
  columnSelect($("anSubCol"), ds, { kind: "all", role: "group" });
  syncAnalysisForm();
}

// 两组 / 配对 / 多组检验：同一列选了两次（或数据列和分组列是同一列）时直接拒绝，说明为什么不能这样比
function sameColumnGuard(test, f, req) {
  const bad = (msg, field) => { const e = new Error(msg); e.field = field; throw e; };
  if (req.summary) return;
  if (req.by !== undefined) {
    if (!req.by) bad("请选择分组列", "by");
    if (req.by === req.column) bad("数据列和分组列选了同一列：同一列不能既当数值又当分组。请另选一列作分组列。", "by");
  }
  if (Array.isArray(req.columns)) {
    if (new Set(req.columns).size !== req.columns.length) bad("各组所在的列里有重复的列：同一批观测不是两组独立样本。", "cols");
    return;
  }
  if (f.paired || (f.optPaired && req.column2)) {
    if (f.paired && !req.column2) bad("请选择第 2 列", "col2");
    if (req.column2 && req.column2 === req.column) bad("两列相同，配对差全为 0，无法检验。请选择另一列作为第 2 列。", "col2");
    return;
  }
  if (f.col2 && req.by === undefined) {
    if (!req.column2) bad("请选择第 2 列", "col2");
    if (req.column2 === req.column) bad("两组选了同一列：同一批观测不是两组独立样本，无法比较。请选择另一列作为第 2 列。", "col2");
  }
}

function analysisRequest() {
  const kind = $("anKind").value;
  const base = { dataset: anDs && anDs.id, column: $("anCol").value };
  if (kind === "normality") return ["/api/stats/normality", base];
  const mode = $("anSubMode").value;
  const subgroup = mode === "column" ? { column: $("anSubCol").value } : mode === "size" ? { size: numReq("anSubSize") } : null;
  if (kind === "capability") {
    return ["/api/stats/capability", { ...base, lsl: numOrNull("anLsl"), usl: numOrNull("anUsl"), target: numOrNull("anTarget"),
      subgroup, within: $("anWithin").value, transform: $("anTransform").value, lambda: numOrNull("anLam"),
      conf: numReq("anCapConf"), ci_bound: $("anCapBound").value }];
  }
  if (kind === "nonnormal") return ["/api/stats/capability_nonnormal", { ...base, lsl: numOrNull("anLsl"), usl: numOrNull("anUsl"), dist: $("anDist").value }];
  if (kind === "sixpack") return ["/api/stats/sixpack", { ...base, lsl: numOrNull("anLsl"), usl: numOrNull("anUsl"), target: numOrNull("anTarget"),
    subgroup, within: $("anWithin").value, conf: numReq("anCapConf") }];
  if (kind === "rational") return ["/api/stats/rational", { ...base, subgroup }];
  if (kind === "tolerance") return ["/api/stats/tolerance", { ...base, p: numReq("anTolP"), conf: numReq("anTolConf"),
    sides: $("anTolSides").value, method: $("anTolMethod").value }];
  const test = $("anTest").value, f = TEST_FORM[test];
  const req = { ...base, test, alternative: $("anAlt").value, conf: numReq("anConf") };
  if (f.prop && $("anSum").value === "1") {
    req.summary = test === "prop_one" ? { k: numReq("anK1"), n: numReq("anN1") }
      : { k1: numReq("anK1"), n1: numReq("anN1"), k2: numReq("anK2"), n2: numReq("anN2") };
  }
  // 比例检验用汇总数时不带藏起来的分组列、第 2 列、事件（以前照样带着，“本结果”一行写着没用到的分组列）
  if (!req.summary && (f.col2 || f.paired || f.optPaired)) {
    if ($("anLayout").value === "by" && !f.paired && !f.optPaired) req.by = $("anBy").value;
    else if (f.multi) req.columns = [...$("anCols").selectedOptions].map(o => o.value);
    else if ($("anCol2").value) req.column2 = $("anCol2").value;
  }
  if (f.prop) { if (!req.summary) req.event = $("anEvent").value; req.method = $("anMethod").value; }
  sameColumnGuard(test, f, req);
  if (f.eq) req.equal_var = $("anEq").value === "1";
  const h0Key = { t_one: "mu0", t_two: "diff0", t_paired: "diff0", prop_one: "p0", var_one: "sigma0", sign: "m0", wilcoxon: "m0" }[test];
  // 假设值清空不再按 0 检验（Number("") = 0）：空着就报“请填写 xx”并贴到框旁
  if (h0Key) req[h0Key] = numReq("anH0");
  return ["/api/stats/test", req];
}

// ---------------------------------------------------------------- 画图
let PLOT_W = 760;   // 直方图、概率图的坐标宽度（能力六合图里用窄的，见 quality.js）
function histPlot(hg, spec) {
  const W = PLOT_W, H = 250, L = 24, R = 24, T = 18, B = 24;
  const xs = [...hg.edges, ...hg.grid];
  const lo = Math.min(...xs), hi = Math.max(...xs);
  const top = Math.max(...hg.counts, ...hg.within, ...hg.overall) * 1.08 || 1;
  const X = v => L + (W - L - R) * (v - lo) / (hi - lo || 1), Y = v => T + (H - T - B) * (1 - v / top);
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img" });
  if (typeof Plates !== "undefined") { if (Number.isFinite(spec.lsl) && spec.lsl > lo) Plates.zoneRect(svg, L, T, X(spec.lsl) - L, H - T - B, "zoneout"); if (Number.isFinite(spec.usl) && spec.usl < hi) Plates.zoneRect(svg, X(spec.usl), T, W - R - X(spec.usl), H - T - B, "zoneout"); }
  hg.counts.forEach((c, i) => svg.append(svgEl("rect", { x: X(hg.edges[i]) + 0.5, y: Y(c), width: Math.max(X(hg.edges[i + 1]) - X(hg.edges[i]) - 1, 0.5),
    height: Y(0) - Y(c), fill: color(0), "fill-opacity": 0.35 })));
  [["within", color(1), "none"], ["overall", color(2), "5 3"]].forEach(([k, c, dash]) => {
    const d = hg.grid.map((g, i) => `${i ? "L" : "M"}${X(g).toFixed(1)},${Y(hg[k][i]).toFixed(1)}`).join("");
    svg.append(svgEl("path", { d, fill: "none", stroke: c, "stroke-width": 1.6, "stroke-dasharray": dash }));
  });
  [["LSL", spec.lsl], ["目标", spec.target], ["USL", spec.usl]].forEach(([name, v]) => {
    if (v === null || v === undefined) return;
    const col = name === "目标" ? "var(--good)" : "var(--bad)";
    svg.append(svgEl("line", { x1: X(v), x2: X(v), y1: T, y2: H - B, stroke: col, "stroke-dasharray": "6 3" }));
    const t = svgEl("text", { x: X(v), y: T - 2, "text-anchor": "middle" }); t.textContent = name; svg.append(t);
  });
  roundTicks(lo, hi, W < 600 ? 4 : 7).forEach(([v, s]) => { const t = svgEl("text", { x: X(v), y: H - 6, "text-anchor": "middle" }); t.textContent = s; svg.append(t); });
  svg.append(svgEl("line", { x1: L, x2: W - R, y1: H - B, y2: H - B, stroke: "var(--fs-text)", "stroke-width": 1 }));
  return svg;
}

function probPlot(pl) {
  const W = PLOT_W, H = 260, L = 44, R = 20, T = 10, B = 24;
  const ticks = [0.01, 0.05, 0.25, 0.5, 0.75, 0.95, 0.99];
  const qt = { 0.01: -2.326, 0.05: -1.645, 0.25: -0.674, 0.5: 0, 0.75: 0.674, 0.95: 1.645, 0.99: 2.326 };
  const qlo = Math.min(-2.5, ...pl.q), qhi = Math.max(2.5, ...pl.q);
  const { mean, sd } = pl.line;
  const xlo = Math.min(...pl.x, mean + sd * qlo), xhi = Math.max(...pl.x, mean + sd * qhi);
  const X = v => L + (W - L - R) * (v - xlo) / (xhi - xlo || 1), Y = q => T + (H - T - B) * (1 - (q - qlo) / (qhi - qlo));
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img" });
  const axis = "var(--fs-grid)";   // 用变量，切深浅色时跟着变
  ticks.forEach(p => { svg.append(svgEl("line", { x1: L, x2: W - R, y1: Y(qt[p]), y2: Y(qt[p]), stroke: axis }));
    const t = svgEl("text", { x: L - 4, y: Y(qt[p]) + 4, "text-anchor": "end" }); t.textContent = `${p * 100}%`; svg.append(t); });
  svg.append(svgEl("line", { x1: X(mean + sd * qlo), y1: Y(qlo), x2: X(mean + sd * qhi), y2: Y(qhi), stroke: color(1), "stroke-width": 1.5 }));
  pl.x.forEach((v, i) => svg.append(svgEl("circle", { cx: X(v), cy: Y(pl.q[i]), r: 2.4, fill: color(0) })));
  roundTicks(xlo, xhi, W < 600 ? 4 : 7).forEach(([v, s]) => { const t = svgEl("text", { x: X(v), y: H - 6, "text-anchor": "middle" }); t.textContent = s; svg.append(t); });
  return svg;
}

// ---------------------------------------------------------------- 显示结果
// α = 1 − 用户选的置信水平（后端随结果带回 conf），与智能解读用同一个 α
const verdict = (p, alpha = 0.05) => { if (p === null || p === undefined) return "";
  const a = +alpha.toFixed(4), pct = +(a * 100).toFixed(2);
  return p < a ? `p = ${fmt(p, 4)} < ${a}：在 ${pct}% 水平上拒绝原假设。` : `p = ${fmt(p, 4)} ≥ ${a}：没有足够证据拒绝原假设。`; };
const ciText = (ci) => !ci ? "—" : `[${ci[0] === null ? "−∞" : fmt(ci[0])}, ${ci[1] === null ? "+∞" : fmt(ci[1])}]`;
const notesList = (notes) => { const box = el("div"); (notes || []).forEach(n => box.append(el("div", { class: "why" }, n))); return box; };

function renderNormality(r, out) {
  out.append(el("h2", {}, `正态性：${r.input.column}`));
  const sw = r.shapiro_wilk, ad = r.anderson_darling;
  out.append(table(["检验", "统计量", "p 值", "结论（α = 0.05）"], [
    ["Shapiro-Wilk", sw.error ? "—" : `W = ${fmt(sw.W)}`, sw.error ? "—" : sw.p, sw.error || (sw.p < 0.05 ? "不像正态分布" : "与正态分布相容")],
    ["Anderson-Darling", ad.error ? "—" : `A² = ${fmt(ad.A2)}`, ad.error ? "—" : ad.p, ad.error || (ad.p < 0.05 ? "不像正态分布" : "与正态分布相容")],
  ]));
  out.append(el("h2", { style: "margin-top:var(--sp3)" }, "正态概率图"));
  out.append(el("p", { class: "small" }, "点越贴近直线越像正态分布；两端弯曲说明有偏态或厚尾。"));
  out.append(figure("正态概率图", probPlot(r.plot)));
  const d = r.describe;
  out.append(el("h2", { style: "margin-top:var(--sp3)" }, "描述统计"));
  out.append(table(["n", "缺失", "均值", "标准差", "最小", "Q1", "中位数", "Q3", "最大", "偏度", "峰度"],
    [[d.n, r.input.missing, d.mean, d.sd, d.min, d.q1, d.median, d.q3, d.max, d.skewness, d.kurtosis]], { left: 0 }));
}

function renderCapability(r, out) {
  out.append(el("h2", {}, `过程能力：${r.input.column}`));
  out.append(notesList(r.notes));
  const lg = el("div", { class: "legend" });
  out.append(lg);
  [["直方图", color(0)], ["组内（短期）正态曲线", color(1)], ["整体（长期）正态曲线", color(2)]].forEach(([t, c]) => { const s = el("span", {}, t); s.style.setProperty("--c", c); lg.append(s); });
  const spec = r.boxcox ? r.boxcox.spec_transformed : r.johnson ? r.johnson.spec_transformed : r.spec;
  out.append(figure("能力直方图", histPlot(r.histogram, spec)));
  const w = r.within, o = r.overall;
  out.append(table(["", "组内（Cp 系列）", "整体（Pp 系列）"], [
    ["标准差", r.sd_within, r.sd_overall],
    ["Cp / Pp", w.Cp, o.Pp], ["CPL / PPL", w.CPL, o.PPL], ["CPU / PPU", w.CPU, o.PPU], ["Cpk / Ppk", w.Cpk, o.Ppk],
  ], { digits: 3 }));
  out.append(el("p", { class: "small" }, `均值 ${fmt(r.mean)}，n = ${r.n}${r.subgroups ? `，${r.subgroups.count} 个子组` : ""}。组内标准差：${r.within_method}。` +
    `Ppk 的 ${o.conf * 100}% 置信区间 ${ciText(o.Ppk_ci)}${o.Pp_ci ? `，Pp ${ciText(o.Pp_ci)}` : ""}${o.Cpm !== null ? `，Cpm = ${fmt(o.Cpm, 3)}` : ""}。`));
  const pp = r.ppm;
  out.append(table(["不合格品率（PPM）", "低于下限", "高于上限", "合计"], [
    ["实际观测", pp.observed.below, pp.observed.above, pp.observed.total],
    ["预期（整体）", pp.expected_overall.below, pp.expected_overall.above, pp.expected_overall.total],
    ["预期（组内）", pp.expected_within.below, pp.expected_within.above, pp.expected_within.total],
  ], { digits: 1 }));
  if (r.boxcox) out.append(el("p", { class: "small" }, `Box-Cox：最大似然 λ = ${fmt(r.boxcox.lambda_mle, 3)}（95% 区间 ${ciText(r.boxcox.lambda_ci)}），` +
    `取整后为 ${r.boxcox.lambda_rounded}，本次使用 λ = ${fmt(r.boxcox.lambda_used, 3)}。`));
  if (r.johnson) out.append(el("p", { class: "small" }, `Johnson ${r.johnson.family}：${r.johnson.equation}（变换前 AD p = ${fmt(r.johnson.original.p, 4)}，` +
    `变换后 p = ${fmt(r.johnson.p, 4)}；Chou 等（1998）的 z 网格法，${r.johnson.n_candidates} 个候选）。`));
  if (r.normality) out.append(el("p", { class: "small" }, `${r.boxcox || r.johnson ? "变换后" : ""}数据的 Anderson-Darling 正态性检验 p = ${fmt(r.normality.p, 4)}。`));
  if (r.ci) out.append(capCiBlock(r.ci));
}

// 各组明细：纵向表（组名、n、均值、标准差、中位数、比例），组多时在自己的框里滚动，不再拼成一长行把页面撑宽
function groupDetailTable(r) {
  const inp = r.input || {};
  const cols = [["n", Array.isArray(r.n) ? r.n : null, 0], ["均值", r.means, 4], ["标准差", r.sds, 4], ["中位数", r.medians, 4], ["比例", r.props, 4]]
    .filter(c => Array.isArray(c[1]) && c[1].length);
  const k = Math.max(0, ...cols.map(c => c[1].length), Array.isArray(inp.groups) ? inp.groups.length : 0);
  if (!k || (!cols.length && !(Array.isArray(inp.groups) && inp.groups.length > 2))) return null;
  const names = Array.from({ length: k }, (_, i) => (Array.isArray(inp.groups) && inp.groups[i] !== undefined ? String(inp.groups[i]) : `第 ${i + 1} 组`));
  const rows = names.map((g, i) => [g, ...cols.map(c => (c[1][i] === undefined || c[1][i] === null ? "—" : (typeof c[1][i] === "number" ? fmt(c[1][i], c[2] || 4) : String(c[1][i]))))]);
  const box = el("div", { class: "grp-detail", role: "region", "aria-label": "各组明细" });
  box.append(table(["组", ...cols.map(c => c[0])], rows));
  return box;
}

function renderTest(r, out) {
  out.append(el("h2", {}, r.name));
  // 标量结果（统计量、p 值、自由度……）放在最上面，始终在视口里
  // 统计量名称：英文界面用 name_en（中文名如“大于假设值的个数”不在翻译表里）
  const stName = (typeof LANG !== "undefined" && LANG === "en" && r.statistic.name_en) ? r.statistic.name_en : r.statistic.name;
  const rows = [[stName, r.statistic.value === null || r.statistic.value === undefined ? "—（无定义）" : r.statistic.value], ["p 值", r.p]];
  if (r.df !== undefined) rows.push(["自由度", Array.isArray(r.df) ? r.df.map(v => fmt(v, 2)).join("，") : fmt(r.df, 2)]);
  if (r.estimate !== undefined) rows.push([r.estimate_label ? zhEn(`估计值（${r.estimate_label}）`, `Estimate (${r.estimate_label_en || r.estimate_label})`) : "估计值", r.estimate]);
  if (r.ci && !(r.ci[0] === null && r.ci[1] === null)) {
    // 单侧界：另一端用参数的取值范围（比例为 0 / 1，比例差为 −1 / 1，标准差为 0），不写 −∞
    const rg = r.param_range || [null, null];
    const ci = [r.ci[0] === null ? rg[0] : r.ci[0], r.ci[1] === null ? rg[1] : r.ci[1]];
    const side = r.alternative === "two-sided" ? "" : r.ci[0] === null ? `（单侧上限 ${fmt(r.ci[1])}）` : `（单侧下限 ${fmt(r.ci[0])}）`;
    rows.push([`${fmt((r.ci_conf || r.conf || 0.95) * 100, r.ci_conf ? 2 : 1)}% 置信${r.alternative === "two-sided" ? "区间" : "界"}${r.ci_conf ? "（实际达到）" : ""}${r.ci_method ? `（${r.ci_method}）` : ""}`, ciText(ci) + side]);
  }
  if (r.n !== undefined) rows.push([r.n_total !== undefined && r.n_total !== r.n ? "有效样本量（去掉等于假设值的）" : "样本量", Array.isArray(r.n) ? (r.n.length <= 2 ? r.n.join("，") : `${r.n.length} 组，共 ${r.n.reduce((a, b) => a + (+b || 0), 0)}`) : r.n]);
  if (r.n_total !== undefined && r.n_total !== r.n) rows.push(["原始个数", r.n_total]);
  if (r.ci && r.ci[0] === null && r.ci[1] === null && r.ci_max_conf) rows.push(["置信区间", `给不出（最多只能达到 ${fmt(r.ci_max_conf * 100, 4)}%）`]);
  if (r.fisher_p !== undefined) rows.push(["Fisher 精确检验 p 值" + (r.primary === "fisher" ? "（主要结论）" : ""), r.fisher_p]);
  if (r.z_p !== undefined && r.primary === "fisher") rows.push(["z 检验 p 值（正态近似，仅供参考）", r.z_p]);
  if (r.levene) rows.push(["Brown-Forsythe（Levene）p 值", r.levene.p]);
  if (r.welch) rows.push(["Welch 方差分析 p 值（不假定方差相等）", r.welch.p]);
  if (r.counts) rows.push(["大于 / 小于 / 等于假设值", `${r.counts.above} / ${r.counts.below} / ${r.counts.equal}`]);
  if (r.method) rows.push(["p 值算法", r.method]);
  if (r.r2 !== undefined) rows.push(["R²（组间平方和占比）", r.r2]);
  const inp = r.input || {};
  if (inp.event) rows.push(["事件", inp.event]);
  if (Array.isArray(inp.event_counts) && inp.event_counts.length)
    rows.push(["事件数 / 有效个数", inp.event_counts.map(c => `${c[0]} / ${c[1]}`).join("；")]);
  if (inp.data && inp.data.text_zh) rows.push(["数据", pickLang(inp.data, "text_zh")]);
  const sc = table(["项目", "值"], rows); sc.classList.add("an-scalars");
  out.append(sc);
  out.append(el("p", {}, verdict(r.p, 1 - (r.conf > 0.5 && r.conf < 1 ? r.conf : 0.95))));
  out.append(el("p", {}, pickLang(r, "hypothesis")));
  const g = groupDetailTable(r);
  if (g) { out.append(el("h3", { class: "small" }, `各组明细（${g.querySelectorAll("tr").length - 1} 组）`)); out.append(g); }
  if (Array.isArray(r.games_howell) && r.games_howell.length) {
    out.append(el("h3", { class: "small" }, "Games–Howell 两两比较（不假定方差相等）"));
    out.append(table(["比较", "差值", "下限", "上限", "自由度", "p 值", "显著"],
      r.games_howell.map(p => [`${p.b} − ${p.a}`, p.diff, p.lower, p.upper, p.df, p.p, p.significant ? "是" : "否"]), { digits: 4 }));
  }
  out.append(notesList(r.notes));
}

$("anRun").onclick = async () => {
  const btn = $("anRun"), msg = $("anMsg"), out = $("anOut");
  if (needData("anDs", btn, msg)) return;
  busy(btn, msg, "正在计算……");
  try {
    const [url, req] = analysisRequest();
    // 非正态能力（自动选分布要拟合十几种分布、再自助重抽）走后台任务：有进度、可取消；其余分析很快，直接请求
    const r = url === "/api/stats/capability_nonnormal" && typeof runJob === "function" ? await runJob("nonnormal", url, req, msg) : await post(url, req);
    btn.disabled = false; msg.textContent = "";
    out.innerHTML = "";
    ({ "/api/stats/normality": renderNormality, "/api/stats/capability": renderCapability, "/api/stats/test": renderTest,
       "/api/stats/capability_nonnormal": renderNonnormal, "/api/stats/sixpack": renderSixpack, "/api/stats/rational": renderRational,
       "/api/stats/tolerance": renderTolerance })[url](r, out);
    const kind = { "/api/stats/normality": "normality", "/api/stats/capability": "capability", "/api/stats/test": "hypothesis",
      "/api/stats/capability_nonnormal": "capability", "/api/stats/sixpack": "capability", "/api/stats/rational": "capability",
      "/api/stats/tolerance": "capability" }[url];
    const ib = insightBlock(r.interpretation, kind, r);
    // 检验：统计量和 p 值的表在最上面，智能解读跟在它后面
    const sc = out.querySelector(".an-scalars");
    if (sc && sc.parentNode === out) sc.insertAdjacentElement("afterend", ib); else out.prepend(ib);
  } catch (e) { fail(btn, msg, e); }
};
["anKind", "anTest", "anSum", "anLayout", "anSubMode", "anTransform"].forEach(id => $(id).addEventListener("change", syncAnalysisForm));
$("anTest").addEventListener("change", () => {
  const f = TEST_FORM[$("anTest").value]; $("anH0").value = f.h0Default ?? 0;
  // 换检验时第 2 列默认留空，免得沿用上一次的列（尤其是和第 1 列相同的列）
  const c2 = $("anCol2"); if (c2) { c2.value = ""; c2._userCol = undefined; }
});
datasetSelect($("anDs"), fillAnalysisColumns);
