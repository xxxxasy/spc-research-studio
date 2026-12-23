"""神经网络结构图的论文风格画法（studio/nnarch_draw.py、static/nnarch_draw.js）的测试：三种画法的排版不重叠、
长网络换行、残差弧在块上方并汇入 ⊕、神经元画法的省略与 Dropout、draw.io / PowerPoint 与屏幕同色同形、
数学排版（不出现裸的 x_t）、JS 画图函数在 node 里能跑、页面接线。"""
import io
import json
import os
import re
import shutil
import subprocess
import unittest
import xml.etree.ElementTree as ET
import zipfile

from spc_lab.studio import nnarch as N
from spc_lab.studio import nnarch_api as A
from spc_lab.studio import nnarch_draw as D
from spc_lab.studio import nnarch_export as X

STATIC = os.path.join(os.path.dirname(__file__), "..", "spc_lab", "studio", "static")


def read(name):
    with open(os.path.join(STATIC, name), encoding="utf-8") as f:
        return f.read()


def long_arch(n=22):
    L = [{"id": "L1", "type": "conv1d", "filters": 16, "kernel": 5, "padding": "same"}, {"id": "L2", "type": "batchnorm"},
         {"id": "L3", "type": "activation", "fn": "gelu"}, {"id": "L4", "type": "dropout", "rate": 0.2},
         {"id": "L5", "type": "lstm", "units": 16, "return_sequences": True}, {"id": "L6", "type": "flatten"}]
    for i in range(7, n + 1):
        L.append({"id": f"L{i}", "type": "dense", "units": 32} if i % 2 else {"id": f"L{i}", "type": "activation", "fn": "relu"})
    return {"task": "autoencoder", "window": 16, "layers": L,
            "residuals": [{"from": "L3", "to": "L5"}, {"from": "L8", "to": "L20"}, {"from": "L10", "to": "L12"},
                          {"from": "input", "to": "L2"}]}


def all_layouts():
    for key in N.TEMPLATES:
        for st in D.STYLES:
            for lang in ("zh", "en"):
                yield f"{key}/{st}/{lang}", D.layout(N.infer(N.template_arch(key), 2, lang), lang, style=st)
    for st in D.STYLES:
        yield f"long/{st}", D.layout(N.infer(long_arch(), 3), "zh", style=st)


def label_boxes(lay):
    out = []
    for b in lay["blocks"]:
        for s, x, y, size, *_ in b["labels"]:
            w = D.tw(s, size)
            out.append((x - w / 2, y - size, x + w / 2, y + 2, s))
    for it in lay["legend"]:
        w = D.tw(it["label"], 10)
        out.append((it["x"], it["y"] - 10, it["x"] + 20 + w, it["y"] + 2, it["label"]))
    return out


def overlap(a, b, pad=0.5):
    return a[0] < b[2] - pad and b[0] < a[2] - pad and a[1] < b[3] - pad and b[1] < a[3] - pad


def visual_box(b):
    if b["geo"] == "slab":
        return (b["x"], b["y"] + b["oy"], b["x"] + b["w"] + b["ox"], b["y"] + b["h"])
    return (b["x"], b["y"], b["x"] + b["w"], b["y"] + b["h"])


class LayoutTests(unittest.TestCase):
    def test_no_overlap_and_inside(self):
        for name, lay in all_layouts():
            with self.subTest(name):
                boxes = label_boxes(lay)
                for i in range(len(boxes)):
                    for j in range(i + 1, len(boxes)):
                        self.assertFalse(overlap(boxes[i], boxes[j]), f"{boxes[i][4]} / {boxes[j][4]}")
                vis = [visual_box(b) for b in lay["blocks"]]
                for i in range(len(vis)):
                    for j in range(i + 1, len(vis)):
                        self.assertFalse(overlap(vis[i], vis[j]), (lay["blocks"][i]["id"], lay["blocks"][j]["id"]))
                    for lb in boxes:   # 块和文字也不重叠
                        self.assertFalse(overlap(vis[i], lb), (lay["blocks"][i]["id"], lb[4]))
                for x0, y0, x1, y1, _ in boxes + [v + ("",) for v in vis]:
                    self.assertGreaterEqual(x0, 0)
                    self.assertGreaterEqual(y0, 0)
                    self.assertLessEqual(x1, lay["width"] + 0.5)
                    self.assertLessEqual(y1, lay["height"] + 0.5)

    def test_long_model_wraps(self):
        for st in D.STYLES:
            lay = D.layout(N.infer(long_arch(), 3), "zh", style=st)
            self.assertGreaterEqual(lay["rows"], 2, st)
            self.assertLessEqual(lay["width"], D.W_MAX + 2 * D.M + 80, st)
            self.assertTrue(any(e["kind"] == "row" for e in lay["edges"]), st)
            # 行之间大致一样长（最后一行不会只剩一两块）
            counts = [sum(1 for b in lay["blocks"] if b["row"] == r) for r in range(lay["rows"])]
            self.assertGreaterEqual(min(counts), 3, (st, counts))

    def test_residual_arcs(self):
        for name, lay in all_layouts():
            with self.subTest(name):
                adds = {a["to"]: a for a in lay["adds"]}
                res = [e for e in lay["edges"] if e["kind"] == "res"]
                rows = {}
                for b in lay["blocks"]:
                    top = visual_box(b)[1]
                    rows[b["row"]] = min(rows.get(b["row"], 1e9), top)
                for a in lay["adds"]:
                    rows[a["row"]] = min(rows[a["row"]], a["cy"] - a["r"])
                for e in res:
                    ad = adds[e["dst"]]
                    self.assertAlmostEqual(e["points"][-1][0], ad["cx"], places=1)     # 落在 ⊕ 顶上
                    self.assertAlmostEqual(e["points"][-1][1], ad["cy"] - ad["r"], places=1)
                    for x, y in e["points"][1:-1]:                                  # 中间的拐点都在某一行内容的上方
                        self.assertTrue(any(y < top for top in rows.values()), (e["src"], e["dst"], y))
                    self.assertTrue(e["d"].startswith("M") and "Q" in e["d"])        # 圆角

    def test_cross_row_residual(self):
        lay = D.layout(N.infer(long_arch(), 3), "zh", style="flat")
        b = {x["id"]: x for x in lay["blocks"]}
        e = next(e for e in lay["edges"] if e["kind"] == "res" and e["src"] == "L8")
        if b["L8"]["row"] != b["L20"]["row"]:
            self.assertEqual(len(e["points"]), 6)
            self.assertGreater(e["points"][2][0], max(x["x"] + x["w"] for x in lay["blocks"]))

    def test_break_rows(self):
        self.assertEqual(D.break_rows([100] * 4, 10, 1000, []), [[0, 1, 2, 3]])
        rows = D.break_rows([100] * 10, 10, 600, [])
        self.assertEqual([len(r) for r in rows], [5, 5])
        rows = D.break_rows([100] * 10, 10, 800, [(3, 6)])     # 不在 3–6 之间换行（宁可两行不一样长）
        self.assertTrue(all(not (r[-1] >= 3 and r[-1] < 6) for r in rows[:-1]), rows)

    def test_nodes_style(self):
        lay = D.layout(N.infer(long_arch(), 3), "zh", style="nodes")
        for b in lay["blocks"]:
            if b["geo"] != "column":
                continue
            self.assertLessEqual(len(b["neurons"]) + (1 if b["dots"] else 0), 8)
        big = next(b for b in lay["blocks"] if b["id"] == "L6")     # 摊平 256 个：画 6 个加省略号
        self.assertIsNotNone(big["dots"])
        self.assertIn("256", big["labels"][1][0])
        drop = next(b for b in lay["blocks"] if b["type"] == "dropout")
        dropped = [(x, y) for x, y, d in drop["neurons"] if d]
        self.assertTrue(dropped)
        for x, y in dropped:   # 被丢掉的单元没有连线
            self.assertFalse(any((abs(l[0] - x) < 8 and l[1] == y) or (abs(l[2] - x) < 8 and l[3] == y) for l in lay["links"]))
        self.assertTrue(lay["links"])
        self.assertTrue(any(b.get("loop") for b in lay["blocks"]))     # LSTM 的循环

    def test_palette_and_legend(self):
        lay = D.layout(N.infer(long_arch(), 3), "en", style="blocks3d")
        for b in lay["blocks"]:
            self.assertEqual((b["fill"], b["stroke"]), D.PALETTE[b["type"]])
        types = [it["type"] for it in lay["legend"]]
        for t in ("input", "dense", "conv1d", "lstm", "batchnorm", "dropout", "activation", "head", "stat", "add"):
            self.assertIn(t, types)
        self.assertEqual(types, [t for t in D.LEGEND_ORDER if t in types])

    def test_no_sentences_inside(self):
        """图里只有名字、维数和图例；说明放在 caption（HTML）里；数学都写成 $...$。"""
        for name, lay in all_layouts():
            with self.subTest(name):
                self.assertEqual(lay["title"], "")
                for b in lay["blocks"]:
                    for s, *_ in b["labels"]:
                        self.assertLessEqual(len(D.plain(s)), 24, s)
                        self.assertNotRegex(D.plain(s) if "$" in s else s, r"[A-Za-z]_[A-Za-z0-9]")
                self.assertIn("$T_t$", lay["caption"])

    def test_math_helpers(self):
        self.assertEqual(D.plain("$T_t>h$ 报警"), "Tt>h 报警")
        self.assertEqual(D.unicode_text("$T_t$"), "Tₜ")
        self.assertEqual(D.math_html("$T_t>h$"), "<i>T</i><sub><i>t</i></sub>&gt;<i>h</i>")
        self.assertEqual(D.math_html("$p=0.1$"), "<i>p</i>=0.1")


class ExportStyleTests(unittest.TestCase):
    def setUp(self):
        self.info = N.infer(N.template_arch("res_ae"), 2)

    def test_drawio_matches_style(self):
        for st, needle in (("blocks3d", "shape=cube"), ("nodes", "ellipse;html=1"), ("flat", "rounded=1;arcSize=14")):
            lay = X.layout(self.info, "zh", style=st)
            xml = X.to_drawio(lay)
            root = ET.fromstring(xml)
            styles = " ".join(c.get("style") or "" for c in root.iter("mxCell"))
            self.assertIn(needle, styles, st)
            self.assertIn("orEllipse", styles)                   # ⊕
            self.assertIn(D.PALETTE["dense"][0], styles)          # 和屏幕同一套颜色
            self.assertIn(D.PALETTE["dense"][1], styles)
            values = " ".join(c.get("value") or "" for c in root.iter("mxCell"))
            self.assertIn("<sub><i>t</i></sub>", values)          # T_t 排成真正的下标
            self.assertNotIn("$", values)

    def test_pptx_matches_style(self):
        for st, prst in (("blocks3d", 'prst="cube"'), ("nodes", 'prst="ellipse"'), ("flat", 'prst="roundRect"')):
            data = X.to_pptx(X.layout(self.info, "en", style=st))
            z = zipfile.ZipFile(io.BytesIO(data))
            for name in z.namelist():
                if name.endswith(".xml") or name.endswith(".rels"):
                    ET.fromstring(z.read(name))
            slide = z.read("ppt/slides/slide1.xml").decode("utf-8")
            self.assertIn(prst, slide, st)
            self.assertIn("flowChartOr", slide)
            self.assertIn("Tₜ", slide)
            self.assertNotIn("$", slide)

    def test_api_style(self):
        arch = N.template_arch("cnn_lstm")
        for st in D.STYLES:
            v = A.validate_api({"arch": arch, "p": 2, "style": st})
            self.assertEqual(v["layout"]["style"], st)
            self.assertEqual(A.export_api({"arch": arch, "p": 2, "style": st, "format": "layout"})["layout"]["style"], st)
        self.assertEqual(A.validate_api({"arch": arch, "p": 2, "style": "bogus"})["layout"]["style"], "blocks3d")


@unittest.skipUnless(shutil.which("node"), "需要 node")
class JsDrawTests(unittest.TestCase):
    def run_node(self, lay, live):
        script = ("globalThis.MathText = require(process.argv[1]); const D = require(process.argv[2]);"
                  "const L = JSON.parse(require('fs').readFileSync(0, 'utf8'));"
                  f"process.stdout.write(D.markup(L, {{live: {str(live).lower()}, sel: 'L2', resIndex: (a, b) => 0, uid: 't'}}));")
        r = subprocess.run(["node", "-e", script, os.path.join(STATIC, "mathtext.js"), os.path.join(STATIC, "nnarch_draw.js")],
                           input=json.dumps(lay), capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def test_markup_all_styles(self):
        info = N.infer(N.template_arch("res_ae"), 2)
        for st in D.STYLES:
            lay = D.layout(info, "zh", style=st)
            out = self.run_node(lay, live=False)
            root = ET.fromstring(f'<svg xmlns="http://www.w3.org/2000/svg">{out}</svg>')
            tags = [e.tag.split("}")[1] for e in root.iter()]
            self.assertIn("marker", tags)
            if st == "blocks3d":
                self.assertGreaterEqual(tags.count("polygon"), 2 * len(lay["blocks"]) - 2)
            if st == "nodes":
                self.assertGreater(tags.count("circle"), 40)
            self.assertNotIn("<title>", out)                     # 导出版本里没有提示文字
            self.assertNotIn('class="nn-blk" data-id="L2" style', out)
            texts = " ".join("".join(t.itertext()) for t in root.iter("{http://www.w3.org/2000/svg}text"))
            self.assertNotRegex(texts, r"[A-Za-z]_[A-Za-z0-9]")    # 没有裸的 T_t
            self.assertIn('data-mt="$T_t$"', out)                  # 交给 MathText 排上下标
            live = self.run_node(lay, live=True)
            self.assertIn('data-id="L2" style="cursor:pointer"', live)
            self.assertIn("fill-opacity=\"0.07\"", live)           # 选中的层有框
            self.assertIn('class="nn-res" data-res="0"', live)


class WiringStyleTests(unittest.TestCase):
    def test_page(self):
        html = read("index.html")
        i_mt, i_draw, i_nn = (html.index(f'src="/static/{f}"') for f in ("mathtext.js", "nnarch_draw.js", "nnarch.js"))
        self.assertLess(i_mt, i_draw)
        self.assertLess(i_draw, i_nn)
        js = read("nnarch.js")
        for frag in ("NNDraw.markup", "NNDraw.typeset", "FigStyle.exportMenu", 'class: "figure nn-fig"', "style: NN.style",
                     "MathText.render(cap", "nnSetStyle", "nnResIndex"):
            self.assertIn(frag, js)
        self.assertNotIn("nnMarkup", js)
        draw = read("nnarch_draw.js")
        self.assertIn("module.exports", draw)
        self.assertIn("MathText", draw)

    def test_english(self):
        i18n = read("i18n.js")
        for s in ("立体块", "神经元", "扁平块", "网络结构图", "结构图的画法"):
            self.assertIn(json.dumps(s, ensure_ascii=False) + ":", i18n)


if __name__ == "__main__":
    unittest.main()
