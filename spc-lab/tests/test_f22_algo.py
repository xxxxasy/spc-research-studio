"""2026-12-22 核心算法复核（findings.md）的回归测试：S1、M1–M6 与轻微问题。数字来自复核报告。"""
import math
import os
import unittest

import numpy as np

os.environ.setdefault("OMP_NUM_THREADS", "1")


class TestS1PCAEstimatedComponents(unittest.TestCase):
    """S1：估计参数模式下 PCA 的保留主成分数要与校准控制限时一致。"""

    def test_equicorrelated_default_pca_aarl0_near_target(self):
        from spc_lab.engine import estimated as E
        from spc_lab.engine.charts import ChartSpec
        from spc_lab.engine.process import ProcessSpec
        proc = ProcessSpec(dim=4, corr=0.5)                     # 等相关：真实 Σ 有三重特征值，a = 1
        st = E.parse_settings({"m": 400, "n": 1, "sigma_est": "sd", "limits": "known"}, 4)
        r = E.evaluate(proc, [ChartSpec("library", method="pca", params={"stat": "spe", "use_corr": True})],
                       [0.0], 200.0, st, seed=7, precision="fast")
        res = r["results"][0]
        # 修复前：每份 Σ̂ 自动选 a = 3，AARL₀ = 2288（截尾 11%）
        self.assertLess(abs(res["ic"]["aarl"] - 200.0) / 200.0, 0.10, res["ic"]["aarl"])
        self.assertTrue(any("a = 1" in s for s in res["notes"]), res["notes"])
