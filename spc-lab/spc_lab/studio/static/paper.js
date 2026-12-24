"use strict";
// 论文导出：左边章节目录，右边可编辑的章节内容（段落、小标题、公式、图、表、引用），
// 可从“ARL 校准与扫描”“方法设计”“数据体检”“统计分析 / 质量控制图”“论文复现”的结果自动填入；图表公式自动编号，[[fig:键]] 交叉引用，[@键] 引用文献；
// 导出 LaTeX 项目（Overleaf 压缩包，默认）、Markdown（Pandoc）、Word（原生公式）；PDF 只做打印预览。
// 另有“文献核查”（默认关闭，只发送检索词）和“写引言”（只引用研究笔记本里的文献，逐条核对）。
// 依赖 common.js（$、el、post、getJSON、busy、fail、table、svgString）；report.js 的 svgToCanvas 等用于把图画成位图（可选）。
(function () {
  const TYPE_NAMES = { heading: "小标题", paragraph: "段落", equation: "公式", figure: "图", table: "表", citation: "引用" };
  const KIND_OF = { figure: "fig", table: "tab", equation: "eq" };
  const PREFIX = { fig: "图", tab: "表", eq: "式" };
  const S = { list: [], chapters: [], paper: null, chapter: "intro", dirty: false, numbering: null, inited: false };

  // ---------------------------------------------------------------- 小工具
  const btn = (text, cls = "btn-small", title) => { const b = el("button", { class: cls }, text); if (title) b.title = title; return b; };
  const field = (label, input) => { const d = el("div"); d.append(labelFor(label, input), input); return d; };
  const inputBox = (v, attrs = {}) => { const i = el("input", attrs); i.value = v ?? ""; return i; };
  const areaBox = (v, rows = 4, attrs = {}) => { const t = el("textarea", { rows: String(rows), ...attrs }); t.value = v ?? ""; return t; };
  const setMsg = (m, text, err) => { m.className = "msg" + (err ? " err" : ""); m.textContent = text || ""; };
  // slot：重画（render）后还要接着显示的提示框。保存后整页会重画，“已保存”记在 S.flash 里，带到新建的同名框
  // （以前提示写进旧框，随即被重画清掉，看不到“已保存”）
  const msgEl = (slot) => {
    const d = el("div", { class: "msg" });
    if (slot) { d.dataset.slot = slot; if (S.flash && S.flash.slot === slot) { setMsg(d, S.flash.text); S.flash = null; } }
    return d;
  };
  // 保存文件，返回保存结果（{ok, cancelled, path, …}）：调用处按结果写提示，不在取消或失败时说“已导出”
  function saveBlob(blob, name) {
    if (typeof downloadBlob === "function") return downloadBlob(blob, name, { notice: false });
    const a = el("a", { href: URL.createObjectURL(blob), download: name }); document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 3000);
    return Promise.resolve({ ok: true, mode: "browser", name });
  }
  function saveB64(b64, name, mime) {
    const s = atob(b64), a = new Uint8Array(s.length);
    for (let i = 0; i < s.length; i++) a[i] = s.charCodeAt(i);
    return saveBlob(new Blob([a], { type: mime }), name);
  }
  function saidSaved(m, r, okText) {
    const txt = typeof saveResultText === "function" ? saveResultText(r) : "";
    if (r && r.ok) { setMsg(m, okText + (txt ? "。" + txt : "")); return true; }
    m.className = "msg" + (r && r.cancelled ? "" : " err"); m.textContent = txt || "文件没有存成。";
    return false;
  }
  const svgUrl = (svg) => "data:image/svg+xml;charset=utf-8," + encodeURIComponent(svg);
  const safeHref = (u) => (/^https?:\/\//i.test(String(u || "")) ? String(u) : "");
  const chapter = () => S.paper && S.paper.chapters.find(c => c.key === S.chapter);
  const markDirty = () => { S.dirty = true; const d = $("paperDirty"); if (d) d.textContent = "（有未保存的修改）"; };

  function style() {
    if (document.getElementById("paper-style")) return;
    const st = el("style", { id: "paper-style" });
    st.textContent = `
.paper-top { display:flex; flex-wrap:wrap; gap:8px; align-items:flex-end; }
.paper-top > div { min-width:160px; }
.paper-grid { display:grid; grid-template-columns:220px minmax(0,1fr); gap:16px; align-items:start; }
@media (max-width:1000px) { .paper-grid { grid-template-columns:1fr; } }
.paper-outline button { display:flex; justify-content:space-between; width:100%; text-align:left; margin:2px 0; }
.paper-outline button.on { border-color:var(--accent); font-weight:600; }
.paper-outline .paper-count { color:var(--muted); font-size:12px; }
.paper-block { border:1px solid var(--line); border-radius:0; padding:8px 10px; margin:8px 0; background:var(--panel); }
.paper-bhead { display:flex; gap:6px; align-items:center; font-size:12px; color:var(--muted); margin-bottom:4px; }
.paper-bhead .paper-num { font-weight:600; color:var(--ink); }
.paper-bhead .paper-sp { flex:1; }
.paper-block textarea, .paper-block input { width:100%; box-sizing:border-box; }
.paper-block img { max-width:100%; max-height:320px; display:block; margin:6px auto; background:var(--surface); }
.paper-add { display:flex; flex-wrap:wrap; gap:6px; margin:8px 0; }
.paper-note { font-size:12px; color:var(--muted); }
.paper-next { margin:4px 0 8px; padding:6px 10px; border-left:3px solid var(--accent); background:var(--panel); font-size:13px; }
.paper-warn { color:var(--bad); font-size:12px; }
.paper-res { margin-top:8px; }
.paper-res table { font-size:12px; }
.paper-drop li { margin:4px 0; }
.paper-intro-p { white-space:pre-wrap; border-left:3px solid var(--line); padding-left:8px; margin:6px 0; }
.paper-prov { font-size:11px; color:var(--muted); }
.paper-fmts { display:flex; flex-direction:column; gap:4px; margin:6px 0 8px; }
.paper-fmt { display:grid; grid-template-columns:auto 190px minmax(0,1fr); gap:8px; align-items:baseline; padding:5px 8px; border:1px solid var(--line); border-radius:0; cursor:pointer; }
.paper-fmt:has(input:checked) { border-color:var(--accent); background:var(--panel); }
.paper-fmt-name { font-weight:600; }
.paper-fmt-note { font-size:12px; color:var(--muted); }
.paper-fmt-preview .paper-fmt-name { font-weight:normal; }
@media (max-width:700px) { .paper-fmt { grid-template-columns:auto 1fr; } .paper-fmt-note { grid-column:2; } }
`;
    document.head.append(st);
  }

  // ---------------------------------------------------------------- 读写
  async function loadList() {
    const r = await post("/api/paper/list", {});
    S.list = r.papers; S.chapters = r.chapters;
  }
  async function openPaper(id) {
    const r = await post("/api/paper/get", { id });
    S.paper = r.paper; S.numbering = r.numbering; S.dirty = false;
  }
  async function newPaper() {
    const r = await post("/api/paper/save", { paper: { title: "未命名论文", lang: "zh" } });
    S.paper = r.paper; S.numbering = r.numbering; S.dirty = false; S.chapter = "intro";
    await loadList();
  }
  async function savePaper(m, note) {
    const r = await post("/api/paper/save", { paper: S.paper });
    S.paper = r.paper; S.numbering = r.numbering; S.dirty = false;
    await loadList();
    if (m) {
      const text = "已保存" + (r.notes && r.notes.length ? "：" + r.notes.join("；") : "") + "。" + (note ? " " + note : "");
      setMsg(m, text);
      if (m.dataset && m.dataset.slot) S.flash = { slot: m.dataset.slot, text };
    }
  }

  // 本地编号（显示用）：与服务端规则相同，按出现顺序
  function localNumbers() {
    const out = {}, cnt = { fig: 0, tab: 0, eq: 0 };
    if (!S.paper) return out;
    S.paper.chapters.forEach(ch => ch.blocks.forEach(b => {
      const k = KIND_OF[b.type];
      if (k) { cnt[k] += 1; out[b.key || `__${ch.key}_${cnt[k]}`] = cnt[k]; b.__n = cnt[k]; }
    }));
    return out;
  }

  // ---------------------------------------------------------------- 页面骨架
  function render() {
    const box = $("paperBox"); if (!box) return;
    box.innerHTML = "";
    box.append(topBar());
    if (!S.paper) {
      const p = el("div", { class: "panel" });
      p.append(el("p", {}, "还没有打开论文。点“新建论文”开始，或从上面的列表里选一篇。"));
      box.append(p);
      return;
    }
    const grid = el("div", { class: "paper-grid" });
    grid.append(outline(), editor());
    box.append(grid, toolsPanel(), exportPanel(), litPanel(), introPanel());
  }

  function topBar() {
    const p = el("div", { class: "panel", "data-open": "" });
    p.append(el("h2", {}, "论文初稿"));
    p.append(el("p", { class: "small" }, "左边选章节，右边直接编辑。图、表、公式自动编号；正文里写 [[fig:键]]、[[tab:键]]、[[eq:键]] 交叉引用，写 [@键] 引用研究笔记本里的文献。所有自动填入的数字都注明出处（哪次运行、随机种子、配置指纹、时间）。"));
    const top = el("div", { class: "paper-top" });
    const sel = el("select");
    sel.append(el("option", { value: "" }, S.list.length ? "（选择一篇论文）" : "（还没有论文）"));
    S.list.forEach(x => sel.append(el("option", { value: x.id }, `${x.title}（${x.updated}）`)));
    if (S.paper) sel.value = S.paper.id;
    const m = msgEl("top");
    sel.onchange = async () => {
      if (!sel.value) return;
      if (S.dirty && !confirm("当前论文有未保存的修改，确定切换吗？")) { sel.value = S.paper ? S.paper.id : ""; return; }
      try { await openPaper(sel.value); render(); } catch (e) { setMsg(m, e.message, true); }
    };
    const bNew = btn("新建论文", "");
    bNew.onclick = async () => {
      try {
        await newPaper(); S.justCreated = true; render();
        // 新建后把“自动填入”和“导出”两个面板展开（即使以前被收起过），并在“自动填入”里提示下一步
        setTimeout(() => ["paperTools", "paperExport"].forEach(id => { const b = $(id); if (b && b._pu) b._pu.set(true); }), 80);
      } catch (e) { setMsg(m, e.message, true); }
    };
    top.append(field("论文", sel), bNew);
    if (S.paper) {
      const title = inputBox(S.paper.title, { maxlength: "300" });
      title.oninput = () => { S.paper.title = title.value; markDirty(); };
      const author = inputBox(S.paper.author, { maxlength: "300", placeholder: "作者（可留空）" });
      author.oninput = () => { S.paper.author = author.value; markDirty(); };
      const lang = el("select");
      [["zh", "中文"], ["en", "English"]].forEach(([v, t]) => lang.append(el("option", { value: v }, t)));
      lang.value = S.paper.lang || "zh";
      lang.onchange = () => { S.paper.lang = lang.value; markDirty(); };
      const bSave = btn("保存", "");
      bSave.onclick = async () => { busy(bSave, m, "正在保存……"); try { await savePaper(m); bSave.disabled = false; render(); } catch (e) { fail(bSave, m, e); } };
      const bDel = btn("删除这篇", "btn-small");
      bDel.onclick = async () => {
        if (!confirm(`确定删除“${S.paper.title}”吗？删除后不能恢复。`)) return;
        try { await post("/api/paper/delete", { id: S.paper.id }); S.paper = null; await loadList(); render(); } catch (e) { setMsg(m, e.message, true); }
      };
      top.append(field("标题", title), field("作者", author), field("语言", lang), bSave, bDel, el("span", { id: "paperDirty", class: "paper-note" }, S.dirty ? "（有未保存的修改）" : ""));
    }
    p.append(top, m);
    return p;
  }

  function outline() {
    const p = el("div", { class: "panel paper-outline", "data-open": "" });
    p.append(el("h3", {}, "章节"));
    S.paper.chapters.forEach(ch => {
      const b = el("button", { class: ch.key === S.chapter ? "on" : "" });
      b.append(el("span", {}, ch.title), el("span", { class: "paper-count" }, ch.key === "references" ? "自动" : String(ch.blocks.length)));
      b.onclick = () => { S.chapter = ch.key; render(); };
      p.append(b);
    });
    return p;
  }

  // ---------------------------------------------------------------- 章节编辑
  function editor() {
    const ch = chapter();
    const p = el("div", { class: "panel" });
    const t = inputBox(ch.title, { maxlength: "120" });
    t.oninput = () => { ch.title = t.value; markDirty(); };
    p.append(field("章节标题", t));
    if (ch.key === "references") {
      p.append(el("p", { class: "small" }, "参考文献自动生成：导出时只列出正文里用 [@键] 或“引用”块引用到的文献（来自研究笔记本的文献卡片），LaTeX 压缩包里的 refs.bib 也只含这些条目。不在卡片里的键不会写进去，并在导出提示里列出。"));
      return p;
    }
    localNumbers();
    if (!ch.blocks.length) p.append(el("p", { class: "paper-note" }, "这一章还是空的：用下面的按钮添加内容，或用“自动填入”。"));
    ch.blocks.forEach((b, i) => p.append(blockView(ch, b, i)));
    const add = el("div", { class: "paper-add" });
    const mk = (type, text) => {
      const x = btn("＋ " + text);
      x.onclick = () => {
        const nb = { type };
        if (type === "paragraph" || type === "heading") nb.text = "";
        if (type === "equation") nb.latex = "";
        if (type === "table") { nb.caption = ""; nb.headers = ["列 1", "列 2"]; nb.rows = [["", ""]]; }
        if (type === "citation") nb.keys = [];
        if (type === "figure") return pickSvg(svg => { ch.blocks.push({ type, caption: "", svg }); markDirty(); render(); });
        ch.blocks.push(nb); markDirty(); render();
      };
      return x;
    };
    add.append(mk("paragraph", "段落"), mk("heading", "小标题"), mk("equation", "公式"), mk("table", "表格"), mk("figure", "图（选 SVG 文件）"), mk("citation", "引用"));
    p.append(add);
    return p;
  }

  function pickSvg(cb) {
    const f = el("input", { type: "file", accept: ".svg,image/svg+xml" });
    f.onchange = () => {
      const file = f.files[0]; if (!file) return;
      if (file.size > 6 * 1024 * 1024) return alert("SVG 文件超过 6 MB");
      file.text().then(t => (/<svg[\s>]/.test(t) ? cb(t) : alert("这不是 SVG 文件")));
    };
    f.click();
  }

  function provText(id) {
    const p = (S.paper.provenance || []).find(x => x.id === id);
    if (!p) return "";
    return "出处：" + [p.label, p.seed !== null && p.seed !== undefined ? `随机种子 ${p.seed}` : "", p.config_hash ? `配置指纹 ${p.config_hash}` : "", p.time].filter(Boolean).join("，");
  }

  function blockView(ch, b, i) {
    const box = el("div", { class: "paper-block" });
    const head = el("div", { class: "paper-bhead" });
    const kind = KIND_OF[b.type];
    head.append(el("span", {}, TYPE_NAMES[b.type] || b.type));
    if (kind) head.append(el("span", { class: "paper-num" }, `${PREFIX[kind]} ${b.__n}`), el("span", {}, b.key ? `[[${b.key}]]` : "（保存后生成编号键）"));
    head.append(el("span", { class: "paper-sp" }));
    const up = btn("↑", "btn-small", "上移"), down = btn("↓", "btn-small", "下移"), del = btn("删除", "btn-small");
    up.disabled = i === 0; down.disabled = i === ch.blocks.length - 1;
    up.onclick = () => { [ch.blocks[i - 1], ch.blocks[i]] = [ch.blocks[i], ch.blocks[i - 1]]; markDirty(); render(); };
    down.onclick = () => { [ch.blocks[i + 1], ch.blocks[i]] = [ch.blocks[i], ch.blocks[i + 1]]; markDirty(); render(); };
    del.onclick = () => { if (confirm("删除这个块？")) { ch.blocks.splice(i, 1); markDirty(); render(); } };
    head.append(up, down, del);
    box.append(head);
    const keyBox = () => {
      const k = inputBox(b.key, { placeholder: `${kind}:名字（字母、数字、短横线）`, maxlength: "52" });
      k.onchange = () => { b.key = k.value.trim(); markDirty(); render(); };
      return field("编号键（交叉引用时写 [[键]]）", k);
    };
    if (b.type === "heading") {
      const t = inputBox(b.text, { maxlength: "500" }); t.oninput = () => { b.text = t.value; markDirty(); }; box.append(t);
    } else if (b.type === "paragraph") {
      const t = areaBox(b.text, Math.min(14, Math.max(3, Math.ceil((b.text || "").length / 70)))); t.oninput = () => { b.text = t.value; markDirty(); }; box.append(t);
    } else if (b.type === "equation") {
      const t = areaBox(b.latex, 2, { placeholder: "LaTeX 公式，不写 $；多行用 \\\\ 和 & 对齐" }); t.oninput = () => { b.latex = t.value; markDirty(); };
      box.append(keyBox(), t);
    } else if (b.type === "figure") {
      const cap = inputBox(b.caption, { maxlength: "2000", placeholder: "图题" }); cap.oninput = () => { b.caption = cap.value; markDirty(); };
      box.append(keyBox(), field("图题", cap));
      if (b.svg) box.append(el("img", { src: svgUrl(b.svg), alt: b.caption || "图" }));
      const rep = btn("换一张 SVG"); rep.onclick = () => pickSvg(svg => { b.svg = svg; markDirty(); render(); });
      box.append(rep);
    } else if (b.type === "table") {
      const cap = inputBox(b.caption, { maxlength: "2000", placeholder: "表题" }); cap.oninput = () => { b.caption = cap.value; markDirty(); };
      const lines = [(b.headers || []).join(" | ")].concat((b.rows || []).map(r => r.join(" | "))).join("\n");
      const t = areaBox(lines, Math.min(16, 2 + (b.rows || []).length), { spellcheck: "false" });
      t.oninput = () => {
        const ls = t.value.split("\n").filter(l => l.trim());
        const split = l => l.split(l.includes("\t") ? "\t" : "|").map(c => c.trim());
        b.headers = ls.length ? split(ls[0]) : []; b.rows = ls.slice(1).map(split); markDirty();
      };
      const note = inputBox(b.note, { maxlength: "2000", placeholder: "表注（可留空）" }); note.oninput = () => { b.note = note.value; markDirty(); };
      box.append(keyBox(), field("表题", cap), field("表格（第一行是表头；用 | 或制表符分列；**加粗**）", t), note);
    } else if (b.type === "citation") {
      const t = inputBox((b.keys || []).join(", "), { placeholder: "引用键，用逗号分开（来自研究笔记本的文献卡片）" });
      t.onchange = () => { b.keys = t.value.split(/[,;\s]+/).map(s => s.replace(/^@/, "")).filter(Boolean); markDirty(); };
      box.append(t);
    }
    if (b.prov) box.append(el("div", { class: "paper-prov" }, provText(b.prov)));
    return box;
  }

  // ---------------------------------------------------------------- 自动填入与编号预览
  function insertFilled(r, m, note) {   // m：提示框；note：另外要说的话（例如哪些旧结果没填），跟在“已保存”后面
    const ch = S.paper.chapters.find(c => c.key === r.chapter);
    ch.blocks.push(...r.blocks);
    S.paper.provenance = S.paper.provenance || [];
    [r.provenance].concat(r.provenances || []).forEach(p => { if (p && !S.paper.provenance.some(x => x.id === p.id)) S.paper.provenance.push(p); });
    S.chapter = r.chapter;
    // 调用时没传提示框：默认写到“自动填入”面板的提示框（重画后带到新框），不然“已保存”不显示
    return savePaper(m || { dataset: { slot: "tools" }, className: "", textContent: "" }, note).then(() => { render(); });
  }

  // “统计分析”和“质量控制图”页最近的结果（aidock.js 的 LAST_RESULTS，按接口地址记最近一次；已精简过）
  const AN_APIS = { "/api/stats/normality": "正态性检验", "/api/stats/capability": "过程能力", "/api/stats/test": "假设检验", "/api/stats/chart": "质量控制图" };
  const cellv = (v, d = 4) => (typeof v === "number" ? fmt(v, d) : (v === null || v === undefined ? "—" : (typeof v === "object" ? "—" : String(v))));
  const zhName = (v) => (v && typeof v === "object" ? (v.zh || v.en || "") : (v || ""));
  function anTable(api, r) {
    try {
      if (api === "/api/stats/normality") {
        const sw = r.shapiro_wilk || {}, ad = r.anderson_darling || {};
        return { headers: ["检验", "统计量", "p 值"], rows: [
          ["Shapiro-Wilk", sw.error ? "—" : "W = " + cellv(sw.W), sw.error ? String(sw.error) : cellv(sw.p)],
          ["Anderson-Darling", ad.error ? "—" : "A² = " + cellv(ad.A2), ad.error ? String(ad.error) : cellv(ad.p)]] };
      }
      if (api === "/api/stats/capability") {
        const w = r.within || {}, o = r.overall || {};
        return { headers: ["指标", "组内（Cp 系列）", "整体（Pp 系列）"], rows: [
          ["标准差", cellv(r.sd_within), cellv(r.sd_overall)], ["Cp / Pp", cellv(w.Cp, 3), cellv(o.Pp, 3)],
          ["CPL / PPL", cellv(w.CPL, 3), cellv(o.PPL, 3)], ["CPU / PPU", cellv(w.CPU, 3), cellv(o.PPU, 3)],
          ["Cpk / Ppk", cellv(w.Cpk, 3), cellv(o.Ppk, 3)]] };
      }
      if (api === "/api/stats/test") {
        const rows = [];
        if (r.statistic) rows.push([String(r.statistic.name || "统计量"), cellv(r.statistic.value)]);
        rows.push(["p 值", cellv(r.p)]);
        if (r.estimate !== undefined) rows.push(["估计值", cellv(r.estimate)]);
        if (Array.isArray(r.ci)) rows.push(["置信区间", `[${cellv(r.ci[0])}, ${cellv(r.ci[1])}]`]);
        if (r.n !== undefined) rows.push(["样本量", Array.isArray(r.n) ? r.n.join("，") : cellv(r.n)]);
        return { headers: ["项目", "值"], rows };
      }
      if (api === "/api/stats/chart") {
        const e = r.estimates || {}, rows = [];
        // 计数型图的中心线是 p̄ / ū 等（e.center），MR 单图是 MR̄，CUSUM 是 0：数据均值不能写成“中心线”（g2-02）
        if (typeof e.mean === "number" && !["p", "np", "u", "c", "laney_p", "laney_u"].includes(r.chart))
          rows.push([r.chart === "mr" ? "过程均值（不画在 MR 图上）" : r.chart === "cusum" ? "目标值 μ₀（CUSUM 图中心线为 0）" : "中心线（均值）", cellv(e.mean)]);
        if (e.center !== undefined) rows.push([`中心线 ${e.center_label || ""}`.trim(), cellv(e.center)]);
        if (typeof e.sigma === "number") rows.push(["σ", cellv(e.sigma) + (e.sigma_method ? `（${e.sigma_method}）` : "")]);
        if (e.n_subgroups) rows.push(["子组数", cellv(e.n_subgroups)]);
        if (e.n_points) rows.push(["点数", cellv(e.n_points)]);
        if (Array.isArray(r.panels)) {
          const n = r.panels.reduce((a, p) => a + (Array.isArray(p.flagged) ? p.flagged.length : 0), 0);
          rows.push(["触发判异规则的点", String(n)]);
        }
        return rows.length ? { headers: ["项目", "值"], rows } : null;
      }
    } catch (e) { /* 结果格式不认识时只写解读 */ }
    return null;
  }
  function anTitle(api, r) {
    const col = r && r.input && r.input.column ? "：" + r.input.column : "";
    if (api === "/api/stats/test") return (r && r.name ? String(r.name) : AN_APIS[api]) + col;
    if (api === "/api/stats/chart") return (zhName(r && r.chart_name) || AN_APIS[api]) + col;
    return AN_APIS[api] + col;
  }
  // 只取“统计分析”“质量控制图”“真实数据集与案例”三页自己算出的结果（不取一键流程等别页算的同一接口），
  // 而且结果区已标“旧结果”（参数改了没重算、这次没算成、正在算）的不填，免得论文里写进和当前设置对不上的数字
  const AN_PAGES = { analysis: "anOut", cc: "ccOut", cases: "caseChartOut" };
  const isStale = (outId) => typeof ResultState !== "undefined" && ["stale", "busy", "failed"].includes(ResultState.state(outId));
  function analysisPicks() {
    if (typeof LAST_RESULTS === "undefined") return { picks: [], skipped: [] };
    const byPage = typeof RESULTS_BY_PAGE !== "undefined" ? RESULTS_BY_PAGE : null;
    const callsByPage = typeof CALLS_BY_PAGE !== "undefined" ? CALLS_BY_PAGE : {};
    const all = (typeof LAST_CALLS !== "undefined") ? LAST_CALLS : {};
    const picks = [], skipped = [];
    Object.keys(AN_APIS).forEach(a => {
      let best = null;
      if (byPage) {
        Object.entries(AN_PAGES).forEach(([pg, outId]) => {
          const r = byPage[pg] && byPage[pg][a];
          if (r && r.result && (!best || r.time > best.r.time)) best = { r, pg, outId, call: (callsByPage[pg] || {})[a] };
        });
        // 旧项目文件恢复的记录没写页面：照旧可用
        if (!best && LAST_RESULTS[a] && LAST_RESULTS[a].result && !LAST_RESULTS[a].page) best = { r: LAST_RESULTS[a], pg: "", outId: "", call: all[a] };
      } else if (LAST_RESULTS[a] && LAST_RESULTS[a].result) best = { r: LAST_RESULTS[a], pg: "", outId: "", call: all[a] };
      if (!best) return;
      if (best.outId && isStale(best.outId)) { skipped.push(anTitle(a, best.r.result)); return; }
      picks.push({ a, ...best });
    });
    picks.sort((x, y) => (x.r.time < y.r.time ? 1 : -1));
    return { picks, skipped };
  }
  function analysisResults(picks) {
    return (picks || analysisPicks().picks)
      .map(({ a, r: rec, call }) => {
        const res = rec.result;
        const out = { title: anTitle(a, res), config: { api: a, request: call ? call.request : {} } };
        if (res.interpretation && typeof res.interpretation === "object") out.interpretation = res.interpretation;
        const t = anTable(a, res);
        if (t && t.rows.length) out.table = t;
        return out;
      });
  }

  function toolsPanel() {
    // data-open：默认展开（有输入框的面板默认收起，新用户会找不到“自动填入”）
    const p = el("div", { class: "panel", id: "paperTools", "data-open": "" });
    p.append(el("h3", {}, "自动填入"));
    if (S.justCreated) {
      S.justCreated = false;
      p.append(el("p", { class: "paper-next" }, "论文已建好。下一步：先在各页算出结果，再用下面的按钮把设置、表格、图和解读填进对应章节；写好后在下面的“导出”面板选格式导出。"));
    }
    const m = msgEl("tools");
    const bSweep = btn("从“ARL 校准与扫描”结果填入", "");
    bSweep.title = "用“ARL 校准与扫描”页最近一次的结果：设置说明、ARL 表、ARL 曲线图和解读，放进“数值模拟”章";
    bSweep.onclick = async () => {
      const res = (typeof sweepLast !== "undefined") ? sweepLast : null;
      if (!res) return setMsg(m, "还没有扫描结果：请先在“ARL 校准与扫描”页运行一次", true);
      if (isStale("swOut")) return setMsg(m, "“ARL 校准与扫描”页的结果是旧的（参数改了还没重算，或正在计算）：先在那一页重算，再来填入", true);
      const sbox = $("sweepBox"), svgNode = sbox && sbox.querySelector(".figure svg");
      const svg = svgNode ? (typeof svgString === "function" ? svgString(svgNode) : new XMLSerializer().serializeToString(svgNode)) : "";
      busy(bSweep, m, "正在整理扫描结果……");
      try {
        const r = await post("/api/paper/autofill", { source: "sweep", result: res, svg, lang: S.paper.lang, ran_at: new Date().toLocaleString() });
        await insertFilled(r, m);
      } catch (e) { fail(bSweep, m, e); }
    };
    // 方法论
    const mSel = el("select");
    mSel.append(el("option", { value: "" }, "（正在读取方法列表……）"));
    Promise.all([post("/api/method/list", {}).catch(() => ({ methods: [] })), getJSON("/api/methods").catch(() => ({ methods: [] }))]).then(([saved, lib]) => {
      mSel.innerHTML = "";
      mSel.append(el("option", { value: "" }, "（选择方法）"));
      const g1 = el("optgroup", { label: "我保存的自定义统计量" });
      (saved.methods || []).forEach(x => g1.append(el("option", { value: "id:" + x.id }, x.name || x.id)));
      const g2 = el("optgroup", { label: "内置控制图" });
      (lib.methods || []).filter(x => !String(x.key || "").startsWith("custom_")).forEach(x => g2.append(el("option", { value: "chart:" + x.key }, x.title || x.key)));
      if (g1.children.length) mSel.append(g1);
      mSel.append(g2);
    });
    const bMethod = btn("从“方法设计”填入", "");
    bMethod.onclick = async () => {
      const v = mSel.value;
      if (!v) return setMsg(m, "请先选一个方法", true);
      busy(bMethod, m, "正在生成方法章节……");
      const req = v.startsWith("id:") ? { source: "method", id: v.slice(3) } : { source: "builtin", chart: v.slice(6) };
      try { await insertFilled(await post("/api/paper/autofill", { ...req, lang: S.paper.lang }), m); } catch (e) { fail(bMethod, m, e); }
    };
    // 数据体检
    const bHealth = btn("从“数据体检”填入", "");
    bHealth.title = "用“数据体检”页最近一次的结果，放进“实证分析”章";
    bHealth.onclick = async () => {
      const inst = (typeof healthInstances !== "undefined") ? healthInstances.find(u => u && u.res) : null;
      if (!inst) return setMsg(m, "还没有体检结果：请先在“数据体检”页对数据集做一次体检", true);
      busy(bHealth, m, "正在整理体检结果……");
      try { await insertFilled(await post("/api/paper/autofill", { source: "health", result: inst.res, lang: S.paper.lang, ran_at: new Date().toLocaleString() }), m); }
      catch (e) { fail(bHealth, m, e); }
    };
    // 统计分析 / 质量控制图
    const bAn = btn("从“统计分析”结果填入", "");
    bAn.title = "用“统计分析”和“质量控制图”页最近的结果（每种分析取最近一次，最新的在前）：解读和主要数字表，放进“实证分析”章";
    bAn.onclick = async () => {
      const { picks, skipped } = analysisPicks();
      const results = analysisResults(picks);
      const skipNote = skipped.length ? `没有填入旧结果：${skipped.join("、")}（参数改了还没重算或这次没算成，重算后再填）。` : "";
      if (!results.length) return setMsg(m, skipNote || "还没有分析结果：请先在“分析”或“质量控制图”页算一次", true);
      busy(bAn, m, "正在整理分析结果……");
      try {
        await insertFilled(await post("/api/paper/autofill", { source: "analysis", results, lang: S.paper.lang, ran_at: new Date().toLocaleString() }), m, skipNote);
      } catch (e) { fail(bAn, m, e); }
    };
    // 论文复现
    const bRepro = btn("从“复现这篇论文”填入", "");
    bRepro.title = "用方法设计页“复现这篇论文”最近一次的对照结果：在“数值模拟”章加一张“复现结果与原文对比”表和一段说明";
    bRepro.onclick = async () => {
      const R = (typeof REPRO !== "undefined") ? REPRO : null;
      if (!R || !R.compare) return setMsg(m, "还没有复现对照结果：请先在方法设计页顶部上传论文，选“复现这篇论文”并运行一次", true);
      busy(bRepro, m, "正在整理复现结果……");
      try {
        const req = { source: "repro", compare: R.compare, plan: R.plan || null,
          result: R.result ? { config: R.result.config || {} } : null,
          meta: (R.extraction && R.extraction.meta) || null, lang: S.paper.lang, ran_at: new Date().toLocaleString() };
        await insertFilled(await post("/api/paper/autofill", req), m);
      } catch (e) { fail(bRepro, m, e); }
    };
    const r1 = el("div", { class: "paper-add" }); r1.append(bSweep, bHealth, bAn, bRepro);
    p.append(r1);
    const r2 = el("div", { class: "paper-add" }); r2.append(mSel, bMethod);
    p.append(r2);
    // 编号预览
    const bNum = btn("编号预览");
    const out = el("div", { class: "paper-res" });
    bNum.onclick = async () => {
      busy(bNum, m, "正在检查编号和引用……");
      try {
        const light = JSON.parse(JSON.stringify(S.paper));
        light.chapters.forEach(c => c.blocks.forEach(b => { if (b.type === "figure") b.svg = ""; }));
        const r = await post("/api/paper/preview", { paper: light });
        bNum.disabled = false; setMsg(m, "");
        out.innerHTML = "";
        const n = r.numbering, rows = Object.entries(n.labels).map(([k, v]) => [`${PREFIX[v.kind]} ${v.number}`, `[[${k}]]`, (S.chapters.find(c => c.key === v.chapter) || {}).zh || v.chapter]);
        out.append(el("p", { class: "small" }, `共 ${n.figures} 张图、${n.tables} 张表、${n.equations} 个公式；引用了 ${n.cited.length} 篇文献。`));
        if (rows.length) out.append(table(["编号", "交叉引用写法", "章节"], rows));
        if (n.missing_refs.length) out.append(el("p", { class: "paper-warn" }, "找不到的交叉引用：" + n.missing_refs.map(k => `[[${k}]]`).join("、")));
        if (n.cited.length) out.append(el("p", { class: "paper-note" }, "正文引用的键：" + n.cited.join("、") + "（导出时会和研究笔记本的文献卡片核对）"));
        (r.notes || []).forEach(t => out.append(el("p", { class: "paper-note" }, t)));
      } catch (e) { fail(bNum, m, e); }
    };
    p.append(bNum, m, out);
    return p;
  }

  // ---------------------------------------------------------------- 导出
  // 论文的交付格式是 LaTeX（默认）、Markdown、Word；PDF 只做打印预览（公式显示为 LaTeX 写法），不作交付稿。
  const EXPORT_FORMATS = [
    ["latex", "LaTeX 项目（Overleaf）", "main.tex + refs.bib + figures/ 的压缩包，上传到 Overleaf 直接编译；有中文时自动用 XeLaTeX。投稿首选。"],
    ["markdown", "Markdown（Pandoc）", "paper.md + refs.bib + figures/，公式写成 $…$，引用写成 [@键]；可用 Pandoc 转成 Word 或 LaTeX。"],
    ["docx", "Word（.docx）", "A4 论文模板：标题自动编号、三线表、页码；公式是 Word 里可以直接编辑的公式。"],
    ["preview", "PDF 预览", "在浏览器里打开排版预览，可打印或存成 PDF 看效果；公式显示为 LaTeX 写法，不作交付稿。"],
  ];
  const figDpi = () => (typeof repDpi === "function" ? repDpi() : 300);
  const figWidth = () => (typeof repWidth === "function" ? repWidth() : 16);
  async function blobB64(blob) { const a = new Uint8Array(await blob.arrayBuffer()); return bytesToB64(a); }
  async function rasterize(withRaster, m) {
    const out = {};
    if (!withRaster || typeof bytesToB64 !== "function") return out;
    const viaStyle = window.FigStyle && typeof FigStyle.exportBlob === "function";
    const viaReport = ["svgToCanvas", "canvasBytes", "exportPx"].every(f => typeof window[f] === "function");
    if (!viaStyle && !viaReport) return out;
    const figs = S.paper.chapters.flatMap(c => c.blocks).filter(b => b.type === "figure" && b.svg && b.key);
    const dpi = figDpi(), w = figWidth();
    for (const [i, b] of figs.entries()) {
      setMsg(m, `正在把图画成 PNG（${i + 1}/${figs.length}）……`);
      try {
        if (viaStyle) {
          out[b.key] = { png: await blobB64(await FigStyle.exportBlob(b.svg, "png", { dpi, widthCm: w })) };
        } else {
          const c = await svgToCanvas(b.svg, exportPx(dpi, w));
          const png = typeof pngWithDpi === "function" ? pngWithDpi(await canvasBytes(c, "image/png"), dpi) : await canvasBytes(c, "image/png");
          out[b.key] = { png: bytesToB64(png) };
        }
      } catch (e) { /* 这张图画不出来就只导出 SVG */ }
    }
    return out;
  }
  function openPreview(html, m) {
    // 桌面版：用默认浏览器打开（独立窗口里不能弹出新窗口）；浏览器里：新窗口打印
    openHtmlPage(html, "paper_preview.html", { print: true }).then(r => {
      if (r.ok) setMsg(m, r.mode === "browser" ? "已打开预览（打印窗口里选“存储为 PDF”即可）。" : "预览已在默认浏览器中打开，可在那里打印或存成 PDF。");
      else if (r.blocked) setMsg(m, "浏览器拦截了新窗口：请允许本页打开新窗口，或者导出 HTML 后用浏览器打开再打印。", true);
      else {
        showInlinePreview(html, "论文预览");
        setMsg(m, "没能打开默认浏览器，已在本窗口里显示预览；要存成 PDF，请导出 HTML 后用浏览器打开再打印。" + (r.error ? `（${r.error}）` : ""), true);
      }
    });
  }

  function exportPanel() {
    const p = el("div", { class: "panel", id: "paperExport", "data-open": "" });   // 默认展开，见 toolsPanel
    p.append(el("h3", {}, "导出"));
    p.append(el("p", { class: "paper-note" }, "论文用 LaTeX、Markdown 或 Word 交付；PDF 只做预览。"));
    const list = el("div", { class: "paper-fmts", role: "radiogroup" });
    let fmt = "latex";
    EXPORT_FORMATS.forEach(([v, label, note]) => {
      const id = "paperFmt_" + v;
      const r = el("input", { type: "radio", name: "paperFmt", id, value: v });
      r.checked = v === fmt;
      r.onchange = () => { if (r.checked) { fmt = v; sync(); } };
      const row = el("label", { for: id, class: "paper-fmt" + (v === "preview" ? " paper-fmt-preview" : "") });
      row.append(r, el("span", { class: "paper-fmt-name" }, label), el("span", { class: "paper-fmt-note" }, note));
      list.append(row);
    });
    const chk = el("input", { type: "checkbox", id: "paperRaster" }); chk.checked = true;
    const lab = el("label", { for: "paperRaster" }, " 同时把图画成 PNG（按“报告”页的分辨率和宽度；Word 必需，LaTeX / Markdown 里另附，矢量 SVG 总会附上）");
    const rasterRow = el("div", { class: "paper-note" }); rasterRow.append(chk, lab);
    const b = btn("导出", "");
    const m = msgEl(), warn = el("div", { class: "paper-res" });
    function sync() {
      rasterRow.hidden = fmt === "preview";
      b.textContent = fmt === "preview" ? "打开预览" : "导出";
    }
    b.onclick = async () => {
      busy(b, m, fmt === "preview" ? "正在生成预览……" : "正在导出……");
      try {
        if (S.dirty) await savePaper();
        const rasters = fmt === "preview" ? {} : await rasterize(chk.checked, m);
        const r = await post("/api/paper/export", { paper: S.paper, format: fmt, rasters, dpi: figDpi() });
        if (fmt === "preview") { b.disabled = false; openPreview(r.html, m); }
        else { const sv = await saveB64(r.base64, r.filename, r.mime); b.disabled = false; saidSaved(m, sv, `已导出 ${r.filename}`); }
        warn.innerHTML = "";
        (r.warnings || []).forEach(t => warn.append(el("p", { class: "paper-warn" }, t)));
      } catch (e) { fail(b, m, e); }
    };
    sync();
    p.append(list, rasterRow, b, m, warn);
    return p;
  }

  // ---------------------------------------------------------------- 文献核查（默认关闭）
  function methodDescription() {
    const ch = S.paper.chapters.find(c => c.key === "method");
    return ch ? ch.blocks.filter(b => b.type === "paragraph").map(b => b.text).join("\n").slice(0, 6000) : "";
  }

  function litPanel() {
    const p = el("div", { class: "panel" });
    p.append(el("h3", {}, "文献与创新性核查（可选，需联网）"));
    const on = el("input", { type: "checkbox", id: "paperLitOn" });
    const onRow = el("div", { class: "paper-note" }); onRow.append(on, el("label", { for: "paperLitOn" }, " 打开联网查文献")); p.append(onRow);
    p.append(el("p", { class: "paper-note" }, "默认关闭。打开后只把在本机提取的检索词发给 arXiv、Crossref、OpenAlex、Semantic Scholar 这些免费公开接口，不发送方法描述原文、数据或个人信息。勾选“AI 总结”时，方法描述和检索结果的标题、摘要片段会发给你自己配置的 AI 接口。结果只是参考，是否创新由你判断。"));
    const body = el("div"); body.hidden = true;
    on.onchange = () => { body.hidden = !on.checked; };
    const desc = areaBox(methodDescription(), 5, { placeholder: "方法描述（只在本机用来提取检索词）" });
    const kw = inputBox("", { placeholder: "也可以直接写检索词，用逗号分开（留空则自动提取）" });
    const srcRow = el("div", { class: "paper-add" });
    const srcs = [["arxiv", "arXiv"], ["crossref", "Crossref"], ["openalex", "OpenAlex"], ["semanticscholar", "Semantic Scholar"]].map(([k, t]) => {
      const c = el("input", { type: "checkbox", id: "paperSrc_" + k }); c.checked = true; c.dataset.k = k;
      srcRow.append(c, el("label", { for: "paperSrc_" + k }, " " + t + "  "));
      return c;
    });
    const ai = el("input", { type: "checkbox", id: "paperLitAi" });
    srcRow.append(ai, el("label", { for: "paperLitAi" }, " AI 总结相似点 / 不同点（用你自己的密钥）"));
    const run = btn("查相近文献", ""), m = msgEl(), out = el("div", { class: "paper-res" });
    run.onclick = async () => {
      if (!on.checked) return setMsg(m, "请先打开联网查文献", true);
      busy(run, m, "正在检索（每个来源最多等 8 秒）……");
      try {
        const r = await post("/api/paper/litcheck", { enabled: true, description: desc.value, keywords: kw.value || undefined,
          sources: srcs.filter(c => c.checked).map(c => c.dataset.k), ai: ai.checked });
        run.disabled = false; setMsg(m, `检索词：${r.keywords.join("、")}`);
        out.innerHTML = "";
        out.append(el("p", { class: "paper-note" }, Object.values(r.sources).map(s => `${s.name}：${s.ok ? s.count + " 条" : "失败（" + s.error + "）"}`).join("；")));
        out.append(table(["题名", "年份", "期刊/来源", "相似度", "共同词（相似点）", "描述独有的词（可能的不同点）"], r.results.map(x => {
          const href = safeHref(x.url), t = href ? el("a", { href, target: "_blank", rel: "noopener noreferrer" }, x.title) : el("span", {}, x.title);
          const cell = el("div"); cell.append(t);
          if (x.abstract) cell.append(el("div", { class: "paper-note" }, x.abstract));
          return [cell, x.year ?? "—", [x.venue, x.sources.join("/")].filter(Boolean).join(" · "), x.similarity.score.toFixed(2),
                  x.similarity.shared.join(", "), x.similarity.only_desc.join(", ")];
        }), { left: 1 }));
        if (r.ai_summary) { out.append(el("h4", {}, "AI 总结")); out.append(el("div", { class: "paper-intro-p" }, r.ai_summary)); }
        out.append(el("p", { class: "paper-note" }, r.note));
      } catch (e) { fail(run, m, e); }
    };
    body.append(field("方法描述", desc), field("检索词", kw), srcRow, run, m, out);
    p.append(body);
    return p;
  }

  // ---------------------------------------------------------------- 写引言
  function introPanel() {
    const p = el("div", { class: "panel" });
    p.append(el("h3", {}, "写引言（只引用你文献库里的文献）"));
    p.append(el("p", { class: "paper-note" }, "候选文献只来自研究笔记本的文献卡片（可从 Zotero 或 BibTeX 导入），也可以读你指定的 Obsidian 知识库文件夹里的阅读笔记（只读）。用 AI 时只把提纲、相关条目的题录和笔记摘要发给你自己的 AI 接口；每条引用都和文献卡片核对，有 DOI 的再用 Crossref 核对题名（只发送 DOI），核对不上的一律不插入正文。"));
    const outlineBox = areaBox("", 6, { placeholder: "提纲，每行一条，例如：\n1. 统计过程控制在制造业中的作用\n2. 现有自适应 EWMA 方法及其局限\n3. 本文的思路和贡献" });
    const vault = inputBox("", { placeholder: "Obsidian 知识库文件夹的完整路径（可留空），例如 /Users/你的用户名/Documents/科研知识库" });
    const folder = inputBox("", { placeholder: "只读其中的子文件夹（可留空）" });
    const opt = el("div", { class: "paper-add" });
    const ai = el("input", { type: "checkbox", id: "paperIntroAi" }); ai.checked = true;
    const vd = el("input", { type: "checkbox", id: "paperIntroDoi" }); vd.checked = true;
    opt.append(ai, el("label", { for: "paperIntroAi" }, " 用 AI 起草（不勾选则只列出每条提纲最相关的文献）  "),
               vd, el("label", { for: "paperIntroDoi" }, " 用 Crossref 核对 DOI（需联网）"));
    const run = btn("写引言", ""), m = msgEl(), out = el("div", { class: "paper-res" });
    run.onclick = async () => {
      busy(run, m, ai.checked ? "正在起草并逐条核对引用……" : "正在匹配文献……");
      try {
        const r = await post("/api/paper/intro", { outline: outlineBox.value, vault: vault.value.trim() || undefined, folder: folder.value.trim() || undefined,
          use_ai: ai.checked, verify_doi: vd.checked, lang: S.paper.lang });
        run.disabled = false; setMsg(m, r.note || "");
        out.innerHTML = "";
        if (r.vault) out.append(el("p", { class: "paper-note" }, `读了 ${r.vault.notes_read} 篇笔记，${r.vault.linked} 篇对上了文献卡片` +
          (r.vault.skipped.symlink ? `；跳过 ${r.vault.skipped.symlink} 个符号链接` : "") + (r.vault.skipped.too_big ? `；跳过 ${r.vault.skipped.too_big} 个过大的文件` : "") + "。"));
        if (r.mode === "ai") renderIntroAi(r, out);
        else renderSkeleton(r, out);
      } catch (e) { fail(run, m, e); }
    };
    p.append(field("提纲", outlineBox), field("Obsidian 知识库（可选）", vault), folder, opt, run, m, out);
    return p;
  }

  function introChapter() { return S.paper.chapters.find(c => c.key === "intro"); }

  function renderIntroAi(r, out) {
    r.paragraphs.forEach(pg => {
      out.append(el("div", { class: "paper-intro-p" }, pg.text));
      if (pg.sources.length) out.append(el("div", { class: "paper-prov" }, "依据：" + pg.sources.join("、") + (pg.notes.length ? "；笔记：" + pg.notes.join("、") : "")));
    });
    if (r.dropped.length) {
      out.append(el("h4", {}, `未插入的引用（${r.dropped.length}）`));
      const ul = el("ul", { class: "paper-drop" });
      r.dropped.forEach(d => {
        const li = el("li");
        li.append(el("b", {}, "@" + d.key), el("span", {}, "：" + d.reason));
        if (d.sentence) li.append(el("div", { class: "paper-note" }, "原句：" + d.sentence));
        ul.append(li);
      });
      out.append(ul);
    } else out.append(el("p", { class: "paper-note" }, "所有引用都核对通过。"));
    const row = el("div", { class: "paper-add" });
    const bIns = btn("放进“引言”章", ""), bBib = btn("下载 refs.bib"), bTex = btn("复制 LaTeX 正文");
    bIns.onclick = () => { introChapter().blocks.push(...r.paragraphs.map(pg => ({ type: "paragraph", text: pg.text }))); S.chapter = "intro"; markDirty(); render(); };
    const bibMsg = msgEl();
    bBib.onclick = async () => saidSaved(bibMsg, await saveBlob(new Blob([r.bib || "% 没有引用\n"], { type: "text/plain;charset=utf-8" }), "intro_refs.bib"), "已下载 intro_refs.bib");
    bTex.onclick = () => navigator.clipboard && navigator.clipboard.writeText(r.latex).then(() => { bTex.textContent = "已复制"; });
    row.append(bIns, bBib, bTex);
    out.append(row, bibMsg);
  }

  function renderSkeleton(r, out) {
    r.skeleton.forEach(it => {
      out.append(el("h4", {}, `${it.outline}. ${it.text}`));
      if (!it.candidates.length) return out.append(el("p", { class: "paper-note" }, "文献库里没有明显相关的条目。"));
      out.append(table(["引用键", "题名", "年份", "匹配词", "笔记"], it.candidates.map(c => ["@" + c.key, c.title, c.year || "—", c.matched.join(", "), c.notes.join("、") || "—"]), { left: 2 }));
    });
    const bIns = btn("把提纲放进“引言”章（附候选引用）", "");
    bIns.onclick = () => {
      r.skeleton.forEach(it => {
        introChapter().blocks.push({ type: "paragraph", text: "（待写）" + it.text });
        if (it.candidates.length) introChapter().blocks.push({ type: "citation", keys: it.candidates.slice(0, 3).map(c => c.key) });
      });
      S.chapter = "intro"; markDirty(); render();
    };
    out.append(bIns);
  }

  // ---------------------------------------------------------------- 入口
  async function paperInit() {
    const box = $("paperBox"); if (!box) return;
    style();
    if (!S.inited) {
      S.inited = true;
      window.addEventListener("beforeunload", e => { if (S.dirty) { e.preventDefault(); e.returnValue = ""; } });
      if (typeof registerUnsaved === "function") registerUnsaved(() => (S.dirty ? "论文初稿有改动还没保存" : null));   // 桌面版关窗口前提醒
    }
    try {
      await loadList();
      if (!S.paper && S.list.length) await openPaper(S.list[0].id);
      render();
    } catch (e) {
      box.innerHTML = "";
      box.append(el("p", { class: "msg err" }, "打开论文导出失败：" + e.message));
    }
  }
  window.paperInit = paperInit;
  window.paperAnalysisPicks = analysisPicks;   // 测试用：哪些结果会被“从统计分析结果填入”取用、哪些因是旧结果被跳过
})();
