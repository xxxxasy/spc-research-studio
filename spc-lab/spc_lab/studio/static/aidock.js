"use strict";
// 每页的“问 AI”：右下角按钮打开一个小对话框，提问时自动带上这一页最近一次计算的设置、规则解读和结果摘要。
// 和“AI 助手”页共用同一段对话（同一个后端会话），所以在这里问过的内容，到 AI 助手页也接得上。

const LAST_RESULTS = {};   // 接口地址 -> 最近一次结果（已精简）
const DOCK_RESULT_RE = /^\/api\/(path|arl|stats\/|compare|diagram$|optimize$)/;
const DOCK_GENERIC = ["解释一下这个结果", "下一步我该做什么？", "这个结果写进论文时要注意什么？"];
const DOCK_PAGES = {
  home: { apis: [], chips: ["这个控制台能帮我做哪些研究？", "研究可解释 SPC，应该从哪一页开始？"], generic: false },
  data: { apis: [], chips: ["现在有哪些数据集？各适合做什么分析？"], generic: false },
  help: { apis: [], chips: ["我是第一次用，应该按什么顺序学？", "我的研究是可解释 SPC，哪几个教程最相关？"], generic: false },
  sim: { apis: ["/api/arl", "/api/path"], chips: ["哪种控制图对小偏移更敏感？差异超过蒙特卡洛误差了吗？", "为什么要先把各图校准到相同的 ARL₀？"] },
  cc: { apis: ["/api/stats/chart"], chips: ["这些判异点可能是什么原因？", "控制限是怎么算出来的？"] },
  analysis: { apis: ["/api/stats/normality", "/api/stats/capability", "/api/stats/test"], chips: ["数据不正态时过程能力该怎么算？"] },
  cmp: { apis: ["/api/compare"], chips: ["哪种图综合表现最好？差异可靠吗？"] },
  forecast: { apis: ["/api/stats/forecast"], chips: ["这个模型拟合得好吗？要不要换一个模型？"] },
  opt: { apis: ["/api/optimize"], chips: ["几种算法的结果为什么不一样？该信哪个？"] },
  msa: { apis: ["/api/stats/t2", "/api/stats/gage", "/api/stats/glm"], chips: ["哪个变量对超限贡献最大？", "这个测量系统可以接受吗？"] },
  alarm: { apis: ["/api/stats/alarm"], chips: ["这次报警最可能的原因是什么？", "阶跃变化和缓慢漂移是怎么区分的？"] },
  diagram: { apis: ["/api/diagram"], chips: ["我的技术路线图还应该包括哪些步骤？"] },
  flow: { apis: [], chips: ["这个流程的各步结论合在一起说明了什么？"] },
  report: { apis: [], chips: ["报告里各项结论有没有互相矛盾的地方？", "摘要应该怎么写？"], generic: false },
  notebook: { apis: [], chips: ["一个规范的 SPC 模拟研究方案应包括哪些部分？", "冻结研究规格前最容易漏掉什么？"], generic: false },
};
let DOCK_PAGE = "home", DOCK_BUSY = false;

const RESULTS_BY_PAGE = {};   // 页面 -> 接口地址 -> 这一页最近一次结果（每页“问 AI”只带本页算出的结果，不带别页同一接口的）
function recordResult(url, result) {
  if (!DOCK_RESULT_RE.test(url) || !result || typeof result !== "object") return;
  // post() 先登记请求（report.js 的 recordCall 记下发起页面）再登记结果，所以这里取同一次调用的页面
  const call = typeof LAST_CALLS !== "undefined" ? LAST_CALLS[url] : null;
  const page = (call && call.page) || "";
  try {
    const rec = { result: slimForAi(result), time: new Date().toISOString(), page };
    LAST_RESULTS[url] = rec;
    if (page) (RESULTS_BY_PAGE[page] = RESULTS_BY_PAGE[page] || {})[url] = rec;
  } catch (e) { /* 忽略 */ }
}

// 这一页最近一次计算：设置、规则解读（中文）和结果摘要
function dockContext(page) {
  const cfg = DOCK_PAGES[page] || { apis: [] };
  const title = PAGE_TITLES[page] || page;
  const ctx = { page, page_title: title };
  if (page === "flow" && typeof FLOW_LAST === "function") {
    const f = FLOW_LAST();
    if (f) { ctx.summary = f; return ctx; }
  }
  if (page === "report" && typeof REPORT !== "undefined") {
    ctx.summary = { title: REPORT.title, items: REPORT.items.map(it => {
      const ins = (it.blocks || []).find(b => b.type === "insight");
      return { title: it.title, headline: ins ? ins.headline : "", note: it.note };
    }).slice(0, 40), body: (REPORT.body || "").slice(0, 3000) };
    return ctx;
  }
  // 只用这一页发起的调用；旧项目文件恢复的记录没有页面，照旧按接口取
  const pc = (typeof CALLS_BY_PAGE !== "undefined" && CALLS_BY_PAGE[page]) || {}, pr = RESULTS_BY_PAGE[page] || {};
  const pick = (map, all, a) => map[a] || (all[a] && !all[a].page ? all[a] : undefined);
  const calls = cfg.apis.map(a => ({ a, c: pick(pc, LAST_CALLS, a), r: pick(pr, LAST_RESULTS, a) })).filter(x => x.c || x.r)
    .sort((x, y) => ((x.c || x.r).time < (y.c || y.r).time ? 1 : -1));
  const last = calls[0];
  if (!last) return ctx;
  ctx.request = last.c ? { api: last.a, ...last.c.request } : { api: last.a };
  if (last.r) {
    const res = { ...last.r.result };
    const it = res.interpretation;
    delete res.interpretation;
    if (it && it.zh) ctx.interpretation = { level: it.level, ...((UI_EN() && it.en) || it.zh) };
    ctx.summary = res;
  }
  return ctx;
}

function dockBubble(cls, text) {
  const log = $("dockLog");
  const empty = $("dockEmpty"); if (empty) empty.remove();
  const b = el("div", { class: "bubble " + cls }, text);
  log.append(b); log.scrollTop = log.scrollHeight;
  return b;
}

function dockChips() {
  const box = $("dockChips"); box.innerHTML = "";
  const cfg = DOCK_PAGES[DOCK_PAGE] || {};
  const list = [...(cfg.chips || []), ...(cfg.generic === false ? [] : DOCK_GENERIC)];
  list.forEach(q => {
    const b = el("button", { class: "btn-small" }, tr(q));
    b.onclick = () => { $("dockInput").value = tr(q); dockSend(); };
    box.append(b);
  });
  const ctx = dockContext(DOCK_PAGE);
  $("dockCtx").textContent = ctx.summary || ctx.request
    ? tr("提问时会附上这一页最近一次计算的设置和结果摘要。")
    : tr("这一页还没有计算结果，AI 只能回答一般性问题，或自己调用控制台功能去算。");
}

// 能不能发：看后端的 ready（本机 LM Studio、Ollama 等不需要密钥，key_required = false），不是只看有没有密钥（g1-01）
function dockNotReady(st) {
  if (!st) return "";
  const ready = st.ready !== undefined ? st.ready : (st.has_key || st.key_required === false);
  if (ready) return "";
  if (st.blocked) return tr(st.blocked);
  // 新句子不进 i18n.js（界面线程在改），英文在这里直接给
  const en = typeof LANG !== "undefined" && LANG === "en";
  const EN = { "API 密钥": "API key", "模型名": "model name", "部署名": "deployment name", "接口地址": "endpoint URL" };
  const miss = (st.missing || []).map(m => (en ? EN[m] || tr(m) : m));
  if (!miss.length) return tr("请先在“AI 助手”页填写服务、模型名和 API 密钥。");
  return en ? `Fill in the following on the AI assistant page first: ${miss.join(", ")}.` : `请先在“AI 助手”页填写：${miss.join("、")}。`;
}

async function dockSend() {
  const input = $("dockInput"), btn = $("dockSend"), msg = $("dockMsg");
  const text = input.value.trim();
  if (!text || DOCK_BUSY) return;
  const why = dockNotReady(typeof AI_STATUS !== "undefined" ? AI_STATUS : null);
  if (why) { msg.className = "msg err"; msg.textContent = why; return; }
  DOCK_BUSY = true; btn.disabled = true; msg.className = "msg"; msg.textContent = "";
  const pageTitle = PAGE_TITLES[DOCK_PAGE] || DOCK_PAGE;
  dockBubble("user", text);
  if (typeof addBubble === "function") addBubble("user", `［${tr(pageTitle)}］${text}`);
  input.value = "";
  const pending = dockBubble("ai", tr("正在思考和计算…"));
  if (typeof aiStopShow === "function") aiStopShow($("dockStop"), true);
  try {
    const r = await post("/api/ai/chat", { message: text, context: dockContext(DOCK_PAGE), drive: true });
    const reply = r.stopped && typeof aiStoppedText === "function" ? aiStoppedText(r) : r.reply;
    pending.textContent = reply;
    if (r.stopped && !input.value) input.value = text;
    if (r.note) pending.append(el("div", { class: "note" }, r.note));
    if (r.steps && r.steps.length && typeof renderSteps === "function") pending.append(renderSteps(r.steps));
    if (r.usage && typeof aiTurnUsage === "function") pending.append(aiTurnUsage(r.usage));
    aiDeleteShow(r.pending_deletes, pending);   // AI 提出的删除请求：确认框只弹在提问的这一边
    if (r.datasets && typeof setDatasets === "function") setDatasets(r.datasets);
    if (typeof AI_STATUS !== "undefined" && AI_STATUS) AI_STATUS.history = r.history;
    if (typeof addBubble === "function") {
      const mirror = addBubble("ai", reply);
      if (r.note) mirror.append(el("div", { class: "note" }, r.note));
      if (r.steps && r.steps.length && typeof renderSteps === "function") mirror.append(renderSteps(r.steps));
      if (r.usage && typeof aiTurnUsage === "function") mirror.append(aiTurnUsage(r.usage));
    }
  } catch (e) {
    pending.className = "bubble ai err"; pending.textContent = e.message;
    if (!input.value) input.value = text;
  } finally {
    DOCK_BUSY = false; btn.disabled = false;
    if (typeof aiStopShow === "function") aiStopShow($("dockStop"), false);
  }
}

// ---------------------------------------------------------------- AI 提出的删除请求 → 确认框
// AI 只能“提出”删除（工具 request_delete_datasets 只登记、不删）。对话回答里的 pending_deletes 在这里弹出确认框；
// 只有用户点“确认删除”，网页才调 /api/ai/delete_confirm（这个接口不在 AI 工具里，请求编号一次有效、限时、和本次对话绑定）。
// 模型的回复文字、聊天里的话、数据集名称里的字都不会触发删除：这里只认按钮。
const AI_DEL_BOXES = {};   // 请求编号 -> 已弹出的确认框（同一请求只弹一次）
// 确认框在对话记录里（不自动翻译）：框里控制台自己的话记下中文原文，换语言时照着重写；理由、数据集名是别人写的，不动
function aiSay(zh) { return el("span", { "data-say": zh }, tr(zh)); }
if (typeof document !== "undefined" && document.addEventListener) document.addEventListener("langchange", () => {
  document.querySelectorAll("[data-say]").forEach(s => { s.textContent = tr(s.getAttribute("data-say")); });
});
function aiDeleteBox(rq) {
  const box = el("div", { class: "aidelbox insight warn", "data-request": rq.id });
  const items = rq.items || [];
  const saved = items.filter(x => x.saved);
  box.append(el("b", {}, aiSay("AI 请求删除下面的数据集（还没有删除，要你确认）")));
  if (rq.reason) box.append(el("p", { class: "small" }, aiSay("AI 说的理由："), rq.reason));
  const ul = el("ul", { class: "aidellist" });
  items.forEach(x => ul.append(el("li", {}, `${x.name}（${x.dataset}，`, aiSay("行×列"), ` ${x.rows}×${x.cols}）`,
    aiSay(x.saved ? "：已存进“我的数据集”" : "：只在内存里，删除后找不回"))));
  box.append(ul);
  let cb = null;
  if (saved.length) {
    cb = el("input", { type: "checkbox", class: "aidelsaved" });
    const lab = el("label", { class: "small" }); lab.append(cb, " " + tr("同时删除“我的数据集”里已保存的副本") + `（${saved.map(x => x.name).join("、")}）` + tr("，删除后不能恢复"));
    box.append(lab, el("p", { class: "small" }, aiSay("不勾选时只删内存里的这份，已保存的副本保留，下次打开控制台会自动放回。")));
  }
  const ok = el("button", { class: "primary danger aidelok" }, aiSay("确认删除"));
  const no = el("button", { class: "aidelno" }, aiSay("取消"));
  const acts = el("div", { class: "actions" }); acts.append(ok, no);
  const msg = el("div", { class: "msg aidelmsg" });
  box.append(acts, msg);
  const deadline = Date.now() + Math.max(0, +rq.expires_in || 0) * 1000;
  // say：控制台自己的话（中文原文），换语言时跟着换；服务器返回的话不记
  const done = (cls, text, say) => { ok.disabled = true; no.disabled = true; if (cb) cb.disabled = true; msg.className = "msg aidelmsg" + (cls ? " " + cls : ""); msg.textContent = text; if (say) msg.setAttribute("data-say", say); else msg.removeAttribute("data-say"); box.classList.add("aideldone"); };
  box._aiDelDone = done;
  ok.onclick = async () => {
    if (ok.disabled) return;
    if (Date.now() > deadline) { done("err", tr("这个删除请求已过期，没有删除任何数据。需要的话请让 AI 重新提出。"), "这个删除请求已过期，没有删除任何数据。需要的话请让 AI 重新提出。"); return; }
    ok.disabled = true; no.disabled = true;
    try {
      const r = await post("/api/ai/delete_confirm", { request_id: rq.id, session: rq.session, delete_saved: !!(cb && cb.checked) });
      if (r.datasets && typeof setDatasets === "function") setDatasets(r.datasets);
      done(r.skipped && r.skipped.length ? "warn" : "ok", r.message);
    } catch (e) { done("err", e.message); }
  };
  no.onclick = async () => {
    if (no.disabled) return;
    ok.disabled = true; no.disabled = true;
    try { await post("/api/ai/delete_cancel", { request_id: rq.id }); } catch (e) { /* 取消失败也不删：请求到期自动作废 */ }
    done("", tr("已取消，没有删除任何数据。"), "已取消，没有删除任何数据。");
  };
  return box;
}
function aiDeleteShow(list, host) {
  if (!host || !Array.isArray(list)) return;
  list.forEach(rq => {
    if (!rq || !rq.id || AI_DEL_BOXES[rq.id]) return;
    AI_DEL_BOXES[rq.id] = aiDeleteBox(rq);
    host.append(AI_DEL_BOXES[rq.id]);
  });
}
// 新对话：还没确认的请求在服务器上已作废，确认框也一起失效
function aiDeleteExpireAll() {
  Object.keys(AI_DEL_BOXES).forEach(id => { const b = AI_DEL_BOXES[id]; if (!b.classList.contains("aideldone")) b._aiDelDone("", tr("已开始新对话，这个删除请求已作废，没有删除任何数据。"), "已开始新对话，这个删除请求已作废，没有删除任何数据。"); delete AI_DEL_BOXES[id]; });
}
if (typeof document !== "undefined" && document.addEventListener) document.addEventListener("aireset", aiDeleteExpireAll);
if (typeof I18N_DICT !== "undefined") Object.assign(I18N_DICT, {
  "AI 请求删除下面的数据集（还没有删除，要你确认）": "The AI asks to delete the datasets below (nothing is deleted until you confirm)",
  "AI 说的理由：": "Reason given by the AI: ", "行×列": "rows × columns",
  "：已存进“我的数据集”": ": saved in My datasets", "：只在内存里，删除后找不回": ": only in memory, cannot be recovered after deletion",
  "同时删除“我的数据集”里已保存的副本": "Also delete the saved copies in My datasets", "，删除后不能恢复": "; this cannot be undone",
  "不勾选时只删内存里的这份，已保存的副本保留，下次打开控制台会自动放回。": "If unticked, only the in-memory copy is deleted; the saved copy stays and is loaded again next time you open the console.",
  "确认删除": "Delete",
  "这个删除请求已过期，没有删除任何数据。需要的话请让 AI 重新提出。": "This delete request has expired; nothing was deleted. Ask the AI again if needed.",
  "已取消，没有删除任何数据。": "Cancelled; nothing was deleted.",
  "已开始新对话，这个删除请求已作废，没有删除任何数据。": "A new conversation was started, so this delete request is void; nothing was deleted.",
});

let DOCK_UI = null;   // Esc 关闭（common.js 的 makeClosable）
function dockOpen(open) {
  const wasOpen = !$("dock").classList.contains("hidden");
  $("dock").classList.toggle("hidden", !open);
  $("dockFab").classList.toggle("hidden", open);
  if (open) { dockChips(); $("dockInput").focus(); if (DOCK_UI) DOCK_UI.touch(); }
  else if (wasOpen && DOCK_PAGE !== "ai") $("dockFab").focus();
}

function dockClear() {
  const log = $("dockLog"); if (!log) return;
  log.innerHTML = "";
  log.append(el("p", { class: "small", id: "dockEmpty" }, tr("和“AI 助手”页是同一段对话。")));
}

function dockInit() {
  const fab = el("button", { id: "dockFab", class: "dockfab", title: tr("问 AI：带上这一页的结果提问") }, "✦ " + tr("问 AI"));
  const panel = el("div", { id: "dock", class: "dock hidden" });
  const head = el("div", { class: "dockhead" });
  const close = iconButton("close", { id: "dockClose", title: tr("收起（Esc）") }, tr("收起“问 AI”"));
  head.append(el("b", { id: "dockTitle" }, tr("问 AI")), close);
  const log = el("div", { id: "dockLog", class: "chat dockchat", "data-noi18n": "" });
  const input = el("textarea", { id: "dockInput", rows: "2", placeholder: tr("针对这一页提问（Ctrl 或 ⌘ + 回车发送）") });
  const send = el("button", { class: "primary", id: "dockSend" }, tr("发送"));
  const acts = el("div", { class: "actions" }); acts.append(send, el("button", { type: "button", id: "dockStop", class: "hidden" }, tr("停止")));
  panel.append(head, el("div", { class: "small", id: "dockCtx" }), el("div", { id: "dockChips", class: "dockchips" }), log, input,
               acts, el("div", { id: "dockMsg", class: "msg" }),
               el("p", { class: "small" }, tr("提问、这一页的结果摘要和用到的数据摘要会发送给你在“AI 助手”页选的服务；AI 的数字请核对。")));
  document.body.append(fab, panel);
  dockClear();
  fab.onclick = () => dockOpen(true);
  close.onclick = () => dockOpen(false);
  close.setAttribute("aria-label", tr("收起"));
  // Esc 收起；不在点外面时收起（边看结果边提问是常见用法）
  if (typeof makeClosable === "function")
    DOCK_UI = makeClosable(panel, { button: false, isOpen: () => !panel.classList.contains("hidden"), onClose: () => dockOpen(false) });
  send.onclick = dockSend;
  input.addEventListener("keydown", ev => { if (ev.key === "Enter" && (ev.metaKey || ev.ctrlKey)) { ev.preventDefault(); dockSend(); } });
  document.addEventListener("pageshown", ev => {
    DOCK_PAGE = ev.detail.name;
    const onAi = DOCK_PAGE === "ai";
    fab.classList.toggle("hidden", onAi || !panel.classList.contains("hidden"));
    if (onAi) panel.classList.add("hidden");
    $("dockTitle").textContent = tr("问 AI") + " · " + tr(PAGE_TITLES[DOCK_PAGE] || DOCK_PAGE);
    if (!panel.classList.contains("hidden")) dockChips();
  });
  document.addEventListener("aireset", dockClear);
}

if (typeof module !== "undefined") module.exports = { dockContext, recordResult, LAST_RESULTS, DOCK_PAGES, aiDeleteShow };
