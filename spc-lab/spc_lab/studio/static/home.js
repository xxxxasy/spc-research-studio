"use strict";
// 首页：项目标题 → “从这里开始”三个快捷入口 → 五个研究模块（按研究顺序）→ 最近访问 / 工具箱 → 全部功能（按类别）。
// 快捷入口和模块按钮都用 common.js 的 doStep() 执行（跳页、选分析种类、滚到对应按钮）。

// “从这里开始”：三个最常用的起点
const HOME_QUICK = [
  { t: "一键 ARL 对比", d: "把几张控制图校准到同一 ARL₀，再在一串偏移上比较 ARL₁ 和 ARL 曲线。", icon: "curve", mod: "sim",
    step: { go: "sweep", focus: "swRun" } },
  { t: "载入示例数据", d: "放入 NIST 公开数据和几份模拟数据，然后打开“数据”页查看。", icon: "database", mod: "data",
    step: { go: "data", act: "samples" } },
  { t: "设计因果数据集", d: "画出变量之间的因果关系，在根因上加故障，生成带标签的数据。", icon: "causal", mod: "data",
    step: { go: "causal" } },
];

// 五个研究模块：每个模块 2–3 个关键操作（模块的编号、名称、图标、包含的页面见 common.js 的 MODULES）
const HOME_MODULES = {
  data: { d: "导入自己的数据、载入公开数据集，或按因果结构生成带标签的数据。", actions: [
    { t: "导入 CSV / Excel", go: "data", focus: "importPanel" },
    { t: "公开数据集目录", go: "data", focus: "dsCatalog" },
    { t: "设计因果数据集", go: "causal" } ] },
  method: { d: "选择或定义监控统计量：经典质量控制图、参数优化设计，以及你自己的新统计量。", actions: [
    { t: "定义新统计量（即将推出）", go: "method" },
    { t: "质量控制图", go: "cc" },
    { t: "优化设计", go: "opt" } ] },
  sim: { d: "设定过程和故障，校准到同一 ARL₀，做偏移扫描和多图对比。", actions: [
    { t: "模拟与 ARL", go: "sim" },
    { t: "ARL₀ 校准与偏移扫描", go: "sweep" },
    { t: "多图对比与故障定位", go: "cmp" } ] },
  empirical: { d: "在真实数据上做检验、过程能力、多元监控、报警解释和预测。", actions: [
    { t: "统计分析", go: "analysis" },
    { t: "可解释报警", go: "alarm" },
    { t: "多元与测量系统", go: "msa" } ] },
  export: { d: "把结果收进报告，自动写方法与结果草稿，导出 Word / PDF 和高分辨率图片。", actions: [
    { t: "报告与项目", go: "report" },
    { t: "流程图与技术路线图", go: "diagram" } ] },
};

function renderHomeTop() {
  const q = $("homeQuick");
  if (q) {
    q.innerHTML = "";
    HOME_QUICK.forEach((c, i) => {
      const b = el("button", { class: "quick mod-" + c.mod, type: "button" });
      const txt = el("span", { class: "qtext" });
      txt.append(el("b", {}, c.t), el("span", { class: "d" }, c.d));
      b.append(el("span", { class: "qnum" }, String(i + 1)), icon(c.icon, "ico qico"), txt, icon("arrow", "ico go"));
      b.onclick = () => doStep(c.step);
      q.append(b);
    });
  }
  const box = $("homeModules");
  if (box) {
    box.innerHTML = "";
    MODULES.filter(m => HOME_MODULES[m.id]).forEach(m => {
      const info = HOME_MODULES[m.id];
      const card = el("div", { class: "modcard mod-" + m.id });
      const head = el("div", { class: "modcardhead" });
      head.append(el("span", { class: "modnum" }, String(m.num)), icon(m.icon, "ico modico"), el("b", {}, m.name));
      const acts = el("div", { class: "modacts" });
      info.actions.forEach(a => {
        const b = el("button", { type: "button" });
        b.append(icon(PAGE_ICONS[a.go] || "arrow"), document.createTextNode(a.t));
        b.onclick = () => doStep(a);
        acts.append(b);
      });
      card.append(head, el("p", {}, info.d), acts);
      box.append(card);
    });
  }
  const tools = $("homeTools");
  if (tools) {
    tools.innerHTML = "";
    const m = MODULES.find(x => x.id === "tools");
    (m ? m.pages : []).forEach(pg => {
      const b = el("button", { class: "toolbtn", type: "button" });
      b.append(icon(PAGE_ICONS[pg] || "arrow"), document.createTextNode(PAGE_TITLES[pg] || pg));
      b.onclick = () => goPage(pg);
      tools.append(b);
    });
  }
  renderRecent();
}

// “最近”：最近打开过的页面（存在浏览器本地）
function renderRecent() {
  const box = $("homeRecent"); if (!box) return;
  box.innerHTML = "";
  const list = recentPages();
  if (!list.length) { box.append(el("p", { class: "small" }, "还没有打开过其他页面。从上面的模块或“从这里开始”挑一个吧。")); return; }
  list.forEach(pg => {
    const m = moduleOf(pg);
    const b = el("button", { class: "recent" + (m ? " mod-" + m.id : ""), type: "button" });
    b.append(icon(PAGE_ICONS[pg] || "arrow"), el("span", {}, PAGE_TITLES[pg] || pg));
    if (m && m.num) b.append(el("span", { class: "tag gray" }, m.name));
    b.onclick = () => goPage(pg);
    box.append(b);
  });
}

const METHOD_CATS = [
  { title: "数值模拟", cards: [
    { t: "单条路径演示", d: "生成一条带故障的模拟序列，看各控制图何时报警。", go: "sim", focus: "runPath", tag: "智能解读" },
    { t: "蒙特卡洛 ARL 比较", d: "把各图校准到同一 ARL₀，比较不同偏移下的 ARL₁。", go: "sim", focus: "runArl", tag: "智能解读" },
    { t: "生成模拟数据集", d: "按设定的过程和故障生成数据，供分析页使用。", go: "data", focus: "simDs" } ] },
  { title: "数据处理", cards: [
    { t: "导入 CSV / Excel", d: "自动识别分隔符和编码，支持 .xlsx 多工作表。", go: "data", focus: "file" },
    { t: "数据整理", d: "选列、删缺失、宽表转长表、加子组列。", go: "data", focus: "dsList" } ] },
  { title: "描述与检验", cards: [
    { t: "正态性检验", d: "Shapiro-Wilk、Anderson-Darling、偏度峰度和概率图。", go: "analysis", kind: "normality", tag: "智能解读" },
    { t: "假设检验", d: "t 检验、比例、方差、方差分析和非参数检验共 12 种。", go: "analysis", kind: "test", tag: "智能解读" } ] },
  { title: "质量控制", cards: [
    { t: "过程能力分析", d: "Cp、Cpk、Pp、Ppk、Cpm、PPM，可做 Box-Cox 变换。", go: "analysis", kind: "capability", tag: "智能解读" },
    { t: "控制图库", d: "EWMA、CUSUM、MEWMA、MCUSUM、T²、PCA、机器学习等，参数可调。", go: "sim", focus: "charts", tagFn: () => (typeof METHODS !== "undefined" && METHODS.length ? `${METHODS.length} 种` : "") },
    { t: "经典质量控制图", d: "I-MR、Xbar-R、Xbar-S、P、NP、U、C、Laney、Z-MR，带 8 条判异规则。", go: "cc", ccChart: "xbar_r", tag: "智能解读" },
    { t: "运行图与帕累托图", d: "游程检验看聚集、趋势、振荡；帕累托图找主要缺陷类别。", go: "cc", ccChart: "run", tag: "智能解读" } ] },
  { title: "研究对比", cards: [
    { t: "多图对比与故障定位", d: "一张表一张图：ARL₀、ARL₁、检出率、延迟、误报和定位；模拟或带标签的真实数据。", go: "cmp", tag: "智能解读" },
    { t: "预测模型", d: "趋势回归、ARIMA、指数平滑、灰色 GM(1,1)，给出预测区间，并用残差控制图找异常。", go: "forecast", tag: "智能解读" },
    { t: "优化设计控制图", d: "遗传算法、粒子群、模拟退火选 EWMA、CUSUM 参数；X̄ 图经济设计。", go: "opt", tag: "智能解读" },
    { t: "多元与测量系统", d: "T² 与 PCA 多元控制图、量具 R&R、方差分析与 Tukey 比较。", go: "msa", tag: "智能解读" },
    { t: "可解释报警", d: "报警后找出变化从哪行开始、是阶跃还是漂移、哪个变量出问题、像哪类旧故障。", go: "alarm", tag: "智能解读" } ] },
  { title: "AI 与报告", cards: [
    { t: "AI 助手", d: "用你自己的密钥，让 AI 调用控制台功能并核对数字；每页右下角也能带着这一页的结果问 AI。", go: "ai" },
    { t: "分步教程", d: "八个跟着做的教程，从画第一张控制图到导出报告，都用自带的示例数据。", go: "help" },
    { t: "一键流程", d: "正态性 → 控制图 → 过程能力等几步一次跑完；也能把做过的分析存成流程，换数据重放。", go: "flow", tag: "智能解读" },
    { t: "一键报告与项目复现", d: "收集结果，自动写方法、结果、讨论草稿（可让 AI 润色），一键导出 Word / PDF；图片可导出 300 dpi 以上 PNG、SVG、PDF；保存数据、参数和随机种子。", go: "report" },
    { t: "流程图与技术路线图", d: "用文字写节点和箭头，自动排版；技术路线图、监控流程、工程背景示意图模板。", go: "diagram" } ] },
  { title: "研究记录", cards: [
    { t: "研究笔记本", d: "研究方案模板与规格冻结、文献卡片（Zotero 导入）、论文笔记、实验记录、待办与进度。", go: "notebook" } ] },
];

function renderHome() {
  const box = $("methodCats"); if (!box) return;
  box.innerHTML = "";
  METHOD_CATS.forEach(cat => {
    const sec = el("div", { class: "cat" }); sec.append(el("h3", {}, cat.title));
    const grid = el("div", { class: "cards" });
    cat.cards.forEach(c => {
      const b = el("button", { class: "mcard" + (c.soon ? " soon" : "") });
      b.append(el("b", {}, c.t), el("span", { class: "d" }, c.d));
      const tag = c.soon ? `即将加入 · ${c.soon}` : (c.tagFn ? c.tagFn() : c.tag);
      if (tag) b.append(el("span", { class: "tag" + (c.soon ? " gray" : "") }, tag));
      if (!c.soon) b.onclick = () => openMethod(c);
      grid.append(b);
    });
    sec.append(grid); box.append(sec);
  });
}

function openMethod(c) {
  if (c.ccChart && $("ccChart")) { $("ccChart").value = c.ccChart; $("ccChart").dispatchEvent(new Event("change")); }
  goPage(c.go);
  if (c.kind && $("anKind")) { $("anKind").value = c.kind; $("anKind").dispatchEvent(new Event("change")); }
  if (c.focus && $(c.focus)) setTimeout(() => $(c.focus).scrollIntoView({ behavior: "smooth", block: "center" }), 50);
}

onDatasets(list => { const s = $("statDs"); if (s) s.textContent = list.length; });
fetch("/api/methods").then(r => r.json()).then(j => { const s = $("statCharts"); if (s) s.textContent = j.methods.length; renderHome(); }).catch(() => {});
renderHome();
renderHomeTop();
document.addEventListener("langchange", () => { renderHome(); renderHomeTop(); });

// 第一次打开某页时自动跑一个示例，避免看到空白页
document.addEventListener("pageshown", (ev) => {
  const { name, first } = ev.detail;
  if (name === "home") renderRecent();
  if (!first) return;
  if (name === "sim") {
    let tries = 0;
    const go = () => {
      if ($("pathOut").childElementCount) return;
      if (!$("charts").childElementCount) { if (tries++ < 40) setTimeout(go, 250); return; }
      $("runPath").click();
    };
    go();
  } else if (name === "analysis") {
    let tries = 0;
    const go = () => {
      if ($("anOut").querySelector(".insight")) return;
      if (!$("anCol").value) { if (tries++ < 40) setTimeout(go, 250); return; }
      $("anRun").click();
    };
    go();
  }
});
