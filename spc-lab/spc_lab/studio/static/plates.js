"use strict";
/* 期刊图版：把一次计算的结果排成论文里的一整块图版。
   · 结论写成大标题；几张图编成 a b c d，下面一段图注（“图 1 …”）；智能解读放到右边当页边注；
   · 控制图结果的图版：a（b）控制图、点的分布与控制限、每条判异规则在哪些点触发；规则在图上标 ① ② ③，和页边注对应；
   · 所有数都来自后端已经算好的结果，这里只画，不另外算统计量（直方图的分箱、正态密度曲线只用于画图）。
   依赖 common.js（el、svgEl、fmtRes、insightBlock、figure）、figstyle.js、cc.js 的几个画图小函数。样式在 plates.css。 */
if (typeof I18N_DICT !== "undefined") {
  const add = {
    "点一下，下面的图换到这个偏移": "Click to show this shift in the figure below", "检测延迟随偏移量变化": "Detection delay against the shift", "ARL₁ 随偏移量变化": "ARL₁ against the shift",
    "偏移后越过控制限的部分": "The part beyond the limits after a shift",
    "完整数字：在控性能、每个偏移的 SDRL、检出率和成对差": "All numbers: in-control performance, SDRL, detection rate and paired differences at every shift",
    "条件检测延迟 CED（点，对数刻度）": "Conditional detection delay CED (points, log scale)", "ARL₁（点，对数刻度）": "ARL₁ (points, log scale)", "偏移量 δ（σ）": "Shift δ (σ)",
    "正在算这个偏移下的一条路径……": "Simulating one sequence at this shift…", "这条路径没有算出来：": "This sequence could not be computed: ",
    "用结构方程描述变量之间的因果关系（静态或带滞后的动态、线性或非线性），在图上拖拽、增删边、改效应，再在根因变量上加故障，看它怎样沿因果路径传播。生成的数据带有故障、根因和受影响变量的标签。": "Describe how variables cause one another with structural equations (static or lagged, linear or nonlinear); drag nodes, add or delete edges and edit effects on the graph, then put a fault on a root-cause variable and see how it spreads. The generated data carry labels for the fault, the root cause and the affected variables.",
    "一键把几张控制图校准到同一个 ARL₀（单变量默认 370，多元默认 200，容差默认 ±1），再在一串偏移量上比较 ARL₁、SDRL 和中位运行长度，同时给出表格和曲线。过程和控制图沿用“模拟与 ARL”页的设置。": "Calibrate several charts to the same ARL₀ in one click (default 370 univariate, 200 multivariate, tolerance ±1), then compare ARL₁, SDRL and median run length over a range of shifts, with tables and curves. The process and charts come from the Simulation & ARL page.",
    "选好分析类型后点“开始分析”。每种分析都配了示例数据：三变量过程（T² 和 PCA）、量具 R&R 研究、温度 × 催化剂收率试验，不改设置直接算就能看到完整结果。": "Pick an analysis and click “Run analysis”. Each has sample data (a three-variable process for T² and PCA, a gauge R&R study, a temperature × catalyst yield experiment), so the default settings already give a full result.",
    "导出 ▾": "Export ▾", "结构图示": "Structure",
    "打开": "Open", "放大": "Enlarge", "在全屏浮层里看大图（Esc 关闭）": "Open the figure full screen (Esc closes)", "一键导出本页全部图表和数据": "Export every figure and table on this page",
    "含 PDF": "with PDF", "✦ 问 AI": "✦ Ask AI", "循环稳态检测延迟（点，对数刻度）": "Cyclic steady-state delay (points, log scale)", "这次分析用了哪些设置，为什么": "Settings of this analysis, and why", "份数据": "datasets", "种控制图": "kinds of control chart", "描红的节点：根因": "Red outline: root cause",
    "期刊图版（默认）": "Journal plate (default)", "期刊图版（黑、蓝、赭、青绿）": "Journal plate (black, blue, ochre, teal)", "期刊图版（深色页面）": "Journal plate (dark pages)",
    "白底黑线、不画外框；蓝色虚线是控制限，朱红只标报警，橙色标故障段；深色模式下屏幕上换成深底，导出仍是白底":
      "Black lines on white, no frame; blue dashes are control limits, vermilion marks alarms only, orange marks the fault period; dark on screen in dark mode, always white when exported",
  };
  for (const k in add) if (I18N_DICT[k] === undefined) I18N_DICT[k] = add[k];
}
const Plates = (() => {
  const en = () => typeof LANG !== "undefined" && LANG === "en";
  const T = (zh, e) => (en() ? e : zh);
  const CIRC = ["①", "②", "③", "④", "⑤", "⑥", "⑦", "⑧", "⑨"];
  const WIDE = 872, HALF = 424;           // 图版的坐标宽度：整栏、半栏（和屏幕上的像素差不多 1:1，字不会忽大忽小）

  // ---------------------------------------------------------------- 图版 = 若干图 + 图注
  // figs：[figure() 的返回值 | {fig, wide}]；caption：字符串或节点数组；wide 的图占整行，其余两张一行
  function plate(figs, caption, opts = {}) {
    const box = el("div", { class: "plate" + (opts.class ? " " + opts.class : "") });
    figs.forEach(f => { const n = f.fig || f; if (f.wide) n.classList.add("wide"); box.append(n); });
    if (caption) box.append(cap(caption, opts.kind || "fig"));
    return box;
  }
  function cap(content, kind = "fig") {
    const p = el("div", { class: "figcap", "data-noi18n": "1" });
    const nodes = Array.isArray(content) ? content : [content];
    p.append(el("p", {}, el("b", {}, kind === "table" ? T("表 1", "Table 1") : T("图 1", "Fig. 1")), " "));
    nodes.filter(Boolean).forEach((c, i) => {
      if (c && c.nodeType === 1) p.append(c); else if (i === 0) p.firstChild.append(String(c)); else p.append(el("p", {}, String(c)));
    });
    return p;
  }

  // ---------------------------------------------------------------- 画图小工具
  const text = (svg, attrs, s) => { const t = svgEl("text", attrs); t.textContent = s; svg.append(t); return t; };
  const line = (svg, x1, y1, x2, y2, a = {}) => { const l = svgEl("line", { x1, y1, x2, y2, stroke: "var(--fs-text)", ...a }); svg.append(l); return l; };
  // 标记形状：0 方 1 圆 2 三角 3 菱形（线条颜色分不清时靠形状和线型分）
  function marker(svg, k, x, y, r, col, extra = {}) {
    const f = (v) => v.toFixed(1), s = r * .9;
    const d = [`M${f(x - s)},${f(y - s)}h${f(2 * s)}v${f(2 * s)}h${f(-2 * s)}Z`, null, `M${f(x)},${f(y - r * 1.2)}L${f(x + r * 1.1)},${f(y + r * .85)}H${f(x - r * 1.1)}Z`,
      `M${f(x)},${f(y - r * 1.3)}L${f(x + r * 1.3)},${f(y)}L${f(x)},${f(y + r * 1.3)}L${f(x - r * 1.3)},${f(y)}Z`][k % 4];
    const n = d ? svgEl("path", { d, fill: col, ...extra }) : svgEl("circle", { cx: x, cy: y, r, fill: col, ...extra });
    svg.append(n); return n;
  }
  const DASH = ["", "", "7 4", "2 4", "10 3 2 3", "4 3", "1 3", "12 4"];
  // 好看的刻度：1 / 2 / 5 × 10^k
  function ticks(lo, hi, n = 5) {
    const raw = (hi - lo) / n; if (!(raw > 0)) return [lo];
    const e = Math.pow(10, Math.floor(Math.log10(raw))), m = raw / e, step = (m < 1.5 ? 1 : m < 3.5 ? 2 : m < 7.5 ? 5 : 10) * e;
    const out = []; for (let v = Math.ceil(lo / step - 1e-9) * step; v <= hi + step * 1e-9; v += step) out.push(Math.abs(v) < step * 1e-9 ? 0 : v);
    return out;
  }
  const tickText = (v, step) => { const d = Math.max(0, Math.min(8, Math.ceil(-Math.log10(step) - 1e-9))); return v.toFixed(d); };

  // ---------------------------------------------------------------- σ 分区：1–2σ、2–3σ 用由浅到深的蓝，控制限以外用浅红（颜色见 figstyle.js 的 zone1 / zone2 / zoneout）
  // 一格 σ 有多大：只对限为 CL ± kσ、上下对称且不变的图有意义（规则 1 可以把 k 改成别的数）；EWMA、CUSUM、极差图等返回 null，不画 σ 带
  function sigmaOf(p) {
    if (!p || !p.constant_limits || !["I", "Xbar", "Z", "NP", "P", "C", "U"].includes(p.key)) return null;
    const f = a => (a || []).find(Number.isFinite), cl = f(p.cl), u = f(p.ucl), l = f(p.lcl), k = +(((p.rule_params || {})[1] || {}).k || 3);
    // 后端给了统计量的 σ（zone_sigma）就用它：规则 1 改成 kσ、或上限被截断时，不能从控制限反推
    if (Number.isFinite(p.zone_sigma) && p.zone_sigma > 0 && Number.isFinite(cl)) { const s = p.zone_sigma, a = Number.isFinite(u) ? u : cl + 3 * s, b = Number.isFinite(l) ? l : cl - 3 * s; return { cl, s, k: Math.max(a - cl, cl - b) / s, lo: b, hi: a }; }
    if (p.zone_sigma === null) return null;
    if (![cl, u, l].every(Number.isFinite) || !(u > cl) || !(k > 0) || Math.abs((u - cl) - (cl - l)) > 1e-6 * (u - l)) return null;
    return { cl, s: (u - cl) / k, k };
  }
  const ZONE = { zone1: "var(--fs-zone1)", zone2: "var(--fs-zone2)", zoneout: "var(--fs-zoneout)" };
  const zoneRect = (svg, x, y, w, h, z) => { if (w > .2 && h > .2) svg.append(svgEl("rect", { x: x.toFixed(1), y: y.toFixed(1), width: w.toFixed(1), height: h.toFixed(1), fill: ZONE[z], stroke: "none", class: "pl-zone" })); };
  // 一条轴上的分区；band(a, b, 名字) 负责把数值区间画成矩形
  function sigmaBands(q, lo, hi, band) {
    for (const [a, b, z] of [[1, 2, "zone1"], [2, 3, "zone2"]]) { if (a >= q.k) continue; const e = Math.min(b, q.k);
      [[q.cl + a * q.s, q.cl + e * q.s], [q.cl - e * q.s, q.cl - a * q.s]].forEach(([u, v]) => { const m = Math.max(u, lo, q.lo ?? -Infinity), n = Math.min(v, hi, q.hi ?? Infinity); if (n > m) band(m, n, z); }); }
  }
  // 控制图底色：控制限以外（限逐点变化时跟着台阶走）+ σ 带
  function zones(svg, p, g) {
    const { X, Y, L, R, T: top, B, W, H, lo, hi } = g, bot = H - B, x0 = L, x1 = W - R, n = p.y.length;
    const c = v => Math.min(bot, Math.max(top, Y(v)));
    [["ucl", top], ["lcl", bot]].forEach(([k, edge]) => { const a = p[k]; if (!a) return;
      let i = 0; while (i < n) { if (!Number.isFinite(a[i])) { i++; continue; } let j = i; while (j + 1 < n && a[j + 1] === a[i]) j++;
        const y = c(a[i]), xa = i === 0 ? x0 : X(i - .5), xb = j === n - 1 ? x1 : X(j + .5); zoneRect(svg, xa, Math.min(y, edge), xb - xa, Math.abs(edge - y), "zoneout"); i = j + 1; } });
    const q = sigmaOf(p); if (q) sigmaBands(q, lo, hi, (a, b, z) => zoneRect(svg, x0, Y(b), x1 - x0, Y(a) - Y(b), z));
  }

  // ---------------------------------------------------------------- 控制图：哪条规则在哪些点触发
  // 返回 [{n, p, t, zh, en, idx, runs}]；t 为规则号
  function ruleNotes(r) {
    const out = [];
    (r.panels || []).forEach(p => {
      const by = new Map();
      (p.flagged || []).forEach(f => f.tests.forEach(t => { if (!by.has(t)) by.set(t, []); by.get(t).push(f.i); }));
      const txt = new Map((p.tests_text || []).map(d => [d.t, d]));
      [...by.keys()].sort((a, b) => (+a || 0) - (+b || 0)).forEach(t => {
        const idx = by.get(t).sort((a, b) => a - b), runs = [];
        idx.forEach(i => { const l = runs[runs.length - 1]; if (l && i === l[1] + 1) l[1] = i; else runs.push([i, i]); });
        const d = txt.get(t) || {};
        out.push({ p, t, zh: d.zh || `规则 ${t}`, en: d.en || `rule ${t}`, idx, runs });
      });
    });
    out.forEach((q, i) => { q.n = i; q.mark = CIRC[i] || String(i + 1); });
    return out;
  }
  const lab = (p, i) => (p.x && p.x[i] !== undefined && p.x[i] !== null ? p.x[i] : i + 1);
  function where(q, max = 5) {
    const seg = q.runs.slice(0, max).map(([a, b]) => (a === b ? `${lab(q.p, a)}` : `${lab(q.p, a)}–${lab(q.p, b)}`)).join(en() ? ", " : "、");
    const more = q.runs.length > max;
    return T(`第 ${seg} 点${more ? `等 ${q.idx.length} 个` : ""}`, `Point${q.idx.length > 1 ? "s" : ""} ${seg}${more ? ` and more (${q.idx.length})` : ""}`);
  }
  function notesBlock(notes, panelName) {
    if (!notes.length) return null;
    const multi = new Set(notes.map(q => q.p)).size > 1;
    const box = el("div", { class: "rulenotes", "data-noi18n": "1" });
    box.append(el("h4", {}, T("图上标的点", "Points marked on the figure")));
    notes.slice(0, 9).forEach(q => box.append(el("p", { class: "rn" }, el("i", {}, q.mark),
      el("span", {}, el("b", {}, (multi ? panelName(q.p) + T("：", ": ") : "") + where(q)), el("span", { hidden: "" }, T("：", ": ")), el("span", {}, en() ? q.en : q.zh)))));
    if (notes.length > 9) box.append(el("p", { class: "small" }, T(`还有 ${notes.length - 9} 条，见下面的表。`, `${notes.length - 9} more in the table below.`)));
    return box;
  }
  // 在控制图上放 ①②③：每条规则标在它最极端的那个点旁边，互相错开；g = {X, Y, L, R, T, B, W, H}
  function placeMarks(svg, p, notes, g) {
    const mine = notes.filter(q => q.p === p).slice(0, 9), taken = [];
    const cl = (p.cl || []).find(Number.isFinite), clash = (x, y) => taken.some(([a, b]) => Math.abs(a - x) < 17 && Math.abs(b - y) < 17);
    mine.forEach(q => {
      const at = q.idx.filter(i => Number.isFinite(p.y[i])); if (!at.length) return;
      const dev = (i) => Math.abs(p.y[i] - (cl === undefined ? 0 : cl));
      const i = at.reduce((a, b) => (dev(b) > dev(a) ? b : a), at[0]);
      const x = g.X(i), y = g.Y(p.y[i]), up = cl === undefined || p.y[i] >= cl;
      const cand = [];
      [16, 24, 34].forEach(d => [[0, up ? -d : d], [d * .8, up ? -d * .7 : d * .7], [-d * .8, up ? -d * .7 : d * .7], [d, 0], [-d, 0], [0, up ? d : -d]].forEach(c => cand.push(c)));
      const ok = cand.map(([dx, dy]) => [x + dx, y + dy]).find(([a, b]) => a > g.L + 8 && a < g.W - g.R - 8 && b > g.T + 6 && b < g.H - g.B - 6 && !clash(a, b)) || [x, y + (up ? -16 : 16)];
      taken.push(ok, [x, y]);
      const [a, b] = ok, len = Math.hypot(a - x, b - y) || 1, ux = (a - x) / len, uy = (b - y) / len;
      line(svg, x + ux * 5, y + uy * 5, a - ux * 7.5, b - uy * 7.5, { "stroke-width": .9, class: "pl-lead" });
      const c = svgEl("circle", { cx: a, cy: b, r: 7.5, class: "pl-note" }); svg.append(c);
      text(svg, { x: a, y: b + 3.9, "text-anchor": "middle", class: "pl-num" }, String(q.n + 1));
    });
  }

  // ---------------------------------------------------------------- 点的分布与控制限（直方图 + 按控制限反推的正态曲线）
  function distPlot(p, opts = {}) {
    const W = opts.width || HALF, H = opts.height || 214, L = 14, R = 14, TT = 30, B = 36;
    const n1 = p.phase1 && p.phase1 < p.y.length ? p.phase1 : p.y.length;
    const ys = p.y.map((v, i) => [v, i]).filter(q => Number.isFinite(q[0]));
    const cl = (p.cl || []).find(Number.isFinite), last = a => [...(a || [])].reverse().find(Number.isFinite);
    const ucl = last(p.ucl), lcl = last(p.lcl), vals = ys.map(q => q[0]);
    let lo = Math.min(...vals, ...[ucl, lcl].filter(Number.isFinite)), hi = Math.max(...vals, ...[ucl, lcl].filter(Number.isFinite));
    if (!(hi > lo)) { hi = lo + 1; lo -= 1; }
    const pad = (hi - lo) * .05; lo -= pad; hi += pad;
    const k = Math.max(8, Math.min(24, Math.round(1.6 * Math.sqrt(vals.length)) + 4)), w = (hi - lo) / k;
    const bins = Array.from({ length: k }, () => [0, 0]);
    ys.forEach(([v, i]) => { bins[Math.min(k - 1, Math.floor((v - lo) / w))][i < n1 ? 0 : 1]++; });
    const sq = sigmaOf(p), s = sq ? sq.s : null, pdf = v => vals.length * w * Math.exp(-.5 * ((v - cl) / s) ** 2) / (s * Math.sqrt(2 * Math.PI));
    const top = Math.max(...bins.map(b => b[0] + b[1]), s ? pdf(cl) : 0) * 1.06 || 1;
    const X = v => L + (W - L - R) * (v - lo) / (hi - lo), Y = c => TT + (H - TT - B) * (1 - c / top);
    const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "data-plate": "dist" });
    svg.append(svgEl("rect", { x: L, y: TT, width: W - L - R, height: H - TT - B, fill: "#fff", stroke: "#dfe5e0" }));
    const zb = (a, b, z) => zoneRect(svg, X(a), TT, X(b) - X(a), H - TT - B, z);
    if (p.constant_limits) { if (Number.isFinite(ucl) && ucl < hi) zb(ucl, hi, "zoneout"); if (Number.isFinite(lcl) && lcl > lo) zb(lo, lcl, "zoneout"); }
    if (sq) sigmaBands(sq, lo, hi, zb);
    bins.forEach(([a, b], j) => {
      const x = X(lo + j * w), bw = Math.max(1, X(lo + w) - X(lo) - 1.4), mid = lo + (j + .5) * w;
      const out = (Number.isFinite(ucl) && mid > ucl) || (Number.isFinite(lcl) && mid < lcl);
      if (a) svg.append(svgEl("rect", { x, y: Y(a), width: bw, height: Y(0) - Y(a), fill: out ? "var(--fs-alarm)" : "var(--fs-text)", "fill-opacity": out ? .95 : .42, class: "pl-bar" }));
      if (b) svg.append(svgEl("rect", { x, y: Y(a + b), width: bw, height: Y(a) - Y(a + b), fill: out ? "var(--fs-alarm)" : "var(--fs-c1)", "fill-opacity": out ? .95 : .82, class: "pl-bar" }));
    });
    if (s) {
      let d = ""; for (let j = 0; j <= 120; j++) { const v = lo + (hi - lo) * j / 120; d += `${j ? "L" : "M"}${X(v).toFixed(1)},${Y(pdf(v)).toFixed(1)}`; }
      svg.append(svgEl("path", { d, fill: "none", stroke: "var(--fs-limit)", "stroke-width": 1.6 }));
    }
    line(svg, L, Y(0), W - R, Y(0), { "stroke-width": 1 });
    const res = (hi - lo) / 60;
    // 两条控制限离得近时，字往两边放；中间放不下就不写 CL（数值在控制图上已经写着）
    const gap = X(ucl) - X(lcl), tight = gap < 210, away = tight && X(lcl) > 80 && X(ucl) < W - 80;
    [[lcl, "LCL", away ? "end" : "start"], [cl, "CL", "middle"], [ucl, "UCL", away ? "start" : "end"]].forEach(([v, name, anchor]) => { if (!Number.isFinite(v)) return;
      const lim = name !== "CL";
      line(svg, X(v), TT - 6, X(v), Y(0), lim ? { stroke: "var(--fs-limit)", "stroke-dasharray": "7 4", "stroke-width": 1.3 } : { stroke: "var(--fs-center)", "stroke-width": 1 });
      if (!lim && tight && !(away && gap > 76)) return;
      // 中心线紧挨着一条控制限（下限为 0 的图常见）：字会压在一起，同样不写
      if (!lim && ((Number.isFinite(lcl) && X(cl) - X(lcl) < 118) || (Number.isFinite(ucl) && X(ucl) - X(cl) < 118)) && !(away && gap > 76)) return;
      const t = text(svg, { x: away && lim ? X(v) + (name === "LCL" ? 4 : -4) : anchor === "start" ? Math.max(L, X(v) - 6) : anchor === "end" ? Math.min(W - R, X(v) + 6) : X(v), y: TT - 12, "text-anchor": anchor, class: "lbl" }, `${name} ${fmtRes(v, res, 3)}`);
      t.style.fill = lim ? "var(--fs-limit)" : "var(--fs-text)";
    });
    const tk = ticks(lo, hi, 5), step = tk.length > 1 ? tk[1] - tk[0] : 1;
    tk.forEach(v => { line(svg, X(v), Y(0), X(v), Y(0) + 4, { "stroke-width": 1 }); text(svg, { x: X(v), y: Y(0) + 17, "text-anchor": "middle" }, tickText(v, step)); });
    text(svg, { x: (L + W - R) / 2, y: H - 3, "text-anchor": "middle", class: "axis-title" }, clip(opts.xTitle || (en() ? p.en : p.zh) || "", 40));
    return svg;
  }

  // ---------------------------------------------------------------- 每条规则在哪些点触发（一行一条规则，和控制图同一个横轴）
  function rulePlot(r, notes, opts = {}) {
    const W = opts.width || HALF, rows = notes.slice(0, 7), H = opts.height || 214, L = 26, R = 46, TT = 14, B = 36;
    const p0 = r.panels[0], n = p0.y.length, X = i => L + (W - L - R) * (n === 1 ? .5 : (i + .5) / n);
    const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "data-plate": "rules" });
    const n1 = p0.phase1 && p0.phase1 < n ? p0.phase1 : 0, h = Math.min(30, (H - TT - B) / Math.max(1, rows.length)), y0 = TT + ((H - TT - B) - h * rows.length) / 2;
    if (!rows.length) text(svg, { x: (L + W - R) / 2, y: (TT + H - B) / 2, "text-anchor": "middle" }, T("没有点触发所选规则", "No point triggers the selected rules"));
    rows.forEach((q, j) => {
      const y = y0 + h * (j + .5);
      line(svg, L, y, W - R, y, { stroke: "var(--fs-grid)", "stroke-width": 1 });
      svg.append(svgEl("circle", { cx: 12, cy: y, r: 7.5, class: "pl-note" }));
      text(svg, { x: 12, y: y + 3.9, "text-anchor": "middle", class: "pl-num" }, String(q.n + 1));
      q.idx.forEach(i => svg.append(svgEl("rect", { x: X(i) - 1.3, y: y - Math.min(9, h * .36), width: 2.6, height: Math.min(18, h * .72), fill: "var(--fs-alarm)", class: "pl-bar" })));
      text(svg, { x: W - R + 8, y: y + 4 }, T(`${q.idx.length} 点`, `${q.idx.length}`));
    });
    if (n1) line(svg, X(n1 - .5), TT, X(n1 - .5), H - B, { "stroke-dasharray": "3 3", "stroke-width": 1 });
    line(svg, L, H - B, W - R, H - B, { "stroke-width": 1 });
    const step = ticks(1, n, 5).filter(v => v >= 1 && Number.isInteger(v));
    step.forEach(v => { line(svg, X(v - 1), H - B, X(v - 1), H - B + 4, { "stroke-width": 1 }); text(svg, { x: X(v - 1), y: H - B + 17, "text-anchor": "middle" }, String(lab(p0, v - 1)).slice(0, 10)); });
    text(svg, { x: (L + W - R) / 2, y: H - 3, "text-anchor": "middle", class: "axis-title" }, clip(opts.xTitle || T("点的顺序", "Order of points"), 30));
    return svg;
  }

  // ---------------------------------------------------------------- 偏移 δ：正态密度左右错开，阴影是越过控制限的那部分
  const phi = z => Math.exp(-z * z / 2) / Math.sqrt(2 * Math.PI);
  // 标准正态上侧概率（Abramowitz & Stegun 7.1.26 的互补误差函数近似的高精度版本：Numerical Recipes erfcc，相对误差 < 1.2e-7）
  function upper(z) {
    const x = z / Math.SQRT2, a = Math.abs(x), t = 1 / (1 + .5 * a);
    const c = [-1.26551223, 1.00002368, .37409196, .09678418, -.18628806, .27886807, -1.13520398, 1.48851587, -.82215223, .17087277];
    const e = t * Math.exp(-a * a + c.reduceRight((s, q) => q + t * s, 0));
    return (x >= 0 ? e : 2 - e) / 2;
  }
  const pOut = d => upper(3 - d) + upper(3 + d);      // 3σ 单值图每点报警概率
  function shiftPlot(d, opts = {}) {
    const W = opts.width || HALF, H = opts.height || 230, L = 10, R = 10, TT = 26, B = 36, lo = -4, hi = 6.6;
    const X = v => L + (W - L - R) * (v - lo) / (hi - lo), Y = q => TT + (H - TT - B) * (1 - q / .42);
    const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "data-plate": "shift" });
    const curve = (mu, a, b) => { let s = ""; for (let j = 0; j <= 140; j++) { const v = a + (b - a) * j / 140; s += `${j ? "L" : "M"}${X(v).toFixed(1)},${Y(phi(v - mu)).toFixed(1)}`; } return s; };
    const area = (mu, a, b) => curve(mu, a, b) + `L${X(b).toFixed(1)},${Y(0)}L${X(a).toFixed(1)},${Y(0)}Z`;
    const zb = (a, b, z) => zoneRect(svg, X(a), TT, X(b) - X(a), H - TT - B, z);
    zb(lo, -3, "zoneout"); zb(3, hi, "zoneout"); sigmaBands({ cl: 0, s: 1, k: 3 }, lo, hi, zb);
    svg.append(svgEl("path", { d: area(0, lo, hi), fill: "var(--fs-center)", "fill-opacity": .16, stroke: "none" }));
    svg.append(svgEl("path", { d: area(d, 3, hi), fill: "var(--fs-alarm)", "fill-opacity": .9, stroke: "none", class: "pl-bar" }));
    if (d < 1.2) svg.append(svgEl("path", { d: area(d, lo, -3), fill: "var(--fs-alarm)", "fill-opacity": .9, stroke: "none", class: "pl-bar" }));
    svg.append(svgEl("path", { d: curve(0, lo, hi), fill: "none", stroke: "var(--fs-center)", "stroke-width": 1.4 }));
    svg.append(svgEl("path", { d: curve(d, lo, hi), fill: "none", stroke: "var(--fs-c1)", "stroke-width": 2 }));
    [[-3, "LCL −3σ"], [3, "UCL +3σ"]].forEach(([v, s]) => { line(svg, X(v), TT - 8, X(v), Y(0), { stroke: "var(--fs-limit)", "stroke-dasharray": "7 4", "stroke-width": 1.3 });
      const t = text(svg, { x: X(v), y: TT - 13, "text-anchor": "middle", class: "lbl" }, s); t.style.fill = "var(--fs-limit)"; });
    if (d > .15) { const y = Y(.415); line(svg, X(0), y, X(d), y, { stroke: "var(--fs-c1)", "stroke-width": 1.4 });
      svg.append(svgEl("path", { d: `M${X(d)},${y}l-6,-3.4v6.8Z`, fill: "var(--fs-c1)" })); }
    line(svg, L, Y(0), W - R, Y(0), { "stroke-width": 1 });
    for (let v = -3; v <= 6; v += 1) { line(svg, X(v), Y(0), X(v), Y(0) + 4, { "stroke-width": 1 }); text(svg, { x: X(v), y: Y(0) + 17, "text-anchor": "middle" }, v === 0 ? "μ₀" : `${v > 0 ? "+" : "−"}${Math.abs(v)}σ`); }
    return svg;
  }

  // 一组方法的曲线图：横轴偏移量，纵轴对数；线型 + 标记 + 末端直接写名字；at = 竖线所在的偏移
  // series：[{name, pts: [[x, y, se], …]}]
  function curves(series, opts = {}) {
    const W = opts.width || HALF * 1.32, H = opts.height || 320, L = 46, TT = 24, B = 40;
    const names = series.map(s => clip(typeof tr === "function" ? tr(s.name) : s.name, 26)), R = opts.right || Math.min(214, 32 + Math.max(...names.map(s => [...s].reduce((a, c) => a + (c.charCodeAt(0) > 255 ? 12.2 : 7.8), 0))));
    const pts = series.flatMap(s => s.pts).filter(q => q[1] > 0); const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "data-plate": "curves" });
    if (!pts.length) return svg;
    const xs = [...new Set(pts.map(q => q[0]))].sort((a, b) => a - b), x0 = xs[0], x1 = xs[xs.length - 1];
    const lo = Math.log10(Math.min(...pts.map(q => q[1])) * .85), hi = Math.log10(Math.max(...pts.map(q => q[1])) * 1.15);
    const X = v => L + (W - L - R) * (x1 === x0 ? .5 : (v - x0) / (x1 - x0)), Y = v => TT + (H - TT - B) * (1 - (Math.log10(v) - lo) / ((hi - lo) || 1));
    for (let e = Math.floor(lo); e <= Math.ceil(hi); e++) (hi - lo > 2.2 ? [1, 3] : [1, 2, 5]).forEach(m => { const v = m * 10 ** e, l = Math.log10(v); if (l < lo || l > hi) return;
      line(svg, L, Y(v), W - R, Y(v), { stroke: "#e6e6e6" }); text(svg, { x: L - 7, y: Y(v) + 4, "text-anchor": "end" }, v >= 1 ? String(v) : v.toFixed(1)); });
    const gap = 30; let lastX = -99; xs.forEach(v => { if (X(v) - lastX < gap && v !== x1) return; if (v !== x1 && X(x1) - X(v) < gap) return; lastX = X(v); text(svg, { x: X(v), y: H - B + 17, "text-anchor": "middle" }, String(v)); });
    text(svg, { x: (L + W - R) / 2, y: H - 3, "text-anchor": "middle", class: "axis-title" }, opts.xTitle || T("偏移量 δ（σ）", "Shift δ (σ)"));
    text(svg, { x: L - 34, y: 12, class: "axis-title" }, opts.yTitle || "");
    if (opts.at !== undefined && opts.at !== null) line(svg, X(opts.at), TT - 4, X(opts.at), H - B, { stroke: "var(--fs-text-strong)", "stroke-width": 1.6, class: "pl-at" });
    series.forEach((s, i) => {
      const q = s.pts.filter(v => v[1] > 0), c = color(s.k ?? i);
      q.forEach(v => { if (v[2] > 0 && typeof FigStyle !== "undefined") FigStyle.errorBar(svg, X(v[0]), Y(Math.max(v[1] - 2 * v[2], 10 ** lo)), Y(Math.min(v[1] + 2 * v[2], 10 ** hi)), c, { cap: 3 }); });
      svg.append(svgEl("path", { d: q.map((v, j) => `${j ? "L" : "M"}${X(v[0]).toFixed(1)},${Y(v[1]).toFixed(1)}`).join(""), fill: "none", stroke: c, "stroke-width": 1.9, "stroke-dasharray": DASH[i % DASH.length] || "none" }));
      q.forEach(v => { const m = marker(svg, i, X(v[0]), Y(v[1]), v[0] === opts.at ? 5.6 : 3.4, c); m.append(Object.assign(svgEl("title"), { textContent: `${s.name}: δ = ${v[0]}, ${fmt(v[1], 2)}` })); });
    });
    // 末端名字：按最后一点的高度排，挤在一起时上下错开
    const ends = series.map((s, i) => { const q = s.pts.filter(v => v[1] > 0); return { i, y: q.length ? Y(q[q.length - 1][1]) : TT }; }).sort((a, b) => a.y - b.y);
    const dy = 17; for (let k = 1; k < ends.length; k++) ends[k].y = Math.max(ends[k].y, ends[k - 1].y + dy);
    const over = ends.length ? ends[ends.length - 1].y - (H - B + 4) : 0; if (over > 0) { ends[ends.length - 1].y -= over; for (let k = ends.length - 2; k >= 0; k--) ends[k].y = Math.min(ends[k].y, ends[k + 1].y - dy); }
    ends.forEach(({ i, y }) => { marker(svg, i, W - R + 14, y, 4, color(series[i].k ?? i)); const t = text(svg, { x: W - R + 24, y: y + 4, class: "lbl" }, names[i]); t.style.fill = "var(--fs-text-strong)"; if (names[i] !== series[i].name) t.append(Object.assign(svgEl("title"), { textContent: series[i].name })); });
    return svg;
  }

  // 一条路径的统计量（窄条）：虚线是控制限，浅橙底是故障段，朱红小旗是第一次报警
  function strip(c, i, opts = {}) {
    const W = opts.width || HALF, H = opts.height || 78, L = 4, R = 58, TT = 22, B = 18, n = c.stat.length;
    const fin = c.stat.filter(Number.isFinite), hi = Math.max(c.h * 1.25, Math.min(Math.max(...fin) * 1.03, c.h * 8)), lo = Math.min(0, ...fin);
    const X = k => L + (W - L - R) * (n < 2 ? 0 : k / (n - 1)), Y = v => TT + (H - TT - B) * (1 - (Math.min(v, hi) - lo) / ((hi - lo) || 1));
    const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "data-plate": "strip" });
    if (opts.tau) svg.append(svgEl("rect", { x: X(opts.tau - 1), y: Y(c.h), width: W - R - X(opts.tau - 1), height: H - B - Y(c.h), fill: "var(--fs-fault)", stroke: "none" }));
    zoneRect(svg, L, TT - 4, W - L - R, Y(c.h) - TT + 4, "zoneout");
    line(svg, L, H - B, W - R, H - B, { stroke: "var(--fs-grid)" });
    svg.append(svgEl("path", { d: c.stat.map((v, k) => `${k ? "L" : "M"}${X(k).toFixed(1)},${Y(Number.isFinite(v) ? v : lo).toFixed(1)}`).join(""), fill: "none", stroke: color(i), "stroke-width": 1.4 }));
    line(svg, L, Y(c.h), W - R, Y(c.h), { stroke: "var(--fs-limit)", "stroke-dasharray": "6 3", "stroke-width": 1.2 });
    const t = text(svg, { x: W - R + 5, y: Y(c.h) + 4, class: "lbl" }, `h ${fmt(c.h, 2)}`); t.style.fill = "var(--fs-limit)";
    const a = c.first_alarm, early = !!(a && opts.tau && a < opts.tau);   // 故障前就报警：误报，旗子画成空心
    if (a) { const x = X(a - 1), w = 10 + String(a).length * 7, left = x + w > W - R;
      line(svg, x, 4, x, H - B, { stroke: "var(--fs-alarm)", "stroke-width": 1.4 });
      svg.append(svgEl("rect", { x: left ? x - w : x, y: 2, width: w, height: 15, fill: early ? "var(--fs-plotbg)" : "var(--fs-alarm)", stroke: "var(--fs-alarm)", "stroke-width": 1.2, class: "pl-bar" }));
      const q = text(svg, { x: (left ? x - w : x) + w / 2, y: 13.5, "text-anchor": "middle", class: "lbl" }, String(a)); q.style.fill = early ? "var(--fs-alarm)" : "var(--fs-plotbg)"; }
    const step = ticks(1, n, 4).filter(v => v >= 1 && v <= n - n * .04); step.forEach(v => text(svg, { x: X(v - 1), y: H - 4, "text-anchor": "middle" }, String(v)));
    svg._hv = { n, X, Y, top: TT, bottom: H - B, left: L, right: W - R, xLabel: k => k + 1, res: (hi - lo) / 1000, series: [{ name: T("统计量", "Statistic"), ys: c.stat }, { name: "h", ys: c.stat.map(() => c.h) }] };
    return svg;
  }

  // ---------------------------------------------------------------- 把结果区排成：大标题 → 操作 → 图版 | 页边注
  function form(out) { const g = out.closest && out.closest(".grid2"); return g && g.dataset.uxgrid && !g.children[0].contains(out) ? g : null; }
  function setBtn(g) {
    const b = el("button", { type: "button", class: "btn-small setbtn" });
    const paint = () => { const c = g.classList.contains("formcollapsed"); b.textContent = c ? T("改设置", "Change settings") : T("收起设置", "Hide settings"); b.setAttribute("data-noi18n", "1"); b.setAttribute("aria-expanded", c ? "false" : "true"); };
    b.onclick = () => { const open = g.classList.contains("formcollapsed"); g._keepForm = open; uxSetForm(g, !open); };
    new MutationObserver(paint).observe(g, { attributes: true, attributeFilter: ["class"] });
    if (typeof onLangWhileConnected === "function") onLangWhileConnected(b, paint); else document.addEventListener("langchange", paint);
    paint();
    return b;
  }
  let topSeq = 0;
  function arrange(out) {
    const ins = out.querySelector(":scope > .insight");
    const sec = out.closest("section.tab");
    const has = !!out.querySelector(".lay, .insight, .figure, table");
    if (sec && sec.id !== "tab-cases") sec.classList.toggle("has-plate", !!sec.querySelector(".plated") && (has || [...sec.querySelectorAll(".plated")].some(o => o !== out && o.querySelector(".lay"))));
    if (!ins || !out.querySelector(".figure, .plate, table")) { if (!has) out.classList.remove("plated"); return; }
    out.querySelectorAll(":scope > .concl, :scope > .lay").forEach(n => { if (n.classList.contains("concl")) n.remove(); });
    const main = el("div", { class: "lay-main" }), side = el("aside", { class: "lay-side" }), lay = el("div", { class: "lay" });
    [...out.childNodes].forEach(n => { if (n.nodeType === 1 && (n.classList.contains("repbar") || n.classList.contains("lay"))) return; (n === ins || (n.classList && n.classList.contains("rulenotes")) ? side : main).append(n); });
    // 紧挨着的两张以上的图收进一个图版（自动编号 a、b、c）
    main.querySelectorAll(":scope > .legend").forEach(l => { const f = l.nextElementSibling, t = f && f.classList.contains("figure") && f.querySelector(":scope > .ftitle"); if (t) t.after(l); });   // 图例放在图名下面
    main.querySelectorAll("table").forEach(t => {   // 宽表在自己的框里左右滚动，长文字换行，不撑宽页面
      t.querySelectorAll("td").forEach(d => { if (d.textContent.length > 24) d.classList.add("longcell"); });
      if (!t.parentElement.closest(".tab1, .tscroll, .grp-detail, .tablewrap, .swtable-wrap")) { const w = el("div", { class: "tscroll" }); t.before(w); w.append(t); }
    });
    let run = [];
    const flush = () => { if (run.length > 1) { const box = el("div", { class: "plate stack" }); run[0].before(box); box.append(...run); } run = []; };
    [...main.children].forEach(n => { if (n.classList.contains("figure")) run.push(n); else flush(); }); flush();
    // 图先于长表：优化设计页把收敛曲线和地形图（连同图例）放到表格前面
    if (out.id === "optOut") { const f = main.querySelector(":scope > .plate, :scope > .figure"), l = main.querySelector(":scope > .legend"); if (f) main.prepend(...[l, f].filter(Boolean)); }
    side.prepend(...side.querySelectorAll(":scope > .rulenotes"));
    lay.append(main, side);
    trim(ins, out.id);
    const hl = ins.querySelector(".ihl"), concl = el("div", { class: "concl lv-" + ([...ins.classList].find(c => ["good", "warn", "bad", "info"].includes(c)) || "info"), role: "heading", "aria-level": "2", "data-noi18n": "1" });
    const sync = () => { const h = ins.querySelector(".ihl"); if (h) { concl.textContent = ""; [...h.childNodes].forEach(c => concl.append(c.cloneNode(true))); concl.classList.toggle("long", (h.textContent || "").length > 34); } };
    if (hl) { sync(); out.append(concl); new MutationObserver(sync).observe(ins, { childList: true }); }
    out.append(lay);
    out.classList.add("plated");
    if (sec) sec.classList.toggle("has-plate", sec.id !== "tab-cases");
    const g = form(out);
    // 结果和它的运行表单在同一块面板里（单条路径、蒙特卡洛……）：设置收起时结论和图排最前，运行表单接在图下面；刚算完的那块排到最上面
    const pn = out.parentElement;
    if (g && pn && pn.classList.contains("panel") && [...pn.querySelectorAll("input, select, button.primary")].some(x => !out.contains(x))) {
      pn.classList.add("plfirst"); pn.style.order = String(-(++topSeq)); if (pn.parentElement) pn.parentElement.classList.add("plstack");
    }
    if (g) {
      if (FOLD.has(g.dataset.page) && !g._keepForm && !g.classList.contains("formcollapsed") && window.innerWidth > 1000 && typeof uxSetForm === "function") {
        uxSetForm(g, true, false);
        if (window.scrollY > 0 && g.getBoundingClientRect().top < 0) window.scrollTo({ top: 0, behavior: "auto" });
      }
    }
  }
  // 窄栏的长列表只露前几条，其余点“还有 N 条”展开；逐个偏移念数字的页面（表和曲线里已有）只露 1 条。加入报告时照样收全部
  const SHORT = { cmpOut: 1, arlOut: 1, swOut: 1 };
  function trim(ins, id) {
    ins.querySelectorAll(":scope > ul").forEach(ul => {
      const h = ul.previousElementSibling, find = h && /主要发现|Findings/i.test(h.textContent), keep = find && SHORT[id] ? SHORT[id] : 2, li = [...ul.children];
      if (li.length <= keep + 1 || ul.classList.contains("trimmed")) return;
      li.slice(keep).forEach(x => x.classList.add("xtra")); ul.classList.add("trimmed");
      const n = li.length - keep, b = el("button", { type: "button", class: "morebtn", "aria-expanded": "false", "data-noi18n": "1" });
      const say = () => { const open = ul.classList.contains("all"); b.textContent = open ? T("收起", "Show less") : T(`还有 ${n} 条`, `${n} more`); b.setAttribute("aria-expanded", String(open)); };
      b.onclick = () => { ul.classList.toggle("all"); say(); }; say(); ul.after(b);
    });
  }
  function ensureBar(out) {
    const bar = out.querySelector(":scope > .repbar"), g = form(out);
    if (bar && g && !bar.querySelector(".setbtn")) bar.prepend(setBtn(g));
  }
  const watched = new Set();
  // 登记一个结果区：以后每次画出新结果，自动排版（在浏览器绘制之前完成，不会闪）
  function watch(id) {
    const out = document.getElementById(id); if (!out || watched.has(out) || typeof MutationObserver === "undefined") return;
    watched.add(out);
    new MutationObserver(() => { arrange(out); ensureBar(out); }).observe(out, { childList: true });
    arrange(out); ensureBar(out);
  }
  const OUTS = ["ccOut", "cmpOut", "arlOut", "pathOut", "swOut", "anOut", "msaOut", "fcOut", "optOut", "alOut", "mlccOut", "caseChartOut"];
  // 结果出来后左边的设置自动收起、把整栏让给图的页面（按“改设置”随时展开，展开后就不再自动收）
  const FOLD = new Set(["cc", "cmp", "analysis", "msa", "forecast", "opt", "alarm", "sim", "sweep", "flow"]);
  // 有的结果区是进页面时才建的（扫描、案例）：每次切页再登记一遍
  function init() {
    const flow = document.getElementById("flowOut"); if (flow && typeof MutationObserver !== "undefined") new MutationObserver(() => ensureBar(flow)).observe(flow, { childList: true });
    const all = () => OUTS.forEach(watch); all(); document.addEventListener("pageshown", () => setTimeout(all, 0));
  }

  return { sigmaOf, zones, zoneRect, plate, cap, ticks, tickText, ruleNotes, notesBlock, placeMarks, distPlot, rulePlot, shiftPlot, curves, strip, marker, pOut, watch, arrange, init, WIDE, HALF, DASH };
})();
