"""g2-22：按规则提取时，零态 / 稳态 ARL 只看和 ARL 写在一起的说法；“steady-state limits”说的是控制限。"""
import unittest

from spc_lab.studio import repro, repro_api

PAPER = """Exponentially weighted moving average control schemes: a replication study

Abstract
We study the EWMA control chart for monitoring the process mean of independent normal observations. The smoothing constant is lambda = 0.1 and the control limit width is L = 2.814, which gives an in-control ARL of about 500.

2 Method
The EWMA statistic is z_t = lambda x_t + (1 - lambda) z_{t-1}, with z_0 = mu_0. We use the asymptotic (steady-state) limits.

3 Simulation study
The process is i.i.d. N(0, 1). A mean shift of delta standard deviations occurs at time 1 (zero-state ARL). Each ARL is estimated from 10000 replications.

Table 1. ARL of the EWMA chart with lambda = 0.1, L = 2.814
shift  0     0.25   0.5   0.75  1.0   1.5   2.0   2.5   3.0
EWMA   500   106    31.3  15.9  10.3  6.1   4.4   3.4   2.9

4 Conclusion
The EWMA chart detects small shifts quickly.
"""


class ArlMeasure(unittest.TestCase):
    def test_paper_from_acceptance(self):
        pages = repro_api.extract_text_api({"text": PAPER})["pages"]
        e = repro_api.extract_api({"pages": pages, "mode": "rules"})["extraction"]
        self.assertEqual(e["simulation"]["arl_measure"], "zero_state")
        self.assertEqual(e["simulation"]["replications"], 10000)
        tb = e["reported_tables"][0]
        self.assertEqual(tb["deltas"], [0.0, 0.25, 0.5, 0.75, 1.0, 1.5, 2.0, 2.5, 3.0])
        self.assertEqual([v[0] for v in tb["values"]], [500, 106, 31.3, 15.9, 10.3, 6.1, 4.4, 3.4, 2.9])

    def test_phrases(self):
        f = repro.arl_measure_rules
        self.assertEqual(f("The steady-state ARL is computed with tau = 50."), "steady_state")
        self.assertEqual(f("ARL values in the steady state are given."), "steady_state")
        self.assertEqual(f("zero-state average run length"), "zero_state")
        self.assertEqual(f("We use steady-state control limits."), "unknown")
        self.assertEqual(f("We report zero-state and steady-state ARLs."), "unknown")
        self.assertEqual(f("Results are steady-state."), "steady_state")
        self.assertEqual(f("no mention"), "unknown")


if __name__ == "__main__":
    unittest.main()
