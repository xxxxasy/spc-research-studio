"use strict";
// 文献知识库的“导入与同步”面板：Zotero（网页接口）、Obsidian（本机文件夹或上传 .zip；导出为 .zip 或写入文件夹）、
// 文献文件（BibTeX·RIS·CSL JSON），以及把卡片导出成 BibTeX / RIS / CSL JSON / Obsidian 知识库。
// knowledge.js 调用 kbSyncPanel() 得到一个可折叠的面板；导入的条目都进入同一个入库队列，之后照常“开始处理”。
// 依赖 common.js（$、el、post、busy、fail、table、makeCollapsible）和 knowledge.js（kbRenderQueue、kbMsg、kbBtn、kbTag、kbSaveB64、KB）。
// 导入的文件只当数据：不执行其中任何内容，界面上只用 textContent 显示。

const RI = { status: null, local: true, refs: null, zItems: [], zNext: null, notes: [], obsSrc: "folder", zip: null };
const RI_MAX_ZIP = 50 * 1024 * 1024;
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
.ri-help{font-size:12px;line-height:1.6;color:var(--muted,#66736b);background:var(--bg,#f7faf8);border:1px solid var(--line,#d7e0da);border-radius:8px;padding:8px 10px;margin:6px 0 10px}
.ri-help b{color:var(--ink,#1d2a22)}
.ri-help ol{margin:4px 0;padding-left:18px}
.ri-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:8px;align-items:end}
.ri-grid label{font-size:12px;color:var(--muted,#66736b)}
.ri-list{max-height:380px;overflow:auto;margin-top:8px}
.ri-list td{vertical-align:top}
.ri-check{display:flex;gap:6px;align-items:center;font-size:13px}
.ri-check input{width:auto}
.ri-block{border-top:1px solid var(--line,#d7e0da);margin-top:12px;padding-top:8px}
.ri-block h4{margin:0 0 4px;font-size:14px}
.kb-sync .ri-sub h3{font-size:15px;margin:4px 0}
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
  const parts = [`已把 ${r.added.length} 篇${what}加入“批量上传”页的入库队列`];
  if (r.skipped_dups) parts.push(`跳过 ${r.skipped_dups} 篇与已有卡片重复的`);
  if (r.with_pdf) parts.push(`其中 ${r.with_pdf} 篇带 PDF 全文`);
  kbMsg(m, parts.join("，") + "。点“开始处理”生成知识卡片。" + ((r.notes || []).length ? " 提示：" + r.notes.join("；") : "")
    + ((r.errors || []).length ? " 未导入：" + r.errors.join("；") : ""), (r.errors || []).length ? "err" : "");
  if (r.added.length && typeof kbShowTab === "function") {
    m.append(" ", kbBtn("去处理", () => { kbShowTab("upload"); const s = $("kbStart"); if (s && s.scrollIntoView) s.scrollIntoView({ behavior: "smooth", block: "center" }); }));
  }
}
function riSelectAll(box, on) { box.querySelectorAll("input[type=checkbox][data-ri]").forEach(c => { if (!c.disabled) c.checked = on; }); }
function riPicked(box) { return Array.from(box.querySelectorAll("input[type=checkbox][data-ri]:checked")).map(c => c.dataset.ri); }
function riDupTag(dup) { return dup ? kbTag(dup.startsWith("（") ? dup.replace(/[（）]/g, "") : "已有卡片 " + dup, "gray") : kbTag("新", ""); }
function riVault() { try { return localStorage.getItem("spcKbVault") || ""; } catch (e) { return ""; } }
function riSaveVault(v) { try { localStorage.setItem("spcKbVault", v); } catch (e) { /* 隐私模式 */ } }
function riLocalNote() {
  return el("div", { class: "kb-err" }, "服务器版和在线演示不能读写你电脑上的文件夹。请在本机版（桌面版）里使用这一项；也可以改用“上传 .zip”或“文献文件”。");
}

// ---------------------------------------------------------------- ① 从 Zotero 导入（网页接口）
function riZoteroPane() {
  const p = el("div", { class: "ri-sub kb-hidden", "data-sub": "zotero" });
  p.append(el("h3", {}, "从 Zotero 导入"),
    riHelp([riSteps("第一次使用：", [
      "打开 zotero.org 并登录 → Settings（设置）→ Security → Create new private key（新建私有密钥）。",
      "勾选“Allow library access”（读文献库）；想把 Zotero 里的笔记一起导入，再勾“Allow notes access”。只读就够，不要勾写入权限。",
      "复制生成的密钥，粘贴到下面。个人文献库的编号可以不填（连接时自动识别）；群组文献库填群组网址里的数字，或点“列出我的群组”。"]),
      "先点“测试连接”看看密钥能不能用（只测试，不保存）；再点“连接”。可以勾选条目导入，也可以点“导入整个文献集”（不选文献集时是整个文献库）。",
      "导入的内容：题目、作者、年份、期刊、DOI、摘要、标签、Zotero 笔记；密钥允许下载文件时，还会下载条目附带的 PDF，交给和“上传 PDF”相同的流程处理。与已有卡片重复的（按 DOI，再按题目和年份）自动跳过。",
      "密钥存在哪里：默认只留在这次运行的内存里；勾选“记住”才保存到你自己账号的数据目录（设置了登录密码时加密保存）。网页上任何时候都看不到已保存的密钥。",
      "不想填密钥？在 Zotero 桌面版里右键文献集 → “导出文献集…” → 选 BibTeX、RIS 或 CSL JSON（可勾选“导出文件”带上 PDF），再到“文献文件”页导入。本程序不读 Zotero 正在使用的数据库文件 zotero.sqlite（Zotero 运行时它被锁住）。"]));
  const key = el("input", { type: "password", id: "riZKey", autocomplete: "off", placeholder: "粘贴 Zotero API 密钥（已保存时可留空）" });
  const lt = el("select", { id: "riZType" });
  lt.append(el("option", { value: "user" }, "个人文献库"), el("option", { value: "group" }, "群组文献库"));
  const lid = el("input", { type: "text", id: "riZLib", placeholder: "个人库可留空" });
  const g = el("div", { class: "ri-grid" });
  g.append(riField("API 密钥", key), riField("文献库类型", lt), riField("文献库编号（数字）", lid));
  const r1 = el("div", { class: "kb-row" });
  const conn = kbBtn("连接", riZConfig, "primary"); conn.id = "riZConn";
  const test = kbBtn("测试连接", riZTest); test.id = "riZTest";
  r1.append(riCheck("riZRemember", "记住密钥（保存在这个账号里，设置密码后加密）", false), test, conn,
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
  const all = kbBtn("导入整个文献集", riZImportAll); all.id = "riZAll";
  all.title = "不用勾选：导入上面所选文献集里的全部条目（不选文献集时是整个文献库，最多 2000 篇）";
  r4.append(kbBtn("全选", () => riSelectAll($("riZList"), true)), kbBtn("全不选", () => riSelectAll($("riZList"), false)), imp, all,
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
  box.textContent = s.demo ? "在线演示不能联网连接 Zotero，请改用“文献文件”。"
    : s.has_key ? `已有密钥（${s.remember ? "已记住" : "只在本次运行中"}）· ${s.library_type === "group" ? "群组" : "个人"}文献库 ${s.library_id || "未填"}`
      + (s.username ? ` · 用户 ${s.username}` : "") + (s.can_files === false ? " · 这个密钥不能下载附件，只导入题录和笔记" : "")
      + (s.remember ? ` · 保存位置：${s.settings_file}` : "")
    : "还没有连接 Zotero。";
}
async function riZConfig() {
  const b = $("riZConn"), m = $("riZMsg");
  busy(b, m, "正在验证密钥……");
  try {
    const r = await post("/api/knowledge/zotero", { action: "config", ...riZBody(), remember: $("riZRemember").checked });
    $("riZKey").value = ""; b.disabled = false; riZShow(r); kbMsg(m, r.message || "已连接。");
    riZCollections();
  } catch (e) { fail(b, m, e); }
}
function riZBody() {
  return { api_key: $("riZKey").value.trim(), library_type: $("riZType").value, library_id: $("riZLib").value.trim() };
}
async function riZTest() {
  const b = $("riZTest"), m = $("riZMsg");
  busy(b, m, "正在测试连接……");
  try { const r = await post("/api/knowledge/zotero", { action: "test", ...riZBody() }); b.disabled = false; kbMsg(m, r.message); }
  catch (e) { fail(b, m, e); }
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
async function riZImportAll() {
  const b = $("riZAll"), m = $("riZMsg"), col = $("riZCol");
  const what = col.value ? `文献集“${col.options[col.selectedIndex].textContent}”` : "整个文献库";
  if (typeof window !== "undefined" && window.confirm && !window.confirm(`导入${what}里的全部条目？已有卡片的会自动跳过。`)) return;
  busy(b, m, "正在读取条目列表……");
  try {
    const r = await post("/api/knowledge/zotero", { action: "keys", collection: col.value });
    b.disabled = false;
    if (!r.keys.length) { kbMsg(m, "这里没有条目。"); return; }
    if (r.truncated) kbMsg(m, `共 ${r.total} 条，这次先导入前 ${r.keys.length} 条。`);
    await riZImport(r.keys);
  } catch (e) { fail(b, m, e); }
}
async function riZImport(allKeys) {
  const b = $("riZImport"), m = $("riZMsg"), keys = Array.isArray(allKeys) ? allKeys : riPicked($("riZList"));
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

// ---------------------------------------------------------------- ② Obsidian：导入（本机文件夹 / 上传 .zip）与导出
function riVaultInput(id) {
  const v = el("input", { type: "text", id, placeholder: "/Users/你的名字/Documents/我的知识库" });
  v.value = riVault();
  v.addEventListener("change", () => { riSaveVault(v.value.trim()); document.querySelectorAll(".ri-vault").forEach(x => { if (x !== v) x.value = v.value; }); });
  v.classList.add("ri-vault");
  return v;
}
function riObsSrc(src) {
  RI.obsSrc = src === "zip" ? "zip" : "folder";
  document.querySelectorAll("#knowledgeBox .ri-obs-src button").forEach(b => b.classList.toggle("on", b.dataset.src === RI.obsSrc));
  const f = $("riOFolderBox"), z = $("riOZipBox");
  if (f) f.classList.toggle("kb-hidden", RI.obsSrc !== "folder");
  if (z) z.classList.toggle("kb-hidden", RI.obsSrc !== "zip");
  const list = $("riOList"); if (list) list.innerHTML = "";
}
function riObsidianPane() {
  const p = el("div", { class: "ri-sub kb-hidden", "data-sub": "obsidian" });
  p.append(el("h3", {}, "Obsidian"),
    riHelp([riSteps("导入笔记：", [
      "选来源：“本机文件夹”填知识库（vault）文件夹的完整路径（本机版可用。Mac 上在访达里选中文件夹，按住 Option 键右键 → “将……拷贝为路径名称”）；或者“上传 .zip”：在访达里右键知识库文件夹 → 压缩，再选这个 .zip（≤ 50 MB，服务器版也能用）。",
      "点“列出笔记”。可以只看某个子文件夹或某个标签（例如 paper 或 文献/SPC）。",
      "勾选要导入的笔记，点“导入所选”。YAML 头信息（title、authors、year、doi、tags）、#标签 和 [[双链]] 都会保留：双链指向的笔记如果也是卡片，就显示为“相关卡片”；卡片里记下原笔记的位置和 obsidian:// 回链。"]),
      "只读：导入时不改动你的笔记，压缩包也只在内存里读、不解压到硬盘。只读 .md 文件，跳过 .obsidian 等隐藏文件夹和符号链接；笔记里的文字只当数据。笔记正文作为“我的笔记（来自 Obsidian）”一节放进卡片（单篇 ≤ 512 KB）。",
      riSteps("导出卡片：", [
        "“下载为 Obsidian 知识库（.zip）”：每张卡片一篇笔记（头信息 + 各小节 + “相关卡片”双链）和一篇索引笔记，解压到你的知识库里即可。",
        "“直接写入本机知识库文件夹”（本机版）：写进知识库里的一个子文件夹。不会覆盖你自己的笔记：同名时另起名字；勾选“更新”时只覆盖本控制台之前导出的同一张卡片。"])]));
  const src = el("div", { class: "ri-subtabs ri-obs-src" });
  [["folder", "本机文件夹"], ["zip", "上传 .zip"]].forEach(([k, t]) => { const b = el("button", { type: "button", "data-src": k }, t); b.onclick = () => riObsSrc(k); src.append(b); });
  const fbox = el("div", { id: "riOFolderBox" });
  if (!RI.local) fbox.append(riLocalNote());
  const vault = riVaultInput("riOVault");
  fbox.append(riField("知识库文件夹（完整路径）", vault));
  const zbox = el("div", { id: "riOZipBox", class: "kb-hidden" });
  const zf = el("input", { type: "file", id: "riOZip", accept: ".zip" });
  zbox.append(zf, el("span", { id: "riOZipInfo", class: "kb-note" }));
  zf.onchange = async () => {
    const f = (zf.files || [])[0]; zf.value = "";
    if (!f) return;
    if (f.size > RI_MAX_ZIP) { kbMsg($("riOMsg"), "压缩包超过 50 MB：可以只压缩放文献笔记的那个子文件夹", "err"); return; }
    try { RI.zip = { name: f.name, b64: await kbReadFile(f, true) }; $("riOZipInfo").textContent = ` 已选：${f.name}（${(f.size / 1048576).toFixed(1)} MB）`; riOList(); }
    catch (e) { kbMsg($("riOMsg"), e.message, "err"); }
  };
  const folder = el("input", { type: "text", id: "riOFolder", placeholder: "例如 文献笔记（留空 = 整个知识库）" });
  const tag = el("input", { type: "text", id: "riOTag", placeholder: "例如 paper" });
  const q = el("input", { type: "text", id: "riOQ", placeholder: "题目或路径里的字" });
  const g = el("div", { class: "ri-grid" });
  g.append(riField("子文件夹（可不填）", folder), riField("标签（可不填）", tag), riField("搜索（可不填）", q));
  const r1 = el("div", { class: "kb-row" });
  const ls = kbBtn("列出笔记", riOList, "primary"); ls.id = "riOListBtn";
  r1.append(ls, el("span", { id: "riOInfo", class: "kb-note" }));
  const r2 = el("div", { class: "kb-row" });
  const imp = kbBtn("导入所选", riOImport, "primary"); imp.id = "riOImport";
  r2.append(kbBtn("全选", () => riSelectAll($("riOList"), true)), kbBtn("全不选", () => riSelectAll($("riOList"), false)),
            riCheck("riODups", "已有卡片的也导入", false), imp);
  // 导出
  const ex = el("div", { class: "ri-block" });
  ex.append(el("h4", {}, "导出卡片到 Obsidian"));
  const sub = el("input", { type: "text", id: "riESub" }); sub.value = "SPC 知识卡片";
  const eg = el("div", { class: "ri-grid" }); eg.append(riField("知识库里的子文件夹", sub));
  const er = el("div", { class: "kb-row" });
  const dl = kbBtn("下载为 Obsidian 知识库（.zip）", () => riExportZip(dl, "riEMsg"), "primary"); dl.id = "riEZip";
  const go = kbBtn("直接写入本机知识库文件夹", riExport); go.id = "riEGo"; if (!RI.local) go.disabled = true;
  er.append(dl, go, riCheck("riEUpdate", "更新之前从本控制台导出的同一张卡片", false));
  ex.append(eg, er, el("div", { id: "riEMsg", class: "msg" }), el("div", { id: "riEList", class: "ri-list" }));
  p.append(src, fbox, zbox, g, r1, el("div", { id: "riOMsg", class: "msg" }), el("div", { id: "riOList", class: "ri-list" }), r2, ex);
  return p;
}
function riObsBody(action) {
  if (RI.obsSrc === "zip") {
    if (!RI.zip) throw new Error("请先选择 Obsidian 知识库的 .zip 文件");
    return { action: "zip_" + action, zip_base64: RI.zip.b64, filename: RI.zip.name };
  }
  if (!RI.local) throw new Error("服务器版和在线演示不能读你电脑上的文件夹：请改用“上传 .zip”");
  const vault = $("riOVault").value.trim(); riSaveVault(vault);
  return { action, vault };
}
async function riOList() {
  const b = $("riOListBtn"), m = $("riOMsg"), box = $("riOList");
  let body;
  try { body = riObsBody("list"); } catch (e) { kbMsg(m, e.message, "err"); return; }
  busy(b, m, "正在读取笔记……");
  try {
    const r = await post("/api/knowledge/obsidian", { ...body, folder: $("riOFolder").value.trim(), tag: $("riOTag").value.trim(), q: $("riOQ").value.trim() });
    b.disabled = false; box.innerHTML = "";
    $("riOInfo").textContent = `知识库“${r.vault_name}”` + (r.is_obsidian ? "" : "（没有找到 .obsidian 文件夹，可能不是 Obsidian 知识库，仍可导入）")
      + (r.tags.length ? ` · 常用标签：${r.tags.slice(0, 12).map(t => "#" + t.tag).join(" ")}` : "")
      + (r.skipped ? ` · 跳过 ${r.skipped} 个过大、读不了或路径不安全的文件` : "");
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
  let body;
  try { body = riObsBody("import"); } catch (e) { kbMsg(m, e.message, "err"); return; }
  busy(b, m, "正在导入……");
  try {
    const r = await post("/api/knowledge/obsidian", { ...body, paths, include_dups: $("riODups").checked, use_ai: riUseAi() });
    b.disabled = false; riAfterImport(r, m, "笔记");
  } catch (e) { fail(b, m, e); }
}

// ---------------------------------------------------------------- ③ 导入 BibTeX · RIS · CSL JSON
function riRefsPane() {
  const p = el("div", { class: "ri-sub kb-hidden", "data-sub": "refs" });
  p.append(el("h3", {}, "导入 BibTeX · RIS · CSL JSON"),
    riHelp(["适用于 Zotero、EndNote、Mendeley、Google 学术、期刊网站导出的文献文件：BibTeX（.bib）、RIS（.ris）或 CSL JSON（.json）。",
      "先点“识别”看看有哪些条目：与知识库里已有卡片（按 DOI，再按题目和年份）重复的会标出来、默认不勾选。确认后点“导入所选”，条目进入“批量上传”页的入库队列。",
      "读取的字段：题目、作者、年份、期刊、DOI、摘要、关键词（标签）、笔记（note / N1）、引用键。BibTeX 里的 LaTeX 写法（{\\\"u}、\\'{e}、\\& 等）会转成普通文字；@string 缩写会展开。",
      "只有题录和摘要时，生成的卡片内容较少（标为“待补全”）；带 PDF 的会读全文片段。本机版可以填 Zotero 导出时勾选“导出文件”得到的文件夹，程序按文件里记录的附件路径找到 PDF 一起导入（只读这个文件夹里面的文件）。"]));
  const file = el("input", { type: "file", id: "riRFile", accept: ".bib,.ris,.json,.txt" });
  const fmt = el("select", { id: "riRFmt" });
  [["auto", "自动识别格式"], ["bibtex", "BibTeX"], ["ris", "RIS"], ["csl", "CSL JSON"]].forEach(([v, t]) => fmt.append(el("option", { value: v }, t)));
  const r1 = el("div", { class: "kb-row" }); r1.append(file, fmt);
  const ta = el("textarea", { id: "riRText", class: "kb-text", placeholder: "也可以把 BibTeX / RIS / CSL JSON 文字直接粘贴在这里" });
  const att = el("input", { type: "text", id: "riRAttach", placeholder: "附件文件夹的完整路径（可不填，仅本机版）" });
  if (!RI.local) { att.disabled = true; att.placeholder = "服务器版不能读你电脑上的文件夹：PDF 请在“批量上传”里上传"; }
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

// ---------------------------------------------------------------- ④ 导出卡片（BibTeX / RIS / CSL JSON / Obsidian）
function riExportIds() {
  // 勾选“包含内置卡片”时导出全部卡片；否则只导出你自己的（服务器端默认）
  const all = $("riXBuiltin") && $("riXBuiltin").checked;
  return all ? { include_builtin: true } : {};
}
async function riExportRefs(fmt, btn) {
  const m = $("riXMsg");
  busy(btn, m, "正在导出……");
  try {
    const r = await post("/api/knowledge/refs", { action: "export", fmt, ...riExportIds() });
    btn.disabled = false;
    const a = el("a", { href: URL.createObjectURL(new Blob([r.text], { type: r.mime + ";charset=utf-8" })), download: r.name });
    document.body.append(a); a.click(); a.remove();
    const label = { bibtex: "BibTeX", ris: "RIS", csl: "CSL JSON" }[fmt];
    kbMsg(m, `已导出 ${r.count} 张卡片为 ${label}（${r.name}）。可以导入 Zotero、EndNote、JabRef，或直接给 LaTeX / Pandoc 引用。`);
  } catch (e) { fail(btn, m, e); }
}
async function riExportZip(btn, msgId) {
  const b = btn instanceof Node ? btn : $("riEZip"), m = $(typeof msgId === "string" ? msgId : "riEMsg");
  busy(b, m, "正在打包……");
  try {
    const r = await post("/api/knowledge/obsidian", { action: "export_zip", folder: $("riESub").value.trim(), ...riExportIds() });
    b.disabled = false; kbSaveB64(r.base64, r.name, "application/zip");
    kbMsg(m, `已打包 ${r.count} 张卡片（文件夹“${r.folder}”，含索引笔记，${r.links} 条卡片之间的双链）。解压到你的 Obsidian 知识库里即可。`);
  } catch (e) { fail(b, m, e); }
}
async function riExport() {
  const b = $("riEGo"), m = $("riEMsg"), box = $("riEList");
  const vault = $("riOVault").value.trim();
  if (!vault) { kbMsg(m, "请先在上面“本机文件夹”里填知识库文件夹的完整路径", "err"); return; }
  busy(b, m, "正在写入……");
  try {
    riSaveVault(vault);
    const body = { action: "export", vault, subfolder: $("riESub").value.trim(), update: $("riEUpdate").checked };
    if ($("riXBuiltin") && $("riXBuiltin").checked && typeof KB !== "undefined") body.ids = KB.cards.map(c => c.id);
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
function riExportRow() {
  const d = el("div", { class: "ri-block" });
  d.append(el("h4", {}, "导出知识卡片"),
    el("p", { class: "small" }, "把卡片导出成文献文件（BibTeX、RIS、CSL JSON：题目、作者、年份、期刊、DOI、摘要、标签），或打包成 Obsidian 知识库。默认只导出你自己的卡片。"));
  const r = el("div", { class: "kb-row" });
  [["bibtex", "BibTeX（.bib）"], ["ris", "RIS（.ris）"], ["csl", "CSL JSON（.json）"]].forEach(([f, t]) => {
    const b = kbBtn(t, () => riExportRefs(f, b)); r.append(b);
  });
  const z = kbBtn("Obsidian 知识库（.zip）", () => riExportZip(z, "riXMsg")); r.append(z, riCheck("riXBuiltin", "包含内置卡片", false));
  d.append(r, el("div", { id: "riXMsg", class: "msg" }));
  return d;
}

// ---------------------------------------------------------------- 给 knowledge.js 用的入口：可折叠的“导入与同步”面板
function riShowSub(k) {
  document.querySelectorAll("#knowledgeBox .ri-tabs button").forEach(b => b.classList.toggle("on", b.dataset.sub === k));
  document.querySelectorAll("#knowledgeBox .ri-sub").forEach(p => p.classList.toggle("kb-hidden", p.dataset.sub !== k));
}
function kbSyncPanel() {
  riStyle();
  RI.local = true;
  const panel = el("div", { class: "panel kb-sync", id: "kbSync" });
  panel.append(el("h2", {}, "导入与同步"),
    el("p", { class: "small" }, "从 Zotero、Obsidian 或文献文件（BibTeX·RIS·CSL JSON）批量导入题录、摘要、标签和笔记，或把知识卡片导出到这些软件。导入的条目进入“批量上传”页的入库队列，点“开始处理”生成卡片；与已有卡片重复的（按 DOI，再按题目和年份）默认跳过。"));
  const tabs = el("div", { class: "ri-subtabs ri-tabs" });
  const panes = [["zotero", "Zotero", riZoteroPane()], ["obsidian", "Obsidian", riObsidianPane()],
                 ["refs", "文献文件（BibTeX·RIS·CSL JSON）", riRefsPane()]];
  panes.forEach(([k, label]) => { const b = el("button", { type: "button", "data-sub": k }, label); b.onclick = () => riShowSub(k); tabs.append(b); });
  panel.append(tabs);
  panes.forEach(([, , p]) => panel.append(p));
  panel.append(riExportRow());
  // 服务器版 / 在线演示：本机文件夹功能不可用（改用上传 .zip）；Zotero 状态
  post("/api/knowledge/obsidian", { action: "status" }).then(r => {
    if (r.local_files) return;
    RI.local = false;
    const go = $("riEGo"); if (go) go.disabled = true;
    const a = $("riRAttach"); if (a) { a.disabled = true; a.value = ""; a.placeholder = "服务器版不能读你电脑上的文件夹：PDF 请在“批量上传”里上传"; }
    const fb = $("riOFolderBox"); if (fb && !fb.querySelector(".kb-err")) fb.prepend(riLocalNote());
    riObsSrc("zip");
  }).catch(() => {});
  post("/api/knowledge/zotero", { action: "status" }).then(riZShow).catch(() => {});
  setTimeout(() => { riShowSub("zotero"); riObsSrc(RI.obsSrc); }, 0);
  if (typeof makeCollapsible === "function") makeCollapsible(panel, { key: "kb-sync", open: false });
  return panel;
}
if (typeof window !== "undefined") window.kbSyncPanel = kbSyncPanel;

// 英文界面文字见 i18n.js 末尾（“导入与同步”一节）
if (typeof module !== "undefined") module.exports = { kbSyncPanel };
