"use strict";
// 控制图库方法下拉框选项的中文名（选项值照旧是程序里的写法，例如 steady / time；以前下拉框直接显示这些内部值）
const CHOICE_NAMES = {
  steady: ["稳态限", "Steady-state limits"], time: ["时变限", "Time-varying limits"],
  upper: ["单侧上", "Upper one-sided"], lower: ["单侧下", "Lower one-sided"], two: ["双侧", "Two-sided"],
  uniform: ["均匀", "Uniform"], marginal: ["按各变量边缘分布", "Marginal"],
  t2: ["T² 统计量", "T² statistic"], spe: ["SPE（Q）统计量", "SPE (Q) statistic"], max: ["两者取大", "Larger of the two"],
  tanh: ["tanh", "tanh"], relu: ["ReLU", "ReLU"],
};
function choiceName(c) {
  const n = CHOICE_NAMES[c]; if (!n) return c;
  return (typeof LANG !== "undefined" && LANG === "en") ? n[1] : n[0];
}
// 模拟页：过程、故障、控制图设置，单条路径演示与蒙特卡洛 ARL 比较
const SIZES = { fast: [2000, 2000, 1000], std: [5000, 5000, 3000], fine: [20000, 20000, 10000] };
let PRESETS = [], lastPath = null;

// ---------------------------------------------------------------- 控制图列表
let METHODS = [];  // 控制图库中的方法与参数说明（/api/methods）

function paramInput(p, value) {
  // 按参数说明生成输入框：数字、整数、开关、下拉
  const wrap = el("span", { class: "param", title: pickLang(p, "help") || "" });
  wrap.append(el("span", {}, pickLang(p, "label")));
  let inp;
  if (p.kind === "bool") {
    inp = el("input", { type: "checkbox", style: "width:auto" }); inp.checked = value ?? p.default;
    inp.get = () => inp.checked;
  } else if (p.kind === "choice") {
    inp = el("select"); p.choices.forEach(c => inp.append(el("option", { value: c }, choiceName(c))));
    inp.value = value ?? p.default; inp.get = () => inp.value;
  } else if (p.kind === "text") {   // 文本参数（如神经网络结构 JSON），原样传给服务器
    inp = el("input", { type: "text", value: value ?? p.default ?? "", style: "width:9em" });
    inp.title = inp.value; inp.get = () => inp.value;
  } else {
    const attrs = { type: "number", value: value ?? p.default, step: p.kind === "int" ? "1" : "any" };
    if (p.lo !== null) attrs.min = p.lo; if (p.hi !== null) attrs.max = p.hi;
    inp = el("input", attrs); inp.get = (strict) => (strict ? numOpt(inp, undefined) : numIn(inp, undefined));   // 空着 = 这个方法的默认值（不再当成 0）
  }
  wrap.append(inp); wrap.input = inp; wrap.pname = p.name;
  return wrap;
}

function isLocalMethod(m) { return !!(m && (m.origin === "local_plugin" || m.origin === "local_custom" || m.custom)); }

function chartRow(c = { type: "ewma" }) {
  const row = el("div", { class: "chart-item" });
  const type = el("select");
  const basic = el("optgroup", { label: "常用（单变量）" });
  [["shewhart", "Shewhart"], ["ewma", "EWMA"], ["cusum", "CUSUM"]].forEach(([v, t]) => basic.append(el("option", { value: v, "data-family": "univariate" }, t)));
  type.append(basic);
  [["univariate", "控制图库 · 单变量"], ["multivariate", "控制图库 · 多元"], ["ml", "控制图库 · 机器学习"]].forEach(([fam, label]) => {
    const g = el("optgroup", { label });
    METHODS.filter(m => m.family === fam && !isLocalMethod(m)).forEach(m =>
      g.append(el("option", { value: "lib:" + m.key, title: pickLang(m, "detects"), "data-family": fam, "data-mindim": m.min_dim || 1 }, pickLang(m, "title"))));
    if (g.children.length) type.append(g);
  });
  // 本机的统计量（插件文件夹里的、“方法设计”页定义的）：只在这台电脑上，单独一组，标“本机”
  const loc = el("optgroup", { label: "本机（只在这台电脑上）" });
  METHODS.filter(isLocalMethod).forEach(m =>
    loc.append(el("option", { value: "lib:" + m.key, title: (pickLang(m, "detects") || "") + zhEn("（本机统计量，不在代码仓库里）", " (local statistic, not in the code repository)"), "data-family": m.family,
      "data-mindim": m.min_dim || 1 }, zhEn(`${m.title}（本机）`, `${pickLang(m, "title")} (local)`))));
  if (loc.children.length) type.append(loc);
  type.value = c.type === "library" ? "lib:" + c.method : c.type;
  const lamL = el("span", {}, "λ"), lam = el("input", { type: "number", step: "0.05", min: "0.01", max: "1", value: c.lambda ?? 0.1 });
  const lim = el("select"); [["steady", "稳态限"], ["time", "时变限"]].forEach(([v, t]) => lim.append(el("option", { value: v }, t)));
  lim.value = c.limits ?? "steady";
  const kL = el("span", {}, "k"), k = el("input", { type: "number", step: "0.25", min: "0", value: c.k ?? 0.5 });
  const libBox = el("span", { class: "libparams" });
  const info = el("span", { class: "hint" });
  const resL = el("label", { style: "margin:0;display:flex;gap:var(--sp1);align-items:center" });
  const res = el("input", { type: "checkbox", style: "width:auto" }); res.checked = !!c.residual;
  resL.append(res, document.createTextNode("残差图"));
  const del = iconButton("close", { class: "x", title: "删除" });
  del.onclick = () => row.remove();
  let libParams = [];
  const buildLib = (initial) => {
    libBox.innerHTML = ""; libParams = []; info.textContent = "";
    const key = type.value.startsWith("lib:") ? type.value.slice(4) : null;
    const m = METHODS.find(x => x.key === key);
    if (!m) return;
    libParams = m.params.map(p => paramInput(p, initial ? initial[p.name] : undefined));
    libBox.append(...libParams);
    info.textContent = zhEn("针对：" + m.detects, "Targets: " + pickLang(m, "detects"));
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
  const nameTip = () => {   // 下拉框里名称被省略号截断时，悬停可看全名
    const o = type.selectedOptions[0], full = o ? o.textContent : "";
    const m = METHODS.find(x => "lib:" + x.key === type.value);
    type.title = m ? zhEn(`${full}\n${m.note}（${m.reference}）`, `${full}\n${pickLang(m, "note")} (${pickLang(m, "reference")})`) : full;
  };
  type.onchange = () => { buildLib(); sync(); nameTip(); };
  row.append(type, lamL, lam, lim, kL, k, libBox, info, resL, del);
  row.read = (strict) => {
    const residual = !resL.classList.contains("hidden") && res.checked;
    if (type.value.startsWith("lib:")) {
      const params = {}; libParams.forEach(w => { params[w.pname] = w.input.get(strict); });
      return { type: "library", method: type.value.slice(4), params, residual };
    }
    return { type: type.value, lambda: simNum(lam, strict, "λ"), limits: lim.value, k: simNum(k, strict, "k"), residual };
  };
  row.sync = sync; buildLib(c.params); sync(); nameTip();
  $("charts").append(row);
}
// strict（计算时）：必填的数字框空着就报“请填写 xx”；不 strict（显示、保存设置时）：空框读成 undefined，不报错
const simNum = (id, strict, label) => (strict ? numReq(id, undefined, label) : numIn(id, undefined));
const readCharts = (strict) => [...$("charts").children].map(r => r.read(strict));

// ---------------------------------------------------------------- 表单
function syncForm() {
  const ar = $("model").value === "ar1", n = $("noise").value, f = $("ftype").value;
  $("phiBox").classList.toggle("hidden", !ar);
  $("dfBox").classList.toggle("hidden", n !== "t");
  $("gammaBox").classList.toggle("hidden", n !== "gamma");
  $("lnBox").classList.toggle("hidden", n !== "lognormal");
  $("faultParams").classList.toggle("hidden", f === "none");
  // 线性、二次、指数漂移都用“漂移周期”（经过一个周期偏移达到 δ）
  $("periodBox").classList.toggle("hidden", !["drift", "quad_drift", "exp_drift"].includes(f));
  if ($("estBox")) $("estBox").classList.toggle("hidden", $("arlMode").value !== "estimated");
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

// strict 见 simNum：计算前调用 base(true) / faultBase(true)，空框报错贴到框旁；其他页只读设置时不传
function base(strict) {
  const n = (id) => simNum(id, strict);
  return {
    process: { model: $("model").value, phi: n("phi"), noise: $("noise").value, df: n("df"),
               gamma_shape: n("gamma_shape"), lognorm_sigma: n("lognorm_sigma"),
               dim: n("dim"), corr: n("corr"), corr_type: $("corr_type").value, shift_dir: $("shift_dir").value },
    charts: readCharts(strict), target_arl0: n("target"), seed: n("seed"),
  };
}
const faultBase = (strict) => {
  const f = { type: $("ftype").value, tau: simNum("tau", strict), drift_period: simNum("drift_period", strict) };
  // 新故障库的附加参数（由 /api/faults 目录动态生成的输入框）
  document.querySelectorAll("#faultExtra [data-fkey]").forEach(inp => {
    const k = inp.dataset.fkey, v = inp.value.trim();
    if (v === "") return;
    // 界面从 1 开始编号，接口用 0 起算下标。按数值换算（不用 parseInt）：填 0、小数或超出变量个数时由后端拒绝并说明，
    // 不会静默移到别的变量（以前 1.5 会被截成 1）
    if (k === "vars") f.vars = v.split(/[,，\s]+/).filter(Boolean).map(x => Number(x) - 1);
    else if (k === "var_deltas") f.var_deltas = v.split(/[,，\s]+/).filter(Boolean).map(Number);
    else f[k] = Number(v);
  });
  return f;
};
let FAULT_CATALOG = [];
function renderFaultExtra() {
  const box = $("faultExtra"), desc = $("faultDesc"); if (!box) return;
  const meta = FAULT_CATALOG.find(x => x.type === $("ftype").value);
  box.innerHTML = ""; if (desc) desc.textContent = meta ? (pickLang(meta, "desc_zh") || "") : "";
  if (!meta) return;
  for (const p of meta.params || []) {
    if (["delta", "tau", "drift_period"].includes(p.key)) continue;
    const id = "fx_" + p.key, d = el("div");
    const lab = p.key === "vars" ? zhEn((p.label_zh || "变量") + "（从 1 开始编号，逗号分隔）", (p.label_en || "Variables") + " (numbered from 1, comma-separated)") : (pickLang(p, "label_zh") || p.key);
    d.append(el("label", { for: id }, lab));
    const inp = el("input", { id, type: (p.key === "vars" || p.key === "var_deltas") ? "text" : "number", step: "any" });
    inp.dataset.fkey = p.key;
    if (p.default !== null && p.default !== undefined) inp.value = Array.isArray(p.default) ? (p.key === "vars" ? p.default.map(i => i + 1) : p.default).join(",") : p.default;
    if (p.key === "vars") inp.addEventListener("input", () => {   // 即时提示：只接受 1–p 之间的整数
      const dimIn = numIn("dim", 1), dim = Number.isFinite(dimIn) && dimIn >= 1 ? dimIn : 1, bad = inp.value.split(/[,，\s]+/).filter(Boolean).filter(x => !/^\d+$/.test(x) || +x < 1 || +x > dim);
      inp.setCustomValidity(bad.length ? `指定变量须为 1–${dim} 之间的整数（从 1 开始编号）：${bad.join("、")} 不对` : "");
      inp.title = inp.validationMessage || "";
    });
    d.append(inp); box.append(d);
  }
}
async function loadFaultCatalog() {
  try {
    const r = await fetch("/api/faults"); if (!r.ok) return;
    FAULT_CATALOG = (await r.json()).faults || [];
    const sel = $("ftype"); if (!sel) return;
    const have = new Set([...sel.options].map(o => o.value));
    for (const f of FAULT_CATALOG) if (!have.has(f.type)) sel.append(el("option", { value: f.type }, pickLang(f, "name_zh") + (f.multivariate_only ? zhEn("（多元）", " (multivariate)") : "")));
    sel.addEventListener("change", renderFaultExtra);
    renderFaultExtra();
  } catch (e) { /* 目录取不到时保留原有四种故障 */ }
}
document.addEventListener("DOMContentLoaded", loadFaultCatalog);

$("runPath").onclick = async () => {
  const btn = $("runPath"), msg = $("pathMsg");
  busy(btn, msg, "正在校准控制限并生成数据……");
  try {
    const f = faultBase(true); f.delta = numReq("delta");
    const req = { ...base(true), fault: f, length: numReq("length") };
    const res = await (typeof runJob === "function" ? runJob("path", "/api/path", req, msg) : post("/api/path", req));   // 后台任务：校准要几秒，有进度、可取消
    lastPath = res; lastPath._seed = req.seed; btn.disabled = false; $("csv").disabled = false;
    msg.textContent = res.note;
    const out = $("pathOut"); out.innerHTML = "";
    out.append(el("p", { class: "small" }, zhEn(`${procLabel(res.process)} · 故障：${faultLabel(res.fault)}`, `${procLabel(res.process)} · fault: ${faultLabel(res.fault)}`) + (res.tau ? zhEn(` · 竖的虚线为故障起点 τ=${res.tau}`, ` · the vertical dashed line marks the fault start τ=${res.tau}`) : "")));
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
      out.append(figure(chartName(c), linePlot(c.stat, { h: c.h, tau: res.tau, markers: c.alarms.slice(0, 400), color: color(i), zero: true })));
      const tr = el("tr");
      const delay = (c.first_alarm && res.tau && c.first_alarm >= res.tau) ? c.first_alarm - res.tau + 1 : null;
      [chartName(c), c.h.toFixed(3), c.first_alarm ?? "无报警", c.alarms.length,
       delay ?? (c.first_alarm && res.tau ? "故障前误报" : "—")].forEach(v => tr.append(el("td", {}, String(v))));
      tbl.append(tr);
    });
    out.append(el("h2", { style: "margin-top:var(--sp3)" }, "汇总"), tbl,
               el("p", { class: "small" }, "横的虚线是控制限，红点是超出控制限的点，浅色底是故障段。统计量已按在控标准差标准化，所以不同控制图的纵轴不能直接比较。"));
  } catch (e) { fail(btn, msg, e); }
};

$("saveDs").onclick = async () => {
  const btn = $("saveDs"), msg = $("pathMsg");
  busy(btn, msg, "正在生成数据集……");
  try {
    const f = faultBase(true); f.delta = numReq("delta");
    const res = await post("/api/data/simulate", { ...base(true), fault: f, length: numReq("length") });
    setDatasets(res.datasets); btn.disabled = false;
    msg.textContent = `已存为数据集“${res.dataset.name}”（${res.dataset.rows} 行），可在“数据”“控制图”“过程能力”“假设检验”页使用。`;
  } catch (e) { fail(btn, msg, e); }
};

$("csv").onclick = () => {
  if (!lastPath) return;
  const xs = lastPath.dim > 1 ? Array.from({ length: lastPath.dim }, (_, j) => "x" + (j + 1)) : ["x"];
  const head = ["t", ...xs, ...lastPath.charts.map(c => c.name)];
  const rows = lastPath.x.map((v, i) => [i + 1, ...(Array.isArray(v) ? v : [v]), ...lastPath.charts.map(c => c.stat[i])].join(","));
  // 种子写生成这条数据时用的（lastPath.seed，后端回传；老版本没有就用当时请求里的），不读输入框的当前值
  const meta = `# 过程 ${lastPath.process}; 故障 ${lastPath.fault}; 种子 ${lastPath.seed ?? lastPath._seed ?? ""}; 控制限 ` +
               lastPath.charts.map(c => `${c.name}=${c.h.toFixed(4)}`).join(" ");
  const blob = new Blob(["﻿" + [meta, head.map(h => `"${h}"`).join(","), ...rows].join("\n")], { type: "text/csv" });
  if (typeof saveFile === "function") saveFile(blob, "spc_simulated_path.csv");
  else { const a = el("a", { href: URL.createObjectURL(blob), download: "spc_simulated_path.csv" }); a.click(); }
};

// 带 field 的报错：贴到对应的输入框旁（标签里写的是“偏移量 δ（逗号分隔）”，报错文字里没有 δ，按文字对不上）
function simFieldErr(text, field) { const e = new Error(typeof tr === "function" ? tr(text) : text); e.field = field; return e; }

// ---------------------------------------------------------------- 蒙特卡洛 ARL（参数已知 / 估计参数）
function phase1Req() {
  return { m: numReq("p1m"), n: numReq("p1n"), sigma_est: $("p1est").value, limits: $("p1lim").value,
           eps: numReq("p1eps"), p: numReq("p1p") };
}
// 比较几张控制图时，估计参数模式默认用“调整到 AARL = 目标”：代入法下各图实际的在控水平不同，比失控 ARL 不公平。
// 你自己改过“控制限”以后就不再替你改。
function p1LimDefault() {
  const sel = $("p1lim"), hint = $("p1limHint");
  if (!sel) return;
  const n = readCharts().length;
  if (!sel.dataset.touched && n >= 2 && sel.value === "known") sel.value = "aarl";
  if (hint) hint.textContent = n >= 2 && sel.value === "known"
    ? "提示：比较几种方法时建议用“调整到 AARL = 目标”。代入法下各图实际的在控 ARL 不一样（同样设目标 200，有的图实际只有一百二三十），失控 ARL 就不能公平比较。"
    : (n >= 2 && sel.value === "aarl" ? "已用“调整到 AARL = 目标”：每张图的控制限都调到第一阶段估计误差算在内时平均在控 ARL 约等于目标，几种方法的在控水平在模拟精度内大致一致（结果里另给出用全新第一阶段样本做的独立验证值及其标准误，相差几个百分点时失控结果的比较要留余地）。" : "");
}

function syncP1Est() {
  const sel = $("p1est"); if (!sel) return;
  const n = +$("p1n").value, cur = sel.value;
  const opts = n > 1 ? [["sbar", "S̄/c4（子组标准差平均）"], ["rbar", "R̄/d2（子组极差平均）"], ["pooled", "合并标准差 Sp/c4"]]
                     : [["mr", "MR̄/d2（平均移动极差）"], ["sd", "S/c4（样本标准差）"]];
  sel.innerHTML = ""; opts.forEach(([v, t]) => sel.append(el("option", { value: v }, t)));
  if (opts.some(o => o[0] === cur)) sel.value = cur;
}
const ciTxt = (v, se, d = 2) => v == null ? "—" : `${fmt(v, d)} ± ${fmt(se ?? 0, d)}`;

function renderFailed(out, failed) {
  if (!failed || !failed.length) return;
  const box = el("div", { class: "msg err" });
  box.append(el("b", {}, "以下控制图没有结果（其余图照常给出）："));
  const ul = el("ul", { class: "small" });
  failed.forEach(f => ul.append(el("li", {}, `${chartName(f)}：${f.error}`)));
  box.append(ul); out.append(box);
}

function renderKnownArl(res, out) {
  const useCed = res.tau > 1, cyc = res.steady === "cyclic";
  const tbl = el("table"), hr = el("tr");
  ["控制图", "h", "验证 ARL₀", "状态", ...res.results[0].oc.map(o => `δ=${o.delta}`)].forEach(t => hr.append(el("th", {}, t)));
  tbl.append(hr);
  const val = o => cyc ? o.steady_ced : (useCed ? o.ced : o.arl);
  const sev = o => cyc ? o.steady_ced_se : (useCed ? o.ced_mcse : o.mcse);
  // 每个偏移：最小值，以及与最小值相差在 2·√(SE₁² + SE₂²) 以内的图（视为并列，一起加粗）
  const best = res.results[0].oc.map((_, j) => {
    let bv = Infinity, bs = 0;
    // ARL₀ 偏离目标的图不参与排名（误报水平不同，比较不公平），也不加粗
    res.results.forEach(r => { const v = val(r.oc[j]); if (r.status !== "off_target" && v != null && v < bv) { bv = v; bs = sev(r.oc[j]) ?? 0; } });
    return { v: bv, se: bs };
  });
  const tied = (o, j) => { const v = val(o); return v != null && Number.isFinite(best[j].v) && v - best[j].v <= 2 * Math.hypot(best[j].se, sev(o) ?? 0); };
  const statusText = { ok: "达标", imprecise: "精度不足", off_target: "偏离目标" };
  res.results.forEach(r => {
    const tr = el("tr");
    tr.append(el("td", { title: r.name }, r.ml ? `${chartName(r)}（训练 N=${r.ml.n_train}）` : (chartName(r))), el("td", {}, r.h.toFixed(3)),
              el("td", {}, `${r.arl0.toFixed(1)} ± ${(r.arl0_mcse ?? 0).toFixed(1)}`),
              el("td", { class: r.status, title: r.pass_band != null ? `通过带 ±${r.pass_band.toFixed(1)}` : "" },
                 (statusText[r.status] || r.status) + (r.pass_band != null ? `（±${r.pass_band.toFixed(1)}）` : "")));
    r.oc.forEach((o, j) => {
      const v = val(o), se = sev(o);
      let txt = v == null ? "—" : `${v.toFixed(2)} ± ${(se ?? 0).toFixed(2)}`;
      if (o.arl_train_sd != null && !useCed) txt += `；训练间 SD ${o.arl_train_sd.toFixed(2)}，总 SE ${o.arl_train_se.toFixed(2)}`;
      const td = el("td", {}, txt);
      if (r.status !== "off_target" && tied(o, j)) td.style.fontWeight = "700";
      tr.append(td);
    });
    tbl.append(tr);
  });
  out.append(insightBlock(res.interpretation, "arl_study", res));
  renderFailed(out, res.failed);
  if (res.arl_kind) out.append(el("p", { class: "small" }, zhEn("口径：", "Convention: ") + zhEnObj(res.arl_kind)));
  // 期刊图版：先给曲线（和表里是同一组数），再给表
  if (typeof Plates !== "undefined" && res.results[0].oc.length > 1) out.append(figure(tr(useCed || cyc ? "检测延迟随偏移量变化" : "ARL₁ 随偏移量变化"),
    Plates.curves(res.results.map(r => ({ name: chartName(r), pts: r.oc.map(o => [o.delta, val(o), sev(o)]) })),
      { width: 760, height: 300, yTitle: tr(cyc ? "循环稳态检测延迟（点，对数刻度）" : useCed ? "条件检测延迟 CED（点，对数刻度）" : "ARL₁（点，对数刻度）") })));
  out.append(tbl, el("p", { class: "small" }, "粗体为该偏移下最快的方法，以及与它相差在 2 倍合成标准误以内、视为并列的方法（没有做多重比较校正）。± 后是蒙特卡洛标准误。ARL₀ 状态是独立验证的结果：达标说明控制限校准可信。"
    + (res.pass_rule ? " " + zhEnObj(res.pass_rule) + zhEn(" 括号里是每张图实际的通过带。", " The brackets give each chart's actual pass band.") : "")
    + (cyc ? " 表中为循环稳态检测延迟。" : useCed ? " 表中为条件检测延迟 CED。" : "")
    + (res.results.some(r => r.status === "off_target") ? zhEn(" 状态为“偏离目标”的图没有校准到目标 ARL₀，误报水平和其他图不同，不参与排名、不加粗。",
        " Charts marked off target were not calibrated to the target ARL₀; their false-alarm level differs, so they are not ranked or set in bold.") : "")));
  const ml = res.results.filter(r => r.ml);
  if (ml.length) {
    const ul = el("ul", { class: "small" });
    ml.forEach(r => ul.append(el("li", {}, `${chartName(r)}：${r.ml.note}`)));
    out.append(ul);
  }
  if (res.warnings.length) {
    const ul = el("ul", { class: "small" }); res.warnings.forEach(w => ul.append(el("li", {}, w))); out.append(ul);
  }
}

function renderEstimated(res, out) {
  out.append(el("p", { class: "small" }, zhEn(res.explain.zh, res.explain.en)));
  renderFailed(out, res.failed);
  const st = res.settings, limName = { known: "代入法", aarl: "AARL 调整", gicp: "GICP 调整", bootstrap: "自助法调整" };
  // 每张图实际用的途径（精确 / 模拟 / 逐份循环）：设置行按实际情况写，不再一律写“模拟途径”
  const routeName = { exact: "精确途径", stack: "模拟途径", loop: "逐份循环" };
  const routes = [...new Set(res.results.map(r => r.route))];
  const simRoutes = routes.filter(x => x !== "exact");
  const en = UI_EN(), routeEn = { exact: "exact route", stack: "simulation route", loop: "per-sample loop" };
  const routeTxt = !routes.length ? "" : routes.length === 1 ? (en ? routeEn[routes[0]] || routes[0] : routeName[routes[0]] || routes[0]) : zhEn("各图的途径见表", "routes differ by chart (see the table)");
  const innerTxt = !simRoutes.length ? zhEn("精确途径没有内层模拟", "no inner simulation") :
    zhEn(`CARL 的分布用 ${st.reps} 份样本 × 每份 ${st.inner} 条第二阶段路径`, `CARL distribution from ${st.reps} samples × ${st.inner} Phase II paths each`);
  out.append(el("p", { class: "small" }, zhEn(`第一阶段 m = ${st.m}${st.n > 1 ? ` 个子组（n = ${st.n}）` : " 个个体观测"} · σ 估计 ${st.sigma_est} · ${routeTxt} · 求控制限和在控评价各用一批独立的第一阶段样本，份数见表 · ${innerTxt} · ε = ${st.eps}，p = ${st.p} · 用时 ${res.seconds} 秒`,
    `Phase I m = ${st.m}${st.n > 1 ? ` subgroups (n = ${st.n})` : " individual observations"} · σ estimator ${st.sigma_est} · ${routeTxt} · separate Phase I samples for setting the limit and for the in-control results, counts in the table · ${innerTxt} · ε = ${st.eps}, p = ${st.p} · took ${res.seconds} s`)));
  if (res.results.some(r => r.rough)) out.append(el("p", { class: "msg warn" }, zhEn("这是快速估计：标“粗估”的图用的样本少，控制限和 ARL 的误差较大，不要写进论文；正式比较请把“精度”改成“标准”或“精细”。",
    "This is a quick estimate: charts marked “rough” use few samples, so their limits and ARLs carry larger errors. Do not report them; set Precision to Standard or Fine for a real comparison.")));
  const head = ["控制图", "途径", "控制限", "h（中位）", "AARL₀", "在控样本份数", "SDARL₀", "10% / 50% / 90%", `P(CARL₀ < ${fmt((1 - st.eps) * res.target_arl0, 1)})`];
  // 在控结果来自与求控制限无关的另一批样本（ic_independent）；旧版本存下的结果没有这个标记，仍按构造说明、另列独立验证。
  const byBuild = "（调整后，按构造等于目标，不是独立验证）";
  out.append(table(head, res.results.map(r => [
    chartName(r), routeName[r.route] || r.route || "—", (limName[r.limits] || r.limits) + (r.rough ? zhEn("（粗估）", " (rough)") : ""), fmt(r.h, 4) + (r.h_known != null ? `（已知参数 ${fmt(r.h_known, 4)}）` : ""),
    ciTxt(r.ic.aarl, r.ic.aarl_se, 1) + (r.limits === "aarl" && !r.fit_reps && !r.ic_independent ? byBuild : "") + (r.ic.unstable ? zhEn("（还不稳）", " (not yet stable)") : ""), fmt(r.ic.n_reps, 0), fmt(r.ic.sdarl, 1),
    `${fmt(r.ic.q10, 1)} / ${fmt(r.ic.q50, 1)} / ${fmt(r.ic.q90, 1)}`,
    ciTxt(r.ic.p_below, r.ic.p_below_se, 3) + (r.limits === "gicp" && !r.fit_reps && !r.ic_independent ? byBuild : "")])));
  // 调整限的独立验证（全新第一阶段样本、同一个 h）：引用调整后的在控水平时用这里的值
  const vals = res.results.filter(r => r.validation && !r.ic_independent);   // 在控表已经用独立样本时不再列一遍
  if (vals.length) out.append(table(["控制图", "独立验证份数", "AARL₀（独立验证）", `P(CARL₀ < ${fmt((1 - st.eps) * res.target_arl0, 1)})（独立验证）`],
    vals.map(r => [chartName(r), r.validation.n_reps, ciTxt(r.validation.aarl, r.validation.aarl_se, 1),
      ciTxt(r.validation.p_below, r.validation.p_below_se, 3)])));
  if (res.deltas.some(d => d !== 0)) {
    const ds = res.results[0].oc.map(o => o.delta);
    const ced = res.oc_kind === "CED";
    out.append(el("h2", { style: "margin-top:var(--sp3)" }, ced ? `失控：平均条件检测延迟 CED（SD），故障从第 ${res.tau_fault} 个观测开始` : "失控：AARL₁（SDARL₁）"));
    if (ced) out.append(el("p", { class: "small" }, `CED = E[T − τ | T > τ]：前 ${res.tau} 个观测在控，故障出现前就报警的路径不计入；括号内是 CED 在第一阶段样本之间的标准差。估计参数模式下只算条件 CED，不算循环稳态。`));
    out.append(table(["控制图", ...ds.map(d => `δ=${d}`)], res.results.map(r => [chartName(r), ...r.oc.map(o => `${fmt(o.aarl, 2)}（${fmt(o.sdarl, 2)}）`)])));
  }
  if (res.interpretation) out.append(insightBlock(res.interpretation, "arl_estimated", res));
  const ul = el("ul", { class: "small" });
  res.results.forEach(r => (r.notes || []).forEach(n => ul.append(el("li", {}, `${chartName(r)}：${n}`))));
  out.append(ul, el("p", { class: "small" }, "AARL 是条件 ARL 在第一阶段样本之间的平均；SDARL 越小，不同的第一阶段样本给出的实际误报水平越一致。"
    + "代入法下 AARL₀ 常常高于目标而 P(低于) 却不小：多数样本误报偏少，少数样本误报严重偏多。"));
}

$("runArl").onclick = async () => {
  const btn = $("runArl"), msg = $("arlMsg");
  const deltas = $("deltas").value.split(/[,，\s]+/).filter(Boolean).map(Number);
  if (!deltas.length || deltas.some(isNaN)) return fail(btn, msg, simFieldErr("偏移量请用逗号分隔的数字", "deltas"));
  let f;
  try { f = faultBase(true); } catch (e) { return fail(btn, msg, e); }   // 空着的必填框：报错贴到框旁
  if (f.type === "none") f.type = "mean_shift";
  f.deltas = deltas;
  const prec = $("precision").value, [n_cal, n_val, n_oc] = SIZES[prec];
  const est = $("arlMode").value === "estimated";
  if (est) p1LimDefault();
  busy(btn, msg, est ? "正在抽取第一阶段样本、估计参数并评价，请稍候……" : "正在校准、验证并评价，请稍候……");
  try {
    const out = $("arlOut");
    if (est) {
      // 估计参数模式可能要算几分钟：走后台任务（有进度、能取消；计算量超过上限时服务器直接说明）
      const estReq = { ...base(true), fault: f, precision: prec, phase1: phase1Req() };
      const res = await (typeof runJob === "function" ? runJob("arl_estimated", "/api/arl_estimated", estReq, msg) : post("/api/arl_estimated", estReq));
      btn.disabled = false;
      msg.textContent = zhEn(`用时 ${res.seconds} 秒 · ${procLabel(res.process)} · 故障：${faultLabel(res.fault_type)} · 估计参数（第一阶段 m = ${res.settings.m}）`,
        `${res.seconds} s · ${procLabel(res.process)} · fault: ${faultLabel(res.fault_type)} · estimated parameters (Phase I m = ${res.settings.m})`);
      out.innerHTML = ""; renderEstimated(res, out);
      return;
    }
    const arlReq = { ...base(true), fault: f, n_cal, n_val, n_oc, steady: $("arlSteady").value, ml_reps: numReq("mlReps") };
    const res = await (typeof runJob === "function" ? runJob("arl", "/api/arl", arlReq, msg) : post("/api/arl", arlReq));
    btn.disabled = false;
    msg.textContent = zhEn(`用时 ${res.seconds} 秒 · ${procLabel(res.process)} · 故障：${faultLabel(res.fault_type)}`, `${res.seconds} s · ${procLabel(res.process)} · fault: ${faultLabel(res.fault_type)}`)
      + (res.tau > 1 ? zhEn(`，从第 ${res.tau} 点开始`, `, starting at point ${res.tau}`) : "");
    msg.title = zhEn("设置的校验码（核对两次实验的设置是否相同时用）：", "Settings checksum (to check that two runs used the same settings): ") + res.protocol_hash.slice(0, 12);
    out.innerHTML = ""; renderKnownArl(res, out);
  } catch (e) { fail(btn, msg, e); }
};

$("runP1Size").onclick = async () => {
  const btn = $("runP1Size"), msg = $("arlMsg"), out = $("arlOut");
  let b, p1, level;
  try { b = base(true); p1 = phase1Req(); level = numReq("p1level"); } catch (e) { return fail(btn, msg, e); }
  if (!b.charts.length) return fail(btn, msg, new Error("请先选择至少一个控制图"));
  busy(btn, msg, "正在为每个控制图搜索第一阶段样本量……");
  const rows = [];
  let nOk = 0, lastErr = null;
  for (const c of b.charts) {
    try {
      const sizeReq = { process: b.process, chart: c, target_arl0: b.target_arl0, seed: b.seed,
        phase1: p1, criterion: $("p1crit").value, level, precision: $("precision").value === "fast" ? "fast" : "std" };
      const r = await (typeof runJob === "function" ? runJob("phase1_size", "/api/phase1_size", sizeReq, msg) : post("/api/phase1_size", sizeReq));
      rows.push([(UI_EN() && r.chart_en) || r.chart, pickLang(r, "criterion_zh"), r.m == null ? "未找到" : String(r.m), r.note, `${r.seconds} 秒`]);
      nOk++;
    } catch (e) { lastErr = e; rows.push([c.method || c.type, "—", "—", e.message, "—"]); }
  }
  // 所有控制图都没算成：按失败处理（已有的结果标“这次没算成”），不把一张全是报错的表当成新结果
  if (!nOk) return fail(btn, msg, lastErr || new Error("没有算成"));
  btn.disabled = false; msg.textContent = "第一阶段样本量建议（按当前控制限方法与 σ 估计）";
  out.innerHTML = "";
  out.append(table(["控制图", "准则", "最小 m", "说明", "用时"], rows),
             el("p", { class: "small" }, "m 是第一阶段的子组数（n = 1 时为个体观测数）。准则见 Jensen et al. (2006)、Zhang, Megahed & Woodall (2014)、Saleh et al. (2015)。"
               + "搜索在几何网格上找到第一个满足的 m 再二分；每个 m 用 SDARL 或 P(低于) 的蒙特卡洛估计，临界附近有抽样误差。"));
};

// ---------------------------------------------------------------- VSI / VSS
$("runVsi").onclick = async () => {
  const btn = $("runVsi"), msg = $("vsiMsg"), out = $("vsiOut");
  const deltas = $("vsiDeltas").value.split(/[,，\s]+/).filter(Boolean).map(Number);
  if (!deltas.length || deltas.some(isNaN)) return fail(btn, msg, simFieldErr("偏移量请用逗号分隔的数字", "vsiDeltas"));
  busy(btn, msg, "正在计算……");
  try {
    const res = await post("/api/vsi", { chart: $("vsiChart").value, lam: numReq("vsiLam"), w: numReq("vsiW"),
      target_arl0: numReq("vsiTarget"), n0: numReq("vsiN0"), n1: numReq("vsiN1"), n2: numReq("vsiN2"),
      d1: numReq("vsiD1"), d2: numReq("vsiD2"), match: $("vsiMatch").value === "1", deltas, n_sim: numReq("vsiSim"), seed: numReq("seed") });
    btn.disabled = false; msg.textContent = "";
    const s = res.settings; out.innerHTML = "";
    out.append(el("p", { class: "small" }, `h = ${fmt(s.h, 4)} · w = ${fmt(s.w, 3)} · d1 = ${fmt(s.d1, 4)}，d2 = ${fmt(s.d2, 3)} · n1 = ${s.n1}，n2 = ${s.n2}（固定方案 n0 = ${s.n0}）`
      + ` · 在控时平均间隔 ${fmt(res.ic_mean_interval, 3)}、平均样本量 ${fmt(res.ic_mean_n, 2)}`));
    const sim = res.rows.some(r => r.sim_ats != null);
    const head = ["δ", "ANSS", "ANOS", "ATS", "AATS", "固定：ARL", "固定：AATS", ...(sim ? ["模拟 ATS ± SE", "模拟 AATS ± SE"] : [])];
    out.append(table(head, res.rows.map(r => [String(r.delta), fmt(r.anss, 2), fmt(r.anos, 1), fmt(r.ats, 2), fmt(r.aats, 2),
      fmt(r.fsi_anss, 2), fmt(r.fsi_aats, 2), ...(sim ? [ciTxt(r.sim_ats, r.sim_ats_se), r.sim_aats != null ? ciTxt(r.sim_aats, r.sim_aats_se) : "—"] : [])])));
    const ul = el("ul", { class: "small" }); res.notes.forEach(n => ul.append(el("li", {}, n)));
    out.append(ul, el("p", { class: "small" }, zhEnObj(res.explain)), el("p", { class: "small" }, zhEn("文献：", "References: ") + (UI_EN() ? String(res.refs).replace(/；/g, "; ") : res.refs)));
  } catch (e) { fail(btn, msg, e); }
};
function syncVsi() { $("vsiLamBox").classList.toggle("hidden", $("vsiChart").value !== "ewma"); }
$("vsiChart").addEventListener("change", syncVsi); syncVsi();
$("arlMode").addEventListener("change", syncForm);
$("arlMode").addEventListener("change", () => { if ($("arlMode").value === "estimated") p1LimDefault(); });
if ($("p1lim")) $("p1lim").addEventListener("change", () => { $("p1lim").dataset.touched = "1"; p1LimDefault(); });
$("p1n").addEventListener("change", syncP1Est); syncP1Est();

// ---------------------------------------------------------------- 与“偏移扫描”“多图对比”共用设置
// 三个页面用同一套过程、故障、控制图输入框：切换页面时把这组面板移到当前页（不复制，所以永远一致）。
function mountSimSettings(name) {
  const s = $("simSettings"); if (!s) return;
  const host = { sim: "simSettingsHome", sweep: "swSettingsHost", cmp: "cmpSettingsHost" }[name];
  if (host && $(host) && s.parentNode !== $(host)) $(host).append(s);
}
document.addEventListener("pageshown", ev => mountSimSettings(ev.detail && ev.detail.name));
["swSettingsPanel", "cmpSettingsPanel"].forEach(id => {
  const p = $(id); if (!p || typeof window.makeCollapsible !== "function") return;
  const c = window.makeCollapsible(p, { key: "#" + id, open: false });
  if (c && c.isOpen()) c.set(false, false);   // 默认收起；上方一行摘要已列出当前设置
});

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
