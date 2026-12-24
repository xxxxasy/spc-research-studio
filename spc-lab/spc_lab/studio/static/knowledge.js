"use strict";
// 文献知识库：批量上传论文生成知识卡、浏览 / 编辑卡片、“常见做法”汇总、提炼规则、带引用的问答（先本地、再可选问 AI）。
// 用法：页面里放 <div id="knowledgeBox"></div>，调用 knowledgeInit()（找到 #knowledgeBox 时也会自己启动）。
// 依赖 common.js（$、el、post、busy、fail、table）。英文界面文字见文件末尾的 KNOWLEDGE_I18N，由主程序并入 i18n。

let KB_INITED = false, KB_STOP = false, KB_RUNNING = false;
const KB = { cards: [], ids: new Set(), facets: {}, sections: [], current: null, editing: false, lastQuestion: "" };
const KB_MAX_PDF = 40 * 1024 * 1024;
const KB_STATUS = { pending: ["待处理", "gray"], running: ["处理中", "blue"], done: ["完成", ""], failed: ["失败", "amber"] };
const KB_SOURCE = { builtin: "内置", upload: "上传", repro: "复现", manual: "手动", zotero: "Zotero", obsidian: "Obsidian", refs: "文献文件" };

function kbStyle() {
  if ($("knowledge-style")) return;
  const s = el("style", { id: "knowledge-style" });
  s.textContent = `
.kb-tabs{display:flex;gap:6px;flex-wrap:wrap;margin:2px 0 12px}
.kb-tabs button{border-radius:0;padding:5px 14px}
.kb-tabs button.on{background:var(--accent);color:var(--text-on-accent);border-color:transparent}
.kb-hidden{display:none}
.kb-drop{border:2px dashed var(--line);border-radius:0;padding:16px;text-align:center;color:var(--muted);margin-bottom:10px}
.kb-drop.on{border-color:var(--accent);background:var(--surface-hover)}
.kb-row{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin:6px 0}
.kb-row>select,.kb-row>input[type=text]{width:auto;min-width:120px}
.kb-text{width:100%;min-height:110px;font-family:ui-monospace,Menlo,Consolas,monospace;font-size:12px}
.kb-queue td{vertical-align:top}
.kb-err{color:var(--bad);font-size:12px}
.kb-note{color:var(--muted);font-size:12px}
.kb-chip{display:inline-block;font-size:12px;border-radius:0;padding:0 7px;margin:1px 3px 1px 0;background:var(--surface-hover);border:1px solid var(--accent-border);cursor:pointer;white-space:nowrap}
.kb-chip:hover{background:var(--surface-selected)}
.kb-chip.kb-static{cursor:default}
.kb-viewer{border:1px solid var(--line);border-radius:0;padding:12px 14px;margin-top:12px;background:var(--surface-subtle)}
.kb-viewer h3{margin:0 0 4px;font-size:16px}
.kb-viewer h4{margin:12px 0 4px;font-size:14px}
.kb-sec{white-space:pre-wrap;font-size:13px;line-height:1.55}
.kb-meta{font-size:12px;color:var(--muted);margin-bottom:6px;overflow-wrap:anywhere;word-break:break-word}
.kb-viewer h3,.kb-sec{overflow-wrap:anywhere}
#kbViewer.kb-loading>.kb-viewer{opacity:.45}
.kb-stalenote{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.kb-form label{display:block;font-size:12px;color:var(--muted);margin-top:6px}
.kb-form textarea{width:100%;min-height:70px;font-size:13px}
.kb-form .kb-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(180px,1fr));gap:8px}
.kb-facet{margin:10px 0 14px}
.kb-facet h4{margin:0 0 6px;font-size:14px}
.kb-bar{display:grid;grid-template-columns:minmax(120px,220px) 1fr 34px;gap:8px;align-items:center;font-size:12px;margin:3px 0}
.kb-bar .kb-track{background:var(--neutral-bg);border-radius:0;height:12px;position:relative}
.kb-bar .kb-fill{background:var(--accent);border-radius:0;height:12px;opacity:.75}
.kb-bar .kb-ids{grid-column:2 / 4}
.kb-obs li{margin:4px 0;font-size:13px;line-height:1.5}
.kb-rule{border:1px solid var(--line);border-radius:0;padding:8px 10px;margin:8px 0}
.kb-rule .kb-rt{font-weight:600}
.kb-support{display:inline-block;font-size:11px;border-radius:0;padding:0 7px;margin-left:6px;background:var(--info-bg);color:var(--info-text)}
.kb-answer{border-left:3px solid var(--accent);padding:6px 12px;margin:10px 0;background:var(--surface-subtle);font-size:13px;line-height:1.6}
.kb-answer.kb-ai{border-left-color:var(--info);background:var(--info-bg)}
.kb-answer strong{display:block;margin-top:6px}
.kb-answer ul{margin:2px 0 4px;padding-left:18px}
`;
  document.head.append(s);
}

// ---------------------------------------------------------------- 小工具
function kbMsg(m, text, kind) { m.className = "msg" + (kind ? " " + kind : ""); m.textContent = text; }
function kbTag(text, color) { return el("span", { class: "tag" + (color ? " " + color : "") }, text); }
function kbBtn(label, onclick, cls = "btn-small") { const b = el("button", { class: cls }, label); b.onclick = onclick; return b; }
// 保存文件：交给 common.js 的 saveFile（桌面版弹“存储为”，浏览器里下载），返回保存结果，调用处按结果写提示
function kbSaveBlob(blob, name) {
  if (typeof saveFile === "function") return saveFile(blob, name, { notice: false });
  const a = el("a", { href: URL.createObjectURL(blob), download: name });
  document.body.append(a); a.click(); a.remove();
  return Promise.resolve({ ok: true, mode: "browser", name });
}
function kbSaveB64(b64, name, mime) {
  const bin = atob(b64), arr = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) arr[i] = bin.charCodeAt(i);
  return kbSaveBlob(new Blob([arr], { type: mime }), name);
}
// 按保存结果写提示：存成了写 okText 和位置；取消了或没存成照实写，不说“已导出”
function kbSaidSaved(m, r, okText) {
  const txt = typeof saveResultText === "function" ? saveResultText(r) : "";
  if (r && r.ok) { kbMsg(m, okText + (txt ? " " + txt : "")); return true; }
  kbMsg(m, txt || "文件没有存成。", r && r.cancelled ? "" : "err");
  return false;
}
function kbChip(id) {
  const known = KB.ids.has(id);
  const c = el("span", { class: "kb-chip" + (known ? "" : " kb-static"), title: known ? "查看这张卡片" : "" }, id);
  if (known) c.onclick = () => { kbShowTab("cards"); kbOpen(id); };
  return c;
}
// 一段文字：含 $...$ 公式时用本机的 mathtext.js 排版（安全：$ 外面的文字照原样转义，不把卡片文字当 HTML），
// 没有公式或没加载排版器时照原样放文字
function kbText(text) {
  if (typeof MathText !== "undefined" && MathText.hasMath && MathText.hasMath(text)) {
    const sp = el("span", { class: "kb-math", "data-tex": text });
    try { MathText.render(sp, text); return sp; } catch (e) { sp.textContent = text; return sp; }
  }
  return document.createTextNode(text);
}
// 把文字里的 [编号] 换成可点的卡片标签（不用 innerHTML）；其余文字按 kbText 放（公式排版）
function kbInline(text) {
  const span = el("span"), re = /\[([A-Za-z0-9][A-Za-z0-9._\-/]{0,79})\]/g;
  text = String(text ?? "");
  let last = 0, m;
  while ((m = re.exec(text)) !== null) {
    if (m.index > last) span.append(kbText(text.slice(last, m.index)));
    span.append(kbChip(m[1]));
    last = m.index + m[0].length;
  }
  if (last < text.length) span.append(kbText(text.slice(last)));
  return span;
}
// 简单渲染：**标题**、- 列表、普通段落
function kbRender(text, cls) {
  const box = el("div", { class: "kb-answer" + (cls ? " " + cls : "") });
  let ul = null;
  String(text || "").split("\n").forEach(line => {
    const t = line.trim();
    if (!t) { ul = null; return; }
    const h = t.match(/^\*\*(.+)\*\*$/) || t.match(/^#{1,4}\s+(.+)$/);
    if (h) { ul = null; const s = el("strong"); s.append(kbInline(h[1])); box.append(s); return; }
    const li = t.match(/^(?:[-*•]|\d+[.)])\s+(.+)$/);
    if (li) { if (!ul) { ul = el("ul"); box.append(ul); } const x = el("li"); x.append(kbInline(li[1].replace(/\*\*/g, ""))); ul.append(x); return; }
    ul = null;
    const p = el("div"); p.append(kbInline(t.replace(/\*\*/g, ""))); box.append(p);
  });
  return box;
}
function kbShowTab(name) {
  document.querySelectorAll("#knowledgeBox .kb-tabs button").forEach(b => b.classList.toggle("on", b.dataset.kb === name));
  document.querySelectorAll("#knowledgeBox .kb-pane").forEach(p => p.classList.toggle("kb-hidden", p.dataset.kb !== name));
  // 每次切到“知识卡片”都重新读一遍列表和规则状态（提炼规则、保存卡片之后，这里的“还没有提炼规则 / 需要重新提炼”跟着更新）
  if (name === "cards" && typeof kbLoadList === "function") kbLoadList();
}
function kbReadFile(file, asDataUrl) {
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(r.result);
    r.onerror = () => reject(new Error("读取文件失败：" + file.name));
    if (asDataUrl) r.readAsDataURL(file); else r.readAsText(file);
  });
}

// ---------------------------------------------------------------- ① 批量上传
function kbUploadPane() {
  const p = el("div", { class: "panel kb-pane", "data-kb": "upload" });
  p.append(el("h2", {}, "批量上传论文"),
    el("p", { class: "small" }, "一次可选多篇 PDF（每篇 ≤ 40 MB）、文本文件或 BibTeX。控制台先在本机切出摘要、方法、模拟、实证、结论的片段并估计 token，再一篇一篇处理：用你自己的 AI 密钥按模板生成知识卡（同一篇论文只花一次 token），或只按规则提取一张“待补全”的卡片。论文全文不保存；论文里的文字只当作数据，不会被执行。"));
  const drop = el("div", { class: "kb-drop" }, "把文件拖到这里，或用下面的按钮选择");
  const file = el("input", { type: "file", id: "kbFiles", multiple: "", accept: ".pdf,.txt,.md,.bib,.tex" });
  const rules = el("input", { type: "checkbox", id: "kbRulesOnly", style: "width:auto" });
  const rl = el("label", { style: "display:flex;gap:var(--sp2);align-items:center" }); rl.append(rules, document.createTextNode("不用 AI，只用规则"));
  const r1 = el("div", { class: "kb-row" }); r1.append(file, rl);
  const ta = el("textarea", { id: "kbPaste", class: "kb-text", placeholder: "也可以把一篇论文的文字粘贴在这里，或粘贴多条 BibTeX 记录" });
  const r2 = el("div", { class: "kb-row" });
  r2.append(kbBtn("加入队列（文字）", () => kbAddPaste("text")), kbBtn("加入队列（BibTeX）", () => kbAddPaste("bibtex")),
            kbBtn("从研究笔记本导入", kbAddNotebook));
  const r3 = el("div", { class: "kb-row" });
  const start = kbBtn("开始处理", kbRunQueue, "primary"); start.id = "kbStart";
  const stop = kbBtn("停止", () => { KB_STOP = true; }); stop.id = "kbStop"; stop.disabled = true;
  r3.append(start, stop, kbBtn("清除已完成", () => kbQueueEdit("clear_done")), kbBtn("清空队列", () => kbQueueEdit("clear_all")));
  p.append(drop, r1, ta, r2, r3, el("div", { id: "kbQueueSum", class: "kb-note" }), el("div", { id: "kbUpMsg", class: "msg" }),
           el("div", { id: "kbQueue", class: "scroll" }));
  file.onchange = () => { kbAddFiles(Array.from(file.files || [])); file.value = ""; };
  drop.addEventListener("dragover", e => { e.preventDefault(); drop.classList.add("on"); });
  drop.addEventListener("dragleave", () => drop.classList.remove("on"));
  drop.addEventListener("drop", e => { e.preventDefault(); drop.classList.remove("on"); kbAddFiles(Array.from(e.dataTransfer.files || [])); });
  rules.onchange = () => kbQueueEdit("set_ai", { use_ai: !rules.checked });
  return p;
}
function kbUseAi() { const c = $("kbRulesOnly"); return c ? !c.checked : true; }
async function kbAddFiles(files) {
  const m = $("kbUpMsg");
  for (let i = 0; i < files.length; i++) {
    const f = files[i];
    kbMsg(m, `正在读取第 ${i + 1} / ${files.length} 个文件：${f.name}……`);
    try {
      const lower = f.name.toLowerCase(), body = { action: "add", name: f.name, use_ai: kbUseAi() };
      if (lower.endsWith(".pdf")) {
        if (f.size > KB_MAX_PDF) throw new Error(`${f.name} 超过 40 MB`);
        const url = await kbReadFile(f, true);
        body.pdf_base64 = String(url).split(",", 2)[1] || "";
      } else if (lower.endsWith(".bib")) {
        body.bibtex = await kbReadFile(f, false);
      } else {
        body.text = await kbReadFile(f, false);
      }
      const r = await post("/api/knowledge/ingest", body);
      kbRenderQueue(r);
    } catch (e) { kbMsg(m, e.message, "err"); }
  }
  if (files.length) kbMsg(m, `已加入 ${files.length} 个文件。确认每篇的预计 token 后点“开始处理”。`);
}
async function kbAddPaste(kind) {
  const m = $("kbUpMsg"), t = $("kbPaste").value;
  if (!t.trim()) { kbMsg(m, "请先粘贴文字或 BibTeX", "err"); return; }
  try {
    const r = await post("/api/knowledge/ingest", { action: "add", [kind]: t, name: kind === "text" ? "粘贴的文字" : "", use_ai: kbUseAi() });
    $("kbPaste").value = ""; kbRenderQueue(r); kbMsg(m, `已加入 ${r.added.length} 篇。`);
  } catch (e) { kbMsg(m, e.message, "err"); }
}
async function kbAddNotebook() {
  const m = $("kbUpMsg");
  try { const r = await post("/api/knowledge/ingest", { action: "add", from_notebook: true, use_ai: kbUseAi() }); kbRenderQueue(r); kbMsg(m, `已从研究笔记本加入 ${r.added.length} 篇。`); }
  catch (e) { kbMsg(m, e.message, "err"); }
}
async function kbQueueEdit(action, extra = {}) {
  try { kbRenderQueue(await post("/api/knowledge/ingest", { action, ...extra })); }
  catch (e) { kbMsg($("kbUpMsg"), e.message, "err"); }
}
function kbRenderQueue(r) {
  const box = $("kbQueue"); if (!box || !r) return;
  box.innerHTML = "";
  const q = r.queue || [];
  const sum = $("kbQueueSum");
  if (sum) sum.textContent = q.length ? `队列 ${q.length} 篇，待处理 ${r.remaining || 0} 篇` + (r.estimate_total ? `，预计共约 ${r.estimate_total} token（按字数粗估）` : "")
    + (r.ai_ready === false ? "。还没有配置 AI：将只用规则生成“待补全”的卡片。" : "") : "";
  if (!q.length) return;
  const rows = q.slice().reverse().map(it => {
    const st = KB_STATUS[it.status] || [it.status, "gray"];
    const info = el("div");
    if (it.error) info.append(el("div", { class: "kb-err" }, it.error));
    if (it.note) info.append(el("div", { class: "kb-note" }, it.note));
    const ops = el("span");
    if (it.card_id) ops.append(kbBtn("查看卡片", () => { kbShowTab("cards"); kbLoadList().then(() => kbOpen(it.card_id)); }));
    // 文件本身没读出来的（例如坏的 PDF）本机没留原文，重试也没用：不放按钮，说清怎么办
    if (it.status === "failed" && it.can_retry === false) info.append(el("div", { class: "kb-note" }, "请换一份能打开的文件重新上传。"));
    else if (it.status === "failed") ops.append(kbBtn("重试", () => kbQueueEdit("retry", { id: it.id })));
    if (it.status !== "running") ops.append(kbBtn("移除", () => kbQueueEdit("remove", { id: it.id })));
    const est = it.use_ai ? (it.estimate && it.estimate.total ? `约 ${it.estimate.total}` : "—") : "规则";
    return [it.title || it.name, kbTag(st[0], st[1]), est, info, ops];
  });
  box.append(table(["论文", "状态", "预计 token", "说明", "操作"], rows, { left: 4 }));
  box.querySelector("table").classList.add("kb-queue");
}
async function kbRunQueue() {
  if (KB_RUNNING) return;
  KB_RUNNING = true; KB_STOP = false;
  const m = $("kbUpMsg"), start = $("kbStart"), stop = $("kbStop");
  start.disabled = true; stop.disabled = false;
  let done = 0, failed = 0;
  try {
    for (;;) {
      if (KB_STOP) { kbMsg(m, `已停止：完成 ${done} 篇，失败 ${failed} 篇。`); break; }
      kbMsg(m, `正在处理……已完成 ${done} 篇`);
      const r = await post("/api/knowledge/ingest", { action: "run", rules_only: !kbUseAi() });
      kbRenderQueue({ ...r, ai_ready: undefined });
      if (!r.item) { kbMsg(m, `处理完毕：完成 ${done} 篇，失败 ${failed} 篇。` + (done ? "卡片已加入列表；记得点“提炼规则”更新规则。" : "")); break; }
      if (r.item.status === "done") done++; else failed++;
    }
  } catch (e) { kbMsg(m, e.message, "err"); }
  KB_RUNNING = false; start.disabled = false; stop.disabled = true;
  kbLoadList();
}

// ---------------------------------------------------------------- ② 卡片
function kbCardsPane() {
  const p = el("div", { class: "panel kb-pane kb-hidden", "data-kb": "cards", "data-open": "" });
  p.append(el("h2", {}, "知识卡片"));
  const r = el("div", { class: "kb-row" });
  const mk = (id, first) => { const s = el("select", { id }); s.append(el("option", { value: "" }, first)); s.onchange = kbRenderList; return s; };
  const q = el("input", { type: "text", id: "kbQ", placeholder: "搜索题目、编号、作者、主题" }); q.oninput = kbRenderList;
  r.append(mk("kbFChart", "全部控制图"), mk("kbFType", "全部数据类型"), mk("kbFYear", "全部年份"), mk("kbFSource", "全部来源"), q,
           kbBtn("新建卡片", () => kbEdit(null)), kbBtn("导出我的卡片（zip）", kbExport));
  p.append(r, el("div", { id: "kbListInfo", class: "kb-note" }), el("div", { id: "kbList", class: "scroll" }),
           el("div", { id: "kbCardMsg", class: "msg" }), el("div", { id: "kbViewer" }));
  return p;
}
// 页顶的图版：年份和用到的控制图；点一篇打开卡片，点一类筛选
function kbPlate() {
  if (typeof PagePlates === "undefined") return;
  PagePlates.knowledge($("knowledgeBox"), KB.cards, {
    open: id => { kbShowTab("cards"); kbOpen(id); const v = $("kbViewer"); if (v) v.scrollIntoView({ behavior: "smooth", block: "nearest" }); },
    filter: key => { kbShowTab("cards"); const s = $("kbFChart"); if (s) { s.value = key; kbRenderList(); s.closest(".panel").scrollIntoView({ behavior: "smooth", block: "start" }); } } });
}
if (typeof document !== "undefined" && document.addEventListener) document.addEventListener("langchange", () => { if ($("kbPlate")) kbPlate(); });
async function kbLoadList() {
  try {
    const r = await post("/api/knowledge/list", {});
    KB.cards = r.cards; KB.ids = new Set(r.cards.map(c => c.id)); KB.facets = r.facets; KB.sections = r.sections;
    // 卡片列表变了（导入、处理队列、在别处改过）：汇总和规则标旧；后端说规则已过期时，规则也标旧
    const sig = JSON.stringify(r.cards.map(c => [c.id, !!c.excluded, c.status || "", c.title || "", c.year || "", c.data_type || "", c.charts || []]));
    if (KB.cardSig !== undefined && KB.cardSig !== sig) kbDerivedStale("卡片列表有变动", null, true);
    else if (r.distilled && r.distilled.stale) kbDerivedStale("卡片有变动，规则需要重新提炼", "kbDistOut", true);
    KB.cardSig = sig;
    const fill = (id, items) => {
      const s = $(id); if (!s) return; const v = s.value;
      while (s.options.length > 1) s.remove(1);
      items.forEach(([val, label]) => s.append(el("option", { value: String(val) }, label)));
      s.value = v;
    };
    fill("kbFChart", r.facets.charts.map(c => [c.key, c.label]));
    fill("kbFType", r.facets.data_types.map(c => [c.key, c.label]));
    fill("kbFYear", r.facets.years.map(y => [y, String(y)]));
    fill("kbFSource", r.facets.sources.map(s => [s, KB_SOURCE[s] || s]));
    const info = $("kbListInfo");
    // 一整句里带数字，界面词典对不上：中英文各拼一份
    const en = typeof LANG !== "undefined" && LANG === "en";
    if (info) info.textContent = en
      ? `${r.total} cards: ${r.n_builtin} built-in, ${r.n_user} yours (stored in ${r.user_dir}).`
        + (r.n_excluded ? ` ${r.n_excluded} marked test / excluded, left out of summaries and rules.` : "")
        + (r.builtin_dir_found ? "" : " The built-in card folder of the repository was not found.")
        + (r.distilled && r.distilled.built ? (r.distilled.stale ? " Cards changed: distil the rules again." : "") : " No rules distilled yet.")
      : `共 ${r.total} 张卡片：内置 ${r.n_builtin} 张、你的 ${r.n_user} 张（存放在 ${r.user_dir}）。`
        + (r.n_excluded ? `其中 ${r.n_excluded} 张标为“测试/排除”，不参与汇总和规则。` : "")
        + (r.builtin_dir_found ? "" : "没找到仓库里的内置卡片文件夹。")
        + (r.distilled && r.distilled.built ? (r.distilled.stale ? " 卡片有变动，规则需要重新提炼。" : "") : " 还没有提炼规则。");
    kbRenderList(); kbPlate();
  } catch (e) { const m = $("kbCardMsg"); if (m) kbMsg(m, e.message, "err"); }
}
function kbRenderList() {
  const box = $("kbList"); if (!box) return;
  const fc = $("kbFChart").value, ft = $("kbFType").value, fy = $("kbFYear").value, fs = $("kbFSource").value;
  const q = ($("kbQ").value || "").trim().toLowerCase();
  const list = KB.cards.filter(c => (!fc || c.charts.includes(fc)) && (!ft || c.data_type === ft) && (!fy || String(c.year) === fy)
    && (!fs || c.source === fs) && (!q || (c.title + " " + c.id + " " + c.authors + " " + c.topics.join(" ")).toLowerCase().includes(q)));
  box.innerHTML = "";
  // 已打开的卡片不在新的筛选结果里：收起它的详情并说明，免得看着上一张卡片以为是筛选出来的
  const v = $("kbViewer");
  if (v) v.querySelectorAll(".kb-offfilter").forEach(n => n.remove());
  if (KB.current && KB.current.card && !list.some(c => c.id === KB.current.card.id) && v) {
    const id = KB.current.card.id;
    if (v.querySelector(".kb-form")) {   // 正在编辑：不收起（免得丢掉没保存的修改），只在上面说明
      v.prepend(el("p", { class: "kb-note kb-offfilter" }, `正在编辑的卡片 ${id} 不在当前筛选结果里。`));
    } else {
      KB.current = null; v.innerHTML = "";
      v.append(el("p", { class: "kb-note kb-offfilter" }, `之前打开的卡片 ${id} 不在当前筛选结果里，已收起它的详情。`));
    }
  }
  if (!list.length) { box.append(el("p", { class: "small" }, "没有符合条件的卡片。")); return; }
  const rows = list.map(c => {
    const src = el("span"); src.append(kbTag(KB_SOURCE[c.source] || c.source, c.builtin ? "gray" : "blue"));
    if (c.status) src.append(document.createTextNode(" "), kbTag(c.status, c.status === "待补全" ? "amber" : "purple"));
    // 标为“测试 / 排除”的卡片：列表里照常显示，但不进汇总、规则、先验和问答
    if (c.excluded) { const t = kbTag("测试/排除", "amber"); t.title = "不进汇总、提炼的规则、元学习器先验和问答" + (c.excluded_note ? `（${c.excluded_note}）` : ""); src.append(document.createTextNode(" "), t); }
    return [kbChip(c.id), c.year || "—", c.title, c.data_type_label, c.chart_labels.join("、") || "—", src];
  });
  box.append(table(["编号", "年份", "题目", "数据类型", "控制图 / 方法", "来源"], rows, { left: 6 }));
}
// 打开卡片：请求期间在查看器上写“正在打开 xx”并把上一张变灰；没打开时清掉上一张的详情，写明哪张没打开，
// 免得看着上一张卡片以为打开成功了
async function kbOpen(id) {
  const v = $("kbViewer"), m = $("kbCardMsg"); if (!v) return;
  const prev = KB.current && KB.current.card ? KB.current.card.id : "";
  const seq = (KB.openSeq = (KB.openSeq || 0) + 1);
  v.querySelectorAll(".kb-opening").forEach(n => n.remove());
  v.classList.add("kb-loading");
  v.prepend(el("p", { class: "kb-note kb-opening", role: "status" }, `正在打开卡片 ${id}……`));
  try {
    const r = await post("/api/knowledge/get", { id });
    if (seq !== KB.openSeq) return;   // 期间又点了别的卡片：以最后一次为准
    KB.current = r; KB.editing = false;
    v.classList.remove("kb-loading");
    kbRenderViewer();
    if (m && m.classList.contains("err")) kbMsg(m, "");
    v.scrollIntoView && v.scrollIntoView({ behavior: "smooth", block: "start" });
  } catch (e) {
    if (seq !== KB.openSeq) return;
    v.classList.remove("kb-loading");
    if (v.querySelector(".kb-form")) {   // 正在编辑：不丢掉没保存的修改，只说明没打开
      v.querySelectorAll(".kb-opening").forEach(n => n.remove());
      v.prepend(el("p", { class: "msg err kb-openfail" }, `没打开卡片 ${id}：${e.message}。下面仍是正在编辑的卡片。`));
    } else {
      KB.current = null; v.innerHTML = "";
      v.append(el("p", { class: "msg err kb-openfail" }, `没打开卡片 ${id}：${e.message}` + (prev && prev !== id ? `（之前打开的卡片 ${prev} 已收起）` : "")));
    }
    kbMsg(m, `没打开卡片 ${id}：${e.message}`, "err");
  }
}
function kbRenderViewer() {
  const v = $("kbViewer"); v.innerHTML = "";
  const r = KB.current; if (!r) return;
  const c = r.card, f = c.features || {};
  const box = el("div", { class: "kb-viewer" });
  const h3 = el("h3"); h3.append(kbText(String(c.title || ""))); box.append(h3);
  box.append(el("div", { class: "kb-meta" }, [c.id, c.authors, c.year, c.venue, c.doi ? "DOI " + c.doi : "", (KB_SOURCE[c.source] || c.source) + (c.source_detail ? `（${c.source_detail}）` : ""), c.status].filter(Boolean).join(" · ")));
  const tags = el("div", { class: "kb-row" });
  [["数据", f.data_type], ["维度", f.dimension], ["自相关", { yes: "有", no: "假设独立" }[f.autocorrelation]], ["ARL₀", (f.arl0 || []).join("、")],
   ["数据集", (f.datasets || []).join("、")]].forEach(([k, val]) => { if (val) tags.append(kbTag(`${k}：${val}`, "gray")); });
  (c.chart_labels || []).forEach(l => tags.append(kbTag(l)));
  box.append(tags);
  if (r.note) box.append(el("div", { class: "kb-note" }, r.note));
  if (c.excluded) box.append(el("div", { class: "kb-note kb-excluded" }, "这张卡片标为“测试/排除”：不进汇总、提炼的规则、元学习器先验和问答。卡片内容没有改动。"));
  const fr = c.front || {}, back = el("div", { class: "kb-row" });
  // 回到 Zotero / Obsidian 的链接：只认本程序生成的两种格式
  if (typeof fr.zotero_url === "string" && /^zotero:\/\/select\//.test(fr.zotero_url)) back.append(el("a", { href: fr.zotero_url }, "在 Zotero 里打开"));
  if (typeof fr.obsidian_url === "string" && /^obsidian:\/\/open\?/.test(fr.obsidian_url)) back.append(el("a", { href: fr.obsidian_url }, "在 Obsidian 里打开原笔记"));
  if ((c.related || []).length) {
    back.append(el("span", { class: "kb-note" }, "相关卡片："));
    c.related.forEach(x => { const ch = kbChip(x.id); ch.textContent = x.title || x.id; ch.title = x.id; back.append(ch); });
  }
  if (back.children.length) box.append(back);
  // 公式按排版显示；“查看源码”切换成卡片里的原文（LaTeX 源码），卡片内容本身不改
  const secs = [];
  Object.entries(c.sections || {}).forEach(([h, t]) => {
    box.append(el("h4", {}, h));
    const d = el("div", { class: "kb-sec" }); d.append(kbInline(t || "")); box.append(d);
    const raw = el("div", { class: "kb-sec kb-src hidden" }, t || ""); box.append(raw);
    secs.push([d, raw]);
  });
  const ops = el("div", { class: "kb-row" });
  if (Object.values(c.sections || {}).some(t => /\$|\\[A-Za-z]/.test(t || ""))) {
    const src = kbBtn("查看源码", () => {
      const on = src.textContent === "查看源码";
      secs.forEach(([d, raw]) => { d.classList.toggle("hidden", on); raw.classList.toggle("hidden", !on); });
      src.textContent = on ? "显示排版" : "查看源码";
    });
    ops.append(src);
  }
  ops.append(kbBtn("编辑", () => kbEdit(r)), kbBtn("复制 Markdown", () => { if (navigator.clipboard) navigator.clipboard.writeText(r.markdown); }));
  if (!c.builtin) ops.append(kbBtn(c.overrides_builtin ? "删除我的修改（恢复内置）" : "删除", () => kbDelete(c.id)));
  ops.append(kbBtn(c.excluded ? "取消“测试/排除”" : "标为测试/排除", () => kbSetExcluded(c.id, !c.excluded)));
  ops.append(kbBtn("关闭", () => { KB.current = null; v.innerHTML = ""; }));
  box.append(ops);
  v.append(box);
}
function kbEdit(r) {
  const v = $("kbViewer"); v.innerHTML = "";
  const c = r ? r.card : { id: "", title: "", authors: "", year: "", venue: "", doi: "", arxiv: "", sections: {} };
  const box = el("div", { class: "kb-viewer kb-form" });
  box.append(el("h3", {}, r ? "编辑卡片" : "新建卡片"));
  if (r && c.builtin) box.append(el("div", { class: "kb-note" }, "这是内置卡片：保存后会在你的卡片文件夹里存一份修改版（同编号覆盖显示），仓库里的原卡片不变。"));
  const g = el("div", { class: "kb-grid" }), inputs = {};
  [["id", "编号（arXiv 号、DOI 或 作者年份-关键词）"], ["title", "题目"], ["authors", "作者"], ["year", "年份"], ["venue", "期刊 / 会议"], ["doi", "DOI"], ["arxiv", "arXiv 编号"]]
    .forEach(([k, label]) => { const d = el("div"); const i = el("input", { type: "text", value: c[k] == null ? "" : String(c[k]) }); if (k === "id" && r) i.readOnly = true; inputs[k] = i; d.append(el("label", {}, label), i); g.append(d); });
  box.append(g);
  const secs = {}, order = Array.from(new Set([...Object.keys(c.sections || {}), ...(KB.sections || [])]));
  order.forEach(h => { const ta = el("textarea"); ta.value = (c.sections || {})[h] || ""; secs[h] = ta; box.append(labelFor(h, ta), ta); });
  const msg = el("div", { class: "msg" });
  const save = kbBtn("保存", async () => {
    const card = {}; Object.entries(inputs).forEach(([k, i]) => { card[k] = i.value.trim(); });
    card.sections = {}; Object.entries(secs).forEach(([h, ta]) => { if (ta.value.trim()) card.sections[h] = ta.value; });
    busy(save, msg, "正在保存……");
    try { const res = await post("/api/knowledge/save", { card }); save.disabled = false; kbMsg(msg, "已保存。"); kbDerivedStale(`卡片 ${res.saved || card.id} 改过了`); await kbLoadList(); kbOpen(res.saved); }
    catch (e) { fail(save, msg, e); }
  }, "primary");
  const ops = el("div", { class: "kb-row" }); ops.append(save, kbBtn("取消", () => (r ? kbRenderViewer() : (v.innerHTML = ""))));
  box.append(ops, msg);
  v.append(box);
}
// 标为“测试 / 排除”（旁挂文件记录，不改卡片内容）；之后规则会提示需要重新提炼
async function kbSetExcluded(id, on) {
  const m = $("kbCardMsg");
  try {
    const r = await post("/api/knowledge/exclude", { id, excluded: on });
    if (KB.current && KB.current.card && KB.current.card.id === id) { KB.current.card.excluded = r.excluded; kbRenderViewer(); }
    if (m) kbMsg(m, r.excluded ? `已把 ${id} 标为“测试/排除”：不再参与汇总、规则、先验和问答（规则需要重新提炼）。` : `已取消 ${id} 的“测试/排除”标记。`);
    kbDerivedStale(r.excluded ? `卡片 ${id} 标为“测试/排除”了` : `卡片 ${id} 取消了“测试/排除”`);
    kbLoadList();
  } catch (e) { if (m) kbMsg(m, e.message, "err"); }
}
async function kbDelete(id) {
  if (!window.confirm(`删除卡片 ${id}？`)) return;
  try { await post("/api/knowledge/delete", { id }); KB.current = null; $("kbViewer").innerHTML = ""; kbDerivedStale(`删除了卡片 ${id}`); kbLoadList(); }
  catch (e) { kbMsg($("kbCardMsg"), e.message, "err"); }
}
async function kbExport() {
  try {
    const r = await post("/api/knowledge/export", {});
    kbSaidSaved($("kbCardMsg"), await kbSaveB64(r.base64, r.name, "application/zip"), `已导出 ${r.count} 张卡片和 index.md。`);
  }
  catch (e) { kbMsg($("kbCardMsg"), e.message, "err"); }
}

// ---------------------------------------------------------------- 卡片变了：“常见做法”“提炼规则”和本地问答的结果标旧
// 汇总和规则是按变动前的卡片算的：结果变灰，上面写明原因，并给一个重算按钮；重新汇总 / 提炼后去掉
const KB_DERIVED = [["kbPatOut", "汇总", () => kbPatterns()], ["kbDistOut", "提炼规则", () => kbDistill(true)]];
function kbDerivedStale(why, only, soft) {
  KB_DERIVED.forEach(([id, label, rerun]) => {
    if (only && only !== id) return;
    const o = $(id); if (!o || !o.children.length) return;   // 还没算过：没有可标的
    o.classList.add("rs-stale");
    let n = o.firstElementChild && o.firstElementChild.classList.contains("kb-stalenote") ? o.firstElementChild : null;
    if (n && soft) return;   // 已经标过（写着更具体的原因）：不换成笼统的说法
    if (!n) { n = el("div", { class: "uxstale kb-stalenote", role: "status" }); o.prepend(n); }
    n.textContent = "";
    n.append(el("span", {}, `旧结果：${why || "卡片有变动"}，下面是变动前的${label === "汇总" ? "汇总" : "规则"}。`), kbBtn(label === "汇总" ? "重新汇总" : "重新提炼", rerun));
  });
  if (!only && typeof ResultState !== "undefined") ResultState.stale("kbAskOut");
}
function kbDerivedFresh(out) { out.classList.remove("rs-stale"); }

// ---------------------------------------------------------------- ③ 常见做法
function kbPatternsPane() {
  const p = el("div", { class: "panel kb-pane kb-hidden", "data-kb": "patterns" });
  p.append(el("h2", {}, "常见做法"),
    el("p", { class: "small" }, "跨全部卡片统计：常用的控制图、ARL₀ 目标、偏移网格、重复次数、故障类型、数据集、第一阶段处理和对比方法，每一项都列出出自哪几张卡片。只在本机计算，不花 token。"));
  const b = kbBtn("汇总", kbPatterns, "primary"); b.id = "kbPatBtn";
  p.append(b, el("div", { id: "kbPatMsg", class: "msg" }), el("div", { id: "kbPatOut" }));
  return p;
}
async function kbPatterns() {
  const b = $("kbPatBtn"), m = $("kbPatMsg"), out = $("kbPatOut");
  busy(b, m, "正在汇总……");
  try {
    const r = await post("/api/knowledge/patterns", {});
    b.disabled = false; kbMsg(m, `共 ${r.n_cards} 张卡片。`);
    out.innerHTML = ""; kbDerivedFresh(out);
    if (r.observations && r.observations.length) {
      out.append(el("h3", {}, "跨论文观察"));
      const ul = el("ol", { class: "kb-obs" });
      r.observations.forEach(o => { const li = el("li"); li.append(kbInline(zhEnObj(o))); ul.append(li); });
      out.append(ul);
    }
    if (r.stats && r.stats.replications) {
      const s = r.stats.replications;
      out.append(el("p", { class: "small" }, `写明重复次数的 ${s.n} 篇：中位数 ${s.median}，范围 ${s.min}–${s.max}。`));
    }
    Object.entries(r.facets).forEach(([key, fct]) => {
      const items = fct.items.filter(it => it.value !== "unknown").slice(0, 10);
      if (!items.length) return;
      const box = el("div", { class: "kb-facet" }); box.append(el("h4", {}, fct.label));
      const max = Math.max(...items.map(it => it.count));
      items.forEach(it => {
        const row = el("div", { class: "kb-bar" }), track = el("div", { class: "kb-track" });
        track.append(el("div", { class: "kb-fill", style: `width:${Math.round(100 * it.count / Math.max(max, 1))}%` }));
        const ids = el("div", { class: "kb-ids" }); it.cards.forEach(id => ids.append(kbChip(id)));
        row.append(el("span", {}, it.label), track, el("span", {}, String(it.count)), ids);
        box.append(row);
      });
      out.append(box);
    });
  } catch (e) { fail(b, m, e); }
}

// ---------------------------------------------------------------- ④ 提炼规则
function kbDistillPane() {
  const p = el("div", { class: "panel kb-pane kb-hidden", "data-kb": "distill" });
  p.append(el("h2", {}, "提炼规则"),
    el("p", { class: "small" }, "把卡片里的共同做法提炼成规则（至少 2 篇论文支持才出一条），以及给本机元学习器用的“文献先验”表。平时给建议、回答问题都直接用这些结果，不花 token。卡片有变动后重新提炼。"));
  const b = kbBtn("提炼规则", () => kbDistill(true), "primary"); b.id = "kbDistBtn";
  p.append(b, el("div", { id: "kbDistMsg", class: "msg" }), el("div", { id: "kbDistOut" }));
  return p;
}
async function kbDistill(rebuild) {
  const b = $("kbDistBtn"), m = $("kbDistMsg"), out = $("kbDistOut");
  busy(b, m, "正在提炼……");
  try {
    const r = await post("/api/knowledge/distill", { rebuild });
    b.disabled = false;
    kbMsg(m, `${r.built} 用 ${r.card_ids.length} 张卡片提炼出 ${r.rules.length} 条规则、${r.meta_table.length} 条文献先验（保存在 ${r.path}）。`);
    kbLoadList();   // 卡片页上的“规则状态”跟着更新
    out.innerHTML = ""; kbDerivedFresh(out);
    if (!r.rules.length) out.append(el("p", { class: "small" }, "卡片还太少：没有任何做法得到 2 篇以上论文的支持。"));
    r.rules.forEach(rule => {
      const d = el("div", { class: "kb-rule" }), t = el("div", { class: "kb-rt" });
      t.append(document.createTextNode(((UI_EN() && rule.en) || rule.zh).title), el("span", { class: "kb-support" }, `${rule.support} 篇支持`));
      const cites = el("div"); rule.cites.forEach(id => cites.append(kbChip(id)));
      // 规则列了几个取值时，分别写出每个取值有几篇（“3 篇支持”是支持标题这句话的卡片数）
      const vs = Object.entries(rule.value_support || {});
      const per = vs.length > 1 ? el("div", { class: "kb-note" }, "各取值的支持：" + vs.map(([k, ids]) => `${k}：${ids.length} 篇`).join("；")) : null;
      d.append(t, el("div", { class: "kb-note" }, `适用：${rule.condition_name} · 类别：${rule.category}`), el("div", { class: "small" }, ((UI_EN() && rule.en) || rule.zh).action),
               el("div", { class: "kb-note" }, tr("理由：") + ((UI_EN() && rule.en) || rule.zh).why));
      if (per) d.append(per);
      d.append(cites);
      out.append(d);
    });
    if (r.meta_table.length) {
      out.append(el("h3", {}, "文献先验（给元学习器）"));
      out.append(table(["卡片", "数据类型", "维度", "自相关", "推荐的图"],
        r.meta_table.map(row => [kbChip(row.card_id), row.data_type, row.dimension || "—", { yes: "有", no: "无" }[row.autocorrelation] || "—", row.charts.join("、")]), { left: 5 }));
    }
  } catch (e) { fail(b, m, e); }
}

// ---------------------------------------------------------------- ⑤ 问答
function kbAskPane() {
  const p = el("div", { class: "panel kb-pane kb-hidden", "data-kb": "ask" });
  p.append(el("h2", {}, "问知识库"),
    el("p", { class: "small" }, "先用卡片统计和提炼出的规则在本机回答（不花 token），每条结论注明出自哪张卡片。需要时再点“问 AI”：只发送你的问题和最相关的几张卡片摘要（每张 ≤ 600 字），发送前显示预计 token；同样的问题不重复花钱。"),
    el("p", { class: "small kb-boundary" }, "本地回答只按关键词和卡片特征检索：能回答卡片里写到的研究设计问题（对比方法、ARL₀、偏移和故障、重复次数、数据集、第一阶段、评价指标），不理解一般对话；问题和卡片对不上时会直说“没有能回答的内容”。"));
  const ta = el("textarea", { id: "kbQuestion", class: "kb-text", style: "min-height:60px", placeholder: "例如：多元自相关数据，我该和哪些方法比较、ARL₀ 怎么设？" });
  const r = el("div", { class: "kb-row" });
  const b1 = el("button", { class: "primary", id: "kbAskBtn" }, "本地回答"); b1.onclick = kbAskLocal;
  const b2 = kbBtn("问 AI", kbAskEstimate); b2.id = "kbAskAiBtn"; b2.disabled = true;
  r.append(b1, b2);
  p.append(ta, r, el("div", { id: "kbAskMsg", class: "msg" }), el("div", { id: "kbAskOut" }), el("div", { id: "kbAskAi" }));
  // 问题改了：下面的回答是旧问题的（resultstate.js 标“旧结果”）；“问 AI”也先不可点，免得把旧问题发出去
  ta.addEventListener("input", () => { if (ta.value.trim() !== (KB.lastQuestion || "")) { const a = $("kbAskAiBtn"); if (a) a.disabled = true; } });
  return p;
}
async function kbAskLocal() {
  const b = $("kbAskBtn"), m = $("kbAskMsg"), out = $("kbAskOut"), q = $("kbQuestion").value.trim();
  if (!q) { kbMsg(m, "请输入问题", "err"); return; }
  busy(b, m, "正在查卡片……");
  try {
    const r = await post("/api/knowledge/ask", { question: q, mode: "local" });
    b.disabled = false; kbMsg(m, "本地回答（没有花 token）：");
    KB.lastQuestion = q;
    out.innerHTML = ""; $("kbAskAi").innerHTML = "";
    const res = el("div", { class: "rs-result" }); out.append(res);
    res.append(kbRender(r.local.text));
    if (r.cards.length) {
      const rel = el("div", { class: "kb-row" }); rel.append(el("span", { class: "kb-note" }, "最相关的卡片："));
      r.cards.forEach(c => rel.append(kbChip(c.id)));
      res.append(rel);
    }
    $("kbAskAiBtn").disabled = false;
  } catch (e) { fail(b, m, e); }
}
async function kbAskEstimate() {
  const b = $("kbAskAiBtn"), box = $("kbAskAi"), m = $("kbAskMsg"), q = KB.lastQuestion || $("kbQuestion").value.trim();
  if (!q) return;
  busy(b, m, "正在估计 token……");
  try {
    const r = await post("/api/knowledge/ask", { question: q, mode: "estimate" });
    b.disabled = false; kbMsg(m, "");
    box.innerHTML = "";
    const e = r.estimate;
    const d = el("div", { class: "kb-viewer" });
    d.append(el("div", { class: "small" }, `将发送问题和 ${e.cards.length} 张卡片摘要，预计约 ${e.input} 个输入 token、${e.output} 个输出 token（按字数粗估，实际以 AI 服务计费为准）。`));
    const ids = el("div"); e.cards.forEach(id => ids.append(kbChip(id))); d.append(ids);
    if (!r.ai_ready) d.append(el("div", { class: "kb-err" }, "还没有配置 AI：请先在“AI 助手”页填写你自己的 API 密钥和模型名。"));
    const go = kbBtn("确认发送", () => kbAskAi(q, go), "primary"); go.disabled = !r.ai_ready;
    d.append(el("div", { class: "kb-row" }), go, kbBtn("取消", () => { box.innerHTML = ""; }));
    box.append(d);
  } catch (e) { fail(b, m, e); }
}
async function kbAskAi(q, btn) {
  const box = $("kbAskAi"), m = $("kbAskMsg");
  busy(btn, m, "正在问 AI……");
  try {
    const r = await post("/api/knowledge/ask", { question: q, mode: "ai" });
    kbMsg(m, r.ai.used_cache ? "AI 回答（来自缓存，没有再花 token）：" : "AI 回答：");
    box.innerHTML = "";
    box.append(kbRender(r.ai.text, "kb-ai"));
    if (r.ai.removed_citations && r.ai.removed_citations.length)
      box.append(el("div", { class: "kb-note" }, `已去掉 ${r.ai.removed_citations.length} 处指向知识库里不存在的卡片的引用：${r.ai.removed_citations.join("、")}`));
  } catch (e) { fail(btn, m, e); }
}

// ---------------------------------------------------------------- 入口
function knowledgeInit() {
  const box = $("knowledgeBox");
  if (!box || KB_INITED) return;
  KB_INITED = true;
  kbStyle();
  box.innerHTML = "";
  const tabs = el("div", { class: "kb-tabs" });
  [["upload", "批量上传"], ["cards", "知识卡片"], ["patterns", "常见做法"], ["distill", "提炼规则"], ["ask", "问知识库"]].forEach(([k, label]) => {
    const b = el("button", { "data-kb": k }, label);
    b.onclick = () => kbShowTab(k);
    tabs.append(b);
  });
  box.append(tabs);
  if (typeof kbSyncPanel === "function") box.append(kbSyncPanel());   // refimport.js：Zotero / Obsidian / 文献文件
  box.append(kbUploadPane(), kbCardsPane(), kbPatternsPane(), kbDistillPane(), kbAskPane());
  kbShowTab("upload");
  kbLoadList();
  post("/api/knowledge/ingest", { action: "list" }).then(kbRenderQueue).catch(() => {});
}
if (typeof window !== "undefined") window.knowledgeInit = knowledgeInit;

(function knowledgeAuto() {
  if (typeof document === "undefined") return;
  const auto = () => { if (!KB_INITED && document.getElementById("knowledgeBox")) knowledgeInit(); };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", auto); else auto();
  document.addEventListener("pageshown", e => { if (e.detail && e.detail.name === "knowledge") auto(); });
})();

// 英文界面文字（主程序并入 i18n.js 的 I18N_DICT；这里不直接修改 i18n.js）
const KNOWLEDGE_I18N = {
  "文献知识库": "Literature knowledge base",
  "批量上传": "Bulk upload", "知识卡片": "Knowledge cards", "常见做法": "Common practice", "提炼规则": "Distil rules", "问知识库": "Ask the knowledge base",
  "批量上传论文": "Bulk-upload papers",
  "一次可选多篇 PDF（每篇 ≤ 40 MB）、文本文件或 BibTeX。控制台先在本机切出摘要、方法、模拟、实证、结论的片段并估计 token，再一篇一篇处理：用你自己的 AI 密钥按模板生成知识卡（同一篇论文只花一次 token），或只按规则提取一张“待补全”的卡片。论文全文不保存；论文里的文字只当作数据，不会被执行。":
    "Pick several PDFs (≤ 40 MB each), text files or BibTeX at once. The console first cuts abstract, method, simulation, empirical and conclusion snippets locally and estimates tokens, then processes papers one by one: your own AI key fills the card template (tokens are spent once per paper), or rules extract a partial card marked “to complete”. Full texts are not stored; paper text is treated as data and never executed.",
  "把文件拖到这里，或用下面的按钮选择": "Drop files here, or choose them with the button below",
  "不用 AI，只用规则": "No AI, rules only",
  "也可以把一篇论文的文字粘贴在这里，或粘贴多条 BibTeX 记录": "You can also paste a paper's text here, or several BibTeX records",
  "加入队列（文字）": "Queue (text)", "加入队列（BibTeX）": "Queue (BibTeX)", "从研究笔记本导入": "Import from research notebook",
  "开始处理": "Start", "停止": "Stop", "清除已完成": "Clear finished", "清空队列": "Clear queue",
  "论文": "Paper", "状态": "Status", "预计 token": "Est. tokens", "说明": "Notes", "操作": "Actions",
  "待处理": "Pending", "处理中": "Running", "完成": "Done", "失败": "Failed", "规则": "rules",
  "查看卡片": "View card", "重试": "Retry", "移除": "Remove",
  "全部控制图": "All charts", "全部数据类型": "All data types", "全部年份": "All years", "全部来源": "All sources",
  "搜索题目、编号、作者、主题": "Search title, id, authors, topics", "新建卡片": "New card", "导出我的卡片（zip）": "Export my cards (zip)",
  "编号": "Id", "年份": "Year", "题目": "Title", "数据类型": "Data type", "控制图 / 方法": "Charts / methods", "来源": "Source",
  "内置": "Built-in", "上传": "Uploaded", "复现": "Reproduction", "手动": "Manual", "待补全": "To complete",
  "没有符合条件的卡片。": "No cards match.", "编辑": "Edit", "复制 Markdown": "Copy Markdown", "删除": "Delete",
  "删除我的修改（恢复内置）": "Delete my edits (restore built-in)", "关闭": "Close", "编辑卡片": "Edit card", "保存": "Save", "取消": "Cancel",
  "编号（arXiv 号、DOI 或 作者年份-关键词）": "Id (arXiv id, DOI or author-year-keyword)", "作者": "Authors", "期刊 / 会议": "Venue",
  "arXiv 编号": "arXiv id", "已保存。": "Saved.", "查看这张卡片": "View this card",
  "这是内置卡片：保存后会在你的卡片文件夹里存一份修改版（同编号覆盖显示），仓库里的原卡片不变。":
    "This is a built-in card: saving stores an edited copy in your card folder (shown instead of the original); the repository card is unchanged.",
  "数据结构": "Data structure", "研究问题": "Research problem", "创新点": "Contribution", "方法与统计量设计": "Method and statistic",
  "控制限": "Control limits", "模拟设计": "Simulation design", "实证设计": "Empirical design", "实验设计思路": "Experimental design",
  "巧思与可借鉴之处": "Clever ideas worth borrowing", "局限性": "Limitations", "可复用做法": "Reusable patterns", "复现要点": "Reproduction notes",
  "与本控制台的关系": "Relation to this console",
  "跨全部卡片统计：常用的控制图、ARL₀ 目标、偏移网格、重复次数、故障类型、数据集、第一阶段处理和对比方法，每一项都列出出自哪几张卡片。只在本机计算，不花 token。":
    "Counts across all cards: charts, ARL₀ targets, shift grids, replications, fault types, datasets, Phase I handling and baselines, each with the cards it comes from. Computed locally; no tokens.",
  "汇总": "Summarise", "跨论文观察": "Cross-paper observations",
  "把卡片里的共同做法提炼成规则（至少 2 篇论文支持才出一条），以及给本机元学习器用的“文献先验”表。平时给建议、回答问题都直接用这些结果，不花 token。卡片有变动后重新提炼。":
    "Turns practices shared by the cards into rules (each needs support from at least 2 papers) and a literature-prior table for the local meta-learner. Advice and answers then use these without tokens. Re-distil after cards change.",
  "文献先验（给元学习器）": "Literature priors (for the meta-learner)", "卡片": "Card", "维度": "Dimension", "自相关": "Autocorrelation", "推荐的图": "Suggested charts",
  "卡片还太少：没有任何做法得到 2 篇以上论文的支持。": "Too few cards: no practice is supported by 2 or more papers yet.",
  "先用卡片统计和提炼出的规则在本机回答（不花 token），每条结论注明出自哪张卡片。需要时再点“问 AI”：只发送你的问题和最相关的几张卡片摘要（每张 ≤ 600 字），发送前显示预计 token；同样的问题不重复花钱。":
    "Answers first come locally from card statistics and distilled rules (no tokens), each citing its cards. Click “Ask AI” only when needed: just your question and summaries of the most relevant cards (≤ 600 characters each) are sent, with a token estimate shown first; repeated questions are cached.",
  "例如：多元自相关数据，我该和哪些方法比较、ARL₀ 怎么设？": "e.g. For multivariate autocorrelated data, which methods should I compare with and how should I set ARL₀?",
  "本地回答": "Local answer", "问 AI": "Ask AI", "确认发送": "Send", "本地回答（没有花 token）：": "Local answer (no tokens spent):",
  "最相关的卡片：": "Most relevant cards:", "AI 回答：": "AI answer:", "AI 回答（来自缓存，没有再花 token）：": "AI answer (from cache, no tokens spent):",
  "还没有配置 AI：请先在“AI 助手”页填写你自己的 API 密钥和模型名。": "AI is not configured: enter your own API key and model name on the AI assistant page first.",
  "请输入问题": "Please enter a question", "请先粘贴文字或 BibTeX": "Paste text or BibTeX first",
  "查看源码": "View source", "显示排版": "Show formatted",
  "卡片列表有变动": "the card list changed", "卡片有变动，规则需要重新提炼": "cards changed and the rules need distilling again", "卡片有变动": "cards changed",
  "本地回答只按关键词和卡片特征检索：能回答卡片里写到的研究设计问题（对比方法、ARL₀、偏移和故障、重复次数、数据集、第一阶段、评价指标），不理解一般对话；问题和卡片对不上时会直说“没有能回答的内容”。":
    "Local answers come from keyword and card-feature retrieval: they cover study-design questions the cards address (baselines, ARL₀, shifts and faults, replications, datasets, Phase I, metrics). General conversation is not understood; when a question does not match the cards, the answer says so.",
};
if (typeof window !== "undefined") window.KNOWLEDGE_I18N = KNOWLEDGE_I18N;
if (typeof I18N_DICT !== "undefined") Object.assign(I18N_DICT, KNOWLEDGE_I18N);
if (typeof module !== "undefined") module.exports = { KNOWLEDGE_I18N };
