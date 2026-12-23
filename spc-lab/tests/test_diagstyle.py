"""论文图样式（diagstyle）：主题数据、两种绘图（绘图页、方法设计页的技术路线图）和导出文件里的颜色、图标、图例。"""
import base64
import io
import json
import math
import os
import re
import shutil
import subprocess
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from unittest import mock

try:
    import numpy  # noqa: F401  （控制台其他模块需要）
    HAVE_NUMPY = True
except ImportError:
    HAVE_NUMPY = False

from spc_lab.studio import diagstyle as DS

if HAVE_NUMPY:
    from spc_lab.studio import diagram as D
    from spc_lab.studio import projectx as X
    from spc_lab.studio import report
    from spc_lab.studio import roadmap as R
    from spc_lab.studio.api import InputError

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "spc_lab" / "studio" / "static"
HEX = re.compile(r"^#[0-9A-F]{6}$", re.I)
HAVE_NODE = bool(shutil.which("node"))
STRUCT = {
    "method": {"name": "自适应 EWMA", "description": "对小幅均值偏移更敏感的加权统计量",
               "formula_tex": ["z_t = \\lambda x_t + (1-\\lambda) z_{t-1}"],
               "params": [{"name": "lam", "default": 0.1}], "direction": "two_sided", "dim": 1},
    "sim": {"model": "ar1", "phi": 0.5, "noise": "t", "ftype": "mean_shift", "fault_name": "均值偏移 x+δ", "tau": 100,
            "deltas": [0.5, 1], "target": 370, "charts": ["EWMA", "CUSUM"]},
}


def node_eval(js_file, expr, *args):
    script = f"const m = require({json.dumps(str(js_file))}); const a = process.argv.slice(1).map(x => JSON.parse(x));" \
             f"process.stdout.write(JSON.stringify({expr}));"
    out = subprocess.run(["node", "-e", script] + [json.dumps(x) for x in args], capture_output=True, text=True, timeout=60)
    if out.returncode:
        raise AssertionError(out.stderr)
    return json.loads(out.stdout)


def box(n):
    return (n["x"] - n["w"] / 2, n["y"] - n["h"] / 2, n["x"] + n["w"] / 2, n["y"] + n["h"] / 2)


def overlap(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


class ThemeDataTests(unittest.TestCase):
    def test_js_block_and_embedded_copy_agree(self):
        js = DS._from_js()
        self.assertIsNotNone(js, "diagstyle.js 里的主题 JSON 读不出来")
        self.assertEqual(DS.SOURCE, "static/diagstyle.js")
        self.assertEqual(json.loads(DS._EMBEDDED), js, "两份主题数据不一致：运行 python -m spc_lab.studio.diagstyle 重新生成")

    def test_falls_back_to_embedded_copy(self):
        with mock.patch.object(DS, "_from_js", return_value=None):
            data, src = DS._load()
        self.assertEqual(src, "embedded")
        self.assertEqual(data["default"], DS.DEFAULT)
        self.assertIsNone(DS._from_js(Path("/nonexistent/diagstyle.js")))

    def test_themes_are_complete(self):
        self.assertIn(DS.DEFAULT, DS.THEMES)
        self.assertGreaterEqual(len(DS.THEMES), 4)
        accents = set()
        for tid, th in DS.THEMES.items():
            for k in ("accent", "accent_soft", "ink", "body", "muted", "edge"):
                self.assertRegex(th[k], HEX, (tid, k))
            for k in DS.COLOR_KEYS:
                for part in ("node", "lane"):
                    self.assertEqual(len(th[part][k]), 2, (tid, part, k))
                    for c in th[part][k]:
                        self.assertRegex(c, HEX, (tid, part, k))
            self.assertEqual(th["node"]["accent"][1], th["accent"])
            accents.add(th["accent"])
            self.assertEqual(DS.find_theme(th["name"]), tid)
            self.assertEqual(DS.find_theme(th["name_en"]), tid)
        self.assertEqual(len(accents), len(DS.THEMES), "每个主题有自己的强调色")
        self.assertIsNone(DS.find_theme("没有这个主题"))
        self.assertEqual(DS.theme_id("没有这个主题"), DS.DEFAULT)

    def test_icons_parse_to_paths(self):
        self.assertGreaterEqual(len(DS.ICONS), 12)
        for name in DS.ICONS:
            cmds = DS.path_commands(DS.ICONS[name])
            self.assertTrue(cmds, name)
            self.assertIn("<a:custGeom>", DS.icon_custgeom(name))
            uri = DS.icon_data_uri(name, "#3A6BB5", "#EAF1FB")
            self.assertTrue(uri.startswith("data:image/svg+xml,"), name)
            svg = base64.b64decode(uri.split(",", 1)[1]).decode("utf-8")
            ET.fromstring(svg)


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class RoadmapExportThemeTests(unittest.TestCase):
    def state(self, tpl, theme, steps=True):
        return R.generate_api({"structure": STRUCT, "template": tpl, "theme": theme, "steps": steps})["state"]

    def test_templates_and_themes_lay_out_without_overlaps(self):
        for tpl in R.TEMPLATES:
            for theme in DS.THEMES:
                st = self.state(tpl, theme)
                self.assertEqual(st["theme"], theme)
                nodes = st["nodes"]
                for i, a in enumerate(nodes):
                    ba = (a["x"], a["y"], a["x"] + a["w"], a["y"] + a["h"])
                    self.assertGreaterEqual(ba[0], 0)
                    self.assertLessEqual(ba[2], st["width"] + 0.5)
                    self.assertLessEqual(ba[3], st["height"] + 0.5)
                    for b in nodes[i + 1:]:
                        self.assertFalse(overlap(ba, (b["x"], b["y"], b["x"] + b["w"], b["y"] + b["h"])), (tpl, a["id"], b["id"]))
                lanes = st["lanes"]
                for i, a in enumerate(lanes):
                    for b in lanes[i + 1:]:
                        self.assertFalse(overlap((a["x"], a["y"], a["x"] + a["w"], a["y"] + a["h"]),
                                                 (b["x"], b["y"], b["x"] + b["w"], b["y"] + b["h"])), (tpl, theme))
                for item, x, cy in R.legend_layout(st):   # 图例在画布内、在所有节点下面
                    self.assertLessEqual(cy + DS.METRICS["legend_h"] / 2, st["height"] + 0.5)
                    self.assertGreater(cy, max(n["y"] + n["h"] for n in nodes))

    def test_theme_switch_recolors_nodes_and_lanes(self):
        st = self.state("lanes", "academic")
        out = R.clean_state(dict(st, theme="warm"))
        warm = DS.THEMES["warm"]
        for n in out["nodes"]:
            if n.get("color") in DS.COLOR_KEYS:
                self.assertEqual((n["fill"], n["stroke"]), tuple(warm["node"][n["color"]]))
        accent = [n for n in out["nodes"] if n.get("color") == "accent"]
        self.assertTrue(accent, "生成的图里本文统计量用强调色")
        custom = R.clean_state({"template": "lanes", "theme": "nature", "nodes": [
            {"id": "a", "text": "自定义", "fill": "#123456", "stroke": "#654321"}], "edges": [], "lanes": []})
        self.assertEqual(custom["nodes"][0]["fill"], "#123456")      # 不是主题颜色的自定义颜色保留

    def test_drawio_carries_theme_icons_badges_and_legend(self):
        for theme, th in DS.THEMES.items():
            st = self.state("framework", theme)
            st["subtitle"] = "副标题"
            xml = R.to_drawio(R.clean_state(st))
            root = ET.fromstring(xml)
            cells = root.findall(".//mxCell")
            styles = " ".join(c.get("style") or "" for c in cells)
            self.assertIn(th["accent"].upper(), styles.upper(), theme)
            ids = {c.get("id") for c in cells}
            self.assertTrue(any(i.startswith("icon_") for i in ids), "节点图标")
            self.assertTrue(any(i.startswith("step_") for i in ids), "步骤编号")
            self.assertTrue(any(i.startswith("legend_") for i in ids), "图例")
            self.assertIn("image=data:image/svg+xml,", styles)
            self.assertIn("absoluteArcSize=1", styles)
            values = " ".join(c.get("value") or "" for c in cells)
            self.assertIn("副标题", values)
            edges = [c for c in cells if c.get("edge") == "1"]
            self.assertEqual(len(edges), len(st["edges"]))
            self.assertTrue(any(c.find("mxGeometry/Array") is not None for c in edges), "折线箭头带拐点")

    def test_pptx_carries_theme_colors_and_native_icons(self):
        NS = {"a": "http://schemas.openxmlformats.org/drawingml/2006/main",
              "p": "http://schemas.openxmlformats.org/presentationml/2006/main"}
        for theme, th in DS.THEMES.items():
            st = R.clean_state(self.state("lanes", theme))
            z = zipfile.ZipFile(io.BytesIO(R.to_pptx(st)))
            slide = z.read("ppt/slides/slide1.xml").decode("utf-8")
            self.assertIn(th["accent"][1:].upper(), slide.upper(), theme)
            self.assertIn(th["node"]["accent"][0][1:].upper(), slide.upper(), theme)
            self.assertIn("<a:custGeom>", slide)
            self.assertIn('prst="roundRect"', slide)
            self.assertNotIn("<p:pic>", slide)
            root = ET.fromstring(slide)
            names = [e.get("name") for e in root.iter("{%s}cNvPr" % NS["p"])]
            self.assertTrue(any(n.startswith("图标") for n in names))
            self.assertEqual(sum(1 for n in names if n.startswith("节点")), len(st["nodes"]))
            self.assertIn(th["accent"][1:].upper(), z.read("ppt/theme/theme1.xml").decode("utf-8").upper())

    def test_project_zip_contains_roadmap(self):
        st = self.state("lr", "nature")
        proj = {"format": report.PROJECT_FORMAT, "version": 1, "datasets": [], "hooks": {"roadmap": st}}
        r = X.zip_api({"project": proj, "figures": [], "lang": "zh"})
        z = zipfile.ZipFile(io.BytesIO(base64.b64decode(r["base64"])))
        saved = json.loads(z.read("code/roadmap.json"))
        self.assertEqual(saved["theme"], "nature")
        self.assertEqual(len(saved["nodes"]), len(st["nodes"]))
        ET.fromstring(z.read("code/roadmap.drawio"))
        self.assertIn("roadmap.drawio", z.read("README.md").decode("utf-8"))
        self.assertEqual(r["errors"], [])
        empty = X.zip_api({"project": dict(proj, hooks={"roadmap": {"nodes": []}}), "figures": []})
        self.assertNotIn("code/roadmap.json", zipfile.ZipFile(io.BytesIO(base64.b64decode(empty["base64"]))).namelist())


@unittest.skipUnless(HAVE_NUMPY, "需要 numpy")
class DiagramStyleTests(unittest.TestCase):
    def check(self, L, name):
        W, H = L["width"], L["height"]
        ns = L["nodes"]
        for i, a in enumerate(ns):
            ba = box(a)
            self.assertTrue(ba[0] >= -0.5 and ba[1] >= L["title_h"] + L["margin"] - 0.5 and ba[2] <= W + 0.5 and ba[3] <= H + 0.5, name)
            for b in ns[i + 1:]:
                self.assertFalse(overlap(ba, box(b)), f"{name}: {a['id']} {b['id']}")
        for i, a in enumerate(L["groups"]):
            ga = (a["x"], a["y"], a["x"] + a["w"], a["y"] + a["h"])
            self.assertTrue(ga[0] >= -0.5 and ga[2] <= W + 0.5 and ga[3] <= H + 0.5, name)
            for b in L["groups"][i + 1:]:
                self.assertFalse(overlap(ga, (b["x"], b["y"], b["x"] + b["w"], b["y"] + b["h"])), name)
            for n in ns:            # 别组的节点不在这个框里
                if n["group"] is not None and L["groups"].index(a) != n["group"] and len(L["groups"]) == len({m["group"] for m in ns if m["group"] is not None}):
                    self.assertFalse(overlap(ga, box(n)), f"{name}: {n['id']}")
        if L["legend"]:
            self.assertLessEqual(L["legend_y"] + DS.METRICS["legend_h"], H + 0.5)
            self.assertGreaterEqual(L["legend_y"], max(box(n)[3] for n in ns))
            self.assertLessEqual(DS.legend_size(L["legend"])[0] + 2 * L["margin"], W + 0.5)

    def test_every_template_in_every_theme_lays_out_cleanly(self):
        keys = [t["key"] for t in D.TEMPLATES]
        for need in ("method_overview", "roadmap", "framework", "comparison", "pipeline"):
            self.assertIn(need, keys)
        self.assertEqual(keys[0], "roadmap")
        self.assertEqual(keys[-1], "blank")
        for t in D.TEMPLATES:
            for field in ("text", "text_en"):
                for theme in DS.THEMES:
                    L = D.diagram_api({"text": f"theme {theme}\n" + t[field]})
                    self.assertEqual(L["warnings"], [], (t["key"], field))
                    self.assertEqual(L["theme"], theme)
                    self.check(L, f"{t['key']} {field} {theme}")

    def test_new_templates_use_accent_icons_and_legend(self):
        for key in ("method_overview", "framework", "comparison", "pipeline"):
            t = next(x for x in D.TEMPLATES if x["key"] == key)
            self.assertNotEqual(t["text"], t["text_en"])
            for field in ("text", "text_en"):
                L = D.diagram_api({"text": t[field]})
                self.assertTrue(L["subtitle"], key)
                self.assertTrue(any(n["color"] == "accent" for n in L["nodes"]), key)
                self.assertTrue(any(n["icon"] for n in L["nodes"]), key)
                self.assertTrue(L["legend"], key)
                self.assertTrue(all(g["num"] for g in L["groups"]), key)

    def test_old_syntax_still_parses_and_lays_out(self):
        old = """标题: 旧图
方向 左右
布局 路线图
分组 一
  a[甲\\n乙] --> b(丙)
结束
分组 二
  c{判断？}
结束
b ==> c : 是
c -->|否| a
样式 a 红
样式 c #123ABC
"""
        g = D.parse(old)
        self.assertEqual(g["nodes"]["a"]["color"], D.COLORS["红"])
        self.assertEqual(g["theme"], DS.DEFAULT)
        L = D.layout(g)
        n = {x["id"]: x for x in L["nodes"]}
        self.assertEqual((n["a"]["fill"], n["a"]["stroke"]), tuple(DS.THEMES[DS.DEFAULT]["node"]["red"]))
        self.assertEqual(n["c"]["stroke"], "#123ABC")
        self.assertIsNone(n["c"]["color"])
        self.assertEqual(n["a"]["head"], 1)            # 两段文字：第一段当标题
        self.assertEqual([gr["num"] for gr in L["groups"]], [1, 2])
        # 旧版的“主题: 文字”简写节点、带箭头的行仍按节点处理
        g2 = D.parse("主题: 研究主题\n主题 -> 图标\n图例 -> 编号")
        self.assertEqual(g2["nodes"]["主题"]["label"], "研究主题")
        self.assertEqual(len(g2["edges"]), 2)
        self.assertEqual(g2["theme"], DS.DEFAULT)

    def test_new_syntax(self):
        g = D.parse("""主题 Nature 灰绿
副标题: 一行说明
分组 本文
  a[模块]
结束
b([结果])
a ==> b
样式 a 强调
样式 本文 青
图标 a 统计量
图标 b check
图例 强调: 本文方法
图例 虚线: 反馈
编号 开
""")
        self.assertEqual(g["theme"], "nature")
        self.assertEqual(g["subtitle"], "一行说明")
        self.assertEqual(g["nodes"]["a"]["icon"], "sigma")
        self.assertEqual(g["nodes"]["b"]["icon"], "check")
        self.assertEqual(g["groups"][0]["key"], "teal")
        self.assertEqual([x["kind"] for x in g["legend"]], ["node", "dashed"])
        L = D.layout(g)
        th = DS.THEMES["nature"]
        a = next(n for n in L["nodes"] if n["id"] == "a")
        self.assertEqual((a["fill"], a["stroke"]), tuple(th["node"]["accent"]))
        self.assertEqual(L["groups"][0]["head"], th["lane"]["teal"][1])
        self.assertEqual(L["groups"][0]["num"], 1)
        self.assertEqual(L["legend"][0]["fill"], th["node"]["accent"][0])
        self.assertGreater(a["w"], D.diagram_api({"text": "a[模块]"})["nodes"][0]["w"])   # 图标占了位置
        self.assertEqual(D.parse("编号 关\n分组 x\na\n结束\n分组 y\nb\n结束\n布局 路线图")["numbers"], False)
        for bad, msg in (("主题 不存在的主题", "不认识的主题"), ("a\n图标 a 不存在", "不认识的图标"),
                         ("a\n图例 黄: 文字", "图例的写法"), ("a\n图标 z 数据", "不存在")):
            with self.assertRaises(InputError) as cm:
                D.parse(bad)
            self.assertIn(msg, str(cm.exception))


@unittest.skipUnless(HAVE_NUMPY and HAVE_NODE, "需要 numpy 和 node")
class JsStyleTests(unittest.TestCase):
    def test_js_helpers_match_python(self):
        js = STATIC / "diagstyle.js"
        res = node_eval(js, "{colors: m.themeIds().map(t => [t, ['blue','accent','white','nope'].map(k => m.nodeColors(t, k)), m.laneColors(t, 'teal')]),"
                            " mix: m.mix('#3A6BB5', '#FFFFFF', 0.86), tw: m.textWidth('统计量 EWMA λ', 12.5),"
                            " leg: m.legendSize(m.legendItems([{kind:'node',key:'accent',label:'本文方法'},{kind:'dashed',label:'反馈'}], 'warm')),"
                            " th: m.titleHeight('标题', '')}")
        for tid, nodes, lane in res["colors"]:
            self.assertEqual([tuple(c) for c in nodes], [DS.node_colors(tid, k) for k in ("blue", "accent", "white", "nope")])
            self.assertEqual(tuple(lane), DS.lane_colors(tid, "teal"))
        self.assertEqual(res["mix"], DS.mix("#3A6BB5", "#FFFFFF", 0.86))
        self.assertAlmostEqual(res["tw"], DS.text_width("统计量 EWMA λ", 12.5), places=6)
        items = DS.legend_items([{"kind": "node", "key": "accent", "label": "本文方法"}, {"kind": "dashed", "label": "反馈"}], "warm")
        self.assertAlmostEqual(res["leg"]["w"], DS.legend_size(items)[0], places=6)
        self.assertEqual(res["th"], DS.title_height("标题", ""))

    def test_diagram_markup_is_xml_with_theme(self):
        t = next(x for x in D.TEMPLATES if x["key"] == "method_overview")
        for theme in DS.THEMES:
            L = D.diagram_api({"text": f"主题 {theme}\n" + t["text"]})
            markup = node_eval(STATIC / "diagram.js", "m.diagramMarkup(a[0], {prefix: 'x1'})", L)
            svg = ET.fromstring(f'<svg xmlns="http://www.w3.org/2000/svg">{markup}</svg>')
            self.assertIsNotNone(svg)
            th = DS.THEMES[theme]
            self.assertIn(th["accent"], markup)
            self.assertIn('id="x1Arrow"', markup)
            self.assertIn("ds-icon", markup)
            self.assertIn("ds-badge", markup)
            self.assertIn(L["title"], markup)
            self.assertIn(L["legend"][0]["label"], markup)
            self.assertNotIn('"transparent"', markup)
        old = D.diagram_api({"text": "a[开始] -> b{判断} -> c[(库)]"})
        ET.fromstring('<svg xmlns="http://www.w3.org/2000/svg">' + node_eval(STATIC / "diagram.js", "m.diagramMarkup(a[0])", old) + "</svg>")

    def test_theme_line_rewrite(self):
        js = STATIC / "diagram.js"
        cases = [("标题: 甲\na -> b", "nature", "标题: 甲\n主题 nature\na -> b"),
                 ("主题 Nature 灰绿\na", "warm", "主题 warm\na"),
                 ("title: x\na -> b", "classic", "title: x\ntheme classic\na -> b"),
                 ("主题: 研究主题\na", "nature", "主题 nature\n主题: 研究主题\na"),
                 ("a -> b", DS.DEFAULT, "a -> b")]
        for text, tid, want in cases:
            got = node_eval(js, "m.diagSetTheme(a[0], a[1])", text, tid)
            self.assertEqual(got, want)
            if tid != DS.DEFAULT:
                self.assertEqual(D.parse(got)["theme"], tid)


class PageWiringTests(unittest.TestCase):
    def test_scripts_loaded_and_shipped(self):
        html = (STATIC / "index.html").read_text("utf-8")
        i = html.index('<script src="/static/diagstyle.js"></script>')
        self.assertLess(i, html.index('<script src="/static/roadmap.js"></script>'))
        self.assertLess(i, html.index('<script src="/static/diagram.js"></script>'))
        spec = (ROOT.parent / "desktop" / "pyinstaller.spec")
        if spec.exists():
            self.assertIn('"spc_lab" / "studio" / "static"', spec.read_text("utf-8"))

    def test_roadmap_state_saved_with_project_and_strings_translated(self):
        js = (STATIC / "roadmap.js").read_text("utf-8")
        self.assertIn("PROJECT_HOOKS.roadmap", js)
        self.assertIn("theme", js)
        i18n = (STATIC / "i18n.js").read_text("utf-8")
        dj = (STATIC / "diagram.js").read_text("utf-8")
        for zh in re.findall(r'tr\("([^"]+)"\)', dj):
            self.assertIn(f'"{zh}"', i18n, zh)
        for zh in re.findall(r'"([^"\n]*[一-鿿][^"\n]*)"', js):
            self.assertIn(f'"{zh}"', i18n, zh)

    def test_no_model_names(self):
        pat = re.compile(r"(claude-[0-9a-z]|gpt-[0-9]|opus|sonnet|haiku)", re.I)
        for f in (STATIC / "diagstyle.js", STATIC / "diagram.js", STATIC / "roadmap.js",
                  ROOT / "spc_lab" / "studio" / "diagstyle.py"):
            self.assertIsNone(pat.search(f.read_text("utf-8")), f.name)


if __name__ == "__main__":
    unittest.main()
