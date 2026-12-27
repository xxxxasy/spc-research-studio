"use strict";
// 神经网络结构编辑器（方法设计 → 神经网络结构）
// 层从左到右排成一行：点一个层可以改参数、左右移动、删除、从它连一条残差连接；形状和参数个数随改随算
// （服务器 /api/nn/validate）；“建议”按规则给出改进意见；“训练”在第一阶段数据上训练网络、按目标 ARL₀
// 校准控制限，画损失曲线和监控图；结构可导出为 draw.io、PowerPoint、SVG / PNG / PDF、PyTorch 和 numpy 代码。
// 结构保存在浏览器里（spcNNArch.v1），保存项目时经 PROJECT_HOOKS.nnarch 一起存取。
// 中文界面文字都经 T()（即 tr）翻译，英文在 i18n.js 末尾的词典里。

const NN_KEY = "spcNNArch.v1";
// 建页时写中文原文，由 i18n.js 的自动翻译处理（切换语言时两个方向都能还原）；之后随数据重画的文字直接用 tr 翻译
let NN_STATIC = false;
const T = (s) => (NN_STATIC || typeof tr !== "function" ? s : tr(s));
const nnLang = () => (typeof LANG !== "undefined" && LANG === "en" ? "en" : "zh");
const NN_TYPES = [["dense", "全连接层"], ["activation", "激活函数"], ["dropout", "随机失活（Dropout）"], ["batchnorm", "批归一化"],
  ["conv1d", "一维卷积"], ["lstm", "LSTM 循环层"], ["flatten", "摊平"]];
const NN_TYPE_NAME = Object.fromEntries(NN_TYPES);
const NN_DEFAULTS = { dense: { units: 16 }, activation: { fn: "relu" }, dropout: { rate: 0.1 }, batchnorm: {},
  conv1d: { filters: 8, kernel: 3, padding: "same" }, lstm: { units: 16, return_sequences: false }, flatten: {} };
const NN_ACTS = ["relu", "tanh", "sigmoid", "gelu"];

const NN = {
  arch: null, p: 1, style: "blocks3d:", info: null, sel: null, resFrom: null, undo: [], redo: [], templates: [], seq: 0, timer: null,
  ck: null,   // 画布交互（canvaskit.js）：点阵、缩放、小地图、框选多层后 Delete、⌘/Ctrl+Z 撤销 / ⌘/Ctrl+Shift+Z 重做
  result: null, resultArch: null, busy: false,
};
const nnClone = (o) => JSON.parse(JSON.stringify(o));
const nnFallbackArch = () => ({ version: 1, task: "autoencoder", window: 8, residuals: [], layers: [
  { id: "L1", type: "flatten" }, { id: "L2", type: "dense", units: 16 }, { id: "L3", type: "activation", fn: "tanh" },
  { id: "L4", type: "dense", units: 4 }, { id: "L5", type: "activation", fn: "tanh" },
  { id: "L6", type: "dense", units: 16 }, { id: "L7", type: "activation", fn: "tanh" }] });

// ================================================================ 保存 / 读取
function nnSave() { lsSet(NN_KEY, { arch: NN.arch, p: NN.p, style: NN.style }); }
function nnLoadSaved() {
  const s = lsGet(NN_KEY, null);
  if (s && s.arch && Array.isArray(s.arch.layers)) {
    NN.arch = s.arch; NN.p = Math.max(1, Math.min(20, +s.p || 1));
    if (NN_STYLES.includes(s.style)) NN.style = s.style;
    return true;
  }
  return false;
}
// 结构（或变量个数）改了：已有的训练结果是改之前那个结构的，立刻标旧并重画结果上方的说明（不再等切换语言才出现）
function nnStructChanged() {
  if (!NN.result) return;
  if (typeof ResultState !== "undefined") ResultState.stale("nn");
  try { nnRenderResult(); } catch (e) { /* 页面还没建好 */ }
  if (typeof ResultState !== "undefined") ResultState.refresh("nn");
}
function nnSetArch(arch, { push = true, keepSel = false } = {}) {
  if (push && NN.arch) { NN.undo.push(JSON.stringify(NN.arch)); if (NN.undo.length > 40) NN.undo.shift(); NN.redo = []; }
  NN.arch = arch;
  if (!keepSel) NN.sel = null;
  NN.resFrom = null;
  nnSave();
  nnSyncToolbar();
  nnValidateSoon(0);
  nnStructChanged();
}
function nnUndo() {
  if (!NN.undo.length) return;
  if (NN.arch) NN.redo.push(JSON.stringify(NN.arch));
  NN.arch = JSON.parse(NN.undo.pop()); NN.sel = null; NN.resFrom = null;
  nnSave(); nnSyncToolbar(); nnValidateSoon(0); nnStructChanged();
}
function nnRedo() {
  if (!NN.redo.length) return;
  if (NN.arch) { NN.undo.push(JSON.stringify(NN.arch)); if (NN.undo.length > 40) NN.undo.shift(); }
  NN.arch = JSON.parse(NN.redo.pop()); NN.sel = null; NN.resFrom = null;
  nnSave(); nnSyncToolbar(); nnValidateSoon(0); nnStructChanged();
}
// 一次删掉几层（框选后按 Delete）；输入、自动输出层不能删
function nnDeleteMany(ids) {
  const gone = new Set(ids), a = nnClone(NN.arch);
  const before = a.layers.length;
  a.layers = a.layers.filter(l => !gone.has(l.id));
  if (a.layers.length === before) return;
  nnSetArch(nnFixResiduals(a));
}

// ================================================================ 服务器检查（形状、参数、建议、排版）
function nnValidateSoon(ms = 250) {
  clearTimeout(NN.timer);
  NN.timer = setTimeout(nnValidate, ms);
}
async function nnValidate() {
  const id = ++NN.seq;
  const tp = nnTrainParams(true);
  try {
    const r = await post("/api/nn/validate", { arch: NN.arch, p: NN.p, lang: nnLang(), style: NN.style, n_train: nnTrainRows(),
      epochs: tp.epochs, batch: tp.batch });
    if (id !== NN.seq) return;
    NN.info = r; NN.err = null;
    // 服务器整理过的结构（补上了编号、默认值）
    NN.arch = r.arch; nnSave();
  } catch (e) {
    if (id !== NN.seq) return;
    NN.err = e.message;
  }
  nnRender();
}
function nnTrainRows() {
  if (nnVal("nnSource") === "dataset") {
    const ds = typeof DATASETS !== "undefined" ? DATASETS.find(d => d.id === nnVal("nnDs")) : null;
    const ph1 = numIn("nnPhase1", ds ? Math.floor(ds.rows / 2) : 300);
    return Math.max(20, Math.round(ph1 * numIn("nnFrac", 0.7)));
  }
  return numIn("nnNTrain", 600);
}
const nnVal = (id) => { const e = $(id); return e ? e.value : ""; };

// ================================================================ 编辑操作
function nnNewId() {
  const used = new Set(NN.arch.layers.map(l => l.id));
  let k = NN.arch.layers.length + 1;
  NN.arch.layers.forEach(l => { const m = /^L(\d+)$/.exec(l.id); if (m) k = Math.max(k, +m[1] + 1); });
  while (used.has("L" + k)) k++;
  return "L" + k;
}
const nnIdx = (id) => NN.arch.layers.findIndex(l => l.id === id);
// 残差连接只能从前面连到后面；移动、删除层以后不再成立的连接去掉
function nnFixResiduals(a) {
  const order = { input: 0 }; a.layers.forEach((l, k) => { order[l.id] = k + 1; });
  a.residuals = (a.residuals || []).filter(r => r.from in order && r.to in order && order[r.from] < order[r.to]);
  return a;
}
function nnAddLayer(type) {
  const a = nnClone(NN.arch);
  if (a.layers.length >= 24) { nnMsg(T("层数已到上限（24 层）。"), "err"); return; }
  const L = { id: nnNewId(), type, ...nnClone(NN_DEFAULTS[type] || {}) };
  const at = NN.sel && nnIdx(NN.sel) >= 0 ? nnIdx(NN.sel) + 1 : (NN.sel === "input" ? 0 : a.layers.length);
  a.layers.splice(at, 0, L);
  nnSetArch(nnFixResiduals(a));
  NN.sel = L.id;
}
function nnMove(id, d) {
  const a = nnClone(NN.arch), i = a.layers.findIndex(l => l.id === id), j = i + d;
  if (i < 0 || j < 0 || j >= a.layers.length) return;
  [a.layers[i], a.layers[j]] = [a.layers[j], a.layers[i]];
  const before = (a.residuals || []).length;
  nnFixResiduals(a);
  nnSetArch(a, { keepSel: true });
  if (a.residuals.length < before) nnMsg(T("移动后有残差连接变成从后往前，已去掉。"), "");
}
function nnDelete(id) {
  const a = nnClone(NN.arch);
  a.layers = a.layers.filter(l => l.id !== id);
  nnSetArch(nnFixResiduals(a));
}
function nnSetField(id, key, v) {
  const a = nnClone(NN.arch), L = a.layers.find(l => l.id === id);
  if (!L) return;
  L[key] = v;
  nnSetArch(a, { keepSel: true });
}
function nnAddResidual(from, to) {
  const a = nnClone(NN.arch);
  const order = { input: 0 }; a.layers.forEach((l, k) => { order[l.id] = k + 1; });
  if (!(from in order) || !(to in order) || order[from] >= order[to]) { nnMsg(T("残差连接要从前面的层连到后面的层。"), "err"); return; }
  if (a.residuals.some(r => r.from === from && r.to === to)) { nnMsg(T("这条残差连接已经有了。"), "err"); return; }
  if (a.residuals.length >= 16) { nnMsg(T("残差连接已到上限（16 条）。"), "err"); return; }
  a.residuals.push({ from, to });
  nnSetArch(a, { keepSel: true });
  nnMsg(nnFill(T("已加残差连接：{a} → {b}（两端形状必须相同，否则下方会提示）"), { a: from, b: to }), "ok");
}
function nnDelResidual(k) {
  const a = nnClone(NN.arch); a.residuals.splice(k, 1);
  nnSetArch(a);
}
const nnFill = (t, v) => t.replace(/\{(\w+)\}/g, (m, k) => (k in v ? String(v[k]) : m));
function nnMsg(text, cls) { const m = $("nnMsg"); if (m) { m.className = "msg" + (cls ? " " + cls : ""); m.textContent = text; } }

// ================================================================ 结构图（服务器排版 → SVG；导出用同一份排版）
let nnSvgCount = 0;
const NN_STYLES = ["blocks3d", "nodes", "flat"];
// 残差连接在 NN.arch.residuals 里的序号；src 为 null 时取第一条加到 dst 的（点 ⊕ 时用）
function nnResIndex(src, dst) {
  if (!NN.arch) return -1;
  return NN.arch.residuals.findIndex(r => (src === null || r.from === src) && r.to === dst);
}
// 画布交互（canvaskit.js，没加载时跳过）：点阵背景、缩放按钮、小地图、框选多层后按 Delete 删除、撤销 / 重做快捷键。
// 层的位置由服务器按顺序排版，不能自由拖动，所以没有吸附网格。
function nnKit(diag) {
  const CK = typeof window !== "undefined" ? window.CanvasKit : null;
  if (!diag || !CK || typeof CK.attach !== "function") return null;
  if (!NN.ck || NN.ck.host !== diag) {
    const layerIds = () => new Set(((NN.arch && NN.arch.layers) || []).map(l => l.id));
    NN.ck = CK.attach(diag, {
      svg: () => diag.querySelector("svg.nn-svg"),
      viewport: true, maxHeight: 560, minHeight: 160, attr: "data-id",
      bg: (svg) => [...svg.children].find(c => c.tagName && c.tagName.toLowerCase() === "rect") || null,
      isBackground: (t) => !(t && t.closest && t.closest("[data-id],[data-res]")),
      nodes: () => {
        const L = NN.info && NN.info.layout; if (!L) return [];
        return (L.blocks || []).map(b => { const h = b.hit || [b.x, b.y, b.w, b.h]; return { id: b.id, x: h[0], y: h[1], w: h[2], h: h[3] }; });
      },
      canSelect: () => !NN.resFrom,
      select: (ids) => { const ok = ids.filter(id => layerIds().has(id) || id === "input"); NN.sel = ok.length === 1 ? ok[0] : null; NN.resFrom = null; nnRender(); },
      current: () => (NN.sel && layerIds().has(NN.sel) ? [NN.sel] : []),
      remove: (ids) => { const ok = ids.filter(id => layerIds().has(id)); if (ok.length) nnDeleteMany(ok); },
      undo: nnUndo, redo: nnRedo,
      active: () => !!(document.getElementById("nnBox") && document.getElementById("nnBox").offsetParent !== null),
      scope: () => document.getElementById("nnBox"),
    });
  }
  NN.ck.apply();
  return NN.ck;
}
// 画法见 nnarch_draw.js（NNDraw）：立体块 / 神经元 / 扁平块；数学用 MathText 排成真正的上下标
function nnBuildSvg(L, live, svg) {
  svg = svg || svgEl("svg", {});
  svg.setAttribute("viewBox", `0 0 ${L.width} ${L.height}`);
  svg.setAttribute("width", L.width); svg.setAttribute("height", L.height);
  svg.setAttribute("role", "img"); svg.setAttribute("data-nofs", "1");
  svg.setAttribute("class", "nn-svg"); svg.setAttribute("font-family", L.font);
  svg.innerHTML = NNDraw.markup(L, { live, sel: NN.sel, resFrom: NN.resFrom, resIndex: nnResIndex, uid: "nnd" + (++nnSvgCount) });
  NNDraw.typeset(svg);
  return svg;
}
function nnDiagramClick(ev) {
  const t = ev.target;
  const r = t.closest && t.closest("[data-res]"), b = t.closest && t.closest("[data-id]");
  if (r && +r.dataset.res >= 0 && !NN.resFrom) { NN.sel = "res:" + r.dataset.res; nnRender(); return; }
  if (!b) return;
  const id = b.dataset.id;
  if (NN.resFrom) {
    if (id === NN.resFrom) { NN.resFrom = null; nnMsg(T("已取消连残差。"), ""); nnRender(); return; }
    if (id === "head" || id === "stat") { nnMsg(T("残差连接只能连到网络里的层（不能连到自动输出层）。"), "err"); return; }
    const from = NN.resFrom; NN.resFrom = null;
    nnAddResidual(from, id);
    return;
  }
  NN.sel = id; nnRender();
}
function nnSetStyle(st) {
  if (!NN_STYLES.includes(st) || st === NN.style) return;
  NN.style = st; nnSave(); nnSyncStyleBtns(); nnValidateSoon(0);
}
function nnSyncStyleBtns() {
  document.querySelectorAll("#nnStyleSw button").forEach(b => {
    const on = b.dataset.style === NN.style;
    b.classList.toggle("on", on); b.setAttribute("aria-pressed", on ? "true" : "false");
  });
}

// ================================================================ 页面
function nnStyle() {
  if ($("nn-style")) return;
  const s = el("style", { id: "nn-style" });
  s.textContent = `
#nnBox .nn-bar{display:flex;flex-wrap:wrap;gap:8px 14px;align-items:center;margin:4px 0 8px}
#nnBox .nn-bar label{display:flex;gap:5px;align-items:center;margin:0}
#nnBox .nn-bar input[type=number]{width:96px}
#nnBox .nn-diag{overflow-x:auto;background:var(--surface);padding:2px 0}
#nnBox .nn-diag svg{display:block;max-width:100%;height:auto;margin:0 auto}
#nnBox .nn-sw{display:inline-flex;gap:0;margin-right:6px}
#nnBox .nn-sw button{border-radius:0;margin:0}
#nnBox .nn-sw button:first-child{border-radius:0 0 0 6px}
#nnBox .nn-sw button:last-child{border-radius:0 6px 6px 0}
#nnBox .nn-sw button.on{background:var(--dark);color:var(--text-on-accent);border-color:var(--dark)}
#nnBox .nn-cap{margin:4px 2px 2px;color:var(--muted);font-size:12.5px;line-height:1.5}
#nnBox .nn-sum{display:flex;flex-wrap:wrap;gap:6px 18px;margin:8px 0 4px;color:var(--muted)}
#nnBox .nn-sum b{color:var(--ink)}
#nnBox .nn-insp{border:1px solid var(--line);border-radius:0;padding:10px 12px;margin-top:10px;background:var(--surface-subtle)}
#nnBox .nn-insp h4{margin:0 0 6px}
#nnBox .nn-insp .row{display:flex;flex-wrap:wrap;gap:8px 14px;align-items:center;margin:6px 0}
#nnBox .nn-insp .row label{display:flex;gap:5px;align-items:center;margin:0}
#nnBox .nn-insp input[type=number]{width:96px}
#nnBox .nn-list{margin:6px 0 0 0;padding-left:18px}
#nnBox .nn-list li{margin:3px 0}
#nnBox .nn-tip-warn{color:var(--bad)}
#nnBox .nn-tip-ok{color:var(--good)}
#nnBox .nn-err{color:var(--bad);margin:6px 0}
#nnBox .nn-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(210px,1fr));gap:6px 14px}
#nnBox .nn-grid label{display:flex;justify-content:space-between;gap:6px;align-items:center;margin:0}
#nnBox .nn-grid input,#nnBox .nn-grid select{width:110px}
#nnBox .nn-btns{display:flex;flex-wrap:wrap;gap:6px;margin:8px 0}
#nnBox table td.left,#nnBox table th.left{text-align:left}
`;
  document.head.append(s);
}
function nnPanel(title, key) {
  const box = el("div", { class: "panel" });
  box.append(el("h3", {}, T(title)));
  if (typeof makeCollapsible === "function") makeCollapsible(box, { key });
  return box;
}
function nnField(label, inp, tip) {
  const l = el("label", tip ? { title: T(tip) } : {}); l.append(el("span", {}, T(label)), inp); return l;
}
function nnNum(id, value, attrs = {}) { return el("input", { id, type: "number", value, ...attrs }); }
// 工具栏里的整数框：合法时返回整数并清掉红字；不合法时在框旁写明有效范围、返回 null
function nnIntIn(inp, lo, hi, name) {
  const raw = String(inp.value ?? "").trim(), v = Number(raw);
  const old = inp.parentNode && inp.parentNode.querySelector ? inp.parentNode.querySelector(":scope > .rs-fielderr[data-nn]") : null;
  if (old) old.remove();
  inp.classList.remove("rs-badfield"); inp.removeAttribute("aria-invalid");
  if (raw !== "" && Number.isInteger(v) && v >= lo && v <= hi) return v;
  const text = nnFill(T("{name}须为 {lo}–{hi} 之间的整数"), { name, lo, hi });
  inp.classList.add("rs-badfield"); inp.setAttribute("aria-invalid", "true");
  const n = el("div", { class: "rs-fielderr", role: "alert", "data-nn": "1" }, text);
  inp.insertAdjacentElement("afterend", n);
  nnMsg(text, "err");
  return null;
}
function nnSelect(id, opts, value) {
  const s = el("select", id ? { id } : {});
  opts.forEach(([v, t]) => s.append(el("option", { value: v }, T(t))));
  if (value !== undefined) s.value = value;
  return s;
}

function nnBuildPage() {
  const root = $("nnBox"); if (!root) return;
  nnStyle();
  root.innerHTML = "";
  NN_STATIC = true;
  try { nnBuildParts(root); } finally { NN_STATIC = false; }
  nnSyncSource();
  nnSyncToolbar();
}
function nnBuildParts(root) {
  // ---------- 网络结构
  const pA = nnPanel("网络结构", "nnArch");
  pA.append(el("p", { class: "hint" }, T("层从左到右依次处理数据：点图中的一层可以改参数、移动、删除或从它连一条残差连接；最后一层后面会自动接一个输出层（自编码器还原输入窗口，一步预测输出下一时刻的各变量）。")));
  const bar = el("div", { class: "nn-bar" });
  const tpl = el("select", { id: "nnTpl" });
  const tplBtn = el("button", { class: "btn-small" }, T("载入模板"));
  tplBtn.onclick = () => {
    const t = NN.templates.find(x => x.key === tpl.value);
    if (t) { nnSetArch(nnClone(t.arch)); nnMsg(T("已载入模板：") + t.name, "ok"); }
  };
  const task = nnSelect("nnTask", [["autoencoder", "自编码器（重构误差）"], ["predictor", "一步预测（预测残差）"]]);
  task.onchange = () => { const a = nnClone(NN.arch); a.task = task.value; nnSetArch(a, { keepSel: true }); };
  const win = nnNum("nnWin", 8, { min: 1, max: 64, step: 1 });
  // 空着、不是整数或超出范围：贴着框报错、不改结构（以前填 0 或 100 会被悄悄改成 1 或 64）
  win.onchange = () => {
    const v = nnIntIn(win, 1, 64, T("窗口长度")); if (v === null) return;
    const a = nnClone(NN.arch); a.window = v; nnSetArch(a, { keepSel: true });
  };
  const pIn = nnNum("nnP", 1, { min: 1, max: 20, step: 1 });
  pIn.onchange = () => {
    const v = nnIntIn(pIn, 1, 20, T("变量个数")); if (v === null) return;
    NN.p = v; nnSave(); nnSyncDim(); nnValidateSoon(0); nnStructChanged();
  };
  const addSel = nnSelect(null, NN_TYPES, "dense");
  const addBtn = el("button", { class: "btn-small" }, T("添加层"));
  addBtn.title = T("加在选中的层后面；没有选中时加在最后");
  addBtn.onclick = () => nnAddLayer(addSel.value);
  const undo = el("button", { class: "btn-small", id: "nnUndoBtn" }, T("撤销"));
  undo.onclick = nnUndo;
  const redo = el("button", { class: "btn-small", id: "nnRedoBtn" }, T("重做"));
  redo.onclick = nnRedo;
  bar.append(nnField("模板", tpl), tplBtn, nnField("任务", task), nnField("时间窗口", win, "网络每次看最近多少个时刻"),
    nnField("变量个数", pIn, "每个时刻观测几个变量（用数据集训练时自动等于所选列数）"), addSel, addBtn, undo, redo);
  pA.append(bar);
  // 结构图：.figure 外框（标题栏里是画法切换和“导出 ▾”菜单），图下方是 HTML 说明（不放进图里）
  const fig = el("div", { class: "figure nn-fig" }), fh = el("div", { class: "ftitle" }), fb = el("span", { class: "fbtns" });
  const sw = el("span", { class: "nn-sw", id: "nnStyleSw", role: "group", title: T("结构图的画法") });
  [["blocks3d", "立体块", "每层一块立体板：高度随维数、厚度随通道数变化"], ["nodes", "神经元", "每层一列神经元和层间连线（多的用省略号，个数写在下面）"],
   ["flat", "扁平块", "紧凑的扁平方块"]].forEach(([v, t, tip]) => {
    const b = el("button", { type: "button", class: "btn-small", "data-style": v, title: T(tip) }, T(t));
    b.onclick = () => nnSetStyle(v); sw.append(b);
  });
  fb.append(sw);
  NN.expSvg = svgEl("svg", { viewBox: "0 0 10 10", "data-nofs": "1" });
  if (typeof FigStyle !== "undefined" && FigStyle && typeof FigStyle.exportMenu === "function") fb.append(FigStyle.exportMenu(NN.expSvg, "nn_architecture"));
  fh.append(el("span", {}, T("网络结构图")), fb);
  fig.append(fh, el("div", { class: "nn-diag", id: "nnDiag" }), el("p", { class: "nn-cap", id: "nnCap" }));
  pA.append(fig);
  pA.append(el("div", { class: "nn-sum", id: "nnSum" }));
  pA.append(el("div", { id: "nnErrs" }));
  pA.append(el("div", { class: "msg", id: "nnMsg" }));
  pA.append(el("div", { class: "nn-insp", id: "nnInsp" }));
  root.append(pA);

  // ---------- 每层在做什么
  const pL = nnPanel("每层在做什么", "nnLayers");
  pL.append(el("div", { id: "nnLayerTable" }));
  root.append(pL);

  // ---------- 建议
  const pT = nnPanel("建议", "nnTips");
  pT.append(el("p", { class: "hint" }, T("按经验规则检查当前结构（参数和训练样本是否相称、有没有瓶颈、深网络是否有归一化或残差等），只是提示，不强制。")));
  pT.append(el("ul", { class: "nn-list", id: "nnTipList" }));
  root.append(pT);

  // ---------- 训练与监控
  const pR = nnPanel("训练与监控", "nnTrain");
  pR.append(el("p", { class: "hint" }, T("在第一阶段（在控）数据上训练网络，统计量 = 重构误差或预测残差的标准化平方和的平均（在控时约为 1），再按目标 ARL₀ 校准控制限。模拟数据用蒙特卡洛校准，数据集用第一阶段留出部分的平稳自助法校准。")));
  const src = nnSelect("nnSource", [["simulate", "模拟过程"], ["dataset", "数据集"]], "simulate");
  src.onchange = () => { nnSyncSource(); nnValidateSoon(); };
  pR.append(el("div", { class: "nn-bar" }));
  pR.lastChild.append(nnField("训练数据", src));
  // 模拟过程
  const simBox = el("div", { id: "nnSimBox", class: "nn-grid" });
  const model = nnSelect("nnModel", [["iid", "独立（iid）"], ["ar1", "AR(1) 自相关"]], "ar1");
  const ftype = nnSelect("nnFault", [["mean_shift", "均值偏移"], ["variance_scale", "方差放大"], ["drift", "渐进漂移"], ["none", "无故障"]], "mean_shift");
  simBox.append(nnField("过程模型", model), nnField("自相关 φ", nnNum("nnPhi", 0.5, { step: 0.05, min: -0.99, max: 0.99 })),
    nnField("变量间相关 ρ", nnNum("nnCorr", 0.5, { step: 0.05, min: -0.99, max: 0.99 }), "多个变量时两两相关系数（等相关）"),
    nnField("训练样本 N", nnNum("nnNTrain", 600, { step: 50, min: 50, max: 5000 }), "第一阶段在控观测个数"),
    nnField("故障类型", ftype), nnField("偏移大小 δ", nnNum("nnDelta", 2, { step: 0.25 }), "以标准差为单位；方差放大时是标准差倍数"),
    nnField("故障开始 τ", nnNum("nnTau", 101, { step: 1, min: 1 })), nnField("演示路径长度", nnNum("nnLen", 300, { step: 50, min: 50, max: 5000 })));
  pR.append(simBox);
  // 数据集
  const dsBox = el("div", { id: "nnDsBox", class: "nn-grid hidden" });
  const dsSel = el("select", { id: "nnDs" }), cols = el("select", { id: "nnCols", multiple: "multiple", size: 4 });
  dsBox.append(nnField("数据集", dsSel), nnField("监控的列（可多选）", cols),
    nnField("第一阶段行数", nnNum("nnPhase1", "", { step: 10, min: 20, placeholder: T("默认一半") }), "前这么多行当作在控数据"),
    nnField("其中用于训练", nnNum("nnFrac", 0.7, { step: 0.05, min: 0.3, max: 0.9 }), "第一阶段里前这一比例训练网络，其余留作校准控制限"));
  pR.append(dsBox);
  // 训练设置
  pR.append(el("h4", {}, T("训练设置")));
  const tBox = el("div", { class: "nn-grid" });
  tBox.append(nnField("最多训练轮数", nnNum("nnEpochs", 60, { step: 10, min: 1 })), nnField("学习率", nnNum("nnLr", 0.003, { step: 0.001, min: 0 }), "Adam 的步长"),
    nnField("小批量大小", nnNum("nnBatch", 64, { step: 8, min: 4 })), nnField("早停耐心", nnNum("nnPatience", 10, { step: 1, min: 1 }), "验证损失连续这么多轮不下降就停止"),
    nnField("权重衰减", nnNum("nnWd", 0.0001, { step: 0.0001, min: 0 }), "L2 正则"),
    nnField("EWMA 平滑 λ", nnNum("nnSmooth", 1, { step: 0.05, min: 0.01, max: 1 }), "1 = 不平滑；小于 1 时对统计量做 EWMA，对小偏移更敏感"),
    nnField("目标 ARL₀", nnNum("nnTarget", "", { step: 10, min: 10, max: 2000, placeholder: T("默认：单变量 370，多变量 200") }), "留空时按变量个数取默认值"), nnField("随机种子", nnNum("nnSeed", 1, { step: 1, min: 0 })),
    nnField("精度档", nnSelect("nnBudget", [["fast", "快速估计（粗估，400 次运行）"], ["std", "标准（3000 次运行）"]], "std")));
  ["nnEpochs", "nnBatch", "nnNTrain", "nnPhase1", "nnFrac"].forEach(id => { const e = tBox.querySelector("#" + id) || simBox.querySelector("#" + id) || dsBox.querySelector("#" + id); if (e) e.addEventListener("change", () => nnValidateSoon()); });
  pR.append(tBox);
  const trainBtn = el("button", { id: "nnTrainBtn" }, T("训练并校准"));
  trainBtn.onclick = nnTrain;
  pR.append(el("div", { class: "nn-btns" })); pR.lastChild.append(trainBtn);
  pR.append(el("div", { class: "msg", id: "nnTrainMsg" }));
  pR.append(el("div", { id: "nnResult", class: "scroll" }));
  root.append(pR);

  // ---------- 导出
  const pE = nnPanel("导出", "nnExport");
  pE.append(el("p", { class: "hint" }, T("结构图可导出为 draw.io（可继续编辑）、PowerPoint（原生形状）、SVG / PNG / PDF；代码可导出为 PyTorch（需要自己装 torch）或本软件的 numpy 脚本（可直接复现训练和校准）。")));
  const eb = el("div", { class: "nn-btns" });
  [["drawio", "draw.io"], ["pptx", "PowerPoint"], ["svg", "SVG"], ["png", "PNG"], ["pdf", "PDF"],
   ["pytorch", "PyTorch 代码"], ["numpy", "numpy 代码"], ["json", "结构 JSON"]].forEach(([f, t]) => {
    const b = el("button", { class: "btn-small" }, T(t)); b.onclick = () => nnExport(f, b); eb.append(b);
  });
  const imp = el("input", { type: "file", accept: ".json,application/json", class: "hidden" });
  imp.onchange = async () => {
    const f = imp.files && imp.files[0]; imp.value = "";
    if (!f) return;
    try {
      const a = nnParseArchFile(await f.text());
      await post("/api/nn/validate", { arch: a, p: NN.p });
      nnSetArch(a); nnMsg(T("已导入结构。"), "ok");
    } catch (e) { nnMsg(T("导入失败：") + e.message, "err"); }
  };
  const ib = el("button", { class: "btn-small" }, T("导入结构 JSON…")); ib.onclick = () => imp.click();
  eb.append(ib, imp);
  pE.append(eb, el("div", { class: "msg", id: "nnExpMsg" }));
  root.append(pE);

  // 数据集选择
  if (typeof datasetSelect === "function") datasetSelect(dsSel, (ds) => {
    if (typeof columnSelect === "function") columnSelect(cols, ds, { multiple: true, role: "measure" });
    // 自动勾选只挑“测量”角色的列（不勾序号、时间、编号列）；没有合适的列就不勾，让用户自己选
    if (ds && ![...cols.selectedOptions].length) {
      const o = [...cols.options].find(x => ["measure", "count"].includes(typeof colRole === "function" ? colRole(ds, x.value) : "measure"));
      if (o) o.selected = true;
    }
    nnSyncDim(); nnValidateSoon();
  });
  cols.addEventListener("change", () => { nnSyncDim(); nnValidateSoon(); });
  $("nnDiag").addEventListener("click", nnDiagramClick);
}
function nnSyncSource() {
  const ds = nnVal("nnSource") === "dataset";
  $("nnSimBox").classList.toggle("hidden", ds);
  $("nnDsBox").classList.toggle("hidden", !ds);
  nnSyncDim();
}
// 用数据集训练时，变量个数 = 所选列数
function nnSyncDim() {
  if (nnVal("nnSource") !== "dataset") return;
  const n = [...$("nnCols").selectedOptions].length;
  if (n && n !== NN.p) { NN.p = Math.min(20, n); nnSave(); nnSyncToolbar(); nnValidateSoon(); }
}
function nnSyncToolbar() {
  if (!$("nnTask") || !NN.arch) return;
  $("nnTask").value = NN.arch.task; $("nnWin").value = NN.arch.window; $("nnP").value = NN.p;
  $("nnUndoBtn").disabled = !NN.undo.length;
  if ($("nnRedoBtn")) $("nnRedoBtn").disabled = !NN.redo.length;
  const tpl = $("nnTpl");
  if (tpl.options.length !== NN.templates.length || NN.tplLang !== nnLang()) {
    NN.tplLang = nnLang();
    tpl.innerHTML = "";
    NN.templates.forEach(t => tpl.append(el("option", { value: t.key, title: t.desc }, t.name)));
  }
}

// ---------------------------------------------------------------- 画面刷新
function nnRender() {
  if (!$("nnDiag")) return;
  const I = NN.info;
  const diag = $("nnDiag"); diag.innerHTML = "";
  if (I && I.layout) {
    diag.append(nnBuildSvg(I.layout, true));
    nnKit(diag);
    if (NN.expSvg) nnBuildSvg(I.layout, false, NN.expSvg);   // “导出 ▾”菜单用的干净版本（没有选中框和层编号）
  }
  const cap = $("nnCap");
  if (cap) {
    const txt = I && I.layout ? I.layout.caption || "" : "";
    if (typeof MathText !== "undefined" && MathText) MathText.render(cap, txt); else cap.textContent = txt;
  }
  nnSyncStyleBtns();
  const sum = $("nnSum"); sum.innerHTML = "";
  if (I) {
    const item = (k, v) => { const s = el("span"); s.append(T(k) + (nnLang() === "en" ? ": " : "："), el("b", {}, v)); sum.append(s); };
    item("输入", nnShape(I.input_shape)); item("输出", nnShape(I.output_shape));
    item("参数个数", Number(I.total_params).toLocaleString()); item("每个窗口的乘加次数", Number(I.macs).toLocaleString());
    item("训练窗口", Number(I.n_windows).toLocaleString());
    if (I.est_seconds !== null && I.est_seconds !== undefined) item("预计训练时间", I.est_seconds < 1 ? "< 1 s" : `≈ ${I.est_seconds.toFixed(1)} s`);
  }
  const errs = $("nnErrs"); errs.innerHTML = "";
  if (NN.err) errs.append(el("div", { class: "nn-err" }, NN.err));
  if (I) {
    I.errors.forEach(e => errs.append(el("div", { class: "nn-err" }, "✗ " + e)));
    I.warnings.forEach(w => errs.append(el("div", { class: "hint" }, "! " + w)));
  }
  $("nnTrainBtn").disabled = NN.busy || !I || !I.ok;
  nnRenderInspector();
  nnRenderLayerTable();
  nnRenderTips();
  nnSyncToolbar();
}
const nnShape = (s) => (Array.isArray(s) ? "(" + s.join(", ") + ")" : "?");
function nnRenderLayerTable() {
  const box = $("nnLayerTable"); if (!box) return; box.innerHTML = "";
  const I = NN.info; if (!I) return;
  const rows = [[T("输入"), "—", "—", nnShape(I.input_shape), 0, I.input_explain || ""]];
  I.layers.forEach(r => rows.push([r.id, T(NN_TYPE_NAME[r.type] || r.type), nnShape(r.in_shape), nnShape(r.out_shape), r.params,
    r.explain + (r.residual_from && r.residual_from.length ? "  " + nnFill(T("（加上来自 {ids} 的残差）"), { ids: r.residual_from.join(", ") }) : "")]));
  if (I.head) rows.push([T("输出层"), T("自动"), nnShape(I.head.in_shape), nnShape(I.head.out_shape), I.head.params, I.head.explain || ""]);
  // “作用”是长句：这一列换行；整张表包在横向滚动框里，不把页面撑宽
  const sc = el("div", { class: "scroll" });
  sc.append(table([T("层"), T("类型"), T("输入形状"), T("输出形状"), T("参数"), T("作用")], rows, { left: 2, wrap: [5] }));
  box.append(sc);
  const t = box.querySelector("table"); if (t) t.querySelectorAll("tr").forEach(tr => { const c = tr.lastChild; if (c) c.classList.add("left"); });
}
function nnRenderTips() {
  const ul = $("nnTipList"); if (!ul) return; ul.innerHTML = "";
  ((NN.info && NN.info.tips) || []).forEach(t => ul.append(el("li", { class: "nn-tip-" + t.level }, t.text)));
}
function nnRenderInspector() {
  const box = $("nnInsp"); if (!box) return; box.innerHTML = "";
  const I = NN.info;
  if (NN.resFrom) {
    box.append(el("h4", {}, T("连残差连接")));
    box.append(el("p", {}, nnFill(T("起点：{a}。现在点后面要加到的那一层（两端输出形状必须相同）。"), { a: NN.resFrom })));
    const c = el("button", { class: "btn-small" }, T("取消")); c.onclick = () => { NN.resFrom = null; nnRender(); };
    box.append(c); return;
  }
  if (!NN.sel || !I) { box.append(el("p", { class: "hint" }, T("点上面结构图里的一层查看和修改它；点红色弧线或 ⊕ 可以选中残差连接。"))); return; }
  if (NN.sel.startsWith("res:")) {
    const k = +NN.sel.slice(4), r = NN.arch.residuals[k];
    if (!r) { NN.sel = null; return nnRenderInspector(); }
    box.append(el("h4", {}, T("残差连接") + `  ${r.from} → ${r.to}`));
    box.append(el("p", {}, nnFill(T("把 {a} 的输出直接加到 {b} 的输出上（He et al., 2016）：梯度可以绕过中间的层，深网络更好训练；中间的层只需学“改动量”。"), { a: r.from, b: r.to })));
    const d = el("button", { class: "btn-small" }, T("删除这条连接")); d.onclick = () => nnDelResidual(k);
    box.append(d); return;
  }
  if (NN.sel === "input" || NN.sel === "head" || NN.sel === "stat") {
    const b = I.layout && I.layout.blocks.find(x => x.id === NN.sel);
    box.append(el("h4", {}, b ? b.lines[0] : NN.sel));
    box.append(el("p", {}, b ? b.explain : ""));
    if (NN.sel === "input") {
      const rs = el("button", { class: "btn-small" }, T("从输入连残差…")); rs.onclick = () => { NN.resFrom = "input"; nnRender(); };
      box.append(rs);
    }
    return;
  }
  const L = NN.arch.layers.find(l => l.id === NN.sel), info = I.layers.find(l => l.id === NN.sel);
  if (!L) { NN.sel = null; return nnRenderInspector(); }
  box.append(el("h4", {}, `${L.id} · ${T(NN_TYPE_NAME[L.type] || L.type)}`));
  if (info) {
    box.append(el("p", {}, info.explain));
    box.append(el("p", { class: "hint" }, T("输入形状") + " " + nnShape(info.in_shape) + " → " + T("输出形状") + " " + nnShape(info.out_shape)
      + " · " + T("参数") + " " + Number(info.params).toLocaleString()));
  }
  const row = el("div", { class: "row" });
  const num = (key, label, attrs, cast = (v) => Math.round(+v)) => {
    const i = el("input", { type: "number", value: L[key], ...attrs });
    i.onchange = () => { const v = cast(i.value); if (Number.isFinite(v)) nnSetField(L.id, key, v); };
    row.append(nnField(label, i));
  };
  if (L.type === "dense") num("units", "神经元个数", { min: 1, max: 256, step: 1 });
  if (L.type === "lstm") {
    num("units", "隐状态维数", { min: 1, max: 64, step: 1 });
    const c = el("input", { type: "checkbox", style: "width:auto" }); c.checked = !!L.return_sequences;
    c.onchange = () => nnSetField(L.id, "return_sequences", c.checked);
    row.append(nnField("输出整个序列", c, "勾选：每个时刻都输出隐状态（后面可接卷积或另一个 LSTM）；不勾：只输出最后时刻"));
  }
  if (L.type === "activation") {
    const s = el("select"); NN_ACTS.forEach(a => s.append(el("option", { value: a }, a))); s.value = L.fn;
    s.onchange = () => nnSetField(L.id, "fn", s.value);
    row.append(nnField("函数", s));
  }
  if (L.type === "dropout") num("rate", "失活比例", { min: 0, max: 0.9, step: 0.05 }, (v) => +v);
  if (L.type === "conv1d") {
    num("filters", "卷积核个数", { min: 1, max: 64, step: 1 });
    num("kernel", "卷积核宽度", { min: 1, max: 15, step: 1 });
    const s = el("select"); [["same", "same（长度不变）"], ["valid", "valid（不补零）"]].forEach(([v, t]) => s.append(el("option", { value: v }, T(t))));
    s.value = L.padding; s.onchange = () => nnSetField(L.id, "padding", s.value);
    row.append(nnField("边界", s));
  }
  if (row.children.length) box.append(row);
  const acts = el("div", { class: "nn-btns" });
  const k = nnIdx(L.id);
  const mk = (t, fn, dis, tip) => { const b = el("button", { class: "btn-small" }, T(t)); b.onclick = fn; b.disabled = !!dis; if (tip) b.title = T(tip); acts.append(b); };
  mk("← 左移", () => nnMove(L.id, -1), k <= 0);
  mk("右移 →", () => nnMove(L.id, 1), k >= NN.arch.layers.length - 1);
  mk("从这里连残差…", () => { NN.resFrom = L.id; nnMsg(T("点后面要加到的那一层；再点一次这一层取消。"), ""); nnRender(); }, false,
    "把这一层的输出加到后面某一层的输出上");
  mk("删除这一层", () => nnDelete(L.id));
  box.append(acts);
  const rel = NN.arch.residuals.map((r, i) => [r, i]).filter(([r]) => r.from === L.id || r.to === L.id);
  if (rel.length) {
    const ul = el("ul", { class: "nn-list" });
    rel.forEach(([r, i]) => {
      const li = el("li", {}, T("残差连接") + ` ${r.from} → ${r.to} `);
      const d = el("button", { class: "btn-small" }, T("删除")); d.onclick = () => nnDelResidual(i);
      li.append(d); ul.append(li);
    });
    box.append(ul);
  }
}

// ================================================================ 训练
function nnTrainParams(soft) {
  // 训练、导出时：填了读不成数字（“1e”）报错贴框，不再悄悄用默认值（g2-06）；soft：实时检查结构时只取能读的值
  const n = (id, d) => (soft ? (numBad($(id)) ? d : numIn(id, d)) : numOpt(id, d));
  return { epochs: n("nnEpochs", 60), lr: n("nnLr", 0.003), batch: n("nnBatch", 64), patience: n("nnPatience", 10),
    weight_decay: n("nnWd", 1e-4), n_train: n("nnNTrain", 600), smooth: n("nnSmooth", 1), seed: n("nnSeed", 1) };
}
// 结果上方“本结果：”的前半段：网络结构（模板名或“自定义结构”、层数、窗口）和训练数据来源（g2 H065）；
// 数据集的列、第一阶段、模拟过程和故障由 resultstate.js 按请求补上
function nnResultHead() {
  const a = NN.arch || {};
  const same = (x) => { try { return JSON.stringify(x) === JSON.stringify(a); } catch (e) { return false; } };
  const tpl = (NN.templates || []).find(t => same(t.arch));
  const n = Array.isArray(a.layers) ? a.layers.length : 0;
  const struct = (tpl ? tpl.name : T("自定义结构")) + nnFill(T("（{n} 层，窗口 {w}）"), { n, w: a.window });
  if (nnVal("nnSource") !== "dataset") return struct + " · " + T("训练数据：模拟过程");
  const s = $("nnDs"), o = s && s.selectedOptions && s.selectedOptions[0];
  const nm = o ? o.textContent.replace(/[（(]\d+\s*行[）)]$/, "").replace(/\(\d+ rows\)$/, "").trim() : nnVal("nnDs");
  return struct + " · " + T("训练数据：") + nm;
}
function nnTrainRequest() {
  const req = { arch: NN.arch, lang: nnLang(), source: nnVal("nnSource"), train: nnTrainParams(), budget: nnVal("nnBudget") };
  const tgt = numOpt("nnTarget", undefined); if (tgt !== undefined) req.target_arl0 = tgt;   // 留空：后端按维数取默认（单变量 370、多变量 200）
  if (req.source === "dataset") {
    req.dataset = nnVal("nnDs");
    req.columns = [...$("nnCols").selectedOptions].map(o => o.value);
    const ph1 = numOpt("nnPhase1", undefined); if (ph1 !== undefined) req.phase1 = ph1;
    req.train_frac = numOpt("nnFrac", 0.7);
  } else {
    // 空框不再当成 0：φ、ρ、δ 空着就报“请填写 xx”（框藏着、这次用不到时不检查）
    req.process = { model: nnVal("nnModel"), phi: numReq("nnPhi"), noise: "normal", dim: NN.p, corr: numReq("nnCorr"), corr_type: "equi", shift_dir: "first" };
    const ft = nnVal("nnFault");
    req.fault = ft === "none" ? { type: "none" } : { type: ft, delta: numReq("nnDelta"), tau: numOpt("nnTau", 101) };
    req.length = numOpt("nnLen", 300);
  }
  return req;
}
async function nnTrain() {
  const btn = $("nnTrainBtn"), msg = $("nnTrainMsg");
  if (NN.busy) return;
  if (nnVal("nnSource") === "dataset" && typeof needData === "function"
    && needData("nnDs", btn, msg, T("还没有数据：先到“数据”页导入一份，或把训练数据改成“模拟过程”。"))) { btn.disabled = !NN.info || !NN.info.ok; return; }
  let req;
  try { req = nnTrainRequest(); } catch (e) { fail(btn, msg, e); btn.disabled = !NN.info || !NN.info.ok; return; }
  if (req.source === "dataset" && (!req.dataset || !req.columns.length)) {
    const e = new Error(T("请先选择数据集和要监控的列。")); e.field = !req.dataset ? "nnDs" : "nnCols";
    fail(btn, msg, e); btn.disabled = !NN.info || !NN.info.ok; return;
  }
  NN.busy = true;
  const est = NN.info && NN.info.est_seconds;
  busy(btn, msg, T("正在训练网络并校准控制限…") + (est ? " " + nnFill(T("（训练约 {s} 秒，校准另需一些时间）"), { s: Math.max(1, Math.round(est)) }) : ""));
  try {
    // 标准档校准可能要一分钟左右：走后台任务，有进度、能取消
    const r = await (typeof runJob === "function" ? runJob("nn_train", "/api/nn/train", req, msg) : post("/api/nn/train", req));
    NN.result = r; NN.resultArch = JSON.stringify(NN.arch);
    msg.className = "msg ok"; msg.textContent = T("完成。");
    nnRenderResult();
    if (typeof ResultState !== "undefined") ResultState.done("nn");   // 新结果画好了：去掉“旧结果”标记
  } catch (e) { fail(btn, msg, e); }
  NN.busy = false; btn.disabled = !NN.info || !NN.info.ok;
}
function nnLossPlot(tr_) {
  const W = 760, H = 212, L = 52, R = 110, Tp = 12, B = 40;
  const a = tr_.loss.filter(Number.isFinite), b = (tr_.val_loss || []).filter(Number.isFinite);
  const all = a.concat(b); if (!all.length) return null;
  const n = Math.max(tr_.loss.length, (tr_.val_loss || []).length);
  let lo = Math.min(...all), hi = Math.max(...all); if (hi === lo) { hi += 0.5; lo -= 0.5; }
  const pad = (hi - lo) * 0.06; lo = Math.max(0, lo - pad); hi += pad;
  const X = i => L + (W - L - R) * (n <= 1 ? 0 : i / (n - 1)), Y = v => Tp + (H - Tp - B) * (1 - (v - lo) / (hi - lo));
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img" });
  svg.append(svgEl("rect", { x: L, y: Tp, width: W - L - R, height: H - Tp - B, fill: "#fff", stroke: "#dfe5e0" }));
  roundTicks(lo, hi, 4).forEach(([v, s]) => {
    svg.append(svgEl("line", { x1: L, x2: W - R, y1: Y(v), y2: Y(v), stroke: "#eef2ef" }));
    const t = svgEl("text", { x: L - 5, y: Y(v) + 4, "text-anchor": "end" }); t.textContent = s; svg.append(t);
  });
  [1, Math.round(n / 2), n].forEach(i => { if (i < 1) return; const t = svgEl("text", { x: X(i - 1), y: H - B + 16, "text-anchor": "middle" }); t.textContent = i; svg.append(t); });
  const xl = svgEl("text", { x: (L + W - R) / 2, y: H - 5, "text-anchor": "middle" }); xl.textContent = T("训练轮数"); svg.append(xl);
  if (tr_.best_epoch >= 1 && tr_.best_epoch <= n) {
    svg.append(svgEl("line", { x1: X(tr_.best_epoch - 1), x2: X(tr_.best_epoch - 1), y1: Tp, y2: H - B, stroke: "var(--orange)", "stroke-dasharray": "4 3" }));
    const late = tr_.best_epoch > 0.6 * n;   // 最好的一轮靠右时标签放虚线左边，不和图例叠在一起
    const t = svgEl("text", { x: X(tr_.best_epoch - 1) + (late ? -5 : 4), y: Tp + 12, "text-anchor": late ? "end" : "start", class: "lbl", fill: "var(--orange)" }); t.textContent = nnFill(T("最好：第 {k} 轮"), { k: tr_.best_epoch }); svg.append(t);
  }
  const line = (vals, col, name, k) => {
    const pts = vals.map((v, i) => Number.isFinite(v) ? `${X(i).toFixed(1)},${Y(v).toFixed(1)}` : null).filter(Boolean);
    if (!pts.length) return;
    svg.append(svgEl("polyline", { points: pts.join(" "), fill: "none", stroke: col, "stroke-width": 1.6 }));
    svg.append(svgEl("line", { x1: W - R + 10, x2: W - R + 30, y1: Tp + 14 + 18 * k, y2: Tp + 14 + 18 * k, stroke: col, "stroke-width": 2 }));
    const t = svgEl("text", { x: W - R + 34, y: Tp + 18 + 18 * k }); t.textContent = name; svg.append(t);
  };
  line(tr_.loss, color(0), T("训练损失"), 0);
  if (b.length) line(tr_.val_loss, color(1), T("验证损失"), 1);
  return svg;
}
function nnRenderResult() {
  const box = $("nnResult"); if (!box) return; box.innerHTML = "";
  const r = NN.result; if (!r) return;
  if (NN.resultArch !== JSON.stringify(NN.arch)) box.append(el("p", { class: "hint" }, T("（结构在训练后改过：下面是改之前那个结构的结果，重新训练可更新。）")));
  const I = r.interpretation || {};
  if (I.headline) box.append(el("p", { class: "nn-headline" }, I.headline));
  const t = r.train, c = r.calibration, p = r.path;
  // 先图后字：监控图和损失曲线放在结论下面，解读和数值表在后
  const mon = linePlot(p.stat, { h: p.h, tau: p.tau || undefined, markers: p.alarms || [], color: color(0), height: 200 }), lp = nnLossPlot(t);
  box.append(figure(r.source === "dataset" ? T("监控图（虚线左边是第一阶段）") : T("监控图（演示路径）"), mon));
  if (lp) box.append(figure(T("损失曲线（标准化数据上的均方误差）"), lp));
  const fl = el("ul", { class: "nn-list" }); (I.findings || []).filter(f => f !== I.headline).forEach(f => fl.append(el("li", {}, f)));
  if (fl.children.length) { box.append(el("h4", {}, T("结果解读"))); box.append(fl); }
  if ((I.cautions || []).length) {
    const cl = el("ul", { class: "nn-list" }); I.cautions.forEach(f => cl.append(el("li", { class: "hint" }, f)));
    box.append(el("h4", {}, T("注意"))); box.append(cl);
  }
  const rows = [[T("参数个数"), Number(t.n_params).toLocaleString()], [T("训练 / 验证窗口"), `${t.n_train} / ${t.n_val}`],
    [T("训练轮数（最好的一轮）"), `${t.epochs_run}（${t.best_epoch}）`], [T("用时"), `${fmt(t.seconds, 2)} s`],
    [T("训练集上统计量的均值"), fmt(t.train_stat_mean, 3)],
    [T("控制限 h"), fmt(c.h, 4)], [T("目标 ARL₀"), fmt(c.target, 0)],
    [T("验证 ARL₀（± 标准误）"), `${fmt(c.arl0, 1)} ± ${fmt(c.arl0_se, 1)}${c.rough ? T("（粗估）") : ""}`]];
  if (r.oc) rows.push([T("失控 ARL₁（± 标准误）"), `${fmt(r.oc.arl1, 2)} ± ${fmt(r.oc.se, 2)}`]);
  if (p.first_alarm) rows.push([T("首次报警（检测延迟）"), `${p.first_alarm}（${p.delay}）`]);
  if (r.source === "dataset" && p.holdout_alarm_rate !== null) rows.push([T("第一阶段留出部分报警率"), (100 * p.holdout_alarm_rate).toFixed(2) + "%"]);
  box.append(table([T("项目"), T("数值")], rows));
  if (c.note) box.append(el("p", { class: "hint" }, c.note));
  if (p.contributions && p.contributions.length) {
    box.append(el("h4", {}, T("首次报警时各变量的贡献")));
    box.append(table([T("变量"), T("占比")], p.contributions.map(d => [d.var, (100 * d.share).toFixed(1) + "%"])));
  }
  const acts = el("div", { class: "nn-btns" });
  const toSim = el("button", { class: "btn-small" }, T("送到模拟页比较"));
  toSim.title = T("在“单条路径与 ARL”页加一行这个网络控制图，可和 EWMA、MEWMA 等放在一起比较 ARL");
  toSim.onclick = () => nnToSim(r.chart_spec);
  const cp = el("button", { class: "btn-small" }, T("复制控制图设置"));
  cp.onclick = async () => {
    try { await navigator.clipboard.writeText(JSON.stringify(r.chart_spec)); nnMsgTo("nnTrainMsg", T("已复制。"), "ok"); }
    catch (e) { nnMsgTo("nnTrainMsg", T("浏览器不允许复制。"), "err"); }
  };
  acts.append(toSim, cp);
  box.append(acts);
}
function nnMsgTo(id, text, cls) { const m = $(id); if (m) { m.className = "msg " + (cls || ""); m.textContent = text; } }
async function nnToSim(spec) {
  if (typeof chartRow !== "function" || !$("charts")) { nnMsgTo("nnTrainMsg", T("找不到“单条路径与 ARL”页。"), "err"); return; }
  try {
    if (typeof METHODS !== "undefined" && !METHODS.some(m => m.key === "nn_custom")) METHODS = (await getJSON("/api/methods")).methods;
  } catch (e) { /* 下拉框里没有时照样加一行，用户可自己选 */ }
  goPage("sim");
  if ($("dim") && +$("dim").value !== NN.p) { $("dim").value = NN.p; $("dim").dispatchEvent(new Event("change", { bubbles: true })); }
  if (nnVal("nnSource") === "simulate" && $("model")) {
    $("model").value = nnVal("nnModel"); if ($("phi")) $("phi").value = nnVal("nnPhi");
    if ($("corr") && NN.p > 1) $("corr").value = nnVal("nnCorr");
    $("model").dispatchEvent(new Event("change", { bubbles: true }));
  }
  chartRow(nnClone(spec));
  const rows = $("charts").children; if (rows.length && rows[rows.length - 1].sync) rows[rows.length - 1].sync();
}

// ================================================================ 导出
// 返回保存结果（见 common.js saveFile），导出提示按结果写
function nnDownload(blob, name) {
  if (typeof saveFile === "function") return saveFile(blob, name, { notice: false });
  if (typeof downloadBlob === "function") return downloadBlob(blob, name, { notice: false });
  const url = URL.createObjectURL(blob);
  const a = el("a", { href: url, download: name }); document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
  return Promise.resolve({ ok: true, mode: "browser", name });
}
function nnB64Blob(b64, mime) { const s = atob(b64), a = new Uint8Array(s.length); for (let i = 0; i < s.length; i++) a[i] = s.charCodeAt(i); return new Blob([a], { type: mime }); }
async function nnExport(fmtName, btn) {
  const msg = $("nnExpMsg");
  const old = btn.textContent; btn.disabled = true; btn.textContent = "…";
  try {
    const stem = "nn_" + NN.arch.task;
    let saved = null;
    if (fmtName === "json") {
      saved = await nnDownload(new Blob([JSON.stringify({ arch: NN.arch, p: NN.p }, null, 2)], { type: "application/json" }), stem + "_architecture.json");
    } else if (fmtName === "drawio" || fmtName === "pptx") {
      const r = await post("/api/nn/export", { arch: NN.arch, p: NN.p, lang: nnLang(), style: NN.style, format: fmtName });
      saved = await nnDownload(nnB64Blob(r.base64, r.mime), r.filename);
    } else if (fmtName === "pytorch" || fmtName === "numpy") {
      const same = NN.result && NN.resultArch === JSON.stringify(NN.arch);
      const r = await post("/api/nn/export", { arch: NN.arch, p: NN.p, lang: nnLang(), format: fmtName, train: nnTrainParams(),
        h: same ? NN.result.calibration.h : null });
      saved = await nnDownload(new Blob([r.text], { type: "text/x-python" }), r.filename);
    } else {
      const r = await post("/api/nn/export", { arch: NN.arch, p: NN.p, lang: nnLang(), style: NN.style, format: "layout" });
      const svg = nnBuildSvg(r.layout, false);
      const hold = el("div", { style: "position:fixed;left:-100000px;top:0;width:10px;height:10px;overflow:hidden", "aria-hidden": "true" });
      hold.append(svg); document.body.append(hold);
      try {
        if (fmtName === "svg" && typeof downloadSVG === "function") saved = await downloadSVG(svg, stem, { notice: false });
        else if (typeof FigStyle !== "undefined" && FigStyle && typeof FigStyle.download === "function") saved = await FigStyle.download(svg, stem, fmtName, { notice: false });
        else if (typeof exportFigure === "function") await exportFigure(svg, stem, fmtName, null);
        else saved = await nnDownload(new Blob([new XMLSerializer().serializeToString(svg)], { type: "image/svg+xml" }), stem + ".svg");
      } finally { hold.remove(); }
    }
    // 按保存结果写：取消了就说取消了，没存成就说没存成（不再一律写“已导出”）
    if (saved && typeof saveResultText === "function") { msg.className = "msg" + (saved.ok ? " ok" : saved.cancelled ? "" : " err"); msg.textContent = saveResultText(saved); }
    else { msg.className = "msg ok"; msg.textContent = T("已导出。"); }
  } catch (e) { msg.className = "msg err"; msg.textContent = T("导出失败：") + e.message; }
  btn.disabled = false; btn.textContent = old;
}

// ================================================================ 对外接口（项目文件）
function getNNArchState() {
  if (!NN.arch) return null;
  const out = { arch: nnClone(NN.arch), p: NN.p, style: NN.style };
  if (NN.result && NN.resultArch === JSON.stringify(NN.arch)) {
    out.chart_spec = NN.result.chart_spec;
    out.calibration = { h: NN.result.calibration.h, target: NN.result.calibration.target, arl0: NN.result.calibration.arl0 };
  }
  return out;
}
function setNNArchState(s) {
  if (!s || typeof s !== "object" || !s.arch || !Array.isArray(s.arch.layers)) return false;
  NN.p = Math.max(1, Math.min(20, +s.p || 1));
  if (NN_STYLES.includes(s.style)) NN.style = s.style;
  if (!NN.started) { NN.arch = nnClone(s.arch); nnSave(); return true; }   // 页面还没打开：存起来，打开时再画
  nnSetArch(nnClone(s.arch), { push: !!NN.arch });
  return true;
}
function nnInstallProjectHook() {
  if (typeof PROJECT_HOOKS === "undefined" || PROJECT_HOOKS.nnarch) return;
  PROJECT_HOOKS.nnarch = { save: () => getNNArchState(), load: (s) => setTimeout(() => setNNArchState(s), 0) };
}

// ================================================================ 启动
async function nnInit() {
  if (!$("nnBox") || NN.started) return;
  NN.started = true;
  try { NN.templates = (await post("/api/nn/templates", { lang: nnLang() })).templates || []; } catch (e) { NN.templates = []; }
  if (!nnLoadSaved()) NN.arch = NN.templates.length ? nnClone(NN.templates[0].arch) : nnFallbackArch();
  nnBuildPage();
  nnValidateSoon(0);
}
document.addEventListener("pageshown", (ev) => { if (ev.detail && ev.detail.name === "nn") nnInit(); });
document.addEventListener("langchange", () => {
  if (!NN.started) return;
  // 固定文字由 i18n.js 自动翻译；模板名字、层说明、建议由服务器按语言给出：重新取一次再重画（训练结果的解读保持训练时的语言）
  post("/api/nn/templates", { lang: nnLang() }).then(j => { NN.templates = j.templates || []; }).catch(() => {}).finally(() => {
    NN.tplLang = null; nnSyncToolbar(); nnRenderResult(); nnValidateSoon(0);
  });
});
nnInstallProjectHook();
document.addEventListener("DOMContentLoaded", nnInstallProjectHook);   // report.js 在本文件之后加载
if (document.readyState !== "loading") setTimeout(() => { if ((location.hash || "").slice(1) === "nn") nnInit(); }, 0);

// 读导入的结构 JSON：解析不了、不是对象时给一句人话（以前直接显示浏览器的英文解析异常，如 “Expected property name …”）
function nnParseArchFile(text) {
  let j;
  try { j = JSON.parse(text); } catch (e) {
    throw new Error(T("文件不是有效的 JSON（可能不是本软件导出的结构文件，或者内容被改坏了）。请选用“结构 JSON”按钮导出的文件。"));
  }
  const a = j && typeof j === "object" && !Array.isArray(j) ? (j.arch && typeof j.arch === "object" ? j.arch : j) : null;
  if (!a) throw new Error(T("文件里没有网络结构。请选用“结构 JSON”按钮导出的文件。"));
  return a;
}
