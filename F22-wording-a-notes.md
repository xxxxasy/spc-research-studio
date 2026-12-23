# F22 结果与措辞修正 A（复查第 1–33 条）

分支 `claude/f22-wording-a`（从 `claude/ui-alignment` 拉出）。回归测试集中在 `spc-lab/tests/test_f22_wording_a.py`（32 条，测试名里的数字就是条目号），例子取自复查脚本 t1–t23。
复现脚本的本工作区版本在 `/tmp/f22w/`（只把路径改到本工作区）。

## 一、质量控制图页

| 条 | 改了什么（文件） | 怎么验证（测试；前 → 后） |
|---|---|---|
| 1 严重 | `studio/cc_api.py`：读数据列的条件加上 `zmr` | `test_01_zmr_computes`；量具 R&R 按 part 画 Z-MR：`TypeError: len() of unsized object`（500）→ 正常出 Z、MR 两个面板 |
| 2 | `interpret/_control.py`：新增 `_panel_kind` / `_side` / `_meaning`，按位置图 / 离散度图（R、S、MR、GV）/ 计数图（P、NP、U、C）/ 稀有事件图（G、T）和偏离方向写“可能的含义” | `test_02_dispersion_rule_meaning`；光刻线宽 X̄-S：“子组标准差图 规则 2 …过程均值可能已经偏移” → “…可能的含义：组内波动可能已经持续变大/变小” |
| 3 | `stats/control_ext.py`：`_prob_rule1`，G 图（概率限）、T 图的规则 1 文字 | `test_03_g_t_probability_rule1`；“1 个点落在 3σ 控制限外” → “1 个点超出概率控制限（几何分布 / 指数分布，α = 0.0027）” |
| 4 | `interpret/_control.py`：MR 单图、CUSUM 的中心线检查项分开写 | `test_04_mr_and_cusum_centre_lines`；MR：“中心线 0.451，σ = 1.035” → “中心线 MR̄ = 1.1679（σ = MR̄ / 1.128 = 1.035；过程均值 0.451 不画在这张图上）”；CUSUM：→ “目标值 μ₀ = 0.451 …；C⁺ / −C⁻ 图的中心线为 0” |
| 5 | `stats/control_ext.py` `_cusum_rule_text`（单值 σ、子组 σ/√n，并给出数据单位的 H）；`interpret/_control.py` CUSUM 参数句、标题和检查项按“连续高于 H 的段”计数 | `test_05_cusum_units_and_segments`；“k = 0.5、h = 4（σ_x̄ 单位）”“共有 71 处超出控制限” → “k = 0.5、h = 4（以 σ 为单位；折算到数据单位 K = 0.5175、H = 4.1402）”“CUSUM 在第 17 点首次报警…共有 12 段连续高于 H 的区间（合计 71 个点；报警后累积和不会自动归零…）”；子组数据写“以子组均值的标准差 σ_x̄ = σ/√n 为单位” |
| 6 | `stats/control_ext.py` I-MR-R/S 的 `sigma_method` 文字；`interpret/_control.py` 检查项与发现 | `test_06_imr_r_sigma_names`；“σ = 0.0052（子组均值的 MR̄ / 1.128（组间/组内合成））” → “子组均值图：中心线 10.0056，σ_x̄ = 0.0052（子组均值的 MR̄ / 1.128，即子组均值本身的标准差）”；组间 σ ≈ 0 时写“本例组间波动可以忽略，普通 X̄-R / X̄-S 图即可” |
| 7 | `interpret/_control.py` T² 子组图贡献 | `test_07_t2_contributions_not_percent`；“pressure（64%）、temperature（39%）、flow（-3%）” → “子组 64 的 T² = 14.818，各变量的贡献项：pressure 9.503、temperature 5.811、flow -0.496”，并说明相加等于 T²、可以为负、可用 MYT 分解 |
| 8 | `interpret/_control.py` 无信号标题 | `test_08_no_signal_is_not_proof`；“…可以认为过程处于统计受控状态” → “没有发现失控信号：…这只说明没有发现失控的证据，不能证明过程受控。”；只有离散度面板（MR 单图、GV）时 → “离散度没有失控信号…过程位置（均值）请另看均值图” |
| 9 | `stats/control.py` `pareto` 返回 `n_rows / n_blank / n_count_missing`；`interpret/_control.py` | `test_09_pareto_blank_rows`；新增检查项“原始 1200 行，其中 1040 行类别为空，未计入；实际统计 160 行”和一半以上为空时的提醒；只有 3 类时标题 → “只有 3 类，要用到前 3 类才达到 80%，谈不上“少数关键类”” |
| 10 | `interpret/_control.py`：`_lbls(unit=…)`、`_at()`，标题、报警计数、ARL 提示、第一阶段句子按“子组 / 点” | `test_10_11_subgroup_unit_and_lag1`；“平均约每 91.8 个点误报一次” → “…91.8 个子组…”；“其中子组有 0 个异常” → “第一阶段有 0 个子组报警；之后的第二阶段（监控）有 2 个子组报警” |
| 11 | 同上，自相关提示 | 同上；“一阶自相关 0.4” → “子组均值的一阶自相关 0.4（25 个子组）” |
| 12 | 部分：行为不变（只丢弃单值子组，因为 2 个值仍能估计组内波动）；`static/index.html` 选项改为“丢弃只有 1 个值的子组（结果里会列出）”，`i18n.js` 同步；2 个值的最后一组在注意事项里说明为什么保留 | `test_12_partial_wording` |
| 13 | `interpret/_control.py` Wilcoxon 图把零差和平局分开写；GV 图注意事项改说 \|S\| 的控制限 | `test_13_…`；“（本次去掉了 2 个）” → “等于目标值的观测（零差）不计…（本次 2 个）；绝对差相同的观测（平局）…（本次没有平局）”；GV：“T² 的控制限误差很大” → “\|S\| 的控制限用的是均值 ± 3 倍标准差的近似…” |

## 二、假设检验

| 条 | 改了什么 | 怎么验证 |
|---|---|---|
| 14 | `stats/hypothesis.py`：`_result` 增加 `hypothesis_en`、`statistic.name_en`，各检验都给英文；`interpret/_basic.py` 英文用它们；Mann-Whitney / ANOVA / Levene 的结论按方向写；`static/analysis.js` 英文界面用 `name_en` | `test_14_english_has_no_chinese`（符号、Wilcoxon、MW、ANOVA、Levene、配对 t、双比例的英文解读里没有中文）；MW 英文 “not enough evidence of a difference” → “…values in “a” tend to be larger than in “b”” |
| 15 | `stats/hypothesis.py`：新增 `_hl_one_ci`（Walsh 平均次序统计量，n ≤ 50 精确、否则正态近似带连续性校正）；Mann-Whitney 用两组间差值的次序统计量（两组 ≤ 50 用精确 U 分布）；报告 `ci`、`ci_conf`（实际达到）、`ci_method`；n > 2000 / n₁n₂ > 4e6 时标签改为“样本中位数（数据太多，没有计算 Hodges–Lehmann 估计和它的置信区间）” | `test_15_hl_confidence_intervals`：与穷举 2⁹ 种符号的零分布独立核对端点和实际置信度；区间与检验对偶（端点内侧 p > 0.05、外侧 ≤ 0.05）；另做了 2000 次 t₅ 样本的覆盖率模拟 0.952 |
| 16 | `stats/hypothesis.py`：n ≤ 50 有结时改用平均秩的条件精确分布（不再用正态近似），返回 `n_ties`；`interpret/_basic.py` 写零差个数、零差过半警告、配对时写“配对差值的位置” | `test_16_wilcoxon_zero_pairs_and_ties`；新增“原始 20 对，12 对差值为 0，已去掉，检验用 n = 8”“一半以上…”；方法 “正态近似” → “精确（有结：按平均秩的条件分布）” |
| 17 | `stats/hypothesis.py`：se₀ = 0 时统计量值为 None、名称注明无定义；Fisher 为准时 z 的名称注明“仅供参考”；`analysis.js` 显示“—（无定义）” | `test_17_prop_two_statistic`；“统计量 z = 0” → “统计量 z（无定义…）：—（无定义）” |
| 18 | `interpret/_basic.py` 两组检验写明第 1 / 2 组是谁 | `test_18_group_names`；新增“第 1 组（μ₁）=「a」，第 2 组（μ₂）=「b」。” |
| 19 | `interpret/_basic.py` `_ci_digits` / `_fx`：区间宽度保留 2 位有效数字、至少 3 位小数（只在假设检验解读里用，没动公共的 `_f`） | `test_19_ci_digits`；“10.003 到 10.008” → “10.0032 到 10.0079”（与结果表一致） |
| 20 | `_df_txt`、`_n_txt` | `test_20_21_…`；“自由度 [24, 100]” → “(24, 100)”；“各组 n = 5, 5, …” → “25 组，每组 n = 5” |
| 21 | `hypothesis.py` Levene / ANOVA 的 H₁；`_basic.py` 多组时的检验力说法 | 同上；“至少有一组不同（可能是样本太少）” → “至少有一组方差不同（各组最少只有 5 个，检验力有限）” |
| 22 | 置信度统一 2 位小数；MW 原假设改为 P(X > Y) = P(X < Y) | `test_22_…`；“95.1338% 置信区间” → “95.13% 置信区间（实际达到的置信度）”；MW “H₀: 两组分布位置相同” → “H₀: P(X > Y) = P(X < Y)（…两组形状相同时等价于位置相同）” |
| 23 | `_basic.py` 单比例 0 事件的单侧下界 | `test_23_zero_events_lower_bound`；新增“样本中没有事件，下界只能取 0：数据不支持比例大于 0.1。” |

## 三、正态性、能力、容差、非正态能力

| 条 | 改了什么 | 怎么验证 |
|---|---|---|
| 24 严重 | `interpret/_basic.py` 正态性：SW、AD 检查项按是否拒绝分别写；小样本注意事项按是否拒绝分别写 | `test_24_normality_rejected_check_text`；x = [1, 1.2, 1.1, 5, 1.05]：✗“Shapiro-Wilk p < 0.001（≥ 0.05：没有拒绝正态）” → ✗“Shapiro-Wilk p < 0.001（< 0.05：拒绝正态）”；注意事项“…“没有拒绝”不等于证明是正态” → “…拒绝正态可能只是一两个极端值造成的…” |
| 25 | `stats/capability.py` `_singleton_labels`，`subgroups` 增加 `singletons / singleton_labels` 和 notes；`interpret/_basic.py` `_confirm`：标题和 Cpk/Ppk 检查项看置信下限；n < 30 时达标也用中性标记 | `test_25_…`；单值子组：新增“有 1 个子组只有 1 个值（子组 3）…不参与组内 σ”；35 个点：“过程能力很好：Cpk = 2.04” → “过程能力达标：Cpk = 2.04（点估计在“很好”档），95% 置信下限 1.41，可以确认 ≥ 1.33，不能确认 ≥ 1.67”；n = 5 单侧：✓ → 中性 |
| 26 | `studio/quality_interpret.py` 容差区间：AD 拒绝时标题改口；单侧写“不超过 / 不低于” | `test_26_tolerance_rejected_normality`；“按正态分布，有 95% 的把握至少 99% 的个体落在 ≤ 5.1042 内” → “数据不像正态（AD p = 0.030），正态容差区间（99% 的个体不超过 5.1042）不可信；非参数区间需要至少 299 个数据，现在不够。” |
| 27 | `quality_interpret.py` 非正态能力 | `test_27_nonnormal_no_p`；“AD = 0.164，—” → “…没有可用的 AD p 值（三参数分布的参数是从数据估计的…）”；“按3 参数” → “按 3 参数” |

## 四、多元与测量

| 条 | 改了什么 | 怎么验证 |
|---|---|---|
| 28 严重 | `interpret/_quality.py`：`_binom_upper` / `_excess` 按二项分布算“这么多或更多超限”的概率分档（< 0.01 明显偏多，< 0.05 偏多）；没偏多也只写“不能证明受控”；第二阶段参考段检查和 PCA 用同一口径（PCA 用联合概率 1 − (1 − α)²） | `test_28_t2_phase1_excess`、`test_28b_…`；三变量示例：“7 个点超出控制限，与随机误报的预计数（约 3.2 个）相当，可视为受控”（good）→ “7 个点超出控制限，多于随机误报的预计数（约 3.2 个；随机误报时出现这么多或更多的概率 P ≈ 0.047），可能有特殊原因，请逐个查看报警点”（warn） |
| 29 | `interpret/_quality.py` 交叉 R&R：两个口径不同档时标题同时写；“勉强”用中性标记；“下一步”按是否全部为“好”分开写 | `test_29_gauge_both_bases`；“测量系统可以接受：量具 R&R 占 2.2%（%公差）” → “按 %公差 2.2% 可以接受（判断零件合格与否）；按 %研究变异 23.6% 勉强，用于过程控制（区分零件）需谨慎”；✓“%研究变异 = 23.6%” → 中性 |
| 30 | `stats/msa.py` 嵌套 R&R 返回 `crossed_like`（每名操作员的零件编号完全相同）；`quality_interpret.py` 给 ✗ 检查项和注意事项，提示改用交叉型。没有直接拒绝：嵌套设计允许在操作员内重新编号 | `test_30_nested_on_crossed_data` |
| 31 | `stats/multivariate.py` 增加 `lead_count_new`（只数新观测的报警）；标题写“第 628 行”（有标签列时写标签） | `test_31_t2_phase2_counts`；“第一次在 628”“flow（5/12 次）” → “第一次在第 628 行”“新观测的 11 次报警中…「flow」（5/11 次）” |
| 32 | `interpret/_quality.py` GLM 发现栏加“原始 N 行、缺失 k 行、有效 n”；`stats/glm.py` 去掉缺失后只剩 1 个水平时的报错 | `test_32_…`；报错“因子「txt」只有 1 个水平” → “去掉缺失值后（3 行中去掉了 1 行），因子「txt」只剩 1 个水平（「a」），无法比较；原数据里有 2 个水平” |
| 33 | `quality_interpret.py` 属性一致性：标题写样品数和一致率的 CI，样品 < 30 时降为 warn 并提醒 | `test_33_attribute_few_samples`；“Fleiss κ = 1，很好；完全一致的样品占 100%。” → “属性一致性（所有检验员 vs 标准，10 个样品）：…完全一致的样品占 100%（95% 置信区间 69.2%–100%）；样品太少，“很好”只是这批样品上的结果。” |

## 改动的现有测试

- `tests/test_interp_fixes.py::test_enough_points_in_control`：原来断言标题里有“统计受控状态”，按第 8 条有意改掉，改为断言“没有发现失控信号”“不能证明过程受控”。

## 没做 / 留给别人的

- 第 43 条（常数列被说成“样本太少”）属于 34–46 那一组，没动；它和第 24 条在同一个函数 `interpret/_basic.py::normality` 里，合并时注意。
- 第 12 条只改了名称和说明，没有改成“丢弃所有不完整的子组”。
- Mann-Whitney 有结时仍用正态近似（只给 Wilcoxon 加了有结的条件精确分布）；另一位负责 Mann-Whitney 崩溃的修复也改 `stats/hypothesis.py::mann_whitney`，合并时可能有冲突。
