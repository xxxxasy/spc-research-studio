# FEAT2-batch-notes：多个试验一起评价——样本外校准、平均排名、配对检验

分支 `claude/feat2-batch`，起点 `claude/feat1-after-ui`（d7840617）。这是新功能：合并 main 要用户点头。

## 逐项

| 项 | 做了什么 | 改的文件（函数） | 验证 |
|---|---|---|---|
| 1 样本外校准 | “参考数据取自其余各试验”加一个下拉框：其余试验的第一阶段（样本内，原来的做法）或第一阶段之后、第一个故障之前的正常数据（样本外，论文主方案 = 案例脚本的 W2）。样本外时每份参考数据按它自己第一阶段的均值和协方差标准化（新标准化方式 `own_phase1`）。界面下面一段说明写清两者的区别；选样本外又没填第一阶段行数时报错并指向那个框。接口：`reference.others` 取 `"p1"`（或旧的 `true`）/ `"oos"` | `compare.py`：`_reference_library`（`own_phase1`、`std_rows_by`）、`_calib_note`、`_trial_rows`、`labeled_batch`；`index.html`；`cmpopts.js` `cmpLabeledOpts` | `OutOfSampleBatchTests`（参考行 = 101–300、标准化 = 那个试验前 100 行，逐值按定义核对；Shewhart 的 h 落在参考值 \|w\| 的分位数区间；旧写法；报错）；e2e |
| 2 平均排名、配对检验 | 合计表加“平均排名”（每段故障按延迟排名，漏检最后、同名次平均，试验内先平均再对试验平均）；明细加“本试验的排名”；新表“两张图逐段配对比较延迟”：A/B 更快段数、相同、只有一方检出、都检出时延迟差中位数、Wilcoxon 符号秩 p（非零差 ≤ 60 个时精确条件分布，否则正态近似）、Holm 校正 p；解读写排名、p < 0.05 的对和多重比较的提醒；CSV 加 rank_in_run 列和“合计”“配对检验”两节 | `compare.py`：`_midranks`、`wilcoxon_signed_rank`、`_holm`、`_batch_ranks_pairs`；`interpret/_comparison.py` `compare_batch`；`cmpopts.js` `cmpRenderBatch`、`cmpBatchCsv` | `WilcoxonTests`（2ⁿ 枚举、经典精确值、正态近似公式、SKAB 脚本当时 scipy 的 4 个 p、CI 上和 scipy 比）、`RankPairTests`（手算）、`BatchRankIntegrationTests`；e2e 用明细里的延迟自己算排名和 p |
| 3 慢漂移补偿 | feat1 分支里已有（多图对比 → 带故障标签的数据集 → 慢漂移补偿（可选））。补了：多个试验一起评价时解读写明用了慢漂移补偿和“重新开始”；样本外参考数据 + 机器学习图时说明原来写错（写成“按留出第一阶段行”），改为“按参考数据上的异常分，参考数据没有经过慢基线” | `compare.py` `_drift_note`；`compare_batch` | `test_drift_is_reported_in_batch`、`DriftNoteTests` |
| 4 SKAB 33 次试验 | 用 `compare_api` → `labeled_batch`（与界面相同的请求字段）重做，与 `新版复核-9cba10c/结果/` 逐项比较。对照表：`论文证据/案例界面重做/33次试验-界面与脚本对照.md`（附 csv、脚本） | — | 见对照表 |
| 软件错误 | 内存里最多同时放 30 份数据，33 次试验一起评价在界面上做不了：“一起评价的其他试验”另列出“我的数据集”里没放进内存的数据，选了的由服务器直接从库里读，不占内存名额 | `library.py` `read_entry`（新）；`compare.py` `_batch_map`、`labeled` 第一行、`_reference_library`、`labeled_batch`；`cmpopts.js` `cmpRefFill`、`cmpLibRefresh` | `LibraryBatchTests`（与内存里的结果逐值相同、内存份数不变、同一份选两次只算一次） |
| 合计按位置 | 合计原来按图的名字汇总，改为按图在列表里的位置（同名的图本来就被拒绝，这只是更稳） | `labeled_batch` | — |

## 和别的线程

- `compare.py` 里只动了：`_reference_library`、`_calib_note`、`_drift_note`、`labeled` 的第一行和 `calibration_note` 那一行、`_first_fault_row` 以后到 `compare_api` 之前（`_trial_rows`、`_midranks`、`wilcoxon_signed_rank`、`_holm`、`_batch_ranks_pairs`、`labeled_batch`）、新函数 `_batch_map`。没动 `localize`、`loc_method`、定位部分。
- `assistant.py` 没动（另一个线程在改）。AI 工具 `compare_charts` 的说明里还写着 `reference {others: true}`；`reference` 是自由对象，AI 传 `"oos"` 也能用，但说明该补一句：`others: "p1"`（其余试验的第一阶段）或 `"oos"`（第一阶段之后、故障之前，要填 phase1）。
- 没改样式文件、i18n.js；新文字的英文在 `cmpopts.js` 的翻译表里。
- `tests_e2e/test_feat1_more.py` 和 `tests/test_feat1.py` 各改了一行：勾选框文字从“…用其余各试验的第一阶段…”改成“…取自其余各试验…”。

## 测试记录

- 全量单元测试（本机，单线程，临时 SPC_LAB_HOME / HOME，36308104）：2334 个，全部通过，跳过 17 个（含要 scipy 的 `test_against_scipy`，本机没装 scipy）。
- 新文件 `tests/test_feat2_batch.py`：21 个（本机跳过 1 个要 scipy 的）。
- GitHub `tests`（pytest，装了 scipy）在 db38f42 上：ubuntu、windows 的 4 个任务通过；macOS 的任务交回时还在排队。
- 真实浏览器（e2e 运行 164，150f34b，`SELECT.txt` 只选 `test_feat2_batch.py` 和 `test_feat1_more.py::test_batch_of_runs_totals`）：3 个用例全部通过
  （6 片各跑一遍，18/18；浏览器控制台没有报错）。第一次运行（160）有 1 个用例有问题：出结果后设置栏自动收起，用例直接点“下载对比表 CSV”找不到按钮；
  改用例（先点“改设置”），界面没改。
- `tests_e2e/SELECT.txt` 只在 `claude/acceptance-feat2-batch` 上，本分支没有。
