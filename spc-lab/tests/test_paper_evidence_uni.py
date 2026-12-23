"""论文证据（单变量控制图）核对中发现并修复的问题的回归测试。参照值来自 R spc 0.6.7 与已发表的表，
脚本与结果在 /mnt/project-files/spc-console/论文证据/算法核对/uni/。"""
import os
import unittest

import numpy as np

os.environ.setdefault("OMP_NUM_THREADS", "1")


class TestCusumFIRArl(unittest.TestCase):
    """两侧 CUSUM 带 FIR 起点 h/2 的 ARL（控制图页显示的 ARL₀）。
    修复前：1/L⁺(s) + 1/L⁻(s) 合成，k = 0.5、h = 4 时给出 158.1（+6.3%）。
    参照：R spc xcusum.arl(0.5, 4, mu, hs = 2, sided = "two") = 148.70 / 62.70 / 20.06（μ = 0 / 0.25 / 0.5），
    Lucas & Crosier (1982) 表 1：149 / 62.7 / 20.1，控制台自己的蒙特卡洛 10⁶ 次 148.5 ± 0.16。"""

    def test_fir_half_h_matches_spc(self):
        from spc_lab.stats import control_ext as CX
        for mu, ref in ((0.0, 148.69565), (0.25, 62.69824), (0.5, 20.06396), (1.0, 5.28695)):
            v = CX.cusum_arl_markov(0.5, 4.0, 0.5, mu)
            self.assertLess(abs(v - ref) / ref, 0.003, (mu, v, ref))

    def test_no_fir_unchanged(self):
        from spc_lab.stats import control_ext as CX
        self.assertAlmostEqual(CX.cusum_arl_markov(0.5, 4.0), 167.6729, delta=0.01)
        self.assertAlmostEqual(CX.cusum_arl_markov(0.5, 4.0, 0.0, 1.0), 8.3817, delta=0.01)

    def test_chart_page_reports_corrected_value(self):
        from spc_lab.stats import control_ext as CX
        x = np.random.default_rng(1).normal(0, 1, 50)
        e = CX.cusum_chart(x, k=0.5, h=4, fir=0.5, mu=0, sigma=1)["estimates"]
        self.assertLess(abs(e["arl0"] - 148.70) / 148.70, 0.003, e["arl0"])


if __name__ == "__main__":
    unittest.main()
