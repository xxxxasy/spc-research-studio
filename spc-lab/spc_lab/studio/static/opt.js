"use strict";
// ---------------------------------------------------------------- “优化设计”页：遗传算法、粒子群、模拟退火选控制图参数；X̄ / EWMA / CUSUM 图经济设计
// 计算全部由本机 Python 完成（/api/optimize），这里只负责表单和画图。

const OPT_METHODS = ["ga", "pso", "sa", "grid", "bo", "ga_gp", "pso_gp"];
const OPT_GP = { ga_gp: "ga", pso_gp: "pso" };   // GP 代理辅助版与原算法同色、虚线，收敛曲线上一眼能比
const OPT_ECON_KEYS = ["theta", "delta", "E", "T0", "T1", "T2", "C0", "C1", "Y", "W", "a", "b", "gamma1", "gamma2"];
const OPT_ECON_DEFAULT = { theta: 0.05, delta: 2, E: 0.0833, T0: 0.0833, T1: 1, T2: 1, C0: 10, C1: 100, Y: 50, W: 25, a: 0.5, b: 0.1, gamma1: 1, gamma2: 1 };
const OPT_ECON_LABEL = {
  theta: "可查明原因发生率 θ（每小时）", delta: "偏移大小 δ（σ 的倍数）", E: "抽检一个产品的时间 E（小时）",
  T0: "查找一次误报的时间 T0（小时）", T1: "找到原因的时间 T1（小时）", T2: "修复时间 T2（小时）",
  C0: "受控时每小时质量损失 C0", C1: "失控时每小时质量损失 C1", Y: "每次误报的费用 Y", W: "查找并修复一次的费用 W",
  a: "每次抽样的固定费用 a", b: "每个产品的检测费用 b", gamma1: "查找原因时继续生产", gamma2: "修复时继续生产",
};
const optColor = (m) => color(OPT_METHODS.indexOf(OPT_GP[m] || m));
const optTk = (v) => String(+Number(v).toPrecision(3));   // 坐标刻度：三位有效数字

function optAxes(svg, X, Y, xs, ys, { W, H, L, R, T, B, xlab, ylab, logy }) {
  svg.append(svgEl("rect", { x: L, y: T, width: W - L - R, height: H - T - B, fill: "#fff", stroke: "#dfe5e0" }));
  ys.forEach(v => {
    svg.append(svgEl("line", { x1: L, x2: W - R, y1: Y(v), y2: Y(v), stroke: "#eef2ef" }));
    const t = svgEl("text", { x: L - 5, y: Y(v) + 4, "text-anchor": "end" }); t.textContent = optTk(logy ? 10 ** v : v); svg.append(t);
  });
  xs.forEach(v => { const t = svgEl("text", { x: X(v), y: H - B + 14, "text-anchor": "middle" }); t.textContent = optTk(v); svg.append(t); });
  if (xlab) { const t = svgEl("text", { x: (L + W - R) / 2, y: H - 4, "text-anchor": "middle", class: "lbl" }); t.textContent = xlab; svg.append(t); }
  if (ylab) { const t = svgEl("text", { x: 12, y: (T + H - B) / 2, "text-anchor": "middle", class: "lbl", transform: `rotate(-90 12 ${(T + H - B) / 2})` }); t.textContent = ylab; svg.append(t); }
}
const niceTicks = (lo, hi, k = 5, log = false) => log ? Array.from({ length: k + 1 }, (_, i) => lo + (hi - lo) * i / k) : roundTicks(lo, hi, k).map(([v]) => v);   // log：对数轴上等距

// 收敛曲线：横轴评价次数，纵轴到目前为止的最好值；罚函数造成的不可行值不画
function optConvPlot(r) {
  const W = 760, H = 250, L = 72, R = 20, T = 12, B = 36;
  const cut = r.problem === "economic" ? 1e3 : 1e4;
  const series = r.runs.map(rw => ({ m: rw.method, pts: (rw.history || []).filter(p => p[1] < cut) })).filter(s => s.pts.length);
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img" });
  if (!series.length) return svg;
  const all = series.flatMap(s => s.pts);
  const xmax = Math.max(r.budget, ...all.map(p => p[0]));
  const vals = all.map(p => p[1]);
  const best = Math.min(...vals);
  let hi = Math.min(Math.max(...vals), best * (r.problem === "economic" ? 1.25 : 2) + 1e-9), lo = best;
  if (hi <= lo) { hi = lo + Math.abs(lo) * 0.1 + 1e-6; }
  const pad = (hi - lo) * 0.08; hi += pad; lo -= pad;
  const X = v => L + (W - L - R) * v / xmax, Y = v => T + (H - T - B) * (1 - (Math.min(v, hi) - lo) / (hi - lo));
  optAxes(svg, X, Y, niceTicks(0, xmax, 5).map(Math.round), niceTicks(lo, hi, 4), { W, H, L, R, T, B, xlab: "评价次数", ylab: r.problem === "economic" ? "每小时费用" : "ARL1" });
  series.forEach(s => {
    let d = "";
    s.pts.forEach((p, i) => { d += i ? `H${X(p[0]).toFixed(1)}V${Y(p[1]).toFixed(1)}` : `M${X(p[0]).toFixed(1)},${Y(p[1]).toFixed(1)}`; });
    const last = s.pts[s.pts.length - 1];
    d += `H${X(xmax).toFixed(1)}`;
    svg.append(svgEl("path", { d, fill: "none", stroke: optColor(s.m), "stroke-width": 1.8, "stroke-dasharray": OPT_GP[s.m] ? "6 3" : "" }));
    svg.append(svgEl("circle", { cx: X(last[0]), cy: Y(last[1]), r: 3, fill: optColor(s.m) }));
  });
  return svg;
}

// 目标函数地形：log10(ARL1) 热力图，不满足 ARL0 约束的格子画成灰色；标出各方法的最优点和常用设计
function optLandPlot(r) {
  const land = r.landscape, W = 760, H = 380, L = 58, R = 120, T = 12, B = 40;
  const nx = land.x.length, ny = land.y.length;
  const x0 = land.x[0], x1 = land.x[nx - 1], y0 = land.y[0], y1 = land.y[ny - 1];
  const X = v => L + (W - L - R) * (v - x0) / (x1 - x0), Y = v => T + (H - T - B) * (1 - (v - y0) / (y1 - y0));
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img" });
  const zs = land.log10_arl1.flat().filter((v, i) => Number.isFinite(v) && land.feasible.flat()[i]);
  const zlo = zs.length ? Math.min(...zs) : 0, zhi = zs.length ? Math.max(...zs) : 1;
  const cw = (W - L - R) / (nx - 1), ch = (H - T - B) / (ny - 1);
  const ramp = t => { // 越深 ARL1 越大，越差；有 figstyle.js 时用感知均匀的色图（viridis / cividis / inferno，随图表样式）
    if (typeof FigStyle !== "undefined") return FigStyle.theme().cmap === "blues" ? FigStyle.cmap(0.8 * t) : FigStyle.cmap(1 - t);   // 蓝色色带：越深越好
    const a = [255, 247, 214], b = [240, 140, 60], c = [150, 30, 40];
    const mix = (p, q, u) => p.map((v, i) => Math.round(v + (q[i] - v) * u));
    const col = t < 0.5 ? mix(a, b, t * 2) : mix(b, c, (t - 0.5) * 2);
    return `rgb(${col.join(",")})`; };
  svg.append(svgEl("rect", { x: L, y: T, width: W - L - R, height: H - T - B, fill: "#fff", stroke: "#dfe5e0" }));
  for (let j = 0; j < ny; j++) for (let i = 0; i < nx; i++) {
    const z = land.log10_arl1[j][i], ok = land.feasible[j][i];
    const xa = Math.max(L, X(land.x[i]) - cw / 2), xb = Math.min(W - R, X(land.x[i]) + cw / 2);
    const ya = Math.max(T, Y(land.y[j]) - ch / 2), yb = Math.min(H - B, Y(land.y[j]) + ch / 2);
    const fill = !ok || !Number.isFinite(z) ? "#e4e8e5" : ramp(zhi > zlo ? Math.sqrt((z - zlo) / (zhi - zlo)) : 0);
    svg.append(svgEl("rect", { x: xa, y: ya, width: xb - xa + 0.4, height: yb - ya + 0.4, fill }));
  }
  niceTicks(x0, x1, 5).forEach(v => { const t = svgEl("text", { x: X(v), y: H - B + 14, "text-anchor": "middle" }); t.textContent = optTk(v); svg.append(t); });
  niceTicks(y0, y1, 5).forEach(v => { const t = svgEl("text", { x: L - 5, y: Y(v) + 4, "text-anchor": "end" }); t.textContent = optTk(v); svg.append(t); });
  const xl = svgEl("text", { x: (L + W - R) / 2, y: H - 6, "text-anchor": "middle", class: "lbl" }); xl.textContent = r.names[0]; svg.append(xl);
  const yl = svgEl("text", { x: 14, y: (T + H - B) / 2, "text-anchor": "middle", class: "lbl" }); yl.textContent = r.names[1]; svg.append(yl);
  // 色标
  for (let k = 0; k < 40; k++) svg.append(svgEl("rect", { x: W - R + 20, y: T + (H - T - B) * k / 40, width: 14, height: (H - T - B) / 40 + 0.5, fill: ramp(Math.sqrt(1 - k / 40)) }));
  [[zhi, T], [zlo, H - B]].forEach(([v, y]) => { const t = svgEl("text", { x: W - R + 38, y: y + 4 }); t.textContent = optTk(10 ** v); svg.append(t); });
  const cap = svgEl("text", { x: W - R + 18, y: H - B + 16, class: "lbl" }); cap.textContent = `ARL1(δ=${land.delta})`; svg.append(cap);
  const mark = (x, y, fill, shape) => {
    if (shape === "diamond") svg.append(svgEl("path", { d: `M${X(x)},${Y(y) - 7}L${X(x) + 7},${Y(y)}L${X(x)},${Y(y) + 7}L${X(x) - 7},${Y(y)}Z`, fill: "#fff", stroke: "#333", "stroke-width": 1.5 }));
    else svg.append(svgEl("circle", { cx: X(x), cy: Y(y), r: 5.5, fill, stroke: "#fff", "stroke-width": 1.5 }));
  };
  if (r.reference) mark(r.reference.x[r.names[0]], r.reference.x[r.names[1]], null, "diamond");
  r.runs.forEach(rw => { if (rw.x) mark(rw.x[r.names[0]], rw.x[r.names[1]], optColor(rw.method)); });
  return svg;
}

// ARL 曲线：最优设计与常用设计，纵轴对数
function optArlPlot(r) {
  const W = 760, H = 250, L = 72, R = 20, T = 12, B = 36, cv = r.curve, n = cv.delta.length;
  const all = cv.series.flatMap(s => s.arl).filter(v => Number.isFinite(v) && v > 0).map(Math.log10);
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img" });
  if (!all.length) return svg;
  const lo = Math.floor(Math.min(...all)), hi = Math.ceil(Math.max(...all));
  const X = v => L + (W - L - R) * v / cv.delta[n - 1], Y = v => T + (H - T - B) * (1 - (v - lo) / ((hi - lo) || 1));
  const ys = []; for (let v = lo; v <= hi; v++) ys.push(v);
  optAxes(svg, X, Y, [0, 0.5, 1, 1.5, 2, 2.5, 3], ys, { W, H, L, R, T, B, xlab: "偏移 δ（σ）", ylab: "ARL", logy: true });
  cv.series.forEach((s, k) => {
    const d = s.arl.map((v, i) => `${i ? "L" : "M"}${X(cv.delta[i]).toFixed(1)},${Y(Math.log10(v)).toFixed(1)}`).join("");
    svg.append(svgEl("path", { d, fill: "none", stroke: k ? "#7d8b83" : "var(--orange)", "stroke-width": k ? 1.4 : 2, "stroke-dasharray": k ? "6 3" : "" }));
  });
  return svg;
}

// 经济设计：费用随抽样间隔 h、样本量 n 的变化（其余参数固定在最优值）
function optSensPlot(xs, ys, best, xlab) {
  const W = 370, H = 220, L = 66, R = 12, T = 12, B = 36;
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img" });
  const fin = ys.filter(Number.isFinite), bestY = Math.min(...fin);
  let lo = bestY, hi = Math.min(Math.max(...fin), bestY * 2);
  if (hi <= lo) hi = lo + 1;
  const pad = (hi - lo) * 0.06; lo -= pad; hi += pad;
  const X = v => L + (W - L - R) * (v - xs[0]) / (xs[xs.length - 1] - xs[0]), Y = v => T + (H - T - B) * (1 - (Math.min(v, hi) - lo) / (hi - lo));
  optAxes(svg, X, Y, niceTicks(xs[0], xs[xs.length - 1], 4), niceTicks(lo, hi, 4), { W, H, L, R, T, B, xlab, ylab: "每小时费用" });
  const d = xs.map((v, i) => `${i ? "L" : "M"}${X(v).toFixed(1)},${Y(ys[i]).toFixed(1)}`).join("");
  svg.append(svgEl("path", { d, fill: "none", stroke: color(0), "stroke-width": 1.6 }));
  svg.append(svgEl("circle", { cx: X(best), cy: Y(ys[xs.reduce((bi, v, i) => Math.abs(v - best) < Math.abs(xs[bi] - best) ? i : bi, 0)]), r: 4.5, fill: "var(--orange)" }));
  return svg;
}

function renderOpt(r, out) {
  const en = isEn(), econ = r.problem === "economic";
  out.innerHTML = "";
  const cn = r.chart === "ewma" ? "EWMA" : "CUSUM";
  const ecn = r.chart_name ? (en ? r.chart_name.en : r.chart_name.zh) : "X̄ 图";
  out.append(el("h2", {}, econ ? (en ? `Economic design of the ${ecn} (Lorenzen–Vance model)` : `${ecn}经济设计（Lorenzen–Vance 模型）`) : (en ? `Statistical design of the ${cn} chart` : `${cn} 图统计设计`)));
  const lg = el("div", { class: "legend" }); out.append(lg);
  r.runs.forEach(rw => { const s = el("span", {}, L_(rw.name) + (OPT_GP[rw.method] ? (en ? " (dashed)" : "（虚线）") : "")); s.style.setProperty("--c", optColor(rw.method)); lg.append(s); });
  out.append(insightBlock(r.interpretation, "optimize", r));

  const names = r.names;
  // 参数按计算用的精度原样显示（审计第 14 条）：n 整数；经济设计的抽样间隔 h 3 位小数；其余 4 位小数（统计设计里 CUSUM 的
  // 决策区间也叫 h，按 4 位小数显示）；ARL、费用由这组参数重算
  const pv = (n, v) => v === null || v === undefined ? "—" : (n === "n" ? String(v) : v.toFixed(econ && n === "h" ? 3 : 4));
  const eqv = r.equivalence || {};
  const gap = rw => !rw.x || !rw.feasible ? "—" : (rw.rel_gap === 0 || rw.rel_gap === undefined ? (rw.equivalent ? "最优" : "—")
    : `${fmt(100 * rw.rel_gap, 3)}%${rw.equivalent ? "（等价）" : rw.practically_equivalent ? "（接近）" : ""}`);
  const hasErr = r.runs.some(rw => rw.markov_rel_err !== undefined && rw.markov_rel_err !== null && rw.markov_rel_err > 0);
  const head = ["方法", ...names, econ ? "每小时费用" : "ARL1", "ARL0", ...(econ ? ["ARL1"] : []), "与最优差距", ...(hasErr ? ["马尔可夫链相对误差"] : []),
    "评价次数", "用时（秒）", "满足约束"];
  const rows = r.runs.map(rw => [L_(rw.name) + (rw.polished ? " *" : ""), ...names.map(n => rw.x ? pv(n, rw.x[n]) : null),
    rw.objective, rw.arl0, ...(econ ? [rw.arl1] : []), gap(rw), ...(hasErr ? [rw.markov_rel_err ?? "—"] : []), rw.evals, rw.seconds, rw.feasible ? "是" : "否"]);
  if (r.reference) {
    const ref = r.reference;
    rows.push(["常用设计（参照）", ...names.map(n => pv(n, ref.x[n])), econ ? ref.cost : ref.arl1, ref.arl0, ...(econ ? [ref.arl1] : []), "—", ...(hasErr ? ["—"] : []), null, null, "—"]);
  }
  out.append(el("h3", {}, "各方法找到的设计"), table(head, rows, { digits: 4 }));
  if (eqv.tol_numeric !== undefined) out.append(el("p", { class: "small" },
    `相对差距不超过 ${fmt(100 * eqv.tol_numeric, 3)}%（数值误差）的设计记为“等价”，不超过 ${fmt(100 * eqv.tol_practical, 1)}% 记为“接近”；` +
    `表中的 ARL 和费用都按显示的参数重算（参数代回即可复现）${hasErr ? "，EWMA / CUSUM 用细网格马尔可夫链，相对误差按粗细两网格外推估计" : ""}。`));
  if (r.runs.some(rw => rw.polished)) {
    const raw = r.runs.filter(rw => rw.raw).map(rw => `${L_(rw.name)} ${names.map(n => `${n} = ${fmt(rw.raw.x[n], 4)}`).join(en ? ", " : "、")}${en ? ", " : "，"}ARL0 = ${fmt(rw.raw.arl0, 1)}${en ? ", " : "，"}ARL1 = ${fmt(rw.raw.arl1, 3)}`);
    out.append(el("p", { class: "small" }, en
      ? `* Constraint repair: ${names[0]} kept, ${names[1]} recalibrated so that ARL0 equals the target exactly. Before repair: ${raw.join("; ")}.`
      : `* 做了约束修复：${names[0]} 不变，把 ${names[1]} 校准到 ARL0 恰好等于目标。修复前的结果：${raw.join("；")}。`));
  }
  out.append(figure("收敛曲线（到目前为止找到的最好值）", optConvPlot(r)));

  if (!econ) {
    if (r.landscape) out.append(figure(en ? `Objective landscape (grey: ARL0 below ${fmt(r.arl0_target, 0)}; dots: each method's best design; diamond: the conventional design)` : `目标函数地形（灰色为不满足 ARL0 ≥ ${fmt(r.arl0_target, 0)} 的区域；圆点为各方法的最优设计，菱形为常用设计）`, optLandPlot(r)));
    if (r.curve && r.curve.series.length) {
      const lg2 = el("div", { class: "legend" }); out.append(lg2);
      r.curve.series.forEach((s, k) => { const sp = el("span", {}, L_(s.label)); sp.style.setProperty("--c", k ? "#7d8b83" : "var(--orange)"); lg2.append(sp); });
      out.append(figure("ARL 曲线：最优设计与常用设计（纵轴为对数刻度）", optArlPlot(r)));
    }
    if (r.verify) out.append(el("h3", {}, "蒙特卡洛核对"), table(["偏移 δ", "蒙特卡洛 ARL", "标准误", "马尔可夫链 ARL", "z =（模拟 − 马尔可夫）/ 标准误", "重复次数"],
      r.verify.map(v => [v.delta, v.arl_mc, v.se, v.arl_markov, v.z ?? "—", v.reps]), { digits: 3 }),
      el("p", { class: "small" }, "|z| < 2 说明马尔可夫链的 ARL 与模拟在抽样误差内一致。"));
  } else if (r.detail) {
    const d = r.detail, tot = d.cost || 1;
    out.append(el("h3", {}, "最优设计的费用构成"), table(["项目", "每小时", "占比 %"], [
      ["质量损失", d.quality, 100 * d.quality / tot], ["抽样检测", d.sampling, 100 * d.sampling / tot],
      ["查找修复", d.repair, 100 * d.repair / tot], ["误报", d.false_alarm, 100 * d.false_alarm / tot], ["合计", d.cost, 100]], { digits: 4 }));
    out.append(table(["指标", "数值"], [["平均生产周期（小时）", d.cycle], ["第一类错误 α", d.alpha], ["检出概率 1−β", d.power],
      ["ARL0", d.arl0], ["ARL1", d.arl1], ["每个周期平均误报次数", d.false_alarms_per_cycle]], { digits: 4 }));
    if (r.sensitivity) {
      const row = el("div", { class: "row" });
      row.append(figure("费用随抽样间隔 h（小时）的变化", optSensPlot(r.sensitivity.h, r.sensitivity.cost_h, r.best.x.h, "h（小时）")),
                 figure("费用随样本量 n 的变化", optSensPlot(r.sensitivity.n, r.sensitivity.cost_n, r.best.x.n, "n")));
      out.append(row);
    }
  }
  const sur = r.runs.filter(rw => rw.surrogate && rw.surrogate.slices);
  if (sur.length) out.append(optSurrogateBox(r, sur));
  out.append(el("p", { class: "small" }, en ? `${L_(r.method_note)}. Random seed ${r.seed}; at most ${r.budget} evaluations per method.` : `${L_(r.method_note)}。随机种子 ${r.seed}，每种方法最多评价 ${r.budget} 次。`));
}

// ---------------------------------------------------------------- 代理模型（高斯过程）的示意图
// 一维剖面：过最好点、只让一个参数变化时 GP 的后验均值和 95% 带（纵轴对数）、期望改进 EI（下方小条），
// 灰点是已评价的可行点，越深越靠近这条剖面（其余参数离最好点越近）。
function optSlicePlot(sl, name, ylab) {
  const W = 370, H = 250, L = 62, R = 12, T = 12, B = 64, EH = 22;
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img" });
  const lg = v => Math.log10(Math.max(v, 1e-300));
  const ys = [...sl.lo, ...sl.hi, ...sl.points.map(p => p[1])].filter(v => Number.isFinite(v) && v > 0).map(lg);
  if (!ys.length) return svg;
  const best = lg(sl.best_f);
  let lo = Math.min(...ys), hi = Math.min(Math.max(...ys), best + 1.5);   // 只看最好值附近 1.5 个数量级
  if (hi - lo < 0.05) { hi += 0.05; lo -= 0.05; }
  const x0 = sl.x[0], x1 = sl.x[sl.x.length - 1];
  const X = v => L + (W - L - R) * (v - x0) / (x1 - x0), Y = v => T + (H - T - B) * (1 - (Math.min(Math.max(v, lo), hi) - lo) / (hi - lo));
  optAxes(svg, X, Y, niceTicks(x0, x1, 4), niceTicks(lo, hi, 4, true), { W, H: H - EH - 6, L, R, T, B: B - EH - 6, xlab: "", ylab, logy: true });
  const band = sl.x.map((v, i) => `${i ? "L" : "M"}${X(v).toFixed(1)},${Y(lg(sl.hi[i])).toFixed(1)}`).join("")
    + sl.x.slice().reverse().map((v, k) => { const i = sl.x.length - 1 - k; return `L${X(v).toFixed(1)},${Y(lg(sl.lo[i])).toFixed(1)}`; }).join("") + "Z";
  svg.append(svgEl("path", { d: band, fill: color(0), "fill-opacity": 0.15, stroke: "none" }));
  const dmax = Math.max(1e-9, ...sl.points.map(p => p[2]));
  sl.points.slice().reverse().forEach(p => {
    if (!(p[1] > 0)) return;
    const near = 1 - Math.min(1, p[2] / dmax);
    svg.append(svgEl("circle", { cx: X(p[0]), cy: Y(lg(p[1])), r: 2.4, fill: "#333", "fill-opacity": (0.12 + 0.7 * near).toFixed(2) }));
  });
  svg.append(svgEl("path", { d: sl.x.map((v, i) => `${i ? "L" : "M"}${X(v).toFixed(1)},${Y(lg(sl.mean[i])).toFixed(1)}`).join(""), fill: "none", stroke: color(0), "stroke-width": 1.8 }));
  svg.append(svgEl("line", { x1: X(sl.best_x), x2: X(sl.best_x), y1: T, y2: H - B + 6, stroke: "var(--orange)", "stroke-dasharray": "3 3" }));
  // EI 条：高度按最大值归一化
  const e0 = H - EH - 18, eb = e0 + EH;
  svg.append(svgEl("line", { x1: L, x2: W - R, y1: eb, y2: eb, stroke: "#cfd6d1" }));
  svg.append(svgEl("path", { d: sl.x.map((v, i) => `${i ? "L" : "M"}${X(v).toFixed(1)},${(eb - EH * sl.ei[i]).toFixed(1)}`).join("") + `L${X(x1)},${eb}L${X(x0)},${eb}Z`, fill: "var(--orange)", "fill-opacity": 0.35, stroke: "var(--orange)", "stroke-width": 1 }));
  const te = svgEl("text", { x: L - 5, y: eb - 4, "text-anchor": "end" }); te.textContent = "EI"; svg.append(te);
  const xl = svgEl("text", { x: (L + W - R) / 2, y: H - 2, "text-anchor": "middle", class: "lbl" }); xl.textContent = name; svg.append(xl);
  return svg;
}

// 留一法预测–实测：对数坐标，越靠近对角线说明代理模型越准
function optLooPlot(loo) {
  const W = 300, H = 250, L = 58, R = 12, T = 12, B = 40;
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img" });
  const lg = v => Math.log10(Math.max(v, 1e-300));
  const vals = [...loo.pred, ...loo.actual].filter(v => v > 0).map(lg);
  if (!vals.length) return svg;
  let lo = Math.min(...vals), hi = Math.max(...vals); if (hi - lo < 0.05) { hi += 0.05; lo -= 0.05; }
  const X = v => L + (W - L - R) * (v - lo) / (hi - lo), Y = v => T + (H - T - B) * (1 - (v - lo) / (hi - lo));
  optAxes(svg, X, Y, [], niceTicks(lo, hi, 4, true), { W, H, L, R, T, B, xlab: "实测", ylab: "留一法预测", logy: true });
  niceTicks(lo, hi, 3, true).forEach(v => { const t = svgEl("text", { x: X(v), y: H - B + 14, "text-anchor": "middle" }); t.textContent = optTk(10 ** v); svg.append(t); });
  svg.append(svgEl("line", { x1: X(lo), y1: Y(lo), x2: X(hi), y2: Y(hi), stroke: "#9aa59f", "stroke-dasharray": "4 3" }));
  loo.actual.forEach((a, i) => { if (a > 0 && loo.pred[i] > 0) svg.append(svgEl("circle", { cx: X(lg(a)), cy: Y(lg(loo.pred[i])), r: 2.6, fill: color(0), "fill-opacity": 0.6 })); });
  return svg;
}

function optSurrogateBox(r, runs) {
  const en = isEn();
  const box = el("details", { class: "panel", open: "" });
  box.append(el("summary", {}, el("h3", { style: "display:inline" }, "代理模型（高斯过程）")));
  box.append(el("p", { class: "small" }, "高斯过程（Matérn 5/2 核）用已评价的点预测目标函数（对数尺度）及其不确定性。剖面图：过最好的设计、只让一个参数变化，" +
    "蓝线为后验均值，浅色带为 95% 区间，灰点为已评价的点（越深越靠近这条剖面），橙色虚线为最好的设计，下方橙色条为期望改进 EI（贝叶斯优化下一步会去 EI 最大的地方）。"));
  const yl = r.problem === "economic" ? "每小时费用" : "ARL1";
  const pick = el("select");
  runs.forEach((rw, i) => pick.append(el("option", { value: String(i) }, L_(rw.name))));
  const body = el("div");
  let cur = 0;
  const draw = () => {
    const rw = runs[cur] || runs[0], s = rw.surrogate;
    body.innerHTML = "";
    const row = el("div", { class: "row" });
    s.slices.forEach(sl => row.append(figure(`GP 剖面：${r.names[sl.dim]}（${L_(rw.name)}）`, optSlicePlot(sl, r.names[sl.dim], yl))));
    if (s.loo) row.append(figure(`留一法预测–实测（${L_(rw.name)}）`, optLooPlot(s.loo)));
    body.append(row);
    const f = (v, d = 3) => v === null || v === undefined ? "—" : fmt(v, d);
    body.append(table(["指标", "数值"], [
      ["长度尺度（参数范围缩放到 0–1 后）", (s.length_scales || []).map((v, i) => `${r.names[i]} = ${fmt(v, 3)}`).join(en ? ", " : "，") || "—"],
      ["留一法 R²（对数尺度）", f(s.loo && s.loo.r2_log)], ["留一法 95% 区间覆盖率", f(s.loo && s.loo.coverage95)],
      ["代理模型挑中的点：预测 R²（对数尺度）", f(s.r2_log)], ["不满足约束的评价点数", s.n_infeasible ?? "—"]], { digits: 3 }));
  };
  pick.onchange = () => { cur = +pick.value || 0; draw(); };
  if (runs.length > 1) box.append(labelFor("方法 ", pick), pick);
  box.append(body);
  draw();
  return box;
}

function optShow() {
  const econ = $("optProblem").value === "economic";
  $("optStatBox").classList.toggle("hidden", econ);
  $("optEconBox").classList.toggle("hidden", !econ);
  const ewma = $("optChart").value === "ewma";
  $("optB1Label").textContent = ewma ? "λ 的范围（默认 0.02–1）" : "k 的范围（默认 0–2）";
  $("optB2Label").textContent = ewma ? "L 的范围（默认 1.5–3.8）" : "h 的范围（默认 0.5–12）";
  $("optBudget").max = econ ? 5000 : 1500;
  const ec = $("optEconChart").value;
  $("optLRow").classList.toggle("hidden", ec !== "xbar");
  $("optPRows").classList.toggle("hidden", ec === "xbar");
  $("optP1Label").textContent = ec === "ewma" ? "λ 的范围（默认 0.02–1）" : "k 的范围（默认 0–3）";
  $("optP2Label").textContent = ec === "ewma" ? "L 的范围（默认 1.5–3.8）" : "H 的范围（默认 0.5–12）";
}

function optPair(a, b) { const x = $(a).value, y = $(b).value; return x !== "" && y !== "" ? [+x, +y] : undefined; }

function optRequest() {
  const methods = OPT_METHODS.filter(m => $("optM_" + m).checked);
  const req = { problem: $("optProblem").value, methods, budget: numOpt("optBudget", 400), seed: numOpt("optSeed", 1) };
  if (req.problem === "statistical") {
    Object.assign(req, { chart: $("optChart").value, delta: numReq("optDelta"), arl0: numReq("optArl0") });   // 空框不当成 0
    const dh = numOpt("optDeltaHi", undefined); if (dh !== undefined) req.delta_hi = dh;
    const b1 = optPair("optB1lo", "optB1hi"), b2 = optPair("optB2lo", "optB2hi");
    if (b1) req.bounds1 = b1; if (b2) req.bounds2 = b2;
    if ($("optVerify").checked) req.verify = 2000;
  } else {
    req.params = {};
    OPT_ECON_KEYS.forEach(k => { const v = $("optE_" + k).value; if (v !== "") req.params[k] = +v; });
    req.n_max = numOpt("optNmax", 30);
    req.econ_chart = $("optEconChart").value;
    const hr = optPair("optHlo", "optHhi"), lr = optPair("optLlo", "optLhi");
    if (hr) req.h_range = hr;
    if (req.econ_chart === "xbar") { if (lr) req.L_range = lr; }
    else {
      const p1 = optPair("optP1lo", "optP1hi"), p2 = optPair("optP2lo", "optP2hi");
      if (p1) req.p1_range = p1; if (p2) req.p2_range = p2;
    }
    const mn = numOpt("optMinArl0", undefined); if (mn !== undefined) req.min_arl0 = mn;
    const mx = numOpt("optMaxArl1", undefined); if (mx !== undefined) req.max_arl1 = mx;
  }
  return req;
}

async function optRun() {
  const btn = $("optRun"), msg = $("optMsg");
  let req;
  try { req = optRequest(); } catch (e) { return fail(btn, msg, e); }
  if (!req.methods.length) { msg.className = "msg err"; msg.textContent = "请至少选一种优化方法"; return; }
  busy(btn, msg, req.problem === "statistical" ? "正在优化……每种方法要解几百次马尔可夫链，通常需要几秒到十几秒" : "正在优化……");
  try {
    const r = typeof runJob === "function" ? await runJob("optimize", "/api/optimize", req, msg) : await post("/api/optimize", req);   // 后台任务：有进度、可取消
    renderOpt(r, $("optOut"));
    msg.className = "msg"; msg.textContent = "";
  } catch (e) { fail(btn, msg, e); return; }
  btn.disabled = false;
}

function optInit() {
  if (typeof document === "undefined" || !$("optProblem")) return;
  const grid = $("optEconGrid");
  OPT_ECON_KEYS.forEach(k => {
    const box = el("div");
    box.append(el("label", { for: "optE_" + k }, OPT_ECON_LABEL[k]));
    if (k === "gamma1" || k === "gamma2") {
      const s = el("select", { id: "optE_" + k });
      s.append(el("option", { value: "1" }, "是"), el("option", { value: "0" }, "否"));
      box.append(s);
    } else box.append(el("input", { id: "optE_" + k, type: "number", step: "any", min: "0", value: String(OPT_ECON_DEFAULT[k]) }));
    grid.append(box);
  });
  ["optProblem", "optChart", "optEconChart"].forEach(id => $(id).addEventListener("change", optShow));
  $("optRun").onclick = optRun;
  optShow();
}
// 结果上方“本结果：”写清问题、图种、约束和所用方法（resultstate.js 只写了问题名）。
// 公共模块以后给这个单元换上完整的标题（标 headFull）时，这里就不再覆盖。
function optHead() {
  const en = typeof LANG !== "undefined" && LANG === "en";
  const optText = (id) => { const s = $(id); if (!s) return ""; const o = [...s.options].find(x => x.value === s.value); return o ? o.textContent.trim() : String(s.value || ""); };
  const v = (id) => ($(id) ? String($(id).value || "").trim() : "");
  const parts = [optText("optProblem")];
  if ($("optProblem").value === "statistical") {
    parts.push(optText("optChart"), "δ = " + v("optDelta") + (v("optDeltaHi") ? "–" + v("optDeltaHi") : ""), "ARL₀ ≥ " + v("optArl0"));
  } else {
    parts.push(optText("optEconChart"), (en ? "n ≤ " : "n ≤ ") + v("optNmax"));
    if (v("optMinArl0")) parts.push("ARL₀ ≥ " + v("optMinArl0"));
    if (v("optMaxArl1")) parts.push("ARL₁ ≤ " + v("optMaxArl1"));
  }
  const ms = OPT_METHODS.filter(m => $("optM_" + m) && $("optM_" + m).checked);
  if (ms.length) parts.push((en ? "methods: " : "方法：") + ms.join(en ? ", " : "、"));
  parts.push((en ? "budget " : "预算 ") + v("optBudget"), (en ? "seed " : "种子 ") + v("optSeed"));
  return parts.filter(Boolean).join(" · ");
}
if (typeof ResultState !== "undefined" && Array.isArray(ResultState.UNITS)) {
  const u = ResultState.UNITS.find(x => x.key === "opt");
  if (u && !u.headFull) u.head = optHead;
}
if (typeof document !== "undefined") optInit();
if (typeof module !== "undefined") module.exports = { optRequest };
