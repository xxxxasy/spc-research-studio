"use strict";
// ---------------------------------------------------------------- “可解释报警”页
// 控制图报警以后回答：从什么时候开始、是什么样的变化、哪个变量、像哪类旧故障。
// 计算全部由本机 Python 完成（/api/stats/alarm），这里只负责表单和画图。
// 画图工具沿用 msa.js 的 msaTicks、msaAxes、msaLegend，以及 opt.js 的 optTk。

const AL_METHODS = { auto: "自动（单变量用 Shewhart，多变量用 T²）", shewhart: "Shewhart 单值图",
  ewma: "EWMA 图（λ = 0.2）", cusum: "CUSUM 图（k = 0.5）", t2: "Hotelling T² 图" };
const AL_EPISODE_GAP = 20;   // 与后端一致：相隔不超过 20 个点的报警算同一段


function alFlags(r) {
  const out = [];
  r.stat.forEach((v, i) => { if (Number.isFinite(v) && (v > r.limit || (r.lower != null && v < r.lower))) out.push(i); });
  return out;
}

// 图 1：报警统计量全序列，标出参考数据、分析窗口、变点及其置信范围、报警点
function alStatPlot(r) {
  const W = 760, H = 250, L = 66, R = 20, T = 18, B = 34, n = r.stat.length;
  const fin = r.stat.filter(Number.isFinite);
  // 纵轴最高截在 4 倍控制限（和多图对比页一样）：单个特别大的值不再把控制限附近压扁；超出的点画在顶端
  const top = Math.max(...fin), cap = r.limit > 0 ? 4 * r.limit : Infinity, clipped = top > cap;
  const lo0 = Math.min(0, r.lower ?? 0, ...fin), hi0 = Math.max(r.limit, Math.min(top, cap));
  const pad = (hi0 - lo0 || 1) * 0.05;
  const yt = msaTicks(lo0 - (lo0 < 0 ? pad : 0), hi0 + pad, 4), lo = yt.lo, hi = yt.hi;
  const xt = msaTicks(1, n, 6); xt.ticks = xt.ticks.filter(v => v >= 1 && v <= n);
  const X = i => L + (W - L - R) * (n === 1 ? 0.5 : i / (n - 1)), Y = v => T + (H - T - B) * (1 - (Math.min(v, hi) - lo) / (hi - lo));
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img" });
  msaAxes(svg, v => X(v - 1), Y, yt, { W, H, L, R, T, B, xt, xlab: "行", ylab: { t2: "T²", shewhart: "z", ewma: "EWMA", cusum: "CUSUM" }[r.method] || "" });
  if (typeof Plates !== "undefined") { Plates.zoneRect(svg, L, T, W - L - R, Y(r.limit) - T, "zoneout"); if (Number.isFinite(r.lower)) Plates.zoneRect(svg, L, Y(r.lower), W - L - R, H - B - Y(r.lower), "zoneout"); }
  // 参考数据灰底
  const xr = X(r.ref_rows - 0.5);
  svg.append(svgEl("rect", { x: L, y: T, width: xr - L, height: H - T - B, fill: "#9aa9a0", "fill-opacity": 0.08 }));
  const tr = svgEl("text", { x: L + 4, y: T + 12, class: "lbl", fill: "#6b7a71" }); tr.textContent = "参考数据"; svg.append(tr);
  // 分析窗口
  const xw0 = X(r.window_start - 0.5), xw1 = X(r.alarm + 0.5);
  svg.append(svgEl("rect", { x: xw0, y: T, width: Math.max(1, xw1 - xw0), height: H - T - B, fill: "var(--orange)", "fill-opacity": 0.07 }));
  // 变点置信范围与变点
  const bi = r.best_info || {};
  if (bi.ci_rows) {
    const a = X(bi.ci_rows[0] - 0.5), b = X(bi.ci_rows[1] + 0.5);
    svg.append(svgEl("rect", { x: a, y: T, width: Math.max(2, b - a), height: H - T - B, fill: "var(--accent)", "fill-opacity": 0.18 }));
  }
  if (bi.change_row != null && r.best !== "outlier") {
    svg.append(svgEl("line", { x1: X(bi.change_row), x2: X(bi.change_row), y1: T, y2: H - B, stroke: "var(--accent)", "stroke-width": 1.4 }));
    const t = svgEl("text", { x: X(bi.change_row) - 4, y: T + 12, "text-anchor": "end", class: "lbl", fill: "var(--accent)" });
    t.textContent = `变点 ${bi.change_label}`; svg.append(t);
  }
  // 统计量
  let d = "", open = false;
  r.stat.forEach((v, i) => { if (!Number.isFinite(v)) { open = false; return; } d += `${open ? "L" : "M"}${X(i).toFixed(1)},${Y(v).toFixed(1)}`; open = true; });
  svg.append(svgEl("path", { d, fill: "none", stroke: color(0), "stroke-width": 0.9, "stroke-linejoin": "round" }));
  [[r.limit, "UCL"], [r.lower, "LCL"]].forEach(([v, nm]) => {
    if (v == null) return;
    svg.append(svgEl("line", { x1: L, x2: W - R, y1: Y(v), y2: Y(v), stroke: "var(--bad)", "stroke-dasharray": "6 3", "stroke-width": 1.2 }));
    const t = svgEl("text", { x: L + 4, y: Y(v) + (nm === "LCL" ? 12 : -4), class: "lbl", fill: "var(--bad)" });
    t.textContent = `${nm} = ${optTk(v)}`; svg.append(t);
  });
  alFlags(r).forEach(i => { if (i !== r.alarm) svg.append(svgEl("circle", { cx: X(i), cy: Y(r.stat[i]), r: 2, fill: "var(--bad)", "fill-opacity": 0.55 })); });
  const ya = Y(r.stat[r.alarm]);
  svg.append(svgEl("circle", { cx: X(r.alarm), cy: ya, r: 5, fill: "none", stroke: "var(--bad)", "stroke-width": 2 }));
  const right = X(r.alarm) > W - R - 90;
  const ta = svgEl("text", { x: X(r.alarm) + (right ? -8 : 8), y: Math.max(T + 26, ya - 8), "text-anchor": right ? "end" : "start", class: "lbl", fill: "var(--bad)" }); ta.textContent = `报警 ${r.alarm_label}`; svg.append(ta);
  if (clipped) {
    const tc = svgEl("text", { x: W - R - 4, y: T + 12, "text-anchor": "end", class: "lbl", fill: "#6b7a71" });
    tc.textContent = isEn() ? `axis cut at 4 × limit; highest value ${optTk(top)} drawn at the top` : `纵轴截在 4 倍控制限，最大值 ${optTk(top)} 画在顶端`;
    svg.append(tc);
  }
  return svg;
}

// 图 2：分析窗口内各变量（以参考标准差为单位）和拟合的变化路径
function alWindowPlot(r, idx) {
  const W = 760, H = 260, L = 66, R = 20, T = 14, B = 34, m = r.window, s0 = r.window_start;
  const vals = idx.flatMap(j => r.window_z[j].concat(r.window_fit[j]));
  const lo0 = Math.min(-3, ...vals), hi0 = Math.max(3, ...vals);
  const yt = msaTicks(lo0, hi0, 5), lo = yt.lo, hi = yt.hi;
  const xt = msaTicks(s0 + 1, s0 + m, 6); xt.ticks = xt.ticks.filter(v => v >= s0 + 1 && v <= s0 + m);
  const X = i => L + (W - L - R) * (m === 1 ? 0.5 : (i - s0) / (m - 1)), Y = v => T + (H - T - B) * (1 - (v - lo) / (hi - lo));
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img" });
  msaAxes(svg, v => X(v - 1), Y, yt, { W, H, L, R, T, B, xt, xlab: "行", ylab: "偏离（σ）" });
  [-3, 0, 3].forEach(v => svg.append(svgEl("line", { x1: L, x2: W - R, y1: Y(v), y2: Y(v), stroke: v ? "#c9d3cc" : "#9aa9a0", "stroke-dasharray": v ? "3 3" : "" })));
  const bi = r.best_info || {};
  if (bi.change_row != null && r.best !== "outlier") {
    svg.append(svgEl("line", { x1: X(bi.change_row), x2: X(bi.change_row), y1: T, y2: H - B, stroke: "var(--accent)", "stroke-width": 1.4 }));
    const t = svgEl("text", { x: X(bi.change_row) + 4, y: T + 12, class: "lbl", fill: "var(--accent)" }); t.textContent = `变点 ${bi.change_label}`; svg.append(t);
  }
  idx.forEach((j, c) => {
    const z = r.window_z[j], f = r.window_fit[j];
    svg.append(svgEl("path", { d: z.map((v, i) => `${i ? "L" : "M"}${X(s0 + i).toFixed(1)},${Y(v).toFixed(1)}`).join(""), fill: "none", stroke: color(c), "stroke-width": 0.9, "stroke-opacity": 0.55 }));
    svg.append(svgEl("path", { d: f.map((v, i) => `${i ? "L" : "M"}${X(s0 + i).toFixed(1)},${Y(v).toFixed(1)}`).join(""), fill: "none", stroke: color(c), "stroke-width": 2.2 }));
  });
  return svg;
}

// 图 3：变点之后各变量的平均偏移（σ），误差线为 ±2/√n
function alShiftPlot(r) {
  const sh = r.shift, p = r.names.length, n = Math.max(1, sh.n_after), e = 2 / Math.sqrt(n);
  const W = 760, L = 150, R = 60, T = 10, rowH = 22, H = T + p * rowH + 30;
  const m = Math.max(1, ...sh.delta_sd.map(v => Math.abs(v) + e)) * 1.05;
  const xt = msaTicks(-m, m, 6), lo = xt.lo, hi = xt.hi;
  const X = v => L + (W - L - R) * (v - lo) / (hi - lo);
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img" });
  svg.append(svgEl("rect", { x: L, y: T, width: W - L - R, height: H - T - 26, fill: "#fff", stroke: "#dfe5e0" }));
  xt.ticks.forEach(v => {
    svg.append(svgEl("line", { x1: X(v), x2: X(v), y1: T, y2: H - 26, stroke: v === 0 ? "#9aa9a0" : "#eef2ef" }));
    const t = svgEl("text", { x: X(v), y: H - 12, "text-anchor": "middle" }); t.textContent = xt.f(v) + "σ"; svg.append(t);
  });
  const lead = new Set(r.lead || []), rb = new Set(r.relation_broken || []);
  r.names.forEach((nm, j) => {
    const y = T + j * rowH + 5, v = sh.delta_sd[j];
    const t = svgEl("text", { x: L - 6, y: y + 11, "text-anchor": "end" }); t.textContent = nm + (rb.has(nm) ? " ⚠" : ""); svg.append(t);
    const c = lead.has(nm) ? "var(--bad)" : color(0);
    svg.append(svgEl("rect", { x: Math.min(X(0), X(v)), y, width: Math.max(0.8, Math.abs(X(v) - X(0))), height: 12, fill: c, "fill-opacity": 0.8 }));
    svg.append(svgEl("line", { x1: X(v - e), x2: X(v + e), y1: y + 6, y2: y + 6, stroke: "#334", "stroke-width": 1 }));
    const vt = svgEl("text", { x: v >= 0 ? X(v + e) + 4 : X(v - e) - 4, y: y + 11, "text-anchor": v >= 0 ? "start" : "end" });
    vt.textContent = (v > 0 ? "+" : "") + optTk(v); svg.append(vt);
  });
  return svg;
}

// 图 4：最可能的变化模型的剖面对数似然（越高越像变点），阴影是近似 95% 置信范围；单点异常或无变化时画阶跃模型的
function alProfileModel(r) {
  return (r.best_profile && r.best_profile.length) ? r.best : "step";
}
function alProfilePlot(r) {
  const mk = alProfileModel(r), g = (mk === r.best ? r.best_profile : r.step_profile).map(v => v ?? NaN), s0 = r.window_start, k = g.length;
  if (!k) return null;
  const W = 760, H = 210, L = 66, R = 20, T = 14, B = 34;
  const fin = g.filter(Number.isFinite), gmax = Math.max(...fin);
  const yt = msaTicks(Math.min(0, ...fin), gmax * 1.08 + 1e-9, 4), lo = yt.lo, hi = yt.hi;
  const xt = msaTicks(s0 + 1, s0 + k, 6); xt.ticks = xt.ticks.filter(v => v >= s0 + 1 && v <= s0 + k);
  const X = i => L + (W - L - R) * (k === 1 ? 0.5 : (i - s0) / (k - 1)), Y = v => T + (H - T - B) * (1 - (v - lo) / (hi - lo));
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img" });
  msaAxes(svg, v => X(v - 1), Y, yt, { W, H, L, R, T, B, xt, xlab: "假设的变点（行）", ylab: "似然增益" });
  const st = (r.models || []).find(m => m.model === mk);
  if (st && st.ci_rows) {
    const a = X(st.ci_rows[0]) - 1, b = X(st.ci_rows[1]) + 1;
    svg.append(svgEl("rect", { x: a, y: T, width: Math.max(2, b - a), height: H - T - B, fill: "var(--accent)", "fill-opacity": 0.18 }));
  }
  const thr = gmax - 1.92;
  svg.append(svgEl("line", { x1: L, x2: W - R, y1: Y(thr), y2: Y(thr), stroke: "#9aa9a0", "stroke-dasharray": "4 3" }));
  const tt = svgEl("text", { x: L + 4, y: Y(thr) - 4, class: "lbl", fill: "#6b7a71" }); tt.textContent = "最大值 − 1.92（95% 置信范围的门槛）"; svg.append(tt);
  let d = "", open = false;
  g.forEach((v, i) => { if (!Number.isFinite(v)) { open = false; return; } d += `${open ? "L" : "M"}${X(s0 + i).toFixed(1)},${Y(v).toFixed(1)}`; open = true; });
  svg.append(svgEl("path", { d, fill: "none", stroke: color(0), "stroke-width": 1.5 }));
  return svg;
}

function renderAlarm(r, out) {
  const en = isEn();
  out.innerHTML = "";
  const bi = r.best_info || {};
  out.append(el("h2", {}, en ? `Explaining the alarm at row ${r.alarm_label}` : `第 ${r.alarm_label} 行报警的解释`));
  out.append(msaLegend([["报警统计量", color(0)], ["控制限", "var(--bad)"], ["变点与置信范围", "var(--accent)"], ["分析窗口", "var(--orange)"]]));
  out.append(figure(`${AL_METHODS[r.method] || r.method}与报警`, alStatPlot(r)));
  out.append(insightBlock(r.interpretation, "alarm", r));
  // 窗口图：最多画 6 个偏移最大的变量
  const idx = r.names.map((_, j) => j).sort((a, b) => Math.abs(r.shift.delta_sd[b]) - Math.abs(r.shift.delta_sd[a])).slice(0, 6);
  out.append(figure("报警前的窗口：细线为数据，粗线为拟合的变化（以参考标准差 σ 计）", alWindowPlot(r, idx)));
  out.append(msaLegend(idx.map((j, c) => [r.names[j], color(c)])));
  if (r.names.length > idx.length) out.append(el("p", { class: "small" }, `只画了偏移最大的 ${idx.length} 个变量。`));
  out.append(figure(`变点之后各变量的平均偏移（变点 ${r.shift.change_label}，之后 ${r.shift.n_after} 个点；红色为 MYT 显著的变量，⚠ 为关系被破坏）`, alShiftPlot(r)));
  const pf = alProfilePlot(r);
  if (pf) { const pm = r.models.find(m => m.model === alProfileModel(r)); out.append(figure(`变点在哪里：${pm ? pm.name : "均值阶跃"}模型的剖面对数似然`, pf)); }
  // 表：变化模型
  out.append(el("h3", {}, "几种变化模型的比较（校准准则越小越好，证据份额按校准准则算）"));
  out.append(table(["模型", "变点（行）", "近似 95% 范围", "参数个数", "对数似然增益", "AIC", "校准准则", "证据份额"], r.models.map(m => [
    en ? m.name_en : m.name, m.change_label ?? "—", m.ci_labels ? `${m.ci_labels[0]}–${m.ci_labels[1]}` : "—",
    m.k, m.loglik_gain, m.aic, m.crit ?? m.aic, msaPct(m.weight)]), { digits: 3 }));
  if (r.selection) out.append(el("p", { class: "small" }, `变点位置是在窗口里挑出来的，只按 AIC 比会把在控数据也说成“有变化”。校准准则 = AIC + 2 × ${fmt(r.selection.extra_penalty, 2)}（“无变化”不加），额外罚项由在控数据模拟得到，使在控时误判为有变化的概率为 ${fmt(100 * r.selection.alpha, 0)}%；考虑这种挑选后，“有变化”对“无变化”的 p = ${fmt(r.selection.p_any_change, 3)}。`));
  const info = [["报警方法", AL_METHODS[r.method] || r.method], ["报警行", r.alarm_label + (r.alarm_auto ? "（自动找到）" : "（指定）")],
    ["分析窗口", `${r.window_start + 1}–${r.alarm + 1}（${r.window} 个点）`], ["参考数据行数", r.ref_rows], ["之后的报警次数", r.n_alarms]];
  if (bi.delay != null) info.push(["报警延迟（点）", bi.delay]);
  if (bi.sd_ratio != null) info.push(["波动倍数", bi.sd_ratio]);
  out.append(el("h3", {}, "报警与窗口"), table(["项目", "数值"], info, { digits: 4 }));
  if (r.calibration) {
    // 各方法校准到同一个 ARL0（审计第 18 条）：显示每种方法的参数和按显示参数算出的 ARL0
    const cb = el("div");
    cb.append(el("h3", {}, en ? `Control limits calibrated to ARL0 = ${fmt(r.calibration.target, 1)}` : `控制限校准（共同目标 ARL0 = ${fmt(r.calibration.target, 1)}）`));
    cb.append(table(["方法", "参数", "ARL0", "计算方法", "本次使用"], r.calibration.rows.map(c => [en ? c.name_en : c.name, c.params,
      c.arl0, (en ? c.how_en : c.how) + (c.rel_err ? `（相对误差约 ${fmt(100 * c.rel_err, 3)}%）` : ""), c.used ? "是" : ""]), { digits: 2 }));
    cb.append(el("p", { class: "small" }, en ? r.calibration.note.en : r.calibration.note.zh));
    out.append(cb);
    if (typeof makeCollapsible === "function") makeCollapsible(cb);
  }
  // MYT
  if (r.p > 1) {
    out.append(el("h3", {}, "哪个变量：MYT 分解（变点之后的平均偏移）"));
    out.append(el("p", { class: "small" }, `无条件项看变量单独偏了多少，条件项看在其余变量已知时它还“多出来”多少。临界值 ${optTk(r.myt_crit)}（变点是挑出来的，按同样流程模拟在控数据得到的 99% 分位数；不校正时 χ²₁(0.99) = ${optTk(r.myt_crit_naive)}）。条件项显著而无条件项不显著，说明变量之间的关系被破坏。`));
    out.append(table(["变量", "参考均值", "变点后均值", "偏移（σ）", "z", "无条件项", "条件项", "判断"], r.myt.map((m, j) => [
      m.var, r.mu0[j], r.shift.mean_after[j], r.shift.delta_sd[j], r.shift.z[j], m.uncond, m.cond,
      m.cond_sig && !m.uncond_sig ? "关系被破坏" : m.uncond_sig || m.cond_sig ? "显著偏移" : "—"]), { digits: 4 }));
  } else {
    out.append(el("h3", {}, "变点之后的偏移"), table(["变量", "参考均值", "参考标准差", "变点后均值", "偏移（σ）", "z"],
      [[r.names[0], r.mu0[0], r.sd0[0], r.shift.mean_after[0], r.shift.delta_sd[0], r.shift.z[0]]], { digits: 4 }));
  }
  // 相似的历史故障
  if (r.similar) {
    out.append(el("h3", {}, en ? "Similar past faults" : `像哪类旧故障（标签列「${r.label_column}」，共 ${r.n_cases} 段记录）`));
    if (r.similar.length) {
      out.append(el("p", { class: "small" }, r.p > 1 ? "相似度是这次偏移方向与每段历史故障平均偏移方向的余弦，1 表示方向完全一样。只是提示，不能代替排查。"
        : "单变量时相似度 = 方向是否相同 × 大小之比，1 表示偏移方向和大小都一样。只是提示，不能代替排查。"));
      out.append(table(["历史故障", "所在行", "相似度", ...r.names.map(n => `${n} 偏移（σ）`)], r.similar.map(s => [
        s.label, `${s.row_labels[0]}–${s.row_labels[1]}`, s.similarity, ...s.shift_sd]), { digits: 3 }));
    } else out.append(el("p", { class: "small" }, "标签列里没有可比对的历史故障段（需要连续至少 3 行相同的非正常标签）。"));
  }
  [r.similar_check, r.similar_check_groups].forEach(sc => { const b = alSelfCheckTable(sc, en); if (b) out.append(b); });
  // 解释下一次报警
  const next = alNextAfter(r);
  if (next && out.id === "alOut") {
    const b = el("button", {}, `解释下一次报警（从第 ${next} 行起找）`);
    b.onclick = () => { $("alAfter").value = next; $("alAlarm").value = ""; alRun(); };
    out.append(el("div", { class: "actions" }, b));
  }
}

// 跳过当前这段报警（相隔不超过 20 个点的报警算一段），返回下一段开始搜索的行号（从 1 数）
function alNextAfter(r) {
  const flags = alFlags(r).filter(i => i > r.alarm);
  let end = r.alarm;
  for (const i of flags) { if (i - end <= AL_EPISODE_GAP) end = i; else return end + 2; }
  return null;
}

function alRequest() {
  const cols = [...$("alCols").selectedOptions].map(o => o.value);
  const req = { dataset: $("alDs").value, columns: cols, ref_rows: numReq("alRef"), method: $("alMethod").value,
    arl0: numOpt("alArl0", alDefaultArl0(cols.length)), window: numReq("alWindow") };   // 空框不当成 0：报“请填写 xx”
  if ($("alAlarm").value) req.alarm = +$("alAlarm").value;
  else if ($("alAfter").value) req.after = +$("alAfter").value;
  if ($("alLabel").value) req.label = $("alLabel").value;
  alSimOpts(req);
  return req;
}

// 旧故障比对的自检和机理大类（G3）：接口 explain_alarm 的 similar_check、label_groups
function alSimOpts(req) {
  const en = typeof LANG !== "undefined" && LANG === "en";
  const chk = $("alSimCheck"), ta = $("alGroups");
  const text = ta ? ta.value.trim() : "";
  if (!req.label) {
    if ((chk && chk.checked) || text) { const e = new Error(en ? "The self-check and mechanism groups need a fault-log column: choose one first." : "旧故障自检和机理大类要用历史故障记录列：请先选这一列。"); e.field = "alLabel"; throw e; }
    return;
  }
  if (chk && chk.checked) req.similar_check = true;
  if (text) {
    const groups = {};
    text.split(/\n+/).forEach((line, i) => {
      const s = line.trim(); if (!s) return;
      const m = s.match(/^(.+?)\s*[=＝:：]\s*(.+)$/);
      if (!m) { const e = new Error(en ? `Mechanism groups, line ${i + 1}: write it as “label = group”.` : `机理大类第 ${i + 1} 行：请写成“标签 = 大类”。`); e.field = "alGroups"; throw e; }
      groups[m[1].trim()] = m[2].trim();
    });
    req.label_groups = groups;
  }
}

function alSelfCheckTable(sc, en) {
  if (!sc) return null;
  const lv = sc.level === "group" ? (en ? "mechanism group" : "机理大类") : (en ? "label" : "标签");
  const box = el("div");
  box.append(el("h3", {}, en ? `Self-check on past faults (${lv} level, leave one out)` : `旧故障自检（按${lv}，留一法）`));
  if (!sc.checked) {
    box.append(el("p", { class: "small" }, en ? `Not checked: ${sc.n_cases} recorded segments, need at least 2 segments with 2 different ${lv}s.` : `没有做自检：只有 ${sc.n_cases} 段记录，至少要 2 段、2 种不同的${lv}。`));
    return box;
  }
  const pc = v => v == null ? "—" : (100 * v).toFixed(1) + "%";
  box.append(el("p", { class: "small" }, en
    ? `Each recorded segment was treated as a new alarm and matched against the others: ${sc.correct} of ${sc.n_cases} right (${pc(sc.accuracy)}); always guessing the most common ${lv} “${sc.majority_label}” gets ${sc.majority_correct} (${pc(sc.majority_accuracy)}); paired sign test p = ${sc.p_vs_majority}.`
    : `每段旧故障都当作一次新报警，用其余各段去判：${sc.n_cases} 段判对 ${sc.correct} 段（${pc(sc.accuracy)}）；总猜最常见的${lv}「${sc.majority_label}」能对 ${sc.majority_correct} 段（${pc(sc.majority_accuracy)}）；配对符号检验 p = ${sc.p_vs_majority}。`));
  const per = sc.per_label || {};
  box.append(table([en ? (sc.level === "group" ? "Group" : "Label") : lv, en ? "Segments" : "段数", en ? "Right" : "判对"],
    Object.keys(per).map(k => [k, per[k].n, per[k].correct])));
  return box;
}

async function alRun() {
  const btn = $("alRun"), msg = $("alMsg");
  if (needData("alDs", btn, msg)) return;
  busy(btn, msg, "正在计算……");
  try {
    const req = alRequest();
    alCheckColumns(req);
    const r = await post("/api/stats/alarm", req);
    renderAlarm(r, $("alOut"));
    msg.className = "msg"; msg.textContent = "";
  } catch (e) { fail(btn, msg, e); return; }
  btn.disabled = false;
}

// 计算前检查：没选监控变量、或故障记录列同时被选成了监控变量（那样报警会被“解释”成故障记录本身）
function alCheckColumns(req) {
  const en = typeof LANG !== "undefined" && LANG === "en";
  const err = (t, f) => { const e = new Error(t); e.field = f; return e; };
  if (!req.columns.length) throw err(en ? "Choose at least one variable to monitor." : "请至少选一个监控变量。", "Cols");
  if (req.label && req.columns.includes(req.label))
    throw err(en ? `The fault-log column ${req.label} is also selected as a monitored variable; remove it from the variables or choose another fault-log column.`
      : `故障记录列 ${req.label} 同时被选成了监控变量，请从变量里去掉它，或换一个故障记录列。`, "Label");
}
function alPick(ds) {
  columnSelect($("alCols"), ds, { multiple: true });
  columnSelect($("alLabel"), ds, { kind: "all", allowNone: true, noneText: "（没有故障记录）" });
  if (!ds) return;
  const pickMany = cs => [...$("alCols").options].forEach(o => { o.selected = cs.includes(o.value); });
  if (/历史故障/.test(ds.name)) {
    pickMany(["temperature", "pressure", "flow", "purity"]);
    $("alLabel").value = "fault_log"; $("alRef").value = 300; $("alAfter").value = 1301; $("alAlarm").value = "";
  } else if (/三变量/.test(ds.name)) {
    pickMany(["temperature", "pressure", "flow"]);
    if (ds.columns.includes("fault")) $("alLabel").value = "fault";
    $("alRef").value = 600; $("alAfter").value = ""; $("alAlarm").value = "";
  } else if (![...$("alCols").selectedOptions].length) {
    // 默认只选测量列（不选序号 / 时间 / 故障记录列），最多 4 个；用户已经选好的列（数据集列表刷新时）不动
    pickMany(ds.numeric.filter(c => ["measure", "count"].includes(colRole(ds, c))).slice(0, 4));
  }
  alMethodHint();
  alSyncArl0();
}

// 在控 ARL0 默认：单变量 370，多变量 200（与模拟页一致）。用户自己改过就不再自动切换。
function alDefaultArl0(k) { return k > 1 ? 200 : 370; }
function alSyncArl0() {
  const box = $("alArl0");
  if (!box || box.dataset.userSet === "1") return;
  box.value = alDefaultArl0([...$("alCols").selectedOptions].length);
}

function alMethodHint() {
  const k = [...$("alCols").selectedOptions].length, m = $("alMethod").value;
  $("alHelp").textContent = k > 1 && ["shewhart", "ewma", "cusum"].includes(m) ? "Shewhart、EWMA、CUSUM 只用于单变量；选了多个变量请用 T² 或“自动”。" : "";
}

function alInit() {
  if (typeof document === "undefined" || !$("alDs")) return;
  datasetSelect($("alDs"), alPick);
  $("alMethod").addEventListener("change", alMethodHint);
  $("alCols").addEventListener("change", alMethodHint);
  $("alCols").addEventListener("change", alSyncArl0);
  $("alArl0").addEventListener("input", () => { $("alArl0").dataset.userSet = "1"; });
  $("alAlarm").addEventListener("input", () => { if ($("alAlarm").value) $("alAfter").value = ""; });
  $("alRun").onclick = alRun;
  document.addEventListener("pageshown", e => {
    if (e.detail.name !== "alarm" || !e.detail.first || $("alDs").dataset.picked) return;
    const d = DATASETS.find(x => /历史故障/.test(x.name));
    if (d) { $("alDs").value = d.id; $("alDs").dispatchEvent(new Event("change", { bubbles: true })); }
  });
}
if (typeof document !== "undefined") alInit();
if (typeof module !== "undefined") module.exports = { alDefaultArl0, alRequest, alStatPlot, alWindowPlot, alShiftPlot, alProfilePlot, alNextAfter };
