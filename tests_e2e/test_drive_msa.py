"""AI 操作页面 ·“多元与测量系统”页（真实浏览器）：多元控制图、量具 R&R（交叉 / 嵌套）、属性一致性、线性与偏倚、
类型 1 量具研究、方差分析。

按本机 AI 程序的方式（MCP 协议，drive_lib.drive）调用页面工具，控制台窗口（这个浏览器页面）取走动作、切到“多元与测量系统”页、
填参数、点“开始分析”。逐步核对：切到了对的页面、分析类型对；页面输入框里的值 = 给的值和页面默认值；页面上出了结果（图、表）；
返回的那句话 / 结果 JSON 里的关键数字（第一次报警的行、%研究变异、ndc、p 值、Cg / Cgk 等）= 页面上显示的数字；
超出常用范围的值照跑并提醒；没法算的值不运行、页面不动；页面上没有对应输入框的设置不在页面上跑并写明原因。

数据：控制台自带的示例（三变量过程、量具 R&R、收率试验）和这里用固定种子模拟的几份（嵌套量具、属性一致性、线性研究、
类型 1），不用任何用户数据。
"""
from __future__ import annotations

import hashlib
import io
import re
import time

import numpy as np

from drive_lib import agent_on, drive, result_json, val, visible_tab
from g4_lib import api, rec  # noqa: F401 —— rec 是夹具

P = "AI 操作页面 · 多元与测量系统"


# ---------------------------------------------------------------- 准备数据（模拟，固定种子）
def upload_csv(ui, fname, name, header, rows):
    """像“导入文件”一样走上传 + 导入两步接口（只用来准备数据），返回数据集编号。"""
    buf = io.StringIO()
    buf.write(",".join(header) + "\n")
    for r in rows:
        buf.write(",".join(str(x) for x in r) + "\n")
    out = ui.page.evaluate("""async ([fname, text, name]) => {
        const up = await fetch('/api/data/upload', {method: 'POST', headers: {'Content-Type': 'application/octet-stream',
            'X-Filename': encodeURIComponent(fname)}, body: new TextEncoder().encode(text)});
        const u = await up.json(); if (!up.ok) return {error: u.error || String(up.status)};
        const r = await fetch('/api/data/import', {method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({token: u.token, name, header: true, auto_save: false})});
        const j = await r.json(); if (!r.ok) return {error: j.error || String(r.status)};
        if (typeof refreshDatasets === 'function') await refreshDatasets();
        return {id: j.dataset.id}; }""", [fname, buf.getvalue(), name])
    assert "id" in out, f"准备数据“{name}”失败：{out}"
    return out["id"]


def nested_rows():
    rng = np.random.default_rng(81)
    rows = []
    for o in ("A", "B", "C"):
        for i in range(5):
            base = rng.normal(0, 1.0)
            for _ in range(2):
                rows.append([f"{o}{i + 1}", o, f"{30 + base + rng.normal(0, 0.12):.4f}"])
    return ["part", "operator", "y"], rows


def attr_rows():
    rng = np.random.default_rng(82)
    std = ["pass" if rng.random() < 0.55 else "fail" for _ in range(24)]
    rows = []
    for who, err in (("P1", 0.04), ("P2", 0.1), ("P3", 0.18)):
        for _ in range(2):
            for i in range(24):
                v = std[i] if rng.random() >= err else ("fail" if std[i] == "pass" else "pass")
                rows.append([f"S{i + 1:02d}", who, v, std[i]])
    return ["sample", "appraiser", "rating", "std"], rows


def lin_rows():
    rng = np.random.default_rng(83)
    rows = []
    for r in (1.0, 3.0, 5.0, 7.0, 9.0):
        for _ in range(10):
            rows.append([r, f"{r - 0.02 * (r - 5) + 0.01 + rng.normal(0, 0.04):.4f}"])
    return ["ref", "y"], rows


def t1_rows():
    rng = np.random.default_rng(84)
    return ["y"], [[f"{20.004 + rng.normal(0, 0.003):.5f}"] for _ in range(50)]


# ---------------------------------------------------------------- 读页面
def out_html_hash(ui):
    return hashlib.md5(ui.page.locator("#msaOut").inner_html().encode()).hexdigest()


def kv(ui):
    """结果区里两列以上的表：第一格 → 第二格（“项目 / 数值”表、“指标 / 数值”表）。"""
    return ui.page.evaluate("""() => { const m = {}; document.querySelectorAll('#msaOut table tr').forEach(tr => {
        const td = tr.querySelectorAll('td'); if (td.length >= 2) m[td[0].textContent.trim()] = td[1].textContent.trim(); });
        return m; }""")


def table_by_header(ui, first):
    """表头第一格是 first 的那张表：[{表头: 格}…]。"""
    return ui.page.evaluate("""(first) => { for (const t of document.querySelectorAll('#msaOut table')) {
        const th = [...t.querySelectorAll('tr th')].map(x => x.textContent.trim());
        if (th[0] !== first) continue;
        return [...t.querySelectorAll('tr')].slice(1).map(tr => Object.fromEntries([...tr.querySelectorAll('td')].map((td, i) => [th[i], td.textContent.trim()]))); }
        return null; }""", first)


def selected(ui, sel):
    return sorted(ui.page.locator(sel).evaluate("s => [...s.selectedOptions].map(o => o.value)"))


def num(s):
    s = str(s).replace("%", "").replace("−", "-").strip()
    return float(s)


def close(a, b, rel=2e-4, abs_=6e-5):
    return a is not None and b is not None and abs(float(a) - float(b)) <= max(abs_, rel * max(abs(float(a)), abs(float(b))))


def test_drive_msa(ui, rec, console):
    page = ui.page
    agent_on(ui, True)
    page.evaluate("async () => { if (typeof refreshDatasets === 'function') await refreshDatasets(); }")
    ids = page.evaluate("() => Object.fromEntries(DATASETS.map(d => [d.name, d.id]))")
    mv = next(i for n, i in ids.items() if "三变量" in n)
    gage = next(i for n, i in ids.items() if "量具 R&R" in n)
    doe = next(i for n, i in ids.items() if "收率" in n)
    nested = upload_csv(ui, "drive_msa_nested.csv", "AI操作-嵌套量具（模拟）", *nested_rows())
    attr = upload_csv(ui, "drive_msa_attr.csv", "AI操作-属性一致性（模拟）", *attr_rows())
    lin = upload_csv(ui, "drive_msa_lin.csv", "AI操作-线性研究（模拟）", *lin_rows())
    t1 = upload_csv(ui, "drive_msa_t1.csv", "AI操作-类型1（模拟）", *t1_rows())
    # 页面打开后要过一会儿才开始向服务器取动作：等窗口就绪再调用（否则会被当作“控制台窗口没有打开”）
    t0 = time.time()
    while time.time() - t0 < 60 and not (api(ui, "/api/agent/status", {}).get("json") or {}).get("window_open"):
        page.wait_for_timeout(500)

    def on_msa(kind):
        tab = visible_tab(ui)
        ui.check(tab == "tab-msa", f"应切到“多元与测量系统”页，实际显示 {tab}")
        ui.check(val(ui, "#msaKind") == kind, f"分析类型应为 {kind}，实际 {val(ui, '#msaKind')}")

    def ran(r, tool):
        ui.check(r["ok"], f"{tool} 没有在页面上算出结果：{r['text'][:400]}")
        ui.check(r["line"].startswith("在“多元与测量系统”页"), f"那句话应写明在“多元与测量系统”页做的：{r['line']}")
        ui.check(page.locator("#msaOut table").count() > 0, "页面上没有出结果表")
        js = result_json(r["text"])
        ui.check(isinstance(js, dict) and js.get("on_page") is True, f"结果 JSON 应写明在页面上做的（on_page）：{r['text'][-300:]}")
        return js or {}

    # ---------------------------------------------------------------- 1. Hotelling T²（只给变量列，其余用页面默认）
    def s1():
        r = drive(ui, console, "multivariate_chart", {"dataset": mv, "columns": ["flow", "temperature", "pressure"]})
        on_msa("hotelling")
        js = ran(r, "multivariate_chart")
        got = {"数据集": val(ui, "#msaDs"), "变量": selected(ui, "#msaCols"), "阶段": val(ui, "#msaPhase"), "参考行数": val(ui, "#msaRef"),
               "α": val(ui, "#msaAlpha"), "协方差": val(ui, "#msaCov"), "行标签": val(ui, "#msaLabel")}
        want = {"数据集": mv, "变量": ["flow", "pressure", "temperature"], "阶段": "phase2", "参考行数": "600", "α": "0.0027",
                "协方差": "classic", "行标签": ""}
        ui.check(got == want, f"页面上填的参数不对：{got}，应为 {want}")
        ui.check(page.locator("#msaOut svg").count() > 0, "页面上没有画出 T² 图")
        t = kv(ui)
        first, n_new, n_ref = t.get("监控数据中第一次报警（行）"), t.get("监控数据中的报警"), t.get("参考数据中的报警")
        ui.check(f"监控数据中第 {first} 行第一次报警" in r["line"], f"那句话的第一次报警行和页面上（{first}）不一致：{r['line']}")
        ui.check(f"监控段共 {n_new} 个报警点（参考段 {n_ref} 个）" in r["line"], f"报警点数和页面上（监控 {n_new}、参考 {n_ref}）不一致：{r['line']}")
        ui.check(str(js.get("first_alarm_point")) == first, f"结果 JSON 的 first_alarm_point={js.get('first_alarm_point')}，页面上是 {first}")
        ui.check("参考数据行数 600" in r["text"] and "显著性水平 α 0.0027" in r["text"], f"没说明用了哪些默认值：{r['text'][:400]}")
        return r["line"]
    rec.step(["AI操作-msa-1"], P, "本机 AI 程序调用 multivariate_chart：三变量示例，只给变量列 flow、temperature、pressure",
             "切到“多元与测量系统”页、Hotelling T²；三列选中、第二阶段、参考 600 行、α 0.0027（页面默认）；页面出图；"
             "那句话里第一次报警的行和报警点数 = 页面表格", s1)

    # ---------------------------------------------------------------- 2. PCA，第一阶段，α 给定
    def s2():
        r = drive(ui, console, "multivariate_chart", {"dataset": mv, "columns": ["temperature", "pressure", "flow"], "method": "pca",
                                                      "phase": "phase1", "alpha": 0.005})
        on_msa("pca")
        js = ran(r, "multivariate_chart")
        got = {"阶段": val(ui, "#msaPhase"), "α": val(ui, "#msaAlpha"), "主成分数": val(ui, "#msaNc"), "方差目标": val(ui, "#msaVar"),
               "只用前几行": val(ui, "#msaP1Rows")}
        want = {"阶段": "phase1", "α": "0.005", "主成分数": "auto", "方差目标": "0.85", "只用前几行": ""}
        ui.check(got == want, f"页面上填的参数不对：{got}，应为 {want}")
        ui.check(page.locator("#msaOut svg").count() >= 2, "页面上应画出 T² 和 SPE 两张图")
        rows = table_by_header(ui, "行") or []
        ui.check(rows, "页面上没有报警点表")
        first = rows[0]["行"] if rows else None
        ui.check(f"第 {first} 行第一次报警" in r["line"], f"第一次报警行和页面报警表第一行（{first}）不一致：{r['line']}")
        h2 = page.locator("#msaOut h2").first.inner_text()
        k = re.search(r"保留 (\d+) 个主成分", h2)
        ui.check(k and f"保留 {k.group(1)} 个主成分" in r["line"], f"保留的主成分数和页面标题（{h2}）不一致：{r['line']}")
        ui.check(str(js.get("first_alarm_point")) == first, f"结果 JSON 的 first_alarm_point={js.get('first_alarm_point')}，页面是 {first}")
        return r["line"]
    rec.step(["AI操作-msa-2"], P, "调用 multivariate_chart：PCA、第一阶段、α=0.005",
             "页面切到 PCA，第一阶段、α 0.005、主成分数 auto、累计方差 0.85；出 T² 和 SPE 图；第一次报警行 = 页面报警表第一行", s2)

    # ---------------------------------------------------------------- 3. 交叉型量具 R&R，给公差
    def s3():
        r = drive(ui, console, "gauge_rr", {"dataset": gage, "column": "measurement", "part": "part", "operator": "operator",
                                            "tolerance": 0.3})
        on_msa("gauge")
        js = ran(r, "gauge_rr")
        got = {"测量值": val(ui, "#msaGy"), "零件": val(ui, "#msaGpart"), "操作员": val(ui, "#msaGop"), "公差": val(ui, "#msaGtol"),
               "过程标准差": val(ui, "#msaGsd"), "k": val(ui, "#msaGk"), "交互阈值": val(ui, "#msaGint")}
        want = {"测量值": "measurement", "零件": "part", "操作员": "operator", "公差": "0.3", "过程标准差": "", "k": "6", "交互阈值": "0.25"}
        ui.check(got == want, f"页面上填的参数不对：{got}，应为 {want}")
        comp = table_by_header(ui, "来源") or []
        grr = next((c for c in comp if "R&R" in c.get("来源", "")), {})
        ui.check(grr and close(num(grr.get("%研究变异")), js.get("pct_study_grr")) and close(num(grr.get("%公差")), js.get("pct_tol_grr")),
                 f"页面变异分量表的 R&R 行 {grr} 和结果 JSON（{js.get('pct_study_grr')}、{js.get('pct_tol_grr')}）不一致")
        ui.check(f"%研究变异 = {num(grr.get('%研究变异', 'nan')):.2f}%" in r["line"], f"那句话的 %研究变异和页面不一致：{r['line']}")
        m = re.search(r"可区分类别数 ndc = (\d+)", page.locator("#msaOut").inner_text())
        ui.check(m and f"ndc = {m.group(1)}" in r["line"] and str(js.get("ndc")) == m.group(1),
                 f"ndc：页面 {m.group(1) if m else None}，那句话 {r['line']}，JSON {js.get('ndc')}")
        ui.check("研究变异倍数 k 6" in r["text"] and "交互作用并入误差的 p 阈值 0.25" in r["text"], f"没说明用了哪些默认值：{r['text'][:300]}")
        return r["line"]
    rec.step(["AI操作-msa-3"], P, "调用 gauge_rr：量具示例，测量值 / 零件 / 操作员 + 公差 0.3",
             "切到量具 R&R，三列照填、公差 0.3、k 6、交互阈值 0.25；那句话的 %研究变异、%公差、ndc = 页面变异分量表和 ndc", s3)

    # ---------------------------------------------------------------- 4. 超出常用范围：k = 5（照跑并提醒）；没说公差 → 公差框清空
    def s4():
        r = drive(ui, console, "gauge_rr", {"dataset": gage, "column": "measurement", "part": "part", "operator": "operator", "k": 5})
        js = ran(r, "gauge_rr")
        ui.check(val(ui, "#msaGk") == "5", f"超出常用范围但能算的 k 应照填：k 框是 {val(ui, '#msaGk')}")
        ui.check(val(ui, "#msaGtol") == "", f"这次没说公差，公差框应回到空着（上一次是 0.3）：{val(ui, '#msaGtol')}")
        ui.check("超出常用范围" in r["text"] and "研究变异倍数 k = 5" in r["text"], f"应提醒 k=5 超出常用范围：{r['text'][:300]}")
        ui.check("%公差" not in r["line"], f"没给公差，那句话里不应有 %公差：{r['line']}")
        comp = table_by_header(ui, "来源") or []
        hdr = page.evaluate("() => [...document.querySelectorAll('#msaOut table tr th')].map(t => t.textContent.trim())")
        ui.check(any("5×SD" in h for h in hdr), f"页面变异分量表应按 k=5 算研究变异：表头 {hdr[:8]}")
        grr = next((c for c in comp if "R&R" in c.get("来源", "")), {})
        ui.check(close(num(grr.get("%研究变异", "nan")), js.get("pct_study_grr")), f"页面 {grr} 和 JSON {js.get('pct_study_grr')} 不一致")
        return r["line"] + "｜" + [x for x in r["text"].split("\n") if "超出常用范围" in x][0]
    rec.step(["AI操作-msa-4"], P, "调用 gauge_rr：k=5（常用 5.15–6），不给公差", "照 k=5 算并提醒一句；公差框清空（不沿用上次的 0.3）", s4)

    # ---------------------------------------------------------------- 5. 没法算：交互阈值 1.5（页面不动）
    def s5():
        before = (out_html_hash(ui), val(ui, "#msaGint"), val(ui, "#msaGk"), val(ui, "#msaKind"))
        r = drive(ui, console, "gauge_rr", {"dataset": gage, "column": "measurement", "part": "part", "alpha_int": 1.5})
        ui.check(not r["ok"] and "没法计算" in r["text"] and "没有运行" in r["text"], f"α_int=1.5 应说明没法算、不运行：{r['text'][:300]}")
        after = (out_html_hash(ui), val(ui, "#msaGint"), val(ui, "#msaGk"), val(ui, "#msaKind"))
        ui.check(before == after, f"没法算时页面不应被改动：之前 {before[1:]}，之后 {after[1:]}，结果区{'没变' if before[0] == after[0] else '变了'}")
        return r["text"].split("\n")[0]
    rec.step(["AI操作-msa-5"], P, "调用 gauge_rr：交互作用并入误差的 p 阈值 1.5", "说明须在 [0, 1] 内、没有运行；页面输入框和结果都不动", s5)

    # ---------------------------------------------------------------- 6. 方差分析
    def s6():
        r = drive(ui, console, "anova_glm", {"dataset": doe, "column": "yield", "factors": ["catalyst", "temperature"]})
        on_msa("glm")
        js = ran(r, "anova_glm")
        got = {"响应": val(ui, "#msaAy"), "因子": selected(ui, "#msaAf"), "交互": val(ui, "#msaAint"), "α": val(ui, "#msaAalpha")}
        want = {"响应": "yield", "因子": ["catalyst", "temperature"], "交互": "two", "α": "0.05"}
        ui.check(got == want, f"页面上填的参数不对：{got}，应为 {want}")
        rows = [x for x in (table_by_header(ui, "来源") or []) if x.get("p 值") not in (None, "—", "")]
        ui.check(len(rows) == 3, f"方差分析表应有 3 行带 p 值（两个主效应 + 交互）：{rows}")
        jsp = {a["source"]: a["p"] for a in js.get("anova") or [] if a.get("p") is not None}
        for x in rows:
            src, pv = x["来源"], num(x["p 值"])
            ui.check(src in jsp and close(pv, jsp[src], rel=2e-3, abs_=6e-5), f"{src} 的 p：页面 {pv}，JSON {jsp.get(src)}")
            want_txt = f"{src} p < 0.001" if pv < 0.001 else f"{src} p = {pv:.4f}"
            ui.check(want_txt in r["line"], f"那句话里应有“{want_txt}”：{r['line']}")
        r2 = kv(ui).get("R²")
        ui.check(r2 is not None and f"R² = {r2}" in r["line"], f"R² 和页面不一致：页面 {r2}，{r['line']}")
        return r["line"]
    rec.step(["AI操作-msa-6"], P, "调用 anova_glm：收率示例，响应 yield，因子 catalyst、temperature",
             "切到方差分析，两列因子选中、两两交互、α 0.05；那句话里每一项的 p 值 = 页面方差分析表", s6)

    # ---------------------------------------------------------------- 7. 嵌套型量具 R&R
    def s7():
        r = drive(ui, console, "gauge_nested", {"dataset": nested, "column": "y", "part": "part", "operator": "operator"})
        on_msa("gage_nested")
        js = ran(r, "gauge_nested")
        got = {"测量值": val(ui, "#msaGy"), "零件": val(ui, "#msaGpart"), "操作员": val(ui, "#msaGop"), "公差": val(ui, "#msaGtol"), "k": val(ui, "#msaGk")}
        want = {"测量值": "y", "零件": "part", "操作员": "operator", "公差": "", "k": "6"}
        ui.check(got == want, f"页面上填的参数不对：{got}，应为 {want}")
        m = re.search(r"可区分类别数 ndc = (\d+)", page.locator("#msaOut").inner_text())
        ui.check(m and f"ndc = {m.group(1)}" in r["line"], f"ndc：页面 {m.group(1) if m else None}，那句话 {r['line']}")
        comp = table_by_header(ui, "来源") or []
        grr = next((c for c in comp if "R&R" in c.get("来源", "")), {})
        ui.check(grr and f"%研究变异 = {num(grr.get('%研究变异', 'nan')):.2f}%" in r["line"]
                 and close(num(grr["%研究变异"]), js.get("pct_study_grr")), f"%研究变异：页面 {grr}，那句话 {r['line']}")
        return r["line"]
    rec.step(["AI操作-msa-7"], P, "调用 gauge_nested：模拟的嵌套数据（3 人 × 各 5 个零件 × 2 次）",
             "切到嵌套型 R&R，三列照填、k 6、公差空着；那句话的 %研究变异、ndc = 页面", s7)

    # ---------------------------------------------------------------- 8. 属性一致性
    def s8():
        r = drive(ui, console, "attribute_agreement", {"dataset": attr, "column": "rating", "sample": "sample", "appraiser": "appraiser",
                                                       "standard": "std"})
        on_msa("attribute")
        js = ran(r, "attribute_agreement")
        got = {"评级": val(ui, "#msaTy"), "样品": val(ui, "#msaTs"), "检验员": val(ui, "#msaTa"), "标准": val(ui, "#msaTstd"),
               "类型": val(ui, "#msaTord"), "置信水平": val(ui, "#msaTconf")}
        want = {"评级": "rating", "样品": "sample", "检验员": "appraiser", "标准": "std", "类型": "0", "置信水平": "0.95"}
        ui.check(got == want, f"页面上填的参数不对：{got}，应为 {want}")
        txt = page.locator("#msaOut").inner_text()
        b, av = js.get("between") or {}, js.get("all_vs_standard") or {}
        for what, pct in (("检验员之间", b.get("pct")), ("全部检验员与标准", av.get("pct"))):
            s = f"{pct:.2f}%" if pct is not None else None
            ui.check(s and s in txt and f"{what}一致率 {s}" in r["line"], f"{what}一致率：JSON {pct}，页面上{'有' if s and s in txt else '没有'}，那句话 {r['line']}")
        kap = b.get("kappa")
        ui.check(kap is not None and f"{kap:.4f}" in txt and f"Fleiss κ = {kap:.4f}" in r["line"], f"检验员之间 κ：JSON {kap}，那句话 {r['line']}")
        ui.check("一致率置信水平 0.95" in r["text"], f"没说明用了默认的置信水平：{r['text'][:300]}")
        return r["line"]
    rec.step(["AI操作-msa-8"], P, "调用 attribute_agreement：模拟的 3 名检验员 × 24 个样品 × 2 次，带标准列",
             "切到属性一致性，四列照填、名义、置信水平 0.95；那句话里的一致率和 κ = 页面", s8)

    # ---------------------------------------------------------------- 9. 线性与偏倚
    def s9():
        r = drive(ui, console, "gauge_linearity", {"dataset": lin, "column": "y", "reference": "ref", "process_var": 2})
        on_msa("linearity")
        js = ran(r, "gauge_linearity")
        got = {"测量值": val(ui, "#msaLy"), "参考值": val(ui, "#msaLref"), "零件": val(ui, "#msaLpart"), "过程变异": val(ui, "#msaLpv")}
        want = {"测量值": "y", "参考值": "ref", "零件": "", "过程变异": "2"}
        ui.check(got == want, f"页面上填的参数不对：{got}，应为 {want}")
        txt = page.locator("#msaOut").inner_text()
        m = re.search(r"%线性 = ([\d.]+)%", txt)
        ui.check(m and f"%线性 = {m.group(1)}%" in r["line"], f"%线性：页面 {m.group(1) if m else None}，那句话 {r['line']}")
        reg = table_by_header(ui, "回归项") or []
        slope = next((x for x in reg if x.get("回归项") == "斜率"), {})
        ui.check(slope and close(num(slope["系数"]), (js.get("regression") or {}).get("slope"), abs_=6e-6)
                 and f"斜率 = {num(slope['系数']):.5f}" in r["line"], f"斜率：页面 {slope}，那句话 {r['line']}")
        return r["line"]
    rec.step(["AI操作-msa-9"], P, "调用 gauge_linearity：模拟的 5 个参考值 × 10 次，过程变异 2",
             "切到线性与偏倚，列照填、零件列不用、过程变异 2；那句话的斜率、%线性 = 页面", s9)

    # ---------------------------------------------------------------- 10. 类型 1 量具研究（给规格限，不给公差）
    def s10():
        r = drive(ui, console, "gauge_type1", {"dataset": t1, "column": "y", "reference": 20, "lsl": 19.95, "usl": 20.05})
        on_msa("type1")
        js = ran(r, "gauge_type1")
        got = {"测量值": val(ui, "#msaOy"), "参考值": val(ui, "#msaOref"), "公差": val(ui, "#msaOtol"), "下限": val(ui, "#msaOlsl"),
               "上限": val(ui, "#msaOusl"), "分辨率": val(ui, "#msaOres"), "K": val(ui, "#msaOk"), "L": val(ui, "#msaOw")}
        want = {"测量值": "y", "参考值": "20", "公差": "", "下限": "19.95", "上限": "20.05", "分辨率": "", "K": "20", "L": "6"}
        ui.check(got == want, f"页面上填的参数不对：{got}，应为 {want}")
        t = kv(ui)
        for k in ("Cg", "Cgk"):
            ui.check(k in t and close(num(t[k]), js.get(k)) and f"{k} = {num(t[k]):.4f}" in r["line"], f"{k}：页面 {t.get(k)}，JSON {js.get(k)}，那句话 {r['line']}")
        ui.check("公差百分比 K 20" in r["text"] and "研究变异倍数 L 6" in r["text"], f"没说明用了哪些默认值：{r['text'][:300]}")
        return r["line"]
    rec.step(["AI操作-msa-10"], P, "调用 gauge_type1：模拟的同一标准件 50 次测量，参考值 20，规格 19.95–20.05",
             "切到类型 1，参考值和规格限照填、公差空着、K 20、L 6；那句话的 Cg、Cgk = 页面表格", s10)

    # ---------------------------------------------------------------- 11. 页面上没有的选项：L = 5（不在页面上跑，写明原因）
    def s11():
        before = (out_html_hash(ui), val(ui, "#msaOw"))
        r = drive(ui, console, "gauge_type1", {"dataset": t1, "column": "y", "reference": 20, "tolerance": 0.1, "width": 5})
        ui.check("没有在页面上运行" in r["text"] and "只能选 6 或 4" in r["text"], f"应写明页面上 L 只能选 6 或 4、没有在页面上运行：{r['text'][:300]}")
        ui.check((out_html_hash(ui), val(ui, "#msaOw")) == before, "页面填不了时不应改动页面")
        return r["text"].split("\n")[0]
    rec.step(["AI操作-msa-11"], P, "调用 gauge_type1：研究变异倍数 L=5（页面下拉框只有 6 和 4）",
             "不在页面上跑，写明原因（页面上 L 只能选 6 或 4）；页面不动", s11)
