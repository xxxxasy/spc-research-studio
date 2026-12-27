"use strict";
// 各页顶部的三行说明（这是做什么的、什么时候用、怎么填）和“运行示例”按钮；以及“AI 助手”页和“问 AI”抽屉里的“测试连接”按钮。
// 只通过 DOM 插入，不改各页自己的脚本。说明文字中英文各写一份（容器带 data-noi18n，不经对照表翻译）。
// 示例步骤：["set", 元素 id, 值]、["ds", 数据集下拉框 id, 名称里的一段]、["multi", 多选框 id, [值…]]、["click", 按钮 id]。
// “ds”这一步要的示例还没载入时，只载入这一份。
// 空状态里的“用内置数据试一下”（ux.js）也用这里的示例：when() 为真的那个优先，没有就用第一个；more 里的只给它用，页面顶部不另放按钮。
// 设值后会触发 change 事件，让页面按新设置显示对应的输入框。依赖 common.js（$、el、post、goPage、loadSampleData）。

const EXPLAINERS = {
  opt: {
    zh: ["这是做什么的：用遗传算法、粒子群、模拟退火和网格搜索为控制图挑参数。统计设计在 ARL₀ 不低于目标的前提下让 ARL₁ 最小；经济设计让每小时的总费用最小。",
         "什么时候用：已经决定用 EWMA / CUSUM 或 X̄ 图，想知道 λ、L、k、h 或抽样间隔、样本量怎么定，或者要在论文里给出“最优设计”。",
         "怎么填：先选问题；统计设计填要尽快发现的偏移 δ 和 ARL₀ 下限；经济设计把各项费用和时间换成自己工序的数；再勾选算法，点“开始优化”。"],
    en: ["What it does: picks chart parameters with a genetic algorithm, particle swarm, simulated annealing and grid search. Statistical design minimises ARL₁ subject to ARL₀ at least the target; economic design minimises the hourly cost.",
         "When to use it: you have chosen EWMA / CUSUM or an X̄ chart and need λ, L, k, h or the sampling interval and sample size, or you want an optimal design for a paper.",
         "How to fill it in: choose the problem; for statistical design enter the shift δ to detect and the minimum ARL₀; for economic design replace the costs and times with your own; tick the algorithms and click Optimise."],
    examples: [
      { zh: "运行示例：EWMA 统计设计", en: "Run example: EWMA statistical design",
        steps: [["set", "optProblem", "statistical"], ["set", "optChart", "ewma"], ["set", "optDelta", "1"], ["set", "optDeltaHi", ""],
                ["set", "optArl0", "370"], ["set", "optBudget", "400"], ["set", "optSeed", "1"], ["click", "optRun"]] },
      { zh: "运行示例：X̄ 图经济设计", en: "Run example: X̄ chart economic design", when: () => $("optProblem").value === "economic",
        steps: [["set", "optProblem", "economic"], ["set", "optNmax", "30"], ["set", "optBudget", "400"], ["set", "optSeed", "1"], ["click", "optRun"]] },
    ] },
  forecast: {
    zh: ["这是做什么的：用趋势回归、ARIMA、指数平滑或灰色模型拟合时间序列，给出预测值和预测区间，并对残差画控制图。",
         "什么时候用：数据有趋势、季节或自相关，直接画控制图会误报；先用模型去掉可预测的部分，再监控残差。",
         "怎么填：选数据集和按时间排好的列，选模型；月度数据季节周期填 12；点“计算”。"],
    en: ["What it does: fits trend regression, ARIMA, exponential smoothing or a grey model, gives forecasts with intervals, and puts the residuals on a control chart.",
         "When to use it: the data have trend, seasonality or autocorrelation, so a plain chart would false-alarm; model the predictable part and monitor the residuals.",
         "How to fill it in: pick the dataset and the time-ordered column, choose a model, enter 12 as the season length for monthly data, and click Compute."],
    examples: [{ zh: "运行示例：月度产量 Holt-Winters", en: "Run example: monthly output, Holt-Winters",
      steps: [["ds", "fcDs", "月度产量"], ["set", "fcCol", "output"], ["set", "fcModel", "holt_winters"], ["set", "fcPeriod", "12"],
              ["set", "fcH", "12"], ["click", "fcRun"]] }] },
  msa: {
    zh: ["这是做什么的：多元控制图（Hotelling T²、PCA）同时监控几个相关变量；量具 R&R 判断测量系统；方差分析检验因子和交互作用。",
         "什么时候用：几个质量特性彼此相关、分开画单变量图会漏报或误报；或者要先确认测量系统可用。",
         "怎么填：选分析类型和数据集，选至少 2 个变量列；第二阶段填前多少行是受控参考数据；点“开始分析”。"],
    en: ["What it does: multivariate charts (Hotelling T², PCA) monitor several correlated variables; gauge R&R checks the measurement system; ANOVA tests factors and interactions.",
         "When to use it: several quality characteristics are correlated, so separate univariate charts miss or over-signal; or you need to confirm the measurement system first.",
         "How to fill it in: choose the analysis and dataset, pick at least two variable columns; for phase II enter how many leading rows are in-control reference data; click Run analysis."],
    examples: [{ zh: "运行示例：四变量过程的 T² 图", en: "Run example: T² chart for the four-variable process",
      steps: [["set", "msaKind", "hotelling"], ["ds", "msaDs", "带历史故障记录"], ["multi", "msaCols", ["temperature", "pressure", "flow", "purity"]],
              ["set", "msaPhase", "phase2"], ["set", "msaRef", "300"], ["click", "msaRun"]] }],
    more: [
      { when: () => $("msaKind").value === "gauge",
        steps: [["ds", "msaDs", "量具"], ["set", "msaGy", "measurement"], ["set", "msaGpart", "part"], ["set", "msaGop", "operator"], ["set", "msaGtol", "0.3"], ["click", "msaRun"]] },
      { when: () => $("msaKind").value === "glm",
        steps: [["ds", "msaDs", "收率"], ["set", "msaAy", "yield"], ["multi", "msaAf", ["temperature", "catalyst"]], ["click", "msaRun"]] },
      { when: () => $("msaKind").value === "pca",
        steps: [["ds", "msaDs", "带历史故障记录"], ["multi", "msaCols", ["temperature", "pressure", "flow", "purity"]], ["set", "msaPhase", "phase2"], ["set", "msaRef", "300"], ["click", "msaRun"]] },
    ] },
  alarm: {
    zh: ["这是做什么的：控制图报警之后，判断变化从哪一行开始、是什么类型的变化、哪个变量出了问题、像哪类历史故障。",
         "什么时候用：已经有报警，需要写清楚“为什么报警”，或者要和故障记录对照找原因。",
         "怎么填：选数据集和变量列，填前多少行是受控数据；有历史故障记录列就选上；点“解释报警”。"],
    en: ["What it does: after an alarm, estimates where the change began, what kind of change it is, which variable is involved and which past fault it resembles.",
         "When to use it: you have an alarm and need to explain it, or want to match it against a fault log.",
         "How to fill it in: choose the dataset and variables, enter how many leading rows are in control, pick the fault-history column if you have one, and click Explain alarm."],
    examples: [{ zh: "运行示例：带故障记录的过程", en: "Run example: process with fault history",
      steps: [["ds", "alDs", "带历史故障记录"], ["multi", "alCols", ["temperature", "pressure", "flow", "purity"]], ["set", "alRef", "300"],
              ["set", "alLabel", "fault_log"], ["click", "alRun"]] }] },
  sweep: {
    zh: ["这是做什么的：把几张控制图校准到同一个 ARL₀，再在一串偏移量上比较 ARL₁、SDRL 和中位运行长度，给出表格和曲线。",
         "什么时候用：论文仿真一节要比较新方法和基准图，或者想看某张图对哪种大小的偏移最敏感。",
         "怎么填：过程和控制图在“单条路径与 ARL”页设好；这里填目标 ARL₀、相对容差（% 目标）和偏移网格（起点、终点、步长），点“一键校准并扫描”。"],
    en: ["What it does: calibrates several charts to the same ARL₀, then compares ARL₁, SDRL and median run length over a grid of shifts, with a table and curves.",
         "When to use it: the simulation section of a paper compares a new method with benchmarks, or you want to see which shift sizes a chart detects best.",
         "How to fill it in: set the process and charts on the Single path & ARL page; here enter the target ARL₀, the relative tolerance (% of target) and the shift grid (start, stop, step), then click Calibrate and sweep."],
    examples: [{ zh: "运行示例：0–3σ 快速扫描", en: "Run example: quick sweep from 0 to 3σ",
      steps: [["set", "swTarget", "370"], ["set", "swTol", "5"], ["set", "swMethod", "mc_bisect"], ["set", "swStart", "0"], ["set", "swStop", "3"],
              ["set", "swStep", "0.5"], ["set", "swPrecision", "fast"], ["click", "swRun"]] }] },
  causal: {
    zh: ["这是做什么的：用结构方程写变量之间的因果关系，在根因变量上加故障，生成带故障、根因和受影响变量标签的数据集。",
         "什么时候用：要检验故障诊断或根因定位方法，需要“知道真相”的模拟数据。",
         "怎么填：先选一个模板，改方程或在图上拖拽调整；选根因变量和故障类型、δ、τ；点“生成数据集”。"],
    en: ["What it does: writes causal relations as structural equations, injects a fault at a root-cause variable, and generates data labelled with the fault, root cause and affected variables.",
         "When to use it: to test fault diagnosis or root-cause localisation you need simulated data where the truth is known.",
         "How to fill it in: start from a template, edit the equations or drag on the graph, choose the root variable, fault type, δ and τ, then click Generate dataset."],
    examples: [{ zh: "运行示例：解析模板并画因果图", en: "Run example: parse the template and draw the graph", steps: [["click", "causalParse"]] }] },
  method: {
    zh: ["这是做什么的：用公式或代码定义你自己的监控统计量，验证后存进控制图库，和 EWMA、MEWMA 一样参与校准、扫描和对比。",
         "什么时候用：你提出了一个新统计量，想在同一套标准下和经典控制图比较。",
         "怎么填：写名称、变量个数和一句话说明，在编辑框写统计量；先点“验证（试运行）”，没问题再“保存到控制图库”。"],
    en: ["What it does: defines your own monitoring statistic by formula or code, validates it and adds it to the chart library, where it is calibrated, swept and compared like EWMA or MEWMA.",
         "When to use it: you have proposed a new statistic and want to compare it with classic charts on equal terms.",
         "How to fill it in: enter a name, the number of variables and a one-line description, write the statistic, click Validate (trial run) and then Save to chart library."],
    examples: [{ zh: "运行示例：验证编辑框里的统计量", en: "Run example: validate the statistic in the editor", steps: [["click", "methodValidateBtn"]] }] },
  cmp: {
    zh: ["这是做什么的：把几张控制图放在同一个 ARL₀ 下比较检出快慢、检出率、误报和故障定位；可以用模拟，也可以用标好故障的真实数据。",
         "什么时候用：要给出“哪张图更好、差别是否显著”的对比表。",
         "怎么填：选对比方式；模拟方式在“单条路径与 ARL”页设好过程和控制图，这里填偏移量和精度；真实数据选数据集、监控列和故障标签列；点“开始对比”。"],
    en: ["What it does: compares charts at a common ARL₀ on detection speed, detection rate, false alarms and fault localisation, by simulation or on fault-labelled real data.",
         "When to use it: you need a table showing which chart is better and whether the difference is significant.",
         "How to fill it in: choose the mode; for simulation set the process and charts on the Single path & ARL page and enter shifts and precision here; for real data choose the dataset, columns and label column; click Compare."],
    examples: [{ zh: "运行示例：模拟对比（快速）", en: "Run example: simulation comparison (fast)",
      steps: [["set", "cmpMode", "simulation"], ["set", "cmpDeltas", "0.5, 1, 2, 3"], ["set", "cmpPrec", "fast"], ["click", "cmpRun"]] },
      { zh: "运行示例：带故障标签的数据", en: "Run example: fault-labelled data", when: () => $("cmpMode").value === "labeled",
        steps: [["set", "cmpMode", "labeled"], ["ds", "cmpDs", "三变量过程"], ["multi", "cmpCols", ["temperature"]], ["set", "cmpLabel", "fault"], ["set", "cmpNormal", "0"],
                ["set", "cmpPhase1", "600"], ["set", "cmpCalib", "simulated"], ["set", "cmpTarget", "370"], ["set", "cmpCause", ""], ["click", "cmpRun"]] }] },
  analysis: {
    zh: ["这是做什么的：正态性检验、过程能力（Cp、Cpk、Pp、Ppk）和常用假设检验，结果下面自动给出解读。",
         "什么时候用：实证分析前检查数据是否正态、过程是否满足规格，或者比较两组、多组数据。",
         "怎么填：选数据集和分析种类，选数据列；过程能力填规格上下限和子组方式；点“计算”。"],
    en: ["What it does: normality tests, process capability (Cp, Cpk, Pp, Ppk) and common hypothesis tests, with an automatic interpretation.",
         "When to use it: before an empirical study, to check normality and whether the process meets its specs, or to compare groups.",
         "How to fill it in: choose the dataset, the analysis and the column; for capability enter the spec limits and subgrouping; click Compute."],
    examples: [{ zh: "运行示例：轴径的过程能力", en: "Run example: capability of the shaft diameter",
      steps: [["ds", "anDs", "轴径"], ["set", "anKind", "capability"], ["set", "anCol", "diameter"], ["set", "anLsl", "9.95"], ["set", "anUsl", "10.05"],
              ["set", "anSubMode", "column"], ["set", "anSubCol", "subgroup"], ["click", "anRun"]] }],
    more: [{ when: () => $("anKind").value === "normality", steps: [["ds", "anDs", "轴径"], ["set", "anCol", "diameter"], ["click", "anRun"]] }] },
  cc: {
    zh: ["这是做什么的：用真实或模拟数据画经典控制图（I-MR、X̄-R、P、U 等），自动套用判异规则并给出解读。",
         "什么时候用：要看一个过程现在是否受控，或者在论文实证里展示第一阶段的控制图。",
         "怎么填：选数据集和控制图类型，选数据列和子组方式，选判异规则；点“画控制图”。"],
    en: ["What it does: draws classic control charts (I-MR, X̄-R, P, U and others) from real or simulated data, applies run rules and interprets the result.",
         "When to use it: to check whether a process is in control now, or to show a phase I chart in a case study.",
         "How to fill it in: choose the dataset and chart type, the column and subgrouping, and the run rules; click Draw chart."],
    examples: [{ zh: "运行示例：轴径 X̄-R 图", en: "Run example: X̄-R chart of the shaft diameter",
      steps: [["ds", "ccDs", "轴径"], ["set", "ccChart", "xbar_r"], ["set", "ccCol", "diameter"], ["set", "ccSubMode", "column"], ["set", "ccBy", "subgroup"],
              ["set", "ccRules", "we"], ["click", "ccRun"]] }] },
};
const EXPLAINER_PAGES = Object.keys(EXPLAINERS);
const EXPLAINER_CLOSED_KEY = "spc-explainer-closed";

const expEn = () => typeof LANG !== "undefined" && LANG === "en";
function expLs(key, dflt) { try { const v = JSON.parse(localStorage.getItem(key)); return v == null ? dflt : v; } catch (e) { return dflt; } }
function expLsSet(key, v) { try { localStorage.setItem(key, JSON.stringify(v)); } catch (e) { /* 存不下就算了 */ } }

// 按一组步骤填表并点按钮；返回 {ok, message}
async function explainerRunSteps(steps) {
  const fire = (e, type) => e.dispatchEvent(new Event(type, { bubbles: true }));
  // 只认示例数据本身：用户自己的数据名称里碰巧有“轴径”时，不能拿它当示例
  const findDs = (sel, part) => {
    const d = typeof exampleDs === "function" ? exampleDs(part) : null;
    return d ? [...sel.options].find(o => o.value === d.id) : null;
  };
  for (const [kind, id, value] of steps) {
    const e = $(id);
    if (!e) return { ok: false, message: (expEn() ? "Missing field: " : "页面上找不到：") + id };
    if (kind === "set") {
      if (e.tagName === "SELECT" && value !== "" && ![...e.options].some(o => o.value === String(value)))
        return { ok: false, message: (expEn() ? "Option not available: " : "选项不可用：") + value };
      e.value = String(value); fire(e, "change");
    } else if (kind === "ds") {
      let o = findDs(e, value);
      if (!o && typeof loadSampleData === "function") { try { await loadSampleData({ match: value }); } catch (err) { /* 下面统一提示 */ } o = findDs(e, value); }
      if (!o) return { ok: false, message: expEn() ? "The sample data could not be loaded. Please try again."
                                                   : "示例数据没有载入成功，请再试一次。" };
      e.value = o.value; fire(e, "change");
    } else if (kind === "multi") {
      const want = new Set(value);
      [...e.options].forEach(o => { o.selected = want.has(o.value); });
      fire(e, "change");
    } else if (kind === "click") {
      e.click();
    }
  }
  return { ok: true, message: expEn() ? "Example filled in and started; results appear on the right." : "已填好示例并开始运行，结果显示在右边。" };
}

// 这一页现在最合适的示例（空状态里的“用内置数据试一下”用）
function explainerPick(page) {
  const cfg = EXPLAINERS[page]; if (!cfg) return null;
  const all = [...(cfg.examples || []), ...(cfg.more || [])];
  return all.find(x => { try { return !!(x.when && x.when()); } catch (e) { return false; } }) || all[0] || null;
}

function explainerRender(page) {
  const sec = $("tab-" + page), cfg = EXPLAINERS[page];
  if (!sec || !cfg) return;
  const head = sec.querySelector(".pagehead");
  let box = sec.querySelector(".explainer");
  if (!box) {
    box = el("details", { class: "explainer panel", "data-noi18n": "", "data-page": page });
    if (head) head.insertAdjacentElement("afterend", box); else sec.prepend(box);
    box.addEventListener("toggle", () => {
      const st = expLs(EXPLAINER_CLOSED_KEY, {}); st[page] = !box.open; expLsSet(EXPLAINER_CLOSED_KEY, st);
    });
  }
  const en = expEn();
  box.open = !expLs(EXPLAINER_CLOSED_KEY, {})[page];
  box.innerHTML = "";
  const sum = el("summary", {}, en ? "What this page does, when to use it, how to fill it in" : "这是做什么的、什么时候用、怎么填");
  box.append(sum);
  const lines = el("div", { class: "small exp3" });
  (en ? cfg.en : cfg.zh).forEach(t => lines.append(el("p", {}, t)));
  box.append(lines);
  if (cfg.examples && cfg.examples.length) {
    const acts = el("div", { class: "actions" });
    const msg = el("span", { class: "small" });
    msg.style.marginLeft = "8px";
    cfg.examples.forEach(ex => {
      const b = el("button", { class: "btn-small", type: "button" }, en ? ex.en : ex.zh);
      b.onclick = async () => {
        b.disabled = true;
        try { const r = await explainerRunSteps(ex.steps); msg.textContent = r.message; msg.style.color = r.ok ? "" : "var(--danger-text)"; }
        catch (e) { msg.textContent = e.message; msg.style.color = "var(--danger-text)"; }
        finally { b.disabled = false; }
      };
      acts.append(b);
    });
    acts.append(msg);
    box.append(acts);
  }
}

// ---------------------------------------------------------------- 测试 AI 连接
const AITEST_TEXT = {
  ok: ["已连接", "Connected"], not_configured: ["未配置", "Not configured"], error: ["出错", "Error"],
  btn: ["测试连接", "Test connection"], busy: ["正在测试…", "Testing…"],
};
const aiT = (k) => AITEST_TEXT[k][expEn() ? 1 : 0];

const AITEST_LAST = new Map();   // 输出框 -> 最近一次结果：换语言时按新语言重写
function aiTestShow(out, r) {
  const color = r.status === "ok" ? "var(--success-text)" : (r.status === "not_configured" ? "var(--warning)" : "var(--danger-text)");
  out.style.color = color;
  const head = aiT(r.status in AITEST_TEXT ? r.status : "error");
  let detail = String(r.message || "").replace(/^(已连接|未配置|出错)[:：]\s*/, "");
  if (expEn() && r.status === "ok") detail = `${tr(r.provider_label || r.provider)}, ${r.latency_ms} ms`;
  out.textContent = detail ? `${head}：${detail}` : head;
  out.title = r.message || "";
}
async function aiTestRun(btn, out) {
  AITEST_LAST.delete(out); btn.disabled = true; out.textContent = aiT("busy"); out.style.color = "";
  try {
    const r = await post("/api/ai/test", {});
    AITEST_LAST.set(out, r); aiTestShow(out, r);
  } catch (e) {
    out.style.color = "var(--danger-text)"; out.textContent = `${aiT("error")}：${e.message}`;
  } finally { btn.disabled = false; }
}

function aiTestButton(where) {
  const wrap = el("span", { class: "aitest", "data-noi18n": "", "data-where": where });
  wrap.style.cssText = "display:inline-flex;align-items:center;gap:6px;flex-wrap:wrap";
  const btn = el("button", { class: "btn-small", type: "button", id: where === "page" ? "aiTestBtn" : "dockTestBtn" }, aiT("btn"));
  const out = el("span", { class: "small", id: where === "page" ? "aiTestOut" : "dockTestOut" });
  btn.onclick = () => aiTestRun(btn, out);
  wrap.append(btn, out);
  return wrap;
}

function aiTestInsert() {
  // “AI 助手”页的连接设置里已经有“测试连接”，页头不再放第二个；抽屉里没有设置栏，所以放一个
  const dockHead = document.querySelector("#dock .dockhead");
  if (dockHead && !dockHead.querySelector(".aitest")) {
    const b = aiTestButton("dock");
    b.style.marginLeft = "auto"; b.style.marginRight = "6px";
    const close = $("dockClose");
    if (close && close.parentNode === dockHead) dockHead.insertBefore(b, close); else dockHead.append(b);
  }
}
function aiTestRelabel() {
  document.querySelectorAll(".aitest button").forEach(b => { b.textContent = aiT("btn"); });
  AITEST_LAST.forEach((r, out) => aiTestShow(out, r));
}

function explainersInit() {
  aiTestInsert();
  document.querySelectorAll("section.tab").forEach(s => {
    const page = s.id.replace(/^tab-/, "");
    if (EXPLAINERS[page] && !s.classList.contains("hidden")) explainerRender(page);
  });
}

if (typeof document !== "undefined" && typeof module === "undefined") {
  document.addEventListener("pageshown", (ev) => {
    const name = ev.detail && ev.detail.name;
    if (EXPLAINERS[name]) {
      const sec = $("tab-" + name);
      if (sec && !sec.querySelector(".explainer")) explainerRender(name);
    }
    if (name === "ai" || $("dock")) aiTestInsert();
  });
  document.addEventListener("langchange", () => {
    document.querySelectorAll(".explainer").forEach(b => explainerRender(b.dataset.page));
    aiTestRelabel();
  });
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", explainersInit);
  else explainersInit();
}

if (typeof module !== "undefined") module.exports = { EXPLAINERS, EXPLAINER_PAGES, AITEST_TEXT };
