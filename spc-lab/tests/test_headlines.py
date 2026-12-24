"""大标题结论：每一段偏移最快的图都要写到，不能只写两头（界面把这句话放成大字）。"""
import unittest

from spc_lab.studio.interpret._basic import arl_study
from spc_lab.studio.interpret._comparison import compare, fastest_ranges


def _res(best, deltas=(0.25, 0.5, 0.75, 1, 1.25, 1.5, 2, 2.5, 3), names=("Shewhart", "EWMA", "CUSUM")):
    oc = lambda: [{"delta": d, "ced": 5.0, "ced_mcse": 0.1, "detect_rate": 0.5} for d in deltas]
    return {"mode": "simulation", "metric": "ced", "tau": 100, "window": 10, "target_arl0": 370, "sizes": {"n_oc": 5000},
            "results": [{"name": n, "status": "ok", "arl0": 370, "arl0_mcse": 5, "arl0_ratio": 1.0, "oc": oc()} for n in names],
            "best": [{"delta": d, "best": b, "ties": t} for d, (b, t) in zip(deltas, best)]}


def _headline(r, lang="zh"):
    return compare(r)[lang]["headline"]


class CompareHeadline(unittest.TestCase):
    def test_middle_range_is_not_skipped(self):
        r = _res([("EWMA", [])] * 3 + [("CUSUM", ["EWMA"])] + [("CUSUM", [])] * 4 + [("Shewhart", [])])
        self.assertEqual(_headline(r), "没有一张图处处最好：δ = 0.25–0.75 时 EWMA 最快，δ = 1 时 CUSUM、EWMA 相当，δ = 1.25–2.5 时 CUSUM 最快，δ = 3 时 Shewhart 最快。")
        en = _headline(r, "en")
        for part in ("EWMA at δ = 0.25–0.75", "CUSUM and EWMA level at δ = 1", "CUSUM at δ = 1.25–2.5", "Shewhart at δ = 3"):
            self.assertIn(part, en)

    def test_every_winner_is_named(self):
        import itertools
        for combo in itertools.product(("Shewhart", "EWMA", "CUSUM"), repeat=4):
            h = _headline(_res([(c, []) for c in combo], deltas=(0.5, 1, 2, 3)))
            for c in set(combo):
                self.assertIn(c, h, combo)

    def test_same_chart_everywhere(self):
        self.assertIn("在所有偏移量下都最快；", _headline(_res([("EWMA", [])] * 9)))

    def test_tied_everywhere_is_not_called_fastest(self):
        h = _headline(_res([("EWMA", ["CUSUM"])] * 9))
        self.assertIn("并列最快", h)
        self.assertIn("CUSUM", h)

    def test_ranges_merge_only_equal_neighbours(self):
        self.assertEqual(fastest_ranges([(1, ["A", "B"]), (2, ["B", "A"]), (3, ["A"]), (4, ["B"])]), [(1, 2, ("A", "B")), (3, 3, ("A",)), (4, 4, ("B",))])

    def test_more_than_five_ranges_points_to_the_table(self):
        h = _headline(_res([(n, []) for n in ("EWMA", "CUSUM") * 3], deltas=(1, 2, 3, 4, 5, 6)))
        self.assertIn("其余见表", h)


class ArlStudyHeadline(unittest.TestCase):
    def test_names_every_range(self):
        val = {"Shewhart": (40, 6, 2), "EWMA": (9, 4, 3), "CUSUM": (12, 3, 2.6)}
        r = {"target_arl0": 370, "tau": 1, "results": [{"name": n, "status": "ok", "arl0": 370, "arl0_mcse": 3,
             "oc": [{"delta": d, "arl": v, "mcse": 0.01} for d, v in zip((1, 2, 3), vs)]} for n, vs in val.items()]}
        h = arl_study(r)["zh"]["headline"]
        for part in ("δ = 1 时 EWMA 最快", "δ = 2 时 CUSUM 最快", "δ = 3 时 Shewhart 最快"):
            self.assertIn(part, h)


class PathHeadline(unittest.TestCase):
    def test_false_alarm_before_the_fault_is_named(self):
        from spc_lab.studio.interpret._basic import path_demo
        r = {"tau": 100, "charts": [{"name": "Shewhart", "first_alarm": 100}, {"name": "EWMA", "first_alarm": 89}, {"name": "CUSUM", "first_alarm": 103}]}
        h = path_demo(r)["zh"]["headline"]
        self.assertIn("Shewhart 最先发现故障（延迟 1 个点）", h)      # 第 τ 个点已经是故障数据：在这一点报警算检出，延迟 1
        self.assertIn("EWMA 在故障前就误报，不算检出", h)
        self.assertNotIn("CUSUM", h)

    def test_alarm_after_a_false_alarm_is_not_denied(self):
        # 图上标着“故障后首次报警 t=120”时，标题不能写“没有控制图在故障后报警”
        from spc_lab.studio.interpret._basic import path_demo
        r = {"tau": 100, "charts": [{"name": "Shewhart", "first_alarm": None, "alarms": []}, {"name": "EWMA", "first_alarm": 89, "alarms": [89, 120, 121]}]}
        out = path_demo(r)
        self.assertIn("故障后最早在第 120 点又报警", out["zh"]["headline"])
        self.assertNotIn("没有控制图", out["zh"]["headline"])
        self.assertIn("point 120", out["en"]["headline"])
        r["charts"][1]["alarms"] = [89]
        self.assertIn("没有控制图在故障后报警", path_demo(r)["zh"]["headline"])


if __name__ == "__main__":
    unittest.main()
