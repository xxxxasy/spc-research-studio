"""AI 操作页面 · “统计分析”页（真实浏览器）。

七个页面工具（正态性检验、过程能力、假设检验 13 种、非正态能力、能力六合图、容差区间、合理子组检验）都按本机 AI 程序的方式
（MCP 协议，drive_lib.drive）调用：控制台窗口（这个浏览器页面）切到统计分析页、填参数、点“计算”，结果留在页面上。
每一步核对：切到了统计分析页、选对了分析；页面输入框里的值 = 给的值和页面默认值（没说的设置回到默认，不沿用上一次）；
页面上出了结果（图、表）；返回的那句话里的关键数字 = 页面上显示的数字；关键数字再用 g3_ref（numpy / scipy 教科书公式）独立核对。
超范围提醒（warn）、没法算拒绝（hard，页面上什么都没跑）、页面没有的设置（交回原因）、列名不对（不切页）也各测一次。
数据：固定种子现场生成的模拟数据（不含任何用户数据）。
"""
from __future__ import annotations

import math
import re

import numpy as np

import g3_ref as R
from conftest import OUT
from playwright.sync_api import expect
from drive_lib import agent_on, drive, result_json, val, visible_tab
from g3_data import _write
from g3_ui import import_csv
from g4_lib import dataset_ids, go, rec  # noqa: F401 —— rec 是夹具
from helpers import click, fill

P = "统计分析"
NAME = "AI操作-统计分析-数据"


def make_data():
    rng = np.random.default_rng(20271)
    n = 60
    x = np.round(rng.normal(20.0, 0.4, n), 4)
    x[30:] = np.round(x[30:] + 0.3, 4)                      # B 组均值高一点
    y = np.round(x + rng.normal(0.15, 0.2, n), 4)            # x 的配对测量
    grp = ["A"] * 30 + ["B"] * 30
    batch = ["PQR"[i % 3] for i in range(n)]
    ok = (rng.random(n) < 0.2).astype(int)
    life = np.round(np.exp(rng.normal(0.5, 0.6, n)), 4)     # 右偏：非正态能力
    path = _write(OUT / "drive_analysis" / "AI操作-统计分析.csv", ["序号", "x", "y", "组别", "批次", "合格", "寿命"],
                  [[i + 1, f"{x[i]:.4f}", f"{y[i]:.4f}", grp[i], batch[i], int(ok[i]), f"{life[i]:.4f}"] for i in range(n)])
    return {"path": path, "x": x, "y": y, "grp": np.array(grp), "batch": np.array(batch), "ok": ok, "life": life}


def tables(ui):
    """#anOut 里每张表：[[单元格文字…]…]。"""
    return ui.page.evaluate("() => [...document.querySelectorAll('#anOut table')].map(t => [...t.rows].map(r => [...r.cells].map(c => c.innerText.trim())))")


def row(ui, first):
    """第一格是 first（或以它开头）的那一行。"""
    for t in tables(ui):
        for r in t:
            if r and (r[0] == first or r[0].startswith(first)):
                return r
    return None


def paras(ui):
    return ui.page.evaluate("() => [...document.querySelectorAll('#anOut p')].map(p => p.innerText.trim())")


def out_html(ui):
    return ui.page.evaluate("() => document.getElementById('anOut').innerHTML")


def fnum(s):
    return float(str(s).replace("−", "-"))


def close(a, b, tol):
    return a is not None and b is not None and abs(float(a) - float(b)) <= tol


def test_drive_analysis(ui, rec, console):
    page = ui.page
    D = make_data()
    import_csv(ui, D["path"], NAME)
    ds = dataset_ids(ui)[NAME]
    agent_on(ui)
    x, y = D["x"], D["y"]
    st = {}

    def fields(ids):
        return {k: val(ui, "#" + k) for k in ids}

    def on_page(kind):
        tab = visible_tab(ui)
        ui.check(tab == "tab-analysis", f"应切到统计分析页，实际显示 {tab}")
        ui.check(val(ui, "#anKind") == kind, f"“分析”应选 {kind}，实际 {val(ui, '#anKind')}")
        ui.check(val(ui, "#anDs") == ds, f"数据集应为 {ds}，实际 {val(ui, '#anDs')}")
        ui.check(page.locator("#anMsg.err").count() == 0, f"页面上报错：{page.locator('#anMsg').inner_text()}")

    # ---------------------------------------------------------------- 1. 正态性检验
    def s1():
        r = drive(ui, console, "normality_test", {"dataset": ds, "column": "x"})
        ui.check(r["ok"], f"调用失败：{r['text'][:300]}")
        on_page("normality")
        ui.check(val(ui, "#anCol") == "x", f"数据列应为 x，实际 {val(ui, '#anCol')}")
        ui.check(page.locator("#anOut svg").count() >= 1, "页面上没有画出正态概率图")
        sw, ad = row(ui, "Shapiro-Wilk"), row(ui, "Anderson-Darling")
        ui.check(sw is not None and ad is not None, f"页面上没有正态性检验表：{tables(ui)[:1]}")
        line = r["line"]
        if sw and ad:
            ui.check(f"{sw[1]}，p = {sw[2]}" in line, f"那句话里的 Shapiro-Wilk 和页面（{sw[1]}，p = {sw[2]}）不一致：{line}")
            ui.check(f"{ad[1]}，p = {ad[2]}" in line, f"那句话里的 Anderson-Darling 和页面（{ad[1]}，p = {ad[2]}）不一致：{line}")
            ref = R.shapiro(x)
            if ref:
                ui.check(close(fnum(sw[1].split("=")[1]), ref["W"], 6e-4) and close(fnum(sw[2]), ref["p"], 2e-3),
                         f"页面上的 Shapiro-Wilk {sw[1]}、p = {sw[2]}，独立计算 W = {ref['W']:.4f}、p = {ref['p']:.4f}")
        return line
    rec.step(["AI操作-analysis-1"], P, "AI 做 x 列的正态性检验",
             "切到统计分析页、选“正态性检验”、数据列 x；页面出概率图和检验表；那句话里 W、A² 和 p 和页面一致，W 和独立计算一致", s1, fatal=True)

    # ---------------------------------------------------------------- 2. 过程能力（子组大小 4）
    def s2():
        r = drive(ui, console, "capability_analysis", {"dataset": ds, "column": "x", "lsl": 18.8, "usl": 21.2, "subgroup_size": 4})
        ui.check(r["ok"], f"调用失败：{r['text'][:300]}")
        on_page("capability")
        got = fields(["anCol", "anLsl", "anUsl", "anTarget", "anSubMode", "anSubSize", "anWithin", "anTransform", "anCapConf", "anCapBound"])
        want = {"anCol": "x", "anLsl": "18.8", "anUsl": "21.2", "anTarget": "", "anSubMode": "size", "anSubSize": "4",
                "anWithin": "auto", "anTransform": "none", "anCapConf": "0.95", "anCapBound": "two"}
        ui.check(got == want, f"页面上填的参数不对：{got}，应为 {want}")
        ui.check(page.locator("#anOut svg").count() >= 1, "页面上没有画出能力直方图")
        rw, rp = row(ui, "Cpk / Ppk"), row(ui, "Cp / Pp")
        line = r["line"]
        ui.check(rw is not None and rp is not None, "页面上没有能力指数表")
        if rw and rp:
            for k, v in (("Cp", rp[1]), ("Pp", rp[2]), ("Cpk", rw[1]), ("Ppk", rw[2])):
                ui.check(f"{k} = {v}" in line, f"那句话里的 {k} 和页面（{v}）不一致：{line}")
            m, s = x.mean(), x.std(ddof=1)
            ppk = min(21.2 - m, m - 18.8) / (3 * s)
            ui.check(close(fnum(rw[2]), ppk, 1.1e-3), f"页面上 Ppk = {rw[2]}，独立计算 {ppk:.4f}")
            st["ppk_before"] = rw[2]
        ui.check("15 个子组" in line, f"那句话应写出 15 个子组：{line}")
        txt = r["text"]
        ui.check("没指定的参数按页面默认值" in txt and "能力指数置信水平 0.95" in txt and "置信区间 双侧区间" in txt,
                 f"没说明用了哪些默认值：{txt[:400]}")
        res = result_json(txt) or {}
        ui.check(res.get("on_page") is True and "histogram" not in res, f"结果 JSON 不对：{str(res)[:300]}")
        return line
    rec.step(["AI操作-analysis-2"], P, "AI 算 x 列的过程能力（LSL 18.8、USL 21.2、每 4 行一个子组）",
             "选“过程能力”，规格限、子组照填，其余是页面默认；出直方图和指数表；Cp / Cpk / Pp / Ppk 和页面一致，Ppk 和独立计算一致；写明默认值", s2)

    # ---------------------------------------------------------------- 3. 用户接手改规格上限再算
    def s3():
        fill(page.locator("#anUsl"), "21.5")        # 和用户一样：出结果后设置栏收起时先点“改设置”
        click(page.locator("#anRun"))
        page.wait_for_function("() => !document.getElementById('anRun').disabled", timeout=30000)
        page.wait_for_timeout(300)
        rw = row(ui, "Cpk / Ppk")
        m, s = x.mean(), x.std(ddof=1)
        ppk = min(21.5 - m, m - 18.8) / (3 * s)
        ui.check(rw is not None and close(fnum(rw[2]), ppk, 1.1e-3), f"用户改 USL 为 21.5 后 Ppk 应约为 {ppk:.4f}，页面上是 {rw}")
        return f"改后 Ppk = {rw[2] if rw else '—'}（改前 {st.get('ppk_before')}）"
    rec.step(["AI操作-analysis-3"], P, "AI 算完后，用户自己把规格上限改成 21.5 再点“计算”", "页面照用户改的值重算（AI 填的参数可以接着改）", s3)

    # ---------------------------------------------------------------- 4. 超出常用范围：照算并提醒；没说的子组回到默认
    def s4():
        seen = []
        def on_req(q):
            if q.method == "POST" and q.url.split("?")[0].endswith("/api/stats/capability"):
                seen.append(q.url)
        page.on("request", on_req)
        try:
            r = drive(ui, console, "capability_analysis", {"dataset": ds, "column": "x", "lsl": 18.8, "usl": 21.2, "conf": 0.999})
            page.wait_for_timeout(1500)     # “自动重算”约半秒后才会动手；等过这段时间再数
        finally:
            page.remove_listener("request", on_req)
        ui.check(r["ok"], f"调用失败：{r['text'][:300]}")
        ui.check(len(seen) == 1, f"AI 点一次“计算”页面只应算一次（自动重算不应再按同样参数算一遍），实际发了 {len(seen)} 次")
        on_page("capability")
        ui.check(val(ui, "#anCapConf") == "0.999", f"置信水平应照 0.999 填，实际 {val(ui, '#anCapConf')}")
        ui.check(val(ui, "#anSubMode") == "none" and val(ui, "#anUsl") == "21.2",
                 f"这次没说子组：应回到默认“单值数据”，不沿用上一次的设置；子组 {val(ui, '#anSubMode')}，USL {val(ui, '#anUsl')}")
        ui.check("超出常用范围" in r["text"] and "0.999" in r["text"], f"应提醒置信水平超出常用范围：{r['text'][:400]}")
        rw = row(ui, "Cpk / Ppk")
        ref = R.capability_individuals(x, 18.8, 21.2)
        ui.check(rw is not None and close(fnum(rw[1]), ref["Cpk"], 1.1e-3) and f"Cpk = {rw[1]}" in r["line"],
                 f"单值数据的 Cpk：页面 {rw}，独立计算 {ref['Cpk']:.4f}，那句话：{r['line']}")
        ci = [p for p in page.locator("#anOut").all_inner_texts()]
        ui.check(any("99.9%" in c for c in ci), "页面上的置信区间应按 99.9% 算")
        return r["line"]
    rec.step(["AI操作-analysis-4"], P, "AI 用置信水平 0.999 算过程能力（超出常用范围 0.8–0.995），没说子组",
             "照 0.999 算并提醒一句；子组回到默认“单值数据”；Cpk 和独立计算一致", s4)

    # ---------------------------------------------------------------- 5. 没法算：不运行，页面不动
    def s5():
        before = out_html(ui)
        r = drive(ui, console, "capability_analysis", {"dataset": ds, "column": "x", "lsl": 21, "usl": 19})
        ui.check(not r["ok"] and "没法计算" in r["text"] and "没有运行" in r["text"], f"LSL ≥ USL 应直接说明没法算、不运行：{r['text'][:300]}")
        ui.check(out_html(ui) == before and val(ui, "#anLsl") == "18.8", "没法算时页面不应被改动")
        r2 = drive(ui, console, "tolerance_interval", {"dataset": ds, "column": "x", "p": 1.2})
        ui.check(not r2["ok"] and "没法计算" in r2["text"] and "[0.5, 0.9999]" in r2["text"], f"p = 1.2 应拒绝：{r2['text'][:300]}")
        ui.check(val(ui, "#anKind") == "capability" and out_html(ui) == before, "p = 1.2 被拒绝时页面不应被改动")
        return r["line"] + "｜" + r2["line"]
    rec.step(["AI操作-analysis-5"], P, "AI 用规格下限 21、上限 19 算过程能力；用 p = 1.2 算容差区间",
             "都说明没法算、没有运行；页面上的输入框和结果都不动", s5)

    # ---------------------------------------------------------------- 6–18. 假设检验：13 种都在页面上做
    xa, xb = x[D["grp"] == "A"], x[D["grp"] == "B"]
    byb = [x[D["batch"] == b] for b in "PQR"]
    k_ok, n_ok = int(D["ok"].sum()), len(D["ok"])
    cases = [
        ("t_one", {"column": "x", "mu0": 20}, {"anCol": "x", "anH0": "20", "anAlt": "two-sided", "anConf": "0.95"},
         lambda: abs(R.t_one(x, 20)["t"]), "μ₀ = 20"),
        ("t_two", {"column": "x", "by": "组别"}, {"anLayout": "by", "anCol": "x", "anBy": "组别", "anEq": "0", "anH0": "0"},
         lambda: abs(R.welch(xa, xb)["t"]), "假设差 = 0"),
        ("t_paired", {"column": "x", "column2": "y", "diff0": -0.1}, {"anCol": "x", "anCol2": "y", "anH0": "-0.1"},
         lambda: abs(R.t_one(x - y, -0.1)["t"]), "假设差 = -0.1"),
        ("anova", {"column": "x", "by": "批次"}, {"anLayout": "by", "anCol": "x", "anBy": "批次"},
         lambda: R.anova_oneway(byb)["F"], ""),
        ("welch_anova", {"column": "x", "column2": "y"}, {"anLayout": "cols"},
         lambda: R.welch_anova([x, y])["F"], ""),
        ("prop_one", {"column": "合格", "p0": 0.3}, {"anSum": "0", "anCol": "合格", "anEvent": "", "anMethod": "exact", "anH0": "0.3"},
         lambda: k_ok, "p₀ = 0.3"),
        ("prop_two", {"summary": {"k1": 4, "n1": 30, "k2": 11, "n2": 30}},
         {"anSum": "1", "anK1": "4", "anN1": "30", "anK2": "11", "anN2": "30"},
         lambda: abs((4 / 30 - 11 / 30) / math.sqrt(15 / 60 * 45 / 60 * (2 / 30))), ""),
        ("var_one", {"column": "x", "sigma0": 0.5}, {"anCol": "x", "anH0": "0.5"}, lambda: R.var_one(x, 0.5)["chi2"], "σ₀ = 0.5"),
        ("var_two", {"column": "x", "column2": "y"}, {"anLayout": "cols", "anCol": "x", "anCol2": "y"},
         lambda: R.var_two(x, y)["F"], ""),
        ("levene", {"column": "x", "by": "批次"}, {"anLayout": "by", "anBy": "批次"}, lambda: R.levene_bf(byb)["F"], ""),
        ("sign", {"column": "x", "m0": 20, "alternative": "greater"}, {"anH0": "20", "anAlt": "greater"},
         lambda: R.sign_test(x, 20)["above"], "假设中位数 = 20"),
        ("wilcoxon", {"column": "x", "column2": "y"}, {"anCol": "x", "anCol2": "y", "anH0": "0"},
         lambda: R.wilcoxon_signed(x - y, 0)["W"], ""),
        ("mann_whitney", {"column": "x", "column2": "y", "conf": 0.9}, {"anLayout": "cols", "anCol2": "y", "anConf": "0.9"},
         lambda: R.mann_whitney(x, y), ""),
    ]
    for i, (test, args, want, ref, h0txt) in enumerate(cases):
        def sx(test=test, args=args, want=want, ref=ref, h0txt=h0txt):
            r = drive(ui, console, "hypothesis_test", {"dataset": ds, "test": test, **args})
            ui.check(r["ok"], f"调用失败：{r['text'][:300]}")
            on_page("test")
            ui.check(val(ui, "#anTest") == test, f"“检验”应选 {test}，实际 {val(ui, '#anTest')}")
            got = fields(want)
            ui.check(got == want, f"页面上填的参数不对：{got}，应为 {want}")
            if test == "prop_two":
                # 用汇总数时请求里不再带藏起来的分组列，页面上“本结果”一行也不写没用到的分组列（12-30 修复）
                rj = result_json(r["text"]) or {}
                us = rj.get("used_settings") or {}
                ui.check("by" not in us and "event" not in us, f"汇总数的双比例检验请求里还带着分组列或事件：{us}")
                ui.check("分组 / 子组列" not in page.locator("#tab-analysis").inner_text(), "“本结果”一行还写着没用到的分组列")
            if test == "welch_anova":
                cols = page.evaluate("() => [...document.getElementById('anCols').selectedOptions].map(o => o.value)")
                ui.check(sorted(cols) == ["x", "y"], f"“各组所在的列”应选 x、y，实际 {cols}")
            sc = tables(ui)[0] if tables(ui) else []          # 第一行是表头“项目 / 值”，然后是统计量、p 值……
            line = r["line"]
            ui.check(len(sc) >= 3 and sc[2][0] == "p 值", f"页面上没有检验结果表：{sc[:3]}")
            if len(sc) >= 3:
                stat_name, stat_val = sc[1][0], sc[1][1]
                ui.check(f"{stat_name} = {stat_val}" in line, f"那句话里的统计量和页面（{stat_name} = {stat_val}）不一致：{line}")
                verdict = next((p for p in paras(ui) if p.startswith("p = ")), "")
                ui.check(verdict and verdict.rstrip("。") in line, f"那句话里的结论和页面（{verdict}）不一致：{line}")
                ui.check(f"p = {sc[2][1]}" in line, f"那句话里的 p 和页面（{sc[2][1]}）不一致")
                rv = ref()
                if isinstance(rv, dict):       # Mann-Whitney：页面可能报 U₁ 或较小的 U
                    ok = any(close(abs(fnum(stat_val)), v, 2e-3 * max(1, abs(v))) for v in (rv["U"], rv["U_min"], abs(rv["z"])))
                    rv = f"U = {rv['U']:.4f} / {rv['U_min']:.4f}"
                else:
                    ok = close(abs(fnum(stat_val)), rv, 2e-3 * max(1, abs(rv)))
                ui.check(ok, f"{stat_name} 页面上是 {stat_val}，独立计算 {rv}")
            if h0txt:
                ui.check(h0txt in line, f"那句话里应写出假设值 {h0txt}：{line}")
            return line
        rec.step([f"AI操作-analysis-{6 + i}"], P, f"AI 做假设检验 {test}（{args}）",
                 "切到统计分析页、选“假设检验”和这种检验，数据格式、假设值等照填，没说的是页面默认；页面出结果表；"
                 "那句话里的统计量、p 值和结论和页面一致，统计量和独立计算一致", sx)

    # ---------------------------------------------------------------- 19. 非正态过程能力（后台任务）
    def s19():
        r = drive(ui, console, "capability_nonnormal", {"dataset": ds, "column": "寿命", "usl": 8})
        ui.check(r["ok"], f"调用失败：{r['text'][:300]}")
        on_page("nonnormal")
        got = fields(["anCol", "anLsl", "anUsl", "anDist"])
        ui.check(got == {"anCol": "寿命", "anLsl": "", "anUsl": "8", "anDist": "auto"}, f"页面上填的参数不对：{got}")
        ui.check(page.locator("#anOut svg").count() >= 2, "页面上没有画出拟合直方图和概率图")
        rp = row(ui, "Ppk")
        line = r["line"]
        ui.check(rp is not None and f"Ppk = {rp[1]}" in line, f"那句话里的 Ppk 和页面（百分位法 {rp}）不一致：{line}")
        h2 = page.locator("#anOut h2").first.inner_text()
        name = re.search(r"（(.+?)）", h2)
        ui.check(name is not None and name.group(1) in line, f"那句话里的分布和页面标题（{h2}）不一致：{line}")
        ui.check("分布 自动" in r["text"], f"没说明分布用了默认的“自动”：{r['text'][:300]}")
        return line
    rec.step(["AI操作-analysis-19"], P, "AI 算寿命列的非正态过程能力（USL 8）",
             "选“非正态过程能力”，分布用默认“自动”；页面上的后台任务算完出图出表；Ppk 和分布名和页面一致", s19)

    # ---------------------------------------------------------------- 20. 能力六合图
    def s20():
        r = drive(ui, console, "capability_sixpack", {"dataset": ds, "column": "x", "lsl": 18.8, "usl": 21.2, "target": 20,
                                                      "subgroup_size": 5})
        ui.check(r["ok"], f"调用失败：{r['text'][:300]}")
        on_page("sixpack")
        got = fields(["anLsl", "anUsl", "anTarget", "anSubMode", "anSubSize", "anWithin", "anCapConf"])
        want = {"anLsl": "18.8", "anUsl": "21.2", "anTarget": "20", "anSubMode": "size", "anSubSize": "5", "anWithin": "auto",
                "anCapConf": "0.95"}
        ui.check(got == want, f"页面上填的参数不对：{got}，应为 {want}")
        nfig = page.locator("#anOut .sixpack .figure").count()
        ui.check(nfig == 6, f"六合图应有 6 张图，实际 {nfig}")
        # 六合图只用置信水平：不再显示改了没作用的“置信区间（双侧 / 单侧下限）”下拉框（12-30 修复）
        ui.check(page.evaluate("() => document.getElementById('anCapBoundBox').classList.contains('hidden')"),
                 "六合图不该显示“置信区间”下拉框（请求里不带这个设置）")
        rw = row(ui, "Cpk / Ppk")
        line = r["line"]
        ui.check(rw is not None and f"Cpk = {rw[1]}" in line and f"Ppk = {rw[2]}" in line, f"那句话里的 Cpk / Ppk 和页面（{rw}）不一致：{line}")
        txt = " ".join(paras(ui))
        m = re.search(r"超限 (\d+) 点，\S+ 图超限 (\d+) 点", txt)
        ui.check(m is not None and f"超限 {m.group(1)} 点" in line and f"超限 {m.group(2)} 点" in line,
                 f"那句话里的超限点数和页面（{m.group(0) if m else txt[:200]}）不一致：{line}")
        ui.check("12 个子组" in line, f"60 行每 5 行一个子组应是 12 个子组：{line}")
        return line
    rec.step(["AI操作-analysis-20"], P, "AI 画 x 列的能力六合图（LSL 18.8、USL 21.2、目标 20、每 5 行一个子组）",
             "选“能力六合图”，照填；页面出 6 张图和指数表；Cpk / Ppk、超限点数和页面一致", s20)

    def s20b():
        # 用户自己把子组大小改成 1 再点“计算”：以前把整列当成一个子组，组内 σ 算成整体 σ；现在说明要选“单值”（12-30 修复）
        fill(page.locator("#anSubSize"), "1")
        click(page.locator("#anRun"))
        expect(page.locator("#anMsg")).to_contain_text("单值", timeout=30000)
        ui.check(page.locator("#anMsg.err").count() == 1, f"子组大小 1 应报错：{page.locator('#anMsg').inner_text()}")
        msg = page.locator("#anMsg").inner_text()
        fill(page.locator("#anSubSize"), "5")
        return msg
    rec.step(["AI操作-analysis-20b"], P, "用户把六合图的子组大小改成 1 再点“计算”", "报错说明子组大小至少 2、单值数据请选“单值”，不出结果", s20b,
             expect_err=r"400 .*?/api/stats/sixpack")

    # ---------------------------------------------------------------- 21. 容差区间
    def s21():
        r = drive(ui, console, "tolerance_interval", {"dataset": ds, "column": "x", "p": 0.95, "conf": 0.99, "method": "howe"})
        ui.check(r["ok"], f"调用失败：{r['text'][:300]}")
        on_page("tolerance")
        got = fields(["anTolP", "anTolConf", "anTolSides", "anTolMethod"])
        ui.check(got == {"anTolP": "0.95", "anTolConf": "0.99", "anTolSides": "two", "anTolMethod": "howe"}, f"页面上填的参数不对：{got}")
        rn = row(ui, "正态（k = ")
        line = r["line"]
        ui.check(rn is not None, "页面上没有容差区间表")
        if rn:
            k = re.search(r"k = ([\d.]+)", rn[0]).group(1)
            ui.check(f"正态 [{rn[1]}, {rn[2]}]（k = {k}）" in line, f"那句话里的正态区间和页面（{rn[:3]}）不一致：{line}")
            ref = R.tolerance_k_howe(len(x), 0.95, 0.99)
            ui.check(close(float(k), ref, 1.5e-3), f"Howe 近似 k：页面 {k}，独立计算 {ref:.4f}")
        ui.check("区间 双侧" in r["text"], f"没说明区间用了默认的“双侧”：{r['text'][:300]}")
        return line
    rec.step(["AI操作-analysis-21"], P, "AI 算 x 列的容差区间（p = 0.95、置信水平 0.99、Howe 近似）",
             "选“容差区间”，照填，区间用默认双侧；页面出图和表；区间和 k 和页面一致，k 和独立计算一致", s21)

    # ---------------------------------------------------------------- 22. 合理子组检验
    def s22():
        r = drive(ui, console, "rational_subgroup", {"dataset": ds, "column": "x", "subgroup_size": 5})
        ui.check(r["ok"], f"调用失败：{r['text'][:300]}")
        on_page("rational")
        ui.check(val(ui, "#anSubMode") == "size" and val(ui, "#anSubSize") == "5", "子组应按每 5 行填")
        ui.check(page.locator("#anOut svg").count() >= 1, "页面上没有画出 X̄ 图")
        txt = " ".join(" ".join(c for c in rr) for t in tables(ui) for rr in t)
        m = re.search(r"比值 ([\d.]+)", txt)
        fp = row(ui, "子组间")
        line = r["line"]
        ui.check(m is not None and f"= {m.group(1)}" in line, f"那句话里的比值和页面（{m.group(0) if m else '—'}）不一致：{line}")
        ui.check(fp is not None and f"F = {fp[4]}，p = {fp[5]}" in line, f"那句话里的 F、p 和页面（{fp}）不一致：{line}")
        ui.check("12 个子组" in line, f"应是 12 个子组：{line}")
        if fp:
            ref = R.anova_oneway([x[i:i + 5] for i in range(0, 60, 5)])["F"]
            ui.check(close(fnum(fp[4]), ref, 1e-3 * max(1, ref)), f"子组间 F：页面 {fp[4]}，独立计算 {ref:.4f}")
        return line
    rec.step(["AI操作-analysis-22"], P, "AI 做 x 列的合理子组检验（每 5 行一个子组）",
             "选“合理子组检验”，照填；页面出 X̄ 图和表；比值、F、p 和页面一致，F 和独立计算一致", s22)

    # ---------------------------------------------------------------- 23. 合理子组检验没给子组：不运行
    def s23():
        before = out_html(ui)
        r = drive(ui, console, "rational_subgroup", {"dataset": ds, "column": "x"})
        ui.check(not r["ok"] and "子组" in r["text"] and "没有运行" in r["text"], f"没给子组应说明、不运行：{r['text'][:300]}")
        ui.check(out_html(ui) == before, "不运行时页面结果不应被改动")
        return r["line"]
    rec.step(["AI操作-analysis-23"], P, "AI 做合理子组检验但没说子组", "说明要给子组列或子组大小、没有运行；页面不动", s23)

    # ---------------------------------------------------------------- 24. 页面上没有的设置：交回原因，页面不动
    def s24():
        before = out_html(ui)
        r = drive(ui, console, "capability_analysis", {"dataset": ds, "column": "x", "usl": 21.2, "within": "pooled"})
        ui.check("组内标准差的估计方法" in r["text"] and "没有在页面上运行" in r["text"],
                 f"页面上没有“合并标准差”这个选项：应说明原因：{r['text'][:300]}")
        ui.check(out_html(ui) == before and val(ui, "#anKind") == "rational", "页面上没有的设置：页面不应被改动")
        return r["line"]
    rec.step(["AI操作-analysis-24"], P, "AI 用组内标准差方法 pooled（页面下拉框里没有）算过程能力",
             "不在页面上硬填，说明页面上没有这个选项；页面不动", s24)

    # ---------------------------------------------------------------- 25. 列名不对：不切页，直接说明
    def s25():
        go(ui, "数据")
        r = drive(ui, console, "normality_test", {"dataset": ds, "column": "不存在的列"})
        ui.check(not r["ok"] and "没有“不存在的列”这一列" in r["text"], f"列名不对应直接说明：{r['text'][:300]}")
        ui.check(visible_tab(ui) == "tab-data", f"列名不对时不应切页，实际显示 {visible_tab(ui)}")
        return r["line"]
    rec.step(["AI操作-analysis-25"], P, "在数据页时，AI 给一个数据集里没有的列做正态性检验", "说明数据集里没有这一列（列出有哪些），不切页", s25)
