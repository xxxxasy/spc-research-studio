"use strict";
// ---------------------------------------------------------------- 质量控制图页：机器学习监控（/api/ml/monitor）
// 第一阶段数据训练一个"一类"模型（kNN、KDE、孤立森林、SVDD/OCSVM、自编码器、随机森林分类、核 PCA、深度自编码器），
// 用模型没见过的保留样本按目标 ARL₀ 定控制限，再监控第二阶段。附几张简单的示意图：异常分地形与报警边界、
// 第一棵树的切分、平滑参数（带宽 / 核宽度 / k）的影响、报警点的变量贡献。所有图都能通过 figstyle 导出。

let MLCC_METHODS = [], mlccDs = null;
const MLCC_HIDE = new Set(["n_train"]);   // 真实数据：训练样本量就是第一阶段的训练部分

function mlccParam(p) {
  const wrap = el("div", { title: pickLang(p, "help") || "" });
  // 输入框带 id、标签带 for：后端报错（“核密度带宽倍数须不小于 0.05”）能贴到这个输入框旁边
  const id = "mlccP" + String(p.name).split("_").map(w => w.charAt(0).toUpperCase() + w.slice(1)).join("");
  wrap.append(el("label", { for: id }, pickLang(p, "label")));
  let inp;
  if (p.kind === "bool") { inp = el("input", { type: "checkbox", style: "width:auto" }); inp.checked = !!p.default; inp.get = () => inp.checked; }
  else if (p.kind === "choice") { inp = el("select"); p.choices.forEach(c => inp.append(el("option", { value: c }, typeof choiceName === "function" ? choiceName(c) : c))); inp.value = p.default; inp.get = () => inp.value; }
  else if (p.kind === "text") { inp = el("input", { type: "text", value: p.default ?? "" }); inp.get = () => inp.value; }   // 如神经网络结构 JSON
  else {
    const a = { type: "number", value: p.default, step: p.kind === "int" ? "1" : "any" };
    if (p.lo !== null && p.lo !== undefined) a.min = p.lo; if (p.hi !== null && p.hi !== undefined) a.max = p.hi;
    // 空着 = 用这个方法的默认值（不发给后端）；不再把空框当成 0
    inp = el("input", a); inp.get = () => numOpt(inp, undefined);
  }
  inp.setAttribute("id", id);
  wrap.append(inp); wrap.pname = p.name; wrap.input = inp;
  return wrap;
}

function mlccBuild(host) {
  const box = el("details", { class: "panel", id: "mlccPanel" });
  box.append(el("summary", {}, el("h2", { style: "display:inline" }, "机器学习监控（第一阶段训练 → 第二阶段监控）")));
  box.append(el("p", { class: "small" }, "用第一阶段的数据训练一个只认识“正常”的模型，新观测越不像训练数据，异常分越大；异常分可再做 EWMA 平滑。" +
    "控制限用第一阶段里模型没见过的“保留样本”的异常分，按目标 ARL₀ 用自助法定出来。适合非正态、变量间有非线性关系的数据。"));
  const grid = el("div", { class: "grid2" });
  // 右栏包一层：结果上方的“旧结果/本结果”提示条插在 mlccOut 前面时仍在右栏里，不会变成 grid 的一个格子把结果挤到左栏
  const left = el("div"), right = el("div", { class: "mlcc-right" }), out = el("div", { id: "mlccOut" });
  right.append(out);
  const f = (id, label, input) => { const d = el("div"); d.append(el("label", { for: id }, label), input); return d; };
  const ds = el("select", { id: "mlccDs" }), cols = el("select", { id: "mlccCols", multiple: "", size: "5" });
  const meth = el("select", { id: "mlccMethod" }), info = el("p", { class: "small", id: "mlccInfo" }), pbox = el("div", { class: "pgrid", id: "mlccParams" });
  const p1 = el("input", { id: "mlccPhase1", type: "number", min: "30", step: "1", placeholder: "空着 = 前一半" });
  const hold = el("input", { id: "mlccHold", type: "number", min: "0", max: "0.6", step: "0.05", value: "0.3" });
  const arl = el("input", { id: "mlccArl0", type: "number", min: "10", max: "5000", step: "10", placeholder: "空着：单变量 370，多变量 200" });
  const paths = el("input", { id: "mlccPaths", type: "number", min: "200", max: "20000", step: "500", value: "2000" });
  const seed = el("input", { id: "mlccSeed", type: "number", min: "0", step: "1", value: "1" });
  const run = el("button", { class: "primary", id: "mlccRun" }, "训练并监控"), msg = el("div", { class: "msg", id: "mlccMsg" });
  left.append(f("mlccDs", "数据集", ds), f("mlccCols", "变量列（按住 Ctrl 或 ⌘ 多选，1–10 个）", cols), f("mlccMethod", "方法", meth), info, pbox);
  const row = el("div", { class: "row" });
  row.append(f("mlccPhase1", "第一阶段行数", p1), f("mlccHold", "其中保留不训练的比例（定控制限用）", hold));
  const row2 = el("div", { class: "row" });
  row2.append(f("mlccArl0", "目标 ARL₀", arl), f("mlccPaths", "自助法路径数", paths), f("mlccSeed", "随机种子", seed));
  const holdNote = el("p", { class: "small", id: "mlccHoldNote" }, "保留比例填 0：不留样本，控制限改用训练样本自己的异常分来定（kNN、核密度用留一法，随机森林用袋外估计，其余方法是样本内分数，误报通常偏多）。");
  const act = el("div", { class: "actions" }); act.append(run);
  left.append(row, holdNote, row2, act, msg);
  out.append(el("p", { class: "small" }, "选好数据和方法后点“训练并监控”。"));
  grid.append(left, right);
  box.append(grid);
  host.append(box);

  const fillMethods = () => {
    meth.innerHTML = "";
    MLCC_METHODS.forEach(m => meth.append(el("option", { value: m.key }, pickLang(m, "title"))));
    if (MLCC_METHODS.some(m => m.key === "isolation_forest")) meth.value = "isolation_forest";
    buildParams();
  };
  const buildParams = () => {
    pbox.innerHTML = ""; info.textContent = "";
    const m = MLCC_METHODS.find(x => x.key === meth.value);
    if (!m) return;
    m.params.filter(p => !MLCC_HIDE.has(p.name)).forEach(p => pbox.append(mlccParam(p)));
    info.textContent = zhEn(`针对：${m.detects}。${m.note}（${m.reference}）`, `Targets: ${pickLang(m, "detects")}. ${pickLang(m, "note")} (${pickLang(m, "reference")})`);
    mlccNnHint(pbox);
  };
  meth.onchange = buildParams;
  datasetSelect(ds, d => { mlccDs = d; columnSelect(cols, d, { kind: "number", multiple: true }); });
  getJSON("/api/methods").then(j => { MLCC_METHODS = (j.methods || []).filter(m => m.family === "ml"); fillMethods(); }).catch(() => {});
  run.onclick = () => mlccRun();
}

// 自定义神经网络：结构 JSON 不为空时训练用 JSON，模板下拉框不起作用。换模板时说清楚这一点，并给一个“清空 JSON、改用模板”的按钮
function mlccNnHint(pbox) {
  const w = (n) => [...pbox.children].find(x => x.pname === n);
  const tpl = w("template"), arch = w("arch");
  if (!tpl || !arch) return;
  const note = el("div", { class: "small mlcc-nnnote hidden", role: "status" });
  const txt = el("span"), clr = el("button", { type: "button", class: "btn-small" }, "清空 JSON，改用模板");
  note.append(txt, document.createTextNode(" "), clr);
  pbox.insertAdjacentElement("afterend", note);
  const sync = () => {
    const has = String(arch.input.value || "").trim() !== "";
    note.classList.toggle("hidden", !has);
    txt.textContent = has ? `结构 JSON 不为空：训练时用 JSON 里的结构，模板“${tpl.input.value}”不起作用。` : "";
  };
  clr.onclick = () => { arch.input.value = ""; arch.input.dispatchEvent(new Event("input", { bubbles: true })); sync(); };
  tpl.input.addEventListener("change", sync); arch.input.addEventListener("input", sync);
  sync();
}

// 这次实际用的方法设置（后端 settings）：标题写明关键选项（统计量、网络模板 / 结构），下面列出全部参数
const MLCC_STAT = { t2: "T²", spe: "SPE", max: "T² 与 SPE 归一化后取较大者" };
const MLCC_STAT_EN = { t2: "T²", spe: "SPE", max: "the larger of normalized T² and SPE" };
// 设置说明是拼出来的一整句，界面词典对不上：中英文各拼一份（参数名用词典翻）
const mlT = (zh, en) => (typeof LANG !== "undefined" && LANG === "en" ? en : zh);
const mlLabel = l => { const s = String(l).replace(/[（(].*$/, ""); return typeof tr === "function" ? tr(s) : s; };
function mlccSettingsText(r) {
  const st = r.settings || {}, ps = st.params || [];
  const key = [];
  const sep = mlT("：", ": ");
  ps.forEach(p => { if (p.kind === "choice" && p.name !== "template") key.push(`${mlLabel(p.label)}${sep}${p.name === "stat" ? (mlT(MLCC_STAT[p.value], MLCC_STAT_EN[p.value]) || p.value) : p.value}`); });
  if (st.nn) key.push(st.nn.source === "json" ? mlT(`结构：自己写的 JSON（${st.nn.n_layers} 层）`, `Structure: your own JSON (${st.nn.n_layers} layers)`)
                                               : mlT(`模板：${st.nn.template_title}`, `Template: ${st.nn.template_title}`));
  const all = ps.filter(p => p.name !== "arch").map(p => `${mlLabel(p.label)} = ${p.value === true ? mlT("是", "yes") : p.value === false ? mlT("否", "no") : p.value}`);
  let nn = "";
  if (st.nn) nn = mlT(`网络结构（${st.nn.source === "json" ? "来自结构 JSON" + (st.nn.arch_hash ? "，指纹 " + st.nn.arch_hash : "") : "来自模板 " + st.nn.template_title}）：` +
    `${st.nn.task === "predict" ? "一步预测" : "自编码器"}，窗口 ${st.nn.window ?? "—"}，${st.nn.n_layers} 层：${(st.nn.layers || []).join(" → ")}。`,
    `Network (${st.nn.source === "json" ? "from structure JSON" + (st.nn.arch_hash ? ", fingerprint " + st.nn.arch_hash : "") : "from template " + st.nn.template_title}): ` +
    `${st.nn.task === "predict" ? "one-step prediction" : "autoencoder"}, window ${st.nn.window ?? "—"}, ${st.nn.n_layers} layers: ${(st.nn.layers || []).join(" → ")}.`);
  return { key: key.join(mlT("；", "; ")), all: all.join(mlT("，", ", ")), nn };
}

function mlccRequest() {
  const req = { dataset: mlccDs && mlccDs.id, columns: [...$("mlccCols").selectedOptions].map(o => o.value), method: $("mlccMethod").value, params: {} };
  [...$("mlccParams").children].forEach(w => { if (w.pname) { const v = w.input.get(); if (v !== undefined) req.params[w.pname] = v; } });
  const p1 = numOpt("mlccPhase1", undefined); if (p1 !== undefined) req.phase1 = p1;
  req.holdout = numOpt("mlccHold", 0.3);
  const a0 = numOpt("mlccArl0", undefined); if (a0 !== undefined) req.target_arl0 = a0;
  req.n_paths = numOpt("mlccPaths", 2000);
  req.seed = numOpt("mlccSeed", 0);
  return req;
}

async function mlccRun() {
  const btn = $("mlccRun"), msg = $("mlccMsg");
  if (needData("mlccDs", btn, msg, zhEn("还没有数据：先到“数据”页导入一份，或载入示例数据。", "No data yet: import a file or load the sample data on the Data page."))) return;
  let req;
  try { req = mlccRequest(); } catch (e) { fail(btn, msg, e); return; }     // 数字框填了读不成数字（g2-06）
  // 没选数据或列：和后端报错一样走 fail()，已有的结果标“这次没算成”，红字贴到对应的框
  const need = (text, field) => { const e = new Error(tr(text)); e.field = field; fail(btn, msg, e); };
  if (!req.dataset) { need("请先选择数据集", "mlccDs"); return; }
  if (!req.columns.length) { need("请至少选一个变量列", "mlccCols"); return; }
  busy(btn, msg, "正在训练模型并用自助法定控制限……");
  try {
    // 大数据（例如 10 个变量 × 5000 行）要算好几秒：走后台任务，有进度、可取消
    const r = typeof runJob === "function" ? await runJob("ml_monitor", "/api/ml/monitor", req, msg) : await post("/api/ml/monitor", req);
    mlccRender(r, $("mlccOut"));
    msg.className = "msg"; msg.textContent = "";
  } catch (e) { fail(btn, msg, e); return; }
  btn.disabled = false;
}

// ---------------------------------------------------------------- 画图
const mlccTk = (v) => String(+Number(v).toPrecision(3));

function mlccAxes(svg, X, Y, xs, ys, { W, H, L, R, T, B, xlab, ylab }) {
  ys.forEach(v => { const t = svgEl("text", { x: L - 5, y: Y(v) + 4, "text-anchor": "end" }); t.textContent = mlccTk(v); svg.append(t); });
  xs.forEach(v => { const t = svgEl("text", { x: X(v), y: H - B + 14, "text-anchor": "middle" }); t.textContent = mlccTk(v); svg.append(t); });
  svg.append(svgEl("rect", { x: L, y: T, width: W - L - R, height: H - T - B, fill: "none", stroke: "#9aa59f" }));
  if (xlab) { const t = svgEl("text", { x: (L + W - R) / 2, y: H - 4, "text-anchor": "middle", class: "lbl" }); t.textContent = xlab; svg.append(t); }
  if (ylab) { const t = svgEl("text", { x: 12, y: (T + H - B) / 2, "text-anchor": "middle", class: "lbl", transform: `rotate(-90 12 ${(T + H - B) / 2})` }); t.textContent = ylab; svg.append(t); }
}
const mlccTicks = (lo, hi, k = 5) => roundTicks(lo, hi, k).map(([v]) => v);

// 控制图：统计量、控制限 h、第一阶段（训练 + 保留）底色、报警点
function mlccChart(r) {
  const cap = Math.max(r.h * 4, ...r.stat.filter(Number.isFinite).slice(0, r.phase1));
  const ser = r.stat.map(v => (Number.isFinite(v) ? Math.min(v, cap) : cap));
  const svg = linePlot(ser, { h: r.h, tau: r.phase1 < r.n ? r.phase1 + 1 : undefined, markers: r.alarms, color: color(0), height: 220 });
  svg.querySelectorAll("text").forEach(t => { if (/^τ=/.test(t.textContent)) t.textContent = "第二阶段 →"; });
  return svg;
}

// 一条等值线（marching squares，鞍点按平均值分）：返回线段 [[x1,y1,x2,y2], …]（网格坐标）
function mlccIso(z, level) {
  const ny = z.length, nx = z[0].length, segs = [];
  const lerp = (a, b) => (level - a) / ((b - a) || 1e-300);
  for (let j = 0; j < ny - 1; j++) for (let i = 0; i < nx - 1; i++) {
    const a = z[j][i], b = z[j][i + 1], c = z[j + 1][i + 1], d = z[j + 1][i];
    if (![a, b, c, d].every(Number.isFinite)) continue;
    const pts = [];
    if ((a > level) !== (b > level)) pts.push([i + lerp(a, b), j]);
    if ((b > level) !== (c > level)) pts.push([i + 1, j + lerp(b, c)]);
    if ((c > level) !== (d > level)) pts.push([i + 1 - lerp(c, d), j + 1]);
    if ((d > level) !== (a > level)) pts.push([i, j + 1 - lerp(d, a)]);
    if (pts.length === 2) segs.push([...pts[0], ...pts[1]]);
    else if (pts.length === 4) {
      const mid = (a + b + c + d) / 4 > level;
      if (mid === (a > level)) { segs.push([...pts[0], ...pts[1]], [...pts[2], ...pts[3]]); }
      else { segs.push([...pts[0], ...pts[3]], [...pts[1], ...pts[2]]); }
    }
  }
  return segs;
}

// 异常分地形：热图（按训练集异常分的分位数着色）+ 报警边界 + 训练点 / 其余点 / 报警点
function mlccContour(e) {
  const W = 470, H = 400, L = 54, R = 16, T = 12, B = 40;
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img" });
  const nx = e.x.length, ny = e.y.length;
  const X = v => L + (W - L - R) * (v - e.x[0]) / (e.x[nx - 1] - e.x[0]), Y = v => T + (H - T - B) * (1 - (v - e.y[0]) / (e.y[ny - 1] - e.y[0]));
  const flat = e.z.flat().filter(Number.isFinite).sort((a, b) => a - b);
  const rank = v => { let lo = 0, hi = flat.length; while (lo < hi) { const m = (lo + hi) >> 1; if (flat[m] < v) lo = m + 1; else hi = m; } return lo / flat.length; };
  const ramp = t => (typeof FigStyle !== "undefined" ? FigStyle.cmap(t) : `rgb(${Math.round(40 + 210 * t)},${Math.round(30 + 190 * t)},${Math.round(90 + 110 * t)})`);
  const cw = (W - L - R) / (nx - 1), ch = (H - T - B) / (ny - 1);
  for (let j = 0; j < ny; j++) for (let i = 0; i < nx; i++) {
    const v = e.z[j][i];
    const xa = Math.max(L, X(e.x[i]) - cw / 2), xb = Math.min(W - R, X(e.x[i]) + cw / 2), ya = Math.max(T, Y(e.y[j]) - ch / 2), yb = Math.min(H - B, Y(e.y[j]) + ch / 2);
    svg.append(svgEl("rect", { x: xa, y: ya, width: xb - xa + 0.4, height: yb - ya + 0.4, fill: Number.isFinite(v) ? ramp(rank(v)) : "#ddd" }));
  }
  if (Number.isFinite(e.boundary)) {
    const gx = i => X(e.x[0] + (e.x[nx - 1] - e.x[0]) * i / (nx - 1)), gy = j => Y(e.y[0] + (e.y[ny - 1] - e.y[0]) * j / (ny - 1));
    const d = mlccIso(e.z, e.boundary).map(s => `M${gx(s[0]).toFixed(1)},${gy(s[1]).toFixed(1)}L${gx(s[2]).toFixed(1)},${gy(s[3]).toFixed(1)}`).join("");
    if (d) svg.append(svgEl("path", { d, fill: "none", stroke: color(0), "stroke-width": 1.8 }));
  }
  const al = new Set(e.alarms || []);
  e.points[0].forEach((x, i) => { if (!al.has(i)) svg.append(svgEl("circle", { cx: X(x), cy: Y(e.points[1][i]), r: 2, fill: "none", stroke: "#555", "stroke-opacity": 0.55, "stroke-width": 0.8 })); });
  e.train[0].forEach((x, i) => svg.append(svgEl("circle", { cx: X(x), cy: Y(e.train[1][i]), r: 1.8, fill: "#222", "fill-opacity": 0.7 })));
  (e.alarms || []).forEach(i => svg.append(svgEl("circle", { cx: X(e.points[0][i]), cy: Y(e.points[1][i]), r: 3, fill: "var(--bad)", stroke: "#fff", "stroke-width": 0.6 })));
  const share = e.pc_share ? e.pc_share.map(v => ` (${(100 * v).toFixed(0)}%)`) : ["", ""];
  mlccAxes(svg, X, Y, mlccTicks(e.x[0], e.x[nx - 1]), mlccTicks(e.y[0], e.y[ny - 1]), { W, H, L, R, T, B, xlab: e.xlab + share[0], ylab: e.ylab + share[1] });
  return svg;
}

// 一个变量：异常分曲线 + 训练数据直方图 + 边界
function mlccCurve(e) {
  const W = 470, H = 300, L = 54, R = 16, T = 12, B = 40;
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img" });
  const x0 = e.x[0], x1 = e.x[e.x.length - 1];
  const sv = e.score.filter(Number.isFinite);
  const lo = Math.min(...sv), hi = Math.max(...sv, e.boundary ?? -Infinity);
  const X = v => L + (W - L - R) * (v - x0) / (x1 - x0), Y = v => T + (H - T - B) * (1 - (v - lo) / ((hi - lo) || 1));
  const cmax = Math.max(...e.hist.counts, 1);
  e.hist.counts.forEach((c, k) => {
    const a = X(e.hist.edges[k]), b = X(e.hist.edges[k + 1]), hh = (H - T - B) * 0.45 * c / cmax;
    svg.append(svgEl("rect", { x: a, y: H - B - hh, width: Math.max(b - a - 0.5, 0.5), height: hh, fill: color(1), "fill-opacity": 0.3 }));
  });
  svg.append(svgEl("path", { d: e.x.map((v, i) => `${i ? "L" : "M"}${X(v).toFixed(1)},${Y(e.score[i]).toFixed(1)}`).join(""), fill: "none", stroke: color(0), "stroke-width": 1.8 }));
  if (Number.isFinite(e.boundary)) svg.append(svgEl("line", { x1: L, x2: W - R, y1: Y(e.boundary), y2: Y(e.boundary), stroke: "var(--bad)", "stroke-dasharray": "6 3" }));
  mlccAxes(svg, X, Y, mlccTicks(x0, x1), mlccTicks(lo, hi), { W, H, L, R, T, B, xlab: e.xlab, ylab: "异常分" });
  return svg;
}

// 第一棵树的前几层
function mlccTree(t) {
  const depth = t.depth, W = 640, H = 70 + 62 * depth, svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img" });
  const fmtV = v => (v === null || v === undefined ? "" : mlccTk(v));
  const draw = (n, d, xa, xb, px, py) => {
    const x = (xa + xb) / 2, y = 24 + 62 * d;
    if (px !== undefined) svg.append(svgEl("line", { x1: px, y1: py + 12, x2: x, y2: y - 12, stroke: "#9aa59f" }));
    const split = n.var !== undefined;
    let txt;
    if (split) txt = `${n.var} < ${fmtV(n.thr)}`;
    else if (t.kind === "rf_contrast") txt = `对照比例 ${fmtV(n.value)}`;
    else txt = n.leaf ? "叶" : "…";
    const w = Math.min(xb - xa - 4, 8 + 7 * txt.length);
    const fill = t.kind === "rf_contrast" && n.value !== undefined ? (typeof FigStyle !== "undefined" ? FigStyle.cmap(0.15 + 0.7 * n.value) : "#eee") : "#f4f6f5";
    svg.append(svgEl("rect", { x: x - w / 2, y: y - 12, width: w, height: 24, rx: 5, fill: split ? "#fff" : fill, stroke: "#7d8b83" }));
    const tx = svgEl("text", { x, y: y + 4, "text-anchor": "middle", style: `font-size:${w < 60 ? 9 : 11}px`, fill: !split && t.kind === "rf_contrast" && n.value > 0.55 ? "#fff" : "#222" });
    tx.textContent = txt; svg.append(tx);
    if (split) {
      const yes = svgEl("text", { x: (xa + x) / 2 - 4, y: y + 30, "text-anchor": "middle", class: "lbl" }); yes.textContent = "是"; svg.append(yes);
      const no = svgEl("text", { x: (x + xb) / 2 + 4, y: y + 30, "text-anchor": "middle", class: "lbl" }); no.textContent = "否"; svg.append(no);
      draw(n.left, d + 1, xa, x, x, y); draw(n.right, d + 1, x, xb, x, y);
    }
  };
  draw(t.root, 0, 0, W);
  return svg;
}

// 平滑参数的影响：沿第一个坐标轴的相对异常分剖面
function mlccSens(s) {
  const W = 470, H = 260, L = 54, R = 16, T = 12, B = 40;
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img" });
  const x0 = s.x[0], x1 = s.x[s.x.length - 1];
  const all = s.curves.flatMap(c => c.rel).filter(Number.isFinite);
  const lo = Math.min(-0.2, ...all), hi = Math.min(Math.max(1.5, ...all), 6);
  const X = v => L + (W - L - R) * (v - x0) / (x1 - x0), Y = v => T + (H - T - B) * (1 - (Math.min(Math.max(v, lo), hi) - lo) / (hi - lo));
  svg.append(svgEl("line", { x1: L, x2: W - R, y1: Y(1), y2: Y(1), stroke: "var(--bad)", "stroke-dasharray": "5 3" }));
  s.curves.forEach((c, k) => svg.append(svgEl("path", { d: s.x.map((v, i) => `${i ? "L" : "M"}${X(v).toFixed(1)},${Y(c.rel[i]).toFixed(1)}`).join(""), fill: "none", stroke: color(k), "stroke-width": 1.7 })));
  mlccAxes(svg, X, Y, mlccTicks(x0, x1), mlccTicks(lo, hi), { W, H, L, R, T, B, xlab: s.xlab, ylab: "相对异常分" });
  return svg;
}

// 变量贡献：横条
function mlccContrib(c) {
  const n = c.names.length, W = 470, H = 30 + 24 * n, L = 120, R = 50, T = 10;
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img" });
  const vals = c.values.map(v => (Number.isFinite(v) ? v : 0)), mx = Math.max(1e-12, ...vals.map(Math.abs));
  const X0 = L + (vals.some(v => v < 0) ? (W - L - R) / 2 : 0), sc = (W - R - X0) / mx;
  vals.forEach((v, j) => {
    const y = T + 24 * j;
    svg.append(svgEl("rect", { x: v >= 0 ? X0 : X0 + v * sc, y, width: Math.abs(v) * sc, height: 16, fill: v >= 0 ? color(0) : "#9aa59f" }));
    const t = svgEl("text", { x: L - 6, y: y + 12, "text-anchor": "end" }); t.textContent = c.names[j]; svg.append(t);
    const tv = svgEl("text", { x: (v >= 0 ? X0 + v * sc : X0) + 4, y: y + 12 }); tv.textContent = mlccTk(v); svg.append(tv);
  });
  svg.append(svgEl("line", { x1: X0, x2: X0, y1: T - 4, y2: H - 14, stroke: "#7d8b83" }));
  return svg;
}

function mlccRender(r, out) {
  out.innerHTML = "";
  const stx = mlccSettingsText(r);
  out.append(el("h3", {}, `${r.title}${stx.key ? " · " + stx.key : ""}（${r.columns.join("、")}）`));
  if (stx.all) out.append(el("p", { class: "small mlcc-settings" }, mlT("本次设置：", "Settings used: ") + stx.all + mlT("。", ".")));
  if (stx.nn) out.append(el("p", { class: "small mlcc-settings" }, stx.nn));
  const cal = r.calibration || {};
  const how = cal.method === "kde_tail" ? "异常分核密度上尾" : cal.method === "stationary_bootstrap" ? `平稳自助法（平均块长 ${fmt(cal.block, 0)}）` : "平滑自助法";
  const sumTable = table(["项目", "数值"], [
    ["数据行数（第一阶段 / 第二阶段）", `${r.phase1} / ${r.n - r.phase1}${r.dropped ? `（去掉有缺失的 ${r.dropped} 行）` : ""}`],
    ["训练 / 保留（定控制限）", `${r.n_train} / ${r.n_hold}`],
    ["控制限 h", fmt(r.h, 4)],
    cal.method === "kde_tail"
      ? ["目标 ARL₀ / 在控 ARL₀（核密度上尾法：解方程使 ARL₀ 等于目标）", `${fmt(r.target_arl0, 0)} / 按构造等于目标，未估计不确定性`]
      : ["目标 ARL₀ / 自助法估计的在控 ARL₀ ± 蒙特卡洛标准误（不含尾部模型与 h 选择的不确定性）", `${fmt(r.target_arl0, 0)} / ${fmt(cal.arl0, 1)} ± ${fmt(cal.mcse, 1)}`],
    ...(r.arl0_spread ? [["同一个 h 下 ARL₀ 的 10% / 50% / 90%（外层自助，重抽保留样本；抽不到样本外的尾部，真实范围通常更宽）",
      // 每次重抽最多算到 censored_at 步（再大的值是核密度外推的数字，不可信）：到顶的写“≥ 步数”
      [r.arl0_spread.q10, r.arl0_spread.q50, r.arl0_spread.q90].map(v => (r.arl0_spread.censored_at && v >= r.arl0_spread.censored_at ? "≥ " : "") + fmt(v, 0)).join(" / ")]] : []),
    ["定控制限的方法", how], ["时间平滑 λ", fmt(r.lam, 3)],
    ["第二阶段首次报警（行）", r.first_alarm ? (r.rows ? r.rows[r.first_alarm - 1] : r.first_alarm) : "无"],
    ["第二阶段超限点数", r.n > r.phase1 ? `${r.alarms.length}（${fmt(100 * (r.alarm_rate_phase2 || 0), 2)}%）` : "—"],
    ["第一阶段超限点数", r.phase1_exceed.length]], { digits: 4 });
  // 先图后表：控制图放最上面，设置和数值放在图下
  out.append(figure("机器学习控制图（红点为超过控制限的点）", mlccChart(r)));
  (r.notes || []).forEach(t => out.append(el("p", { class: "small warn" }, t)));
  out.append(sumTable);
  const e = r.explain, small = svg => { svg.style.maxWidth = "600px"; return svg; };   // 窄图不拉满整栏，字和上面的控制图一样大
  if (e) {
    const cap = e.kind === "contour"
      ? `异常分地形（颜色越深越“正常”；边界线为单个观测就报警的分界；黑点为训练数据，空心圈为全部观测，红点为第二阶段报警${e.pc_share ? "；坐标为训练数据的前两个主成分，其余主成分取 0" : ""}）`
      : "异常分随观测值的变化（浅色柱为训练数据直方图，横的虚线为单个观测就报警的异常分）";
    out.append(figure(cap, small(e.kind === "contour" ? mlccContour(e) : mlccCurve(e))));
  }
  if (r.tree) out.append(figure(r.tree.kind === "isolation_forest" ? "孤立森林第一棵树的前 3 层（随机选变量、随机切分；越早被切出来的点越异常）"
    : "随机森林第一棵树的前 3 层（叶节点颜色 = 人工对照类比例，越高越“不像在控数据”）", mlccTree(r.tree)));
  if (r.sensitivity && r.sensitivity.curves.length) {
    const lg = el("div", { class: "legend" });
    r.sensitivity.curves.forEach((c, k) => { const s = el("span", {}, `${r.sensitivity.label} = ${mlccTk(c.value)}`); s.style.setProperty("--c", color(k)); lg.append(s); });
    out.append(lg, figure(`${r.sensitivity.label}的影响：沿 ${r.sensitivity.xlab} 的相对异常分（0 = 训练集中位数，1 = 训练集 99% 分位数，虚线）`, small(mlccSens(r.sensitivity))));
  }
  if (r.contrib && r.contrib.length) {
    const c = r.contrib[0], t = r.rows ? r.rows[c.t - 1] : c.t;
    out.append(figure(c.kind === "reconstruction" ? `第 ${t} 行（第二阶段首次报警）各变量的重构误差`
      : c.kind === "additive" ? `第 ${t} 行（第二阶段首次报警）各变量的贡献 rⱼ²/vⱼ（标准化残差平方，加起来正好等于该点未平滑的异常分 ${fmt(c.score, 4)}）`
      : `第 ${t} 行（第二阶段首次报警）的变量贡献：把该变量换成在控均值后异常分下降多少（替换效应：各变量之和不等于异常分，不能按比例分摊；负值表示换成在控均值后异常分反而变大，通常是变量间的关系被破坏）`, mlccContrib(c)));
  }
  out.append(el("p", { class: "small" }, `${r.note}（${r.reference}）随机种子 ${r.seed}。`));
}

function mlccInit() {
  if (typeof document === "undefined") return;
  const host = $("mlccHost");
  if (!host) return;
  mlccBuild(host);
}
if (typeof document !== "undefined") mlccInit();
if (typeof module !== "undefined") module.exports = { mlccIso };
