"use strict";
// 教程页：按任务排列的分步教程，每一步用页面上真实的按钮名；每个教程下面的按钮直接打开对应页面。
// 中英文各写一份，整块不交给 i18n 的对照表翻译（容器带 data-noi18n）。
const TUTORIALS = {
  zh: [
    { id: "layout", title: "界面怎么用", time: "2 分钟", page: "home", steps: [
      "左侧导航按研究顺序分成五个模块：1 数据、2 方法论、3 数值模拟、4 实证分析、5 论文导出，最下面是“工具箱”（一键流程、AI 助手、研究笔记本、教程）。点模块标题可以折叠或展开，当前页所在的模块会高亮。",
      "首页的“从这里开始”有三个最常用的起点：一键 ARL 对比、载入示例数据、设计因果数据集。下面五张彩色卡片对应五个模块，卡片上的按钮直接打开对应页面。",
      "右边一栏是“推荐下一步”：按你当前所在的页面给出 2–4 条建议和理由，点一下就跳过去。不需要时点右上角的“推荐下一步”按钮收起，下次打开会记住；屏幕较窄时它浮在内容上面，点 × 关闭。",
      "首页的“最近”记着你最近打开过的页面（只存在这台电脑的浏览器里），方便接着上次的工作。",
      "点左上角的标题随时回到首页；点右上角的 English 切换成英文界面。" ] },
    { id: "start", title: "五分钟上手：画第一张控制图", time: "5 分钟", page: "cc", steps: [
      "点左侧“质量控制图”。数据集默认是示例“轴径，25 组 × 5 件”，控制图默认是 Xbar-R。",
      "直接点“画控制图”。上面是均值图，下面是极差图，超限或违反判异规则的点会标红。",
      "看图下面的“智能解读”：第一行是结论，下面依次是判断依据（✓ 满足、✗ 不满足）、主要发现、注意事项和下一步建议。",
      "想问这个结果说明什么，点右下角“✦ 问 AI”（需要先在“AI 助手”页填密钥）；不填密钥也不影响其他功能。",
      "点结果上方的“＋ 加入报告”，这张图和解读就收进了“报告与项目”页。" ] },
    { id: "capability", title: "过程能力和正态性", time: "10 分钟", page: "analysis", steps: [
      "点“统计分析”，数据集选“轴径”，分析选“正态性检验”，数据列选 diameter，点“计算”。看 Shapiro-Wilk 的 p 值和概率图。",
      "分析改成“过程能力”，填 LSL = 9.96、USL = 10.04，子组列选 subgroup，点“计算”。",
      "Cp、Cpk 用组内标准差，Pp、Ppk 用整体标准差；两者差得多，说明组间有波动。",
      "如果数据明显不正态，把“非正态处理”改成“Box-Cox 变换”再算，解读里会提示。",
      "这三步也能在“一键流程”页一次跑完（选“子组数据过程体检”流程）。" ] },
    { id: "sim", title: "仿真比较控制图：ARL", time: "15 分钟", page: "sim", steps: [
      "点“模拟与 ARL”。依次设“1. 场景”“2. 过程”“3. 故障”“4. 控制图”四块，也可以先选一个预设场景。",
      "点“生成数据并画控制图”看单条路径：故障从哪一点开始、每张图在哪一点报警。",
      "点“运行蒙特卡洛”：所有控制图先校准到同一个受控 ARL₀，再比较不同偏移下的 ARL₁。",
      "到“多图对比与故障定位”页，对比方式选“蒙特卡洛模拟”，点“开始对比”，得到 ARL₀、ARL₁、检出率、延迟和定位准确率的对比表，可下载 CSV。",
      "固定随机种子，结果可以完全复现；“保存项目”会把种子一起存下来。" ] },
    { id: "import", title: "导入自己的数据", time: "5 分钟", page: "data", steps: [
      "点“数据”，在“导入文件”里选 CSV 或 Excel（.xlsx）文件。会自动识别分隔符、编码和表头。",
      "Excel 有多个工作表时先选工作表；表头不在第一行时调整“跳过开头几行”。",
      "点“导入为数据集”。之后所有分析页的数据集下拉框里都能选到它。",
      "宽表（每行一个子组、每列一个测量值）可以用“所选列合成一列（宽表转长表）”变成控制图需要的格式。",
      "数据只在你电脑上的控制台里，不会上传；关闭控制台后需要重新导入，或者用“保存项目”存下来。" ] },
    { id: "forecast", title: "预测与控制图优化设计", time: "15 分钟", page: "forecast", steps: [
      "点“预测模型”，数据集选“月度产量”，列选 output，模型选“指数平滑（Holt-Winters）”，季节周期 12，点“计算”。",
      "看预测区间和残差控制图：残差超限的点说明那个月有模型解释不了的异常。",
      "点“控制图优化设计”，问题选“统计设计（EWMA / CUSUM 参数）”，填要尽快发现的偏移 δ 和受控 ARL₀ 下限。",
      "勾选遗传算法、粒子群、模拟退火，点“开始优化”。收敛曲线比较三种方法，地形图显示最优参数的位置。",
      "要考虑抽样和误报费用时，问题改选“X̄ 图经济设计（n、h、L）”。" ] },
    { id: "alarm", title: "多元监控和可解释报警", time: "15 分钟", page: "msa", steps: [
      "点“多元与测量系统”，分析类型选“Hotelling T² 多元控制图”，数据集选“带历史故障记录的过程”，阶段选第二阶段，参考行数 300，点“开始分析”。",
      "超限点下面有变量贡献，先看哪个变量贡献最大。",
      "点“可解释报警”，用同一个数据集，变量选 temperature、pressure、flow、purity，参考行数 300，历史故障记录列选 fault_log，点“解释报警”。",
      "结果回答四个问题：变化从哪行开始（带范围）、是阶跃还是漂移或波动变大、哪个变量、像哪类旧故障。",
      "点“解释下一次报警”逐段往下看。相似度只是提示，不能代替现场排查。" ] },
    { id: "report", title: "一键流程和导出报告", time: "10 分钟", page: "flow", steps: [
      "点“一键流程”，选一个自带流程（例如“单变量过程体检”），点“运行流程”。各步按顺序算完，最上面是总表。",
      "在各页做过几步分析后，点“把最近做过的分析存成流程”，下次换数据一键重跑。",
      "把需要的结果“＋ 加入报告”，然后点“报告与项目”。",
      "点“按规则写草稿”，自动写出方法、结果、讨论与注意事项三段；可以直接修改。填了密钥还可以点“AI 润色成论文段落”。",
      "点“导出 Word”或“打印 / 存为 PDF”。点“保存项目”会把数据、参数、随机种子、流程和报告存成一个文件，以后“打开项目”就能复现。" ] },
    { id: "ai", title: "让 AI 帮你分析", time: "5 分钟", page: "ai", steps: [
      "点“AI 助手”，选 Claude 或 OpenAI，填模型名和你自己的 API 密钥，点“保存设置”。费用按你自己的账户计。",
      "直接用中文提问，例如“用轴径数据画 Xbar-R 图，再算 LSL 9.96、USL 10.04 的过程能力”。AI 会调用控制台的功能，回答下面能展开看它用了哪些功能和结果。",
      "在其他页面右下角点“✦ 问 AI”，会带上这一页最近一次的设置、解读和结果摘要。",
      "AI 只能调用控制台的 19 个分析功能，不能运行任意代码，也不能读写你电脑上的文件。",
      "不想用 AI 也没关系：每个结果下面的智能解读是按规则生成的，不联网。" ] },
  ],
  en: [
    { id: "layout", title: "Finding your way around", time: "2 min", page: "home", steps: [
      "The left navigation follows the order of a study in five modules: 1 Data, 2 Methodology, 3 Simulation, 4 Empirical analysis, 5 Paper export, with the Toolbox (one-click flows, AI assistant, research notebook, tutorials) at the bottom. Click a module heading to fold or unfold it; the module of the current page is highlighted.",
      "On the home page, Start here offers the three most common starting points: one-click ARL comparison, loading the sample data, and designing a causal dataset. The five coloured cards below are the five modules, and their buttons open the matching pages.",
      "The column on the right is Next steps: two to four suggestions with reasons for the page you are on; click one to go there. Hide it with the Next steps button at the top right and the choice is remembered; on narrow screens it floats over the page and closes with ×.",
      "Recent on the home page lists the pages you opened lately (stored only in this computer's browser), so you can pick up where you left off.",
      "Click the title at the top left to return home at any time, and 中文 at the top right to switch the interface back to Chinese." ] },
    { id: "start", title: "Five-minute start: your first control chart", time: "5 min", page: "cc", steps: [
      "Click Control charts on the left. The dataset defaults to the sample “Shaft diameter, 25 subgroups × 5” and the chart to Xbar-R.",
      "Click Draw chart. The top panel is the mean chart and the bottom the range chart; points beyond the limits or breaking a run rule are red.",
      "Read the Interpretation below the chart: the first line is the conclusion, followed by criteria (✓ met, ✗ not met), findings, cautions and next steps.",
      "To ask what it means, click ✦ Ask AI at the bottom right (set an API key on the AI assistant page first); everything else works without a key.",
      "Click + Add to report above the result to collect the chart and its interpretation on the Report page." ] },
    { id: "capability", title: "Process capability and normality", time: "10 min", page: "analysis", steps: [
      "Open Statistical analysis, pick the shaft dataset, choose Normality test and column diameter, then click Compute. Check the Shapiro-Wilk p-value and the probability plot.",
      "Switch to Process capability, enter LSL = 9.96 and USL = 10.04, choose subgroup as the subgroup column and click Compute.",
      "Cp and Cpk use the within-subgroup SD, Pp and Ppk the overall SD; a large gap means variation between subgroups.",
      "If the data are clearly non-normal, set Non-normal data to Box-Cox transform and compute again; the interpretation will say so.",
      "All three steps can also run at once on the One-click flows page (the Subgroup process check-up flow)." ] },
    { id: "sim", title: "Comparing charts by simulation: ARL", time: "15 min", page: "sim", steps: [
      "Open Simulation & ARL. Set 1. Scenario, 2. Process, 3. Fault and 4. Charts, or start from a preset scenario.",
      "Click Simulate and plot charts to see one path: where the fault starts and where each chart signals.",
      "Click Run Monte Carlo: all charts are calibrated to the same in-control ARL₀ and then compared by ARL₁ at each shift.",
      "On Multi-chart comparison & fault localization, choose Monte Carlo and click Compare for a table of ARL₀, ARL₁, detection rate, delay and localisation accuracy (downloadable as CSV).",
      "With a fixed random seed every result is reproducible; Save project stores the seed too." ] },
    { id: "import", title: "Importing your own data", time: "5 min", page: "data", steps: [
      "Open Data and choose a CSV or Excel (.xlsx) file under Import a file. Delimiter, encoding and header are detected automatically.",
      "For a workbook with several sheets, pick the sheet first; if the header is not on the first row, set the rows to skip.",
      "Click Import as dataset. It then appears in the dataset list of every analysis page.",
      "Wide data (one subgroup per row, one measurement per column) can be turned into chart format with Stack selected columns (wide to long).",
      "Data stay in the console on your computer and are never uploaded; import again after restarting, or keep them with Save project." ] },
    { id: "forecast", title: "Forecasting and optimal chart design", time: "15 min", page: "forecast", steps: [
      "Open Forecasting models, pick Monthly output, column output, model Holt-Winters with season length 12, and click Compute.",
      "Check the prediction interval and the residual control chart: a residual beyond the limits marks a month the model cannot explain.",
      "Open Optimal control chart design, choose the statistical design (EWMA / CUSUM parameters) and enter the shift δ to detect and the minimum ARL₀.",
      "Tick genetic algorithm, particle swarm and simulated annealing, then click Optimise. The convergence plot compares the methods and the landscape shows the optimum.",
      "To include sampling and false-alarm costs, choose the X̄ chart economic design (n, h, L)." ] },
    { id: "alarm", title: "Multivariate monitoring and explainable alarms", time: "15 min", page: "msa", steps: [
      "Open Multivariate & measurement systems, choose Hotelling T², the dataset with fault history, phase II with 300 reference rows, and click Run analysis.",
      "Below each out-of-control point, check which variable contributes most.",
      "Open Explainable alarms with the same dataset, variables temperature, pressure, flow and purity, 300 reference rows and fault_log as the fault-history column, then click Explain alarm.",
      "The result answers four questions: where the change began (with a range), whether it is a step, a drift or more variation, which variable, and which past fault it resembles.",
      "Click Explain next alarm to move on. Similarity is a hint and does not replace checking the process." ] },
    { id: "report", title: "One-click flows and reports", time: "10 min", page: "flow", steps: [
      "Open One-click flows, pick a built-in flow (for example Single-variable process check-up) and click Run flow. Steps run in order, with a summary table at the top.",
      "After a few analyses on other pages, click Save recent analyses as a flow to rerun them on new data later.",
      "Add the results you need with + Add to report, then open Report & project.",
      "Click Write draft by rules for Methods, Results and Discussion paragraphs you can edit; with an API key you can also polish them into paper style with AI.",
      "Export Word or Print / save as PDF. Save project stores data, settings, seeds, flows and the report in one file that Open project reproduces." ] },
    { id: "ai", title: "Letting AI help with analysis", time: "5 min", page: "ai", steps: [
      "Open AI assistant, choose Claude or OpenAI, enter a model name and your own API key, and click Save settings. Usage is billed to your account.",
      "Ask in plain words, for example “draw an Xbar-R chart for the shaft data and compute capability with LSL 9.96 and USL 10.04”. The AI calls console functions, and each answer shows which functions it used and their results.",
      "On any other page, ✦ Ask AI at the bottom right sends that page's latest settings, interpretation and result summary along with your question.",
      "The AI can only call the console's 19 analysis functions; it cannot run arbitrary code or touch files on your computer.",
      "AI is optional: the interpretation under each result is rule-based and works offline." ] },
  ],
};

const HELP_FAQ = {
  zh: [
    ["双击启动后浏览器没打开？", "手动打开 http://127.0.0.1:8765 。如果提示端口被占用，先关掉之前的控制台窗口再双击。"],
    ["macOS 提示“无法验证开发者”？", "在访达里右键该 .command 文件 → 打开，只需要第一次这样做。"],
    ["数据会上传吗？", "不会。控制台只在本机运行；只有你自己在“AI 助手”里填了密钥并提问时，问题和结果摘要才会发给你选的 AI 服务。"],
    ["关掉后结果还在吗？", "数据和结果在内存里，关掉就没了。用“报告与项目”页的“保存项目”存成文件，下次“打开项目”恢复。"],
    ["怎么切换英文界面？", "点右上角 English。数据、列名和 AI 对话不会被翻译。"],
  ],
  en: [
    ["The browser did not open after launching?", "Open http://127.0.0.1:8765 yourself. If the port is in use, close the earlier console window first."],
    ["macOS says the developer cannot be verified?", "In Finder, right-click the .command file and choose Open; this is needed only once."],
    ["Is my data uploaded?", "No. The console runs only on your computer; only when you set an API key and ask the AI assistant are your question and result summaries sent to the AI service you chose."],
    ["Are results kept after closing?", "Data and results live in memory. Use Save project on the Report & project page and Open project next time."],
    ["How do I switch to Chinese?", "Click 中文 at the top right. Data, column names and AI conversations are not translated."],
  ],
};

function helpRender() {
  const box = $("helpBody");
  if (!box) return;
  const en = LANG === "en";
  const list = TUTORIALS[en ? "en" : "zh"];
  box.innerHTML = "";
  const toc = el("div", { class: "helptoc" });
  list.forEach((t, i) => {
    const a = el("button", { class: "btn-small" }, `${i + 1}. ${t.title}`);
    a.onclick = () => { const c = $("help-" + t.id); if (c) c.scrollIntoView({ behavior: "smooth", block: "start" }); };
    toc.appendChild(a);
  });
  box.appendChild(toc);
  list.forEach((t, i) => {
    const card = el("div", { class: "card helpcard", id: "help-" + t.id });
    const head = el("div", { class: "helphead" });
    head.appendChild(el("h3", {}, `${i + 1}. ${t.title}`));
    head.appendChild(el("span", { class: "pill" }, t.time));
    card.appendChild(head);
    const ol = el("ol", { class: "helpsteps" });
    t.steps.forEach(s => ol.appendChild(el("li", {}, s)));
    card.appendChild(ol);
    const go = el("button", { class: "primary" }, en ? `Open ${PAGE_TITLES_EN[t.page] || t.page}` : `打开“${PAGE_TITLES[t.page] || t.page}”`);
    go.onclick = () => goPage(t.page);
    card.appendChild(go);
    box.appendChild(card);
  });
  const faq = el("div", { class: "card helpcard" });
  faq.appendChild(el("h3", {}, en ? "Common questions" : "常见问题"));
  const dl = el("dl", { class: "helpfaq" });
  HELP_FAQ[en ? "en" : "zh"].forEach(([q, a]) => { dl.appendChild(el("dt", {}, q)); dl.appendChild(el("dd", {}, a)); });
  faq.appendChild(dl);
  faq.appendChild(el("p", { class: "muted" }, en
    ? "The full manual and the developer notes are in the docs folder of the project (docs/使用手册.md, docs/quickstart-en.md, docs/开发者说明.md)."
    : "完整的使用手册和开发者说明在项目的 docs 文件夹里（docs/使用手册.md、docs/开发者说明.md，英文简介 docs/quickstart-en.md）。"));
  box.appendChild(faq);
}

const PAGE_TITLES_EN = { home: "Home", sim: "Simulation & ARL", sweep: "ARL₀ calibration & shift sweep", causal: "Causal datasets",
  method: "Methodology (define a new statistic)", data: "Data", cc: "Control charts", analysis: "Statistical analysis",
  cmp: "Multi-chart comparison & fault localization", ai: "AI assistant", report: "Report & project", diagram: "Diagrams", forecast: "Forecasting models",
  opt: "Optimal control chart design", msa: "Multivariate & measurement systems", alarm: "Explainable alarms", flow: "One-click flows", help: "Tutorials", notebook: "Research notebook" };

function helpInit() {
  helpRender();
  document.addEventListener("langchange", helpRender);
}

if (typeof module !== "undefined") module.exports = { TUTORIALS, HELP_FAQ, PAGE_TITLES_EN };
