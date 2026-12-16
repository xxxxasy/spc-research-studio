"use strict";
// 案例应用 → 真实数据集：把真实数据放在用它做案例的地方。
//  - 列出内置的 NIST / NAB 实测数据（隐藏了的不列）、已下载的公开数据集、你导入的真实数据和“我的数据集”库里的导入数据；
//    模拟、因果生成和示例数据留在“数据中心”。数据不另存：这里只是列出来，点一下放进数据集列表。
//  - “用这个数据做案例分析”：自动选列、子组、控制图和第一阶段长度，画控制图（第一阶段估计控制限、第二阶段监控），
//    给出诊断和下一步；也可以改设置重算，或带着设置去“质量控制图”页继续调整。
// 依赖 common.js（$、el、post、setDatasets、goPage、insightBlock、table）、cc.js（renderCc）、data.js（useDataset、dpHealth，可选）。

const CS = { list: null, plan: null, last: null, ds: null };
const csEn = () => typeof LANG !== "undefined" && LANG === "en";
const csT = (zh, en) => (csEn() ? en : zh);
const CS_CHARTS = [["imr", "I-MR 图（单值-移动极差）", "I-MR"], ["xbar_r", "Xbar-R 图", "Xbar-R"], ["xbar_s", "Xbar-S 图", "Xbar-S"],
  ["c", "C 图（缺陷数）", "c chart"], ["ewma", "EWMA 图", "EWMA"], ["cusum", "CUSUM 图", "CUSUM"]];

function csMsg(node, text, err) { node.className = "msg" + (err ? " err" : text ? " ok" : ""); node.textContent = text || ""; }

async function csLoad() {
  const box = $("casesList"); if (!box) return;
  try { CS.list = await post("/api/case/datasets", {}); }
  catch (e) { box.innerHTML = ""; box.append(el("p", { class: "msg err" }, e.message)); return; }
  csRenderList();
}

function csCard(item) {
  const card = el("div", { class: "dp-card cs-card", "data-kind": item.kind, "data-key": item.key || item.id || "" });
  const head = el("div", { class: "cs-head" });
  head.append(el("span", { class: "dp-card-title" }, csEn() && item.name_en ? item.name_en : item.name));
  const badge = { builtin: item.origin, public: csT("公开数据", "Public"), mine: csT("我导入的", "Imported"), library: csT("我的数据集库", "My datasets") }[item.kind];
  if (badge) head.append(el("span", { class: "dp-badge dp-real" }, badge));
  const lic = (item.license || "").split(" (")[0].split("（")[0];
  if (lic) head.append(el("span", { class: "dp-badge" }, lic));
  if (item.rows) head.append(el("span", { class: "small" }, csT(`${item.rows} 行 × ${item.cols} 列`, `${item.rows} rows × ${item.cols} cols`)));
  card.append(head);
  const purpose = csEn() && item.purpose_en ? item.purpose_en : item.purpose;
  if (purpose) card.append(el("p", { class: "dp-purpose" }, purpose));
  if (item.note) card.append(el("p", { class: "small" }, item.note));
  const sug = csEn() ? item.suggest_en : item.suggest;
  if (sug) { const p = el("p", { class: "small cs-suggest" }); p.append(el("b", {}, csT("建议分析：", "Suggested analysis: ")), document.createTextNode(sug)); card.append(p); }
  if (item.source || item.license) {
    const src = el("p", { class: "small dp-cite" });
    if (item.source) src.append(el("span", {}, csT("出处与引用：", "Source: ") + item.source), el("br"));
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
  g.append(el("h3", {}, `${title}（${items.length}）`));
  if (desc) g.append(el("p", { class: "small" }, desc));
  items.forEach(it => g.append(csCard(it)));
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
    csT("在数据中心的“公开数据集目录”里下载到这台电脑的数据。", "Datasets downloaded from the public catalogue on Data Center."), L.public));
  if ((L.hidden || []).length) box.append(el("p", { class: "small" }, csT(`另有 ${L.hidden.length} 份内置数据已隐藏（在“数据中心 → 数据”页可以恢复）。`,
    `${L.hidden.length} built-in datasets are hidden (restore them on Data Center → Data).`)));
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
  const col = mk("csCol", csT("数据列", "Column"), el("select", { id: "csCol" }));
  nums.forEach(c => col.append(el("option", { value: c }, c))); col.value = p.column;
  const chart = mk("csChart", csT("控制图", "Chart"), el("select", { id: "csChart" }));
  CS_CHARTS.forEach(([v, zh, en]) => chart.append(el("option", { value: v }, csEn() ? en : zh))); chart.value = p.chart;
  const by = mk("csBy", csT("子组列（Xbar 图用）", "Subgroup column (Xbar charts)"), el("select", { id: "csBy" }));
  by.append(el("option", { value: "" }, csT("（不分子组）", "(none)")));
  (ds.columns || []).forEach(c => by.append(el("option", { value: c }, c))); by.value = p.by || "";
  const ph = mk("csPhase1", csT(p.subgrouped ? "第一阶段子组数" : "第一阶段点数", p.subgrouped ? "Phase I subgroups" : "Phase I points"),
    el("input", { id: "csPhase1", type: "number", min: "2", step: "1", value: String(p.phase1 || "") }));
  const again = el("button", { type: "button", id: "csRerun" }, csT("按这些设置重新分析", "Re-run with these settings"));
  const m = el("div", { class: "msg", id: "csRunMsg" });
  again.onclick = () => {
    const req = { column: col.value, chart: chart.value, phase1: +ph.value || undefined };
    if (chart.value === "xbar_r" || chart.value === "xbar_s") req.by = by.value;
    csRun(req, again, m);
  };
  const acts = el("div", { class: "actions" });
  acts.append(again);
  const wrap = el("div");
  wrap.append(box, acts, m);
  return wrap;
}

async function csRun(over, btn, m) {
  const out = $("caseOut"); if (!out || !CS.ds) return;
  if (btn) btn.disabled = true;
  if (m) csMsg(m, csT("正在分析……", "Analysing…"));
  else { out.innerHTML = ""; out.append(el("p", { class: "msg" }, csT("正在分析……", "Analysing…"))); }
  try {
    const r = await post("/api/case/run", { dataset: CS.ds.id, ...over });
    CS.last = r; CS.plan = r.plan;
    if (typeof registerPageResult === "function") { try { registerPageResult("cases", r.request, r.result); } catch (e) { /* 只是记录 */ } }
    csShow(r);
  } catch (e) {
    if (m) csMsg(m, e.message, true);
    else { out.innerHTML = ""; out.append(el("p", { class: "msg err" }, e.message)); }
  } finally { if (btn) btn.disabled = false; }
}

function csShow(r) {
  const out = $("caseOut"); out.innerHTML = "";
  const p = r.plan;
  const panel = el("div", { class: "panel" });
  panel.append(el("h2", {}, csT("案例分析：", "Case study: ") + p.dataset_name));
  const steps = el("ol", { class: "small cs-steps" });
  const unit = p.subgrouped ? csT("个子组", " subgroups") : csT("个点", " points");
  steps.append(el("li", {}, csT(`数据：${p.dataset_name}，列 ${p.column}${p.by ? "，子组列 " + p.by : ""}${p.size ? `，每 ${p.size} 个相邻点取均值` : ""}。`,
    `Data: ${p.dataset_name}, column ${p.column}${p.by ? ", subgroups by " + p.by : ""}${p.size ? `, means of ${p.size} consecutive points` : ""}.`)));
  steps.append(el("li", {}, csT(`第一阶段：前 ${p.phase1}${unit}估计控制限；之后 ${p.units - p.phase1}${unit}是第二阶段（监控）。`,
    `Phase I: the first ${p.phase1}${unit} estimate the limits; the other ${p.units - p.phase1}${unit} are Phase II (monitoring).`)));
  steps.append(el("li", {}, csT("控制图：", "Chart: ") + (csEn() ? r.result.chart_name.en : r.result.chart_name.zh) + csT("，判异规则：Western Electric。", ", rules: Western Electric.")));
  steps.append(el("li", {}, csT("诊断：见下方。", "Diagnosis: below.")));
  panel.append(steps);
  const why = [csEn() ? p.preset_en : p.preset, ...((csEn() ? p.reasons_en : p.reasons) || [])].filter(Boolean);
  if (why.length) { const ul = el("ul", { class: "small" }); why.forEach(t => ul.append(el("li", {}, t))); panel.append(el("p", { class: "small" }, csT("为什么这样选：", "Why these choices:")), ul); }
  if (CS.ds) panel.append(csSettings());
  const d = el("div", { class: "insight cs-diag" });
  d.append(el("h3", {}, csT("诊断", "Diagnosis")));
  const ul = el("ul"); ((csEn() ? r.diagnosis.en : r.diagnosis.zh) || []).forEach(t => ul.append(el("li", {}, t))); d.append(ul);
  panel.append(d);
  const nx = el("div", { class: "actions cs-next" });
  nx.append(el("span", { class: "small" }, csT("下一步：", "Next: ")));
  (r.next || []).forEach(n => {
    const b = el("button", { type: "button", class: "btn-small" }, csEn() ? n.en : n.zh);
    b.onclick = () => csGoNext(n.page);
    nx.append(b);
  });
  panel.append(nx);
  out.append(panel);
  const res = el("div", { class: "panel", id: "caseChartOut" });
  try {
    if (r.result.interpretation && typeof insightBlock === "function") res.append(insightBlock(r.result.interpretation, "control_chart", r.result));
    if (typeof renderCc === "function") renderCc(r.result, res, {});
  } catch (e) { res.append(el("p", { class: "msg err" }, e.message)); }
  out.append(res);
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
  if (typeof useDataset === "function") useDataset(id, page); else goPage(page);
  if (page === "cc") {
    const set = (sid, v) => { const n = $(sid); if (n && v !== undefined && v !== null && [...(n.options || [])].some(o => o.value === String(v))) { n.value = String(v); n.dispatchEvent(new Event("change")); } };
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
  box.setAttribute("data-noi18n", "");
  const grid = el("div", { class: "grid2" });
  const left = el("div", { class: "panel" });
  left.append(el("h2", {}, csT("真实数据集", "Real datasets")));
  left.append(el("div", { id: "casesList" }, csT("正在读取……", "Loading…")));
  const right = el("div", { id: "caseOut" });
  right.append(el("div", { class: "panel" }, csT("在左边选一份数据，点“用这个数据做案例分析”：自动选列和控制图，第一阶段估计控制限、第二阶段监控，再给出诊断和下一步。",
    "Pick a dataset on the left and click “Run a case study”: the column and chart are chosen automatically, Phase I estimates the limits, Phase II monitors, and a diagnosis with next steps follows.")));
  grid.append(left, right);
  box.append(grid);
  csLoad();
}

document.addEventListener("pageshown", ev => {
  if (ev.detail.name !== "cases") return;
  if (!$("casesBox") || !$("casesBox").dataset.ready) casesInit(); else csLoad();
});
document.addEventListener("langchange", () => {
  const box = $("casesBox"); if (!box || !box.dataset.ready) return;
  box.innerHTML = ""; delete box.dataset.ready; casesInit();
  if (CS.last) csShow(CS.last);
});
if (typeof onDatasets === "function") onDatasets(() => { if ($("casesList") && CS.list && !document.getElementById("tab-cases").classList.contains("hidden")) csLoad(); });

if (typeof module !== "undefined") module.exports = { csCard, csRenderList, csGoNext, CS, CS_CHARTS };
