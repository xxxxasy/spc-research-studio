"""结构图示（structviz.js）第 4 轮：图里不放解释句子、数学用 MathText 排版、“编辑结构”能改真正生成的模型。

1. 静态检查：SVG 文字调用里没有长句子，旧的“各时刻相互独立：x_t …”不在图里，脚本和翻译表里没有 $...$ 之外的 x_t 式原文；
2. 服务器：编辑后的 AR / MA 系数、噪声标准差和相关系数真的用于生成数据（固定种子），非法编辑被拒绝，元信息可重现；
3. node + 假 DOM：载入 mathtext.js 后图里是真正的上下标（tspan），说明在图下；编辑面板改系数后发给服务器的参数带上 custom。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import numpy as np

from spc_lab.studio import library
from spc_lab.studio import structures as S
from spc_lab.studio.api import InputError
from spc_lab.studio.store import STORE

STATIC = Path(S.__file__).resolve().parent / "static"
SV = STATIC / "structviz.js"
HAVE_NODE = shutil.which("node") is not None
CJK = re.compile(r"[一-鿿]")


def gen(key, params=None, fault=None, n=20000, seed=11):
    s = S.BY_KEY[key]
    prm = S._params(s, params or {})
    names = S._names(s, prm)
    f = S._fault(s, fault, n, len(names) if s["viz"] == "corr" else 1, names)
    return S.generate(s, prm, n, seed, f)


def acf(x, k):
    x = np.asarray(x) - np.mean(x)
    return float(np.dot(x[:-k], x[k:]) / np.dot(x, x))


class StaticFigureText(unittest.TestCase):
    def setUp(self):
        self.src = SV.read_text(encoding="utf-8")

    def test_no_sentence_inside_svg_text(self):
        """每个 txt( / mtxt( 调用（SVG 文字）里的字符串字面量至多 8 个汉字：图里只放变量名、滞后、系数和短图例。"""
        bad = []
        for i, line in enumerate(self.src.splitlines(), 1):
            if not re.search(r"\bm?txt\(", line) or re.search(r"function m?txt\(", line):
                continue
            for lit in re.findall(r'"([^"\n]*)"|`([^`\n]*)`', line):
                s = lit[0] or lit[1]
                if len(CJK.findall(s)) > 8:
                    bad.append(f"{i}: {s}")
        self.assertEqual(bad, [], "SVG 里还有句子：\n" + "\n".join(bad))

    def test_old_messages_moved_out_of_figures(self):
        self.assertNotIn("各时刻相互独立：x_t", self.src)
        self.assertNotIn('"x_t = μ_t + ε_t"', self.src)
        self.assertNotIn("边：|ρ| ≥", self.src)
        self.assertNotIn("绿：故障前  橙：故障后", self.src)
        # 独立情形的说明在图下（cap），并用 $...$ 排版
        self.assertIn("各时刻相互独立：$x_t$ 只由当期噪声 $a_t$ 决定", self.src)
        self.assertIn("function cap(", self.src)
        self.assertIn("MathText", self.src)
        self.assertIn("M.svg(t, String(s))", self.src)

    def test_no_raw_subscripts_in_visible_strings(self):
        from tests.test_math_wording import RAW_RE, outside_math, visible_strings
        bad = []
        for name in ("structviz.js", "i18n.js"):
            src = (STATIC / name).read_text(encoding="utf-8")
            if name == "i18n.js":   # 只看本模块的翻译块
                a = src.index("// 预设数据结构、结构图示与故障可视化（structviz.js）")
                b = src.index("// 方法设计页：流程图与技术路线图（roadmap.js）")
                c = src.index("// 结构图示：图下说明、数学排版与“编辑结构”")
                src = src[a:b] + src[c:]
            for ln, s in visible_strings(src):
                if RAW_RE.search(outside_math(s)):
                    bad.append(f"{name}:{ln}: {s[:80]}")
        self.assertEqual(bad, [], "\n".join(bad))

    def test_catalog_text_is_math(self):
        from tests.test_math_wording import RAW_RE, outside_math
        cat = S.catalog_api()
        texts = []
        for s in cat["structures"]:
            texts += [s["desc_zh"], s["desc_en"]] + [p["label_zh"] for p in s["params"]] + [p["label_en"] for p in s["params"]]
        for f in cat["faults"].values():
            texts += [f["hint_zh"]] + [p["label_zh"] for p in f["params"]]
        bad = [t for t in texts if RAW_RE.search(outside_math(t))]
        self.assertEqual(bad, [])
        self.assertIn("$x_t-\\mu=\\phi(x_{t-1}-\\mu)+a_t$", S.BY_KEY["ar1"]["desc_zh"])
        self.assertEqual(S.BY_KEY["mvn_block"]["params"][2]["label_zh"], "组内相关 $\\rho_{\\mathrm{in}}$")
        self.assertEqual({s["key"]: s["editable"] for s in cat["structures"] if s["editable"]},
                         {k: "arma" for k in S.TS_EDITABLE} | {k: "corr" for k in S.CORR_EDITABLE})

    def test_i18n_has_new_strings(self):
        i18n = (STATIC / "i18n.js").read_text(encoding="utf-8")
        for s in ("编辑结构（改动直接用于生成的数据）", "恢复为预设结构", "+ 加一个 AR 滞后",
                  "各时刻相互独立：$x_t$ 只由当期噪声 $a_t$ 决定，不同时刻之间没有箭头。"):
            self.assertIn(f'"{s}"', i18n)
        self.assertNotIn('"各时刻相互独立：x_t 只由当期噪声 a_t 决定"', i18n)

    @unittest.skipUnless(HAVE_NODE, "需要 node")
    def test_node_check(self):
        for name in ("structviz.js", "i18n.js"):
            r = subprocess.run(["node", "--check", str(STATIC / name)], capture_output=True, text=True, timeout=30)
            self.assertEqual(r.returncode, 0, name + r.stderr)


class EditedStructureGeneration(unittest.TestCase):
    def test_ar1_edited_phi_gives_that_autocorrelation(self):
        for phi in (0.8, -0.4):
            x = gen("ar1", {"phi": 0.2, "custom": {"ar": [phi], "ma": [], "sigma_a": 1.0}})["columns"]["x"]
            self.assertAlmostEqual(acf(x, 1), phi, delta=0.03)
            self.assertAlmostEqual(float(x.std()), 1 / np.sqrt(1 - phi * phi), delta=0.05)

    def test_added_lags_ma_and_noise(self):
        cu = {"ar": [0.5, 0.3], "ma": [0.4], "sigma_a": 2.0, "sigma_e": 0.0}
        x = gen("iid_normal", {"mu": 5, "custom": cu}, n=40000)["columns"]["x"]
        g = S.arma_acov(cu["ar"], cu["ma"], 2.0, 3)
        self.assertAlmostEqual(float(x.mean()), 5, delta=0.25)
        self.assertAlmostEqual(float(x.std()), np.sqrt(g[0]), delta=0.12)
        for k in (1, 2, 3):
            self.assertAlmostEqual(acf(x, k), g[k] / g[0], delta=0.04)
        # 测量噪声：lag-1 自相关按 γ1 / (γ0 + σ_ε²) 缩小
        x = gen("ar1_noise", {"custom": {"ar": [0.8], "ma": [], "sigma_a": 0.6, "sigma_e": 1.0}})["columns"]["x"]
        g = S.arma_acov([0.8], [], 0.6, 1)
        self.assertAlmostEqual(acf(x, 1), g[1] / (g[0] + 1.0), delta=0.03)
        # 预设的等价写法：边际方差和自相关都不变
        prm = S._params(S.BY_KEY["arma11"], {"phi": 0.7, "theta": 0.3, "sigma": 2})
        m = S._ts_model("arma11", prm)
        g = S.arma_acov(m["ar"], m["ma"], m["sigma_a"], 1)
        self.assertAlmostEqual(np.sqrt(g[0]), 2.0, delta=1e-3)
        self.assertAlmostEqual(g[1] / g[0], S._acf_ts("arma11", prm)[1], delta=1e-3)

    def test_fixed_seed_reproducible_and_fault_scaled_by_marginal_sd(self):
        p = {"custom": {"ar": [0.6], "ma": [], "sigma_a": 1.0}}
        a = gen("ar1", p, {"type": "mean_shift", "delta": 2, "tau": 101}, n=400, seed=3)["columns"]["x"]
        b = gen("ar1", p, {"type": "mean_shift", "delta": 2, "tau": 101}, n=400, seed=3)["columns"]["x"]
        c = gen("ar1", p, None, n=400, seed=3)["columns"]["x"]
        np.testing.assert_array_equal(a, b)
        np.testing.assert_allclose(a[:100], c[:100])
        np.testing.assert_allclose(a[100:] - c[100:], 2 / np.sqrt(1 - 0.36))   # δ 按边际标准差计

    def test_ar_change_on_edited_model(self):
        p = {"custom": {"ar": [0.5, 0.2], "ma": [], "sigma_a": 1.0}}
        x = gen("ar1", p, {"type": "ar_change", "phi_new": 0.0, "tau": 20001}, n=40000)["columns"]["x"]
        self.assertAlmostEqual(float(x[:20000].std()), float(x[20000:].std()), delta=0.08)   # 边际方差保持
        self.assertAlmostEqual(acf(x[20000:], 1), 0.0, delta=0.04)                          # φ1 换成 0，φ2 = 0.2 → ρ1 = 0
        self.assertAlmostEqual(acf(x[20000:], 2), 0.2, delta=0.04)
        r = S.preview_api({"structure": "ar1", "params": p, "fault": {"type": "ar_change", "phi_new": 0.1, "tau": 100}})
        self.assertEqual(r["viz"]["ar"], [0.5, 0.2])
        self.assertEqual(r["viz"]["ar_after"], [0.1, 0.2])
        self.assertAlmostEqual(r["viz"]["acf_after"][1], 0.1 / 0.8, places=3)

    def test_correlation_edges(self):
        cu = {"edges": [[0, 3, 0.4], [1, 2, 0.0], [2, 1, -0.1]]}     # 同一对写两次：后写的算数
        g = gen("mvn_toeplitz", {"p": 4, "rho": 0.5, "custom": cu}, n=30000)
        X = np.column_stack([g["columns"][v] for v in g["names"]])
        C = np.corrcoef(X.T)
        self.assertAlmostEqual(C[0, 3], 0.4, delta=0.03)          # 新加的边
        self.assertAlmostEqual(C[1, 2], -0.1, delta=0.03)         # 改过的边
        self.assertAlmostEqual(C[0, 1], 0.5, delta=0.03)          # 没改的保持预设
        prm = S._params(S.BY_KEY["mvn_toeplitz"], {"p": 4, "custom": cu})
        self.assertEqual(prm["custom"]["edges"], [[0, 3, 0.4], [1, 2, -0.1]])
        v = S.viz_spec(S.BY_KEY["mvn_toeplitz"], prm, None)
        self.assertEqual(v["edited"], [[0, 3], [1, 2]])
        self.assertEqual(v["preset_values"], [0.125, 0.5])
        self.assertAlmostEqual(v["matrix"][0][3], 0.4)
        self.assertIn("$\\rho_{1,4} = 0.4$", v["custom_desc"])

    def test_invalid_edits_rejected_in_plain_chinese(self):
        bad = [
            ("ar1", {"custom": {"ar": [1.05]}}, "不平稳"),
            ("ar1", {"custom": {"ar": [0.6, 0.5]}}, "不平稳"),
            ("ar1", {"custom": {"ar": [0.5], "sigma_a": 0}}, "须是正数"),
            ("ar1", {"custom": {"ar": [0.1] * 11}}, "最多 10 个滞后"),
            ("arma11", {"custom": {"ar": ["a"]}}, "系数"),
            ("mvn_cs", {"p": 3, "rho": 0.5, "custom": {"edges": [[0, 1, 0.95], [1, 2, 0.95], [0, 2, -0.9]]}}, "不正定"),
            ("mvn_cs", {"p": 3, "custom": {"edges": [[0, 1, 1.0]]}}, "−1 和 1 之间"),
            ("mvn_cs", {"p": 3, "custom": {"edges": [[0, 5, 0.3]]}}, "1–3 之间"),
            ("mvn_cs", {"p": 3, "custom": {"edges": [[1, 1, 0.3]]}}, "固定为 1"),
            ("poisson", {"custom": {"ar": [0.5]}}, "不能在这里编辑"),
            ("te_like", {"custom": {"edges": []}}, "不能在这里编辑"),
        ]
        for key, params, word in bad:
            with self.assertRaises(InputError, msg=(key, params)) as cm:
                S.preview_api({"structure": key, "params": params, "n": 100})
            self.assertIn(word, str(cm.exception), (key, params))
        with self.assertRaises(InputError):   # 故障后的模型也要平稳
            S.preview_api({"structure": "ar1", "params": {"custom": {"ar": [0.5, 0.45]}},
                           "fault": {"type": "ar_change", "phi_new": 0.9, "tau": 50}, "n": 100})

    def test_simulate_records_edit_and_regenerates(self):
        req = {"structure": "arma11", "n": 500, "seed": 21, "params": {"mu": 1.0, "custom": {"ar": [0.6, -0.2], "ma": [0.3], "sigma_a": 1.5}},
               "fault": {"type": "drift", "delta": 1, "tau": 300}}
        r = S.simulate_api(req)
        ds = STORE.get(r["dataset"]["id"])
        m = ds.meta
        self.assertTrue(m["structure_edited"])
        self.assertEqual(m["params"]["custom"], {"kind": "arma", "ar": [0.6, -0.2], "ma": [0.3], "sigma_a": 1.5, "sigma_e": 0.0})
        self.assertEqual(m["request"]["params"]["custom"]["ar"], [0.6, -0.2])
        self.assertIn("φ = (0.6, -0.2)", m["custom_structure"])
        self.assertNotIn("$", m["custom_structure"])          # 元信息里是纯文本
        self.assertIn("已编辑", ds.name)
        json.dumps(m, allow_nan=False)
        r2 = library._regenerate({"meta": m, "name": "again"})
        np.testing.assert_array_equal(ds.numeric("x"), STORE.get(r2["dataset"]["id"]).numeric("x"))
        v = S.dataset_view_api({"dataset": ds.id})
        self.assertEqual(v["viz"]["ar"], [0.6, -0.2])
        self.assertTrue(v["viz"]["edited"])


@unittest.skipUnless(HAVE_NODE, "需要 node")
class EditorNode(unittest.TestCase):
    def test_figures_and_editor_in_fake_dom(self):
        from tests.test_panels import FAKE_DOM
        cat = S.catalog_api()
        prev = {k: S.preview_api({"structure": k, "fault": S.BY_KEY[k]["default_fault"], "n": 200, "seed": 1})
                for k in ("iid_normal", "ar1", "mvn_cs", "poisson")}
        iid_meas = S.preview_api({"structure": "iid_normal", "fault": {"type": "meas_error", "delta": 1, "tau": 100}, "n": 200, "seed": 1})
        ar2 = S.preview_api({"structure": "ar1", "params": {"custom": {"ar": [0.5, 0.3], "ma": [0.4], "sigma_a": 1}},
                             "fault": {"type": "ar_change", "phi_new": 0.1, "tau": 100}, "n": 200})
        data = {"catalog": cat, "previews": prev, "iid_meas": iid_meas["viz"], "ar2": ar2["viz"]}
        tmp = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
        json.dump(data, tmp, ensure_ascii=False)
        tmp.close()
        scenario = r"""
const D = JSON.parse(fs.readFileSync(process.env.SV_JSON, "utf8"));
global.LANG = "zh";
vm.runInThisContext(fs.readFileSync(dir + "/mathtext.js", "utf8"), { filename: "mathtext.js" });
const sent = [];
global.fetch = (url, opt) => {
  const body = opt && opt.body ? JSON.parse(opt.body) : {};
  sent.push({ url, body });
  let res = null;
  if (url === "/api/structures/catalog") res = D.catalog;
  else if (url === "/api/structures/preview") res = D.previews[body.structure];
  if (!res) return Promise.resolve({ ok: false, status: 500, json: () => Promise.resolve({ error: "离线测试 " + url }) });
  return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(JSON.parse(JSON.stringify(res))) });
};
const box = el("div", { id: "structBox" }); document.body.append(box);
vm.runInThisContext(fs.readFileSync(dir + "/structviz.js", "utf8"), { filename: "structviz.js" });
const wait = (ms) => new Promise(r => setTimeout(r, ms));
const texts = (node) => node.querySelectorAll("text").map(t => t.textContent);
const cjk = (s) => (s.match(/[一-鿿]/g) || []).length;
(async () => { try {
  await wait(60);
  const out = {};
  // 1. 测量误差故障下的独立正态：图里没有句子，节点下标是 tspan，说明在图下
  const f = SV.vizFigure(D.iid_meas, "结构图示");
  const svgs = f.querySelectorAll("svg");
  out.maxCjkInSvg = Math.max(...svgs.flatMap(s => texts(s).map(cjk)));
  out.tspans = svgs[0].querySelectorAll("tspan").length;
  out.lagTexts = texts(svgs[0]);
  out.circles = svgs[0].querySelectorAll("circle").length;
  out.lagLines = svgs[0].querySelectorAll("line").length;
  out.caption = (f.querySelector(".sv-cap") || {}).innerHTML || "";
  // 2. 多滞后 + MA + 故障后系数
  const g = SV.vizFigure(D.ar2, "结构图示");
  out.ar2Texts = texts(g.querySelectorAll("svg")[0]);
  out.ar2Paths = g.querySelectorAll("svg")[0].querySelectorAll("path").length;
  out.stat = [SV.arStationary([0.5, 0.3]), SV.arStationary([0.6, 0.5]), SV.arStationary([1.2]), SV.arStationary([])];
  // 3. 数据页：AR(1) 的编辑面板
  const card = (k) => box.querySelectorAll(".sv-card").find(c => c.getAttribute("data-skey") === k);
  card("ar1").click(); await wait(400);
  const ed = $("svEdit");
  out.edExists = !!ed;
  out.edInputs0 = ed.querySelectorAll("input").length;
  ed.querySelector("[data-add=ar]").click(); await wait(10);
  const in2 = $("sv_ed_ar1"); in2.value = "0.25"; in2.dispatchEvent(new Event("change", { bubbles: true })); await wait(400);
  let req = sent.filter(s => s.url === "/api/structures/preview").pop().body;
  out.customAfterEdit = req.params.custom;
  out.phiDisabled = !!$("sv_p_phi").disabled;
  // 不平稳：给出说明，不发预览
  const n0 = sent.length;
  const in1 = $("sv_ed_ar0"); in1.value = "0.9"; in1.dispatchEvent(new Event("change", { bubbles: true })); await wait(400);
  out.unstableMsg = ed.querySelector(".msg").innerHTML || ed.querySelector(".msg").textContent;
  out.sentAfterUnstable = sent.length - n0;
  // 恢复为预设
  ed.querySelectorAll("button").find(b => b.textContent === "恢复为预设结构").click(); await wait(400);
  req = sent.filter(s => s.url === "/api/structures/preview").pop().body;
  out.customAfterReset = req.params.custom === undefined;
  out.phiEnabledAgain = !$("sv_p_phi").disabled;
  // 4. 多元：点热图的格子改相关系数
  card("mvn_cs").click(); await wait(400);
  const hot = box.querySelectorAll("rect").filter(r => (r.getAttribute("class") || "") === "sv-hot");
  out.hotCells = hot.length;
  hot[3].dispatchEvent(new Event("click", { bubbles: true })); await wait(10);
  out.pair = [$("sv_ed_i").value, $("sv_ed_j").value];
  $("sv_ed_r").value = "-0.2";
  $("svEdit").querySelectorAll("button").find(b => b.textContent === "设定").click(); await wait(400);
  req = sent.filter(s => s.url === "/api/structures/preview").pop().body;
  out.corrCustom = req.params.custom;
  // 5. 计数结构：不能编辑，给一句说明
  card("poisson").click(); await wait(400);
  out.poissonNote = $("svEdit").querySelectorAll("p").length;
  out.poissonInputs = $("svEdit").querySelectorAll("input").length;
  console.log(JSON.stringify(out));
} catch (e) { console.log(JSON.stringify({ error: String(e && e.stack || e) })); } })();
"""
        try:
            r = subprocess.run(["node", "-e", FAKE_DOM + scenario, str(STATIC)], capture_output=True, text=True, timeout=60,
                               env={**os.environ, "SV_JSON": tmp.name})
        finally:
            os.unlink(tmp.name)
        self.assertEqual(r.returncode, 0, r.stderr or r.stdout)
        res = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertNotIn("error", res, res.get("error"))
        self.assertLessEqual(res["maxCjkInSvg"], 4)
        self.assertGreater(res["tspans"], 6)                      # x 带下标 t 是真正的下标
        self.assertFalse(any("_" in t for t in res["lagTexts"]), res["lagTexts"])
        self.assertIn("xt+1", "".join(res["lagTexts"]))           # 独立情形：x_{t-1}, x_t, x_{t+1}
        self.assertEqual(res["circles"], 6)
        self.assertEqual(res["lagLines"], 3)                      # 只有 a_t → x_t 三条，x 之间没有箭头
        self.assertIn("各时刻相互独立", res["caption"])
        self.assertIn("<sub>", res["caption"])
        joined = " ".join(res["ar2Texts"])
        for s in ("φ1 = 0.50", "φ2 = 0.30", "−θ1 = −0.40", "φ1* = 0.10"):
            self.assertIn(s.replace(" ", ""), joined.replace(" ", "").replace("∗", "*"), joined)
        self.assertGreaterEqual(res["ar2Paths"], 1)               # 滞后 2 期画成弧
        self.assertEqual(res["stat"], [True, False, False, True])
        self.assertTrue(res["edExists"])
        self.assertGreaterEqual(res["edInputs0"], 3)
        self.assertEqual(res["customAfterEdit"]["ar"], [0.5, 0.25])
        self.assertAlmostEqual(res["customAfterEdit"]["sigma_a"], 0.866, places=3)
        self.assertTrue(res["phiDisabled"])
        self.assertIn("不平稳", res["unstableMsg"])
        self.assertEqual(res["sentAfterUnstable"], 0)
        self.assertTrue(res["customAfterReset"])
        self.assertTrue(res["phiEnabledAgain"])
        self.assertEqual(res["hotCells"], 20)                    # 5×5 去掉对角线
        self.assertEqual(res["pair"], ["0", "4"])
        self.assertEqual(res["corrCustom"], {"edges": [[0, 4, -0.2]]})
        self.assertEqual(res["poissonInputs"], 0)
        self.assertGreaterEqual(res["poissonNote"], 1)


if __name__ == "__main__":
    unittest.main()
