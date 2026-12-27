"use strict";
// 新手引导：第一次打开控制台时，一步一步走过五个模块（数据中心 → 方法设计 → 仿真实验 → 案例应用 → 项目导出）。
// 每一步高亮页面上的一个地方，配一两句话，下面有进度点和“上一步 / 下一步 / 跳过”；Esc 跳过，左右方向键翻页。
// 演示用的示例数据（轴径，25 组 × 5 件）只在引导需要时临时放入本次会话（/api/data/samples {match}），不改“隐藏示例”的设置。
// 看完或跳过后记在浏览器里（spc-tour-done），以后不再自动出现；右上角“帮助” → “重新看新手引导”随时重看。
// 依赖 common.js（$、el、goPage、loadSampleData、DATASETS、LANG）。各页原来“第一次打开自动跑示例”的做法已去掉，示例集中在这里。

const TOUR_DONE_KEY = "spc-tour-done";
const TOUR_SAMPLE = "轴径";

// target：依次尝试的选择器，用第一个看得见的；都没有就不高亮、卡片放在屏幕中间。
// before：显示这一步之前要做的事（跳页、放示例数据、点按钮），可以是异步的。
const TOUR_STEPS = [
  { page: "home", target: [],
    zh: ["欢迎使用 SPC 科研控制台", "花一分钟走一遍五个模块：数据中心 → 方法设计 → 仿真实验 → 案例应用 → 项目导出。引导会临时放入一份示例数据（轴径，25 组 × 5 件）来演示，随时可以点“跳过”。"],
    en: ["Welcome to the SPC Research Console", "A one-minute walk through the five modules: Data Center → Method Design → Simulation Experiments → Case Studies → Project Export. The tour loads a sample dataset (shaft diameter, 25 subgroups × 5) just for this session; click Skip at any time."] },
  { page: "data", mod: "data", target: [".navmod.mod-data"], sample: true,
    zh: ["1 数据中心", "准备数据：导入自己的 CSV / Excel、生成模拟数据或文献结构预设，或在“因果数据集”页按因果结构生成带标签的数据。真实数据集（NIST / NAB 实测数据和公开数据集）在“案例应用 → 真实数据集”。"],
    en: ["1 Data Center", "Prepare data: import your own CSV / Excel, simulate data or use a literature preset, or generate labelled data from a causal structure on the Causal datasets page. Real datasets (NIST / NAB measurements and public datasets) are under Case Studies → Real datasets."] },
  { page: "data", target: ["#dsList", "#tab-data .pagehead"], sample: true,
    zh: ["示例数据已经放进来了", "列表里的“示例（模拟）：轴径”就是引导用的数据，只在这次打开期间存在。自己的数据点右上角“导入文件”。"],
    en: ["The sample data are loaded", "“Sample (simulated): shaft diameter” in this list is the tour's dataset and lasts only for this session. For your own data, click Import a file at the top right."] },
  { page: "method", mod: "method", target: [".navmod.mod-method"],
    zh: ["2 方法设计", "选择或定义监控统计量：用一句话、公式或代码定义新统计量，上传论文复现它的模拟；也有经典质量控制图和参数优化设计。"],
    en: ["2 Method Design", "Choose or define the monitoring statistic: describe a new one in words, a formula or code, or upload a paper to reproduce its simulation; classic control charts and optimal design are here too."] },
  { page: "cc", target: ["#ccOut", "#tab-cc .pagehead"], sample: true, before: () => tourRunCc(),
    zh: ["示例：一张 X̄-R 控制图", "这是用示例数据画的。图下面的“智能解读”先给结论，再列判断依据和下一步建议。自己做时：选数据集和控制图类型，点“画控制图”。"],
    en: ["Example: an X̄-R chart", "Drawn from the sample data. The interpretation below gives the conclusion first, then the criteria and next steps. On your own: pick a dataset and chart type, then click Draw chart."] },
  { page: "sim", mod: "sim", target: [".navmod.mod-sim"],
    zh: ["3 仿真实验", "不用真实数据：设定过程和故障，生成模拟数据，把各控制图校准到同一个 ARL₀ 后比较发现故障的速度。"],
    en: ["3 Simulation Experiments", "No real data needed: set a process and a fault, simulate, calibrate every chart to the same ARL₀ and compare how fast each detects the fault."] },
  { page: "sim", target: ["#pathOut", "#runPath"], before: () => tourRunPath(),
    zh: ["示例：一条带故障的模拟序列", "看故障从哪一点开始、每张图在哪一点报警。“校准与偏移扫描”页用蒙特卡洛做正式比较，固定随机种子就能完全复现。"],
    en: ["Example: one simulated series with a fault", "See where the fault starts and where each chart signals. The Calibration & shift sweep page makes the formal Monte Carlo comparison; a fixed seed makes it reproducible."] },
  { page: "analysis", mod: "empirical", target: [".navmod.mod-empirical"],
    zh: ["4 案例应用", "把方法用在真实数据上：正态性和过程能力、多元监控与测量系统、可解释报警（从哪行开始、哪个变量、像哪类旧故障）和预测。"],
    en: ["4 Case Studies", "Apply the methods to real data: normality and capability, multivariate monitoring and measurement systems, explainable alarms (where it began, which variable, which past fault) and forecasting."] },
  { page: "cases", target: ["#casesList", "#tab-cases .pagehead"],
    zh: ["真实数据集", "真实数据都放在这里：内置的 NIST / NAB 实测数据、下载的公开数据和你导入的数据，每份写了出处、许可和建议的分析。点“用这个数据做案例分析”，自动走完第一阶段、第二阶段、控制图选择和诊断。"],
    en: ["Real datasets", "All real data live here: built-in NIST / NAB measurements, downloaded public datasets and your imported data, each with source, licence and a suggested analysis. Click “Run a case study” for Phase I, Phase II, chart choice and a diagnosis in one go."] },
  { page: "project", mod: "export", target: [".navmod.mod-export"],
    zh: ["5 项目导出", "把整个项目带走：保存成一个项目文件，或把代码、数据、图表、设置和随机种子打成一个压缩包。论文初稿和报告是其中的导出格式。"],
    en: ["5 Project Export", "Take the whole project with you: save one project file, or pack code, data, figures, settings and random seeds into a zip. The paper draft and the report are export formats among these."] },
  { page: "project", target: ["#projMenuBtn"],
    zh: ["随时保存", "右上角的“项目文件”菜单里有“保存项目”和“打开项目”，每一页都能用。"],
    en: ["Save at any time", "The Project file menu at the top right has Save project and Open project, on every page."] },
  { page: "project", target: ["#helpMenuBtn"],
    zh: ["需要帮助时", "“帮助”里有使用指南（完整手册，带目录）和分步教程，也能重新看这个引导。各页顶部还有“运行示例”按钮。"],
    en: ["When you need help", "Help opens the user guide (the full manual with contents) and step-by-step tutorials, and replays this tour. Many pages also have Run example buttons at the top."] },
];

const TOUR = { on: false, step: 0, root: null, hole: null, card: null, seq: 0, sampleTried: false, keyHandler: null, onResize: null };
const tourEn = () => typeof LANG !== "undefined" && LANG === "en";
function tourActive() { return TOUR.on; }
function tourDone() { try { return JSON.parse(localStorage.getItem(TOUR_DONE_KEY)) === true; } catch (e) { return false; } }
function tourMarkDone() {
  try { localStorage.setItem(TOUR_DONE_KEY, "true"); } catch (e) { /* 存不下就算了 */ }
  // 引导已经走过每个模块：各模块“第一次打开”的入门卡片不再自动弹出（“教程”页里仍可手动看）
  try {
    const seen = JSON.parse(localStorage.getItem("spc-guide-seen") || "{}") || {};
    ["data", "method", "sim", "empirical", "export"].forEach(m => { seen[m] = true; });
    localStorage.setItem("spc-guide-seen", JSON.stringify(seen));
  } catch (e) { /* 忽略 */ }
}

// ---------------------------------------------------------------- 示例：数据、控制图、模拟路径
const tourSleep = (ms) => new Promise(r => setTimeout(r, ms));
function tourShaft() {
  return (typeof DATASETS !== "undefined" ? DATASETS : []).find(d => d.name && d.name.includes(TOUR_SAMPLE) && (d.columns || []).includes("diameter"));
}
async function tourEnsureSample() {
  if (tourShaft() || TOUR.sampleTried) return tourShaft();
  TOUR.sampleTried = true;
  try { if (typeof loadSampleData === "function") await loadSampleData({ match: TOUR_SAMPLE }); } catch (e) { console.warn(e); }
  return tourShaft();
}
// again = 真：已经有别的图也重画（首页“先用示例画一张图”用，点了就该看到示例的图）
async function tourRunCc(again) {
  const shaft = await tourEnsureSample();
  if (!shaft || !$("ccDs") || !$("ccRun")) return;
  if (!again && typeof CC !== "undefined" && CC.last && $("ccOut") && $("ccOut").querySelector("svg")) return;   // 已经有图了
  for (let k = 0; k < 20 && ![...$("ccDs").options].some(o => o.value === shaft.id); k++) await tourSleep(100);
  const fire = (id, v) => { const e = $(id); if (!e) return; e.value = v; e.dispatchEvent(new Event("change", { bubbles: true })); };
  fire("ccDs", shaft.id);
  if (typeof fillCcColumns === "function") fillCcColumns(shaft);
  fire("ccChart", "xbar_r"); fire("ccSubMode", "column");
  if (typeof syncCcForm === "function") syncCcForm();
  fire("ccCol", "diameter"); fire("ccBy", "subgroup");
  $("ccRun").click();
  for (let k = 0; k < 30 && !($("ccOut").querySelector("svg")); k++) await tourSleep(150);
}
async function tourRunPath() {
  const out = $("pathOut"), run = $("runPath");
  if (!out || !run || out.childElementCount) return;
  for (let k = 0; k < 30 && !($("charts") && $("charts").childElementCount); k++) await tourSleep(150);
  if (!$("charts") || !$("charts").childElementCount) return;
  run.click();
  for (let k = 0; k < 40 && !out.querySelector("svg"); k++) await tourSleep(150);
}

// ---------------------------------------------------------------- 画面
function tourStyle() {
  if (document.getElementById("tourStyle")) return;
  const st = document.createElement("style"); st.id = "tourStyle";
  st.textContent =
    "#tourRoot{position:fixed;inset:0;z-index:9500}" +
    "#tourRoot .tour-block{position:fixed;inset:0;background:transparent}" +
    "#tourRoot .tour-hole{position:fixed;border-radius:0;box-shadow:0 0 0 9999px var(--overlay-strong);border:2px solid var(--text-on-dark);pointer-events:none;transition:all .25s ease}" +
    "#tourRoot .tour-hole.none{box-shadow:0 0 0 9999px var(--overlay-strong);border:0;width:0!important;height:0!important;left:50%!important;top:40%!important}" +
    "#tourRoot .tour-card{position:fixed;width:min(380px,calc(100vw - 24px));background:var(--surface);color:var(--ink);border-radius:0;" +
    "box-shadow:var(--shadow-2);padding:16px 18px 14px;font-size:14px;line-height:1.65}" +
    "#tourRoot .tour-card h3{margin:0 0 6px;font-size:16px}#tourRoot .tour-card p{margin:0 0 12px}" +
    "#tourRoot .tour-dots{display:flex;gap:5px;margin:0 0 12px;flex-wrap:wrap}#tourRoot .tour-dots span{width:7px;height:7px;border-radius:50%;background:var(--border-strong)}" +
    "#tourRoot .tour-dots span.on{background:var(--green);width:18px;border-radius:0}#tourRoot .tour-dots span.past{background:var(--accent-border)}" +
    "#tourRoot .tour-acts{display:flex;gap:8px;align-items:center}#tourRoot .tour-acts .tour-skip{margin-right:auto}";
  document.head.append(st);
}

function tourFind(sels) {
  for (const s of sels || []) {
    const n = document.querySelector(s);
    if (n && n.getClientRects().length && !n.closest(".hidden")) return n;
  }
  return null;
}

function tourPlace(target) {
  const hole = TOUR.hole, card = TOUR.card;
  if (!hole || !card) return;
  const vw = window.innerWidth, vh = window.innerHeight, pad = 6, gap = 12;
  const cw = card.offsetWidth || 380, ch = card.offsetHeight || 200;
  if (!target) {
    hole.className = "tour-hole none";
    card.style.left = Math.max(12, (vw - cw) / 2) + "px";
    card.style.top = Math.max(12, (vh - ch) / 2) + "px";
    return;
  }
  const r = target.getBoundingClientRect();
  const top = Math.max(4, r.top - pad), left = Math.max(4, r.left - pad);
  const w = Math.min(vw - left - 4, r.width + pad * 2), h = Math.min(vh - top - 4, r.height + pad * 2);
  hole.className = "tour-hole";
  Object.assign(hole.style, { top: top + "px", left: left + "px", width: w + "px", height: h + "px" });
  let x, y;
  if (top + h + gap + ch <= vh) { y = top + h + gap; x = left; }               // 下面
  else if (top - gap - ch >= 0) { y = top - gap - ch; x = left; }               // 上面
  else if (left + w + gap + cw <= vw) { x = left + w + gap; y = top; }          // 右边
  else if (left - gap - cw >= 0) { x = left - gap - cw; y = top; }              // 左边
  else { x = (vw - cw) / 2; y = vh - ch - 12; }                                  // 实在放不下：底部居中
  card.style.left = Math.min(Math.max(12, x), vw - cw - 12) + "px";
  card.style.top = Math.min(Math.max(12, y), vh - ch - 12) + "px";
}

function tourCard(step, i, n) {
  const en = tourEn();
  const [title, text] = en ? step.en : step.zh;
  const card = TOUR.card;
  card.innerHTML = "";
  card.setAttribute("aria-label", title);
  card.append(el("h3", { id: "tourTitle" }, title), el("p", { id: "tourText" }, text));
  const dots = el("div", { class: "tour-dots", "aria-label": en ? `Step ${i + 1} of ${n}` : `第 ${i + 1} 步，共 ${n} 步` });
  for (let k = 0; k < n; k++) dots.append(el("span", { class: k === i ? "on" : (k < i ? "past" : "") }));
  card.append(dots);
  const acts = el("div", { class: "tour-acts" });
  const skip = el("button", { type: "button", class: "btn-small linkish tour-skip", id: "tourSkip" }, en ? "Skip tour" : "跳过引导");
  skip.onclick = () => tourEnd(true);
  acts.append(skip);
  if (i > 0) { const b = el("button", { type: "button", class: "btn-small", id: "tourPrev" }, en ? "Back" : "上一步"); b.onclick = () => tourGo(i - 1); acts.append(b); }
  const last = i === n - 1;
  const nx = el("button", { type: "button", class: "btn-small primary", id: "tourNext" }, last ? (en ? "Finish" : "完成") : (i === 0 ? (en ? "Start" : "开始") : (en ? "Next" : "下一步")));
  nx.onclick = () => (last ? tourEnd(false) : tourGo(i + 1));
  acts.append(nx);
  card.append(acts);
  setTimeout(() => nx.focus(), 0);
}

async function tourGo(i) {
  if (!TOUR.on) return;
  const n = TOUR_STEPS.length;
  i = Math.max(0, Math.min(n - 1, i));
  TOUR.step = i;
  const seq = ++TOUR.seq, step = TOUR_STEPS[i];
  if (step.page && typeof goPage === "function") goPage(step.page);
  tourCard(step, i, n);
  tourPlace(null);
  try {
    if (step.sample) await tourEnsureSample();
    if (step.before) await step.before();
  } catch (e) { console.warn(e); }
  if (seq !== TOUR.seq || !TOUR.on) return;
  const t = tourFind(step.target);
  if (t) { t.scrollIntoView({ block: "center", behavior: "auto" }); await tourSleep(60); }
  if (seq !== TOUR.seq || !TOUR.on) return;
  tourPlace(t);
}

function tourStart(force) {
  if (TOUR.on) return;
  if (!force && tourDone()) return;
  tourStyle();
  TOUR.on = true; TOUR.sampleTried = false;
  if (typeof guideClose === "function") guideClose();
  const root = el("div", { id: "tourRoot" });
  const block = el("div", { class: "tour-block" });
  TOUR.hole = el("div", { class: "tour-hole none" });
  TOUR.card = el("div", { class: "tour-card", role: "dialog", "aria-modal": "true", "aria-labelledby": "tourTitle", "aria-describedby": "tourText", "data-noi18n": "" });
  root.append(block, TOUR.hole, TOUR.card);
  document.body.append(root);
  TOUR.root = root;
  TOUR.keyHandler = (e) => {
    if (!TOUR.on) return;
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); tourEnd(true); }
    else if (e.key === "ArrowRight" && TOUR.step < TOUR_STEPS.length - 1) { e.preventDefault(); tourGo(TOUR.step + 1); }
    else if (e.key === "ArrowLeft" && TOUR.step > 0) { e.preventDefault(); tourGo(TOUR.step - 1); }
  };
  document.addEventListener("keydown", TOUR.keyHandler, true);
  TOUR.onResize = () => { if (TOUR.on) tourPlace(tourFind(TOUR_STEPS[TOUR.step].target)); };
  window.addEventListener("resize", TOUR.onResize);
  tourGo(0);
}

function tourEnd(skipped) {
  if (!TOUR.on) return;
  TOUR.on = false; TOUR.seq++;
  tourMarkDone();
  if (TOUR.keyHandler) document.removeEventListener("keydown", TOUR.keyHandler, true);
  if (TOUR.onResize) window.removeEventListener("resize", TOUR.onResize);
  if (TOUR.root) TOUR.root.remove();
  TOUR.root = TOUR.hole = TOUR.card = null;
  try { document.dispatchEvent(new Event("tourend")); } catch (e) { /* 老浏览器：更新询问下次再出 */ }
  if (!skipped && typeof goPage === "function") goPage("home");
  const b = $("helpMenuBtn"); if (b) b.focus();
}

// 仿真实验页标题下的“用示例试一下”：按当前设置生成一条带故障的模拟序列（不再在第一次打开时自动跑）
function tourTryButtons() {
  const head = document.querySelector("#tab-sim .pagehead");
  if (!head || head.querySelector(".tour-try")) return;
  const wrap = el("div", { class: "tour-try" }); wrap.style.marginTop = "6px";
  const b = el("button", { type: "button", class: "btn-small", id: "simTryExample" }, tourEn() ? "Try it with an example" : "用示例试一下");
  b.title = tourEn() ? "Simulate one series with a fault using the current settings" : "按当前设置生成一条带故障的模拟序列，看各控制图何时报警";
  b.onclick = async () => { b.disabled = true; try { await tourRunPath(); const o = $("pathOut"); if (o) o.scrollIntoView({ behavior: "smooth", block: "start" }); } finally { b.disabled = false; } };
  wrap.append(b);
  head.append(wrap);
}

function tourInit() {
  const r = $("tourReplay");
  if (r) r.addEventListener("click", () => tourStart(true));
  tourTryButtons();
  document.addEventListener("langchange", () => {
    if (TOUR.on) tourGo(TOUR.step);
    const b = $("simTryExample"); if (b) b.textContent = tourEn() ? "Try it with an example" : "用示例试一下";
  });
  // 第一次打开：等各页初始化完再开始
  if (!tourDone()) setTimeout(() => tourStart(false), 700);
}

if (typeof document !== "undefined" && typeof module === "undefined") {
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", tourInit);
  else tourInit();
}
if (typeof module !== "undefined") module.exports = { TOUR_STEPS, TOUR_DONE_KEY, TOUR_SAMPLE };
