# F22 核心算法复核修复记录（分支 claude/f22-algo，基于 claude/ui-alignment）

依据：/tmp/review-algo/findings.md（严重 1、中 6、轻 10）。复核脚本改指向本工作树后在 /tmp/f22s/ 重跑核对。
回归测试集中在 `spc-lab/tests/test_f22_algo.py`（类名按条目编号）。

## 严重

### S1 估计参数模式 PCA 主成分数与控制限对不上
- 改动：`engine/estimated.py` 新增 `_fix_components`：逐份循环途径的 PCA 图先按真实协方差选出 a，再把 a 固定为 `n_components` 传给每份第一阶段估计建的图（AARL 调整限、独立验证也用同一个 a），结果说明里写明 a。
- 验证：`TestS1PCAEstimatedComponents`；t11：等相关 p=4、m=400、默认 PCA（spe、相关阵）AARL₀ **2288 → 188.1**（目标 200，截尾 11% → 0）；stat=max **164 → 206**；AR 型相关 179 不变。

## 中

### M1 输出统一 6 位有效数字
- 改动：`stats/_util.py` 的 `r()` 默认改为 15 位有效数字（完整双精度），新增 `fmt_res(v, res)` 按分辨率决定小数位；`static/common.js` 新增 `fmtRes`、`resOf`，`fmt` 对 1e5–1e15 的非整数改为 10 位有效数字（不再 4 位科学计数法）；`cc.js` 的坐标刻度、UCL/CL/LCL 标签、点的数值、估计值表中心线、重算记录按数据尺度显示；`ux.js` 悬停提示用图的分辨率；`interpret/_control.py` 中心线按 σ 尺度写。
- 验证：`TestM1OutputPrecision`；125000 ± 0.01：UCL **125000.0 → 125000.035…（与真值差 < 1e-7）**；125.0034 ± 0.002：点与原始数据一致（以前量化到 0.001）、t 检验区间与手算一致；JS：`fmt(125000.035)` **"1.250e+5" → "125000.035"**。

### M2 AARL 调整限在同一批样本上求出
- 改动：`engine/estimated.py` 新增 `_validate_adjusted`（全新随机流 VAL_PURPOSE 的第一阶段样本、同一个 h；精确途径 Shewhart 20000 份、马尔可夫链 max(B,2000) 份、模拟/逐份途径 B 份），结果 `validation` 字段和说明给出独立验证 AARL₀ ± SE（GICP 给 P(CARL<阈值) ± SE）；精确途径 Shewhart 的调整限改用 20000 份样本求出（`fit_reps`）。`sim.js` 加独立验证表、改说法为“在模拟精度内大致一致”；`interpret/_basic.py` 的检查项和注意事项改为引用独立验证值。
- 验证：`TestM2AdjustedLimitsValidation`；Shewhart、m=50、σ 用 sd、std 精度：以前显示 370.0、独立验证 345.0；现在 h **2.850 → 2.866**，独立验证 **369.4 ± 4.0**；GICP 独立验证 P = 0.098（目标 0.10）。

### M3 机器学习图标称 ARL₀ 不可靠
- 改动：`charts/ml_calib.py` 新增 `arl0_spread`（外层自助：重抽保留样本，同一个 h 下重算 ARL₀，λ=1 闭式、λ<1 自助路径，块自助保留相关）和 `score_sup_probe`（远离数据处的异常分，近似上确界）；`studio/ml_api.py` 结果加 `arl0_spread`、`score_sup`，说明写明 10%–90% 范围、低于目标一半的比例、“重抽抽不到样本外的尾部，真实范围通常更宽”、保留样本建议 ≥ 10 倍目标；λ<1 时同样提示；h ≥ 异常分上界时提示“几乎不会报警”。`mlcc.js` 表格加一行。
- 验证：`TestM3MLNominalARLUncertainty`；二维正态 ρ=0.6、第一阶段 500 行、目标 370：kNN 范围 142–190326（中位 380），孤立森林 168–1748，kNN λ=0.2 215–2062（以前无提示）；孤立森林小样本 h=0.795 > 上界 0.758 时给出警告。
- 局限：外层自助仍偏乐观（复核里 kNN λ=0.2 系统偏低 40%，自助法本身抽不到真实右尾），文字已如实说明。

### M4 Johnson SB 尾部低估、单侧规格超出支撑报错
- 改动：`stats/johnson.py` 记录各侧无界的最好候选（`alternatives`）；`stats/capability.py` 新增 `_johnson_tail_guard`：选中有界族而规格限落在样本极端尾部（超过 1−2/n 分位数）以外时，改用该侧无界、正态性检验可接受的候选并说明；仍在有界端点以外时不再报错、也不写 0 ppm，该侧 ppm 与指数给 None（`unestimable`），解读标题改为“尾部无法估计”。
- 验证：`TestM4JohnsonTail`；t17：gamma(2)、n=200、USL=9、20 次：报错 **2 → 0**；ppm 估计/真实 10%/50%/90% 分位数 **0.01/1.3/2.5 → 1.01/2.33/5.13**（偏保守）；2 次给出“无法估计”。

### M5 Mann–Whitney 全部相同、kendall_tau_b n=2 除以 0
- 改动：`stats/hypothesis.py` 方差为 0 时报可读的 StatsError；`stats/msa.py` 的 `kendall_tau_b` n=2 时略去含 n−2 的项、n<2 返回空。
- 验证：`TestM5DegenerateRankTests`：`mann_whitney([1,1,1],[1,1])` **ZeroDivisionError → StatsError**；`kendall_tau_b` n=2 得 τ=1、Var(S)=1。

### M6 校准验证只用 2000 次
- 改动：`engine/calibrate.py`：二分法独立验证次数不少于最后一轮校准，未达精度时剩余预算全部用于验证（默认 26000 次）；说明里同时写出校准估计与独立验证估计及各自含义；随机逼近验证至少用预算的 1/4（10000 次）。
- 验证：`TestM6CalibrationValidationSize`；CUSUM k=0.5：**355.8 ± 7.6 → 369.0 ± 2.3**；EWMA λ=0.1：**360.3 ± 8.1 → 371.2 ± 2.3**；RM 验证 SE **≈8 → ≈3.7**。

## 轻

1. **χ²/F/β 小概率分位数**：`stats/dist.py` 的 `_invert` 改相对容差并在 log x 上二分；`f_cdf` 改用直接的 I_x(d1/2, d2/2)；`beta_ppf` 改相对容差。`TestL1L2QuantilePrecision`：chi2_ppf(1e-8,1) cdf 误差 **−5.8% → < 1e-9**；chi2_ppf(1e-12,2) **+1.1% → < 1e-9**；f_ppf(1e-6,1,1000) **+3.5% → < 1e-8**；beta_ppf(1e-6,0.5,0.5) 8e-5 → 1e-15。
2. **t 下尾**：下尾直接对 cdf 求反。t_ppf(1e-8,5) 相对误差 **1.06e-8 → < 1e-10**（同一测试）。
3. **var_two 两组各 2 个值**：Brown–Forsythe 算不出时只省略它（`levene` 给 None 和原因），F 检验照常。`TestL3VarTwoTiny`。
4. **显示的 ARL₀ 与画法同口径**：`stats/control_ext.py` 新增 `ewma_arl_time`（时变限马尔可夫链）和 `cusum_arl_markov`（含 FIR 起点）；EWMA 图 λ=0.05、L=2.6 **483 → 450.9**（复核蒙特卡洛 451）；CUSUM h=5 **Siegmund 469 → 465.4**（文献 465）；参数已知、正态独立的 T² 用精确 χ² 分位数（`engine/calibrate.py` `exact_known_h`，`simulate._calibrate_h` 与估计参数模式 `_eval_stack` 同用）：h **14.850 → 14.8603**。`TestL4DisplayedARLMatchesDrawnChart`。
5. **非参数图估计 θ₀**：`control_ext.nonparametric_chart` 新增 `alpha_theta_estimated`（符号图用 Beta-二项分布精确算出，对连续分布与分布无关；Wilcoxon 按正态模拟近似）；`cc.js` 估计值表加一行；`interpret/_control.py` 改为“用前 m 个子组估计目标中位数 θ₀”、“只用 m 个子组估计 θ₀”，注意事项给出数值。`TestL5NonparametricEstimatedTheta`：20 个子组、n=10：显示 0.00195，计入 θ₀ 误差后 **0.00242**（复核模拟 0.00300 ± 0.0006）。
6. **PCA 监控**：`stats/multivariate.py` 给了参考行数时参考行改用第一阶段 Beta 限（新字段 `ucl_t2_ref`），并加 `notes`：限值是近似的、重特征值附近误报率偏离名义值；`msa.js` 参考段画第一阶段限、列出两种限和说明。`TestL6PCAMonitorReferenceRows`。
7. **AARL 标准误偏小**：调整限独立验证说明和估计参数解读的注意事项写明 CARL 尾部重、SE 偏小，并给出复核例子（528.8 ± 14.8 vs 576.8），建议看中位数和分位数（`interpret/_basic.py`）。未改统计量本身（样本 SE 的偏小是 CARL 分布的性质）。
8. **正态性检验把小尺度数据当常数**：`stats/normality.py`、`stats/johnson.py` 改为按浮点精度（64·eps·|x|）判断常数，并先减中位数再算。`TestL8NormalityTinyScale`：1e9 + 1e-4·z 的 W、A² 与 z 本身一致（以前报“全部相同”）。
9. **非正态能力尾部 ppm 无区间**：`stats/capability_ext.py` 新增 `_boot_tail`：同一分布族重抽重拟合的 90% 自助区间（ppm 与 Ppk，约 1 秒预算），并写明不含选分布本身的不确定性；`quality.js` 显示。`TestL9NonnormalTailInterval`：lognormal(0,0.5)、n=300、USL=6：点估计 37.7 ppm，区间约 5–175。
10. **大参数偏慢**：`dist.chi2_ppf` 大自由度时用 Wilson–Hilferty 起点 + 牛顿迭代：chi2_ppf(0.5, 1e7) **3.7–5.3 秒 → 0.33 秒**。`TestL10LargeDfSpeed`。p=10、λ=0.05 的 MEWMA 蒙特卡洛校准（38 秒）未改（界面有进度，复核认为可接受）。

## 有意改变行为而更新的旧测试
- `tests/test_algo_fixes.py::EstimatedModeDisplay`：Shewhart AARL 调整限改用 20000 份样本求出后，表中 40 份样本上的 AARL₀ 不再按构造等于目标，改断言独立验证值。
- `tests/test_estimated_jobs.py::test_adjusted_limits_not_claimed_as_validation`：注意事项改为引用独立验证值。
- `tests/test_markov_mv.py::test_unsupported_cases_keep_message`：T² 参数已知时改用精确 χ² 分位数，不再报“不支持”。

## 全量测试
`OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 python3 -m unittest discover -s tests -q`：1682 个测试通过（跳过 15 个），约 470 秒；新增回归测试 28 个（tests/test_f22_algo.py）。改动的 JS 都通过 `node --check`。
