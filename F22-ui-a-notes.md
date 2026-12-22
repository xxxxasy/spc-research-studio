# F22-ui-a 前端修复记录（2026-12-22 系统复查 〇、一–十二）

分支 `claude/f22-ui-a`（从 `claude/ui-alignment` 拉出）。逐条：改了什么（文件）、怎么验证、要不要真实浏览器再看。
新测试：`spc-lab/tests/test_f22_ui_a.py`（node 假 DOM 跑真实页面脚本 + 静态检查 + 后端整数检查）。
假 DOM 改动：`tests/test_panels.py` 的 `Event` 和浏览器一样默认 `bubbles=false`，`click()` 冒泡；模拟用户操作的测试事件（click、keydown、pointer*、input、change、focusout）都写明 `bubbles: true`（test_panels / test_stale_results / test_canvaskit / test_causal_inline / test_cc_round3 / test_structviz_edit / test_ui_batch4）。

## 〇 公共问题

| 项 | 改动 | 验证 | 浏览器 |
|---|---|---|---|
| 0-1【严重】程序切换不标旧 | resultstate.js：input/change 监听改成捕获阶段；所有 `new Event("change")` 改成 `{ bubbles: true }`（alarm、cases、cc、common、data、datapreview、diagram、forecast、health、home、method、msa、nnarch）；data.js `useDataset` 只改目标页的下拉框；新增 `ResultState.touched(el)`，程序改值不派发事件的地方（删除数据集后下拉框换掉、扫描页默认目标、流程页换示例数据、方法页换代码、体检全选/清空）调用它 | test_f22_ui_a `test_0_1_*`（非冒泡派发后 state=stale；静态检查无遗漏派发） | 建议在 Chrome/Safari 用“数据 → 用它分析”点一遍 |
| 0-2【严重】报错进了收起的面板 | resultstate.js：`reveal()` 沿祖先展开 `.pu-collapsed`、`<details>`、收起的左栏，再 `scrollIntoView` + `focus`；前端空框错误带 `e.input` 直接定位 | `test_0_2_*`（收起面板展开、焦点在出错框、details 展开） | 需要看滚动是否到位 |
| 0-3【严重】ML 结果挤进左栏 | mlcc.js：右栏包一层 `.mlcc-right`，`mlccOut` 在里面；resultstate.js `bar()` 发现结果容器直接是 `.grid2` 的格子时先包一层 `.rs-cell`（所有单元通用保护） | `test_0_3_*`（网格仍是 2 格、提示条在右栏；通用保护） | 需要看实际宽度 |
| 0-4 加入报告的设置来自别页 | resultstate.js：计算进行中 `post()`/后台任务完成时的请求记到正在算的单元（`noteCall`），成功后成为这份结果的请求；`lastCallFor(target, outId)` 先用 `ResultState.callFor`；控制图加标注、自动迭代后用 `setRequest` 换掉；report.js、analysislog.js 用新办法；common.js post、jobs.js 调用 | `test_0_4_*`（案例页再调同一接口后，报告 config 仍是本页请求） | 否 |
| 0-5 导出不看旧结果 | exportall.js：一键导出跳过带 `rs-stale`/`rs-busy` 的图表，README 写明跳过几张；全是旧的就报错；新增 `ResultState.pageStates(page)`、`isOld(ref)` 供论文“从结果填入”、项目导出（另一前端分工的页面）使用 | `test_0_5_*`（静态） | 需要真机导出一次看 README |
| 0-6 “已下载”不看保存结果 | exportall.js（await saveFile，提示用 saveResultText）、repro.js、nnarch.js、simfigs.js（复制失败改保存时照结果写）、sim.js 路径 CSV、data.js 数据集 CSV、figstyle.js（saveBlob 交给 saveFile）、common.js downloadSVG 返回保存结果。paper/profile/knowledge/refimport/report/projectx/notebook/roadmap 属十三–二十四分工，未改（公共 saveFile/saveResultText 已可直接用） | `test_0_6_*`（静态）；test_desktop_save 全过 | 桌面版点“取消”核对两处提示一致 |
| 0-7 空框当 0、后端整数截断 | common.js 新增 `numReq(id, def, label)`（必填空着报“请填写 xx”，框藏着时返回默认）；sim、cc、cmp、sweep、analysis、causal、data、mlcc、nnarch、explainability、simfigs、structviz、alarm、forecast、msa、opt、flow 的计算请求改用 numReq / numIn，不再 `+$().value`、不再 Math.round / parseInt；sim.js `base(strict)`/`faultBase(strict)`/`readCharts(strict)`：计算时 strict，其他页只读设置时不报错。后端 api.py `_num(kind=int)` 非整数报“须为整数”（2.7 不再变 2，布尔值也拒绝）；cc_api 标注点号、engine/causal n/seed/burn_in、profile 整数参数同样处理 | `test_0_7_*`、`test_0_2_*`（numReq）、`BackendIntegerTests` | 否 |
| 0-8 右下角浮层互相盖住 | common.js `floatStack()`：保存结果、操作提示（新的 `#hintNotice`，不再替换 `#saveNotice`）、分析记录提示纵向排队；align.css `.float-stack` 在“问 AI”按钮上方 | `test_0_8_*`（两条提示同时在栈里、保存路径没被替换） | 需要看位置和间距 |
| 0-9 左栏收起按钮与折叠箭头重叠 | 重叠已在 ui-alignment 分支处理（标题行留出右边距）；本次补 `aria-label`、`aria-expanded`，打开时已收起也写“展开” | `test_0_9_*` | 需要看 |
| 0-10 “本结果”写不全 | resultstate.js `reqHead()`：成功后按这份结果自己的请求补上第 2 列、分组/子组列、零件/操作员列、标签列、阶段、子组大小、给定参数、目标 ARL₀、种子、过程/故障等；cc、analysis、msa、cmp、opt 及没有 head 的单元（sim、sweep、xpl、nn）都用 | `test_0_4_*`（ctx 含第一阶段、子组列、给定参数） | 否 |

## 一、数据中心
- 1-1 体检结果标旧：health.js 每个体检面板编号并 `ResultState.register` 登记（结果区、按钮、设置区）；“采纳这些建议”旧结果时不可点；没选数据集走 fail。验证：静态；需浏览器点一遍。
- 1-2 数据集“导出 CSV”：try/catch + saveFile，结果写在列表下方。验证：静态。
- 1-3 体检默认只勾测量列，并标列角色。验证：静态；浏览器看一下下拉框文字。
- 1-4 导入弹窗 Tab 循环（`dpTrapTab`）。验证：静态；需浏览器用 Tab 走一圈。
- 1-5 删除数据集后下拉框换掉：common.js `datasetSelect` 调 `ResultState.touched`。

## 二、方法设计 / 复现论文
- 2-1 试运行结果：新单元 `methodVal`（代码框、参数表、变量个数、报警方向），保存也算这份结果；程序换代码时 touched。
- 2-2 AI 草稿 `methodAi`（说明改了标旧，AI 服务设置不算）、方法章节草稿 `methodText`（重新保存后标旧，复制按钮不可点）。上传读取结果 `methodUploadOut` 只取决于上传的文件，没有登记。
- 2-3 复现：提取结果改了 `ResultState.stale("repro")`，结果、对比、导出变灰不可点；表格数字格填错标红并提示。
- 验证：静态 + test_stale_results/test_method 全过；需浏览器看一次。

## 三、神经网络结构
- 3-1 改结构 / 撤销 / 重做 / 变量个数：`nnStructChanged()` 标旧并重画“结构在训练后改过”的说明。
- 3-2 用数据集时只自动勾测量列。
- 3-3 窗口、变量个数不合法时贴框报错、不改结构（`nnIntIn`）；φ、ρ、δ 空着报错；没选数据/列走 fail。
- 3-4 每层表“作用”列换行并包横向滚动框；`nnResult` 加 `.scroll`。
- 验证：静态 + test_stale_results d4、test_nnarch 全过；3-4 需浏览器看宽度。

## 四、可解释性设计
- 4-1 按列角色勾前 6 个测量列并标角色；不再四舍五入长度、τ、种子、轮数等（小数由后端报错）。
- 4-2 head 由 reqHead 从请求（含 `data` 里的数据集、列）补上。

## 五、模拟与 ARL
- 5-1 “下载这条数据（CSV）”加入 path 单元的 `also`（旧结果时不可点）；CSV 写生成时的种子（后端 `/api/path` 回传 `seed`、`length`）；走 saveFile。
- 5-2 VSI 单元 forms 加上共享的随机种子框。
- 5-3 第一阶段样本量：所有控制图都失败时按失败处理。
- 5-4 偏移量格式错误带 field，贴到偏移量框。
- 0-7 的空框处理：过程、控制图参数、故障、长度、种子、第一阶段、VSI 全部参数。

## 六、ARL₀ 校准与偏移扫描
- 6-1 页面改默认目标 ARL₀ 时 touched（标旧）。
- 6-2 控制图多时把图加高，图例不溢出。需浏览器看 15 条以上。

## 七、因果数据集
- 7-1 读代码确认：图上增删边、改系数都经 commitGraph → applyModel → 重新标新；拖动只改布局。未改，建议浏览器回归一次。另：边编辑空框不再当 0、滞后不再四舍五入；生成数据集时空框报错。

## 八、质量控制图
- 8-1 估计值表、T² 贡献表的值列换行（`table(..., { wrap })`，CSS `td.wrap`）。需浏览器看。
- 8-2 同列检查：数据列与子组列 / 品种列 / 样本量列 / 频数列 / 标签列不能相同，角色列之间也不能相同。
- 8-3 给定全部参数（known）时不画第一/第二阶段分界，估计值表不写“估计控制限所用的子组”。需浏览器按符号图 θ₀ 给定复测。
- 8-4 判异规则参数填了非数字时报错贴框（空着才用默认）；α 的 HTML 下限改成 0.000001，与后端一致。

## 九、ML 监控
- 9-1 见 0-3。9-2 参数空着 = 方法默认（不发）、保留比例空着 = 0.3，说明保留比例 0 的含义。9-3 没选数据/列走 fail。

## 十、多图对比
- 10-1 “下载对比表 CSV”加入 cmp 单元的 `also`。
- 10-2 标签列按角色挑（没有就留空）；监控列只自动选测量列；标签列 / 故障变量列不能在监控列里。
- 10-3 后端：第一阶段行数填 0 报范围错误，只有空着才“到第一个故障为止”。
- 10-4 head 由 reqHead 补数据集和列。

## 十一、真实数据集与案例
- 11-1 标题在计算完成后按这次的计划写（`headAt: "done"`），带子组列、图名、第一阶段数。
- 11-2 设置里的数据列、子组列按列角色标注；同列检查。
- 11-3 重新分析后“改设置重新分析”保持打开，焦点回到按钮。

## 十二、统计分析
- 12-1 本结果写第 2 列、分组列、多选列（reqHead）。
- 12-2 假设值、置信水平、子组大小、比例摘要等空着报“请填写 xx”。

## 二十（〇 里的严重项，与十三–二十四分工协调后由本分支修）一键流程
- 20-1 新单元 `flow`：换流程、换数据集、改字段后标旧，“加入报告”不可点；`callFor` 对一键流程返回 null（不把最后一步当成整份设置）。
- 20-2 `flowFields(reset)`：只有换流程时回到默认值；切回本页、数据集列表变化、换数据集时保留已填的值和选的列。
- 20-3 默认列名不在数据里时按角色挑（测量 / 分组 / 标签），不退回第一列；同列检查（数据列 = 子组列、响应列在因子里、记录列在变量列里）；必选列和参考行数空着报错。
- 20-4 预测步数、季节周期空着才用默认，0 就是 0；参考行数不再空 = 0。
- 验证：`test_flow_stale_and_keeps_fields`。需浏览器走一遍三个内置流程。

## 共享文件里给另一前端分工用的接口
- `ResultState.register(def)`、`touched(el)`、`fresh(ref)`、`setRequest(ref, url, body)`、`callFor(ref, apis)`、`request(ref)`、`pageStates(page)`、`isOld(ref)`。
- common.js：`numReq(id, def, label)`、`floatStack()`、`showHintNotice` 用独立元素、`table(..., { wrap })`、`downloadSVG` 返回保存结果、列角色 `role: "label"`。

## 需要真实浏览器确认
0-1（用它分析后回原页看旧结果条）、0-2（滚动定位）、0-3（ML 结果宽度）、0-8（提示栈位置）、0-9、3-4、6-2、8-1（表宽）、8-3（θ₀ 给定的符号图）、1-4（Tab 循环）、7-1、20（流程三套模板）。
