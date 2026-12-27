"use strict";
// 数据体检与实证建议：选数据集和列 → 一键体检 → 红绿灯表 + 小图 + 智能解读 + 建议清单（规则 / 案例 kNN）。
// 渲染到 #healthBox（以及任何带 data-health-box 属性的元素）；样式自带（#health-style，类名都以 health- 开头）。
// 只调用本机接口：/api/health/check、/api/health/confirm、/api/health/cases；“问 AI 补充”才会调用已有的 /api/ai/explain。

const HEALTH_STATUS = { ok: ["正常", "health-ok"], warn: ["需注意", "health-warn"], bad: ["有问题", "health-bad"], info: ["说明", "health-ok"] };
const HEALTH_LAYER = { rules: "规则", knn: "案例" };
const HEALTH_KIND = { rule: "建议", preprocess: "预处理", chart: "控制图" };
const healthInstances = [];

function healthStyle() {
  if (document.getElementById("health-style")) return;
  const s = document.createElement("style");
  s.id = "health-style";
  s.textContent = `
.health-wrap h2 { display:flex; align-items:center; gap:8px; }
.health-form { display:grid; grid-template-columns:minmax(180px,1.2fr) minmax(180px,1.4fr) minmax(140px,1fr) minmax(140px,1fr); gap:10px; align-items:start; }
.health-form select[multiple] { min-height:96px; }
.health-mini { display:flex; gap:6px; margin-top:4px; }
.health-mini button { padding:2px 8px; font-size:12px; }
.health-summary { display:flex; flex-wrap:wrap; gap:10px; margin:12px 0 6px; }
.health-pill { border:1px solid var(--line); border-radius:0; padding:3px 12px; font-size:13px; background:var(--mint2); }
.health-dot { display:inline-block; width:10px; height:10px; border-radius:50%; margin-right:6px; vertical-align:middle; }
.health-ok .health-dot, .health-dot.health-ok { background:var(--good); }
.health-warn .health-dot, .health-dot.health-warn { background:var(--warn); }
.health-bad .health-dot, .health-dot.health-bad { background:var(--bad); }
.health-table td { white-space:normal; text-align:left; vertical-align:top; }
.health-table td.health-st { white-space:nowrap; }
.health-table td.health-ex { color:var(--muted); font-size:12px; max-width:420px; }
.health-plots { display:grid; grid-template-columns:repeat(auto-fit,minmax(300px,1fr)); gap:10px; margin-top:8px; }
.health-plots svg { width:100%; height:auto; }
.health-plots svg text { font-size:10px; fill:var(--text-2); }
.health-alt { background:var(--mint2); border-radius:0; padding:8px 12px; margin-top:8px; font-size:13px; }
.health-alt ul { margin:4px 0 0; padding-left:18px; }
.health-cat { margin:14px 0 4px; font-weight:600; color:var(--dark); }
.health-rec { border:1px solid var(--line); border-radius:0; padding:10px 12px; margin:8px 0; background:var(--surface); }
.health-rec.health-knn { border-color:var(--m2); background:var(--m2l); }
.health-rec-head { display:flex; gap:8px; align-items:center; flex-wrap:wrap; }
.health-rec-head b { color:var(--dark); }
.health-rec-head input { width:auto; margin:0; }
.health-badge { font-size:11px; border-radius:0; padding:0 8px; background:var(--m0l); color:var(--m0); }
.health-badge.health-l-rules { background:var(--m1l); color:var(--m1); }
.health-badge.health-l-knn { background:var(--m2l); color:var(--m2); }
.health-badge.health-p1 { background:var(--warning-bg); color:var(--warn); }
.health-rec p { margin:6px 0; font-size:13px; }
.health-why { font-size:12px; color:var(--accent-text); background:var(--mint); border-radius:0; padding:6px 8px; margin-top:4px; }
.health-chips { display:flex; flex-wrap:wrap; gap:6px; margin-top:6px; align-items:center; }
.health-chip { font-size:12px; border:1px solid var(--line); border-radius:0; padding:1px 9px; background:var(--mint2); }
.health-chip.health-cite { background:var(--warning-bg); border-color:var(--warning-border); cursor:help; }
.health-chips button { padding:2px 10px; font-size:12px; }
.health-confirm { margin-top:12px; border-top:1px solid var(--line); padding-top:10px; }
.health-confirm textarea { min-height:52px; }
.health-cases table td { white-space:normal; text-align:left; }
.health-results { margin-top:12px; border-top:1px solid var(--line); padding-top:8px; }
.health-reshead { font-size:14px; margin:0 0 4px; color:var(--dark); }
.health-reshead .pu-close { margin-left:2px; }
.health-aibox { white-space:pre-wrap; background:var(--m2l); border-radius:0; padding:10px 12px; margin-top:8px; font-size:13px; }
@media (max-width: 900px) { .health-form { grid-template-columns:1fr 1fr; } }
`;
  document.head.append(s);
}

const healthT = (o) => (o && typeof o === "object") ? (o[(typeof LANG !== "undefined" && LANG === "en") ? "en" : "zh"] || o.zh) : (o ?? "");

// ---------------------------------------------------------------- 小图（论文风格，可下载）
function healthAxes(svg, W, H, L, R, T, B, lo, hi, ticks = 4) {
  svg.append(svgEl("rect", { x: L, y: T, width: W - L - R, height: H - T - B, fill: "#fff", stroke: "#dfe5e0" }));
  const Y = v => T + (H - T - B) * (1 - (v - lo) / (hi - lo));
  roundTicks(lo, hi, ticks).forEach(([v, s]) => {
    svg.append(svgEl("line", { x1: L, x2: W - R, y1: Y(v), y2: Y(v), stroke: "#eef2ef" }));
    const t = svgEl("text", { x: L - 4, y: Y(v) + 3, "text-anchor": "end" });
    t.textContent = s;
    svg.append(t);
  });
  return Y;
}

function healthSeriesSvg(p) {
  const W = 520, H = 220, L = 46, R = 10, T = 10, B = 22;
  const ys = p.y.filter(Number.isFinite);
  let lo = Math.min(...ys), hi = Math.max(...ys);
  if (hi === lo) { hi += 1; lo -= 1; }
  const pad = (hi - lo) * 0.06; lo -= pad; hi += pad;
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img" });
  const n = p.n, X = i => L + (W - L - R) * (n <= 1 ? 0 : (i - 1) / (n - 1));
  const Y = healthAxes(svg, W, H, L, R, T, B, lo, hi);
  if (p.phase1 && p.phase1[1] > 1) {
    const x2 = X(Math.min(p.phase1[1], n));
    svg.append(svgEl("rect", { x: L, y: T, width: Math.max(0, x2 - L), height: H - T - B, fill: "var(--good)", "fill-opacity": 0.07 }));
    const t = svgEl("text", { x: L + 4, y: T + 11 }); t.textContent = "第一阶段"; svg.append(t);
  }
  (p.segments || []).forEach(s => {
    svg.append(svgEl("line", { x1: X(s.from), x2: X(s.to), y1: Y(s.mean), y2: Y(s.mean), stroke: "var(--c2)", "stroke-width": 1.4, "stroke-dasharray": "5 3" }));
  });
  (p.change_points || []).forEach(c => {
    svg.append(svgEl("line", { x1: X(c), x2: X(c), y1: T, y2: H - B, stroke: "var(--orange)", "stroke-dasharray": "4 3" }));
    const t = svgEl("text", { x: X(c) + 3, y: H - B - 4, fill: "var(--orange)" }); t.textContent = `#${c}`; svg.append(t);
  });
  const d = p.idx.map((i, k) => `${k ? "L" : "M"}${X(i).toFixed(1)},${Y(p.y[k]).toFixed(1)}`).join("");
  svg.append(svgEl("path", { d, fill: "none", stroke: "var(--c1)", "stroke-width": 1.1, "stroke-linejoin": "round" }));
  [1, Math.round(n / 2), n].forEach(i => { const t = svgEl("text", { x: X(i), y: H - 7, "text-anchor": "middle" }); t.textContent = i; svg.append(t); });
  return svg;
}

function healthAcfSvg(p) {
  const W = 520, H = 220, L = 46, R = 10, T = 10, B = 22, acf = p.acf || [], m = acf.length;
  const band = p.band || 0;
  let lo = Math.min(-band * 1.3, ...acf.map(v => v ?? 0)), hi = Math.max(band * 1.3, ...acf.map(v => v ?? 0));
  lo = Math.max(-1, Math.min(lo, -0.1)); hi = Math.min(1, Math.max(hi, 0.1));
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img" });
  const Y = healthAxes(svg, W, H, L, R, T, B, lo, hi);
  const bw = (W - L - R) / Math.max(1, m), X = k => L + bw * (k - 0.5);
  svg.append(svgEl("line", { x1: L, x2: W - R, y1: Y(0), y2: Y(0), stroke: "#9aa59d" }));
  [band, -band].forEach(b => svg.append(svgEl("line", { x1: L, x2: W - R, y1: Y(b), y2: Y(b), stroke: "var(--c3)", "stroke-dasharray": "5 3" })));
  acf.forEach((v, i) => {
    const k = i + 1, out = Math.abs(v) > band;
    svg.append(svgEl("rect", { x: X(k) - bw * 0.3, width: bw * 0.6, y: Math.min(Y(0), Y(v)), height: Math.abs(Y(v) - Y(0)),
      fill: out ? "var(--c5)" : "var(--c1)", "fill-opacity": 0.85 }));
    if (k === 1 || k % 5 === 0) { const t = svgEl("text", { x: X(k), y: H - 7, "text-anchor": "middle" }); t.textContent = k; svg.append(t); }
  });
  const t = svgEl("text", { x: W - R - 4, y: T + 11, "text-anchor": "end", fill: "var(--c3)" });
  t.textContent = `±1.96/√n = ±${band.toFixed(3)}`; svg.append(t);
  return svg;
}

function healthHistSvg(p) {
  const W = 520, H = 220, L = 46, R = 10, T = 10, B = 22, h = p.hist, e = h.edges, c = h.counts;
  const n = c.reduce((a, b) => a + b, 0), lo = e[0], hi = e[e.length - 1], bw = (hi - lo) / c.length;
  const dens = x => p.sd > 0 ? n * bw * Math.exp(-0.5 * ((x - p.mean) / p.sd) ** 2) / (p.sd * Math.sqrt(2 * Math.PI)) : 0;
  const top = Math.max(...c, dens(p.mean)) * 1.08 || 1;
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img" });
  const Y = healthAxes(svg, W, H, L, R, T, B, 0, top);
  const X = v => L + (W - L - R) * (v - lo) / (hi - lo || 1);
  c.forEach((k, i) => svg.append(svgEl("rect", { x: X(e[i]) + 0.5, width: Math.max(0, X(e[i + 1]) - X(e[i]) - 1), y: Y(k), height: Y(0) - Y(k),
    fill: "var(--c1)", "fill-opacity": 0.55 })));
  if (p.sd > 0) {
    const pts = []; for (let k = 0; k <= 80; k++) { const x = lo + (hi - lo) * k / 80; pts.push(`${k ? "L" : "M"}${X(x).toFixed(1)},${Y(dens(x)).toFixed(1)}`); }
    svg.append(svgEl("path", { d: pts.join(""), fill: "none", stroke: "var(--c2)", "stroke-width": 1.5 }));
  }
  roundTicks(lo, hi, 5).forEach(([v, s]) => { const t = svgEl("text", { x: X(v), y: H - 7, "text-anchor": "middle" }); t.textContent = s; svg.append(t); });
  return svg;
}

// ---------------------------------------------------------------- 一个体检面板
let HEALTH_SEQ = 0;
function healthPanel(root) {
  const ui = {};
  const hid = "health" + (++HEALTH_SEQ);   // 给结果区、按钮、设置区编号：登记进 resultstate.js（体检结果跟着设置标旧）
  root.innerHTML = "";
  root.classList.add("health-wrap");
  const title = el("h2", {}, "数据体检与实证建议");
  root.append(title);
  root.append(el("p", { class: "small" }, "检查样本量、缺失、离群点、分布形状、自相关、平稳性、多元共线、阶段性变化和离散性，" +
    "再按规则给出预处理、对比的控制图、第一 / 第二阶段划分、控制限和评价方式的建议。全部在本机计算，不联网。"));
  const form = el("div", { class: "health-form", id: hid + "Form" });
  const mk = (label, node, extra) => { const d = el("div"); d.append(labelFor(label, node), node); if (extra) d.append(extra); form.append(d); return node; };
  ui.ds = mk("数据集", el("select", { "aria-label": "体检的数据集" }));
  ui.cols = el("select", { multiple: "multiple", "aria-label": "数值列" });
  const mini = el("div", { class: "health-mini" });
  const all = el("button", { type: "button" }, "全选"), none = el("button", { type: "button" }, "清空");
  mini.append(all, none, el("span", { class: "small" }, "默认勾选测量列；全不选 = 全部数值列"));
  mk("数值列（可多选）", ui.cols, mini);
  ui.time = mk("时间列", el("select", { "aria-label": "时间列" }));
  ui.label = mk("标签列（故障标记）", el("select", { "aria-label": "标签列" }));
  root.append(form);
  const act = el("div", { class: "actions" });
  ui.run = el("button", { class: "primary", id: hid + "Run" }, "一键体检");
  act.append(ui.run);
  root.append(act);
  ui.msg = el("div", { class: "msg" }); root.append(ui.msg);
  // 体检结果放在一个可以收起、可以清除的区域里（结果很长，看完要能收起来）
  ui.resBox = el("div", { class: "health-results hidden" });
  ui.resHead = el("h3", { class: "health-reshead" }, "体检结果");
  ui.out = el("div", { id: hid + "Out" });
  ui.resBox.append(ui.resHead, ui.out);
  ui.key = hid;
  if (typeof ResultState !== "undefined" && ResultState.register)
    ResultState.register({ key: hid, page: "data", out: hid + "Out", btns: [hid + "Run"], forms: [hid + "Form"],
      head: () => { const o = ui.ds.selectedOptions && ui.ds.selectedOptions[0]; return o ? o.textContent.replace(/[（(]\d+\s*行[）)]$/, "").trim() : ""; } });
  root.append(ui.resBox);
  ui.cases = el("div", { class: "health-cases small", style: "margin-top:var(--sp3)" }); root.append(ui.cases);

  const fillCols = (ds) => {
    const keepCols = [...ui.cols.selectedOptions].map(o => o.value), keepT = ui.time.value, keepL = ui.label.value;
    ui.cols.innerHTML = ""; ui.time.innerHTML = ""; ui.label.innerHTML = "";
    [[ui.time, "（按列名自动识别）"], [ui.label, "（按列名自动识别）"]].forEach(([s, t]) => {
      s.append(el("option", { value: "__auto" }, t), el("option", { value: "" }, "（不用）"));
    });
    if (!ds) return;
    // 数值列标出列角色；默认只勾“测量”列（序号、时间、编号这类数值列不当测量变量）
    const role = (c) => (typeof colRole === "function" ? colRole(ds, c) : "measure");
    const rn = (c) => (typeof colRoleName === "function" && (ds.roles || role(c) !== "measure") ? colRoleName(role(c)) : "");
    ds.numeric.forEach(c => ui.cols.append(el("option", { value: c, "data-role": role(c) }, rn(c) ? `${c} · ${rn(c)}` : c)));
    ds.columns.forEach(c => { ui.time.append(el("option", { value: c }, c)); ui.label.append(el("option", { value: c }, c)); });
    const kept = keepCols.filter(c => ds.numeric.includes(c));
    [...ui.cols.options].forEach(o => { if (kept.length ? kept.includes(o.value) : ["measure", "count"].includes(o.getAttribute("data-role"))) o.selected = true; });
    if ([...ui.time.options].some(o => o.value === keepT)) ui.time.value = keepT;
    if ([...ui.label.options].some(o => o.value === keepL)) ui.label.value = keepL;
  };
  datasetSelect(ui.ds, fillCols);
  const touched = () => { if (typeof ResultState !== "undefined" && ResultState.touched) ResultState.touched(ui.cols); };
  all.onclick = () => { [...ui.cols.options].forEach(o => { o.selected = true; }); touched(); };
  none.onclick = () => { [...ui.cols.options].forEach(o => { o.selected = false; }); touched(); };

  const request = () => {
    const req = { dataset: ui.ds.value };
    const cols = [...ui.cols.selectedOptions].map(o => o.value);
    if (cols.length) req.columns = cols;
    if (ui.time.value !== "__auto") req.time_col = ui.time.value;
    if (ui.label.value !== "__auto") req.label_col = ui.label.value;
    return req;
  };
  ui.run.onclick = async () => {
    if (!ui.ds.value) { fail(ui.run, ui.msg, new Error(DATASETS.length ? tr("请先选择数据集") : zhEn("还没有数据：先导入一份，或载入示例数据。", "No data yet: import a file or load the sample data."))); return; }
    busy(ui.run, ui.msg, "正在体检……");
    const req = request();
    try {
      const res = await post("/api/health/check", req);
      ui.req = req; ui.res = res;
      healthRender(ui);
      ui.msg.textContent = `体检完成：${res.metrics.n_rows} 行、${res.metrics.dim} 个数值列` +
        (res.auto && (res.auto.time_col || res.auto.label_col) ? `（自动识别：${[res.auto.time_col && "时间列「" + res.auto.time_col + "」", res.auto.label_col && "标签列「" + res.auto.label_col + "」"].filter(Boolean).join("，")}）` : "") +
        // 没选列时自动去掉的日期分量、编号、时间列（不是过程变量）
        ((res.excluded_cols || []).length ? `；没有计入：${res.excluded_cols.map(e => e.column).join("、")}（不是过程变量，可在“数值列”里选上）` : "") + "。";
      ui.run.disabled = false;
    } catch (e) { fail(ui.run, ui.msg, e); }
  };
  ui.useDataset = (id) => { ui.ds.value = id; ui.ds.dispatchEvent(new Event("change", { bubbles: true })); ui.run.click(); };
  healthCases(ui);
  document.addEventListener("langchange", () => { if (ui.res && root.isConnected) healthRender(ui); });
  // 整个体检面板：点标题收起 / 展开（记在本地）；结果区：单独收起，或清除
  if (typeof makeCollapsible === "function") {
    ui.panelUi = makeCollapsible(root, { header: title, key: "health:panel" });
    ui.resUi = makeCollapsible(ui.resBox, { header: ui.resHead });
    ui.resHead.append(closeButton(() => healthClear(ui), "清除结果"));
  }
  return ui;
}

function healthClear(ui) {
  ui.res = null; ui.req = null;
  ui.out.innerHTML = "";
  if (ui.resBox) ui.resBox.classList.add("hidden");
  ui.msg.className = "msg"; ui.msg.textContent = "";
}

function healthRender(ui) {
  const res = ui.res, out = ui.out;
  out.innerHTML = "";
  if (ui.resBox) ui.resBox.classList.remove("hidden");
  if (ui.panelUi) ui.panelUi.set(true, false);   // 刚算完：面板和结果都展开（不改记住的状态）
  if (ui.resUi) ui.resUi.set(true, false);
  // ---- 红绿灯汇总
  const cnt = { ok: 0, warn: 0, bad: 0 };
  res.checks.forEach(c => { cnt[c.status] = (cnt[c.status] || 0) + 1; });
  const sum = el("div", { class: "health-summary" });
  // 英文按数量取单复数（漏译清单 D：“1 need attention”）；本页切换语言时整页重画，所以这里直接按当前语言写
  const pillEn = { ok: () => "OK", warn: n => (n === 1 ? "needs attention" : "need attention"), bad: () => "with problems" };
  [["ok", "项正常"], ["warn", "项需注意"], ["bad", "项有问题"]].forEach(([k, t]) => {
    const pill = el("span", { class: "health-pill " + HEALTH_STATUS[k][1] });
    const n = cnt[k] || 0;
    pill.append(el("span", { class: "health-dot" }), document.createTextNode(zhEn(`${n} ${t}`, `${n} ${pillEn[k](n)}`)));
    sum.append(pill);
  });
  const p1 = res.metrics.phase1;
  sum.append(el("span", { class: "health-pill" }, `建议第一阶段：第 1–${p1.end} 行（${p1.length} 个可用观测）`));
  out.append(sum);
  const rows = res.checks.map(c => {
    const st = el("span", { class: HEALTH_STATUS[c.status][1] });
    st.append(el("span", { class: "health-dot" }), document.createTextNode(HEALTH_STATUS[c.status][0]));
    return [healthT(c.name), st, healthT(c.value), healthT(c.explain)];
  });
  const tb = table(["检查项", "状态", "结果", "含义与处理"], rows, { left: 4 });
  tb.classList.add("health-table");
  [...tb.querySelectorAll("tr")].forEach(tr => { const td = tr.children; if (td.length === 4 && td[1].tagName === "TD") { td[1].classList.add("health-st"); td[1].classList.remove("left"); td[3].classList.add("health-ex"); } });
  // 状态列去掉 table() 给前 4 列加的 left：结果区通用的 td.left 规则（white-space:normal; overflow-wrap:anywhere）比本页的 nowrap 更具体，
  // 英文里 Problem / Attention 会在词中间折开（漏译清单 A）；本页 .health-table td 已经左对齐
  const sc = el("div", { class: "scroll" }); sc.append(tb); out.append(sc);

  // ---- 小图
  const names = Object.keys(res.plots || {});
  if (names.length) {
    const head = el("div", { class: "row", style: "align-items:end;margin-top:var(--sp3)" });
    const pick = el("select", { "aria-label": "作图的列" });
    names.forEach(n => pick.append(el("option", { value: n }, n)));
    const d1 = el("div"); d1.append(labelFor("作图的列", pick), pick); head.append(d1, el("div"));
    out.append(head);
    const plots = el("div", { class: "health-plots" }); out.append(plots);
    const draw = () => {
      plots.innerHTML = "";
      const p = res.plots[pick.value];
      plots.append(figure(`${pick.value}：序列、第一阶段与变化点`, healthSeriesSvg(p)),
                   figure(`${pick.value}：直方图与正态曲线`, healthHistSvg(p)),
                   figure(`${pick.value}：自相关函数（ACF）`, healthAcfSvg(p)));
    };
    pick.onchange = draw; draw();
  }

  // ---- 智能解读
  out.append(el("h2", { style: "margin-top:var(--sp3)" }, "智能解读"));
  out.append(insightBlock(res.interpretation, "health", Object.assign({}, res.ai_summary, { interpretation: res.interpretation })));
  const alt = healthT(res.interpretation).alt;
  if (alt && alt.length) {
    const a = el("details", { class: "health-alt" });
    a.append(el("summary", {}, "另一种说法（写论文时可换着用）"));
    const ul = el("ul"); alt.forEach(s => ul.append(el("li", {}, s))); a.append(ul);
    out.append(a);
  }

  // ---- 建议
  healthAdvice(ui);
}

function healthGo(ui, page, ccChart) {
  goPage(page);
  const tab = document.getElementById("tab-" + page);
  if (tab && ui.res) {
    const sel = tab.querySelector("select[data-ds]");
    if (sel && [...sel.options].some(o => o.value === ui.res.input.dataset)) { sel.value = ui.res.input.dataset; sel.dispatchEvent(new Event("change", { bubbles: true })); }
  }
  if (page === "cc" && ccChart) {
    const c = document.getElementById("ccChart");
    if (c && [...c.options].some(o => o.value === ccChart)) { c.value = ccChart; c.dispatchEvent(new Event("change", { bubbles: true })); }
  }
}

function healthRecCard(ui, a, checks) {
  const card = el("div", { class: "health-rec" });
  const head = el("div", { class: "health-rec-head" });
  const cb = el("input", { type: "checkbox", "aria-label": "采纳这条建议" }); cb.checked = true;
  checks.push([cb, a]);
  head.append(cb, el("b", {}, healthT(a).title));
  head.append(el("span", { class: "health-badge health-l-" + a.layer }, HEALTH_LAYER[a.layer] || a.layer));
  if (a.priority === 1) head.append(el("span", { class: "health-badge health-p1" }, "优先"));
  if (a.knn_support) head.append(el("span", { class: "health-badge health-l-knn", title: "相似案例中采纳这条建议的加权比例" }, `相似案例采纳 ${Math.round(a.knn_support * 100)}%`));
  card.append(head, el("p", {}, healthT(a).action));
  const why = el("details"); why.append(el("summary", { class: "small" }, "为什么"), el("div", { class: "health-why" }, healthT(a).why));
  card.append(why);
  const chips = el("div", { class: "health-chips" });
  (a.charts || []).forEach(c => chips.append(el("span", { class: "health-chip", title: "控制图库：" + c.key }, c.title)));
  (a.cc_charts || []).forEach(c => chips.append(el("span", { class: "health-chip", title: "质量控制图页：" + c.key }, c.title)));   // 图名“P 图”等的英文在 i18n.js 的对照表里
  (a.cites || []).forEach(c => chips.append(el("span", { class: "health-chip health-cite", title: `${c.title}（知识卡 docs/knowledge/papers/${c.id}.md）` }, `文献 ${c.id} · ${c.year}`)));
  (a.pages || []).forEach(p => {
    const b = el("button", { type: "button" }, zhEn(`去「${p.zh}」`, `Go to ${p.en || p.zh}`));
    b.onclick = () => healthGo(ui, p.key, p.key === "cc" && a.cc_charts && a.cc_charts.length ? a.cc_charts[0].key : null);
    chips.append(b);
  });
  if (chips.childNodes.length) card.append(chips);
  return card;
}

// 建议简表“建议对比的图”“评价指标”两格：中文用顿号，英文用逗号加空格，指标写成人能读的名称（漏译清单第 4 条）
const HEALTH_METRICS = { detection_delay: ["检测延迟", "detection delay"], false_alarm_rate: ["误报率", "false-alarm rate"],
  missed_detection: ["漏检", "missed detections"] };
function healthMetrics(list) {
  const names = (list || []).map(k => HEALTH_METRICS[k] || [k, k]);
  const en = names.map(n => n[1]).join(", ");
  return zhEn(names.map(n => n[0]).join("、"), en ? en[0].toUpperCase() + en.slice(1) : "");
}
function healthBench(pl) {
  const b = pl.benchmarks || [], c = pl.cc_charts || [];
  return zhEn(b.join("、") + (c.length ? "；控制图页：" + c.join("、") : ""),
              b.join(", ") + (c.length ? (b.length ? "; " : "") + "Control charts page: " + c.join(", ") : ""));
}

function healthAdvice(ui) {
  const res = ui.res, adv = res.advice, out = ui.out;
  out.append(el("h2", { style: "margin-top:var(--sp4)" }, "实证分析建议"));
  out.append(el("p", { class: "small" }, healthT(adv.note) + (adv.cards_available ? "" : " 没有找到文献知识卡目录，引用已略去。")));
  const pl = adv.plan;
  if (pl) {
    out.append(table(["第一阶段", "第二阶段", "目标 ARL₀", "建议对比的图", "评价指标"], [[
      `第 ${pl.phase1[0]}–${pl.phase1[1]} 行`, pl.phase2 ? `第 ${pl.phase2[0]}–${pl.phase2[1]} 行` : "—", pl.target_arl0,
      healthBench(pl), healthMetrics(pl.metrics)]], { left: 5 }));
  }
  const checks = [];
  let cat = null;
  (adv.rules || []).forEach(a => {
    if (a.category !== cat) { cat = a.category; out.append(el("div", { class: "health-cat" }, healthT(a.category_name))); }
    out.append(healthRecCard(ui, a, checks));
  });
  if ((adv.knn || []).length) {
    out.append(el("div", { class: "health-cat" }, "相似案例（kNN 元学习器）另外推荐"));
    adv.knn.forEach(it => {
      const card = el("div", { class: "health-rec health-knn" });
      const head = el("div", { class: "health-rec-head" });
      const cb = el("input", { type: "checkbox", "aria-label": "采纳这条建议" }); cb.checked = false;
      checks.push([cb, { id: it.key, kind: it.kind, layer: "knn" }]);
      head.append(cb, el("b", {}, healthT(it.label) || it.key), el("span", { class: "health-badge health-l-knn" }, "案例"),
                  el("span", { class: "health-badge" }, `${HEALTH_KIND[it.kind] || it.kind} · 得票 ${Math.round(it.score * 100)}%（${it.votes} 个近邻）`));
      card.append(head); out.append(card);
    });
  }
  if ((adv.neighbours || []).length) {
    const d = el("details"); d.append(el("summary", { class: "small" }, `最相似的 ${adv.neighbours.length} 个历史案例`));
    d.append(table(["数据集", "距离", "当时的结果备注"], adv.neighbours.map(n => [n.dataset || "—", n.distance, n.outcome || "—"]), { left: 1 }));
    out.append(d);
  }
  // ---- 采纳 + 问 AI
  const box = el("div", { class: "health-confirm" });
  box.append(el("label", {}, "结果备注（可不填，例如“残差 EWMA 效果最好”）"));
  const note = el("textarea", { maxlength: "500" }); box.append(note);
  const act = el("div", { class: "actions" });
  // 结果是旧的（设置改过还没重新体检）时不可点：和“加入报告”一样由 resultstate.js 管（data-export）
  const ok = el("button", { class: "primary", "data-export": "1" }, "采纳这些建议");
  const ai = el("button", {}, "问 AI 补充");
  act.append(ok, ai); box.append(act);
  const msg = el("div", { class: "msg" }); box.append(msg);
  const aiBox = el("div", { class: "health-aibox hidden" }); box.append(aiBox);
  box.append(el("p", { class: "small" }, "“采纳”会把这份数据的元特征（样本量、自相关、偏度等统计摘要，不含原始数据）和你勾选的建议存成一条本机案例；" +
    "满 10 条后，相似数据集会参考你过去的选择。“问 AI 补充”只发送统计摘要和建议编号，需要先在“AI 助手”页设置。"));
  out.append(box);
  ok.onclick = async () => {
    const chosen = checks.filter(([cb]) => cb.checked).map(([, a]) => a);
    const choices = { rules: [], preprocess: [], charts: [], outcome: note.value.trim() };
    chosen.forEach(a => {
      if (a.layer === "knn") {
        (a.kind === "chart" ? choices.charts : a.kind === "preprocess" ? choices.preprocess : choices.rules).push(a.id);
        return;
      }
      choices.rules.push(a.id);
      if (a.category === "preprocess") choices.preprocess.push(a.id);
      (a.charts || []).forEach(c => choices.charts.push(c.key));
      (a.cc_charts || []).forEach(c => choices.charts.push(c.key));
    });
    choices.charts = [...new Set(choices.charts)];
    if (!choices.rules.length && !choices.charts.length && !choices.preprocess.length) { msg.className = "msg err"; msg.textContent = "请至少勾选一条建议"; return; }
    busy(ok, msg, "正在保存……");
    try {
      const r = await post("/api/health/confirm", Object.assign({}, ui.req, { meta: res.meta, choices }));
      ok.disabled = false;
      msg.textContent = `已存为案例（共 ${r.n_cases} 条）` + (r.n_cases < r.min_cases ? `；再积累 ${r.min_cases - r.n_cases} 条后启用 kNN 元学习器。` : "；下次体检相似数据时 kNN 会参考它。");
      healthCases(ui);
    } catch (e) { fail(ok, msg, e); }
  };
  ai.onclick = async () => {
    busy(ai, msg, "正在请 AI 补充……");
    try {
      const r = await post("/api/ai/explain", { kind: "health", lang: (typeof LANG !== "undefined" ? LANG : "zh"),
        result: Object.assign({}, res.ai_summary, { interpretation: res.interpretation }) });
      aiBox.textContent = "";
      if (typeof closeButton === "function") aiBox.append(cornerClose(aiBox, closeButton(() => aiBox.classList.add("hidden"))));
      aiBox.append(el("span", {}, r.text || "（AI 没有给出文字）"));
      aiBox.classList.remove("hidden");
      msg.className = "msg"; msg.textContent = r.note || "以下由 AI 根据统计摘要写成，只作补充，请核对。";
      ai.disabled = false;
    } catch (e) { fail(ai, msg, e); }
  };
}

async function healthCases(ui) {
  const box = ui.cases;
  try {
    const r = await post("/api/health/cases", { action: "list", limit: 50 });
    box.innerHTML = "";
    box.append(document.createTextNode(`案例库：${r.n_cases} 条（满 ${r.min_cases} 条启用 kNN）。`));
    if (!r.n_cases) return;
    const view = el("button", { class: "btn-small", type: "button" }, "查看");
    const clear = el("button", { class: "btn-small", type: "button" }, "清空");
    box.append(" ", view, " ", clear);
    const list = el("div", { class: "hidden scroll" }); box.append(list);
    view.onclick = () => {
      list.classList.toggle("hidden");
      view.textContent = list.classList.contains("hidden") ? "查看" : "收起列表";
      if (!list.classList.contains("hidden")) {
        list.innerHTML = "";
        list.append(table(["时间", "数据集", "采纳的建议", "控制图", "备注"], r.cases.map(c => [
          new Date((c.time || 0) * 1000).toLocaleString(), c.dataset || "—", (c.rules || []).join("、"), (c.charts || []).join("、"), c.outcome || "—"]), { left: 5 }));
      }
    };
    clear.onclick = async () => {
      if (!window.confirm(`清空全部 ${r.n_cases} 条案例？清空后 kNN 元学习器需要重新积累。`)) return;
      await post("/api/health/cases", { action: "clear" });
      healthCases(ui);
    };
  } catch (e) { box.textContent = ""; }
}

function healthInit() {
  healthStyle();
  const roots = [document.getElementById("healthBox"), ...document.querySelectorAll("[data-health-box]")].filter(Boolean);
  roots.forEach(root => {
    if (root.dataset.healthReady) return;
    root.dataset.healthReady = "1";
    healthInstances.push(healthPanel(root));
  });
}

// 供其他页面调用：选中某个数据集并立即体检（例如“数据”页的“用它分析…”菜单）
function healthUseDataset(id) {
  if (!healthInstances.length) healthInit();
  if (healthInstances[0]) healthInstances[0].useDataset(id);
}
