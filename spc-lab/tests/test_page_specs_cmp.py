"""AI 操作页面：多图对比与故障定位、校准与偏移扫描、生成论文图、控制图优化设计四页的参数清单（page_specs/g_cmp.py）。

每个工具测：补默认值（等于页面刚打开时的值）、超出常用范围的提醒、没法算的值拒绝、页面填不了的设置（drivable）、
用真的计算函数算一份结果喂给 summarize（那句话里的数字和结果一致）、页面请求和要求的参数核对（check）。
最后用一个“假窗口”像页面那样走后台任务接口，看服务器记下的结果能交回给调用方。
真实浏览器里的填表、点运行在 tests_e2e/test_drive_cmp.py。"""
import copy
import re
import threading
import time
import unittest

from spc_lab.studio import page_drive as PD
from spc_lab.studio.page_specs import g_cmp as G

from tests.test_page_drive import DriveBase, http


def R(tool, args):
    return PD.resolve(tool, args)


def names(r):
    return [u["name"] for u in r["defaults_used"]]


def sweep_page_request(p):
    """像 sweep.js 的 sweepRequest() 那样，从填好的页面读出请求（偏移量写成起点、终点、步长）。"""
    g = p.get("grid") or G.sweep_grid(p["deltas"])
    f = dict(p["fault"])
    f.setdefault("drift_period", 50)
    return {"process": dict({"model": "iid", "phi": 0.5, "noise": "normal", "df": 5, "gamma_shape": 2, "lognorm_sigma": 0.5,
                             "dim": 1, "corr": 0.5, "corr_type": "equi", "shift_dir": "first"}, **p["process"]),
            "charts": [dict({"lambda": 0.1, "limits": "steady", "k": 0.5, "residual": False}, **c) for c in p["charts"]],
            "seed": p["seed"], "fault": f, "target_arl0": p["target_arl0"], "rel_tol": p["rel_tol"], "method": p["method"],
            "precision": p["precision"], "steady": p.get("steady", "conditional"), "grid": g}


# ====================================================================== 校准与偏移扫描
class SweepTests(unittest.TestCase):
    def test_defaults_are_the_page_defaults(self):
        r = R("arl_sweep", {"charts": [{"type": "ewma"}], "fault": {"type": "mean_shift"}})
        p = r["params"]
        self.assertEqual(p["target_arl0"], 370)            # swTarget 单变量 370
        self.assertEqual(p["rel_tol"], 0.05)               # swTol 5（%）
        self.assertEqual(p["method"], "mc_bisect")
        self.assertEqual(p["precision"], "std")            # swPrecision 缺省“标准”
        self.assertEqual(p["grid"], {"start": 0.0, "stop": 3.0, "step": 0.25})
        self.assertEqual(p["fault"]["tau"], 1)             # swTau 缺省“τ = 1：零状态 ARL”
        self.assertEqual(p["seed"], 20261212)              # “单条路径与 ARL”页的种子
        self.assertEqual(p["charts"], [{"type": "ewma", "lambda": 0.1, "limits": "steady"}])
        self.assertEqual(p["process"], {"model": "iid", "noise": "normal", "dim": 1})
        n = names(r)
        for k in ("target_arl0", "grid.start", "seed", "charts[0].lambda", "fault.tau", "method"):
            self.assertIn(k, n)
        self.assertNotIn("steady", n)                       # τ = 1 时用不到口径
        self.assertNotIn("process.phi", n)                  # 独立同分布用不到 φ
        self.assertNotIn("fault.type", n)                   # 用户说了的不算默认值

    def test_multivariate_target_and_charts_default(self):
        r = R("arl_sweep", {"charts": [{"type": "library", "method": "mewma"}], "fault": {"type": "mean_shift", "tau": 60},
                            "process": {"dim": 3}})
        p = r["params"]
        self.assertEqual(p["target_arl0"], 200)
        self.assertEqual(p["steady"], "conditional")
        self.assertEqual(p["charts"][0]["params"], {"lam": 0.1, "limits": "steady"})   # 库方法的参数按库里的默认值
        self.assertEqual(p["process"]["corr"], 0.5)
        self.assertIn("charts[0].params", names(r))
        r2 = R("arl_sweep", {"fault": {"type": "mean_shift"}})
        self.assertEqual(len(r2["params"]["charts"]), 3)       # 没给控制图：页面预设的三张
        self.assertIn("charts", names(r2))
        self.assertNotIn("charts[1].lambda", names(r2))

    def test_warn_and_hard(self):
        r = R("arl_sweep", {"charts": [{"type": "ewma", "lambda": 0.5}], "fault": {"type": "mean_shift"}, "rel_tol": 0.2,
                            "target_arl0": 30})
        self.assertEqual(r["params"]["charts"][0]["lambda"], 0.5)
        self.assertEqual(len(r["warnings"]), 3, r["warnings"])
        self.assertTrue(all("超出常用范围" in w for w in r["warnings"]))
        for bad, word in (({"target_arl0": 5}, "ARL₀"), ({"charts": [{"type": "ewma", "lambda": 1.5}]}, "λ"),
                          ({"fault": {"type": "none"}}, "故障"), ({"fault": {"type": "bogus"}}, "故障类型"),
                          ({"grid": {"start": 2, "stop": 1, "step": 0.5}}, "终点"), ({"steady": "cyclic"}, "循环稳态"),
                          ({"grid": {"start": 0, "stop": 3, "step": 0.01}}, "最多 40"),
                          ({"charts": [{"type": "ewma", "residual": True}]}, "残差"),
                          ({"charts": [{"type": "library", "method": "mewma", "params": {"lam": 2}}]}, "没法计算"),
                          ({"charts": [{"type": "library", "method": "mewma", "params": {"foo": 1}}]}, "没有参数")):
            args = {"charts": [{"type": "ewma"}], "fault": {"type": "mean_shift"}, **bad}
            with self.assertRaises(PD.PageInputError, msg=str(bad)) as c:
                R("arl_sweep", args)
            self.assertIn(word, str(c.exception))

    def test_drivable(self):
        base = {"charts": [{"type": "ewma"}], "fault": {"type": "mean_shift"}}
        self.assertIsNone(PD.drivable("arl_sweep", R("arl_sweep", base)["params"]))
        self.assertIsNone(PD.drivable("arl_sweep", R("arl_sweep", {**base, "deltas": [0.5, 1, 1.5, 2]})["params"]))
        self.assertIn("等间隔", PD.drivable("arl_sweep", R("arl_sweep", {**base, "deltas": [0.5, 1, 3]})["params"]))
        self.assertIn("n_oc", PD.drivable("arl_sweep", R("arl_sweep", {**base, "n_oc": 800})["params"]))
        self.assertIn("headstart", PD.drivable("arl_sweep", R("arl_sweep", {**base, "charts": [{"type": "cusum", "headstart": 2}]})["params"]))
        self.assertIn("ar_order", PD.drivable("arl_sweep", R("arl_sweep", {**base, "process": {"ar_order": 2}})["params"]))
        self.assertIn("phi_new", PD.drivable("arl_sweep", R("arl_sweep", {**base, "fault": {"type": "mean_shift", "phi_new": 0.3}})["params"]))
        self.assertEqual(G.sweep_grid([0.5, 1, 1.5]), {"start": 0.5, "stop": 1.5, "step": 0.5})
        self.assertEqual(G.sweep_grid([0, 1, 2, 3]), {"start": 0.0, "stop": 3.0, "step": 1.0})
        self.assertIsNone(G.sweep_grid([0.25, 1, 2]))

    def test_summary_matches_the_real_sweep(self):
        from spc_lab.studio import sweep
        r = R("arl_sweep", {"charts": [{"type": "ewma", "lambda": 0.2}, {"type": "cusum"}], "fault": {"type": "mean_shift"},
                            "method": "markov_chain", "precision": "fast", "target_arl0": 150, "deltas": [0.5, 1, 1.5, 2]})
        req = sweep_page_request(r["params"])
        self.assertEqual(PD.verify("arl_sweep", r["params"], req), [])
        res = sweep.sweep_api(req)
        out, line = PD.summarize("arl_sweep", req, res)
        self.assertIn("校准与偏移扫描", line)
        self.assertIn("ARL₀ 150", line)
        for c in res["charts"]:
            self.assertIn(f"h={G._v(c['h'], 4)}", line)
            self.assertIn(f"验证 ARL₀ {G._v(c['calibration']['arl0'], 4)}", line)
        j = res["deltas"].index(1.0)
        best = res["best"][j]["best"]
        val = next(x["arl"] for c in res["charts"] if c["name"] == best for x in c["rows"] if x["delta"] == 1.0)
        bname = next(c["display"] for c in res["charts"] if c["name"] == best)
        self.assertIn(f"δ=1 时 ARL 最小的是 {bname}（{G._v(val)}）", line)
        self.assertIn("扫描了 4 个偏移", line)
        self.assertEqual(out["deltas"], [0.0, 0.5, 1.0, 1.5, 2.0])
        self.assertNotIn("curves", out)

    def test_check_finds_differences(self):
        r = R("arl_sweep", {"charts": [{"type": "ewma"}], "fault": {"type": "mean_shift"}, "deltas": [0.5, 1, 1.5]})
        req = sweep_page_request(r["params"])
        self.assertEqual(PD.verify("arl_sweep", r["params"], req), [])
        bad = copy.deepcopy(req)
        bad["seed"] = 7
        bad["grid"]["stop"] = 2.0
        bad["charts"][0]["lambda"] = 0.3
        out = PD.verify("arl_sweep", r["params"], bad)
        self.assertEqual(len(out), 3, out)


# ====================================================================== 多图对比与故障定位
TPL = None


def causal_template():
    global TPL
    if TPL is None:
        from spc_lab.studio import causal_api
        TPL = causal_api.causal_templates({})["templates"][0]
    return TPL


class CompareTests(unittest.TestCase):
    def test_simulation_defaults(self):
        r = R("compare_charts", {"mode": "simulation"})
        p = r["params"]
        self.assertEqual(p["fault"], {"type": "mean_shift", "tau": 100, "deltas": G.CMP_DELTAS})   # τ 来自“单条路径与 ARL”页
        self.assertEqual((p["n_cal"], p["n_val"], p["n_oc"]), (2000, 2000, 1000))               # cmpPrec 缺省“快速试算”
        self.assertEqual(p["window"], 10)
        self.assertEqual(p["target_arl0"], 370)
        self.assertNotIn("n_loc", p)                                                            # 单变量用不到定位
        self.assertEqual(len(p["charts"]), 3)
        self.assertIn("fault.deltas", names(r))
        r2 = R("compare_charts", {"process": {"dim": 3}, "charts": [{"type": "library", "method": "hotelling_t2"}]})
        self.assertEqual(r2["params"]["n_loc"], 100)
        self.assertEqual(r2["params"]["loc_method"], "conditional")
        self.assertEqual(r2["params"]["target_arl0"], 200)

    def test_causal_defaults(self):
        t = causal_template()
        r = R("compare_charts", {"causal": {"text": t["text"]}, "charts": [{"type": "library", "method": "hotelling_t2"}]})
        p = r["params"]
        self.assertEqual(p["fault"]["tau"], 1)             # cmpCsTau 缺省 1
        self.assertEqual(p["fault"]["mode"], "propagate")
        self.assertEqual(p["fault"]["type"], "mean_shift")
        self.assertNotIn("process", p)                     # 因果模型当作过程：用不到“单条路径与 ARL”页的过程
        self.assertEqual(p["target_arl0"], 200)            # 监控全部变量（多于 1 个）
        r1 = R("compare_charts", {"causal": {"text": t["text"], "columns": [t["fault"]["root"]]}, "fault": {"type": "drift"}})
        self.assertEqual(r1["params"]["target_arl0"], 370)
        self.assertEqual(r1["params"]["fault"]["period"], 50)
        with self.assertRaises(PD.PageInputError):
            R("compare_charts", {"causal": {"text": t["text"]}, "fault": {"type": "sawtooth"}})
        self.assertIn("prob", PD.drivable("compare_charts", R("compare_charts", {"causal": {"text": t["text"]},
                                                                                 "fault": {"type": "spike", "prob": 0.1}})["params"]))
        self.assertIn("burn_in", PD.drivable("compare_charts", R("compare_charts", {"causal": {"text": t["text"], "burn_in": 50}})["params"]))

    def test_labeled_defaults_and_hard(self):
        r = R("compare_charts", {"mode": "labeled", "dataset": "d1", "columns": ["x"], "label": "fault"})
        p = r["params"]
        self.assertEqual(p["target_arl0"], 370)
        self.assertEqual(p["calibration"], "simulated")
        self.assertNotIn("block", p)
        self.assertNotIn("window", p)
        self.assertNotIn("fault", p)
        r2 = R("compare_charts", {"mode": "labeled", "dataset": "d1", "columns": ["a", "b"], "label": "f", "calibration": "reference",
                                  "reference": {"datasets": ["d2"]}, "drift": {"columns": ["a"]}})
        p2 = r2["params"]
        self.assertEqual(p2["target_arl0"], 200)
        self.assertEqual(p2["block"], 1)
        self.assertEqual(p2["reference"], {"datasets": ["d2"], "standardize": "own", "normal_only": True})
        self.assertEqual(p2["drift"], {"columns": ["a"], "time_constant": 300, "guard": 60, "clip": 3})
        for bad in ({"columns": ["x", "fault"], "label": "fault"}, {"columns": [], "label": "fault"}, {"columns": ["x"]},
                    {"columns": ["x"], "label": "f", "drift": {"columns": ["y"]}}, {"columns": ["x"], "label": "f", "block": 0.5,
                                                                                  "calibration": "empirical"}):
            with self.assertRaises(PD.PageInputError, msg=str(bad)):
                R("compare_charts", {"mode": "labeled", "dataset": "d1", **bad})
        self.assertIn("校准重复次数", PD.drivable("compare_charts", R("compare_charts", {"mode": "labeled", "dataset": "d1",
                                                                                     "columns": ["x"], "label": "f", "n_cal": 500})["params"]))
        self.assertIn("不是“用样本外参考数据", PD.drivable("compare_charts", R("compare_charts", {
            "mode": "labeled", "dataset": "d1", "columns": ["x"], "label": "f", "reference": {"datasets": ["d2"]}})["params"]))

    def test_warn_hard_and_sizes(self):
        r = R("compare_charts", {"target_arl0": 40, "fault": {"deltas": [1, 2]}})
        self.assertTrue(any("ARL₀" in w and "超出常用范围" in w for w in r["warnings"]))
        for bad in ({"fault": {"deltas": list(range(1, 14))}}, {"window": 0}, {"fault": {"deltas": ["a"]}}, {"target_arl0": 3000},
                    {"charts": [{"type": "ewma"}] * 9}, {"fault": {"type": "none"}}, {"mode": "other"}):
            with self.assertRaises(PD.PageInputError, msg=str(bad)):
                R("compare_charts", bad)
        self.assertIsNone(PD.drivable("compare_charts", R("compare_charts", {"n_cal": 5000, "n_val": 5000, "n_oc": 3000})["params"]))
        self.assertIn("三档", PD.drivable("compare_charts", R("compare_charts", {"n_oc": 500})["params"]))
        self.assertIn("控制变量", PD.drivable("compare_charts", R("compare_charts", {"control_variate": True})["params"]))

    def test_simulation_summary_matches_the_real_comparison(self):
        from spc_lab.studio import compare
        r = R("compare_charts", {"charts": [{"type": "ewma", "lambda": 0.2}, {"type": "shewhart"}], "target_arl0": 100,
                                 "fault": {"deltas": [0.5, 1, 2], "tau": 1}})
        req = dict(r["params"], process=dict(r["params"]["process"], phi=0.5, df=5), loc_method="conditional", n_loc=100)
        self.assertEqual(PD.verify("compare_charts", r["params"], req), [])
        res = compare.compare_api(req)
        out, line = PD.summarize("compare_charts", req, res)
        self.assertIn("多图对比与故障定位", line)
        self.assertIn("目标 ARL₀ 100", line)
        for x in res["results"]:
            self.assertIn(f"{x['display']} {G._v(x['arl0'], 4)}", line)
        for b in res["best"]:
            nm = next(x["display"] for x in res["results"] if x["name"] == b["best"])
            v = next(o["arl"] for x in res["results"] if x["name"] == b["best"] for o in x["oc"] if o["delta"] == b["delta"])
            self.assertIn(f"δ={PD._fmt(b['delta'])} 时最快的是 {nm}（ARL₁ {G._v(v)}）", line)
        self.assertEqual(out["results"][0]["arl0"], res["results"][0]["arl0"])

    def test_labeled_summary_matches_the_real_comparison(self):
        from spc_lab.studio import compare, samples
        from spc_lab.studio.store import STORE
        samples._labeled_mv()
        ds = next(d for d in STORE.list() if d["name"].startswith("示例（模拟）：三变量过程"))["id"]
        r = R("compare_charts", {"mode": "labeled", "dataset": ds, "columns": ["temperature"], "label": "fault", "normal": "0",
                                 "target_arl0": 100, "charts": [{"type": "ewma", "lambda": 0.2}]})
        req = dict(r["params"], charts=[{"type": "ewma", "lambda": 0.2, "limits": "steady", "k": 0.5, "residual": False}],
                   cause_column="cause")
        self.assertEqual(PD.verify("compare_charts", r["params"], req), [])
        res = compare.compare_api(req)
        out, line = PD.summarize("compare_charts", req, res)
        x = res["results"][0]
        self.assertIn(f"第一阶段 {res['phase1']} 行，{res['n_segments']} 段故障", line)
        self.assertIn(f"检出 {x['segments_detected']}/{x['n_segments']} 段", line)
        self.assertIn(f"误报 {x['false_alarms']} 次", line)
        if x.get("mean_delay") is not None:
            self.assertIn(f"平均延迟 {G._v(x['mean_delay'])}", line)
        self.assertNotIn("stats", out)

    def test_check_order_free_and_causal_text(self):
        r = R("compare_charts", {"mode": "labeled", "dataset": "d1", "columns": ["b", "a"], "label": "f"})
        req = dict(r["params"], columns=["a", "b"])
        self.assertEqual(PD.verify("compare_charts", r["params"], req), [])
        req["columns"] = ["a"]
        self.assertTrue(PD.verify("compare_charts", r["params"], req))
        t = causal_template()
        rc = R("compare_charts", {"causal": {"text": "  " + t["text"].replace("\n", "\n  ") + "\n"}, "fault": {"root": t["fault"]["root"]}})
        req = copy.deepcopy(rc["params"])
        req["causal"]["text"] = t["text"]
        self.assertEqual(PD.verify("compare_charts", rc["params"], req), [])
        req["fault"]["root"] = "nope"
        self.assertTrue(any("根因" in x for x in PD.verify("compare_charts", rc["params"], req)))


# ====================================================================== 生成论文图
class SimFigTests(unittest.TestCase):
    def test_defaults(self):
        r = R("sim_figures", {"charts": [{"type": "ewma"}]})
        p = r["params"]
        self.assertEqual(p["figures"], ["arl", "rldist", "delay", "calib"])     # simfigs.js DEFAULT_ON
        self.assertEqual(p["precision"], "fast")
        self.assertEqual(p["fault"], {"type": "mean_shift", "tau": 100})
        self.assertEqual(p["delay"], {"taus": [1, 25, 50, 100, 200], "delta": 1.0})
        self.assertEqual(p["rl_delta"], 1.0)
        self.assertNotIn("heatmap", p)
        self.assertNotIn("deltas", p)                                           # 空着：用后端默认
        r2 = R("sim_figures", {"charts": [{"type": "ewma"}], "figures": ["heatmap", "tuning", "mv"], "process": {"dim": 2}})
        self.assertEqual(r2["params"]["heatmap"], {"mode": "lambda_delta"})
        self.assertEqual(r2["params"]["tuning"], {"param": "lambda"})
        self.assertEqual(r2["params"]["mv"], {"delta": 1.0})
        r3 = R("sim_figures", {"charts": [{"type": "ewma"}], "figures": ["delay", "mv"], "delay": {"delta": 2}, "process": {"dim": 2}})
        self.assertEqual(r3["params"]["mv"]["delta"], 2)                       # 两张图共用一个 δ 框
        self.assertNotIn("mv.delta", names(r3))

    def test_warn_hard_drivable(self):
        r = R("sim_figures", {"charts": [{"type": "ewma"}], "figures": ["mv"]})
        self.assertTrue(any("多元图" in w for w in r["warnings"]))
        for bad in ({"figures": ["path"]}, {"precision": "max"}, {"rl_delta": 20}, {"delay": {"taus": [0]}},
                    {"delay": {"taus": [1.5]}}, {"deltas": [11]}):
            with self.assertRaises(PD.PageInputError, msg=str(bad)):
                R("sim_figures", {"charts": [{"type": "ewma"}], **bad})
        dr = lambda a: PD.drivable("sim_figures", R("sim_figures", {"charts": [{"type": "ewma"}], **a})["params"])   # noqa: E731
        self.assertIsNone(dr({}))
        self.assertIn("自定义网格", dr({"figures": ["heatmap"], "heatmap": {"mode": "k_delta", "values": [0.5, 1]}}))
        self.assertIn("共用一个 δ", dr({"figures": ["delay", "mv"], "delay": {"delta": 1}, "mv": {"delta": 2}, "process": {"dim": 2}}))
        self.assertIn("控制限", dr({"hs": {"EWMA": 2.8}}))

    def test_summary_and_check_with_real_figures(self):
        from spc_lab.studio import simfigs
        r = R("sim_figures", {"charts": [{"type": "ewma", "lambda": 0.2}, {"type": "cusum"}], "target_arl0": 100,
                              "figures": ["arl", "tuning"], "deltas": [0, 0.5, 1, 2], "fault": {"tau": 1}})
        p = r["params"]
        req = dict(p, fault=dict(p["fault"], drift_period=50, delta=0.5), heatmap={"mode": "lambda_delta"},
                   tuning={"param": "lambda"}, rl_delta=1, delay={"taus": [1, 25, 50, 100, 200], "delta": 1}, mv={"delta": 1},
                   hs={})
        self.assertEqual(PD.verify("sim_figures", p, req), [])
        res = simfigs.simfigs_api(req)
        out, line = PD.summarize("sim_figures", req, res)
        self.assertIn("生成论文图", line)
        self.assertIn("2 种图", line)
        for c in res["charts"]:
            self.assertIn(f"h={G._v(c['h'], 4)}", line)
        cs = res["figures"]["arl"]["charts"]
        j = res["figures"]["arl"]["deltas"].index(1.0)
        v, i = min((x["rows"][j]["arl"], k) for k, x in enumerate(cs))
        self.assertIn(f"δ=1 时 ARL₁ 最小的是 {['EWMA（λ=0.2）', 'CUSUM（k=0.5）'][i]}（{G._v(v)}）", line)
        for b in res["figures"]["tuning"]["best"]:
            self.assertIn(f"δ={PD._fmt(b['delta'])} 时 λ={PD._fmt(b['value'])}", line)
        bad = dict(req, figures=["arl"], precision="std")
        self.assertEqual(len(PD.verify("sim_figures", p, bad)), 2)


# ====================================================================== 控制图优化设计
class OptTests(unittest.TestCase):
    def test_defaults(self):
        r = R("optimize_design", {})
        p = r["params"]
        self.assertEqual(p, {"problem": "statistical", "chart": "ewma", "delta": 1.0, "arl0": 370.0, "budget": 400, "seed": 1,
                             "methods": ["ga", "pso", "sa", "grid", "bo"]})       # 页面默认勾选 ga、pso、sa、grid、bo
        e = R("optimize_design", {"problem": "economic", "params": {"C1": 80}})["params"]
        self.assertEqual(e["econ_chart"], "xbar")
        self.assertEqual(e["n_max"], 30)
        self.assertEqual(e["params"], dict(G.OPT_ECON_DEFAULT, C1=80))
        self.assertNotIn("delta", e)

    def test_warn_hard_drivable(self):
        r = R("optimize_design", {"delta": 4, "arl0": 50})
        self.assertEqual(len(r["warnings"]), 2, r["warnings"])
        for bad in ({"delta": 6}, {"arl0": 10}, {"budget": 2000}, {"bounds1": [0.5, 0.1]}, {"methods": ["nelder"]},
                    {"delta_hi": 0.5}, {"problem": "economic", "params": {"theta": -1}}, {"problem": "economic", "params": {"zz": 1}},
                    {"problem": "economic", "params": {"gamma1": 2}}, {"problem": "economic", "n_max": 1}):
            with self.assertRaises(PD.PageInputError, msg=str(bad)):
                R("optimize_design", bad)
        self.assertIsNone(PD.drivable("optimize_design", R("optimize_design", {"problem": "economic", "budget": 3000})["params"]))
        dr = lambda a: PD.drivable("optimize_design", R("optimize_design", a)["params"])   # noqa: E731
        self.assertIsNone(dr({"verify": 2000}))
        self.assertIn("2000", dr({"verify": 500}))
        self.assertIn("经济设计", dr({"n_max": 20}))
        self.assertIn("bounds1", dr({"problem": "economic", "bounds1": [0.1, 0.5]}))
        self.assertIn("L_range", dr({"problem": "economic", "econ_chart": "ewma", "L_range": [2, 3]}))

    def test_summaries_with_real_optimization(self):
        from spc_lab.studio import analysis
        r = R("optimize_design", {"methods": ["ga", "grid"], "budget": 100, "delta": 0.75})
        req = dict(r["params"])
        self.assertEqual(PD.verify("optimize_design", r["params"], req), [])
        res = analysis.optimize(req)
        out, line = PD.summarize("optimize_design", req, res)
        b = res["best"]
        self.assertIn("EWMA 统计设计（δ=0.75，ARL₀ ≥ 370）", line)
        self.assertIn(f"λ = {G._v(b['x']['λ'], 5)}、L = {G._v(b['x']['L'], 5)}", line)
        self.assertIn(f"ARL₁ = {G._v(b['arl1'], 5)}", line)
        self.assertEqual(out["best"]["x"], b["x"])
        e = R("optimize_design", {"problem": "economic", "methods": ["ga"], "budget": 60})
        res = analysis.optimize(e["params"])
        _out, line = PD.summarize("optimize_design", e["params"], res)
        self.assertIn("经济设计", line)
        self.assertIn(f"每小时期望费用 {G._v(res['best']['objective'], 6)}", line)
        self.assertIn(f"n = {res['best']['x']['n']}", line)
        bad = dict(req, budget=200, methods=["ga"])
        self.assertEqual(len(PD.verify("optimize_design", r["params"], bad)), 2)


# ====================================================================== 清单、开放给本机 AI 程序
class CatalogTests(unittest.TestCase):
    def test_catalog_and_agent(self):
        t = PD.catalog_text()
        for tool in ("compare_charts", "arl_sweep", "sim_figures", "optimize_design"):
            self.assertIn(tool, t)
            self.assertIn(tool, PD.AGENT_TOOLS)
            self.assertIn(tool, PD.PAGES)
        self.assertIn("job:compare", PD.CAPTURE_APIS)
        self.assertIn("/api/simfigs", PD.CAPTURE_APIS)
        self.assertEqual(PD.PAGES["optimize_design"]["page"], "opt")
        self.assertEqual(PD.PAGES["sim_figures"]["page"], "sim")


# ====================================================================== 假窗口：像页面那样走后台任务接口
class SweepWindow:
    """取走动作，像 sweep.js / opt.js 那样用 /api/jobs/start 提交（runJob），再报告做完。"""

    def __init__(self, port):
        self.port, self.stop, self.seen = port, False, []
        self.th = threading.Thread(target=self.loop, daemon=True)
        self.th.start()

    def loop(self):
        while not self.stop:
            code, r = http(self.port, "/api/drive/next", {"wait": 1})
            act = r.get("action") if code == 200 else None
            if not act:
                continue
            self.seen.append(act)
            p, hdr = act["params"], {PD.DRIVE_HEADER: act["id"]}
            kind, req = (("sweep", sweep_page_request(p)) if act["tool"] == "arl_sweep" else ("optimize", p))
            code, j = http(self.port, "/api/jobs/start", {"kind": kind, "payload": req}, hdr)
            st = {}
            for _ in range(600):
                code, st = http(self.port, "/api/jobs/status", {"job_id": j.get("job_id")})
                if st.get("state") in ("done", "error", "cancelled"):
                    break
                time.sleep(0.1)
            http(self.port, "/api/drive/done", {"id": act["id"], "ok": st.get("state") == "done", "error": st.get("error", "")})


class JobRoundTripTests(DriveBase):
    def window2(self):
        self.win = SweepWindow(self.port)
        for _ in range(50):
            if PD.window_open():
                return self.win
            time.sleep(0.05)
        raise AssertionError("假窗口没有开始取动作")

    def test_sweep_and_optimize_results_come_back_from_the_page_job(self):
        self.window2()
        out = PD.run_on_page("arl_sweep", {"charts": [{"type": "ewma", "lambda": 0.2}], "fault": {"type": "mean_shift"},
                                           "method": "markov_chain", "precision": "fast", "target_arl0": 120,
                                           "grid": {"start": 0, "stop": 2, "step": 1}})
        self.assertTrue(out["ok"], out)
        self.assertIn("校准到 ARL₀ 120", out["line"])
        self.assertEqual(out["tool_result"]["deltas"], [0.0, 1.0, 2.0])
        self.assertTrue(out["tool_result"]["on_page"])
        self.assertIn("seed", [u["name"] for u in out["defaults_used"]])
        out2 = PD.run_on_page("optimize_design", {"methods": ["ga"], "budget": 40})
        self.assertTrue(out2["ok"], out2)
        self.assertRegex(out2["line"], r"最优 λ = [\d.]+、L = [\d.]+")
        self.assertEqual(self.win.seen[1]["page"], "opt")


if __name__ == "__main__":
    unittest.main()
