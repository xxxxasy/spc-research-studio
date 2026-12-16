"""方法设计页的流程图 / 技术路线图：生成、排版、draw.io 与 PowerPoint 导出（文件结构和连接线几何）的测试。"""
import base64
import http.client
import io
import json
import math
import os
import re
import shutil
import subprocess
import threading
import unittest
import xml.etree.ElementTree as ET
import zipfile

try:
    import numpy  # noqa: F401  （控制台其他模块需要）
    HAVE_NUMPY = True
except ImportError:
    HAVE_NUMPY = False

if HAVE_NUMPY:
    from spc_lab.studio import roadmap as R
    from spc_lab.studio.api import InputError
    from spc_lab.studio.server import make_server

STATIC = os.path.join(os.path.dirname(__file__), "..", "spc_lab", "studio", "static")
NS = {"a": "http://schemas.openxmlformats.org/drawingml/2006/main",
      "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
      "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
      "ct": "http://schemas.openxmlformats.org/package/2006/content-types",
      "rel": "http://schemas.openxmlformats.org/package/2006/relationships"}

STRUCT = {
    "method": {"name": "自适应 EWMA", "description": "对小幅均值偏移更敏感的加权统计量",
               "formula_tex": ["z_t = \\lambda x_t + (1-\\lambda) z_{t-1}", "S_t = |z_t| / \\sqrt{\\lambda/(2-\\lambda)}"],
               "params": [{"name": "lam", "default": 0.1}, {"name": "k", "default": 0.5}], "direction": "two_sided", "dim": 1},
    "sim": {"model": "ar1", "phi": 0.5, "noise": "t", "ftype": "mean_shift", "fault_name": "均值偏移 x+δ", "tau": 100,
            "deltas": [0.25, 0.5, 1, 2], "target": 370, "charts": ["EWMA", "CUSUM"]},
}


def read(name):
    with open(os.path.join(STATIC, name), encoding="utf-8") as f:
        return f.read()


def boxes_overlap(a, b, gap=0.0):
    return (a["x"] < b["x"] + b["w"] + gap and b["x"] < a["x"] + a["w"] + gap and
            a["y"] < b["y"] + b["h"] + gap and b["y"] < a["y"] + a["h"] + gap)


def connector_ends(xfrm):
    """按 DrawingML 的规则（先翻转、再绕中心顺时针旋转）算出连接线两端的坐标。"""
    off, ext = xfrm.find("a:off", NS), xfrm.find("a:ext", NS)
    x, y, cx, cy = int(off.get("x")), int(off.get("y")), int(ext.get("cx")), int(ext.get("cy"))
    fh, fv = xfrm.get("flipH") == "1", xfrm.get("flipV") == "1"
    rot = int(xfrm.get("rot", "0")) / 60000.0
    start = (cx if fh else 0, cy if fv else 0)
    end = (0 if fh else cx, 0 if fv else cy)
    mx, my = cx / 2, cy / 2
    th = math.radians(rot)

    def tf(p):
        dx, dy = p[0] - mx, p[1] - my
        return (x + mx + dx * math.cos(th) - dy * math.sin(th), y + my + dx * math.sin(th) + dy * math.cos(th))
    return tf(start), tf(end)


def side_point(sp, idx, prst):
    off, ext = sp.find(".//a:xfrm/a:off", NS), sp.find(".//a:xfrm/a:ext", NS)
    x, y, w, h = int(off.get("x")), int(off.get("y")), int(ext.get("cx")), int(ext.get("cy"))
    sides = {0: "top", 1: "left", 2: "bottom", 3: "right"} if prst != "ellipse" else {0: "top", 2: "left", 4: "bottom", 6: "right"}
    s = sides[idx]
    return {"top": (x + w / 2, y), "bottom": (x + w / 2, y + h), "left": (x, y + h / 2), "right": (x + w, y + h / 2)}[s]


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class GenerateTests(unittest.TestCase):
    def test_all_templates_lay_out_cleanly(self):
        for tpl in R.TEMPLATES:
            st = R.generate_api({"structure": STRUCT, "template": tpl})["state"]
            self.assertEqual(st["template"], tpl)
            nodes, lanes = st["nodes"], st["lanes"]
            self.assertGreaterEqual(len(nodes), 10)
            self.assertEqual([ln["label"] for ln in lanes], ["数据中心", "方法设计", "仿真实验", "案例应用"])
            ids = {n["id"] for n in nodes}
            for e in st["edges"]:
                self.assertIn(e["src"], ids)
                self.assertIn(e["dst"], ids)
            for i, a in enumerate(nodes):          # 节点互不重叠，并且都在自己的泳道框里、都在画布内
                for b in nodes[i + 1:]:
                    self.assertFalse(boxes_overlap(a, b, 4), (tpl, a["id"], b["id"]))
                lane = next(ln for ln in lanes if ln["id"] == a["lane"])
                self.assertTrue(lane["x"] <= a["x"] and a["x"] + a["w"] <= lane["x"] + lane["w"] + 0.2, (tpl, a["id"]))
                self.assertTrue(lane["y"] <= a["y"] and a["y"] + a["h"] <= lane["y"] + lane["h"] + 0.2, (tpl, a["id"]))
                self.assertLessEqual(a["x"] + a["w"], st["width"])
                self.assertLessEqual(a["y"] + a["h"], st["height"])
            for i, a in enumerate(lanes):
                for b in lanes[i + 1:]:
                    self.assertFalse(boxes_overlap(a, b), (tpl, a["id"], b["id"]))
            # 方法结构里的内容都画进去了
            text = "\n".join(n["text"] for n in nodes)
            for s in ("自适应 EWMA", "lam = 0.1", "ARL₀ = 370", "均值偏移", "EWMA，CUSUM", "|Sₜ| > h", "zₜ = λxₜ", "AR(1) φ = 0.5"):
                self.assertIn(s, text, (tpl, s))

    def test_lane_flow_edges(self):
        st = R.generate_api({"structure": STRUCT, "template": "lanes"})["state"]
        pairs = {(e["src"], e["dst"]) for e in st["edges"]}
        self.assertIn(("d_phase1", "m_stat"), pairs)          # 泳道之间接上
        self.assertIn(("s_calib", "s_fault"), pairs)          # 并列的两步各自连上
        self.assertIn(("s_calib", "s_compare"), pairs)
        self.assertIn(("s_compare", "s_eval"), pairs)
        self.assertIn(("a_explain", "a_end"), pairs)

    def test_empty_structure_and_english(self):
        st = R.generate_api({"structure": {}, "template": "lr", "lang": "en"})["state"]
        self.assertEqual(st["lanes"][0]["label"], "Data center")
        self.assertTrue(any(n["text"].startswith("Statistic\nMy statistic") for n in st["nodes"]))
        st = R.generate_api({"structure": None, "template": "vertical"})["state"]
        self.assertTrue(st["nodes"])
        with self.assertRaises(InputError):
            R.generate_api({"structure": STRUCT, "template": "spiral"})

    def test_causal_dataset(self):
        st = R.generate_api({"structure": {"causal": {"text": "x1 = e1\nx2 = 0.8*x1 + e2\nx3 = 0.5*x2 + e3"}}, "template": "lanes"})["state"]
        texts = {n["id"]: n["text"] for n in st["nodes"]}
        self.assertIn("3 个变量、2 条因果边", texts["d_src"])
        self.assertIn("x1→x2", texts["d_causal"])

    def test_tex_to_text(self):
        self.assertEqual(R.tex_to_text("z_t = \\lambda x_t + (1-\\lambda) z_{t-1}"), "zₜ = λxₜ + (1−λ) zₜ₋₁")
        self.assertEqual(R.tex_to_text("\\frac{a}{b+1}"), "a/(b+1)")
        self.assertEqual(R.tex_to_text("T^2 = (x-\\mu)^\\top \\Sigma^{-1}(x-\\mu)"), "T² = (x−μ)ᵀ Σ⁻¹(x−μ)")
        for bad in ("\\", "x^", "_{", "\\frac{", "{{{"):
            R.tex_to_text(bad)          # 不完整的写法不出错

    def test_wrap_keeps_punctuation_off_line_start(self):
        lines = R.wrap_text("模拟过程：AR(1) φ = 0.5，t 分布噪声，p = 1", 134, 11.5)
        self.assertTrue(all(not ln.startswith(("，", "。", "、")) for ln in lines), lines)


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class LayoutTests(unittest.TestCase):
    def test_relayout_keeps_edits_and_switches_template(self):
        st = R.generate_api({"structure": STRUCT, "template": "lanes"})["state"]
        # 用户改了文字和颜色、拖动了节点、加了一个箭头
        st["nodes"][0]["text"] = "我的数据\n来自产线"
        st["nodes"][0]["color"] = "red"
        last = st["nodes"][-1]
        first = st["nodes"][0]
        first["x"] = last["x"] + 400               # 拖到数据泳道的最右边
        st["edges"].append({"id": "mine", "src": "a_end", "dst": "d_src", "label": "反馈", "dashed": True})
        out = R.layout_api({"state": st})["state"]
        n0 = next(n for n in out["nodes"] if n["id"] == "d_src")
        self.assertEqual(n0["text"], "我的数据\n来自产线")
        self.assertEqual(n0["fill"], R.DS.node_colors(out["theme"], "red")[0])
        self.assertEqual(n0["lane"], "data")
        self.assertGreater(n0["x"], next(n for n in out["nodes"] if n["id"] == "d_phase1")["x"])   # 顺序跟着拖动变
        self.assertTrue(any(e["id"] == "mine" and e["dashed"] and e["label"] == "反馈" for e in out["edges"]))
        for tpl in ("vertical", "lr"):
            o2 = R.layout_api({"state": out, "template": tpl})["state"]
            self.assertEqual(o2["template"], tpl)
            self.assertEqual(len(o2["nodes"]), len(out["nodes"]))
            for i, a in enumerate(o2["nodes"]):
                for b in o2["nodes"][i + 1:]:
                    self.assertFalse(boxes_overlap(a, b, 4), (tpl, a["id"], b["id"]))

    def test_clean_state_rejects_and_limits(self):
        with self.assertRaises(InputError):
            R.clean_state("nope")
        with self.assertRaises(InputError):
            R.clean_state({"nodes": [{"id": f"n{i}", "text": "x"} for i in range(R.MAX_NODES + 1)]})
        st = R.clean_state({"template": "lanes", "nodes": [{"id": "a", "text": "<b>&", "fill": "javascript:x", "shape": "star"},
                                                           {"id": "a", "text": "dup"}, {"id": "b c", "text": "bad id"}],
                            "edges": [{"src": "a", "dst": "zz"}, {"src": "a", "dst": "a"}, {"src": "a", "dst": "n3"}]})
        self.assertEqual([n["id"] for n in st["nodes"]], ["a", "n3"])
        self.assertEqual(st["nodes"][0]["shape"], "round")
        self.assertTrue(st["nodes"][0]["fill"].startswith("#"))
        self.assertEqual(len(st["edges"]), 1)

    def test_routes_choose_sensible_sides(self):
        a = {"x": 0, "y": 0, "w": 100, "h": 40}
        self.assertEqual(R.route(a, {"x": 200, "y": 0, "w": 100, "h": 40}, "TB")["src_side"], "right")
        self.assertEqual(R.route(a, {"x": 0, "y": 100, "w": 100, "h": 40}, "LR")["src_side"], "bottom")
        r = R.route(a, {"x": -300, "y": 200, "w": 100, "h": 40}, "TB")      # 换泳道：从下面出去
        self.assertEqual((r["src_side"], r["dst_side"]), ("bottom", "top"))
        self.assertEqual(len(r["points"]), 4)
        r = R.route(a, {"x": 300, "y": 200, "w": 100, "h": 40}, "LR")
        self.assertEqual((r["src_side"], r["dst_side"]), ("right", "left"))


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class DrawioTests(unittest.TestCase):
    def test_drawio_xml_is_editable_graph(self):
        for tpl in R.TEMPLATES:
            st = R.generate_api({"structure": STRUCT, "template": tpl})["state"]
            st["edges"][0]["label"] = "是 & <否>"
            xml = R.to_drawio(st)
            root = ET.fromstring(xml.encode("utf-8"))
            self.assertEqual(root.tag, "mxfile")
            model = root.find("diagram/mxGraphModel")
            self.assertIsNotNone(model, "须是未压缩的 mxGraphModel")
            cells = model.findall("root/mxCell")
            ids = {c.get("id") for c in cells}
            self.assertIn("0", ids)
            self.assertIn("1", ids)
            vertices = [c for c in cells if c.get("vertex") == "1" and c.get("id", "").startswith("n_")]
            edges = [c for c in cells if c.get("edge") == "1"]
            lanes = [c for c in cells if c.get("id", "").startswith("lane_")]
            self.assertEqual(len(vertices), len(st["nodes"]))
            self.assertEqual(len(edges), len(st["edges"]))
            self.assertEqual(len(lanes), 4)
            self.assertTrue(all("swimlane" in c.get("style") for c in lanes))
            for c in cells:                         # 每个 parent 都存在
                if c.get("parent"):
                    self.assertIn(c.get("parent"), ids)
            for e in edges:
                self.assertIn(e.get("source"), ids)
                self.assertIn(e.get("target"), ids)
                self.assertIn("endArrow=block", e.get("style"))
                self.assertIsNotNone(e.find("mxGeometry"))
            self.assertEqual(edges[0].get("value"), "是 &amp; &lt;否&gt;")     # html 标签已转义
            labels = " ".join(c.get("value") or "" for c in vertices)
            self.assertIn("统计量构造", labels)
            # 节点放在泳道里时坐标是相对泳道的
            inside = [c for c in vertices if c.get("parent", "").startswith("lane_")]
            self.assertEqual(len(inside), len(vertices), tpl)
            geo = inside[0].find("mxGeometry")
            self.assertLess(float(geo.get("x")), next(ln for ln in st["lanes"])["w"])


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class PptxTests(unittest.TestCase):
    def _open(self, st):
        data = R.to_pptx(st)
        return zipfile.ZipFile(io.BytesIO(data))

    def test_package_parts_and_content_types(self):
        st = R.generate_api({"structure": STRUCT, "template": "lanes"})["state"]
        z = self._open(st)
        names = set(z.namelist())
        required = {"[Content_Types].xml", "_rels/.rels", "ppt/presentation.xml", "ppt/_rels/presentation.xml.rels",
                    "ppt/slides/slide1.xml", "ppt/slides/_rels/slide1.xml.rels", "ppt/slideLayouts/slideLayout1.xml",
                    "ppt/slideLayouts/_rels/slideLayout1.xml.rels", "ppt/slideMasters/slideMaster1.xml",
                    "ppt/slideMasters/_rels/slideMaster1.xml.rels", "ppt/theme/theme1.xml"}
        self.assertTrue(required <= names, required - names)
        self.assertEqual(z.namelist()[0], "[Content_Types].xml")
        parsed = {n: ET.fromstring(z.read(n)) for n in names}          # 每个 XML 部件都能解析
        ct = parsed["[Content_Types].xml"]
        overrides = {o.get("PartName") for o in ct.findall("ct:Override", NS)}
        defaults = {d.get("Extension") for d in ct.findall("ct:Default", NS)}
        self.assertIn("rels", defaults)
        for n in names:
            if not n.endswith(".rels") and n != "[Content_Types].xml":
                self.assertIn("/" + n, overrides, n)
        for o in overrides:
            self.assertIn(o.lstrip("/"), names, o)
        # 每个关系的目标部件都在包里
        for n in names:
            if not n.endswith(".rels"):
                continue
            base = os.path.dirname(os.path.dirname(n))
            for rel in parsed[n].findall("rel:Relationship", NS):
                target = os.path.normpath(os.path.join(base, rel.get("Target"))).replace("\\", "/")
                self.assertIn(target, names, (n, rel.get("Target")))
        pres = parsed["ppt/presentation.xml"]
        sz = pres.find("p:sldSz", NS)
        self.assertEqual((int(sz.get("cx")), int(sz.get("cy"))), (12192000, 6858000))     # 16:9

    def test_native_shapes_connectors_and_text(self):
        for tpl in R.TEMPLATES:
            st = R.generate_api({"structure": STRUCT, "template": tpl})["state"]
            st["edges"][1]["label"] = "否"
            st["edges"][2]["dashed"] = True
            st["nodes"][0]["shape"] = "circle"           # 椭圆的连接点编号不同
            z = self._open(st)
            slide = ET.fromstring(z.read("ppt/slides/slide1.xml"))
            tree = slide.find("p:cSld/p:spTree", NS)
            sps = tree.findall("p:sp", NS)
            cxns = tree.findall("p:cxnSp", NS)
            self.assertEqual(len(cxns), len(st["edges"]))
            by_id = {sp.find("p:nvSpPr/p:cNvPr", NS).get("id"): sp for sp in sps}
            all_ids = [e.get("id") for e in tree.iter() if e.tag.endswith("}cNvPr")]
            self.assertEqual(len(all_ids), len(set(all_ids)), "形状编号须唯一")
            node_sps = [sp for sp in sps if sp.find("p:nvSpPr/p:cNvPr", NS).get("name").startswith("节点")]
            self.assertEqual(len(node_sps), len(st["nodes"]))
            prsts = {sp.find("p:spPr/a:prstGeom", NS).get("prst") for sp in node_sps}
            self.assertTrue({"flowChartMagneticDisk", "flowChartDecision", "roundRect", "flowChartTerminator", "ellipse"} <= prsts, prsts)
            # 文字是可编辑的文字（不是图片），中文设了东亚字体
            texts = "".join(t.text or "" for t in slide.iter("{%s}t" % NS["a"]))
            self.assertIn("统计量构造", texts)
            self.assertIn("否", texts)
            eas = {e.get("typeface") for e in slide.iter("{%s}ea" % NS["a"])}
            self.assertEqual(eas, {"微软雅黑"})
            self.assertFalse(list(slide.iter("{%s}pic" % NS["p"])))
            self.assertTrue(any(c.find("p:spPr/a:ln/a:prstDash", NS) is not None for c in cxns))
            for c in cxns:
                st_c = c.find("p:nvCxnSpPr/p:cNvCxnSpPr/a:stCxn", NS)
                en_c = c.find("p:nvCxnSpPr/p:cNvCxnSpPr/a:endCxn", NS)
                self.assertIn(st_c.get("id"), by_id)
                self.assertIn(en_c.get("id"), by_id)
                self.assertIsNotNone(c.find("p:spPr/a:ln/a:tailEnd", NS))
                # 连接线的两端正好落在所连形状对应边的中点（验证翻转和旋转算对了）
                (sx, sy), (ex, ey) = connector_ends(c.find("p:spPr/a:xfrm", NS))
                sa, sb = by_id[st_c.get("id")], by_id[en_c.get("id")]
                pa = side_point(sa, int(st_c.get("idx")), sa.find("p:spPr/a:prstGeom", NS).get("prst"))
                pb = side_point(sb, int(en_c.get("idx")), sb.find("p:spPr/a:prstGeom", NS).get("prst"))
                self.assertLess(abs(sx - pa[0]) + abs(sy - pa[1]), 4000, (tpl, c.find("p:nvCxnSpPr/p:cNvPr", NS).get("name")))
                self.assertLess(abs(ex - pb[0]) + abs(ey - pb[1]), 4000, (tpl, c.find("p:nvCxnSpPr/p:cNvPr", NS).get("name")))
            # 全部画在幻灯片里面
            for x in tree.iter("{%s}off" % NS["a"]):
                self.assertGreaterEqual(int(x.get("x")), 0)
                self.assertGreaterEqual(int(x.get("y")), 0)

    def test_connector_geometry_all_directions(self):
        nodes = [{"id": "c", "text": "中", "x": 300, "y": 300, "w": 100, "h": 40}]
        k = 0
        for dx, dy in ((300, 200), (-300, 200), (300, -200), (-300, -200), (300, 0), (0, 200), (-300, 0), (0, -200)):
            k += 1
            nodes.append({"id": f"o{k}", "text": f"点{k}", "x": 300 + dx, "y": 300 + dy, "w": 100, "h": 40})
        edges = [{"id": f"e{i}", "src": "c", "dst": f"o{i}"} for i in range(1, k + 1)]
        edges += [{"id": f"r{i}", "src": f"o{i}", "dst": "c"} for i in range(1, k + 1)]
        for tpl in ("lanes", "lr"):
            st = {"template": tpl, "nodes": nodes, "edges": edges, "lanes": []}
            slide = ET.fromstring(R.pptx_parts(st)["ppt/slides/slide1.xml"])
            tree = slide.find("p:cSld/p:spTree", NS)
            by_id = {sp.find("p:nvSpPr/p:cNvPr", NS).get("id"): sp for sp in tree.findall("p:sp", NS)}
            for c in tree.findall("p:cxnSp", NS):
                (sx, sy), (ex, ey) = connector_ends(c.find("p:spPr/a:xfrm", NS))
                st_c = c.find("p:nvCxnSpPr/p:cNvCxnSpPr/a:stCxn", NS)
                en_c = c.find("p:nvCxnSpPr/p:cNvCxnSpPr/a:endCxn", NS)
                pa = side_point(by_id[st_c.get("id")], int(st_c.get("idx")), "rect")
                pb = side_point(by_id[en_c.get("id")], int(en_c.get("idx")), "rect")
                self.assertLess(abs(sx - pa[0]) + abs(sy - pa[1]), 4000)
                self.assertLess(abs(ex - pb[0]) + abs(ey - pb[1]), 4000)


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class RoadmapServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = make_server(0)
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def post(self, path, body):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        conn.request("POST", path, body=json.dumps(body).encode(),
                     headers={"Host": f"127.0.0.1:{self.port}", "Content-Type": "application/json"})
        r = conn.getresponse()
        raw = r.read()
        conn.close()
        return r.status, json.loads(raw)

    def test_routes(self):
        st, r = self.post("/api/roadmap/generate", {"structure": STRUCT, "template": "lanes"})
        self.assertEqual(st, 200, r)
        state = r["state"]
        st, r = self.post("/api/roadmap/layout", {"state": state, "template": "lr"})
        self.assertEqual(st, 200, r)
        self.assertEqual(r["state"]["template"], "lr")
        for fmt, magic in (("drawio", b"<?xml"), ("pptx", b"PK")):
            st, r = self.post("/api/roadmap/export", {"state": state, "format": fmt})
            self.assertEqual(st, 200, r)
            self.assertTrue(r["filename"].endswith("." + fmt))
            self.assertTrue(base64.b64decode(r["base64"]).startswith(magic))
        st, r = self.post("/api/roadmap/export", {"state": state, "format": "exe"})
        self.assertEqual(st, 400)
        st, r = self.post("/api/roadmap/export", {"state": {"nodes": []}, "format": "pptx"})
        self.assertEqual(st, 400)


@unittest.skipUnless(HAVE_NUMPY and shutil.which("node"), "需要 numpy 和 node")
class RoadmapJsTests(unittest.TestCase):
    def test_js_matches_python_and_markup_is_xml(self):
        samples = ["模拟过程：AR(1) φ = 0.5，t 分布噪声，p = 1", "Monte Carlo calibration of h to ARL₀ = 370", "第一阶段建模 → 第二阶段在线监控"]
        script = """
const M = require(process.argv[1]);
const S = JSON.parse(process.argv[2]), samples = JSON.parse(process.argv[3]);
const byId = {}, lanes = {}; S.nodes.forEach(n => { byId[n.id] = n; }); S.lanes.forEach(L => { lanes[L.id] = L; });
const routes = S.edges.map(e => M.rmRoute(byId[e.src], byId[e.dst], S.flow, lanes[byId[e.src].lane], lanes[byId[e.dst].lane]).points);
const wraps = samples.map(s => M.rmWrap(s, 134, 11.5));
const markup = M.rmMarkup(S, { sel: { kind: "node", id: S.nodes[0].id }, live: true });
const themed = M.rmApplyTheme(JSON.parse(JSON.stringify(S)), "warm");
console.log(JSON.stringify({ routes, wraps, markup, fills: themed.nodes.map(n => n.fill) }));
"""
        js = os.path.abspath(os.path.join(STATIC, "roadmap.js"))
        for tpl in R.TEMPLATES:
            st = R.generate_api({"structure": STRUCT, "template": tpl, "steps": True, "theme": "nature"})["state"]
            st["edges"][0]["label"] = "是 <&>"
            st["title"] = "图 1 <方法>"
            out = subprocess.run(["node", "-e", script, js, json.dumps(st), json.dumps(samples)], capture_output=True, text=True, timeout=60)
            self.assertEqual(out.returncode, 0, out.stderr)
            res = json.loads(out.stdout)
            by = {n["id"]: n for n in st["nodes"]}
            for e, pts in zip(st["edges"], res["routes"]):
                py = R.route_in(st, by[e["src"]], by[e["dst"]])["points"]
                self.assertEqual(len(py), len(pts), (tpl, e))
                for (a, b), (c, d) in zip(py, pts):
                    self.assertAlmostEqual(a, c, places=3)
                    self.assertAlmostEqual(b, d, places=3)
            for s, w in zip(samples, res["wraps"]):
                self.assertEqual(R.wrap_text(s, 134, 11.5), w)
            svg = ET.fromstring(f'<svg xmlns="http://www.w3.org/2000/svg">{res["markup"]}</svg>')
            self.assertEqual(len(svg.findall(".//{http://www.w3.org/2000/svg}g[@data-node]")), len(st["nodes"]))
            self.assertIn("是 &lt;&amp;&gt;", res["markup"])
            self.assertIn("图 1 &lt;方法&gt;", res["markup"])
            self.assertIn(R.DS.theme("nature")["accent"], res["markup"])
            self.assertNotIn('"transparent"', res["markup"])          # 有的 SVG 转换器把 transparent 画成黑色
            py_fills = [n["fill"] for n in R.clean_state(dict(st, theme="warm"))["nodes"]]
            self.assertEqual(py_fills, res["fills"], tpl)

    def test_page_wiring(self):
        html = read("index.html")
        self.assertIn('<script src="/static/roadmap.js"></script>', html)
        self.assertLess(html.index("/static/method.js"), html.index("/static/roadmap.js"))
        js = read("roadmap.js")
        for name in ("getRoadmapState", "setRoadmapState"):
            self.assertIn(name, js)
        i18n = read("i18n.js")
        for zh in re.findall(r'rmT\("([^"]+)"\)', js):
            self.assertIn(f'"{zh}"', i18n, zh)
        self.assertFalse(re.search(r"\bfetch\(\s*['\"]https?:", js))


if __name__ == "__main__":
    unittest.main()
