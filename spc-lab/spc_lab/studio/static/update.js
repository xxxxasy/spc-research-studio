"use strict";
// 软件内更新提醒（/api/update/check）：
// - 自动检查默认关闭：第一次打开时先问用户要不要自动检查（回答之前不联网）；选了“自动检查”才在打开几秒后查一次
//   （服务器端最多每 24 小时联网一次，可以关掉）；有新版本时顶栏出现“有新版本”按钮。
// - “帮助 → 检查更新”随时手动查，弹出的小窗里能看到当前版本、最新版本、发布说明，以及“自动检查更新”的开关。
// - 只给发布页链接，不自动下载、不自动安装。

const UPD = { last: null };

function updBox() {
  let m = $("updModal");
  if (m) return m;
  m = el("div", { class: "dp-modal dp-center hidden", id: "updModal", role: "dialog", "aria-modal": "true", "aria-labelledby": "updTitle" });
  const box = el("div", { class: "dp-modal-box panel" });
  const x = iconButton("close", { class: "dp-x", "aria-label": "关闭", title: "关闭（Esc）" });
  x.onclick = () => m.classList.add("hidden");
  box.append(x, el("h2", { id: "updTitle" }, "检查更新"), el("div", { id: "updBody" }));
  m.append(box);
  m.addEventListener("click", (e) => { if (e.target === m) m.classList.add("hidden"); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") m.classList.add("hidden"); });
  document.body.append(m);
  return m;
}

const updTr = (t) => (typeof tr === "function" ? tr(t) : t);

// 第一次打开：问用户要不要自动检查更新（回答之前控制台不连 GitHub）
function updAsk() {
  const m = updBox(); m.classList.remove("hidden");
  $("updTitle").textContent = updTr("要自动检查更新吗？");
  const body = $("updBody"); body.textContent = "";
  body.append(el("p", {}, updTr("控制台可以每天最多一次连到 GitHub（api.github.com），只读本软件最新发布的版本号和说明，不发送你的数据或个人信息。不检查也完全不影响使用，随时可以在“帮助 → 检查更新”里手动查。")));
  const more = el("button", { type: "button", class: "btn-small" }, updTr("隐私与联网说明"));
  more.onclick = () => { if (typeof privacyOpen === "function") privacyOpen(); };
  const yes = el("button", { type: "button", class: "btn-small primary" }, updTr("自动检查（每天最多一次）"));
  const no = el("button", { type: "button", class: "btn-small" }, updTr("不用，我自己检查"));
  const answer = async (auto) => {
    yes.disabled = no.disabled = true;
    try { await post("/api/update/settings", { auto }); } catch (e) { /* 下次再问 */ }
    m.classList.add("hidden");
    if (auto) updCheck(false, false);
  };
  yes.onclick = () => answer(true);
  no.onclick = () => answer(false);
  const acts = el("div", { class: "actions" }); acts.append(yes, no, more);
  body.append(acts);
}

function updRender(r, msg) {
  const body = $("updBody");
  if (!body) return;
  if ($("updTitle")) $("updTitle").textContent = updTr("检查更新");
  body.textContent = "";
  if (msg) { body.append(el("p", { class: "msg" }, msg)); }
  if (r) {
    const st = el("p", { class: r.status === "update" ? "msg ok" : (r.status === "error" ? "msg err" : "msg") }, r.text || "");
    body.append(st);
    const t = el("table", { class: "kv" });
    const row = (k, v) => { const tr_ = el("tr"); tr_.append(el("th", {}, k), el("td", {}, v)); t.append(tr_); };
    row("当前版本", r.current || "—");
    if (r.latest) row("最新发布版本", r.latest + (r.published ? `（${r.published}）` : ""));
    body.append(t);
    if (r.notes) body.append(el("p", { class: "small" }, r.notes));
    if (r.status === "update" || r.status === "latest") {
      const a = el("a", { href: r.url || r.releases_url, target: "_blank", rel: "noopener noreferrer" }, "打开发布页（下载新版安装包）");
      body.append(el("p"), a);
    }
    if (r.status === "no_release") body.append(el("p", { class: "small" }, "开发者在 GitHub 上发布正式版本后，这里会提醒你。"));
  }
  const lab = el("label", { class: "chk" });
  const cb = el("input", { type: "checkbox", id: "updAuto" });
  cb.checked = !!(r && r.auto === true);
  cb.onchange = async () => { try { await post("/api/update/settings", { auto: cb.checked }); } catch (e) { /* 忽略 */ } };
  lab.append(cb, document.createTextNode(" 自动检查更新（每天最多一次，只读 GitHub 的公开发布信息）"));
  const again = el("button", { type: "button", class: "btn-small" }, "重新检查");
  again.onclick = () => updCheck(true, true);
  body.append(el("p"), lab, el("div", { class: "actions" }));
  body.lastChild.append(again);
}

function updBadge(r) {
  const bar = document.querySelector(".topactions");
  let b = $("updBadge");
  if (!r || r.status !== "update") { if (b) b.remove(); return; }
  if (!bar) return;
  if (!b) {
    b = el("button", { type: "button", class: "btn-small primary", id: "updBadge" });
    b.onclick = () => { updBox().classList.remove("hidden"); updRender(UPD.last); };
    bar.prepend(b);
  }
  b.textContent = `有新版本 ${r.latest}`;
  b.title = "点开看发布说明和下载链接";
}

// 新手引导正在进行时先不问（H326：两个弹层同时出现、互相盖住，询问里的链接点不到）；引导结束后再问
function updAskWhenFree() {
  if (typeof tourActive === "function" && tourActive()) {
    document.addEventListener("tourend", () => updAsk(), { once: true });
    return;
  }
  updAsk();
}

async function updCheck(force, show) {
  if (show) { updBox().classList.remove("hidden"); updRender(null, "正在检查……"); }
  try {
    const r = await post("/api/update/check", { force: !!force });
    UPD.last = r;
    if (r.status === "ask" && !show) { updAskWhenFree(); return r; }
    updBadge(r);
    if (show) updRender(r);
    return r;
  } catch (e) {
    if (show) updRender(null, "检查失败：" + e.message);
    return null;
  }
}

function updInit() {
  const menu = $("helpMenu");
  if (menu && !$("updMenuItem")) {
    const it = el("button", { type: "button", role: "menuitem", id: "updMenuItem" }, "检查更新");
    it.onclick = () => updCheck(true, true);
    menu.append(it);
  }
  setTimeout(() => updCheck(false, false), 4000);
}

if (typeof document !== "undefined" && typeof module === "undefined") {
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", updInit);
  else updInit();
}
if (typeof module !== "undefined") module.exports = { updCheck, updRender };
