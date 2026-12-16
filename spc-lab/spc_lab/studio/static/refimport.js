"use strict";
// 文献知识库的外部连接：从 Zotero 导入（网页接口 / 导出文件）、从 Obsidian 导入、导入 BibTeX·RIS·CSL JSON、导出到 Obsidian。
// knowledge.js 的“导入与连接”页调用 kbRefPanes() 拿到这几个子页面；导入的条目都进入同一个入库队列，之后照常“开始处理”。
// 依赖 common.js（$、el、post、table）和 knowledge.js（kbRenderQueue、kbMsg、kbBtn、kbTag、KB）。

const RI = { status: null, local: true, refs: null, zItems: [], zNext: null, notes: [] };
const RI_BATCH = 25;
const RI_EXPORT_STATUS = { written: ["已写入", ""], renamed: ["同名笔记已存在，另起新名字", "amber"], updated: ["已更新", "blue"],
  exists: ["之前导出过，没有覆盖", "gray"], failed: ["没写成", "amber"] };

function riStyle() {
  if ($("refimport-style")) return;
  const s = el("style", { id: "refimport-style" });
  s.textContent = `
.ri-subtabs{display:flex;gap:4px;flex-wrap:wrap;margin:0 0 10px;border-bottom:1px solid var(--line,#d7e0da)}
.ri-subtabs button{border:0;border-bottom:2px solid transparent;border-radius:0;background:none;padding:6px 10px}
.ri-subtabs button.on{border-bottom-color:var(--accent,#2f6f4f);color:var(--accent,#2f6f4f);font-weight:600}
.ri-help{font-size:12px;line-height:1.6;color:var(--muted,#66736b);background:#f7faf8;border:1px solid var(--line,#d7e0da);border-radius:8px;padding:8px 10px;margin:6px 0 10px}
.ri-help b{color:var(--ink,#1d2a22)}
.ri-help ol{margin:4px 0;padding-left:18px}
.ri-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:8px;align-items:end}
.ri-grid label{font-size:12px;color:var(--muted,#66736b)}
.ri-list{max-height:380px;overflow:auto;margin-top:8px}
.ri-list td{vertical-align:top}
.ri-check{display:flex;gap:6px;align-items:center;font-size:13px}
.ri-check input{width:auto}
`;
  document.head.append(s);
}

// ---------------------------------------------------------------- 小工具
function riCheck(id, label, checked) {
  const c = el("input", { type: "checkbox", id }); c.checked = !!checked;
  const l = el("label", { class: "ri-check" }); l.append(c, document.createTextNode(label));
  return l;
}
function riField(label, input) { const d = el("div"); d.append(el("label", {}, label), input); return d; }
function riHelp(lines) {
  const d = el("div", { class: "ri-help" });
  lines.forEach(x => { if (x instanceof Node) d.append(x); else d.append(el("div", {}, x)); });
  return d;
}
function riSteps(title, steps) {
  const d = el("div"); d.append(el("b", {}, title));
  const ol = el("ol"); steps.forEach(s => ol.append(el("li", {}, s))); d.append(ol);
  return d;
}
function riUseAi() { return typeof kbUseAi === "function" ? kbUseAi() : true; }
function riAfterImport(r, m, what) {
  if (typeof kbRenderQueue === "function") kbRenderQueue(r);
  const parts = [`已把 ${r.added.length} 篇${what}加入下面的入库队列`];
  if (r.skipped_dups) parts.push(`跳过 ${r.skipped_dups} 篇与已有卡片重复的`);
  if (r.with_pdf) parts.push(`其中 ${r.with_pdf} 篇带 PDF 全文`);
  kbMsg(m, parts.join("，") + "。点“开始处理”生成知识卡片。" + ((r.notes || []).length ? " 提示：" + r.notes.join("；") : "")
    + ((r.errors || []).length ? " 未导入：" + r.errors.join("；") : ""), (r.errors || []).length ? "err" : "");
}
function riSelectAll(box, on) { box.querySelectorAll("input[type=checkbox][data-ri]").forEach(c => { if (!c.disabled) c.checked = on; }); }
function riPicked(box) { return Array.from(box.querySelectorAll("input[type=checkbox][data-ri]:checked")).map(c => c.dataset.ri); }
function riDupTag(dup) { return dup ? kbTag(dup.startsWith("（") ? dup.replace(/[（）]/g, "") : "已有卡片 " + dup, "gray") : kbTag("新", ""); }
function riVault() { try { return localStorage.getItem("spcKbVault") || ""; } catch (e) { return ""; } }
function riSaveVault(v) { try { localStorage.setItem("spcKbVault", v); } catch (e) { /* 隐私模式 */ } }
function riLocalNote() {
  return el("div", { class: "kb-err" }, "服务器版和在线演示不能读写你电脑上的文件夹。请在本机版（桌面版）里使用这一项；也可以改用“上传 PDF”或“导入 BibTeX·RIS”。");
}

// ---------------------------------------------------------------- ① 从 Zotero 导入（网页接口）
function riZoteroPane() {
  const p = el("div", { class: "ri-sub kb-hidden", "data-sub": "zotero" });
  p.append(el("h2", {}, "从 Zotero 导入"),
    riHelp([riSteps("第一次使用：", [
      "打开 zotero.org 并登录 → Settings（设置）→ Security → Create new private key（新建私有密钥）。",
      "勾选“Allow library access”（读文献库）；想把 Zotero 里的笔记一起导入，再勾“Allow notes access”。只读就够，不要勾写入权限。",
      "复制生成的密钥，粘贴到下面。个人文献库的编号可以不填（连接时自动识别）；群组文献库填群组网址里的数字，或点“列出我的群组”。"]),
      "导入的内容：题目、作者、年份、期刊、DOI、摘要、标签、Zotero 笔记；密钥允许下载文件时，还会下载条目附带的 PDF，交给和“上传 PDF”相同的流程处理。",
      "密钥存在哪里：默认只留在这次运行的内存里；勾选“记住”才保存到你自己账号的数据目录（设置了登录密码时加密保存）。网页上任何时候都看不到已保存的密钥。",
      "不想填密钥？在 Zotero 桌面版里右键文献集 → “导出文献集…” → 选 BibTeX、RIS 或 CSL JSON（可勾选“导出文件”带上 PDF），再到“导入 BibTeX·RIS”页导入。本程序不读 Zotero 正在使用的数据库文件 zotero.sqlite（Zotero 运行时它被锁住）。"]));
  const key = el("input", { type: "password", id: "riZKey", autocomplete: "off", placeholder: "粘贴 Zotero API 密钥（已保存时可留空）" });
  const lt = el("select", { id: "riZType" });
  lt.append(el("option", { value: "user" }, "个人文献库"), el("option", { value: "group" }, "群组文献库"));
  const lid = el("input", { type: "text", id: "riZLib", placeholder: "个人库可留空" });
  const g = el("div", { class: "ri-grid" });
  g.append(riField("API 密钥", key), riField("文献库类型", lt), riField("文献库编号（数字）", lid));
  const r1 = el("div", { class: "kb-row" });
  const conn = kbBtn("连接", riZConfig, "primary"); conn.id = "riZConn";
  r1.append(riCheck("riZRemember", "记住密钥（保存在这个账号里，设置密码后加密）", false), conn,
            kbBtn("列出我的群组", riZGroups), kbBtn("忘记 Zotero 密钥", riZForget));
  const st = el("div", { id: "riZStatus", class: "kb-note" });
  const r2 = el("div", { class: "kb-row" });
  const col = el("select", { id: "riZCol" }); col.append(el("option", { value: "" }, "全部条目（不分文献集）"));
  const q = el("input", { type: "text", id: "riZQ", placeholder: "搜索题目、作者、年份" });
  q.addEventListener("keydown", e => { if (e.key === "Enter") riZItems(0); });
  r2.append(kbBtn("读取文献集", riZCollections), col, q, kbBtn("列出条目", () => riZItems(0)));
  const r3 = el("div", { class: "kb-row" });
  r3.append(riCheck("riZPdf", "下载附带的 PDF（需要密钥有文件权限）", true), riCheck("riZNotes", "导入 Zotero 笔记", true),
            riCheck("riZDups", "已有卡片的也导入", false));
  const r4 = el("div", { class: "kb-row" });
  const imp = kbBtn("导入所选", riZImport, "primary"); imp.id = "riZImport";
  r4.append(kbBtn("全选", () => riSelectAll($("riZList"), true)), kbBtn("全不选", () => riSelectAll($("riZList"), false)), imp,
            el("span", { id: "riZPage", class: "kb-note" }));
  const more = kbBtn("下一页", () => riZItems(RI.zNext)); more.id = "riZMore"; more.disabled = true; r4.append(more);
  p.append(g, r1, st, r2, el("div", { id: "riZMsg", class: "msg" }), el("div", { id: "riZList", class: "ri-list" }), r3, r4);
  return p;
}
function riZShow(s) {
  RI.status = s;
  const box = $("riZStatus"); if (!box) return;
  if (s.library_type) $("riZType").value = s.library_type;
  if (s.library_id) $("riZLib").value = s.library_id;
  $("riZRemember").checked = !!s.remember;
  box.textContent = s.demo ? "在线演示不能联网连接 Zotero，请改用“导入 BibTeX·RIS”。"
    : s.has_key ? `已有密钥（${s.remember ? "已记住" : "只在本次运行中"}）· ${s.library_type === "group" ? "群组" : "个人"}文献库 ${s.library_id || "未填"}`
      + (s.username ? ` · 用户 ${s.username}` : "") + (s.can_files === false ? " · 这个密钥不能下载附件，只导入题录和笔记" : "")
      + (s.remember ? ` · 保存位置：${s.settings_file}` : "")
    : "还没有连接 Zotero。";
}
async function riZConfig() {
  const b = $("riZConn"), m = $("riZMsg");
  busy(b, m, "正在验证密钥……");
  try {
    const r = await post("/api/knowledge/zotero", { action: "config", api_key: $("riZKey").value.trim(), library_type: $("riZType").value,
      library_id: $("riZLib").value.trim(), remember: $("riZRemember").checked });
    $("riZKey").value = ""; b.disabled = false; riZShow(r); kbMsg(m, r.message || "已连接。");
    riZCollections();
  } catch (e) { fail(b, m, e); }
}
async function riZForget() {
  const m = $("riZMsg");
  try { const r = await post("/api/knowledge/zotero", { action: "forget" }); $("riZKey").value = ""; riZShow(r); kbMsg(m, r.message); }
  catch (e) { kbMsg(m, e.message, "err"); }
}
async function riZGroups() {
  const m = $("riZMsg");
  try {
    const r = await post("/api/knowledge/zotero", { action: "groups" });
    kbMsg(m, r.groups.length ? "你的群组（把编号填进“文献库编号”，类型选“群组文献库”，再点“连接”）：" + r.groups.map(g => `${g.name}（${g.id}）`).join("；") : "这个账号没有群组。");
  } catch (e) { kbMsg(m, e.message, "err"); }
}
async function riZCollections() {
  const m = $("riZMsg");
  try {
    const r = await post("/api/knowledge/zotero", { action: "collections" });
    const s = $("riZCol"), keep = s.value;
    while (s.options.length > 1) s.remove(1);
    r.collections.forEach(c => s.append(el("option", { value: c.key }, c.path + (c.items != null ? `（${c.items}）` : ""))));
    s.value = keep;
    kbMsg(m, `读到 ${r.collections.length} 个文献集。选一个（或不选），再点“列出条目”。`);
  } catch (e) { kbMsg(m, e.message, "err"); }
}
async function riZItems(start) {
  const m = $("riZMsg"), box = $("riZList");
  kbMsg(m, "正在读取条目……");
  try {
    const r = await post("/api/knowledge/zotero", { action: "items", collection: $("riZCol").value, q: $("riZQ").value.trim(), start: start || 0 });
    RI.zNext = r.next;
    $("riZMore").disabled = r.next == null;
    $("riZPage").textContent = r.total ? `第 ${r.start + 1}–${r.start + r.items.length} 条，共 ${r.total} 条` : "";
    box.innerHTML = "";
    if (!r.items.length) { kbMsg(m, "没有找到条目。"); return; }
    const rows = r.items.map(it => {
      const c = el("input", { type: "checkbox", "data-ri": it.key, style: "width:auto" }); c.checked = !it.dup;
      return [c, it.title, [it.authors, it.year, it.venue].filter(Boolean).join(" · "), it.children ? `${it.children} 个附件/笔记` : "—", riDupTag(it.dup)];
    });
    box.append(table(["选", "题目", "作者 · 年份 · 期刊", "附件", "知识库里"], rows, { left: 3 }));
    kbMsg(m, `列出 ${r.items.length} 条；已在知识库里的默认不勾选。`);
  } catch (e) { kbMsg(m, e.message, "err"); }
}
async function riZImport() {
  const b = $("riZImport"), m = $("riZMsg"), keys = riPicked($("riZList"));
  if (!keys.length) { kbMsg(m, "请先勾选要导入的条目", "err"); return; }
  busy(b, m, "正在导入……");
  let added = 0, dups = 0, pdfs = 0, notes = [], last = null;
  try {
    for (let i = 0; i < keys.length; i += RI_BATCH) {
      kbMsg(m, `正在导入第 ${i + 1}–${Math.min(i + RI_BATCH, keys.length)} / ${keys.length} 条（下载 PDF 可能要一会儿）……`);
      last = await post("/api/knowledge/zotero", { action: "import", keys: keys.slice(i, i + RI_BATCH), with_pdf: $("riZPdf").checked,
        with_notes: $("riZNotes").checked, include_dups: $("riZDups").checked, use_ai: riUseAi() });
      added += last.added.length; dups += last.skipped_dups; pdfs += last.with_pdf; notes = notes.concat(last.notes || []);
    }
    b.disabled = false;
    riAfterImport({ ...last, added: { length: added }, skipped_dups: dups, with_pdf: pdfs, notes: notes.slice(0, 10) }, m, " Zotero 条目");
  } catch (e) { fail(b, m, e); if (last && typeof kbRenderQueue === "function") kbRenderQueue(last); }
}

// ---------------------------------------------------------------- ② 从 Obsidian 导入
function riVaultInput(id) {
  const v = el("input", { type: "text", id, placeholder: "/Users/你的名字/Documents/我的知识库" });
  v.value = riVault();
  v.addEventListener("change", () => { riSaveVault(v.value.trim()); document.querySelectorAll(".ri-vault").forEach(x => { if (x !== v) x.value = v.value; }); });
  v.classList.add("ri-vault");
  return v;
}
function riObsidianPane() {
  const p = el("div", { class: "ri-sub kb-hidden", "data-sub": "obsidian" });
  p.append(el("h2", {}, "从 Obsidian 导入"),
    riHelp([riSteps("怎么用：", [
      "填 Obsidian 知识库（vault）文件夹的完整路径。Mac 上：在访达里选中这个文件夹，按住 Option 键右键 → “将……拷贝为路径名称”，再粘贴到这里。Obsidian 里也能看到：左下角知识库名 → 管理知识库。",
      "点“列出笔记”。可以只看某个子文件夹或某个标签（例如 paper 或 文献/SPC）。",
      "勾选要导入的笔记，点“导入所选”。笔记里的 YAML 头信息（title、authors、year、doi、tags）、#标签 和 [[双链]] 都会保留；卡片里记下笔记的位置和一个 obsidian:// 回链，点它就能在 Obsidian 里打开原笔记。"]),
      "只读：导入时不会改动你的笔记。程序只读这个文件夹里面的 .md 文件，不跟随符号链接，跳过 .obsidian 等隐藏文件夹。笔记正文作为“我的笔记（来自 Obsidian）”一节放进卡片（单篇 ≤ 512 KB）。"]));
  if (!RI.local) p.append(riLocalNote());
  const vault = riVaultInput("riOVault");
  const folder = el("input", { type: "text", id: "riOFolder", placeholder: "例如 文献笔记（留空 = 整个知识库）" });
  const tag = el("input", { type: "text", id: "riOTag", placeholder: "例如 paper" });
  const q = el("input", { type: "text", id: "riOQ", placeholder: "题目或路径里的字" });
  const g = el("div", { class: "ri-grid" });
  g.append(riField("知识库文件夹（完整路径）", vault), riField("子文件夹（可不填）", folder), riField("标签（可不填）", tag), riField("搜索（可不填）", q));
  const r1 = el("div", { class: "kb-row" });
  const ls = kbBtn("列出笔记", riOList, "primary"); ls.id = "riOListBtn";
  r1.append(ls, el("span", { id: "riOInfo", class: "kb-note" }));
  const r2 = el("div", { class: "kb-row" });
  const imp = kbBtn("导入所选", riOImport, "primary"); imp.id = "riOImport";
  r2.append(kbBtn("全选", () => riSelectAll($("riOList"), true)), kbBtn("全不选", () => riSelectAll($("riOList"), false)),
            riCheck("riODups", "已有卡片的也导入", false), imp);
  p.append(g, r1, el("div", { id: "riOMsg", class: "msg" }), el("div", { id: "riOList", class: "ri-list" }), r2);
  if (!RI.local) [ls, imp].forEach(b => { b.disabled = true; });
  return p;
}
async function riOList() {
  const b = $("riOListBtn"), m = $("riOMsg"), box = $("riOList");
  busy(b, m, "正在读取笔记……");
  try {
    const vault = $("riOVault").value.trim(); riSaveVault(vault);
    const r = await post("/api/knowledge/obsidian", { action: "list", vault, folder: $("riOFolder").value.trim(), tag: $("riOTag").value.trim(), q: $("riOQ").value.trim() });
    b.disabled = false; box.innerHTML = "";
    $("riOInfo").textContent = `知识库“${r.vault_name}”` + (r.is_obsidian ? "" : "（没有找到 .obsidian 文件夹，可能不是 Obsidian 知识库，仍可导入）")
      + (r.tags.length ? ` · 常用标签：${r.tags.slice(0, 12).map(t => "#" + t.tag).join(" ")}` : "") + (r.skipped ? ` · 跳过 ${r.skipped} 个过大或读不了的文件` : "");
    if (!r.notes.length) { kbMsg(m, "没有符合条件的笔记。"); return; }
    const rows = r.notes.map(n => {
      const c = el("input", { type: "checkbox", "data-ri": n.path, style: "width:auto" }); c.checked = !n.dup;
      const tags = el("span"); n.tags.slice(0, 6).forEach(t => tags.append(kbTag("#" + t, "gray")));
      return [c, n.title, n.path, tags, n.exported_by_console ? kbTag("本控制台导出的卡片", "gray") : riDupTag(n.dup)];
    });
    box.append(table(["选", "题目", "位置", "标签", "知识库里"], rows, { left: 3 }));
    kbMsg(m, `列出 ${r.notes.length} 篇笔记；已在知识库里（或由本控制台导出）的默认不勾选。`);
  } catch (e) { fail(b, m, e); }
}
async function riOImport() {
  const b = $("riOImport"), m = $("riOMsg"), paths = riPicked($("riOList"));
  if (!paths.length) { kbMsg(m, "请先勾选要导入的笔记", "err"); return; }
  busy(b, m, "正在导入……");
  try {
    const r = await post("/api/knowledge/obsidian", { action: "import", vault: $("riOVault").value.trim(), paths, include_dups: $("riODups").checked, use_ai: riUseAi() });
    b.disabled = false; riAfterImport(r, m, "笔记");
  } catch (e) { fail(b, m, e); }
}

// ---------------------------------------------------------------- ③ 导入 BibTeX · RIS · CSL JSON
function riRefsPane() {
  const p = el("div", { class: "ri-sub kb-hidden", "data-sub": "refs" });
  p.append(el("h2", {}, "导入 BibTeX · RIS · CSL JSON"),
    riHelp(["适用于 Zotero、EndNote、Mendeley、Google 学术、期刊网站导出的文献文件：BibTeX（.bib）、RIS（.ris）或 CSL JSON（.json）。",
      "先点“识别”看看有哪些条目：与知识库里已有卡片（按 DOI，再按题目）重复的会标出来、默认不勾选。确认后点“导入所选”，条目进入下面的入库队列。",
      "只有题录和摘要时，生成的卡片内容较少（标为“待补全”）；带 PDF 的会读全文片段。本机版可以填 Zotero 导出时勾选“导出文件”得到的文件夹，程序按文件里记录的附件路径找到 PDF 一起导入（只读这个文件夹里面的文件）。"]));
  const file = el("input", { type: "file", id: "riRFile", accept: ".bib,.ris,.json,.txt" });
  const fmt = el("select", { id: "riRFmt" });
  [["auto", "自动识别格式"], ["bibtex", "BibTeX"], ["ris", "RIS"], ["csl", "CSL JSON"]].forEach(([v, t]) => fmt.append(el("option", { value: v }, t)));
  const r1 = el("div", { class: "kb-row" }); r1.append(file, fmt);
  const ta = el("textarea", { id: "riRText", class: "kb-text", placeholder: "也可以把 BibTeX / RIS / CSL JSON 文字直接粘贴在这里" });
  const att = el("input", { type: "text", id: "riRAttach", placeholder: "附件文件夹的完整路径（可不填，仅本机版）" });
  if (!RI.local) { att.disabled = true; att.placeholder = "服务器版不能读你电脑上的文件夹：PDF 请在“上传 PDF”里上传"; }
  const r2 = el("div", { class: "kb-row" });
  const parse = kbBtn("识别", riRParse); parse.id = "riRParse";
  const imp = kbBtn("导入所选", riRImport, "primary"); imp.id = "riRImport";
  r2.append(parse, kbBtn("全选", () => riSelectAll($("riRList"), true)), kbBtn("全不选", () => riSelectAll($("riRList"), false)),
            riCheck("riRDups", "已有卡片的也导入", false), imp);
  p.append(r1, ta, riField("附件文件夹（可不填）", att), r2, el("div", { id: "riRMsg", class: "msg" }), el("div", { id: "riRList", class: "ri-list" }));
  file.onchange = async () => {
    const f = (file.files || [])[0]; file.value = "";
    if (!f) return;
    if (f.size > 10 * 1024 * 1024) { kbMsg($("riRMsg"), "文件超过 10 MB，请拆小一些", "err"); return; }
    try { ta.value = await kbReadFile(f, false); riRParse(); } catch (e) { kbMsg($("riRMsg"), e.message, "err"); }
  };
  return p;
}
async function riRParse() {
  const b = $("riRParse"), m = $("riRMsg"), box = $("riRList"), text = $("riRText").value;
  if (!text.trim()) { kbMsg(m, "请先选择文件或粘贴文字", "err"); return; }
  busy(b, m, "正在识别……");
  try {
    const r = await post("/api/knowledge/refs", { action: "parse", text, fmt: $("riRFmt").value });
    b.disabled = false; box.innerHTML = ""; RI.refs = text;
    const label = { bibtex: "BibTeX", ris: "RIS", csl: "CSL JSON" }[r.format] || r.format;
    const rows = r.items.map((it, i) => {
      const c = el("input", { type: "checkbox", "data-ri": String(i), style: "width:auto" }); c.checked = !it.dup;
      const extra = [it.has_abstract ? "有摘要" : "", it.has_notes ? "有笔记" : "", it.files ? `${it.files} 个附件` : ""].filter(Boolean).join("、");
      return [c, it.title, [it.authors, it.year, it.venue].filter(Boolean).join(" · "), extra || "—", riDupTag(it.dup)];
    });
    box.append(table(["选", "题目", "作者 · 年份 · 期刊", "内容", "知识库里"], rows, { left: 3 }));
    kbMsg(m, `${label} 格式，识别出 ${r.found} 条，其中 ${r.duplicates} 条重复（默认不勾选）。`);
  } catch (e) { fail(b, m, e); }
}
async function riRImport() {
  const b = $("riRImport"), m = $("riRMsg"), text = RI.refs || $("riRText").value;
  const picks = riPicked($("riRList")).map(Number);
  if (!text.trim() || !picks.length) { kbMsg(m, "请先点“识别”，再勾选要导入的条目", "err"); return; }
  busy(b, m, "正在导入……");
  try {
    const body = { action: "import", text, fmt: $("riRFmt").value, picks, include_dups: $("riRDups").checked, use_ai: riUseAi() };
    const att = $("riRAttach").value.trim(); if (att && RI.local) body.attach_dir = att;
    const r = await post("/api/knowledge/refs", body);
    b.disabled = false; riAfterImport(r, m, "文献");
  } catch (e) { fail(b, m, e); }
}

// ---------------------------------------------------------------- ④ 导出到 Obsidian
function riExportPane() {
  const p = el("div", { class: "ri-sub kb-hidden", "data-sub": "export" });
  p.append(el("h2", {}, "导出到 Obsidian"),
    riHelp(["把知识卡片写成 Markdown 笔记，放进你 Obsidian 知识库的一个子文件夹（默认“SPC 知识卡片”，没有就新建）。每篇笔记开头有 title、authors、year、doi、tags 等头信息，Obsidian 的搜索、标签和 Dataview 都能用。",
      "不会覆盖你自己的笔记：同名文件已存在时，新笔记另起名字（例如“题目 (2).md”）。勾选“更新”时，只覆盖本控制台之前导出的同一张卡片（笔记头信息里有 spc_card_id）。",
      "默认只导出你自己的卡片；勾选“包含内置卡片”会连内置的示例卡片一起导出。"]));
  if (!RI.local) p.append(riLocalNote());
  const vault = riVaultInput("riEVault");
  const sub = el("input", { type: "text", id: "riESub" }); sub.value = "SPC 知识卡片";
  const g = el("div", { class: "ri-grid" });
  g.append(riField("知识库文件夹（完整路径）", vault), riField("导出到的子文件夹", sub));
  const r1 = el("div", { class: "kb-row" });
  const go = kbBtn("导出", riExport, "primary"); go.id = "riEGo"; if (!RI.local) go.disabled = true;
  r1.append(riCheck("riEBuiltin", "包含内置卡片", false), riCheck("riEUpdate", "更新之前从本控制台导出的同一张卡片", false), go);
  p.append(g, r1, el("div", { id: "riEMsg", class: "msg" }), el("div", { id: "riEList", class: "ri-list" }));
  return p;
}
async function riExport() {
  const b = $("riEGo"), m = $("riEMsg"), box = $("riEList");
  busy(b, m, "正在写入……");
  try {
    const vault = $("riEVault").value.trim(); riSaveVault(vault);
    const body = { action: "export", vault, subfolder: $("riESub").value.trim(), update: $("riEUpdate").checked };
    if ($("riEBuiltin").checked && typeof KB !== "undefined") body.ids = KB.cards.map(c => c.id);
    const r = await post("/api/knowledge/obsidian", body);
    b.disabled = false; box.innerHTML = "";
    const c = r.counts;
    kbMsg(m, `已写到知识库的“${r.folder}”文件夹：新写 ${c.written + c.renamed} 篇（其中 ${c.renamed} 篇因同名另起名字），更新 ${c.updated} 篇，${c.exists} 篇之前导出过、没有覆盖。`);
    const rows = r.results.map(x => {
      const st = RI_EXPORT_STATUS[x.status] || [x.status, "gray"];
      const a = el("a", { href: x.url }, x.file);
      return [x.title, a, kbTag(st[0], st[1])];
    });
    box.append(table(["卡片", "笔记（点开在 Obsidian 里打开）", "结果"], rows, { left: 2 }));
  } catch (e) { fail(b, m, e); }
}

// ---------------------------------------------------------------- 给 knowledge.js 用的入口
// 返回 [[键, 标签, 元素], …]；knowledge.js 把它们和“上传 PDF”放在同一排子标签里
function kbRefPanes() {
  riStyle();
  RI.local = true;
  const panes = [["zotero", "从 Zotero 导入", riZoteroPane()], ["obsidian", "从 Obsidian 导入", riObsidianPane()],
                 ["refs", "导入 BibTeX·RIS", riRefsPane()], ["export", "导出到 Obsidian", riExportPane()]];
  // 服务器版 / 在线演示：本机文件夹功能不可用；Zotero 状态
  post("/api/knowledge/obsidian", { action: "status" }).then(r => {
    if (r.local_files) return;
    RI.local = false;
    ["riOListBtn", "riOImport", "riEGo"].forEach(id => { const b = $(id); if (b) b.disabled = true; });
    const a = $("riRAttach"); if (a) { a.disabled = true; a.value = ""; a.placeholder = "服务器版不能读你电脑上的文件夹：PDF 请在“上传 PDF”里上传"; }
    ["obsidian", "export"].forEach(k => { const p = document.querySelector(`.ri-sub[data-sub="${k}"]`); if (p && !p.querySelector(".kb-err")) p.insertBefore(riLocalNote(), p.children[2] || null); });
  }).catch(() => {});
  post("/api/knowledge/zotero", { action: "status" }).then(riZShow).catch(() => {});
  return panes;
}
if (typeof window !== "undefined") window.kbRefPanes = kbRefPanes;
if (typeof module !== "undefined") module.exports = { kbRefPanes };
