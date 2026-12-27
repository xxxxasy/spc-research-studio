"use strict";
// 教程页：按任务排列的分步教程，每一步用页面上真实的按钮名；每个教程下面的按钮直接打开对应页面。
// load = 这个教程要用的示例数据（名称里的一段）：点教程下面的按钮时才载入，并在打开的页面里选好。
// 中英文各写一份，整块不交给 i18n 的对照表翻译（容器带 data-noi18n）。
const TUTORIALS = {
  zh: [
    { id: "layout", title: "界面怎么用", time: "2 分钟", page: "home", steps: [
      "左侧导航分成五个模块：1 数据中心、2 方法设计、3 仿真实验、4 案例应用、5 项目导出，最下面是“工具箱”（一键流程、AI 助手、研究笔记本、教程、使用指南）。点模块标题可以折叠或展开，当前页所在的模块会高亮。",
      "右上角“项目文件”菜单里的“保存项目”“打开项目”随时可用；“帮助”里有使用指南，还能重新看新手引导。",
      "首页的“从这里开始”有三个最常用的起点：一键 ARL 对比、载入示例数据、设计因果数据集。下面五张彩色卡片对应五个模块，卡片上的按钮直接打开对应页面。",
      "右边一栏是“推荐下一步”：按你当前所在的页面给出 2–4 条建议和理由，点一下就跳过去。点右上角的“推荐下一步”按钮打开或收起。窗口很宽时它和内容并排，窗口不够宽时它浮在内容上面，不会把中间挤窄，点 × 或点旁边空白处关闭。",
      "首页的“最近”记着你最近打开过的页面（只存在这台电脑的浏览器里），方便接着上次的工作。",
      "点左上角的标题随时回到首页；点右上角的 English 切换成英文界面。" ] },
    { id: "start", title: "五分钟上手：画第一张控制图", time: "5 分钟", page: "cc", load: ["轴径"], steps: [
      "点本教程下面的按钮，打开“质量控制图”页。示例“轴径，25 组 × 5 件”会自动载入并选好，控制图默认是 X̄-R。",
      "直接点“画控制图”。上面是均值图，下面是极差图，超限或违反判异规则的点会标红。",
      "看图下面的“智能解读”：第一行是结论，下面依次是判断依据（✓ 满足、✗ 不满足）、主要发现、注意事项和下一步建议。",
      "想问这个结果说明什么，点右下角“✦ 问 AI”（需要先在“AI 助手”页填密钥）；不填密钥也不影响其他功能。",
      "点结果上方的“＋ 加入报告”，这张图和解读就收进了“报告与项目”页。" ] },
    { id: "capability", title: "过程能力和正态性", time: "10 分钟", page: "analysis", load: ["轴径"], steps: [
      "点本教程下面的按钮，打开“统计分析”页，示例“轴径”会自动载入并选好。分析选“正态性检验”，数据列选 diameter，点“计算”。看 Shapiro-Wilk 的 p 值和概率图。",
      "分析改成“过程能力”，填 LSL = 9.95、USL = 10.05，子组列选 subgroup，点“计算”。",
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
    { id: "forecast", title: "预测与控制图优化设计", time: "15 分钟", page: "forecast", load: ["月度产量"], steps: [
      "点本教程下面的按钮，打开“预测模型”页，示例“月度产量”会自动载入并选好。列选 output，模型选“指数平滑（Holt-Winters）”，季节周期 12，点“计算”。",
      "看预测区间和残差控制图：残差超限的点说明那个月有模型解释不了的异常。",
      "点“控制图优化设计”，问题选“统计设计（EWMA / CUSUM 参数）”，填要尽快发现的偏移 δ 和受控 ARL₀ 下限。",
      "勾选遗传算法、粒子群、模拟退火，点“开始优化”。收敛曲线比较三种方法，地形图显示最优参数的位置。",
      "要考虑抽样和误报费用时，问题改选“X̄ 图经济设计（n、h、L）”。" ] },
    { id: "alarm", title: "多元监控和可解释报警", time: "15 分钟", page: "msa", load: ["历史故障"], steps: [
      "点本教程下面的按钮，打开“多元与测量系统”页，示例“带历史故障记录的过程”会自动载入并选好。分析类型选“Hotelling T² 多元控制图”，阶段选第二阶段，参考行数 300，点“开始分析”。",
      "超限点下面有变量贡献，先看哪个变量贡献最大。",
      "点“可解释报警”，用同一个数据集，变量选 temperature、pressure、flow、purity，参考行数 300，历史故障记录列选 fault_log，点“解释报警”。",
      "结果回答四个问题：变化从哪行开始（带范围）、是阶跃还是漂移或波动变大、哪个变量、像哪类旧故障。",
      "点“解释下一次报警”逐段往下看。相似度只是提示，不能代替现场排查。" ] },
    { id: "report", title: "一键流程和导出报告", time: "10 分钟", page: "flow", load: ["均值偏移"], steps: [
      "点本教程下面的按钮，打开“一键流程”页，示例“均值偏移”会自动载入。流程选“单变量过程体检”，点“运行流程”。各步按顺序算完，最上面是总表。",
      "在各页做过几步分析后，点“把最近做过的分析存成流程”，下次换数据一键重跑。",
      "把需要的结果“＋ 加入报告”，然后点“报告与项目”。",
      "点“按规则写草稿”，自动写出方法、结果、讨论与注意事项三段；可以直接修改。填了密钥还可以点“AI 润色成论文段落”。",
      "点“导出 Word”或“打印 / 存为 PDF”。点“保存项目”会把数据、参数、随机种子、流程和报告存成一个文件，以后“打开项目”就能复现。" ] },
    { id: "ai", title: "让 AI 帮你分析", time: "5 分钟", page: "ai", load: ["轴径"], steps: [
      "点“AI 助手”，在“服务”里选一家（国外的 Claude、OpenAI、Gemini 等，国内的 DeepSeek、Kimi、MiniMax、通义千问、智谱等，或本机的 Ollama），填你自己的 API 密钥，点“获取模型列表”选模型，再点“保存设置”和“测试连接”。费用按你自己的账户计。",
      "本教程下面的按钮会载入示例“轴径”。直接用中文提问，例如“用轴径数据画 X̄-R 图，再算 LSL 9.95、USL 10.05 的过程能力”。AI 会调用控制台的功能，回答下面能展开看它用了哪些功能和结果。",
      "在其他页面右下角点“✦ 问 AI”，会带上这一页最近一次的设置、解读和结果摘要。",
      "AI 只能调用控制台的 19 个分析功能，不能运行任意代码，也不能读写你电脑上的文件。",
      "不想用 AI 也没关系：每个结果下面的智能解读是按规则生成的，不联网。" ] },
  ],
  en: [
    { id: "layout", title: "Finding your way around", time: "2 min", page: "home", steps: [
      "The left navigation has five modules: 1 Data Center, 2 Method Design, 3 Simulation Experiments, 4 Case Studies, 5 Project Export, with the Toolbox (one-click flows, AI assistant, research notebook, tutorials, user guide) at the bottom. Click a module heading to fold or unfold it; the module of the current page is highlighted.",
      "Save project and Open project in the Project file menu at the top right are always available; Help opens the user guide and replays the new-user tour.",
      "On the home page, Start here offers the three most common starting points: one-click ARL comparison, loading the sample data, and designing a causal dataset. The five coloured cards below are the five modules, and their buttons open the matching pages.",
      "The column on the right is Next steps: two to four suggestions with reasons for the page you are on; click one to go there. Open or hide it with the Next steps button at the top right. On very wide windows it sits beside the page; otherwise it floats over the page without squeezing the middle, and closes with × or a click outside.",
      "Recent on the home page lists the pages you opened lately (stored only in this computer's browser), so you can pick up where you left off.",
      "Click the title at the top left to return home at any time, and 中文 at the top right to switch the interface back to Chinese." ] },
    { id: "start", title: "Five-minute start: your first control chart", time: "5 min", page: "cc", load: ["轴径"], steps: [
      "Click the button under this tutorial to open Control charts. The sample “Shaft diameter, 25 subgroups × 5” is loaded and selected for you, and the chart defaults to X̄-R.",
      "Click Draw chart. The top panel is the mean chart and the bottom the range chart; points beyond the limits or breaking a run rule are red.",
      "Read the Interpretation below the chart: the first line is the conclusion, followed by criteria (✓ met, ✗ not met), findings, cautions and next steps.",
      "To ask what it means, click ✦ Ask AI at the bottom right (set an API key on the AI assistant page first); everything else works without a key.",
      "Click + Add to report above the result to collect the chart and its interpretation on the Report page." ] },
    { id: "capability", title: "Process capability and normality", time: "10 min", page: "analysis", load: ["轴径"], steps: [
      "Click the button under this tutorial to open Statistical analysis; the shaft diameter sample is loaded and selected for you. Choose Normality test and column diameter, then click Compute. Check the Shapiro-Wilk p-value and the probability plot.",
      "Switch to Process capability, enter LSL = 9.95 and USL = 10.05, choose subgroup as the subgroup column and click Compute.",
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
    { id: "forecast", title: "Forecasting and optimal chart design", time: "15 min", page: "forecast", load: ["月度产量"], steps: [
      "Click the button under this tutorial to open Forecasting models; the monthly output sample is loaded and selected for you. Choose column output, model Holt-Winters with season length 12, and click Compute.",
      "Check the prediction interval and the residual control chart: a residual beyond the limits marks a month the model cannot explain.",
      "Open Optimal control chart design, choose the statistical design (EWMA / CUSUM parameters) and enter the shift δ to detect and the minimum ARL₀.",
      "Tick genetic algorithm, particle swarm and simulated annealing, then click Optimise. The convergence plot compares the methods and the landscape shows the optimum.",
      "To include sampling and false-alarm costs, choose the X̄ chart economic design (n, h, L)." ] },
    { id: "alarm", title: "Multivariate monitoring and explainable alarms", time: "15 min", page: "msa", load: ["历史故障"], steps: [
      "Click the button under this tutorial to open Multivariate & measurement systems; the sample with fault history is loaded and selected for you. Choose Hotelling T², phase II with 300 reference rows, and click Run analysis.",
      "Below each out-of-control point, check which variable contributes most.",
      "Open Explainable alarms with the same dataset, variables temperature, pressure, flow and purity, 300 reference rows and fault_log as the fault-history column, then click Explain alarm.",
      "The result answers four questions: where the change began (with a range), whether it is a step, a drift or more variation, which variable, and which past fault it resembles.",
      "Click Explain next alarm to move on. Similarity is a hint and does not replace checking the process." ] },
    { id: "report", title: "One-click flows and reports", time: "10 min", page: "flow", load: ["均值偏移"], steps: [
      "Click the button under this tutorial to open One-click flows; the mean-shift sample is loaded for you. Pick Single-variable process check-up and click Run flow. Steps run in order, with a summary table at the top.",
      "After a few analyses on other pages, click Save recent analyses as a flow to rerun them on new data later.",
      "Add the results you need with + Add to report, then open Report & project.",
      "Click Write draft by rules for Methods, Results and Discussion paragraphs you can edit; with an API key you can also polish them into paper style with AI.",
      "Export Word or Print / save as PDF. Save project stores data, settings, seeds, flows and the report in one file that Open project reproduces." ] },
    { id: "ai", title: "Letting AI help with analysis", time: "5 min", page: "ai", load: ["轴径"], steps: [
      "Open AI assistant, pick a service (Claude, OpenAI, Gemini, DeepSeek, Kimi, MiniMax, Qwen, Zhipu, a local Ollama and more), paste your own API key, click Fetch model list to pick a model, then Save settings and Test connection. Usage is billed to your account.",
      "The button under this tutorial loads the shaft diameter sample. Ask in plain words, for example “draw an X̄-R chart for the shaft data and compute capability with LSL 9.95 and USL 10.05”. The AI calls console functions, and each answer shows which functions it used and their results.",
      "On any other page, ✦ Ask AI at the bottom right sends that page's latest settings, interpretation and result summary along with your question.",
      "The AI can only call the console's 19 analysis functions; it cannot run arbitrary code or touch files on your computer.",
      "AI is optional: the interpretation under each result is rule-based and works offline." ] },
  ],
};

const HELP_FAQ = {
  zh: [
    ["双击后没看到控制台？", "等几秒：控制台会显示在自己的窗口里，或自动在浏览器里打开。不要自己在浏览器里输入 127.0.0.1:8765，那样只会看到“请从启动程序打开”的提示（网址里要带启动程序给的一次性令牌）。Mac 上点程序坞里的图标、Windows 上点“正在运行”小窗口的“在浏览器中打开”，都能重新打开页面。还不行就退出后再双击一次。"],
    ["第一次打开被系统拦住？", "安装包没有购买付费签名。Mac：先双击一次，再到“系统设置 → 隐私与安全性”最下面点“仍要打开”；Windows：在蓝色提示里点“更多信息 → 仍要运行”。只需要做一次。"],
    ["数据会上传吗？", "不会。计算都在你的电脑上完成。只有你自己用 AI 助手（用你自己的密钥）、文献检索或 DOI 核对、下载公开数据集、检查更新时才会联网；每个功能发什么、发给谁见“帮助 → 隐私与联网”。"],
    ["关掉后数据和结果还在吗？", "存进“我的数据集”的数据、自定义统计量和本机插件、论文初稿、研究笔记本、知识卡片和设置都在 ~/.spc-lab 文件夹里，关掉、重启或更新程序都还在。导入的数据默认自动保存到“我的数据集”，下次打开还在。没勾自动保存的数据、模拟生成后没保存的数据集，以及屏幕上的计算结果，关掉后不会留下：数据集在“数据中心”点“保存到我的数据集”；结果用“＋ 加入报告”、“一键导出本页全部图表和数据”或“保存项目”存下来。"],
    ["导出的文件存到哪里了？", "导出和下载时会弹出“存储为”对话框让你选位置；对话框打不开时存进“下载”文件夹，同名文件不会被覆盖。右下角的提示会写明“已保存到：完整路径”，没存成也会写明原因。"],
    ["我该用哪个页面做 ARL 比较？", "“模拟与 ARL”看单条路径、做单个偏移的比较，也是唯一能做“估计参数”的页面；“ARL₀ 校准与偏移扫描”在一串偏移上比较，论文初稿只读它的结果；“多图对比与故障定位”另外比较检出率、延迟、误报和报警后定位到哪个变量。三页顶部都有“我该用哪个页面？”的对照表。"],
    ["怎么更新到新版本又不丢数据？", "先在旧版本“数据中心”把临时数据集都“保存到我的数据集”，退出旧版本，再安装新版本。我的数据集、论文初稿、本机插件和设置在 ~/.spc-lab 里，会自动保留。"],
    ["想再看一遍新手引导？", "点右上角“帮助” → “重新看新手引导”。完整的使用手册在“帮助” → “使用指南”。"],
    ["怎么切换英文界面？", "点右上角 English。数据、列名和 AI 对话不会被翻译。"],
  ],
  en: [
    ["Nothing appeared after double-clicking?", "Wait a few seconds: the console opens in its own window or in your browser. Do not type 127.0.0.1:8765 into the browser yourself; that only shows a “please open from the launcher” page, because the address must carry the one-time token from the launcher. Click the Dock icon on a Mac, or Open in browser in the small “running” window on Windows, to bring the page back. If that fails, quit and double-click again."],
    ["The system blocked the first launch?", "The installers are not paid-signed. Mac: double-click once, then go to System Settings → Privacy & Security and click Open Anyway at the bottom. Windows: in the blue prompt click More info → Run anyway. This is needed only once."],
    ["Is my data uploaded?", "No. All calculations run on your computer. The network is used only when you use the AI assistant (with your own key), literature or DOI lookup, public-dataset download or the update check; the privacy page under the Help menu lists what each sends and to whom."],
    ["Are data and results kept after closing?", "Datasets saved to My datasets, custom statistics and local plugins, paper drafts, the research notebook, knowledge cards and settings live in the ~/.spc-lab folder and survive closing, restarting and updating. Imported data is saved to My datasets automatically by default and is there next time. Imports with auto-save turned off, simulated datasets you did not save, and the results on screen are not kept after closing: save datasets with Save to my datasets in the Data centre, and keep results with + Add to report, Export all figures and data on this page, or Save project."],
    ["Where did my exported file go?", "Exports and downloads open a Save As dialog; if the dialog cannot open, the file goes to your Downloads folder without overwriting a file of the same name. The notice at the bottom right shows “Saved to: full path”, or why the file was not saved."],
    ["Which page should I use for ARL comparisons?", "Simulation & ARL shows a single path and compares charts at one shift, and is the only page with the estimated-parameters mode; ARL₀ calibration & shift sweep compares over a range of shifts, and the paper draft reads only its results; Chart comparison & fault localization also compares detection rate, delay, false alarms and which variable an alarm points to. All three pages show a “Which page should I use?” table at the top."],
    ["How do I update without losing data?", "In the old version, save every temporary dataset to My datasets in the Data centre, quit it, then install the new version. My datasets, paper drafts, local plugins and settings live in ~/.spc-lab and are kept."],
    ["How do I replay the new-user tour?", "Click Help at the top right and choose Replay the new-user tour. The full manual is under Help → User guide."],
    ["How do I switch to Chinese?", "Click 中文 at the top right. Data, column names and AI conversations are not translated."],
  ],
};

// ---------------------------------------------------------------- “我该用哪个页面？”：模拟 / 扫描 / 多图对比三页顶部和“教程”页
// 三页都做“校准到同一个 ARL₀ 再比较”，但能做的事不同（估计参数只在模拟页、故障定位只在多图对比页、论文初稿只读扫描页）。
const ARL_PAGE_GUIDE = {
  zh: {
    title: "我该用哪个页面？（模拟 / 扫描 / 多图对比）",
    intro: "这三页都先把控制图校准到同一个 ARL₀ 再比较，共用“模拟与 ARL”页的过程、故障和控制图设置，但能做的事不同：",
    head: ["页面", "适合做什么", "参数", "结果去哪"],
    rows: [
      { page: "sim", name: "模拟与 ARL",
        what: "看一条带故障的模拟路径；在一个偏移量下比较几张图的 ARL；变采样区间",
        params: "已知，或“估计参数”（用第一阶段样本估计，给出 AARL、SDARL）。目前只有这一页能做估计参数",
        out: "“＋ 加入报告”" },
      { page: "sweep", name: "ARL₀ 校准与偏移扫描",
        what: "在一串偏移上比较 ARL₁ / CED，画 ARL 曲线，出论文用的 CSV / LaTeX 表",
        params: "已知",
        out: "“＋ 加入报告”；论文初稿页“从‘ARL 校准与扫描’结果填入”只读这一页最近一次结果" },
      { page: "cmp", name: "多图对比与故障定位",
        what: "除了 ARL，还比检出率、延迟、误报；多元时报警后定位是哪个变量出问题；也能用带故障标签的真实数据",
        params: "已知（真实数据模式用第一阶段数据估计）",
        out: "“＋ 加入报告”、下载对比表 CSV" },
    ],
    note: "写论文的数值模拟一节：先在扫描页出 ARL 表和曲线；要讨论参数估计误差时到模拟页把“参数”换成“估计参数”；要比较故障定位时到多图对比页。",
    here: "当前页", open: "打开",
  },
  en: {
    title: "Which page should I use? (simulation / sweep / comparison)",
    intro: "All three pages calibrate the charts to the same ARL₀ before comparing them, and share the process, fault and chart settings of the Simulation & ARL page, but they do different things:",
    head: ["Page", "Use it to", "Parameters", "Where results go"],
    rows: [
      { page: "sim", name: "Simulation & ARL",
        what: "See one simulated path with a fault; compare charts' ARL at one shift; variable sampling intervals",
        params: "Known, or estimated (from a phase I sample, giving AARL and SDARL). Only this page has the estimated-parameters mode",
        out: "+ Add to report" },
      { page: "sweep", name: "ARL₀ calibration & shift sweep",
        what: "Compare ARL₁ / CED over a range of shifts, draw ARL curves, export CSV / LaTeX tables for a paper",
        params: "Known",
        out: "+ Add to report; the paper draft's “Fill from ARL calibration & sweep” reads only this page's latest result" },
      { page: "cmp", name: "Chart comparison & fault localization",
        what: "Compare detection rate, delay and false alarms as well as ARL; for several variables, which variable an alarm points to; or use real data with fault labels",
        params: "Known (the real-data mode estimates from phase I data)",
        out: "+ Add to report, download the comparison CSV" },
    ],
    note: "For a paper's simulation section: make the ARL table and curves on the sweep page; switch Parameters to estimated on the simulation page to discuss estimation error; use the comparison page for fault localization.",
    here: "this page", open: "Open",
  },
};
const ARL_GUIDE_KEY = "spc-arlguide-open";
function arlGuideTable(g, current) {
  const t = el("table", { class: "arlguide-table" });
  const hr = el("tr");
  g.head.forEach(h => hr.appendChild(el("th", {}, h)));
  t.appendChild(hr);
  g.rows.forEach(r => {
    const tr = el("tr", r.page === current ? { class: "here" } : {});
    const c0 = el("td");
    if (r.page === current) { c0.appendChild(el("b", {}, r.name)); c0.appendChild(el("span", { class: "small" }, /[一-鿿]/.test(g.here) ? `（${g.here}）` : ` (${g.here})`)); }   // 英文表用半角括号（feat4 扫描）
    else {
      const b = el("button", { type: "button", class: "btn-small linkish" }, r.name);
      b.onclick = () => { if (typeof goPage === "function") goPage(r.page); };
      c0.appendChild(b);
    }
    tr.appendChild(c0);
    [r.what, r.params, r.out].forEach(x => tr.appendChild(el("td", {}, x)));
    t.appendChild(tr);
  });
  return t;
}
// 页面顶部的折叠框（默认收起，展开状态记在本机）；教程页用 open = true 的卡片
function arlGuideBox(current, open) {
  const g = ARL_PAGE_GUIDE[typeof LANG !== "undefined" && LANG === "en" ? "en" : "zh"];
  const d = el("details", { class: "panel arlguide", "data-noi18n": "", "data-arlguide": current || "" });
  d.appendChild(el("summary", {}, g.title));
  d.appendChild(el("p", { class: "small" }, g.intro));
  const wrap = el("div", { class: "arlguide-wrap" });
  wrap.appendChild(arlGuideTable(g, current));
  d.appendChild(wrap);
  d.appendChild(el("p", { class: "small" }, g.note));
  const saved = typeof lsGet === "function" ? lsGet(ARL_GUIDE_KEY, false) : false;
  if (open || saved) d.open = true;
  if (!open) d.addEventListener("toggle", () => { if (typeof lsSet === "function") lsSet(ARL_GUIDE_KEY, d.open); });
  return d;
}
const ARL_GUIDE_PAGES = ["sim", "sweep", "cmp"];
// 合并后的“ARL 实验”页：三个分页顶部同一排分页标签（各分页的设置、计算和结果原样保留，过程与控制图设置三页共用）
const ARL_TABS = {
  zh: { title: "ARL 实验", label: "ARL 实验的分页",
        sub: "三个分页共用同一套过程、故障和控制图设置：先在“单条路径与 ARL”设好，再到另外两个分页校准、扫描或对比。",
        names: { sim: "单条路径与 ARL", sweep: "ARL₀ 校准与偏移扫描", cmp: "多图对比与故障定位" } },
  en: { title: "ARL experiments", label: "Pages of ARL experiments",
        sub: "The three pages share one set of process, fault and chart settings: set them on “Single path & ARL”, then calibrate, sweep or compare on the other two.",
        names: { sim: "Single path & ARL", sweep: "ARL₀ calibration & shift sweep", cmp: "Chart comparison & fault localization" } },
};
function arlTabsStrip(current) {
  const g = ARL_TABS[typeof LANG !== "undefined" && LANG === "en" ? "en" : "zh"];
  const box = el("div", { class: "arltabs", "data-noi18n": "", "data-arltabs": current });
  box.appendChild(el("div", { class: "arltabs-title" }, g.title));
  const seg = el("div", { class: "segmented", role: "tablist", "aria-label": g.label });
  ARL_GUIDE_PAGES.forEach(p => {
    const on = p === current;
    const b = el("button", { type: "button", role: "tab", "aria-selected": on ? "true" : "false", "data-arl": p, class: on ? "on" : "" },
      g.names[p]);
    if (!on) b.onclick = () => { if (typeof goPage === "function") goPage(p); };
    seg.appendChild(b);
  });
  box.appendChild(seg);
  box.appendChild(el("p", { class: "small" }, g.sub));
  return box;
}
function arlTabsInit() {
  ARL_GUIDE_PAGES.forEach(p => {
    const sec = $("tab-" + p); if (!sec) return;
    const old = sec.querySelector(":scope > .arltabs"); if (old) old.remove();
    sec.prepend(arlTabsStrip(p));
  });
}
function arlGuideInit() {
  arlTabsInit();
  ARL_GUIDE_PAGES.forEach(p => {
    const sec = $("tab-" + p); if (!sec) return;
    const old = sec.querySelector(":scope > details.arlguide"); if (old) old.remove();
    const head = sec.querySelector(":scope > .pagehead");
    const box = arlGuideBox(p, false);
    if (head) head.after(box); else sec.prepend(box);
  });
}

// ---------------------------------------------------------------- 每个模块的入门引导（第一次打开该模块的页面时自动弹出）
// 小卡片贴在页面标题下面，可以逐步翻看、关闭，或选“不再提示”关掉所有自动引导；“教程”页可以随时重看。
const MODULE_GUIDES = {
  zh: {
    data: { title: "数据中心模块入门", steps: [
      "“数据”页：导入 CSV / Excel，或按“模拟与 ARL”页的设置生成模拟数据；所有分析页都从这里取数据。真实数据集（内置 NIST / NAB 实测数据、公开数据集目录）在“案例应用 → 真实数据集”。",
      "导入后先看数据预览和列类型；宽表可以用“所选列合成一列”变成控制图需要的长表。",
      "要长期保留的数据点“存进我的数据集”，下次启动自动放回；临时数据关掉控制台就清空。",
      "“因果数据集”页：用结构方程写变量之间的因果关系，在根因变量上加故障，生成带根因标签的数据，用来检验诊断方法。" ] },
    method: { title: "方法设计模块入门", steps: [
      "“方法设计”页：用公式或代码定义自己的统计量，先“验证（试运行）”，再“保存到控制图库”。",
      "保存后它会出现在“模拟”页的控制图下拉框、偏移扫描和多图对比里，用同一套 ARL₀ 校准。",
      "“质量控制图”页画经典控制图（I-MR、X̄-R、P、U 等）并套用判异规则。",
      "“控制图优化设计”页为 EWMA / CUSUM 或 X̄ 图挑参数；页面顶部有“运行示例”按钮。" ] },
    sim: { title: "仿真实验模块入门", steps: [
      "先在“模拟与 ARL”页依次设定场景、过程、故障和控制图，点“生成数据并画控制图”看一条路径。",
      "“ARL₀ 校准与偏移扫描”页一键把各图校准到同一个 ARL₀（单变量 370、多元 200），再在一串偏移上比较 ARL₁。",
      "“多图对比与故障定位”页给出检出率、延迟、误报和定位准确率的对比表，可下载 CSV。",
      "固定随机种子就能完全复现；常用的目标 ARL₀、容差和偏移网格可以存进“研究档案”，以后自动预填。" ] },
    empirical: { title: "案例应用模块入门", steps: [
      "“真实数据集”页列出所有真实数据（内置 NIST / NAB 实测数据、下载的公开数据集、你导入的数据），每份写了出处、许可、规模、变量和建议的分析；点“用这个数据做案例分析”，一键走完第一阶段估计、第二阶段监控、控制图选择和诊断，结果可以直接写进论文初稿。",
      "“统计分析”页做正态性检验、过程能力和假设检验，结果下面有智能解读。",
      "“多元与测量系统”页做 Hotelling T² / PCA 多元监控、量具 R&R 和方差分析。",
      "“可解释报警”页在报警后回答：从哪行开始、什么类型的变化、哪个变量、像哪类旧故障。",
      "“预测模型”页先用模型去掉趋势和季节，再对残差画控制图，适合有自相关的数据。" ] },
    export: { title: "项目导出模块入门", steps: [
      "“导出项目”页：保存项目文件（以后打开就能接着做），或把代码、数据、图表、设置和随机种子打成一个压缩包；论文初稿是其中一种导出格式。",
      "在各页结果上方点“＋ 加入报告”，图、表和解读会收集到“报告与项目”页。",
      "“报告与项目”页可以按规则写草稿，导出 Word 或 PDF；“保存项目”把数据、设置和随机种子存成一个文件。",
      "“流程图与技术路线图”页选一个模板（每个模板旁边写着适合画什么），改文字就能得到论文用的图。" ] },
  },
  en: {
    data: { title: "Getting started: Data Center", steps: [
      "The Data page imports CSV / Excel or simulates data with the settings of the Simulation & ARL page; every analysis page uses these datasets. Real datasets (built-in NIST / NAB measurements, the public dataset catalogue) are under Case Studies → Real datasets.",
      "After importing, check the preview and column types; wide tables can be stacked into the long format charts need.",
      "Save datasets you want to keep to My datasets so they come back next time; temporary data are cleared when the console closes.",
      "The Causal datasets page writes causal relations as structural equations, injects faults at a root cause and generates labelled data for testing diagnosis methods." ] },
    method: { title: "Getting started: Method Design", steps: [
      "On the Method Design page define your own statistic by formula or code, click Validate (trial run), then Save to chart library.",
      "Once saved it appears in the chart list of the Simulation page, the shift sweep and the multi-chart comparison, calibrated the same way.",
      "The Control charts page draws classic charts (I-MR, X̄-R, P, U and more) and applies run rules.",
      "The Optimal control chart design page picks parameters for EWMA / CUSUM or X̄ charts; use Run example at the top of the page." ] },
    sim: { title: "Getting started: Simulation Experiments", steps: [
      "On Simulation & ARL set the scenario, process, fault and charts, then click Simulate and plot charts to see one path.",
      "ARL₀ calibration & shift sweep calibrates all charts to one ARL₀ (370 univariate, 200 multivariate) and compares ARL₁ over a grid of shifts.",
      "Multi-chart comparison & fault localization gives detection rate, delay, false alarms and localisation accuracy, downloadable as CSV.",
      "A fixed seed makes results reproducible; save your usual target ARL₀, tolerance and shift grid in the Research profile to prefill them later." ] },
    empirical: { title: "Getting started: Case Studies", steps: [
      "Real datasets lists all real data (built-in NIST / NAB measurements, downloaded public datasets, your imported data) with source, licence, size, variables and a suggested analysis; “Run a case study” does Phase I estimation, Phase II monitoring, chart choice and a diagnosis in one go, and the result can go into the paper draft.",
      "Statistical analysis runs normality tests, process capability and hypothesis tests, each with an interpretation.",
      "Multivariate & measurement systems covers Hotelling T² / PCA monitoring, gauge R&R and ANOVA.",
      "Explainable alarms answers where a change began, what kind of change it is, which variable, and which past fault it resembles.",
      "Forecasting models remove trend and seasonality first and chart the residuals, which suits autocorrelated data." ] },
    export: { title: "Getting started: Project Export", steps: [
      "Export project saves a project file to reopen later, or packs code, data, figures, settings and random seeds into one zip; the paper draft is one of the export formats.",
      "Click + Add to report above any result to collect figures, tables and interpretations on the Report & project page.",
      "Report & project writes a rule-based draft and exports Word or PDF; Save project stores data, settings and seeds in one file.",
      "Diagrams offers templates, each with a note on what it suits; edit the text to get a figure for your paper." ] },
  },
};
const GUIDE_SEEN_KEY = "spc-guide-seen";
const GUIDE_OFF_KEY = "spc-guide-off";

function guideLs(key, dflt) { try { const v = JSON.parse(localStorage.getItem(key)); return v == null ? dflt : v; } catch (e) { return dflt; } }
function guideLsSet(key, v) { try { localStorage.setItem(key, JSON.stringify(v)); } catch (e) { /* 存不下就算了 */ } }
const guideModuleOf = (page) => (typeof moduleOf === "function" ? moduleOf(page) : null);

let GUIDE_UI = null;   // 当前引导卡片的 Esc 关闭登记（common.js 的 makeClosable）
function guideClose() {
  document.querySelectorAll(".coachwrap").forEach(n => n.remove());
  if (GUIDE_UI) { GUIDE_UI.destroy(); GUIDE_UI = null; }
}

// 在某一页标题下面显示某个模块的引导卡片
// 卡片放在页面标题和第一个面板之间、占自己的位置（不再浮在第一个面板的标题和折叠箭头上面）；
// 箭头指向上面的页面标题；它不是模态对话框，所以用 role="region"。点“上一步 / 下一步”换页时焦点留在卡片里。
function guideShow(modId, page, step = 0) {
  const ae = typeof document !== "undefined" ? document.activeElement : null;
  const hadFocus = !!(ae && ae.closest && ae.closest(".coachwrap"));
  guideClose();
  const en = typeof LANG !== "undefined" && LANG === "en";
  const g = (MODULE_GUIDES[en ? "en" : "zh"] || {})[modId];
  const sec = document.getElementById("tab-" + page);
  if (!g || !sec) return false;
  const head = sec.querySelector(".pagehead");
  const wrap = el("div", { class: "coachwrap", "data-noi18n": "", "data-mod": modId });
  wrap.style.cssText = "position:relative;margin:6px 0 16px";
  const card = el("div", { class: "coachmark", role: "region", "aria-label": g.title });
  card.style.cssText = "position:relative;max-width:440px;background:var(--surface);border:1px solid var(--green);" +
    "border-radius:0;box-shadow:var(--shadow-2);padding:12px 14px;font-size:13px;line-height:1.6";
  const arrow = el("div");
  arrow.style.cssText = "position:absolute;top:-7px;left:24px;width:12px;height:12px;background:var(--surface);border-left:1px solid var(--green);" +
    "border-top:1px solid var(--green);transform:rotate(45deg)";
  card.append(arrow);
  const top = el("div"); top.style.cssText = "display:flex;align-items:center;gap:8px;margin-bottom:4px";
  top.append(el("b", {}, g.title), el("span", { class: "small" }, `${step + 1} / ${g.steps.length}`));
  const x = iconButton("close", { class: "coachx", title: en ? "Close (Esc)" : "关闭（Esc）", "aria-label": en ? "Close" : "关闭" });
  x.onclick = guideClose;
  top.append(x);
  card.append(top, el("p", { class: "coachtext" }, g.steps[step]));
  const acts = el("div", { class: "actions" }); acts.style.cssText = "display:flex;gap:6px;flex-wrap:wrap;margin-top:6px";
  if (step > 0) { const b = el("button", { class: "btn-small", type: "button" }, en ? "Back" : "上一步"); b.onclick = () => guideShow(modId, page, step - 1); acts.append(b); }
  const last = step === g.steps.length - 1;
  const nx = el("button", { class: "btn-small primary", type: "button" }, last ? (en ? "Done" : "完成") : (en ? "Next" : "下一步"));
  nx.onclick = () => (last ? guideClose() : guideShow(modId, page, step + 1));
  acts.append(nx);
  const off = el("button", { class: "btn-small linkish", type: "button" }, en ? "Don't show again" : "不再提示");
  off.onclick = () => { guideLsSet(GUIDE_OFF_KEY, true); guideClose(); };
  acts.append(off);
  card.append(acts);
  wrap.append(card);
  if (head) head.insertAdjacentElement("afterend", wrap); else sec.prepend(wrap);
  if (hadFocus && nx.focus) nx.focus();
  if (typeof makeClosable === "function") GUIDE_UI = makeClosable(wrap, { button: false, isOpen: () => wrap.isConnected, onClose: guideClose });
  return true;
}

// pageshown：这一模块第一次打开时自动弹出（记在本地；选了“不再提示”就都不弹）
function guideOnPage(page) {
  guideClose();
  if (typeof tourActive === "function" && tourActive()) return false;   // 新手引导进行中：不另外弹模块卡片
  const m = guideModuleOf(page);
  if (!m || !MODULE_GUIDES.zh[m.id] || guideLs(GUIDE_OFF_KEY, false)) return false;
  const seen = guideLs(GUIDE_SEEN_KEY, {});
  if (seen[m.id]) return false;
  seen[m.id] = true; guideLsSet(GUIDE_SEEN_KEY, seen);
  return guideShow(m.id, page, 0);
}

// 教程页里的“各模块入门引导”卡片
function guideHelpCard(en) {
  const card = el("div", { class: "card helpcard", id: "help-guides" });
  card.append(el("h3", {}, en ? "Module guides (shown the first time you open a module)" : "各模块入门引导（第一次打开模块时自动弹出）"));
  const mods = (typeof MODULES !== "undefined" ? MODULES : []).filter(m => MODULE_GUIDES.zh[m.id]);
  mods.forEach(m => {
    const g = MODULE_GUIDES[en ? "en" : "zh"][m.id];
    const row = el("div"); row.style.cssText = "margin:8px 0 12px";
    row.append(el("b", {}, g.title));
    const ol = el("ol", { class: "helpsteps" });
    g.steps.forEach(t => ol.append(el("li", {}, t)));
    row.append(ol);
    const b = el("button", { class: "btn-small" }, en ? "Open and show the guide" : "打开并演示引导");
    b.onclick = () => { const page = m.pages[0]; goPage(page); guideShow(m.id, page, 0); };
    row.append(b);
    card.append(row);
  });
  const off = guideLs(GUIDE_OFF_KEY, false);
  const t = el("button", { class: "btn-small", id: "guideToggle" },
    off ? (en ? "Turn automatic guides back on" : "重新开启自动引导") : (en ? "Reset: show guides again on first visit" : "重置：每个模块再自动弹出一次"));
  t.onclick = () => { guideLsSet(GUIDE_OFF_KEY, false); guideLsSet(GUIDE_SEEN_KEY, {}); t.textContent = en ? "Done: guides will show again" : "好了：引导会再次弹出"; };
  card.append(t);
  return card;
}

// 打开教程对应的页面：先载入这个教程要用的示例（已经在列表里就不再载入），再打开页面并选好它
async function helpOpen(t) {
  let id = null;
  for (const part of t.load || []) {
    try {
      if (!exampleDs(part)) await loadSampleData({ match: part });
      const d = exampleDs(part); if (d && !id) id = d.id;
    } catch (e) { showHintNotice(e.message); }
  }
  if (id && typeof useDataset === "function") useDataset(id, t.page); else goPage(t.page);
}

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
  box.appendChild(guideHelpCard(en));
  box.appendChild(arlGuideBox("", true));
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
    go.onclick = async () => { go.disabled = true; try { await helpOpen(t); } finally { go.disabled = false; } };
    card.appendChild(go);
    box.appendChild(card);
  });
  const faq = el("div", { class: "card helpcard" });
  faq.appendChild(el("h3", {}, en ? "Common questions" : "常见问题"));
  const dl = el("dl", { class: "helpfaq" });
  HELP_FAQ[en ? "en" : "zh"].forEach(([q, a]) => { dl.appendChild(el("dt", {}, q)); dl.appendChild(el("dd", {}, a)); });
  faq.appendChild(dl);
  faq.appendChild(el("p", { class: "muted" }, en
    ? "The full manual is on the User guide page (Help → User guide at the top right); developer notes are in docs/开发者说明.md."
    : "完整的使用手册在“使用指南”页（右上角“帮助” → “使用指南”）；开发者说明在项目的 docs/开发者说明.md。"));
  box.appendChild(faq);
}

const PAGE_TITLES_EN = { home: "Home", sim: "Simulation & ARL", sweep: "ARL₀ calibration & shift sweep", causal: "Causal datasets",
  method: "Method Design (define a new statistic)", data: "Data", project: "Export project", guide: "User guide", cc: "Control charts", analysis: "Statistical analysis",
  cmp: "Multi-chart comparison & fault localization", ai: "AI assistant", report: "Report & project", diagram: "Diagrams", forecast: "Forecasting models",
  opt: "Optimal control chart design", msa: "Multivariate & measurement systems", alarm: "Explainable alarms", flow: "One-click flows", help: "Tutorials", notebook: "Research notebook", profile: "Research profile", nn: "Neural network design", explain: "Interpretability by design",
  knowledge: "Literature knowledge base", cases: "Real datasets", paper: "Paper draft" };

function helpInit() {
  helpRender();
  arlGuideInit();
  document.addEventListener("langchange", () => { helpRender(); guideClose(); arlGuideInit(); });
}
if (typeof document !== "undefined" && typeof module === "undefined")
  document.addEventListener("pageshown", (ev) => { try { guideOnPage(ev.detail && ev.detail.name); } catch (e) { console.warn(e); } });

if (typeof module !== "undefined") module.exports = { TUTORIALS, HELP_FAQ, PAGE_TITLES_EN, MODULE_GUIDES, ARL_PAGE_GUIDE };
