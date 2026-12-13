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
    ops.append(pv, document.createTextNode(" "), rm);
    return [d.name, src[d.source] || d.source, d.rows, d.cols, ops];
  })));
}

async function preview(id) {
  previewId = id;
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

onDatasets(renderDatasetList);
