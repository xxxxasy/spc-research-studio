"""SPC 监控用神经网络（纯 numpy，本项目引擎），由 SPC 科研控制台的“神经网络结构”编辑器生成。

在 spc-lab 目录下运行：python 本文件.py。同一随机种子得到完全相同的网络和统计量。
fit() 用第一阶段在控数据训练（自动标准化），monitor() 在第二阶段数据上计算统计量并报警。
"""
import json

import numpy as np

from spc_lab.charts import get_chart
from spc_lab.engine.calibrate import calibrate
from spc_lab.engine.charts import ChartSpec
from spc_lab.engine.process import ProcessSpec

ARCH = json.loads(r'''{
 "version": 1,
 "task": "autoencoder",
 "window": 8,
 "layers": [
  {
   "id": "L1",
   "type": "flatten"
  },
  {
   "id": "L2",
   "type": "dense",
   "units": 16
  },
  {
   "id": "L3",
   "type": "activation",
   "fn": "tanh"
  },
  {
   "id": "L4",
   "type": "dense",
   "units": 4
  },
  {
   "id": "L5",
   "type": "activation",
   "fn": "tanh"
  },
  {
   "id": "L6",
   "type": "dense",
   "units": 16
  },
  {
   "id": "L7",
   "type": "activation",
   "fn": "tanh"
  }
 ],
 "residuals": []
}''')
TRAIN = {"epochs": 20, "lr": 0.003, "batch": 64, "patience": 5, "weight_decay": 0.0001, "n_train": 400, "smooth": 1, "seed": 3}
H = 3.89341   # 控制台里按目标 ARL0 校准得到的控制限


def make_chart():
    return get_chart("nn_custom", arch=json.dumps(ARCH), **TRAIN)


def calibrate_on_simulated(target_arl0=370.0, dim=1, seed=1, n_runs=1000):
    """在模拟的在控过程（独立标准正态）上训练并校准控制限，与控制台“模拟”数据源相同。"""
    spec = ChartSpec(type="library", method="nn_custom", params=dict(TRAIN, arch=json.dumps(ARCH)))
    proc = ProcessSpec(dim=dim) if dim > 1 else ProcessSpec()
    return calibrate(proc, spec, target_arl0, tolerance=max(1.0, 0.02 * target_arl0), seed=seed,
                     n_runs=n_runs, max_runs=2 * n_runs)


if __name__ == "__main__":
    rng = np.random.default_rng(1)
    p = 1
    phase1 = rng.standard_normal((600, p))
    phase2 = rng.standard_normal((200, p))
    phase2[100:] += 2.0                 # 第 101 个点起均值偏移 2σ
    chart = make_chart().fit(phase1)
    h = H if H else calibrate_on_simulated(dim=p)['h']
    res = chart.monitor(phase2, h)
    print('控制限 h =', round(h, 4), '；首次报警：', res['first_alarm'])
