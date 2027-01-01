"use strict";
// 数据页：生成模拟数据、数据集列表、预览与列概况、导入文件（右上角弹出框）、内置数据集、示例数据、公开数据集目录
let previewId = null;
const dpEn = () => typeof LANG !== "undefined" && LANG === "en";
const dpT = s => (typeof tr === "function" ? tr(s) : s);
// 数据集的类别：内置 / 示例 / 公开数据集 / 模拟 / 导入
function dpKind(d) {
  const m = d.meta || {};
  if (m.builtin) return "内置";
  if (m.sample) return "示例";
  if (m.public) return "公开数据集";
  if (m.code_run) return "代码";
  return { simulated: "模拟", imported: "导入" }[d.source] || d.source;
}

// 示例数据本身（NIST 公开数据和模拟示例；存进“我的数据集”的副本算用户自己的数据）。启动时不放，用户要用时才载入
function dpIsExample(d) { const m = d.meta || {}; return !!(m.sample || m.builtin) && !m.library_id; }
let DP_EX_OPEN = false;        // 数据集列表里“示例数据”这一组是否展开（默认收起）
// 从列表里移除一份示例；需要时可以再载入
async function dpHideExample(id) {
  const r = await post("/api/data/examples/hide", { dataset: id });
  if (previewId === id) $("dsPreview").innerHTML = "";
  setDatasets(r.datasets);
}
async function dpHideAllExamples() {
  const r = await post("/api/data/examples/hide_all", {});
  if (previewId && !r.datasets.some(d => d.id === previewId)) $("dsPreview").innerHTML = "";
  setDatasets(r.datasets);
}
// “载入示例数据”：把全部示例放进列表，并展开这一组让用户看到
async function dpLoadExamples() { DP_EX_OPEN = true; await loadSampleData(); }
function dpExampleButton(text, fn, box, cls) {
  const b = el("button", { class: "btn-small" + (cls ? " " + cls : ""), type: "button" }, dpT(text));
  b.onclick = async () => { b.disabled = true; try { await fn(); } catch (e) { dpMsg(box, e.message, true); } b.disabled = false; };
  const bar = el("div", { class: "dp-ops" }); bar.append(b);
  box.append(bar);
}

function dpDatasetTable(list, examples) {
  return table(["名称", "类别", "行数", "列数", ""], list.map(d => {
    const ops = el("span", { class: "ds-ops" });
    const pv = el("button", { class: "btn-small" }, "预览"); pv.onclick = () => preview(d.id);
    const rm = el("button", { class: "btn-small", title: examples ? dpT("从列表里移除这份示例，要用时可以再载入") : "" }, examples ? "移除" : "删除");
    rm.onclick = examples
      ? async () => { rm.disabled = true; try { await dpHideExample(d.id); } catch (e) { rm.disabled = false; alert(e.message); } }
      : async () => { const r = await post("/api/data/delete", { dataset: d.id }); if (previewId === d.id) $("dsPreview").innerHTML = ""; setDatasets(r.datasets); };
    const ex = el("button", { class: "btn-small" }, "导出 CSV");
    // 后端报错、保存取消或没存成都在数据集列表下面说清楚（以前没有 try/catch，出错时什么都不显示）
    ex.onclick = async () => {
      const box = $("dsList");
      ex.disabled = true;
      try {
        const r = await post("/api/data/export", { dataset: d.id });
        const blob = new Blob(["﻿" + r.csv], { type: "text/csv;charset=utf-8" });
        const res = typeof saveFile === "function" ? await saveFile(blob, r.filename, { notice: false }) : null;
        if (!res) { const a = el("a", { href: URL.createObjectURL(blob), download: r.filename }); document.body.append(a); a.click(); a.remove(); }
        if (box) dpMsg(box, res ? `${d.name}：${saveResultText(res)}` : `${d.name}：${tr("已交给浏览器下载")}`, res && !res.ok && !res.cancelled);
      } catch (e) { if (box) dpMsg(box, `${d.name}：${tr("导出 CSV 失败：")}${e.message}`, true); }
      finally { ex.disabled = false; }
    };
    const use = el("select", { class: "btn-small", "aria-label": "用它分析" });
    [["", "用它分析…"], ["health", "数据体检（本页）"], ["cc", "质量控制图"], ["analysis", "统计分析"], ["cmp", "多图对比与故障定位"], ["forecast", "预测模型"], ["msa", "多元与测量系统"], ["alarm", "可解释报警"]]
      .forEach(([v, t]) => use.append(el("option", { value: v }, t)));
    use.onchange = () => { if (use.value) useDataset(d.id, use.value); use.value = ""; };
    ops.append(use, document.createTextNode(" "), pv, document.createTextNode(" "), ex, document.createTextNode(" "), rm);
    return [d.name, dpKind(d), d.rows, d.cols, ops];
  }));
}

// 内存里的数据集上限（与 store.py 的 MAX_DATASETS、MAX_CELLS 相同）。快满时提前说清：再放新数据会先移走什么、没保存的不动
const DS_MAX = 30, DS_MAX_CELLS = 5000000;
function dpReloadable(d) { const m = d.meta || {}; return !!(m.library_id || m.sample || m.builtin || m.public); }
function dpCapacityNote(list) {
  const cells = list.reduce((a, d) => a + (d.rows || 0) * (d.cols || 0), 0);
  if (list.length < DS_MAX - 3 && cells < 0.8 * DS_MAX_CELLS) return null;
  const unsaved = list.filter(d => !dpReloadable(d)).length;
  const full = unsaved >= DS_MAX;
  const txt = dpEn()
    ? `Memory holds ${list.length} of at most ${DS_MAX} datasets (about ${(cells / 1e6).toFixed(1)} of ${DS_MAX_CELLS / 1e6} million cells). `
      + `When you add more, the console first takes out examples and in-memory copies of datasets already in “My datasets” (you can load them again); `
      + `the ${unsaved} unsaved dataset(s) are never removed — when only unsaved data is left, new data is refused. Save the data you want to keep to “My datasets”, or delete what you no longer need.`
    : `内存里已有 ${list.length} 份数据集（最多 ${DS_MAX} 份），约 ${(cells / 1e6).toFixed(1)} 百万格（最多 ${DS_MAX_CELLS / 1e6} 百万格）。`
      + `再放入新数据时，控制台会先移走示例和已存进“我的数据集”的内存副本（之后可以重新载入）；没保存的 ${unsaved} 份不会被移走——只剩没保存的数据时会拒绝新数据。`
      + `要留的数据请先“保存到我的数据集”，不用的可以删掉。`;
  return el("p", { class: "msg " + (full ? "err" : "warn"), id: "dsCapacity", role: "status" }, txt);
}

function renderDatasetList(list) {
  const box = $("dsList"); box.innerHTML = "";
  const sum = $("dpListSum");
  const own = list.filter(d => !dpIsExample(d)), exs = list.filter(dpIsExample);
  if (sum) sum.textContent = !list.length ? dpT("还没有数据集")
    : `${own.length} ${dpT("份自己的数据")}` + (exs.length ? `${dpEn() ? ", " : "，"}${exs.length} ${dpT("份示例数据")}` : "");
  dpEmptyState(!list.length);
  const cap = dpCapacityNote(list); if (cap) box.append(cap);
  if (!own.length) box.append(el("p", { class: "small" }, exs.length
    ? "还没有自己的数据集：点右上角“导入文件”，或在上面生成模拟数据。下面的示例数据可以直接用来练习。"
    : "还没有数据：导入自己的文件，或者先载入示例数据。"));
  else box.append(dpDatasetTable(own, false));
  // 示例数据单独一组，不和自己的数据混在一起
  if (exs.length) {
    const g = el("details", { class: "dp-exgroup", id: "dsExamples" });
    g.open = DP_EX_OPEN;
    g.addEventListener("toggle", () => { DP_EX_OPEN = g.open; });
    const s = el("summary");
    s.append(el("b", {}, dpEn() ? `Sample data (${exs.length})` : `示例数据（${exs.length}）`),
             el("span", { class: "small" }, " " + dpT("用来练习的数据，不需要时可以移除")));
    g.append(s);
    dpExampleButton("移除全部示例", dpHideAllExamples, g);
    g.append(dpDatasetTable(exs, true));
    box.append(g);
  }
}
// 一份数据都没有时，数据页只留最要紧的：最上面两个按钮（导入文件、载入示例数据）；空的列表和要有数据才能用的体检面板先不显示，
// 其余部分收起，只看标题（只改这一次的显示，不改用户记住的展开状态）
let DP_WAS_EMPTY = null;
function dpEmptyState(empty) {
  const card = $("dpEmpty"); if (!card || DP_WAS_EMPTY === empty) return;
  const first = DP_WAS_EMPTY === null; DP_WAS_EMPTY = empty;
  card.classList.toggle("hidden", !empty);
  if ($("dpList")) $("dpList").classList.toggle("hidden", empty);
  const hb = $("healthBox"), hp = hb && hb.closest ? hb.closest(".panel") : null;
  if (hp) hp.classList.toggle("hidden", empty);
  const lst = $("dpList");
  if (!empty && !first && lst && !lst.open && !(lst.id in dpFoldState())) { lst.dataset.autofold = "1"; lst.open = true; dpSyncFoldButton(); }   // 刚有了数据：把列表展开，看得见载入了什么
  if (!empty || !first) return;
  const st = dpFoldState();
  dpSections().forEach(d => { if (d.open && !(d.id in st)) { d.dataset.autofold = "1"; d.open = false; } });
  dpSyncFoldButton();
}

// 数据集来源说明里的几个字段写成话，不直接露出程序里的名字
// 数据集的来源说明：只写用户看得懂的几项，内部字段（generator、structure、request……）不露出来
const DP_META = { file: "来源文件：", sheet: "工作表：", structure_name: "结构：", fault: "故障：", seed: "种子：", note: "读取方式：", labels: "", layout: "", references: "参考文献：" };
function dpMetaText(meta) {
  const m = meta || {}, made = !!m.generator, out = [];
  Object.keys(DP_META).forEach(k => {
    let v = m[k]; if (v === null || v === undefined || v === "" || typeof v === "object") return;
    if (k === "fault") { v = dpEn() && m.fault_en ? m.fault_en : v; if (!made && typeof faultLabel === "function") v = faultLabel(v); }
    else if (k !== "file" && k !== "sheet") v = dpT(String(v));
    out.push((made && k === "note" ? "" : DP_META[k] && dpT(DP_META[k])) + v);
  });
  return out.join(" · ");
}
async function preview(id) {
  previewId = id;
  const ds = DATASETS.find(d => d.id === id);
  $("tfPanel").classList.toggle("hidden", !ds);
  if (ds) { $("tfCols").innerHTML = ""; ds.columns.forEach(c => $("tfCols").append(el("option", { value: c }, c))); }
  if (ds && $("tfGroup")) columnSelect($("tfGroup"), ds, { kind: "all", allowNone: true, noneText: zhEn("（不分组）", "(no groups)") });
  const out = $("dsPreview"); out.innerHTML = "";
  try {
    const r = await post("/api/data/preview", { dataset: id, limit: 100 });
    const d = r.dataset;
    out.append(el("h2", {}, d.name));
    const meta = dpMetaText(d.meta);
    if (meta) out.append(el("p", { class: "small" }, meta));
    const gs = (d.meta || {}).generator_settings;
    if (gs && typeof gs === "object") {          // 生成器数据：完整的生成参数（过程、故障）醒目列出
      const g = el("div", { class: "dp-gensettings " + (gs.fault_free ? "ok" : "warn") });
      g.append(el("b", {}, dpT("生成参数")));
      const ul = el("ul");
      ul.append(el("li", {}, `${dpT("过程：")}${dpEn() ? gs.process_en : gs.process_zh}`),
                el("li", {}, `${dpT("故障：")}${dpEn() ? gs.fault_en : gs.fault_zh}`),
                el("li", {}, dpEn() ? gs.other_en : gs.other_zh));
      g.append(ul); out.append(g); dpGenStyle();
    }
    if (window.SV && SV.datasetView) SV.datasetView(d, out);   // 模拟数据：结构图示与故障视图（structviz.js）
    out.append(el("h2", { style: "margin-top:var(--sp3)" }, "列概况"));
    out.append(el("div", { class: "scroll" }, ""));
    out.lastChild.append(table(["列", "类型", "有效值", "缺失", "均值", "标准差", "最小", "最大"], r.summary.map(s =>
      [s.name, s.kind === "number" ? "数值" : `文字（${s.levels} 种）`, s.n, s.missing, s.mean, s.sd, s.min, s.max])));
    const miss = r.summary.filter(s => s.missing > 0);
    if (miss.length) out.append(el("p", { class: "msg err" }, `有缺失值：${miss.map(s => `${s.name} 缺 ${s.missing} 个`).join("，")}。计算时会跳过缺失值，结果里会注明用了多少个观测。`));
    const lab = r.summary.filter(s => s.role === "label" && s.not_applicable > 0);
    if (lab.length) out.append(el("p", { class: "small" }, `事件标签列：${lab.map(s => `${s.name}（${s.not_applicable} 行为空 = 故障开始前，不适用）`).join("，")}。这些空值不是缺失，不会被删除或填补。`));
    out.append(el("h2", { style: "margin-top:10px" }, `前 ${r.rows.length} 行`));
    const sc = el("div", { class: "scroll" }); sc.append(table(d.columns, r.rows, { left: 0 })); out.append(sc);
  } catch (e) { out.append(el("p", { class: "msg err" }, e.message)); }
}

// 生成器自己的过程和故障设置（默认无故障）；只有明确选“沿用”时才取“单条路径与 ARL”页的设置
function simDsVal(id, def) { const n = $(id); return n ? n.value : def; }
// strict（点“生成”时）：空着的必填框报“请填写 xx”并贴到框旁，不再当成 0；预览生成参数时不 strict
function simDsRequest(strict) {
  const loose = (id) => { const e = $(id); const v = e ? String(e.value ?? "").trim() : ""; return v === "" ? undefined : Number(v); };
  const num = (id) => (strict && typeof numReq === "function" ? numReq(id) : loose(id));
  const sp = typeof base === "function" ? base(strict) : { process: {} };
  const process = simDsVal("simProc", "own") === "simpage" ? sp.process : { model: "iid", noise: "normal", dim: 1 };
  const ft = simDsVal("simFault", "none");
  let fault;
  if (ft === "simpage") { fault = typeof faultBase === "function" ? faultBase(strict) : { type: "none" }; fault.delta = num("delta"); }
  else if (ft === "none") fault = { type: "none" };
  else fault = { type: ft, delta: $("simDelta") ? num("simDelta") : 1, tau: $("simTau") ? num("simTau") : 1 };
  return { process, fault, length: num("simLen"), mean: num("simMean"), sd: num("simSd"),
           name: $("simName").value, seed: num("simSeed") };
}
const SIM_IC_WORDS = /基线|在控|无故障|baseline|in[- ]?control/i;
function simDsSettingsBox(st, req) {
  const box = $("simDsSettings"); if (!box) return;
  box.innerHTML = "";
  if (!st) return;
  const en = dpEn();
  box.className = "dp-gensettings " + (st.fault_free ? "ok" : "warn");
  box.append(el("b", {}, dpT("将要使用的生成参数")));
  const ul = el("ul");
  ul.append(el("li", {}, `${dpT("过程：")}${en ? st.process_en : st.process_zh}`),
            el("li", {}, `${dpT("故障：")}${en ? st.fault_en : st.fault_zh}`),
            el("li", {}, en ? st.other_en : st.other_zh));
  box.append(ul);
  if (!st.fault_free && req && SIM_IC_WORDS.test(req.name || ""))
    box.append(el("div", { class: "msg err" }, dpT("名称里写着“基线/在控/无故障”，但这份数据带故障。请改名称，或把故障改成“无故障”。")));
}
let SIM_DS_TIMER = null;
function simDsRefresh() {
  const fb = $("simFault") ? $("simFault").value : "none";
  if ($("simFaultBox")) $("simFaultBox").classList.toggle("hidden", fb === "none" || fb === "simpage");
  if ($("simTauBox")) $("simTauBox").classList.toggle("hidden", fb === "none" || fb === "simpage");
  if (!$("simDsSettings")) return;
  const run = async () => {
    const req = simDsRequest();
    try { const r = await post("/api/data/simulate", { ...req, dry_run: true }); simDsSettingsBox(r.settings, req); }
    catch (e) { const b = $("simDsSettings"); if (b) { b.className = "dp-gensettings warn"; b.textContent = e.message; } }
  };
  if (typeof setTimeout !== "function") { run(); return; }
  if (SIM_DS_TIMER) clearTimeout(SIM_DS_TIMER);
  SIM_DS_TIMER = setTimeout(run, 150);
}

$("simDs").onclick = async () => {
  const btn = $("simDs"), msg = $("simDsMsg");
  let req;
  try { req = simDsRequest(true); } catch (e) { return fail(btn, msg, e); }
  busy(btn, msg, "正在生成……");
  try {
    const res = await post("/api/data/simulate", req);
    setDatasets(res.datasets); btn.disabled = false;
    simDsSettingsBox(res.settings, req);
    const ff = res.settings && res.settings.fault_free;
    msg.textContent = dpEn() ? `Generated “${res.dataset.name}”${ff ? " (no fault)." : " (contains a fault; settings above)."}`
      : `已生成“${res.dataset.name}”。` + (ff ? "（无故障）" : "（带故障，参数见上）");
    preview(res.dataset.id);
  } catch (e) { fail(btn, msg, e); }
};
function simDsInit() {
  ["simProc", "simFault", "simDelta", "simTau", "simLen", "simMean", "simSd", "simSeed", "simName"].forEach(id => {
    const n = $(id); if (n) { n.addEventListener("change", simDsRefresh); n.addEventListener("input", simDsRefresh); }
  });
  // 选了“沿用”时，“单条路径与 ARL”页的设置一改，这里列出的参数也跟着更新
  ["model", "phi", "noise", "dim", "corr", "corr_type", "ftype", "delta", "tau", "drift_period"].forEach(id => {
    const n = $(id); if (n) n.addEventListener("change", () => { if (simDsVal("simProc") === "simpage" || simDsVal("simFault") === "simpage") simDsRefresh(); });
  });
  dpGenStyle();
  simDsRefresh();
}
function dpGenStyle() {
  if (typeof document === "undefined" || document.getElementById("dpGenStyle")) return;
  document.head.append(el("style", { id: "dpGenStyle" },
    ".dp-gensettings{margin:8px 0;padding:6px 10px;border-radius:0;font-size:13px;border:1px solid var(--line)}"
    + ".dp-gensettings ul{margin:4px 0 0 18px;padding:0}"
    + ".dp-gensettings.warn{background:var(--warning-bg);border-color:var(--warning-border)}.dp-gensettings.ok{background:var(--success-bg);border-color:var(--success-border)}"));
}

// ---------------------------------------------------------------- 导入
let upload = null;
function renderRaw() {
  const sh = upload.sheets.find(s => s.name === $("sheet").value) || upload.sheets[0];
  const skipV = String($("skip").value ?? "").trim(), skip = skipV === "" ? 0 : Math.max(0, Math.floor(Number(skipV)) || 0), header = $("hasHeader").value === "1";
  const rows = sh.preview.slice(skip);
  const width = Math.max(1, ...rows.map(r => r.length));
  const head = header && rows.length ? Array.from({ length: width }, (_, j) => rows[0][j] || `C${j + 1}`) : Array.from({ length: width }, (_, j) => `C${j + 1}`);
  const body = (header ? rows.slice(1) : rows).map(r => Array.from({ length: width }, (_, j) => r[j] ?? ""));
  const box = $("rawPreview"); box.innerHTML = "";
  box.append(el("p", { class: "small" }, `工作表共 ${sh.rows} 行，下面是开头几行（导入时会自动判断哪些列是数字）：`));
  box.append(table(head, body.slice(0, 15), { left: 0 }));
}
// 导入文件的大小上限（与 importer.py 的 MAX_UPLOAD 相同）：选了文件先看大小，超了直接说清楚，不传给服务器
// （服务器看到超限会立刻断开连接，浏览器里只剩一句看不懂的“网络错误”）
const UPLOAD_MAX = 25 * 1024 * 1024;
function dpUploadSizeError(f) {
  const mb = (f.size / 1024 / 1024).toFixed(1);
  if (!f.size) return dpEn() ? `“${f.name}” is empty (0 bytes). Choose another file.` : `文件“${f.name}”是空的（0 字节），请换一个文件。`;
  if (f.size <= UPLOAD_MAX) return null;
  return dpEn()
    ? `“${f.name}” is ${mb} MB, more than the 25 MB import limit. Split the data into several files and import them one by one, or keep only the columns you need and save it as .xlsx (usually much smaller), then import again.`
    : `文件“${f.name}”有 ${mb} MB，超过了导入上限 25 MB。请把数据拆成几个文件分别导入，或者只留需要的列、另存为 .xlsx（通常小很多）再导入。`;
}
function dpUploadNetError(f) {
  return dpEn()
    ? `The file could not be sent to the console (the connection was interrupted). If the file is large (limit 25 MB), make it smaller and try again; otherwise check that the console is still running, reload the page and try again.`
    : `没能把文件“${f.name}”传给控制台（连接中断了）。如果文件很大（上限 25 MB），请拆小后再试；否则请确认控制台还开着，刷新页面后再试。`;
}
// 第一行全是数字、后面也是数字：多半没有列名；其余情形默认“第一行是列名”
function dpGuessHeader(rows) {
  const isNum = (v) => /^[-+]?(\d+([.,]\d*)?|[.,]\d+)([eE][-+]?\d+)?%?$/.test(String(v ?? "").trim());
  const first = (rows[0] || []).filter(v => String(v ?? "").trim() !== "");
  if (!first.length) return "1";
  return first.every(isNum) && rows.length > 1 ? "0" : "1";
}
$("file").onchange = async () => {
  const f = $("file").files[0]; if (!f) return;
  const msg = $("impMsg"); msg.className = "msg"; msg.textContent = "正在读取文件……"; $("impBox").classList.add("hidden");
  const tooBig = dpUploadSizeError(f);
  if (tooBig) { msg.className = "msg err"; msg.textContent = tooBig; $("file").value = ""; return; }
  try {
    let r;
    try {
      r = await fetch("/api/data/upload", { method: "POST", headers: { "Content-Type": "application/octet-stream", "X-Filename": encodeURIComponent(f.name) }, body: await f.arrayBuffer() });
    } catch (e) { throw new Error(dpUploadNetError(f)); }
    const j = await r.json().catch(() => ({ error: `服务器返回 ${r.status}` }));
    if (!r.ok) throw new Error(j.error || `服务器返回 ${r.status}`);
    upload = j; msg.textContent = "";
    $("sheet").innerHTML = ""; j.sheets.forEach(s => $("sheet").append(el("option", { value: s.name }, `${s.name}（${s.rows} 行）`)));
    $("sheetBox").classList.toggle("hidden", j.kind !== "xlsx");
    $("impNote").textContent = j.note; $("skip").value = 0; $("impName").value = "";
    // 每个新文件重新判断有没有列名，不沿用上一个文件的选择（g1-18：上一个选了“没有列名”，下一个的列名被当成数据）
    $("hasHeader").value = dpGuessHeader(((j.sheets[0] || {}).preview) || []);
    $("impBox").classList.remove("hidden"); renderRaw();
  } catch (e) { msg.className = "msg err"; msg.textContent = e.message; }
};
["sheet", "skip", "hasHeader"].forEach(id => $(id).addEventListener("change", () => upload && renderRaw()));
$("doImport").onclick = async () => {
  const btn = $("doImport"), msg = $("impMsg");
  busy(btn, msg, "正在导入……");
  try {
    const r = await post("/api/data/import", { token: upload.token, sheet: $("sheet").value, skip: String($("skip").value ?? "").trim() === "" ? 0 : Number($("skip").value),
                                               header: $("hasHeader").value === "1", name: $("impName").value,
                                               ...($("impAutoSave") ? { auto_save: $("impAutoSave").checked } : {}) });
    setDatasets(r.datasets); btn.disabled = false;
    const d = r.dataset;
    msg.textContent = `已导入“${d.name}”：${d.rows} 行，${d.cols} 列，其中数值列 ${d.numeric.length} 个。`;
    // 读列时的提醒（各行字段数不一致等，g1-12）：写在后面并标成提醒
    if ((r.warnings || []).length) { msg.className = "msg warn"; msg.textContent += dpT(" 请注意：") + r.warnings.join("；"); }
    dpImportNotice(d, r.library || {});
    preview(d.id);
  } catch (e) { fail(btn, msg, e); }
};

// 导入以后说清楚数据存没存：导入的数据只在内存里，关掉控制台会丢失，除非存进“我的数据集”
function dpImportNotice(d, lib) {
  const old = $("impSaveNote"); if (old) old.remove();
  const box = el("div", { id: "impSaveNote", class: "dp-savenote", role: "status" });
  if (lib.saved && lib.duplicate) {
    box.className = "dp-savenote ok";
    box.append(el("span", {}, `${dpT("“我的数据集”里已有内容相同的一份，没有重复保存")}：${lib.saved.name}`));
  } else if (lib.saved) {
    box.className = "dp-savenote ok";
    box.append(el("span", {}, `${dpT("已自动保存到“我的数据集”")}：${lib.saved.name}${dpT("。关掉控制台也不会丢，下次打开自动放回。")}`));
  } else {
    box.className = "dp-savenote warn";
    box.append(el("b", {}, dpT("已导入，但还没保存：关掉控制台会丢失。")));
    if (lib.error) box.append(el("span", { class: "small" }, ` ${dpT("自动保存没成功：")}${lib.error}`));
    const b = el("button", { type: "button", class: "btn-small primary", style: "margin-left:var(--sp2)" }, dpT("保存到我的数据集"));
    b.onclick = async () => {
      b.disabled = true;
      try {
        const it = await saveToLibrary(d.id);
        box.className = "dp-savenote ok"; box.innerHTML = "";
        box.append(el("span", {}, `${dpT("已保存到“我的数据集”")}：${it.name}`));
      } catch (e) { b.disabled = false; box.append(el("div", { class: "msg err" }, e.message)); }
    };
    box.append(b);
  }
  const msg = $("impMsg");
  if (msg && msg.parentNode) msg.parentNode.insertBefore(box, msg.nextSibling);
  dpSaveNoteStyle();
  // 自动保存（或已有相同的一份）时，导入接口不带“我的数据集”的条目：重读列表，下方的表才出现这一份（Mac 安装包测试问题 2）
  if (lib.saved && typeof libRefresh === "function") libRefresh();
}
function dpSaveNoteStyle() {
  if (typeof document === "undefined" || document.getElementById("dpSaveNoteStyle")) return;
  document.head.append(el("style", { id: "dpSaveNoteStyle" },
    ".dp-savenote{margin:6px 0;padding:6px 10px;border-radius:0;font-size:13px}"
    + ".dp-savenote.warn{background:var(--warning-bg);border:1px solid var(--warning-border)}"
    + ".dp-savenote.ok{background:var(--success-bg);border:1px solid var(--success-border)}"));
}
// 导入框里的“导入后自动保存”开关（设置存在本机“我的数据集”文件夹里；自动保存只新建，不覆盖已保存的数据）
async function dpInitAutoSave() {
  const imp = $("doImport"); if (!imp || $("impAutoSave")) return;
  const cb = el("input", { type: "checkbox", id: "impAutoSave" });
  const lab = el("label", { class: "small", for: "impAutoSave", style: "margin-left:var(--sp3)" });
  lab.append(cb, document.createTextNode(" " + dpT("导入后自动保存到“我的数据集”（只新建，不覆盖已保存的数据）")));
  if (imp.parentNode) imp.parentNode.append(lab);
  let note = null;
  try {
    let touched = false; cb.addEventListener("change", () => { touched = true; }, { once: true });
    const r = await post("/api/library/prefs", {}); if (!touched) cb.checked = !!r.auto_save_imports;   // 用户在设置读回来之前已经点过，就以用户点的为准
    if (r.choice_needed && imp.parentNode) {     // 老用户：这项是新的，没替你打开
      note = el("p", { class: "small", id: "impAutoSaveNote" }, dpT("你以前用过控制台：这一版起可以在导入后自动存进“我的数据集”。为了不改变你原来的习惯，没有替你打开；需要的话勾选上面这一项。"));
      imp.parentNode.append(note);
    }
  } catch (e) { cb.checked = false; }
  cb.addEventListener("change", async () => {
    try { const r = await post("/api/library/prefs", { auto_save_imports: cb.checked }); cb.checked = !!r.auto_save_imports; if (note) { note.remove(); note = null; } }
    catch (e) { const m = $("impMsg"); if (m) { m.className = "msg err"; m.textContent = e.message; } }
  });
}

// ---------------------------------------------------------------- 整理
async function transform(op, extra = {}) {
  const msg = $("tfMsg"); msg.className = "msg";
  const columns = [...$("tfCols").selectedOptions].map(o => o.value);
  try {
    const r = await post("/api/data/transform", { dataset: previewId, op, columns, ...extra });
    setDatasets(r.datasets); msg.textContent = zhEn(`已生成“${r.dataset.name}”：${r.note}。`, `Created “${r.dataset.name}”: ${r.note_en || r.note}.`); preview(r.dataset.id);
  } catch (e) { msg.className = "msg err"; msg.textContent = e.message; }
}
$("tfSelect").onclick = () => transform("select");
$("tfDrop").onclick = () => transform("dropna");
$("tfStack").onclick = () => transform("stack");
// 一阶差分（G1）：所选数值列本行减上一行；可按组，每组删第一行；结果说明里写明删了哪几行
if ($("tfDiff")) $("tfDiff").onclick = () => {
  const extra = { keep: !!($("tfKeep") && $("tfKeep").checked) };
  if ($("tfGroup") && $("tfGroup").value) extra.group = $("tfGroup").value;
  transform("diff", extra);
};
$("tfSub").onclick = () => {
  let size;
  try { size = numReq("tfSize"); } catch (e) { const m = $("tfMsg"); m.className = "msg err"; m.textContent = e.message; return; }
  transform("subgroup", { size });
};

onDatasets(renderDatasetList);
// 正在预览的数据集从列表里没了（别处删掉的，例如“问 AI”确认删除）：清掉预览，免得之后还去请求它（g1-24）
onDatasets(list => {
  if (previewId && !list.some(d => d.id === previewId)) {
    previewId = null;
    const out = $("dsPreview"); if (out) out.innerHTML = "";
    const tf = $("tfPanel"); if (tf) tf.classList.add("hidden");
  }
});


// “用它分析”：只把目标页的数据集下拉框切到这份数据（别的页面的设置和结果不动），再打开选中的页面
function useDataset(id, page) {
  if (page === "health") { dpHealth(id); return; }
  const sec = document.getElementById("tab-" + page);
  (sec ? sec.querySelectorAll("select[data-ds]") : []).forEach(sel => {
    if ([...sel.options].some(o => o.value === id)) sel.dataset.picked = "1";   // 用户指定过：那一页第一次打开时不再换成示例数据
    if ([...sel.options].some(o => o.value === id) && sel.value !== id) { sel.value = id; sel.dispatchEvent(new Event("change", { bubbles: true })); }
  });
  goPage(page);
}
// 本页的“数据体检”：选中数据集、立即体检，并滚到体检面板
function dpHealth(id) {
  if (typeof healthUseDataset === "function") { try { healthUseDataset(id); } catch (e) { console.warn(e); } }
  const box = $("healthBox");
  if (box && box.scrollIntoView) setTimeout(() => box.scrollIntoView({ behavior: "smooth", block: "start" }), 60);
}

// ---------------------------------------------------------------- 页面结构：导入弹出框、可收起的各部分
// 导入文件放在页面右上角的弹出框里：× 按钮、Esc、点框外的灰色区域都能关闭。
let dpLastFocus = null;
function dpOpenImport() {
  const m = $("importModal"); if (!m) return;
  dpLastFocus = document.activeElement;
  dpAnchorModal(m, $("importOpen"));
  m.classList.remove("hidden");
  $("importOpen") && $("importOpen").setAttribute("aria-expanded", "true");
  setTimeout(() => { const f = $("file"); if (f) f.focus(); }, 30);
}
// 弹出框贴着“导入文件”按钮：上沿在按钮下面 8px，右沿和按钮右沿对齐（放不下时离窗口边至少 16px，见 align.css .dp-modal）
function dpAnchorModal(m, btn) {
  if (!m || !m.style || typeof m.style.setProperty !== "function") return;
  if (!btn || typeof btn.getBoundingClientRect !== "function" || typeof window === "undefined") {
    m.style.removeProperty("--anchor-top"); m.style.removeProperty("--anchor-right"); return;
  }
  const r = btn.getBoundingClientRect(), vw = window.innerWidth || 0, vh = window.innerHeight || 0;
  if (!r || !(r.width || r.height) || !vw) { m.style.removeProperty("--anchor-top"); m.style.removeProperty("--anchor-right"); return; }
  const top = Math.max(16, Math.min(Math.round(r.bottom + 8), Math.max(16, vh - 240)));
  const right = Math.max(16, Math.round(vw - r.right));
  m.style.setProperty("--anchor-top", top + "px");
  m.style.setProperty("--anchor-right", right + "px");
}
if (typeof window !== "undefined" && typeof window.addEventListener === "function") {
  window.addEventListener("resize", () => { const m = $("importModal"); if (m && !m.classList.contains("hidden")) dpAnchorModal(m, $("importOpen")); });
}
const DP_FOCUSABLE = "button, [href], input, select, textarea, [tabindex]";
function dpTrapTab(ev, modal) {
  if (ev.key !== "Tab" || modal.classList.contains("hidden")) return;
  const items = [...modal.querySelectorAll(DP_FOCUSABLE)].filter(n => !n.disabled && n.getAttribute("tabindex") !== "-1" && n.type !== "hidden"
    && !(n.closest && n.closest(".hidden")));
  if (!items.length) return;
  const first = items[0], last = items[items.length - 1], cur = document.activeElement;
  if (ev.shiftKey && (cur === first || !modal.contains(cur))) { ev.preventDefault(); last.focus(); }
  else if (!ev.shiftKey && (cur === last || !modal.contains(cur))) { ev.preventDefault(); first.focus(); }
}
function dpCloseImport() {
  const m = $("importModal"); if (!m || m.classList.contains("hidden")) return;
  m.classList.add("hidden");
  $("importOpen") && $("importOpen").setAttribute("aria-expanded", "false");
  if (dpLastFocus && dpLastFocus.focus) dpLastFocus.focus();
}
const DP_FOLD_KEY = "spc-data-fold";
function dpFoldState() { try { return JSON.parse(localStorage.getItem(DP_FOLD_KEY) || "{}") || {}; } catch (e) { return {}; } }
function dpSections() { return [...document.querySelectorAll("#tab-data details.dp-sec")]; }
function dpSyncFoldButton() {
  const b = $("dpFoldAll"); if (!b) return;
  const anyOpen = dpSections().some(d => d.open);
  b.textContent = dpT(anyOpen ? "全部收起" : "全部展开");
}
// 让别的页面“跳到某个元素”时先展开它所在的部分（或打开导入框），再滚过去
function dpReveal(node) {
  if (!node) return;
  if (node.closest && node.closest("#importModal")) { dpOpenImport(); return true; }
  for (let p = node.parentElement; p; p = p.parentElement) if (p.tagName === "DETAILS" && !p.open) p.open = true;
  return false;
}
function dpInitLayout() {
  if (typeof document === "undefined" || !$("tab-data")) return;
  const open = $("importOpen"), modal = $("importModal");
  if (open) open.onclick = dpOpenImport;
  if ($("importClose")) $("importClose").onclick = dpCloseImport;
  if ($("dpEmptyImport")) $("dpEmptyImport").onclick = dpOpenImport;
  if ($("dpEmptySamples")) $("dpEmptySamples").onclick = async () => {
    const b = $("dpEmptySamples"); b.disabled = true;
    try { await dpLoadExamples(); } catch (e) { dpMsg($("dpEmpty"), e.message, true); }
    b.disabled = false;
  };
  if (modal) modal.addEventListener("mousedown", ev => { if (ev.target === modal) dpCloseImport(); });
  document.addEventListener("keydown", ev => { if (ev.key === "Escape" && modal && !modal.classList.contains("hidden")) { ev.stopPropagation(); dpCloseImport(); } });
  // 弹窗是 aria-modal：Tab / Shift+Tab 在弹窗里循环，不跑到后面的页面
  if (modal) modal.addEventListener("keydown", ev => dpTrapTab(ev, modal));
  // 收起/展开的状态记在这台电脑上
  const st = dpFoldState();
  dpSections().forEach(d => {
    if (d.id in st) d.open = !!st[d.id];
    d.addEventListener("toggle", () => { if (d.dataset.autofold) { delete d.dataset.autofold; dpSyncFoldButton(); return; } const s2 = dpFoldState(); s2[d.id] = d.open; try { localStorage.setItem(DP_FOLD_KEY, JSON.stringify(s2)); } catch (e) { /* 忽略 */ } dpSyncFoldButton(); });
  });
  if ($("dpFoldAll")) $("dpFoldAll").onclick = () => { const anyOpen = dpSections().some(d => d.open); dpSections().forEach(d => { d.open = !anyOpen; }); dpSyncFoldButton(); };
  dpSyncFoldButton();
  // 首页、推荐下一步里“跳到导入 / 目录 / 数据集列表”的链接仍然有效：滚动前先展开
  ["importPanel", "file", "dsCatalog", "dsList", "simDs", "builtinBox", "sampleBox", "libraryBox"].forEach(id => {
    const n = $(id); if (!n || !n.scrollIntoView) return;
    const orig = n.scrollIntoView.bind(n);
    n.scrollIntoView = (...a) => { if (!dpReveal(n)) orig(...a); };
  });
}

// ---------------------------------------------------------------- 内置数据集、示例数据、公开数据集目录
let DP_CATALOG = null;
const DP_PAGE_EN = { cc: "Control charts", analysis: "Statistical analysis", msa: "Multivariate & MSA", forecast: "Forecast",
                     alarm: "Explainable alarms", cmp: "Chart comparison", health: "Data health check" };
const dpPageLabel = p => (dpEn() ? DP_PAGE_EN[p.key] || p.label : p.label);
function dpLoadedId(name) { const d = DATASETS.find(x => x.name === name); return d ? d.id : null; }
function dpMsg(box, text, err) { let m = box.querySelector(":scope > .msg"); if (!m) { m = el("div", { class: "msg" }); box.append(m); } m.className = "msg" + (err ? " err" : ""); m.textContent = text || ""; }

// 一份数据集的卡片：标题、用途、按钮；展开“怎么用”看 2–4 步做法和出处
const DP_OPEN = new Set();   // 展开了“怎么用”的卡片，重画后保持展开
function dpCard(item, opts) {
  const key = item.key || item.name;
  const card = el("details", { class: "dp-card", "data-key": key });
  if (DP_OPEN.has(key)) card.open = true;
  card.addEventListener("toggle", () => { if (card.open) DP_OPEN.add(key); else DP_OPEN.delete(key); });
  const sum = el("summary");
  const title = el("span", { class: "dp-card-title" }, dpEn() && item.name_en ? item.name_en : item.name);
  sum.append(title);
  (opts.badges || []).forEach(b => sum.append(el("span", { class: "dp-badge" + (b.cls ? " " + b.cls : "") }, b.text)));
  card.append(sum);
  card.append(el("p", { class: "dp-purpose" }, dpEn() && item.purpose_en ? item.purpose_en : item.purpose));
  const ops = el("div", { class: "dp-ops" });
  const id = dpLoadedId(item.name);
  if (opts.load) {
    const b = el("button", { class: "btn-small" + (id ? "" : " primary"), type: "button" }, dpT(id ? "已载入" : "载入"));
    b.disabled = !!id || item.available === false;
    b.onclick = async () => { b.disabled = true; try { await opts.load(); } catch (e) { b.disabled = false; dpMsg(card, e.message, true); } };
    ops.append(b);
  }
  const use = el("select", { class: "btn-small", "aria-label": dpT("用它分析…") });
  use.append(el("option", { value: "" }, dpT("用它分析…")));
  (item.pages || []).forEach(p => use.append(el("option", { value: p.key }, dpPageLabel(p))));
  use.onchange = async () => {
    const page = use.value; use.value = ""; if (!page) return;
    try { const got = await opts.ensure(); if (got) useDataset(got, page); } catch (e) { dpMsg(card, e.message, true); }
  };
  ops.append(use);
  if ((item.pages || []).some(p => p.key === "health") || opts.health) {
    const h = el("button", { class: "btn-small", type: "button" }, dpT("数据体检"));
    h.onclick = async () => { try { const got = await opts.ensure(); if (got) dpHealth(got); } catch (e) { dpMsg(card, e.message, true); } };
    ops.append(h);
  }
  card.append(ops);
  const how = el("div", { class: "dp-how" });
  how.append(el("b", {}, dpT("怎么用")));
  const ol = el("ol");
  ((dpEn() && item.steps_en) || item.steps || []).forEach(t => ol.append(el("li", {}, t)));
  how.append(ol);
  if (item.columns && item.columns.length) how.append(el("p", { class: "small" }, `${dpT("先看的列：")}${item.columns.join("、")}` + (item.time_col ? `；${dpT("时间列：")}${item.time_col}` : "") + (item.label_col ? `；${dpT("标签列：")}${item.label_col}` : "")));
  if (item.citation || item.license) {
    const src = el("p", { class: "small dp-cite" });
    if (item.license) src.append(el("span", {}, `${dpT("许可：")}${item.license}`), el("br"));
    if (item.citation) src.append(el("span", {}, `${dpT("出处与引用：")}${item.citation}`), el("br"));
    if (item.source_page) { const a = el("a", { href: item.source_page, target: "_blank", rel: "noopener noreferrer" }, dpT("打开来源页面")); src.append(a); }
    how.append(src);
  }
  card.append(how);
  return card;
}

function dpRenderBuiltin() {
  const box = $("builtinBox"); if (!box || !DP_CATALOG) return;
  box.innerHTML = "";
  const list = DP_CATALOG.builtin || [];
  if (!list.length || list.every(b => b.available === false)) { box.append(el("p", { class: "small" }, "这个安装里没有内置数据文件（单独安装 spc-lab 时没有仓库的 datasets 目录）。")); return; }
  list.forEach(b => {
    const short = (b.license || "").split(" (")[0].split("（")[0];
    const load = async () => { const r = await post("/api/data/load_public", { name: b.key }); setDatasets(r.datasets); dpRender(); return dpLoadedId(b.name); };
    const ensure = async () => dpLoadedId(b.name) || load();
    const badges = [{ text: b.key.startsWith("nab_") ? "NAB" : "NIST", cls: "dp-real" }, ...(short ? [{ text: short }] : [])];
    box.append(dpCard(b, { load, ensure, badges }));
  });
}

function dpRenderSamples() {
  const box = $("sampleBox"); if (!box || !DP_CATALOG) return;
  box.innerHTML = "";
  const list = DP_CATALOG.examples || [];
  if (list.some(e => !dpLoadedId(e.name))) dpExampleButton("载入示例数据", dpLoadExamples, box, "primary");
  list.forEach(e => {
    // 只载入这一份
    const ensure = async () => {
      let id = dpLoadedId(e.name); if (id) return id;
      const r = await post("/api/data/samples", { match: e.name }); setDatasets(r.datasets); dpRender(); return dpLoadedId(e.name);
    };
    const badges = [{ text: dpT("模拟"), cls: "dp-sim" }];
    box.append(dpCard(e, { ensure, health: true, badges }));
  });
}

function dpRenderSites() {
  const box = $("dsSites"); if (!box || !DP_CATALOG) return;
  box.innerHTML = "";
  const ul = el("ul", { class: "dp-sites" });
  (DP_CATALOG.sites || []).forEach(s => {
    const li = el("li");
    li.append(el("a", { href: s.url, target: "_blank", rel: "noopener noreferrer" }, s.name), document.createTextNode(" — " + ((UI_EN() && s.en) || s.zh || "")));
    ul.append(li);
  });
  box.append(ul);
  if (DP_CATALOG.checked) box.append(el("p", { class: "small" }, `${dpT("网址和许可核对日期：")}${DP_CATALOG.checked}${dpT("；许可可能变化，发表或分发前请再到来源页面核对。")}`));
}

function dpRenderCatalog() {
  const box = $("dsCatalog"); if (!box || !DP_CATALOG) return;
  box.innerHTML = "";
  const all = DP_CATALOG.datasets || [];
  if (!all.length) { box.append(el("p", { class: "small" }, "没有找到仓库的 datasets 目录（单独安装 spc-lab 时没有）。")); return; }
  const groups = [
    ["已在仓库（内置），即拿即用", all.filter(d => d.in_repo)],
    ["可下载（命令或网页一键下载）", all.filter(d => !d.in_repo && !d.manual)],
    ["只给下载链接（文件大或需在网页上读许可）", all.filter(d => !d.in_repo && d.manual)],
  ];
  const sum = $("dsCatalogSum");
  if (sum) sum.textContent = `${all.length} ${dpT("个公开数据集")}：${dpT("仓库里")} ${groups[0][1].length}、${dpT("可下载")} ${groups[1][1].length}、${dpT("只给链接")} ${groups[2][1].length}`;
  groups.forEach(([head, list]) => {
    if (!list.length) return;
    box.append(el("h4", {}, dpT(head)));
    box.append(table(["数据集", "适合研究", "规模", "许可", ""], list.map(d => {
      const op = el("span", { class: "dp-ops" });
      const msg = el("span", { class: "small" });
      if (d.loaded) op.append(el("span", { class: "small" }, dpT("已载入")));
      else if (d.available) {
        const b = el("button", { class: "btn-small primary", type: "button" }, dpT("载入"));
        b.onclick = async () => { b.disabled = true; try { const x = await post("/api/data/load_public", { name: d.name }); setDatasets(x.datasets); renderCatalog(); } catch (e) { b.disabled = false; msg.textContent = e.message; } };
        op.append(b);
      } else if (d.app_download) {
        const b = el("button", { class: "btn-small primary", type: "button", title: d.license }, dpT("下载到我的电脑"));
        b.onclick = async () => {
          if (!confirm(`${dpT("从官方来源下载")}“${pickLang(d, "title_zh") || d.name}”（${d.size}）？\n${dpT("许可：")}${d.license}\n${dpT("遵守许可是使用者的责任。")}`)) return;
          b.disabled = true; msg.textContent = dpT("正在下载……");
          try { const x = await post("/api/data/load_public", { name: d.name, download: true }); setDatasets(x.datasets); msg.textContent = x.note || ""; renderCatalog(); }
          catch (e) { b.disabled = false; msg.textContent = e.message; }
        };
        op.append(b);
      }
      if (!d.in_repo && !d.available && !d.manual) {
        const c = el("button", { class: "btn-small", type: "button", title: d.command }, dpT("复制下载命令"));
        c.onclick = async () => { try { await navigator.clipboard.writeText(d.command); c.textContent = dpT("下载命令已复制"); } catch (e) { prompt(dpT("在终端里运行："), d.command); } };
        op.append(c);
      }
      if (!d.in_repo && d.link) op.append(el("a", { class: "btn-small dp-link", href: d.link, target: "_blank", rel: "noopener noreferrer", title: d.link }, dpT("下载链接")));
      if (d.source_page && d.source_page !== d.link) op.append(el("a", { class: "btn-small dp-link", href: d.source_page, target: "_blank", rel: "noopener noreferrer" }, dpT("来源页面")));
      op.append(msg);
      const name = el("span", { title: `${d.title}\n${dpT("引用：")}${d.citation}` });
      name.append(el("b", {}, pickLang(d, "title_zh") || d.title), el("br"), el("span", { class: "small" }, d.name));
      const lic = d.license.length > 36 ? d.license.slice(0, 36) + "…" : d.license;
      const licEl = d.license_url ? el("a", { href: d.license_url, target: "_blank", rel: "noopener noreferrer", title: d.license }, lic) : el("span", { title: d.license }, lic);
      return [name, d.use || d.kind, d.size, licEl, op];
    }), { left: 4 }));
  });
}

function dpRender() { dpRenderBuiltin(); dpRenderSamples(); dpRenderCatalog(); dpRenderSites(); }

// 兼容旧名字：其他脚本和测试调用 renderCatalog()
async function renderCatalog() {
  if (!$("dsCatalog")) return;
  try { DP_CATALOG = await post("/api/data/catalog", {}); }   // 服务器只有 POST 接口（以前用 GET，页面显示“没有这个页面”）
  catch (e) { const box = $("dsCatalog"); box.innerHTML = ""; box.append(el("p", { class: "msg err" }, e.message)); return; }
  dpRender();
}

// 界面文字的英文（切到英文时用；数据集名、用途说明由服务器给出英文版）
if (typeof I18N_DICT !== "undefined") Object.assign(I18N_DICT, {
  "所有分析页都从这里取数据。自己的 CSV / Excel 点右上角“导入文件”；也可以载入示例数据，或在下面生成模拟数据。":
    "Every analysis page takes its data from here. For your own CSV / Excel click “Import a file” at the top right; you can also load the sample data or simulate data below.",
  "导入自己的文件，或者先载入示例数据试一试。": "Import your own file, or load the sample data and try it out.",
  "还没有数据：导入自己的文件，或者先载入示例数据。": "No data yet: import your own file, or load the sample data.",
  "还没有自己的数据集：点右上角“导入文件”，或在上面生成模拟数据。下面的示例数据可以直接用来练习。":
    "You have no datasets of your own yet: click “Import a file” at the top right, or simulate one above. The sample data below is ready to practise with.",
  "份自己的数据": "of your own datasets", "份示例数据": "sample datasets", "示例数据": "Sample data",
  "用来练习的数据，不需要时可以移除": "Data to practise with; remove it when you don’t need it",
  "移除": "Remove", "移除全部示例": "Remove all sample data", "从列表里移除这份示例，要用时可以再载入": "Take this sample out of the list; you can load it again when you need it",
  "用来练习的模拟数据，答案已知。要用时才载入；教程和各页的“运行示例”会自己载入需要的那一份。":
    "Simulated data to practise with; the answers are known. It is loaded only when needed: the tutorials and “Run example” on each page load the one they use.",
  "这里的数据集在控制台运行期间可用；想下次打开还在，点下面“我的数据集”里的“保存到我的数据集”。示例数据不用保存，要用时再载入。":
    "These datasets are available while the console is running. To keep one for next time, click “Save to my datasets” under My datasets below. Sample data need not be saved; load it again when you need it.",
  "全部收起": "Collapse all", "全部展开": "Expand all", "关闭": "Close", "关闭（Esc）": "Close (Esc)",
  "按设定的过程和故障生成一份数据集": "Generate a dataset from a process and a fault",
  "各页正在使用的数据集": "Datasets used by every page", "数据集": "Datasets",
  "整理当前数据集": "Tidy current dataset",
  "一阶差分的分组列（可不选）": "Group column for differencing (optional)", "保留原列（差分放进新列“列名_diff”）": "Keep the original columns (differences go to new columns “name_diff”)",
  "所选列做一阶差分": "First difference of selected columns", "本行减上一行；按组时在每组内做，每组的第一行没有上一行，删去": "Each row minus the previous one; with groups, within each group, and the first row of every group (no previous row) is dropped",
  "（不分组）": "(no groups)",
  "内置数据集": "Built-in datasets", "真实公开数据，带出处和许可，即拿即用": "Real public data with source and license, ready to use",
  "系统自带的真实数据（美国 NIST 公有领域数据、NAB 的 MIT 许可数据），可以直接做研究、写进论文（请按“出处与引用”注明来源）。每份都写了用途和“怎么用”；点“载入”放进数据集列表，或直接点“用它分析…”“数据体检”。":
    "Real data shipped with the console (US NIST public-domain data, MIT-licensed NAB data) that you can use in research and papers (cite the source shown). Each has a purpose and a how-to; click Load, Analyse with…, or Health check.",
  "我的数据集": "My datasets", "保存在这台电脑上，下次打开还在": "Saved on this computer, kept between sessions",
  "示例数据（教学用）": "Sample data (for learning)", "模拟数据，故障位置已知，用来学会各页功能": "Simulated data with known faults, for learning each page",
  "公开数据集目录": "Public dataset catalogue",
  "开源 SPC / 过程监控数据：已放进仓库的、可下载的和只给链接的": "Open SPC / process-monitoring data: in the repository, downloadable, or link only",
  "“已在仓库”的点“载入”即可；“可下载”的点“下载到我的电脑”（只对许可允许、文件小的开放）或复制下载命令；文件大或许可不明的只给官方下载链接，请在浏览器里打开、读许可后自己下载，再用右上角“导入文件”导入。遵守各数据集的许可是使用者的责任。":
    "Datasets in the repository load with one click; downloadable ones have “Download to my computer” (only where the license allows and files are small) or a command; large or unclear-license ones only have the official link: open it, read the license, download, then use “Import a file”. Following each license is your responsibility.",
  "常用开源数据集网站": "Useful open-data websites",
  "已在仓库（内置），即拿即用": "In the repository (built-in), ready to use", "可下载（命令或网页一键下载）": "Downloadable (command or one click)",
  "只给下载链接（文件大或需在网页上读许可）": "Link only (large, or read the license on the page)",
  "适合研究": "Good for", "规模": "Size",
  "载入": "Load", "已载入": "Loaded", "下载到我的电脑": "Download to my computer", "复制下载命令": "Copy command", "下载命令已复制": "Command copied",
  "下载链接": "Download link", "来源页面": "Source page", "打开来源页面": "Open source page", "正在下载……": "Downloading…",
  "怎么用": "How to use it", "先看的列：": "Columns to start with: ", "时间列：": "time column: ", "标签列：": "label column: ",
  " 请注意：": " Note: ", "许可：": "License: ", "出处与引用：": "Source and citation: ", "引用：": "Cite: ", "数据体检": "Health check",
  "数据体检（本页）": "Data health check (this page)", "模拟": "Simulated",
  "内置": "Built-in", "示例": "Sample", "公开数据集": "Public dataset", "导入": "Imported",
  "网址和许可核对日期：": "URLs and licenses checked on ", "；许可可能变化，发表或分发前请再到来源页面核对。": "; licenses can change, check the source page before publishing or redistributing.",
  "个公开数据集": "public datasets", "仓库里": "in repo", "可下载": "downloadable", "只给链接": "link only",
  "份数据集，各页正在使用": "datasets in use by every page", "还没有数据集": "No datasets yet",
  "这个安装里没有内置数据文件（单独安装 spc-lab 时没有仓库的 datasets 目录）。": "This installation has no built-in data files (a stand-alone spc-lab install has no datasets folder).",
  "从官方来源下载": "Download from the official source", "遵守许可是使用者的责任。": "Following the license is your responsibility.",
  "在终端里运行：": "Run in a terminal:",
  "已自动保存到“我的数据集”": "Saved automatically to “My datasets”",
  "。关掉控制台也不会丢，下次打开自动放回。": ". It stays after you close the console and comes back next time.",
  "已导入，但还没保存：关掉控制台会丢失。": "Imported, but not saved yet: it will be lost when you close the console.",
  "“我的数据集”里已有内容相同的一份，没有重复保存": "“My datasets” already has an identical copy, so it was not saved again",
  "自动保存没成功：": "Automatic save failed: ", "已保存到“我的数据集”": "Saved to “My datasets”",
  "将要使用的生成参数": "Settings that will be used", "过程：": "Process: ", "故障：": "Fault: ", "生成参数": "Generation settings",
  "名称里写着“基线/在控/无故障”，但这份数据带故障。请改名称，或把故障改成“无故障”。": "The name says baseline / in control, but these data contain a fault. Change the name or set the fault to “No fault”.",
  "导入后自动保存到“我的数据集”（只新建，不覆盖已保存的数据）": "Save imports to “My datasets” automatically (adds new entries, never overwrites saved data)",
});

dpInitLayout();
dpInitAutoSave();
simDsInit();
document.addEventListener("pageshown", ev => { if (ev.detail.name === "data") renderCatalog(); });
onDatasets(() => { if (DP_CATALOG) dpRender(); });

// 换语言：已经画出来的数据列表、内置数据卡片、生成参数和保存说明用新语言重画
document.addEventListener("langchange", () => {
  if (typeof DATASETS !== "undefined" && $("dsList")) renderDatasetList(DATASETS);
  if ($("simDsSettings")) simDsRefresh();
  dpRender();
  if (typeof libRender === "function" && $("libNote")) libRender();
  if (previewId && $("dsPreview") && $("dsPreview").firstChild && DATASETS.some(d => d.id === previewId)) preview(previewId);   // 预览里的说明和结构图示有中英两份，用新语言重画
});
