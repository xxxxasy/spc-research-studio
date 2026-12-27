"""数据页用到的三类数据：

- 内置数据集（BUILTINS）：仓库 datasets/data 里已经放好的真实公开数据（美国 NIST 公有领域数据、NAB 的 MIT 许可数据），
  带出处、许可、引用和“怎么用”，可以直接拿来做研究、写进论文。
- 示例数据（EXAMPLES）：几份固定随机种子的模拟数据，故障位置已知，用来学各页功能（教程都用它们）。
  这两类都不会在启动时自动放进数据集列表：第一次打开时列表是空的，用户点“载入示例数据”“运行示例”、跟着教程做
  或在目录里点“载入”时才放（load_examples、samples_api、load_builtin）。其中最常用的几份（autoload）和全部模拟示例
  组成“载入示例数据”一次放入的 AUTO_NAMES。启动时只放回用户自己保存的东西（load_samples）。
- 公开数据集目录（catalog_api）：datasets/download.py 整理的公开 SPC 数据，仓库里没有的给出下载链接；
  许可允许、文件小的可以在网页上点“下载到我的电脑”（load_public_api 的 download）。

仓库目录不在时（例如单独安装了 spc-lab）只有模拟的示例数据；打包成桌面版时从打包目录里的 datasets 读。
"""
from __future__ import annotations

import json
import os
import sys
from collections import OrderedDict
from pathlib import Path
from typing import Any, Dict, List

import numpy as np

from . import importer
from .api import InputError
from .store import STORE


def _datasets_root() -> Path:
    """仓库的 datasets 目录；桌面版（PyInstaller 打包）从 sys._MEIPASS/datasets 读，在线演示从
    SPC_LAB_RESOURCES/datasets 读（统一由 resources.py 查找）。"""
    from . import resources
    return resources.datasets_dir()


REPO_DATASETS = _datasets_root()
DATA_DIR = REPO_DATASETS / "data"
BUILTIN_PREFIX = "内置："

# 页面代号 → 中文名（和网页里“用它分析…”菜单一致；health = 本页的“数据体检”）
PAGES = {"cc": "质量控制图", "analysis": "统计分析", "msa": "多元与测量", "forecast": "预测",
         "alarm": "可解释报警", "cmp": "多图对比", "health": "数据体检"}

# ---------------------------------------------------------------- 内置数据集
# key 和 datasets/download.py 目录里的名称相同（许可、出处、引用从目录读）。
# steps 是 2–4 步具体做法；pages 是适合的页面；columns 是建议先看的列；time_col / label_col 供“数据体检”用。
BUILTINS: List[Dict[str, Any]] = [
    {"key": "nist_lithography", "file": "nist_lithography/lithography.csv", "autoload": True,
     "name": "内置：光刻线宽（NIST 实测）", "name_en": "Built-in: lithography line width (NIST)",
     "purpose": "半导体光刻工序的线宽：30 个晶圆盒 × 每盒 3 片 × 每片 5 个位置，共 450 个测量。研究“合理子组怎么分”和方差分量的标准案例。",
     "purpose_en": "Line width from a semiconductor lithography step: 30 cassettes × 3 wafers × 5 sites = 450 measurements. The standard case for choosing rational subgroups and for variance components.",
     "steps": ["在“质量控制图”页选本数据集，控制图选 X̄-S，数据列 linewidth，子组方式“按一列分组”，分组列 cassette（30 个子组，每组 15 个）。",
               "很多点出界并不一定是失控：组内只有盒内波动，盒间波动没算进控制限，这正是合理子组的问题；可以对照 NIST 手册 6.6.1 节的讨论。",
               "在“多元与测量”页选“方差分析”，响应 linewidth，因子 cassette 和 site，比较盒间和位置的效应。",
               "在本页“数据体检”里选本数据集，时间列选 run_seq，看自相关和分组结构的提示。"],
     "steps_en": ["On Control charts pick this dataset, chart X̄-S, column linewidth, subgroups “by a column”, column cassette (30 subgroups of 15).",
                  "Many points outside the limits need not mean an out-of-control process: the limits contain only within-cassette variation. Compare with NIST e-Handbook section 6.6.1.",
                  "On Multivariate & MSA choose ANOVA, response linewidth, factors cassette and site.",
                  "In Data health check on this page pick this dataset with time column run_seq."],
     "pages": ["cc", "msa", "health"], "columns": ["linewidth"], "time_col": "run_seq"},
    {"key": "nist_wafer_defects", "file": "nist_wafer_defects/wafer_defects.csv", "autoload": True,
     "name": "内置：晶圆缺陷数（NIST 实测）", "name_en": "Built-in: wafer defect counts (NIST)",
     "purpose": "25 片晶圆、每片 100 个芯片的缺陷芯片数。计数型控制图（C 图）的教科书案例。",
     "purpose_en": "Defective chips on 25 wafers of 100 chips each. A textbook case for the c chart.",
     "steps": ["在“质量控制图”页选本数据集，控制图选“C 图（缺陷数）”，数据列 defects（每片晶圆是一个检验单位）。",
               "对照 NIST 手册 6.3.3.1 节：中心线 16，上控制限约 28，下控制限约 4。",
               "在数据集预览的“列概况”里比较 defects 的方差和均值：方差明显大于均值时说明过度离散，C 图会误报偏多。"],
     "steps_en": ["On Control charts pick this dataset, chart C, column defects (one wafer = one inspection unit).",
                  "Compare with NIST e-Handbook 6.3.3.1: centre line 16, UCL about 28, LCL about 4.",
                  "In the column summary compare the variance of defects with its mean; a much larger variance means over-dispersion."],
     "pages": ["cc", "health"], "columns": ["defects"]},
    {"key": "nist_standard_resistor", "file": "nist_standard_resistor/standard_resistor.csv", "autoload": True,
     "name": "内置：标准电阻 5 年漂移（NIST 实测）", "name_en": "Built-in: standard resistor drift (NIST)",
     "purpose": "NIST 一个标准电阻 1980–1985 年的 1000 次测量，有缓慢漂移。适合研究漂移检测、趋势和 CUSUM。",
     "purpose_en": "1000 measurements of a NIST standard resistor, 1980–1985, with slow drift. For drift detection, trends and CUSUM.",
     "steps": ["在“质量控制图”页选本数据集，控制图选 I-MR，数据列 resistance：能看到一路上升的漂移。",
               "在“预测”页选本数据集，列 resistance，模型选 ARIMA（p、d、q 自动），看漂移去掉后的残差是否受控。",
               "在本页“数据体检”里选本数据集（时间列 date 会自动识别），看趋势和非平稳的提示。"],
     "steps_en": ["On Control charts use I-MR on resistance: the upward drift is clear.",
                  "On Forecast fit ARIMA (automatic orders) to resistance and check whether the residuals are in control.",
                  "Run the Data health check on this dataset (time column date is detected automatically)."],
     "pages": ["cc", "forecast", "health"], "columns": ["resistance"], "time_col": "date"},
    {"key": "nist_aerosol_particle_size", "file": "nist_aerosol_particle_size/particle_size.csv",
     "name": "内置：喷雾干燥颗粒尺寸（NIST 实测）", "name_en": "Built-in: spray-dryer particle size (NIST)",
     "purpose": "喷雾干燥装置按等时间间隔采集的 559 个颗粒尺寸，自相关很强。说明普通 Shewhart 图在自相关下会大量误报。",
     "purpose_en": "559 equally spaced particle sizes from a spray dryer with strong autocorrelation. Shows why plain Shewhart charts give many false alarms on autocorrelated data.",
     "steps": ["在本页“数据体检”里选本数据集、列 particle_size：会提示强自相关，并建议残差控制图或 EWMA。",
               "在“质量控制图”页用 I-MR 图画 particle_size：会看到很多“出界”，这是自相关造成的误报。",
               "在“预测”页选 ARIMA、列 particle_size，看自动选出的阶数和残差（NIST 手册 6.6.2 节的做法）。"],
     "steps_en": ["Run the Data health check on particle_size: strong autocorrelation is flagged with advice for residual charts or EWMA.",
                  "An I-MR chart of particle_size shows many “signals” caused by autocorrelation.",
                  "On Forecast fit ARIMA to particle_size and look at the residuals (NIST e-Handbook 6.6.2)."],
     "pages": ["health", "cc", "forecast"], "columns": ["particle_size"]},
    {"key": "nist_bj_series_f", "file": "nist_bj_series_f/series_f.csv",
     "name": "内置：Box-Jenkins 批次产率 Series F", "name_en": "Built-in: Box-Jenkins Series F batch yields",
     "purpose": "70 个连续批次的化工产率，相邻批次高低交替（负自相关）。小样本时间序列建模后再监控的经典数据。",
     "purpose_en": "70 consecutive batch yields that alternate high and low (negative autocorrelation). Classic small time series for model-then-monitor.",
     "steps": ["在本页“数据体检”里选本数据集、列 yield：看到一阶自相关为负。",
               "在“质量控制图”页画 yield 的 I-MR 图：负自相关让移动极差偏大，控制限偏宽。",
               "在“预测”页对 yield 拟合 ARIMA，再看残差是否接近独立。"],
     "steps_en": ["Run the Data health check on yield: the lag-1 autocorrelation is negative.",
                  "An I-MR chart of yield has wide limits because the moving ranges are inflated.",
                  "Fit ARIMA to yield on Forecast and check the residuals."],
     "pages": ["health", "cc", "forecast"], "columns": ["yield"], "time_col": "t"},
    {"key": "nist_gas_furnace", "file": "nist_gas_furnace/gas_furnace.csv",
     "name": "内置：燃气炉输入与输出 Series J", "name_en": "Built-in: gas furnace Series J",
     "purpose": "燃气炉的输入甲烷流量 gas_rate 和输出 CO₂ 浓度 co2_pct，每 9 秒一组，共 296 组。输入-输出、带滞后的双变量监控。",
     "purpose_en": "Gas furnace input gas_rate and output co2_pct every 9 s, 296 pairs. For input-output relations and lagged bivariate monitoring.",
     "steps": ["在本页“数据体检”里选本数据集，列选 gas_rate 和 co2_pct：看两列的自相关和相关。",
               "在“多元与测量”页选“Hotelling T² 多元控制图”，列 gas_rate、co2_pct，阶段选第一阶段。",
               "在“预测”页分别对 gas_rate 和 co2_pct 拟合 ARIMA，比较残差。"],
     "steps_en": ["Run the Data health check with columns gas_rate and co2_pct.",
                  "On Multivariate & MSA run a Hotelling T² chart (Phase I) on gas_rate and co2_pct.",
                  "Fit ARIMA to each column on Forecast and compare the residuals."],
     "pages": ["health", "msa", "forecast"], "columns": ["gas_rate", "co2_pct"], "time_col": "t"},
    {"key": "nist_resistivity_gauge", "file": "nist_resistivity_gauge/resistivity_gauge.csv",
     "name": "内置：电阻率量具研究（NIST 实测）", "name_en": "Built-in: resistivity gauge study (NIST)",
     "purpose": "用 5 个探头测 5 片检查标准晶圆的电阻率，分两轮，有日期、操作员、温度。测量系统分析和多因素方差分量的实测数据。",
     "purpose_en": "Resistivity of 5 check-standard wafers measured with 5 probes in 2 runs, with date, operator and temperature. Real data for measurement system analysis.",
     "steps": ["在“多元与测量”页选“方差分析”，响应 resistivity_avg，因子 wafer_id 和 probe（可再加 run）。",
               "在“统计分析”页选“假设检验”→“单因子方差分析”，格式选“一列数据 + 一列分组”，数据列 resistivity_avg，分组列 probe，看探头之间有没有差别。",
               "在“质量控制图”页对 resistivity_sd 画 I-MR 图，看重复测量的波动是否稳定。"],
     "steps_en": ["On Multivariate & MSA run ANOVA: response resistivity_avg, factors wafer_id and probe (and run).",
                  "On Statistical analysis run one-way ANOVA of resistivity_avg by probe.",
                  "Draw an I-MR chart of resistivity_sd to see whether repeatability is stable."],
     "pages": ["msa", "analysis", "cc"], "columns": ["resistivity_avg"]},
    {"key": "nist_heat_flow_meter", "file": "nist_heat_flow_meter/heat_flow_meter.csv",
     "name": "内置：热流计校准系数（NIST 实测）", "name_en": "Built-in: heat flow meter calibration (NIST)",
     "purpose": "热流计校准系数的 195 个连续测量。NIST 手册 1.4.2.8 节的结论是过程稳定、近似正态，适合作为“受控”的对照数据。",
     "purpose_en": "195 consecutive calibration factors of a heat flow meter. NIST e-Handbook 1.4.2.8 finds the process stable and roughly normal: a good in-control baseline.",
     "steps": ["在“质量控制图”页对 calibration_factor 画 I-MR 图：应基本没有报警。",
               "在“统计分析”页选“正态性检验”，列 calibration_factor。",
               "和“喷雾干燥颗粒尺寸”对比着做一次“数据体检”，体会受控独立数据和自相关数据的区别。"],
     "steps_en": ["An I-MR chart of calibration_factor should show almost no signals.",
                  "Run a normality test on calibration_factor on Statistical analysis.",
                  "Compare its Data health check with the spray-dryer particle size data."],
     "pages": ["cc", "analysis", "health"], "columns": ["calibration_factor"], "time_col": "t"},
    {"key": "nist_filter_transmittance", "file": "nist_filter_transmittance/filter_transmittance.csv",
     "name": "内置：滤光片透射率（NIST 实测）", "name_en": "Built-in: filter transmittance (NIST)",
     "purpose": "自动采集系统 5 秒内采的 50 个透射率读数。NIST 手册 1.4.2.6 节发现数据并不独立，是“采样太快导致自相关”的小例子。",
     "purpose_en": "50 transmittance readings taken in 5 seconds. NIST e-Handbook 1.4.2.6 finds them not independent: a small example of autocorrelation from fast sampling.",
     "steps": ["在本页“数据体检”里选本数据集、列 transmittance：看自相关的提示。",
               "在“质量控制图”页画 I-MR 图：自相关让移动极差偏小，控制限偏窄，容易误报。",
               "思考：降低采样频率或改用残差控制图，结论会怎样变。"],
     "steps_en": ["Run the Data health check on transmittance.",
                  "An I-MR chart has limits that are too narrow because of autocorrelation.",
                  "Consider a lower sampling rate or a residual chart."],
     "pages": ["health", "cc"], "columns": ["transmittance"], "time_col": "t"},
    {"key": "nist_josephson_cryothermometry", "file": "nist_josephson_cryothermometry/cryothermometry.csv",
     "name": "内置：约瑟夫森结低温计读数（NIST 实测）", "name_en": "Built-in: Josephson junction cryothermometry (NIST)",
     "purpose": "700 个整数电压读数（只取少数几个值）。适合研究测量分辨率不足（离散化）对正态性检验和控制图的影响。",
     "purpose_en": "700 integer voltage counts taking only a few values. For the effect of coarse measurement resolution on normality tests and control charts.",
     "steps": ["在“统计分析”页选“正态性检验”，列 counts：读数是整数，概率图呈台阶状，看正态性检验受测量分辨率影响有多大。",
               "在“质量控制图”页画 counts 的 I-MR 图，看移动极差只取几个值。",
               "在本页“数据体检”里选本数据集，看离散值和自相关的提示。"],
     "steps_en": ["Run a normality test on counts: the integer readings make the probability plot a staircase; see how resolution affects the test.",
                  "Draw an I-MR chart of counts: the moving ranges take only a few values.",
                  "Run the Data health check on this dataset."],
     "pages": ["analysis", "cc", "health"], "columns": ["counts"], "time_col": "t"},
    {"key": "nist_ceramic_strength", "file": "nist_ceramic_strength/ceramic_strength.csv",
     "name": "内置：陶瓷强度加工试验（NIST 实测）", "name_en": "Built-in: ceramic strength experiment (NIST)",
     "purpose": "8 个实验室按同一方案加工陶瓷试样的强度（纵向一半，480 个）。三个加工因素（台速、进给、砂轮粒度）加上实验室和批次两个干扰因素。",
     "purpose_en": "Ceramic strength from 8 labs following one machining plan (longitudinal half, 480 runs): three machining factors plus lab and batch as nuisance factors.",
     "steps": ["在“多元与测量”页选“方差分析”，响应 strength，因子 table_speed、down_feed、wheel_grit。",
               "在“统计分析”页选“假设检验”→“单因子方差分析”，格式选“一列数据 + 一列分组”，数据列 strength，分组列 batch（再试 lab），看干扰因素有多大。",
               "先在本页“整理当前数据集”里只保留一个批次，再重复第 1 步，比较结论。"],
     "steps_en": ["On Multivariate & MSA run ANOVA: response strength, factors table_speed, down_feed, wheel_grit.",
                  "On Statistical analysis run one-way ANOVA of strength by batch (then by lab).",
                  "Keep only one batch with Tidy current dataset and repeat step 1."],
     "pages": ["msa", "analysis"], "columns": ["strength"]},
    {"key": "nab_machine_temperature", "file": "nab_machine_temperature/machine_temperature_system_failure.csv",
     "name": "内置：工业机器温度，含灾难性故障（NAB）", "name_en": "Built-in: industrial machine temperature with failure (NAB)",
     "purpose": "一台大型工业机器内部部件的温度，每 5 分钟一个点。NAB 标注了 4 段异常窗口（NAB 的说明：第一次是计划停机，第二次很难察觉，直接导致了第三次的灾难性故障）。适合在真实数据上比较各控制图的检出延迟。这里载入前 20000 行（2013-12-02 至 2014-02-10，4 段窗口都在内）；完整的 22695 行在仓库 datasets/data/nab_machine_temperature 里。",
     "purpose_en": "Temperature of an internal component of a large industrial machine every 5 minutes, with 4 labelled anomaly windows (per NAB: a planned shutdown, a hard-to-detect anomaly that led to a catastrophic failure). For comparing detection delays on real data. The first 20000 rows are loaded (all 4 windows are inside); the full 22695 rows are in datasets/data/nab_machine_temperature.",
     "steps": ["在“多图对比”页把对比方式选“带故障标签的数据集”，数据集选本数据集：监控列 value，故障标签列 in_anomaly_window，“正常”取值 0，第一阶段行数 2000（第一个异常窗口从第 2127 行开始）。",
               "在“可解释报警”页选本数据集，变量列 value，参考数据行数 2000，看第一个报警从哪一行开始、是什么类型的变化。",
               "在本页“数据体检”里选本数据集，时间列 timestamp、标签列 in_anomaly_window。"],
     "steps_en": ["On Chart comparison choose “labelled dataset” and this dataset: column value, label column in_anomaly_window, normal value 0, Phase I rows 2000 (the first window starts at row 2127).",
                  "On Explainable alarms use column value with 2000 reference rows.",
                  "Run the Data health check with time column timestamp and label column in_anomaly_window."],
     "pages": ["cmp", "alarm", "health"], "columns": ["value"], "time_col": "timestamp", "label_col": "in_anomaly_window"},
]
BUILTIN_BY_KEY = {b["key"]: b for b in BUILTINS}
NAB_ROWS = 20000

# ---------------------------------------------------------------- 示例数据（模拟，教学用）
EXAMPLES: List[Dict[str, Any]] = [
    {"name": "示例（模拟）：轴径，25 组 × 5 件",
     "purpose": "规格 10.00 ± 0.05 mm 的轴径，25 个子组 × 每组 5 件，第 19 组起均值上移 0.012 mm。教程第一课用它。",
     "purpose_en": "Shaft diameters (spec 10.00 ± 0.05 mm), 25 subgroups of 5; the mean shifts up from subgroup 19. Used in the first tutorial.",
     "steps": ["在“质量控制图”页选本数据集，控制图 X̄-R，数据列 diameter，子组方式“按一列分组”，分组列 subgroup。",
               "在“统计分析”页选“过程能力”，列 diameter，下规格限 9.95、上规格限 10.05。",
               "看第 19 组以后的点是否报警，和已知的偏移位置对照。"],
     "steps_en": ["Control charts: X̄-R of diameter grouped by subgroup.",
                  "Statistical analysis: capability of diameter with LSL 9.95 and USL 10.05.",
                  "Check whether points after subgroup 19 signal."],
     "pages": ["cc", "analysis"]},
    {"name": "示例（模拟）：均值偏移 1σ，从第 101 点开始",
     "purpose": "独立正态序列，第 101 点起均值上移 1 个标准差。最简单的单变量监控练习。",
     "purpose_en": "Independent normal series whose mean shifts by 1σ from point 101. The simplest monitoring exercise.",
     "steps": ["在“质量控制图”页对 x 画 I-MR 图，看第一次报警在哪一点。",
               "在“一键流程”里选“单变量过程体检”，会自动用这份数据。",
               "在本页“数据体检”里选本数据集，时间列 t。"],
     "steps_en": ["I-MR chart of x: where is the first signal?", "Run the “univariate process check” flow.",
                  "Run the Data health check with time column t."],
     "pages": ["cc", "health"]},
    {"name": "示例（模拟）：三变量过程，带故障标签",
     "purpose": "三个相关变量，前 600 行正常，之后温度、压力、流量依次偏移；fault 标出故障行，cause 写明哪个变量出了问题。",
     "purpose_en": "Three correlated variables: 600 normal rows, then shifts in temperature, pressure and flow; fault marks faulty rows and cause names the variable.",
     "steps": ["在“多图对比”页把对比方式选“带故障标签的数据集”：监控列 temperature、pressure、flow，故障标签列 fault，“正常”取值 0，第一阶段 600 行，故障变量列 cause。",
               "在“多元与测量”页选 Hotelling T² 或 PCA 监控，列同上，第二阶段，参考行数 600。"],
     "steps_en": ["Chart comparison (labelled dataset): columns temperature, pressure, flow; label fault; normal 0; Phase I 600 rows; cause column cause.",
                  "Multivariate & MSA: Hotelling T² or PCA, Phase II with 600 reference rows."],
     "pages": ["cmp", "msa"]},
    {"name": "示例（模拟）：月度产量（趋势+季节）",
     "purpose": "8 年月度产量：线性趋势 + 12 个月季节 + 噪声，第 85–87 个月有一次异常下跌。",
     "purpose_en": "8 years of monthly output with trend and 12-month season; an artificial drop in months 85–87.",
     "steps": ["在“预测”页选本数据集，列 output，模型 Holt-Winters，季节周期 12。",
               "看残差控制图能否发现第 85–87 个月的下跌。"],
     "steps_en": ["Forecast: Holt-Winters on output with period 12.", "Does the residual chart catch months 85–87?"],
     "pages": ["forecast"]},
    {"name": "示例（模拟）：量具 R&R，10 零件 × 3 人 × 3 次",
     "purpose": "交叉型量具研究：10 个零件、3 名操作员、每人测 3 次；操作员 B 读数平均偏大约 0.006，公差 0.30 mm。",
     "purpose_en": "Crossed gauge study: 10 parts × 3 operators × 3 repeats; operator B reads about 0.006 high; tolerance 0.30 mm.",
     "steps": ["在“多元与测量”页选“量具 R&R”，测量值 measurement，零件列 part，操作员列 operator，公差 0.30。",
               "看再现性里操作员的部分是否明显。"],
     "steps_en": ["Multivariate & MSA: gauge R&R with measurement, part, operator, tolerance 0.30.",
                  "Is the operator part of reproducibility visible?"],
     "pages": ["msa"]},
    {"name": "示例（模拟）：收率试验，温度 × 催化剂",
     "purpose": "两因子试验：温度 3 个水平 × 催化剂 2 种 × 4 次重复，有交互作用（170 ℃ 配催化剂乙最高）。",
     "purpose_en": "Two-factor experiment: 3 temperatures × 2 catalysts × 4 repeats with an interaction.",
     "steps": ["在“多元与测量”页选“方差分析”，响应 yield，因子 temperature 和 catalyst，交互作用选“两两交互”。",
               "看 Tukey 比较里哪一组最好。"],
     "steps_en": ["Multivariate & MSA: ANOVA of yield on temperature and catalyst with interaction.",
                  "Which group is best in the Tukey comparison?"],
     "pages": ["msa"]},
    {"name": "示例（模拟）：带历史故障记录的过程",
     "purpose": "四变量过程：前 300 行受控，之后三类故障各出现两次并记了名字，第 1351 行起又有一次没记录的故障。",
     "purpose_en": "Four-variable process: 300 in-control rows, three named fault types twice each, then one unlogged fault from row 1351.",
     "steps": ["在“可解释报警”页选本数据集，变量列 temperature、pressure、flow、purity，参考行数 300，历史故障记录列 fault_log。",
               "点“解释报警”，看最后那次没记录的故障像哪一类旧故障。"],
     "steps_en": ["Explainable alarms: columns temperature, pressure, flow, purity; 300 reference rows; history column fault_log.",
                  "Which past fault does the unlogged one resemble?"],
     "pages": ["alarm", "msa"]},
]


def _shaft() -> None:
    rng = np.random.default_rng(20261213)
    k, n = 25, 5
    sub = np.repeat(np.arange(1, k + 1), n).astype(float)
    shift = np.where(sub > 18, 0.012, 0.0)          # 第 19 组起均值上移，供控制图和能力分析发现
    x = np.round(10.0 + shift + rng.normal(0, 0.012, k * n), 4)
    STORE.add("示例（模拟）：轴径，25 组 × 5 件", OrderedDict([("diameter", x), ("subgroup", sub)]), "simulated",
              {"sample": True, "note": "规格 10.00 ± 0.05 mm；第 19 组起均值上移 0.012 mm", "seed": 20261213})


def _labeled_mv() -> None:
    """三个相关变量的模拟过程数据，带故障标签和故障变量列，供“多图对比”页的真实数据用法试用。"""
    rng = np.random.default_rng(20261214)
    n = 1200
    cov = np.array([[1.0, 0.5, 0.3], [0.5, 1.0, 0.5], [0.3, 0.5, 1.0]])
    z = rng.multivariate_normal(np.zeros(3), cov, n)
    fault = np.zeros(n)
    cause = [""] * n
    names = ["temperature", "pressure", "flow"]
    for start, length, j, size in ((601, 50, 0, 1.5), (801, 50, 1, 1.2), (1001, 60, 2, 1.0)):
        z[start - 1:start - 1 + length, j] += size
        fault[start - 1:start - 1 + length] = 1
        for i in range(start - 1, start - 1 + length):
            cause[i] = names[j]
    cols = OrderedDict([("t", np.arange(1, n + 1, dtype=float)),
                        ("temperature", np.round(80 + 0.5 * z[:, 0], 3)),
                        ("pressure", np.round(2.0 + 0.05 * z[:, 1], 4)),
                        ("flow", np.round(15 + 0.8 * z[:, 2], 3)),
                        ("fault", fault), ("cause", cause)])
    STORE.add("示例（模拟）：三变量过程，带故障标签", cols, "simulated",
              {"sample": True, "seed": 20261214,
               "note": "前 600 行正常；第 601–650 行温度、801–850 行压力、1001–1060 行流量均值偏移；fault 为 1 表示故障，cause 写明是哪个变量"})


def _monthly() -> None:
    """月度产量：线性趋势 + 12 个月季节 + 噪声，第 85 个月起一次异常下跌，供“预测”页试用。"""
    rng = np.random.default_rng(20261215)
    n = 96
    t = np.arange(1, n + 1, dtype=float)
    season = 8 * np.sin(2 * np.pi * (t - 1) / 12) + 4 * np.cos(4 * np.pi * (t - 1) / 12)
    y = 200 + 0.8 * t + season + rng.normal(0, 3, n)
    y[84:87] -= 15                                # 第 85–87 个月异常下跌，残差控制图应能发现
    STORE.add("示例（模拟）：月度产量（趋势+季节）", OrderedDict([("month", t), ("output", np.round(y, 2))]), "simulated",
              {"sample": True, "seed": 20261215,
               "note": "8 年月度数据，每月平均增长 0.8，周期 12；第 85–87 个月异常下跌 15"})


def _gauge() -> None:
    """量具 R&R 研究：10 个零件 × 3 名操作员 × 每人测 3 次，供“多元与测量系统”页试用。"""
    rng = np.random.default_rng(20261216)
    parts = 10.0 + rng.normal(0, 0.03, 10)            # 零件真实尺寸，覆盖过程范围
    bias = {"A": 0.0, "B": 0.006, "C": -0.003}        # B 读数偏大
    part, op, y = [], [], []
    for t in range(3):
        for o in "ABC":
            for i in range(10):
                part.append(float(i + 1))
                op.append(o)
                y.append(round(parts[i] + bias[o] + rng.normal(0, 0.005), 4))
    STORE.add("示例（模拟）：量具 R&R，10 零件 × 3 人 × 3 次", OrderedDict([("part", np.array(part)), ("operator", op),
                                                                     ("measurement", np.array(y))]), "simulated",
              {"sample": True, "seed": 20261216, "note": "公差 0.30 mm（规格 10.00 ± 0.15）；操作员 B 读数平均偏大约 0.006"})


def _yield_doe() -> None:
    """两因子试验：温度 3 个水平 × 催化剂 2 种 × 4 次重复，有交互作用，供方差分析试用。"""
    rng = np.random.default_rng(20261217)
    temp, cat, y = [], [], []
    mean = {(150, "甲"): 72, (150, "乙"): 74, (170, "甲"): 78, (170, "乙"): 85, (190, "甲"): 75, (190, "乙"): 80}
    for (tv, cv), mu in mean.items():
        for _ in range(4):
            temp.append(float(tv))
            cat.append(cv)
            y.append(round(mu + rng.normal(0, 2.0), 2))
    STORE.add("示例（模拟）：收率试验，温度 × 催化剂", OrderedDict([("temperature", np.array(temp)), ("catalyst", cat),
                                                            ("yield", np.array(y))]), "simulated",
              {"sample": True, "seed": 20261217, "note": "温度 150/170/190 ℃，催化剂甲、乙，各 4 次重复；170 ℃ 配催化剂乙收率最高（有交互作用）"})


def _fault_history() -> None:
    """四变量过程，带历史故障记录：三类故障各出现两次并有标签，最后一次故障没有标签，供“可解释报警”页试用。"""
    rng = np.random.default_rng(20261218)
    n = 1500
    C = np.array([[1.0, 0.6, 0.3, 0.2], [0.6, 1.0, 0.4, 0.3], [0.3, 0.4, 1.0, 0.6], [0.2, 0.3, 0.6, 1.0]])
    z = rng.multivariate_normal(np.zeros(4), C, n)
    rec = [""] * n
    events = [(401, "冷却水不足", "cool"), (551, "进料泵磨损", "pump"), (701, "纯度传感器漂移", "sensor"),
              (851, "冷却水不足", "cool"), (1001, "进料泵磨损", "pump"), (1151, "纯度传感器漂移", "sensor"),
              (1351, "", "cool")]
    for start, label, kind in events:
        i0, L = start - 1, 50
        if kind == "cool":                       # 温度、压力一起升高
            z[i0:i0 + L, 0] += 1.6; z[i0:i0 + L, 1] += 0.9
        elif kind == "pump":                     # 流量逐渐下降
            z[i0:i0 + L, 2] -= np.linspace(0.05, 2.5, L)
        else:                                    # 纯度读数单独下移，和流量的关系被破坏
            z[i0:i0 + L, 3] -= 1.4
        for i in range(i0, i0 + L):
            rec[i] = label
    cols = OrderedDict([("t", np.arange(1, n + 1, dtype=float)),
                        ("temperature", np.round(150 + 1.2 * z[:, 0], 3)),
                        ("pressure", np.round(5.0 + 0.08 * z[:, 1], 4)),
                        ("flow", np.round(42 + 1.5 * z[:, 2], 3)),
                        ("purity", np.round(98.5 + 0.2 * z[:, 3], 3)),
                        ("fault_log", rec)])
    STORE.add("示例（模拟）：带历史故障记录的过程", cols, "simulated",
              {"sample": True, "seed": 20261218,
               "note": "前 300 行正常；第 401、551、701、851、1001、1151 行起各有一次 50 行的故障并记了名字（冷却水不足、进料泵磨损、纯度传感器漂移各两次）；第 1351 行起又出了一次故障但没有记录，可用“可解释报警”页判断它像哪一类"})


def _shift_path() -> None:
    from .api import data_simulate
    r = data_simulate({"process": {"model": "iid", "dim": 1}, "fault": {"type": "mean_shift", "delta": 1.0, "tau": 101},
                       "length": 200, "seed": 7, "name": "示例（模拟）：均值偏移 1σ，从第 101 点开始"})
    try:   # 标成示例数据（和其他示例一样：数据页归到“示例数据”，可以一键移除）
        STORE.get(r["dataset"]["id"]).meta["sample"] = True
    except Exception:
        pass


# 示例数据：名称 → 生成函数。顺序就是放入的顺序（列表“最新在前”，轴径最后放，全部载入后各页默认选中它）
_GENERATORS = [("示例（模拟）：带历史故障记录的过程", _fault_history), ("示例（模拟）：收率试验，温度 × 催化剂", _yield_doe),
               ("示例（模拟）：量具 R&R，10 零件 × 3 人 × 3 次", _gauge), ("示例（模拟）：月度产量（趋势+季节）", _monthly),
               ("示例（模拟）：三变量过程，带故障标签", _labeled_mv), ("示例（模拟）：均值偏移 1σ，从第 101 点开始", _shift_path),
               ("示例（模拟）：轴径，25 组 × 5 件", _shaft)]


def _builtin_columns(b: Dict[str, Any]) -> "OrderedDict[str, Any]":
    f = DATA_DIR / b["file"]
    parsed = importer.read_file(f.read_bytes(), f.name)
    cols = importer.to_columns(parsed["sheets"][0]["rows"], header=True)["columns"]
    if b["key"] == "nab_machine_temperature":
        # 只取前 NAB_ROWS 行（“多图对比”页真实数据最多 2 万行；4 段异常窗口都在第 19799 行以前）。
        # 加两列：t（行号）和 in_anomaly_window（NAB 标注的异常窗口内为 1），窗口来自同目录的 anomaly_windows.csv
        cols = OrderedDict((k, v[:NAB_ROWS]) for k, v in cols.items())
        stamps = [str(x) for x in cols["timestamp"]]
        flag = np.zeros(len(stamps))
        wf = f.parent / "anomaly_windows.csv"
        if wf.is_file():
            wins = importer.to_columns(importer.read_file(wf.read_bytes(), wf.name)["sheets"][0]["rows"], header=True)["columns"]
            for a, z in zip(wins["window_start"], wins["window_end"]):
                for i, s in enumerate(stamps):
                    if str(a) <= s <= str(z):
                        flag[i] = 1.0
        out = OrderedDict([("t", np.arange(1, len(stamps) + 1, dtype=float))])
        out.update(cols)
        out["in_anomaly_window"] = flag
        return out
    return cols


def load_builtin(key: str) -> List[str]:
    """放入一份内置数据集；已经在列表里就不重复放。返回新放入的数据集名称。"""
    b = BUILTIN_BY_KEY.get(key)
    if b is None:
        raise InputError("没有这份内置数据集")
    if b["name"] in {d["name"] for d in STORE.list()}:
        return []
    f = DATA_DIR / b["file"]
    if not f.is_file():
        raise InputError("这个安装里没有内置数据文件（单独安装 spc-lab 时没有仓库的 datasets 目录）")
    cat = _catalog_by_name().get(key, {})
    STORE.add(b["name"], _builtin_columns(b), "imported",
              {"builtin": key, "sample": False, "file": b["file"],
               "source": cat.get("attribution") or "", "license": cat.get("license") or "",
               "note": b["purpose"]})
    return [b["name"]]


# ---------------------------------------------------------------- 移除 / 放回示例
# 用户可以从列表里移除单个示例、一次移除全部，也可以再放回来。移除过的名单存在当前账号自己的数据目录里
# （$SPC_LAB_HOME/hidden_examples.json；服务器多用户时是各账号自己的目录）。启动时本来就不放示例，这份名单不影响启动；
# 只有不带参数的 load_examples()（在线演示、自检）会跳过名单里的示例。文件格式和以前的版本一样。
# 只认下面这些示例的名称，只从内存里的数据集列表拿掉示例本身，不碰“我的数据集”库里保存的副本，也不碰用户自己的数据和文件。
HIDDEN_FILE = "hidden_examples.json"
AUTO_NAMES: List[str] = [b["name"] for b in BUILTINS if b.get("autoload")] + [n for n, _ in _GENERATORS]
EXAMPLE_NAMES = frozenset([b["name"] for b in BUILTINS] + [e["name"] for e in EXAMPLES] + [n for n, _ in _GENERATORS])


def hidden_file() -> Path:
    from . import resources
    return resources.user_home() / HIDDEN_FILE


def hidden_examples() -> List[str]:
    """移除过的示例名称（文件不在、读不了或内容不对时当作没有）。"""
    from . import securestore
    f = hidden_file()
    if not f.is_file():
        return []
    try:
        data = securestore.read_json(f)
    except Exception:
        return []
    names = data.get("hidden") if isinstance(data, dict) else None
    if not isinstance(names, list):
        return []
    out: List[str] = []
    for n in names:
        if isinstance(n, str) and n in EXAMPLE_NAMES and n not in out:
            out.append(n)
    return out


def _save_hidden(names: List[str]) -> None:
    from . import securestore
    keep = [n for n in dict.fromkeys(names) if n in EXAMPLE_NAMES]
    f = hidden_file()
    if not keep:
        if f.is_file():
            f.unlink()
        return
    securestore.write_json(f, {"version": 1, "hidden": keep}, indent=1)


def is_example(d: Dict[str, Any]) -> bool:
    """数据集列表里的一项（STORE.list() 的元素）是不是内置示例本身（不是“我的数据集”里保存的副本）。"""
    meta = d.get("meta") or {}
    return (d.get("name") in EXAMPLE_NAMES and bool(meta.get("sample") or meta.get("builtin"))
            and not meta.get("library_id"))


def _remove_examples(names) -> List[str]:
    removed: List[str] = []
    for d in STORE.list():
        if d["name"] in names and is_example(d):
            try:
                STORE.remove(d["id"])
            except Exception:
                continue
            removed.append(d["name"])
    return removed


def _examples_state() -> Dict[str, Any]:
    hidden = hidden_examples()
    return {"hidden": hidden, "auto": AUTO_NAMES, "datasets": STORE.list()}


def hide_example_api(req=None):
    """从列表里移除一份示例（按数据集编号 dataset 或名称 name），并记进移除名单。需要时可以再载入。"""
    req = req or {}
    name = req.get("name")
    if req.get("dataset") not in (None, ""):
        ds = next((d for d in STORE.list() if d["id"] == str(req.get("dataset"))), None)
        if ds is None:
            raise InputError("找不到这个数据集")
        if not is_example(ds):
            raise InputError("这不是示例数据；自己的数据请用“删除”")
        name = ds["name"]
    if not isinstance(name, str) or name not in EXAMPLE_NAMES:
        raise InputError("没有这份示例")
    _remove_examples({name})
    hidden = hidden_examples()
    if name not in hidden:
        _save_hidden(hidden + [name])
    return {**_examples_state(), "removed": [name]}


def hide_all_examples_api(req=None):
    """从数据集列表里移除全部示例，并记进移除名单。用户自己的数据集不动；需要时可以再载入。"""
    removed = _remove_examples(EXAMPLE_NAMES)
    hidden = hidden_examples()
    _save_hidden(hidden + [n for n in AUTO_NAMES + removed if n not in hidden])
    return {**_examples_state(), "removed": removed}


def restore_examples_api(req=None):
    """放回全部示例：清空移除名单，再把示例放进数据集列表。"""
    if hidden_examples() or hidden_file().is_file():
        _save_hidden([])
    added = load_examples()
    return {**_examples_state(), "added": added}


def examples_status_api(req=None):
    return _examples_state()


def load_samples() -> List[str]:
    """控制台启动时的一步：只放回用户自己保存的东西——“我的数据集”库、自定义统计量、本机插件（每个进程只做一次）。
    不放任何示例，返回空列表；第一次打开时数据集列表是空的。要示例数据请用 load_examples()。"""
    try:
        from . import library
        library.autoload_once()
    except Exception:   # 数据集库出错不影响控制台启动
        pass
    try:
        from . import method_api
        method_api.autoload_once()   # “方法论”页保存的自定义统计量重新登记到控制图库
    except Exception:
        pass
    try:
        from . import local_plugins
        local_plugins.load_once()   # 本机插件文件夹里的统计量（只在本机）
    except Exception:
        pass
    return []


def load_examples(include_hidden: bool = False, only=None) -> List[str]:
    """放入示例数据和常用的内置数据集，返回新放入的数据集名称。已有同名数据集时不重复放。
    只在用户要示例时调用（“载入示例数据”“运行示例”、教程、打开用到示例的项目）和在线演示、自检里调用，启动时不调用。
    用户移除过的示例不放（include_hidden 为真时也放，但不改移除名单）；only 给出名称时只放这几份。
    列表按“最新在前”显示，所以最常用的轴径数据最后放，各页默认选中它。"""
    load_samples()
    hidden = set() if include_hidden else set(hidden_examples())
    wanted = None if only is None else set(only)

    def want(name: str) -> bool:
        return name not in hidden and (wanted is None or name in wanted)

    have = {d["name"] for d in STORE.list()}
    added: List[str] = []
    for b in BUILTINS:
        if not b.get("autoload") or not want(b["name"]):
            continue
        try:
            added += load_builtin(b["key"])
        except Exception:   # 内置数据读不出来时，其他示例照常放
            continue
    for name, fn in _GENERATORS:
        if not want(name) or name in have:
            continue
        ids = {d["id"] for d in STORE.list()}
        try:
            fn()
        except Exception:
            continue
        for d in STORE.list():
            if d["id"] in ids:
                continue
            if d["name"] in have:
                STORE.remove(d["id"])
            else:
                added.append(d["name"])
    return added


def samples_api(req=None):
    """“载入示例数据”。match 给出名称里的一段时（教程、“运行示例”按需取用），只放名称含这一段的示例；
    不给 match 时放入全部示例。移除过的也放；不改移除名单这个文件。"""
    req = req or {}
    match = str(req.get("match") or "").strip()
    names = [n for n in AUTO_NAMES if match in n]
    added = load_examples(include_hidden=True, only=names) if names else []
    return {"added": added, "datasets": STORE.list()}


# ---------------------------------------------------------------- 公开数据集目录
_PUBLIC_PREFIX = "公开数据集："
_MAX_PUBLIC_FILE = 20 * 1024 * 1024   # 单个文件 20 MB 以内才载入（更大的请先自己挑列再导入）
_MAX_PUBLIC_FILES = 6


def _download_script():
    """读 datasets/download.py（只在网页上点“下载到我的电脑”时才真正联网）。没有这个脚本时返回 None。"""
    import importlib.util
    name = "_spc_dataset_catalog"
    if name in sys.modules:
        return sys.modules[name]
    f = REPO_DATASETS / "download.py"
    if not f.is_file():
        return None
    spec = importlib.util.spec_from_file_location(name, f)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod               # dataclass 需要模块已登记
    try:
        spec.loader.exec_module(mod)      # 仓库自带的脚本；导入时只定义目录，不会联网
    except Exception:
        sys.modules.pop(name, None)
        return None
    return mod


def _catalog_data() -> Dict[str, Any]:
    """目录数据：优先用 datasets/download.py；没有脚本时（例如桌面版只打包了 datasets/data）读 data/catalog.json。"""
    mod = _download_script()
    if mod is not None and hasattr(mod, "catalog_json"):
        return mod.catalog_json()
    f = DATA_DIR / "catalog.json"
    if f.is_file():
        try:
            return json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
    return {"datasets": [], "sites": []}


def _catalog() -> List[Dict[str, Any]]:
    return list(_catalog_data().get("datasets") or [])


def _catalog_by_name() -> Dict[str, Dict[str, Any]]:
    return {d["name"]: d for d in _catalog()}


def _download_root() -> Path:
    """“下载到我的电脑”放在哪里：有可写的仓库时放 datasets/downloads（和命令行脚本一致），否则放 $SPC_LAB_HOME/public_datasets。"""
    from . import resources
    if (REPO_DATASETS / "download.py").is_file() and not resources.frozen() and os.access(REPO_DATASETS, os.W_OK):
        return REPO_DATASETS / "downloads"
    return resources.user_home() / "public_datasets"


def _local_files(name: str) -> List[Path]:
    """仓库里已有的、或用户下载到本地的 CSV 文件。"""
    out: List[Path] = []
    for base in (DATA_DIR / name, REPO_DATASETS / "downloads" / name, _download_root() / name):
        if base.is_dir():
            for p in sorted(base.rglob("*.csv")):
                if p.is_file() and p.stat().st_size <= _MAX_PUBLIC_FILE and p not in out and p.name != "anomaly_windows.csv":
                    out.append(p)
    return out[:_MAX_PUBLIC_FILES]


def _loaded_ids() -> Dict[str, str]:
    return {d["name"]: d["id"] for d in reversed(STORE.list())}


def _pages(keys: List[str]) -> List[Dict[str, str]]:
    return [{"key": k, "label": PAGES[k]} for k in keys if k in PAGES]


def catalog_api(req=None):
    """数据页要显示的全部目录：公开数据集（datasets）、内置数据集（builtin）、示例数据（examples）、常用网站（sites）。"""
    data = _catalog_data()
    ids = _loaded_ids()
    names = set(ids)
    items = []
    for d in data.get("datasets") or []:
        name = d["name"]
        files = _local_files(name)
        b = BUILTIN_BY_KEY.get(name)
        items.append({
            "name": name, "title": d.get("title", ""), "title_zh": d.get("title_zh") or d.get("title", ""),
            "use": d.get("use_zh", ""), "kind": d.get("kind", ""), "license": d.get("license", ""),
            "license_url": d.get("license_url", ""), "source_page": d.get("source_page", ""),
            "link": d.get("link") or d.get("source_page", ""), "citation": d.get("attribution", ""),
            "size": d.get("approx_size", ""), "in_repo": bool(d.get("in_repo")), "builtin": bool(b),
            "available": bool(files) or bool(b and (DATA_DIR / b["file"]).is_file()),
            "files": [p.name for p in files], "manual": bool(d.get("manual_note")),
            "app_download": bool(d.get("app_download")) and not d.get("in_repo"),
            "loaded": (b is not None and b["name"] in names) or any(n.startswith(f"{_PUBLIC_PREFIX}{name}") for n in names),
            "command": f"python3 datasets/download.py {name}",
        })
    cat = {d["name"]: d for d in data.get("datasets") or []}
    hidden = set(hidden_examples())
    builtin = []
    for b in BUILTINS:
        c = cat.get(b["key"], {})
        builtin.append({
            "key": b["key"], "name": b["name"], "name_en": b["name_en"], "purpose": b["purpose"],
            "purpose_en": b["purpose_en"], "steps": b["steps"], "steps_en": b["steps_en"],
            "pages": _pages(b["pages"]), "columns": b.get("columns", []), "time_col": b.get("time_col"),
            "label_col": b.get("label_col"), "autoload": bool(b.get("autoload")),
            "license": c.get("license", ""), "license_url": c.get("license_url", ""),
            "source_page": c.get("source_page", ""), "citation": c.get("attribution", ""),
            "available": (DATA_DIR / b["file"]).is_file(), "loaded": b["name"] in names, "id": ids.get(b["name"]),
            "hidden": b["name"] in hidden,
        })
    examples = [{"name": e["name"], "purpose": e["purpose"], "purpose_en": e["purpose_en"], "steps": e["steps"],
                 "steps_en": e["steps_en"], "pages": _pages(e["pages"]), "loaded": e["name"] in names,
                 "id": ids.get(e["name"]), "hidden": e["name"] in hidden} for e in EXAMPLES]
    return {"datasets": items, "builtin": builtin, "examples": examples, "sites": data.get("sites") or [],
            "hidden_examples": sorted(hidden), "auto_examples": AUTO_NAMES,
            "checked": data.get("checked", ""), "download_dir": str(_download_root())}


def load_public_api(req):
    """载入目录里的一份数据。内置数据集按内置方式放入；download 为真时，先把许可允许的小文件下载到这台电脑。"""
    req = req or {}
    name = str(req.get("name", ""))
    cat = _catalog_by_name()
    if name not in cat:
        raise InputError("目录里没有这个数据集")
    if name in BUILTIN_BY_KEY:
        added = load_builtin(name)
        return {"added": added, "datasets": STORE.list()}
    entry = cat[name]
    note = ""
    if req.get("download") and not _local_files(name):
        from . import demo
        demo.guard("download")   # 在线演示：不替访客联网下载
        if not entry.get("app_download") or entry.get("manual_note"):
            raise InputError("这份数据不能在网页上直接下载（文件太大或许可不允许）：请用浏览器打开下载链接")
        mod = _download_script()
        if mod is None or not hasattr(mod, "fetch_dataset"):
            raise InputError("这个安装里没有下载脚本：请用浏览器打开下载链接，下载后用“导入文件”导入")
        log: List[str] = []
        out_dir = _download_root() / name
        from . import netsafe
        netsafe.install()        # 下载脚本用 urllib：装上验证证书的 opener（安装包里也找得到根证书）
        try:
            code = mod.fetch_dataset(mod.BY_NAME[name], str(out_dir), log=log.append)
        except Exception as e:   # 网络、校验、解压出错都转成提示
            if netsafe.is_cert_error(e):
                raise InputError("下载没有成功：" + netsafe.friendly_error(e, "数据集网站")) from e
            raise InputError(f"下载没有成功：{e}") from e
        if code != 0:
            raise InputError("下载没有成功：" + "；".join(x.strip() for x in log[-3:]))
        note = f"已下载到 {out_dir}"
        unchecked = [f.get("filename") for f in (entry.get("files") or []) if isinstance(f, dict) and not f.get("sha256")]
        if unchecked:   # 目录里没记录校验值：照常可用，但要说明没核对过
            note += ("。注意：" + "、".join(str(x) for x in unchecked) + " 在目录里没有事先记录的校验值（SHA-256），"
                     "无法核对下载到的文件与发布方的原文件完全一致")
    files = _local_files(name)
    if not files:
        if entry.get("app_download") and not entry.get("manual_note"):
            raise InputError("本机还没有这份数据：点“下载到我的电脑”，或按提示用命令下载（下载时会显示许可）")
        raise InputError("本机还没有这份数据：请先按提示下载（下载时会显示许可）")
    have = {d["name"] for d in STORE.list()}
    added: List[str] = []
    for f in files:
        label = f"{_PUBLIC_PREFIX}{name}" + ("" if len(files) == 1 else f" / {f.stem}")
        if label in have:
            continue
        parsed = importer.read_file(f.read_bytes(), f.name)
        cols = importer.to_columns(parsed["sheets"][0]["rows"], header=True)
        STORE.add(label, cols["columns"], "imported",
                  {"file": f.name, "public": name, "license": entry.get("license", ""),
                   "source": entry.get("attribution", "")})
        added.append(label)
    return {"added": added, "datasets": STORE.list(), "note": note}
