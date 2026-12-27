"use strict";
// 首页：固定的一页，有没有数据都一样，打开时不向后端要任何计算。
//   名字和一句话 → 两个起点按钮 → 一张能拖的控制图（固定的 60 个模拟点，浏览器里直接画）→ 五个模块（各配一张小图）→ 全部功能（收起）。
// 当前项目（#now）：把你导入或生成的数据各画一张控制图，加上最近打开的页面；打开这一页才画。
// 快捷入口用 common.js 的 doStep() 执行（跳页、选分析种类、滚到对应按钮）。

const homeEn = () => typeof LANG !== "undefined" && LANG === "en";
const homeT = (zh, en) => (homeEn() ? en : zh);

// 两个起点：没有数据的人先看示例，有数据的人直接导入
const HOME_QUICK = [
  { t: "先用示例画一张图", d: "放入示例数据“轴径，25 组 × 5 件”，直接画出它的控制图。", primary: true, run: () => homeTryChart() },
  { t: "导入我的数据", d: "打开“数据”页，选一个 CSV 或 Excel 文件。", step: { go: "data", focus: "importPanel" } },
];

// 五个研究模块：点整块打开这个模块最常用的一页（模块的编号、名称、包含的页面见 common.js 的 MODULES）
const HOME_MODULES = {
  data: { d: "导入表格，或生成带故障的模拟数据", go: "data" },
  method: { d: "画控制图，或设计你自己的统计量", go: "cc" },
  sim: { d: "同一标准下，比哪种图发现得更快", go: "sweep" },
  empirical: { d: "分析真实数据，找出是哪个变量出了问题", go: "cases" },
  export: { d: "导出图、表、报告和整个项目", go: "project" },
};

// “先用示例画一张图”：和新手引导用的是同一段（tour.js），只多一步跳页
async function homeTryChart() {
  goPage("cc");
  if (typeof TOUR !== "undefined") TOUR.sampleTried = false;   // 示例被移除过也能再载入一次
  if (typeof tourRunCc === "function") { try { await tourRunCc(true); } catch (e) { console.warn("示例控制图", e); } }
}

// ---------------------------------------------------------------- 首页的主图：左边一条过程，右边点的分布
// 60 个固定的标准正态随机数（numpy default_rng(7718)，只取一次写在这里）；从第 31 个点起加上滑杆给的偏移 δ。
// 报警 = 超出 ±3σ。平均多少点报警按正态分布直接算（Plates.pOut），不做模拟。
const HOME_Z = [-1.55, -0.26, -0.84, 1.33, -1.48, 0.62, 0.85, 0.49, 0.2, -0.18, 2.22, -0.72, 0.25, 0.63, 1.62, -0.62, -0.63, 0.23, 1.23, 0.44, -0.49, -0.44, 1.02, -0.23, 0.48, -1.62, -0.41, 0.51, -0.69, 0.55,
  0.68, -1.2, 0.52, -0.04, -0.62, -0.69, 0.48, 1.11, 1.86, -1.73, -0.05, 1.57, 1.9, -1.75, -0.6, -0.78, -1.53, 2.37, 0.68, 0.54, -0.47, -0.44, 0.52, -0.38, 0.49, -0.96, -1.37, -0.74, 1.5, 0.53];
const HOME_TAU = 30;   // 前 30 个点正常
const HOME_HERO = { delta: 1.5, played: false, w: 0 };
const homeSeries = d => HOME_Z.map((z, i) => (i < HOME_TAU ? z : z + d));
const homeFirst = d => { const y = homeSeries(d), i = y.findIndex(v => Math.abs(v) > 3); return i < 0 ? 0 : i + 1; };   // 第几个点第一次报警；0 = 没有
function homeSay(d) {
  const at = homeFirst(d), avg = fmt(1 / Plates.pOut(d), d < 2 ? 0 : 1);
  if (!d) return homeT(`过程正常：60 个点都在控制限里。平均 ${avg} 个点才误报一次`, `In control: all 60 points stay inside the limits. One false alarm every ${avg} points on average`);
  return at ? homeT(`第 ${at} 个点报警，偏移开始后的第 ${at - HOME_TAU} 个；平均要 ${avg} 个点`, `Alarm at point ${at}, the ${homeNth(at - HOME_TAU)} after the shift; ${avg} on average`)
    : homeT(`偏移太小，这 30 个点里没有报警；平均要 ${avg} 个点`, `Too small a shift: no alarm in these 30 points; ${avg} on average`);
}
const homeNth = n => n + (n % 100 > 10 && n % 100 < 14 ? "th" : ["th", "st", "nd", "rd"][n % 10] || "th");
function homeHeroSvg(d, W, play) {
  const wide = W >= 640, H = wide ? 306 : 250, dens = wide ? Math.min(250, Math.round(W * .23)) : 0, L = 10, R = dens ? dens + 74 : 46, T = 30, B = 26, lo = -3.9, hi = 5.6;
  const n = HOME_Z.length, x1 = W - R, X = i => L + 6 + (x1 - L - 12) * i / (n - 1), Y = v => T + (H - T - B) * (1 - (v - lo) / (hi - lo));
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", class: "hh" + (play ? " play" : ""), "aria-label": homeT("控制图：60 个点，后 30 个点的均值偏移了；右边是点的分布", "Control chart of 60 points, the last 30 after a mean shift; the distribution on the right") });
  const add = (tag, a, s) => { const e = svgEl(tag, a); if (s !== undefined) e.textContent = s; svg.append(e); return e; };
  const band = (a, b, c, x = L, w = x1 - L) => add("rect", { x, y: Y(b).toFixed(1), width: w.toFixed(1), height: (Y(a) - Y(b)).toFixed(1), class: c });
  const dx = x1 + 58;   // 右边分布图的左沿
  const strip = (x, w) => { band(3, hi, "hh-out", x, w); band(lo, -3, "hh-out", x, w); band(2, 3, "hh-z2", x, w); band(-3, -2, "hh-z2", x, w); band(1, 2, "hh-z1", x, w); band(-2, -1, "hh-z1", x, w); };
  strip(L, x1 - L); if (dens) strip(dx, dens);
  [[3, "UCL", "hh-lim"], [0, wide ? "CL" : "", "hh-cl"], [-3, "LCL", "hh-lim"]].forEach(([v, s, c]) => {
    add("line", { x1: L, y1: Y(v), x2: x1, y2: Y(v), class: c }); if (dens) add("line", { x1: dx, y1: Y(v), x2: dx + dens, y2: Y(v), class: c });
    if (s) add("text", { x: x1 + 8, y: Y(v) + 4, class: "hh-t " + (v ? "hh-tl" : "") }, s); });
  // 偏移从哪里开始
  const xs = (X(HOME_TAU - 1) + X(HOME_TAU)) / 2;
  if (d) { add("line", { x1: xs, y1: T - 6, x2: xs, y2: H - B, class: "hh-tau" }); add("text", { x: xs + 7, y: T - 8, class: "hh-t" }, homeT("过程从这里开始偏移", "The process shifts here")); }
  add("text", { x: L, y: T - 8, class: "hh-t" }, homeT("正常", "In control"));
  const y = homeSeries(d);
  add("path", { d: y.map((v, i) => `${i ? "L" : "M"}${X(i).toFixed(1)},${Y(v).toFixed(1)}`).join(""), class: "hh-line", pathLength: 1 });
  y.forEach((v, i) => { const out = Math.abs(v) > 3, c = add("circle", { cx: X(i).toFixed(1), cy: Y(v).toFixed(1), r: out ? 4.6 : wide ? 2.7 : 1.9, class: out ? "hh-bad" : "hh-pt" }); if (play) c.style.animationDelay = Math.round(i * 24) + "ms"; });
  const at = homeFirst(d);
  if (at) {   // 第一次报警：小旗写第几个点；放在点的左上方，左边的点都在控制限里，不会压住
    const s = homeT(`第 ${at} 点报警`, `Alarm at ${at}`), w = homeEn() ? 84 : 86, x = Math.max(L, X(at - 1) - w + 8), yy = Math.max(T + 1, Y(y[at - 1]) - 34), g = svgEl("g", { class: "hh-flag" });
    g.append(svgEl("line", { x1: X(at - 1), y1: yy + 20, x2: X(at - 1), y2: Y(y[at - 1]) - 6 }), svgEl("rect", { x, y: yy, width: w, height: 20 }));
    const t = svgEl("text", { x: x + w / 2, y: yy + 14.2, "text-anchor": "middle" }); t.textContent = s; g.append(t); svg.append(g);
  }
  add("line", { x1: L, y1: H - B, x2: x1, y2: H - B, class: "hh-ax" });
  [1, 10, 20, 30, 40, 50, 60].forEach(k => add("text", { x: X(k - 1), y: H - 8, "text-anchor": k === 1 ? "start" : "middle", class: "hh-t" }, String(k)));
  if (dens) {   // 分布：灰是正常时，黑是偏移后，朱红是越过控制限的部分
    const pdf = z => Math.exp(-z * z / 2) / Math.sqrt(2 * Math.PI), P = q => dx + (dens - 8) * q / .41;
    const curve = (mu, a, b) => { let s = ""; for (let j = 0; j <= 90; j++) { const v = a + (b - a) * j / 90; s += `${j ? "L" : "M"}${P(pdf(v - mu)).toFixed(1)},${Y(v).toFixed(1)}`; } return s; };
    const area = (mu, a, b) => `${curve(mu, a, b)}L${dx},${Y(b).toFixed(1)}L${dx},${Y(a).toFixed(1)}Z`;
    add("path", { d: area(0, lo, hi), class: "hh-d0" }); if (d) add("path", { d: curve(d, lo, hi), class: "hh-d1" });
    add("path", { d: area(d, 3, hi), class: "hh-tail" }); add("path", { d: area(d, lo, -3), class: "hh-tail" });
    add("line", { x1: dx, y1: T, x2: dx, y2: H - B, class: "hh-ax" });
    add("text", { x: dx, y: T - 8, class: "hh-t" }, homeT("点的分布", "Distribution of the points")); add("text", { x: dx, y: H - 8, class: "hh-t" }, d ? homeT("灰：正常　黑：偏移后", "grey: before, black: after") : homeT("灰：正常", "grey: in control"));
  }
  return svg;
}
function renderHomeHero(play) {
  const box = $("homeHero"); if (!box || typeof Plates === "undefined" || !box.replaceChildren) return;
  const W = Math.round(box.clientWidth || 0); if (W < 200) return;   // 首页没显示时不画
  HOME_HERO.w = W;
  const host = el("div", { class: "hhfig" }), num = el("output", { for: "homeDelta" }), say = el("span", { id: "homeSay" });
  const inp = el("input", { type: "range", min: 0, max: 3, step: .25, value: HOME_HERO.delta, id: "homeDelta", "aria-label": homeT("过程偏移多少", "Size of the shift") });
  const row = el("div", { class: "dslide" }); row.append(el("label", { for: "homeDelta" }, homeT("过程偏移", "Process shift")), num, inp, say);
  const paint = p => { const d = HOME_HERO.delta; num.textContent = fmt(d, 2) + "σ"; say.textContent = homeSay(d); host.replaceChildren(homeHeroSvg(d, W, p)); };
  inp.addEventListener("input", () => { HOME_HERO.delta = +inp.value; paint(false); });
  paint(!!play); box.replaceChildren(row, host, el("p", { class: "hhnote" }, homeT("示意图：60 个固定的模拟点，不是你的数据。拖动滑杆，看偏移多大时控制图能发现。", "Illustration with 60 fixed simulated points, not your data. Drag the slider to see how large a shift the chart can catch.")));
}

// ---------------------------------------------------------------- 五个模块的小图（200 × 96，只用上面那 60 个点和现成的公式）
const HOME_THUMB = {
  // 一张表变成一串点
  data(a) {
    for (let r = 0; r < 6; r++) for (let c = 0; c < 3; c++) a("rect", { x: 2 + c * 22, y: 10 + r * 13.6, width: 17, height: r ? 4 : 6, class: r ? "ht-g" : "ht-k" });
    a("path", { d: "M74 48h16m-5 -4.5l5 4.5l-5 4.5", class: "ht-l" });
    a("line", { x1: 102, y1: 90, x2: 198, y2: 90, class: "ht-ax" });
    HOME_Z.slice(4, 22).forEach((z, i) => a("circle", { cx: 106 + i * 5.3, cy: 48 - z * 13, r: 2.3, class: "ht-p" }));
  },
  // EWMA：灰点是原始数据，黑线是平滑后的统计量，蓝虚线是控制限（λ = 0.2，±2.86σ，限值为稳态）
  method(a) {
    const lam = .2, h = 2.86 * Math.sqrt(lam / (2 - lam)), y = HOME_Z.slice(16, 46).map((z, i) => z + (i >= 14 ? 1.25 : 0)); let e = 0; const w = y.map(v => (e = lam * v + (1 - lam) * e)), X = i => 4 + i * 6.6, Y = v => 55 - v * 17;
    y.forEach((v, i) => a("circle", { cx: X(i), cy: Y(Math.max(-2.2, Math.min(2.9, v))), r: 1.6, class: "ht-g" }));
    [h, -h].forEach(v => a("line", { x1: 2, x2: 198, y1: Y(v), y2: Y(v), class: "ht-b" }));
    a("path", { d: w.map((v, i) => `${i ? "L" : "M"}${X(i).toFixed(1)},${Y(v).toFixed(1)}`).join(""), class: "ht-l" });
    w.forEach((v, i) => { if (v > h) a("circle", { cx: X(i), cy: Y(v), r: 2.8, class: "ht-r" }); });
  },
  // 三种图校准到 ARL₀ = 370 后的 ARL 曲线（单值图按正态分布、EWMA λ = 0.1 和 CUSUM k = 0.5 按马尔可夫链算好，写死在这里）
  sim(a) {
    const D = [0, .25, .5, .75, 1, 1.25, 1.5, 2, 2.5, 3], C = [[370, 280.9, 155.1, 81.1, 43.9, 24.9, 15, 6.3, 3.2, 2], [370, 89.3, 28.2, 14.7, 9.7, 7.3, 5.8, 4.2, 3.3, 2.8], [370, 121.6, 35.3, 16.2, 9.9, 7.1, 5.5, 3.9, 3, 2.5]];
    const X = d => 6 + d * 62, Y = v => 90 - Math.log10(v) * 32;
    a("path", { d: "M4 6V90H198", class: "ht-ax" });
    C.forEach((c, k) => a("path", { d: c.map((v, i) => `${i ? "L" : "M"}${X(D[i]).toFixed(1)},${Y(v).toFixed(1)}`).join(""), class: ["ht-l", "ht-l ht-c2", "ht-l ht-c3"][k] }));
    C.forEach((c, k) => c.forEach((v, i) => { if (i && i % 2 === 0) a("circle", { cx: X(D[i]), cy: Y(v), r: 2.2, class: ["ht-p", "ht-p2", "ht-p3"][k] }); }));
    a("text", { x: 62, y: 20, class: "ht-t" }, homeT("Shewhart 图", "Shewhart")); a("text", { x: 14, y: 82, class: "ht-t" }, homeT("EWMA、CUSUM", "EWMA, CUSUM"));
  },
  // 报警后各变量的份额：红的那根是出问题的变量
  empirical(a) {
    [.12, .2, .86, .27, .15].forEach((v, i) => { const y = 5 + i * 17.6; a("text", { x: 2, y: y + 10, class: "ht-t" }, "x" + (i + 1)); a("rect", { x: 24, y, width: (172 * v).toFixed(1), height: 12, class: i === 2 ? "ht-r" : "ht-g" }); });
    a("line", { x1: 24, y1: 2, x2: 24, y2: 92, class: "ht-ax" });
  },
  // 一份带图的报告
  export(a) {
    a("path", { d: "M56 3h84v90h-84z", class: "ht-pg" }); a("path", { d: "M70 9h84v84h-84z", class: "ht-pg" });
    a("rect", { x: 80, y: 17, width: 50, height: 5, class: "ht-k" });
    a("path", { d: "M80 56V30M80 56H144", class: "ht-ax" }); a("line", { x1: 80, y1: 36, x2: 144, y2: 36, class: "ht-b" });
    a("path", { d: HOME_Z.slice(26, 40).map((z, i) => `${i ? "L" : "M"}${(82 + i * 4.6).toFixed(1)},${(47 - (z + (i > 4 ? .8 : 0)) * 5).toFixed(1)}`).join(""), class: "ht-l" });
    [64, 71, 78, 85].forEach((y, i) => a("rect", { x: 80, y, width: i === 3 ? 40 : 64, height: 2.6, class: "ht-g" }));
  },
};
function homeThumb(id) {
  const svg = svgEl("svg", { viewBox: "0 0 200 96", "aria-hidden": "true", class: "hthumb" });
  HOME_THUMB[id]((tag, at, s) => { const e = svgEl(tag, at); if (s !== undefined) e.textContent = s; svg.append(e); }); return svg;
}

function renderHomeTop() {
  const q = $("homeQuick");
  if (q) {
    q.innerHTML = "";
    HOME_QUICK.forEach(c => {
      const b = el("button", { class: c.primary ? "primary" : "", type: "button", title: c.d }, c.t);
      b.onclick = () => (c.run ? c.run() : doStep(c.step));
      q.append(b);
    });
  }
  const box = $("homeModules");
  if (box) {
    box.innerHTML = "";
    MODULES.filter(m => HOME_MODULES[m.id]).forEach(m => {
      const info = HOME_MODULES[m.id], b = el("button", { class: "modidx mod-" + m.id, type: "button" });
      b.append(homeThumb(m.id), el("b", {}, el("i", {}, String(m.num)), el("span", {}, m.name)), el("span", { class: "d" }, info.d));
      b.onclick = () => doStep(info);
      box.append(b);
    });
  }
  renderRecent();
}

// ---------------------------------------------------------------- 当前项目：每份数据一张控制图
// 走 /api/stats/chart（try_only，不写进分析记录）；只在打开这一页时画，最多 4 份，其余的到“数据”页看。
const NOW_PAGE = { seq: 0, key: "", max: 4 };
async function homePost(url, body) {
  const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }), j = await r.json();
  if (!r.ok || j.error) throw new Error(j.error || r.status);
  return j;
}
// 一份数据画什么：有子组列画均值图，计数列画 C 图，否则画单值图；太长的只画最后 400 行
function homeRequests(ds) {
  const role = c => colRole(ds, c), cols = ds.columns || [], num = ds.numeric || cols;
  const m = cols.find(c => num.includes(c) && role(c) === "measure"), n = cols.find(c => num.includes(c) && role(c) === "count"), g = cols.find(c => role(c) === "group");
  const out = [], rows = ds.rows || 0, cut = rows > 400 ? { row_from: rows - 399, row_to: rows } : {};
  if (m && g) out.push({ dataset: ds.id, chart: "xbar_r", column: m, by: g, limits_from: "estimate" });
  if (m) out.push({ dataset: ds.id, chart: "imr", column: m, limits_from: "estimate", ...cut });
  if (n) out.push({ dataset: ds.id, chart: "c", column: n, limits_from: "estimate", ...cut });
  return out;
}
function homeOpenBtn(fig, go) {
  const bt = fig.querySelector(".fbtns"); if (!bt) return fig;
  const b = el("button", { type: "button", class: "btn-small" }, "打开"); b.onclick = go; bt.prepend(b); return fig;
}
function homeChartFig(r, title, go) {
  title = homeEn() ? tr(title) : title;
  const p = r.panels[0];
  const svg = ccPlot(p, { width: 560, height: 226, phase: phaseMode(r), xTitle: r.axis ? (homeEn() ? r.axis.x.en : r.axis.x.zh) : "", yTitle: homeEn() ? p.en : p.zh, notes: [] });
  const nf = new Set((p.flagged || []).map(f => f.i)).size, n = p.y.filter(Number.isFinite).length;
  return { fig: homeOpenBtn(figure(title, svg), go),
    cap: homeT(`${title}，${n} 个点，${nf ? `${nf} 个触发判异规则` : "没有点触发判异规则"}`, `${title}: ${n} points, ${nf ? `${nf} flagged by the rules` : "none flagged by the rules"}`) };
}
// 图题里的数据名：示例去掉“示例（模拟）：”；英文界面先按整个名字找译名再去掉前缀
const nowName = (ds, q) => { const n = String(ds.name || q.column); return homeEn() ? String(tr(n)).replace(/^(Sample|Example)( \([^)]*\))?: /, "") : n.replace(/^示例（模拟）：|^示例：/, ""); };
async function renderNow() {
  const box = $("nowPlate"); if (!box || typeof Plates === "undefined" || typeof ccPlot === "undefined") return;
  const list = typeof DATASETS !== "undefined" ? DATASETS : [], last = typeof CC !== "undefined" && CC.last && CC.last.panels && CC.last.panels.length ? CC.last : null;
  const key = [homeEn() ? "en" : "zh", list.map(d => d.id).join(","), last ? (last._homeId = last._homeId || Math.random()) : ""].join("|");
  if (key === NOW_PAGE.key && box.firstChild) return;
  NOW_PAGE.key = key; const my = ++NOW_PAGE.seq, stale = () => my !== NOW_PAGE.seq;
  const lead = $("nowLead"); if (lead) { lead.setAttribute("data-noi18n", "1"); lead.textContent = list.length ? homeT(`现在有 ${list.length} 份数据，${list.length > NOW_PAGE.max ? `下面画出最近的 ${NOW_PAGE.max} 份` : "各画一张控制图"}。`, `${list.length} dataset${list.length > 1 ? "s" : ""}; ${list.length > NOW_PAGE.max ? `the latest ${NOW_PAGE.max} are drawn below` : "one control chart each"}.`)
    : homeT("还没有数据。导入一份，或先放入示例，这里就会画出它们的控制图。", "No data yet. Import a file or load the examples, and their control charts appear here."); }
  if (!list.length && !last) {
    const acts = el("div", { class: "actions" }), a = el("button", { type: "button", class: "primary" }, "导入我的数据"), b = el("button", { type: "button" }, "载入示例数据");
    a.onclick = () => doStep(HOME_QUICK[1].step); b.onclick = async () => { b.disabled = true; try { await loadSampleData(); } catch (e) { console.warn(e); } b.disabled = false; renderNow(); };
    acts.append(a, b); box.replaceChildren(acts); return;
  }
  box.replaceChildren(el("p", { class: "small", role: "status" }, "正在画图……"));
  const charts = [];
  if (last) { const nm = homeEn() ? last.chart_name.en : last.chart_name.zh; charts.push(homeChartFig(last, `${nm} · ${last.input.column || (last.input.columns || []).join("、")}`, () => goPage("cc"))); }
  const used = last && CC.req ? CC.req.dataset : null;
  const order = [...list].reverse().sort((a, b) => ((a.meta && a.meta.sample) ? 1 : 0) - ((b.meta && b.meta.sample) ? 1 : 0)).filter(d => d.id !== used);
  for (const ds of order) {
    if (charts.length >= NOW_PAGE.max) break;
    for (const q of homeRequests(ds)) {
      try { const r = await homePost("/api/stats/chart", { ...q, try_only: true }); if (stale()) return;
        charts.push(homeChartFig(r, nowName(ds, q), () => { goPage("cc"); if ($("ccDs")) { $("ccDs").value = ds.id; $("ccDs").dispatchEvent(new Event("change", { bubbles: true })); $("ccChart").value = q.chart; $("ccChart").dispatchEvent(new Event("change", { bubbles: true })); if ($("ccCol")) $("ccCol").value = q.column; } })); break;
      } catch (e) { /* 这份数据画不了这种图：换下一种 */ }
    }
  }
  if (stale()) return;
  if (!charts.length) { box.replaceChildren(el("p", { class: "small" }, "这些数据里没有能直接画控制图的数值列。到“数据”页看看列的角色。")); return; }
  const L = i => String.fromCharCode(97 + i);
  box.classList.toggle("one", charts.length === 1);
  box.replaceChildren(Plates.plate(charts.map(c => c.fig), charts.map((c, i) => homeT(`${L(i)}，${c.cap}。`, `${L(i)}, ${c.cap}. `)).join("").trim()));
}

// “最近”：最近打开过的页面（存在浏览器本地）
function renderRecent() {
  const box = $("homeRecent"); if (!box) return;
  box.innerHTML = "";
  const list = recentPages();
  if (!list.length) { box.append(el("p", { class: "small" }, "还没有打开过其他页面。")); return; }
  list.forEach(pg => {
    const m = moduleOf(pg);
    const b = el("button", { class: "recent" + (m ? " mod-" + m.id : ""), type: "button" });
    b.append(icon(PAGE_ICONS[pg] || "arrow"), el("span", {}, PAGE_TITLES[pg] || pg));
    if (m && m.num) b.append(el("span", { class: "tag gray" }, m.name));
    b.onclick = () => goPage(pg);
    box.append(b);
  });
}

const METHOD_CATS = [
  { title: "仿真实验", cards: [
    { t: "单条路径演示", d: "生成一条带故障的模拟序列，看各控制图何时报警。", go: "sim", focus: "runPath", tag: "智能解读" },
    { t: "蒙特卡洛 ARL 比较", d: "把各图校准到同一 ARL₀，比较不同偏移下的 ARL₁。", go: "sim", focus: "runArl", tag: "智能解读" },
    { t: "生成模拟数据集", d: "按设定的过程和故障生成数据，供分析页使用。", go: "data", focus: "simDs" } ] },
  { title: "数据处理", cards: [
    { t: "导入 CSV / Excel", d: "自动识别分隔符和编码，支持 .xlsx 多工作表。", go: "data", focus: "file" },
    { t: "数据整理", d: "选列、删缺失、宽表转长表、加子组列。", go: "data", focus: "dsList" } ] },
  { title: "描述与检验", cards: [
    { t: "正态性检验", d: "Shapiro-Wilk、Anderson-Darling、偏度峰度和概率图。", go: "analysis", kind: "normality", tag: "智能解读" },
    { t: "假设检验", d: "t 检验、比例、方差、方差分析和非参数检验共 12 种。", go: "analysis", kind: "test", tag: "智能解读" } ] },
  { title: "质量控制", cards: [
    { t: "过程能力分析", d: "Cp、Cpk、Pp、Ppk、Cpm、PPM，可做 Box-Cox 变换。", go: "analysis", kind: "capability", tag: "智能解读" },
    { t: "控制图库", d: "EWMA、CUSUM、MEWMA、MCUSUM、T²、PCA、机器学习等，参数可调。", go: "sim", focus: "charts", tagFn: () => (typeof METHODS !== "undefined" && METHODS.length ? `${METHODS.length} 种` : "") },
    { t: "经典质量控制图", d: "I-MR、X̄-R、X̄-S、P、NP、U、C、Laney、Z-MR，带 8 条判异规则。", go: "cc", ccChart: "xbar_r", tag: "智能解读" },
    { t: "运行图与帕累托图", d: "游程检验看聚集、趋势、振荡；帕累托图找主要缺陷类别。", go: "cc", ccChart: "run", tag: "智能解读" } ] },
  { title: "研究对比", cards: [
    { t: "多图对比与故障定位", d: "一张表一张图：ARL₀、ARL₁、检出率、延迟、误报和定位；模拟或带标签的真实数据。", go: "cmp", tag: "智能解读" },
    { t: "预测模型", d: "趋势回归、ARIMA、指数平滑、灰色 GM(1,1)，给出预测区间，并用残差控制图找异常。", go: "forecast", tag: "智能解读" },
    { t: "优化设计控制图", d: "遗传算法、粒子群、模拟退火选 EWMA、CUSUM 参数；X̄ 图经济设计。", go: "opt", tag: "智能解读" },
    { t: "多元与测量系统", d: "T² 与 PCA 多元控制图、量具 R&R、方差分析与 Tukey 比较。", go: "msa", tag: "智能解读" },
    { t: "可解释报警", d: "报警后找出变化从哪行开始、是阶跃还是漂移、哪个变量出问题、像哪类旧故障。", go: "alarm", tag: "智能解读" } ] },
  { title: "AI 与报告", cards: [
    { t: "AI 助手", d: "用你自己的密钥，让 AI 调用控制台功能并核对数字；每页右下角也能带着这一页的结果问 AI。", go: "ai" },
    { t: "分步教程", d: "八个跟着做的教程，从画第一张控制图到导出报告，都用自带的示例数据。", go: "help" },
    { t: "一键流程", d: "正态性 → 控制图 → 过程能力等几步一次跑完；也能把做过的分析存成流程，换数据重放。", go: "flow", tag: "智能解读" },
    { t: "一键报告与项目复现", d: "收集结果，自动写方法、结果、讨论草稿（可让 AI 润色），一键导出 Word / PDF；图片可导出 300 dpi 以上 PNG、SVG、PDF；保存数据、参数和随机种子。", go: "report" },
    { t: "流程图与技术路线图", d: "用文字写节点和箭头，自动排版；技术路线图、监控流程、工程背景示意图模板。", go: "diagram" },
    { t: "导出整个项目", d: "代码、数据、图表、设置和随机种子打成一个压缩包，附说明和复现脚本；也可以存成一个项目文件以后打开。", go: "project" },
    { t: "使用指南", d: "完整的使用手册，带目录；右上角“帮助”里也能打开，还能重新看新手引导。", go: "guide" } ] },
  { title: "研究记录", cards: [
    { t: "研究笔记本", d: "研究方案模板与规格冻结、文献卡片（Zotero 导入）、论文笔记、实验记录、待办与进度。", go: "notebook" } ] },
];

function renderHome() {
  const box = $("methodCats"); if (!box) return;
  box.innerHTML = "";
  METHOD_CATS.forEach(cat => {
    const sec = el("div", { class: "cat" }); sec.append(el("h3", {}, cat.title));
    const grid = el("div", { class: "cards" });
    cat.cards.forEach(c => {
      const b = el("button", { class: "mcard" + (c.soon ? " soon" : "") });
      b.append(el("b", {}, c.t), el("span", { class: "d" }, c.d));
      const tag = c.soon ? `即将加入 · ${c.soon}` : (c.tagFn ? c.tagFn() : c.tag);
      if (tag) b.append(el("span", { class: "tag" + (c.soon ? " gray" : "") }, tag));
      if (!c.soon) b.onclick = () => openMethod(c);
      grid.append(b);
    });
    sec.append(grid); box.append(sec);
  });
}

// 滚到目标前，先把收起的设置栏和折叠的面板打开（不然目标不在屏幕上，点了像没反应）
function revealTarget(t) {
  for (let n = t; n && n !== document.body; n = n.parentElement) {
    if (n._pu && !n._pu.isOpen()) n._pu.set(true, false);
    if (n.tagName === "DETAILS" && !n.open) n.open = true;
    if (n.classList && n.classList.contains("formcollapsed") && typeof uxSetForm === "function") { n._keepForm = true; uxSetForm(n, false, false); }
  }
  const tall = t.getBoundingClientRect().height > window.innerHeight * .8;
  t.scrollIntoView({ behavior: "smooth", block: tall ? "start" : "center" });
}
function openMethod(c) {
  if (c.ccChart && $("ccChart")) { $("ccChart").value = c.ccChart; $("ccChart").dispatchEvent(new Event("change", { bubbles: true })); }
  goPage(c.go);
  if (c.kind && $("anKind")) { $("anKind").value = c.kind; $("anKind").dispatchEvent(new Event("change", { bubbles: true })); }
  if (c.focus && $(c.focus)) setTimeout(() => revealTarget($(c.focus)), 50);
}

const homeShown = id => { const t = $("tab-" + id); return !!t && !t.classList.contains("hidden"); };
onDatasets(() => { if (homeShown("now")) renderNow(); });
fetch("/api/methods").then(r => r.json()).then(() => renderHome()).catch(() => {});   // 只为“控制图库”卡片上的种数，不做计算
renderHome();
renderHomeTop();
document.addEventListener("langchange", () => { renderHome(); renderHomeTop(); if (homeShown("home")) renderHomeHero(false); if (homeShown("now")) renderNow(); });

// 页面打开时保持干净，不自动跑示例；第一次显示首页时，主图从左到右画一遍
document.addEventListener("pageshown", (ev) => {
  const name = ev.detail && ev.detail.name;
  if (name === "home") { renderHomeHero(!HOME_HERO.played); HOME_HERO.played = true; }
  if (name === "now") { renderRecent(); renderNow(); }
});
// 窗口变宽变窄：图按新的宽度重画，字不跟着缩小
if (typeof window !== "undefined" && typeof window.addEventListener === "function") window.addEventListener("resize", () => {
  const b = $("homeHero"); if (b && homeShown("home") && Math.abs((b.clientWidth || 0) - HOME_HERO.w) > 2) renderHomeHero(false);
});
