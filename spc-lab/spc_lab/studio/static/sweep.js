"use strict";
// 一键“ARL₀ 校准 + 偏移扫描”：沿用“单条路径与 ARL”页的过程、故障和控制图设置，
// 先把各图 ARL₀ 校准到目标，再在一组偏移上估计 ARL，画 ARL 曲线，可下载 CSV 与 LaTeX 表。
// 依赖 common.js（$、el、svgEl、post、busy、fail、table、figure、insightBlock、color、fmt）
// 以及 sim.js 的 base()、faultBase()（不存在时按同样的元素 id 读取）。

const SWEEP_METHODS = [
  ["mc_bisect", "蒙特卡洛二分", "共同随机数 + 二分求 h，再用独立随机数验证；不在容差内就把重复次数加倍，直到达标或用完预算。适用于所有控制图。"],
  ["robbins_monro", "随机逼近（Robbins–Monro）", "在 log h 上逐批迭代、步长递减，取后半段平均（Polyak 平均），最后独立验证。适用于所有控制图。"],
  ["markov_chain", "马尔可夫链（Brook–Evans）", "把统计量离散成约 200 个状态，解线性方程组得 ARL，没有蒙特卡洛误差、几乎瞬间完成。只适用于单变量独立同分布的 Shewhart、EWMA（稳态限）、CUSUM，以及多元正态下稳态限的 MEWMA（Runger–Prabhu 链）。"],
];
const SWEEP_PRECISION = [["fast", "快速（每个偏移 500 次）"], ["std", "标准（每个偏移 2000 次）"], ["fine", "精细（每个偏移 10000 次）"]];
let sweepLast = null, sweepInited = false;

// 读取“单条路径与 ARL”页的设置（优先用 sim.js 的函数，保证与 ARL 评价完全同一口径）
// strict：计算前读取，空着的必填框报“请填写 xx”（不再当成 0）；只显示摘要时不传
function sweepSettings(strict) {
  const v = (id, d) => ($(id) ? $(id).value : d);
  const b = (typeof base === "function") ? base(strict) : {
    process: { model: v("model", "iid"), phi: +v("phi", 0), noise: v("noise", "normal"), df: +v("df", 5),
               gamma_shape: +v("gamma_shape", 2), lognorm_sigma: +v("lognorm_sigma", 0.5), dim: +v("dim", 1),
               corr: +v("corr", 0), corr_type: v("corr_type", "equi"), shift_dir: v("shift_dir", "first") },
    charts: (typeof readCharts === "function") ? readCharts(strict) : [], seed: +v("seed", 1),
  };
  const f = (typeof faultBase === "function") ? faultBase(strict)
    : { type: v("ftype", "mean_shift"), tau: +v("tau", 1), drift_period: +v("drift_period", 50) };
  return { b, f };
}

function sweepDefaultTarget() {
  const t = $("swTarget"); if (!t || t.dataset.touched) return;
  const want = String(+($("dim") ? $("dim").value : 1) > 1 ? 200 : 370);
  if (t.value === want) return;
  t.value = want;
  // 程序改了目标 ARL₀（没有派发事件）：已有的扫描结果用的是旧目标，标旧
  if (typeof ResultState !== "undefined" && ResultState.touched) ResultState.touched(t);
}

function sweepSummary() {
  const box = $("swSummary"); if (!box) return;
  let s; try { s = sweepSettings(); } catch (e) { box.textContent = "无法读取“单条路径与 ARL”页的设置。"; return; }
  const p = s.b.process, names = { normal: zhEn("正态", "normal"), t: zhEn("t 分布", "t"), gamma: zhEn("伽马", "gamma"), lognormal: zhEn("对数正态", "lognormal") };
  const proc = (p.dim > 1 ? zhEn(`${p.dim} 维`, `${p.dim} variables`) : zhEn("单变量", "univariate")) + (p.model === "ar1" ? ` AR(1) φ=${p.phi}` : zhEn(" 独立同分布", ", i.i.d.")) + zhEn(` · ${names[p.noise] || p.noise}噪声`, ` · ${names[p.noise] || p.noise} noise`);
  const ft = $("swFault").value === "sim" ? (s.f.type === "none" ? faultLabel("mean_shift") + zhEn("（“单条路径与 ARL”页选的是无故障，这里改用它）", " (the Single path & ARL page has no fault, so this one is used)") : faultLabel(s.f.type)) : faultLabel($("swFault").value);
  box.textContent = zhEn(`当前设置（与“单条路径与 ARL”页共用，在上方面板里可直接修改）：${proc} · 故障：${ft} · ${s.b.charts.length} 个控制图 · 种子 ${s.b.seed}`,
    `Current settings (shared with the Single path & ARL page; edit them in the panels above): ${proc} · fault: ${ft} · ${s.b.charts.length} charts · seed ${s.b.seed}`);
}

function sweepRequest() {
  const { b, f } = sweepSettings(true);
  const fault = { ...f };
  if ($("swFault").value !== "sim") fault.type = $("swFault").value;
  if (!fault.type || fault.type === "none") fault.type = "mean_shift";
  if ($("swTau").value === "1") fault.tau = 1;
  delete fault.delta; delete fault.deltas;
  if ($("swFault").value !== "sim" && fault.type !== f.type) {
    // 换了故障类型：只保留新类型用得到的附加参数（取它的缺省值），避免把别的故障的参数带过去
    const meta = (typeof FAULT_CATALOG !== "undefined" ? FAULT_CATALOG : []).find(x => x.type === fault.type);
    const keep = new Set(["type", "tau", "drift_period", ...((meta && meta.params) || []).map(q => q.key)]);
    Object.keys(fault).forEach(k => { if (!keep.has(k)) delete fault[k]; });
  }
  return {
    process: b.process, charts: b.charts, seed: b.seed, fault,
    target_arl0: numReq("swTarget"), rel_tol: numReq("swTol") / 100, method: $("swMethod").value,
    precision: $("swPrecision").value, steady: $("swTau").value === "cyclic" ? "cyclic" : "conditional",
    grid: { start: numReq("swStart"), stop: numReq("swStop"), step: numReq("swStep") },
  };
}

// ---------------------------------------------------------------- ARL 曲线
function sweepPlot(res, logY) {
  // 图例每条 17px 画在图右侧：控制图多时把图加高，图例不溢出图外
  const W = 760, L = 58, R = 170, T = 28, B = 44, H = Math.max(320, T + 30 + 17 * ((res.charts || []).length + 1));
  const key = res.metric === "ced" ? "ced" : (res.metric === "steady_ced" ? "steady_ced" : "arl");
  const sek = { arl: "se", ced: "ced_se", steady_ced: "steady_ced_se" }[key];
  const ds = res.deltas;
  const all = res.charts.flatMap(c => c.rows.map(r => r[key])).filter(v => v > 0);
  all.push(res.target_arl0);
  let lo = Math.min(...all), hi = Math.max(...all);
  if (logY) { lo = Math.log10(Math.max(0.8, lo * 0.8)); hi = Math.log10(hi * 1.25); }
  else { lo = 0; hi = hi * 1.08; }
  const x0 = Math.min(...ds), x1 = Math.max(...ds);
  const X = d => L + (W - L - R) * (x1 === x0 ? 0.5 : (d - x0) / (x1 - x0));
  const Y = v => { const u = logY ? Math.log10(Math.max(v, 1e-9)) : v; return T + (H - T - B) * (1 - (u - lo) / (hi - lo || 1)); };
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img" });
  svg.append(svgEl("rect", { x: L, y: T, width: W - L - R, height: H - T - B, fill: "#fff", stroke: "#dfe5e0" }));
  const tick = (v) => {
    svg.append(svgEl("line", { x1: L, x2: W - R, y1: Y(v), y2: Y(v), stroke: "#eef2ef" }));
    const t = svgEl("text", { x: L - 5, y: Y(v) + 4, "text-anchor": "end" });
    t.textContent = v >= 1 ? String(+v.toPrecision(3)) : v.toFixed(1); svg.append(t);
  };
  if (logY) {
    for (let e = Math.floor(lo); e <= Math.ceil(hi); e++) [1, 2, 5].forEach(m => { const v = m * 10 ** e;
      if (Math.log10(v) >= lo && Math.log10(v) <= hi) tick(v); });
  } else {
    for (let k = 0; k <= 5; k++) tick(hi * k / 5);
  }
  const step = Math.max(1, Math.ceil(ds.length / 13));
  ds.forEach((d, i) => { if (i % step && i !== ds.length - 1) return;
    const t = svgEl("text", { x: X(d), y: H - B + 17, "text-anchor": "middle" }); t.textContent = String(+d.toFixed(3)); svg.append(t); });
  const xl = svgEl("text", { x: (L + W - R) / 2, y: H - 2, "text-anchor": "middle", class: "lbl" });
  xl.textContent = "偏移量 δ"; svg.append(xl);
  // 目标 ARL₀ 参考线
  svg.append(svgEl("line", { x1: L, x2: W - R, y1: Y(res.target_arl0), y2: Y(res.target_arl0), stroke: "var(--bad)", "stroke-dasharray": "6 3", "stroke-width": 1 }));
  const tl = svgEl("text", { x: W - R - 4, y: Y(res.target_arl0) - 4, "text-anchor": "end", class: "lbl", fill: "var(--bad)" });
  tl.textContent = `目标 ARL₀ = ${res.target_arl0}`; svg.append(tl);
  let anyMarkov = false;
  res.charts.forEach((c, i) => {
    const col = color(i);
    const pts = c.rows.map(r => [r.delta, r[key], r[sek]]).filter(p => p[1] > 0);
    // ±2 SE：ARL 画误差线；CED / 稳态延迟画半透明带（τ > 1 时各点误差较大，带状更易看出曲线是否交叉）
    if (key === "arl") pts.forEach(p => { if (p[2] > 0) {
      const a = Math.max(p[1] - 2 * p[2], logY ? 10 ** lo : 0), z = p[1] + 2 * p[2];
      if (typeof FigStyle !== "undefined") FigStyle.errorBar(svg, X(p[0]), Y(a), Y(z), col, { cap: 3, opacity: 0.7 });
      else svg.append(svgEl("line", { x1: X(p[0]), x2: X(p[0]), y1: Y(a), y2: Y(z), stroke: col, "stroke-opacity": 0.45 })); } });
    else if (pts.length > 1 && pts.every(p => p[2] != null)) {
      const up = pts.map(p => [X(p[0]), Y(p[1] + 2 * p[2])]);
      const dn = pts.slice().reverse().map(p => [X(p[0]), Y(Math.max(p[1] - 2 * p[2], logY ? 10 ** lo : 0))]);
      svg.append(svgEl("path", { class: "ced-band", d: [...up, ...dn].map((q, k) => `${k ? "L" : "M"}${q[0].toFixed(1)},${q[1].toFixed(1)}`).join("") + "Z",
                                 fill: col, "fill-opacity": 0.12, stroke: "none" }));
    }
    svg.append(svgEl("path", { d: pts.map((p, k) => `${k ? "L" : "M"}${X(p[0]).toFixed(1)},${Y(p[1]).toFixed(1)}`).join(""), fill: "none", stroke: col, "stroke-width": 1.8 }));
    pts.forEach(p => svg.append(svgEl("circle", { cx: X(p[0]), cy: Y(p[1]), r: 2.8, fill: col })));
    const mk = c.rows.filter(r => r.arl_markov > 0);
    if (key === "arl" && mk.length) {
      anyMarkov = true;
      svg.append(svgEl("path", { d: mk.map((r, k) => `${k ? "L" : "M"}${X(r.delta).toFixed(1)},${Y(r.arl_markov).toFixed(1)}`).join(""), fill: "none", stroke: col, "stroke-width": 1, "stroke-dasharray": "3 3" }));
    }
    svg.append(svgEl("line", { x1: W - R + 8, x2: W - R + 24, y1: T + 10 + 17 * i, y2: T + 10 + 17 * i, stroke: col, "stroke-width": 2 }));
    const t = svgEl("text", { x: W - R + 28, y: T + 14 + 17 * i, class: "lbl", fill: col });
    const nm = chartName(c);
    t.textContent = nm.length > 22 ? nm.slice(0, 22) + "…" : nm; svg.append(t);
  });
  if (anyMarkov) {
    const y = T + 14 + 17 * res.charts.length + 6;
    svg.append(svgEl("line", { x1: W - R + 8, x2: W - R + 24, y1: y - 4, y2: y - 4, stroke: "var(--muted)", "stroke-dasharray": "3 3" }));
    const t = svgEl("text", { x: W - R + 28, y, fill: "var(--muted)" }); t.textContent = "虚线：马尔可夫链"; svg.append(t);
  }
  const yl = svgEl("text", { x: L + 4, y: 13, class: "lbl" });
  yl.textContent = ({ ced: "CED", steady_ced: "稳态延迟", arl: "ARL" }[key]) + (logY ? "（对数刻度）" : "") + (key === "arl" ? "，竖线 ±2SE" : "，阴影 ±2SE");
  svg.append(yl);
  return svg;
}

// ---------------------------------------------------------------- 结果
function sweepDownload(kind) {
  if (!sweepLast) return;
  const save = (text, name, type) => {
    const a = el("a", { href: URL.createObjectURL(new Blob([(kind === "csv" ? "﻿" : "") + text], { type })), download: name }); a.click();
  };
  const ex = sweepLast.exports || {};
  const tgt = Math.round(sweepLast.target_arl0);
  if (ex[kind === "csv" ? "csv" : "latex"]) {
    save(ex[kind === "csv" ? "csv" : "latex"], `arl_sweep_${sweepLast.fault_type}_arl0_${tgt}.${kind === "csv" ? "csv" : "tex"}`,
         kind === "csv" ? "text/csv" : "text/plain");
    return;
  }
  post("/api/sweep", { format: kind, result: sweepLast })
    .then(r => save(r.text, r.filename, kind === "csv" ? "text/csv" : "text/plain"))
    .catch(e => { $("swMsg").className = "msg err"; $("swMsg").textContent = e.message; });
}

// 结果表放进可横向滚动的框里：控制图多时表头换行、列不会被挤出页面
function swWrap(tbl) {
  tbl.classList.add("swtable");
  const d = el("div", { class: "swtable-wrap" });
  d.append(tbl);
  return d;
}

function sweepRender(res) {
  const out = $("swOut"); out.innerHTML = "";
  const useCed = res.metric === "ced" || res.metric === "steady_ced";
  const key = res.metric === "steady_ced" ? "steady_ced" : (useCed ? "ced" : "arl");
  const sek = { arl: "se", ced: "ced_se", steady_ced: "steady_ced_se" }[key];
  const nm = c => chartName(c);
  out.append(insightBlock(res.interpretation, "sweep", res));
  if (res.failed && res.failed.length) {
    const box = el("div", { class: "msg err" }); box.append(el("b", {}, "以下控制图没有完成（其余图照常扫描）："));
    const ul = el("ul", { class: "small" }); res.failed.forEach(f => ul.append(el("li", {}, f.error))); box.append(ul); out.append(box);
  }
  if (res.arl_kind) out.append(el("p", { class: "small" }, zhEn("口径：", "Convention: ") + zhEnObj(res.arl_kind)));

  // 校准汇总
  out.append(el("h2", { style: "margin-top:var(--sp2)" }, "1. 控制限校准"));
  const mark = (c) => {
    const cal = c.calibration, ok = cal.passed ?? cal.within_tolerance;
    const sp = el("span", { class: ok ? "ok" : (cal.consistent ? "imprecise" : "off_target") });
    const band = cal.pass_band != null ? `（±${fmt(cal.pass_band, 2)}）` : "";
    sp.textContent = (ok ? "✓ 通过" : (cal.consistent ? "✗ 未通过（在合成误差内）" : "✗ 偏离目标")) + band; return sp;
  };
  const nameCell = c => el("span", { class: "swname", title: (UI_EN() && c.display_full_en) || c.display_full || nm(c) }, nm(c));
  out.append(swWrap(table(["控制图", "控制限 h", "最终独立验证 ARL₀ ± SE", `通过带 max(${+(100 * (res.rel_tol ?? 0.05)).toFixed(3)}% × 目标, ${res.k_se ?? 3}·SE)`, "运行次数", "迭代"],
    res.charts.map(c => {
      const cal = c.calibration;
      const a = cal.method === "markov_chain" ? `${fmt(cal.arl0, 2)}（数值解）` : `${fmt(cal.arl0, 1)} ± ${fmt(cal.arl0_se ?? 0, 1)}`;
      return [nameCell(c), fmt(c.h, 4), a, mark(c), cal.n_runs, cal.iterations];
    }))));
  if (res.pass_rule) out.append(el("p", { class: "small" }, zhEn(res.pass_rule.zh
    + " 二分法的停止只看校准本身的精度，报告的 ARL₀ 来自停止之后用全新随机流做的独立验证，不参与停止判断（避免“停在碰巧达标的一轮”）。",
    (res.pass_rule.en || res.pass_rule.zh) + " Bisection stops on the calibration's own precision only; the reported ARL₀ comes from an independent validation with fresh random streams after stopping and plays no part in the stopping decision (so it cannot stop on a round that happens to pass).")));
  const notes = el("ul", { class: "small" });
  res.charts.forEach(c => notes.append(el("li", {}, `${nm(c)}：${c.calibration.note}`)));
  out.append(notes);

  // 主结果表：行为偏移，列为控制图
  out.append(el("h2", { style: "margin-top:var(--sp3)" }, `2. ${key === "steady_ced" ? "循环稳态检测延迟" : useCed ? "条件检测延迟 CED" : "各偏移下的 ARL"}（括号内为蒙特卡洛标准误）`));
  const t = el("table"), hr = el("tr");
  hr.append(el("th", { class: "left" }, "δ"));
  res.charts.forEach(c => hr.append(el("th", { class: "swhead", title: (UI_EN() && c.display_full_en) || c.display_full || nm(c) }, nm(c))));   // 短名称；完整参数在悬停提示里
  t.append(hr);
  res.deltas.forEach((d, fi) => {
    const tr = el("tr");
    tr.append(el("td", { class: "left" }, d === 0 ? (key === "arl" ? "0（在控）" : "0（在控 ARL₀）") : String(d)));
    const bst = res.best[fi] || {};
    // δ = 0 一行固定显示复核的在控 ARL₀（从第 1 个点算起）；CED / 循环稳态口径在 δ = 0 时不是 ARL₀
    const k0 = d === 0 ? "arl" : key, s0 = d === 0 ? "se" : sek;
    res.charts.forEach(c => {
      const r = c.rows[fi], v = r[k0];
      const med = res.tau > 1 && d !== 0
        ? ` · 延迟中位数 ${r.ced_median == null ? "—" : fmt(r.ced_median, 1)}（从故障起点算，只计 τ 之后报警的运行）· 报警时刻中位数 ${fmt(r.mrl, 1)}（从第 1 点算）`
        : ` · 中位运行长度 ${fmt(r.mrl, 1)}`;
      const td = el("td", { title: `${nm(c)} · SDRL ${fmt(r.sdrl, 1)}${med} · ${r.n} 次` + (r.arl_markov ? ` · 马尔可夫链 ${fmt(r.arl_markov, 2)}` : "") });
      if (v == null) td.textContent = "—";
      else td.append(document.createTextNode(fmt(v, v >= 100 ? 1 : 2) + " "), el("span", { class: "se" }, `(${fmt(r[s0] ?? 0, 2)})`));
      if (bst.best === c.name || (bst.ties || []).includes(c.name)) { td.style.fontWeight = "700"; if (bst.significant === false) td.title += " · 与最小值的差在误差内（并列）"; }
      tr.append(td);
    });
    t.append(tr);
  });
  out.append(swWrap(t), el("p", { class: "small" },
    "粗体为该偏移下数值最小（检出最快）的图，以及与它的成对差在 2 倍标准误以内、视为并列的图（没有做多重比较校正）；δ = 0 一行是用独立随机数复核的在控 ARL₀。把鼠标停在表头上可看控制图的全部参数，停在单元格上可看 SDRL、中位运行长度和马尔可夫链参考值。"
    + (key === "steady_ced" ? ` 故障从第 τ = ${res.tau} 个点开始，表中为循环稳态检测延迟（τ 前误报后重置继续）。`
       : useCed ? ` 故障从第 τ = ${res.tau} 个点开始，表中为条件检测延迟。` : "")
    + ((res.best || []).some(b => (b.unranked || []).length)
       ? zhEn(` 没有校准到目标 ARL₀ 的图（${[...new Set(res.best.flatMap(b => b.unranked || []))].map(n => nm(res.charts.find(c => c.name === n) || { name: n })).join("、")}）误报水平不同，不参与排名、不加粗。`,
              ` Charts not calibrated to the target ARL₀ (${[...new Set(res.best.flatMap(b => b.unranked || []))].map(n => nm(res.charts.find(c => c.name === n) || { name: n })).join(", ")}) have a different false-alarm level, so they are not ranked or set in bold.`)
       : "")));

  // 曲线
  const plotBox = el("div");
  const logL = el("label", { style: "display:flex;gap:var(--sp2);align-items:center;margin:var(--sp2) 0 0" });
  const logC = el("input", { type: "checkbox", style: "width:auto" }); logC.checked = true;
  logL.append(logC, document.createTextNode("纵轴用对数刻度"));
  const draw = () => { plotBox.innerHTML = ""; plotBox.append(figure("ARL 曲线（ARL 随偏移量变化）", sweepPlot(res, logC.checked))); };
  logC.onchange = draw;
  out.append(el("h2", { style: "margin-top:var(--sp3)" }, "3. ARL 曲线"), logL, plotBox);
  draw();
  // 期刊图版：曲线放到最前面，后面才是校准表和结果表
  if (typeof Plates !== "undefined") { const h = logL.previousElementSibling; if (h) h.remove(); const ins = out.querySelector(":scope > .insight"); if (ins) ins.after(plotBox, logL); }

  const acts = el("div", { class: "actions" });
  const bc = el("button", {}, "下载 CSV"), bl = el("button", {}, "下载 LaTeX 表");
  bc.onclick = () => sweepDownload("csv"); bl.onclick = () => sweepDownload("latex");
  acts.append(bc, bl);
  out.append(acts, el("p", { class: "small" }, "LaTeX 为 booktabs 三线表（导言区需 \\usepackage{booktabs}）；CSV 为长表，每行一个控制图 × 偏移。"));
}

async function sweepRun() {
  const btn = $("swRun"), msg = $("swMsg");
  let req;
  try { req = sweepRequest(); } catch (e) { return fail(btn, msg, e); }
  if (!req.charts.length) return fail(btn, msg, new Error("请先在“单条路径与 ARL”页选择至少一个控制图"));
  busy(btn, msg, "正在校准控制限并扫描偏移，请稍候……");
  try {
    const res = await (typeof runJob === "function" ? runJob("sweep", "/api/sweep", req, msg) : post("/api/sweep", req));
    sweepLast = res; btn.disabled = false;
    msg.className = "msg";
    msg.textContent = zhEn(`用时 ${res.seconds} 秒 · ${procLabel(res.process)} · 故障：${faultLabel(res.fault_type)}`, `${res.seconds} s · ${procLabel(res.process)} · fault: ${faultLabel(res.fault_type)}`)
      + (res.tau > 1 ? zhEn(`，从第 ${res.tau} 点开始`, `, starting at point ${res.tau}`) : "")
      + zhEn(` · 目标 ARL₀ ${res.target_arl0} · 种子 ${res.config.seed}`, ` · target ARL₀ ${res.target_arl0} · seed ${res.config.seed}`);
    sweepRender(res);
  } catch (e) { fail(btn, msg, e); }
}

// ---------------------------------------------------------------- 界面
function sweepInit() {
  const box = $("sweepBox");
  if (!box || sweepInited) return;
  sweepInited = true;
  box.innerHTML = "";
  const grid = el("div", { class: "grid2" }), left = el("section"), right = el("section");
  const p1 = el("div", { class: "panel" });
  p1.append(el("h2", {}, "设置"));
  const sum = el("p", { class: "small", id: "swSummary" });
  const gotoSim = el("button", { class: "btn-small" }, "改过程、故障或控制图");
  gotoSim.onclick = () => (typeof goPage === "function" ? goPage("sim") : null);
  p1.append(sum, gotoSim);

  const fld = (label, input, id) => { const d = el("div"); d.append(el("label", { for: id }, label), input); return d; };
  const num = (id, value, attrs = {}) => el("input", { id, type: "number", value, ...attrs });
  const sel = (id, opts, value) => { const s = el("select", { id }); opts.forEach(([v, t]) => s.append(el("option", { value: v }, t))); s.value = value; return s; };

  const target = num("swTarget", 370, { step: "10", min: "10", max: "2000" });
  target.addEventListener("input", () => { target.dataset.touched = "1"; });
  // 相对容差（% 目标）：和“单条路径与 ARL”页同一判据 |ARL₀ − 目标| ≤ max(容差 × 目标, 3·SE)；下面直接写出这次的通过带
  const tol = num("swTol", 5, { step: "1", min: "0.1", max: "50" });
  const r1 = el("div", { class: "row" });
  r1.append(fld("目标 ARL₀（单变量 370、多元 200）", target, "swTarget"), fld("相对容差（% 目标）", tol, "swTol"));
  const bandNote = el("p", { class: "small", id: "swBand" });
  const syncBand = () => {
    const T = +target.value, rt = +tol.value;
    bandNote.textContent = (T > 0 && rt > 0)
      ? `通过判据：|ARL₀ − 目标| ≤ max(${rt}% × 目标, 3 × SE)。目标 ${T} 时通过带至少 ±${+(rt / 100 * T).toFixed(2)}；`
        + "SE 是独立验证的蒙特卡洛标准误，精度越低 SE 越大，通过带也跟着放宽到 ±3·SE（结果表里写出每张图实际的通过带）。“单条路径与 ARL”页用同一判据。"
      : "请填正的目标 ARL₀ 和相对容差。";
  };
  target.addEventListener("input", syncBand); tol.addEventListener("input", syncBand); syncBand();

  const method = sel("swMethod", SWEEP_METHODS.map(m => [m[0], m[1]]), "mc_bisect");
  const mnote = el("p", { class: "small", id: "swMethodNote" });
  const syncNote = () => { mnote.textContent = (SWEEP_METHODS.find(m => m[0] === method.value) || [])[2] || ""; };
  method.onchange = syncNote;

  const fault = sel("swFault", [["sim", "沿用“单条路径与 ARL”页的故障"], ["mean_shift", "均值偏移 x+δ"], ["sd_scale", "标准差放大 x·(1+δ)"],
                               ["variance_scale", "方差放大 x·√(1+δ)"], ["drift", "线性漂移"]], "sim");
  // 引擎支持的全部故障类型（/api/faults），取不到时保留上面五项
  fetch("/api/faults").then(r => r.ok ? r.json() : null).then(j => {
    if (!j) return;
    const have = new Set([...fault.options].map(o => o.value));
    (j.faults || []).forEach(f => { if (f.type !== "none" && !have.has(f.type)) fault.append(el("option", { value: f.type }, pickLang(f, "name_zh") + (f.multivariate_only ? zhEn("（多元）", " (multivariate)") : ""))); });
  }).catch(() => {});
  const tau = sel("swTau", [["1", "τ = 1：零状态 ARL（论文常用）"], ["sim", "沿用“单条路径与 ARL”页的 τ：条件 CED（τ 前没有误报的运行）"],
                            ["cyclic", "沿用“单条路径与 ARL”页的 τ：循环稳态（τ 前误报后重置继续）"]], "1");
  fault.onchange = sweepSummary;
  const r2 = el("div", { class: "row" });
  r2.append(fld("故障类型", fault, "swFault"), fld("故障起点", tau, "swTau"));

  const r3 = el("div", { class: "row" });
  r3.append(fld("δ 起点", num("swStart", 0, { step: "0.25" }), "swStart"),
            fld("δ 终点", num("swStop", 3, { step: "0.25" }), "swStop"),
            fld("步长", num("swStep", 0.25, { step: "0.05", min: "0.01" }), "swStep"));
  const prec = sel("swPrecision", SWEEP_PRECISION, "std");

  const acts = el("div", { class: "actions" });
  const run = el("button", { class: "primary", id: "swRun" }, "一键校准并扫描");
  run.onclick = sweepRun;
  acts.append(run);
  const msg = el("div", { class: "msg", id: "swMsg" });

  p1.append(r1, bandNote, fld("校准方法", method, "swMethod"), mnote, r2,
            el("label", {}, "偏移网格（δ = 0 的在控行会自动加入）"), r3,
            fld("精度", prec, "swPrecision"), acts, msg,
            el("p", { class: "small" }, "各图先校准到同一 ARL₀（误报率相同），再在同一批随机路径上比较 ARL₁，比较才公平。多元过程 δ 为马氏距离。"),
            el("p", { class: "small" }, "精度缺省为“标准”。快速精度每图只有几千次运行，ARL₀ = 370 时 SE 约 6–12，通过带会放宽到 ±3·SE；"
              + "单变量独立同分布过程可改用马尔可夫链校准（数值解，没有抽样误差）。"),
            el("p", { class: "small" }, "零状态 ARL（τ = 1）：控制图从初值开始、故障从第 1 点就存在；条件 CED（τ > 1）只统计 τ 前没误报的运行；"
              + "循环稳态则在 τ 前误报后重置继续，所有运行都计入。三者数值不同，哪个更大因图而异（例如从 0 起步的 CUSUM 零状态可能比稳态更慢），论文里要写明口径。"));
  left.append(p1);
  const p2 = el("div", { class: "panel" });
  p2.append(el("div", { id: "swOut" }, ""));
  p2.querySelector("#swOut").append(el("p", { class: "small" }, "设好后点“一键校准并扫描”。结果包括校准汇总、ARL 表、ARL 曲线和智能解读，可下载 CSV 与 LaTeX 表，也可以点结果上方的“＋ 加入报告”。"));
  right.append(p2);
  grid.append(left, right);
  box.append(grid);
  // 结果上方的“＋ 加入报告”（与其他页同一套：report.js 的 REP_TARGETS / attachRepBar；旧结果或计算中不能加入，见 resultstate.js）
  if (typeof REP_TARGETS !== "undefined" && REP_TARGETS.swOut && typeof attachRepBar === "function") attachRepBar("swOut");
  syncNote(); sweepDefaultTarget(); sweepSummary();
  if ($("dim")) $("dim").addEventListener("change", () => { sweepDefaultTarget(); sweepSummary(); });
  if ($("simSettings")) $("simSettings").addEventListener("change", () => { sweepDefaultTarget(); sweepSummary(); });
  document.addEventListener("pageshown", (e) => { if (e.detail && e.detail.name === "sweep") { sweepDefaultTarget(); sweepSummary(); } });
document.addEventListener("langchange", () => { if ($("swSummary")) queueMicrotask(sweepSummary); });   // 等界面文字换完再读故障名称
}

if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", sweepInit);
else sweepInit();
