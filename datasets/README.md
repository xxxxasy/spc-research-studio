# SPC 研究用公开数据集目录

这个文件夹收集了适合做统计过程控制（SPC）研究的公开真实数据，方便你在不自己找数据的情况下，直接拿来画控制图、做多元监控、做故障诊断或因果分析。

数据分三种情况：

- **已放入仓库**：文件很小、许可明确允许再分发（美国政府作品 / 公有领域，或 MIT 这类宽松许可），直接在 `datasets/data/<名称>/` 里，打开就能用。控制台“数据”页把它们列为**内置数据集**，每份都写了用途和“怎么用”，点一下就能载入、体检、分析。
- **需要下载**：许可是 GPL / CC BY 但没能在整理时核对原文件、或文件稍大，所以没有放进仓库。用下面这条命令下载到 `datasets/downloads/<名称>/`（这个文件夹已被 `.gitignore` 忽略，不会被提交）。其中许可允许、文件小的几份（qcc 的 4 份、`skab`、`uci_synthetic_control`、`uci_steel_plates`、`uci_secom`）也可以在控制台“公开数据集目录”里点“下载到我的电脑”，下载后自动转成 CSV 并载入。
- **只给下载链接**：文件很大（GB 级）或许可要在网页上读（NASA、TEP 大规模仿真等），脚本只打印官方下载链接，请在浏览器里下载。

```bash
python datasets/download.py --list        # 看全部数据集
python datasets/download.py 名称          # 下载某一个，例如 python datasets/download.py uci_secom
```

下载前脚本会打印来源和许可，并提醒：**遵守每个数据集的许可是使用者自己的责任**。脚本只用 Python 标准库；下载的文件只当作数据读取，绝不会被执行；解压 zip 时会拒绝绝对路径和 `..` 路径；记录了 SHA-256 的文件下载后会自动校验，不一致就删除并报错。

> **许可核查日期：2026-12-12（第一批）、2026-12-15（新增的条目和“常用网站”）。** 许可和网址可能变化，正式发表论文或发布软件前，请再到各来源页面核对一次。
>
> 控制台不直接执行这个脚本来读目录：`python3 datasets/download.py --write-json` 会把目录写成 `data/catalog.json`（桌面版只打包 `data/` 时也能显示目录）。改了 `download.py` 里的目录后请重新运行这条命令，自检会检查两者一致。

## 总览

| 名称 | 类型 | 规模 | 许可 | 已放入仓库？ | 适合研究什么 |
|---|---|---|---|---|---|
| `nist_lithography` | 单变量连续，分层子组 | 450 行 × 7 列 | 美国政府作品（NIST-PD） | ✅ 是 | Xbar-R/S 图、合理子组、方差分量（批次/晶圆/位置） |
| `nist_wafer_defects` | 计数（缺陷数） | 25 行 × 2 列 | NIST-PD | ✅ 是 | c 图 |
| `nist_aerosol_particle_size` | 自相关时间序列 | 559 行 × 5 列 | NIST-PD | ✅ 是 | ARIMA 残差控制图、EWMA、自相关下的误报 |
| `nist_bj_series_f` | 自相关时间序列 | 70 行 | NIST-PD（原始数值出自 Box & Jenkins） | ✅ 是 | 负自相关、小样本时间序列监控 |
| `nist_gas_furnace` | 双变量时间序列 | 296 行 × 3 列 | NIST-PD（原始数值出自 Box, Jenkins & Reinsel） | ✅ 是 | 输入-输出关系、传递函数、多元/因果监控 |
| `nist_resistivity_gauge` | 测量系统分析 | 300 行 × 9 列 | NIST-PD | ✅ 是 | 量具研究（MSA）、多因素方差分量、检查标准控制图 |
| `nist_standard_resistor` | 长时间单变量序列 | 1000 行 × 5 列 | NIST-PD | ✅ 是 | 漂移、I-MR 图、CUSUM、趋势检测 |
| `qcc_pistonrings` | 单变量连续，子组 n=5 | 200 行 | GPL (>=2)（R 包 qcc） | ⬇️ 下载 | Xbar-R/S 图，第一/第二阶段 |
| `qcc_orangejuice` | 属性（不合格品数） | 54 行 | GPL (>=2) | ⬇️ 下载 | p 图 / np 图，第一/第二阶段 |
| `qcc_circuit` | 计数（不合格点数） | 46 行 | GPL (>=2) | ⬇️ 下载 | c 图 |
| `qcc_pcmanufact` | 单位缺陷数 | 20 行 | GPL (>=2) | ⬇️ 下载 | u 图 |
| `uci_synthetic_control` | 控制图模式（带标签） | 600 条 × 60 点 | CC BY 4.0 | ⬇️ 下载 | 控制图模式识别（正常/周期/趋势/阶跃） |
| `uci_secom` | 高维多元 + 合格/不合格标签 | 1567 × 591 | CC BY 4.0 | ⬇️ 下载（解压后 5 MB） | 高维监控、特征选择、缺失值、可解释故障检测 |
| `uci_hydraulic` | 多传感器、多采样率，带故障标签 | 2205 个周期，约 73 MB 压缩 | CC BY 4.0 | ⬇️ 下载（太大） | 状态监测、多元控制图、部件退化诊断 |
| `uci_steel_plates` | 多元 + 7 类缺陷标签 | 1941 × 27 | CC BY 4.0 | ⬇️ 下载 | 缺陷分类、可解释诊断 |
| `tep_braatz` | 多元化工过程，21 种故障 | 44 个文件，约 26 MB | 数据文件许可**未明确** | ⬇️ 下载 | 多元 SPC 基准（PCA、T²/Q）、故障诊断、因果溯源 |
| `tep_rieth` | 大规模 TEP 仿真 | 数 GB | **未能核实** | ✋ 手动下载 | 大样本异常检测、深度学习基准 |
| `cwru_bearing` | 振动信号，轴承故障标签 | 每个 .mat 约 4–6 MB | 页面**未写明许可** | ⬇️ 下载 | 振动监控、特征提取后的控制图、故障诊断 |
| `nist_heat_flow_meter` | 单变量，受控校准数据 | 195 行 | NIST-PD | ✅ 是 | 受控基准、I-MR 图、随机性与正态性检验 |
| `nist_filter_transmittance` | 短序列，强自相关 | 50 行 | NIST-PD | ✅ 是 | 采样过快导致的自相关，Shewhart 图前提 |
| `nist_josephson_cryothermometry` | 整数读数序列 | 700 行 | NIST-PD | ✅ 是 | 测量分辨率（离散化）对检验和控制图的影响 |
| `nist_ceramic_strength` | 析因试验 + 干扰因素 | 480 行 × 16 列 | NIST-PD | ✅ 是 | 方差分析、实验室/批次效应 |
| `nab_machine_temperature` | 工业传感器序列，4 段异常窗口 | 22695 行 | MIT（NAB 仓库） | ✅ 是 | 真实数据上的检出延迟比较、EWMA/CUSUM、残差图 |
| `skab` | 多传感器（8 个），异常与变点标签 | 5 个 CSV，约 1.2 MB | GPL-3.0 | ⬇️ 下载（网页可一键下载） | 多元异常检测、变点检测 |
| `uci_gas_drift` | 16 个传感器、36 个月的漂移 | 9.5 MB zip | CC BY 4.0 | ⬇️ 下载 | 传感器缓慢漂移、批次间分布变化 |
| `nasa_cmapss` | 发动机退化仿真，全寿命轨迹 | zip，大小未核实 | NASA 页面**无明确许可** | 🔗 只给链接 | 退化监控、剩余寿命、多元早期报警 |
| `nasa_ims_bearing` | 轴承全寿命振动 | 大（GB 级），大小未核实 | NASA 页面**无明确许可** | 🔗 只给链接 | 全寿命退化监控 |
| `tep_dtu_reinartz` | 扩展 TEP，28 种故障、6 种工况 | 大，大小未核实 | **未能核实** | 🔗 只给链接 | 多工况过程监控 |

关于“已放入仓库”的数据：NIST 的 11 个数据集全部来自 NIST 官方 GitHub 仓库 `usnistgov/dataplot`（与 e-Handbook 数据页同一批文件）；NAB 的 1 个来自 Numenta 官方 GitHub 仓库（MIT 许可，许可文本随数据一起放在文件夹里）。`data/` 总共约 1.2 MB。

关于 SHA-256：NIST、qcc、`tep_braatz` 的文件在 2026-12-12 实际下载并记录了 SHA-256，下载时会校验。UCI、CWRU 的网站在整理目录时的运行环境里无法访问，所以**没有记录哈希**；下载这些时脚本会打印实际算出的哈希，请你自己记录。

---

## 一、已放入仓库的数据（NIST，美国政府作品）

**许可说明（7 个数据集相同）**：NIST Dataplot 仓库按 NIST 公有领域声明发布（SPDX：`NIST-PD`，见 <https://raw.githubusercontent.com/usnistgov/dataplot/master/LICENSE.txt>）。NIST 的说明页 <https://www.nist.gov/open/license> 写明：NIST 雇员的作品在美国不受版权保护（17 U.S.C. §105），但在其他国家可能受保护；第三方写的内容可能另有版权。NIST 请求使用者**注明 NIST 为数据来源**，修改过的作品要注明改了什么。

**建议引用**：Source: National Institute of Standards and Technology (NIST), NIST/SEMATECH e-Handbook of Statistical Methods, <https://www.itl.nist.gov/div898/handbook/>

每个文件夹里有：原始 `.DAT` 文件（未改动）、整理好的 `.csv`（UTF-8，有表头，数值不变）、`SOURCE.txt`（来源、哈希、许可、修改说明）。

**读取方法（所有 CSV 通用）**：

```python
import pandas as pd
df = pd.read_csv("datasets/data/nist_lithography/lithography.csv")
```

不装 pandas 也可以用标准库：

```python
import csv
rows = list(csv.DictReader(open("datasets/data/nist_wafer_defects/wafer_defects.csv", encoding="utf-8")))
```

### nist_lithography — 光刻线宽

- 来源页：<https://itl.nist.gov/div898/handbook/pmc/section6/pmc61.htm>（e-Handbook 6.6.1 案例）
- 文件：`data/nist_lithography/LITHOGRA.DAT`、`lithography.csv`
- 内容：半导体光刻工序的线宽，来自 SEMATECH。30 个晶圆盒（cassette）× 每盒 3 片晶圆 × 每片 5 个位置 = 450 个测量。
- 变量：`cassette`、`wafer`、`site`（1–5）、`site_name`（top/left/center/right/bottom）、`linewidth`（线宽）、`run_seq`（顺序号）、`linewidth_cleaned`（NIST 提供的“清理后”线宽）。
- 已核对：均值 2.53228、标准差 0.69376，与手册页面一致。
- 适合：合理子组怎么选（按盒还是按片）、Xbar-R/S 图、嵌套方差分量、位置效应解释。

### nist_wafer_defects — 晶圆缺陷数

- 来源页：<https://itl.nist.gov/div898/handbook/pmc/section3/pmc331.htm>
- 文件：`MONITOR-6_3_3_1.DAT`、`wafer_defects.csv`
- 内容：25 片晶圆，每片 100 个芯片，记录每片的缺陷芯片数。
- 变量：`wafer_id`、`defects`。
- 已核对：总数 400、平均 16，与手册（UCL = 28，CL = 16，LCL = 4）一致。
- 适合：c 图、泊松假设检验、过度离散。

### nist_aerosol_particle_size — 气溶胶喷雾干燥颗粒尺寸

- 来源页：<https://itl.nist.gov/div898/handbook/pmc/section6/pmc62.htm>（e-Handbook 6.6.2 ARIMA 案例）
- 文件：`NEGIZ4.DAT`、`particle_size.csv`
- 内容：喷雾干燥装置按等时间间隔采集的颗粒尺寸，559 个点，有明显自相关。
- 变量：`particle_size`（第 3 列，手册分析的就是这一列）；`aux1`、`aux2`、`aux4`、`aux5` 是 NIST 没有命名的伴随变量（`aux5` 以 0.5 递增，看起来像时间，但文件没有说明）。
- 适合：自相关数据的控制图（ARIMA 残差图、EWMA）、说明普通 Shewhart 图在自相关下会误报。

### nist_bj_series_f — Box–Jenkins Series F（批次化工产率）

- 来源页：<https://itl.nist.gov/div898/handbook/pmc/section4/pmc449.htm>
- 文件：`F_SERIES.DAT`、`series_f.csv`
- 内容：70 个连续批次的化工产率。原始数值出自 Box & Jenkins (1970)《Time Series Analysis: Forecasting and Control》，由 NIST 收录。
- 变量：`t`（批次序号）、`yield`。
- 适合：负自相关（高低交替）、小样本时间序列建模后的监控。
- 注意：数值最早发表于教科书。数字本身在美国一般不受版权保护，NIST 也随公有领域仓库分发，但正式发布前建议再确认。

### nist_gas_furnace — Box–Jenkins Series J（燃气炉）

- 来源页：<https://itl.nist.gov/div898/handbook/pmc/section4/pmc451.htm>
- 文件：`GAS_FURNACE.DAT`、`gas_furnace.csv`
- 内容：燃气炉的输入甲烷流量和输出 CO₂ 浓度，每 9 秒一组，共 296 组。原始数值出自 Box, Jenkins & Reinsel (1994)。
- 变量：`t`、`gas_rate`（输入，ft³/min）、`co2_pct`（输出，CO₂ 百分比）。
- 适合：输入-输出（传递函数）建模、双变量监控、因果方向/滞后分析的示例。
- 注意：与 Series F 相同的教科书来源说明。

### nist_resistivity_gauge — 电阻率量具研究

- 来源页：<https://itl.nist.gov/div898/handbook/mpc/section6/mpc61.htm>
- 文件：`MPC61.DAT`、`resistivity_gauge.csv`
- 内容：用 5 个探头测 5 片检查标准晶圆的电阻率，分两轮（run），有日期、操作员、温度。
- 变量：`run`、`wafer_id`、`probe`、`month`、`day`、`operator`、`temperature`、`resistivity_avg`（6 次测量平均）、`resistivity_sd`（6 次测量标准差）。
- 适合：测量系统分析（重复性/再现性）、多因素方差分量、检查标准的 Xbar-S 图、温度作为协变量。

### nist_standard_resistor — 标准电阻 5 年测量

- 来源页：<https://itl.nist.gov/div898/handbook/datasets.htm>（文件 DZIUBA1.DAT）
- 文件：`DZIUBA1.DAT`、`standard_resistor.csv`
- 内容：NIST 一个标准电阻 1980–1985 年的 1000 次测量。
- 变量：`date`（ISO 日期，由文件中的月/日/两位年份拼成）、`month`、`day`、`year`、`resistance`（原文件只写“RESISTOR VALUE”，没有给单位）。
- 适合：缓慢漂移、I-MR 图、CUSUM、趋势检测、非等间隔时间序列。

### nist_heat_flow_meter — 热流计校准系数（2026-12-15 加入）

- 来源页：<https://www.itl.nist.gov/div898/handbook/eda/section4/eda4281.htm>（e-Handbook 1.4.2.8）
- 文件：`ZARR13.DAT`、`heat_flow_meter.csv`（列 `t`、`calibration_factor`）
- 已核对：均值 9.261460、标准差 0.022789，与手册 eda4283 页一致；手册结论是位置、波动、随机性、正态四个假设都成立。
- 适合：受控过程的基准数据、I-MR 图、和自相关数据对照。

### nist_filter_transmittance — 滤光片透射率（2026-12-15 加入）

- 来源页：<https://www.itl.nist.gov/div898/handbook/eda/section4/eda4261.htm>（e-Handbook 1.4.2.6）
- 文件：`MAVRO.DAT`、`filter_transmittance.csv`（列 `t`、`transmittance`）
- 已核对：均值 2.001856（手册 2.001857，四舍五入差异）；手册给出一阶自相关 0.94，结论是数据不随机。
- 适合：采样过快导致的自相关、Shewhart 图前提不成立时的后果。

### nist_josephson_cryothermometry — 约瑟夫森结低温计读数（2026-12-15 加入）

- 来源页：<https://www.itl.nist.gov/div898/handbook/eda/section4/eda4241.htm>（e-Handbook 1.4.2.4）
- 文件：`SOULEN.DAT`（每行 5 个读数）、`cryothermometry.csv`（按读取顺序展开，列 `t`、`counts`）
- 已核对：700 个读数，均值 2898.561、标准差 1.305（手册 eda4243 页 2898.562、1.305）。
- 适合：整数读数（测量分辨率）对正态性检验和控制图的影响。

### nist_ceramic_strength — 陶瓷强度加工试验（2026-12-15 加入）

- 来源页：<https://www.itl.nist.gov/div898/handbook/eda/section4/eda42a1.htm>（e-Handbook 1.4.2.10）
- 文件：`JAHANMI2.DAT`、`ceramic_strength.csv`（16 列：`run`、`lab`、`bar`、`test_set`、`strength`、`table_speed`、`down_feed`、`wheel_grit`、`direction`、`treatment`、`set_in_lab`、`coded_lab`、`rep`、`batch`、`sblab`、`set2`；编码因子保持 −1/+1）
- 已核对：480 行（纵向一半）；两个批次的均值 688.999、611.156，与手册 eda42a3 页一致。
- 适合：带干扰因素（实验室、批次）的析因试验、方差分析。

### nab_machine_temperature — 工业机器温度（NAB，2026-12-15 加入）

- 来源：Numenta Anomaly Benchmark，<https://github.com/numenta/NAB>，文件 `data/realKnownCause/machine_temperature_system_failure.csv`（未改动）
- 许可：NAB 仓库的 MIT 许可（<https://github.com/numenta/NAB/blob/master/LICENSE.txt>）；MIT 要求副本附带许可声明，所以 `LICENSE.txt` 原样放在同一文件夹。
- 建议引用：Ahmad, S., Lavin, A., Purdy, S., & Agha, Z. (2017). Unsupervised real-time anomaly detection for streaming data. *Neurocomputing* 262, 134–147。
- 内容：一台大型工业机器内部部件的温度，5 分钟一个点，2013-12-02 至 2014-02-19，共 22695 行。NAB 的说明：第一次异常是计划停机，第二次很难察觉、直接导致了第三次的灾难性故障。
- `anomaly_windows.csv`：从 NAB 的 `labels/combined_windows.json` 和 `combined_labels.json` 摘出的 4 段异常窗口（第 2127–2693、3704–4270、16058–16624、19233–19799 行）。
- 控制台载入时只取前 20000 行（“多图对比”页真实数据最多 2 万行，4 段窗口都在内），并加两列 `t`（行号）和 `in_anomaly_window`（窗口内为 1）。

---

## 二、需要下载的数据

### qcc_pistonrings / qcc_orangejuice / qcc_circuit / qcc_pcmanufact — Montgomery 教科书经典数据

- 来源：R 包 qcc 的 GitHub 仓库 <https://github.com/luca-scr/qcc>（作者 Luca Scrucca），文件在 `data/*.rda`
- 许可：qcc 的 DESCRIPTION 写 `License: GPL (>= 2)`。数据本身最早来自 D.C. Montgomery《Introduction to Statistical Quality Control》。因为 GPL 和教科书来源，**没有放进仓库**。
- 建议引用：Scrucca, L. qcc: Quality Control Charts (R package)；以及 Montgomery 的教科书。
- 下载：`python datasets/download.py qcc_pistonrings`（其他三个同理）。脚本会校验 SHA-256，并把 `.rda` 自动转成 `.csv`（脚本自带一个只读取数据的小解析器，不需要装 R）。
- 内容（已下载核对）：
  - `pistonrings`：活塞环内径，40 个样本 × 每样本 5 个 = 200 行；列 `diameter`、`sample`、`trial`（前 25 个样本为 TRUE，用作第一阶段）。
  - `orangejuice`：橙汁罐不合格数，54 个样本，每样本 50 罐；列 `sample`、`D`（不合格数）、`size`、`trial`（前 30 个 TRUE）。
  - `circuit`：电路板不合格点数，46 个样本，每样本 100 块板（一个检验单位）；列 `sample`、`x`、`size`、`trial`（前 26 个 TRUE）。
  - `pcmanufact`：电脑制造不合格点数，20 个样本，每样本 5 台；列 `x`、`size`。

### uci_synthetic_control — 合成控制图时间序列

- 来源页：<https://archive.ics.uci.edu/dataset/139/synthetic+control+chart+time+series>
- 许可：CC BY 4.0（页面原文 “This dataset is licensed under a Creative Commons Attribution 4.0 International (CC BY 4.0) license.”）
- 必须署名：Alcock, R. (1999). Synthetic Control Chart Time Series [Dataset]. UCI Machine Learning Repository. <https://doi.org/10.24432/C59G75>
- 规模：600 条序列 × 60 个点，zip 约 348 KB。
- 标签：按行排列，每类 100 条：1–100 正常、101–200 周期、201–300 上升趋势、301–400 下降趋势、401–500 向上阶跃、501–600 向下阶跃。
- 说明：数据是“合成”的（按公式生成），但它是控制图模式识别的经典基准。CC BY 4.0 本来允许放进仓库，只是整理目录时的环境访问不了 UCI 网站，没法下载核对，所以先放在下载脚本里。
- 下载：`python datasets/download.py uci_synthetic_control`；读取：`numpy.loadtxt("datasets/downloads/uci_synthetic_control/synthetic_control.data")`（文件名以解压结果为准）。

### uci_secom — 半导体制造 SECOM

- 来源页：<https://archive.ics.uci.edu/dataset/179/secom>
- 许可：CC BY 4.0
- 必须署名：McCann, M. & Johnston, A. (2008). SECOM [Dataset]. UCI Machine Learning Repository. <https://doi.org/10.24432/C54305>
- 规模：1567 个样本 × 591 个传感器特征；`secom.data` 5.1 MB（超过 2 MB，所以不放进仓库），zip 1.9 MB。
- 标签：`secom_labels.data` 里每行是 -1（合格）或 1（不合格）加时间戳；不合格 104 个（约 6.6%）。有缺失值（NaN）。
- 适合：高维多元监控、变量选择、缺失值处理、可解释的故障根因分析。
- 读取：`pd.read_csv(".../secom.data", sep=" ", header=None)`。

### uci_hydraulic — 液压系统状态监测

- 来源页：<https://archive.ics.uci.edu/dataset/447/condition+monitoring+of+hydraulic+systems>
- 许可：CC BY 4.0
- 必须署名：Helwig, N., Pignanelli, E., & Schütze, A. (2015). Condition monitoring of hydraulic systems [Dataset]. UCI Machine Learning Repository. <https://doi.org/10.24432/C5CW21>。相关论文（建议一并引用，请自行核对）：Helwig, Pignanelli & Schütze (2015), “Condition monitoring of a complex hydraulic system using multivariate statistics”, IEEE I2MTC。
- 规模：2205 个 60 秒工作周期；17 个传感器（压力 PS1–6、电机功率 EPS1 为 100 Hz；流量 FS1–2 为 10 Hz；温度、振动等为 1 Hz）；zip 约 73 MB。
- 标签（`profile.txt`）：冷却器状态（3/20/100%）、阀门状态（100/90/80/73%）、内泵泄漏（0/1/2）、蓄能器压力（130/115/100/90 bar）、稳定标志（0/1）。
- 适合：多元控制图、退化程度监控、多采样率数据融合、可解释诊断。

### uci_steel_plates — 钢板缺陷

- 来源页：<https://archive.ics.uci.edu/dataset/198/steel+plates+faults>
- 许可：CC BY 4.0
- 必须署名：Buscema, M., Terzi, S., & Tastle, W. (2010). Steel Plates Faults [Dataset]. UCI Machine Learning Repository. <https://doi.org/10.24432/C5J88N>
- 规模：1941 行 × 27 个特征 + 7 个缺陷类别指示列；zip 约 99 KB。
- 缺陷类别：Pastry、Z_Scratch、K_Scratch、Stains、Dirtiness、Bumps、Other_Faults。
- 说明：不是按时间排序的过程数据，更适合缺陷分类与可解释诊断，而不是传统控制图。和 Synthetic Control 一样，许可允许放进仓库，只是当时无法下载核对。

### tep_braatz — 田纳西-伊斯曼过程（Braatz 组经典数据）

- 来源：GitHub 镜像 <https://github.com/camaramm/tennessee-eastman-profBraatz>（第三方整理的 Braatz 课题组文件）
- 许可：镜像的说明里只对 Fortran 代码给了伊利诺伊大学的宽松许可；**数据文件本身没有明确许可**，所以不放进仓库。
- 建议引用：Downs & Vogel (1993), “A plant-wide industrial process control problem”, Computers & Chemical Engineering 17:245–255；Chiang, Russell & Braatz (2001)《Fault Detection and Diagnosis in Industrial Systems》，Springer。
- 规模：44 个文本文件，共约 26 MB；全部记录了 SHA-256，下载时校验。
- 内容：52 个变量（41 个测量 XMEAS + 11 个操作变量 XMV），3 分钟采样。`d00.dat` 是正常训练数据，**存储方向是转置的（52 行 × 500 列）**；`dNN.dat`（480 行 × 52）是故障 NN 的训练数据；`dNN_te.dat`（960 行 × 52）是测试数据。按文献通常的说法，测试集在第 161 个样本（第 8 小时）引入故障，请以 Chiang 等人的书为准。
- 适合：多元 SPC 基准（PCA 的 T²/Q 图、动态 PCA）、故障诊断、贡献图和因果溯源的可解释性对比。
- 读取：`numpy.loadtxt("datasets/downloads/tep_braatz/d01_te.dat")`；`d00.dat` 读入后要 `.T` 转置。

### tep_rieth — 大规模 TEP 仿真数据（Rieth 等，2017）

- 来源：Harvard Dataverse，<https://doi.org/10.7910/DVN/6C3JR1>
- 许可：**未能核实**（整理时 Dataverse 页面无法读取）。请打开页面自己看条款。
- 引用：Rieth, C. A., Amsel, B. D., Tran, R., & Cook, M. B. (2017). Additional Tennessee Eastman Process Simulation Data for Anomaly Detection Evaluation. Harvard Dataverse.
- 规模：数 GB（R 的 `.RData` 格式）。
- 下载：脚本不会自动下载，只会打印说明；请在浏览器里手动下载到 `datasets/downloads/tep_rieth/`。
- 另一个可参考的扩展 TEP 数据：DTU 的 Reinartz 等 (2021) 数据 <https://data.dtu.dk/articles/dataset/Tennessee_Eastman_Reference_Data_for_Fault-Detection_and_Decision_Support_Systems/13385936>，含 28 种故障和 6 种工况；整理时页面上没有看到许可，未列入下载脚本。

### cwru_bearing — 凯斯西储大学轴承数据

- 来源页：<https://engineering.case.edu/bearingdatacenter>
- 许可：数据页面**没有写任何许可或使用条款**（2026-12-12 查看），只有页脚的大学版权声明。所以不放进仓库。业内通常引用 CWRU Bearing Data Center 网站。
- 脚本下载的 4 个文件（12k 采样、驱动端、电机负载 0 HP、约 1797 rpm）：`97.mat` 正常、`105.mat` 内圈故障 0.007 英寸、`118.mat` 滚动体故障 0.007 英寸、`130.mat` 外圈故障 0.007 英寸（6 点钟方向）。更多文件见网站的数据页。
- 适合：振动信号特征（RMS、峭度）提取后做控制图、故障诊断、可解释特征。
- 读取：`.mat` 是 MATLAB 格式，需要 `scipy.io.loadmat`（scipy 不是标准库，需要另外安装）。

### skab — Skoltech 异常基准（2026-12-15 加入）

- 来源：<https://github.com/waico/SKAB>
- 许可：GPL-3.0（仓库的 LICENSE）。因为是 GPL，没有放进仓库；GPL 允许下载使用，控制台可以一键下载。
- 引用：Katser, I. D., & Kozitsin, V. O. (2020). Skoltech Anomaly Benchmark (SKAB). Kaggle. <https://doi.org/10.34740/KAGGLE/DSV/1693952>
- 脚本下载 35 个文件里的 5 个（都记录了 SHA-256）：`anomaly-free.csv`（无故障，9405 行）、`valve1_0.csv`、`valve1_1.csv`、`valve2_0.csv`、`other_13.csv`。分号分隔；列为 `datetime`、两个加速度计、电流、压力、温度、热电偶、电压、流量，带故障的文件最后两列是 `anomaly`、`changepoint`（0/1）。
- 适合：多元异常检测与变点检测、检出延迟。

### uci_gas_drift — 气体传感器阵列漂移（2026-12-15 加入）

- 来源页：<https://archive.ics.uci.edu/dataset/224/gas+sensor+array+drift+dataset>；许可 CC BY 4.0（页面原文 “This dataset is licensed under a Creative Commons Attribution 4.0 International (CC BY 4.0) license.”）
- 引用：Vergara, A. (2012). Gas Sensor Array Drift Dataset [Dataset]. UCI Machine Learning Repository. <https://doi.org/10.24432/C5RP6W>
- 规模：13910 个样本、16 个传感器 × 8 个特征，分 10 个时间批次；zip 9.5 MB。文件是稀疏的 `标签 特征号:值` 文本格式，载入控制台前要先转换。

### UCI 数据的“下载到我的电脑”

`uci_synthetic_control`、`uci_steel_plates`、`uci_secom` 在控制台里下载后会自动转成 CSV：合成控制图是宽表（`series`、`pattern`、`x1`–`x60`）；钢板缺陷加了表头和一列 `fault`；SECOM 因为控制台每份数据最多 500 列，拆成 `secom_part1.csv`、`secom_part2.csv` 两份（都带 `row`、`timestamp`、`pass_fail`）。转换只接受数字，其他内容一律报错。2026-12-15 再次打开了四个 UCI 页面，许可都是 CC BY 4.0。

---

## 三、只给下载链接的数据

### nasa_cmapss — NASA 涡扇发动机退化仿真（C-MAPSS）

- 来源：NASA 预测中心（PCoE）数据仓库 <https://www.nasa.gov/content/prognostics-center-of-excellence-data-set-repository>
- 下载链接：<https://phm-datasets.s3.amazonaws.com/NASA/6.+Turbofan+Engine+Degradation+Simulation+Data+Set.zip>
- 许可：页面**没有写明许可**（2026-12-15 查看），只说使用者自担风险，并请发表时致谢该数据仓库和数据提供者。data.gov 上对应条目写 “License not specified”。
- 引用：Saxena, A., Goebel, K., Simon, D., & Eklund, N. (2008). Damage propagation modeling for aircraft engine run-to-failure simulation. PHM 2008。
- 内容：FD001–FD004 四组，每行是发动机编号、循环数、3 个工况设定、21 个传感器。

### nasa_ims_bearing — NASA / IMS 轴承全寿命数据

- 来源同上；下载链接：<https://phm-datasets.s3.amazonaws.com/NASA/4.+Bearings.zip>
- 许可同上（页面无明确许可）。引用：Qiu, H., Lee, J., Lin, J., & Yu, G. (2006). Wavelet filter-based weak signature detection method and its application on rolling element bearing prognostics. *Journal of Sound and Vibration* 289, 1066–1090。
- 内容：3 次全寿命试验，每个文件是 1 秒的振动快照；解压后很大。

### tep_dtu_reinartz — 扩展 TEP 数据（DTU）

- 来源页：<https://data.dtu.dk/articles/dataset/Tennessee_Eastman_Reference_Data_for_Fault-Detection_and_Decision_Support_Systems/13385936>
- 许可：2026-12-15 读取页面时没有读到许可，**未能核实**，请在浏览器里查看。
- 引用：Reinartz, C., Kulahci, M., & Ravn, O. (2021). An extended Tennessee Eastman simulation dataset for fault-detection and decision support systems. *Computers & Chemical Engineering*。

另外 `tep_rieth`（Harvard Dataverse，<https://doi.org/10.7910/DVN/6C3JR1>）和 `cwru_bearing`（数据下载页 <https://engineering.case.edu/bearingdatacenter/download-data-file>）也在控制台里显示下载链接。

---

## 四、常用开源数据集网站

（2026-12-15 打开核对过网址）

| 网站 | 能找到什么 |
|---|---|
| UCI Machine Learning Repository <https://archive.ics.uci.edu/> | 每个数据集写明许可（多为 CC BY 4.0）；SECOM、钢板缺陷、液压系统、合成控制图模式、气体传感器漂移 |
| NIST/SEMATECH e-Handbook 数据集 <https://www.itl.nist.gov/div898/handbook/datasets.htm> | 统计手册全部案例数据，公有领域；控制图、量具、时间序列的教科书级实测数据 |
| NASA 预测中心数据仓库 <https://www.nasa.gov/content/prognostics-center-of-excellence-data-set-repository> | 发动机、轴承、电池、铣削等全寿命退化数据，直接给 zip |
| PHM Society 数据挑战赛 <https://phmsociety.org/data-challenge/> | 历年故障诊断与健康管理竞赛数据 |
| Harvard Dataverse <https://dataverse.harvard.edu/> | 论文配套数据，有 DOI，如 Rieth 等的大规模 TEP 仿真 |
| Zenodo <https://zenodo.org/> | CERN 和 OpenAIRE 运营的开放仓库，很多过程监控论文的数据和代码 |
| Kaggle Datasets <https://www.kaggle.com/datasets> | 社区上传的数据（含 SKAB），许可因数据集而异，转载的要追溯原始出处 |
| OpenML <https://www.openml.org/> | 开放的机器学习数据和实验平台，适合找分类/异常检测基准 |
| Hugging Face Datasets <https://huggingface.co/datasets> | 大型数据集目录；原 Papers with Code 已于 2025 年 7 月停止服务，其数据集索引的存档在 Hugging Face |
| GitHub <https://github.com/> | NAB、SKAB、TEP 镜像等基准，下载链接稳定；注意仓库许可（GPL 等） |

---

## 五、运行自检

```bash
python -m unittest discover -s datasets -p "test_*.py" -v
```

它会检查：仓库内每个 CSV 都存在、能解析、行列数正确；原始文件哈希没变；与手册公布的均值一致；总大小不超标；`download.py --list` 能运行；目录里每条都有中文说明、许可、出处和链接；`data/catalog.json` 与 `download.py` 一致；UCI 转换器在小样例上正确、遇到非数字会报错。
