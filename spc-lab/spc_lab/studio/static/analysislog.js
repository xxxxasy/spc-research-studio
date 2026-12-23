"use strict";
// 分析记录（参考 JASP / jamovi 的结果文档）：在各分析页的结果上方点“＋ 加入分析记录”，把这次结果
// （图、表和智能解读的副本、页面名、时间、左侧表单的参数摘要）收成一张卡片；右侧抽屉“分析记录”按新到旧列出，
// 每张卡片可以收起、改名、写备注、删除、复制文字或图片，并“送进报告”（走 report.js 的 REPORT，与“＋ 加入报告”同一条路）。
// 记录存在浏览器本地（localStorage，有大小上限），保存项目时一起写进项目文件，打开项目时放回。
// 依赖 common.js（$、el、svgString）、report.js（repBar、snapshot、REP_TARGETS、lastCallFor、ANALYSIS_NAMES、REPORT、
// repSave、repRender、svgPng、downloadBlob、PROJECT_HOOKS），可选 projectx.js（PX_STORAGE_SKIP）。
// 对外：openAnalysisLog()、closeAnalysisLog()、addAnalysisLog(outId)、analysisLogCount()；数量变化时发出 document 事件 "alogchange"，
// 页面上有 id="alogBadge" 的元素时自动更新它的数字。

const ALOG_KEY = "spcAnalysisLog.v1";
const ALOG_MAX_BYTES = 2500000;      // localStorage 一般只有约 5 MB，和报告等共用
const ALOG_MAX_ITEMS = 80;
// 报告页之外，另外几个结果区（不在 REP_TARGETS 里）也放上“加入分析记录”
const ALOG_EXTRA_OUTS = { swOut: "ARL 扫描", sfOut: "仿真实验论文图", mlccOut: "机器学习监控", vsiOut: "变采样区间" };

const ALOG_S = {
  title: ["分析记录", "Analysis log"],
  add: ["＋ 加入分析记录", "+ Add to analysis log"],
  added: ["已记录 ✓", "Logged ✓"],
  open: ["打开", "Open"],
  empty: ["还没有记录。在各分析页的结果上方点“＋ 加入分析记录”，这次结果（图、表、智能解读和参数）就会收在这里，可以写备注、复制，或送进报告。",
          "Nothing logged yet. Click “+ Add to analysis log” above a result on any analysis page to keep its figures, tables, interpretation and settings here; you can add notes, copy them or send them to the report."],
  collapseAll: ["全部收起", "Collapse all"], expandAll: ["全部展开", "Expand all"],
  clear: ["清空", "Clear"], clearAsk: ["清空分析记录里的全部卡片？", "Delete every card in the analysis log?"],
  close: ["关闭", "Close"],
  rename: ["改名", "Rename"], copyText: ["复制文字", "Copy text"], toReport: ["送进报告", "Send to report"],
  del: ["删除", "Delete"], delAsk: ["删除这张记录？", "Delete this card?"],
  sent: ["已送进报告 ✓", "Sent to report ✓"],
  copied: ["已复制 ✓", "Copied ✓"],
  copyImg: ["复制图片", "Copy image"], png: ["PNG", "PNG"],
  notePh: ["备注（送进报告时一起带上）", "Note (goes with it to the report)"],
  params: ["参数", "Settings"],
  noParams: ["这一页左侧没有可记的参数。", "No settings found on this page."],
  tooBig: ["记录太大，超出了浏览器的存储空间：关闭网页后最早的几张可能丢失。请保存项目，或删掉不需要的记录。",
           "The log is larger than the browser's storage: the oldest cards may be lost when the page closes. Save the project or delete cards you don't need."],
  imgFallback: ["这个窗口不能直接复制图片，已改为下载 PNG。", "This window can't copy images, so the PNG was downloaded instead."],
  barHint: ["把这次结果连同参数收进分析记录，随时回看、写备注、送进报告", "Keep this result and its settings in the analysis log to review, annotate or send to the report"],
  figure: ["图", "Figure"], note: ["备注", "Note"], page: ["页面", "Page"], time: ["时间", "Time"],
  yes: ["是", "yes"], no: ["否", "no"],
};
// 只补词典里还没有的词条，不改别处已有的译法
if (typeof I18N_DICT !== "undefined")
  [...Object.values(ALOG_S), ["ARL 扫描", "ARL sweep"], ["仿真实验论文图", "Simulation paper figures"], ["机器学习监控", "Machine-learning monitoring"],
   ["变采样区间", "Variable sampling interval"], ["展开或收起", "Expand or collapse"], ["参数", "Parameter"], ["值", "Value"]]
    .forEach(([zh, e]) => { if (!(zh in I18N_DICT)) I18N_DICT[zh] = e; });
const alEn = () => typeof LANG !== "undefined" && LANG === "en";
const alT = (k) => (alEn() ? ALOG_S[k][1] : ALOG_S[k][0]);
const alTr = (s) => (typeof tr === "function" ? tr(s) : s);

let ALOG = alogLoad();
let ALOG_STORED = true;

function alogLoad() {
  try {
    const r = JSON.parse(localStorage.getItem(ALOG_KEY) || "null");
    if (r && Array.isArray(r.items)) return r;
  } catch (e) { /* 损坏时从空记录开始 */ }
  return { items: [] };
}
function alogSave() {
  if (ALOG.items.length > ALOG_MAX_ITEMS) ALOG.items.length = ALOG_MAX_ITEMS;
  let s = JSON.stringify(ALOG);
  // 超出上限：从最旧的卡片起去掉 HTML 副本（还能按图表内容画出来），仍不够就不再写进本地（内存里还在）
  for (let i = ALOG.items.length - 1; s.length > ALOG_MAX_BYTES && i >= 0; i--) {
    if (ALOG.items[i].html) { delete ALOG.items[i].html; s = JSON.stringify(ALOG); }
  }
  if (s.length > ALOG_MAX_BYTES) { ALOG_STORED = false; try { localStorage.removeItem(ALOG_KEY); } catch (e) { /* 忽略 */ } }
  else {
    try { localStorage.setItem(ALOG_KEY, s); ALOG_STORED = true; } catch (e) { ALOG_STORED = false; }
  }
  alogCountChanged();
}
function analysisLogCount() { return ALOG.items.length; }
function alogCountChanged() {
  const n = ALOG.items.length, b = $("alogBadge");
  if (b) { b.textContent = n || ""; b.classList.toggle("hidden", !n); }
  try { document.dispatchEvent(new CustomEvent("alogchange", { detail: { count: n } })); } catch (e) { /* 旧浏览器 */ }
}

// ---------------------------------------------------------------- 抓取：结果副本 + 参数摘要
function alogPageInfo(out, outId) {
  const sec = out.closest("section.tab");
  const h1 = sec && sec.querySelector(".pagehead h1, h1");
  const pageName = h1 ? h1.textContent.trim() : "";
  let part = "";
  if (typeof REP_TARGETS !== "undefined" && REP_TARGETS[outId]) {
    const call = typeof lastCallFor === "function" ? lastCallFor(REP_TARGETS[outId], outId) : null;
    part = (call && typeof ANALYSIS_NAMES !== "undefined" && ANALYSIS_NAMES[call.api]) || REP_TARGETS[outId].label;
    return { page: pageName, part: alTr(part), pageId: sec ? sec.id.slice(4) : "", call };
  }
  part = ALOG_EXTRA_OUTS[outId] || "";
  return { page: pageName, part: alTr(part), pageId: sec ? sec.id.slice(4) : "", call: null };
}
function alogFieldLabel(e, scope) {
  let lab = null;
  if (e.id) {
    const q = `label[for="${typeof CSS !== "undefined" && CSS.escape ? CSS.escape(e.id) : e.id.replace(/["\\]/g, "\\$&")}"]`;
    try { lab = scope.querySelector(q) || document.querySelector(q); } catch (x) { lab = null; }
  }
  if (!lab) lab = e.closest("label");
  if (!lab && e.previousElementSibling && e.previousElementSibling.tagName === "LABEL") lab = e.previousElementSibling;
  let t = lab ? lab.textContent : (e.getAttribute("aria-label") || e.getAttribute("title") || e.placeholder || e.id || "");
  return t.replace(/\s+/g, " ").trim().slice(0, 60);
}
function alogParams(out) {
  const grid = out.closest(".grid2");
  let scope = grid && grid.firstElementChild && !grid.firstElementChild.contains(out) ? grid.firstElementChild : out.closest("section.tab");
  if (!scope) return [];
  const res = [], seen = new Set();
  scope.querySelectorAll("input, select, textarea").forEach(e => {
    if (res.length >= 40 || out.contains(e)) return;
    const type = (e.type || "").toLowerCase();
    if (["file", "password", "button", "submit", "reset", "hidden", "image"].includes(type)) return;
    if (e.id && /^ai[A-Z]/.test(e.id)) return;                 // AI 密钥等设置不记
    // 被隐藏的选项（例如只在某种模型下才显示的参数）不记
    if (e.closest('.hidden, .repbar, [hidden], [style*="display: none"], [style*="display:none"]')) return;
    let v;
    if (type === "checkbox") v = e.checked ? alT("yes") : alT("no");
    else if (type === "radio") { if (!e.checked) return; v = alogFieldLabel(e, scope); }
    else if (e.tagName === "SELECT") v = [...e.selectedOptions].map(o => o.textContent.trim()).join("，");
    else v = String(e.value || "").trim();
    if (v === "") return;
    let label = alogFieldLabel(e, scope) || e.id || e.name || "";
    if (type === "radio") label = e.name || label;
    const key = label + "\u0000" + v;
    if (seen.has(key)) return; seen.add(key);
    res.push([label, v.length > 80 ? v.slice(0, 79) + "…" : v]);
  });
  return res;
}
function alogCapture(out) {
  // 图：每个 .figure 里的 SVG 按屏幕上的样式另存成字符串（和报告一致）；HTML 副本里换成占位符，显示时再放回
  const figs = [], figIndex = new Map();
  out.querySelectorAll(".figure").forEach(f => {
    const svg = f.querySelector("svg");
    let s = "";
    try { s = svg ? svgString(svg) : ""; } catch (e) { s = svg ? svg.outerHTML : ""; }
    figIndex.set(s, figs.length); figs.push(s);
  });
  const clone = out.cloneNode(true);
  clone.querySelectorAll(".figure").forEach((f, k) => {
    const svg = f.querySelector("svg");
    if (svg) svg.replaceWith(el("div", { class: "alog-figslot", "data-fig": String(k) }));
  });
  clone.querySelectorAll(".repbar, .alogbar, .fbtns, .ifoot, .aitext.hidden, button, input, select, textarea, script, style, iframe, .hidden")
    .forEach(n => n.remove());
  clone.querySelectorAll("[id]").forEach(n => n.removeAttribute("id"));
  clone.querySelectorAll("[for]").forEach(n => n.removeAttribute("for"));
  clone.querySelectorAll("*").forEach(n => { [...n.attributes].forEach(a => { if (/^on/i.test(a.name)) n.removeAttribute(a.name); }); });
  // 报告用的结构化内容（与“＋ 加入报告”同一个函数）；图只记编号，不重复存 SVG
  let blocks = [];
  try { blocks = typeof snapshot === "function" ? snapshot(out) : []; } catch (e) { blocks = []; }
  blocks = blocks.map(b => (b.type === "figure" && figIndex.has(b.svg) ? { type: "figure", title: b.title, fig: figIndex.get(b.svg) } : b));
  return { html: clone.innerHTML, figs, blocks };
}
function alogHasResult(out) { return !!(out && out.querySelector(".figure, table, .insight, svg")); }

function addAnalysisLog(outId, btn) {
  const out = $(outId);
  if (!alogHasResult(out)) return null;
  // 旧结果或正在计算时不记（resultstate.js）
  // 没登记成结果单元的结果区（流程图、知识库汇总等）由页面自己加 rs-stale / rs-busy 标记，也照样拒绝
  const markedOld = out.classList.contains("rs-stale") || out.classList.contains("rs-busy");
  if ((typeof ResultState !== "undefined" && !ResultState.canCollect(outId)) || markedOld) {
    if (btn) { const old = btn.textContent; btn.disabled = true; btn.textContent = alTr(typeof ResultState !== "undefined" ? ResultState.blockedText() : "结果是旧的或正在计算，不能加入"); setTimeout(() => { btn.textContent = old; }, 2500); }
    return null;
  }
  const info = alogPageInfo(out, outId);
  const cap = alogCapture(out);
  const rsCtx = typeof ResultState !== "undefined" ? ResultState.contextLine(outId) : "";
  if (rsCtx) cap.blocks.unshift({ type: "paragraph", text: rsCtx });
  const ins = cap.blocks.find(b => b.type === "insight");
  const now = new Date();
  const label = info.part || info.page || alT("title");
  const item = {
    id: now.getTime().toString(36) + Math.random().toString(36).slice(2, 6),
    title: label + (ins && ins.headline ? "：" + ins.headline.slice(0, 60) : ""),
    page: info.page, part: info.part, pageId: info.pageId, out: outId,
    time: now.toLocaleString(), iso: now.toISOString(), lang: typeof LANG !== "undefined" ? LANG : "zh",
    note: "", collapsed: false, params: alogParams(out), context: rsCtx || undefined,
    html: cap.html, figs: cap.figs, blocks: cap.blocks,
    config: info.call ? { api: info.call.api, request: info.call.request } : null,
  };
  ALOG.items.unshift(item);
  alogSave();
  alogRender();
  if (btn) { const old = btn.textContent; btn.textContent = alT("added"); setTimeout(() => { btn.textContent = old; }, 2200); }
  alogToast();
  return item;
}

// ---------------------------------------------------------------- 结果上方的按钮
function alogButton(outId) {
  const b = el("button", { type: "button", class: "btn-small alog-add", title: alT("barHint") }, alT("add"));
  b.onclick = () => addAnalysisLog(outId, b);
  return b;
}
// report.js 的 repBar 是全局函数，attachRepBar 每次重画结果时按名字调用它：这里包一层，在“＋ 加入报告”旁边加按钮
if (typeof repBar === "function" && !repBar.alogWrapped) {
  const alogOrigRepBar = repBar;
  // eslint-disable-next-line no-global-assign
  repBar = function (outId) {
    const bar = alogOrigRepBar.apply(this, arguments);
    try { bar.insertBefore(alogButton(outId), bar.children[1] || null); } catch (e) { /* 忽略 */ }
    return bar;
  };
  repBar.alogWrapped = true;
  // 已经画好的结果上方补上按钮
  document.querySelectorAll(".repbar").forEach(bar => {
    const out = bar.parentElement;
    if (out && out.id && !bar.querySelector(".alog-add")) bar.insertBefore(alogButton(out.id), bar.children[1] || null);
  });
}
// 不在 REP_TARGETS 里的结果区：自己放一条小按钮栏（class 带 repbar，报告抓取时会跳过它）
function alogAttachExtra(id) {
  const out = $(id);
  if (!out || out.dataset.alog === "1") return;
  out.dataset.alog = "1";
  const ensure = () => {
    if (!alogHasResult(out) || out.querySelector(":scope > .repbar:not(.alogbar)")) {
      out.querySelectorAll(":scope > .alogbar").forEach(b => { if (!alogHasResult(out)) b.remove(); });
      return;
    }
    if (out.firstElementChild && out.firstElementChild.classList.contains("alogbar")) return;
    out.querySelectorAll(":scope > .alogbar").forEach(b => b.remove());
    const bar = el("div", { class: "repbar alogbar" });
    bar.append(alogButton(id), el("span", { class: "small" }, alT("barHint")));
    out.prepend(bar);
  };
  new MutationObserver(ensure).observe(out, { childList: true });
  ensure();
}
(function alogWatchExtra() {
  let pending = false;
  const scan = () => { pending = false; Object.keys(ALOG_EXTRA_OUTS).forEach(id => {
    if (typeof REP_TARGETS !== "undefined" && REP_TARGETS[id]) return;
    alogAttachExtra(id);
  }); };
  scan();
  const mo = new MutationObserver(() => { if (!pending) { pending = true; requestAnimationFrame(scan); } });
  const start = () => mo.observe(document.body, { childList: true, subtree: true });
  if (document.body) start(); else document.addEventListener("DOMContentLoaded", () => { scan(); start(); });
})();

// ---------------------------------------------------------------- 抽屉
function alogDrawer() {
  let d = $("alogDrawer");
  if (d) return d;
  d = el("aside", { id: "alogDrawer", class: "alog-drawer hidden", role: "dialog", "aria-modal": "false", "aria-labelledby": "alogTitle" });
  document.body.append(d);
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !d.classList.contains("hidden") && !e.target.closest("input, textarea")) closeAnalysisLog();
  });
  return d;
}
function openAnalysisLog() {
  const d = alogDrawer();
  d.classList.remove("hidden");
  alogRender();
  const x = d.querySelector(".alog-x"); if (x) x.focus();
}
function closeAnalysisLog() { const d = $("alogDrawer"); if (d) d.classList.add("hidden"); }

function alogIdPrefix(svg, prefix) {
  // 记录里的图和页面上的原图同时在网页里：给 SVG 内部的 id 加前缀，免得 marker、clipPath 认错
  return svg.replace(/\bid="([^"]+)"/g, (m, i) => `id="${prefix}${i}"`)
            .replace(/url\(#([^)]+)\)/g, (m, i) => `url(#${prefix}${i})`)
            .replace(/href="#([^"]+)"/g, (m, i) => `href="#${prefix}${i}"`);
}
function alogFigTools(svgStr, title) {
  const bar = el("span", { class: "alog-figtools" });
  const cp = el("button", { type: "button", class: "btn-small" }, alT("copyImg"));
  cp.onclick = () => alogCopyImage(svgStr, title, cp);
  const dl = el("button", { type: "button", class: "btn-small" }, alT("png"));
  dl.onclick = async () => {
    try { const bytes = await svgPng(svgStr); downloadBlob(new Blob([bytes], { type: "image/png" }), (title || "figure").replace(/[\\/:*?"<>|\s]+/g, "_") + ".png"); }
    catch (e) { alert(e.message); }
  };
  bar.append(cp, dl);
  return bar;
}
// 记录里的 HTML 和 SVG 可能来自别人发来的项目文件：一律经 sanitize.js 按白名单清理后再放进页面（不用 innerHTML）
const alogSafe = () => typeof SafeHTML !== "undefined";
function alogSetSvg(holder, s) { if (alogSafe()) SafeHTML.setSvg(holder, s); return holder; }
function alogResultNode(it) {
  const box = el("div", { class: "alog-result" });
  const figs = (it.figs || []).map(s => (typeof s === "string" ? s : ""));
  if (it.html && typeof it.html === "string" && alogSafe()) {
    SafeHTML.setHtml(box, it.html);
    box.querySelectorAll(".alog-figslot").forEach(slot => {
      const k = +slot.dataset.fig, s = figs[k];
      if (!s) { slot.remove(); return; }
      const holder = alogSetSvg(el("div", { class: "alog-svg" }), alogIdPrefix(s, `al${it.id}_${k}_`));
      slot.replaceWith(holder);
      const f = holder.closest(".figure");
      const head = f && f.querySelector(".ftitle");
      const title = head ? head.textContent.trim() : "";
      if (head) head.append(alogFigTools(s, title)); else holder.before(alogFigTools(s, title));
    });
    return box;
  }
  // 没有 HTML 副本（超出存储上限时去掉了）：按结构化内容画
  (it.blocks || []).forEach(b => {
    if (b.type === "figure") {
      const s = (typeof b.svg === "string" && b.svg) || figs[b.fig]; if (!s) return;
      const f = el("div", { class: "figure" }), head = el("div", { class: "ftitle" });
      head.append(el("span", {}, b.title || ""), alogFigTools(s, b.title));
      const holder = alogSetSvg(el("div", { class: "alog-svg" }), alogIdPrefix(s, `al${it.id}_${b.fig}_`));
      f.append(head, holder); box.append(f);
    } else if (b.type === "table") {
      const sc = el("div", { class: "scroll" }); sc.append(table(b.headers || [], b.rows || [])); box.append(sc);
    } else if (b.type === "insight") {
      const ib = el("div", { class: "insight " + (b.level || "info") });
      ib.append(el("div", { class: "ihl" }, b.headline || ""));
      (b.sections || []).forEach(s => { ib.append(el("h4", {}, s.title)); const ul = el("ul"); s.items.forEach(x => ul.append(el("li", {}, x.text))); ib.append(ul); });
      box.append(ib);
    } else if (b.type === "heading") box.append(el("h3", {}, b.text));
    else if (b.type === "paragraph") box.append(el("p", { class: "small" }, b.text));
  });
  return box;
}
// 送进报告：图编号换回 SVG，按 report.js 的报告条目格式放进 REPORT
function alogExpandBlocks(it) {
  const clean = (s) => (typeof s !== "string" || !s ? "" : alogSafe() ? SafeHTML.svgString(s) : s);
  return (it.blocks || []).map(b => (b.type === "figure" ? { type: "figure", title: b.title || "", svg: clean(b.svg === undefined ? (it.figs || [])[b.fig] : b.svg) } : b))
    .filter(b => b.type !== "figure" || b.svg);
}
function alogToReport(it, btn) {
  if (typeof REPORT === "undefined" || typeof repSave !== "function") return;
  const blocks = alogExpandBlocks(it);
  if (it.params && it.params.length)
    blocks.push({ type: "table", headers: [alTr("参数"), alTr("值")], rows: it.params.map(p => [p[0], p[1]]) });
  REPORT.items.push({
    id: Date.now().toString(36) + Math.random().toString(36).slice(2, 6),
    title: it.title, page: it.part || it.page, time: it.time, note: it.note || "", lang: it.lang, blocks, config: it.config || null,
  });
  repSave(); if (typeof repRender === "function") repRender();
  it.sent = new Date().toLocaleString(); alogSave();
  if (btn) { btn.textContent = alT("sent"); setTimeout(() => { if (btn.isConnected) btn.textContent = alT("toReport"); }, 2200); }
  if (typeof REPORT_STORED !== "undefined" && !REPORT_STORED) alert(alTr("报告内容超过了浏览器的存储空间，关闭网页后会丢失。请先在“报告与项目”页导出报告或保存项目。"));
}
function alogText(it) {
  const L = [it.title, `${alT("page")}: ${[it.page, it.part].filter(Boolean).join(" · ")}`, `${alT("time")}: ${it.time}`];
  if (it.params && it.params.length) { L.push("", alT("params") + ":"); it.params.forEach(p => L.push(`  ${p[0]}: ${p[1]}`)); }
  (it.blocks || []).forEach(b => {
    L.push("");
    if (b.type === "heading") L.push(b.text);
    else if (b.type === "paragraph") L.push(b.text);
    else if (b.type === "figure") L.push(`[${alT("figure")}] ${b.title || ""}`.trim());
    else if (b.type === "table") { if (b.headers && b.headers.length) L.push(b.headers.join("\t")); (b.rows || []).forEach(r => L.push(r.join("\t"))); }
    else if (b.type === "insight") {
      L.push((b.label ? `[${b.label}] ` : "") + (b.headline || ""));
      (b.sections || []).forEach(s => { L.push(s.title + ":"); s.items.forEach(x => L.push("  - " + x.text)); });
    }
  });
  if (it.note) L.push("", `${alT("note")}: ${it.note}`);
  return L.join("\n");
}
async function alogCopyText(text, btn) {
  let ok = false;
  try { await navigator.clipboard.writeText(text); ok = true; } catch (e) {
    const ta = el("textarea", { style: "position:fixed;left:-9999px;top:0" }); ta.value = text; document.body.append(ta); ta.select();
    try { ok = document.execCommand("copy"); } catch (x) { ok = false; }
    ta.remove();
  }
  if (btn && ok) { const old = btn.textContent; btn.textContent = alT("copied"); setTimeout(() => { if (btn.isConnected) btn.textContent = old; }, 1800); }
  return ok;
}
async function alogCopyImage(svgStr, title, btn) {
  try {
    const bytes = await svgPng(svgStr);
    const blob = new Blob([bytes], { type: "image/png" });
    if (navigator.clipboard && typeof ClipboardItem !== "undefined") {
      try {
        await navigator.clipboard.write([new ClipboardItem({ "image/png": blob })]);
        const old = btn.textContent; btn.textContent = alT("copied"); setTimeout(() => { if (btn.isConnected) btn.textContent = old; }, 1800);
        return;
      } catch (e) { /* 改为下载 */ }
    }
    downloadBlob(blob, (title || "figure").replace(/[\\/:*?"<>|\s]+/g, "_") + ".png");
    alert(alT("imgFallback"));
  } catch (e) { alert(e.message); }
}

function alogCard(it) {
  const c = el("article", { class: "alog-card" + (it.collapsed ? " collapsed" : ""), "data-id": it.id });
  const head = el("div", { class: "alog-chead" });
  // 箭头是 SVG，收起时整个转 -90°（围绕按钮正中转，不会跳）
  const caret = iconButton("chevron", { class: "alog-caret", "aria-expanded": String(!it.collapsed), "aria-label": alTr("展开或收起") });
  const title = el("span", { class: "alog-ctitle", "data-noi18n": "1" }, it.title || "");
  head.append(caret, title);
  const toggle = () => { it.collapsed = !it.collapsed; alogSave(); c.replaceWith(alogCard(it)); };
  caret.onclick = toggle;
  title.onclick = toggle;
  const meta = el("div", { class: "alog-meta small" });
  meta.append(el("span", {}, [it.page, it.part].filter(Boolean).join(" · ")), el("span", {}, it.time || ""));
  if (it.sent) meta.append(el("span", { class: "alog-sent" }, alT("sent")));
  c.append(head, meta);
  if (it.collapsed) return c;

  const body = el("div", { class: "alog-cbody" });
  const det = el("details", { class: "alog-params" });
  det.append(el("summary", {}, `${alT("params")} (${(it.params || []).length})`));
  if (it.params && it.params.length) {
    const dl = el("dl", { "data-noi18n": "1" });
    it.params.forEach(([k, v]) => dl.append(el("dt", {}, k), el("dd", {}, v)));
    det.append(dl);
  } else det.append(el("p", { class: "small" }, alT("noParams")));
  body.append(det, alogResultNode(it));
  const note = el("textarea", { class: "alog-note", rows: "2", placeholder: alT("notePh"), "aria-label": alT("note") });
  note.value = it.note || "";
  let tmr = null;
  note.addEventListener("input", () => { it.note = note.value; clearTimeout(tmr); tmr = setTimeout(alogSave, 400); });
  body.append(note);

  const acts = el("div", { class: "alog-acts" });
  const ren = el("button", { type: "button", class: "btn-small" }, alT("rename"));
  ren.onclick = () => {
    const inp = el("input", { type: "text", class: "alog-rename", "aria-label": alT("rename") }); inp.value = it.title || "";
    title.replaceWith(inp); inp.focus(); inp.select();
    let done = false;
    const commit = (keep) => { if (done) return; done = true; if (keep && inp.value.trim()) { it.title = inp.value.trim(); alogSave(); } c.replaceWith(alogCard(it)); };
    inp.addEventListener("keydown", (e) => { if (e.key === "Enter") commit(true); else if (e.key === "Escape") { e.stopPropagation(); commit(false); } });
    inp.addEventListener("blur", () => commit(true));
  };
  const cpy = el("button", { type: "button", class: "btn-small" }, alT("copyText"));
  cpy.onclick = () => alogCopyText(alogText(it), cpy);
  const rep = el("button", { type: "button", class: "btn-small primary" }, alT("toReport"));
  rep.onclick = () => alogToReport(it, rep);
  const del = el("button", { type: "button", class: "btn-small danger" }, alT("del"));
  del.onclick = () => { if (!confirm(alT("delAsk"))) return; ALOG.items = ALOG.items.filter(x => x !== it); alogSave(); alogRender(); };
  acts.append(ren, cpy, rep, del);
  body.append(acts);
  c.append(body);
  return c;
}
function alogRender() {
  const d = $("alogDrawer");
  if (!d || d.classList.contains("hidden")) return;
  d.innerHTML = "";
  const head = el("div", { class: "alog-head" });
  head.append(el("h2", { id: "alogTitle" }, alT("title")), el("span", { class: "alog-count" }, String(ALOG.items.length)));
  const ops = el("span", { class: "alog-ops" });
  const anyOpen = ALOG.items.some(it => !it.collapsed);
  const fold = el("button", { type: "button", class: "btn-small" }, anyOpen ? alT("collapseAll") : alT("expandAll"));
  fold.onclick = () => { ALOG.items.forEach(it => { it.collapsed = anyOpen; }); alogSave(); alogRender(); };
  const clr = el("button", { type: "button", class: "btn-small" }, alT("clear"));
  clr.onclick = () => { if (ALOG.items.length && confirm(alT("clearAsk"))) { ALOG.items = []; alogSave(); alogRender(); } };
  const x = iconButton("close", { class: "alog-x", "aria-label": alT("close"), title: alT("close") });
  x.onclick = closeAnalysisLog;
  if (ALOG.items.length) ops.append(fold, clr);
  ops.append(x);
  head.append(ops);
  d.append(head);
  if (!ALOG_STORED) d.append(el("p", { class: "msg err alog-warn" }, alT("tooBig")));
  const list = el("div", { class: "alog-list" });
  if (!ALOG.items.length) list.append(el("p", { class: "small alog-empty" }, alT("empty")));
  ALOG.items.forEach(it => list.append(alogCard(it)));
  d.append(list);
}
function alogToast() {
  let t = $("alogToast");
  if (!t) { t = el("div", { id: "alogToast", class: "alog-toast hidden", role: "status" }); }
  // 和保存提示排在同一个右下角提示栈里（common.js floatStack），不叠在一起
  ((typeof floatStack === "function" && floatStack()) || document.body).append(t);
  t.innerHTML = "";
  const open = el("button", { type: "button", class: "btn-small" }, alT("open"));
  open.onclick = () => { t.classList.add("hidden"); openAnalysisLog(); };
  t.append(el("span", {}, alEn() ? `Added to the analysis log (${ALOG.items.length})` : `已加入分析记录（共 ${ALOG.items.length} 条）`), open);
  t.classList.remove("hidden");
  clearTimeout(t._tmr); t._tmr = setTimeout(() => t.classList.add("hidden"), 4000);
}
document.addEventListener("langchange", alogRender);

// ---------------------------------------------------------------- 项目文件：保存时带上，打开时放回
if (typeof PROJECT_HOOKS !== "undefined") {
  PROJECT_HOOKS.alog = {
    save: () => (ALOG.items.length ? { items: ALOG.items } : null),
    load: (s) => {
      if (!s || !Array.isArray(s.items)) return;
      ALOG = { items: s.items.filter(it => it && typeof it === "object") };
      alogSave(); alogRender();
    },
  };
}
// projectx.js 会把浏览器里 spcXxx.v1 形式的键整个存进项目；分析记录已由上面的钩子保存，不重复
if (typeof PX_STORAGE_SKIP !== "undefined" && Array.isArray(PX_STORAGE_SKIP) && !PX_STORAGE_SKIP.includes(ALOG_KEY)) PX_STORAGE_SKIP.push(ALOG_KEY);
alogCountChanged();

if (typeof window !== "undefined")
  Object.assign(window, { openAnalysisLog, closeAnalysisLog, addAnalysisLog, analysisLogCount });
