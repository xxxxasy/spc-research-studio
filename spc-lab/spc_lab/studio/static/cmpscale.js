"use strict";
// 多图对比·带标签数据的规模提示：所选列数、行数超过以前的上限（20 列、2 万行）时，在“监控的数值列”下面写出
// 规模、大约要算多久；超过现在的上限时提前说明（服务器同样会拒绝，见 studio/compare.py 的 MAX_COLS、MAX_ROWS、MAX_CELLS）。
// 用时按测试电脑单线程测得的每张图用时估计（论文证据 01-TEP/放宽上限评估.md），换一台电脑会快慢不同。

const CMP_MAX_COLS = 60, CMP_MAX_ROWS = 100000, CMP_MAX_CELLS = 5000000;   // 与 compare.py 相同
const CMP_BIG_COLS = 20, CMP_BIG_ROWS = 20000;                             // 以前的上限：超过时给出提示

// 每张图的用时（秒）≈ 校准与训练 a + b·p + c·p²（与行数无关）+ 逐行监控 n × (d + e·p) 毫秒；p 为列数，n 为行数。
// 系数取自测试电脑（4 核云端容器，单线程，界面默认校准 2000 条、目标 ARL₀ 200）的测量；k 近邻、核密度、核 PCA 等几张图
// 是在机器较忙时测的，已按 TEP 实跑的用时折算；没有单独测过的图按同一类估计。
const CMP_COST = {
  hotelling_t2: [0.2, 0, 0, 0.01, 0], mewma: [0.5, 0.2, 0, 0.02, 0.0001], mcusum: [2, 0.02, 0, 0.025, 0],
  mc1: [1, 0.02, 0, 0.025, 0], pca: [12, 0.3, 0, 0.5, 0],
  isolation_forest: [55, 0.4, 0, 0.1, 0], autoencoder: [2, 0.25, 0.028, 0, 0.002], sparse_ae: [9, 0, 0.029, 0.025, 0],
  deep_autoencoder: [24, 0, 0, 0.05, 0], knn: [100, 0, 0, 0.05, 0], kde: [100, 0, 0, 0.05, 0], kernel_pca: [190, 0, 0, 0.25, 0],
  svdd: [8, 0, 0, 0.03, 0], rf_contrast: [25, 0, 0, 0.09, 0], attn_pred: [260, 0, 0, 0.07, 0],
  _multivariate: [1, 0.2, 0, 0.03, 0], _ml: [100, 0, 0, 0.1, 0], _univariate: [1, 0, 0, 0.02, 0],
};

function cmpCostOne(c, p, n) {
  const m = (typeof METHODS !== "undefined" ? METHODS : []).find(q => q.key === c.method);
  const fam = c.type === "library" ? (m && m.family) || "ml" : "univariate";
  const k = CMP_COST[c.method] || CMP_COST["_" + fam] || CMP_COST._ml;
  return k[0] + k[1] * p + k[2] * p * p + n * (k[3] + k[4] * p) / 1000;
}

const cmpDur = s => s < 90 ? zhEn(`${Math.max(1, Math.round(s))} 秒`, `${Math.max(1, Math.round(s))} s`)
  : zhEn(`${(s / 60).toFixed(s < 600 ? 1 : 0)} 分钟`, `${(s / 60).toFixed(s < 600 ? 1 : 0)} min`);

// 所选列数 p、数据行数 n → {level: "ok" | "big" | "over", text}；网页显示用，也便于测试
function cmpScaleInfo(p, n, charts, nTrials) {
  if (!p || !n) return { level: "ok", text: "" };
  const over = [];
  if (p > CMP_MAX_COLS) over.push(zhEn(`最多监控 ${CMP_MAX_COLS} 列（现在选了 ${p} 列）`, `at most ${CMP_MAX_COLS} columns can be monitored (${p} selected)`));
  if (n > CMP_MAX_ROWS) over.push(zhEn(`数据最多 ${CMP_MAX_ROWS.toLocaleString("en")} 行（这份有 ${n.toLocaleString("en")} 行）`, `at most ${CMP_MAX_ROWS.toLocaleString("en")} rows (this dataset has ${n.toLocaleString("en")})`));
  if (!over.length && p * n > CMP_MAX_CELLS) over.push(zhEn(`行数 × 列数最多 ${CMP_MAX_CELLS.toLocaleString("en")} 格（现在 ${(p * n).toLocaleString("en")} 格）`, `rows × columns at most ${CMP_MAX_CELLS.toLocaleString("en")} cells (${(p * n).toLocaleString("en")} now)`));
  if (over.length) return { level: "over", text: zhEn(`超过上限：${over.join("；")}。请少选几列或只取需要的行，否则会报错。`, `Over the limit: ${over.join("; ")}. Select fewer columns or only the rows you need, otherwise the run will fail.`) };
  if (p <= CMP_BIG_COLS && n <= CMP_BIG_ROWS) return { level: "ok", text: "" };
  const cs = charts || [];
  const t = cs.reduce((s, c) => s + cmpCostOne(c, p, n), 0) * Math.max(1, nTrials || 1);
  const each = cs.map(c => [c, cmpCostOne(c, p, n)]).sort((a, b) => b[1] - a[1]);
  const slow = each.length && each[0][1] > 0.4 * t / Math.max(1, nTrials || 1) && each.length > 1 ? each[0][0] : null;
  const sm = slow && (typeof METHODS !== "undefined" ? METHODS : []).find(q => q.key === slow.method);
  const slowName = slow ? (sm && typeof pickLang === "function" ? pickLang(sm, "title") : slow.method) : "";
  const trials = (nTrials || 1) > 1 ? zhEn(`，${nTrials} 个试验一起评价`, `, ${nTrials} runs evaluated together`) : "";
  return { level: "big", text: zhEn(
    `数据较大（${n.toLocaleString("en")} 行 × ${p} 列${trials}）：所选 ${cs.length} 张图大约要算 ${cmpDur(t)}`
      + (slow ? `，其中最慢的是 ${slowName}` : "") + "（按测试电脑单线程估计，换电脑可能快一倍或慢一倍）。计算在后台进行，可以看进度、随时取消；内存占用不到 1 GB。",
    `Large data (${n.toLocaleString("en")} rows × ${p} columns${trials}): the ${cs.length} selected charts take about ${cmpDur(t)}`
      + (slow ? `, the slowest being ${slowName}` : "") + " (estimated single-threaded on a test computer; yours may be twice as fast or slow). The run is in the background, shows progress and can be cancelled; it uses less than 1 GB of memory.") };
}

function cmpScaleNote() {
  const cols = $("cmpCols"); if (!cols) return;
  let box = $("cmpScaleNote");
  const lab = $("cmpMode") && $("cmpMode").value === "labeled";
  const p = [...cols.selectedOptions].length;
  const n = cmpDsCur ? +(cmpDsCur.rows || 0) : 0;
  let charts = [];
  try { charts = base().charts || []; } catch (e) { charts = []; }
  const nb = $("cmpBatchDs") ? 1 + [...$("cmpBatchDs").selectedOptions].filter(o => !cmpDsCur || o.value !== cmpDsCur.id).length : 1;
  const info = lab ? cmpScaleInfo(p, n, charts, nb) : { level: "ok", text: "" };
  if (info.level === "ok") { if (box) box.remove(); return; }
  if (!box) { box = el("div", { id: "cmpScaleNote", role: "status" }); cols.after(box); }
  box.className = info.level === "over" ? "msg err" : "msg warn";
  box.textContent = info.text;
}

(function cmpScaleInit() {
  if (!$("cmpCols")) return;
  ["cmpCols", "cmpMode", "cmpBatchDs"].forEach(id => { if ($(id)) $(id).addEventListener("change", cmpScaleNote); });
  document.addEventListener("pageshown", ev => { if (ev.detail && ev.detail.name === "cmp") cmpScaleNote(); });
  const charts = $("charts");
  if (charts && typeof MutationObserver !== "undefined") new MutationObserver(cmpScaleNote).observe(charts, { childList: true });
})();
