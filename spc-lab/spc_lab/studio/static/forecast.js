"use strict";
// ---------------------------------------------------------------- “预测”页：趋势回归、ARIMA、指数平滑、GM(1,1)，加残差控制图
// 计算全部由本机 Python 完成（/api/stats/forecast），这里只负责表单和画图。

const FC_HELP = {
  regression: "趋势回归：y = 截距 + 趋势（线性或二次）+ 季节虚拟变量。适合趋势和季节都很规整的数据，结果最容易解释。",
  arima: "ARIMA(p,d,q)：先差分 d 次去掉趋势，再用 p 个自回归项和 q 个移动平均项描述自相关。阶数可以自动选（默认按 BIC）。",
  holt_winters: "指数平滑（Holt-Winters）：给近期数据更大权重，分别平滑水平、趋势和季节。平滑系数可以自动估计，也可以手动固定。",
  gm11: "灰色模型 GM(1,1)：适合点数少（4 个以上）、为正值、大致按指数增长的数据，常用于小样本预测。没有预测区间。",
};

function fcPlot(r) {
  const W = 760, H = 280, L = 52, R = 20, T = 14, B = 26;
  const n = r.x.length, f = r.forecast || {}, h = (f.mean || []).length, N = n + h;
  const vals = [...r.x, ...r.fitted, ...(f.mean || []), ...(f.lo || []), ...(f.hi || [])].filter(Number.isFinite);
  let lo = Math.min(...vals), hi = Math.max(...vals);
  if (hi === lo) { hi += 1; lo -= 1; }
  const pad = (hi - lo) * 0.06; hi += pad; lo -= pad;
  const X = i => L + (W - L - R) * (N === 1 ? 0.5 : i / (N - 1)), Y = v => T + (H - T - B) * (1 - (v - lo) / (hi - lo));
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img" });
  svg.append(svgEl("rect", { x: L, y: T, width: W - L - R, height: H - T - B, fill: "#fff", stroke: "#dfe5e0" }));
  roundTicks(lo, hi, 5).forEach(([v, s]) => {
    svg.append(svgEl("line", { x1: L, x2: W - R, y1: Y(v), y2: Y(v), stroke: "#eef2ef" }));
    const t = svgEl("text", { x: L - 5, y: Y(v) + 4, "text-anchor": "end" }); t.textContent = s; svg.append(t);
  });
  roundTicks(1, N, 8).map(([v]) => v).forEach(i => { if (i < 1 || i % 1) return;
    const t = svgEl("text", { x: X(i - 1), y: H - 8, "text-anchor": "middle" }); t.textContent = i; svg.append(t); });
  const path = (arr, off) => { let d = "", open = false;
    arr.forEach((v, i) => { if (!Number.isFinite(v)) { open = false; return; }
      d += `${open ? "L" : "M"}${X(i + off).toFixed(1)},${Y(v).toFixed(1)}`; open = true; });
    return d; };
  if (h) {
    const xb = X(n - 1);
    svg.append(svgEl("rect", { x: xb, y: T, width: W - R - xb, height: H - T - B, fill: "var(--orange)", "fill-opacity": 0.05 }));
    svg.append(svgEl("line", { x1: xb, x2: xb, y1: T, y2: H - B, stroke: "var(--orange)", "stroke-dasharray": "4 3" }));
    const t = svgEl("text", { x: xb + 4, y: T + 12, class: "lbl", fill: "var(--orange)" }); t.textContent = "预测"; svg.append(t);
    if (f.lo && f.hi) {
      const up = f.hi.map((v, i) => `${i ? "L" : "M"}${X(n + i).toFixed(1)},${Y(v).toFixed(1)}`).join("");
      const dn = f.lo.map((v, i) => `L${X(n + i).toFixed(1)},${Y(v).toFixed(1)}`).reverse().join("");
      svg.append(svgEl("path", { d: `${up}${dn}Z`, fill: "var(--orange)", "fill-opacity": 0.18, stroke: "none" }));
    }
  }
  svg.append(svgEl("path", { d: path(r.x, 0), fill: "none", stroke: color(0), "stroke-width": 1.3, "stroke-linejoin": "round" }));
  if (n <= 150) r.x.forEach((v, i) => svg.append(svgEl("circle", { cx: X(i), cy: Y(v), r: 1.9, fill: color(0) })));
  svg.append(svgEl("path", { d: path(r.fitted, 0), fill: "none", stroke: "var(--green)", "stroke-width": 1.3, "stroke-dasharray": "5 3" }));
  if (h) {
    const m = [r.x[n - 1], ...f.mean];
    svg.append(svgEl("path", { d: path(m, n - 1), fill: "none", stroke: "var(--orange)", "stroke-width": 1.8 }));
  }
  return svg;
}

function fcAcfPlot(acf, n) {
  const W = 760, H = 170, L = 52, R = 20, T = 12, B = 24, k = acf.length;
  const lim = 1.96 / Math.sqrt(n), top = Math.max(0.3, lim * 1.3, ...acf.map(Math.abs)) * 1.05;
  const X = i => L + (W - L - R) * (i + 0.5) / k, Y = v => T + (H - T - B) * (0.5 - v / (2 * top));
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img" });
  svg.append(svgEl("rect", { x: L, y: T, width: W - L - R, height: H - T - B, fill: "#fff", stroke: "#dfe5e0" }));
  [-top, 0, top].forEach(v => { const t = svgEl("text", { x: L - 5, y: Y(v) + 4, "text-anchor": "end" }); t.textContent = fmt(v, 2); svg.append(t); });
  svg.append(svgEl("line", { x1: L, x2: W - R, y1: Y(0), y2: Y(0), stroke: "#9aa9a0" }));
  [lim, -lim].forEach(v => svg.append(svgEl("line", { x1: L, x2: W - R, y1: Y(v), y2: Y(v), stroke: "var(--bad)", "stroke-dasharray": "5 3" })));
  acf.forEach((v, i) => {
    const out = Math.abs(v) > lim;
    svg.append(svgEl("line", { x1: X(i), x2: X(i), y1: Y(0), y2: Y(v), stroke: out ? "var(--bad)" : color(0), "stroke-width": 4 }));
    const t = svgEl("text", { x: X(i), y: H - 8, "text-anchor": "middle" }); t.textContent = i + 1; svg.append(t);
  });
  return svg;
}

function renderForecast(r, out) {
  const en = isEn();
  out.innerHTML = "";
  out.append(el("h2", {}, `${L_(r.name)}${en ? ": " : "："}${(r.input && r.input.column) || ""}`));
  const lg = el("div", { class: "legend" }); out.append(lg);
  [["观测值", color(0)], ["拟合值", "var(--green)"], ["预测值", "var(--orange)"]].forEach(([t, c]) => {
    const s = el("span", {}, t); s.style.setProperty("--c", c); lg.append(s); });
  if (r.forecast && r.forecast.lo) { const s = el("span", {}, `${fmt(r.forecast.level * 100, 1)}% 预测区间`); s.style.setProperty("--c", "var(--orange)"); lg.append(s); }
  // 预测期数为 0：只画拟合，不画未来的预测；写明这一点，免得以为预测没算出来
  const noFc = !(r.forecast && r.forecast.mean && r.forecast.mean.length) && r.input && Number(r.input.h) === 0;
  if (noFc) out.append(el("p", { class: "small fc-h0" }, en ? "Forecast horizon is 0: only the fit is shown (no future forecast)." : "预测期数为 0：只显示拟合，不做向后预测。"));
  out.append(figure(noFc ? "数据与拟合" : "数据、拟合与预测", fcPlot(r)));
  out.append(insightBlock(r.interpretation, "forecast", r));

  const m = r.metrics || {}, lb = r.ljung_box || {};
  const rows = [["数据点数", r.n], ["RMSE（均方根误差）", m.rmse], ["MAE（平均绝对误差）", m.mae],
                ["MAPE（平均绝对百分比误差，%）", m.mape], ["残差标准差", r.residual_sd]];
  if (lb.p !== null && lb.p !== undefined) rows.push([`Ljung-Box 检验（${lb.lags} 阶）`, `Q = ${fmt(lb.Q, 3)} · p = ${fmt(lb.p, 4)}`]);
  const g = r.regression || r.arima || r.holt_winters || r.gm11 || {};
  if (r.regression) rows.push(["R²", g.r2], ["调整 R²", g.adj_r2], ["F 检验 p 值", g.F_p], ["Durbin-Watson", g.durbin_watson]);
  if (r.arima) rows.push(["AIC", g.aic], ["AICc", g.aicc], ["BIC", g.bic]);
  if (r.holt_winters) rows.push(["模型", en ? g.kind_en : g.kind], ["AIC", g.aic]);
  if (r.gm11) rows.push(["后验差比 C", g.C], ["小误差概率 P", g.P], ["精度等级", en ? g.grade_en : g.grade],
                        ["平均相对误差（%）", g.mean_rel_error], ["级比检验通过比例", g.ratio_ok]);
  out.append(el("h3", {}, "拟合情况"), table(["指标", "数值"], rows, { digits: 4 }));

  const prm = r.params || [];
  if (prm.length) {
    const hasSe = prm.some(p => p.se !== undefined);
    const head = hasSe ? ["参数", "估计值", "标准误", "t", "p 值"] : ["参数", "估计值"];
    out.append(el("h3", {}, "模型参数"), table(head, prm.map(p => {
      const nm = (en && p.name_en) ? p.name_en : p.name + (p.fixed ? "（固定）" : "");
      return hasSe ? [nm, p.estimate, p.se, p.t, p.p] : [nm, p.estimate];
    }), { digits: 4 }));
  }
  if (r.arima && r.arima.candidates && r.arima.candidates.length > 1) {
    const icn = { bic: "BIC", aicc: "AICc", aic: "AIC" }[r.arima.ic] || "AIC";
    const det = el("details", {}), sm = el("summary", {}, `自动选阶：比较了 ${r.arima.candidates.length} 个候选模型（按 ${icn}，越小越好）`);
    det.append(sm, table(["模型", "AIC", "AICc", "BIC"], r.arima.candidates.map(c => [`ARIMA${Array.isArray(c.order) ? "(" + c.order.join(",") + ")" : c.order}`, c.aic, c.aicc, c.bic]), { digits: 2 }));
    out.append(det);
  }

  const f = r.forecast || {};
  if (f.mean && f.mean.length) {
    const head = f.lo ? ["期", "预测值", "下限", "上限"] : ["期", "预测值"];
    const tr = f.mean.map((v, i) => f.lo ? [f.index[i], v, f.lo[i], f.hi[i]] : [f.index[i], v]);
    const det = el("details", { open: "" }), sm = el("summary", {}, `预测值（共 ${f.mean.length} 期）`);
    det.append(sm, table(head, tr, { digits: 4 }));
    out.append(det);
  }

  out.append(el("h3", {}, "残差诊断"));
  out.append(el("p", { class: "small" }, "模型把趋势、季节和自相关去掉以后，剩下的残差应当像独立的随机噪声。对残差画单值—移动极差控制图（中心线固定为 0），报警点提示可能有模型解释不了的特殊原因。这就是“基于模型的残差控制图”，适合有自相关或趋势的过程。"));
  if (r.residual_chart) {
    r.residual_chart.panels.forEach(p => out.append(figure(isEn() ? `Residual ${p.en.toLowerCase()} chart` : `残差${p.zh}图`, ccPlot(p, { height: 210 }))));
    const flags = [];
    r.residual_chart.panels.forEach(p => p.flagged.forEach(fl => flags.push([panelTitle(p), fl.label, fl.value, fl.tests.join("、")])));
    if (flags.length) out.append(table(["图", "第几点", "残差", "触发的规则"], flags.slice(0, 50), { digits: 4 }));
  }
  if (lb.acf && lb.acf.length) out.append(figure("残差自相关（虚线为 ±1.96/√n）", fcAcfPlot(lb.acf, m.n_fitted || r.n)));
}

function fcShow() {
  const m = $("fcModel").value;
  $("fcRegBox").classList.toggle("hidden", m !== "regression");
  $("fcArimaBox").classList.toggle("hidden", m !== "arima");
  $("fcHwBox").classList.toggle("hidden", m !== "holt_winters");
  $("fcPeriodBox").classList.toggle("hidden", !(m === "regression" || (m === "holt_winters" && $("fcSeasonal").value !== "none")));
  $("fcLevelBox").classList.toggle("hidden", m === "gm11");
  $("fcHelp").textContent = FC_HELP[m] || "";
}

function fcRequest() {
  const m = $("fcModel").value;
  const req = { dataset: $("fcDs").value, column: $("fcCol").value, model: m, h: numOpt("fcH", 12),
                level: numOpt("fcLevel", 0.95), rules: $("fcRules").value };
  if ($("fcLast").value) req.last = +$("fcLast").value;
  if (m === "regression") { req.trend = $("fcTrend").value; if ($("fcPeriod").value) req.period = +$("fcPeriod").value; }
  if (m === "arima") {
    req.p = $("fcP").value; req.d = $("fcD").value; req.q = $("fcQ").value; req.max_order = numReq("fcMax"); req.ic = $("fcIc").value;
  }
  if (m === "holt_winters") {
    req.trend_hw = $("fcHwTrend").value === "1"; req.seasonal = $("fcSeasonal").value;
    // 季节周期空着时不加季节项（输入框旁就是这么写的）；以前照样带着“加法季节”发出去，除了月度示例都会报“请填写季节周期”
    if (req.seasonal !== "none" && $("fcPeriod").value) req.period = +$("fcPeriod").value;
    else req.seasonal = "none";
    ["alpha", "beta", "gamma"].forEach(k => { const v = $("fc_" + k).value; if (v !== "") req[k] = +v; });
  }
  return req;
}

async function fcRun() {
  const btn = $("fcRun"), msg = $("fcMsg");
  if (needData("fcDs", btn, msg)) return;
  busy(btn, msg, "正在计算……");
  try {
    const r = await post("/api/stats/forecast", fcRequest());
    renderForecast(r, $("fcOut"));
    msg.className = "msg"; msg.textContent = "";
  } catch (e) { fail(btn, msg, e); return; }
  btn.disabled = false;
}

function fcInit() {
  if (typeof document === "undefined" || !$("fcDs")) return;
  datasetSelect($("fcDs"), ds => {
    // 按列角色挑默认列：不把序号 / 时间列当成要预测的序列；没有合适的列就留空让用户选
    columnSelect($("fcCol"), ds, { role: "measure" });
    // 示例月度数据：默认选产量列并设好周期 12
    if (ds && /月度/.test(ds.name) && ds.numeric.includes("output")) { $("fcCol").value = "output"; if (!$("fcPeriod").value) $("fcPeriod").value = 12; }
  });
  ["fcModel", "fcSeasonal"].forEach(id => $(id).addEventListener("change", fcShow));
  $("fcRun").onclick = fcRun;
  fcShow();
  // 首次打开时，若已载入示例月度数据，默认选中它
  document.addEventListener("pageshown", e => {
    if (e.detail.name !== "forecast" || !e.detail.first || $("fcDs").dataset.picked) return;
    const d = DATASETS.find(x => /月度/.test(x.name));
    if (d) { $("fcDs").value = d.id; $("fcDs").dispatchEvent(new Event("change", { bubbles: true })); }
  });
}
if (typeof document !== "undefined") fcInit();
if (typeof module !== "undefined") module.exports = { fcPlot, fcRequest };
