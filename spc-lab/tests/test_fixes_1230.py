"""2026-12-30 把各页接到 AI 操作页面时测出来的软件问题：修复后的回归测试（后端部分；页面上的部分见
tests_e2e/test_drive_fixes.py）。"""
import os
import unittest

import numpy as np

os.environ.setdefault("OMP_NUM_THREADS", "1")


class TestForecastInterpretationAllPanels(unittest.TestCase):
    """预测页的规则解读：残差控制图的报警要算上所有面板（单值图和移动极差图）。"""

    def test_mr_panel_alarms_counted(self):
        from spc_lab.studio import analysis, samples
        from spc_lab.studio.store import STORE
        samples._monthly()
        ds = [d for d in STORE.list() if "月度" in d["name"]][0]
        r = analysis.forecast({"dataset": ds["id"], "column": "output", "model": "holt_winters", "seasonal": "add", "period": 12})
        panels = r["residual_chart"]["panels"]
        total = sum(int(p.get("n_flagged") or 0) for p in panels)
        self.assertGreater(total, 0)
        texts = " ".join(str(c) for c in r["interpretation"]["zh"].get("checks", []))
        self.assertIn(f"残差控制图有 {total} 个报警点", texts)
        self.assertNotIn("残差控制图没有报警", texts)
        if any(int(p.get("n_flagged") or 0) for p in panels[1:]):
            self.assertIn("移动极差图", texts)

    def test_holt_winters_without_period_runs_without_season(self):
        """页面默认“加法季节”、周期空着时页面不再带着加法季节发请求（输入框旁写着空着就不加季节项）；
        后端收到 seasonal=none 照常算。带着加法季节却没有周期仍然报错。"""
        from spc_lab.studio import analysis
        from spc_lab.studio.api import InputError
        from spc_lab.studio.store import STORE
        rng = np.random.default_rng(2)
        ds = STORE.add("fix1230_fc", {"y": np.cumsum(rng.normal(0, 1, 80)) + 50}, "test")
        r = analysis.forecast({"dataset": ds.id, "column": "y", "model": "holt_winters", "seasonal": "none"})
        self.assertTrue(r["forecast"]["mean"])
        with self.assertRaises(InputError):
            analysis.forecast({"dataset": ds.id, "column": "y", "model": "holt_winters", "seasonal": "add"})


class TestMlArl0SpreadCensored(unittest.TestCase):
    """机器学习监控：外层自助的 ARL₀ 分位数不再出现 10¹⁷ 这种核密度外推出来的数字，截在 H 步并写成“≥ H”。"""

    def test_far_tail_is_censored(self):
        from spc_lab.charts.ml_calib import arl0_spread
        rng = np.random.default_rng(4)
        s = rng.normal(0, 1, 300)
        h = float(np.max(s)) + 0.2          # h 在样本最大值上方：没抽到最大值的重抽里 1/pe 会大到离谱
        sp = arl0_spread(s, 1.0, 0.0, h, 200.0, seed=3)
        H = sp["censored_at"]
        self.assertEqual(H, 1600)
        self.assertLessEqual(sp["q90"], H)
        self.assertLess(sp["q10"], H)

    def test_note_writes_censored_as_at_least(self):
        from spc_lab.studio import ml_api, samples
        from spc_lab.studio.store import STORE
        samples._labeled_mv()
        ds = [d for d in STORE.list() if "三变量" in d["name"]][0]
        r = ml_api.ml_monitor({"dataset": ds["id"], "columns": ["temperature", "pressure"], "method": "knn"})
        sp = r["arl0_spread"]
        self.assertLessEqual(sp["q90"], sp["censored_at"])
        if sp["q90"] >= sp["censored_at"]:
            self.assertTrue(any(f"≥ {sp['censored_at']}" in n for n in r["notes"]), r["notes"])


class TestSubgroupSizeAtLeastTwo(unittest.TestCase):
    """过程能力、六合图、合理子组检验：子组大小 1 不再把整列当成一个子组（组内 σ 算成整体 σ）。"""

    @classmethod
    def setUpClass(cls):
        from spc_lab.studio.store import STORE
        rng = np.random.default_rng(6)
        cls.ds = STORE.add("fix1230_cap", {"x": rng.normal(10, 1, 100)}, "test")

    def test_size_one_refused(self):
        from spc_lab.studio import analysis, quality_api
        from spc_lab.studio.api import InputError
        base = {"dataset": self.ds.id, "column": "x", "lsl": 6, "usl": 14, "subgroup": {"size": 1}}
        for fn in (analysis.capability, quality_api.sixpack, quality_api.rational):
            with self.subTest(fn=fn.__name__), self.assertRaises(InputError) as c:
                fn(dict(base))
            self.assertIn("单值", str(c.exception))

    def test_size_two_still_works(self):
        from spc_lab.studio import analysis
        r = analysis.capability({"dataset": self.ds.id, "column": "x", "lsl": 6, "usl": 14, "subgroup": {"size": 2}})
        self.assertIsNotNone(r)


if __name__ == "__main__":
    unittest.main()
