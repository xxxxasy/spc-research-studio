"""AI 操作页面（explain 组）：可解释性设计页、定义统计量页、文献知识库“问知识库”、研究笔记本“新建研究方案”、绘图页。

按本机 AI 程序的方式（MCP 协议，drive_lib.drive）调用页面工具：控制台窗口（这个浏览器页面）切页、填参数、点运行。
每一步核对：切到了对的页面；页面输入框里的值 = 给的值和页面默认值；页面上出了结果；返回的那句话 / 结果 JSON 里的
关键数字 = 页面上显示的；超出常用范围时提醒、没法算时不运行（页面什么都没跑）。会换掉编辑区原有内容的两页
（定义统计量、绘图）还核对“恢复原来的内容”按钮能把用户自己写的东西找回来。
数据只用模拟数据和控制台自带的文献卡片；报警诊断用一个测试用的插件（通用的 T² 示例，用完删掉）。
"""
from __future__ import annotations

import re
import shutil
import textwrap

from drive_lib import agent_on, drive, result_json, tools_list, val, visible_tab
from g4_lib import api, rec  # noqa: F401 —— 夹具
from helpers import fill, side

P = "AI 操作页面 · 可解释性 / 方法设计 / 文字类页面"
FORMULA_USER = "param c = 0.4\nz = c*x + (1-c)*z_prev\nstat = abs(z)"          # 模拟“用户自己写在编辑区里的”公式
FORMULA_AI = "param b = 0.3\nw = b*abs(x) + (1-b)*w_prev\nstat = w"           # AI 要验证 / 保存的公式
STAT_3 = "stat = sum(square(white(x)))"                                        # 不在可解释性页常见统计量里的多元公式

PLUGIN_INIT = '''
"""测试用插件（验收测试临时放进来，用完删掉）：T² 统计量，报警时诊断为“偏离最大的变量”。"""
from .chart import E2EDiag

CHARTS = [E2EDiag]
'''
PLUGIN_CHART = '''
import numpy as np
from spc_lab.charts.base import Param
from spc_lab.charts.multivariate import MultivariateChart


class E2EDiag(MultivariateChart):
    key = "e2e_demo_diag"
    title = "验收测试用带诊断的 T²"
    detects = "测试"
    PARAMS = (Param("scale", 1.0, "缩放", lo=0.1, hi=10.0),)

    def prepare(self):
        self.names = [f"x{j + 1}" for j in range(self.p)]

    def start(self, n):
        return {"last": np.zeros((n, self.p))}

    def step(self, st, y, t):
        w = self._w(y)
        st["last"] = w
        return self.scale * np.sum(w * w, axis=1)

    def diagnose_state(self, st, i=0):
        j = int(np.argmax(np.abs(st["last"][i])))
        return {"type": "mean", "vars": [self.names[j]], "text": f"偏离最大的是 {self.names[j]}"}

    def monitor(self, x, h, standardized=False):
        y = np.asarray(x, dtype=float)
        st = self.start(1)
        stat, diag = np.empty(len(y)), []
        for t in range(1, len(y) + 1):
            stat[t - 1] = self.step(st, y[t - 1:t], t)[0]
            if stat[t - 1] > h and len(diag) < 20:
                diag.append({"t": t, **self.diagnose_state(st)})
        return {"stat": stat, "h": float(h), "diagnosis": diag}

    def coldstart(self, X, h, m_confirm=30):
        r = self.monitor(X, h, True)
        lib = [{"id": 0, "n": len(r["diagnosis"]), "kind": "mean", "vars": ["x1"]}] if r["diagnosis"] else []
        for e in r["diagnosis"]:
            e["library_action"] = "测试"
        return {"stat": r["stat"], "events": r["diagnosis"], "library": lib}
'''


def first_alarm(line):
    m = re.search(r"第 (\d+) (?:个点|行)第一次报警", line)
    return int(m.group(1)) if m else None


def first_pick(ui, out_id):
    """可解释性页“报警时刻”下拉框第一项：t = 63：x3、x2、x4 → (63, ['x3', 'x2', 'x4'])"""
    t = ui.page.evaluate(f"() => {{ const o = document.querySelector('#{out_id} select option'); return o ? o.textContent : ''; }}")
    m = re.match(r"t = (\d+)(?:：(.*))?", t or "")
    return (int(m.group(1)), [x for x in (m.group(2) or "").split("、") if x]) if m else (None, [])


def checked(ui, box_id):
    return ui.page.evaluate(f"() => [...document.querySelectorAll('#{box_id} input:checked')].map(i => i.value)")


def test_drive_explain(ui, rec, console):
    page = ui.page
    agent_on(ui)
    made = api(ui, "/api/data/simulate", {"process": {"dim": 3}, "fault": {"type": "mean_shift", "delta": 2.5, "tau": 121},
                                          "length": 240, "seed": 21, "name": "AI操作-可解释-三元模拟数据"})
    assert made.get("status") == 200, made
    ds = made["json"]["dataset"]["id"]
    page.evaluate("async () => { if (typeof refreshDatasets === 'function') await refreshDatasets(); }")
    # 窗口开始问“有没有要在页面上做的事”以后再调用（刚打开的页面要过一两秒才第一次问）
    for _ in range(60):
        if (api(ui, "/api/agent/status", {}).get("json") or {}).get("window_open"):
            break
        page.wait_for_timeout(500)
    st = {}

    # ---------------------------------------------------------------- 可解释性设计页：一、检查
    def s1():
        r = drive(ui, console, "interpret_check", {})
        ui.check(r["ok"], f"应在页面上算出来：{r['text'][:400]}")
        ui.check(visible_tab(ui) == "tab-explain", f"应切到可解释性设计页，实际显示 {visible_tab(ui)}")
        got = {"统计量": val(ui, "#xplSource"), "p": val(ui, "#xplDim"), "ρ": val(ui, "#xplCorr")}
        ui.check(got == {"统计量": "preset:T2", "p": "4", "ρ": "0.5"}, f"页面上填的不是页面默认值：{got}")
        pg = page.evaluate("() => XPL_CHECK && { cls: XPL_CHECK.class, def: XPL_CHECK.default_method, "
                           "badge: document.querySelector('#xplCheckOut .xpl-badge').textContent, "
                           "label: (XPL_CHECK.methods.find(m => m.key === XPL_CHECK.default_method) || {}).label }")
        ui.check(bool(pg), "页面上没有检查结果")
        line = r["line"]
        ui.check(pg["badge"] in line and pg["label"] in line and "p = 4" in line, f"那句话和页面结果对不上：{line}｜页面 {pg}")
        js = result_json(r["text"]) or {}
        ui.check(js.get("default_method") == pg["def"] and js.get("class") == pg["cls"], f"结果 JSON 和页面不一致：{js.get('class')}/{js.get('default_method')}")
        ui.check("Hotelling" in r["text"] and "变量个数 p 4" in r["text"] and "变量间相关 ρ（模拟用） 0.5" in r["text"],
                 f"没说明用了哪些默认值：{r['text'][:300]}")
        return f"{line}｜页面 {got}"
    rec.step(["AI操作-explain-1"], P, "interpret_check 什么都不给", "切到可解释性设计页，统计量 = 第一项 Hotelling T²、p = 4、ρ = 0.5；页面出检查结果；那句话的类别、推荐方法和页面一致，并写明用了哪些默认值", s1, fatal=True)

    def s2():
        page.evaluate("() => { window.__xc = XPL_CHECK; }")
        r = drive(ui, console, "interpret_check", {"corr": 0.99})
        ui.check(not r["ok"] and "没法计算" in r["text"], f"ρ = 0.99 应说明没法算、不运行：{r['text'][:300]}")
        ui.check(page.evaluate("() => XPL_CHECK === window.__xc") and val(ui, "#xplCorr") == "0.5",
                 f"没法算时页面不应改动：ρ 框 {val(ui, '#xplCorr')}")
        w = drive(ui, console, "interpret_check", {"dim": 12})
        ui.check(w["ok"] and "超出常用范围" in w["text"] and val(ui, "#xplDim") == "12" and "p = 12" in w["line"],
                 f"p = 12 应照跑并提醒：{w['text'][:300]}｜p 框 {val(ui, '#xplDim')}")
        return f"{r['text'][:120]}｜{w['line'][:120]}"
    rec.step(["AI操作-explain-2"], P, "interpret_check：ρ = 0.99（没法算）、p = 12（超出常用范围）", "0.99 不运行、页面不动；12 照跑并提醒一句", s2)

    def s3():
        r = drive(ui, console, "interpret_check", {"text": STAT_3, "dim": 3})
        ui.check(r["ok"], f"应在页面上算出来：{r['text'][:400]}")
        ui.check(val(ui, "#xplSource") == "editor" and val(ui, "#methodText") == STAT_3,
                 f"不在常见统计量里的公式应写进“定义统计量”页的编辑区再选它：来源 {val(ui, '#xplSource')}，编辑区 {val(ui, '#methodText')!r}")
        ui.check(page.evaluate("() => XPL_CHECK.p") == 3 and "p = 3" in r["line"], r["line"])
        ui.check(page.locator("#aiRestore-method").count() == 0, "编辑区原来是空白模板，不应提示恢复")
        return r["line"]
    rec.step(["AI操作-explain-3"], P, "interpret_check 给一个页面下拉框里没有的多元公式",
             "像用户一样把公式写进“定义统计量”页编辑区、来源选“编辑区里的统计量”，在可解释性页算出检查结果", s3)

    # ---------------------------------------------------------------- 二、分解
    def s4():
        r = drive(ui, console, "interpret_decompose", {"data": {"delta": 2.5, "shift_vars": [1], "seed": 3}})
        ui.check(r["ok"], f"应在页面上算出来：{r['text'][:400]}")
        got = {"来源": val(ui, "#xplData"), "长度": val(ui, "#xplLen"), "τ": val(ui, "#xplTau"), "δ": val(ui, "#xplDelta"),
               "种子": val(ui, "#xplSeed"), "偏移变量": checked(ui, "xplShiftVars"), "方法": val(ui, "#xplMethod"),
               "ARL0": val(ui, "#xplArl0"), "h": val(ui, "#xplH"), "统计量": val(ui, "#xplSource"), "p": val(ui, "#xplDim")}
        want = {"来源": "sim", "长度": "200", "τ": "101", "δ": "2.5", "种子": "3", "偏移变量": ["1"], "方法": "auto",
                "ARL0": "200", "h": "", "统计量": "preset:T2", "p": "4"}
        ui.check(got == want, f"页面上填的不对：{got}，应为 {want}")
        ui.check(page.locator("#xplDecOut svg").count() >= 2, "分解结果没画出图")
        t, top = first_pick(ui, "xplDecOut")
        line = r["line"]
        ui.check(t is not None and first_alarm(line) == t, f"那句话说第 {first_alarm(line)} 个点第一次报警，页面上是 t = {t}")
        ui.check("、".join(top) in line, f"带头变量和页面不一致：页面 {top}｜{line}")
        js = result_json(r["text"]) or {}
        ui.check((js.get("alarms") or [None])[0] == t, f"结果 JSON 的报警点 {js.get('alarms')} 和页面 {t} 不一致")
        st["dec_t"] = t
        return line
    rec.step(["AI操作-explain-4"], P, "interpret_decompose：δ = 2.5、只在 x2 上偏移、种子 3（其余不说）",
             "长度 200、τ 101、ARL₀ 200、方法自动、统计量 T² 都是页面默认；页面画出分解图；第一次报警点和带头变量与页面下拉框第一项一致", s4)

    def s5():
        r = drive(ui, console, "interpret_decompose", {"method": "myt", "data": {"source": "dataset", "dataset": ds, "columns": ["x3", "x1", "x2"]}})
        ui.check(r["ok"], f"应在页面上算出来：{r['text'][:400]}")
        got = {"来源": val(ui, "#xplData"), "数据集": val(ui, "#xplDataset"), "列": sorted(checked(ui, "xplColumns")), "方法": val(ui, "#xplMethod"),
               "第一阶段": val(ui, "#xplPhase1")}
        want = {"来源": "dataset", "数据集": ds, "列": ["x1", "x2", "x3"], "方法": "myt", "第一阶段": ""}
        ui.check(got == want, f"页面上填的不对：{got}，应为 {want}")
        t, _ = first_pick(ui, "xplDecOut")
        ui.check(first_alarm(r["line"]) == t and "行第一次报警" in r["line"], f"{r['line']}｜页面 t = {t}")
        h = drive(ui, console, "interpret_decompose", {"data": {"length": 80}})
        ui.check(not h["ok"] and "没法计算" in h["text"] and "τ = 101" in h["text"], f"长度 80 而 τ 默认 101 时应不运行：{h['text'][:200]}")
        ui.check(val(ui, "#xplLen") != "80", "没法算时页面不应改动")
        return f"{r['line']}｜{h['text'][:100]}"
    rec.step(["AI操作-explain-5"], P, "interpret_decompose 用三元模拟数据集（列 x3、x1、x2，MYT 分解）；再给长度 80（默认 τ 101 超出）",
             "页面切到“我的数据集”、选对数据集和三列，算出 MYT 分解，那句话按行号说第一次报警；长度 80 时说明 τ 超出、不运行", s5)

    # ---------------------------------------------------------------- 三、可解释模型
    def s6():
        r = drive(ui, console, "interpret_model", {"model": "sparse_ae", "params": {"epochs": 300}, "data": {"delta": 3}})
        ui.check(r["ok"], f"应在页面上算出来：{r['text'][:400]}")
        got = {"模型": val(ui, "#xplModel"), "轮数": val(ui, "#xplEpochs"), "γ": val(ui, "#xplGamma"), "平滑": val(ui, "#xplSmooth"),
               "来源": val(ui, "#xplData"), "δ": val(ui, "#xplDelta"), "种子": val(ui, "#xplSeed"), "偏移变量": checked(ui, "xplShiftVars")}
        want = {"模型": "sparse_ae", "轮数": "300", "γ": "0.3", "平滑": "1", "来源": "sim", "δ": "3", "种子": "1", "偏移变量": ["0"]}
        ui.check(got == want, f"页面上填的不对：{got}，应为 {want}")
        ep = page.locator("#xplModelOut .xpl-epochs").inner_text()
        ui.check("实际训练 300 轮" in ep and "实际训练 300 轮" in r["line"], f"训练轮数：页面“{ep}”｜{r['line']}")
        t, top = first_pick(ui, "xplModelOut")
        if t is not None:
            ui.check(first_alarm(r["line"]) == t and "、".join(top) in r["line"], f"{r['line']}｜页面 t = {t} {top}")
        else:
            ui.check("没有报警点" in r["line"], r["line"])
        ui.check("组 Lasso 强度 γ 0.3" in r["text"], f"没说明 γ 用了默认值：{r['text'][:300]}")
        w = drive(ui, console, "interpret_model", {"params": {"epochs": 100, "smooth": 0.02}})
        ui.check(w["ok"] and "超出常用范围" in w["text"] and val(ui, "#xplModel") == "attn_pred" and val(ui, "#xplSmooth") == "0.02",
                 f"平滑 0.02 应照跑并提醒，模型回到默认的注意力预测器：{w['text'][:300]}")
        return f"{r['line']}｜{w['line'][:100]}"
    rec.step(["AI操作-explain-6"], P, "interpret_model：稀疏自编码器 300 轮、δ = 3；再用注意力预测器、平滑 0.02",
             "页面填 300 轮、γ 默认 0.3，训练并画图，那句话的轮数和第一次报警与页面一致；平滑 0.02 照跑并提醒", s6)

    # ---------------------------------------------------------------- 四、报警诊断（测试插件）
    pdir = console.home / "plugins" / "e2e_demo_diag"

    def s7():
        r = drive(ui, console, "fault_diagnosis", {"method": "e2e_demo_diag"})
        ui.check(not r["ok"] and "带诊断功能的统计量" in r["text"], f"没有插件时应说明：{r['text'][:300]}")
        pdir.mkdir(parents=True, exist_ok=True)
        (pdir / "__init__.py").write_text(textwrap.dedent(PLUGIN_INIT), encoding="utf-8")
        (pdir / "chart.py").write_text(textwrap.dedent(PLUGIN_CHART), encoding="utf-8")
        rl = api(ui, "/api/plugins/reload", {"confirm": True})
        ui.check(rl.get("status") == 200, f"重新读取插件失败：{rl}")
        d = drive(ui, console, "fault_diagnosis", {"method": "e2e_demo_diag", "coldstart": True, "arl0": 100, "data": {"delta": 3}})
        ui.check(d["ok"], f"应在页面上算出来：{d['text'][:400]}")
        got = {"统计量": val(ui, "#xplSlMethod"), "冷启动": page.locator("#xplSlCold").is_checked(), "确认窗口": val(ui, "#xplSlConfirm"),
               "h": val(ui, "#xplSlH"), "ARL0": val(ui, "#xplArl0"), "δ": val(ui, "#xplDelta")}
        want = {"统计量": "e2e_demo_diag", "冷启动": True, "确认窗口": "30", "h": "", "ARL0": "100", "δ": "3"}
        ui.check(got == want, f"页面上填的不对：{got}，应为 {want}")
        cells = page.evaluate("() => { const r = document.querySelectorAll('#xplSlOut table tr')[1]; return r ? [...r.cells].map(c => c.textContent) : []; }")
        ui.check(bool(cells) and first_alarm(d["line"]) == int(cells[0]) and cells[1] in d["line"],
                 f"那句话和页面诊断表第一行不一致：{d['line']}｜{cells}")
        ui.check("故障库" in d["line"] and page.locator("#xplSlOut").inner_text().count("学到的故障库") == 1, d["line"])
        return d["line"]
    try:
        rec.step(["AI操作-explain-7"], P, "fault_diagnosis：先在没有插件时调用；放进测试插件后冷启动诊断（ARL₀ 100、δ = 3）",
                 "没有插件时说明这台电脑上还没有；有了以后页面选好统计量、勾冷启动、确认窗口默认 30，诊断表第一行和那句话一致", s7)
    finally:
        shutil.rmtree(pdir, ignore_errors=True)       # 测试插件用完删掉，不影响后面的用例
        api(ui, "/api/plugins/reload", {"confirm": True})

    # ---------------------------------------------------------------- 定义统计量页：验证、保存、方法章节
    def s8():
        side(ui, "method")
        fill(page.locator("#methodText"), FORMULA_USER)
        fill(page.locator("#methodName"), "我自己的统计量")
        r = drive(ui, console, "validate_formula_statistic", {"text": FORMULA_AI, "params": {"b": 0.3}})
        ui.check(r["ok"], f"应在页面上算出来：{r['text'][:400]}")
        ui.check(visible_tab(ui) == "tab-method", f"应切到定义统计量页，实际显示 {visible_tab(ui)}")
        got = {"公式": val(ui, "#methodText"), "p": val(ui, "#methodDim"), "方向": val(ui, "#methodDir"),
               "参数": page.evaluate("() => methodReadParams().map(p => [p.name, p.default])")}
        want = {"公式": FORMULA_AI, "p": "1", "方向": "upper", "参数": [["b", 0.3]]}
        ui.check(got == want, f"页面上填的不对：{got}，应为 {want}")
        vo = page.locator("#methodValOut").inner_text()
        m = re.search(r"(\d+) 条在控路径 × (\d+) 步", vo)
        ui.check(bool(m) and m.group(0) in r["line"] and "试运行通过" in r["line"], f"那句话和页面不一致：{r['line']}｜页面：{vo[:120]}")
        ui.check("报警方向 单侧上限" in r["text"] and "变量个数 p（1 = 单变量） 1" in r["text"], f"没说明默认值：{r['text'][:300]}")
        note = page.locator("#aiRestore-method")
        ui.check(note.count() == 1, "换掉了用户写在编辑区里的公式，应出现“恢复原来的内容”")
        if note.count():
            note.get_by_role("button", name="恢复原来的内容").click()
            ui.check(val(ui, "#methodText") == FORMULA_USER and val(ui, "#methodName") == "我自己的统计量",
                     f"恢复后编辑区应是用户原来的：{val(ui, '#methodText')!r} / {val(ui, '#methodName')}")
        h = drive(ui, console, "validate_formula_statistic", {"text": FORMULA_AI, "dim": 0})
        ui.check(not h["ok"] and "没法计算" in h["text"] and val(ui, "#methodText") == FORMULA_USER, f"p = 0 应不运行、页面不动：{h['text'][:200]}")
        return r["line"]
    rec.step(["AI操作-explain-8"], P, "用户先在编辑区写了自己的公式；AI 验证另一个公式（参数 b = 0.3）；点“恢复原来的内容”；再给 p = 0",
             "页面填进 AI 的公式和参数表、p 和方向用默认，试运行结果和那句话一致；恢复按钮把用户的公式和名称找回来；p = 0 不运行", s8)

    def s9():
        name = "AI操作-可解释-保存测试"
        r = drive(ui, console, "save_formula_statistic", {"text": FORMULA_AI, "name": name, "description": "测试用的平滑绝对值"})
        ui.check(r["ok"], f"应在页面上保存：{r['text'][:400]}")
        pg = page.evaluate("(n) => { const m = METHOD_LIST.find(x => x.name === n); return m && { id: m.id, edit: METHOD_EDIT_ID }; }", name)
        ui.check(bool(pg) and pg["id"] in r["line"] and pg["edit"] == pg["id"], f"控制图库里应有新统计量、编号和那句话一致：{pg}｜{r['line']}")
        ui.check("已保存到控制图库" in page.locator("#methodMsg").inner_text(), page.locator("#methodMsg").inner_text())
        st["mid"] = pg["id"] if pg else None
        ui.check(page.locator("#aiRestore-method").count() == 1, "保存前换掉了用户的公式，应出现“恢复原来的内容”")
        return r["line"]
    rec.step(["AI操作-explain-9"], P, "save_formula_statistic 新建一个统计量", "页面保存到控制图库（新建，不覆盖），那句话里的编号就是列表里的编号", s9)

    def s10():
        name = "AI操作-可解释-保存测试"
        n0 = page.evaluate("() => METHOD_LIST.length")
        r = drive(ui, console, "save_formula_statistic", {"text": FORMULA_AI, "name": name})
        ui.check(not r["ok"] and "已经有一个叫" in r["text"], f"同名应照页面的报错说明、不覆盖：{r['text'][:300]}")
        ui.check(page.evaluate("() => METHOD_LIST.length") == n0, "不应多出或少掉统计量")
        page.wait_for_timeout(1000)     # 浏览器记下这次 400 的事件晚一点才到：等它落在这一步里（这一步故意触发）
        return r["line"]
    rec.step(["AI操作-explain-10"], P, "再用同一个名字保存", "页面上报“已经有一个叫…”，原样转告，不覆盖", s10, expect_err=r"/api/method/save")

    def s11():
        mid = st.get("mid")
        r = drive(ui, console, "methods_section_text", {"id": mid})
        ui.check(r["ok"], f"应在页面上生成：{r['text'][:400]}")
        out = page.locator("#methodTextOut")
        ui.check(out.locator("textarea").count() == 2, "页面上应出中英文两段草稿")
        zh = out.locator("textarea").first.input_value()
        js = result_json(r["text"]) or {}
        head = out.locator("p.small").first.inner_text()
        m = re.search(r"ARL₀ = (\d+)", head)
        ui.check(bool(m) and f"ARL₀ = {m.group(1)}" in r["line"], f"控制限一段的 ARL₀：页面“{head}”｜{r['line']}")
        ui.check(f"中文约 {len(zh)} 字" in r["line"] and (not js.get("zh") or js["zh"][:80] == zh[:80]), f"草稿和那句话 / 结果对不上：{r['line']}")
        nd = drive(ui, console, "methods_section_text", {"text": FORMULA_AI})
        ui.check(not nd["ok"] and "没有在页面上运行" in nd["text"] and "已保存" in nd["text"], f"没保存的公式应说明页面上做不了：{nd['text'][:200]}")
        return r["line"]
    rec.step(["AI操作-explain-11"], P, "methods_section_text 给刚保存的统计量；再给没保存的公式",
             "页面上点那一行的“生成方法章节”，出中英文草稿，那句话的字数和 ARL₀ 与页面一致；没保存的公式说明页面上做不了", s11)

    # ---------------------------------------------------------------- 文献知识库、研究笔记本、绘图
    def s12():
        q = "多元自相关数据应该和哪些方法比较？"
        r = drive(ui, console, "knowledge_ask", {"question": q})
        ui.check(r["ok"], f"应在页面上回答：{r['text'][:400]}")
        ui.check(visible_tab(ui) == "tab-knowledge" and val(ui, "#kbQuestion") == q, f"{visible_tab(ui)} / {val(ui, '#kbQuestion')}")
        out = page.locator("#kbAskOut").inner_text()
        ids = re.findall(r"\d{4}\.\d{5}", r["line"])
        ui.check(bool(out.strip()) and all(i in out for i in ids), f"那句话里的卡片 {ids} 应都在页面上的回答里")
        js = result_json(r["text"]) or {}
        ui.check([c.get("id") for c in js.get("cards") or []][:len(ids)] == ids, f"结果 JSON 的卡片和那句话不一致：{js.get('cards')}")
        return r["line"]
    rec.step(["AI操作-explain-12"], P, "knowledge_ask 问一个研究设计问题", "切到文献知识库的“问知识库”，问题填进框里、点“本地回答”；那句话里的卡片和页面一致", s12)

    def s13():
        n0 = (api(ui, "/api/notebook/list", {})["json"].get("counts") or {}).get("plan", 0)
        topic = "批量生产中的小偏移监控"
        r = drive(ui, console, "notebook_plan_template", {"topic": topic})
        ui.check(r["ok"], f"应在页面上生成：{r['text'][:400]}")
        ui.check(visible_tab(ui) == "tab-notebook", visible_tab(ui))
        right = page.locator("#notebookBox .grid2 > .panel").nth(1)
        ui.check(right.locator("input").first.input_value() == topic and "还没保存" in right.locator("h2").first.inner_text(),
                 f"编辑区应是这个主题的新方案草稿：{right.inner_text()[:200]}")
        ui.check("还没有保存" in r["line"] and "模板路线 自动判断" in r["text"], r["text"][:300])
        n1 = (api(ui, "/api/notebook/list", {})["json"].get("counts") or {}).get("plan", 0)
        ui.check(n1 == n0, f"只生成模板，不应存进笔记本：{n0} → {n1}")
        return r["line"]
    rec.step(["AI操作-explain-13"], P, "notebook_plan_template 给一个研究主题", "研究笔记本里“新建研究方案”、填主题、按模板生成；草稿留在编辑区，没有保存", s13)

    def s14():
        side(ui, "diagram")
        mine = "我的图[我自己的第一步] -> 下一步[我自己的第二步]"
        fill(page.locator("#diagText"), mine)
        page.wait_for_timeout(800)
        txt = "数据[准备数据] -> 校准[按 ARL₀ 校准]\n校准 -> 比较[比较控制图]"
        r = drive(ui, console, "diagram_check", {"text": txt})
        ui.check(r["ok"], f"应在页面上排图：{r['text'][:400]}")
        ui.check(val(ui, "#diagText") == txt and page.locator("#diagOut svg").count() >= 1, "页面应填进这段文字并画出图")
        msg = page.locator("#diagMsg").inner_text()
        m = re.search(r"(\d+) 个节点，(\d+) 条箭头", msg)
        ui.check(bool(m) and f"{m.group(1)} 个节点、{m.group(2)} 条箭头" in r["line"], f"页面“{msg}”｜{r['line']}")
        note = page.locator("#aiRestore-diagram")
        ui.check(note.count() == 1, "换掉了用户自己的图，应出现“恢复原来的内容”")
        if note.count():
            note.get_by_role("button", name="恢复原来的内容").click()
            page.wait_for_timeout(1200)
            ui.check(val(ui, "#diagText") == mine and "2 个节点" in page.locator("#diagMsg").inner_text(),
                     f"恢复后应是用户原来的图：{val(ui, '#diagText')!r}")
        e = drive(ui, console, "diagram_check", {"text": ""})
        ui.check(not e["ok"] and "空" in e["text"] and val(ui, "#diagText") == mine, f"空文字应不运行：{e['text'][:200]}")
        return r["line"]
    rec.step(["AI操作-explain-14"], P, "用户先画了自己的图；AI 用另一段文字排图；点“恢复原来的内容”；再给空文字",
             "页面填进文字、排出图，节点和箭头数和那句话一致；恢复按钮找回用户的图；空文字不运行", s14)

    def s15():
        names = tools_list(console)
        mine = ["interpret_check", "interpret_decompose", "interpret_model", "fault_diagnosis", "validate_formula_statistic",
                "save_formula_statistic", "methods_section_text", "knowledge_ask", "notebook_plan_template", "diagram_check"]
        miss = [t for t in mine if t not in names]
        extra = [t for t in ("report_draft", "paper_autofill", "plan_from_text") if t in names]
        ui.check(not miss and not extra, f"本机工具接口：缺 {miss}；页面做不了的不应开放 {extra}")
        return f"{len(mine)} 个页面工具都在"
    rec.step(["AI操作-explain-15"], P, "本机 AI 程序看到的工具清单", "这一组 10 个页面工具都在；报告草稿、论文段落、方案抽取（页面做不了）不开放", s15)

    rec.untested(["AI操作-explain-16"], P, "report_draft、paper_autofill、plan_from_text 在页面上操作",
                 "页面上没有对应的做法（见 page_specs/g_explain.py 的原因），这三个总在后台算，不在页面上测")
