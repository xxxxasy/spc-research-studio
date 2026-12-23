"""神经网络结构编辑器（studio/nnarch.py、charts/nn.py、nnarch_export.py、nnarch_api.py、static/nnarch.js）的测试：
形状推断、参数个数（与手算对照）、梯度检查（含残差、批归一化、一维卷积、LSTM）、训练降低损失、校准后的在控
ARL 接近目标、大偏移能检出、各种导出能解析 / 编译、结构检查的报错，以及页面接线。"""
import base64
import io
import json
import os
import re
import unittest
import xml.etree.ElementTree as ET
import zipfile
from collections import OrderedDict

import numpy as np

from spc_lab.charts import REGISTRY, get_chart
from spc_lab.engine.calibrate import calibrate
from spc_lab.engine.charts import ChartSpec
from spc_lab.engine.metrics import summarize
from spc_lab.engine.process import FaultSpec, ProcessSpec
from spc_lab.engine.simulate import make_rng, simulate_run_lengths
from spc_lab.studio import nnarch as N
from spc_lab.studio import nnarch_api as A
from spc_lab.studio import nnarch_export as X
from spc_lab.studio.api import InputError

ROOT = os.path.join(os.path.dirname(__file__), "..", "spc_lab", "studio")
STATIC = os.path.join(ROOT, "static")


def read(*parts):
    with open(os.path.join(*parts), encoding="utf-8") as f:
        return f.read()


def ar1(n, p, phi=0.6, seed=0, rho=0.0):
    rng = np.random.default_rng(seed)
    C = np.full((p, p), rho) + (1 - rho) * np.eye(p)
    Lc = np.linalg.cholesky(C)
    e = rng.standard_normal((n, p)) @ Lc.T * np.sqrt(1 - phi ** 2)
    x = np.zeros((n, p))
    for t in range(n):
        x[t] = (phi * x[t - 1] if t else 0) + e[t]
    return x


MIXED = {"task": "predictor", "window": 10, "layers": [
    {"id": "c1", "type": "conv1d", "filters": 3, "kernel": 3, "padding": "valid"},
    {"id": "a1", "type": "activation", "fn": "gelu"},
    {"id": "bn", "type": "batchnorm"},
    {"id": "c2", "type": "conv1d", "filters": 3, "kernel": 3, "padding": "same"},
    {"id": "a2", "type": "activation", "fn": "sigmoid"},
    {"id": "r1", "type": "lstm", "units": 4, "return_sequences": True},
    {"id": "r2", "type": "lstm", "units": 3},
    {"id": "d1", "type": "dense", "units": 3},
    {"id": "a3", "type": "activation", "fn": "tanh"},
    {"id": "d2", "type": "dense", "units": 3}],
    "residuals": [{"from": "a1", "to": "a2"}, {"from": "r2", "to": "d2"}]}


class ShapeAndCountTests(unittest.TestCase):
    def test_shapes_autoencoder_residual(self):
        info = N.infer(N.template_arch("res_ae"), 2)
        self.assertEqual(info["errors"], [])
        self.assertEqual(info["input_shape"], [8, 2])
        L = {r["id"]: r for r in info["layers"]}
        self.assertEqual(L["L1"]["out_shape"], [16])
        self.assertEqual(L["L8"]["out_shape"], [4])        # 瓶颈
        self.assertEqual(L["L7"]["residual_from"], ["L4"])
        self.assertEqual(info["output_shape"], [8, 2])

    def test_shapes_conv_lstm_predictor(self):
        info = N.infer(MIXED, 3)
        self.assertEqual(info["errors"], [])
        L = {r["id"]: r for r in info["layers"]}
        self.assertEqual(L["c1"]["out_shape"], [8, 3])     # valid：10 − 3 + 1
        self.assertEqual(L["c2"]["out_shape"], [8, 3])     # same：长度不变
        self.assertEqual(L["r1"]["out_shape"], [8, 4])     # 输出整个序列
        self.assertEqual(L["r2"]["out_shape"], [3])        # 只要最后时刻
        self.assertEqual(info["output_shape"], [3])        # 一步预测：p 个数

    def test_param_count_by_hand(self):
        arch = {"task": "autoencoder", "window": 6, "layers": [
            {"type": "flatten"}, {"type": "dense", "units": 5}, {"type": "batchnorm"},
            {"type": "activation", "fn": "relu"}, {"type": "dropout", "rate": 0.2}]}
        info = N.infer(arch, 2)
        # 12×5+5 = 65；BN：γ、β 各 5 = 10；输出层 5×12+12 = 72
        self.assertEqual([r["params"] for r in info["layers"]], [0, 65, 10, 0, 0])
        self.assertEqual(info["head"]["params"], 72)
        self.assertEqual(info["total_params"], 147)
        self.assertEqual(N.Net(arch, 2).n_params(), 147)
        arch2 = {"task": "predictor", "window": 5, "layers": [
            {"type": "conv1d", "filters": 4, "kernel": 3, "padding": "same"}, {"type": "lstm", "units": 3}]}
        info2 = N.infer(arch2, 2)
        # 卷积 2×3×4+4 = 28；LSTM 4·3·(4+3)+4·3 = 96；输出层 3×2+2 = 8
        self.assertEqual([r["params"] for r in info2["layers"]], [28, 96])
        self.assertEqual(info2["total_params"], 132)
        self.assertEqual(N.Net(arch2, 2).n_params(), 132)

    def test_templates_consistent(self):
        tl = N.templates_list()
        self.assertEqual({t["key"] for t in tl}, {"mlp_ae", "res_ae", "cnn_ae", "lstm_pred", "cnn_lstm"})
        for t in tl:
            for p in (1, 3):
                info = N.infer(t["arch"], p)
                self.assertEqual(info["errors"], [], t["key"])
                self.assertEqual(info["total_params"], N.Net(t["arch"], p).n_params(), t["key"])
                self.assertTrue(t["ref"])


class GradientTests(unittest.TestCase):
    def _check(self, arch, p, n=12, seed=0):
        net = N.Net(arch, p, seed=3)
        a = N.normalize(arch)
        Z = np.random.default_rng(seed).standard_normal((n + a["window"] + 1, p))
        Xw, Yw = N.make_xy(Z, a["task"], a["window"])
        return N.grad_check(net, Xw[:n], Yw[:n], n_probe=4)

    def test_mixed_residual_bn_conv_lstm(self):
        self.assertLess(self._check(MIXED, 3), 1e-4)

    def test_templates(self):
        for key in N.TEMPLATES:
            self.assertLess(self._check(N.template_arch(key), 2), 1e-4, key)

    def test_dense_residual_from_input(self):
        arch = {"task": "autoencoder", "window": 4, "layers": [
            {"id": "a", "type": "conv1d", "filters": 2, "kernel": 3}, {"id": "b", "type": "activation", "fn": "relu"},
            {"id": "c", "type": "batchnorm"}], "residuals": [{"from": "input", "to": "c"}]}
        self.assertLess(self._check(arch, 2), 1e-4)


class TrainingTests(unittest.TestCase):
    def test_training_reduces_loss_and_is_reproducible(self):
        Z = ar1(500, 2, phi=0.7, seed=1, rho=0.5)
        for key in ("mlp_ae", "lstm_pred"):
            m1 = N.NNMonitor(N.template_arch(key), 2, seed=5).fit(Z, epochs=15, patience=50)
            ti = m1.train_info
            self.assertLess(ti["loss"][-1], ti["loss"][0], key)
            self.assertLess(min(ti["val_loss"]), 0.95, key)   # 自相关数据有可学的结构
            m2 = N.NNMonitor(N.template_arch(key), 2, seed=5).fit(Z, epochs=15, patience=50)
            np.testing.assert_allclose(m1.train_scores, m2.train_scores)
            self.assertAlmostEqual(float(np.mean(m1.train_scores)), 1.0, delta=0.15)

    def test_chart_buffers_match_steps(self):
        lib = get_chart("nn_custom", {"template": "lstm_pred", "epochs": 5, "n_train": 300, "seed": 2})
        lib.fit(ar1(300, 2, seed=3))
        x = ar1(40, 2, seed=4)
        st = lib.start(1)
        stepped = [float(lib.step(st, x[t][None, :], t + 1)[0]) for t in range(40)]
        batch = lib.score_std(lib.buffers(x))
        np.testing.assert_allclose(stepped, batch, rtol=1e-9, atol=1e-12)


class CalibrationTests(unittest.TestCase):
    """低精度（几百次运行）检查：校准后的独立在控 ARL 接近目标、大偏移能很快检出。"""

    def test_arl0_near_target_and_large_shift(self):
        proc = ProcessSpec(model="ar1", phi=0.5, dim=2, corr=0.5)
        params = {"arch": N.canonical(N.template_arch("mlp_ae")), "epochs": 25, "n_train": 500, "seed": 1}
        spec = ChartSpec(type="library", method="nn_custom", params=dict(params))
        target = 50.0
        cal = calibrate(proc, spec, target, tolerance=2.5, method="mc_bisect", seed=7, n_runs=300, max_runs=600)
        h = float(cal["h"])
        ic = summarize(simulate_run_lengths(proc, spec, h, 400, 2000, make_rng(99, 0, 2)))
        self.assertLess(abs(ic["restricted_mean"] - target), 0.25 * target, ic)
        oc = summarize(simulate_run_lengths(proc, spec, h, 200, 2000, make_rng(99, 0, 3),
                                            FaultSpec(type="mean_shift", delta=3.0, tau=1)))
        self.assertLess(oc["restricted_mean"], 6.0, oc)

    def test_label_and_params(self):
        c = REGISTRY["nn_custom"]
        self.assertEqual(c.family, "ml")
        d = get_chart("nn_custom", {"arch": N.canonical(N.template_arch("cnn_ae"))}).describe()
        self.assertIn("arch", [p["name"] for p in d["params"]])
        self.assertEqual([p for p in d["params"] if p["name"] == "arch"][0]["kind"], "text")
        self.assertLessEqual(len(d["params"]), 10)      # api.parse_chart 最多 10 个参数
        lab = get_chart("nn_custom", {"arch": N.canonical(N.template_arch("cnn_ae"))}).label()
        self.assertTrue(lab.startswith("nn_custom(arch="), lab)
        with self.assertRaises(ValueError):
            get_chart("nn_custom", {"arch": '{"layers": [{"type": "nope"}]}'})


class ValidationErrorTests(unittest.TestCase):
    def test_normalize_errors(self):
        bad = [
            "not json",
            {"layers": "x"},
            {"layers": [{"type": "nope"}]},
            {"task": "classify", "layers": []},
            {"window": 999, "layers": []},
            {"layers": [{"type": "dense", "units": 100000}]},
            {"layers": [{"type": "dropout", "rate": 1.5}]},
            {"layers": [{"type": "activation", "fn": "softmax"}]},
            {"layers": [{"id": "a", "type": "dense"}, {"id": "a", "type": "dense"}]},
            {"layers": [{"id": "a", "type": "dense"}, {"id": "b", "type": "dense"}], "residuals": [{"from": "b", "to": "a"}]},
            {"layers": [{"id": "a", "type": "dense"}], "residuals": [{"from": "a", "to": "zz"}]},
            {"layers": [{"type": "dense"}] * 30},
        ]
        for b in bad:
            with self.assertRaises(N.NNArchError, msg=str(b)[:60]):
                N.normalize(b)

    def test_infer_errors(self):
        # 摊平之后再卷积 / LSTM：需要 (时刻, 通道) 的序列
        e1 = N.infer({"layers": [{"type": "flatten"}, {"type": "conv1d"}]}, 2)["errors"]
        self.assertTrue(e1)
        e2 = N.infer({"layers": [{"type": "lstm", "units": 4}, {"type": "lstm", "units": 4}]}, 2)["errors"]
        self.assertTrue(e2)
        # 残差两端形状不同
        e3 = N.infer({"layers": [{"id": "a", "type": "flatten"}, {"id": "b", "type": "dense", "units": 3}],
                      "residuals": [{"from": "a", "to": "b"}]}, 2)["errors"]
        self.assertTrue(any("a" in s and "b" in s for s in e3), e3)
        # 卷积核比窗口还长（valid）
        e4 = N.infer({"window": 3, "layers": [{"type": "conv1d", "kernel": 5, "padding": "valid"}]}, 1)["errors"]
        self.assertTrue(e4)
        # 参数总数超上限
        e5 = N.infer({"window": 64, "layers": [{"type": "flatten"}, {"type": "dense", "units": 256},
                                               {"type": "dense", "units": 256}]}, 20)["errors"]
        self.assertTrue(e5)

    def test_api_rejects_and_reports(self):
        with self.assertRaises(InputError):
            A.validate_api({"arch": {"layers": [{"type": "bogus"}]}})
        r = A.validate_api({"arch": {"layers": [{"type": "flatten"}, {"type": "lstm"}]}, "p": 2})
        self.assertFalse(r["ok"])
        self.assertTrue(r["errors"])
        with self.assertRaises(InputError):
            A.export_api({"arch": {"layers": [{"type": "flatten"}, {"type": "lstm"}]}, "format": "pytorch"})
        with self.assertRaises(InputError):
            A.train_api({"arch": N.template_arch("mlp_ae"), "train": {"epochs": 5}, "source": "elsewhere"})

    def test_suggestions(self):
        lin = {"layers": [{"type": "flatten"}, {"type": "dense", "units": 8}, {"type": "dense", "units": 4}]}
        tips = N.suggestions(N.infer(lin, 2), 600)
        self.assertTrue(any(t["level"] == "warn" for t in tips), tips)
        big = {"window": 16, "layers": [{"type": "flatten"}, {"type": "dense", "units": 256}, {"type": "activation"},
                                        {"type": "dense", "units": 64}, {"type": "activation"}]}
        tips = N.suggestions(N.infer(big, 3), 200)
        self.assertTrue(any("参数" in t["text"] for t in tips), tips)
        en = N.suggestions(N.infer(lin, 2), 600, "en")
        self.assertFalse(any(re.search(r"[一-鿿]", t["text"]) for t in en), en)


class ExportTests(unittest.TestCase):
    def setUp(self):
        self.info = N.infer(N.template_arch("res_ae"), 2)

    def test_layout(self):
        lay = X.layout(self.info)
        ids = [b["id"] for b in lay["blocks"]]
        self.assertEqual(ids[0], "input")
        self.assertEqual(ids[-2:], ["head", "stat"])
        res = [e for e in lay["edges"] if e["kind"] == "res"]
        self.assertEqual(len(res), 2)
        for e in res:   # 弧线（除了两端）在所在那一行所有块的上方
            row = next(b for b in lay["blocks"] if b["id"] == e["src"])["row"]
            top = min(b["y"] + min(0, b.get("oy", 0)) for b in lay["blocks"] if b["row"] == row)
            self.assertTrue(all(pt[1] < top for pt in e["points"][1:-1]))
        self.assertGreater(lay["width"], max(b["x"] + b["w"] for b in lay["blocks"]))

    def test_drawio_parses(self):
        root = ET.fromstring(X.to_drawio(X.layout(self.info)))
        cells = root.findall(".//mxCell")
        self.assertGreater(len([c for c in cells if c.get("vertex") == "1"]), 14)
        self.assertGreaterEqual(len([c for c in cells if c.get("edge") == "1"]), 16)

    def test_pptx_parses(self):
        data = X.to_pptx(X.layout(self.info, "en"))
        z = zipfile.ZipFile(io.BytesIO(data))
        self.assertIn("ppt/slides/slide1.xml", z.namelist())
        for name in z.namelist():
            if name.endswith(".xml") or name.endswith(".rels"):
                ET.fromstring(z.read(name))
        self.assertIn(b"Flatten", z.read("ppt/slides/slide1.xml"))

    def test_code_compiles(self):
        for key in N.TEMPLATES:
            info = N.infer(N.template_arch(key), 3)
            t = {"epochs": 20, "lr": 0.002, "seed": 4}
            py = X.pytorch_code(info, t)
            compile(py, f"{key}_torch.py", "exec")
            self.assertIn("import torch", py)
            npc = X.numpy_code(info, t, 2.5)
            compile(npc, f"{key}_numpy.py", "exec")
            self.assertIn("nn_custom", npc)
        info = N.infer(MIXED, 3)
        compile(X.pytorch_code(info, {}), "mixed.py", "exec")

    def test_numpy_script_runs(self):
        """导出的 numpy 脚本可以直接用：结构原样读回，fit + monitor 能跑（不跑脚本末尾较慢的校准）。"""
        npc = X.numpy_code(self.info, {"epochs": 3, "seed": 2}, 2.0)
        ns = {"__name__": "exported"}
        exec(compile(npc, "exported.py", "exec"), ns)  # noqa: S102 — 测试自己生成的代码
        self.assertEqual(N.canonical(ns["ARCH"]), N.canonical(self.info["arch"]))
        chart = ns["make_chart"]().fit(ar1(300, 2, seed=5))
        res = chart.monitor(ar1(60, 2, seed=6), 2.0)
        self.assertEqual(len(res["stat"]), 60)
        np.testing.assert_allclose(res["stat"], chart.score_std(chart.buffers(ar1(60, 2, seed=6))), rtol=1e-9)

    def test_export_api(self):
        arch = N.template_arch("cnn_lstm")
        for fmt in ("drawio", "pptx"):
            r = A.export_api({"arch": arch, "p": 2, "format": fmt})
            self.assertGreater(len(base64.b64decode(r["base64"])), 200)
        for fmt in ("pytorch", "numpy"):
            r = A.export_api({"arch": arch, "p": 2, "format": fmt, "train": {"epochs": 10}})
            compile(r["text"], r["filename"], "exec")
        self.assertIn("blocks", A.export_api({"arch": arch, "p": 2, "format": "layout"})["layout"])
        with self.assertRaises(InputError):
            A.export_api({"arch": arch, "format": "docx"})


class ApiTests(unittest.TestCase):
    def test_templates_and_validate(self):
        r = A.templates_api({"lang": "en"})
        self.assertEqual(len(r["templates"]), 5)
        self.assertIn("lstm", r["layer_types"])
        v = A.validate_api({"arch": r["templates"][1]["arch"], "p": 2, "lang": "en"})
        self.assertTrue(v["ok"])
        self.assertEqual(v["total_params"], N.Net(r["templates"][1]["arch"], 2).n_params())
        self.assertIsNotNone(v["est_seconds"])
        self.assertFalse(re.search(r"[一-鿿]", " ".join(L["explain"] for L in v["layers"])))
        self.assertIn("layout", v)

    def test_train_simulate(self):
        r = A.train_api({"arch": N.template_arch("mlp_ae"), "source": "simulate",
                         "process": {"model": "ar1", "phi": 0.5, "dim": 2, "corr": 0.5}, "target_arl0": 50,
                         "fault": {"type": "mean_shift", "delta": 3, "tau": 60}, "length": 120,
                         "train": {"epochs": 15, "n_train": 400, "seed": 3}})
        self.assertEqual(r["chart_spec"]["method"], "nn_custom")
        self.assertEqual(len(r["path"]["stat"]), 120)
        self.assertGreater(r["calibration"]["h"], 0)
        self.assertLess(r["oc"]["arl1"], 10)
        self.assertTrue(r["interpretation"]["findings"])
        # 同一种子可复现
        r2 = A.train_api({"arch": N.template_arch("mlp_ae"), "source": "simulate",
                          "process": {"model": "ar1", "phi": 0.5, "dim": 2, "corr": 0.5}, "target_arl0": 50,
                          "fault": {"type": "mean_shift", "delta": 3, "tau": 60}, "length": 120,
                          "train": {"epochs": 15, "n_train": 400, "seed": 3}})
        self.assertEqual(r["calibration"]["h"], r2["calibration"]["h"])
        self.assertEqual(r["path"]["stat"], r2["path"]["stat"])

    def test_train_dataset(self):
        from spc_lab.studio.store import STORE
        x = ar1(900, 2, phi=0.6, seed=11, rho=0.4)
        x[650:, 0] += 2.5
        ds = STORE.add("神经网络测试", OrderedDict([("a", x[:, 0]), ("b", x[:, 1])]), "simulated", {})
        try:
            r = A.train_api({"arch": N.template_arch("lstm_pred"), "source": "dataset", "dataset": ds.id,
                             "columns": ["a", "b"], "phase1": 500, "target_arl0": 100,
                             "train": {"epochs": 10, "seed": 2}})
        finally:
            STORE.remove(ds.id)
        self.assertEqual(r["source"], "dataset")
        self.assertEqual(r["calibration"]["method"], "stationary_bootstrap")
        self.assertEqual(len(r["path"]["stat"]), 900)
        self.assertIsNotNone(r["path"]["first_alarm"])
        self.assertGreater(r["path"]["first_alarm"], 500)
        after = [t for t in r["path"]["alarms"] if t > 650]
        before = [t for t in r["path"]["alarms"] if 500 < t <= 650]
        # 第 651 行起 a 列偏移 2.5σ。一步预测网络会逐渐“跟上”持续偏移（与 AR 残差图的预测恢复现象相同），
        # 所以偏移后的报警率不高，但应明显高于偏移前
        self.assertGreater(len(after) / 250, 0.1)
        self.assertGreater(len(after) / 250, 3 * len(before) / 150)
        self.assertLess(len(before) / 150, 0.1)
        self.assertAlmostEqual(sum(c["share"] for c in r["path"]["contributions"]), 1.0, places=3)

    def test_time_budget(self):
        big = {"window": 64, "layers": [{"type": "lstm", "units": 64, "return_sequences": True},
                                        {"type": "lstm", "units": 64}]}
        with self.assertRaises(InputError):
            A.train_api({"arch": big, "process": {"dim": 1}, "train": {"epochs": 200, "n_train": 5000}})


class WiringTests(unittest.TestCase):
    def test_routes_and_registry(self):
        from spc_lab.studio.server import ROUTES
        for r in ("/api/nn/templates", "/api/nn/validate", "/api/nn/train", "/api/nn/export"):
            self.assertIn(r, ROUTES)
        self.assertIn("nn_custom", REGISTRY)
        from spc_lab.studio.api import methods
        self.assertIn("nn_custom", [m["key"] for m in methods()["methods"]])

    def test_page(self):
        html = read(STATIC, "index.html")
        self.assertEqual(html.count('data-tab="nn"'), 1)
        self.assertIn('id="tab-nn"', html)
        self.assertIn('id="nnBox"', html)
        self.assertIn('src="/static/nnarch.js"', html)
        common = read(STATIC, "common.js")
        self.assertIn('pages: ["method", "nn", "explain", "knowledge", "cc", "opt"]', common)
        self.assertRegex(common, r'\bnn: "network"')
        self.assertRegex(common, r'\bnn: "神经网络结构')
        self.assertRegex(common, r"\n  network: '")
        js = read(STATIC, "nnarch.js")
        for frag in ("/api/nn/validate", "/api/nn/train", "/api/nn/export", "/api/nn/templates", "PROJECT_HOOKS.nnarch",
                     "FigStyle.download", "makeCollapsible", "spcNNArch.v1", "langchange"):
            self.assertIn(frag, js)
        self.assertIn('p.kind === "text"', read(STATIC, "sim.js"))

    def test_english_strings(self):
        i18n = read(STATIC, "i18n.js")
        js = "\n".join(l for l in read(STATIC, "nnarch.js").split("\n") if not l.strip().startswith("//"))
        for s in set(re.findall(r'"([^"\n]*[一-鿿][^"\n]*)"', js)):
            self.assertIn(json.dumps(s.strip(), ensure_ascii=False) + ":", i18n, s)
        for s in ("神经网络结构", "神经网络结构（深度学习控制图）"):
            self.assertIn(json.dumps(s, ensure_ascii=False) + ":", i18n)

    def test_project_zip(self):
        from spc_lab.studio import projectx
        st = {"arch": N.template_arch("cnn_ae"), "p": 2, "calibration": {"h": 2.1},
              "chart_spec": {"type": "library", "method": "nn_custom", "params": {"epochs": 12, "seed": 2}}}
        r = projectx.build_zip({"project": {"format": "spc-lab-project", "hooks": {"nnarch": st}}, "lang": "zh"})
        self.assertEqual(r["errors"], [])
        z = zipfile.ZipFile(io.BytesIO(base64.b64decode(r["base64"])))
        names = z.namelist()
        for n in ("code/nn_architecture.json", "code/nn_architecture.drawio", "code/nn_model_pytorch.py", "code/nn_model_numpy.py"):
            self.assertIn(n, names)
        compile(z.read("code/nn_model_numpy.py").decode("utf-8"), "n.py", "exec")
        self.assertEqual(json.loads(z.read("code/nn_architecture.json"))["p"], 2)


if __name__ == "__main__":
    unittest.main()
