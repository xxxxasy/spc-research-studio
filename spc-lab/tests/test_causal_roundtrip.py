"""因果图 ↔ 方程双向同步的往返不丢信息（论文 3.5 节说两种形式互为逆运算）。

以前的错误：同一个父变量既有线性项又有非线性项（如 0.8*x + 0.3*x**2）时，解析出的边只标“非线性”、不带线性系数，
图上改任意一处后由图重写方程，线性项 0.8*x 就丢了；写回方程时系数还只留 6 位有效数字。
这里检查：方程 → 图 → 方程 后，① 每个变量的线性系数、常数、噪声系数、噪声分布、非线性部分都相同；
② 同样的种子模拟出的数据相同（各项顺序可能重排，浮点末位可差约 1e-15）；③ 再往返一次文字完全不变；④ 图上改一条边后，别处的信息都还在。
"""
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from spc_lab.engine.causal import _fmt, graph_to_equations, parse_text, simulate  # noqa: E402

CASES = {
    "同变量线性加非线性": "x1 = e1\nx2 = 0.8*x1 + 0.3*x1**2 + e2\n",
    "线性在后、减号": "x1 = e1\nx2 = 0.5*x1**3 - 1.25*x1 + e2\n",
    "多个滞后": "x1 = 0.5*x1[t-1] - 0.2*x1[t-2] + e1\nx2 = 0.3*x1[t-1] + 0.1*x1[t-3] + 0.4*x2[t-1] + e2\n",
    "滞后的线性加非线性": "x1 = 0.6*x1[t-1] + e1\nx2 = 0.4*x1[t-1] + 0.1*x1[t-1]**2 + 0.7*x1 + e2\n",
    "自定义噪声系数和分布": "x1 = 0.3*e1\nx2 = 0.9*x1 - 2*e2\nx1 ~ t(0.5, df=3)\nx2 ~ uniform(2)\n",
    "常数项": "x1 = 2.5 + e1\nx2 = -1.5 + 0.7*x1 + 0.2*sin(x1) + e2\n",
    "精确系数": "x1 = e1\nx2 = 0.123456789*x1 + 0.0000001*x1**2 + 0.3333333333333333*x1[t-1] + e2\n",
    "非线性含两个父变量": "x1 = e1\nx2 = e2\nx3 = 0.5*x1 + 0.2*x2 + 0.1*x1*x2 + tanh(x2) + e3\n",
}


def node_info(m):
    out = {}
    for n in m.nodes:
        out[n["name"]] = {k: n.get(k) for k in ("noise", "noise_sd", "df", "noise_coef", "const", "extra")}
    return out


def edge_info(m):
    return sorted((e["from"], e["to"], e["lag"], e["coef"], e["nonlinear"]) for e in m.edges)


def round_trip(m, edges=None):
    return parse_text(graph_to_equations({"nodes": m.nodes, "edges": m.edges if edges is None else edges}))


class RoundTripTests(unittest.TestCase):
    def test_equations_graph_equations_keeps_everything(self):
        for name, text in CASES.items():
            with self.subTest(name):
                m1 = parse_text(text)
                m2 = round_trip(m1)
                self.assertEqual(edge_info(m2), edge_info(m1))
                self.assertEqual(node_info(m2), node_info(m1))
                t2 = graph_to_equations({"nodes": m2.nodes, "edges": m2.edges})
                self.assertEqual(graph_to_equations({"nodes": round_trip(m2).nodes, "edges": round_trip(m2).edges}), t2)
                a = simulate(m1, 300, seed=4, burn_in=50)["columns"]
                b = simulate(m2, 300, seed=4, burn_in=50)["columns"]
                # 数学上相同；图写回方程时各项按“常数、线性（按滞后）、非线性、噪声”的顺序排，浮点加法顺序可能变，
                # 末位可差约 1e-15，所以按相对误差 1e-12 比较
                for v in m1.names:
                    np.testing.assert_allclose(np.asarray(a[v], float), np.asarray(b[v], float), rtol=1e-12, atol=1e-12,
                                               err_msg=f"{name} {v}")

    def test_mixed_edge_keeps_linear_coefficient(self):
        m = parse_text(CASES["同变量线性加非线性"])
        e = [x for x in m.edges if x["to"] == "x2"]
        self.assertEqual(len(e), 1)
        self.assertTrue(e[0]["nonlinear"])
        self.assertEqual(e[0]["coef"], 0.8)
        txt = graph_to_equations({"nodes": m.nodes, "edges": m.edges})
        self.assertIn("0.8*x1", txt)
        self.assertIn("x1 ** 2", txt)

    def test_editing_another_edge_on_graph_keeps_mixed_terms(self):
        """图上改一条别的边（系数 0.7 → 0.9）后由图重写方程：同变量的线性项、非线性项、噪声设置都还在。"""
        m = parse_text("x1 = 2 + e1\nx2 = 0.7*x1 + e2\nx3 = 0.8*x2 + 0.3*x2**2 + 0.5*e3\nx3 ~ t(0.4, df=4)\n")
        edges = [dict(e) for e in m.edges]
        for e in edges:
            if e["from"] == "x1" and e["to"] == "x2":
                e["coef"] = 0.9
        m2 = round_trip(m, edges)
        got = {(e["from"], e["to"]): e for e in m2.edges}
        self.assertEqual(got[("x1", "x2")]["coef"], 0.9)
        self.assertEqual(got[("x2", "x3")]["coef"], 0.8)
        self.assertTrue(got[("x2", "x3")]["nonlinear"])
        n3 = node_info(m2)["x3"]
        self.assertEqual((n3["noise"], n3["noise_sd"], n3["df"], n3["noise_coef"]), ("t", 0.4, 4.0, 0.5))
        self.assertIn("x2 ** 2", n3["extra"])
        self.assertEqual(node_info(m2)["x1"]["const"], 2.0)

    def test_stability_counts_linear_part_of_mixed_edge(self):
        """动态稳定性检查要算上“线性加非线性”边的线性部分：1.2*x[t-1] + 0.01*x[t-1]**2 的线性部分不平稳。"""
        m = parse_text("x1 = 1.2*x1[t-1] + 0.01*x1[t-1]**2 + e1\n")
        self.assertGreaterEqual(m.spectral_radius, 1.0)
        self.assertTrue(any("不平稳" in w for w in m.warnings))

    def test_coefficients_kept_exactly_unless_summed(self):
        m = parse_text("x1 = e1\nx2 = 0.3333333333333333*x1 + 0.1*x1[t-1] + 0.2*x1[t-1] + 0.1234567890123456*e2\n")
        c = {(e["from"], e["lag"]): e["coef"] for e in m.edges if e["to"] == "x2"}
        self.assertEqual(c[("x1", 0)], 0.3333333333333333)      # 单独一项：原样
        self.assertEqual(c[("x1", 1)], 0.3)                     # 0.1 + 0.2 相加：收掉末位误差
        self.assertEqual(node_info(m)["x2"]["noise_coef"], 0.1234567890123456)
        m2 = round_trip(m)
        self.assertEqual(edge_info(m2), edge_info(m))

    def test_number_format_reads_back_exactly(self):
        r = np.random.default_rng(7)
        vals = [0.1, 0.3, 1 / 3, 2.0, 123456789.125, 1e-7, 2.5e-12, 0.30000000000000004, 1e15 + 0.5]
        vals += list(r.normal(size=200) * 10.0 ** r.integers(-9, 9, 200))
        for v in vals:
            s = _fmt(abs(v))
            self.assertNotIn("e", s.lower())
            self.assertEqual(float(s), abs(v), s)


if __name__ == "__main__":
    unittest.main()
