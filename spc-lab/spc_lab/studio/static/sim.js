"use strict";
// 模拟页：过程、故障、控制图设置，单条路径演示与蒙特卡洛 ARL 比较
const SIZES = { fast: [2000, 2000, 1000], std: [5000, 5000, 3000], fine: [20000, 20000, 10000] };
let PRESETS = [], lastPath = null;

// ---------------------------------------------------------------- 控制图列表
let METHODS = [];  // 控制图库中的方法与参数说明（/api/methods）

function paramInput(p, value) {
  // 按参数说明生成输入框：数字、整数、开关、下拉
  const wrap = el("span", { class: "param", title: p.help || "" });
  wrap.append(el("span", {}, p.label));
  let inp;
  if (p.kind === "bool") {
    inp = el("input", { type: "checkbox", style: "width:auto" }); inp.checked = value ?? p.default;
    inp.get = () => inp.checked;
  } else if (p.kind === "choice") {
    inp = el("select"); p.choices.forEach(c => inp.append(el("option", { value: c }, c)));
    inp.value = value ?? p.default; inp.get = () => inp.value;
  } else {
    const attrs = { type: "number", value: value ?? p.default, step: p.kind === "int" ? "1" : "any" };
    if (p.lo !== null) attrs.min = p.lo; if (p.hi !== null) attrs.max = p.hi;
    inp = el("input", attrs); inp.get = () => +inp.value;
  }
  wrap.append(inp); wrap.input = inp; wrap.pname = p.name;
  return wrap;
}

function chartRow(c = { type: "ewma" }) {
  const row = el("div", { class: "chart-item" });
  const type = el("select");
  const basic = el("optgroup", { label: "常用（单变量）" });
  [["shewhart", "Shewhart"], ["ewma", "EWMA"], ["cusum", "CUSUM"]].forEach(([v, t]) => basic.append(el("option", { value: v, "data-family": "univariate" }, t)));
  type.append(basic);
  [["univariate", "控制图库 · 单变量"], ["multivariate", "控制图库 · 多元"], ["ml", "控制图库 · 机器学习"]].forEach(([fam, label]) => {
    const g = el("optgroup", { label });
    METHODS.filter(m => m.family === fam).forEach(m =>
      g.append(el("option", { value: "lib:" + m.key, title: m.detects, "data-family": fam, "data-mindim": m.min_dim || 1 }, m.title)));
    if (g.children.length) type.append(g);
  });
  type.value = c.type === "library" ? "lib:" + c.method : c.type;
  const lamL = el("span", {}, "λ"), lam = el("input", { type: "number", step: "0.05", min: "0.01", max: "1", value: c.lambda ?? 0.1 });
  const lim = el("select"); [["steady", "稳态限"], ["time", "时变限"]].forEach(([v, t]) => lim.append(el("option", { value: v }, t)));
  lim.value = c.limits ?? "steady";
  const kL = el("span", {}, "k"), k = el("input", { type: "number", step: "0.25", min: "0", value: c.k ?? 0.5 });
  const libBox = el("span", { class: "libparams" });
  const info = el("span", { class: "hint" });
  const resL = el("label", { style: "margin:0;display:flex;gap:4px;align-items:center" });
  const res = el("input", { type: "checkbox", style: "width:auto" }); res.checked = !!c.residual;
  resL.append(res, document.createTextNode("残差图"));
  const del = el("button", { class: "x", title: "删除" }, "×");
  del.onclick = () => row.remove();
  let libParams = [];
  const buildLib = (initial) => {
    libBox.innerHTML = ""; libParams = []; info.textContent = "";
    const key = type.value.startsWith("lib:") ? type.value.slice(4) : null;
    const m = METHODS.find(x => x.key === key);
    if (!m) return;
    libParams = m.params.map(p => paramInput(p, initial ? initial[p.name] : undefined));
    libBox.append(...libParams);
    info.textContent = "针对：" + m.detects;
    type.title = m.note + "（" + m.reference + "）";
  };
  const sync = () => {
    const t = type.value;
    [lamL, lam, lim].forEach(e => e.classList.toggle("hidden", t !== "ewma"));
    [kL, k].forEach(e => e.classList.toggle("hidden", t !== "cusum"));
    const mv = +$("dim").value > 1;
    const ml = type.value.startsWith("lib:") && (METHODS.find(x => "lib:" + x.key === type.value) || {}).family === "ml";
    resL.classList.toggle("hidden", $("model").value !== "ar1" || mv || ml);
    [...type.querySelectorAll("option")].forEach(o => {
      o.disabled = o.dataset.family === "ml" ? +$("dim").value < +o.dataset.mindim : (o.dataset.family === "multivariate") !== mv;
    });
    type.classList.toggle("bad", type.selectedOptions[0] && type.selectedOptions[0].disabled);
  };
  type.onchange = () => { buildLib(); sync(); };
  row.append(type, lamL, lam, lim, kL, k, libBox, info, resL, del);
  row.read = () => {
    const residual = !resL.classList.contains("hidden") && res.checked;
    if (type.value.startsWith("lib:")) {
      const params = {}; libParams.forEach(w => { params[w.pname] = w.input.get(); });
      return { type: "library", method: type.value.slice(4), params, residual };
    }
    return { type: type.value, lambda: +lam.value, limits: lim.value, k: +k.value, residual };
  };
  row.sync = sync; buildLib(c.params); sync();
  $("charts").append(row);
}
const readCharts = () => [...$("charts").children].map(r => r.read());

// ---------------------------------------------------------------- 表单
function syncForm() {
  const ar = $("model").value === "ar1", n = $("noise").value, f = $("ftype").value;
  $("phiBox").classList.toggle("hidden", !ar);
  $("dfBox").classList.toggle("hidden", n !== "t");
  $("gammaBox").classList.toggle("hidden", n !== "gamma");
  $("lnBox").classList.toggle("hidden", n !== "lognormal");
  $("faultParams").classList.toggle("hidden", f === "none");
  $("periodBox").classList.toggle("hidden", f !== "drift");
  const mv = +$("dim").value > 1;
  $("corrBox").classList.toggle("hidden", !mv);
  $("mvBox").classList.toggle("hidden", !mv);
  [...$("charts").children].forEach(r => r.sync());
}
["model", "noise", "ftype", "dim"].forEach(id => $(id).addEventListener("change", syncForm));

function applyPreset(p) {
  const pr = p.process, f = p.fault;
  $("model").value = pr.model; $("phi").value = pr.phi ?? 0.5; $("noise").value = pr.noise ?? "normal";
  if (pr.df) $("df").value = pr.df; if (pr.gamma_shape) $("gamma_shape").value = pr.gamma_shape;
  if (pr.lognorm_sigma) $("lognorm_sigma").value = pr.lognorm_sigma;
  $("dim").value = pr.dim ?? 1; if (pr.corr !== undefined) $("corr").value = pr.corr;
  $("corr_type").value = pr.corr_type ?? "equi"; $("shift_dir").value = pr.shift_dir ?? "first";
  $("ftype").value = f.type; if (f.delta !== undefined) $("delta").value = f.delta;
  if (f.tau) $("tau").value = f.tau; if (f.drift_period) $("drift_period").value = f.drift_period;
  $("charts").innerHTML = ""; p.charts.forEach(chartRow);
  $("deltas").value = p.deltas.join(", ");
  $("why").textContent = p.why;
  syncTargetDefault();
  syncForm();
}

function base() {
  return {
    process: { model: $("model").value, phi: +$("phi").value, noise: $("noise").value, df: +$("df").value,
               gamma_shape: +$("gamma_shape").value, lognorm_sigma: +$("lognorm_sigma").value,
               dim: +$("dim").value, corr: +$("corr").value, corr_type: $("corr_type").value, shift_dir: $("shift_dir").value },
    charts: readCharts(), target_arl0: +$("target").value, seed: +$("seed").value,
  };
}
const faultBase = () => {
  const f = { type: $("ftype").value, tau: +$("tau").value, drift_period: +$("drift_period").value };
  // 新故障库的附加参数（由 /api/faults 目录动态生成的输入框）
  document.querySelectorAll("#faultExtra [data-fkey]").forEach(inp => {
    const k = inp.dataset.fkey, v = inp.value.trim();
    if (v === "") return;
    if (k === "vars") f.vars = v.split(/[,，\s]+/).filter(Boolean).map(x => parseInt(x, 10) - 1);
    else if (k === "var_deltas") f.var_deltas = v.split(/[,，\s]+/).filter(Boolean).map(Number);
    else f[k] = +v;
  });
  return f;
};
let FAULT_CATALOG = [];
function renderFaultExtra() {
  const box = $("faultExtra"), desc = $("faultDesc"); if (!box) return;
  const meta = FAULT_CATALOG.find(x => x.type === $("ftype").value);
  box.innerHTML = ""; if (desc) desc.textContent = meta ? (meta.desc_zh || "") : "";
  if (!meta) return;
  for (const p of meta.params || []) {
    if (["delta", "tau", "drift_period"].includes(p.key)) continue;
    const id = "fx_" + p.key, d = el("div");
    const lab = p.key === "vars" ? (p.label_zh || "变量") + "（从 1 开始编号，逗号分隔）" : (p.label_zh || p.key);
    d.append(el("label", { for: id }, lab));
    const inp = el("input", { id, type: (p.key === "vars" || p.key === "var_deltas") ? "text" : "number", step: "any" });
    inp.dataset.fkey = p.key;
    if (p.default !== null && p.default !== undefined) inp.value = Array.isArray(p.default) ? p.default.join(",") : p.default;
    d.append(inp); box.append(d);
  }
}
async function loadFaultCatalog() {
  try {
    const r = await fetch("/api/faults"); if (!r.ok) return;
    FAULT_CATALOG = (await r.json()).faults || [];
    const sel = $("ftype"); if (!sel) return;
    const have = new Set([...sel.options].map(o => o.value));
    for (const f of FAULT_CATALOG) if (!have.has(f.type)) sel.append(el("option", { value: f.type }, f.name_zh + (f.multivariate_only ? "（多元）" : "")));
    sel.addEventListener("change", renderFaultExtra);
    renderFaultExtra();
  } catch (e) { /* 目录取不到时保留原有四种故障 */ }
}
document.addEventListener("DOMContentLoaded", loadFaultCatalog);

$("runPath").onclick = async () => {
  const btn = $("runPath"), msg = $("pathMsg");
  busy(btn, msg, "正在校准控制限并生成数据……");
  try {
    const f = faultBase(); f.delta = +$("delta").value;
    const res = await post("/api/path", { ...base(), fault: f, length: +$("length").value });
    lastPath = res; btn.disabled = false; $("csv").disabled = false;
    msg.textContent = res.note;
    const out = $("pathOut"); out.innerHTML = "";
    out.append(el("p", { class: "small" }, `过程 ${res.process} · 故障 ${res.fault}` + (res.tau ? ` · 橙色虚线为故障起点 τ=${res.tau}` : "")));
    out.append(insightBlock(res.interpretation, "path_demo", res));
    if (res.dim > 1) {
      const show = Math.min(res.dim, 4);
      for (let j = 0; j < show; j++)
        out.append(figure(`模拟数据 x${j + 1}`, linePlot(res.x.map(r => r[j]), { tau: res.tau, color: "var(--c8)", height: 90 })));
      if (res.dim > show) out.append(el("p", { class: "small" }, `共 ${res.dim} 个变量，这里只画前 ${show} 个；CSV 里有全部变量。`));
    } else {
      out.append(figure("模拟数据", linePlot(res.x, { tau: res.tau, color: "var(--c8)", height: 150, center: 0 })));
    }
    const tbl = el("table"); const hr = el("tr");
    ["控制图", "控制限 h", "第一次报警", "报警点数", "检测延迟"].forEach(t => hr.append(el("th", {}, t))); tbl.append(hr);
    res.charts.forEach((c, i) => {
      out.append(figure(c.name, linePlot(c.stat, { h: c.h, tau: res.tau, markers: c.alarms.slice(0, 400), color: color(i), zero: true })));
      const tr = el("tr");
      const delay = (c.first_alarm && res.tau && c.first_alarm >= res.tau) ? c.first_alarm - res.tau + 1 : null;
      [c.name, c.h.toFixed(3), c.first_alarm ?? "无报警", c.alarms.length,
       delay ?? (c.first_alarm && res.tau ? "故障前误报" : "—")].forEach(v => tr.append(el("td", {}, String(v))));
      tbl.append(tr);
    });
    out.append(el("h2", { style: "margin-top:12px" }, "汇总"), tbl,
               el("p", { class: "small" }, "红色虚线是控制限，红点是超出控制限的点，橙色底色是故障段。统计量已按在控标准差标准化，所以不同控制图的纵轴不能直接比较。"));
  } catch (e) { fail(btn, msg, e); }
};

$("saveDs").onclick = async () => {
  const btn = $("saveDs"), msg = $("pathMsg");
  busy(btn, msg, "正在生成数据集……");
  try {
    const f = faultBase(); f.delta = +$("delta").value;
    const res = await post("/api/data/simulate", { ...base(), fault: f, length: +$("length").value });
    setDatasets(res.datasets); btn.disabled = false;
    msg.textContent = `已存为数据集“${res.dataset.name}”（${res.dataset.rows} 行），可在“数据”“控制图”“过程能力”“假设检验”页使用。`;
  } catch (e) { fail(btn, msg, e); }
};

$("csv").onclick = () => {
  if (!lastPath) return;
  const xs = lastPath.dim > 1 ? Array.from({ length: lastPath.dim }, (_, j) => "x" + (j + 1)) : ["x"];
  const head = ["t", ...xs, ...lastPath.charts.map(c => c.name)];
  const rows = lastPath.x.map((v, i) => [i + 1, ...(Array.isArray(v) ? v : [v]), ...lastPath.charts.map(c => c.stat[i])].join(","));
  const meta = `# 过程 ${lastPath.process}; 故障 ${lastPath.fault}; 种子 ${$("seed").value}; 控制限 ` +
               lastPath.charts.map(c => `${c.name}=${c.h.toFixed(4)}`).join(" ");
  const blob = new Blob(["﻿" + [meta, head.map(h => `"${h}"`).join(","), ...rows].join("\n")], { type: "text/csv" });
  const a = el("a", { href: URL.createObjectURL(blob), download: "spc_simulated_path.csv" }); a.click();
};

$("runArl").onclick = async () => {
  const btn = $("runArl"), msg = $("arlMsg");
  const deltas = $("deltas").value.split(/[,，\s]+/).filter(Boolean).map(Number);
  if (!deltas.length || deltas.some(isNaN)) return fail(btn, msg, new Error("偏移量请用逗号分隔的数字"));
  const f = faultBase(); if (f.type === "none") f.type = "mean_shift";
  f.deltas = deltas;
  const [n_cal, n_val, n_oc] = SIZES[$("precision").value];
  busy(btn, msg, "正在校准、验证并评价，请稍候……");
  try {
    const res = await post("/api/arl", { ...base(), fault: f, n_cal, n_val, n_oc });
    btn.disabled = false;
    msg.textContent = `用时 ${res.seconds} 秒 · 过程 ${res.process} · 故障 ${res.fault_type}` + (res.tau > 1 ? `，τ=${res.tau}（表中为条件检测延迟 CED）` : "") +
                      ` · 协议哈希 ${res.protocol_hash.slice(0, 12)}`;
    const out = $("arlOut"); out.innerHTML = "";
    const useCed = res.tau > 1;
    const tbl = el("table"), hr = el("tr");
    ["控制图", "h", "验证 ARL₀", "状态", ...res.results[0].oc.map(o => `δ=${o.delta}`)].forEach(t => hr.append(el("th", {}, t)));
    tbl.append(hr);
    const best = res.results[0].oc.map((_, j) => Math.min(...res.results.map(r => useCed ? (r.oc[j].ced ?? Infinity) : r.oc[j].arl)));
    const statusText = { ok: "达标", imprecise: "精度不足", off_target: "偏离目标" };
    res.results.forEach(r => {
      const tr = el("tr");
      tr.append(el("td", {}, r.name), el("td", {}, r.h.toFixed(3)),
                el("td", {}, `${r.arl0.toFixed(1)} ± ${(r.arl0_mcse ?? 0).toFixed(1)}`),
                el("td", { class: r.status }, statusText[r.status] || r.status));
      r.oc.forEach((o, j) => {
        const v = useCed ? o.ced : o.arl, se = useCed ? o.ced_mcse : o.mcse;
        const td = el("td", {}, v == null ? "—" : `${v.toFixed(2)} ± ${(se ?? 0).toFixed(2)}`);
        if (v != null && v === best[j]) td.style.fontWeight = "700";
        tr.append(td);
      });
      tbl.append(tr);
    });
    out.append(insightBlock(res.interpretation, "arl_study", res));
    out.append(tbl, el("p", { class: "small" }, "粗体为该偏移下最快的方法。± 后是蒙特卡洛标准误。ARL₀ 状态是独立验证的结果：达标说明控制限校准可信。"));
    if (res.warnings.length) {
      const ul = el("ul", { class: "small" }); res.warnings.forEach(w => ul.append(el("li", {}, w))); out.append(ul);
    }
  } catch (e) { fail(btn, msg, e); }
};

$("addChart").onclick = () => chartRow({ type: "ewma" });
$("preset").onchange = () => applyPreset(PRESETS[+$("preset").value]);

Promise.all([fetch("/api/methods").then(r => r.json()), fetch("/api/presets").then(r => r.json())]).then(([mj, j]) => {
  METHODS = mj.methods;
  PRESETS = j.presets;
  PRESETS.forEach((p, i) => $("preset").append(el("option", { value: i }, p.name)));
  applyPreset(PRESETS[0]);
}).catch(() => { $("why").textContent = "无法连接本地服务，请确认终端窗口里的控制台仍在运行。"; });

// 默认目标 ARL₀：单变量 370、多元 200（用户自己改过就不再自动换）
function syncTargetDefault() {
  const t = $("target"); if (t.dataset.touched) return;
  t.value = +$("dim").value > 1 ? 200 : 370;
}
$("target").addEventListener("input", () => { $("target").dataset.touched = "1"; });
$("dim").addEventListener("change", syncTargetDefault);
syncTargetDefault();
