"use strict";
// 首页：标题和三个起点 → 图版（项目里的数据画成控制图 + 偏移滑杆联动的检测延迟和分布）→ 五个研究模块的目录 → 最近访问 / 工具箱 → 全部功能（按类别）。
// 快捷入口和模块按钮都用 common.js 的 doStep() 执行（跳页、选分析种类、滚到对应按钮）。

// “从这里开始”：三个最常用的起点
const HOME_QUICK = [
  { t: "一键 ARL 对比", d: "把几张控制图校准到同一 ARL₀，再在一串偏移上比较 ARL₁ 和 ARL 曲线。", icon: "curve", mod: "sim",
    step: { go: "sweep", focus: "swRun" } },
  { t: "载入示例数据", d: "放入 NIST 公开数据和几份模拟数据，然后打开“数据”页查看。", icon: "database", mod: "data",
    step: { go: "data", act: "samples" } },
  { t: "设计因果数据集", d: "画出变量之间的因果关系，在根因上加故障，生成带标签的数据。", icon: "causal", mod: "data",
    step: { go: "causal" } },
];

// 五个研究模块：每个模块 2–3 个关键操作（模块的编号、名称、图标、包含的页面见 common.js 的 MODULES）
const HOME_MODULES = {
  data: { d: "导入自己的数据、生成模拟数据，或按因果结构生成带标签的数据。", actions: [
    { t: "导入 CSV / Excel", go: "data", focus: "importPanel" },
    { t: "生成模拟数据", go: "data", focus: "simDs" },
    { t: "设计因果数据集", go: "causal" } ] },
  method: { d: "选择或定义监控统计量：经典质量控制图、参数优化设计，以及你自己的新统计量。", actions: [
    { t: "定义新统计量", go: "method" },
    { t: "质量控制图", go: "cc" },
    { t: "优化设计", go: "opt" } ] },
  sim: { d: "设定过程和故障，校准到同一 ARL₀，做偏移扫描和多图对比。", actions: [
    { t: "模拟与 ARL", go: "sim" },
    { t: "ARL₀ 校准与偏移扫描", go: "sweep" },
    { t: "多图对比与故障定位", go: "cmp" } ] },
  empirical: { d: "真实数据集（内置实测数据、公开数据集、你导入的数据）一键做案例分析；再做检验、过程能力、多元监控、报警解释和预测。", actions: [
    { t: "真实数据集", go: "cases" },
    { t: "统计分析", go: "analysis" },
    { t: "可解释报警", go: "alarm" },
    { t: "多元与测量系统", go: "msa" } ] },
  export: { d: "把整个项目带走：保存项目文件，或把代码、数据、图表、设置和随机种子打成一个压缩包；论文初稿和报告是其中的导出格式。", actions: [
    { t: "导出项目", go: "project" },
    { t: "论文初稿", go: "paper" },
    { t: "报告与项目", go: "report" } ] },
};

function renderHomeTop() {
  const q = $("homeQuick");
  if (q) {
    q.innerHTML = "";
    HOME_QUICK.forEach((c, i) => {
      const b = el("button", { class: i === 1 ? "primary" : "", type: "button", title: c.d }, c.t);
      b.onclick = () => doStep(c.step);
      q.append(b);
    });
  }
  const box = $("homeModules");
  if (box) {
    box.innerHTML = "";
    MODULES.filter(m => HOME_MODULES[m.id]).forEach(m => {
      const info = HOME_MODULES[m.id];
      const card = el("div", { class: "modidx mod-" + m.id, title: info.d });
      card.append(el("h2", {}, m.name));
      info.actions.forEach(a => {
        const b = el("button", { type: "button" }, a.t);
        b.onclick = () => doStep(a);
        card.append(b);
      });
      box.append(card);
    });
  }
  const tools = $("homeTools");
  if (tools) {
    tools.innerHTML = "";
    const m = MODULES.find(x => x.id === "tools");
    (m ? m.pages : []).forEach(pg => {
      const b = el("button", { class: "toolbtn", type: "button" });
      b.append(icon(PAGE_ICONS[pg] || "arrow"), document.createTextNode(PAGE_TITLES[pg] || pg));
      b.onclick = () => goPage(pg);
      tools.append(b);
    });
  }
  renderRecent();
}

// ---------------------------------------------------------------- 首页图版
// 有数据时：a、b 是项目里数据的控制图（先放你刚画过的，再放最近导入的数据），c、d 是偏移滑杆联动的两张图；
// 没有数据时只有滑杆的两张图。图都现算：控制图走 /api/stats/chart，检测快慢走 /api/compare（快速试算、固定种子，结果记在本机）。
const HOME_PLATE = { seq: 0, key: "", delta: 1, arl: null };
const homeEn = () => typeof LANG !== "undefined" && LANG === "en";
const homeT = (zh, en) => (homeEn() ? en : zh);
const HOME_ARL = { mode: "simulation", process: { model: "iid", noise: "normal", dim: 1 }, target_arl0: 370, seed: 1, n_cal: 2000, n_val: 2000, n_oc: 1000, window: 10, n_loc: 0,
  charts: [{ type: "shewhart" }, { type: "ewma", lam: 0.1 }, { type: "cusum", k: 0.5 }], fault: { type: "mean_shift", tau: 1, deltas: [0.25, 0.5, 0.75, 1, 1.25, 1.5, 2, 2.5, 3] } };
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
async function renderHomePlate() {
  const box = $("homePlate"); if (!box || typeof Plates === "undefined" || typeof ccPlot === "undefined") return;
  const list = typeof DATASETS !== "undefined" ? DATASETS : [], last = typeof CC !== "undefined" && CC.last && CC.last.panels && CC.last.panels.length ? CC.last : null;
  const key = [homeEn() ? "en" : "zh", list.map(d => d.id).join(","), last ? (last._homeId = last._homeId || Math.random()) : ""].join("|");
  if (key === HOME_PLATE.key && box.firstChild) return;
  HOME_PLATE.key = key; const my = ++HOME_PLATE.seq, stale = () => my !== HOME_PLATE.seq;
  const charts = [];
  if (last) { const nm = homeEn() ? last.chart_name.en : last.chart_name.zh; charts.push(homeChartFig(last, `${nm} · ${last.input.column || (last.input.columns || []).join("、")}`, () => goPage("cc"))); }
  const used = last && CC.req ? CC.req.dataset : null;
  const order = [...list].reverse().sort((a, b) => ((a.meta && a.meta.sample) ? 1 : 0) - ((b.meta && b.meta.sample) ? 1 : 0)).filter(d => d.id !== used);
  for (const ds of order) {
    if (charts.length >= 2) break;
    for (const q of homeRequests(ds)) {
      try { const r = await homePost("/api/stats/chart", { ...q, try_only: true }); if (stale()) return;
        charts.push(homeChartFig(r, String(ds.name || q.column).replace(/^示例（模拟）：|^示例：/, ""), () => { goPage("cc"); if ($("ccDs")) { $("ccDs").value = ds.id; $("ccDs").dispatchEvent(new Event("change", { bubbles: true })); $("ccChart").value = q.chart; $("ccChart").dispatchEvent(new Event("change", { bubbles: true })); if ($("ccCol")) $("ccCol").value = q.column; } })); break;
      } catch (e) { /* 这份数据画不了这种图：换下一种 */ }
    }
  }
  // 数据的图算好就先放上去；ARL 曲线要多算一会儿，算完再补进来（机器忙时首页也不会空着）
  if (!HOME_PLATE.arl) {
    homePaint(box, charts, list, true);
    try { HOME_PLATE.arl = await homePost("/api/compare", HOME_ARL); } catch (e) { console.warn("首页 ARL 曲线", e); }
    if (stale()) return;
  }
  homePaint(box, charts, list);
}
// 曲线还没算完时占住 c 的位置（写明正在算），字母和版面都不跳
function homeWait() {
  const svg = svgEl("svg", { viewBox: "0 0 560 286", role: "img", "data-plate": "curves" }), t = svgEl("text", { x: 280, y: 143, "text-anchor": "middle" });
  t.textContent = homeT("正在校准三种控制图、算 ARL 曲线……", "Calibrating three charts and computing the ARL curves…"); svg.append(t); return svg;
}
function homePaint(box, charts, list, waiting) {
  const arl = HOME_PLATE.arl, slide = el("div", { class: "dslide" }), inp = el("input", { type: "range", min: 0, max: 3, step: 0.25, value: HOME_PLATE.delta, id: "homeDelta", "aria-label": "偏移量 δ" });
  const num = el("output", { for: "homeDelta" }), say = el("span", { "data-noi18n": "1" });
  slide.append(el("label", { for: "homeDelta" }, "偏移量 δ"), num, inp, say);
  const ser = arl ? arl.results.map(x => ({ name: chartName(x), pts: x.oc.map(o => [o.delta, o.arl, o.mcse]) })) : [];
  const draw = d => [ser.length ? Plates.curves(ser, { width: 560, height: 286, at: d >= 0.25 ? d : null, yTitle: homeT("平均多少点才报警（ARL₁，对数刻度）", "Average points to an alarm (ARL₁, log scale)") }) : null, Plates.shiftPlot(d, { width: 560, height: 286 })];
  const [c1, d0] = draw(HOME_PLATE.delta), c0 = c1 || (waiting ? homeWait() : null), figs = charts.map(c => c.fig);
  const fc = c0 ? homeOpenBtn(figure(homeT("偏移越小，哪种图发现得越快", "Which chart finds a small shift first"), c0), () => goPage("cmp")) : null, fd = figure(homeT("偏移后越过控制限的部分", "The part beyond the limits after a shift"), d0);
  if (fc) figs.push(fc); figs.push(fd);
  const L = i => String.fromCharCode(97 + i), nc = charts.length;
  const cap = [charts.map((c, i) => homeT(`${L(i)}，${c.cap}。`, `${L(i)}, ${c.cap}. `)).join("").trim(),   // 英文用半角标点（feat4 扫描）
    el("p", {}, homeT(`${fc ? `${L(nc)}，三种控制图先校准到同一个 ARL₀ = 370，再看均值偏移 δ 后平均多少点报警；每格 1000 次模拟，竖短线为 ±2 倍标准误。` : ""}${L(nc + (fc ? 1 : 0))}，单个观测的分布，灰为正常、黑为偏移后；浅蓝带为离中心 1–2σ、2–3σ，浅红为 ±3σ 控制限以外，朱红为越限的部分。拖动滑杆，两张图一起变。`,
      `${fc ? `${L(nc)}, three charts calibrated to the same ARL₀ = 370, then the average number of points to an alarm after a mean shift δ; 1000 runs each, bars ±2 standard errors. ` : ""}${L(nc + (fc ? 1 : 0))}, distribution of one observation: grey in control, black after the shift, red beyond the ±3σ limits. Drag the slider to move both.`))];
  const pl = Plates.plate(figs, cap); pl.insertBefore(slide, pl.querySelector(".figcap")); slide.classList.add("wide");
  const swap = (f, svg) => { const o = f && f.querySelector("svg[data-plate]"); if (o && svg) { o.replaceWith(svg); if (typeof rebind === "function") rebind(f, svg); } };
  const paint = (d, first) => { HOME_PLATE.delta = d; num.textContent = d.toFixed(2).replace(/0$/, "") + "σ"; const q = Plates.pOut(d);
    say.textContent = homeT(`3σ 单值图：每个点有 ${pct(q)} 的机会报警，平均 ${fmt(1 / q, 1)} 点报警一次`, `3σ individuals chart: ${pct(q)} chance of an alarm at each point, one alarm every ${fmt(1 / q, 1)} points on average`);
    if (!first) { const [c, e] = draw(d); swap(fc, c); swap(fd, e); } };
  inp.addEventListener("input", () => paint(+inp.value)); paint(HOME_PLATE.delta, true);
  document.querySelectorAll("#homeQuick button").forEach((b, i) => b.classList.toggle("primary", i === 1 && !list.length));
  $("homeTitle").textContent = nc ? homeT("这个项目现在的图", "The figures of this project") : homeT("从一列数据开始", "Start with one column of data");
  $("homeTitle").setAttribute("data-noi18n", "1");
  box.replaceChildren(pl);
}

// “最近”：最近打开过的页面（存在浏览器本地）
function renderRecent() {
  const box = $("homeRecent"); if (!box) return;
  box.innerHTML = "";
  const list = recentPages();
  if (!list.length) { box.append(el("p", { class: "small" }, "还没有打开过其他页面。从上面的模块或“从这里开始”挑一个吧。")); return; }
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

onDatasets(list => { const s = $("statDs"); if (s) s.textContent = list.length; const t = $("tab-home"); if (t && !t.classList.contains("hidden")) renderHomePlate(); });
fetch("/api/methods").then(r => r.json()).then(j => { const s = $("statCharts"); if (s) s.textContent = j.methods.length; renderHome(); }).catch(() => {});
renderHome();
renderHomeTop();
document.addEventListener("langchange", () => { renderHome(); renderHomeTop(); renderHomePlate(); });

// 页面打开时保持干净，不再自动跑示例；想看示例结果请用各页的“用示例试一下”按钮或右上角“帮助”里的新手引导（tour.js）
document.addEventListener("pageshown", (ev) => {
  if (ev.detail && ev.detail.name === "home") { renderRecent(); renderHomePlate(); }
});
