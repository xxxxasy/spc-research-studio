"use strict";
// 一键导出本页全部图表和数据：每张图的 SVG、PNG（按“报告与项目”页设置的分辨率，默认 300 dpi）、可选 PDF，
// 页面上的每张结果表（CSV），本页最近一次计算的设置和结果（params.json），以及一份说明（README.txt：生成时间、随机种子）。
// 全部打成一个 ZIP 下载。ZIP 用下面这个小写入器生成（只用“存储”方式，不压缩，带 CRC32 校验，文件名用 UTF-8），不依赖外部库。
// 另外：点一下图（或图上方的“放大”）在全屏浮层里看大图，浮层里同样有 SVG / PNG / PDF 按钮，按 Esc 关闭。
//
// 各页登记“最近一次计算”的办法（可选）：registerPageResult("sim", 请求, 结果)，或直接写 PAGE_RESULTS["sim"] = {request, response}。
// 没登记的页面也会自动带上已有的记录：report.js 的 LAST_CALLS、aidock.js 的 LAST_RESULTS（按接口地址），以及 sweepLast / cmpLast / lastPath。

// ---------------------------------------------------------------- ZIP 写入器
const XA_CRC_TABLE = (() => {
  const t = new Uint32Array(256);
  for (let n = 0; n < 256; n++) { let c = n; for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1; t[n] = c >>> 0; }
  return t;
})();
function xaCrc32(bytes) {
  let c = 0xffffffff;
  for (let i = 0; i < bytes.length; i++) c = XA_CRC_TABLE[(c ^ bytes[i]) & 0xff] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}
function xaBytes(data) {
  if (data instanceof Uint8Array) return data;
  if (data instanceof ArrayBuffer) return new Uint8Array(data);
  if (ArrayBuffer.isView(data)) return new Uint8Array(data.buffer, data.byteOffset, data.byteLength);
  return new TextEncoder().encode(String(data ?? ""));
}
// ZIP 里的文件名：去掉不能做文件名的字符，最多 120 字；同名的自动加 _2、_3
function xaSafeName(s, fallback = "file") {
  const t = String(s || "").replace(/[\\/:*?"<>|\x00-\x1f\s]+/g, "_").replace(/^[._]+|[._]+$/g, "");
  return (t || fallback).slice(0, 120);
}
function xaDos(d) {
  const y = Math.max(1980, d.getFullYear());
  return { time: (d.getHours() << 11) | (d.getMinutes() << 5) | (d.getSeconds() >> 1),
           date: ((y - 1980) << 9) | ((d.getMonth() + 1) << 5) | d.getDate() };
}
// files: [{name: "figures/a.svg", data: 字符串 / Uint8Array / ArrayBuffer}] → Uint8Array（完整的 .zip 内容）
function makeZip(files, when = new Date()) {
  const enc = new TextEncoder(), dos = xaDos(when), used = new Set();
  const entries = files.map(f => {
    let name = String(f.name || "file").replace(/\\/g, "/").replace(/^\/+/, "").split("/").filter(p => p && p !== "." && p !== "..").join("/") || "file";
    if (used.has(name)) {
      const dot = name.lastIndexOf("."), base = dot > name.lastIndexOf("/") ? name.slice(0, dot) : name, ext = base === name ? "" : name.slice(dot);
      let k = 2; while (used.has(`${base}_${k}${ext}`)) k++;
      name = `${base}_${k}${ext}`;
    }
    used.add(name);
    const data = xaBytes(f.data);
    return { nameBytes: enc.encode(name), data, crc: xaCrc32(data) };
  });
  let size = 22;
  entries.forEach(e => { size += 30 + e.nameBytes.length + e.data.length + 46 + e.nameBytes.length; });
  if (size > 0xfffffff0 || entries.length > 0xffff) throw new Error("压缩包太大（超过 4 GB 或 65535 个文件）");
  const out = new Uint8Array(size), dv = new DataView(out.buffer);
  let p = 0;
  const u16 = v => { dv.setUint16(p, v, true); p += 2; }, u32 = v => { dv.setUint32(p, v >>> 0, true); p += 4; };
  entries.forEach(e => {
    e.offset = p;
    u32(0x04034b50); u16(20); u16(0x0800); u16(0); u16(dos.time); u16(dos.date);
    u32(e.crc); u32(e.data.length); u32(e.data.length); u16(e.nameBytes.length); u16(0);
    out.set(e.nameBytes, p); p += e.nameBytes.length;
    out.set(e.data, p); p += e.data.length;
  });
  const cdStart = p;
  entries.forEach(e => {
    u32(0x02014b50); u16(20); u16(20); u16(0x0800); u16(0); u16(dos.time); u16(dos.date);
    u32(e.crc); u32(e.data.length); u32(e.data.length); u16(e.nameBytes.length); u16(0); u16(0);
    u16(0); u16(0); u32(0); u32(e.offset);
    out.set(e.nameBytes, p); p += e.nameBytes.length;
  });
  const cdSize = p - cdStart;
  u32(0x06054b50); u16(0); u16(0); u16(entries.length); u16(entries.length); u32(cdSize); u32(cdStart); u16(0);
  return out;
}

// ---------------------------------------------------------------- 表格转 CSV
function xaCsvCell(v) { const s = String(v ?? ""); return /[",\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s; }
function tableToCsv(table) {
  const lines = [];
  table.querySelectorAll("tr").forEach(tr => {
    const row = [];
    tr.querySelectorAll("th,td").forEach(c => {
      row.push(xaCsvCell((c.textContent || "").replace(/\s+/g, " ").trim()));
      for (let k = 1; k < (+c.getAttribute("colspan") || 1); k++) row.push("");
    });
    if (row.length) lines.push(row.join(","));
  });
  return "﻿" + lines.join("\r\n") + "\r\n";   // 带 BOM：Excel 打开中文不乱码
}

// ---------------------------------------------------------------- 各页最近一次计算的设置和结果
const PAGE_RESULTS = (typeof window !== "undefined" && window.PAGE_RESULTS) || {};
if (typeof window !== "undefined") window.PAGE_RESULTS = PAGE_RESULTS;
function registerPageResult(page, request, response) {
  PAGE_RESULTS[page] = { request, response, time: new Date().toISOString() };
}
function xaClone(v) { try { return JSON.parse(JSON.stringify(v)); } catch (e) { return String(v); } }
function xaPageParams(page) {
  const out = { page, page_title: (typeof PAGE_TITLES !== "undefined" && PAGE_TITLES[page]) || page };
  if (PAGE_RESULTS[page]) out.registered = xaClone(PAGE_RESULTS[page]);
  const apis = (typeof DOCK_PAGES !== "undefined" && DOCK_PAGES[page] && DOCK_PAGES[page].apis) || [];
  const calls = {};
  apis.forEach(a => {
    const c = typeof LAST_CALLS !== "undefined" ? LAST_CALLS[a] : null;
    const r = typeof LAST_RESULTS !== "undefined" ? LAST_RESULTS[a] : null;
    if (c || r) calls[a] = { request: c ? xaClone(c.request) : null, time: (c || r).time, result: r ? xaClone(r.result) : null };
  });
  if (Object.keys(calls).length) out.calls = calls;
  const known = {
    sim: () => (typeof lastPath !== "undefined" && lastPath ? { last_path: lastPath } : null),
    sweep: () => (typeof sweepLast !== "undefined" && sweepLast ? {
      request: typeof sweepRequest === "function" ? (() => { try { return sweepRequest(); } catch (e) { return null; } })() : null,
      response: sweepLast } : null),
    cmp: () => (typeof cmpLast !== "undefined" && cmpLast ? {
      request: typeof cmpRequest === "function" ? (() => { try { return cmpRequest(); } catch (e) { return null; } })() : null,
      response: cmpLast } : null),
    flow: () => (typeof FLOW_LAST === "function" ? FLOW_LAST() : null),
  };
  if (known[page]) { try { const v = known[page](); if (v) out.last = xaClone(v); } catch (e) { /* 忽略 */ } }
  return out;
}
// 在设置和结果里找随机种子（键名 seed / seeds / random_seed），写进说明
function xaFindSeeds(obj, path = "", out = [], depth = 0) {
  if (!obj || typeof obj !== "object" || depth > 8 || out.length >= 50) return out;
  for (const [k, v] of Object.entries(obj)) {
    const p = path ? `${path}.${k}` : k;
    if (/^(seed|seeds|random_seed)$/i.test(k) && (typeof v === "number" || (Array.isArray(v) && v.length <= 50 && v.every(x => typeof x === "number"))))
      out.push(`${p} = ${Array.isArray(v) ? v.join(", ") : v}`);
    else if (v && typeof v === "object" && !(Array.isArray(v) && v.length > 200)) xaFindSeeds(v, p, out, depth + 1);
  }
  return out;
}

// ---------------------------------------------------------------- 收集本页的图和表
const XA_SKIP_PAGES = ["home", "help", "ai", "notebook"];
const XA_HEADS = "h2:not(.pu-made), h3:not(.pu-made), h4:not(.pu-made)";   // 跳过折叠开关自动加的“结果”标题
function xaVisible(n) {
  if (n.closest(".hidden") || n.closest(".xa-overlay")) return false;
  if (n.closest(".pu-collapsed")) return true;   // 面板只是收起了，结果照样导出
  return typeof n.getClientRects !== "function" || n.getClientRects().length > 0;
}
function xaRoot(target) {
  if (target && typeof target === "object" && target.nodeType === 1) return target;
  if (typeof target === "string" && target) return document.getElementById(target) || document.getElementById("tab-" + target);
  return document.querySelector("section.tab:not(.hidden)") || document.body;
}
function xaFigures(root) {
  const figs = [], seen = new Set();
  root.querySelectorAll(".figure").forEach(f => {
    const svg = f.querySelector(":scope > svg") || f.querySelector("svg");
    if (!svg || seen.has(svg) || !xaVisible(f)) return;
    seen.add(svg);
    const t = f.querySelector(".ftitle > span");
    figs.push({ svg, title: (t && t.textContent.trim()) || "" });
  });
  // 不在图框里、但足够大的图（例如某些页直接画的 SVG）也一起导出
  root.querySelectorAll("svg[viewBox]").forEach(svg => {
    if (seen.has(svg) || svg.closest(".figure") || svg.closest("button") || !xaVisible(svg)) return;
    const vb = (svg.getAttribute("viewBox") || "").trim().split(/[\s,]+/).map(Number);
    if (!(vb[2] >= 200 && vb[3] >= 60)) return;
    seen.add(svg);
    const panel = svg.closest(".panel"), h = panel && panel.querySelector(XA_HEADS);
    figs.push({ svg, title: (h && h.textContent.trim()) || "" });
  });
  return figs;
}
function xaTables(root) {
  const out = [];
  root.querySelectorAll("table").forEach(t => {
    if (!xaVisible(t) || !t.querySelector("td,th")) return;
    let title = t.caption ? t.caption.textContent : "";
    if (!title) { const panel = t.closest(".panel"), h = panel && panel.querySelector(XA_HEADS); title = h ? h.textContent : ""; }
    out.push({ table: t, title: title.trim() });
  });
  return out;
}
function xaB64Bytes(b64) { const s = atob(b64), a = new Uint8Array(s.length); for (let i = 0; i < s.length; i++) a[i] = s.charCodeAt(i); return a; }
const xaT = s => (typeof tr === "function" ? tr(s) : s);
function xaStamp(d) {
  const z = n => String(n).padStart(2, "0");
  return `${d.getFullYear()}${z(d.getMonth() + 1)}${z(d.getDate())}_${z(d.getHours())}${z(d.getMinutes())}${z(d.getSeconds())}`;
}

// target：页面名（"sim"）、区块编号（"tab-sim"）或元素；不给就用当前显示的页面。
// opts：{pdf: true/false（默认 true）, png: true/false（默认 true）, onProgress(文字)}。返回 {filename, files, bytes, errors}。
async function exportAll(target, opts = {}) {
  const root = xaRoot(target);
  if (!root) throw new Error("找不到要导出的页面");
  const page = (root.id || "").replace(/^tab-/, "") || "page";
  const title = (typeof PAGE_TITLES !== "undefined" && PAGE_TITLES[page]) || page;
  const wantPdf = opts.pdf !== false, wantPng = opts.png !== false;
  const say = typeof opts.onProgress === "function" ? opts.onProgress : () => {};
  // 旧结果（参数改了还没重算、这次没算成、正在计算）不打包：结果区带 rs-stale / rs-busy 标记，见 resultstate.js
  const isOld = (n) => !!(n && n.closest && n.closest(".rs-stale, .rs-busy"));
  const allFigs = xaFigures(root), allTables = xaTables(root);
  const figs = allFigs.filter(f => !isOld(f.svg)), tables = allTables.filter(t => !isOld(t.table));
  const skipped = allFigs.length - figs.length + allTables.length - tables.length;
  if (!figs.length && !tables.length) {
    if (skipped) throw new Error(xaT("这一页的结果都是旧的（参数改过还没重算，或这次没算成）：先重算，再导出"));
    throw new Error(xaT("这一页还没有图或表可以导出：先运行一次计算"));
  }
  const now = new Date(), files = [], errors = [], listing = [];
  const dpi = typeof repDpi === "function" ? repDpi() : 300;
  const widthCm = typeof repWidth === "function" ? repWidth() : 16;
  for (let i = 0; i < figs.length; i++) {
    const { svg, title: ft } = figs[i];
    const base = `figures/${String(i + 1).padStart(2, "0")}_${xaSafeName(ft, "figure")}`;
    say(`${xaT("正在导出图")} ${i + 1}/${figs.length}…`);
    let s;
    try { s = typeof svgString === "function" ? svgString(svg) : new XMLSerializer().serializeToString(svg); }
    catch (e) { errors.push(`${base}.svg：${e.message}`); continue; }
    files.push({ name: `${base}.svg`, data: s }); listing.push(`${base}.svg`);
    if (wantPng) {
      try {
        let png;
        if (typeof svgPng === "function") png = await svgPng(s, dpi, widthCm);
        else { const c = await svgToCanvas(s, exportPx(dpi, widthCm)); png = await canvasBytes(c, "image/png"); }
        files.push({ name: `${base}_${dpi}dpi.png`, data: png }); listing.push(`${base}_${dpi}dpi.png`);
      } catch (e) { errors.push(`${base}.png：${e.message}`); }
    }
    if (wantPdf) {
      try {
        const c = await svgToCanvas(s, exportPx(dpi, widthCm));
        const jpeg = bytesToB64(await canvasBytes(c, "image/jpeg", 0.95));
        const r = await post("/api/report/figure_pdf", { jpeg, dpi, title: ft || `figure_${i + 1}` });
        files.push({ name: `${base}.pdf`, data: xaB64Bytes(r.base64) }); listing.push(`${base}.pdf`);
      } catch (e) { errors.push(`${base}.pdf：${e.message}`); }
    }
  }
  tables.forEach((t, i) => {
    const name = `tables/${String(i + 1).padStart(2, "0")}_${xaSafeName(t.title, "table")}.csv`;
    try { files.push({ name, data: tableToCsv(t.table) }); listing.push(name); }
    catch (e) { errors.push(`${name}：${e.message}`); }
  });
  const params = xaPageParams(page);
  params.exported_at = now.toISOString();
  params.figure_settings = { dpi, width_cm: widthCm };
  files.push({ name: "params.json", data: JSON.stringify(params, null, 1) }); listing.push("params.json");
  const seeds = xaFindSeeds(params);
  const readme = [
    `SPC 科研控制台：${title} 页全部图表和数据`,
    `生成时间：${now.toLocaleString()}（${now.toISOString()}）`,
    `图片设置：PNG ${dpi} dpi、宽 ${widthCm} 厘米${wantPdf ? "；PDF 按同一分辨率" : ""}（在“报告与项目”页修改）`,
    `随机种子：${seeds.length ? "" : "（本页最近一次计算的设置里没有找到随机种子；请在页面上核对）"}`,
    ...seeds.map(s => "  " + s),
    "",
    "文件说明：",
    "  figures/  每张图的 SVG（矢量，可编辑）、PNG（带分辨率信息）" + (wantPdf ? "、PDF" : ""),
    "  tables/   页面上每张结果表（CSV，UTF-8 带 BOM，Excel 可直接打开）",
    "  params.json  本页最近一次计算的设置（含随机种子）和结果摘要，用于复现",
    "",
    "包含的文件：",
    ...listing.map(s => "  " + s),
    ...(errors.length ? ["", "未能导出的文件：", ...errors.map(s => "  " + s)] : []),
    ...(skipped ? ["", `没有打包的旧结果：${skipped} 张图或表（参数改过还没重算，或这次没算成；页面上标着“旧结果”）。重算后再导出即可包含。`] : []),
    "",
  ].join("\r\n");
  files.unshift({ name: "README.txt", data: "﻿" + readme });
  say(xaT("正在打包…"));
  const zip = makeZip(files, now);
  const filename = `${xaSafeName(title, "page")}_全部图表和数据_${xaStamp(now)}.zip`;
  const blob = new Blob([zip], { type: "application/zip" });
  // 页面上的提示按保存结果写（取消了就说取消了），右下角不再另弹一条
  const saved = typeof saveFile === "function" ? await saveFile(blob, filename, { notice: false })
    : (typeof downloadBlob === "function" ? await downloadBlob(blob, filename, { notice: false }) : { ok: true, mode: "browser", name: filename });
  return { filename, files: files.map(f => f.name), bytes: zip.length, errors, skipped, saved };
}

// ---------------------------------------------------------------- 每页标题区的“一键导出”按钮
function xaAddButton(page) {
  if (!page || XA_SKIP_PAGES.includes(page)) return;
  const sec = document.getElementById("tab-" + page), head = sec && sec.querySelector(".pagehead");
  if (!head || head.querySelector(".xa-bar")) return;
  const bar = document.createElement("div"); bar.className = "xa-bar";
  const btn = document.createElement("button"); btn.className = "btn-small xa-btn"; btn.type = "button";
  btn.textContent = xaT("一键导出本页全部图表和数据");
  btn.title = xaT("把这一页的每张图（SVG、PNG、PDF）、每张表（CSV）、计算设置和随机种子打包成一个 ZIP");
  const lab = document.createElement("label"); lab.className = "small";
  const cb = document.createElement("input"); cb.type = "checkbox"; cb.checked = true;
  lab.append(cb, document.createTextNode(" " + xaT("含 PDF")));
  const msg = document.createElement("span"); msg.className = "small xa-msg";
  btn.onclick = async () => {
    btn.disabled = true; msg.textContent = "";
    try {
      const r = await exportAll(sec, { pdf: cb.checked, onProgress: t => { msg.textContent = t; } });
      const ok = !r.saved || r.saved.ok;
      msg.textContent = (r.saved && typeof saveResultText === "function" ? saveResultText(r.saved) : `${xaT("已下载")} ${r.filename}`)
        + (ok && r.errors.length ? `（${r.errors.length} ${xaT("个文件未能导出，见 README.txt")}）` : "")
        + (ok && r.skipped ? `（${xaT("旧结果没有打包")}：${r.skipped}）` : "");
    } catch (e) { msg.textContent = e.message; }
    btn.disabled = false;
  };
  bar.append(btn, lab, msg);
  head.append(bar);
}

// ---------------------------------------------------------------- 点击放大
const XA_NOZOOM = ".causal-graph, [data-nozoom]";   // 可以在图上拖拽编辑的图：点一下不放大，用“放大”按钮
let XA_OVERLAY = null, XA_ZOOM_ON = false, XA_DOWN = null;
function xaStyle() {
  if (document.getElementById("xaStyle")) return;
  const st = document.createElement("style"); st.id = "xaStyle";
  st.textContent = `
.figure > svg { cursor: zoom-in; }
.causal-graph .figure > svg, [data-nozoom] .figure > svg, .figure[data-nozoom] > svg { cursor: auto; }
.xa-bar { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; margin-top: 8px; }
.xa-overlay { position: fixed; inset: 0; z-index: var(--z-top); background: var(--overlay-strong); display: flex; align-items: center; justify-content: center; padding: 2vh 2vw; }
.xa-zoombox { background: var(--surface); border-radius: var(--r-md); max-width: 96vw; max-height: 96vh; display: flex; flex-direction: column; box-shadow: var(--shadow-3); }
.xa-zoomhead { display: flex; gap: 8px; align-items: center; padding: 10px 14px; border-bottom: 1px solid var(--border); }
.xa-zoomhead .xa-ztitle { flex: 1; font-weight: 600; }
.xa-zoombody { overflow: auto; padding: 12px; }
.xa-zoombody svg { width: min(92vw, 1700px); height: auto; max-height: none; display: block; }`;
  document.head.append(st);
}
function xaFigTitle(svg) { const f = svg.closest(".figure"), t = f && f.querySelector(".ftitle > span"); return (t && t.textContent.trim()) || ""; }
function closeFigureZoom() {
  if (!XA_OVERLAY) return;
  const back = XA_OVERLAY._back;
  if (XA_OVERLAY._closable) XA_OVERLAY._closable.destroy();
  XA_OVERLAY.remove(); XA_OVERLAY = null;
  if (back && back.isConnected && typeof back.focus === "function") back.focus();
}
function openFigureZoom(svg) {
  closeFigureZoom(); xaStyle();
  const title = xaFigTitle(svg), name = xaSafeName(title, "figure");
  const ov = document.createElement("div"); ov.className = "xa-overlay"; ov.setAttribute("role", "dialog"); ov.setAttribute("aria-modal", "true");
  ov._back = document.activeElement;
  const box = document.createElement("div"); box.className = "xa-zoombox";
  const head = document.createElement("div"); head.className = "xa-zoomhead";
  const tt = document.createElement("span"); tt.className = "xa-ztitle"; tt.textContent = title;
  head.append(tt);
  const mk = (label, fmtName) => {
    const b = document.createElement("button"); b.className = "btn-small"; b.type = "button"; b.textContent = label;
    b.onclick = () => (fmtName === "svg" ? downloadSVG(svg, name) : exportFigure(svg, name, fmtName, b));
    return b;
  };
  if (typeof downloadSVG === "function") head.append(mk("SVG", "svg"));
  if (typeof exportFigure === "function") head.append(mk("PNG", "png"), mk("PDF", "pdf"));
  const close = document.createElement("button"); close.className = "btn-small"; close.type = "button";
  close.textContent = xaT("关闭（Esc）"); close.onclick = closeFigureZoom;
  head.append(close);
  const body = document.createElement("div"); body.className = "xa-zoombody";
  const clone = svg.cloneNode(true);   // 只读副本：拖拽、点击编辑等都不带过来
  clone.removeAttribute("width"); clone.removeAttribute("height"); clone.removeAttribute("id");
  body.append(clone);
  box.append(head, body); ov.append(box);
  ov.addEventListener("click", e => { if (e.target === ov) closeFigureZoom(); });
  document.body.append(ov); XA_OVERLAY = ov;
  // 和其他浮层共用 Esc 次序（common.js）：Esc 只关最上面的一个
  if (typeof makeClosable === "function") ov._closable = makeClosable(ov, { button: false, isOpen: () => XA_OVERLAY === ov, onClose: closeFigureZoom });
  close.focus();
  return ov;
}
function xaAddZoomButtons(root) {
  (root || document).querySelectorAll(".figure > .ftitle .fbtns").forEach(b => {
    if (b.querySelector(".xa-zoom-btn")) return;
    const fig = b.closest(".figure"), svg = fig && (fig.querySelector(":scope > svg") || fig.querySelector("svg"));
    if (!svg) return;
    const z = document.createElement("button"); z.className = "btn-small xa-zoom-btn"; z.type = "button";
    z.textContent = xaT("放大"); z.title = xaT("在全屏浮层里看大图（Esc 关闭）");
    z.onclick = () => { const s = fig.querySelector(":scope > svg") || fig.querySelector("svg"); if (s) openFigureZoom(s); };
    b.prepend(z);
  });
}
function enableFigureZoom() {
  if (XA_ZOOM_ON) return;
  XA_ZOOM_ON = true; xaStyle();
  document.addEventListener("pointerdown", e => { XA_DOWN = { x: e.clientX, y: e.clientY }; }, true);
  document.addEventListener("click", e => {
    if (XA_OVERLAY || e.defaultPrevented || e.button) return;
    const t = e.target;
    if (!t || typeof t.closest !== "function" || t.closest("button, a, input, select, textarea, .xa-overlay")) return;
    const fig = t.closest(".figure");
    if (!fig || fig.closest(XA_NOZOOM) || fig.matches(XA_NOZOOM)) return;
    const svg = t.closest("svg");
    if (!svg || !fig.contains(svg)) return;
    if (XA_DOWN && Math.hypot(e.clientX - XA_DOWN.x, e.clientY - XA_DOWN.y) > 5) return;   // 拖动过就不算点击
    let root = svg; while (root.parentNode && root.parentNode.closest && root.parentNode.closest("svg")) root = root.parentNode.closest("svg");
    openFigureZoom(root);
  });
  document.addEventListener("keydown", e => { if (e.key === "Escape" && XA_OVERLAY) { e.preventDefault(); closeFigureZoom(); } });
  xaAddZoomButtons(document);
  if (typeof MutationObserver === "function") {
    let pending = false;
    new MutationObserver(() => {
      if (pending) return; pending = true;
      requestAnimationFrame(() => { pending = false; xaAddZoomButtons(document); });
    }).observe(document.body, { childList: true, subtree: true });
  }
}

// ---------------------------------------------------------------- 自动启动
function xaInit() {
  xaStyle();
  enableFigureZoom();
  document.addEventListener("pageshown", e => xaAddButton(e.detail && e.detail.name));
  const cur = document.querySelector("section.tab:not(.hidden)");
  if (cur) xaAddButton(cur.id.replace(/^tab-/, ""));
}
if (typeof document !== "undefined" && typeof window !== "undefined") {
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", xaInit);
  else xaInit();
  window.exportAll = exportAll; window.enableFigureZoom = enableFigureZoom; window.makeZip = makeZip;
  window.registerPageResult = registerPageResult; window.openFigureZoom = openFigureZoom;
}
if (typeof module !== "undefined") module.exports = { makeZip, xaCrc32, tableToCsv, xaSafeName, xaFindSeeds, registerPageResult, PAGE_RESULTS };
