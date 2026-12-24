# 验收修复 fix2 笔记（分支 claude/acceptance-fix2，基于 claude/acceptance-fix1 的 ae6e1b5）

问题来源：/mnt/project-files/spc-console/验收/E2E-findings-g1.md、-g2.md、-g3.md、-g4.md。每项先复现、写会失败的单元测试，再修。
新测试都在 `spc-lab/tests/test_rc_fix2_*.py`，JS 测试的辅助函数在 `spc-lab/tests/fix2_js.py`（从静态 JS 里取出一个函数，配上桩在 node 里跑）。

## 提交一览

| 提交 | 内容 | 类别 |
|---|---|---|
| **4a420e4** | **g2-01** 广义方差 \|S\| 图中心线和控制限 | **准确性修正** |
| **8982c6b** | **g3-04** 估计参数 AARL 调整限的备注 | **准确性修正（说法错，计算对）** |
| **76e8bed** | **g2-02** MR 单图、CUSUM 表里的“中心线（均值）” | **准确性修正（会误导）** |
| **69f8284** | **g2-22** 复现论文按规则提取的零态 / 稳态 | **准确性修正** |
| **a843a7f** | **g3-03** 带标签多图对比多列时目标 ARL₀ 默认 200 | **准确性修正（默认值）** |
| fd936f2 | g3-02 线性与偏倚默认列 | 会误导（默认列错） |
| 1909382 | g3-08 参数已知的结果提醒参数要估计 | 会误导（缺提醒） |
| a54eb17 | g3-09 扫描导出带种子、τ、运行次数 | 可复现性 |
| 4a6bea8 | g4-05 再打开项目文件不重名；项目文件里内置示例只写引用 | 数据安全 |
| be7bc40 | g1-11、g1-12、g1-13、g1-14、g1-15、g1-18 数据导入与整理 | 数据安全 |
| 770352f | g1-01 问 AI（本机服务）；g1-24 删除后不再请求 | 挡住流程 |
| db27d39 | g4-06 知识库规则提取的题目 | 低 |
| 20ab718 | g2-05、g2-06、g2-07 报错贴框、读不成数字、0 当成没填 | 挡住流程 / 会误导 |

单独并入 main 时，准确性修正是 4a420e4、8982c6b、76e8bed、69f8284、a843a7f。76e8bed 带来了 `tests/fix2_js.py`，a843a7f 的测试用它，
所以要按顺序拣（76e8bed 在 a843a7f 之前）；fd936f2 改进了 fix2_js.py 的取函数办法，后面的测试依赖这个改进。

## 逐项

### g2-01 广义方差 |S| 图（准确性修正）
- 根因：`stats/control_ext.py: multivariate_subgroups` 的 gv 面板用合并（平均）协方差阵的行列式 |S̄_pooled| 当中心线，限用 |S̄_pooled|/b₁·(b₁ ± 3√b₂)。
  E|Sᵢ| = b₁|Σ|，但合并阵自由度 m(n−1)，E|S̄_pooled| ≈ |Σ|，再除以 b₁ 就把中心线和上限都抬高约 1/b₁（n = 5、p = 3 时 2.7 倍）。
  Montgomery 11.3.1 的“|S|/b₁ 是 |Σ| 的无偏估计”说的是单个子组的 |S|。
- 修法：|Σ̂| = mean(|Sᵢ|)/b₁（只用估计用子组；Alt 1985 的无偏估计），CL = mean|Sᵢ|，UCL/LCL = |Σ̂|(b₁ ± 3√b₂)。估计值里 det_S 改为 mean|Sᵢ|
  （网页“b₁ / b₂ / |S̄|”那一行显示的就是它，cc.js 不用改），另给 det_Sigma_hat、det_S_pooled。
- 另外查到：|S| 偏态很重，3σ 近似的实际误报率远高于 0.27%（n = 5、p = 3 时每个子组约 1.86%，独立模拟核对）。新增 `gv_false_alarm(n, p)`
  （(n−1)^p|S|/|Σ| 与 p 个独立卡方的乘积同分布，固定种子模拟），估计值带 gv_false_alarm，智能解读注意事项写出“约每 54 个子组误报一次”。
  以前偏高的限恰好让误报率看起来低（0.17%），修正后同样的在控数据上会出现几次超限，这是公式本身的近似误差，解读里已说明。
- 改的文件：spc_lab/stats/control_ext.py、spc_lab/studio/interpret/_control.py、tests/test_f22_wording_a.py（第 8 项“没有信号”改用一份没有超限的数据：
  MV3 示例只有均值偏移，按正确的限会有 3σ 近似带来的几次超限）。
- 验证：tests/test_rc_fix2_gv.py（独立实现 b₁、b₂、mean|Sᵢ|，第一阶段只用前 m 组，4000 组在控模拟 CL ≈ b₁|Σ|，误报率和 6 万次独立模拟一致）。
- 同类：|S| 图只有这一处实现。

### g3-04 估计参数 AARL 调整限（准确性修正：说法错，计算对）
- 查明：Shewhart 精确途径的调整限另用 20 000 份第一阶段样本求出（fit_reps），表里的 AARL₀ 是另外 B 份评价样本上的平均（这次 302.6 ± 22.3；
  CARL 尾部很重，份数少时平均常偏低），既不是“求控制限所用样本上的值”，也不按构造等于目标。独立验证 372.3 ± 3.9 是对的。
  EWMA/CUSUM 等在同一批 B 份样本上求限的途径，原说法仍对（测试核对表中 AARL₀ = 370）。
- 修法：`engine/estimated.py: _validation_note` 收 fit_reps 和 B，有 fit_reps 时写“表中的在控 AARL₀ 是另外 B 份评价样本上的平均（控制限用 20 000 份样本求出）……
  和目标有差别是正常的……请以独立验证值为准”。sim.js 的旧注释同步。表格标注和智能解读早已按 fit_reps 区分（sim.js:368、_basic.py:907），没问题。
- 验证：tests/test_rc_fix2_estimated.py；test_algo_fixes、test_batch4_stats、test_estimated_jobs 通过。

### g2-02 MR 单图、CUSUM 的“中心线（均值）”（准确性修正）
- 根因：cc.js `estRows` 对计数型以外的所有图都加“中心线（均值）”。论文初稿的控制图结果表（paper.js）同样，而且计数型图也写了。
- 修法：MR 单图写“过程均值（不画在 MR 图上）”，CUSUM 写“目标值 μ₀（CUSUM 图中心线为 0）”（中英文，用 cc.js 已有的 T_）；paper.js 同样改，并跳过计数型图。
  cc.js 只改这一行的标签逻辑。
- 验证：tests/test_rc_fix2_cc_labels.py（node 里跑 estRows）。同类：用 API 逐张图核对 e.mean 和第一个面板的中心线，只有 mr、cusum 不一致。

### g2-22 复现论文按规则提取（准确性修正）
- 根因：`repro.py: extract_rules` 只要全文出现 steady-state 就判稳态；论文里“asymptotic (steady-state) limits”说的是控制限。
- 修法：新函数 `arl_measure_rules`：先数和 ARL / 运行长度 / CED 写在一起的零态、稳态说法；分不出再看不带 ARL 的（去掉说控制限的）；两种都报告或都没有时 unknown。
- 表格：用验收里同一篇论文的文字走“粘贴 → 按规则提取”的完整接口（extract_text_api → extract_api），9 个偏移和 500、106…2.9 都读出来了。
  **验收脚本 F0352 用 `inner_text()` 读表格格子，格子是 input，inner_text 拿不到输入框的值，所以“一格也没读出”是脚本读法问题**（要用 input_value）。
  这一条需要验收线程改脚本，我按分工没动 tests_e2e。
- 同类：题目带“Title:”的去掉（见 g4-06）。
- 验证：tests/test_rc_fix2_repro.py；test_repro 通过。

### g3-03 带标签多图对比的目标 ARL₀（准确性修正：默认值）
- 根因：cmp.js 只在用户手动改监控列（change）时按列数换默认值；选数据集时程序自动选列不发 change。
- 修法：抽出 `cmpSyncTarget()`，`cmpFillCols` 自动选列后调一次；用户手动改过目标就不换。
- 验证：tests/test_rc_fix2_cmp.py（两列 → 200、一列 → 370、手动改过保留）。同类：可解释报警（alSyncArl0）、模拟页、偏移扫描已在各自的切换处同步。

### g3-02 量具线性与偏倚默认列
- 根因：后端列角色（colroles）把只有 5 个取值的“参考值”判成 group，msaPick 的参考值框只从测量列里挑，只能挑到“测量值”。
- 修法（msa.js 只改选列逻辑）：列名像参考值（ref/参考/标准/master/真值）的数值列直接作参考值列，不受角色限制；用户自己选过的不改；都不像时按原来的测量列规则。
- 验证：tests/test_rc_fix2_msa.py（中文、英文列名、没有参考值列名时两框不同）。

### g3-08 参数已知的结果提醒
- 修法：`interpret/_common.py: known_params_caution`，ARL 实验、模拟对比、偏移扫描的注意事项都加一句（中英文）。
- 验证：tests/test_rc_fix2_known_params.py。带标签数据对比用的是第一阶段数据，不加。

### g3-09 扫描导出
- 修法：`sweep.py: sweep_csv` 末尾加 fault_type、tau、runs_per_shift、seed 四列（不加注释行，免得读表软件出错）；`sweep_latex` 表题末尾加
  “Zero-state ARL（τ = 1）/ CED / 循环稳态（τ = …）；N runs per shift；random seed S”。
- 验证：tests/test_rc_fix2_known_params.py 的 SweepExportSetup；test_sweep 通过。同类：模拟页 CSV、多图对比 CSV 已有说明行（含种子）。

### g4-05 再打开项目文件重名
- 根因：`report.project_import` 只对内置示例判断“本机已有同一份”；在同一个控制台的新窗口里打开，自己的数据集全部再加一份。保存时内置示例也写全部数据。
- 修法：
  - 打开：本机已有同名、列和每个值都相同的（内容指纹 `_cols_hash`）直接用它（same_data）；同名内容不同的改名“名称（项目文件）”放回（renamed）。
  - 保存（网页“保存项目”传 examples = "ref"）：内置示例只写名称、列名和内容指纹；打开时用本机那份，本机列表里没有就按名称放回（load_samples / load_builtin），
    指纹不同时提醒（warnings）。项目 ZIP（pxBuildProject({ full: true })）和 AI 调用照旧写全部数据；旧项目文件照常能打开。
  - projectx.js 的打开提示写出“直接用本机那份 / 改了名”。
- 改了三个旧单元测试（行为变了，不是放松检查）：test_report 往返先删原数据（模拟另一台电脑）；test_library 每次用不同名字；test_rc_perf 同一控制台再打开期望不新增。
- 验证：tests/test_rc_fix2_project.py（同一控制台不重复、同名不同内容改名、另一台电脑示例放回、指纹不同提醒、旧格式文件）。

### g1-11、g1-12、g1-13、g1-14、g1-15、g1-18（数据导入与整理）
- g1-11：`importer.read_csv / read_xlsx` 上限按数据行算（原始行 ≤ 上限 + 1），提示写“不算列名那一行”和怎么办。
- g1-12：`importer.to_columns(check_ragged=True)`（CSV 用；Excel 行末空格子本来就省略）写出哪几行少了 / 多了、怎么处理的；
  另外发现 `api.data_import` 一直丢掉 to_columns 的提醒（某列有读不成数字的格子那条也没显示过），现在带回 warnings，data.js 在“已导入”后面标成提醒。
- g1-13：`read_xlsx` 读 styles.xml，日期 / 时间格式（内置 14–22、27–36、45–47、50–58，自定义格式按 y m d h s 判断）的数字单元格转成
  2026-01-03 / 2026-01-03 08:30:00 / 07:45:00，支持 1904 日期系统。用 openpyxl 写的真 xlsx 测（内置格式 14、自定义 yyyy-mm-dd h:mm:ss、h:mm），
  导出 CSV 里是日期文字。没有 openpyxl 的机器上这几项跳过。
- g1-14：server.py 上传数据文件超限的 413 提示改成“拆成几个文件 / 只留需要的列和行、另存为 .xlsx”（其他接口的“少放几张图”不变）。
- g1-15：`api.data_transform` subgroup：自己填的列名已存在报错；默认名“子组”已存在叫“子组（每N行）”并在说明里写；stack 的值列不能叫“子组”“来源列”。
- g1-18：后端保存和导出都保留了列名（单元测试走完整接口核对）。原因在导入框：上一个文件选了“没有列名”，下一个文件沿用（data.js 每次只重置跳过行数和名称），
  列名 w 被当成数据（C1）。现在每个新文件按第一行重新判断（`dpGuessHeader`：第一行全是数字才判“没有列名”）。验收报告里“内存那份导出是对的”这句没能对上，按代码判断是同一原因；需要下一轮 e2e 确认。
- 验证：tests/test_rc_fix2_import.py（12 项，含真 HTTP 413）；test_importer、test_data_page、test_library、test_studio 通过。

### g1-01 问 AI 的本机服务
- 根因：aidock.js `dockSend` 只看 `AI_STATUS.has_key`。
- 修法：`dockNotReady(st)` 看后端 status 的 ready（旧状态没有 ready 时看 has_key 或 key_required = false）；不能用时列出缺哪几项（missing）或 blocked 原因。
  新句子没进 i18n.js（界面线程在改），英文在函数里直接给。
- 同类：AI 助手页状态（key_required）、方法设计（METHOD_AI.ready）、知识库（_ai_ready = SETTINGS.ready()）都已按 ready 判断。
- 验证：tests/test_rc_fix2_ai_dock.py。

### g1-24 AI 删除数据集后还请求它
- 根因：正在预览的数据集在“问 AI”里被删后预览还留着；验收脚本接着切英文，datapreview 的 langchange 又去请求 /api/data/explore（400）。
- 修法：data.js 在数据集列表变化时清掉已不在列表里的预览；datapreview.js 的 enhance / load / langchange 在数据集已不在列表里时不发请求。
- 验证：tests/test_rc_fix2_ai_dock.py（node 里跑 datapreview.js，数据集不在列表时不发请求；旧代码这项失败）。

### g4-06 知识库“只用规则”的题目
- 修法：`knowledge/ingest.py: first_page_meta` 先认“Title: / Authors: / 题目：/ 作者：”这类带字段名的行；编号不再因题目第一个词是 Title 变成 anon-title。
  同类：复现论文规则提取的题目也去掉字段名。
- 验证：tests/test_rc_fix2_knowledge.py；test_knowledge*、test_refimport、test_repro 通过。

### g2-05 报错贴到出错的框
- 根因：resultstate.js `fieldFor` 只按“框 id 以后端字段名结尾”找，L ↔ ccLw、size ↔ ccN、auto_exclude ↔ ccAutoRounds、length ↔ nnLen 都对不上；
  剔除的点、判异规则、Box-Cox λ、已知 p₀ 的报错后端没带 field。
- 修法：
  - resultstate.js：统一对照表 `RS_FIELD_IDS`（一个字段名可列几个框，只在出错那一块里找看得见的）+ `rsFieldMatch`（表 → 原来的结尾匹配，id 里的下划线也去掉 →
    去掉页面前缀后同名 / 互为前缀 / 等于第一段）。
  - 后端补 field：cc_api 的 Box-Cox λ、parse_points（剔除的点）、已知标准差、已知 p₀；runrules 参数错误带 field = R{t}_{name}（对上 ccR1_k 这样的框）。
  - 顺带 g2-09：P / NP 图样本量须为整数；已知不合格品率 / 事件概率须在 0 和 1 之间、平均缺陷数须大于 0（以前报“不合格品数不能大于样本量”“平均不合格品率为 0 或 1”）。
- 同类排查：脚本 /tmp/fx2/scripts/fieldcheck.py 把各页 JS 里“请求字段 ← 框”的 213 对逐一用 rsFieldMatch 核对，全部能对上（剩一处是脚本把 scope 参数误认成字段）。
  没在真实浏览器里逐页填错测，需要下一轮 e2e。
- 验证：tests/test_rc_fix2_fields.py。

### g2-06 数字框填了读不成数字
- 修法：common.js 加 `numBad`（validity.badInput，或文字框填了读不成数字）、`numBadError`、`numOpt(id, def)`（选填、计算时用：空着用 def，读不成数字报““名称”须填数字”并贴框，框藏着不查）；
  `numReq` 也查。`numIn` 保持不报错，只给实时预览用（因果页、模拟页预览、神经网络实时检查）。
  改用 numOpt 的：控制图页（analysis.js 的 numOrNull，控制图页也用它）、机器学习监控、神经网络（训练参数、目标 ARL₀、第一阶段、训练比例、τ、路径长度）、
  优化设计、定义统计量（变量个数）、复现论文（字数上限、种子、两个容差框）、多元与测量（含 optNum）、多图对比、预测、可解释报警、模拟页库内图参数（strict 时）、论文图面板。
  调用处不在 try 里的补了捕获（mlccRun、methodAiGenerate）；nnValidate 用 soft 方式读。
- 没改的同类：可解释性设计页（explainability.js 的 xplNumVal 用 parseFloat，读不成数字时按默认），finding 没列这一页，调用处有几处不在 try 里，改动面较大，留到下一批；
  structviz.js 的生成器（界面线程在改，且验收说生成器框旁已有报错）。
- 验证：tests/test_rc_fix2_fields.py 的 BadNumbers（node 里跑 common.js 的几个函数）。

### g2-07 填 0 当成没填
- 修法：cc.js 第 261 行一带 `if (m)` 改 `if (m !== null)`（用前几个点、自动剔除轮数、从第几行、到第几行）；后端 cc_api 的 phase1 不再把 0 当没填，按下限 2 报错。
- 验证：tests/test_rc_fix2_fields.py（phase1 = 0 报错带 field、cc.js 的判断）。

## 碰到界面线程负责的文件（都是逻辑上的最小改动）
- cc.js：estRows 的一个标签（g2-02）；ccRequest 里 0 的判断（g2-07）。
- msa.js：msaPick 的参考值列（g3-02）；请求里的 numIn → numOpt、optNum（g2-06），不动界面结构。
- 没改任何 *.css、tokens、i18n.js、structviz.js、flow.js、cases.js。新句子的英文写在各自的 JS 里（aidock.js、cc.js 用已有的 T_），没进 i18n.js。

## 测试
- 新增 tests/test_rc_fix2_*.py 共 12 个文件（另有辅助 tests/fix2_js.py），单独跑都通过。
- 全量单元测试（单线程，临时 SPC_LAB_HOME 和 HOME）：2168 个，1 个失败、15 个跳过（跳过的是需要别的环境的，和以前一样）。
  失败的是 test_i18n_fixes 的字面量扫描：data.js 新加的“ 请注意：”没进词典。已用 data.js 自己的词典（dpT）补上，单独重跑 test_i18n_fixes、
  test_data_page、test_rc_fix2_import 通过；全量没有再跑一遍（只改了这一处字面量），推送后 GitHub 的 tests.yml 会再跑全量。

## 推送与 e2e
- 推送一次：提交 15375bd。真实浏览器验收运行 82（Actions id 51593523199，结果分支 claude/e2e-results-acceptance-fix2）：
  8 个用例，通过 6、有问题 2、没测 0；浏览器控制台报错、网络 4xx/5xx 都是 0。和 fix1 的运行 31 完全相同：
  有问题的 2 个都是英文界面露中文（数据页、控制图页的“一键导出本页全部图表和数据 / 含 PDF / 放大”、“过程”、几个内置数据集名），
  归界面线程，不是本分支改的范围。
- **这条分支上的 e2e 只有 5 条主流程，没有 g1–g4 的用例**（那些在 claude/acceptance-g1..g4 分支上），所以本批 21 项修正
  在真实浏览器里还没有复测；单元测试（含 node 里跑的前端函数）覆盖了每一项。下一步：把 g1–g4 的用例放到含本分支修正的分支上重跑，
  特别是 g2-05（框旁红字，22 处）、g2-06（填“1e”）、g1-18（导入框列名）、g1-24（删除后切语言）、g4-05（新窗口打开项目）。
- 单元测试 CI（tests，运行 180，id 51593523196）推送后一直在排队，结果没等到；本地全量结果见上。
- 需要验收线程改的脚本：g2 的 F0352 用 inner_text 读复现论文表格的格子（input），读不到值，要改用 input_value（见 g2-22）。
