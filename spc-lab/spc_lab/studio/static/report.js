// 报告与项目：每个结果上方的"加入报告"、图片导出（PNG / PDF）、一键 Word / PDF 报告、项目保存与打开
// 报告内容存在浏览器本地（localStorage），关闭网页后还在；"保存项目"把数据、各页设置和报告写进一个文件。

const REPORT_KEY = "spcReport.v1";
const PROJECT_FORMAT = "spc-lab-project";
let REPORT = repLoad();
let REPORT_STORED = true;

function repLoad() {
  try {
    const r = JSON.parse(localStorage.getItem(REPORT_KEY) || "null");
    if (r && Array.isArray(r.items)) return r;
  } catch (e) { /* 损坏时从空报告开始 */ }
  return { title: "", author: "", summary: "", dpi: 300, width: 16, appendix: true, items: [] };
}
function repSave() {
  try { localStorage.setItem(REPORT_KEY, JSON.stringify(REPORT)); REPORT_STORED = true; }
  catch (e) { REPORT_STORED = false; }
  repCount();
}
function repCount() {
  const b = $("repBadge"); if (b) { b.textContent = REPORT.items.length || ""; b.classList.toggle("hidden", !REPORT.items.length); }
}

// ---------------------------------------------------------------- 记录每个结果用的计算设置（写进报告附录，便于复现）
// LAST_CALLS：接口地址 -> 最近一次调用（不分页面，项目文件、导出和“存成流程”用）；
// CALLS_BY_PAGE：页面 -> 接口地址 -> 这一页最近一次调用（“加入报告”“加入分析记录”、每页“问 AI”用）。
// 同一个接口好几页都会调用（控制图页、案例页、一键流程都调 /api/stats/chart），只按接口找“最近一次”会把别页的设置记进这页的报告条目。
const LAST_CALLS = {};
const CALLS_BY_PAGE = {};
// 请求是在哪一页发起的：发起时记下（算完时用户可能已经换到别的页）
const CALL_ORIGIN = typeof WeakMap !== "undefined" ? new WeakMap() : null;
function repActivePage() {
  if (typeof document === "undefined" || !document.querySelector) return "";
  const s = document.querySelector("section.tab:not(.hidden)") || [...document.querySelectorAll("section.tab")].find(x => !x.classList.contains("hidden"));
  return s && s.id ? s.id.replace(/^tab-/, "") : "";
}
function repPageOf(outId) {
  const o = typeof outId === "string" ? $(outId) : outId;
  const s = o && o.closest ? o.closest("section.tab") : null;
  return s && s.id ? s.id.replace(/^tab-/, "") : "";
}
// 第三个参数（可不给）：发起页面；不给时按请求体查发起时记下的页面，再不行用当前页
function recordCall(url, body) {
  if (!/^\/api\/(path|arl|stats\/|compare|diagram$|optimize$|sweep$)/.test(url)) return;
  const page = arguments.length > 2 ? arguments[2] : "";
  const pg = page || (CALL_ORIGIN && body && typeof body === "object" ? CALL_ORIGIN.get(body) : "") || repActivePage();
  try {
    const rec = { api: url, request: JSON.parse(JSON.stringify(body)), time: new Date().toISOString(), page: pg || "" };
    LAST_CALLS[url] = rec;
    if (pg) (CALLS_BY_PAGE[pg] = CALLS_BY_PAGE[pg] || {})[url] = rec;
  } catch (e) { /* 忽略无法复制的请求 */ }
}
// 打开项目后：按记录里的页面重建 CALLS_BY_PAGE（旧项目文件里的记录没有 page，只留在 LAST_CALLS 里）
function repIndexCalls() {
  Object.keys(CALLS_BY_PAGE).forEach(k => delete CALLS_BY_PAGE[k]);
  Object.values(LAST_CALLS).forEach(c => { if (c && c.page && c.api) (CALLS_BY_PAGE[c.page] = CALLS_BY_PAGE[c.page] || {})[c.api] = c; });
}
// post() / runJob() 发起请求时记下当前页面（不改 common.js / jobs.js，只在外面包一层）
(function repHookOrigins() {
  if (typeof window === "undefined" || !CALL_ORIGIN) return;
  [["post", 1], ["runJob", 2]].forEach(([name, at]) => {
    const f = window[name];
    if (typeof f !== "function" || f.__repOrigin) return;
    const w = function (...args) {
      const b = args[at];
      if (b && typeof b === "object") { try { CALL_ORIGIN.set(b, repActivePage()); } catch (e) { /* 只是记录 */ } }
      return f.apply(this, args);
    };
    w.__repOrigin = true;
    window[name] = w;
  });
})();
const ANALYSIS_NAMES = { "/api/stats/normality": "正态性检验", "/api/stats/capability": "过程能力分析", "/api/stats/test": "假设检验" };
const REP_TARGETS = {
  pathOut: { label: "单条路径演示", api: ["/api/path"] },
  arlOut: { label: "蒙特卡洛 ARL 比较", api: ["/api/arl"] },
  ccOut: { label: "质量控制图", api: ["/api/stats/chart"] },
  cmpOut: { label: "多图对比与故障定位", api: ["/api/compare"] },
  // 扫描页的结果区是 sweep.js 在页面载入后才建的，所以由 sweep.js 自己调用 attachRepBar("swOut")
  swOut: { label: "ARL₀ 校准与偏移扫描", api: ["/api/sweep"] },
  anOut: { label: "统计分析", api: Object.keys(ANALYSIS_NAMES) },
  diagOut: { label: "流程图与技术路线图", api: ["/api/diagram"] },
  fcOut: { label: "预测模型", api: ["/api/stats/forecast"] },
  optOut: { label: "控制图优化设计", api: ["/api/optimize"] },
  msaOut: { label: "多元与测量系统", api: ["/api/stats/t2", "/api/stats/gage", "/api/stats/glm"] },
  alOut: { label: "可解释报警", api: ["/api/stats/alarm"] },
  flowOut: { label: "一键流程", api: [] },
};
// 先用这份结果自己的请求（resultstate.js 记下的，见 ResultState.callFor）；没有时只找结果区所在页面发起的调用（不拿别页的）；
// 旧项目文件里没写页面的记录照旧可用
function lastCallFor(target, outId) {
  if (outId && typeof ResultState !== "undefined" && ResultState.callFor) {
    const own = ResultState.callFor(outId, target && target.api);
    if (own) return own;   // 这个结果区没记下请求时，再按结果区所在的页面找（不拿别页的）
  }
  if (!target) return null;
  const pg = outId ? repPageOf(outId) : "";
  let list;
  if (pg) {
    const mine = CALLS_BY_PAGE[pg] || {};
    list = target.api.map(a => mine[a] || (LAST_CALLS[a] && !LAST_CALLS[a].page ? LAST_CALLS[a] : null));
  } else list = target.api.map(a => LAST_CALLS[a]);
  return list.filter(Boolean).sort((a, b) => (a.time < b.time ? 1 : -1))[0] || null;
}

// ---------------------------------------------------------------- 从页面上的结果整理出报告内容
// 排过版的公式（mathui.js）在 dataset.plain 里有 Unicode 纯文本（σ̂、xₜ），比 textContent 拼出来的“σz”可读
const plainOf = (n) => ((n && n.dataset && n.dataset.plain) || (n && n.textContent) || "").trim();
// 带 $...$ 的源文：Word 报告写成 Word 公式，打印 / PDF 版用 MathText 排版；没有公式时不带这个字段
const texOf = (n) => (n && n.dataset && n.dataset.tex) || undefined;
function insightOf(box) {
  const level = ["good", "warn", "bad", "info"].find(c => box.classList.contains(c)) || "info";
  const tag = box.querySelector(".ihead .tag");
  const out = { type: "insight", level, label: tag ? tag.textContent.trim() : "",
                headline: plainOf(box.querySelector(".ihl")), headline_tex: texOf(box.querySelector(".ihl")), sections: [] };
  let sec = null;
  [...box.children].forEach(c => {
    if (c.tagName === "H4") { sec = { title: c.textContent.trim(), items: [] }; out.sections.push(sec); }
    else if (c.tagName === "UL" && sec) {
      [...c.children].forEach(li => sec.items.push({ ok: li.classList.contains("y") ? true : li.classList.contains("n") ? false : null,
                                                    text: plainOf(li), tex: texOf(li) }));
    }
  });
  const ai = box.querySelector(".aitext");
  if (ai && !ai.classList.contains("hidden") && ai.textContent.trim())
    out.sections.push({ title: "AI 增强解读", items: [{ ok: null, text: ai.textContent.trim() }] });
  return out;
}
function tableOf(t) {
  const rows = [...t.querySelectorAll("tr")];
  let headers = [];
  if (rows.length && rows[0].querySelector("th")) headers = [...rows.shift().children].map(c => c.textContent.trim());
  return { type: "table", headers, rows: rows.map(r => [...r.children].map(c => c.textContent.trim())) };
}
function snapshot(out) {
  const blocks = [];
  const walk = (node) => {
    for (const c of node.children) {
      if (c.classList.contains("repbar") || c.classList.contains("hidden")) continue;
      const tag = c.tagName.toUpperCase();
      if (c.classList.contains("insight")) { blocks.push(insightOf(c)); continue; }
      if (c.classList.contains("figure")) {
        const svg = c.querySelector("svg"), t = c.querySelector(".ftitle > span");
        if (svg) blocks.push({ type: "figure", title: t ? t.textContent.trim() : "", svg: svgString(svg) });
        continue;
      }
      if (tag === "SVG") { blocks.push({ type: "figure", title: "", svg: svgString(c) }); continue; }
      if (tag === "TABLE") { blocks.push(tableOf(c)); continue; }
      if (/^H[1-6]$/.test(tag)) { if (c.textContent.trim()) blocks.push({ type: "heading", text: c.textContent.trim() }); continue; }
      if (tag === "P") { if (c.textContent.trim()) blocks.push({ type: "paragraph", text: c.textContent.trim() }); continue; }
      if (["BUTTON", "INPUT", "SELECT", "TEXTAREA", "SCRIPT", "LABEL"].includes(tag)) continue;
      if (c.children.length) walk(c);
      else if (c.classList.contains("small") && c.textContent.trim()) blocks.push({ type: "paragraph", text: c.textContent.trim() });
    }
  };
  walk(out);
  return blocks;
}
function addToReport(outId, btn) {
  const target = REP_TARGETS[outId], out = $(outId);
  // 旧结果（参数改了还没重算、这次输入有误没算成）或正在计算：不收进报告，免得和当前输入对不上
  // 没登记成结果单元的结果区（流程图、知识库汇总等）由页面自己加 rs-stale / rs-busy 标记，也照样拒绝
  const markedOld = !!(out && (out.classList.contains("rs-stale") || out.classList.contains("rs-busy")));
  if ((typeof ResultState !== "undefined" && !ResultState.canCollect(outId)) || markedOld) {
    if (btn) { btn.disabled = true; btn.textContent = tr(typeof ResultState !== "undefined" ? ResultState.blockedText() : "结果是旧的或正在计算，不能加入"); setTimeout(() => { btn.textContent = tr("＋ 加入报告"); }, 2500); }
    return false;
  }
  const blocks = snapshot(out);
  if (!blocks.length) {
    // 结果区里没有能收的图、表或解读：说一声，别让按钮看起来点了没反应
    if (btn) { btn.textContent = tr("这里还没有可加入的结果"); setTimeout(() => { btn.textContent = tr("＋ 加入报告"); }, 2500); }
    return false;
  }
  const rsCtx = typeof ResultState !== "undefined" ? ResultState.contextLine(outId) : "";
  if (rsCtx) blocks.unshift({ type: "paragraph", text: rsCtx });
  // 计算设置只取这个结果区所在页面发起的那次调用（别页算的同一个接口不算）；一键流程记下各步的请求
  const call = outId === "flowOut" ? repFlowCall() : lastCallFor(target, outId);
  const label = (call && ANALYSIS_NAMES[call.api]) || target.label;
  const ins = blocks.find(b => b.type === "insight");
  const now = new Date();
  REPORT.items.push({
    id: Date.now().toString(36) + Math.random().toString(36).slice(2, 6),
    title: tr(label) + (ins && ins.headline ? "：" + ins.headline.slice(0, 60) : ""),
    page: tr(label), time: now.toLocaleString(), note: "", lang: LANG, blocks,
    config: call ? { api: call.api, request: call.request } : null,
  });
  repSave(); repRender();
  if (btn) { btn.textContent = tr("已加入报告 ✓"); setTimeout(() => { btn.textContent = tr("＋ 加入报告"); }, 2500); }
  if (!REPORT_STORED) alert(tr("报告内容超过了浏览器的存储空间，关闭网页后会丢失。请先在“报告与项目”页导出报告或保存项目。"));
}
function repFlowCall() {
  const f = typeof FLOW_LAST === "function" ? FLOW_LAST() : null;
  if (!f || !Array.isArray(f.steps) || !f.steps.some(x => x.request)) return null;
  return { api: "flow", request: { flow: f.name, steps: f.steps.filter(x => x.request).map(x => ({ title: x.title, api: x.api, request: x.request })) } };
}
function repBar(outId) {
  const bar = el("div", { class: "repbar" });
  const add = el("button", { class: "btn-small" }, tr("＋ 加入报告"));
  add.onclick = () => addToReport(outId, add);
  const go = el("button", { class: "btn-small linkish" }, tr("去报告页"));
  go.onclick = () => goPage("report");
  bar.append(add, go, el("span", { class: "small" }, tr("把这次结果（图、表和智能解读）收进报告，之后一键导出 Word 或 PDF")));
  return bar;
}
function attachRepBar(outId) {
  const out = $(outId); if (!out) return;
  const ensure = () => {
    if (!out.querySelector(".figure, table, .insight")) return;
    const first = out.firstElementChild;
    if (first && first.classList.contains("repbar")) return;
    out.querySelectorAll(":scope > .repbar").forEach(b => b.remove());
    out.prepend(repBar(outId));
  };
  new MutationObserver(ensure).observe(out, { childList: true });
  ensure();
}

// ---------------------------------------------------------------- 图片：SVG → 高分辨率 PNG / JPEG
function svgSize(svgStr) {
  const m = /viewBox="\s*[-\d.]+[\s,]+[-\d.]+[\s,]+([\d.]+)[\s,]+([\d.]+)/.exec(svgStr);
  if (m) return [+m[1], +m[2]];
  const w = /\swidth="([\d.]+)/.exec(svgStr), h = /\sheight="([\d.]+)/.exec(svgStr);
  return [w ? +w[1] : 760, h ? +h[1] : 300];
}
function exportPx(dpi, widthCm) { return Math.round(widthCm / 2.54 * dpi); }
async function svgToCanvas(svgStr, pxWidth) {
  const [w, h] = svgSize(svgStr);
  const W = Math.max(50, Math.min(12000, Math.round(pxWidth))), H = Math.round(W * h / w);
  const doc = new DOMParser().parseFromString(svgStr, "image/svg+xml");
  const root = doc.documentElement;
  if (!root.getAttribute("viewBox")) root.setAttribute("viewBox", `0 0 ${w} ${h}`);
  root.setAttribute("width", W); root.setAttribute("height", H);
  const url = URL.createObjectURL(new Blob([new XMLSerializer().serializeToString(root)], { type: "image/svg+xml" }));
  try {
    const img = new Image(); img.src = url; await img.decode();
    const c = document.createElement("canvas"); c.width = W; c.height = H;
    const g = c.getContext("2d"); g.fillStyle = "#fff"; g.fillRect(0, 0, W, H); g.drawImage(img, 0, 0, W, H);
    return c;
  } finally { URL.revokeObjectURL(url); }
}
// PNG 里写上分辨率（pHYs 块），Word、LaTeX 和排版软件会按实际尺寸放图
const CRC_TABLE = (() => { const t = new Uint32Array(256); for (let n = 0; n < 256; n++) { let c = n; for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1; t[n] = c >>> 0; } return t; })();
function crc32(bytes) { let c = 0xffffffff; for (const b of bytes) c = CRC_TABLE[(c ^ b) & 0xff] ^ (c >>> 8); return (c ^ 0xffffffff) >>> 0; }
function pngWithDpi(bytes, dpi) {
  const ppm = Math.round(dpi / 0.0254);
  const chunk = new Uint8Array(21), dv = new DataView(chunk.buffer);
  dv.setUint32(0, 9); chunk.set([0x70, 0x48, 0x59, 0x73], 4); dv.setUint32(8, ppm); dv.setUint32(12, ppm); chunk[16] = 1;
  dv.setUint32(17, crc32(chunk.subarray(4, 17)));
  const out = new Uint8Array(bytes.length + 21);
  out.set(bytes.subarray(0, 33)); out.set(chunk, 33); out.set(bytes.subarray(33), 54);   // 8 字节签名 + 25 字节 IHDR 之后
  return out;
}
function canvasBytes(canvas, type, q) {
  return new Promise((res, rej) => canvas.toBlob(b => b ? b.arrayBuffer().then(a => res(new Uint8Array(a)), rej) : rej(new Error("图片生成失败")), type, q));
}
function bytesToB64(bytes) { let s = ""; for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000)); return btoa(s); }
function b64ToBlob(b64, mime) { const s = atob(b64), a = new Uint8Array(s.length); for (let i = 0; i < s.length; i++) a[i] = s.charCodeAt(i); return new Blob([a], { type: mime }); }
// 保存文件：桌面版弹出“存储为”对话框（或存进“下载”文件夹），浏览器里交给浏览器下载；右下角会说明结果。
// 返回 Promise<{ok, mode, path?, cancelled?, error?}>，需要写自己提示的地方可以 await 它（opts.notice=false 不弹右下角提示）。
function downloadBlob(blob, name, opts) {
  if (typeof saveFile === "function") return saveFile(blob, name, opts || {});
  const url = URL.createObjectURL(blob);
  const a = el("a", { href: url, download: name }); document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
  return Promise.resolve({ ok: true, mode: "browser", name });
}
// 按保存结果写页面上的提示：存成了写“okText。已保存到：…”，取消了或失败了照实写（不说“已导出”）。返回是否存成。
function repSaidSaved(msgEl, r, okText) {
  const txt = typeof saveResultText === "function" ? saveResultText(r) : "";
  if (!msgEl) return !!(r && r.ok);
  if (r && r.ok) { msgEl.className = "msg ok"; msgEl.textContent = okText + (txt ? "。" + txt : ""); return true; }
  msgEl.className = r && r.cancelled ? "msg" : "msg err";
  msgEl.textContent = txt || tr("文件没有存成。");
  return false;
}
const repDpi = () => +(REPORT.dpi || 300);
const repWidth = () => Math.min(16, Math.max(6, +(REPORT.width || 16)));
async function svgPng(svgStr, dpi = repDpi(), widthCm = repWidth()) {
  const c = await svgToCanvas(svgStr, exportPx(dpi, widthCm));
  return pngWithDpi(await canvasBytes(c, "image/png"), dpi);
}
async function exportFigure(svg, name, fmtName, btn) {
  // 新写法 exportFigure(svg, "png" | "pdf" | "svg" | "jpeg", {dpi, widthCm}) → 返回 Blob（项目导出等用，见 figstyle.js）
  if (typeof FigStyle !== "undefined" && FigStyle.isFormat(name) && (fmtName === undefined || (fmtName && typeof fmtName === "object")))
    return FigStyle.exportBlob(svg, name, fmtName || {});
  // 旧写法：按“报告与项目”页设置的分辨率和宽度下载文件；样式和屏幕一致，PDF 在本机生成
  if (typeof FigStyle !== "undefined") return FigStyle.download(svg, name, fmtName, { dpi: repDpi(), widthCm: repWidth(), btn });
  const old = btn ? btn.textContent : "";
  if (btn) { btn.disabled = true; btn.textContent = "…"; }
  try {
    const s = svgString(svg), dpi = repDpi();
    if (fmtName === "png") downloadBlob(new Blob([await svgPng(s)], { type: "image/png" }), `${name}_${dpi}dpi.png`);
    else {
      const c = await svgToCanvas(s, exportPx(dpi, repWidth()));
      const jpeg = bytesToB64(await canvasBytes(c, "image/jpeg", 0.95));
      const r = await post("/api/report/figure_pdf", { jpeg, dpi, title: name });
      downloadBlob(b64ToBlob(r.base64, r.mime), r.filename);
    }
  } catch (e) { alert(tr("导出失败：") + e.message); }
  finally { if (btn) { btn.disabled = false; btn.textContent = old; } }
}

// ---------------------------------------------------------------- 一键报告
function repMeta() {
  return { title: $("repTitle").value.trim() || tr("SPC 分析报告"), author: $("repAuthor").value.trim(),
           summary: $("repSummary").value.trim(), body: $("repBody").value.trim(), date: new Date().toISOString().slice(0, 10),
           lang: LANG, appendix: $("repAppendix").checked };
}
async function repDocx() {
  const btn = $("repDocx"), msg = $("repMsg");
  if (!REPORT.items.length) { msg.className = "msg err"; msg.textContent = tr("报告里还没有内容：先在各页结果上方点“加入报告”。"); return; }
  busy(btn, msg, tr("正在生成 Word：先把图画成高分辨率图片…"));
  try {
    const items = [];
    for (const it of REPORT.items) {
      const blocks = [];
      for (const b of it.blocks) {
        if (b.type === "figure") blocks.push({ type: "figure", title: b.title, png: bytesToB64(await svgPng(b.svg)), width_cm: +(repWidth() * repFigShare(b.svg)).toFixed(1) });
        else blocks.push(b);
      }
      items.push({ title: it.title, page: it.page, time: it.time, note: it.note, blocks, config: it.config });
    }
    const r = await post("/api/report/docx", { report: { ...repMeta(), items } });
    msg.textContent = tr("Word 报告已生成，正在保存…");
    // 等保存结果出来再写提示：取消了或没存成就照实说，不写“已生成”
    const sv = await downloadBlob(b64ToBlob(r.base64, r.mime), r.filename, { notice: false });
    btn.disabled = false;
    repSaidSaved(msg, sv, tr("已生成 Word 报告") + `（${Math.round(r.bytes / 1024)} KB）`);
  } catch (e) { fail(btn, msg, e); }
}
function escHtml(s) { return String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c])); }
function svgClean(svgStr) {
  // 只保留 SVG 元素本身（防止报告里夹带脚本）：有 sanitize.js 时按白名单清理（报告会在别的浏览器里打开，那里没有本页的安全策略）
  if (typeof SafeHTML !== "undefined") return SafeHTML.svgString(svgStr);
  // 退路：解析后去掉 script 和 on* 属性
  const doc = new DOMParser().parseFromString(svgStr, "image/svg+xml");
  doc.querySelectorAll("script, foreignObject").forEach(n => n.remove());
  doc.querySelectorAll("*").forEach(n => [...n.attributes].forEach(a => { if (/^on/i.test(a.name) || /javascript:/i.test(a.value)) n.removeAttribute(a.name); }));
  const r = doc.documentElement; r.removeAttribute("width"); r.removeAttribute("height");
  return new XMLSerializer().serializeToString(r);
}
const BODY_HEADS = new Set(["方法", "结果", "讨论与注意事项", "Methods", "Results", "Discussion and cautions"]);
const texHtml = (tex, text) => (tex && typeof MathText !== "undefined" ? MathText.html(tex) : escHtml(text));
function bodyHtml(text) {
  return `<div class="repmain">${String(text).split(/\n/).map(l => l.trim()).filter(Boolean).map(l =>
    BODY_HEADS.has(l) ? `<h3>${escHtml(l)}</h3>` : `<p>${escHtml(l)}</p>`).join("")}</div>`;
}
function draftItems() {
  // 写草稿只需要标题、备注、计算设置和智能解读，不带图和表
  return REPORT.items.map(it => ({ title: it.title, page: it.page, note: it.note, config: it.config,
    blocks: (it.blocks || []).filter(b => b.type === "insight") }));
}
function setBody(text) {
  $("repBody").value = text; REPORT.body = text; repSave();
}
async function repDraft() {
  const btn = $("repDraft"), msg = $("repBodyMsg");
  if (!REPORT.items.length) { msg.className = "msg err"; msg.textContent = tr("报告里还没有内容：先在各页结果上方点“加入报告”。"); return; }
  if ($("repBody").value.trim() && !confirm(tr("用自动草稿替换现在的正文？"))) return;
  busy(btn, msg, tr("正在按规则写草稿…"));
  try {
    const r = await post("/api/report/draft", { items: draftItems(), lang: LANG });
    setBody(r.text);
    btn.disabled = false; msg.className = "msg ok";
    msg.textContent = tr("已写好草稿，请按需要修改。") + `（${r.n_items} ${tr("项")}）`;
  } catch (e) { fail(btn, msg, e); }
}
async function repPolish() {
  const btn = $("repPolish"), msg = $("repBodyMsg");
  if (!REPORT.items.length && !$("repBody").value.trim()) { msg.className = "msg err"; msg.textContent = tr("报告里还没有内容：先在各页结果上方点“加入报告”。"); return; }
  busy(btn, msg, tr("正在请 AI 润色…"));
  try {
    const r = await post("/api/ai/report", { draft: $("repBody").value.trim(), items: draftItems(), lang: LANG, title: $("repTitle").value.trim() });
    if (r.text && (!$("repBody").value.trim() || confirm(tr("用 AI 润色后的文字替换现在的正文？（原来的草稿会被覆盖）")))) setBody(r.text);
    btn.disabled = false; msg.className = "msg ok";
    msg.textContent = r.note || tr("以下由 AI 根据草稿改写，请逐个核对数字。");
  } catch (e) { fail(btn, msg, e); }
}
// 半栏的小图（图版里的 c、d）在报告里按原来的比例放，不拉满整行
function repFigShare(svg) {
  const m = /viewBox="[\d.-]+[ ,]+[\d.-]+[ ,]+([\d.]+)/.exec(svg || ""), w = m ? +m[1] : 0;
  return w > 0 && w < 640 ? Math.max(0.5, w / 800) : 1;
}
function reportHtml() {
  const m = repMeta();
  let nf = 0, nt = 0;
  const F = LANG === "en" ? "Figure" : "图", T = LANG === "en" ? "Table" : "表";
  const parts = [`<h1 class="title">${escHtml(m.title)}</h1><p class="meta">${escHtml([m.author, m.date].filter(Boolean).join("　"))}</p>`];
  if (m.summary) parts.push(`<p>${escHtml(m.summary)}</p>`);
  if (m.body) parts.push(bodyHtml(m.body));
  REPORT.items.forEach((it, i) => {
    parts.push(`<h2>${i + 1}. ${escHtml(it.title)}</h2><p class="meta">${escHtml(it.page)}　${escHtml(it.time)}</p>`);
    if (it.note) parts.push(`<p>${escHtml(it.note)}</p>`);
    it.blocks.forEach(b => {
      if (b.type === "heading") parts.push(`<h3>${escHtml(b.text)}</h3>`);
      else if (b.type === "paragraph") parts.push(`<p>${escHtml(b.text)}</p>`);
      else if (b.type === "insight") {
        const secs = b.sections.map(s => `<h4>${escHtml(s.title)}</h4><ul>${s.items.map(x =>
          `<li class="${x.ok === true ? "y" : x.ok === false ? "n" : ""}">${texHtml(x.tex, x.text)}</li>`).join("")}</ul>`).join("");
        parts.push(`<div class="insight ${escHtml(b.level)}"><div class="hl"><b>${escHtml(b.label)}</b> ${texHtml(b.headline_tex, b.headline)}</div>${secs}</div>`);
      } else if (b.type === "table") {
        nt++;
        const head = b.headers.length ? `<tr>${b.headers.map(h => `<th>${escHtml(h)}</th>`).join("")}</tr>` : "";
        parts.push(`<p class="cap">${T} ${nt}${b.title ? "　" + escHtml(b.title) : ""}</p><table>${head}${b.rows.map(r => `<tr>${r.map(c => `<td>${escHtml(c)}</td>`).join("")}</tr>`).join("")}</table>`);
      } else if (b.type === "figure") {
        nf++;
        const sh = repFigShare(b.svg);
        parts.push(`<div class="fig"${sh < 1 ? ` style="width:${Math.round(sh * 100)}%;margin-left:auto;margin-right:auto"` : ""}>${svgClean(b.svg)}<p class="cap">${F} ${nf}${b.title ? "　" + escHtml(b.title) : ""}</p></div>`);
      }
    });
  });
  if (m.appendix) {
    const cfg = REPORT.items.map((it, i) => it.config ? `<p class="cfgt">${i + 1}. ${escHtml(it.title)}</p><pre>${escHtml(JSON.stringify(it.config))}</pre>` : "").join("");
    if (cfg) parts.push(`<h2>${LANG === "en" ? "Appendix: settings (for reproduction)" : "附录：计算设置（用于复现）"}</h2>${cfg}`);
  }
  const css = `@page{size:A4;margin:18mm 16mm}body{font-family:"Times New Roman","Songti SC",SimSun,serif;color:#222;max-width:820px;margin:24px auto;line-height:1.55;font-size:14px}
h1.title{text-align:center;font-size:26px;line-height:1.3;color:#111;border-bottom:3px solid #111;padding-bottom:12px}h2,h3{font-family:Arial,"PingFang SC","Heiti SC",sans-serif;color:#111;page-break-after:avoid}h2{border-top:1px solid #111;padding-top:8px}
h2{font-size:18px;margin-top:28px}h3{font-size:15px}.meta{color:#555;font-size:12px;text-align:left}h1+.meta{text-align:center}
.insight{border-top:1px solid #111;border-bottom:1px solid #bbb;padding:8px 0;margin:8px 0;page-break-inside:avoid}
.insight h4{margin:6px 0 2px;font-size:13px;color:#333}.insight ul{margin:0;padding-left:20px}.insight li.y::marker{content:"✓ ";color:#1d6b4c}.insight li.n::marker{content:"✗ ";color:#c02a12}
table{border-collapse:collapse;width:100%;font-size:12px;margin:4px 0 14px;page-break-inside:auto}table{border-top:2px solid #111;border-bottom:2px solid #111}th,td{border:0;border-bottom:1px solid #ddd;padding:4px 6px;text-align:center}th{border-bottom:1px solid #111}td:first-child,th:first-child{text-align:left}
.fig{text-align:center;page-break-inside:avoid;margin:10px 0}.fig svg{width:100%;height:auto}.cap{font-size:12px;color:#333;text-align:center;margin:2px 0 12px}
pre{white-space:pre-wrap;word-break:break-all;font-size:10px;background:#f6f6f6;padding:6px}.cfgt{font-weight:bold;font-size:12px;margin:8px 0 2px}
.foot{color:#777;font-size:11px;font-style:italic;margin-top:30px}.mt{font-family:"Times New Roman",serif;white-space:nowrap}.mt sub,.mt sup{font-size:.72em;line-height:0}.mt-bar{text-decoration:overline}@media print{.noprint{display:none}body{margin:0}}`;
  const foot = LANG === "en" ? "Generated by SPC Lab console. Automatic interpretations follow fixed rules applied to the results." : "本报告由 SPC 科研控制台生成；智能解读按计算结果套用固定规则得出，供参考。";
  const tip = LANG === "en" ? "In the print dialog choose “Save as PDF”." : "在打印窗口里选“存储为 PDF”即可得到 PDF 文件。";
  return `<!DOCTYPE html><html lang="${LANG === "en" ? "en" : "zh-CN"}"><head><meta charset="utf-8">${typeof PREVIEW_CSP_META !== "undefined" ? PREVIEW_CSP_META : ""}<title>${escHtml(m.title)}</title><style>${css}</style></head><body>
<p class="noprint" style="background:#fff7e0;padding:6px 10px;font-size:12px">${tip}</p>${parts.join("\n")}<p class="foot">${foot}</p></body></html>`;
}
function repPrint() {
  if (!REPORT.items.length) { $("repMsg").className = "msg err"; $("repMsg").textContent = tr("报告里还没有内容：先在各页结果上方点“加入报告”。"); return; }
  const m = $("repMsg"), html = reportHtml();
  // 桌面版：用默认浏览器打开报告（独立窗口里不能弹出打印页）；浏览器里：新窗口打印
  openHtmlPage(html, "report.html", { print: true }).then(r => {
    if (r.ok) {
      m.className = "msg ok";
      m.textContent = r.mode === "browser" ? tr("已打开打印窗口：在打印窗口里选“存储为 PDF”即可。") : tr("报告已在默认浏览器中打开，请在那里打印或存储为 PDF。");
    } else if (r.blocked) {
      m.className = "msg err"; m.textContent = tr("浏览器拦截了新窗口：请允许本页打开新窗口，或者点“下载 HTML”后用浏览器打开再打印。");
    } else {
      showInlinePreview(html, tr("报告预览"));
      m.className = "msg err"; m.textContent = tr("没能打开默认浏览器，已在本窗口里显示预览；要存成 PDF，请点“下载 HTML”，再用浏览器打开后打印。") + (r.error ? `（${r.error}）` : "");
    }
  });
}
function repHtmlDownload() {
  if (!REPORT.items.length) { const m = $("repMsg"); if (m) { m.className = "msg err"; m.textContent = tr("报告里还没有内容：先在各页结果上方点“加入报告”。"); } return; }
  downloadBlob(new Blob([reportHtml()], { type: "text/html" }), (repMeta().title.replace(/[\\/:*?"<>|\s]+/g, "_") || "report") + ".html");
}

// ---------------------------------------------------------------- 报告页：列表
function repRender() {
  const list = $("repList"); if (!list) return;
  list.innerHTML = "";
  repCount();
  $("repEmpty").classList.toggle("hidden", REPORT.items.length > 0);
  REPORT.items.forEach((it, i) => {
    const card = el("div", { class: "repitem" });
    const title = el("input", { value: it.title, class: "reptitle" });
    title.oninput = () => { it.title = title.value; repSave(); };
    const nf = it.blocks.filter(b => b.type === "figure").length, nt = it.blocks.filter(b => b.type === "table").length;
    const hasI = it.blocks.some(b => b.type === "insight");
    const info = el("div", { class: "small" }, `${it.page} · ${it.time} · ${nf} ${tr("张图")}、${nt} ${tr("个表")}${hasI ? "、" + tr("智能解读") : ""}${it.config ? "" : " · " + tr("（没有记录到计算设置）")}`);
    const note = el("textarea", { rows: "2", placeholder: tr("说明（可不填，会写进报告）") }); note.value = it.note || "";
    note.oninput = () => { it.note = note.value; repSave(); };
    const thumbs = el("div", { class: "repthumbs" });
    it.blocks.filter(b => b.type === "figure").slice(0, 4).forEach(b => {
      const url = URL.createObjectURL(new Blob([b.svg], { type: "image/svg+xml" }));
      const img = el("img", { src: url, alt: b.title || "" }); img.onload = () => URL.revokeObjectURL(url);
      thumbs.append(img);
    });
    const tools = el("div", { class: "actions" });
    const mv = (d) => { const j = i + d; if (j < 0 || j >= REPORT.items.length) return; [REPORT.items[i], REPORT.items[j]] = [REPORT.items[j], REPORT.items[i]]; repSave(); repRender(); };
    const up = el("button", { class: "btn-small" }, tr("上移")); up.onclick = () => mv(-1); up.disabled = i === 0;
    const dn = el("button", { class: "btn-small" }, tr("下移")); dn.onclick = () => mv(1); dn.disabled = i === REPORT.items.length - 1;
    const del = el("button", { class: "btn-small" }, tr("删除")); del.onclick = () => { REPORT.items.splice(i, 1); repSave(); repRender(); };
    tools.append(up, dn, del);
    card.append(el("div", { class: "repnum" }, String(i + 1)), el("div", { class: "repbody" }, title, info, thumbs, note, tools));
    list.append(card);
  });
  if (!REPORT_STORED) { $("repMsg").className = "msg err"; $("repMsg").textContent = tr("报告内容超过了浏览器的存储空间，关闭网页后会丢失。请先导出报告或保存项目。"); }
}
function repInit() {
  const bind = (id, key, kind) => {
    const e = $(id); if (!e) return;
    if (kind === "check") e.checked = REPORT[key] !== false; else e.value = REPORT[key] ?? e.value;
    e.addEventListener(kind === "check" || e.tagName === "SELECT" ? "change" : "input", () => {
      REPORT[key] = kind === "check" ? e.checked : (kind === "num" ? +e.value : e.value); repSave();
    });
  };
  bind("repTitle", "title"); bind("repAuthor", "author"); bind("repSummary", "summary"); bind("repBody", "body");
  bind("repDpi", "dpi", "num"); bind("repWidth", "width", "num"); bind("repAppendix", "appendix", "check");
  $("repDraft").onclick = repDraft; $("repPolish").onclick = repPolish;
  $("repDocx").onclick = repDocx; $("repPrint").onclick = repPrint; $("repHtml").onclick = repHtmlDownload;
  $("repClear").onclick = () => { if (REPORT.items.length && confirm(tr("清空报告里的全部内容？"))) { REPORT.items = []; repSave(); repRender(); } };
  $("projSave").onclick = projectSave;
  $("projOpen").onclick = () => $("projFile").click();
  $("projFile").onchange = () => { const f = $("projFile").files[0]; $("projFile").value = ""; if (f) projectOpen(f); };
  Object.keys(REP_TARGETS).forEach(attachRepBar);
  repRender();
}

// ---------------------------------------------------------------- 项目保存与打开
// 页面上不保存的输入框：文件选择、AI 密钥等 AI 设置
const SKIP_FIELDS = /^(file|projFile|ai[A-Z].*|repTitle|repAuthor|repSummary|repBody|repDpi|repWidth|repAppendix)$/;
const PROJECT_HOOKS = {
  sim: {
    save: () => (typeof readCharts === "function" ? { charts: readCharts() } : null),
    load: (s) => {
      if (!s || !Array.isArray(s.charts) || typeof chartRow !== "function") return;
      $("charts").innerHTML = ""; s.charts.forEach(c => chartRow(c));
      if (typeof syncForm === "function") syncForm();
    },
  },
};
function projectFields() {
  return [...document.querySelectorAll("section.tab input[id], section.tab select[id], section.tab textarea[id]")]
    .filter(e => !SKIP_FIELDS.test(e.id) && e.type !== "file" && e.type !== "password" && !e.closest(".chart-item"));
}
function captureForms() {
  const out = {};
  projectFields().forEach(e => {
    if (e.type === "checkbox" || e.type === "radio") out[e.id] = { c: e.checked };
    else if (e.multiple) out[e.id] = { m: [...e.selectedOptions].map(o => o.value) };
    else out[e.id] = { v: e.value };
    if (e.dataset.ds) out[e.id].ds = 1;
  });
  return out;
}
function applyField(e, s, mapping, fire) {
  if (!s) return;
  if ("c" in s) e.checked = !!s.c;
  else if ("m" in s) { const want = s.ds ? s.m.map(v => mapping[v] || v) : s.m; [...e.options].forEach(o => { o.selected = want.includes(o.value); }); }
  else {
    const v = s.ds ? (mapping[s.v] || s.v) : s.v;
    if (e.tagName === "SELECT" && ![...e.options].some(o => o.value === v)) return;
    e.value = v;
    if (s.ds) e.dataset.picked = "1";   // 项目里存的数据集：那一页第一次打开时不再换成示例数据
  }
  if (fire) e.dispatchEvent(new Event(e.tagName === "SELECT" || e.type === "checkbox" ? "change" : "input", { bubbles: true }));
}
// 打开项目的最后一步：各页的联动（换流程时自动选示例数据等）可能把已放回的数据集下拉框又改掉了。
// 再核对一遍：数据集不是项目里存的那份就重新设一次（触发联动重建列），然后把其余字段（列、参数）再填一遍
function projectReapplyDs(forms, byId, mapping) {
  let changed = false;
  Object.entries(forms).filter(([, s]) => s && s.ds && "v" in s).forEach(([id, s]) => {
    const e = byId[id]; if (!e) return;
    const want = mapping[s.v] || s.v;
    if (e.value !== want && [...e.options].some(o => o.value === want)) { applyField(e, s, mapping, true); changed = true; }
  });
  if (changed) {
    const fresh = Object.fromEntries(projectFields().map(e => [e.id, e]));
    Object.entries(forms).filter(([, s]) => s && !s.ds).forEach(([id, s]) => fresh[id] && applyField(fresh[id], s, mapping, false));
  }
  return changed;
}
async function projectRestoreForms(proj, mapping) {
  window.PROJECT_RESTORING = true;      // 各页的自动联动（如一键流程自动选示例）在放回期间不动手
  try {
    const forms = proj.forms || {};
    // 联动会重建某些页的字段（如一键流程换流程时重画参数框），所以每一遍都重新找一次元素，不用旧的
    let cache = null;
    const byId = () => (cache = Object.fromEntries(projectFields().map(e => [e.id, e])));
    const find = (id) => { let e = (cache || byId())[id]; if (e && !e.isConnected) e = byId()[id]; return e; };
    const pass = (ds, fire) => Object.entries(forms).filter(([, s]) => s && !!s.ds === ds).forEach(([id, s]) => {
      const e = find(id); if (e) applyField(e, s, mapping, fire);
    });
    // 先放数据集和下拉框（会触发联动、重填列），再填其他框，再放各页自己的内容，最后把列选择再设一遍
    pass(true, true);
    pass(false, true);
    if (typeof PROJECT_HOOKS !== "undefined")
      Object.entries(PROJECT_HOOKS).forEach(([k, h]) => { try { h.load((proj.hooks || {})[k], mapping); } catch (e) { console.error(e); } });
    pass(false, false);
    await new Promise(ok => setTimeout(ok, 0));     // 等联动里同步可完成的部分跑完
    projectReapplyDs(forms, byId(), mapping);
  } finally { window.PROJECT_RESTORING = false; }
}
function remapIds(obj, mapping) {
  if (Array.isArray(obj)) return obj.map(x => remapIds(x, mapping));
  if (obj && typeof obj === "object") {
    const o = {};
    for (const [k, v] of Object.entries(obj)) o[k] = (k === "dataset" && typeof v === "string" && mapping[v]) ? mapping[v] : remapIds(v, mapping);
    return o;
  }
  return obj;
}
async function projectSave() {
  const btn = $("projSave"), msg = $("projMsg");
  busy(btn, msg, tr("正在保存项目…"));
  try {
    const split = typeof pxSplitExamples === "function";      // 内置示例只写用到的引用，不写数据（和“导出项目”页一样）
    const data = await post("/api/project/export", split ? { examples: "ref" } : {});
    const hooks = {}; Object.entries(PROJECT_HOOKS).forEach(([k, h]) => { try { hooks[k] = h.save(); } catch (e) { /* 跳过 */ } });
    const raw = { format: PROJECT_FORMAT, version: 1, app: "SPC 科研控制台", saved: new Date().toISOString(),
                   datasets: data.datasets, forms: captureForms(), hooks, report: REPORT, calls: LAST_CALLS,
                   page: (document.querySelector("section.tab:not(.hidden)") || { id: "tab-home" }).id.slice(4) };
    const proj = split ? pxSplitExamples(raw) : raw;
    const name = `SPC项目_${new Date().toISOString().slice(0, 16).replace(/[:T]/g, "-")}.spcproj.json`;
    const r = await downloadBlob(new Blob([JSON.stringify(proj)], { type: "application/json" }), name, { notice: false });
    btn.disabled = false;
    // 只有真正写进文件（或交给了浏览器下载）才说“已保存”，并写明位置；取消或失败照实说
    const what = `${proj.datasets.length} ${tr("份数据集")}、${REPORT.items.length} ${tr("项报告内容")}`;
    if (r && r.ok) {
      msg.className = "msg ok";
      msg.textContent = (r.mode === "browser" ? tr("项目文件已交给浏览器下载") + `（${name}，${tr("保存位置见浏览器的下载列表")}）`
                                              : tr("已保存项目到") + `：${r.path || name}`) + `；${tr("包含")} ${what}`;
    } else if (r && r.cancelled) {
      msg.className = "msg"; msg.textContent = tr("已取消保存，项目文件没有写入。");
    } else {
      msg.className = "msg err"; msg.textContent = tr("项目文件没有存成") + (r && r.error ? `：${r.error}` : "");
    }
  } catch (e) { fail(btn, msg, e); }
}
async function projectOpen(file) {
  const btn = $("projOpen"), msg = $("projMsg");
  busy(btn, msg, tr("正在打开项目…"));
  try {
    if (file.size > 120 * 1024 * 1024) throw new Error(tr("项目文件超过 120 MB"));
    let proj;
    try { proj = JSON.parse(await file.text()); } catch (e) { throw new Error(tr("这不是 SPC 控制台的项目文件")); }
    if (!proj || proj.format !== PROJECT_FORMAT) throw new Error(tr("这不是 SPC 控制台的项目文件"));
    const r = await post("/api/project/import", { format: proj.format, version: proj.version, datasets: typeof pxAllDatasets === "function" ? pxAllDatasets(proj) : proj.datasets || [] });
    const mapping = r.mapping || {};
    await refreshDatasets();
    await projectRestoreForms(proj, mapping);
    if (proj.report && Array.isArray(proj.report.items)) {
      REPORT = remapIds(proj.report, mapping); repSave(); repInitFields(); repRender();
    }
    Object.entries(proj.calls || {}).forEach(([k, v]) => { LAST_CALLS[k] = remapIds(v, mapping); });
    if (typeof repIndexCalls === "function") repIndexCalls();
    btn.disabled = false; msg.className = r.errors && r.errors.length ? "msg err" : "msg ok";
    msg.textContent = tr("已打开项目") + `：${tr("放回")} ${r.added.length} ${tr("份数据集")}`
      + ((r.reused || []).length ? `（${tr("另有")} ${r.reused.length} ${tr("份内置示例用本机已有的那份")}）` : "")
      + `，${tr("恢复了各页设置（含随机种子）和报告")} ${REPORT.items.length} ${tr("项")}。${tr("在各页点计算按钮即可按原设置重算。")}`
      + (r.errors && r.errors.length ? " " + tr("有的数据集没能放回：") + r.errors.join("；") : "");
  } catch (e) { fail(btn, msg, e); }
}
function repInitFields() {
  $("repTitle").value = REPORT.title || ""; $("repAuthor").value = REPORT.author || ""; $("repSummary").value = REPORT.summary || "";
  $("repBody").value = REPORT.body || "";
  $("repDpi").value = String(REPORT.dpi || 300); $("repWidth").value = REPORT.width || 16; $("repAppendix").checked = REPORT.appendix !== false;
}

repInit();
