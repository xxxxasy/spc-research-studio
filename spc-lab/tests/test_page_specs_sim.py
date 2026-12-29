"""AI 操作页面 · 仿真实验组（page_specs/g_sim.py 和 page_drive.py 里的 run_path_demo）：
补默认值（= 页面刚打开时的值）、超出常用范围的提醒、没法算的拒绝、页面填不了时的原因、一句话里的数字、页面请求的核对。

真实浏览器里的填表、点运行在 tests_e2e/test_drive_sim.py 里测；这里另用一个“假窗口”线程走一遍服务器的来回
（像网页一样取动作、带着动作编号调页面自己的接口、报告做完）。"""
import json
import re
import threading
import time
import unittest
from pathlib import Path

from tests.test_page_drive import DriveBase, http
from spc_lab.studio import page_drive as PD, api, phase1_api
from spc_lab.studio.page_specs import g_sim as G

STATIC = Path(__file__).resolve().parents[1] / "spc_lab" / "studio" / "static"


def res(tool, args):
    return PD.resolve(tool, args)


def names(r):
    return [u["name"] for u in r["defaults_used"]]


def page_req_sim(p, *, fault_extra=None):
    """像页面 sim.js 的 base(true) / faultBase(true) 那样写出的请求（过程的所有框都发、故障带 tau 和漂移周期）。"""
    pr = p.get("process") or {}
    proc = {"model": pr.get("model", "iid"), "phi": pr.get("phi", 0.5), "noise": pr.get("noise", "normal"),
            "df": pr.get("df", 5), "gamma_shape": pr.get("gamma_shape", 2), "lognorm_sigma": pr.get("lognorm_sigma", 0.5),
            "dim": pr.get("dim", 1), "corr": pr.get("corr", 0.5), "corr_type": pr.get("corr_type", "equi"),
            "shift_dir": pr.get("shift_dir", "first")}
    charts = []
    for c in p.get("charts") or []:
        if c["type"] == "library":
            charts.append({"type": "library", "method": c["method"], "params": dict(c["params"]), "residual": c["residual"]})
        else:
            charts.append({"type": c["type"], "lambda": c.get("lambda", 0.1), "limits": c.get("limits", "steady"),
                           "k": c.get("k", 0.5), "residual": c["residual"]})
    f = dict(p.get("fault") or {})
    f.setdefault("drift_period", 50)
    f.update(fault_extra or {})
    return {"process": proc, "charts": charts, "target_arl0": p.get("target_arl0"), "seed": p.get("seed"), "fault": f}


class PageDefaultsMatchPage(unittest.TestCase):
    """参数清单里的默认值 = 页面上的默认值（index.html 输入框的初始值、页面刚打开时套用的第一个预设场景）。"""

    @classmethod
    def setUpClass(cls):
        cls.html = (STATIC / "index.html").read_text("utf-8")
        cls.simjs = (STATIC / "sim.js").read_text("utf-8")

    def value(self, id_):
        m = re.search(r'<input id="%s"[^>]*?value="([^"]*)"' % re.escape(id_), self.html)
        self.assertIsNotNone(m, id_)
        return m.group(1)

    def selected(self, id_):
        m = re.search(r'<select id="%s">(.*?)</select>' % re.escape(id_), self.html, re.S)
        self.assertIsNotNone(m, id_)
        opts = re.findall(r'<option value="([^"]*)"( selected)?', m.group(1))
        sel = [v for v, s in opts if s]
        return sel[0] if sel else opts[0][0]

    def test_inputs(self):
        def num(p):
            return float(p["default"])
        byname = {p["name"]: p for p in PD.PATH_PARAMS}
        for pid, name in (("phi", "process.phi"), ("df", "process.df"), ("gamma_shape", "process.gamma_shape"),
                          ("lognorm_sigma", "process.lognorm_sigma"), ("dim", "process.dim"), ("corr", "process.corr"),
                          ("drift_period", "fault.drift_period"), ("length", "length"), ("target", "target_arl0"),
                          ("seed", "seed")):
            self.assertEqual(float(self.value(pid)), num(byname[name]), name)
        for sid, name in (("model", "process.model"), ("noise", "process.noise"), ("corr_type", "process.corr_type"),
                          ("shift_dir", "process.shift_dir")):
            self.assertEqual(self.selected(sid), byname[name]["default"], name)
        ab = {p["name"]: p for p in G.ARL_PARAMS}
        self.assertEqual(self.selected("arlSteady"), ab["steady"]["default"])
        self.assertEqual(float(self.value("mlReps")), ab["ml_reps"]["default"])
        self.assertEqual(self.selected("precision"), "std")
        self.assertEqual(tuple(int(x) for x in re.search(r"std: \[(\d+), (\d+), (\d+)\]", self.simjs).groups()), G.SIZES["std"])
        eb = {p["name"]: p for p in G.EST_PARAMS}
        for pid, name in (("p1m", "phase1.m"), ("p1n", "phase1.n"), ("p1eps", "phase1.eps"), ("p1p", "phase1.p")):
            self.assertEqual(float(self.value(pid)), num(eb[name]), name)
        pb = {p["name"]: p for p in G.P1_PARAMS}
        self.assertEqual(self.selected("p1lim"), pb["phase1.limits"]["default"])
        self.assertEqual(self.selected("p1crit"), pb["criterion"]["default"])
        self.assertEqual(float(self.value("p1level")), pb["level"]["default"])
        vb = {p["name"]: p for p in G.VSI_PARAMS}
        for pid, name in (("vsiLam", "lam"), ("vsiW", "w"), ("vsiTarget", "target_arl0"), ("vsiN0", "n0"), ("vsiN1", "n1"),
                          ("vsiN2", "n2"), ("vsiD2", "d2"), ("vsiD1", "d1"), ("vsiSim", "n_sim")):
            self.assertEqual(float(self.value(pid)), num(vb[name]), name)
        self.assertEqual(self.selected("vsiChart"), vb["chart"]["default"])
        self.assertEqual(self.selected("vsiMatch"), "1")
        self.assertEqual([float(x) for x in self.value("vsiDeltas").split(",")], vb["deltas"]["default"])

    def test_first_preset(self):
        from spc_lab.studio.presets import PRESETS
        p0 = PRESETS[0]
        byname = {p["name"]: p for p in PD.PATH_PARAMS}
        self.assertEqual(byname["fault.type"]["default"], p0["fault"]["type"])
        self.assertEqual(byname["fault.delta"]["default"], p0["fault"]["delta"])
        self.assertEqual(byname["fault.tau"]["default"], p0["fault"]["tau"])
        self.assertEqual(PD.SIM_DEFAULT_CHARTS, p0["charts"])
        self.assertEqual(G.ARL_DELTAS, p0["deltas"])
        self.assertEqual(p0["process"].get("model"), "iid")
        self.assertIn("applyPreset(PRESETS[0])", self.simjs)     # 页面刚打开时套用的就是第一个

    def test_fault_catalog(self):
        from spc_lab.engine.process import FAULT_TYPES, FAULT_ZH, MULTIVARIATE_ONLY
        self.assertEqual(tuple(PD.SIM_FAULT_NAMES), FAULT_TYPES)
        self.assertEqual(PD.SIM_FAULT_NAMES, {k: FAULT_ZH[k] for k in FAULT_TYPES})
        self.assertEqual(set(PD.SIM_MV_ONLY), set(MULTIVARIATE_ONLY))
        cat = {f["type"]: {p["key"]: p["default"] for p in f["params"]} for f in api.fault_catalog()}
        for p in PD.SIM_FAULT_EXTRA:
            key = p["name"].split(".")[1]
            if p["default"] is None:
                continue
            users = [t for t, ps in cat.items() if key in ps]
            self.assertTrue(users, key)
            for t in users:
                self.assertEqual(float(cat[t][key]), float(p["default"]), f"{t}.{key}")
        self.assertEqual(set(PD.SIM_VARS_FAULTS), {t for t, ps in cat.items() if "vars" in ps})
        self.assertEqual(set(PD.SIM_VD_FAULTS), {t for t, ps in cat.items() if "var_deltas" in ps})


class PathResolveTests(unittest.TestCase):
    def test_defaults_are_page_defaults(self):
        r = res("run_path_demo", {})
        p = r["params"]
        self.assertEqual([c["type"] for c in p["charts"]], ["shewhart", "ewma", "cusum"])
        self.assertEqual(p["fault"], {"type": "mean_shift", "delta": 0.5, "tau": 100})
        self.assertEqual((p["target_arl0"], p["seed"], p["length"]), (370, 20261212, 300))
        self.assertIn("charts", names(r))
        self.assertIn("Shewhart、EWMA（λ=0.1）、CUSUM（k=0.5）", PD.defaults_text(r["defaults_used"]))
        self.assertIsNone(PD.drivable("run_path_demo", p))

    def test_multivariate(self):
        r = res("run_path_demo", {"process": {"dim": 3, "corr": 0.3}, "charts": [{"type": "library", "method": "mewma"}]})
        p = r["params"]
        self.assertEqual(p["target_arl0"], 200)                       # 多元时页面默认 200
        self.assertEqual(p["process"]["corr_type"], "equi")
        self.assertEqual(p["charts"][0]["params"], {"lam": 0.1, "limits": "steady"})
        self.assertIn("charts[0].params.lam", names(r))
        self.assertIn("目标在控 ARL₀ 200（多元过程）", PD.defaults_text(r["defaults_used"]))
        self.assertNotIn("process.corr", names(r))
        self.assertIsNone(PD.drivable("run_path_demo", p))
        r = res("run_path_demo", {"process": {"dim": 3}, "target_arl0": 370, "charts": [{"type": "library", "method": "hotelling_t2"}]})
        self.assertEqual(r["params"]["target_arl0"], 370)             # 用户说了的照用
        with self.assertRaises(PD.PageInputError) as c:
            res("run_path_demo", {"process": {"dim": 3}, "charts": [{"type": "ewma"}]})
        self.assertIn("单变量控制图", str(c.exception))
        with self.assertRaises(PD.PageInputError):
            res("run_path_demo", {"process": {"dim": 3}})               # 默认三张单变量图不能用
        with self.assertRaises(PD.PageInputError):
            res("run_path_demo", {"charts": [{"type": "library", "method": "mewma"}]})   # 单变量过程不能用多元图
        with self.assertRaises(PD.PageInputError):
            res("run_path_demo", {"process": {"dim": 21}})

    def test_library_and_options(self):
        r = res("run_path_demo", {"charts": [{"type": "library", "method": "cusum", "params": {"headstart": 2}},
                                             {"type": "ewma", "limits": "exact"}]})
        c0, c1 = r["params"]["charts"]
        self.assertEqual(c0["params"], {"k": 0.5, "headstart": 2.0})
        self.assertEqual(c1["limits"], "time")                        # 精确时变限 = 页面上的“时变限”
        self.assertIsNone(PD.drivable("run_path_demo", r["params"]))
        with self.assertRaises(PD.PageInputError) as c:
            res("run_path_demo", {"charts": [{"type": "library", "method": "cusum", "params": {"h": 4}}]})
        self.assertIn("没有参数 h", str(c.exception))
        with self.assertRaises(PD.PageInputError):
            res("run_path_demo", {"charts": [{"type": "library", "method": "no_such_method"}]})
        with self.assertRaises(PD.PageInputError):
            res("run_path_demo", {"charts": [{"type": "library", "method": "cusum", "params": {"k": 9}}]})   # k 上限 5
        with self.assertRaises(PD.PageInputError):        # 控制图库参数说明里 λ 的下限是开的（lo_open）
            res("run_path_demo", {"process": {"dim": 2}, "charts": [{"type": "library", "method": "mewma", "params": {"lam": 0}}]})
        r = res("run_path_demo", {"process": {"dim": 2}, "charts": [{"type": "library", "method": "mewma"}]})
        self.assertIn("MEWMA 多元指数加权移动平均图的平滑系数 λ 0.1", PD.defaults_text(r["defaults_used"]))
        with self.assertRaises(PD.PageInputError):
            res("run_path_demo", {"charts": [{"type": "xbar"}]})
        with self.assertRaises(PD.PageInputError):
            res("run_path_demo", {"charts": [{"type": "ewma"}] * 9})

    def test_fir_residual(self):
        r = res("run_path_demo", {"charts": [{"type": "cusum", "headstart": 2}]})
        why = PD.drivable("run_path_demo", r["params"])
        self.assertIn("快速初始响应", why)                               # 基本 CUSUM 一栏没有这个框：后台算
        with self.assertRaises(PD.PageInputError):
            res("run_path_demo", {"charts": [{"type": "cusum", "headstart": -1}]})
        with self.assertRaises(PD.PageInputError) as c:
            res("run_path_demo", {"charts": [{"type": "ewma", "residual": True}]})
        self.assertIn("AR(1)", str(c.exception))
        r = res("run_path_demo", {"process": {"model": "ar1", "phi": 0.6}, "charts": [{"type": "ewma", "residual": True}]})
        self.assertTrue(r["params"]["charts"][0]["residual"])
        self.assertIsNone(PD.drivable("run_path_demo", r["params"]))
        self.assertIn("没有“校准重复次数”", PD.drivable("run_path_demo", dict(r["params"], n_cal=500)))

    def test_ranges(self):
        with self.assertRaises(PD.PageInputError) as c:
            res("run_path_demo", {"process": {"model": "ar1", "phi": 0.995}})
        self.assertIn("没法计算", str(c.exception))
        r = res("run_path_demo", {"process": {"model": "ar1", "phi": 0.97}})
        self.assertTrue(any("超出常用范围" in w for w in r["warnings"]))
        with self.assertRaises(PD.PageInputError):
            res("run_path_demo", {"target_arl0": 5000})
        with self.assertRaises(PD.PageInputError):
            res("run_path_demo", {"charts": [{"type": "ewma", "lambda": 0.005}]})
        r = res("run_path_demo", {"charts": [{"type": "ewma", "lambda": 0.6}]})
        self.assertTrue(any("λ = 0.6" in w for w in r["warnings"]))

    def test_faults(self):
        r = res("run_path_demo", {"fault": {"type": "cyclic"}})
        self.assertEqual(r["params"]["fault"]["period"], 20)
        self.assertIn("fault.period", names(r))
        r = res("run_path_demo", {"fault": {"type": "ar_change"}})
        self.assertNotIn("delta", r["params"]["fault"])               # 不用 δ 的故障不补 δ
        self.assertEqual(r["params"]["fault"]["phi_new"], 0.5)
        with self.assertRaises(PD.PageInputError):
            res("run_path_demo", {"fault": {"type": "sparse_shift", "vars": [0]}})        # 只用于多元
        mv = {"process": {"dim": 3}, "charts": [{"type": "library", "method": "mewma"}]}
        with self.assertRaises(PD.PageInputError):
            res("run_path_demo", dict(mv, fault={"type": "sparse_shift"}))               # 要指定变量
        with self.assertRaises(PD.PageInputError):
            res("run_path_demo", dict(mv, fault={"type": "sparse_shift", "vars": [3]}))  # 下标超出
        r = res("run_path_demo", dict(mv, fault={"type": "sparse_shift", "vars": [0, 2], "var_deltas": [1, 0.5]}))
        self.assertIsNone(PD.drivable("run_path_demo", r["params"]))
        r = res("run_path_demo", dict(mv, fault={"type": "sd_scale", "vars": [1], "var_deltas": [2]}))
        self.assertIn("各变量相对大小", PD.drivable("run_path_demo", r["params"]))
        with self.assertRaises(PD.PageInputError):
            res("run_path_demo", {"fault": {"type": "no_such_fault"}})
        with self.assertRaises(PD.PageInputError):
            res("run_path_demo", {"fault": {"type": "mean_shift", "delta": 12}})


class ArlResolveTests(unittest.TestCase):
    def test_defaults(self):
        r = res("run_arl_study", {"charts": [{"type": "ewma"}], "fault": {"type": "mean_shift", "deltas": [0.5, 1]}})
        p = r["params"]
        self.assertEqual((p["n_cal"], p["n_val"], p["n_oc"]), (5000, 5000, 3000))
        self.assertEqual(p["fault"], {"type": "mean_shift", "deltas": [0.5, 1.0], "tau": 100})
        self.assertEqual(p["steady"], "conditional")
        self.assertNotIn("ml_reps", p)                                 # 没有机器学习图时不提
        self.assertIn("精度 标准", PD.defaults_text(r["defaults_used"]))
        self.assertIsNone(PD.drivable("run_arl_study", p))
        r = res("run_arl_study", {})
        self.assertEqual(r["params"]["fault"]["deltas"], [0.25, 0.5, 0.75, 1.0, 1.5, 2.0, 3.0])
        self.assertIn("0.25, 0.5, 0.75, 1, 1.5, 2, 3", PD.defaults_text(r["defaults_used"]))
        r = res("run_arl_study", {"charts": [{"type": "library", "method": "knn"}], "process": {"dim": 2}})
        self.assertEqual(r["params"]["ml_reps"], 1)

    def test_precision(self):
        r = res("run_arl_study", {"n_cal": 2000})
        self.assertEqual((r["params"]["n_val"], r["params"]["n_oc"]), (2000, 1000))
        self.assertIn("快速估计", PD.defaults_text(r["defaults_used"]))
        self.assertIsNone(PD.drivable("run_arl_study", r["params"]))
        r = res("run_arl_study", {"n_cal": 3000})
        self.assertIn("精度", PD.drivable("run_arl_study", r["params"]))
        with self.assertRaises(PD.PageInputError):
            res("run_arl_study", {"n_oc": 50})

    def test_refused_and_warned(self):
        with self.assertRaises(PD.PageInputError):
            res("run_arl_study", {"fault": {"type": "none", "deltas": [1]}})
        with self.assertRaises(PD.PageInputError):
            res("run_arl_study", {"fault": {"type": "mean_shift", "deltas": []}})
        with self.assertRaises(PD.PageInputError):
            res("run_arl_study", {"fault": {"type": "mean_shift", "deltas": [1] * 13}})
        with self.assertRaises(PD.PageInputError):
            res("run_arl_study", {"fault": {"type": "mean_shift", "deltas": [11]}})
        with self.assertRaises(PD.PageInputError) as c:
            res("run_arl_study", {"steady": "cyclic", "fault": {"type": "mean_shift", "deltas": [1], "tau": 1}})
        self.assertIn("τ > 1", str(c.exception))
        r = res("run_arl_study", {"steady": "cyclic", "fault": {"type": "mean_shift", "deltas": [1], "tau": 20}})
        self.assertTrue(any("τ ≥ 50" in w for w in r["warnings"]))
        r = res("run_arl_study", {"target_arl0": 30})
        self.assertTrue(any("超出常用范围" in w for w in r["warnings"]))


class EstResolveTests(unittest.TestCase):
    def test_defaults(self):
        r = res("arl_estimated", {})
        p1 = r["params"]["phase1"]
        self.assertEqual(p1, {"m": 50, "n": 1, "eps": 0.1, "p": 0.1, "sigma_est": "mr", "limits": "aarl"})
        self.assertEqual(r["params"]["precision"], "std")
        r = res("arl_estimated", {"charts": [{"type": "ewma"}], "phase1": {"n": 5}})
        self.assertEqual(r["params"]["phase1"]["limits"], "known")       # 一张图时页面默认代入法
        self.assertEqual(r["params"]["phase1"]["sigma_est"], "sbar")     # n > 1 时下拉框第一项
        self.assertIsNone(PD.drivable("arl_estimated", r["params"]))

    def test_refused(self):
        for bad in ({"n": 5, "sigma_est": "mr"}, {"sigma_est": "sbar"}, {"m": 20000, "n": 5}, {"eps": 1}, {"p": 0.5},
                    {"m": 1}, {"n": 30}):
            with self.assertRaises(PD.PageInputError, msg=str(bad)):
                res("arl_estimated", {"phase1": bad})
        with self.assertRaises(PD.PageInputError):
            res("arl_estimated", {"process": {"dim": 3}, "charts": [{"type": "library", "method": "hotelling_t2"}],
                                  "phase1": {"m": 4}})
        with self.assertRaises(PD.PageInputError):
            res("arl_estimated", {"fault": {"type": "mean_shift", "deltas": [1], "tau": 3000}})
        r = res("arl_estimated", {"precision": "fast"})
        self.assertTrue(any("粗估" in w for w in r["warnings"]))


class P1VsiResolveTests(unittest.TestCase):
    def test_phase1_size(self):
        with self.assertRaises(PD.PageInputError):
            res("phase1_size", {})
        r = res("phase1_size", {"chart": {"type": "cusum"}})
        p = r["params"]
        self.assertEqual(p["chart"], {"type": "cusum", "k": 0.5, "residual": False})
        self.assertEqual(p["phase1"]["limits"], "known")
        self.assertEqual((p["criterion"], p["level"], p["precision"]), ("sdarl", 0.1, "std"))
        self.assertIn("chart.k", names(r))
        self.assertIsNone(PD.drivable("phase1_size", p))
        self.assertIn("两档", PD.drivable("phase1_size", res("phase1_size", {"chart": {"type": "cusum"}, "precision": "fine"})["params"]))
        self.assertIn("搜索上限", PD.drivable("phase1_size", res("phase1_size", {"chart": {"type": "cusum"}, "m_max": 500})["params"]))
        with self.assertRaises(PD.PageInputError):
            res("phase1_size", {"chart": {"type": "cusum"}, "level": 0})
        r = res("phase1_size", {"chart": {"type": "cusum"}, "criterion": "prob"})
        self.assertNotIn("level", r["params"])

    def test_vsi(self):
        r = res("vsi_study", {})
        p = r["params"]
        self.assertEqual(p, {"chart": "xbar", "w": 0.67, "target_arl0": 370.4, "n0": 5, "n1": 5, "n2": 5, "d2": 0.1,
                             "match": True, "deltas": [0.25, 0.5, 1.0, 2.0], "n_sim": 0, "seed": 20261212})
        self.assertNotIn("lam", names(r))
        r = res("vsi_study", {"chart": "ewma", "match": False})
        self.assertEqual((r["params"]["lam"], r["params"]["d1"]), (0.1, 1.9))
        self.assertIn("d1", names(r))
        with self.assertRaises(PD.PageInputError):
            res("vsi_study", {"n1": 6, "n2": 3})
        with self.assertRaises(PD.PageInputError) as c:
            res("vsi_study", {"d2": 2.5})
        self.assertIn("页面默认值", str(c.exception))
        with self.assertRaises(PD.PageInputError):
            res("vsi_study", {"chart": "ewma", "lam": 1.5})
        with self.assertRaises(PD.PageInputError):
            res("vsi_study", {"match": "yes"})
        r = res("vsi_study", {"chart": "ewma", "lam": 0.5})
        self.assertTrue(any("超出常用范围" in w for w in r["warnings"]))
        self.assertIn("h", PD.drivable("vsi_study", dict(r["params"], h=3)))

    def test_catalog(self):
        t = PD.catalog_text()
        for tool in ("run_arl_study", "arl_estimated", "phase1_size", "vsi_study"):
            self.assertIn(f"- {tool}（“单条路径与 ARL”页）", t)
        self.assertIn("phase1.m", t)
        self.assertIn("精度", t)


class SummaryAndCheckTests(unittest.TestCase):
    """一句话里的数字用真的计算函数算一份结果核对；页面请求和要求的参数核对。"""

    def test_arl(self):
        p = res("run_arl_study", {"charts": [{"type": "ewma"}, {"type": "cusum"}], "target_arl0": 50, "n_cal": 2000,
                                  "fault": {"type": "mean_shift", "deltas": [1, 2], "tau": 30}, "seed": 3})["params"]
        req = dict(page_req_sim(p), n_cal=p["n_cal"], n_val=p["n_val"], n_oc=p["n_oc"], steady="conditional", ml_reps=1)
        req["fault"]["deltas"] = p["fault"]["deltas"]
        self.assertEqual(PD.verify("run_arl_study", p, req), [])
        bad = json.loads(json.dumps(req))
        bad["charts"][0]["lambda"] = 0.2
        self.assertTrue(PD.verify("run_arl_study", p, bad))
        bad = json.loads(json.dumps(req))
        bad["fault"]["deltas"] = [1, 3]
        self.assertTrue(PD.verify("run_arl_study", p, bad))
        bad = json.loads(json.dumps(req))
        del bad["n_oc"]
        self.assertTrue(PD.verify("run_arl_study", p, bad))
        r = api.arl_study(req)
        out, line = PD.summarize("run_arl_study", req, r)
        self.assertIn("蒙特卡洛 ARL 比较", line)
        self.assertIn("精度快速估计（粗估）", line)
        for row in r["results"]:
            self.assertIn(f"{row['display']} {row['arl0']:.1f}", line)
        for j, d in enumerate((1, 2)):
            v, nm = min((x["oc"][j]["ced"], x["display"]) for x in r["results"] if x["status"] != "off_target")
            self.assertIn(f"δ={d} {nm} {v:.2f}", line)
        self.assertIn("条件检测延迟 CED", line)
        self.assertEqual(out["results"][0]["arl0"], r["results"][0]["arl0"])
        self.assertNotIn("config", out)

    def test_estimated(self):
        p = res("arl_estimated", {"charts": [{"type": "shewhart"}], "target_arl0": 50, "precision": "fast",
                                  "fault": {"type": "mean_shift", "deltas": [1], "tau": 1}, "phase1": {"m": 30}})["params"]
        req = dict(page_req_sim(p), precision="fast", phase1=dict(p["phase1"]))
        req["fault"]["deltas"] = [1.0]
        self.assertEqual(PD.verify("arl_estimated", p, req), [])
        self.assertTrue(PD.verify("arl_estimated", p, dict(req, phase1=dict(req["phase1"], m=40))))
        r = phase1_api.arl_estimated(req)
        out, line = PD.summarize("arl_estimated", req, r)
        row = r["results"][0]
        self.assertIn(f"AARL₀ {G._f(row['ic']['aarl'], 1)}、SDARL₀ {G._f(row['ic']['sdarl'], 1)}", line)
        self.assertIn(f"δ=1 {row['display']} {G._f(row['oc'][0]['aarl'], 2)}", line)
        self.assertIn("第一阶段 m = 30", line)
        self.assertIn("代入法", line)

    def test_phase1_size(self):
        p = res("phase1_size", {"chart": {"type": "shewhart"}, "target_arl0": 50, "precision": "fast", "level": 0.5})["params"]
        req = dict(page_req_sim({"process": p["process"], "charts": [p["chart"]], "target_arl0": 50, "seed": p["seed"]}))
        req = {"process": req["process"], "chart": req["charts"][0], "target_arl0": 50, "seed": p["seed"],
               "phase1": dict(p["phase1"]), "criterion": "sdarl", "level": 0.5, "precision": "fast"}
        self.assertEqual(PD.verify("phase1_size", p, req), [])
        self.assertTrue(PD.verify("phase1_size", p, dict(req, level=0.2)))
        r = phase1_api.phase1_size(req)
        out, line = PD.summarize("phase1_size", req, r)
        self.assertTrue(r["m"])
        self.assertIn(f"最少要 m = {r['m']} 个个体观测", line)
        self.assertEqual(out["m"], r["m"])

    def test_vsi(self):
        p = res("vsi_study", {"chart": "ewma", "deltas": [0.5, 1]})["params"]
        req = {"chart": "ewma", "lam": 0.1, "w": 0.67, "target_arl0": 370.4, "n0": 5, "n1": 5, "n2": 5, "d1": 1.9, "d2": 0.1,
               "match": True, "deltas": [0.5, 1], "n_sim": 0, "seed": 20261212}
        self.assertEqual(PD.verify("vsi_study", p, req), [])
        self.assertTrue(PD.verify("vsi_study", p, dict(req, match=False)))
        self.assertTrue(PD.verify("vsi_study", p, dict(req, lam=0.2)))
        r = phase1_api.vsi_api(req)
        out, line = PD.summarize("vsi_study", req, r)
        for row in r["rows"]:
            if row["delta"]:
                self.assertIn(f"δ={PD._fmt(row['delta'])} AATS {G._f(row['aats'], 2)}（固定 {G._f(row['fsi_aats'], 2)}）", line)
        self.assertIn(f"h = {G._f(r['settings']['h'], 4)}", line)

    def test_path(self):
        p = res("run_path_demo", {"process": {"dim": 2}, "charts": [{"type": "library", "method": "mewma"}], "length": 120,
                                  "fault": {"type": "mean_shift", "delta": 2, "tau": 60}, "target_arl0": 50})["params"]
        req = dict(page_req_sim(p), length=120, n_cal=300)
        req["fault"]["delta"] = 2
        r = api.path_demo(req)
        out, line = PD.summarize("run_path_demo", req, r)
        c = r["charts"][0]
        self.assertIn("2 维序列", line)
        self.assertIn(c["display"], line)
        if c["first_alarm"]:
            self.assertIn(f"第 {c['first_alarm']} 个点第一次报警", line)
        self.assertEqual(out["charts"][0]["display"], c["display"])

    def test_g(self):
        self.assertEqual(G._f(2.0, 2), "2")
        self.assertEqual(G._f(3.14159, 2), "3.14")
        self.assertEqual(G._f(None, 2), "—")


class SimWindow:
    """假窗口：像网页一样取动作，再像页面那样带着动作编号调页面自己的接口（蒙特卡洛 ARL 走后台任务，VSI 走同步接口）。"""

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
            if act["tool"] == "vsi_study":
                req = dict(p)
                req.setdefault("lam", 0.1)
                req.setdefault("d1", 1.9)
                code, res_ = http(self.port, "/api/vsi", req, hdr)
                ok, err = code == 200, res_.get("error", "")
            else:
                req = page_req_sim(p)
                req["fault"]["deltas"] = p["fault"]["deltas"]
                req.update(n_cal=p["n_cal"], n_val=p["n_val"], n_oc=p["n_oc"], steady="conditional", ml_reps=1)
                code, j = http(self.port, "/api/jobs/start", {"kind": "arl", "payload": req}, hdr)
                jid = j.get("job_id")
                st = {}
                for _ in range(600):
                    code, st = http(self.port, "/api/jobs/status", {"job_id": jid})
                    if st.get("state") in ("done", "error", "cancelled"):
                        break
                    time.sleep(0.1)
                ok, err = st.get("state") == "done", st.get("error", "")
            http(self.port, "/api/drive/done", {"id": act["id"], "ok": ok, "error": err})


class OnPageRoundTrip(DriveBase):
    def start_win(self):
        self.win_ = SimWindow(self.port)
        for _ in range(50):
            if PD.window_open():
                return self.win_
            time.sleep(0.05)
        raise AssertionError("假窗口没有开始取动作")

    def tearDown(self):
        if getattr(self, "win_", None):
            self.win_.stop = True
            self.win_.th.join(5)
        super().tearDown()

    def test_arl_and_vsi(self):
        self.start_win()
        out = PD.run_on_page("run_arl_study", {"charts": [{"type": "ewma", "lambda": 0.2}], "target_arl0": 60,
                                               "n_cal": 2000, "fault": {"type": "mean_shift", "deltas": [1.5]}}, source="agent")
        self.assertTrue(out["ok"], out)
        self.assertIn("蒙特卡洛 ARL 比较", out["line"])
        self.assertIn("EWMA（λ=0.2）", out["line"])
        self.assertTrue(out["tool_result"]["on_page"])
        self.assertIn("故障从第几个点开始 τ", PD.defaults_text(out["defaults_used"]))
        out = PD.run_on_page("vsi_study", {"chart": "xbar", "deltas": [1]}, source="agent")
        self.assertTrue(out["ok"], out)
        self.assertIn("AATS", out["line"])
        self.assertEqual(len(self.win_.seen), 2)
        with self.assertRaises(PD.PageInputError):
            PD.run_on_page("vsi_study", {"n1": 9, "n2": 2}, source="agent")
        self.assertEqual(len(self.win_.seen), 2)                       # 没法算的值根本不交给页面
        with self.assertRaises(PD.NotOnPage):
            PD.run_on_page("run_arl_study", {"n_cal": 1234}, source="agent")


if __name__ == "__main__":
    unittest.main()
