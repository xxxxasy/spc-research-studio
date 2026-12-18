"""统计线（用户自己的研究代码）在控制台里的落脚点。

gauss.py、hypotheses.py、library.py、charts/bayes_struct.py 是用户原样提供的文件（2026-12-18），
不改算法、不改写法，只是放进这个包里，让 bayes_struct.py 里的相对导入
（from ..base / ..gauss / ..hypotheses）照常工作。

base.py 不是原文件：原版 base.py 还没拿到，这里按 bayes_struct.py 的用法写了一个最小替身
（ControlChart、Diagnosis、register）。控制台用的适配类在 spc_lab/charts/statline_chart.py。
library.py（冷启动在线故障库）依赖 scipy，只有用到时才导入。
"""
