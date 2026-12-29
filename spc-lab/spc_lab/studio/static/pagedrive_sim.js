"use strict";
// AI 操作页面：“单条路径与 ARL”页（仿真实验，页面在 sim.js；服务器一侧的参数清单在 spc_lab/studio/page_specs/g_sim.py，
// 单条路径 run_path_demo 的参数清单在 page_drive.py）。
// 过程、故障、控制图三块输入框是单条路径、蒙特卡洛 ARL、估计参数 ARL、第一阶段样本量共用的：先把这几块填好
// （这次没说的回到页面默认，不沿用上一次留下的值），再填各功能自己的那一块，按页面自己的读法读一遍核对，点运行。
// 填不上时 throw adErr(原因, true)（改在后台算），页面报错时 throw adErr(页面上的报错)。

// 页面默认值：页面刚打开时套用第一个预设场景（presets.py PRESETS[0]），其余是 index.html 里输入框的初始值
const SIM_DEF = {
  model: "iid", phi: 0.5, noise: "normal", df: 5, gamma_shape: 2, lognorm_sigma: 0.5, dim: 1, corr: 0.5,
  corr_type: "equi", shift_dir: "first", ftype: "mean_shift", delta: 0.5, tau: 100, drift_period: 50,
  length: 300, seed: 20261212, deltas: [0.25, 0.5, 0.75, 1, 1.5, 2, 3], precision: "std",
  arlSteady: "conditional", mlReps: 1, p1m: 50, p1n: 1, p1lim: "known", p1eps: 0.1, p1p: 0.1, p1crit: "sdarl", p1level: 0.1,
  vsiChart: "xbar", vsiLam: 0.1, vsiW: 0.67, vsiTarget: 370.4, vsiN0: 5, vsiN1: 5, vsiN2: 5, vsiD2: 0.1, vsiD1: 1.9,
  vsiDeltas: [0.25, 0.5, 1, 2], vsiSim: 0,
};
const SIM_FX = ["period", "spike_prob", "mix_prob", "phi_new", "shape_df", "corr_new", "seq_gap"];   // 故障附加参数（#fx_<名>）
const SIM_SIZES = { fast: [2000, 2000, 1000], std: [5000, 5000, 3000], fine: [20000, 20000, 10000] };   // 同 sim.js SIZES

const simDef = (v, d) => (v === undefined || v === null ? d : v);
const simList = (xs) => (xs || []).map(x => String(x)).join(", ");
const simSplit = (id) => $(id).value.split(/[,，\s]+/).filter(Boolean).map(Number);   // 和页面读“偏移量”框的写法一样

// 切到这一页，等页面自己的目录（预设场景、控制图库、故障目录）载入完
async function simOpen() {
  adGo("sim");
  for (let i = 0; i < 100; i++) {
    const ready = typeof PRESETS !== "undefined" && PRESETS.length && typeof METHODS !== "undefined" && METHODS.length
      && typeof FAULT_CATALOG !== "undefined" && FAULT_CATALOG.length;
    if (ready) return;
    await adWait(100);
  }
  if (typeof PRESETS === "undefined" || !PRESETS.length)
    throw adErr(adT("页面的场景目录还没有载入", "The page has not loaded its scenarios yet"), true);
}

// 逐项核对：want 里每一项（数字按数值比，列表逐项比）都要出现在页面读出的请求 got 里，而且一样
function simDeep(want, got, path, bad) {
  if (want === undefined || want === null) return;
  if (Array.isArray(want)) {
    if (!Array.isArray(got) || got.length !== want.length) { bad.push(`${path}: ${JSON.stringify(got)} ≠ ${JSON.stringify(want)}`); return; }
    want.forEach((w, i) => simDeep(w, got[i], `${path}[${i}]`, bad));
    return;
  }
  if (typeof want === "object") {
    if (!got || typeof got !== "object") { bad.push(`${path}: ${adT("页面上没有", "missing on the page")}`); return; }
    for (const [k, v] of Object.entries(want)) {
      if (v === undefined || v === null) continue;
      const q = path ? `${path}.${k}` : k;
      if (!(k in got)) { bad.push(`${q}: ${adT("页面上没有", "missing on the page")}`); continue; }
      simDeep(v, got[k], q, bad);
    }
    return;
  }
  const same = (typeof want === "number" || typeof got === "number") ? adNum(got, want) : String(got) === String(want);
  if (!same) bad.push(`${path}: ${JSON.stringify(got)} ≠ ${JSON.stringify(want)}`);
}
function simCheck(want, got) {
  const bad = []; simDeep(want, got, "", bad);
  if (bad.length) throw adErr(adT("页面上没填对：", "Could not fill: ") + bad.slice(0, 6).join("；"), true);
}

// 过程、故障、控制图、目标 ARL₀、随机种子（四个功能共用的左侧几块）
function simFillShared(act, charts) {
  const p = act.params, pr = p.process || {}, f = p.fault || {};
  const tgt = $("target");
  delete tgt.dataset.touched;              // 目标 ARL₀ 先回到“没改过”：变量个数一变，页面自己换成 370 / 200
  adSet("dim", simDef(pr.dim, SIM_DEF.dim));
  adSet("model", simDef(pr.model, SIM_DEF.model));
  adSet("phi", simDef(pr.phi, SIM_DEF.phi));
  adSet("noise", simDef(pr.noise, SIM_DEF.noise));
  adSet("df", simDef(pr.df, SIM_DEF.df));
  adSet("gamma_shape", simDef(pr.gamma_shape, SIM_DEF.gamma_shape));
  adSet("lognorm_sigma", simDef(pr.lognorm_sigma, SIM_DEF.lognorm_sigma));
  adSet("corr", simDef(pr.corr, SIM_DEF.corr));
  adSet("corr_type", simDef(pr.corr_type, SIM_DEF.corr_type));
  adSet("shift_dir", simDef(pr.shift_dir, SIM_DEF.shift_dir));
  // 故障：换类型时页面按故障目录重建附加参数的输入框（填目录里的默认值）
  adSet("ftype", simDef(f.type, SIM_DEF.ftype));
  adSet("delta", simDef(f.delta, SIM_DEF.delta));
  adSet("tau", simDef(f.tau, SIM_DEF.tau));
  adSet("drift_period", simDef(f.drift_period, SIM_DEF.drift_period));
  SIM_FX.forEach(k => { if (f[k] !== undefined && f[k] !== null) adSet("fx_" + k, f[k]); });
  if (Array.isArray(f.vars)) adSet("fx_vars", f.vars.map(i => Number(i) + 1).join(","));   // 页面上从 1 开始编号
  if (Array.isArray(f.var_deltas)) adSet("fx_var_deltas", f.var_deltas.join(","));
  // 控制图一栏：清空后按要求一张张加（控制图库的方法连同参数一起建好）
  $("charts").innerHTML = "";
  (charts || []).forEach(c => chartRow(c.type === "library"
    ? { type: "library", method: c.method, params: c.params || {}, residual: !!c.residual }
    : { type: c.type, lambda: c.lambda, k: c.k, limits: c.limits || "steady", residual: !!c.residual }));
  syncForm();
  adMark("charts");
  [...$("charts").children].forEach((row, i) => {
    const c = charts[i], sel = row.querySelector("select");
    const want = c.type === "library" ? "lib:" + c.method : c.type;
    if (!sel || sel.value !== want)   // 下拉框里没有这个方法（例如本机统计量这台电脑上没有）
      throw adErr(adT(`第 ${i + 1} 张控制图在页面的下拉框里找不到：${want}`, `Chart ${i + 1} is not in the page's list: ${want}`), true);
    if (sel.selectedOptions[0] && sel.selectedOptions[0].disabled)
      throw adErr(adT(`第 ${i + 1} 张控制图在这个变量个数下不能选`, `Chart ${i + 1} cannot be used with this number of variables`), true);
  });
  if (p.target_arl0 !== undefined) adSet("target", p.target_arl0);
  if (act.args && act.args.target_arl0 === undefined) delete tgt.dataset.touched;   // 没说目标 ARL₀：仍算页面默认
  adSet("seed", simDef(p.seed, SIM_DEF.seed));
}

// 右侧“蒙特卡洛 ARL 比较”一块（mode：known 已知 / estimated 估计参数）
function simFillArl(act, mode, precision) {
  const p = act.params, f = p.fault || {}, p1 = p.phase1 || {};
  adSet("deltas", simList(f.deltas || SIM_DEF.deltas));
  adSet("precision", precision);
  adSet("arlSteady", simDef(p.steady, SIM_DEF.arlSteady));
  adSet("mlReps", simDef(p.ml_reps, SIM_DEF.mlReps));
  adSet("p1m", simDef(p1.m, SIM_DEF.p1m));
  adSet("p1n", simDef(p1.n, SIM_DEF.p1n));             // 换 n 时页面重建“σ 估计”的选项
  if (p1.sigma_est) adSet("p1est", p1.sigma_est); else if ($("p1est").options.length) $("p1est").selectedIndex = 0;
  adSet("p1eps", simDef(p1.eps, SIM_DEF.p1eps));
  adSet("p1p", simDef(p1.p, SIM_DEF.p1p));
  adSet("p1crit", simDef(p.criterion, SIM_DEF.p1crit));
  adSet("p1level", simDef(p.level, SIM_DEF.p1level));
  // 控制限：没说时回到“没改过”，比较两张以上的图时页面自己换成“调整到 AARL = 目标”
  const lim = $("p1lim"), given = act.args && act.args.phase1 && act.args.phase1.limits !== undefined && act.args.phase1.limits !== null;
  if (given) adSet("p1lim", p1.limits);
  else { delete lim.dataset.touched; lim.value = SIM_DEF.p1lim; }
  adSet("arlMode", mode);
  if (mode === "estimated" && typeof p1LimDefault === "function") p1LimDefault();
  syncForm();
}

// 点运行，等结果区换成新的内容（页面报错时照原文交回）
async function simRun(btn, msg, out) {
  const box = $(out), before = box.firstChild;
  await adClickWait(btn, { msg, done: () => !!box.firstChild && box.firstChild !== before });
  if (box.scrollIntoView) box.scrollIntoView({ block: "start" });
}

const simWantShared = (p) => ({ process: p.process, charts: p.charts, target_arl0: p.target_arl0, seed: p.seed });

Object.assign(AI_DRIVERS, {
  // 单条路径演示：“生成数据并画控制图”（覆盖 pagedrive.js 里只接了单变量基本图的旧写法）
  async run_path_demo(act) {
    const p = act.params;
    await simOpen();
    simFillShared(act, p.charts);
    adSet("length", simDef(p.length, SIM_DEF.length));
    let req;
    try {   // 和页面 runPath 的写法一样
      const f = faultBase(true); f.delta = numReq("delta");
      req = { ...base(true), fault: f, length: numReq("length") };
    } catch (e) { throw adErr(e.message); }
    simCheck({ ...simWantShared(p), fault: p.fault, length: p.length }, req);
    adMark("runPath");
    const before = lastPath;
    await $("runPath").onclick();
    if ($("pathMsg").classList.contains("err")) throw adErr($("pathMsg").textContent);
    if (lastPath === before) throw adErr(adT("页面没有算出新结果", "The page produced no new result"));
    const out = $("pathOut"); if (out && out.scrollIntoView) out.scrollIntoView({ block: "start" });
  },

  // 蒙特卡洛 ARL 比较（参数“已知”）
  async run_arl_study(act) {
    const p = act.params;
    const prec = Object.keys(SIM_SIZES).find(k => SIM_SIZES[k].every((v, i) => adNum(v, [p.n_cal, p.n_val, p.n_oc][i])));
    if (!prec) throw adErr(adT("页面上的“精度”没有这组重复次数", "The page's precision setting has no such repetition counts"), true);
    await simOpen();
    simFillShared(act, p.charts);
    simFillArl(act, "known", prec);
    let req;
    try {   // 和页面 runArl 的写法一样
      const f = faultBase(true); f.deltas = simSplit("deltas");
      const [n_cal, n_val, n_oc] = SIM_SIZES[$("precision").value];
      req = { ...base(true), fault: f, n_cal, n_val, n_oc, steady: $("arlSteady").value, ml_reps: numReq("mlReps") };
    } catch (e) { throw adErr(e.message); }
    simCheck({ ...simWantShared(p), fault: p.fault, n_cal: p.n_cal, n_val: p.n_val, n_oc: p.n_oc, steady: p.steady, ml_reps: p.ml_reps }, req);
    await simRun("runArl", "arlMsg", "arlOut");
  },

  // 估计参数下的 ARL（参数选“估计参数（第一阶段样本）”，点“运行蒙特卡洛”）
  async arl_estimated(act) {
    const p = act.params;
    await simOpen();
    simFillShared(act, p.charts);
    simFillArl(act, "estimated", p.precision || SIM_DEF.precision);
    let req;
    try {
      const f = faultBase(true); f.deltas = simSplit("deltas");
      req = { ...base(true), fault: f, precision: $("precision").value, phase1: phase1Req() };
    } catch (e) { throw adErr(e.message); }
    simCheck({ ...simWantShared(p), fault: p.fault, precision: p.precision, phase1: p.phase1 }, req);
    await simRun("runArl", "arlMsg", "arlOut");
  },

  // 第一阶段样本量建议（估计参数模式下的按钮；页面对“4. 控制图”里的每张图各算一次，这里只放要算的那一张）
  async phase1_size(act) {
    const p = act.params;
    await simOpen();
    simFillShared(act, [p.chart]);
    simFillArl(act, "estimated", p.precision || SIM_DEF.precision);
    let req;
    try {   // 和页面 runP1Size 的写法一样
      const b = base(true);
      req = { process: b.process, chart: b.charts[0], target_arl0: b.target_arl0, seed: b.seed, phase1: phase1Req(),
              criterion: $("p1crit").value, level: numReq("p1level"), precision: $("precision").value === "fast" ? "fast" : "std" };
    } catch (e) { throw adErr(e.message); }
    simCheck({ process: p.process, chart: p.chart, target_arl0: p.target_arl0, seed: p.seed, phase1: p.phase1,
               criterion: p.criterion, level: p.level, precision: p.precision }, req);
    await simRun("runP1Size", "arlMsg", "arlOut");
  },

  // 可变抽样间隔 / 可变样本量（VSI / VSS）一块，点“计算 ATS / AATS”
  async vsi_study(act) {
    const p = act.params;
    await simOpen();
    adSet("vsiChart", simDef(p.chart, SIM_DEF.vsiChart));
    adSet("vsiLam", simDef(p.lam, SIM_DEF.vsiLam));
    adSet("vsiW", simDef(p.w, SIM_DEF.vsiW));
    adSet("vsiTarget", simDef(p.target_arl0, SIM_DEF.vsiTarget));
    adSet("vsiN0", simDef(p.n0, SIM_DEF.vsiN0)); adSet("vsiN1", simDef(p.n1, SIM_DEF.vsiN1)); adSet("vsiN2", simDef(p.n2, SIM_DEF.vsiN2));
    adSet("vsiD2", simDef(p.d2, SIM_DEF.vsiD2)); adSet("vsiD1", simDef(p.d1, SIM_DEF.vsiD1));
    adSet("vsiMatch", p.match === false ? "0" : "1");
    adSet("vsiDeltas", simList(p.deltas || SIM_DEF.vsiDeltas));
    adSet("vsiSim", simDef(p.n_sim, SIM_DEF.vsiSim));
    adSet("seed", simDef(p.seed, SIM_DEF.seed));         // VSI 用页面左侧“随机种子”框
    let req;
    try {   // 和页面 runVsi 的写法一样
      req = { chart: $("vsiChart").value, lam: numReq("vsiLam"), w: numReq("vsiW"), target_arl0: numReq("vsiTarget"),
              n0: numReq("vsiN0"), n1: numReq("vsiN1"), n2: numReq("vsiN2"), d1: numReq("vsiD1"), d2: numReq("vsiD2"),
              match: $("vsiMatch").value === "1", deltas: simSplit("vsiDeltas"), n_sim: numReq("vsiSim"), seed: numReq("seed") };
    } catch (e) { throw adErr(e.message); }
    simCheck({ chart: p.chart, lam: p.lam, w: p.w, target_arl0: p.target_arl0, n0: p.n0, n1: p.n1, n2: p.n2, d1: p.d1, d2: p.d2,
               match: p.match, deltas: p.deltas, n_sim: p.n_sim, seed: p.seed }, req);
    await simRun("runVsi", "vsiMsg", "vsiOut");
  },
});
