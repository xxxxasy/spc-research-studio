"use strict";
// AI 操作页面：这一组页面怎么填、怎么点（服务器一侧的参数清单在 spc_lab/studio/page_specs/g_explain.py）。
// 可解释性设计页（explainability.js）、定义统计量页（method.js）、文献知识库的“问知识库”（knowledge.js）、
// 研究笔记本的“新建研究方案”（notebook.js）、绘图页（diagram.js）。
// 用 pagedrive.js 里的 adGo / adSet / adCheck / adClickWait 等；填不上时 throw adErr(原因, true)（改在后台算），
// 页面报错时 throw adErr(页面上的报错)。会换掉编辑区里原有文字的（定义统计量页的编辑区、绘图页的文字），
// 在页面上留一个“恢复原来的内容”按钮，用户自己写的东西不会因为 AI 操作而丢掉。

// ---------------------------------------------------------------- 小工具
function xdEach(sel, fn) { document.querySelectorAll(sel).forEach(fn); }
function xdTick(input, on) {                    // 勾选框：只在要改时改，并派发事件
  if (!input || input.checked === !!on) return;
  input.checked = !!on;
  input.dispatchEvent(new Event("change", { bubbles: true }));
}
async function xdUntil(fn, ms = 10000) {        // 等到 fn() 为真（最多 ms 毫秒）
  const t0 = Date.now();
  while (Date.now() - t0 < ms) { if (fn()) return true; await adWait(100); }
  return !!fn();
}
const xdFirst = (id) => { const n = $(id); return n ? n.firstChild : null; };
const xdNorm = (s) => String(s || "").replace(/\r/g, "").split("\n").map(x => x.replace(/\s+/g, " ").trim()).filter(Boolean).join("\n");

// 页面上换掉了用户原来的内容时：在 anchor 前面放一行说明和“恢复原来的内容”按钮（同一处只留一个，记最早那份原文）
function xdRestoreOffer(key, anchor, restore) {
  const id = "aiRestore-" + key;
  if ($(id)) return;                            // 还没恢复过：保留最早那份用户原文
  const a = typeof anchor === "string" ? $(anchor) : anchor; if (!a || !a.parentNode) return;
  const box = el("div", { id, class: "msg", role: "status" });
  box.append(document.createTextNode(adT("AI 在这里换掉了你原来的内容。", "AI replaced what was here. ")));
  const b = el("button", { type: "button", class: "btn-small", style: "margin-left:6px" }, adT("恢复原来的内容", "Restore what was here"));
  b.onclick = () => { try { restore(); } finally { box.remove(); } };
  const x = el("button", { type: "button", class: "btn-small", style: "margin-left:6px" }, adT("不用了", "Dismiss"));
  x.onclick = () => box.remove();
  box.append(b, x);
  a.parentNode.insertBefore(box, a);
}

// ================================================================ 可解释性设计页
const XD_METHODS0 = [["auto", "自动（按检查结果）"], ["additive", "直接按变量拆分"], ["quadratic", "二次型分解"],
  ["myt", "MYT 分解"], ["shapley", "Shapley 值"]];

async function xdExplainOpen() {
  adGo("explain");
  if (typeof explainInit === "function" && !XPL_INITED) explainInit();
  await xplLoadMethods();                        // 和页面自己读的是同一份列表；等它读完再填（读完会按来源改变量个数）
  await adWait(300);
}

// 统计量来源：已保存的（method_id）、页面里的常见统计量、或者“定义统计量”页编辑区里的公式
function xdSource(p) {
  if (p.method_id) {
    const m = (XPL_METHODS || []).find(x => x.id === p.method_id);
    if (!m) {
      const all = typeof METHOD_LIST !== "undefined" ? METHOD_LIST : [];
      const any = all.find(x => x.id === p.method_id);
      if (any) throw adErr(adT(`“可解释性设计”页只列出多元的自定义统计量，“${any.name}”是单变量的`,
        `The Explainability page lists only multivariate custom statistics; “${any.name}” is univariate`), true);
      throw adErr(adT(`没有编号为 ${p.method_id} 的多元自定义统计量`, `There is no multivariate custom statistic ${p.method_id}`));
    }
    adSet("xplSource", "saved:" + p.method_id);
    return null;
  }
  const pre = XPL_PRESETS.find(x => xdNorm(x[2]) === xdNorm(p.text));
  if (pre) { adSet("xplSource", "preset:" + pre[0]); return null; }
  // 不是页面上的常见统计量：像用户一样写进“定义统计量”页的编辑区，再选“编辑区里的统计量”
  if (typeof METHOD_INITED !== "undefined" && !METHOD_INITED && typeof methodInit === "function") methodInit();
  if (!$("methodText")) throw adErr(adT("页面上找不到“定义统计量”页的编辑区", "The statistic editor is not on the page"), true);
  const snap = xdMethodSnap();
  if (METHOD_KIND !== "formula") methodSwitch("formula");
  methodSetCode(p.text); methodSetParams([]); adReset("methodDir", "upper");
  xdMethodOffer(snap);
  adSet("xplSource", "editor");
  return snap;
}

function xdSimData(p) {
  const d = p.data || {};
  adSet("xplData", d.source || "sim");
  if ((d.source || "sim") === "sim") {
    adSet("xplLen", d.length); adSet("xplTau", d.tau); adSet("xplDelta", d.delta); adSet("xplSeed", d.seed);
    const want = new Set((d.shift_vars || []).map(Number));
    xplVarBoxes();
    xdEach("#xplShiftVars input[type=checkbox]", c => xdTick(c, want.has(+c.value)));
  } else {
    adSet("xplDataset", d.dataset);
    xplFillColumns();
    if (Array.isArray(d.columns)) xdEach("#xplColumns input[type=checkbox]", c => xdTick(c, d.columns.includes(c.value)));
    adSet("xplPhase1", d.phase1 ?? "");
  }
}

// 页面自己的读法（与 explainability.js 里各按钮发请求的写法一致）
function xdReadData() { return xplData(); }
function xdWantData(p) {
  const d = p.data || {}, w = { source: d.source || "sim" };
  if (w.source === "sim") Object.assign(w, { length: d.length, tau: d.tau, delta: d.delta, seed: d.seed });
  else Object.assign(w, { dataset: d.dataset, phase1: d.phase1 });
  return w;
}
function xdCheckData(p, got) {
  const d = p.data || {};
  adCheck(xdWantData(p), got, adT("数据：", "data: "));
  if ((d.source || "sim") === "sim") {
    if (JSON.stringify(got.shift_vars || []) !== JSON.stringify(d.shift_vars || [])) throw adErr(adT("偏移变量没勾对", "Could not tick the shifted variables"), true);
  } else if (Array.isArray(d.columns)) {
    const a = [...(got.columns || [])].sort(), b = [...d.columns].sort();
    if (JSON.stringify(a) !== JSON.stringify(b)) throw adErr(adT("变量列没勾对", "Could not tick the columns"), true);
  }
}
function xdCheckDefn(p, got) {
  if (p.method_id) { if (got.method_id !== p.method_id) throw adErr(adT("统计量没选对", "Could not pick the statistic"), true); }
  else if (xdNorm(got.text) !== xdNorm(p.text)) throw adErr(adT("统计量公式没填对", "Could not fill the statistic"), true);
}

async function xdDataReady(p) {   // 数据集要先核对（不对时不切页，直接说明）
  const d = p.data || {};
  if ((d.source || "sim") === "dataset") adDataset(d.dataset, d.columns || []);
}

async function xdRun(btnId, msgId, outId) {
  const b = $(btnId);
  if (b && b.disabled) throw adErr(adT("页面上的按钮现在不能点", "The button on the page is disabled"));
  const before = xdFirst(outId);
  await adClickWait(btnId, { msg: msgId, done: () => { const f = xdFirst(outId); return !!f && f !== before; }, timeout: 15 * 60 * 1000 });
  const out = $(outId); if (out && out.scrollIntoView) out.scrollIntoView({ block: "start" });
}

Object.assign(AI_DRIVERS, {
  // 一、能不能按变量分解
  async interpret_check(act) {
    const p = act.params;
    await xdExplainOpen();
    xdSource(p);
    adSet("xplDim", p.dim); adSet("xplCorr", p.corr);
    let got;
    try { got = { ...xplDefinition(), dim: xplNumVal("xplDim"), corr: xplNumVal("xplCorr") }; } catch (e) { throw adErr(e.message); }
    xdCheckDefn(p, got);
    adCheck({ dim: p.dim, corr: p.corr }, got);
    const before = XPL_CHECK;
    await xdRun("xplCheckBtn", "xplCheckMsg", "xplCheckOut");
    if (XPL_CHECK === before) throw adErr(adT("页面没有算出新结果", "The page produced no new result"));
  },

  // 二、按变量分解
  async interpret_decompose(act) {
    const p = act.params;
    await xdDataReady(p);
    await xdExplainOpen();
    xdSource(p);
    const sim = ((p.data || {}).source || "sim") === "sim";
    adSet("xplDim", sim ? p.dim : 4); adSet("xplCorr", sim ? p.corr : 0.5);
    xdSimData(p);
    const ms = $("xplMethod");
    if (ms && ![...ms.options].some(o => o.value === p.method)) {   // 上一次检查把下拉框换成了那个统计量能用的方法：回到页面刚打开时的全部选项
      ms.innerHTML = ""; XD_METHODS0.forEach(([v, t]) => ms.append(el("option", { value: v }, XPL_T(t))));
    }
    adSet("xplMethod", p.method); adSet("xplOrder", ""); adSet("xplArl0", p.arl0); adSet("xplH", p.h ?? "");
    let got;
    try { got = { ...xplDefinition(), data: xdReadData(), method: xplVal("xplMethod"), arl0: xplNumVal("xplArl0") ?? 200, h: xplNumVal("xplH") }; }
    catch (e) { throw adErr(e.message); }
    xdCheckDefn(p, got); xdCheckData(p, got.data);
    adCheck({ method: p.method, arl0: p.arl0, h: p.h }, got);
    await xdRun("xplDecBtn", "xplDecMsg", "xplDecOut");
  },

  // 三、设计上可解释的模型
  async interpret_model(act) {
    const p = act.params, mp = p.params || {};
    await xdDataReady(p);
    await xdExplainOpen();
    const sim = ((p.data || {}).source || "sim") === "sim";
    adSet("xplDim", sim ? p.dim : 4); adSet("xplCorr", sim ? p.corr : 0.5);
    xdSimData(p);
    adSet("xplModel", p.model);                  // 页面换模型时把训练轮数改成那个模型的默认（xplModelChanged），再填
    adSet("xplEpochs", mp.epochs); adSet("xplSmooth", mp.smooth);
    adSet("xplGamma", p.model === "sparse_ae" ? mp.group_lasso : 0.3);
    adSet("xplArl0", p.arl0);
    const got = { model: xplVal("xplModel"), epochs: xplNumVal("xplEpochs"), smooth: xplNumVal("xplSmooth"),
      group_lasso: p.model === "sparse_ae" ? xplNumVal("xplGamma") : undefined, arl0: xplNumVal("xplArl0") };
    adCheck({ model: p.model, epochs: mp.epochs, smooth: mp.smooth, group_lasso: p.model === "sparse_ae" ? mp.group_lasso : undefined, arl0: p.arl0 }, got);
    try { xdCheckData(p, xdReadData()); } catch (e) { throw e.unsupported ? e : adErr(e.message); }
    await xdRun("xplModelBtn", "xplModelMsg", "xplModelOut");
  },

  // 四、本机统计量的报警诊断
  async fault_diagnosis(act) {
    const p = act.params;
    await xdDataReady(p);
    await xdExplainOpen();
    if (typeof xplDiagMethods === "function") await xplDiagMethods();   // 重新读一次本机插件里带诊断的统计量（同页面打开时）
    const sel = $("xplSlMethod");
    if (!sel || !sel.options.length) throw adErr(($("xplSlHint") || {}).textContent || adT("这台电脑上还没有带诊断功能的统计量", "No statistic with diagnosis is installed"));
    if (![...sel.options].some(o => o.value === p.method))
      throw adErr(adT(`没有“${p.method}”这个带诊断功能的统计量（可选：${[...sel.options].map(o => o.value).join("、")}）`,
        `There is no statistic with diagnosis called “${p.method}” (available: ${[...sel.options].map(o => o.value).join(", ")})`));
    adSet("xplSlMethod", p.method);
    const cold = $("xplSlCold");
    if (p.coldstart && cold.disabled) throw adErr(adT("这个统计量没有冷启动故障库功能", "This statistic has no cold-start fault library"));
    xdTick(cold, !!p.coldstart);
    adSet("xplSlConfirm", p.m_confirm ?? 30); adSet("xplSlH", p.h ?? "");
    const sim = ((p.data || {}).source || "sim") === "sim";
    adSet("xplDim", sim ? p.dim : 4); adSet("xplCorr", sim ? p.corr : 0.5);
    xdSimData(p);
    adSet("xplArl0", p.arl0);
    const got = { method: xplVal("xplSlMethod"), coldstart: $("xplSlCold").checked, arl0: xplNumVal("xplArl0"), h: xplNumVal("xplSlH"),
      m_confirm: p.coldstart ? xplNumVal("xplSlConfirm") : undefined };
    adCheck({ method: p.method, coldstart: !!p.coldstart, arl0: p.arl0, h: p.h, m_confirm: p.coldstart ? p.m_confirm : undefined }, got);
    xdCheckData(p, xdReadData());
    await xdRun("xplSlBtn", "xplSlMsg", "xplSlOut");
  },
});

// ================================================================ 定义统计量页
function xdMethodSnap() {
  if (!$("methodText")) return null;
  return { kind: METHOD_KIND, text: $("methodText").value, params: methodReadParams(), dir: $("methodDir").value,
    dim: $("methodDim").value, name: $("methodName").value, desc: $("methodDesc").value,
    notes: $("methodNotes") ? $("methodNotes").value : "", tex: $("methodTex") ? $("methodTex").value : "", edit: METHOD_EDIT_ID };
}
function xdMethodRestore(s) {
  if (!s) return;
  methodSwitch(s.kind); methodSetCode(s.text); methodSetParams(s.params);
  $("methodDir").value = s.dir; $("methodDim").value = s.dim; $("methodName").value = s.name; $("methodDesc").value = s.desc;
  if ($("methodNotes")) $("methodNotes").value = s.notes;
  methodSetTex(String(s.tex || "").split("\n"));
  METHOD_EDIT_ID = s.edit;
  const m = $("methodMsg"); if (m) { m.className = "msg"; m.textContent = adT("已恢复 AI 操作之前编辑区里的内容。", "Restored the editor as it was before the AI step."); }
}
function xdMethodSame(a, b) {
  return a && b && a.kind === b.kind && a.text === b.text && JSON.stringify(a.params) === JSON.stringify(b.params) && a.dir === b.dir &&
    String(a.dim) === String(b.dim) && a.name === b.name && a.desc === b.desc && a.notes === b.notes && a.tex === b.tex && a.edit === b.edit;
}
// 编辑区原来有内容、而且和刚开页时不一样（用户写过或在编辑已保存的统计量）时，留“恢复原来的内容”
function xdMethodOffer(snap) {
  if (!snap) return;
  const blank = snap.text === METHOD_TEMPLATES.formula && !snap.params.length && snap.name === "我的统计量" && !snap.desc && !snap.notes && !snap.tex && !snap.edit;
  if (blank) return;
  setTimeout(() => {   // 等这一步填完再比较：内容真被换掉了才提示
    if (!xdMethodSame(snap, xdMethodSnap())) xdRestoreOffer("method", "methodEditor", () => xdMethodRestore(snap));
  }, 0);
}
function xdMethodOpen() {
  if (typeof METHOD_INITED !== "undefined" && !METHOD_INITED && typeof methodInit === "function") methodInit();
  adGo("method");
  if (!$("methodText")) throw adErr(adT("页面上找不到“定义统计量”页的编辑区", "The statistic editor is not on the page"), true);
}
// 把公式、参数表、方向、变量个数填进编辑区（其余回到“新建”后的样子由调用方决定）
function xdMethodFill(p) {
  if (METHOD_KIND !== "formula") methodSwitch("formula");
  methodSetCode(p.text); adMark("methodText");
  methodSetParams((p.params || []).map(q => ({ ...q, source: "user" })));
  adSet("methodDir", p.direction); adSet("methodDim", p.dim);
}
function xdMethodCheck(p, got) {
  if (got.kind !== "formula" || xdNorm(got.text) !== xdNorm(p.text)) throw adErr(adT("公式没填对", "Could not fill the formula"), true);
  adCheck({ direction: p.direction, dim: p.dim }, got);
  const w = (p.params || []).map(q => [q.name, q.default]), g = (got.params || []).map(q => [q.name, q.default === "" ? undefined : q.default]);
  if (JSON.stringify(w) !== JSON.stringify(g)) throw adErr(adT("参数表没填对", "Could not fill the parameter table"), true);
}

Object.assign(AI_DRIVERS, {
  async validate_formula_statistic(act) {
    const p = act.params;
    xdMethodOpen();
    const snap = xdMethodSnap();
    xdMethodFill(p);
    xdMethodOffer(snap);
    let got; try { got = methodDefinition(); } catch (e) { throw adErr(e.message); }
    xdMethodCheck(p, got);
    await xdRun("methodValidateBtn", "methodMsg", "methodValOut");
  },

  async save_formula_statistic(act) {
    const p = act.params;
    xdMethodOpen();
    const snap = xdMethodSnap();
    METHOD_EDIT_ID = null;                        // 只能新建：不覆盖正在编辑的那一个（同页面“新建”按钮）
    xdMethodFill(p);
    adSet("methodName", p.name); adSet("methodDesc", p.description || ""); adSet("methodNotes", p.notes || "");
    methodSetTex(p.formula_tex || []);
    xdMethodOffer(snap);
    let got; try { got = methodDefinition(); } catch (e) { throw adErr(e.message); }
    xdMethodCheck(p, got);
    if (got.name !== String(p.name).trim()) throw adErr(adT("名称没填对", "Could not fill the name"), true);
    const n0 = (typeof METHOD_LIST !== "undefined" ? METHOD_LIST : []).length;
    await adClickWait("methodSaveBtn", { msg: "methodMsg", done: () => !!METHOD_EDIT_ID });
    if (!METHOD_EDIT_ID) throw adErr(adT("页面没有保存", "The page did not save"));
    const list = $("methodList"); if (list && METHOD_LIST.length > n0 && list.scrollIntoView) $("methodMsg").scrollIntoView({ block: "center" });
  },

  async methods_section_text(act) {
    const p = act.params;
    xdMethodOpen();
    await methodLoadList();
    const i = METHOD_LIST.findIndex(m => m.id === p.id);
    if (i < 0) throw adErr(adT(`控制图库里没有编号为 ${p.id} 的自定义统计量`, `There is no custom statistic ${p.id} in the chart library`));
    const rows = [...document.querySelectorAll("#methodList tr")].filter(r => r.querySelector("button"));
    const btn = rows[i] && rows[i].querySelectorAll("button")[2];   // 每行的按钮：编辑、做 ARL 校准与扫描、生成方法章节、删除
    if (!btn) throw adErr(adT("页面上找不到“生成方法章节”按钮", "The “methods section” button is not on the page"), true);
    btn.id = btn.id || "aiMethodsTextBtn";
    const out = $("methodTextOut");
    await adClickWait(btn.id, { done: () => !!out.querySelector("textarea, .msg.err"), timeout: 120000 });
    const err = out.querySelector(".msg.err"); if (err) throw adErr(err.textContent.trim());
  },
});

// ================================================================ 文献知识库：问知识库（本地回答）
Object.assign(AI_DRIVERS, {
  async knowledge_ask(act) {
    const p = act.params;
    adGo("knowledge");
    if (typeof knowledgeInit === "function" && !KB_INITED) knowledgeInit();
    await xdUntil(() => $("kbQuestion") && $("kbAskBtn"));
    const tab = document.querySelector('#knowledgeBox .kb-tabs button[data-kb="ask"]');
    if (tab) tab.click(); else if (typeof kbShowTab === "function") kbShowTab("ask");
    adSet("kbQuestion", p.question);
    if ($("kbQuestion").value.trim() !== String(p.question).trim()) throw adErr(adT("问题没填上", "Could not fill the question"), true);
    await xdRun("kbAskBtn", "kbAskMsg", "kbAskOut");
    if (KB.lastQuestion !== String(p.question).trim()) throw adErr(adT("页面没有回答这个问题", "The page did not answer"));
  },
});

// ================================================================ 研究笔记本：新建研究方案（按模板生成，不保存）
Object.assign(AI_DRIVERS, {
  async notebook_plan_template(act) {
    const p = act.params;
    const box = $("notebookBox");
    if (!box) throw adErr(adT("页面上找不到研究笔记本", "The notebook is not on the page"), true);
    const old = box.firstElementChild;
    adGo("notebook");                             // 打开这一页时会重新读笔记本、整页重画：等它画完再点
    await xdUntil(() => box.firstElementChild && box.firstElementChild !== old && (box.querySelector(".nbtabs") || box.querySelector(".msg.err")), 15000);
    const e0 = box.querySelector(":scope > .msg.err"); if (e0) throw adErr(e0.textContent.trim());
    const tab = box.querySelector('.nbtabs button[data-kind="plan"]');
    if (!tab) throw adErr(adT("页面上找不到“研究方案”", "“Research plans” is not on the page"), true);
    tab.click();
    const nb = $("nbNewBtn"); if (!nb) throw adErr(adT("页面上找不到“新建研究方案”按钮", "“New research plan” is not on the page"), true);
    nb.click();
    if (!$("nbTopic")) throw adErr(adT("页面上找不到研究主题的输入框", "The topic field is not on the page"), true);
    adSet("nbTopic", p.topic); adSet("nbPlanKind", p.plan_kind);
    adCheck({ topic: String(p.topic), plan_kind: p.plan_kind }, { topic: $("nbTopic").value, plan_kind: $("nbPlanKind").value });
    await adClickWait("nbTemplateBtn", { msg: "nbTemplateMsg", done: () => !$("nbTemplateBtn"), timeout: 60000 });
  },
});

// ================================================================ 绘图页
Object.assign(AI_DRIVERS, {
  async diagram_check(act) {
    const p = act.params;
    adGo("diagram");
    const ta = $("diagText"); if (!ta) throw adErr(adT("页面上找不到绘图的编辑框", "The diagram editor is not on the page"), true);
    const old = ta.value;
    ta.value = p.text; adMark(ta);
    ta.dispatchEvent(new Event("input", { bubbles: true }));
    if (typeof diagTimer !== "undefined") clearTimeout(diagTimer);   // 不等页面的自动重画，直接排一次
    if (old.trim() && old !== p.text) xdRestoreOffer("diagram", "diagText", () => {
      ta.value = old; ta.dispatchEvent(new Event("change", { bubbles: true }));
    });
    await diagRender();
    const m = $("diagMsg");
    if (m && m.classList.contains("err")) throw adErr(m.textContent.trim());
    if (!$("diagOut").querySelector("svg")) throw adErr(adT("页面没有画出图", "The page drew no diagram"));
    const out = $("diagOut"); if (out.scrollIntoView) out.scrollIntoView({ block: "start" });
  },
});
