# F22 前端修复（第二组）说明：系统复查 第十三–二十四节 + “加入报告记错页面” + 导出“已导出”不看保存结果

分支：`claude/f22-ui-b`（从 `claude/ui-alignment` 拉出）。新测试：`spc-lab/tests/test_f22_ui_b.py`（7 个假 DOM 场景 + 5 个静态检查）。
没有改 `resultstate.js`、`common.js`；需要公共机制的地方都在页面文件里用现有接口接上（见末尾“和公共机制那组的衔接”）。

## 跨页：0-4 / 19-1 “加入报告”记下的计算设置来自别的页面
- 改动：`report.js` 记录每次调用的发起页面（`post()` / `runJob()` 外面包一层，发起时按请求体记下当时的页面，算完再登记，中途换页也不会记错）；新增 `CALLS_BY_PAGE`、`repIndexCalls()`；`lastCallFor(target, outId)` 只取结果区所在页面的调用，别页没有就返回空，不借别页的；旧项目文件里没写页面的记录照旧可用。`addToReport` 一键流程条目改记各步请求（`repFlowCall`，`flow.js` 结果里带上每步的 api/request）。`analysislog.js` 传 outId；`aidock.js` 每页“问 AI”也只带本页的调用和结果（`RESULTS_BY_PAGE`）。打开项目后（`report.js`、`projectx.js`）重建索引。
- 验证：`test_report_and_dock_use_calls_of_the_result_page`（控制图页算 X̄-S → 流程页算 I-MR → 控制图页加入报告/分析记录/问 AI 都是 X̄-S；中途换页仍记在发起页；别页的不借用；旧记录可用）。
- 真实浏览器：不需要（逻辑在假 DOM 里跑通）；建议顺手点一遍“控制图 → 一键流程 → 回控制图加入报告”。

## 跨页：0-6 导出/保存提示不看保存结果（只改本组页面的文件）
- 改动：`knowledge.js`（`kbSaveBlob`/`kbSaveB64` 改走公共 `saveFile` 并返回结果，`kbSaidSaved` 按结果写提示）、`refimport.js`（BibTeX/RIS/CSL 导出、Obsidian 压缩包）、`paper.js`（导出 LaTeX/Word/Markdown、下载 refs.bib）、`profile.js`、`projectx.js`（项目 zip：await 保存结果，“已下载”改“已导出”，取消/失败照实写）、`report.js`（Word 报告：等保存结果再写“已生成”，`repSaidSaved`）、`notebook.js`（删掉遮住公共 `saveFile` 的同名函数，改名 `nbSave` 并调用公共的，右下角有保存结果）。
- 验证：`test_report_feedback_and_docx_save_result`（取消/成功/失败三种）、`test_knowledge_open_fail_stale_rules_and_export`（取消不写“已导出”，成功写路径）、`test_exports_wait_for_save_result`（静态）。
- 没改：`exportall.js`、`repro.js`、`roadmap.js`、`nnarch.js`、`simfigs.js`（属于〇、二、三、五节的页面，归公共机制那组）。
- 真实浏览器：建议在桌面版“存储为”对话框里点一次“取消”确认提示。

## 十三、预测模型
- 13-1 已修：`forecast.js` 数据列改 `columnSelect(..., { role: "measure" })`，不再默认序号/时间列。验证：静态检查。真实浏览器：否。

## 十四、控制图优化设计
- 14-1 已修：`opt.js` 新增 `optHead()`（问题、图种、δ、ARL₀ 约束或经济设计的 n 上限/约束、所用方法、预算、种子），在页面里替换 `ResultState.UNITS` 中 opt 单元的 head（单元标了 `headFull` 时不覆盖，见末尾）。验证：全套测试；真实浏览器：看一眼结果上方“本结果：”一行。

## 十五、多元与测量系统
- 15-1 已修：`msa.js` 各列按角色挑（测量值列只从测量列挑；零件/操作员/样品/检验员从分组、编号、文字列挑，按列名优先级），几个框默认不同列；多元变量默认只选测量列（≤4）；用户自己选过的列不改。计算前 `msaCheckColumns`：量具 R&R、嵌套、属性一致性、线性研究的列互不相同，方差分析响应列不能是因子，T² 行标签列不能是变量；报错带 field，贴到对应框。
- 15-2 已修：`msaHead()` 写出各分析类型用到的列和阶段/参考行数（同 14-1 的办法）。
- 验证：`test_msa_and_alarm_columns_by_role_and_distinct`。真实浏览器：否。

## 十六、可解释报警
- 16-1 已修：`alarm.js` 非示例数据默认只勾测量列（≤4，不含序号/时间/故障记录），数据集列表刷新时不覆盖用户已选的列；计算前 `alCheckColumns`：没选变量、故障记录列同时是监控变量都报错。验证：同上测试。
- 16-2 没改：属于 0-7“空输入当 0”，归公共机制那组（他们统一改 `+$("x").value`）。

## 十七、文献知识库
- 17-1 已修：卡片保存、标“测试/排除”、删除，以及卡片列表有变动（导入、队列处理）或后端说规则过期时，“常见做法”“提炼规则”的结果变灰并在上面写“旧结果：…”和“重新汇总/重新提炼”按钮，本地问答也标旧（`ResultState.stale("kbAskOut")`）；重算后去掉。
- 17-2 已修：打开卡片时先写“正在打开卡片 xx……”并把上一张变灰；失败时清掉上一张，写“没打开卡片 xx：原因（之前打开的卡片 yy 已收起）”；正在编辑时不丢修改；连点多张以最后一次为准。
- 17-3 已修：见 0-6。
- 17-4 已修：`.kb-meta`、标题和正文 `overflow-wrap:anywhere`。真实浏览器：窄窗口看一眼长 DOI。
- 验证：`test_knowledge_open_fail_stale_rules_and_export`。

## 十八、论文初稿 / 研究档案 / 研究笔记本
- 18-1、18-2 已修：见 0-6。
- 18-3 已修：`paper.js`“从统计分析结果填入”只取统计分析、质量控制图、案例三页自己算的结果，结果区已标旧（旧/没算成/计算中）的跳过并写明跳过了哪几项；“从 ARL 校准与扫描结果填入”在扫描结果是旧的时拒绝。暴露 `window.paperAnalysisPicks` 供测试。
- 验证：`test_project_zip_and_paper_fill_skip_stale_results`。

## 十九、报告与项目 / 导出项目
- 19-1 已修：见 0-4。
- 19-2 已修：结果区没有可收的内容时，按钮写“这里还没有可加入的结果”，返回 false；HTML 下载在报告为空时也提示。
- 19-3 已修：见 0-6（Word 报告）。
- 另外（0-5 中项目导出部分）：`projectx.js` 项目 zip 不收旧结果里的图（结果区带 `rs-stale`/`rs-busy`），提示里写跳过了几张。没改 `exportall.js` 的页面级“一键导出”（归〇节那组）。
- `addToReport`/`addAnalysisLog` 也拒绝页面自己标了 `rs-stale`/`rs-busy` 的结果区（流程图、知识库这类没登记成结果单元的）。

## 二十、一键流程（20-1 严重项归公共机制那组）
- 20-2 已修：`flowFields()` 记下“流程 + 数据集”签名；切回本页、数据集列表变化时原样保留已填的规格限、列、选项；只在换流程（`reset`）或换数据集时回到默认值。
- 20-3 已修：默认列名不在数据里时按角色挑（测量列、子组列用分组列、故障记录列用事件列），多元变量预选测量列；运行前检查必填列和“同一列两种用途”（测量值/子组、响应/因子、变量/故障记录），报错不发请求。
- 20-4 已修（和 0-7 同一处代码，因为这几行在本组改的流程模板里）：`flowNum()`，空着才用默认值，填 0 照发（预测步数 0 不再变 12），非数字报错；规格限、参考行数、after 同样处理。合并时请和公共机制那组的 0-7 改动对一下 flow.js。
- 验证：`test_flow_fields_roles_keep_values_and_numbers`。真实浏览器：否。

## 二十一、流程图与技术路线图
- 21-1 已修：`diagram.js` 文字写错没能重画时，旧图变灰，图上方写“旧图：…”，图里的导出和“加入报告”按钮不可点；改对后自动重画并去掉标记；文字清空也去掉。验证：`test_diagram_keeps_old_figure_marked_when_text_is_wrong`。

## 二十二、AI 助手 / 每页“问 AI”
- 22-1 已修：关闭按钮加 aria-label“收起“问 AI””。
- 22-2 已修：`align.css` ≤760px 时抽屉左右各留 `--float-gap`，不再按 `100vw - 260px` 变窄。真实浏览器：需要（窄窗口看一眼）。
- 另：每页“问 AI”只带本页的调用和结果（见 0-4）。

## 二十三、首页 / 指南 / 教程 / 新手引导
- 23-1 已修：`help.js` 模块引导卡片改成占位的普通块（放在页面标题和第一个面板之间），不再浮在第一个面板标题和折叠箭头上；箭头指向上面的页面标题；role 改 region（不是模态）；点“上一步/下一步”时焦点留在卡片里。真实浏览器：需要（看位置）。
- 23-2 没改：程序派发 change 不冒泡属于 0-1，归公共机制那组。

## 二十四、顶栏与布局
- 24-1 已修：`align.css` ≤1200px 时顶栏有图标的按钮只显示图标（文字仍在按钮里给读屏软件，悬停有提示；语言切换、新版本提示照常显示文字），搜索框去掉快捷键提示；≤600px 允许换行。真实浏览器：需要（760–1200px 宽看按钮是否都在窗口内）。
- 24-2 已修：图框标题栏允许折行，按钮组整块换到下一行靠右。真实浏览器：需要。

## 新增界面文字
已加进 `i18n.js`（以及 `knowledge.js` 的 KNOWLEDGE_I18N）：这里还没有可加入的结果、Word 报告已生成，正在保存…、文件没有存成。、旧图提示、收起“问 AI”、重新汇总、重新提炼、卡片列表有变动 等。flow/msa/alarm 的报错按现有写法中英文并写。

## 和公共机制那组的衔接（请合并时留意）
1. `opt.js`、`msa.js` 在页面里替换 `ResultState.UNITS` 中 opt/msa 单元的 `head`。如果那组在 `resultstate.js` 的 0-10 里给这两个单元写了完整标题，请在单元上加 `headFull: true`，这里就不再覆盖；或者删掉页面里的这段。
2. `report.js` 在 `post`/`runJob` 外面包了一层（只记发起页面）；`recordCall` 第三个参数可选（用 `arguments`，签名仍是 `(url, body)`，旧测试的正则不变）。
3. `flow.js` 第 20-4 项和 0-7 改的是同一处，合并时可能冲突，以本分支的 `flowNum` 为准即可（语义和 `numIn` 一致：空着用默认值）。
4. `test_refimport.py` 的假 `URL` 补了 `revokeObjectURL`（知识库导出改走公共 `saveFile`）。

## 测试
`cd spc-lab && OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 python3 -m unittest discover -s tests -q`：1666 个测试全部通过（15 个跳过），本机 2026-12-22。
