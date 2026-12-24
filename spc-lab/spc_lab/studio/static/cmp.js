"use strict";
// 多图对比与故障定位页：蒙特卡洛（用“模拟”页的设置）或带故障标签的数据集。计算在 /api/compare。

let cmpDsCur = null, cmpLast = null;
const cmpShow = (id, on) => $(id).classList.toggle("hidden", !on);
const cmpEn = () => typeof LANG !== "undefined" && LANG === "en";

function cmpSync() {
  const lab = $("cmpMode").value === "labeled";
  cmpShow("cmpSimBox", !lab); cmpShow("cmpLabBox", lab);
  cmpShow("cmpLocBox", !lab && +$("dim").value > 1);
  const b = base(), f = faultBase();   // 只显示摘要：不 strict，空框不报错
  const title = c => { const m = (typeof METHODS !== "undefined" ? METHODS : []).find(q => q.key === c.method); return m ? pickLang(m, "title") : c.method; };
  const names = b.charts.map(c => c.type === "library" ? title(c) : (c.type === "ewma" ? `EWMA λ=${c.lam ?? c.lambda}` : c.type === "cusum" ? `CUSUM k=${c.k}` : "Shewhart"));
  $("cmpCharts").textContent = lab
    ? `参与对比的控制图（来自“模拟”页）：${names.join("、") || "（没有）"}。多列数据请在“模拟”页把变量个数设为所选列数，并选多元控制图。`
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
    if (picked.length && picked.length <= 20 && ![...$("cmpCols").selectedOptions].length)
      picked.forEach(o => { o.selected = true; });
  }
  // 程序自动选列不会触发 change：在这里按选中的列数同步目标 ARL₀（g3-03）
  cmpSyncTarget();
  if (typeof cmpOptsSync === "function") cmpOptsSync(ds);   // 慢漂移补偿的列、参考数据（cmpopts.js）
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
function arlCurve(r) {
  const W = 760, H = 260, L = 56, R = 150, T = 12, B = 30;
  const key = r.metric, ds = r.results[0].oc.map(o => o.delta);
  const vals = r.results.flatMap(x => x.oc.map(o => o[key])).filter(v => v > 0);
  const lo = Math.log10(Math.max(0.8, Math.min(...vals))), hi = Math.log10(Math.max(...vals) * 1.2);
  const dx0 = Math.min(...ds), dx1 = Math.max(...ds);
  const X = d => L + (W - L - R) * (dx1 === dx0 ? 0.5 : (d - dx0) / (dx1 - dx0)), Y = v => T + (H - T - B) * (1 - (Math.log10(v) - lo) / (hi - lo || 1));
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img" });
  svg.append(svgEl("rect", { x: L, y: T, width: W - L - R, height: H - T - B, fill: "#fff", stroke: "#dfe5e0" }));
  for (let e = Math.floor(lo); e <= Math.ceil(hi); e++) [1, 2, 5].forEach(m => { const v = m * 10 ** e;
    if (Math.log10(v) < lo || Math.log10(v) > hi) return;
    svg.append(svgEl("line", { x1: L, x2: W - R, y1: Y(v), y2: Y(v), stroke: "#eef2ef" }));
    const t = svgEl("text", { x: L - 5, y: Y(v) + 4, "text-anchor": "end" }); t.textContent = v >= 1 ? String(v) : v.toFixed(1); svg.append(t); });
  ds.forEach(d => { const t = svgEl("text", { x: X(d), y: H - 10, "text-anchor": "middle" }); t.textContent = `δ=${d}`; svg.append(t); });
  r.results.forEach((x, i) => {
    const sek = key === "ced" ? "ced_mcse" : "mcse";
    const pts = x.oc.map(o => [o.delta, o[key], o[sek]]).filter(p => p[1] > 0);
    // ±2 倍蒙特卡洛标准误（MCSE）的误差线，带端帽；同一 δ 上几条图略错开，免得重叠
    const off = (i - (r.results.length - 1) / 2) * 3;
    pts.forEach(p => { if (!(p[2] > 0)) return;
      const y1 = Y(Math.max(p[1] - 2 * p[2], 10 ** lo)), y2 = Y(Math.min(p[1] + 2 * p[2], 10 ** hi));
      if (typeof FigStyle !== "undefined") FigStyle.errorBar(svg, X(p[0]) + off, y1, y2, color(i), { cap: 3 });
      else svg.append(svgEl("line", { x1: X(p[0]) + off, x2: X(p[0]) + off, y1, y2, stroke: color(i), "stroke-opacity": 0.6 })); });
    svg.append(svgEl("path", { d: pts.map((p, k) => `${k ? "L" : "M"}${X(p[0]).toFixed(1)},${Y(p[1]).toFixed(1)}`).join(""), fill: "none", stroke: color(i), "stroke-width": 1.8 }));
    pts.forEach(p => svg.append(svgEl("circle", { cx: X(p[0]), cy: Y(p[1]), r: 3, fill: color(i) })));
    const nm = chartName(x);
    const t = svgEl("text", { x: W - R + 8, y: T + 14 + 16 * i, class: "lbl", fill: color(i) }); t.textContent = nm.length > 22 ? nm.slice(0, 22) + "…" : nm; svg.append(t);
  });
  const t = svgEl("text", { x: L + 4, y: T + 12, class: "lbl" }); t.textContent = (key === "ced" ? "CED（对数刻度）" : "ARL₁（对数刻度）") + "，竖线 ±2 MCSE"; svg.append(t);
  return svg;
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
  s.alarms.slice(0, 600).forEach(a => svg.append(svgEl("circle", { cx: X(a / stride), cy: Y(s.h) , r: 1.8, fill: "var(--bad)" })));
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
  const key = r.metric, K = key === "ced" ? "CED" : "ARL₁";
  cmpFailed(r, out);
  out.append(el("p", { class: "small" }, `过程 ${r.process} · 故障 ${r.fault_type}` + (r.tau > 1 ? ` · 故障从第 ${r.tau} 个点开始（表中为条件检测延迟 CED）` : "") +
    ` · 目标 ARL₀ = ${r.target_arl0} · 种子 ${r.seed} · 每个偏移 ${r.sizes.n_oc} 次`));
  out.append(figure("各偏移量下的检测速度", arlCurve(r)));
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
  const loc = r.localization;
  if (loc) {
    out.append(el("h2", { style: "margin-top:var(--sp3)" }, "故障定位"));
    out.append(el("p", { class: "small" }, `真实偏移变量：x${loc.true_vars.join("、x")}；每个偏移模拟 ${loc.n_paths} 条路径，取故障后第一次报警，用报警前各变量的 EWMA（λ=0.2）判断。` + (loc.trivial ? "所有变量都偏移，准确率没有参考价值。" : "")));
    const head = ["偏移", "控制图", "报警次数", "定位准确率"].concat(Array.from({ length: r.dim }, (_, k) => `判为 x${k + 1}`));
    const rows = [];
    loc.by_delta.forEach(d => d.charts.forEach((c, i) => rows.push([`δ=${d.delta}`, chartName(r.results[i]), c.alarmed, c.accuracy === null ? "—" : `${pct(c.accuracy)} ± ${pct(c.accuracy_se)}`, ...c.picked])));
    out.append(table(head, rows));
  }
}

function renderLabeled(r, out) {
  if (r.mode === "labeled_batch" && typeof cmpRenderBatch === "function") return cmpRenderBatch(r, out);   // 多个试验一起做（cmpopts.js）
  out.append(el("p", { class: "small" }, `数据集“${r.dataset}”· 列 ${r.columns.join("、")} · 标签列 ${r.label} · 第一阶段 ${r.phase1} 行 · 评价用 ${r.n_ic} 个正常点、${r.n_oc} 个故障点（${r.n_segments} 段）`));
  const lg = el("div", { class: "legend" });
  [["故障段", "var(--orange)"], ["控制限 h", "var(--bad)"], ["第一阶段结束", "var(--green)"], ["报警点", "var(--bad)"]].forEach(([t, c]) => { const s = el("span", {}, t); s.style.setProperty("--c", c); lg.append(s); });
  out.append(lg);
  r.stats.forEach((s, i) => out.append(figure(chartName(s), statPlot(s, r, i))));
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
    head = ["chart", "h", "calibration_arl0", "calibration_status", "segments_detected", "n_segments", "mean_delay", "median_delay", "detect_rate_points", "false_alarms", "false_alarm_rate", "empirical_arl0", "localization_accuracy",
            "false_alarms_before_first_fault", "normal_points_before_first_fault", "false_alarms_after_first_fault", "normal_points_after_first_fault"];
    rows = r.results.map(x => [x.name, x.h, x.calibration_arl0, x.calibration_status, x.segments_detected, x.n_segments, x.mean_delay, x.median_delay, x.detect_rate_points, x.false_alarms, x.false_alarm_rate, x.empirical_arl0, x.localization?.accuracy,
            x.false_alarms_pre, x.n_ic_pre, x.false_alarms_post, x.n_ic_post]);
  }
  const meta = "# " + JSON.stringify(r.config);
  const csv = [meta, head.join(","), ...rows.map(row => row.map(v => v === undefined || v === null ? "" : `"${String(v).replace(/"/g, '""')}"`).join(","))].join("\n");
  const a = el("a", { href: URL.createObjectURL(new Blob(["﻿" + csv], { type: "text/csv" })), download: `spc_compare_${r.mode}.csv` }); a.click();
}

$("cmpRun").onclick = async () => {
  const btn = $("cmpRun"), msg = $("cmpMsg"), out = $("cmpOut");
  let req;
  try { req = cmpRequest(); } catch (e) { return fail(btn, msg, e); }
  busy(btn, msg, req.mode === "simulation" ? "正在校准、验证并评价各控制图，请稍候……" : "正在估计参数、校准控制限并评价……");
  try {
    const r = typeof runJob === "function" ? await runJob("compare", "/api/compare", req, msg) : await post("/api/compare", req);   // 后台任务：有进度、可取消
    cmpLast = r; btn.disabled = false; $("cmpCsv").disabled = false; msg.textContent = "";
    out.innerHTML = "";
    if (r.mode === "simulation") renderSim(r, out); else renderLabeled(r, out);
    out.prepend(insightBlock(r.interpretation, "compare", r));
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
