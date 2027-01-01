"use strict";
// 数据中心：按时间合并几份数据（/api/data/time_merge）。每份数据选时间列、时间的写法、时区、钟差和要合并的列；
// 合并方式、缺失值和输出时区在下面统一设。结果是新数据集，原来的几份不变；报告列出每份读了几行、几行时间读不出、
// 时间倒退 / 重复 / 空档、读数长时间不变的提醒和每列缺失率（只提醒，不自动改）。
const TM = { next: 1 };
const TM_UNITS = [["auto", "文字时间（例如 2026-01-03 08:30:00）"], ["epoch_s", "Unix 时间（秒）"], ["epoch_ms", "Unix 时间（毫秒）"],
  ["elapsed_s", "从起点算的秒"], ["elapsed_min", "从起点算的分钟"], ["elapsed_h", "从起点算的小时"]];

function tmRows() { return [...document.querySelectorAll("#tmInputs .tm-in")]; }

function tmRelabel() {
  const rows = tmRows();
  rows.forEach((f, i) => {
    const lg = f.querySelector("legend .tm-k"); if (lg) lg.textContent = i === 0 ? `第 ${i + 1} 份数据（对齐时以它的时间为准）` : `第 ${i + 1} 份数据`;
    const rm = f.querySelector(".tm-rm"); if (rm) rm.classList.toggle("hidden", rows.length <= 2);
  });
  const add = $("tmAdd"); if (add) add.disabled = rows.length >= 8;
}

function tmField(label, id, input) {
  const d = el("div"); d.append(el("label", { for: id }, label), input); return d;
}

// 选了数据集以后：时间列默认是角色为“时间”的列（没有就用第一个文字列）；数值列默认全选（时间列除外）
function tmFillCols(n) {
  const d = DATASETS.find(x => x.id === $("tmDs" + n).value);
  const tsel = $("tmTime" + n), csel = $("tmCols" + n);
  const keepT = tsel.value, keepC = new Set([...csel.selectedOptions].map(o => o.value));
  const same = tsel.dataset.ds === (d ? d.id : "");
  tsel.innerHTML = ""; csel.innerHTML = "";
  if (!d) return;
  tsel.dataset.ds = d.id;
  const roles = d.roles || {}, num = new Set(d.numeric || []);
  d.columns.forEach(c => tsel.append(el("option", { value: c }, c)));
  const guess = d.columns.find(c => roles[c] === "time") || d.columns.find(c => !num.has(c)) || d.columns[0];
  tsel.value = same && d.columns.includes(keepT) ? keepT : guess;
  d.columns.filter(c => num.has(c)).forEach(c => csel.append(el("option", { value: c }, c)));
  tmColsForTime(n, same ? keepC : null);
}
function tmColsForTime(n, keep) {
  const d = DATASETS.find(x => x.id === $("tmDs" + n).value); if (!d) return;
  const t = $("tmTime" + n).value, csel = $("tmCols" + n);
  [...csel.options].forEach(o => { o.disabled = o.value === t; o.selected = o.value !== t && (keep ? keep.has(o.value) : true); });
  const hint = $("tmHint" + n);
  if (hint) hint.textContent = (d.numeric || []).includes(t) && $("tmUnit" + n).value === "auto"
    ? "时间列是数字：请在“时间的写法”里选它的单位。" : "";
}
function tmUnitChanged(n) {
  const u = $("tmUnit" + n).value;
  $("tmStart" + n).parentNode.classList.toggle("hidden", !u.startsWith("elapsed"));
  tmColsForTime(n, new Set([...$("tmCols" + n).selectedOptions].map(o => o.value)));
}

function tmAddInput() {
  if (tmRows().length >= 8) return;
  const n = TM.next++;
  const f = el("fieldset", { class: "tm-in", id: "tmIn" + n, "data-n": String(n) });
  const lg = el("legend"); lg.append(el("span", { class: "tm-k" }));
  const rm = el("button", { type: "button", class: "btn-small tm-rm", title: "不合并这一份" }, "移除");
  rm.onclick = () => { f.remove(); tmRelabel(); };
  lg.append(" ", rm); f.append(lg);
  const ds = el("select", { id: "tmDs" + n });
  const tsel = el("select", { id: "tmTime" + n });
  const unit = el("select", { id: "tmUnit" + n });
  TM_UNITS.forEach(([v, t]) => unit.append(el("option", { value: v }, t)));
  const start = el("input", { id: "tmStart" + n, placeholder: "例如 2026-01-03 08:00:00" });
  const tz = el("input", { id: "tmTz" + n, value: "UTC", list: "tmTzList", placeholder: "UTC、+08:00 或 Asia/Shanghai" });
  const fast = el("input", { id: "tmFast" + n, type: "number", step: "any", value: "0" });
  const fu = el("select", { id: "tmFastUnit" + n });
  [["s", "秒"], ["min", "分钟"], ["h", "小时"]].forEach(([v, t]) => fu.append(el("option", { value: v }, t)));
  const chg = el("input", { id: "tmChg" + n, placeholder: "可不填，例如 120=5 或 2026-01-03 12:00=5" });
  const pre = el("input", { id: "tmPre" + n, placeholder: "可不填" });
  const suf = el("input", { id: "tmSuf" + n, placeholder: "可不填" });
  const cols = el("select", { id: "tmCols" + n, multiple: "", size: "4" });
  const r1 = el("div", { class: "row", style: "align-items:flex-end" });
  r1.append(tmField("选一份数据", ds.id, ds), tmField("时间列", tsel.id, tsel), tmField("时间的写法", unit.id, unit),
    tmField("起点时间（相对时间用）", start.id, start), tmField("这份数据的时区", tz.id, tz));
  const r2 = el("div", { class: "row", style: "align-items:flex-end" });
  r2.append(tmField("钟快了多少（慢了填负数）", fast.id, fast), tmField("钟差单位", fu.id, fu),
    tmField("分段钟差（从第几行或哪个时间起=新的钟差）", chg.id, chg), tmField("列名前缀", pre.id, pre), tmField("列名后缀", suf.id, suf));
  f.append(r1, r2, tmField("要合并的数值列（默认全选，按住 ⌘ 可多选）", cols.id, cols), el("p", { class: "small", id: "tmHint" + n }));
  $("tmInputs").append(f);
  start.parentNode.classList.add("hidden");
  ds.addEventListener("change", () => { ds.dataset.user = "1"; });     // 用户自己选过：以后不再自动换
  datasetSelect(ds, () => { if (ds.isConnected) { tmAutoPick(n); tmFillCols(n); } });
  tsel.onchange = () => tmColsForTime(n, null);
  unit.onchange = () => tmUnitChanged(n);
  tmRelabel();
}

// 没有自己选过的：默认选和前面几份不同的数据集（刚合并出来的那份除外）
function tmAutoPick(n) {
  const ds = $("tmDs" + n); if (!ds || ds.dataset.user) return;
  const mine = tmRows().map(x => x.dataset.n), used = mine.slice(0, mine.indexOf(String(n))).map(k => $("tmDs" + k) && $("tmDs" + k).value);
  if (ds.value && !used.includes(ds.value)) return;
  const other = DATASETS.find(d => !used.includes(d.id) && !((d.meta || {}).op === "按时间合并"));
  if (other) ds.value = other.id;
}

function tmChanges(n) {
  const s = $("tmChg" + n).value.trim(); if (!s) return [];
  return s.split(/[;；\n]+/).map(x => x.trim()).filter(Boolean).map(item => {
    const i = item.lastIndexOf("="), left = item.slice(0, i).trim(), right = item.slice(i + 1).trim().replace("−", "-");
    if (i <= 0 || right === "" || !Number.isFinite(Number(right))) {
      const e = new Error(zhEn(`分段钟差「${item}」的写法不对：写成“行号或时间=钟差”，例如 120=5`,
        `Piecewise clock offset “${item}” is not valid: write “row or time=offset”, e.g. 120=5`));
      e.field = "tmChg" + n; throw e;
    }
    return /^\d+$/.test(left) ? { from_row: Number(left), fast_by: Number(right) } : { from_time: left, fast_by: Number(right) };
  });
}

function tmRequest() {
  const inputs = tmRows().map(f => {
    const n = f.dataset.n, unit = $("tmUnit" + n).value;
    const it = { dataset: $("tmDs" + n).value, time_column: $("tmTime" + n).value, time_unit: unit, tz: $("tmTz" + n).value.trim() || "UTC",
      fast_by: numReq("tmFast" + n, 0), fast_unit: $("tmFastUnit" + n).value, changes: tmChanges(n),
      columns: [...$("tmCols" + n).selectedOptions].map(o => o.value),
      prefix: $("tmPre" + n).value, suffix: $("tmSuf" + n).value };
    if (unit.startsWith("elapsed") && $("tmStart" + n).value.trim()) it.start = $("tmStart" + n).value.trim();
    if (!it.columns.length) { const e = new Error(zhEn("每份数据至少选一个数值列", "Pick at least one numeric column for each dataset")); e.field = "tmCols" + n; throw e; }
    return it;
  });
  const mode = $("tmMode").value, req = { inputs, mode, missing: $("tmMissing").value, range: $("tmRange").value,
    tz_out: $("tmTzOut").value.trim() || "UTC", lang: UI_EN() ? "en" : "zh" };
  if (mode === "bin") Object.assign(req, { bin: numReq("tmBin"), bin_unit: $("tmBinUnit").value, agg: $("tmAgg").value, min_count: numReq("tmMinCount", 1) });
  if (mode === "asof") Object.assign(req, { tolerance: numReq("tmTol"), tolerance_unit: $("tmTolUnit").value, direction: $("tmDir").value });
  if (req.missing === "ffill") req.ffill_limit = numReq("tmFfill", 1);
  if ($("tmName").value.trim()) req.new_name = $("tmName").value.trim();
  return req;
}

function tmModeChanged() {
  const m = $("tmMode").value;
  document.querySelectorAll("#tmPanel .tm-bin").forEach(x => x.classList.toggle("hidden", m !== "bin"));
  document.querySelectorAll("#tmPanel .tm-asof").forEach(x => x.classList.toggle("hidden", m !== "asof"));
  document.querySelectorAll("#tmPanel .tm-ffill").forEach(x => x.classList.toggle("hidden", $("tmMissing").value !== "ffill"));
}

const tmPct = v => `${(100 * v).toFixed(v > 0 && v < 0.001 ? 2 : 1)}%`;
function tmDur(s) { return s === 0 ? zhEn("0 秒", "0 s") : Math.abs(s) % 3600 === 0 ? zhEn(`${s / 3600} 小时`, `${s / 3600} h`)
  : Math.abs(s) % 60 === 0 ? zhEn(`${s / 60} 分钟`, `${s / 60} min`) : zhEn(`${s} 秒`, `${s} s`); }

function tmRender(r) {
  const box = $("tmReport"); box.innerHTML = "";
  const rep = r.report, d = r.dataset;
  box.append(el("p", {}, zhEn(`新数据集“${d.name}”有 ${rep.rows_out} 行、${d.cols} 列（含时间列）。`,
    `The new dataset “${d.name}” has ${rep.rows_out} rows and ${d.cols} columns (including the time column).`)));
  if (rep.bin_label) box.append(el("p", { class: "small" }, zhEn(rep.bin_label + "。", rep.bin_label_en + ".")));
  const range = rep.relative ? rep.range.map(x => zhEn(`${fmt(x, 6)} 小时`, `${fmt(x, 6)} h`)) : rep.range;
  box.append(el("p", { class: "small" }, zhEn(`时间范围：${range[0]} 到 ${range[1]}`, `Time range: ${range[0]} to ${range[1]}`)));
  box.append(table([zhEn("数据", "Dataset"), zhEn("读了几行", "Rows read"), zhEn("时间读不出", "Unreadable times"),
    zhEn("在时间范围外", "Outside range"), zhEn("用到的行", "Rows used"), zhEn("时区", "Time zone"), zhEn("钟差校正", "Clock correction")],
  rep.inputs.map(i => [i.name, i.rows_read, i.rows_unparseable, i.rows_outside, i.rows_used, i.tz,
    (i.fast_by_s ? zhEn(`减去 ${tmDur(i.fast_by_s)}`, `minus ${tmDur(i.fast_by_s)}`) : "—") + (i.changes.length ? zhEn(`，另有 ${i.changes.length} 段`, `, plus ${i.changes.length} segment(s)`) : "")]), { digits: 0 }));
  const warn = el("ul", { class: "small tm-warn" });
  const li = (t, cls) => warn.append(el("li", cls ? { class: cls } : {}, t));
  rep.inputs.forEach(i => {
    const who = zhEn(`“${i.name}”`, `“${i.name}”`);
    if (i.rows_unparseable) {
      const ex = i.bad_examples[0] || "", rows = i.bad_rows.join(zhEn("、", ", ")), etc = i.rows_unparseable > i.bad_rows.length ? zhEn("等", ", …") : "";
      li(zhEn(`${who}有 ${i.rows_unparseable} 行时间读不出来，已去掉（第 ${rows} 行${etc}，例如「${ex}」）`,
        `${who}: ${i.rows_unparseable} rows with unreadable times were dropped (rows ${rows}${etc}; e.g. “${ex}”)`), "warn");
    }
    if (i.own_zone) li(zhEn(`${who}有 ${i.own_zone} 个时间自带时区，按自带的时区算`, `${who}: ${i.own_zone} times carry their own zone and were read in that zone`));
    if (i.dst_ambiguous) li(zhEn(`${who}有 ${i.dst_ambiguous} 个本地时间落在夏令时切换处（有歧义或不存在），按切换前的时差算`,
      `${who}: ${i.dst_ambiguous} local times fall on a daylight-saving change (ambiguous or missing) and use the offset before the change`), "warn");
    (i.warnings || []).forEach(w => li(`${who}${zhEn("：", ": ")}${zhEn(w.text, w.text_en)}`, "warn"));
    const more = [[i.n_backwards, "backwards", "处时间倒退", "time reversals"], [i.n_gaps, "gap", "处长时间空档", "long gaps"], [i.n_stuck, "stuck", "段读数不变", "stuck runs"]]
      .filter(([n, k]) => n > (i.warnings || []).filter(w => w.kind === k).length);
    more.forEach(([n, , zh, en]) => li(zhEn(`${who}一共 ${n} ${zh}，上面只列出前几处`, `${who}: ${n} ${en} in total; only the first are listed above`)));
    if (i.n_duplicate) li(zhEn(`${who}一共有 ${i.n_duplicate} 个重复的时间戳（同一时刻不止一行）`, `${who}: ${i.n_duplicate} duplicated timestamps in total`), "warn");
    if (i.same_time_rows) li(zhEn(`${who}同一时刻有多行时取最后一行（${i.same_time_rows} 行没用上）`, `${who}: where several rows share a time the last one is used (${i.same_time_rows} rows not used)`));
    if (i.bins_below_min) li(zhEn(`${who}有 ${i.bins_below_min} 个区间读数少于 ${rep.min_count} 个，记为缺失`, `${who}: ${i.bins_below_min} bins had fewer than ${rep.min_count} readings and were set to missing`));
    if (i.unmatched) li(zhEn(`${who}有 ${i.unmatched} 行在容许时间差内找不到读数，记为缺失`, `${who}: no reading within the tolerance for ${i.unmatched} rows; set to missing`));
  });
  (rep.renamed || []).forEach(x => li(zhEn(`列名重复：第 ${x.k} 份的「${x.from}」改叫「${x.to}」（可以用列名前缀、后缀自己起名）`,
    `Duplicate column name: “${x.from}” from dataset ${x.k} was renamed “${x.to}” (set a prefix or suffix to choose names yourself)`)));
  if (rep.dropped_rows) li(zhEn(`删去了 ${rep.dropped_rows} 行有缺失的行`, `${rep.dropped_rows} rows with missing values were dropped`));
  if (rep.filled) li(zhEn(`向前填补了 ${rep.filled} 个缺失值`, `${rep.filled} missing values were forward-filled`));
  if (warn.children.length) {
    box.append(el("h4", {}, zhEn("提醒（只提醒，没有自动修改数据）", "Notes (reported only; the data were not changed)")), warn);
  }
  box.append(el("h4", {}, zhEn("合并后每列的缺失率", "Missing rate of each merged column")));
  box.append(table([zhEn("列", "Column"), zhEn("缺失率", "Missing")], Object.entries(rep.missing_rate).map(([k, v]) => [k, tmPct(v)])));
}

async function tmRun() {
  const btn = $("tmRun"), msg = $("tmMsg");
  let req;
  try { req = tmRequest(); } catch (e) { fail(btn, msg, e); return; }
  busy(btn, msg, zhEn("正在按时间合并……", "Merging by time…"));
  try {
    const r = await post("/api/data/time_merge", req);
    setDatasets(r.datasets);
    msg.className = "msg"; msg.textContent = zhEn(`已生成“${r.dataset.name}”：${r.note}。`, `Created “${r.dataset.name}”: ${r.note_en || r.note}.`);
    btn.disabled = false;
    tmRender(r);
    if (typeof preview === "function") preview(r.dataset.id);
  } catch (e) { fail(btn, msg, e); }
}

function tmInit() {
  if (!$("tmPanel") || $("tmIn1")) return;
  tmAddInput(); tmAddInput();
  $("tmAdd").onclick = tmAddInput;
  $("tmRun").onclick = tmRun;
  $("tmMode").onchange = tmModeChanged;
  $("tmMissing").onchange = tmModeChanged;
  tmModeChanged();
}
if (typeof document !== "undefined") {
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", tmInit); else tmInit();
}
if (typeof window !== "undefined") Object.assign(window, { tmAddInput, tmRequest, tmRender });
