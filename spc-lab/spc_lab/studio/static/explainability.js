"use strict";
// 方法设计 → 可解释性设计（第 5 轮）
//   一、这个统计量能按变量分解吗？（/api/interpret/check）
//   二、贡献随时间的变化和报警点上的分解（/api/interpret/decompose）
//   三、设计上就可解释的模型：组 Lasso 稀疏输入自编码器、变量注意力预测器（/api/interpret/model）
// 每个结果都标明“精确”还是“近似”，以及分配规则带来的不唯一性。

let XPL_INITED = false, XPL_METHODS = [], XPL_CHECK = null;
const XPL_T = (s) => s;   // 文字保持中文，切换英文时由 i18n.js 在页面上统一翻译

const XPL_PRESETS = [
  ["T2", "Hotelling T²（当前观测）", "stat = mahal(x)"],
  ["MEWMA", "MEWMA（λ = 0.2）", "param lam = 0.2\nz = lam*x + (1-lam)*z_prev\nstat = mahal(z)"],
  ["SS", "白化后的平方和（逐变量 EWMA）", "param lam = 0.2\nz = lam*square(white(x)) + (1-lam)*z_prev\nstat = sum(z)"],
  ["MAX", "最大标准化偏离 max|wⱼ|", "stat = max(abs(white(x)))"],
];
const XPL_CLASS = {
  additive: ["精确可加", "ok"], quadratic: ["二次型（精确求和）", "ok"],
  approx_additive: ["近似可加", "warn"], general: ["不可直接相加", "warn"],
};
const XPL_PAL = ["#0072B2", "#E69F00", "#009E73", "#CC79A7", "#56B4E9", "#D55E00", "#F0E442", "#000000",
  "#999999", "#8C564B", "#17BECF", "#BCBD22", "#7F7F7F", "#E377C2", "#1F77B4", "#2CA02C", "#9467BD", "#FF7F0E", "#AEC7E8", "#98DF8A"];
const xplColor = (j) => (typeof FigStyle !== "undefined" && j < 7 ? FigStyle.color(j + 1) : XPL_PAL[j % XPL_PAL.length]);   // 前 7 个变量用当前图表样式的配色
// 小图（条形、热图）不拉满整行，字和旁边的图一样大
const xplSmall = (svg, w) => { svg.style.maxWidth = w + "px"; return svg; };

function xplStyle() {
  if (document.getElementById("xplStyle")) return;
  const s = el("style", { id: "xplStyle" });
  s.textContent = `
  .xpl-row{display:flex;flex-wrap:wrap;gap:10px 16px;align-items:flex-end;margin:6px 0}
  .xpl-row label{display:flex;flex-direction:column;font-size:12.5px;gap:3px;min-width:120px}
  .xpl-row input[type=number]{width:110px}
  .xpl-badge{display:inline-block;padding:2px 9px;border-radius:0;font-size:12px;font-weight:600;margin-right:6px}
  .xpl-badge.ok{background:var(--success-bg);color:var(--success-text)}.xpl-badge.warn{background:var(--warning-bg);color:var(--warning-text)}
  .xpl-tag{font-size:11px;padding:1px 6px;border-radius:0;margin-left:6px;border:1px solid currentColor}
  .xpl-tag.exact{color:var(--success-text)}.xpl-tag.approx{color:var(--warning-text)}
  .xpl-legend{display:flex;flex-wrap:wrap;gap:4px 12px;font-size:12px;margin:4px 0}
  .xpl-legend span::before{content:"";display:inline-block;width:10px;height:10px;margin-right:4px;border-radius:0;background:var(--sw)}
  .xpl-vars{display:flex;flex-wrap:wrap;gap:4px 10px;font-size:12.5px}
  .xpl-vars label{flex-direction:row;min-width:0;align-items:center;gap:3px}
  .xpl-out svg{width:100%;height:auto;display:block}
  .xpl-note{font-size:12.5px;color:var(--muted);margin:4px 0}
  .xpl-grid2{display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:12px}
  .xpl-hidden{display:none}`;
  document.head.append(s);
}

function xplField(label, input) { const l = el("label"); l.append(el("span", {}, label), input); return l; }
function xplNum(id, value, attrs = {}) { return el("input", { id, type: "number", value: String(value), ...attrs }); }
function xplSelect(id, opts, value) {
  const s = el("select", { id });
  opts.forEach(([v, t]) => { const o = el("option", { value: v }, t); if (v === value) o.selected = true; s.append(o); });
  return s;
}
const xplVal = (id) => { const e = $(id); return e ? e.value : ""; };
const xplNumVal = (id) => { const v = parseFloat(xplVal(id)); return Number.isFinite(v) ? v : undefined; };

// ---------------------------------------------------------------- 统计量来源
function xplDefinition() {
  const src = xplVal("xplSource");
  const dim = Math.round(xplNumVal("xplDim") ?? 4), corr = xplNumVal("xplCorr") ?? 0.5;
  if (src.startsWith("preset:")) {
    const p = XPL_PRESETS.find(x => x[0] === src.slice(7));
    return { kind: "formula", text: p[2], name: p[1], dim, corr, direction: "upper" };
  }
  if (src === "editor") {
    if (typeof methodDefinition !== "function" || !$("methodText")) throw new Error(XPL_T("请先打开“定义统计量 / 复现论文”页，写好统计量后再回来"));
    const d = methodDefinition();
    return { ...d, dim, corr };
  }
  if (src.startsWith("saved:")) return { method_id: src.slice(6), dim, corr };
  throw new Error(XPL_T("请选择一个统计量"));
}

async function xplLoadMethods() {
  try {
    const r = await post("/api/method/list", {});
    XPL_METHODS = (r.methods || []).filter(m => (m.dim || 1) >= 2);
  } catch (e) { XPL_METHODS = []; }
  const s = $("xplSource"); if (!s) return;
  const keep = s.value;
  s.innerHTML = "";
  const g1 = el("optgroup", { label: XPL_T("常见统计量") });
  XPL_PRESETS.forEach(([k, t]) => g1.append(el("option", { value: "preset:" + k }, t)));
  s.append(g1);
  const g2 = el("optgroup", { label: XPL_T("我的控制图库（多元）") });
  if (!XPL_METHODS.length) g2.append(el("option", { value: "", disabled: "disabled" }, XPL_T("还没有保存多元的自定义统计量")));
  XPL_METHODS.forEach(m => g2.append(el("option", { value: "saved:" + m.id }, `${m.name}（p = ${m.dim}）`)));
  s.append(g2);
  s.append(el("option", { value: "editor" }, XPL_T("“定义统计量”页编辑区里的统计量（未保存也可以）")));
  if ([...s.options].some(o => o.value === keep)) s.value = keep;
  xplSourceChanged();
}

function xplSourceChanged() {
  const src = xplVal("xplSource");
  const m = src.startsWith("saved:") ? XPL_METHODS.find(x => "saved:" + x.id === src) : null;
  if (m && $("xplDim")) $("xplDim").value = m.dim;
  const p = XPL_PRESETS.find(x => "preset:" + x[0] === src);
  const box = $("xplFormula");
  if (box) {
    box.innerHTML = "";
    const text = p ? p[2] : (m ? m.text : "");
    if (text) box.append(el("pre", { class: "xpl-note", style: "white-space:pre-wrap;margin:var(--sp-half) 0" }, text));
  }
  xplVarBoxes();
}

// ---------------------------------------------------------------- 一、检查
async function xplCheck() {
  const btn = $("xplCheckBtn"), msg = $("xplCheckMsg"), out = $("xplCheckOut");
  let body;
  try { body = xplDefinition(); } catch (e) { msg.className = "msg err"; msg.textContent = e.message; return; }
  busy(btn, msg, XPL_T("在模拟的在控和偏移路径上逐项检查……"));
  try {
    const r = await post("/api/interpret/check", body);
    btn.disabled = false; msg.textContent = "";
    XPL_CHECK = r;
    out.innerHTML = "";
    const [lab, cls] = XPL_CLASS[r.class] || [r.class, "warn"];
    const head = el("p");
    head.append(el("span", { class: "xpl-badge " + cls }, XPL_T(lab)),
      el("span", { class: "xpl-badge " + (r.memoryless ? "ok" : "warn") }, XPL_T(r.memoryless ? "只看当前观测" : "带记忆")),
      document.createTextNode(XPL_T(r.verdict)));
    out.append(head);
    const e = r.errors || {};
    const rel = (v) => v === null || v === undefined ? "—" : (v < 1e-6 ? "< 10⁻⁶" : (v < 0.01 ? v.toExponential(1) : v.toFixed(3)));
    out.append(table([XPL_T("检查"), XPL_T("相对误差"), XPL_T("含义")], [
      [XPL_T("可加：q(X) = Σⱼ q(X⁽ʲ⁾)"), rel(e.additive), XPL_T("每个变量单独的作用加起来是否等于统计量")],
      [XPL_T("齐次：q(2X) = 4q(X)"), rel(e.homogeneity), XPL_T("是否为二次型（之一）")],
      [XPL_T("平行四边形律"), rel(e.parallelogram), XPL_T("是否为二次型（之二）")],
      [XPL_T("无记忆"), rel(e.memoryless), XPL_T("统计量是否只取决于当前观测")],
    ], { left: 1 }));
    out.append(el("p", { class: "xpl-note" }, XPL_T("q(X) = S(X) − S(0)：统计量减去全部变量都在控时的值；X⁽ʲ⁾ 只保留变量 j，其余换成在控均值。相对误差是 99% 分位的偏差除以在控时统计量的标准差。")));
    out.append(el("h3", {}, XPL_T("可用的分解方法")));
    const ul = el("ul");
    (r.methods || []).forEach(m => {
      const li = el("li"); li.append(el("b", {}, XPL_T(m.label)),
        el("span", { class: "xpl-tag " + (m.exact ? "exact" : "approx") }, XPL_T(m.exact ? "精确" : "近似")),
        el("div", { class: "xpl-note" }, XPL_T(m.note)));
      ul.append(li);
    });
    out.append(ul);
    const ms = $("xplMethod");
    if (ms) {
      ms.innerHTML = "";
      ms.append(el("option", { value: "auto" }, XPL_T("自动（按检查结果）")));
      (r.methods || []).forEach(m => ms.append(el("option", { value: m.key }, XPL_T(m.label))));
      ms.value = r.default_method || "auto";
      xplMethodChanged();
    }
  } catch (e) { fail(btn, msg, e); }
}

function xplMethodChanged() {
  const show = xplVal("xplMethod") === "myt";
  const o = $("xplOrderWrap"); if (o) o.classList.toggle("xpl-hidden", !show);
}

// ---------------------------------------------------------------- 数据来源（分解和模型共用）
function xplVarBoxes() {
  const box = $("xplShiftVars"); if (!box) return;
  const p = Math.max(2, Math.min(20, Math.round(xplNumVal("xplDim") ?? 4)));
  const old = new Set([...box.querySelectorAll("input:checked")].map(i => +i.value));
  if (!old.size) old.add(0);
  box.innerHTML = "";
  for (let j = 0; j < p; j++) {
    const l = el("label"); const c = el("input", { type: "checkbox", value: String(j) });
    if (old.has(j)) c.checked = true;
    l.append(c, document.createTextNode(`x${j + 1}`)); box.append(l);
  }
}

function xplDataSourceChanged() {
  const ds = xplVal("xplData") === "dataset";
  $("xplSimBox").classList.toggle("xpl-hidden", ds);
  $("xplDsBox").classList.toggle("xpl-hidden", !ds);
  if (ds) xplFillDatasets();
}

function xplFillDatasets() {
  const s = $("xplDataset"); if (!s) return;
  const list = (typeof DATASETS !== "undefined" ? DATASETS : []) || [];
  const keep = s.value; s.innerHTML = "";
  if (!list.length) s.append(el("option", { value: "" }, XPL_T("还没有数据集：先在“数据中心”生成或导入")));
  list.forEach(d => s.append(el("option", { value: d.id }, d.name || d.id)));
  if ([...s.options].some(o => o.value === keep)) s.value = keep;
  xplFillColumns();
}

function xplFillColumns() {
  const box = $("xplColumns"); if (!box) return;
  const list = (typeof DATASETS !== "undefined" ? DATASETS : []) || [];
  const d = list.find(x => x.id === xplVal("xplDataset"));
  box.innerHTML = "";
  const cols = d ? (d.numeric || d.columns || []) : [];
  // 按列角色自动勾选：只勾前 6 个“测量”列（序号、时间、编号、日期、分组列不勾），并在列名后标出角色
  const role = (c) => (typeof colRole === "function" ? colRole(d, c) : (c === "t" ? "time" : "measure"));
  let picked = 0;
  cols.forEach((c) => {
    const l = el("label"); const cb = el("input", { type: "checkbox", value: c });
    const r = role(c);
    if (picked < 6 && (r === "measure" || r === "count")) { cb.checked = true; picked++; }
    const rn = typeof colRoleName === "function" && d && (d.roles || r !== "measure") ? colRoleName(r) : "";
    l.append(cb, document.createTextNode(rn ? `${c} · ${rn}` : c)); box.append(l);
  });
}

// 数据选的是“我的数据集”、列表又是空的：说清下一步，不发请求
function xplNoData(btn, msg) {
  return xplVal("xplData") === "dataset" && typeof needData === "function" && needData("xplDataset", btn, msg, XPL_T("还没有数据：先到“数据”页导入一份，或把数据改成“模拟”。"));
}
function xplData() {
  if (xplVal("xplData") === "dataset") {
    const cols = [...document.querySelectorAll("#xplColumns input:checked")].map(i => i.value);
    const d = { source: "dataset", dataset: xplVal("xplDataset"), columns: cols };
    const p1 = xplNumVal("xplPhase1"); if (p1 !== null && p1 !== undefined) d.phase1 = p1;   // 不四舍五入：小数由后端报“须为整数”
    return d;
  }
  const sv = [...document.querySelectorAll("#xplShiftVars input:checked")].map(i => +i.value);
  return { source: "sim", length: xplNumVal("xplLen") ?? 200, tau: xplNumVal("xplTau") ?? 101,
    shift_vars: sv, delta: xplNumVal("xplDelta") ?? 1.5, seed: xplNumVal("xplSeed") ?? 1 };
}

// ---------------------------------------------------------------- 画图
// 数据集模式下有缺失值的行被去掉了：写明去掉多少行、实际用了多少行（没有缺失时不显示）
function xplDroppedNote(r) {
  const d = r && r.data;
  if (!d || !d.dropped) return null;
  return el("p", { class: "xpl-note xpl-dropped" }, `数据集共 ${d.n_total} 行，其中 ${d.dropped} 行有缺失值，已去掉，实际用了 ${d.n_total - d.dropped} 行。`);
}

function xplStacked(C, names, { height = 220, markers = [], tau, residual } = {}) {
  const W = 760, H = height, L = 46, R = 16, T = 10, B = 24, n = C.length, p = names.length;
  const pos = C.map(r => r.reduce((a, v) => a + Math.max(0, v || 0), 0) + Math.max(0, residual ? residual[C.indexOf(r)] || 0 : 0));
  const neg = C.map(r => r.reduce((a, v) => a + Math.min(0, v || 0), 0) + Math.min(0, residual ? residual[C.indexOf(r)] || 0 : 0));
  let hi = Math.max(...pos, 1e-9), lo = Math.min(...neg, 0);
  const pad = (hi - lo) * 0.05; hi += pad; lo -= lo < 0 ? pad : 0;
  const X = i => L + (W - L - R) * (n === 1 ? 0 : i / (n - 1)), Y = v => T + (H - T - B) * (1 - (v - lo) / (hi - lo));
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img" });
  svg.append(svgEl("rect", { x: L, y: T, width: W - L - R, height: H - T - B, fill: "#fff", stroke: "#dfe5e0" }));
  roundTicks(lo, hi, 4).forEach(([v, s]) => {
    svg.append(svgEl("line", { x1: L, x2: W - R, y1: Y(v), y2: Y(v), stroke: "#eef2ef" }));
    const t = svgEl("text", { x: L - 5, y: Y(v) + 4, "text-anchor": "end" }); t.textContent = s; svg.append(t);
  });
  if (tau && tau <= n) svg.append(svgEl("line", { x1: X(tau - 1), x2: X(tau - 1), y1: T, y2: H - B, stroke: "var(--orange)", "stroke-dasharray": "4 3" }));
  const series = names.map((_, j) => C.map(r => r[j] || 0));
  if (residual && residual.some(v => Math.abs(v) > 1e-9)) series.push(residual);
  const upPrev = new Array(n).fill(0), dnPrev = new Array(n).fill(0);
  series.forEach((s, j) => {
    const up = s.map((v, i) => upPrev[i] + Math.max(0, v)), dn = s.map((v, i) => dnPrev[i] + Math.min(0, v));
    const area = (top, bot) => top.map((v, i) => `${i ? "L" : "M"}${X(i).toFixed(1)},${Y(v).toFixed(1)}`).join("") +
      bot.map((v, i) => [i, v]).reverse().map(([i, v]) => `L${X(i).toFixed(1)},${Y(v).toFixed(1)}`).join("") + "Z";
    const fill = j < p ? xplColor(j) : "#bbbbbb";
    svg.append(svgEl("path", { d: area(up, upPrev), fill, "fill-opacity": 0.8, stroke: "none" }));
    if (dn.some((v, i) => v < dnPrev[i])) svg.append(svgEl("path", { d: area(dn, dnPrev), fill, "fill-opacity": 0.45, stroke: "none" }));
    up.forEach((v, i) => { upPrev[i] = v; }); dn.forEach((v, i) => { dnPrev[i] = v; });
  });
  if (lo < 0) svg.append(svgEl("line", { x1: L, x2: W - R, y1: Y(0), y2: Y(0), stroke: "#888", "stroke-width": 0.8 }));
  markers.forEach(t => { if (t >= 1 && t <= n) svg.append(svgEl("line", { x1: X(t - 1), x2: X(t - 1), y1: T, y2: T + 6, stroke: "var(--bad)", "stroke-width": 2 })); });
  [1, Math.round(n / 2), n].forEach(i => { const t = svgEl("text", { x: X(i - 1), y: H - 7, "text-anchor": "middle" }); t.textContent = i; svg.append(t); });
  return svg;
}

function xplLegend(names, withResidual) {
  const lg = el("div", { class: "xpl-legend" });
  names.forEach((nm, j) => { const s = el("span", { style: `--sw:${xplColor(j)}` }, nm); lg.append(s); });
  if (withResidual) lg.append(el("span", { style: "--sw:#bbbbbb" }, XPL_T("交互 / 未分配")));
  return lg;
}

function xplBars(values, names, { title, height = 26, signed = true, mark } = {}) {
  const W = 360, rowH = height, L = 70, R = 50, p = names.length, H = p * rowH + 10;
  const mx = Math.max(...values.map(v => Math.abs(v || 0)), 1e-12);
  const neg = signed && values.some(v => v < 0);
  const x0 = neg ? L + (W - L - R) / 2 : L, span = neg ? (W - L - R) / 2 : (W - L - R);
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img" });
  if (title) svg.setAttribute("aria-label", title);
  values.forEach((v, j) => {
    const y = 5 + j * rowH, w = Math.abs(v || 0) / mx * span;
    svg.append(svgEl("rect", { x: v < 0 ? x0 - w : x0, y: y + 3, width: Math.max(w, 0.5), height: rowH - 8, fill: xplColor(j),
      "fill-opacity": mark && mark[j] ? 0.25 : 0.85 }));
    const t = svgEl("text", { x: L - 6, y: y + rowH / 2 + 3, "text-anchor": "end" }); t.textContent = names[j]; svg.append(t);
    const vt = svgEl("text", { x: (v < 0 ? x0 - w - 4 : x0 + w + 4), y: y + rowH / 2 + 3, "text-anchor": v < 0 ? "end" : "start" });
    vt.textContent = mark && mark[j] ? XPL_T("已剪掉") : fmt(v, 2); svg.append(vt);
  });
  svg.append(svgEl("line", { x1: x0, x2: x0, y1: 2, y2: H - 2, stroke: "#888", "stroke-width": 0.8 }));
  return svg;
}

function xplHeat(M, names, { title } = {}) {
  const p = names.length, cell = Math.max(18, Math.min(40, Math.floor(300 / p))), L = 54, T = 40;
  const W = L + p * cell + 10, H = T + p * cell + 10;
  const mx = Math.max(...M.flat().map(v => Math.abs(v || 0)), 1e-12);
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img" });
  if (title) svg.setAttribute("aria-label", title);
  for (let i = 0; i < p; i++) {
    const t = svgEl("text", { x: L - 5, y: T + i * cell + cell / 2 + 4, "text-anchor": "end" }); t.textContent = names[i]; svg.append(t);
    const c = svgEl("text", { x: L + i * cell + cell / 2, y: T - 6, "text-anchor": "middle" }); c.textContent = names[i]; svg.append(c);
    for (let k = 0; k < p; k++) {
      const v = M[i][k] || 0, a = Math.abs(v) / mx;
      const r = svgEl("rect", { x: L + k * cell, y: T + i * cell, width: cell - 1, height: cell - 1,
        fill: i === k ? "#f1f1f1" : `rgba(10,90,168,${(0.06 + 0.84 * a).toFixed(3)})` });
      const tt = svgEl("title"); tt.textContent = `${names[i]} ← ${names[k]}: ${fmt(v, 3)}`; r.append(tt); svg.append(r);
      if (cell >= 28 && i !== k) {
        const vt = svgEl("text", { x: L + k * cell + cell / 2, y: T + i * cell + cell / 2 + 4, "text-anchor": "middle", fill: a > 0.55 ? "#fff" : "#333", "font-size": "10" });
        vt.textContent = v.toFixed(2); svg.append(vt);
      }
    }
  }
  return svg;
}

function xplAlarmPicker(items, names, render) {
  const wrap = el("div");
  if (!items.length) { wrap.append(el("p", { class: "xpl-note" }, XPL_T("这条路径上没有报警。"))); return wrap; }
  const sel = el("select");
  items.forEach((a, i) => sel.append(el("option", { value: String(i) }, `t = ${a.t}${a.top && a.top.length ? "：" + a.top.join("、") : ""}`)));
  const area = el("div");
  const draw = () => { area.innerHTML = ""; render(items[+sel.value], area); };
  sel.onchange = draw;
  wrap.append(xplField(XPL_T("报警时刻"), sel), area);
  draw();
  return wrap;
}

// ---------------------------------------------------------------- 二、分解
async function xplDecompose() {
  const btn = $("xplDecBtn"), msg = $("xplDecMsg"), out = $("xplDecOut");
  if (xplNoData(btn, msg)) return;
  let body;
  try { body = { ...xplDefinition(), data: xplData(), method: xplVal("xplMethod") || "auto", arl0: xplNumVal("xplArl0") ?? 200 }; }
  catch (e) { msg.className = "msg err"; msg.textContent = e.message; return; }
  const h = xplNumVal("xplH"); if (h !== undefined) body.h = h;
  if (body.method === "myt") {
    const o = xplVal("xplOrder").split(/[,，\s]+/).filter(Boolean).map(v => parseInt(v.replace(/^x/i, ""), 10) - 1);
    if (o.length) body.order = o;
  }
  busy(btn, msg, XPL_T("计算每个变量的贡献……"));
  try {
    const r = await post("/api/interpret/decompose", body);
    btn.disabled = false; msg.textContent = "";
    out.innerHTML = "";
    { const dn = xplDroppedNote(r); if (dn) out.append(dn); }
    const tau = r.data && r.data.source === "sim" ? r.data.tau : undefined;
    const idx = r.alarms.map(t => r.t.indexOf(t) + 1);
    const head = el("p");
    head.append(el("b", {}, XPL_T(r.label || r.method)), el("span", { class: "xpl-tag " + (r.exact ? "exact" : "approx") }, XPL_T(r.exact ? "精确" : "近似")));
    if (r.check) head.append(document.createTextNode(" " + XPL_T(r.check.verdict)));
    out.append(head);
    out.append(figure(XPL_T("统计量与控制限"), linePlot(r.stat, { h: r.h, tau, markers: idx, color: "var(--c1, #0072B2)" })),
      el("p", { class: "xpl-note" }, XPL_T(r.h_note)));
    const hasRes = r.residual.some(v => Math.abs(v) > 1e-6 * Math.max(1, ...r.stat.map(Math.abs)));
    out.append(figure(XPL_T("每个变量的贡献随时间的变化（堆叠，加起来 = 统计量 − 在控基准）"),
      xplStacked(r.contrib, r.names, { tau, markers: idx, residual: hasRes ? r.residual : null })), xplLegend(r.names, hasRes));
    const notes = [];
    if (r.exact) notes.push(XPL_T("各变量贡献加起来正好等于统计量减去在控基准（最大差 ") + fmt(r.max_residual, 6) + XPL_T("，只是浮点误差）。"));
    else if (r.se) notes.push(XPL_T("Shapley 值用随机排列抽样估计（") + r.n_perm + XPL_T(" 个排列），表里给出标准误；加起来仍等于统计量。"));
    else notes.push(XPL_T("灰色是“交互 / 未分配”：各变量单独作用之和与统计量之间的差。"));
    if (r.method === "myt") notes.push(XPL_T("MYT 的第 j 项是已知前面变量时 xⱼ 的条件异常程度，变量顺序：") + (r.order || []).join(" → ") + XPL_T("；换顺序结果不同。"));
    if (r.method === "quadratic" || r.method === "shapley") notes.push(XPL_T("贡献可以是负的：相关变量一起偏离时，交叉项会抵消一部分。"));
    notes.forEach(t => out.append(el("p", { class: "xpl-note" }, t)));
    out.append(el("h3", {}, XPL_T("报警点上的分解")));
    out.append(xplAlarmPicker(r.at_alarm, r.names, (a, area) => {
      area.append(figure(XPL_T("各变量的贡献"), xplSmall(xplBars(a.contrib, r.names), 560)));
      const rows = r.names.map((nm, j) => [nm, a.contrib[j], a.share ? a.share[j] : null]
        .concat(r.se ? [r.se[a.index][j]] : []));
      area.append(table([XPL_T("变量"), XPL_T("贡献"), XPL_T("占比")].concat(r.se ? [XPL_T("标准误")] : []), rows, { left: 1, digits: 3 }));
    }));
  } catch (e) { fail(btn, msg, e); }
}

// ---------------------------------------------------------------- 三、可解释模型
async function xplModel() {
  const btn = $("xplModelBtn"), msg = $("xplModelMsg"), out = $("xplModelOut");
  if (xplNoData(btn, msg)) return;
  const model = xplVal("xplModel");
  const params = { epochs: xplNumVal("xplEpochs") ?? (model === "sparse_ae" ? 1500 : 800) };   // 不四舍五入：小数由后端报“须为整数”
  const sm = xplNumVal("xplSmooth"); if (sm !== undefined) params.smooth = sm;
  if (model === "sparse_ae") { const g = xplNumVal("xplGamma"); if (g !== undefined) params.group_lasso = g; }
  const body = { model, params, dim: xplNumVal("xplDim") ?? 4, corr: xplNumVal("xplCorr") ?? 0.5,
    data: xplData(), arl0: xplNumVal("xplArl0") ?? 200 };
  busy(btn, msg, XPL_T("训练模型并按目标 ARL₀ 定控制限……"));
  try {
    const r = await post("/api/interpret/model", body);
    btn.disabled = false; msg.textContent = "";
    out.innerHTML = "";
    { const dn = xplDroppedNote(r); if (dn) out.append(dn); }
    const tau = r.data && r.data.source === "sim" ? r.data.tau : undefined;
    const idx = r.alarms.map(t => r.t.indexOf(t) + 1);
    // 写明实际训练了多少轮（训练轮数不合法时后端会拒绝，不会悄悄换成默认值）
    const ep = r.epochs_run ?? r.epochs;
    out.append(el("p", { class: "xpl-epochs" }, XPL_T(r.title) + XPL_T("：训练样本 ") + r.n_train + XPL_T(" 个；") +
      (ep !== undefined ? XPL_T("实际训练 ") + ep + XPL_T(" 轮；") : "") + XPL_T(r.h_note) + "。"));
    const w = r.weights, grid = el("div", { class: "xpl-grid2" });
    if (w.kind === "group_norms") {
      const g = el("div"); g.append(figure(XPL_T("编码器的输入权重范数（组 Lasso）"),
        xplSmall(xplBars(w.input_norm, r.names, { signed: false, mark: w.input_norm.map(v => v < 1e-6) }), 560)));
      if (w.pruned && w.pruned.length) g.append(el("p", { class: "xpl-note" }, XPL_T("被剪掉的变量：") + w.pruned.join("、")));
      grid.append(g);
    } else {
      const g1 = el("div"); g1.append(figure(XPL_T("平均注意力（第 j 行：预测 xⱼ 时分给其他变量的权重）"), xplSmall(xplHeat(w.attention, r.names), 360)));
      const g2 = el("div"); g2.append(figure(XPL_T("有效系数 |aⱼₖ·βⱼₖ| 的平均"), xplSmall(xplHeat(w.effective, r.names), 360)));
      grid.append(g1, g2);
    }
    out.append(grid);
    out.append(figure(XPL_T("统计量与控制限"), linePlot(r.stat, { h: r.h, tau, markers: idx, color: "var(--c1, #0072B2)" })));
    out.append(figure(XPL_T("每个变量的贡献随时间的变化（精确可加）"), xplStacked(r.contrib, r.names, { tau, markers: idx })), xplLegend(r.names, false));
    out.append(el("h3", {}, XPL_T("报警点上的解释")));
    out.append(xplAlarmPicker(r.at_alarm, r.names, (a, area) => {
      const g = el("div", { class: "xpl-grid2" });
      const c = el("div"); c.append(figure(XPL_T("各变量的贡献"), xplSmall(xplBars(a.contrib, r.names, { signed: false }), 560)));
      g.append(c);
      if (a.attention) { const h = el("div"); h.append(figure(XPL_T("这一时刻的注意力"), xplSmall(xplHeat(a.attention, r.names), 360))); g.append(h); }
      area.append(g);
    }));
    (r.notes || []).forEach(t => out.append(el("p", { class: "xpl-note" }, XPL_T(t))));
  } catch (e) { fail(btn, msg, e); }
}

function xplModelChanged() {
  const sa = xplVal("xplModel") === "sparse_ae";
  $("xplGammaWrap").classList.toggle("xpl-hidden", !sa);
  $("xplEpochs").value = sa ? 1500 : 800;
}

// ---------------------------------------------------------------- 四、本机统计量（插件）的报警诊断
async function xplDiagMethods() {
  const sel = $("xplSlMethod"), hint = $("xplSlHint"), btn = $("xplSlBtn");
  if (!sel) return;
  try {
    const r = await post("/api/interpret/diagnosis_methods", {});
    sel.innerHTML = "";
    (r.methods || []).forEach(m => sel.append(el("option", { value: m.key, "data-cold": m.coldstart ? "1" : "" }, `${XPL_T(m.title)}（${XPL_T("本机")}）`)));
    const none = !(r.methods || []).length;
    btn.disabled = none; sel.disabled = none;
    hint.textContent = none
      ? XPL_T("这台电脑上还没有带诊断功能的统计量。把你的统计量插件放进本机插件文件夹，再到“方法设计”页点“重新读取插件”。插件文件夹：") + " " + (r.plugins_dir || "")
      : XPL_T("这些统计量来自本机插件，代码只在你的电脑上，控制台不会提交或上传它们。");
    xplDiagMethodChanged();
  } catch (e) { hint.textContent = String(e.message || e); }
}

function xplDiagMethodChanged() {
  const sel = $("xplSlMethod"), opt = sel && sel.selectedOptions[0];
  const ok = !!(opt && opt.getAttribute("data-cold"));
  $("xplSlCold").disabled = !ok;
  if (!ok) $("xplSlCold").checked = false;
}

async function xplStatline() {
  const btn = $("xplSlBtn"), msg = $("xplSlMsg"), out = $("xplSlOut");
  if (xplNoData(btn, msg)) return;
  const body = { method: xplVal("xplSlMethod"), dim: xplNumVal("xplDim") ?? 4, corr: xplNumVal("xplCorr") ?? 0.5, data: xplData(),
    arl0: xplNumVal("xplArl0") ?? 200, coldstart: $("xplSlCold").checked, m_confirm: xplNumVal("xplSlConfirm") ?? 30 };
  const h = xplNumVal("xplSlH"); if (h !== undefined) body.h = h;
  busy(btn, msg, XPL_T("监控并诊断……第一次用某个变量个数时要先校准控制限，大约半分钟"));
  try {
    const r = await post("/api/interpret/diagnosis", body);
    btn.disabled = false; msg.textContent = "";
    out.innerHTML = "";
    { const dn = xplDroppedNote(r); if (dn) out.append(dn); }
    const tau = r.data && r.data.source === "sim" ? r.data.tau : undefined;
    const idx = r.alarms.map(t => r.t.indexOf(t) + 1).filter(i => i > 0);
    out.append(figure(XPL_T("统计量与控制限"), linePlot(r.stat, { h: r.h, tau, markers: idx, color: "var(--c1, #0072B2)" })),
      el("p", { class: "xpl-note" }, XPL_T(r.h_note)));
    out.append(el("h3", {}, XPL_T("报警时的诊断")));
    if (!r.events.length) out.append(el("p", { class: "xpl-note" }, XPL_T("这条路径上没有报警。")));
    else {
      const hasTop = r.events.some(e => e.top3), hasCred = r.events.some(e => e.credible_set);
      const head = [XPL_T("时刻"), XPL_T("诊断")].concat(hasTop ? [XPL_T("后验前 3 名")] : [], hasCred ? [XPL_T("可信集")] : [],
        r.coldstart ? [XPL_T("故障库")] : []);
      const rows = r.events.map(e => [e.t, e.text || ""].concat(
        hasTop ? [(e.top3 || []).map(x => `${x.label} ${fmt(x.prob, 2)}`).join("；")] : [],
        hasCred ? [(e.credible_set || []).join("；")] : [], r.coldstart ? [e.library_action || ""] : []));
      out.append(table(head, rows, { left: 5 }));
    }
    if (r.library) {
      out.append(el("h3", {}, XPL_T("学到的故障库")));
      if (!r.library.length) out.append(el("p", { class: "xpl-note" }, XPL_T("故障库是空的。")));
      else out.append(table([XPL_T("编号"), XPL_T("类型"), XPL_T("变量"), XPL_T("出现次数")],
        r.library.map(e => ["#" + e.id, e.kind || "", (e.vars || []).join("、"), e.n]), { left: 3 }));
    }
    (r.notes || []).forEach(t => out.append(el("p", { class: "xpl-note" }, XPL_T(t))));
  } catch (e) { fail(btn, msg, e); }
}

// ---------------------------------------------------------------- 页面
function explainInit() {
  const box = $("explainBox");
  if (!box || XPL_INITED) return;
  XPL_INITED = true;
  xplStyle();
  box.innerHTML = "";

  // 一、检查
  const p1 = el("div", { class: "panel", id: "xplCheckPanel" });
  p1.append(el("h2", {}, XPL_T("一、这个统计量能按变量分解吗？")));
  p1.append(el("p", { class: "small" }, XPL_T("在模拟的在控和偏移路径上数值检查统计量的结构（不靠读公式），据此给出能用的分解方法，并标明哪些是精确的、哪些是近似的。")));
  const r1 = el("div", { class: "xpl-row" });
  const src = el("select", { id: "xplSource" }); src.onchange = xplSourceChanged;
  const dim = xplNum("xplDim", 4, { min: "2", max: "20", step: "1" }); dim.oninput = xplVarBoxes;
  r1.append(xplField(XPL_T("统计量"), src), xplField(XPL_T("变量个数 p"), dim),
    xplField(XPL_T("变量间相关 ρ（模拟用）"), xplNum("xplCorr", 0.5, { min: "-0.5", max: "0.95", step: "0.05" })));
  const cb = el("button", { id: "xplCheckBtn", class: "primary" }, XPL_T("检查可分解性")); cb.onclick = xplCheck;
  r1.append(cb);
  p1.append(r1, el("div", { id: "xplFormula" }), el("div", { id: "xplCheckMsg", class: "msg" }), el("div", { id: "xplCheckOut", class: "xpl-out" }));
  box.append(p1);

  // 数据来源
  const pd = el("div", { class: "panel", id: "xplDataPanel" });
  pd.append(el("h2", {}, XPL_T("数据：模拟一条带故障的路径，或用自己的数据集")));
  const rd = el("div", { class: "xpl-row" });
  const ds = xplSelect("xplData", [["sim", XPL_T("模拟")], ["dataset", XPL_T("我的数据集")]], "sim"); ds.onchange = xplDataSourceChanged;
  rd.append(xplField(XPL_T("来源"), ds), xplField(XPL_T("目标 ARL₀"), xplNum("xplArl0", 200, { min: "2", step: "10" })));
  pd.append(rd);
  const sim = el("div", { id: "xplSimBox" });
  const rs = el("div", { class: "xpl-row" });
  rs.append(xplField(XPL_T("长度"), xplNum("xplLen", 200, { min: "20", max: "1500", step: "10" })),
    xplField(XPL_T("故障开始 τ"), xplNum("xplTau", 101, { min: "1", step: "1" })),
    xplField(XPL_T("偏移大小 δ（σ）"), xplNum("xplDelta", 1.5, { step: "0.25" })),
    xplField(XPL_T("随机种子"), xplNum("xplSeed", 1, { min: "0", step: "1" })));
  sim.append(rs, el("div", { class: "small" }, XPL_T("在哪些变量上偏移：")), el("div", { id: "xplShiftVars", class: "xpl-vars" }));
  const dsb = el("div", { id: "xplDsBox", class: "xpl-hidden" });
  const rds = el("div", { class: "xpl-row" });
  const dss = el("select", { id: "xplDataset" }); dss.onchange = xplFillColumns;
  rds.append(xplField(XPL_T("数据集"), dss), xplField(XPL_T("第一阶段行数（在控参数从这里估计）"), xplNum("xplPhase1", "", { min: "20", step: "1", placeholder: XPL_T("默认一半") })));
  dsb.append(rds, el("div", { class: "small" }, XPL_T("变量列（2–20 个）：")), el("div", { id: "xplColumns", class: "xpl-vars" }));
  pd.append(sim, dsb);
  box.append(pd);

  // 二、分解
  const p2 = el("div", { class: "panel", id: "xplDecPanel" });
  p2.append(el("h2", {}, XPL_T("二、贡献随时间的变化和报警点上的分解")));
  p2.append(el("p", { class: "small" }, XPL_T("把统计量拆成每个变量的贡献，画出整条路径上的变化，并在每个报警点给出各变量的份额。“去掉一个变量”指把它整段换成在控均值。")));
  const r2 = el("div", { class: "xpl-row" });
  const ms = xplSelect("xplMethod", [["auto", XPL_T("自动（按检查结果）")], ["additive", XPL_T("直接按变量拆分")], ["quadratic", XPL_T("二次型分解")],
    ["myt", XPL_T("MYT 分解")], ["shapley", XPL_T("Shapley 值")]], "auto");
  ms.onchange = xplMethodChanged;
  const ow = el("span", { id: "xplOrderWrap", class: "xpl-hidden" });
  ow.append(xplField(XPL_T("MYT 变量顺序（如 x2, x1, x3）"), el("input", { id: "xplOrder", type: "text", placeholder: "x1, x2, x3, …" })));
  const db = el("button", { id: "xplDecBtn", class: "primary" }, XPL_T("分解"));
  db.onclick = xplDecompose;
  r2.append(xplField(XPL_T("分解方法"), ms), ow, xplField(XPL_T("控制限 h（留空 = 近似）"), xplNum("xplH", "", { step: "any" })), db);
  p2.append(r2, el("div", { id: "xplDecMsg", class: "msg" }), el("div", { id: "xplDecOut", class: "xpl-out" }));
  box.append(p2);

  // 三、模型
  const p3 = el("div", { class: "panel", id: "xplModelPanel" });
  p3.append(el("h2", {}, XPL_T("三、设计上就可解释的模型")));
  p3.append(el("p", { class: "small" }, XPL_T("统计量本身就是“每个变量一项”的和，报警时每个变量的贡献精确可加，不需要事后近似；同时给出网络权重的可视化。训练好的模型也在控制图库里（sparse_ae、attn_pred），可以去“仿真实验”里和其他图比较 ARL。")));
  const r3 = el("div", { class: "xpl-row" });
  const mdl = xplSelect("xplModel", [["attn_pred", XPL_T("变量注意力预测器")], ["sparse_ae", XPL_T("组 Lasso 稀疏输入自编码器")]], "attn_pred");
  mdl.onchange = xplModelChanged;
  const gw = el("span", { id: "xplGammaWrap", class: "xpl-hidden" });
  gw.append(xplField(XPL_T("组 Lasso 强度 γ"), xplNum("xplGamma", 0.3, { min: "0", step: "0.1" })));
  const mb = el("button", { id: "xplModelBtn", class: "primary" }, XPL_T("训练并解释"));
  mb.onclick = xplModel;
  r3.append(xplField(XPL_T("模型"), mdl), gw, xplField(XPL_T("训练轮数"), xplNum("xplEpochs", 800, { min: "50", step: "50" })),
    xplField(XPL_T("时间平滑 λ（1 = 不平滑）"), xplNum("xplSmooth", 1, { min: "0.01", max: "1", step: "0.05" })), mb);
  p3.append(r3, el("div", { id: "xplModelMsg", class: "msg" }), el("div", { id: "xplModelOut", class: "xpl-out" }));
  box.append(p3);

  // 四、本机统计量的报警诊断（插件提供；控制台自带的方法里没有）
  const p4 = el("div", { class: "panel", id: "xplSlPanel" });
  p4.append(el("h2", {}, XPL_T("四、本机统计量：报警诊断与冷启动故障库")));
  p4.append(el("p", { class: "small" }, XPL_T("用你装在本机的、带诊断功能的统计量监控上面选的数据，每次报警给出它自己的诊断（例如故障类型、变量、后验前 3 名、可信集）；统计量支持时，勾选“冷启动故障库”从空库开始，把报警后确认窗口里的故障存进库，再次出现时认作复发。变量个数和相关用第一块里的设置。")));
  p4.append(el("p", { id: "xplSlHint", class: "xpl-note" }, ""));
  const r4 = el("div", { class: "xpl-row" });
  const msel = el("select", { id: "xplSlMethod" }); msel.onchange = xplDiagMethodChanged;
  const cold = el("input", { id: "xplSlCold", type: "checkbox", style: "width:auto" });
  const coldL = el("label", { style: "flex-direction:row;align-items:center;gap:var(--sp2);min-width:0" }); coldL.append(cold, document.createTextNode(XPL_T("冷启动故障库")));
  const sb = el("button", { id: "xplSlBtn", class: "primary" }, XPL_T("监控并诊断"));
  sb.onclick = xplStatline;
  r4.append(xplField(XPL_T("统计量"), msel), coldL, xplField(XPL_T("确认窗口长度（报警后的观测个数）"), xplNum("xplSlConfirm", 30, { min: "5", max: "500", step: "1" })),
    xplField(XPL_T("控制限 h（留空 = 按 ARL₀ 校准）"), xplNum("xplSlH", "", { step: "any" })), sb);
  p4.append(r4, el("div", { id: "xplSlMsg", class: "msg" }), el("div", { id: "xplSlOut", class: "xpl-out" }));
  box.append(p4);

  if (typeof onDatasets === "function") onDatasets(() => { if (xplVal("xplData") === "dataset") xplFillDatasets(); });
  xplVarBoxes();
  xplLoadMethods();
  xplDiagMethods();
}

if (typeof window !== "undefined") Object.assign(window, { explainInit });

(function explainAuto() {
  if (typeof document === "undefined" || !document.addEventListener) return;
  const auto = () => { if (!XPL_INITED && document.getElementById("explainBox")) explainInit(); };
  document.addEventListener("pageshown", e => {
    if (e.detail && e.detail.name === "explain") { auto(); if (XPL_INITED) xplLoadMethods(); }
  });
})();

if (typeof module !== "undefined") module.exports = { XPL_PRESETS, XPL_CLASS };
