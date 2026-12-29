"""AI 操作页面：因果数据集页（causal_check / causal_preview / causal_simulate）和神经网络结构页（nn_check / nn_train /
nn_export_code）的参数清单（page_specs/g_model.py）。

测补默认值（等于页面上的默认值）、超出常用范围的提醒、没法算时拒绝、页面做不了时的原因；用真的计算函数算一份结果，
按页面发请求的写法构造请求，喂给核对（verify）和一句话（summarize），看一句话里的数字和结果一致。
真实浏览器里的填表、点运行在 tests_e2e/test_drive_model.py 里测。"""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

from spc_lab.studio import ai_tools, causal_api, nnarch, nnarch_api
from spc_lab.studio import page_drive as PD
from spc_lab.studio.page_specs import g_model as G
from spc_lab.studio.store import STORE

STATIC = Path(__file__).resolve().parents[1] / "spc_lab" / "studio" / "static"
CHAIN = "x1 = e1\nx2 = 0.7*x1 + e2\nx3 = 0.6*x2 + e3"
DYN = "x1 = 0.5*x1[t-1] + e1\nx2 = 0.4*x1[t-1] + e2"
TINY = {"task": "autoencoder", "window": 4, "layers": [{"type": "flatten"}, {"type": "dense", "units": 3},
                                                       {"type": "activation", "fn": "tanh"}]}


def names(r):
    return [u["name"] for u in r["defaults_used"]]


def page_preview_req(params):
    """按 causal.js runPreview 的写法构造请求（故障离末尾不到 10 点时加长预览）。"""
    return {"text": params["text"], "n": G._preview_n(params), "seed": params["seed"], "burn_in": params["burn_in"],
            "fault": params.get("fault")}


class CausalPreviewTests(unittest.TestCase):
    def test_defaults_equal_page(self):
        r = PD.resolve("causal_preview", {"text": CHAIN, "fault": {"root": "x2"}})
        p = r["params"]
        self.assertEqual((p["n"], p["seed"], p["burn_in"]), (1000, 1, 200))      # causal.js：样本量 1000、种子 1、预热 200
        self.assertEqual(p["fault"], {"root": "x2", "type": "mean_shift", "delta": 2.0, "tau": 150, "period": 50.0,
                                      "prob": 0.05, "mode": "propagate"})       # δ 2、τ 150、过程故障
        self.assertIn("fault[0].delta", names(r))
        self.assertNotIn("fault[0].period", names(r))      # 均值偏移用不到周期，不提
        self.assertEqual(r["warnings"], [])

    def test_user_values_win_and_root_list_split(self):
        r = PD.resolve("causal_preview", {"text": CHAIN, "n": 400, "seed": 7,
                                          "fault": {"root": ["x1", "x3"], "type": "drift", "delta": 1.5, "tau": 120}})
        f = r["params"]["fault"]
        self.assertEqual([x["root"] for x in f], ["x1", "x3"])        # 一个根因一栏（和后台 parse_faults 的拆法一样）
        self.assertTrue(all(x["delta"] == 1.5 and x["tau"] == 120 and x["type"] == "drift" for x in f))
        self.assertIn("fault[0].period", names(r))                     # 漂移才提周期
        self.assertNotIn("n", names(r))
        # 第 2 个故障没说 τ 时照抄第 1 个故障的 τ（页面上“再加一个故障”就是这样）
        r2 = PD.resolve("causal_preview", {"text": CHAIN, "fault": [{"root": "x1", "tau": 300}, {"root": "x2"}]})
        self.assertEqual(r2["params"]["fault"][1]["tau"], 300)

    def test_warn_and_hard(self):
        r = PD.resolve("causal_preview", {"text": CHAIN, "fault": {"root": "x2", "delta": 8}})
        self.assertTrue(any("超出常用范围" in w for w in r["warnings"]))
        for bad, why in (({"n": 3000}, "没法计算"), ({"n": 5}, "没法计算"),
                         ({"fault": {"root": "x9"}}, "不是模型里的变量"),
                         ({"fault": {"type": "mean_shift"}}, "根因"),
                         ({"fault": {"root": "x2", "type": "variance_scale", "delta": -1}}, "δ > −1"),
                         ({"fault": {"root": "x2", "type": "spike", "prob": 0}}, "没法计算"),
                         ({"fault": {"root": "x2", "tau": 2500}}, "没法计算"),
                         ({"fault": {"root": "x2", "type": "jump"}}, "没有“jump”"),
                         ({"fault": [{"root": "x1"}] * 11}, "最多"),
                         ({"text": ""}, "结构方程")):
            args = {"text": CHAIN, **bad}
            with self.assertRaises(PD.PageInputError, msg=str(bad)) as c:
                PD.resolve("causal_preview", args)
            self.assertIn(why, str(c.exception))

    def test_preview_lengthened_like_page(self):
        r = PD.resolve("causal_preview", {"text": CHAIN, "n": 200, "fault": {"root": "x2", "tau": 195}})
        self.assertEqual(G._preview_n(r["params"]), 295)
        self.assertTrue(any("加长到 295 点" in w for w in r["warnings"]))
        self.assertEqual(r["params"]["n"], 200)          # 样本量一栏仍按用户的值填

    def test_drivable(self):
        ok = PD.resolve("causal_preview", {"text": CHAIN, "fault": {"root": "x2"}})["params"]
        self.assertIsNone(PD.drivable("causal_preview", ok))
        late = PD.resolve("causal_preview", {"text": CHAIN, "n": 2000, "fault": {"root": "x2", "tau": 1950}})["params"]
        self.assertIn("1900", PD.drivable("causal_preview", late))
        self.assertIsNone(PD.drivable("causal_preview", {**ok, "kind": "static"}))
        self.assertIn("模型类型", PD.drivable("causal_preview", {**ok, "kind": "dynamic"}))

    def test_check_and_summary_with_real_result(self):
        p = PD.resolve("causal_preview", {"text": CHAIN, "n": 300, "seed": 5, "fault": {"root": "x1", "delta": 3, "tau": 100}})["params"]
        req = page_preview_req(p)
        self.assertEqual(PD.verify("causal_preview", p, req), [])
        res = causal_api.causal_preview(req)
        out, line = PD.summarize("causal_preview", req, res)
        self.assertIn("预览了 300 点（种子 5，3 个变量，静态模型）", line)
        self.assertIn("根因 x1（均值偏移，τ=100）", line)
        for v, t in res["labels"]["onset"].items():
            self.assertIn(f"{v}（t={t}）", line)
        self.assertEqual(out["n"], 300)
        self.assertNotIn("series", out)
        # 页面上填错了：核对能发现
        self.assertTrue(PD.verify("causal_preview", p, {**req, "seed": 6}))
        self.assertTrue(PD.verify("causal_preview", p, {**req, "fault": {**req["fault"], "delta": 2}}))
        self.assertTrue(PD.verify("causal_preview", p, {**req, "fault": None}))
        self.assertTrue(PD.verify("causal_preview", p, {**req, "text": CHAIN + "\nx4 = e4"}))
        # 页面多发了用不到的周期、概率（readFault 总是读这几个框）：不算不一致
        self.assertEqual(PD.verify("causal_preview", p, {**req, "fault": {**req["fault"], "period": 80, "prob": 0.2}}), [])

    def test_no_fault_line(self):
        p = PD.resolve("causal_preview", {"text": DYN, "n": 100})["params"]
        self.assertIsNone(p["fault"])
        req = page_preview_req(p)
        res = causal_api.causal_preview(req)
        _, line = PD.summarize("causal_preview", req, res)
        self.assertIn("动态模型", line)
        self.assertIn("无故障", line)


class CausalSimulateTests(unittest.TestCase):
    def test_defaults_hard_and_summary(self):
        r = PD.resolve("causal_simulate", {"text": CHAIN, "fault": {"root": "x2", "tau": 400}, "name": "模型组测试"})
        p = r["params"]
        self.assertEqual(p["n"], 1000)
        with self.assertRaises(PD.PageInputError) as c:
            PD.resolve("causal_simulate", {"text": CHAIN, "n": 300, "fault": {"root": "x2", "tau": 301}})
        self.assertIn("样本量 n = 300", str(c.exception))
        req = {"text": p["text"], "n": p["n"], "seed": p["seed"], "burn_in": p["burn_in"], "fault": p["fault"],
               "name": "模型组测试"}
        self.assertEqual(PD.verify("causal_simulate", p, req), [])
        self.assertTrue(PD.verify("causal_simulate", p, {**req, "name": "别的名字"}))
        self.assertTrue(PD.verify("causal_simulate", p, {**req, "n": 999}))
        res = causal_api.causal_simulate(req)
        try:
            out, line = PD.summarize("causal_simulate", req, res)
            ds = res["dataset"]
            self.assertIn(f"“{ds['name']}”（{ds['rows']} 行 × {ds['cols']} 列", line)
            self.assertEqual((ds["rows"], ds["cols"]), (1000, 1 + 3 + 4))      # t、3 个变量、fault、fault_type、root_cause、affected
            self.assertIn("根因 x2（均值偏移，τ=400）", line)
            self.assertEqual(out["dataset"]["id"], ds["id"])
        finally:
            STORE.remove(res["dataset"]["id"])


class CausalCheckTests(unittest.TestCase):
    def test_text_mode(self):
        r = PD.resolve("causal_check", {"text": CHAIN})
        self.assertEqual(r["defaults_used"], [])
        p = r["params"]
        self.assertIsNone(PD.drivable("causal_check", p))
        req = {"text": CHAIN}
        self.assertEqual(PD.verify("causal_check", p, req), [])
        self.assertTrue(PD.verify("causal_check", p, {"text": "x1 = e1"}))
        res = causal_api.causal_parse(req)
        out, line = PD.summarize("causal_check", req, res)
        self.assertIn("解析了结构方程：3 个变量、2 条因果边，静态 SEM，全部线性；生成顺序 x1 → x2 → x3", line)
        self.assertIn("noise", out)

    def test_edits_checked_before_running(self):
        for edits, why in (([{"op": "remove_edge", "from": "x1", "to": "x3"}], "没有 x1 → x3"),
                           ([{"op": "add_edge", "from": "x1", "to": "x9", "coef": 1}], "已有变量"),
                           ([{"op": "explode"}], "op")):
            with self.assertRaises(PD.PageInputError) as c:
                PD.resolve("causal_check", {"text": CHAIN, "edits": edits})
            self.assertIn(why, str(c.exception))
            self.assertIn("没有运行", str(c.exception))
        with self.assertRaises(PD.PageInputError):
            PD.resolve("causal_check", {})

    def test_edits_verify_and_summary(self):
        edits = [{"op": "set_coef", "from": "x1", "to": "x2", "coef": 0.3}, {"op": "add_variable", "name": "x4"},
                 {"op": "add_edge", "from": "x3", "to": "x4", "coef": 0.9, "lag": 1}]
        p = PD.resolve("causal_check", {"text": CHAIN, "edits": edits})["params"]
        g = ai_tools._apply_edits(causal_api.causal_parse({"text": CHAIN}), edits)
        self.assertEqual(PD.verify("causal_check", p, g), [])
        wrong = json.loads(json.dumps(g))
        wrong["edges"][0]["coef"] = 0.31
        self.assertTrue(PD.verify("causal_check", p, wrong))
        self.assertTrue(PD.verify("causal_check", p, {"text": CHAIN}))        # 只解析、没按图更新
        res = causal_api.causal_from_graph(g)
        _, line = PD.summarize("causal_check", g, res)
        self.assertIn("按改动更新了因果图：4 个变量、3 条因果边，动态 SEM（最大滞后 1 期）", line)

    def test_nodes_mode_and_kind(self):
        nodes, edges = [{"name": "a"}, {"name": "b"}], [{"from": "a", "to": "b", "coef": 0.5, "lag": 0}]
        p = PD.resolve("causal_check", {"nodes": nodes, "edges": edges})["params"]
        self.assertEqual(PD.verify("causal_check", p, {"nodes": [{"name": "a", "noise_sd": 1}, {"name": "b"}], "edges": edges}), [])
        self.assertTrue(PD.verify("causal_check", p, {"nodes": nodes, "edges": []}))
        self.assertIn("模型类型", PD.drivable("causal_check", {**p, "kind": "static"}))
        with self.assertRaises(PD.PageInputError):
            PD.resolve("causal_check", {"nodes": [{"noname": 1}]})
        q = PD.resolve("causal_check", {"text": DYN, "kind": "dynamic"})["params"]
        self.assertIsNone(PD.drivable("causal_check", q))
        self.assertIn("模型类型", PD.drivable("causal_check", {"text": CHAIN, "kind": "dynamic"}))

    @unittest.skipUnless(shutil.which("node"), "没有 node")
    def test_page_edits_same_as_ai_tool(self):
        """窗口一侧（pagedrive_model.js 的 mdApplyEdits）改图的结果和 AI 工具（ai_tools._apply_edits）一样。"""
        text = "x1 = e1\nx2 = 0.8*x1 + 0.2*tanh(x1) + e2\nx3 = 0.5*x2 + 0.3*x3[t-1] + e3"
        edits = [{"op": "set_coef", "from": "x1", "to": "x2", "coef": -0.4}, {"op": "remove_edge", "from": "x2", "to": "x3"},
                 {"op": "add_variable", "name": "z", "noise_sd": 2}, {"op": "add_edge", "from": "x3", "to": "z", "coef": 1.5},
                 {"op": "set_noise", "name": "x1", "noise_sd": 0.5, "noise": "t", "df": 4}]
        base = causal_api.causal_parse({"text": text})
        want = ai_tools._apply_edits(base, edits)
        js = ("const vm=require('vm');const fs=require('fs');const ctx={console,AI_DRIVERS:{},adT:(a)=>a,"
              "adErr:(m)=>new Error(m),AI_DRIVE:{tag:null},$:()=>null};vm.createContext(ctx);"
              f"vm.runInContext(fs.readFileSync({json.dumps(str(STATIC / 'pagedrive_model.js'))},'utf8'),ctx);"
              "const inp=JSON.parse(fs.readFileSync(0,'utf8'));"
              "process.stdout.write(JSON.stringify(vm.runInContext('mdApplyEdits',ctx)(inp.g,inp.e)));")
        out = subprocess.run(["node", "-e", js], input=json.dumps({"g": {"nodes": base["nodes"], "edges": base["edges"]}, "e": edits}),
                             capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        got = json.loads(out.stdout)
        self.assertEqual(G._graph_diff(want, got), [])
        self.assertEqual(G._graph_diff(got, want), [])


class NNCheckTests(unittest.TestCase):
    def test_defaults_hard_warn(self):
        r = PD.resolve("nn_check", {})
        p = r["params"]
        self.assertEqual((p["template"], p["p"], p["n_train"], p["epochs"], p["batch"]), ("mlp_ae", 1, 600, 60, 64))
        self.assertEqual(list(nnarch.TEMPLATES)[0], "mlp_ae")      # 页面打开时载入第一个模板
        self.assertIn("template", names(r))
        r2 = PD.resolve("nn_check", {"arch": TINY, "p": 2})
        self.assertNotIn("template", r2["params"])
        self.assertNotIn("template", names(r2))
        self.assertTrue(PD.resolve("nn_check", {"arch": TINY, "n_train": 30})["warnings"])
        for bad in ({"p": 0}, {"p": 21}, {"epochs": 0}, {"batch": 1}, {"template": "big"}, {"arch": "不是 JSON"}, {"arch": [1]}):
            with self.assertRaises(PD.PageInputError, msg=str(bad)):
                PD.resolve("nn_check", bad)
        self.assertEqual(PD.resolve("nn_check", {"arch": json.dumps(TINY)})["params"]["arch"], TINY)

    def test_check_and_summary(self):
        p = PD.resolve("nn_check", {"arch": TINY, "p": 2, "n_train": 300})["params"]
        self.assertIsNone(PD.drivable("nn_check", p))
        req = {"arch": TINY, "p": 2, "lang": "zh", "style": "blocks3d:", "n_train": 300, "epochs": 60, "batch": 64}
        self.assertEqual(PD.verify("nn_check", p, req), [])
        self.assertTrue(PD.verify("nn_check", p, {**req, "p": 1}))
        self.assertTrue(PD.verify("nn_check", p, {**req, "arch": nnarch.template_arch("mlp_ae")}))
        res = nnarch_api.validate_api(req)
        self.assertEqual(PD.verify("nn_check", p, {**req, "arch": res["arch"]}), [])   # 页面换成服务器整理过的结构也一样
        out, line = PD.summarize("nn_check", req, res)
        self.assertIn("自编码器，窗口 4，3 层，2 个变量", line)
        self.assertIn(f"参数 {res['total_params']} 个", line)
        self.assertIn("输入 (4, 2)", line)
        self.assertNotIn("layout", out)
        bad = {**TINY, "layers": [{"type": "lstm", "units": 4}, {"type": "dense", "units": 2}]}
        res2 = nnarch_api.validate_api({**req, "arch": bad})
        if res2["errors"]:
            _, l2 = PD.summarize("nn_check", {**req, "arch": bad}, res2)
            self.assertIn("个错误", l2)


class NNTrainTests(unittest.TestCase):
    def test_defaults_equal_page(self):
        r = PD.resolve("nn_train", {})
        p = r["params"]
        self.assertEqual(p["source"], "simulate")
        self.assertEqual(p["process"], {"model": "ar1", "phi": 0.5, "dim": 1})       # 页面默认 AR(1)、φ 0.5
        self.assertEqual(p["fault"], {"type": "mean_shift", "delta": 2.0, "tau": 101})
        self.assertEqual(p["length"], 300)
        self.assertEqual(p["train"], {"epochs": 60, "lr": 0.003, "batch": 64, "patience": 10, "weight_decay": 0.0001,
                                      "n_train": 600, "smooth": 1.0, "seed": 1})
        self.assertEqual(p["budget"], "std")
        self.assertIsNone(p.get("target_arl0"))          # 页面留空：按变量个数取默认
        t = {u["name"]: u["text"] for u in r["defaults_used"]}
        self.assertEqual(t["target_arl0"], "370（单变量默认）")
        self.assertEqual(t["process.model"], "AR(1) 自相关")
        mv = PD.resolve("nn_train", {"process": {"model": "iid", "dim": 3}})
        self.assertEqual({u["name"]: u["text"] for u in mv["defaults_used"]}["target_arl0"], "200（多变量默认）")
        self.assertEqual(mv["params"]["process"]["corr"], 0.5)
        self.assertNotIn("phi", mv["params"]["process"])
        nf = PD.resolve("nn_train", {"fault": {"type": "none"}})["params"]
        self.assertEqual(nf["fault"], {"type": "none"})

    def test_warn_hard_drivable(self):
        self.assertTrue(PD.resolve("nn_train", {"target_arl0": 30})["warnings"])
        self.assertTrue(PD.resolve("nn_train", {"process": {"phi": 0.98}})["warnings"])
        for bad in ({"process": {"phi": 1}}, {"train": {"smooth": 0}}, {"budget": "fast", "train": {"epochs": 300}},
                    {"target_arl0": 5}, {"length": 20}, {"train_frac": 0.95, "source": "dataset", "dataset": "d1", "columns": ["x"]},
                    {"source": "web"}):
            with self.assertRaises(PD.PageInputError, msg=str(bad)):
                PD.resolve("nn_train", bad)
        ok = PD.resolve("nn_train", {})["params"]
        self.assertIsNone(PD.drivable("nn_train", ok))
        for bad, why in (({"process": {"model": "arma"}}, "arma"), ({"process": {"noise": "t"}}, "正态"),
                         ({"process": {"lag": 2}}, "lag"), ({"fault": {"type": "sd_scale"}}, "sd_scale"),
                         ({"fault": {"type": "drift", "drift_period": 30}}, "drift_period")):
            p = PD.resolve("nn_train", bad)["params"]
            self.assertIn(why, PD.drivable("nn_train", p) or "", msg=str(bad))

    def test_dataset_source(self):
        made = STORE.add("模型组列顺序", {"a": [float(i % 7) for i in range(200)], "b": [float(i % 5) for i in range(200)]}, "simulated", {})
        try:
            r = PD.resolve("nn_train", {"source": "dataset", "dataset": made.id, "columns": ["b", "a"]})
            p = r["params"]
            self.assertEqual(p["columns"], ["a", "b"])                      # 页面多选框按列的顺序
            self.assertTrue(any("按数据集里的顺序" in w for w in r["warnings"]))
            self.assertNotIn("process", p)
            self.assertEqual(p["train_frac"], 0.7)
            t = {u["name"]: u["text"] for u in r["defaults_used"]}
            self.assertEqual(t["phase1"], "数据的一半")
            self.assertEqual(t["target_arl0"], "200（多变量默认）")
            req = {"arch": nnarch.template_arch("mlp_ae"), "source": "dataset", "train": p["train"], "budget": "std",
                   "dataset": made.id, "columns": ["a", "b"], "train_frac": 0.7, "lang": "zh"}
            self.assertEqual(PD.verify("nn_train", p, req), [])
            self.assertTrue(PD.verify("nn_train", p, {**req, "phase1": 80}))
            self.assertTrue(PD.verify("nn_train", p, {**req, "columns": ["a"]}))
        finally:
            STORE.remove(made.id)

    def test_check_and_summary_with_real_training(self):
        args = {"arch": TINY, "process": {"model": "iid"}, "fault": {"type": "mean_shift", "delta": 3, "tau": 31}, "length": 60,
                "target_arl0": 20, "budget": "fast", "train": {"epochs": 3, "n_train": 100, "batch": 32}}
        r = PD.resolve("nn_train", args)
        p = r["params"]
        self.assertTrue(any("目标 ARL₀ = 20" in w for w in r["warnings"]))
        # 按 nnarch.js nnTrainRequest 的写法：过程总带 φ、ρ、正态噪声，故障带 δ、τ
        req = {"arch": TINY, "lang": "zh", "source": "simulate", "train": p["train"], "budget": "fast", "target_arl0": 20,
               "process": {"model": "iid", "phi": 0.5, "noise": "normal", "dim": 1, "corr": 0.5, "corr_type": "equi",
                           "shift_dir": "first"},
               "fault": {"type": "mean_shift", "delta": 3, "tau": 31}, "length": 60}
        self.assertEqual(PD.verify("nn_train", p, req), [])
        self.assertTrue(PD.verify("nn_train", p, {**req, "length": 300}))
        self.assertTrue(PD.verify("nn_train", p, {**req, "train": {**req["train"], "lr": 0.01}}))
        self.assertTrue(PD.verify("nn_train", p, {**req, "process": {**req["process"], "model": "ar1"}}))
        self.assertTrue(PD.verify("nn_train", {**p, "target_arl0": None}, req))      # 应留空却填了
        res = nnarch_api.train_api(req)
        out, line = PD.summarize("nn_train", req, res)
        c = res["calibration"]
        self.assertIn(f"控制限 h = {c['h']:.4f}", line)
        self.assertIn(f"验证 ARL₀ = {c['arl0']:.1f}（目标 20）（快速估计，粗估）", line)
        self.assertIn(f"失控 ARL₁ = {res['oc']['arl1']:.2f}", line)
        fa = res["path"]["first_alarm"]
        if fa:
            self.assertIn(f"第 {fa} 个点第一次报警", line)
        fb = res["path"]["false_alarms_before_tau"]
        self.assertEqual(f"故障开始前有 {fb} 个点误报" in line, bool(fb))
        _, l2 = PD.summarize("nn_train", req, {**res, "path": {**res["path"], "first_alarm": None, "false_alarms_before_tau": 2}})
        self.assertIn("演示路径上故障开始后没有报警（故障开始前有 2 个点误报）", l2)
        self.assertNotIn("stat", out.get("path", {}))
        self.assertIn("chart_spec", out)
        self.assertNotIn("loss", out.get("train", {}))


class ExportAndCatalogTests(unittest.TestCase):
    def test_export_not_on_page(self):
        p = PD.resolve("nn_export_code", {})["params"]
        self.assertEqual(p["format"], "pytorch")
        self.assertIn("下载", PD.drivable("nn_export_code", p))
        self.assertNotIn("nn_export_code", PD.AGENT_TOOLS)       # 本机 AI 程序照旧不开放（以前也没有）
        for t in ("causal_check", "causal_preview", "causal_simulate", "nn_check", "nn_train"):
            self.assertIn(t, PD.AGENT_TOOLS)

    def test_catalog_and_capture(self):
        t = PD.catalog_text()
        for s in ("causal_preview", "burn_in", "nn_train", "train.epochs", "process.model", "budget"):
            self.assertIn(s, t)
        for a in ("/api/causal/parse", "/api/causal/from_graph", "/api/causal/preview", "/api/causal/simulate",
                  "/api/nn/validate", "job:nn_train"):
            self.assertIn(a, PD.CAPTURE_APIS)

    def test_page_defaults_match_page_source(self):
        """参数清单的默认值和页面源码里输入框的默认值一样（防止以后页面改了默认值、这里没跟着改）。"""
        cj = (STATIC / "causal.js").read_text("utf-8")
        nj = (STATIC / "nnarch.js").read_text("utf-8")
        val = lambda src, i: re.search(r'id: "%s"[^}]*value: "([^"]*)"' % i, src).group(1)
        self.assertEqual(float(val(cj, "causalN")), 1000)
        self.assertEqual(float(val(cj, "causalSeed")), 1)
        self.assertEqual(float(val(cj, "causalBurn")), 200)
        self.assertEqual(float(val(cj, "causalDelta")), G.FAULT_DEFAULTS["delta"])
        self.assertEqual(float(val(cj, "causalTau")), G.FAULT_DEFAULTS["tau"])
        self.assertEqual(float(val(cj, "causalPeriod")), G.FAULT_DEFAULTS["period"])
        self.assertEqual(float(val(cj, "causalProb")), G.FAULT_DEFAULTS["prob"])
        num = lambda i: float(re.search(r'nnNum\("%s", ([0-9.]+)' % i, nj).group(1))
        spec = {p["name"]: p["default"] for p in G.NNTRAIN_PARAMS}
        for i, k in (("nnPhi", "process.phi"), ("nnCorr", "process.corr"), ("nnNTrain", "train.n_train"),
                     ("nnDelta", "fault.delta"), ("nnTau", "fault.tau"), ("nnLen", "length"), ("nnEpochs", "train.epochs"),
                     ("nnLr", "train.lr"), ("nnBatch", "train.batch"), ("nnPatience", "train.patience"),
                     ("nnWd", "train.weight_decay"), ("nnSmooth", "train.smooth"), ("nnSeed", "train.seed")):
            self.assertEqual(num(i), float(spec[k]), i)
        self.assertIn('nnSelect("nnModel", [["iid", "独立（iid）"], ["ar1", "AR(1) 自相关"]], "ar1")', nj)
        self.assertIn('[["fast", "快速估计（粗估，400 次运行）"], ["std", "标准（3000 次运行）"]], "std")', nj)
        self.assertIn('nnSelect("nnSource", [["simulate", "模拟过程"], ["dataset", "数据集"]], "simulate")', nj)
        self.assertIn('nnNum("nnFrac", 0.7', nj)
        self.assertIn('nnNum("nnP", 1,', nj)


if __name__ == "__main__":
    unittest.main()
