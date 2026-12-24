# 第 3 组真实浏览器验收：发现的软件问题

范围：仿真实验 › ARL 实验（模拟与 ARL、ARL₀ 校准与偏移扫描、多图对比与故障定位）；案例应用 › 分析、多元与测量、预测、可解释报警、真实数据集。
在 GitHub Actions 的真实 Chrome 里跑（旧界面），结果分支 `claude/e2e-results-acceptance-g3`；截图名对应结果分支 `screenshots/` 里的文件。
这里只列软件本身的问题；脚本自己的定位问题已经改掉，不在此列。每条都在最后一次运行里重现过（运行编号见 /mnt/project-files/spc-console/验收/页面结果-g3.md）。
没有改任何软件代码。

| 编号 | 页面 | 严重程度 |
|---|---|---|
| g3-01 | 多元与测量 | 中：页面脚本报错 |
| g3-02 | 多元与测量 | 中：默认列选错 |
| g3-03 | 多图对比 | 中：默认值不对 |
| g3-04 | 模拟与 ARL（估计参数） | 中：说法和数字对不上 |
| g3-05 | 真实数据集 | 中：结果一出来就收起 |
| g3-06 | 模拟与 ARL | 低 |
| g3-07 | 模拟与 ARL、偏移扫描 | 低 |
| g3-08 | 模拟与 ARL | 低 |
| g3-09 | 偏移扫描 | 低 |
| g3-10 | 模拟与 ARL | 低（读屏 / 无障碍） |
| g3-11 | 全部 8 页（全局部件） | 中：英文界面 |
| g3-12 | 各页英文界面的其他残留 | 中：英文界面 |

---

### g3-01 多元与测量：切换分析类型时页面脚本报错（TypeError）
- 步骤：多元与测量页，数据集选一份不是“示例”的数据（例如自己导入的量具数据），分析类型下拉从“量具 R&R（交叉）”改成“量具 R&R（嵌套）”，或改成属性一致性 / 线性与偏倚 / 类型 1。
- 应有：只切换表单，没有脚本报错。
- 实际：浏览器抛出未捕获异常（用例 test_g3_msa_gage、test_g3_msa_attr_linearity_type1_glm 都抓到）。
- 控制台原文：`TypeError: Cannot read properties of undefined (reading 'test') at /static/msa.js:504:39 at Array.find at HTMLSelectElement.<anonymous> (msa.js:504:24)`
- 截图：test_g3_msa_gage--02-嵌套RR.png
- 根因：`msa.js: msaInit()` 里 msaKind 的 change 处理：`const want = { hotelling: /三变量/, pca: /三变量/, gauge: /量具/, glm: /收率/ }[kind]` 对嵌套 R&R、属性一致性、线性、类型 1 是 undefined，接着 `DATASETS.find(x => want.test(x.name))` 就报错。只要当前数据集不是 `meta.sample === false`（导入数据多数如此）就会走到这一行。
- 同类：其他页的“换类型时顺手换示例数据”的写法没逐一查；预测、报警页没抓到同样的报错。

### g3-02 多元与测量 › 线性与偏倚：默认把“测量值”当成参考值列，测量值列留空（H252 仍在）
- 步骤：导入列为“零件、参考值、测量值”的数据（参考值只有 2、4、6、8、10 五个值，每个重复 12 次），分析类型选“量具线性与偏倚”。
- 应有：测量值列 = 测量值，参考值列 = 参考值。
- 实际：测量值列是空（“请选择一列”），参考值列默认选了“测量值”。
- 截图：test_g3_msa_attr_linearity_type1_glm--01-属性一致性.png 之后那一步（运行记录里 F0785）。
- 根因：`msa.js: msaPick()` 里 `msaGuess("msaLref", ds, { prefer: /ref|参考|…/, roles: MEAS })` 只从“测量 / 计数”角色里挑；“参考值”只有 5 个不同值，被列角色判成了分组 / 编号列，于是参考值框只能选到“测量值”，测量值框随后没有可选的列。
- 同类：量具 R&R（交叉）、属性一致性、类型 1、方差分析这次的默认列都对；多元 T² 默认不选序号列也对。

### g3-03 多图对比（带故障标签）：选好数据集、自动选了两列监控列后，目标 ARL₀ 仍是 370（H181 的一部分）
- 步骤：对比方式选“带故障标签的数据集”，数据集选“时间、x1、x2、fault”的导入数据；页面自动把监控列选成 x1、x2。
- 应有：两列（多元）时目标 ARL₀ 自动为 200（页面说明和 F0702 都这么写）。
- 实际：仍是 370；只有用户手动改一下监控列（触发 change）才会换成 200。
- 截图：test_g3_cmp_labeled（运行记录 F0702）。
- 根因：`cmp.js`：`$("cmpCols").addEventListener("change", …)` 只在用户改列时更新目标；选数据集时程序自动选列不发 change 事件，所以不更新。
- 同类：可解释报警页（alSyncArl0）选数据集时会更新，这次测到 3 列时是 200、1 列时是 370，正确。

### g3-04 模拟与 ARL（估计参数，AARL 调整限）：备注说表里的 AARL₀“按构造等于目标”，表里却是 302.6（H137 / H145）
- 步骤：参数选“估计参数”，Shewhart，m = 50，σ 用 sd，控制限方法“AARL 调整”，精度标准，运行。
- 应有：说明和表里的数字一致。
- 实际：表里 AARL₀ = 302.6 ± 22.3（这是 200 份评价样本上的值），备注却写“表中的在控 AARL₀ 是求控制限所用样本上的值，按构造等于目标；请以独立验证值为准”。实际上调整限用的是另外 20 000 份样本，表里的数既不是“求控制限所用样本上的值”，也不等于 370。独立验证 372.3 ± 3.9 是对的。
- 截图：test_g3_sim_estimated_and_phase1--01-估计参数.png
- 根因：`engine/estimated.py:631` 这句备注是旧口径（调整限和评价用同一批样本时）留下的；第 679 行注释已写明改成另用 FIT_REPS 份样本求限，备注没跟着改。sim.js:361 的注释也是旧说法。

### g3-05 真实数据集：点“用这个数据做案例分析”后，“案例分析：…”概要面板是收起的
- 步骤：真实数据集页，热流计（NIST）卡片点“用这个数据做案例分析”。
- 应有：概要（用了哪列、第一阶段多少点、哪种控制图、诊断、改设置重新分析）直接显示。
- 实际：只露出标题“案例分析：内置：热流计校准系数（NIST 实测）”，内容全部收起，要点标题旁的箭头才看得到；“改设置重新分析”也在收起的面板里。
- 截图：test_g3_cases_builtin_and_rerun--02-热流计案例-刚出结果.png
- 根因（推测）：`common.js: makeCollapsible` 的“出结果后收起设置面板”把 #caseSummary 当成了设置面板（它里面有“改设置重新分析”表单）。需要产品上判断：结果概要不应跟着收起。
- 同类：第 4 组的论文初稿、绘图“写图”、文献知识库“知识卡片”面板一打开也是收起的（见 E2E-findings-g4.md）。

### g3-06 模拟与 ARL：“过程结构图示”折叠区单独打开时是空的
- 步骤：模拟页第 2 步，只点开“过程结构图示（相关热图 / 网络图、自相关、分布形状）”，“故障预览”保持收起。
- 应有：展开就画出过程结构图。
- 实际：8 秒内一直是空的；把“故障预览”也打开以后，过程结构图才出现。
- 截图：test_g3_sim_settings_and_path--01-单条路径.png
- 根因：`structviz.js: initSimPage()`：procOut（过程结构图示）没有自己的 toggle 处理，procBody 只在故障预览的 `draw()` 里顺带画；故障预览收起时 `run()` 直接返回。

### g3-07 模拟与 ARL、偏移扫描：状态栏露内部代码
- 步骤：运行蒙特卡洛；偏移扫描后看状态栏和“当前设置”行。
- 应有：用界面上的名字（独立同分布、均值偏移）。
- 实际：“用时 1.38 秒 · 过程 iid · 故障 mean_shift · 协议哈希 2644c5f2eb61”；扫描页“单变量 独立同分布 · 正态噪声 · 故障 mean_shift”、“用时 0.4 秒 · iid · 故障 mean_shift”。
- 截图：test_g3_sim_mc_known--02-蒙特卡洛-表.png、test_g3_sweep_english_en_--01-英文-扫描.png
- 根因：`sim.js:414` 拼状态栏时直接用 process / fault 的代码和 protocol_hash；sweep.js 的状态行同样。

### g3-08 模拟与 ARL：参数已知的结果没有提醒“实际中参数要估计”（H140 仍在）
- 步骤：参数已知，三张图，运行蒙特卡洛，看智能解读和备注。
- 应有：提醒实际中均值和标准差要估计，可改用“估计参数”。
- 实际：解读和备注里没有这层意思（全文没有“估计”二字）。
- 截图：test_g3_sim_mc_known--02-蒙特卡洛-表.png
- 根因：`studio/interpret/_basic.py` 已知参数 ARL 的规则里没有这条提醒。

### g3-09 偏移扫描：导出的 CSV 没有种子和 τ，LaTeX 表标题没写 τ、运行次数和种子（H162 仍在）
- 步骤：一键校准并扫描，下载 CSV、下载 LaTeX 表。
- 应有：CSV 有种子、τ（列或注释行）；LaTeX 标题写 ARL 口径、τ、运行次数、种子。
- 实际：CSV 表头只有 chart, h, calibration_method, calibration_arl0, calibration_se, target_arl0, delta, arl, se, sdrl, mrl, n, censored, arl_markov，没有注释行；LaTeX 标题只写“ARL profile under mean\_shift after calibrating every chart to ARL$_0$ = 370 (Monte Carlo bisection)…”。
- 截图：test_g3_sweep_calibrate_and_sweep--02-扫描结果.png；下载的文件在结果分支 downloads/。
- 根因：`studio/sweep.py: sweep_csv()`（546 行起）、`sweep_latex()`（600 行起，标题在 612 行）。

### g3-10 模拟与 ARL › 论文图面板：输入框没有和标签关联
- 步骤：按标签文字找“偏移量 δ（逗号分隔，空着用默认）”等输入框。
- 应有：label 有 for（或包住输入框），读屏软件能读出标签。
- 实际：sfDeltas、sfPrec、sfHeat、sfTune、sfRlDelta、sfTaus、sfDelayDelta 七个框都没有关联标签。
- 根因：`simfigs.js` 的 `field()` / `field2()`：`d.append(el("label", {}, label), input)`，label 没有 for。
- 同类：第 4 组的研究笔记本、文献知识库卡片表单也是这样（见 E2E-findings-g4.md）。

### g3-11 全局：英文界面里“一键导出本页全部图表和数据”“含 PDF”“放大”及它们的提示还是中文
- 步骤：切到 English，打开本组任何一页，算出结果。
- 应有：英文。
- 实际：每页都有“一键导出本页全部图表和数据”“含 PDF”，每张图上有“放大”，title 是“把这一页的每张图（SVG、PNG、PDF）、每张表（CSV）、计算设置和随机种子打包成一个 ZIP”“在全屏浮层里看大图（Esc 关闭）”。
- 截图：test_g3_forecast_english_en_--01-英文-预测.png、test_g3_msa_english_en_--01-英文-RR.png 等
- 根因：`exportall.js:178` 的 `xaT = s => tr(s)`，i18n.js 的词表里没有这几条（exportall.js:276、360）。
- 同类：第 4 组所有页一样。

### g3-12 英文界面里其他残留中文（按页）
- 模拟与 ARL：场景预设名（“独立正态 · 均值小偏移”等 12 个）、故障类型里新加的 12 种（二次漂移、指数漂移、周期波动……）、故障卡片的 title 和 aria-label“故障类型图示”、“最经典的对比：小偏移下 EWMA、CUSUM 比 Shewhart 快得多。”。截图 test_g3_sim_english_en_--01-英文-模拟页.png。
- 偏移扫描：页说明整段、“当前设置（与“模拟”页共用…）”、状态栏、图的 title（“Shewhart 单值/均值图 · SDRL … · 中位运行长度 …”）、解读里的图名“EWMA（λ=0.1）”、故障下拉同上。截图 test_g3_sweep_english_en_--01-英文-扫描.png。
- 多图对比：“参与对比的控制图（在上方…）”说明句、“CED ± 误差”表头、“（显著）/（不显著）”、口径说明整段。截图 test_g3_cmp_english_en_--01-英文-对比.png。
- 分析：过程能力标题“过程能力：diameter”、说明句“均值 …，n = …。组内标准差：平均移动极差 MR̄ / 1.128。Ppk 的 95% 置信区间…”、“卡方，ν = …”等。截图 test_g3_analysis_english_en_--0x-英文-*.png。
- 可解释报警：“各方法共同的在控 ARL0（T² 取 α = 1/ARL0；默认单变量 370、多变量 200）”标签；校准表“Markov chain (301 states)（相对误差约 0.012%）”半中半英。截图 test_g3_alarm_english_en_--01-英文-报警.png。
- 预测：英文界面置信水平填 1 时报错是中文“预测区间置信水平须在 0.5–0.999 之间”（服务器只回中文）。截图 test_g3_forecast_english_en_--01-英文-预测.png。
- 真实数据集：概要标题“Case study: 内置：热流计校准系数（NIST 实测）”里的数据集名没有英文版（卡片上有 name_en）；导入数据卡片上的“编码 utf-8，分隔符：逗号”。截图 test_g3_cases_english_en_--01-英文-真实数据.png。
- 根因：分别在 sim.js / simfigs.js 的预设和故障目录（/api/faults 只给 name_zh、desc_zh）、sweep.js、cmp.js、analysis.js、alarm.js 的标签、i18n.js 缺词条；服务器端报错（stats/forecast 的 level 校验）只有中文；cases.js `csShow()` 用 `p.dataset_name` 不用 name_en。

---

## 这次重测为“已修”的历史问题（真实界面里看过）
H125–H181 里本组页面的大部分条目，以及 H182–H190、H242–H267 中能在界面上测的条目，逐条结果见 验收行-g3.json（“通过”的写了步骤和实际看到的内容）。

## 没测的（原因写在 页面结果-g3.md）
- 下载到我的电脑（公开数据集目录）：会从外网官方源真下载文件，CI 里不做。
- H191（SKAB 实验数字）、H192（论文写法）、H261（报警页校准口径要靠模拟判断）：不是界面功能。
- 功能清单里本轮没写到用例的行：逐行列在 页面结果-g3.md。
