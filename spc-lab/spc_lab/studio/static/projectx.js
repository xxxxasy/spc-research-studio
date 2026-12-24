"use strict";
// 项目导出：把整个研究项目带走。
//  (a) 保存项目文件 / 打开项目：一个 .spcproj.json 文件，放回数据、各页设置（含随机种子）、方法设计（自定义统计量）、
//      因果图、模拟页的控制图列表和最近结果、流程、报告、论文初稿，以及各页记在浏览器里的工作内容（流程图等）。
//  (b) 导出全部（zip）：代码 + 数据 + 图表 + 设置 + README + 复现脚本（服务器端 projectx.py 打包）。
//  (c) 论文初稿、报告、流程图：其他导出格式，各有自己的页面。
// 依赖 report.js（captureForms、projectFields、applyField、remapIds、PROJECT_HOOKS、REPORT、LAST_CALLS、svgPng、downloadBlob、b64ToBlob），
// common.js（$、el、post、tr、refreshDatasets），exportall.js（xaPageParams，可选）。右上角的“保存项目 / 打开项目”也走这里。

const PX_SKIP_PAGES = ["home", "help", "guide", "project"];
// 浏览器里记着的工作内容（键名形如 spcXxx.v1），其中已由别处存进项目的不重复存
const PX_STORAGE_SKIP = ["spcReport.v1", "spcFlows.v1", "spcCausal.v1"];
const pxEn = () => typeof LANG !== "undefined" && LANG === "en";
const pxT = (zh, en) => (pxEn() ? en : zh);

// ---------------------------------------------------------------- 额外的项目内容：因果图、浏览器里的工作内容
function pxInstallHooks() {
  if (typeof PROJECT_HOOKS === "undefined") return;
  PROJECT_HOOKS.causal = {
    save: () => {
      const t = $("causalText"); if (!t || !t.value.trim()) return null;
      let pos = null; try { pos = (JSON.parse(localStorage.getItem("spcCausal.v1") || "null") || {}).pos || null; } catch (e) { pos = null; }
      return { text: t.value, pos };
    },
    load: (s) => {
      if (!s || typeof s.text !== "string" || !s.text.trim()) return;
      try { localStorage.setItem("spcCausal.v1", JSON.stringify({ text: s.text, pos: s.pos || {} })); } catch (e) { /* 存不下就算了 */ }
      const t = $("causalText"); if (t) t.value = s.text;
      const b = $("causalParse"); if (b) setTimeout(() => b.click(), 50);
    },
  };
  PROJECT_HOOKS.storage = {
    save: () => {
      const out = {};
      try {
        for (let i = 0; i < localStorage.length; i++) {
          const k = localStorage.key(i);
          if (/^spc[A-Z][\w]*\.v\d+$/.test(k) && !PX_STORAGE_SKIP.includes(k)) out[k] = localStorage.getItem(k);
        }
      } catch (e) { /* 读不了就算了 */ }
      return Object.keys(out).length ? out : null;
    },
    load: (s) => {
      if (!s || typeof s !== "object") return;
      Object.entries(s).forEach(([k, v]) => {
        if (/^spc[A-Z][\w]*\.v\d+$/.test(k) && !PX_STORAGE_SKIP.includes(k) && typeof v === "string") {
          try { localStorage.setItem(k, v); } catch (e) { /* 存不下就算了 */ }
        }
      });
    },
  };
}

// 各页最近一次计算的结果（模拟、扫描、对比等），只作记录写进项目文件和压缩包
function pxResults() {
  const out = {};
  if (typeof xaPageParams !== "function") return out;
  ["sim", "sweep", "cmp", "cc", "analysis", "msa", "alarm", "forecast", "opt", "causal", "flow"].forEach(p => {
    try { const v = xaPageParams(p); if (v && (v.last || v.calls || v.registered)) out[p] = v; } catch (e) { /* 跳过 */ }
  });
  return out;
}

// ---------------------------------------------------------------- 组装项目内容
// opts.full：内置示例也写全部数据（项目 ZIP 要带 CSV）；默认项目文件里内置示例只写引用，打开时用本机那份（g4-05）
// 数据集分两处写：datasets 只有自己的数据；内置示例的引用（没有数据）单独放在 example_refs，而且只写页面设置、结果里用到的
function pxSplitExamples(proj) {
  const all = proj.datasets || [], refs = all.filter(d => d && d.example_ref);
  if (!refs.length) return proj;
  const { datasets: _d, ...rest } = proj, text = JSON.stringify(rest);
  return { ...proj, datasets: all.filter(d => !(d && d.example_ref)), example_refs: refs.filter(d => text.includes(JSON.stringify(d.id))) };
}
const pxAllDatasets = (proj) => [...(proj.datasets || []), ...(Array.isArray(proj.example_refs) ? proj.example_refs : [])];

async function pxBuildProject(opts = {}) {
  const data = await post("/api/project/export", opts.full ? {} : { examples: "ref" });
  let extras = { methods: [], papers: [] };
  try { extras = await post("/api/project/extras", {}); } catch (e) { /* 读不到就不带 */ }
  const hooks = {};
  if (typeof PROJECT_HOOKS !== "undefined")
    Object.entries(PROJECT_HOOKS).forEach(([k, h]) => { try { const v = h.save(); if (v != null) hooks[k] = v; } catch (e) { /* 跳过 */ } });
  return pxSplitExamples({
    format: typeof PROJECT_FORMAT !== "undefined" ? PROJECT_FORMAT : "spc-lab-project", version: 1,
    app: "SPC 科研控制台", saved: new Date().toISOString(),
    datasets: data.datasets, forms: typeof captureForms === "function" ? captureForms() : {}, hooks,
    report: typeof REPORT !== "undefined" ? REPORT : null, calls: typeof LAST_CALLS !== "undefined" ? LAST_CALLS : {},
    extras: { methods: extras.methods || [], papers: extras.papers || [] },
    results: pxResults(),
    page: (document.querySelector("section.tab:not(.hidden)") || { id: "tab-home" }).id.slice(4),
  });
}
function pxStamp() { return new Date().toISOString().slice(0, 16).replace(/[:T]/g, "-"); }
function pxSay(msg, text, cls) {
  if (!msg) return;
  msg.className = "msg" + (cls ? " " + cls : ""); msg.textContent = text;
  if (msg.id === "pxToast" && cls) { clearTimeout(msg._timer); msg._timer = setTimeout(() => msg.classList.add("hidden"), cls === "err" ? 20000 : 9000); }
}

async function pxSave(btn, msg) {
  if (btn) btn.disabled = true;
  pxSay(msg, pxT("正在保存项目…", "Saving the project…"));
  try {
    const proj = await pxBuildProject();
    const name = `${pxT("SPC项目", "SPC_project")}_${pxStamp()}.spcproj.json`;
    downloadBlob(new Blob([JSON.stringify(proj)], { type: "application/json" }), name);
    const n = proj.extras.methods.length, np = proj.extras.papers.length;
    pxSay(msg, pxT(`已保存项目：${proj.datasets.length} 份数据集、${n} 个自定义统计量、${np} 篇论文初稿、${(proj.report && proj.report.items || []).length} 项报告内容，以及各页设置和随机种子。`,
                   `Project saved: ${proj.datasets.length} datasets, ${n} custom statistics, ${np} paper drafts, ${(proj.report && proj.report.items || []).length} report items, plus page settings and random seeds.`), "ok");
    return proj;
  } catch (e) { pxSay(msg, e.message, "err"); return null; }
  finally { if (btn) btn.disabled = false; }
}

async function pxRestoreExtras(proj, mapping) {
  const ex = proj.extras || {};
  const methods = Array.isArray(ex.methods) ? ex.methods : [], papers = Array.isArray(ex.papers) ? ex.papers : [];
  if (!methods.length && !papers.length) return null;
  const code = methods.filter(m => m && m.kind === "code");
  let allow = false;
  if (code.length) {
    allow = confirm(pxT(
      `这个项目里有 ${code.length} 个用代码写的统计量：${code.map(m => m.name).join("、")}。\n代码会在你的电脑上运行。只有项目文件是你自己的或你信任的人给的，才点“确定”放回；点“取消”只放回公式写的统计量。`,
      `This project contains ${code.length} statistic(s) written as code: ${code.map(m => m.name).join(", ")}.\nCode runs on your computer. Click OK only if the project file is your own or from someone you trust; Cancel restores only formula statistics.`));
  }
  const r = await post("/api/project/restore_extras", { methods, papers, allow_code: allow });
  // 方法库变了：让模拟页的控制图下拉框和方法设计页的列表马上看到
  if (typeof methodRefreshSimMethods === "function") { try { await methodRefreshSimMethods(); } catch (e) { /* 下次再说 */ } }
  if (typeof methodLoadList === "function") { try { methodLoadList(); } catch (e) { /* 下次再说 */ } }
  return r;
}

async function pxOpen(file, btn, msg) {
  if (btn) btn.disabled = true;
  pxSay(msg, pxT("正在打开项目…", "Opening the project…"));
  try {
    if (file.size > 120 * 1024 * 1024) throw new Error(tr("项目文件超过 120 MB"));
    let proj;
    try { proj = JSON.parse(await file.text()); } catch (e) { throw new Error(tr("这不是 SPC 控制台的项目文件")); }
    if (!proj || proj.format !== (typeof PROJECT_FORMAT !== "undefined" ? PROJECT_FORMAT : "spc-lab-project")) throw new Error(tr("这不是 SPC 控制台的项目文件"));
    const r = await post("/api/project/import", { format: proj.format, version: proj.version, datasets: pxAllDatasets(proj) });
    const mapping = r.mapping || {};
    await refreshDatasets();
    let extra = null, extraErr = "";
    try { extra = await pxRestoreExtras(proj, mapping); } catch (e) { extraErr = e.message; }
    await projectRestoreForms(proj, mapping);     // report.js：放回各页设置，最后再核对一遍数据集下拉框
    if (proj.report && Array.isArray(proj.report.items) && typeof REPORT !== "undefined") {
      REPORT = remapIds(proj.report, mapping); repSave(); repInitFields(); repRender();
    }
    Object.entries(proj.calls || {}).forEach(([k, v]) => { LAST_CALLS[k] = remapIds(v, mapping); });
    if (typeof repIndexCalls === "function") repIndexCalls();
    const reused = (r.reused || []).length;
    const parts = [pxT(`已打开项目：放回 ${r.added.length} 份数据集${reused ? `（另有 ${reused} 份内置示例用本机已有的那份）` : ""}，恢复了各页设置（含随机种子）`,
                       `Project opened: ${r.added.length} datasets restored${reused ? ` (${reused} built-in examples use the copy already here)` : ""}, page settings (with random seeds) restored`)];
    if (extra) {
      const m = extra.methods || {}, p = extra.papers || {};
      if ((m.restored || []).length) parts.push(pxT(`放回 ${m.restored.length} 个自定义统计量`, `${m.restored.length} custom statistics restored`));
      const codeSkipped = (m.skipped || []).filter(x => x.why === "code").length;
      if (codeSkipped) parts.push(pxT(`${codeSkipped} 个代码写的统计量没有放回`, `${codeSkipped} code statistics not restored`));
      if ((p.restored || []).length) parts.push(pxT(`放回 ${p.restored.length} 篇论文初稿`, `${p.restored.length} paper drafts restored`));
    }
    const same = (r.same_data || []).length, ren = r.renamed || [];
    if (same) parts.push(pxT(`${same} 份数据集本机已有完全相同的一份，直接用本机那份（没有重复放）`, `${same} datasets already exist here with identical contents and were reused (not duplicated)`));
    if (ren.length) parts.push(pxT(`${ren.length} 份和本机已有的数据集同名但内容不同，放回时改了名：${ren.map(x => `“${x.from}”→“${x.to}”`).join("、")}`,
                                   `${ren.length} datasets share a name with different data here and were renamed: ${ren.map(x => `“${x.from}” → “${x.to}”`).join(", ")}`));
    let text = parts.join(pxT("，", ", ")) + pxT("。在各页点计算按钮即可按原设置重算。", ". Click the compute button on each page to recompute with the same settings.");
    if ((r.warnings || []).length) text += " " + r.warnings.join(pxT("；", "; "));
    const errs = [...(r.errors || []), ...(extra ? [...(extra.methods.errors || []), ...(extra.papers.errors || [])] : []), ...(extraErr ? [extraErr] : [])];
    if (errs.length) text += " " + pxT("有的内容没能放回：", "Some items could not be restored: ") + errs.join(pxT("；", "; "));
    pxSay(msg, text, errs.length ? "err" : "ok");
    document.dispatchEvent(new CustomEvent("projectloaded", { detail: { project: proj, mapping } }));
    return proj;
  } catch (e) { pxSay(msg, e.message, "err"); return null; }
  finally { if (btn) btn.disabled = false; }
}

// ---------------------------------------------------------------- 导出全部（zip）
// 旧结果（参数改了没重算、这次没算成、正在算）里的图：结果区带 rs-stale / rs-busy 标记，不打进压缩包，只计个数
let PX_STALE_SKIPPED = 0;
function pxSvgUsable(svg) {
  if (svg.closest(".xa-overlay") || svg.closest("button")) return false;
  if (svg.closest(".rs-stale, .rs-busy")) { PX_STALE_SKIPPED++; return false; }
  const sec = svg.closest("section.tab");
  // 只有页面本身被隐藏不算（别的页面上的图也要导出）；页面里被隐藏的部分跳过
  let n = svg.parentElement;
  while (n && n !== sec) { if (n.classList && n.classList.contains("hidden")) return false; n = n.parentElement; }
  return true;
}
function pxCollectFigures() {
  const out = [], seen = new Set();
  PX_STALE_SKIPPED = 0;
  const push = (page, title, s) => { if (!s || seen.has(s)) return; seen.add(s); out.push({ page, title, svg: s }); };
  document.querySelectorAll("section.tab").forEach(sec => {
    const page = sec.id.replace(/^tab-/, "");
    if (PX_SKIP_PAGES.includes(page)) return;
    sec.querySelectorAll(".figure").forEach(f => {
      const svg = f.querySelector("svg"); if (!svg || !pxSvgUsable(svg)) return;
      const t = f.querySelector(".ftitle > span");
      try { push(page, (t && t.textContent.trim()) || "", svgString(svg)); } catch (e) { /* 跳过 */ }
    });
    sec.querySelectorAll("svg[viewBox]").forEach(svg => {
      if (svg.closest(".figure")) return;
      const vb = (svg.getAttribute("viewBox") || "").trim().split(/[\s,]+/).map(Number);
      if (!(vb[2] >= 200 && vb[3] >= 60) || !pxSvgUsable(svg)) return;
      const panel = svg.closest(".panel"), h = panel && panel.querySelector("h2, h3");
      try { push(page, (h && h.textContent.trim()) || "", svgString(svg)); } catch (e) { /* 跳过 */ }
    });
  });
  if (typeof REPORT !== "undefined" && REPORT && Array.isArray(REPORT.items)) {
    REPORT.items.forEach(it => (it.blocks || []).forEach(b => { if (b.type === "figure" && b.svg) push("report", b.title || it.title || "", b.svg); }));
  }
  return out;
}

async function pxZip(btn, msg, opts = {}) {
  if (btn) btn.disabled = true;
  try {
    pxSay(msg, pxT("正在收集项目内容…", "Collecting the project…"));
    const project = await pxBuildProject({ full: true });
    const figs = pxCollectFigures();
    const dpi = typeof repDpi === "function" ? repDpi() : 300, width = typeof repWidth === "function" ? repWidth() : 16;
    const figures = [];
    for (let i = 0; i < figs.length; i++) {
      const f = { page: figs[i].page, title: figs[i].title, svg: figs[i].svg };
      if (opts.png !== false && typeof svgPng === "function") {
        pxSay(msg, pxT(`正在画图片 ${i + 1}/${figs.length}…`, `Rendering figure ${i + 1}/${figs.length}…`));
        try { f.png = bytesToB64(await svgPng(figs[i].svg, dpi, width)); } catch (e) { /* 只留 SVG */ }
      }
      figures.push(f);
    }
    // 复现脚本默认不运行用代码写的统计量：先列出名字，用户确认后才让脚本默认登记它们
    const code = ((project.extras && project.extras.methods) || []).filter(m => m && m.kind === "code");
    let allowCode = false;
    if (code.length) {
      allowCode = confirm(pxT(
        `项目里有 ${code.length} 个用代码写的统计量：${code.map(m => m.name).join("、")}。\n压缩包里的复现脚本（code/reproduce.py）运行时会在电脑上执行这些代码。点“确定”让脚本默认一起重算；点“取消”则默认不运行它们（以后可以用 --allow-code 手动打开）。复现脚本只重放控制图、ARL、统计分析等纯计算，不会导入插件、写别的文件或联网。`,
        `The project contains ${code.length} statistic(s) written as code: ${code.map(m => m.name).join(", ")}.\nThe reproduction script (code/reproduce.py) in the ZIP would run this code on the computer. Click OK to let the script rerun them by default; Cancel leaves them off (you can turn them on later with --allow-code). The script only replays pure computations such as control charts, ARL and statistical analyses; it never imports plugins, writes other files or uses the network.`));
    }
    pxSay(msg, pxT("正在打包…", "Packing…"));
    const r = await post("/api/project/zip", { project, figures, lang: pxEn() ? "en" : "zh", allow_code: allowCode });
    pxSay(msg, pxT("正在保存…", "Saving…"));
    // 等保存结果出来再写提示：取消了或没存成照实说，不写“已下载”
    const sv = await downloadBlob(b64ToBlob(r.base64, "application/zip"), r.filename, { notice: false });
    const svText = typeof saveResultText === "function" ? saveResultText(sv) : "";
    if (!sv || !sv.ok) { pxSay(msg, svText || pxT("文件没有存成。", "The file was not saved."), sv && sv.cancelled ? "" : "err"); return null; }
    const kb = Math.max(1, Math.round(r.bytes / 1024));
    const skipped = PX_STALE_SKIPPED;
    pxSay(msg, pxT(`已导出 ${r.filename}（${kb} KB，${r.files.length} 个文件，${figures.length} 张图，${r.seeds.length} 个随机种子）。`,
                   `Exported ${r.filename} (${kb} KB, ${r.files.length} files, ${figures.length} figures, ${r.seeds.length} random seeds).`)
      + (skipped ? pxT(` 有 ${skipped} 张图是旧结果（参数改了还没重算或这次没算成），没有放进去；重算后再导出。`,
                       ` ${skipped} figure(s) were out of date (settings changed or the last run failed) and were left out; recalculate and export again.`) : "")
      + (r.errors.length ? pxT(" 没能导出的见 README.md。", " See README.md for items that could not be exported.") : "")
      + (svText ? " " + svText : ""), r.errors.length || skipped ? "err" : "ok");
    return r;
  } catch (e) { pxSay(msg, e.message, "err"); return null; }
  finally { if (btn) btn.disabled = false; }
}

// ---------------------------------------------------------------- 页面
function pxCard(title, desc, iconName) {
  const c = el("div", { class: "panel pxcard" });
  const h = el("h2", {});
  if (typeof icon === "function") h.append(icon(iconName));
  h.append(document.createTextNode(title));
  c.append(h);
  if (desc) c.append(el("p", { class: "small" }, desc));
  return c;
}
function pxList(items) { const ul = el("ul", { class: "small pxlist" }); items.forEach(t => ul.append(el("li", {}, t))); return ul; }

function pxRender() {
  const box = $("projectBox"); if (!box) return;
  box.innerHTML = "";
  box.setAttribute("data-noi18n", "");
  const grid = el("div", { class: "grid2" });
  const left = el("div"), right = el("div");

  // (a) 项目文件
  const a = pxCard(pxT("1. 保存项目文件 / 打开项目", "1. Save / open a project file"),
    pxT("一个文件装下整个项目，以后在这台或别的电脑上打开，就能接着做或复现。右上角“项目文件”菜单里的“保存项目”“打开项目”和这里一样。",
        "One file holds the whole project; open it later on this or another computer to continue or reproduce. Save project / Open project in the Project file menu at the top right do the same."), "file");
  a.append(pxList(pxT(
    ["全部数据集（模拟、导入和生成的都在）", "各页的设置和随机种子", "方法设计：保存过的自定义统计量（公式或代码）", "因果图（方程和节点位置）",
     "仿真实验：控制图列表、最近一次模拟和扫描的设置与结果", "一键流程、报告内容、论文初稿", "各页记在浏览器里的工作内容（如流程图文字）"],
    ["All datasets (simulated, imported and generated)", "Settings and random seeds of every page", "Method design: saved custom statistics (formula or code)",
     "Causal graph (equations and node positions)", "Simulation: chart list and the settings and results of the latest simulation and sweep",
     "One-click flows, report items and paper drafts", "Work kept in the browser by each page (such as diagram text)"])));
  a.append(el("p", { class: "small" }, pxT("不包括 AI 密钥。打开别人给的项目时，用代码写的统计量会先问你再放回。",
    "AI keys are never included. When opening someone else's project, statistics written as code are restored only after you confirm.")));
  const aActs = el("div", { class: "actions" });
  const bSave = el("button", { class: "primary", type: "button", id: "pxSave" }, pxT("保存项目文件", "Save project file"));
  const bOpen = el("button", { type: "button", id: "pxOpen" }, pxT("打开项目", "Open project"));
  const aMsg = el("div", { class: "msg", id: "pxMsg" });
  bSave.onclick = () => pxSave(bSave, aMsg);
  bOpen.onclick = () => pxPickFile(bOpen, aMsg);
  aActs.append(bSave, document.createTextNode(" "), bOpen);
  a.append(aActs, aMsg);
  left.append(a);

  // (b) 导出全部（zip）
  const b = pxCard(pxT("2. 导出全部（zip）", "2. Export everything (zip)"),
    pxT("把项目打成一个压缩包，发给合作者、投稿时作为补充材料，或自己存档。", "Pack the project into one zip to share with co-authors, attach as supplementary material, or archive."), "export");
  b.append(pxList(pxT(
    ["code/：自定义统计量、因果模型、流程图文字和复现脚本 reproduce.py", "data/：每份数据集一个 CSV", "figures/：控制台里显示的每张图（SVG 和 PNG）",
     "settings/：各页设置、最近一次计算和全部随机种子", "paper/：论文初稿（Markdown）", "README.md：每个文件是什么、怎么复现", "project.spcproj.json：项目文件本身"],
    ["code/: custom statistics, causal model, diagram text and the reproduce.py script", "data/: one CSV per dataset", "figures/: every chart shown in the console (SVG and PNG)",
     "settings/: page settings, latest computations and all random seeds", "paper/: paper drafts (Markdown)", "README.md: what each file is and how to reproduce", "project.spcproj.json: the project file itself"])));
  const pngLab = el("label", { class: "check" });
  const png = el("input", { type: "checkbox", id: "pxPng" }); png.checked = true;
  pngLab.append(png, document.createTextNode(" " + pxT("图片另存 PNG（按“报告与项目”页设置的分辨率）", "Also save PNG images (at the resolution set on the Report page)")));
  const bZip = el("button", { class: "primary", type: "button", id: "pxZip" }, pxT("导出全部（zip）", "Export everything (zip)"));
  const bMsg = el("div", { class: "msg", id: "pxZipMsg" });
  bZip.onclick = () => pxZip(bZip, bMsg, { png: png.checked });
  const bActs = el("div", { class: "actions" }); bActs.append(bZip);
  b.append(pngLab, bActs, bMsg);
  right.append(b);

  // (c) 其他导出格式
  const c = pxCard(pxT("3. 其他导出格式", "3. Other export formats"),
    pxT("论文初稿和报告是项目的两种导出格式，各有自己的页面。", "The paper draft and the report are two export formats of the project, each on its own page."), "paper");
  const opts = [
    ["paper", pxT("论文初稿", "Paper draft"), pxT("按章写初稿，图表公式自动编号，导出 LaTeX、Markdown 或 Word。", "Write chapter by chapter with automatic numbering; export LaTeX, Markdown or Word.")],
    ["report", pxT("报告（Word / PDF）", "Report (Word / PDF)"), pxT("把收集的结果和智能解读导出成 Word、PDF 或网页文件。", "Export collected results and interpretations as Word, PDF or a web page.")],
    ["diagram", pxT("流程图与技术路线图", "Diagrams"), pxT("技术路线图、监控流程图，导出 SVG / PNG。", "Research roadmaps and monitoring flowcharts as SVG / PNG.")],
  ];
  opts.forEach(([go, t, d]) => {
    const row = el("div", { class: "pxopt" });
    const btn = el("button", { type: "button", class: "btn-small" }, t);
    btn.onclick = () => goPage(go);
    row.append(btn, el("span", { class: "small" }, " " + d));
    c.append(row);
  });
  c.append(el("p", { class: "small" }, pxT("只要某一页的图和表：用那一页标题下的“一键导出本页全部图表和数据”。",
    "For one page only, use “Export all figures and data on this page” under that page's title.")));
  right.append(c);

  grid.append(left, right);
  box.append(grid);
}

let PX_FILE = null;
function pxPickFile(btn, msg) {
  if (!PX_FILE) {
    PX_FILE = el("input", { type: "file", accept: ".json,.spcproj", class: "hidden", id: "pxFile" });
    document.body.append(PX_FILE);
  }
  PX_FILE.onchange = () => { const f = PX_FILE.files[0]; PX_FILE.value = ""; if (f) pxOpen(f, btn, msg || pxToast()); };
  PX_FILE.click();
}

// 顶栏按钮的提示：页面上没有消息框时，在顶栏下面显示几秒
function pxToast() {
  let t = $("pxToast");
  if (!t) {
    // 位置在 align.css（.px-toast）：紧贴顶栏下沿、和顶栏右侧按钮右对齐
    t = el("div", { id: "pxToast", class: "msg px-toast", role: "status", "aria-live": "polite" });
    document.body.append(t);
  }
  t.classList.remove("hidden");
  clearTimeout(t._timer);
  t._timer = setTimeout(() => t.classList.add("hidden"), 20000);
  t.onclick = () => t.classList.add("hidden");
  return t;
}

function pxStyle() {
  if ($("pxStyle")) return;
  const st = document.createElement("style"); st.id = "pxStyle";
  st.textContent = ".pxcard h2{display:flex;align-items:center;gap:8px}.pxlist{margin:6px 0 10px 18px;line-height:1.7}" +
    ".pxopt{display:flex;align-items:baseline;gap:8px;margin:8px 0;flex-wrap:wrap}" +
    ".helpmenu{position:relative;display:inline-flex;align-items:center}.helpmenu-list{position:absolute;right:0;top:calc(100% + var(--pop-gap,4px));z-index:8000;" +
    "max-height:calc(100vh - var(--topbar-h,64px) - 16px);max-width:calc(100vw - 16px);overflow:auto;box-sizing:border-box;" +
    "background:var(--surface);border:1px solid var(--line);border-radius:0;box-shadow:var(--shadow-2);padding:4px;min-width:170px;display:flex;flex-direction:column}" +
    ".helpmenu-list.hidden{display:none}.helpmenu-list button{display:flex;align-items:center;width:100%;background:none;border:0;text-align:left;padding:7px 10px;border-radius:0;cursor:pointer;font:inherit;color:inherit;white-space:nowrap}" +
    ".helpmenu-list button:hover,.helpmenu-list button:focus{background:var(--soft)}.topactions{display:flex;gap:6px;align-items:center;flex-wrap:nowrap;flex:none}";
  document.head.append(st);
}

// 右上角：“项目”菜单（保存项目、打开项目）和“帮助”菜单
function pxTopbar() {
  const s = $("topProjSave"), o = $("topProjOpen");
  if (s) s.onclick = () => pxSave(s, pxToast());
  if (o) o.onclick = () => pxPickFile(o, null);
  // 顶栏的两个下拉菜单：“项目”（保存、打开）和“帮助”
  const menus = [["projMenuBtn", "projMenu", "#projMenuWrap"], ["helpMenuBtn", "helpMenu", "#helpMenuWrap"]];
  const closers = [];
  menus.forEach(([bid, mid, wrapSel]) => {
    const mb = $(bid), menu = $(mid);
    if (!mb || !menu) return;
    const setOpen = (open) => { menu.classList.toggle("hidden", !open); mb.setAttribute("aria-expanded", open ? "true" : "false"); };
    closers.push(setOpen);
    mb.onclick = (e) => { e.stopPropagation(); const open = menu.classList.contains("hidden"); closers.forEach(f => f(false)); setOpen(open); };
    menu.addEventListener("click", () => setOpen(false));
    document.addEventListener("click", (e) => { if (!menu.classList.contains("hidden") && !e.target.closest(wrapSel)) setOpen(false); });
    document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !menu.classList.contains("hidden")) { setOpen(false); mb.focus(); } });
  });
  // “报告与项目”页原来的两个按钮也换成完整版（多存方法设计、因果图、论文初稿等）
  const rs = $("projSave"), rf = $("projFile");
  if (rs) rs.onclick = () => pxSave(rs, $("projMsg"));
  if (rf) rf.onchange = () => { const f = rf.files[0]; rf.value = ""; if (f) pxOpen(f, $("projOpen"), $("projMsg")); };
}

function projectxInit() {
  pxStyle();
  pxInstallHooks();
  pxTopbar();
  pxRender();
  document.addEventListener("langchange", pxRender);
}

if (typeof document !== "undefined" && typeof module === "undefined") {
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", projectxInit);
  else projectxInit();
}
if (typeof module !== "undefined") module.exports = { pxCollectFigures, pxBuildProject, pxSplitExamples, pxAllDatasets, PX_STORAGE_SKIP };
