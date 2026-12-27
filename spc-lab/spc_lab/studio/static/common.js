"use strict";
const $ = (id) => document.getElementById(id);
const COLORS = ["--c1","--c2","--c3","--c4","--c5","--c6","--c7","--c8"];
// 调色板由 figstyle.js 的当前样式决定（色盲友好）；没有加载 figstyle.js 时用 console.css 里的 --c1..--c8
const color = (i) => (typeof FigStyle !== "undefined" ? FigStyle.color(i) : getComputedStyle(document.documentElement).getPropertyValue(COLORS[i % COLORS.length]).trim());

// 第三个参数起是内容：文字照原样当文字放进去；元素（例如 summary 里的 h2、tr 里的几个 td）当子元素放进去，
// 不会变成 “[object HTMLHeadingElement]” 这样的文字
function el(tag, attrs = {}, text, ...more) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  const isNode = (x) => typeof Node !== "undefined" && x instanceof Node;
  if (!more.length && !isNode(text)) { if (text !== undefined) e.textContent = text; return e; }
  [text, ...more].forEach(c => { if (c === undefined || c === null || c === false) return; e.append(isNode(c) ? c : String(c)); });
  return e;
}
const svgEl = (tag, attrs = {}) => { const e = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v); return e; };
async function post(url, body) {
  const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const j = await r.json().catch(() => ({ error: `服务器返回 ${r.status}` }));
  if (!r.ok) { const err = new Error(j.error || `服务器返回 ${r.status}`); if (j.field) err.field = j.field; throw err; }
  // 正在计算的结果区记下这次请求（“加入报告”写这份结果自己的设置，见 resultstate.js noteCall）
  if (typeof ResultState !== "undefined" && ResultState.noteCall) { try { ResultState.noteCall(url, body); } catch (e) { /* 只是记录 */ } }
  if (typeof recordCall === "function") recordCall(url, body);
  if (typeof recordResult === "function") recordResult(url, j);
  return j;
}
// busy / fail 顺带通知 resultstate.js：结果区标“计算中”，失败时继续标“旧结果”，报错贴到对应的输入框旁
function busy(btn, msgEl, text) {
  if (typeof ResultState !== "undefined") try { ResultState.onBusy(btn); } catch (e) { console.error(e); }
  btn.disabled = true; msgEl.className = "msg"; msgEl.textContent = text;
  busyMark(btn);
}
// 按钮在计算期间显示转圈（aria-busy，样式见 console.css）；按钮恢复可点时自动去掉
const BUSY_OBS = typeof WeakMap !== "undefined" ? new WeakMap() : null;
function busyMark(btn) {
  if (!btn || typeof btn.setAttribute !== "function") return;
  btn.setAttribute("aria-busy", "true");
  if (typeof MutationObserver === "undefined" || !BUSY_OBS) return;
  try {
    const old = BUSY_OBS.get(btn); if (old) old.disconnect();
    const obs = new MutationObserver(() => { if (!btn.disabled) { btn.removeAttribute("aria-busy"); obs.disconnect(); BUSY_OBS.delete(btn); } });
    obs.observe(btn, { attributes: true, attributeFilter: ["disabled"] });
    BUSY_OBS.set(btn, obs);
  } catch (e) { /* 只是外观：观察不了就算了，按钮照常可用 */ }
}
function fail(btn, msgEl, e) {
  msgEl.className = "msg err"; msgEl.textContent = e.message;
  if (typeof ResultState !== "undefined") try { ResultState.onFail(btn, msgEl, e); } catch (err) { console.error(err); }
  btn.disabled = false;
  if (typeof btn.removeAttribute === "function") btn.removeAttribute("aria-busy");
}
// 读数字输入框：空着才用默认值；填了什么就按填的值发给后端（0、负数等不合法的值由后端拒绝并说明），不再用 “|| 默认值” 悄悄替换
function numIn(id, def) {
  const e = typeof id === "string" ? $(id) : id;
  const v = e ? String(e.value ?? "").trim().replace("−", "-") : "";
  return v === "" ? def : Number(v);
}

// 必填的数字框：空着时报“请填写 xx”（红字由 fail() → resultstate.js 贴到这个框旁），不再像 +$("x").value 那样把空框当成 0。
// def：这个框藏着（这次用不到，例如别的控制图的参数）时返回的值；没给就返回 undefined，JSON 里不发这个字段、由后端用默认值。
// label：框没有 <label for> 时报错里用的名字。
function fieldHidden(e) { for (let n = e; n && n.nodeType === 1; n = n.parentNode) if (n.classList && n.classList.contains("hidden")) return true; return false; }
function fieldLabel(e) {
  if (!e) return "";
  let t = "";
  if (e.id) { const l = document.querySelector(`label[for="${e.id}"]`); if (l) t = l.textContent; }
  if (!t && e.closest) { const l = e.closest("label"); if (l) { const sp = l.querySelector("span"); t = sp ? sp.textContent : l.textContent; } }
  if (!t && e.getAttribute) t = e.getAttribute("aria-label") || e.getAttribute("title") || "";
  return String(t).replace(/[（(].*$/s, "").replace(/[:：]\s*$/, "").trim();
}
// 框里的内容读不成数字：type=number 的框里打了“1e”这类浏览器认不成数字的字符时 validity.badInput 为真、value 读出来是空串；
// 文字框里填了 abc。这两种都不能当成“没填”按默认值照算（g2-06）。
function numBad(e) {
  if (!e) return false;
  if (e.validity && e.validity.badInput) return true;
  const v = String(e.value ?? "").trim().replace("−", "-");
  return v !== "" && !Number.isFinite(Number(v));
}
function numBadError(e, label) {
  const en = typeof LANG !== "undefined" && LANG === "en";
  const name = label || fieldLabel(e);
  const err = new Error(name ? (en ? `“${name}” must be a number` : `“${name}”须填数字`) : (en ? "This box must be a number" : "这个框须填数字"));
  if (e && e.id) err.field = e.id;
  err.input = e;
  return err;
}
// 选填的数字框（计算时用）：空着用 def；填了读不成数字就报“须填数字”并贴到框旁；框藏着（这次用不到）时不检查。
// 只在实时预览里用、不想报错的地方仍用 numIn。
function numOpt(id, def, label) {
  const e = typeof id === "string" ? $(id) : id;
  if (!e) return def;
  if (numBad(e)) { if (fieldHidden(e)) return def; throw numBadError(e, label); }
  const v = String(e.value ?? "").trim().replace("−", "-");
  return v === "" ? def : Number(v);
}
function numReq(id, def, label) {
  const e = typeof id === "string" ? $(id) : id;
  if (!e) return def;
  if (numBad(e) && !fieldHidden(e)) throw numBadError(e, label);
  const v = String(e.value ?? "").trim().replace("−", "-");
  if (v !== "") return Number(v);
  if (fieldHidden(e)) return def;
  const en = typeof LANG !== "undefined" && LANG === "en";
  const name = label || fieldLabel(e);
  const err = new Error(name ? (en ? `Fill in “${name}”` : `请填写“${name}”`) : (en ? "Fill in this number" : "请填写这个数字"));
  if (e.id) err.field = e.id;
  err.input = e;
  throw err;
}

// ---------------------------------------------------------------- 画图
// 坐标刻度：取 1、2、5 × 10ⁿ 的整齐数，只留在 [lo, hi] 里的；返回 [数值, 文字]，小数位随步长定
function roundTicks(lo, hi, n = 5) {
  const raw = (hi - lo) / n;
  if (!(raw > 0) || !Number.isFinite(raw)) return [[lo, String(+Number(lo).toPrecision(4))]];
  const e = 10 ** Math.floor(Math.log10(raw)), m = raw / e, step = (m < 1.5 ? 1 : m < 3.5 ? 2 : m < 7.5 ? 5 : 10) * e;
  const dec = Math.max(0, Math.min(8, Math.ceil(-Math.log10(step) - 1e-9))), out = [];
  for (let k = Math.ceil(lo / step - 1e-9); k * step <= hi + step * 1e-9; k++) out.push([k * step, (k === 0 ? 0 : k * step).toFixed(dec)]);
  return out;
}
// 统一的论文风格：浅色网格、故障段浅橙底色、控制限红色虚线并标注数值、报警点红色实心点
function linePlot(series, { h, tau, height = 180, markers = [], color: col, zero = false, center } = {}) {
  const W = 760, H = height, L = 46, R = 46, T = 10, B = 24, n = series.length;
  const finite = series.filter(Number.isFinite);
  let lo = Math.min(...finite), hi = Math.max(...finite);
  if (h !== undefined) { hi = Math.max(hi, h * 1.08); lo = Math.min(lo, 0); }
  if (zero) { lo = Math.min(lo, 0); }
  if (hi === lo) { hi += 1; lo -= 1; }
  if (markers.length) hi += (hi - lo) * 0.18;   // 上面留出一条放报警标签，不压住数据
  const pad = (hi - lo) * 0.05; hi += pad; lo -= (h !== undefined ? 0 : pad);
  const X = i => L + (W - L - R) * (n === 1 ? 0 : i / (n - 1)), Y = v => T + (H - T - B) * (1 - (v - lo) / (hi - lo));
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img" });
  svg.append(svgEl("rect", { x: L, y: T, width: W - L - R, height: H - T - B, fill: "#fff", stroke: "#dfe5e0" }));
  if (tau && tau <= n) {
    svg.append(svgEl("rect", { x: X(tau - 1), y: T, width: W - R - X(tau - 1), height: H - T - B, fill: "var(--orange)", "fill-opacity": 0.08 }));
    svg.append(svgEl("line", { x1: X(tau - 1), x2: X(tau - 1), y1: T, y2: H - B, stroke: "var(--orange)", "stroke-dasharray": "4 3" }));
    const t = svgEl("text", { x: X(tau - 1) + 4, y: T + 12, class: "lbl", fill: "var(--orange)" }); t.textContent = `τ=${tau}`; svg.append(t);
  }
  roundTicks(lo, hi, H < 210 ? 4 : 5).forEach(([v, s]) => {
    svg.append(svgEl("line", { x1: L, x2: W - R, y1: Y(v), y2: Y(v), stroke: "#eef2ef", "stroke-width": 1 }));
    const t = svgEl("text", { x: L - 5, y: Y(v) + 4, "text-anchor": "end" }); t.textContent = s; svg.append(t);
  });
  (n > 8 ? roundTicks(1, n, 6).map(([v]) => v) : Array.from({ length: n }, (_, i) => i + 1)).forEach(i => { if (i < 1 || i % 1) return;
    const t = svgEl("text", { x: X(i - 1), y: H - 7, "text-anchor": "middle" }); t.textContent = i; svg.append(t); });
  if (center !== undefined) {
    svg.append(svgEl("line", { x1: L, x2: W - R, y1: Y(center), y2: Y(center), stroke: "var(--green)", "stroke-width": 1 }));
    const t = svgEl("text", { x: W - R + 4, y: Y(center) + 4, class: "lbl", fill: "var(--green)" }); t.textContent = "CL"; svg.append(t);
  }
  if (h !== undefined) {
    if (typeof Plates !== "undefined") svg.insertBefore(svgEl("rect", { x: L, y: T, width: W - L - R, height: Math.max(0, Y(h) - T), fill: "var(--fs-zoneout)", stroke: "none", class: "pl-zone" }), svg.children[1] || null);
    svg.append(svgEl("line", { x1: L, x2: W - R, y1: Y(h), y2: Y(h), stroke: "var(--bad)", "stroke-dasharray": "6 3", "stroke-width": 1.2 }));
    const t = svgEl("text", { x: W - R + 4, y: Y(h) + 4, class: "lbl", fill: "var(--bad)" }); t.textContent = `h=${(+h).toFixed(2)}`; svg.append(t);
  }
  const d = series.map((v, i) => `${i ? "L" : "M"}${X(i).toFixed(1)},${Y(v).toFixed(1)}`).join("");
  svg.append(svgEl("path", { d, fill: "none", stroke: col, "stroke-width": 1.5, "stroke-linejoin": "round" }));
  markers.forEach(t => { if (t >= 1 && t <= n) svg.append(svgEl("circle", { cx: X(t - 1), cy: Y(series[t - 1]), r: 3, fill: "var(--bad)", stroke: "#fff", "stroke-width": 0.8 })); });
  // 第一次报警（故障之后的第一个，没有故障就是第一个）：圆圈 + 小标签
  const a0 = markers.find(t => t >= 1 && t <= n && (!tau || t >= tau)) || markers.find(t => t >= 1 && t <= n);
  // 故障之前就有报警时，那是误报：在图上单独标出来，后面的写“故障后首次”，和汇总表的“第一次报警”对得上
  const pre = tau ? markers.find(t => t >= 1 && t < tau && t <= n) : undefined, lblT = s => (typeof tr === "function" ? tr(s) : s), bnd = [L, T, W - L - R, H - T - B];
  if (a0 && typeof FigStyle !== "undefined" && Number.isFinite(series[a0 - 1])) {
    if (pre && pre !== a0 && Number.isFinite(series[pre - 1])) FigStyle.annotate(svg, X(pre - 1), Y(series[pre - 1]), lblT("故障前误报") + ` t=${pre}`, { bounds: bnd, color: "var(--fs-text)", anchor: "end" });
    FigStyle.annotate(svg, X(a0 - 1), Y(series[a0 - 1]), lblT(pre ? (pre === a0 ? "故障前误报" : "故障后首次报警") : "首次报警") + ` t=${a0}`, { bounds: bnd, anchor: tau && a0 >= tau && X(a0 - 1) < W - R - 130 ? "start" : undefined, ty: tau ? T + 26 : T + 13 });
  }
  // 悬停十字线和数值提示用（ux.js 读取；不进导出文件）
  svg._hv = { n, X, Y, top: T, bottom: H - B, left: L, right: W - R, xLabel: i => i + 1, flagged: new Map(markers.map(t => [t - 1, ["报警"]])),
    series: [{ name: "统计量", ys: series }].concat(h !== undefined ? [{ name: "h", ys: series.map(() => h) }] : []) };
  return svg;
}

// ---------------------------------------------------------------- 通用小工具
// 大数（1e5 到 1e15 之间）不再写成 4 位有效数字的科学计数法（125000.035 曾显示为 1.250e+5，波动全被抹掉），
// 改为最多 10 位有效数字；按数据尺度决定位数时用下面的 fmtRes。
const fmt = (v, d = 4) => (v === null || v === undefined || Number.isNaN(v)) ? "—"
  : (typeof v === "number" ? (Number.isInteger(v) ? String(v)
    : (Math.abs(v) >= 1e5 && Math.abs(v) < 1e15 ? String(+v.toPrecision(10))
      : (Math.abs(v) >= 1e15 || (Math.abs(v) < 1e-3 && v !== 0) ? v.toExponential(3) : v.toFixed(d)))) : String(v));
// 按分辨率格式化：res 是需要分辨的最小差异（例如数据极差 / 100）。普通数据与 fmt 相同；
// 偏移大、波动小的数据（125000 ± 0.01、125.0034 ± 0.002）给出足够的小数位，不再显示成 1.250e+5 或一条直线。
// 后端返回完整精度（15 位有效数字），位数只在这里按数据的尺度决定。
const fmtRes = (v, res, d = 4) => {
  if (v === null || v === undefined || typeof v !== "number" || !Number.isFinite(v)) return fmt(v, d);
  if (!(res > 0) || !Number.isFinite(res)) return fmt(v, d);
  const dec = Math.max(0, Math.min(12, Math.ceil(-Math.log10(res))));
  if (Math.abs(v) < 1e5 && dec <= d && !(Math.abs(v) < 1e-3 && v !== 0)) return fmt(v, d);
  if (Number.isInteger(v) && dec === 0) return String(v);
  return v.toFixed(dec);
};
// 一组数的分辨率：极差 / div（全部相同或没有有限值时为 0，fmtRes 退回 fmt）
const resOf = (vals, div = 1000) => {
  let lo = Infinity, hi = -Infinity;
  (vals || []).forEach(v => { if (typeof v === "number" && Number.isFinite(v)) { if (v < lo) lo = v; if (v > hi) hi = v; } });
  return hi > lo ? (hi - lo) / div : 0;
};
function table(headers, rows, opts = {}) {
  // headers: 文字数组；rows: 二维数组（元素可为文字、数字或 DOM 节点）
  // opts.wrap：要换行显示的列（下标数组，或 true 表示全部列）——长文字（说明、变量列表）不再把整张表撑宽
  const wrapCol = (i) => opts.wrap === true || (Array.isArray(opts.wrap) && opts.wrap.includes(i));
  const t = el("table", headers.length > 7 ? { class: "many" } : {}), hr = el("tr");   // 列多：表头换行、列距收紧，少出横向滚动
  headers.forEach((h, i) => hr.append(el("th", { class: i < (opts.left ?? 1) ? "left" : "" }, h)));
  t.append(hr);
  rows.forEach(r => {
    const tr = el("tr");
    r.forEach((v, i) => {
      const td = el("td", { class: [i < (opts.left ?? 1) ? "left" : "", wrapCol(i) ? "wrap" : ""].filter(Boolean).join(" ") });
      if (v instanceof Node) td.append(v); else td.textContent = typeof v === "number" ? fmt(v, opts.digits ?? 4) : (v ?? "—");
      tr.append(td);
    });
    t.append(tr);
  });
  return t;
}
async function getJSON(url) {
  const r = await fetch(url);
  const j = await r.json().catch(() => ({ error: `服务器返回 ${r.status}` }));
  if (!r.ok) throw new Error(j.error || `服务器返回 ${r.status}`);
  return j;
}

// ---------------------------------------------------------------- 数据集（各页共用）
let DATASETS = [];
const datasetListeners = [];
function onDatasets(fn) { datasetListeners.push(fn); }
function setDatasets(list) {
  const before = DATASETS.map(d => d.id);
  DATASETS = list; datasetListeners.forEach(fn => { try { fn(list); } catch (e) { console.error(e); } });
  const now = new Set(list.map(d => d.id)), gone = before.filter(id => !now.has(id));
  if (gone.length) dsCheckEvicted(gone);
}
// 数据集太多时服务器会先移走能找回来的（示例、已存进“我的数据集”的内存副本），没保存的数据不动。
// 列表里少了的那些问一下服务器是不是被移走的（用户自己删掉的不算），是的话明确告诉用户移走了什么、去哪里找回。
async function dsCheckEvicted(ids) {
  let r;
  try {
    const res = await fetch("/api/data/evicted", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ids }) });
    if (!res.ok) return;
    r = await res.json();
  } catch (e) { return; }
  const ev = (r && r.evicted) || [];
  if (!ev.length) return;
  showEvictNotice(ev);
}
function showEvictNotice(ev) {
  if (typeof document === "undefined" || !document.body) return;
  const en = typeof LANG !== "undefined" && LANG === "en";
  let box = document.getElementById("evictNotice");
  if (!box) { box = document.createElement("div"); box.id = "evictNotice"; box.setAttribute("role", "alert"); }
  (floatStack() || document.body).append(box);
  box.className = "save-notice err evict-notice";
  box.textContent = "";
  const names = ev.slice(0, 6).map(e => `「${e.name}」（${e.where}）`).join(en ? "; " : "；") + (ev.length > 6 ? (en ? ` and ${ev.length - 6} more` : ` 等 ${ev.length} 份`) : "");
  const t = document.createElement("span");
  t.textContent = en
    ? `To make room, ${ev.length} dataset(s) were taken out of the list (unsaved data is never removed): ${names}.`
    : `数据集太多，为腾出内存已从列表里移走 ${ev.length} 份（没保存的数据不会被移走）：${names}。`;
  box.append(t);
  const x = iconButton("close", { class: "save-notice-x" }, en ? "Close" : "关闭");
  x.addEventListener("click", () => box.remove()); box.append(x);   // 不自动消失：用户看到并关掉为止
}
// 各页的数据集下拉框。第一次打开时列表是空的：点计算按钮先看有没有数据，没有就说清下一步，不把空编号发给后端
const PAGE_DS = { cc: "ccDs", analysis: "anDs", msa: "msaDs", forecast: "fcDs", cmp: "cmpDs", alarm: "alDs", flow: "flowDs" };
function noDataText() { return zhEn("还没有数据：先导入一份，或点“运行示例”。", "No data yet: import a file first, or click “Run example”."); }
function needData(dsId, btn, msgEl, text) {
  if (DATASETS.length || ($(dsId) && $(dsId).value)) return false;
  const e = new Error(text || noDataText()); e.field = dsId;
  fail(btn, msgEl, e);
  return true;
}
// 已载入的示例数据里名称含这一段的那份（用户自己的数据名称里碰巧有同样的字，不算）
function exampleDs(part) { return DATASETS.find(d => String(d.name || "").startsWith("示例") && d.name.includes(part)); }
async function refreshDatasets() { setDatasets((await getJSON("/api/data/list")).datasets); }
// 把一个下拉框做成数据集选择器；数据集列表变化时自动更新
function datasetSelect(sel, onPick) {
  sel.dataset.ds = "1";   // 保存项目时据此把数据集编号换成新编号
  const fill = (list) => {
    const keep = sel.value; sel.innerHTML = "";
    if (!list.length) sel.append(el("option", { value: "" }, "（还没有数据集：先到“数据”页导入或生成）"));
    list.forEach(d => sel.append(el("option", { value: d.id }, `${d.name}（${d.rows} 行）`)));
    if (list.some(d => d.id === keep)) sel.value = keep;
    if (onPick) onPick(DATASETS.find(d => d.id === sel.value));
    // 原来选的数据集没了（被删除），下拉框换成了别的：这是程序换的、没有派发事件，旧结果也要标旧
    if (keep && sel.value !== keep && typeof ResultState !== "undefined" && ResultState.touched) ResultState.touched(sel);
  };
  sel.addEventListener("change", () => onPick && onPick(DATASETS.find(d => d.id === sel.value)));
  onDatasets(fill); fill(DATASETS);
}
// ---------------------------------------------------------------- 列的角色
// 后端按列名和取值给每列一个角色（ds.roles）；没有时按列名猜。自动选列只在合适角色的列里挑：
// 不把编号 / 序号 / 时间列当测量值、样本量或事件列，不把测量列当分组 / 子组列；没有合适的列就留空，让用户自己选。
const COL_ROLE_NAMES = { measure: ["测量", "measurement"], count: ["计数", "count"], group: ["分组", "group"], id: ["编号", "ID"],
  time: ["时间", "time"], size: ["样本量", "sample size"], label: ["标签", "label"], text: ["文字", "text"] };
function colRoleGuess(name) {
  const nm = String(name || "").trim();
  if (/^(t|time|date|timestamp|时间|时刻|日期)$|时间|日期/i.test(nm)) return "time";
  if (/^(id|no|idx|index|sn|serial|row|行号|序号|编号)$|(^|[_\s-])(id|no|idx|index)$|^id[_\s-]|编号|序号/i.test(nm)) return "id";
  if (/^(n|size|sample_?size|units|trials)$|样本量|检验单位|试验数/i.test(nm)) return "size";
  if (/subgroup|子组|分组|^group|group$|batch|批次|^lot|shift|班次|operator|操作员|machine|机台|^part$|零件|品种|stage|阶段/i.test(nm)) return "group";
  if (/fault|label|event|事件|类型|^type$|class|类别|cause|原因|status|状态/i.test(nm)) return "label";
  return "";
}
function colRole(ds, c) {
  const r = ds && ds.roles && ds.roles[c];
  if (r) return r;
  const g = colRoleGuess(c);
  if (g) return g;
  return ds && Array.isArray(ds.numeric) && !ds.numeric.includes(c) ? "text" : "measure";
}
const colRoleName = (role) => { const n = COL_ROLE_NAMES[role]; return n ? n[(typeof LANG !== "undefined" && LANG === "en") ? 1 : 0] : ""; };
// 每种用途可以自动选的角色（按优先顺序）；不在表里的角色只能由用户自己选
const COL_ROLE_FOR = {
  measure: ["measure", "count"],
  count: ["count", "measure"],
  group: ["group", "label"],
  size: ["size"],
  event: ["label"],
  label: ["label"],
  category: ["label", "group", "text"],
};
const COL_ROLE_EMPTY = { measure: "（请选择数据列）", count: "（请选择数据列）", group: "（请选择分组列）", size: "（请选择样本量列）",
  event: "（请选择事件列）", label: "（请选择标签列）", category: "（请选择类别列）" };
// 列选择器：kind="number" 只列数值列；role 给了时选项后面标出列的角色，并按角色自动选列（见上）。
// 用户自己选过的列（触发过 change）保留，不按角色改掉。
function columnSelect(sel, ds, { kind = "number", allowNone = false, noneText = "（不用）", multiple = false, role = null } = {}) {
  const keep = multiple ? [...sel.selectedOptions].map(o => o.value) : [sel.value];
  if (!sel._colWatch && sel.addEventListener) { sel._colWatch = true; sel.addEventListener("change", () => { sel._userCol = sel.value; }); }
  sel.innerHTML = "";
  if (allowNone) sel.append(el("option", { value: "" }, noneText));
  if (!ds) return;
  const cols = kind === "number" ? ds.numeric : ds.columns;
  const tagged = !!(ds.roles || role);
  cols.forEach(c => {
    const rn = tagged ? colRoleName(colRole(ds, c)) : "";
    const o = el("option", { value: c }, rn ? `${c} · ${rn}` : c);
    if (rn) o.setAttribute("data-role", colRole(ds, c));
    sel.append(o);
  });
  if (multiple || !role) { [...sel.options].forEach(o => { if (keep.includes(o.value)) o.selected = true; }); return; }
  const ok = COL_ROLE_FOR[role] || null;
  const fits = (c) => !ok || ok.includes(colRole(ds, c));
  const k = keep[0];
  if (k && cols.includes(k) && (k === sel._userCol || fits(k))) { sel.value = k; return; }
  if (k === "" && allowNone && sel._userCol === "") { sel.value = ""; return; }
  let pick = "";
  if (ok) for (const r of ok) { const c = cols.find(x => colRole(ds, x) === r); if (c) { pick = c; break; } }
  if (!pick && !allowNone) sel.prepend(el("option", { value: "" }, COL_ROLE_EMPTY[role] || "（请选择一列）"));
  sel.value = pick;
}

// ---------------------------------------------------------------- 图标（统一的线性 SVG 图标，24×24 画布，描边用 currentColor）
// 页面里写 <span class="ico" data-icon="名字"></span>，fillIcons() 会填上图标；JS 里用 icon("名字") 拿到一个元素。
const ICONS = {
  home: '<path d="M3 11l9-7 9 7"/><path d="M5 10v10h14V10"/><path d="M10 20v-6h4v6"/>',
  table: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 9h18M3 14h18M9 4v16"/>',
  causal: '<circle cx="5" cy="6" r="2.2"/><circle cx="5" cy="18" r="2.2"/><circle cx="19" cy="12" r="2.2"/><path d="M7.1 6.9l9.8 4.2M7.1 17.1l9.8-4.2"/><path d="M14.6 9.3l2.3 1.8-2.6 1"/>',
  sigma: '<path d="M18 5H6l6 7-6 7h12"/>',
  chart: '<path d="M3 4v16h18"/><path d="M6 8h14" stroke-dasharray="2 2.2"/><path d="M6 16h14" stroke-dasharray="2 2.2"/><path d="M6 13l3-2 3 2 3-4 3 2"/>',
  target: '<circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="4"/><circle cx="12" cy="12" r="0.8"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3"/>',
  wave: '<path d="M2 12c2.5-6 5-6 7.5 0s5 6 7.5 0 3.5-4.5 5-3"/>',
  curve: '<path d="M3 4v16h18"/><path d="M6 6c2 9 5 12 14 12"/><circle cx="9" cy="13.2" r="1"/><circle cx="14" cy="16.6" r="1"/>',
  compare: '<path d="M4 20V9M10 20V4M16 20v-8M22 20H2"/><path d="M13 7h6m0 0l-2-2m2 2l-2 2"/>',
  bars: '<g transform="translate(0 -1)"><path d="M3 20h18"/><rect x="5" y="11" width="3" height="9" rx="0.5"/><rect x="10.5" y="6" width="3" height="14" rx="0.5"/><rect x="16" y="14" width="3" height="6" rx="0.5"/></g>',
  layers: '<g transform="translate(0 1.5)"><path d="M12 3l9 5-9 5-9-5 9-5z"/><path d="M3 13l9 5 9-5"/></g>',
  bell: '<g transform="translate(0 -1.75)"><path d="M6 16V11a6 6 0 0112 0v5l2 2H4l2-2z"/><path d="M10 20.5a2 2 0 004 0"/></g>',
  trend: '<path d="M3 17l6-6 4 4 8-8"/><path d="M15 7h6v6"/>',
  file: '<path d="M6 3h8l5 5v13H6z"/><path d="M14 3v5h5M9 13h7M9 17h7"/>',
  diagram: '<rect x="3" y="3" width="7" height="5" rx="1"/><rect x="14" y="16" width="7" height="5" rx="1"/><path d="M6.5 8v5.5h11V16"/><circle cx="17.5" cy="5.5" r="2.5"/>',
  play: '<circle cx="12" cy="12" r="9"/><path d="M10 8.5v7l6-3.5z"/>',
  sparkle: '<g transform="translate(-1.4 0)"><path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z"/><path d="M19 15.5l.8 2 2 .8-2 .8-.8 2-.8-2-2-.8 2-.8z"/></g>',
  notebook: '<path d="M5 3h12a2 2 0 012 2v16H7a2 2 0 01-2-2z"/><path d="M5 19a2 2 0 012-2h12M9 7h6M9 11h4"/>',
  help: '<circle cx="12" cy="12" r="9"/><path d="M9.5 9.5a2.5 2.5 0 114 2c-1 .7-1.5 1.2-1.5 2.5"/><circle cx="12" cy="17" r="0.6"/>',
  tools: '<g transform="translate(1.3 -1.3)"><path d="M14.5 6.5a4 4 0 00-5.3 5.3L3.5 17.5l3 3 5.7-5.7a4 4 0 005.3-5.3l-2.5 2.5-2.3-.7-.7-2.3z"/></g>',
  chevron: '<path d="M6 9l6 6 6-6"/>',
  compass: '<circle cx="12" cy="12" r="9"/><path d="M15.5 8.5l-2 5-5 2 2-5z"/>',
  close: '<path d="M6 6l12 12M18 6L6 18"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  arrow: '<path d="M5 12h14M13 6l6 6-6 6"/>',
  flag: '<g transform="translate(1.5 -0.5)"><path d="M5 21V4M5 4h11l-2 4 2 4H5"/></g>',
  route: '<circle cx="6" cy="18" r="2.5"/><circle cx="18" cy="6" r="2.5"/><path d="M8.5 18H15a3 3 0 000-6H9a3 3 0 010-6h6.5"/>',
  code: '<path d="M8 7l-5 5 5 5M16 7l5 5-5 5M13.5 4l-3 16"/>',
  database: '<ellipse cx="12" cy="5.5" rx="7.5" ry="2.5"/><path d="M4.5 5.5v13c0 1.4 3.4 2.5 7.5 2.5s7.5-1.1 7.5-2.5v-13M4.5 12c0 1.4 3.4 2.5 7.5 2.5s7.5-1.1 7.5-2.5"/>',
  dice: '<rect x="3.5" y="3.5" width="17" height="17" rx="3"/><circle cx="8.5" cy="8.5" r="1"/><circle cx="15.5" cy="15.5" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="15.5" cy="8.5" r="1"/><circle cx="8.5" cy="15.5" r="1"/>',
  search: '<g transform="translate(-0.75 -0.75)"><circle cx="11" cy="11" r="6.5"/><path d="M16 16l5 5"/></g>',
  paper: '<path d="M6 3h9l4 4v14H6z"/><path d="M15 3v4h4"/><path d="M9 11h7M9 14h7M9 17h4"/>',
  user: '<circle cx="12" cy="8" r="3.6"/><path d="M4.5 20c1.2-4 4-5.6 7.5-5.6s6.3 1.6 7.5 5.6"/>',
  repro: '<path d="M4 12a8 8 0 0113.7-5.6L20 9"/><path d="M20 4v5h-5"/><path d="M20 12a8 8 0 01-13.7 5.6L4 15"/><path d="M4 20v-5h5"/>',
  books: '<path d="M4 4h4v16H4zM10 4h4v16h-4z"/><path d="M16.5 4.6l3.8 1-3.9 14.8-3.8-1"/>',
  export: '<path d="M12 15V3M7 8l5-5 5 5"/><path d="M5 13v7h14v-7"/>',
  eye: '<path d="M2 12s3.6-6.5 10-6.5S22 12 22 12s-3.6 6.5-10 6.5S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
  network: '<circle cx="4.5" cy="7" r="1.8"/><circle cx="4.5" cy="17" r="1.8"/><circle cx="12" cy="5" r="1.8"/><circle cx="12" cy="12" r="1.8"/><circle cx="12" cy="19" r="1.8"/><circle cx="19.5" cy="12" r="1.8"/><path d="M6.2 7.6l4.1-2M6.2 8l4.2 3.3M6.2 16l4.2-3.3M6.2 16.4l4.1 2M13.7 5.9l4.3 5M13.8 12h3.9M13.7 18.1l4.3-5"/>',
};
function icon(name, cls = "ico") {
  const s = el("span", { class: cls, "data-icon": name });
  s.innerHTML = iconSvg(name);
  return s;
}
function iconSvg(name) {
  const body = ICONS[name] || ICONS.compass;
  return `<svg class="icon" viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">${body}</svg>`;
}
// 给 root 里所有带 data-icon 且还没画过的元素填上图标（ICONS 里都是固定写好的字符串）
function fillIcons(root = document) {
  if (!root || !root.querySelectorAll) return;
  const list = [...root.querySelectorAll("[data-icon]")];
  if (root.matches && root.matches("[data-icon]")) list.push(root);
  list.forEach(n => { if (!n.querySelector("svg")) n.innerHTML = iconSvg(n.dataset.icon); });
}

// ---------------------------------------------------------------- 五个研究模块（侧栏、首页、推荐下一步共用）
const MODULES = [
  { id: "data", num: 1, name: "数据中心", icon: "database", pages: ["data", "causal"] },
  { id: "method", num: 2, name: "方法设计", icon: "sigma", pages: ["method", "nn", "explain", "knowledge", "cc", "opt"] },
  { id: "sim", num: 3, name: "仿真实验", icon: "dice", pages: ["sim", "sweep", "cmp"] },
  { id: "empirical", num: 4, name: "案例应用", icon: "search", pages: ["cases", "analysis", "msa", "alarm", "forecast"] },
  { id: "export", num: 5, name: "项目导出", icon: "export", pages: ["project", "paper", "report", "diagram"] },
  { id: "tools", num: 0, name: "工具箱", icon: "tools", pages: ["flow", "ai", "notebook", "profile", "help", "guide"] },
];
const PAGE_ICONS = { home: "home", now: "chart", data: "table", causal: "causal", method: "sigma", cc: "chart", opt: "target", sim: "wave", sweep: "curve",
  cmp: "compare", analysis: "bars", msa: "layers", alarm: "bell", forecast: "trend", report: "file", diagram: "diagram", flow: "play",
  ai: "sparkle", notebook: "notebook", help: "help", paper: "paper", profile: "user", repro: "repro", knowledge: "books", project: "export", guide: "books", cases: "database", nn: "network", explain: "eye" };
const moduleOf = (page) => MODULES.find(m => m.pages.includes(page));

// ---------------------------------------------------------------- 页面切换（左侧导航）
const PAGE_TITLES = { home: "首页", now: "当前项目", sim: "ARL 实验 · 单条路径与 ARL", sweep: "ARL 实验 · ARL₀ 校准与偏移扫描", causal: "因果数据集", data: "数据", cc: "质量控制图", analysis: "统计分析", cmp: "ARL 实验 · 多图对比与故障定位", ai: "AI 助手", report: "报告与项目", diagram: "流程图与技术路线图", forecast: "预测模型", opt: "控制图优化设计", msa: "多元与测量系统", alarm: "可解释报警", flow: "一键流程", help: "教程", notebook: "研究笔记本", method: "方法设计（定义新统计量 · 复现论文）", paper: "论文初稿导出", profile: "研究档案", knowledge: "文献知识库", project: "导出项目", guide: "使用指南", cases: "真实数据集与案例分析", nn: "神经网络结构（深度学习控制图）", explain: "可解释性设计" };
const pageShownOnce = {};
const NAV_BUTTONS = ".sidebar button[data-tab]";
// 三个 ARL 页面（单条路径与 ARL、校准与扫描、多图对比）合并成侧栏里的一个“ARL 实验”入口：
// 旧的页面编号（#sweep、#cmp、goPage("sweep")）照常可用，打开的是 ARL 实验页里对应的分页（见 help.js 的 arlTabsInit）
const ARL_PAGES = ["sim", "sweep", "cmp"];
const NAV_ALIAS = { sweep: "sim", cmp: "sim" };
const ARL_LAST_KEY = "spc-arl-last";
function arlLastPage() { const p = lsGet(ARL_LAST_KEY, "sim"); return ARL_PAGES.includes(p) ? p : "sim"; }
// 顶栏：当前页名放不下时，先缩前面的“SPC 科研控制台”；还放不下，右侧有图标的按钮只留图标（tb-compact）；再放不下，页名折成两行（tb-wrap）。放不全时悬停看全名
let _tbFitRaf = 0;
function fitTopbar() {
  const bar = document.querySelector(".topbar"), c = bar && bar.querySelector(".crumb"); if (!c) return;
  const cut = e => e.offsetParent !== null && (e.scrollWidth > e.clientWidth + 1 || e.scrollHeight > e.clientHeight + 1);
  const over = () => cut(c) || Array.from(c.children).some(cut);
  bar.classList.remove("tb-compact", "tb-wrap");
  if (over()) bar.classList.add("tb-compact");
  if (over()) bar.classList.add("tb-wrap");      // 只留图标还放不下：不显示前面的“SPC 科研控制台 /”，页名最多折成两行
  const full = c.textContent.replace(/\s+/g, " ").trim();
  if (over()) c.title = full; else c.removeAttribute("title");
}
function queueFitTopbar() { if (_tbFitRaf || typeof requestAnimationFrame !== "function") return; _tbFitRaf = requestAnimationFrame(() => { _tbFitRaf = 0; fitTopbar(); }); }
if (typeof window !== "undefined" && typeof window.addEventListener === "function") window.addEventListener("resize", queueFitTopbar);
if (typeof document.addEventListener === "function") document.addEventListener("pageshown", queueFitTopbar);
if (typeof document.addEventListener === "function" && typeof MutationObserver === "function") document.addEventListener("DOMContentLoaded", () => {
  const mo = new MutationObserver(queueFitTopbar);
  [document.querySelector(".topactions"), document.getElementById("crumb"), document.getElementById("crumbHome")].forEach(e => { if (e) mo.observe(e, { childList: true, subtree: true, characterData: true }); });
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(queueFitTopbar);
  queueFitTopbar();
});
function showTab(name) {
  const nav = NAV_ALIAS[name] || name;
  if (ARL_PAGES.includes(name)) lsSet(ARL_LAST_KEY, name);
  document.querySelectorAll(NAV_BUTTONS).forEach(b => b.classList.toggle("on", b.dataset.tab === nav));
  document.querySelectorAll("section.tab").forEach(s => s.classList.toggle("hidden", s.id !== "tab-" + name));
  const c = $("crumb"); if (c) c.textContent = PAGE_TITLES[name] || name;
  navMark(name);
  rememberPage(name);
  const first = !pageShownOnce[name]; pageShownOnce[name] = true;
  document.dispatchEvent(new CustomEvent("pageshown", { detail: { name, first, nav } }));
  window.scrollTo(0, 0);
}
// 模块改名后，模块名本身（#export）和英文叫法也能当网址用；旧的页面编号一个没变，照常可用
const PAGE_ALIASES = { arl: "sim", export: "project", manual: "guide", userguide: "guide", empirical: "cases", realdata: "cases", simulation: "sim", methodology: "method", datacenter: "data" };
function goPage(name) { showTab(name); history.replaceState(null, "", "#" + name); }
function initTabs() {
  fillIcons();
  navInit();
  nextInit();
  // “ARL 实验”入口回到上次用的分页
  document.querySelectorAll(NAV_BUTTONS).forEach(b => b.onclick = () => goPage(b.dataset.tab === "sim" ? arlLastPage() : b.dataset.tab));
  document.querySelectorAll("[data-goto]").forEach(b => b.addEventListener("click", () => goPage(b.dataset.goto)));
  let want = (location.hash || "").slice(1);
  if (want === "repro") want = "method";   // 旧的“论文复现”页已并入方法设计页顶部的统一上传
  if (want === "arl") want = arlLastPage();
  if (PAGE_ALIASES[want]) want = PAGE_ALIASES[want];
  showTab(document.getElementById("tab-" + want) ? want : "home");
}

// 小工具：读写浏览器本地存储（不允许存储时静默失败）
function lsGet(key, dflt) { try { const v = JSON.parse(localStorage.getItem(key)); return v === null || v === undefined ? dflt : v; } catch (e) { return dflt; } }
function lsSet(key, v) { try { localStorage.setItem(key, JSON.stringify(v)); } catch (e) { /* 存不下就算了 */ } }

// 侧栏模块默认收起，只展开当前页所在的模块；自己点开的会一直开着、自己收起的保持收起，记在本地。
// 用新的键：以前的版本默认全部展开，旧键（spc-nav-collapsed）里只记着“哪些收起过”，不能当成“想要展开”。
const NAV_KEY = "spc-nav-open";   // { 模块: true 自己点开过 | false 自己收起过 }
function navSetOpen(mod, open) {
  mod.classList.toggle("collapsed", !open);
  const h = mod.querySelector(".modhead"); if (h) h.setAttribute("aria-expanded", open ? "true" : "false");
}
function navInit() {
  const st = lsGet(NAV_KEY, {}) || {};
  document.querySelectorAll(".navmod").forEach(mod => {
    navSetOpen(mod, st[mod.dataset.mod] === true);
    const h = mod.querySelector(".modhead");
    if (h) h.onclick = () => {
      // 窄窗口里目录排成一行行的词，只展开当前模块：点模块名直接去它的第一页
      const first = mod.querySelector(".modbody button[data-tab]");
      if (window.innerWidth <= 760 && !mod.classList.contains("cur") && first) { first.click(); return; }
      const open = mod.classList.contains("collapsed");
      navSetOpen(mod, open);
      const v = lsGet(NAV_KEY, {}) || {}; v[mod.dataset.mod] = open; lsSet(NAV_KEY, v);
    };
  });
}
function navMark(name) {
  const m = moduleOf(name), st = lsGet(NAV_KEY, {}) || {};
  document.querySelectorAll(".navmod").forEach(mod => {
    const cur = !!m && mod.dataset.mod === m.id;
    mod.classList.toggle("cur", cur);
    navSetOpen(mod, cur || st[mod.dataset.mod] === true);   // 离开一个模块就收回去，除非是自己点开的
  });
}

// 最近访问的页面（“当前项目”页用），最多记 6 个，不记首页和当前项目
const RECENT_KEY = "spc-recent-pages";
function rememberPage(name) {
  if (name === "home" || name === "now" || !PAGE_TITLES[name]) return;
  const list = recentPages().filter(p => p !== name);
  list.unshift(name);
  lsSet(RECENT_KEY, list.slice(0, 6));
}
function recentPages() {
  const v = lsGet(RECENT_KEY, []);
  return Array.isArray(v) ? v.filter(p => typeof p === "string" && PAGE_TITLES[p]) : [];
}

// ---------------------------------------------------------------- 右侧“推荐下一步”
// 固定规则：每页 2–4 条建议。go = 跳到哪一页；focus = 跳过去后滚到哪个元素；kind = 统计分析页选哪种分析；
// act = 特殊动作（samples：先载入示例数据；repbtn：指到本页结果区 out 上方的“＋ 加入报告”按钮，还没有结果时提示先计算）。
const NEXT_STEPS = {
  home: [
    { t: "载入示例数据", why: "自带 NIST 公开数据和几份模拟数据，各页功能马上能试。", go: "data", act: "samples" },
    { t: "一键 ARL 对比", why: "把几张控制图校准到同一 ARL₀，再在一串偏移上比较 ARL₁。", go: "sweep", focus: "swRun" },
    { t: "看“界面怎么用”教程", why: "两分钟了解五个模块和右边这一栏怎么用。", go: "help" },
  ],
  now: [
    { t: "画控制图", why: "选一份数据，换控制图种类、改控制限，再看哪些点报警。", go: "cc" },
    { t: "解释报警", why: "找出变化从哪一行开始、是阶跃还是漂移、哪个变量出了问题。", go: "alarm" },
    { t: "导出整个项目", why: "代码、数据、图表、设置和随机种子打成一个压缩包。", go: "project" },
  ],
  data: [
    { t: "画控制图", why: "选刚导入的数据集，先看过程是否稳定。", go: "cc" },
    { t: "做数据体检", why: "先做正态性检验，看分布形状和异常点，再决定控制限和能力分析的算法。", go: "analysis", kind: "normality" },
    { t: "多个变量时用多元控制图", why: "变量之间相关时用 T² 或 PCA 图，并看各变量的贡献。", go: "msa" },
  ],
  causal: [
    { t: "把生成的数据集拿去做多图对比 / 故障定位", why: "数据带故障和根因标签，可以直接算检出率、延迟和定位准确率。", go: "cmp" },
    { t: "检验可解释报警能否找回根因", why: "看报警解释找出的变量和你设的根因是否一致。", go: "alarm" },
    { t: "在“数据”页查看或导出数据集", why: "生成的数据已经存进数据列表，可以导出 CSV 留档。", go: "data" },
  ],
  method: [
    { t: "先给基准图做好 ARL 曲线", why: "新统计量上线后，直接和同一 ARL₀ 下的基准图比较。", go: "sweep" },
    { t: "在研究笔记本里写下统计量的定义", why: "公式、假设和参数先记下来，规格冻结后再做模拟。", go: "notebook" },
    { t: "把复现结果写成知识卡片", why: "复现完一篇论文后生成卡片，进入文献知识库，以后给建议时会引用。", go: "knowledge" },
    { t: "查看现有的质量控制图", why: "看清楚经典图的控制限怎么算，作为新方法的对照。", go: "cc" },
  ],
  nn: [
    { t: "和经典控制图比较 ARL", why: "训练后点“送到模拟页比较”，与 EWMA、MEWMA 校准到同一 ARL₀ 再比。", go: "sim" },
    { t: "画进技术路线图", why: "把网络结构写进方法章节的路线图，导出 PowerPoint 或 draw.io。", go: "diagram" },
    { t: "在研究笔记本里记下结构和训练设置", why: "层、窗口、学习率、种子都记下来，结果可以复现。", go: "notebook" },
  ],
  explain: [
    { t: "和经典控制图比较 ARL", why: "可解释的模型在控制图库里（sparse_ae、attn_pred），可以和 MEWMA 等校准到同一 ARL₀ 再比。", go: "sim" },
    { t: "在真实数据上解释报警", why: "用真实数据集看报警时是哪些变量在起作用。", go: "alarm" },
    { t: "在研究笔记本里记下分解方法", why: "写明用的是精确分解还是近似分解，以及变量顺序或抽样次数。", go: "notebook" },
  ],
  cc: [
    { t: "做过程能力分析", why: "过程稳定之后再算 Cp、Cpk 才有意义。", go: "analysis", kind: "capability" },
    { t: "解释超限点", why: "找出变化从哪一行开始、是阶跃还是漂移、哪个变量出问题。", go: "alarm" },
    { t: "整理进报告", why: "点结果上方的“＋ 加入报告”后，到报告页统一编号、导出。", go: "cc", act: "repbtn", out: "ccOut" },
  ],
  opt: [
    { t: "用优化后的参数做偏移扫描", why: "把得到的参数填回控制图，在整串偏移上验证 ARL。", go: "sweep" },
    { t: "和默认参数的图并排比较", why: "多图对比能看出优化到底带来多少提升。", go: "cmp" },
  ],
  sim: [
    { t: "校准到同一 ARL₀ 并做偏移扫描", why: "公平比较的前提是各图受控 ARL₀ 相同，再看整条 ARL 曲线。", go: "sweep", focus: "swRun" },
    { t: "多图对比与故障定位", why: "一张表看 ARL₀、ARL₁、检出率、延迟和定位准确率。", go: "cmp" },
    { t: "把这条模拟序列存为数据集", why: "存下来以后，可以在分析页做能力分析和检验。", go: "sim", focus: "saveDs" },
  ],
  sweep: [
    { t: "把结果加入报告", why: "ARL 表和曲线是论文数值模拟一节的核心，收进报告统一编号导出。", go: "sweep", act: "repbtn", out: "swOut" },
    { t: "再做多图对比与故障定位", why: "除了 ARL，再比较检出率、延迟和故障定位。", go: "cmp" },
    { t: "换一种故障再扫一遍", why: "在模拟页改故障类型（方差放大、漂移等），检验结论是否稳健。", go: "sim", focus: "ftype" },
  ],
  cmp: [
    { t: "解释报警，找出根因变量", why: "对比找到差异后，用可解释报警看每次报警的原因。", go: "alarm" },
    { t: "把结果加入报告", why: "对比表可以直接作为论文里的结果表。", go: "cmp", act: "repbtn", out: "cmpOut" },
    { t: "换成带标签的真实数据再比一次", why: "模拟结论在真实数据上成立，论文才更有说服力。", go: "data" },
  ],
  analysis: [
    { t: "画控制图", why: "检验和能力分析之外，用控制图看过程随时间的变化。", go: "cc" },
    { t: "用一键流程一次跑完", why: "正态性、控制图、过程能力几步一起做，还能换数据重放。", go: "flow" },
    { t: "把结果加入报告", why: "结果和解读收进报告，一键导出 Word / PDF。", go: "analysis", act: "repbtn", out: "anOut" },
  ],
  msa: [
    { t: "解释多元报警", why: "T² 超限之后，进一步看变化从哪行开始、哪个变量出问题。", go: "alarm" },
    { t: "把结果加入报告", why: "多元图和量具 R&R 的结果收进报告统一导出。", go: "msa", act: "repbtn", out: "msaOut" },
  ],
  alarm: [
    { t: "把结果加入报告", why: "报警解释可以写进论文的实证分析一节。", go: "alarm", act: "repbtn", out: "alOut" },
    { t: "在模拟数据上检验定位准确率", why: "用带根因标签的模拟数据，量化解释方法找对变量的比例。", go: "cmp" },
    { t: "设计一个因果数据集", why: "按因果结构注入故障，造出知道答案的测试数据。", go: "causal" },
  ],
  forecast: [
    { t: "解释残差超限的时段", why: "找出变化点和变化类型。", go: "alarm" },
    { t: "把结果加入报告", why: "预测区间和残差控制图收进报告。", go: "forecast", act: "repbtn", out: "fcOut" },
  ],
  knowledge: [
    { t: "复现其中一篇论文", why: "在方法设计页最上方上传 PDF，选“复现这篇论文”：读出统计量和模拟设定后重跑，对照论文里的 ARL 表。", go: "method" },
    { t: "给我的数据做体检", why: "体检建议会引用知识库提炼出的规则。", go: "data" },
  ],
  paper: [
    { t: "把图表加入报告再导出 Word", why: "论文之外还要一份结果汇总时用“报告与项目”。", go: "report" },
    { t: "画技术路线图", why: "方法一节常配一张技术路线图，画好后可放进论文。", go: "diagram" },
    { t: "在研究笔记本里记下文献", why: "引言只引用笔记本里的文献卡片，先把要引的文献放进去。", go: "notebook" },
  ],
  profile: [
    { t: "按习惯参数做一次 ARL 扫描", why: "扫描页会自动填入档案里保存的目标 ARL₀ 和偏移网格。", go: "sweep" },
    { t: "回到首页", why: "从五个模块里选下一步。", go: "home" },
  ],
  report: [
    { t: "写论文初稿", why: "按摘要、引言、方法、模拟、实证、结论分章，图表自动编号，导出 LaTeX 或 Word。", go: "paper" },
    { t: "画一张技术路线图", why: "论文方法一节常需要技术路线图或监控流程图。", go: "diagram" },
    { t: "在研究笔记本里记下实验", why: "参数、随机种子和结论记进实验记录，方便以后复现。", go: "notebook" },
    { t: "回到首页看还缺哪个模块", why: "按数据中心、方法设计、仿真实验、案例应用、项目导出的顺序检查一遍。", go: "home" },
  ],
  diagram: [
    { t: "把结果加入报告", why: "画好的图和其他结果一起编号导出。", go: "diagram", act: "repbtn", out: "diagOut" },
    { t: "在研究笔记本里写研究方案", why: "路线图的每一步对应方案里的一个任务。", go: "notebook" },
  ],
  flow: [
    { t: "把结果加入报告", why: "流程各步的结果可以一起收进报告。", go: "flow", act: "repbtn", out: "flowOut" },
    { t: "问 AI 这些结论合起来说明什么", why: "AI 助手会核对数字并给出综合解读（需要你自己的密钥）。", go: "ai" },
  ],
  ai: [
    { t: "回到首页继续研究", why: "AI 给出建议后，到对应模块里动手做。", go: "home" },
    { t: "整理报告", why: "AI 润色过的文字和结果一起导出。", go: "report" },
  ],
  notebook: [
    { t: "一键 ARL 对比", why: "方案写好后，先把基准图的 ARL 曲线做出来。", go: "sweep" },
    { t: "设计因果数据集", why: "按方案里的故障场景生成带标签的数据。", go: "causal" },
    { t: "整理报告", why: "实验做完后把结果收进报告。", go: "report" },
  ],
  help: [
    { t: "载入示例数据", why: "教程都用自带的示例数据，先放进来。", go: "data", act: "samples" },
    { t: "回到首页", why: "从五个研究模块里挑一个开始。", go: "home" },
  ],
  project: [
    { t: "写论文初稿", why: "论文初稿是项目的一种导出格式：分章写、图表自动编号，导出 LaTeX、Markdown 或 Word。", go: "paper" },
    { t: "整理报告", why: "把结果收进报告，导出 Word 或 PDF。", go: "report" },
    { t: "在研究笔记本里记下实验", why: "随机种子和结论记进实验记录，和项目文件放在一起。", go: "notebook" },
  ],
  guide: [
    { t: "回到首页", why: "看完指南，从五个模块里挑一个开始。", go: "home" },
    { t: "分步教程", why: "跟着做的教程，每一步用页面上真实的按钮。", go: "help" },
  ],
};
const NEXT_KEY = "spc-next-open";
let NEXT_PAGE = "home";
const nextNarrow = () => typeof window !== "undefined" && window.matchMedia && window.matchMedia("(max-width: 1479px)").matches;

// 载入自带的示例数据。启动时不放任何示例，用户要用时才载入。
// 不带参数 = 全部示例（“载入示例数据”）；{ match: "轴径" } = 只载入名称含这一段的示例（教程、“运行示例”按需取用）
async function loadSampleData(body = {}) {
  const r = await post("/api/data/samples", body || {});
  if (r && r.datasets) setDatasets(r.datasets);
  return r;
}
// 执行一条建议：跳页、选分析种类、滚动到按钮并闪一下
// 推荐下一步里的“把结果加入报告”：滚到本页结果上方的“＋ 加入报告”按钮并闪一下（不替你点，旧结果时按钮本来就不能点）
function nextRepButton(outId) {
  const out = $(outId);
  return out ? out.querySelector(":scope > .repbar:not(.alogbar) button") : null;
}
// 右下角的提示栈：保存结果、操作提示、“已加入分析记录”纵向排队（各自有关闭按钮、各自计时），都在“问 AI”按钮上方，互不遮挡
function floatStack() {
  if (typeof document === "undefined" || !document.body) return null;
  let s = document.getElementById("floatStack");
  if (!s) { s = document.createElement("div"); s.id = "floatStack"; s.className = "float-stack"; document.body.append(s); }
  return s;
}
// 操作提示用自己的元素（#hintNotice），不会把“已保存到：路径”这条保存结果替换掉
function showHintNotice(text) {
  if (typeof document === "undefined" || !document.body) return;
  let box = document.getElementById("hintNotice");
  if (!box) {
    box = document.createElement("div"); box.id = "hintNotice"; box.setAttribute("role", "status"); box.setAttribute("aria-live", "polite");
  }
  (floatStack() || document.body).append(box);
  box.className = "save-notice hint-notice";
  box.textContent = "";
  const t = document.createElement("span"); t.textContent = text; box.append(t);
  const x = iconButton("close", { class: "save-notice-x" }, typeof LANG !== "undefined" && LANG === "en" ? "Close" : "关闭");
  x.addEventListener("click", () => box.remove()); box.append(x);
  clearTimeout(showHintNotice._t);
  showHintNotice._t = setTimeout(() => { if (box.isConnected) box.remove(); }, 8000);
}
async function doStep(step) {
  if (!step) return;
  if (step.act === "samples") { try { await loadSampleData(); } catch (e) { console.warn(e); } }
  goPage(step.go);
  if (step.act === "repbtn") {
    setTimeout(() => {
      const b = nextRepButton(step.out);
      if (!b) { showHintNotice(tr("这一页还没有结果：先算出结果，结果上方就会出现“＋ 加入报告”按钮。")); return; }
      b.scrollIntoView({ behavior: "smooth", block: "center" });
      b.classList.remove("pulse"); void b.offsetWidth; b.classList.add("pulse");
      setTimeout(() => b.classList.remove("pulse"), 2200);
      if (b.disabled) showHintNotice(tr("结果是旧的或正在计算：先重算，再加入报告。"));
    }, 60);
    return;
  }
  if (step.kind && $("anKind")) { $("anKind").value = step.kind; $("anKind").dispatchEvent(new Event("change", { bubbles: true })); }
  if (step.focus) {
    let tries = 0;
    const go = () => {
      const t = $(step.focus);
      if (!t) { if (tries++ < 20) setTimeout(go, 150); return; }
      t.scrollIntoView({ behavior: "smooth", block: "center" });
      t.classList.remove("pulse"); void t.offsetWidth; t.classList.add("pulse");
      setTimeout(() => t.classList.remove("pulse"), 2200);
    };
    setTimeout(go, 60);
  }
}
function nextSetOpen(open, save = true) {
  const p = $("nextPanel"), b = $("nextBtn"); if (!p) return;
  p.classList.toggle("hidden", !open);
  document.body.classList.toggle("nextopen", open);
  if (b) { b.classList.toggle("on", open); b.setAttribute("aria-expanded", open ? "true" : "false"); }
  if (save) lsSet(NEXT_KEY, open);
}
function nextRender() {
  const list = $("nextList"); if (!list) return;
  const page = NEXT_PAGE, m = moduleOf(page);
  const ctx = $("nextCtx");
  if (ctx) {
    ctx.innerHTML = "";
    if (m && m.num) ctx.append(el("span", { class: "modnum mod-" + m.id }, String(m.num)), el("span", {}, m.name), el("span", { class: "sep" }, "·"));
    ctx.append(el("span", {}, PAGE_TITLES[page] || page));
  }
  list.innerHTML = "";
  (NEXT_STEPS[page] || NEXT_STEPS.home).forEach(step => {
    const b = el("button", { class: "nextitem", type: "button" });
    const tm = moduleOf(step.go);
    const ic = icon(PAGE_ICONS[step.go] || "arrow", "ico" + (tm ? " mod-" + tm.id : ""));
    const txt = el("span", { class: "nexttext" });
    txt.append(el("b", {}, step.t), el("span", { class: "why" }, step.why));
    b.append(ic, txt, icon("arrow", "ico go"));
    b.onclick = () => { if (nextNarrow()) nextSetOpen(false, false); doStep(step); };
    list.append(b);
  });
}
function nextInit() {
  const p = $("nextPanel"); if (!p || p.dataset.ready) return;
  p.dataset.ready = "1";
  const saved = lsGet(NEXT_KEY, null);
  nextSetOpen(saved === null ? !nextNarrow() : (!!saved && !nextNarrow()), false);
  const b = $("nextBtn"); if (b) b.onclick = () => { const open = p.classList.contains("hidden"); nextSetOpen(open, !nextNarrow()); if (open && p._closable) p._closable.touch(); };
  const c = $("nextClose"); if (c) c.onclick = () => nextSetOpen(false, !nextNarrow());
  document.addEventListener("pageshown", ev => { NEXT_PAGE = ev.detail.name; nextRender(); });
  // 窄窗口时它盖在内容上面，是浮层：Esc 或点外面就收起（宽窗口时是固定的侧栏，只用 × 或顶栏按钮收起）
  p._closable = makeClosable(p, { button: false, outside: true, ignore: [b], isOpen: () => nextNarrow() && !p.classList.contains("hidden"),
                    onClose: () => nextSetOpen(false, false) });
  // 窗口从宽变窄时先收起（免得盖住内容），变宽时恢复记住的状态
  const mq = window.matchMedia && window.matchMedia("(max-width: 1479px)");
  const onMq = () => nextSetOpen(mq.matches ? false : lsGet(NEXT_KEY, true) !== false, false);
  if (mq && mq.addEventListener) mq.addEventListener("change", onMq);
  else if (mq && mq.addListener) mq.addListener(onMq);
}

// ---------------------------------------------------------------- 智能解读
// 数学排版见 mathui.js；没加载它时（单独跑某个脚本的测试）退化成纯文字
if (typeof mathInto !== "function") var mathInto = (n, s) => { if (n) n.textContent = s == null ? "" : String(s); return n; };
if (typeof mathPlain !== "function") var mathPlain = (s) => (s == null ? "" : String(s));
// interp = {level, zh:{headline, findings, checks, cautions, next}, en:{...}}；kind 与 result 用于“AI 增强解读”
// 发给 AI 之前先把长数组换成说明（服务器同样会省略），免得请求体超过 64 KB 的上限
function slimForAi(v) {
  if (Array.isArray(v)) return v.length > 60 ? `（${v.length} 项，已省略）` : v.map(slimForAi);
  if (v && typeof v === "object") {
    const o = {};
    Object.entries(v).forEach(([k, x]) => { if (k !== "interpretation" || typeof x !== "object") o[k] = slimForAi(x); });
    o.interpretation = v.interpretation;
    return o;
  }
  return v;
}
const LEVEL_TEXT = { good: ["达标", ""], warn: ["需注意", "amber"], bad: ["不达标", "amber"], info: ["说明", "blue"] };
function insightBlock(interp, kind, result) {
  const box = el("div", { class: "insight " + (interp && interp.level || "info") });
  const draw = () => {
    box.innerHTML = "";
    if (!interp) return;
    const d = interp[(typeof LANG !== "undefined" && LANG === "en") ? "en" : "zh"] || interp.zh;
    const [lt, lc] = LEVEL_TEXT[interp.level] || LEVEL_TEXT.info;
    const head = el("div", { class: "ihead" });
    head.append(el("span", { class: "ititle" }, "智能解读"), el("span", { class: "tag " + lc }, lt),
                el("span", { class: "small" }, "按计算结果套用固定规则生成，不联网"));
    // 解读里的 $...$ 按数学排版（真上下标、斜体变量）；dataset.plain 留给报告导出用
    box.append(head, mathInto(el("div", { class: "ihl" }), d.headline, { live: false }));
    const sec = (title, items, cls) => {
      if (!items || !items.length) return;
      box.append(el("h4", {}, title));
      const ul = el("ul", cls ? { class: cls } : {});
      items.forEach(it => {
        if (Array.isArray(it)) ul.append(mathInto(el("li", { class: it[0] === true ? "y" : it[0] === false ? "n" : "" }), it[1], { live: false }));
        else ul.append(mathInto(el("li", {}), it, { live: false }));
      });
      box.append(ul);
    };
    sec("判断依据", d.checks, "checks");
    sec("主要发现", d.findings);
    sec("注意事项", d.cautions);
    sec("下一步建议", d.next);
    const foot = el("div", { class: "ifoot" });
    const btn = el("button", { class: "btn-small" }, "AI 增强解读");
    const note = el("span", { class: "small" }, "需要先在“AI 助手”页填好密钥；只用上面的数字，不另外计算。");
    foot.append(btn, note); box.append(foot);
    const aiBox = el("div", { class: "aitext hidden" }); box.append(aiBox);
    btn.onclick = async () => {
      btn.disabled = true; note.textContent = "正在请 AI 写解读……";
      try {
        const r = await post("/api/ai/explain", { kind, lang: (typeof LANG !== "undefined" ? LANG : "zh"), result: slimForAi(result) });
        aiBox.textContent = "";
        aiBox.append(cornerClose(aiBox, closeButton(() => aiBox.classList.add("hidden"))), el("span", {}, r.text || "（AI 没有给出文字）"));
        aiBox.classList.remove("hidden");
        note.textContent = r.note || "以下由 AI 根据上面的结果写成，请核对数字。";
      } catch (e) { note.textContent = e.message; }
      btn.disabled = false;
    };
    makeCollapsible(box, { header: head });   // 解读较长，可以收起；重画时保留开合状态
  };
  draw();
  onLangWhileConnected(box, draw);
  return box;
}

// 切换语言时重画还在页面上的结果块。所有块共用 document 上的一个监听器，已经不在页面上的块顺手去掉
// （H317：以前每画一次结果就在 document 上多挂一个监听器，旧结果的监听器一直不去）
function onLangWhileConnected(box, fn) {
  const items = onLangWhileConnected.items || (onLangWhileConnected.items = new Set());
  // 刚建好、还没放进页面的块也不算“不在页面上”：只去掉放进去过、后来拿掉的（一次结果里可能先后建好几块再一起放）
  items.forEach(it => { if (it.box.isConnected) it.seen = true; else if (it.seen) items.delete(it); });
  items.add({ box, fn, seen: false });
  if (!onLangWhileConnected.bound) {
    onLangWhileConnected.bound = true;
    document.addEventListener("langchange", () => {
      [...items].forEach(it => { if (it.box.isConnected) { it.seen = true; it.fn(); } else items.delete(it); });
    });
  }
}

// ---------------------------------------------------------------- 图框：标题 + 下载 SVG
function figure(title, svg) {
  const f = el("div", { class: "figure" }), head = el("div", { class: "ftitle" });
  const name = (title || "figure").replace(/[\\/:*?"<>|\s]+/g, "_");
  const btns = el("span", { class: "fbtns" });
  if (typeof FigStyle !== "undefined") {   // 统一的“导出 ▾”菜单：SVG、300 / 600 dpi PNG、PDF，样式和屏幕一致
    btns.append(FigStyle.exportMenu(svg, name));
    head.append(el("span", {}, title || ""), btns);
    f.append(head, svg);
    return f;
  }
  const mk = (label, tip, fmtName) => {
    const b = el("button", { class: "btn-small", title: tip }, label);
    b.onclick = () => (fmtName === "svg" ? downloadSVG(svg, name) : exportFigure(svg, name, fmtName, b));
    return b;
  };
  btns.append(mk("SVG", "下载为 SVG 矢量图（可放进论文或用 Illustrator、Inkscape 编辑）", "svg"),
              mk("PNG", "下载为高分辨率 PNG（分辨率和宽度在“报告与项目”页设置，默认 300 dpi、16 厘米宽）", "png"),
              mk("PDF", "下载为单页 PDF（按所选分辨率）", "pdf"));
  head.append(el("span", {}, title || ""), btns);
  f.append(head, svg);
  return f;
}
// 把网页里的 SVG 整理成可以单独保存的文件内容（CSS 变量换成实际颜色，补上字体样式）
function svgString(svg) {
  if (typeof FigStyle !== "undefined") return FigStyle.serialize(svg);   // 每个元素的计算样式都写进去，和屏幕上一致
  const clone = svg.cloneNode(true);
  clone.setAttribute("xmlns", "http://www.w3.org/2000/svg");
  const css = getComputedStyle(document.documentElement);
  const fix = (v) => v && v.replace(/var\((--[\w-]+)\)/g, (_, k) => css.getPropertyValue(k).trim() || "#000");
  clone.querySelectorAll("*").forEach(n => ["stroke", "fill"].forEach(a => { if (n.getAttribute(a)) n.setAttribute(a, fix(n.getAttribute(a))); }));
  const style = document.createElementNS("http://www.w3.org/2000/svg", "style");
  style.textContent = "text{font-family:Helvetica,Arial,'PingFang SC','Microsoft YaHei',sans-serif;font-size:11px;fill:#4a564f}text.lbl{font-weight:600;font-size:10.5px}";
  clone.prepend(style);
  return new XMLSerializer().serializeToString(clone);
}
// 返回保存结果（见 saveFile）；opts.notice=false 时不在右下角另弹提示，由调用方在页面上写
function downloadSVG(svg, name, opts = {}) {
  const blob = new Blob([svgString(svg)], { type: "image/svg+xml" });
  if (typeof saveFile === "function") return saveFile(blob, name + ".svg", opts);
  const a = el("a", { href: URL.createObjectURL(blob), download: name + ".svg" }); a.click();
  return Promise.resolve({ ok: true, mode: "browser", name: name + ".svg" });
}

// ---------------------------------------------------------------- 面板折叠与关闭（各页共用）
// makeCollapsible(box, {header, title, open, key, onToggle})：把 box 的标题行变成开关（右侧有箭头），收起后只留标题行。
//   header：作标题行的元素（默认取 box 的第一个子元素，须是 h2 / h3 / h4）；没有标题行时可给 title，自动在最前面加一个 h3。
//   open：默认是否展开（默认 true）；key：给了就把收起 / 展开记在本地，下次打开同一面板时沿用。
//   返回控制器 {box, header, toggle, open(), close(), toggleOpen(), isOpen(), set(open, save)}，同时挂在 box._pu 上。
//   对同一个 box 重复调用是安全的：标题行还在就直接返回原控制器；标题行被重画了就挂到新标题行上，并保留原来的开合状态。
// makeClosable(box, {onClose, esc, outside, button, header, isOpen, ignore, label})：临时浮层 / 抽屉 / 弹出框用。
//   加一个 × 按钮（button:false 时不加），Esc 关闭（只关最上面那一个），outside:true 时点浮层外面也关闭。
//   返回 {close(), touch(), destroy(), button}；浮层再次打开时调用 touch()，让它成为 Esc 先关的那一个。
// closeButton(onClick, label)：做一个统一样式的 × 按钮。
// enhancePanels(root)：给页面上带标题行的 .panel（以及只装着一个 xxxOut 结果区的 .panel）都加上折叠开关；
//   新加入页面的面板会自动处理。<details>、对话框（role=dialog）里的面板不处理；不想要开关的面板加 data-nocollapse 属性。
// 和输入框关联的标签：没有编号就补一个；input 可以是外面包了一层的控件（取里面第一个输入框）。点标签会跳到输入框，读屏软件能读出名字
let LABEL_SEQ = 0;
function labelFor(text, input) {
  const lab = el("label", {}, text);
  const box = input && /^(INPUT|SELECT|TEXTAREA)$/i.test(input.tagName || "") ? input : (input && input.querySelector ? input.querySelector("input,select,textarea") : null);
  if (box) { if (!box.id) box.id = "lf" + (++LABEL_SEQ); lab.setAttribute("for", box.id); }
  return lab;
}

// 后端给的过程、故障代号（iid、AR1(phi=0.5)-t5、mean_shift(delta=1)……）写成界面上的名字；认不出的原样返回
function procLabel(s) {
  const m = /^(iid|AR1\(phi=([-\d.]+)\)|(MV|VAR1)\(p=(\d+),(\w+) rho=([-\d.]+)(?:,phi=([-\d.]+))?\))(?:-(t|gamma|lognorm)([\d.]+))?(-dir_all)?$/.exec(String(s || ""));
  if (!m) return String(s ?? "");
  const out = [];
  if (m[3]) {
    out.push(zhEn(`${m[4]} 个变量，相关系数 ρ=${m[6]}`, `${m[4]} variables, correlation ρ=${m[6]}`));
    if (m[3] === "VAR1") out.push(zhEn(`向量自回归 φ=${m[7]}`, `vector autoregression φ=${m[7]}`));
  } else out.push(m[1] === "iid" ? zhEn("独立同分布", "i.i.d.") : zhEn(`AR(1) 自相关 φ=${m[2]}`, `AR(1) autocorrelation φ=${m[2]}`));
  if (m[8]) out.push({ t: zhEn(`t 分布噪声（自由度 ${m[9]}）`, `t noise (${m[9]} df)`), gamma: zhEn(`伽马噪声（形状 ${m[9]}）`, `gamma noise (shape ${m[9]})`), lognorm: zhEn(`对数正态噪声（σ=${m[9]}）`, `lognormal noise (σ=${m[9]})`) }[m[8]]);
  return out.join(zhEn("，", ", "));
}
function faultLabel(s) {
  s = String(s ?? "");
  if (s === "IC" || s === "none") return zhEn("无故障", "no fault");
  const m = /^(\w+)(?:\((.*?)\))?(.*)$/.exec(s); if (!m) return s;
  const sel = typeof document !== "undefined" && document.getElementById ? document.getElementById("ftype") : null;
  const o = sel && sel.options ? [...sel.options].find(x => x.value === m[1]) : null;
  if (!o) return s;
  const name = o.textContent.replace(/[（(](多元|multivariate)[）)]$/, "").replace(/\s+x\s*[+·×][^\u4e00-\u9fff]*$/, "").trim();   // 去掉“（多元）”和“x+δ”这样的公式
  const args = [m[2], (m[3] || "").replace(/^,/, "")].filter(Boolean).join("，")
    .replace(/\bdelta=/g, "δ=").replace(/\btau=(\d+)/g, (_, t) => zhEn(`从第 ${t} 点开始`, `from point ${t}`)).replace(/\bphi_new=/g, "φ→").replace(/\brho_new=/g, "ρ→").replace(/\bperiod=/g, zhEn("周期 ", "period "))
    .replace(/\bgap=/g, zhEn("间隔 ", "gap ")).replace(/\bdf=/g, zhEn("自由度 ", "df ")).replace(/\bvars=/g, zhEn("变量 ", "variables ")).replace(/,/g, zhEn("，", ", "));
  return args ? `${name}${zhEn("（", " (")}${zhEn(args, args.replace(/，/g, ", "))}${zhEn("）", ")")}` : name;
}
const PANEL_KEY = "spc-panel-collapsed";
const PU_LABEL = { collapse: "收起", expand: "展开", close: "关闭", result: "结果" };
const puT = (s) => (typeof tr === "function" ? tr(s) : s);
if (typeof I18N_DICT !== "undefined") Object.assign(I18N_DICT, { "收起": "Collapse", "展开": "Expand", "关闭": "Close", "结果": "Results",
  "体检结果": "Check results", "清除结果": "Clear results", "收起列表": "Hide list", "收起（Esc）": "Collapse (Esc)" });
function panelUiStyle() {
  if (typeof document === "undefined" || !document.head || !document.createElement) return;
  if (document.getElementById && document.getElementById("panel-ui")) return;
  const s = document.createElement("style");
  s.setAttribute("id", "panel-ui");
  s.textContent = `
.pu-head { cursor:pointer; display:flex; align-items:center; gap:8px; }
.pu-head > .pu-toggle { margin-left:auto; }
/* 折叠箭头和 × 都是方形图标按钮：图标在正中，悬停只换底色，不改边框粗细，点的时候不会跳 */
.pu-toggle, .pu-close { display:inline-flex; align-items:center; justify-content:center; flex:none; box-sizing:border-box;
  width:var(--ibtn-sm,24px); height:var(--ibtn-sm,24px); padding:0; margin:0; border:1px solid transparent; background:transparent;
  border-radius:var(--ibtn-radius,6px); line-height:0; font-size:0; color:var(--muted); cursor:pointer; vertical-align:middle; }
.pu-toggle svg, .pu-close svg { display:block; flex:none; width:var(--icon-md,16px); height:var(--icon-md,16px); }
.pu-toggle:hover { background:var(--mint); border-color:transparent; color:var(--green); }
.pu-toggle svg { transition:transform .15s ease; transform-origin:50% 50%; }
.pu-box.pu-collapsed > .pu-head > .pu-toggle svg { transform:rotate(-90deg); }
.pu-box.pu-collapsed > :not(.pu-head) { display:none !important; }
.pu-box.pu-collapsed > .pu-head { margin-bottom:0; }
.pu-close:hover { background:var(--danger-bg); border-color:transparent; color:var(--bad); }
/* 放在框右上角的 ×（cornerClose）：相对框定位，离上、右边一样远；框右侧留出按钮的位置，文字不会钻到按钮下面 */
:where(.pu-hascorner) { position:relative; }
.pu-hascorner { padding-right:calc(var(--ibtn-sm,24px) + 2 * var(--corner-sm,6px)) !important; }
.pu-corner { position:absolute; top:var(--corner-sm,6px); right:var(--corner-sm,6px); z-index:1; }
`;
  document.head.append(s);
}
function closeButton(onClick, label) {
  const t = puT(label || PU_LABEL.close);
  const b = el("button", { type: "button", class: "pu-close", title: t, "aria-label": t });
  b.innerHTML = iconSvg("close");
  b.addEventListener("click", (ev) => { if (ev && ev.stopPropagation) ev.stopPropagation(); onClick(ev); });
  return b;
}
// 把 × 按钮固定在 box 的右上角（不随框里内容换行跑到别处）；返回按钮本身，方便写 box.append(cornerClose(box, closeButton(...)))
function cornerClose(box, btn) {
  panelUiStyle();
  if (box && box.classList) box.classList.add("pu-hascorner");
  if (btn && btn.classList) btn.classList.add("pu-corner");
  return btn;
}
// 只有图标的方形按钮（关闭、删除）：画 SVG 图标，不用“×”字符（字符在各字体里高低不一，看着不居中）。
// attrs 里的 class 会和 iconbtn 合在一起；给了 label 就同时作悬停提示和读屏文字（只给 title 时读屏软件读 title）。
function iconButton(name, attrs = {}, label) {
  const cls = ["iconbtn", attrs.class].filter(Boolean).join(" ");
  const b = el("button", Object.assign({ type: "button" }, attrs, { class: cls }));
  if (label) { if (!attrs.title) b.setAttribute("title", label); b.setAttribute("aria-label", label); }
  b.append(icon(name));
  return b;
}
function makeCollapsible(box, opts = {}) {
  if (!box) return null;
  panelUiStyle();
  const old = box._pu;
  const oldAlive = old && !(typeof old.header.contains === "function" && !old.header.contains(old.toggle))
    && !(typeof box.contains === "function" && !box.contains(old.header));
  if (oldAlive && (!opts.header || opts.header === old.header)) return old;
  let header = opts.header || null;
  if (!header) {
    const first = box.firstElementChild || (box.children || []).find(c => c && c.tagName);
    if (first && /^H[234]$/i.test(first.tagName || "")) header = first;
  }
  if (!header && opts.title) {
    header = el(opts.headTag || "h3", { class: "pu-made" }, puT(opts.title));
    if (typeof box.prepend === "function") box.prepend(header); else box.append(header);
  }
  if (!header) return null;
  const stored = opts.key ? lsGet(PANEL_KEY, {}) : {};
  let isOpen = opts.key && typeof stored[opts.key] === "boolean" ? !stored[opts.key]
    : (old ? old.isOpen() : (opts.open === undefined ? true : !!opts.open));
  box.classList.add("pu-box");
  header.classList.add("pu-head");
  const toggle = el("button", { type: "button", class: "pu-toggle" });
  toggle.innerHTML = iconSvg("chevron");
  header.append(toggle);
  const ctrl = {
    box, header, toggle, key: opts.key || null,
    isOpen: () => isOpen,
    set(open, save = true) {
      isOpen = !!open;
      box.classList.toggle("pu-collapsed", !isOpen);
      toggle.setAttribute("aria-expanded", isOpen ? "true" : "false");
      const t = puT(isOpen ? PU_LABEL.collapse : PU_LABEL.expand);
      toggle.setAttribute("title", t); toggle.setAttribute("aria-label", t);
      if (save && ctrl.key) { const st = lsGet(PANEL_KEY, {}); if (isOpen) delete st[ctrl.key]; else st[ctrl.key] = true; lsSet(PANEL_KEY, st); }
      if (typeof opts.onToggle === "function") opts.onToggle(isOpen);
    },
    open() { ctrl.set(true); }, close() { ctrl.set(false); }, toggleOpen() { ctrl.set(!isOpen); },
  };
  toggle.addEventListener("click", (ev) => { if (ev && ev.stopPropagation) ev.stopPropagation(); ctrl.toggleOpen(); });
  header.addEventListener("click", (ev) => {
    const t = ev && ev.target;
    // 标题行里的其他按钮、链接、输入框照常工作，不触发折叠
    if (t && t !== header && typeof t.closest === "function" && t.closest("button, a, input, select, textarea, label, summary")) return;
    ctrl.toggleOpen();
  });
  ctrl.set(isOpen, false);
  box._pu = ctrl;
  return ctrl;
}

// Esc 只关最上面（最近打开）的一个浮层
const CLOSABLES = [];
let closableKeysOn = false;
function closableEsc(ev) {
  if (!ev || ev.key !== "Escape" || ev.defaultPrevented) return false;
  for (let i = CLOSABLES.length - 1; i >= 0; i--) {
    const c = CLOSABLES[i];
    if (c.dead) { CLOSABLES.splice(i, 1); continue; }
    if (c.esc && c.isOpen()) { if (ev.preventDefault) ev.preventDefault(); c.close(); return true; }
  }
  return false;
}
function closableKeys() {
  if (closableKeysOn || typeof document === "undefined" || !document.addEventListener) return;
  closableKeysOn = true;
  document.addEventListener("keydown", closableEsc);
  document.addEventListener("pointerdown", (ev) => {
    const t = ev && ev.target;
    CLOSABLES.slice().forEach(c => {
      if (!c.outside || c.dead || !t || !c.isOpen()) return;
      if (typeof c.box.contains === "function" && c.box.contains(t)) return;
      if (c.ignore.some(n => n && typeof n.contains === "function" && n.contains(t))) return;
      c.close();
    });
  }, true);
}
function makeClosable(box, opts = {}) {
  if (!box) return null;
  panelUiStyle(); closableKeys();
  const c = {
    box, esc: opts.esc !== false, outside: !!opts.outside, ignore: opts.ignore || [], dead: false, button: null,
    isOpen: opts.isOpen || (() => !box.classList.contains("hidden") && box.isConnected !== false),
    close() { if (typeof opts.onClose === "function") opts.onClose(); else box.classList.add("hidden"); },
    touch() { const i = CLOSABLES.indexOf(c); if (i >= 0) CLOSABLES.splice(i, 1); if (!c.dead) CLOSABLES.push(c); },
    destroy() { c.dead = true; const i = CLOSABLES.indexOf(c); if (i >= 0) CLOSABLES.splice(i, 1); },
  };
  if (opts.button !== false) {
    c.button = closeButton(() => c.close(), opts.label);
    if (opts.header) opts.header.append(c.button);
    else box.append(cornerClose(box, c.button));
  }
  CLOSABLES.push(c);
  return c;
}

function enhancePanels(root) {
  root = root || (typeof document !== "undefined" ? document : null);
  if (!root || typeof root.querySelectorAll !== "function") return 0;
  let n = 0;
  root.querySelectorAll(".panel").forEach(p => {
    // <details> 自己就能收起；对话框里的面板用对话框自己的关闭按钮；data-nocollapse 表示不要开关
    if ((p.tagName || "").toUpperCase() === "DETAILS" || (typeof p.closest === "function" && p.closest("[data-nocollapse], [role=dialog]"))) return;
    if (p._pu && !(typeof p.contains === "function" && (!p.contains(p._pu.toggle) || !p.contains(p._pu.header)))) return;
    const first = p.firstElementChild;
    if (!first) return;
    const sec = typeof p.closest === "function" ? p.closest("section.tab") : null, page = sec ? sec.id.replace(/^tab-/, "") : "";
    let opts = null;
    if (/^H[234]$/i.test(first.tagName || "")) {
      opts = { header: first, key: p.id ? "#" + p.id : `${page}:${first.textContent.trim().slice(0, 40)}` };
      // 设置面板（有输入框、下拉框）默认收起，页面一打开不显得乱；放着主按钮的面板保持展开，免得找不到“运行”
      const isSettings = typeof p.querySelector === "function" && p.querySelector("input, select, textarea")
        && !p.querySelector("button.primary") && !p.hasAttribute("data-open")
        && !(typeof p.matches === "function" && p.matches(".grid2 > :first-child > .panel:first-child"));   // 设置栏的第一块（选数据、选图）是最先要填的：开着
      if (isSettings) opts.open = false;
    }
    else if (p.children.length === 1 && /Out$/.test(first.id || "")) opts = { title: PU_LABEL.result, key: `${page}:#${first.id}` };
    if (opts && makeCollapsible(p, opts)) n++;
  });
  return n;
}
function panelUiInit() {
  panelUiStyle(); closableKeys();
  enhancePanels(document);
  document.addEventListener("pageshown", () => enhancePanels(document));
  if (typeof MutationObserver === "function" && document.body) {
    let pending = false;
    new MutationObserver(() => {
      if (pending) return; pending = true;
      setTimeout(() => { pending = false; enhancePanels(document); }, 30);
    }).observe(document.body, { childList: true, subtree: true });
  }
}
if (typeof window !== "undefined") Object.assign(window, { makeCollapsible, makeClosable, closeButton, enhancePanels });
if (typeof window !== "undefined") Object.assign(window, { cornerClose, iconButton });

// 左上角标题与面包屑：点一下回到首页
document.addEventListener("DOMContentLoaded", () => {
  panelUiInit();
  fillIcons();
  const home = e => { if (e) e.preventDefault(); goPage("home"); };
  const b = document.getElementById("brandHome");
  if (b) { b.addEventListener("click", home); b.addEventListener("keydown", e => { if (e.key === "Enter" || e.key === " ") home(e); }); }
  const c = document.getElementById("crumbHome");
  if (c) c.addEventListener("click", home);
});

if (typeof module !== "undefined") module.exports = { ICONS, MODULES, PAGE_ICONS, PAGE_TITLES, NEXT_STEPS, iconSvg, moduleOf, makeCollapsible, makeClosable, closeButton, enhancePanels };

// ---------------------------------------------------------------- 独立窗口（桌面版）里的保存与打印
// 桌面安装包把界面放在独立程序窗口里（pywebview）。那里没有浏览器的下载栏和弹出窗口。
// 保存文件按这个顺序：
//   1. 桌面程序的“桥”（window.pywebview.api.save_file）：弹出系统的“存储为”对话框；
//   2. 桥没接上时：交给本机服务器直接存进“下载”文件夹（/api/desktop/save，不覆盖同名文件）；
//   3. 普通浏览器：交给浏览器下载。
// 每次保存都会在右下角告诉你结果（存到了哪里 / 取消了 / 没存成），不会再把文件内容直接显示在窗口里。
const DESKTOP = { shell: false, downloads: null, checked: false };
function desktopShell() { return DESKTOP.shell || !!(typeof window !== "undefined" && window.pywebview); }
function inDesktopWindow() { return !!(window.pywebview && window.pywebview.api && window.pywebview.api.save_file); }
function desktopStatus() {
  if (DESKTOP.checked || typeof fetch !== "function") return Promise.resolve(DESKTOP);
  return fetch("/api/desktop/status", { credentials: "same-origin" }).then(r => r.ok ? r.json() : {}).then(j => {
    DESKTOP.shell = !!(j && j.desktop); DESKTOP.downloads = (j && j.downloads) || null; DESKTOP.checked = true; return DESKTOP;
  }).catch(() => { DESKTOP.checked = true; return DESKTOP; });
}
// 关窗口前的提醒（桌面版）：网页里才知道的没保存的内容（论文初稿改了没存等）各页用 registerUnsaved(fn) 登记，
// fn() 返回一句中文或空。桌面窗口里每 3 秒汇总一次，有变化才报给本机服务器（/api/desktop/unsaved）；
// 桌面程序据此在关窗口时弹中文确认框（数据集有没有保存，服务器自己就知道）。普通浏览器里用各页的 beforeunload。
const UNSAVED_CHECKS = [];
function registerUnsaved(fn) { if (typeof fn === "function") UNSAVED_CHECKS.push(fn); }
function unsavedUiItems() {
  const out = [];
  UNSAVED_CHECKS.forEach(fn => { try { const t = fn(); if (t) out.push(String(t)); } catch (e) { /* 一页出错不影响别的 */ } });
  return out;
}
let UNSAVED_SENT = null;
async function unsavedReport() {
  if (!DESKTOP.shell) return false;
  const items = unsavedUiItems(), key = JSON.stringify(items);
  if (key === UNSAVED_SENT) return false;
  try {
    const r = await fetch("/api/desktop/unsaved", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ items }) });
    if (r.ok) UNSAVED_SENT = key;
  } catch (e) { /* 下次再报 */ }
  return true;
}
let UNSAVED_TIMER = null;
function unsavedWatch() {        // 只在桌面版里开（desktopStatus 确认是桌面版以后）
  if (UNSAVED_TIMER || typeof setInterval !== "function") return;
  UNSAVED_TIMER = setInterval(() => { unsavedReport(); }, 3000);
}
if (typeof window !== "undefined" && typeof document !== "undefined" && typeof fetch === "function")
  desktopStatus().then(d => { if (d && d.shell) unsavedWatch(); });
// 等桌面程序的桥接好（窗口刚打开时它可能还没就绪），最多等 timeout 毫秒；没有桥就返回 null
function desktopBridge(method, timeout = 1500) {
  const has = () => window.pywebview && window.pywebview.api && typeof window.pywebview.api[method] === "function";
  if (has()) return Promise.resolve(window.pywebview.api);
  if (!window.pywebview) return Promise.resolve(null);
  return new Promise(res => {
    let done = false;
    const finish = () => { if (!done) { done = true; res(has() ? window.pywebview.api : null); } };
    window.addEventListener("pywebviewready", finish, { once: true });
    setTimeout(finish, timeout);
  });
}
function blobWithCharset(blob) {   // 文本类文件写明 UTF-8，浏览器打开时中文不会乱码
  const t = blob.type || "";
  if (/^(text\/|application\/(json|xml|x-tex|javascript))/.test(t) && !/charset=/i.test(t)) return new Blob([blob], { type: t + ";charset=utf-8" });
  return blob;
}
async function blobToB64(blob) {
  const buf = new Uint8Array(await blob.arrayBuffer());
  let bin = ""; for (let i = 0; i < buf.length; i += 0x8000) bin += String.fromCharCode.apply(null, buf.subarray(i, i + 0x8000));
  return btoa(bin);
}
const _nativeAnchorClick = typeof HTMLAnchorElement !== "undefined" ? HTMLAnchorElement.prototype.click : null;
function browserDownload(blob, name) {
  const url = URL.createObjectURL(blobWithCharset(blob));
  const a = document.createElement("a"); a.href = url; a.setAttribute("download", name); a.setAttribute("data-spc-native", "1");
  document.body.append(a);
  if (_nativeAnchorClick) _nativeAnchorClick.call(a); else a.click();
  a.remove(); setTimeout(() => URL.revokeObjectURL(url), 8000);
  return { ok: true, mode: "browser", name };
}
// 保存一个文件，返回 {ok, mode: "dialog"|"desktop-server"|"browser", path?, cancelled?, error?}
async function saveFile(blob, name, opts = {}) {
  name = String(name || "download");
  let r;
  try {
    if (desktopShell() || (await desktopStatus()).shell) {
      const api = await desktopBridge("save_file");
      if (api) {
        r = await api.save_file(name, await blobToB64(blob));
        r = Object.assign({ mode: "dialog", name }, r || { ok: false, error: "没有回应" });
        if (r.ok || r.cancelled) { if (opts.notice !== false) showSaveNotice(r); return r; }
      }
      // 桥没接上，或对话框打不开：由本机服务器存进“下载”文件夹
      const j = await post("/api/desktop/save", { filename: name, data_b64: await blobToB64(blob) });
      r = Object.assign({ mode: "desktop-server", name }, j);
    } else {
      r = browserDownload(blob, name);
    }
  } catch (e) {
    r = { ok: false, name, error: (e && e.message) || String(e) };
  }
  if (opts.notice !== false) showSaveNotice(r);
  return r;
}
// 保存结果的一句话说明（项目导出页等也用它写自己的提示）
function saveResultText(r) {
  const en = typeof LANG !== "undefined" && LANG === "en";
  if (!r) return "";
  if (r.cancelled) return en ? "Saving was cancelled; no file was written." : "已取消保存，没有写入文件。";
  if (!r.ok) return (en ? "The file was not saved: " : "文件没有存成：") + (r.error || "");
  if (r.mode === "browser") return en ? `Handed to the browser as ${r.name}; see the browser's downloads list for where it went.`
    : `已交给浏览器下载：${r.name}（保存位置见浏览器的下载列表）`;
  return (en ? "Saved to: " : "已保存到：") + (r.path || r.name);
}
function showSaveNotice(r) {
  if (typeof document === "undefined" || !document.body) return;
  let box = document.getElementById("saveNotice");
  if (!box) {
    box = document.createElement("div"); box.id = "saveNotice"; box.setAttribute("role", "status"); box.setAttribute("aria-live", "polite");
  }
  (floatStack() || document.body).append(box);
  box.className = "save-notice " + (r && r.ok ? "ok" : r && r.cancelled ? "" : "err");
  box.textContent = "";
  const t = document.createElement("span"); t.textContent = saveResultText(r); box.append(t);
  const x = iconButton("close", { class: "save-notice-x" }, typeof LANG !== "undefined" && LANG === "en" ? "Close" : "关闭");
  x.addEventListener("click", () => box.remove()); box.append(x);
  clearTimeout(showSaveNotice._t);
  if (r && (r.ok || r.cancelled)) showSaveNotice._t = setTimeout(() => { if (box.isConnected) box.remove(); }, 12000);
}
// 独立打开的 HTML（打印页、论文预览）自带的安全策略：不运行任何脚本（只按哈希放行下面这行打印脚本）、
// 不连网站、图片只认 data:、不能提交表单。和服务器端 svgsafe.py 的 PREVIEW_CSP 相同（测试核对）。
const PRINT_SCRIPT = "setTimeout(function(){window.print()},400)";
const PREVIEW_CSP = "default-src 'none'; script-src 'sha256-mCiGzRkujJzZbWF6YeUYWNAxMZy7y9efc1hmEdtWLzw='; style-src 'unsafe-inline'; " +
  "img-src data:; font-src data:; form-action 'none'; base-uri 'none'";
const PREVIEW_CSP_META = `<meta http-equiv="Content-Security-Policy" content="${PREVIEW_CSP}">`;
function withPreviewCsp(html) {
  const s = String(html || "");
  const m = /^\s*<!DOCTYPE[^>]*>/i.exec(s);
  const i = m ? m[0].length : 0;
  return s.slice(0, i) + PREVIEW_CSP_META + s.slice(i);
}
// 打开一份 HTML（报告打印页、论文预览）。返回 {ok, mode, blocked?, error?}
async function openHtmlPage(html, filename, opts = {}) {
  html = withPreviewCsp(html);
  const printable = opts.print ? html.replace("</body>", `<script>${PRINT_SCRIPT}</script></body>`) : html;
  try {
    if (desktopShell() || (await desktopStatus()).shell) {
      const api = await desktopBridge("open_in_browser");
      if (api) {
        const r = await api.open_in_browser(printable, filename);
        if (r && r.ok) return { ok: true, mode: "dialog" };
      }
      const j = await post("/api/desktop/open_html", { html: printable, filename });
      if (j && j.ok) return { ok: true, mode: "desktop-server" };
      return { ok: false, mode: "desktop-server", error: (j && j.error) || "" };
    }
  } catch (e) {
    return { ok: false, mode: "desktop-server", error: (e && e.message) || String(e) };
  }
  const w = window.open("", "_blank");
  if (!w) return { ok: false, mode: "browser", blocked: true };
  w.document.open(); w.document.write(html); w.document.close();
  if (opts.print) setTimeout(() => { w.focus(); w.print(); }, 400);
  return { ok: true, mode: "browser" };
}
// 在应用里直接看预览（打不开浏览器时的最后一步）：iframe 不允许运行脚本，预览里的代码都不会执行
function showInlinePreview(html, title) {
  const old = document.getElementById("inlinePreview"); if (old) old.remove();
  const wrap = document.createElement("div"); wrap.id = "inlinePreview"; wrap.className = "inline-preview";
  wrap.setAttribute("role", "dialog"); wrap.setAttribute("aria-label", title || "预览");
  const bar = document.createElement("div"); bar.className = "inline-preview-bar";
  const h = document.createElement("strong"); h.textContent = title || "预览";
  const close = document.createElement("button"); close.type = "button"; close.textContent = typeof LANG !== "undefined" && LANG === "en" ? "Close" : "关闭";
  close.addEventListener("click", () => wrap.remove());
  bar.append(h, close);
  const fr = document.createElement("iframe"); fr.setAttribute("sandbox", ""); fr.srcdoc = html.replace(/<script[\s\S]*?<\/script>/gi, "");
  wrap.append(bar, fr); document.body.append(wrap);
}
(function () {
  if (typeof HTMLAnchorElement === "undefined") return;   // 不在浏览器里（例如用 node 跑的测试）
  async function saveFromAnchor(a) {
    try {
      const blob = await (await fetch(a.href || a.getAttribute("href"))).blob();
      await saveFile(blob, a.getAttribute("download") || "download");
    } catch (e) { showSaveNotice({ ok: false, error: (e && e.message) || String(e) }); }
  }
  const isDl = (a) => !!a && a.hasAttribute("download") && !a.hasAttribute("data-spc-native") && /^(blob:|data:)/.test(a.href || a.getAttribute("href") || "");
  HTMLAnchorElement.prototype.click = function () {
    // 桌面版：任何“<a download> + blob 链接”的下载都改走 saveFile（弹对话框或存进“下载”文件夹）
    if (isDl(this) && desktopShell()) { saveFromAnchor(this); return; }
    return _nativeAnchorClick.apply(this, arguments);
  };
  document.addEventListener("click", (ev) => {   // 用户直接点页面上的下载链接
    const a = ev.target && ev.target.closest ? ev.target.closest("a[download]") : null;
    if (isDl(a) && desktopShell()) { ev.preventDefault(); saveFromAnchor(a); }
  }, true);
})();

// ---------------------------------------------------------------- 通用小工具（各页共用）
const UI_EN = () => typeof LANG !== "undefined" && LANG === "en";
// 中英文各写一份、按当前界面语言取一份（动态拼出来的句子用它，对照表管不到）
function zhEn(zh, en) { return UI_EN() ? en : zh; }
// 结果行里控制图的界面名：英文界面用后端给的 display_en，没有时退回 display、内部名
function chartName(x) {
  if (!x) return "";
  if (typeof x === "string") return x;
  return (UI_EN() && x.display_en) || x.display || x.name || "";
}
// 后端成对给出的字段（xxx / xxx_en，或 xxx_zh / xxx_en）：按界面语言取一个
function pickLang(o, key) {
  if (!o) return "";
  if (UI_EN()) { const e = o[key + "_en"] ?? o[key.replace(/_zh$/, "") + "_en"]; if (e !== undefined && e !== null && e !== "") return e; }
  return o[key] ?? o[key + "_zh"] ?? "";
}
// 后端给的 {zh, en} 对象：按界面语言取一份（没有英文时退回中文）
function zhEnObj(o) { if (!o) return ""; if (typeof o === "string") return o; return UI_EN() ? (o.en ?? o.zh ?? "") : (o.zh ?? ""); }
