// 录制“项目汇报与演示”：从项目开始到项目导出，一步步真实操作 SPC 科研控制台。
// 用法：node tools/demo/record.mjs <控制台网址（带 t=令牌）> <输出目录>
// 只用内置统计量、现场定义的通用教科书统计量（截尾 EWMA）、内置模拟数据和 NIST 公开数据，不用任何本机私有插件。
import { CDP, Demo, sleep } from "./cdp.mjs";
import { writeFileSync, readdirSync, existsSync, mkdirSync } from "node:fs";
import { join } from "node:path";

const [url, out] = process.argv.slice(2);
mkdirSync(join(out, "downloads"), { recursive: true });
const cdp = await CDP.connect(9222);
const d = new Demo(cdp, out, { fps: 5, quality: 72 });
const problems = [];
const note = (s) => { problems.push(s); d.log("⚠", s); };

const PROJECT = "演示项目：小偏移监控方法比较";
const STAT_NAME = "截尾 EWMA（稳健版）";
const STAT_DESC = "先把每个标准化观测截尾到 ±c，再做 EWMA，减少单个离群点引起的误报，同时保留对小幅均值偏移的灵敏度";
const STAT_TEXT = [
  "param lam = 0.1   # 平滑系数 λ",
  "param c = 3       # 截尾界限（σ 的倍数）",
  "init z = 0",
  "z = lam*clip(x, -c, c) + (1-lam)*z_prev",
  "stat = abs(z)/sqrt(lam/(2-lam))",
].join("\n");
const DATA_NAME = "演示：独立正态，第 201 行起均值偏移 1σ";

// 等结果：期间标记为“等待段”，合成视频时可以加速
async function waitResult(expr, timeout, what) {
  d.mark("waitStart", { what, vt: d.videoTime() });
  const ok = await d.waitFor(expr, timeout, 300);
  d.mark("waitEnd", { what, vt: d.videoTime() });
  if (!ok) { note(`没等到：${what}`); await d.dumpControls("timeout-" + what.replace(/[^\w\u4e00-\u9fa5]+/g, "_").slice(0, 30)); }
  return ok;
}
const nav = (tab) => d.click({ sel: `#mainNav button[data-tab="${tab}"]` }, { hold: 1500, label: "侧栏 " + tab });
const arlTab = (p) => d.click({ sel: `.arltabs button[data-arl="${p}"]` }, { hold: 1500, label: "ARL 分页 " + p });
const errText = (sel) => d.eval(`(() => { const m = document.querySelector(${JSON.stringify(sel)}); return m && /err/.test(m.className) ? m.textContent : ""; })()`).catch(() => "");
async function addToReport(outId) {
  const ok = await d.click({ sel: `#${outId} > .repbar:not(.alogbar) button` }, { hold: 1200, optional: true, label: "加入报告 " + outId });
  if (!ok) note(`没找到“加入报告”按钮：${outId}`);
}
async function multiSelect(sel, values) {
  const p = await d.locate(sel);
  if (p) { await d.moveTo(p.x, p.y); await d.eval(`__demo.dot(${p.x},${p.y})`); }
  const r = await d.eval(`(() => { const e = document.querySelector(${JSON.stringify(sel)}); if (!e) return 'no';
    const want = ${JSON.stringify(values)}; [...e.options].forEach(o => { o.selected = want.includes(o.value); });
    e.dispatchEvent(new Event('change', {bubbles: true})); return [...e.selectedOptions].map(o => o.value).join(','); })()`);
  d.log("多选", sel, r); await sleep(500);
}
async function selectByText(sel, text) {
  const v = await d.eval(`(() => { const e = document.querySelector(${JSON.stringify(sel)}); if (!e) return null;
    const o = [...e.options].find(o => o.textContent.includes(${JSON.stringify(text)})); return o ? o.value : null; })()`);
  if (v == null) { note(`下拉框 ${sel} 里没有“${text}”`); await d.dumpControls("noopt"); return false; }
  return d.select(sel, v);
}

await d.init(url);
await d.waitFor("document.querySelector('#mainNav')", 30000);
await sleep(2500);
await d.helpers();
d.startCapture();

// ============================================================ ① 项目开始
await d.caption("① 项目开始", "这是 SPC 科研控制台：一个在自己电脑上运行的统计过程控制科研工具，数据不出本机", 3500);
// 第一次打开会问要不要自动检查更新：选“不用，我自己检查”
await d.click({ sel: "button", text: "不用，我自己检查", exact: true }, { hold: 1200, optional: true, timeout: 4000 });
await d.caption("① 项目开始", "研究从数据中心、方法设计、仿真实验、案例应用到项目导出，五个模块一条线走完", 600);
await d.scrollTo("#homeModules", "center");
for (const k of ["mod-data", "mod-method", "mod-sim", "mod-empirical", "mod-export"]) {
  const p = await d.locate({ sel: `#homeModules .${k}, #homeModules [data-mod="${k.slice(4)}"]` }, 1500);
  if (p) { await d.moveTo(p.x, p.y - 40, 500); await d.highlight({ sel: `#homeModules .${k}, #homeModules [data-mod="${k.slice(4)}"]` }, 1100); }
  await sleep(900);
}
await d.shot("首页-五个模块");
await d.caption("① 项目开始", "右边的“推荐下一步”会按当前页面给出建议；演示时先把它收起来，留出更多空间", 1500);
await d.click("#nextClose", { hold: 1000, optional: true });
// 在研究笔记本里给项目起名
await d.caption("① 项目开始", "先在研究笔记本里给这次的项目起个名字，研究方案、实验记录都归在它下面", 800);
await d.click({ sel: ".sidebar button", text: "笔记本", exact: true }, { hold: 1500 });
await d.type("input.nbname", PROJECT, { delay: 70 });
await d.click({ sel: "#tab-notebook .pagehead h1" }, { hold: 1500, optional: true });   // 点别处，名称框失焦后自动保存
await d.waitFor(`document.querySelector('#notebookBox .nbproject .msg') && document.querySelector('#notebookBox .nbproject .msg').textContent.includes('已保存')`, 5000);
await d.shot("项目命名");
await sleep(1200);

// ============================================================ ② 统计量设计
await d.caption("② 统计量设计", "方法设计页：可以用一句话、公式或代码定义自己的监控统计量", 600);
await nav("method");
await d.scrollTo("#methodDefine", "start");
await sleep(1200);
await d.caption("② 统计量设计", "这里现场定义一个教科书式的例子：截尾 EWMA，先把观测截到 ±3σ 再做指数加权平均", 600);
await d.type("#methodName", STAT_NAME, { delay: 60 });
await d.type("#methodDesc", STAT_DESC, { delay: 28 });
await d.scrollTo("#methodEditor", "start");
await d.caption("② 统计量设计", "用控制台的公式写法：param 声明参数，z_prev 是上一时刻的值，最后一行给出统计量", 600);
await d.click({ sel: "#methodEditor .method-tabs button", text: "公式", exact: true }, { hold: 500, optional: true });
await d.type("#methodText", STAT_TEXT, { delay: 32 });
await sleep(800);
await d.caption("② 统计量设计", "点“验证（试运行）”：在本机试算一遍，自动排版成公式，并给出在控时统计量的分布", 600);
await d.click("#methodValidateBtn", { hold: 600 });
await waitResult(`document.querySelector('#methodValOut') && document.querySelector('#methodValOut').childElementCount > 0`, 20000, "验证结果");
await sleep(1500);
await d.scrollTo("#methodValOut", "center");
await sleep(2500);
await d.shot("自定义统计量-验证通过");
await d.caption("② 统计量设计", "验证通过后“保存并去做 ARL₀ 校准”：它和 EWMA、CUSUM 一样进入控制图库", 600);
await d.scrollTo("#methodSaveSweepBtn", "center");
await d.click("#methodSaveSweepBtn", { hold: 2500 });
if (await errText("#methodMsg")) note("保存统计量出错：" + (await errText("#methodMsg")));
await d.waitFor(`document.querySelector('#tab-sweep') && !document.querySelector('#tab-sweep').classList.contains('hidden')`, 8000);
await sleep(1500);
await d.helpers();
await d.caption("② 统计量设计", "所有控制图都按同一个在控 ARL₀ 校准控制限，单变量默认 370，这样比较才公平", 600);
await d.highlight("#swTarget", 2500);
const tp = await d.locate("#swTarget"); if (tp) await d.moveTo(tp.x, tp.y);
await sleep(2200);
await d.click("#swRun", { hold: 800 });
await waitResult(`document.querySelector('#swOut .figure svg') || (document.querySelector('#swMsg') && /err/.test(document.querySelector('#swMsg').className))`, 180000, "校准与扫描");
if (await errText("#swMsg")) note("校准出错：" + (await errText("#swMsg")));
await sleep(1500);
await d.caption("② 统计量设计", "校准汇总：每张图的控制限 h，以及用新随机数独立验证的 ARL₀，都落在 370 附近的通过带里", 600);
await d.scrollTo("#swOut", "start");
await sleep(3500);
await d.shot("ARL0校准到370");

// ============================================================ ③ 数据设计
await d.caption("③ 数据设计", "数据中心：按文献里常用的过程结构生成模拟数据，故障类型和位置都事先知道", 600);
await nav("data");
await d.scrollTo("#dpStruct", "start");
await sleep(1500);
await d.click({ sel: "#structBox button", text: "独立正态" }, { hold: 1500, optional: true });
await d.caption("③ 数据设计", "过程模型：独立同分布的正态过程 N(μ, σ²)，这是 Shewhart、EWMA、CUSUM 的基本假设", 2500);
await d.caption("③ 数据设计", "故障选“均值阶跃偏移”：从第 201 行起均值上移 1σ，右边的预览会实时更新", 600);
await d.click({ sel: "#structBox button", text: "均值阶跃偏移", exact: true }, { hold: 1000, optional: true });
await d.type("#sv_f_delta", "1", { delay: 80 });
await d.type("#sv_f_tau", "201", { delay: 80 });
await d.type("#sv_n", "400", { delay: 80 });
await d.type("#sv_seed", "2026", { delay: 80 });
await d.type("#sv_name", DATA_NAME, { delay: 40 });
await sleep(1500);
await d.scrollTo("#svGen", "center");
await d.scrollBy(250, 900);
await sleep(1500);
await d.shot("数据设计-结构与故障预览");
await d.caption("③ 数据设计", "点“按此结构生成数据集”：结构、参数、故障和随机种子都记进数据集，可以精确重现", 600);
await d.click("#svGen", { hold: 800 });
await waitResult(`document.querySelector('#svGen') && !document.querySelector('#svGen').disabled && [...document.querySelectorAll('#structBox .msg')].some(m => m.textContent.includes('已生成'))`, 20000, "生成数据集");
await sleep(1500);
await d.scrollTo("#dsPreview", "start");
await sleep(3000);
await d.shot("数据集预览");

// ============================================================ ④ 模拟仿真
await d.caption("④ 模拟仿真", "仿真实验页：过程、故障、控制图三块设置，各页共用；控制图里已经有刚定义的截尾 EWMA", 600);
await nav("sim");
await arlTab("sim");
await d.click({ sel: "#tab-sim .panel h2", text: "4. 控制图" }, { hold: 1500, optional: true });
await d.scrollTo("#charts", "center");
await sleep(2500);
await d.caption("④ 模拟仿真", "随机种子换成 18：种子会记进项目文件，别人用同一种子能得到完全相同的结果", 600);
await d.type("#seed", "18", { delay: 150 });
await sleep(1500);
await d.shot("仿真设置-四张控制图");
await d.caption("④ 模拟仿真", "先看一条模拟序列：第 100 点起均值上移 0.5σ，看四张图各在哪一点报警", 600);
await d.scrollTo("#runPath", "center");
await d.click("#runPath", { hold: 800 });
await waitResult(`document.querySelector('#pathOut .figure svg') || /err/.test((document.querySelector('#pathMsg') || {}).className || '')`, 90000, "单条路径");
if (await errText("#pathMsg")) note("单条路径出错：" + (await errText("#pathMsg")));
await sleep(1200);
await d.scrollTo("#pathOut", "start");
await sleep(2000);
await d.caption("④ 模拟仿真", "智能解读直接点出：哪张图最先发现故障、延迟多少个点，Shewhart 对 0.5σ 的小偏移反应最慢", 3500);
await d.shot("单条模拟路径");
await d.caption("④ 模拟仿真", "蒙特卡洛 ARL 比较：先校准到同一 ARL₀，再在多个偏移量下算失控 ARL，越小越快发现故障", 600);
await d.scrollTo("#runArl", "center");
await d.click("#runArl", { hold: 800 });
await waitResult(`document.querySelector('#arlOut table') || /err/.test((document.querySelector('#arlMsg') || {}).className || '')`, 240000, "蒙特卡洛 ARL");
if (await errText("#arlMsg")) note("蒙特卡洛 ARL 出错：" + (await errText("#arlMsg")));
await sleep(1200);
await d.scrollTo("#arlOut", "start");
await sleep(3500);
await d.shot("蒙特卡洛ARL表");
await arlTab("sweep");
await d.scrollTo("#swRun", "center");
await sleep(1200);
await d.caption("④ 模拟仿真", "换了随机种子，偏移扫描也用新种子重新算一遍：先校准到 ARL₀ = 370，再扫 δ = 0 到 3", 600);
await d.click("#swRun", { hold: 800 });
await waitResult(`document.querySelector('#swRun') && !document.querySelector('#swRun').disabled && document.querySelector('#swOut .figure svg') && /种子 18/.test((document.querySelector('#swMsg') || {}).textContent || '')`, 180000, "重新扫描");
await sleep(1500);
await d.caption("④ 模拟仿真", "偏移扫描：δ 从 0 到 3，四张图的 ARL 曲线放在一起，小偏移下 EWMA 类方法明显更快", 600);
await d.scrollTo({ sel: "#swOut .figure", text: "ARL 曲线" }, "center");
await sleep(4000);
await d.shot("ARL曲线");
await addToReport("swOut");
await d.caption("④ 模拟仿真", "多图对比：把刚才设计的数据集交给四张图，按故障标签统计检出率、误报和检测延迟", 600);
await arlTab("cmp");
await d.select("#cmpMode", "labeled");
await sleep(800);
await selectByText("#cmpDs", "第 201 行起");
await sleep(1200);
await d.type("#cmpPhase1", "150", { delay: 90 });
await sleep(600);
await d.scrollTo("#cmpRun", "center");
await d.click("#cmpRun", { hold: 800 });
await waitResult(`document.querySelector('#cmpOut table') || /err/.test((document.querySelector('#cmpMsg') || {}).className || '')`, 120000, "多图对比");
if (await errText("#cmpMsg")) note("多图对比出错：" + (await errText("#cmpMsg")));
await sleep(1200);
await d.scrollTo("#cmpOut", "start");
await sleep(3500);
await d.shot("多图对比与故障定位");
await addToReport("cmpOut");

// ============================================================ ⑤ 实证分析
await d.caption("⑤ 实证分析", "案例应用：内置的 NIST 公开实测数据（公有领域），每份都写明出处、许可和建议的分析", 600);
await nav("cases");
await sleep(1500);
await d.scrollTo({ sel: '.cs-card[data-key="nist_heat_flow_meter"]' }, "center");
await d.highlight({ sel: '.cs-card[data-key="nist_heat_flow_meter"]' }, 2500);
await sleep(2000);
await d.caption("⑤ 实证分析", "选“热流计校准系数”，一键案例分析：自动选列和控制图，第一阶段估计控制限，第二阶段监控", 600);
await d.click({ sel: '.cs-card[data-key="nist_heat_flow_meter"] .cs-go' }, { hold: 800 });
await waitResult(`document.querySelector('#caseChartOut .figure svg')`, 60000, "案例分析");
await sleep(1500);
await d.scrollTo("#caseOut", "start");
await sleep(3000);
await d.shot("案例分析-控制图");
await d.caption("⑤ 实证分析", "每个结果下面都有“智能解读”：先给结论，再列判断依据、注意事项和下一步", 600);
await d.scrollTo("#caseChartOut .insight, #caseOut .insight", "center");
await sleep(3500);
await d.shot("案例分析-智能解读");
await addToReport("caseChartOut");
// 过程能力（六合图）
await d.caption("⑤ 实证分析", "过程能力：同一份数据画能力六合图，规格限按演示假设为 9.18 到 9.34", 600);
await nav("analysis");
await selectByText("#anDs", "热流计");
await d.select("#anKind", "sixpack");
await sleep(800);
await selectByText("#anCol", "calibration_factor");
await d.type("#anLsl", "9.18", { delay: 90 });
await d.type("#anUsl", "9.34", { delay: 90 });
await d.click("#anRun", { hold: 800 });
await waitResult(`document.querySelector('#anOut .figure svg') || /err/.test((document.querySelector('#anMsg') || {}).className || '')`, 60000, "能力六合图");
if (await errText("#anMsg")) note("能力分析出错：" + (await errText("#anMsg")));
await sleep(1200);
await d.scrollTo("#anOut", "start");
await sleep(3000);
await d.shot("能力六合图");
await d.scrollBy(500, 2500);
await sleep(1500);
await d.shot("能力分析-智能解读");
await addToReport("anOut");
// 可解释报警：第二份 NIST 数据（滤光片透射率），先一键案例分析看到报警，再解释报警
await d.caption("⑤ 实证分析", "第二份 NIST 数据：滤光片透射率。一键案例分析后，控制图在后半段报警了", 600);
await nav("cases");
await sleep(1200);
await d.scrollTo({ sel: '.cs-card[data-key="nist_filter_transmittance"]' }, "center");
await d.click({ sel: '.cs-card[data-key="nist_filter_transmittance"] .cs-go' }, { hold: 800 });
await waitResult(`document.querySelector('#caseChartOut .figure svg') && (document.querySelector('#caseChartOut').textContent || '').includes('透射率')`, 60000, "透射率案例");
await sleep(1200);
await d.scrollTo("#caseChartOut", "start");
await sleep(3000);
await d.shot("透射率-控制图报警");
await d.caption("⑤ 实证分析", "可解释报警：用前 20 次测量作参考，回答变化从哪一行开始、是什么变化、哪个变量出了问题", 600);
await nav("alarm");
await selectByText("#alDs", "滤光片透射率");
await sleep(1200);
await multiSelect("#alCols", ["transmittance"]);
await d.type("#alRef", "20", { delay: 90 });
await d.eval(`(() => { for (const id of ['alAfter', 'alAlarm']) { const a = document.querySelector('#' + id); if (a) { a.value = ''; a.dispatchEvent(new Event('change', {bubbles: true})); } } })()`);
await d.scrollTo("#alRun", "center");
await d.click("#alRun", { hold: 800 });
await waitResult(`document.querySelector('#alOut .figure svg') || /err/.test((document.querySelector('#alMsg') || {}).className || '')`, 60000, "可解释报警");
if (await errText("#alMsg")) note("可解释报警出错：" + (await errText("#alMsg")));
await sleep(1200);
await d.scrollTo("#alOut", "start");
await sleep(3000);
await d.shot("可解释报警");
await d.caption("⑤ 实证分析", "结论：变化大约从第 35 行开始，是缓慢的线性漂移，比控制图报警早 6 个点", 600);
await d.scrollTo("#alOut .insight", "center");
await sleep(3500);
await d.shot("可解释报警-智能解读");
await addToReport("alOut");

// ============================================================ ⑥ 项目导出
await d.caption("⑥ 项目导出", "报告页：前面点过“加入报告”的图、表和解读都收在这里，按规则写出报告草稿", 600);
await nav("report");
await d.type("#repTitle", PROJECT, { delay: 50 });
await d.click("#repDraft", { hold: 800 });
await d.waitFor(`document.querySelector('#repBody') && document.querySelector('#repBody').value.length > 50`, 20000);
await sleep(2500);
await d.shot("报告草稿");
await d.caption("⑥ 项目导出", "一键导出 Word：图表自动编号，附上每个结果的计算设置，方便复现", 600);
await d.click("#repDocx", { hold: 1500 });
await sleep(4000);
// 论文初稿
await d.caption("⑥ 项目导出", "论文初稿：按摘要、方法、数值模拟、实证分析分章，可以从前面的结果一键填入", 600);
await nav("paper");
if (!(await d.eval(`!!__demo.find('#tab-paper button', '新建论文', true)`)))
  await d.click({ sel: "#paperBox .panel h2, #paperBox .panel summary, #paperBox .panel", text: "论文初稿" }, { hold: 1000, optional: true });
await d.click({ sel: "#tab-paper button", text: "新建论文", exact: true }, { hold: 2500 });
await sleep(1500);
await d.dumpControls("paper-after-new");
for (const h of ["自动填入", "导出"]) {
  const vis = await d.eval(`(() => { const b = h => __demo.find('#paperBox button', h, true); return ${JSON.stringify(h)} === '导出' ? !!b('导出') : !!b('从“方法设计”填入'); })()`);
  if (!vis) await d.click({ sel: "#paperBox .panel h3, #paperBox .panel h2", text: h, exact: true }, { hold: 1000, optional: true });
}
await d.scrollTo({ sel: "#paperBox .panel h3", text: "自动填入", exact: true }, "start");
await sleep(1000);
const methodSel = await d.eval(`(() => { const s = [...document.querySelectorAll('#tab-paper select')].find(s => [...s.options].some(o => o.value.startsWith('id:'))); if (!s) return null; s.id = s.id || 'demoPaperMethodSel'; return '#' + s.id; })()`);
if (methodSel) {
  const v = await d.eval(`[...document.querySelector('${methodSel}').options].find(o => o.value.startsWith('id:')).value`);
  await d.select(methodSel, v);
  await d.click({ sel: "#tab-paper button", text: "从“方法设计”填入", exact: true }, { hold: 2500 });
} else note("论文页没找到方法下拉框");
await d.click({ sel: "#tab-paper button", text: "从“ARL 校准与扫描”结果填入", exact: true }, { hold: 3000 });
await d.click({ sel: "#tab-paper button", text: "从“统计分析”结果填入", exact: true }, { hold: 3000 });
await sleep(1500);
await d.scrollTo("#tab-paper .pagehead", "start");
await sleep(2000);
await d.shot("论文初稿");
await d.caption("⑥ 项目导出", "导出成 Word（也可以 LaTeX 或 Markdown），公式在 Word 里可以直接编辑", 600);
await d.click({ sel: "#tab-paper label.paper-fmt", text: "Word" }, { hold: 800, optional: true });
await d.click({ sel: "#tab-paper button", text: "导出", exact: true }, { hold: 1500 });
await sleep(5000);
// 保存项目文件
await d.caption("⑥ 项目导出", "导出项目页：把整个研究项目带走，论文初稿和报告只是其中两种导出格式", 600);
await nav("project");
await sleep(1500);
await d.shot("导出项目页");
await d.caption("⑥ 项目导出", "也可以把整个项目打成一个压缩包：代码、每份数据、每张图、全部设置和复现脚本", 600);
await d.click({ sel: "#projectBox button", text: "导出全部", }, { hold: 1500, optional: true });
await sleep(6000);
await d.caption("⑥ 项目导出", "右上角“项目文件 → 保存项目”：数据、各页设置、随机种子、自定义统计量和报告存成一个文件", 600);
await d.click("#projMenuBtn", { hold: 1200 });
await d.click("#topProjSave", { hold: 3000 });
await sleep(3000);
await d.shot("项目已保存");
await d.caption("⑥ 项目导出", "换一台电脑用“项目文件 → 打开项目”就能接着做，或者完整复现这次的全部结果", 4000);
await d.caption("", "", 1500);
await d.stopCapture();

// 等下载写完
for (let i = 0; i < 30; i++) {
  const files = existsSync(join(out, "downloads")) ? readdirSync(join(out, "downloads")) : [];
  if (files.length >= 4 && !files.some((f) => f.endsWith(".crdownload"))) break;
  await sleep(1000);
}
const downloads = existsSync(join(out, "downloads")) ? readdirSync(join(out, "downloads")) : [];
writeFileSync(join(out, "result.json"), JSON.stringify({ problems, downloads, frames: d.frames.length, duration: d.frames.length ? d.frames[d.frames.length - 1].t : 0, events: d.events }, null, 1));
d.log("完成：", d.frames.length, "帧；下载：", downloads.join("、"), "；问题：", problems.length);
process.exit(0);
