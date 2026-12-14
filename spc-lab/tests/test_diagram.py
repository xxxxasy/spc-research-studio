"""绘图页（流程图、技术路线图）的写法解析和自动排版测试。"""
import http.client
import json
import math
import re
import threading
import unittest

try:
    import numpy  # noqa: F401  （控制台其他模块需要）
    HAVE_NUMPY = True
except ImportError:
    HAVE_NUMPY = False

if HAVE_NUMPY:
    from spc_lab.studio import diagram as D
    from spc_lab.studio.api import InputError
    from spc_lab.studio.server import make_server


def overlaps(a, b, gap=0.0):
    return (abs(a["x"] - b["x"]) < (a["w"] + b["w"]) / 2 + gap) and (abs(a["y"] - b["y"]) < (a["h"] + b["h"]) / 2 + gap)


def numbers(path):
    return [float(v) for v in re.findall(r"-?\d+(?:\.\d+)?", path)]


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class ParseTests(unittest.TestCase):
    def test_shapes_edges_labels(self):
        g = D.parse("""方向 左右
标题: 测试图
a([开始]) -> b[步骤] --> c{判断？}
c -->|否| b
c ==> d[(库)] : 是
e((圆))
f[/输入/]
g: 简写节点
样式 g 红
样式 f #123ABC
""")
        n = g["nodes"]
        self.assertEqual(g["direction"], "LR")
        self.assertEqual(g["title"], "测试图")
        self.assertEqual([n[k]["shape"] for k in "abcdefg"], ["stadium", "rect", "diamond", "database", "circle", "io", "rect"])
        self.assertEqual(n["g"]["label"], "简写节点")
        self.assertEqual(n["g"]["color"], D.COLORS["红"])
        self.assertEqual(n["f"]["color"][1], "#123ABC")
        e = [(x["src"], x["dst"], x["style"], x["label"]) for x in g["edges"]]
        self.assertEqual(e, [("a", "b", "solid", ""), ("b", "c", "dashed", ""), ("c", "b", "dashed", "否"), ("c", "d", "thick", "是")])

    def test_groups_comments_linebreak_and_roadmap(self):
        g = D.parse("""# 注释行
方向 上下   # 行尾注释
布局 路线图
分组 第一阶段
  a[甲\\n乙]
  b[丙]
结束
c[丁]
a -> c
""")
        self.assertEqual(g["layout"], "roadmap")
        self.assertEqual(g["groups"][0]["label"], "第一阶段")
        self.assertEqual(g["nodes"]["a"]["group"], 0)
        self.assertIsNone(g["nodes"]["c"]["group"])
        self.assertEqual(g["nodes"]["a"]["label"], "甲\n乙")

    def test_undefined_node_uses_its_id_and_label_kept_from_definition(self):
        g = D.parse("x -> y\ny[后来定义的文字]")
        self.assertEqual(g["nodes"]["x"]["label"], "x")
        self.assertEqual(g["nodes"]["y"]["label"], "后来定义的文字")

    def test_errors_name_the_line(self):
        cases = {
            "a -> ": "第 1 行",
            "a[没闭合": "括号没有闭合",
            "a -> b ?? c": "看不懂",
            "a\n样式 a 黄": "不认识的颜色",
            "a\n样式 zz 红": "不存在",
            "结束": "多了一个",
            "分组 x\na": "没有写",
            "分组 x\n分组 y\n结束": "不能嵌套",
            "方向 斜": "方向只能是",
            "布局 圆形": "布局只能是",
            "": "还没有节点",
        }
        for text, want in cases.items():
            with self.assertRaises(InputError, msg=text) as cm:
                D.parse(text)
            self.assertIn(want, str(cm.exception), text)
        with self.assertRaises(InputError):
            D.parse(123)

    def test_limits(self):
        with self.assertRaises(InputError):
            D.parse("a" * (D.MAX_TEXT + 1))
        with self.assertRaises(InputError):
            D.parse("\n".join(f"n{i}" for i in range(D.MAX_NODES + 1)))
        with self.assertRaises(InputError):
            D.parse("\n".join("a -> b" for _ in range(D.MAX_EDGES + 1)))

    def test_hash_inside_label_is_not_a_comment(self):
        g = D.parse("a[第#1步] -> b  # 注释\n样式 a #123ABC  # 注释")
        self.assertEqual(g["nodes"]["a"]["label"], "第#1步")
        self.assertEqual(g["nodes"]["a"]["color"][1], "#123ABC")
        self.assertEqual(sorted(g["nodes"]), ["a", "b"])

    def test_control_characters_removed(self):
        g = D.parse("a[坏\x07字\x1b]")
        self.assertEqual(g["nodes"]["a"]["label"], "坏字")


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class LayoutTests(unittest.TestCase):
    def check(self, L, name=""):
        W, H = L["width"], L["height"]
        self.assertTrue(math.isfinite(W) and math.isfinite(H) and W > 0 and H > 0, name)
        ns = L["nodes"]
        for i, a in enumerate(ns):
            for v in (a["x"], a["y"], a["w"], a["h"]):
                self.assertTrue(math.isfinite(v), name)
            self.assertGreaterEqual(a["x"] - a["w"] / 2, -0.5, name)
            self.assertGreaterEqual(a["y"] - a["h"] / 2, -0.5, name)
            self.assertLessEqual(a["x"] + a["w"] / 2, W + 0.5, name)
            self.assertLessEqual(a["y"] + a["h"] / 2, H + 0.5, name)
            for b in ns[i + 1:]:
                self.assertFalse(overlaps(a, b), f"{name}: {a['id']} 和 {b['id']} 重叠")
        for e in L["edges"]:
            vals = numbers(e["path"])
            self.assertTrue(vals and all(math.isfinite(v) for v in vals), name)
            xs, ys = vals[0::2], vals[1::2]
            self.assertTrue(min(xs) >= -0.5 and max(xs) <= W + 0.5 and min(ys) >= -0.5 and max(ys) <= H + 0.5,
                            f"{name}: 箭头超出画布")
            self.assertTrue(math.isfinite(e["lx"]) and math.isfinite(e["ly"]))
        for g in L["groups"]:
            self.assertTrue(g["x"] >= -0.5 and g["y"] >= -0.5 and g["x"] + g["w"] <= W + 0.5 and g["y"] + g["h"] <= H + 0.5, name)
        return L

    def test_every_template_lays_out_cleanly(self):
        keys = set()
        for t, field in [(t, f) for t in D.TEMPLATES for f in ("text", "text_en")]:
            keys.add(t["key"])
            self.assertNotEqual(t["text_en"], t["text"], t["key"])
            L = self.check(D.diagram_api({"text": t[field]}), t["key"] + field)
            self.assertEqual(L["warnings"], [], t["key"])
            # 分组框之间不重叠，也不盖住别组的节点
            for i, a in enumerate(L["groups"]):
                for b in L["groups"][i + 1:]:
                    self.assertFalse(a["x"] < b["x"] + b["w"] and b["x"] < a["x"] + a["w"]
                                     and a["y"] < b["y"] + b["h"] and b["y"] < a["y"] + a["h"], t["key"])
        self.assertTrue({"roadmap", "spc_flow", "simulation", "process", "explain", "blank"} <= keys)

    def test_flow_ranks_follow_arrows(self):
        for direction in ("上下", "左右"):
            L = self.check(D.diagram_api({"text": f"方向 {direction}\na -> b -> c\na -> c\nc --> a"}))
            pos = {n["id"]: n for n in L["nodes"]}
            key = "y" if direction == "上下" else "x"
            self.assertLess(pos["a"][key], pos["b"][key])
            self.assertLess(pos["b"][key], pos["c"][key])

    def test_roadmap_columns_in_group_order(self):
        text = "方向 左右\n布局 路线图\n分组 一\na\nb\n结束\n分组 二\nc\n结束\n分组 三\nd\ne\nf\n结束\nf -> a\na -> c -> d"
        L = self.check(D.diagram_api({"text": text}))
        pos = {n["id"]: n for n in L["nodes"]}
        self.assertLess(pos["a"]["x"], pos["c"]["x"])
        self.assertLess(pos["c"]["x"], pos["d"]["x"])
        self.assertAlmostEqual(pos["a"]["x"], pos["b"]["x"])
        self.assertLess(pos["d"]["y"], pos["e"]["y"])
        heights = {round(g["h"], 1) for g in L["groups"]}
        self.assertEqual(len(heights), 1, "路线图各分组框一样高")
        L2 = self.check(D.diagram_api({"text": text.replace("左右", "上下")}))
        pos2 = {n["id"]: n for n in L2["nodes"]}
        self.assertLess(pos2["a"]["y"], pos2["c"]["y"])

    def test_self_loop_cycle_and_isolated_nodes(self):
        self.check(D.diagram_api({"text": "a -> a\nb\nc -> d -> c"}))

    def test_large_random_graph(self):
        import random
        rnd = random.Random(7)
        lines = [f"n{i}[节点 {i}]" for i in range(60)]
        lines += [f"n{rnd.randrange(60)} -> n{rnd.randrange(60)}" for _ in range(120)]
        L = self.check(D.diagram_api({"text": "\n".join(lines)}))
        self.assertEqual(len(L["nodes"]), 60)

    def test_wrapping(self):
        lines = D._wrap("第一阶段：剔除异常点，估计均值与协方差")
        self.assertEqual("".join(lines), "第一阶段：剔除异常点，估计均值与协方差")
        self.assertTrue(all(not ln.startswith(("，", "。", "、")) for ln in lines))
        en = D._wrap("Phase I: remove outliers and estimate the mean")
        self.assertEqual(" ".join(en), "Phase I: remove outliers and estimate the mean")
        self.assertGreater(len(en), 1)
        self.assertEqual(D._wrap("短"), ["短"])
        self.assertLessEqual(len(D._wrap("字" * 500)), 8)


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class DiagramServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = make_server(0)
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def req(self, method, path, body=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        conn.request(method, path, body=json.dumps(body).encode() if body is not None else None,
                     headers={"Host": f"127.0.0.1:{self.port}", "Content-Type": "application/json"})
        r = conn.getresponse()
        raw = r.read()
        conn.close()
        return r.status, raw

    def test_routes(self):
        st, raw = self.req("POST", "/api/diagram", {"text": "a[开始] -> b[结束]"})
        self.assertEqual(st, 200)
        self.assertEqual(len(json.loads(raw)["nodes"]), 2)
        st, raw = self.req("POST", "/api/diagram", {"text": "a -> "})
        self.assertEqual(st, 400)
        self.assertIn("第 1 行", json.loads(raw)["error"])
        st, raw = self.req("GET", "/api/diagram/templates")
        self.assertEqual(st, 200)
        self.assertGreaterEqual(len(json.loads(raw)["templates"]), 6)
        st, raw = self.req("GET", "/")
        page = raw.decode("utf-8")
        self.assertIn('id="tab-diagram"', page)
        self.assertIn("/static/diagram.js", page)
        st, raw = self.req("GET", "/static/diagram.js")
        self.assertEqual(st, 200)


if __name__ == "__main__":
    unittest.main()
