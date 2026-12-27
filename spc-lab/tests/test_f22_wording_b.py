"""2026-12-22 复查第 34–46 条（预测 / 优化 / 可解释报警、仿真 / 估计参数 / 多图对比、数据体检 / 可解释性工具 / 报错文字）。
每条用复查报告里的例子做回归测试：改之前是什么样，改之后应该是什么样。"""
import os
import re
import unittest
from collections import OrderedDict

import numpy as np

from spc_lab.engine.charts import ChartSpec
from spc_lab.stats import forecast as F
from spc_lab.studio import api, compare, health, interpret, phase1_api, samples, server
from spc_lab.studio.api import InputError
from spc_lab.studio.interpret._common import pct_text, plain_math
from spc_lab.studio.store import STORE


def _zh(it):
    return it["zh"]


def _all_text(it, lang="zh"):
    d = it[lang]
    parts = [d["headline"]] + d["findings"] + d["cautions"] + d["next"] + [t for _, t in d["checks"]]
    return "\n".join(parts)


def _static(name):
    with open(os.path.join(os.path.dirname(__file__), "..", "spc_lab", "studio", "static", name), encoding="utf-8") as f:
        return f.read()


def _add(name, cols):
    return STORE.add(name, OrderedDict((k, np.asarray(v, float) if not isinstance(v[0], str) else list(v))
                                       for k, v in cols.items()), "imported").id


class Item34GreyModel(unittest.TestCase):
    """GM(1,1)：级比检验和残差检验不通过时，标题不能再写“精度等级：一级（好）”。"""

    def _res(self, ratio_ok=0.53, lb_p=0.0001, nflag=22):
        return {"model": "gm11", "name": {"zh": "灰色模型 GM(1,1)", "en": "Grey model GM(1,1)"}, "n": 120,
                "metrics": {"mape": 2.54, "rmse": 7.293}, "ljung_box": {"lags": 10, "p": lb_p},
                "residual_chart": {"panels": [{"n_flagged": nflag, "first_flag": 8}]},
                "gm11": {"grade": "一级（好）", "grade_en": "level 1 (good)", "C": 0.325, "P": 0.968, "a": -0.0032,
                         "mean_rel_error": 2.54, "ratio_ok": ratio_ok},
                "forecast": {"mean": [288.27]}, "params": [], "notes": []}

    def test_failing_checks_put_grade_into_findings(self):
        it = interpret.forecast(self._res())
        zh, en = it["zh"], it["en"]
        # 之前：标题“灰色模型 GM(1,1) 精度等级：一级（好）……”，级别 good
        self.assertIn("不适合这组数据", zh["headline"])
        self.assertIn("级比检验不通过", zh["headline"])
        self.assertIn("残差有自相关", zh["headline"])
        self.assertNotIn("一级", zh["headline"])
        self.assertEqual(it["level"], "warn")
        self.assertTrue(any("一级（好）" in f and "不能说明模型适用" in f for f in zh["findings"]))
        self.assertIn("does not suit", en["headline"])
        # 下一步不再建议“提高 ARIMA 阶数”（这是 GM 模型）
        self.assertFalse(any("ARIMA 阶数" in x for x in zh["next"]))

    def test_passing_checks_keep_grade_headline(self):
        it = interpret.forecast(self._res(ratio_ok=1.0, lb_p=0.4, nflag=0))
        self.assertIn("精度等级：一级（好）", it["zh"]["headline"])
        self.assertEqual(it["level"], "good")

    def test_monthly_output_sample_end_to_end(self):
        samples.load_examples(include_hidden=True)
        d = next(x for x in STORE.list() if "月度" in x["name"])
        o = server.ROUTES["/api/stats/forecast"]({"dataset": d["id"], "column": "output", "model": "gm11", "h": 12})
        self.assertIn("不适合这组数据", o["interpretation"]["zh"]["headline"])


class Item35OptimizeReference(unittest.TestCase):
    """统计优化设计：优化结果比常用设计差时，标题推荐常用设计，并写明方向（长 0.21%）。"""

    def _res(self, best_arl1=9.94591, ref_arl1=9.92486):
        best = {"method": "pso", "name": {"zh": "粒子群算法", "en": "Particle swarm"}, "feasible": True,
                "x": {"k": 0.5352, "h": 4.51}, "objective": best_arl1, "arl0": 370.017, "arl1": best_arl1}
        return {"problem": "statistical", "chart": "cusum", "delta": 1.0, "arl0_target": 370.0, "runs": [best],
                "best": best, "reference": {"x": {"k": 0.5, "h": 4.7739}, "arl0": 370.004, "arl1": ref_arl1},
                "equivalence": {"tol_numeric": 0.001, "tied": ["pso"]}, "markov_states": 300}

    def test_worse_than_reference(self):
        it = interpret.optimize(self._res())
        zh = it["zh"]
        # 之前：标题“最优设计：k = 0.5352，h = 4.51，ARL1 = 9.9459（粒子群算法找到）”
        self.assertNotIn("最优设计", zh["headline"])
        self.assertIn("没有找到比常用设计更好的设计", zh["headline"])
        self.assertIn("k = 0.5，h = 4.7739", zh["headline"])
        self.assertIn("ARL1 长 0.21%", zh["headline"])
        self.assertTrue(any("优化结果的 ARL1 比它长 0.21%" in f for f in zh["findings"]))
        self.assertIn("found nothing better", it["en"]["headline"])

    def test_better_than_reference_keeps_best(self):
        it = interpret.optimize(self._res(best_arl1=9.5))
        self.assertIn("最优设计", it["zh"]["headline"])
        self.assertTrue(any("ARL1 缩短" in f for f in it["zh"]["findings"]))

    def test_equal_within_numeric_error(self):
        it = interpret.optimize(self._res(best_arl1=9.92486 * 1.0005))
        self.assertIn("与常用设计等价", it["zh"]["headline"])


class Item36AlarmTie(unittest.TestCase):
    """可解释报警：阶跃和漂移证据持平（42% 对 42%）时，标题写“阶跃或漂移（证据相当）”。"""

    def _res(self, w_step=0.4197, w_drift=0.4184):
        return {"names": ["temperature", "pressure", "flow"], "p": 3, "best": "step", "alarm_label": 608,
                "best_info": {"change_label": 600, "delay": 8, "shift_sd": [0.1, 1.2, 0.3]},
                "models": [{"model": "step", "name": "均值阶跃", "name_en": "Step shift in mean", "weight": w_step},
                           {"model": "drift", "name": "均值漂移（线性趋势）", "name_en": "Linear drift in mean", "weight": w_drift},
                           {"model": "step_variance", "name": "均值阶跃 + 波动变大", "name_en": "x", "weight": 0.16},
                           {"model": "none", "name": "无变化", "name_en": "No change", "weight": 0.0}],
                "method": "t2", "ref_rows": 200, "n_alarms": 11, "shift": {"n_after": 9}}

    def test_tie_headline(self):
        it = interpret.alarm(self._res())
        h = it["zh"]["headline"]
        # 之前：“……类型是均值阶跃，比报警早 8 个点（证据份额 42%）”
        self.assertIn("「均值阶跃」或「均值漂移（线性趋势）」", h)
        self.assertIn("证据相当（42% 对 42%）", h)
        self.assertIn("either", it["en"]["headline"])

    def test_clear_winner_unchanged(self):
        it = interpret.alarm(self._res(w_step=0.8, w_drift=0.1))
        self.assertIn("类型是均值阶跃", it["zh"]["headline"])
        self.assertNotIn("证据相当", it["zh"]["headline"])


class Item37MapeNearZero(unittest.TestCase):
    """数据接近 0 或正负都有时不报告 MAPE（之前：均值偏移示例 MAPE = 219.15%（较差））。"""

    def test_metrics_skip_mape(self):
        rng = np.random.default_rng(1)
        y = rng.normal(0.45, 1.0, 200)
        m = F._metrics(y, y + rng.normal(0, 0.3, 200))
        self.assertIsNone(m["mape"])
        self.assertEqual(m["mape_skipped"], "near_zero")
        pos = 100 + rng.normal(0, 1, 50)
        self.assertIsNotNone(F._metrics(pos, pos + 0.5)["mape"])

    def test_interpretation_explains(self):
        samples.load_examples(include_hidden=True)
        d = next(x for x in STORE.list() if "均值偏移" in x["name"])
        o = server.ROUTES["/api/stats/forecast"]({"dataset": d["id"], "column": "x", "model": "arima", "h": 0})
        zh = o["interpretation"]["zh"]
        self.assertFalse(any("MAPE =" in f for f in zh["findings"]))
        self.assertTrue(any("MAPE 没有意义" in f for f in zh["findings"]))


class Item38ArlCompareQualifier(unittest.TestCase):
    """ARL 比较：各图验证 ARL₀ 不一致时标题加限定；图名用界面写法 EWMA（λ=0.1）。"""

    def _row(self, name, display, a0, se, st, arls):
        return {"name": name, "display": display, "arl0": a0, "arl0_mcse": se, "status": st,
                "oc": [{"delta": d, "arl": a, "mcse": s} for d, a, s in arls]}

    def test_reviewer_example(self):
        r = {"target_arl0": 370, "tau": 1, "results": [
            self._row("Shewhart", "Shewhart 单值/均值图", 387.8, 12.7, "imprecise", [(0.5, 156.8, 7.2), (1.0, 45.7, 2.1)]),
            self._row("EWMA(lambda=0.1,steady)", "EWMA（λ=0.1）", 344.78, 11.74, "imprecise", [(0.5, 28.07, 0.87), (1.0, 9.51, 0.2)]),
            self._row("CUSUM(k=0.5)", "CUSUM（k=0.5）", 373.8, 11.4, "imprecise", [(0.5, 35.6, 1.3), (1.0, 9.68, 0.24)])]}
        it = interpret.arl_study(r)
        txt = _all_text(it)
        # 之前：“在所有偏移量下 EWMA(lambda=0.1,steady) 都最快或并列最快（失控 ARL₁最小）。”
        self.assertNotIn("lambda=", txt)
        self.assertIn("EWMA（λ=0.1）", it["zh"]["headline"])
        self.assertIn("ARL₀ 不完全相同，比较只作参考", it["zh"]["headline"])
        self.assertEqual(it["level"], "warn")
        # 统一判据（|ARL₀ − 目标| ≤ max(5%×目标, 3×SE)）下三张图都没有偏离目标，只是精度不足：
        # 不再另用“超过 2 个标准误”的说法（会和“达标”矛盾），改为提示调高精度
        self.assertFalse(any("2 个蒙特卡洛标准误" in c for c in it["zh"]["cautions"]))
        self.assertTrue(any("精度不足" in t for t in it["zh"]["next"]))
        self.assertIn("indicative", it["en"]["headline"])

    def test_display_names(self):
        self.assertEqual(api._chart_display(ChartSpec(type="ewma", lam=0.1).to_dict())["display"], "EWMA（λ=0.1）")
        self.assertEqual(api._chart_display(ChartSpec(type="ewma", lam=0.2, limits="time").to_dict())["display"], "EWMA（λ=0.2，时变控制限）")
        self.assertEqual(api._chart_display(ChartSpec(type="cusum", k=0.5).to_dict())["display"], "CUSUM（k=0.5）")
        self.assertEqual(phase1_api._display(ChartSpec(type="shewhart", name="我的图")), "我的图")

    def test_api_rows_carry_display(self):
        o = server.ROUTES["/api/arl"]({"process": {}, "charts": [{"type": "ewma", "lam": 0.1}], "target_arl0": 50,
                                        "fault": {"type": "mean_shift", "deltas": [1.0]}, "n_cal": 500, "n_val": 500,
                                        "n_oc": 200, "seed": 1})
        self.assertEqual(o["results"][0]["display"], "EWMA（λ=0.1）")
        self.assertNotIn("lambda=", _all_text(o["interpretation"]))


class Item39EstimatedHigh(unittest.TestCase):
    """估计参数：AARL₀ 远高于目标不打 ✓，并说明“±”是蒙特卡洛标准误。"""

    def _res(self, aarl, se):
        return {"target_arl0": 370, "settings": {"m": 30, "n": 1, "eps": 0.1, "p": 0.1}, "results": [
            {"name": "Shewhart 单值/均值图", "limits": "known",
             "ic": {"aarl": aarl, "aarl_se": se, "sdarl": 20.0, "p_below": 0.05, "p_below_se": 0.01},
             "oc": [{"delta": 1.0, "aarl": 50.0, "aarl_se": 1.0}]}]}

    def test_far_above_target_is_neutral(self):
        it = interpret.arl_estimated(self._res(1994, 649.4))
        ck = it["zh"]["checks"][0]
        # 之前：[True, "Shewhart（代入法）：AARL₀ = 1994 ± 649.4（目标 370）"]
        self.assertIsNone(ck[0])
        self.assertIn("± 为蒙特卡洛标准误", ck[1])
        self.assertIn("明显高于目标", ck[1])
        self.assertTrue(any("检出会变慢" in c and "SDARL₀" in c for c in it["zh"]["cautions"]))
        self.assertIn("Monte Carlo SE", it["en"]["checks"][0][1])

    def test_on_target_still_passes(self):
        it = interpret.arl_estimated(self._res(372, 8))
        self.assertIs(it["zh"]["checks"][0][0], True)

    def test_below_target_fails(self):
        it = interpret.arl_estimated(self._res(300, 8))
        self.assertIs(it["zh"]["checks"][0][0], False)


class Item40LabeledCompare(unittest.TestCase):
    """带标签对比：写明延迟的计数方式；Wilson 下限 0.04% 不再显示成 0.0%。"""

    def _res(self):
        x = {"name": "hotelling_t2", "display": "Hotelling T² 图", "h": 14.25, "false_alarm_ci": [0.000401305, 0.0127598],
             "segment_rate_ci": [0.292402, 1.0], "mean_delay_ci": [1.0, 8.0], "false_alarms": 1, "n_ic": 440,
             "false_alarm_rate": 0.00227273, "detect_rate_points": 0.08125, "segments_detected": 3, "n_segments": 3,
             "mean_delay": 4.0, "localization": {"picked": [1, 0, 2], "checked": 0, "accuracy": None}}
        return {"mode": "labeled", "results": [x], "phase1": 600, "columns": ["a", "b", "c"], "n_ic": 440,
                "n_oc": 160, "n_segments": 3, "calibration": "simulated", "target_arl0": 370}

    def test_delay_definition_and_small_bound(self):
        it = interpret.compare(self._res())
        txt = _all_text(it)
        self.assertIn("0.040%–1.3%", txt)          # 之前：0.0%–1.3%
        self.assertNotIn("0.0%–", txt)
        self.assertTrue(any("故障开始的行 + 1" in c for c in it["zh"]["cautions"]))
        self.assertTrue(any("counts as 1" in c for c in it["en"]["cautions"]))

    def test_pct_text(self):
        self.assertEqual(pct_text(0.000401305), "0.040%")
        self.assertEqual(pct_text(0.0127598), "1.3%")
        self.assertEqual(pct_text(0.0), "0.0%")
        self.assertEqual(pct_text(None), "—")
        self.assertEqual(pct_text(1e-9), "< 0.0001%")

    def test_cmp_js_pct(self):
        js = _static("cmp.js")
        self.assertIn("toPrecision(2)", js)
        self.assertIn("故障开始的行 + 1", js)


class Item41HealthDateParts(unittest.TestCase):
    """数据体检：不再把 month / day / year 当成过程变量。"""

    def test_builtin_resistor_uses_suggested_column(self):
        samples.load_builtin("nist_standard_resistor")
        d = next(x for x in STORE.list() if x["meta"].get("builtin") == "nist_standard_resistor")
        o = server.ROUTES["/api/health/check"]({"dataset": d["id"]})
        # 之前：“1000 行、4 个数值列”，month、day、year 都算进去
        self.assertEqual(o["input"]["columns"], ["resistance"])
        self.assertEqual({e["column"] for e in o["excluded_cols"]}, {"month", "day", "year"})
        self.assertTrue(all(e["reason"] == "date_part" for e in o["excluded_cols"]))
        txt = _all_text(o["interpretation"])
        self.assertNotIn("year 与", txt)
        self.assertIn("自动排除了不是过程变量的列", txt)

    def test_imported_dataset_drops_date_parts_and_ids(self):
        rng = np.random.default_rng(3)
        n = 120
        did = _add("体检日期分量", {"year": [2020.0 + i // 60 for i in range(n)], "month": [1.0 + (i // 5) % 12 for i in range(n)],
                                  "id": list(np.arange(1.0, n + 1)), "temp": list(rng.normal(80, 1, n)),
                                  "press": list(rng.normal(2, 0.1, n))})
        ds = STORE.get(did)
        cols, excl = health._default_cols(ds, None, None)
        self.assertEqual(cols, ["temp", "press"])
        self.assertEqual({e["column"]: e["reason"] for e in excl}, {"year": "date_part", "month": "date_part", "id": "id"})
        # 用户自己选的列照样体检
        r = health.check_dataset(ds, ["year", "temp"])
        self.assertEqual(r["input"]["columns"], ["year", "temp"])
        self.assertNotIn("excluded_cols", r)


class Item42ExplainDropped(unittest.TestCase):
    """可解释性工具：数据集模式报告去掉的缺失行数；报错不再写“从 0 起”“data 格式不对”。"""

    def test_dropped_reported(self):
        from spc_lab.studio import interpret_api as IA
        rng = np.random.default_rng(5)
        a, b = list(rng.normal(size=120)), list(rng.normal(size=120))
        a[3] = float("nan"); b[10] = float("nan")
        did = _add("解释缺失", {"a": a, "b": b})
        d = IA._data({"data": {"source": "dataset", "dataset": did, "columns": ["a", "b"], "phase1": 60}}, 2)
        self.assertEqual((d["n_total"], d["dropped"]), (120, 2))

    def test_messages(self):
        from spc_lab.studio import interpret_api as IA
        with self.assertRaises(InputError) as e:
            IA._data({"data": "x"}, 2)
        self.assertNotIn("data 格式", str(e.exception))
        with self.assertRaises(InputError) as e:
            IA._data({"dim": 3, "data": {"source": "sim", "shift_vars": [5]}}, 3)
        self.assertNotIn("从 0 起", str(e.exception))
        self.assertIn("第 1–3 个变量", str(e.exception))

    def test_ui_note(self):
        js = _static("explainability.js")
        self.assertEqual(js.count("= xplDroppedNote(r)"), 3)


class Item43ConstantColumn(unittest.TestCase):
    def test_constant_not_too_few(self):
        did = _add("常数列", {"y": [1.0] * 5})
        o = server.ROUTES["/api/stats/normality"]({"dataset": did, "column": "y"})
        h = o["interpretation"]["zh"]["headline"]
        # 之前：“样本太少（5 个值），无法判断分布。”
        self.assertIn("数据没有波动", h)
        self.assertNotIn("样本太少", h)
        did = _add("常数列 30", {"y": [2.5] * 30})
        o = server.ROUTES["/api/stats/normality"]({"dataset": did, "column": "y"})
        self.assertIn("数据没有波动", o["interpretation"]["zh"]["headline"])


_CODE = re.compile(r"\b(mean_shift|sd_scale|var_deltas|vars|normal, t|labeled|simulation|columns|equi|ar1|steady)\b")


class Item44ErrorMessages(unittest.TestCase):
    """报错里不露出内部代码或公式。"""

    def _err(self, fn, *a):
        with self.assertRaises(InputError) as e:
            fn(*a)
        return str(e.exception)

    def test_fault_and_noise(self):
        msgs = [self._err(api.parse_fault, {"type": "ar_change", "vars": [0]}, None, 2),
                self._err(api.parse_fault, {"type": "mean_shift", "vars": [0], "var_deltas": [1, 2]}, None, 2),
                self._err(api.parse_fault, {"type": "bogus"}),
                self._err(api.parse_fault, {"type": "mean_shift", "var_deltas": [1]}),
                self._err(api.parse_fault, {"type": "corr_change", "corr_new": 0.3}, None, 1),
                self._err(api.parse_fault, {"type": "cyclic", "period": 2}),
                self._err(api.parse_process, {"noise": "cauchy"}),
                self._err(api.parse_process, {"dim": 2, "corr_type": "x"})]
        for m in msgs:
            self.assertIsNone(_CODE.search(m), m)
        self.assertIn("“自相关改变”故障不能只作用在指定变量上", msgs[0])
        self.assertIn("正态、t 分布、伽马分布、对数正态", msgs[6])

    def test_compare_health_t2(self):
        self.assertIsNone(_CODE.search(self._err(compare.compare_api, {"mode": "x"})))
        STORE.clear()    # 前面的测试可能留下很多份没保存的数据：仓库满了就不会再放示例（不悄悄删没保存的数据）
        samples.load_examples(include_hidden=True)
        d8 = next(x for x in STORE.list() if "三变量" in x["name"])["id"]
        m = self._err(server.ROUTES["/api/health/check"], {"dataset": d8, "columns": "temperature"})
        self.assertNotIn("columns", m)
        # T² 子组图：之前“子组太少：需要 m·n − m − p + 1 ≥ 1”
        rng = np.random.default_rng(2)
        did = _add("T2 少子组", {k: list(rng.normal(size=6)) for k in "abcd"})
        m = self._err(server.ROUTES["/api/stats/chart"], {"dataset": did, "chart": "t2", "columns": list("abcd"), "size": 2})
        self.assertNotIn("m·n", m)
        self.assertIn("4 个变量、每组 2 个时", m)
        self.assertIn("至少需要 4 个", m)

    def test_protocol_errors_are_plain(self):
        from spc_lab.studio import health_api, paper_api
        m = self._err(paper_api.autofill_api, {"source": "zzz"})
        self.assertIn("请求内容有误", m)
        self.assertNotIn("sweep", m)
        m = self._err(health_api.cases, {"action": "zzz"})
        self.assertNotIn("action", m)
        self.assertEqual(api.FIELD_LABELS["level"], "判据阈值")

    def test_sources_have_no_listed_codes(self):
        """整个后端：不再有“action 须为 …”“mode 须为 …”这类把内部代码列给用户的报错。"""
        root = os.path.join(os.path.dirname(__file__), "..", "spc_lab")
        pat = re.compile(r"Error\(f?\"(action|mode|format|source|kind|columns|var_deltas|calibration\.mode|figures|grid|scale|cov|state|run) 须")
        hits = []
        for dp, _, fs in os.walk(root):
            for f in fs:
                if f.endswith(".py"):
                    with open(os.path.join(dp, f), encoding="utf-8") as fh:
                        for i, line in enumerate(fh, 1):
                            if pat.search(line):
                                hits.append(f"{f}:{i}")
        self.assertEqual(hits, [])


class Item45NoLatexInInterpretation(unittest.TestCase):
    def test_plain_math(self):
        self.assertEqual(plain_math("离散比 $\\sigma_z$ ≈ 1.2"), "离散比 σ_z ≈ 1.2")
        self.assertEqual(plain_math("EWMA 超出 $\\pm 3\\sigma_z$ 控制限"), "EWMA 超出 ±3σ_z 控制限")
        self.assertEqual(plain_math("（$\\sigma_{\\bar{x}}$ 单位）"), "（σₓ̄ 单位）")
        self.assertEqual(plain_math("$\\mathrm{ARL}_0 = 370$"), "ARL₀ = 370")
        self.assertEqual(plain_math("没有公式"), "没有公式")

    def test_laney_ewma_cusum_interpretation(self):
        def ds(part):
            # 全套测试里别的测试会放进很多数据集，示例可能被挤掉（最多 30 份）：按名字现取，没有就单独放回
            found = [x for x in STORE.list() if part in x["name"]]
            if not found:
                samples.samples_api({"match": part})
                for b in samples.BUILTINS:
                    if part in b["name"] and not any(part in x["name"] for x in STORE.list()):
                        samples.load_builtin(b["key"])
                found = [x for x in STORE.list() if part in x["name"]]
            return found[0]["id"]
        samples.load_examples(include_hidden=True)
        d2, d9 = ds("晶圆"), ds("均值偏移")
        for req in ({"dataset": d2, "chart": "laney_u", "column": "defects", "size": 5},
                    {"dataset": d9, "chart": "ewma", "column": "x"},
                    {"dataset": d9, "chart": "cusum", "column": "x"}):
            o = server.ROUTES["/api/stats/chart"](req)
            for lang in ("zh", "en"):
                txt = _all_text(o["interpretation"], lang)
                self.assertNotIn("$", txt, req["chart"])
                self.assertNotIn("\\sigma", txt, req["chart"])


class Item46RangeText(unittest.TestCase):
    def test_open_unit_interval(self):
        self.assertEqual(api.range_text(1e-9, 1 - 1e-9), "须在 0 和 1 之间（不含端点）")
        self.assertEqual(api.range_text(1e-9, 1), "须大于 0、不超过 1")
        with self.assertRaises(InputError) as e:
            api._num({"p0": 1.0}, "p0", 0.5, 1e-9, 1 - 1e-9)
        # 之前：“假设比例 p₀ 须大于 0、不超过 1”（而 p₀ = 1 被拒绝）
        self.assertIn("须在 0 和 1 之间（不含端点）", str(e.exception))


if __name__ == "__main__":
    unittest.main()
