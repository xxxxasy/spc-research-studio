"""AI 操作页面 · 仿真实验组（真实浏览器）：“单条路径与 ARL”页上的单条路径（多元、控制图库、残差图、时变限）、
蒙特卡洛 ARL 比较、估计参数 ARL、第一阶段样本量建议、VSI / VSS。

按本机 AI 程序的方式（MCP 协议，drive_lib.drive）调用页面工具，浏览器里的控制台窗口取走动作、切页、填参数、点运行。
每一步核对：切到了“单条路径与 ARL”页；页面输入框里的值 = 给的值和页面默认值；页面上出了图或表；
返回的那句话和结果 JSON 里的关键数字 = 页面上显示的数字（从页面上的表格读）。另测一次超范围提醒、两次没法算拒绝
（页面不动）、一次页面填不了改在后台算，以及用户接着改参数再跑。

蒙特卡洛很慢：这里用页面上最小的精度“快速估计”、较小的目标 ARL₀ 和短序列，每步几秒到几十秒。
只用控制台自己生成的模拟数据，不用任何用户数据。
"""
from __future__ import annotations

import re

from drive_lib import agent_on, drive, result_json, val, visible_tab
from g4_lib import api, rec  # noqa: F401 —— 夹具

P = "AI 操作页面 · 单条路径与 ARL"


def tables(ui, sel):
    """页面上 sel 里的每张表：{head: [表头], rows: [[单元格文字]]}。"""
    return ui.page.evaluate("""(sel) => [...document.querySelectorAll(sel + ' table')].map(t => {
        const rows = [...t.querySelectorAll('tr')].map(r => [...r.children].map(c => c.textContent.trim()));
        return { head: rows[0] || [], rows: rows.slice(1) }; })""", sel)


def chart_rows(ui):
    return ui.page.evaluate("() => readCharts(false)")


def first_alarm(line, name):
    m = re.search(re.escape(name) + r" 第 (\d+) 个点第一次报警", line)
    if m:
        return int(m.group(1))
    return None if (name + " 没有报警") in line else "?"


def wait_window(ui, timeout_s=20):
    """等页面开始问服务器“有没有要在页面上做的事”（页面打开后约 1 秒才第一次问）。"""
    for _ in range(timeout_s * 4):
        r = api(ui, "/api/agent/status", {})
        if (r.get("json") or {}).get("window_open"):
            return True
        ui.page.wait_for_timeout(250)
    return False


def test_drive_sim(ui, rec, console):
    page = ui.page
    agent_on(ui)
    try:
        assert wait_window(ui), "控制台窗口没有开始等 AI 的页面动作（/api/drive/next）"
        steps(ui, rec, console, page)
    finally:
        agent_on(ui, False)      # 关掉本机 AI 程序开关：同一个控制台里后面的用例要从“没打开”开始


def steps(ui, rec, console, page):
    st = {}

    # ---------------------------------------------------------------- 单条路径：多元过程 + 控制图库的方法
    def s1():
        r = drive(ui, console, "run_path_demo", {
            "process": {"dim": 3, "corr": 0.3}, "charts": [{"type": "library", "method": "mewma", "params": {"lam": 0.2}}],
            "fault": {"type": "mean_shift", "delta": 1.5, "tau": 101}, "length": 200})
        ui.check(r["ok"], f"调用失败：{r['text'][:400]}")
        ui.check(visible_tab(ui) == "tab-sim", f"应切到单条路径与 ARL 页，实际 {visible_tab(ui)}")
        got = {k: val(ui, "#" + k) for k in ("dim", "corr", "corr_type", "shift_dir", "model", "ftype", "delta", "tau",
                                            "length", "target", "seed")}
        want = {"dim": "3", "corr": "0.3", "corr_type": "equi", "shift_dir": "first", "model": "iid", "ftype": "mean_shift",
                "delta": "1.5", "tau": "101", "length": "200", "target": "200", "seed": "20261212"}
        ui.check(got == want, f"页面上填的参数不对：{got}，应为 {want}")
        rows = chart_rows(ui)
        ui.check(len(rows) == 1 and rows[0].get("method") == "mewma" and abs(rows[0]["params"]["lam"] - 0.2) < 1e-9
                 and rows[0]["params"]["limits"] == "steady", f"控制图一栏不对：{rows}")
        # 控制图库方法的下拉框显示中文名，不再直接显示 steady / time（12-30 修复）
        opts = page.evaluate("() => [...document.querySelectorAll('#charts select option')].map(o => [o.value, o.textContent.trim()])")
        lim = {v: t for v, t in opts if v in ("steady", "time")}
        ui.check(lim.get("steady") == "稳态限" and lim.get("time") == "时变限", f"控制限下拉框应显示“稳态限 / 时变限”：{opts}")
        ui.check(page.locator("#pathOut svg").count() >= 2, "页面上没有画出图")
        res = page.evaluate("() => lastPath && { dim: lastPath.dim, target: lastPath.target_arl0, charts: lastPath.charts.map(c => ({ name: c.display || c.name, fa: c.first_alarm })) }")
        ui.check(res and res["dim"] == 3 and res["target"] == 200, f"页面结果不是 3 维、目标 200：{res}")
        line = r["line"]
        for c in res["charts"]:
            ui.check(first_alarm(line, c["name"]) == c["fa"], f"那句话里 {c['name']} 的报警点和页面（{c['fa']}）不一致：{line}")
        ui.check("3 维序列" in line, f"那句话没写明是 3 维序列：{line}")
        ui.check("目标在控 ARL₀ 200（多元过程）" in r["text"], f"没说明多元默认目标 200：{r['text'][:400]}")
        j = result_json(r["text"]) or {}
        ui.check(j.get("on_page") is True and (j.get("charts") or [{}])[0].get("first_alarm") == res["charts"][0]["fa"],
                 f"结果 JSON 和页面不一致：{str(j)[:300]}")
        return line + "｜" + r["text"].split("\n")[1][:200]
    rec.step(["AI操作-sim-1"], P, "本机 AI 程序：单条路径，3 维过程（ρ=0.3）、控制图库的 MEWMA（λ=0.2）、200 点、τ=101 偏移 1.5",
             "切到单条路径与 ARL 页；变量个数 3、ρ 0.3、目标 ARL₀ 用多元默认 200、种子默认；控制图一栏是 MEWMA λ=0.2；"
             "页面画出图；那句话里第几个点报警和页面汇总一致", s1, fatal=True)

    # ---------------------------------------------------------------- 单条路径：AR(1) + 残差图、时变限、控制图库 CUSUM 的快速初始响应
    def s2():
        r = drive(ui, console, "run_path_demo", {
            "process": {"model": "ar1", "phi": 0.6},
            "charts": [{"type": "ewma", "lambda": 0.2, "limits": "exact", "residual": True},
                       {"type": "library", "method": "cusum", "params": {"k": 0.5, "headstart": 2}}],
            "fault": {"type": "mean_shift", "delta": 1, "tau": 76}, "length": 150, "target_arl0": 100})
        ui.check(r["ok"], f"调用失败：{r['text'][:400]}")
        got = {k: val(ui, "#" + k) for k in ("dim", "corr", "model", "phi", "tau", "length", "target")}
        want = {"dim": "1", "corr": "0.5", "model": "ar1", "phi": "0.6", "tau": "76", "length": "150", "target": "100"}
        ui.check(got == want, f"页面上填的参数不对（上一步的 3 维、ρ=0.3 应回到默认）：{got}，应为 {want}")
        rows = chart_rows(ui)
        ok_rows = (len(rows) == 2 and rows[0]["type"] == "ewma" and abs(rows[0]["lambda"] - 0.2) < 1e-9
                   and rows[0]["limits"] == "time" and rows[0]["residual"] is True
                   and rows[1].get("method") == "cusum" and abs(rows[1]["params"]["headstart"] - 2) < 1e-9)
        ui.check(ok_rows, f"控制图一栏不对（应为 EWMA λ=0.2 时变限 残差图；控制图库 CUSUM headstart=2）：{rows}")
        res = page.evaluate("() => lastPath.charts.map(c => ({ name: c.display || c.name, fa: c.first_alarm }))")
        for c in res:
            ui.check(first_alarm(r["line"], c["name"]) == c["fa"], f"那句话里 {c['name']} 的报警点和页面（{c['fa']}）不一致：{r['line']}")
        summ = tables(ui, "#pathOut")
        ui.check(summ and len(summ[-1]["rows"]) == 2, f"页面汇总表应有 2 行：{summ}")
        return r["line"]
    rec.step(["AI操作-sim-2"], P, "单条路径：AR(1) φ=0.6，EWMA 残差图（λ=0.2、精确时变限）+ 控制图库 CUSUM（快速初始响应 2），目标 ARL₀ 100",
             "上一步的多元设置回到页面默认；两张图照填（残差图勾上、时变限、headstart 2）；画出图，那句话的报警点和页面一致", s2)

    # ---------------------------------------------------------------- 页面填不了：基本 CUSUM 的快速初始响应
    def s3():
        before = page.evaluate("() => lastPath && lastPath.seed + ':' + lastPath.charts.length")
        r = drive(ui, console, "run_path_demo", {"charts": [{"type": "cusum", "headstart": 2}]})
        ui.check("没有在页面上运行" in r["text"] and "快速初始响应" in r["text"],
                 f"应说明基本 CUSUM 一栏没有“快速初始响应”框、没在页面上运行：{r['text'][:300]}")
        after = page.evaluate("() => lastPath && lastPath.seed + ':' + lastPath.charts.length")
        ui.check(before == after and len(chart_rows(ui)) == 2, "页面填不了时页面不应被改动")
        return r["text"][:200]
    rec.step(["AI操作-sim-3"], P, "单条路径：基本 CUSUM 加快速初始响应（页面上这一栏没有这个框）",
             "不在页面上填，写明原因（本机 AI 程序拿到“没有在页面上运行”和原因；AI 助手对话里会改在后台算）；页面不动", s3)

    # ---------------------------------------------------------------- 蒙特卡洛 ARL（参数已知）
    def s4():
        r = drive(ui, console, "run_arl_study", {
            "charts": [{"type": "ewma", "lambda": 0.1}, {"type": "cusum", "k": 0.5}],
            "fault": {"type": "mean_shift", "deltas": [0.5, 1.5]}, "target_arl0": 100, "n_cal": 2000})
        ui.check(r["ok"], f"调用失败：{r['text'][:400]}")
        ui.check(visible_tab(ui) == "tab-sim", f"应在单条路径与 ARL 页，实际 {visible_tab(ui)}")
        got = {k: val(ui, "#" + k) for k in ("model", "arlMode", "precision", "deltas", "tau", "arlSteady", "target", "seed", "ftype")}
        want = {"model": "iid", "arlMode": "known", "precision": "fast", "deltas": "0.5, 1.5", "tau": "100",
                "arlSteady": "conditional", "target": "100", "seed": "20261212", "ftype": "mean_shift"}
        ui.check(got == want, f"页面上填的参数不对：{got}，应为 {want}")
        tb = [t for t in tables(ui, "#arlOut") if t["head"] and t["head"][0] == "控制图"]
        ui.check(bool(tb), "页面上没有 ARL 结果表")
        if not tb:
            return r["line"]
        t = tb[0]
        line = r["line"]
        ui.check(len(t["rows"]) == 2, f"结果表应有 2 行：{t}")
        for row in t["rows"]:
            ui.check(f"{row[0]} {row[2].split(' ±')[0]}" in line, f"那句话里没有 {row[0]} 的验证 ARL₀ {row[2]}：{line}")
        for j, d in enumerate(("0.5", "1.5")):
            col = 4 + j
            cand = [(float(row[col].split(" ±")[0]), row[col].split(" ±")[0], row[0]) for row in t["rows"]
                    if not row[3].startswith("偏离目标")]
            v = min(cand)
            ui.check(f"δ={d} {v[2]} {v[1]}" in line, f"那句话里 δ={d} 最快的应为 {v[2]} {v[1]}（页面表格）：{line}")
        ui.check("精度快速估计" in line and "条件检测延迟 CED" in line, f"那句话没写明精度和口径：{line}")
        ui.check("故障从第几个点开始 τ 100" in r["text"], f"没说明 τ 用了页面默认 100：{r['text'][:500]}")
        j = result_json(r["text"]) or {}
        ui.check(abs(((j.get("results") or [{}])[0].get("arl0") or -1) - float(t["rows"][0][2].split(" ±")[0])) < 0.051,
                 f"结果 JSON 的 ARL₀ 和页面不一致：{str(j)[:300]}")
        st["arl_html"] = page.evaluate("() => document.getElementById('arlOut').innerHTML.length")
        return line
    rec.step(["AI操作-sim-4"], P, "蒙特卡洛 ARL（参数已知）：EWMA λ=0.1、CUSUM k=0.5，偏移 0.5、1.5，目标 ARL₀ 100，校准 2000 次",
             "上一步的 AR(1) 回到独立；参数“已知”、精度“快速估计”（2000 次对应的档）、偏移框 0.5, 1.5、τ 用页面默认 100；"
             "页面出结果表；那句话里每张图的验证 ARL₀ 和各偏移最快的图、数值和页面表格一致", s4)

    def s5():
        before = page.evaluate("() => document.getElementById('arlOut').innerHTML.length")
        steady = val(ui, "#arlSteady")
        r = drive(ui, console, "run_arl_study", {"charts": [{"type": "ewma"}], "steady": "cyclic",
                                                 "fault": {"type": "mean_shift", "deltas": [1], "tau": 1}})
        ui.check(not r["ok"] and "τ > 1" in r["text"] and "没有运行" in r["text"], f"应说明循环稳态要 τ > 1、没有运行：{r['text'][:300]}")
        after = page.evaluate("() => document.getElementById('arlOut').innerHTML.length")
        ui.check(before == after and val(ui, "#arlSteady") == steady, "没法算时页面不应被改动")
        return r["text"][:200]
    rec.step(["AI操作-sim-5"], P, "蒙特卡洛 ARL：循环稳态口径但 τ = 1（没法算）", "直接说明要 τ > 1、没有运行；页面上的结果和设置不动", s5)

    # ---------------------------------------------------------------- 估计参数下的 ARL
    def s6():
        r = drive(ui, console, "arl_estimated", {
            "charts": [{"type": "shewhart"}, {"type": "ewma", "lambda": 0.2}], "target_arl0": 100, "precision": "fast",
            "fault": {"type": "mean_shift", "deltas": [1], "tau": 1}, "phase1": {"m": 40}})
        ui.check(r["ok"], f"调用失败：{r['text'][:400]}")
        got = {k: val(ui, "#" + k) for k in ("arlMode", "precision", "p1m", "p1n", "p1est", "p1lim", "p1eps", "p1p", "deltas", "tau")}
        want = {"arlMode": "estimated", "precision": "fast", "p1m": "40", "p1n": "1", "p1est": "mr", "p1lim": "aarl",
                "p1eps": "0.1", "p1p": "0.1", "deltas": "1", "tau": "1"}
        ui.check(got == want, f"页面上填的参数不对：{got}，应为 {want}")
        tbs = tables(ui, "#arlOut")
        ic = next((t for t in tbs if len(t["head"]) > 6 and t["head"][4].startswith("AARL₀")), None)
        oc = next((t for t in tbs if any(h.startswith("δ=") for h in t["head"])), None)
        ui.check(ic is not None and oc is not None, f"页面上没有在控 / 失控两张表：{[t['head'] for t in tbs]}")
        if ic is None or oc is None:
            return r["line"]
        line = r["line"]
        for row in ic["rows"]:
            ui.check(f"{row[0]} AARL₀ {row[4].split(' ±')[0]}、SDARL₀ {row[6]}" in line, f"那句话里 {row[0]} 的 AARL₀ / SDARL₀ 和页面（{row[4]}，{row[6]}）不一致：{line}")
        cand = [(float(row[1].split("（")[0]), row[1].split("（")[0], row[0]) for row in oc["rows"]]
        v = min(cand)
        ui.check(f"δ=1 {v[2]} {v[1]}" in line, f"那句话里 δ=1 最快的应为 {v[2]} {v[1]}：{line}")
        ui.check("AARL 调整" in line and "m = 40" in line, f"那句话没写明控制限方法和 m：{line}")
        ui.check("调整到 AARL = 目标" in r["text"] and "σ 估计 MR̄/d2" in r["text"], f"没说明控制限、σ 估计用了页面默认：{r['text'][:600]}")
        ui.check(any("粗估" in x for x in r["text"].split("\n")[:4]), f"精度选快速时应提醒是粗估：{r['text'][:400]}")
        return line
    rec.step(["AI操作-sim-6"], P, "估计参数 ARL：Shewhart + EWMA λ=0.2，第一阶段 m=40，快速精度，目标 100，δ=1，τ=1",
             "参数切到“估计参数”，m 40、n 1、σ 估计默认 MR̄/d2、两张图时控制限默认“调整到 AARL = 目标”；页面出在控、失控两张表；"
             "那句话的 AARL₀、SDARL₀ 和最快的图和页面表格一致；提醒快速精度是粗估", s6)

    # ---------------------------------------------------------------- 第一阶段样本量建议
    def s7():
        r = drive(ui, console, "phase1_size", {"chart": {"type": "shewhart"}, "target_arl0": 100, "precision": "fast", "level": 0.3})
        ui.check(r["ok"], f"调用失败：{r['text'][:400]}")
        got = {k: val(ui, "#" + k) for k in ("arlMode", "precision", "p1lim", "p1crit", "p1level", "p1m", "target")}
        want = {"arlMode": "estimated", "precision": "fast", "p1lim": "known", "p1crit": "sdarl", "p1level": "0.3",
                "p1m": "50", "target": "100"}
        ui.check(got == want, f"页面上填的参数不对（m 应回到默认 50，控制限一张图时默认代入法）：{got}，应为 {want}")
        rows = chart_rows(ui)
        ui.check(len(rows) == 1 and rows[0]["type"] == "shewhart", f"控制图一栏应只有 Shewhart：{rows}")
        t = next((t for t in tables(ui, "#arlOut") if "最小 m" in t["head"]), None)
        ui.check(t is not None and len(t["rows"]) == 1, f"页面上没有样本量建议表：{tables(ui, '#arlOut')}")
        if t:
            m = t["rows"][0][t["head"].index("最小 m")]
            ui.check(f"最少要 m = {m} 个个体观测" in r["line"], f"那句话里的 m 和页面（{m}）不一致：{r['line']}")
            j = result_json(r["text"]) or {}
            ui.check(str(j.get("m")) == m, f"结果 JSON 的 m（{j.get('m')}）和页面（{m}）不一致")
        return r["line"]
    rec.step(["AI操作-sim-7"], P, "第一阶段样本量建议：Shewhart，SDARL 准则水平 0.3，快速精度，目标 100",
             "估计参数模式下照填（上一步的 m=40 回到默认 50、控制限默认代入法），控制图一栏只剩 Shewhart；页面出建议表，那句话的 m 和页面一致", s7)

    # ---------------------------------------------------------------- VSI / VSS
    def s8():
        r = drive(ui, console, "vsi_study", {"chart": "ewma", "lam": 0.15, "deltas": [0.5, 1], "n2": 10})
        ui.check(r["ok"], f"调用失败：{r['text'][:400]}")
        got = {k: val(ui, "#" + k) for k in ("vsiChart", "vsiLam", "vsiW", "vsiTarget", "vsiN0", "vsiN1", "vsiN2", "vsiD2",
                                            "vsiD1", "vsiMatch", "vsiDeltas", "vsiSim", "seed")}
        want = {"vsiChart": "ewma", "vsiLam": "0.15", "vsiW": "0.67", "vsiTarget": "370.4", "vsiN0": "5", "vsiN1": "5",
                "vsiN2": "10", "vsiD2": "0.1", "vsiD1": "1.9", "vsiMatch": "1", "vsiDeltas": "0.5, 1", "vsiSim": "0", "seed": "20261212"}
        ui.check(got == want, f"VSI 一块填的参数不对：{got}，应为 {want}")
        t = next((t for t in tables(ui, "#vsiOut") if t["head"] and t["head"][0] == "δ"), None)
        ui.check(t is not None, "页面上没有 VSI 结果表")
        if t:
            for row in t["rows"]:
                if row[0] == "0":
                    continue
                want_txt = f"δ={row[0]} AATS {row[4]}（固定 {row[6]}）"
                ui.check(want_txt in r["line"], f"那句话里应有“{want_txt}”（页面表格）：{r['line']}")
        st["vsi_line"] = r["line"]
        return r["line"]
    rec.step(["AI操作-sim-8"], P, "VSI / VSS：EWMA λ=0.15，加紧档 n2=10，偏移 0.5、1",
             "VSI 一块照填，其余用页面默认（w 0.67、目标 370.4、n0 = n1 = 5、d2 0.1、匹配）；页面出表；那句话里每个偏移的 AATS 和固定方案 AATS 与页面一致", s8)

    def s9():
        page.evaluate("() => { window.__simBefore = document.getElementById('vsiOut').firstChild; }")
        page.locator("#vsiLam").fill("0.3")
        with page.expect_request(lambda q: q.url.endswith("/api/vsi") and q.method == "POST") as rq:
            page.locator("#runVsi").click()
        sent = rq.value.post_data_json or {}
        page.wait_for_function("() => document.getElementById('vsiOut').firstChild && document.getElementById('vsiOut').firstChild !== window.__simBefore"
                               " && !document.getElementById('runVsi').disabled", timeout=60000)
        ui.check(abs(float(sent.get("lam", -1)) - 0.3) < 1e-9 and sent.get("n2") == 10, f"用户接手重算时用的应是 λ=0.3（n2 仍是 AI 填的 10）：{sent}")
        ui.check(bool(tables(ui, "#vsiOut")), "用户接手重算后页面上没有结果表")
        return f"用户把 λ 改成 0.3 后重算：请求 λ={sent.get('lam')}、n2={sent.get('n2')}"
    rec.step(["AI操作-sim-9"], P, "AI 算完后，用户自己把 λ 改成 0.3 再点“计算 ATS / AATS”", "页面照用户改的值重算（AI 填的参数可以接着改）", s9)

    def s10():
        r = drive(ui, console, "vsi_study", {"chart": "ewma", "lam": 0.5, "deltas": [1]})
        ui.check(r["ok"] and val(ui, "#vsiLam") == "0.5", f"超出常用范围但能算的值应照用：λ 框是 {val(ui, '#vsiLam')}：{r['text'][:300]}")
        ui.check("超出常用范围" in r["text"], f"应提醒 λ=0.5 超出常用范围：{r['text'][:300]}")
        ui.check(val(ui, "#vsiN2") == "5", f"上一步的 n2=10 应回到页面默认 5，实际 {val(ui, '#vsiN2')}")
        return r["text"].split("\n")[0][:200]
    rec.step(["AI操作-sim-10"], P, "VSI：EWMA λ=0.5（超出常用范围 0.05–0.3）", "照 0.5 算并提醒一句；上一步的 n2=10 回到默认 5", s10)

    def s11():
        before = page.evaluate("() => document.getElementById('vsiOut').innerHTML.length")
        n1 = val(ui, "#vsiN1")
        r = drive(ui, console, "vsi_study", {"n1": 8, "n2": 3})
        ui.check(not r["ok"] and "n1 ≤ n2" in r["text"] and "没有运行" in r["text"], f"应说明 n1 ≤ n2、没有运行：{r['text'][:300]}")
        ui.check(page.evaluate("() => document.getElementById('vsiOut').innerHTML.length") == before and val(ui, "#vsiN1") == n1,
                 "没法算时页面不应被改动")
        return r["text"][:200]
    rec.step(["AI操作-sim-11"], P, "VSI：宽松档 n1=8、加紧档 n2=3（没法算）", "直接说明须 n1 ≤ n2、没有运行；页面不动", s11)

    rec.untested(["AI操作-sim-12"], P, "蒙特卡洛 ARL / 估计参数 ARL 用“标准”“精细”精度、机器学习控制图",
                 "每步要几分钟到几十分钟；填法和“快速估计”相同（只是精度下拉框选另一档），单元测试核对了三档的对应")
    rec.untested(["AI操作-sim-13"], P, "在 AI 助手页对话里让 AI 做这几步", "对话和本机 AI 程序走同一个 run_on_page，第 4 组已从对话测过单条路径")
