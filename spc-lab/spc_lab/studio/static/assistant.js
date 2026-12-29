"use strict";
// AI 助手页：连接设置（各家大模型服务、地域、模型列表、测试连接）+ 对话。模型调用控制台功能的过程和结果都显示在回答下面。

let AI_STATUS = null;
const KEY_SOURCE = {
  entered: "已填写密钥（只在本次运行的内存里）",
  saved: "已记住密钥",
  env: "使用环境变量里的密钥",
  none: "还没有密钥",
};
const aiTr = (t) => (typeof tr === "function" ? tr(t) : t);
const aiIsEn = () => typeof LANG !== "undefined" && LANG === "en";
const aiLabel = (x) => (aiIsEn() && x.label_en) ? x.label_en : x.label;
const aiProv = (id) => AI_STATUS && AI_STATUS.providers.find(p => p.id === id);

// 服务下拉框：按 国际 / 国内 / 本地与自定义 分组；多用户模式下本机服务不可选
function fillAiProviders(st) {
  const sel = $("aiProvider");
  sel.innerHTML = "";
  st.groups.forEach(g => {
    const og = el("optgroup", { label: aiLabel(g) });
    st.providers.filter(p => p.group === g.id).forEach(p => {
      const off = st.multiuser && p.local;
      const o = el("option", { value: p.id }, aiLabel(p) + (off ? (aiIsEn() ? " (not available on a shared server)" : "（多用户服务器上不可用）") : ""));
      if (off) o.disabled = true;
      og.append(o);
    });
    sel.append(og);
  });
}

// 按所选服务更新地域、Azure 字段、说明、模型名提示；fillBase 为 true 时把接口地址换成该服务（地域）的默认地址
function applyAiProvider(id, fillBase, base) {
  const p = aiProv(id);
  if (!p) return;
  const regSel = $("aiRegion");
  regSel.innerHTML = "";
  p.regions.forEach(r => regSel.append(el("option", { value: r.base_url }, aiLabel(r))));
  $("aiRegionRow").classList.toggle("hidden", !p.regions.length);
  if (p.regions.length) {
    const hit = p.regions.find(r => r.base_url === base);
    regSel.value = hit ? hit.base_url : p.regions[0].base_url;
  }
  if (fillBase) $("aiBase").value = p.regions.length ? regSel.value : p.default_base_url;
  $("aiBase").placeholder = p.needs_base ? (p.kind === "azure" ? "https://你的资源名.openai.azure.com" : "https://…/v1")
    : (p.default_base_url || (p.regions[0] || {}).base_url || "");
  $("aiAzureRow").classList.toggle("hidden", p.kind !== "azure");
  $("aiModelLabel").textContent = p.kind === "azure" ? "部署名" : "模型名";
  const hint = aiIsEn() ? p.model_hint_en : p.model_hint;
  $("aiModel").placeholder = hint || "填写你账号能用的模型名";
  $("aiListModels").disabled = p.models === "no";
  $("aiListModels").title = p.models === "no" ? "这个服务不提供模型列表，请手动填写" : "";
  $("aiKey").placeholder = p.key_required ? "粘贴密钥（留空则保持原来的）" : "本机服务一般不需要密钥，可以留空";
  // 一行说明：服务的注意事项 + 在哪里取密钥（只给核实过的官方地址）
  const help = $("aiHelp");
  help.innerHTML = "";
  help.append(aiIsEn() ? p.note_en : p.note);
  if (p.key_url) {
    help.append(aiIsEn() ? " Get a key: " : " 获取密钥：");
    help.append(el("a", { href: p.key_url, target: "_blank", rel: "noopener noreferrer" }, p.key_url.replace(/^https:\/\//, "")));
  }
  if (!p.tools) help.append(aiIsEn() ? " (This service cannot call console functions; explanations and reports still work.)"
    : "（这个服务不支持工具调用，AI 助手对话用不了，但“解读”“报告”等单轮功能可以用。）");
  $("aiModelList").innerHTML = "";
}

function renderAiStatus(st) {
  AI_STATUS = st;
  fillAiProviders(st);
  $("aiProvider").value = st.provider;
  applyAiProvider(st.provider, false, st.base_url);
  $("aiModel").value = st.model || "";
  $("aiBase").value = st.base_url || "";
  $("aiApiVersion").value = st.api_version || "";
  const prov = aiProv(st.provider);
  let ks = KEY_SOURCE[st.key_source] + (st.key_source === "env" && prov && prov.env ? `（${prov.env}）` : "");
  if (!st.key_required && st.key_source === "none") ks = "这个服务不需要密钥";
  $("aiKeyState").textContent = ks;
  $("aiKeyState").className = "small" + (st.has_key || !st.key_required ? "" : " imprecise");
  if (st.key_source === "saved") ks += st.key_store === "keyring" ? "（存在系统钥匙串里）"
    : st.key_plaintext ? `（以未加密的明文保存在 ${st.settings_file}，权限 600）` : "（加密保存在这台电脑上）";
  // 接口地址的主机变了：已有的密钥不会自动发过去，要重新输入或明确勾选确认
  if (st.key_host_mismatch) { ks = st.key_host_message || ks; $("aiKeyState").className = "small imprecise"; }
  $("aiKeyState").textContent = ks;
  if ($("aiKeyHostRow")) { $("aiKeyHostRow").classList.toggle("hidden", !st.key_host_mismatch); $("aiKeyHostOk").checked = false; }
  $("aiRemember").checked = !!st.remember;
  $("aiAllowPlain").checked = !!st.key_plaintext;
  aiPlainToggle();
  $("aiFile").textContent = st.secure_key_store === false
    ? `这台电脑上没有可用的系统钥匙串：记住时密钥会以未加密的明文写进 ${st.settings_file}（权限 600，只有你的账号能读；Windows 上这个权限不起作用）。要记住，请同时勾选“我明白，允许明文保存”。`
    : st.key_file_encrypted && !(st.key_store === "keyring")
      ? `记住时加密保存到 ${st.settings_file}（不在项目文件夹里，不会进入代码仓库）。`
      : `记住时密钥存进系统钥匙串，其他设置保存到 ${st.settings_file}（不在项目文件夹里，不会进入代码仓库）。`;
  if (st.blocked) { $("aiMsg").className = "msg err"; $("aiMsg").textContent = st.blocked; }
  aiOutgoingRender();
}

// 没有系统钥匙串时，“记住”需要另外勾选同意明文保存
function aiPlainToggle() {
  const need = !!(AI_STATUS && AI_STATUS.secure_key_store === false) && $("aiRemember").checked;
  $("aiPlainRow").classList.toggle("hidden", !need);
}
$("aiRemember").addEventListener("change", aiPlainToggle);

// AI 回复缓存（论文复现、文献知识库）：显示占用，超过保留天数自动删除，也可以一键清除
async function aiCacheInfo() {
  const info = $("aiCacheInfo"); if (!info) return;
  try {
    const r = await post("/api/ai/cache", { action: "status" });
    info.textContent = aiTr("本机保存的 AI 回复缓存：{n} 个文件（{kb} KB），超过 {d} 天自动删除。")
      .replace("{n}", r.files).replace("{kb}", Math.ceil(r.bytes / 1024)).replace("{d}", r.max_age_days);
  } catch (e) { info.textContent = ""; }
}
if ($("aiClearCache")) $("aiClearCache").addEventListener("click", async () => {
  if (!confirm(aiTr("清除 AI 缓存？论文复现和文献知识库里保存的 AI 回复都会删除（下次需要时重新请求，会再花费 token）；你的数据、卡片和设置不受影响。"))) return;
  const btn = $("aiClearCache"), msg = $("aiMsg");
  busy(btn, msg, aiTr("正在清除…"));
  try {
    const r = await post("/api/ai/cache", { action: "clear", confirm: true });
    btn.disabled = false; msg.className = "msg ok"; msg.textContent = aiTr("已清除 AI 缓存（{n} 个文件）。").replace("{n}", r.removed);
    aiCacheInfo();
  } catch (e) { fail(btn, msg, e); }
});

// ---------------------------------------------------------------- 本机对话记录（ai_history.py）
function aiTurnBubbles(log, t) {
  const q = el("div", { class: "bubble user" }, (t.page ? `［${aiTr(t.page)}］` : "") + t.q);
  const a = el("div", { class: "bubble ai" }, t.reply || "");
  if (t.note) a.append(el("div", { class: "note" }, t.note));
  if (t.steps && t.steps.length) a.append(renderSteps(t.steps));
  log.append(q, a);
}
function aiHistRender(r) {
  const keep = $("aiKeepHistory"); if (keep) { keep.checked = !!r.enabled; keep.disabled = !!r.demo; }
  const n = $("aiPastN"); if (n) n.textContent = (r.past || []).length;
  const info = $("aiHistInfo");
  if (info) info.textContent = r.demo ? aiTr("在线演示不保存对话记录。")
    : r.enabled ? aiTr("对话记录保存在这台电脑上：{f}（{kb} KB，只在本机，不上传）。点“新对话”后，原来那段放进这里。")
        .replace("{f}", r.file).replace("{kb}", Math.ceil((r.bytes || 0) / 1024))
    : aiTr("现在不保存对话记录：关掉控制台后，这次的对话就没有了。");
  const list = $("aiPastList"); if (!list) return;
  list.innerHTML = "";
  if (!(r.past || []).length) { list.append(el("p", { class: "small" }, aiTr("还没有以前的对话。"))); return; }
  const ul = el("ul");
  r.past.forEach(p => {
    const li = el("li");
    const view = el("button", { type: "button", class: "btn-small" }, aiTr("查看"));
    const del = el("button", { type: "button", class: "btn-small" }, aiTr("删除"));
    view.onclick = () => aiPastShow(p.id);
    del.onclick = async () => {
      if (!confirm(aiTr("删除这段对话记录？删除后不能恢复。"))) return;
      try { aiHistRender(await post("/api/ai/history", { action: "delete", id: p.id })); $("aiPastView").classList.add("hidden"); }
      catch (e) { $("aiChatMsg").className = "msg err"; $("aiChatMsg").textContent = e.message; }
    };
    li.append(el("span", {}, `${p.started || ""} · ${p.title} · ` + aiTr("{n} 问").replace("{n}", p.turns) + " "), view, del);
    ul.append(li);
  });
  list.append(ul);
}
async function aiPastShow(id) {
  const box = $("aiPastView");
  try {
    const r = await post("/api/ai/history", { action: "get", id });
    box.innerHTML = "";
    box.append(el("p", { class: "small" }, aiTr("以前的对话（只能查看，不能接着问）：") + (r.title || "")));
    r.turns.forEach(t => aiTurnBubbles(box, t));
    box.classList.remove("hidden");
  } catch (e) { $("aiChatMsg").className = "msg err"; $("aiChatMsg").textContent = e.message; }
}
async function aiHistoryLoad() {
  try {
    const r = await post("/api/ai/history", { action: "current" });
    aiHistRender(r);
    const log = $("aiLog");
    if (r.turns && r.turns.length && log && !log.querySelector(".bubble")) {
      log.innerHTML = "";
      log.append(el("p", { class: "small" }, r.resumable ? aiTr("上次的对话（已从本机记录接回，可以接着问；点“新对话”重新开始）：")
                                                          : aiTr("上次的对话记录：")));
      r.turns.forEach(t => aiTurnBubbles(log, t));
      log.scrollTop = log.scrollHeight;
    }
  } catch (e) { /* 读不到记录不影响用 AI */ }
}
async function aiHistoryRefresh() {
  try { aiHistRender(await post("/api/ai/history", { action: "status" })); } catch (e) { /* 同上 */ }
}
if ($("aiKeepHistory")) $("aiKeepHistory").addEventListener("change", async () => {
  const box = $("aiKeepHistory"), msg = $("aiChatMsg"), on = box.checked;
  const req = { action: "set", enabled: on };
  if (!on) {
    if (!confirm(aiTr("不再保存对话记录？已经保存在这台电脑上的对话记录会一起删除；正在进行的对话不受影响，但关掉控制台后就没有了。"))) { box.checked = true; return; }
    req.confirm = true;
  }
  try { aiHistRender(await post("/api/ai/history", req)); msg.className = "msg ok";
        msg.textContent = on ? aiTr("从下一个问题开始保存对话记录。") : aiTr("已关闭，并删除了已保存的对话记录。"); }
  catch (e) { box.checked = !on; msg.className = "msg err"; msg.textContent = e.message; }
});
if ($("aiClearHistory")) $("aiClearHistory").addEventListener("click", async () => {
  if (!confirm(aiTr("清空对话记录？这台电脑上保存的所有 AI 对话（包括现在这段）都会删除，并开始新对话。删除后不能恢复。"))) return;
  const msg = $("aiChatMsg");
  try {
    aiHistRender(await post("/api/ai/history", { action: "clear", confirm: true }));
    if (AI_STATUS) AI_STATUS.history = 0;
    clearAiLog(); $("aiPastView").classList.add("hidden");
    document.dispatchEvent(new CustomEvent("aireset"));
    msg.className = "msg ok"; msg.textContent = aiTr("已清空对话记录。");
  } catch (e) { msg.className = "msg err"; msg.textContent = e.message; }
});

// ---------------------------------------------------------------- AI 用量记录（token、估算花费，导出 CSV）
function aiUsageNum(v) { return v == null ? "—" : Number(v).toLocaleString("en-US"); }
function aiUsageRender(r) {
  if (!$("aiUsage")) return;
  $("aiUsageN").textContent = String(r.total_rows || 0);
  $("aiUsageOn").checked = !!r.enabled;
  $("aiUsageOn").disabled = !!r.demo;
  const box = $("aiUsageSum"); box.innerHTML = "";
  const rows = (r.summary && r.summary.by_model) || [];
  if (!rows.length) { box.append(el("p", { class: "small" }, aiTr("还没有 AI 调用记录。"))); return; }
  const t = el("table", { class: "tbl" });
  t.append(el("tr", {}, ...[aiTr("模型"), aiTr("调用次数"), aiTr("输入 token"), aiTr("输出 token"), aiTr("估算花费（美元）")].map(h => el("th", {}, h))));
  for (const a of rows) {
    const cost = a.cost_missing === a.calls ? aiTr("未填单价") : (a.est_cost_usd.toFixed(4) + (a.cost_missing ? " *" : ""));
    t.append(el("tr", {}, el("td", {}, a.model || "—"), el("td", {}, String(a.calls)), el("td", {}, aiUsageNum(a.input_tokens)),
                el("td", {}, aiUsageNum(a.output_tokens)), el("td", {}, cost)));
  }
  box.append(t);
  if (rows.some(a => a.cost_missing && a.cost_missing < a.calls)) box.append(el("p", { class: "small" }, aiTr("* 部分调用没有单价，未计入花费。")));
}
async function aiUsageLoad() {
  if (!$("aiUsage")) return;
  try {
    aiUsageRender(await post("/api/ai/usage", { action: "list", limit: 1 }));
    const p = await post("/api/ai/usage", { action: "prices" });
    $("aiUsagePrices").value = Object.entries(p.models || {}).map(([m, v]) => `${m} ${v.input} ${v.output}`).join("\n");
  } catch (e) { /* 读不到用量记录不影响 AI 助手 */ }
}
if ($("aiUsage")) {
  $("aiUsage").addEventListener("toggle", () => { if ($("aiUsage").open) aiUsageLoad(); });
  $("aiUsageOn").addEventListener("change", async () => {
    const msg = $("aiUsageMsg");
    try { await post("/api/ai/usage", { action: "set", enabled: $("aiUsageOn").checked }); msg.className = "msg ok";
          msg.textContent = $("aiUsageOn").checked ? aiTr("已开始记录 AI 用量。") : aiTr("已停止记录 AI 用量（已有记录保留）。"); }
    catch (e) { msg.className = "msg err"; msg.textContent = e.message; }
  });
  $("aiUsageSavePrices").addEventListener("click", async () => {
    const msg = $("aiUsageMsg"), models = {};
    try {
      for (const line of $("aiUsagePrices").value.split("\n").map(x => x.trim()).filter(Boolean)) {
        const parts = line.split(/\s+/);
        if (parts.length !== 3) throw new Error(aiTr("每行写：模型名 输入单价 输出单价（用空格隔开）"));
        models[parts[0]] = { input: Number(parts[1]), output: Number(parts[2]) };
      }
      await post("/api/ai/usage", { action: "set_prices", models });
      await aiUsageLoad(); msg.className = "msg ok"; msg.textContent = aiTr("单价已保存，花费按新单价重新估算。");
    } catch (e) { msg.className = "msg err"; msg.textContent = e.message; }
  });
  $("aiUsageExport").addEventListener("click", async () => {
    const msg = $("aiUsageMsg");
    try {
      const r = await post("/api/ai/usage", { action: "export" });
      await saveFile(new Blob(["\ufeff" + r.csv], { type: "text/csv;charset=utf-8" }), r.filename);
      msg.className = "msg ok"; msg.textContent = aiTr("已导出 {n} 条记录。").replace("{n}", r.rows);
    } catch (e) { msg.className = "msg err"; msg.textContent = e.message; }
  });
  $("aiUsageClear").addEventListener("click", async () => {
    if (!confirm(aiTr("清空 AI 用量记录？所有调用记录和对 / 错标记都会删除，单价设置保留。删除后不能恢复。"))) return;
    const msg = $("aiUsageMsg");
    try { await post("/api/ai/usage", { action: "clear", confirm: true }); await aiUsageLoad(); msg.className = "msg ok"; msg.textContent = aiTr("已清空 AI 用量记录。"); }
    catch (e) { msg.className = "msg err"; msg.textContent = e.message; }
  });
}

async function loadAiStatus() {
  aiCacheInfo();
  aiUsageLoad();
  aiHistoryLoad();
  try { renderAiStatus(await getJSON("/api/ai/status")); }
  catch (e) { $("aiMsg").className = "msg err"; $("aiMsg").textContent = e.message; }
}

$("aiProvider").addEventListener("change", () => {
  applyAiProvider($("aiProvider").value, true, "");
  if (AI_STATUS && $("aiProvider").value !== AI_STATUS.provider) { $("aiModel").value = ""; $("aiApiVersion").value = ""; }
});
$("aiRegion").addEventListener("change", () => { $("aiBase").value = $("aiRegion").value; });
// 对话区标了 data-noi18n（对话内容不翻译）：一打开就是英文界面时，开头这句提示要自己换成英文（feat4 扫描）
if ($("aiEmpty")) $("aiEmpty").textContent = aiTr($("aiEmpty").textContent.trim());
document.addEventListener("langchange", () => { if ($("aiEmpty")) $("aiEmpty").textContent = aiTr("先在左边填好服务、模型名和密钥，然后在下面提问。"); if (AI_STATUS) {
  const keep = { p: $("aiProvider").value, m: $("aiModel").value, b: $("aiBase").value, r: $("aiRegion").value };
  fillAiProviders(AI_STATUS); $("aiProvider").value = keep.p; applyAiProvider(keep.p, false, keep.b);
  $("aiModel").value = keep.m; $("aiBase").value = keep.b; if (keep.r) $("aiRegion").value = keep.r;
} });

function aiFormRequest() {
  return {
    provider: $("aiProvider").value, model: $("aiModel").value.trim(), base_url: $("aiBase").value.trim(),
    api_version: $("aiApiVersion").value.trim(), api_key: $("aiKey").value, remember: $("aiRemember").checked,
    allow_plaintext: $("aiRemember").checked && $("aiAllowPlain").checked,
    confirm_key_host: !!($("aiKeyHostOk") && $("aiKeyHostOk").checked && !$("aiKeyHostRow").classList.contains("hidden")),
  };
}

async function saveAiSettings() {
  const before = AI_STATUS ? AI_STATUS.history : 0;
  const st = await post("/api/ai/config", aiFormRequest());
  $("aiKey").value = "";
  renderAiStatus(st);
  let text = st.ready ? "已保存，可以提问了。" : `已保存。还需要填写：${(st.missing || []).join("、")}。`;
  if (st.blocked) text = st.blocked;
  if (before && !st.history) { text += "服务或模型变了，对话已重新开始。"; clearAiLog(); }
  return { st, text };
}

$("aiSave").addEventListener("click", async () => {
  const btn = $("aiSave"), msg = $("aiMsg");
  busy(btn, msg, "正在保存…");
  try {
    const { st, text } = await saveAiSettings();
    btn.disabled = false;
    msg.className = st.blocked ? "msg err" : "msg";
    msg.textContent = text;
  } catch (e) { fail(btn, msg, e); }
});

// 测试连接：先保存表单，再发一条很短的请求，显示服务、模型和用时
$("aiTest").addEventListener("click", async () => {
  const btn = $("aiTest"), msg = $("aiMsg");
  busy(btn, msg, "正在保存并测试连接…");
  try {
    const { st } = await saveAiSettings();
    if (!st.ready) { btn.disabled = false; msg.className = "msg err"; msg.textContent = st.blocked || `还需要填写：${(st.missing || []).join("、")}。`; return; }
    const t = await post("/api/ai/test", {});
    btn.disabled = false;
    msg.className = t.status === "ok" ? "msg" : "msg err";
    msg.textContent = t.message;
  } catch (e) { fail(btn, msg, e); }
});

// 获取模型列表：用表单里当前的服务、地址和密钥（没填密钥时用已保存的），结果放进模型名的下拉提示
$("aiListModels").addEventListener("click", async () => {
  const btn = $("aiListModels"), msg = $("aiMsg");
  busy(btn, msg, "正在向服务查询模型列表…");
  try {
    const f = aiFormRequest();
    const req = { provider: f.provider, base_url: f.base_url, api_version: f.api_version };
    if (f.api_key.trim()) req.api_key = f.api_key;
    const r = await post("/api/ai/models", req);
    btn.disabled = false;
    const list = $("aiModelList");
    list.innerHTML = "";
    (r.models || []).forEach(m => list.append(el("option", { value: m.id }, m.label && m.label !== m.id ? m.label : "")));
    msg.className = r.status === "error" ? "msg err" : "msg";
    msg.textContent = r.status === "ok"
      ? (r.models.length ? `找到 ${r.models.length} 个模型。点“模型名”输入框即可选择，也可以手动填写。` : "服务没有返回模型。请手动填写模型名。")
      : r.message;
    if (r.status === "ok" && r.models.length) $("aiModel").focus();
  } catch (e) { fail(btn, msg, e); }
});

$("aiForget").addEventListener("click", async () => {
  if (!confirm((typeof tr === "function" ? tr : x => x)("忘记密钥？本次输入的密钥和这台电脑上记住的密钥都会删除（环境变量里的不受影响）。"))) return;
  const btn = $("aiForget"), msg = $("aiMsg");
  busy(btn, msg, "正在删除…");
  try {
    renderAiStatus(await post("/api/ai/config", { forget: true }));
    btn.disabled = false; msg.className = "msg"; msg.textContent = "已删除保存的密钥。";
  } catch (e) { fail(btn, msg, e); }
});

function clearAiLog() {
  const log = $("aiLog");
  log.innerHTML = "";
  log.append(el("p", { class: "small", id: "aiEmpty" }, "新对话。"));
}

function prettyJSON(v) {
  let obj = v;
  if (typeof v === "string") { try { obj = JSON.parse(v); } catch (e) { return v; } }
  const s = JSON.stringify(obj, null, 2) ?? "";
  return s.length > 6000 ? s.slice(0, 6000) + "\n…" : s;
}

// AI 调用过的控制台功能：一行一步，点开看输入和计算结果
function renderSteps(allSteps) {
  // 在页面上做的步骤（pagedrive.js）一步一行：做了什么、第几个点报警、用了哪些默认值；其余功能照旧列输入和结果
  const pageSteps = allSteps.filter(s => s.page), steps = allSteps.filter(s => !s.page);
  const box = el("div", { class: "steps" });
  box._steps = allSteps;   // 换语言时照原样重画一遍
  if (pageSteps.length && typeof renderPageSteps === "function") box.append(renderPageSteps(pageSteps));
  if (!steps.length) return box;
  const skip = steps.filter(s => s.skipped).length, bad = steps.filter(s => !s.ok).length - skip, en = typeof LANG !== "undefined" && LANG === "en";
  const extra = en ? [bad ? `${bad} failed` : "", skip ? `${skip} not run (repeated or over the limit)` : ""].filter(Boolean).join(", ")
    : [bad ? `其中 ${bad} 次出错` : "", skip ? `${skip} 次没执行（重复或超过上限）` : ""].filter(Boolean).join("，");
  box.append(el("p", { class: "stepshead" }, en ? `Called console functions ${steps.length} time(s)` + (extra ? ` (${extra})` : "") + ": open a line to see its input and result"
    : `调用了 ${steps.length} 次控制台功能` + (extra ? `（${extra}）` : "") + "：点开查看输入和计算结果"));
  steps.forEach((s, i) => {
    const det = el("details", { class: "step" + (s.ok ? "" : " bad") }), sum = el("summary");
    const st = s.ok ? (en ? "done" : "已算完") : s.skipped ? (en ? "not run" : "没执行") : (en ? "failed" : "出错");
    sum.append(el("span", { class: "stepno" }, String(i + 1)), el("b", {}, tr(s.title)), el("span", { class: "stepst" }, st));
    det.append(sum, el("div", { class: "small" }, en ? "Input" : "输入"), el("pre", {}, prettyJSON(s.input)),
      el("div", { class: "small" }, en ? "Result" : "结果"), el("pre", {}, prettyJSON(s.result)));
    box.append(det);
  });
  return box;
}

// 这一问的用量：请求模型几次（每问上限）、调用功能几次（上限）、输入 / 输出 token（服务没报时写明）
function aiTurnUsage(u) {
  const p = el("p", { class: "small aiturnuse" });
  p._usage = u;
  const en = typeof LANG !== "undefined" && LANG === "en", n = (v) => Number(v || 0).toLocaleString("en-US");
  const miss = u.tokens_missing ? (en ? ` (no token count for ${u.tokens_missing} request(s): not reported by the service, failed, or still pending when stopped)`
    : `（其中 ${u.tokens_missing} 次没拿到 token 数：服务没报、请求出错，或停止时还没回来）`) : "";
  p.textContent = en
    ? `This question: ${u.requests} request(s) to the model (limit ${u.max_rounds}), ${u.tool_calls} console function call(s) (limit ${u.max_tool_calls}); input ${n(u.input_tokens)} tokens, output ${n(u.output_tokens)} tokens${miss}.`
    : `这一问：请求模型 ${u.requests} 次（每问上限 ${u.max_rounds} 次），调用控制台功能 ${u.tool_calls} 次（上限 ${u.max_tool_calls} 次）；输入 ${n(u.input_tokens)} token，输出 ${n(u.output_tokens)} token${miss}。`;
  return p;
}
document.addEventListener("langchange", () => document.querySelectorAll(".aiturnuse").forEach(old => {
  if (old._usage) old.replaceWith(aiTurnUsage(old._usage));
}));

document.addEventListener("langchange", () => document.querySelectorAll(".steps").forEach(old => {
  if (!old._steps) return;
  const opened = [...old.querySelectorAll("details")].map(d => d.open), now = renderSteps(old._steps);
  now.querySelectorAll("details").forEach((d, i) => { d.open = !!opened[i]; });
  old.replaceWith(now);
}));

function addBubble(cls, text) {
  const empty = $("aiEmpty"); if (empty) empty.remove();
  const ex = $("aiExamples"); if (ex && ex.open && !ex._shut) { ex._shut = true; ex.open = false; }   // 开始对话后例子收起，点“可以这样问”还能打开
  const b = el("div", { class: "bubble " + cls }, text);
  $("aiLog").append(b);
  $("aiLog").scrollTop = $("aiLog").scrollHeight;
  return b;
}

// 发送前写明哪些内容会离开这台电脑：问题本身、AI 能读取的数据集（列、行数），以及这次是否允许原始数据行
function aiOutgoingRender() {
  const box = $("aiOutgoingBody"); if (!box) return;
  box.innerHTML = "";
  const st = AI_STATUS, raw = $("aiRawRows") && $("aiRawRows").checked;
  const where = st ? `${st.provider_label}${st.base_url ? "（" + st.base_url + "）" : ""}` : aiTr("你选择的 AI 服务");
  const ul = el("ul");
  ul.append(el("li", {}, aiTr("你的问题，发送给") + " " + where + aiTr("；服务商按它自己的政策保存请求，本软件没有云端。")));
  const list = typeof DATASETS !== "undefined" ? DATASETS : [];
  if (list.length) {
    const li = el("li", {}, aiTr("AI 可以读取下面这些数据集的") + (raw ? aiTr("每列摘要统计和最多 50 行原始数据：") : aiTr("每列摘要统计（个数、缺失、均值、标准差、最小最大值），不发原始数据行：")));
    const inner = el("ul");
    list.slice(0, 12).forEach(d => {
      const cols = Array.isArray(d.columns) ? d.columns : [];
      const size = aiTr("{r} 行 × {c} 列").replace("{r}", d.rows).replace("{c}", cols.length);
      inner.append(el("li", {}, `${d.name}：${size}（${cols.slice(0, 8).join("、")}${cols.length > 8 ? "…" : ""}）`));
    });
    if (list.length > 12) inner.append(el("li", {}, `… ${list.length - 12}`));
    li.append(inner); ul.append(li);
  } else ul.append(el("li", {}, aiTr("现在没有数据集，AI 读不到任何数据。")));
  ul.append(el("li", {}, aiTr("AI 调用控制台功能算出的结果（统计量、检验结果、控制限等）也会发给它，每一步都列在回答下面。")));
  box.append(ul);
}
if ($("aiRawRows")) $("aiRawRows").addEventListener("change", aiOutgoingRender);
if (typeof onDatasets === "function") onDatasets(aiOutgoingRender);

// “停止”：只在等回答时出现。点了以后这一问不再等，问题放回输入框；已经做完的步骤照样列出来
function aiStopShow(btn, on) {
  if (!btn) return;
  btn.classList.toggle("hidden", !on); btn.disabled = false; btn.textContent = aiTr("停止");
  btn.onclick = async () => {
    btn.disabled = true; btn.textContent = aiTr("正在停止…");
    try { await post("/api/ai/stop", {}); } catch (e) { btn.disabled = false; btn.textContent = aiTr("停止"); }
  };
}
const aiStoppedText = (r) => aiTr("已停止，这一问没有答完。") + aiTr(r.steps && r.steps.length ? "问题放回了输入框，已经做完的步骤列在下面。" : "问题放回了输入框。");

async function sendAi() {
  const input = $("aiInput"), btn = $("aiSend"), msg = $("aiChatMsg");
  const text = input.value.trim();
  if (!text || btn.disabled) return;
  addBubble("user", text);
  input.value = "";
  const pending = addBubble("ai", "正在思考和计算…（跑蒙特卡洛时可能要几分钟）");
  busy(btn, msg, "");
  $("aiReset").disabled = true;
  aiStopShow($("aiStop"), true);
  try {
    const raw = !!($("aiRawRows") && $("aiRawRows").checked);
    const r = await post("/api/ai/chat", { message: text, raw_rows: raw, drive: true });
    if ($("aiRawRows")) { $("aiRawRows").checked = false; aiOutgoingRender(); }   // 每次提问单独决定
    pending.textContent = r.stopped ? aiStoppedText(r) : r.reply;
    if (r.stopped && !input.value) input.value = text;
    if (r.note) pending.append(el("div", { class: "note" }, r.note));
    if (r.steps && r.steps.length) pending.append(renderSteps(r.steps));
    if (r.usage) pending.append(aiTurnUsage(r.usage));
    if (typeof aiDeleteShow === "function") aiDeleteShow(r.pending_deletes, pending);   // 删除请求的确认框（aidock.js）
    // AI 去别的页面操作过（pagedrive.js 打开了右下角“问 AI”）：回答也显示在那里，不用切回 AI 助手页才看得到
    if (typeof DOCK_PAGE !== "undefined" && DOCK_PAGE !== "ai" && typeof dockBubble === "function") {
      dockBubble("user", text);
      const m = dockBubble("ai", pending.firstChild ? pending.firstChild.textContent : r.reply);
      if (r.note) m.append(el("div", { class: "note" }, r.note));
      if (r.steps && r.steps.length) m.append(renderSteps(r.steps));
    }
    if (r.datasets) setDatasets(r.datasets);
    if (AI_STATUS) AI_STATUS.history = r.history;
    msg.textContent = "";
    if (r.saved === false && $("aiKeepHistory") && $("aiKeepHistory").checked) { msg.className = "msg"; msg.textContent = aiTr("这一问没能存进本机对话记录（回答不受影响）。"); }
  } catch (e) {
    pending.className = "bubble ai err";
    pending.textContent = e.message;
    if (!input.value) input.value = text;  // 出错时把问题放回输入框，方便重发
  } finally {
    btn.disabled = false;
    aiStopShow($("aiStop"), false);
    $("aiReset").disabled = false;
    $("aiLog").scrollTop = $("aiLog").scrollHeight;
  }
}

$("aiSend").addEventListener("click", sendAi);
$("aiInput").addEventListener("keydown", (ev) => {
  if (ev.key === "Enter" && (ev.metaKey || ev.ctrlKey)) { ev.preventDefault(); sendAi(); }
});
$("aiReset").addEventListener("click", async () => {
  const msg = $("aiChatMsg");
  try {
    const st = await post("/api/ai/reset", {});
    if (AI_STATUS) AI_STATUS.history = st.history;
    clearAiLog(); msg.className = "msg"; msg.textContent = "";
    document.dispatchEvent(new CustomEvent("aireset"));
    aiHistoryRefresh();
  } catch (e) { msg.className = "msg err"; msg.textContent = e.message; }
});
document.querySelectorAll(".aiExample").forEach(b => b.addEventListener("click", () => {
  $("aiInput").value = b.textContent; $("aiInput").focus();
}));

loadAiStatus();
