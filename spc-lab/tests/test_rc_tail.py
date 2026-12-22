"""发布前复查（尾批）的修复：并行任务进度与取消、线性代数线程数、可解释报警措辞、报告草稿里的图名、
ARL 解读的统一判据、热流计案例的结论、论文页面板默认展开。"""
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from collections import OrderedDict
from pathlib import Path
from unittest import mock

import numpy as np

from spc_lab import blas_env
from spc_lab.engine import jobctl
from spc_lab.studio import draft, interpret, parallel, realcases, samples
from spc_lab.studio.store import STORE

LAB = Path(__file__).resolve().parents[1]
REPO = LAB.parent
STATIC = LAB / "spc_lab" / "studio" / "static"
HAVE_REPO = (samples.DATA_DIR / "nist_heat_flow_meter" / "heat_flow_meter.csv").is_file()


# ---------------------------------------------------------------- 子进程里跑的顶层函数（spawn 按名字找）
def _stubborn(task):
    """不检查取消标志、要算很久的“图”（模拟卡在启动或不检查取消的计算里）。"""
    time.sleep(float(task))
    return task


def _slow_progress(task):
    for i in range(1, 11):
        jobctl.report(i / 10.0)
        time.sleep(0.25)
    return task


class _Rec:
    """记录每次进度报告的“当前任务”。"""

    def __init__(self):
        self.values = []
        self.cancelled = False

    def set_progress(self, frac, msg=None):
        self.values.append(float(frac))


# ====================================================================== M18 并行扫描的进度与取消
@mock.patch.dict(os.environ, {"SPC_LAB_WORKERS": "2"})
class ParallelProgressCancel(unittest.TestCase):
    def test_cancel_takes_effect_within_seconds_even_if_children_ignore_it(self):
        tok = jobctl.Token()
        threading.Timer(2.0, tok.cancel).start()
        t0 = time.time()
        with jobctl.use(tok):
            with self.assertRaises(jobctl.JobCancelled):
                parallel.run_charts(_stubborn, [60.0, 60.0], True)
        dt = time.time() - t0
        # 以前 shutdown(wait=True) 要等子进程把手上 60 秒的图算完
        self.assertLess(dt, 2.0 + parallel.CANCEL_GRACE_S + 6.0, f"取消用了 {dt:.1f} 秒")

    def test_progress_moves_while_charts_are_running(self):
        tok = jobctl.Token()
        seen = []
        stop = threading.Event()

        def watch():
            while not stop.is_set():
                seen.append(tok.progress)
                time.sleep(0.1)
        th = threading.Thread(target=watch, daemon=True)
        th.start()
        try:
            with jobctl.use(tok):
                out = parallel.run_charts(_slow_progress, ["a", "b"], True)
        finally:
            stop.set()
            th.join(2)
        self.assertEqual(out, ["a", "b"])
        mid = [v for v in seen if 0.0 < v < 1.0]
        self.assertTrue(len(set(mid)) >= 2, f"图算完之前进度应当推进：{sorted(set(seen))[:10]}")
        self.assertIn("总进度", tok.message)

    @mock.patch.dict(os.environ, {"SPC_LAB_CALCACHE": "0"})
    def test_calibration_reports_progress_inside_the_first_round(self):
        from spc_lab.engine.calibrate import calibrate_mc_bisect
        from spc_lab.engine.charts import ChartSpec
        from spc_lab.engine.process import ProcessSpec
        rec = _Rec()
        with jobctl.use(rec):
            calibrate_mc_bisect(ProcessSpec(), ChartSpec(type="ewma", lam=0.1), 370.4, 1.0,
                                n_runs=1000, max_runs=4000, seed=7)
        end1 = 1000 / 4000.0
        inside = [v for v in rec.values if 0.0 < v < end1]
        self.assertTrue(inside, f"第一轮（{end1:.2f} 之前）里应有进度报告：{rec.values[:8]}")
        self.assertEqual(rec.values, sorted(rec.values))    # 进度只增不减


# ====================================================================== M19 线性代数库的线程数
class BlasThreads(unittest.TestCase):
    def test_defaults_do_not_override(self):
        env = {"OPENBLAS_NUM_THREADS": "3", "MKL_NUM_THREADS": " "}
        done = blas_env.limit_blas_threads(env=env)
        self.assertEqual(env["OPENBLAS_NUM_THREADS"], "3")
        self.assertEqual(env["MKL_NUM_THREADS"], "1")
        self.assertEqual(env["OMP_NUM_THREADS"], "1")
        self.assertNotIn("OPENBLAS_NUM_THREADS", done)

    def _run(self, code, **extra):
        env = {k: v for k, v in os.environ.items() if k not in blas_env.BLAS_VARS}
        env.update(extra, PYTHONPATH=str(LAB))
        return subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, timeout=120,
                              cwd=tempfile.gettempdir()).stdout.strip()

    def test_server_sets_defaults_before_numpy(self):
        out = self._run("import os, spc_lab.studio.server; print(os.environ['OPENBLAS_NUM_THREADS'], os.environ['OMP_NUM_THREADS'])")
        self.assertEqual(out, "1 1")
        out = self._run("import os, spc_lab.studio.server; print(os.environ['OPENBLAS_NUM_THREADS'])", OPENBLAS_NUM_THREADS="4")
        self.assertEqual(out, "4")
        # 包本身不导入 numpy：入口文件最前面设的值对 numpy 有效
        self.assertEqual(self._run("import sys, spc_lab.studio, spc_lab.blas_env; print('numpy' in sys.modules)"), "False")

    def test_entry_points_call_it_first(self):
        main = (LAB / "spc_lab" / "studio" / "__main__.py").read_text(encoding="utf-8")
        self.assertLess(main.index("limit_blas_threads()"), main.index("from .server import serve"))
        srv = (LAB / "spc_lab" / "studio" / "server.py").read_text(encoding="utf-8")
        self.assertLess(srv.index("limit_blas_threads()"), srv.index("from . import (analysis"))
        app = (REPO / "desktop" / "app.py").read_text(encoding="utf-8")
        self.assertLess(app.index("limit_blas_threads()"), app.index("from spc_lab.studio import"))

    def test_parallel_children_still_get_their_own_share(self):
        with mock.patch.dict(os.environ, {"OPENBLAS_NUM_THREADS": "1"}), \
                mock.patch.object(blas_env, "DEFAULTED", ["OPENBLAS_NUM_THREADS"]):
            with parallel._child_blas_threads(2):
                self.assertEqual(os.environ["OPENBLAS_NUM_THREADS"], "2")
            self.assertEqual(os.environ["OPENBLAS_NUM_THREADS"], "1")
        with mock.patch.dict(os.environ, {"OPENBLAS_NUM_THREADS": "3"}), mock.patch.object(blas_env, "DEFAULTED", []):
            with parallel._child_blas_threads(2):
                self.assertEqual(os.environ["OPENBLAS_NUM_THREADS"], "3")   # 用户自己设的不动


# ====================================================================== 可解释报警：方差变小时不写“波动变大”
class AlarmVarianceDirection(unittest.TestCase):
    def test_model_name_follows_ratio(self):
        from spc_lab.stats import alarm
        self.assertEqual(alarm.model_name("variance", 0.46)[0], "波动变小")
        self.assertEqual(alarm.model_name("variance", 1.8)[0], "波动变大")
        self.assertEqual(alarm.model_name("step_variance", 0.46)[0], "均值阶跃 + 波动变小")
        self.assertEqual(alarm.model_name("step_variance", 2.0)[1], "Step shift plus more variability")
        self.assertEqual(alarm.model_name("step")[0], "均值阶跃")

    def test_explain_names_match_fitted_ratio(self):
        from spc_lab.stats import alarm
        rng = np.random.default_rng(3)
        x = np.concatenate([rng.normal(0, 1, 300), rng.normal(0, 1, 30), rng.normal(3.5, 0.3, 40)])
        r = alarm.explain(x[:, None], ["x"], 300, alarm=365)
        checked = 0
        for m in r["models"]:
            if m.get("sd_ratio") is not None:
                checked += 1
                self.assertIn("变小" if m["sd_ratio"] < 1 else "变大", m["name"], m)
        self.assertGreater(checked, 0)
        bi = r["best_info"]
        if bi.get("sd_ratio") is not None:
            best = next(m for m in r["models"] if m["model"] == r["best"])
            self.assertIn("变小" if bi["sd_ratio"] < 1 else "变大", best["name"])

    def test_interpretation_says_smaller(self):
        r = {"names": ["x"], "p": 1, "best": "variance", "ref_rows": 200, "n_alarms": 3, "alarm": 250, "alarm_label": "251",
             "method": "shewhart", "models": [{"model": "variance", "name": "波动变小", "name_en": "Decrease in variability",
                                                "weight": 0.9}],
             "best_info": {"model": "variance", "change_label": "230", "delay": 20, "sd_ratio": 0.46, "ci_rows": [225, 232]}}
        it = interpret.alarm(r)
        txt = " ".join(it["zh"]["findings"]) + it["zh"]["headline"]
        self.assertIn("波动变小", txt)
        self.assertNotIn("波动变大", txt)
        self.assertIn("decreased", " ".join(it["en"]["findings"]))


# ====================================================================== 报告草稿：界面上的图名
class DraftChartNames(unittest.TestCase):
    def test_compare_uses_display_names(self):
        req = {"mode": "labeled", "charts": [{"type": "shewhart"}, {"type": "ewma", "lambda": 0.1}, {"type": "cusum"},
                                              {"type": "library", "method": "mewma"}, {"type": "library", "method": "custom_gone"}]}
        zh = draft.method_sentence("/api/compare", req, "zh")
        self.assertIn("EWMA（λ=0.1）", zh)
        self.assertIn("CUSUM（k=0.5）", zh)
        self.assertIn("MEWMA", zh)
        self.assertIn("控制图库方法", zh)          # 方法已不在时不露内部名
        for raw in ("library", "shewhart、", " ewma", "custom_gone"):
            self.assertNotIn(raw, zh)
        en = draft.method_sentence("/api/arl", {"charts": [{"type": "ewma", "lambda": 0.2}], "target_arl0": 370}, "en")
        self.assertIn("EWMA (λ=0.2)", en)

    def test_user_name_kept(self):
        zh = draft.method_sentence("/api/arl", {"charts": [{"type": "ewma", "lambda": 0.1, "name": "我的 EWMA"}]}, "zh")
        self.assertIn("我的 EWMA", zh)


# ====================================================================== ARL 解读：一个判据
class ArlOneCriterion(unittest.TestCase):
    def _row(self, name, a0, se, st=None):
        x = {"name": name, "display": name, "arl0": a0, "arl0_mcse": se, "oc": [{"delta": 1.0, "arl": 10.0 + a0 / 100, "mcse": 0.2}]}
        if st:
            x["status"] = st
        return x

    def test_on_target_is_not_called_biased(self):
        r = {"target_arl0": 370, "results": [self._row("EWMA（λ=0.1）", 353.5, 3.0, "ok"), self._row("CUSUM（k=0.5）", 368.0, 3.0, "ok")]}
        it = interpret.arl_study(r)
        zh = it["zh"]
        self.assertTrue(any("353.5" in c[1] and "达标" in c[1] for c in zh["checks"]))
        allc = " ".join(zh["cautions"])
        self.assertNotIn("偏离", allc)
        self.assertNotIn("比较会偏", allc)
        self.assertNotIn("不完全相同", zh["headline"])
        self.assertTrue(any("在容差内" in c and "353.5" in c for c in zh["cautions"]))
        self.assertEqual(it["level"], "good")

    def test_old_results_without_status_use_same_rule(self):
        r = {"target_arl0": 370, "results": [self._row("A", 353.5, 3.0), self._row("B", 300.0, 3.0)]}
        it = interpret.arl_study(r)
        checks = {c[1].split("：")[0]: c for c in it["zh"]["checks"]}
        self.assertTrue(checks["A"][0])
        self.assertFalse(checks["B"][0])
        self.assertIn("偏离目标", checks["B"][1])


# ====================================================================== 热流计案例：说清规则组合的在控 ARL₀
class HeatFlowCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.p = mock.patch.dict(os.environ, {"SPC_LAB_HOME": self.tmp})
        self.p.start()
        STORE.clear()

    def tearDown(self):
        STORE.clear()
        self.p.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_default_phase1_for_individuals(self):
        self.assertEqual(realcases._default_phase1(195), 97)
        self.assertEqual(realcases._default_phase1(1000), 333)
        self.assertEqual(realcases._default_phase1(60), 30)

    @unittest.skipUnless(HAVE_REPO, "需要仓库的 datasets 目录")
    def test_heat_flow_conclusion_explains_rules(self):
        o = realcases.open_api({"kind": "builtin", "key": "nist_heat_flow_meter"})
        ds = o["dataset"]["id"] if isinstance(o.get("dataset"), dict) else o["dataset"]
        r = realcases.run_api({"dataset": ds})
        ci = r["case_interpretation"]
        head = ci["zh"]["headline"]
        self.assertNotIn("过程失控", head.replace("不能断定过程失控", ""))
        self.assertIn("ARL₀≈92", head)
        self.assertEqual(ci["level"], "warn")
        txt = " ".join(r["diagnosis"]["zh"])
        self.assertIn("合在一起的在控 ARL₀≈92", txt)
        self.assertIn("只用规则 1", txt)
        self.assertNotIn("报警明显偏多，说明过程变了", txt)

    def test_real_shift_is_still_out_of_control(self):
        rng = np.random.default_rng(5)
        x = np.concatenate([rng.normal(10, 1, 120), rng.normal(14, 1, 80)])
        ds = STORE.add("shift", OrderedDict([("y", x)]), "imported", {"file": "shift.csv"})
        r = realcases.run_api({"dataset": ds.id})
        mix = realcases.rule_mix(r["plan"], r["result"])
        self.assertFalse(mix["dominated"])
        self.assertNotIn("不能断定过程失控", r["case_interpretation"]["zh"]["headline"])


# ====================================================================== 论文页：“自动填入”“导出”默认展开
class PaperPanelsOpen(unittest.TestCase):
    def test_panels_open_by_default(self):
        js = (STATIC / "paper.js").read_text(encoding="utf-8")
        self.assertRegex(js, r'id: "paperTools", "data-open": ""')
        self.assertRegex(js, r'id: "paperExport", "data-open": ""')
        self.assertIn('S.justCreated = true', js)
        self.assertIn('b._pu.set(true)', js)
        common = (STATIC / "common.js").read_text(encoding="utf-8")
        self.assertIn('!p.hasAttribute("data-open")', common)   # enhancePanels 认这个属性


if __name__ == "__main__":
    unittest.main()
