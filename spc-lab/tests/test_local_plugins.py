"""本机统计量插件：放在个人目录的插件文件夹里，运行时识别；不进代码仓库。
另含两个通用功能的测试：成对相关变化故障、逐份循环途径的 AARL 调整限（用一个测试插件里的图）。"""
import base64
import io
import os
import shutil
import tempfile
import textwrap
import unittest
import unittest.mock
import zipfile
from pathlib import Path

import numpy as np

from spc_lab.charts import REGISTRY
from spc_lab.engine.charts import ChartSpec
from spc_lab.engine.process import FaultSpec, ProcessSpec, ProcessState
from spc_lab.studio import local_plugins as lp

DEMO_INIT = '''
"""测试用插件：T² 统计量，报警时诊断为“偏离最大的变量”。"""
from .chart import DemoDiag

CHARTS = [DemoDiag]
'''

DEMO_CHART = '''
import numpy as np
from spc_lab.charts.base import Param
from spc_lab.charts.multivariate import MultivariateChart


class DemoDiag(MultivariateChart):
    key = "demo_t2diag"
    title = "测试用带诊断的 T²"
    detects = "测试"
    PARAMS = (Param("scale", 1.0, "缩放", lo=0.1, hi=10.0),)

    def prepare(self):
        self.names = [f"x{j + 1}" for j in range(self.p)]

    def start(self, n):
        return {"last": np.zeros((n, self.p))}

    def step(self, st, y, t):
        w = self._w(y)
        st["last"] = w
        return self.scale * np.sum(w * w, axis=1)

    def diagnose_state(self, st, i=0):
        j = int(np.argmax(np.abs(st["last"][i])))
        return {"type": "mean", "vars": [self.names[j]], "text": f"偏离最大的是 {self.names[j]}"}

    def monitor(self, x, h, standardized=False):
        y = np.asarray(x, dtype=float)
        st = self.start(1)
        stat, diag = np.empty(len(y)), []
        for t in range(1, len(y) + 1):
            stat[t - 1] = self.step(st, y[t - 1:t], t)[0]
            if stat[t - 1] > h and len(diag) < 20:
                diag.append({"t": t, **self.diagnose_state(st)})
        return {"stat": stat, "h": float(h), "diagnosis": diag}

    def coldstart(self, X, h, m_confirm=30):
        r = self.monitor(X, h, True)
        lib = [{"id": 0, "n": len(r["diagnosis"]), "kind": "mean", "vars": ["x1"]}] if r["diagnosis"] else []
        for e in r["diagnosis"]:
            e["library_action"] = "测试"
        return {"stat": r["stat"], "events": r["diagnosis"], "library": lib}
'''


def make_plugin(root: Path, name: str = "demo_diag", init: str = DEMO_INIT, chart: str = DEMO_CHART) -> Path:
    d = root / name
    d.mkdir(parents=True)
    (d / "__init__.py").write_text(textwrap.dedent(init), encoding="utf-8")
    (d / "chart.py").write_text(textwrap.dedent(chart), encoding="utf-8")
    (d / "plugin.json").write_text('{"name": "测试插件", "version": "0.0.1"}', encoding="utf-8")
    return d


def zip_folder(folder: Path) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for f in folder.rglob("*"):
            if f.is_file():
                z.write(f, Path(folder.name) / f.relative_to(folder))
    return buf.getvalue()


class PluginCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.dir = self.tmp / "plugins"
        self.dir.mkdir()
        self._old = os.environ.get("SPC_LAB_PLUGINS_DIR")
        os.environ["SPC_LAB_PLUGINS_DIR"] = str(self.dir)
        lp.reset_for_tests()

    def tearDown(self):
        lp.reset_for_tests()
        if self._old is None:
            os.environ.pop("SPC_LAB_PLUGINS_DIR", None)
        else:
            os.environ["SPC_LAB_PLUGINS_DIR"] = self._old
        shutil.rmtree(self.tmp, ignore_errors=True)


class LoaderTests(PluginCase):
    def test_folder_plugin_registered_as_local(self):
        make_plugin(self.dir)
        st = lp.load_all(force=True)
        self.assertEqual(st["keys"], ["demo_t2diag"])
        self.assertIn("demo_t2diag", REGISTRY)
        d = REGISTRY["demo_t2diag"]().describe()
        self.assertEqual(d["origin"], "local_plugin")
        self.assertTrue(d["diagnosis"] and d["coldstart"])
        self.assertEqual(REGISTRY["mewma"]().describe()["origin"], "builtin")
        self.assertTrue((self.dir / "说明-README.txt").exists())

    def test_methods_api_lists_local_plugin(self):
        from spc_lab.studio import api
        make_plugin(self.dir)
        lp.load_all(force=True)
        ms = {m["key"]: m for m in api.methods()["methods"]}
        self.assertEqual(ms["demo_t2diag"]["origin"], "local_plugin")

    def test_reset_unregisters(self):
        make_plugin(self.dir)
        lp.load_all(force=True)
        lp.reset_for_tests()
        self.assertNotIn("demo_t2diag", REGISTRY)

    def test_zip_in_folder_is_unpacked_and_loaded(self):
        src = make_plugin(self.tmp / "src")
        (self.dir / "demo_diag.zip").write_bytes(zip_folder(src))
        st = lp.load_all(force=True)
        self.assertIn("demo_t2diag", st["keys"])
        self.assertTrue((self.dir / "demo_diag" / "__init__.py").is_file())

    def test_unsafe_zip_rejected(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("../evil/__init__.py", "CHARTS = []")
        (self.dir / "evil.zip").write_bytes(buf.getvalue())
        st = lp.load_all(force=True)
        self.assertFalse((self.tmp / "evil").exists())
        self.assertTrue(any("evil.zip" in e for e in st["errors"]))

    def test_name_clash_with_builtin_refused(self):
        make_plugin(self.dir, chart=DEMO_CHART.replace('key = "demo_t2diag"', 'key = "mewma"'))
        builtin = REGISTRY["mewma"]
        st = lp.load_all(force=True)
        self.assertIs(REGISTRY["mewma"], builtin)
        self.assertTrue(any("重名" in e for e in st["errors"]))

    def test_broken_plugin_reported_not_fatal(self):
        make_plugin(self.dir, name="broken", init="raise RuntimeError('故意出错')\n")
        make_plugin(self.dir)
        st = lp.load_all(force=True)
        self.assertIn("demo_t2diag", st["keys"])
        self.assertTrue(any("broken" in e and "故意出错" in e for e in st["errors"]))

    def test_import_api_copies_zip_into_local_folder(self):
        src = make_plugin(self.tmp / "src")
        r = lp.import_api({"filename": "demo_diag.zip", "data": base64.b64encode(zip_folder(src)).decode()})
        self.assertEqual(r["imported"], "demo_diag")
        self.assertIn("demo_t2diag", r["keys"])
        self.assertEqual(sorted(p.name for p in self.dir.iterdir() if not p.name.endswith(".txt") and not p.name.startswith(".")), ["demo_diag"])

    def test_multiuser_mode_does_not_load(self):
        make_plugin(self.dir)
        os.environ["SPC_LAB_MULTIUSER"] = "1"
        try:
            st = lp.load_all(force=True)
        finally:
            os.environ.pop("SPC_LAB_MULTIUSER", None)
        self.assertEqual(st["keys"], [])
        self.assertNotIn("demo_t2diag", REGISTRY)

    def test_plugin_chart_may_run_in_worker_pool(self):
        make_plugin(self.dir)
        lp.load_all(force=True)
        self.assertTrue(lp.is_plugin_chart(ChartSpec(type="library", method="demo_t2diag", params={})))
        self.assertFalse(lp.is_plugin_chart(ChartSpec(type="library", method="mewma", params={})))


class ReloadRaceTests(PluginCase):
    """重读或导入插件时控制图库一次性替换：正在跑的任务随时都查得到插件里的图（以前先删后登记，中间会报 500）。"""

    def test_registry_never_misses_plugin_chart_during_reload(self):
        import threading
        make_plugin(self.dir)
        lp.load_all(force=True)
        stop, missing, seen = threading.Event(), [], set()

        def reader():
            while not stop.is_set():
                cls = REGISTRY.get("demo_t2diag")
                if cls is None:
                    missing.append(1)
                else:
                    seen.add(id(cls))

        t = threading.Thread(target=reader)
        t.start()
        swapped = []
        try:
            for _ in range(15):
                lp.reload_api({})
                swapped.append(REGISTRY["demo_t2diag"])   # 主线程里记下每次换上的类（读线程未必每次都排得上；留住对象，免得 id 被复用）
        finally:
            stop.set()
            t.join()
        self.assertEqual(missing, [])
        self.assertTrue(any(c is not swapped[0] for c in swapped))   # 确实换成了新读到的类
        self.assertTrue(seen)                       # 读线程确实在重读期间查到了图
        self.assertIs(REGISTRY["demo_t2diag"], lp._STATE["keys"]["demo_t2diag"])

    def test_running_job_survives_reload_and_import(self):
        from spc_lab.studio import jobs
        src = make_plugin(self.tmp / "src")
        make_plugin(self.dir)
        lp.load_all(force=True)
        req = {"process": {"dim": 3}, "charts": [{"type": "library", "method": "demo_t2diag"}],
               "fault": {"type": "mean_shift"}, "deltas": [0.5, 1.0, 1.5, 2.0], "precision": "fast",
               "n_runs": 200, "max_runs": 600, "n_oc": 200, "seed": 4}
        with unittest.mock.patch.dict(os.environ, {"SPC_LAB_CALCACHE": "0", "SPC_LAB_WORKERS": "1"}):
            j = jobs.start({"kind": "sweep", "payload": req})
            data = base64.b64encode(zip_folder(src)).decode()
            for i in range(6):
                if i % 2:
                    lp.import_api({"filename": "demo_diag.zip", "data": data, "replace": True})
                else:
                    lp.reload_api({})
            st = jobs.wait(j["job_id"], timeout=120)
        self.assertEqual(st["state"], "done", st)
        self.assertIn("demo_t2diag", REGISTRY)

    def test_broken_reload_drops_only_that_plugin(self):
        make_plugin(self.dir)
        lp.load_all(force=True)
        (self.dir / "demo_diag" / "__init__.py").write_text("raise RuntimeError('改坏了')\n", encoding="utf-8")
        st = lp.reload_api({})
        self.assertNotIn("demo_t2diag", REGISTRY)
        self.assertEqual(st["keys"], [])
        self.assertTrue(any("改坏了" in e for e in st["errors"]))


class DiagnosisApiTests(PluginCase):
    def test_no_local_statistic_gives_hint(self):
        from spc_lab.studio import server
        from spc_lab.studio.api import InputError
        lp.load_all(force=True)
        self.assertEqual(server.ROUTES["/api/interpret/diagnosis_methods"]({})["methods"], [])
        with self.assertRaises(InputError):
            server.ROUTES["/api/interpret/diagnosis"]({"method": "demo_t2diag"})

    def test_diagnosis_with_local_statistic(self):
        from spc_lab.studio import server
        make_plugin(self.dir)
        lp.load_all(force=True)
        ms = server.ROUTES["/api/interpret/diagnosis_methods"]({})["methods"]
        self.assertEqual([m["key"] for m in ms], ["demo_t2diag"])
        req = {"method": "demo_t2diag", "dim": 4, "corr": 0.3, "h": 25.0,
               "data": {"source": "sim", "length": 150, "tau": 76, "shift_vars": [3], "delta": 6, "seed": 4}}
        r = server.ROUTES["/api/interpret/diagnosis"](req)
        late = [e for e in r["events"] if e["t"] > 80]
        self.assertTrue(late)
        self.assertEqual(late[0]["vars"], ["x4"])
        r2 = server.ROUTES["/api/interpret/diagnosis"]({**req, "coldstart": True})
        self.assertTrue(r2["library"])


class PairCorrFaultTests(unittest.TestCase):
    def test_only_the_pair_changes(self):
        f = FaultSpec.from_dict({"type": "corr_change", "corr_new": 0.8, "vars": [2, 6], "tau": 1})
        x = ProcessState(ProcessSpec(dim=10), 100000, np.random.default_rng(1), f).step(1)
        c = np.corrcoef(x.T)
        self.assertAlmostEqual(c[2, 6], 0.8, delta=0.01)
        self.assertAlmostEqual(c[0, 1], 0.0, delta=0.01)

    def test_pair_needs_two_variables(self):
        f = FaultSpec.from_dict({"type": "corr_change", "corr_new": 0.5, "vars": [1], "tau": 1})
        with self.assertRaises(ValueError):
            f.check_process(ProcessSpec(dim=4))


class LoopAarlLimitTests(PluginCase):
    def test_loop_route_chart_adjusted_to_target_under_estimation(self):
        from spc_lab.engine import estimated
        make_plugin(self.dir)
        lp.load_all(force=True)
        proc = ProcessSpec(dim=4)
        spec = ChartSpec(type="library", method="demo_t2diag", params={})
        self.assertEqual(estimated.route_for(proc, spec, 1)[0], "loop")
        st = estimated.parse_settings({"m": 200, "n": 1, "sigma_est": "mr", "limits": "aarl"}, 4)
        st.update(reps=20, inner=30, ml_reps=6)
        out = estimated.evaluate(proc, [spec], [1.0], 100.0, st, 3, "fast", fault_extra={"vars": (0,)})
        r = out["results"][0]
        self.assertEqual(r["limits"], "aarl")
        self.assertAlmostEqual(r["ic"]["aarl"], 100.0, delta=8)
        self.assertGreater(r["h"], r["h_known"] * 0.8)
        self.assertLess(r["oc"][0]["aarl"], r["ic"]["aarl"])


if __name__ == "__main__":
    unittest.main()
