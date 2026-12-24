# 验收修复 fix1 笔记（分支 claude/acceptance-fix1，基于 claude/acceptance-int）

## 提交一览

| 提交 | 内容 | 类别 |
|---|---|---|
| 6d186e5 | F1–F4 第一批（上一位做的：图名用界面名、英文字段、aria-label） | 界面文字 |
| dfdda39 | 暂存（上一位，未完成）：i18n.js 的 I18N_TPL、common.js 的 trx、扫描测试 | — |
| 3d0ea5b | 整理：扫描测试改成只报告的脚本；撤回 dfdda39 里 i18n.js、common.js 的未用改动；旧测试按 F4 后的接口更新 | 整理 |
| **18e7a8c** | **准确性修正 1**：没有校准到目标 ARL₀ 的图不再照常排名 | **准确性修正** |
| **cab7e9b** | **准确性修正 2**：1σ、2σ 参考线用统计量的 σ（后端部分；画线在 cc.js，见下） | **准确性修正** |
| **7ea4479** | **准确性修正 3**：T² 控制限两页不同，查明是口径不同，两页都写明 | **准确性修正（说明口径）** |
| 2ba25fe | F4 复核：神经网络图名在解读、提示、定位表里也用界面名 | 界面文字 |
| **ad2412b** | **准确性修正 1（补）**：偏移扫描解读对以前存下的结果也把没校准到的图拿出排名 | **准确性修正** |
| b103dc5 | 测试：data.js 假页面补 UI_EN、pickLang（6d186e5 后 data.js 用到） | 测试 |

单独并入 main 时，准确性修正是 18e7a8c、ad2412b（第 1 项）、cab7e9b（第 2 项）、7ea4479（第 3 项）。它们用到 6d186e5 加的 `zhEn`（common.js）和
`display_en` 字段，所以要连同 6d186e5 一起拣：在 main（a671c3b）上依次 cherry-pick 6d186e5 → 18e7a8c → cab7e9b → 7ea4479
已试过，没有冲突（ad2412b 是之后补的，只动 sweep.py 一处和一个测试）（只试了能否应用，没有在那个组合上跑全量测试）；直接拣 18e7a8c 会在 compare.py、cmp.js、sim.js 冲突。
6d186e5 带来的两处测试改动也要一起带上：3d0ea5b 里 `tests/test_f22_wording_b.py` 的 3 行、b103dc5（test_data_page 的假页面）。

## 1. 第一阶段重抽样校准没校准到目标 ARL₀，结果仍照常排名（准确性修正）

- 复现：带标签对比，按第一阶段数据重抽样校准，第一阶段 150 行，目标 ARL₀ 200。Shewhart 图的统计量只有 150 个
  取值，ARL₀ 只能是 150/k 或“永不报警”，200 落在中间，二分把 h 推过最大值，校准 ARL₀ = 4000（= 模拟上限 20 × 目标）。
  以前它照常排名，解读标题写“Shewhart 单值/均值图 排在第一”。
- 根因：`compare.labeled` 只在校准说明里提了一句“达不到目标”（25% 的阈值），排名（`_compare_labeled` 的 score）
  和标题完全不看校准结果。模拟对比、ARL 实验、偏移扫描也一样：偏离目标的图照样进“最快”。
- 修法：
  - `compare.calibration_status`：统一判据 |校准 ARL₀ − 目标| ≤ max(5% × 目标, 3·SE)，给 ok / off_target / capped（到达模拟上限）；
    结果行加 `calibration_status`、`calibration_censored`、`calibration_horizon`。
  - 带标签对比解读：每张图的校准 ARL₀ 写进判断依据；未校准的图不参与排名，标题后注明“X 没有校准到目标 ARL₀，不参与排名”；
    全部未校准时标题写“不能排名”。顺便去掉两句已过时的说法（“1 − 1/ARL₀ 分位数”“机器学习图用模拟数据训练”，
    12-23 的修正之后都不是这样了）。
  - 模拟对比（`compare.simulation`）：off_target 的图不进 best、不做成对比较，表里写“未校准到目标 ARL₀，不参与排名”。
  - ARL 实验（`interpret._basic.arl_study`）：off_target 的图不进各偏移“最快”和标题；全部偏离时标题写“不能排名”。
  - 偏移扫描（`sweep._best`）：校准明显偏离（`_cal_status` 为 False）的图不进 best；只剩一张校准到的图时标题直说不能判断谁更快。
  - 前端：带标签对比表加“校准 ARL₀”列和标记；CSV 加两列；模拟页表、扫描表不再加粗偏离目标的图，表下说明。
- 测试：`tests/test_acc_fix1_ranking.py`（9 项）。

## 2. 1σ、2σ 参考线按 (UCL − CL)/3 画（准确性修正，后端已改，画线待界面线程）

- 查明：后端区域判异（规则 5–8）一直按统计量的 σ 分区（`stats.control.run_rules` 用 z = (y − CL)/σ），
  用独立实现核对规则 5、6 的报警点一致，**判异本身没有错**。错的只是画线：`cc.js` 约 380 行
  `s = (p.ucl[0] − cl) / 3`。规则 1 改成 kσ（如 2.8）时 UCL − CL = 2.8σ，2σ 线画在 1.87σ；P 图上限截在 1 时也不对。
  经校准的限（EWMA 的 L、概率限、CUSUM）这些图只用规则 1（或 1、2），不画区，不受影响；控制图库里“h/3 缩放的区域规则”
  那张图是按定义缩放，不是这个问题。
- 修法（后端）：`stats.control._panel` 每个面板给 `zone_sigma`（σ 不变时为该值，逐点变化时为 None）；
  `_panel_custom` 为 None；分阶段合并（`cc_api._merge`）时各阶段 σ 相同才给。
- **还要界面线程在 claude/ui-plates 改 cc.js 一行**（我按分工没动 cc.js）：
  ```js
  // 原：if (p.constant_limits && … && Number.isFinite(p.ucl[0])) { const cl = p.cl[0], s = (p.ucl[0] - cl) / 3;
  if (p.constant_limits && (p.tests || []).some(t => t >= 5) && p.cl && Number.isFinite(p.cl[0]) && Number.isFinite(p.zone_sigma)) {
    const cl = p.cl[0], s = p.zone_sigma;
  ```
  在这一行改之前，L ≠ 3 或上限截断时界面上的 1σ、2σ 淡线位置仍然不对（判异结果是对的）。
- 测试：`tests/test_acc_fix1_zones.py`（4 项）。

## 3. 同一 ARL₀ = 200 两页 T² 控制限不同（21.955 对 22.866）（准确性修正：说明口径）

- 查明是口径不同，不是错误（p = 8，SKAB 这类 8 个传感器的数据）：
  - 模拟页（ARL 实验、多图对比、偏移扫描）：参数已知，h = χ²₈(1 − 1/200) = 21.955（χ² 表值）。
  - “报警解释”页：用前 m 行参考数据估计均值和协方差，第二阶段 F 分布限 p(m+1)(m−1)/(m(m−p))·F(1−α; p, m−p)，
    m = 400 时 22.863（scipy 的 F 分位数独立核对；m 越大越接近 21.955）。
  - 报警解释页表下原来写“各方法都按零状态、参数已知校准”，对 T² 不对（T² 用的是 F 限），已改。
- 修法：`engine.calibrate.t2_limit_basis` 写口径说明；精确 χ² 校准结果带 `limit_basis`，偏移扫描的校准说明里也写；
  ARL 实验、多图对比结果行带 `limit_basis`，智能解读“判断依据”写出口径和另一页为什么不同；
  `stats.alarm._cal_table` 的 T² 一行写出本页 UCL 和参数已知时的 χ² 值。
- 测试：`tests/test_acc_fix1_t2_basis.py`（3 项）。

## 4. F4 网络图名显示成整段 JSON / 空的 “arch=,”（复核）

- 6d186e5 已把 `_display` 改成“结构 #编号”、空参数不写。这次用脚本逐页扫描（模拟对比、带标签对比两种校准、
  ARL 实验、偏移扫描；结构为对象 / 字符串 / 空 / 不给四种）：结果表、统计量图标题、校准说明都已是界面名；
  另找到三处还露内部名 `nn_custom(arch=…)`（不是 JSON，但不是界面名），已改：模拟对比的智能解读（`_display_view`）、
  ARL 实验的提示和“没有结果”说明（`api.arl_study`）、多图对比定位表第一列（`cmp.js`）。
- 内部名 `name` 仍保留作表格对齐的键和 CSV，已经是短编号，不含 JSON。
- 测试：`tests/test_acc_fix1_nn_names.py`（3 项）。

## 英文界面露中文：扫描脚本（只报告）

- dfdda39 的 `tests/test_i18n_scan_all.py` 会失败（清单很长），按分工改成 `tools/i18n_scan_report.py`（只报告，不判失败）；
  dfdda39 里 i18n.js 的 `I18N_TPL`、common.js 的 `trx` 没有任何地方用到，已撤回，免得和界面线程同改 i18n.js。
- 运行：在仓库根目录 `SPC_LAB_HOME=$(mktemp -d) python3 tools/i18n_scan_report.py`（需要 node）。
- 本次结果（分支 3d0ea5b 时）全文在 `FIX1-i18n-scan.txt`，共 1054 条：
  - 前端脚本字面量 905 条：paper.js 137、causal.js 112、method.js 101、health.js 72、repro.js 50、quality.js 50、
    knowledge.js 42、sim.js 34、simfigs.js 32、structviz.js 28、refimport.js 27、sweep.js 25、exportall.js 24、
    analysis.js 21、projectx.js 18、mlcc.js 16、explainability.js 15、msa.js 14、cmp.js 10、cc.js 9、data.js 8、其余各 ≤ 7。
    这是启发式扫描，有一部分不是界面文字（例如 sanitize.js 的内部错误、i18n.js 自身的英文对照里的路径名），要逐条看。
  - index.html 12 条（第 238、245、260、293、321、481×2、552、558、872、994、1164 行）。
  - 后端目录数据 137 条：数据集目录 125 条（各数据集的说明等字段没有 _en），预设场景 12 条（presets[*].why 等）。
- 这些交给界面线程；我只在自己改的地方新加文字时用了 zhEn(中文, 英文)，没有往 i18n.js 加条目。

## 测试结果

- 新增 4 个测试文件共 19 项，全部通过。
- 全量单元测试（单线程、临时 SPC_LAB_HOME 和 HOME，提交 2ba25fe）：2114 项，2 项失败、15 项跳过（跳过的是需要
  网络缓存 / 平台的用例）。2 项失败：
  - test_data_page：data.js 在 6d186e5 后用到 common.js 的 pickLang / UI_EN，测试的假页面没有 → b103dc5 补上；
  - test_interp_fixes 的偏移扫描用例：手写的旧结果里没校准到的 CUSUM 还和 EWMA 并列“相当”，正是第 1 项要改的行为 →
    ad2412b 让解读对旧结果也剔除，并按新说法更新断言。
  之后用到 sweep 的 27 个测试文件和 test_data_page 逐个重跑，全部通过；没有再跑一遍全量（机器 4 核共用）。

## 没做的 / 下一步

- cc.js 的 1σ、2σ 画线一行（上面第 2 项），归界面线程。
- 英文界面露中文的清单（FIX1-i18n-scan.txt），归界面线程。

## 真实浏览器验收（e2e）

- 运行 31（id 51569952534，提交 aec00ab，结果分支 claude/e2e-results-acceptance-fix1）：8 个用例，通过 6、有问题 2、没测 0；
  浏览器控制台报错、网络 4xx/5xx 都是 0。
- 通过：中文界面的导入、控制图；ARL 同一 ARL₀ 比较；神经网络训练与校准；因果数据 + 带标签对比（含神经网络图，
  F4 的“名称太长 / 像结构 JSON”检查这次通过）；导出。
- 有问题的 2 个都是英文界面露中文（归界面线程，不是本分支改的范围）：
  - 数据页（英文）：一键导出本页全部图表和数据、含 PDF、过程、放大 ×3、示例（模拟）：三变量过程，带故障标签、
    示例（模拟）：量具 R&R，10 零件 × 3 人 × 3 次、内置：标准电阻 5 年漂移（NIST 实测）、内置：晶圆缺陷数（NIST 实测）；
  - 控制图页（英文）：一键导出本页全部图表和数据、含 PDF、放大。
  （exportall.js 的 xaT 文字没有英文；“过程”来自 structviz.js；后三条是数据集目录的名称，后端没有 _en 字段。）
- 单元测试 CI（tests，运行 117）推送时还在排队，结果没等到。
- 这轮 e2e 没有覆盖第 1–3 项的新显示（未校准标记、T² 口径说明、zone_sigma）；第 2 项的画线要等 cc.js 改了才能在浏览器里看到。
