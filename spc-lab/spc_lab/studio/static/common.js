"use strict";
const $ = (id) => document.getElementById(id);
const COLORS = ["--c1","--c2","--c3","--c4","--c5","--c6","--c7","--c8"];
const color = (i) => getComputedStyle(document.documentElement).getPropertyValue(COLORS[i % COLORS.length]).trim();

function el(tag, attrs = {}, text) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  if (text !== undefined) e.textContent = text;
  return e;
}
const svgEl = (tag, attrs = {}) => { const e = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v); return e; };
async function post(url, body) {
  const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const j = await r.json().catch(() => ({ error: `服务器返回 ${r.status}` }));
  if (!r.ok) throw new Error(j.error || `服务器返回 ${r.status}`);
  if (typeof recordCall === "function") recordCall(url, body);
  if (typeof recordResult === "function") recordResult(url, j);
  return j;
}
function busy(btn, msgEl, text) { btn.disabled = true; msgEl.className = "msg"; msgEl.textContent = text; }
function fail(btn, msgEl, e) { btn.disabled = false; msgEl.className = "msg err"; msgEl.textContent = e.message; }

// ---------------------------------------------------------------- 画图
// 统一的论文风格：浅色网格、故障段浅橙底色、控制限红色虚线并标注数值、报警点红色实心点
function linePlot(series, { h, tau, height = 180, markers = [], color: col, zero = false, center } = {}) {
  const W = 760, H = height, L = 46, R = 46, T = 10, B = 24, n = series.length;
  const finite = series.filter(Number.isFinite);
  let lo = Math.min(...finite), hi = Math.max(...finite);
  if (h !== undefined) { hi = Math.max(hi, h * 1.08); lo = Math.min(lo, 0); }
  if (zero) { lo = Math.min(lo, 0); }
  if (hi === lo) { hi += 1; lo -= 1; }
  const pad = (hi - lo) * 0.05; hi += pad; lo -= (h !== undefined ? 0 : pad);
  const X = i => L + (W - L - R) * (n === 1 ? 0 : i / (n - 1)), Y = v => T + (H - T - B) * (1 - (v - lo) / (hi - lo));
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img" });
  svg.append(svgEl("rect", { x: L, y: T, width: W - L - R, height: H - T - B, fill: "#fff", stroke: "#dfe5e0" }));
  if (tau && tau <= n) {
    svg.append(svgEl("rect", { x: X(tau - 1), y: T, width: W - R - X(tau - 1), height: H - T - B, fill: "var(--orange)", "fill-opacity": 0.08 }));
    svg.append(svgEl("line", { x1: X(tau - 1), x2: X(tau - 1), y1: T, y2: H - B, stroke: "var(--orange)", "stroke-dasharray": "4 3" }));
    const t = svgEl("text", { x: X(tau - 1) + 4, y: T + 12, class: "lbl", fill: "var(--orange)" }); t.textContent = `τ=${tau}`; svg.append(t);
  }
  const ticks = 4;
  for (let k = 0; k <= ticks; k++) {
    const v = lo + (hi - lo) * k / ticks;
    svg.append(svgEl("line", { x1: L, x2: W - R, y1: Y(v), y2: Y(v), stroke: "#eef2ef", "stroke-width": 1 }));
    const t = svgEl("text", { x: L - 5, y: Y(v) + 4, "text-anchor": "end" }); t.textContent = Math.abs(hi - lo) < 0.1 ? v.toFixed(3) : v.toFixed(2); svg.append(t);
  }
  [1, Math.round(n / 4), Math.round(n / 2), Math.round(3 * n / 4), n].forEach(i => { if (i < 1) return;
    const t = svgEl("text", { x: X(i - 1), y: H - 7, "text-anchor": "middle" }); t.textContent = i; svg.append(t); });
  if (center !== undefined) {
    svg.append(svgEl("line", { x1: L, x2: W - R, y1: Y(center), y2: Y(center), stroke: "var(--green)", "stroke-width": 1 }));
    const t = svgEl("text", { x: W - R + 4, y: Y(center) + 4, class: "lbl", fill: "var(--green)" }); t.textContent = "CL"; svg.append(t);
  }
  if (h !== undefined) {
    svg.append(svgEl("line", { x1: L, x2: W - R, y1: Y(h), y2: Y(h), stroke: "var(--bad)", "stroke-dasharray": "6 3", "stroke-width": 1.2 }));
    const t = svgEl("text", { x: W - R + 4, y: Y(h) + 4, class: "lbl", fill: "var(--bad)" }); t.textContent = `h=${(+h).toFixed(2)}`; svg.append(t);
  }
  const d = series.map((v, i) => `${i ? "L" : "M"}${X(i).toFixed(1)},${Y(v).toFixed(1)}`).join("");
  svg.append(svgEl("path", { d, fill: "none", stroke: col, "stroke-width": 1.5, "stroke-linejoin": "round" }));
  markers.forEach(t => { if (t >= 1 && t <= n) svg.append(svgEl("circle", { cx: X(t - 1), cy: Y(series[t - 1]), r: 3, fill: "var(--bad)", stroke: "#fff", "stroke-width": 0.8 })); });
  return svg;
}

// ---------------------------------------------------------------- 通用小工具
const fmt = (v, d = 4) => (v === null || v === undefined || Number.isNaN(v)) ? "—"
  : (typeof v === "number" ? (Number.isInteger(v) ? String(v) : (Math.abs(v) >= 1e5 || (Math.abs(v) < 1e-3 && v !== 0) ? v.toExponential(3) : v.toFixed(d))) : String(v));
function table(headers, rows, opts = {}) {
  // headers: 文字数组；rows: 二维数组（元素可为文字、数字或 DOM 节点）
  const t = el("table"), hr = el("tr");
  headers.forEach((h, i) => hr.append(el("th", { class: i < (opts.left ?? 1) ? "left" : "" }, h)));
  t.append(hr);
  rows.forEach(r => {
    const tr = el("tr");
    r.forEach((v, i) => {
      const td = el("td", { class: i < (opts.left ?? 1) ? "left" : "" });
      if (v instanceof Node) td.append(v); else td.textContent = typeof v === "number" ? fmt(v, opts.digits ?? 4) : (v ?? "—");
      tr.append(td);
    });
    t.append(tr);
  });
  return t;
}
async function getJSON(url) {
  const r = await fetch(url);
  const j = await r.json().catch(() => ({ error: `服务器返回 ${r.status}` }));
  if (!r.ok) throw new Error(j.error || `服务器返回 ${r.status}`);
  return j;
}

// ---------------------------------------------------------------- 数据集（各页共用）
let DATASETS = [];
const datasetListeners = [];
function onDatasets(fn) { datasetListeners.push(fn); }
function setDatasets(list) { DATASETS = list; datasetListeners.forEach(fn => { try { fn(list); } catch (e) { console.error(e); } }); }
async function refreshDatasets() { setDatasets((await getJSON("/api/data/list")).datasets); }
// 把一个下拉框做成数据集选择器；数据集列表变化时自动更新
function datasetSelect(sel, onPick) {
  sel.dataset.ds = "1";   // 保存项目时据此把数据集编号换成新编号
  const fill = (list) => {
    const keep = sel.value; sel.innerHTML = "";
    if (!list.length) sel.append(el("option", { value: "" }, "（还没有数据集：先到“数据”页导入或生成）"));
    list.forEach(d => sel.append(el("option", { value: d.id }, `${d.name}（${d.rows} 行）`)));
    if (list.some(d => d.id === keep)) sel.value = keep;
    if (onPick) onPick(DATASETS.find(d => d.id === sel.value));
  };
  sel.addEventListener("change", () => onPick && onPick(DATASETS.find(d => d.id === sel.value)));
  onDatasets(fill); fill(DATASETS);
}
// 列选择器：kind="number" 只列数值列
function columnSelect(sel, ds, { kind = "number", allowNone = false, noneText = "（不用）", multiple = false } = {}) {
  const keep = multiple ? [...sel.selectedOptions].map(o => o.value) : [sel.value];
  sel.innerHTML = "";
  if (allowNone) sel.append(el("option", { value: "" }, noneText));
  if (!ds) return;
  (kind === "number" ? ds.numeric : ds.columns).forEach(c => sel.append(el("option", { value: c }, c)));
  [...sel.options].forEach(o => { if (keep.includes(o.value)) o.selected = true; });
}

// ---------------------------------------------------------------- 图标（统一的线性 SVG 图标，24×24 画布，描边用 currentColor）
// 页面里写 <span class="ico" data-icon="名字"></span>，fillIcons() 会填上图标；JS 里用 icon("名字") 拿到一个元素。
const ICONS = {
  home: '<path d="M3 11l9-7 9 7"/><path d="M5 10v10h14V10"/><path d="M10 20v-6h4v6"/>',
  table: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 9h18M3 14h18M9 4v16"/>',
  causal: '<circle cx="5" cy="6" r="2.2"/><circle cx="5" cy="18" r="2.2"/><circle cx="19" cy="12" r="2.2"/><path d="M7.1 6.9l9.8 4.2M7.1 17.1l9.8-4.2"/><path d="M14.6 9.3l2.3 1.8-2.6 1"/>',
  sigma: '<path d="M18 5H6l6 7-6 7h12"/>',
  chart: '<path d="M3 4v16h18"/><path d="M6 8h14" stroke-dasharray="2 2.2"/><path d="M6 16h14" stroke-dasharray="2 2.2"/><path d="M6 13l3-2 3 2 3-4 3 2"/>',
  target: '<circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="4"/><circle cx="12" cy="12" r="0.8"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3"/>',
  wave: '<path d="M2 12c2.5-6 5-6 7.5 0s5 6 7.5 0 3.5-4.5 5-3"/>',
  curve: '<path d="M3 4v16h18"/><path d="M6 6c2 9 5 12 14 12"/><circle cx="9" cy="13.2" r="1"/><circle cx="14" cy="16.6" r="1"/>',
  compare: '<path d="M4 20V9M10 20V4M16 20v-8M22 20H2"/><path d="M13 7h6m0 0l-2-2m2 2l-2 2"/>',
  bars: '<path d="M3 20h18"/><rect x="5" y="11" width="3" height="9" rx="0.5"/><rect x="10.5" y="6" width="3" height="14" rx="0.5"/><rect x="16" y="14" width="3" height="6" rx="0.5"/>',
  layers: '<path d="M12 3l9 5-9 5-9-5 9-5z"/><path d="M3 13l9 5 9-5"/>',
  bell: '<path d="M6 16V11a6 6 0 0112 0v5l2 2H4l2-2z"/><path d="M10 20.5a2 2 0 004 0"/>',
  trend: '<path d="M3 17l6-6 4 4 8-8"/><path d="M15 7h6v6"/>',
  file: '<path d="M6 3h8l5 5v13H6z"/><path d="M14 3v5h5M9 13h7M9 17h7"/>',
  diagram: '<rect x="3" y="3" width="7" height="5" rx="1"/><rect x="14" y="16" width="7" height="5" rx="1"/><path d="M6.5 8v5.5h11V16"/><circle cx="17.5" cy="5.5" r="2.5"/>',
  play: '<circle cx="12" cy="12" r="9"/><path d="M10 8.5v7l6-3.5z"/>',
  sparkle: '<path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z"/><path d="M19 15.5l.8 2 2 .8-2 .8-.8 2-.8-2-2-.8 2-.8z"/>',
  notebook: '<path d="M5 3h12a2 2 0 012 2v16H7a2 2 0 01-2-2z"/><path d="M5 19a2 2 0 012-2h12M9 7h6M9 11h4"/>',
  help: '<circle cx="12" cy="12" r="9"/><path d="M9.5 9.5a2.5 2.5 0 114 2c-1 .7-1.5 1.2-1.5 2.5"/><circle cx="12" cy="17" r="0.6"/>',
  tools: '<path d="M14.5 6.5a4 4 0 00-5.3 5.3L3.5 17.5l3 3 5.7-5.7a4 4 0 005.3-5.3l-2.5 2.5-2.3-.7-.7-2.3z"/>',
  chevron: '<path d="M6 9l6 6 6-6"/>',
  compass: '<circle cx="12" cy="12" r="9"/><path d="M15.5 8.5l-2 5-5 2 2-5z"/>',
  close: '<path d="M6 6l12 12M18 6L6 18"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  arrow: '<path d="M5 12h14M13 6l6 6-6 6"/>',
  flag: '<path d="M5 21V4M5 4h11l-2 4 2 4H5"/>',
  route: '<circle cx="6" cy="18" r="2.5"/><circle cx="18" cy="6" r="2.5"/><path d="M8.5 18H15a3 3 0 000-6H9a3 3 0 010-6h6.5"/>',
  code: '<path d="M8 7l-5 5 5 5M16 7l5 5-5 5M13.5 4l-3 16"/>',
  database: '<ellipse cx="12" cy="5.5" rx="7.5" ry="2.5"/><path d="M4.5 5.5v13c0 1.4 3.4 2.5 7.5 2.5s7.5-1.1 7.5-2.5v-13M4.5 12c0 1.4 3.4 2.5 7.5 2.5s7.5-1.1 7.5-2.5"/>',
  dice: '<rect x="3.5" y="3.5" width="17" height="17" rx="3"/><circle cx="8.5" cy="8.5" r="1"/><circle cx="15.5" cy="15.5" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="15.5" cy="8.5" r="1"/><circle cx="8.5" cy="15.5" r="1"/>',
  search: '<circle cx="11" cy="11" r="6.5"/><path d="M16 16l5 5"/>',
  paper: '<path d="M6 3h9l4 4v14H6z"/><path d="M15 3v4h4"/><path d="M9 11h7M9 14h7M9 17h4"/>',
  user: '<circle cx="12" cy="8" r="3.6"/><path d="M4.5 20c1.2-4 4-5.6 7.5-5.6s6.3 1.6 7.5 5.6"/>',
  repro: '<path d="M4 12a8 8 0 0113.7-5.6L20 9"/><path d="M20 4v5h-5"/><path d="M20 12a8 8 0 01-13.7 5.6L4 15"/><path d="M4 20v-5h5"/>',
  books: '<path d="M4 4h4v16H4zM10 4h4v16h-4z"/><path d="M16.5 4.6l3.8 1-3.9 14.8-3.8-1"/>',
  export: '<path d="M12 15V3M7 8l5-5 5 5"/><path d="M5 13v7h14v-7"/>',
};
function icon(name, cls = "ico") {
  const s = el("span", { class: cls, "data-icon": name });
  s.innerHTML = iconSvg(name);
  return s;
}
function iconSvg(name) {
  const body = ICONS[name] || ICONS.compass;
  return `<svg class="icon" viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">${body}</svg>`;
}
// 给 root 里所有带 data-icon 且还没画过的元素填上图标（ICONS 里都是固定写好的字符串）
function fillIcons(root = document) {
  if (!root || !root.querySelectorAll) return;
  const list = [...root.querySelectorAll("[data-icon]")];
  if (root.matches && root.matches("[data-icon]")) list.push(root);
  list.forEach(n => { if (!n.querySelector("svg")) n.innerHTML = iconSvg(n.dataset.icon); });
}

// ---------------------------------------------------------------- 五个研究模块（侧栏、首页、推荐下一步共用）
const MODULES = [
  { id: "data", num: 1, name: "数据", icon: "database", pages: ["data", "causal"] },
  { id: "method", num: 2, name: "方法论", icon: "sigma", pages: ["method", "repro", "knowledge", "cc", "opt"] },
  { id: "sim", num: 3, name: "数值模拟", icon: "dice", pages: ["sim", "sweep", "cmp"] },
  { id: "empirical", num: 4, name: "实证分析", icon: "search", pages: ["analysis", "msa", "alarm", "forecast"] },
  { id: "export", num: 5, name: "论文导出", icon: "export", pages: ["paper", "report", "diagram"] },
  { id: "tools", num: 0, name: "工具箱", icon: "tools", pages: ["flow", "ai", "notebook", "profile", "help"] },
];
const PAGE_ICONS = { home: "home", data: "table", causal: "causal", method: "sigma", cc: "chart", opt: "target", sim: "wave", sweep: "curve",
  cmp: "compare", analysis: "bars", msa: "layers", alarm: "bell", forecast: "trend", report: "file", diagram: "diagram", flow: "play",
  ai: "sparkle", notebook: "notebook", help: "help", paper: "paper", profile: "user", repro: "repro", knowledge: "books" };
const moduleOf = (page) => MODULES.find(m => m.pages.includes(page));

// ---------------------------------------------------------------- 页面切换（左侧导航）
const PAGE_TITLES = { home: "首页", sim: "模拟与 ARL", sweep: "ARL₀ 校准与偏移扫描", causal: "因果数据集", data: "数据", cc: "质量控制图", analysis: "统计分析", cmp: "多图对比与故障定位", ai: "AI 助手", report: "报告与项目", diagram: "流程图与技术路线图", forecast: "预测模型", opt: "控制图优化设计", msa: "多元与测量系统", alarm: "可解释报警", flow: "一键流程", help: "教程", notebook: "研究笔记本", method: "方法论（定义新统计量）", paper: "论文初稿导出", profile: "研究档案", repro: "论文复现", knowledge: "文献知识库" };
const pageShownOnce = {};
const NAV_BUTTONS = ".sidebar button[data-tab]";
function showTab(name) {
  document.querySelectorAll(NAV_BUTTONS).forEach(b => b.classList.toggle("on", b.dataset.tab === name));
  document.querySelectorAll("section.tab").forEach(s => s.classList.toggle("hidden", s.id !== "tab-" + name));
  const c = $("crumb"); if (c) c.textContent = PAGE_TITLES[name] || name;
  navMark(name);
  rememberPage(name);
  const first = !pageShownOnce[name]; pageShownOnce[name] = true;
  document.dispatchEvent(new CustomEvent("pageshown", { detail: { name, first } }));
  window.scrollTo(0, 0);
}
function goPage(name) { showTab(name); history.replaceState(null, "", "#" + name); }
function initTabs() {
  fillIcons();
  navInit();
  nextInit();
  document.querySelectorAll(NAV_BUTTONS).forEach(b => b.onclick = () => goPage(b.dataset.tab));
  document.querySelectorAll("[data-goto]").forEach(b => b.addEventListener("click", () => goPage(b.dataset.goto)));
  const want = (location.hash || "").slice(1);
  showTab(document.getElementById("tab-" + want) ? want : "home");
}

// 小工具：读写浏览器本地存储（不允许存储时静默失败）
function lsGet(key, dflt) { try { const v = JSON.parse(localStorage.getItem(key)); return v === null || v === undefined ? dflt : v; } catch (e) { return dflt; } }
function lsSet(key, v) { try { localStorage.setItem(key, JSON.stringify(v)); } catch (e) { /* 存不下就算了 */ } }

// 侧栏模块可以折叠；折叠状态记在本地。当前页所在的模块总是展开，并高亮模块标题。
const NAV_KEY = "spc-nav-collapsed";
function navSetOpen(mod, open) {
  mod.classList.toggle("collapsed", !open);
  const h = mod.querySelector(".modhead"); if (h) h.setAttribute("aria-expanded", open ? "true" : "false");
}
function navInit() {
  const closed = lsGet(NAV_KEY, {});
  document.querySelectorAll(".navmod").forEach(mod => {
    navSetOpen(mod, !closed[mod.dataset.mod]);
    const h = mod.querySelector(".modhead");
    if (h) h.onclick = () => {
      const open = mod.classList.contains("collapsed");
      navSetOpen(mod, open);
      const st = lsGet(NAV_KEY, {}); st[mod.dataset.mod] = !open; lsSet(NAV_KEY, st);
    };
  });
}
function navMark(name) {
  const m = moduleOf(name);
  document.querySelectorAll(".navmod").forEach(mod => {
    const cur = !!m && mod.dataset.mod === m.id;
    mod.classList.toggle("cur", cur);
    if (cur) navSetOpen(mod, true);
  });
}

// 最近访问的页面（首页“最近”一栏用），最多记 6 个，不记首页
const RECENT_KEY = "spc-recent-pages";
function rememberPage(name) {
  if (name === "home" || !PAGE_TITLES[name]) return;
  const list = recentPages().filter(p => p !== name);
  list.unshift(name);
  lsSet(RECENT_KEY, list.slice(0, 6));
}
function recentPages() {
  const v = lsGet(RECENT_KEY, []);
  return Array.isArray(v) ? v.filter(p => typeof p === "string" && PAGE_TITLES[p]) : [];
}

// ---------------------------------------------------------------- 右侧“推荐下一步”
// 固定规则：每页 2–4 条建议。go = 跳到哪一页；focus = 跳过去后滚到哪个元素；kind = 统计分析页选哪种分析；
// act = 特殊动作（samples：先放入示例数据）。
const NEXT_STEPS = {
  home: [
    { t: "载入示例数据", why: "自带 NIST 公开数据和几份模拟数据，各页功能马上能试。", go: "data", act: "samples" },
    { t: "一键 ARL 对比", why: "把几张控制图校准到同一 ARL₀，再在一串偏移上比较 ARL₁。", go: "sweep", focus: "swRun" },
    { t: "看“界面怎么用”教程", why: "两分钟了解五个模块和右边这一栏怎么用。", go: "help" },
  ],
  data: [
    { t: "画控制图", why: "选刚导入的数据集，先看过程是否稳定。", go: "cc" },
    { t: "做数据体检", why: "先做正态性检验，看分布形状和异常点，再决定控制限和能力分析的算法。", go: "analysis", kind: "normality" },
    { t: "多个变量时用多元控制图", why: "变量之间相关时用 T² 或 PCA 图，并看各变量的贡献。", go: "msa" },
  ],
  causal: [
    { t: "把生成的数据集拿去做多图对比 / 故障定位", why: "数据带故障和根因标签，可以直接算检出率、延迟和定位准确率。", go: "cmp" },
    { t: "检验可解释报警能否找回根因", why: "看报警解释找出的变量和你设的根因是否一致。", go: "alarm" },
    { t: "在“数据”页查看或导出数据集", why: "生成的数据已经存进数据列表，可以导出 CSV 留档。", go: "data" },
  ],
  method: [
    { t: "先给基准图做好 ARL 曲线", why: "新统计量上线后，直接和同一 ARL₀ 下的基准图比较。", go: "sweep" },
    { t: "在研究笔记本里写下统计量的定义", why: "公式、假设和参数先记下来，规格冻结后再做模拟。", go: "notebook" },
    { t: "查看现有的质量控制图", why: "看清楚经典图的控制限怎么算，作为新方法的对照。", go: "cc" },
  ],
  cc: [
    { t: "做过程能力分析", why: "过程稳定之后再算 Cp、Cpk 才有意义。", go: "analysis", kind: "capability" },
    { t: "解释超限点", why: "找出变化从哪一行开始、是阶跃还是漂移、哪个变量出问题。", go: "alarm" },
    { t: "整理进报告", why: "点结果上方的“＋ 加入报告”后，到报告页统一编号、导出。", go: "report" },
  ],
  opt: [
    { t: "用优化后的参数做偏移扫描", why: "把得到的参数填回控制图，在整串偏移上验证 ARL。", go: "sweep" },
    { t: "和默认参数的图并排比较", why: "多图对比能看出优化到底带来多少提升。", go: "cmp" },
  ],
  sim: [
    { t: "校准到同一 ARL₀ 并做偏移扫描", why: "公平比较的前提是各图受控 ARL₀ 相同，再看整条 ARL 曲线。", go: "sweep", focus: "swRun" },
    { t: "多图对比与故障定位", why: "一张表看 ARL₀、ARL₁、检出率、延迟和定位准确率。", go: "cmp" },
    { t: "把这条模拟序列存为数据集", why: "存下来以后，可以在分析页做能力分析和检验。", go: "sim", focus: "saveDs" },
  ],
  sweep: [
    { t: "加入报告", why: "ARL 表和曲线是论文数值模拟一节的核心，收进报告统一编号导出。", go: "report" },
    { t: "再做多图对比与故障定位", why: "除了 ARL，再比较检出率、延迟和故障定位。", go: "cmp" },
    { t: "换一种故障再扫一遍", why: "在模拟页改故障类型（方差放大、漂移等），检验结论是否稳健。", go: "sim", focus: "ftype" },
  ],
  cmp: [
    { t: "解释报警，找出根因变量", why: "对比找到差异后，用可解释报警看每次报警的原因。", go: "alarm" },
    { t: "加入报告", why: "对比表可以直接作为论文里的结果表。", go: "report" },
    { t: "换成带标签的真实数据再比一次", why: "模拟结论在真实数据上成立，论文才更有说服力。", go: "data" },
  ],
  analysis: [
    { t: "画控制图", why: "检验和能力分析之外，用控制图看过程随时间的变化。", go: "cc" },
    { t: "用一键流程一次跑完", why: "正态性、控制图、过程能力几步一起做，还能换数据重放。", go: "flow" },
    { t: "加入报告", why: "结果和解读收进报告，一键导出 Word / PDF。", go: "report" },
  ],
  msa: [
    { t: "解释多元报警", why: "T² 超限之后，进一步看变化从哪行开始、哪个变量出问题。", go: "alarm" },
    { t: "加入报告", why: "多元图和量具 R&R 的结果收进报告统一导出。", go: "report" },
  ],
  alarm: [
    { t: "加入报告", why: "报警解释可以写进论文的实证分析一节。", go: "report" },
    { t: "在模拟数据上检验定位准确率", why: "用带根因标签的模拟数据，量化解释方法找对变量的比例。", go: "cmp" },
    { t: "设计一个因果数据集", why: "按因果结构注入故障，造出知道答案的测试数据。", go: "causal" },
  ],
  forecast: [
    { t: "解释残差超限的时段", why: "找出变化点和变化类型。", go: "alarm" },
    { t: "加入报告", why: "预测区间和残差控制图收进报告。", go: "report" },
  ],
  repro: [
    { t: "把复现结果写成知识卡片", why: "卡片进入文献知识库，以后给建议时会引用。", go: "knowledge" },
    { t: "用论文的设定做自己的 ARL 扫描", why: "在复现的基础上加入你的新方法一起比较。", go: "sweep" },
  ],
  knowledge: [
    { t: "复现其中一篇论文", why: "上传 PDF，读出统计量和模拟设定后重跑，对照论文里的 ARL 表。", go: "repro" },
    { t: "给我的数据做体检", why: "体检建议会引用知识库提炼出的规则。", go: "data" },
  ],
  paper: [
    { t: "把图表加入报告再导出 Word", why: "论文之外还要一份结果汇总时用“报告与项目”。", go: "report" },
    { t: "画技术路线图", why: "方法一节常配一张技术路线图，画好后可放进论文。", go: "diagram" },
    { t: "在研究笔记本里记下文献", why: "引言只引用笔记本里的文献卡片，先把要引的文献放进去。", go: "notebook" },
  ],
  profile: [
    { t: "按习惯参数做一次 ARL 扫描", why: "扫描页会自动填入档案里保存的目标 ARL₀ 和偏移网格。", go: "sweep" },
    { t: "回到首页", why: "从五个模块里选下一步。", go: "home" },
  ],
  report: [
    { t: "写论文初稿", why: "按摘要、引言、方法、模拟、实证、结论分章，图表自动编号，导出 LaTeX 或 Word。", go: "paper" },
    { t: "画一张技术路线图", why: "论文方法一节常需要技术路线图或监控流程图。", go: "diagram" },
    { t: "在研究笔记本里记下实验", why: "参数、随机种子和结论记进实验记录，方便以后复现。", go: "notebook" },
    { t: "回到首页看还缺哪个模块", why: "按数据、方法论、模拟、实证、导出的顺序检查一遍。", go: "home" },
  ],
  diagram: [
    { t: "加入报告", why: "画好的图和其他结果一起编号导出。", go: "report" },
    { t: "在研究笔记本里写研究方案", why: "路线图的每一步对应方案里的一个任务。", go: "notebook" },
  ],
  flow: [
    { t: "加入报告", why: "流程各步的结果可以一起收进报告。", go: "report" },
    { t: "问 AI 这些结论合起来说明什么", why: "AI 助手会核对数字并给出综合解读（需要你自己的密钥）。", go: "ai" },
  ],
  ai: [
    { t: "回到首页继续研究", why: "AI 给出建议后，到对应模块里动手做。", go: "home" },
    { t: "整理报告", why: "AI 润色过的文字和结果一起导出。", go: "report" },
  ],
  notebook: [
    { t: "一键 ARL 对比", why: "方案写好后，先把基准图的 ARL 曲线做出来。", go: "sweep" },
    { t: "设计因果数据集", why: "按方案里的故障场景生成带标签的数据。", go: "causal" },
    { t: "整理报告", why: "实验做完后把结果收进报告。", go: "report" },
  ],
  help: [
    { t: "载入示例数据", why: "教程都用自带的示例数据，先放进来。", go: "data", act: "samples" },
    { t: "回到首页", why: "从五个研究模块里挑一个开始。", go: "home" },
  ],
};
const NEXT_KEY = "spc-next-open";
let NEXT_PAGE = "home";
const nextNarrow = () => typeof window !== "undefined" && window.matchMedia && window.matchMedia("(max-width: 1099px)").matches;

// 放入自带的示例数据（服务器启动时已放过；删掉之后可以再放一次）
async function loadSampleData() {
  const r = await post("/api/data/samples", {});
  if (r && r.datasets) setDatasets(r.datasets);
  return r;
}
// 执行一条建议：跳页、选分析种类、滚动到按钮并闪一下
async function doStep(step) {
  if (!step) return;
  if (step.act === "samples") { try { await loadSampleData(); } catch (e) { console.warn(e); } }
  goPage(step.go);
  if (step.kind && $("anKind")) { $("anKind").value = step.kind; $("anKind").dispatchEvent(new Event("change")); }
  if (step.focus) {
    let tries = 0;
    const go = () => {
      const t = $(step.focus);
      if (!t) { if (tries++ < 20) setTimeout(go, 150); return; }
      t.scrollIntoView({ behavior: "smooth", block: "center" });
      t.classList.remove("pulse"); void t.offsetWidth; t.classList.add("pulse");
      setTimeout(() => t.classList.remove("pulse"), 2200);
    };
    setTimeout(go, 60);
  }
}
function nextSetOpen(open, save = true) {
  const p = $("nextPanel"), b = $("nextBtn"); if (!p) return;
  p.classList.toggle("hidden", !open);
  document.body.classList.toggle("nextopen", open);
  if (b) { b.classList.toggle("on", open); b.setAttribute("aria-expanded", open ? "true" : "false"); }
  if (save) lsSet(NEXT_KEY, open);
}
function nextRender() {
  const list = $("nextList"); if (!list) return;
  const page = NEXT_PAGE, m = moduleOf(page);
  const ctx = $("nextCtx");
  if (ctx) {
    ctx.innerHTML = "";
    if (m && m.num) ctx.append(el("span", { class: "modnum mod-" + m.id }, String(m.num)), el("span", {}, m.name), el("span", { class: "sep" }, "·"));
    ctx.append(el("span", {}, PAGE_TITLES[page] || page));
  }
  list.innerHTML = "";
  (NEXT_STEPS[page] || NEXT_STEPS.home).forEach(step => {
    const b = el("button", { class: "nextitem", type: "button" });
    const tm = moduleOf(step.go);
    const ic = icon(PAGE_ICONS[step.go] || "arrow", "ico" + (tm ? " mod-" + tm.id : ""));
    const txt = el("span", { class: "nexttext" });
    txt.append(el("b", {}, step.t), el("span", { class: "why" }, step.why));
    b.append(ic, txt, icon("arrow", "ico go"));
    b.onclick = () => { if (nextNarrow()) nextSetOpen(false, false); doStep(step); };
    list.append(b);
  });
}
function nextInit() {
  const p = $("nextPanel"); if (!p || p.dataset.ready) return;
  p.dataset.ready = "1";
  const saved = lsGet(NEXT_KEY, null);
  nextSetOpen(saved === null ? !nextNarrow() : (!!saved && !nextNarrow()), false);
  const b = $("nextBtn"); if (b) b.onclick = () => nextSetOpen(p.classList.contains("hidden"), !nextNarrow());
  const c = $("nextClose"); if (c) c.onclick = () => nextSetOpen(false, !nextNarrow());
  document.addEventListener("pageshown", ev => { NEXT_PAGE = ev.detail.name; nextRender(); });
  document.addEventListener("keydown", ev => { if (ev.key === "Escape" && nextNarrow() && !p.classList.contains("hidden")) nextSetOpen(false, false); });
  // 窗口从宽变窄时先收起（免得盖住内容），变宽时恢复记住的状态
  const mq = window.matchMedia && window.matchMedia("(max-width: 1099px)");
  const onMq = () => nextSetOpen(mq.matches ? false : lsGet(NEXT_KEY, true) !== false, false);
  if (mq && mq.addEventListener) mq.addEventListener("change", onMq);
  else if (mq && mq.addListener) mq.addListener(onMq);
}

// ---------------------------------------------------------------- 智能解读
// interp = {level, zh:{headline, findings, checks, cautions, next}, en:{...}}；kind 与 result 用于“AI 增强解读”
// 发给 AI 之前先把长数组换成说明（服务器同样会省略），免得请求体超过 64 KB 的上限
function slimForAi(v) {
  if (Array.isArray(v)) return v.length > 60 ? `（${v.length} 项，已省略）` : v.map(slimForAi);
  if (v && typeof v === "object") {
    const o = {};
    Object.entries(v).forEach(([k, x]) => { if (k !== "interpretation" || typeof x !== "object") o[k] = slimForAi(x); });
    o.interpretation = v.interpretation;
    return o;
  }
  return v;
}
const LEVEL_TEXT = { good: ["达标", ""], warn: ["需注意", "amber"], bad: ["不达标", "amber"], info: ["说明", "blue"] };
function insightBlock(interp, kind, result) {
  const box = el("div", { class: "insight " + (interp && interp.level || "info") });
  const draw = () => {
    box.innerHTML = "";
    if (!interp) return;
    const d = interp[(typeof LANG !== "undefined" && LANG === "en") ? "en" : "zh"] || interp.zh;
    const [lt, lc] = LEVEL_TEXT[interp.level] || LEVEL_TEXT.info;
    const head = el("div", { class: "ihead" });
    head.append(el("span", { class: "ititle" }, "智能解读"), el("span", { class: "tag " + lc }, lt),
                el("span", { class: "small" }, "按计算结果套用固定规则生成，不联网"));
    box.append(head, el("div", { class: "ihl" }, d.headline));
    const sec = (title, items, cls) => {
      if (!items || !items.length) return;
      box.append(el("h4", {}, title));
      const ul = el("ul", cls ? { class: cls } : {});
      items.forEach(it => {
        if (Array.isArray(it)) ul.append(el("li", { class: it[0] === true ? "y" : it[0] === false ? "n" : "" }, it[1]));
        else ul.append(el("li", {}, it));
      });
      box.append(ul);
    };
    sec("判断依据", d.checks, "checks");
    sec("主要发现", d.findings);
    sec("注意事项", d.cautions);
    sec("下一步建议", d.next);
    const foot = el("div", { class: "ifoot" });
    const btn = el("button", { class: "btn-small" }, "AI 增强解读");
    const note = el("span", { class: "small" }, "需要先在“AI 助手”页填好密钥；只用上面的数字，不另外计算。");
    foot.append(btn, note); box.append(foot);
    const aiBox = el("div", { class: "aitext hidden" }); box.append(aiBox);
    btn.onclick = async () => {
      btn.disabled = true; note.textContent = "正在请 AI 写解读……";
      try {
        const r = await post("/api/ai/explain", { kind, lang: (typeof LANG !== "undefined" ? LANG : "zh"), result: slimForAi(result) });
        aiBox.textContent = r.text || "（AI 没有给出文字）"; aiBox.classList.remove("hidden");
        note.textContent = r.note || "以下由 AI 根据上面的结果写成，请核对数字。";
      } catch (e) { note.textContent = e.message; }
      btn.disabled = false;
    };
  };
  draw();
  document.addEventListener("langchange", () => { if (box.isConnected) draw(); });
  return box;
}

// ---------------------------------------------------------------- 图框：标题 + 下载 SVG
function figure(title, svg) {
  const f = el("div", { class: "figure" }), head = el("div", { class: "ftitle" });
  const name = (title || "figure").replace(/[\\/:*?"<>|\s]+/g, "_");
  const btns = el("span", { class: "fbtns" });
  const mk = (label, tip, fmtName) => {
    const b = el("button", { class: "btn-small", title: tip }, label);
    b.onclick = () => (fmtName === "svg" ? downloadSVG(svg, name) : exportFigure(svg, name, fmtName, b));
    return b;
  };
  btns.append(mk("SVG", "下载为 SVG 矢量图（可放进论文或用 Illustrator、Inkscape 编辑）", "svg"),
              mk("PNG", "下载为高分辨率 PNG（分辨率和宽度在“报告与项目”页设置，默认 300 dpi、16 厘米宽）", "png"),
              mk("PDF", "下载为单页 PDF（按所选分辨率）", "pdf"));
  head.append(el("span", {}, title || ""), btns);
  f.append(head, svg);
  return f;
}
// 把网页里的 SVG 整理成可以单独保存的文件内容（CSS 变量换成实际颜色，补上字体样式）
function svgString(svg) {
  const clone = svg.cloneNode(true);
  clone.setAttribute("xmlns", "http://www.w3.org/2000/svg");
  const css = getComputedStyle(document.documentElement);
  const fix = (v) => v && v.replace(/var\((--[\w-]+)\)/g, (_, k) => css.getPropertyValue(k).trim() || "#000");
  clone.querySelectorAll("*").forEach(n => ["stroke", "fill"].forEach(a => { if (n.getAttribute(a)) n.setAttribute(a, fix(n.getAttribute(a))); }));
  const style = document.createElementNS("http://www.w3.org/2000/svg", "style");
  style.textContent = "text{font-family:Helvetica,Arial,'PingFang SC','Microsoft YaHei',sans-serif;font-size:11px;fill:#4a564f}text.lbl{font-weight:600;font-size:10.5px}";
  clone.prepend(style);
  return new XMLSerializer().serializeToString(clone);
}
function downloadSVG(svg, name) {
  const blob = new Blob([svgString(svg)], { type: "image/svg+xml" });
  const a = el("a", { href: URL.createObjectURL(blob), download: name + ".svg" }); a.click();
}

// 左上角标题与面包屑：点一下回到首页
document.addEventListener("DOMContentLoaded", () => {
  fillIcons();
  const home = e => { if (e) e.preventDefault(); goPage("home"); };
  const b = document.getElementById("brandHome");
  if (b) { b.addEventListener("click", home); b.addEventListener("keydown", e => { if (e.key === "Enter" || e.key === " ") home(e); }); }
  const c = document.getElementById("crumbHome");
  if (c) c.addEventListener("click", home);
});

if (typeof module !== "undefined") module.exports = { ICONS, MODULES, PAGE_ICONS, PAGE_TITLES, NEXT_STEPS, iconSvg, moduleOf };
