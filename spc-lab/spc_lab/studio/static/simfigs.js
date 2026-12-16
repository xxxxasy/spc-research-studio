"use strict";
/* ============================================================================================
 * simfigs.js：仿真实验的“生成图表”面板（论文常用的 SPC 模拟研究图）。
 *
 * 面板跟着共用设置走：在“模拟与 ARL”“偏移扫描”“多图对比”三页之间切换时移到当前页最下方。
 * 勾选要做的图 → 点“生成图表” → 图按网格排列，每张有图注和统一的“导出 ▾”菜单（figure()）；
 * 图都放在 .figure 里，项目导出会自动收集。
 *
 * 数据来源：
 *   · /api/simfigs（simfigs.py）：ARL₁ / SDRL 曲线、参数热图、调参曲线、运行长度分布、变点 τ 下的检测延迟、
 *     ARL₀ 校准收敛、多元按方向的 ARL 与贡献图；
 *   · 复用已有结果（默认开）：最近一次“偏移扫描”与当前设置相同时直接用它画 ARL 曲线和结果表；
 *     “偏移扫描”“蒙特卡洛 ARL”“多图对比”里已校准的控制限传给后端，不再重新校准；
 *     “单条路径演示”的结果直接用来画报警位置图（没有时调用 /api/path）。
 *
 * 画图只用 svgEl 和 figstyle.js 的约定（白底边框 → 绘图区、浅灰线 → 网格、var(--bad) 虚线 → 控制限、
 * var(--orange) → 故障起点、调色板颜色 → var(--fs-cN)），换图表样式时自动跟着变；热图换样式时重画。
 * ========================================================================================== */
(function () {
  if (typeof document === "undefined") return;
  const EN = () => typeof LANG !== "undefined" && LANG === "en";
  const T = (zh, en) => (EN() ? en : zh);
  const SVGNS = "http://www.w3.org/2000/svg";
  const S = (tag, attrs = {}) => { const e = document.createElementNS(SVGNS, tag); for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v); return e; };
  const txt = (svg, x, y, s, attrs = {}) => { const t = S("text", { x, y, ...attrs }); t.textContent = s; svg.append(t); return t; };
  const col = (i) => (typeof color === "function" ? color(i) : ["#0072B2", "#D55E00", "#009E73", "#E69F00", "#CC79A7", "#56B4E9", "#8C6D2C", "#4D4D4D"][i % 8]);
  const nf = (v, d = 2) => (v === null || v === undefined || !Number.isFinite(+v)) ? "—" : (Math.abs(v) >= 100 ? String(Math.round(v)) : (+v).toFixed(d));
  const short = (s, n = 24) => (s && s.length > n ? s.slice(0, n - 1) + "…" : (s || ""));
  const FIGS = [
    ["arl", "ARL₁ 与 SDRL 随偏移量变化（±2 MCSE 误差线）", "ARL₁ and SDRL vs shift size (±2 MCSE error bars)"],
    ["table", "结果表（三线表）", "Results table (booktabs)"],
    ["heatmap", "ARL 热图（两个参数）", "ARL heatmap over two parameters"],
    ["tuning", "调参曲线：ARL₁ 随 λ 或 k 变化", "Tuning curves: ARL₁ vs λ or k"],
    ["rldist", "运行长度分布：直方图、经验分布、箱线与小提琴图", "Run-length distribution: histogram, ECDF, box and violin"],
    ["delay", "不同变点 τ 下的检测延迟箱线图", "Detection delay by change point τ (box plots)"],
    ["calib", "ARL₀ 校准收敛", "ARL₀ calibration convergence"],
    ["mv", "多元：按偏移方向的 ARL 与报警时的贡献图", "Multivariate: ARL by shift direction and contribution plot"],
    ["path", "单条路径：控制限、故障起点与报警位置", "Sample path with limits, fault onset and alarms"],
  ];
  const DEFAULT_ON = ["arl", "table", "rldist", "delay", "calib"];
  const KEY = "spc-simfigs";
  const prefs = Object.assign({ on: DEFAULT_ON, logY: true, reuse: true, prec: "fast", heat: "lambda_delta", tune: "lambda" },
    (() => { try { return JSON.parse(localStorage.getItem(KEY)) || {}; } catch (e) { return {}; } })());
  const save = () => { try { localStorage.setItem(KEY, JSON.stringify(prefs)); } catch (e) { /* 存不下就算了 */ } };

  // ---------------------------------------------------------------- 记录各接口最近一次的请求与结果（复用用）
  const LAST = {};
  window.SIMFIG_LAST = LAST;
  const pending = {};
  function hook() {
    const rc = window.recordCall, rr = window.recordResult;
    if (rc && rc.__sf) return;
    window.recordCall = function (url, body) { pending[url] = body; if (typeof rc === "function") return rc.apply(this, arguments); };
    window.recordResult = function (url, res) {
      if (/^\/api\/(sweep|arl|compare|path)$/.test(url) && res && !res.text) LAST[url] = { body: pending[url], result: res };
      if (typeof rr === "function") return rr.apply(this, arguments);
    };
    window.recordCall.__sf = window.recordResult.__sf = true;
  }

  // ---------------------------------------------------------------- 当前设置
  function currentReq() {
    const b = typeof base === "function" ? base() : {};
    const f = typeof faultBase === "function" ? faultBase() : { type: "mean_shift", tau: 1 };
    const dEl = document.getElementById("delta");
    f.delta = dEl ? +dEl.value : 1;
    return { ...b, fault: f };
  }
  const same = (a, b) => JSON.stringify(a ?? null) === JSON.stringify(b ?? null);
  function knownHs(req) {
    const hs = {};
    const add = (name, h, body, target) => {
      if (!(h > 0) || !body) return;
      if (!same(body.process, req.process) || +target !== +req.target_arl0) return;
      hs[name] = h;
    };
    const sw = LAST["/api/sweep"];
    if (sw) sw.result.charts.forEach(c => add(c.name, c.h, sw.body, sw.result.target_arl0));
    const ar = LAST["/api/arl"];
    if (ar) (ar.result.results || []).forEach(r => add(r.name, r.h, ar.body, ar.result.target_arl0));
    const cp = LAST["/api/compare"];
    if (cp && cp.result.mode === "simulation") (cp.result.results || []).forEach(r => add(r.name, r.h, cp.body, cp.result.target_arl0));
    return hs;
  }
  // 最近一次偏移扫描和当前设置相同 → 直接用它的 ARL、SE、SDRL 画曲线和结果表
  function sweepAsArl(req) {
    const sw = LAST["/api/sweep"] || (typeof sweepLast !== "undefined" && sweepLast ? { body: null, result: sweepLast } : null);
    if (!sw || !sw.body) return null;
    const b = sw.body, r = sw.result;
    if (!same(b.process, req.process) || !same(b.charts, req.charts) || +r.target_arl0 !== +req.target_arl0) return null;
    if ((b.fault || {}).type !== (req.fault.type === "none" ? "mean_shift" : req.fault.type)) return null;
    const ced = r.metric !== "arl";
    return { deltas: r.deltas, metric: ced ? "ced" : "arl", tau: r.tau, target_arl0: r.target_arl0, fault_type: r.fault_type,
      n: r.sizes.n_oc, reused: true, charts: r.charts.map(c => ({ name: c.display || c.name, h: c.h, rows: c.rows.map(o => ({
        delta: o.delta, arl: o.arl, se: o.se, sdrl: o.sdrl, sdrl_se: null, mrl: o.mrl, ced: ced ? (o.steady_ced ?? o.ced) : null,
        ced_se: ced ? (o.steady_ced_se ?? o.ced_se) : null })) })) };
  }

  // ---------------------------------------------------------------- 画图小工具
  function logTicks(lo, hi) {   // lo、hi 为 log10 值
    const out = [];
    for (let e = Math.floor(lo); e <= Math.ceil(hi); e++) [1, 2, 5].forEach(m => { const v = m * 10 ** e; const l = Math.log10(v); if (l >= lo - 1e-9 && l <= hi + 1e-9) out.push(v); });
    return out.length >= 2 ? out : [10 ** lo, 10 ** hi];
  }
  function niceTicks(lo, hi, n = 5) {
    const span = hi - lo || 1, step0 = span / n, mag = 10 ** Math.floor(Math.log10(step0));
    const step = [1, 2, 2.5, 5, 10].map(m => m * mag).find(s => s >= step0) || step0;
    const out = []; for (let v = Math.ceil(lo / step) * step; v <= hi + step * 1e-9; v += step) out.push(+v.toPrecision(10));
    return out;
  }
  const tickLabel = (v) => (Math.abs(v) >= 1000 ? (+v).toExponential(0).replace("e+", "e") : String(+(+v).toPrecision(4)));
  /* 一个绘图区：frame（白底浅边）+ 网格 + 刻度 + 轴标题。返回 {X, Y}。box = [x, y, w, h]（绘图区）。 */
  function axes(svg, box, o) {
    const [x0, y0, w, h] = box;
    const xl = o.logX ? Math.log10(o.xlo) : o.xlo, xh = o.logX ? Math.log10(o.xhi) : o.xhi;
    const yl = o.logY ? Math.log10(o.ylo) : o.ylo, yh = o.logY ? Math.log10(o.yhi) : o.yhi;
    const X = v => x0 + w * (((o.logX ? Math.log10(Math.max(v, 1e-12)) : v) - xl) / (xh - xl || 1));
    const Y = v => y0 + h * (1 - (((o.logY ? Math.log10(Math.max(v, 1e-12)) : v) - yl) / (yh - yl || 1)));
    svg.append(S("rect", { x: x0, y: y0, width: w, height: h, fill: "#fff", stroke: "#dfe5e0" }));
    const yt = o.yTicks || (o.logY ? logTicks(yl, yh) : niceTicks(o.ylo, o.yhi, o.nY || 5));
    yt.forEach(v => { const y = Y(v); if (y < y0 - 0.5 || y > y0 + h + 0.5) return;
      svg.append(S("line", { x1: x0, x2: x0 + w, y1: y, y2: y, stroke: "#eef2ef" }));
      txt(svg, x0 - 5, y + 4, o.yFmt ? o.yFmt(v) : tickLabel(v), { "text-anchor": "end" }); });
    const xt = o.xTicks || (o.logX ? logTicks(xl, xh) : niceTicks(o.xlo, o.xhi, o.nX || 6));
    xt.forEach(v => { const x = X(v); if (x < x0 - 0.5 || x > x0 + w + 0.5) return;
      if (o.xGrid !== false) svg.append(S("line", { x1: x, x2: x, y1: y0, y2: y0 + h, stroke: "#eef2ef" }));
      txt(svg, x, y0 + h + 14, o.xFmt ? o.xFmt(v) : tickLabel(v), { "text-anchor": "middle" }); });
    if (o.xTitle) txt(svg, x0 + w / 2, y0 + h + 30, o.xTitle, { "text-anchor": "middle", class: "axis-title" });
    if (o.yTitle) { const t = txt(svg, 0, 0, o.yTitle, { "text-anchor": "middle", class: "axis-title", transform: `translate(${x0 - (o.yTitleOff || 40)},${y0 + h / 2}) rotate(-90)` }); t.setAttribute("dy", "0"); }
    if (o.title) txt(svg, x0, y0 - 6, o.title, { class: "lbl" });
    return { X, Y };
  }
  function hLegend(svg, items, x, y, maxW) {   // 横排图例，超宽自动换行
    let cx = x, cy = y;
    items.forEach(it => {
      const w = 30 + Math.min(it.label.length, 26) * 6.4;
      if (cx + w > x + maxW && cx > x) { cx = x; cy += 16; }
      if (it.box) svg.append(S("rect", { x: cx, y: cy - 6, width: 14, height: 9, fill: it.color, stroke: "none" }));
      else {
        svg.append(S("line", { x1: cx, x2: cx + 18, y1: cy - 2, y2: cy - 2, stroke: it.color, "stroke-width": 2, "stroke-dasharray": it.dash || "none" }));
        if (it.marker !== false) svg.append(S("circle", { cx: cx + 9, cy: cy - 2, r: 2.8, fill: it.color }));
      }
      txt(svg, cx + 23, cy + 2, short(it.label, 26));
      cx += w;
    });
    return cy;
  }
  const path = (pts) => pts.map((p, k) => `${k ? "L" : "M"}${p[0].toFixed(1)},${p[1].toFixed(1)}`).join("");
  function errBar(svg, x, y1, y2, c) {
    if (typeof FigStyle !== "undefined") FigStyle.errorBar(svg, x, y1, y2, c, { cap: 3, opacity: 0.75 });
    else svg.append(S("line", { x1: x, x2: x, y1, y2, stroke: c, "stroke-opacity": 0.6 }));
  }
  const lumHex = (h) => { const m = /^#?([0-9a-f]{6})$/i.exec(h || ""); if (!m) return 1; const v = [0, 2, 4].map(k => parseInt(m[1].slice(k, k + 2), 16) / 255); return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]; };
  const cmapAt = (t) => (typeof FigStyle !== "undefined" ? FigStyle.cmap(t) : `rgb(${Math.round(68 + 185 * t)},${Math.round(1 + 230 * t)},${Math.round(84 - 50 * t)})`);
  const svgBox = (W, H) => S("svg", { viewBox: `0 0 ${W} ${H}`, role: "img" });

  // ---------------------------------------------------------------- (1) ARL₁ 与 SDRL
  function drawArl(d, logY) {
    const W = 760, H = 330, T = 46, B = 46, gap = 70, L = 62, R = 16;
    const pw = (W - L - R - gap) / 2, ph = H - T - B;
    const svg = svgBox(W, H);
    const ced = d.metric === "ced";
    const vk = ced ? "ced" : "arl", sk = ced ? "ced_se" : "se";
    const dk = ced ? "ced_sd" : "sdrl", dsk = ced ? "ced_sd_se" : "sdrl_se";
    const xs = d.deltas, xlo = Math.min(...xs), xhi = Math.max(...xs);
    const pad = (xhi - xlo) * 0.04 || 0.5;
    const panel = (k, ek, box, title, withTarget) => {
      const vals = d.charts.flatMap(c => c.rows.flatMap(r => [r[k], r[k] != null && r[ek] ? r[k] + 2 * r[ek] : null])).filter(v => v > 0);
      if (withTarget && !ced) vals.push(d.target_arl0);
      if (!vals.length) return;
      let lo = Math.min(...vals), hi = Math.max(...vals);
      if (logY) { lo = Math.max(0.8, lo * 0.8); hi *= 1.3; } else { lo = 0; hi *= 1.08; }
      const { X, Y } = axes(svg, box, { xlo: xlo - pad, xhi: xhi + pad, ylo: lo, yhi: hi, logY, xTicks: xs.length <= 9 ? xs : null,
        xTitle: T("偏移量 δ", "Shift size δ"), yTitle: title, title: logY ? T("对数纵轴", "log scale") : "" });
      if (withTarget && !ced && d.target_arl0 <= hi) {
        svg.append(S("line", { x1: box[0], x2: box[0] + box[2], y1: Y(d.target_arl0), y2: Y(d.target_arl0), stroke: "var(--bad)", "stroke-dasharray": "6 3" }));
        txt(svg, box[0] + box[2] - 4, Y(d.target_arl0) - 4, `ARL₀ = ${d.target_arl0}`, { "text-anchor": "end", class: "lbl", fill: "var(--bad)" });
      }
      const nC = d.charts.length;
      d.charts.forEach((c, i) => {
        const cc = col(i), off = (i - (nC - 1) / 2) * 2.5;
        const pts = c.rows.filter(r => r[k] > 0);
        pts.forEach(r => { if (r[ek] > 0) errBar(svg, X(r.delta) + off, Y(Math.max(r[k] - 2 * r[ek], logY ? lo : 0)), Y(Math.min(r[k] + 2 * r[ek], hi)), cc); });
        svg.append(S("path", { d: path(pts.map(r => [X(r.delta) + off, Y(r[k])])), fill: "none", stroke: cc, "stroke-width": 1.7 }));
        pts.forEach(r => svg.append(S("circle", { cx: X(r.delta) + off, cy: Y(r[k]), r: 3, fill: cc, stroke: "#fff", "stroke-width": 0.8 })));
      });
    };
    panel(vk, sk, [L, T, pw, ph], ced ? T("条件检测延迟 CED", "Conditional expected delay") : "ARL", true);
    panel(dk, dsk, [L + pw + gap, T, pw, ph], ced ? T("延迟的标准差", "SD of delay") : "SDRL", false);
    hLegend(svg, d.charts.map((c, i) => ({ label: c.name, color: col(i) })), L, 14, W - L - R);
    return svg;
  }
  function capArl(d) {
    const ced = d.metric === "ced";
    return T(`各控制图的${ced ? "条件检测延迟 CED" : " ARL"}（左）与${ced ? "延迟标准差" : " SDRL"}（右）随偏移量 δ 的变化。所有控制图先校准到 ARL₀ = ${d.target_arl0}，`
      + `失控评价对各图用同一批随机路径（成对设计），每个点 ${d.n} 次重复；竖线为 ±2 倍蒙特卡洛标准误${d.reused ? "（SDRL 的标准误未保存，不画）" : ""}。`
      + (ced ? `故障从第 τ = ${d.tau} 个点开始，只统计 τ 前未误报的运行。` : "") + (d.reused ? " 数据取自最近一次“偏移扫描”。" : ""),
      `${ced ? "Conditional expected delay" : "ARL"} (left) and ${ced ? "SD of the delay" : "SDRL"} (right) versus shift size δ. All charts are calibrated to ARL₀ = ${d.target_arl0}; `
      + `out-of-control runs use common random numbers across charts (paired design), ${d.n} replications per point; bars show ±2 Monte Carlo standard errors.`
      + (ced ? ` The fault starts at τ = ${d.tau}; only runs without a false alarm before τ count.` : "") + (d.reused ? " Data from the latest shift sweep." : ""));
  }

  // ---------------------------------------------------------------- (9) 三线表
  function drawTable(d) {
    const ced = d.metric === "ced", vk = ced ? "ced" : "arl", sk = ced ? "ced_se" : "se";
    const ds = d.deltas, nC = d.charts.length;
    const W = 760, c0 = 190, c1 = 70, cw = Math.max(52, (W - 20 - c0 - c1) / ds.length);
    const rowH = 24, top = 22, H = top + 30 + rowH * (nC + 1) + 44;
    const svg = svgBox(W, H);
    const x0 = 10, x1 = x0 + c0 + c1 + cw * ds.length;
    const best = ds.map((_, j) => Math.min(...d.charts.map(c => (c.rows[j] && c.rows[j][vk] > 0 && c.rows[j].delta !== 0) ? c.rows[j][vk] : Infinity)));
    txt(svg, x0, 14, T(`表：各控制图的 ${ced ? "CED" : "ARL"}（括号内为标准误）`, `Table: ${ced ? "CED" : "ARL"} of each chart (standard error in parentheses)`), { class: "lbl" });
    const rule = (y, w) => svg.append(S("line", { x1: x0, x2: x1, y1: y, y2: y, stroke: "#222222", "stroke-width": w }));
    rule(top, 1.4);
    const hy = top + 18;
    txt(svg, x0 + 4, hy, T("控制图", "Chart"));
    txt(svg, x0 + c0 + c1 / 2, hy, "h", { "text-anchor": "middle" });
    ds.forEach((v, j) => txt(svg, x0 + c0 + c1 + cw * (j + 0.5), hy, `δ = ${v}`, { "text-anchor": "middle" }));
    rule(top + 26, 0.8);
    d.charts.forEach((c, i) => {
      const y = top + 26 + rowH * (i + 0.75);
      txt(svg, x0 + 4, y, short(c.name, 28));
      txt(svg, x0 + c0 + c1 / 2, y, nf(c.h, 3), { "text-anchor": "middle" });
      c.rows.forEach((r, j) => {
        const t = txt(svg, x0 + c0 + c1 + cw * (j + 0.5), y, r[vk] == null ? "—" : `${nf(r[vk], r[vk] < 10 ? 2 : 1)} (${nf(r[sk], r[sk] < 1 ? 2 : 1)})`, { "text-anchor": "middle" });
        if (r[vk] != null && r[vk] === best[j]) t.setAttribute("font-weight", "700");
      });
    });
    const yb = top + 26 + rowH * nC + 8;
    rule(yb, 1.4);
    const note = T(`注：ARL₀ 校准到 ${d.target_arl0}；每格 ${d.n} 次重复；粗体为该偏移下最小值（δ = 0 一列为在控 ARL₀，不比较）。`,
      `Note: ARL₀ calibrated to ${d.target_arl0}; ${d.n} replications per cell; bold marks the smallest value at each shift (δ = 0 is the in-control ARL₀).`);
    txt(svg, x0, yb + 18, note, { "font-size": "10.5" });
    return svg;
  }

  // ---------------------------------------------------------------- (2) 热图
  function drawHeat(d) {
    const rows = d.values, cols = d.cols, nR = rows.length, nCo = cols.length;
    const W = 760, L = 70, R = 96, T0 = 30, B = 48;
    const cw = (W - L - R) / nCo, ch = Math.min(40, Math.max(26, 260 / nR)), H = T0 + ch * nR + B;
    const svg = svgBox(W, H);
    const all = d.cells.flat().map(c => c.arl).filter(v => v > 0);
    const lo = Math.log10(Math.min(...all)), hi = Math.log10(Math.max(...all));
    const tt = v => (hi - lo < 1e-9 ? 0.5 : (Math.log10(v) - lo) / (hi - lo));
    const rowName = d.param === "lambda" ? "λ" : "k", colName = d.col_param === "L" ? "L" : "δ";
    // 每列最小值（λ × δ、k × δ：该偏移下的最优参数）；λ × L：接近目标 ARL₀ 的格子
    const bestRow = cols.map((_, j) => { let b = -1, bv = Infinity; d.cells.forEach((r, i) => { if (r[j].arl > 0 && r[j].arl < bv) { bv = r[j].arl; b = i; } }); return b; });
    d.cells.forEach((r, i) => r.forEach((c, j) => {
      const x = L + cw * j, y = T0 + ch * i;
      const fill = c.arl > 0 ? cmapAt(tt(c.arl)) : "#cccccc";
      svg.append(S("rect", { x, y, width: cw, height: ch, fill, stroke: "none", "data-sf-cell": "1" }));
      const t = txt(svg, x + cw / 2, y + ch / 2 + 4, c.arl > 0 ? nf(c.arl, c.arl < 10 ? 2 : 1) : "—", { "text-anchor": "middle" });
      t.style.fill = lumHex(fill) < 0.45 ? "#ffffff" : "#1a1a1a";
      const mark = d.col_param === "L" ? (c.arl > 0 && Math.abs(c.arl - d.target_arl0) / d.target_arl0 <= 0.1) : bestRow[j] === i;
      if (mark) { t.setAttribute("font-weight", "700"); svg.append(S("rect", { x: x + 1.5, y: y + 1.5, width: cw - 3, height: ch - 3, fill: "none", stroke: "#111111", "stroke-width": 1.4 })); }
    }));
    rows.forEach((v, i) => txt(svg, L - 6, T0 + ch * (i + 0.5) + 4, String(v), { "text-anchor": "end" }));
    cols.forEach((v, j) => txt(svg, L + cw * (j + 0.5), T0 + ch * nR + 15, String(v), { "text-anchor": "middle" }));
    txt(svg, L + (W - L - R) / 2, T0 + ch * nR + 33, colName === "L" ? T("控制限倍数 L", "Limit multiplier L") : T("偏移量 δ", "Shift size δ"), { "text-anchor": "middle", class: "axis-title" });
    txt(svg, 0, 0, d.param === "lambda" ? T("平滑系数 λ", "Smoothing λ") : T("参考值 k", "Reference value k"),
      { "text-anchor": "middle", class: "axis-title", transform: `translate(${L - 46},${T0 + ch * nR / 2}) rotate(-90)` });
    txt(svg, L, T0 - 10, `${d.col_param === "L" ? (d.delta ? `ARL (δ = ${d.delta})` : "ARL₀") : (d.metric === "ced" ? "CED" : "ARL₁")}` + T("（颜色为对数刻度）", " (log colour scale)"), { class: "lbl" });
    // 色标
    const cbx = W - R + 22, cby = T0, cbh = ch * nR, cbw = 12, id = "sfcb" + Math.random().toString(36).slice(2, 8);
    const defs = S("defs"), lg = S("linearGradient", { id, x1: 0, y1: 1, x2: 0, y2: 0 });
    for (let k = 0; k <= 10; k++) lg.append(S("stop", { offset: k / 10, "stop-color": cmapAt(k / 10) }));
    defs.append(lg); svg.prepend(defs);
    svg.append(S("rect", { x: cbx, y: cby, width: cbw, height: cbh, fill: `url(#${id})`, stroke: "none" }));
    logTicks(lo, hi).forEach(v => { const y = cby + cbh * (1 - tt(v)); if (y < cby - 0.5 || y > cby + cbh + 0.5) return;
      svg.append(S("line", { x1: cbx + cbw, x2: cbx + cbw + 3, y1: y, y2: y, stroke: "#555555" })); txt(svg, cbx + cbw + 6, y + 4, tickLabel(v)); });
    return svg;
  }
  function capHeat(d) {
    const m = d.method === "markov" ? T("Brook–Evans 马尔可夫链（无蒙特卡洛误差）", "the Brook–Evans Markov chain (no Monte Carlo error)") : T("蒙特卡洛", "Monte Carlo");
    if (d.col_param === "L") return T(`EWMA 在 λ × L 网格上的 ${d.delta ? "ARL（δ = " + d.delta + "）" : "在控 ARL₀"}，用${m}计算；控制限不校准，L 即标准化统计量的控制限。加框的格子与目标 ARL₀ = ${d.target_arl0} 相差不超过 10%。`,
      `EWMA ${d.delta ? "ARL at δ = " + d.delta : "in-control ARL₀"} over a λ × L grid, computed with ${m}; limits are not calibrated (L is the limit of the standardized statistic). Framed cells are within 10% of the target ARL₀ = ${d.target_arl0}.`);
    const nm = d.param === "lambda" ? "EWMA 的 λ" : "CUSUM 的 k", nmEn = d.param === "lambda" ? "EWMA λ" : "CUSUM k";
    return T(`${nm} × 偏移量 δ 的 ${d.metric === "ced" ? "CED" : "ARL₁"}：每个参数值先校准到 ARL₀ = ${d.target_arl0}，用${m}计算。加框的格子是该偏移下最快的参数值。`,
      `${d.metric === "ced" ? "CED" : "ARL₁"} over ${nmEn} × shift δ: each parameter value is calibrated to ARL₀ = ${d.target_arl0}, computed with ${m}. Framed cells mark the fastest parameter at each shift.`);
  }

  // ---------------------------------------------------------------- (6) 调参曲线
  function drawTuning(d, logY) {
    const W = 760, H = 320, L = 64, R = 20, T0 = 40, B = 46;
    const svg = svgBox(W, H);
    const vals = d.cells.flat().map(c => c.arl).filter(v => v > 0);
    let lo = Math.min(...vals), hi = Math.max(...vals);
    if (logY) { lo = Math.max(0.8, lo * 0.8); hi *= 1.3; } else { lo = 0; hi *= 1.08; }
    const xs = d.values, pad = (Math.max(...xs) - Math.min(...xs)) * 0.03 || 0.05;
    const { X, Y } = axes(svg, [L, T0, W - L - R, H - T0 - B], { xlo: Math.min(...xs) - pad, xhi: Math.max(...xs) + pad, ylo: lo, yhi: hi, logY,
      xTitle: d.param === "lambda" ? T("EWMA 平滑系数 λ", "EWMA smoothing λ") : T("CUSUM 参考值 k", "CUSUM reference value k"),
      yTitle: d.metric === "ced" ? "CED" : "ARL₁", title: logY ? T("对数纵轴", "log scale") : "" });
    d.deltas.forEach((dl, j) => {
      const cc = col(j), pts = d.values.map((v, i) => [v, d.cells[i][j]]).filter(p => p[1].arl > 0);
      pts.forEach(p => { if (p[1].se > 0) errBar(svg, X(p[0]), Y(Math.max(p[1].arl - 2 * p[1].se, logY ? lo : 0)), Y(Math.min(p[1].arl + 2 * p[1].se, hi)), cc); });
      svg.append(S("path", { d: path(pts.map(p => [X(p[0]), Y(p[1].arl)])), fill: "none", stroke: cc, "stroke-width": 1.7 }));
      pts.forEach(p => svg.append(S("circle", { cx: X(p[0]), cy: Y(p[1].arl), r: 2.8, fill: cc })));
      const b = (d.best || [])[j];
      if (b && b.value != null) {
        svg.append(S("circle", { cx: X(b.value), cy: Y(b.arl), r: 6.5, fill: "none", stroke: cc, "stroke-width": 1.3 }));
        txt(svg, X(b.value) + 8, Y(b.arl) - 7, `${d.param === "lambda" ? "λ" : "k"}* = ${b.value}`, { class: "lbl", fill: cc });
      }
    });
    hLegend(svg, d.deltas.map((v, j) => ({ label: `δ = ${v}`, color: col(j) })), L, 16, W - L - R);
    return svg;
  }
  const capTuning = (d) => T(`调参曲线：${d.param === "lambda" ? "EWMA 的 λ" : "CUSUM 的 k"} 取不同值时的 ${d.metric === "ced" ? "CED" : "ARL₁"}（每个值都先校准到 ARL₀ = ${d.target_arl0}）。`
      + `空心圈标出每个偏移量下的最优参数；${d.method === "markov" ? "用马尔可夫链精确计算" : "蒙特卡洛估计，竖线为 ±2 倍标准误"}。小偏移宜用小 λ（或小 k），大偏移宜用大 λ（或大 k）。`,
    `Tuning curves: ${d.metric === "ced" ? "CED" : "ARL₁"} as ${d.param === "lambda" ? "EWMA λ" : "CUSUM k"} varies, each value calibrated to ARL₀ = ${d.target_arl0}. `
      + `Open circles mark the best value for each shift; ${d.method === "markov" ? "exact Markov-chain values" : "Monte Carlo estimates with ±2 SE bars"}. Small shifts favour small λ (or k), large shifts larger ones.`);

  // ---------------------------------------------------------------- (3) 运行长度分布
  function kde(xs, grid, bw) {
    const n = xs.length, c = 1 / (n * bw * Math.sqrt(2 * Math.PI));
    return grid.map(g => { let s = 0; for (let i = 0; i < n; i++) { const u = (g - xs[i]) / bw; if (u > -6 && u < 6) s += Math.exp(-0.5 * u * u); } return s * c; });
  }
  function drawRl(d, logY) {
    const W = 760, H = 560, L = 62, R = 18, gap = 70;
    const svg = svgBox(W, H);
    const pw = (W - L - R - gap) / 2;
    const all = d.charts.flatMap(c => c.samples);
    const sorted = all.slice().sort((a, b) => a - b);
    const xMax = Math.max(2, sorted[Math.floor(0.99 * (sorted.length - 1))]);
    const logX = xMax / Math.max(1, sorted[0]) > 60;
    // (a) 直方图（阶梯线，共用分箱）
    const nb = 30, edges = logX ? Array.from({ length: nb + 1 }, (_, k) => 10 ** (Math.log10(0.5) + (Math.log10(xMax + 0.5) - Math.log10(0.5)) * k / nb))
      : Array.from({ length: nb + 1 }, (_, k) => 0.5 + (xMax) * k / nb);
    const hist = d.charts.map(c => { const h = new Array(nb).fill(0); c.samples.forEach(v => { let k = edges.findIndex((e, i) => i > 0 && v <= e); if (k < 1) k = v > xMax ? -1 : 1; if (k > 0) h[k - 1]++; });
      return h.map((m, i) => m / c.samples.length / (logX ? 1 : (edges[i + 1] - edges[i]))); });
    const yMax = Math.max(...hist.flat()) * 1.1 || 1;
    const A = axes(svg, [L, 44, pw, 200], { xlo: edges[0], xhi: edges[nb], ylo: 0, yhi: yMax, logX, xTitle: T("运行长度", "Run length"),
      yTitle: logX ? T("比例", "Proportion") : T("密度", "Density"), yFmt: v => (+v).toPrecision(2), title: T("直方图", "Histogram") });
    hist.forEach((h, i) => {
      const pts = []; h.forEach((m, k) => { pts.push([A.X(edges[k]), A.Y(m)], [A.X(edges[k + 1]), A.Y(m)]); });
      svg.append(S("path", { d: path([[A.X(edges[0]), A.Y(0)], ...pts, [A.X(edges[nb]), A.Y(0)]]), fill: col(i), "fill-opacity": 0.12, stroke: col(i), "stroke-width": 1.3 }));
    });
    // (b) 经验分布函数
    const B2 = axes(svg, [L + pw + gap, 44, pw, 200], { xlo: logX ? 1 : 0, xhi: xMax, ylo: 0, yhi: 1, logX, xTitle: T("运行长度", "Run length"),
      yTitle: T("累积比例", "Cumulative proportion"), title: T("经验分布函数", "Empirical CDF") });
    d.charts.forEach((c, i) => {
      const s = c.samples.slice().sort((a, b) => a - b), n = s.length, pts = [[B2.X(logX ? 1 : 0), B2.Y(0)]];
      let k = 0;
      while (k < n && s[k] <= xMax) { let j = k; while (j < n && s[j] === s[k]) j++; pts.push([B2.X(s[k]), B2.Y(k / n)], [B2.X(s[k]), B2.Y(j / n)]); k = j; }
      pts.push([B2.X(xMax), B2.Y(k / n)]);
      svg.append(S("path", { d: path(pts), fill: "none", stroke: col(i), "stroke-width": 1.5 }));
    });
    // (c) 小提琴 + 箱线（横向，每个控制图一行）
    const y0 = 330, ph = H - y0 - 48, rowH = ph / d.charts.length;
    const lo = logX ? 1 : 0, hiX = Math.max(...d.charts.map(c => c.stats.q95 || 1)) * 1.6;
    const C = axes(svg, [L + 120, y0, W - L - R - 120, ph], { xlo: lo, xhi: Math.max(hiX, 2), ylo: 0, yhi: 1, logX, yTicks: [], xTitle: T("运行长度（须为 1.5 倍四分位距，菱形为均值）", "Run length (whiskers 1.5 IQR, diamond = mean)"),
      title: T("小提琴图与箱线图", "Violin and box plots") });
    d.charts.forEach((c, i) => {
      const cy = y0 + rowH * (i + 0.5), cc = col(i), st = c.stats;
      txt(svg, L + 112, cy + 4, short(c.name, 18), { "text-anchor": "end" });
      const tf = v => (logX ? Math.log(v) : v);
      const xs = c.samples.filter(v => v <= Math.max(hiX, 2)).map(tf);
      const sd = Math.sqrt(xs.reduce((a, v) => a + v * v, 0) / xs.length - (xs.reduce((a, v) => a + v, 0) / xs.length) ** 2) || 1;
      const bw = 1.06 * sd * Math.pow(xs.length, -0.2);
      const g = Array.from({ length: 80 }, (_, k) => tf(lo) + (tf(Math.max(hiX, 2)) - tf(lo)) * k / 79);
      const dens = kde(xs, g, bw), dm = Math.max(...dens) || 1, half = rowH * 0.42;
      const inv = v => (logX ? Math.exp(v) : v);
      const up = g.map((v, k) => [C.X(inv(v)), cy - half * dens[k] / dm]), dn = g.slice().reverse().map((v, k) => [C.X(inv(v)), cy + half * dens[g.length - 1 - k] / dm]);
      svg.append(S("path", { d: path([...up, ...dn]) + "Z", fill: cc, "fill-opacity": 0.18, stroke: cc, "stroke-width": 0.9 }));
      const bh = Math.min(10, rowH * 0.18);
      svg.append(S("line", { x1: C.X(Math.max(st.wlo, lo)), x2: C.X(st.q1), y1: cy, y2: cy, stroke: cc, "stroke-width": 1.1 }));
      svg.append(S("line", { x1: C.X(st.q3), x2: C.X(Math.min(st.whi, Math.max(hiX, 2))), y1: cy, y2: cy, stroke: cc, "stroke-width": 1.1 }));
      svg.append(S("rect", { x: C.X(st.q1), y: cy - bh, width: Math.max(1, C.X(st.q3) - C.X(st.q1)), height: 2 * bh, fill: "#fff", stroke: cc, "stroke-width": 1.2 }));
      svg.append(S("line", { x1: C.X(st.median), x2: C.X(st.median), y1: cy - bh, y2: cy + bh, stroke: cc, "stroke-width": 2 }));
      if (st.mean <= Math.max(hiX, 2)) { const mx = C.X(st.mean); svg.append(S("path", { d: `M${mx},${cy - 4}L${mx + 4},${cy}L${mx},${cy + 4}L${mx - 4},${cy}Z`, fill: cc })); }
    });
    hLegend(svg, d.charts.map((c, i) => ({ label: c.name, color: col(i) })), L, 14, W - L - R);
    void logY;
    return svg;
  }
  function capRl(d) {
    const cens = d.charts.some(c => c.censored > 0);
    const rows = d.charts.map(c => `${c.name}: ${T("中位", "median")} ${nf(c.stats.median, 1)}，${T("均值", "mean")} ${nf(c.stats.mean, 1)}`).join("；");
    return T(`${d.delta ? `偏移 δ = ${d.delta}（${d.fault_type}，从第 1 个点起）` : "在控"}时的运行长度分布，每个控制图 ${d.n} 次重复（同一批随机路径）。`
      + `${d.delta ? "" : "在控运行长度近似几何分布，右偏明显，SDRL ≈ ARL。"}${rows}。${cens ? `有运行在 ${d.horizon} 步内没有报警（截断）。` : ""}`,
    `Run-length distribution ${d.delta ? `under a shift δ = ${d.delta} (${d.fault_type}, from the first point)` : "in control"}, ${d.n} replications per chart (common random numbers). `
      + `${d.delta ? "" : "In-control run lengths are close to geometric: strongly right-skewed with SDRL ≈ ARL. "}${rows}.${cens ? ` Some runs did not signal within ${d.horizon} steps (censored).` : ""}`);
  }

  // ---------------------------------------------------------------- (4) 检测延迟箱线图
  function drawDelay(d, logY) {
    const W = 760, H = 340, L = 64, R = 18, T0 = 40, B = 50;
    const svg = svgBox(W, H);
    const nT = d.taus.length, nC = d.charts.length;
    const st = d.charts.flatMap(c => c.by_tau).filter(s => s.n > 0);
    let lo = Math.max(0.8, Math.min(...st.map(s => s.wlo))), hi = Math.max(...st.map(s => Math.max(s.whi, s.mean))) * 1.15;
    if (!logY) lo = 0;
    const gw = (W - L - R) / nT;
    const { Y } = axes(svg, [L, T0, W - L - R, H - T0 - B], { xlo: 0, xhi: nT, ylo: lo, yhi: hi, logY, xTicks: [], xGrid: false,
      yTitle: T("检测延迟（报警时刻 − τ + 1）", "Detection delay (alarm − τ + 1)"), title: logY ? T("对数纵轴", "log scale") : "" });
    d.taus.forEach((tau, k) => {
      txt(svg, L + gw * (k + 0.5), H - B + 15, `τ = ${tau}`, { "text-anchor": "middle" });
      if (k) svg.append(S("line", { x1: L + gw * k, x2: L + gw * k, y1: T0, y2: H - B, stroke: "#eef2ef" }));
    });
    txt(svg, L + (W - L - R) / 2, H - B + 32, T("变点 τ（故障从第 τ 个点开始）", "Change point τ (fault starts at point τ)"), { "text-anchor": "middle", class: "axis-title" });
    const bw = Math.min(26, gw / (nC + 1) * 0.7);
    d.charts.forEach((c, i) => c.by_tau.forEach((s, k) => {
      if (!(s.n > 0)) return;
      const cx = L + gw * (k + 0.5) + (i - (nC - 1) / 2) * gw / (nC + 1), cc = col(i);
      const yy = v => Y(Math.max(v, lo));
      svg.append(S("line", { x1: cx, x2: cx, y1: yy(s.wlo), y2: yy(s.q1), stroke: cc, "stroke-width": 1 }));
      svg.append(S("line", { x1: cx, x2: cx, y1: yy(s.q3), y2: yy(Math.min(s.whi, hi)), stroke: cc, "stroke-width": 1 }));
      [s.wlo, Math.min(s.whi, hi)].forEach(v => svg.append(S("line", { x1: cx - bw / 4, x2: cx + bw / 4, y1: yy(v), y2: yy(v), stroke: cc, "stroke-width": 1 })));
      svg.append(S("rect", { x: cx - bw / 2, y: yy(s.q3), width: bw, height: Math.max(1, yy(s.q1) - yy(s.q3)), fill: cc, "fill-opacity": 0.22, stroke: cc, "stroke-width": 1.1 }));
      svg.append(S("line", { x1: cx - bw / 2, x2: cx + bw / 2, y1: yy(s.median), y2: yy(s.median), stroke: cc, "stroke-width": 2 }));
      (s.outliers || []).filter(v => v <= hi).forEach(v => svg.append(S("circle", { cx, cy: yy(v), r: 1.6, fill: "none", stroke: cc, "stroke-width": 0.7 })));
      const my = yy(s.mean); svg.append(S("path", { d: `M${cx},${my - 4}L${cx + 4},${my}L${cx},${my + 4}L${cx - 4},${my}Z`, fill: "#fff", stroke: cc, "stroke-width": 1 }));
    }));
    hLegend(svg, d.charts.map((c, i) => ({ label: c.name, color: col(i), box: true })), L, 16, W - L - R);
    return svg;
  }
  function capDelay(d) {
    const fa = d.charts.map(c => `${c.name} ${c.by_tau.map(s => s.p_false_before_tau != null ? (100 * s.p_false_before_tau).toFixed(0) + "%" : "—").join("/")}`).join("；");
    return T(`偏移 δ = ${d.delta}（${d.fault_type}）从第 τ 个点开始时的检测延迟分布，只统计 τ 之前没有误报的运行（条件延迟）；每个 τ 模拟 ${d.n} 条路径。箱为四分位数，须为 1.5 倍四分位距，菱形为均值（即 CED）。`
      + `τ 越大，EWMA、CUSUM 越接近条件稳态，零状态（τ = 1）往往偏乐观。τ 前误报比例（按 τ 顺序）：${fa}。`,
    `Detection delay when a shift δ = ${d.delta} (${d.fault_type}) starts at point τ, counting only runs without a false alarm before τ (conditional delay); ${d.n} paths per τ. `
      + `Boxes show quartiles, whiskers 1.5 IQR, diamonds the mean (CED). As τ grows EWMA and CUSUM approach the conditional steady state; the zero-state case (τ = 1) is often optimistic. False-alarm share before τ (in τ order): ${fa}.`);
  }

  // ---------------------------------------------------------------- (5) ARL₀ 校准收敛
  function drawCalib(d) {
    const W = 760, H = 320, L = 64, R = 18, T0 = 44, B = 46, gap = 70;
    const svg = svgBox(W, H);
    const pw = (W - L - R - gap) * 0.6, pw2 = (W - L - R - gap) - pw;
    const tr = d.charts.flatMap(c => c.trace);
    const nMax = Math.max(...tr.map(t => t.n));
    let lo = Math.min(...tr.map(t => t.lo), d.target_arl0), hi = Math.max(...tr.map(t => t.hi), d.target_arl0);
    lo = Math.max(1, lo * 0.9); hi *= 1.05;
    const A = axes(svg, [L, T0, pw, H - T0 - B], { xlo: 20, xhi: nMax, ylo: lo, yhi: hi, logX: true, xTitle: T("重复次数（对数刻度）", "Replications (log scale)"),
      yTitle: T("估计的 ARL₀", "Estimated ARL₀"), title: T("累计均值与 95% 置信带", "Running mean with 95% CI") });
    d.charts.forEach((c, i) => {
      const cc = col(i);
      if (typeof FigStyle !== "undefined") FigStyle.band(svg, c.trace.map(t => [A.X(t.n), A.Y(Math.max(t.lo, lo)), A.Y(Math.min(t.hi, hi))]), cc, { opacity: 0.13 });
      svg.append(S("path", { d: path(c.trace.map(t => [A.X(t.n), A.Y(t.arl)])), fill: "none", stroke: cc, "stroke-width": 1.6 }));
    });
    svg.append(S("line", { x1: L, x2: L + pw, y1: A.Y(d.target_arl0), y2: A.Y(d.target_arl0), stroke: "var(--bad)", "stroke-dasharray": "6 3" }));
    txt(svg, L + pw - 4, A.Y(d.target_arl0) - 5, T(`目标 ${d.target_arl0}`, `target ${d.target_arl0}`), { "text-anchor": "end", class: "lbl", fill: "var(--bad)" });
    // 右：ARL₀(h) 曲线（共同随机数）
    const cv = d.charts.filter(c => c.h_curve && c.h_curve.length);
    if (cv.length) {
      const hs = cv.flatMap(c => c.h_curve.map(p => p[0])), as = cv.flatMap(c => c.h_curve.map(p => p[1])).filter(v => v > 0);
      const rel = cv.flatMap(c => c.h_curve.map(p => p[0] / c.h));
      const B2 = axes(svg, [L + pw + gap, T0, pw2, H - T0 - B], { xlo: Math.min(...rel), xhi: Math.max(...rel), ylo: Math.max(1, Math.min(...as) * 0.9), yhi: Math.max(...as) * 1.1,
        logY: true, xTitle: T("h / h*（h* 为校准结果）", "h / h* (h* = calibrated)"), yTitle: "ARL₀", yTitleOff: 44, title: T("ARL₀ 随控制限变化", "ARL₀ vs control limit") });
      cv.forEach(c => svg.append(S("path", { d: path(c.h_curve.filter(p => p[1] > 0).map(p => [B2.X(p[0] / c.h), B2.Y(p[1])])), fill: "none", stroke: col(d.charts.indexOf(c)), "stroke-width": 1.5 })));
      svg.append(S("line", { x1: B2.X(1), x2: B2.X(1), y1: T0, y2: H - B, stroke: "var(--green)", "stroke-dasharray": "3 3" }));
      svg.append(S("line", { x1: L + pw + gap, x2: L + pw + gap + pw2, y1: B2.Y(d.target_arl0), y2: B2.Y(d.target_arl0), stroke: "var(--bad)", "stroke-dasharray": "6 3" }));
      void hs;
    }
    hLegend(svg, d.charts.map((c, i) => ({ label: c.name, color: col(i), marker: false })), L, 16, W - L - R);
    return svg;
  }
  const capCalib = (d) => T(`ARL₀ 校准收敛：左图是在校准得到的控制限 h* 上，用独立随机流重复 ${d.n} 次时在控 ARL₀ 的累计估计和 95% 置信带，红色虚线为目标 ${d.target_arl0}；`
      + `置信带按 1/√n 收窄，ARL₀ = 370 时要让半宽小于 1 约需 50 万次运行。右图是同一批在控路径（共同随机数）上 ARL₀ 随 h 的变化，绿色虚线为 h*，曲线越陡，控制限越要算准。`
      + d.charts.map(c => `${c.name}: h* = ${nf(c.h, 4)}，ARL₀ ≈ ${nf(c.final && c.final.arl, 1)}`).join("；") + "。",
    `ARL₀ calibration convergence. Left: running in-control ARL₀ estimate and 95% CI over ${d.n} independent replications at the calibrated limit h*; the dashed line is the target ${d.target_arl0}. `
      + `The band shrinks like 1/√n (about 500,000 runs for a half-width of 1 at ARL₀ = 370). Right: ARL₀ as a function of h on one set of in-control paths (common random numbers); the green line marks h*. `
      + d.charts.map(c => `${c.name}: h* = ${nf(c.h, 4)}, ARL₀ ≈ ${nf(c.final && c.final.arl, 1)}`).join("; ") + ".");

  // ---------------------------------------------------------------- (7) 多元
  function drawMvDir(d, logY) {
    const W = 760, H = 320, L = 64, R = 18, T0 = 40, B = 50;
    const svg = svgBox(W, H);
    const g = d.by_direction, nC = d.names.length;
    const vals = g.flatMap(x => x.charts.map(c => c.arl + 2 * (c.se || 0))).filter(v => v > 0);
    const lo = logY ? Math.max(0.8, Math.min(...g.flatMap(x => x.charts.map(c => c.arl))) * 0.7) : 0, hi = Math.max(...vals) * 1.12;
    const gw = (W - L - R) / g.length;
    const { Y } = axes(svg, [L, T0, W - L - R, H - T0 - B], { xlo: 0, xhi: g.length, ylo: lo, yhi: hi, logY, xTicks: [], xGrid: false, yTitle: "ARL₁",
      title: logY ? T("对数纵轴", "log scale") : "" });
    const bw = gw * 0.75 / nC;
    g.forEach((x, k) => {
      txt(svg, L + gw * (k + 0.5), H - B + 15, x.label === "all" ? T("全部变量", "all variables") : x.label, { "text-anchor": "middle" });
      x.charts.forEach((c, i) => {
        if (!(c.arl > 0)) return;
        const bx = L + gw * k + gw * 0.125 + bw * i, cc = col(i);
        svg.append(S("rect", { x: bx, y: Y(c.arl), width: bw * 0.92, height: Math.max(0.5, Y(lo) - Y(c.arl)), fill: cc, "fill-opacity": 0.85, stroke: "none" }));
        if (c.se > 0) errBar(svg, bx + bw * 0.46, Y(Math.max(c.arl - 2 * c.se, lo)), Y(Math.min(c.arl + 2 * c.se, hi)), "#333333");
      });
    });
    txt(svg, L + (W - L - R) / 2, H - B + 32, T("偏移所在的变量（δ 为马氏距离）", "Shifted variable(s) (δ in Mahalanobis units)"), { "text-anchor": "middle", class: "axis-title" });
    hLegend(svg, d.names.map((n, i) => ({ label: n, color: col(i), box: true })), L, 16, W - L - R);
    return svg;
  }
  function drawContrib(c) {
    const W = 760, H = 300, L = 64, R = 18, T0 = 40, B = 46;
    const svg = svgBox(W, H);
    const p = c.obs.length, hi = Math.max(...c.obs, ...c.ewma) * 1.15 || 1;
    const gw = (W - L - R) / p;
    const { Y } = axes(svg, [L, T0, W - L - R, H - T0 - B], { xlo: 0, xhi: p, ylo: 0, yhi: hi, xTicks: [], xGrid: false,
      yTitle: T("贡献 dⱼ（T² 分解）", "Contribution dⱼ (T² decomposition)"), yTitleOff: 44 });
    const bw = gw * 0.34;
    for (let j = 0; j < p; j++) {
      const truth = c.true_vars.includes(j + 1);
      const t = txt(svg, L + gw * (j + 0.5), H - B + 15, `x${j + 1}${truth ? " *" : ""}`, { "text-anchor": "middle" });
      if (truth) t.setAttribute("font-weight", "700");
      [[c.obs[j], 0], [c.ewma[j], 1]].forEach(([v, s]) => {
        const bx = L + gw * j + gw * 0.14 + bw * s;
        svg.append(S("rect", { x: bx, y: Y(v), width: bw * 0.94, height: Math.max(0.5, Y(0) - Y(v)), fill: col(s), "fill-opacity": s ? 0.85 : 0.55, stroke: col(s), "stroke-width": 0.8 }));
      });
    }
    txt(svg, L + (W - L - R) / 2, H - B + 32, T("变量（* 为真实偏移的变量）", "Variable (* = truly shifted)"), { "text-anchor": "middle", class: "axis-title" });
    hLegend(svg, [{ label: T("报警时刻的观测", "Observation at the alarm"), color: col(0), box: true }, { label: T("报警前的 EWMA（λ = 0.2）", "EWMA up to the alarm (λ = 0.2)"), color: col(1), box: true }], L, 16, W - L - R);
    return svg;
  }
  const capMvDir = (d) => T(`多元过程（p = ${d.dim}）中，偏移只发生在某一个变量（x1、x2…）或全部变量同向时各控制图的 ARL₁；偏移大小统一为马氏距离 δ = ${d.delta}，所以各方向难度相当，`
      + `ARL₁ 的差别反映控制图对偏移方向是否敏感（Hotelling T² 只依赖马氏距离，应各方向相同）。每组 ${d.n} 次重复，竖线为 ±2 倍标准误。`,
    `ARL₁ for a ${d.dim}-variable process when the shift is in one variable (x1, x2, …) or in all variables at once; the shift size is fixed at Mahalanobis distance δ = ${d.delta}, `
      + `so differences show directional sensitivity (Hotelling T² depends only on the distance and should be flat). ${d.n} replications per bar; bars show ±2 SE.`);
  const capContrib = (c) => T(`报警时刻的贡献图：故障 ${c.fault}，${c.chart} 在 t = ${c.t_alarm} 报警（故障从 τ = ${c.tau} 开始）。dⱼ = T² − T²₍₋ⱼ₎ = (Σ⁻¹z)ⱼ² / (Σ⁻¹)ⱼⱼ，`
      + `即去掉第 j 个变量后 T² 减少多少，已考虑变量间相关（MYT 分解的无条件项）。用报警前的 EWMA 平滑值通常比单个观测更能指向真实变量（* 标出）。`,
    `Contribution plot at the signal: fault ${c.fault}; ${c.chart} signals at t = ${c.t_alarm} (fault from τ = ${c.tau}). dⱼ = T² − T²₍₋ⱼ₎ = (Σ⁻¹z)ⱼ² / (Σ⁻¹)ⱼⱼ, `
      + `the drop in T² when variable j is removed, accounting for correlation. EWMA-smoothed values before the alarm usually point to the truly shifted variable (*) better than the single observation.`);

  // ---------------------------------------------------------------- (8) 单条路径
  function drawPath(res) {
    const W = 760, L = 62, R = 64, n = res.x.length;
    const charts = res.charts.slice(0, 3), ph = 110, gap = 30, T0 = 24;
    const H = T0 + (ph + gap) * (charts.length + 1) + 18;
    const svg = svgBox(W, H);
    const xs = res.dim > 1 ? res.x.map(r => r[0]) : res.x;
    const tau = res.tau;
    const panel = (y0, series, o) => {
      const fin = series.filter(Number.isFinite);
      let lo = Math.min(...fin), hi = Math.max(...fin);
      if (o.h !== undefined) { hi = Math.max(hi, o.h * 1.15); lo = Math.min(lo, 0); hi = Math.min(hi, Math.max(o.h * 3, ...fin.filter(v => v < o.h * 3))); }
      const pad = (hi - lo) * 0.06 || 1; hi += pad; if (o.h === undefined) lo -= pad;
      const A = axes(svg, [L, y0, W - L - R, ph], { xlo: 1, xhi: n, ylo: lo, yhi: hi, nY: 4, xTitle: o.last ? T("时刻 t", "Time t") : "", yTitle: o.yTitle, yTitleOff: 44, title: o.title });
      if (tau && tau <= n) {
        svg.append(S("rect", { x: A.X(tau), y: y0, width: A.X(n) - A.X(tau), height: ph, fill: "var(--orange)", "fill-opacity": 0.08 }));
        svg.append(S("line", { x1: A.X(tau), x2: A.X(tau), y1: y0, y2: y0 + ph, stroke: "var(--orange)", "stroke-dasharray": "4 3" }));
      }
      if (o.center !== undefined) svg.append(S("line", { x1: L, x2: W - R, y1: A.Y(o.center), y2: A.Y(o.center), stroke: "var(--green)" }));
      svg.append(S("path", { d: path(series.map((v, i) => [A.X(i + 1), A.Y(Math.min(v, hi))])), fill: "none", stroke: o.color, "stroke-width": 1.2 }));
      if (o.h !== undefined) {
        svg.append(S("line", { x1: L, x2: W - R, y1: A.Y(o.h), y2: A.Y(o.h), stroke: "var(--bad)", "stroke-dasharray": "6 3", "stroke-width": 1.2 }));
        txt(svg, W - R + 4, A.Y(o.h) + 4, "UCL", { class: "lbl", fill: "var(--bad)" });
      }
      return A;
    };
    if (tau) txt(svg, L, 14, `τ = ${tau}`, { class: "lbl", fill: "var(--orange)" });
    panel(T0, xs, { color: col(7), center: 0, yTitle: res.dim > 1 ? "x₁" : "x", title: res.dim > 1 ? T(`观测（共 ${res.dim} 个变量，这里画 x₁）`, `Observations (${res.dim} variables; x₁ shown)`) : T("观测", "Observations") });
    charts.forEach((c, i) => {
      const y0 = T0 + (ph + gap) * (i + 1);
      const A = panel(y0, c.stat, { color: col(i), h: c.h, yTitle: T("统计量", "Statistic"), title: c.name, last: i === charts.length - 1 });
      const cap = Math.min(...[c.h * 3, Math.max(...c.stat)]);
      c.alarms.slice(0, 400).forEach(t => svg.append(S("circle", { cx: A.X(t), cy: A.Y(Math.min(c.stat[t - 1], cap)), r: 2.6, fill: "var(--bad)", stroke: "#fff", "stroke-width": 0.7 })));
      const a0 = c.alarms.find(t => !tau || t >= tau);
      if (a0) {
        if (typeof FigStyle !== "undefined") FigStyle.annotate(svg, A.X(a0), A.Y(Math.min(c.stat[a0 - 1], cap)), T(`首次报警 t=${a0}`, `first alarm t=${a0}`), { bounds: [L, y0, W - L - R, ph] });
        if (tau && a0 >= tau) {   // 检测延迟：τ 到首次报警的括线
          const yb = y0 + ph - 8, x1 = A.X(tau), x2 = A.X(a0);
          svg.append(S("path", { d: `M${x1},${yb - 4}L${x1},${yb}L${x2},${yb}L${x2},${yb - 4}`, fill: "none", stroke: "var(--orange)", "stroke-width": 1 }));
          txt(svg, (x1 + x2) / 2, yb - 4, T(`延迟 ${a0 - tau + 1}`, `delay ${a0 - tau + 1}`), { "text-anchor": "middle", class: "lbl", fill: "var(--orange)" });
        }
      }
    });
    return svg;
  }
  function capPath(res) {
    const parts = res.charts.slice(0, 3).map(c => { const a0 = c.alarms.find(t => !res.tau || t >= res.tau);
      const fa = res.tau ? c.alarms.filter(t => t < res.tau).length : 0;
      return `${c.name}: h = ${nf(c.h, 3)}，${a0 ? T(`首次报警 t = ${a0}`, `first alarm t = ${a0}`) + (res.tau ? T(`（延迟 ${a0 - res.tau + 1}）`, ` (delay ${a0 - res.tau + 1})`) : "") : T("没有报警", "no alarm")}` + (fa ? T(`，故障前误报 ${fa} 次`, `, ${fa} false alarm(s) before τ`) : ""); }).join("；");
    return T(`一条模拟路径（${res.process}；${res.fault}）上的观测与控制图统计量。橙色虚线与浅橙底色为故障段（从 τ = ${res.tau ?? "—"} 开始），红色虚线为按 ARL₀ = ${res.target_arl0} 校准的控制限，红点为超限点，括线为检测延迟。${parts}。`
      + "单条路径的报警早晚有偶然性，比较方法请看蒙特卡洛结果。",
    `One simulated path (${res.process}; ${res.fault}) with the observations and chart statistics. The dashed orange line and shading mark the fault (from τ = ${res.tau ?? "—"}), the dashed red line is the limit calibrated to ARL₀ = ${res.target_arl0}, red dots are signals and the bracket shows the detection delay. ${parts}. `
      + "A single path is subject to chance; compare methods with the Monte Carlo results.");
  }

  // ---------------------------------------------------------------- 面板
  let panel = null, out = null, msg = null, lastData = null;
  function mkPanel() {
    const p = el("div", { class: "panel", id: "simFigsPanel" });
    p.append(el("h2", {}, "生成图表"));
    p.append(el("p", { class: "small" }, "勾选要做的图，点“生成图表”。图按论文风格画好，每张右上角有“导出 ▾”（SVG、PNG、PDF），也会收进“项目导出”。已有的偏移扫描结果和已校准的控制限会直接复用，不重复计算。"));
    const boxes = el("div", { class: "sf-checks" });
    FIGS.forEach(([k, zh]) => {
      const lab = el("label", { class: "sf-check" }), cb = el("input", { type: "checkbox", "data-sf": k });
      cb.checked = prefs.on.includes(k);
      cb.onchange = () => { prefs.on = [...boxes.querySelectorAll("input[data-sf]")].filter(x => x.checked).map(x => x.dataset.sf); save(); };
      lab.append(cb, document.createTextNode(zh)); boxes.append(lab);
    });
    p.append(boxes);
    const row1 = el("div", { class: "row" });
    const field = (label, input) => { const d = el("div"); d.append(el("label", {}, label), input); row1.append(d); return input; };
    const dIn = field("偏移量 δ（逗号分隔，空着用默认）", el("input", { id: "sfDeltas", placeholder: "0, 0.25, 0.5, 0.75, 1, 1.5, 2, 3" }));
    const prec = field("精度", el("select", { id: "sfPrec" }));
    [["fast", "快速（几秒）"], ["std", "标准"], ["fine", "精细（较慢）"]].forEach(([v, t]) => prec.append(el("option", { value: v }, t)));
    prec.value = prefs.prec; prec.onchange = () => { prefs.prec = prec.value; save(); };
    const heat = field("热图的两个参数", el("select", { id: "sfHeat" }));
    [["lambda_delta", "EWMA：λ × 偏移量 δ"], ["k_delta", "CUSUM：k × 偏移量 δ"], ["lambda_L", "EWMA：λ × 控制限 L（ARL₀）"]].forEach(([v, t]) => heat.append(el("option", { value: v }, t)));
    heat.value = prefs.heat; heat.onchange = () => { prefs.heat = heat.value; save(); };
    const tune = field("调参曲线的参数", el("select", { id: "sfTune" }));
    [["lambda", "EWMA 的 λ"], ["k", "CUSUM 的 k"]].forEach(([v, t]) => tune.append(el("option", { value: v }, t)));
    tune.value = prefs.tune; tune.onchange = () => { prefs.tune = tune.value; save(); };
    p.append(row1);
    const row2 = el("div", { class: "row" });
    const field2 = (label, input) => { const d = el("div"); d.append(el("label", {}, label), input); row2.append(d); return input; };
    const rlD = field2("运行长度分布用的 δ（0 = 在控）", el("input", { id: "sfRlDelta", type: "number", step: "0.25", value: "1" }));
    const taus = field2("检测延迟的变点 τ（逗号分隔）", el("input", { id: "sfTaus", value: "1, 25, 50, 100, 200" }));
    const dl = field2("检测延迟、多元图用的 δ", el("input", { id: "sfDelayDelta", type: "number", step: "0.25", value: "1" }));
    p.append(row2);
    const row3 = el("div", { class: "actions" });
    const logL = el("label", { class: "sf-check" }), logCb = el("input", { type: "checkbox", id: "sfLog" }); logCb.checked = prefs.logY;
    logL.append(logCb, document.createTextNode("纵轴用对数刻度"));
    logCb.onchange = () => { prefs.logY = logCb.checked; save(); if (lastData) render(lastData); };
    const reL = el("label", { class: "sf-check" }), reCb = el("input", { type: "checkbox", id: "sfReuse" }); reCb.checked = prefs.reuse;
    reL.append(reCb, document.createTextNode("复用已有结果"));
    reCb.onchange = () => { prefs.reuse = reCb.checked; save(); };
    const go = el("button", { class: "primary", id: "sfRun" }, "生成图表");
    const clr = el("button", { id: "sfClear" }, "清空图表");
    row3.append(go, clr, logL, reL);
    p.append(row3);
    msg = el("div", { class: "msg", id: "sfMsg" });
    out = el("div", { class: "sf-grid", id: "sfOut", "data-noi18n": "1" });
    p.append(msg, out);
    go.onclick = () => run(go, { dIn, rlD, taus, dl, heat, tune, prec, reCb });
    clr.onclick = () => { out.innerHTML = ""; lastData = null; msg.textContent = ""; };
    return p;
  }
  const nums = (s) => String(s || "").split(/[,，\s]+/).filter(Boolean).map(Number);

  async function run(btn, f) {
    const chosen = [...panel.querySelectorAll("input[data-sf]")].filter(x => x.checked).map(x => x.dataset.sf);
    if (!chosen.length) { msg.className = "msg err"; msg.textContent = T("请至少勾选一种图。", "Tick at least one figure."); return; }
    const req = currentReq();
    if (!req.charts || !req.charts.length) { msg.className = "msg err"; msg.textContent = T("请先在设置里选至少一个控制图。", "Choose at least one chart in the settings first."); return; }
    const deltas = nums(f.dIn.value);
    if (deltas.some(v => !Number.isFinite(v))) { msg.className = "msg err"; msg.textContent = T("偏移量请用逗号分隔的数字。", "Shifts must be comma-separated numbers."); return; }
    const data = { req, made: {}, errors: {} };
    const reuse = f.reCb.checked;
    const need = chosen.filter(k => k !== "path" && k !== "table");
    if (chosen.includes("table") && !need.includes("arl")) need.push("arl");
    if (reuse && need.includes("arl")) {
      const sw = sweepAsArl(req);
      if (sw && (!deltas.length || same(deltas, sw.deltas))) { data.made.arl = sw; need.splice(need.indexOf("arl"), 1); }
    }
    if (+req.process.dim <= 1 && need.includes("mv")) { need.splice(need.indexOf("mv"), 1); data.errors.mv = T("多元图需要变量个数 ≥ 2（在“过程”里把 p 设为 2 以上，并选多元控制图）。", "Multivariate figures need p ≥ 2 and a multivariate chart."); }
    busy(btn, msg, T("正在计算图表数据……", "Computing figure data…"));
    try {
      if (need.length) {
        const body = { ...req, figures: need, precision: f.prec.value, hs: reuse ? knownHs(req) : {},
          heatmap: { mode: f.heat.value }, tuning: { param: f.tune.value }, rl_delta: +f.rlD.value,
          delay: { taus: nums(f.taus.value).map(Math.round), delta: +f.dl.value }, mv: { delta: +f.dl.value } };
        if (deltas.length) body.deltas = deltas;
        const r = await post("/api/simfigs", body);
        Object.assign(data.made, r.figures); Object.assign(data.errors, r.errors || {});
        data.meta = r;
      }
      if (chosen.includes("path")) {
        const lp = reuse && typeof lastPath !== "undefined" && lastPath ? lastPath : null;
        if (lp) data.made.path = lp;
        else {
          const lenEl = document.getElementById("length");
          data.made.path = await post("/api/path", { ...req, length: lenEl ? +lenEl.value : 300 });
        }
      }
      data.chosen = chosen;
      btn.disabled = false;
      lastData = data;
      render(data);
      const reused = [data.made.arl && data.made.arl.reused ? T("ARL 曲线用了偏移扫描的结果", "ARL curves reuse the shift sweep") : "",
        data.meta && data.meta.charts.some(c => c.h_source === "given") ? T("控制限用了已校准的值", "limits reuse earlier calibration") : ""].filter(Boolean).join("；");
      msg.className = "msg";
      msg.textContent = T(`已生成 ${out.querySelectorAll(".figure").length} 张图`, `${out.querySelectorAll(".figure").length} figures ready`)
        + (data.meta ? T(`（用时 ${data.meta.seconds} 秒，种子 ${data.meta.seed}）`, ` (${data.meta.seconds} s, seed ${data.meta.seed})`) : "") + (reused ? " · " + reused : "");
    } catch (e) { fail(btn, msg, e); }
  }

  function addFig(title, svg, caption) {
    const cell = el("div", { class: "sf-cell" });
    const fig = typeof figure === "function" ? figure(title, svg) : (() => { const d = el("div", { class: "figure" }); d.append(svg); return d; })();
    cell.append(fig, el("p", { class: "small sf-cap" }, caption));
    out.append(cell);
  }
  function render(data) {
    out.innerHTML = "";
    const m = data.made, logY = prefs.logY;
    const order = FIGS.map(x => x[0]).filter(k => data.chosen.includes(k));
    order.forEach(k => {
      try {
        if (k === "arl" && m.arl) addFig(T("ARL₁ 与 SDRL 随偏移量变化", "ARL1 and SDRL vs shift"), drawArl(m.arl, logY), capArl(m.arl));
        if (k === "table" && m.arl) addFig(T("结果表", "Results table"), drawTable(m.arl), T("三线表样式（顶线、栏目线、底线），可直接导出为 SVG / PDF 放进论文；数值与上面的 ARL 曲线相同。",
          "Booktabs-style table (top, mid and bottom rules), ready to export as SVG / PDF; values match the ARL curves."));
        if (k === "heatmap" && m.heatmap) addFig(T("ARL 热图", "ARL heatmap"), drawHeat(m.heatmap), capHeat(m.heatmap));
        if (k === "tuning" && m.tuning) addFig(T("调参曲线", "Tuning curves"), drawTuning(m.tuning, logY), capTuning(m.tuning));
        if (k === "rldist" && m.rldist) addFig(T("运行长度分布", "Run-length distribution"), drawRl(m.rldist, logY), capRl(m.rldist));
        if (k === "delay" && m.delay) addFig(T("不同变点下的检测延迟", "Detection delay by change point"), drawDelay(m.delay, logY), capDelay(m.delay));
        if (k === "calib" && m.calib) addFig(T("ARL₀ 校准收敛", "ARL0 calibration convergence"), drawCalib(m.calib), capCalib(m.calib));
        if (k === "mv" && m.mv) {
          addFig(T("按偏移方向的 ARL₁", "ARL1 by shift direction"), drawMvDir(m.mv, logY), capMvDir(m.mv));
          if (m.mv.contribution) addFig(T("报警时的贡献图", "Contribution plot at the signal"), drawContrib(m.mv.contribution), capContrib(m.mv.contribution));
        }
        if (k === "path" && m.path) addFig(T("单条路径上的报警位置", "Signals on a sample path"), drawPath(m.path), capPath(m.path));
      } catch (e) { data.errors[k] = (data.errors[k] ? data.errors[k] + "；" : "") + e.message; }
      if (data.errors[k]) out.append(el("p", { class: "msg err sf-cell" }, `${(FIGS.find(x => x[0] === k) || [k, k, k])[EN() ? 2 : 1]}：${data.errors[k]}`));
    });
  }

  function mount(name) {
    if (!panel) return;
    const host = { sim: "tab-sim", sweep: "tab-sweep", cmp: "tab-cmp" }[name];
    const sec = host && document.getElementById(host);
    if (sec && panel.parentNode !== sec) sec.append(panel);
  }
  function style() {
    if (document.getElementById("simfigs-css")) return;
    const s = document.createElement("style"); s.id = "simfigs-css";
    s.textContent = `#simFigsPanel{margin-top:14px}
#simFigsPanel .sf-checks{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:4px 14px;margin:6px 0 10px}
#simFigsPanel .sf-check{display:flex;gap:6px;align-items:center;margin:0;font-weight:400;cursor:pointer}
#simFigsPanel .sf-check input{width:auto;margin:0}
#simFigsPanel .sf-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(560px,1fr));gap:14px;margin-top:10px}
#simFigsPanel .sf-cell{min-width:0}
#simFigsPanel .sf-cap{margin:4px 2px 0;line-height:1.45}`;
    document.head.append(s);
  }
  function init() {
    hook();
    if (!document.getElementById("tab-sim")) return;
    style();
    panel = mkPanel();
    document.getElementById("tab-sim").append(panel);
    document.addEventListener("pageshown", ev => mount(ev.detail && ev.detail.name));
    document.addEventListener("figstylechange", () => { if (lastData && out.isConnected) render(lastData); });
    document.addEventListener("langchange", () => { if (lastData) render(lastData); });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init); else init();

  // 测试与其他页可用的纯函数
  window.SimFigs = { drawArl, drawTable, drawHeat, drawTuning, drawRl, drawDelay, drawCalib, drawMvDir, drawContrib, drawPath, sweepAsArl, knownHs, FIGS };
})();
