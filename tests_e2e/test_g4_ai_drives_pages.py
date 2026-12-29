"""第 4 组：AI 操作页面（真实浏览器）。

AI 不再在后台算完把数字塞回对话，而是像人一样在页面上填参数、点运行，图留在那一页上；对话里一步一行。
从对话开始走到页面出图，逐项核对：页面上填的参数和要求的一致、没说的参数是页面默认值、页面画出了图、
对话里那句话（第几个点报警）和页面上的结果一致、用户能接着改参数再跑；没法算的值不运行；
页面填不了的设置改在后台算并写明；本机 AI 程序（Claude Code / Codex 经本机工具接口）走同一套页面操作。

AI 用 g4_fakeai.py 的模拟服务（回答由提问里的指令决定，不是真的大模型）；本机 AI 程序用本机工具接口
（spc_lab.studio.mcp_server）按 MCP 协议直接调用，没有真的 Claude Code / Codex 登录。
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from playwright.sync_api import expect

from g4_fakeai import fakeai  # noqa: F401 —— 夹具
from g4_lib import api, go, rec  # noqa: F401
from test_g4_ai import configure, tools
from helpers import click, fill

P = "AI 操作页面"
ROOT = Path(__file__).resolve().parents[1]


def ask(ui, text, where="ai", timeout=120000):
    """在 AI 助手页（where="ai"）或右下角“问 AI”（where="dock"）提问，等回答出来，返回回答气泡。"""
    page = ui.page
    log = page.locator("#aiLog" if where == "ai" else "#dockLog")
    inp = page.locator("#aiInput" if where == "ai" else "#dockInput")
    btn = page.locator("#aiSend" if where == "ai" else "#dockSend")
    n = log.locator(".bubble.ai").count()
    inp.fill(text)
    btn.click()
    t0 = time.time()
    while log.locator(".bubble.ai").count() == n and time.time() - t0 < 10:
        page.wait_for_timeout(100)
    b = log.locator(".bubble.ai").last
    expect(b).not_to_have_text(re.compile("正在思考和计算|Thinking and computing"), timeout=timeout)
    return b


def lines(b):
    return [x.strip() for x in b.locator(".pageline").all_inner_texts()]


def first_alarm_in(text):
    m = re.search(r"第 (\S+?) 个点第一次报警", text)
    return m.group(1) if m else None


def val(ui, sel):
    return ui.page.locator(sel).input_value()


def visible_tab(ui):
    return ui.page.evaluate("() => { const s = document.querySelector('main > section.tab:not(.hidden)'); return s ? s.id : ''; }")


def test_g4_ai_drives_pages(ui, rec, fakeai, console):
    page = ui.page
    configure(ui, fakeai)
    made = api(ui, "/api/data/simulate", {"fault": {"type": "mean_shift", "delta": 2, "tau": 121}, "length": 200,
                                          "seed": 11, "name": "AI操作页面-测试数据"})
    ds = made["json"]["dataset"]["id"]
    page.evaluate("async () => { if (typeof refreshDatasets === 'function') await refreshDatasets(); }")
    st = {}

    # ---------------------------------------------------------------- 1. 质量控制图：从 AI 助手页提问
    def s1():
        b = ask(ui, "给这份数据画 EWMA 图，λ 取 0.15 " + tools(("control_chart", {"dataset": ds, "column": "x", "chart": "ewma", "lam": 0.15})))
        st["b1"] = b
        tab = visible_tab(ui)
        ui.check(tab == "tab-cc", f"应切到质量控制图页，实际显示 {tab}")
        got = {"数据集": val(ui, "#ccDs"), "图": val(ui, "#ccChart"), "列": val(ui, "#ccCol"), "λ": val(ui, "#ccLam"), "L": val(ui, "#ccLw"),
               "规则": val(ui, "#ccRules"), "控制限": val(ui, "#ccLimSrc")}
        want = {"数据集": ds, "图": "ewma", "列": "x", "λ": "0.15", "L": "3", "规则": "we", "控制限": "estimate"}
        ui.check(got == want, f"页面上填的参数不对：{got}，应为 {want}")
        ui.check(page.locator("#ccOut svg").count() > 0, "质量控制图页上没有画出图")
        ls = lines(b)
        ui.check(len(ls) == 1, f"对话里应有一行页面步骤，实际：{ls}")
        line = ls[0] if ls else ""
        ui.check("在“质量控制图”页画了" in line and "λ=0.15" in line and "L=3" in line, f"对话里那句话不对：{line}")
        page_first = page.evaluate("""() => { let best = null; (CC.last.panels || []).forEach(p => (p.flagged || []).slice(0, 1).forEach(f => {
            if (best === null || f.i < best.i) best = { i: f.i, x: p.x[f.i] }; })); return best ? String(best.x) : null; }""")
        ui.check(first_alarm_in(line) == page_first and page_first is not None,
                 f"对话里说第 {first_alarm_in(line)} 个点第一次报警，页面上的结果是第 {page_first} 个点")
        ui.check("EWMA 控制限宽度 L 3" in line and "判异规则 西方电气 4 条" in line, f"没说明用了哪些默认值：{line}")
        # 交给模型的结果里也写着用了哪些默认值（模拟模型把工具结果前 400 字放进回答）
        ui.check("on_page" in b.inner_text() or "first_alarm_point" in b.inner_text() or "chart" in b.inner_text(),
                 "模型没有收到页面那一次的结果")
        dock = page.locator("#dock")
        ui.check(dock.is_visible(), "从 AI 助手页出发去别的页操作时，应打开右下角“问 AI”接着显示对话")
        ui.check(page.locator("#dockLog .pageline").count() >= 1, "右下角“问 AI”里没有显示这次的步骤")
        return f"{line}｜页面参数 {got}"
    rec.step(["AI操作-1"], P, "在 AI 助手页让 AI 画 EWMA 图（只说 λ=0.15）",
             "切到质量控制图页，λ 填 0.15、L 是默认 3、规则默认西电；页面画出图；对话里一行写做了什么、第几个点报警、用了哪些默认值，和页面结果一致",
             s1, fatal=True)

    def s2():
        before = page.evaluate("() => CC.last")
        fill(page.locator("#ccLam"), "0.3")       # 和用户一样：设置面板收起时先展开
        click(page.locator("#ccRun"))
        page.wait_for_function("(b) => CC.last && CC.last !== b && document.getElementById('ccRun').disabled === false",
                               arg=before, timeout=30000)
        lam = page.evaluate("() => CC.req.lam")
        ui.check(lam == 0.3, f"接手改 λ 后重画，用的 λ 应为 0.3，实际 {lam}")
        return f"重画用 λ={lam}"
    rec.step(["AI操作-2"], P, "AI 画完后，用户自己把 λ 改成 0.3 再点“画控制图”", "页面照用户改的值重画（AI 填的参数可以接着改）", s2)

    def s3():
        before = page.evaluate("() => CC.req && CC.req.lam")
        b = ask(ui, "λ 取 1.5 " + tools(("control_chart", {"dataset": ds, "column": "x", "chart": "ewma", "lam": 1.5})), where="dock")
        ls = lines(b)
        line = ls[0] if ls else ""
        ui.check("没有运行" in line and "没法计算" in line, f"λ=1.5 应直接说明没法算、不运行，实际：{line}")
        after = page.evaluate("() => CC.req && CC.req.lam")
        ui.check(after == before and val(ui, "#ccLam") == "0.3", f"λ 没法算时页面不应被改动：λ 框 {val(ui, '#ccLam')}，上次运行 {after}")
        return line
    rec.step(["AI操作-3"], P, "在右下角“问 AI”里让 AI 用 λ=1.5", "说明 λ 必须在 (0, 1] 内、没有运行，页面不动", s3)

    def s4():
        b = ask(ui, "λ 取 0.6 " + tools(("control_chart", {"dataset": ds, "column": "x", "chart": "ewma", "lam": 0.6})), where="dock")
        line = (lines(b) or [""])[0]
        ui.check(val(ui, "#ccLam") == "0.6", f"超出常用范围但能算的值应照用：λ 框是 {val(ui, '#ccLam')}")
        ui.check("超出常用范围" in line, f"应提醒 λ=0.6 超出常用范围：{line}")
        return line
    rec.step(["AI操作-4"], P, "让 AI 用 λ=0.6（超出常用范围 0.05–0.3）", "照 0.6 画，并提醒一句", s4)

    # ---------------------------------------------------------------- 2. 单条路径与 ARL
    def s5():
        b = ask(ui, "跑一条路径：CUSUM k=0.75，目标 ARL₀ 500，400 个点，第 201 个点起均值偏移 1.5σ " + tools(
            ("run_path_demo", {"charts": [{"type": "cusum", "k": 0.75}], "target_arl0": 500, "length": 400,
                               "fault": {"type": "mean_shift", "delta": 1.5, "tau": 201}})), where="dock", timeout=300000)
        tab = visible_tab(ui)
        ui.check(tab == "tab-sim", f"应切到单条路径与 ARL 页，实际 {tab}")
        got = {"目标ARL0": val(ui, "#target"), "长度": val(ui, "#length"), "τ": val(ui, "#tau"), "δ": val(ui, "#delta"),
               "故障": val(ui, "#ftype"), "种子": val(ui, "#seed")}
        want = {"目标ARL0": "500", "长度": "400", "τ": "201", "δ": "1.5", "故障": "mean_shift", "种子": "20261212"}
        ui.check(got == want, f"页面上填的参数不对：{got}，应为 {want}")
        rows = page.evaluate("() => readCharts(false)")
        ui.check(len(rows) == 1 and rows[0]["type"] == "cusum" and abs(rows[0]["k"] - 0.75) < 1e-9, f"控制图一栏不对：{rows}")
        ui.check(page.locator("#pathOut svg").count() >= 2, "单条路径页上没有画出图")
        line = (lines(b) or [""])[0]
        fa = page.evaluate("() => lastPath && lastPath.charts[0].first_alarm")
        ui.check(first_alarm_in(line) == (str(fa) if fa else None), f"对话里说第 {first_alarm_in(line)} 个点报警，页面上是 {fa}")
        ui.check("随机种子 20261212" in line, f"没说明用了默认的随机种子：{line}")
        if fa:
            ui.check(("误报" in line) if fa < 201 else (f"故障开始后第 {fa - 201 + 1} 个点" in line),
                     f"第 {fa} 个点报警，故障从第 201 个点开始：对话里应写明是误报还是故障后第几个点：{line}")
        return f"{line}｜页面参数 {got}"
    rec.step(["AI操作-5"], P, "在右下角“问 AI”里让 AI 跑单条路径（CUSUM k=0.75、ARL₀ 500、400 点、τ=201、δ=1.5）",
             "切到单条路径与 ARL 页，各项照填、种子用默认；页面画出图；对话里第几个点报警和页面汇总一致", s5)

    # ---------------------------------------------------------------- 3. 生成模拟数据
    def s6():
        b = ask(ui, "生成 250 行数据，第 151 行起均值偏移 2σ " + tools(
            ("simulate_dataset", {"length": 250, "fault": {"type": "mean_shift", "delta": 2, "tau": 151}, "name": "AI生成的数据"})),
            where="dock")
        tab = visible_tab(ui)
        ui.check(tab == "tab-data", f"应切到数据页，实际 {tab}")
        got = {"行数": val(ui, "#simLen"), "故障": val(ui, "#simFault"), "δ": val(ui, "#simDelta"), "τ": val(ui, "#simTau"),
               "均值": val(ui, "#simMean"), "标准差": val(ui, "#simSd"), "种子": val(ui, "#simSeed")}
        want = {"行数": "250", "故障": "mean_shift", "δ": "2", "τ": "151", "均值": "0", "标准差": "1", "种子": "1"}
        ui.check(got == want, f"生成器上填的参数不对：{got}，应为 {want}")
        rows = page.evaluate("() => (DATASETS.find(d => d.name === 'AI生成的数据') || {}).rows")
        ui.check(rows == 250, f"数据集“AI生成的数据”应有 250 行，实际 {rows}")
        line = (lines(b) or [""])[0]
        ui.check("250 行" in line and "从第 151 行开始" in line, f"对话里那句话不对：{line}")
        return line
    rec.step(["AI操作-6"], P, "让 AI 生成 250 行、第 151 行起偏移 2σ 的数据", "切到数据页，生成器照填，生成一份 250 行的数据集；对话里写明", s6)

    # ---------------------------------------------------------------- 4. 页面填不了的设置：后台算并写明
    # 运行图现在在质量控制图页上画（tests_e2e/test_drive_cc.py）；页面上确实没有的选项（帕累托图“累计超过 80% 合并为其他”，
    # 下拉框只有 95%、90%、不合并）照旧在后台算
    def s7():
        b = ask(ui, "画帕累托图，累计超过 80% 合并 " + tools(("control_chart", {"dataset": ds, "column": "x", "chart": "pareto",
                                                                           "other_after": 0.8})), where="dock")
        line = (lines(b) or [""])[0]
        ui.check("后台算的" in line and "三个选项" in line, f"应写明这一步在后台算的、原因：{line}")
        ui.check(b.locator(".pageline button").count() == 0, "后台算的步骤不应有“去看”按钮")
        return line
    rec.step(["AI操作-7"], P, "让 AI 用页面上没有的选项画帕累托图（累计 80% 合并）", "照旧在后台算出结果，并写明“这一步在后台算的”和原因", s7)

    # ---------------------------------------------------------------- 5. “去看”
    def s8():
        b = page.locator("#dockLog .pageline").first     # 第一步的那一行（右下角“问 AI”里也有一份）
        go_btn = b.locator("button").first
        ui.check(go_btn.count() == 1, "第一步应有“去看”按钮")
        go_btn.click()
        ui.check(visible_tab(ui) == "tab-cc", f"点“去看”应回到质量控制图页，实际 {visible_tab(ui)}")
        det = b.locator("details").first
        det.locator("summary").click()
        txt = det.inner_text()
        ui.check('"lam": 0.15' in txt, "技术细节里应有输入原文")
        return "回到质量控制图页；技术细节可展开"
    rec.step(["AI操作-8"], P, "点第一步的“去看”，展开“技术细节”", "回到那一页；输入和结果原文还能看", s8)

    # ---------------------------------------------------------------- 6. 本机 AI 程序（套餐方式）
    acc_file = Path(console.home) / "agent-access.json"

    def mcp(msgs):
        env = dict(os.environ, SPC_LAB_HOME=str(console.home), PYTHONPATH=str(ROOT / "spc-lab"))
        p = subprocess.run([sys.executable, "-m", "spc_lab.studio.mcp_server"], input="".join(json.dumps(m) + "\n" for m in msgs),
                           capture_output=True, text=True, env=env, timeout=600)
        return [json.loads(x) for x in p.stdout.splitlines() if x.strip()]

    def s9():
        go(ui, "AI 助手")
        panel = page.locator("#agentPanel")
        ui.check(panel.is_visible(), "AI 助手页上没有“用 Claude Code / Codex 的套餐”这一块")
        r = mcp([{"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "list_datasets", "arguments": {}}}])
        ui.check(r and r[0]["result"]["isError"] and "允许本机 AI 程序" in r[0]["result"]["content"][0]["text"],
                 f"开关没打开时本机 AI 程序应连不上，并说明要打开开关：{r}")
        page.locator("#agentOn").check()
        expect(page.locator("#agentMsg")).to_contain_text("已打开", timeout=10000)
        ui.check(acc_file.exists(), "打开开关后应写出访问令牌文件")
        txt = panel.inner_text()
        ui.check("claude mcp add --scope user spc-console" in txt and "[mcp_servers.spc-console]" in txt and "tool_timeout_sec = 600" in txt,
                 "接入步骤里应有 Claude Code 的命令和 Codex 的设置")
        ui.check("Ensemble" in txt and "只让一个成员" in txt, "接入步骤里应写明 Ensemble 只让一个成员操作页面")
        return "开关打开，令牌文件已写；接入步骤齐全"
    rec.step(["AI操作-9"], P, "AI 助手页：没开开关时本机 AI 程序连不上；打开“允许本机 AI 程序操作控制台”",
             "没开时说明要打开开关；打开后写出令牌文件，显示 Claude Code / Codex / Ensemble 的接入步骤", s9)

    def s10():
        r = mcp([{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                                                                                "clientInfo": {"name": "e2e"}}},
                 {"jsonrpc": "2.0", "method": "notifications/initialized"},
                 {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                 {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                  "params": {"name": "control_chart", "arguments": {"dataset": ds, "column": "x", "chart": "cusum", "k": 0.4, "h": 5}}},
                 {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                  "params": {"name": "control_chart", "arguments": {"dataset": ds, "column": "x", "chart": "ewma", "lam": 2}}}])
        names = [t["name"] for t in r[1]["result"]["tools"]]
        need = {"list_datasets", "preview_dataset", "list_chart_methods", "control_chart", "run_path_demo", "simulate_dataset"}
        banned = {"request_delete_datasets", "load_tool_group", "list_tool_groups"}
        ui.check(need <= set(names) and not (banned & set(names)), f"开放的工具不对：{names}")
        res = r[2]["result"]
        text = res["content"][0]["text"]
        ui.check(not res["isError"], f"本机 AI 程序画 CUSUM 图失败：{text[:300]}")
        ui.check(visible_tab(ui) == "tab-cc", f"本机 AI 程序调用后应切到质量控制图页，实际 {visible_tab(ui)}")
        got = {"图": val(ui, "#ccChart"), "k": val(ui, "#ccK"), "h": val(ui, "#ccH"), "FIR": val(ui, "#ccFir")}
        ui.check(got == {"图": "cusum", "k": "0.4", "h": "5", "FIR": "0"}, f"页面上填的参数不对：{got}")
        ui.check(page.locator("#ccOut svg").count() > 0, "页面上没有画出 CUSUM 图")
        page_first = page.evaluate("""() => { let best = null; (CC.last.panels || []).forEach(p => (p.flagged || []).slice(0, 1).forEach(f => {
            if (best === null || f.i < best.i) best = { i: f.i, x: p.x[f.i] }; })); return best ? String(best.x) : null; }""")
        ui.check(first_alarm_in(text) == page_first, f"本机 AI 程序拿到的是第 {first_alarm_in(text)} 个点，页面上是 {page_first}")
        ui.check("k=0.4" in text and "h=5" in text and "快速初始响应" in text, f"结果里没写清参数和默认值：{text[:300]}")
        bad = r[3]["result"]
        ui.check(bad["isError"] and "没法计算" in bad["content"][0]["text"], f"λ=2 应被拒绝：{bad}")
        return text.split("\n")[0] + "｜" + text.split("\n")[1]
    rec.step(["AI操作-10"], P, "本机 AI 程序按 MCP 协议：列工具、画 CUSUM 图（k=0.4、h=5）、用 λ=2 画 EWMA",
             "开放看数据和页面工具、不开放删除；切到质量控制图页照填并画图，返回的那句话和页面结果一致、写明默认值；λ=2 拒绝运行", s10)

    def s11():
        go(ui, "AI 助手")
        page.locator("#agentOn").uncheck()
        expect(page.locator("#agentMsg")).to_contain_text("已关闭", timeout=10000)
        ui.check(not acc_file.exists(), "关掉开关后应删掉令牌文件")
        r = mcp([{"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "list_datasets", "arguments": {}}}])
        ui.check(r[0]["result"]["isError"], "关掉开关后本机 AI 程序应不能再调用")
        return "已关闭，令牌文件删除，不能再调用"
    rec.step(["AI操作-11"], P, "关掉开关", "令牌文件删除，本机 AI 程序不能再调用", s11)

    rec.untested(["AI操作-12"], P, "接真实的大模型（Claude、DeepSeek 等）走一遍", "要用户自己的密钥；这里用模拟模型，只测控制台这一侧")
    rec.untested(["AI操作-13"], P, "在真的 Claude Code / Codex 里（用户自己的套餐登录）对话、由它调用控制台",
                 "云端没有用户的套餐登录；这里用同一个本机工具接口按 MCP 协议直接调用")
    rec.untested(["AI操作-14"], P, "在 Orca 的 Ensemble 里由成员调用控制台", "云端没有 Orca 和 Ensemble；成员是普通的 Claude Code / Codex 会话，接法同上")
