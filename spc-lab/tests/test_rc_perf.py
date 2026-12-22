"""上线前修复（perf 组）：慢、卡、数据被悄悄丢掉、交互状态不对。

- 不完全伽马函数在形状参数很大、x 靠近形状参数时改用 Temme 一致渐近展开（Cpm 置信区间、容差区间、
  非正态能力里的伽马分布以前要几十秒到几分钟）：与高精度参考值、与原来的级数 / 连分式逐项核对；
- 非正态能力、优化设计、多图对比走后台任务（有进度、可取消）；
- 数据集仓库满了不再悄悄删掉没保存的数据；
- 其余见各测试类的说明。
每个测试用临时的 SPC_LAB_HOME。
"""
import json
import math
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from collections import OrderedDict
from decimal import Decimal, getcontext
from fractions import Fraction
from pathlib import Path
from unittest import mock

import numpy as np

from spc_lab.stats import _temme
from spc_lab.stats.dist import chi2_cdf, chi2_ppf, chi2_sf, gamma_cdf, gamma_sf
from spc_lab.stats.special import log_gammaincc

HAVE_NODE = bool(shutil.which("node"))
STATIC = Path(__file__).resolve().parents[1] / "spc_lab" / "studio" / "static"


class _TmpHome(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="rcperf-")
        self._env = mock.patch.dict(os.environ, {"SPC_LAB_HOME": self.tmp})
        self._env.start()

    def tearDown(self):
        self._env.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)


# ====================================================================== Temme 展开的系数
def temme_coefficients(n_terms: int, k_max: int):
    """用精确有理数重新推出 c_k(η) 的泰勒系数（_temme.py 里的表就是这样生成的，那里取 70 阶）。

    λ − 1 = μ，½η² = μ − ln(1 + μ)；先把 μ 写成 η 的幂级数（级数反演），c₀ = 1/μ − 1/η，
    c_k = (1/η)·dc_{k−1}/dη + (−1)^k·g_k/μ，g_k 是 Γ*(a) ~ Σ g_k a^{−k} 的 Stirling 系数。"""
    N = n_terms

    def mul(a, b):
        out = [Fraction(0)] * N
        for i, x in enumerate(a[:N]):
            if x:
                for j, y in enumerate(b[:N - i]):
                    out[i + j] += x * y
        return out

    def inv(a):
        out = [Fraction(0)] * N
        out[0] = 1 / a[0]
        for k in range(1, N):
            out[k] = -sum(a[j] * out[k - j] for j in range(1, min(k, len(a) - 1) + 1)) / a[0]
        return out

    def sqrt1(a):
        out = [Fraction(1)] + [Fraction(0)] * (N - 1)
        for k in range(1, N):
            out[k] = (a[k] - sum(out[j] * out[k - j] for j in range(1, k))) / 2
        return out

    def compose(f, g):
        out, p = [Fraction(0)] * N, [Fraction(1)] + [Fraction(0)] * (N - 1)
        for k, c in enumerate(f[:N]):
            if k:
                p = mul(p, g)
            if c:
                out = [o + c * q for o, q in zip(out, p)]
        return out
    s = sqrt1([Fraction(2 * (-1) ** j, j) for j in range(2, N + 2)])     # η/μ
    mu = [Fraction(0), Fraction(1)] + [Fraction(0)] * (N - 2)
    for _ in range(N):
        new = [Fraction(0)] + inv(compose(s, mu))[:N - 1]
        if new == mu:
            break
        mu = new
    q = inv(mu[1:] + [Fraction(0)])                                     # η/μ 的倒数
    B = [Fraction(0)] * (2 * k_max + 3)
    B[0] = Fraction(1)
    for m in range(1, len(B)):
        B[m] = -sum(math.comb(m + 1, k) * B[k] for k in range(m)) / (m + 1)
    lg = [Fraction(0)] * (k_max + 1)
    for m in range(1, k_max + 2):
        if 2 * m - 1 <= k_max:
            lg[2 * m - 1] = B[2 * m] / (2 * m * (2 * m - 1))
    g, term = [Fraction(1)] + [Fraction(0)] * k_max, [Fraction(1)] + [Fraction(0)] * k_max
    for k in range(1, k_max + 1):
        prod = [Fraction(0)] * (k_max + 1)
        for i, x in enumerate(term):
            for j, y in enumerate(lg[:k_max + 1 - i]):
                prod[i + j] += x * y
        term = [t / k for t in prod]
        g = [a + b for a, b in zip(g, term)]
    c = [q[i + 1] for i in range(N - 1)]
    cs = [c]
    for k in range(1, k_max):
        dc = [i * c[i] for i in range(len(c))]
        assert dc[1] + (-1) ** k * g[k] * q[0] == 0      # 1/η 的极点相消：递推的符号对
        c = [dc[m + 2] + (-1) ** k * g[k] * q[m + 1] for m in range(len(c) - 2)]
        cs.append(c)
    return cs


def _q_integer(a: int, x: float) -> Decimal:
    """整数 a：Q(a, x) = e^{−x}·Σ_{k<a} x^k/k!（60 位十进制，作为参考值）。"""
    getcontext().prec = 60
    xd = Decimal(repr(float(x)))
    t = s = Decimal(1)
    for k in range(1, int(a)):
        t = t * xd / k
        s += t
    return s * (-xd).exp()


class TemmeCoefficientTests(unittest.TestCase):
    def test_table_matches_exact_rational_recomputation(self):
        cs = temme_coefficients(22, 4)
        self.assertEqual([str(v) for v in cs[0][:5]], ["-1/3", "1/12", "-2/135", "1/864", "1/2835"])   # DLMF 8.12.10
        self.assertEqual([str(v) for v in cs[1][:3]], ["-1/540", "-1/288", "1/378"])
        for k, ck in enumerate(cs):
            for n, v in enumerate(ck[:12]):
                self.assertAlmostEqual(_temme.C[k][n], float(v), delta=1e-16 * max(1.0, abs(float(v))) + 1e-300,
                                       msg=f"C[{k}][{n}]")


class IncompleteGammaTests(unittest.TestCase):
    def test_against_high_precision_reference(self):
        worst = 0.0
        for a in (20, 21, 50, 100, 1000, 10000):
            xs = a * np.array([0.6, 0.61, 0.8, 0.95, 0.999, 1.0, 1.001, 1.05, 1.2, 1.39, 1.4])
            got = log_gammaincc(float(a), xs)
            for x, g in zip(xs, got):
                q = _q_integer(a, x)
                for true, val in ((q, math.exp(g)), (1 - q, -math.expm1(g))):
                    if true < Decimal("1e-40"):   # 60 位参考值在 1 − Q 很小时位数不够
                        continue
                    worst = max(worst, float(abs(Decimal(repr(val)) - true) / true))
        self.assertLess(worst, 2e-13)

    def test_same_as_series_where_series_is_accurate(self):
        for a in (20.0, 20.5, 37.3, 100.7, 400.25):
            xs = a * np.linspace(0.6, 1.4, 41)
            new, old = log_gammaincc(a, xs), log_gammaincc(a, xs, temme=False)
            # 旧算法在 a 几百时有约 5e-13 的舍入误差（ln Γ(a) 与 a·ln x 相减），见上一个测试的高精度核对
            np.testing.assert_allclose(np.exp(new), np.exp(old), rtol=1e-12)
            np.testing.assert_allclose(-np.expm1(new), -np.expm1(old), rtol=1e-12)

    def test_far_tail_does_not_underflow_and_is_monotone(self):
        a = 1e8
        xs = a * np.array([0.6, 0.9, 0.999, 1.0, 1.001, 1.1, 1.4])
        lq = log_gammaincc(a, xs)
        self.assertTrue(np.all(np.isfinite(lq)))
        self.assertTrue(np.all(np.diff(lq) <= 0))      # 下尾 P = e^{−千万} 在双精度里就是 0，ln Q = 0
        self.assertTrue(np.all(np.diff(lq[2:]) < 0))
        self.assertLess(lq[-1], -1e6)        # e^{−几百万}：取对数不下溢
        self.assertAlmostEqual(float(np.exp(lq[3])), 0.5, delta=1e-4)   # 中位数附近

    def test_vectorized_wrappers(self):
        self.assertAlmostEqual(chi2_sf(3.841458820694124, 1), 0.05, places=12)
        np.testing.assert_allclose(chi2_cdf(np.array([0.0, -1.0, 2.0]), 2), [0.0, 0.0, 1 - math.exp(-1)], rtol=1e-14)
        self.assertEqual(np.shape(gamma_cdf(np.ones((2, 3)), 4.0)), (2, 3))
        self.assertEqual(gamma_sf(-1.0, 2.0), 1.0)
        np.testing.assert_allclose(chi2_sf(5.0, np.array([1.0, 2.0, 3.0])),
                                   [float(chi2_sf(5.0, d)) for d in (1.0, 2.0, 3.0)])
        self.assertTrue(math.isnan(float(chi2_sf(float("nan"), 3))))

    def test_chi2_ppf_huge_df_fast_and_consistent(self):
        t0 = time.time()
        for df in (2.13e9, 1e15):
            for p in (0.025, 0.5, 0.975):
                x = float(chi2_ppf(p, df))
                self.assertAlmostEqual(float(chi2_cdf(x, df)), p, delta=1e-9)
        self.assertLess(time.time() - t0, 5.0)


# ====================================================================== 原来就慢的几个接口
# 下面的期望值是改动前（提交 c88b9a2，旧算法）在同样的数据上算出来的；新算法逐项一致到 1e-12。
OLD_CPM = {10.0: (0.9403, 0.8239, 1.057), 10.01: (0.626, 0.5623, 0.6896), 10.02: (0.4086, 0.3794, 0.4378)}
OLD_TOL = {30: [2.0288711544271854, 2.145111091737946, 3.1733086093217424, 3.3545758448115706, 2.219837532035232],
           125: [1.801196940876105, 1.8462797490791785, 2.820446230297938, 2.8910205731701852, 1.8936012161825782],
           1000: [1.6946127251352505, 1.7087615245510888, 2.6537488221089944, 2.6759056221405295, 1.7272632696716346]}
OLD_NN_RANK = [["lev", 0.3547], ["lognormal3", 0.4353], ["loglogistic", 0.6311], ["lognormal", 0.6871], ["weibull3", 1.12],
               ["gamma", 1.13], ["logistic", 1.798], ["normal", 2.525], ["weibull", 4.253], ["sev", 8.156],
               ["exponential2", 25.54], ["exponential", 59.7]]
OLD_NN_PPM_ABOVE = 1824.80662192291
OLD_CHI2PPF = [32.357363695658734, 162.72798250184616, 913.3009983021036, 4805.904730862144, 49.33493673397669,
               199.3337298386317, 998.3334124825892, 4999.3333491382145, 71.42019518750618, 241.0578955063104,
               1088.4870677259346, 5197.88377192384]


class SameNumbersAsBeforeTests(unittest.TestCase):
    """新算法与改动前的数值对照（同一组随机数据）。"""

    def test_cpm_tolerance_nonnormal_chi2(self):
        from spc_lab.stats import tolerance as T
        from spc_lab.stats.capability import capability
        from spc_lab.stats.capability_ext import nonnormal_capability
        rng = np.random.default_rng(7)
        x = 10 + rng.normal(0, 0.012, 125)
        for tgt, (est, lo, hi) in OLD_CPM.items():
            row = [r for r in capability(x, 9.97, 10.03, tgt)["ci"]["rows"] if r["index"] == "Cpm"][0]
            self.assertEqual((row["estimate"], row["lower"], row["upper"]), (est, lo, hi))
        for n, want in OLD_TOL.items():
            y = rng.normal(5, 1, n)    # 与生成期望值时同样消耗随机数
            got = [T.k_exact(n, p, c) for p in (0.9, 0.99) for c in (0.9, 0.95)] + [T.k_one_sided(n, 0.95, 0.95)]
            np.testing.assert_allclose(got, want, rtol=1e-12)
            del y
        g = rng.gamma(30.0, 0.5, 200)
        nn = nonnormal_capability(g, None, 30.0, "auto")
        self.assertEqual([[f["dist"], f["A2"]] for f in nn["ranking"]], OLD_NN_RANK)
        self.assertAlmostEqual(nn["ppm"]["expected"]["above"], OLD_NN_PPM_ABOVE, delta=1e-6)
        got = [float(chi2_ppf(p, df)) for p in (0.025, 0.5, 0.975) for df in (50, 200, 999, 5000)]
        np.testing.assert_allclose(got, OLD_CHI2PPF, rtol=1e-13)


class SlowRoutesNowFastTests(_TmpHome):
    def _ds(self, n, sd=0.02, name="x"):
        from spc_lab.studio.store import STORE
        rng = np.random.default_rng(1)
        return STORE.add(name, OrderedDict(x=10 + rng.normal(0, sd, n)), "imported", {"sample": True}).id

    def test_cpm_with_far_target_is_fast(self):
        """目标值输错一位（74、2^63）以前要约 1 分钟：Boyles 自由度上亿，卡方分位数每次要迭代几百万次。"""
        from spc_lab.studio import server
        d = self._ds(125, 0.012)
        for tgt in (74, 9223372036854775808):
            t0 = time.time()
            r = server.ROUTES["/api/stats/capability"]({"dataset": d, "column": "x", "lsl": 9.97, "usl": 10.03, "target": tgt})
            self.assertLess(time.time() - t0, 5.0, tgt)
            row = [x for x in r["ci"]["rows"] if x["index"] == "Cpm"][0]
            self.assertIsNotNone(row["lower"])

    def test_tolerance_and_nonnormal_10000_rows(self):
        from spc_lab.studio import server
        d = self._ds(10000)
        t0 = time.time()
        server.ROUTES["/api/stats/tolerance"]({"dataset": d, "column": "x"})
        self.assertLess(time.time() - t0, 5.0)        # 以前 38–79 秒
        t0 = time.time()
        r = server.ROUTES["/api/stats/capability_nonnormal"]({"dataset": d, "column": "x", "lsl": 9.9, "usl": 10.1, "dist": "auto"})
        self.assertLess(time.time() - t0, 30.0)       # 以前 8 分钟；这台机器单线程约 2 秒
        self.assertIn(r["dist"], [f["dist"] for f in r["ranking"]])


class BackgroundJobKindsTests(_TmpHome):
    def _wait(self, jid, timeout=120):
        from spc_lab.studio import jobs
        seen = []
        t0 = time.time()
        while time.time() - t0 < timeout:
            s = jobs.status({"job_id": jid})
            seen.append(s)
            if s["state"] in ("done", "error", "cancelled"):
                return s, seen
            time.sleep(0.05)
        raise AssertionError("任务没有结束")

    def test_nonnormal_job_same_result_with_progress(self):
        from spc_lab.studio import jobs, server
        from spc_lab.studio.store import STORE
        d = STORE.add("g", OrderedDict(x=np.random.default_rng(3).gamma(3, 1, 400)), "imported", {"sample": True}).id
        req = {"dataset": d, "column": "x", "usl": 12, "dist": "auto"}
        s, seen = self._wait(jobs.start({"kind": "nonnormal", "payload": dict(req)})["job_id"])
        self.assertEqual(s["state"], "done", s.get("error"))
        direct = server.ROUTES["/api/stats/capability_nonnormal"](dict(req))
        self.assertEqual(s["result"]["ranking"], direct["ranking"])
        self.assertEqual(s["result"]["ppm"]["expected"], direct["ppm"]["expected"])   # 自助次数按耗时定，区间不逐字比
        msgs = {x.get("message") for x in seen}
        self.assertTrue(any("拟合" in (m or "") or "自助" in (m or "") for m in msgs), msgs)

    def test_optimize_and_compare_report_progress_and_cancel(self):
        from spc_lab.studio import jobs
        r = jobs.start({"kind": "optimize", "payload": {"problem": "statistical", "chart": "ewma", "methods": ["grid", "sa"],
                                                         "budget": 60, "seed": 2}})
        s, seen = self._wait(r["job_id"])
        self.assertEqual(s["state"], "done", s.get("error"))
        self.assertTrue(any("种方法" in (x.get("message") or "") for x in seen), seen[-3:])
        # 取消：下一次评价目标函数时停下
        r = jobs.start({"kind": "optimize", "payload": {"problem": "statistical", "chart": "cusum", "methods": ["ga", "pso", "sa", "grid"],
                                                         "budget": 400, "seed": 3}})
        time.sleep(0.3)
        jobs.cancel({"job_id": r["job_id"]})
        s, _ = self._wait(r["job_id"])
        self.assertEqual(s["state"], "cancelled")

    def test_frontend_uses_jobs(self):
        self.assertIn('runJob("optimize", "/api/optimize"', (STATIC / "opt.js").read_text("utf-8"))
        self.assertIn('runJob("compare", "/api/compare"', (STATIC / "cmp.js").read_text("utf-8"))
        self.assertIn('runJob("nonnormal", url', (STATIC / "analysis.js").read_text("utf-8"))


if __name__ == "__main__":
    unittest.main()
