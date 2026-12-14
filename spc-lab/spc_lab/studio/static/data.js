"use strict";
// 数据页：数据集列表、预览与列概况、从模拟生成数据集
let previewId = null;

function renderDatasetList(list) {
  const box = $("dsList"); box.innerHTML = "";
  if (!list.length) { box.append(el("p", { class: "small" }, "还没有数据集。可以在下面导入文件，或用“模拟”页的设置生成一份模拟数据。")); return; }
  const src = { simulated: "模拟", imported: "导入" };
  box.append(table(["名称", "来源", "行数", "列数", ""], list.map(d => {
    const ops = el("span");
    const pv = el("button", { class: "btn-small" }, "预览"); pv.onclick = () => preview(d.id);
    const rm = el("button", { class: "btn-small" }, "删除");
    rm.onclick = async () => { const r = await post("/api/data/delete", { dataset: d.id }); if (previewId === d.id) $("dsPreview").innerHTML = ""; setDatasets(r.datasets); };
    const ex = el("button", { class: "btn-small" }, "导出 CSV");
    ex.onclick = async () => {
      const r = await post("/api/data/export", { dataset: d.id });
      const a = el("a", { href: URL.createObjectURL(new Blob(["\ufeff" + r.csv], { type: "text/csv" })), download: r.filename });
      document.body.append(a); a.click(); a.remove();
    };
    const use = el("select", { class: "btn-small", "aria-label": "用它分析" });
    [["", "用它分析…"], ["cc", "质量控制图"], ["analysis", "统计分析"], ["cmp", "多图对比与故障定位"], ["forecast", "预测模型"], ["msa", "多元与测量系统"], ["alarm", "可解释报警"]]
      .forEach(([v, t]) => use.append(el("option", { value: v }, t)));
    use.onchange = () => { if (use.value) useDataset(d.id, use.value); use.value = ""; };
    ops.append(use, document.createTextNode(" "), pv, document.createTextNode(" "), ex, document.createTextNode(" "), rm);
    return [d.name, src[d.source] || d.source, d.rows, d.cols, ops];
  })));
}

async function preview(id) {
  previewId = id;
  const ds = DATASETS.find(d => d.id === id);
  $("tfPanel").classList.toggle("hidden", !ds);
  if (ds) { $("tfCols").innerHTML = ""; ds.columns.forEach(c => $("tfCols").append(el("option", { value: c }, c))); }
  const out = $("dsPreview"); out.innerHTML = "";
  try {
    const r = await post("/api/data/preview", { dataset: id, limit: 100 });
    const d = r.dataset;
    out.append(el("h2", {}, d.name));
    const meta = Object.entries(d.meta || {}).filter(([, v]) => v !== null && v !== undefined && typeof v !== "object").map(([k, v]) => `${k}=${v}`).join(" · ");
    if (meta) out.append(el("p", { class: "small" }, meta));
    out.append(el("h2", { style: "margin-top:10px" }, "列概况"));
    out.append(el("div", { class: "scroll" }, ""));
    out.lastChild.append(table(["列", "类型", "有效值", "缺失", "均值", "标准差", "最小", "最大"], r.summary.map(s =>
      [s.name, s.kind === "number" ? "数值" : `文字（${s.levels} 种）`, s.n, s.missing, s.mean, s.sd, s.min, s.max])));
    const miss = r.summary.filter(s => s.missing > 0);
    if (miss.length) out.append(el("p", { class: "msg err" }, `有缺失值：${miss.map(s => `${s.name} 缺 ${s.missing} 个`).join("，")}。计算时会跳过缺失值，结果里会注明用了多少个观测。`));
    out.append(el("h2", { style: "margin-top:10px" }, `前 ${r.rows.length} 行`));
    const sc = el("div", { class: "scroll" }); sc.append(table(d.columns, r.rows, { left: 0 })); out.append(sc);
  } catch (e) { out.append(el("p", { class: "msg err" }, e.message)); }
}

$("simDs").onclick = async () => {
  const btn = $("simDs"), msg = $("simDsMsg");
  busy(btn, msg, "正在生成……");
  try {
    const f = faultBase(); f.delta = +$("delta").value;
    const res = await post("/api/data/simulate", { ...base(), fault: f, length: +$("simLen").value,
      mean: +$("simMean").value, sd: +$("simSd").value, name: $("simName").value, seed: +$("simSeed").value });
    setDatasets(res.datasets); btn.disabled = false;
    msg.textContent = `已生成“${res.dataset.name}”。`;
    preview(res.dataset.id);
  } catch (e) { fail(btn, msg, e); }
};

// ---------------------------------------------------------------- 导入
let upload = null;
function renderRaw() {
  const sh = upload.sheets.find(s => s.name === $("sheet").value) || upload.sheets[0];
  const skip = +$("skip").value || 0, header = $("hasHeader").value === "1";
  const rows = sh.preview.slice(skip);
  const width = Math.max(1, ...rows.map(r => r.length));
  const head = header && rows.length ? Array.from({ length: width }, (_, j) => rows[0][j] || `C${j + 1}`) : Array.from({ length: width }, (_, j) => `C${j + 1}`);
  const body = (header ? rows.slice(1) : rows).map(r => Array.from({ length: width }, (_, j) => r[j] ?? ""));
  const box = $("rawPreview"); box.innerHTML = "";
  box.append(el("p", { class: "small" }, `工作表共 ${sh.rows} 行，下面是开头几行（导入时会自动判断哪些列是数字）：`));
  box.append(table(head, body.slice(0, 15), { left: 0 }));
}
$("file").onchange = async () => {
  const f = $("file").files[0]; if (!f) return;
  const msg = $("impMsg"); msg.className = "msg"; msg.textContent = "正在读取文件……"; $("impBox").classList.add("hidden");
  try {
    const r = await fetch("/api/data/upload", { method: "POST", headers: { "Content-Type": "application/octet-stream", "X-Filename": encodeURIComponent(f.name) }, body: await f.arrayBuffer() });
    const j = await r.json().catch(() => ({ error: `服务器返回 ${r.status}` }));
    if (!r.ok) throw new Error(j.error || `服务器返回 ${r.status}`);
    upload = j; msg.textContent = "";
    $("sheet").innerHTML = ""; j.sheets.forEach(s => $("sheet").append(el("option", { value: s.name }, `${s.name}（${s.rows} 行）`)));
    $("sheetBox").classList.toggle("hidden", j.kind !== "xlsx");
    $("impNote").textContent = j.note; $("skip").value = 0; $("impName").value = "";
    $("impBox").classList.remove("hidden"); renderRaw();
  } catch (e) { msg.className = "msg err"; msg.textContent = e.message; }
};
["sheet", "skip", "hasHeader"].forEach(id => $(id).addEventListener("change", () => upload && renderRaw()));
$("doImport").onclick = async () => {
  const btn = $("doImport"), msg = $("impMsg");
  busy(btn, msg, "正在导入……");
  try {
    const r = await post("/api/data/import", { token: upload.token, sheet: $("sheet").value, skip: +$("skip").value,
                                               header: $("hasHeader").value === "1", name: $("impName").value });
    setDatasets(r.datasets); btn.disabled = false;
    const d = r.dataset;
    msg.textContent = `已导入“${d.name}”：${d.rows} 行，${d.cols} 列，其中数值列 ${d.numeric.length} 个。`;
    preview(d.id);
  } catch (e) { fail(btn, msg, e); }
};

// ---------------------------------------------------------------- 整理
async function transform(op, extra = {}) {
  const msg = $("tfMsg"); msg.className = "msg";
  const columns = [...$("tfCols").selectedOptions].map(o => o.value);
  try {
    const r = await post("/api/data/transform", { dataset: previewId, op, columns, ...extra });
    setDatasets(r.datasets); msg.textContent = `已生成“${r.dataset.name}”：${r.note}。`; preview(r.dataset.id);
  } catch (e) { msg.className = "msg err"; msg.textContent = e.message; }
}
$("tfSelect").onclick = () => transform("select");
$("tfDrop").onclick = () => transform("dropna");
$("tfStack").onclick = () => transform("stack");
$("tfSub").onclick = () => transform("subgroup", { size: +$("tfSize").value });

onDatasets(renderDatasetList);


// “用它分析”：把各页的数据集下拉框都切到这份数据，再打开选中的页面
function useDataset(id, page) {
  document.querySelectorAll("select[data-ds]").forEach(sel => {
    if ([...sel.options].some(o => o.value === id) && sel.value !== id) { sel.value = id; sel.dispatchEvent(new Event("change")); }
  });
  goPage(page);
}

// 公开数据集目录：仓库里已有的直接载入，其余给出下载命令
async function renderCatalog() {
  const box = $("dsCatalog"); if (!box) return;
  let r; try { r = await getJSON("/api/data/catalog"); } catch (e) { box.innerHTML = ""; box.append(el("p", { class: "msg err" }, e.message)); return; }
  box.innerHTML = "";
  if (!r.datasets.length) { box.append(el("p", { class: "small" }, "没有找到仓库的 datasets 目录（单独安装 spc-lab 时没有）。")); return; }
  box.append(table(["名称", "类型", "许可", "状态", ""], r.datasets.map(d => {
    const op = el("span");
    if (d.loaded) op.append(el("span", { class: "small" }, "已载入"));
    else if (d.available) {
      const b = el("button", { class: "btn-small" }, "载入");
      b.onclick = async () => { b.disabled = true; try { const x = await post("/api/data/load_public", { name: d.name }); setDatasets(x.datasets); renderCatalog(); } catch (e) { b.disabled = false; alert(e.message); } };
      op.append(b);
    } else if (!d.manual) {
      const b = el("button", { class: "btn-small", title: d.command }, "复制下载命令");
      b.onclick = async () => { try { await navigator.clipboard.writeText(d.command); b.textContent = "下载命令已复制"; } catch (e) { prompt("在终端里运行：", d.command); } };
      op.append(b);
    }
    const lic = d.license.length > 40 ? d.license.slice(0, 40) + "…" : d.license;
    return [d.name, d.title, el("span", { title: d.license }, lic), d.available ? "本机已有" : "需下载", op];
  }), { left: 3 }));
}
document.addEventListener("pageshown", ev => { if (ev.detail.name === "data") renderCatalog(); });
