"""后台任务（studio/jobs.py）、取消与进度（engine/jobctl.py）、校准缓存（engine/calcache.py）、
多图并行（studio/parallel.py，并行结果与逐个算逐字节相同）以及机器学习控制图的小改动。"""
import json
import math
import os
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from spc_lab.engine import calcache, jobctl
from spc_lab.engine.calibrate import calibrate
from spc_lab.engine.charts import ChartSpec
from spc_lab.engine.process import ProcessSpec
from spc_lab.engine.simulate import calibrate_h, make_rng, simulate_records, simulate_run_lengths
from spc_lab.studio import jobs, parallel, resources
from spc_lab.studio.api import InputError, arl_study
from spc_lab.studio.sweep import sweep_api

P = ProcessSpec()
EWMA = ChartSpec("ewma", lam=0.1)
STATIC = Path(__file__).resolve().parents[1] / "spc_lab" / "studio" / "static"
SWEEP_REQ = {"process": {}, "charts": [{"type": "shewhart"}, {"type": "ewma", "lam": 0.1}],
             "fault": {"type": "mean_shift"}, "deltas": [0.5, 1.0], "precision": "fast",
             "n_runs": 300, "max_runs": 1200, "n_oc": 300, "seed": 3}
ARL_REQ = {"process": {}, "charts": [{"type": "shewhart"}, {"type": "cusum", "k": 0.5}],
           "fault": {"type": "mean_shift", "deltas": [1.0]}, "n_cal": 500, "n_val": 500, "n_oc": 300, "seed": 5}


def _strip(res):
    """去掉与计算无关的字段（用时、缓存标记）后规范化成 JSON 文字。"""
    res = json.loads(json.dumps(res, ensure_ascii=False, default=str))
    res.pop("seconds", None)
    for c in res.get("charts", []) + res.get("results", []):
        c.pop("seconds", None)
        (c.get("calibration") or {}).pop("cached", None)
    return json.dumps(res, ensure_ascii=False, sort_keys=True)


class CancelProgressTests(unittest.TestCase):
    def test_default_unchanged_and_progress(self):
        a = simulate_run_lengths(P, EWMA, 2.7, 200, 3000, make_rng(1, 2))
        seen = []
        b = simulate_run_lengths(P, EWMA, 2.7, 200, 3000, make_rng(1, 2), progress=seen.append)
        np.testing.assert_array_equal(a.run_length, b.run_length)
        self.assertTrue(seen and all(0 <= f <= 1 for f in seen) and seen == sorted(seen))

    def test_cancel_token_stops_simulation(self):
        tok = jobctl.Token()
        tok.cancel()
        with self.assertRaises(jobctl.JobCancelled):
            simulate_run_lengths(P, EWMA, 50.0, 50, 100000, make_rng(1), cancel=tok)
        with self.assertRaises(jobctl.JobCancelled):
            simulate_records(P, EWMA, 50, 100000, make_rng(1), 50.0, cancel=lambda: True)
        with jobctl.use(tok):   # 不传参数：用上下文里的当前任务
            with self.assertRaises(jobctl.JobCancelled):
                simulate_run_lengths(P, EWMA, 50.0, 50, 100000, make_rng(1))
        self.assertFalse(issubclass(jobctl.JobCancelled, (RuntimeError, ValueError)))

    def test_scopes_map_progress(self):
        tok = jobctl.Token()
        with jobctl.use(tok), jobctl.scope(0.5, 1.0), jobctl.scope(0.0, 0.5):
            jobctl.report(0.5, "半程")
        self.assertAlmostEqual(tok.progress, 0.625)
        self.assertEqual(tok.message, "半程")
        jobctl.report(0.9)          # 没有当前任务：什么都不做
        self.assertAlmostEqual(tok.progress, 0.625)


class CalibrationCacheTests(unittest.TestCase):
    def setUp(self):
        calcache.clear()

    def test_calibrate_cached_flag_only(self):
        a = calibrate(P, EWMA, 200, 5.0, "mc_bisect", 9, 0, 300, 1200)
        b = calibrate(P, EWMA, 200, 5.0, "mc_bisect", 9, 0, 300, 1200)
        self.assertNotIn("cached", a)
        self.assertTrue(b.pop("cached"))
        self.assertEqual(a, b)
        c = calibrate(P, EWMA, 200, 5.0, "mc_bisect", 10, 0, 300, 1200)   # 种子不同：重新算
        self.assertNotIn("cached", c)
        h1 = calibrate_h(P, EWMA, 100, 300, 2000, 4, 1)
        h2 = calibrate_h(P, EWMA, 100, 300, 2000, 4, 1)
        self.assertTrue(h2.pop("cached"))
        self.assertEqual(h1, h2)
        h2["h"] = -1                # 返回的是副本，改了不影响缓存
        self.assertEqual(calibrate_h(P, EWMA, 100, 300, 2000, 4, 1)["h"], h1["h"])

    def test_not_cached_for_runtime_charts(self):
        from spc_lab.charts import REGISTRY
        self.assertFalse(calcache.builtin_chart(ChartSpec("plugin", plugin_path="/tmp/x.py")))
        self.assertTrue(calcache.builtin_chart(ChartSpec("library", method="mewma")))
        orig = REGISTRY["adaptive_ewma"]
        fake = type("Fake", (orig,), {})
        with mock.patch.dict(REGISTRY, {"adaptive_ewma": fake}):   # 运行时替换的方法：不缓存、不并行
            self.assertFalse(calcache.builtin_chart(ChartSpec("library", method="adaptive_ewma")))
            self.assertIsNone(calcache.make_key("calibrate", P, ChartSpec("library", method="adaptive_ewma")))
        with mock.patch.dict(os.environ, {"SPC_LAB_CALCACHE": "0"}):
            self.assertIsNone(calcache.make_key("calibrate", P, EWMA))

    def test_lru_eviction(self):
        with mock.patch.dict(os.environ, {"SPC_LAB_CALCACHE_SIZE": "2"}):
            for i in range(3):
                calcache.put(f"k{i}", {"h": i})
            self.assertIsNone(calcache.get("k0"))
            self.assertEqual(calcache.get("k2"), {"h": 2, "cached": True})
            self.assertEqual(calcache.stats()["size"], 2)

    def test_sweep_second_run_reports_cached(self):
        a = sweep_api(dict(SWEEP_REQ))
        b = sweep_api(dict(SWEEP_REQ))
        self.assertTrue(all(c["calibration"].get("cached") for c in b["charts"]))
        self.assertEqual(_strip(a), _strip(b))


@mock.patch.dict(os.environ, {"SPC_LAB_PARALLEL_MIN_OBS": "0", "SPC_LAB_WORKERS": "2", "SPC_LAB_CALCACHE": "0"})
class ParallelTests(unittest.TestCase):
    def test_sweep_parallel_equals_serial(self):
        with mock.patch.dict(os.environ, {"SPC_LAB_WORKERS": "1"}):
            serial = sweep_api(dict(SWEEP_REQ))
        self.assertEqual(parallel.LAST_MODE["mode"], "serial")
        par = sweep_api(dict(SWEEP_REQ))
        self.assertEqual(parallel.LAST_MODE["mode"], "parallel", parallel.LAST_MODE)
        self.assertEqual(_strip(serial), _strip(par))

    def test_arl_parallel_equals_serial(self):
        with mock.patch.dict(os.environ, {"SPC_LAB_WORKERS": "1"}):
            serial = arl_study(dict(ARL_REQ))
        par = arl_study(dict(ARL_REQ))
        self.assertEqual(parallel.LAST_MODE["mode"], "parallel", parallel.LAST_MODE)
        self.assertEqual(_strip(serial), _strip(par))

    def test_pool_failure_falls_back_to_serial(self):
        with mock.patch.object(parallel, "_run_pool", side_effect=OSError("no processes")):
            res = sweep_api(dict(SWEEP_REQ))
        self.assertEqual(parallel.LAST_MODE["mode"], "serial")
        self.assertIn("逐个", parallel.LAST_MODE["note"])
        self.assertEqual(len(res["charts"]), 2)

    def test_worth_parallel(self):
        self.assertFalse(parallel.worth_parallel([EWMA], 1e12))                        # 只有一张图
        self.assertFalse(parallel.worth_parallel([EWMA, ChartSpec("plugin", plugin_path="/x.py")], 1e12))
        self.assertTrue(parallel.worth_parallel([EWMA, ChartSpec("shewhart")], 1.0))
        with mock.patch.dict(os.environ, {"SPC_LAB_PARALLEL_MIN_OBS": "1e9"}):
            self.assertFalse(parallel.worth_parallel([EWMA, ChartSpec("shewhart")], 1e6))

    def test_cancel_parallel_run(self):
        tok = jobctl.Token()
        req = dict(SWEEP_REQ, precision="fine", n_runs=None, max_runs=None, n_oc=None)
        for k in ("n_runs", "max_runs", "n_oc"):
            req.pop(k)
        threading.Timer(1.5, tok.cancel).start()
        t0 = time.time()
        with jobctl.use(tok), self.assertRaises(jobctl.JobCancelled):
            sweep_api(req)
        self.assertLess(time.time() - t0, 30)


class JobApiTests(unittest.TestCase):
    def test_routes_registered_and_frontend_helper(self):
        from spc_lab.studio import server
        for r in ("/api/jobs/start", "/api/jobs/status", "/api/jobs/cancel", "/api/jobs/list"):
            self.assertIn(r, server.ROUTES)
        self.assertIn("/static/jobs.js", server.STATIC_FILES)
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        self.assertLess(html.index("/static/common.js"), html.index("/static/jobs.js"))
        js = (STATIC / "jobs.js").read_text(encoding="utf-8")
        for needle in ("/api/jobs/start", "/api/jobs/status", "/api/jobs/cancel", "r.status === 404", "recordResult"):
            self.assertIn(needle, js)
        self.assertIn('runJob("sweep"', (STATIC / "sweep.js").read_text(encoding="utf-8"))
        self.assertIn('runJob("arl"', (STATIC / "sim.js").read_text(encoding="utf-8"))

    def test_sweep_job_matches_sync(self):
        calcache.clear()
        sync = sweep_api(dict(SWEEP_REQ))
        j = jobs.start({"kind": "sweep", "payload": dict(SWEEP_REQ)})
        st = jobs.wait(j["job_id"])
        self.assertEqual(st["state"], "done", st)
        self.assertEqual(st["progress"], 1.0)
        self.assertEqual(_strip(sync), _strip(st["result"]))
        self.assertIn(j["job_id"], [x["job_id"] for x in jobs.list_jobs({})["jobs"]])

    def test_errors_and_bad_input(self):
        with self.assertRaises(InputError):
            jobs.start({"kind": "nope", "payload": {}})
        with self.assertRaises(InputError):
            jobs.start({"kind": "sweep", "payload": []})
        j = jobs.start({"kind": "sweep", "payload": {"fault": {"type": "none"}}})
        st = jobs.wait(j["job_id"])
        self.assertEqual((st["state"], st["code"]), ("error", 400))
        self.assertIn("控制图", st["error"])
        with self.assertRaises(InputError):
            jobs.status({"job_id": "missing"})

    def test_cancel_running_job(self):
        req = {"process": {}, "charts": [{"type": "ewma", "lam": 0.05}], "fault": {"type": "mean_shift"},
               "precision": "fine", "seed": 11, "target_arl0": 2000}
        with mock.patch.dict(os.environ, {"SPC_LAB_CALCACHE": "0"}):
            j = jobs.start({"kind": "sweep", "payload": req})
            for _ in range(100):
                if jobs.status(j)["state"] == "running":
                    break
                time.sleep(0.05)
            time.sleep(0.5)
            c = jobs.cancel(j)
            self.assertIn(c["state"], ("running", "cancelled"))
            st = jobs.wait(j["job_id"], timeout=60)
        self.assertEqual(st["state"], "cancelled", st)

    def test_jobs_belong_to_account(self):
        j = jobs.start({"kind": "path", "payload": {"process": {}, "charts": [{"type": "shewhart"}], "length": 50,
                                                    "n_cal": 200}})
        other = resources.Account(key="someone-else", home=Path("/nonexistent"))
        with resources.use_account(other):
            with self.assertRaises(InputError):
                jobs.status(j)
            with self.assertRaises(InputError):
                jobs.cancel(j)
            self.assertEqual(jobs.list_jobs({})["jobs"], [])
        self.assertEqual(jobs.wait(j["job_id"])["state"], "done")

    def test_abandoned_job_cancels_itself(self):
        tok = jobs._Token()
        tok.last_seen -= 10
        with mock.patch.dict(os.environ, {"SPC_LAB_JOB_ABANDON_S": "5"}):
            self.assertTrue(tok.cancelled)
        self.assertTrue(tok.abandoned)

    def test_sync_fallback_in_browser_demo(self):
        with mock.patch.object(jobs.sys, "platform", "emscripten"):
            self.assertEqual(jobs.start({"kind": "arl", "payload": {}}), {"sync": True})


class JobKeepAliveTests(unittest.TestCase):
    """长时间实验不因页面藏到后台、电脑睡眠或一次查询失败而丢掉（用户 2026-12-21 检查报告第 13 条）。"""

    def test_default_timeout_is_30_minutes_and_monotonic(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("SPC_LAB_JOB_ABANDON_S", None)
            self.assertEqual(jobs.abandon_seconds(), 1800.0)
            tok = jobs._Token()
            tok.last_seen -= 600            # 10 分钟没人查（页面藏在后台）：不取消
            self.assertFalse(tok.cancelled)
            tok.last_seen -= 1300           # 超过 30 分钟：自动取消，并说清原因
            self.assertTrue(tok.cancelled and tok.abandoned)
        with mock.patch.object(jobs.time, "time", return_value=time.time() + 7200):   # 墙上时钟跳了 2 小时（睡眠）
            tok = jobs._Token()
            self.assertFalse(tok.cancelled)

    def test_abandoned_message_and_explicit_cancel(self):
        job = jobs.Job("path", {}, "me")
        job.token.last_seen -= 4000
        self.assertTrue(job.token.cancelled)
        job.state = "cancelled"
        self.assertIn("30 分钟", job.view()["message"])
        job2 = jobs.Job("path", {}, "me")
        job2.token.cancel()                 # 用户点“取消”：立刻生效，不受时限影响
        self.assertTrue(job2.token.cancelled)
        self.assertFalse(job2.token.abandoned)

    @unittest.skipUnless(__import__("shutil").which("node"), "需要 node")
    def test_frontend_retries_failed_polls_and_reports_lost_job(self):
        import subprocess
        from test_panels import FAKE_DOM
        scen = r"""
const handlers = {}; global.addEventListener = (t, f) => { handlers[t] = f; };
global.navigator = { sendBeacon: () => true };
const delays = []; const realST = setTimeout; global.setTimeout = (f, ms) => { delays.push(ms); return realST(f, 0); };
global.LANG = "zh"; global.recordCall = () => {}; global.recordResult = () => {};
vm.runInThisContext(fs.readFileSync(dir + "/jobs.js", "utf8"), { filename: "jobs.js" });
(async () => {
  const out = {};
  let n = 0;
  global.fetch = (url, opt) => {
    if (url === "/api/jobs/start") return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({ job_id: "J1" }) });
    n += 1;
    if (n === 1) return Promise.reject(new TypeError("Failed to fetch"));
    if (n === 2) return Promise.resolve({ ok: false, status: 503, json: () => Promise.resolve({}) });
    if (n === 3) return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({ state: "running", progress: 0.5 }) });
    return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({ state: "done", result: { ok: 42 } }) });
  };
  const msg = el("div");   // 不放进页面：只看提示文字
  const res = await runJob("sweep", "/api/sweep", {}, msg);
  out.result = res.ok; out.delays = delays.slice(); out.polls = n;
  // 服务器上已经没有这个任务：明确告诉用户任务结束了
  delays.length = 0;
  global.fetch = (url) => url === "/api/jobs/start" ? Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({ job_id: "J2" }) })
    : Promise.resolve({ ok: false, status: 400, json: () => Promise.resolve({ error: "没有这个任务（可能已经过期，请重新运行）" }) });
  try { await runJob("sweep", "/api/sweep", {}, msg); out.lost = "no error"; } catch (e) { out.lost = e.message; }
  // 一直连不上：退避重试，超过时限才停下，并说清任务可能还在后台
  let calls = 0; const realNow = Date.now; let fake = realNow();
  Date.now = () => (fake += 20000);
  global.fetch = (url) => url === "/api/jobs/start" ? Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({ job_id: "J3" }) })
    : (calls++, Promise.reject(new TypeError("Failed to fetch")));
  try { await runJob("sweep", "/api/sweep", {}, msg); out.giveup = "no error"; } catch (e) { out.giveup = e.message; }
  Date.now = realNow;
  out.giveupCalls = calls; out.maxDelay = Math.max(...delays);
  out.hasVis = typeof handlers.pagehide === "function";
  console.log(JSON.stringify(out));
})().catch(e => { console.error(e.stack); process.exit(1); });
"""
        src = "process.argv.splice(1, 1);\n" + FAKE_DOM + scen
        r = subprocess.run(["node", "-", str(STATIC)], input=src, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertEqual(out["result"], 42)
        self.assertEqual(out["polls"], 4)
        self.assertEqual(out["delays"][:4], [500, 500, 1000, 500])      # 失败后退避，成功后回到 0.5 秒
        self.assertIn("任务已经结束", out["lost"])
        self.assertIn("可能还在后台运行", out["giveup"])
        self.assertGreater(out["giveupCalls"], 3)
        self.assertLessEqual(out["maxDelay"], 10000)
        self.assertTrue(out["hasVis"])


class MLChartTests(unittest.TestCase):
    def test_sf_vectorised_matches_erfc(self):
        from spc_lab.charts.ml_calib import _sf
        z = np.linspace(-8, 12, 401)
        ref = np.array([0.5 * math.erfc(v / math.sqrt(2)) for v in z])
        np.testing.assert_allclose(_sf(z), ref, rtol=2e-7)

    def test_trained_cache_is_lru(self):
        from spc_lab.charts import ml
        saved = list(ml._TRAINED.items())
        try:
            ml._TRAINED.clear()
            for i in range(ml._TRAINED_MAX + 5):
                ml._trained_put(("k", i), {"i": i})
                if i == ml._TRAINED_MAX - 1:
                    ml._trained_get(("k", 0))       # 用过的往后放，不会先被删
            self.assertEqual(len(ml._TRAINED), ml._TRAINED_MAX)
            self.assertIsNotNone(ml._trained_get(("k", 0)))
            self.assertIsNone(ml._trained_get(("k", 1)))
        finally:
            ml._TRAINED.clear()
            ml._TRAINED.update(saved)


if __name__ == "__main__":
    unittest.main()
