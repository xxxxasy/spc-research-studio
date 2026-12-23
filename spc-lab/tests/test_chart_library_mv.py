"""控制图库第 2 批（多元）与多元过程的测试。"""
import math
import unittest

import numpy as np

from spc_lab.charts import REGISTRY, get_chart
from spc_lab.charts.special import chi2_logsf, log_gammaincc
from spc_lab.engine.charts import ChartSpec, ChartState
from spc_lab.engine.metrics import summarize
from spc_lab.engine.path import chart_on_path, simulate_path
from spc_lab.engine.process import FaultSpec, ProcessSpec, ProcessState
from spc_lab.engine.simulate import PURPOSE, calibrate_h, judge_ic, make_rng, simulate_run_lengths

MV = ("hotelling_t2", "mewma", "mcusum", "mc1", "pca")


def lib(method, **p):
    return ChartSpec(type="library", method=method, params=p)


# ---------------------------------------------------------------- 不经白化、直接用 Σ⁻¹ 的参考实现
def mahal(v, S):
    return float(v @ np.linalg.solve(S, v))


def ref_t2(Y, S, **_):
    return [mahal(y, S) for y in Y]


def ref_mewma(Y, S, lam=0.1, limits="steady"):
    z, out = np.zeros(Y.shape[1]), []
    for t, y in enumerate(Y, 1):
        z = lam * y + (1 - lam) * z
        f = lam / (2 - lam) * ((1 - (1 - lam) ** (2 * t)) if limits == "time" else 1)
        out.append(mahal(z, f * S))
    return out


def ref_mcusum(Y, S, k=0.5):
    s, out = np.zeros(Y.shape[1]), []
    for y in Y:
        c = math.sqrt(mahal(s + y, S))
        s = np.zeros_like(s) if c <= k else (s + y) * (1 - k / c)
        out.append(math.sqrt(mahal(s, S)))
    return out


def ref_mc1(Y, S, k=0.5):
    out, prev, c, n = [], 0.0, None, 0
    for y in Y:
        if prev <= 0:
            c, n = np.zeros(Y.shape[1]), 0
        c, n = c + y, n + 1
        prev = max(0.0, math.sqrt(mahal(c, S)) - k * n)
        out.append(prev)
    return out


def ref_pca(Y, S, n_components=2, stat="max", use_corr=True, **_):
    D = np.diag(1 / np.sqrt(np.diag(S))) if use_corr else np.eye(len(S))
    R = D @ S @ D
    vals, vecs = np.linalg.eigh(R)
    idx = np.argsort(vals)[::-1]
    vals, vecs = vals[idx], vecs[:, idx]
    P, lam = vecs[:, :n_components], vals[:n_components]
    proj = P @ np.diag(1 / lam) @ P.T
    Q = np.eye(len(S)) - P @ P.T
    out = []
    for y in Y:
        u = D @ y
        t2, spe = float(u @ proj @ u), float(u @ Q @ u)
        if stat == "max":  # 尾概率合并；ln Q 用 χ² 的闭式（偶数自由度）与独立的数值积分核对见 SpecialTests
            th1, th2 = vals[n_components:].sum(), (vals[n_components:] ** 2).sum()
            out.append(max(-float(chi2_logsf(np.array(t2), n_components)),
                           -float(chi2_logsf(np.array(spe * th1 / th2), th1 ** 2 / th2))))
        else:
            out.append({"t2": t2, "spe": spe}[stat])
    return out


REFS = {"hotelling_t2": (ref_t2, [{}]), "mewma": (ref_mewma, [{}, {"lam": 0.3, "limits": "time"}]),
        "mcusum": (ref_mcusum, [{}, {"k": 1.0}]), "mc1": (ref_mc1, [{}, {"k": 0.25}]),
        "pca": (ref_pca, [{"n_components": 2}, {"n_components": 1, "stat": "spe"},
                          {"n_components": 2, "stat": "t2", "use_corr": False}, {"n_components": 1, "stat": "max"}])}


class SpecialTests(unittest.TestCase):
    def test_log_gammaincc_closed_forms(self):
        x = np.array([0.0, 0.01, 0.3, 1.0, 2.5, 7.0, 40.0, 300.0])
        np.testing.assert_allclose(log_gammaincc(1, x), -x, atol=1e-12)
        np.testing.assert_allclose(log_gammaincc(2, x), -x + np.log1p(x), atol=1e-12)
        np.testing.assert_allclose(log_gammaincc(3, x), -x + np.log(1 + x + x * x / 2), atol=1e-12)
        xs = np.array([0.01, 0.3, 1.0, 4.0, 20.0])
        np.testing.assert_allclose(log_gammaincc(0.5, xs), np.log([math.erfc(math.sqrt(v)) for v in xs]), atol=1e-12)

    def test_chi_square_quantiles(self):
        # 常用卡方表上 0.05 / 0.01 分位点
        for q, df, a in [(3.841459, 1, 0.05), (11.0705, 5, 0.05), (23.2093, 10, 0.01), (6.6349, 1, 0.01)]:
            self.assertAlmostEqual(math.exp(chi2_logsf(np.array(q), df)), a, places=5)


class ProcessTests(unittest.TestCase):
    def test_covariance_and_noise(self):
        for spec in [ProcessSpec(dim=3, corr=0.6), ProcessSpec(dim=3, corr=0.6, corr_type="ar1", noise="t", df=6),
                     ProcessSpec(dim=3, corr=-0.3, noise="gamma", gamma_shape=3),
                     ProcessSpec(dim=3, corr=0.5, model="ar1", phi=0.6)]:
            with self.subTest(spec=spec.label()):
                ps = ProcessState(spec, 40000, make_rng(3))
                x = ps.step()
                self.assertEqual(x.shape, (40000, 3))
                np.testing.assert_allclose(np.cov(x, rowvar=False), spec.covariance(), atol=0.04)
                np.testing.assert_allclose(x.mean(axis=0), 0, atol=0.03)

    def test_validation_and_backward_compatible_dict(self):
        with self.assertRaises(ValueError):
            ProcessSpec(dim=3, corr=-0.6)  # 等相关须 > −1/(p−1)
        with self.assertRaises(ValueError):
            ProcessSpec(dim=0)
        self.assertNotIn("dim", ProcessSpec().to_dict())
        self.assertEqual(ProcessSpec.from_dict(ProcessSpec(dim=4, corr=0.2).to_dict()).dim, 4)

    def test_shift_direction_has_unit_mahalanobis_length(self):
        for spec in [ProcessSpec(dim=4, corr=0.7), ProcessSpec(dim=4, corr=0.7, shift_dir="all"),
                     ProcessSpec(dim=3, corr=0.5, corr_type="ar1", shift_dir="all")]:
            d = spec.shift_direction()
            self.assertAlmostEqual(mahal(d, spec.covariance()), 1.0)
        x = simulate_path(ProcessSpec(dim=3, corr=0.5), 100, 1, FaultSpec("mean_shift", 2.0, tau=50))
        y = simulate_path(ProcessSpec(dim=3, corr=0.5), 100, 1)
        np.testing.assert_allclose(x[:49], y[:49])
        np.testing.assert_allclose(mahal(x[60] - y[60], ProcessSpec(dim=3, corr=0.5).covariance()), 4.0)

    def test_univariate_streams_unchanged(self):
        a = ProcessState(ProcessSpec(), 5, make_rng(1)).step()
        np.testing.assert_array_equal(a, make_rng(1).standard_normal(5))


class StatisticTests(unittest.TestCase):
    def setUp(self):
        rng = np.random.default_rng(5)
        self.S = np.array([[1.0, 0.6, 0.2, 0.0], [0.6, 2.0, 0.3, 0.1], [0.2, 0.3, 1.5, -0.4], [0.0, 0.1, -0.4, 1.0]])
        self.Y = rng.multivariate_normal(np.zeros(4), self.S, size=80)
        self.Y[40:] += np.array([0.8, 0.0, -0.5, 0.0])

    def chart(self, method, p):
        return get_chart(method, p).set_incontrol(np.zeros(4), self.S)

    def test_matches_reference_implementation(self):
        for method, (ref, cases) in REFS.items():
            for p in cases:
                with self.subTest(method=method, params=p):
                    got = self.chart(method, p).statistic(self.Y)
                    np.testing.assert_allclose(got, ref(self.Y, self.S, **p), rtol=1e-9, atol=1e-10)

    def test_full_rank_pca_t2_equals_hotelling(self):
        full = self.chart("pca", {"n_components": 4, "stat": "t2"}).statistic(self.Y)
        np.testing.assert_allclose(full, self.chart("hotelling_t2", {}).statistic(self.Y))

    def test_vectorised_and_select_match_single_path(self):
        rng = np.random.default_rng(8)
        Y = rng.multivariate_normal(np.zeros(4), self.S, size=(3, 30))
        for method, (_, cases) in REFS.items():
            with self.subTest(method=method):
                ch = self.chart(method, cases[-1])
                single = np.array([ch.statistic(Y[i]) for i in range(3)])
                st, idx = ch.start(3), np.arange(3)
                for t in range(1, 31):
                    np.testing.assert_allclose(ch.step(st, Y[idx, t - 1], t), single[idx, t - 1], atol=1e-10)
                    if t == 10:
                        keep = idx != 0
                        st, idx = ch.select(st, keep), idx[keep]

    def test_engine_guards(self):
        with self.assertRaises(ValueError):
            ChartState(ChartSpec(type="ewma"), 2, ProcessSpec(dim=3))
        with self.assertRaises(ValueError):
            ChartState(lib("mewma"), 2)  # 不知道协方差
        with self.assertRaises(ValueError):
            ChartSpec(type="library", method="mewma", residual=True, phi_model=0.5).label() and \
                ChartState(ChartSpec(type="library", method="mewma", residual=True, phi_model=0.5), 2, ProcessSpec(dim=2))
        with self.assertRaises(ValueError):
            get_chart("mewma").set_incontrol(np.zeros(2), np.array([[1, 1], [1, 1.0]]))


class PhaseOneTests(unittest.TestCase):
    def test_fit_estimates_and_monitor(self):
        rng = np.random.default_rng(2)
        S = np.array([[4.0, 1.2], [1.2, 1.0]])
        phase1 = rng.multivariate_normal([10, 5], S, size=2000)
        for cov in ("sample", "mssd"):
            ch = get_chart("mewma", lam=0.2).fit(phase1, cov=cov)
            np.testing.assert_allclose(ch.mean, [10, 5], atol=0.1)
            np.testing.assert_allclose(ch.cov, S, atol=0.3)
        phase2 = np.r_[rng.multivariate_normal([10, 5], S, size=100), rng.multivariate_normal([11.5, 5], S, size=100)]
        res = ch.monitor(phase2, h=10.8)
        after = sum(a > 100 for a in res["alarms"])
        self.assertGreater(after, 5 * (len(res["alarms"]) - after) + 10)  # 报警集中在偏移之后
        with self.assertRaises(ValueError):
            get_chart("mewma").fit(phase1[:2])
        with self.assertRaises(ValueError):
            get_chart("mewma").statistic(phase2)  # 未 fit
        comp = get_chart("pca", n_components=1).fit(phase1).components()
        self.assertEqual(comp["a"], 1)


class PCATieTests(unittest.TestCase):
    """重特征值：eigh 在重特征值子空间里给出的基依赖数值库（不同 CPU 的 BLAS 内核结果不同）。
    PCA 图须整块保留或舍弃该子空间，并把基和符号固定下来，结果才能在各平台一致。"""

    @staticmethod
    def rotated_eigh(theta, flip):
        real = np.linalg.eigh

        def fake(a):
            vals, vecs = real(a)
            vecs = vecs.copy()
            # 升序排列，找出所有相等的相邻特征值，在每个重特征值块内把基旋转 theta 并翻转符号
            i = 0
            while i < len(vals) - 1:
                j = i
                while j + 1 < len(vals) and abs(vals[j + 1] - vals[i]) < 1e-9 * abs(vals).max():
                    j += 1
                if j > i:
                    c, s = math.cos(theta), math.sin(theta)
                    R = np.eye(j - i + 1)
                    R[:2, :2] = [[c, -s], [s, c]]
                    vecs[:, i:j + 1] = vecs[:, i:j + 1] @ R
                i = j + 1
            return vals, vecs * flip
        return fake

    def cases(self):
        rng = np.random.default_rng(11)
        Q, _ = np.linalg.qr(rng.standard_normal((4, 4)))
        S4 = Q @ np.diag([3.0, 1.0, 1.0, 0.5]) @ Q.T
        S4 = (S4 + S4.T) / 2
        S3 = ProcessSpec(dim=3, corr=0.4).covariance()  # 相关阵特征值 1.8, 0.6, 0.6
        yield S3, [{}, {"n_components": 2, "stat": "t2"}, {"n_components": 2, "stat": "spe"}, {"n_components": 2}]
        yield S4, [{"n_components": 2, "use_corr": False}, {"n_components": 2, "stat": "t2", "use_corr": False},
                   {"n_components": 2, "stat": "spe", "use_corr": False}, {"n_components": 1, "use_corr": False}]

    def test_rotated_tied_basis_gives_identical_statistics(self):
        from unittest import mock
        for S, params in self.cases():
            p = len(S)
            Y = np.random.default_rng(3).multivariate_normal(np.zeros(p), S, size=50) + np.r_[1.0, -0.5, 0.0, 0.3][:p]
            for prm in params:
                base = get_chart("pca", **prm).set_incontrol(np.zeros(p), S)
                ref, comp = base.statistic(Y), base.components()
                for theta, flip in [(0.3, 1.0), (1.1, -1.0), (2.5, np.where(np.arange(p) % 2, -1.0, 1.0))]:
                    with self.subTest(p=p, params=prm, theta=theta), \
                            mock.patch.object(np.linalg, "eigh", self.rotated_eigh(theta, flip)):
                        ch = get_chart("pca", **prm).set_incontrol(np.zeros(p), S)
                        np.testing.assert_allclose(ch.statistic(Y), ref, rtol=1e-9, atol=1e-10)
                        c2 = ch.components()
                        self.assertEqual(c2["a"], comp["a"])
                        np.testing.assert_allclose(c2["loadings"], comp["loadings"], atol=1e-9)

    def test_tie_never_splits_the_block(self):
        S3 = ProcessSpec(dim=3, corr=0.4).covariance()
        for prm, a in [({}, 1), ({"n_components": 2, "stat": "t2"}, 1), ({"n_components": 2}, 1),
                       ({"n_components": 1}, 1), ({"n_components": 3, "stat": "t2"}, 3)]:
            comp = get_chart("pca", **prm).set_incontrol(np.zeros(3), S3).components()
            self.assertEqual(comp["a"], a, prm)
            self.assertEqual(bool(comp["notes"]), prm.get("n_components") == 2 or not prm, prm)
        S4 = np.diag([3.0, 1.0, 1.0, 0.5])
        comp = get_chart("pca", n_components=2, use_corr=False).set_incontrol(np.zeros(4), S4).components()
        self.assertEqual(comp["a"], 3)  # 第 2–3 个特征值相等：整块保留（累计方差比例不降低）
        # 符号固定：每个载荷向量绝对值最大的分量为正
        for col in np.array(comp["loadings"]).T:
            self.assertGreater(col[np.argmax(np.abs(col))], 0)


class ARLTests(unittest.TestCase):
    def arl(self, proc, spec, h, fault=FaultSpec(), n=20000, seed=21):
        s = summarize(simulate_run_lengths(proc, spec, h, n, 6000, make_rng(seed, 9), fault))
        return s["restricted_mean"], s["mcse"]

    def check(self, proc, spec, h, ref, rel=0.0, fault=FaultSpec()):
        a, se = self.arl(proc, spec, h, fault)
        self.assertLess(abs(a - ref), max(4 * se, rel * ref), f"{spec.label()}: {a:.2f}±{se:.2f}，参考值 {ref}")

    def test_t2_exact_chi_square(self):
        self.check(ProcessSpec(dim=2, corr=0.5), lib("hotelling_t2"), -2 * math.log(1 / 200), 200.0)

    def test_mewma_prabhu_runger(self):
        # Prabhu & Runger (1997)：λ=0.1，p=2 取 H=8.64、p=4 取 H=12.73，ARL₀≈200
        self.check(ProcessSpec(dim=2, corr=0.3), lib("mewma", lam=0.1), 8.64, 200.0)
        self.check(ProcessSpec(dim=4), lib("mewma", lam=0.1), 12.73, 200.0)
        # 非中心参数 1 时 ARL≈10.2（Lowry 等 1992），允许 2% 的文献取整误差
        self.check(ProcessSpec(dim=2, corr=0.3), lib("mewma", lam=0.1), 8.64, 10.2, rel=0.02,
                   fault=FaultSpec("mean_shift", 1.0))

    def test_directional_invariance(self):
        """T²、MEWMA、MCUSUM 的 ARL 只取决于马氏距离，与偏移方向无关。"""
        f = FaultSpec("mean_shift", 1.0)
        for spec, h in [(lib("mewma"), 8.64), (lib("mcusum"), 5.5)]:
            a1, s1 = self.arl(ProcessSpec(dim=2, corr=0.7), spec, h, f, n=10000)
            a2, s2 = self.arl(ProcessSpec(dim=2, corr=0.7, shift_dir="all"), spec, h, f, n=10000, seed=22)
            self.assertLess(abs(a1 - a2), 4 * math.hypot(s1, s2), spec.label())


class CalibrationTests(unittest.TestCase):
    def test_every_multivariate_method_calibrates(self):
        target, proc = 200.0, ProcessSpec(dim=3, corr=0.4)
        for i, method in enumerate(MV):
            spec = lib(method)
            with self.subTest(method=method):
                cal = calibrate_h(proc, spec, target, 3000, 4000, 6, i)
                val = summarize(simulate_run_lengths(proc, spec, cal["h"], 3000, 4000,
                                                     make_rng(6, i, PURPOSE["validation"])))
                # 校准与验证都有抽样误差：用合成标准误的 4 倍（而不是 judge_ic 的 3 倍）作带宽，
                # 避免 5 个方法里偶尔有一个恰好落在 3σ 边缘而让测试时好时坏
                se = math.hypot(val["mcse"], cal["calibration_mcse"] or 0.0)
                dev = abs(val["restricted_mean"] - target)
                self.assertTrue(dev <= 4 * se or dev / target <= 0.05,
                                msg=f"h={cal['h']:.4f} cal={cal} val_mean={val['restricted_mean']:.2f} "
                                    f"mcse={val['mcse']:.2f}")

    def test_chart_on_multivariate_path(self):
        proc = ProcessSpec(dim=3, corr=0.4)
        x = simulate_path(proc, 200, 3, FaultSpec("mean_shift", 3.0, tau=100))
        r = chart_on_path(lib("hotelling_t2"), x, 15.0, proc)
        self.assertEqual(len(r["stat"]), 200)
        self.assertTrue(r["alarms"] and r["alarms"][-1] >= 100)


if __name__ == "__main__":
    unittest.main()
