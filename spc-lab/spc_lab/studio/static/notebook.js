"use strict";
// 研究笔记本：研究方案、文献卡片、论文笔记、实验记录、待办与进度（原“SPC 研习台”工作台搬进来的部分）。
// 数据存在本机 ~/.spc-lab/notebook.json，由 Python 端读写；这里只负责显示和编辑。
(function () {
  const KINDS = [
    { k: "plan", t: "研究方案", ico: "◎" }, { k: "paper", t: "文献卡片", ico: "❏" }, { k: "note", t: "论文笔记", ico: "✎" },
    { k: "log", t: "实验记录", ico: "⚑" }, { k: "task", t: "待办", ico: "☑" }, { k: "rules", t: "规范要点", ico: "§" },
    { k: "backup", t: "备份与导出", ico: "⇩" },
  ];
  const NEW_LABEL = { plan: "新建研究方案", paper: "添加文献", note: "新建论文笔记", log: "新建实验记录" };
  const PAPER_TEXT = [["abstract", "摘要"], ["method", "研究方法"], ["conclusion", "研究结论"], ["theory", "理论推导"],
                      ["experiment", "实验设计"], ["dataset", "实证数据集"], ["notes", "自由笔记"]];
  const LOG_TEXT = [["purpose", "目的与假设"], ["setup", "设置与参数"], ["result", "结果"], ["conclusion", "结论与下一步"]];
  const S = { view: "plan", entries: [], counts: {}, project: null, options: null, file: "", current: null, query: "" };

  // ---------------------------------------------------------------- 小工具
  const T = (s) => (typeof tr === "function" ? tr(s) : s);
  function setMsg(box, text, err) { box.className = "msg" + (err ? " err" : ""); box.textContent = text || ""; }
  // 保存文件：交给 common.js 的公共 saveFile（桌面版弹“存储为”，右下角写明存到哪里、取消或失败）；
  // 以前这里自己定义了同名的 saveFile，遮住了公共的那个，取消保存也没有任何反馈
  function nbSave(blob, name) {
    if (typeof window !== "undefined" && typeof window.saveFile === "function") return window.saveFile(blob, name);
    const a = el("a", { href: URL.createObjectURL(blob), download: name });
    document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 2000);
    return Promise.resolve({ ok: true, mode: "browser", name });
  }
  const saveText = (text, name, mime = "text/markdown;charset=utf-8") => nbSave(new Blob([text], { type: mime }), name);
  function saveB64(b64, name, mime) {
    const s = atob(b64), a = new Uint8Array(s.length);
    for (let i = 0; i < s.length; i++) a[i] = s.charCodeAt(i);
    return nbSave(new Blob([a], { type: mime }), name);
  }
  function pickFile(accept, cb) {
    const f = el("input", { type: "file", accept });
    f.onchange = () => { if (f.files[0]) cb(f.files[0]); };
    f.click();
  }
  function field(label, input) { const d = el("div"); d.append(labelFor(label, input), input); return d; }
  function inputBox(value, attrs = {}) { const i = el("input", attrs); i.value = value ?? ""; return i; }
  function areaBox(value, rows = 3, attrs = {}) { const t = el("textarea", { rows: String(rows), ...attrs }); t.value = value ?? ""; return t; }
  function selectBox(options, value, labels) {
    const s = el("select");
    options.forEach((o, i) => s.append(el("option", { value: o }, labels ? labels[i] : o)));
    if (value !== undefined && value !== null && value !== "") s.value = value;
    return s;
  }
  function row(...cells) { const r = el("div", { class: "row" }); cells.forEach(c => r.append(c)); return r; }
  function btn(text, cls = "", title) { const b = el("button", cls ? { class: cls } : {}, text); if (title) b.title = title; return b; }
  const today = () => new Date().toISOString().slice(0, 10);

  async function reload() {
    const r = await post("/api/notebook/list", {});
    S.entries = r.entries; S.counts = r.counts; S.project = r.project; S.options = r.options; S.file = r.file;
  }
  const byKind = (k) => S.entries.filter(e => e.kind === k);
  const titleOf = (e) => e.title || e.topic || e.text || "（未命名）";

  // ---------------------------------------------------------------- 页面骨架
  function render() {
    const box = $("notebookBox"); if (!box) return;
    box.innerHTML = "";
    box.append(projectCard(), subNav());
    if (typeof PagePlates !== "undefined") PagePlates.notebook(box, S, KINDS.filter(x => ["plan", "paper", "note", "log", "task"].includes(x.k)));
    const body = el("div");
    box.append(body);
    if (S.view === "rules") body.append(rulesView());
    else if (S.view === "backup") body.append(backupView());
    else if (S.view === "task") body.append(taskView());
    else body.append(listEditor());
  }

  function projectCard() {
    const p = el("div", { class: "panel nbproject" });
    const head = el("div", { class: "nbhead" });
    const name = inputBox(S.project.name, { class: "nbname", maxlength: "120", "aria-label": "项目名称" });
    const stats = el("div", { class: "nbstats" });
    [["plan", "研究方案"], ["paper", "文献"], ["note", "论文笔记"], ["log", "实验记录"]].forEach(([k, t]) => {
      const s = el("button", { class: "nbstat" }); s.append(el("b", {}, String(S.counts[k] || 0)), el("span", {}, t));
      s.onclick = () => { S.view = k; S.current = null; render(); };
      stats.append(s);
    });
    const open = byKind("task").filter(t => !t.done).length;
    const ts = el("button", { class: "nbstat" }); ts.append(el("b", {}, String(open)), el("span", {}, "未完成待办"));
    ts.onclick = () => { S.view = "task"; render(); }; stats.append(ts);
    head.append(name, stats);
    p.append(head);
    const bars = el("div", { class: "nbstages" });
    const sliders = [];
    S.project.stages.forEach((st, i) => {
      const d = el("div", { class: "nbstage" });
      const lab = el("div", { class: "small" }); lab.append(el("span", {}, st.name), el("b", {}, ` ${st.progress}%`));
      const bar = el("div", { class: "nbbar" }); const fill = el("i", { style: `width:${st.progress}%;background:${color(i)}` }); bar.append(fill);
      const sl = el("input", { type: "range", min: "0", max: "100", step: "5", "aria-label": st.name + "进度" }); sl.value = st.progress;
      sl.oninput = () => { lab.lastChild.textContent = ` ${sl.value}%`; fill.style.width = sl.value + "%"; };
      sl.onchange = saveProject;
      sliders.push(sl);
      d.append(lab, bar, sl); bars.append(d);
    });
    p.append(bars);
    const msg = el("div", { class: "msg" });
    p.append(msg);
    async function saveProject() {
      try {
        const r = await post("/api/notebook/project", { name: name.value.trim() || "我的科研项目",
          stages: S.project.stages.map((s, i) => ({ name: s.name, progress: +sliders[i].value })) });
        S.project = r.project; setMsg(msg, "已保存项目进度");
      } catch (e) { setMsg(msg, e.message, true); }
    }
    name.onchange = saveProject;
    return p;
  }

  function subNav() {
    const nav = el("div", { class: "nbtabs" });
    KINDS.forEach(({ k, t, ico }) => {
      const b = el("button", { class: S.view === k ? "on" : "", "data-kind": k });   // data-kind：AI 操作页面时按它找
      b.append(el("span", { class: "ico" }, ico), document.createTextNode(t));
      if (S.counts[k]) b.append(el("span", { class: "tag gray" }, String(S.counts[k])));
      b.onclick = () => { S.view = k; S.current = null; S.query = ""; render(); };
      nav.append(b);
    });
    return nav;
  }

  // ---------------------------------------------------------------- 列表 + 编辑区
  function listEditor() {
    const kind = S.view;
    const g = el("div", { class: "grid2" });
    const left = el("div", { class: "panel" }), right = el("div", { class: "panel" });
    g.append(left, right);
    const top = el("div", { class: "actions", style: "margin-top:0" });
    const nb = btn(NEW_LABEL[kind], "primary");
    nb.id = "nbNewBtn";   // AI 操作页面时按编号找（pagedrive_explain.js）
    nb.onclick = () => { S.current = newEntry(kind); drawEditor(right); drawList(); };
    top.append(nb);
    if (kind === "paper") {
      const imp = btn("导入文献文件", "", "Zotero 导出的 CSL JSON、RIS 或 BibTeX");
      imp.onclick = () => pickFile(".json,.ris,.bib,.txt", async (f) => {
        try { const r = await post("/api/notebook/import_refs", { text: await f.text() });
          await reload();
          render(); flash(`${T("找到")} ${r.found}：${T("新增")} ${r.added}，${T("更新")} ${r.updated}${r.skipped ? `，${T("跳过")} ${r.skipped}` : ""}`); }   // render 会换掉整个列表：画完再写进新的提示框上
        catch (e) { flash(e.message, true); }
      });
      const bib = btn("导出 BibTeX");
      bib.onclick = async () => { try { const r = await post("/api/notebook/bibtex", {}); saveText(r.text, r.name, "application/x-bibtex;charset=utf-8"); } catch (e) { flash(e.message, true); } };
      top.append(imp, bib);
    }
    left.append(top);
    if (kind === "paper") left.append(zoteroBox());
    const q = inputBox(S.query, { placeholder: "搜索标题、作者、标签……", style: "margin-top:var(--sp3)" });
    const list = el("div", { class: "nblist", "data-noi18n": "" });
    const listMsg = el("div", { class: "msg", id: "nbListMsg" });
    left.append(q, listMsg, list);
    // 导入等操作完成后会先 render() 整页重画：提示写进重画后的新框（按 id 找），不写进已经拿掉的旧框（F0960）
    function flash(t, err) { setMsg($("nbListMsg") || listMsg, t, err); }
    function drawList() {
      list.innerHTML = "";
      const words = S.query.trim().toLowerCase();
      const items = byKind(kind).filter(e => !words || JSON.stringify([e.title, e.topic, e.author, e.tags, e.venue, e.doi]).toLowerCase().includes(words));
      if (!items.length) list.append(el("p", { class: "small" }, byKind(kind).length ? T("没有匹配的条目。") : T(emptyText(kind))));
      items.forEach(e => {
        const it = el("button", { class: "nbitem" + (S.current && S.current.id === e.id ? " on" : "") });
        it.append(el("b", {}, titleOf(e)));
        const sub = el("span", { class: "small" });
        sub.textContent = subtitle(e);
        it.append(sub);
        const tg = tagOf(e); if (tg) it.append(tg);
        it.onclick = async () => {
          try { S.current = kind === "plan" ? (await post("/api/notebook/get", { id: e.id })).entry : e; drawEditor(right); drawList(); }
          catch (err) { flash(err.message, true); }
        };
        list.append(it);
      });
    }
    q.oninput = () => { S.query = q.value; drawList(); };
    drawList();
    drawEditor(right);
    return g;
  }

  function emptyText(kind) {
    return { plan: "还没有研究方案。点“新建研究方案”，输入研究主题，按模板生成后逐项修改。",
             paper: "还没有文献。可以手动添加，导入 Zotero 导出的文件，或直接读取本机 Zotero。",
             note: "还没有论文笔记。按“研究问题、理论推导、实验设置……”分节记录写作素材。",
             log: "还没有实验记录。每做一次模拟或实证，记下设置、种子、代码版本和结果。" }[kind] || "";
  }
  function subtitle(e) {
    if (e.kind === "plan") return `v${e.version} · ${T(e.plan_kind === "causal" ? "因果效应路线" : "通用 SPC 路线")} · ${e.updated}`;
    if (e.kind === "paper") return [e.author && e.author.split(";")[0] + (e.author.includes(";") ? zhEn(" 等", " et al.") : ""), e.year, e.venue].filter(Boolean).join(" · ");
    if (e.kind === "log") return [e.date, e.tags].filter(Boolean).join(" · ") || e.updated;
    return e.updated || "";
  }
  function tagOf(e) {
    if (e.kind === "plan") return el("span", { class: "tag " + (e.frozen ? "" : "amber") }, T(e.frozen ? "规格已冻结" : `草稿 · 待补 ${e.issues.length}`));
    if (e.kind === "paper") return el("span", { class: "tag " + ({ 待读: "amber", 阅读中: "blue", 已阅读: "" }[e.status] || "") }, T(e.status));
    if (e.kind === "log") return el("span", { class: "tag " + ({ 计划: "amber", 进行中: "blue", 已完成: "", 已放弃: "gray" }[e.status] || "") }, T(e.status));
    return null;
  }
  function newEntry(kind) {
    if (kind === "plan") return { kind, _new: true, _needTopic: true };
    if (kind === "paper") return { kind, _new: true, status: "待读", source: "手动" };
    if (kind === "note") return { kind, _new: true, sections: {} };
    if (kind === "log") return { kind, _new: true, status: "计划", date: today() };
    return { kind, _new: true };
  }

  // ---------------------------------------------------------------- 编辑区
  function drawEditor(box) {
    box.innerHTML = "";
    const e = S.current;
    if (!e) {
      box.append(el("h2", {}, KINDS.find(x => x.k === S.view).t),
                 el("p", { class: "small" }, T("从左边选一条打开，或新建一条。所有内容保存在这台电脑上：") + S.file));
      if (S.view === "note" || S.view === "plan") box.append(evidenceHint());
      return;
    }
    if (e.kind === "plan" && e._needTopic) return topicForm(box);
    const form = el("div");
    const msg = el("div", { class: "msg" });
    const get = { plan: planForm, paper: paperForm, note: noteForm, log: logForm }[e.kind](form, e);
    const acts = el("div", { class: "actions" });
    const save = btn(e.kind === "plan" && !e._new ? "保存为新版本" : "保存", "primary");
    save.onclick = async () => {
      save.disabled = true;
      try {
        const { entry, reason } = get();
        const r = await post("/api/notebook/save", { entry, reason });
        const sameVer = e.kind === "plan" && !e._new && r.entry.version === e.version;   // 内容没改时后端不加新版本
        await reload();
        S.current = e.kind === "plan" ? (await post("/api/notebook/get", { id: r.entry.id })).entry : r.entry;
        render(); setMsg($("nbEditMsg") || msg, sameVer ? "已保存（内容和上一版相同，版本号不变）" : "已保存");
      } catch (err) { setMsg(msg, err.message, true); }
      save.disabled = false;
    };
    acts.append(save);
    if (!e._new) {
      const md = btn("导出 Markdown");
      md.onclick = async () => { try { const r = await post("/api/notebook/markdown", { id: e.id }); saveText(r.text, r.name); } catch (err) { setMsg(msg, err.message, true); } };
      const del = btn("删除");
      del.onclick = async () => {
        if (!confirm(T("确定删除这一条？删除后不能恢复（除非有备份）。"))) return;
        try { await post("/api/notebook/delete", { id: e.id }); S.current = null; await reload(); render(); }
        catch (err) { setMsg(msg, err.message, true); }
      };
      acts.append(md);
      if (e.kind === "plan") acts.append(...planActions(e, msg));
      acts.append(del);
    }
    msg.id = "nbEditMsg";
    box.append(form, acts, msg);
    if (e.kind === "plan" && !e._new) box.append(planExtras(e));
  }

  function evidenceHint() {
    const d = el("div", { class: "why" });
    d.textContent = T("写主张时给每条判断标上证据类型：") + (S.options.evidence_tags || []).join(T("、")) + T("。没有真实结果之前不写结论性的数字。");
    return d;
  }

  // 研究方案：先输入主题，按模板生成
  function topicForm(box) {
    box.append(el("h2", {}, "新建研究方案"));
    const topic = inputBox("", { id: "nbTopic", maxlength: "300", placeholder: "例如：自相关过程下的可解释多元控制图" });
    const kind = selectBox(["auto", "general", "causal"], "auto", [T("自动判断"), T("通用 SPC 路线"), T("因果效应路线")]);
    const msg = el("div", { class: "msg", id: "nbTemplateMsg" });
    const go = btn("按模板生成", "primary");
    kind.id = "nbPlanKind"; go.id = "nbTemplateBtn";   // 编号：AI 操作页面时按它找（pagedrive_explain.js）
    go.onclick = async () => {
      try {
        const r = await post("/api/notebook/template", { topic: topic.value, plan_kind: kind.value });
        S.current = { ...r.entry, _new: true }; drawEditor(box);
      } catch (e) { setMsg(msg, e.message, true); }
    };
    box.append(field("研究主题", topic), field("模板路线", kind),
      el("p", { class: "small" }, T("自动判断：主题里含“因果森林、处理效应、CATE”时用因果效应路线，其余用通用 SPC 路线。模板由本地规则生成，不调用 AI，也不假装已经实现新算法；生成后逐项改成你自己的设计。")),
      el("div", { class: "actions" }), msg);
    box.querySelector(".actions").append(go);
  }

  function planForm(form, e) {
    const o = S.options;
    const topic = inputBox(e.topic, { maxlength: "300" });
    const kind = selectBox(["general", "causal"], e.plan_kind, [T("通用 SPC 路线"), T("因果效应路线")]);
    form.append(el("h2", {}, e._new ? T("新研究方案（还没保存）") : `${T("研究方案")} · v${e.version}${e.frozen ? " · " + T("规格已冻结") : ""}`));
    form.append(row(field("研究主题", topic), field("路线", kind)));
    const content = {};
    o.plan_fields.forEach((k, i) => {
      content[k] = areaBox((e.content || {})[k], k === "question" ? 3 : 5);
      const d = el("details"); if (i < 2) d.open = true;
      d.append(el("summary", {}, o.plan_labels[k]), content[k]); form.append(d);
    });
    const specBox = el("details");
    specBox.append(el("summary", {}, T("研究规格（冻结前必须填写）")));
    const spec = {};
    const grid = el("div", { class: "nbgrid" });
    Object.entries(o.spec_labels).forEach(([k, label]) => { spec[k] = inputBox((e.spec || {})[k], { maxlength: "1000" }); grid.append(field(label, spec[k])); });
    specBox.append(grid); form.append(specBox);
    const chkBox = el("details");
    chkBox.append(el("summary", {}, T("人工核对（只在实际完成后勾选）")));
    const checked = {};
    o.checks.forEach(([k, label]) => {
      const c = el("input", { type: "checkbox" }); c.checked = !!(e.checked || {})[k]; checked[k] = c;
      const l = el("label", { class: "check" }); l.append(c, document.createTextNode(label)); chkBox.append(l);
    });
    form.append(chkBox);
    const claims = areaBox(e.claims, 4);
    form.append(field("主张—证据表（标注原文事实 / 作者报告 / 推导分析 / 研究建议 / 待验证）", claims));
    const reason = inputBox("", { maxlength: "500", placeholder: e._new ? "新建" : "例如：补充了校准划分" });
    if (!e._new) form.append(field("本次修改原因", reason));
    return () => ({
      reason: reason.value,
      entry: { id: e._new ? undefined : e.id, kind: "plan", topic: topic.value, plan_kind: kind.value,
        content: Object.fromEntries(Object.entries(content).map(([k, v]) => [k, v.value])),
        spec: Object.fromEntries(Object.entries(spec).map(([k, v]) => [k, v.value])),
        checked: Object.fromEntries(Object.entries(checked).map(([k, v]) => [k, v.checked])), claims: claims.value },
    });
  }

  function planActions(e, msg) {
    const fr = btn("检查并冻结规格", "", "必填项和 8 项人工核对都齐了才冻结；冻结只说明信息齐全，不证明方法有效");
    fr.onclick = async () => {
      try {
        const r = await post("/api/notebook/freeze", { id: e.id });
        if (!r.frozen) { setMsg(msg, `${T("还有")} ${r.issues.length} ${T("项待补充或核对，见下方“规格检查”。")}`, true); return; }
        await reload(); S.current = (await post("/api/notebook/get", { id: e.id })).entry; render();
      } catch (err) { setMsg(msg, err.message, true); }
    };
    const runs = btn("导入逐次运行记录", "", "spc-runs/1 文件：外部程序或 python -m spc_lab.engine run … --runs 生成");
    runs.onclick = () => pickFile(".json", async (f) => {
      try {
        let data; try { data = JSON.parse(await f.text()); } catch (x) { throw new Error(T("文件不是 JSON")); }
        const r = await post("/api/notebook/runs", { id: e.id, data });
        await reload(); S.current = (await post("/api/notebook/get", { id: e.id })).entry; render();
        if (r.audit.note) setMsg($("nbEditMsg"), r.audit.note, true);
      } catch (err) { setMsg(msg, err.message, true); }
    });
    return [fr, runs];
  }

  function planExtras(e) {
    const box = el("div");
    box.append(el("h2", { style: "margin-top:var(--sp4)" }, "规格检查"));
    if (e.issues.length) {
      const ul = el("ul", { class: "nbissues" }); e.issues.forEach(i => ul.append(el("li", {}, i))); box.append(ul);
    } else box.append(el("p", { class: "small ok" }, T("必填项与人工核对已齐全；仍须核验实际数据、代码和证据。")));
    (e.runs || []).slice().reverse().forEach(a => {
      const d = el("details", { open: "" });
      d.append(el("summary", {}, `${T("逐次运行记录审计")} · ${a.time} · ${T("对应")} v${a.plan_version} · ${a.rows} ${T("条")}`));
      d.append(el("p", { class: "small", "data-noi18n": "" }, `${T("代码版本")}：${a.code_version}；${T("环境")}：${a.environment}${a.note ? "；" + a.note : ""}`));
      const sc = el("div", { class: "scroll" });
      sc.append(table(["方法", "场景", "状态", "Phase I", "n", "时域", "τ", "受限均值", "MCSE", "删失率", "报警前误报", "受限 CED"],
        a.summary.map(s => [s.method, s.scenario, s.state, s.phase1_id ?? "—", s.n, s.horizon, s.tau ?? "—",
          s.restricted_mean, s.mcse, s.censored, s.prechange_false_alarm, s.restricted_ced]), { left: 3, digits: 3 }));
      d.append(sc, el("p", { class: "small" }, T("存在删失时报告的是受限均值，不是无截断的 ARL；只汇总上传的记录，不能代替校准或确认数据独立。")));
      box.append(d);
    });
    if ((e.versions || []).length) {
      const d = el("details");
      d.append(el("summary", {}, `${T("历史版本")}（${e.versions.length}）`));
      e.versions.slice().reverse().forEach(v => {
        const vd = el("details", { "data-noi18n": "" });
        vd.append(el("summary", {}, `v${v.version} · ${v.updated || ""} · ${v.reason || ""}`));
        S.options.plan_fields.forEach(k => { vd.append(el("h4", {}, S.options.plan_labels[k]), el("p", { class: "nbpre" }, (v.content || {})[k] || "—")); });
        d.append(vd);
      });
      box.append(d);
    }
    return box;
  }

  function paperForm(form, e) {
    const o = S.options;
    form.append(el("h2", {}, e._new ? T("添加文献") : T("文献卡片") + (e.source && e.source !== "手动" ? ` · ${T("来自")} ${e.source}` : "")));
    const f = {
      title: inputBox(e.title, { maxlength: "500" }), author: inputBox(e.author, { maxlength: "2000", placeholder: "多位作者用分号隔开" }),
      year: inputBox(e.year, { type: "number", min: "1800", max: "2100" }), venue: inputBox(e.venue, { maxlength: "300" }),
      doi: inputBox(e.doi, { maxlength: "300" }), url: inputBox(e.url, { maxlength: "600" }), tags: inputBox(e.tags, { maxlength: "300" }),
      status: selectBox(o.paper_status, e.status),
    };
    form.append(field("论文标题", f.title), field("作者", f.author), row(field("年份", f.year), field("阅读状态", f.status)),
                field("期刊 / 会议", f.venue), row(field("DOI", f.doi), field("链接", f.url)), field("研究方向标签", f.tags));
    if (e.zotero_key) form.append(el("p", { class: "small" }, `Zotero ${T("条目键")}：${e.zotero_key}`));
    PAPER_TEXT.forEach(([k, label], i) => {
      f[k] = areaBox(e[k], k === "notes" ? 5 : 3);
      const d = el("details"); if (i > 0 && i < 3) d.open = true;
      d.append(el("summary", {}, label), f[k]); form.append(d);
    });
    return () => ({ entry: { id: e._new ? undefined : e.id, kind: "paper", source: e.source || "手动", zotero_key: e.zotero_key || "",
      ...Object.fromEntries(Object.entries(f).map(([k, v]) => [k, v.value])) } });
  }

  function noteForm(form, e) {
    form.append(el("h2", {}, e._new ? T("新建论文笔记") : T("论文笔记")));
    const title = inputBox(e.title, { maxlength: "300", placeholder: "例如：第 3 节 数值模拟" });
    form.append(field("笔记标题", title));
    const secs = {};
    S.options.note_sections.forEach((s, i) => {
      secs[s] = areaBox((e.sections || {})[s], 4);
      const d = el("details"); if (i < 2) d.open = true;
      d.append(el("summary", {}, s), secs[s]); form.append(d);
    });
    const linked = areaBox(e.linked, 3, { placeholder: "例如：实验记录“EWMA 小偏移对比”；报告与项目里的第 2 张图" });
    form.append(field("关联实验与证据", linked), evidenceHint());
    return () => ({ entry: { id: e._new ? undefined : e.id, kind: "note", title: title.value, linked: linked.value,
      sections: Object.fromEntries(Object.entries(secs).map(([k, v]) => [k, v.value])) } });
  }

  function logForm(form, e) {
    form.append(el("h2", {}, e._new ? T("新建实验记录") : T("实验记录")));
    const plans = byKind("plan");
    const f = {
      title: inputBox(e.title, { maxlength: "300" }), date: inputBox(e.date, { type: "date" }),
      status: selectBox(S.options.log_status, e.status), seed: inputBox(e.seed, { maxlength: "100" }),
      code_version: inputBox(e.code_version, { maxlength: "200", placeholder: "例如：git 提交号或控制台版本" }),
      tags: inputBox(e.tags, { maxlength: "300" }),
      plan_id: selectBox(["", ...plans.map(p => p.id)], e.plan_id || "", [T("（不关联）"), ...plans.map(p => p.topic)]),
    };
    form.append(field("实验名称", f.title), row(field("日期", f.date), field("状态", f.status)),
                row(field("随机种子", f.seed), field("代码版本", f.code_version)), row(field("标签", f.tags), field("关联研究方案", f.plan_id)));
    LOG_TEXT.forEach(([k, label]) => { f[k] = areaBox(e[k], k === "result" ? 6 : 3); form.append(field(label, f[k])); });
    form.append(el("p", { class: "small" }, T("提示：在“单条路径与 ARL”“校准与偏移扫描”等页算完后，把参数、种子和结果表复制到这里；需要图表和完整复现时用“报告与项目”保存项目文件。")));
    return () => ({ entry: { id: e._new ? undefined : e.id, kind: "log", ...Object.fromEntries(Object.entries(f).map(([k, v]) => [k, v.value])) } });
  }

  // ---------------------------------------------------------------- Zotero（本机只读接口）
  function zoteroBox() {
    const d = el("details", { class: "nbzot" });
    d.append(el("summary", {}, T("从本机 Zotero 读取")));
    d.append(el("p", { class: "small" }, T("需要先打开 Zotero 桌面版，并在 设置 → 高级 里开启“允许此计算机上的其他应用程序与 Zotero 通信”。只读取题录，不改动 Zotero；已有卡片只补全题录，不覆盖你的阅读笔记。")));
    const sel = selectBox([""], "", [T("（全部个人文献）")]);
    const load = btn("读取文献集", "btn-small"), go = btn("导入所选", "btn-small primary");
    const msg = el("div", { class: "msg" });
    load.onclick = async () => {
      setMsg(msg, T("正在连接 Zotero……"));
      try {
        const r = await post("/api/notebook/zotero", { action: "collections" });
        sel.innerHTML = ""; sel.append(el("option", { value: "" }, T("（全部个人文献）")));
        r.collections.forEach(c => sel.append(el("option", { value: c.key }, c.name)));
        setMsg(msg, `${T("找到")} ${r.collections.length} ${T("个文献集")}`);
      } catch (e) { setMsg(msg, e.message, true); }
    };
    go.onclick = async () => {
      setMsg(msg, T("正在导入……"));
      try {
        const r = await post("/api/notebook/zotero", { action: "import", collection: sel.value });
        await reload(); render();
        alert(`${T("找到")} ${r.found}：${T("新增")} ${r.added}，${T("更新")} ${r.updated}`);
      } catch (e) { setMsg(msg, e.message, true); }
    };
    const r = el("div", { class: "actions" }); r.append(load, go);
    d.append(sel, r, msg);
    return d;
  }

  // ---------------------------------------------------------------- 待办
  function taskView() {
    const g = el("div", { class: "grid2" });
    const left = el("div", { class: "panel" }), right = el("div", { class: "panel" });
    g.append(left, right);
    left.append(el("h2", {}, "添加待办"));
    const text = inputBox("", { maxlength: "500", placeholder: "例如：补充 φ=0.5 的 AR(1) 场景" });
    const stage = selectBox(S.options.stages), pri = selectBox(S.options.priorities), due = inputBox("", { type: "date" });
    const msg = el("div", { class: "msg" });
    const add = btn("添加", "primary");
    add.onclick = async () => {
      try { await post("/api/notebook/save", { entry: { kind: "task", text: text.value, stage: stage.value, priority: pri.value, due: due.value } });
        await reload(); render(); } catch (e) { setMsg(msg, e.message, true); }
    };
    text.addEventListener("keydown", ev => { if (ev.key === "Enter") add.click(); });
    const rev = btn("加入手稿修改清单 R0–R8", "", "修改已有手稿时按轮次逐项检查（来自原工作台的研究规范）");
    rev.onclick = async () => { try { const r = await post("/api/notebook/checklist", {}); await reload(); render(); setMsg($("nbTaskMsg"), `${T("新增")} ${r.added}`); } catch (e) { setMsg(msg, e.message, true); } };
    const acts = el("div", { class: "actions" }); acts.append(add, rev);
    left.append(field("内容", text), row(field("研究阶段", stage), field("优先级", pri)), field("截止日期（可不填）", due), acts, msg);

    right.append(el("h2", {}, "待办清单"));
    const tmsg = el("div", { class: "msg", id: "nbTaskMsg" });
    const tasks = byKind("task").slice().sort((a, b) => (a.done - b.done) || ((b.priority === "优先") - (a.priority === "优先")) || String(a.due || "9").localeCompare(String(b.due || "9")));
    if (!tasks.length) right.append(el("p", { class: "small" }, T("暂无待办事项。")));
    S.options.stages.forEach(st => {
      const mine = tasks.filter(t => t.stage === st);
      if (!mine.length) return;
      right.append(el("h4", { class: "nbstagehead" }, `${st}（${mine.filter(t => !t.done).length}/${mine.length}）`));
      mine.forEach(t => {
        const r = el("div", { class: "nbtask" + (t.done ? " done" : "") });
        const c = el("input", { type: "checkbox" }); c.checked = t.done;
        c.onchange = async () => { try { await post("/api/notebook/save", { entry: { ...t, done: c.checked } }); await reload(); render(); } catch (e) { setMsg(tmsg, e.message, true); } };
        const txt = el("span", { class: "nbtasktext", "data-noi18n": "" }, /^R\d /.test(t.text) ? T(t.text) : t.text);   // R0–R8 是内置清单，有英文；自己写的待办原样显示
        r.append(c, txt);
        if (t.priority === "优先") r.append(el("span", { class: "tag amber" }, "优先"));
        if (t.due) r.append(el("span", { class: "tag " + (!t.done && t.due < today() ? "purple" : "gray") }, t.due));
        const x = btn("删除", "btn-small");
        x.onclick = async () => { try { await post("/api/notebook/delete", { id: t.id }); await reload(); render(); } catch (e) { setMsg(tmsg, e.message, true); } };
        r.append(x); right.append(r);
      });
    });
    const done = tasks.filter(t => t.done);
    if (done.length) {
      const clr = btn("清除已完成", "btn-small");
      clr.onclick = async () => { try { await post("/api/notebook/delete", { ids: done.map(t => t.id) }); await reload(); render(); } catch (e) { setMsg(tmsg, e.message, true); } };
      const a = el("div", { class: "actions" }); a.append(clr); right.append(a);
    }
    right.append(tmsg);
    return g;
  }

  // ---------------------------------------------------------------- 规范要点
  function rulesView() {
    const p = el("div", { class: "panel" });
    p.append(el("h2", {}, "SPC 研究规范要点"),
      el("p", { class: "small" }, T("摘自原工作台随附的“2026 SPC 研究规则 v1.1”，原文在仓库 docs/研究规范/ 里。研究方案的模板、8 项人工核对和逐次记录审计都按这些规则设计。")));
    const g = el("div", { class: "cards" });
    S.options.rules.forEach(r => {
      const c = el("div", { class: "mcard nbrule" });
      c.append(el("b", {}, r.title));
      const ul = el("ul"); r.items.forEach(i => ul.append(el("li", {}, i))); c.append(ul);
      g.append(c);
    });
    p.append(g);
    const rv = el("div", { class: "mcard nbrule", style: "margin-top:var(--sp3)" });
    rv.append(el("b", {}, "修改已有手稿：分轮清单"));
    const ol = el("ul"); S.options.revision_checklist.forEach(i => ol.append(el("li", {}, i))); rv.append(ol);
    const b = btn("加入待办", "btn-small"); b.onclick = async () => { await post("/api/notebook/checklist", {}); await reload(); S.view = "task"; render(); };
    rv.append(b); p.append(rv);
    p.append(el("h2", { style: "margin-top:var(--sp4)" }, "证据标签"), el("p", { class: "small" }, S.options.evidence_tags.join(" · ")));
    return p;
  }

  // ---------------------------------------------------------------- 备份与导出
  function backupView() {
    const g = el("div", { class: "grid2" });
    const left = el("div", { class: "panel" }), right = el("div", { class: "panel" });
    g.append(left, right);
    const msg = el("div", { class: "msg" });
    left.append(el("h2", {}, "备份与恢复"), el("p", { class: "small" }, T("笔记本保存在：") + S.file));
    const ex = btn("导出完整备份（JSON）", "primary");
    ex.onclick = async () => { try { const r = await post("/api/notebook/export", {}); saveText(JSON.stringify(r.data, null, 1), r.name, "application/json"); } catch (e) { setMsg(msg, e.message, true); } };
    const mode = selectBox(["merge", "replace"], "merge", [T("合并（同编号用备份里的）"), T("整个替换现在的笔记本")]);
    const im = btn("从备份恢复");
    im.onclick = () => pickFile(".json", async (f) => {
      try {
        let data; try { data = JSON.parse(await f.text()); } catch (x) { throw new Error(T("这不是研究笔记本的备份文件")); }
        if (mode.value === "replace" && !confirm(T("整个替换会丢掉现在笔记本里的全部内容，确定吗？"))) return;
        const r = await post("/api/notebook/import", { data, mode: mode.value });
        await reload(); render(); alert(`${T("已恢复")} ${r.imported} ${T("条")}${r.skipped ? `，${T("跳过")} ${r.skipped} ${T("条格式不对的")}` : ""}`);
      } catch (e) { setMsg(msg, e.message, true); }
    });
    const a1 = el("div", { class: "actions" }); a1.append(ex);
    const a2 = el("div", { class: "actions" }); a2.append(im);
    left.append(a1, field("恢复方式", mode), a2, msg,
      el("p", { class: "small" }, T("原来“SPC 研习台”的研究档案格式不同，不能直接恢复；需要的内容可以复制过来，或者从 Zotero 重新导入文献。")));

    right.append(el("h2", {}, "导出 Markdown / Obsidian"));
    const md = btn("全部导出为 Markdown（压缩包）");
    md.onclick = async () => { try { const r = await post("/api/notebook/markdown", {}); saveB64(r.base64, r.name, "application/zip"); } catch (e) { setMsg(omsg, e.message, true); } };
    const a3 = el("div", { class: "actions" }); a3.append(md); right.append(a3);
    let saved = {}; try { saved = JSON.parse(localStorage.getItem("spcNotebook.obsidian") || "{}"); } catch (e) { /* 忽略 */ }
    const vault = inputBox(saved.vault || "", { placeholder: "/Users/你的用户名/Documents/科研知识库", spellcheck: "false" });
    const folder = inputBox(saved.folder || "SPC研究笔记本", { maxlength: "120" });
    const ob = btn("写入 Obsidian 知识库");
    const omsg = el("div", { class: "msg" });
    ob.onclick = async () => {
      try { localStorage.setItem("spcNotebook.obsidian", JSON.stringify({ vault: vault.value, folder: folder.value })); } catch (e) { /* 忽略 */ }
      try {
        const r = await post("/api/notebook/obsidian", { vault: vault.value, folder: folder.value });
        setMsg(omsg, `${T("已写入")} ${r.written} ${T("个文件到")} ${r.folder}` + (r.skipped_count ? `；${r.skipped_count} ${T("个同名文件不是本程序写的，已跳过")}` : ""));
      } catch (e) { setMsg(omsg, e.message, true); }
    };
    const a4 = el("div", { class: "actions" }); a4.append(ob);
    right.append(field("Obsidian 知识库文件夹（完整路径）", vault), field("子文件夹", folder), a4, omsg,
      el("p", { class: "small" }, T("在访达里选中知识库文件夹，按住 Option 点右键选“将……拷贝为路径名称”即可得到完整路径。单向写出：文献卡片、论文笔记、研究方案、实验记录各写成一个 .md 文件；只覆盖本程序以前写过的文件，你自己的同名笔记不会被改动；Obsidian 里的修改不会读回来。")));
    return g;
  }

  // ---------------------------------------------------------------- 启动
  async function notebookInit() {
    const box = $("notebookBox"); if (!box) return;
    let loaded = false;
    const load = async () => {
      try { await reload(); loaded = true; render(); }
      catch (e) { box.innerHTML = ""; box.append(el("div", { class: "msg err" }, e.message)); }
    };
    document.addEventListener("pageshown", (ev) => { if (ev.detail.name === "notebook") load(); });
    document.addEventListener("langchange", () => { if (loaded) render(); });
    if (!$("tab-notebook").classList.contains("hidden")) load();
  }
  window.notebookInit = notebookInit;
})();
