"use strict";
// 后台任务（见 spc_lab/studio/jobs.py）：偏移扫描、ARL 评价这类要算几十秒到几分钟的计算放到后台，
// 每 0.5 秒查一次进度，显示在原来的提示文字里，旁边有“取消”按钮；关掉或刷新页面时自动取消。
// 服务器没有后台任务接口（404，旧版本）或在线演示不能开后台线程（返回 sync）时，改用原来的同步接口，结果一样。
// 查进度偶尔失败（电脑睡眠、网络抖动、服务器正忙）不会放弃：按 0.5、1、2、4…最长 10 秒的间隔重试，
// 连续失败超过 JOB_GIVEUP_MS 才停下，并说清任务可能还在后台算。页面隐藏时浏览器会放慢计时器，服务器那边
// 30 分钟没人查进度才自动取消（见 jobs.py），页面重新显示时立刻查一次。
// 用法：const res = await runJob("sweep", "/api/sweep", req, msgEl);   // 与 post("/api/sweep", req) 返回相同
const JOB_RUNNING = new Set();
const JOB_GIVEUP_MS = 5 * 60 * 1000;      // 连续查不到进度多久以后放弃等待（任务本身不取消）
const JOB_WAKERS = new Set();             // 页面重新显示时叫醒正在等待的轮询

function jobBackoff(fails) { return Math.min(10000, 500 * Math.pow(2, Math.max(0, fails - 1))); }

function jobSleep(ms) {
  return new Promise((ok) => {
    let done = false;
    const fin = () => { if (done) return; done = true; JOB_WAKERS.delete(fin); clearTimeout(t); ok(); };
    const t = setTimeout(fin, ms);
    JOB_WAKERS.add(fin);
  });
}

async function runJob(kind, url, body, msgEl) {
  const call = async (u, b) => {
    const r = await fetch(u, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(b) });
    const j = await r.json().catch(() => ({ error: `服务器返回 ${r.status}` }));
    return { r, j };
  };
  const tx = (zh, en) => (typeof LANG !== "undefined" && LANG === "en" ? en : zh);
  const { r, j } = await call("/api/jobs/start", { kind, payload: body });
  if (r.status === 404 || (r.ok && !j.job_id)) return post(url, body);
  if (!r.ok) throw new Error(j.error || `服务器返回 ${r.status}`);
  const id = j.job_id, base = msgEl ? msgEl.textContent : "";
  JOB_RUNNING.add(id);
  let stopBtn = null, box = null;
  const t0 = Date.now();
  if (msgEl && msgEl.parentNode) {
    stopBtn = el("button", { type: "button", class: "btn-small", style: "margin-left:var(--sp2)" }, tx("取消", "Cancel"));
    stopBtn.onclick = () => { stopBtn.disabled = true; stopBtn.textContent = tx("正在取消…", "Cancelling…");
      call("/api/jobs/cancel", { job_id: id }).catch(() => {}); };
    msgEl.after(stopBtn);
    box = el("div", { class: "jobprog", "aria-live": "polite" });   // 总进度条 + 每张图一行
    stopBtn.after(box);
  }
  let fails = 0, failSince = 0;
  try {
    for (;;) {
      await jobSleep(fails ? jobBackoff(fails) : 500);
      let s = null, netErr = null;
      try { s = await call("/api/jobs/status", { job_id: id }); } catch (e) { netErr = e; }
      if (netErr || s.r.status >= 500 || s.r.status === 0) {
        // 查进度失败：可能是电脑刚醒、网络抖动或服务器正忙。任务还在服务器上算，继续重试，不放弃
        fails += 1;
        if (!failSince) failSince = Date.now();
        if (Date.now() - failSince > JOB_GIVEUP_MS) {
          throw new Error(tx(`连续 ${Math.round(JOB_GIVEUP_MS / 60000)} 分钟查不到进度（控制台服务没有响应），已停止等待。任务可能还在后台运行，也可能已经因为控制台退出而结束；请确认控制台还开着，然后重新运行。`,
            `No progress for ${Math.round(JOB_GIVEUP_MS / 60000)} minutes (the console service did not respond), so the page stopped waiting. The job may still be running in the background or may have ended because the console quit; check that the console is open and run it again.`));
        }
        if (msgEl) msgEl.textContent = `${base}（${tx(`暂时查不到进度，第 ${fails} 次重试…`, `progress unavailable, retry ${fails}…`)}）`;
        continue;
      }
      fails = 0; failSince = 0;
      if (!s.r.ok) {
        // 400：服务器上已经没有这个任务（控制台重启过、或任务结束太久已清掉）
        throw new Error(tx(`任务已经结束，结果拿不到了：${s.j.error || `服务器返回 ${s.r.status}`}`,
          `The job has ended and its result is no longer available: ${s.j.error || `server returned ${s.r.status}`}`));
      }
      const st = s.j;
      if (st.state === "done") {
        if (typeof ResultState !== "undefined" && ResultState.noteCall) { try { ResultState.noteCall(url, body); } catch (e) { /* 只是记录 */ } }
        if (typeof recordCall === "function") recordCall(url, body);
        if (typeof recordResult === "function") recordResult(url, st.result);
        return st.result;
      }
      if (st.state === "error") { const err = new Error(st.error || tx("计算出错", "Computation failed")); if (st.field) err.field = st.field; throw err; }
      if (st.state === "cancelled") throw new Error(st.message || tx("已取消", "Cancelled"));
      if (msgEl) {
        const pct = st.state === "queued" ? tx("排队中", "queued") : `${Math.round((st.progress || 0) * 100)}%`;
        msgEl.textContent = `${base}（${pct}${st.message ? " · " + st.message : ""}）`;
      }
      if (box) jobRenderProgress(box, st, (Date.now() - t0) / 1000, tx);
    }
  } finally {
    JOB_RUNNING.delete(id);
    if (stopBtn) stopBtn.remove();
    if (box) box.remove();
  }
}

// 进度：一条总进度条（含已用时间和粗估剩余时间），有分图信息时每张图一行（名称、进度条、正在做什么）
function jobBar(frac) {
  const f = Math.max(0, Math.min(1, +frac || 0));
  const bar = el("div", { class: "jobbar", role: "progressbar", "aria-valuemin": "0", "aria-valuemax": "100", "aria-valuenow": String(Math.round(f * 100)) });
  bar.append(el("div", { class: "jobbar-fill", style: `width:${(f * 100).toFixed(1)}%` }));
  return bar;
}

function jobFmtSec(s, tx) {
  s = Math.max(0, Math.round(s));
  const t = tx || ((zh) => zh);
  return s < 60 ? t(`${s} 秒`, `${s} s`) : t(`${Math.floor(s / 60)} 分 ${s % 60} 秒`, `${Math.floor(s / 60)} min ${s % 60} s`);
}

function jobRenderProgress(box, st, elapsed, tx) {
  jobStyle();
  const f = st.state === "queued" ? 0 : Math.max(0, Math.min(1, +st.progress || 0));
  box.innerHTML = "";
  const top = el("div", { class: "jobrow jobtotal" });
  let eta = "";
  if (f > 0.03 && f < 1 && elapsed > 3) eta = tx("，大约还要 ", ", about ") + jobFmtSec(elapsed * (1 - f) / f, tx) + tx("", " left");
  top.append(el("span", { class: "jobname" }, tx("总进度", "Overall")), jobBar(f),
    el("span", { class: "jobtxt" }, `${Math.round(f * 100)}%${tx("，已用 ", ", ")}${jobFmtSec(elapsed, tx)}${tx("", " elapsed")}${eta}`));
  box.append(top);
  const charts = (st.detail && st.detail.charts) || [];
  charts.slice(0, 20).forEach(c => {
    const row = el("div", { class: "jobrow" });
    row.append(el("span", { class: "jobname", title: c.name }, c.name), jobBar(c.frac),
      el("span", { class: "jobtxt" }, c.text || `${Math.round((c.frac || 0) * 100)}%`));
    box.append(row);
  });
}

function jobStyle() {
  if (typeof document === "undefined" || document.getElementById("jobprogStyle")) return;
  const css = `.jobprog{margin:6px 0 4px;display:flex;flex-direction:column;gap:3px;max-width:760px}
.jobrow{display:grid;grid-template-columns:minmax(90px,200px) minmax(80px,1fr) minmax(120px,2fr);gap:8px;align-items:center;font-size:12px}
.jobtotal{font-weight:600}
.jobname{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.jobtxt{color:var(--muted);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.jobbar{height:8px;border-radius:4px;background:var(--line);overflow:hidden}
.jobbar-fill{height:100%;background:var(--accent);transition:width .4s}`;
  document.head.append(el("style", { id: "jobprogStyle" }, css));
}

// 关掉或刷新页面：取消还在算的任务（只是把页面藏起来、切到别的窗口或电脑睡眠时不取消；
// 服务器那边 30 分钟没人查询进度才自动取消）
window.addEventListener("pagehide", (ev) => {
  if (ev && ev.persisted) return;          // 页面只是进了浏览器的往返缓存，回来还能接着查
  for (const id of JOB_RUNNING) {
    try { navigator.sendBeacon("/api/jobs/cancel", new Blob([JSON.stringify({ job_id: id })], { type: "application/json" })); }
    catch (e) { /* 服务器会自动取消 */ }
  }
});
// 页面重新显示（从后台切回来、电脑醒来）：马上查一次进度，不等计时器
if (typeof document !== "undefined" && document.addEventListener) {
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "hidden") return;
    for (const w of Array.from(JOB_WAKERS)) w();
  });
}
