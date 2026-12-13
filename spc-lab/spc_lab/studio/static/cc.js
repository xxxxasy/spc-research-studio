"use strict";
// 控制图页：经典 Shewhart 型控制图、运行图、帕累托图。计算在本机 Python（/api/stats/chart），这里负责表单和画图。

let ccDs = null;
const show = (id, on) => $(id).classList.toggle("hidden", !on);
const CC_KIND = { imr: "var", mr: "var", zmr: "zmr", xbar_r: "sub", xbar_s: "sub", p: "attr", np: "attr", u: "attr", c: "attr",
  laney_p: "attr", laney_u: "attr", run: "run", pareto: "pareto" };
const CC_HELP = {
  imr: "I-MR 图：每次只测一个值时用（如每批一个化验结果）。上图看单值，下图看相邻两点的差（移动极差）。",
  mr: "MR 图：只看相邻两点的差，用来监控短期波动。",
  zmr: "Z-MR 图：多个品种、每种批量很小时，把每个品种按自己的均值和 σ 标准化后画在同一张图上。",
  xbar_r: "Xbar-R 图：每次抽一个小样本（子组，通常 4–5 件）。上图看子组均值，下图看子组极差。子组大于 10 时建议用 Xbar-S。",
  xbar_s: "Xbar-S 图：子组较大（大于 10）或大小不等时用，下图看子组标准差。",
  p: "P 图：每次检查一批，记录不合格品个数；样本量可以不同。",
  np: "NP 图：每次检查的件数相同，直接画不合格品个数。",
  u: "U 图：记录缺陷个数（一件可以有多个缺陷），每次检查的单位数可以不同。",
  c: "C 图：每次检查的范围相同（如每块板、每卷布），直接画缺陷个数。",
  laney_p: "Laney P′ 图：样本量很大时普通 P 图会误报很多（批间有额外波动），Laney 图按实际波动调整控制限。",
  laney_u: "Laney U′ 图：缺陷数的批间波动比泊松分布大时使用。",
  run: "运行图：不要控制限，按时间顺序画数据和中位线，用游程检验看有没有聚集、混合、趋势、振荡。",
  pareto: "帕累托图：把缺陷或问题按类别计数、从多到少排列，找出占大头的少数几类。",
};

function syncCcForm() {
  const chart = $("ccChart").value, k = CC_KIND[chart];
  show("ccSubBox", k === "sub");
  show("ccByBox", k === "sub" && $("ccSubMode").value === "column");
  show("ccSizeBox", k === "sub" && $("ccSubMode").value === "size");
  show("ccPartBox", k === "zmr");
  show("ccAttrBox", k === "attr" && chart !== "c");
  show("ccNConstBox", $("ccNMode").value === "const");
  show("ccNColBox", $("ccNMode").value === "column");
  show("ccParetoBox", k === "pareto");
  show("ccRulesBox", k !== "pareto" && k !== "run");
  show("ccKnownBox", k === "var" || k === "sub");
  show("ccP0Box", k === "attr");
  show("ccLabelBox", k === "var" || k === "attr");
  $("ccColLabel").textContent = k === "attr" ? (chart.includes("p") ? "不合格品数列" : "缺陷数列") : k === "pareto" ? "类别列" : "数据列";
  $("ccNLabel").textContent = chart === "u" || chart === "laney_u" ? "检验单位数" : "样本量";
  $("ccHelp").textContent = CC_HELP[chart] || "";
  columnSelect($("ccCol"), ccDs, { kind: k === "pareto" ? "all" : "number" });
}

function fillCcColumns(ds) {
  ccDs = ds;
  columnSelect($("ccCol"), ds);
  columnSelect($("ccBy"), ds, { kind: "all" });
  columnSelect($("ccPart"), ds, { kind: "all" });
  columnSelect($("ccNCol"), ds);
  columnSelect($("ccCount"), ds, { allowNone: true });
  columnSelect($("ccLabel"), ds, { kind: "all", allowNone: true });
  if (ds) {   // 猜一下常见列名：子组列、品种列
    const pick = (sel, re) => { const o = [...sel.options].find(o => re.test(o.value)); if (o) sel.value = o.value; };
    pick($("ccBy"), /subgroup|子组|group|batch|批/i);
    pick($("ccPart"), /part|品种|零件|product/i);
  }
  syncCcForm();
}

function ccRequest() {
  const chart = $("ccChart").value, k = CC_KIND[chart];
  const req = { dataset: ccDs && ccDs.id, chart, column: $("ccCol").value };
  if (k !== "pareto" && k !== "run") {
    req.rules = $("ccRules").value;
    const m = numOrNull("ccPhase1"); if (m) req.phase1 = m;
  }
  if ((k === "var" || k === "attr") && $("ccLabel").value) req.label = $("ccLabel").value;
  if (k === "var" || k === "sub") { req.mu = numOrNull("ccMu"); req.sigma = numOrNull("ccSigma"); }
  if (k === "sub") {
    if ($("ccSubMode").value === "column") req.by = $("ccBy").value; else req.size = +$("ccSize").value;
    req.method = $("ccMethod").value;
  }
  if (k === "zmr") { req.by = $("ccPart").value; req.sigma_by = $("ccSigmaBy").value; }
  if (k === "attr") {
    if (chart !== "c") { if ($("ccNMode").value === "column") req.size_column = $("ccNCol").value; else req.size = +$("ccN").value; }
    req.p0 = numOrNull("ccP0");
  }
  if (k === "pareto") { if ($("ccCount").value) req.count_column = $("ccCount").value; req.other_after = +$("ccOther").value; }
  return req;
}

// ---------------------------------------------------------------- 画图
const isEn = () => typeof LANG !== "undefined" && LANG === "en";
const L_ = (v) => isEn() ? v.en : v.zh;
const panelTitle = (p) => isEn() ? `${p.en} chart` : `${p.zh}图`;
function axisTicks(svg, X, labels, H) {
  const n = labels.length;
  const idx = n <= 8 ? labels.map((_, i) => i) : [0, Math.round(n / 4), Math.round(n / 2), Math.round(3 * n / 4), n - 1];
  idx.forEach(i => { const t = svgEl("text", { x: X(i), y: H - 7, "text-anchor": "middle" }); t.textContent = labels[i]; svg.append(t); });
}
function stepPath(vals, X, Y) {
  let d = "", open = false;
  vals.forEach((v, i) => {
    if (v === null || v === undefined) { open = false; return; }
    const x0 = X(i - 0.5), x1 = X(i + 0.5), y = Y(v).toFixed(1);
    d += open ? `L${x0.toFixed(1)},${y}L${x1.toFixed(1)},${y}` : `M${x0.toFixed(1)},${y}L${x1.toFixed(1)},${y}`;
    open = true;
  });
  return d;
}

function ccPlot(p, { height = 230 } = {}) {
  const W = 760, H = height, L = 52, R = 78, T = 12, B = 24, n = p.y.length;
  const vals = [...p.y, ...p.ucl, ...p.lcl].filter(Number.isFinite);
  let lo = Math.min(...vals), hi = Math.max(...vals);
  if (hi === lo) { hi += 1; lo -= 1; }
  const pad = (hi - lo) * 0.08; hi += pad; lo -= pad;
  const X = i => L + (W - L - R) * (n === 1 ? 0.5 : (i + 0.5) / n), Y = v => T + (H - T - B) * (1 - (v - lo) / (hi - lo));
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img" });
  svg.append(svgEl("rect", { x: L, y: T, width: W - L - R, height: H - T - B, fill: "#fff", stroke: "#dfe5e0" }));
  for (let k = 0; k <= 4; k++) {
    const v = lo + (hi - lo) * k / 4;
    svg.append(svgEl("line", { x1: L, x2: W - R, y1: Y(v), y2: Y(v), stroke: "#eef2ef" }));
    const t = svgEl("text", { x: L - 5, y: Y(v) + 4, "text-anchor": "end" }); t.textContent = fmt(v, 3); svg.append(t);
  }
  if (p.phase1 && p.phase1 < n) {
    const xb = X(p.phase1 - 0.5);
    svg.append(svgEl("rect", { x: xb, y: T, width: W - R - xb, height: H - T - B, fill: "var(--orange)", "fill-opacity": 0.06 }));
    svg.append(svgEl("line", { x1: xb, x2: xb, y1: T, y2: H - B, stroke: "var(--orange)", "stroke-dasharray": "4 3" }));
    const t = svgEl("text", { x: xb + 4, y: T + 12, class: "lbl", fill: "var(--orange)" }); t.textContent = "监控阶段"; svg.append(t);
  }
  // 1σ、2σ 区（控制限对称且不变时画淡线，方便看规则 5–8）
  if (p.constant_limits && p.tests.some(t => t >= 5)) {
    const cl = p.cl[0], s = (p.ucl[0] - cl) / 3;
    [-2, -1, 1, 2].forEach(z => { const v = cl + z * s; if (v > lo && v < hi)
      svg.append(svgEl("line", { x1: L, x2: W - R, y1: Y(v), y2: Y(v), stroke: "#c9d6cd", "stroke-dasharray": "2 4" })); });
  }
  [["ucl", "var(--bad)", "6 3", "UCL"], ["lcl", "var(--bad)", "6 3", "LCL"], ["cl", "var(--green)", "", "CL"]].forEach(([k, c, dash, name]) => {
    svg.append(svgEl("path", { d: stepPath(p[k], X, Y), fill: "none", stroke: c, "stroke-width": 1.2, "stroke-dasharray": dash }));
    const last = [...p[k]].reverse().find(Number.isFinite);
    if (last !== undefined) { const t = svgEl("text", { x: W - R + 4, y: Y(last) + 4, class: "lbl", fill: c });
      t.textContent = `${name}=${fmt(last, 4)}${p.constant_limits ? "" : "*"}`; svg.append(t); }
  });
  let d = "", open = false;
  p.y.forEach((v, i) => { if (!Number.isFinite(v)) { open = false; return; } d += `${open ? "L" : "M"}${X(i).toFixed(1)},${Y(v).toFixed(1)}`; open = true; });
  svg.append(svgEl("path", { d, fill: "none", stroke: color(0), "stroke-width": 1.2, "stroke-linejoin": "round" }));
  const flagged = new Map(p.flagged.map(f => [f.i, f.tests]));
  const big = n <= 150;
  p.y.forEach((v, i) => { if (!Number.isFinite(v)) return;
    const f = flagged.get(i);
    if (f || big) svg.append(svgEl("circle", { cx: X(i), cy: Y(v), r: f ? 3.4 : 2.2, fill: f ? "var(--bad)" : color(0), stroke: "#fff", "stroke-width": 0.6 }));
    if (f && flagged.size <= 40) { const t = svgEl("text", { x: X(i), y: Y(v) - 6, "text-anchor": "middle", class: "lbl", fill: "var(--bad)" }); t.textContent = f.join(","); svg.append(t); }
  });
  axisTicks(svg, X, p.x, H);
  return svg;
}

function runPlot(r) {
  const p = { y: r.y, x: r.x, cl: r.y.map(() => r.median), ucl: r.y.map(() => null), lcl: r.y.map(() => null), flagged: [], tests: [], constant_limits: true };
  const svg = ccPlot(p);
  return svg;
}

function paretoPlot(r) {
  const W = 760, H = 280, L = 52, R = 52, T = 14, B = 64, bars = r.bars, n = bars.length;
  const top = r.total;
  const X = i => L + (W - L - R) * i / n, bw = (W - L - R) / n, Y = v => T + (H - T - B) * (1 - v / top), Yp = v => T + (H - T - B) * (1 - v / 100);
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img" });
  svg.append(svgEl("rect", { x: L, y: T, width: W - L - R, height: H - T - B, fill: "#fff", stroke: "#dfe5e0" }));
  [0, 0.25, 0.5, 0.75, 1].forEach(f => {
    svg.append(svgEl("line", { x1: L, x2: W - R, y1: Y(top * f), y2: Y(top * f), stroke: "#eef2ef" }));
    const a = svgEl("text", { x: L - 5, y: Y(top * f) + 4, "text-anchor": "end" }); a.textContent = fmt(top * f, 3); svg.append(a);
    const b = svgEl("text", { x: W - R + 5, y: Yp(100 * f) + 4 }); b.textContent = `${100 * f}%`; svg.append(b);
  });
  svg.append(svgEl("line", { x1: L, x2: W - R, y1: Yp(80), y2: Yp(80), stroke: "var(--orange)", "stroke-dasharray": "4 3" }));
  bars.forEach((b, i) => {
    svg.append(svgEl("rect", { x: X(i) + bw * 0.12, y: Y(b.count), width: bw * 0.76, height: Y(0) - Y(b.count), fill: i < r.vital_few ? color(0) : "#b7c7bd" }));
    const t = svgEl("text", { x: X(i) + bw / 2, y: H - B + 14, "text-anchor": "end", transform: `rotate(-35 ${X(i) + bw / 2} ${H - B + 14})` });
    t.textContent = b.other ? "其他" : (b.name.length > 10 ? b.name.slice(0, 10) + "…" : b.name); svg.append(t);
  });
  const d = bars.map((b, i) => `${i ? "L" : "M"}${(X(i) + bw / 2).toFixed(1)},${Yp(b.cum_pct).toFixed(1)}`).join("");
  svg.append(svgEl("path", { d, fill: "none", stroke: "var(--orange)", "stroke-width": 1.6 }));
  bars.forEach((b, i) => svg.append(svgEl("circle", { cx: X(i) + bw / 2, cy: Yp(b.cum_pct), r: 2.6, fill: "var(--orange)" })));
  return svg;
}

// ---------------------------------------------------------------- 显示结果
function renderCc(r, out) {
  const name = L_(r.chart_name);
  out.append(el("h2", {}, `${name}${isEn() ? ": " : "："}${r.input.column || ""}`));
  if (r.chart === "pareto") {
    out.append(figure("帕累托图", paretoPlot(r)));
    out.append(table(["类别", "频数", "占比 %", "累计 %"], r.bars.map(b => [b.other ? "其他" : b.name, b.count, b.pct, b.cum_pct]), { digits: 2 }));
    return;
  }
  if (r.chart === "run") {
    out.append(figure("运行图", runPlot(r)));
    const mr = r.median_runs || {}, ud = r.updown_runs || {};
    out.append(table(["检验", "观测游程数", "期望游程数", "p 值"], [
      ["聚集（围绕中位数的游程太少）", mr.observed, mr.expected, mr.p_clustering],
      ["混合（围绕中位数的游程太多）", mr.observed, mr.expected, mr.p_mixtures],
      ["趋势（上下游程太少）", ud.observed, ud.expected, ud.p_trends],
      ["振荡（上下游程太多）", ud.observed, ud.expected, ud.p_oscillation]], { digits: 4 }));
    return;
  }
  const lg = el("div", { class: "legend" }); out.append(lg);
  [["数据点", color(0)], ["中心线 CL", "var(--green)"], ["控制限 UCL / LCL", "var(--bad)"], ["触发规则的点（数字为规则号）", "var(--bad)"]]
    .forEach(([t, c]) => { const s = el("span", {}, t); s.style.setProperty("--c", c); lg.append(s); });
  r.panels.forEach(p => out.append(figure(panelTitle(p), ccPlot(p, { height: r.panels.length > 1 ? 210 : 250 }))));
  if (r.panels.some(p => !p.constant_limits)) out.append(el("p", { class: "small" }, "控制限随样本量变化（标 * 的数值是最后一个点的控制限）。"));
  const e = r.estimates || {};
  const rows = [];
  if (e.mean !== undefined && e.mean !== null && !["p", "np", "u", "c", "laney_p", "laney_u"].includes(r.chart)) rows.push(["中心线（均值）", e.mean]);
  if (e.center !== undefined) rows.push([`中心线 ${e.center_label}`, e.center]);
  if (e.sigma !== undefined && e.sigma !== null) rows.push(["σ", `${fmt(e.sigma)}（${(isEn() && e.sigma_method_en) || e.sigma_method}）`]);
  if (e.n_subgroups) rows.push(["子组数", e.n_subgroups]);
  if (e.subgroup_size_range) rows.push(["子组大小", e.subgroup_size_range[0] === e.subgroup_size_range[1] ? e.subgroup_size_range[0] : e.subgroup_size_range.join("–")]);
  if (e.n_points) rows.push(["点数", e.n_points]);
  if (e.phase1) rows.push(["估计控制限所用的点", `前 ${e.phase1} 个`]);
  if (e.lag1 !== undefined && e.lag1 !== null) rows.push(["一阶自相关", e.lag1]);
  if (e.dispersion !== undefined) rows.push(["离散比 σ_z（≈1 正常）", e.dispersion]);
  if (e.sigma_z !== undefined) rows.push(["Laney 调整系数 σ_z", e.sigma_z]);
  if (e.n_parts) rows.push(["品种数", e.n_parts]);
  out.append(table(["项目", "值"], rows));
  if (r.parts) out.append(table(["品种", "点数", "均值", "σ"], r.parts.map(q => [q.part, q.n, q.mean, q.sigma])));
  const flagRows = [];
  r.panels.forEach(p => p.flagged.forEach(f => flagRows.push([panelTitle(p), f.label, f.value, f.tests.join("、")])));
  if (flagRows.length) {
    out.append(el("h2", { style: "margin-top:14px" }, `触发判异规则的点（${flagRows.length}）`));
    out.append(table(["图", "点", "值", "规则"], flagRows.slice(0, 60)));
    if (flagRows.length > 60) out.append(el("p", { class: "small" }, `只列出前 60 个，共 ${flagRows.length} 个。`));
  }
}

$("ccRun").onclick = async () => {
  const btn = $("ccRun"), msg = $("ccMsg"), out = $("ccOut");
  busy(btn, msg, "正在计算……");
  try {
    const r = await post("/api/stats/chart", ccRequest());
    btn.disabled = false; msg.textContent = "";
    out.innerHTML = "";
    renderCc(r, out);
    out.prepend(insightBlock(r.interpretation, "control_chart", r));
  } catch (e) { fail(btn, msg, e); }
};
["ccChart", "ccSubMode", "ccNMode"].forEach(id => $(id).addEventListener("change", syncCcForm));
datasetSelect($("ccDs"), fillCcColumns);

// 第一次打开时，用示例数据（轴径，25 组 × 5 件）自动画一张 Xbar-R 图
document.addEventListener("pageshown", (ev) => {
  if (ev.detail.name !== "cc" || !ev.detail.first) return;
  let tries = 0;
  const go = () => {
    if ($("ccOut").childElementCount || $("ccChart").value !== "xbar_r") return;
    const shaft = DATASETS.find(d => d.columns.includes("diameter") && d.columns.includes("subgroup"));
    if (!shaft) { if (tries++ < 40) setTimeout(go, 250); return; }
    $("ccDs").value = shaft.id; fillCcColumns(shaft);
    $("ccChart").value = "xbar_r"; $("ccSubMode").value = "column"; syncCcForm();
    $("ccCol").value = "diameter"; $("ccBy").value = "subgroup";
    $("ccRun").click();
  };
  go();
});
