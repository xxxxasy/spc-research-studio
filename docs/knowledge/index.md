# 知识卡片总表

当前共 11 张卡片（种子批次，来源均为 arXiv 公开页面）。卡片格式见 [README.md](README.md)。

| id | 年份 | 题目 | 主题 | 一句话贡献 | 可信度 |
|---|---|---|---|---|---|
| [2206.15033](papers/2206.15033.md) | 2022 | A Causal Approach to Detecting Multivariate Time-Series Anomalies and Root Causes | causal-rca, root-cause-localization, causal-discovery | 按因果图把联合异常检测拆成逐变量条件机制的检测，违背自身机制的变量即根因，并沿图传播根因分数 | high |
| [2406.13664](papers/2406.13664.md) | 2024 | Root-KGD: A Novel Framework for Root Cause Diagnosis Based on Knowledge Graph and Industrial Data | causal-rca, knowledge-graph, contribution-analysis, tennessee-eastman | 在专家知识图谱上模拟候选根因的故障传播模式，与 PCA 重构贡献做余弦匹配来排序根因 | high |
| [2407.10721](papers/2407.10721.md) | 2024 | Nonparametric Multivariate Profile Monitoring Via Tree Ensembles | profile-monitoring, nonparametric, bootstrap-control-limit | 树/随机森林集成拟合多协变量轮廓，以残差分布的最大 KS 距离监控，并用 bootstrap 校准 ARL₀ = 200 | high |
| [2412.14492](papers/2412.14492.md) | 2024 | FaultExplainer: Leveraging Large Language Models for Interpretable Fault Detection and Diagnosis | interpretable-spc, pca-monitoring, contribution-analysis, tennessee-eastman | PCA-T² 检测后只把前 6 个贡献变量及偏差交给语言模型生成根因解释，以结构化证据降低编造 | high |
| [2501.04130](papers/2501.04130.md) | 2025 | Multiple testing in multi-stream sequential change detection | fault-localization, multi-stream-monitoring, multiple-testing, e-values | 证明有限 ARL 下报警时刻的定位 FDR 最坏为 1，提出按单位时间计错误率的 EOP 及常数阈值的 e-d-BH 定位程序 | high |
| [2505.01556](papers/2505.01556.md) | 2025 | Optimising Kernel-based Multivariate Statistical Process Control | kernel-mspc, nonlinear-monitoring, variable-importance, tennessee-eastman | 用梯度式核优化学习核类型与逐变量核宽度，使核 PCA 能检出 TEP 难故障 3，并以核宽度作变量重要性 | high |
| [2511.03967](papers/2511.03967.md) | 2025 | Score-Based Quickest Change Detection and Fault Identification for Multi-Stream Signals | fault-localization, quickest-change-detection, score-based | 用 Hyvärinen 得分差替代似然比做多流 CUSUM，“先越线者即故障流”，并给出虚警与误识别上界 | high |
| [2512.23602](papers/2512.23602.md) | 2025 | Distribution-Free Process Monitoring with Conformal Prediction | distribution-free, conformal-prediction, nonparametric-control-chart | 用保形分位数做控制限、把任意异常检测器得分转为保形 p 值图；缺少 ARL 与定量比较 | high |
| [2602.03004](papers/2602.03004.md) | 2026 | Causal Graph Spatial-Temporal Autoencoder for Reliable and Interpretable Process Monitoring | interpretable-spc, causal-graph-learning, root-cause-localization, tennessee-eastman | 从时变相关图中提取不变依赖并融合先验学因果图，在其上做图自编码监控与源节点根因定位 | high |
| [2603.05274](papers/2603.05274.md) | 2026 | Monitoring Covariance in Multichannel Profiles via Functional Graphical Models | profile-monitoring, covariance-monitoring, fault-localization, multiple-testing | 多稀疏度受约束似然比 + 非参数组合监控多通道轮廓的稀疏协方差变化，报警后用 BH 定位变化的通道关系 | high |
| [2611.23820](papers/2611.23820.md) | 2026 | Sensor Monitoring Towards Industry 4.0: Bridging Concepts on the C_n Multivariate Control Chart | multivariate-control-chart, copula, non-normal, dependence-shift | 以“边际 + Copula”估计的联合密度作统计量，单一下限的二维图对依赖反转、尾部依赖变化远比 T² 敏感 | high |

说明：可信度 high 表示读了全文主体；个别卡片的附录或末尾部分未读到，已在卡片 `source` 字段注明（2501.04130、2611.23820）。

## 跨论文观察

1. **统计 SPC 论文用 ARL₀ 定限，过程监控/机器学习论文用固定 α，两者的“虚警”不可直接比较。** 统计类论文都以 ARL₀ 为目标：100（2603.05274）、200（2407.10721、2611.23820，后者还用 50 和 1000）、1000（2501.04130 中的全局对照方法）、$1/\alpha=50$（2511.03967）。过程工程类论文则取 99% 限（2602.03004 的 KDE 限、2412.14492 的 F 分布限、2505.01556 的 F/卡方近似）或测试分数分位数（2206.15033），报告 FAR/FDR 而不是 ARL。控制台在比较这两类方法时，应先统一校准到同一 ARL₀。

2. **Tennessee Eastman（TEP）几乎是故障诊断论文的唯一公共基准，而且有固定“难题”。** 四篇用 TEP（2602.03004、2412.14492、2406.13664、2505.01556）。故障 3、9、15 被普遍认为难以检测（2412.14492 直接剔除，2505.01556 专门攻克故障 3 和 9）；常见划分是 960 个正常训练样本、故障在第 161 个样本引入（2602.03004）。TEP 上通常只有每个故障一条测试序列，没有重复，结果方差未知。

3. **根因/定位的定量评价只在“有真值的模拟”里做得到，真实数据上基本是定性的。** 定量指标有：HR@k（2206.15033）、报告集合的 FDR 与真发现数、识别 80% 变化流的时间（2501.04130）、误识别概率（2511.03967）。而 TEP 与真实案例上的根因判断都是对照故障描述的定性检查（2406.13664、2602.03004、2603.05274、2412.14492）；学到的因果图也没有 SHD 等恢复指标（2602.03004）。这正是控制台因果 SEM 生成器（带 `root_cause`/`affected` 标签）可以补的空白。

4. **偏移网格越来越是二维的：幅度 × 受影响变量数（稀疏度）。** 2603.05274 同时扫描严重度 SL ∈ {0,…,4} 与变化块数 $n_{el}\in\{1,3,5,10\}$；2501.04130 在 100 条流中让 10 或 50 条变化；2511.03967 只有一条流变化；2611.23820 显示小均值偏移（$\delta\le1$）MEWMA 占优而依赖变化时 $C_n$ 占优。幅度的单位也不统一（σ 倍数、马氏距离、信噪比 SNR，见 2407.10721）。控制台的偏移扫描宜支持“δ × |vars|”两维网格，并在报告中注明 δ 的单位。

5. **没有闭式分布时，控制限靠模拟或重抽样；有些新方法则用鞅论证给出保守常数阈值。** 重抽样/模拟：bootstrap 运行长度（2407.10721）、置换 p 值 + 删失运行长度（2603.05274）、从拟合密度蒙特卡洛抽样（2611.23820）。常数阈值：e-值的 $K/(\alpha r)$（2501.04130）、$b=\log(d/\alpha)$（2511.03967），无需校准但偏保守。另外，Phase I 估计会让条件 ARL₀ 明显偏离目标（2611.23820 中 $d=3$ 时约为目标的一半），而多数论文没有报告条件 ARL₀ 的分布。

6. **时间相关性普遍被假设掉了。** 多数方法明确假设观测时间独立（2603.05274、2611.23820、2511.03967、2407.10721、2512.23602），作者都把自相关列为未来工作；处理动态性的只有滑动窗口（2602.03004）和带滞后的因果图（2206.15033）。2412.14492 用“独立性下 $0.01^6$”论证连续 6 点规则的虚警，在自相关下并不成立。控制台的 VAR(1)/AR(1) 过程可以系统检验这些方法在自相关下的 ARL₀ 失真。

7. **“贡献最大的变量”不等于根因，引入传播结构是共同的修正方向。** 贡献图存在拖尾，下游症状变量常排在根因前面（2406.13664 中 RBC 在两个案例里排错）。修正办法都是利用结构：知识图谱上的传播模式匹配（2406.13664）、沿因果图回溯的根因分数（2206.15033）、因果子图的源节点（2602.03004）。2206.15033 进一步把异常分成测量型（不传播）、干预型（传播）、效应型，对应控制台 SEM 生成器的 `sensor` 与 `propagate` 两种注入方式。

8. **可解释性有两条路：结构分解型与事后解释型，后者的评价仍靠人工。** 结构分解型把统计量本身拆成可读的部分：边际 + Copula（2611.23820）、逐变量核宽度（2505.01556）、逐变量条件机制（2206.15033）、精度矩阵块 + BH（2603.05274）。事后解释型则把检测结果交给语言模型写成文字（2412.14492），解释质量由作者人工打分，没有盲评。另一个提醒来自 2602.03004：只比较检测率而不固定虚警率（其 FAR 是对照组中最高的）会高估方法的优势。
