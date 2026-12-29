"use strict";
// AI 操作页面（服务器一侧见 spc_lab/studio/page_drive.py）。
// 这个窗口一直在问服务器“有没有要在页面上做的事”（/api/drive/next）。有的话：切到那一页，把参数填进页面上的输入框，
// 点运行；页面用它自己的接口算，图和结果留在页面上，和用户自己点出来的一样，用户可以接着改参数再跑。
// 运行时给页面请求加上请求头 X-SPC-AI-Drive（动作编号），服务器据此把这一次的结果交给 AI。
// AI 助手页里提问、每页的“问 AI”、本机 AI 程序（Claude Code / Codex 经本机工具接口）都走这里。

const AI_DRIVE = { tag: null, running: false, stopped: false, fails: 0 };
// AI 操作期间页面发出的计算请求都带上动作编号（服务器只记 page_drive.CAPTURE_APIS 里的接口；取动作、本机程序的接口除外）
const AI_DRIVE_SKIP = ["/api/drive/", "/api/agent/"];
const adEn = () => typeof LANG !== "undefined" && LANG === "en";
const adT = (zh, en) => (adEn() ? en : zh);

// 页面在 AI 操作期间发出的计算请求：带上动作编号
(function wrapFetch() {
  if (typeof window === "undefined" || !window.fetch) return;
  const prev = window.fetch.bind(window);
  window.fetch = function (input, init) {
    if (!AI_DRIVE.tag) return prev(input, init);
    try {
      const url = typeof input === "string" ? input : (input && input.url) || String(input);
      const path = new URL(url, location.href).pathname;
      const method = String((init && init.method) || "GET").toUpperCase();
      if (method === "POST" && path.startsWith("/api/") && !AI_DRIVE_SKIP.some(x => path.startsWith(x))) {
        const opts = Object.assign({}, init || {});
        const h = new Headers((init && init.headers) || {});
        h.set("X-SPC-AI-Drive", AI_DRIVE.tag);
        opts.headers = h;
        return prev(input, opts);
      }
    } catch (e) { /* 只是加个头，出错就照常发 */ }
    return prev(input, init);
  };
})();

// ---------------------------------------------------------------- 页面上的提示：AI 正在操作这一页
function adStyle() {
  if (document.getElementById("aiDriveStyle")) return;
  document.head.append(el("style", { id: "aiDriveStyle" },
    ".ai-filled{outline:2px solid var(--accent) !important;outline-offset:1px;transition:outline-color .6s}"
    + "#aiDriveNote{position:sticky;top:0;z-index:30;margin:0 0 var(--sp2);padding:6px 10px;border:1px solid var(--line);"
    + "background:var(--surface);font-size:13px}#aiDriveNote.hidden{display:none}"
    + ".steps .pageline{margin:4px 0;line-height:1.5}.steps .pageline .pl-ok{font-weight:600}"
    + ".steps .pageline .pl-sub{display:block;color:var(--text-muted);font-size:12px}"));
}
function adNote(text) {
  adStyle();
  let n = $("aiDriveNote");
  if (!n) {
    n = el("div", { id: "aiDriveNote", class: "hidden", role: "status", "aria-live": "polite" });
    const main = $("main") || document.querySelector("main") || document.body;
    main.prepend(n);
  }
  n.textContent = text || "";
  n.classList.toggle("hidden", !text);
}
function adMark(id) {
  const n = typeof id === "string" ? $(id) : id; if (!n) return;
  n.classList.add("ai-filled");
  setTimeout(() => n.classList.remove("ai-filled"), 3000);
}
function adErr(text, unsupported) { const e = new Error(text); if (unsupported) e.unsupported = true; return e; }

// 设一个输入框 / 下拉框的值并派发事件（页面上的联动照常发生）
function adSet(id, v) {
  const n = $(id); if (!n) throw adErr(adT(`页面上找不到输入框 ${id}`, `Field ${id} is not on the page`), true);
  const val = v === null || v === undefined ? "" : String(v);
  if (n.tagName === "SELECT") {
    if (val !== "" && ![...n.options].some(o => o.value === val)) throw adErr(adT(`“${id}”没有“${val}”这个选项`, `“${id}” has no option “${val}”`), true);
    n.value = val;
  } else n.value = val;
  n.dispatchEvent(new Event("input", { bubbles: true }));
  n.dispatchEvent(new Event("change", { bubbles: true }));
  adMark(n);
}
// 回到页面默认：有这个框（下拉框里有这个选项）才改，没有就不管
function adReset(id, v) {
  const n = $(id); if (!n) return;
  if (n.tagName === "SELECT" && ![...n.options].some(o => o.value === v)) return;
  if (n.value === v) return;
  n.value = v; n.dispatchEvent(new Event("change", { bubbles: true }));
}
const adNum = (a, b) => (a === null || a === undefined || a === "") ? (b === null || b === undefined || b === "") : Math.abs(Number(a) - Number(b)) < 1e-9;
const adWait = (ms) => new Promise(r => setTimeout(r, ms));

// 点页面上的运行按钮并等它算完：按钮的 onclick 返回 Promise 时等它；再等 done() 为真（或消息框报错），最多 timeout 毫秒
async function adClickWait(btnId, opts = {}) {
  const b = $(btnId); if (!b) throw adErr(adT(`页面上找不到按钮 ${btnId}`, `Button ${btnId} is not on the page`), true);
  const msg = opts.msg ? $(opts.msg) : null;
  const t0 = Date.now(), timeout = opts.timeout || 15 * 60 * 1000;
  adMark(b);
  if (msg) { msg.classList.remove("err"); }
  let ret;
  if (typeof b.onclick === "function") ret = b.onclick(new MouseEvent("click"));
  else b.click();
  if (ret && typeof ret.then === "function") await ret;
  while (Date.now() - t0 < timeout) {
    if (msg && msg.classList.contains("err")) throw adErr(msg.textContent.trim() || adT("页面报错", "The page reported an error"));
    if (!opts.done || opts.done()) return;
    await adWait(200);
  }
  throw adErr(adT("页面上等了太久还没算完", "The page took too long"));
}
// 打开页面上收起的一块（<details> 或折叠面板），让里面的输入框能填
function adOpen(id) { const n = $(id); if (n && "open" in n) n.open = true; }
// 核对：want 里每一项和 got 里同名的值一样（数字按数值比），不一样就不运行
function adCheck(want, got, label) {
  const bad = [];
  for (const [k, v] of Object.entries(want || {})) {
    if (v === undefined || v === null || !(k in (got || {}))) continue;
    const g = got[k];
    const same = (typeof v === "number" || typeof g === "number") ? adNum(g, v) : JSON.stringify(g) === JSON.stringify(v);
    if (!same) bad.push(`${k}: ${JSON.stringify(g)} ≠ ${JSON.stringify(v)}`);
  }
  if (bad.length) throw adErr(adT("页面上没填对：", "Could not fill: ") + (label ? label + " " : "") + bad.join("；"), true);
}
// 核对数据集和列（不对时不切页，直接说明）
function adDataset(dsId, cols) {
  const ds = (typeof DATASETS !== "undefined" ? DATASETS : []).find(d => d.id === dsId);
  if (dsId && !ds) throw adErr(adT(`没有编号为 ${dsId} 的数据集`, `There is no dataset ${dsId}`));
  for (const c of (cols || []).filter(Boolean)) {
    if (ds && Array.isArray(ds.columns) && !ds.columns.includes(c))
      throw adErr(adT(`数据集“${ds.name}”里没有“${c}”这一列（有：${ds.columns.slice(0, 12).join("、")}）`,
        `Dataset “${ds.name}” has no column “${c}” (columns: ${ds.columns.slice(0, 12).join(", ")})`));
  }
  return ds;
}

function adGo(page) {
  const fromAi = typeof DOCK_PAGE !== "undefined" ? DOCK_PAGE === "ai" : false;
  if (typeof goPage === "function") goPage(page); else showTab(page);
  // 从“AI 助手”页出发时打开右下角的“问 AI”，对话接着显示在当前页上
  if (fromAi && typeof dockOpen === "function") dockOpen(true);
}

// ---------------------------------------------------------------- 各页面怎么填、怎么点
const AI_DRIVERS = {
  // 质量控制图页
  async control_chart(act) {
    const p = act.params;
    // 先核对数据集和列（不对时不切页，直接说明）
    const ds = (typeof DATASETS !== "undefined" ? DATASETS : []).find(d => d.id === p.dataset);
    if (p.dataset && !ds) throw adErr(adT(`没有编号为 ${p.dataset} 的数据集`, `There is no dataset ${p.dataset}`));
    if (ds && p.column && Array.isArray(ds.columns) && !ds.columns.includes(p.column))
      throw adErr(adT(`数据集“${ds.name}”里没有“${p.column}”这一列（有：${ds.columns.slice(0, 12).join("、")}）`,
        `Dataset “${ds.name}” has no column “${p.column}” (columns: ${ds.columns.slice(0, 12).join(", ")})`));
    adGo("cc");
    if (p.dataset) adSet("ccDs", p.dataset);
    adSet("ccChart", p.chart);
    if (p.column) adSet("ccCol", p.column);
    const kind = typeof CC_KIND !== "undefined" ? CC_KIND[p.chart] : "";
    if (kind === "sub" || kind === "tw") {   // 子组：给了子组列按列分，给了大小按大小分；EWMA / CUSUM / MA 都没给时按单值画
      if (p.by) { adSet("ccSubMode", "column"); adSet("ccBy", p.by); }
      else if (p.size) { adSet("ccSubMode", "size"); adSet("ccSize", p.size); }
      else adSet("ccSubMode", "none");
    }
    if (p.chart === "ewma") { adSet("ccLam", p.lam); adSet("ccLw", p.L); }
    if (p.chart === "cusum") { adSet("ccK", p.k); adSet("ccH", p.h); adSet("ccFir", p.fir); }
    if (p.chart === "ma") adSet("ccSpan", p.span);
    adSet("ccRules", String(p.rules)); if (typeof syncTicksFromPreset === "function") syncTicksFromPreset();
    adSet("ccLimSrc", p.limits_from === "known" ? "known" : "estimate");
    if (p.limits_from === "known") { adSet("ccMu", p.mu); adSet("ccSigma", p.sigma); }
    // 这次没说的其余设置回到页面默认（空着）：不沿用上一次留下的剔除点、阶段列、变换等
    adSet("ccPhase1", p.phase1 ?? ""); adSet("ccExclude", Array.isArray(p.exclude) ? p.exclude.join(", ") : (p.exclude ?? ""));
    adReset("ccStage", ""); adReset("ccAutoRounds", "0"); adReset("ccTransform", "none");
    adReset("ccRowFrom", ""); adReset("ccRowTo", ""); adReset("ccLabel", "");
    // 填好以后按页面自己的读法读一遍，和要求的参数核对（填不上的不运行，改在后台算）
    let req;
    try { req = ccRequest(); } catch (e) { throw adErr(e.message); }
    const want = { dataset: p.dataset, chart: p.chart, column: p.column, lam: p.lam, L: p.L, k: p.k, h: p.h, fir: p.fir, span: p.span,
                   size: p.by ? undefined : p.size, by: p.by };
    for (const [k, v] of Object.entries(want)) {
      if (v === undefined || v === null) continue;
      if (req[k] === undefined && !["lam", "L", "k", "h", "fir", "span", "size"].includes(k)) throw adErr(adT(`页面上没填上 ${k}`, `Could not fill ${k}`), true);
      if (req[k] !== undefined && (typeof v === "number" ? !adNum(req[k], v) : String(req[k]) !== String(v))) throw adErr(adT(`页面上 ${k} 填成了 ${req[k]}，不是 ${v}`, `${k} became ${req[k]}, not ${v}`), true);
    }
    if (String(req.rules) !== String(p.rules)) throw adErr(adT("判异规则没填上", "Could not set the rules"), true);
    adMark("ccRun");
    const before = CC.last;
    await ccRunNow();
    if ($("ccMsg").classList.contains("err")) throw adErr($("ccMsg").textContent);
    if (CC.last === before) throw adErr(adT("页面没有画出新图", "The page did not draw a new chart"));
    const out = $("ccOut"); if (out && out.scrollIntoView) out.scrollIntoView({ block: "start" });
  },

  // 单条路径与 ARL 页（仿真实验）
  async run_path_demo(act) {
    const p = act.params, pr = p.process || {}, f = p.fault || {};
    adGo("sim");
    for (let i = 0; i < 50 && !(typeof PRESETS !== "undefined" && PRESETS.length && typeof METHODS !== "undefined"); i++) await adWait(100);
    adSet("dim", 1); adSet("model", pr.model || "iid");
    if ((pr.model || "iid") === "ar1") adSet("phi", pr.phi);
    adSet("noise", pr.noise || "normal");
    if (pr.df !== undefined) adSet("df", pr.df);
    if (pr.gamma_shape !== undefined) adSet("gamma_shape", pr.gamma_shape);
    if (pr.lognorm_sigma !== undefined) adSet("lognorm_sigma", pr.lognorm_sigma);
    adSet("ftype", f.type || "none");
    if (f.delta !== undefined) adSet("delta", f.delta);
    if (f.tau !== undefined) adSet("tau", f.tau);
    if (f.drift_period !== undefined && $("drift_period")) adSet("drift_period", f.drift_period);
    adSet("length", p.length); adSet("seed", p.seed);
    adSet("target", p.target_arl0); $("target").dataset.touched = "1";
    $("charts").innerHTML = "";
    (p.charts || []).forEach(c => chartRow({ type: c.type, lambda: c.lambda, k: c.k, limits: c.limits === "time" ? "time" : "steady" }));
    adMark("charts");
    syncForm();
    // 核对
    let b, fb;
    try { b = base(true); fb = faultBase(true); fb.delta = numReq("delta"); } catch (e) { throw adErr(e.message); }
    const bad = [];
    if (b.process.model !== (pr.model || "iid")) bad.push("model");
    if (b.process.noise !== (pr.noise || "normal")) bad.push("noise");
    if (fb.type !== (f.type || "none")) bad.push("fault");
    if ((f.type || "none") !== "none" && (!adNum(fb.delta, f.delta) || !adNum(fb.tau, f.tau))) bad.push("delta/tau");
    if (!adNum(numReq("length"), p.length) || !adNum(b.seed, p.seed) || !adNum(b.target_arl0, p.target_arl0)) bad.push("length/seed/target");
    const cs = b.charts;
    if (cs.length !== (p.charts || []).length) bad.push("charts");
    else (p.charts || []).forEach((c, i) => {
      if (cs[i].type !== c.type) bad.push(`chart ${i + 1}`);
      if (c.type === "ewma" && !adNum(cs[i].lambda, c.lambda)) bad.push(`λ ${i + 1}`);
      if (c.type === "cusum" && !adNum(cs[i].k, c.k)) bad.push(`k ${i + 1}`);
    });
    if (bad.length) throw adErr(adT("页面上没填对：", "Could not fill: ") + bad.join(", "), true);
    adMark("runPath");
    const before = lastPath;
    await $("runPath").onclick();
    if ($("pathMsg").classList.contains("err")) throw adErr($("pathMsg").textContent);
    if (lastPath === before) throw adErr(adT("页面没有算出新结果", "The page produced no new result"));
    const out = $("pathOut"); if (out && out.scrollIntoView) out.scrollIntoView({ block: "start" });
  },

  // 数据页：生成模拟数据。生成器自己只有独立正态单变量过程和四种故障；其余的过程 / 故障，像用户一样把生成器的
  // “过程”或“故障”选成“沿用‘单条路径与 ARL’页”，在那一页的输入框里填（服务器一侧 page_drive.data_modes 同一规则）
  async simulate_dataset(act) {
    const p = act.params, f = p.fault || { type: "none" }, pr = p.process || {};
    const ft = f.type || "none";
    const procPage = (pr.model || "iid") !== "iid" || (pr.noise || "normal") !== "normal" || Number(pr.dim || 1) !== 1;
    const faultPage = !["none", "mean_shift", "sd_scale", "drift"].includes(ft)
      || (Array.isArray(f.vars) && f.vars.length > 0) || (Array.isArray(f.var_deltas) && f.var_deltas.length > 0)
      || (ft === "drift" && f.drift_period !== undefined && f.drift_period !== null && !adNum(f.drift_period, 50));
    if (faultPage && ft !== "none" && !$("ftype")) throw adErr(adT("找不到“单条路径与 ARL”页的故障设置", "The fault settings of the path page are missing"), true);
    if ((procPage || faultPage) && typeof base !== "function") throw adErr(adT("找不到“单条路径与 ARL”页的设置", "The path page settings are missing"), true);
    if (faultPage) {   // 那一页的故障下拉框要等故障目录载入后才有全部故障
      for (let i = 0; i < 50 && ![...$("ftype").options].some(o => o.value === ft); i++) await adWait(100);
    }
    adGo("data");
    const sec = $("dpSim"); if (sec && "open" in sec) sec.open = true;
    // 先在“单条路径与 ARL”页填过程 / 故障（没说的回到那一页的默认值），再回到数据页选“沿用”
    if (procPage) {
      adSet("model", pr.model || "iid"); adSet("phi", pr.phi ?? 0.5);
      adSet("noise", pr.noise || "normal"); adSet("df", pr.df ?? 5); adSet("gamma_shape", pr.gamma_shape ?? 2);
      adSet("lognorm_sigma", pr.lognorm_sigma ?? 0.5);
      adSet("dim", pr.dim ?? 1); adSet("corr", pr.corr ?? 0.5); adSet("corr_type", pr.corr_type || "equi");
      adSet("shift_dir", pr.shift_dir || "first");
    }
    if (faultPage) {
      adSet("ftype", ft);              // 换故障类型时那一页按故障目录重画附加参数（默认值）
      if (typeof renderFaultExtra === "function" && !document.querySelector("#faultExtra [data-fkey]") && ft !== "none") renderFaultExtra();
      adSet("delta", f.delta ?? 1); adSet("tau", f.tau ?? 100); adSet("drift_period", f.drift_period ?? 50);
      document.querySelectorAll("#faultExtra [data-fkey]").forEach(inp => {
        const k = inp.dataset.fkey;
        let v = f[k];
        if (k === "vars") v = Array.isArray(v) ? v.map(x => Number(x) + 1).join(", ") : undefined;
        else if (k === "var_deltas") v = Array.isArray(v) ? v.join(", ") : undefined;
        if (v === undefined || v === null) return;
        inp.value = String(v); inp.dispatchEvent(new Event("input", { bubbles: true })); inp.dispatchEvent(new Event("change", { bubbles: true }));
        adMark(inp);
      });
      for (const k of ["period", "spike_prob", "mix_prob", "phi_new", "shape_df", "corr_new", "seq_gap", "vars", "var_deltas"]) {
        if (f[k] !== undefined && f[k] !== null && !(Array.isArray(f[k]) && !f[k].length) && !document.querySelector(`#faultExtra [data-fkey="${k}"]`))
          throw adErr(adT(`“单条路径与 ARL”页的“${ft}”故障没有 ${k} 这个输入框`, `The path page has no ${k} field for fault “${ft}”`), true);
      }
      if (typeof syncForm === "function") syncForm();
    }
    adSet("simProc", procPage ? "simpage" : "own");
    adSet("simFault", faultPage ? "simpage" : ft);
    if (!faultPage && ft !== "none") { adSet("simDelta", f.delta); adSet("simTau", f.tau); }
    else { adReset("simDelta", "1"); adReset("simTau", "101"); }
    adSet("simLen", p.length); adSet("simMean", p.mean); adSet("simSd", p.sd); adSet("simSeed", p.seed);
    adSet("simName", p.name || "");
    let req;
    try { req = simDsRequest(true); } catch (e) { throw adErr(e.message); }
    // 按页面自己的读法读回来核对（过程、故障的每一项，长度、均值、标准差、种子）
    const bad = [];
    const rp = req.process || {}, rf = req.fault || {};
    for (const [k, v] of Object.entries(pr)) {
      if (v === undefined || v === null || (!procPage && !["model", "noise", "dim"].includes(k))) continue;   // 生成器自己的过程只有这三项
      if (typeof v === "number" ? !adNum(rp[k], v) : String(rp[k]) !== String(v)) bad.push(`process.${k}`);
    }
    if ((rf.type || "none") !== ft) bad.push("fault.type");
    for (const [k, v] of Object.entries(f)) {
      if (k === "type" || v === undefined || v === null || !(k in rf)) continue;
      const same = Array.isArray(v) ? JSON.stringify((rf[k] || []).map(Number)) === JSON.stringify(v.map(Number)) : adNum(rf[k], v);
      if (!same) bad.push(`fault.${k}`);
    }
    if (ft !== "none" && f.delta !== undefined && !adNum(rf.delta, f.delta)) bad.push("fault.delta");
    if (ft !== "none" && f.tau !== undefined && !adNum(rf.tau, f.tau)) bad.push("fault.tau");
    if (!adNum(req.length, p.length) || !adNum(req.mean, p.mean) || !adNum(req.sd, p.sd) || !adNum(req.seed, p.seed)) bad.push("length/mean/sd/seed");
    if (bad.length) throw adErr(adT("页面上没填对：", "Could not fill: ") + bad.join(", "), true);
    adMark("simDs");
    const before = new Set((typeof DATASETS !== "undefined" ? DATASETS : []).map(d => d.id));
    await $("simDs").onclick();
    if ($("simDsMsg").classList.contains("err")) throw adErr($("simDsMsg").textContent);
    const now = (typeof DATASETS !== "undefined" ? DATASETS : []).filter(d => !before.has(d.id));
    if (!now.length) throw adErr(adT("页面没有生成新的数据集", "No new dataset was generated"));
    if (sec && sec.scrollIntoView) sec.scrollIntoView({ block: "start" });
  },
};

async function aiDriveRun(act) {
  const drv = AI_DRIVERS[act.tool];
  const who = act.source === "agent" ? adT("本机 AI 程序", "A local AI app") : "AI";
  adNote(`${who} ${adT("正在操作这一页：", "is working on this page: ")}${adT("填参数并运行", "filling in settings and running")}（${tr(act.title)}）`);
  if (!drv) return { ok: false, unsupported: true, error: adT("这个功能还没有接到页面上", "Not connected to a page yet") };
  AI_DRIVE.tag = act.id;
  try {
    await drv(act);
    return { ok: true };
  } catch (e) {
    return { ok: false, unsupported: !!e.unsupported, error: e.message || String(e) };
  } finally {
    AI_DRIVE.tag = null;
    setTimeout(() => adNote(""), 1500);
  }
}

// ---------------------------------------------------------------- 一直问服务器有没有要做的事
async function aiDrivePoll() {
  if (AI_DRIVE.running) return;
  AI_DRIVE.running = true;
  while (!AI_DRIVE.stopped) {
    let act = null;
    // 窗口看得见时每秒问一次（不长时间挂着请求，“网络空闲”的判断照常）；窗口被挡住或最小化时，浏览器会放慢定时器，
    // 这时改成挂着一个请求等（最多 20 秒），动作一来就能接到
    const forced = typeof window.__AI_DRIVE_POLL_WAIT === "number" ? window.__AI_DRIVE_POLL_WAIT : null;
    const wait = forced !== null ? forced : (document.hidden ? 20 : 0);
    if (wait === 0) await adWait(1000);
    try {
      const r = await fetch("/api/drive/next", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ wait }) });
      if (r.status === 404) break;                        // 服务器没有这个接口（旧版或在线演示）
      if (!r.ok) { AI_DRIVE.fails++; await adWait(Math.min(30000, 2000 * AI_DRIVE.fails)); continue; }
      AI_DRIVE.fails = 0;
      act = (await r.json()).action;
    } catch (e) { AI_DRIVE.fails++; await adWait(Math.min(30000, 2000 * AI_DRIVE.fails)); continue; }
    if (!act) continue;
    const res = await aiDriveRun(act);
    try {
      await fetch("/api/drive/done", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ id: act.id, ...res }) });
    } catch (e) { /* 服务器那边等不到会按超时处理 */ }
  }
  AI_DRIVE.running = false;
}

// ---------------------------------------------------------------- 对话里怎么显示页面上做过的步骤
// 一步一行：做了什么、关键结果；下面一行写用了哪些默认值、提醒；“去看”回到那一页。输入和结果的原文收在“技术细节”里。
function renderPageSteps(steps) {
  const box = el("div", { class: "steps pagesteps" });
  steps.forEach(s => {
    const pg = s.page || {};
    const line = el("div", { class: "pageline" + (s.ok ? "" : " bad") });
    const mark = pg.not_run ? "✕" : s.ok ? "✓" : "✕";
    line.append(el("span", { class: "pl-ok" }, mark + " "), document.createTextNode(pg.line || tr(s.title)));
    if (pg.on_page && pg.key) {
      const go = el("button", { type: "button", class: "btn-small", style: "margin-left:6px" }, adT("去看", "Show"));
      go.onclick = () => { if (typeof goPage === "function") goPage(pg.key); else showTab(pg.key); };
      line.append(go);
    }
    const subs = [pg.defaults, ...(pg.warnings || [])].filter(Boolean);
    subs.forEach(t => line.append(el("span", { class: "pl-sub" }, t)));
    const det = el("details", { class: "step" });
    det.append(el("summary", {}, adT("技术细节（输入和结果原文）", "Technical details (raw input and result)")),
      el("pre", {}, (typeof prettyJSON === "function" ? prettyJSON(s.input) : JSON.stringify(s.input))),
      el("pre", {}, (typeof prettyJSON === "function" ? prettyJSON(s.result) : String(s.result))));
    line.append(det);
    box.append(line);
  });
  return box;
}

if (typeof document !== "undefined" && typeof window !== "undefined" && !window.__AI_DRIVE_NO_POLL) {
  document.addEventListener("DOMContentLoaded", () => { setTimeout(aiDrivePoll, 300); });
}


// ---------------------------------------------------------------- AI 助手页：用 Claude Code / Codex 的套餐（本机工具接口）
// 控制台不读取、不保存这些程序的登录信息；开关打开后，控制台在 ~/.spc-lab/agent-access.json 写一个每次启动都换的访问令牌，
// 本机工具接口（mcp_server.py）凭它调用控制台。
let AGENT_ST = null;
function adShellQuote(s) { return "'" + String(s).replace(/'/g, "'\\''") + "'"; }
function adCopyRow(text) {
  const row = el("div", { class: "row", style: "align-items:flex-start" });
  const pre = el("pre", { class: "small", style: "white-space:pre-wrap;word-break:break-all;flex:1;margin:0" }, text);
  const b = el("button", { type: "button", class: "btn-small" }, adT("复制", "Copy"));
  b.onclick = async () => {
    try { await navigator.clipboard.writeText(text); b.textContent = adT("已复制", "Copied"); }
    catch (e) { b.textContent = adT("请手动选中复制", "Select and copy by hand"); }
    setTimeout(() => { b.textContent = adT("复制", "Copy"); }, 2000);
  };
  row.append(pre, b);
  return row;
}
function adAgentRender() {
  const tab = $("tab-ai"); if (!tab) return;
  let box = $("agentPanel");
  if (!box) {
    const col = tab.querySelector(".grid2 > div"); if (!col) return;
    box = el("div", { class: "panel", id: "agentPanel", "data-noi18n": "" });
    col.append(box);
  }
  const st = AGENT_ST || {};
  const cmd = Array.isArray(st.command) && st.command.length ? st.command : ["<SPC 科研控制台程序>", "--mcp"];
  const shell = cmd.map(adShellQuote).join(" ");
  const toml = `[mcp_servers.spc-console]\ncommand = ${JSON.stringify(cmd[0])}\nargs = ${JSON.stringify(cmd.slice(1))}\ntool_timeout_sec = 600`;
  box.innerHTML = "";
  box.append(el("h2", {}, adT("用 Claude Code / Codex 的套餐（本机）", "Use your Claude Code / Codex plan (on this computer)")));
  box.append(el("p", { class: "small" }, adT(
    "不想用 API 密钥时：在你电脑上的 Claude Code 或 Codex 里用你自己的账号登录、对话，由它调用控制台，图出在控制台的页面上。控制台不读取、不保存这些程序的登录信息。",
    "If you would rather not use an API key: sign in to Claude Code or Codex on your computer with your own account and chat there; it calls the console, and the charts appear on the console's pages. The console never reads or stores those apps' sign-in details.")));
  const lab = el("label", { class: "check" });
  const on = el("input", { type: "checkbox", id: "agentOn" }); on.checked = !!st.enabled;
  lab.append(on, document.createTextNode(" " + adT("允许本机 AI 程序操作控制台（打开后，每次启动控制台都会换一个新的访问令牌）",
    "Allow AI apps on this computer to operate the console (a new access token is made each time the console starts)")));
  const msg = el("div", { class: "msg", id: "agentMsg" });
  on.onchange = async () => {
    msg.className = "msg"; msg.textContent = "";
    try {
      AGENT_ST = await post("/api/agent/enable", { on: on.checked, remember: on.checked });
      adAgentRender();
      const m = $("agentMsg"); if (m) { m.className = "msg ok"; m.textContent = on.checked ? adT("已打开。按下面的步骤接入一次即可。", "On. Follow the steps below once.") : adT("已关闭，本机 AI 程序不能再操作控制台。", "Off. Local AI apps can no longer operate the console."); }
    } catch (e) { msg.className = "msg err"; msg.textContent = e.message; on.checked = !on.checked; }
  };
  box.append(lab, msg);
  const det = el("details", { class: "small", id: "agentSteps" }); det.open = !!st.enabled;
  det.append(el("summary", {}, adT("接入步骤（第一次做一次就行）", "Setup steps (once)")));
  const ol = el("ol");
  ol.append(el("li", {}, adT("打开上面的开关，控制台窗口保持开着。", "Turn on the switch above and keep the console window open.")));
  const li2 = el("li", {}, adT("Claude Code：打开“终端”（访达 → 应用程序 → 实用工具 → 终端），粘贴下面一行，按回车：",
    "Claude Code: open Terminal (Finder → Applications → Utilities → Terminal), paste the line below and press Return:"));
  li2.append(adCopyRow(`claude mcp add --scope user spc-console -- ${shell}`)); ol.append(li2);
  const li3 = el("li", {}, adT("Codex：用文本编辑打开个人文件夹里的 .codex/config.toml（没有就新建），把下面几行加到最后并保存：",
    "Codex: open .codex/config.toml in your home folder with a text editor (create it if missing), add these lines at the end and save:"));
  li3.append(adCopyRow(toml)); ol.append(li3);
  ol.append(el("li", {}, adT("重新打开 Claude Code 或 Codex，像平常一样对它说要做什么，例如“用 spc-console 在控制台上给数据集 d1 的 x 列画 EWMA 图”。它会在控制台页面上填参数、点运行。",
    "Restart Claude Code or Codex and tell it what you want, e.g. “use spc-console to draw an EWMA chart of column x in dataset d1 in the console”. It fills in the page and clicks run.")));
  ol.append(el("li", {}, adT("在 Orca 里用 Ensemble 时：成员就是 Claude Code / Codex，按上面接好就能用。请只让一个成员负责操作控制台页面（两个同时点会互相打乱，控制台也会让它们排队），其他成员做实验设计和核对结果。",
    "With Ensemble in Orca: its members are Claude Code / Codex sessions, so they can use the console once set up as above. Let only one member operate the console pages (two at once would get in each other's way; the console queues them), and let the others design experiments and check results.")));
  det.append(ol);
  det.append(el("p", { class: "small" }, adT(
    "开放给本机 AI 程序的功能：看数据集，以及各页“填参数、点运行”的计算（控制图、仿真实验、统计分析、测量系统、数据生成等，都在页面上做）。删除数据、改设置、导入插件、填密钥不开放。设了密码锁时，要先在控制台窗口里解锁。你说了的参数照用；没说的按页面默认值补上，并在结果里写明。",
    "Open to local AI apps: viewing datasets and the fill-in-and-run computations on each page (control charts, simulation, statistics, measurement systems, data generation and so on, all done on the page). Deleting data, changing settings, importing plug-ins and entering keys are not. If a password lock is set, unlock the console window first. Settings you give are used as given; missing ones get the page defaults, listed in the result.")));
  box.append(det);
}
async function adAgentLoad() {
  try { AGENT_ST = await post("/api/agent/status", {}); } catch (e) { AGENT_ST = null; }
  adAgentRender();
}
if (typeof document !== "undefined") {
  document.addEventListener("pageshown", (ev) => { if (ev.detail && ev.detail.name === "ai") adAgentLoad(); });   // 打开 AI 助手页时才查
  document.addEventListener("langchange", adAgentRender);
}

if (typeof module !== "undefined") module.exports = { AI_DRIVERS, aiDriveRun, renderPageSteps, AI_DRIVE };
