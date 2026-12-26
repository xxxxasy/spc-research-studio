"use strict";
// 案例应用 → 真实数据集：把真实数据放在用它做案例的地方。
//  - 列出内置的 NIST / NAB 实测数据（隐藏了的不列）、已下载的公开数据集、你导入的真实数据和“我的数据集”库里的导入数据；
//    模拟、因果生成和示例数据留在“数据中心”。数据不另存：这里只是列出来，点一下放进数据集列表。
//  - “用这个数据做案例分析”：自动选列、子组、控制图和第一阶段长度，画控制图（第一阶段估计控制限、第二阶段监控），
//    给出诊断和下一步；也可以改设置重算，或带着设置去“质量控制图”页继续调整。
//  - 结果登记成“质量控制图”的最近一次计算（recordCall / recordResult），所以论文初稿页“从分析结果填入”、报告页、
//    AI 助手和导出项目都能用到；图都经 figure() → FigStyle 导出（SVG、300 / 600 dpi PNG、PDF）。
//  - 页面下方是“公开数据集目录”（data.js 的 renderCatalog 负责画，本页显示时刷新）。
// 依赖 common.js（$、el、post、setDatasets、goPage、insightBlock、table）、cc.js（renderCc）、data.js（useDataset、dpHealth、renderCatalog，可选）。

const CS = { list: null, plan: null, last: null, ds: null };
const csEn = () => typeof LANG !== "undefined" && LANG === "en";
const csT = (zh, en) => (csEn() ? en : zh);
const CS_CHARTS = [["imr", "I-MR 图（单值-移动极差）", "I-MR"], ["xbar_r", "X̄-R 图", "X̄-R"], ["xbar_s", "X̄-S 图", "X̄-S"],
  ["c", "C 图（缺陷数）", "c chart"], ["ewma", "EWMA 图", "EWMA"], ["cusum", "CUSUM 图", "CUSUM"]];

function csMsg(node, text, err) { node.className = "msg" + (err ? " err" : text ? " ok" : ""); node.textContent = text || ""; }

async function csLoad() {
  const box = $("casesList"); if (!box) return;
  try { CS.list = await post("/api/case/datasets", {}); }
  catch (e) { box.innerHTML = ""; box.append(el("p", { class: "msg err" }, e.message)); return; }
  csRenderList();
}

// 卡片上的小图：这份数据按自动设置画出来的控制图（真实计算结果，不是示意）；滚到眼前才算，算过的留着
const CS_THUMBS = new Map();
function csThumbSvg(r) {
  const p = r.result.panels[0], y = p.y, n = y.length, W = 420, H = 104, L = 2, R = 2, TT = 8, B = 8;
  const lim = [...(p.ucl || []), ...(p.lcl || [])].filter(Number.isFinite), all = [...y.filter(Number.isFinite), ...lim];
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "data-nofs": "1", class: "cs-thumb", "aria-label": csT("这份数据的控制图缩略图", "Thumbnail control chart of this dataset") });
  if (!all.length) return svg;
  let lo = Math.min(...all), hi = Math.max(...all); if (!(hi > lo)) { hi += 1; lo -= 1; }
  const X = i => L + (W - L - R) * (n < 2 ? .5 : i / (n - 1)), Y = v => TT + (H - TT - B) * (1 - (v - lo) / (hi - lo));
  const path = (a, attrs) => { let d = "", open = false; (a || []).forEach((v, i) => { if (!Number.isFinite(v)) { open = false; return; } d += `${open ? "L" : "M"}${X(i).toFixed(1)},${Y(v).toFixed(1)}`; open = true; });
    if (d) svg.append(svgEl("path", { d, fill: "none", ...attrs })); };
  path(p.cl, { class: "ct-cl" }); path(y, { class: "ct-y" }); path(p.ucl, { class: "ct-lim" }); path(p.lcl, { class: "ct-lim" });
  const hot = y.map((v, i) => i).filter(i => (Number.isFinite((p.ucl || [])[i]) && y[i] > p.ucl[i]) || (Number.isFinite((p.lcl || [])[i]) && y[i] < p.lcl[i]));
  const every = Math.max(1, Math.ceil(hot.length / 300));
  hot.filter((_, k) => k % every === 0).forEach(i => svg.append(svgEl("circle", { cx: X(i).toFixed(1), cy: Y(y[i]).toFixed(1), r: n > 200 ? 1.6 : 2.6, class: "ct-hot" })));
  return svg;
}
const CS_SEEN = typeof IntersectionObserver === "undefined" ? null : new IntersectionObserver(es => es.forEach(async e => {
  if (!e.isIntersecting) return;
  CS_SEEN.unobserve(e.target);
  const box = e.target, id = box.dataset.ds;
  try {
    if (!CS_THUMBS.has(id)) CS_THUMBS.set(id, homePost("/api/case/run", { dataset: id }));
    const r = await CS_THUMBS.get(id), p = r.result.panels[0], n = p.y.length;
    const out = p.y.filter((v, i) => (Number.isFinite((p.ucl || [])[i]) && v > p.ucl[i]) || (Number.isFinite((p.lcl || [])[i]) && v < p.lcl[i])).length;
    box.replaceChildren(csThumbSvg(r), el("p", { class: "small" }, `${csEn() ? r.result.chart_name.en : r.result.chart_name.zh} · ${r.plan.column} · ` + csT(`${n} 个点，${out} 个超出控制限`, `${n} points, ${out} beyond the limits`)));
  } catch (err) { box.remove(); }
}), { rootMargin: "200px" });

// 没有单独英文字段的中文说明（用途、备注、步骤、数据集名）走对照表；自己导入的数据名查不到时原样显示
const csV = s => (csEn() && typeof trEn === "function" ? trEn(String(s || "")) : s);
function csCard(item) {
  const card = el("div", { class: "dp-card cs-card", "data-kind": item.kind, "data-key": item.key || item.id || "" });
  const head = el("div", { class: "cs-head" });
  head.append(el("span", { class: "dp-card-title" }, csEn() && item.name_en ? item.name_en : csV(item.name)));
  const badge = { builtin: item.origin, public: csT("公开数据", "Public"), mine: csT("我导入的", "Imported"), library: csT("我的数据集库", "My datasets") }[item.kind];
  if (badge) head.append(el("span", { class: "dp-badge dp-real" }, badge));
  const lic = (item.license || "").split(" (")[0].split("（")[0];
  if (lic) head.append(el("span", { class: "dp-badge" }, lic));
  if (item.hidden) head.append(el("span", { class: "dp-badge" }, csT("已隐藏", "Hidden")));
  if (item.loaded) head.append(el("span", { class: "dp-badge" }, csT("已载入", "Loaded")));
  card.append(head);
  if (item.loaded && item.id && CS_SEEN && typeof homePost === "function") { const th = el("div", { class: "cs-thumbbox", "data-ds": item.id }); card.append(th); CS_SEEN.observe(th); }
  const size = [];
  if (item.rows) size.push(csT(`${item.rows} 行 × ${item.cols} 列`, `${item.rows} rows × ${item.cols} columns`));
  if (item.size) size.push(csT(`文件约 ${item.size}`, `file about ${item.size}`));
  if (size.length) card.append(el("p", { class: "small cs-size" }, csT("规模：", "Size: ") + size.join(csT("，", ", "))));
  if ((item.variables || []).length) card.append(el("p", { class: "small cs-vars", title: item.variables.join(", ") }, csT("变量：", "Variables: ") + item.variables.join(csT("、", ", "))));
  const purpose = csEn() && item.purpose_en ? item.purpose_en : csV(item.purpose);
  if (purpose) card.append(el("p", { class: "dp-purpose" }, purpose));
  if (item.note) card.append(el("p", { class: "small" }, csV(item.note)));
  const sug = csEn() ? item.suggest_en || csV(item.suggest) : item.suggest;
  if (sug) { const p = el("p", { class: "small cs-suggest" }); p.append(el("b", {}, csT("建议分析：", "Suggested analysis: ")), document.createTextNode(sug)); card.append(p); }
  const steps = (csEn() && item.steps_en) || item.steps || [];
  if (steps.length) {
    const how = el("details", { class: "cs-how" });
    how.append(el("summary", {}, csT("怎么用（分步做法）", "How to use it (step by step)")));
    const ol = el("ol", { class: "small" }); steps.forEach(t => ol.append(el("li", {}, csV(t)))); how.append(ol);
    card.append(how);
  }
  if (item.source || item.license) {
    const src = el("p", { class: "small dp-cite" });
    if (item.source) src.append(el("span", {}, csT("出处与引用：", "Source and citation: ") + item.source), el("br"));
    if (item.license) src.append(el("span", {}, csT("许可：", "Licence: ") + item.license));
    if (item.source_page && /^https:\/\//.test(item.source_page)) {
      src.append(document.createTextNode(" "));
      src.append(el("a", { href: item.source_page, target: "_blank", rel: "noopener noreferrer" }, csT("来源页面", "Source page")));
    }
    card.append(src);
  }
  const ops = el("div", { class: "actions" });
  const go = el("button", { class: "primary btn-small cs-go", type: "button" }, csT("用这个数据做案例分析", "Run a case study with these data"));
  const m = el("div", { class: "msg" });
  go.onclick = () => csOpen(item, go, m);
  ops.append(go);
  card.append(ops, m);
  return card;
}

function csGroup(title, desc, items) {
  const g = el("div", { class: "cs-group" });
  g.append(el("h3", {}, zhEn(`${title}（${items.length}）`, `${title} (${items.length})`)));   // 英文用半角括号（feat4 扫描；切换语言时整页重画）
  if (desc) g.append(el("p", { class: "small" }, desc));
  const cards = el("div", { class: "cs-cards" });   // 卡片网格：按宽度一行 1–4 张
  items.forEach(it => cards.append(csCard(it)));
  if (items.length) g.append(cards);
  return g;
}

function csRenderList() {
  const box = $("casesList"); if (!box || !CS.list) return;
  box.innerHTML = "";
  const L = CS.list;
  const mine = [...(L.mine || []), ...(L.library || [])];
  box.append(csGroup(csT("我的真实数据", "My real data"),
    mine.length ? csT("你导入的文件和“我的数据集”库里保存的导入数据。", "Files you imported and imported data saved in My datasets.")
      : csT("还没有。在“数据中心 → 数据”页右上角“导入文件”导入 CSV / Excel 后会出现在这里。", "None yet. Import a CSV / Excel file on Data Center → Data and it appears here."), mine));
  box.append(csGroup(csT("内置真实数据（NIST / NAB 实测）", "Built-in real data (NIST / NAB)"),
    csT("仓库自带的公有领域 / 开放许可的实测数据，可以直接写进论文（按“出处与引用”注明来源）。", "Public-domain / openly licensed measurements shipped with the console; cite them as shown."), L.builtin || []));
  if ((L.public || []).length) box.append(csGroup(csT("已下载的公开数据集", "Downloaded public datasets"),
    csT("在本页下方“公开数据集目录”里下载到这台电脑的数据。", "Datasets downloaded from the public catalogue below."), L.public));
  if ((L.hidden || []).length) box.append(el("p", { class: "small" }, csT(`其中 ${L.hidden.length} 份内置数据设为“隐藏”：只是启动时不自动放进数据集列表，在这里照样可以用。`,
    `${L.hidden.length} built-in datasets are hidden: they are not loaded at start-up but can still be used here.`)));
  if (L.checked) box.append(el("p", { class: "small" }, csT(`出处和许可的核对日期：${L.checked}；发表或分发前请再到来源页面核对。`,
    `Sources and licences checked on ${L.checked}; check the source page again before publishing.`)));
}

async function csOpen(item, btn, m) {
  btn.disabled = true; csMsg(m, csT("正在载入……", "Loading…"));
  try {
    const r = await post("/api/case/open", { kind: item.kind, key: item.key, id: item.id, name: item.name });
    if (typeof setDatasets === "function") setDatasets(r.datasets);
    csMsg(m, "");
    CS.ds = r.dataset; CS.plan = r.plan;
    await csRun({});
    const out = $("caseOut"); if (out && out.scrollIntoView) out.scrollIntoView({ behavior: "smooth", block: "start" });
  } catch (e) { csMsg(m, e.message, true); }
  finally { btn.disabled = false; }
}

function csSettings() {
  const ds = CS.ds, p = CS.plan || {};
  const box = el("div", { class: "cs-settings row" });
  const nums = ds.numeric || [];
  const mk = (id, label, node) => { const d = el("div"); d.append(el("label", { for: id }, label), node); box.append(d); return node; };
  // 列选择按列角色标注（编号、时间、分组列不会被当成测量值自动选上）；打开时仍是这次计划用的列
  const col = mk("csCol", csT("数据列", "Column"), el("select", { id: "csCol" }));
  if (typeof columnSelect === "function") columnSelect(col, ds, { role: "measure" }); else nums.forEach(c => col.append(el("option", { value: c }, c)));
  if ([...col.options].some(o => o.value === p.column)) col.value = p.column;
  const chart = mk("csChart", csT("控制图", "Chart"), el("select", { id: "csChart" }));
  CS_CHARTS.forEach(([v, zh, en]) => chart.append(el("option", { value: v }, csEn() ? en : zh))); chart.value = p.chart;
  const by = mk("csBy", csT("子组列（X̄ 图用）", "Subgroup column (X̄ charts)"), el("select", { id: "csBy" }));
  if (typeof columnSelect === "function") columnSelect(by, ds, { kind: "all", allowNone: true, noneText: csT("（不分子组）", "(none)"), role: "group" });
  else { by.append(el("option", { value: "" }, csT("（不分子组）", "(none)"))); (ds.columns || []).forEach(c => by.append(el("option", { value: c }, c))); }
  by.value = p.by || "";
  // 字段旁写明有效范围（2 到 总点数，和质量控制图页一样；填总点数表示没有第二阶段）；超出范围时后端拒绝并说明，不会悄悄换成别的值
  const maxP1 = p.units ? p.units : null;
  const rng = maxP1 ? `（${csT("有效范围", "valid")} 2–${maxP1}${csT("；填满则没有监控段", "; the maximum leaves no monitoring segment")}）` : "";
  const ph = mk("csPhase1", csT(p.subgrouped ? "第一阶段子组数" : "第一阶段点数", p.subgrouped ? "Phase I subgroups" : "Phase I points") + rng,
    el("input", { id: "csPhase1", type: "number", min: "2", step: "1", value: String(p.phase1 || ""), ...(maxP1 ? { max: String(maxP1) } : {}) }));
  const again = el("button", { type: "button", id: "csRerun" }, csT("按这些设置重新分析", "Re-run with these settings"));
  const m = el("div", { class: "msg", id: "csRunMsg" });
  again.onclick = () => {
    const req = { column: col.value, chart: chart.value, phase1: ph.value.trim() === "" ? undefined : Number(ph.value) };
    if (chart.value === "xbar_r" || chart.value === "xbar_s") req.by = by.value;
    // 同一列不能既当数据列又当子组列（和控制图页、统计分析页的同列检查一样）
    if (req.by && req.by === req.column) {
      const e = new Error(csT(`数据列和子组列选了同一列“${req.column}”：同一列不能既当数据又当子组。请另选一列作子组列。`,
        `The data column and the subgroup column are the same column “${req.column}”. Choose another subgroup column.`));
      e.field = "csBy"; if (typeof fail === "function") fail(again, m, e); else csMsg(m, e.message, true); return;
    }
    csRun(req, again, m);
  };
  const acts = el("div", { class: "actions" });
  acts.append(again);
  const wrap = el("div");
  wrap.append(box, acts, m);
  return wrap;
}

async function csRun(over, btn, m) {
  const out = $("caseSummary"); if (!out || !CS.ds) return;
  const rs = typeof ResultState !== "undefined" ? ResultState : null;   // 结果区的“旧结果 / 计算中”标记
  if (rs) rs.begin("cases");
  if (btn) btn.disabled = true;
  if (m) csMsg(m, csT("正在分析……", "Analysing…"));
  else { out.innerHTML = ""; out.append(el("p", { class: "msg" }, csT("正在分析……", "Analysing…"))); const c = $("caseChartOut"); if (c) { c.innerHTML = ""; c.classList.add("hidden"); } }
  try {
    const r = await post("/api/case/run", { dataset: CS.ds.id, ...over });
    CS.last = r; CS.plan = r.plan;
    csRecord(r);
    csShow(r);
    if (rs) rs.done("cases");
    // 从“改设置重新分析”点的：整块重画后保持这个折叠框打开，焦点放回“重新分析”按钮
    if (btn) { const adv = document.querySelector(".cs-adv"); if (adv) adv.open = true; const b2 = $("csRerun"); if (b2 && b2.focus) b2.focus(); }
  } catch (e) {
    if (m) { csMsg(m, e.message, true); if (rs) rs.onFail(btn, m, e); }
    else { out.innerHTML = ""; out.append(el("p", { class: "msg err" }, e.message)); if (rs) rs.failed("cases"); }
  } finally { if (btn) btn.disabled = false; }
}

// 登记成“质量控制图”的最近一次计算：论文初稿页“从分析结果填入”、报告页“加入报告”、AI 助手和导出项目读的是这一份
function csRecord(r) {
  const res = { ...r.result, interpretation: r.case_interpretation || r.result.interpretation };
  try {
    if (typeof recordCall === "function") recordCall("/api/stats/chart", r.request);
    if (typeof recordResult === "function") recordResult("/api/stats/chart", res);
    if (typeof registerPageResult === "function") registerPageResult("cases", r.request, { plan: r.plan, diagnosis: r.diagnosis, arl0: r.arl0, result: res });
  } catch (e) { /* 只是记录，失败不影响显示 */ }
}

function csShow(r) {
  const sumBox = $("caseSummary"), chartBox = $("caseChartOut");
  if (!sumBox || !chartBox) return;
  sumBox.innerHTML = "";
  const p = r.plan;
  sumBox.append(el("h2", {}, csT("案例分析：", "Case study: ") + csV(p.dataset_name)));
  const steps = el("ol", { class: "small cs-steps" });
  const unit = p.subgrouped ? csT(" 个子组", " subgroups") : csT(" 个点", " points");
  steps.append(el("li", {}, csT(`数据：${p.dataset_name}，列 ${p.column}${p.by ? "，子组列 " + p.by : ""}${p.size ? `，每 ${p.size} 个相邻点取均值` : ""}。`,
    `Data: ${csV(p.dataset_name)}, column ${p.column}${p.by ? ", subgroups by " + p.by : ""}${p.size ? `, means of ${p.size} consecutive points` : ""}.`)));
  steps.append(el("li", {}, csT(`第一阶段：前 ${p.phase1}${unit}估计控制限；之后 ${p.units - p.phase1}${unit}是第二阶段（监控）。`,
    `Phase I: the first ${p.phase1}${unit} estimate the limits; the other ${p.units - p.phase1}${unit} are Phase II (monitoring).`)));
  const a0 = r.arl0 && r.arl0.arl ? Math.round(r.arl0.arl) : null;
  steps.append(el("li", {}, csT("控制图：", "Chart: ") + (csEn() ? r.result.chart_name.en : r.result.chart_name.zh)
    + csT("，判异规则：西方电气", ", rules: Western Electric") + (a0 ? csT(`（在控 ARL₀≈${a0}）。`, ` (in-control ARL₀ ≈ ${a0}).`) : csT("。", "."))));
  steps.append(el("li", {}, csT("诊断（白话）：见下方“智能解读”的主要发现（第一阶段、第二阶段、和在控 ARL₀ 比、自相关等）；图可以从“导出 ▾”存成论文用的格式。",
    "Diagnosis in plain words: the findings of the interpretation below (Phase I, Phase II, comparison with the in-control ARL₀, autocorrelation…); export the figures from “Export ▾”.")));
  // 最要紧的几项直接写出来（用了哪列、第一阶段多少点、哪种图），理由收在下面
  sumBox.append(el("p", { class: "cs-brief" }, csT(`列 ${p.column}${p.by ? "，按 " + p.by + " 分组" : ""}。前 ${p.phase1}${unit}估计控制限，之后 ${p.units - p.phase1}${unit}用来监控。${r.result.chart_name.zh}，西方电气规则。`,
    `Column ${p.column}${p.by ? ", subgroups by " + p.by : ""}. The first ${p.phase1}${unit} estimate the limits; the other ${p.units - p.phase1} are monitored. ${r.result.chart_name.en}, Western Electric rules.`)));
  const how = el("details", { class: "cs-how" });
  how.append(el("summary", {}, csT("这次分析用了哪些设置，为什么", "Settings of this analysis, and why")), steps);
  sumBox.append(how);
  const why = [csEn() ? p.preset_en : p.preset, ...((csEn() ? p.reasons_en : p.reasons) || [])].filter(Boolean);
  if (why.length) { const ul = el("ul", { class: "small" }); why.forEach(t => ul.append(el("li", {}, t))); how.append(el("p", { class: "small" }, csT("为什么这样选：", "Why these choices:")), ul); }
  if (CS.ds) {
    const adv = el("details", { class: "cs-adv" });
    adv.append(el("summary", {}, csT("改设置重新分析", "Change the settings and re-run")), csSettings());
    sumBox.append(adv);
  }
  const nx = el("div", { class: "actions cs-next" });
  nx.append(el("span", { class: "small" }, csT("下一步：", "Next: ")));
  (r.next || []).forEach(n => {
    const b = el("button", { type: "button", class: "btn-small", "data-page": n.page }, csEn() ? n.en : n.zh);
    b.onclick = () => csGoNext(n.page);
    nx.append(b);
  });
  sumBox.append(nx);
  chartBox.innerHTML = "";
  chartBox.classList.remove("hidden");
  try {
    const interp = r.case_interpretation || r.result.interpretation;
    if (interp && typeof insightBlock === "function") chartBox.append(insightBlock(interp, "control_chart", r.result));
    if (typeof renderCc === "function") renderCc(r.result, chartBox, {});
  } catch (e) { chartBox.append(el("p", { class: "msg err" }, e.message)); }
}

// 带着这次的设置去别的页面
function csGoNext(page) {
  const id = CS.ds && CS.ds.id, p = CS.plan || {};
  if (!id) return;
  if (page === "health") {
    goPage("data");
    if (typeof dpHealth === "function") dpHealth(id);
    return;
  }
  if (page === "paper" || page === "project") { goPage(page); return; }   // 结果已登记，在那一页点“从分析结果填入”或导出
  if (typeof useDataset === "function") useDataset(id, page); else goPage(page);
  if (page === "cc") {
    const set = (sid, v) => { const n = $(sid); if (n && v !== undefined && v !== null && [...(n.options || [])].some(o => o.value === String(v))) { n.value = String(v); n.dispatchEvent(new Event("change", { bubbles: true })); } };
    set("ccChart", p.chart);
    if (typeof syncCcForm === "function") syncCcForm();
    set("ccCol", p.column);
    if (p.by) { set("ccSubMode", "column"); set("ccBy", p.by); }
    else if (p.size) { set("ccSubMode", "size"); const s = $("ccSize"); if (s) s.value = p.size; }
    const ph = $("ccPhase1"); if (ph) ph.value = p.phase1;
    if (typeof ccRunNow === "function") ccRunNow();
  }
}

function casesInit() {
  const box = $("casesBox"); if (!box || box.dataset.ready) return;
  box.dataset.ready = "1";
  // 数据集铺满整行（卡片网格），案例分析结果放在下面，点按钮后自动滚到结果
  const list = el("div", { class: "panel cs-listpanel", "data-noi18n": "" });   // 清单和小结自己有中英两份；控制图结果交给通用翻译
  list.append(el("h2", {}, csT("真实数据集", "Real datasets")));
  list.append(el("div", { id: "casesList" }, csT("正在读取……", "Loading…")));
  const out = el("div", { id: "caseOut" });
  out.append(el("div", { class: "panel", id: "caseSummary", "data-open": "", "data-noi18n": "" }, csT("在上面选一份数据，点“用这个数据做案例分析”：自动选列和控制图，第一阶段估计控制限、第二阶段监控，再给出诊断和下一步。",
    "Pick a dataset above and click “Run a case study”: the column and chart are chosen automatically, Phase I estimates the limits, Phase II monitors, and a diagnosis with next steps follows.")));
  out.append(el("div", { class: "panel hidden", id: "caseChartOut" }));
  box.append(list, out);
  // 结果上方的“＋ 加入报告”（report.js 在本文件之后载入，所以在这里才登记）
  if (typeof REP_TARGETS !== "undefined" && typeof attachRepBar === "function") {
    REP_TARGETS.caseChartOut = { label: "真实数据案例分析", api: ["/api/stats/chart"] };
    attachRepBar("caseChartOut");
  }
  if (typeof DOCK_PAGES !== "undefined" && !DOCK_PAGES.cases)
    DOCK_PAGES.cases = { apis: ["/api/stats/chart"], chips: ["这个案例的结论可靠吗？控制限的前提成立吗？", "这个案例写进论文的实证一节时要交代哪些设置？"] };
  csLoad();
}

document.addEventListener("pageshown", ev => {
  if (ev.detail.name !== "cases") return;
  if (!$("casesBox") || !$("casesBox").dataset.ready) casesInit(); else csLoad();
  if (typeof renderCatalog === "function") renderCatalog();   // 下方的公开数据集目录
});
document.addEventListener("langchange", () => {
  const box = $("casesBox"); if (!box || !box.dataset.ready) return;
  box.innerHTML = ""; delete box.dataset.ready; casesInit();
  if (CS.last) csShow(CS.last);
});
if (typeof onDatasets === "function") onDatasets(() => { if ($("casesList") && CS.list && !document.getElementById("tab-cases").classList.contains("hidden")) csLoad(); });

if (typeof module !== "undefined") module.exports = { csCard, csRenderList, csGoNext, csShow, csRecord, casesInit, CS, CS_CHARTS };
