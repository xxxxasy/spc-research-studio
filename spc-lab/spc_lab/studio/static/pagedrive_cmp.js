"use strict";
// AI 操作页面：这一组页面怎么填、怎么点（服务器一侧的参数清单在 spc_lab/studio/page_specs/g_cmp.py）。
// 用 pagedrive.js 里的 adGo / adSet / adCheck / adClickWait 等；每个工具写成 AI_DRIVERS[工具名] = async (act) => {...}，
// 填不上时 throw adErr(原因, true)（改在后台算），页面报错时 throw adErr(页面上的报错)。
//
// 多图对比、校准与偏移扫描、生成论文图三页共用“单条路径与 ARL”页的过程、故障和控制图（sim.js 的 base()、faultBase()），
// 这里先把那一组共用设置填好（这次没说的回到页面默认：预设第一项），再填各页自己的输入框、点运行。

// “单条路径与 ARL”页刚打开时的值（index.html 的输入框和预设第一项“独立正态 · 均值小偏移”）
const CMPD_PROC = { model: "iid", phi: 0.5, noise: "normal", df: 5, gamma_shape: 2, lognorm_sigma: 0.5, dim: 1, corr: 0.5,
                    corr_type: "equi", shift_dir: "first" };
const CMPD_FAULT = { type: "mean_shift", delta: 0.5, tau: 100, drift_period: 50 };
const CMPD_SIZES = { fast: [2000, 2000, 1000], std: [5000, 5000, 3000], fine: [20000, 20000, 10000] };

function cmpdSetMulti(id, vals) {
  const n = $(id); if (!n) throw adErr(adT(`页面上找不到选择框 ${id}`, `List ${id} is not on the page`), true);
  const want = (vals || []).map(String), have = [...n.options].map(o => o.value);
  const miss = want.filter(v => !have.includes(v));
  if (miss.length) throw adErr(adT(`“${id}”里没有 ${miss.join("、")} 这几项`, `“${id}” has no ${miss.join(", ")}`), true);
  [...n.options].forEach(o => { o.selected = want.includes(o.value); });
  n.dispatchEvent(new Event("input", { bubbles: true }));
  n.dispatchEvent(new Event("change", { bubbles: true }));
  adMark(n);
}
function cmpdSetCheck(id, on) {
  const n = $(id); if (!n) throw adErr(adT(`页面上找不到勾选框 ${id}`, `Checkbox ${id} is not on the page`), true);
  if (n.checked !== !!on) { n.checked = !!on; n.dispatchEvent(new Event("change", { bubbles: true })); }
  adMark(n);
}
const cmpdSameSet = (a, b) => JSON.stringify([...(a || [])].map(String).sort()) === JSON.stringify([...(b || [])].map(String).sort());
async function cmpdUntil(fn, ms = 15000) { const t0 = Date.now(); while (Date.now() - t0 < ms) { if (fn()) return true; await adWait(100); } return !!fn(); }

// 等“单条路径与 ARL”页的预设、控制图库、故障目录载入（新开的窗口刚载入时可能还没到）
async function cmpdSimReady() {
  await cmpdUntil(() => typeof PRESETS !== "undefined" && PRESETS.length && typeof METHODS !== "undefined" && METHODS.length
    && typeof FAULT_CATALOG !== "undefined" && FAULT_CATALOG.length, 10000);
}

// 偏移量列表 → 页面上的起点、终点、步长（等间隔才行；同 g_cmp.sweep_grid）
function cmpdGrid(deltas) {
  const ds = [...new Set((deltas || []).map(d => Math.round(+d * 1e10) / 1e10))].sort((a, b) => a - b);
  if (ds.length === 1) return { start: ds[0], stop: ds[0], step: 1 };
  for (const c of [ds, ds.filter(d => d !== 0)]) {
    if (c.length < 2) continue;
    const st = c[1] - c[0];
    if (st > 0 && c.every((d, i) => i === 0 || Math.abs(d - c[i - 1] - st) < 1e-9)) return { start: c[0], stop: c[c.length - 1], step: Math.round(st * 1e10) / 1e10 };
  }
  return null;
}

// 填共用设置：过程（o.process === false 时只按 o.dim 设变量个数）、故障（o.fault === false 时不动）、控制图、
// 目标 ARL₀（o.target === false 时不动：那一页用自己的目标 ARL₀ 框）、种子
function cmpdFillSim(p, o = {}) {
  const pr = p.process || {}, f = p.fault || {}, D = CMPD_PROC;
  if (o.process === false) adSet("dim", o.dim || 1);
  else {
    adSet("dim", pr.dim ?? D.dim);
    ["model", "noise", "corr_type", "shift_dir"].forEach(k => adSet(k, pr[k] ?? D[k]));
    ["phi", "df", "gamma_shape", "lognorm_sigma", "corr"].forEach(k => adSet(k, pr[k] ?? D[k]));
  }
  if (o.fault !== false) {
    adSet("ftype", f.type || CMPD_FAULT.type);       // 换故障类型时页面重画附加参数框（回到这种故障的默认值）
    adSet("delta", f.delta ?? CMPD_FAULT.delta);
    adSet("tau", o.tau ?? f.tau ?? CMPD_FAULT.tau);
    adSet("drift_period", f.drift_period ?? CMPD_FAULT.drift_period);
    for (const [k, v] of Object.entries(f)) {
      if (["type", "delta", "deltas", "tau", "drift_period"].includes(k) || v === undefined || v === null) continue;
      const inp = $("fx_" + k);
      if (!inp) throw adErr(adT(`“单条路径与 ARL”页的这种故障没有“${k}”这个输入框`, `This fault type has no “${k}” field on the Single path & ARL page`), true);
      inp.value = k === "vars" ? v.map(i => i + 1).join(", ") : (Array.isArray(v) ? v.join(", ") : String(v));
      inp.dispatchEvent(new Event("input", { bubbles: true })); inp.dispatchEvent(new Event("change", { bubbles: true }));
      adMark(inp);
    }
  }
  $("charts").innerHTML = "";
  for (const c of p.charts || []) {
    if (c.type === "library" && !(typeof METHODS !== "undefined" && METHODS.some(m => m.key === c.method)))
      throw adErr(adT(`控制图库里还没有“${c.method}”（页面上选不到）`, `“${c.method}” is not in the chart library on the page`), true);
    chartRow({ type: c.type, lambda: c.lambda, limits: c.limits, k: c.k, residual: !!c.residual, method: c.method, params: c.params });
  }
  adMark("charts");
  if (o.target !== false) { adSet("target", p.target_arl0); $("target").dataset.touched = "1"; }
  adSet("seed", p.seed);
  syncForm();
}

// 按页面自己的读法（base / faultBase）读回来，和要求的参数核对；填不上的不运行（改在后台算）
function cmpdCheckSim(p, o = {}) {
  let b, fb;
  try { b = base(true); fb = faultBase(true); } catch (e) { throw adErr(e.message); }
  const bad = [];
  if (o.process !== false) {
    for (const [k, v] of Object.entries(p.process || {})) if (!(typeof v === "number" ? adNum(b.process[k], v) : String(b.process[k]) === String(v))) bad.push(`process.${k}`);
  }
  const cs = b.charts, want = p.charts || [];
  if (cs.length !== want.length) bad.push("charts");
  else want.forEach((c, i) => {
    const g = cs[i];
    if (g.type !== c.type) bad.push(`chart ${i + 1}`);
    if (c.type === "ewma" && (!adNum(g.lambda, c.lambda) || (c.limits && g.limits !== c.limits))) bad.push(`λ ${i + 1}`);
    if (c.type === "cusum" && !adNum(g.k, c.k)) bad.push(`k ${i + 1}`);
    if (c.type === "library") {
      if (g.method !== c.method) bad.push(`method ${i + 1}`);
      for (const [k, v] of Object.entries(c.params || {})) {
        const gv = (g.params || {})[k];
        if (!(typeof v === "number" ? adNum(gv, v) : String(gv) === String(v))) bad.push(`${c.method}.${k}`);
      }
    }
    if (!!g.residual !== !!c.residual) bad.push(`residual ${i + 1}`);
  });
  if (o.fault !== false) {
    const f = p.fault || {};
    if (fb.type !== (f.type || CMPD_FAULT.type)) bad.push("fault.type");
    if (!adNum(fb.tau, o.tau ?? f.tau ?? CMPD_FAULT.tau)) bad.push("fault.tau");
    for (const [k, v] of Object.entries(f)) {
      if (["type", "delta", "deltas", "tau"].includes(k) || v === undefined || v === null) continue;
      if (Array.isArray(v) ? JSON.stringify((fb[k] || []).map(Number)) !== JSON.stringify(v.map(Number)) : !adNum(fb[k], v)) bad.push(`fault.${k}`);
    }
  }
  if (o.target !== false && !adNum(b.target_arl0, p.target_arl0)) bad.push("target_arl0");
  if (!adNum(b.seed, p.seed)) bad.push("seed");
  if (bad.length) throw adErr(adT("“单条路径与 ARL”页的共用设置没填对：", "Could not fill the shared settings: ") + bad.join(", "), true);
}

// 点运行前在结果框里放一个记号：页面画出新结果时会清空结果框，记号就没了（用来判断“出了新结果”）
function cmpdMarker(outId) {
  const out = $(outId); if (!out) return null;
  const m = el("span", { class: "hidden", "data-ai-drive-wait": "1" }); out.append(m); return m;
}
const cmpdScroll = id => { const n = $(id); if (n && n.scrollIntoView) n.scrollIntoView({ block: "start" }); };

// ---------------------------------------------------------------- 多图对比：因果模型、带标签数据集
const cmpdNorm = s => String(s || "").replace(/\r/g, "").split("\n").map(x => x.trim()).filter(Boolean).join("\n");

async function cmpdCausal(p) {
  const c = p.causal || {}, f = p.fault || {};
  adSet("cmpProc", "causal");                        // 页面载入模型清单（模板、“因果数据集”页的模型、带模型的数据集）
  await cmpdUntil(() => typeof CMP_CS !== "undefined" && CMP_CS.templates && $("cmpCsModel").options.length > 0);
  const want = cmpdNorm(c.text);
  const opts = [...$("cmpCsModel").options].map(o => o.value);
  const textOf = v => {
    if (v.startsWith("tpl:")) { const t = (CMP_CS.templates || []).find(x => x.key === v.slice(4)); return t ? t.text : ""; }
    if (v.startsWith("ds:")) { const d = (typeof DATASETS !== "undefined" ? DATASETS : []).find(x => x.id === v.slice(3)); return d && d.meta ? d.meta.model_text || "" : ""; }
    return typeof cmpCsEditorText === "function" ? cmpCsEditorText() : "";
  };
  // 同一段结构方程可能既是模板、又正好在“因果数据集”页的编辑框里：先认模板和数据集的模型（不随编辑框变），最后才认编辑框
  const cur = $("cmpCsModel").value;
  const order = [...(cur !== "editor" ? [cur] : []), ...opts.filter(v => v.startsWith("tpl:") && v !== cur),
                 ...opts.filter(v => v.startsWith("ds:") && v !== cur), "editor"];
  const pick = order.filter(v => opts.includes(v)).find(v => cmpdNorm(textOf(v)) === want);
  if (!pick) throw adErr(adT("对比页的因果模型只能从模板、“因果数据集”页正在编辑的模型或带模型的数据集里选：这段结构方程不在其中",
    "The comparison page takes the causal model from a template, the model on the Causal datasets page or a dataset's model; these equations are none of them"), true);
  const src = textOf(pick);
  adSet("cmpCsModel", pick);                          // 页面解析模型、列出变量
  const ok = await cmpdUntil(() => (CMP_CS.text === src && CMP_CS.vars.length && $("cmpCsRoot").options.length)
    || $("cmpCsMsg").classList.contains("err"), 20000);
  if ($("cmpCsMsg").classList.contains("err")) throw adErr($("cmpCsMsg").textContent.trim());
  if (!ok) throw adErr(adT("因果模型没有载入", "The causal model did not load"));
  const cols = c.columns || CMP_CS.vars.slice();
  cmpdSetMulti("cmpCsCols", cols);
  const tpl = pick.startsWith("tpl:") ? (CMP_CS.templates || []).find(x => "tpl:" + x.key === pick) : null;
  const roots = f.root === undefined || f.root === null ? [tpl && tpl.fault && CMP_CS.vars.includes(tpl.fault.root) ? tpl.fault.root : CMP_CS.vars[0]]
    : (Array.isArray(f.root) ? f.root : [f.root]);
  adSet("cmpCsRoot", roots[0]);
  if ($("cmpCsRoots")) cmpdSetMulti("cmpCsRoots", roots.slice(1));
  else if (roots.length > 1) throw adErr(adT("页面上只能选一个根因变量", "Only one root-cause variable can be chosen on the page"), true);
  adSet("cmpCsType", f.type || "mean_shift");
  adSet("cmpCsMode", f.mode || "propagate");
  adSet("cmpCsTau", f.tau ?? 1);
  adSet("cmpCsPeriod", f.period ?? 50);
  cmpdFillSim(p, { process: false, fault: false, dim: cols.length });
}

async function cmpdLabeled(p) {
  adSet("cmpDs", p.dataset);                         // 页面按数据集列出可选的列（并按列名自动挑标签列、故障变量列）
  cmpdSetMulti("cmpCols", p.columns);
  adSet("cmpLabel", p.label);
  adSet("cmpNormal", p.normal ?? "");
  adSet("cmpPhase1", p.phase1 ?? "");
  // 故障变量列：没说时用页面按列名自动挑的（和用户换数据集时一样）
  const auto = [...$("cmpCause").options].find(o => /cause|原因|故障变量|root/i.test(o.value));
  adSet("cmpCause", p.cause_column ?? (auto && !p.columns.includes(auto.value) && auto.value !== p.label ? auto.value : ""));
  adSet("cmpCalib", p.calibration || "simulated");
  adSet("cmpTarget", p.target_arl0); $("cmpTarget").dataset.touched = "1";
  adSet("cmpBlock", p.block ?? 1);
  const ref = p.reference || {}, others = !!ref.others;
  // “一起评价的其他试验”还列出“我的数据集”里没放进内存的数据（页面打开时再去取）：要选的还没列出来时等一下
  const batch = (p.batch || {}).datasets || [];
  await cmpdUntil(() => batch.every(id => [...$("cmpBatchDs").options].some(o => o.value === id)), 8000);
  const allIds = new Set([...(typeof DATASETS !== "undefined" ? DATASETS : []).map(d => d.id), ...[...$("cmpBatchDs").options].map(o => o.value)]);
  const missing = [...(ref.datasets || []), ...batch].filter(id => !allIds.has(id));
  if (missing.length) throw adErr(adT(`没有编号为 ${missing.join("、")} 的数据集`, `There is no dataset ${missing.join(", ")}`));
  cmpdSetMulti("cmpRefDs", others ? [] : (ref.datasets || []));
  adSet("cmpRefRows", ref.rows ?? "");
  adSet("cmpRefStd", ref.standardize || "own");
  cmpdSetCheck("cmpRefNormal", ref.normal_only ?? true);
  cmpdSetCheck("cmpRefOthers", others);
  adSet("cmpRefOthersPart", ref.others === "oos" ? "oos" : "p1");
  cmpdSetMulti("cmpBatchDs", batch);
  cmpdSetCheck("cmpRestart", !!p.restart_phase2);
  const dr = p.drift;
  cmpdSetCheck("cmpDriftOn", !!dr);
  cmpdSetMulti("cmpDriftCols", dr ? dr.columns || [] : []);
  adSet("cmpDriftT", dr && dr.time_constant != null ? dr.time_constant : 300);
  adSet("cmpDriftG", dr && dr.guard != null ? dr.guard : 60);
  adSet("cmpDriftC", dr && dr.clip != null ? dr.clip : 3);
  // 控制图、种子来自“单条路径与 ARL”页；变量个数设成所选列数（多列时那一页才能选多元控制图）
  cmpdFillSim(p, { process: false, fault: false, target: false, dim: Math.max(1, p.columns.length) });
}

function cmpdCheckReq(p, req) {
  const bad = [];
  const eq = (k, a, b) => { if (a === undefined || a === null) return; if (!(typeof a === "number" ? adNum(b, a) : String(b) === String(a))) bad.push(`${k}: ${JSON.stringify(b)} ≠ ${JSON.stringify(a)}`); };
  if ((p.mode || "simulation") === "labeled") {
    eq("dataset", p.dataset, req.dataset);
    if (!cmpdSameSet(p.columns, req.columns)) bad.push("columns");
    eq("label", p.label, req.label); eq("normal", p.normal, req.normal); eq("phase1", p.phase1, req.phase1);
    eq("cause_column", p.cause_column, req.cause_column); eq("calibration", p.calibration, req.calibration);
    eq("target_arl0", p.target_arl0, req.target_arl0);
    if ((p.calibration || "simulated") !== "simulated") eq("block", p.block ?? 1, req.block);
    if (!!p.restart_phase2 !== !!req.restart_phase2) bad.push("restart_phase2");
    if (!cmpdSameSet((p.batch || {}).datasets, (req.batch || {}).datasets)) bad.push("batch");
    if (p.reference) {
      const r = req.reference || {};
      if (!p.reference.others && !cmpdSameSet(p.reference.datasets, r.datasets)) bad.push("reference.datasets");
      if (p.reference.others && r.others !== (p.reference.others === "oos" ? "oos" : "p1")) bad.push("reference.others");
      eq("reference.rows", p.reference.rows, r.rows); eq("reference.standardize", p.reference.standardize, r.standardize);
      if (p.reference.normal_only !== undefined && !!p.reference.normal_only !== !!r.normal_only) bad.push("reference.normal_only");
    } else if (req.reference) bad.push("reference");
    if (p.drift) {
      const d = req.drift || {};
      if (!cmpdSameSet(p.drift.columns, d.columns)) bad.push("drift.columns");
      ["time_constant", "guard", "clip"].forEach(k => eq("drift." + k, p.drift[k], d[k]));
    } else if (req.drift) bad.push("drift");
  } else {
    const f = p.fault || {}, rf = req.fault || {};
    if (JSON.stringify((rf.deltas || []).map(Number)) !== JSON.stringify((f.deltas || []).map(Number))) bad.push("deltas");
    eq("window", p.window, req.window); eq("n_cal", p.n_cal, req.n_cal); eq("n_val", p.n_val, req.n_val); eq("n_oc", p.n_oc, req.n_oc);
    eq("n_loc", p.n_loc, req.n_loc); eq("loc_method", p.loc_method, req.loc_method);
    eq("target_arl0", p.target_arl0, req.target_arl0); eq("seed", p.seed, req.seed);
    if (p.causal) {
      if (cmpdNorm(req.causal && req.causal.text) !== cmpdNorm(p.causal.text)) bad.push("causal.text");
      if (p.causal.columns && !cmpdSameSet(p.causal.columns, req.causal && req.causal.columns)) bad.push("causal.columns");
      eq("fault.type", f.type, rf.type); eq("fault.mode", f.mode, rf.mode); eq("fault.tau", f.tau, rf.tau);
      if (["drift", "cyclic"].includes(f.type)) eq("fault.period", f.period, rf.period);
      if (f.root !== undefined && f.root !== null && !cmpdSameSet(Array.isArray(f.root) ? f.root : [f.root], Array.isArray(rf.root) ? rf.root : [rf.root])) bad.push("fault.root");
    }
  }
  if (bad.length) throw adErr(adT("页面上没填对：", "Could not fill: ") + bad.join("；"), true);
}

Object.assign(AI_DRIVERS, {
  // ---------------------------------------------------------------- 多图对比与故障定位
  async compare_charts(act) {
    const p = act.params, mode = p.mode || "simulation";
    if (mode === "labeled")    // 先核对数据集和列（不对时不切页，直接说明）
      adDataset(p.dataset, [...(p.columns || []), p.label, p.cause_column, ...((p.drift || {}).columns || [])]);
    adGo("cmp");
    await cmpdSimReady();
    adSet("cmpMode", mode);
    if (mode === "labeled") {
      await cmpdLabeled(p);
      cmpdCheckSim(p, { process: false, fault: false, target: false });
    } else {
      if (p.causal) await cmpdCausal(p);
      else { adSet("cmpProc", "sim"); cmpdFillSim(p); }
      adSet("cmpDeltas", ((p.fault || {}).deltas || []).join(", ")); $("cmpDeltas").dataset.touched = "1";
      adSet("cmpWindow", p.window);
      const prec = Object.keys(CMPD_SIZES).find(k => CMPD_SIZES[k].every((v, i) => v === [p.n_cal, p.n_val, p.n_oc][i]));
      if (!prec) throw adErr(adT("对比页的重复次数只有快速、标准、精细三档", "The comparison page only has three precision levels"), true);
      adSet("cmpPrec", prec);
      adSet("cmpNLoc", p.n_loc ?? 100); adSet("cmpLocMethod", p.loc_method || "conditional");
      cmpdCheckSim(p, p.causal ? { process: false, fault: false } : {});
    }
    if (typeof cmpSync === "function") cmpSync();
    let req;
    try { req = cmpRequest(); } catch (e) { throw adErr(e.message); }
    cmpdCheckReq(p, req);
    const before = cmpLast;
    await adClickWait("cmpRun", { msg: "cmpMsg", done: () => cmpLast !== before });
    cmpdScroll("cmpOut");
  },

  // ---------------------------------------------------------------- 校准与偏移扫描
  async arl_sweep(act) {
    const p = act.params, f = p.fault || {}, tau = +f.tau || 1;
    adGo("sweep");
    await cmpdSimReady();
    await cmpdUntil(() => !!$("swRun"), 5000);
    const g = p.grid || cmpdGrid(p.deltas);
    if (!g) throw adErr(adT("“校准与偏移扫描”页的偏移量只能填等间隔的起点、终点和步长", "The sweep page only takes an evenly spaced grid of shifts"), true);
    // 扫描页用自己的目标 ARL₀ 框；τ = 1 用扫描页的“故障起点”选项，共用的 τ 回到默认
    cmpdFillSim(p, { target: false, tau: tau > 1 ? tau : CMPD_FAULT.tau });
    adSet("swFault", "sim");
    adSet("swTau", tau > 1 ? (p.steady === "cyclic" ? "cyclic" : "sim") : "1");
    adSet("swTarget", p.target_arl0); $("swTarget").dataset.touched = "1";
    adSet("swTol", +(p.rel_tol * 100).toPrecision(12));
    adSet("swMethod", p.method); adSet("swPrecision", p.precision);
    adSet("swStart", g.start); adSet("swStop", g.stop); adSet("swStep", g.step);
    if (typeof sweepSummary === "function") sweepSummary();
    cmpdCheckSim(p, { target: false, tau: tau > 1 ? tau : CMPD_FAULT.tau });
    let req;
    try { req = sweepRequest(); } catch (e) { throw adErr(e.message); }
    adCheck({ target_arl0: p.target_arl0, rel_tol: p.rel_tol, method: p.method, precision: p.precision, seed: p.seed,
              steady: tau > 1 ? (p.steady || "conditional") : "conditional" }, req, adT("扫描设置", "sweep settings"));
    const rg = req.grid || {};
    if (!adNum(rg.start, g.start) || !adNum(rg.stop, g.stop) || !adNum(rg.step, g.step) || req.fault.type !== (f.type || "mean_shift") || !adNum(req.fault.tau, tau))
      throw adErr(adT("偏移网格或故障没填对", "Could not fill the grid or the fault"), true);
    const before = typeof sweepLast !== "undefined" ? sweepLast : null;
    await adClickWait("swRun", { msg: "swMsg", done: () => sweepLast !== before });
    cmpdScroll("swOut");
  },

  // ---------------------------------------------------------------- 生成论文图（“单条路径与 ARL”页最下方的面板）
  async sim_figures(act) {
    const p = act.params, figs = p.figures || [];
    adGo("sim");
    await cmpdSimReady();
    await cmpdUntil(() => !!$("simFigsPanel") && !!$("sfRun"), 5000);
    const panel = $("simFigsPanel");
    if (!panel) throw adErr(adT("页面上找不到“生成论文图”面板", "The paper-figure panel is not on the page"), true);
    cmpdFillSim(p);
    panel.querySelectorAll("input[data-sf]").forEach(cb => {
      const k = cb.dataset.sf, on = k === "table" ? figs.includes("arl") : figs.includes(k);   // “结果表”跟着 ARL 曲线；单条路径图不在这个工具里
      if (cb.checked !== on) { cb.checked = on; cb.dispatchEvent(new Event("change", { bubbles: true })); }
      if (on) adMark(cb);
    });
    adSet("sfDeltas", (p.deltas || []).join(", "));
    adSet("sfPrec", p.precision || "fast");
    adSet("sfHeat", (p.heatmap || {}).mode || "lambda_delta");
    adSet("sfTune", (p.tuning || {}).param || "lambda");
    adSet("sfRlDelta", p.rl_delta ?? 1);
    adSet("sfTaus", ((p.delay || {}).taus || [1, 25, 50, 100, 200]).join(", "));
    adSet("sfDelayDelta", (p.delay || {}).delta ?? (p.mv || {}).delta ?? 1);
    cmpdCheckSim(p);
    const got = [...panel.querySelectorAll("input[data-sf]")].filter(x => x.checked).map(x => x.dataset.sf).filter(k => k !== "table");
    if (!cmpdSameSet(got, figs)) throw adErr(adT("要做的图没勾对", "Could not tick the figures"), true);
    // AI 操作时不复用页面上已有的结果（偏移扫描的 ARL、已校准的控制限）：图都按这次的设置重新算，和交给 AI 的结果一致。
    // 只在这一次临时取消“复用已有结果”，算完放回用户原来的选择（不改存下的偏好）
    const re = $("sfReuse"), was = re ? re.checked : false;
    if (re) re.checked = false;
    const mark = cmpdMarker("sfOut");
    try {
      await adClickWait("sfRun", { msg: "sfMsg", done: () => !mark || !mark.isConnected });
    } finally { if (re) re.checked = was; }
    cmpdScroll("simFigsPanel");
  },

  // ---------------------------------------------------------------- 控制图优化设计
  async optimize_design(act) {
    const p = act.params, econ = p.problem === "economic";
    adGo("opt");
    adSet("optProblem", p.problem || "statistical");
    const ms = typeof OPT_METHODS !== "undefined" ? OPT_METHODS : ["ga", "pso", "sa", "grid", "bo", "ga_gp", "pso_gp"];
    ms.forEach(m => cmpdSetCheck("optM_" + m, (p.methods || []).includes(m)));
    adSet("optBudget", p.budget); adSet("optSeed", p.seed);
    const pair = (lo, hi, v) => { adSet(lo, v ? v[0] : ""); adSet(hi, v ? v[1] : ""); };
    if (!econ) {
      adSet("optChart", p.chart || "ewma"); adSet("optDelta", p.delta); adSet("optDeltaHi", p.delta_hi ?? "");
      adSet("optArl0", p.arl0);
      pair("optB1lo", "optB1hi", p.bounds1); pair("optB2lo", "optB2hi", p.bounds2);
      cmpdSetCheck("optVerify", p.verify === 2000);
    } else {
      adSet("optEconChart", p.econ_chart || "xbar");
      Object.entries(p.params || {}).forEach(([k, v]) => adSet("optE_" + k, v));
      adSet("optNmax", p.n_max); adSet("optMinArl0", p.min_arl0 ?? ""); adSet("optMaxArl1", p.max_arl1 ?? "");
      pair("optHlo", "optHhi", p.h_range); pair("optLlo", "optLhi", p.L_range);
      pair("optP1lo", "optP1hi", p.p1_range); pair("optP2lo", "optP2hi", p.p2_range);
    }
    if (typeof optShow === "function") optShow();
    let req;
    try { req = optRequest(); } catch (e) { throw adErr(e.message); }
    const want = { problem: p.problem || "statistical", budget: p.budget, seed: p.seed };
    if (!econ) Object.assign(want, { chart: p.chart, delta: p.delta, arl0: p.arl0, delta_hi: p.delta_hi, verify: p.verify === 2000 ? 2000 : undefined });
    else Object.assign(want, { econ_chart: p.econ_chart, n_max: p.n_max, min_arl0: p.min_arl0, max_arl1: p.max_arl1 });
    adCheck(want, req, adT("优化设置", "optimization settings"));
    const bad = [];
    if (!cmpdSameSet(req.methods, p.methods)) bad.push("methods");
    ["bounds1", "bounds2", "h_range", "L_range", "p1_range", "p2_range"].forEach(k => {
      if (p[k] && !(req[k] && adNum(req[k][0], p[k][0]) && adNum(req[k][1], p[k][1]))) bad.push(k);
    });
    if (econ) Object.entries(p.params || {}).forEach(([k, v]) => { if (!adNum((req.params || {})[k], v)) bad.push("params." + k); });
    if (!econ && p.verify !== 2000 && req.verify) bad.push("verify");
    if (bad.length) throw adErr(adT("页面上没填对：", "Could not fill: ") + bad.join(", "), true);
    const mark = cmpdMarker("optOut");
    await adClickWait("optRun", { msg: "optMsg", done: () => !mark || !mark.isConnected });
    cmpdScroll("optOut");
  },
});
