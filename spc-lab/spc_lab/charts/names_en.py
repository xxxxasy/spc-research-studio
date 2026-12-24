"""控制图库的英文界面文字：图名、适用场景、说明、出处和参数名。

登记表（各图类的 title、detects、note、reference、Param.label / help）按中文写；英文界面要的英文在这里按中文原文查。
Chart.describe() 据此补上 title_en、detects_en、note_en、reference_en 和每个参数的 label_en / help_en，
phase1_api._display(en=True) 用 title_en 拼英文图名。本机插件和自定义统计量没有登记英文时，英文界面沿用原名。
"""
from __future__ import annotations

from typing import Any, Dict

EN: Dict[str, str] = {
    # ---------------------------------------------------------------- 图名
    "Shewhart 个体值图": "Shewhart individuals chart",
    "Shewhart + 西方电气判异规则": "Shewhart + Western Electric rules",
    "移动极差图（MR）": "Moving range chart (MR)",
    "EWMA 指数加权移动平均图": "EWMA chart (exponentially weighted moving average)",
    "CUSUM 累积和图（双侧）": "CUSUM chart (two-sided)",
    "自适应 EWMA（AEWMA）": "Adaptive EWMA (AEWMA)",
    "GLR 广义似然比图（均值，窗口）": "GLR chart (generalized likelihood ratio, mean, windowed)",
    "EWMS 指数加权均方图（波动）": "EWMS chart (exponentially weighted mean square, variability)",
    "尺度 CUSUM（波动）": "Scale CUSUM (variability)",
    "Hotelling T² 图": "Hotelling T² chart",
    "MEWMA 多元指数加权移动平均图": "MEWMA chart (multivariate EWMA)",
    "MCUSUM 多元累积和图（Crosier）": "MCUSUM chart (multivariate CUSUM, Crosier)",
    "MC1 多元累积和图（Pignatiello–Runger）": "MC1 chart (multivariate CUSUM, Pignatiello–Runger)",
    "PCA 主成分监控（T² / SPE）": "PCA monitoring (T² / SPE)",
    "k 近邻距离图（kNN）": "k-nearest-neighbour distance chart (kNN)",
    "核密度估计图（KDE）": "Kernel density estimation chart (KDE)",
    "孤立森林图（iForest）": "Isolation forest chart (iForest)",
    "支持向量数据描述图（SVDD / ν-OCSVM / K 图）": "Support vector data description chart (SVDD / ν-OCSVM / K chart)",
    "自编码器重构误差图": "Autoencoder reconstruction-error chart",
    "随机森林分类图（人工对照）": "Random-forest classifier chart (artificial contrast)",
    "核主成分分析图（KPCA T² / SPE）": "Kernel PCA chart (KPCA T² / SPE)",
    "深度自编码器重构误差图（多层 / 时间窗口）": "Deep autoencoder reconstruction-error chart (multi-layer / time window)",
    "自定义神经网络控制图（结构编辑器）": "Custom neural-network chart (structure editor)",
    "组 Lasso 稀疏输入自编码器（可解释）": "Group-lasso sparse-input autoencoder (interpretable)",
    "变量注意力预测器（可解释）": "Variable-attention predictor (interpretable)",
    # ---------------------------------------------------------------- 适用场景（detects）
    "大幅均值偏移": "large mean shifts",
    "中等均值偏移、局部模式": "moderate mean shifts and local patterns",
    "波动增大": "increased variability",
    "小到中等均值偏移": "small to moderate mean shifts",
    "小偏移和大偏移兼顾": "both small and large shifts",
    "未知大小的均值偏移": "mean shifts of unknown size",
    "波动增大或减小": "increased or decreased variability",
    "标准差变为 σ₁ 倍": "the standard deviation changing by a factor σ₁",
    "多元大幅偏移": "large multivariate shifts",
    "多元小到中等偏移": "small to moderate multivariate shifts",
    "高维相关数据中的偏移；SPE 对破坏相关结构的异常敏感":
        "shifts in high-dimensional correlated data; SPE is sensitive to anomalies that break the correlation structure",
    "任意形状在控区域外的偏离": "departures outside an in-control region of any shape",
    "落在低密度区域的观测": "observations in low-density regions",
    "容易被随机切分孤立的异常观测": "anomalous observations that random splits isolate easily",
    "落在在控数据最小包围超球之外的观测": "observations outside the smallest hypersphere enclosing the in-control data",
    "破坏变量间（非线性）关系的偏离": "departures that break (nonlinear) relations between variables",
    "任意方向的偏离；marginal 对照对变量间相关结构被打破尤其敏感":
        "departures in any direction; the marginal contrast is especially sensitive to a broken correlation structure",
    "非线性相关结构中的偏移；SPE 对破坏（非线性）相关关系的异常敏感":
        "shifts in a nonlinear correlation structure; SPE is sensitive to anomalies that break (nonlinear) relations",
    "破坏变量间或前后时刻间（非线性）关系的偏离；时间窗口版对自相关、方差和形状变化也敏感":
        "departures that break (nonlinear) relations between variables or between time points; the time-window version is "
        "also sensitive to changes in autocorrelation, variance and shape",
    "随网络结构而定：自编码器针对变量间 / 前后时刻关系的破坏，一步预测针对动态（自相关）结构的变化":
        "depends on the network: an autoencoder targets broken relations between variables / time points, a one-step "
        "predictor targets changes in the dynamic (autocorrelation) structure",
    "破坏变量间关系的偏离；同时给出网络实际用到的变量":
        "departures that break relations between variables; also shows which variables the network actually uses",
    "破坏变量间关系的偏离；注意力矩阵给出预测每个变量时依赖的其他变量":
        "departures that break relations between variables; the attention matrix shows which other variables each "
        "prediction relies on",
    # ---------------------------------------------------------------- 说明（note）
    "stat = |y|。控制限 h=3 时在控 ARL₀ = 370.4（正态）。": "stat = |y|. With limit h = 3 the in-control ARL₀ = 370.4 (normal).",
    "把三条区域规则按 h/3 缩放，便于校准：规则 1 一点超出 h；规则 2 连续 3 点中 2 点在同侧超出 2h/3；规则 3 连续 5 点中 4 点在同侧超出 h/3；"
    "规则 4（可选）连续 run 点在中心线同侧，不随 h 缩放。h=3 且四条规则全开时在控 ARL₀ ≈ 91.75。":
        "The three zone rules are scaled by h/3 so the chart can be calibrated: rule 1, one point beyond h; rule 2, 2 of 3 "
        "consecutive points beyond 2h/3 on the same side; rule 3, 4 of 5 consecutive points beyond h/3 on the same side; "
        "rule 4 (optional), run consecutive points on one side of the centre line, not scaled with h. With h = 3 and all "
        "four rules on, the in-control ARL₀ ≈ 91.75.",
    "stat = |y_t − y_{t−1}|（第 1 个点为 0）。传统控制限 3.267·MR̄ ≈ 3.686σ。":
        "stat = |y_t − y_{t−1}| (0 for the first point). The classical limit 3.267·MR̄ ≈ 3.686σ.",
    "z_t = λy_t + (1−λ)z_{t−1}，stat = |z_t|/σ_z。λ 越小对小偏移越敏感。":
        "z_t = λy_t + (1−λ)z_{t−1}, stat = |z_t|/σ_z. The smaller λ, the more sensitive to small shifts.",
    "C⁺ = max(0, C⁺+y−k)，C⁻ = max(0, C⁻−y−k)，stat = max(C⁺, C⁻)。k 约取要检测偏移的一半。":
        "C⁺ = max(0, C⁺+y−k), C⁻ = max(0, C⁻−y−k), stat = max(C⁺, C⁻). Take k at about half the shift to detect.",
    "e_t = y_t − z_{t−1}，z_t = z_{t−1} + φ(e_t)，φ 为 Huber 型得分：|e| ≤ k 时 λe，否则 e ∓ (1−λ)k。误差小时像 EWMA，误差大时像 Shewhart。"
    "k=0 即 Shewhart，k 很大即 EWMA。":
        "e_t = y_t − z_{t−1}, z_t = z_{t−1} + φ(e_t), with a Huber-type score φ: λe when |e| ≤ k, otherwise e ∓ (1−λ)k. "
        "It behaves like EWMA for small errors and like Shewhart for large ones; k = 0 gives Shewhart, a very large k gives EWMA.",
    "在控参数已知时，对最近 window 个可能的变点取似然比最大值：stat = max_j S_j²/(2j)，S_j 为最近 j 个观测之和。不用事先指定偏移大小。":
        "With known in-control parameters, the likelihood ratio is maximised over the last window possible change points: "
        "stat = max_j S_j²/(2j), where S_j is the sum of the last j observations. No shift size has to be specified.",
    "S²_t = λy_t² + (1−λ)S²_{t−1}，S²_0 = 1。stat 取 ln S²_t（upper）、−ln S²_t（lower）或 |ln S²_t|（two）。均值偏移也会抬高 S²，需与均值图配合解读。":
        "S²_t = λy_t² + (1−λ)S²_{t−1}, S²_0 = 1. stat is ln S²_t (upper), −ln S²_t (lower) or |ln S²_t| (two). A mean "
        "shift also raises S², so read it together with a chart for the mean.",
    "基于正态方差似然比：σ₁>1 时 S = max(0, S + y² − k)，σ₁<1 时 S = max(0, S + k − y²)，k = σ₁²·ln(σ₁²)/(σ₁²−1)。":
        "Based on the normal variance likelihood ratio: S = max(0, S + y² − k) for σ₁ > 1, S = max(0, S + k − y²) for "
        "σ₁ < 1, with k = σ₁²·ln(σ₁²)/(σ₁²−1).",
    "T² = (x−μ)ᵀΣ⁻¹(x−μ)。参数已知时在控 T² ~ χ²_p，控制限取 χ²_p 上 1/ARL₀ 分位数即得精确 ARL₀。":
        "T² = (x−μ)ᵀΣ⁻¹(x−μ). With known parameters the in-control T² ~ χ²_p, so the upper 1/ARL₀ quantile of χ²_p "
        "gives the exact ARL₀.",
    "z_t = λ(x_t−μ) + (1−λ)z_{t−1}，stat = z_tᵀΣ_z⁻¹z_t，Σ_z = λ/(2−λ)·Σ（稳态）或乘以 1−(1−λ)^{2t}（时变）。":
        "z_t = λ(x_t−μ) + (1−λ)z_{t−1}, stat = z_tᵀΣ_z⁻¹z_t, Σ_z = λ/(2−λ)·Σ (steady state) or multiplied by "
        "1−(1−λ)^{2t} (time-varying).",
    "C_t = ‖S_{t−1} + x_t − μ‖_Σ；C_t ≤ k 时 S_t = 0，否则 S_t = (S_{t−1} + x_t − μ)(1 − k/C_t)；stat = ‖S_t‖_Σ。k 约取要检测偏移（马氏距离）的一半。":
        "C_t = ‖S_{t−1} + x_t − μ‖_Σ; S_t = 0 if C_t ≤ k, otherwise S_t = (S_{t−1} + x_t − μ)(1 − k/C_t); "
        "stat = ‖S_t‖_Σ. Take k at about half the shift to detect (Mahalanobis distance).",
    "自上次归零以来累计 n_t 个观测之和 C_t，stat = max(0, ‖C_t‖_Σ − k·n_t)；stat 为 0 时下一步重新开始累计。":
        "C_t is the sum of the n_t observations since the last reset, stat = max(0, ‖C_t‖_Σ − k·n_t); when stat is 0 "
        "the sum restarts at the next step.",
    "由在控协方差做主成分分解，保留前 a 个主成分：T²_PCA = Σ t_i²/λ_i，SPE = ‖x−μ−PPᵀ(x−μ)‖²。stat=max 把两部分都换算成在控尾概率再取较极端者："
    "−ln P(χ²_a > T²) 与 −ln P(gχ²_ν > SPE)，SPE 用 Box (1954) 近似 g = θ₂/θ₁、ν = θ₁²/θ₂（θ_j 为舍弃特征值的 j 次方和），然后整体校准。"
    "a 设为 0 时按累计方差比例 var_explained 自动选择。第 a 与第 a+1 个特征值相等（重特征值）时，整块一起保留（若会用满全部方向则整块舍弃），使结果与数值库无关。":
        "Principal components of the in-control covariance, keeping the first a: T²_PCA = Σ t_i²/λ_i, "
        "SPE = ‖x−μ−PPᵀ(x−μ)‖². stat = max converts both to in-control tail probabilities and takes the more extreme: "
        "−ln P(χ²_a > T²) and −ln P(gχ²_ν > SPE), with Box's (1954) approximation g = θ₂/θ₁, ν = θ₁²/θ₂ (θ_j = sum of "
        "the j-th powers of the discarded eigenvalues), then calibrated as a whole. With a = 0, a is chosen from the "
        "cumulative variance share var_explained. When eigenvalues a and a+1 are equal (repeated), the whole block is "
        "kept (or dropped if keeping it would use every direction), so the result does not depend on the numerical library.",
    "异常分为新观测到 k 个最近训练点的平均欧氏距离（标准化后）。":
        "The anomaly score is the mean Euclidean distance (after standardizing) from a new observation to its k nearest training points.",
    "异常分 = −ln 平均核值 = −ln[(1/m)Σ exp(−‖x−x_i‖²/(2b²))]，带宽 b = 倍数 × m^(−1/(p+4))（Scott 规则）。":
        "Anomaly score = −ln of the mean kernel value = −ln[(1/m)Σ exp(−‖x−x_i‖²/(2b²))], bandwidth "
        "b = multiplier × m^(−1/(p+4)) (Scott's rule).",
    "每棵树在随机子样本上随机选变量、随机选切分点；异常分 s = 2^(−E[路径长度]/c(ψ))，在 (0, 1) 之间。":
        "Each tree picks random variables and random split points on a random subsample; the anomaly score "
        "s = 2^(−E[path length]/c(ψ)) lies in (0, 1).",
    "高斯核下求包住大部分训练点的最小超球；高斯核时与 ν-一类支持向量机（OCSVM）是同一个优化问题，报警完全相同。异常分为到球心的核距离平方 "
    "1 − 2Σα_iK(x,x_i) + αᵀKα。ν 约为允许落在球外的训练点比例；核宽度为 0 时按中位数距离自动选。":
        "Finds the smallest hypersphere (Gaussian kernel) that encloses most training points; with a Gaussian kernel this "
        "is the same optimisation problem as the ν one-class SVM (OCSVM), so the alarms are identical. The anomaly score "
        "is the squared kernel distance to the centre, 1 − 2Σα_iK(x,x_i) + αᵀKα. ν is about the share of training points "
        "allowed outside the sphere; a kernel width of 0 is chosen automatically from the median distance.",
    "单隐层瓶颈网络 x → tanh(W₁x+b₁) → W₂h+b₂，用 Adam 全批训练最小化重构误差；异常分为标准化空间中的重构误差平方和。需要至少 2 个变量。":
        "A one-hidden-layer bottleneck network x → tanh(W₁x+b₁) → W₂h+b₂, trained full-batch with Adam to minimise "
        "the reconstruction error; the anomaly score is the sum of squared reconstruction errors in standardized space. "
        "Needs at least 2 variables.",
    "把在控数据记为 0 类、人工对照数据记为 1 类，用 Bootstrap 抽样 + 随机选变量的 CART 树（Gini 切分）组成随机森林；异常分 = 各树叶节点中对照类比例的平均，"
    "即新观测\"不像在控数据\"的概率。训练集自己的分数用袋外（OOB）估计。对照 uniform：各变量在训练范围两侧各外扩 margin×极差 的均匀分布；"
    "marginal：把各变量独立打乱。":
        "In-control data are class 0 and artificial contrast data class 1; a random forest of CART trees (Gini splits) "
        "on bootstrap samples with random variables is trained. The anomaly score is the mean share of the contrast "
        "class in the leaves, i.e. the probability that a new observation \"does not look in control\". Scores of the "
        "training set itself are out-of-bag (OOB) estimates. Contrast uniform: a uniform distribution extending "
        "margin × range beyond each side of the training range; marginal: each variable shuffled independently.",
    "高斯核 k(x,y)=exp(−‖x−y‖²/(2s²)) 把数据映射到特征空间后做 PCA（对中心化的核矩阵做特征分解）。T² = Σ t_i²/方差_i（前 a 个核主成分），"
    "SPE = ‖φ̃(x)‖² − Σ t_i²（特征空间里的重构误差）。stat=max 时两者各除以训练集上的均值后取较大者。核宽度为 0 时按中位数距离自动选。":
        "The Gaussian kernel k(x,y) = exp(−‖x−y‖²/(2s²)) maps the data into feature space, where PCA is done "
        "(eigendecomposition of the centred kernel matrix). T² = Σ t_i²/variance_i (first a kernel components), "
        "SPE = ‖φ̃(x)‖² − Σ t_i² (reconstruction error in feature space). With stat = max, each is divided by its "
        "training mean and the larger is taken. A kernel width of 0 is chosen automatically from the median distance.",
    "对称的多层网络 输入 → 隐层 … → 瓶颈 → … → 输出，小批量 Adam 训练、留 20% 做验证并早停。输入是最近 w 个时刻的观测拼成的向量"
    "（w = 时间窗口；0 = 自动：p ≥ 4 时取 1，否则取 ⌈4/p⌉），因此单变量也能用。异常分 = 标准化空间里的重构误差平方和；按变量拆开就是贡献图。":
        "A symmetric multi-layer network input → hidden … → bottleneck → … → output, trained with mini-batch Adam, 20% "
        "held out for validation and early stopping. The input is the vector of the last w observations (w = time "
        "window; 0 = automatic: 1 when p ≥ 4, otherwise ⌈4/p⌉), so it also works for one variable. Anomaly score = sum "
        "of squared reconstruction errors in standardized space; split by variable it gives the contribution chart.",
    "网络结构在“神经网络结构”页编辑（全连接、激活、Dropout、批归一化、一维卷积、LSTM、摊平、残差连接）。"
    "自编码器的统计量 = 窗口重构误差的标准化平方和的平均；一步预测 = 预测残差的标准化平方和的平均；在控时约为 1。":
        "The network is edited on the Neural network structure page (dense, activation, dropout, batch normalization, "
        "1-D convolution, LSTM, flatten, residual connections). Autoencoder statistic = mean standardized squared "
        "reconstruction error over the window; one-step prediction = mean standardized squared prediction residual; "
        "about 1 when in control.",
    "单隐层自编码器，编码器第一层每个输入变量的一组权重加组 Lasso 惩罚，不重要的变量整组为 0。统计量 = Σⱼ rⱼ²/vⱼ（rⱼ 为变量 j 的重构误差，"
    "vⱼ 为训练集上的平均），所以每个变量的贡献精确可加。":
        "A one-hidden-layer autoencoder with a group-lasso penalty on each input variable's weights in the first encoder "
        "layer, so unimportant variables drop out as a whole group. Statistic = Σⱼ rⱼ²/vⱼ (rⱼ = reconstruction error of "
        "variable j, vⱼ = its training mean), so the variable contributions add up exactly.",
    "用其他变量预测每个变量：x̂ⱼ = Σₖ≠ⱼ aⱼₖ(x)βⱼₖxₖ + cⱼ，aⱼₖ(x) = softmaxₖ(uⱼₖ + vⱼₖxₖ)。统计量 = Σⱼ rⱼ²/vⱼ，每个变量的贡献精确可加。"
    "注意力只说明预测依赖哪些变量，不是因果。":
        "Each variable is predicted from the others: x̂ⱼ = Σₖ≠ⱼ aⱼₖ(x)βⱼₖxₖ + cⱼ, aⱼₖ(x) = softmaxₖ(uⱼₖ + vⱼₖxₖ). "
        "Statistic = Σⱼ rⱼ²/vⱼ, so the variable contributions add up exactly. Attention only shows what a prediction "
        "relies on; it is not causation.",
    # ---------------------------------------------------------------- 出处里的中文
    "Shewhart (1931)；Montgomery《统计质量控制导论》第 6 章": "Shewhart (1931); Montgomery, Introduction to Statistical Quality Control, ch. 6",
    "Western Electric (1956)；Champ & Woodall (1987, Technometrics 29:393)": "Western Electric (1956); Champ & Woodall (1987, Technometrics 29:393)",
    "Montgomery《统计质量控制导论》第 6 章": "Montgomery, Introduction to Statistical Quality Control, ch. 6",
    "Roberts (1959)；Lucas & Saccucci (1990, Technometrics 32:1)": "Roberts (1959); Lucas & Saccucci (1990, Technometrics 32:1)",
    "Page (1954, Biometrika 41:100)；Lucas & Crosier (1982) 快速初始响应": "Page (1954, Biometrika 41:100); Lucas & Crosier (1982), fast initial response",
    "Hawkins & Olwell (1998)《Cumulative Sum Charts and Charting for Quality Improvement》第 6 章":
        "Hawkins & Olwell (1998), Cumulative Sum Charts and Charting for Quality Improvement, ch. 6",
    "Hotelling (1947)；Montgomery《统计质量控制导论》第 11 章": "Hotelling (1947); Montgomery, Introduction to Statistical Quality Control, ch. 11",
    "Lowry, Woodall, Champ & Rigdon (1992, Technometrics 34:46)；Prabhu & Runger (1997)":
        "Lowry, Woodall, Champ & Rigdon (1992, Technometrics 34:46); Prabhu & Runger (1997)",
    "Jackson (1991)《A User's Guide to Principal Components》；Kourti & MacGregor (1996)":
        "Jackson (1991), A User's Guide to Principal Components; Kourti & MacGregor (1996)",
    "Parzen (1962)；Scott (1992)《Multivariate Density Estimation》": "Parzen (1962); Scott (1992), Multivariate Density Estimation",
    "Tax & Duin (2004, Machine Learning 54:45)；Sun & Tsung (2003, IJPR 41:2975)": "Tax & Duin (2004, Machine Learning 54:45); Sun & Tsung (2003, IJPR 41:2975)",
    "Kramer (1991, AIChE Journal 37:233)；Zhang, Ma & Zhang (2020) 综述": "Kramer (1991, AIChE Journal 37:233); Zhang, Ma & Zhang (2020), review",
    "Hwang, Runger & Tuv (2007, IIE Transactions 39(6))；Breiman (2001, Machine Learning 45:5)；实时对照 RTC 见 Deng, Runger & Tuv (2012, Journal of Quality Technology 44(1))":
        "Hwang, Runger & Tuv (2007, IIE Transactions 39(6)); Breiman (2001, Machine Learning 45:5); real-time contrasts "
        "(RTC): Deng, Runger & Tuv (2012, Journal of Quality Technology 44(1))",
    "Schölkopf, Smola & Müller (1998, Neural Computation 10:1299)；Lee, Yoo, Choi, Vanrolleghem & Lee (2004, Chemical Engineering Science 59:223)":
        "Schölkopf, Smola & Müller (1998, Neural Computation 10:1299); Lee, Yoo, Choi, Vanrolleghem & Lee (2004, Chemical Engineering Science 59:223)",
    "Hinton & Salakhutdinov (2006, Science 313:504)；Kingma & Ba (2015, ICLR) Adam；Kramer (1991, AIChE Journal 37:233)":
        "Hinton & Salakhutdinov (2006, Science 313:504); Kingma & Ba (2015, ICLR) Adam; Kramer (1991, AIChE Journal 37:233)",
    "Kingma & Ba (2015, ICLR) Adam；He et al. (2016, CVPR) 残差连接；Ioffe & Szegedy (2015) 批归一化；Hochreiter & Schmidhuber (1997) LSTM；Kramer (1991) 自编码器监控":
        "Kingma & Ba (2015, ICLR) Adam; He et al. (2016, CVPR) residual connections; Ioffe & Szegedy (2015) batch "
        "normalization; Hochreiter & Schmidhuber (1997) LSTM; Kramer (1991) autoencoder monitoring",
    "Yuan & Lin (2006, JRSS-B) 组 Lasso；Kramer (1991) 自编码器监控；Lemhadri et al. (2021, JMLR) LassoNet 的稀疏输入思想":
        "Yuan & Lin (2006, JRSS-B) group lasso; Kramer (1991) autoencoder monitoring; the sparse-input idea of LassoNet, "
        "Lemhadri et al. (2021, JMLR)",
    "Bahdanau, Cho & Bengio (2015, ICLR) 加性注意力；Veličković et al. (2018, ICLR) 图注意力；Kingma & Ba (2015) Adam":
        "Bahdanau, Cho & Bengio (2015, ICLR) additive attention; Veličković et al. (2018, ICLR) graph attention; Kingma & Ba (2015) Adam",
    # ---------------------------------------------------------------- 参数名与提示
    "规则 2（3 点中 2 点超 2σ）": "Rule 2 (2 of 3 points beyond 2σ)",
    "规则 3（5 点中 4 点超 1σ）": "Rule 3 (4 of 5 points beyond 1σ)",
    "规则 4 连续同侧点数（0 = 关闭）": "Rule 4: run length on one side (0 = off)",
    "开启时常用 8；它不随 h 缩放，会给 ARL₀ 设上限": "8 is usual when on; it does not scale with h and caps ARL₀",
    "平滑系数 λ": "Smoothing constant λ",
    "常用 0.05–0.25": "usually 0.05–0.25", "常用 0.05–0.2": "usually 0.05–0.2",
    "控制限": "Control limits",
    "steady = 稳态限（与 R spc 的 fix 一致）；time = 时变限": "steady = steady-state limits (as fix in R spc); time = time-varying limits",
    "steady = 稳态；time = 时变（Lowry 等原文）": "steady = steady state; time = time-varying (as in Lowry et al.)",
    "参考值 k": "Reference value k",
    "约为要检测的偏移量 δ 的一半": "about half the shift δ to detect", "约为要检测偏移的一半": "about half the shift to detect",
    "起点（快速初始响应）": "Head start (fast initial response)",
    "σ 单位；常用 h/2": "in σ units; usually h/2", "σ 单位": "in σ units",
    "切换阈值 k": "Switching threshold k",
    "窗口长度 m": "Window length m",
    "文献常用 400；越大越接近完整 GLR，但计算更慢": "400 is common in the literature; larger is closer to the full GLR but slower",
    "方向": "Direction",
    "upper = 只报波动增大；lower = 只报减小；two = 双侧": "upper = increases only; lower = decreases only; two = both",
    "要检测的标准差倍数 σ₁": "SD factor to detect σ₁",
    "大于 1 检测波动增大，小于 1 检测减小": "above 1 detects an increase in variability, below 1 a decrease",
    "保留主成分数 a（0 = 按方差比例自动选）": "Components kept a (0 = automatic from the variance share)",
    "保留核主成分数 a（0 = 按方差比例自动选）": "Kernel components kept a (0 = automatic from the variance share)",
    "自动选择时的累计方差比例": "Cumulative variance share for automatic choice",
    "统计量": "Statistic",
    "t2 = 主成分空间；spe = 残差空间（Q 统计量）；max = 两者按尾概率合并": "t2 = component space; spe = residual space (Q statistic); max = both combined by tail probability",
    "t2 = 主成分空间；spe = 特征空间残差；max = 两者归一化后取较大者": "t2 = component space; spe = feature-space residual; max = the larger of the two after normalizing",
    "先把各变量标准化（用相关阵做 PCA）": "Standardize the variables first (PCA on the correlation matrix)",
    "近邻数 k": "Neighbours k",
    "训练样本量（第一阶段）": "Training sample size (Phase I)",
    "模拟时从在控过程抽取；真实数据时为 fit 用的样本数": "drawn from the in-control process in simulations; with real data, the sample used for fitting",
    "时间平滑 λ（1 = 不平滑）": "Time smoothing λ (1 = none)",
    "对异常分做 EWMA；小于 1 时对持续的小偏移更敏感": "EWMA of the anomaly score; below 1 it is more sensitive to persistent small shifts",
    "训练随机种子": "Training random seed", "固定后结果可复现": "fix it to make results reproducible",
    "核密度带宽倍数": "KDE bandwidth multiplier", "越小越贴合训练数据，越大越平滑": "smaller fits the training data more closely, larger is smoother",
    "树的数量": "Number of trees", "每棵树的子样本量 ψ": "Subsample size per tree ψ",
    "ν（球外训练点比例上限）": "ν (upper bound on the share of training points outside the sphere)",
    "高斯核宽度 s（0 = 自动）": "Gaussian kernel width s (0 = automatic)",
    "求解最多迭代次数": "Maximum solver iterations",
    "瓶颈宽度（0 = 自动取 p 的一半）": "Bottleneck width (0 = automatic, half of p)",
    "瓶颈宽度（0 = 自动取输入维数的一半）": "Bottleneck width (0 = automatic, half the input size)",
    "训练轮数": "Training epochs", "最多训练轮数": "Maximum training epochs",
    "学习率": "Learning rate", "权重衰减（L2）": "Weight decay (L2)",
    "最大深度": "Maximum depth", "叶节点最少样本数": "Minimum samples per leaf",
    "每次切分考虑的变量数（0 = √p 取整）": "Variables tried per split (0 = √p rounded)",
    "人工对照数据": "Artificial contrast data",
    "uniform = 外扩的均匀分布；marginal = 各变量独立打乱": "uniform = widened uniform distribution; marginal = each variable shuffled independently",
    "均匀对照的外扩比例": "Widening of the uniform contrast", "对照样本数 / 在控样本数": "Contrast samples / in-control samples",
    "时间窗口 w（0 = 自动，1 = 只用当前观测）": "Time window w (0 = automatic, 1 = current observation only)",
    "第一隐层宽度（0 = 自动取输入维数的 2 倍，至少 8）": "First hidden layer width (0 = automatic, twice the input size, at least 8)",
    "编码器隐层数（不含瓶颈）": "Encoder hidden layers (excluding the bottleneck)",
    "激活函数": "Activation function", "小批量大小": "Mini-batch size", "早停耐心（轮）": "Early-stopping patience (epochs)",
    "网络模板（arch 留空时用）": "Network template (used when arch is empty)",
    "网络结构（JSON；留空用模板）": "Network structure (JSON; empty = use the template)",
    "在“神经网络结构”页编辑后点“送到模拟页比较”会自动填好": "filled in automatically when you edit on the Neural network structure page and click “Send to the Simulation page to compare”",
    "组 Lasso 强度 γ": "Group-lasso strength γ",
    "越大，被整组压到 0 的输入变量越多；γ 约为 1 时，和其他变量几乎无关的变量会被剪掉":
        "the larger, the more input variables are set to 0 as a group; at γ ≈ 1, variables nearly unrelated to the others are pruned",
}


def en(text: Any) -> str:
    """中文原文对应的英文；没有登记时返回原文（本机插件、自定义统计量的名字）。"""
    s = "" if text is None else str(text)
    return EN.get(s.strip(), s)


def add_en(d: Dict[str, Any]) -> Dict[str, Any]:
    """给 describe() 的结果补英文字段（原地修改并返回）。"""
    for k in ("title", "detects", "note", "reference"):
        if k in d and f"{k}_en" not in d:
            d[f"{k}_en"] = en(d[k])
    for p in d.get("params") or []:
        if isinstance(p, dict):
            p.setdefault("label_en", en(p.get("label")))
            p.setdefault("help_en", en(p.get("help")))
    return d
