"""AI 操作页面（数据组，真实浏览器）：“数据”页和“案例应用 → 真实数据集”页。

按本机 AI 程序的方式（MCP 协议，drive_lib.drive）调用页面工具，和对话里走同一个 run_on_page。每一步核对三样：
切到了对的页面、页面上输入框里的值 = 要求的值和页面默认值、页面上出了结果；返回的那句话 / 结果 JSON 里的关键数字
= 页面上显示的数字（从页面上读，或读页面 JS 里的结果变量）。另测超范围提醒（warn）、没法算拒绝（hard，页面上什么都没跑）、
页面上没有的设置改在后台算并写明。数据只用模拟数据和控制台自带的内置实测数据。
"""
from __future__ import annotations

import re
import time

from drive_lib import agent_on, drive, result_json, val, visible_tab
from g4_lib import api, rec  # noqa: F401 —— rec 是夹具

P = "AI 操作页面（数据组）"


def ds_by_name(ui, name):
    return ui.page.evaluate("(n) => (DATASETS.find(d => d.name === n) || null)", name)


def ds_ids(ui):
    return set(ui.page.evaluate("() => DATASETS.map(d => d.id)"))


def first_alarm_in(text):
    m = re.search(r"第 (\S+?) 个点第一次报警", text)
    return m.group(1) if m else None


def wait_window(ui, seconds=30):
    """等控制台窗口（这个浏览器页面）开始取动作：页面载入后约 1 秒才第一次问服务器有没有要做的事。"""
    t0 = time.time()
    while time.time() - t0 < seconds:
        r = api(ui, "/api/agent/status", {})
        if (r.get("json") or {}).get("window_open"):
            return True
        ui.page.wait_for_timeout(300)
    return False


def test_drive_data(ui, rec, console):
    page = ui.page
    agent_on(ui)
    assert wait_window(ui), "控制台窗口一直没有开始取动作"
    made = api(ui, "/api/data/simulate", {"process": {"dim": 3, "corr": 0.4}, "fault": {"type": "mean_shift", "delta": 2, "tau": 81},
                                          "length": 160, "seed": 21, "name": "AI数据组-多元"})
    assert made["status"] == 200, made
    mv = made["json"]["dataset"]["id"]
    page.evaluate("async () => { if (typeof refreshDatasets === 'function') await refreshDatasets(); }")
    st = {"made": [mv]}

    def remember(name):
        d = ds_by_name(ui, name)
        if d:
            st["made"].append(d["id"])
        return d

    # ---------------------------------------------------------------- 1. 生成模拟数据：生成器自己的设置
    def s1():
        r = drive(ui, console, "simulate_dataset", {"length": 180, "fault": {"type": "sd_scale", "delta": 1, "tau": 91}, "seed": 5,
                                                    "name": "AI数据组-单变量"})
        ui.check(r["ok"], f"应在页面上生成：{r['text'][:400]}")
        ui.check(visible_tab(ui) == "tab-data", f"应切到数据页，实际 {visible_tab(ui)}")
        got = {k: val(ui, "#" + k) for k in ("simProc", "simFault", "simDelta", "simTau", "simLen", "simMean", "simSd", "simSeed")}
        want = {"simProc": "own", "simFault": "sd_scale", "simDelta": "1", "simTau": "91", "simLen": "180", "simMean": "0",
                "simSd": "1", "simSeed": "5"}
        ui.check(got == want, f"生成器上填的参数不对：{got}，应为 {want}")
        d = remember("AI数据组-单变量")
        ui.check(d is not None and d["rows"] == 180, f"应生成 180 行的数据集，实际 {d and d['rows']}")
        ui.check("180 行" in r["line"] and "标准差放大 1σ，从第 91 行开始" in r["line"], f"那句话不对：{r['line']}")
        ui.check("均值 0" in r["text"] and "标准差 1" in r["text"], f"没说明用了哪些默认值：{r['text'][:300]}")
        j = result_json(r["text"]) or {}
        ui.check((j.get("dataset") or {}).get("rows") == 180, f"结果 JSON 的行数不对：{j.get('dataset')}")
        return r["line"]
    rec.step(["AI操作-data-1"], P, "让 AI 生成 180 行、第 91 行起标准差放大的数据（种子 5）",
             "切到数据页，生成器“过程”为自己的独立正态、故障照填，均值 0、标准差 1 用默认；生成 180 行；那句话和页面一致", s1)

    # ---------------------------------------------------------------- 2. 生成模拟数据：AR(1) + t 噪声 + 周期波动（填在“单条路径与 ARL”页）
    def s2():
        r = drive(ui, console, "simulate_dataset", {"process": {"model": "ar1", "phi": 0.6, "noise": "t"},
                                                    "fault": {"type": "cyclic", "delta": 1.5}, "length": 150,
                                                    "name": "AI数据组-AR1周期"})
        ui.check(r["ok"], f"应在页面上生成：{r['text'][:400]}")
        ui.check(visible_tab(ui) == "tab-data", f"应停在数据页，实际 {visible_tab(ui)}")
        got = {k: val(ui, "#" + k) for k in ("simProc", "simFault", "model", "phi", "noise", "df", "ftype", "delta", "tau", "simLen")}
        want = {"simProc": "simpage", "simFault": "simpage", "model": "ar1", "phi": "0.6", "noise": "t", "df": "5",
                "ftype": "cyclic", "delta": "1.5", "tau": "100", "simLen": "150"}
        ui.check(got == want, f"页面上填的参数不对：{got}，应为 {want}")
        per = page.evaluate("() => { const n = document.querySelector('#faultExtra [data-fkey=\"period\"]'); return n ? n.value : null; }")
        ui.check(per == "20", f"周期波动的周期应是页面默认 20，实际 {per}")
        d = remember("AI数据组-AR1周期")
        ui.check(d is not None and d["rows"] == 150, f"应生成 150 行的数据集：{d and d['rows']}")
        gs = ((d or {}).get("meta") or {}).get("generator_settings") or {}
        ui.check("φ = 0.6" in str(gs.get("process_zh")) and "周期波动" in str(gs.get("fault_zh")), f"数据集记下的生成参数不对：{gs}")
        ui.check("φ = 0.6" in r["line"] and "周期波动" in r["line"] and "从第 100 行开始" in r["line"], f"那句话不对：{r['line']}")
        ui.check("单条路径与 ARL" in r["line"], f"应写明过程和故障填在“单条路径与 ARL”页上：{r['line']}")
        ui.check("t 分布自由度 5" in r["text"] and "（“单条路径与 ARL”页） 100" in r["text"], f"没说明默认值：{r['text'][:500]}")
        box = page.locator("#simDsSettings").inner_text()
        ui.check("φ = 0.6" in box, f"生成器下方列出的生成参数里没有 φ = 0.6：{box}")
        return r["line"]
    rec.step(["AI操作-data-2"], P, "让 AI 生成 AR(1) φ=0.6、t 噪声、周期波动 δ=1.5 的数据（150 行）",
             "生成器“过程”“故障”都选“沿用”，在“单条路径与 ARL”页填 φ、噪声、故障，没说的用那一页默认（自由度 5、τ 100、周期 20）；生成 150 行", s2)

    def s2b():
        r = drive(ui, console, "simulate_dataset", {"process": {"dim": 3}, "fault": {"type": "mean_shift", "delta": 1.5}, "length": 120,
                                                    "seed": 9, "name": "AI数据组-三元"})
        ui.check(r["ok"], f"应在页面上生成：{r['text'][:400]}")
        got = {k: val(ui, "#" + k) for k in ("simProc", "simFault", "dim", "corr", "corr_type", "shift_dir", "model", "noise",
                                              "simDelta", "simTau")}
        want = {"simProc": "simpage", "simFault": "mean_shift", "dim": "3", "corr": "0.5", "corr_type": "equi", "shift_dir": "first",
                "model": "iid", "noise": "normal", "simDelta": "1.5", "simTau": "101"}
        ui.check(got == want, f"页面上填的参数不对：{got}，应为 {want}")
        d = remember("AI数据组-三元")
        ui.check(d is not None and d["columns"] == ["t", "x1", "x2", "x3"] and d["rows"] == 120, f"应生成 t、x1–x3 共 120 行：{d}")
        ui.check("3 个变量 x1–x3" in r["line"] and "均值阶跃偏移 1.5σ，从第 101 行开始" in r["line"], f"那句话不对：{r['line']}")
        ui.check("；过程按生成器上" in r["line"], f"应写明只有过程填在“单条路径与 ARL”页上：{r['line']}")
        return r["line"]
    rec.step(["AI操作-data-2b"], P, "让 AI 生成 3 个变量、均值偏移 1.5σ 的多元数据（120 行）",
             "过程选“沿用”，在“单条路径与 ARL”页填变量个数 3（相关系数等用那一页默认）；故障用生成器自己的（τ 默认 101）；生成 x1–x3", s2b)

    # ---------------------------------------------------------------- 3. 没法算：不运行
    def s3():
        n0 = len(ds_ids(ui))
        before = val(ui, "#simLen")
        r = drive(ui, console, "simulate_dataset", {"process": {"model": "ar1", "phi": 1.2}, "length": 120})
        ui.check(not r["ok"] and "没法计算" in r["text"] and "没有运行" in r["text"], f"φ=1.2 应说明没法算、不运行：{r['text'][:300]}")
        ui.check(len(ds_ids(ui)) == n0 and val(ui, "#simLen") == before, "没法算时页面不应生成数据、不应改输入框")
        return r["text"][:200]
    rec.step(["AI操作-data-3"], P, "让 AI 用 φ=1.2 生成 AR(1) 数据", "说明 φ 须在 [-0.99, 0.99] 内、没有运行；页面不动", s3)

    # ---------------------------------------------------------------- 4. 整理：按固定大小加子组列（超出常用范围，照跑并提醒）
    def s4():
        n0 = ds_ids(ui)
        r = drive(ui, console, "transform_dataset", {"dataset": mv, "op": "subgroup", "size": 40})
        ui.check(r["ok"], f"应在页面上整理：{r['text'][:400]}")
        ui.check(visible_tab(ui) == "tab-data", f"应在数据页，实际 {visible_tab(ui)}")
        ui.check(val(ui, "#tfSize") == "40", f"“每几行一个子组”应填 40，实际 {val(ui, '#tfSize')}")
        ui.check("超出常用范围" in r["text"], f"应提醒 40 超出常用范围：{r['text'][:400]}")
        new = [i for i in ds_ids(ui) if i not in n0]
        ui.check(len(new) == 1, f"应生成一个新数据集：{new}")
        if new:
            st["made"].extend(new)
            d = page.evaluate("(i) => DATASETS.find(d => d.id === i)", new[0])
            ui.check("子组" in d["columns"] and d["rows"] == 160, f"新数据集应多一列“子组”、160 行：{d['columns']}，{d['rows']}")
            ui.check(f"“{d['name']}”（160 行 × {len(d['columns'])} 列）" in r["line"], f"那句话和页面上的新数据集不一致：{r['line']}")
        msg = page.locator("#tfMsg").inner_text()
        ui.check("已生成" in msg, f"整理面板应显示已生成：{msg}")
        return r["line"]
    rec.step(["AI操作-data-4"], P, "让 AI 给多元数据每 40 行加一个子组编号", "在预览下的“整理当前数据集”填 40、点按钮，生成新数据集；提醒 40 超出常用范围", s4)

    # ---------------------------------------------------------------- 5. 整理：只保留所选列
    def s5():
        n0 = ds_ids(ui)
        r = drive(ui, console, "transform_dataset", {"dataset": mv, "op": "select", "columns": ["x1", "x3"]})
        ui.check(r["ok"], f"应在页面上整理：{r['text'][:400]}")
        sel = page.evaluate("() => [...document.getElementById('tfCols').selectedOptions].map(o => o.value)")
        new = [i for i in ds_ids(ui) if i not in n0]
        st["made"].extend(new)
        cols = page.evaluate("(i) => (DATASETS.find(d => d.id === i) || {}).columns", new[0]) if new else None
        ui.check(cols == ["x1", "x3"], f"新数据集应只有 x1、x3 两列：{cols}（页面上选的是 {sel}）")
        ui.check("（160 行 × 2 列）" in r["line"] and "所选列 x1、x3" in r["line"], f"那句话不对：{r['line']}")
        return r["line"]
    rec.step(["AI操作-data-5"], P, "让 AI 只保留多元数据的 x1、x3 两列", "预览下的多选框选上 x1、x3，点“只保留所选列”；新数据集 160 行 × 2 列", s5)

    def s5b():
        n0 = ds_ids(ui)
        r = drive(ui, console, "transform_dataset", {"dataset": mv, "op": "select", "columns": ["x2"], "new_name": "AI数据组-改名"})
        ui.check("没有在页面上运行" in r["text"] and "没有新数据集名称的输入框" in r["text"], f"页面上没有新数据集名称的输入框，应写明：{r['text'][:300]}")
        ui.check(ds_ids(ui) == n0, "页面上不应生成新数据集")
        return r["text"][:200]
    rec.step(["AI操作-data-5b"], P, "让 AI 整理时给新数据集起名（页面上没有这个框）", "不在页面上硬填：写明原因，页面上不生成", s5b)

    # ---------------------------------------------------------------- 6. 数据预览：筛选和排序
    def s6():
        r = drive(ui, console, "filter_dataset_rows", {"dataset": mv, "filters": [{"column": "x1", "op": ">", "value": 1}],
                                                       "sort": {"column": "x1", "desc": True}})
        ui.check(r["ok"], f"应在页面上筛选：{r['text'][:400]}")
        stt = page.evaluate("() => { const s = DPX.state(); return {id: s.id, filters: s.filters, sort: s.sort}; }")
        ui.check(stt["id"] == mv and len(stt["filters"]) == 1 and stt["filters"][0]["op"] == ">" and stt["sort"] == {"column": "x1", "desc": True},
                 f"页面上的筛选 / 排序不对：{stt}")
        status = page.locator("#dsPreview .dpx-status").inner_text()
        m = re.search(r"(\d+) / 160 行符合条件", status)
        ui.check(m is not None and f"{m.group(1)} / 160 行符合条件" in r["line"], f"那句话（{r['line']}）和页面（{status}）的行数不一致")
        xs = page.evaluate("""() => { const t = document.querySelector('#dsPreview .dpx-table'); if (!t) return [];
            const h = [...t.rows[0].cells].map(c => c.textContent.replace(/[▲▼↕\\s]/g, ''));
            const k = h.indexOf('x1'); return [...t.rows].slice(1).map(r => Number(r.cells[k].textContent)); }""")
        ui.check(len(xs) > 0 and all(x > 1 for x in xs) and xs == sorted(xs, reverse=True), f"表里应只有 x1 > 1 的行、按 x1 降序：{xs[:8]}")
        j = result_json(r["text"]) or {}
        ui.check(j.get("matched") == int(m.group(1)) if m else False, f"结果 JSON 的 matched 不对：{j.get('matched')}")
        ui.check("rows" not in j, "原始数据行不应交给 AI")
        return r["line"]
    rec.step(["AI操作-data-6"], P, "让 AI 在预览里筛出 x1 > 1 的行、按 x1 降序", "筛选条加上条件、点两次列名降序；表里和那句话的行数一致", s6)

    # ---------------------------------------------------------------- 7. 各列概况
    def s7():
        r = drive(ui, console, "profile_dataset", {"dataset": mv})
        ui.check(r["ok"], f"应在页面上打开预览：{r['text'][:400]}")
        cards = page.locator("#dsPreview .dpx-stripbox .dpx-strip > *").count()
        ui.check(cards == 4, f"各列概况应有 4 张卡片（t、x1–x3），实际 {cards}")
        ui.check("160 行 × 4 列" in r["line"] and "没有缺失值" in r["line"], f"那句话不对：{r['line']}")
        j = result_json(r["text"]) or {}
        mean_page = page.evaluate("() => DPX.state().profile.columns.find(c => c.name === 'x1').mean")
        mean_ai = next((c.get("mean") for c in j.get("columns") or [] if c.get("name") == "x1"), None)
        ui.check(mean_ai is not None and abs(mean_ai - mean_page) < 1e-9, f"x1 的均值：AI {mean_ai}，页面 {mean_page}")
        return r["line"]
    rec.step(["AI操作-data-7"], P, "让 AI 看多元数据的各列概况", "打开这份数据的预览，概况卡片 4 张；那句话和结果 JSON 的数字和页面一致", s7)

    # ---------------------------------------------------------------- 8. 结构与故障视图
    def s8():
        r = drive(ui, console, "dataset_fault_view", {"dataset": mv})
        ui.check(r["ok"], f"应在页面上打开视图：{r['text'][:400]}")
        ui.check(page.locator("#dsPreview .sv-dsview details svg").count() > 0, "预览里没有画出结构与故障视图")
        ui.check("故障从第 81 行开始" in r["line"] and "x1" in r["line"], f"那句话不对：{r['line']}")
        return r["line"]
    rec.step(["AI操作-data-8"], P, "让 AI 看多元数据的结构与故障视图", "预览里画出视图；那句话写故障从第 81 行开始、受影响的是 x1", s8)

    # ---------------------------------------------------------------- 9. 数据体检
    def s9():
        r = drive(ui, console, "data_health_check", {"dataset": mv, "columns": ["x1", "x2"]})
        ui.check(r["ok"], f"应在页面上体检：{r['text'][:400]}")
        sel = page.evaluate("() => { const u = healthInstances[0]; return {ds: u.ds.value, cols: [...u.cols.selectedOptions].map(o => o.value),"
                            " time: u.time.value, label: u.label.value, n: u.res && u.res.metrics.n_rows, dim: u.res && u.res.metrics.dim,"
                            " status: u.res && u.res.status}; }")
        ui.check(sel["ds"] == mv and sel["cols"] == ["x1", "x2"] and sel["time"] == "__auto" and sel["label"] == "__auto",
                 f"体检面板上的设置不对：{sel}")
        ui.check(sel["n"] == 160 and sel["dim"] == 2, f"页面体检结果应是 160 行、2 列：{sel}")
        ui.check("（160 行，列 x1、x2）" in r["line"], f"那句话不对：{r['line']}")
        j = result_json(r["text"]) or {}
        ui.check(j.get("status") == sel["status"], f"结果 JSON 的状态 {j.get('status')} 和页面 {sel['status']} 不一致")
        ui.check("按列名自动识别" in r["text"], f"应说明时间列、标签列按页面默认自动识别：{r['text'][:300]}")
        return r["line"]
    rec.step(["AI操作-data-9"], P, "让 AI 给多元数据的 x1、x2 做数据体检", "体检面板选这份数据、勾 x1 x2、时间列标签列保持自动识别，点“一键体检”；那句话和页面一致", s9)

    def s10():
        r = drive(ui, console, "data_health_check", {"dataset": mv, "max_lag": 30})
        ui.check("没有在页面上运行" in r["text"] and "最大滞后阶数" in r["text"], f"页面上没有 max_lag 的输入框：应写明没在页面上做和原因：{r['text'][:300]}")
        return r["text"][:200]
    rec.step(["AI操作-data-10"], P, "让 AI 体检时指定最大滞后阶数 30（页面上没有这个框）", "不在页面上硬填：写明原因（页面上没有“最大滞后阶数”）", s10)

    # ---------------------------------------------------------------- 11. 常用文献数据结构
    def s11():
        n0 = ds_ids(ui)
        r = drive(ui, console, "structure_simulate", {"structure": "ar1", "params": {"phi": 0.7}, "n": 300})
        ui.check(r["ok"], f"应在页面上生成：{r['text'][:400]}")
        got = {k: val(ui, "#" + k) for k in ("sv_p_phi", "sv_p_mu", "sv_p_sigma", "sv_n", "sv_seed", "sv_ftype", "sv_f_delta", "sv_f_tau")}
        want = {"sv_p_phi": "0.7", "sv_p_mu": "0", "sv_p_sigma": "1", "sv_n": "300", "sv_seed": "1", "sv_ftype": "mean_shift",
                "sv_f_delta": "1", "sv_f_tau": "150"}
        ui.check(got == want, f"结构页上填的参数不对：{got}，应为 {want}")
        on = page.evaluate("() => (document.querySelector('#structBox .sv-card.on') || {}).dataset && document.querySelector('#structBox .sv-card.on').dataset.skey")
        ui.check(on == "ar1", f"应选中“AR(1)”结构卡片，实际 {on}")
        new = [i for i in ds_ids(ui) if i not in n0]
        st["made"].extend(new)
        d = page.evaluate("(i) => DATASETS.find(d => d.id === i)", new[0]) if new else None
        ui.check(d is not None and d["rows"] == 300, f"应生成 300 行：{d and d['rows']}")
        ui.check("300 行" in r["line"] and "从第 150 行开始" in r["line"], f"那句话不对：{r['line']}")
        ui.check("故障 均值阶跃偏移（δ=1，τ=150）" in r["text"], f"应说明故障用了这种结构的默认（τ 为行数的一半 150）：{r['text'][:400]}")
        return r["line"]
    rec.step(["AI操作-data-11"], P, "让 AI 按 AR(1) 结构（φ=0.7）生成 300 行", "选中 AR(1) 卡片，φ 填 0.7，其余用这种结构的默认值，τ 为行数的一半 150；生成 300 行", s11)

    def s11b():
        n0 = ds_ids(ui)
        r = drive(ui, console, "structure_simulate", {"structure": "mvn_cs", "params": {"p": 4}, "fault": {"type": "drift", "vars": [1]},
                                                      "n": 200, "seed": 3})
        ui.check(r["ok"], f"应在页面上生成：{r['text'][:400]}")
        got = {k: val(ui, "#" + k) for k in ("sv_p_p", "sv_p_rho", "sv_n", "sv_ftype", "sv_f_delta", "sv_f_tau", "sv_f_drift_period", "sv_f_vars")}
        want = {"sv_p_p": "4", "sv_p_rho": "0.5", "sv_n": "200", "sv_ftype": "drift", "sv_f_delta": "1", "sv_f_tau": "100",
                "sv_f_drift_period": "50", "sv_f_vars": "2"}
        ui.check(got == want, f"结构页上填的参数不对：{got}，应为 {want}")
        # 有 p、ρ 两个参数的结构不再写“这个结构没有需要调的参数”（12-30 修复）
        tab_txt = page.evaluate("() => document.body.innerText")
        ui.check("没有需要调的参数" not in tab_txt and "结构参数" in tab_txt, "等相关多元正态有参数，页面却写着“没有需要调的参数”")
        new = [i for i in ds_ids(ui) if i not in n0]
        st["made"].extend(new)
        d = page.evaluate("(i) => DATASETS.find(d => d.id === i)", new[0]) if new else None
        ui.check(d is not None and d["rows"] == 200 and all(f"x{k}" in d["columns"] for k in range(1, 5)), f"应生成 x1–x4、200 行：{d and d['columns']}")
        if new:
            v = api(ui, "/api/structures/dataset_view", {"dataset": new[0]})["json"]
            ui.check(list((v.get("onset") or {}).keys()) == ["x2"], f"故障应只作用在第 2 个变量：{v.get('onset')}")
        ui.check("线性漂移" in r["line"] and "从第 100 行开始" in r["line"], f"那句话不对：{r['line']}")
        return r["line"]
    rec.step(["AI操作-data-11b"], P, "让 AI 按等相关多元正态结构（p=4）生成 200 行，第 2 个变量线性漂移",
             "选中卡片，p 填 4，故障选线性漂移、作用变量填 2，τ 默认为行数的一半 100；生成的数据只在 x2 上有故障", s11b)

    # ---------------------------------------------------------------- 12. 真实数据集：载入（页面接着做案例分析）
    def s12():
        lst = api(ui, "/api/case/datasets", {})["json"]
        key = next((b["key"] for b in lst.get("builtin") or [] if b["key"] == "nist_wafer_defects"), lst["builtin"][0]["key"])
        r = drive(ui, console, "open_real_dataset", {"kind": "builtin", "key": key})
        ui.check(r["ok"], f"应在页面上载入：{r['text'][:400]}")
        ui.check(visible_tab(ui) == "tab-cases", f"应切到真实数据集页，实际 {visible_tab(ui)}")
        cs = page.evaluate("() => ({id: CS.ds && CS.ds.id, name: CS.ds && CS.ds.name, rows: CS.ds && CS.ds.rows, col: CS.plan && CS.plan.column})")
        st["real"] = cs["id"]
        ui.check(cs["id"] is not None and f"数据集编号 {cs['id']}" in r["line"] and f"（{cs['rows']} 行）" in r["line"],
                 f"那句话（{r['line']}）和页面上载入的数据集不一致：{cs}")
        ui.check(f"列 {cs['col']}" in r["line"], f"那句话里自动选的列和页面不一致：{r['line']}，页面 {cs['col']}")
        ui.check(page.locator("#caseChartOut svg").count() > 0, "页面上没有画出案例分析的控制图")
        return r["line"]
    rec.step(["AI操作-data-12"], P, "让 AI 载入内置的晶圆缺陷数数据", "切到真实数据集页、点这份数据的“用这个数据做案例分析”；载入并按自动设置画图；那句话写明数据集编号", s12)

    # ---------------------------------------------------------------- 13. 案例分析：改控制图重算
    def s13():
        ds = st.get("real")
        ui.check(ds is not None, "上一步没有载入数据")
        r = drive(ui, console, "run_case_analysis", {"dataset": ds, "chart": "ewma"})
        ui.check(r["ok"], f"应在页面上做案例分析：{r['text'][:400]}")
        ui.check(val(ui, "#csChart") == "ewma", f"“改设置重新分析”的控制图应为 EWMA：{val(ui, '#csChart')}")
        res = page.evaluate("""() => { let best = null; (CS.last.result.panels || []).forEach(p => (p.flagged || []).slice(0, 1).forEach(f => {
            if (best === null || f.i < best.i) best = { i: f.i, x: p.x[f.i] }; }));
            return {chart: CS.last.request.chart, phase1: CS.plan.phase1, first: best ? String(best.x) : null}; }""")
        ui.check(res["chart"] == "ewma", f"页面上算的不是 EWMA：{res}")
        ui.check(first_alarm_in(r["line"]) == res["first"], f"那句话说第 {first_alarm_in(r['line'])} 个点第一次报警，页面上是 {res['first']}")
        ui.check(f"前 {res['phase1']} " in r["line"] and "EWMA" in r["line"], f"那句话里的第一阶段 / 控制图和页面不一致：{r['line']}，{res}")
        ui.check("按数据自动选择" in r["text"], f"应说明列和第一阶段按页面默认自动选择：{r['text'][:400]}")
        return r["line"]
    rec.step(["AI操作-data-13"], P, "让 AI 对这份数据改用 EWMA 图做案例分析", "先按自动设置分析，再在“改设置重新分析”里选 EWMA 重算；那句话第几个点报警和页面一致", s13)

    def s14():
        before = page.evaluate("() => CS.last && CS.last.request")
        r = drive(ui, console, "run_case_analysis", {"dataset": st.get("real") or "d1", "phase1": 1})
        ui.check(not r["ok"] and "没法计算" in r["text"], f"第一阶段 1 个点应说明没法算：{r['text'][:300]}")
        after = page.evaluate("() => CS.last && CS.last.request")
        ui.check(after == before, "没法算时页面不应重算")
        return r["text"][:200]
    rec.step(["AI操作-data-14"], P, "让 AI 用第一阶段 1 个点做案例分析", "说明第一阶段至少 2 个点、没有运行；页面不动", s14)

    def s15():
        r = drive(ui, console, "dataset_fault_view", {"dataset": st.get("real") or "d1"})
        ui.check(not r["ok"] and "不是控制台生成的模拟数据" in r["text"], f"真实数据没有故障视图：应照页面说明：{r['text'][:300]}")
        return r["text"][:200]
    rec.step(["AI操作-data-15"], P, "让 AI 看内置实测数据的结构与故障视图", "页面只给模拟数据画这个视图：照页面的说法告诉用户", s15)

    # 收尾：删掉这个用例生成的数据集（内存里最多约 30 份）
    for i in st["made"]:
        api(ui, "/api/data/delete", {"dataset": i})
