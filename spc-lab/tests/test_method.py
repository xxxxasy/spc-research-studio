"""方法论模块：自定义统计量（engine/custom_stat.py）与接口（studio/method_api.py）、前端 method.js。

每个测试用临时的 SPC_LAB_HOME；AI 调用全部用假的传输函数，不联网。"""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from spc_lab.charts import REGISTRY, get_chart, list_methods
from spc_lab.engine import custom_stat as cs
from spc_lab.engine.charts import ChartSpec, ChartState
from spc_lab.engine.process import ProcessSpec
from spc_lab.engine.simulate import calibrate_h
from spc_lab.studio import api, assistant as A, method_api as M, sweep

STATIC = Path(M.__file__).resolve().parent / "static"
EWMA_FORMULA = "param lam = 0.1  # 平滑系数\nz = lam*x + (1-lam)*z_prev\nstat = abs(z)/sqrt(lam/(2-lam))"
EWMA_CODE = '''def init(n, p, params):
    return {"z": np.zeros(n)}

def statistic(x, state, params):
    lam = params["lam"]
    z = lam * x + (1 - lam) * state["z"]
    return np.abs(z) / np.sqrt(lam / (2 - lam)), {"z": z}
'''
KEY = "sk-test-0123456789abcdef"


def builtin_path(method, X, params, process=None):
    """内置控制图在 (n,T) 数据上的统计量路径。"""
    cs_ = ChartState(ChartSpec(type="library", method=method, params=params), X.shape[0], process)
    return np.stack([cs_.update(X[:, t], t + 1) for t in range(X.shape[1])], axis=1)


class HomeCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self._env = mock.patch.dict(os.environ, {"SPC_LAB_HOME": self.tmp})
        self._env.start()
        M.reset_for_tests()

    def tearDown(self):
        M.reset_for_tests()
        self._env.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)


# ====================================================================== 公式 / 代码 与内置图一致
class ReproduceBuiltinTests(unittest.TestCase):
    def setUp(self):
        self.X = np.random.default_rng(5).standard_normal((50, 120)) + np.r_[np.zeros(60), np.full(60, 0.7)]

    def test_formula_ewma_matches_builtin_exactly(self):
        comp = cs.compile_definition({"kind": "formula", "text": EWMA_FORMULA})
        for lam in (0.1, 0.25):
            mine = cs.run_on_array(comp, self.X, {"lam": lam}, cs.Ctx(1))
            ref = builtin_path("ewma", self.X, {"lam": lam})
            self.assertTrue(np.array_equal(mine, ref), np.max(np.abs(mine - ref)))

    def test_code_ewma_matches_builtin_exactly(self):
        comp = cs.compile_definition({"kind": "code", "text": EWMA_CODE, "params": {"lam": 0.1}})
        mine = cs.run_on_array(comp, self.X, {"lam": 0.1}, cs.Ctx(1))
        self.assertTrue(np.array_equal(mine, builtin_path("ewma", self.X, {"lam": 0.1})))

    def test_formula_cusum_and_two_sided(self):
        text = "cp = max(0, cp_prev + x - k)\ncm = max(0, cm_prev - x - k)\nstat = max(cp, cm)"
        comp = cs.compile_definition({"kind": "formula", "text": text, "params": {"k": 0.5}})
        mine = cs.run_on_array(comp, self.X, {"k": 0.5}, cs.Ctx(1))
        self.assertTrue(np.allclose(mine, builtin_path("cusum", self.X, {"k": 0.5}), atol=1e-12))
        signed = cs.compile_definition({"kind": "formula", "text": "z = 0.2*x + 0.8*z_prev\nstat = z"})
        a = cs.run_on_array(signed, self.X, {}, cs.Ctx(1), "two_sided")
        self.assertTrue((a >= 0).all())

    def test_multivariate_mahal_matches_hotelling_and_mewma(self):
        p = ProcessSpec(dim=3, corr=0.5)
        X = np.random.default_rng(2).standard_normal((40, 60, 3)) @ np.linalg.cholesky(p.covariance()).T
        ctx = cs.Ctx(3, p.covariance())
        t2 = cs.compile_definition({"kind": "formula", "text": "stat = mahal(x)"})
        ref = builtin_path("hotelling_t2", X, {}, p)
        self.assertTrue(np.allclose(cs.run_on_array(t2, X, {}, ctx), ref, rtol=1e-12))
        mew = cs.compile_definition({"kind": "formula",
                                     "text": "z = lam*white(x) + (1-lam)*z_prev\nstat = sum(z**2)/(lam/(2-lam))",
                                     "params": {"lam": 0.2}})
        self.assertTrue(np.allclose(cs.run_on_array(mew, X, {"lam": 0.2}, ctx),
                                    builtin_path("mewma", X, {"lam": 0.2}, p), rtol=1e-10))

    def test_formula_features(self):
        text = ("param a = 2 # 系数\ninit s = 1\n"
                "u = x[0] if x[0] > 0 else -x[1]\n"
                "s = clip(s_prev + square(u) - a, 0, 50); m = mean(abs(x)); n2 = norm(x)\n"
                "stat = s + 0*m + 0*n2 + 0*t + 0*p + 0*pi")
        comp = cs.compile_definition({"kind": "formula", "text": text})
        self.assertEqual(comp.state_vars, ["s"])
        X = np.random.default_rng(1).standard_normal((7, 30, 2))
        out = cs.run_on_array(comp, X, {"a": 2.0}, cs.Ctx(2, np.eye(2)))
        self.assertEqual(out.shape, (7, 30))
        self.assertTrue(np.all((out >= 0) & (out <= 50)))
        tex = cs.formula_latex({"kind": "formula", "text": EWMA_FORMULA})
        self.assertIn(r"\lambda", tex[0])
        self.assertIn("z_{t-1}", tex[0])
        self.assertIn(r"\sqrt", tex[1])

    def test_formula_errors_are_chinese_and_specific(self):
        bad = {
            "stat = x ^ 2": "**",
            "z = lam*x + (1-lam)*z_prev\nstat = abs(z)": "lam",
            "stat = os.system(1)": "函数",
            "stat = x.__class__": "属性",
            "stat = __import__('os')": "函数",
            "z = 1": "stat",
            "stat = y_prev": "y",
            "stat = foo(x)": "不支持的函数",
            "stat = [x]": "列表",
            "stat = 'a'": "数字常数",
            "x = 1\nstat = x": "保留字",
        }
        for text, frag in bad.items():
            with self.assertRaises(cs.CustomStatError, msg=text) as cm:
                cs.compile_definition({"kind": "formula", "text": text})
            self.assertIn(frag, str(cm.exception), text)
        r = cs.validate({"kind": "formula", "text": "z = lam*x + (1-lam)*z_prev\nstat = abs(z)"})
        self.assertFalse(r["ok"])
        self.assertEqual(r["missing_params"], ["lam"])


# ====================================================================== 代码写法的检查
class CodeGuardTests(unittest.TestCase):
    def reject(self, body, frag=None):
        code = body if "def statistic" in body else f"def statistic(x, state, params):\n    {body}\n    return x, state\n"
        with self.assertRaises(cs.CustomStatError, msg=body) as cm:
            cs.compile_definition({"kind": "code", "text": code})
        if frag:
            self.assertIn(frag, str(cm.exception), body)

    def test_unsafe_code_rejected(self):
        self.reject("import os\ndef statistic(x, state, params):\n    return x, state\n", "import")
        self.reject("from os import system\ndef statistic(x, state, params):\n    return x, state\n", "import")
        self.reject("y = x.__class__", "下划线")
        self.reject("y = x.__class__.__mro__", "下划线")
        self.reject("f = open('/etc/passwd')", "open")
        self.reject("g = getattr(np, 'load')", "getattr")
        self.reject("g = eval('1')", "eval")
        self.reject("g = exec('1')", "exec")
        self.reject("g = globals()", "globals")
        self.reject("g = np.load('a.npy')", "np.load")
        self.reject("x.tofile('a.bin')", "tofile")
        self.reject("g = np.ctypeslib", "np.ctypeslib")
        self.reject("g = (lambda: 1)()", "lambda")
        self.reject("g = [i for i in range(3)]", "推导式")
        self.reject("while True:\n        pass", "while")
        self.reject("for i in [1, 2]:\n        pass", "range")
        self.reject("g = __builtins__", "下划线")
        self.reject("g = type(x)", "type")
        self.reject("def statistic(x, state):\n    return x, state\n", "3 个参数")
        self.reject("def helper(x):\n    return x\ndef statistic(x, state, params):\n    return x, state\n", "顶层")
        self.reject("def statistic(x, state, params):\n    def inner():\n        return 1\n    return x, state\n")
        self.reject("np = 1", "np")

    def test_runtime_errors_reported(self):
        comp = cs.compile_definition({"kind": "code", "text": "def statistic(x, state, params):\n    return x, 5\n"})
        with self.assertRaises(cs.CustomStatError):
            cs.run_on_array(comp, np.zeros((3, 4)), {}, cs.Ctx(1))
        big = "def statistic(x, state, params):\n    a = np.zeros(10**9)\n    return x, state\n"
        with self.assertRaises(cs.CustomStatError) as cm:
            cs.run_on_array(cs.compile_definition({"kind": "code", "text": big}), np.zeros((3, 4)), {}, cs.Ctx(1))
        self.assertIn("太大", str(cm.exception))
        powbomb = "def statistic(x, state, params):\n    a = 10 ** 10 ** 10\n    return x, state\n"
        with self.assertRaises(cs.CustomStatError):
            cs.run_on_array(cs.compile_definition({"kind": "code", "text": powbomb}), np.zeros((3, 4)), {}, cs.Ctx(1))
        nan = "def statistic(x, state, params):\n    return np.log(x - 100), state\n"
        r = cs.validate({"kind": "code", "text": nan})
        self.assertFalse(r["ok"])
        self.assertIn("NaN", r["errors"][0])

    def test_timeout_guard(self):
        slow = ("def statistic(x, state, params):\n    s = x\n    for i in range(100000):\n"
                "        s = np.sqrt(s * s + 1.0)\n    return s, state\n")
        comp = cs.compile_definition({"kind": "code", "text": slow}, time_limit=0.05)
        with self.assertRaises(cs.CustomStatError) as cm:
            cs.run_on_array(comp, np.zeros((2000, 3)), {}, cs.Ctx(1))
        self.assertIn("太慢", str(cm.exception))
        r = cs.validate({"kind": "code", "text": slow}, time_limit=0.05)
        self.assertFalse(r["ok"])
        self.assertIn("太慢", r["errors"][0])

    def test_state_time_and_params_available(self):
        code = ("def statistic(x, state, params):\n    c = state.get('c', 0) + params['w']\n"
                "    return x * 0 + c + state['t'] * 0 + params['p'] * 0, {'c': c}\n")
        comp = cs.compile_definition({"kind": "code", "text": code, "params": [{"name": "w", "default": 2}]})
        out = cs.run_on_array(comp, np.zeros((4, 5)), {"w": 2.0}, cs.Ctx(1))
        self.assertTrue(np.array_equal(out[0], [2, 4, 6, 8, 10]))


# ====================================================================== 验证
class ValidateTests(unittest.TestCase):
    def test_validate_summary_and_preview(self):
        r = cs.validate({"kind": "formula", "text": EWMA_FORMULA})
        self.assertTrue(r["ok"], r["errors"])
        self.assertEqual(r["warnings"], [])
        self.assertGreater(r["oc_summary"]["mean"], r["ic_summary"]["mean"])
        self.assertEqual(len(r["preview"]["ic"]), 150)
        self.assertEqual(r["params"][0], {"name": "lam", "default": 0.1, "label": "平滑系数"})

    def test_sanity_warnings(self):
        const = cs.validate({"kind": "formula", "text": "stat = 0*x + 1"})
        self.assertTrue(any("常数" in w for w in const["warnings"]))
        grow = cs.validate({"kind": "formula", "text": "s = s_prev + abs(x)\nstat = s"})
        self.assertTrue(any("持续增大" in w for w in grow["warnings"]))
        neg = cs.validate({"kind": "formula", "text": "stat = -abs(x) - 1"})
        self.assertTrue(any("负值" in w for w in neg["warnings"]))


# ====================================================================== 保存、登记、校准、扫描
class PersistenceTests(HomeCase):
    def save(self, **kw):
        req = {"kind": "formula", "text": EWMA_FORMULA, "name": "我的 EWMA", "description": "测试"}
        req.update(kw)
        return M.save_api(req)

    def test_save_list_delete_and_reload(self):
        r = self.save()
        mid = r["method"]["id"]
        self.assertRegex(mid, r"^custom_[0-9a-f]{10}$")
        f = Path(self.tmp) / "methods" / f"{mid}.json"
        self.assertTrue(f.is_file())
        self.assertEqual(json.loads(f.read_text("utf-8"))["text"], EWMA_FORMULA)
        self.assertIn(mid, REGISTRY)
        self.assertEqual(r["chart_spec"], {"type": "library", "method": mid, "params": {"lam": 0.1}})
        keys = [m["key"] for m in api.methods()["methods"]]
        self.assertIn(mid, keys)
        listed = M.list_api()["methods"]
        self.assertEqual([m["id"] for m in listed], [mid])
        self.assertTrue(listed[0]["registered"])
        # 重名拒绝；带 id 时覆盖
        with self.assertRaises(api.InputError):
            self.save()
        r2 = self.save(id=mid, text=EWMA_FORMULA.replace("0.1", "0.2"))
        self.assertEqual(r2["method"]["id"], mid)
        self.assertEqual(r2["chart_spec"]["params"], {"lam": 0.2})
        # “重启”：清空内存登记，再从文件载入
        M.reset_for_tests()
        self.assertNotIn(mid, REGISTRY)
        api.methods()
        self.assertIn(mid, REGISTRY)
        self.assertEqual(get_chart(mid).params, {"lam": 0.2})
        # 删除
        M.delete_api({"id": mid})
        self.assertNotIn(mid, REGISTRY)
        self.assertFalse(f.exists())
        self.assertEqual(M.list_api()["methods"], [])
        with self.assertRaises(api.InputError):
            M.delete_api({"id": mid})
        with self.assertRaises(api.InputError):
            M.delete_api({"id": "../../etc/passwd"})

    def test_save_rejects_invalid(self):
        with self.assertRaises(api.InputError) as cm:
            M.save_api({"kind": "formula", "text": "stat = x ^ 2"})
        self.assertIn("还不能保存", str(cm.exception))
        self.assertEqual(M.list_api()["methods"], [])

    def test_parse_chart_autoloads_saved_method(self):
        mid = self.save()["method"]["id"]
        M.reset_for_tests()
        spec = api.parse_chart({"type": "library", "method": mid, "params": {"lam": 0.1}}, ProcessSpec())
        self.assertEqual(spec.method, mid)

    def test_custom_chart_calibrates_like_builtin(self):
        mid = self.save()["method"]["id"]
        p = ProcessSpec()
        # 同一初始上界 h_hi（它决定记录在哪里截止，从而影响随机数的使用），两者应完全相同
        mine = calibrate_h(p, ChartSpec(type="library", method=mid, params={"lam": 0.1}, h_hi=4.0), 100, 400, 2000, 7)
        ref = calibrate_h(p, ChartSpec(type="ewma", lam=0.1, h_hi=4.0), 100, 400, 2000, 7)
        self.assertAlmostEqual(mine["h"], ref["h"], places=9)
        self.assertEqual(mine["calibration_arl0"], ref["calibration_arl0"])

    def test_sweep_with_custom_charts(self):
        uni = self.save()["chart_spec"]
        req = {"process": {"model": "iid", "dim": 1}, "charts": [uni, {"type": "cusum", "k": 0.5}],
               "fault": {"type": "mean_shift", "tau": 1}, "deltas": [0, 1], "target_arl0": 50, "precision": "fast",
               "n_runs": 300, "max_runs": 600, "n_oc": 200, "seed": 3}
        res = sweep.sweep_api(req)
        self.assertEqual(res["charts"][0]["name"], "我的_EWMA")
        self.assertLess(res["charts"][0]["rows"][1]["arl"], res["charts"][0]["rows"][0]["arl"])
        mv = M.save_api({"kind": "code", "name": "mv", "dim": 3, "direction": "upper",
                         "text": "def statistic(x, state, params):\n    return mahal(x), state\n"})["chart_spec"]
        self.assertEqual({m["name"]: m["family"] for m in M.list_api()["methods"]}["mv"], "multivariate")
        res = sweep.sweep_api({**req, "process": {"model": "iid", "dim": 3, "corr": 0.3},
                               "charts": [mv, {"type": "library", "method": "hotelling_t2", "params": {}}]})
        a, b = res["charts"]
        for c in (a, b):   # 同一个统计量（T²）：精确控制限为 χ²₃ 的 1−1/50 分位数 ≈ 9.84
            self.assertAlmostEqual(c["h"] / 9.837, 1, delta=0.2)
        with self.assertRaises(api.InputError):   # 多元统计量不能用于单变量过程
            sweep.sweep_api({**req, "charts": [mv]})

    def test_path_demo_and_real_data_monitor(self):
        mid = self.save()["method"]["id"]
        r = api.path_demo({"process": {"model": "iid"}, "charts": [{"type": "library", "method": mid}],
                           "fault": {"type": "mean_shift", "delta": 1, "tau": 50}, "length": 100, "seed": 1,
                           "target_arl0": 50})
        self.assertEqual(len(r["charts"][0]["stat"]), 100)
        self.assertEqual(r["charts"][0]["name"], "我的_EWMA")
        ch = get_chart(mid).fit(np.random.default_rng(0).standard_normal(100))
        self.assertEqual(len(ch.monitor(np.zeros(20), h=3.0)["stat"]), 20)

    def test_methods_text(self):
        mid = self.save()["method"]["id"]
        t = M.methods_text_api({"id": mid})
        for frag in (r"\lambda", "z_{t-1}", "ARL", "370", "蒙特卡洛", "二分", "h"):
            self.assertIn(frag, t["zh"])
        self.assertIn("Monte Carlo", t["en"])
        self.assertIn("bisection", t["en"])
        t2 = M.methods_text_api({"id": mid, "calibration": {"h": 2.703, "arl0": 369.8, "arl0_se": 4.1, "n_runs": 8000}})
        self.assertIn("2.703", t2["zh"])
        self.assertIn("369.8", t2["en"])
        mv = M.methods_text_api({"kind": "code", "text": EWMA_CODE, "params": {"lam": 0.1}, "dim": 4, "name": "多元"})
        self.assertIn("200", mv["zh"])
        self.assertIn(r"\boldsymbol{\Sigma}_0", mv["zh"])

    def test_validate_api(self):
        r = M.validate_api({"kind": "formula", "text": EWMA_FORMULA, "dim": 1})
        self.assertTrue(r["ok"])
        self.assertTrue(r["latex"])
        with self.assertRaises(api.InputError):
            M.validate_api({"kind": "sql", "text": "x"})
        with self.assertRaises(api.InputError):
            M.validate_api({"kind": "formula", "text": "stat = x", "dim": 99})


# ====================================================================== 方案文档 → 模拟设计
class PlanTests(HomeCase):
    def test_rule_detection(self):
        d = M.plan_upload_api({"text": "本研究关注自相关过程的小偏移检测，数据是非正态（厚尾）的，与 EWMA 和 CUSUM 比较。"})["design"]
        self.assertEqual(d["process"]["model"], "ar1")
        self.assertEqual(d["process"]["noise"], "t")
        self.assertEqual(d["process"]["dim"], 1)
        self.assertEqual(d["target_arl0"], 370)
        self.assertIn(0.25, d["deltas"])
        self.assertTrue(any(c.get("residual") for c in d["charts"]))
        mv = M.plan_upload_api({"text": "We monitor a multivariate process with p = 8 variables and sparse shifts; "
                                        "compare MEWMA and Hotelling T2. ARL0 = 500."})
        d = mv["design"]
        self.assertEqual(d["process"]["dim"], 8)
        self.assertEqual(d["fault"]["type"], "sparse_shift")
        self.assertEqual(d["target_arl0"], 500)
        methods = [c.get("method") for c in d["charts"]]
        self.assertIn("mewma", methods)
        self.assertIn("hotelling_t2", methods)
        self.assertEqual(len(mv["table"]), 9)
        fault_types = {f["type"] for f in api.fault_catalog()}
        for text, want in (("工具磨损导致的漂移", "drift"), ("方差增大", "variance_scale"), ("多元因果传播，10 个变量", "sequential")):
            self.assertEqual(M.plan_upload_api({"text": text})["design"]["fault"]["type"], want)
            self.assertIn(want, fault_types)
        notes = M.plan_upload_api({"text": "计数数据（泊松）和 profile 监控"})["notes"]
        self.assertEqual(len(notes), 2)
        with self.assertRaises(api.InputError):
            M.plan_upload_api({"text": "x", "filename": "plan.pdf"})
        with self.assertRaises(api.InputError):
            M.plan_upload_api({"text": "   "})

    def test_design_is_accepted_by_engine(self):
        d = M.plan_upload_api({"text": "多元自相关过程，5 维，方差增大"})["design"]
        process = api.parse_process(d["process"])
        charts = api._charts({"charts": d["charts"]}, process)
        self.assertTrue(charts)
        api.parse_fault(d["fault"], d["deltas"][0], process.dim)


# ====================================================================== AI（假的传输函数）
class AiTests(HomeCase):
    def setUp(self):
        super().setUp()
        env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY")}
        self._env2 = mock.patch.dict(os.environ, env, clear=True)
        self._env2.start()
        A.SETTINGS.__init__()
        self.orig = A._transport
        self.calls = []

    def tearDown(self):
        A._transport = self.orig
        self._env2.stop()
        A.SETTINGS.__init__()
        super().tearDown()

    def fake(self, texts):
        replies = list(texts)

        def transport(url, headers, body, timeout):
            self.calls.append((url, body))
            return {"content": [{"type": "text", "text": replies.pop(0)}], "stop_reason": "end_turn"}
        A._transport = transport

    def test_no_key_gives_chinese_message(self):
        with self.assertRaises(api.InputError) as cm:
            M.ai_draft_api({"description": "自适应 EWMA"})
        self.assertIn("AI 助手", str(cm.exception))

    def test_ai_draft_with_fix_round(self):
        A.configure({"provider": "anthropic", "model": "test-model", "api_key": KEY})
        bad = json.dumps({"kind": "formula", "text": "stat = x ^ 2", "params": []})
        good = "好的：\n```json\n" + json.dumps({
            "kind": "formula", "text": "z = lam*x + (1-lam)*z_prev\nstat = abs(z)", "name": "自适应草稿",
            "params": [{"name": "lam", "default": 0.2, "label": "λ"}], "direction": "upper",
            "explanation": "EWMA 形式", "questions": ["单侧还是双侧？"]}, ensure_ascii=False) + "\n```"
        self.fake([bad, good])
        r = M.ai_draft_api({"description": "我想要一个 EWMA 的变体", "dim": 1})
        self.assertTrue(r["validation"]["ok"], r)
        self.assertEqual(len(r["attempts"]), 2)
        self.assertEqual(r["draft"]["name"], "自适应草稿")
        self.assertEqual(r["questions"], ["单侧还是双侧？"])
        self.assertEqual(len(self.calls), 2)
        self.assertIn("**", self.calls[1][1]["messages"][0]["content"])   # 第二次请求带上了错误说明
        self.assertEqual(M.list_api()["methods"], [])   # 只是草稿，没有自动保存

    def test_plan_with_ai_only_sends_plan_text(self):
        A.configure({"provider": "anthropic", "model": "test-model", "api_key": KEY})
        self.fake([json.dumps({"model": "ar1", "phi": 0.7, "dim": 4, "fault_type": "drift", "deltas": [0.5, 1],
                               "charts": ["mewma", "rm -rf", "ewma"], "summary": "研究多元漂移", "target_arl0": 300})])
        r = M.plan_upload_api({"text": "我的方案：多元过程漂移监控", "use_ai": True})
        d = r["design"]
        self.assertEqual((d["process"]["model"], d["process"]["phi"], d["process"]["dim"]), ("ar1", 0.7, 4))
        self.assertEqual(d["fault"]["type"], "drift")
        self.assertEqual(d["charts"], [{"type": "library", "method": "mewma", "params": {}}])
        self.assertEqual(r["ai"]["summary"], "研究多元漂移")
        sent = self.calls[0][1]["messages"][0]["content"]
        self.assertIn("我的方案：多元过程漂移监控", sent)


class RoutesTests(unittest.TestCase):
    def test_routes(self):
        self.assertEqual(set(M.ROUTES), {"/api/method/validate", "/api/method/save", "/api/method/list",
                                         "/api/method/delete", "/api/method/get", "/api/method/ai_draft",
                                         "/api/method/methods_text", "/api/method/plan_upload",
                                         "/api/method/ai_generate", "/api/method/read_file", "/api/method/from_file"})
        self.assertTrue(all(callable(f) for f in M.ROUTES.values()))

    def test_library_listing_still_clean(self):
        for m in list_methods():
            self.assertTrue(m["title"] and m["reference"] and m["detects"])

    def test_no_model_identifiers_in_new_files(self):
        import re
        for f in (Path(cs.__file__), Path(M.__file__), STATIC / "method.js"):
            text = f.read_text("utf-8").lower()
            self.assertIsNone(re.search(r"claude-|gpt-|opus|sonnet|haiku", text), f)


# ====================================================================== 前端
@unittest.skipUnless(shutil.which("node"), "需要 node")
class FrontendTests(unittest.TestCase):
    def test_syntax(self):
        r = subprocess.run(["node", "--check", str(STATIC / "method.js")], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_render_with_fake_dom(self):
        script = r"""
const fs = require('fs'), vm = require('vm');
const dir = process.argv[1];
const byId = {};
class El {
  constructor(tag) { this.tagName = tag; this.children = []; this.attrs = {}; this.dataset = {}; this._text = ""; this.value = "";
    const cls = new Set(); this._cls = cls; this.style = {};
    this.classList = { add: (...c) => c.forEach(x => cls.add(x)), remove: (...c) => c.forEach(x => cls.delete(x)),
      contains: c => cls.has(c), toggle: (c, on) => { const v = on === undefined ? !cls.has(c) : !!on; v ? cls.add(c) : cls.delete(c); return v; } }; }
  setAttribute(k, v) { this.attrs[k] = String(v); if (k === "id") byId[v] = this; if (k === "value") this.value = String(v);
    if (k.startsWith("data-")) this.dataset[k.slice(5)] = String(v); }
  getAttribute(k) { return this.attrs[k]; }
  append(...ns) { ns.forEach(n => this.children.push(typeof n === "string" ? { nodeType: 3, textContent: n } : n)); }
  appendChild(n) { this.append(n); return n; }
  remove() {}
  get lastChild() { return this.children[this.children.length - 1]; }
  set textContent(t) { this._text = t; this.children = []; }
  get textContent() { return this._text + this.children.map(c => c.textContent || "").join(""); }
  set innerHTML(h) { this.children = []; }
  querySelector() { return null; } querySelectorAll() { return []; }
  addEventListener() {} scrollIntoView() {} dispatchEvent() {}
}
global.window = global; global.Node = El;
global.document = { createElement: t => new El(t), createTextNode: t => ({ nodeType: 3, textContent: t }),
  createElementNS: (_, t) => new El(t), getElementById: id => byId[id] || null, querySelectorAll: () => [],
  querySelector: () => null, addEventListener() {}, dispatchEvent() {}, readyState: "complete",
  head: new El("head"), body: new El("body"), documentElement: new El("html") };
global.CustomEvent = class { constructor(t, o) { this.type = t; this.detail = o && o.detail; } };
global.Event = class { constructor(t) { this.type = t; } };
global.MutationObserver = class { observe() {} };
global.localStorage = { getItem: () => null, setItem() {} };
global.matchMedia = () => ({ matches: false });
global.history = { replaceState() {} }; global.scrollTo = () => {}; global.location = { hash: "" };
global.getComputedStyle = () => ({ getPropertyValue: () => "#333" });
const posted = [];
global.fetch = (url, opt) => { posted.push(url);
  const body = url === "/api/method/list" ? { methods: [{ id: "custom_0123456789", name: "我的", kind: "formula", family: "univariate",
    direction: "upper", params: [{ name: "lam", default: 0.1 }], chart_spec: { type: "library", method: "custom_0123456789", params: { lam: 0.1 } } }], errors: [] } : { methods: [] };
  return Promise.resolve({ ok: true, json: () => Promise.resolve(body) }); };
for (const f of ["i18n.js", "common.js"]) vm.runInThisContext(fs.readFileSync(dir + "/" + f, "utf8"), { filename: f });
for (const id of ["model", "phi", "noise", "df", "gamma_shape", "dim", "corr", "corr_type", "shift_dir", "ftype", "tau",
                  "drift_period", "deltas", "seed", "target", "charts"]) { const e = new El("input"); e.setAttribute("id", id); }
const box = new El("div"); box.setAttribute("id", "methodBox");
vm.runInThisContext(fs.readFileSync(dir + "/method.js", "utf8"), { filename: "method.js" });
vm.runInThisContext(`
  methodInit();
  const out = { text: byId.methodText.value.split("\\n").length, tabs: !!byId.methodAi, plan: !byId.methodPlanBtn && !!byId.methodUpload && !!byId.methodModeDefine,
                style: !!byId["method-style"] };
  methodParamRow({ name: "lam", default: 0.2, label: "λ" });
  out.params = methodReadParams();
  out.def = methodDefinition().kind;
  methodSwitch("code"); out.code = byId.methodText.value.includes("def statistic");
  methodSwitch("formula"); out.back = byId.methodText.value.startsWith("param lam");
  methodRenderValidation({ ok: true, errors: [], warnings: ["w"], latex: ["z_t = x_t"], seconds: 0.1, needs_incontrol: false,
    ic_summary: { n: 10, T: 20, mean: 1, sd: 1, median: 1, q95: 2, q99: 3, max: 4 },
    oc_summary: { shift: 1, mean: 2, sd: 1, median: 2, q95: 3, q99: 4, max: 5 },
    preview: { ic: [1, 2, 3], oc: [1, 3, 5], tau: 2, shift: 1.5 } }, byId.methodValOut);
  out.val = byId.methodValOut.children.length;
  methodRenderValidation({ ok: false, errors: ["公式里有未定义的名字：k"], missing_params: ["k"] }, byId.methodValOut);
  out.err = byId.methodValOut.children.length;
  methodApplyDesign({ process: { model: "ar1", phi: 0.6, noise: "t", df: 5, dim: 3, corr: 0.5 }, fault: { type: "drift", tau: 100 },
    deltas: [0.5, 1], seed: 9, target_arl0: 200, charts: [] });
  out.applied = [byId.model.value, byId.dim.value, byId.ftype.value, byId.deltas.value, byId.target.value].map(String);
  setTimeout(() => { out.list = byId.methodList.children.length; out.spec = methodChartSpec("custom_0123456789");
    out.posted = posted; console.log(JSON.stringify(out)); }, 20);
`);
"""
        r = subprocess.run(["node", "-e", script, str(STATIC)], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertTrue(out["tabs"] and out["plan"] and out["style"] and out["code"] and out["back"])
        self.assertGreaterEqual(out["text"], 3)
        self.assertEqual(out["params"], [{"name": "lam", "default": 0.2, "label": "λ", "source": "user"}])
        self.assertEqual(out["def"], "formula")
        self.assertGreaterEqual(out["val"], 5)
        self.assertEqual(out["err"], 2)
        self.assertEqual(out["applied"], ["ar1", "3", "drift", "0.5, 1", "200"])
        self.assertEqual(out["list"], 1)
        self.assertEqual(out["spec"]["method"], "custom_0123456789")
        self.assertIn("/api/method/list", out["posted"])


if __name__ == "__main__":
    unittest.main()
