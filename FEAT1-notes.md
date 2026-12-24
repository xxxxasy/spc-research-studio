# FEAT1-notes：SKAB 案例重做时发现的界面缺口

分支 `claude/acceptance-feat1`，起点 6769a28，先合入 `origin/claude/acceptance-fix1`。
依据：`/mnt/project-files/spc-console/论文证据/案例界面重做/缺口与问题.md`（逐条复核过源码，缺口描述属实）。
这是新功能：合并 main 要用户点头；之后要并进界面线程的 `claude/ui-plates`。

## 和别的分支的约定

- 没改任何样式文件（*.css）。新控件都用页面里已有的写法：`<label for>` + 输入框、`.row` 两三列、`<label class="check">` 勾选框、
  可选部分用 `<details class="help"><summary>`，结果用 `table()`、`el()`、`chartName()`、`zhEn()`。
- 新前端代码大部分放在新文件 `static/cmpopts.js`（在 `cmp.js` 之后加载），`cmp.js` 里只加了 6 处一行的钩子
  （`cmpOptsSync`、`cmpLabeledOpts`、`cmpCausalRequest`、`cmpFalseAlarmSplit`、`cmpRenderBatch`、`cmpBatchCsv`）和 CSV 的 4 列，
  方便并进 `claude/ui-plates`（那边重写了 `renderSim` 和运行按钮，`renderLabeled`、`cmpRequest` 没动）。
- 修复工程师 fix2 负责的 cmp.js 目标 ARL₀ 自动更新、数字读取函数、resultstate.js、importer.py：**都没碰**。
- `tests_e2e/SELECT.txt`（`-k feat1`）只为本分支的 e2e 运行；**并进别的分支前要删掉**，不然那边的 e2e 只跑 feat1 的用例。

## 逐项

| 缺口 | 做了什么 | 改的文件 | 验证 |
|---|---|---|---|
| G1 一阶差分 | 数据页“整理当前数据集”加“所选列做一阶差分”：可选分组列（组可以不连续，按原行序在组内差分）、可保留原列（差分放新列 `列名_diff`）。每组第一行删去；提示和新数据集元信息 `op_note` 写明删了几行（例如“2 组各删去本组的第一行，共删去 2 行”）；中英文提示 | `studio/api.py` `_diff_columns`、`data_transform`；`static/data.js`、`index.html` | `test_feat1.DiffTests`（不分组、分组且不连续、缺失值、保留原列、各种报错、AI 工具）；e2e `test_feat1_diff`（中、英） |
| G2 慢漂移补偿 | 带标签对比加“慢漂移补偿（可选）”折叠区：要补偿的列、时间常数、保护期、截断，参数和接口 `drift` 一致；结果说明（`calibration_note`）原来就写；解读“检查”里新加一行写明用了哪几列、参数多少 | `index.html`、`static/cmpopts.js`；`interpret/_comparison.py` `_labeled_extra_checks` | `DriftInterpretationTests`；e2e `test_reference_calibration_block_drift_restart` |
| G4 样本外参考数据校准 | 新校准方式 `calibration = "reference"`：选一份或多份参考数据（别的试验的无故障记录，或本数据再填行范围），可填行范围，“只用标为正常的行”，标准化用各份自己的均值和协方差（工况不同的试验）或本数据第一阶段的；按缺失 / 故障行切成连续段，平稳自助法的块只在段内接着取。机器学习图用本数据第一阶段训练、按参考数据上的异常分校准。选本数据却不填行范围会报错（不能自己校准自己）；参考行和评价行重叠时写进注意事项 | `studio/compare.py` `_reference_library`、`_parse_ranges`、`_Draw`（段）、`labeled`、`_calib_note`；前端同上 | `ReferenceCalibrationTests`（T² 限对 χ²₂ 分位数 −2 ln(1/200)、标签过滤、行范围、重叠、报错、块不跨段）；e2e：Shewhart 的 h 落在参考数据 \|z\| 的上分位数区间（独立计算） |
| G5 块长 | “重抽样平均块长”框（第一阶段重抽样和样本外参考数据两种校准都可用），说明和解读写块长 | 同上 | `test_block_length_used_and_reported`；e2e 同上 |
| G10 误报分故障前后 | 每张图另给：第一段故障之前的正常点（第一阶段之后）误报次数 / 点数 / 比例 / Wilson 区间，第一段故障之后的同样四项；结果里新加一张表，解读“主要发现”分开写，故障后明显多时加注意事项；第一阶段一直到第一段故障时提示把第一阶段设小；CSV 加 4 列 | `compare.py` `labeled`；`interpret/_comparison.py` `_labeled_false_alarm_split`；`cmpopts.js` `cmpFalseAlarmSplit`；`cmp.js` CSV | `FalseAlarmSplitTests`（构造数据：故障前 2/200、故障后 3/150 是确定的）；e2e 同一构造（中、英） |
| 超过 8 张图 | “4. 控制图”里图数一超过 8，马上在列表下面出现红色提示（多几张、怎么办）；删回 8 张提示消失。用 MutationObserver 看 `#charts`，所以“送到模拟页比较”、方法设计页加进来的图也会提示 | `cmpopts.js` `chartLimitHint` | `ChartLimitHintTests`（上限常量 = 后端 `LIMITS["charts"]`）；e2e（中、英） |
| 6 因果模型当过程 | 多图对比 → 蒙特卡洛 → “模拟用的过程”可选“因果数据设计的因果模型”：模型来自因果数据集页正在编辑的模型、模板或因果数据集的元信息；选监控变量、根因变量、故障类型（与因果数据设计相同的 5 种）、过程故障 / 传感器故障、τ、漂移周期；偏移量、精度、窗口、定位沿用原控件。后端：2 万个在控模拟点估计均值和协方差，白化后交给控制图；每张图按目标 ARL₀ 用在控结构方程路径校准（与带标签对比同一套 `_calibrate_draws`），新随机数独立验证；每个 δ 所有图用同一批路径（成对比较）；多元时评价定位（判到根因才算对）；解读写明过程、故障加在哪、δ 的单位 | 新文件 `engine/causal_batch.py`（多条路径并行逐期推进的结构方程，滞后项从各路径的历史取）、`studio/causal_sim.py`；`engine/causal.py` 两行（向量模式里允许滞后项，由并行推进提供历史；原来的静态求值不受影响）；`compare.py` `compare_api` 分流；`cmpopts.js`、`index.html` | `SemBatchTests`（在控协方差 = (I−B)⁻¹(I−B)⁻ᵀ、动态 AR 方差 1/(1−φ²)、故障项按定义、传感器故障不传播）；`CausalProcessCompareTests`（T² 的 h 对 χ²₃ 分位数；ARL₁ 对非中心 χ²：过程故障 λ = δ²，传感器故障 λ = 1.25δ²；根因没被监控；动态非线性模型；报错）；e2e：链式模板 4 个变量，T² 的 h 对 χ²₄、ARL₁ 对非中心 χ²₄ |
| G6 多个试验一起做 | “一起评价的其他试验”多选：同样的列、标签、控制图、校准设置逐个试验评价，再按图合计（检出段数 + Clopper–Pearson 区间、延迟中位数和均值、故障前 / 后误报、没校准到目标的试验数），每个试验的明细收在折叠区，CSV 每个试验每张图一行。配“用样本外参考数据重抽样”可勾“每个试验的参考数据用其余各试验的第一阶段”（留一法，就是案例脚本的主方案）。单个试验出错只记在明细里，不影响其他试验 | `compare.py` `labeled_batch`、`_first_fault_row`；`interpret/_comparison.py` `compare_batch`；`cmpopts.js` `cmpRenderBatch`、`cmpBatchCsv` | `BatchTests`（合计 = 各试验之和，留一法确实不含自己、行范围 = 各自第一个故障之前，出错的试验）；e2e `test_batch_of_runs_totals`（构造数据：合计“3/3、6/600、3/450”确定） |
| G3 旧故障自检、机理大类 | 可解释报警页加折叠区：“先用已标的旧故障做自检”勾选框、机理大类文本（每行“标签 = 大类”）；结果里加“旧故障自检（按标签 / 按机理大类，留一法）”两节（判对几段、总猜最常见的能对几段、符号检验 p、每类明细）；没选历史故障记录列时报“请先选这一列” | `static/alarm.js` `alSimOpts`、`alSelfCheckTable`；`index.html` | `test_g3_selfcheck_controls`；e2e `test_alarm_selfcheck_and_groups`（6 段 6/6、总猜 3/6） |
| G11 第一阶段只用前几行 | 多元与测量页第一阶段加“第一阶段只用前几行”；后端 `phase1_rows` | `studio/analysis.py` `multivariate`；`static/msa.js`、`index.html`、`i18n.js` | `test_g11_phase1_only_first_rows`（与截出前 399 行的结果逐点相同）；e2e：UCL 与截出数据相同，并与按 Beta 分布自己积分算的 UCL 一致 |
| 问题 3 监控起点 | 勾选“监控从第一阶段之后重新开始”：第一阶段最后一行之后所有图重新开始（和脚本一样），解读“检查”写明 | `compare.py` `labeled`（`restart_phase2`） | `test_restart_after_phase1`（第 101 行的 CUSUM = 新开始时的值，自己算） |
| 问题 6 T² 图被压扁 | 可解释报警的统计量图纵轴最高截在 4 倍控制限（和多图对比页一样），超出的点画在顶端，图上写明 | `alarm.js` `alStatPlot` | `test_alarm_plot_axis_capped`（静态）；没写 e2e |
| 问题 7 一段故障的排序语句 | 只有 1 段故障时标题不写“排在第一”，改为“分不出好坏，延迟最短的是…，不能据此说它最好” | `interpret/_comparison.py` | `test_single_segment_headline_does_not_rank` |
| 问题 8 孤立森林舍入误差 | PCA / 机器学习图的输入改为直接 (X − μ)/σ（数学上等于原来的 Z·Mᵀ），不再白化再还原；量化变量的取值个数不变（以前 7 个取值会变成 26 个） | `compare.py` `labeled` | `test_standardized_input_is_exact` |
| AI 工具 | `transform_dataset`：op 加 diff、group、keep；`compare_charts`：calibration 加 reference，加 reference、block、drift、restart_phase2、causal、batch、loc_method；`explain_alarm`：加 arl0、similar_check、label_groups；`multivariate_chart`：加 phase1_rows。都走已登记的接口（/api/data/transform、/api/compare、/api/stats/alarm、/api/stats/t2），没有新接口 | `studio/assistant.py` | `test_ai_schema`、`test_ui_and_ai_tool`、`test_g3_selfcheck_controls` |

## 没做的及原因

- **G7 跨试验的历史故障库**：要先把各试验的故障段换算到同一单位（各试验工况不同）再拼成一个库，单位怎么统一要先定方法；这次没做。现在的办法：G1 差分 + 在界面外拼文件，或逐个试验看。
- **G8 用 MEWMA、MCUSUM、机器学习图自动找报警再解释**：要给这些图在可解释报警页另做控制限校准（目前那页只有 Shewhart、EWMA、CUSUM 的马尔可夫链和 T² 的 F 限）；这次没做。现在的办法：在多图对比页找到报警行，填进“或直接指定报警所在的行”。
- **G9 案例应用一键分析多变量**：一键分析的整条流程（第一阶段、第二阶段、选图、诊断）都是单变量写的，改成多变量是一个独立的大功能；没做。多变量请用多图对比（现在能多个试验一起做）+ 可解释报警。
- **问题 2 第一阶段重抽样校准时机器学习图到模拟上限**：根源是只有本试验 133 行留出数据；现在可以改用 G4 的样本外参考数据（或 G6 的留一法），没有再改原来的“第一阶段重抽样”。
- **问题 4 两页的 T² 限不同**：可解释报警页的校准表里本来已经写明 F 限和 χ² 限及原因（`stats/alarm.py` `_cal_table`），没再改。
- **问题 5 数据集名里的“/”**：在 importer.py，属于 fix2 的区域，没碰。
- **问题 9 nn_custom 在带标签比较里报错**：别的分支在修，没碰。

## 测试

- 单元测试：`spc-lab/tests/test_feat1.py`（36 个）。全量单元测试（单线程，临时 SPC_LAB_HOME 和 HOME）结果见下面“运行记录”。
- 真实浏览器：`tests_e2e/test_feat1_diff.py`、`test_feat1_labeled.py`、`test_feat1_limit_causal.py`、`test_feat1_more.py`，
  `tests_e2e/SELECT.txt` 只跑这些；结果推到 `claude/e2e-results-acceptance-feat1`。

## 运行记录

- 第 1 次推送 d7582f7：全量单元测试 2142 个通过（跳过 15）；e2e 运行 81：8 个用例 6 个通过、2 个有问题——都是用例自己的定位写法：
  新加的勾选框文字“…同名的故障标签列时…”含有“故障标签列”，`get_by_label("故障标签列")` 找到两个元素。
  这也会让老用例 `test_04` 的同一写法出错，所以改的是界面文字（“…同名标签列时…”），不是只改新用例。
- 第 2 次推送 82e163e：全量单元测试 2150 个通过（跳过 15）；e2e 运行 83：11 个用例 7 个通过、4 个有问题，都是用例写法：
  勾选框的标签文字前有空格，`get_by_label(re.compile("^…"))` 找不到（去掉 ^）；“多个试验”的明细表被合计表抢先匹配
  （合计表表头含“试验数”“故障前误报（比例）”）；侧栏“多元与测量”用 `.first` 取到了看不见的按钮（改为只找看得见的那个、
  需要时先展开模块）。界面和计算没有改。
- 第 3 次推送 ede0dfb：e2e 运行 84：11 个用例 10 个通过、1 个有问题（`test_phase1_only_first_rows`）——侧栏里“多元与测量”收在“案例应用”模块的
  “更多（2）”里，用例点成了模块标题（把模块收起了）。改用例：页面在“更多”里时点“更多”。界面没有改。
- 第 4 次推送（比约定的 2–3 次多一次，只改了这个用例和本笔记）：结果见下一行。
- 第 4 次推送 528e8c2：e2e 运行 85：**11 个用例全部通过**（4 个文件，中文 8 个、英文 3 个；浏览器控制台没有报错、没有 4xx/5xx）。
- GitHub 上的 `tests`（pytest，装了 scipy）在 d7582f7 上 1 个失败、2145 个通过：`tests/test_acc_fix1_t2_basis.py::test_alarm_page_uses_f_limit_and_says_so`，
  `out["limit"]` 已四舍五入到 3 位小数却按 4 位比（22.863 对 22.86341）。这是 fix1 分支自己的测试，fix1 分支上同样失败；本机没装 scipy，这段比较被跳过。
  与本分支的改动无关，没改（属于 fix1 的区域）。后面几次推送的 `tests` 运行在排队，没等到结果。

## 下一步（给接手的人）

- 用户点头后再并 main；并进 `claude/ui-plates` 前删掉 `tests_e2e/SELECT.txt`。冲突会集中在 `cmp.js`（那边重写了 `renderSim` 和运行按钮；
  本分支在 `cmpRequest`、`renderLabeled`、`cmpCsv` 开头、`cmpFillCols` 末尾各加了一行钩子）和 `index.html` 的多图对比面板。
- 没做的 G7、G8、G9 见上面“没做的及原因”。
