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

// ---------------------------------------------------------------- 页面切换（左侧导航）
const PAGE_TITLES = { home: "首页", sim: "模拟与 ARL", sweep: "ARL₀ 校准与偏移扫描", causal: "因果数据集", data: "数据", cc: "质量控制图", analysis: "统计分析", cmp: "多图对比与故障定位", ai: "AI 助手", report: "报告与项目", diagram: "流程图与技术路线图", forecast: "预测模型", opt: "控制图优化设计", msa: "多元与测量系统", alarm: "可解释报警", flow: "一键流程", help: "教程", notebook: "研究笔记本" };
const pageShownOnce = {};
function showTab(name) {
  document.querySelectorAll("#mainNav button[data-tab]").forEach(b => b.classList.toggle("on", b.dataset.tab === name));
  document.querySelectorAll("section.tab").forEach(s => s.classList.toggle("hidden", s.id !== "tab-" + name));
  const c = $("crumb"); if (c) c.textContent = PAGE_TITLES[name] || name;
  const first = !pageShownOnce[name]; pageShownOnce[name] = true;
  document.dispatchEvent(new CustomEvent("pageshown", { detail: { name, first } }));
  window.scrollTo(0, 0);
}
function goPage(name) { showTab(name); history.replaceState(null, "", "#" + name); }
function initTabs() {
  document.querySelectorAll("#mainNav button[data-tab]").forEach(b => b.onclick = () => goPage(b.dataset.tab));
  document.querySelectorAll("[data-goto]").forEach(b => b.addEventListener("click", () => goPage(b.dataset.goto)));
  const want = (location.hash || "").slice(1);
  showTab(document.getElementById("tab-" + want) ? want : "home");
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
  const home = e => { if (e) e.preventDefault(); goPage("home"); };
  const b = document.getElementById("brandHome");
  if (b) { b.addEventListener("click", home); b.addEventListener("keydown", e => { if (e.key === "Enter" || e.key === " ") home(e); }); }
  const c = document.getElementById("crumbHome");
  if (c) c.addEventListener("click", home);
});
