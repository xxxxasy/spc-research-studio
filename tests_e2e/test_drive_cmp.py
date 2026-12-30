"""AI 操作页面（仿真与优化这一组，真实浏览器）：多图对比与故障定位、校准与偏移扫描、生成论文图、控制图优化设计。

本机 AI 程序按 MCP 协议调用页面工具（drive_lib.drive，和对话里走的是同一个 run_on_page），浏览器里的控制台窗口取走动作、
切到那一页、把参数填进页面上的输入框、点运行。每一步核对：切到了对的页；输入框里的值 = 给的值和页面默认值；
页面上出了结果；返回的那句话和结果 JSON 里的关键数字 = 页面上的数字（从页面上读，或读页面 JS 里的结果变量）。
另外测超出常用范围的提醒、没法算的值拒绝（页面上什么都没跑）、页面填不了的设置（不在页面上运行并写明原因）。

蒙特卡洛计算用小的目标 ARL₀、快速精度和马尔可夫链校准控制每步耗时。数据只用控制台自带的示例数据和因果模型模板。
"""
from __future__ import annotations

import math
import re

from drive_lib import agent_on, drive, result_json, val, visible_tab
from g4_lib import api, rec  # noqa: F401 —— 夹具

P = "AI 操作页面 · 仿真与优化"


def vfmt(v, d=3):
    """和 page_specs/g_cmp.py 的 _v 一样的写法（那句话里数字的写法）。"""
    if v is None:
        return "—"
    if isinstance(v, float):
        return f"{v:.{d}g}" if abs(v) < 10 ** d else f"{v:.0f}"
    return str(v)


def gfmt(v):
    return f"{v:g}" if isinstance(v, float) else str(v)


def nf(v, d=2):
    """simfigs.js 的 nf：画在图表里的数字。"""
    if v is None or not math.isfinite(v):
        return "—"
    return str(round(v)) if abs(v) >= 100 else f"{v:.{d}f}"


def checked(ui, sel):
    return ui.page.locator(sel).is_checked()


def opt_table(ui):
    """优化设计页“各方法找到的设计”那张表的文字（不含智能解读和注释里的数字）。"""
    return ui.page.evaluate("""() => { const t = [...document.querySelectorAll('#optOut table')].find(x => /满足约束/.test(x.textContent));
        return t ? [...t.querySelectorAll("td,th")].map(c => c.textContent.trim()).join(" | ") : ''; }""")


def test_drive_cmp(ui, rec, console):
    page = ui.page
    agent_on(ui)
    # 控制台窗口刚打开：等它开始向服务器问“有没有要在页面上做的事”（真实使用时窗口早就开着）
    for _ in range(60):
        if (api(ui, "/api/agent/status", {}).get("json") or {}).get("window_open"):
            break
        page.wait_for_timeout(500)
    st = {}

    # ---------------------------------------------------------------- 1. 控制图优化设计：统计设计
    def s1():
        r = drive(ui, console, "optimize_design", {"chart": "ewma", "delta": 0.5, "methods": ["ga", "grid"], "budget": 120})
        ui.check(r["ok"], f"调用失败：{r['text'][:400]}")
        ui.check(visible_tab(ui) == "tab-opt", f"应切到优化设计页，实际 {visible_tab(ui)}")
        got = {"问题": val(ui, "#optProblem"), "图": val(ui, "#optChart"), "δ": val(ui, "#optDelta"), "ARL0": val(ui, "#optArl0"),
               "预算": val(ui, "#optBudget"), "种子": val(ui, "#optSeed"), "偏移上限": val(ui, "#optDeltaHi")}
        want = {"问题": "statistical", "图": "ewma", "δ": "0.5", "ARL0": "370", "预算": "120", "种子": "1", "偏移上限": ""}
        ui.check(got == want, f"页面上填的参数不对：{got}，应为 {want}")
        ms = {m: checked(ui, f"#optM_{m}") for m in ("ga", "pso", "sa", "grid", "bo", "ga_gp", "pso_gp")}
        ui.check([m for m, on in ms.items() if on] == ["ga", "grid"], f"优化方法勾选不对：{ms}")
        ui.check(not checked(ui, "#optVerify"), "没要蒙特卡洛核对，勾选框应保持不勾")
        out = page.locator("#optOut")
        ui.check(out.locator("table").count() > 0 and out.locator("svg").count() > 0, "优化设计页上没有出结果表和图")
        j = result_json(r["text"]) or {}
        best = (j.get("best") or {}).get("x") or {}
        txt = opt_table(ui)
        ui.check(bool(txt), "页面上没有“各方法找到的设计”表")
        for n, v in best.items():
            ui.check(f"{v:.4f}" in txt, f"结果里 {n} = {v}，页面表里没有 {v:.4f}")
            ui.check(f"{n} = {vfmt(v, 5)}" in r["line"], f"那句话里没写 {n} = {vfmt(v, 5)}：{r['line']}")
        ui.check(f"ARL₁ = {vfmt(j['best']['arl1'], 5)}" in r["line"], f"那句话里 ARL₁ 不对：{r['line']}")
        ui.check("受控 ARL₀ 不低于 370" in r["text"] and "随机种子 1" in r["text"], f"没说明用了哪些默认值：{r['text'][:400]}")
        st["opt_line"] = r["line"]
        return r["line"]
    rec.step(["AI操作-cmp-1"], P, "本机 AI 程序：优化设计 EWMA、δ=0.5、遗传算法 + 网格、预算 120（ARL₀、种子不说）",
             "切到优化设计页，δ、方法、预算照填，ARL₀ 370、种子 1 用默认；页面出结果；那句话里的最优 λ、L 和 ARL₁ 与页面表格一致", s1)

    def s2():
        r = drive(ui, console, "optimize_design", {"chart": "cusum", "delta": 0.5, "methods": ["grid"], "budget": 80})
        ui.check(r["ok"], f"调用失败：{r['text'][:400]}")
        ui.check(val(ui, "#optChart") == "cusum", f"控制图应为 CUSUM：{val(ui, '#optChart')}")
        ui.check([m for m in ("ga", "pso", "sa", "grid", "bo") if checked(ui, f"#optM_{m}")] == ["grid"], "上一次勾的遗传算法应取消")
        j = result_json(r["text"]) or {}
        best = (j.get("best") or {}).get("x") or {}
        txt = opt_table(ui)
        for n, v in best.items():   # 计算用的 h 是 4 位小数：表里应原样显示（页面说“表中的参数就是计算用的参数”）
            ui.check(f"{v:.4f}" in txt, f"CUSUM 统计设计：结果 {n} = {v:.4f}，页面表里显示的不是这个值（{n} 只显示到 {v:.3f}？）")
        return r["line"]
    rec.step(["AI操作-cmp-2"], P, "本机 AI 程序：优化设计 CUSUM、δ=0.5、只用网格、预算 80",
             "切到优化设计页照填；页面表里的 k、h 和交给 AI 的最优设计一样（按计算用的 4 位小数显示）", s2)

    def s3():
        r = drive(ui, console, "optimize_design", {"problem": "economic", "params": {"C1": 120}, "methods": ["ga", "grid"], "budget": 100})
        ui.check(r["ok"], f"调用失败：{r['text'][:400]}")
        got = {"问题": val(ui, "#optProblem"), "图": val(ui, "#optEconChart"), "C1": val(ui, "#optE_C1"), "θ": val(ui, "#optE_theta"),
               "C0": val(ui, "#optE_C0"), "n 上限": val(ui, "#optNmax"), "预算": val(ui, "#optBudget")}
        want = {"问题": "economic", "图": "xbar", "C1": "120", "θ": "0.05", "C0": "10", "n 上限": "30", "预算": "100"}
        ui.check(got == want, f"经济设计填的参数不对：{got}，应为 {want}")
        j = result_json(r["text"]) or {}
        x = (j.get("best") or {}).get("x") or {}
        txt = opt_table(ui)
        ui.check(x and str(x["n"]) in txt and f"{x['h']:.3f}" in txt and f"{x['L']:.4f}" in txt, f"页面表里没有最优设计 {x}")
        ui.check(f"n = {x.get('n')}" in r["line"] and "每小时期望费用" in r["line"], f"那句话不对：{r['line']}")
        ui.check("theta=0.05" in r["text"], f"没说明其余费用参数用了页面默认值：{r['text'][:500]}")
        return r["line"]
    rec.step(["AI操作-cmp-3"], P, "本机 AI 程序：X̄ 图经济设计，只说 C1=120",
             "切到经济设计，C1 填 120，其余费用参数是页面上的默认值；页面表里的 n、h、L 和那句话一致", s3)

    def s4():
        before = val(ui, "#optDelta")
        r = drive(ui, console, "optimize_design", {"delta": 6})
        ui.check(not r["ok"] and "没法计算" in r["text"] and "没有运行" in r["text"], f"δ=6 应拒绝并说明：{r['text'][:300]}")
        ui.check(val(ui, "#optDelta") == before and val(ui, "#optProblem") == "economic", "没法算的值不应改动页面")
        return r["text"].split("\n")[0]
    rec.step(["AI操作-cmp-4"], P, "本机 AI 程序：优化设计 δ=6", "说明 δ 须在 [0.05, 5] 内、没有运行，页面不动", s4)

    # ---------------------------------------------------------------- 2. 校准与偏移扫描
    def s5():
        r = drive(ui, console, "arl_sweep", {"charts": [{"type": "ewma", "lambda": 0.2}, {"type": "cusum", "k": 0.75}],
                                             "fault": {"type": "mean_shift"}, "method": "markov_chain", "precision": "fast",
                                             "target_arl0": 200, "grid": {"start": 0, "stop": 2, "step": 0.5}})
        ui.check(r["ok"], f"调用失败：{r['text'][:400]}")
        ui.check(visible_tab(ui) == "tab-sweep", f"应切到校准与偏移扫描页，实际 {visible_tab(ui)}")
        got = {"目标": val(ui, "#swTarget"), "容差": val(ui, "#swTol"), "方法": val(ui, "#swMethod"), "精度": val(ui, "#swPrecision"),
               "起点": val(ui, "#swStart"), "终点": val(ui, "#swStop"), "步长": val(ui, "#swStep"), "故障": val(ui, "#swFault"),
               "起点τ": val(ui, "#swTau"), "共用故障": val(ui, "#ftype"), "种子": val(ui, "#seed"), "p": val(ui, "#dim")}
        want = {"目标": "200", "容差": "5", "方法": "markov_chain", "精度": "fast", "起点": "0", "终点": "2", "步长": "0.5",
                "故障": "sim", "起点τ": "1", "共用故障": "mean_shift", "种子": "20261212", "p": "1"}
        ui.check(got == want, f"页面上填的参数不对：{got}，应为 {want}")
        rows = page.evaluate("() => readCharts(false)")
        ui.check(len(rows) == 2 and rows[0]["type"] == "ewma" and abs(rows[0]["lambda"] - 0.2) < 1e-9 and rows[1]["type"] == "cusum"
                 and abs(rows[1]["k"] - 0.75) < 1e-9, f"控制图一栏不对：{rows}")
        ui.check(page.locator("#swOut table").count() >= 2 and page.locator("#swOut svg").count() >= 1, "扫描页上没有出表和曲线")
        last = page.evaluate("() => ({ deltas: sweepLast.deltas, charts: sweepLast.charts.map(c => ({ name: c.display || c.name, h: c.h, "
                             "arl0: c.calibration.arl0, rows: c.rows.map(x => x.arl) })), best: sweepLast.best })")
        j = result_json(r["text"]) or {}
        ui.check(j.get("deltas") == last["deltas"] == [0, 0.5, 1, 1.5, 2], f"偏移量不对：结果 {j.get('deltas')}，页面 {last['deltas']}")
        for c, pc in zip(j.get("charts") or [], last["charts"]):
            ui.check(c["h"] == pc["h"] and c["validated_arl0"] == pc["arl0"], f"{pc['name']}：结果 h={c['h']} ARL₀={c['validated_arl0']}，页面 h={pc['h']} ARL₀={pc['arl0']}")
            ui.check(f"{pc['name']} h={vfmt(pc['h'], 4)}、验证 ARL₀ {vfmt(pc['arl0'], 4)}" in r["line"], f"那句话里 {pc['name']} 的数字不对：{r['line']}")
        jb = last["deltas"].index(1)
        b = last["best"][jb]["best"]
        disp = {x["name"]: x["display"] for x in page.evaluate("() => sweepLast.charts.map(c => ({display: c.display || c.name, name: c.name}))")}
        bc = next(c for c in last["charts"] if c["name"] == disp.get(b, b))
        ui.check(f"δ=1 时 ARL 最小的是 {bc['name']}（{vfmt(bc['rows'][jb])}）" in r["line"], f"那句话里 δ=1 最快的图不对：{r['line']}（页面上是 {bc['name']} {bc['rows'][jb]}）")
        ui.check("校准相对容差" in r["text"] and "随机种子 20261212" in r["text"], f"没说明默认值：{r['text'][:500]}")
        st["sweep_line"] = r["line"]
        return r["line"]
    rec.step(["AI操作-cmp-5"], P, "本机 AI 程序：偏移扫描 EWMA λ=0.2 + CUSUM k=0.75，马尔可夫链、快速、ARL₀ 200、δ 0–2 步长 0.5",
             "切到校准与偏移扫描页照填（容差 5%、种子、τ=1 用默认）；页面出表和曲线；各图 h、验证 ARL₀、δ=1 最快的图和页面结果一致", s5)

    def s6():
        r = drive(ui, console, "arl_sweep", {"charts": [{"type": "ewma", "lambda": 0.1}], "fault": {"type": "mean_shift"},
                                             "method": "markov_chain", "precision": "fast", "target_arl0": 150, "rel_tol": 0.2,
                                             "deltas": [0.5, 1, 1.5]})
        ui.check(r["ok"], f"调用失败：{r['text'][:400]}")
        ui.check("超出常用范围" in r["text"] and "相对容差" in r["text"], f"应提醒容差 0.2 超出常用范围：{r['text'][:400]}")
        got = (val(ui, "#swTol"), val(ui, "#swStart"), val(ui, "#swStop"), val(ui, "#swStep"))
        ui.check(got == ("20", "0.5", "1.5", "0.5"), f"容差和偏移网格应为 20、0.5、1.5、0.5：{got}")
        ds = page.evaluate("() => sweepLast.deltas")
        ui.check(ds == [0, 0.5, 1, 1.5], f"页面扫描的偏移量应为 0、0.5、1、1.5：{ds}")
        ui.check(len(page.evaluate("() => readCharts(false)")) == 1, "上一次的两张图应换成这次的一张")
        return r["line"]
    rec.step(["AI操作-cmp-6"], P, "本机 AI 程序：偏移扫描，容差 0.2（超出常用 0.01–0.1），偏移量列 0.5、1、1.5",
             "照 20% 跑并提醒一句；等间隔的偏移量填成起点 0.5、终点 1.5、步长 0.5", s6)

    def s7():
        before = page.evaluate("() => sweepLast && sweepLast.target_arl0")
        r = drive(ui, console, "arl_sweep", {"charts": [{"type": "ewma"}], "fault": {"type": "mean_shift"}, "target_arl0": 5})
        ui.check(not r["ok"] and "没法计算" in r["text"], f"ARL₀=5 应拒绝：{r['text'][:300]}")
        r2 = drive(ui, console, "arl_sweep", {"charts": [{"type": "ewma"}], "fault": {"type": "mean_shift"}, "deltas": [0.5, 1, 3]})
        ui.check(not r2["ok"] and "没有在页面上运行" in r2["text"] and "等间隔" in r2["text"], f"不等间隔的偏移量应说明页面填不了：{r2['text'][:300]}")
        ui.check(page.evaluate("() => sweepLast && sweepLast.target_arl0") == before and val(ui, "#swTarget") == "150", "页面上不应重新跑")
        return r["text"].split("\n")[0] + "｜" + r2["text"].split("\n")[0]
    rec.step(["AI操作-cmp-7"], P, "本机 AI 程序：偏移扫描目标 ARL₀=5；再要不等间隔的偏移量 0.5、1、3",
             "ARL₀=5 说明没法算、不运行；不等间隔的偏移量说明页面只能填起点、终点、步长，没有在页面上运行；页面不动", s7)

    # ---------------------------------------------------------------- 3. 多图对比与故障定位
    def s8():
        r = drive(ui, console, "compare_charts", {"charts": [{"type": "ewma", "lambda": 0.2}, {"type": "shewhart"}], "target_arl0": 100,
                                                  "fault": {"type": "mean_shift", "deltas": [1, 2]}})
        ui.check(r["ok"], f"调用失败：{r['text'][:400]}")
        ui.check(visible_tab(ui) == "tab-cmp", f"应切到多图对比页，实际 {visible_tab(ui)}")
        got = {"方式": val(ui, "#cmpMode"), "过程": val(ui, "#cmpProc"), "偏移量": val(ui, "#cmpDeltas"), "窗口": val(ui, "#cmpWindow"),
               "精度": val(ui, "#cmpPrec"), "τ": val(ui, "#tau"), "目标": val(ui, "#target"), "种子": val(ui, "#seed")}
        want = {"方式": "simulation", "过程": "sim", "偏移量": "1, 2", "窗口": "10", "精度": "fast", "τ": "100", "目标": "100",
                "种子": "20261212"}
        ui.check(got == want, f"页面上填的参数不对：{got}，应为 {want}")
        ui.check(page.locator("#cmpOut table").count() >= 1 and page.locator("#cmpOut svg").count() >= 1, "对比页上没有出表和图")
        last = page.evaluate("() => ({ tau: cmpLast.tau, metric: cmpLast.metric, res: cmpLast.results.map(x => ({ name: x.display || x.name, "
                             "raw: x.name, arl0: x.arl0, oc: x.oc.map(o => o[cmpLast.metric]) })), best: cmpLast.best })")
        j = result_json(r["text"]) or {}
        ui.check(last["tau"] == 100 and last["metric"] == "ced", f"默认 τ=100 时应按 CED 比较：{last['tau']} {last['metric']}")
        for x, px in zip(j.get("results") or [], last["res"]):
            ui.check(x["arl0"] == px["arl0"], f"{px['name']}：结果 ARL₀ {x['arl0']}，页面 {px['arl0']}")
            ui.check(f"{px['name']} {vfmt(px['arl0'], 4)}" in r["line"], f"那句话里 {px['name']} 的验证 ARL₀ 不对：{r['line']}")
        for k, b in enumerate(last["best"]):
            if not b["best"]:
                continue
            px = next(x for x in last["res"] if x["raw"] == b["best"])
            ui.check(f"δ={gfmt(b['delta'])} 时最快的是 {px['name']}（CED {vfmt(px['oc'][k])}）" in r["line"],
                     f"那句话里 δ={b['delta']} 最快的图不对：{r['line']}（页面上是 {px['name']} {px['oc'][k]}）")
        ui.check("故障从第几个点开始 τ 100" in r["text"] and "检出窗口" in r["text"], f"没说明 τ、检出窗口用了默认值：{r['text'][:500]}")
        return r["line"]
    rec.step(["AI操作-cmp-8"], P, "本机 AI 程序：蒙特卡洛对比 EWMA λ=0.2 和 Shewhart，目标 ARL₀ 100，偏移 1、2",
             "切到多图对比页，蒙特卡洛方式照填，τ=100、窗口 10、快速精度用默认；页面出表和图；各图验证 ARL₀、各偏移最快的图和页面结果一致", s8)

    def s9():
        dl = page.evaluate("() => (typeof DATASETS !== 'undefined' ? DATASETS : []).map(d => ({ id: d.id, name: d.name }))")
        ds = next((d["id"] for d in dl if str(d["name"]).startswith("示例（模拟）：三变量过程")), None)
        ui.check(ds is not None, "没有控制台自带的示例数据“三变量过程，带故障标签”")
        r = drive(ui, console, "compare_charts", {"mode": "labeled", "dataset": ds, "columns": ["temperature"], "label": "fault",
                                                  "normal": "0", "target_arl0": 100,
                                                  "charts": [{"type": "ewma", "lambda": 0.2}, {"type": "cusum"}]})
        ui.check(r["ok"], f"调用失败：{r['text'][:400]}")
        got = {"方式": val(ui, "#cmpMode"), "数据集": val(ui, "#cmpDs"), "标签": val(ui, "#cmpLabel"), "正常": val(ui, "#cmpNormal"),
               "目标": val(ui, "#cmpTarget"), "校准": val(ui, "#cmpCalib"), "第一阶段": val(ui, "#cmpPhase1"), "故障变量": val(ui, "#cmpCause")}
        want = {"方式": "labeled", "数据集": ds, "标签": "fault", "正常": "0", "目标": "100", "校准": "simulated", "第一阶段": "",
                "故障变量": "cause"}
        ui.check(got == want, f"页面上填的参数不对：{got}，应为 {want}")
        cols = page.evaluate("() => [...document.getElementById('cmpCols').selectedOptions].map(o => o.value)")
        ui.check(cols == ["temperature"], f"监控列应只有 temperature：{cols}")
        ui.check(page.locator("#cmpOut svg").count() >= 2 and page.locator("#cmpOut table").count() >= 1, "页面上没有画出统计量图和结果表")
        last = page.evaluate("() => ({ phase1: cmpLast.phase1, nseg: cmpLast.n_segments, res: cmpLast.results.map(x => ({ name: x.display || x.name, "
                             "det: x.segments_detected, n: x.n_segments, fa: x.false_alarms, md: x.mean_delay })) })")
        for x in last["res"]:
            ui.check(f"{x['name']} 检出 {x['det']}/{x['n']} 段" in r["line"] and f"误报 {x['fa']} 次" in r["line"],
                     f"那句话里 {x['name']} 的检出、误报和页面不一致：{r['line']}（页面 {x}）")
        ui.check(f"第一阶段 {last['phase1']} 行，{last['nseg']} 段故障" in r["line"], f"那句话里第一阶段、故障段数不对：{r['line']}")
        return r["line"]
    rec.step(["AI操作-cmp-9"], P, "本机 AI 程序：带故障标签的对比（示例三变量数据，只监控 temperature，标签 fault，正常 0，ARL₀ 100）",
             "切到“带故障标签的数据集”，数据集、列、标签照填，故障变量列按页面自动挑的 cause；页面出图和表；每张图检出段数、误报次数和页面一致", s9)

    def s10():
        tpl = next(t for t in api(ui, "/api/causal/templates", {})["json"]["templates"] if t["key"] == "chain")
        r = drive(ui, console, "compare_charts", {"causal": {"text": tpl["text"], "columns": ["x2", "x3"]}, "fault": {"root": "x2", "deltas": [1.5]},
                                                  "charts": [{"type": "library", "method": "hotelling_t2"}], "target_arl0": 100})
        ui.check(r["ok"], f"调用失败：{r['text'][:400]}")
        got = {"过程": val(ui, "#cmpProc"), "模型": val(ui, "#cmpCsModel"), "根因": val(ui, "#cmpCsRoot"), "τ": val(ui, "#cmpCsTau"),
               "方式": val(ui, "#cmpCsMode"), "故障": val(ui, "#cmpCsType"), "偏移量": val(ui, "#cmpDeltas"), "p": val(ui, "#dim")}
        want = {"过程": "causal", "模型": "tpl:chain", "根因": "x2", "τ": "1", "方式": "propagate", "故障": "mean_shift", "偏移量": "1.5", "p": "2"}
        ui.check(got == want, f"页面上填的参数不对：{got}，应为 {want}")
        cols = page.evaluate("() => [...document.getElementById('cmpCsCols').selectedOptions].map(o => o.value)")
        ui.check(cols == ["x2", "x3"], f"监控的变量应为 x2、x3：{cols}")
        last = page.evaluate("() => cmpLast.results.map(x => ({ name: x.display || x.name, arl0: x.arl0, v: x.oc[0][cmpLast.metric] }))")
        ui.check(len(last) == 1 and f"{last[0]['name']} {vfmt(last[0]['arl0'], 4)}" in r["line"], f"那句话里的验证 ARL₀ 和页面不一致：{r['line']}（页面 {last}）")
        ui.check("故障加在 x2 上" in r["line"] and f"（ARL₁ {vfmt(last[0]['v'])}）" in r["line"], f"那句话里根因、ARL₁ 不对：{r['line']}")
        return r["line"]
    rec.step(["AI操作-cmp-10"], P, "本机 AI 程序：用因果模型模板“链式”当过程，监控 x2、x3，故障加在 x2，Hotelling T²",
             "对比页切到因果模型，选中“链式”模板，变量、根因照填，τ=1、过程故障用默认；那句话里的验证 ARL₀、ARL₁ 和页面一致", s10)

    def s11():
        r = drive(ui, console, "compare_charts", {"causal": {"text": "x1 = e1\nx2 = 0.7*x1 + e2"}, "fault": {"root": "x1"},
                                                  "charts": [{"type": "library", "method": "hotelling_t2"}]})
        ui.check(not r["ok"] and "没有在页面上运行" in r["text"] and "模板" in r["text"], f"不在页面上的因果模型应写明原因：{r['text'][:300]}")
        return r["text"].split("\n")[0]
    rec.step(["AI操作-cmp-11"], P, "本机 AI 程序：对比时给一段页面上没有的结构方程",
             "不在页面上运行，写明页面上的因果模型只能从模板、因果数据集页的模型或带模型的数据集里选", s11)

    # ---------------------------------------------------------------- 4. 生成论文图
    def s12():
        reuse0 = page.evaluate("() => { const r = document.getElementById('sfReuse'); return r ? r.checked : null; }")
        r = drive(ui, console, "sim_figures", {"charts": [{"type": "ewma", "lambda": 0.2}, {"type": "cusum"}], "target_arl0": 100,
                                               "figures": ["arl", "tuning"], "deltas": [0.5, 1, 2], "fault": {"type": "mean_shift", "tau": 1}})
        ui.check(r["ok"], f"调用失败：{r['text'][:400]}")
        ui.check(visible_tab(ui) == "tab-sim", f"应切到单条路径与 ARL 页，实际 {visible_tab(ui)}")
        ticks = page.evaluate("() => [...document.querySelectorAll('#simFigsPanel input[data-sf]')].filter(x => x.checked).map(x => x.dataset.sf)")
        ui.check(ticks == ["arl", "table", "tuning"], f"要做的图勾选不对：{ticks}")
        got = {"偏移量": val(ui, "#sfDeltas"), "精度": val(ui, "#sfPrec"), "调参": val(ui, "#sfTune"), "τ": val(ui, "#tau"), "目标": val(ui, "#target"),
               "p": val(ui, "#dim")}
        want = {"偏移量": "0.5, 1, 2", "精度": "fast", "调参": "lambda", "τ": "1", "目标": "100", "p": "1"}
        ui.check(got == want, f"页面上填的参数不对：{got}，应为 {want}")
        ui.check(page.evaluate("() => document.getElementById('sfReuse').checked") == reuse0, "“复用已有结果”应放回原来的选择")
        figs = page.locator("#sfOut .figure").count()
        ui.check(figs >= 3, f"应画出 ARL 曲线、结果表、调参曲线，实际 {figs} 张图")
        j = result_json(r["text"]) or {}
        tbl = page.evaluate("() => { const f = [...document.querySelectorAll('#sfOut .sf-cell')].find(c => /结果表|Results table/.test(c.innerText)); "
                            "return f ? [...f.querySelectorAll('svg text')].map(t => t.textContent).join(' | ') : ''; }")
        for c in (j.get("arl") or {}).get("charts") or []:
            for row in c["rows"]:
                v = row.get("arl")
                ui.check(nf(v, 2 if v < 10 else 1) in tbl, f"结果里 {c['name']} δ={row['delta']} 的 ARL {v}，页面结果表里没有 {nf(v, 2 if v < 10 else 1)}")
        for b in j.get("tuning_best") or []:
            ui.check(f"δ={gfmt(b['delta'])} 时 λ={gfmt(b['value'])}" in r["line"], f"那句话里调参曲线的最优 λ 不对：{r['line']}")
        ui.check("作图精度 快速" in r["text"], f"没说明作图精度用了默认的快速：{r['text'][:500]}")
        return r["line"]
    rec.step(["AI操作-cmp-12"], P, "本机 AI 程序：生成论文图（ARL 曲线 + 调参曲线），EWMA λ=0.2、CUSUM，ARL₀ 100，偏移 0.5、1、2，τ=1",
             "切到单条路径与 ARL 页，“生成论文图”面板照勾、照填，精度用默认快速；画出 ARL 曲线、结果表、调参曲线；结果表里的数字和交给 AI 的结果一致；"
             "“复用已有结果”放回原样", s12)

    def s13():
        r = drive(ui, console, "sim_figures", {"charts": [{"type": "ewma"}], "figures": ["heatmap"], "heatmap": {"mode": "k_delta", "values": [0.5, 1]}})
        ui.check(not r["ok"] and "没有在页面上运行" in r["text"] and "热图" in r["text"], f"自定义热图网格应写明页面填不了：{r['text'][:300]}")
        return r["text"].split("\n")[0]
    rec.step(["AI操作-cmp-13"], P, "本机 AI 程序：论文图里要自定义热图的格点",
             "不在页面上运行，写明论文图页的热图只能选两个参数，没有自定义网格的输入框", s13)

    rec.untested(["AI操作-cmp-14"], P, "精度“标准 / 精细”、目标 ARL₀ 370 的完整蒙特卡洛对比和扫描",
                 "云端测试里每步要几分钟到几十分钟；参数核对与快速精度相同（单元测试测了三档精度的换算和核对）")
