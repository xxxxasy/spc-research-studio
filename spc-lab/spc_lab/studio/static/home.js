"use strict";
// 首页：按类别排列的方法卡片（参考 SPSSPRO 的“按类别选方法 → 一键出结果 → 自动解读”流程，内容和样式是本项目自己的）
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
  { title: "科研工作台", cards: [
    { t: "SPC 研习台", d: "原来的科研工作台：研究计划、文献、实验记录。", action: "workbench" } ] },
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
  if (c.action === "workbench") return openWorkbench();
  if (c.ccChart && $("ccChart")) { $("ccChart").value = c.ccChart; $("ccChart").dispatchEvent(new Event("change")); }
  goPage(c.go);
  if (c.kind && $("anKind")) { $("anKind").value = c.kind; $("anKind").dispatchEvent(new Event("change")); }
  if (c.focus && $(c.focus)) setTimeout(() => $(c.focus).scrollIntoView({ behavior: "smooth", block: "center" }), 50);
}

async function openWorkbench() {
  const msg = $("wbMsg"); msg.textContent = "正在打开科研工作台……";
  try {
    const r = await post("/api/workbench/open", {});
    msg.textContent = "";
    window.open(r.url, "_blank", "noopener");
  } catch (e) { msg.textContent = e.message; }
}
$("openWorkbench").onclick = openWorkbench;

onDatasets(list => { const s = $("statDs"); if (s) s.textContent = list.length; });
fetch("/api/methods").then(r => r.json()).then(j => { $("statCharts").textContent = j.methods.length; renderHome(); }).catch(() => {});
renderHome();
document.addEventListener("langchange", renderHome);

// 第一次打开某页时自动跑一个示例，避免看到空白页
document.addEventListener("pageshown", (ev) => {
  const { name, first } = ev.detail;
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
