"""P2：残差图、成对模拟、沙箱检查、比较闸门与编排器（离线模拟模型）的测试。"""
import json
import os
import shutil
import stat
import tempfile
import unittest
from pathlib import Path

try:
    import numpy as np
    HAVE_NUMPY = True
except ImportError:
    HAVE_NUMPY = False

ROOT = Path(__file__).resolve().parents[1]

if HAVE_NUMPY:
    from spc_lab.engine import ChartSpec, FaultSpec, ProcessSpec, make_rng, simulate_run_lengths, summarize
    from spc_lab.engine.compare import relative_improvement
    from spc_lab.orchestrator import OrchestratorError, Run
    from spc_lab.orchestrator.mock import DUAL_EWMA
    from spc_lab.sandbox import check_plugin_source, run_task

SMALL_TOPIC = {
    "schema": "spc-lab-topic/1", "title": "测试课题", "question": "测试",
    "process_grid": [{"model": "ar1", "phi": 0.5}],
    "known_parameters": ["phi"], "target_arl0": 100,
    "deltas": [0.5, 1.0], "focus_deltas": [0.5],
    "baselines": [{"type": "ewma", "lambda": 0.1}, {"type": "ewma", "lambda": 0.1, "residual": True}],
    "screening": {"process_indices": [0], "deltas": [0.5], "n_cal": 1500, "n_val": 1500, "n_oc": 500,
                  "tolerance": 0.1, "precision": 0.1},
    "full": {"n_cal": 2000, "n_val": 2000, "n_oc": 800, "tolerance": 0.1, "precision": 0.1},
    "budget": {"n_seed_ideas": 2, "max_engineer": 2, "timeout_s": 600},
    "seed": 7,
}


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class EngineP2Tests(unittest.TestCase):
    def test_residual_shewhart_matches_iid_arl(self):
        # φ 已知时残差为 iid N(0,1)，残差 Shewhart(h=3) 的 ARL0 应为 370.4
        r = summarize(simulate_run_lengths(ProcessSpec("ar1", phi=0.7), ChartSpec("shewhart", residual=True, phi_model=0.7),
                                           3.0, 20000, 8000, make_rng(3)))
        self.assertLess(abs(r["restricted_mean"] - 370.398), 4 * r["mcse"])

    def test_paired_mode_gives_identical_paths(self):
        p, f = ProcessSpec("ar1", phi=0.5), FaultSpec("mean_shift", 0.5)
        a = simulate_run_lengths(p, ChartSpec("ewma", lam=0.1), 3.0, 800, 3000, make_rng(1), f, paired=True)
        b = simulate_run_lengths(p, ChartSpec("ewma", lam=0.1, name="copy"), 3.0, 800, 3000, make_rng(1), f, paired=True)
        np.testing.assert_array_equal(a.run_length, b.run_length)
        # 不同方法在同一随机流上：高控制限的方法逐路径不会更早报警
        c = simulate_run_lengths(p, ChartSpec("ewma", lam=0.1), 3.5, 800, 3000, make_rng(1), f, paired=True)
        self.assertTrue(np.all(c.run_length >= a.run_length))

    def test_relative_improvement(self):
        base = np.array([10.0, 20.0, 30.0, 40.0])
        new = base * 0.5
        r = relative_improvement(new, base)
        self.assertAlmostEqual(r["r"], 0.5)
        self.assertGreater(r["se_r"], 0)


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class SandboxTests(unittest.TestCase):
    def test_static_check(self):
        self.assertEqual(check_plugin_source(DUAL_EWMA), [])
        bad = ("import subprocess\nimport numpy as np\nclass Method:\n"
               "    def __init__(self, n, params): self.f = open('x')\n"
               "    def update(self, x, t): return x.__class__\n"
               "    def keep(self, m): np.save('a', m)\n")
        errs = " ".join(check_plugin_source(bad))
        for frag in ("subprocess", "open", "__class__", ".save", "keep 的参数"):
            self.assertIn(frag, errs)

    def test_subprocess_has_no_api_keys_and_reports_errors(self):
        os.environ["SPC_FAKE_API_KEY"] = "secret"
        try:
            with tempfile.TemporaryDirectory() as d:
                d = Path(d)
                leak = d / "leak.py"
                # 运行时错误必须被捕获并返回，而不是让编排器崩溃
                leak.write_text("import numpy as np\nclass Method:\n    def __init__(self, n, params):\n"
                                "        self.n = n\n    def update(self, x, t):\n        return np.ones(3)\n"
                                "    def keep(self, mask):\n        pass\n", encoding="utf-8")
                cfg = {"schema": "spc-lab-experiment/1", "seed": 1, "process": {},
                       "charts": [{"type": "plugin", "plugin_path": str(leak)}],
                       "calibration": {"target_arl0": 50, "n_cal": 200, "n_val": 200}, "faults": [], "n_oc": 10}
                res = run_task({"task": "experiment", "config": cfg}, d, "t")
                self.assertFalse(res["ok"])
                self.assertIn("形状", res["error"])
                from spc_lab.sandbox import child_env
                env = child_env()
                self.assertNotIn("SPC_FAKE_API_KEY", env)
                self.assertFalse(any("KEY" in k or "TOKEN" in k for k in env))
        finally:
            os.environ.pop("SPC_FAKE_API_KEY")


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class OrchestratorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.topic = self.tmp / "topic.json"
        self.topic.write_text(json.dumps(SMALL_TOPIC, ensure_ascii=False), encoding="utf-8")

    def tearDown(self):
        for p in self.tmp.rglob("contract.json"):
            os.chmod(p, stat.S_IRUSR | stat.S_IWUSR)
        shutil.rmtree(self.tmp)

    def new_run(self, rid="r1"):
        return Run.init(self.topic, self.tmp / "runs", rid, None, mock=True)

    def test_full_flow_with_gates(self):
        run = self.new_run()
        self.assertEqual(run.state["pending_gate"], "H0")
        self.assertTrue((run.dir / "review" / "H0.md").exists())
        # 检查权限位而不是 os.access：root 用户（如 Docker、云端容器）对只读文件也有写权限，
        # os.access 会返回 True，导致测试在这些环境里误报失败
        mode = (run.dir / "contract.json").stat().st_mode
        self.assertFalse(mode & (stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH))
        with self.assertRaises(OrchestratorError):
            run.approve("H1", "我", select=["I1"])          # 不是当前审核点
        with self.assertRaises(OrchestratorError):
            run.approve("H0", " ")                          # 必须署名
        run.approve("H0", "我")
        run.step(progress=lambda m: None)
        self.assertEqual(run.state["pending_gate"], "H1")
        with self.assertRaises(OrchestratorError):
            run.approve("H1", "我")                         # H1 必须选择想法
        with self.assertRaises(OrchestratorError):
            run.approve("H1", "我", select=["I9"])
        run.approve("H1", "我", select=["I2"])             # I2 的首版代码会被静态检查拦下
        run.step(progress=lambda m: None)
        self.assertEqual(run.state["pending_gate"], "H2")
        self.assertTrue(run.state["baselines"]["sanity"]["ok"])
        run.approve("H2", "我")
        run.step(progress=lambda m: None)
        st = run.state
        self.assertEqual(st["status"], "done")
        i1, i2 = run.idea("I1"), run.idea("I2")
        self.assertEqual(i1["status"], "not_selected")
        self.assertIn("static_errors", i2["history"][0])
        self.assertIn(i2["status"], ("full_pass", "full_fail"))
        gate = i2["full"]["gate"]
        self.assertEqual(len(gate["cells"]), 2)
        self.assertTrue((run.dir / "review" / "S5.md").exists())
        actions = [json.loads(l)["gate"] for l in (run.dir / "approvals.jsonl").read_text().splitlines()]
        self.assertEqual(actions, ["H0", "H1", "H2"])

    def test_revise_regenerates_and_reject_stops(self):
        run = self.new_run("r2")
        run.approve("H0", "我")
        run.step(progress=lambda m: None)
        run.revise("H1", "我", "请考虑非正态")
        run.step(progress=lambda m: None)
        self.assertEqual([i["status"] for i in run.state["ideas"]], ["withdrawn", "withdrawn", "proposed", "proposed"])
        self.assertEqual(run.state["proposed_order"][0][0], "I")
        run.reject("H1", "我", "方向不对")
        self.assertEqual(run.state["status"], "stopped")

    def test_contract_tamper_detected(self):
        run = self.new_run("r3")
        cpath = run.dir / "contract.json"
        os.chmod(cpath, stat.S_IRUSR | stat.S_IWUSR)
        c = json.loads(cpath.read_text(encoding="utf-8"))
        c["target_arl0"] = 200
        cpath.write_text(json.dumps(c), encoding="utf-8")
        with self.assertRaises(OrchestratorError):
            Run(run.dir)


if __name__ == "__main__":
    unittest.main()
