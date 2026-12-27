"use strict";
// 多图对比页的故障定位（cmp.js 在结果里调用这里的函数）：
// - 几种定位方法（条件排序、边际排序、每张神经网络图的“网络变量贡献”）在同一张图的同一次报警、同一段数据上
//   给变量排序，并排列出首位 / 前三位正确率（论文表 4 的做法）；
// - 带标签数据：每段故障报警时的前三名；
// - 因果模型当过程时可以再选几个根因（同一故障同时加在这些变量上）。
// 计算在 studio/locrank.py（compare.py、causal_sim.py 调用）。

const cmpLocPct = v => (v === null || v === undefined || !Number.isFinite(+v)) ? "—" : (100 * v).toFixed(1) + "%";
const cmpLocName = m => zhEn(m.label, m.label_en || m.label);
// 变量名：因果模型过程用模型里的名字，“单条路径与 ARL”页的过程用 x1、x2……
const cmpLocVars = (r, loc) => loc.variables || r.columns || Array.from({ length: r.dim || 0 }, (_, k) => `x${k + 1}`);

// 蒙特卡洛：定位方法比较表 + 主方法下各变量进前三名的次数
function cmpLocSim(r, out) {
  const loc = r.localization;
  if (!loc || !loc.methods || !loc.by_delta || !loc.by_delta.length) return;
  const ms = loc.methods, vars = cmpLocVars(r, loc), p = vars.length;
  const sec = el("div", { id: "cmpLocMethods" });
  sec.append(el("h2", { style: "margin-top:var(--sp3)" }, zhEn("定位方法比较：首位 / 前三位正确率", "Localization methods compared: top-1 / top-3 accuracy")));
  const truth = (loc.true_names && loc.true_names.length ? loc.true_names : (loc.true_vars || []).map(k => `x${k}`)).join(zhEn("、", ", "));
  const guess1 = p ? 1 / p : null, guess3 = p ? Math.min(3, p) / p : null;
  sec.append(el("p", { class: "small" }, zhEn(
    `所有定位方法用同一张图的同一次报警、同一段数据给变量排序：首位 = 排第一的是根因（${truth || "没有可核对的根因"}）；前三位 = 前三名里有根因。`
      + `故障前已经误报的路径不计（与 CED 同一口径）。随机猜的首位、前三位正确率分别是 ${cmpLocPct(guess1)}、${cmpLocPct(guess3)}。`
      + (ms.some(m => m.key.startsWith("net:")) ? "网络变量贡献：网络在每个时刻按变量拆开的统计量（各变量之和 = 网络的统计量），对每个变量做同样的 EWMA（λ=0.2）后排序。" : "对比的图里有自建网络、自编码器等神经网络图时，这里还会多出“网络变量贡献”一列。"),
    `Every method ranks the variables at the same alarm of the same chart on the same data: top-1 = the first-ranked variable is a root cause (${truth || "no root cause to check"}); top-3 = a root cause is among the first three. `
      + `Paths with a false alarm before the fault are left out (as for the CED). Random guessing gives ${cmpLocPct(guess1)} top-1 and ${cmpLocPct(guess3)} top-3. `
      + (ms.some(m => m.key.startsWith("net:")) ? "Network variable contributions: the network statistic split by variable at each time (the parts add up to the statistic), smoothed per variable by the same EWMA (λ = 0.2), then ranked." : "When the compared charts include neural-network charts (custom network, autoencoders), a “network variable contributions” column is added.")
  )));
  // 一行一种方法（方法名长、方法可能多，横着排会把表撑得很宽）；同一偏移、同一张报警图的几行只在第一行写偏移和图名
  const head = [zhEn("偏移", "Shift"), zhEn("报警的图", "Alarm chart"), zhEn("用于定位的报警", "Alarms used"), zhEn("定位方法", "Localization method"),
                zhEn("首位正确率", "Top-1 accuracy"), zhEn("前三位正确率", "Top-3 accuracy")];
  const rows = [];
  loc.by_delta.forEach(d => d.charts.forEach((c, i) => {
    const bm = c.by_method || {};
    ms.forEach((m, k) => {
      const v = bm[m.key] || {};
      rows.push([k ? "" : `δ=${d.delta}`, k ? "" : chartName(r.results[i]),
        k ? "" : (c.false_alarm_before_tau ? zhEn(`${c.alarmed}（另 ${c.false_alarm_before_tau} 条故障前误报，不计）`, `${c.alarmed} (plus ${c.false_alarm_before_tau} false alarms before the fault, left out)`) : String(c.alarmed)),
        cmpLocName(m), v.checked ? cmpLocPct(v.top1) : "—", v.checked ? cmpLocPct(v.top3) : "—"]);
    });
  }));
  const tb = table(head, rows, { left: 4, wrap: [1, 3] });
  tb.setAttribute("aria-label", zhEn("定位方法比较", "Localization methods compared"));
  sec.append(tb);
  if (loc.trivial) sec.append(el("p", { class: "small" }, zhEn("所有变量都偏移，正确率没有参考价值。", "All variables shift, so accuracy is not informative.")));
  // 主方法：每个变量进前三名的次数
  const main = ms.find(m => m.key === loc.method) || ms[0];
  const det = el("details", { class: "help" });
  det.append(el("summary", {}, zhEn(`前三名里各变量出现的次数（${cmpLocName(main)}）`, `How often each variable is in the top three (${cmpLocName(main)})`)));
  const r3 = [];
  loc.by_delta.forEach(d => d.charts.forEach((c, i) => r3.push([`δ=${d.delta}`, chartName(r.results[i]), c.alarmed, ...(c.picked_top3 || vars.map(() => "—"))])));
  det.append(table([zhEn("偏移", "Shift"), zhEn("报警的图", "Alarm chart"), zhEn("报警次数", "Alarms")].concat(vars.map(v => zhEn(`${v} 进前三`, `${v} in top 3`))), r3, { left: 2 }));
  sec.append(det);
  out.append(sec);
}

// 带标签数据：各图 × 各定位方法的首位 / 前三位正确率，每段故障报警时的前三名
function cmpLocLabeled(r, out) {
  const lm = r.loc_methods;
  if (!lm || !lm.methods) return;
  const res = r.results.filter(x => x.localization);
  if (!res.length) return;
  const ms = lm.methods;
  const sec = el("div", { id: "cmpLocMethods" });
  sec.append(el("h2", { style: "margin-top:var(--sp3)" }, zhEn("故障定位：各方法的首位 / 前三位正确率", "Fault localization: top-1 / top-3 accuracy of each method")));
  sec.append(el("p", { class: "small" }, zhEn(
    "每段故障取这张图在段内的第一次报警，所有定位方法在同一时刻、同一段数据上给变量排序。首位 = 排第一的是故障变量列写的变量；前三位 = 前三名里有它（一格写了几个变量时，判到其中任何一个算对）。"
      + (r.cause_column ? "" : "没有选故障变量列，只给各段的前三名，不算正确率。"),
    "Each fault segment uses the chart's first alarm inside it, and every method ranks the variables at that moment on the same data. Top-1 = the first-ranked variable is the one named in the cause column; top-3 = it is among the first three (when a cell names several variables, any of them counts)."
      + (r.cause_column ? "" : " No cause column was chosen, so only the top three of each segment are shown, without accuracy."))));
  if (r.cause_column) {
    const rows = [];
    res.forEach(x => ms.forEach((m, k) => {
      const v = (x.localization.by_method || {})[m.key] || {};
      rows.push([k ? "" : chartName(x), k ? "" : String(x.localization.checked), cmpLocName(m), v.checked ? cmpLocPct(v.top1) : "—", v.checked ? cmpLocPct(v.top3) : "—"]);
    }));
    sec.append(table([zhEn("报警的图", "Alarm chart"), zhEn("核对的故障段", "Segments checked"), zhEn("定位方法", "Localization method"),
                      zhEn("首位正确率", "Top-1 accuracy"), zhEn("前三位正确率", "Top-3 accuracy")], rows, { left: 3, wrap: [0, 2] }));
  }
  const main = ms.find(m => m.key === lm.method) || ms[0];
  const det = el("details", { class: "help", open: "" });
  det.append(el("summary", {}, zhEn(`每段故障报警时的前三名（${cmpLocName(main)}）`, `Top three at each segment's alarm (${cmpLocName(main)})`)));
  const segs = r.results[0].segments.slice(0, 40);
  det.append(table([zhEn("故障段（行）", "Fault segment (rows)")].concat(r.cause_column ? [zhEn("故障变量列", "Cause column")] : [], r.results.map(x => chartName(x))),
    segs.map((s, k) => [`${s.start}–${s.end}`].concat(r.cause_column ? [(r.results.map(x => x.segments[k]).find(q => q.loc_truth !== undefined) || {}).loc_truth || "—"] : [],
      r.results.map(x => { const q = x.segments[k]; return q && q.detected && q.loc_top3 ? q.loc_top3.join(" > ") : zhEn("漏检", "missed"); }))), { left: 1 }));
  if (r.results[0].segments.length > 40) det.append(el("p", { class: "small" }, zhEn(`只列前 40 段（共 ${r.n_segments} 段）。`, `Only the first 40 of ${r.n_segments} segments are listed.`)));
  sec.append(det);
  out.append(sec);
}

// ================================================================ 因果模型当过程：再选几个根因
// 主根因仍是 cmpCsRoot；这里多选的变量和它一起当根因（同一类型、δ、τ 同时加在每个根因上）
function cmpCsExtraRoots(root) {
  const sel = $("cmpCsRoots"); if (!sel) return [];
  return [...sel.selectedOptions].map(o => o.value).filter(v => v && v !== root).slice(0, 9);
}

function cmpCsRootsFill() {
  const sel = $("cmpCsRoots"), src = $("cmpCsRoot"); if (!sel || !src) return;
  const keep = new Set([...sel.selectedOptions].map(o => o.value));
  sel.innerHTML = "";
  [...src.options].forEach(o => { if (!o.value) return; const n = el("option", { value: o.value }, o.value); if (keep.has(o.value) && o.value !== src.value) n.selected = true; sel.append(n); });
}

(function cmpLocInit() {
  const src = $("cmpCsRoot");
  if (src && typeof MutationObserver !== "undefined") new MutationObserver(cmpCsRootsFill).observe(src, { childList: true });
  if (src) src.addEventListener("change", cmpCsRootsFill);
  if ($("cmpCsRoots")) $("cmpCsRoots").addEventListener("change", () => { if (typeof cmpCsSummary === "function") cmpCsSummary(); });
  // 因果模型当过程、监控几个变量时也能设置定位（cmp.js 的 cmpSync 只看“单条路径与 ARL”页的变量个数）
  const locBox = () => { const b = $("cmpLocBox"); if (b && typeof cmpCsOn === "function" && cmpCsOn()) b.classList.remove("hidden"); };
  if ($("cmpProc")) $("cmpProc").addEventListener("change", locBox);
})();

if (typeof I18N_DICT !== "undefined") Object.entries({
  "网络变量贡献（参与对比的第一张神经网络图）": "Network variable contributions (the first neural-network chart compared)",
  "条件排序（考虑变量相关）": "Conditional ranking (accounts for correlation)", "边际排序（只看各变量自己）": "Marginal ranking (each variable on its own)",
  "同时加在这些变量上（可多选，可不选）": "Also apply it to these variables (several allowed, optional)",
  "前三位正确率": "Top-3 accuracy", "前三名": "Top three",
  "＋ 再加一个故障": "+ Add another fault", "删掉这个故障": "Remove this fault", "（请选根因变量）": "(choose the root-cause variable)",
  "τ（第几个点开始）": "τ (point where it starts)",
  "再注入一个故障：可以加在另一个根因变量上，也可以换类型、起点或大小；生成的数据集 root_cause 列会同时标出几个根因":
    "Inject another fault: on another root-cause variable, or with another type, start or size; the root_cause column of the dataset then names every root cause",
}).forEach(([zh, en]) => { if (!(zh in I18N_DICT)) I18N_DICT[zh] = en; });
