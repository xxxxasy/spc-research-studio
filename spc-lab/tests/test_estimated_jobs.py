"""估计参数模式走后台任务：有进度、能取消、有计算量上限，结果带智能解读（检查报告第 14 条）。"""
import os
import time
import unittest
from pathlib import Path
from unittest import mock

from spc_lab.studio import jobs, phase1_api
from spc_lab.studio.api import InputError

STATIC = Path(__file__).resolve().parents[1] / "spc_lab" / "studio" / "static"
REQ = {"process": {}, "charts": [{"type": "shewhart"}, {"type": "ewma", "lam": 0.1}],
       "fault": {"type": "mean_shift", "deltas": [0.5, 1.0]}, "target_arl0": 370, "precision": "fast",
       "phase1": {"m": 30}, "seed": 2}
MV_REQ = {"process": {"dim": 10}, "charts": [{"type": "library", "method": "mewma"}],
          "fault": {"type": "mean_shift", "deltas": [1.0]}, "target_arl0": 200, "precision": "fine",
          "phase1": {"m": 100}, "seed": 3}


def _strip(r):
    r = dict(r)
    r.pop("seconds", None)
    return r


class EstimatedJobTests(unittest.TestCase):
    def test_job_matches_sync_and_has_interpretation(self):
        sync = phase1_api.arl_estimated(dict(REQ))
        it = sync["interpretation"]
        self.assertIn(it["level"], ("good", "warn"))
        self.assertTrue(it["zh"]["headline"] and it["en"]["headline"])
        self.assertTrue(any("SDARL₀ / 目标" in c[1] for c in it["zh"]["checks"]))
        self.assertTrue(any("δ = 0.5" in f for f in it["zh"]["findings"]))
        j = jobs.start({"kind": "arl_estimated", "payload": dict(REQ)})
        st = jobs.wait(j["job_id"], timeout=120)
        self.assertEqual(st["state"], "done", st)
        self.assertEqual(_strip(st["result"]), _strip(sync))

    def test_adjusted_limits_not_claimed_as_validation(self):
        r = phase1_api.arl_estimated(dict(REQ, charts=[{"type": "ewma", "lam": 0.1}], phase1={"m": 30, "limits": "aarl"}))
        txt = " ".join(c[1] for c in r["interpretation"]["zh"]["checks"])
        # 表里现在就是独立样本上的值：不再写“按构造等于目标”，写明是独立验证和份数
        self.assertIn("独立验证", txt)
        self.assertNotIn("按构造等于目标", txt)
        row = r["results"][0]
        self.assertTrue(row["ic_independent"])
        self.assertEqual(row["ic"]["aarl"], row["validation"]["aarl"])
        self.assertNotAlmostEqual(row["ic"]["aarl"], 370.0, places=1)
        # 2026-12-22（复核 M2）：结果另附全新第一阶段样本上的独立验证，说明改为引用独立验证值
        self.assertTrue(any("独立验证" in c for c in r["interpretation"]["zh"]["cautions"]))
        self.assertIn("独立验证 AARL₀", txt)

    def test_progress_and_cancel(self):
        with mock.patch.dict(os.environ, {"SPC_LAB_CALCACHE": "0"}):
            j = jobs.start({"kind": "arl_estimated", "payload": dict(MV_REQ)})
            seen = 0.0
            for _ in range(200):
                st = jobs.status(j)
                seen = max(seen, st["progress"])
                if st["state"] == "running" and seen > 0:
                    break
                time.sleep(0.05)
            time.sleep(0.3)
            jobs.cancel(j)
            t0 = time.time()
            st = jobs.wait(j["job_id"], timeout=60)
        self.assertEqual(st["state"], "cancelled", st)
        self.assertLess(time.time() - t0, 30)
        self.assertGreater(seen, 0.0)

    def test_workload_cap_refuses_with_clear_message(self):
        w_fast = phase1_api.estimate_work(*self._work_args("fast"))
        w_fine = phase1_api.estimate_work(*self._work_args("fine"))
        self.assertGreater(w_fine["units"], w_fast["units"])
        with mock.patch.dict(os.environ, {"SPC_LAB_EST_MAX_WORK": "1e6"}):
            with self.assertRaises(InputError) as cm:
                phase1_api.arl_estimated(dict(MV_REQ))
        self.assertIn("计算量太大", str(cm.exception))
        self.assertIn("精度", str(cm.exception))
        big = dict(MV_REQ, process={"dim": 20}, target_arl0=1000,
                   charts=[{"type": "library", "method": m} for m in ("mewma", "mcusum", "hotelling_t2")])
        with self.assertRaises(InputError):
            phase1_api.arl_estimated(big)          # 缺省上限下也会拒绝明显算不完的设置

    def _work_args(self, prec):
        from spc_lab.engine import estimated
        from spc_lab.studio.api import _charts, parse_process
        proc = parse_process(MV_REQ["process"])
        return (proc, _charts(MV_REQ, proc), [1.0], 200, estimated.parse_settings({"m": 100}, 10), prec)

    def test_frontend_uses_background_job(self):
        js = (STATIC / "sim.js").read_text(encoding="utf-8")
        self.assertIn('runJob("arl_estimated"', js)
        self.assertIn('runJob("phase1_size"', js)
        self.assertIn('insightBlock(res.interpretation, "arl_estimated"', js)


if __name__ == "__main__":
    unittest.main()
