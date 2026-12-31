"""交给 AI 的点号从 1 数，并且和页面上写的点号一样（studio/point_numbers.py）。

做法：第 150 行放一个很明显的离群点、第 300 行起整体移动，看每个功能交给 AI 的结果里这些点写成几。
后台算的（run_tool）和页面上做的（summarize + page_result_text）两条路径都查；接口本身的返回（网页画图用的下标）不能变。"""
import copy
import json
import unittest
from unittest import mock

import numpy as np

from spc_lab.studio import analysis, api, assistant as A, page_drive as PD, point_numbers as PN
from spc_lab.studio.server import ROUTES
from spc_lab.studio.store import STORE

N = 400
S = {"source": "dataset", "columns": ["x", "y", "z"], "phase1": 140}
INDEX_KEYS = {"i", "i2", "excluded_new_idx", "index_0"}


def _csv(missing=()):
    rng = np.random.default_rng(3)
    x = rng.normal(size=N) * .5
    y = .6 * x + rng.normal(size=N) * .5
    z = rng.normal(size=N) * .5
    x[149], y[149], z[149] = 14, -14, 13
    x[299:] += 6
    lab = ["normal"] * N
    for i in range(219, 239):
        lab[i] = "A"
        x[i] += 3
        y[i] -= 4
    rows = ["x,y,z,lab,day"]
    for i in range(N):
        rows.append(f"{'' if i in missing else format(x[i], '.6f')},{y[i]:.6f},{z[i]:.6f},{lab[i]},D{i + 1}")
    return "\n".join(rows).encode()


def _load(name, missing=()):
    up = api.data_upload(_csv(missing), name + ".csv")
    return api.data_import({"token": up["token"]})["dataset"]["id"]


def _walk(v):
    if isinstance(v, dict):
        yield v
        for q in v.values():
            yield from _walk(q)
    elif isinstance(v, list):
        for q in v:
            yield from _walk(q)


class PointNumbers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.full, cls.miss = _load("点号"), _load("点号缺失", (9, 19))

    @classmethod
    def tearDownClass(cls):
        STORE.clear()

    def tool(self, name, args, raw=True):
        ok, text = A.run_tool(name, args, raw_rows=raw)
        self.assertTrue(ok, f"{name}: {text[:300]}")
        return json.loads(text)

    def page(self, name, args):
        req = PD.resolve(name, args)["params"]
        res = ROUTES[PD.PAGES[name]["api"]](dict(req))
        out, line = PD.summarize(name, req, res)
        return json.loads(A.page_result_text(name, out, True)), line

    def both(self, name, args):
        return [self.tool(name, args), self.page(name, args)[0]]

    def check_no_index(self, o, where):
        for d in _walk(o):
            self.assertFalse(INDEX_KEYS & set(d), (where, d))
            for a, b in (("change_row", "change_label"), ("alarm", "alarm_label"), ("first_new_flag", "first_new_label")):
                if d.get(a) is not None and d.get(b) is not None:
                    self.assertEqual(str(d[a]), str(d[b]), where)
            if "ci_rows" in d and "ci_labels" in d:
                self.assertEqual([str(v) for v in d["ci_rows"]], [str(v) for v in d["ci_labels"]], where)

    def test_control_chart_and_case(self):
        for name, args in (("control_chart", {"dataset": self.full, "chart": "imr", "column": "x", "phase1": 140}),
                           ("run_case_analysis", {"dataset": self.full, "column": "x", "phase1": 140})):
            for o in self.both(name, args):
                self.check_no_index(o, name)
                p = (o.get("chart") if name == "run_case_analysis" else o)["panels"][0]
                self.assertIn("150", [f["label"] for f in p["flagged_first_30"]])
                self.assertTrue(all("position_in_chart" not in f for f in p["flagged_first_30"]))
                self.assertTrue(all(isinstance(v, int) for v in p["violations"].values()))   # 这里是个数，不能加 1
                self.assertEqual(sum(1 for _ in p["flagged_first_30"]), min(30, p["n_flagged"]))

    def test_violation_counts_not_shifted(self):
        a = {"dataset": self.full, "chart": "imr", "column": "x", "phase1": 140}
        raw = analysis.control_chart(dict(a))
        o = self.tool("control_chart", a)
        for pr, po in zip(raw["panels"], o["panels"]):
            self.assertEqual({k: len(v) for k, v in pr["violations"].items()}, po["violations"])

    def test_missing_rows_keep_page_number_and_position(self):
        """有缺失值时，页面写的点号是数据行号，图上第几个点要少 2；剔除点的参数按图上第几个点填。"""
        a = {"dataset": self.miss, "chart": "imr", "column": "x", "phase1": 140}
        for o in self.both("control_chart", a):
            f = next(f for f in o["panels"][0]["flagged_first_30"] if f["label"] == "150")
            self.assertEqual(f["position_in_chart"], 148)
        r = self.tool("control_chart", {**a, "exclude": [148], "phase1": 200})
        self.assertNotIn("150", [f["label"] for f in r["panels"][0]["flagged_first_30"] if f.get("excluded")])
        raw = analysis.control_chart({**a, "exclude": [148], "phase1": 200})
        self.assertEqual(raw["panels"][0]["x"][raw["panels"][0]["excluded"][0]], "150")

    def test_label_column(self):
        o = self.tool("control_chart", {"dataset": self.full, "chart": "imr", "column": "x", "phase1": 140, "label": "day"})
        f = next(f for f in o["panels"][0]["flagged_first_30"] if f["label"] == "D150")
        self.assertEqual(f["position_in_chart"], 150)

    def test_forecast(self):
        """ARIMA 的残差从第 p + d + 1 个点起才有：加 1 还不够，要换成页面上的点号。"""
        for d in (0, 1):
            a = {"dataset": self.full, "column": "x", "model": "arima", "p": 1, "d": d, "q": 0}
            o = self.tool("forecast", a)
            self.check_no_index(o, "forecast")
            p = o["residual_chart"]["panels"][0]
            labs = [int(f["label"]) for f in p["flagged"]]
            self.assertIn(150, labs)
            self.assertEqual(p["first_flag"], labs[0])
            self.assertEqual(sorted({v for vs in p["violations"].values() for v in vs}), labs)
            pg, line = self.page("forecast", a)
            self.assertEqual(str(pg["residual_first_alarm"]), str(min(
                int(q["first_flag"]) for q in o["residual_chart"]["panels"] if q["first_flag"])))

    def test_forecast_many_alarms(self):
        """报警点多到列表被省略时，第一个报警点仍是页面上的点号。"""
        o = self.tool("forecast", {"dataset": self.full, "column": "x", "model": "regression"})
        raw = analysis.forecast({"dataset": self.full, "column": "x", "model": "regression"})
        for p, q in zip(o["residual_chart"]["panels"], raw["residual_chart"]["panels"]):
            self.assertEqual(p["first_flag"], int(q["flagged"][0]["label"]))

    def test_multivariate(self):
        for extra in ({}, {"method": "pca"}):
            a = {"dataset": self.full, "columns": ["x", "y", "z"], "phase": "phase2", "ref_rows": 140, **extra}
            raw = analysis.multivariate(dict(a))
            for o in self.both("multivariate_chart", a):
                self.check_no_index(o, "multivariate_chart")
                self.assertNotIn("row", json.dumps(o.get("flagged", [])))
            o = self.tool("multivariate_chart", a)
            for k in ("flags", "flags_t2", "flags_spe"):
                if isinstance(o.get(k), list):
                    self.assertEqual(o[k], [i + 1 for i in raw[k]])
            if not extra:
                self.assertEqual(o["first_new_flag"], 150)
        o = self.tool("multivariate_chart", {"dataset": self.full, "columns": ["x", "y", "z"], "phase": "phase2", "ref_rows": 140, "label": "day"})
        self.assertEqual((o["first_new_flag"], o["first_new_label"]), (150, "D150"))
        if isinstance(o["flagged"], list):
            self.assertEqual((o["flagged"][0]["row"], o["flagged"][0]["label"]), (150, "D150"))

    def test_explain_alarm(self):
        for extra in ({}, {"alarm": 305}):
            a = {"dataset": self.full, "columns": ["x", "y", "z"], "ref_rows": 140, "label": "lab", **extra}
            for o in self.both("explain_alarm", a):
                self.check_no_index(o, "explain_alarm")
                self.assertEqual(o["alarm_label"], str(extra.get("alarm", 150)))
                self.assertEqual(o["similar"][0]["rows"], [220, 239]) if extra or o["similar"] else None
                src = o.get("used_settings") or o.get("input")
                self.assertEqual(src.get("alarm"), extra.get("alarm"))      # 输入回显本来就从 1 数，不能再加
            if extra:
                self.assertEqual(o["best_info"]["change_row"], 300)

    def test_sixpack(self):
        o = self.tool("capability_sixpack", {"dataset": self.full, "column": "z", "lsl": -3, "usl": 3})
        raw = analysis_sixpack({"dataset": self.full, "column": "z", "lsl": -3, "usl": 3})
        self.assertEqual(raw["charts"]["top"]["flags"], [149])
        self.assertEqual(o["charts"]["top"]["flags"], [150])
        self.assertEqual(o["charts"]["bottom"]["flags"], [i + 1 for i in raw["charts"]["bottom"]["flags"]])
        self.assertLessEqual({150, 151}, set(o["charts"]["bottom"]["flags"]))
        self.assertEqual(o["charts"]["top"]["rule_flags"],
                         {k: [i + 1 for i in v] for k, v in raw["charts"]["top"]["rule_flags"].items()})

    def test_already_from_one(self):
        """本来就从 1 数的功能不能再加 1。"""
        for name, args in (("interpret_decompose", {"text": "stat = mahal(x)", "dim": 3}),
                           ("interpret_model", {"model": "attn_pred"})):
            for o in self.both(name, {**args, "data": {**S, "dataset": self.full}}):
                self.assertIn(150, o["alarms"], name)
                at = o.get("at_alarm") or o.get("at_alarm_first_3")
                self.assertIn(150, [e["t"] for e in at], name)
                self.assertTrue(all("index" not in e for e in at), name)
        o = self.tool("ml_monitor", {"dataset": self.full, "columns": ["x", "y", "z"], "phase1": 140, "method": "knn", "n_paths": 200})
        self.assertEqual(o["first_alarm"], 150)
        self.assertNotIn(149, [v for d in _walk(o) for v in d.values() if isinstance(v, int)])

    def test_api_result_unchanged(self):
        """接口给网页的下标不变；转换不改动传进来的结果。"""
        for fn, tool, a in ((analysis.control_chart, "control_chart", {"chart": "imr", "column": "x", "phase1": 140}),
                            (analysis.multivariate, "multivariate_chart", {"columns": ["x", "y", "z"], "ref_rows": 140}),
                            (analysis.explain_alarm, "explain_alarm", {"columns": ["x", "y", "z"], "ref_rows": 140}),
                            (analysis.forecast, "forecast", {"column": "x", "model": "arima", "p": 1, "d": 0, "q": 0})):
            r = fn({"dataset": self.full, **a})
            keep = copy.deepcopy(r)
            PN.for_ai(tool, r)
            self.assertEqual(json.dumps(r, default=str), json.dumps(keep, default=str), tool)
        r = analysis.multivariate({"dataset": self.full, "columns": ["x", "y", "z"], "phase": "phase2", "ref_rows": 140})
        self.assertEqual(r["first_new_flag"], 149)

    def test_explain_button(self):
        """“AI 解读”按钮：发给 AI 的内容里也从 1 数；列表被省略时不留从 0 数的下标。"""
        sent = {}

        def fake(text, *a, **k):
            sent["o"] = json.loads(text)
            return "好", None
        r = analysis.explain_alarm({"dataset": self.full, "columns": ["x", "y", "z"], "ref_rows": 140})
        with mock.patch.object(A, "llm_chat_full", fake), mock.patch.object(A, "_require_or", lambda *a: None):
            A.explain({"kind": "alarm", "result": {k: v for k, v in r.items() if k not in ("window_z", "window_fit")}})
            self.assertEqual(sent["o"]["result"]["alarm"], 150)
            A.explain({"kind": "control_chart", "result": {"panels": [
                {"flagged": "（80 项，已省略）", "first_flag": 7, "violations": {"1": [7, 9]}, "n_flagged": 80}]}})
            p = sent["o"]["result"]["panels"][0]
            self.assertEqual(p, {"flagged": "（80 项，已省略）", "n_flagged": 80})


def analysis_sixpack(req):
    return ROUTES["/api/stats/sixpack"](dict(req))


if __name__ == "__main__":
    unittest.main()
