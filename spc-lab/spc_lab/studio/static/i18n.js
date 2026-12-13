"use strict";
// 中英文界面切换。页面按中文写成；切到英文时，用下面的对照表替换界面上的文字（文字节点、placeholder、title）。
// 数据集名、列名、AI 对话内容不翻译；服务器返回的提示和预设场景说明目前仍为中文。
let LANG = (() => { try { return localStorage.getItem("spc-lang") === "en" ? "en" : "zh"; } catch (e) { return "zh"; } })();

const I18N_DICT = {
  "SPC 科研控制台": "SPC Research Console", "开源质量统计与科研": "Open-source quality statistics", "工作区": "Workspace",
  "首页": "Home", "模拟与 ARL": "Simulation & ARL", "数据": "Data", "分析": "Analysis", "统计分析": "Statistical analysis",
  "AI 助手": "AI assistant", "更多": "More", "科研工作台": "Research workbench",
  "只在你自己的电脑上运行，数据不会上传。": "Runs only on your computer; data never leaves it.",
  "欢迎使用 SPC 科研控制台": "Welcome to the SPC Research Console",
  "从左边选一个功能，或在下面按类别挑方法：选数据、设参数、一键出结果，每个结果下面都有“智能解读”。已经放好了几份示例数据，可以直接试。":
    "Pick a feature on the left or a method below: choose data, set parameters, get results in one click, with an automatic interpretation under every result. Sample datasets are already loaded, so you can try it right away.",
  "开始模拟": "Start simulating", "导入数据": "Import data", "做统计分析": "Run an analysis", "当前数据集": "Datasets loaded",
  "控制图方法": "Chart methods", "假设检验": "Hypothesis tests", "带智能解读的分析": "Analyses with interpretation",
  "不用导入数据：设定过程和故障，生成模拟数据，比较各控制图发现故障的速度。":
    "No data needed: define a process and a fault, simulate data, and compare how fast each chart detects the fault.",
  "1. 场景": "1. Scenario", "预设场景": "Preset scenario", "2. 过程": "2. Process", "过程模型": "Process model",
  "独立同分布": "i.i.d.", "AR(1) 自相关": "AR(1) autocorrelated", "φ（自相关系数）": "φ (autocorrelation)",
  "噪声分布": "Noise distribution", "正态": "Normal", "t 分布（厚尾）": "t (heavy tails)", "伽马（右偏）": "Gamma (right-skewed)",
  "对数正态（右偏）": "Lognormal (right-skewed)", "自由度": "Degrees of freedom", "形状 k（越小越偏）": "Shape k (smaller = more skewed)",
  "σ（越大越偏）": "σ (larger = more skewed)", "变量个数 p（1 = 单变量）": "Variables p (1 = univariate)", "相关系数 ρ": "Correlation ρ",
  "相关结构": "Correlation structure", "等相关（任意两变量都是 ρ）": "Equicorrelation (every pair ρ)",
  "递减相关（ρ 的 |i−j| 次方）": "Decaying (ρ to the |i−j|)", "均值偏移方向": "Shift direction",
  "只移动第 1 个变量": "First variable only", "所有变量同向移动": "All variables together",
  "所有分布都已标准化为均值 0、方差 1，便于和正态情形直接比较。多元时偏移量 δ 按马氏距离计算。":
    "All distributions are standardized to mean 0 and variance 1 for direct comparison with the normal case. For multivariate data δ is a Mahalanobis distance.",
  "3. 故障": "3. Fault", "故障类型": "Fault type", "无故障（在控）": "No fault (in control)", "均值偏移 x+δ": "Mean shift x+δ",
  "标准差放大 x·(1+δ)": "SD inflation x·(1+δ)", "方差放大 x·√(1+δ)": "Variance inflation x·√(1+δ)", "渐进漂移": "Gradual drift",
  "δ（单条演示用）": "δ (for the single path)", "τ（第几个点开始）": "τ (fault start point)", "漂移周期": "Drift period",
  "4. 控制图": "4. Control charts", "＋ 加一个控制图": "+ Add a chart",
  "目标在控 ARL₀（所有图都校准到这个值，公平比较）": "Target in-control ARL₀ (all charts calibrated to it)",
  "随机种子（相同种子结果可复现）": "Random seed (same seed, same results)", "单条路径演示": "Single-path demo",
  "序列长度": "Series length", "生成数据并画控制图": "Simulate and plot charts", "下载这条数据（CSV）": "Download this series (CSV)",
  "存为数据集": "Save as dataset", "蒙特卡洛 ARL 比较": "Monte Carlo ARL comparison",
  "每个控制图先用无故障数据把控制限校准到目标 ARL₀，再用新的随机数独立验证，最后在各偏移量下算失控 ARL（越小越快发现故障）。故障类型、τ 和控制图沿用左侧设置。":
    "Each chart's limit is calibrated to the target ARL₀ on fault-free data, validated on fresh random numbers, then out-of-control ARL is estimated at each shift (smaller = faster detection). Fault type, τ and charts come from the left panel.",
  "偏移量 δ（逗号分隔）": "Shift sizes δ (comma-separated)", "精度": "Precision", "快速（约 1 秒）": "Fast (about 1 s)",
  "标准": "Standard", "精细（较慢）": "Fine (slower)", "运行蒙特卡洛": "Run Monte Carlo",
  "导入 CSV / Excel，或生成模拟数据；所有分析页都从这里取数据。": "Import CSV/Excel or simulate data; every analysis page uses these datasets.",
  "数据集": "Datasets",
  "数据集只保存在控制台运行期间的内存里，关掉控制台就清空；需要保留的数据请点“导出 CSV”。":
    "Datasets live in memory while the console runs and are cleared when it closes; use “Export CSV” to keep them.",
  "导入文件": "Import a file",
  "支持 CSV / TXT（逗号、制表符、分号分隔，自动识别 UTF-8 和 GBK 编码）和 Excel .xlsx（旧版 .xls 请先另存为 .xlsx）。文件只在你的电脑上读取。空白、NA、*、# N/A 等记为缺失值。":
    "CSV/TXT (comma, tab or semicolon; UTF-8 or GBK detected automatically) and Excel .xlsx (save old .xls as .xlsx first). Files are read only on your computer. Blanks, NA, * and #N/A count as missing.",
  "工作表": "Sheet", "跳过开头几行": "Skip first rows", "列名": "Column names", "第一行是列名": "First row has names",
  "没有列名（自动命名 C1、C2……）": "No names (use C1, C2, …)", "数据集名称（可不填）": "Dataset name (optional)",
  "导入为数据集": "Import as dataset", "生成模拟数据": "Simulate data",
  "过程、故障和 δ、τ 沿用“模拟与 ARL”页左侧的设置。可以把标准化的数据换算到实际量纲（例如均值 10.0、标准差 0.05），方便做过程能力分析。":
    "Process, fault, δ and τ come from the Simulation & ARL page. You can rescale to real units (for example mean 10.0, SD 0.05) for capability analysis.",
  "行数": "Rows", "均值": "Mean", "标准差": "SD", "随机种子": "Random seed", "名称（可不填）": "Name (optional)", "生成数据集": "Create dataset",
  "整理当前数据集": "Tidy the current dataset", "每个操作都会生成一个新数据集，原数据不变。": "Each action creates a new dataset; the original is unchanged.",
  "选择列（按住 ⌘ 可多选）": "Columns (hold ⌘ for several)", "只保留所选列": "Keep selected columns",
  "删去所选列有缺失的行": "Drop rows missing in selected columns", "所选列合成一列（宽表转长表）": "Stack selected columns (wide to long)",
  "每几行一个子组": "Rows per subgroup", "按固定大小加子组列": "Add fixed-size subgroup column",
  "正态性检验、过程能力、假设检验。选数据和方法，点“计算”，结果下面自动给出解读。":
    "Normality, capability and hypothesis tests. Choose data and a method, click Compute, and an interpretation appears under the result.",
  "选择数据与分析": "Data and analysis", "正态性检验（Shapiro-Wilk、Anderson-Darling、概率图）": "Normality test (Shapiro-Wilk, Anderson-Darling, probability plot)",
  "过程能力（Cp、Cpk、Pp、Ppk）": "Process capability (Cp, Cpk, Pp, Ppk)", "检验": "Test",
  "单样本 t 检验": "One-sample t-test", "双样本 t 检验": "Two-sample t-test", "配对 t 检验": "Paired t-test",
  "单因子方差分析（多组均值）": "One-way ANOVA (group means)", "单比例检验": "One-proportion test", "双比例检验": "Two-proportion test",
  "单方差检验（卡方）": "One-variance test (chi-square)", "双方差检验（F 与 Levene）": "Two-variance test (F and Levene)",
  "等方差检验（多组 Levene）": "Equal variances (Levene, several groups)", "符号检验（中位数）": "Sign test (median)",
  "Wilcoxon 符号秩检验": "Wilcoxon signed-rank test", "Mann-Whitney 检验（两组）": "Mann-Whitney test (two groups)",
  "数据来源": "Data source", "用数据集里的列": "Columns in a dataset", "直接填汇总数（事件数 / 试验数）": "Summary counts (events / trials)",
  "数据列": "Data column", "两组数据的格式": "Two-group layout", "一列数据 + 一列分组": "Values + group column", "每组一列": "One column per group",
  "分组列": "Group column", "第 2 列": "Column 2", "各组所在的列（按住 ⌘ 多选）": "Group columns (hold ⌘)",
  "“事件”对应的值（数值列默认 1）": "Value counted as an event (numeric default 1)", "事件数": "Events", "试验数": "Trials",
  "第 2 组事件数": "Group 2 events", "第 2 组试验数": "Group 2 trials", "计算方法": "Method", "精确二项检验": "Exact binomial",
  "正态近似": "Normal approximation", "假设值": "Hypothesized value", "方差": "Variances", "不假定相等（Welch，推荐）": "Not assumed equal (Welch, recommended)",
  "假定相等": "Assumed equal", "备择假设": "Alternative", "不等于（双侧）": "Not equal (two-sided)", "大于": "Greater than", "小于": "Less than",
  "置信水平": "Confidence level", "规格下限": "Lower spec (LSL)", "规格上限": "Upper spec (USL)", "目标值": "Target", "子组": "Subgroups",
  "单值数据（每个值一个子组）": "Individual values", "按一列分组": "By a subgroup column", "子组列": "Subgroup column", "子组大小": "Subgroup size",
  "组内标准差的估计方法": "Within-subgroup SD method", "默认（单值：平均移动极差；有子组：合并标准差）": "Default (individuals: average moving range; subgroups: pooled SD)",
  "单值：移动极差中位数": "Individuals: median moving range", "有子组：平均极差 R̄": "Subgroups: average range R̄", "有子组：平均标准差 S̄": "Subgroups: average SD S̄",
  "非正态处理": "Non-normal data", "不变换": "No transform", "Box-Cox 变换": "Box-Cox transform", "λ（空着则自动估计）": "λ (blank = estimate)", "计算": "Compute",
  "所有结果都由本机 Python 计算。p 值小于 0.05 时，通常认为在 5% 水平上有统计学差异；这只是惯例，请结合样本量和实际意义判断。":
    "All results are computed locally in Python. p < 0.05 is conventionally called significant at the 5% level; judge it together with sample size and practical importance.",
  "选择数据集和分析方法后点“计算”。": "Choose a dataset and a method, then click Compute.",
  "用你自己的 API 密钥连接 Claude 或 OpenAI；AI 只能调用控制台自己的功能，每一步都列出来供核对。":
    "Connect Claude or OpenAI with your own API key. The AI can only use the console's own functions, and every step is listed for checking.",
  "连接 AI": "Connect AI", "服务": "Provider", "模型名": "Model name", "模型名在服务商网站的模型列表里可以查到，原样复制过来即可。": "Copy the model name from your provider's model list.",
  "API 密钥": "API key", "高级：接口地址": "Advanced: endpoint", "接口地址": "Endpoint",
  "一般不用改。用 OpenAI 兼容的其他服务（或本机模型服务）时填它的地址。": "Usually leave as is. Set it for another OpenAI-compatible service or a local model server.",
  "在这台电脑上记住设置和密钥": "Remember settings and key on this computer", "保存设置": "Save settings", "忘记密钥": "Forget key", "它能做什么": "What it can do",
  "AI 只能调用控制台自己的功能：生成模拟数据、蒙特卡洛 ARL、单条序列演示、正态性检验、过程能力、假设检验、整理数据、查看数据集和控制图库。它不能运行代码，也不能删除数据。每次调用和计算结果都列在回答下面，方便核对数字。":
    "The AI can only call console functions: simulate data, Monte Carlo ARL, single-path demo, normality, capability, hypothesis tests, tidy data, and browse datasets and the chart library. It cannot run code or delete data. Every call and result is listed under the answer so you can check the numbers.",
  "提问和用到的数据摘要会发送给你选择的 AI 服务，费用记在你自己的账号上。": "Your questions and data summaries are sent to the AI provider you chose, billed to your own account.",
  "对话": "Conversation", "先在左边填好服务、模型名和密钥，然后在下面提问。": "Fill in provider, model and key on the left, then ask below.",
  "发送": "Send", "新对话": "New chat", "切换界面语言": "Switch interface language",
  "打开原来的“SPC 研习台”科研工作台（研究计划、文献、实验记录等）": "Open the original SPC research workbench (plans, literature, experiment log)",
  "用同样的过程、故障、长度和种子生成数据，存到“数据”页，供能力分析和检验使用": "Create a dataset with the same process, fault, length and seed for capability analysis and tests",
  "例如：模拟轴径，均值偏移 1σ": "e.g. simulated shaft diameter, 1σ mean shift",
  "例如每行是一个子组、5 列是 5 个测量值时，合成“值”和“子组”两列": "e.g. one subgroup per row with 5 measurement columns becomes value and subgroup columns",
  "均值": "Mean", "比例": "Proportion", "非参数": "Nonparametric", "例如 1 或 不合格": "e.g. 1 or defect", "可不填": "optional",
  "填写你账号能用的模型名": "A model name available to your account", "粘贴密钥（留空则保持原来的）": "Paste key (blank keeps the current one)",
  "例如：用模拟比较几种控制图对小偏移的检测速度（Ctrl 或 ⌘ + 回车发送）": "e.g. compare how fast several charts detect small shifts (Ctrl/⌘ + Enter to send)",
  "假设均值 μ₀": "Hypothesized mean μ₀", "假设的均值差 μ₁ − μ₂": "Hypothesized difference μ₁ − μ₂", "假设的平均差（第 1 列 − 第 2 列）": "Hypothesized mean difference (col 1 − col 2)",
  "假设比例 p₀": "Hypothesized proportion p₀", "假设标准差 σ₀": "Hypothesized SD σ₀", "假设中位数": "Hypothesized median",
  "假设中位数（填了第 2 列则为配对差的中位数）": "Hypothesized median (of paired differences if column 2 is set)",
  "第 2 列（配对时填，可不填）": "Column 2 (for paired data, optional)", "数据列（不用）": "Data column (not used)", "第 1 列": "Column 1", "（选择一列）": "(choose a column)",
  "统计量": "Statistic", "p 值": "p-value", "结论（α = 0.05）": "Conclusion (α = 0.05)", "不像正态分布": "Not normal", "与正态分布相容": "Consistent with normal",
  "正态概率图": "Normal probability plot", "点越贴近直线越像正态分布；两端弯曲说明有偏态或厚尾。": "Points near the line suggest normality; bending at the ends indicates skew or heavy tails.",
  "描述统计": "Descriptive statistics", "缺失": "Missing", "最小": "Min", "中位数": "Median", "最大": "Max", "偏度": "Skewness", "峰度": "Kurtosis",
  "直方图": "Histogram", "组内（短期）正态曲线": "Within (short-term) normal curve", "整体（长期）正态曲线": "Overall (long-term) normal curve",
  "能力直方图": "Capability histogram", "组内（Cp 系列）": "Within (Cp family)", "整体（Pp 系列）": "Overall (Pp family)",
  "不合格品率（PPM）": "Nonconforming (PPM)", "低于下限": "Below LSL", "高于上限": "Above USL", "合计": "Total", "实际观测": "Observed",
  "预期（整体）": "Expected (overall)", "预期（组内）": "Expected (within)", "目标": "Target",
  "估计值": "Estimate", "样本量": "Sample size", "各组均值": "Group means", "各组标准差": "Group SDs", "各组中位数": "Group medians", "各组比例": "Group proportions",
  "Fisher 精确检验 p 值": "Fisher exact p-value", "Brown-Forsythe（Levene）p 值": "Brown-Forsythe (Levene) p-value", "大于 / 小于 / 等于假设值": "Above / below / equal to hypothesized",
  "p 值算法": "p-value method", "R²（组间平方和占比）": "R² (between-group share)", "组": "Groups", "事件": "Event", "项目": "Item", "值": "Value",
  "正在计算……": "Computing…", "已填写密钥（只在本次运行的内存里）": "Key entered (kept in memory for this run only)",
  "已记住密钥（保存在这台电脑上，只有你能读）": "Key remembered (saved on this computer, readable only by you)", "使用环境变量里的密钥": "Using the key from an environment variable",
  "还没有密钥": "No key yet", "正在保存…": "Saving…", "已保存，可以提问了。": "Saved. You can ask now.", "已保存。还需要填写模型名。": "Saved. A model name is still needed.",
  "已保存。还需要填写 API 密钥。": "Saved. An API key is still needed.", "服务或模型变了，对话已重新开始。": "Provider or model changed; the conversation was restarted.",
  "正在删除…": "Deleting…", "已删除保存的密钥。": "Saved key deleted.", "新对话。": "New conversation.", "：点开查看输入和计算结果": ": click to see inputs and results",
  "（出错）": "(error)", "输入": "Input", "结果": "Result", "正在思考和计算…（跑蒙特卡洛时可能要几分钟）": "Thinking and computing… (Monte Carlo can take minutes)",
  "（还没有数据集：先到“数据”页导入或生成）": "(No datasets yet: import or simulate one on the Data page)", "（不用）": "(none)",
  "达标": "Meets criteria", "需注意": "Attention", "不达标": "Not met", "说明": "Note", "智能解读": "Interpretation",
  "按计算结果套用固定规则生成，不联网": "Written from the results with fixed rules, offline", "判断依据": "Criteria", "主要发现": "Findings",
  "注意事项": "Cautions", "下一步建议": "Next steps", "AI 增强解读": "AI interpretation",
  "需要先在“AI 助手”页填好密钥；只用上面的数字，不另外计算。": "Needs a key on the AI assistant page; uses only the numbers above.",
  "正在请 AI 写解读……": "Asking the AI…", "（AI 没有给出文字）": "(no text from the AI)", "以下由 AI 根据上面的结果写成，请核对数字。": "Written by the AI from the results above; please check the numbers.",
  "下载为 SVG 矢量图（可放进论文或用 Illustrator、Inkscape 编辑）": "Download as SVG vector graphics (for papers, or edit in Illustrator/Inkscape)", "下载 SVG": "Download SVG",
  "还没有数据集。可以在下面导入文件，或用“模拟”页的设置生成一份模拟数据。": "No datasets yet. Import a file below, or simulate one with the Simulation page settings.",
  "模拟": "Simulated", "导入": "Imported", "名称": "Name", "来源": "Source", "列数": "Columns", "预览": "Preview", "删除": "Delete", "导出 CSV": "Export CSV",
  "列概况": "Column summary", "列": "Column", "类型": "Type", "有效值": "Valid", "数值": "Numeric", "文字": "Text",
  "正在生成……": "Generating…", "正在读取文件……": "Reading file…", "正在导入……": "Importing…",
  "数值模拟": "Simulation", "生成一条带故障的模拟序列，看各控制图何时报警。": "Simulate a series with a fault and see when each chart alarms.",
  "把各图校准到同一 ARL₀，比较不同偏移下的 ARL₁。": "Calibrate charts to the same ARL₀ and compare ARL₁ across shifts.",
  "生成模拟数据集": "Simulated dataset", "按设定的过程和故障生成数据，供分析页使用。": "Generate data from a process and fault for the analysis pages.",
  "数据处理": "Data handling", "导入 CSV / Excel": "Import CSV / Excel", "自动识别分隔符和编码，支持 .xlsx 多工作表。": "Detects delimiter and encoding; supports multi-sheet .xlsx.",
  "数据整理": "Tidy data", "选列、删缺失、宽表转长表、加子组列。": "Select columns, drop missing, wide to long, add subgroups.",
  "描述与检验": "Description & tests", "正态性检验": "Normality test", "Shapiro-Wilk、Anderson-Darling、偏度峰度和概率图。": "Shapiro-Wilk, Anderson-Darling, skewness, kurtosis, probability plot.",
  "t 检验、比例、方差、方差分析和非参数检验共 12 种。": "12 tests: t, proportion, variance, ANOVA and nonparametric.",
  "质量控制": "Quality control", "过程能力分析": "Capability analysis", "Cp、Cpk、Pp、Ppk、Cpm、PPM，可做 Box-Cox 变换。": "Cp, Cpk, Pp, Ppk, Cpm, PPM, with optional Box-Cox.",
  "控制图库": "Chart library", "EWMA、CUSUM、MEWMA、MCUSUM、T²、PCA、机器学习等，参数可调。": "EWMA, CUSUM, MEWMA, MCUSUM, T², PCA, machine learning; tunable parameters.",
  "经典质量控制图": "Classic control charts", "I-MR、Xbar-R、Xbar-S、P、NP、U、C、Laney、Z-MR，带判异规则。": "I-MR, Xbar-R, Xbar-S, P, NP, U, C, Laney, Z-MR, with run rules.",
  "研究对比": "Research comparison", "多图对比与故障定位": "Multi-chart comparison & fault localization",
  "一张表一张图：ARL₀、ARL₁、检出率、延迟、误报和定位。": "One table, one figure: ARL₀, ARL₁, detection, delay, false alarms, localization.",
  "预测模型": "Forecasting models", "回归、ARIMA、指数平滑、灰色 GM(1,1)，残差控制图。": "Regression, ARIMA, exponential smoothing, grey GM(1,1), residual charts.",
  "优化设计控制图": "Optimal chart design", "遗传算法、粒子群、模拟退火选 λ、k、h；经济设计。": "GA, PSO and simulated annealing for λ, k, h; economic design.",
  "多元与测量系统": "Multivariate & gauge studies", "T² 分析、量具 R&R、方差分析。": "T² analysis, gauge R&R, ANOVA.",
  "AI 与报告": "AI & reports", "用你自己的密钥，让 AI 调用控制台功能并核对数字。": "With your own key, the AI calls console functions; you check the numbers.",
  "一键报告与项目复现": "One-click reports & reproducibility", "导出 Word / PDF，保存数据、参数和随机种子。": "Export Word/PDF; save data, parameters and seeds.",
  "流程图与技术路线图": "Flowcharts & roadmaps", "方法流程图、技术路线图、工程背景示意图模板。": "Templates for method flowcharts, technical roadmaps and process schematics.",
  "SPC 研习台": "SPC workbench", "原来的科研工作台：研究计划、文献、实验记录。": "The original research workbench: plans, literature, experiment log.",
  "正在打开科研工作台……": "Opening the research workbench…", "常用（单变量）": "Common (univariate)", "控制图库 · 单变量": "Library · univariate",
  "控制图库 · 多元": "Library · multivariate", "控制图库 · 机器学习": "Library · machine learning", "稳态限": "Steady-state limits", "时变限": "Time-varying limits",
  "残差图": "Residual chart", "针对：": "Targets: ", "正在校准控制限并生成数据……": "Calibrating limits and simulating…", "模拟数据": "Simulated data",
  "控制图": "Chart", "控制限 h": "Limit h", "第一次报警": "First alarm", "报警点数": "Alarms", "检测延迟": "Detection delay", "无报警": "No alarm",
  "故障前误报": "False alarm before fault", "汇总": "Summary",
  "红色虚线是控制限，红点是超出控制限的点，橙色底色是故障段。统计量已按在控标准差标准化，所以不同控制图的纵轴不能直接比较。":
    "The red dashed line is the control limit, red dots are points beyond it, and the orange band is the fault segment. Statistics are standardized by the in-control SD, so vertical scales differ between charts.",
  "正在生成数据集……": "Creating dataset…", "偏移量请用逗号分隔的数字": "Enter shift sizes as comma-separated numbers", "正在校准、验证并评价，请稍候……": "Calibrating, validating and evaluating…",
  "验证 ARL₀": "Validated ARL₀", "状态": "Status", "精度不足": "Imprecise", "偏离目标": "Off target",
  "粗体为该偏移下最快的方法。± 后是蒙特卡洛标准误。ARL₀ 状态是独立验证的结果：达标说明控制限校准可信。":
    "Bold marks the fastest method at each shift. ± is the Monte Carlo standard error. ARL₀ status comes from independent validation: “Meets criteria” means the calibration is reliable.",
  "无法连接本地服务，请确认终端窗口里的控制台仍在运行。": "Cannot reach the local service; make sure the console is still running in the terminal window.",
  "示例（模拟）：轴径，25 组 × 5 件": "Sample (simulated): shaft diameter, 25 × 5",
  "示例（模拟）：均值偏移 1σ，从第 101 点开始": "Sample (simulated): 1σ mean shift from point 101",
  "示例（NIST 实测）：光刻线宽": "Sample (NIST): lithography line width", "示例（NIST 实测）：晶圆缺陷数": "Sample (NIST): wafer defect counts",
  "示例（NIST 实测）：标准电阻漂移": "Sample (NIST): standard resistor drift",
  "用模拟比较 EWMA（λ=0.1）、CUSUM（k=0.5）和 Shewhart 在 0.5、1、2 倍标准差均值偏移下的 ARL，并解释结果":
    "Use simulation to compare the ARL of EWMA (λ=0.1), CUSUM (k=0.5) and Shewhart for mean shifts of 0.5, 1 and 2 SD, and explain the results",
  "看看现在有哪些数据集，挑一个数值列做正态性检验，并告诉我能否直接算过程能力":
    "Look at the current datasets, run a normality test on a numeric column, and tell me whether capability can be computed directly",
  "如果过程有自相关（AR(1)，φ=0.5），普通 EWMA 会出什么问题？请先用模拟验证再解释":
    "If the process is autocorrelated (AR(1), φ=0.5), what goes wrong with a plain EWMA? Check by simulation first, then explain",
  "我想研究可解释的多元控制图，帮我设计一组对比实验，并说明每一步可以用控制台的哪个功能完成":
    "I want to study interpretable multivariate control charts. Design a comparison experiment and say which console feature handles each step",
  "忘记密钥？本次输入的密钥和这台电脑上记住的密钥都会删除（环境变量里的不受影响）。":
    "Forget the key? Both the key entered in this run and the one remembered on this computer will be deleted (environment variables are unaffected).",
  "可在“数据”“控制图”“过程能力”“假设检验”页使用。": "Usable on the Data and Analysis pages.",
  // 质量控制图页
  "质量控制图": "Control charts",
  "用真实或模拟数据画经典控制图，自动套用判异规则，结果上方给出智能解读。": "Draw classic control charts from real or simulated data. Run rules are applied automatically, with a smart reading above the results.",
  "数据与控制图": "Data and chart",
  "I-MR 图（单值-移动极差）": "I-MR chart (individuals – moving range)",
  "MR 图（移动极差）": "MR chart (moving range)",
  "Z-MR 图（标准化单值，多品种短批次）": "Z-MR chart (standardized, short runs of many parts)",
  "Xbar-R 图（均值-极差）": "Xbar-R chart (mean – range)",
  "Xbar-S 图（均值-标准差）": "Xbar-S chart (mean – SD)",
  "P 图（不合格品率）": "P chart (proportion defective)",
  "NP 图（不合格品数）": "NP chart (number defective)",
  "U 图（单位缺陷数）": "U chart (defects per unit)",
  "C 图（缺陷数）": "C chart (defect count)",
  "Laney P′ 图（过度离散的不合格品率）": "Laney P′ chart (overdispersed proportions)",
  "Laney U′ 图（过度离散的单位缺陷数）": "Laney U′ chart (overdispersed rates)",
  "运行图（游程检验）": "Run chart (runs tests)",
  "帕累托图": "Pareto chart",
  "σ 的估计方法": "σ estimate",
  "默认（Xbar-R 用 R̄/d₂，Xbar-S 用 S̄/c₄）": "Default (R̄/d₂ for Xbar-R, S̄/c₄ for Xbar-S)",
  "平均极差 R̄ / d₂": "Average range R̄ / d₂",
  "平均标准差 S̄ / c₄": "Average SD S̄ / c₄",
  "合并标准差 Sp / c₄": "Pooled SD Sp / c₄",
  "品种（零件）列": "Part column",
  "各品种的 σ": "σ per part",
  "每个品种各自估计": "Estimate for each part",
  "所有品种共用一个 σ": "One pooled σ for all parts",
  "每次相同，直接填写": "Same each time, type it",
  "每次不同，选一列": "Varies, pick a column",
  "样本量（每次）": "Sample size (each time)",
  "样本量列": "Sample size column",
  "频数列（可不选：每行算 1 次）": "Count column (optional: each row counts once)",
  "累计超过多少后合并为“其他”": "Group into “Other” after cumulative",
  "不合并": "Don't group",
  "判异规则": "Run rules",
  "只用规则 1（超出控制限）": "Rule 1 only (beyond limits)",
  "西方电气 4 条（规则 1、2、5、6）": "Western Electric 4 (rules 1, 2, 5, 6)",
  "Nelson 全部 8 条": "All 8 Nelson rules",
  "用前几个点估计控制限": "Estimate limits from the first points",
  "点的标签列（可不选）": "Point label column (optional)",
  "已知均值": "Known mean",
  "已知标准差": "Known SD",
  "已知的不合格品率或平均缺陷数": "Known proportion or mean defects",
  "画控制图": "Draw chart",
  "选择数据集和控制图后点“画控制图”。": "Pick a dataset and a chart, then click “Draw chart”.",
  "空着则用全部": "Blank = use all",
  "I-MR 图：每次只测一个值时用（如每批一个化验结果）。上图看单值，下图看相邻两点的差（移动极差）。": "I-MR: use when one value is measured each time (e.g. one lab result per batch). The top chart shows the values; the bottom shows the difference between neighbouring points (moving range).",
  "MR 图：只看相邻两点的差，用来监控短期波动。": "MR: only the difference between neighbouring points, to monitor short-term variation.",
  "Z-MR 图：多个品种、每种批量很小时，把每个品种按自己的均值和 σ 标准化后画在同一张图上。": "Z-MR: for many parts with short runs. Each part is standardized by its own mean and σ and plotted on one chart.",
  "Xbar-R 图：每次抽一个小样本（子组，通常 4–5 件）。上图看子组均值，下图看子组极差。子组大于 10 时建议用 Xbar-S。": "Xbar-R: a small sample (subgroup, usually 4–5 items) each time. The top chart shows subgroup means, the bottom subgroup ranges. Use Xbar-S for subgroups larger than 10.",
  "Xbar-S 图：子组较大（大于 10）或大小不等时用，下图看子组标准差。": "Xbar-S: for larger (over 10) or unequal subgroups; the bottom chart shows subgroup SDs.",
  "P 图：每次检查一批，记录不合格品个数；样本量可以不同。": "P: inspect a lot each time and record the number defective; sample sizes may differ.",
  "NP 图：每次检查的件数相同，直接画不合格品个数。": "NP: the same number inspected each time; plots the number defective.",
  "U 图：记录缺陷个数（一件可以有多个缺陷），每次检查的单位数可以不同。": "U: records defect counts (one item can have several defects); the number of units may differ.",
  "C 图：每次检查的范围相同（如每块板、每卷布），直接画缺陷个数。": "C: the same inspection area each time (e.g. per board, per roll); plots the defect count.",
  "Laney P′ 图：样本量很大时普通 P 图会误报很多（批间有额外波动），Laney 图按实际波动调整控制限。": "Laney P′: with very large samples a plain P chart gives many false alarms (extra lot-to-lot variation); Laney adjusts the limits to the actual variation.",
  "Laney U′ 图：缺陷数的批间波动比泊松分布大时使用。": "Laney U′: use when defect counts vary between lots more than a Poisson model allows.",
  "运行图：不要控制限，按时间顺序画数据和中位线，用游程检验看有没有聚集、混合、趋势、振荡。": "Run chart: no control limits. Data and median in time order, with runs tests for clustering, mixtures, trends and oscillation.",
  "帕累托图：把缺陷或问题按类别计数、从多到少排列，找出占大头的少数几类。": "Pareto: counts defects or problems by category, sorted largest first, to find the vital few.",
  "不合格品数列": "Defectives column",
  "缺陷数列": "Defects column",
  "类别列": "Category column",
  "检验单位数": "Units inspected",
  "监控阶段": "Phase II",
  "其他": "Other",
  "类别": "Category",
  "频数": "Count",
  "占比 %": "Share %",
  "累计 %": "Cumulative %",
  "运行图": "Run chart",
  "观测游程数": "Observed runs",
  "期望游程数": "Expected runs",
  "聚集（围绕中位数的游程太少）": "Clustering (too few runs about the median)",
  "混合（围绕中位数的游程太多）": "Mixtures (too many runs about the median)",
  "趋势（上下游程太少）": "Trends (too few up/down runs)",
  "振荡（上下游程太多）": "Oscillation (too many up/down runs)",
  "数据点": "Data",
  "中心线 CL": "Centre line CL",
  "控制限 UCL / LCL": "Control limits UCL / LCL",
  "触发规则的点（数字为规则号）": "Flagged points (number = rule)",
  "控制限随样本量变化（标 * 的数值是最后一个点的控制限）。": "Limits vary with sample size (values marked * are the last point's limits).",
  "中心线（均值）": "Centre line (mean)",
  "子组数": "Subgroups",
  "点数": "Points",
  "估计控制限所用的点": "Points used for limits",
  "一阶自相关": "Lag-1 autocorrelation",
  "离散比 σ_z（≈1 正常）": "Dispersion ratio σ_z (≈1 is normal)",
  "Laney 调整系数 σ_z": "Laney factor σ_z",
  "品种数": "Parts",
  "品种": "Part",
  "图": "Chart",
  "点": "Point",
  "规则": "Rules",
  "I-MR、Xbar-R、Xbar-S、P、NP、U、C、Laney、Z-MR，带 8 条判异规则。": "I-MR, Xbar-R, Xbar-S, P, NP, U, C, Laney, Z-MR, with the 8 run rules.",
  "运行图与帕累托图": "Run chart and Pareto",
  "游程检验看聚集、趋势、振荡；帕累托图找主要缺陷类别。": "Runs tests for clustering, trends and oscillation; Pareto to find the main defect categories.",
  "第 4 批之后": "after batch 4",
  "已知 σ": "known σ",
  // 多图对比页
  "多图对比": "Compare charts",
  "把几张控制图放在同一标准下比较：先校准到同一个 ARL₀，再比检出快慢、检出率、误报和故障定位。可以用蒙特卡洛模拟，也可以用标好故障的真实数据。": "Compare charts on equal terms: calibrate all to the same ARL₀, then compare detection speed, detection rate, false alarms and fault localization, by Monte Carlo or on real data with labeled faults.",
  "对比方式": "Comparison type",
  "蒙特卡洛模拟（用“模拟”页的过程、故障和控制图）": "Monte Carlo (process, fault and charts from the Simulation page)",
  "带故障标签的数据集": "Dataset with fault labels",
  "去“模拟”页修改过程、故障或控制图": "Change process, fault or charts on the Simulation page",
  "偏移量（逗号分隔）": "Shifts (comma-separated)",
  "检出窗口：故障后几个点内算检出": "Detection window: points after the fault that count as detected",
  "快速试算": "Quick trial",
  "故障定位用的路径数": "Paths for fault localization",
  "定位方法": "Localization method",
  "条件标准化（考虑变量相关）": "Conditional (accounts for correlation)",
  "只看各变量自己": "Marginal (each variable alone)",
  "监控的数值列（可多选）": "Numeric columns to monitor (multiple)",
  "故障标签列": "Fault label column",
  "代表“正常”的取值": "Value meaning “normal”",
  "第一阶段行数（估计参数用）": "Phase I rows (for estimation)",
  "控制限校准": "Limit calibration",
  "按目标 ARL₀ 蒙特卡洛校准": "Monte Carlo to the ARL₀ target",
  "取第一阶段的经验分位数": "Empirical quantile of phase I",
  "目标 ARL₀": "Target ARL₀",
  "故障变量列（可不选）": "Cause column (optional)",
  "开始对比": "Compare",
  "下载对比表 CSV": "Download table CSV",
  "蒙特卡洛对比：所有控制图先校准到同一个目标 ARL₀ 并独立验证，失控评价对所有图用同一批随机路径（成对设计），所以可以对每一对图做成对比较，判断差别是否显著。多元过程会另外模拟若干条路径，在每次报警后判断是哪个变量偏移，统计判对的比例。": "Monte Carlo comparison: all charts are calibrated to the same ARL₀ target and validated independently. Out-of-control runs use the same random paths for every chart (paired design), so each pair can be compared for a significant difference. For multivariate processes, extra paths are simulated and, after each alarm, the shifted variable is identified and the hit rate reported.",
  "选好对比方式后点“开始对比”。": "Choose a comparison type, then click “Compare”.",
  "数字标签可不填，0 为正常": "Optional for numeric labels; 0 = normal",
  "空着则到第一个故障为止": "Blank = up to the first fault",
  "（没有）": "(none)",
  "维": "-dim",
  "单变量": "univariate",
  "CED（对数刻度）": "CED (log scale)",
  "ARL₁（对数刻度）": "ARL₁ (log scale)",
  "各偏移量下的检测速度": "Detection speed by shift size",
  "在控性能": "In-control performance",
  "ARL₀ ± 误差": "ARL₀ ± error",
  "与目标之比": "Ratio to target",
  "与最优者之差（成对）": "Difference from best (paired)",
  "最优": "best",
  "（显著）": " (significant)",
  "（不显著）": " (not significant)",
  "故障定位": "Fault localization",
  "偏移": "Shift",
  "报警次数": "Alarms",
  "定位准确率": "Localization accuracy",
  "故障段": "Fault segment",
  "第一阶段结束": "End of phase I",
  "报警点": "Alarm",
  "每次报警后控制图重新开始（相当于排查后重新启动监控），每段故障结束后也重新开始，所以正常段的每点误报率可以和 1/ARL₀ 比较。": "The chart restarts after every alarm (as if monitoring resumed after investigation) and after each fault segment, so the per-point false-alarm rate on normal data can be compared with 1/ARL₀.",
  "检出段数": "Segments detected",
  "平均延迟": "Mean delay",
  "中位延迟": "Median delay",
  "故障点报警率": "Alarm rate on fault points",
  "误报次数": "False alarms",
  "正常点误报率": "False-alarm rate",
  "实际 ARL₀": "Actual ARL₀",
  "无误报": "no false alarms",
  "未核对": "not checked",
  "每段故障的检测延迟": "Detection delay for each fault segment",
  "故障段（行）": "Fault segment (rows)",
  "长度": "Length",
  "漏检": "missed",
  "正在校准、验证并评价各控制图，请稍候……": "Calibrating, validating and evaluating the charts…",
  "正在估计参数、校准控制限并评价……": "Estimating parameters, calibrating limits and evaluating…",
  "一张表一张图：ARL₀、ARL₁、检出率、延迟、误报和定位；模拟或带标签的真实数据。": "One table, one figure: ARL₀, ARL₁, detection rate, delay, false alarms and localization; simulated or labeled real data.",
};

const I18N_RULES = [
  [/^前 (\d+) 点内误报概率$/, m => `False alarm within first ${m[1]} points`],
  [/^(\d+) 点内检出率$/, m => `Detected within ${m[1]} points`],
  [/^判为 x(\d+)$/, m => `Picked x${m[1]}`],
  [/^★ (.+)$/, m => `★ ${m[1]}`],
  [/^参与对比的控制图：(.*)；过程：(.+)，故障类型：(.+)，目标 ARL₀ = (.+)。$/, m => `Charts compared: ${m[1].replace(/、/g, ", ")}; process: ${m[2].replace(" 维", "-dim").replace("单变量", "univariate")}, fault: ${tr(m[3])}, target ARL₀ = ${m[4]}.`],
  [/^参与对比的控制图（来自“模拟”页）：(.*)。多列数据请在“模拟”页把变量个数设为所选列数，并选多元控制图。$/, m => `Charts compared (from the Simulation page): ${m[1].replace(/、/g, ", ")}. For several columns, set the number of variables on the Simulation page to the number of columns and pick multivariate charts.`],
  [/^过程 (.+) · 故障 (\S+)(?: · 故障从第 (\d+) 个点开始（表中为条件检测延迟 CED）)? · 目标 ARL₀ = (.+) · 种子 (\d+) · 每个偏移 (\d+) 次$/, m => `Process ${m[1]} · fault ${m[2]}${m[3] ? ` · fault starts at point ${m[3]} (table shows CED)` : ""} · target ARL₀ = ${m[4]} · seed ${m[5]} · ${m[6]} runs per shift`],
  [/^真实偏移变量：(.+)；每个偏移模拟 (\d+) 条路径，取故障后第一次报警，用报警前各变量的 EWMA（λ=0.2）判断。(所有变量都偏移，准确率没有参考价值。)?$/, m => `Truly shifted: ${m[1].replace(/、/g, ", ")}; ${m[2]} paths per shift, using each variable's EWMA (λ=0.2) before the first alarm after the fault.${m[3] ? " All variables shift, so accuracy is not informative." : ""}`],
  [/^数据集“(.+)”· 列 (.+) · 标签列 (.+) · 第一阶段 (\d+) 行 · 评价用 (\d+) 个正常点、(\d+) 个故障点（(\d+) 段）$/, m => `Dataset “${m[1]}” · columns ${m[2].replace(/、/g, ", ")} · label ${m[3]} · phase I ${m[4]} rows · evaluated on ${m[5]} normal and ${m[6]} fault points (${m[7]} segments)`],
  [/^(.+)（(\d+) 段）$/, m => `${m[1]} (${m[2]} segments)`],
  [/^中心线 (.+)$/, m => `Centre line ${m[1]}`],
  [/^前 (\d+) 个$/, m => `first ${m[1]}`],
  [/^触发判异规则的点（(\d+)）$/, m => `Points flagged by run rules (${m[1]})`],
  [/^只列出前 60 个，共 (\d+) 个。$/, m => `Only the first 60 of ${m[1]} are listed.`],
  [/^([\d.]+)% 置信区间$/, m => `${m[1]}% confidence interval`],
  [/^([\d.]+)% 置信界$/, m => `${m[1]}% confidence bound`],
  [/^(变换后)?数据的 Anderson-Darling 正态性检验 p = (.+)。$/, m => `Anderson-Darling normality test on the ${m[1] ? "transformed " : ""}data: p = ${m[2]}.`],
  [/^p = (.+) (≥|<) (.+)：没有足够证据拒绝原假设。$/, m => `p = ${m[1]} ${m[2]} ${m[3]}: not enough evidence to reject the null hypothesis.`],
  [/^取整后为 (.+)，本次使用 λ = (.+)。$/, m => `Rounded: ${m[1]}; λ = ${m[2]} used here.`],
  [/^有缺失值：(.+)$/, m => "Missing values: " + m[1].replace(/ 缺 (\d+) 个/g, ": $1").replace(/、/g, ", ")],
  [/^已生成“(.+)”：(.+)。$/, m => `Created “${tr(m[1])}”: ${m[2]}.`],
  [/^，(\d+) 个子组$/, m => `, ${m[1]} subgroups`],
  [/^Ppk 的 ([\d.]+)% 置信区间 (.+)$/, m => `${m[1]}% confidence interval for Ppk ${m[2]}`],
  [/^即将加入 · 第 (\d+) 批$/, m => `Coming · batch ${m[1]}`],
  [/^即将加入 · 第 4 批之后$/, () => "Coming · after batch 4"],
  [/^第 (\d+) 批$/, m => `Batch ${m[1]}`],
  [/^(\d+) 种$/, m => `${m[1]} methods`],
  [/^模拟数据 x(\d+)$/, m => `Simulated data x${m[1]}`],
  [/^(.+)（(\d+) 行）$/, m => `${tr(m[1])} (${m[2]} rows)`],
  [/^前 (\d+) 行$/, m => `First ${m[1]} rows`],
  [/^服务器返回 (\d+)$/, m => `Server returned ${m[1]}`],
  [/^正态性：(.+)$/, m => `Normality: ${m[1]}`],
  [/^共 (\d+) 个变量，这里只画前 (\d+) 个；CSV 里有全部变量。$/, m => `${m[1]} variables; only the first ${m[2]} are plotted. The CSV has all of them.`],
  [/^已生成“(.+)”。$/, m => `Created “${tr(m[1])}”.`],
  [/^已存为数据集“(.+)”（(\d+) 行），.*$/, m => `Saved as dataset “${tr(m[1])}” (${m[2]} rows).`],
  [/^已导入“(.+)”：(\d+) 行，(\d+) 列，其中数值列 (\d+) 个。$/, m => `Imported “${m[1]}”: ${m[2]} rows, ${m[3]} columns, ${m[4]} numeric.`],
  [/^调用了 (\d+) 次控制台功能(?:（其中 (\d+) 次出错）)?$/, m => `Called console functions ${m[1]} times` + (m[2] ? ` (${m[2]} errors)` : "")],
  [/^过程 (.+) · 故障 (.+?)( · 橙色虚线为故障起点 τ=(\d+))?$/, m => `Process ${m[1]} · fault ${m[2]}` + (m[4] ? ` · fault starts at τ=${m[4]} (orange)` : "")],
  [/^用时 ([\d.]+) 秒 · 过程 (.+?) · 故障 (\S+)(?:，τ=(\d+)（表中为条件检测延迟 CED）)? · 协议哈希 (\w+)$/,
    m => `${m[1]} s · process ${m[2]} · fault ${m[3]}` + (m[4] ? `, τ=${m[4]} (table shows conditional expected delay CED)` : "") + ` · protocol hash ${m[5]}`],
  [/^工作表共 (\d+) 行，下面是开头几行.*$/, m => `The sheet has ${m[1]} rows; the first rows are shown below (numeric columns are detected on import).`],
  [/^记住时保存到 (.+)（不在项目文件夹里，不会进入代码仓库）。$/, m => `When remembered, saved to ${m[1]} (outside the project folder, never committed).`],
];

function tr(text) {
  if (LANG !== "en" || !text) return text;
  const key = text.trim();
  if (!/[一-鿿]/.test(key)) return text;
  if (I18N_DICT[key] !== undefined) return text.replace(key, I18N_DICT[key]);
  for (const [re, fn] of I18N_RULES) { const m = key.match(re); if (m) return text.replace(key, fn(m)); }
  return text;
}

const I18N_ORIG = new WeakMap();      // 文字节点 → 中文原文
const I18N_SKIP = "script,style,textarea,[data-noi18n],.bubble,.aitext";
let i18nBusy = false;

function i18nNode(node) {
  if (node.nodeType === 3) {
    const p = node.parentElement;
    if (!p || p.closest(I18N_SKIP)) return;
    let orig = I18N_ORIG.get(node);
    if (orig === undefined || (node.nodeValue !== orig && node.nodeValue !== tr(orig))) { orig = node.nodeValue; I18N_ORIG.set(node, orig); }
    const want = LANG === "en" ? tr(orig) : orig;
    if (node.nodeValue !== want) node.nodeValue = want;
  } else if (node.nodeType === 1) {
    if (node.matches(I18N_SKIP)) return;
    for (const a of ["placeholder", "title"]) {
      if (!node.hasAttribute(a)) continue;
      const k = "data-zh-" + a;
      if (!node.hasAttribute(k)) node.setAttribute(k, node.getAttribute(a));
      const orig = node.getAttribute(k);
      node.setAttribute(a, LANG === "en" ? tr(orig) : orig);
    }
    node.childNodes.forEach(i18nNode);
  }
}
function i18nApply(root = document.body) {
  i18nBusy = true;
  try { i18nNode(root); } finally { i18nBusy = false; }
  document.documentElement.lang = LANG === "en" ? "en" : "zh-CN";
  document.title = LANG === "en" ? "SPC Research Console" : "SPC 科研控制台";
  const b = document.getElementById("langBtn"); if (b) { const t = b.firstChild; I18N_ORIG.set(t, LANG === "en" ? "中文" : "English"); t.nodeValue = LANG === "en" ? "中文" : "English"; }
}
function setLang(l) {
  LANG = l === "en" ? "en" : "zh";
  try { localStorage.setItem("spc-lang", LANG); } catch (e) { /* 浏览器不允许存储时只在本页生效 */ }
  document.dispatchEvent(new CustomEvent("langchange"));
  i18nApply();
}
new MutationObserver(muts => {
  if (i18nBusy || LANG !== "en") return;
  i18nBusy = true;
  try {
    for (const m of muts) {
      if (m.type === "characterData") i18nNode(m.target);
      else if (m.type === "attributes") { const k = "data-zh-" + m.attributeName; if (m.target.getAttribute(m.attributeName) !== tr(m.target.getAttribute(k) || "")) { m.target.removeAttribute(k); i18nNode(m.target); } }
      else m.addedNodes.forEach(i18nNode);
    }
  } finally { i18nBusy = false; }
}).observe(document.documentElement, { childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ["placeholder", "title"] });
document.addEventListener("DOMContentLoaded", () => {
  const b = document.getElementById("langBtn");
  if (b) b.onclick = () => setLang(LANG === "en" ? "zh" : "en");
  i18nApply();
});
