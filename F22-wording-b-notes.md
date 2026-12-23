# 2026-12-22 复查第 34–46 条修复记录（分支 claude/f22-wording-b，基于 claude/ui-alignment）

回归测试都在 `spc-lab/tests/test_f22_wording_b.py`（32 条，用复查报告里的例子）。复查脚本复制到 /tmp/f22b/ 后指向本工作区重跑过（t8、t9、t13、t16、t19、t20）。

## 34【中】GM(1,1) 标题评“一级（好）”而检查多数不通过
- 改动：`studio/interpret/_design.py`。级比检验（可容比例 < 100%）或残差 Ljung-Box 不通过时，标题改为“灰色模型 GM(1,1) 不适合这组数据：级比检验不通过（只有 53% …）、残差有自相关（Ljung-Box p < 0.001）”，级别 warn；后验差等级挪到发现栏并注明“检验不通过，这个等级不能说明模型适用”。检验都通过时标题照旧写等级。GM 模型的“下一步”不再写“提高 ARIMA 阶数”，改为“改用 ARIMA 或 Holt-Winters（有季节性时加季节项）”。
- 验证：`Item34GreyModel`（合成结果 + 月度产量示例端到端）。前：“精度等级：一级（好）……”，good → 后：“不适合这组数据：……”，warn。

## 35【中】统计优化“最优设计”比常用设计差仍叫最优
- 改动：`studio/interpret/_design.py`。优化结果比常用设计差（超过数值误差 0.1%）时标题改为“搜索没有找到比常用设计更好的设计：建议用常用设计 k = 0.5，h = 4.7739（ARL1 = 9.9249）；优化结果 … 的 ARL1 长 0.21%”；相差在数值误差内时写“与常用设计等价”；发现栏写明方向（“优化结果的 ARL1 比它长 0.21%”）；经济设计的费用比较也分“降低 / 反而高”。“最优 k”改为“优化得到的 k”。
- 验证：`Item35OptimizeReference`；t9 CUSUM PSO 例子：前“最优设计：k = 0.5352……” → 后“搜索没有找到比常用设计更好的设计……ARL1 长 0.21%”。

## 36【中】可解释报警阶跃 / 漂移证据持平仍判阶跃
- 改动：`studio/interpret/_quality.py`（新常量 ALARM_TIE = 0.10）。第二名（不含“无变化”）的证据份额与第一名相差不到 10 个百分点时，标题写“类型是「均值阶跃」或「均值漂移（线性趋势）」，证据相当（42% 对 42%）”。
- 验证：`Item36AlarmTie`；t8 三变量示例：前“类型是均值阶跃……（证据份额 42%）” → 后“「均值阶跃」或「均值漂移（线性趋势）」，证据相当（42% 对 42%）”。

## 37【轻】ARIMA 数据接近 0 时 MAPE 没有意义
- 改动：`stats/forecast.py::_metrics`：数据正负都有，或最小 |y| < 平均 |y| 的 10% 时不算 MAPE，返回 `mape_skipped = "near_zero"`（含 0 时为 "zero"）；`interpret/_design.py` 写明原因并改看 RMSE/MAE。
- 验证：`Item37MapeNearZero`；t9 arima h0：前“MAPE = 219.15%（较差）” → 后“RMSE = 1.081，MAE = 0.87（数据接近 0 或正负都有……MAPE 没有意义，改看 RMSE/MAE）”。

## 38【中】ARL 比较各图 ARL₀ 不同仍判“最快”；图名露出内部写法
- 改动：`studio/api.py`（/api/arl 结果每行加 `display`，新函数 `_chart_display`）、`studio/phase1_api.py::_display`（自定义名、插件、时变限、快速启动、残差图都有界面名，插件不再 KeyError）、`studio/interpret/_basic.py::arl_study`（用 display 名；有图精度不足 / 偏离目标 / 离目标超过 2 个 SE 时标题加“（各图验证得到的 ARL₀ 不完全相同，比较只作参考）”，级别 warn，并列出离目标超过 2 SE 的图）、`static/sim.js`（表格用 display 名，悬停看内部名）。
- 验证：`Item38ArlCompareQualifier`；t19：前“在所有偏移量下 EWMA(lambda=0.1,steady) 都最快……” → 后“……EWMA（λ=0.1） 都最快或并列最快……（各图验证得到的 ARL₀ 不完全相同，比较只作参考）”。

## 39【轻】估计参数 AARL₀ 远高于目标也打 ✓
- 只改打勾 / 标签逻辑（验证值怎么算由算法组改）：`studio/interpret/_basic.py::arl_estimated`。AARL₀ 高出目标超过 max(2·SE, 5%) 时用中性标记并写“明显高于目标”，注意事项说明“平均看误报更少，但检出变慢；平均常被少数条件 ARL 极大的样本拉高，看 P(CARL₀ 低于) 和 SDARL₀；不是更好地达标”；没有其他问题时标题也不再写“稳定达标”。“±”写明“± 为蒙特卡洛标准误”。
- 验证：`Item39EstimatedHigh`；t13（m = 30）：前 ✓“AARL₀ = 1994 ± 649.4（目标 370）” → 后 —“AARL₀ = 1994 ± 649.4（± 为蒙特卡洛标准误；目标 370），明显高于目标”。

## 40【轻】多图对比（带标签）延迟口径没说明；Wilson 下限显示 0.0%
- 改动：`studio/interpret/_common.py`（新函数 `pct_text`：很小的正比例用 2 位有效数字）、`interpret/_comparison.py`（用 pct_text；加注意事项“检测延迟 = 第一次报警的行 − 故障开始的行 + 1……”；定位一行用界面图名）、`static/cmp.js`（表格百分数同样处理，表下加延迟口径说明）、`static/i18n.js`。
- 验证：`Item40LabeledCompare`；t20：前“95% 区间 0.0%–1.3%” → 后“0.040%–1.3%”，并有延迟口径说明。

## 41【中】数据体检把日期分量当过程变量
- 改动：`studio/health.py`（新 `_default_cols`：没选列时，内置数据集用登记的建议列；其他数据去掉 year/month/day/hour… 日期分量和编号 / 时间角色的列；结果里加 `excluded_cols`；`note_excluded` 写进解读注意事项）、`studio/health_api.py`、`static/health.js`（完成提示写“没有计入：month、day、year（不是过程变量，可在“数值列”里选上）”）、`static/i18n.js`。用户自己选的列照样体检。
- 验证：`Item41HealthDateParts`；t16 标准电阻：前“1000 行、4 个数值列”“最大 |r| = 0.97（year 与 resistance）” → 后只体检 resistance，排除 month、day、year（日期分量）。

## 42【轻】可解释性工具去掉缺失行不报告；变量编号从 0 开始
- 改动：`studio/interpret_api.py`（数据集模式返回 `data.n_total`、`data.dropped`；报错改为“偏移变量须在第 1–p 个变量（x1–xp）里选，且不能重复”“数据设置的格式不对：请重新选择数据来源”“参数值的格式不对……”）、`static/explainability.js`（三种结果上方显示“数据集共 N 行，其中 k 行有缺失值，已去掉，实际用了 M 行。”）、`static/i18n.js`。
- 验证：`Item42ExplainDropped`：120 行里 2 行缺失 → dropped = 2；报错不再出现“从 0 起”“data 格式”。

## 43【轻】正态性：常数列被说成“样本太少”
- 改动：`studio/interpret/_basic.py::normality`：标准差为 0 时标题写“数据没有波动（5 个值全部等于 1），无法判断分布”，下一步提示查量具分辨率 / 取整 / 录入（只改这一个分支，没碰第 24 条的检查项文字）。
- 验证：`Item43ConstantColumn`：y = [1,1,1,1,1]，前“样本太少（5 个值）” → 后“数据没有波动”；30 个常数同样。

## 44【轻】报错露出内部代码或公式（全后端排查）
- 界面可达的：`studio/api.py`（噪声分布、过程模型、相关结构 / 偏移方向、故障类型、“某故障不支持指定变量”、各变量偏移大小个数、变量编号等全部改用中文名；新 `fault_name`、`NOISE_ZH`；FIELD_LABELS 的 level 改为“判据阈值”）、`engine/process.py`（新 FAULT_ZH，所有 vars / var_deltas / corr_new / period / spike_prob 等报错用界面名）、`stats/control_ext.py`（T² 子组太少：“3 个变量、每组 n 个时，用来估计控制限的子组至少需要 k 个（现在 m 个）”）、`studio/compare.py`（对比方式）、`studio/health_api.py`（列、案例库操作）、`studio/phase1_api.py`（精度）、`studio/sweep.py`（偏移网格、导出格式）、`studio/litcheck.py`、`engine/estimated.py`（m·n）、`engine/charts.py`、`engine/experiment.py`、`engine/calibrate.py`、`engine/calibrate_quantile.py`、`engine/simulate.py`、`engine/metrics.py`、`charts/univariate.py`、`charts/multivariate.py`、`charts/base.py`、`stats/surrogate.py`、`studio/meta_learner.py`。
- 只有绕过界面才会触发的协议错误（action / mode / source / kind / ids / chapters / rasters / figures / heatmap……共 30 处，分布在 knowledge_api、refimport、refsync、intro、notebook、paper、paper_api、simfigs、method_api、method_ai、repro_api、realcases、library、profile、report、knowledge/ingest）：新 `api.bad_request(what)`，统一写“请求内容有误（中文说明）：正常操作界面不会出现这个错误，请刷新页面后再试”，不再列内部代码。
- 没改的：`charts/base.py` 参数“须为 … 之一”（列的是控制图库参数的可选值，界面下拉框里显示的就是这些值）；`engine/custom_stat.py` 的“从 0 起”（自定义统计量公式语法本身的下标规则）；structures.py 里带 $…$ 的报错（那一页用 mhtml 按公式排版显示）。
- 验证：`Item44ErrorMessages`（故障 / 噪声 / 相关结构报错不含内部代码；compare、体检列、T² 子组太少；协议错误；整个后端源代码里不再有“action|mode|format|source|… 须”这种报错）。`tests/test_simfigs.py::test_http_round_trip` 原来断言报错里有字段名 figures，改为断言“要画的图”。

## 45【轻】解读文字里写 LaTeX
- 核实了导出路径：报告（report.js 取 data-plain / tex）、论文 Word（paper_docx 把 $…$ 转成 Word 公式）、分析记录（取渲染后的纯文本）都不会露 LaTeX；但 AI 摘要和其他直接读解读 JSON 的地方会拿到原文。
- 改动：`studio/interpret/_common.py`（新 `plain_math`，`_B.out()` 统一把解读里所有 $…$ 换成 Unicode：$\sigma_z$ → σ_z，$\pm 3\sigma_z$ → ±3σ_z，$\sigma_{\bar{x}}$ → σₓ̄）。这样 _control.py 里 Laney、EWMA（tests_text 进解读时）、CUSUM 的 8 处，以及以后新写的同类文字都覆盖到了，不用改那几行（CUSUM 那行属于第 5 条，由另一组改）。
- 验证：`Item45NoLatexInInterpretation`：Laney U′、EWMA、CUSUM 三张图的中英文解读里都没有 “$” 和 “\sigma”。

## 46【轻】很小的数显示成 0.0%；比例上界写“不超过 1”
- 改动：百分数见第 40 条（pct_text 也用在估计参数页的 P(CARL₀ 低于)）；`studio/api.py::range_text`：下界极小、上界为 1 − 1e-9 时写“须在 0 和 1 之间（不含端点）”。
- 验证：`Item46RangeText`：p₀ = 1 的报错，前“假设比例 p₀ 须大于 0、不超过 1” → 后“须在 0 和 1 之间（不含端点）”。

## 全量测试
`cd spc-lab && OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 python3 -m unittest discover -s tests -q` → Ran 1686 tests，OK（skipped=15）。改过的 JS（sim.js、cmp.js、health.js、explainability.js、i18n.js）都过了 `node --check`，新加的 i18n 规则用 node 跑过英文译文。
