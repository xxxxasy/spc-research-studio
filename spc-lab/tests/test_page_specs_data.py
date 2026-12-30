"""AI 操作页面：“数据”页和“真实数据集”页这一组页面工具的参数清单（page_specs/g_data.py）和补全后的生成模拟数据
（page_drive.py 的 simulate_dataset）：补默认值（= 页面默认值）、warn 照跑、hard 不运行、drivable、核对、一句话总结。

总结那句话用真的计算函数算一份结果喂进去，核对句子里的数字和结果一致。真实浏览器里的自动填表在
tests_e2e/test_drive_data.py。"""
import re
import unittest
from pathlib import Path

from spc_lab.studio import api, datapreview, health_api, realcases, structures
from spc_lab.studio import page_drive as PD
from spc_lab.studio.page_specs import g_data as G
from spc_lab.studio.store import STORE

STATIC = Path(PD.__file__).resolve().parent / "static"
HTML = (STATIC / "index.html").read_text("utf-8")


def defaults(r):
    return {u["name"]: u["value"] for u in r["defaults_used"]}


def html_value(id_):
    m = re.search(r'id="%s"[^>]*\bvalue="([^"]*)"' % re.escape(id_), HTML)
    return m.group(1) if m else None


def html_selected(id_):
    m = re.search(r'<select id="%s">(.*?)</select>' % re.escape(id_), HTML, re.S)
    body = m.group(1)
    sel = re.search(r'<option value="([^"]*)"[^>]*\bselected', body)
    return sel.group(1) if sel else re.search(r'<option value="([^"]*)"', body).group(1)


class Base(unittest.TestCase):
    def setUp(self):
        STORE.clear()

    def tearDown(self):
        STORE.clear()

    def sim(self, **kw):
        req = {"length": 120, "seed": 7, **kw}
        return api.data_simulate(req)["dataset"]


# ====================================================================== 生成模拟数据（补全：AR(1)、非正态、多元、其余故障）
class SimulateDatasetTests(Base):
    def test_defaults_match_the_page(self):
        r = PD.resolve("simulate_dataset", {})
        p = r["params"]
        self.assertEqual(p["length"], int(html_value("simLen")))
        self.assertEqual(p["mean"], float(html_value("simMean")))
        self.assertEqual(p["sd"], float(html_value("simSd")))
        self.assertEqual(p["seed"], int(html_value("simSeed")))
        self.assertEqual(p["fault"], {"type": html_selected("simFault")})
        self.assertEqual(p["process"], {"model": "iid", "noise": "normal", "dim": 1})
        f = PD.resolve("simulate_dataset", {"fault": {"type": "mean_shift"}})["params"]["fault"]
        self.assertEqual(f["delta"], float(html_value("simDelta")))
        self.assertEqual(f["tau"], int(html_value("simTau")))

    def test_sim_page_defaults_when_filled_there(self):
        # 过程 / 故障填在“单条路径与 ARL”页上：默认值是那一页的输入框
        r = PD.resolve("simulate_dataset", {"process": {"model": "ar1", "noise": "t"}, "fault": {"type": "cyclic"}})
        p, d = r["params"], defaults(r)
        self.assertEqual(p["process"]["phi"], float(html_value("phi")))
        self.assertEqual(p["process"]["df"], float(html_value("df")))
        self.assertEqual(p["fault"]["tau"], int(html_value("tau")))          # 100，不是数据页的 101
        self.assertEqual(p["fault"]["delta"], float(html_value("delta")))
        self.assertEqual(p["fault"]["period"], 20.0)                          # 故障目录的默认值
        self.assertEqual(d["fault.tau"], 100)
        self.assertEqual(PD.data_modes(p), {"process": "simpage", "fault": "simpage"})
        mv = PD.resolve("simulate_dataset", {"process": {"dim": 3}})["params"]["process"]
        self.assertEqual((mv["corr"], mv["corr_type"], mv["shift_dir"]),
                         (float(html_value("corr")), html_selected("corr_type"), html_selected("shift_dir")))
        cat = {f["type"]: {q["key"]: q.get("default") for q in f["params"]} for f in api.fault_catalog()}
        for ft, key in (("spike", "spike_prob"), ("mixture", "mix_prob"), ("ar_change", "phi_new"),
                        ("shape_change", "shape_df"), ("corr_change", "corr_new"), ("sequential", "seq_gap"),
                        ("cyclic", "period")):
            got = PD.resolve("simulate_dataset", {"process": {"dim": 2}, "fault": {"type": ft}})["params"]["fault"][key]
            self.assertEqual(got, cat[ft][key], ft)

    def test_modes(self):
        own = PD.resolve("simulate_dataset", {"fault": {"type": "drift", "delta": 2, "tau": 50}})["params"]
        self.assertEqual(PD.data_modes(own), {"process": "own", "fault": "own"})
        self.assertEqual(own["fault"]["tau"], 50)
        dp = PD.resolve("simulate_dataset", {"fault": {"type": "drift", "drift_period": 80}})["params"]
        self.assertEqual(PD.data_modes(dp)["fault"], "simpage")
        self.assertEqual(dp["fault"]["tau"], 100)
        vs = PD.resolve("simulate_dataset", {"process": {"dim": 3}, "fault": {"type": "mean_shift", "vars": [1]}})["params"]
        self.assertEqual(PD.data_modes(vs), {"process": "simpage", "fault": "simpage"})

    def test_warn_and_hard(self):
        r = PD.resolve("simulate_dataset", {"process": {"model": "ar1", "phi": 0.97}})
        self.assertTrue(any("超出常用范围" in w for w in r["warnings"]))
        for bad in ({"process": {"model": "ar1", "phi": 1.0}}, {"process": {"dim": 21}}, {"process": {"noise": "cauchy"}},
                    {"fault": {"type": "mean_shift", "delta": 11}}, {"fault": {"type": "bogus"}},
                    {"process": {"noise": "t", "df": 2}}, {"fault": {"type": "spike", "spike_prob": 1.5}}):
            with self.assertRaises(PD.PageInputError, msg=str(bad)):
                PD.resolve("simulate_dataset", bad)

    def test_drivable(self):
        for args in ({}, {"process": {"model": "ar1"}}, {"process": {"dim": 4, "corr": 0.3}, "fault": {"type": "sparse_shift", "vars": [0, 2]}},
                     {"fault": {"type": "quad_drift"}}):
            self.assertIsNone(PD.drivable("simulate_dataset", PD.resolve("simulate_dataset", args)["params"]), args)
        self.assertIn("没有这些故障设置", PD.drivable("simulate_dataset", {"fault": {"type": "mean_shift", "bogus": 1}}))

    def test_verify_and_summary_with_real_results(self):
        # 生成器自己的设置：页面请求和要求一致
        p = PD.resolve("simulate_dataset", {"length": 150, "fault": {"type": "mean_shift", "delta": 2, "tau": 91}})["params"]
        req = {"process": {"model": "iid", "noise": "normal", "dim": 1}, "fault": {"type": "mean_shift", "delta": 2, "tau": 91},
               "length": 150, "mean": 0, "sd": 1, "name": "", "seed": 1}
        self.assertEqual(PD.verify("simulate_dataset", p, req), [])
        res = api.data_simulate(req)
        out, line = PD.summarize("simulate_dataset", req, res)
        self.assertIn("150 行", line)
        self.assertIn("均值阶跃偏移 2σ，从第 91 行开始", line)
        self.assertNotIn("单条路径", line)
        # AR(1) + t 噪声、周期波动：页面在“单条路径与 ARL”页填，请求里带着那一页的全部过程设置
        p = PD.resolve("simulate_dataset", {"process": {"model": "ar1", "phi": 0.6, "noise": "t", "df": 6},
                                            "fault": {"type": "cyclic", "delta": 1.5, "period": 30}, "length": 160})["params"]
        req = {"process": {"model": "ar1", "phi": 0.6, "noise": "t", "df": 6, "gamma_shape": 2, "lognorm_sigma": 0.5, "dim": 1,
                           "corr": 0.5, "corr_type": "equi", "shift_dir": "first"},
               "fault": {"type": "cyclic", "tau": 100, "drift_period": 50, "period": 30, "delta": 1.5},
               "length": 160, "mean": 0, "sd": 1, "name": "", "seed": 1}
        self.assertEqual(PD.verify("simulate_dataset", p, req), [])
        bad = dict(req, fault=dict(req["fault"], period=20))
        self.assertTrue(any("fault.period" in b for b in PD.verify("simulate_dataset", p, bad)))
        res = api.data_simulate(req)
        out, line = PD.summarize("simulate_dataset", req, res)
        ds = res["dataset"]
        self.assertIn(f"{ds['rows']} 行", line)
        self.assertIn("φ = 0.6", line)
        self.assertIn("周期波动", line)
        self.assertIn("从第 100 行开始", line)
        self.assertIn("过程和故障按生成器上“沿用‘单条路径与 ARL’页”的做法填在那一页上", line)
        self.assertEqual(out["dataset"]["rows"], 160)
        # 多元：x1–x4
        req = {"process": {"model": "iid", "noise": "normal", "dim": 4, "corr": 0.3, "corr_type": "equi", "shift_dir": "all",
                           "phi": 0.5, "df": 5, "gamma_shape": 2, "lognorm_sigma": 0.5},
               "fault": {"type": "mean_shift", "delta": 1, "tau": 60}, "length": 100, "mean": 0, "sd": 1, "name": "", "seed": 2}
        out, line = PD.summarize("simulate_dataset", req, api.data_simulate(req))
        self.assertIn("4 个变量 x1–x4", line)
        self.assertIn("；过程按生成器上“沿用‘单条路径与 ARL’页”的做法填在那一页上", line)


# ====================================================================== 整理当前数据集
class TransformTests(Base):
    def test_resolve_defaults_and_refusals(self):
        r = PD.resolve("transform_dataset", {"dataset": "d1", "op": "subgroup"})
        self.assertEqual(r["params"]["size"], int(html_value("tfSize")))
        self.assertIn("size", defaults(r))
        r = PD.resolve("transform_dataset", {"dataset": "d1", "op": "diff", "columns": ["x"]})
        self.assertIs(r["params"]["keep"], False)
        self.assertIn("group", [u["name"] for u in r["defaults_used"]])
        r = PD.resolve("transform_dataset", {"dataset": "d1", "op": "subgroup", "size": 40})
        self.assertTrue(r["warnings"])
        for bad in ({"dataset": "d1"}, {"op": "select"}, {"dataset": "d1", "op": "pivot"},
                    {"dataset": "d1", "op": "subgroup", "size": 0}, {"dataset": "d1", "op": "subgroup", "size": 2.5}):
            with self.assertRaises(PD.PageInputError, msg=str(bad)):
                PD.resolve("transform_dataset", bad)

    def test_drivable(self):
        self.assertIsNone(PD.drivable("transform_dataset", {"dataset": "d1", "op": "select", "columns": ["x"]}))
        self.assertIn("没有新数据集名称的输入框", PD.drivable("transform_dataset", {"dataset": "d1", "op": "select", "new_name": "a"}))
        self.assertIn("没有子组编号列列名的输入框", PD.drivable("transform_dataset", {"dataset": "d1", "op": "subgroup", "name": "g"}))

    def test_check_and_summary(self):
        ds = self.sim(process={"dim": 3})
        p = PD.resolve("transform_dataset", {"dataset": ds["id"], "op": "select", "columns": ["x1", "x3"]})["params"]
        req = {"dataset": ds["id"], "op": "select", "columns": ["x1", "x3"]}
        self.assertEqual(PD.verify("transform_dataset", p, req), [])
        self.assertTrue(PD.verify("transform_dataset", p, dict(req, columns=["x3", "x1"])))   # 只保留列：顺序有关
        p2 = PD.resolve("transform_dataset", {"dataset": ds["id"], "op": "dropna", "columns": ["x3", "x1"]})["params"]
        self.assertEqual(PD.verify("transform_dataset", p2, dict(req, op="dropna")), [])        # 删缺失：顺序无关
        res = api.data_transform(req)
        out, line = PD.summarize("transform_dataset", req, res)
        self.assertIn(f"生成新数据集“{res['dataset']['name']}”（{res['dataset']['rows']} 行 × 2 列）", line)
        self.assertIn("只保留所选列（所选列 x1、x3）", line)
        req = {"dataset": ds["id"], "op": "subgroup", "columns": [], "size": 4}
        res = api.data_transform(req)
        out, line = PD.summarize("transform_dataset", req, res)
        self.assertIn("每 4 行加一个子组编号", line)
        self.assertEqual(out["dataset"]["rows"], 120)


# ====================================================================== 数据预览：筛选和排序、各列概况
class ExploreProfileTests(Base):
    def test_explore_resolve(self):
        r = PD.resolve("filter_dataset_rows", {"dataset": "d1", "filters": [{"column": "x", "op": ">", "value": 1}],
                                               "sort": {"column": "x"}})
        self.assertEqual(r["params"]["sort"], {"column": "x", "desc": False})
        for bad in ({"dataset": "d1", "filters": [{"column": "x", "op": "~", "value": 1}]},
                    {"dataset": "d1", "filters": [{"column": "x", "op": ">"}]},
                    {"dataset": "d1", "filters": [{"column": "x", "op": "present"}] * 7},
                    {"filters": []}):
            with self.assertRaises(PD.PageInputError, msg=str(bad)):
                PD.resolve("filter_dataset_rows", bad)
        self.assertIsNone(PD.drivable("filter_dataset_rows", r["params"]))

    def test_explore_check_and_summary(self):
        ds = self.sim(fault={"type": "mean_shift", "delta": 3, "tau": 61})
        args = {"dataset": ds["id"], "filters": [{"column": "x", "op": ">", "value": 1.5}, {"column": "t", "op": "<=", "value": 100}],
                "sort": {"column": "x", "desc": True}, "limit": 5}
        p = PD.resolve("filter_dataset_rows", args)["params"]
        req = {"dataset": ds["id"], "filters": [{"column": "x", "op": ">", "value": "1.5"}, {"column": "t", "op": "<=", "value": "100"}],
               "sort": {"column": "x", "desc": True}, "limit": 200}
        self.assertEqual(PD.verify("filter_dataset_rows", p, req), [])
        self.assertTrue(PD.verify("filter_dataset_rows", p, dict(req, sort={"column": "x", "desc": False})))
        self.assertTrue(PD.verify("filter_dataset_rows", p, dict(req, filters=req["filters"][:1])))
        res = datapreview.data_explore(req)
        out, line = PD.summarize("filter_dataset_rows", req, res)
        self.assertIn(f"{res['total']} / {res['all']} 行符合条件", line)
        self.assertIn("按 x > 1.5，t ≤ 100 筛选", line)
        self.assertIn("按 x 降序排序", line)
        self.assertNotIn("rows", out)                    # 原始行不交给 AI
        self.assertEqual(out["matched"], res["total"])

    def test_profile(self):
        with self.assertRaises(PD.PageInputError):
            PD.resolve("profile_dataset", {})
        ds = api.data_transform({"dataset": self.sim()["id"], "op": "select", "columns": ["x"]})["dataset"]
        res = datapreview.data_profile({"dataset": ds["id"]})
        out, line = PD.summarize("profile_dataset", {"dataset": ds["id"]}, res)
        self.assertIn(f"{res['rows']} 行 × {len(res['columns'])} 列", line)
        self.assertIn("没有缺失值", line)
        self.assertTrue(all("hist" not in c and "top" not in c for c in out["columns"]))
        self.assertEqual(PD.verify("profile_dataset", {"dataset": ds["id"]}, {"dataset": ds["id"]}), [])


# ====================================================================== 数据体检
class HealthTests(Base):
    def test_resolve_and_drivable(self):
        r = PD.resolve("data_health_check", {"dataset": "d1"})
        self.assertNotIn("columns", r["params"])
        self.assertEqual({u["name"] for u in r["defaults_used"]}, {"columns", "time_col", "label_col"})
        self.assertIn("最大滞后阶数", PD.drivable("data_health_check", {"dataset": "d1", "max_lag": 30}))
        self.assertIsNone(PD.drivable("data_health_check", r["params"]))
        with self.assertRaises(PD.PageInputError):
            PD.resolve("data_health_check", {"dataset": "d1", "columns": "x"})

    def test_check_and_summary(self):
        ds = self.sim(process={"dim": 3, "corr": 0.4}, fault={"type": "mean_shift", "delta": 2, "tau": 61})
        p = PD.resolve("data_health_check", {"dataset": ds["id"], "columns": ["x2", "x1"], "time_col": ""})["params"]
        req = {"dataset": ds["id"], "columns": ["x1", "x2"], "time_col": ""}
        self.assertEqual(PD.verify("data_health_check", p, req), [])
        self.assertTrue(PD.verify("data_health_check", p, dict(req, columns=["x1"])))
        res = health_api.check(req)
        out, line = PD.summarize("data_health_check", req, res)
        self.assertIn(f"（{res['metrics']['n_rows']} 行，列 x1、x2）", line)
        flagged = [c["name"]["zh"] for c in res["checks"] if c["status"] in ("warn", "bad")]
        for nm in flagged:
            self.assertIn(nm, line)
        self.assertEqual(out["status"], res["status"])


# ====================================================================== 常用文献数据结构、结构与故障视图
class StructureTests(Base):
    def test_defaults_follow_the_page(self):
        cat = structures.catalog_api()
        s = next(x for x in cat["structures"] if x["key"] == "ar1")
        r = PD.resolve("structure_simulate", {"structure": "ar1"})
        p = r["params"]
        self.assertEqual(p["n"], 500)            # structviz.js：sv_n
        self.assertEqual(p["seed"], 1)           # structviz.js：sv_seed
        self.assertEqual(p["params"], {q["key"]: q["default"] for q in s["params"]})
        self.assertEqual(p["fault"]["type"], s["default_fault"]["type"])
        self.assertEqual(p["fault"]["delta"], s["default_fault"]["delta"])
        self.assertEqual(p["fault"]["tau"], 250)  # 行数的一半
        r = PD.resolve("structure_simulate", {"structure": "ar1", "n": 300, "fault": {"type": "cyclic"}})
        self.assertEqual(r["params"]["fault"]["tau"], 150)
        self.assertEqual(r["params"]["fault"]["period"], cat["faults"]["cyclic"]["params"][2]["default"])
        r = PD.resolve("structure_simulate", {"structure": "mvn_cs", "fault": {"type": "drift"}})
        self.assertEqual(r["params"]["fault"]["vars"], [0])
        r = PD.resolve("structure_simulate", {"structure": "te_like"})
        self.assertEqual((r["params"]["fault"]["root"], r["params"]["fault"]["mode"]), ("F_A", "propagate"))
        r = PD.resolve("structure_simulate", {"structure": "ar1", "fault": {"type": "none"}})
        self.assertEqual(r["params"]["fault"], {"type": "none"})

    def test_hard_warn_drivable(self):
        for bad in ({"structure": "nope"}, {"structure": "ar1", "params": {"phi": 1.2}},
                    {"structure": "ar1", "fault": {"type": "corr_change"}}, {"structure": "ar1", "n": 5},
                    {"structure": "causal_sem", "params": {"template": "zzz"}}):
            with self.assertRaises(PD.PageInputError, msg=str(bad)):
                PD.resolve("structure_simulate", bad)
        r = PD.resolve("structure_simulate", {"structure": "ar1", "n": 100, "fault": {"type": "mean_shift", "tau": 300}})
        self.assertTrue(any("超过行数" in w for w in r["warnings"]))
        self.assertIn("结构编辑器", PD.drivable("structure_simulate", {"structure": "ar1", "params": {"custom": {"ar": [0.5]}}}))
        self.assertIn("没有这些输入框", PD.drivable("structure_simulate", {"structure": "ar1", "fault": {"type": "mean_shift", "vars": [0]}}))
        self.assertIsNone(PD.drivable("structure_simulate", PD.resolve("structure_simulate", {"structure": "mvn_cs"})["params"]))

    def test_check_and_summary(self):
        p = PD.resolve("structure_simulate", {"structure": "ar1", "params": {"phi": 0.7}, "n": 300, "seed": 4})["params"]
        req = {"structure": "ar1", "params": {"phi": 0.7, "mu": 0, "sigma": 1}, "fault": {"type": "mean_shift", "delta": 1, "tau": 150},
               "n": 300, "seed": 4, "name": ""}
        self.assertEqual(PD.verify("structure_simulate", p, req), [])
        self.assertTrue(PD.verify("structure_simulate", p, dict(req, params={"phi": 0.5, "mu": 0, "sigma": 1})))
        res = structures.simulate_api(req)
        out, line = PD.summarize("structure_simulate", req, res)
        ds = res["dataset"]
        self.assertIn(f"（{ds['rows']} 行 × {len(ds['columns'])} 列，均值阶跃偏移 δ=1，从第 150 行开始，随机种子 4）", line)
        view = structures.dataset_view_api({"dataset": ds["id"]})
        out, line = PD.summarize("dataset_fault_view", {"dataset": ds["id"]}, view)
        self.assertIn(f"故障从第 {view['tau']} 行开始", line)
        self.assertNotIn("series", out)

    def test_view_resolve(self):
        with self.assertRaises(PD.PageInputError):
            PD.resolve("dataset_fault_view", {})
        self.assertEqual(PD.resolve("dataset_fault_view", {"dataset": "d3"})["params"], {"dataset": "d3"})
        self.assertIsNone(PD.drivable("dataset_fault_view", {"dataset": "d3"}))


# ====================================================================== 真实数据集：载入、案例分析
class CaseTests(Base):
    def test_open(self):
        for bad in ({}, {"kind": "zip"}, {"kind": "builtin"}, {"kind": "library"}, {"kind": "public"}):
            with self.assertRaises(PD.PageInputError, msg=str(bad)):
                PD.resolve("open_real_dataset", bad)
        key = realcases.datasets_api({})["builtin"][1]["key"]
        p = PD.resolve("open_real_dataset", {"kind": "builtin", "key": key})["params"]
        self.assertIsNone(PD.drivable("open_real_dataset", p))
        req = {"kind": "builtin", "key": key, "id": None, "name": "x"}
        self.assertEqual(PD.verify("open_real_dataset", p, req), [])
        res = realcases.open_api(req)
        out, line = PD.summarize("open_real_dataset", req, res)
        self.assertIn(f"（{res['dataset']['rows']} 行），数据集编号 {res['dataset']['id']}", line)
        self.assertIn(f"列 {res['plan']['column']}", line)

    def test_case_run(self):
        r = PD.resolve("run_case_analysis", {"dataset": "d1"})
        self.assertEqual({u["name"] for u in r["defaults_used"]}, {"column", "chart", "phase1"})
        for bad in ({}, {"dataset": "d1", "chart": "p"}, {"dataset": "d1", "phase1": 1}):
            with self.assertRaises(PD.PageInputError, msg=str(bad)):
                PD.resolve("run_case_analysis", bad)
        self.assertIn("标签列", PD.drivable("run_case_analysis", {"dataset": "d1", "label_col": "y"}))
        self.assertIn("子组列", PD.drivable("run_case_analysis", {"dataset": "d1", "chart": "imr", "by": "g"}))
        key = realcases.datasets_api({})["builtin"][1]["key"]
        ds = realcases.open_api({"kind": "builtin", "key": key})["dataset"]
        p = PD.resolve("run_case_analysis", {"dataset": ds["id"], "chart": "ewma"})["params"]
        auto = realcases.run_api({"dataset": ds["id"]})
        req = {"dataset": ds["id"], "column": auto["plan"]["column"], "chart": "ewma", "phase1": auto["plan"]["phase1"]}
        self.assertEqual(PD.verify("run_case_analysis", p, req), [])
        self.assertTrue(PD.verify("run_case_analysis", p, dict(req, chart="imr")))
        res = realcases.run_api(req)
        out, line = PD.summarize("run_case_analysis", req, res)
        ff = PD._first_flag(res["result"])
        n = sum(int(q.get("n_flagged") or 0) for q in res["result"]["panels"])
        self.assertIn(f"列 {res['plan']['column']}", line)
        self.assertIn("EWMA", line)
        self.assertIn(f"前 {res['plan']['phase1']} ", line)
        self.assertIn(f"第 {ff[0]} 个点第一次报警，共 {n} 个报警点" if ff else "没有报警点", line)
        self.assertEqual(out["first_alarm_point"], ff[0] if ff else None)


class CatalogTests(unittest.TestCase):
    def test_every_tool_is_listed_and_open_to_local_apps(self):
        t = PD.catalog_text()
        for tool in G.SPECS:
            self.assertIn(f"- {tool}（", t)
            self.assertIn(tool, PD.AGENT_TOOLS)
            self.assertIn(PD.PAGES[tool]["api"], PD.CAPTURE_APIS)

    def test_drivers_exist_for_every_tool(self):
        js = (STATIC / "pagedrive_data.js").read_text("utf-8")
        for tool in G.SPECS:
            self.assertIn(f"async {tool}(act)", js)
        self.assertNotRegex(js, r"#[0-9a-fA-F]{3,6}\b")       # 颜色只用 CSS 变量


if __name__ == "__main__":
    unittest.main()
