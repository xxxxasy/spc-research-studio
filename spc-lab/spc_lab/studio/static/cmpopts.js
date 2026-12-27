"use strict";
// 多图对比页的附加设置（cmp.js 在请求和结果里调用这里的函数）：
// - 带标签对比：重抽样平均块长、用样本外参考数据校准（别的试验或本数据的其他段）、慢漂移补偿、
//   监控从第一阶段之后重新开始；结果里误报按第一段故障之前 / 之后分开列表；
// - 蒙特卡洛对比：把“因果数据设计”的结构方程模型当作模拟过程，故障加在指定变量上；
// - 控制图一次最多比较 8 张：在“单条路径与 ARL”页加图的那一刻就提示。
// 计算都在 /api/compare（studio/compare.py、studio/causal_sim.py），这里只收集设置、显示结果。

const CMP_MAX_CHARTS = 8;   // 与 studio/api.py 的 LIMITS["charts"] 相同
const cmpSel = sel => [...sel.selectedOptions].map(o => o.value);
const cmpBad = (zh, en, field) => { const e = new Error(zhEn(zh, en)); e.field = field; throw e; };
const cmpPct = v => (v === null || v === undefined || !Number.isFinite(+v)) ? "—" : (100 * v < 0.05 && v > 0 ? (100 * v).toPrecision(2) : (100 * v).toFixed(1)) + "%";
const cmpCi = c => c ? `（${cmpPct(c[0])}–${cmpPct(c[1])}）` : "";

// ================================================================ 带标签对比的附加设置
function cmpOptsShow() {
  const c = $("cmpCalib") ? $("cmpCalib").value : "simulated";
  if ($("cmpRefBox")) $("cmpRefBox").classList.toggle("hidden", c !== "reference");
  if ($("cmpBlockBox")) $("cmpBlockBox").classList.toggle("hidden", c === "simulated");
}

// 慢漂移补偿可选的列 = 监控列的候选（数值列）；换数据集时保留还在的选择
function cmpOptsSync() {
  const sel = $("cmpDriftCols"); if (!sel) return;
  const keep = new Set(cmpSel(sel));
  sel.innerHTML = "";
  [...$("cmpCols").options].forEach(o => { const n = el("option", { value: o.value }, o.value); if (keep.has(o.value)) n.selected = true; sel.append(n); });
}

// “一起评价的其他试验”另列出存在“我的数据集”里、没放进内存的数据（内存里最多同时放 30 份，试验可以更多；
// 选了的由服务器直接从库里读，不占内存名额）。编号是库编号 lib_…
let CMP_LIB_EXTRA = [];
function cmpRefFill(list) {
  ["cmpRefDs", "cmpBatchDs"].forEach(id => {
    const sel = $(id); if (!sel) return;
    const keep = new Set(cmpSel(sel));
    sel.innerHTML = "";
    (list || []).forEach(d => { const o = el("option", { value: d.id }, `${d.name}（${d.rows} 行）`); if (keep.has(d.id)) o.selected = true; sel.append(o); });
    if (id === "cmpBatchDs") {
      const loaded = new Set((list || []).map(d => d.meta && d.meta.library_id).filter(Boolean));
      CMP_LIB_EXTRA.filter(m => !loaded.has(m.id)).forEach(m => {
        const o = el("option", { value: m.id }, zhEn(`${m.name}（${m.rows} 行 · 在“我的数据集”里，没放进内存）`, `${m.name} (${m.rows} rows · in My datasets, not loaded)`));
        if (keep.has(m.id)) o.selected = true; sel.append(o);
      });
    }
  });
}
async function cmpLibRefresh() {
  if (!$("cmpBatchDs") || typeof post !== "function") return;
  try { const r = await post("/api/library/list", {}); CMP_LIB_EXTRA = Array.isArray(r.items) ? r.items : []; }
  catch (e) { CMP_LIB_EXTRA = []; }
  cmpRefFill(typeof DATASETS !== "undefined" ? DATASETS : []);
}

// 多个试验一起做的结果（G6）：按控制图合计（含平均排名），两两配对检验，再列每个试验
const cmpP = v => (v === null || v === undefined || !Number.isFinite(+v)) ? "—" : (+v < 0.001 ? "< 0.001" : (+v).toFixed(3));
const cmpOthersText = ro => ro === "oos"
  ? zhEn(" · 每个试验用其余试验第一阶段之后、故障之前的正常数据校准（样本外）", " · each run calibrated on the other runs' normal data after phase I and before the fault (out-of-sample)")
  : ro ? zhEn(" · 每个试验用其余试验的第一阶段校准（样本内）", " · each run calibrated on the other runs' phase I (in-sample)") : "";

// 每个试验校准用了多少行参考数据（留一法时各试验不同：少的是自己的那份）
function cmpRefRowsText(r) {
  const v = (r.trials || []).map(t => t.reference_rows).filter(x => Number.isFinite(x));
  if (!v.length) return "";
  const lo = Math.min(...v), hi = Math.max(...v), s = lo === hi ? `${lo}` : `${lo}–${hi}`;
  return zhEn(` · 每个试验的参考数据 ${s} 行`, ` · ${s} reference rows per run`);
}

function cmpRenderBatch(r, out) {
  out.append(el("p", { class: "small" }, zhEn(`${r.n_done}/${r.n_trials} 个试验 · 列 ${(r.columns || []).join("、")} · 标签列 ${r.label}`,
    `${r.n_done}/${r.n_trials} runs · columns ${(r.columns || []).join(", ")} · label ${r.label}`) + cmpOthersText(r.reference_others)
    + cmpRefRowsText(r)));
  out.append(el("h2", {}, zhEn("所有试验合计", "All runs together")));
  out.append(table([zhEn("控制图", "Chart"), zhEn("试验数", "Runs"), zhEn("检出段数（95% 区间）", "Segments detected (95% CI)"), zhEn("延迟中位数", "Median delay"),
                    zhEn("平均延迟", "Mean delay"), zhEn("平均排名", "Mean rank"), zhEn("故障前误报（比例）", "False alarms before (rate)"), zhEn("故障后误报（比例）", "False alarms after (rate)"),
                    zhEn("没校准到目标的试验数", "Runs off the ARL₀ target")],
    r.results.map(x => [chartName(x), x.trials, `${x.segments_detected}/${x.n_segments}${cmpCi(x.segment_rate_ci)}`, x.median_delay ?? "—", x.mean_delay ?? "—",
      x.mean_rank ?? "—", `${x.false_alarms_pre} / ${x.n_ic_pre}（${cmpPct(x.false_alarm_rate_pre)}）`, `${x.false_alarms_post} / ${x.n_ic_post}（${cmpPct(x.false_alarm_rate_post)}）`, x.off_target])));
  out.append(el("p", { class: "small" }, zhEn(
    `平均排名：每段故障里按检出延迟给 ${r.results.length} 张图排名（1 = 最快；漏检排在最后，同名次取平均），同一试验的几段先平均，再对 ${r.n_ranked || 0} 个试验取平均。`,
    `Mean rank: in each fault segment the ${r.results.length} charts are ranked by detection delay (1 = fastest; misses last, ties averaged), segments of one run are averaged, then the ${r.n_ranked || 0} runs are averaged.`)));
  const pairs = r.pairs || [];
  if (pairs.length) {
    out.append(el("h2", { style: "margin-top:var(--sp3)" }, zhEn("两张图逐段配对比较延迟（Wilcoxon 符号秩检验）", "Paired comparison of delays, segment by segment (Wilcoxon signed-rank test)")));
    out.append(el("p", { class: "small" }, zhEn(
      "每一对图在同一段故障上比较检出延迟；漏检当作比任何延迟都长。差为 0 的段不进检验；p 是双侧的，非零差不超过 60 段时按精确分布算。比较的对数多时请看 Holm 校正后的 p。只看延迟：误报多的图延迟自然短，要和上表的故障前误报一起读。",
      "Each pair of charts is compared on the same fault segments; a miss counts as longer than any delay. Segments with zero difference are left out; p is two-sided and exact when there are at most 60 non-zero differences. With many pairs read the Holm-adjusted p. Delay only: charts that false-alarm more are naturally faster, so read it with the pre-fault false alarms above.")));
    const nmI = i => chartName(r.results[i]);
    out.append(table([zhEn("图 A", "Chart A"), zhEn("图 B", "Chart B"), zhEn("段数", "Segments"), zhEn("A 更快", "A faster"), zhEn("B 更快", "B faster"), zhEn("相同", "Same"),
                      zhEn("只有 A 检出", "Only A detected"), zhEn("只有 B 检出", "Only B detected"), zhEn("都检出时延迟差中位数（B − A）", "Median delay difference when both detect (B − A)"),
                      "p", zhEn("Holm 校正后的 p", "Holm-adjusted p")],
      pairs.map(pr => [nmI(pr.a), nmI(pr.b), pr.n_segments, pr.a_faster, pr.b_faster, pr.same, pr.only_a, pr.only_b, pr.median_diff_both ?? "—",
                       cmpP(pr.p) + (pr.method === "normal" ? zhEn("（正态近似）", " (normal approx.)") : ""), cmpP(pr.p_holm)]), { left: 2 }));
  }
  const det = el("details", { class: "help" });
  det.append(el("summary", {}, zhEn("每个试验的结果", "Results of each run")));
  const rows = [];
  (r.trials || []).forEach(t => {
    if (t.error) { rows.push([t.dataset, "—", "—", "—", "—", "—", "—", "—", t.error]); return; }
    t.results.forEach(x => rows.push([t.dataset, chartName(x), x.h, `${x.segments_detected}/${x.n_segments}`, x.mean_delay ?? zhEn("漏检", "missed"), x.rank ?? "—",
      `${x.false_alarms_pre} / ${x.n_ic_pre}`, `${x.false_alarms_post} / ${x.n_ic_post}`, x.calibration_status === "ok" ? "" : zhEn("没校准到目标 ARL₀", "off the ARL₀ target")]));
  });
  det.append(table([zhEn("试验", "Run"), zhEn("控制图", "Chart"), "h", zhEn("检出段数", "Detected"), zhEn("平均延迟", "Mean delay"), zhEn("本试验的排名", "Rank in this run"),
                    zhEn("故障前误报", "False alarms before"), zhEn("故障后误报", "False alarms after"), zhEn("备注", "Note")], rows, { left: 2 }));
  out.append(det);
}

function cmpBatchCsv(r) {
  const q = v => v === undefined || v === null ? "" : `"${String(v).replace(/"/g, '""')}"`;
  const line = row => row.map(q).join(",");
  const head = ["dataset", "chart", "h", "calibration_arl0", "calibration_status", "segments_detected", "n_segments", "mean_delay", "rank_in_run",
                "false_alarms_before_first_fault", "normal_points_before_first_fault", "false_alarms_after_first_fault", "normal_points_after_first_fault", "error"];
  const rows = [];
  (r.trials || []).forEach(t => {
    if (t.error) { rows.push([t.dataset, "", "", "", "", "", "", "", "", "", "", "", "", t.error]); return; }
    t.results.forEach(x => rows.push([t.dataset, x.name, x.h, x.calibration_arl0, x.calibration_status, x.segments_detected, x.n_segments, x.mean_delay, x.rank,
      x.false_alarms_pre, x.n_ic_pre, x.false_alarms_post, x.n_ic_post, ""]));
  });
  const tot = ["chart", "runs", "segments_detected", "n_segments", "median_delay", "mean_delay", "mean_rank", "false_alarms_before_first_fault",
               "normal_points_before_first_fault", "false_alarms_after_first_fault", "normal_points_after_first_fault", "runs_off_target", "h_median"];
  const totRows = (r.results || []).map(x => [x.name, x.trials, x.segments_detected, x.n_segments, x.median_delay, x.mean_delay, x.mean_rank,
    x.false_alarms_pre, x.n_ic_pre, x.false_alarms_post, x.n_ic_post, x.off_target, x.h_median]);
  const ph = ["chart_a", "chart_b", "segments", "a_faster", "b_faster", "same", "only_a_detected", "only_b_detected", "median_diff_both_detected_b_minus_a",
              "nonzero_differences", "w_plus", "w_minus", "wilcoxon_p", "p_method", "p_normal_approx", "p_holm"];
  const pRows = (r.pairs || []).map(pr => [pr.name_a, pr.name_b, pr.n_segments, pr.a_faster, pr.b_faster, pr.same, pr.only_a, pr.only_b, pr.median_diff_both,
    pr.n_nonzero, pr.w_plus, pr.w_minus, pr.p, pr.method, pr.p_normal, pr.p_holm]);
  const csv = ["# " + JSON.stringify(r.config), head.join(","), ...rows.map(line),
               "", "# per chart totals (mean rank: misses ranked last, ties averaged, averaged over runs)", tot.join(","), ...totRows.map(line),
               "", "# paired Wilcoxon signed-rank tests on delays per fault segment (miss = very long delay; two-sided)", ph.join(","), ...pRows.map(line)].join("\n");
  const a = el("a", { href: URL.createObjectURL(new Blob(["\ufeff" + csv], { type: "text/csv" })), download: "spc_compare_batch.csv" }); a.click();
}

function cmpLabeledOpts(req) {
  const calib = req.calibration;
  if (calib !== "simulated") {
    const b = numIn("cmpBlock", undefined);
    if (b !== undefined) {
      if (!(b >= 1)) cmpBad("重抽样平均块长须是不小于 1 的数（1 = 逐行独立抽）", "The mean block length must be at least 1 (1 = rows drawn independently)", "cmpBlock");
      req.block = b;
    }
  }
  const batch = cmpSel($("cmpBatchDs") || { selectedOptions: [] }).filter(id => id !== req.dataset);
  if (batch.length) req.batch = { datasets: batch };
  const others = calib === "reference" && $("cmpRefOthers") && $("cmpRefOthers").checked;
  if (others && !batch.length) cmpBad("勾选了“参考数据取自其余各试验”：请在“一起评价的其他试验”里至少再选一份数据",
    "“Reference data from the other runs” needs other runs: choose at least one in “Other runs to evaluate together”", "cmpBatchDs");
  const part = $("cmpRefOthersPart") ? $("cmpRefOthersPart").value : "p1";
  if (others && part === "oos" && req.phase1 === undefined) cmpBad("参考数据取“其余各试验第一阶段之后、第一个故障之前的正常数据”时，请填第一阶段行数（要比各试验的第一个故障早）",
    "Reference data “after phase I and before the first fault of the other runs” need a phase I length (shorter than every run's first fault)", "cmpPhase1");
  if (others) {
    req.reference = { others: part, standardize: $("cmpRefStd").value, normal_only: $("cmpRefNormal").checked };
  } else if (calib === "reference") {
    const ids = cmpSel($("cmpRefDs"));
    if (!ids.length) cmpBad("请选至少一份样本外参考数据（别的试验的无故障记录，或本数据再填行范围）",
      "Choose at least one out-of-sample reference dataset (fault-free records of other runs, or this dataset with a row range)", "cmpRefDs");
    const rows = $("cmpRefRows").value.trim();
    if (ids.includes(req.dataset) && !rows) cmpBad("参考数据里选了正在评价的这份数据：请填参考用的行范围（例如另一段无故障的记录），不能拿评价用的行自己校准自己",
      "The reference data include the dataset being evaluated: give the rows to use as reference (another fault-free stretch); evaluation rows cannot calibrate themselves", "cmpRefRows");
    req.reference = { datasets: ids, standardize: $("cmpRefStd").value, normal_only: $("cmpRefNormal").checked };
    if (rows) req.reference.rows = rows;
  }
  if ($("cmpRestart") && $("cmpRestart").checked) req.restart_phase2 = true;
  if ($("cmpDriftOn") && $("cmpDriftOn").checked) {
    const dc = cmpSel($("cmpDriftCols"));
    if (!dc.length) cmpBad("勾选了慢漂移补偿，请选要补偿的列", "Slow-drift compensation is on: choose the columns to compensate", "cmpDriftCols");
    const miss = dc.filter(c => !req.columns.includes(c));
    if (miss.length) cmpBad(`要补偿的列 ${miss.join("、")} 不在监控列里：请在监控列里也选上它`, `Columns to compensate (${miss.join(", ")}) are not monitored: select them as monitored columns too`, "cmpDriftCols");
    req.drift = { columns: dc, time_constant: numReq("cmpDriftT"), guard: numReq("cmpDriftG"), clip: numReq("cmpDriftC") };
  }
}

// 误报按第一段故障之前 / 之后分开（G10）：故障前最接近在控；故障后的正常点里过程可能还没回到原状
function cmpFalseAlarmSplit(r, out) {
  const res = r.results || [];
  if (!res.length || res[0].false_alarms_pre === undefined) return;
  out.append(el("h2", { style: "margin-top:var(--sp3)" }, zhEn("误报：第一段故障之前 / 之后", "False alarms: before / after the first fault")));
  out.append(el("p", { class: "small" }, zhEn(
    `第一段故障从第 ${r.first_fault_row} 行开始。故障前 = 第一阶段之后、第一段故障之前的 ${r.n_ic_pre} 个正常点；故障后 = 第一段故障开始之后的 ${r.n_ic_post} 个正常点（故障间隙、故障结束后）。上表的误报次数是两者之和。`,
    `The first fault starts at row ${r.first_fault_row}. Before = the ${r.n_ic_pre} normal points after phase I and before the first fault; after = the ${r.n_ic_post} normal points after the first fault starts (between and after faults). The false alarms in the table above are the sum of the two.`)));
  out.append(table([zhEn("控制图", "Chart"), zhEn("故障前误报次数", "False alarms before"), zhEn("故障前误报率（95% 区间）", "Rate before (95% CI)"),
                    zhEn("故障后误报次数", "False alarms after"), zhEn("故障后误报率（95% 区间）", "Rate after (95% CI)")],
    res.map(x => [chartName(x), `${x.false_alarms_pre} / ${x.n_ic_pre}`, cmpPct(x.false_alarm_rate_pre) + cmpCi(x.false_alarm_ci_pre),
                  `${x.false_alarms_post} / ${x.n_ic_post}`, cmpPct(x.false_alarm_rate_post) + cmpCi(x.false_alarm_ci_post)])));
  if (!r.n_ic_pre) out.append(el("p", { class: "small" }, zhEn("第一阶段一直到第一段故障为止，故障前没有留出评价用的正常点；想看故障前的误报，把第一阶段行数设得小一些。",
    "Phase I runs right up to the first fault, so there are no pre-fault evaluation points; set a smaller phase I to see pre-fault false alarms.")));
  const extra = [];
  if (r.drift) extra.push(zhEn(`用了慢漂移补偿：${r.drift.columns.join("、")}（时间常数 ${r.drift.time_constant}、保护期 ${r.drift.guard}、截断 ${r.drift.clip}）。`,
    `Slow-drift compensation on ${r.drift.columns.join(", ")} (time constant ${r.drift.time_constant}, guard ${r.drift.guard}, clip ${r.drift.clip}).`));
  if (r.restart_phase2) extra.push(zhEn(`监控从第 ${r.phase1 + 1} 行重新开始。`, `Monitoring restarts at row ${r.phase1 + 1}.`));
  if (extra.length) out.append(el("p", { class: "small" }, extra.join(" ")));
}

// ================================================================ 因果模型作为模拟过程
const CMP_CS = { templates: null, vars: [], text: "", seq: 0 };

function cmpCsEditorText() {
  const ta = document.getElementById("causalText");
  if (ta && ta.value.trim()) return ta.value;
  try { const s = JSON.parse(localStorage.getItem("spcCausal.v1") || "null"); if (s && s.text) return s.text; } catch (e) { /* 没有存过 */ }
  return "";
}

async function cmpCsFillModels() {
  const sel = $("cmpCsModel"); if (!sel) return;
  if (!CMP_CS.templates) {
    try { CMP_CS.templates = (await post("/api/causal/templates", {})).templates || []; } catch (e) { CMP_CS.templates = []; }
  }
  const keep = sel.value;
  sel.innerHTML = "";
  sel.append(el("option", { value: "editor" }, zhEn("“因果数据集”页正在编辑的模型", "The model being edited on the Causal datasets page")));
  CMP_CS.templates.forEach(t => sel.append(el("option", { value: "tpl:" + t.key }, zhEn(`模板：${t.name}`, `Template: ${t.name_en || t.name}`))));
  (typeof DATASETS !== "undefined" ? DATASETS : []).filter(d => d.meta && d.meta.generator === "causal_sem" && d.meta.model_text)
    .forEach(d => sel.append(el("option", { value: "ds:" + d.id }, zhEn(`数据集“${d.name}”的模型`, `Model of dataset “${d.name}”`))));
  if ([...sel.options].some(o => o.value === keep)) sel.value = keep;
}

function cmpCsText() {
  const v = $("cmpCsModel").value || "editor";
  if (v.startsWith("tpl:")) { const t = (CMP_CS.templates || []).find(x => x.key === v.slice(4)); return t ? t.text : ""; }
  if (v.startsWith("ds:")) { const d = DATASETS.find(x => x.id === v.slice(3)); return d && d.meta ? d.meta.model_text || "" : ""; }
  return cmpCsEditorText();
}

async function cmpCsLoad() {
  const msg = $("cmpCsMsg"), my = ++CMP_CS.seq, text = cmpCsText();
  msg.className = "msg"; msg.textContent = "";
  if (!text.trim()) {
    CMP_CS.vars = []; CMP_CS.text = "";
    $("cmpCsCols").innerHTML = ""; $("cmpCsRoot").innerHTML = "";
    msg.className = "msg err";
    msg.textContent = zhEn("“因果数据集”页还没有模型：先到那一页选模板或写结构方程，或在这里选一个模板。",
      "There is no model on the Causal datasets page yet: pick a template or write equations there, or choose a template here.");
    return;
  }
  try {
    const r = await post("/api/causal/parse", { text });
    if (my !== CMP_CS.seq) return;
    CMP_CS.vars = r.variables || []; CMP_CS.text = text;
    const keepCols = new Set(cmpSel($("cmpCsCols"))), keepRoot = $("cmpCsRoot").value;
    $("cmpCsCols").innerHTML = ""; $("cmpCsRoot").innerHTML = "";
    CMP_CS.vars.forEach(v => {
      const o = el("option", { value: v }, v); o.selected = !keepCols.size || keepCols.has(v); $("cmpCsCols").append(o);
      $("cmpCsRoot").append(el("option", { value: v }, v));
    });
    const tpl = $("cmpCsModel").value.startsWith("tpl:") ? (CMP_CS.templates || []).find(x => "tpl:" + x.key === $("cmpCsModel").value) : null;
    const root = CMP_CS.vars.includes(keepRoot) ? keepRoot : (tpl && tpl.fault && CMP_CS.vars.includes(tpl.fault.root) ? tpl.fault.root : CMP_CS.vars[0]);
    if (root) $("cmpCsRoot").value = root;
    const warn = (r.warnings || []).length ? zhEn("模型提示：", "Model notes: ") + r.warnings.join("；") : "";
    msg.textContent = zhEn(`${CMP_CS.vars.length} 个变量（${r.kind === "dynamic" ? "动态" : "静态"}模型）。`, `${CMP_CS.vars.length} variables (${r.kind} model).`) + (warn ? " " + warn : "");
    cmpCsSummary();
  } catch (e) { if (my === CMP_CS.seq) { msg.className = "msg err"; msg.textContent = e.message; } }
}

function cmpCsOn() { return $("cmpProc") && $("cmpProc").value === "causal" && $("cmpMode").value !== "labeled"; }

function cmpCsSummary() {
  if (!cmpCsOn()) return;
  const cols = cmpSel($("cmpCsCols"));
  const roots = [$("cmpCsRoot").value, ...(typeof cmpCsExtraRoots === "function" ? cmpCsExtraRoots($("cmpCsRoot").value) : [])].filter(Boolean);
  const b = base(), title = c => { const m = (typeof METHODS !== "undefined" ? METHODS : []).find(q => q.key === c.method); return m ? pickLang(m, "title") : c.method; };
  const names = b.charts.map(c => c.type === "library" ? title(c) : (c.type === "ewma" ? `EWMA λ=${c.lam ?? c.lambda}` : c.type === "cusum" ? `CUSUM k=${c.k}` : "Shewhart"));
  $("cmpCharts").textContent = zhEn(
    `参与对比的控制图（来自“单条路径与 ARL”页）：${names.join("、") || "（没有）"}；过程：因果模型，监控 ${cols.join("、") || "（没选）"}，故障加在 ${roots.join("、") || "（没选）"} 上，目标 ARL₀ = ${b.target_arl0}。`
      + (cols.length > 1 ? "监控多个变量时请在“单条路径与 ARL”页选多元控制图。" : ""),
    `Charts (from the Single path & ARL page): ${names.join(", ") || "(none)"}; process: causal model monitoring ${cols.join(", ") || "(none)"}, fault on ${roots.join(", ") || "(none)"}, target ARL₀ = ${b.target_arl0}.`
      + (cols.length > 1 ? " With several variables, choose multivariate charts on the Single path & ARL page." : ""));
}

function cmpCsToggle() {
  const on = cmpCsOn();
  $("cmpCausalBox").classList.toggle("hidden", !on);
  if (on) { cmpCsFillModels().then(() => { if (!CMP_CS.vars.length || CMP_CS.text !== cmpCsText()) cmpCsLoad(); else cmpCsSummary(); }); }
  else if (typeof cmpSync === "function") cmpSync();
}

// 蒙特卡洛对比的请求：选了因果模型时由这里给出（cmp.js 的 cmpRequest 先问这里）；没选返回 null
function cmpCausalRequest(deltas) {
  if (!cmpCsOn()) return null;
  if (!CMP_CS.text) cmpBad("因果模型还没有载入：请先选一个模型（或到“因果数据集”页写好结构方程）", "The causal model is not loaded yet: choose a model (or write the equations on the Causal datasets page)", "cmpCsModel");
  const cols = cmpSel($("cmpCsCols"));
  if (!cols.length) cmpBad("请至少选一个监控的变量", "Choose at least one variable to monitor", "cmpCsCols");
  const root = $("cmpCsRoot").value;
  if (!root) cmpBad("请选择故障加在哪个变量上", "Choose the variable the fault is applied to", "cmpCsRoot");
  const b = base(true); delete b.process;
  const [n_cal, n_val, n_oc] = { fast: [2000, 2000, 1000], ...SIZES }[$("cmpPrec").value];
  const more = typeof cmpCsExtraRoots === "function" ? cmpCsExtraRoots(root) : [];   // 再选的根因（cmploc.js）
  const fault = { type: $("cmpCsType").value, root: more.length ? [root, ...more] : root, mode: $("cmpCsMode").value, tau: numReq("cmpCsTau"), deltas };
  if (["drift", "cyclic"].includes(fault.type)) fault.period = numReq("cmpCsPeriod");
  return { mode: "simulation", ...b, causal: { text: CMP_CS.text, columns: cols }, fault, n_cal, n_val, n_oc,
           window: numReq("cmpWindow"), n_loc: numReq("cmpNLoc"), loc_method: $("cmpLocMethod").value };
}

// ================================================================ 一次最多 8 张图：加图的那一刻就提示
function chartLimitHint() {
  const box = $("charts"); if (!box) return;
  const n = box.querySelectorAll(":scope > .chart-item").length;
  let hint = $("chartLimitHint");
  if (n <= CMP_MAX_CHARTS) { if (hint) hint.remove(); return; }
  if (!hint) { hint = el("div", { id: "chartLimitHint", class: "msg err", role: "alert" }); box.after(hint); }
  hint.textContent = zhEn(`现在有 ${n} 张控制图，一次最多比较 ${CMP_MAX_CHARTS} 张：多出 ${n - CMP_MAX_CHARTS} 张，运行或“开始对比”时会报错。请删掉几张，或分两组比较。`,
    `There are ${n} charts now; at most ${CMP_MAX_CHARTS} can be compared at once, so ${n - CMP_MAX_CHARTS} too many: running or comparing will fail. Remove some or compare in two groups.`);
}

// ================================================================ 接线
(function cmpOptsInit() {
  if ($("cmpCalib")) $("cmpCalib").addEventListener("change", cmpOptsShow);
  cmpOptsShow();
  if ($("cmpRefDs")) { onDatasets(cmpRefFill); cmpRefFill(typeof DATASETS !== "undefined" ? DATASETS : []); }
  if ($("cmpBatchDs")) {
    document.addEventListener("pageshown", ev => { if (ev.detail && ev.detail.name === "cmp") cmpLibRefresh(); });
    if ($("cmpMode")) $("cmpMode").addEventListener("change", () => { if ($("cmpMode").value === "labeled") cmpLibRefresh(); });
  }
  if ($("cmpCols")) $("cmpCols").addEventListener("change", () => {
    // 新选进监控列的列不自动补偿；取消监控的列从补偿里去掉
    const cols = new Set(cmpSel($("cmpCols")));
    [...$("cmpDriftCols").options].forEach(o => { if (o.selected && !cols.has(o.value)) o.selected = false; });
  });
  if ($("cmpProc")) {
    $("cmpProc").addEventListener("change", cmpCsToggle);
    $("cmpMode").addEventListener("change", () => { $("cmpCausalBox").classList.toggle("hidden", !cmpCsOn()); if (cmpCsOn()) cmpCsSummary(); });
    $("cmpCsModel").addEventListener("change", cmpCsLoad);
    ["cmpCsCols", "cmpCsRoot"].forEach(id => $(id).addEventListener("change", cmpCsSummary));
    $("cmpCsType").addEventListener("change", () => { $("cmpCsPeriod").closest("div").classList.toggle("hidden", !["drift", "cyclic"].includes($("cmpCsType").value)); });
    $("cmpCsPeriod").closest("div").classList.add("hidden");
    onDatasets(() => { if (cmpCsOn()) cmpCsFillModels(); });
    document.addEventListener("pageshown", ev => { if (ev.detail.name === "cmp" && cmpCsOn()) { cmpCsFillModels(); cmpCsSummary(); } });
    if ($("simSettings")) $("simSettings").addEventListener("change", () => { if (cmpCsOn()) cmpCsSummary(); });
  }
  const charts = $("charts");
  if (charts && typeof MutationObserver !== "undefined") new MutationObserver(chartLimitHint).observe(charts, { childList: true });
})();

if (typeof I18N_DICT !== "undefined") Object.assign(I18N_DICT, {
  "用样本外参考数据重抽样（别的试验或本数据的其他段）": "Resample out-of-sample reference data (other runs or other rows of this dataset)",
  "样本外参考数据（可多选：别的试验的无故障记录，也可以选本数据再填行范围）": "Out-of-sample reference data (several allowed: fault-free records of other runs, or this dataset with a row range)",
  "参考数据用哪几行（从 1 数；空着用全部行）": "Rows of the reference data to use (from 1; empty = all rows)",
  "例如 1-399, 900-1200": "e.g. 1-399, 900-1200",
  "参考数据怎么标准化": "How to standardize the reference data",
  "各份用自己的均值和协方差（各试验工况不同时）": "Each by its own mean and covariance (runs at different operating points)",
  "用本数据第一阶段的均值和协方差": "By this dataset's phase I mean and covariance",
  "只用标为正常的行（参考数据里有同名标签列时）": "Use only rows labelled normal (when the reference data have the same label column)",
  "重抽样平均块长（行；1 = 逐行独立抽）": "Mean resampling block length (rows; 1 = rows drawn independently)",
  "监控从第一阶段之后重新开始（有记忆的图不带第一阶段末尾的状态）": "Restart monitoring after phase I (charts with memory do not carry the end-of-phase-I state)",
  "慢漂移补偿（可选）": "Slow-drift compensation (optional)", "对下面选的列做慢漂移补偿": "Compensate slow drift in the columns below",
  "要补偿的列（从监控列里选，可多选）": "Columns to compensate (from the monitored columns, several allowed)",
  "慢基线时间常数（采样点）": "Slow-baseline time constant (points)", "保护期（采样点）": "Guard period (points)",
  "截断（第一阶段标准差的倍数）": "Clip (multiples of the phase I SD)",
  "每个所选变量一条只用过去数据的慢基线，控制图看的是扣掉基线变化后的偏差；校准路径经过同样的基线。时间常数要远大于故障形成的时间、远小于漂移的时间尺度，否则缓慢发展的故障会被当成漂移吸收掉。":
    "Each selected variable gets a slow baseline that uses only past data, and the charts monitor deviations from it; calibration paths go through the same baseline. Choose a time constant much longer than faults take to develop and much shorter than the drift, or slowly developing faults are absorbed as drift.",
  "模拟用的过程": "Process to simulate", "“单条路径与 ARL”页设定的过程和故障": "The process and fault set on the Single path & ARL page",
  "因果数据设计的因果模型（故障加在指定变量上）": "A causal model from causal data design (fault on a chosen variable)",
  "监控的变量（可多选）": "Variables to monitor (several allowed)",
  "故障加在哪个变量上（根因）": "Variable the fault is applied to (root cause)", "故障方式": "Fault mode",
  "过程故障：沿方程传到下游变量": "Process fault: propagates through the equations to downstream variables",
  "传感器故障：只改这个变量的观测值": "Sensor fault: only this variable's observations change",
  "因果模型": "Causal model", "周期扰动": "Cyclic disturbance", "随机尖峰": "Random spikes",
  "漂移 / 周期的长度（点）": "Drift / cycle length (points)",
  "δ 以根因变量自己的噪声标准差为单位。参与对比的控制图来自“单条路径与 ARL”页：监控几个变量就要选对应维数的控制图（多个变量时选多元控制图，例如 T²、MEWMA）。":
    "δ is in units of the root-cause variable's own noise SD. The charts come from the Single path & ARL page: their dimension must match the number of monitored variables (with several variables choose multivariate charts such as T² or MEWMA).",
  "一阶差分的分组列（可不选）": "Group column for differencing (optional)",
  "多个试验一起评价时，每个试验的参考数据取自其余各试验（留一法，不用再选上面的参考数据）": "When several runs are evaluated together, each run's reference data come from the other runs (leave one out; no need to choose reference data above)",
  "取其余各试验的哪一段数据": "Which part of the other runs to use",
  "其余各试验的第一阶段（样本内）": "The other runs' phase I (in-sample)",
  "其余各试验第一阶段之后、第一个故障之前的正常数据（样本外，论文用的）": "The other runs' normal data after phase I and before the first fault (out-of-sample, used in the paper)",
  "第一阶段的行已经用来估计那个试验的均值和协方差，按它们自己的估计标准化后会显得特别“规矩”，用它校准的控制限偏紧，实际误报往往比目标多。第一阶段之后、故障之前的正常数据没有参与任何估计，按那个试验第一阶段的估计标准化后，带着估计误差和之后的慢变化，和监控时遇到的新数据一样，所以更接近“没见过的数据”。选这一项时请填第一阶段行数，并且要比各试验的第一个故障早。":
    "Phase I rows were already used to estimate that run's mean and covariance, so standardized by their own estimates they look unusually well-behaved; limits calibrated on them are too tight and actual false alarms tend to exceed the target. Normal data after phase I and before the fault took part in no estimate; standardized by that run's phase I estimates they carry the estimation error and later slow changes, like the new data met during monitoring, so they are closer to “unseen data”. With this option fill in the phase I length, and make it shorter than every run's first fault.",
  "一起评价的其他试验（可多选，可不选；同样的列、标签和设置逐个评价再合计）": "Other runs to evaluate together (optional, several allowed; each is evaluated with the same columns, labels and settings, then totalled)",
});
