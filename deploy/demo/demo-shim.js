// SPC 科研控制台 · 在线演示的“垫片”：让同一套网页界面不需要本机服务也能运行。
//
// 原理：页面里所有对 /api/... 的请求（fetch、sendBeacon）都在这里被拦下，转给一个后台 Web Worker；
// Worker 里用 Pyodide（浏览器里的 Python，自带 numpy）运行控制台原样的 Python 代码，
// 按网址调用 server.py 里的同一批处理函数，再把结果当作普通的网络响应交回页面。
// 计算在后台线程里进行，页面不会卡住；数据只在这个浏览器标签页里，刷新即清空。
//
// 本文件必须在其他脚本之前加载（构建脚本 deploy/demo/build_demo.py 会把它插到 index.html 最前面）。
// 配置来自同目录的 demo-config.js：window.SPC_DEMO_CONFIG = {pyodide, routes: {post, get}, repo, built}。
"use strict";
(function () {
  const CFG = window.SPC_DEMO_CONFIG || {};
  const here = (document.currentScript && document.currentScript.src) || location.href;
  const BANNER = "在线演示：数据只存在你的浏览器里，刷新即清空；AI 功能需要在本机版使用";
  // 页面所在目录（GitHub Pages 上是 /spc-research-studio/），用来识别带完整地址的 /api 请求
  const BASE = new URL(".", location.href).pathname;

  // ------------------------------------------------------------------ 后台计算线程
  let worker = null, nextId = 1, bootError = null;
  const pending = new Map();
  const waiters = [];
  let ready = false;

  function startWorker() {
    try {
      worker = new Worker(new URL("demo-worker.js", here), { type: "module" });
    } catch (e) {
      fatal("这个浏览器不支持后台计算线程（需要较新的 Chrome、Edge、Safari 或 Firefox）：" + e.message);
      return;
    }
    worker.onmessage = (ev) => {
      const m = ev.data || {};
      if (m.type === "progress") { overlayText(m.text); return; }
      if (m.type === "ready") { ready = true; hideOverlay(); waiters.splice(0).forEach(fn => fn()); return; }
      if (m.type === "fatal") { fatal(m.text); return; }
      const p = pending.get(m.id);
      if (!p) return;
      pending.delete(m.id);
      p(m);
    };
    worker.onerror = (e) => fatal("计算引擎没能启动：" + (e.message || "未知错误"));
    worker.postMessage({ type: "init", pyodide: CFG.pyodide, bundle: new URL("spc_demo_bundle.zip", here).href });
  }

  function call(method, path, body, filename) {
    if (bootError) return Promise.resolve({ status: 503, text: JSON.stringify({ error: bootError }) });
    return new Promise((resolve) => {
      const id = nextId++;
      pending.set(id, resolve);
      const msg = { id, method, path, body, filename: filename || "" };
      // Worker 自己会等计算引擎准备好再处理；文件内容直接转交，不复制
      worker.postMessage(msg, body instanceof Uint8Array ? [body.buffer] : []);
    });
  }

  // ------------------------------------------------------------------ 识别 /api 请求
  function apiPath(input) {
    let s = typeof input === "string" ? input : (input && (input.url || String(input))) || "";
    if (s.startsWith("/api/")) return s;
    try {
      const u = new URL(s, location.href);
      if (u.origin !== location.origin) return null;
      if (u.pathname.startsWith(BASE + "api/")) return "/" + u.pathname.slice(BASE.length) + u.search;
      if (u.pathname.startsWith("/api/")) return u.pathname + u.search;
    } catch (e) { /* 不是网址 */ }
    return null;
  }

  function header(headers, name) {
    if (!headers) return "";
    if (typeof headers.get === "function") return headers.get(name) || "";
    const k = Object.keys(headers).find(h => h.toLowerCase() === name.toLowerCase());
    return k ? String(headers[k]) : "";
  }

  async function bodyOf(b) {
    if (b === undefined || b === null) return null;
    if (typeof b === "string") return b;
    if (b instanceof Blob) return new Uint8Array(await b.arrayBuffer());
    if (b instanceof ArrayBuffer) return new Uint8Array(b.slice(0));
    if (ArrayBuffer.isView(b)) return new Uint8Array(b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength));
    return String(b);
  }

  const realFetch = window.fetch.bind(window);
  window.fetch = async function (input, init) {
    const path = apiPath(input);
    if (path === null) return realFetch(input, init);
    init = init || {};
    let method = (init.method || (input && input.method) || "GET").toUpperCase();
    let body = init.body;
    let headers = init.headers || (input && input.headers);
    if (body === undefined && input instanceof Request && method !== "GET") body = await input.arrayBuffer();
    body = await bodyOf(body);
    let filename = "";
    if (path.split("?")[0] === "/api/data/upload") {
      try { filename = decodeURIComponent(header(headers, "X-Filename")); } catch (e) { filename = ""; }
      if (typeof body === "string") body = new TextEncoder().encode(body);
    } else if (body instanceof Uint8Array) {
      body = new TextDecoder().decode(body);
    }
    const r = await call(method, path, body, filename);
    return new Response(r.text, { status: r.status, headers: { "Content-Type": "application/json; charset=utf-8" } });
  };

  if (navigator.sendBeacon) {
    const realBeacon = navigator.sendBeacon.bind(navigator);
    navigator.sendBeacon = function (url, data) {
      const path = apiPath(url);
      if (path === null) return realBeacon(url, data);
      bodyOf(data).then(b => call("POST", path, b instanceof Uint8Array ? new TextDecoder().decode(b) : b, ""));
      return true;
    };
  }

  // ------------------------------------------------------------------ 横幅和加载提示
  let overlay = null;
  function ensureUI() {
    if (!document.body) return false;
    if (!document.getElementById("spcDemoBanner")) {
      const bar = document.createElement("div");
      bar.id = "spcDemoBanner";
      bar.setAttribute("role", "status");
      bar.style.cssText = "position:fixed;left:0;right:0;bottom:0;z-index:9999;background:#fff7e6;color:#5c3d00;" +
        "border-top:1px solid #f0c36d;font:13px/1.5 system-ui,sans-serif;padding:6px 40px 6px 12px;text-align:center";
      bar.textContent = BANNER + "。";
      if (CFG.repo) {
        const a = document.createElement("a");
        a.href = CFG.repo; a.target = "_blank"; a.rel = "noopener"; a.textContent = "下载本机版";
        a.style.cssText = "margin-left:6px;color:#8a5a00";
        bar.append(a);
      }
      const x = document.createElement("button");
      x.type = "button"; x.textContent = "×"; x.title = "收起";
      x.style.cssText = "position:absolute;right:8px;top:2px;border:0;background:none;font-size:18px;cursor:pointer;color:#8a5a00";
      x.onclick = () => bar.remove();
      bar.append(x);
      document.body.append(bar);
    }
    if (!ready && !overlay) {
      overlay = document.createElement("div");
      overlay.id = "spcDemoLoading";
      overlay.style.cssText = "position:fixed;right:16px;top:16px;z-index:10000;max-width:360px;background:#fff;" +
        "border:1px solid #cfd8d1;border-radius:8px;box-shadow:0 4px 18px rgba(0,0,0,.12);padding:12px 14px;" +
        "font:13px/1.6 system-ui,sans-serif;color:#24312a";
      overlay.innerHTML = "<b>正在浏览器里准备计算引擎…</b><div class='t'>第一次打开要下载约 15 MB，通常 10–40 秒；之后会快很多。</div>";
      document.body.append(overlay);
    }
    return true;
  }
  function overlayText(t) {
    if (!ensureUI() || !overlay) return;
    const d = overlay.querySelector(".t"); if (d) d.textContent = t;
  }
  function hideOverlay() { if (overlay) { overlay.remove(); overlay = null; } }
  function fatal(text) {
    bootError = "在线演示的计算引擎没能启动：" + text + "。请检查网络后刷新页面，或下载本机版使用。";
    if (ensureUI() && overlay) {
      overlay.style.borderColor = "#e5a1a1";
      overlay.innerHTML = "";
      const b = document.createElement("b"); b.textContent = "计算引擎没能启动";
      const d = document.createElement("div"); d.textContent = bootError;
      overlay.append(b, d);
    }
    pending.forEach(resolve => resolve({ status: 503, text: JSON.stringify({ error: bootError }) }));
    pending.clear();
    waiters.splice(0).forEach(fn => fn());
  }

  window.SPC_DEMO = { ready: () => ready ? Promise.resolve() : new Promise(r => waiters.push(r)), call };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", ensureUI);
  else ensureUI();
  startWorker();
})();
