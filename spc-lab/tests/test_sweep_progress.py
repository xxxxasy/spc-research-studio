"""ARL 扫描的实时进度（每张图一行）和结果表的短名称。"""
import os
import time
import unittest
from unittest import mock

from spc_lab.engine.charts import ChartSpec
from spc_lab.studio import jobs
from spc_lab.studio.phase1_api import _display
from spc_lab.studio.sweep import sweep_api

REQ = {"process": {}, "charts": [{"type": "shewhart"}, {"type": "ewma", "lam": 0.1}],
       "fault": {"type": "mean_shift"}, "deltas": [0.5, 1.0, 2.0], "precision": "fast",
       "n_runs": 300, "max_runs": 1200, "n_oc": 6000, "seed": 11}


class DisplayNameTests(unittest.TestCase):
    def test_only_changed_params_in_short_name(self):
        c = ChartSpec(type="library", method="mewma", params={})
        self.assertNotIn("（", _display(c))
        self.assertIn("lam=0.2", _display(ChartSpec(type="library", method="mewma", params={"lam": 0.2})))
        self.assertIn("lam=", _display(c, True))     # 完整名称列出全部参数（悬停提示用）

    def test_sweep_result_has_full_name(self):
        r = sweep_api(dict(REQ, n_oc=300, deltas=[1.0]))
        for c in r["charts"]:
            self.assertIn("display_full", c)


@mock.patch.dict(os.environ, {"SPC_LAB_WORKERS": "1", "SPC_LAB_CALCACHE": "0"})
class ProgressDetailTests(unittest.TestCase):
    def test_job_status_reports_per_chart_progress(self):
        j = jobs.start({"kind": "sweep", "payload": dict(REQ)})
        seen = []
        t0 = time.time()
        while time.time() - t0 < 120:
            st = jobs.status({"job_id": j["job_id"]})
            if st.get("detail"):
                seen.append(st["detail"])
            if st["state"] in ("done", "error", "cancelled"):
                break
            time.sleep(0.02)
        self.assertEqual(st["state"], "done", st.get("error"))
        self.assertIsNone(st.get("detail"))          # 结束后不再带分图进度
        self.assertTrue(seen, "运行中应能看到分图进度")
        rows = seen[-1]["charts"]
        self.assertEqual(len(rows), 2)
        self.assertTrue(all({"name", "frac", "text"} <= set(r) for r in rows))
        texts = " ".join(r["text"] for d in seen for r in d["charts"])
        self.assertTrue(any(k in texts for k in ("校准", "偏移", "完成")), texts)


class EstimatedTauTests(unittest.TestCase):
    def test_fault_start_gives_ced(self):
        from spc_lab.studio.phase1_api import arl_estimated
        req = {"process": {"dim": 3}, "charts": [{"type": "library", "method": "hotelling_t2", "params": {}}],
               "fault": {"type": "mean_shift", "deltas": [1.5], "tau": 11}, "target_arl0": 100, "precision": "fast",
               "phase1": {"m": 200, "n": 1, "sigma_est": "mr", "limits": "aarl"}}
        r = arl_estimated(req)
        self.assertEqual((r["tau"], r["oc_kind"], r["tau_fault"]), (10, "CED", 11))
        r0 = arl_estimated({**req, "fault": {**req["fault"], "tau": 1}})
        self.assertEqual(r0["oc_kind"], "ARL1")


if __name__ == "__main__":
    unittest.main()
