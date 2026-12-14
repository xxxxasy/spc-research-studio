---
id: ""                 # arXiv 编号（带点，如 2403.01234）；非 arXiv 论文用 doi 或 "作者年份-关键词"
title: ""              # 英文原题
authors: ""            # 第一作者 et al. 即可
year:                  # 首次公开年份
arxiv_url: ""          # https://arxiv.org/abs/<id>；非 arXiv 论文填 DOI 链接或留空
venue: ""              # 可选：期刊/会议（Technometrics、JQT、IISE Transactions、QREI……）
topics: []             # 如 [interpretable-spc, fault-localization, causal-rca, high-dim, profile-monitoring]
code_available: ""     # yes（附链接）/ no / unknown
card_confidence: ""    # high = 读了全文；medium = 读了部分正文；low = 只读了摘要
source: ""             # 可选：arxiv-html / arxiv-pdf / user-upload-pdf
---

# <英文原题>

## 数据结构
<!-- 单变量/多变量/轮廓/高维；维度 p；样本量；是否自相关；分布假设（正态/非正态/重尾/离散） -->

## 研究问题

## 创新点

## 方法与统计量设计
<!-- 统计量公式用 LaTeX；关键参数（λ、k、窗口长度、主元个数……） -->

## 控制限
<!-- 怎么定：ARL0 目标、蒙特卡洛模拟、bootstrap、渐近分布、KDE 分位数、F 分布…… -->

## 模拟设计
<!-- 过程模型、维度、ARL0 目标、偏移大小与网格、故障类型、重复次数、对比方法、指标（ARL1/SDRL/CED/FDR/FAR）、零态还是稳态 -->

## 实证设计
<!-- 数据集；非理想数据怎么处理（自相关、非正态、Phase I 估计）；实验如何搭建 -->

## 巧思与可借鉴之处

## 复现要点
<!-- 复现需要什么；文中没说清楚的细节 -->

## 与本控制台的关系
<!-- 控制台哪些功能能复现：故障类型 mean_shift/sparse_shift/sequential/corr_change……、因果 SEM 生成器、ARL0 校准 + 偏移扫描、图库里的 T2/MEWMA/MCUSUM/PCA/ML 图…… -->

<!-- 文中没有说明的内容一律写“文中未说明”，不要编造数字。 -->
