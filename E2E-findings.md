# 真实浏览器验收测试发现的软件问题（分支 claude/acceptance，本分支不修）

测试：`tests_e2e/`，在 GitHub Actions（ubuntu-latest + Google Chrome 无界面）上运行。
运行 9、10、11（提交 97eea60 / 4b46da9）结果一致：下面每条在三次运行里都出现，不是偶发。
截图在结果分支 `claude/acceptance-results` 的 `screenshots/`，用例汇总在 `summary.json`。
浏览器控制台 error/warning、未捕获异常、网络 4xx/5xx：这几次运行里全部用例都是 0 条（例外表里只有 favicon.ico，也没有出现）。

---

## F1 英文界面的数据页还露着中文

- 页面：数据（英文界面，localStorage spc-lang=en）
- 步骤：切到英文界面 → 数据页 → 导入几份 CSV 后看整页可见文字
- 应有：除数据本身的中文列名、取值外，界面文字都是英文
- 实际：这些片段仍是中文：`一键导出本页全部图表和数据`、`含 PDF`、`过程`、`常配合的控制图：Shewhart X、EWMA、CUSUM`、
  `Montgomery … Wiley（多个版本）.`、`起均值偏移`、`个标准差（廓线：截距偏移`、`；计数：速率增加`、`个标准差）。`、`故障：均值阶跃偏移，δ=1，τ=100`
- 截图：`test_import_csv_files_en_--10-重启后.png`、`test_import_csv_files_en_--11-结束.png`
- 控制台报错：无
- 根因位置（判断）：
  - `static/exportall.js`：`xaT("一键导出本页全部图表和数据")`、`xaT("含 PDF")` 的英文没登记；
  - `static/structviz.js`（常用文献数据结构面板）：`故障：${r.fault_desc}`（约 990 行）、`"故障：" + r.fault`（约 1029 行）直接拼中文；
  - `studio/structures.py:85` 等故障说明只有中文（`起均值偏移 δ 个标准差（廓线：截距偏移…；计数：速率增加…）`），接口没给英文版；
  - 结构卡片上的“常配合的控制图”“过程”、参考文献里的“（多个版本）”同样来自 structviz.js / structures.py 的中文文字。

## F2 英文界面的质量控制图页还露着中文

- 页面：质量控制图（英文界面）
- 步骤：画 CUSUM 图后看结果区和左侧面板
- 应有：界面文字都是英文
- 实际：`167.7000（Brook–Evans 马尔可夫链（双侧，按 1/ARL⁺ + 1/ARL⁻ 合成））`（CUSUM 结果表“本图的在控 ARL₀”一行）、`放大`、
  `一键导出本页全部图表和数据`、`含 PDF`；机器学习控制图面板（孤立森林）的 `Targets: 容易被随机切分孤立的异常观测…`、`树的数量`、`每棵树的子样本量 ψ`、`训练随机种子`
- 截图：`test_control_charts_limits_and_stale_en_--04-控制图-cusum.png`
- 控制台报错：无
- 根因位置（判断）：
  - `static/cc.js:estRows`：`e.arl0_method ? \`${fmt(e.arl0, 4)}（${e.arl0_method}）\`` 只用中文的 `arl0_method`，后端已经给了 `arl0_method_en`（`stats/control_ext.py:cusum_chart` / `ewma_chart`）却没用；
  - `static/exportall.js`：`xaT("放大")` 等没登记英文；
  - 机器学习控制图的参数名、说明来自控制图登记表（孤立森林的 PARAMS、detects 文字）只有中文，`static/mlcc.js` 直接显示。

## F3 英文界面里按钮、搜索框的无障碍名称（aria-label）还是中文

- 页面：数据页“导入文件”弹框的关闭按钮；质量控制图页“控制图”卡片选择器的搜索框
- 步骤：英文界面下用读屏软件 / 自动化工具按名称找“Close”按钮
- 应有：英文界面里名称是 Close / Choose a chart
- 实际：仍是“关闭”“选择控制图”（测试按名称 Close 找不到导入框的关闭按钮，运行 5 时因此失败，后来改用 Esc 键关闭）
- 截图：无（不可见的属性）
- 控制台报错：无
- 根因位置：`static/i18n.js` 约 1291 行和 1324 行，翻译只处理文字节点、placeholder、title，不处理 `aria-label`；
  `static/index.html` 的 `importClose`（aria-label="关闭"）、`static/ux.js:uxCardPick` 的搜索框（aria-label="选择控制图"）。

## F4 多图对比（带故障标签）里神经网络控制图的名字显示成整段结构 JSON

- 页面：ARL 实验 → 多图对比与故障定位，对比方式“带故障标签的数据集”
- 步骤：神经网络结构页载入模板“全连接自编码器”→ 训练并校准 → 送到模拟页比较 → 多图对比选因果数据集（链式，x2 均值偏移）、监控列 x2、标签列 fault → 开始对比
- 应有：表头、图标题、智能解读里用简短名称（如“自定义神经网络控制图（结构编辑器）”）
- 实际：名称是 `自定义神经网络控制图（结构编辑器）（arch={"layers":[{"id":"L1","type":"flatten"},…],"task":"autoencoder","version":1,"window":8}）`，
  结果表第一列被撑成很窄很长的一条，智能解读和图标题里也是整段 JSON
- 截图：`test_causal_dataset_and_labeled_compare--05-带标签对比-含神经网络-蒙特卡洛校准.png`
- 控制台报错：无
- 根因位置：`studio/phase1_api.py:_display`：把与缺省值不同的参数全部拼进名称，`arch` 参数是整段 JSON 字符串，没有省略；
  `studio/compare.py` 用它生成 `display`，`static/cmp.js:renderLabeled` 直接显示。

## F5（已知，另一条分支在修）多图对比带标签 + 神经网络控制图 + “从第一阶段数据重抽样（自助法）”校准时报错

- 页面：ARL 实验 → 多图对比与故障定位（同 F4 的设置），“控制限校准”改成“从第一阶段数据重抽样（自助法）”
- 步骤：同 F4，再把控制限校准改成自助法 → 开始对比
- 应有：和蒙特卡洛校准一样出结果
- 实际：报错“有一项输入的数值或格式不合法，算不下去，请检查刚才的设置后再试；如果是正常操作时出现的，请把编号 xxxxxxxx 告诉开发者。”
  这是程序错误，不是用户输入有误，提示会让用户以为自己填错了
- 截图：`test_causal_dataset_and_labeled_compare--06-带标签对比-含神经网络-自助法校准.png`
- 控制台报错：无（对比走后台任务，错误在任务结果里返回，没有 4xx/5xx 请求）
- 原始异常（在容器里直接调接口复现）：`ValueError: matmul: Input operand 1 has a mismatch in its core dimension 0 … (size 8 is different from 1)`；
  3 列数据时为 `size 24 is different from 3`
- 根因位置：`studio/compare.py:compare_api` 带标签分支，`calib == "empirical" and kind == "ml"` 时
  `lib.score_std((Uh - lib.mu) / lib.sd)`（约 681 行）把逐行数据直接交给模型；nn_custom 要的是时间窗口（window=8）展开后的输入。
  另外 `errmap` 把这个 ValueError 归成“输入不合法”。
- 补充：同样设置用“按目标 ARL₀ 蒙特卡洛校准”时**没有**报错（运行 9–11 都出了结果），只有 F4 的名称问题。

---

## 观察到但不算失败的地方（供界面设计参考）

- “ARL 实验”页左侧的“2. 过程”“3. 故障”“4. 控制图”面板默认收起；神经网络页点“送到模拟页比较”后跳到这一页，加进来的那张图在收起的“4. 控制图”里，看不到。
- 质量控制图页默认开着“自动重算”：换数据集后旧结果只闪一下就自动重画（这本身是对的）；关掉自动重算后“旧结果：参数已改，尚未重算。”一直显示、结果变灰、“加入报告”不可点（已测，通过）。
- 新窗口里打开项目文件时，右下角提示“数据集太多，为腾出内存已从列表里移走 7 份（没保存的数据不会被移走）”：测试会话里数据集超过 30 份，是设计的行为。
