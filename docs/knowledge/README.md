# SPC 文献知识库

这个目录是 SPC 科研控制台的**文献知识库**：把统计过程控制（SPC）方向论文里与“做实验、做模拟、做比较”直接相关的信息，整理成格式统一的**知识卡片**，供控制台后续查阅、对照和提炼规则。

它不是论文全文的存档，也不是摘要合集。每张卡片关心的是：这篇论文的数据长什么样、统计量怎么设计、控制限怎么定、模拟怎么搭、实证怎么处理非理想数据，以及在本控制台里能否复现、怎么复现。

## 目录结构

```
docs/knowledge/
├── README.md          本说明
├── index.md           全部卡片的总表 + 跨论文观察
├── card_template.md   空白卡片模板（新增卡片时复制它）
└── papers/
    └── <id>.md        每篇论文一张卡片
```

## 卡片格式

每张卡片由 YAML 头信息和固定的十个小节组成。

### 头信息字段

| 字段 | 含义 |
|---|---|
| `id` | arXiv 编号（带点，如 `2403.01234`），同时是文件名；非 arXiv 论文用 DOI 或“第一作者年份-关键词” |
| `title` | 英文原题 |
| `authors` | 作者（第一作者 et al. 即可） |
| `year` | 首次公开年份 |
| `arxiv_url` | arXiv 摘要页链接；非 arXiv 论文填 DOI 链接或留空 |
| `venue` | 可选，期刊或会议名 |
| `topics` | 主题标签列表（见下方常用标签） |
| `code_available` | `yes`（附链接）/ `no` / `unknown` |
| `card_confidence` | 卡片可信度：`high` = 读了全文；`medium` = 读了部分正文；`low` = 只读了摘要 |
| `source` | 可选，信息来源：`arxiv-html`、`arxiv-pdf`、`user-upload-pdf` 等，读不全时在这里注明 |

### 固定小节

| 小节 | 写什么 |
|---|---|
| `## 数据结构` | 单变量/多变量/轮廓/高维；维度；是否自相关；分布假设 |
| `## 研究问题` | 论文要解决的问题 |
| `## 创新点` | 相对已有方法的新东西（按方法实际做了什么来写，不按名称） |
| `## 方法与统计量设计` | 统计量公式（LaTeX）和关键参数 |
| `## 控制限` | 控制限如何确定：ARL₀ 目标、模拟、bootstrap、渐近分布、KDE 分位数等 |
| `## 模拟设计` | 过程模型、维度、ARL₀ 目标、偏移大小与网格、故障类型、重复次数、对比方法、指标（ARL₁/SDRL/CED/FDR/FAR）、零态或稳态 |
| `## 实证设计` | 用了哪些数据集；自相关、非正态、Phase I 估计等非理想情况如何处理；实验如何搭建 |
| `## 巧思与可借鉴之处` | 值得学习的设计、可迁移的思路，也包括反面教训 |
| `## 复现要点` | 复现需要什么；论文没说清楚的地方 |
| `## 与本控制台的关系` | 控制台哪些功能能复现它：故障类型（`mean_shift`、`sparse_shift`、`sequential`、`corr_change` 等）、因果 SEM 生成器、ARL₀ 校准 + 偏移扫描、图库中的图等 |

### 写卡规则

- 用中文、用自己的话写；公式和术语用标准记号，必要时括号注英文。不大段照抄原文。
- 论文没写的内容一律写“文中未说明”，**不编造数字**。论文内部前后矛盾的地方如实注明。
- 判断创新性时比较方法实际做了什么，不因为名称相同就认为相同；既不刻意贬低，也不过度乐观。
- 卡片只记录论文本身的信息；所有链接都应来自论文或其公开页面。

### 常用主题标签

`interpretable-spc`、`fault-localization`、`fault-diagnosis`、`causal-rca`、`root-cause-localization`、`contribution-analysis`、`multivariate-control-chart`、`multi-stream-monitoring`、`high-dim`、`profile-monitoring`、`covariance-monitoring`、`nonparametric`、`distribution-free`、`kernel-mspc`、`multiple-testing`、`tennessee-eastman`。需要时可新增，但请先查 `index.md` 里已有的写法，避免同义标签。

## 如何新增卡片

1. 复制 `card_template.md` 为 `papers/<id>.md`。
2. 按模板填写头信息和十个小节；`card_confidence` 如实填写读到的程度。
3. 在 `index.md` 的总表里加一行；如果新卡片支持或推翻了某条“跨论文观察”，同时更新那一条并引用卡片编号。

**用户上传的 PDF**：之后用户可以直接上传论文 PDF，控制台按同一格式生成卡片（`source: user-upload-pdf`）。读过全文的标 `high`。

**很多期刊论文不在 arXiv 上。** SPC 方向的主要期刊，如 *Technometrics*、*Journal of Quality Technology*（JQT）、*IISE Transactions*、*Quality and Reliability Engineering International*（QREI），大量论文没有 arXiv 预印本。这部分文献将主要来自用户上传的 PDF（用户通过所在机构的图书馆权限获取）。因此当前这批以 arXiv 为来源的种子卡片偏向机器学习与过程工程方向，经典统计 SPC 期刊的覆盖还需要靠上传补齐。

## 这些卡片之后怎么用

卡片之后会被**提炼**，而不是用来训练模型：

1. **规则**：从多张卡片中归纳出可检查的经验规则，例如“声称提升检测力的方法应在相同 ARL₀ 下比较”“稀疏偏移要同时扫描幅度和受影响变量数”“TEP 故障 3、9、15 需单独报告”。控制台在用户设计实验时据此给出提示。
2. **本地元学习器（meta-learner）**：把卡片中的结构化字段（数据结构、偏移类型、维度、对比方法与结果）整理成表，在本机用轻量的统计/机器学习模型学习“什么情形下哪类控制图更可能表现好”，用来为用户推荐候选方法和模拟设置。

两者都只用卡片里记录的事实，结果都可以追溯到具体卡片编号；不涉及对任何大模型的训练或微调。
