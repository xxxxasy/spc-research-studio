"""案例应用的真实数据集用卡片网格铺满整行；模拟页的控制图名称不撑出边框。"""
import os
import unittest

STATIC = os.path.join(os.path.dirname(__file__), "..", "spc_lab", "studio", "static")


def _read(name):
    with open(os.path.join(STATIC, name), encoding="utf-8") as fh:
        return fh.read()


class CasesGridTests(unittest.TestCase):
    def test_cards_in_grid_full_width(self):
        js, css = _read("cases.js"), _read("console.css")
        self.assertIn('class: "cs-cards"', js)
        self.assertNotIn('el("div", { class: "grid2" })', js.split("function casesInit")[1])
        self.assertIn("在上面选一份数据", js)
        self.assertRegex(css, r"\.cs-cards \{[^}]*display:grid[^}]*auto-fill")
        self.assertRegex(css, r"@media \(max-width:640px\) \{ \.cs-cards \{ grid-template-columns:1fr; \}")


class ChartNameOverflowTests(unittest.TestCase):
    def test_chart_select_cannot_overflow(self):
        css, js = _read("console.css"), _read("sim.js")
        self.assertRegex(css, r"\.chart-item > select:first-child \{[^}]*max-width:100%[^}]*text-overflow:ellipsis")
        self.assertRegex(css, r"input, select, textarea \{ max-width:100%;")
        self.assertIn("nameTip", js)


if __name__ == "__main__":
    unittest.main()
