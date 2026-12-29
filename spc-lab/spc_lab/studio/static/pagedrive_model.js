"use strict";
// AI 操作页面：因果数据集页、神经网络结构页怎么填、怎么点（服务器一侧的参数清单在 spc_lab/studio/page_specs/g_model.py）。
// 用 pagedrive.js 里的 adGo / adSet / adCheck / adClickWait 等；每个工具写成 AI_DRIVERS[工具名] = async (act) => {...}，
// 填不上时 throw adErr(原因, true)（改在后台算），页面报错时 throw adErr(页面上的报错)。
//
// 这两页改一个输入框就会自动重算（因果预览、网络结构检查）：填参数的过程中页面自己发出的那些请求不带动作编号
// （mdQuiet），填完以后再带着编号算一次，服务器取到的就是按全部参数算的这一次。

// 填参数期间页面自动发出的请求不带动作编号
async function mdQuiet(fn) {
  const tag = AI_DRIVE.tag;
  AI_DRIVE.tag = null;
  try { return await fn(); } finally { AI_DRIVE.tag = tag; }
}
async function mdUntil(ok, ms, what) {
  const t0 = Date.now();
  while (!ok()) {
    if (Date.now() - t0 > ms) throw adErr(what, true);
    await adWait(100);
  }
}
const mdScroll = (id) => { const n = $(id); if (n && n.scrollIntoView) n.scrollIntoView({ block: "start" }); };

// ---------------------------------------------------------------- 因果数据集页
async function mdCausalOpen() {
  adGo("causal");
  await mdUntil(() => typeof causalDrive !== "undefined" && causalDrive.ready() && $("causalSave"), 20000,
    adT("“因果数据集”页还没准备好（模板没有载入）", "The causal data page is not ready (templates did not load)"));
}
// 写方程、点“解析并画图”（解析出错时和用户自己点一样报页面上的错）
async function mdCausalParse(text) {
  adSet("causalText", text);
  await adClickWait("causalParse", { msg: "causalMsg", timeout: 60000 });
}
// 故障一栏一栏填：先删掉“再加一个故障”加出来的栏，第 1 栏填第一个故障（没有故障时根因选“不注入故障”、其余回到默认），
// 其余每个故障点一次“＋ 再加一个故障”再填
const MD_FAULT_DEFAULT = { root: "", type: "mean_shift", delta: 2, tau: 150, period: 50, prob: 0.05, mode: "propagate" };
function mdCausalFaults(f) {
  const list = !f ? [] : (Array.isArray(f) ? f : [f]);
  [...document.querySelectorAll("#causalMoreFaults [data-fault]")].forEach(b => {
    const d = $("causalDelFault" + b.dataset.fault); if (d) d.click(); else b.remove();
  });
  const one = (sfx, x) => {
    adSet("causalRoot" + sfx, x.root); adSet("causalFtype" + sfx, x.type);
    adSet("causalDelta" + sfx, x.delta); adSet("causalTau" + sfx, x.tau);
    adSet("causalPeriod" + sfx, x.period); adSet("causalProb" + sfx, x.prob); adSet("causalMode" + sfx, x.mode);
  };
  one("", list.length ? list[0] : MD_FAULT_DEFAULT);
  list.slice(1).forEach((x, i) => {
    $("causalAddFault").click();
    const boxes = [...document.querySelectorAll("#causalMoreFaults [data-fault]")];
    if (boxes.length !== i + 1) throw adErr(adT("页面上加不了这么多个故障", "The page cannot add that many faults"), true);
    one(boxes[boxes.length - 1].dataset.fault, x);
  });
}
function mdCausalCommon(p) {
  adSet("causalN", p.n); adSet("causalSeed", p.seed); adSet("causalBurn", p.burn_in);
  mdCausalFaults(p.fault);
}
// 对因果图的改动（和 AI 工具 causal_check 的 edits 同一套规则，见 ai_tools._apply_edits；服务器先按同样规则检查过、
// 页面发出请求后再核对一次）：在页面当前的图上改，再像在图上编辑那样提交
function mdApplyEdits(g, edits) {
  let nodes = g.nodes.map(n => Object.assign({}, n)), edges = g.edges.map(e => Object.assign({}, e));
  (edits || []).forEach(e => {
    const op = e.op, a = e.from, b = e.to, lag = Number(e.lag || 0);
    if (op === "add_edge" || op === "remove_edge" || op === "set_coef") {
      const same = edges.filter(x => x.from === a && x.to === b && Number(x.lag || 0) === lag);
      if (op === "remove_edge") { edges = edges.filter(x => !same.includes(x)); return; }
      if (same.length && same[0].nonlinear && op === "set_coef" && same[0].coef !== null && same[0].coef !== undefined) {
        same[0].coef = Number(e.coef); return;     // 既有线性项又有非线性项：只改线性部分的系数
      }
      edges = edges.filter(x => !same.includes(x)).concat([{ from: a, to: b, coef: Number(e.coef), lag }]);
    } else if (op === "add_variable") {
      nodes.push({ name: e.name, noise_sd: e.noise_sd === undefined ? 1.0 : e.noise_sd, noise: e.noise === undefined ? "normal" : e.noise });
    } else if (op === "remove_variable") {
      nodes = nodes.filter(n => n.name !== e.name);
      edges = edges.filter(x => x.from !== e.name && x.to !== e.name);
    } else if (op === "set_noise") {
      const n = nodes.find(x => x.name === e.name);
      if (n) ["noise_sd", "noise", "df"].forEach(k => { if (k in e) n[k] = e[k]; });
    } else throw adErr(adT(`不认识的改动 ${op}`, `Unknown edit ${op}`), true);
  });
  return { nodes, edges };
}
async function mdCausalCommit(nodes, edges) {
  try { await causalDrive.commit(nodes, edges); } catch (e) { throw adErr(e.message || String(e)); }
}

// ---------------------------------------------------------------- 神经网络结构页
async function mdNNOpen() {
  adGo("nn");
  await mdUntil(() => typeof NN !== "undefined" && NN.started && NN.arch && $("nnTrainBtn") && $("nnTpl"), 20000,
    adT("“神经网络结构”页还没准备好", "The neural network page is not ready"));
}
// 网络结构：给了 arch 就放上去（和“导入结构 JSON”一样），否则载入模板（和“载入模板”按钮一样）
function mdNNArch(p) {
  if (p.arch) { nnSetArch(nnClone(p.arch)); return; }
  const key = p.template || "mlp_ae";
  const t = (NN.templates || []).find(x => x.key === key);
  if (!t) throw adErr(adT(`页面上没有模板 ${key}`, `The page has no template ${key}`), true);
  if ([...$("nnTpl").options].some(o => o.value === key)) $("nnTpl").value = key;
  nnSetArch(nnClone(t.arch));
  nnMsg(T("已载入模板：") + t.name, "ok");
}
function mdMulti(id, values) {
  const s = $(id); if (!s) throw adErr(adT(`页面上找不到 ${id}`, `${id} is not on the page`), true);
  const opts = [...s.options].map(o => o.value);
  const miss = (values || []).filter(v => !opts.includes(v));
  if (miss.length) throw adErr(adT(`“${id}”里没有 ${miss.join("、")}`, `“${id}” has no ${miss.join(", ")}`), true);
  [...s.options].forEach(o => { o.selected = values.includes(o.value); });
  s.dispatchEvent(new Event("change", { bubbles: true }));
  adMark(s);
}

Object.assign(AI_DRIVERS, {
  // 因果数据集页：解析方程并画图 / 按改动更新因果图 / 按图生成方程
  async causal_check(act) {
    const p = act.params;
    await mdCausalOpen();
    if (p.nodes) {
      await mdCausalCommit(p.nodes, p.edges || []);
    } else if (p.edits) {
      await mdQuiet(() => mdCausalParse(p.text));
      const g = mdApplyEdits(causalDrive.graph(), p.edits);
      await mdCausalCommit(g.nodes, g.edges);
    } else {
      await mdQuiet(async () => adSet("causalText", p.text));
      await adClickWait("causalParse", { msg: "causalMsg", timeout: 60000 });
    }
    if ($("causalMsg").classList.contains("err")) throw adErr($("causalMsg").textContent);
    mdScroll("causalGraph");
  },

  // 因果数据集页：实时预览（右边的各变量序列和相关矩阵）
  async causal_preview(act) {
    const p = act.params;
    await mdCausalOpen();
    await mdQuiet(async () => { await mdCausalParse(p.text); mdCausalCommon(p); });
    await causalDrive.preview();
    const bad = $("causalWarn").querySelector(".msg.err");
    if (bad) throw adErr(bad.textContent);
    mdScroll("causalPreview");
  },

  // 因果数据集页：生成数据集
  async causal_simulate(act) {
    const p = act.params;
    await mdCausalOpen();
    await mdQuiet(async () => { await mdCausalParse(p.text); mdCausalCommon(p); adSet("causalName", p.name || ""); });
    const before = new Set((typeof DATASETS !== "undefined" ? DATASETS : []).map(d => d.id));
    await adClickWait("causalSave", { msg: "causalMsg", timeout: 10 * 60 * 1000 });
    const now = (typeof DATASETS !== "undefined" ? DATASETS : []).filter(d => !before.has(d.id));
    if (!now.length) throw adErr(adT("页面没有生成新的数据集", "No new dataset was generated"));
    mdScroll("causalMsg");
  },

  // 神经网络结构页：检查结构（形状、参数个数、错误和建议）
  async nn_check(act) {
    const p = act.params;
    await mdNNOpen();
    await mdQuiet(async () => {
      mdNNArch(p);
      adSet("nnSource", "simulate");      // 训练样本 N 一栏在“模拟过程”下面
      adSet("nnP", p.p);
      adSet("nnNTrain", p.n_train); adSet("nnEpochs", p.epochs); adSet("nnBatch", p.batch);
    });
    if (NN.p !== p.p) throw adErr(adT("变量个数没填上", "Could not set the number of variables"), true);
    clearTimeout(NN.timer);
    await nnValidate();
    if (NN.err) throw adErr(NN.err);
    mdScroll("nnDiag");
  },

  // 神经网络结构页：训练并校准
  async nn_train(act) {
    const p = act.params, pr = p.process || {}, f = p.fault || {}, t = p.train || {};
    const ds = p.source === "dataset";
    if (ds) {      // 先核对数据集和列（不对时不切页，直接说明）
      if (!p.dataset || !(p.columns || []).length)
        throw adErr(adT("请先选择数据集和要监控的列。", "Please choose a dataset and the columns to monitor."));
      adDataset(p.dataset, p.columns);
    }
    await mdNNOpen();
    if (NN.busy) throw adErr(adT("页面上正在训练另一个网络，等它算完再试", "The page is training another network; try again when it finishes"));
    await mdQuiet(async () => {
      mdNNArch(p);
      adSet("nnSource", p.source);
      if (ds) {
        adSet("nnDs", p.dataset);
        mdMulti("nnCols", p.columns);
        adSet("nnPhase1", p.phase1 ?? ""); adSet("nnFrac", p.train_frac);
      } else {
        adSet("nnP", pr.dim);
        // 这次用不到的框也回到页面默认（φ 0.5、ρ 0.5、δ 2、τ 101），不沿用上一次留下的值
        adSet("nnModel", pr.model); adSet("nnPhi", pr.phi ?? 0.5); adSet("nnCorr", pr.corr ?? 0.5);
        adSet("nnFault", f.type);
        adSet("nnDelta", f.delta ?? 2); adSet("nnTau", f.tau ?? 101);
        adSet("nnLen", p.length);
      }
      adSet("nnEpochs", t.epochs); adSet("nnLr", t.lr); adSet("nnBatch", t.batch); adSet("nnPatience", t.patience);
      adSet("nnWd", t.weight_decay); adSet("nnSmooth", t.smooth); adSet("nnNTrain", t.n_train); adSet("nnSeed", t.seed);
      adSet("nnTarget", p.target_arl0 ?? ""); adSet("nnBudget", p.budget);
    });
    // 按页面自己的读法（nnTrainRequest）读一遍核对
    let req;
    try { req = nnTrainRequest(); } catch (e) { throw adErr(e.message); }
    const want = { source: p.source, budget: p.budget, target_arl0: p.target_arl0 };
    if (ds) Object.assign(want, { dataset: p.dataset, phase1: p.phase1, train_frac: p.train_frac });
    else Object.assign(want, { length: p.length });
    adCheck(want, req);
    adCheck(t, req.train, adT("训练设置", "training settings"));
    if (!ds) adCheck({ model: pr.model, dim: pr.dim, phi: pr.model === "ar1" ? pr.phi : undefined, corr: pr.dim > 1 ? pr.corr : undefined },
      req.process, adT("过程", "process"));
    if (!ds) adCheck({ type: f.type, delta: f.type !== "none" ? f.delta : undefined, tau: f.type !== "none" ? f.tau : undefined },
      req.fault, adT("故障", "fault"));
    if (ds && JSON.stringify(req.columns) !== JSON.stringify(p.columns))
      throw adErr(adT("监控的列没选对：", "Could not select the columns: ") + JSON.stringify(req.columns), true);
    if ((p.target_arl0 === undefined || p.target_arl0 === null) && req.target_arl0 !== undefined)
      throw adErr(adT("目标 ARL₀ 没有留空", "Target ARL0 was not left empty"), true);
    const before = NN.result;
    await adClickWait("nnTrainBtn", { msg: "nnTrainMsg" });
    if (NN.result === before) throw adErr($("nnTrainMsg").textContent.trim() || adT("页面没有算出新结果", "The page produced no new result"));
    mdScroll("nnResult");
  },
});
