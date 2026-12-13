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
  return j;
}
function busy(btn, msgEl, text) { btn.disabled = true; msgEl.className = "msg"; msgEl.textContent = text; }
function fail(btn, msgEl, e) { btn.disabled = false; msgEl.className = "msg err"; msgEl.textContent = e.message; }

// ---------------------------------------------------------------- 画图
function linePlot(series, { h, tau, height = 180, markers = [], color: col, zero = false } = {}) {
  const W = 760, H = height, L = 44, R = 10, T = 10, B = 22, n = series.length;
  let lo = Math.min(...series), hi = Math.max(...series);
  if (h !== undefined) { hi = Math.max(hi, h * 1.05); lo = Math.min(lo, 0); }
  if (zero) { lo = Math.min(lo, 0); }
  if (hi === lo) { hi += 1; lo -= 1; }
  const pad = (hi - lo) * 0.05; hi += pad; lo -= (h !== undefined ? 0 : pad);
  const X = i => L + (W - L - R) * (n === 1 ? 0 : i / (n - 1)), Y = v => T + (H - T - B) * (1 - (v - lo) / (hi - lo));
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img" });
  const axis = getComputedStyle(document.documentElement).getPropertyValue("--line").trim();
  [lo, (lo + hi) / 2, hi].forEach(v => {
    svg.append(svgEl("line", { x1: L, x2: W - R, y1: Y(v), y2: Y(v), stroke: axis, "stroke-width": 1 }));
    const t = svgEl("text", { x: L - 4, y: Y(v) + 4, "text-anchor": "end" }); t.textContent = v.toFixed(2); svg.append(t);
  });
  [1, Math.round(n / 2), n].forEach(i => { const t = svgEl("text", { x: X(i - 1), y: H - 6, "text-anchor": "middle" }); t.textContent = i; svg.append(t); });
  if (tau && tau <= n) svg.append(svgEl("line", { x1: X(tau - 1), x2: X(tau - 1), y1: T, y2: H - B, stroke: "var(--warn)", "stroke-dasharray": "4 3" }));
  if (h !== undefined) svg.append(svgEl("line", { x1: L, x2: W - R, y1: Y(h), y2: Y(h), stroke: "var(--bad)", "stroke-dasharray": "6 3" }));
  const d = series.map((v, i) => `${i ? "L" : "M"}${X(i).toFixed(1)},${Y(v).toFixed(1)}`).join("");
  svg.append(svgEl("path", { d, fill: "none", stroke: col, "stroke-width": 1.4 }));
  markers.forEach(t => svg.append(svgEl("circle", { cx: X(t - 1), cy: Y(series[t - 1]), r: 3, fill: "var(--bad)" })));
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

// ---------------------------------------------------------------- 页签
function showTab(name) {
  document.querySelectorAll("nav.tabs button").forEach(b => b.classList.toggle("on", b.dataset.tab === name));
  document.querySelectorAll("section.tab").forEach(s => s.classList.toggle("hidden", s.id !== "tab-" + name));
}
function initTabs() {
  document.querySelectorAll("nav.tabs button").forEach(b => b.onclick = () => { showTab(b.dataset.tab); history.replaceState(null, "", "#" + b.dataset.tab); });
  const want = (location.hash || "").slice(1);
  showTab(document.getElementById("tab-" + want) ? want : "sim");
}
