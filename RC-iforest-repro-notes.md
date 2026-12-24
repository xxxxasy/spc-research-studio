# RC-iforest-repro 笔记（机器学习图跨平台一致性）

详细结果见 /mnt/project-files/spc-console/验收/跨平台一致性.md。

| 编号 / 问题 | 改了什么（文件:函数） | 怎么验证的 |
|---|---|---|
| 孤立森林换计算机后结果不同（33 次试验故障前误报 46 → 52） | spc_lab/studio/compare.py:labeled（PCA、机器学习图输入直接标准化，不再白化再还原） | 模拟另一台计算机的线性代数库（solve/cholesky/cov 结果 ±2 ulp）前后结果逐位相同；GitHub 4 平台 SKAB 33 次试验逐项相同 |
| 树模型把只差末位的相同取值分开 | charts/ml.py:MLChart.fit、IsolationForestChart.path_lengths；charts/ml_extra.py:RandomForestContrastChart（四舍五入到 1e-9） | test_tree_charts_put_equal_values_on_same_side |
| Adam 训练放大矩阵乘、tanh 末位差别（自编码器控制限各机器差 0.1～0.3%） | 新 spc_lab/detmath.py；charts/ml.py:AutoencoderChart；charts/interpretable.py；charts/ml_extra.py:MLP、adam_fit；studio/nnarch.py 各层与 adam_train；charts/nn.py:round_inputs | test_networks_identical_when_inputs_differ_in_last_digit；黄金值在 8 个 CI 作业上比较 |
| CI 没有 Intel Mac | .github/workflows/tests.yml 加 macos-15-intel，单线程线性代数库，超时 60 分钟；新 ml-repro.yml | 运行 51657683650、51660293304、51657684167 |

| Intel Mac 上原有测试“同机训练两次 SVDD 逐位相同”失败（差 1 ulp，单线程也如此） | tests/test_chart_library_ml.py:test_deterministic_and_seed_matters 改为相对误差 1e-12（别组的测试文件，最小改动） | 运行 51669172800 的 Intel Mac 作业 |

没修：
- 打分仍用各平台矩阵乘（末位最多约 1e-14，测试里报警不受影响）。
- nnarch.adam_train 的 120 秒时间上限会让很慢的计算机提前停。
- 带标签对比里机器学习图先在模拟过程上白训练一次（只浪费时间）。

全量单元测试（本容器，单线程，unittest）：2274 项，OK（skipped=16）。
