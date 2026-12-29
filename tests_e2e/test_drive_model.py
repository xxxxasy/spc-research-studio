"""AI 操作页面（真实浏览器）：因果数据集页和神经网络结构页。

按本机 AI 程序的方式（MCP 协议，drive_lib.drive，和对话里走的是同一个 run_on_page）调用页面工具，控制台窗口
（就是这个浏览器页面）切页、填参数、点运行。每一步核对：切到了对的页面；页面输入框里的值 = 给的值和页面默认值；
页面上出了结果；返回的那句话 / 结果 JSON 里的关键数字 = 页面上显示的数字；超出常用范围的值照跑并提醒；
没法算的值不运行、页面不动；页面做不了的设置不在页面上做并写明原因。
只用测试里自己写的方程和模拟数据。
"""
from __future__ import annotations

import re

from drive_lib import agent_on, drive, result_json, tools_list, val, visible_tab
from g4_lib import api, rec  # noqa: F401 —— 夹具

P = "AI 操作-因果与神经网络"
EQ = "x1 = e1\nx2 = 0.7*x1 + e2\nx3 = 0.6*x2 + e3"          # 测试自己写的链式方程（不是页面模板）
TINY = {"task": "autoencoder", "window": 4, "layers": [{"type": "flatten"}, {"type": "dense", "units": 3},
                                                       {"type": "activation", "fn": "tanh"}]}


def num_in(pat, text):
    m = re.search(pat, text)
    return m.group(1) if m else None


def test_drive_model(ui, rec, console):
    page = ui.page
    agent_on(ui)
    # 页面刚打开：等窗口开始问服务器“有没有要做的事”（每秒一次）再调用，否则服务器认为窗口没打开、改在后台算
    page.wait_for_function("() => typeof AI_DRIVE !== 'undefined' && AI_DRIVE.running", timeout=30000)
    page.wait_for_timeout(2500)
    st = {}

    # ---------------------------------------------------------------- 因果数据集页：解析方程
    def s1():
        r = drive(ui, console, "causal_check", {"text": EQ})
        ui.check(r["ok"], f"causal_check 没成功：{r['text'][:400]}")
        ui.check(visible_tab(ui) == "tab-causal", f"应切到因果数据集页，实际 {visible_tab(ui)}")
        ui.check(val(ui, "#causalText") == EQ, f"方程框里应是给的方程，实际：{val(ui, '#causalText')!r}")
        kind = page.locator("#causalKind").inner_text()
        ui.check("3 个变量，2 条因果边" in kind and "静态 SEM" in kind, f"页面上的模型说明不对：{kind}")
        nodes = page.locator("#causalGraph [data-node]").count()
        ui.check(nodes == 3, f"因果图上应画出 3 个变量，实际 {nodes} 个")
        ui.check("3 个变量、2 条因果边，静态 SEM" in r["line"] and "生成顺序 x1 → x2 → x3" in r["line"], f"那句话不对：{r['line']}")
        return r["line"]
    rec.step(["AI操作-model-1"], P, "本机 AI 程序调用 causal_check，只给一段三个变量的链式方程",
             "切到因果数据集页，方程框里是这段方程，图上画出 3 个变量；那句话写明 3 个变量、2 条边、静态、生成顺序，和页面一致", s1, fatal=True)

    # ---------------------------------------------------------------- 在图上按改动更新
    def s2():
        edits = [{"op": "set_coef", "from": "x1", "to": "x2", "coef": 0.3}, {"op": "add_variable", "name": "x4"},
                 {"op": "add_edge", "from": "x3", "to": "x4", "coef": 0.9, "lag": 1}]
        r = drive(ui, console, "causal_check", {"text": EQ, "edits": edits})
        ui.check(r["ok"], f"按改动更新没成功：{r['text'][:400]}")
        txt = val(ui, "#causalText")
        ui.check("0.3*x1" in txt and re.search(r"x4 = .*0\.9\*x3\[t-1\]", txt) is not None,
                 f"方程框里应是改好的方程（x1→x2 系数 0.3，x4 = 0.9*x3[t-1] + …），实际：{txt!r}")
        kind = page.locator("#causalKind").inner_text()
        ui.check("4 个变量，3 条因果边" in kind and "动态 SEM" in kind, f"页面上的模型说明不对：{kind}")
        ui.check(page.locator("#causalGraph [data-node]").count() == 4, "因果图上应画出 4 个变量")
        ui.check("按改动更新了因果图：4 个变量、3 条因果边，动态 SEM（最大滞后 1 期）" in r["line"], f"那句话不对：{r['line']}")
        return r["line"]
    rec.step(["AI操作-model-2"], P, "causal_check 带 3 处改动：改 x1→x2 系数为 0.3、加变量 x4、加滞后 1 期的边 x3→x4（0.9）",
             "页面在图上按改动更新，方程框换成改好的方程，图上 4 个变量；那句话和页面的模型说明一致", s2)

    # ---------------------------------------------------------------- 实时预览
    def s3():
        r = drive(ui, console, "causal_preview", {"text": EQ, "n": 400, "fault": {"root": "x2", "delta": 3, "tau": 200}})
        ui.check(r["ok"], f"预览没成功：{r['text'][:400]}")
        ui.check(visible_tab(ui) == "tab-causal", f"应在因果数据集页，实际 {visible_tab(ui)}")
        got = {k: val(ui, "#" + k) for k in ("causalN", "causalSeed", "causalBurn", "causalRoot", "causalFtype", "causalDelta",
                                             "causalTau", "causalMode")}
        want = {"causalN": "400", "causalSeed": "1", "causalBurn": "200", "causalRoot": "x2", "causalFtype": "mean_shift",
                "causalDelta": "3", "causalTau": "200", "causalMode": "propagate"}
        ui.check(got == want, f"页面上填的参数不对：{got}，应为 {want}")
        ui.check(page.locator("#causalMoreFaults [data-fault]").count() == 0, "不应有多出来的故障栏")
        cap = page.locator("#causalPreview").inner_text()
        ui.check("预览 400 点，种子 1" in cap, f"预览图的标题应写 400 点、种子 1：{cap[:200]}")
        ui.check(page.locator("#causalPreview svg").count() >= 1 and page.locator("#causalPreview table").count() >= 1,
                 "预览里应有序列图和相关矩阵")
        order = page.locator("#causalOrder").inner_text()
        pg = num_in(r"受影响变量及开始时刻：(.+?)[。\n]", order)
        ln = num_in(r"受影响变量及开始时刻：(.+)$", r["line"])
        ui.check(pg is not None and pg == ln, f"受影响变量：页面上是 {pg}，那句话里是 {ln}")
        ui.check("根因 x2（均值偏移，τ=200）" in r["line"] and "预览了 400 点（种子 1，3 个变量，静态模型）" in r["line"],
                 f"那句话不对：{r['line']}")
        res = result_json(r["text"]) or {}
        ui.check(res.get("n") == 400 and (res.get("labels") or {}).get("roots") == ["x2"], f"结果 JSON 不对：{str(res)[:300]}")
        ui.check("随机种子 1" in r["text"] and "预热期 200" in r["text"] and "故障的故障方式 过程故障" in r["text"],
                 f"应写明用了哪些默认值：{r['text'][:400]}")
        return r["line"]
    rec.step(["AI操作-model-3"], P, "causal_preview：n=400、在 x2 上加 3σ 均值偏移、τ=200（种子、预热期、故障方式没说）",
             "页面上样本量 400、根因 x2、δ 3、τ 200，种子 1、预热 200、过程故障是默认值；预览出图和相关表；那句话的受影响变量和页面一致", s3)

    def s4():
        r = drive(ui, console, "causal_preview", {"text": EQ, "n": 5000})
        ui.check(not r["ok"] and "没法计算" in r["text"] and "2000" in r["text"], f"n=5000 应拒绝：{r['text'][:300]}")
        ui.check(val(ui, "#causalN") == "400", f"没法算时页面不应被改动：样本量框是 {val(ui, '#causalN')}")
        r2 = drive(ui, console, "causal_preview", {"text": EQ, "fault": {"root": "x2", "delta": 7}})
        ui.check(r2["ok"] and "超出常用范围" in r2["text"], f"δ=7 应照算并提醒：{r2['text'][:300]}")
        ui.check(val(ui, "#causalDelta") == "7" and val(ui, "#causalN") == "1000", "δ=7 应照填；样本量没说时回到页面默认 1000")
        return r["line"] + "｜" + r2["line"]
    rec.step(["AI操作-model-4"], P, "causal_preview：n=5000（预览最多 2000 点）；再用 δ=7（超出常用范围）",
             "n=5000 说明没法算、没有运行，页面不动；δ=7 照填照算并提醒，其余回到默认", s4)

    def s5():
        r = drive(ui, console, "causal_preview", {"text": EQ, "kind": "dynamic"})
        ui.check(not r["ok"] and "模型类型" in r["text"] and "没有在页面上运行" in r["text"], f"页面没有“模型类型”选项时应写明原因：{r['text'][:300]}")
        return r["line"]
    rec.step(["AI操作-model-5"], P, "causal_preview 要求把这段静态方程当动态模型算（页面上没有“模型类型”选项）",
             "不在页面上做，写明原因", s5)

    # ---------------------------------------------------------------- 生成数据集（两个故障）
    def s6():
        r = drive(ui, console, "causal_simulate", {
            "text": EQ, "n": 500, "seed": 3, "name": "模型组-因果数据",
            "fault": [{"root": "x1", "tau": 300}, {"root": "x3", "type": "variance_scale", "delta": 1, "tau": 350}]})
        ui.check(r["ok"], f"生成数据集没成功：{r['text'][:400]}")
        got = {k: val(ui, "#" + k) for k in ("causalN", "causalSeed", "causalRoot", "causalTau", "causalDelta", "causalName")}
        want = {"causalN": "500", "causalSeed": "3", "causalRoot": "x1", "causalTau": "300", "causalDelta": "2",
                "causalName": "模型组-因果数据"}
        ui.check(got == want, f"第 1 个故障和样本量填得不对：{got}，应为 {want}")
        extra = page.evaluate("""() => { const b = document.querySelector('#causalMoreFaults [data-fault]'); if (!b) return null;
            const s = b.dataset.fault, v = (i) => document.getElementById(i + s).value;
            return {root: v('causalRoot'), type: v('causalFtype'), delta: v('causalDelta'), tau: v('causalTau'),
                    n: document.querySelectorAll('#causalMoreFaults [data-fault]').length}; }""")
        ui.check(extra == {"root": "x3", "type": "variance_scale", "delta": "1", "tau": "350", "n": 1}, f"第 2 个故障栏不对：{extra}")
        ds = page.evaluate("() => DATASETS.find(d => d.name === '模型组-因果数据')")
        ui.check(ds is not None and ds["rows"] == 500 and ds["cols"] == 8 and "root_cause" in ds["columns"],
                 f"数据集应有 500 行 8 列（含 root_cause）：{ds and (ds['rows'], ds['cols'], ds['columns'])}")
        msg = page.locator("#causalMsg").inner_text()
        ui.check("模型组-因果数据" in msg and "500 行" in msg, f"页面上的消息不对：{msg}")
        ui.check("500 行 × 8 列" in r["line"] and "2 个故障，根因 x1（τ=300）、x3（τ=350）" in r["line"], f"那句话不对：{r['line']}")
        res = result_json(r["text"]) or {}
        ui.check((res.get("dataset") or {}).get("id") == (ds or {}).get("id"), "结果 JSON 里的数据集编号应是页面上新出现的那份")
        st["cds"] = (ds or {}).get("id")
        return r["line"]
    rec.step(["AI操作-model-6"], P, "causal_simulate：500 行、种子 3、两个故障（x1 均值偏移 τ=300 用默认 δ；x3 方差放大 δ=1 τ=350）",
             "页面上填好第 1 个故障、加一栏第 2 个故障，生成 500 行 × 8 列的数据集；那句话的行列数和根因与页面一致", s6)

    # ---------------------------------------------------------------- 神经网络结构页：检查结构
    def s7():
        r = drive(ui, console, "nn_check", {"arch": TINY, "p": 2})
        ui.check(r["ok"], f"nn_check 没成功：{r['text'][:400]}")
        ui.check(visible_tab(ui) == "tab-nn", f"应切到神经网络结构页，实际 {visible_tab(ui)}")
        got = {"p": val(ui, "#nnP"), "win": val(ui, "#nnWin"), "task": val(ui, "#nnTask"), "N": val(ui, "#nnNTrain"),
               "epochs": val(ui, "#nnEpochs"), "batch": val(ui, "#nnBatch")}
        want = {"p": "2", "win": "4", "task": "autoencoder", "N": "600", "epochs": "60", "batch": "64"}
        ui.check(got == want, f"页面上的设置不对：{got}，应为 {want}")
        info = page.evaluate("() => NN.info && {tp: NN.info.total_params, inp: NN.info.input_shape, n: NN.arch.layers.length}")
        ui.check(info and info["n"] == 3 and info["inp"] == [4, 2], f"页面上的结构不对：{info}")
        tp = info and info["tp"]
        ui.check(f"参数 {tp} 个" in r["line"] and "输入 (4, 2)" in r["line"], f"那句话里的参数个数应和页面一样（{tp}）：{r['line']}")
        sm = page.locator("#nnSum").inner_text()
        ui.check(f"{tp:,}" in sm if isinstance(tp, int) else False, f"页面摘要里应显示参数个数 {tp}：{sm}")
        ui.check(page.locator("#nnDiag svg").count() >= 1, "页面上应画出结构图")
        ui.check("训练样本 N 600" in r["text"], f"应写明训练样本 N 用了默认 600：{r['text'][:300]}")
        return r["line"]
    rec.step(["AI操作-model-7"], P, "nn_check：给一个 3 层的小自编码器（窗口 4）、2 个变量",
             "切到神经网络结构页，结构放上去、变量个数 2，训练样本、轮数、批量是默认值；那句话的参数个数和页面摘要一致", s7)

    # ---------------------------------------------------------------- 训练并校准（模拟过程）
    def s8():
        r = drive(ui, console, "nn_train", {
            "arch": TINY, "process": {"model": "iid"}, "fault": {"type": "mean_shift", "delta": 3, "tau": 41}, "length": 80,
            "target_arl0": 30, "budget": "fast", "train": {"epochs": 3, "n_train": 120, "batch": 32}}, timeout=900)
        ui.check(r["ok"], f"训练没成功：{r['text'][:500]}")
        ui.check(visible_tab(ui) == "tab-nn", f"应在神经网络结构页，实际 {visible_tab(ui)}")
        got = {k: val(ui, "#" + k) for k in ("nnSource", "nnModel", "nnP", "nnFault", "nnDelta", "nnTau", "nnLen", "nnTarget",
                                             "nnBudget", "nnEpochs", "nnNTrain", "nnBatch", "nnLr", "nnSeed", "nnSmooth")}
        want = {"nnSource": "simulate", "nnModel": "iid", "nnP": "1", "nnFault": "mean_shift", "nnDelta": "3", "nnTau": "41",
                "nnLen": "80", "nnTarget": "30", "nnBudget": "fast", "nnEpochs": "3", "nnNTrain": "120", "nnBatch": "32",
                "nnLr": "0.003", "nnSeed": "1", "nnSmooth": "1"}
        ui.check(got == want, f"页面上填的参数不对：{got}，应为 {want}")
        res = page.evaluate("() => NN.result && {h: NN.result.calibration.h, arl0: NN.result.calibration.arl0, "
                            "target: NN.result.calibration.target, arl1: NN.result.oc && NN.result.oc.arl1, fa: NN.result.path.first_alarm, "
                            "fb: NN.result.path.false_alarms_before_tau}")
        ui.check(res is not None, "页面上没有训练结果")
        if res:
            ui.check(f"控制限 h = {res['h']:.4f}" in r["line"], f"那句话的 h 应是页面上的 {res['h']:.4f}：{r['line']}")
            ui.check(f"验证 ARL₀ = {res['arl0']:.1f}（目标 30）" in r["line"], f"那句话的 ARL₀ 应是页面上的 {res['arl0']:.1f}：{r['line']}")
            ui.check(res["arl1"] is not None and f"失控 ARL₁ = {res['arl1']:.2f}" in r["line"], f"那句话的 ARL₁ 应是页面上的 {res['arl1']}：{r['line']}")
            if res["fa"]:
                ui.check(f"第 {res['fa']} 个点第一次报警" in r["line"], f"首次报警应是第 {res['fa']} 个点：{r['line']}")
            ui.check((f"故障开始前有 {res['fb']} 个点误报" in r["line"]) == bool(res["fb"]),
                     f"故障前误报应和页面一致（{res['fb']} 个）：{r['line']}")
            tab = page.locator("#nnResult").inner_text()
            ui.check(f"{res['h']:.4f}" in tab and f"{res['arl0']:.1f}" in tab, f"页面结果表里应显示 h 和 ARL₀：{tab[:300]}")
        ui.check("超出常用范围" in r["text"] and "目标 ARL₀ = 30" in r["text"], f"目标 ARL₀ = 30 应提醒超出常用范围：{r['text'][:400]}")
        ui.check("学习率 0.003" in r["text"], f"应写明学习率用了默认值：{r['text'][:400]}")
        st["nnres"] = res
        return r["line"]
    rec.step(["AI操作-model-8"], P, "nn_train：小网络、独立过程、3σ 均值偏移 τ=41、路径 80 点、目标 ARL₀ 30（超出常用范围）、快速档、3 轮",
             "页面照填（没说的学习率、种子、平滑是默认值）、训练校准出结果；那句话的 h、ARL₀、ARL₁、首次报警和页面一致；提醒 ARL₀ 超范围", s8)

    def s9():
        before = page.evaluate("() => NN.result && NN.result.calibration.h")
        r = drive(ui, console, "nn_train", {"arch": TINY, "budget": "fast", "train": {"epochs": 300}})
        ui.check(not r["ok"] and "没法计算" in r["text"] and "200 轮" in r["text"], f"快速档 300 轮应拒绝：{r['text'][:300]}")
        ui.check(val(ui, "#nnEpochs") == "3" and page.evaluate("() => NN.result && NN.result.calibration.h") == before,
                 "没法算时页面不应被改动")
        return r["line"]
    rec.step(["AI操作-model-9"], P, "nn_train：快速档要训练 300 轮（快速档最多 200 轮）", "说明没法算、没有运行，页面不动", s9)

    # ---------------------------------------------------------------- 训练并校准（数据集）
    def s10():
        made = api(ui, "/api/data/simulate", {"fault": {"type": "mean_shift", "delta": 2.5, "tau": 261}, "length": 320, "seed": 21,
                                              "name": "模型组-网络训练数据"})
        ds = made["json"]["dataset"]["id"]
        page.evaluate("async () => { if (typeof refreshDatasets === 'function') await refreshDatasets(); }")
        r = drive(ui, console, "nn_train", {"arch": TINY, "source": "dataset", "dataset": ds, "columns": ["x"], "phase1": 200,
                                            "budget": "fast", "train": {"epochs": 3}}, timeout=900)
        ui.check(r["ok"], f"用数据集训练没成功：{r['text'][:500]}")
        got = {"src": val(ui, "#nnSource"), "ds": val(ui, "#nnDs"), "ph1": val(ui, "#nnPhase1"), "frac": val(ui, "#nnFrac"),
               "cols": page.evaluate("() => [...document.getElementById('nnCols').selectedOptions].map(o => o.value)")}
        want = {"src": "dataset", "ds": ds, "ph1": "200", "frac": "0.7", "cols": ["x"]}
        ui.check(got == want, f"页面上填的参数不对：{got}，应为 {want}")
        res = page.evaluate("() => NN.result && {src: NN.result.source, h: NN.result.calibration.h, arl0: NN.result.calibration.arl0, "
                            "target: NN.result.calibration.target, fa: NN.result.path.first_alarm}")
        ui.check(res and res["src"] == "dataset" and res["target"] == 370, f"页面上的结果应是用数据集训练、目标 ARL₀ 默认 370：{res}")
        if res:
            ui.check(f"控制限 h = {res['h']:.4f}" in r["line"] and f"（目标 370）" in r["line"], f"那句话和页面结果不一致：{r['line']}")
            ui.check((f"第 {res['fa']} 个点第一次报警" in r["line"]) if res["fa"] else ("没有报警" in r["line"]),
                     f"首次报警应和页面一致（{res['fa']}）：{r['line']}")
        ui.check("370（单变量默认）" in r["text"], f"应写明目标 ARL₀ 用了单变量默认 370：{r['text'][:400]}")
        return r["line"]
    rec.step(["AI操作-model-10"], P, "nn_train：用模拟数据集的 x 列训练，第一阶段 200 行，快速档（目标 ARL₀ 没说）",
             "页面上选好数据集、列和第一阶段行数，目标留空按 370；那句话的 h、首次报警和页面一致", s10)

    # ---------------------------------------------------------------- 导出代码：不在页面上做
    def s11():
        names = tools_list(console)
        ui.check("nn_export_code" not in names and {"causal_check", "causal_preview", "causal_simulate", "nn_check", "nn_train"} <= set(names),
                 f"本机 AI 程序的工具列表不对：{names}")
        r = drive(ui, console, "nn_export_code", {"arch": TINY})
        ui.check(not r["ok"] and "没有开放" in r["text"], f"导出代码应不开放给本机 AI 程序：{r['text'][:200]}")
        return "工具列表含 5 个页面工具，不含 nn_export_code"
    rec.step(["AI操作-model-11"], P, "看本机 AI 程序的工具列表；调用 nn_export_code",
             "因果和网络的 5 个页面工具都开放；导出代码（页面上是下载文件，只在 AI 助手对话里后台生成）不开放", s11)
