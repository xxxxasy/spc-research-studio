"use strict";
// 帮助 → 隐私与联网：列出控制台联网的每一个地方、连到哪里、发送什么、什么时候连、怎么关掉。
// 内容来自 /api/privacy（privacy.py 一处维护）；只用 textContent 放文字。

function privacyPick(pair) { return Array.isArray(pair) ? ((typeof LANG !== "undefined" && LANG === "en" && pair[1]) ? pair[1] : pair[0]) : String(pair ?? ""); }
const privacyTr = (t) => (typeof tr === "function" ? tr(t) : t);

function privacyBox() {
  let m = $("privacyModal");
  if (m) return m;
  m = el("div", { class: "dp-modal hidden", id: "privacyModal", role: "dialog", "aria-modal": "true", "aria-labelledby": "privacyTitle" });
  const box = el("div", { class: "dp-modal-box panel" });
  const x = el("button", { type: "button", class: "dp-x", "aria-label": "关闭", title: "关闭（Esc）" }, "×");
  x.onclick = () => m.classList.add("hidden");
  box.append(x, el("h2", { id: "privacyTitle" }, "隐私与联网"), el("div", { id: "privacyBody" }));
  m.append(box);
  m.addEventListener("click", (e) => { if (e.target === m) m.classList.add("hidden"); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") m.classList.add("hidden"); });
  document.body.append(m);
  return m;
}

function privacyRender(r) {
  const body = $("privacyBody"); if (!body) return;
  body.textContent = "";
  body.append(el("p", { class: "small" }, privacyTr("控制台只在下面这些地方联网，每一处都要你打开对应功能才会连。")));
  (r.uses || []).forEach(u => {
    const sec = el("div", { class: "privacy-item" });
    sec.append(el("h3", {}, privacyPick(u.name)));
    const t = el("table", { class: "kv" });
    const row = (k, v) => { const tr_ = el("tr"); tr_.append(el("th", {}, privacyTr(k)), el("td", {}, v)); t.append(tr_); };
    row("连到哪里", (u.hosts || []).map(privacyPick).join("、"));
    row("发送什么", privacyPick(u.sends));
    row("什么时候", privacyPick(u.when));
    row("怎么关掉", privacyPick(u.off));
    sec.append(t);
    body.append(sec);
  });
  const never = el("ul", { class: "small" });
  (r.never || []).forEach(n => never.append(el("li", {}, privacyPick(n))));
  body.append(el("h3", {}, privacyTr("不会做的事")), never);
  const st = el("p", { class: "small" }, privacyTr("自动检查更新：") + (r.update_asked ? (r.update_auto ? privacyTr("已打开") : privacyTr("已关闭")) : privacyTr("还没有决定（不会自动连）")));
  body.append(st);
}

async function privacyOpen() {
  privacyBox().classList.remove("hidden");
  const body = $("privacyBody"); if (body) { body.textContent = ""; body.append(el("p", { class: "msg" }, privacyTr("正在读取…"))); }
  try { privacyRender(await getJSON("/api/privacy")); }
  catch (e) { if (body) { body.textContent = ""; body.append(el("p", { class: "msg err" }, e.message)); } }
}

function privacyInit() {
  const menu = $("helpMenu");
  if (menu && !$("privacyMenuItem")) {
    const it = el("button", { type: "button", role: "menuitem", id: "privacyMenuItem" }, "隐私与联网");
    it.onclick = () => privacyOpen();
    menu.append(it);
  }
}

if (typeof document !== "undefined" && typeof module === "undefined") {
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", privacyInit);
  else privacyInit();
}
if (typeof window !== "undefined") Object.assign(window, { privacyOpen });
