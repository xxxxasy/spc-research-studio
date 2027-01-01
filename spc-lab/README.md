# SPC Lab

SPC 科研控制台的本地后端：SPC 实验引擎（P1）、统计方法、网页控制台与多模型智能体接口。设计见 `../docs/审查报告与整合方案.md`。

运行环境：conda `research` 环境（Python 3.12，含 numpy、scipy、R + spc、anthropic、openai）。R 只在重新生成数值基准（`benchmark/make_reference.R`）时需要，日常运行和测试不需要。

不熟悉终端：双击本目录下的 `一键自检.command`，它会准备好 Python 环境并运行全部测试。

## 科研控制台（原模拟工作台）

双击 `启动控制台.command`（旧名 `启动模拟工作台.command` 仍可用），或运行 `python -m spc_lab.studio`（`pip install -e .` 后也可以用 `spc-studio`；`--port 0` 随机端口，`--no-browser` 不自动打开浏览器，`--check` 只做快速自检：载入示例、画一张控制图、算一次过程能力；默认端口被占用时自动换空闲端口）。第一次使用可双击仓库根目录的 `安装 SPC 科研控制台.command`（建 `.venv`、只装 numpy、自检、可选桌面图标）；Windows 用 `启动控制台-Windows.bat`（未在 Windows 实测）。代码在 `spc_lab/studio/`：`api.py` 计算接口（输入白名单与上限，不接受插件路径）、`server.py` 本机网页服务（只监听 127.0.0.1，拒绝其他主机名与跨站请求）、`presets.py` 场景预设、`store.py` 数据集仓库（内存中，模拟与导入的数据共用）、`importer.py` 读取 CSV/xlsx（只用标准库，拒绝含 DOCTYPE/实体的 xml，解压前检查大小，上传上限 25 MB）、`assistant.py` AI 助手（用标准库直接调用 Claude Messages 接口或 OpenAI Chat Completions 接口；模型只能通过白名单工具调用上面的计算接口（原 19 个，加上 `ai_tools.py` 里的扩展工具共 80 个，分组按需加载：每次请求只带核心组和当前页面相关的组，模型用 `load_tool_group` 要其余的组），每个问题最多 80 次请求、120 次工具调用（够一道真实的研究题走完整理数据、校准、比较到写报告草稿的整条流程；同一调用参数完全相同时最多执行 2 次，连续 5 次出错或重复就停下；到上限时回答末尾写明停在哪一步，用户发“继续”接着做），工具结果截断到 8000 字；密钥只在内存里，勾选记住时写入 `~/.spc-lab/assistant.json`，权限 600，可用 `SPC_LAB_HOME` 改位置；状态接口从不返回密钥）；`chat` 可以带上提问所在页面最近一次的设置、解读和结果摘要，标明“只是数据、不是指令”，上限 6000 字；`ai_report` 把报告草稿交给 AI 润色，不带工具、只用草稿里的数字），`draft.py` 报告正文草稿（按加入报告的各项写“方法、结果、讨论与注意事项”，中英文，不联网），`interpret/` 智能解读（包，按主题分成几个子模块；按固定规则从计算结果生成中英文结论、判断依据、注意事项和建议，不联网；`assistant.py` 的 `explain` 可在此基础上让 AI 改写，不带工具、只用结果里的数字）、`report.py` 报告与项目（用标准库 zipfile 写 Word .docx，图片只接受 PNG 并读出尺寸，文字全部 XML 转义；把浏览器画好的 JPEG 包成单页 PDF；项目文件里数据集的导出与放回，旧编号到新编号的对照；这几个接口的请求体上限放宽到 20–120 MB，其余接口仍是 64 KB），`analysis.py` 的 `forecast` 调用 `spc_lab/stats/forecast.py`（趋势回归、ARIMA、Holt-Winters、GM(1,1)，只用 numpy；Nelder-Mead 自己实现；每次最多 5000 点、预测 200 期），`multivariate`、`gauge`、`glm` 分别调用 `spc_lab/stats/multivariate.py`（Hotelling T² 与 PCA 的 T²/SPE，MYT 思路的变量贡献，Jackson–Mudholkar SPE 控制限）、`spc_lab/stats/msa.py`（量具 R&R，AIAG 方差分析法）和 `spc_lab/stats/glm.py`（效应编码的一般线性模型、III 型平方和、学生化极差分布与 Tukey 比较），`explain_alarm` 调用 `spc_lab/stats/alarm.py`（可解释报警：Shewhart/EWMA/CUSUM/T² 找报警，六种变化模型的最大似然变点估计与 AIC 比较、剖面似然置信范围，MYT 分解，与历史故障段的方向相似度；最多 30 个变量、2 万行、窗口 1000 点），只用 numpy，`optimize` 调用 `spc_lab/stats/optimize.py`（EWMA、CUSUM 的 Brook–Evans 马尔可夫链 ARL，遗传算法、粒子群、模拟退火、网格搜索，Lorenzen–Vance 经济模型；只用 numpy；统计设计每种方法最多评价 1500 次、经济设计 5000 次），`diagram.py` 绘图页的文字写法解析和自动排版（分层排版加重心法减少交叉，路线图按分组成列；文字上限 2 万字、节点 150 个、箭头 300 条；返回坐标，网页画成 SVG；模板中英文各一套），`samples.py` 示例数据（`datasets/data/` 中 NIST 公有领域数据和七份固定种子的模拟数据；启动时不放，用户点“载入示例数据”“运行示例”或跟着教程做时才载入，重复载入不会重复添加；启动时的 `load_samples()` 只放回用户保存的数据集、统计量和本机插件）、`notebook.py` 研究笔记本（研究方案模板、规格检查与冻结、方案版本历史、spc-runs/1 逐次记录审计、文献卡片的 CSL JSON / RIS / BibTeX 导入与本机 Zotero 只读接口、Markdown / BibTeX 导出、单向写入 Obsidian 子文件夹、备份与恢复；数据存在 `~/.spc-lab/notebook.json`，可用 `SPC_LAB_HOME` 改位置，写入先写临时文件再替换；保存、导入类接口的请求体上限放宽到 2–40 MB；原“SPC 研习台”工作台 2026-12-14 并入这里后删除），`static/` 界面（`index.html` 侧栏与页面框架，`common.js` 公共函数、导航、智能解读框和 SVG 下载，`i18n.js` 中英文切换（对照表加少量规则，替换界面文字，不翻译数据和 AI 对话），`home.js` 首页方法卡片，`cc.js` 控制图页（表单、控制图、运行图、帕累托图），`cmp.js` 多图对比页（ARL 曲线、统计量与故障段、对比表），`report.js` 报告与项目页（从页面上的结果整理出图、表和智能解读，SVG 画成带分辨率信息的 PNG，打印版网页，项目保存与打开），`diagram.js` 绘图页（边写边预览，文字全部转义后画成 SVG），`forecast.js` 预测页（数据—拟合—预测图、残差控制图、残差自相关图），`opt.js` 优化设计页（收敛曲线、目标函数地形热力图、ARL 曲线、费用敏感性曲线），`msa.js` 多元与测量系统页（T²/SPE 图、碎石图、变异分量条形图、按操作员分块的控制图、主效应图、交互作用图、残差图），`alarm.js` 可解释报警页（报警统计量与变点范围、窗口内拟合的变化路径、各变量偏移条形图、剖面似然曲线），`aidock.js` 每页右下角的“问 AI”抽屉（带上本页最近一次的结果），`help.js` 教程页（九个分步教程和常见问题，中英文各写一份，不经过 i18n 对照表），`flow.js` 一键流程页（自带五个流程，按顺序调用各页接口并复用各页的画图函数；自己的流程存在浏览器 localStorage 和项目文件里），`notebook.js` 研究笔记本页（研究方案、文献卡片、论文笔记、实验记录、待办、规范要点、备份与导出七个分页；整个文件包在一个函数里，只对外提供 `notebookInit`），每页一个 js 文件；服务只提供该文件夹里的 js/css）。单条路径演示由 `spc_lab/engine/path.py` 生成，与蒙特卡洛引擎使用同一随机流定义，测试保证两者的第一次报警一致。

### 2026-12-14 改版新增的后端模块

界面按五个研究模块（数据、方法论、数值模拟、实证分析、论文导出）加工具箱重新组织，每页的用法见 [使用手册](../docs/使用手册.md)，各阶段做了什么见 [更新记录](../docs/更新记录.md)。新增的 `spc_lab/studio/` 模块：

- `sweep.py`：ARL₀ 校准与偏移扫描；`causal_api.py`（调用 `spc_lab/engine/causal.py`）：指定变量注入故障与因果结构方程生成数据。
- `library.py`：“我的数据集”，存到 `$SPC_LAB_HOME/datasets/`，启动时放回。
- `method_api.py`（调用 `spc_lab/engine/custom_stat.py`）：公式 / 代码 / AI 起草的自定义统计量，试运行验证后注册进控制图库，存到 `$SPC_LAB_HOME/methods/`；方案文档生成模拟设计建议。
- `local_plugins.py`：本机统计量插件。研究者自己的统计量放在本机插件文件夹 `$SPC_LAB_HOME/plugins/`（默认 `~/.spc-lab/plugins`），每个插件是一个子文件夹（或 .zip），`__init__.py` 里写 `CHARTS = [控制图类]`；启动时登记到控制图库，列表里标“本机”。这个文件夹不在安装目录和代码仓库里，控制台不会提交、同步或上传它。控制图类另有 `diagnose_state` / `coldstart` 时，“可解释性设计”页的报警诊断面板可以用它。
- `health.py`、`health_api.py`、`advice_rules.py`、`meta_learner.py`：数据体检、规则建议和本机 k 近邻元学习器（案例存到 `$SPC_LAB_HOME/cases.jsonl`）。
- `paper.py`、`paper_api.py`：论文初稿（分章、编号、交叉引用、出处，导出 LaTeX / Markdown / Word，存到 `$SPC_LAB_HOME/papers/`；自动填入的来源有 sweep、method、builtin、health、analysis、repro）；`litcheck.py`：文献与创新性核查（默认关闭，只发送检索词）；`intro.py`：只引用笔记本文献卡片和 Obsidian 笔记的引言，DOI 用 Crossref 核对。
- `profile.py`：“我的偏好”页（`$SPC_LAB_HOME/profile.json`）；`style_prompt()` 把写作偏好（最多约 600 字）交给 `assistant.py`，在对话、解读和报告润色时附在系统提示后面，没填时不加。
- `pdftext.py`、`repro.py`、`repro_api.py`：论文复现（PDF 文字提取、提取 ARL 表、固定种子重跑、逐格对照，记录存到 `$SPC_LAB_HOME/repro/`）。
- `knowledge/`（包：`_base` 常量与头信息、`features` 特征抽取、`cards` 卡片存取、`ingest` 入库、`distill` 汇总与提炼、`ask` 检索问答、`export` 导出）、`knowledge_api.py`：文献知识库（知识卡片存到 `$SPC_LAB_HOME/knowledge/`，汇总做法，提炼规则和元学习器的文献先验）。

`$SPC_LAB_HOME` 默认是 `~/.spc-lab`。所有联网的地方（AI 接口、文献核查、DOI 核对）在测试里都换成了假的网络函数，测试不访问网络。

## 统计分析（`spc_lab/stats/`）

只依赖 numpy 和标准库（不需要 scipy）：`dist.py` 正态、t、卡方、F、二项分布的 cdf/sf/ppf（不完全贝塔、伽马函数的连分式实现）；`normality.py` Shapiro-Wilk（Royston 1992/1995，适用 3 ≤ n ≤ 5000）、Anderson-Darling（D'Agostino & Stephens 1986 的 p 值公式）、概率图；`capability.py` 能力指数、d₂/c₄ 常数（d₂ 由数值积分求得）、组内标准差的五种估计、Box-Cox；`hypothesis.py` 各类检验；`control.py` 经典质量控制图（I-MR、MR、Xbar-R/S、Z-MR、P、NP、U、C、Laney P′/U′、运行图、帕累托）和 Nelson 8 条判异规则，d₃ 常数表（n = 2–25），子组不等时逐点控制限，单张图最多 5000 个点。控制台的接口在 `studio/analysis.py`。多图对比在 `studio/compare.py`：蒙特卡洛模式复用引擎的校准、验证和成对运行长度模拟，加上窗口内检出率、误报概率和成对延迟差；故障定位用 EWMA 平滑的标准化残差（条件：(Σ⁻¹z)ⱼ/√(Σ⁻¹)ⱼⱼ；边际：zⱼ/√Σⱼⱼ）取绝对值最大的变量；带标签数据模式用第一阶段标准化并去相关，每次报警或每段故障结束后重新开始控制图（`tests/test_compare.py`）。测试（`tests/test_stats.py`）对照教科书分位数表、R 的已知输出（`shapiro.test`、`binom.test`、`fisher.test` 的品茶例子）、小样本穷举的精确分布，并用蒙特卡洛检查各检验在原假设下的犯错率和置信区间覆盖率；`tests/test_control_charts.py` 对照教科书控制图常数（A₂、D₃、D₄、B₃、B₄）、用蒙特卡洛核对 d₃ 和规则 1 的误报率（约 1/370），并逐条检查 8 条判异规则。

## 控制图库

`spc_lab/charts/` 是参数可调、接口统一的控制图库。每个方法都能：

- 用在真实数据上：`get_chart("ewma", lam=0.2).fit(第一阶段数据).monitor(第二阶段数据, h)`；
- 进入蒙特卡洛：`ChartSpec(type="library", method="ewma", params={"lam": 0.2})`，和引擎内置图一样用 `calibrate_h` 校准到同一目标 ARL₀，再比较失控 ARL；
- 在控制台的"控制图库"下拉里直接选，参数输入框按方法自动生成。

第 1 批（单变量）：

| 方法 | 名称 | 主要针对 | 可调参数 | 出处 |
|---|---|---|---|---|
| `shewhart` | Shewhart 个体值图 | 大偏移 | 无 | Shewhart (1931) |
| `shewhart_rules` | Shewhart + 西方电气判异规则 | 中等偏移、局部模式 | 规则 2/3 开关，规则 4 连续点数 | Champ & Woodall (1987) |
| `moving_range` | 移动极差图 | 波动增大 | 无 | Montgomery |
| `ewma` | EWMA | 小到中等偏移 | λ，稳态/时变限 | Lucas & Saccucci (1990) |
| `cusum` | 双侧 CUSUM | 小到中等偏移 | k，起点（快速初始响应） | Page (1954) |
| `adaptive_ewma` | 自适应 EWMA | 大小偏移兼顾 | λ，切换阈值 k | Capizzi & Masarotto (2003) |
| `glr_mean` | GLR 广义似然比图 | 未知大小的偏移 | 窗口长度 | Reynolds & Lou (2010) |
| `ewma_variance` | EWMS 指数加权均方图 | 波动增大或减小 | λ，方向 | MacGregor & Harris (1993) |
| `cusum_scale` | 尺度 CUSUM | 标准差变为 σ₁ 倍 | σ₁ | Hawkins & Olwell (1998) |

第 2 批（多元）：

| 方法 | 名称 | 主要针对 | 可调参数 | 出处 |
|---|---|---|---|---|
| `hotelling_t2` | Hotelling T² | 多元大偏移 | 无 | Hotelling (1947) |
| `mewma` | MEWMA | 多元小到中等偏移 | λ，稳态/时变限 | Lowry 等 (1992)；Prabhu & Runger (1997) |
| `mcusum` | MCUSUM（Crosier） | 多元小到中等偏移 | k | Crosier (1988) |
| `mc1` | MC1 | 多元小到中等偏移 | k | Pignatiello & Runger (1990) |
| `pca` | PCA 主成分监控 | 高维相关数据；SPE 对破坏相关结构的异常敏感 | 主成分数或方差比例，统计量（T² / SPE / 按尾概率合并），是否用相关阵 | Jackson (1991)；Kourti & MacGregor (1996)；Box (1954) |

多元图在真实数据上用 `fit(m×p 矩阵, cov="sample" 或 "mssd")` 估计均值和协方差（MSSD 为逐次差分估计，Holmes & Mergen 1993）；`pca` 的 `components()` 给出载荷，便于解释报警来自哪些变量。模拟时用多元过程：`ProcessSpec(dim=p, corr=ρ, corr_type="equi" 或 "ar1", shift_dir="first" 或 "all")`，均值偏移 δ 按马氏距离计算，所以不同相关结构和方向下的结果可以直接比较。多元 t 为椭圆对称；多元伽马、对数正态是先对分量独立生成偏态噪声再线性组合。

第 3 批（机器学习，只依赖 numpy；单变量、多元过程都能用）：

| 方法 | 名称 | 异常分 | 可调参数 | 出处 |
|---|---|---|---|---|
| `knn` | k 近邻距离图 | 到 k 个最近训练点的平均距离 | k | Sukchotrat, Kim & Tsung (2010) |
| `kde` | 核密度估计图 | 负对数核密度 | 带宽倍数 | Parzen (1962)；Scott (1992) |
| `isolation_forest` | 孤立森林图 | 2^(−平均路径长度/c(ψ)) | 树数，子样本量 ψ | Liu, Ting & Zhou (2008) |
| `svdd` | SVDD（K 图，等价于一类 SVM） | 到最小包围超球球心的核距离 | ν，核宽度（0 为自动） | Tax & Duin (2004)；Sun & Tsung (2003) |
| `autoencoder` | 自编码器重构误差图（需 p ≥ 2） | 重构误差平方和 | 瓶颈宽度，训练轮数，学习率，权重衰减 | Kramer (1991) |

五种方法共用三个参数：训练样本量 `n_train`、时间平滑 `smooth`（对异常分做 EWMA，1 为不平滑，小于 1 时对持续的小偏移更敏感）、训练随机种子 `seed`。真实数据用 `fit(在控数据)` 训练；蒙特卡洛时从同一在控过程（含自相关）抽一条长 `n_train` 的序列训练，校准、验证和失控评价用的是同一个模型，所以 ARL 是"给定这份第一阶段数据"的条件 ARL。SVDD 的对偶问题用 SMO 型的成对坐标下降求解，自编码器用 Adam 全批训练，都不依赖 scikit-learn 或深度学习框架。模拟中机器学习图比传统图慢：一次标准精度的比较，孤立森林通常最慢，约一分钟。

`tests/test_chart_library_ml.py` 检查：kNN、核密度与逐点暴力计算一致（含训练集的留一分数）；孤立森林的向量化遍历与逐点递归遍历一致；SVDD 解满足 KKT 条件和 ν 性质；自编码器梯度与数值差分一致，并能近乎完美地重构一条直线上的数据；平滑即异常分的 EWMA；固定种子可复现；五种方法都能校准到目标 ARL₀ 且能发现偏移。在 p=3、ρ=0.4 的正态过程上，ARL₀=200 时这些图（平滑 λ=0.2）对 δ=1 均值偏移的 ARL 约为 20–45（SVDD、自编码器约 22，孤立森林约 45），明显慢于 MEWMA（λ=0.1 时约 11），这和文献一致：机器学习图的长处在于不知道故障形态、数据非正态或变量关系非线性的场合。

卡方尾概率由 `spc_lab/charts/special.py` 中的不完全伽马函数计算（只用 numpy），已与闭式解和卡方表核对。

测试（`tests/test_chart_library.py`）检查每个方法与一份独立的逐点实现一致、向量化与逐条计算一致，并用固定种子的蒙特卡洛对照文献在控 ARL₀：Shewhart 370.4、四条西方电气规则 91.75、规则 1+2 225.44（Champ & Woodall 1987）、EWMA λ=0.1 L=2.814 约 500（Lucas & Saccucci 1990）、双侧 CUSUM k=0.5 h=4 约 168。`tests/test_chart_library_mv.py` 对多元图做同样的检查：T² 与卡方精确值、MEWMA λ=0.1 时 p=2 取 8.64、p=4 取 12.73 的 ARL₀≈200（Prabhu & Runger 1997）及非中心参数 1 时 ARL≈10.2（Lowry 等 1992），并验证 T²、MEWMA、MCUSUM 的 ARL 与偏移方向无关。蒙特卡洛默认是"在控参数已知"的情形；参数由第一阶段估计时的影响后续再加。

## 实验引擎（P1）

```bash
conda activate research
python -m spc_lab.engine run examples/ar1_small_shift.json -o runs/结果.json
# 同时生成逐次运行记录（spc-runs/1，单次上限 5 万条），可在控制台“研究笔记本 → 研究方案 → 导入逐次运行记录”里审计
python -m spc_lab.engine run 实验.json -o runs/结果.json --runs runs/记录.json --plan-id 方案编号 --plan-version 版本号
```

| 能力 | 说明 |
|---|---|
| 过程 | 独立 / AR(1)；正态 / 标准化 t / 伽马（右偏）/ 对数正态（右偏），均标准化为均值 0、方差 1；AR(1) 预热；多元（dim=p）：等相关或递减相关协方差、VAR(1) |
| 故障 | `mean_shift`、`sd_scale`（标准差 ×(1+δ)）、`variance_scale`（方差 ×(1+δ)）、`drift`；τ 可延后 |
| 控制图 | Shewhart、EWMA（稳态 / 时变限）、双侧 CUSUM（含绝对起点），以及控制图库中的全部方法（`type: library`） |
| 校准 | 共同随机数 + 运行最大值记录，二分求 h；再用独立种子验证 |
| 质检 | 独立验证 ARL0 按"校准+验证"合成标准误判定 ok / imprecise / off_target；截断、未校准均给出警告 |
| 指标 | 受限均值、SD、MCSE、删失率、可识别分位数；τ>1 时报告 P(T<τ) 与受限 CED |
| 可复现 | 每个用途（校准/验证/各失控场景）独立派生随机流；配置规范化后取 SHA-256 作为协议哈希 |

**数值基准**：`benchmark/reference_arl.json` 由 `benchmark/make_reference.R` 调用 R spc 0.7.2 生成，只读，哈希记录在 `MANIFEST.sha256`。测试要求引擎在 42 组 EWMA/CUSUM ARL、Shewhart 精确公式和 R 临界值上全部吻合（|差| ≤ 4·MCSE，临界值差 < 0.05）。

## 研究闭环编排器（P2：S0–S5）

```bash
conda activate research
python -m spc_lab.orchestrator init topics/ar1_residual_ewma.json --run-id pilot1 --mock   # 离线空跑
python -m spc_lab.orchestrator init topics/ar1_residual_ewma.json --run-id pilot1 --llm-config config/models.json  # 真实模型
python -m spc_lab.orchestrator approve pilot1 H0 --by 姓名 --note "意见"
python -m spc_lab.orchestrator step pilot1        # 执行到下一个审核点
python -m spc_lab.orchestrator approve pilot1 H1 --by 姓名 --select I1,I3
python -m spc_lab.orchestrator step pilot1
python -m spc_lab.orchestrator approve pilot1 H2 --by 姓名
python -m spc_lab.orchestrator step pilot1        # 筛选 + 全量评估，结果在 runs/pilot1/review/S5.md
```

| 阶段 | 做什么 | 谁判定 |
|---|---|---|
| S0 → **H0** | 课题文件生成只读契约（含预先登记的判定规则），绑定协议哈希 | 人签署 |
| S1 | 局限提取（Claude）⇄ 核验（OpenAI），最多 N 轮 | 模型 |
| S2 → **H1** | 想法生成（OpenAI）+ 查新（Claude，**未经检索核实**）；可 `revise` 带意见重生成 | 人选定 |
| S3 → **H2** | 引擎数值自检（对照 R spc）+ 全部基线在全过程网格上校准与评价 | 代码 + 人确认 |
| S4 | 实现（Claude）→ 静态检查 → 隔离子进程运行 → 筛选评审（OpenAI）→ 工程修复（≤N 次） | 代码闸门 + 模型 |
| S5 | 全网格在控验证 + 逐路径成对比较 + "严格更优"闸门 + 全量评审 | 代码闸门（评审不能推翻） |

- 每个审核点在 `runs/<id>/review/` 生成 Markdown 审核材料，里面附有审批命令。
- 审批记录写入 `approvals.jsonl`（署名、意见、协议哈希）；契约被改动时运行拒绝继续。
- 智能体写的方法代码：只能 import numpy/math，禁止文件/网络/反射；在独立子进程中运行，环境变量中不含任何密钥，有超时。**静态检查不是严格的安全沙箱**，用于拦住常见越界写法。
- 判定"严格更优"：焦点 δ 上相对最佳基线（逐单元事后挑选，偏保守）的平均 ARL1 相对改进，95% 下界 > margin，且新方法在控验证全部 ok；显著变差的单元单列。
- `llm/` 保存每次模型调用的输入输出，仅在本地，便于审计。

## 用免费的本地开源模型测试

`config/models.local.json` 通过 [Ollama](https://ollama.com) 调用本机开源模型：不产生费用，数据不出本机。

1. 安装 Ollama，并下载**两个来自不同家族**的模型（一个负责编码/写稿，一个负责评审）。24 GB 内存的 Mac 建议各选 7B–14B 级别；代码角色优先选代码能力强的模型。
2. 启动服务时放宽上下文长度（研究契约和结果表较长，默认上下文可能不够）：`OLLAMA_CONTEXT_LENGTH=16384 ollama serve`
3. 指定模型并自检：
   ```bash
   export SPC_LOCAL_MODEL_A=<编码模型名>   # 与 ollama list 中的名称一致
   export SPC_LOCAL_MODEL_B=<评审模型名>   # 必须与 A 不同
   python -m spc_lab.llm config/models.local.json --ping
   ```
4. 运行：`python -m spc_lab.orchestrator init topics/ar1_residual_ewma.json --run-id local1 --llm-config config/models.local.json`

预期：本地小模型的 JSON 格式与代码质量明显弱于 Claude/GPT，会更多触发格式重试、静态检查失败和工程修复循环。它适合检验流程和提示词，结果不代表大模型的研究水平。A、B 设为同一模型时运行会拒绝启动（写审分离检查）。

## 用 Claude 套餐附带的 API 额度

Max 等 claude.ai 套餐每月附带 API 额度（规则以官方说明为准：https://platform.claude.com/docs/en/about-claude/api-credits-for-subscribers）。额度只能用于 Claude，所以推荐 `config/models.claude-local.json`：Claude 负责编码、写稿、推导，本地开源模型负责评审、审稿（写审分离，评审侧免费）。

1. 在 claude.ai 的 Settings → Billing 把套餐关联到一个 Console 组织（只能关联一个，之后只能找客服更改）。
2. 登录 Console：`ant auth login`（需先安装 ant 命令行），或在 Console 创建 API key 后在自己的终端里 `export ANTHROPIC_API_KEY=...`。
3. 本地评审模型按上一节准备，设置 `SPC_LOCAL_MODEL_B`。
4. `python -m spc_lab.llm config/models.claude-local.json --ping` 自检后，用 `--llm-config config/models.claude-local.json` 运行。

## 多模型接口

所有智能体都按**角色**调用模型，不直接写死厂商：

```python
from spc_lab.llm import LLMRouter, LLMRequest, ChatMessage

router = LLMRouter.from_file("config/models.json")
resp = router.chat("reviewer", LLMRequest(
    system="你是 JQT 审稿人……",
    messages=[ChatMessage("user", "请审阅以下方法……")],
))
print(resp.provider, resp.model, resp.text)
```

| 适配器类型 | 覆盖范围 | 依赖 |
|---|---|---|
| `anthropic` | Claude（官方 SDK，流式，默认开启服务端拒答回退） | `anthropic>=1,<2`，Python ≥ 3.10 |
| `openai_compatible` | OpenAI，以及兼容 Chat Completions 协议的 DeepSeek、通义千问、Ollama、vLLM 等 | `openai>=1` |
| `claude_code_cli` | 通过 `claude -p` 执行编码类任务（可读写文件、跑代码） | 本机安装 Claude Code |
| `mock` | 离线空跑与测试 | 无 |

接入其他厂商：如果兼容 OpenAI 协议，只需在 `providers` 里加一项并填 `base_url`；否则写一个 `Provider` 子类，再调用 `register_provider_type()` 登记。

### 配置要点（`config/models.example.json`）

- **密钥只从环境变量读取**，配置文件里不写密钥。
- `model` 写成 `env:变量名` 表示从环境变量读取模型 ID（OpenAI 等厂商的模型 ID 请按你的账号填写）。
- `roles`：每个角色一串候选模型，按顺序尝试；遇到限流、网络错误、拒答或配置缺失时自动换下一个；请求本身无效（400）则直接报错。
- `separation`：成对角色必须由不同厂商家族担任，例如"写代码的"与"评审的"、"写稿的"与"审稿的"。配置冲突时加载即报错；回退时也不会落到对方家族。
- 默认分工：编码、写稿、理论推导用 Claude；评审、审稿、选题、元审稿用 OpenAI。
- 每次调用写入 `runs/_llm_calls.jsonl`：角色、模型、token、耗时、是否成功、提示词哈希。**不保存提示词原文**。

## 运行测试

```bash
python3 -m unittest discover -s tests -v
```

共 293 项（`tests/test_docs.py` 检查文档与教程里提到的文件、页面和按钮确实存在；`tests/test_draft.py` 检查报告正文草稿的三段内容、未满足的判断依据写进注意事项、各接口的方法句和 Word 里的正文；`tests/test_alarm.py` 在设定好变化位置和类型的模拟数据上检查变点估计、阶跃/漂移/波动变大/单点异常的判别、MYT 找出"关系被破坏"的变量、历史故障比对和窗口不跨过上一段报警；`tests/test_multivariate_msa.py` 把方差分析与 Montgomery 教材例子、Tukey 临界值与学生化极差分布表对照，检查量具 R&R 的平方和与方差分量相加、模拟数据上能找回设定的分量，以及 T² 第一阶段误报率约等于 α、贡献相加等于 T²、SPE 能发现相关关系被破坏；`tests/test_optimize.py` 把马尔可夫链 ARL 与文献表格和蒙特卡洛对照，检查四种优化方法在已知最优的函数上收敛、经济设计与细网格穷举一致、约束和输入检查；`tests/test_forecast.py` 检查回归斜率、AR(1) 系数与最小二乘一致、预测区间覆盖率、Holt-Winters 季节、GM(1,1) 教材例子和残差图报警；`tests/test_diagram.py` 检查每个模板排版后节点不重叠、箭头和分组框都在画布内，以及各种写错时的提示；`tests/test_report.py` 用 XML 解析检查 Word 文件的每个部分、核对 PDF 交叉引用表的位置、检查项目文件往返后数据不变；其中 `tests/test_interpret.py` 检查智能解读的分级规则，`tests/test_assistant.py` 用假的 AI 服务检查 AI 助手，不发真实请求）。在 `research` 环境中全部运行（约 1 分钟）；缺少 numpy、scipy 或 openai 时，相关测试会自动跳过（显示为 skipped），这时请用 `research` 环境或 `一键自检.command` 重跑。
