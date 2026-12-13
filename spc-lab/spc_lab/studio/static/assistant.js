"use strict";
// AI 助手页：连接设置 + 对话。模型调用控制台功能的过程和结果都显示在回答下面。

let AI_STATUS = null;
const KEY_SOURCE = {
  entered: "已填写密钥（只在本次运行的内存里）",
  saved: "已记住密钥（保存在这台电脑上，只有你能读）",
  env: "使用环境变量里的密钥",
  none: "还没有密钥",
};

function renderAiStatus(st) {
  AI_STATUS = st;
  const sel = $("aiProvider");
  if (!sel.options.length) st.providers.forEach(p => sel.append(el("option", { value: p.id }, p.label)));
  sel.value = st.provider;
  $("aiModel").value = st.model || "";
  $("aiBase").value = st.base_url === st.default_base_url ? "" : st.base_url;
  $("aiBase").placeholder = st.default_base_url;
  const prov = st.providers.find(p => p.id === st.provider);
  $("aiKeyState").textContent = KEY_SOURCE[st.key_source] + (st.key_source === "env" && prov ? `（${prov.env}）` : "");
  $("aiKeyState").className = "small" + (st.has_key ? "" : " imprecise");
  $("aiRemember").checked = !!st.remember;
  $("aiFile").textContent = `记住时保存到 ${st.settings_file}（不在项目文件夹里，不会进入代码仓库）。`;
}

async function loadAiStatus() {
  try { renderAiStatus(await getJSON("/api/ai/status")); }
  catch (e) { $("aiMsg").className = "msg err"; $("aiMsg").textContent = e.message; }
}

$("aiProvider").addEventListener("change", () => {
  const p = AI_STATUS && AI_STATUS.providers.find(x => x.id === $("aiProvider").value);
  $("aiBase").value = "";
  if (p) $("aiBase").placeholder = p.default_base_url;
});

$("aiSave").addEventListener("click", async () => {
  const btn = $("aiSave"), msg = $("aiMsg");
  busy(btn, msg, "正在保存…");
  try {
    const before = AI_STATUS ? AI_STATUS.history : 0;
    const st = await post("/api/ai/config", {
      provider: $("aiProvider").value, model: $("aiModel").value.trim(), base_url: $("aiBase").value.trim(),
      api_key: $("aiKey").value, remember: $("aiRemember").checked,
    });
    $("aiKey").value = "";
    renderAiStatus(st);
    btn.disabled = false;
    msg.className = "msg";
    let text = st.ready ? "已保存，可以提问了。" : (st.has_key ? "已保存。还需要填写模型名。" : "已保存。还需要填写 API 密钥。");
    if (before && !st.history) { text += "服务或模型变了，对话已重新开始。"; clearAiLog(); }
    msg.textContent = text;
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

function renderSteps(steps) {
  const det = el("details", { class: "steps" });
  const bad = steps.filter(s => !s.ok).length;
  det.append(el("summary", {}, `调用了 ${steps.length} 次控制台功能` + (bad ? `（其中 ${bad} 次出错）` : "") + "：点开查看输入和计算结果"));
  steps.forEach((s, i) => {
    const box = el("div", { class: "step" });
    box.append(el("b", {}, `${i + 1}. ${s.title}`), el("span", { class: s.ok ? "small" : "small off_target" }, s.ok ? "" : "（出错）"));
    box.append(el("div", { class: "small" }, "输入"), el("pre", {}, prettyJSON(s.input)));
    box.append(el("div", { class: "small" }, "结果"), el("pre", {}, prettyJSON(s.result)));
    det.append(box);
  });
  return det;
}

function addBubble(cls, text) {
  const empty = $("aiEmpty"); if (empty) empty.remove();
  const b = el("div", { class: "bubble " + cls }, text);
  $("aiLog").append(b);
  $("aiLog").scrollTop = $("aiLog").scrollHeight;
  return b;
}

async function sendAi() {
  const input = $("aiInput"), btn = $("aiSend"), msg = $("aiChatMsg");
  const text = input.value.trim();
  if (!text || btn.disabled) return;
  addBubble("user", text);
  input.value = "";
  const pending = addBubble("ai", "正在思考和计算…（跑蒙特卡洛时可能要几分钟）");
  busy(btn, msg, "");
  $("aiReset").disabled = true;
  try {
    const r = await post("/api/ai/chat", { message: text });
    pending.textContent = r.reply;
    if (r.note) pending.append(el("div", { class: "note" }, r.note));
    if (r.steps && r.steps.length) pending.append(renderSteps(r.steps));
    if (r.datasets) setDatasets(r.datasets);
    if (AI_STATUS) AI_STATUS.history = r.history;
    msg.textContent = "";
  } catch (e) {
    pending.className = "bubble ai err";
    pending.textContent = e.message;
    if (!input.value) input.value = text;  // 出错时把问题放回输入框，方便重发
  } finally {
    btn.disabled = false;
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
  } catch (e) { msg.className = "msg err"; msg.textContent = e.message; }
});
document.querySelectorAll(".aiExample").forEach(b => b.addEventListener("click", () => {
  $("aiInput").value = b.textContent; $("aiInput").focus();
}));

loadAiStatus();
