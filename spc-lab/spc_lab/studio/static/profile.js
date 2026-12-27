"use strict";
// “我的偏好”页：查看、修改、删除保存在本机的偏好（$SPC_LAB_HOME/profile.json）。第一屏只放常用参数、写作偏好和密码锁
// （密码锁由 account.js 画进 #lockHost），其余的都收在最下面的“更多”里。
// 另外做三件事：
// 1. 记录页面访问顺序（默认不记，用户在“更多”里打开后才记；攒够约 10 次或页面隐藏时一起发）；
// 2. 打开“偏移扫描 / 模拟 / 多图对比 / 优化设计”页时，用存下的常用参数预填还没被改过的输入框（不覆盖 dataset.touched 的）；
// 3. 在右侧“推荐下一步”下面加上“按你的习惯”几条（来自常用操作顺序）。
// 依赖 common.js（$、el、post、goPage、PAGE_TITLES），对外只提供 profileInit() 和 profileRecordEdit()。

const PF = { data: null, view: null, loaded: false, rec: false, queue: [], carry: null, prev: null, editing: {}, defaults: {}, at: null, msg: null };
const PF_PAGE_RE = /^[a-z][a-z0-9_]{0,23}$/;
const PF_BATCH = 10;
const PF_PREFILL_PAGES = ["sweep", "sim", "cmp", "opt"];
const pfEn = () => typeof LANG !== "undefined" && LANG === "en";
const pfL = (zh, en) => (pfEn() ? en : zh);
const pfTitle = (p) => (pfEn() && typeof PAGE_TITLES_EN !== "undefined" && PAGE_TITLES_EN[p]) || (typeof PAGE_TITLES !== "undefined" && PAGE_TITLES[p]) || p;

// ---------------------------------------------------------------- 和服务器打交道
async function pfLoad() {
  try {
    const v = await post("/api/profile/get", {});
    pfSetView(v);
  } catch (e) {
    PF.loaded = true;   // 读不到时不记录，也不预填
    PF.rec = false;
    pfMsg(e.message, true);
  }
  return PF.view;
}
function pfSetView(v, skip) {
  PF.view = v; PF.data = v.profile; PF.loaded = true; PF.rec = !!v.profile.recording;
  if (!PF.rec) { PF.queue = []; PF.carry = null; }
  pfRender(skip);
  pfNextHabits();
}
// opts.at：提示写在哪一段；opts.skip：保存后要清空、不留草稿的那一段或那几个输入框；opts.done：改完了哪一段的条目
async function pfCall(url, body, okText, opts = {}) {
  const at = opts.at || body.section || null;
  try {
    const v = await post(url, body);
    if (opts.done) delete PF.editing[opts.done];
    if (v && v.profile) pfSetView(v, opts.skip);
    if (okText) pfMsg(okText, false, at);
    return v;
  } catch (e) { pfMsg(e.message, true, at); return null; }
}
// 提示写在刚才操作的那一段里，不用滚回页顶去找
function pfMsg(text, err, at) {
  if (at) PF.at = at;
  PF.msg = [text || "", !!err];
  const host = $("pfSec-" + PF.at) || $("profileBox"); if (!host) return;
  const m = $("pfMsg") || el("div", { id: "pfMsg", role: "status" });
  m.className = "msg" + (err ? " err" : ""); m.textContent = text || "";
  const list = host.querySelector(".pflist");
  if (list) list.before(m); else host.append(m);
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
  } catch (e) { /* 没有存过或服务器不支持：保持页面原来的默认值 */ }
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
    txt.append(el("b", {}, pfTitle(x.page)), el("span", { class: "why" }, pfL(`以前 ${x.count} 次从这里去这一页`, `You went there from here ${x.count} times before`)));
    b.append(txt);
    b.onclick = () => goPage(x.page);
    list.append(b);
  });
}

// ---------------------------------------------------------------- 页面
const pfField = (label, input) => { const d = el("div"); d.append(el("label", { for: input.id }, label), input); return d; };
const pfInput = (id, attrs = {}) => el("input", { id, ...attrs });
const pfBtn = (text, cls, onclick) => { const b = el("button", { type: "button", class: cls }, text); b.onclick = onclick; return b; };
function pfShort(s, n = 160) { s = String(s || ""); return s.length > n ? s.slice(0, n) + "…" : s; }

// 一条条目：文字 + 编辑 / 删除；自动记下的注明一声，日期放在悬停提示里
function pfRow(section, it, text, onEdit) {
  const row = el("div", { class: "pfrow" }), t = el("div", { class: "pftext" });
  const span = el("span", { "data-noi18n": "" }, text);
  if (it.updated) span.title = it.updated;
  t.append(span);
  if (it.source === "自动记录的" && section !== "sequences") t.append(document.createTextNode(" "), el("small", {}, "自动记录的"));
  row.append(t);
  if (onEdit) row.append(pfBtn("编辑", "btn-small", onEdit));
  row.append(pfBtn("删除", "btn-small", () => {
    const mine = PF.editing[section] === it.id;
    pfCall("/api/profile/delete_item", { section, id: it.id }, pfL("已删除这一条", "Deleted"), mine ? { done: section, skip: section } : {});
  }));
  return row;
}
function pfList(section, items, text, onEdit) {
  const l = el("div", { class: "pflist" });
  items.forEach(it => l.append(pfRow(section, it, text(it), onEdit ? () => { PF.editing[section] = it.id; pfRender(section); } : null)));
  return l;
}
const pfNote = (text) => el("p", { class: "small pfnote" }, text);
// 第一屏的一段（上方一条细线，标题 + 一句说明）
function pfSection(id, title, note) {
  const p = el("div", { class: "panel", id: "pfSec-" + id, "data-nocollapse": "" });
  p.append(el("h2", {}, title));
  if (note) p.append(pfNote(note));
  return p;
}
// “更多”里的一段：小标题，不再套一层面板
function pfSub(id, title, note) {
  const p = el("div", { class: "pfsub", id: "pfSec-" + id });
  p.append(el("h3", {}, title));
  if (note) p.append(pfNote(note));
  return p;
}
const pfGrid = (cols, ...kids) => { const g = el("div", { class: "pfgrid" + (cols === 2 ? " two" : "") }); g.append(...kids); return g; };
function pfEditButtons(section, addText, onSave) {
  const acts = el("div", { class: "actions" });
  const editing = PF.editing[section];
  acts.append(pfBtn(editing ? "保存修改" : addText, "", onSave));
  if (editing) acts.append(pfBtn("取消修改", "", () => { delete PF.editing[section]; pfRender(section); }));
  return acts;
}

// 常用参数：表单里显示的就是存着的值；清空一格再保存就是删掉它
const PF_PARAM_INPUTS = { target_arl0_uni: ["pfUni"], target_arl0_multi: ["pfMulti"], tolerance: ["pfTol"], shift_grid: ["pfGStart", "pfGStop", "pfGStep"], replications: ["pfReps"], seed_habit: ["pfSeedMode"] };
function pfRenderParams(box) {
  const p = pfSection("params", "常用参数", "打开模拟、偏移扫描、多图对比和优化设计页时自动填好。空着的不填；清空一格再保存，就是删掉它。");
  const cur = {}; (PF.data.params || []).forEach(it => { cur[it.key] = it.value; });
  const g = cur.shift_grid || {}, sd = cur.seed_habit || {};
  const num = (id, v, attrs = {}) => pfInput(id, { type: "number", step: "any", value: v == null ? "" : v, ...attrs });
  const mode = el("select", { id: "pfSeedMode" });
  [["", "不设"], ["fixed", "固定种子"], ["random", "每次随机"]].forEach(([v, t]) => mode.append(el("option", { value: v }, t)));
  mode.value = sd.mode || "";
  mode.onchange = pfSeedToggle;
  const seed = pfField("固定的种子", num("pfSeed", sd.seed, { step: "1", placeholder: "20261212" }));
  seed.id = "pfSeedBox";
  p.append(pfGrid(3,
    pfField("目标 ARL₀（单变量）", num("pfUni", cur.target_arl0_uni, { placeholder: "370" })),
    pfField("目标 ARL₀（多元）", num("pfMulti", cur.target_arl0_multi, { placeholder: "200" })),
    pfField("ARL₀ 相对容差（%）", num("pfTol", cur.tolerance, { placeholder: "5" })),
    pfField("δ 起点", num("pfGStart", g.start, { placeholder: "0" })),
    pfField("δ 终点", num("pfGStop", g.stop, { placeholder: "3" })),
    pfField("δ 步长", num("pfGStep", g.step, { placeholder: "0.25" })),
    pfField("重复次数", num("pfReps", cur.replications, { placeholder: "2000", step: "1" })),
    pfField("随机种子", mode), seed));
  const acts = el("div", { class: "actions" });
  acts.append(pfBtn("保存常用参数", "primary", pfSaveParams), pfBtn("从“偏移扫描”页读取当前值", "", pfParamsFromSweep));
  p.append(acts);
  box.append(p);
}
// 只有选了“固定种子”才需要填种子
function pfSeedToggle() {
  const m = $("pfSeedMode"), b = $("pfSeedBox");
  if (m && b) b.classList.toggle("hidden", m.value !== "fixed");
}
function pfParamsFromSweep() {
  const pick = (from, to) => { if ($(from) && $(to) && $(from).value !== "") $(to).value = $(from).value; };
  const multi = $("dim") && +$("dim").value > 1;
  pick("swTarget", multi ? "pfMulti" : "pfUni"); pick("swTol", "pfTol");
  pick("swStart", "pfGStart"); pick("swStop", "pfGStop"); pick("swStep", "pfGStep");
  if ($("seed") && $("seed").value !== "") { $("pfSeedMode").value = "fixed"; $("pfSeed").value = $("seed").value; }
  pfSeedToggle();
  pfMsg(pfL("已从“偏移扫描”和“单条路径与 ARL”页读取，检查后点“保存常用参数”。", "Read from the sweep and simulation pages; check and click Save."), false, "params");
}
async function pfSaveParams() {
  const v = (id) => ($(id) ? $(id).value.trim() : ""), n = (id) => (v(id) === "" ? undefined : +v(id));
  const values = {};
  if (v("pfUni")) values.target_arl0_uni = +v("pfUni");
  if (v("pfMulti")) values.target_arl0_multi = +v("pfMulti");
  if (v("pfTol")) values.tolerance = +v("pfTol");
  if (v("pfGStart") || v("pfGStop") || v("pfGStep")) values.shift_grid = { start: n("pfGStart"), stop: n("pfGStop"), step: n("pfGStep") };
  if (v("pfReps")) values.replications = +v("pfReps");
  if (v("pfSeedMode")) values.seed_habit = { mode: v("pfSeedMode"), seed: v("pfSeedMode") === "fixed" ? n("pfSeed") : undefined };
  // 数字框里填了认不出的字时 value 是空的：不能当成“清空了”去删
  const badBox = Object.values(PF_PARAM_INPUTS).flat().concat(v("pfSeedMode") === "fixed" ? ["pfSeed"] : []).find(id => $(id) && $(id).validity && $(id).validity.badInput);
  if (badBox) { $(badBox).focus(); pfMsg(pfL("有一格填的不是数字，请改好再保存。", "One of the boxes is not a number; fix it and save again."), true, "params"); return; }
  const gone = (PF.data.params || []).filter(it => PF_PARAM_INPUTS[it.key] && !(it.key in values)), any = Object.keys(values).length > 0;
  if (!any && !gone.length) { pfMsg(pfL("没有填任何参数", "Nothing to save"), true, "params"); return; }
  PF.defaults = {};
  const ok = pfL("已保存常用参数", "Saved"), last = { skip: "params" };
  if (any && !await pfCall("/api/profile/save", { section: "params", values }, gone.length ? "" : ok, last)) return;
  for (let i = 0; i < gone.length; i++) {
    if (!await pfCall("/api/profile/delete_item", { section: "params", id: gone[i].id }, i === gone.length - 1 ? ok : "", last)) return;
  }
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
  const p = pfSub("scenarios", "场景", "给常用的过程和故障组合起个名字存下来。");
  const ed = (PF.data.scenarios || []).find(x => x.id === PF.editing.scenarios) || {};
  const title = pfInput("pfScTitle", { maxlength: "120", value: ed.title || "", placeholder: "例如：AR(1) φ=0.5，均值偏移" });
  const note = pfInput("pfScNote", { maxlength: "2000", value: ed.note || "" });
  const take = el("input", { id: "pfScTake", type: "checkbox" });
  const lab = el("label", { class: "check" }); lab.append(take, document.createTextNode(" 附带“单条路径与 ARL”页当前的过程和故障设置"));
  p.append(pfGrid(2, pfField("名称", title), pfField("说明", note)), lab);
  p.append(pfEditButtons("scenarios", "加入场景", () => {
    const item = { title: title.value, note: note.value };
    if (take.checked) {
      try {
        const b = typeof base === "function" ? base() : null, f = typeof faultBase === "function" ? faultBase() : null;
        if (b || f) item.settings = { process: b ? b.process : undefined, fault: f || undefined, seed: b ? b.seed : undefined };
      } catch (e) { /* 读不到模拟页设置就只存文字 */ }
    } else if (ed.settings) item.settings = ed.settings;
    pfCall("/api/profile/save", { section: "scenarios", item, id: ed.id }, pfL("已保存场景", "Saved"), { done: "scenarios", skip: "scenarios" });
  }));
  p.append(pfList("scenarios", PF.data.scenarios || [], it => it.title + (it.note ? pfL("：", ": ") + pfShort(it.note) : "")
    + (it.settings ? pfL("（", " (") + pfSettingsText(it.settings) + pfL("）", ")") : ""), true));
  box.append(p);
}

function pfRenderStats(box) {
  const mine = PF.data.custom_stats || [], linked = new Set(mine.map(x => x.method_id));
  const avail = (PF.view.custom_stats_available || []).filter(m => !linked.has(m.id));
  const p = pfSub("custom_stats", "自定义统计量", mine.length || avail.length ? "标出常用的，写上备注。" : "还没有。先到“方法设计”页保存一个。");
  if (avail.length) {
    const l = el("div", { class: "pfavail" });
    avail.forEach(m => {
      const row = el("div", { class: "pfrow" });
      row.append(el("div", { class: "pftext", "data-noi18n": "", title: m.id }, m.name || m.id),
        pfBtn("加入偏好", "btn-small", () => pfCall("/api/profile/save", { section: "custom_stats", item: { method_id: m.id, name: m.name || "" } }, pfL("已加入", "Added"))));
      l.append(row);
    });
    p.append(l);
  }
  const ed = mine.find(x => x.id === PF.editing.custom_stats);
  if (ed) {
    const note = el("textarea", { id: "pfStNote", rows: "2" }); note.value = ed.note || "";
    p.append(pfField(pfL(`备注：${ed.name || ed.method_id}`, `Note: ${ed.name || ed.method_id}`), note));
    p.append(pfEditButtons("custom_stats", "保存修改", () => pfCall("/api/profile/save", { section: "custom_stats", id: ed.id, item: { method_id: ed.method_id, name: ed.name, note: note.value } },
      pfL("已保存", "Saved"), { done: "custom_stats", skip: "custom_stats" })));
  }
  p.append(pfList("custom_stats", mine, it => (it.name || it.method_id) + (it.note ? pfL("：", ": ") + pfShort(it.note) : ""), true));
  box.append(p);
}

function pfRenderStyle(box) {
  const p = pfSection("style", "写作偏好", "用 AI 写解读和报告时，会一起发给你自己的 AI 接口（最多约 600 字）。不用 AI 就不发。");
  const items = PF.data.style || [];
  const ed = items.find(x => x.id === PF.editing.style) || {};
  const note = el("textarea", { id: "pfStyleNote", rows: "4", maxlength: "2000", placeholder: "例如：解读先写一句结论，再列依据；数字保留三位有效数字。" });
  const frm = pfInput("pfTermFrom", { maxlength: "120", placeholder: "例如：失控信号" });
  const to = pfInput("pfTermTo", { maxlength: "120", placeholder: "例如：报警" });
  if (ed.kind === "note") note.value = ed.text || "";
  if (ed.kind === "term") { frm.value = ed.from || ""; to.value = ed.to || ""; }
  const buttons = (kind, addText) => {
    const mine = ed.kind === kind, a = el("div", { class: "actions" });
    a.append(pfBtn(mine ? "保存修改" : addText, "", () => {
      const item = kind === "note" ? { kind, text: note.value } : { kind, from: frm.value, to: to.value };
      // 两栏各存各的：存这一栏时，另一栏没存的字留着
      pfCall("/api/profile/save", { section: "style", id: mine ? ed.id : undefined, item }, pfL("已保存", "Saved"),
        { done: mine ? "style" : null, skip: kind === "note" ? ["pfStyleNote"] : ["pfTermFrom", "pfTermTo"] });
    }));
    if (mine) a.append(pfBtn("取消修改", "", () => { delete PF.editing.style; pfRender("style"); }));
    return a;
  };
  const left = el("div"), right = el("div");
  left.append(pfField("写作风格说明", note), buttons("note", "加入风格说明"));
  right.append(pfField("术语：原来的说法", frm), pfField("我想用的说法", to), buttons("term", "加入术语替换"));
  p.append(pfGrid(2, left, right));
  p.append(pfList("style", items, it => (it.kind === "term" ? `${it.from} → ${it.to}` : pfShort(it.text, 240)), true));
  box.append(p);
}

function pfRenderEdits(box) {
  const p = pfSub("edits", "改过的解读", "把智能解读改成你的说法后，可以记在这里（最多 50 条）。");
  const ed = (PF.data.edits || []).find(x => x.id === PF.editing.edits) || {};
  const o = el("textarea", { id: "pfEdOrig", rows: "2", maxlength: "2000" }); o.value = ed.original || "";
  const n = el("textarea", { id: "pfEdNew", rows: "2", maxlength: "2000" }); n.value = ed.edited || "";
  const c = pfInput("pfEdCtx", { maxlength: "120", value: ed.context || "", placeholder: "例如：过程能力 / 偏移扫描" });
  p.append(pfGrid(2, pfField("原解读", o), pfField("改后的解读", n), pfField("用在哪里（可不填）", c)));
  p.append(pfEditButtons("edits", "加入", () => pfCall("/api/profile/save", { section: "edits", id: ed.id, item: { original: o.value, edited: n.value, context: c.value } },
    pfL("已保存", "Saved"), { done: "edits", skip: "edits" })));
  p.append(pfList("edits", (PF.data.edits || []).slice().reverse(), it => (it.context ? `[${it.context}] ` : "") + pfShort(it.original, 100) + "  →  " + pfShort(it.edited, 140), true));
  box.append(p);
}

function pfRenderSequences(box) {
  const p = pfSub("sequences", "页面顺序记录", "默认不记。打开后只记页面名，用来在“推荐下一步”里加上“按你的习惯”。");
  const lab = el("label", { class: "check" }), cb = el("input", { type: "checkbox", id: "pfRecording" }); cb.checked = PF.rec;
  cb.onchange = async () => {
    const on = cb.checked;
    const v = await pfCall("/api/profile/save", { recording: on }, on ? pfL("已打开自动记录", "Recording on") : pfL("已关闭自动记录，之后不再记录页面顺序", "Recording off"), { at: "sequences" });
    if (!v) cb.checked = !on;
  };
  lab.append(cb, document.createTextNode(" 自动记录我常用的页面顺序"));
  p.append(lab);
  const seq = (PF.data.sequences || []).slice().sort((a, b) => b.count - a.count);
  if (seq.length) {
    const det = el("details", { id: "pfSeqAll" }); det.open = !!PF.seqOpen;
    det.append(el("summary", { class: "small", "data-noi18n": "" }, pfL(`已记下的 ${seq.length} 条`, `${seq.length} recorded`)),
      pfList("sequences", seq, it => pfL(`${pfTitle(it.from)} → ${pfTitle(it.to)}（${it.count} 次）`, `${pfTitle(it.from)} → ${pfTitle(it.to)} (${it.count}×)`), null));
    p.append(det);
  }
  box.append(p);
}

function pfRenderTools(box) {
  const p = pfSub("tools", "导出、导入和清空");
  const acts = el("div", { class: "actions" }), at = { at: "tools" };
  const file = el("input", { type: "file", id: "pfImportFile", accept: ".json,application/json", class: "hidden" });
  const mode = el("select", { id: "pfImportMode", "aria-label": "导入方式" });
  [["merge", "导入时和现有的合并"], ["replace", "导入时替换现有的"]].forEach(([v, t]) => mode.append(el("option", { value: v }, t)));
  acts.append(pfBtn("导出偏好（JSON）", "", pfExport), pfBtn("导入偏好…", "", () => file.click()), mode,
              pfBtn("清空全部偏好", "", () => {
                if (!confirm(pfL("确定清空全部偏好？这一步不能撤销（可以先导出备份）。", "Clear all preferences? This cannot be undone (export a backup first)."))) return;
                PF.defaults = {};
                pfCall("/api/profile/clear", { confirm: true }, pfL("已清空我的偏好", "Preferences cleared"), at);
              }));
  file.onchange = async () => {
    const f = file.files && file.files[0]; file.value = "";
    if (!f) return;
    if (f.size > 512 * 1024) { pfMsg(pfL("文件太大，不像是偏好文件", "The file is too large to be a preferences file"), true, "tools"); return; }
    const text = await f.text();
    if (mode.value === "replace" && !confirm(pfL("用这个文件替换现有的偏好？", "Replace your current preferences with this file?"))) return;
    PF.defaults = {};
    pfCall("/api/profile/import", { text, mode: mode.value }, pfL("已导入", "Imported"), at);
  };
  p.append(acts, file, el("p", { class: "small pfnote pffile", "data-noi18n": "" }, pfL("文件位置：", "File: ") + (PF.view.file || "")));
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
    if (sv && sv.ok) pfMsg(pfL("已导出偏好", "Preferences exported") + (txt ? (pfL("。", ". ")) + txt : ""), false, "tools");
    else pfMsg(txt || pfL("文件没有存成。", "The file was not saved."), !(sv && sv.cancelled), "tools");
  } catch (e) { pfMsg(e.message, true, "tools"); }
}

// 填了还没保存的字：重画前记下，重画后放回去。skip 是刚保存或取消的那一段（段名）或那几个输入框（id 数组）
function pfInputs() {
  const out = [];
  ["profileBox", "profileMore"].forEach(h => { if ($(h)) $(h).querySelectorAll("input, select, textarea").forEach(n => { if (n.id && n.type !== "file" && n.id !== "pfRecording") out.push(n); }); });
  return out;
}
const pfVal = (n) => (n.type === "checkbox" ? n.checked : n.value);
function pfDrafts(skip) {
  const out = {};
  pfInputs().forEach(n => {
    if (Array.isArray(skip) ? skip.includes(n.id) : skip && n.closest("#pfSec-" + skip)) return;
    if (n._pf0 !== undefined && pfVal(n) !== n._pf0) out[n.id] = pfVal(n);
  });
  return out;
}
function pfRender(skip) {
  const box = $("profileBox"), more = $("profileMore");
  if (!box || !PF.data) return;
  const drafts = pfDrafts(skip), open = !!($("pfMore") && $("pfMore").open);
  PF.seqOpen = !!($("pfSeqAll") && $("pfSeqAll").open);
  box.innerHTML = "";
  pfRenderParams(box); pfRenderStyle(box);
  if (more) {
    more.innerHTML = "";
    const det = el("details", { id: "pfMore", class: "pfmore" }); det.open = open;
    const sum = el("summary"); sum.append(el("b", {}, "更多"), el("span", { class: "small" }, "场景、自定义统计量、改过的解读、页面顺序记录、导出和清空"));
    det.append(sum);
    pfRenderScenarios(det); pfRenderStats(det); pfRenderEdits(det); pfRenderSequences(det); pfRenderTools(det);
    more.append(det);
  }
  pfInputs().forEach(n => { n._pf0 = pfVal(n); if (n.id in drafts) { if (n.type === "checkbox") n.checked = drafts[n.id]; else n.value = drafts[n.id]; } });
  pfSeedToggle();
  if (PF.msg) pfMsg(PF.msg[0], PF.msg[1]);
}

// 其他页面可以调用：把“原解读 → 改后的解读”记进“我的偏好”（来源记为“自动记录的”）
function profileRecordEdit(original, edited, context) {
  if (!original || !edited || original === edited) return Promise.resolve(null);
  return post("/api/profile/save", { section: "edits", auto: true, item: { original, edited, context: context || "" } })
    .then(v => { if (v && v.profile) pfSetView(v); return v; }).catch(() => null);
}

function profileInit() {
  if (PF._inited) return;
  PF._inited = true;
  pfLoad().then(() => {
    // 偏好读回来之前打开的页面：现在补上预填
    const cur = document.querySelector("section.tab:not(.hidden)");
    if (cur) pfPrefill(cur.id.replace(/^tab-/, ""));
  });
}

if (typeof document !== "undefined" && typeof module === "undefined") {
  document.addEventListener("pageshown", (ev) => {
    const name = ev.detail && ev.detail.name;
    pfVisit(name);
    if (name === "profile" && PF.loaded) { pfMsg("", false); pfLoad(); }   // 回到这一页时刷新（可能刚记了新的顺序）
    if (PF.loaded) pfPrefill(name);
    setTimeout(pfNextHabits, 0);
  });
  document.addEventListener("input", pfWatchTouch, true);
  document.addEventListener("change", pfWatchTouch, true);
  // 变量个数改了：目标 ARL₀ 换成存下的单变量 / 多元值（sim.js、sweep.js 的处理先执行）
  document.addEventListener("change", (ev) => {
    if (ev.target && ev.target.id === "dim") ["sim", "sweep", "cmp"].forEach(p => { if (PF.defaults[p]) pfApplyDefaults(p); });
  });
  document.addEventListener("visibilitychange", () => { if (document.visibilityState === "hidden") pfFlush(true); });
  window.addEventListener("pagehide", () => pfFlush(true));
  document.addEventListener("langchange", () => { pfRender(); pfNextHabits(); });
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", profileInit);
  else profileInit();
}

if (typeof module !== "undefined") module.exports = { PF_PREFILL_PAGES, PF_PREFILL_IDS, PF_BATCH };
