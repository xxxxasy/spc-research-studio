# E2E 验收发现的软件问题（g1：数据中心 › 数据、数据中心 › 因果数据集、全局部件、首页）

来源：真实 Chrome（GitHub Actions）跑 tests_e2e/test_g1_*.py。运行编号和提交号见文末。
每条都是在真实界面上复现到的现象；脚本问题已在前几轮修掉，不在这里。截图在结果分支 claude/e2e-results-acceptance-g1 的 screenshots/，
也复制到了 /mnt/project-files/spc-console/验收/截图-g1/。“根因位置”是读代码后的判断，没有改代码。

| 编号 | 页面 | 步骤 | 应有 | 实际 | 截图 | 控制台报错 | 根因位置（判断） | 其他页面有没有同类 |
|---|---|---|---|---|---|---|---|---|
| g1-01 | 全局（问 AI 抽屉） | AI 服务设成本机 LM Studio（不需要密钥），“问 AI”里点“测试连接”显示“已连接”，再输入问题点“发送” | 发出问题、显示回复 | 提示条“请先在‘AI 助手’页填写服务、模型名和 API 密钥。”，什么都没发出去；只有随便填一个密钥才能用 | test_ai_dock--*-问AI-本机服务发送.png | 无 | static/aidock.js:dockSend 只看 `AI_STATUS.has_key`；后端 status 另有 `ready`、`key_required`（assistant.py:status），本机服务 key_required=false | 方法页“AI 生成”等是否同样只看密钥未逐一测；AI 助手页的状态文字用了 key_required（assistant.js:79），没这个问题 |
| g1-02 | 全局（首次打开） | 新的数据目录第一次打开控制台 | 新手引导和“要自动检查更新吗？”一个等另一个结束再出 | 两个弹层同时出现，互相盖住（相交 68845 px²） | test_first_run_tour_and_update_ask--01-第一次打开-引导和更新询问.png | 无 | static/tour.js:tourStart 与 static/update.js:updCheck→updAsk 各自在启动时弹出，没有互相等 | — |
| g1-03 | 全局（侧栏） | 看侧栏、顶栏 | 按 12-21 的决定只做本地工具，不该有账号 / 登录 / 密码入口 | 侧栏左下仍有账号入口（“本机使用 · 未登录”、“数据未加密”等，共 4 处文字） | test_sidebar_every_entry--01-侧栏-最后一页.png | 无 | static/account.js（左下角账号入口，第 79 行起） | “研究档案”页末尾的“账号与安全”也在（account.js 说明第 6 条） |
| g1-04 | 全局（共用图表） | 同一张控制图连续重画 5 次，数 document 上的 langchange 监听器 | 个数不变（旧图的监听器要去掉） | 23 → 28，每画一次多 1 个 | test_shared_result_widgets--*-AI增强解读.png | 无 | static/common.js:760 每个图框都 `document.addEventListener("langchange", …)`，只在回调里判断 isConnected，从不移除 | 所有用 figure()/表格框的页面都会累积 |
| g1-05 | 全局（共用部件：结果区空状态） | 第一次打开质量控制图页 | 结果区显示“还没有结果”和“用内置数据试一下”按钮 | 空状态框生成了但被隐藏，只看到一句“选择数据集和控制图后点‘画控制图’。”，没有“用内置数据试一下” | test_shared_result_widgets--01-空状态.png | 无 | static/ux.js:uxEmpty 的 check() 把结果区里原来的提示文字当成“已有结果”，于是把空状态藏起来 | 其他页结果区也有提示文字的同样会藏（未逐页测） |
| g1-06 | 全局（控制图卡片选择器） | 质量控制图页“更换”→ 点一个分组 → 再点“全部” | 所有分组的卡片都列出来 | 只列出 2 组（计量型单值、子组），分组按钮有 8 个 | test_shared_result_widgets--*-卡片选择器-全部.png | 无 | static/ux.js 卡片选择器（.uxpickpane）切回“全部”时没有重新渲染全部分组（判断） | — |
| g1-07 | 全局（左栏收起按钮） | 质量控制图页看“收起左侧设置”按钮 | 不压在第一个面板标题上 | 和第一个面板标题相交 576 px² | test_shared_result_widgets--*-收起设置按钮.png | 无 | static/ux.js / ux.css 的收起按钮定位 | 其他用 .grid2 左栏的页面同一个按钮 |
| g1-08 | 全局（英文界面） | 切到 English，看顶栏、侧栏、命令面板、快捷键、检查更新、问 AI、导入框 | 没有中文残留（数据名除外） | 侧栏底部图标的 title（工具、一键流程、AI 助手、研究笔记本、研究档案、教程、使用指南、深色模式、数据未加密、打开命令面板、打开分析记录）；命令面板分组“1 数据中心…5 项目导出”；快捷键清单“拖动、空格、Ctrl+滚轮”；检查更新“自动检查更新（每天最多一次…）”；问 AI 的提示框 placeholder、“收起”、“和‘AI 助手’页是同一段对话。”、调用记录“调用了 2 次控制台功能…输入 / 结果”、测试连接结果“已连接：LM Studio（本机）…”（后端中文）；导入框“编码 utf-8，分隔符：逗号”“已保存到‘我的数据集’”、× 的 aria-label“关闭” | test_language_switch_global--02/03/05-*.png，test_ai_dock--*-问AI-英文.png，test_import_dialog_and_files--*-英文导入框.png，test_home_english--01-首页-英文.png | 无 | static/i18n.js 词表缺这些条目；aidock.js 的 dockLog 标了 data-noi18n；测试连接、导入说明是后端拼的中文（assistant.py test、importer.py） | g2 的控制图页、方法设计页同样有（见 E2E-findings-g2.md） |
| g1-09 | 数据中心 › 数据（英文） | English 下看数据页、生成模拟数据、常用文献数据结构、数据体检 | 没有中文残留 | “一键导出本页全部图表和数据 / 含 PDF / 放大”；生成参数说明“过程：独立同分布，正态噪声，单变量 / 故障：无故障 / 200 行，随机种子…”；结构卡片“常配合的控制图…”“起均值偏移…个标准差”；数据体检整块（标题、说明、列名、按钮“一键体检”、“8 项正常”等）；多处 title / aria-label（“把下面各部分都收起来”“预设数据结构”“故障类型图示”、故障公式说明） | test_data_page_english_and_widths--01-数据页-英文.png，test_health_check--02-英文-体检.png，test_struct_presets--03-英文-结构.png，test_simulate_dataset--03-英文-生成.png | 无 | i18n.js 缺词；生成参数说明来自后端 api.py:describe_generation（有 en 字段但页面显示 zh）；数据体检面板 health.js 未接 i18n | 因果页同样（g1-10） |
| g1-10 | 数据中心 › 因果数据集（英文） | English 下打开因果页 | 没有中文残留 | 页面说明、“1. 模板与结构方程”、模板说明“x1 → x2 → x3 → x4，故障从上游…”、“结构方程（每行…”等仍是中文 | test_causal_graph_editing--*-英文*.png | 无 | static/causal.js 文字未进 i18n | — |
| g1-11 | 数据中心 › 数据（导入） | 导入正好 1 000 000 行数据（加表头 1 000 001 行） | 能导入（上限写的是 100 万行） | “行数超过上限 1000000” | test_import_dialog_and_files--05-100万行.png | 400 /api/data/upload（中文提示，属预期报错通道） | studio/importer.py:226 `rows.append(r)` 把表头也算进行数，`len(rows) > MAX_RAW_ROWS` 差 1 | importer.py:330（Excel 分支）同样写法 |
| g1-12 | 数据中心 › 数据（导入） | 导入各行字段数不一致的 CSV（第 3 行少一个、第 4 行多一个） | 提示哪几行字段数不一致、怎么处理的 | 直接“已导入 4 行，4 列”，没有任何提示 | test_import_dialog_and_files--04-参差导入.png | 无 | studio/importer.py 读 CSV 时补齐 / 截断没有记录提示 | — |
| g1-13 | 数据中心 › 数据（导入 Excel） | 导入 .xlsx 里日期格式（内置格式 14）的单元格 | 日期列是日期（2026-01-03） | 导出这份数据后第一行“日期”是空的；导入说明写“日期显示为 Excel 序列数” | test_import_dialog_and_files--03-*.png | 无 | studio/importer.py 的 xlsx 读取不处理日期格式；测试文件是脚本手写的最小 xlsx（numFmtId 14），建议再用真 Excel 文件复核一次 | — |
| g1-14 | 数据中心 › 数据（上传大小） | 直接向 /api/data/upload 发 27 MB 请求体 | 413 + 说怎么导入大数据（分批 / 先删列） | 413 + “请减少内容（例如少放几张图、分几次提交）”，说的是图片，和导入数据无关 | — | 413（预期） | studio/server.py:342 所有接口共用一句超限提示 | demo.py:161 同一句 |
| g1-15 | 数据中心 › 数据（整理） | 宽表转长表得到“子组、来源列、值”，再“每 4 行一个子组”加子组列 | 不覆盖已有列（新列换名或先提醒） | 新数据集只有 子组 / 来源列 / 值 三列：原来的“子组”（原行号）被新编号悄悄覆盖 | test_dataset_list_preview_transform--*.png | 无 | studio/api.py:955 `name = req.get("name") or "子组"; cols[name] = …` 不检查同名 | — |
| g1-16 | 数据中心 › 数据（用它分析） | 数据集行“用它分析…”选“多元与测量系统” | 打开该页并把数据集框切到这份数据 | 打开了页面，数据集框还是别的数据（d8，应为这份 d33）；质量控制图 / 统计分析 / 多图对比 / 预测 / 可解释报警这几项切换正常 | test_dataset_list_preview_transform--*.png | 无 | static/data.js:useDataset 只在目标页下拉框里已有这个选项时才切；多元页的数据集框可能按列数过滤或初始化时重设（判断） | — |
| g1-17 | 数据中心 › 数据（用它分析） | “用它分析…”选“数据体检（本页）” | 滚到数据体检并立即体检这份数据（选项说“立即体检”） | 30 秒内没有出现“体检完成” | test_dataset_list_preview_transform--*.png | 无 | static/data.js:dpHealth → healthUseDataset 只选中数据集，没有触发体检（判断） | — |
| g1-18 | 数据中心 › 数据（我的数据集） | 30 行、一列“w”的 CSV 导入后“保存到我的数据集”，在“我的数据集”里点这一条的“导出 CSV” | 30 行、列名 w | 31 行，列名变成“C1”，第一行数据是“w”（列名被当成数据） | — | 无 | studio/library.py 保存或导出时没有保留表头（判断，单列文件的表头识别） | 数据页列表里导出同一份（内存里那份）是对的 |
| g1-19 | 数据中心 › 数据（常用文献数据结构） | 多元等相关结构，“作用的变量（从 1 起，逗号分隔）”填 9（只有 5 个变量） | 说清要填 1–5 | “指定变量的下标须为 0–4 之间的整数（0 起算）”：和框的标签（从 1 起）矛盾 | test_struct_presets--01-结构-最后一张.png | 无 | studio/api.py:320 附近 _VARS 校验用接口的 0 起算下标写报错 | 其他“从 1 起”的变量框（模拟页故障变量）可能同样 |
| g1-20 | 数据中心 › 数据（生成模拟数据） | 故障选“标准差放大”、δ=2 生成 | 界面写清标准差变成几倍 | 数据里 τ 后标准差是 3 倍（1+δ），界面只写“标准差放大/减小，δ = 2” | test_simulate_dataset--01-生成默认.png | 无 | studio/api.py:describe_generation 的故障说明 | 因果页、模拟页的同名故障 |
| g1-21 | 数据中心 › 数据（生成模拟数据） | 线性漂移 δ=2、τ=101 | 界面写清漂移多快 | 数据是每行 0.04σ、50 行到 2σ，界面只写“线性漂移，δ = 2” | test_simulate_dataset--01-生成默认.png | 无 | 同上 | 同上 |
| g1-22 | 数据中心 › 数据（数据集列表） | 窗口 1000 px 宽，看数据集列表一行 | 按钮不用横向滚动也看得见（或换行） | “预览”“导出 CSV”“删除”都在窗口右边外面 | test_dataset_list_preview_transform--02-数据集列表-1000.png | 无 | static/data.js 列表行按钮不换行（一行 6 个按钮 + 下拉） | 1600 px 宽时正常 |
| g1-23 | 首页 | 首页“控制图库”卡片 | 跳到模拟页并看到控制图列表 | 跳到了 ARL 实验 › 单条路径与 ARL，但控制图列表不在屏幕上（没滚到或在收起的面板里） | test_home_cards_and_modules--*.png | 无 | static/home.js 跳转后只定位、没展开所在面板（判断） | — |
| g1-24 | 全局（问 AI 删除数据集） | 请 AI 删除一个数据集并在确认框里确认 | 删除后页面不再请求这份数据 | 删除后浏览器还发了一次 /api/data/explore，回 400“找不到这个数据集” | — | 400 POST /api/data/explore {"error": "找不到这个数据集…"} | 数据页预览（datapreview.js）还拿着被删数据集的编号（判断） | — |

说明：
- “预期 400”：服务端对非法输入按设计回 400 并给中文提示，浏览器会在控制台打“Failed to load resource … 400”。这类记录在脚本里按“预期”处理（逐条核对了界面上的提示文字），不算软件问题；g1-24 那条不是故意填错引起的，单独列出。
- 没测的项见 /mnt/project-files/spc-console/验收/页面结果-g1.md。
