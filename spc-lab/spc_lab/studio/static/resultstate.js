"use strict";
// 结果区的“新 / 旧 / 计算中 / 这次没算成”状态（所有出结果的页面共用一套）。
//
// 规则：
//   · 左侧设置里任何输入一改，右侧已有的结果立刻变灰并标“旧结果：参数已改，尚未重算”（不管开没开自动重算）；
//   · 点了计算按钮、正在算的时候标“计算中”；
//   · 只有这次计算成功并画出新结果，才去掉旧结果标记；这次失败或输入不合法时，继续标旧：
//     “这是上一次输入的结果（这次输入有误，没有重算）”；
//   · 结果是旧的或正在算时，“加入报告”“加入分析记录”按钮不可点（addToReport / addAnalysisLog 也会拒绝）；
//   · 结果上方写明这份结果用的数据集、列和关键参数；
//   · 报错尽量贴着对应的输入框显示，输入一改就清掉红字。
//
// 页面不需要改动大多数代码：common.js 的 busy() / fail() 会通知这里；计算按钮从“不可点”恢复成“可点”且这次没有调用
// fail() 时，就当作成功。页面没有用 busy() 时，可以直接调用 ResultState.begin / done / failed。
// 依赖 common.js 的 $、el。对外：window.ResultState。

const ResultState = (() => {
  const en = () => typeof LANG !== "undefined" && LANG === "en";
  const tx = (zh, e) => (en() ? e : zh);
  const S = {
    stale: ["旧结果：参数已改，尚未重算。", "Old result: the settings have changed and it has not been recalculated."],
    busy: ["计算中……下面仍是上一次的结果。", "Calculating… the result below is still the previous one."],
    failed: ["这是上一次输入的结果（这次输入有误，没有重算）。改正输入后再算。",
             "This is the result of the previous input (this input is invalid, so nothing was recalculated). Correct the input and run again."],
    rerun: ["点这里重算", "Recalculate"],
    ctx: ["本结果：", "This result: "],
    blocked: ["结果是旧的或正在计算，不能加入", "The result is out of date or still calculating"],
    blockedExport: ["结果是旧的或正在计算：先重算，再导出", "The result is out of date or still calculating: recalculate before exporting"],
  };
  const t = (k) => tx(S[k][0], S[k][1]);

  // ---------------------------------------------------------------- 各页的结果区
  // out：结果容器；btns：会产生这份结果的按钮；forms：哪些区域里的输入算“这份结果的设置”（不写时按页面布局自动找）；
  // also：结果容器以外、也要一起变灰的元素；head：结果标题里写的数据集、列和关键参数（计算开始时读取）。
  const opt = (id) => {
    const s = $(id); if (!s) return "";
    const o = (s.selectedOptions && s.selectedOptions[0]) || (s.options ? [...s.options].find(x => x.value === s.value) : null);
    return o ? o.textContent.trim() : String(s.value || "");
  };
  const dsName = (id) => opt(id).replace(/[（(]\d+\s*行[）)]$/, "").replace(/\(\d+ rows\)$/, "").trim();
  const val = (id) => { const e = $(id); return e ? String(e.value || "").trim() : ""; };
  const multi = (id) => { const s = $(id); return s ? [...s.selectedOptions].map(o => o.value).join("、") : ""; };
  const join = (parts) => parts.filter(Boolean).join(" · ");
  const vis = (id) => { const e = $(id); if (!e) return false; for (let n = e; n && n.nodeType === 1; n = n.parentNode) if (n.classList.contains("hidden")) return false; return true; };
  const UNITS = [
    { key: "cc", page: "cc", out: "ccOut", btns: ["ccRun"],
      head: () => join([dsName("ccDs"), vis("ccColsBox") ? multi("ccCols") : val("ccCol"), opt("ccChart")]) },
    { key: "analysis", page: "analysis", out: "anOut", btns: ["anRun"],
      head: () => {
        const kind = val("anKind"), what = kind === "test" ? opt("anTest") : opt("anKind");
        const spec = vis("anSpecRow") ? [val("anLsl") !== "" ? "LSL = " + val("anLsl") : "", val("anUsl") !== "" ? "USL = " + val("anUsl") : ""].filter(Boolean).join("，") : "";
        return join([dsName("anDs"), vis("anColBox") ? val("anCol") : "", what, spec]);
      } },
    { key: "msa", page: "msa", out: "msaOut", btns: ["msaRun"], head: () => join([dsName("msaDs"), opt("msaKind")]) },
    { key: "forecast", page: "forecast", out: "fcOut", btns: ["fcRun"],
      head: () => join([dsName("fcDs"), val("fcCol"), opt("fcModel"), tx("预测 ", "horizon ") + val("fcH") + tx(" 期", ""),
                        vis("fcLevelBox") ? tx("区间水平 ", "level ") + val("fcLevel") : ""]) },
    { key: "cmp", page: "cmp", out: "cmpOut", btns: ["cmpRun"], forms: [null, "simSettings"], head: () => opt("cmpMode") },
    { key: "opt", page: "opt", out: "optOut", btns: ["optRun"], head: () => opt("optProblem") },
    { key: "alarm", page: "alarm", out: "alOut", btns: ["alRun"],
      head: () => join([dsName("alDs"), multi("alCols"), tx("参考 ", "reference ") + val("alRef") + tx(" 行", " rows"), opt("alMethod")]) },
    { key: "path", page: "sim", out: "pathOut", btns: ["runPath"], forms: [null, "simSettings"] },
    { key: "arl", page: "sim", out: "arlOut", btns: ["runArl", "runP1Size"], forms: [null, "simSettings"] },
    { key: "vsi", page: "sim", out: "vsiOut", btns: ["runVsi"], forms: ["vsiPanel"] },
    { key: "sweep", page: "sweep", out: "swOut", btns: ["swRun"], forms: [null, "simSettings"] },
    { key: "mlcc", page: "cc", out: "mlccOut", btns: ["mlccRun"], head: () => join([dsName("mlccDs"), multi("mlccCols"), opt("mlccMethod")]) },
    { key: "xplCheck", page: "explain", out: "xplCheckOut", btns: ["xplCheckBtn"], forms: ["xplCheckPanel"] },
    { key: "xplDec", page: "explain", out: "xplDecOut", btns: ["xplDecBtn"], forms: ["xplDecPanel", "xplCheckPanel", "xplDataPanel"] },
    { key: "xplModel", page: "explain", out: "xplModelOut", btns: ["xplModelBtn"], forms: ["xplModelPanel", "xplCheckPanel", "xplDataPanel"] },
    { key: "xplSl", page: "explain", out: "xplSlOut", btns: ["xplSlBtn"], forms: ["xplSlPanel", "xplCheckPanel", "xplDataPanel"] },
    { key: "nn", page: "nn", out: "nnResult", btns: ["nnTrainBtn"] },
    // 因果数据集页：方程改了（或解析失败、方程有环）时，图、生成顺序、相关预览一起标旧
    { key: "causal", page: "causal", out: "causalGraph", btns: ["causalParse"], forms: ["causalLeft"], also: ["causalOrder", "causalPreview", "causalWarn"],
      head: () => join([val("causalTpl") ? opt("causalTpl") : "", "n = " + val("causalN"), tx("种子 ", "seed ") + val("causalSeed")]) },
    // 文献知识库的本地问答：问题改了，旧回答标旧
    { key: "kbqa", page: "knowledge", out: "kbAskOut", btns: ["kbAskBtn"], forms: ["kbQuestion"], also: ["kbAskAi"],
      head: () => tx("问题：", "Question: ") + val("kbQuestion").slice(0, 60) },
    { key: "cases", page: "cases", out: "caseChartOut", btns: ["csRerun"], forms: [".cs-settings"], also: [".cs-steps"],
      head: () => join([CASE_HEAD()]) },
    // 只有报错、没有结果区的表单：报错贴着输入框显示，改了输入就清掉
    { key: "datagen", page: "data", out: null, btns: ["simDs"], forms: ["dpSim", "simSettings"] },
  ];
  function CASE_HEAD() {
    const c = typeof CS !== "undefined" && CS && CS.plan ? CS.plan : null;
    if (!c) return "";
    return [c.dataset_name, c.column, opt("csChart"), tx("第一阶段 ", "Phase I ") + val("csPhase1")].filter(Boolean).join(" · ");
  }
  const byKey = {};
  UNITS.forEach(u => { byKey[u.key] = u; u.state = "none"; });

  const node = (ref) => (typeof ref === "string" ? (ref[0] === "." ? document.querySelector(ref) : $(ref)) : ref);
  const outOf = (u) => (u.out ? $(u.out) : null);
  function unitOfBtn(btn) {
    if (!btn) return null;
    const id = btn.id || (btn.getAttribute && btn.getAttribute("id"));
    return id ? UNITS.find(u => u.btns.includes(id)) || null : null;
  }
  // 这份结果的设置区：指定了就用指定的；null 表示“按布局自动找”：按钮所在 grid2 的左栏，按钮不在左栏时再加上按钮所在的面板
  function formsOf(u) {
    const list = [];
    const auto = () => {
      const btn = u.btns.map(b => $(b)).find(Boolean); if (!btn) return;
      const g = btn.closest && btn.closest(".grid2");
      if (g && g.children.length > 1) {
        list.push(g.children[0]);
        if (!g.children[0].contains(btn)) { const p = btn.closest(".panel"); if (p) list.push(p); }
      } else { const p = btn.closest && (btn.closest(".panel") || btn.closest("section")); if (p) list.push(p); }
    };
    (u.forms || [null]).forEach(f => { if (f === null) auto(); else { const n = node(f); if (n) list.push(n); } });
    return list.filter(Boolean);
  }
  function hasResult(u) {
    const o = outOf(u);
    return !!(o && o.querySelector(".figure, table, .insight, svg, canvas, .rs-result"));
  }

  // ---------------------------------------------------------------- 结果上方的提示条
  function bar(u) {
    const o = outOf(u); if (!o || !o.parentNode) return null;
    if (u.bar && u.bar.parentNode === o.parentNode && o.previousSibling === u.bar) return u.bar;
    if (u.bar) u.bar.remove();
    const b = el("div", { class: "rsbar", "data-rs": u.key });
    const ctx = el("div", { class: "rs-ctx small hidden" });
    const note = el("div", { class: "uxstale rsnote hidden", role: "status" });
    const txt = el("span", { class: "rs-text" });
    const re = el("button", { type: "button", class: "btn-small rs-rerun" }, t("rerun"));
    re.onclick = () => { const btn = u.btns.map(x => $(x)).find(x => x && !x.disabled && x.offsetParent !== null) || $(u.btns[0]); if (btn && !btn.disabled) btn.click(); };
    note.append(txt, re);
    b.append(ctx, note);
    o.parentNode.insertBefore(b, o);
    u.bar = b; u.ctxEl = ctx; u.noteEl = note; u.textEl = txt; u.rerunEl = re;
    return b;
  }
  const alsoOf = (u) => (u.also || []).map(node).filter(Boolean);
  function paint(u) {
    const o = outOf(u); if (!o) return;
    const show = hasResult(u) && ["stale", "busy", "failed"].includes(u.state);
    const b = bar(u);
    const dim = show;
    [o, ...alsoOf(u)].forEach(n => { n.classList.toggle("rs-stale", dim && u.state !== "busy"); n.classList.toggle("rs-busy", dim && u.state === "busy"); });
    if (b) {
      u.noteEl.classList.toggle("hidden", !show);
      u.noteEl.setAttribute("data-state", show ? u.state : "");
      u.textEl.textContent = show ? t(u.state) : "";
      u.rerunEl.classList.toggle("hidden", u.state === "busy");
      u.ctxEl.textContent = u.ctx ? t("ctx") + u.ctx : "";
      u.ctxEl.classList.toggle("hidden", !u.ctx || !hasResult(u));
    }
    syncButtons(u);
  }
  // 结果上方的“加入报告”“加入分析记录”，以及结果里的导出按钮（CSV、LaTeX、图片……）：旧结果或计算中时不可点
  const EXPORT_RE = /CSV|LaTeX|TeX|SVG|PNG|PDF|JSON|Word|导出|下载|复制|图片|加入报告|加入分析记录|Export|Download|Copy/i;
  const exportButtons = (root) => [...root.querySelectorAll("button")].filter(isExport);
  function isExport(b) {
    if (b.dataset && b.dataset.rsoff) return true;
    if (b.classList.contains("linkish") || b.classList.contains("rs-rerun") || (b.closest && b.closest(".rsbar"))) return false;
    if (b.closest && b.closest(".repbar")) return true;
    if (b.classList.contains("fs-expbtn") || b.hasAttribute("data-fname") || b.hasAttribute("data-export")) return true;
    return EXPORT_RE.test(b.textContent || "") || EXPORT_RE.test(b.getAttribute("title") || "");
  }
  function syncButtons(u) {
    const o = outOf(u); if (!o) return;
    const block = blocked(u);
    [o, ...alsoOf(u)].flatMap(r => exportButtons(r)).forEach(b => {
      if (b.classList.contains("linkish")) return;
      if (block) { if (!b.dataset.rsoff) { b.dataset.rsoff = "1"; b.dataset.rswas = b.disabled ? "1" : ""; b.dataset.rstitle = b.getAttribute("title") || ""; } b.disabled = true;
        b.setAttribute("title", t(b.closest && b.closest(".repbar") ? "blocked" : "blockedExport")); }
      else if (b.dataset.rsoff) { b.disabled = b.dataset.rswas === "1"; delete b.dataset.rsoff; delete b.dataset.rswas; if (b.dataset.rstitle) b.setAttribute("title", b.dataset.rstitle); else b.removeAttribute("title"); }
    });
  }
  const blocked = (u) => !!u && ["stale", "busy", "failed"].includes(u.state);

  function set(u, state) { u.state = state; paint(u); }

  // ---------------------------------------------------------------- 计算开始 / 成功 / 失败
  function begin(u) {
    if (!u) return;
    u.failedRun = false; u.editedRun = false; u.running = true;
    try { u.pendingCtx = u.head ? u.head() : ""; } catch (e) { u.pendingCtx = ""; }
    set(u, hasResult(u) ? "busy" : "none");
  }
  function done(u) {
    if (!u || !u.running || u.failedRun) return;
    u.running = false;
    if (u.editedRun) { u.ctx = u.pendingCtx || u.ctx; set(u, hasResult(u) ? "stale" : "none"); return; }
    u.ctx = u.pendingCtx || "";
    set(u, hasResult(u) ? "fresh" : "none");
  }
  function failed(u) {
    if (!u) return;
    u.failedRun = true; u.running = false;
    set(u, hasResult(u) ? "failed" : "none");
  }
  // 按钮的 disabled 属性：从“不可点”变回“可点”、这次又没调用 fail() 时，等页面把结果画完（下一轮事件循环）再记为成功
  function watch(btn, u) {
    if (!btn || btn._rsWatch) return;
    btn._rsWatch = true;
    let d = null;
    for (let p = Object.getPrototypeOf(btn); p && !d; p = Object.getPrototypeOf(p)) d = Object.getOwnPropertyDescriptor(p, "disabled") || null;
    if (d && !d.set) d = null;
    let own = !!btn.disabled;
    try {
      Object.defineProperty(btn, "disabled", {
        configurable: true, enumerable: true,
        get() { return d ? d.get.call(this) : own; },
        set(v) {
          const was = d ? d.get.call(this) : own;
          if (d) d.set.call(this, v); else own = !!v;
          if (!was && v && u.clicked && !u.running) { u.clicked = false; begin(u); }
          else if (was && !v && u.running && !u.failedRun) setTimeout(() => done(u), 0);
        },
      });
    } catch (e) { /* 改不了就只靠 busy() / fail() */ }
  }

  // ---------------------------------------------------------------- 报错：贴着输入框显示，改了输入就清掉
  const ERRS = [];
  const shown = (x) => { for (let n = x; n && n.nodeType === 1; n = n.parentNode) if (n.classList.contains("hidden") || n.classList.contains("xpl-hidden")) return false; return true; };
  const labelCore = (s) => String(s || "").replace(/[（(].*$/s, "").replace(/[:：]\s*$/, "").replace(/^或/, "").trim();
  function fieldFor(forms, e) {
    const ins = [];
    forms.forEach(f => f.querySelectorAll("input, select, textarea").forEach(x => { if (x.type !== "hidden" && x.type !== "file") ins.push(x); }));
    if (e && e.field) {
      const k = String(e.field).toLowerCase().replace(/_/g, "");
      const hit = ins.find(x => {
        const id = x.id || "", low = id.toLowerCase();
        if (!k || !low.endsWith(k) || !shown(x)) return false;
        const c = id.charAt(id.length - k.length);
        return low.length === k.length || (c !== c.toLowerCase());
      });
      if (hit) return hit;
    }
    const msg = String((e && e.message) || "");
    let best = null, bestLen = 1;
    forms.forEach(f => f.querySelectorAll("label").forEach(l => {
      const forId = l.getAttribute("for");
      const target = forId ? $(forId) : l.querySelector("input, select, textarea");
      if (!target || !ins.includes(target) || !shown(target)) return;
      const span = l.querySelector("span");
      const core = labelCore(forId ? l.textContent : (span ? span.textContent : l.textContent));
      if (core.length > bestLen && msg.includes(core)) { best = target; bestLen = core.length; }
    }));
    return best;
  }
  function clearFieldErr(x) {
    if (!x) return;
    x.classList.remove("rs-badfield");
    x.removeAttribute("aria-invalid");
    const n = x._rsErr; if (n) { n.remove(); x._rsErr = null; }
  }
  function showFieldErr(x, text) {
    clearFieldErr(x);
    x.classList.add("rs-badfield");
    x.setAttribute("aria-invalid", "true");
    const n = el("div", { class: "rs-fielderr", role: "alert" }, text);
    const host = x.closest && x.closest("label") && !x.closest("label").getAttribute("for") ? x.closest("label") : x;
    host.insertAdjacentElement("afterend", n);
    x._rsErr = n;
  }
  function onFail(btn, msgEl, e) {
    const u = unitOfBtn(btn) || UNITS.find(x => msgEl && formsOf(x).some(f => f.contains(msgEl)));
    if (u) failed(u);
    const forms = u ? formsOf(u) : [(msgEl && (msgEl.closest(".panel") || msgEl.parentNode))].filter(Boolean);
    const field = fieldFor(forms, e);
    if (field) showFieldErr(field, (e && e.message) || "");
    ERRS.push({ msgEl, forms, field, text: msgEl ? msgEl.textContent : "" });
  }
  function clearErrorsFor(target, u) {
    for (let i = ERRS.length - 1; i >= 0; i--) {
      const r = ERRS[i];
      if (!r.forms.some(f => f.contains(target))) continue;
      if (r.msgEl && r.msgEl.classList.contains("err")) { r.msgEl.textContent = ""; r.msgEl.className = "msg"; }
      clearFieldErr(r.field);
      ERRS.splice(i, 1);
    }
    if (u) formsOf(u).forEach(f => {
      f.querySelectorAll(".msg.err").forEach(m => { m.textContent = ""; m.className = "msg"; });
      f.querySelectorAll(".rs-badfield").forEach(clearFieldErr);
    });
  }

  // ---------------------------------------------------------------- 改了输入：标旧、清红字
  function isParam(t) {
    if (!t || !t.tagName || !/^(INPUT|SELECT|TEXTAREA)$/.test(t.tagName)) return false;
    if (["file", "password", "button", "submit"].includes(t.type)) return false;
    if (t.closest && (t.closest("[data-noauto]") || t.closest(".repbar") || t.closest(".uxpick .uxpickq"))) return false;
    return true;
  }
  function onEdit(ev) {
    const tg = ev.target;
    if (!isParam(tg)) return;
    if (ev.type === "input" && (tg.tagName === "SELECT" || tg.type === "checkbox" || tg.type === "radio")) return;
    // 结果区里的控件（例如“报警时刻”选择框）只是换个角度看同一份结果，不算改设置
    if (UNITS.some(u => { const o = outOf(u); return o && o.contains(tg); }) || (tg.closest && tg.closest(".rsbar"))) return;
    let touched = false;
    UNITS.forEach(u => {
      const forms = formsOf(u);
      if (!forms.some(f => f.contains(tg))) return;
      touched = true;
      clearErrorsFor(tg, u);
      if (u.running) { u.editedRun = true; if (hasResult(u)) set(u, "busy"); return; }
      if (hasResult(u)) set(u, "stale");
    });
    if (!touched) clearErrorsFor(tg, null);
  }
  function onClick(ev) {
    const b = ev.target && ev.target.closest ? ev.target.closest("button") : null;
    const u = unitOfBtn(b);
    if (!u || b.disabled) return;
    watch(b, u);
    u.clicked = true;
    setTimeout(() => { u.clicked = false; }, 0);
  }
  if (typeof document !== "undefined" && document.addEventListener) {
    document.addEventListener("input", onEdit);
    document.addEventListener("change", onEdit);
    document.addEventListener("click", onClick, true);
  }

  const unit = (ref) => (typeof ref === "string" ? byKey[ref] || UNITS.find(u => u.out === ref) : unitOfBtn(ref));
  return {
    UNITS,
    // common.js 的 busy() / fail() 调用
    onBusy(btn) { const u = unitOfBtn(btn); if (!u) return; watch(btn, u); u.clicked = false; begin(u); },
    onFail,
    // 页面直接调用（没有用 busy() 的页面）；ref 是单元名、结果容器 id 或按钮
    begin(ref) { begin(unit(ref)); },
    done(ref) { done(unit(ref)); },
    failed(ref) { failed(unit(ref)); },
    stale(ref) { const u = unit(ref); if (u && hasResult(u)) set(u, "stale"); },
    state(ref) { const u = unit(ref); return u ? u.state : "none"; },
    context(ref) { const u = unit(ref); return u && u.ctx ? u.ctx : ""; },
    contextLine(ref) { const u = unit(ref); return u && u.ctx ? tx("数据与设置：", "Data and settings: ") + u.ctx : ""; },
    // 加入报告 / 分析记录前问一声：结果是旧的或正在算时返回 false
    canCollect(outId) { const u = unit(outId); return !blocked(u); },
    blockedText: () => t("blocked"),
    refresh(ref) { const u = unit(ref); if (u) paint(u); },
    labelCore,
  };
})();
if (typeof window !== "undefined") window.ResultState = ResultState;
