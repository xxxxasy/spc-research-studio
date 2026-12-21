"use strict";
// “我的数据集”：把数据集保存到这台电脑上的数据集库（控制台自己的文件夹 ~/.spc-lab/datasets），关掉控制台也不会丢，
// 下次打开自动放回各页的数据集列表。可以改名、加标签和备注、删除、导出 CSV；模拟数据记下了生成参数的，可以按原参数重新生成。
// 用法：页面里放 <div id="libraryBox"></div>，调用 libraryInit()；其他页面可调用 saveToLibrary(数据集编号或名称) 保存。

let LIB_ITEMS = [], LIB_INFO = {}, LIB_INITED = false, LIB_FILTER = "", LIB_OPEN = null;
const LIB_SOURCE = { simulated: "模拟", imported: "导入" };

const libT = s => (typeof tr === "function" ? tr(s) : s);
const libTime = s => (s ? String(s).replace("T", " ").slice(0, 16) : "—");
const libMB = b => (b >= 1073741824 ? (b / 1073741824).toFixed(2) + " GB" : (b / 1048576).toFixed(b >= 10485760 ? 0 : 1) + " MB");
function libDatasets() { return typeof DATASETS !== "undefined" ? DATASETS : []; }
// 数据集库编号 → 内存里的数据集编号（按当前数据集列表现算，不用再问服务器）
function libLoadedMap() {
  const m = {};
  libDatasets().forEach(d => { const lid = d.meta && d.meta.library_id; if (lid && !m[lid]) m[lid] = d.id; });
  return m;
}
function libApply(r) {
  if (r && Array.isArray(r.items)) {
    LIB_ITEMS = r.items;
    LIB_INFO = { total: r.total_bytes || 0, max: r.max_bytes || 0, maxOne: r.max_dataset_bytes || 0, dir: r.dir || "" };
  }
  if (r && Array.isArray(r.datasets) && typeof setDatasets === "function") setDatasets(r.datasets);   // 会触发重画
  else libRender();
}
async function libRefresh() {
  try { libApply(await post("/api/library/list", {})); }
  catch (e) { libMsg(e.message, true); }
}
function libMsg(text, err) {
  const m = document.getElementById("libMsg");
  if (m) { m.className = "msg" + (err ? " err" : ""); m.textContent = text || ""; }
}
function libDownloadCsv(r) {
  const blob = new Blob(["﻿" + r.csv], { type: "text/csv" });
  if (typeof downloadBlob === "function") return downloadBlob(blob, r.filename);
  const a = el("a", { href: URL.createObjectURL(blob), download: r.filename }); document.body.append(a); a.click(); a.remove();
}

// 其他页面可以调用：把一个数据集（编号或名称）存进“我的数据集”。返回保存后的条目。
async function saveToLibrary(nameOrId, opts = {}) {
  const list = libDatasets();
  const ds = list.find(d => d.id === nameOrId) || list.find(d => d.name === nameOrId);
  const body = { dataset: ds ? ds.id : nameOrId };
  if (opts.name) body.name = opts.name;
  if (opts.tags !== undefined) body.tags = opts.tags;
  if (opts.note !== undefined) body.note = opts.note;
  const r = await post("/api/library/save", body);
  libApply(r);
  libMsg(`${libT("已保存到“我的数据集”：")}${r.item.name}`);
  return r.item;
}

// ---------------------------------------------------------------- 画表
function libUnsaved() {
  // 示例数据和内置数据集每次都能重新载入，不用提醒保存
  return libDatasets().filter(d => !(d.meta && d.meta.library_id) && !(d.meta && (d.meta.sample || d.meta.builtin)));
}
function libRenderUnsaved(box) {
  const list = libUnsaved();
  box.innerHTML = "";
  if (!list.length) return;
  box.append(el("h4", {}, libT("还没保存的数据集（关掉控制台会丢失）")));
  box.append(table(["名称", "来源", "行 × 列", ""], list.map(d => {
    const b = el("button", { class: "btn-small primary" }, libT("保存到我的数据集"));
    b.onclick = async () => {
      b.disabled = true;
      try { await saveToLibrary(d.id); } catch (e) { b.disabled = false; libMsg(e.message, true); }
    };
    return [d.name, LIB_SOURCE[d.source] || d.source, `${d.rows} × ${d.cols}`, b];
  })));
}
function libActions(it, loadedId) {
  const ops = el("span", { class: "lib-ops" });
  const add = (label, fn, title) => {
    const b = el("button", { class: "btn-small", ...(title ? { title } : {}) }, libT(label));
    b.onclick = async () => { b.disabled = true; try { await fn(b); } catch (e) { libMsg(e.message, true); } b.disabled = false; };
    ops.append(b, document.createTextNode(" "));
    return b;
  };
  const ld = add(loadedId ? "已载入" : "载入", async () => {
    const r = await post("/api/library/load", { id: it.id });
    libApply(r); libMsg(`${libT("已放回数据集列表：")}${r.dataset.name}`);
  }, "放回各页的数据集列表");
  if (loadedId) ld.disabled = true;
  add("重命名", async () => {
    const name = prompt(libT("新名称："), it.name);
    if (name === null || !name.trim() || name.trim() === it.name) return;
    libApply(await post("/api/library/rename", { id: it.id, name: name.trim() }));
  });
  add("标签/备注", async () => {
    const tags = prompt(libT("标签（用逗号分隔，最多 10 个）："), (it.tags || []).join("，"));
    if (tags === null) return;
    const note = prompt(libT("备注："), it.note || "");
    if (note === null) return;
    libApply(await post("/api/library/rename", { id: it.id, tags, note }));
  });
  add("导出 CSV", async () => libDownloadCsv(await post("/api/library/export", { id: it.id })));
  if (it.regenerable) add("重新生成", async () => {
    const r = await post("/api/library/regenerate", { id: it.id });
    libApply(r);
    libMsg(`${libT("已按原参数重新生成：")}${r.dataset.name}${r.identical ? libT("（和保存的数据完全一致）") : libT("（和保存的数据不完全一致：可能程序版本不同）")}`, !r.identical);
  }, "用保存的生成参数（方程、故障、随机种子等）重新生成一份");
  add("参数", async () => { LIB_OPEN = LIB_OPEN === it.id ? null : it.id; libRender(); }, "查看生成参数和元信息");
  add("删除", async () => {
    if (!confirm(`${libT("从“我的数据集”删除")}“${it.name}”？${libT("（电脑上的文件会删掉；已放回列表的那份在关掉控制台前还能用）")}`)) return;
    libApply(await post("/api/library/delete", { id: it.id }));
  });
  return ops;
}
function libRender() {
  const box = document.getElementById("libraryBox");
  if (!box) return;
  if (!box.querySelector("#libList")) {
    box.innerHTML = "";
    // 标题由外面的“我的数据集”折叠栏给出；页面里没有折叠栏时才自己加标题
    if (!(box.closest && box.closest("details"))) box.append(el("h2", {}, libT("我的数据集")));
    box.append(el("p", { class: "small", id: "libNote" }, ""));
    const bar = el("div", { class: "row" });
    const q = el("input", { id: "libFilter", type: "search", placeholder: libT("按名称、标签或备注筛选"), "aria-label": libT("筛选我的数据集") });
    q.oninput = () => { LIB_FILTER = q.value.trim().toLowerCase(); libRender(); };
    const rf = el("button", { class: "btn-small" }, libT("刷新"));
    rf.onclick = () => libRefresh();
    bar.append(q, rf);
    box.append(bar, el("div", { id: "libUnsaved" }), el("div", { id: "libList", class: "scroll" }), el("div", { id: "libMsg", class: "msg" }));
  }
  $("libNote").textContent = `${libT("保存在这台电脑上，关掉控制台也不会丢，下次打开自动放回数据集列表。")}`
    + (LIB_INFO.max ? ` ${libT("已用")} ${libMB(LIB_INFO.total)} / ${libMB(LIB_INFO.max)}${libT("；单份上限")} ${libMB(LIB_INFO.maxOne)}。` : "")
    + (LIB_INFO.dir ? ` ${libT("位置：")}${LIB_INFO.dir}` : "");
  libRenderUnsaved($("libUnsaved"));
  const list = $("libList"); list.innerHTML = "";
  const loaded = libLoadedMap();
  const items = LIB_ITEMS.filter(it => !LIB_FILTER || [it.name, it.note, ...(it.tags || [])].join(" ").toLowerCase().includes(LIB_FILTER));
  if (!LIB_ITEMS.length) { list.append(el("p", { class: "small" }, libT("还没有保存过数据集。上面列出的数据集点“保存到我的数据集”即可。"))); return; }
  if (!items.length) { list.append(el("p", { class: "small" }, libT("没有符合筛选条件的数据集。"))); return; }
  const t = table(["名称", "行 × 列", "来源", "保存时间", "标签", "备注", ""], items.map(it => {
    const types = `${it.rows} × ${it.cols}`;
    const tip = `${libT("数值列")} ${it.numeric}，${libT("文字列")} ${it.text}`;
    return [it.name, el("span", { title: tip }, types), it.origin || LIB_SOURCE[it.source] || it.source,
            el("span", { title: `${libT("最后修改：")}${libTime(it.updated)}` }, libTime(it.saved)),
            (it.tags || []).join("，") || "—", it.note ? (it.note.length > 40 ? it.note.slice(0, 40) + "…" : it.note) : "—",
            libActions(it, loaded[it.id])];
  }), { left: 1 });
  list.append(t);
  const open = LIB_OPEN && LIB_ITEMS.find(it => it.id === LIB_OPEN);
  if (open) {
    const pre = el("pre", { class: "small lib-meta" }, JSON.stringify({ 名称: open.name, 列: open.columns, 生成参数与元信息: open.meta }, null, 1));
    list.append(el("h4", {}, `${libT("生成参数与元信息：")}${open.name}`), pre);
  }
}

function libraryInit() {
  if (LIB_INITED) { libRefresh(); return; }
  LIB_INITED = true;
  if (typeof onDatasets === "function") onDatasets(() => libRender());
  document.addEventListener("pageshown", e => { if (e.detail && e.detail.name === "data") libRefresh(); });
  libRender();
  libRefresh();
}
if (typeof window !== "undefined") {
  window.saveToLibrary = saveToLibrary; window.libraryInit = libraryInit;
  // 页面里有 #libraryBox 但没人调用 libraryInit 时，自己启动
  const auto = () => { if (!LIB_INITED && document.getElementById("libraryBox")) libraryInit(); };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", auto); else auto();
}

// 关窗口或刷新时：还有没保存的数据集就请浏览器先问一声（浏览器只显示它自己的通用提示文字）
function libBeforeUnload(ev) {
  let n = 0;
  try { n = libUnsaved().length; } catch (e) { n = 0; }
  if (!n) return undefined;
  const text = `${n} ${libT("份数据集还没保存到“我的数据集”，关掉控制台会丢失。")}`;
  ev.preventDefault();
  ev.returnValue = text;
  return text;
}
if (typeof window !== "undefined" && window.addEventListener) window.addEventListener("beforeunload", libBeforeUnload);
