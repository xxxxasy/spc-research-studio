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
        """目标值输错一位（74、2^63）以前要约 1 分钟：Boyles 自由度上亿，卡方分位数每次要迭代几百万次。
        现在接口先拦下规格限以外的目标值（立即 400）；算法层本身对极大自由度也要快。"""
        from spc_lab.studio import server, api
        from spc_lab.stats import capability_ext
        d = self._ds(125, 0.012)
        for tgt in (74, 9223372036854775808):
            t0 = time.time()
            with self.assertRaises(api.InputError):
                server.ROUTES["/api/stats/capability"]({"dataset": d, "column": "x", "lsl": 9.97, "usl": 10.03, "target": tgt})
            self.assertLess(time.time() - t0, 5.0, tgt)
        for nu in (1e8, 1e17):        # 直接调卡方区间：自由度上亿也要秒出
            t0 = time.time()
            ci = capability_ext._chi_ci(1.2, nu, 0.05, False)
            self.assertLess(time.time() - t0, 5.0, nu)
            self.assertIsNotNone(ci[0])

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


# ====================================================================== 数据集仓库：满了也不悄悄删没保存的数据
class StoreNoSilentLossTests(_TmpHome):
    def setUp(self):
        super().setUp()
        from spc_lab.studio.store import STORE
        STORE.clear()

    def test_generated_data_survives_30_imports(self):
        """复现 A1：生成一份数据（不保存）→ 再导入 30 个小数据集。以前生成的那份被悄悄删掉。"""
        from spc_lab.studio import api, library, samples
        from spc_lab.studio.store import STORE
        library.prefs_api({"auto_save_imports": False})
        samples.load_examples()
        gen = api.data_simulate({"length": 50, "process": {"dim": 1, "model": "iid"}, "seed": 1, "name": "我的仿真基线"})["dataset"]["id"]
        n_ex = sum(1 for d in STORE.list() if samples.is_example(d))
        refused = 0
        for i in range(30):
            try:
                STORE.add(f"导入{i}", {"y": np.arange(5.0)}, "imported", {"file": f"f{i}.csv"})
            except Exception as e:
                refused += 1
                msg = str(e)
        self.assertIs(STORE.get(gen).name, "我的仿真基线")       # 没保存的生成数据还在
        self.assertGreater(refused, 0)
        self.assertIn("保存到我的数据集", msg)
        self.assertIn("不会自动删掉没保存的数据", msg)
        self.assertEqual(sum(1 for d in STORE.list() if samples.is_example(d)), 0)   # 示例先被移走
        self.assertGreater(n_ex, 0)
        # 被移走的示例：网页可以问到“移走了什么、去哪里找回”；再用它算会说清原因
        ev = library.evicted_api({"ids": [d for d in list(STORE._evicted)]})["evicted"]
        self.assertEqual(len(ev), n_ex)
        self.assertTrue(all("示例" in e["where"] or "内置" in e["where"] for e in ev))
        with self.assertRaises(Exception) as cm:
            api.data_preview({"dataset": ev[0]["id"]})
        self.assertIn("为腾出内存", str(cm.exception))
        # 用户自己删掉的不算“被移走”
        STORE.remove(gen)
        self.assertEqual(library.evicted_api({"ids": [gen]})["evicted"], [])

    def test_saved_copies_go_before_unsaved_and_big_import_refused(self):
        from spc_lab.studio import api, library
        from spc_lab.studio.store import MAX_CELLS, STORE
        unsaved = STORE.add("没保存", {"y": np.zeros(1000)}, "imported")
        saved = STORE.add("已保存", {"y": np.zeros(1000)}, "imported")
        library.save_dataset(saved)
        # 一份接近上限的大数据：能腾出来的（已保存那份的内存副本）先移走；没保存的那份不动
        cols = {f"c{j}": np.zeros((MAX_CELLS - 1500) // 5) for j in range(5)}
        big = STORE.add("大", cols, "imported")
        self.assertEqual([e["name"] for e in big.evicted], ["已保存"])
        self.assertIn("我的数据集", big.evicted[0]["where"])
        self.assertIs(STORE.get(unsaved.id), unsaved)
        with self.assertRaises(Exception) as cm:
            STORE.add("再大一点", {"a": np.zeros(10_000)}, "imported")
        self.assertIn("百万格", str(cm.exception))
        self.assertIs(STORE.get(unsaved.id), unsaved)
        self.assertIs(STORE.get(big.id), big)
        # 已保存那份随时载回来
        lid = saved.meta["library_id"]
        STORE.remove(big.id)
        back = library.load_entry(lid)
        self.assertEqual(back.name, "已保存")
        cap = api.data_list()["capacity"]
        self.assertEqual(cap["max"], 30)
        self.assertEqual(cap["unsaved"], 1)

    def test_project_with_30_datasets_refused_up_front_and_examples_not_duplicated(self):
        from spc_lab.studio import report, samples
        from spc_lab.studio.store import STORE
        samples.load_examples()
        mine = STORE.add("没保存的重要数据", {"y": np.arange(4.0)}, "imported")
        proj = report.project_export({})
        before = len(STORE.list())
        r = report.project_import(dict(proj))     # 示例：用本机那份，不再放同名副本
        # 同一个控制台里再打开：自己的数据本机已有完全相同的一份，也直接用它（g4-05），不再多一份同名副本
        self.assertEqual(len(r["added"]), 0)
        self.assertEqual(r["same_data"], ["没保存的重要数据"])
        self.assertGreaterEqual(len(r["reused"]), 1)
        self.assertEqual(len(STORE.list()), before)
        names = [d["name"] for d in STORE.list()]
        self.assertEqual(len([n for n in names if n.startswith("示例（模拟）：轴径")]), 1)
        for old_id, new_id in r["mapping"].items():
            self.assertIn(new_id, {d["id"] for d in STORE.list()})
        big = {"format": proj["format"], "version": proj["version"],
               "datasets": [{"id": f"x{i}", "name": f"p{i}", "source": "imported", "meta": {},
                             "columns": [{"name": "y", "kind": "number", "values": [1, 2, 3]}]} for i in range(30)]}
        n0 = len(STORE.list())
        with self.assertRaises(Exception) as cm:
            report.project_import(big)
        self.assertIn("放不下", str(cm.exception))
        self.assertEqual(len(STORE.list()), n0)
        self.assertIs(STORE.get(mine.id), mine)

    def test_unsaved_list_treats_public_as_reloadable(self):
        from spc_lab.studio import library
        from spc_lab.studio.store import STORE
        STORE.add("公开数据集：x", {"y": np.zeros(3)}, "imported", {"public": "x"})
        u = STORE.add("u", {"y": np.zeros(3)}, "imported")
        self.assertEqual([d["id"] for d in library.unsaved_datasets()], [u.id])


def run_ui(scenario):
    from test_stale_results import run_ui as _run
    return _run(scenario)


@unittest.skipUnless(HAVE_NODE, "需要 node")
class EvictNoticeUiTests(unittest.TestCase):
    def test_notice_only_for_evicted_and_capacity_note(self):
        r = run_ui(r"""
(async () => {
const out = {};
const asked = [];
reply({ "/api/data/evicted": (b) => { asked.push(b.ids); return { evicted: b.ids.filter(i => i === "d1").map(i => ({ id: i, name: "示例 A", where: "它是示例数据，在数据中心点“放入示例数据”即可重新放入" })) }; } });
setDatasets([{ id: "d1", name: "示例 A" }, { id: "d2", name: "我的" }, { id: "d3", name: "删掉的" }]);
setDatasets([{ id: "d2", name: "我的" }, { id: "d3", name: "删掉的" }, { id: "d4", name: "新" }]);
await settle();
const box = document.getElementById("evictNotice");
out.notice = box ? box.textContent : null;
out.role = box ? box.getAttribute("role") : null;
box.remove();
setDatasets([{ id: "d2", name: "我的" }, { id: "d4", name: "新" }]);     // 用户自己删掉 d3：服务器说不是被移走的
await settle();
out.second = !!document.getElementById("evictNotice");
out.asked = asked;
{ const src = fs.readFileSync(dir + "/data.js", "utf8"); const a = src.indexOf("const DS_MAX"), b = src.indexOf("function renderDatasetList");
  vm.runInThisContext("const dpEn = () => false;\n" + src.slice(a, b) + "\nglobal.dpCapacityNote = dpCapacityNote;"); }
const mk = (n, meta) => Array.from({ length: n }, (_, i) => ({ id: "x" + i, name: "n" + i, rows: 10, cols: 2, meta: meta || {} }));
out.capFew = dpCapacityNote(mk(5)) === null;
const near = dpCapacityNote(mk(28));
out.capNear = near ? [near.textContent, near.className] : null;
const full = dpCapacityNote(mk(30));
out.capFull = full ? full.className : null;
out.capSaved = dpCapacityNote(mk(28, { library_id: "lib_1" })).textContent;
console.log(JSON.stringify(out));
})().catch(e => { console.error(e.stack); process.exit(1); });
""")
        self.assertIn("示例 A", r["notice"])
        self.assertIn("没保存的数据不会被移走", r["notice"])
        self.assertEqual(r["role"], "alert")
        self.assertFalse(r["second"])
        self.assertEqual(r["asked"], [["d1"], ["d3"]])
        self.assertTrue(r["capFew"])
        self.assertIn("28 份", r["capNear"][0])
        self.assertIn("没保存的 28 份不会被移走", r["capNear"][0])
        self.assertIn("warn", r["capNear"][1])
        self.assertIn("err", r["capFull"])
        self.assertIn("没保存的 0 份", r["capSaved"])

    def test_constants_match_store(self):
        from spc_lab.studio import store
        js = (STATIC / "data.js").read_text("utf-8")
        self.assertIn(f"const DS_MAX = {store.MAX_DATASETS}, DS_MAX_CELLS = {store.MAX_CELLS};", js)


@unittest.skipUnless(HAVE_NODE, "需要 node")
class FlowRestoreUiTests(unittest.TestCase):
    """A12：一键流程用“轴径”数据、列 diameter → 保存项目 → 在新的控制台打开：数据集和列要按原样放回
    （以前恢复成“均值偏移”示例和列 x：放回流程模板时自动选了模板的示例数据）。"""

    def test_project_roundtrip_keeps_flow_dataset_and_column(self):
        r = run_ui(r"""
(async () => {
const out = {};
const sec = el("section", { class: "tab", id: "tab-flow" }); document.body.append(sec);
["flowPick", "flowDs"].forEach(id => sec.append(el("select", { id })));
["flowFields", "flowDesc", "flowMsg", "flowOut"].forEach(id => sec.append(el("div", { id })));
["flowRun", "flowDelete", "flowSaveRecent"].forEach(id => sec.append(el("button", { id })));
loadLoose(["flow.js", "projectx.js"]);
const shaft = (id) => ({ id, name: "示例（模拟）：轴径，25 组 × 5 件", rows: 125, columns: ["diameter", "subgroup"], numeric: ["diameter", "subgroup"], roles: { diameter: "measure", subgroup: "group" }, meta: {} });
const shift = (id) => ({ id, name: "示例（模拟）：均值偏移 1σ", rows: 200, columns: ["t", "x"], numeric: ["t", "x"], roles: { t: "time", x: "measure" }, meta: {} });
setDatasets([shaft("d10"), shift("d12")]);
flowInit();
$("flowPick").value = "t:uni"; $("flowPick").dispatchEvent(new Event("change", { bubbles: true })); await settle();
$("flowDs").value = "d10"; $("flowDs").dispatchEvent(new Event("change", { bubbles: true })); await settle();
$("flowF_column").value = "diameter"; $("flowF_lsl").value = "9.95";
const proj = { format: PROJECT_FORMAT, version: 1, datasets: [{ id: "d10" }], forms: captureForms(), hooks: {} };
out.saved = { ds: proj.forms.flowDs, col: proj.forms.flowF_column, lsl: proj.forms.flowF_lsl };
// 新的控制台：示例“均值偏移”是 d12，项目里的轴径放回成 d11；流程页还没打开过
$("flowDs").value = "d12"; $("flowDs").dispatchEvent(new Event("change", { bubbles: true })); await settle();
$("flowPick").value = "t:sub"; $("flowPick").dispatchEvent(new Event("change", { bubbles: true })); await settle();
FLOW_DS_CHOSEN = false;
const list = [shift("d12"), shaft("d11")];
global.fetch = (url, opt) => {
  const j = url === "/api/project/import" ? { mapping: { d10: "d11" }, added: [{ id: "d11" }], errors: [], reused: [] }
          : url === "/api/data/list" ? { datasets: list } : url === "/api/data/evicted" ? { evicted: [] } : { error: "离线测试" };
  return Promise.resolve({ ok: !j.error, status: j.error ? 500 : 200, json: () => Promise.resolve(j) });
};
const file = { size: 100, text: async () => JSON.stringify(proj) };
const msg = el("div"); sec.append(msg);
await pxOpen(file, null, msg); await settle();
document.dispatchEvent(new CustomEvent("pageshown", { detail: { name: "flow", first: true } })); await settle();
out.after = { ds: $("flowDs").value, col: $("flowF_column").value, lsl: $("flowF_lsl").value, pick: $("flowPick").value, msg: msg.textContent };
console.log(JSON.stringify(out));
})().catch(e => { console.error(e.stack); process.exit(1); });
""")
        self.assertEqual(r["saved"]["ds"]["v"], "d10")
        self.assertEqual(r["after"]["pick"], "t:uni")
        self.assertEqual(r["after"]["ds"], "d11", r)
        self.assertEqual(r["after"]["col"], "diameter", r)
        self.assertEqual(r["after"]["lsl"], "9.95")
        self.assertIn("已打开项目", r["after"]["msg"])


# ====================================================================== 桌面窗口：关窗口前的提醒、自检里的“保存桥”
DESKTOP = Path(__file__).resolve().parents[2] / "desktop"


def _load_app():
    import importlib.util
    spec = importlib.util.spec_from_file_location("spc_desktop_app_rcperf", DESKTOP / "app.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class FakeWindow:
    """pywebview 窗口的替身：只有关窗口时会读的两个属性（不打开真窗口）。"""

    def __init__(self):
        self.confirm_close = False
        self.localization = {"global.quitConfirmation": "Do you really want to quit?", "global.quit": "Quit",
                             "global.cancel": "Cancel", "global.ok": "OK"}


class CloseGuardTests(_TmpHome):
    def setUp(self):
        super().setUp()
        self.app = _load_app()
        from spc_lab.studio.store import STORE
        STORE.clear()
        os.environ["SPC_LAB_DESKTOP"] = "1"

    def test_confirm_only_when_something_unsaved_chinese_text(self):
        from spc_lab.studio import desktop_io, library
        from spc_lab.studio.store import STORE
        w = FakeWindow()
        g = self.app.CloseGuard(w)
        STORE.add("示例", {"y": np.zeros(3)}, "simulated", {"sample": True})
        self.assertEqual(g.refresh(), [])
        self.assertFalse(w.confirm_close)              # 只有示例：关窗口不问
        ds = STORE.add("我的产线数据", {"y": np.zeros(3)}, "imported")
        items = g.refresh()
        self.assertTrue(w.confirm_close)
        msg = w.localization["global.quitConfirmation"]
        self.assertIn("1 份数据集还没存进“我的数据集”", msg)
        self.assertIn("我的产线数据", msg)
        self.assertIn("确定要关闭吗", msg)
        self.assertEqual(w.localization["global.cancel"], "取消")
        self.assertEqual(w.localization["global.ok"], "OK")     # 别的对话框的按钮文字不动
        # 网页报来的（论文初稿改了没存）也算
        desktop_io.ui_unsaved({"items": ["论文初稿有改动还没保存"]})
        self.assertIn("论文初稿有改动还没保存", "\n".join(g.refresh()))
        desktop_io.ui_unsaved({"items": []})
        library.save_dataset(ds)
        self.assertEqual(g.refresh(), [])
        self.assertFalse(w.confirm_close)
        self.assertEqual(len(items), 1)

    def test_check_error_never_blocks_closing(self):
        w = FakeWindow()
        w.confirm_close = True
        g = self.app.CloseGuard(w, check=lambda: 1 / 0)
        with self.assertLogs(level="ERROR"):
            self.assertEqual(g.refresh(), [])
        self.assertFalse(w.confirm_close)

    def test_wired_into_window(self):
        src = (DESKTOP / "app.py").read_text("utf-8")
        body = src[src.index("def open_window"):src.index("def open_browser")]
        self.assertIn("guard = CloseGuard(window)", body)
        self.assertIn("localization=guard.texts(guard.items)", body)

    def test_ui_unsaved_route_only_in_desktop(self):
        from spc_lab.studio import desktop_io, server
        self.assertIs(server.ROUTES["/api/desktop/unsaved"], desktop_io.ui_unsaved)
        os.environ["SPC_LAB_DESKTOP"] = "0"
        with self.assertRaises(ValueError):
            desktop_io.ui_unsaved({"items": ["x"]})


@unittest.skipUnless(HAVE_NODE, "需要 node")
class UnsavedReporterUiTests(unittest.TestCase):
    def test_reports_only_in_desktop_and_only_on_change(self):
        r = run_ui(r"""
(async () => {
const out = { posts: [] };
global.fetch = (url, opt) => { if (url === "/api/desktop/unsaved") out.posts.push(JSON.parse(opt.body).items);
  return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({ ok: true }) }); };
let dirty = false;
registerUnsaved(() => (dirty ? "论文初稿有改动还没保存" : null));
registerUnsaved(() => { throw new Error("坏的检查"); });
await settle();                 // 载入时查的 /api/desktop/status 先回来（不是桌面版）
out.notDesktop = await unsavedReport();
DESKTOP.shell = true;
out.first = await unsavedReport();
out.same = await unsavedReport();
dirty = true;
out.changed = await unsavedReport();
console.log(JSON.stringify(out));
})().catch(e => { console.error(e.stack); process.exit(1); });
""")
        self.assertFalse(r["notDesktop"])
        self.assertTrue(r["first"])
        self.assertFalse(r["same"])
        self.assertTrue(r["changed"])
        self.assertEqual(r["posts"], [[], ["论文初稿有改动还没保存"]])
        self.assertIn('registerUnsaved(() => (S.dirty ? "论文初稿有改动还没保存" : null))', (STATIC / "paper.js").read_text("utf-8"))


class SelfTestSaveBridgeTests(_TmpHome):
    def test_self_test_checks_save_bridge(self):
        app = _load_app()
        report = Path(self.tmp) / "r.json"
        with mock.patch.dict(os.environ, {"SPC_LAB_DESKTOP": "0"}):
            self.assertEqual(app.self_test(str(report)), 0)
            self.assertEqual(os.environ["SPC_LAB_DESKTOP"], "0")          # 自检结束后环境还原
        steps = {s["name"]: s for s in json.loads(report.read_text("utf-8"))["steps"]}
        bridge = [n for n in steps if "保存" in n]
        self.assertGreaterEqual(len(bridge), 4, steps)
        self.assertTrue(all(steps[n]["ok"] for n in bridge))
        self.assertTrue(steps["保存兜底：写进下载文件夹的文件内容一致"]["detail"].endswith("自检.txt"))

    def test_bridge_check_fails_when_window_object_is_public(self):
        app = _load_app()
        app.WindowApi.window = None              # 模拟有人把窗口对象改成了公开属性（桥会接不上）
        try:
            steps = []
            app.save_bridge_check.__globals__["WindowApi"] = app.WindowApi
            httpd, thread, url = app.start_server(port=0, load_samples=False)
            try:
                with mock.patch.dict(os.environ, {"SPC_LAB_DESKTOP": "1", "SPC_LAB_DOWNLOADS": str(Path(self.tmp) / "dl")}):
                    ok = app.save_bridge_check(url, lambda n, o, d="": steps.append((n, o)) or o)
            finally:
                app.stop_server(httpd)
        finally:
            del app.WindowApi.window
        self.assertFalse(ok)
        self.assertFalse(steps[0][1])


class AutoSaveDefaultTests(_TmpHome):
    def test_new_user_on_old_user_off_with_note(self):
        from spc_lab.studio import library
        self.assertTrue(library.get_prefs()["auto_save_imports"])         # 新用户：打开
        self.assertNotIn("choice_needed", library.get_prefs())
        # 老用户：库里已经有自己保存的数据集、还没有这项设置
        shutil.rmtree(self.tmp)
        os.makedirs(self.tmp)
        from spc_lab.studio.store import STORE
        library.save_dataset(STORE.add("以前存的", {"y": np.zeros(3)}, "imported"))
        os.remove(os.path.join(self.tmp, "datasets", "preferences.json")) if os.path.exists(os.path.join(self.tmp, "datasets", "preferences.json")) else None
        p = library.get_prefs()
        self.assertFalse(p["auto_save_imports"])
        self.assertTrue(p["choice_needed"])
        self.assertFalse(library.get_prefs()["auto_save_imports"])        # 写进了文件，不会再变
        ds = STORE.add("新导入", {"y": np.zeros(3)}, "imported")
        self.assertFalse(library.auto_save_import(ds)["auto"])            # 没有替老用户自动保存
        p = library.prefs_api({"auto_save_imports": True})
        self.assertTrue(p["auto_save_imports"])
        self.assertNotIn("choice_needed", p)
        self.assertNotIn("choice_needed", library.get_prefs())


# ====================================================================== 控制图点数上限：不悄悄截断，能只画一段行
class ControlChartRowRangeTests(_TmpHome):
    def setUp(self):
        super().setUp()
        from spc_lab.studio.store import STORE
        STORE.clear()
        rng = np.random.default_rng(1)
        self.ds = STORE.add("一万行", {"x": rng.normal(10, 0.02, 10000), "stage": np.repeat([1.0, 2.0], 5000)}, "imported")

    def test_too_many_points_says_how_to_plot_part(self):
        from spc_lab.studio import cc_api
        from spc_lab.studio.api import InputError
        for chart in ("imr", "ewma", "cusum"):
            with self.assertRaises(InputError) as cm:
                cc_api.control_chart({"dataset": self.ds.id, "chart": chart, "column": "x"})
            msg = str(cm.exception)
            self.assertIn("10000 个点", msg)
            self.assertIn("最多画 5000 个点", msg)
            self.assertIn("没有替你截掉", msg)
            self.assertIn("第 5001 到第 10000 行", msg)
            self.assertEqual(cm.exception.field, "row_from")

    def test_row_range_plots_that_part_with_original_row_numbers(self):
        from spc_lab.studio import cc_api
        r = cc_api.control_chart({"dataset": self.ds.id, "chart": "imr", "column": "x", "row_from": 5001, "row_to": 10000})
        self.assertEqual(r["row_range"], {"from": 5001, "to": 10000, "of": 10000})
        xs = r["panels"][0]["x"]
        self.assertEqual(len(xs), 5000)
        self.assertEqual(str(xs[0]), "5001")
        self.assertEqual(str(xs[-1]), "10000")
        self.assertEqual((r["input"]["row_from"], r["input"]["row_to"]), (5001, 10000))   # 报告、项目里能重算
        # 只填一头
        r2 = cc_api.control_chart({"dataset": self.ds.id, "chart": "ewma", "column": "x", "row_from": 9001})
        self.assertEqual(len(r2["panels"][0]["x"]), 1000)
        # 和直接把这段数据单独拿来画，控制限一样（只是换了行，没有改算法）
        from spc_lab.studio.store import STORE
        part = STORE.add("后一半", {"x": self.ds.numeric("x")[5000:]}, "imported")
        r3 = cc_api.control_chart({"dataset": part.id, "chart": "imr", "column": "x"})
        self.assertEqual(r["panels"][0]["ucl"], r3["panels"][0]["ucl"])
        # 全部行等于不填
        r4 = cc_api.control_chart({"dataset": part.id, "chart": "imr", "column": "x", "row_from": 1, "row_to": 5000})
        self.assertNotIn("row_range", r4)

    def test_row_range_errors_and_stages(self):
        from spc_lab.studio import cc_api
        from spc_lab.studio.api import InputError
        with self.assertRaises(InputError) as cm:
            cc_api.control_chart({"dataset": self.ds.id, "chart": "imr", "column": "x", "row_from": 6000, "row_to": 10})
        self.assertEqual(cm.exception.field, "row_to")
        with self.assertRaises(InputError) as cm:
            cc_api.control_chart({"dataset": self.ds.id, "chart": "imr", "column": "x", "row_from": 20000})
        self.assertEqual(cm.exception.field, "row_from")
        r = cc_api.control_chart({"dataset": self.ds.id, "chart": "imr", "column": "x", "stage": "stage",
                                  "row_from": 4001, "row_to": 6000})
        self.assertEqual([s["n"] for s in r["stages"]], [1000, 1000])

    def test_frontend_sends_row_range_and_shows_note(self):
        html = (STATIC / "index.html").read_text("utf-8")
        js = (STATIC / "cc.js").read_text("utf-8")
        self.assertIn('id="ccRowFrom"', html)
        self.assertIn('id="ccRowTo"', html)
        self.assertIn("req.row_from = rf", js)
        self.assertIn("req.row_to = rt", js)
        self.assertIn("r.row_range", js)


# ====================================================================== 报错带字段名：收起的面板里的框也能展开、定位（φ = 2）
class FieldNameKeptTests(_TmpHome):
    def test_path_phi_error_has_field(self):
        from spc_lab.studio import api
        with self.assertRaises(api.InputError) as cm:
            api.path_demo({"process": {"model": "ar1", "phi": 2}})
        self.assertEqual(cm.exception.field, "phi")
        self.assertIn("自相关系数 φ", str(cm.exception))

    def test_no_wrapper_drops_field(self):
        import re as _re
        studio = STATIC.parent
        for f in studio.glob("*.py"):
            src = f.read_text("utf-8")
            self.assertIsNone(_re.search(r"except \(?ValueError[^\n]*\n\s*raise InputError\(str\(e\)\)\n", src), f.name)

    def test_background_job_error_keeps_field_and_hides_internal_text(self):
        from spc_lab.studio import jobs
        j = jobs.start({"kind": "path", "payload": {"process": {"model": "ar1", "phi": 2}}})
        st = jobs.wait(j["job_id"], 30) if hasattr(jobs, "wait") else None
        if st is None:
            t0 = time.time()
            while True:
                st = jobs.status({"job_id": j["job_id"]})
                if st["state"] in ("done", "error", "cancelled") or time.time() - t0 > 30:
                    break
                time.sleep(0.05)
        self.assertEqual(st["state"], "error")
        self.assertEqual(st["field"], "phi")
        # 程序错误：网页只看到中文说明和编号，不露英文异常原文
        jobs.EXTRA_KINDS["rcperf_boom"] = lambda req: (_ for _ in ()).throw(ZeroDivisionError("no_such_key_abc"))
        try:
            with self.assertLogs(level="ERROR"):
                j = jobs.start({"kind": "rcperf_boom", "payload": {}})
                t0 = time.time()
                while True:
                    st = jobs.status({"job_id": j["job_id"]})
                    if st["state"] in ("done", "error", "cancelled") or time.time() - t0 > 30:
                        break
                    time.sleep(0.05)
        finally:
            jobs.EXTRA_KINDS.pop("rcperf_boom", None)
        self.assertEqual(st["state"], "error")
        self.assertNotIn("ZeroDivisionError", st["error"])
        self.assertNotIn("no_such_key_abc", st["error"])
        self.assertIn("编号", st["error"])
        self.assertNotIn("field", st)


@unittest.skipUnless(HAVE_NODE, "需要 node")
class FieldRevealUiTests(unittest.TestCase):
    def test_job_error_field_and_label_fallback_expand_collapsed_panel(self):
        r = run_ui(r"""
(async () => {
const out = {};
if (typeof window.addEventListener !== "function") window.addEventListener = () => {};
if (typeof document.addEventListener !== "function") document.addEventListener = () => {};
loadLoose(["jobs.js"]);
global.fetch = (url, opt) => {
  const j = url === "/api/jobs/start" ? { job_id: "j1", state: "queued" }
    : { job_id: "j1", state: "error", error: "自相关系数 φ 须在 -0.99–0.99 之间", code: 400, field: "phi" };
  return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(j) });
};
try { await runJob("path", "/api/path", {}, null); } catch (e) { out.field = e.field; out.msg = e.message; }
// 收起的面板里的 φ 框：报错不带字段名时按界面标签括号里的说明（自相关系数）找到它
const P = page("sim", [["length", "序列长度", "300"]], "runPath", "pathMsg", "pathOut");
const left = P.sec.querySelector(".grid2").children[0];
const p2 = el("div", { class: "panel" }); p2.append(el("h2", {}, "2. 过程"));
const d = el("div"); const inp = el("input", { id: "phi", type: "number" }); d.append(el("label", { for: "phi" }, "φ（自相关系数）"), inp); p2.append(d);
left.append(p2);
makeCollapsible(p2, { header: p2.firstElementChild, open: false });
out.before = p2.classList.contains("pu-collapsed");
P.btn.onclick = () => { busy(P.btn, P.msg, "x"); const e = new Error("自相关系数 φ 须在 -0.99–0.99 之间"); setTimeout(() => fail(P.btn, P.msg, e), 0); };
P.btn.click(); await settle();
out.after = p2.classList.contains("pu-collapsed");
out.focused = document.activeElement === inp;
out.bad = inp.classList.contains("rs-badfield");
console.log(JSON.stringify(out));
})().catch(e => { console.error(e.stack); process.exit(1); });
""")
        self.assertEqual(r["field"], "phi")
        self.assertIn("自相关系数", r["msg"])
        self.assertTrue(r["before"])
        self.assertFalse(r["after"])
        self.assertTrue(r["focused"])
        self.assertTrue(r["bad"])


# ====================================================================== 上传超过 25 MB：先看大小，说清楚
@unittest.skipUnless(HAVE_NODE, "需要 node")
class UploadSizeUiTests(unittest.TestCase):
    def test_size_checked_before_upload(self):
        from spc_lab.studio import importer
        js = (STATIC / "data.js").read_text("utf-8")
        self.assertIn(f"const UPLOAD_MAX = {importer.MAX_UPLOAD // (1024 * 1024)} * 1024 * 1024;", js)
        r = run_ui(r"""
(async () => {
const out = {};
{ const src = fs.readFileSync(dir + "/data.js", "utf8"); const a = src.indexOf("const UPLOAD_MAX"), b = src.indexOf('$("file").onchange');
  vm.runInThisContext("const dpEn = () => false;\n" + src.slice(a, b) + "\nglobal.dpUploadSizeError = dpUploadSizeError; global.dpUploadNetError = dpUploadNetError;"); }
out.big = dpUploadSizeError({ name: "大.csv", size: 27 * 1024 * 1024 });
out.empty = dpUploadSizeError({ name: "空.csv", size: 0 });
out.ok = dpUploadSizeError({ name: "小.csv", size: 1024 * 1024 });
out.edge = dpUploadSizeError({ name: "刚好.csv", size: 25 * 1024 * 1024 });
out.net = dpUploadNetError({ name: "x.csv" });
console.log(JSON.stringify(out));
})().catch(e => { console.error(e.stack); process.exit(1); });
""")
        self.assertIn("27.0 MB", r["big"])
        self.assertIn("超过了导入上限 25 MB", r["big"])
        self.assertIn("拆成几个文件", r["big"])
        self.assertIn("是空的", r["empty"])
        self.assertIsNone(r["ok"])
        self.assertIsNone(r["edge"])
        self.assertIn("25 MB", r["net"])
        self.assertNotIn("fetch", r["net"].lower())
        onchange = js[js.index('$("file").onchange'):js.index('["sheet", "skip", "hasHeader"]')]
        self.assertLess(onchange.index("dpUploadSizeError(f)"), onchange.index('fetch("/api/data/upload"'))


# ====================================================================== 其余：后台任务、图名、导出结果、目录、报错用语
class MiscPerfStateTests(_TmpHome):
    def test_ml_monitor_and_path_are_background_jobs(self):
        from spc_lab.studio import jobs, ml_api
        self.assertIs(jobs._kind_fn("ml_monitor"), ml_api.ml_monitor)
        self.assertIn('runJob("ml_monitor", "/api/ml/monitor"', (STATIC / "mlcc.js").read_text("utf-8"))
        self.assertIn('runJob("path", "/api/path"', (STATIC / "sim.js").read_text("utf-8"))

    def test_ml_monitor_reports_progress(self):
        from spc_lab.studio import jobs
        from spc_lab.studio.store import STORE
        rng = np.random.default_rng(3)
        ds = STORE.add("三变量", {"a": rng.normal(size=400), "b": rng.normal(size=400), "c": rng.normal(size=400)}, "imported")
        seen = []
        from spc_lab.engine import jobctl

        class Tok:
            cancelled = False
            detail = None

            def set_progress(self, f, m=None):
                seen.append(m)
        with jobctl.use(Tok()):
            jobs._kind_fn("ml_monitor")({"dataset": ds.id, "columns": ["a", "b", "c"], "method": "knn", "phase1": 200,
                                         "n_paths": 200})
        self.assertIn("训练模型", seen)
        self.assertIn("用自助法定控制限", seen)

    def test_path_and_sweep_interpretation_use_display_names(self):
        from spc_lab.studio import api
        from spc_lab.studio.sweep import sweep_api
        charts = [{"type": "shewhart"}, {"type": "ewma", "lam": 0.1}, {"type": "cusum", "k": 0.5}]
        r = api.path_demo({"charts": charts, "length": 150, "n_cal": 300, "fault": {"type": "mean_shift", "tau": 50, "delta": 1.5}})
        zh = json.dumps(r["interpretation"]["zh"], ensure_ascii=False)
        self.assertNotIn("lambda=", zh)
        self.assertIn("EWMA（λ=0.1）", zh)
        self.assertEqual(r["charts"][1]["display"], "EWMA（λ=0.1）")
        self.assertTrue(r["charts"][1]["name"].startswith("EWMA("))          # 内部名不变（CSV 表头等仍用它）
        s = sweep_api({"charts": charts, "fault": {"type": "mean_shift"}, "deltas": [0.5, 1.0], "precision": "fast",
                       "n_runs": 300, "max_runs": 1200, "n_oc": 300, "seed": 3})
        zh = json.dumps(s["interpretation"]["zh"], ensure_ascii=False)
        self.assertNotIn("lambda=", zh)
        self.assertNotIn("CUSUM(k=", zh)
        self.assertTrue(any(b.get("best", "").startswith(("EWMA(", "CUSUM(", "Shewhart")) for b in s["best"] if b.get("best")))

    def test_tolerance_method_error_in_plain_words(self):
        from spc_lab.stats import StatsError
        from spc_lab.stats.tolerance import tolerance_interval as tolerance_intervals
        x = np.random.default_rng(1).normal(size=30)
        with self.assertRaises(StatsError) as cm:
            tolerance_intervals(x, method="nonparametric")
        self.assertNotIn("exact", str(cm.exception))
        self.assertIn("Howe 近似", str(cm.exception))
        with self.assertRaises(StatsError) as cm:
            tolerance_intervals(x, sides="both")
        self.assertNotIn("lower", str(cm.exception))

    def test_catalog_uses_post(self):
        from spc_lab.studio import server
        js = (STATIC / "data.js").read_text("utf-8")
        self.assertIn('post("/api/data/catalog", {})', js)
        self.assertNotIn('getJSON("/api/data/catalog")', js)
        self.assertIn("/api/data/catalog", server.ROUTES)


@unittest.skipUnless(HAVE_NODE, "需要 node")
class RoadmapExportResultUiTests(unittest.TestCase):
    def test_says_exported_only_when_saved(self):
        r = run_ui(r"""
(async () => {
const out = { msgs: [] };
let next = { ok: false, cancelled: true, name: "a.drawio" };
global.saveFile = async (blob, name, opts) => Object.assign({ name }, next);
global.saveResultText = (r) => r.cancelled ? "已取消保存，没有写入文件。" : r.ok ? "已保存到：" + (r.path || r.name) : "文件没有存成：" + r.error;
global.post = async () => ({ base64: "", mime: "text/xml", filename: "a.drawio" });
global.RM = { state: { title: "t", nodes: [{ id: "n1" }] } };
global.rmT = (s) => s; global.rmB64Blob = () => new Blob([""]);
global.rmMsg = (t, c) => out.msgs.push([t, c || ""]);
{ const src = fs.readFileSync(dir + "/roadmap.js", "utf8"); const a = src.indexOf("// 保存文件并返回保存结果"), b = src.indexOf("async function rmPng");
  vm.runInThisContext(src.slice(a, b) + "\nglobal.rmExport = rmExport;"); }
await rmExport("drawio", null);
next = { ok: false, error: "磁盘满了" };
await rmExport("pptx", null);
next = { ok: true, path: "/x/a.drawio", mode: "dialog" };
await rmExport("drawio", null);
console.log(JSON.stringify(out));
})().catch(e => { console.error(e.stack); process.exit(1); });
""")
        m = r["msgs"]
        self.assertEqual(m[0], ["已取消保存，没有写入文件。", ""])
        self.assertEqual(m[1][1], "err")
        self.assertNotIn("已导出", m[0][0] + m[1][0])
        self.assertIn("已导出 draw.io", m[2][0])
        self.assertIn("/x/a.drawio", m[2][0])
        self.assertEqual(m[2][1], "ok")


if __name__ == "__main__":
    unittest.main()
