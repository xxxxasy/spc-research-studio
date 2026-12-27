"use strict";
// 多图对比与故障定位页：蒙特卡洛（用“单条路径与 ARL”页的设置）或带故障标签的数据集。计算在 /api/compare。

let cmpDsCur = null, cmpLast = null, cmpReq = null;
const cmpShow = (id, on) => $(id).classList.toggle("hidden", !on);
const cmpEn = () => typeof LANG !== "undefined" && LANG === "en";

function cmpSync() {
  const lab = $("cmpMode").value === "labeled";
  cmpShow("cmpSimBox", !lab); cmpShow("cmpLabBox", lab);
  cmpShow("cmpLocBox", !lab && (+$("dim").value > 1 || (typeof cmpCsOn === "function" && cmpCsOn())));
  const b = base(), f = faultBase();   // 只显示摘要：不 strict，空框不报错
  const title = c => { const m = (typeof METHODS !== "undefined" ? METHODS : []).find(q => q.key === c.method); return m ? pickLang(m, "title") : c.method; };
  const names = b.charts.map(c => c.type === "library" ? title(c) : (c.type === "ewma" ? `EWMA λ=${c.lam ?? c.lambda}` : c.type === "cusum" ? `CUSUM k=${c.k}` : "Shewhart"));
  $("cmpCharts").textContent = lab
    ? `参与对比的控制图（来自“单条路径与 ARL”页）：${names.join("、") || "（没有）"}。多列数据请在“单条路径与 ARL”页把变量个数设为所选列数，并选多元控制图。`
    : `参与对比的控制图（在上方“过程、故障与控制图”面板里可直接修改）：${names.join("、") || "（没有）"}；过程：${+$("dim").value > 1 ? $("dim").value + " 维" : "单变量"}，故障类型：${$("ftype").selectedOptions[0]?.textContent || f.type}，目标 ARL₀ = ${b.target_arl0}。`;
}

function cmpFillCols(ds) {
  cmpDsCur = ds;
  columnSelect($("cmpCols"), ds, { multiple: true, role: "measure" });
  // 故障标签列：按列角色只自动挑“标签”列；没有像标签的列时留空让用户选（以前默认第一列，常是时间/序号）
  columnSelect($("cmpLabel"), ds, { kind: "all", role: "label" });
  columnSelect($("cmpCause"), ds, { kind: "all", allowNone: true });
  if (ds) {
    const lab = [...$("cmpLabel").options].find(o => o.value && /label|fault|故障|状态|state|class|y$/i.test(o.value));
    if (lab && !$("cmpLabel")._userCol) $("cmpLabel").value = lab.value;
    const cause = [...$("cmpCause").options].find(o => /cause|原因|故障变量|root/i.test(o.value));
    if (cause) $("cmpCause").value = cause.value;
    const skip = new Set([$("cmpLabel").value, $("cmpCause").value]);
    // 监控列自动全选：只选“测量”角色的列（不选编号、时间、日期、分组、标签列），并排除标签列和故障变量列
    const picked = [...$("cmpCols").options].filter(o => !skip.has(o.value) && ["measure", "count"].includes(colRole(ds, o.value)));
    if (picked.length && picked.length <= (typeof CMP_MAX_COLS !== "undefined" ? CMP_MAX_COLS : 20) && ![...$("cmpCols").selectedOptions].length)
      picked.forEach(o => { o.selected = true; });
  }
  // 程序自动选列不会触发 change：在这里按选中的列数同步目标 ARL₀（g3-03）
  cmpSyncTarget();
  if (typeof cmpOptsSync === "function") cmpOptsSync(ds);   // 慢漂移补偿的列、参考数据（cmpopts.js）
  if (typeof cmpScaleNote === "function") cmpScaleNote();   // 规模较大时提示大约要算多久（cmpscale.js）
}

// 带标签数据的目标 ARL₀ 默认值：只监控一列时 370，多列（多元）时 200；手动改过就不再自动换
function cmpSyncTarget() {
  const t = $("cmpTarget");
  if (!t || t.dataset.touched) return;
  const n = [...$("cmpCols").selectedOptions].length;
  if (n) t.value = n > 1 ? 200 : 370;
}

function cmpRequest() {
  if ($("cmpMode").value === "labeled") {
    const cols = [...$("cmpCols").selectedOptions].map(o => o.value);
    const b = base(true);
    const req = { mode: "labeled", dataset: cmpDsCur && cmpDsCur.id, columns: cols, label: $("cmpLabel").value,
                  calibration: $("cmpCalib").value, target_arl0: numReq("cmpTarget"), charts: b.charts, seed: b.seed };
    if ($("cmpNormal").value.trim()) req.normal = $("cmpNormal").value.trim();
    const p1 = numOpt("cmpPhase1", undefined); if (p1 !== undefined) req.phase1 = p1;
    if ($("cmpCause").value) req.cause_column = $("cmpCause").value;
    const bad = (text, field) => { const e = new Error(tr(text)); e.field = field; throw e; };
    if (!req.label) bad("请选择故障标签列", "cmpLabel");
    if (!cols.length) bad("请至少选一个监控列", "cmpCols");
    if (cols.includes(req.label)) bad("故障标签列也在监控列里：同一列不能既当标签又当监控变量。请在监控列里取消它。", "cmpCols");
    if (req.cause_column && cols.includes(req.cause_column)) bad("故障变量列也在监控列里：请在监控列里取消它。", "cmpCols");
    if (req.cause_column && req.cause_column === req.label) bad("故障变量列和故障标签列选了同一列：请另选一列。", "cmpCause");
    if (typeof cmpLabeledOpts === "function") cmpLabeledOpts(req);   // 块长、样本外参考数据、慢漂移补偿、重新开始（cmpopts.js）
    return req;
  }
  const deltas = $("cmpDeltas").value.split(/[,，\s]+/).filter(Boolean).map(Number);
  if (!deltas.length || deltas.some(isNaN)) { const e = new Error(tr("偏移量请用逗号分隔的数字")); e.field = "cmpDeltas"; throw e; }
  if (typeof cmpCausalRequest === "function") { const cq = cmpCausalRequest(deltas); if (cq) return cq; }   // 因果模型作为过程（cmpopts.js）
  const f = faultBase(true); if (f.type === "none") f.type = "mean_shift"; f.deltas = deltas;
  const [n_cal, n_val, n_oc] = { fast: [2000, 2000, 1000], ...SIZES }[$("cmpPrec").value];
  return { mode: "simulation", ...base(true), fault: f, n_cal, n_val, n_oc, window: numReq("cmpWindow"),
           n_loc: numReq("cmpNLoc"), loc_method: $("cmpLocMethod").value };
}

// ---------------------------------------------------------------- 图
// 误差线为 ±2 倍蒙特卡洛标准误（ARL₁ 用 mcse，CED 用 ced_mcse）；画法在 plates.js 的 curves（FigStyle.errorBar 带端帽）
function arlCurve(r, at) {
  const key = r.metric, sek = key === "ced" ? "ced_mcse" : "mcse";
  return Plates.curves(r.results.map(x => ({ name: chartName(x), pts: x.oc.map(o => [o.delta, o[key], o[sek]]) })),
    { at, yTitle: (key === "ced" ? tr("条件检测延迟 CED（点，对数刻度）") : tr("ARL₁（点，对数刻度）")), xTitle: tr("偏移量 δ（σ）") });
}

function statPlot(s, r, i) {
  const W = 760, H = 150, L = 46, R = 56, T = 8, B = 20, n = s.stat.length, stride = s.stride;
  const fin = s.stat.filter(Number.isFinite);
  let hi = Math.max(s.h * 1.15, Math.min(Math.max(...fin), s.h * 4)), lo = Math.min(0, ...fin);
  const X = k => L + (W - L - R) * (n <= 1 ? 0 : k / (n - 1)), Y = v => T + (H - T - B) * (1 - (Math.min(v, hi) - lo) / (hi - lo || 1));
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img" });
  svg.append(svgEl("rect", { x: L, y: T, width: W - L - R, height: H - T - B, fill: "#fff", stroke: "#dfe5e0" }));
  const toK = row => (row - 1) / stride;   // 原始行号 → 画图下标
  r.segments.forEach(([a, b]) => svg.append(svgEl("rect", { x: X(toK(a)), y: T, width: Math.max(1.5, X(toK(b)) - X(toK(a))), height: H - T - B, fill: "var(--orange)", "fill-opacity": 0.14 })));
  const p1 = X(toK(r.phase1 + 0.5));
  svg.append(svgEl("line", { x1: p1, x2: p1, y1: T, y2: H - B, stroke: "var(--green)", "stroke-dasharray": "3 3" }));
  svg.append(svgEl("path", { d: s.stat.map((v, k) => `${k ? "L" : "M"}${X(k).toFixed(1)},${Y(Number.isFinite(v) ? v : hi).toFixed(1)}`).join(""), fill: "none", stroke: color(i), "stroke-width": 1 }));
  svg.append(svgEl("line", { x1: L, x2: W - R, y1: Y(s.h), y2: Y(s.h), stroke: "var(--bad)", "stroke-dasharray": "6 3" }));
  const t = svgEl("text", { x: W - R + 4, y: Y(s.h) + 4, class: "lbl", fill: "var(--bad)" }); t.textContent = `h=${fmt(s.h, 3)}`; svg.append(t);
  // 报警点最多画 600 个：多于 600 个时在整段上等间隔取（以前只画前 600 个，后面的报警看不到）
  const al = s.alarms.length > 600 ? s.alarms.filter((_, k) => k % Math.ceil(s.alarms.length / 600) === 0) : s.alarms;
  al.forEach(a => svg.append(svgEl("circle", { cx: X(a / stride), cy: Y(s.h) , r: 1.8, fill: "var(--bad)" })));
  [0, 0.25, 0.5, 0.75, 1].forEach(f => { const k = Math.round(f * (n - 1)); const tt = svgEl("text", { x: X(k), y: H - 5, "text-anchor": "middle" }); tt.textContent = k * stride + 1; svg.append(tt); });
  return svg;
}

// ---------------------------------------------------------------- 结果
const pm = (v, se, d = 3) => v === null || v === undefined ? "—" : (se ? `${fmt(v, d)} ± ${fmt(se, 2)}` : fmt(v, d));
// 很小的正比例（显示出来会是 0.0%）改为 2 位有效数字，例如 Wilson 下限 0.0401% 不再显示成 0.0%
const pct = v => {
  if (v === null || v === undefined || !Number.isFinite(+v)) return "—";
  const x = 100 * v;
  if (x > 0 && x < 0.05) return x < 1e-4 ? "< 0.0001%" : x.toPrecision(2) + "%";
  return x.toFixed(1) + "%";
};

function cmpFailed(r, out) {
  if (!r.failed || !r.failed.length) return;
  const box = el("div", { class: "msg err" }); box.append(el("b", {}, "以下控制图没有结果（其余图照常比较）："));
  const ul = el("ul", { class: "small" }); r.failed.forEach(f => ul.append(el("li", {}, `${chartName(f)}：${f.error}`))); box.append(ul); out.append(box);
}
const ciPct = c => c ? `（${pct(c[0])}–${pct(c[1])}）` : "";
const ciNum = c => c ? `（${fmt(c[0], 2)}–${fmt(c[1], 2)}）` : "";

function renderSim(r, out) {
  const key = r.metric, K = key === "ced" ? "CED" : "ARL₁", en = cmpEn();
  cmpFailed(r, out);
  out.append(el("p", { class: "small onlyrep" }, zhEn(`${procLabel(r.process)} · 故障：${faultLabel(r.fault_type)}`, `${procLabel(r.process)} · fault: ${faultLabel(r.fault_type)}`)
    + (r.tau > 1 ? zhEn(` · 故障从第 ${r.tau} 个点开始（表中为条件检测延迟 CED）`, ` · the fault starts at point ${r.tau} (the table shows the conditional expected delay, CED)`) : "")
    + zhEn(` · 目标 ARL₀ = ${r.target_arl0} · 种子 ${r.seed} · 每个偏移 ${r.sizes.n_oc} 次`, ` · target ARL₀ = ${r.target_arl0} · seed ${r.seed} · ${r.sizes.n_oc} runs per shift`)));
  const deltas = r.results[0].oc.map(o => o.delta), near = deltas.reduce((b, d, j) => (Math.abs(d - 1) < Math.abs(deltas[b] - 1) ? j : b), 0);
  const S = { j: near };
  // 表 1：一行一张图，一列一个偏移；加粗 = 最快，或与最快的差别不显著
  const status = { ok: "达标", imprecise: "精度不足", off_target: "偏离目标" };
  const tb = el("div", { class: "tab1" }), t = el("table"), hr = el("tr");
  ["控制图", "h", "验证 ARL₀", "状态"].forEach((h, i) => hr.append(el("th", { class: i ? "" : "left" }, h)));
  deltas.forEach((d, j) => { const th = el("th", { class: "pick", "data-j": j, title: "点一下，下面的图换到这个偏移" }, `δ=${d}`); th.onclick = () => pick(j); hr.append(th); });
  t.append(hr);
  r.results.forEach((x, i) => {
    const row = el("tr"), name = el("td", { class: "left" }), ic = svgEl("svg", { viewBox: "0 0 14 14", "aria-hidden": "true", "data-nofs": "" });
    Plates.marker(ic, i, 7, 7, 4.6, `var(--fs-c${i % 8 + 1})`); name.append(ic, chartName(x)); row.append(name);
    row.append(el("td", {}, fmt(x.h, 3)), el("td", {}, `${fmt(x.arl0, 1)} ± ${fmt(x.arl0_mcse, 1)}`), el("td", { class: x.status }, status[x.status] || x.status));
    x.oc.forEach((o, j) => { const v = o[key], se = key === "ced" ? o.ced_mcse : o.mcse, best = x.name === (r.best[j] || {}).best || (o.vs_best && !o.vs_best.significant);
      row.append(el("td", { "data-j": j, class: best ? "best" : "", title: v == null ? "" : `${K} ${pm(v, se)}` }, v == null ? "—" : fmt(v, v < 10 ? 2 : 1))); });
    t.append(row);
  });
  tb.append(el("p", { class: "tabcap", "data-noi18n": "1" }, el("b", {}, en ? "Table 1" : "表 1"), "  ",
    en ? `${key === "ced" ? "Conditional detection delay (points)" : "ARL₁ (points)"}; every chart was first calibrated to ARL₀ = ${r.target_arl0}. Bold: fastest at that shift, or not significantly slower than the fastest.`
       : `${key === "ced" ? "条件检测延迟 CED（点）" : "ARL₁（点）"}，所有图先校准到 ARL₀ = ${r.target_arl0}。加粗为该偏移下最快，或与最快的差别不显著。`), t);
  out.append(tb);
  // 偏移滑杆：竖线、表 1 的列、右边的一条路径一起变
  const slide = el("div", { class: "dslide" }), inp = el("input", { type: "range", min: 0, max: deltas.length - 1, step: 1, value: near, id: "cmpDelta", "aria-label": "偏移量 δ" }), num = el("output", { for: "cmpDelta" });
  const st = el("span", { class: "small" });
  slide.append(el("label", { for: "cmpDelta" }, "偏移量 δ"), num, inp, st);
  if (deltas.length > 1) out.append(slide);
  const box = el("div", { class: "cmpplate" }); out.append(box);
  const uni = r.dim === 1 && /mean_shift|均值/.test((cmpReq && cmpReq.fault && cmpReq.fault.type) || "");
  const curveFig = figure(key === "ced" ? "检测延迟随偏移量变化" : "ARL₁ 随偏移量变化", arlCurve(r, deltas[near]));
  const pathFig = el("div", { class: "figure pathfig" });
  const shiftFig = uni ? figure("偏移后越过控制限的部分", Plates.shiftPlot(deltas[near], { width: 560, height: 276 })) : null;
  const cap = [en ? `a, vertical bars: ±2 Monte Carlo standard errors; the upright line marks the current shift.` : "a，竖短线为 ±2 倍蒙特卡洛标准误（MCSE），竖线为当前偏移量。",
    el("p", {}, en ? `b, one simulated sequence at that shift, the same data for every chart; light orange: fault period; light red: beyond the control limit (blue dashes); red flag: first alarm inside the fault period; hollow flag: a false alarm before the fault, so the sequence does not count as a detection for that chart (Table 1 leaves such runs out too). A single sequence is a matter of chance; compare methods with Table 1.`
      : "b，在这个偏移下模拟的同一条数据，各图的统计量；浅橙底为故障段，蓝色虚线为控制限，浅红为限外；实心小旗是故障开始后的第一次报警，空心小旗是故障前的误报，这条路径对那张图不算检出（表 1 的 CED 也不计这种运行）。单条路径报警早晚有偶然性，比较方法以表 1 为准。"),
    uni ? el("p", {}, en ? "c, distribution of one standard-normal observation before (grey) and after the shift; bands as on the control chart (1–2σ, 2–3σ, beyond ±3σ); red: the part beyond ±3σ." : "c，单个观测（标准正态）偏移前（灰）、偏移后（黑）的分布；底色和控制图一样，浅蓝为 1–2σ、2–3σ，浅红为 ±3σ 以外，朱红为越限的部分。") : null].filter(Boolean);
  const pl = Plates.plate([curveFig, pathFig, ...(shiftFig ? [shiftFig] : [])], cap, { class: "cmp3" }); box.append(pl);
  const swap = (f, svg) => { const o = f.querySelector("svg[data-plate]"); if (o) o.replaceWith(svg); };
  function pick(j) {
    S.j = j; inp.value = j; num.textContent = deltas[j]; inp.setAttribute("aria-valuetext", `δ = ${deltas[j]}`);
    t.querySelectorAll("[data-j]").forEach(n => n.classList.toggle("cur", +n.dataset.j === j));
    const c = arlCurve(r, deltas[j]); swap(curveFig, c); rebind(curveFig, c);
    if (shiftFig) { const v = Plates.shiftPlot(deltas[j], { width: 560, height: 276 }); swap(shiftFig, v); rebind(shiftFig, v); }
    cmpPath(r, deltas[j], pathFig, st);
  }
  inp.addEventListener("input", () => pick(Number(inp.value)));
  pick(near);
  // 完整数字收起来：在控性能、每个偏移的 SDRL、检出率和成对差
  const more = el("details", { class: "moretab" }); more.append(el("summary", {}, "完整数字：在控性能、每个偏移的 SDRL、检出率和成对差")); out.append(more);
  const all = out; out = more;
  out.append(el("h2", {}, "在控性能"));
  out.append(table(["控制图", "控制限 h", "ARL₀ ± 误差", "与目标之比", "状态", `前 ${r.window} 点内误报概率`],
    r.results.map(x => [chartName(x), fmt(x.h, 4), pm(x.arl0, x.arl0_mcse, 4), fmt(x.arl0_ratio, 3), { ok: "达标", imprecise: "精度不足", off_target: "偏离目标" }[x.status] || x.status, pct(x.p_false_in_window)])));
  r.best.forEach((bb, j) => {
    out.append(el("h2", { style: "margin-top:var(--sp3)" }, `δ = ${bb.delta}`));
    out.append(table(["控制图", `${K} ± 误差`, "SDRL", "延迟中位数", `${r.window} 点内检出率`, "与最优者之差（成对）"].concat(r.tau > 1 ? ["报警时刻中位数（从第 1 点算）", "故障前误报"] : []),
      r.results.map(x => { const o = x.oc[j], v = o.vs_best;
        const best = x.name === bb.best;
        return [best ? `★ ${chartName(x)}` : (chartName(x)), pm(o[key], key === "ced" ? o.ced_mcse : o.mcse), fmt(key === "ced" ? o.ced_sd : o.sdrl, 3), (r.tau > 1 ? o.delay_median : (o.delay_median ?? o.median)) ?? "—", pct(o.detect_rate),
                best ? "最优" : o.unranked ? zhEn("未校准到目标 ARL₀，不参与排名", "Not calibrated to the target ARL₀; not ranked") : v ? `${v.diff > 0 ? "+" : ""}${fmt(v.diff, 3)} ± ${fmt(v.se, 2)}${v.significant ? "（显著）" : "（不显著）"}` : "—"]
               .concat(r.tau > 1 ? [o.median ?? "—", pct(o.p_false_before_tau)] : []); })));
  });
  out.append(el("p", { class: "small" }, r.tau > 1
    ? `${K}、SDRL 和延迟中位数都从故障起点（第 ${r.tau} 个点）算起，只计故障开始之后才报警的运行；“报警时刻中位数”从第 1 个点算起，包括故障前就误报的运行。`
    : "延迟中位数即运行长度的中位数（故障从第 1 个点开始）。"));
  out = all;
  const loc = r.localization;
  if (loc) {
    out.append(el("h2", { style: "margin-top:var(--sp3)" }, "故障定位"));
    const vn = loc.variables || Array.from({ length: r.dim }, (_, k) => `x${k + 1}`);
    const tv = (loc.true_names && loc.true_names.length) ? loc.true_names.join("、") : (loc.true_vars.length ? "x" + loc.true_vars.join("、x") : "（根因没有被监控）");
    out.append(el("p", { class: "small" }, zhEn(`真实偏移变量：${tv}；每个偏移模拟 ${loc.n_paths} 条路径，取故障后第一次报警（故障前已误报的路径不计），用报警前各变量的 EWMA（λ=0.2）判断。` + (loc.trivial ? "所有变量都偏移，准确率没有参考价值。" : ""),
      `True shifted variable: ${tv}; ${loc.n_paths} simulated paths per shift, each localized at its first alarm after the fault (paths with a false alarm before it are left out), from the EWMA (λ=0.2) of each variable before the alarm.` + (loc.trivial ? " All variables shift, so accuracy is not informative." : ""))));
    const head = ["偏移", "控制图", "报警次数", "定位准确率", zhEn("前三位正确率", "Top-3 accuracy")].concat(vn.map(v => zhEn(`判为 ${v}`, `Picked ${v}`)));
    const rows = [];
    loc.by_delta.forEach(d => d.charts.forEach((c, i) => rows.push([`δ=${d.delta}`, chartName(r.results[i]), c.alarmed, c.accuracy === null ? "—" : `${pct(c.accuracy)} ± ${pct(c.accuracy_se)}`,
      c.top3 === null || c.top3 === undefined ? "—" : `${pct(c.top3)} ± ${pct(c.top3_se)}`, ...c.picked])));
    out.append(table(head, rows));
    if (typeof cmpLocSim === "function") cmpLocSim(r, out);   // 几种定位方法的首位 / 前三位正确率（cmploc.js）
  }
}

// 解读里的内部名字（EWMA(lambda=0.1,steady)）换成表里和图上用的名字（EWMA（λ=0.1）），其余一字不改
function shownNames(interp, results) {
  if (!interp) return interp;
  let s = JSON.stringify(interp);
  const q = v => JSON.stringify(v).slice(1, -1);
  (results || []).filter(x => x.display && x.display !== x.name && /[(=]/.test(x.name)).sort((a, b) => b.name.length - a.name.length).forEach(x => { s = s.split(q(x.name)).join(q(x.display)); });
  return JSON.parse(s);
}
// 图换了一张新的 SVG：导出按钮跟着指到新图
function rebind(fig, svg) {
  const old = fig.querySelector(".fs-expbtn"); if (!old || typeof FigStyle === "undefined") return;
  const t = fig.querySelector(".ftitle > span:not(.fbtns)"), nb = FigStyle.exportMenu(svg, ((t && t.textContent) || "figure").replace(/[\\/:*?"<>|\s]+/g, "_"));
  old.replaceWith(nb);
}
// 当前偏移下的一条模拟路径（/api/path，和对比用同一套过程、控制图、种子）；滑杆停下约 0.3 秒后再算，算过的不重算
// 口径和“单条路径演示”一样：故障从第 τ 个点开始，第 τ 个点起报警算检出（延迟 = 报警点 − τ + 1）；τ 之前报警是误报，这条路径对这张图不算检出
function pathSay(c, tau) {
  const a = c.first_alarm; if (!a) return cmpEn() ? "no alarm" : "没有报警";
  if (tau && a < tau) return cmpEn() ? `false alarm at point ${a}, before the fault: not a detection` : `第 ${a} 点误报（故障前），不算检出`;
  return tau ? (cmpEn() ? `detected at point ${a}, delay ${a - tau + 1}` : `第 ${a} 点检出，延迟 ${a - tau + 1} 点`) : (cmpEn() ? `first alarm at point ${a}` : `第 ${a} 点首次报警`);
}
const CMP_PATH = { cache: new Map(), timer: null, seq: 0 };
function cmpPath(r, delta, fig, note) {
  const q = cmpReq; if (!q || !q.process) { fig.classList.add("hidden"); return; }
  const f = { ...q.fault, delta }; delete f.deltas;
  f.tau = Math.max(51, +f.tau || 1); const length = Math.min(400, f.tau + 99);
  const req = { process: q.process, charts: q.charts, seed: q.seed, target_arl0: q.target_arl0, n_cal: q.n_cal, fault: f, length }, key = JSON.stringify(req), my = ++CMP_PATH.seq;
  const draw = (res) => {
    if (my !== CMP_PATH.seq || !fig.isConnected) return;
    note.textContent = "";
    const n = res.charts.length, W = Plates.HALF, h = Math.max(96, Math.min(188, (fig.nextElementSibling && fig.nextElementSibling.classList.contains("figure") ? 610 : 330) / n)), svg = svgEl("svg", { viewBox: `0 0 ${W} ${n * h}`, role: "img", "data-plate": "strips" });
    res.charts.forEach((c, i) => {
      const nm = c.display || c.name, t = svgEl("text", { x: 4, y: i * h + 13, class: "lbl" }); t.textContent = clip(nm, 26); svg.append(t);
      const a = svgEl("text", { x: W - 4, y: i * h + 13, "text-anchor": "end" }); a.textContent = pathSay(c, res.tau); if (c.first_alarm && res.tau && c.first_alarm < res.tau) a.style.fill = "var(--fs-alarm)"; svg.append(a);
      const s = Plates.strip(c, i, { tau: res.tau, height: h - 18, width: W }); s.removeAttribute("role");
      s.setAttribute("x", 0); s.setAttribute("y", i * h + 16); s.setAttribute("width", W); s.setAttribute("height", h - 18); svg.append(s);
    });
    const nf = figure(cmpEn() ? `One simulated sequence at δ = ${delta}` : `δ = ${delta} 时的一条模拟路径`, svg);
    fig.replaceChildren(...nf.childNodes);
    if (typeof FigStyle !== "undefined" && fig.parentElement) FigStyle.labelPanels(fig.parentElement);
  };
  if (CMP_PATH.cache.has(key)) return draw(CMP_PATH.cache.get(key));
  clearTimeout(CMP_PATH.timer);
  CMP_PATH.timer = setTimeout(async () => {
    note.textContent = tr("正在算这个偏移下的一条路径……");
    try {
      const h = await fetch("/api/path", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(req) }), j = await h.json();
      if (!h.ok) throw new Error(j.error || h.status);
      CMP_PATH.cache.set(key, j); draw(j);
    } catch (e) { if (my === CMP_PATH.seq) note.textContent = tr("这条路径没有算出来：") + e.message; }
  }, 300);
}

function renderLabeled(r, out) {
  if (r.mode === "labeled_batch" && typeof cmpRenderBatch === "function") return cmpRenderBatch(r, out);   // 多个试验一起做（cmpopts.js）
  out.append(el("p", { class: "small" }, `数据集“${r.dataset}”· 列 ${r.columns.join("、")} · 标签列 ${r.label} · 第一阶段 ${r.phase1} 行 · 评价用 ${r.n_ic} 个正常点、${r.n_oc} 个故障点（${r.n_segments} 段）`));
  const lg = el("div", { class: "legend" });
  [["故障段", "var(--orange)"], ["控制限 h", "var(--bad)"], ["第一阶段结束", "var(--green)"], ["报警点", "var(--bad)"]].forEach(([t, c]) => { const s = el("span", {}, t); s.style.setProperty("--c", c); lg.append(s); });
  out.append(lg);
  r.stats.forEach((s, i) => out.append(figure(chartName(s), statPlot(s, r, i))));
  if (r.scale && r.scale.note) out.append(el("p", { class: "small" }, zhEnObj(r.scale.note)));   // 规模较大：用时、画图抽稀（compare.py）
  out.append(el("p", { class: "small" }, "每次报警后控制图重新开始（相当于排查后重新启动监控），每段故障结束后也重新开始，所以正常段的每点误报率可以和 1/ARL₀ 比较。"));
  // 校准 ARL₀ 一列：没校准到目标的图标出来（不参与排名，见智能解读）
  const calTxt = x => x.calibration_arl0 == null ? "—" : fmt(x.calibration_arl0, 4)
    + ({ off_target: zhEn("（未校准到目标 ARL₀，不参与排名）", " (not calibrated to the target ARL₀; not ranked)"),
         capped: zhEn("（到达模拟上限，未校准到目标 ARL₀，不参与排名）", " (hit the simulation limit; not calibrated to the target ARL₀; not ranked)") }[x.calibration_status] || "");
  out.append(table(["控制图", zhEn("校准 ARL₀", "Calibrated ARL₀"), "检出段数（95% 区间）", "平均延迟（95% 区间）", "中位延迟", "故障点报警率", "误报次数", "正常点误报率（95% 区间）", "实际 ARL₀", "定位准确率"],
    r.results.map(x => [chartName(x), calTxt(x), `${x.segments_detected}/${x.n_segments}${ciPct(x.segment_rate_ci)}`, fmt(x.mean_delay, 3) + ciNum(x.mean_delay_ci), fmt(x.median_delay, 3),
      pct(x.detect_rate_points) + ciPct(x.detect_rate_points_ci), x.false_alarms,
      pct(x.false_alarm_rate) + ciPct(x.false_alarm_ci), x.empirical_arl0 === null ? "无误报" : fmt(x.empirical_arl0, 4),
      x.localization ? (x.localization.accuracy === null ? "未核对" : `${pct(x.localization.accuracy)}（${x.localization.checked} 段）`) : "—"])));
  if (typeof cmpLocLabeled === "function") cmpLocLabeled(r, out);   // 各定位方法的首位 / 前三位正确率、每段的前三名（cmploc.js）
  if (typeof cmpFalseAlarmSplit === "function") cmpFalseAlarmSplit(r, out);   // 误报按故障前 / 后分开（cmpopts.js）
  if (r.ci_note) out.append(el("p", { class: "small" }, zhEn(r.ci_note.zh + " 只有当区间分开时才判定谁更好，否则解读里写“差异不显著”。", (r.ci_note.en || r.ci_note.zh) + " A chart is judged better only when the intervals separate; otherwise the interpretation says “no significant difference”.")));
  if (r.calibration_note) out.append(el("p", { class: "small" }, (typeof LANG !== "undefined" && LANG === "en") ? r.calibration_note.en : r.calibration_note.zh));
  out.append(el("p", { class: "small" }, "检测延迟 = 第一次报警的行 − 故障开始的行 + 1：故障的第 1 个点就报警记为 1；漏检的故障段不计入平均延迟。"));
  if (r.segments.length) {
    out.append(el("h2", { style: "margin-top:var(--sp3)" }, "每段故障的检测延迟"));
    out.append(table(["故障段（行）", "长度"].concat(r.results.map(x => chartName(x))),
      r.results[0].segments.slice(0, 40).map((s, k) => [`${s.start}–${s.end}`, s.length, ...r.results.map(x => { const q = x.segments[k]; return q.detected ? q.delay : "漏检"; })])));
  }
}

function cmpCsv(r) {
  if (r.mode === "labeled_batch" && typeof cmpBatchCsv === "function") return cmpBatchCsv(r);
  let head, rows;
  if (r.mode === "simulation") {
    head = ["chart", "h", "arl0", "arl0_mcse", "status", "delta", r.metric, "mcse", "sdrl", "delay_median", "alarm_time_median", "detect_rate", "diff_vs_best", "diff_se", "significant"];
    rows = r.results.flatMap(x => x.oc.map(o => [x.name, x.h, x.arl0, x.arl0_mcse, x.status, o.delta, o[r.metric], r.metric === "ced" ? o.ced_mcse : o.mcse,
      r.metric === "ced" ? o.ced_sd : o.sdrl, o.delay_median, o.median, o.detect_rate, o.vs_best?.diff, o.vs_best?.se, o.vs_best?.significant]));
  } else {
    head = ["chart", "h", "calibration_arl0", "calibration_status", "segments_detected", "n_segments", "mean_delay", "median_delay", "detect_rate_points", "false_alarms", "false_alarm_rate", "empirical_arl0", "localization_accuracy", "localization_top3_accuracy",
            "false_alarms_before_first_fault", "normal_points_before_first_fault", "false_alarms_after_first_fault", "normal_points_after_first_fault"];
    rows = r.results.map(x => [x.name, x.h, x.calibration_arl0, x.calibration_status, x.segments_detected, x.n_segments, x.mean_delay, x.median_delay, x.detect_rate_points, x.false_alarms, x.false_alarm_rate, x.empirical_arl0, x.localization?.accuracy, x.localization?.top3,
            x.false_alarms_pre, x.n_ic_pre, x.false_alarms_post, x.n_ic_post]);
  }
  const meta = "# " + JSON.stringify(r.config);
  const csv = [meta, head.join(","), ...rows.map(row => row.map(v => v === undefined || v === null ? "" : `"${String(v).replace(/"/g, '""')}"`).join(","))].join("\n");
  const a = el("a", { href: URL.createObjectURL(new Blob(["﻿" + csv], { type: "text/csv" })), download: `spc_compare_${r.mode}.csv` }); a.click();
}

function cmpDraw(r, out) {
  out.innerHTML = "";
  if (r.mode === "simulation") renderSim(r, out); else renderLabeled(r, out);
  r.interpretation = shownNames(r.interpretation, r.results);
  out.prepend(insightBlock(r.interpretation, "compare", r));
}
// 换语言：表题、图注和图里的字按新语言重画（不重算）
document.addEventListener("langchange", () => { const out = $("cmpOut"); if (cmpLast && out && out.querySelector && out.querySelector("svg")) cmpDraw(cmpLast, out); });

$("cmpRun").onclick = async () => {
  const btn = $("cmpRun"), msg = $("cmpMsg"), out = $("cmpOut");
  if ($("cmpMode").value === "labeled" && needData("cmpDs", btn, msg)) return;
  let req;
  try { req = cmpRequest(); } catch (e) { return fail(btn, msg, e); }
  busy(btn, msg, req.mode === "simulation" ? "正在校准、验证并评价各控制图，请稍候……" : "正在估计参数、校准控制限并评价……");
  try {
    const r = typeof runJob === "function" ? await runJob("compare", "/api/compare", req, msg) : await post("/api/compare", req);   // 后台任务：有进度、可取消
    cmpLast = r; cmpReq = req; btn.disabled = false; $("cmpCsv").disabled = false; msg.textContent = "";
    cmpDraw(r, out);
  } catch (e) { fail(btn, msg, e); }
};
$("cmpCsv").onclick = () => cmpLast && cmpCsv(cmpLast);
$("cmpGoSim").onclick = () => goPage("sim");
$("cmpMode").addEventListener("change", cmpSync);
if ($("simSettings")) $("simSettings").addEventListener("change", () => { if ($("cmpSettingsHost") && $("cmpSettingsHost").contains($("simSettings"))) cmpSync(); });
datasetSelect($("cmpDs"), cmpFillCols);
document.addEventListener("pageshown", ev => { if (ev.detail.name === "cmp") { cmpSync(); if (!$("cmpDeltas").dataset.touched) $("cmpDeltas").value = $("deltas").value; } });
$("cmpDeltas").addEventListener("input", () => { $("cmpDeltas").dataset.touched = "1"; });

// 一键填入常用偏移网格（σ 为单位）：配合上面的目标 ARL₀，画出 ARL₁ 随偏移变化的表和曲线
function cmpFillGrid(step) {
  const v = []; for (let d = step; d <= 3 + 1e-9; d += step) v.push(+d.toFixed(2));
  $("cmpDeltas").value = v.join(", "); $("cmpDeltas").dataset.touched = "1";
}
$("cmpStep25").onclick = () => cmpFillGrid(0.25);
$("cmpStep50").onclick = () => cmpFillGrid(0.5);

$("cmpTarget").addEventListener("input", () => { $("cmpTarget").dataset.touched = "1"; });
$("cmpCols").addEventListener("change", cmpSyncTarget);
