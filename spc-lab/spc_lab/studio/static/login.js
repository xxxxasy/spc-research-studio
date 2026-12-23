"use strict";
// 登录页（/login）：登录、注册（服务器多用户模式）、用恢复密钥重设密码。密码只通过 HTTPS/本机请求体发给服务器，不放进网址。
(function () {
  const $ = (id) => document.getElementById(id);
  let LANG = (() => { try { return localStorage.getItem("spc-lang") === "en" ? "en" : "zh"; } catch (e) { return "zh"; } })();
  const t = (zh, en) => (LANG === "en" ? en : zh);
  let STATUS = {};

  function applyLang() {
    document.documentElement.lang = LANG === "en" ? "en" : "zh-CN";
    document.title = t("登录 · SPC 科研控制台", "Sign in · SPC Research Console");
    for (const n of document.querySelectorAll("[data-zh]")) n.textContent = LANG === "en" ? n.dataset.en : n.dataset.zh;
    $("langBtn").textContent = LANG === "en" ? "中文" : "English";
    describe();
  }

  function describe() {
    const s = STATUS;
    if (s.mode === "multiuser") {
      $("modeLine").textContent = t("服务器版：登录后只看到自己的数据", "Server edition: each account sees only its own data");
      $("privacyNote").textContent = s.crypto_available
        ? t("你的数据按账号加密存放在服务器上，密钥由你的密码解开、只在你登录期间留在服务器内存里。请只在 https 网址上登录。",
            "Your data is stored encrypted per account; the key is unlocked by your password and kept in server memory only while you are signed in. Only sign in over https.")
        : t("此环境缺少加密组件，数据未加密。", "This environment lacks the encryption component; data is not encrypted.");
    } else {
      $("modeLine").textContent = t("本机版", "Desktop edition");
      $("privacyNote").textContent = s.encrypted
        ? t("这台电脑上的个人数据已加密，登录后才能打开。", "Personal data on this computer is encrypted and opens after you sign in.")
        : (s.crypto_available ? "" : t("此环境缺少加密组件，数据未加密。", "This environment lacks the encryption component; data is not encrypted."));
    }
  }

  function show(view) {
    for (const v of ["login", "register", "recover", "key", "none"]) $("view-" + v).classList.toggle("hidden", v !== view);
    for (const b of document.querySelectorAll("#tabs button")) b.classList.toggle("on", b.dataset.view === view);
    $("tabs").classList.toggle("hidden", view === "key" || view === "none");
    say("");
  }

  function say(text, err) { const m = $("msg"); m.textContent = text || ""; m.className = "msg" + (err ? " err" : ""); }

  async function call(url, body) {
    const r = await fetch(url, { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.error || t("服务器返回 ", "Server returned ") + r.status);
    return j;
  }

  function busy(form, on) { for (const b of form.querySelectorAll("button")) b.disabled = on; }

  function done(j) {
    if (j.recovery_key) {
      $("recKey").textContent = j.recovery_key;
      show("key");
      return;
    }
    location.replace("/");
  }

  $("view-login").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const f = ev.currentTarget; busy(f, true); say(t("正在登录……", "Signing in…"));
    try {
      const j = await call("/api/auth/login", { username: $("lUser").value.trim(), password: $("lPass").value });
      $("lPass").value = "";
      done(j);
    } catch (e) { say(e.message, true); } finally { busy(f, false); }
  });

  $("view-register").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const f = ev.currentTarget;
    if ($("rPass").value !== $("rPass2").value) return say(t("两次输入的密码不一样", "The passwords do not match"), true);
    busy(f, true); say(t("正在注册……", "Creating account…"));
    try {
      const j = await call("/api/auth/register", { username: $("rUser").value.trim(), password: $("rPass").value, invite: $("rInvite").value.trim() });
      $("rPass").value = $("rPass2").value = "";
      done(j);
    } catch (e) { say(e.message, true); } finally { busy(f, false); }
  });

  $("view-recover").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const f = ev.currentTarget;
    if ($("cPass").value !== $("cPass2").value) return say(t("两次输入的新密码不一样", "The new passwords do not match"), true);
    busy(f, true); say(t("正在重设……", "Resetting…"));
    try {
      const j = await call("/api/auth/recover", { username: $("cUser").value.trim(), recovery_key: $("cKey").value, new_password: $("cPass").value });
      $("cKey").value = $("cPass").value = $("cPass2").value = "";
      done(j);
    } catch (e) { say(e.message, true); } finally { busy(f, false); }
  });

  for (const b of document.querySelectorAll("#tabs button")) b.addEventListener("click", () => show(b.dataset.view));
  $("keySaved").addEventListener("change", () => { $("keyDone").disabled = !$("keySaved").checked; });
  $("keyDone").addEventListener("click", () => location.replace("/"));
  $("copyKey").addEventListener("click", async () => {
    try { await navigator.clipboard.writeText($("recKey").textContent); say(t("已复制", "Copied")); }
    catch (e) { say(t("浏览器不允许复制，请手动选中后复制", "Copy is blocked by the browser; select the key and copy it manually"), true); }
  });
  $("langBtn").addEventListener("click", () => {
    LANG = LANG === "en" ? "zh" : "en";
    try { localStorage.setItem("spc-lang", LANG); } catch (e) { /* 只在本页生效 */ }
    applyLang();
  });

  fetch("/api/auth/status", { credentials: "same-origin" }).then((r) => r.json()).then((s) => {
    STATUS = s || {};
    if (STATUS.logged_in) return location.replace("/");
    const multi = STATUS.mode === "multiuser";
    $("userRow").classList.toggle("hidden", !multi);
    $("recUserRow").classList.toggle("hidden", !multi);
    $("lUser").required = multi; $("cUser").required = multi;
    const reg = multi && STATUS.registration !== "closed";
    document.querySelector('#tabs [data-view="register"]').classList.toggle("hidden", !reg);
    $("inviteRow").classList.toggle("hidden", STATUS.registration !== "invite");
    $("rInvite").required = STATUS.registration === "invite";
    applyLang();
    if (!multi && !STATUS.password_set) show("none");
    else (multi ? $("lUser") : $("lPass")).focus();
  }).catch(() => { applyLang(); say(t("连不上控制台，请确认它还在运行", "Cannot reach the console; make sure it is running"), true); });
})();
