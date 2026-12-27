"use strict";
// 启动时后台载入（保存过的数据集、自定义统计量、本机插件）的进度：
// 服务器先开始应答、窗口先出来，这里在顶栏下面显示“正在载入你保存的数据集”，载完自动刷新数据集列表；某一项没载入就说清是哪一项。
// 另外把网页自己的载入计时（首字节、页面结构、脚本运行完、数据集显示）报回服务器，写进桌面版日志，排查“打开很慢”用。
(function () {
  const T = (zh, en) => (typeof zhEn === "function" ? zhEn(zh, en) : zh);
  const now = () => (performance.now() / 1000);
  const timing = { phase: "scripts", scripts_done: +now().toFixed(2) };
  try {
    const nav = performance.getEntriesByType("navigation")[0];
    if (nav) { timing.first_byte = +(nav.responseStart / 1000).toFixed(2); timing.dom_ready = +(nav.domContentLoadedEventEnd / 1000 || now()).toFixed(2); }
  } catch (e) { /* 旧浏览器没有这些计时 */ }

  function resources() {
    try {
      const rs = performance.getEntriesByType("resource");
      return { n_resources: rs.length,
        slowest: rs.slice().sort((a, b) => b.duration - a.duration).slice(0, 5).map(r => ({ name: (r.name.split("?")[0].split("/").pop() || r.name).slice(0, 60), ms: Math.round(r.duration) })) };
    } catch (e) { return {}; }
  }
  function report(extra) {
    try {
      fetch("/api/startup/timing", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(Object.assign({}, timing, resources(), extra || {})) }).then(r => r.text()).catch(() => {});   // 把应答读完：不读的话浏览器一直把这个请求当成没结束
    } catch (e) { /* 计时报不回去不影响使用 */ }
  }

  let note = null;
  function show(text, kind) {
    if (!note) {
      note = document.createElement("div");
      note.id = "startupNote";
      note.className = "msg" + (kind ? " " + kind : "");
      note.setAttribute("role", "status");
      note.setAttribute("aria-live", "polite");
      note.setAttribute("data-noi18n", "");
      note.style.cssText = "margin:8px var(--page-pad-x, 34px) 0;padding:6px 12px;font-size:13px;";
      const main = document.getElementById("main");
      if (main && main.parentNode) main.parentNode.insertBefore(note, main); else document.body.prepend(note);
    }
    note.className = "msg" + (kind ? " " + kind : "");
    note.textContent = text;
  }
  function hide() { if (note) { note.remove(); note = null; } }

  let shownLoading = false;
  async function poll() {
    let st;
    try {
      const r = await fetch("/api/startup", { cache: "no-store" });
      if (!r.ok) return;           // 旧服务器没有这个接口：什么也不显示
      st = await r.json();
    } catch (e) { setTimeout(poll, 1000); return; }
    if (st.loading) {
      shownLoading = true;
      const cur = st.current === "我的数据集" ? T("正在载入你保存的数据集", "Loading your saved datasets")
        : T("正在载入", "Loading") + (st.current ? T("：", ": ") + (typeof tr === "function" ? tr(st.current) : st.current) : "");
      show(`${cur}……${T("（已用", " (")}${Math.round(st.seconds)}${T(" 秒）", " s so far)")}${T("这时也可以先用别的功能。", " You can use other features meanwhile.")}`);
      setTimeout(poll, 400);
      return;
    }
    if (shownLoading) {
      try { if (typeof refreshDatasets === "function") await refreshDatasets(); } catch (e) { console.warn("刷新数据集列表", e); }
      timing.datasets_done = +now().toFixed(2);
      report({ phase: "datasets" });
    }
    if (st.errors && st.errors.length) {
      show(T(`启动时有 ${st.errors.length} 项没有载入：`, `${st.errors.length} item(s) did not load at start-up: `) + st.errors.slice(0, 3).join(T("；", "; "))
        + T("。其他功能照常可用；详情见日志 desktop.log。", ". Everything else works; details are in desktop.log."), "err");
      setTimeout(hide, 20000);
    } else {
      hide();
    }
  }
  report({ phase: "scripts" });
  poll();
})();
