"use strict";
// “研究档案”页：查看、修改、删除保存在本机的研究档案（$SPC_LAB_HOME/profile.json），整体清空、导出、导入。
// 另外做三件事：
// 1. 记录页面访问顺序（监听 pageshown，攒够约 10 次或页面隐藏时一起发；档案里的开关关掉就不记）；
// 2. 打开“偏移扫描 / 模拟 / 多图对比 / 优化设计”页时，用档案里的常用参数预填还没被改过的输入框（不覆盖 dataset.touched 的）；
// 3. 在右侧“推荐下一步”下面加上“按你的习惯”几条（来自常用操作顺序）。
// 依赖 common.js（$、el、post、goPage、PAGE_TITLES），对外只提供 profileInit() 和 profileRecordEdit()。

const PF = { data: null, view: null, loaded: false, rec: true, queue: [], carry: null, prev: null, editing: {}, defaults: {} };
const PF_PAGE_RE = /^[a-z][a-z0-9_]{0,23}$/;
const PF_BATCH = 10;
const PF_PREFILL_PAGES = ["sweep", "sim", "cmp", "opt"];
const PF_PARAM_LABELS = {
  target_arl0_uni: "目标 ARL₀（单变量）", target_arl0_multi: "目标 ARL₀（多元）", tolerance: "ARL₀ 容差 ±",
  shift_grid: "偏移网格 δ", replications: "重复次数", seed_habit: "随机种子习惯",
};
const pfEn = () => typeof LANG !== "undefined" && LANG === "en";
const pfL = (zh, en) => (pfEn() ? en : zh);
const pfTitle = (p) => (pfEn() && typeof PAGE_TITLES_EN !== "undefined" && PAGE_TITLES_EN[p]) || (typeof PAGE_TITLES !== "undefined" && PAGE_TITLES[p]) || p;

// ---------------------------------------------------------------- 和服务器打交道
async function pfLoad() {
  try {
    const v = await post("/api/profile/get", {});
    pfSetView(v);
  } catch (e) {
    PF.loaded = true;   // 读不到档案时不记录，也不预填
    PF.rec = false;
    pfMsg(e.message, true);
  }
  return PF.view;
}
function pfSetView(v) {
  PF.view = v; PF.data = v.profile; PF.loaded = true; PF.rec = !!v.profile.recording;
  if (!PF.rec) { PF.queue = []; PF.carry = null; }
  pfRender();
  pfNextHabits();
}
async function pfCall(url, body, okText) {
  try {
    const v = await post(url, body);
    if (v && v.profile) pfSetView(v);
    if (okText) pfMsg(okText, false);
    return v;
  } catch (e) { pfMsg(e.message, true); return null; }
}
function pfMsg(text, err) {
  const m = $("pfMsg"); if (!m) return;
  m.className = "msg" + (err ? " err" : ""); m.textContent = text || "";
}

// ---------------------------------------------------------------- 记录页面访问
function pfVisit(name) {
  if (!PF_PAGE_RE.test(name || "") || name === PF.prev) return;
  if (PF.loaded && !PF.rec) return;
  PF.prev = name;
  PF.queue.push(name);
  if (PF.queue.length > 200) PF.queue = PF.queue.slice(-200);
  if (PF.queue.length >= PF_BATCH) pfFlush(false);
}
function pfFlush(leaving) {
  if (!PF.loaded || !PF.rec) return;
  const visits = PF.carry ? [PF.carry, ...PF.queue] : PF.queue.slice();
  if (visits.length < 2) return;
  PF.carry = visits[visits.length - 1]; PF.queue = [];
  const body = JSON.stringify({ visits });
  if (leaving && typeof navigator !== "undefined" && navigator.sendBeacon) {
    try { if (navigator.sendBeacon("/api/profile/record_visit", new Blob([body], { type: "application/json" }))) return; } catch (e) { /* 改用 fetch */ }
  }
  fetch("/api/profile/record_visit", { method: "POST", headers: { "Content-Type": "application/json" }, body, keepalive: !!leaving })
    .then(r => r.json()).then(j => { if (j && j.next_pages && PF.view) { PF.view.next_pages = j.next_pages; pfNextHabits(); } })
    .catch(() => { /* 记不上就算了 */ });
}

// ---------------------------------------------------------------- 预填默认值
// 这些输入框一旦被用户改过（或被“打开项目”“运行示例”“选预设场景”设过值）就记为 touched，之后不再预填
const PF_PREFILL_IDS = ["swTarget", "swTol", "swStart", "swStop", "swStep", "swPrecision", "target", "deltas", "seed",
  "cmpDeltas", "cmpPrec", "cmpTarget", "optArl0", "optSeed"];
function pfWatchTouch(ev) {
  const t = ev.target;
  if (!t || !t.id) return;
  if (PF_PREFILL_IDS.includes(t.id)) t.dataset.touched = "1";
  if (t.id === "preset" && ev.isTrusted && $("deltas")) $("deltas").dataset.touched = "1";   // 选了预设场景：用预设的偏移量
}
function pfSetField(id, value) {
  const e = $(id);
  if (!e || e.dataset.touched || value === undefined || value === null) return false;
  if (e.tagName === "SELECT" && ![...e.options].some(o => o.value === String(value))) return false;
  if (String(e.value) === String(value)) return false;
  e.value = String(value);
  e.dataset.pfFilled = "1";
  return true;
}
function pfApplyDefaults(page) {
  const d = PF.defaults[page];
  if (!d || !d.has_defaults) return 0;
  let n = 0;
  Object.entries(d.fields || {}).forEach(([id, v]) => { if (pfSetField(id, v)) n++; });
  if (d.target) {
    const dim = +($("dim") ? $("dim").value : 1);
    const v = dim > 1 ? d.target.multi : d.target.uni;
    (d.target.ids || []).forEach(id => { if (v != null && pfSetField(id, v)) n++; });
  }
  return n;
}
async function pfPrefill(page) {
  if (!PF_PREFILL_PAGES.includes(page)) return;
  try {
    PF.defaults[page] = await post("/api/profile/defaults", { page });
    pfApplyDefaults(page);
  } catch (e) { /* 没有档案或服务器不支持：保持页面原来的默认值 */ }
}

// ---------------------------------------------------------------- “推荐下一步”里的“按你的习惯”
function pfNextHabits() {
  const list = $("nextList");
  if (!list || !PF.view || typeof NEXT_PAGE === "undefined") return;
  list.querySelectorAll(".pfhabit").forEach(n => n.remove());
  if (!PF.rec) return;
  const top = (PF.view.next_pages || {})[NEXT_PAGE] || [];
  const items = top.filter(x => x.count >= 2 && x.page !== NEXT_PAGE && $("tab-" + x.page));
  if (!items.length) return;
  const head = el("div", { class: "small pfhabit" }, "按你的习惯，下一步常去：");
  head.style.margin = "10px 0 4px";
  list.append(head);
  items.forEach(x => {
    const b = el("button", { class: "nextitem pfhabit", type: "button" });
    const txt = el("span", { class: "nexttext" });
    txt.append(el("b", {}, pfTitle(x.page)), el("span", { class: "why" }, pfL(`来自研究档案：以前 ${x.count} 次从这里去这一页`, `From your research profile: ${x.count} times before`)));
    b.append(txt);
    b.onclick = () => goPage(x.page);
    list.append(b);
  });
}

// ---------------------------------------------------------------- 页面
const pfField = (label, input) => { const d = el("div"); d.append(el("label", { for: input.id }, label), input); return d; };
const pfInput = (id, attrs = {}) => el("input", { id, ...attrs });
const pfBtn = (text, cls, onclick) => { const b = el("button", { type: "button", class: cls || "btn-small" }, text); b.onclick = onclick; return b; };
function pfPill(src) {
  const p = el("span", { class: "pill" }, src === "自动记录的" ? "自动记录的" : "我填写的");
  p.style.marginLeft = "6px";
  return p;
}
function pfFmtParam(it) {
  const v = it.value;
  if (it.key === "shift_grid") return `${v.start} → ${v.stop}，${pfL("步长", "step")} ${v.step}`;
  if (it.key === "seed_habit") return v.mode === "fixed" ? pfL(`固定为 ${v.seed}`, `fixed at ${v.seed}`) : pfL("每次随机", "random each time");
  return String(v);
}
function pfShort(s, n = 160) { s = String(s || ""); return s.length > n ? s.slice(0, n) + "…" : s; }

// 一条条目：文字 + 来源 + 编辑 / 删除
function pfRow(section, it, text, onEdit) {
  const row = el("div", { class: "pfrow" });
  row.style.cssText = "display:flex;align-items:flex-start;gap:8px;padding:6px 0;border-top:1px solid var(--line)";
  const t = el("div"); t.style.flex = "1";
  const span = el("span", { "data-noi18n": "" }, text);
  t.append(span, pfPill(it.source));
  if (it.updated) { const u = el("span", { class: "small", "data-noi18n": "" }, "  " + it.updated); t.append(u); }
  row.append(t);
  if (onEdit) row.append(pfBtn("编辑", "btn-small", onEdit));
  row.append(pfBtn("删除", "btn-small", () => pfCall("/api/profile/delete_item", { section, id: it.id }, pfL("已删除这一条", "Deleted"))));
  return row;
}
function pfSection(id, title, note) {
  const p = el("div", { class: "panel", id: "pfSec-" + id });
  p.append(el("h2", {}, title));
  if (note) p.append(el("p", { class: "small" }, note));
  return p;
}
function pfEditButtons(section, addText, onSave, onReset) {
  const acts = el("div", { class: "actions" });
  const editing = PF.editing[section];
  acts.append(pfBtn(editing ? "保存修改" : addText, "primary", onSave));
  if (editing) acts.append(pfBtn("取消修改", "", () => { delete PF.editing[section]; onReset(); pfRender(); }));
  return acts;
}

function pfRenderParams(box) {
  const p = pfSection("params", "常用参数", "填了的项目会在“偏移扫描”“模拟”“多图对比”“优化设计”页预填到还没改过的输入框里；空着的项目不保存。");
  const cur = {}; (PF.data.params || []).forEach(it => { cur[it.key] = it.value; });
  const g = cur.shift_grid || {}, sd = cur.seed_habit || {};
  const num = (id, v, attrs = {}) => pfInput(id, { type: "number", step: "any", value: v == null ? "" : v, ...attrs });
  const r1 = el("div", { class: "row" });
  r1.append(pfField("目标 ARL₀（单变量）", num("pfUni", cur.target_arl0_uni, { placeholder: "370" })),
            pfField("目标 ARL₀（多元）", num("pfMulti", cur.target_arl0_multi, { placeholder: "200" })),
            pfField("ARL₀ 相对容差（%）", num("pfTol", cur.tolerance, { placeholder: "5" })));
  const r2 = el("div", { class: "row" });
  r2.append(pfField("δ 起点", num("pfGStart", g.start, { placeholder: "0" })), pfField("δ 终点", num("pfGStop", g.stop, { placeholder: "3" })),
            pfField("步长", num("pfGStep", g.step, { placeholder: "0.25" })));
  const r3 = el("div", { class: "row" });
  const mode = el("select", { id: "pfSeedMode" });
  [["", "不记录"], ["fixed", "固定种子"], ["random", "每次随机"]].forEach(([v, t]) => mode.append(el("option", { value: v }, t)));
  mode.value = sd.mode || "";
  r3.append(pfField("重复次数", num("pfReps", cur.replications, { placeholder: "2000", step: "1" })), pfField("随机种子习惯", mode),
            pfField("固定的种子", num("pfSeed", sd.seed, { step: "1", placeholder: "20261212" })));
  p.append(r1, el("label", {}, "偏移网格（δ）"), r2, r3);
  const acts = el("div", { class: "actions" });
  acts.append(pfBtn("保存常用参数", "primary", pfSaveParams), pfBtn("从“偏移扫描”页读取当前值", "", pfParamsFromSweep));
  p.append(acts);
  (PF.data.params || []).forEach(it => p.append(pfRow("params", it, `${pfL(PF_PARAM_LABELS[it.key] || it.key, (PF_PARAM_LABELS[it.key] && tr(PF_PARAM_LABELS[it.key])) || it.key)}：${pfFmtParam(it)}`,
    () => { const f = { target_arl0_uni: "pfUni", target_arl0_multi: "pfMulti", tolerance: "pfTol", shift_grid: "pfGStart", replications: "pfReps", seed_habit: "pfSeedMode" }[it.key]; if ($(f)) $(f).focus(); })));
  box.append(p);
}
function pfParamsFromSweep() {
  const pick = (from, to) => { if ($(from) && $(to) && $(from).value !== "") $(to).value = $(from).value; };
  const multi = $("dim") && +$("dim").value > 1;
  pick("swTarget", multi ? "pfMulti" : "pfUni"); pick("swTol", "pfTol");
  pick("swStart", "pfGStart"); pick("swStop", "pfGStop"); pick("swStep", "pfGStep");
  if ($("seed") && $("seed").value !== "") { $("pfSeedMode").value = "fixed"; $("pfSeed").value = $("seed").value; }
  pfMsg(pfL("已从“偏移扫描”和“模拟”页读取，检查后点“保存常用参数”。", "Read from the sweep and simulation pages; check and click Save."), false);
}
function pfSaveParams() {
  const v = (id) => ($(id) ? $(id).value.trim() : "");
  const values = {};
  if (v("pfUni")) values.target_arl0_uni = +v("pfUni");
  if (v("pfMulti")) values.target_arl0_multi = +v("pfMulti");
  if (v("pfTol")) values.tolerance = +v("pfTol");
  if (v("pfGStart") || v("pfGStop") || v("pfGStep")) values.shift_grid = { start: +v("pfGStart"), stop: +v("pfGStop"), step: +v("pfGStep") };
  if (v("pfReps")) values.replications = +v("pfReps");
  if (v("pfSeedMode")) values.seed_habit = { mode: v("pfSeedMode"), seed: v("pfSeed") === "" ? undefined : +v("pfSeed") };
  if (!Object.keys(values).length) { pfMsg(pfL("没有填任何参数", "Nothing to save"), true); return; }
  PF.defaults = {};
  pfCall("/api/profile/save", { section: "params", values }, pfL("已保存常用参数", "Saved"));
}

// 场景里存的过程和故障写成一句话，不把 JSON 原文露给用户
function pfSettingsText(s) {
  const p = s.process || {}, f = s.fault || {}, out = [];
  const noise = { t: pfL(`t 分布噪声（自由度 ${p.df}）`, `t noise (${p.df} df)`), gamma: pfL(`伽马噪声（形状 ${p.gamma_shape}）`, `gamma noise (shape ${p.gamma_shape})`), lognormal: pfL(`对数正态噪声（σ=${p.lognorm_sigma}）`, `lognormal noise (σ=${p.lognorm_sigma})`) }[p.noise];
  if (s.process) out.push((p.dim > 1 ? pfL(`${p.dim} 个变量`, `${p.dim} variables`) : pfL("单变量", "one variable")) + pfL("，", ", ") + (p.model === "ar1" ? `AR(1) φ=${p.phi}` : pfL("独立", "independent")) + (noise ? pfL("，", ", ") + noise : ""));
  if (f.type) out.push((typeof faultLabel === "function" ? faultLabel(f.type) : f.type) + (f.type !== "none" && f.delta !== undefined && f.delta !== null && f.delta !== "" ? ` δ=${f.delta}` : "") + (f.type !== "none" && f.tau ? pfL(`，从第 ${f.tau} 点开始`, `, from point ${f.tau}`) : ""));
  if (s.seed !== undefined && s.seed !== null) out.push(pfL("种子 ", "seed ") + s.seed);
  return out.join(pfL("；", "; "));
}
function pfRenderScenarios(box) {
  const p = pfSection("scenarios", "常用故障场景和过程设定", "给常用的过程和故障组合起个名字；勾选后会一起存下“模拟”页当前的过程和故障设置。");
  const ed = (PF.data.scenarios || []).find(x => x.id === PF.editing.scenarios) || {};
  const title = pfInput("pfScTitle", { maxlength: "120", value: ed.title || "", placeholder: "例如：AR(1) φ=0.5，均值偏移" });
  const note = el("textarea", { id: "pfScNote", rows: "2", maxlength: "2000" }); note.value = ed.note || "";
  const take = el("input", { id: "pfScTake", type: "checkbox" });
  const lab = el("label", { class: "check" }); lab.append(take, document.createTextNode(" 附带“模拟”页当前的过程和故障设置"));
  p.append(pfField("名称", title), pfField("说明", note), lab);
  const reset = () => { title.value = ""; note.value = ""; take.checked = false; };
  p.append(pfEditButtons("scenarios", "加入场景", () => {
    const item = { title: title.value, note: note.value };
    if (take.checked) {
      try {
        const b = typeof base === "function" ? base() : null, f = typeof faultBase === "function" ? faultBase() : null;
        if (b || f) item.settings = { process: b ? b.process : undefined, fault: f || undefined, seed: b ? b.seed : undefined };
      } catch (e) { /* 读不到模拟页设置就只存文字 */ }
    } else if (ed.settings) item.settings = ed.settings;
    const id = PF.editing.scenarios; delete PF.editing.scenarios;
    pfCall("/api/profile/save", { section: "scenarios", item, id }, pfL("已保存场景", "Saved"));
  }, reset));
  (PF.data.scenarios || []).forEach(it => {
    const extra = it.settings ? pfL("（", " (") + pfSettingsText(it.settings) + pfL("）", ")") : "";
    p.append(pfRow("scenarios", it, it.title + (it.note ? "：" + pfShort(it.note) : "") + extra, () => { PF.editing.scenarios = it.id; pfRender(); }));
  });
  box.append(p);
}

function pfRenderStats(box) {
  const p = pfSection("custom_stats", "自定义统计量", "“方法设计”页保存的统计量已经自动加入控制图库；在这里把常用的标出来并写备注，方便以后作为对比基准。");
  const linked = new Set((PF.data.custom_stats || []).map(x => x.method_id));
  const avail = PF.view.custom_stats_available || [];
  if (!avail.length) p.append(el("p", { class: "small" }, "还没有保存过自定义统计量：到“方法设计”页定义并保存。"));
  avail.forEach(m => {
    const row = el("div"); row.style.cssText = "display:flex;gap:8px;align-items:center;padding:3px 0";
    row.append(el("span", { "data-noi18n": "" }, `${m.name || m.id}（${m.id}）`));
    if (linked.has(m.id)) row.append(el("span", { class: "small" }, "已在档案里"));
    else row.append(pfBtn("加入档案", "btn-small", () => pfCall("/api/profile/save", { section: "custom_stats", item: { method_id: m.id, name: m.name || "" } }, pfL("已加入", "Added"))));
    p.append(row);
  });
  const ed = (PF.data.custom_stats || []).find(x => x.id === PF.editing.custom_stats);
  if (ed) {
    const note = el("textarea", { id: "pfStNote", rows: "2" }); note.value = ed.note || "";
    p.append(pfField(pfL(`备注：${ed.name || ed.method_id}`, `Note: ${ed.name || ed.method_id}`), note));
    p.append(pfEditButtons("custom_stats", "保存修改", () => {
      delete PF.editing.custom_stats;
      pfCall("/api/profile/save", { section: "custom_stats", id: ed.id, item: { method_id: ed.method_id, name: ed.name, note: note.value } }, pfL("已保存", "Saved"));
    }, () => {}));
  }
  (PF.data.custom_stats || []).forEach(it => p.append(pfRow("custom_stats", it, `${it.name || it.method_id}（${it.method_id}）` + (it.note ? "：" + pfShort(it.note) : ""),
    () => { PF.editing.custom_stats = it.id; pfRender(); })));
  box.append(p);
}

function pfRenderStyle(box) {
  const p = pfSection("style", "写作风格与术语偏好", "写解读和报告时的习惯，例如“先结论后依据”“用‘报警’不用‘失控信号’”。使用 AI 助手对话、问 AI、AI 解读或 AI 润色报告时，这些偏好（最多约 600 字）会附在发给你自己 AI 接口的请求里；不用 AI 就不会发出。");
  const items = PF.data.style || [];
  const ed = items.find(x => x.id === PF.editing.style) || {};
  const note = el("textarea", { id: "pfStyleNote", rows: "2", maxlength: "2000", placeholder: "例如：解读先写一句结论，再列依据；数字保留三位有效数字。" });
  const frm = pfInput("pfTermFrom", { maxlength: "120", placeholder: "原来的说法，例如：失控信号" });
  const to = pfInput("pfTermTo", { maxlength: "120", placeholder: "我想用的说法，例如：报警" });
  if (ed.kind === "note") note.value = ed.text || "";
  if (ed.kind === "term") { frm.value = ed.from || ""; to.value = ed.to || ""; }
  const save = (kind) => {
    const id = ed.kind === kind ? PF.editing.style : undefined;
    delete PF.editing.style;
    const item = kind === "note" ? { kind, text: note.value } : { kind, from: frm.value, to: to.value };
    pfCall("/api/profile/save", { section: "style", id, item }, pfL("已保存", "Saved"));
  };
  const cancel = () => { delete PF.editing.style; pfRender(); };
  const a1 = el("div", { class: "actions" });
  a1.append(pfBtn(ed.kind === "note" ? "保存修改" : "加入风格说明", "primary", () => save("note")));
  if (ed.kind === "note") a1.append(pfBtn("取消修改", "", cancel));
  p.append(pfField("写作风格说明", note), a1);
  const r = el("div", { class: "row" }); r.append(pfField("术语：原来的说法", frm), pfField("我想用的说法", to));
  const a2 = el("div", { class: "actions" });
  a2.append(pfBtn(ed.kind === "term" ? "保存修改" : "加入术语替换", "primary", () => save("term")));
  if (ed.kind === "term") a2.append(pfBtn("取消修改", "", cancel));
  p.append(r, a2);
  items.forEach(it => p.append(pfRow("style", it, it.kind === "term" ? `${it.from} → ${it.to}` : pfShort(it.text, 240),
    () => { PF.editing.style = it.id; pfRender(); })));
  box.append(p);
}

function pfRenderEdits(box) {
  const p = pfSection("edits", "我改过的解读", "把智能解读改成你的说法后记在这里（最多 50 条，满了会去掉最早的），以后写解读时可以参照你的改法。");
  const ed = (PF.data.edits || []).find(x => x.id === PF.editing.edits) || {};
  const o = el("textarea", { id: "pfEdOrig", rows: "2", maxlength: "2000", placeholder: "原来的解读" }); o.value = ed.original || "";
  const n = el("textarea", { id: "pfEdNew", rows: "2", maxlength: "2000", placeholder: "我改成的解读" }); n.value = ed.edited || "";
  const c = pfInput("pfEdCtx", { maxlength: "120", value: ed.context || "", placeholder: "例如：过程能力 / 偏移扫描" });
  p.append(pfField("原解读", o), pfField("改后的解读", n), pfField("用在哪里（可不填）", c));
  p.append(pfEditButtons("edits", "加入", () => {
    const id = PF.editing.edits; delete PF.editing.edits;
    pfCall("/api/profile/save", { section: "edits", id, item: { original: o.value, edited: n.value, context: c.value } }, pfL("已保存", "Saved"));
  }, () => {}));
  (PF.data.edits || []).slice().reverse().forEach(it => p.append(pfRow("edits", it,
    (it.context ? `[${it.context}] ` : "") + pfShort(it.original, 100) + "  →  " + pfShort(it.edited, 140), () => { PF.editing.edits = it.id; pfRender(); })));
  box.append(p);
}

function pfRenderSequences(box) {
  const p = pfSection("sequences", "常用操作顺序", "自动记录你从哪一页去哪一页，用来在“推荐下一步”里加上“按你的习惯”。只记页面名，不记数据和结果。");
  const np = PF.view.next_pages || {};
  const pages = Object.keys(np);
  if (!pages.length) p.append(el("p", { class: "small" }, PF.rec ? "还没有记录：多用几次就会出现。" : "自动记录已关闭。"));
  else {
    const t = el("table");
    t.style.cssText = "border-collapse:collapse;font-size:13px;margin:4px 0 8px";
    const hr = el("tr"); hr.append(el("th", {}, "从这一页"), el("th", {}, "最常去的下一页（次数）")); t.append(hr);
    pages.forEach(pg => {
      const tr_ = el("tr");
      tr_.append(el("td", { "data-noi18n": "" }, pfTitle(pg)), el("td", { "data-noi18n": "" }, np[pg].map(x => zhEn(`${pfTitle(x.page)}（${x.count}）`, `${pfTitle(x.page)} (${x.count})`)).join(zhEn("、", ", "))));
      t.append(tr_);
    });
    t.querySelectorAll("th,td").forEach(c => { c.style.textAlign = "left"; c.style.whiteSpace = "normal"; });
    p.append(t);
  }
  const det = el("details");
  det.append(el("summary", { class: "small" }, "逐条查看和删除"));
  (PF.data.sequences || []).slice().sort((a, b) => b.count - a.count)
    .forEach(it => det.append(pfRow("sequences", it, zhEn(`${pfTitle(it.from)} → ${pfTitle(it.to)}（${it.count}）`, `${pfTitle(it.from)} → ${pfTitle(it.to)} (${it.count})`), null)));
  p.append(det);
  box.append(p);
}

function pfRenderTools(box) {
  const p = pfSection("tools", "导出、导入和清空");
  const acts = el("div", { class: "actions" });
  const file = el("input", { type: "file", id: "pfImportFile", accept: ".json,application/json", class: "hidden" });
  const mode = el("select", { id: "pfImportMode" });
  [["merge", "导入时与现有档案合并"], ["replace", "导入时替换现有档案"]].forEach(([v, t]) => mode.append(el("option", { value: v }, t)));
  acts.append(pfBtn("导出档案（JSON）", "", pfExport), pfBtn("导入档案…", "", () => file.click()), mode,
              pfBtn("清空整个档案", "", () => {
                if (!confirm(pfL("确定清空整个研究档案？这一步不能撤销（可以先导出备份）。", "Clear the whole research profile? This cannot be undone (export a backup first)."))) return;
                PF.defaults = {};
                pfCall("/api/profile/clear", { confirm: true }, pfL("已清空研究档案", "Research profile cleared"));
              }));
  file.onchange = async () => {
    const f = file.files && file.files[0]; file.value = "";
    if (!f) return;
    if (f.size > 512 * 1024) { pfMsg(pfL("文件太大，不像是研究档案", "File too large for a research profile"), true); return; }
    const text = await f.text();
    if (mode.value === "replace" && !confirm(pfL("用这个文件替换现有档案？", "Replace the current profile with this file?"))) return;
    PF.defaults = {};
    pfCall("/api/profile/import", { text, mode: mode.value }, pfL("已导入", "Imported"));
  };
  p.append(acts, file);
  box.append(p);
}
async function pfExport() {
  try {
    const r = await post("/api/profile/export", {});
    const blob = new Blob([r.text], { type: "application/json" }), name = r.filename || "spc-research-profile.json";
    // 等保存结果出来再写提示：取消了或没存成照实说，不写“已导出”
    let sv;
    if (typeof saveFile === "function") sv = await saveFile(blob, name, { notice: false });
    else {
      const url = URL.createObjectURL(blob), a = el("a", { href: url, download: name });
      document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(url), 2000);
      sv = { ok: true, mode: "browser", name };
    }
    const txt = typeof saveResultText === "function" ? saveResultText(sv) : "";
    if (sv && sv.ok) pfMsg(pfL("已导出研究档案", "Research profile exported") + (txt ? (pfL("。", ". ")) + txt : ""), false);
    else pfMsg(txt || pfL("文件没有存成。", "The file was not saved."), !(sv && sv.cancelled));
  } catch (e) { pfMsg(e.message, true); }
}

function pfRender() {
  const box = $("profileBox");
  if (!box || !PF.data) return;
  const keepMsg = $("pfMsg") ? [$("pfMsg").className, $("pfMsg").textContent] : null;
  box.innerHTML = "";
  const top = el("div", { class: "panel" });
  top.append(el("p", {}, "控制台不训练模型，而是把你常用的做法记在这台电脑上的一个文件里，用来预填默认值和给出“推荐下一步”。每一条都能查看、修改、删除，也可以整体清空、导出或导入。"));
  const lab = el("label", { class: "check" });
  const cb = el("input", { type: "checkbox", id: "pfRecording" }); cb.checked = PF.rec;
  cb.onchange = () => pfCall("/api/profile/save", { recording: cb.checked }, cb.checked ? pfL("已打开自动记录", "Recording on") : pfL("已关闭自动记录，之后不再记录页面顺序", "Recording off"));
  lab.append(cb, document.createTextNode(" 自动记录我常用的页面顺序"));
  lab.style.fontWeight = "600";
  const st = el("span", { class: "pill", id: "pfRecState" }, PF.rec ? "记录中" : "已关闭");
  st.style.marginLeft = "8px";
  lab.append(st);
  top.append(lab);
  const f = el("p", { class: "small", "data-noi18n": "" }, pfL("文件位置：", "File: ") + (PF.view.file || ""));
  top.append(f, el("div", { id: "pfMsg", class: "msg" }));
  box.append(top);
  pfRenderParams(box); pfRenderScenarios(box); pfRenderStats(box); pfRenderStyle(box); pfRenderEdits(box); pfRenderSequences(box); pfRenderTools(box);
  if (typeof PagePlates !== "undefined") PagePlates.profile(box, PF.data, PF.view.next_pages, PF.view.titles || {});
  if (keepMsg) { $("pfMsg").className = keepMsg[0]; $("pfMsg").textContent = keepMsg[1]; }
}

// 其他页面可以调用：把“原解读 → 改后的解读”记进档案（来源记为“自动记录的”）
function profileRecordEdit(original, edited, context) {
  if (!original || !edited || original === edited) return Promise.resolve(null);
  return post("/api/profile/save", { section: "edits", auto: true, item: { original, edited, context: context || "" } })
    .then(v => { if (v && v.profile) pfSetView(v); return v; }).catch(() => null);
}

function profileInit() {
  if (PF._inited) return;
  PF._inited = true;
  pfLoad().then(() => {
    // 档案读回来之前打开的页面：现在补上预填
    const cur = document.querySelector("section.tab:not(.hidden)");
    if (cur) pfPrefill(cur.id.replace(/^tab-/, ""));
  });
}

if (typeof document !== "undefined" && typeof module === "undefined") {
  document.addEventListener("pageshown", (ev) => {
    const name = ev.detail && ev.detail.name;
    pfVisit(name);
    if (name === "profile" && PF.loaded) pfLoad();   // 回到档案页时刷新（可能刚记了新的顺序）
    if (PF.loaded) pfPrefill(name);
    setTimeout(pfNextHabits, 0);
  });
  document.addEventListener("input", pfWatchTouch, true);
  document.addEventListener("change", pfWatchTouch, true);
  // 变量个数改了：目标 ARL₀ 换成档案里对应的单变量 / 多元值（sim.js、sweep.js 的处理先执行）
  document.addEventListener("change", (ev) => {
    if (ev.target && ev.target.id === "dim") ["sim", "sweep", "cmp"].forEach(p => { if (PF.defaults[p]) pfApplyDefaults(p); });
  });
  document.addEventListener("visibilitychange", () => { if (document.visibilityState === "hidden") pfFlush(true); });
  window.addEventListener("pagehide", () => pfFlush(true));
  document.addEventListener("langchange", () => { pfRender(); pfNextHabits(); });
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", profileInit);
  else profileInit();
}

if (typeof module !== "undefined") module.exports = { PF_PREFILL_PAGES, PF_PREFILL_IDS, PF_PARAM_LABELS, PF_BATCH };
