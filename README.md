# SPC Research Studio

统计过程控制（SPC）方法研究的科研工作台：把 ScientistTwo 式的"找局限 → 想法 → 筛选 → 全量评估 → 消融 → 写稿 → 审稿"闭环适配到 SPC，并在关键节点加入人工审核。

| 目录 | 内容 |
|---|---|
| [`spc-lab/`](spc-lab/) | Python 后端：SPC 蒙特卡洛实验引擎（对照 R spc 验证）、多模型接口（Claude / OpenAI / 本地开源模型）、研究闭环编排器与人工审核点 |
| [`workbench/`](workbench/) | 网页工作台（原 ChatGPT Sites 版）：研究记录、规范冻结、经典控制图、Zotero / Obsidian 同步 |
| [`datasets/`](datasets/) | SPC 研究用公开数据集目录：7 个小数据集已放入仓库，另有 11 个可一键下载（含许可与来源说明） |
| [`docs/`](docs/) | 现状审查报告与 ScientistTwo 整合方案、实施进度 |
| [`scripts/`](scripts/) | 维护脚本 |

## SPC 科研控制台（唯一入口）

在访达里双击 [`spc-lab/启动控制台.command`](spc-lab/启动控制台.command)，浏览器会打开一个本机网页。模拟、蒙特卡洛、数据、（陆续加入的）控制图、过程能力、检验和 AI 助手都在这里完成，计算全部走 `spc-lab` Python 引擎。模拟生成的数据可以"存为数据集"，和导入的真实数据一样用于后面的分析。旧的 `启动模拟工作台.command` 仍可用，打开的是同一个控制台。

"模拟与 ARL"页：

- **选场景**：12 个预设，覆盖小偏移、偏移大小未知、在控误报、强自相关、厚尾、偏态（伽马、对数正态）、方差增大、标准差放大、渐进漂移，两个多元场景，以及机器学习控制图和 MEWMA 的对比。
- **单条路径演示**：生成一条带故障的模拟数据，画出各控制图的统计量、控制限和报警点，可下载 CSV。
- **蒙特卡洛 ARL 比较**：所有控制图先校准到同一个目标 ARL₀ 并独立验证，再比较各偏移量下的 ARL（τ>1 时为条件检测延迟 CED），附蒙特卡洛标准误。

控制图可以从"控制图库"里选：除常用的 Shewhart、EWMA、CUSUM 外，还有西方电气判异规则、自适应 EWMA、GLR、移动极差、EWMS 和尺度 CUSUM，参数都可调（详见 [spc-lab/README.md](spc-lab/README.md#控制图库)）。把"变量个数"设为 2 以上就是多元模拟，可选 Hotelling T²、MEWMA、两种多元 CUSUM 和 PCA（T² / SPE）。还有 5 种机器学习控制图：k 近邻、核密度、孤立森林、SVDD（一类 SVM）和自编码器，用在控数据训练，单变量、多元都能用。

"数据"页：列出当前所有数据集（模拟或导入），显示每列的有效值、缺失值、均值、标准差和最值，预览前 100 行；也可以直接按"模拟"页的设置生成指定行数、换算到实际量纲（均值、标准差）的模拟数据。数据集只保存在控制台运行期间的内存里。

导入文件：支持 CSV / TXT（逗号、制表符、分号分隔，自动识别 UTF-8 和 GBK 编码）和 Excel `.xlsx`（旧版 `.xls` 请先在 Excel 里另存为 `.xlsx`）。选好文件后先看原始内容，可选工作表、跳过开头的说明行、指定第一行是不是列名；空白、NA、`*`、`#N/A` 等记为缺失值，`20%` 读作 0.2；整列都能读成数字的为数值列，其余为文字列。Excel 只读单元格里保存的值，不执行公式和宏。导入后可在"整理当前数据集"里只保留部分列、删去缺失行、按固定大小加子组列，或把"一行一个子组、每列一个测量值"的宽表合成一列。每个操作都生成新数据集，原数据不变。每个数据集都可以"导出 CSV"（带 BOM，Excel 打开中文不乱码）。

"分析"页：对任一数据集（模拟或导入）做

- **正态性检验**：Shapiro-Wilk（Royston 算法，与 R `shapiro.test` 一致）、Anderson-Darling（与 Minitab 相同的 p 值公式）、正态概率图和描述统计（含偏度、峰度）。
- **过程能力**：Cp、CPL、CPU、Cpk（组内）和 Pp、PPL、PPU、Ppk、Cpm（整体），Pp/Ppk 置信区间，观测与预期不合格品率（PPM），直方图叠加组内、整体两条正态曲线和规格线。组内标准差：单值数据用平均移动极差或移动极差中位数；有子组（按一列分组或每几行一组）时用合并标准差、R̄ 或 S̄，与 Minitab 默认一致。数据不正态时会提示，可选 Box-Cox 变换（最大似然估计 λ 并给出置信区间，也可手动指定）。
- **假设检验**：单样本、双样本（Welch 或等方差）、配对 t 检验；单因子方差分析；单比例（精确二项或正态近似）、双比例（z 检验加 Fisher 精确检验，可直接填汇总数）；单方差（卡方）、双方差（F 加 Brown-Forsythe/Levene）、多组等方差；符号检验、Wilcoxon 符号秩、Mann-Whitney（小样本无结时用精确分布）。可选双侧或单侧，结果给出统计量、p 值、估计值和置信区间或置信界，两组数据可以是"一列数据加一列分组"或"每组一列"。

"AI 助手"页：用自己的 Claude 或 OpenAI API 密钥，让 AI 调用控制台的功能来回答问题、做模拟和分析、讨论研究想法。

- **它能做什么**：查看和预览数据集、查看控制图库和预设、生成模拟数据、跑单条路径演示和蒙特卡洛 ARL 比较、做正态性检验、过程能力分析和各类假设检验、整理数据集。一共 11 个功能，和网页上的按钮走同一套计算和输入上限；它不能运行任意代码、删除数据或读写你电脑上的文件。
- **数字从哪来**：AI 被要求只引用控制台算出的数字，把计算结果和一般知识分开说；每次回答下面都能点开看它调用了哪些功能、输入和结果是什么，方便核对。
- **怎么连接**：选 Claude 或 OpenAI，填模型名（在服务商的模型列表里查）和 API 密钥，点"保存"。密钥默认只保存在本次运行的内存里；勾选"记住密钥"才会写到你电脑上的 `~/.spc-lab/assistant.json`（只有你自己的账户能读，不在项目文件夹里，不会进 Git）。也可以用环境变量 `ANTHROPIC_API_KEY` / `OPENAI_API_KEY`。"接口地址"可以改成兼容 OpenAI 格式的其他服务或本机模型（如 `http://127.0.0.1:11434/v1`）。
- **费用和隐私**：你的问题、对话和控制台算出的结果摘要会发给你选的 AI 服务，按你自己账户的价格计费；原始数据不会整份发送，只发 AI 通过功能查看到的部分（预览最多 50 行）。

计算全部调用 `spc-lab` 引擎（与 R spc 包对照验证过），网页只负责界面；服务只在本机 127.0.0.1 运行。熟悉终端也可以在 `spc-lab` 目录运行 `python -m spc_lab.studio`。

`workbench/` 里 ChatGPT Sites 导出的网页工作台（研究记录、规范冻结、Zotero / Obsidian 同步）保持原样，不再承担计算；它的 JavaScript 模拟器口径与引擎不完全一致，计划在控制台功能覆盖后退役。

## 快速开始

**不熟悉终端**：在访达里双击 [`spc-lab/一键自检.command`](spc-lab/一键自检.command)。它会自动找到合适的 Python（优先用 conda 的 `research` 环境；没有的话在 `spc-lab/.venv` 建一个独立环境并装好依赖），然后运行全部测试，用中文告诉你结果。第一次打开如果 macOS 提示"无法验证开发者"，右键该文件 → 打开。

**熟悉终端**（需要 Python ≥ 3.10；Mac 自带的 `python3` 通常是 3.9，版本不够，请用 conda 环境或从 python.org 安装 3.12）：

```bash
cd spc-lab
pip install "numpy>=1.26" "scipy>=1.11" "anthropic>=1,<2" "openai>=1"   # Python ≥ 3.10
python -m unittest discover -s tests                                     # 全部测试，约 40 秒
python -m spc_lab.engine run examples/ar1_small_shift.json -o runs/demo.json
python -m spc_lab.orchestrator init topics/ar1_residual_ewma.json --run-id demo --mock   # 离线空跑研究闭环
```

模型配置、本地开源模型、Claude 套餐 API 额度的用法见 [`spc-lab/README.md`](spc-lab/README.md)；工作台的构建与同步见 [`workbench/README.md`](workbench/README.md)。

## 进度

- P1 实验引擎：完成
- P2 研究闭环 S0–S5 与审核点 H0–H2（命令行版）：完成，离线模拟模型下全流程跑通
- 待做：真实模型试点、审核队列接入网页工作台、P3（想法进化、消融、理论互校、写稿、模拟审稿）

## 持续更新

- **日常开发**：在本地修改后 `git add`、`git commit`、`git push`。每次推送 GitHub Actions 会自动运行 `spc-lab` 与 `workbench` 的测试（见 `.github/workflows/tests.yml`）。较大的改动建议新建分支并开 Pull Request，测试通过后再合并。
- **更新网页工作台**：在 ChatGPT 重新导出源码包后运行 `scripts/update_workbench.sh 源码包.zip`，再用 `git diff workbench/` 审阅改动并提交。
- **不入库的内容**：`spc-lab/runs/`（实验结果与模型调用记录）、`spc-lab/config/models.json`（个人模型配置）、密钥与 `.env*`、工作台的 Sites 项目配置和个人研究偏好文件。密钥只放环境变量。

## 说明

- 工作台研究规则 `workbench/prompts/research-rules-source/` 中的 `user-profile.md`（个人研究偏好）未公开；`provenance.json` 中保留了它的哈希。
- 本仓库尚未选择开源许可证；在添加 LICENSE 之前，他人默认没有复用代码的授权。

## 已知问题

- **网页工作台的"方差膨胀"实际放大的是标准差**：`workbench/src/simulation.js` 中该故障写作 `x *= 1 + δ`，方差因此放大 (1+δ)²，而 `workbench/README.md` 写的是"方差故障乘以 1+delta"。`spc-lab` 引擎已用 `sd_scale` 与 `variance_scale` 两个名称区分。对比两边结果、或在论文中引用工作台数值时，请按"标准差倍数 1+δ"理解。
- **两套模拟器**：`workbench/` 里有一个早期的 JavaScript 模拟器，与 `spc-lab` 引擎口径不完全一致（例如上面的方差故障）。新功能只接入 `spc-lab` 引擎；旧模拟器暂时保留，计划在控制图库迁移完成后退役。
- `workbench/` 下的文件会被 `scripts/update_workbench.sh` 用新的 ChatGPT 导出包整体覆盖，上面这个问题请在源头（ChatGPT Sites 项目）修正，直接改仓库里的文件会在下次更新时丢失。
