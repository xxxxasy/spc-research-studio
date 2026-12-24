"""组 aitools2：
1. “带标签的数据”多图对比里用带时间窗口的网络（nn_custom 各模板、deep_autoencoder）按第一阶段重抽样校准时报错的回归测试，
   以及所有内置图种在 labeled 模式下都能跑通；
2. AI 只能“提出删除请求”，真正删除要用户在网页上点确认（见 DeleteRequest* 测试）。"""
import json
import unittest
from collections import OrderedDict

import numpy as np

from spc_lab.charts import REGISTRY, get_chart
from spc_lab.studio import compare, demo, nnarch
from spc_lab.studio.store import STORE


def _fast_params(key):
    c = REGISTRY[key]
    names = {q.name: q for q in c.PARAMS}
    out = {}
    if "epochs" in names:
        out["epochs"] = max(3, int(names["epochs"].lo or 1))
    if "n_trees" in names:
        out["n_trees"] = 20
    if "n_train" in names:
        out["n_train"] = 200
    return out


def _labeled_ds(p, seed=5, m=400, k=80):
    rng = np.random.default_rng(seed)
    X = rng.standard_normal((m + k, p))
    X[m:, 0] += 2.5
    lab = np.r_[np.zeros(m), np.ones(k)].astype(int)
    d = OrderedDict((f"x{i + 1}", X[:, i]) for i in range(p))
    d["y"] = lab
    return STORE.add(f"aitools2 标签 {p} 列", d, "simulated").id


class LabeledWindowedNets(unittest.TestCase):
    """以前：labeled + 重抽样校准时把留出的第一阶段行逐行单独送进网络，带时间窗口的网络输入形状不对 → 程序错误。"""

    @classmethod
    def setUpClass(cls):
        cls.ds1, cls.ds3 = _labeled_ds(1), _labeled_ds(3)

    @classmethod
    def tearDownClass(cls):
        STORE.clear()

    def req(self, ds, p, charts, calib="empirical"):
        return {"mode": "labeled", "dataset": ds, "columns": [f"x{i + 1}" for i in range(p)], "label": "y",
                "charts": charts, "target_arl0": 50, "calibration": calib, "n_cal": 200, "seed": 2}

    def test_nn_custom_every_template_empirical(self):
        for p, ds in ((1, self.ds1), (3, self.ds3)):
            for t in nnarch.TEMPLATES:
                with self.subTest(p=p, template=t):
                    ch = {"type": "library", "method": "nn_custom", "params": dict(_fast_params("nn_custom"), template=t)}
                    r = compare.compare_api(self.req(ds, p, [ch]))
                    x = r["results"][0]
                    self.assertTrue(np.isfinite(x["h"]))
                    self.assertEqual(x["n_segments"], 1)
                    lib = get_chart("nn_custom", ch["params"])
                    lib.fit(np.random.default_rng(0).standard_normal((60, p)))
                    # 时间窗口 > 1：重抽样块长至少是窗口的 2 倍
                    self.assertGreaterEqual(x["ml_score_block"], 2 * lib.score_memory)
                    self.assertEqual(x["ml_holdout_rows"] + x["ml_train_rows"], r["phase1"])

    def test_editor_arch_and_deep_autoencoder(self):
        arch = nnarch.canonical(json.dumps(nnarch.template_arch("cnn_ae")))
        charts = [{"type": "library", "method": "nn_custom", "params": {"arch": arch, "epochs": 3, "n_train": 200}},
                  {"type": "library", "method": "deep_autoencoder", "params": {"epochs": 5, "n_train": 200}}]
        for calib in ("empirical", "simulated"):
            r = compare.compare_api(self.req(self.ds3, 3, charts, calib))
            self.assertEqual(len(r["results"]), 2, calib)

    def test_http_route_ok(self):
        ch = {"type": "library", "method": "nn_custom", "params": {"epochs": 3, "n_train": 200}}
        code, txt = demo.dispatch("POST", "/api/compare", json.dumps(self.req(self.ds3, 3, [ch])))
        self.assertEqual(code, 200, txt[:300])

    def test_ai_tool_compare_charts_labeled_nn_custom(self):
        from spc_lab.studio import assistant as A
        ok, out = A.run_tool("compare_charts", self.req(self.ds3, 3, [
            {"type": "library", "method": "nn_custom", "params": {"template": "lstm_pred", "epochs": 3, "n_train": 200}}]))
        self.assertTrue(ok, out[:300])

    def test_series_scores_match_step(self):
        """series_scores（整段连续打分）与逐点 step 的异常分一致（不平滑时），开头不足一个窗口同样补 0。"""
        rng = np.random.default_rng(1)
        X = rng.standard_normal((120, 2))
        for key, params in (("nn_custom", {"template": "mlp_ae", "epochs": 3}),
                            ("nn_custom", {"template": "lstm_pred", "epochs": 3}),
                            ("deep_autoencoder", {"epochs": 5}), ("knn", {}), ("autoencoder", {"epochs": 50})):
            with self.subTest(key=key, **params):
                c = get_chart(key, params).fit(X[:80])
                np.testing.assert_allclose(c.series_scores(X), c.statistic(X), rtol=1e-6, atol=1e-7)

    def test_every_builtin_chart_labeled(self):
        """所有内置图种（单变量 / 多元 / 机器学习，nn_custom 各模板）在 labeled 模式下都能跑完。
        重抽样校准全部跑；正态模拟校准跑训练快的（慢的网络模板上面已单独测）。"""
        slow = {"nn_custom", "kernel_pca", "pca"}
        for p, ds in ((1, self.ds1), (3, self.ds3)):
            charts = [{"type": "shewhart"}, {"type": "ewma", "lambda": 0.2}, {"type": "cusum"}] if p == 1 else []
            for k, c in REGISTRY.items():
                if k.startswith("custom_") or getattr(c, "plugin", False):
                    continue
                if (c.family == "univariate" and p > 1) or (c.family == "multivariate" and p == 1):
                    continue
                if c.family == "ml" and p < c.min_dim:
                    continue
                charts.append({"type": "library", "method": k, "params": _fast_params(k)})
            for ch in charts:
                for calib in ("empirical", "simulated"):
                    if calib == "simulated" and ch.get("method") in slow:
                        continue
                    with self.subTest(p=p, chart=ch.get("method", ch["type"]), calib=calib):
                        r = compare.compare_api(self.req(ds, p, [ch], calib))
                        self.assertTrue(np.isfinite(r["results"][0]["h"]))


if __name__ == "__main__":
    unittest.main()
