"""故障定位比较（首位 / 前三位、网络变量贡献）和多个根因（因果数据设计、因果模型当过程）。

关键数字用独立的写法核对：条件排序用“只让第 j 个变量偏移时马氏距离减少多少”的最小二乘重算，
网络变量贡献用网络的前向输出按定义逐个时刻重算（窗口、残差、标准化、EWMA 都在测试里自己写），
多根因的 ARL₁ 用非中心 χ² 的级数（与被测代码无关）。
"""
import json
import math
import unittest
from collections import OrderedDict
from pathlib import Path

import numpy as np

from spc_lab.engine import causal
from spc_lab.studio import api, causal_api, compare, locrank
from spc_lab.studio.api import InputError
from spc_lab.studio.store import STORE

from test_feat1 import CHAIN, T2, chi2_ppf, ncx2_sf

STATIC = Path(api.__file__).resolve().parent / "static"
MEWMA = {"type": "library", "method": "mewma"}
SMALL_AE = {"task": "autoencoder", "window": 3, "layers": [
    {"id": "L1", "type": "flatten"}, {"id": "L2", "type": "dense", "units": 6}, {"id": "L3", "type": "activation", "fn": "tanh"}],
    "residuals": []}
SMALL_PRED = {"task": "predictor", "window": 3, "layers": [
    {"id": "L1", "type": "flatten"}, {"id": "L2", "type": "dense", "units": 8}, {"id": "L3", "type": "activation", "fn": "tanh"}],
    "residuals": []}


def nn_chart(arch, **extra):
    return {"type": "library", "method": "nn_custom", "params": {"arch": json.dumps(arch), "epochs": 25, **extra}}


def _ewma(X, lam=0.2, z0=None):
    """独立的 EWMA：X (T, p) → 每个时刻的平滑值 (T, p)。"""
    z = np.zeros(X.shape[1]) if z0 is None else np.array(z0, float)
    out = np.empty_like(X)
    for t in range(X.shape[0]):
        z = lam * X[t] + (1 - lam) * z
        out[t] = z
    return out


class RankBasicsTests(unittest.TestCase):
    def test_top_k_and_rank(self):
        s = np.array([0.2, 3.0, 1.0, 2.0])
        self.assertEqual(locrank.top_k(s), [1, 3, 2])
        self.assertEqual(locrank.best_rank(s, [2]), 3)
        self.assertEqual(locrank.best_rank(s, [0, 3]), 2)      # 几个根因取名次最前的
        t = locrank.Tally(4)
        t.add(s, [1]); t.add(s, [2]); t.add(s, [0]); t.add(s, None); t.add(s, [])
        o = t.out()
        self.assertEqual((o["n"], o["checked"]), (5, 4))
        self.assertAlmostEqual(o["top1"], 1 / 4)
        self.assertAlmostEqual(o["top3"], 2 / 4)
        self.assertEqual(o["picked"], [0, 5, 0, 0])
        self.assertEqual(o["picked_top3"], [0, 5, 5, 5])

    def test_parse_method(self):
        self.assertEqual(locrank.parse_method(None, 3), "conditional")
        self.assertEqual(locrank.parse_method("network:2", 3), "net:1")
        for bad in ("network:9", "nn", "network:x"):
            with self.assertRaises(ValueError):
                locrank.parse_method(bad, 3)
        with self.assertRaises(ValueError):
            locrank.resolve_method("network", ["conditional", "marginal"])

    def test_conditional_and_marginal_scores_match_independent_formulas(self):
        rng = np.random.default_rng(3)
        p = 5
        A = rng.normal(size=(p, p))
        S = A @ A.T + p * np.eye(p)
        Si = np.linalg.inv(S)
        L = np.linalg.cholesky(S)
        for _ in range(20):
            z = rng.normal(size=p) * 2
            sc = locrank.base_scores(z[None], Si)
            # 只让第 j 个变量偏移：马氏距离减少的量 = r_j²（白化后把 z 投影到 L⁻¹e_j 上）
            zt = np.linalg.solve(L, z)
            red = []
            for j in range(p):
                e = np.linalg.solve(L, np.eye(p)[j])
                a = float(e @ zt / (e @ e))
                red.append(float(zt @ zt - (zt - a * e) @ (zt - a * e)))
            np.testing.assert_allclose(sc["conditional"][0] ** 2, red, rtol=1e-9)
            np.testing.assert_allclose(sc["marginal"][0], np.abs(z) / np.sqrt(np.diag(S)), rtol=1e-12)

    def test_rank_paths_matches_localize_and_own_ewma(self):
        rng = np.random.default_rng(11)
        p, T, n = 4, 60, 30
        S = 0.5 * np.eye(p) + 0.5
        Si = np.linalg.inv(S)
        X = rng.multivariate_normal(np.zeros(p), S, size=(T, n))
        X[20:, :, 2] += 1.5
        events = [(0, k, 20 + k, [2]) for k in range(n)] + [(1, k, 25, [2]) for k in range(0, n, 3)]
        rk = locrank.rank_paths(X, events, Si, {}, 2)
        for q, (c, k, t, _) in enumerate(events):
            for m in ("conditional", "marginal"):
                self.assertEqual(rk["tops"][q][m][0], compare.localize(X[:, k, :], t, Si, m))
            z = _ewma(X[:, k, :])[t - 1]
            own = np.abs(Si @ z) / np.sqrt(np.diag(Si))
            self.assertEqual(rk["tops"][q]["conditional"], [int(j) for j in np.argsort(-own)[:3]])
        o = rk["tallies"][0]["conditional"].out()
        self.assertEqual(o["n"], n)
        self.assertGreaterEqual(o["top3"], o["top1"])


class NetContributionTests(unittest.TestCase):
    """网络变量贡献的独立重算：网络前向输出 → 残差 → 按变量拆开 → EWMA → 排序。"""

    @classmethod
    def setUpClass(cls):
        from spc_lab.charts import get_chart
        rng = np.random.default_rng(5)
        p = 3
        cls.S = np.array([[1, .6, .3], [.6, 1, .5], [.3, .5, 1.]])
        X1 = rng.multivariate_normal(np.zeros(p), cls.S, size=400)
        cls.libs = {}
        for name, arch in (("ae", SMALL_AE), ("pred", SMALL_PRED)):
            ch = get_chart("nn_custom", arch=json.dumps(arch), epochs=25)
            ch.fit(X1)
            cls.libs[name] = ch
        Y = rng.multivariate_normal(np.zeros(p), cls.S, size=(80, 4))
        Y[30:, :, 1] += 2.5
        cls.Y = Y

    def own_contrib(self, lib, x):
        """一条序列 (T, p) → 每个时刻按变量拆开的统计量，照 NNMonitor 的定义在测试里重写。"""
        mon = lib.nnmon
        U = (x - lib.mu) / lib.sd
        w, p = mon.window, x.shape[1]
        pad = np.vstack([np.zeros((lib.buf_len - 1, p)), U])
        out = []
        for t in range(x.shape[0]):
            B = pad[t:t + lib.buf_len][None]
            if mon.task == "autoencoder":
                R = mon.net.predict(B)[0] - B[0]                    # (w, p)
                out.append((R * R / mon.v).sum(axis=0) / (w * p))
            else:
                R = mon.net.predict(B[:, :-1])[0] - B[0, -1]        # (p,)
                out.append(R * R / mon.v / p)
        return np.array(out)

    def test_contributions_add_up_and_rank_matches_independent(self):
        for name, lib in self.libs.items():
            nc = locrank.NetContrib(lib)
            self.assertAlmostEqual(float(nc.c0.sum()), float(lib.z0), places=9)
            self.assertAlmostEqual(float(nc.c0[0]), 1 / 3, places=6)     # 自建网络：在控平均份额 1/p
            for k in range(self.Y.shape[1]):
                x = self.Y[:, k, :]
                C = self.own_contrib(lib, x)
                np.testing.assert_allclose(C.sum(axis=1), lib.series_scores(x), rtol=1e-9, atol=1e-12)
            events = [(0, k, t, [1]) for k in range(self.Y.shape[1]) for t in (10, 31, 35, 60)]
            # 同一时刻同一条路径只能有一个报警：按时刻拆开跑
            for t in (10, 31, 35, 60):
                ev = [e for e in events if e[2] == t]
                rk = locrank.rank_paths(self.Y, ev, np.linalg.inv(self.S), {"net:0": locrank.NetContrib(lib)}, 1)
                for q, (_, k, tt, _) in enumerate(ev):
                    g = _ewma(self.own_contrib(lib, self.Y[:, k, :]), 0.2, nc.c0)[tt - 1]
                    want = [int(j) for j in np.argsort(-g, kind="stable")[:3]]
                    self.assertEqual(rk["tops"][q]["net:0"], want, (name, k, tt))

    def test_unsupported_charts(self):
        from spc_lab.charts import get_chart
        ch = get_chart("knn")
        ch.fit(np.random.default_rng(1).normal(size=(100, 3)))
        self.assertFalse(locrank.net_supported(ch))
        with self.assertRaises(ValueError):
            locrank.NetContrib(ch)

    def test_other_network_charts_split_exactly(self):
        from spc_lab.charts import get_chart
        X1 = np.random.default_rng(2).multivariate_normal(np.zeros(3), self.S, size=300)
        x = self.Y[:, 0, :]
        for key, prm in (("sparse_ae", {"epochs": 100}), ("attn_pred", {"epochs": 100}), ("autoencoder", {"epochs": 100}),
                         ("deep_autoencoder", {"epochs": 20, "window": 2})):
            ch = get_chart(key, **prm)
            ch.fit(X1)
            nc = locrank.NetContrib(ch)
            nc.start(1)
            C = np.vstack([nc.step(x[t:t + 1]) for t in range(x.shape[0])])
            np.testing.assert_allclose(C.sum(axis=1), ch.series_scores(x), rtol=1e-8, atol=1e-10, err_msg=key)


class SimulationLocalizationTests(unittest.TestCase):
    BASE = {"mode": "simulation", "process": {"dim": 3, "corr": 0.5, "shift_dir": "first"}, "target_arl0": 100, "seed": 4,
            "n_cal": 300, "n_val": 300, "n_oc": 200, "n_loc": 40}

    def test_all_methods_same_alarms_with_network(self):
        r = compare.compare_api({**self.BASE, "charts": [MEWMA, nn_chart(SMALL_AE)],
                                 "fault": {"type": "mean_shift", "deltas": [2.0], "tau": 20}})
        loc = r["localization"]
        keys = [m["key"] for m in loc["methods"]]
        self.assertEqual(keys, ["conditional", "marginal", "net:1"])
        self.assertIn("网络变量贡献", loc["methods"][2]["label"])
        for c in loc["by_delta"][0]["charts"]:
            self.assertEqual(sum(c["picked"]), c["alarmed"])
            self.assertEqual(sum(c["picked_top3"]), 3 * c["alarmed"])
            for m in keys:
                v = c["by_method"][m]
                self.assertEqual(v["n"], c["alarmed"])            # 每种方法用同一批报警
                self.assertGreaterEqual(v["top3"], v["top1"])
            self.assertEqual(c["accuracy"], c["by_method"]["conditional"]["top1"])
            self.assertGreater(c["by_method"]["conditional"]["top1"], 0.5)
            self.assertLessEqual(c["alarmed"] + c["false_alarm_before_tau"], 40)
        txt = " ".join(r["interpretation"]["zh"]["findings"])
        self.assertIn("首位 / 前三位正确率", txt)

    def test_network_as_main_method(self):
        r = compare.compare_api({**self.BASE, "charts": [MEWMA, nn_chart(SMALL_AE)], "loc_method": "network",
                                 "fault": {"type": "mean_shift", "deltas": [2.0]}})
        loc = r["localization"]
        self.assertEqual(loc["method"], "net:1")
        c = loc["by_delta"][0]["charts"][0]
        self.assertEqual(c["accuracy"], c["by_method"]["net:1"]["top1"])
        self.assertIn("网络变量贡献", " ".join(x[1] for x in r["interpretation"]["zh"]["checks"]))
        with self.assertRaises(InputError) as e:
            compare.compare_api({**self.BASE, "charts": [MEWMA], "loc_method": "network",
                                 "fault": {"type": "mean_shift", "deltas": [2.0]}})
        self.assertIn("神经网络", str(e.exception))
        with self.assertRaises(InputError):
            compare.compare_api({**self.BASE, "charts": [MEWMA], "loc_method": "nope", "fault": {"type": "mean_shift", "deltas": [2.0]}})


class LabeledLocalizationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        rng = np.random.default_rng(8)
        n = 1500
        X = rng.normal(size=(n, 3))
        lab = np.zeros(n)
        cause = [""] * n
        for a, js in ((600, [0]), (800, [1, 2]), (1000, [2]), (1200, [0, 1])):
            for j in js:
                X[a:a + 60, j] += 2.5
            lab[a:a + 60] = 1
            for i in range(a, a + 60):
                cause[i] = ",".join(f"x{j + 1}" for j in js)
        cls.ds = STORE.add("定位-多根因", OrderedDict(x1=X[:, 0], x2=X[:, 1], x3=X[:, 2], y=lab, cause=cause), "simulated").id

    @classmethod
    def tearDownClass(cls):
        STORE.remove(cls.ds)

    def test_cause_set(self):
        cols = ["x1", "x2", "x3"]
        self.assertEqual(compare.cause_set("x2, x1", cols), [0, 1])
        self.assertEqual(compare.cause_set("x3、x9", cols), [2])
        self.assertEqual(compare.cause_set("x9", cols), [])
        self.assertIsNone(compare.cause_set("", cols))
        self.assertIsNone(compare.cause_set(None, cols))

    def test_top3_and_methods_on_labeled_data(self):
        r = compare.compare_api({"mode": "labeled", "dataset": self.ds, "columns": ["x1", "x2", "x3"], "label": "y",
                                 "cause_column": "cause", "charts": [MEWMA, nn_chart(SMALL_PRED)], "target_arl0": 200, "n_cal": 400})
        self.assertEqual([m["key"] for m in r["loc_methods"]["methods"]], ["conditional", "marginal", "net:1"])
        x = r["results"][0]
        loc = x["localization"]
        self.assertEqual(loc["checked"], x["segments_detected"])
        self.assertGreaterEqual(loc["top3"], loc["accuracy"])
        self.assertEqual(loc["top3"], 1.0)                     # 3 个变量：前三名就是全部
        for s in x["segments"]:
            if s["detected"]:
                self.assertEqual(len(s["loc_top3"]), 3)
                self.assertEqual(sorted(s["loc_top3"]), ["x1", "x2", "x3"])
                self.assertEqual(set(s["loc_by_method"]), {"conditional", "marginal", "net:1"})
                self.assertIn(s["loc_truth"], ("x1", "x2,x3", "x3", "x1,x2"))
        # 首位：独立按“第一名在故障变量列里”数一遍
        right = sum(s["loc_top3"][0] in s["loc_truth"].split(",") for s in x["segments"] if s["detected"])
        self.assertAlmostEqual(loc["accuracy"], right / loc["checked"])
        self.assertGreaterEqual(loc["accuracy"], 0.75)


class CausalMultiRootTests(unittest.TestCase):
    BASE = {"mode": "simulation", "causal": {"text": CHAIN}, "charts": [T2, MEWMA], "target_arl0": 200,
            "n_cal": 2000, "n_val": 1000, "n_oc": 2000, "n_loc": 60, "seed": 7}

    def test_two_roots_noncentrality_and_localization(self):
        r = compare.compare_api({**self.BASE, "fault": {"type": "mean_shift", "root": ["x1", "x3"], "deltas": [1.0, 1.5]}})
        self.assertEqual(r["causal"]["roots"], ["x1", "x3"])
        self.assertEqual(r["config"]["fault"]["root"], ["x1", "x3"])
        t2 = r["results"][0]
        self.assertLess(abs(t2["h"] - chi2_ppf(1 - 1 / 200, 3)), 0.5)
        # 过程故障同时加在 x1、x3 的方程里：两个创新各多 δ，λ = 2δ²
        for o in t2["oc"]:
            want = 1 / ncx2_sf(t2["h"], 3, 2 * o["delta"] ** 2)
            self.assertLess(abs(o["arl"] - want), 4 * o["mcse"] + 0.02 * want, (o["delta"], o["arl"], want))
        loc = r["localization"]
        self.assertEqual(loc["true_names"], ["x1", "x3"])
        c = loc["by_delta"][1]["charts"][1]
        self.assertGreater(c["by_method"]["conditional"]["top1"], 0.6)
        chk = r["interpretation"]["zh"]["checks"][0][1]
        self.assertIn("同时加在 x1、x3 上", chk)
        self.assertIn("中的任何一个算对", " ".join(x[1] for x in r["interpretation"]["zh"]["checks"]))

    def test_root_list_errors(self):
        with self.assertRaises(InputError):
            compare.compare_api({**self.BASE, "fault": {"type": "mean_shift", "root": ["x1", "x9"], "deltas": [1]}})
        with self.assertRaises(InputError):
            compare.compare_api({**self.BASE, "fault": {"type": "mean_shift", "root": [], "deltas": [1]}})

    def test_network_contribution_in_causal_process(self):
        r = compare.compare_api({**self.BASE, "charts": [MEWMA, nn_chart(SMALL_AE)], "n_cal": 300, "n_val": 300, "n_oc": 200,
                                 "n_loc": 30, "fault": {"type": "mean_shift", "root": "x2", "tau": 30, "deltas": [2.0]}})
        loc = r["localization"]
        self.assertIn("net:1", [m["key"] for m in loc["methods"]])
        c = loc["by_delta"][0]["charts"][0]
        self.assertEqual(c["by_method"]["net:1"]["n"], c["alarmed"])
        self.assertLessEqual(c["alarmed"] + c["false_alarm_before_tau"], 30)


class CausalMultiFaultLabelTests(unittest.TestCase):
    def test_labels_with_several_faults(self):
        m = causal.parse_text(CHAIN)
        faults = [{"root": "x3", "type": "mean_shift", "delta": 3, "tau": 50, "mode": "sensor"},
                  {"root": "x1", "type": "mean_shift", "delta": 2, "tau": 100}]
        r = causal.simulate(m, 200, 3, 0, faults)
        rc, fc, af = r["columns"]["root_cause"], r["columns"]["fault"], r["columns"]["affected"]
        for i in range(200):
            t = i + 1
            want = ",".join(v for v, tau in (("x1", 100), ("x3", 50)) if t >= tau)
            self.assertEqual(rc[i], want, t)
            self.assertEqual(fc[i], 1.0 if t >= 50 else 0.0)
        self.assertEqual(af[60], "x3")
        self.assertEqual(af[120], "x1,x2,x3")                 # 过程故障沿 x1 → x2 → x3 传播
        self.assertEqual(r["onset"], {"x3": 50, "x1": 100, "x2": 100})

    def test_dataset_from_api_with_fault_list(self):
        r = causal_api.causal_simulate({"text": CHAIN, "n": 300, "seed": 2, "name": "多故障标签",
                                        "fault": [{"root": "x1", "type": "mean_shift", "delta": 2, "tau": 100},
                                                  {"root": "x3", "type": "variance_scale", "delta": 3, "tau": 200, "mode": "sensor"}]})
        try:
            self.assertEqual(r["labels"]["roots"], ["x1", "x3"])
            self.assertEqual(r["labels"]["tau"], 100)
            ds = STORE.get(r["dataset"]["id"])
            rc = ds.text("root_cause")
            self.assertEqual((rc[98], rc[99], rc[199]), ("", "x1", "x1,x3"))
            self.assertEqual(len(ds.meta["fault"]), 2)
            # 这份数据进带标签对比：故障变量列 root_cause 里的“x1,x3”按两个根因核对
            out = compare.compare_api({"mode": "labeled", "dataset": ds.id, "columns": ["x1", "x2", "x3"], "label": "fault",
                                       "cause_column": "root_cause", "charts": [MEWMA], "target_arl0": 200, "n_cal": 400})
            self.assertIsNotNone(out["results"][0]["localization"])
        finally:
            STORE.remove(r["dataset"]["id"])

    def test_more_than_ten_faults_refused(self):
        with self.assertRaises(InputError):
            causal_api.causal_simulate({"text": CHAIN, "n": 100, "fault": [{"root": "x1", "tau": 10}] * 11})


class UiWiringTests(unittest.TestCase):
    def test_compare_page(self):
        html = (STATIC / "index.html").read_text("utf-8")
        self.assertLess(html.index("/static/cmpopts.js"), html.index("/static/cmploc.js"))
        self.assertIn('<option value="network">', html)
        self.assertIn('id="cmpCsRoots"', html)
        js = (STATIC / "cmploc.js").read_text("utf-8")
        for name in ("function cmpLocSim", "function cmpLocLabeled", "function cmpCsExtraRoots"):
            self.assertIn(name, js)
        cmp = (STATIC / "cmp.js").read_text("utf-8")
        self.assertIn("cmpLocSim(r, out)", cmp)
        self.assertIn("cmpLocLabeled(r, out)", cmp)
        self.assertIn("cmpCsExtraRoots(root)", (STATIC / "cmpopts.js").read_text("utf-8"))

    def test_causal_page_fault_limit_matches_engine(self):
        js = (STATIC / "causal.js").read_text("utf-8")
        self.assertIn("const MAX_FAULTS = 10;", js)
        self.assertIn("再加一个故障", js)
        with self.assertRaises(causal.CausalError) as e:
            causal.parse_faults([{"root": "x1"}] * 11, causal.parse_text(CHAIN), 100)
        self.assertIn("10", str(e.exception))


if __name__ == "__main__":
    unittest.main()
