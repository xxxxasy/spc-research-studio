"use strict";
// ---------------------------------------------------------------- “多元与测量系统”页：Hotelling T²、PCA（T² + SPE）、量具 R&R、方差分析
// 计算全部由本机 Python 完成（/api/stats/t2、/api/stats/gage、/api/stats/glm；嵌套 R&R、属性一致性、线性与偏倚、
// 类型 1 研究见 /api/stats/gage_nested 等，结果画图在 quality.js），这里只负责表单和画图。
// 数值标签用 opt.js 里的 optTk（三位有效数字）。

const MSA_HELP = {
  hotelling: "Hotelling T² 图把几个相关变量合成一个统计量，同时监控它们的均值。报警后看“贡献”找出是哪个变量带头偏离。",
  pca: "PCA 监控先用主成分把相关变量压缩成少数几个方向：T² 看主成分方向上的异常，SPE（平方预测误差）看变量之间相关关系是否被破坏。变量很多或高度相关时比 T² 稳定。",
  gauge: "量具 R&R（交叉研究）：几名操作员各把同一批零件测几次，用方差分析把测量变异拆成重复性（同一人重复测）和再现性（不同人之间），再和零件间变异、公差比较，判断量具能不能用。",
  glm: "方差分析（一般线性模型）：看 1–3 个因子及其交互作用是否显著影响响应，并用 Tukey 方法两两比较各水平的均值。适合试验设计（DOE）和分组比较。",
  gage_nested: "嵌套型量具 R&R：破坏性试验中每个零件只能测一次，每名操作员测自己的一批零件（同批零件视为同质），零件嵌套在操作员之下。用两级嵌套方差分析拆出重复性和再现性。",
  attribute: "属性一致性分析：几名检验员把同一批样品各判几次（合格 / 不合格或等级）。看检验员自身、与标准、彼此之间是否一致，用 Fleiss κ 扣除碰巧一致；有序等级另给 Kendall 系数。",
  linearity: "量具线性与偏倚：用量具测量量程内几个已知参考值的零件，看偏倚（测量值 − 参考值）是否随参考值变化（线性）以及平均偏倚是否为 0。",
  type1: "类型 1 量具研究：同一标准件重复测 25–50 次，用 Cg（重复性）和 Cgk（重复性 + 偏倚）判断量具相对公差是否够用（Bosch Booklet 10）。",
};

// 刻度：取 1、2、2.5、5 × 10ⁿ 的整齐步长，小数位随步长定，轴端对齐到刻度
function msaTicks(lo, hi, k = 5) {
  if (!(hi > lo)) { hi = lo + 1; lo -= 1; }
  const raw = (hi - lo) / k, p = 10 ** Math.floor(Math.log10(raw)), m = raw / p;
  const mult = m <= 1 ? 1 : m <= 2 ? 2 : m <= 2.5 ? 2.5 : m <= 5 ? 5 : 10, step = mult * p;
  const a = Math.floor(lo / step + 1e-9) * step, b = Math.ceil(hi / step - 1e-9) * step;
  const dec = Math.max(0, -Math.floor(Math.log10(step) + 1e-9) + (mult === 2.5 ? 1 : 0));
  const ticks = []; for (let v = a; v <= b + step * 1e-6; v += step) ticks.push(+v.toFixed(12));
  const f = v => { const t = v.toFixed(Math.min(dec, 10)); return /^-0(\.0*)?$/.test(t) ? t.slice(1) : t; };
  return { ticks, lo: a, hi: b, f };
}
function msaAxes(svg, X, Y, yt, { W, H, L, R, T, B, xlab, ylab, xt }) {
  svg.append(svgEl("rect", { x: L, y: T, width: W - L - R, height: H - T - B, fill: "#fff", stroke: "#dfe5e0" }));
  yt.ticks.forEach(v => {
    svg.append(svgEl("line", { x1: L, x2: W - R, y1: Y(v), y2: Y(v), stroke: "#eef2ef" }));
    const t = svgEl("text", { x: L - 5, y: Y(v) + 4, "text-anchor": "end" }); t.textContent = yt.f(v); svg.append(t);
  });
  if (xt) xt.ticks.forEach(v => { const t = svgEl("text", { x: X(v), y: H - B + 14, "text-anchor": "middle" }); t.textContent = xt.f(v); svg.append(t); });
  if (xlab) { const t = svgEl("text", { x: (L + W - R) / 2, y: H - 4, "text-anchor": "middle", class: "lbl" }); t.textContent = xlab; svg.append(t); }
  if (ylab) { const t = svgEl("text", { x: 12, y: (T + H - B) / 2, "text-anchor": "middle", class: "lbl", transform: `rotate(-90 12 ${(T + H - B) / 2})` }); t.textContent = ylab; svg.append(t); }
}

// 通用：序列图 + 控制限 + 参考/监控分界 + 报警点
function msaSeries(vals, ucl, { split, flags = [], height = 230, ylab, uclRef } = {}) {
  const W = 760, H = height, L = 66, R = 92, T = 14, B = 30, n = vals.length;
  const fin = vals.filter(Number.isFinite);
  const yt = msaTicks(0, Math.max(Number.isFinite(ucl) ? ucl : 0, ...fin) * 1.04, 4), lo = yt.lo, hi = yt.hi;
  const xt = msaTicks(1, n, 5); xt.ticks = xt.ticks.filter(v => v >= 1 && v <= n); if (xt.ticks[0] !== 1) xt.ticks.unshift(1);
  const X = i => L + (W - L - R) * (n === 1 ? 0.5 : i / (n - 1)), Y = v => T + (H - T - B) * (1 - (v - lo) / (hi - lo));
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img" });
  msaAxes(svg, v => X(v - 1), Y, yt, { W, H, L, R, T, B, ylab, xt });
  if (Number.isFinite(ucl) && typeof Plates !== "undefined") Plates.zoneRect(svg, L, T, W - L - R, Y(ucl) - T, "zoneout");
  if (split && split < n) {
    const xb = X(split - 0.5);
    svg.append(svgEl("rect", { x: xb, y: T, width: W - R - xb, height: H - T - B, fill: "var(--orange)", "fill-opacity": 0.05 }));
    svg.append(svgEl("line", { x1: xb, x2: xb, y1: T, y2: H - B, stroke: "var(--orange)", "stroke-dasharray": "4 3" }));
    const t = svgEl("text", { x: xb + 4, y: T + 12, class: "lbl", fill: "var(--orange)" }); t.textContent = "监控数据"; svg.append(t);
  }
  let d = "", open = false;
  vals.forEach((v, i) => { if (!Number.isFinite(v)) { open = false; return; } d += `${open ? "L" : "M"}${X(i).toFixed(1)},${Y(v).toFixed(1)}`; open = true; });
  svg.append(svgEl("path", { d, fill: "none", stroke: color(0), "stroke-width": 1.1, "stroke-linejoin": "round" }));
  // 参考段（估计参数的行）用第一阶段限 uclRef，监控段用 ucl
  const refEnd = Number.isFinite(uclRef) && split && split < n ? X(split - 0.5) : null;
  if (refEnd !== null) {
    svg.append(svgEl("line", { x1: L, x2: refEnd, y1: Y(uclRef), y2: Y(uclRef), stroke: "var(--bad)", "stroke-dasharray": "2 3", "stroke-width": 1.3 }));
    const t = svgEl("text", { x: L + 4, y: T + 12, class: "lbl", fill: "var(--bad)" }); t.textContent = `UCL（参考段）= ${optTk(uclRef)}`; svg.append(t);
  }
  if (Number.isFinite(ucl)) {
    svg.append(svgEl("line", { x1: refEnd !== null ? refEnd : L, x2: W - R, y1: Y(ucl), y2: Y(ucl), stroke: "var(--bad)", "stroke-dasharray": "6 3", "stroke-width": 1.3 }));
    const t = svgEl("text", { x: W - R + 5, y: Y(ucl) + 4, class: "lbl", fill: "var(--bad)" }); t.textContent = `UCL=${optTk(ucl)}`; svg.append(t);
  }
  flags.forEach(i => { if (i >= 0 && i < n) svg.append(svgEl("circle", { cx: X(i), cy: Y(vals[i]), r: 3, fill: "var(--bad)", stroke: "#fff", "stroke-width": 0.8 })); });
  return svg;
}

// 通用：横向条形图（每行可有多段并列的条）
function msaBars(rows, series, { max, unit = "", height } = {}) {
  // rows: [{label, values:[...]}]；series: [{name, color}]
  const W = 760, L = 190, R = 60, T = 10, rowH = 12 * series.length + 12, H = height || T + rows.length * rowH + 24;
  const xt = msaTicks(0, max || Math.max(1e-12, ...rows.flatMap(r => r.values.filter(Number.isFinite))) * 1.02, 4), top = xt.hi;
  const X = v => L + (W - L - R) * Math.max(0, v) / top;
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img" });
  svg.append(svgEl("rect", { x: L, y: T, width: W - L - R, height: H - T - 24, fill: "#fff", stroke: "#dfe5e0" }));
  xt.ticks.forEach(v => {
    svg.append(svgEl("line", { x1: X(v), x2: X(v), y1: T, y2: H - 24, stroke: "#eef2ef" }));
    const t = svgEl("text", { x: X(v), y: H - 10, "text-anchor": "middle" }); t.textContent = xt.f(v) + unit; svg.append(t);
  });
  rows.forEach((r, i) => {
    const y0 = T + i * rowH + 6;
    const t = svgEl("text", { x: L - 6, y: y0 + rowH / 2, "text-anchor": "end" }); t.textContent = r.label; svg.append(t);
    r.values.forEach((v, j) => {
      if (!Number.isFinite(v)) return;
      const y = y0 + j * 12;
      svg.append(svgEl("rect", { x: L, y, width: Math.max(0.5, X(v) - L), height: 10, fill: series[j].color }));
      const vt = svgEl("text", { x: X(v) + 4, y: y + 9 }); vt.textContent = optTk(v) + unit; svg.append(vt);
    });
  });
  return svg;
}

// 通用：分组折线（交互作用图、主效应图、逐零件图）
function msaLines(xLabels, traces, { height = 240, ylab, xlab, dots, extra = [] } = {}) {
  // traces: [{name, color, values:[...]}]；dots: [{x, y}] 散点（如单个测量值）；extra: [{y, color, dash, text}] 水平线
  const W = 760, H = height, L = 66, R = extra.some(e => e.text) ? 104 : 20, T = 14, B = xlab ? 40 : 30, k = xLabels.length;
  const all = [...traces.flatMap(t => t.values), ...(dots || []).map(d => d.y), ...extra.map(e => e.y)].filter(Number.isFinite);
  const lo0 = Math.min(...all), hi0 = Math.max(...all), pad = (hi0 - lo0 || 1) * 0.04;
  const yt = msaTicks(lo0 - pad, hi0 + pad, 4), lo = yt.lo, hi = yt.hi;
  const X = i => L + (W - L - R) * (k === 1 ? 0.5 : (i + 0.5) / k), Y = v => T + (H - T - B) * (1 - (v - lo) / (hi - lo));
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img" });
  msaAxes(svg, X, Y, yt, { W, H, L, R, T, B, ylab, xlab });
  const step = Math.ceil(k / 24);
  xLabels.forEach((s, i) => { if (i % step) return; const t = svgEl("text", { x: X(i), y: H - B + 14, "text-anchor": "middle" }); t.textContent = s; svg.append(t); });
  extra.forEach(e => {
    svg.append(svgEl("line", { x1: L, x2: W - R, y1: Y(e.y), y2: Y(e.y), stroke: e.color, "stroke-dasharray": e.dash || "", "stroke-width": 1.1 }));
    if (e.text) { const t = svgEl("text", { x: W - R + 5, y: Y(e.y) + (e.below ? 9 : 3), class: "lbl", fill: e.color }); t.textContent = e.text; svg.append(t); }
  });
  (dots || []).forEach(d => svg.append(svgEl("circle", { cx: X(d.x) + (d.dx || 0), cy: Y(d.y), r: 2.2, fill: d.color || "#9aa9a0", "fill-opacity": 0.7 })));
  traces.forEach(tr => {
    let d = "", open = false;
    tr.values.forEach((v, i) => { if (!Number.isFinite(v)) { open = false; return; } d += `${open ? "L" : "M"}${X(i).toFixed(1)},${Y(v).toFixed(1)}`; open = true; });
    if (!tr.noLine) svg.append(svgEl("path", { d, fill: "none", stroke: tr.color, "stroke-width": 1.6 }));
    tr.values.forEach((v, i) => { if (Number.isFinite(v)) svg.append(svgEl("circle", { cx: X(i), cy: Y(v), r: 3, fill: tr.color })); });
  });
  return svg;
}

function msaLegend(items) {
  const lg = el("div", { class: "legend" });
  items.forEach(([t, c]) => { const s = el("span", {}, t); s.style.setProperty("--c", c); lg.append(s); });
  return lg;
}

// 主效应图：每个因子一个小面板，共用纵轴，虚线是总均值
function msaMainEffects(effects, grand, ylab) {
  const W = 760, H = 230, L = 66, R = 14, T = 22, B = 40, gap = 18, m = effects.length;
  const all = effects.flatMap(e => e.levels.map(l => l.mean)).concat([grand]).filter(Number.isFinite);
  const lo0 = Math.min(...all), hi0 = Math.max(...all), pad = (hi0 - lo0 || 1) * 0.06;
  const yt = msaTicks(lo0 - pad, hi0 + pad, 4), Y = v => T + (H - T - B) * (1 - (v - yt.lo) / (yt.hi - yt.lo));
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img" });
  const pw = (W - L - R - gap * (m - 1)) / m;
  effects.forEach((e, fi) => {
    const x0 = L + fi * (pw + gap), k = e.levels.length, X = i => x0 + pw * (i + 0.5) / k;
    svg.append(svgEl("rect", { x: x0, y: T, width: pw, height: H - T - B, fill: "#fff", stroke: "#dfe5e0" }));
    yt.ticks.forEach(v => {
      svg.append(svgEl("line", { x1: x0, x2: x0 + pw, y1: Y(v), y2: Y(v), stroke: "#eef2ef" }));
      if (fi === 0) { const t = svgEl("text", { x: L - 5, y: Y(v) + 4, "text-anchor": "end" }); t.textContent = yt.f(v); svg.append(t); }
    });
    svg.append(svgEl("line", { x1: x0, x2: x0 + pw, y1: Y(grand), y2: Y(grand), stroke: "#9aa9a0", "stroke-dasharray": "3 3" }));
    const ttl = svgEl("text", { x: x0 + pw / 2, y: T - 7, "text-anchor": "middle", class: "lbl" }); ttl.textContent = e.factor; svg.append(ttl);
    svg.append(svgEl("path", { d: e.levels.map((l, i) => `${i ? "L" : "M"}${X(i).toFixed(1)},${Y(l.mean).toFixed(1)}`).join(""), fill: "none", stroke: color(fi), "stroke-width": 1.6 }));
    const step = Math.ceil(k / 8);
    e.levels.forEach((l, i) => {
      svg.append(svgEl("circle", { cx: X(i), cy: Y(l.mean), r: 3.2, fill: color(fi) }));
      if (i % step === 0) { const t = svgEl("text", { x: X(i), y: H - B + 14, "text-anchor": "middle" }); t.textContent = String(l.level); svg.append(t); }
    });
  });
  if (ylab) { const t = svgEl("text", { x: 12, y: (T + H - B) / 2, "text-anchor": "middle", class: "lbl", transform: `rotate(-90 12 ${(T + H - B) / 2})` }); t.textContent = ylab; svg.append(t); }
  return svg;
}

// 残差—拟合值散点
function msaResidPlot(fitted, sres) {
  const W = 760, H = 230, L = 66, R = 20, T = 14, B = 40;
  const xs = fitted.filter(Number.isFinite), lo0 = Math.min(...xs), hi0 = Math.max(...xs), pad = (hi0 - lo0 || 1) * 0.05;
  const xt = msaTicks(lo0 - pad, hi0 + pad, 5), xlo = xt.lo, xhi = xt.hi;
  const top = Math.max(3.5, Math.ceil(Math.max(...sres.map(Math.abs).filter(Number.isFinite)) + 0.5));
  const yt = { ticks: [-3, -2, -1, 0, 1, 2, 3].filter(v => Math.abs(v) <= top), f: v => String(v) };
  const X = v => L + (W - L - R) * (v - xlo) / (xhi - xlo), Y = v => T + (H - T - B) * (0.5 - v / (2 * top));
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img" });
  msaAxes(svg, X, Y, yt, { W, H, L, R, T, B, xlab: "拟合值", ylab: "标准化残差", xt });
  svg.append(svgEl("line", { x1: L, x2: W - R, y1: Y(0), y2: Y(0), stroke: "#9aa9a0" }));
  [3, -3].forEach(v => svg.append(svgEl("line", { x1: L, x2: W - R, y1: Y(v), y2: Y(v), stroke: "var(--bad)", "stroke-dasharray": "5 3" })));
  fitted.forEach((f, i) => { const r = sres[i]; if (!Number.isFinite(f) || !Number.isFinite(r)) return;
    svg.append(svgEl("circle", { cx: X(f), cy: Y(r), r: 2.6, fill: Math.abs(r) > 3 ? "var(--bad)" : color(0), "fill-opacity": 0.8 })); });
  return svg;
}

// 碎石图：各主成分解释的方差比例 + 累计
function msaScree(explained, cumulative, k) {
  const W = 760, H = 220, L = 66, R = 20, T = 14, B = 40, n = explained.length;
  const X = i => L + (W - L - R) * (i + 0.5) / n, Y = v => T + (H - T - B) * (1 - v);
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img" });
  msaAxes(svg, X, Y, { ticks: [0, 0.25, 0.5, 0.75, 1], f: v => v.toFixed(2) }, { W, H, L, R, T, B, xlab: "主成分", ylab: "方差比例" });
  const bw = Math.min(40, (W - L - R) / n * 0.6);
  explained.forEach((v, i) => {
    svg.append(svgEl("rect", { x: X(i) - bw / 2, y: Y(v), width: bw, height: Y(0) - Y(v), fill: i < k ? color(0) : "#c9d3cc" }));
    const t = svgEl("text", { x: X(i), y: H - B + 14, "text-anchor": "middle" }); t.textContent = "PC" + (i + 1); svg.append(t);
  });
  svg.append(svgEl("path", { d: cumulative.map((v, i) => `${i ? "L" : "M"}${X(i).toFixed(1)},${Y(v).toFixed(1)}`).join(""), fill: "none", stroke: "var(--orange)", "stroke-width": 1.6 }));
  cumulative.forEach((v, i) => svg.append(svgEl("circle", { cx: X(i), cy: Y(v), r: 3, fill: "var(--orange)" })));
  return svg;
}

const msaPct = v => Number.isFinite(v) ? `${fmt(v * 100, 1)}%` : "—";
const msaSrc = (row) => (isEn() && row.source_en) ? row.source_en : row.source;
const msaAnovaTable = (rows) => table(["来源", "自由度", "平方和", "均方", "F", "p 值"],
  rows.map(a => [msaSrc(a), a.df, a.ss, a.ms ?? "—", a.f ?? "—", a.p ?? "—"]), { digits: 4 });

// ---------------------------------------------------------------- 多元：T² / PCA
function renderMultivariate(r, out) {
  const en = isEn();
  out.innerHTML = "";
  const split = r.ref_rows || null;
  if (r.method === "hotelling") {
    const ucl = split ? r.ucl_phase2 : r.ucl_phase1;
    out.append(el("h2", {}, en ? `Hotelling T² chart: ${r.names.join(", ")}` : `Hotelling T² 图：${r.names.join("、")}`));
    out.append(msaLegend([["T² 统计量", color(0)], ["控制上限 UCL", "var(--bad)"], ["报警点", "var(--bad)"]]));
    out.append(figure("Hotelling T² 控制图", msaSeries(r.t2, ucl, { split, flags: r.flags, ylab: "T²" })));
    out.append(insightBlock(r.interpretation, "multivariate", r));
    const rows = [["变量数 p", r.p], ["观测数", r.n], ["用于估计参数的行数 m", r.m], ["显著性水平 α", r.alpha],
                  ["第一阶段 UCL（Beta 分布）", r.ucl_phase1], ["第二阶段 UCL（F 分布）", r.ucl_phase2], ["报警点数", r.n_flagged]];
    if (split) rows.push(["参考数据中的报警", r.n_flagged_ref], ["监控数据中的报警", r.n_flagged_new], ["监控数据中第一次报警（行）", r.first_new_label ?? "—"]);
    if (r.removed && r.removed.length) rows.push(["迭代剔除的点数", r.removed.length]);
    out.append(el("h3", {}, "统计量与控制限"), table(["项目", "数值"], rows, { digits: 4 }));
    if (r.mean_share && r.flagged.length) {
      out.append(figure("各变量在报警点中的平均贡献份额", msaBars(r.names.map((nm, i) => ({ label: nm, values: [r.mean_share[i] * 100] })),
        [{ name: "份额", color: color(1) }], { unit: "%", max: 100 })));
    }
    if (r.flagged.length) {
      out.append(el("h3", {}, en ? `Alarms and the variables behind them (first ${Math.min(50, r.flagged.length)})` : `报警点及带头变量（前 ${Math.min(50, r.flagged.length)} 个）`));
      out.append(el("p", { class: "small" }, "贡献按 MYT 分解思路的条件贡献计算，份额是该变量占这一点 T² 的比例；z 是该变量单独看偏离均值几个标准差。"));
      out.append(table(["行", "T²", "第一贡献变量", "份额", "z", "第二贡献变量", "份额"], r.flagged.slice(0, 50).map(f => {
        const a = f.top[0] || {}, b = f.top[1] || {};
        return [f.label, f.t2, a.var ?? "—", msaPct(a.share), a.z ?? "—", b.var ?? "—", msaPct(b.share)];
      }), { digits: 3 }));
    }
    if (r.corr) out.append(el("h3", {}, "变量相关系数（参考数据）"), table(["", ...r.names], r.names.map((nm, i) => [nm, ...r.corr[i]]), { digits: 3 }));
  } else {
    out.append(el("h2", {}, en ? `PCA monitoring: ${r.names.join(", ")} (${r.k} components)` : `PCA 监控：${r.names.join("、")}（保留 ${r.k} 个主成分）`));
    out.append(msaLegend([["统计量", color(0)], ["控制上限 UCL", "var(--bad)"], ["报警点", "var(--bad)"]]));
    out.append(figure("主成分 T² 图", msaSeries(r.t2, r.ucl_t2, { split, flags: r.flags_t2, ylab: "T²", height: 210, uclRef: r.ucl_t2_ref })));
    out.append(figure("SPE（平方预测误差）图", msaSeries(r.spe, r.ucl_spe, { split, flags: r.flags_spe, ylab: "SPE", height: 210 })));
    out.append(insightBlock(r.interpretation, "multivariate", r));
    out.append(figure("碎石图（深色柱为保留的主成分，折线为累计比例）", msaScree(r.explained, r.cumulative, r.k)));
    out.append(el("h3", {}, "主成分"), table(["主成分", "特征值", "解释比例", "累计比例"],
      r.eigen.map((v, i) => ["PC" + (i + 1), v, msaPct(r.explained[i]), msaPct(r.cumulative[i])]), { digits: 4 }));
    out.append(el("h3", {}, "载荷（保留的主成分）"), table(["变量", ...Array.from({ length: r.k }, (_, i) => "PC" + (i + 1))],
      r.names.map((nm, i) => [nm, ...r.loadings[i].slice(0, r.k)]), { digits: 3 }));
    out.append(el("h3", {}, "控制限与报警"), table(["项目", "数值"], [
      ...(r.ucl_t2_ref != null ? [["T² 控制上限（参考段，第一阶段 Beta 限）", r.ucl_t2_ref], ["T² 控制上限（监控段，第二阶段 F 限）", r.ucl_t2]] : [["T² 控制上限", r.ucl_t2]]),
      ["SPE 控制上限", r.ucl_spe]], { digits: 4 }));
    (r.notes || []).forEach(t => out.append(el("p", { class: "small" }, t)));
    // 超限次数：参考段、监控段各一行，T²、SPE、任一图（联合）同一范围
    const cs = r.counts || {}, segRows = [];
    if (cs.ref) segRows.push([cs.monitor ? "参考段（估计参数）" : "全部数据", cs.ref.rows, cs.ref.t2, cs.ref.spe, cs.ref.joint, fmt(r.expected_ref_joint, 2)]);
    if (cs.monitor) segRows.push(["监控段", cs.monitor.rows, cs.monitor.t2, cs.monitor.spe, cs.monitor.joint, fmt(r.joint_alpha * cs.monitor.rows, 2)]);
    if (segRows.length) {
      out.append(table(["范围", "行数", "T² 超限", "SPE 超限", "任一图超限", "任一图预计（1 − (1 − α)²，独立近似）"], segRows));
      out.append(el("p", { class: "small" }, "参考段的行也用于估计均值、方差和主成分，样本内的超限数只作粗略对照。"));
    }
    if (r.k_capped) out.append(el("p", { class: "small" }, `为保留 SPE 残差，主成分最多取 p−1 = ${r.p - 1} 个；实际累计 ${(100 * r.achieved_var).toFixed(2)}%` +
      (r.target_met === false && r.var_target != null ? `，未达到目标 ${+(100 * r.var_target).toFixed(2)}%。` : "。")));
    if (r.flagged.length) {
      out.append(el("h3", {}, en ? `Alarms (first ${Math.min(50, r.flagged.length)})` : `报警点（前 ${Math.min(50, r.flagged.length)} 个）`));
      out.append(table(["行", "T²", "SPE", "超限", "SPE 贡献最大的变量", "份额", "T² 贡献最大的变量", "份额"], r.flagged.slice(0, 50).map(f => {
        const s = (f.top_spe || [])[0] || {}, t = (f.top_t2 || [])[0] || {};
        return [f.label, f.t2, f.spe, [f.in_t2 ? "T²" : "", f.in_spe ? "SPE" : ""].filter(Boolean).join(" + "), s.var ?? "—", msaPct(s.share), t.var ?? "—", msaPct(t.share)];
      }), { digits: 3 }));
    }
  }
}

// ---------------------------------------------------------------- 量具 R&R
function renderGauge(r, out) {
  const en = isEn();
  out.innerHTML = "";
  out.append(el("h2", {}, en ? `Gauge R&R (crossed): ${r.input.column}` : `量具 R&R（交叉）：${r.input.column}`));
  const comps = r.components.filter(c => !/总变异/.test(c.source) || /R&R/.test(c.source));
  const hasTol = comps.some(c => Number.isFinite(c.pct_tolerance));
  const series = [{ name: "%贡献", color: color(0) }, { name: "%研究变异", color: color(1) }];
  if (hasTol) series.push({ name: "%公差", color: color(2) });
  out.append(msaLegend(series.map(s => [s.name, s.color])));
  out.append(figure("变异分量", msaBars(comps.map(c => ({ label: msaSrc(c), values: [c.pct_contribution, c.pct_study_var, ...(hasTol ? [c.pct_tolerance] : [])] })), series, { unit: "%" })));
  out.append(insightBlock(r.interpretation, "gauge", r));
  out.append(el("h3", {}, "变异分量表"), table(["来源", "方差分量", "%贡献", "标准差", `研究变异（${r.k}×SD）`, "%研究变异", "%公差"],
    r.components.map(c => [msaSrc(c), c.var, c.pct_contribution, c.sd, c.study_var, c.pct_study_var, c.pct_tolerance ?? "—"]), { digits: 4 }));
  out.append(el("p", { class: "small" }, en ? `Number of distinct categories (ndc) = ${r.ndc}.` : `可区分类别数 ndc = ${r.ndc}。`));
  out.append(el("h3", {}, r.interaction_kept ? "方差分析表（含交互作用）" : "方差分析表（交互作用不显著，已并入重复性）"), msaAnovaTable(r.anova));
  if (!r.interaction_kept && r.anova_full) {
    const det = el("details", {}); det.append(el("summary", {}, "含交互作用的完整方差分析表"), msaAnovaTable(r.anova_full)); out.append(det);
  }
  // 按操作员分块的 R 图和均值图
  const P = r.parts.map(String), O = r.operators.map(String), xr = r.xbar_r;
  const labs = [], rv = [], mv = [];
  O.forEach((o, j) => P.forEach((p, i) => { labs.push(`${o}${p}`); rv.push(r.ranges[i][j]); mv.push(r.cell_means[i][j]); }));
  const blockLabels = O.flatMap(o => P.map((p, i) => i === 0 ? o : ""));
  out.append(el("h3", {}, "按操作员分块的控制图"));
  out.append(el("p", { class: "small" }, "极差图看每人重复测量是否稳定，点应在控制限内；均值图的控制限只反映测量误差，希望多数点落在限外，说明量具分得清零件。横轴按操作员分块。"));
  out.append(figure("极差（R）图", msaLines(blockLabels, [{ name: "R", color: color(0), values: rv }], { height: 200, ylab: "极差",
    extra: [{ y: xr.ucl_r, color: "var(--bad)", dash: "6 3", text: `UCL = ${+xr.ucl_r.toPrecision(4)}` }, { y: xr.rbar, color: "var(--green)", text: `R̄ = ${+xr.rbar.toPrecision(4)}` }] })));
  out.append(figure("均值（X̄）图", msaLines(blockLabels, [{ name: "X̄", color: color(0), values: mv }], { height: 200, ylab: "均值",
    extra: [{ y: xr.ucl_x, color: "var(--bad)", dash: "6 3", text: `UCL = ${+xr.ucl_x.toPrecision(6)}` }, { y: xr.lcl_x, color: "var(--bad)", dash: "6 3", text: `LCL = ${+xr.lcl_x.toPrecision(6)}`, below: true },
            { y: xr.xbarbar, color: "var(--green)" }] })));
  // 逐零件的测量值 + 操作员×零件交互作用图
  const dots = [];
  r.values.forEach((row, i) => row.forEach((reps, j) => reps.forEach(v => dots.push({ x: i, y: v, dx: (j - (O.length - 1) / 2) * 5, color: color(j) }))));
  out.append(msaLegend(O.map((o, j) => [en ? `Operator ${o}` : `操作员 ${o}`, color(j)])));
  out.append(figure("各零件的测量值（黑线为零件均值）", msaLines(P, [{ name: "均值", color: "#4a564f", values: r.part_means }], { height: 230, dots, xlab: "零件", ylab: "测量值" })));
  out.append(figure("操作员 × 零件交互作用图", msaLines(P, O.map((o, j) => ({ name: o, color: color(j), values: r.cell_means.map(row => row[j]) })), { height: 230, xlab: "零件", ylab: "单元均值" })));
  out.append(el("h3", {}, "各操作员"), table(["操作员", "均值", "标准差"], r.by_operator.map(b => [b.operator, b.mean, b.sd]), { digits: 5 }));
}

// ---------------------------------------------------------------- 方差分析
function renderGlm(r, out) {
  const en = isEn();
  out.innerHTML = "";
  out.append(el("h2", {}, en ? `ANOVA: ${r.response} by ${r.factors.join(", ")}` : `方差分析：${r.response} ~ ${r.factors.join(" + ")}`));
  out.append(insightBlock(r.interpretation, "glm", r));
  out.append(el("h3", {}, "方差分析表（III 型平方和）"), table(["来源", "自由度", "平方和", "均方", "F", "p 值", "显著"],
    r.table.map(a => [msaSrc(a), a.df, a.ss, a.ms ?? "—", a.f ?? "—", a.p ?? "—", a.significant === undefined ? "" : (a.significant ? "是" : "否")]), { digits: 4 }));
  out.append(table(["指标", "数值"], [["S（残差标准差）", r.s], ["R²", msaPct(r.r2)], ["调整 R²", msaPct(r.r2_adj)], ["预测 R²", msaPct(r.r2_pred)],
                                       ["观测数", r.n], ["误差自由度", r.df_error]], { digits: 4 }));
  const grand = r.effects[0].levels.reduce((a, l) => a + l.mean * l.n, 0) / r.effects[0].levels.reduce((a, l) => a + l.n, 0);
  out.append(figure("主效应图（虚线为总均值）", msaMainEffects(r.effects, grand, r.response)));
  r.effects.forEach(e => {
    if (!e.tukey) return;
    const det = el("details", { open: "" });
    det.append(el("summary", {}, en ? `Tukey comparisons for ${e.factor} (q = ${fmt(e.tukey.q_crit, 3)})` : `「${e.factor}」的 Tukey 两两比较（临界 q = ${fmt(e.tukey.q_crit, 3)}）`));
    const lsb = e.tukey.basis === "ls_means" && !r.balanced && r.effects.length > 1;
    det.append(table(lsb ? ["水平", "最小二乘均值", "原始均值", "分组"] : ["水平", "均值", "分组"], e.tukey.groups.map(g => {
      const lvr = e.levels.find(l => String(l.level) === String(g.level)) || {};
      return lsb ? [g.level, g.mean, lvr.mean, g.group] : [g.level, g.mean, g.group];
    }), { digits: 4 }));
    det.append(table(["比较", "差值", "下限", "上限", "p 值", "显著"], e.tukey.pairs.map(p => [`${p.b} − ${p.a}`, p.diff, p.lower, p.upper, p.p, p.significant ? "是" : "否"]), { digits: 4 }));
    det.append(el("p", { class: "small" }, "不共享同一字母的水平之间差异显著；区间不含 0 也说明差异显著。"));
    out.append(det);
  });
  const ip = r.interaction_plot;
  if (ip && ip.means) {
    out.append(msaLegend(ip.trace_levels.map((t, j) => [`${ip.trace} = ${t}`, color(j)])));
    out.append(figure(en ? `Interaction plot: ${ip.x} × ${ip.trace}` : `交互作用图：${ip.x} × ${ip.trace}`,
      msaLines(ip.x_levels.map(String), ip.trace_levels.map((t, j) => ({ name: t, color: color(j), values: ip.means.map(row => row[j]) })), { height: 230, xlab: ip.x, ylab: r.response })));
    out.append(el("p", { class: "small" }, "各条线大致平行说明没有交互作用；线交叉或张开说明一个因子的效果随另一个因子变化。"));
  }
  if (r.fitted && r.fitted.length) out.append(figure("标准化残差与拟合值", msaResidPlot(r.fitted, r.std_residuals)));
}

// ---------------------------------------------------------------- 表单
function msaShow() {
  const k = $("msaKind").value;
  $("msaMvBox").classList.toggle("hidden", !(k === "hotelling" || k === "pca"));
  $("msaPcaBox").classList.toggle("hidden", k !== "pca");
  $("msaT2Box").classList.toggle("hidden", k !== "hotelling");
  $("msaGaugeBox").classList.toggle("hidden", k !== "gauge" && k !== "gage_nested");
  $("msaGintBox").classList.toggle("hidden", k !== "gauge");
  $("msaGnote").textContent = k === "gage_nested" ? "需要平衡的嵌套设计：每名操作员测相同个数的零件，每个零件测相同次数（至少 2 次）。"
    : "需要平衡的交叉设计：每名操作员把每个零件测同样的次数（至少 2 次）。";
  $("msaAttrBox").classList.toggle("hidden", k !== "attribute");
  $("msaLinBox").classList.toggle("hidden", k !== "linearity");
  $("msaT1Box").classList.toggle("hidden", k !== "type1");
  $("msaGlmBox").classList.toggle("hidden", k !== "glm");
  $("msaRefBox").classList.toggle("hidden", $("msaPhase").value !== "phase2");
  if ($("msaP1Box")) $("msaP1Box").classList.toggle("hidden", $("msaPhase").value !== "phase1");
  $("msaIterBox").classList.toggle("hidden", $("msaPhase").value !== "phase1");
  $("msaHelp").textContent = MSA_HELP[k] || "";
}

function msaRequest() {
  const k = $("msaKind").value, req = { dataset: $("msaDs").value };
  if (k === "hotelling" || k === "pca") {
    req.method = k; req.columns = [...$("msaCols").selectedOptions].map(o => o.value);
    req.phase = $("msaPhase").value; req.alpha = numOpt("msaAlpha", 0.0027);
    if (req.phase === "phase2") req.ref_rows = numReq("msaRef");   // 空框不当成 0
    else if ($("msaP1Rows") && $("msaP1Rows").value.trim()) req.phase1_rows = numReq("msaP1Rows");   // 第一阶段只用前几行（G11）
    if ($("msaLabel").value) req.label = $("msaLabel").value;
    if (k === "hotelling") { req.cov = $("msaCov").value; if (req.phase === "phase1") req.iterate = numOpt("msaIter", 0); }
    else { req.n_components = $("msaNc").value || "auto"; req.var_target = numOpt("msaVar", 0.85); }
    return ["/api/stats/t2", req];
  }
  const optNum = (id) => numOpt(id, null);     // 填了读不成数字报错贴框（g2-06）
  if (k === "gage_nested") {
    Object.assign(req, { column: $("msaGy").value, part: $("msaGpart").value, operator: $("msaGop").value, k: numOpt("msaGk", 6),
                         tolerance: optNum("msaGtol"), process_sd: optNum("msaGsd") });
    return ["/api/stats/gage_nested", req];
  }
  if (k === "attribute") {
    Object.assign(req, { column: $("msaTy").value, sample: $("msaTs").value, appraiser: $("msaTa").value,
                         standard: $("msaTstd").value || null, ordinal: $("msaTord").value === "1", conf: numOpt("msaTconf", 0.95) });
    return ["/api/stats/attribute", req];
  }
  if (k === "linearity") {
    Object.assign(req, { column: $("msaLy").value, reference: $("msaLref").value, part: $("msaLpart").value || null, process_var: optNum("msaLpv") });
    return ["/api/stats/gage_linearity", req];
  }
  if (k === "type1") {
    Object.assign(req, { column: $("msaOy").value, reference: optNum("msaOref"), tolerance: optNum("msaOtol"), lsl: optNum("msaOlsl"),
                         usl: optNum("msaOusl"), resolution: optNum("msaOres"), k_pct: numOpt("msaOk", 20), width: numReq("msaOw") });
    return ["/api/stats/gage_type1", req];
  }
  if (k === "gauge") {
    Object.assign(req, { column: $("msaGy").value, part: $("msaGpart").value, operator: $("msaGop").value,
                         k: numOpt("msaGk", 6), alpha_int: numOpt("msaGint", 0.25) });
    if ($("msaGtol").value) req.tolerance = +$("msaGtol").value;
    if ($("msaGsd").value) req.process_sd = +$("msaGsd").value;
    return ["/api/stats/gage", req];
  }
  Object.assign(req, { column: $("msaAy").value, factors: [...$("msaAf").selectedOptions].map(o => o.value),
                       interactions: $("msaAint").value, alpha: numOpt("msaAalpha", 0.05) });
  return ["/api/stats/glm", req];
}

async function msaRun() {
  const btn = $("msaRun"), msg = $("msaMsg");
  if (needData("msaDs", btn, msg)) return;
  busy(btn, msg, "正在计算……");
  try {
    const [url, req] = msaRequest();
    msaCheckColumns(url, req);
    const r = await post(url, req), out = $("msaOut");
    const extra = { "/api/stats/gage_nested": renderGageNested, "/api/stats/attribute": renderAttribute,
                    "/api/stats/gage_linearity": renderLinearity, "/api/stats/gage_type1": renderType1 }[url];
    if (extra) extra(r, out);
    else if (url === "/api/stats/t2") renderMultivariate(r, out); else if (url === "/api/stats/gage") renderGauge(r, out); else renderGlm(r, out);
    msg.className = "msg"; msg.textContent = "";
  } catch (e) { fail(btn, msg, e); return; }
  btn.disabled = false;
}

// 选数据集时按列的角色和列名挑默认列（示例数据开箱即用）：测量值列只从测量列里挑，零件 / 操作员 / 样品 / 检验员列只从分组列里挑，
// 而且几个框默认不选同一列；没有合适的列就留空（“请选择…”），让用户自己选
function msaGuess(id, ds, { prefer = null, roles = null, taken = [], allowNone = false } = {}) {
  const sel = $(id); if (!sel || !ds) return;
  const opts = [...sel.options].filter(o => o.value !== "");
  const roleOf = (c) => colRole(ds, c);
  const ok = (o) => !taken.includes(o.value) && (!roles || roles.includes(roleOf(o.value)));
  const cur = sel.value;
  if (cur && sel._userCol === cur) return;   // 用户自己选过的列不改（选重了由计算前的检查提示）
  // prefer：按优先顺序排的列名规则（例如样品列先找“样品”，没有再找“零件”）
  const prefs = prefer ? [].concat(prefer) : [];
  const rank = (c) => { const i = prefs.findIndex(re => re.test(c)); return i < 0 ? prefs.length : i; };
  const rr = (c) => (roles ? roles.indexOf(roleOf(c)) : 0);   // 列名都对不上时，按角色的先后挑（分组列先于编号、文字列）
  const best = opts.filter(ok).sort((a, b) => rank(a.value) - rank(b.value) || rr(a.value) - rr(b.value))[0] || null;
  if (cur && ok({ value: cur }) && (!best || rank(cur) <= rank(best.value))) return;
  const pick = best;
  if (pick) { sel.value = pick.value; return; }
  if (![...sel.options].some(o => o.value === "")) sel.prepend(el("option", { value: "" }, allowNone ? "（不用）" : "（请选择一列）"));
  sel.value = "";
}
function msaPick(ds) {
  columnSelect($("msaCols"), ds, { multiple: true });
  columnSelect($("msaLabel"), ds, { kind: "all", allowNone: true });
  columnSelect($("msaGy"), ds, { role: "measure" });
  columnSelect($("msaGpart"), ds, { kind: "all", role: "group" });
  columnSelect($("msaGop"), ds, { kind: "all", allowNone: true, noneText: "（只有一名操作员）" });
  columnSelect($("msaAy"), ds, { role: "measure" });
  columnSelect($("msaAf"), ds, { kind: "all", multiple: true });
  columnSelect($("msaTy"), ds, { kind: "all" });
  columnSelect($("msaTs"), ds, { kind: "all", role: "group" });
  columnSelect($("msaTa"), ds, { kind: "all", role: "group" });
  columnSelect($("msaTstd"), ds, { kind: "all", allowNone: true });
  columnSelect($("msaLy"), ds, { role: "measure" });
  columnSelect($("msaLref"), ds, { role: "measure" });
  columnSelect($("msaLpart"), ds, { kind: "all", allowNone: true });
  columnSelect($("msaOy"), ds, { role: "measure" });
  if (!ds) return;
  const MEAS = ["measure", "count"], GRP = ["group", "label", "text", "id"];   // 零件 / 操作员 / 样品 / 检验员可以是编号或文字列，但不是测量列、时间列
  // 量具 R&R：测量值、零件、操作员三列互不相同
  msaGuess("msaGy", ds, { prefer: /meas|测量|value|^y$/i, roles: MEAS });
  msaGuess("msaGpart", ds, { prefer: [/part|零件/i, /sample|样品|item/i], roles: GRP, taken: [$("msaGy").value] });
  if ($("msaGop").value || [...$("msaGop").options].some(o => /operator|操作员|appraiser|检验员|inspector/i.test(o.value)))
    msaGuess("msaGop", ds, { prefer: [/operator|操作员/i, /appraiser|检验员|inspector/i], roles: GRP, taken: [$("msaGy").value, $("msaGpart").value], allowNone: true });
  // 属性一致性：评级、样品、检验员三列互不相同
  msaGuess("msaTs", ds, { prefer: [/sample|样品|item/i, /part|零件/i], roles: GRP });
  msaGuess("msaTa", ds, { prefer: [/appraiser|检验员|inspector|rater/i, /operator|操作员/i], roles: GRP, taken: [$("msaTs").value] });
  msaGuess("msaTy", ds, { prefer: /rating|评级|result|结果|grade|判定/i, taken: [$("msaTs").value, $("msaTa").value] });
  // 线性研究：测量值列和参考值列不同
  // 参考值只有几档（例如 2、4、6、8、10 各重复 12 次），常被列角色判成分组 / 编号列：列名像参考值的数值列直接用，
  // 不受角色限制（g3-02，H252）；列名都不像时才按测量列挑
  const REF = /ref|参考|标准|master|true|真值/i;
  const refByName = [...$("msaLref").options].find(o => o.value && REF.test(o.value) && colRole(ds, o.value) !== "time");
  if (refByName && !($("msaLref")._userCol && $("msaLref")._userCol === $("msaLref").value)) $("msaLref").value = refByName.value;
  else msaGuess("msaLref", ds, { prefer: REF, roles: MEAS });
  msaGuess("msaLy", ds, { prefer: /meas|测量|value|^y$/i, roles: MEAS, taken: [$("msaLref").value] });
  const has = c => ds.columns.includes(c), set = (id, c) => { if (has(c)) $(id).value = c; };
  const pickMany = (id, cs) => [...$(id).options].forEach(o => { o.selected = cs.includes(o.value); });
  if (/三变量/.test(ds.name)) { pickMany("msaCols", ["temperature", "pressure", "flow"]); set("msaLabel", "t"); }
  // 多元变量默认只选测量列（不选序号 / 时间列），最多 4 个
  else if (![...$("msaCols").selectedOptions].length) pickMany("msaCols", ds.numeric.filter(c => MEAS.includes(colRole(ds, c))).slice(0, 4));
  if (/量具/.test(ds.name)) { set("msaGy", "measurement"); set("msaGpart", "part"); set("msaGop", "operator"); if (!$("msaGtol").value) $("msaGtol").value = 0.3; }
  if (/收率/.test(ds.name)) { set("msaAy", "yield"); pickMany("msaAf", ["temperature", "catalyst"]); }
}
// 计算前检查：同一列不能同时当两种用途（例如零件列和操作员列是同一列、响应列也被选成因子）
function msaCheckColumns(url, req) {
  const en = typeof LANG !== "undefined" && LANG === "en";
  const groups = {
    "/api/stats/gage": [["column", "Gy", "测量值列", "measurement column"], ["part", "Gpart", "零件列", "part column"], ["operator", "Gop", "操作员列", "operator column"]],
    "/api/stats/gage_nested": [["column", "Gy", "测量值列", "measurement column"], ["part", "Gpart", "零件列", "part column"], ["operator", "Gop", "操作员列", "operator column"]],
    "/api/stats/attribute": [["column", "Ty", "评级列", "rating column"], ["sample", "Ts", "样品列", "sample column"], ["appraiser", "Ta", "检验员列", "appraiser column"], ["standard", "Tstd", "标准列", "standard column"]],
    "/api/stats/gage_linearity": [["column", "Ly", "测量值列", "measurement column"], ["reference", "Lref", "参考值列", "reference column"], ["part", "Lpart", "零件列", "part column"]],
  }[url];
  const err = (text, field) => { const e = new Error(text); e.field = field; return e; };
  if (groups) {
    const seen = {};
    for (const [k, field, zh, e] of groups) {
      const v = req[k]; if (!v) continue;
      if (seen[v]) throw err(en ? `The ${e} and the ${seen[v][1]} are the same column (${v}); choose different columns.`
        : `${zh}和${seen[v][0]}选了同一列（${v}），请换一列。`, field);
      seen[v] = [zh, e];
    }
  }
  if (url === "/api/stats/glm" && req.factors && req.factors.includes(req.column))
    throw err(en ? `The response column ${req.column} is also selected as a factor; remove it from the factors.` : `响应列 ${req.column} 同时被选成了因子，请从因子列里去掉它。`, "Af");
  if (url === "/api/stats/t2" && req.label && (req.columns || []).includes(req.label))
    throw err(en ? `The row label column ${req.label} is also one of the variables; choose another label column.` : `行标签列 ${req.label} 同时是监控变量，请换一列或不选。`, "Label");
}

function msaInit() {
  if (typeof document === "undefined" || !$("msaDs")) return;
  datasetSelect($("msaDs"), msaPick);
  ["msaKind", "msaPhase"].forEach(id => $(id).addEventListener("change", msaShow));
  // 换分析类型时，已载入的示例里有对应的一份就顺手切过去（若用户还没自己选过）
  $("msaKind").addEventListener("change", () => {
    const want = { hotelling: /三变量/, pca: /三变量/, gauge: /量具/, glm: /收率/ }[$("msaKind").value];
    if (!want) return;   // 计数型一致性、线性与偏倚、类型 1 等没有对应的示例：不换数据（以前这里读 undefined.test 报错）
    const cur = DATASETS.find(d => d.id === $("msaDs").value);
    if (cur && cur.meta && cur.meta.sample === false) return;
    const d = DATASETS.find(x => want.test(x.name));
    if (d && (!cur || /示例/.test(cur.name))) { $("msaDs").value = d.id; $("msaDs").dispatchEvent(new Event("change", { bubbles: true })); }
  });
  $("msaRun").onclick = msaRun;
  msaShow();
  document.addEventListener("pageshown", e => {
    if (e.detail.name !== "msa" || !e.detail.first || $("msaDs").dataset.picked) return;
    const d = DATASETS.find(x => /三变量/.test(x.name));
    if (d) { $("msaDs").value = d.id; $("msaDs").dispatchEvent(new Event("change", { bubbles: true })); }
  });
}
// 结果上方“本结果：”写清数据集、分析类型、用到的各列和阶段设置（resultstate.js 只写了数据集和分析类型）。
// 公共模块以后给这个单元换上完整的标题（标 headFull）时，这里就不再覆盖。
function msaHead() {
  const en = typeof LANG !== "undefined" && LANG === "en";
  const txt = (id) => { const s = $(id); if (!s) return ""; const o = [...s.options].find(x => x.value === s.value); return o ? o.textContent.trim() : ""; };
  const v = (id) => ($(id) ? String($(id).value || "").trim() : "");
  const many = (id) => ($(id) ? [...$(id).selectedOptions].map(o => o.value).join(en ? ", " : "、") : "");
  const L = (zh, e, val) => (val ? (en ? e : zh) + val : "");
  const k = v("msaKind");
  const parts = [txt("msaDs").replace(/[（(]\d+\s*(行|rows)[）)]$/, "").trim(), txt("msaKind")];
  if (k === "hotelling" || k === "pca") {
    parts.push(L("变量：", "variables: ", many("msaCols")), txt("msaPhase"));
    if (v("msaPhase") === "phase2" && v("msaRef")) parts.push(en ? "reference rows " + v("msaRef") : "参考 " + v("msaRef") + " 行");
  } else if (k === "gauge" || k === "gage_nested") parts.push(L("测量值 ", "measurement ", v("msaGy")), L("零件 ", "part ", v("msaGpart")), L("操作员 ", "operator ", v("msaGop")), L("公差 ", "tolerance ", v("msaGtol")));
  else if (k === "attribute") parts.push(L("评级 ", "rating ", v("msaTy")), L("样品 ", "sample ", v("msaTs")), L("检验员 ", "appraiser ", v("msaTa")), L("标准 ", "standard ", v("msaTstd")));
  else if (k === "linearity") parts.push(L("测量值 ", "measurement ", v("msaLy")), L("参考值 ", "reference ", v("msaLref")), L("零件 ", "part ", v("msaLpart")));
  else if (k === "type1") parts.push(L("测量值 ", "measurement ", v("msaOy")), L("参考值 ", "reference ", v("msaOref")), L("公差 ", "tolerance ", v("msaOtol")));
  else parts.push(L("响应 ", "response ", v("msaAy")), L("因子 ", "factors ", many("msaAf")));
  return parts.filter(Boolean).join(" · ");
}
if (typeof ResultState !== "undefined" && Array.isArray(ResultState.UNITS)) {
  const u = ResultState.UNITS.find(x => x.key === "msa");
  if (u && !u.headFull) u.head = msaHead;
}
if (typeof document !== "undefined") msaInit();
if (typeof module !== "undefined") module.exports = { msaRequest, msaSeries, msaBars, msaLines };
