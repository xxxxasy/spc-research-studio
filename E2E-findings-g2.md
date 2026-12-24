# E2E 验收发现的软件问题（g2：方法设计 › 质量控制图、定义统计量 / 复现论文、神经网络结构、可解释性设计、优化设计）

来源：真实 Chrome（GitHub Actions）跑 tests_e2e/test_g2_*.py。运行编号和提交号见文末。
关键数字都用测试里自己写的 numpy 代码按教科书公式 / 文献值核对（tests_e2e/g2_expect.py、g2_stats.py、g2_indep.py），没调软件的函数。
脚本问题已在前几轮修掉，不在这里。截图在结果分支 claude/e2e-results-acceptance-g2 的 screenshots/，也复制到 /mnt/project-files/spc-console/验收/截图-g2/。

| 编号 | 页面 | 步骤 | 应有 | 实际 | 截图 | 控制台报错 | 根因位置（判断） | 其他页面有没有同类 |
|---|---|---|---|---|---|---|---|---|
| g2-01 | 质量控制图（广义方差 |S| 图） | 20 组 × 5、p = 3 的多元数据画 |S| 图 | 中心线 = E|Sᵢ| = b₁|Σ|（b₁ = 0.375）：用 mean|Sᵢ|（Alt 1985）或 b₁·|S_pooled| | 中心线 = |S_pooled| = 0.9297，控制限也按 |S_pooled|/b₁ 算；20 个 |Sᵢ| 有 17 个在中心线以下（中心线和上限都偏高约 1/b₁ = 2.7 倍） | test_cc_every_chart_numbers--32-广义方差图.png | 无 | stats/control_ext.py 约 548–552 行：`cl = detS; u = detS / b1 * …`，S 是合并（平均）协方差阵，|S|/b₁ 不是 |Σ| 的估计 | — |
| g2-02 | 质量控制图（MR 单图、CUSUM） | 画 MR 单图、CUSUM 图，看“项目 / 值”表 | 不把数据均值写成“中心线”（MR 图中心线是 MR̄，CUSUM 是 0） | 两张图的表里都有“中心线（均值）= 10.00038”（H103 仍在） | test_cc_every_chart_numbers--02-MR_图.png、--14-CUSUM_图_k_0.5_h_4_FIR_0.png | 无 | static/cc.js:499 对除计数型外的所有图都加“中心线（均值）” | — |
| g2-03 | 质量控制图（子组图） | X̄-R（按批次分组）看“一阶自相关” | 写明是子组均值的一阶自相关（H109） | 表里只写“一阶自相关”，提示里也没说是谁的 | —（本步没单独截图） | 无 | static/cc.js 估计值表 | — |
| g2-04 | 质量控制图（图上标注） | 点第 10 点加标注“换料”，再点第 10 点 →“删除这条标注” | 标注从图和结果区里都去掉 | 图上没了，但下面“智能解读”里还写着这条标注（结果区里的解读没有跟着重算） | test_cc_history_and_interactions--03-标注.png | 无 | static/cc.js:ccSetAnnotations 重画图但不刷新解读块（判断） | — |
| g2-05 | 质量控制图（输入框报错位置） | EWMA 的 L、Box-Cox λ、剔除的点、自动剔除轮数、P 图样本量 n、已知不合格品率 p₀、判异规则 1 的 k、规则 2 的 n 填非法值后点“画控制图” | 红字贴在出错的框旁（框标红） | 报错只出现在按钮下的提示条，框旁没有红字、框也没标出错（共 22 次） | test_cc_bad_inputs--01-ccLw-0.png、--05-ccLambda-9.png、--22-ccN-0.png、--26-ccP0-0.png 等 | 400（预期，中文提示） | static/resultstate.js:fieldFor 按后端 field 名找框：后端写“L”“lam”“size”等，框 id 是 ccLw、ccLambda、ccN…，对不上；有的报错（剔除、判异规则）后端没带 field | 神经网络页“演示路径长度”同样（g2-14）；g1 数据页的生成器正常（框旁有红字） |
| g2-06 | 质量控制图 / 机器学习监控 / 神经网络 / 优化设计（填不成数字） | 数字框里打“1e”这类浏览器认不成数字的字符再计算：控制图页 θ₀、Box-Cox λ、用前几个点、只画第几行、自动剔除轮数、已知均值 / 标准差；机器学习监控第一阶段行数；神经网络最多训练轮数；优化设计 n 最大到 | 提示“须填数字” | 不报错，按“没填”或默认值照样算了（Box-Cox λ 那次结果写“λ = 5”） | test_cc_bad_inputs--04-ccTheta0-1e.png、--07-ccLambda-1e.png、--09-ccPhase1-1e.png，test_cc_ml_monitor_panel--03-ML-mlccPhase1-1e.png | 无 | 各页读数字框时只看 input.value（浏览器对坏输入给空串），没看 validity.badInput：cc.js numOrNull、nnarch.js:nnTrainParams、opt.js:numIn、mlcc.js | g1 的生成器、因果页未见（那边框旁有报错）；定义统计量页“变量个数 p”同样（g2-16） |
| g2-07 | 质量控制图（0 当成没填） | “用前几个点估计控制限”填 0、“只画这几行”从 / 到填 0 | 报错（下限是 2 / 1） | 不报错，当成没填 | test_cc_bad_inputs--08-ccPhase1-0.png | 无 | static/cc.js:261 `if (m) req.phase1 = m`，0 被当成假值；row_from/row_to 同样 | — |
| g2-08 | 质量控制图（剔除的点） | 剔除的点填 999（数据只有 100 点） | 提示超出范围 | 不提示，照样画（悄悄忽略） | test_cc_bad_inputs--14-ccExclude-999.png | 无 | studio/cc_api.py 剔除列表解析不检查范围 | — |
| g2-09 | 质量控制图（P 图提示） | P 图固定样本量填 2.5；已知不合格品率填 −0.1、1.5 | “样本量须为整数”；“p₀ 须在 0–1 之间” | 样本量 2.5 报“不合格品数不能大于样本量”；p₀ = −0.1 / 1.5 报“平均不合格品率为 0 或 1，无法画控制图” | test_cc_bad_inputs--24-ccN-2.5.png、--27-ccP0-1.5.png、--28-ccP0--0.1.png | 400（预期） | studio/cc_api.py P 图参数校验顺序 / 文案 | — |
| g2-10 | 质量控制图（英文界面） | English 下画 11 种图 | 没有中文残留 | “一键导出本页全部图表和数据 / 含 PDF / 放大”；EWMA、CUSUM 的 ARL 说明“Brook & Evans 马尔可夫链…”；G 图、T 图“中位数”；非参数图“第二阶段平均误报率…”；下方机器学习面板“容易被随机切分孤立的异常观测…”“树的数量”“训练随机种子”；title“对异常分做 EWMA…”“固定后结果可复现”“在全屏浮层里看大图”；数据集下拉里内置示例的名字（“示例（模拟）：…”“内置：…（NIST 实测）”） | test_cc_english_texts_en_--01-英文-imr.png … --11-英文-pareto.png | 无 | i18n.js 缺词；估计值表的说明是后端拼的中文 | g1-08、g1-09 同类 |
| g2-11 | 神经网络结构（结果标题） | 训练并校准后看结果上方“本结果：” | 写明用的结构（模板 / 层）和训练数据（H065） | “本结果：单变量 · 故障 mean_shift δ=2 τ=101 · 目标 ARL₀ = 370 · 长度 = 300”：没有结构，还露出内部写法 mean_shift | test_nn_train_export--01-训练结果.png | 无 | static/resultstate.js 的 nn 单元 head 只取过程参数 | — |
| g2-12 | 神经网络结构（导入坏 JSON） | “导入结构 JSON…”选一个坏文件 | 中文说清“不是有效的结构文件” | “导入失败：Expected property name or '}' in JSON at position 1 (line 1 column 2)”（浏览器英文异常原文） | test_nn_train_export--04-结束.png | 无 | static/nnarch.js:447 直接拼 e.message | — |
| g2-13 | 神经网络结构（用数据集训练） | 第一阶段行数填 400（= 全部行数）再训练 | 提示没有监控段（或拒绝） | 照样训练，“完成。” | test_nn_dataset--03-结束.png | 无 | studio/ml_api.py 训练参数校验允许 phase1 = n | 可解释性页限制 phase1 ≤ n−1（interpret_api.py:82），两页口径不一 |
| g2-14 | 神经网络结构（报错位置） | 演示路径长度填 10 | 红字贴在框旁 | 只在按钮下提示“序列长度须在 50–5000 之间”，框旁没有 | —（本步没单独截图） | 400（预期） | 后端 field 名 length 和框 id nnLen 对不上（同 g2-05） | g2-05 |
| g2-15 | 可解释性设计（结果标题） | 数据集模式做二次型分解，看结果上方“本结果：” | 写数据来源、列、统计量（H072） | “本结果：G2-可解释数据 · 温度、压力、流量 · 第一阶段 = 200 · 目标 ARL₀ = 200”：没写统计量（T²）和分解方法 | test_explainability--04-二次型分解.png | 无 | static/resultstate.js 的 xplDec 单元 head | xplModel、xplCheck 同 |
| g2-16 | 定义统计量 / 复现论文 | 变量个数 p 填“1e”后验证；名称清空后保存 | 报错 | p：照样试运行通过；名称：用默认名“我的统计量”保存，没提示 | test_method_define_validate_save--01-方法-验证.png | 无 | static/method.js 读数字框（同 g2-06）；保存时空名称回落到默认名 | — |
| g2-17 | 定义统计量 / 复现论文（旧结果） | AI 生成草稿后改“一句话说明” | AI 草稿标“旧结果”（H058） | 没有标旧 | test_method_ai_generate_and_upload--01-AI生成.png | 无 | static/method.js 的 methodAiOut 没登记到 ResultState | methodTextOut、methodUploadOut（H058 原文） |
| g2-18 | 定义统计量 / 复现论文（从文件定义） | 上传说明文件后看读取结果 | 有“发送了哪些部分”折叠区（清单 F0289） | 没有这个折叠区 | test_method_ai_generate_and_upload--02-从文件定义.png | 无 | static/method.js 上传结果渲染 | — |
| g2-19 | 定义统计量 / 复现论文（复现论文） | “最多发送的字数”填 100、1e9 后点预览；③ 论文表格格子填“abc” | 报错或按上下限截断并写明；格子标红 | 都不提示，照常预览；格子没有标出错 | test_method_repro_paper--02-复现-结果.png | 无 | static/repro.js 读数字框 / 表格格子不校验 | — |
| g2-21 | 定义统计量 / 复现论文（复现论文 ⑤） | 复现完成后“对照容差（%）”填 0、−5、abc，点“按新容差重新对照” | 报错（0.1–100），或说明按默认 5% 对照 | 不提示，框里悄悄变回 5，照常显示“完成” | test_method_repro_paper--02-复现-结果.png | 无 | static/repro.js:362/490/501 `reproNum(...) ?? 5`，非法值静默换成 5 | g2-06 同类 |
| g2-22 | 定义统计量 / 复现论文（按规则提取） | 勾“不用 AI，只用规则提取”，对一篇写着“zero-state ARL”、同时写“asymptotic (steady-state) limits”的论文按规则提取 | ARL 类型 = 零态（论文原文 “occurs at time 1 (zero-state ARL)”）；表格读出 9 个偏移和 500、106…2.9 | ARL 类型提取成“steady_state”；表格一格都没读出（页面写明“部分结果，请逐项核对”） | test_method_repro_paper--01-复现-表单.png | 无 | studio/repro.py:671 只要全文出现 “steady-state” 就判稳态（这里说的是控制限），优先于 “zero-state ARL”；表格解析没认出这种空格分隔的表 | — |
| g2-20 | 定义统计量 / 复现论文、神经网络结构、可解释性设计（英文界面） | English 下打开这几页 | 没有中文残留 | 定义统计量页：上传说明“上传 PDF、Word…”“选择文件”“公式 / 代码 / 报警方向”、AI 说明、公式写法提示等；神经网络、可解释性页：“一键导出本页全部图表和数据 / 含 PDF / 放大”、title；可解释性页本机插件提示“这台电脑上还没有带诊断功能的统计量…” | test_method_english_en_--01-英文-方法页.png，test_design_pages_english_en_--01/02/03-英文-*.png | 无 | i18n.js 缺词 | g2-10 同类 |

说明：
- 优化设计页的数字核对全部通过：各方法找到的 EWMA（λ, L）、CUSUM（k, h）代进自己写的马尔可夫链（Lucas & Saccucci 1990 / Brook & Evans 1972）重算 ARL₀、ARL₁ 与表里一致（1% / 1.5% 内）；X̄ 经济设计每行的每小时费用按 Lorenzen–Vance 公式自己算一致（0.2% 内），α、1−β、ARL₀ 一致；蒙特卡洛核对 |z| < 3。
- 神经网络 3 个模板的参数个数（428、1441、1282）按教科书公式自己算，与结构摘要一致；改窗口 / 变量个数 / 神经元个数后的参数个数也一致。
- 可解释性二次型分解、MYT 分解在报警点上的各项和 numpy（第一阶段均值、样本协方差 n−1）算的 T²、MYT 条件项一致（1% 内）。
- “预期 400”：服务端对非法输入按设计回 400 并给中文提示，脚本按“预期”处理并逐条核对界面上的提示文字，不算浏览器报错。
- 没测的项见 /mnt/project-files/spc-console/验收/页面结果-g2.md。
- 复现论文（模拟 AI 提取 Montgomery 表 9.11 的 EWMA λ = 0.1、L = 2.814）：复现的 9 个 ARL 与文献值一致（马尔可夫链精确值，6% 内），页面写“9 个格子里 9 个与论文一致”。

## 运行与提交

- 最后一次运行：运行编号 64（Actions run id 51583241662），提交 ab211ba（分支 claude/acceptance-g2），结果在 claude/e2e-results-acceptance-g2。
- 之后只提交了一处脚本口径修正（路线图“删除箭头”按箭头编号去重计数，F0370）和本文件，没有重跑；这一步在结果表里记为“没测”并写明原因。
- 统计（按功能清单行 + 历史问题条数）：通过 280、有问题 55、没测 47；明细和没测原因见 /mnt/project-files/spc-console/验收/页面结果-g2.md。
- 用例层面 16 个用例：通过 1 个，有问题 15 个（有问题的用例里多数步骤是通过的，见 验收行-g2.json）。
