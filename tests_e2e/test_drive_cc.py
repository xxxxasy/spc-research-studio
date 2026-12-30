"""AI 操作页面（cc 组，真实浏览器）：质量控制图页的全部控制图和设置、判异规则 ARL₀、机器学习监控，“预测”页，“可解释报警”页。

按本机 AI 程序的方式（MCP 协议，drive_lib.drive）调用页面工具；测试里的浏览器页面就是控制台窗口，取走动作、切页、
填参数、点运行。每一步核对：切到了对的页面；输入框里的值 = 给的值和页面默认值；页面上出了结果；返回的那句话里的
关键数字 = 页面上显示的数字（从页面上读，或用页面自己的 fmt() 写出来比）。另测：超出常用范围的提醒（warn）、
没法算时不运行（hard，页面上什么都没动）、页面上没有的设置不在页面上做并写明原因。
数据只用控制台自带的示例数据和这里生成的模拟数据。
"""
from __future__ import annotations

import re

from drive_lib import agent_on, drive, result_json, val, visible_tab
from g4_lib import api, rec  # noqa: F401 —— 夹具
from helpers import click, fill, reveal

P = "AI 操作页面（质量控制图 / 预测 / 可解释报警）"


def ds_id(ui, prefix):
    return ui.page.evaluate("(p) => (DATASETS.find(d => d.name.startsWith(p)) || {}).id || null", prefix)


def cc_first(ui):
    """页面上这张图第一次报警的点（和 g4 用例同一个读法）。"""
    return ui.page.evaluate("""() => { let best = null; (CC.last.panels || []).forEach(p => (p.flagged || []).slice(0, 1).forEach(f => {
        if (best === null || f.i < best.i) best = { i: f.i, x: p.x[f.i] }; })); return best ? String(best.x) : null; }""")


def cc_nflag(ui):
    return ui.page.evaluate("() => (CC.last.panels || []).reduce((s, p) => s + (p.n_flagged || 0), 0)")


def first_alarm_in(text):
    m = re.search(r"第 (\S+?) 个点第一次报警，共 (\d+) 个报警点", text)
    return (m.group(1), int(m.group(2))) if m else (None, None)


def check_alarm_line(ui, line):
    fa, n = first_alarm_in(line)
    pf = cc_first(ui)
    if pf is None:
        ui.check("没有报警点" in line, f"页面上没有报警点，那句话却是：{line}")
    else:
        ui.check(fa == pf and n == cc_nflag(ui), f"那句话说第 {fa} 个点第一次报警、共 {n} 个；页面上是第 {pf} 个、共 {cc_nflag(ui)} 个")


def wait_window(ui, timeout_s=20):
    """等页面开始问服务器“有没有要在页面上做的事”（页面打开后约 1 秒才第一次问）。"""
    for _ in range(timeout_s * 4):
        r = api(ui, "/api/agent/status", {})
        if (r.get("json") or {}).get("window_open"):
            return True
        ui.page.wait_for_timeout(250)
    return False


def test_drive_cc(ui, rec, console):
    agent_on(ui)
    try:
        assert wait_window(ui), "控制台窗口没有开始等 AI 的页面动作（/api/drive/next）"
        steps(ui, rec, console)
    finally:
        agent_on(ui, False)      # 关掉本机 AI 程序开关：同一个控制台里后面的用例要从“没打开”开始


def steps(ui, rec, console):
    page = ui.page
    made = api(ui, "/api/data/simulate", {"fault": {"type": "mean_shift", "delta": 1.5, "tau": 161}, "length": 240,
                                          "seed": 29, "name": "AI操作-cc-单变量"})
    sim = made["json"]["dataset"]["id"]
    page.evaluate("async () => { if (typeof refreshDatasets === 'function') await refreshDatasets(); }")
    wafer = ds_id(ui, "内置：晶圆缺陷数")
    tri = ds_id(ui, "示例（模拟）：三变量过程")
    monthly = ds_id(ui, "示例（模拟）：月度产量")
    ui.check(all([sim, wafer, tri, monthly]), f"准备数据：{sim} {wafer} {tri} {monthly}")

    # ---------------------------------------------------------------- 1. 计数型图（以前在后台算）
    def s1():
        r = drive(ui, console, "control_chart", {"dataset": wafer, "chart": "p", "column": "defects"})
        ui.check(r["ok"], f"没有画成：{r['text'][:400]}")
        ui.check(visible_tab(ui) == "tab-cc", f"应切到质量控制图页，实际 {visible_tab(ui)}")
        got = {"图": val(ui, "#ccChart"), "列": val(ui, "#ccCol"), "样本量方式": val(ui, "#ccNMode"), "样本量": val(ui, "#ccN"),
               "规则": val(ui, "#ccRules"), "控制限": val(ui, "#ccLimSrc")}
        want = {"图": "p", "列": "defects", "样本量方式": "const", "样本量": "100", "规则": "we", "控制限": "estimate"}
        ui.check(got == want, f"页面上填的参数不对：{got}，应为 {want}")
        ui.check(page.locator("#ccOut svg").count() > 0, "页面上没有画出 P 图")
        ui.check(page.evaluate("() => CC.req.size") == 100, f"页面请求的样本量 {page.evaluate('() => CC.req.size')}")
        check_alarm_line(ui, r["line"])
        ui.check("样本量 100" in r["line"] and "样本量（每次） 100" in r["text"], f"没写明样本量用的是页面默认 100：{r['text'][:300]}")
        return r["line"]
    rec.step(["AI操作-cc-1"], P, "本机 AI 程序画 P 图（只给数据集、列）",
             "切到质量控制图页，样本量按页面默认每次 100、规则默认西电；画出 P 图；那句话的第一次报警点和页面一致，写明默认值", s1, fatal=True)

    # ---------------------------------------------------------------- 2. 多元子组 T² 图
    def s2():
        r = drive(ui, console, "control_chart", {"dataset": tri, "chart": "t2", "columns": ["temperature", "pressure"]})
        ui.check(r["ok"], f"没有画成：{r['text'][:400]}")
        sel = page.evaluate("() => [...document.getElementById('ccCols').selectedOptions].map(o => o.value)")
        got = {"图": val(ui, "#ccChart"), "变量": sel, "子组方式": val(ui, "#ccSubMode"), "子组大小": val(ui, "#ccSize")}
        want = {"图": "t2", "变量": ["temperature", "pressure"], "子组方式": "size", "子组大小": "5"}
        ui.check(got == want, f"页面上填的参数不对：{got}，应为 {want}")
        ui.check(page.evaluate("() => JSON.stringify(CC.req.columns)") == '["temperature","pressure"]', "页面请求的变量列不对")
        ui.check(page.locator("#ccOut svg").count() > 0, "页面上没有画出 T² 图")
        check_alarm_line(ui, r["line"])
        ui.check("子组大小（每几行一个子组） 5" in r["text"], f"没写明子组大小用的是页面默认 5：{r['text'][:300]}")
        return r["line"]
    rec.step(["AI操作-cc-2"], P, "画 Hotelling T² 图（两个变量，不给子组）", "变量列多选照填，子组按页面默认每 5 行；画出图；报警点和页面一致", s2)

    # ---------------------------------------------------------------- 3. 运行图（以前在后台算，现在在页面上画）
    def s3():
        r = drive(ui, console, "control_chart", {"dataset": sim, "chart": "run", "column": "x"})
        ui.check(r["ok"], f"没有画成：{r['text'][:400]}")
        ui.check(val(ui, "#ccChart") == "run" and page.locator("#ccOut svg").count() > 0, "运行图没有画在页面上")
        ui.check(not page.locator("#ccRulesPanel").is_visible(), "运行图不应显示判异规则一块")
        want = page.evaluate("""() => { const m = CC.last.median_runs, u = CC.last.updown_runs;
            return { line: [`围绕中位数 ${fmt(m.observed)} 个游程`, `聚集 p = ${fmt(m.p_clustering)}`, `混合 p = ${fmt(m.p_mixtures)}`,
                            `趋势 p = ${fmt(u.p_trends)}`, `振荡 p = ${fmt(u.p_oscillation)}`],
                     cells: [m.p_clustering, m.p_mixtures, u.p_trends, u.p_oscillation].map(v => fmt(v, 4)) }; }""")
        cells = page.locator("#ccOut table td").all_inner_texts()
        for w in want["line"]:
            ui.check(w in r["line"], f"那句话里没有页面上的“{w}”：{r['line']}")
        for c in want["cells"]:
            ui.check(c in cells, f"页面的游程检验表格里没有 p 值 {c}：{cells[:20]}")
        return r["line"]
    rec.step(["AI操作-cc-3"], P, "画运行图（以前页面填不了、在后台算）", "在质量控制图页画出运行图；那句话里的游程数和 4 个 p 值和页面表格一致", s3)

    # ---------------------------------------------------------------- 4. 帕累托图
    def s4():
        r = drive(ui, console, "control_chart", {"dataset": tri, "chart": "pareto", "column": "cause"})
        ui.check(r["ok"], f"没有画成：{r['text'][:400]}")
        ui.check(val(ui, "#ccChart") == "pareto" and val(ui, "#ccOther") == "0.95", f"帕累托图设置不对：{val(ui, '#ccOther')}")
        info = page.evaluate("""() => { const r = CC.last, k = r.vital_few; return { k, n: r.n_categories, total: fmt(r.total),
            cum: k ? fmt(r.bars[k - 1].cum_pct, 2) : null }; }""")
        ui.check(f"{info['n']} 类" in r["line"] and f"共 {info['total']} 次" in r["line"], f"类别数、合计不对：{r['line']}｜页面 {info}")
        if info["k"]:
            ui.check(f"前 {info['k']} 类" in r["line"] and f"累计占 {info['cum']}%" in r["line"], f"累计占比不对：{r['line']}｜页面 {info}")
            ui.check(info["cum"] in " ".join(page.locator("#ccOut table td").all_inner_texts()), "页面表格里没有这个累计占比")
        ui.check("累计超过多少后合并为“其他” 0.95" in r["text"], f"没写明用了默认的 95%：{r['text'][:300]}")
        return r["line"]
    rec.step(["AI操作-cc-4"], P, "画帕累托图（类别列）", "画出帕累托图，合并阈值默认 95%；那句话里的类别数、前几类累计占比和页面表格一致", s4)

    # ---------------------------------------------------------------- 5. 自选判异规则、规则参数、剔除点、第一阶段
    def s5():
        r = drive(ui, console, "control_chart", {"dataset": sim, "chart": "imr", "column": "x", "rules": [1, 2, 3],
                                                 "rule_params": {"2": {"n": 7}}, "exclude": [5, 6], "phase1": 120})
        ui.check(r["ok"], f"没有画成：{r['text'][:400]}")
        ticks = page.evaluate("() => [1,2,3,4,5,6,7,8].filter(t => document.getElementById('ccR' + t).checked)")
        got = {"规则": val(ui, "#ccRules"), "勾选": ticks, "规则2点数": val(ui, "#ccR2_n"), "剔除": val(ui, "#ccExclude"),
               "第一阶段": val(ui, "#ccPhase1")}
        want = {"规则": "custom", "勾选": [1, 2, 3], "规则2点数": "7", "剔除": "5, 6", "第一阶段": "120"}
        ui.check(got == want, f"页面上填的参数不对：{got}，应为 {want}")
        req = page.evaluate("() => ({ rules: CC.req.rules, rp: CC.req.rule_params, ex: CC.last.excluded_points })")
        ui.check(req["rules"] == [1, 2, 3] and req["rp"] == {"2": {"n": 7}} and req["ex"] == [5, 6], f"页面请求不对：{req}")
        check_alarm_line(ui, r["line"])
        ui.check("剔除 2 个点" in r["line"], f"那句话没写剔除点：{r['line']}")
        return r["line"]
    rec.step(["AI操作-cc-5"], P, "I-MR 图：自选规则 1、2、3，规则 2 改成 7 点，剔除第 5、6 点，前 120 点估计控制限",
             "规则下拉框为“自选规则”、只勾 1–3、规则 2 的框为 7；剔除点和第一阶段照填；页面按这些设置画图，报警点一致", s5)

    # ---------------------------------------------------------------- 6. 没法算：不运行，页面不动；下一次没说的设置回到默认
    def s6():
        page.evaluate("() => { window.__ccMark = CC.last; }")
        r = drive(ui, console, "control_chart", {"dataset": wafer, "chart": "p", "column": "defects", "limits_from": "known", "p0": 1.5})
        ui.check(not r["ok"] and "没法计算" in r["text"] and "没有运行" in r["text"], f"p0 = 1.5 应拒绝运行：{r['text'][:300]}")
        ui.check(page.evaluate("() => window.__ccMark === CC.last") and val(ui, "#ccChart") == "imr",
                 "没法算时页面不应被改动（图和输入框应保持上一步的样子）")
        r2 = drive(ui, console, "control_chart", {"dataset": sim, "chart": "imr", "column": "x"})
        ui.check(r2["ok"], f"没有画成：{r2['text'][:300]}")
        got = {"规则": val(ui, "#ccRules"), "剔除": val(ui, "#ccExclude"), "第一阶段": val(ui, "#ccPhase1"), "规则2点数": val(ui, "#ccR2_n")}
        ui.check(got == {"规则": "we", "剔除": "", "第一阶段": "", "规则2点数": "8"}, f"上一次的设置没有回到页面默认：{got}")
        ui.check(page.evaluate("() => !CC.req.exclude && !CC.req.phase1 && CC.req.rules === 'we'"), "页面请求里还留着上一次的设置")
        return r["text"].split("\n")[0] + "｜" + r2["line"]
    rec.step(["AI操作-cc-6"], P, "让 AI 用已知不合格品率 p₀ = 1.5 画 P 图，再画一张只给列的 I-MR 图",
             "p₀ = 1.5 说明没法算、没有运行，页面不动；下一张图里上一次的自选规则、剔除点、第一阶段都回到页面默认", s6)

    # ---------------------------------------------------------------- 7. 判异规则的在控 ARL₀
    def s7():
        r = drive(ui, console, "rules_arl", {"rules": "nelson"})
        ui.check(r["ok"], f"没有算成：{r['text'][:400]}")
        ui.check(visible_tab(ui) == "tab-cc" and val(ui, "#ccRules") == "nelson", f"规则下拉框应为 nelson：{val(ui, '#ccRules')}")
        box = page.locator("#ccArl").inner_text()
        m = re.search(r"ARL₀ ≈ ([0-9.]+)", box)
        ui.check(m is not None and f"ARL₀ ≈ {m.group(1)}" in r["line"], f"那句话和页面上的不一致：{r['line']}｜页面：{box}")
        res = result_json(r["text"]) or {}
        ui.check(res.get("rules") and len(res["rules"]) == 8, f"结果里应列出 8 条规则：{str(res)[:200]}")
        return r["line"]
    rec.step(["AI操作-cc-7"], P, "估计 Nelson 8 条规则的在控 ARL₀", "质量控制图页的规则下拉框改成 Nelson，“在控 ARL₀”一行出数；那句话里的 ARL₀ 和页面一致", s7)

    # ---------------------------------------------------------------- 8. 预测
    def s8():
        r = drive(ui, console, "forecast", {"dataset": monthly, "column": "output", "model": "arima"})
        ui.check(r["ok"], f"没有算成：{r['text'][:400]}")
        ui.check(visible_tab(ui) == "tab-forecast", f"应切到预测页，实际 {visible_tab(ui)}")
        got = {"模型": val(ui, "#fcModel"), "p": val(ui, "#fcP"), "d": val(ui, "#fcD"), "q": val(ui, "#fcQ"), "最大阶": val(ui, "#fcMax"),
               "准则": val(ui, "#fcIc"), "期数": val(ui, "#fcH"), "水平": val(ui, "#fcLevel"), "规则": val(ui, "#fcRules"), "周期": val(ui, "#fcPeriod")}
        want = {"模型": "arima", "p": "auto", "d": "auto", "q": "auto", "最大阶": "2", "准则": "bic", "期数": "12", "水平": "0.95",
                "规则": "we", "周期": ""}
        ui.check(got == want, f"页面上填的参数不对：{got}，应为 {want}")
        # 页面上“预测值（共 N 期）”那张表（另有一张收起的“自动选阶”候选模型表）
        rows = page.evaluate("""() => { const d = [...document.querySelectorAll('#fcOut details')].find(x =>
            /预测值|Forecast/.test((x.querySelector('summary') || {}).textContent || '')); if (!d) return [];
            return [...d.querySelectorAll('tr')].map(tr => [...tr.querySelectorAll('td')].map(td => td.textContent.trim())).filter(r => r.length); }""")
        first = rows[0] if rows else []
        last = rows[-1] if rows else []
        ui.check(len(first) == 4 and f"第 {first[0]} 期 {first[1]}（95% 区间 {first[2]}–{first[3]}）" in r["line"],
                 f"那句话里的第一期预测和页面表格不一致：{r['line']}｜页面第一行 {first}")
        ui.check(len(last) == 4 and f"第 {last[0]} 期 {last[1]}" in r["line"], f"最后一期不一致：{r['line']}｜页面最后一行 {last}")
        ui.check("向后预测几期 12" in r["text"] and "自动选阶的准则 BIC" in r["text"], f"没写明默认值：{r['text'][:300]}")
        nflag = page.evaluate("""() => { const t = [...document.querySelectorAll('#fcOut table')].find(x =>
            [...x.querySelectorAll('th')].some(th => /触发的规则|Rules/.test(th.textContent))); return t ? t.querySelectorAll('tr').length - 1 : 0; }""")
        res = result_json(r["text"]) or {}
        ui.check(res.get("residual_alarms") == nflag, f"残差报警点数：结果 {res.get('residual_alarms')}，页面表格 {nflag} 行")
        ui.check((f"残差控制图 {nflag} 个报警点" if nflag else "残差控制图没有报警点") in r["line"], f"那句话里的残差报警点数和页面不一致：{r['line']}")
        return r["line"]
    rec.step(["AI操作-cc-8"], P, "对月度产量用 ARIMA 预测（只给模型）", "切到预测页，p、d、q 自动、预测 12 期等都是页面默认；那句话里的第一期、最后一期预测和区间和页面表格一致", s8)

    def s9():
        before = page.evaluate("() => { window.__fcMark = document.getElementById('fcOut').firstElementChild; return true; }")
        r = drive(ui, console, "forecast", {"dataset": monthly, "column": "output", "model": "holt_winters", "seasonal": "add"})
        ui.check(before and not r["ok"] and "period" in r["text"] and "没有运行" in r["text"], f"加法季节没有周期应不运行：{r['text'][:300]}")
        ui.check(page.evaluate("() => window.__fcMark === document.getElementById('fcOut').firstElementChild"), "没法算时预测页不应重算")
        # 不说季节、也不给周期：按页面说明不加季节项，照常算出来（以前页面默认设置除了月度示例都报错）
        r0 = drive(ui, console, "forecast", {"dataset": monthly, "column": "output", "model": "holt_winters"})
        ui.check(r0["ok"] and "不加季节项" in r0["text"], f"不给周期时应不加季节项照常算：{r0['text'][:300]}")
        ui.check(val(ui, "#fcSeasonal") == "none" and page.locator("#fcOut table").count() > 0, "预测页应选“无季节”并算出预测表")
        # 用户自己在页面上：默认“加法季节”、周期清空，点“计算”也能算出来
        reveal(page.locator("#fcSeasonal"))
        page.locator("#fcSeasonal").select_option("add")
        fill(page.locator("#fcPeriod"), "")
        page.evaluate("() => { window.__fcMark2 = document.getElementById('fcOut').firstElementChild; }")
        click(page.locator("#fcRun"))
        page.wait_for_function("() => window.__fcMark2 !== document.getElementById('fcOut').firstElementChild", timeout=60000)
        ui.check(not page.locator("#fcMsg.err").count() and page.locator("#fcOut table").count() > 0,
                 f"页面默认设置、周期空着点“计算”应能算：{page.locator('#fcMsg').inner_text()[:200]}")
        r2 = drive(ui, console, "forecast", {"dataset": monthly, "column": "output", "model": "arima", "p": 4})
        ui.check("没有在页面上运行" in r2["text"] and "只到 3" in r2["text"], f"p = 4 页面下拉框没有，应写明原因：{r2['text'][:300]}")
        ui.check(val(ui, "#fcP") == "auto", "页面上填不了的设置不应改动页面")
        return r["text"].split("\n")[0] + "｜" + r2["text"].split("\n")[0]
    rec.step(["AI操作-cc-9"], P, "让 AI 用加法季节 Holt-Winters 但不给周期；不说季节也不给周期；用户自己周期空着点计算；再让 AI 用 ARIMA p = 4",
             "第一次说明要给周期、没有运行；第二次和第三次按页面说明不加季节项照常算出；最后说明页面 p 下拉框只到 3（本机 AI 程序这一步不在页面上算）", s9)

    # ---------------------------------------------------------------- 10. 可解释报警（含超出常用范围的提醒）
    def s10():
        r = drive(ui, console, "explain_alarm", {"dataset": tri, "columns": ["temperature", "pressure", "flow"], "ref_rows": 600,
                                                 "arl0": 3000})
        ui.check(r["ok"], f"没有算成：{r['text'][:400]}")
        ui.check(visible_tab(ui) == "tab-alarm", f"应切到可解释报警页，实际 {visible_tab(ui)}")
        sel = page.evaluate("() => [...document.getElementById('alCols').selectedOptions].map(o => o.value)")
        got = {"变量": sel, "参考": val(ui, "#alRef"), "方法": val(ui, "#alMethod"), "窗口": val(ui, "#alWindow"), "ARL0": val(ui, "#alArl0"),
               "报警行": val(ui, "#alAlarm"), "起找": val(ui, "#alAfter"), "故障列": val(ui, "#alLabel")}
        want = {"变量": ["temperature", "pressure", "flow"], "参考": "600", "方法": "auto", "窗口": "200", "ARL0": "3000",
                "报警行": "", "起找": "", "故障列": ""}
        ui.check(got == want, f"页面上填的参数不对：{got}，应为 {want}")
        h2 = page.locator("#alOut h2").first.inner_text()
        m = re.search(r"第 (\S+) 行报警的解释", h2)
        ui.check(m is not None and f"解释了第 {m.group(1)} 行的报警" in r["line"], f"那句话和页面标题不一致：{r['line']}｜页面：{h2}")
        res = result_json(r["text"]) or {}
        ui.check(str(res.get("alarm_label")) == (m.group(1) if m else None), f"结果 JSON 的报警行 {res.get('alarm_label')} 和页面不一致")
        ui.check("超出常用范围" in r["text"], f"ARL0 = 3000 应提醒超出常用范围：{r['text'][:300]}")
        return r["line"]
    rec.step(["AI操作-cc-10"], P, "解释三变量过程的报警（参考 600 行，ARL0 取 3000）",
             "切到可解释报警页，变量多选照填、窗口等用页面默认；那句话的报警行和页面标题一致；提醒 ARL0 超出常用范围、照样运行", s10)

    # ---------------------------------------------------------------- 11. 机器学习监控
    def s11():
        r = drive(ui, console, "ml_monitor", {"dataset": tri, "columns": ["temperature", "pressure"], "method": "knn", "n_paths": 300})
        ui.check(r["ok"], f"没有算成：{r['text'][:400]}")
        ui.check(visible_tab(ui) == "tab-cc" and page.evaluate("() => document.getElementById('mlccPanel').open"), "应在质量控制图页打开机器学习监控")
        got = {"方法": val(ui, "#mlccMethod"), "路径": val(ui, "#mlccPaths"), "保留": val(ui, "#mlccHold"), "种子": val(ui, "#mlccSeed"),
               "第一阶段": val(ui, "#mlccPhase1"), "ARL0": val(ui, "#mlccArl0"), "k": val(ui, "#mlccPK")}
        want = {"方法": "knn", "路径": "300", "保留": "0.3", "种子": "1", "第一阶段": "", "ARL0": "", "k": "10"}
        ui.check(got == want, f"页面上填的参数不对：{got}，应为 {want}")
        cells = page.evaluate("""() => { const o = {}; document.querySelectorAll('#mlccOut table tr').forEach(tr => {
            const td = tr.querySelectorAll('td'); if (td.length >= 2) o[td[0].innerText.trim()] = td[1].innerText.trim(); }); return o; }""")
        h = cells.get("控制限 h")
        ui.check(h and f"控制限 h = {h}" in r["line"], f"那句话里的控制限和页面不一致：{r['line']}｜页面 {h}")
        fa = cells.get("第二阶段首次报警（行）")
        ui.check(fa and ((fa == "无" and "没有报警" in r["line"]) or f"首次报警在第 {fa} 行" in r["line"]),
                 f"首次报警和页面不一致：{r['line']}｜页面 {fa}")
        ui.check("多变量 200" in r["text"], f"没写明目标 ARL₀ 用页面默认（多变量 200）：{r['text'][:300]}")
        return r["line"]
    rec.step(["AI操作-cc-11"], P, "用 kNN 做机器学习监控（两个变量，自助法路径 300）",
             "质量控制图页打开“机器学习监控”，方法、路径数照填，保留比例、种子、k 等用页面默认；那句话里的控制限、首次报警和页面一致", s11)
