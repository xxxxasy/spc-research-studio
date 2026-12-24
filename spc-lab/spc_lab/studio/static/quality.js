"use strict";
// 分析页与“多元与测量”页第 3 轮功能的结果显示：能力置信区间、非正态能力、能力六合图、合理子组检验、容差区间，
// 嵌套型量具 R&R、属性一致性、量具线性与偏倚、类型 1 量具研究。计算都在本机 Python（quality_api.py）里完成。
// 用到 common.js 的 el、svgEl、table、figure、fmt、color、makeCollapsible，analysis.js 的 histPlot、probPlot，
// msa.js 的 msaBars、msaLegend、msaSrc、msaAnovaTable（都在点击“计算”之后才调用，脚本加载顺序无关）。

const qEn = () => typeof LANG !== "undefined" && LANG === "en";
const qPct = (v, d = 1) => (v === null || v === undefined || !Number.isFinite(+v)) ? "—" : `${fmt(+v, d)}%`;
const qCi = (lo, hi) => `[${lo === null || lo === undefined ? "−∞" : fmt(lo, 3)}, ${hi === null || hi === undefined ? "+∞" : fmt(hi, 3)}]`;

// 可折叠的小节：标题 + 内容
function qSection(out, title, open = true) {
  const box = el("div", { class: "qsec" });
  box.append(el("h3", {}, title));
  out.append(box);
  if (typeof makeCollapsible === "function") makeCollapsible(box, { open });
  return box;
}

// 轴与刻度。QW：图的坐标宽度；六合图里每张只占半栏，用窄的坐标画，字才不会缩得看不清
let QW = 760;
function qTicks(lo, hi, k = 5) {
  if (!(hi > lo)) { hi = lo + 1; lo -= 1; }
  const raw = (hi - lo) / k, p = 10 ** Math.floor(Math.log10(raw)), m = raw / p;
  const step = (m <= 1 ? 1 : m <= 2 ? 2 : m <= 5 ? 5 : 10) * p;
  const a = Math.ceil(lo / step - 1e-9) * step, out = [];
  for (let v = a; v <= hi + step * 1e-6; v += step) out.push(+v.toPrecision(12));
  return out;
}
function qFrame(W, H, L, R, T, B, xlo, xhi, ylo, yhi, { xlab, ylab, xticks = true, yticks = true } = {}) {
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img" });
  const X = v => L + (W - L - R) * (v - xlo) / ((xhi - xlo) || 1), Y = v => T + (H - T - B) * (1 - (v - ylo) / ((yhi - ylo) || 1));
  svg.append(svgEl("rect", { x: L, y: T, width: W - L - R, height: H - T - B, fill: "#fff", stroke: "#dfe5e0" }));
  if (yticks) qTicks(ylo, yhi, 4).forEach(v => {
    svg.append(svgEl("line", { x1: L, x2: W - R, y1: Y(v), y2: Y(v), stroke: "#eef2ef" }));
    const t = svgEl("text", { x: L - 5, y: Y(v) + 4, "text-anchor": "end" }); t.textContent = String(+v.toPrecision(4)); svg.append(t);
  });
  if (xticks) qTicks(xlo, xhi, W < 600 ? 4 : 6).forEach(v => {
    const t = svgEl("text", { x: X(v), y: H - B + 14, "text-anchor": "middle" }); t.textContent = String(+v.toPrecision(4)); svg.append(t);
  });
  if (xlab) { const t = svgEl("text", { x: (L + W - R) / 2, y: H - 3, "text-anchor": "middle", class: "lbl" }); t.textContent = xlab; svg.append(t); }
  if (ylab) { const t = svgEl("text", { x: 11, y: (T + H - B) / 2, "text-anchor": "middle", class: "lbl", transform: `rotate(-90 11 ${(T + H - B) / 2})` }); t.textContent = ylab; svg.append(t); }
  return { svg, X, Y };
}
const qArr = (v, n) => Array.isArray(v) ? v : Array(n).fill(v);
const qPath = (xs, ys, X, Y) => {
  let d = "", open = false;
  ys.forEach((v, i) => { if (v === null || !Number.isFinite(v)) { open = false; return; } d += `${open ? "L" : "M"}${X(xs[i]).toFixed(1)},${Y(v).toFixed(1)}`; open = true; });
  return d;
};

// 控制图：values、cl（数或数组）、ucl / lcl（数组，可随子组大小变化）、flags（超限点下标）
function qControlChart(c, { height = 200, ylab, first = 1 } = {}) {
  const n = c.values.length, W = QW, H = height, L = 56, R = QW < 600 ? 88 : 72, T = 12, B = 28;
  const cl = qArr(c.cl, n), ucl = qArr(c.ucl, n), lcl = qArr(c.lcl, n);
  const all = [...c.values, ...ucl, ...lcl].filter(v => v !== null && Number.isFinite(v));
  let lo = Math.min(...all), hi = Math.max(...all); const pad = (hi - lo) * 0.06 || 1; lo -= pad; hi += pad;
  const xs = c.values.map((_, i) => i + first);
  const { svg, X, Y } = qFrame(W, H, L, R, T, B, first - 0.5, first + n - 0.5, lo, hi, { ylab });
  const step = (a, col, dash, lab) => {
    const d = a.map((v, i) => v === null || !Number.isFinite(v) ? "" : `M${X(xs[i] - 0.5).toFixed(1)},${Y(v).toFixed(1)}H${X(xs[i] + 0.5).toFixed(1)}`).join("");
    svg.append(svgEl("path", { d, fill: "none", stroke: col, "stroke-width": 1.1, "stroke-dasharray": dash }));
    const last = a[a.length - 1];
    if (last !== null && Number.isFinite(last)) { const t = svgEl("text", { x: W - R + 4, y: Y(last) + 4, class: "lbl", fill: col }); t.textContent = `${lab}=${String(+(+last).toPrecision(4))}`; svg.append(t); }
  };
  step(ucl, "var(--bad)", "6 3", "UCL"); step(lcl, "var(--bad)", "6 3", "LCL"); step(cl, "var(--green)", "", "CL");
  svg.append(svgEl("path", { d: qPath(xs, c.values, X, Y), fill: "none", stroke: color(0), "stroke-width": 1.2 }));
  c.values.forEach((v, i) => { if (v === null || !Number.isFinite(v)) return;
    const bad = (c.flags || []).includes(i);
    svg.append(svgEl("circle", { cx: X(xs[i]), cy: Y(v), r: bad ? 3.2 : 2.2, fill: bad ? "var(--bad)" : color(0) })); });
  return svg;
}

// ---------------------------------------------------------------- 能力指数置信区间表（分析页“过程能力”和六合图共用）
function capCiBlock(ci) {
  const box = el("div");
  const conf = fmt(ci.conf * 100, 1), lower = ci.bound === "lower";
  box.append(el("h3", {}, lower ? `能力指数的 ${conf}% 单侧置信下限` : `能力指数的 ${conf}% 置信区间`));
  box.append(table(lower ? ["指数", "估计值", "下限", "方法"] : ["指数", "估计值", "下限", "上限", "方法"],
    ci.rows.map(rw => lower ? [rw.index, rw.estimate, rw.lower, rw.method] : [rw.index, rw.estimate, rw.lower, rw.upper, rw.method]), { digits: 3 }));
  box.append(el("p", { class: "small" }, (qEn() ? ci.method_note.en : ci.method_note.zh) + "。"));
  if (typeof makeCollapsible === "function") makeCollapsible(box);
  return box;
}

// ---------------------------------------------------------------- 非正态能力
function qFitHist(h, spec) {
  const W = 760, H = 240, L = 46, R = 12, T = 16, B = 26;
  const xs = [...h.edges, ...h.grid], lo = Math.min(...xs), hi = Math.max(...xs);
  const top = Math.max(...h.counts, ...h.fit) * 1.1 || 1;
  const { svg, X, Y } = qFrame(W, H, L, R, T, B, lo, hi, 0, top);
  h.counts.forEach((c, i) => svg.append(svgEl("rect", { x: X(h.edges[i]) + 0.5, y: Y(c), width: Math.max(X(h.edges[i + 1]) - X(h.edges[i]) - 1, 0.5),
    height: Y(0) - Y(c), fill: color(0), "fill-opacity": 0.35 })));
  svg.append(svgEl("path", { d: qPath(h.grid, h.fit, X, Y), fill: "none", stroke: color(1), "stroke-width": 1.7 }));
  [["LSL", spec.lsl], ["目标", spec.target], ["USL", spec.usl]].forEach(([nm, v]) => {
    if (v === null || v === undefined) return;
    svg.append(svgEl("line", { x1: X(v), x2: X(v), y1: T, y2: H - B, stroke: nm === "目标" ? "var(--good)" : "var(--bad)", "stroke-dasharray": "6 3" }));
    const t = svgEl("text", { x: X(v), y: T - 3, "text-anchor": "middle" }); t.textContent = nm; svg.append(t);
  });
  return svg;
}
function qFitProb(pp, xlab) {
  const W = 760, H = 260, L = 56, R = 12, T = 12, B = 30;
  const all = [...pp.x, ...pp.fitted].filter(Number.isFinite), lo = Math.min(...all), hi = Math.max(...all);
  const { svg, X, Y } = qFrame(W, H, L, R, T, B, lo, hi, lo, hi, { xlab: xlab || "拟合分布的分位数", ylab: "数据" });
  svg.append(svgEl("line", { x1: X(lo), y1: Y(lo), x2: X(hi), y2: Y(hi), stroke: color(1), "stroke-width": 1.4 }));
  pp.x.forEach((v, i) => { if (Number.isFinite(pp.fitted[i])) svg.append(svgEl("circle", { cx: X(pp.fitted[i]), cy: Y(v), r: 2.3, fill: color(0) })); });
  return svg;
}
function renderNonnormal(r, out) {
  const en = qEn();
  out.append(el("h2", {}, `${en ? "Non-normal capability" : "非正态过程能力"}：${r.input.column}（${en ? r.dist_name.en : r.dist_name.zh}）`));
  const prm = Object.entries(r.params).map(([k, v]) => `${k} = ${fmt(v, 4)}`).join("，");
  out.append(el("p", { class: "small" }, `${en ? "Fitted parameters (MLE)" : "最大似然估计的参数"}：${prm}。AD = ${fmt(r.A2, 3)}，${r.p_text}。`));
  out.append(figure(en ? "Capability histogram with fitted density" : "能力直方图与拟合密度", qFitHist(r.histogram, r.spec)));
  out.append(figure(en ? "Probability plot against the fitted distribution" : "拟合分布概率图（点贴近直线说明拟合好）", qFitProb(r.probplot)));
  const pi = r.indices.percentile, zi = r.indices.z;
  out.append(table(["指数", "百分位法（ISO 22514-2）", "Z 值法（尾部概率换算）"], [
    ["Pp", pi.Pp, zi.Pp], ["PPL", pi.PPL, zi.PPL], ["PPU", pi.PPU, zi.PPU], ["Ppk", pi.Ppk, zi.Ppk]], { digits: 3 }));
  out.append(el("p", { class: "small" }, `${en ? "Fitted percentiles" : "拟合分布的分位数"}：0.135% = ${fmt(r.percentiles.p00135)}，50% = ${fmt(r.percentiles.p50)}，99.865% = ${fmt(r.percentiles.p99865)}。` +
    (en ? r.method_note.en : r.method_note.zh) + "。"));
  const pp = r.ppm;
  out.append(table(["不合格品率（PPM）", "低于下限", "高于上限", "合计"], [
    ["实际观测", pp.observed.below, pp.observed.above, pp.observed.total],
    ["预期（拟合分布）", pp.expected.below, pp.expected.above, pp.expected.total]], { digits: 1 }));
  const bt = pp.expected_boot;   // 尾部外推的自助区间（固定所选分布族）
  if (bt && bt.total) out.append(el("p", { class: "small" }, `${en ? "Expected PPM" : "预期 PPM"} ${Math.round(bt.level * 100)}% ${en ? "interval" : "区间"} ${qCi(bt.total[0], bt.total[1])}` +
    (bt.Ppk ? `，Ppk ${qCi(bt.Ppk[0], bt.Ppk[1])}` : "") + `。${en ? bt.note.en : bt.note.zh}。`));
  const rk = qSection(out, en ? "Distribution identification (sorted by AD)" : "分布识别（按 Anderson-Darling 统计量排序）");
  rk.append(table(["分布", "AD", "p 值", "三参数 vs 两参数 LRT p", "参数"],
    r.ranking.map(f => [en ? f.name_en : f.name, f.A2, f.p_text, f.lrt_p ?? "—", Object.entries(f.params).map(([k, v]) => `${k}=${fmt(v, 4)}`).join(", ")]), { digits: 3 }));
  if (r.skipped && r.skipped.length) rk.append(el("p", { class: "small" }, `${en ? "Not fitted" : "未拟合"}：` + r.skipped.map(s => `${s.dist}（${s.reason}）`).join("；")));
  rk.append(el("p", { class: "small" }, "AD 的 p 值：正态、对数正态按公式；指数、Weibull、极值、Logistic 按 D'Agostino & Stephens（1986）表插值；表外记为“> 0.25”或“< 0.005”；三参数分布和 Gamma 没有可靠的表，不给 p 值，按 AD 大小比较，并用似然比检验看阈值参数是否必要。"));
  const tr = qSection(out, en ? "Capability after a transform (normal on the transformed scale)" : "变换后按正态计算的能力（对照）");
  tr.append(table(["处理", "Pp", "Ppk", "预期 PPM", "变换后正态性 p", "说明"], r.transforms.map(t => [
    { none: "不变换", boxcox: "Box-Cox", johnson: "Johnson" }[t.transform], t.Pp ?? "—", t.Ppk ?? "—", t.ppm ?? "—", t.normal_p ?? "—",
    t.error || (t.transform === "boxcox" && t.detail !== null ? `λ = ${fmt(t.detail, 3)}` : t.detail || "")]), { digits: 3 }));
}

// ---------------------------------------------------------------- 能力六合图
function qLastSub(last) {
  const W = QW, H = 200, L = 56, R = 12, T = 12, B = 28;
  const all = last.values.flat().filter(Number.isFinite);
  let lo = Math.min(...all), hi = Math.max(...all); const pad = (hi - lo) * 0.08 || 1; lo -= pad; hi += pad;
  const i0 = last.index[0], i1 = last.index[last.index.length - 1];
  const { svg, X, Y } = qFrame(W, H, L, R, T, B, i0 - 0.5, i1 + 0.5, lo, hi, { xlab: "子组", ylab: "值" });
  last.values.forEach((vals, j) => {
    const x = X(last.index[j]);
    const fin = vals.filter(Number.isFinite);
    if (fin.length > 1) svg.append(svgEl("line", { x1: x, x2: x, y1: Y(Math.min(...fin)), y2: Y(Math.max(...fin)), stroke: "#c9d3cc" }));
    fin.forEach(v => svg.append(svgEl("circle", { cx: x, cy: Y(v), r: 2.2, fill: color(0), "fill-opacity": 0.8 })));
  });
  return svg;
}
function qCapPlot(cp) {
  const W = QW, H = 150, L = QW < 600 ? 50 : 90, R = 16, T = 18, B = 26;
  const sp = cp.spec, vals = [...cp.within, ...cp.overall, sp.lsl, sp.usl, sp.target].filter(v => v !== null && v !== undefined && Number.isFinite(v));
  let lo = Math.min(...vals), hi = Math.max(...vals); const pad = (hi - lo) * 0.08 || 1; lo -= pad; hi += pad;
  const { svg, X } = qFrame(W, H, L, R, T, B, lo, hi, 0, 3, { yticks: false });
  [["组内", cp.within, 1, color(1)], ["整体", cp.overall, 2, color(2)], ["规格", [sp.lsl, sp.usl], 3, "var(--bad)"]].forEach(([nm, iv, row, col]) => {
    const y = T + (H - T - B) * (row - 0.5) / 3;
    const t = svgEl("text", { x: L - 8, y: y + 4, "text-anchor": "end", class: "lbl" }); t.textContent = nm; svg.append(t);
    const a = iv[0] ?? lo, b = iv[1] ?? hi;
    svg.append(svgEl("line", { x1: X(a), x2: X(b), y1: y, y2: y, stroke: col, "stroke-width": 2 }));
    [iv[0], iv[1]].forEach(v => { if (v !== null && v !== undefined) svg.append(svgEl("line", { x1: X(v), x2: X(v), y1: y - 7, y2: y + 7, stroke: col, "stroke-width": 2 })); });
    if (row < 3) svg.append(svgEl("circle", { cx: X(cp.mean), cy: y, r: 3, fill: col }));
  });
  if (sp.target !== null && sp.target !== undefined) svg.append(svgEl("line", { x1: X(sp.target), x2: X(sp.target), y1: T, y2: H - B, stroke: "var(--good)", "stroke-dasharray": "4 3" }));
  return svg;
}
function renderSixpack(r, out) {
  const en = qEn(), c = r.capability, top = r.charts.top, bot = r.charts.bottom;
  out.append(el("h2", {}, `${en ? "Capability sixpack" : "能力六合图"}：${r.input.column}`));
  const grid = el("div", { class: "sixpack" });
  grid.style.cssText = "display:grid;grid-template-columns:repeat(auto-fit,minmax(340px,1fr));gap:8px";
  const name = { I: "单值图（I）", Xbar: "X̄ 图", MR: "移动极差图（MR）", R: "极差图（R）", S: "标准差图（S）" };
  QW = 440; PLOT_W = 440;
  try {
  grid.append(figure(`① ${name[top.kind]}`, qControlChart(top, { ylab: top.kind === "I" ? "值" : "子组均值" })));
  grid.append(figure(`② ${name[bot.kind]}`, qControlChart(bot, { ylab: bot.kind })));
  grid.append(figure(`③ ${en ? "Last 25 subgroups" : "最后 25 个子组"}`, qLastSub(r.last)));
  grid.append(figure(`④ ${en ? "Capability histogram" : "能力直方图（组内 / 整体正态曲线）"}`, histPlot(c.histogram, c.spec)));
  grid.append(figure(`⑤ ${en ? "Normal probability plot" : "正态概率图"}${r.normality ? `（AD = ${fmt(r.normality.A2, 3)}，p = ${fmt(r.normality.p, 3)}）` : ""}`, probPlot(r.probplot)));
  grid.append(figure(`⑥ ${en ? "Capability plot" : "能力图（±3σ 区间与规格）"}`, qCapPlot(r.capplot)));
  } finally { QW = 760; PLOT_W = 760; }
  out.append(grid);
  const w = c.within, o = c.overall;
  out.append(table(["", "组内", "整体"], [
    ["均值", c.mean, c.mean], ["标准差", c.sd_within, c.sd_overall], ["Cp / Pp", w.Cp, o.Pp], ["Cpk / Ppk", w.Cpk, o.Ppk],
    ["Cpm", "—", o.Cpm ?? "—"], ["预期 PPM", c.ppm.expected_within.total, c.ppm.expected_overall.total]], { digits: 3 }));
  out.append(el("p", { class: "small" }, `n = ${c.n}${c.subgroups ? `，${c.subgroups.count} 个子组` : ""}；组内标准差：${c.within_method}。控制图的控制限按组内标准差算；${top.kind} 图超限 ${r.n_out_top} 点，${bot.kind} 图超限 ${r.n_out_bottom} 点。`));
  if (c.ci) out.append(capCiBlock(c.ci));
}

// ---------------------------------------------------------------- 合理子组检验
function renderRational(r, out) {
  const en = qEn(), a = r.anova, xb = r.xbar;
  out.append(el("h2", {}, en ? `Rational subgroup check: ${r.input.column}` : `合理子组检验：${r.input.column}`));
  out.append(figure(en ? "X̄ chart with limits from within-subgroup σ" : "X̄ 图（控制限按组内 σ 计算）",
    qControlChart({ values: xb.means, cl: xb.cl, ucl: xb.ucl, lcl: xb.lcl, flags: xb.out }, { ylab: "子组均值" })));
  out.append(table(["来源", "自由度", "平方和", "均方", "F", "p 值"], [
    ["子组间", a.df_between, a.ss_between, a.ms_between, a.F, a.p], ["子组内", a.df_within, a.ss_within, a.ms_within, "—", "—"]], { digits: 4 }));
  out.append(table(["指标", "数值", "说明"], [
    ["子组数 / 观测数", `${r.k} / ${r.N}`, `子组大小 ${r.sizes.join("、")}`],
    ["组内标准差 σw", r.sd_within, "合并标准差 / c4"], ["整体标准差", r.sd_overall, `整体 / 组内 = ${fmt(r.ratio_overall_within, 3)}`],
    ["组间方差分量", r.var_between, `组内相关系数 ICC = ${fmt(r.icc, 3)}`],
    ["X̄ 图超限比例", qPct(100 * xb.frac_out, 1), `稳定过程约 0.27%；二项检验 p = ${fmt(xb.p_binom, 4)}`],
    ["子组均值的标准差（MR 法）", r.sd_means_mr, `组内推算 σw/√n = ${fmt(r.sd_means_expected, 4)}，比值 ${fmt(r.ratio_means, 3)}`],
    ["子组内相邻值自相关", r.within_lag1 ?? "—", r.within_lag1_test
      ? `数据独立时期望约 ${fmt(r.within_lag1_test.expected_independent, 3)}（按子组均值中心化造成的偏负），校正后 ${fmt(r.within_lag1_test.corrected, 3)}，置换检验 p = ${fmt(r.within_lag1_test.p, 3)}`
      : "子组大小不足 3，未计算"]], { digits: 4 }));
  out.append(el("p", { class: "small" }, "判断：比值（子组均值的实际标准差 / 组内推算值）接近 1、X̄ 图超限很少，说明组内波动能代表短期随机波动；比值远大于 1 且大量点超限，通常说明子组内的数据过于相似（同一时刻、同一模具），按组内波动算出的控制限太窄。"));
}

// ---------------------------------------------------------------- 容差区间
function qTolPlot(r) {
  const W = 760, H = 150, L = 110, R = 16, T = 14, B = 26;
  const nm = r.normal, np_ = r.nonparametric;
  const vals = [r.min, r.max, nm.lower, nm.upper, np_.lower, np_.upper].filter(v => v !== null && v !== undefined && Number.isFinite(v));
  let lo = Math.min(...vals), hi = Math.max(...vals); const pad = (hi - lo) * 0.08 || 1; lo -= pad; hi += pad;
  const { svg, X } = qFrame(W, H, L, R, T, B, lo, hi, 0, 3);
  [["数据范围", [r.min, r.max], 1, color(0), true], ["正态容差区间", [nm.lower, nm.upper], 2, color(1), true],
   ["非参数区间", [np_.lower, np_.upper], 3, color(2), np_.attained]].forEach(([n, iv, row, col, ok]) => {
    const y = T + (H - T - B) * (row - 0.5) / 3;
    const t = svgEl("text", { x: L - 8, y: y + 4, "text-anchor": "end", class: "lbl" }); t.textContent = n; svg.append(t);
    if (!ok) return;
    const a = iv[0] ?? lo, b = iv[1] ?? hi;
    svg.append(svgEl("line", { x1: X(a), x2: X(b), y1: y, y2: y, stroke: col, "stroke-width": 2.2 }));
    iv.forEach(v => { if (v !== null && v !== undefined) svg.append(svgEl("line", { x1: X(v), x2: X(v), y1: y - 7, y2: y + 7, stroke: col, "stroke-width": 2 })); });
  });
  return svg;
}
function renderTolerance(r, out) {
  const en = qEn(), nm = r.normal, np_ = r.nonparametric;
  const sides = { two: "双侧", lower: "单侧下限", upper: "单侧上限" }[r.sides];
  out.append(el("h2", {}, `${en ? "Tolerance interval" : "容差区间"}：${r.input.column}（${sides}，p = ${fmt(r.p, 4)}，${en ? "confidence" : "置信水平"} ${fmt(r.conf, 4)}）`));
  out.append(figure(en ? "Tolerance intervals" : "容差区间", qTolPlot(r)));
  const meth = { exact: "精确（Odeh–Owen 数值积分）", howe: "Howe (1969)", guenther: "Guenther (1977)", noncentral_t: "非中心 t（单侧精确）" }[nm.method];
  out.append(table(["方法", "下限", "上限", "说明"], [
    [`正态（k = ${fmt(nm.k, 4)}）`, nm.lower ?? "—", nm.upper ?? "—", `${meth}；x̄ = ${fmt(r.mean)}，s = ${fmt(r.sd)}，n = ${r.n}`],
    ["非参数（顺序统计量）", np_.attained ? (np_.lower ?? "—") : "—", np_.attained ? (np_.upper ?? "—") : "—",
      np_.attained ? `实际置信水平 ${qPct(100 * np_.achieved_conf, 2)}` : `样本不足：至少需要 ${np_.n_needed} 个`]], { digits: 4 }));
  if (nm.k_all) out.append(el("p", { class: "small" }, `双侧 k：精确 ${fmt(nm.k_all.exact, 4)}，Howe ${fmt(nm.k_all.howe, 4)}，Guenther ${fmt(nm.k_all.guenther, 4)}。单侧 k 用非中心 t 分布的分位数（Owen 1963），本机数值计算（Lenth 1989 级数）。`));
  if (r.normality) out.append(el("p", { class: "small" }, `正态性（Anderson-Darling）A² = ${fmt(r.normality.A2, 3)}，p = ${fmt(r.normality.p, 4)}。`));
}

// ---------------------------------------------------------------- 嵌套型量具 R&R
function renderGageNested(r, out) {
  const en = qEn();
  out.innerHTML = "";
  out.append(el("h2", {}, en ? `Gauge R&R (nested): ${r.input.column}` : `量具 R&R（嵌套）：${r.input.column}`));
  const comps = r.components.filter(c => !/总变异/.test(c.source) || /R&R/.test(c.source));
  const hasTol = comps.some(c => Number.isFinite(c.pct_tolerance));
  const series = [{ name: "%贡献", color: color(0) }, { name: "%研究变异", color: color(1) }];
  if (hasTol) series.push({ name: "%公差", color: color(2) });
  out.append(msaLegend(series.map(s => [s.name, s.color])));
  out.append(figure("变异分量", msaBars(comps.map(c => ({ label: msaSrc(c), values: [c.pct_contribution, c.pct_study_var, ...(hasTol ? [c.pct_tolerance] : [])] })), series, { unit: "%" })));
  out.append(insightBlock(r.interpretation, "gauge", r));
  const t = qSection(out, "变异分量表");
  t.append(table(["来源", "方差分量", "%贡献", "标准差", `研究变异（${r.k}×SD）`, "%研究变异", "%公差"],
    r.components.map(c => [msaSrc(c), c.var, c.pct_contribution, c.sd, c.study_var, c.pct_study_var, c.pct_tolerance ?? "—"]), { digits: 4 }));
  t.append(el("p", { class: "small" }, `可区分类别数 ndc = ${r.ndc ?? "—"}；${r.n_operators} 名操作员 × 每人 ${r.parts_per_operator} 个零件 × ${r.replicates} 次重复。`));
  const a = qSection(out, "嵌套方差分析表");
  a.append(msaAnovaTable(r.anova));
  a.append(el("p", { class: "small" }, "F（操作员）= MS操作员 / MS零件(操作员)，F（零件(操作员)）= MS零件(操作员) / MS重复性；方差分量按期望均方求解，负值记 0（Montgomery《试验设计与分析》第 14 章）。"));
}

// ---------------------------------------------------------------- 属性一致性
function qAgreePlot(rows, title) {
  const W = 760, H = 220, L = 56, R = 12, T = 14, B = 40, n = rows.length;
  const { svg, X, Y } = qFrame(W, H, L, R, T, B, 0.5, n + 0.5, 0, 100, { ylab: "一致率 %", xticks: false });
  rows.forEach((rw, i) => {
    const x = X(i + 1);
    svg.append(svgEl("line", { x1: x, x2: x, y1: Y(rw.ci[0]), y2: Y(rw.ci[1]), stroke: color(1), "stroke-width": 2 }));
    [rw.ci[0], rw.ci[1]].forEach(v => svg.append(svgEl("line", { x1: x - 6, x2: x + 6, y1: Y(v), y2: Y(v), stroke: color(1), "stroke-width": 2 })));
    svg.append(svgEl("circle", { cx: x, cy: Y(rw.pct), r: 3.5, fill: color(0) }));
    const t = svgEl("text", { x, y: H - B + 16, "text-anchor": "middle" }); t.textContent = rw.label; svg.append(t);
  });
  if (title) { const t = svgEl("text", { x: L + 6, y: T + 12, class: "lbl" }); t.textContent = title; svg.append(t); }
  return svg;
}
function qKappaTable(map, label) {
  const rows = [];
  Object.entries(map).forEach(([who, k]) => {
    rows.push([who, "全部", k.overall.kappa, k.overall.se ?? "—", k.overall.z ?? "—", k.overall.p ?? "—"]);
    if (k.per_category.length > 2 || k.per_category.some(c => c.kappa !== k.overall.kappa))
      k.per_category.forEach(c => rows.push([who, c.category, c.kappa ?? "—", c.se ?? "—", c.z ?? "—", c.p ?? "—"]));
  });
  return table([label, "类别", "Fleiss κ", "标准误", "z", "p（κ > 0）"], rows, { digits: 4, left: 2 });
}
function renderAttribute(r, out) {
  const en = qEn(), conf = fmt(r.conf * 100, 1);
  out.innerHTML = "";
  out.append(el("h2", {}, en ? `Attribute agreement: ${r.input.column}` : `属性一致性分析：${r.input.column}`));
  out.append(el("p", { class: "small" }, `${r.appraisers.length} 名检验员 × ${r.samples.length} 个样品 × ${r.trials} 次试验；类别：${r.categories.join("、")}${r.ordinal ? "（有序）" : ""}。`));
  const g = el("div"); g.style.cssText = "display:grid;grid-template-columns:repeat(auto-fit,minmax(340px,1fr));gap:8px";
  if (r.trials > 1 && r.within) g.append(figure("检验员自身一致率", qAgreePlot(r.within)));
  if (r.vs_standard) g.append(figure("检验员与标准一致率", qAgreePlot(r.vs_standard)));
  out.append(g);
  out.append(insightBlock(r.interpretation, "gauge", r));
  const agreeRows = (rows) => rows.map(rw => [rw.label, rw.inspected, rw.matched, qPct(rw.pct, 2), `${qPct(rw.ci[0], 2)} – ${qPct(rw.ci[1], 2)}`]);
  const hdr = ["", "样品数", "一致数", "一致率", `${conf}% 置信区间（Clopper–Pearson）`];
  if (r.within && r.trials > 1) {
    const s = qSection(out, "检验员自身（各次试验之间）");
    s.append(table(hdr, agreeRows(r.within), { digits: 2 }));
    s.append(qKappaTable(r.kappa_within, "检验员"));
    if (r.kendall_within && Object.keys(r.kendall_within).length)
      s.append(table(["检验员", "Kendall W", "χ²", "自由度", "p"], Object.entries(r.kendall_within).map(([k, v]) => [k, v.W ?? "—", v.chi2 ?? "—", v.df, v.p ?? "—"]), { digits: 4 }));
  }
  if (r.vs_standard) {
    const s = qSection(out, "每名检验员 vs 标准");
    s.append(table(hdr, agreeRows(r.vs_standard), { digits: 2 }));
    s.append(qKappaTable(r.kappa_vs_standard, "检验员"));
    if (r.kendall_vs_standard && Object.keys(r.kendall_vs_standard).length)
      s.append(table(["检验员", "Kendall 相关系数", "z", "p"], Object.entries(r.kendall_vs_standard).map(([k, v]) => [k, v.coef ?? "—", v.z ?? "—", v.p ?? "—"]), { digits: 4 }));
    if (r.misclassification) s.append(table(["检验员", "各次评级不一致（混合）的样品数"], r.misclassification.map(m => [m.appraiser, m.mixed])));
  }
  if (r.between) {
    const s = qSection(out, "检验员之间");
    s.append(table(hdr, agreeRows([r.between]), { digits: 2 }));
    s.append(qKappaTable({ [en ? "All" : "全部"]: r.kappa_between }, ""));
    if (r.kendall_between && r.kendall_between.W !== undefined)
      s.append(table(["Kendall W", "χ²", "自由度", "p"], [[r.kendall_between.W ?? "—", r.kendall_between.chi2 ?? "—", r.kendall_between.df, r.kendall_between.p ?? "—"]], { digits: 4, left: 0 }));
  }
  if (r.all_vs_standard) {
    const s = qSection(out, "所有检验员 vs 标准");
    s.append(table(hdr, agreeRows([r.all_vs_standard]), { digits: 2 }));
    s.append(qKappaTable({ [en ? "All" : "全部"]: r.kappa_all_vs_standard }, ""));
    if (r.kendall_all_vs_standard && r.kendall_all_vs_standard.coef !== undefined)
      s.append(el("p", { class: "small" }, `与标准的 Kendall 相关系数（平均）= ${fmt(r.kendall_all_vs_standard.coef, 4)}。`));
  }
  out.append(el("p", { class: "small" }, "κ 的标准误按 Fleiss, Nee & Landis（1979）在“无一致”零假设下的公式，z 检验单侧；检验员 vs 标准时每次评级与标准配对计算。Kendall W 带结修正（有序数据）。"));
}

// ---------------------------------------------------------------- 线性与偏倚
function renderLinearity(r, out) {
  const en = qEn(), g = r.regression, b = r.band;
  out.innerHTML = "";
  out.append(el("h2", {}, en ? `Gauge linearity and bias: ${r.input.column}` : `量具线性与偏倚：${r.input.column}`));
  const W = 760, H = 280, L = 60, R = 14, T = 12, B = 32;
  const ys = [...r.points.bias, ...b.lo, ...b.hi, 0], xs = [...r.points.reference, ...b.x];
  let ylo = Math.min(...ys), yhi = Math.max(...ys); const py = (yhi - ylo) * 0.08 || 1; ylo -= py; yhi += py;
  let xlo = Math.min(...xs), xhi = Math.max(...xs); const px = (xhi - xlo) * 0.05 || 1; xlo -= px; xhi += px;
  const { svg, X, Y } = qFrame(W, H, L, R, T, B, xlo, xhi, ylo, yhi, { xlab: "参考值", ylab: "偏倚" });
  svg.append(svgEl("line", { x1: X(xlo), x2: X(xhi), y1: Y(0), y2: Y(0), stroke: "#9aa59d", "stroke-dasharray": "4 3" }));
  const area = b.x.map((x, i) => `${i ? "L" : "M"}${X(x).toFixed(1)},${Y(b.hi[i]).toFixed(1)}`).join("") +
    b.x.slice().reverse().map((x, i) => `L${X(x).toFixed(1)},${Y(b.lo[b.x.length - 1 - i]).toFixed(1)}`).join("") + "Z";
  svg.append(svgEl("path", { d: area, fill: color(1), "fill-opacity": 0.12, stroke: "none" }));
  svg.append(svgEl("path", { d: qPath(b.x, b.fit, X, Y), fill: "none", stroke: color(1), "stroke-width": 1.6 }));
  r.points.reference.forEach((x, i) => svg.append(svgEl("circle", { cx: X(x), cy: Y(r.points.bias[i]), r: 2.4, fill: color(0), "fill-opacity": 0.7 })));
  (r.per_reference || []).forEach(p => svg.append(svgEl("rect", { x: X(p.reference) - 4, y: Y(p.bias) - 4, width: 8, height: 8, fill: "var(--bad)" })));
  out.append(figure(en ? "Bias vs reference (regression and confidence band)" : `偏倚对参考值的回归（${fmt(r.conf * 100, 1)}% 置信带；方块为各参考值的平均偏倚）`, svg));
  out.append(insightBlock(r.interpretation, "gauge", r));
  out.append(table(["回归项", "系数", "标准误", "t", "p 值"], [
    ["常数", g.intercept, g.se_intercept, g.t_intercept ?? "—", g.p_intercept ?? "—"], ["斜率", g.slope, g.se_slope, g.t_slope ?? "—", g.p_slope ?? "—"]], { digits: 5 }));
  out.append(el("p", { class: "small" }, `S = ${fmt(g.s, 5)}，R² = ${fmt(g.r2, 4)}，残差自由度 ${g.df}。线性 = |斜率| × 过程变异 = ${fmt(r.linearity, 5)}，%线性 = ${qPct(r.pct_linearity, 2)}。`));
  const s = qSection(out, "偏倚（各参考值与平均）");
  s.append(table(["参考值", "n", "平均偏倚", "标准差", "t", "p 值", "%偏倚"],
    [...(r.per_reference || []).map(p => [p.reference, p.n, p.bias, p.sd ?? "—", p.t ?? "—", p.p ?? "—", p.pct_bias ?? "—"]),
     ["平均", r.n, r.bias_avg.bias, r.bias_avg.sd, r.bias_avg.t ?? "—", r.bias_avg.p ?? "—", r.bias_avg.pct_bias ?? "—"]], { digits: 5 }));
  s.append(el("p", { class: "small" }, "方法：AIAG MSA 第 4 版第 III 章 B 节。偏倚 = 测量值 − 参考值；斜率的 t 检验判断线性是否显著，各参考值的偏倚用单样本 t 检验。"));
}

// ---------------------------------------------------------------- 类型 1 量具研究
function renderType1(r, out) {
  const en = qEn(), lim = r.limits, n = r.values.length;
  out.innerHTML = "";
  out.append(el("h2", {}, en ? `Type 1 gauge study: ${r.input.column}` : `类型 1 量具研究：${r.input.column}`));
  const W = 760, H = 240, L = 66, R = 110, T = 12, B = 28;
  const vals = [...r.values, lim.lo, lim.hi, lim.mean_lo, lim.mean_hi];
  let lo = Math.min(...vals), hi = Math.max(...vals); const pad = (hi - lo) * 0.06 || 1; lo -= pad; hi += pad;
  const { svg, X, Y } = qFrame(W, H, L, R, T, B, 0.5, n + 0.5, lo, hi, { xlab: "测量序号" });
  const hline = (v, col, dash, lab) => { svg.append(svgEl("line", { x1: X(0.5), x2: X(n + 0.5), y1: Y(v), y2: Y(v), stroke: col, "stroke-dasharray": dash, "stroke-width": 1.2 }));
    const t = svgEl("text", { x: W - R + 4, y: Y(v) + 4, class: "lbl", fill: col }); t.textContent = lab; svg.append(t); };
  hline(lim.ref, "var(--green)", "", `Ref = ${String(+lim.ref.toPrecision(6))}`);
  hline(lim.hi, "var(--bad)", "6 3", `Ref + ${fmt(r.k_pct / 2, 1)}%T`);
  hline(lim.lo, "var(--bad)", "6 3", `Ref − ${fmt(r.k_pct / 2, 1)}%T`);
  hline(lim.mean_hi, color(2), "3 3", `x̄ + ${fmt(r.width / 2, 1)}s`);
  hline(lim.mean_lo, color(2), "3 3", `x̄ − ${fmt(r.width / 2, 1)}s`);
  svg.append(svgEl("path", { d: qPath(r.values.map((_, i) => i + 1), r.values, X, Y), fill: "none", stroke: color(0), "stroke-width": 1.1 }));
  r.values.forEach((v, i) => svg.append(svgEl("circle", { cx: X(i + 1), cy: Y(v), r: 2.2, fill: color(0) })));
  out.append(figure(en ? "Run chart of the measurements" : "测量值运行图", svg));
  out.append(insightBlock(r.interpretation, "gauge", r));
  const rows = [["Cg", r.Cg, "(K/100·T)/(L·s)"], ["Cgk", r.Cgk, "(K/200·T − |偏倚|)/(L/2·s)"],
    ["%变异（重复性）", r.pct_var_repeat ?? "—", "K / Cg"], ["%变异（重复性和偏倚）", r.pct_var_repeat_bias ?? "—", "K / Cgk"],
    ["均值", r.mean, `n = ${r.n}`], ["标准差 s", r.sd, `研究变异 L·s = ${fmt(r.study_var, 5)}`],
    ["偏倚", r.bias, `t = ${fmt(r.t, 3)}，p = ${fmt(r.p, 4)}`], ["公差 T", r.tolerance, `K = ${fmt(r.k_pct, 1)}%，L = ${fmt(r.width, 1)}`]];
  if (r.pct_resolution !== undefined) rows.push(["分辨率 / 公差", qPct(r.pct_resolution, 2), "建议 ≤ 5%"]);
  out.append(table(["指标", "数值", "说明"], rows, { digits: 4 }));
  out.append(el("p", { class: "small" }, "方法：Bosch Booklet 10《测量和检验过程的能力》；Cg、Cgk ≥ 1.33 为合格。偏倚用单样本 t 检验（H₀：均值 = 参考值）。"));
}

if (typeof module !== "undefined") module.exports = { qControlChart, capCiBlock, qTicks };
