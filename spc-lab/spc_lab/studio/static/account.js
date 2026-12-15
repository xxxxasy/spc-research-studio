"use strict";
// 账号与安全（见 spc_lab/studio/auth.py）：
// 1. 给页面里所有发往本站 /api/ 的 POST 请求自动加上 X-CSRF-Token 头（common.js 的 post()、上传文件等都不用改）；
//    登录过期时（401）转到登录页。要放在其他脚本之前加载。
// 2. 顶栏加一个“账号”按钮（显示是否登录、数据是否加密），菜单里有“账号与安全”和“退出登录”。
// 3. 在“研究档案”页末尾加“账号与安全”：设置密码并加密、修改密码、重新生成恢复密钥、取消密码、退出登录。
// 在线演示（浏览器里运行）没有这些接口：取状态失败时什么都不显示。
(function () {
  const origFetch = window.fetch.bind(window);
  let csrf = null, csrfWait = null, STATUS = null;
  const lang = () => { try { return typeof LANG !== "undefined" ? LANG : (localStorage.getItem("spc-lang") === "en" ? "en" : "zh"); } catch (e) { return "zh"; } };
  const t = (zh, en) => (lang() === "en" ? en : zh);

  function isApi(url) {
    try { const u = new URL(url, location.href); return u.origin === location.origin && u.pathname.startsWith("/api/"); }
    catch (e) { return false; }
  }
  function token(force) {
    if (csrf !== null && !force) return Promise.resolve(csrf);
    if (!csrfWait || force) {
      csrfWait = origFetch("/api/auth/csrf", { credentials: "same-origin" })
        .then((r) => (r.ok ? r.json() : {})).then((j) => { csrf = (j && j.csrf) || ""; csrfWait = null; return csrf; })
        .catch(() => { csrfWait = null; csrf = ""; return ""; });
    }
    return csrfWait;
  }
  let leaving = false;
  function toLogin() { if (!leaving) { leaving = true; location.assign("/login"); } }
  function watch401(r, url) {
    if (r.status === 401 && isApi(url) && !new URL(url, location.href).pathname.startsWith("/api/auth/")) {
      r.clone().json().then((j) => { if (j && j.login) toLogin(); }).catch(() => {});
    }
  }
  window.fetch = async function (input, init) {
    const url = typeof input === "string" ? input : (input && input.url) || String(input);
    const method = String((init && init.method) || (input && input.method) || "GET").toUpperCase();
    if (method !== "POST" || !isApi(url)) { const r = await origFetch(input, init); watch401(r, url); return r; }
    const send = async (force) => {
      const tok = await token(force);
      const opts = Object.assign({}, init || {});
      const h = new Headers((init && init.headers) || (input && input.headers) || {});
      if (tok) h.set("X-CSRF-Token", tok);
      opts.headers = h;
      opts.credentials = "same-origin";
      return origFetch(input, opts);
    };
    let r = await send(false);
    if (r.status === 403) {
      const j = await r.clone().json().catch(() => ({}));
      if (j && j.csrf) r = await send(true);   // 服务器重启或令牌换过：取新令牌再试一次
    }
    watch401(r, url);
    return r;
  };

  // sendBeacon 不能带自定义头：登录后改用带 CSRF 头的 fetch(keepalive)，离开页面时照样送达
  if (navigator.sendBeacon) {
    const realBeacon = navigator.sendBeacon.bind(navigator);
    navigator.sendBeacon = function (url, data) {
      if (csrf && isApi(url)) {
        try {
          const headers = data && data.type ? { "Content-Type": data.type } : {};
          window.fetch(url, { method: "POST", body: data, keepalive: true, headers }).catch(() => {});
          return true;
        } catch (e) { /* 退回原来的 sendBeacon */ }
      }
      return realBeacon(url, data);
    };
  }

  async function call(url, body) {
    const r = await window.fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.error || t("服务器返回 ", "Server returned ") + r.status);
    return j;
  }
  const mk = (tag, attrs, text) => { const e = document.createElement(tag); for (const [k, v] of Object.entries(attrs || {})) e.setAttribute(k, v); if (text !== undefined) e.textContent = text; return e; };

  // ------------------------------------------------------------------ 顶栏按钮
  function renderTop() {
    const bar = document.querySelector(".topactions");
    if (!bar || !STATUS) return;
    let wrap = document.getElementById("acctWrap");
    if (!wrap) {
      wrap = mk("span", { id: "acctWrap", style: "position:relative;display:inline-flex" });
      bar.insertBefore(wrap, bar.firstChild);
    }
    wrap.textContent = "";
    const s = STATUS;
    const label = s.logged_in ? (s.mode === "multiuser" ? s.username : t("已登录", "Signed in")) : t("账号与安全", "Account & security");
    const lock = s.encrypted ? t("（已加密）", " (encrypted)") : t("（未加密）", " (not encrypted)");
    const btn = mk("button", { class: "btn-small", type: "button", id: "acctBtn", "aria-haspopup": "true",
      title: s.encrypted ? t("个人数据已加密保存", "Personal data is stored encrypted")
        : (s.crypto_note || t("数据未加密：在“研究档案 → 账号与安全”里设置密码后加密", "Data is not encrypted: set a password under Research profile → Account & security")) }, label + lock);
    const menu = mk("div", { class: "hidden", role: "menu", style: "position:absolute;right:0;top:110%;background:#fff;border:1px solid var(--line);border-radius:8px;box-shadow:var(--shadow);padding:6px;z-index:20;min-width:150px;display:flex;flex-direction:column;gap:4px" });
    const go = mk("button", { class: "btn-small", type: "button", role: "menuitem" }, t("账号与安全", "Account & security"));
    go.onclick = () => { menu.classList.add("hidden"); openSettings(); };
    menu.append(go);
    if (s.logged_in) {
      const out = mk("button", { class: "btn-small", type: "button", role: "menuitem" }, t("退出登录", "Sign out"));
      out.onclick = logout;
      menu.append(out);
    }
    btn.onclick = (ev) => { ev.stopPropagation(); menu.classList.toggle("hidden"); };
    document.addEventListener("click", () => menu.classList.add("hidden"));
    wrap.append(btn, menu);
    const foot = document.querySelector(".sidefoot");
    if (foot && s.mode === "multiuser") foot.textContent = t("服务器版：登录后只看到自己的数据，个人数据按账号加密保存。", "Server edition: each account sees only its own data, stored encrypted per account.");
  }

  function openSettings() {
    if (typeof goPage === "function") goPage("profile"); else location.hash = "#profile";
    setTimeout(() => { const b = document.getElementById("accountBox"); if (b) b.scrollIntoView({ behavior: "smooth", block: "start" }); }, 60);
  }

  async function logout() {
    try { await call("/api/auth/logout", {}); } catch (e) { /* 会话已经失效也算退出 */ }
    if (STATUS && STATUS.mode === "multiuser") {   // 共用电脑：清掉本账号留在浏览器里的页面设置和报告
      try { for (const k of Object.keys(localStorage)) if (k.startsWith("spc-") && k !== "spc-lang") localStorage.removeItem(k); } catch (e) { /* 忽略 */ }
      try { sessionStorage.clear(); } catch (e) { /* 忽略 */ }
    }
    location.assign("/login");
  }

  // ------------------------------------------------------------------ “研究档案”页里的“账号与安全”
  function field(box, id, label, type) {
    box.append(mk("label", { for: id }, label));
    const i = mk("input", { id, type: type || "password", autocomplete: type === "text" ? "off" : "new-password", maxlength: "256" });
    box.append(i);
    return i;
  }
  function form(title, note) {
    const f = mk("div", { class: "panel", style: "margin-top:10px" });
    f.append(mk("h3", { style: "margin:0 0 4px;font-size:15px" }, title));
    if (note) f.append(mk("p", { class: "msg", style: "margin:0 0 6px" }, note));
    return f;
  }
  function msgEl(box) { const m = mk("div", { class: "msg", role: "status" }); box.append(m); return m; }
  function setMsg(m, text, err) { m.textContent = text || ""; m.className = "msg" + (err ? " err" : ""); }

  function showRecovery(box, key, after) {
    box.textContent = "";
    box.append(mk("h3", { style: "margin:0 0 4px;font-size:15px" }, t("请保存恢复密钥（只显示这一次）", "Save your recovery key (shown only once)")));
    box.append(mk("p", { class: "msg" }, t("忘记密码时用它重设密码。密码和恢复密钥都丢了，加密的数据就无法恢复。请抄下来或存进密码管理器，不要和电脑放在一起。",
      "Use it to reset a forgotten password. If both are lost, encrypted data cannot be recovered. Write it down or keep it in a password manager, not on this computer.")));
    box.append(mk("pre", { style: "white-space:pre-wrap;word-break:break-all;background:var(--mint2);border:1px dashed var(--green);border-radius:8px;padding:10px;user-select:all;font-size:14px" }, key));
    const copy = mk("button", { class: "btn-small", type: "button" }, t("复制", "Copy"));
    box.append(copy);
    const m = msgEl(box);
    copy.onclick = () => navigator.clipboard.writeText(key).then(() => setMsg(m, t("已复制", "Copied")), () => setMsg(m, t("浏览器不允许复制，请手动选中后复制", "Copy is blocked; select and copy manually"), true));
    const lab = mk("label", { style: "display:flex;gap:6px;align-items:center" });
    const ck = mk("input", { type: "checkbox", style: "width:auto" });
    lab.append(ck, mk("span", {}, t("我已把恢复密钥保存在安全的地方", "I have saved the recovery key somewhere safe")));
    const ok = mk("button", { class: "primary", type: "button", disabled: "" }, t("完成", "Done"));
    ck.onchange = () => { ok.disabled = !ck.checked; };
    ok.onclick = after;
    box.append(lab, ok);
  }

  function renderSettings() {
    const sec = document.getElementById("tab-profile");
    if (!sec || !STATUS) return;
    let box = document.getElementById("accountBox");
    if (!box) { box = mk("div", { id: "accountBox", class: "panel", style: "margin-top:18px" }); sec.append(box); }
    box.textContent = "";
    const s = STATUS;
    box.append(mk("h2", {}, t("账号与安全", "Account & security")));
    const state = mk("p", { style: "margin:4px 0 8px" });
    if (s.mode === "multiuser") {
      state.textContent = t(`服务器版。当前账号：${s.username}。`, `Server edition. Signed in as ${s.username}. `) +
        (s.encrypted ? t("你的个人数据按账号加密存放在服务器上（AES-256-GCM），密钥由你的密码解开，只在你登录期间留在服务器内存里。",
          "Your data is stored encrypted on the server (AES-256-GCM); the key is unlocked by your password and stays in server memory only while you are signed in.")
          : t("此环境缺少加密组件，数据未加密。", "This environment lacks the encryption component; data is not encrypted."));
    } else if (s.password_set) {
      state.textContent = t("已设置密码，打开控制台需要登录。", "A password is set; the console asks you to sign in. ") +
        (s.encrypted ? t(`个人数据已加密（AES-256-GCM），存在 ${s.data_dir}。`, `Personal data in ${s.data_dir} is encrypted (AES-256-GCM).`)
          : t("此环境缺少加密组件，数据未加密。", "This environment lacks the encryption component; data is not encrypted."));
    } else {
      state.textContent = t(`数据未加密：研究笔记本、数据集库、文献卡片、AI 设置（含密钥）等以普通文件存在 ${s.data_dir}，能读这台电脑文件的人或程序都能看到。设置密码后，打开控制台要先登录，这些文件同时加密。`,
        `Data is not encrypted: notebook, dataset library, literature cards and AI settings (including the API key) are plain files in ${s.data_dir}. Set a password to require sign-in and encrypt them.`);
      state.className = "msg warn";
    }
    box.append(state);

    if (s.mode === "local" && !s.password_set) {
      const f = form(s.crypto_available ? t("设置密码并加密", "Set a password and encrypt") : t("设置密码", "Set a password"),
        s.crypto_available ? t("设置后会显示一次恢复密钥。密码和恢复密钥都丢了，加密的数据就无法恢复。", "A recovery key is shown once. If both the password and the key are lost, encrypted data cannot be recovered.")
          : t("此环境缺少加密组件：设置密码只会要求登录，数据未加密。", "No encryption component here: a password only requires sign-in; data is not encrypted."));
      const p1 = field(f, "acNew1", t(`新密码（至少 ${s.min_password} 个字符）`, `New password (at least ${s.min_password} characters)`));
      const p2 = field(f, "acNew2", t("再输一次", "Repeat"));
      const b = mk("button", { class: "primary", type: "button", style: "margin-top:10px" }, s.crypto_available ? t("设置密码并加密", "Set password and encrypt") : t("设置密码", "Set password"));
      const m = msgEl(f);
      b.onclick = async () => {
        if (p1.value !== p2.value) return setMsg(m, t("两次输入的密码不一样", "The passwords do not match"), true);
        b.disabled = true; setMsg(m, t("正在设置并加密现有数据……", "Setting the password and encrypting existing data…"));
        try {
          const j = await call("/api/auth/setup", { password: p1.value });
          p1.value = p2.value = "";
          showRecovery(f, j.recovery_key, () => location.reload());
        } catch (e) { setMsg(m, e.message, true); b.disabled = false; }
      };
      f.append(b);
      box.append(f);
      return;
    }

    // 已登录：修改密码
    const cf = form(t("修改密码", "Change password"), t("数据不需要重新加密；其他已登录的窗口会被退出。", "Data is not re-encrypted; other signed-in windows are signed out."));
    const o = field(cf, "acOld", t("原密码", "Current password"));
    o.setAttribute("autocomplete", "current-password");
    const n1 = field(cf, "acPw1", t(`新密码（至少 ${s.min_password} 个字符）`, `New password (at least ${s.min_password} characters)`));
    const n2 = field(cf, "acPw2", t("再输一次新密码", "Repeat new password"));
    const cb = mk("button", { type: "button", style: "margin-top:10px" }, t("修改密码", "Change password"));
    const cm = msgEl(cf);
    cb.onclick = async () => {
      if (n1.value !== n2.value) return setMsg(cm, t("两次输入的新密码不一样", "The new passwords do not match"), true);
      cb.disabled = true;
      try { await call("/api/auth/change_password", { old_password: o.value, new_password: n1.value }); o.value = n1.value = n2.value = ""; setMsg(cm, t("密码已修改", "Password changed")); }
      catch (e) { setMsg(cm, e.message, true); } finally { cb.disabled = false; }
    };
    cf.append(cb);
    box.append(cf);

    // 重新生成恢复密钥
    const rf = form(t("重新生成恢复密钥", "New recovery key"), t("旧的恢复密钥立即作废。", "The old recovery key stops working immediately."));
    const rp = field(rf, "acRk", t("当前密码", "Current password"));
    rp.setAttribute("autocomplete", "current-password");
    const rb = mk("button", { type: "button", style: "margin-top:10px" }, t("生成新的恢复密钥", "Generate a new recovery key"));
    const rm = msgEl(rf);
    rb.onclick = async () => {
      rb.disabled = true;
      try { const j = await call("/api/auth/recovery_key", { password: rp.value }); rp.value = ""; showRecovery(rf, j.recovery_key, () => renderSettings()); }
      catch (e) { setMsg(rm, e.message, true); rb.disabled = false; }
    };
    rf.append(rb);
    box.append(rf);

    // 本机：取消密码
    if (s.mode === "local") {
      const df = form(t("取消密码", "Remove password"), t("把加密的个人数据解密成普通文件，以后打开控制台不再需要登录。", "Decrypts personal data back to plain files; the console no longer asks for a sign-in."));
      const dp = field(df, "acOff", t("当前密码", "Current password"));
      dp.setAttribute("autocomplete", "current-password");
      const db = mk("button", { type: "button", style: "margin-top:10px" }, t("取消密码并解密", "Remove password and decrypt"));
      const dm = msgEl(df);
      db.onclick = async () => {
        if (!confirm(t("确定取消密码吗？个人数据会解密成普通文件。", "Remove the password? Personal data will be decrypted to plain files."))) return;
        db.disabled = true; setMsg(dm, t("正在解密……", "Decrypting…"));
        try { await call("/api/auth/disable", { password: dp.value }); dp.value = ""; location.reload(); }
        catch (e) { setMsg(dm, e.message, true); db.disabled = false; }
      };
      df.append(db);
      box.append(df);
    }
    const out = mk("button", { type: "button", style: "margin-top:12px" }, t("退出登录", "Sign out"));
    out.onclick = logout;
    box.append(out);
  }

  function render() { renderTop(); renderSettings(); }

  async function init() {
    try {
      const r = await origFetch("/api/auth/status", { credentials: "same-origin" });
      if (!r.ok) return;                       // 在线演示（浏览器里运行）没有账号功能
      STATUS = await r.json();
      if (!STATUS || !STATUS.mode || STATUS.demo && STATUS.mode !== "multiuser") { STATUS = null; return; }
      if (STATUS.login_required && !STATUS.logged_in) return toLogin();
      render();
      const lb = document.getElementById("langBtn");
      if (lb) lb.addEventListener("click", () => setTimeout(render, 0));
    } catch (e) { /* 取不到状态时不显示账号功能 */ }
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init); else init();
  window.spcAccount = { refresh: init };
})();
