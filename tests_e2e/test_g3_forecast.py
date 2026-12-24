"""g3 组：案例应用 › 预测（趋势回归、ARIMA、指数平滑、灰色模型 GM(1,1)）。

独立核对：趋势 + 季节虚拟变量回归的 R² 和第 1 期预测值（numpy 最小二乘）；GM(1,1) 的发展系数和预测值（邓聚龙教材算法）；
平稳 AR(1)（φ = 0.6，n = 200）上 ARIMA 自动定阶应选 (1,0,0)（H265、H267）；默认列不选时间索引（H264）；
置信水平填 1 的报错不露内部字段名且旧图标旧（H263）；数据接近 0 时 MAPE 要提醒（H258）；GM(1,1) 的精度等级和检查项一致（H256）。
"""
from __future__ import annotations

import math
import re

import numpy as np
import pytest

import g3_data as D
import g3_ref as R
from conftest import OUT
from g3_ui import (Items, attr_leaks, close, dump_dom, export_figure, fig_by_title, figures, first_num, has_num, import_csv, is_err,
                   kv_table, msg_text, near_nums, no_raw_error, option_leaks, pick_ds, section, stale_state, table_by_head, text_leaks,
                   value, wait_btn)
from helpers import click, fill, nav, reveal, select_by_text, tab

DD = OUT / "g3_data"


@pytest.fixture
def items(ui, request):
    it = Items(ui, ui.name)
    yield it
    it.save()


def _page(ui, ds, model=None):
    nav(ui, "预测")
    t = tab(ui)
    pick_ds(t.locator("#fcDs"), ds)
    t.locator("#fcDs").dispatch_event("change")
    if model:
        _model(t, model)
    return t


def _model(t, model):
    m = t.locator("#fcModel")
    reveal(m)
    m.select_option(model)
    m.dispatch_event("change")


def _run(t, timeout=120):
    btn = t.locator("#fcRun")
    click(btn)
    wait_btn(btn, timeout)
    return t.locator("#fcMsg"), t.locator("#fcOut")


def _fc_table(out):
    return table_by_head(out, "期", "预测值") or []


def test_g3_forecast_arima_regression(ui, items):
    """ARIMA 自动定阶（平稳 AR(1) 应选 (1,0,0)）、手动阶数、趋势回归（R² 和预测值与 numpy 一致）、默认列、异常输入、旧结果"""
    d = D.ar_series(DD)
    name = "G3-AR序列"
    import_csv(ui, d["path"], name)
    t = _page(ui, name)
    with section(ui, items, ["F0831", "F0832", "H264"], "默认列"):
        items.check(value(t.locator("#fcCol")) == "x", ["F0832", "H264"], "选第一列是时间索引 t 的数据集",
                    "时间序列列默认选 x（不选 t）", value(t.locator("#fcCol")))
        select_by_text(t.locator("#fcCol"), "x", exact=True)
    with section(ui, items, ["F0833", "F0835", "F0836", "F0837", "F0838", "F0839", "F0852", "H265", "H267"], "ARIMA 自动定阶"):
        _model(t, "arima")
        items.check(t.locator("#fcArimaBox").is_visible() and not t.locator("#fcHwBox").is_visible(), "F0833", "模型选 ARIMA",
                    "显示 p、d、q 和选阶设置，隐藏指数平滑设置", "")
        msg, out = _run(t)
        ui.shot("ARIMA-自动", full_page=True)
        dump_dom(ui, out, "ARIMA-自动")
        head = out.locator("h2").first.inner_text()
        m = re.search(r"ARIMA\s*\((\d)\s*,\s*(\d)\s*,\s*(\d)\)", head + " " + out.inner_text()[:600])
        order = tuple(int(x) for x in m.groups()) if m else None
        items.check(order == (1, 0, 0), ["F0835", "F0836", "F0837", "F0839", "H265", "H267"],
                    "平稳 AR(1)（φ = 0.6，200 点），p、d、q 都“自动”，准则 BIC", "选出 ARIMA(1,0,0)：不差分、不选过高的 AR 阶数",
                    f"选了 {order}（{head}）")
        det = out.locator("summary", has_text="自动选阶")
        if det.count():
            click(det.first)
            rows = table_by_head(out, "模型", "AIC", "BIC") or []
            items.check(len(rows) > 2, "F0852", "点开“自动选阶：比较了 N 个候选模型”", "展开后是候选模型表", f"{len(rows) - 1} 行")
        else:
            items.bad("F0852", "找“自动选阶”折叠区", "有", "没有")
        prm = table_by_head(out, "参数", "估计值") or []
        phi = [first_num(r[1]) for r in prm[1:] if re.search(r"φ|AR|ar", r[0])]
        x = d["x"] - d["x"].mean()
        phi_ls = float((x[1:] @ x[:-1]) / (x[:-1] @ x[:-1]))
        items.check(bool(phi) and close(phi[0], phi_ls, 0.05, 0.02), "F0835", "看 AR(1) 系数",
                    f"和最小二乘估计 φ̂ = {phi_ls:.3f} 相差不超过 0.03", f"表里 {phi}")
        t.locator("#fcIc").select_option("aicc")
        msg, out = _run(t)
        items.check(not is_err(msg), "F0839", "选阶准则改 AICc", "出结果", msg_text(msg)[:100])
        t.locator("#fcIc").select_option("bic")
        t.locator("#fcMax").select_option("1")
        msg, out = _run(t)
        items.check(not is_err(msg), "F0838", "p、q 最大到 1", "出结果", msg_text(msg)[:100])
        t.locator("#fcMax").select_option("3")
    with section(ui, items, ["F0835", "F0836", "F0837"], "ARIMA 手动阶数"):
        t.locator("#fcP").select_option("2")
        t.locator("#fcD").select_option("1")
        t.locator("#fcQ").select_option("1")
        msg, out = _run(t)
        head = out.locator("h2").first.inner_text() + out.inner_text()[:400]
        items.check(re.search(r"ARIMA\s*\(2\s*,\s*1\s*,\s*1\)", head) is not None, ["F0835", "F0836", "F0837"], "手动 p = 2、d = 1、q = 1",
                    "结果写 ARIMA(2,1,1)", head[:120])
        for sid in ("#fcP", "#fcD", "#fcQ"):
            t.locator(sid).select_option("auto")
    with section(ui, items, ["F0847", "F0848", "F0849", "F0850", "F0851", "F0853", "F0854"], "期数、水平、只用最后几点、判异规则"):
        fill(t.locator("#fcH"), "5")
        fill(t.locator("#fcLevel"), "0.9")
        msg, out = _run(t)
        ft = _fc_table(out)
        items.check(len(ft) == 6 and len(ft[0]) == 4, ["F0847", "F0853"], "向后预测 5 期", "预测值表 5 行，有下限、上限", str(ft[:3]))
        items.check("90" in out.inner_text() and "预测区间" in out.inner_text(), "F0848", "置信水平 0.9", "图例写 90% 预测区间", "")
        if len(ft) == 6:
            lo, mid, hi = (first_num(ft[1][2]), first_num(ft[1][1]), first_num(ft[1][3]))
            kv = kv_table(out, "指标", "数值")
            s = first_num(kv.get("残差标准差", ""))
            z = 1.6448536
            items.check(s is not None and close(hi - mid, z * s, 0.08), "F0848", "第 1 期 90% 区间的半宽",
                        f"≈ 1.645 × 残差标准差（{(z * s) if s else float('nan'):.4f}），ARIMA 一步预测", f"半宽 {hi - mid:.4f}" if hi and mid else str(ft[1]))
        fill(t.locator("#fcLast"), "60")
        msg, out = _run(t)
        kv = kv_table(out, "指标", "数值")
        items.check(first_num(kv.get("数据点数", "")) == 60, "F0849", "只用最后 60 个点", "数据点数 = 60", kv.get("数据点数"))
        fill(t.locator("#fcLast"), "2")
        msg, _ = _run(t)
        mt = msg_text(msg)
        items.check(is_err(msg) and no_raw_error(mt) is None, "F0849", "只用最后 2 个点", "拦下并用中文说明最少几个点", mt[:160])
        fill(t.locator("#fcLast"), "")
        t.locator("#fcRules").select_option("nelson")
        msg, out = _run(t)
        items.check(not is_err(msg) and len([f for f in figures(out) if f.startswith("残差")]) >= 2, ["F0850", "F0851"],
                    "残差控制图的判异规则选 Nelson 8 条", "出结果，有残差单值图和移动极差图", str(figures(out)))
        ex = export_figure(ui, fig_by_title(out, "残差自相关"))
        items.check(not any(ex.values()), "F0854", "“残差自相关”图导出 SVG / PNG / PDF", "三个文件都对", str(ex))
        fill(t.locator("#fcH"), "0")
        msg, out = _run(t)
        items.check("预测期数为 0" in out.inner_text() and not _fc_table(out), "F0847", "向后预测 0 期", "只显示拟合、写明预测期数为 0",
                    out.inner_text()[:150])
        fill(t.locator("#fcH"), "12")
    with section(ui, items, ["F0848", "H263"], "置信水平填 1"):
        msg, out = _run(t)
        fill(t.locator("#fcLevel"), "1")
        msg, _ = _run(t)
        mt = msg_text(msg)
        st = stale_state(ui, out)
        items.check(is_err(msg) and no_raw_error(mt) is None and "level" not in mt, ["F0848", "H263"], "置信水平填 1",
                    "拦下，提示用界面上的名字（预测区间置信水平），不露 level", mt[:160])
        items.check(st["note"] or st["dim"], "H263", "被拒后看旧的 95% 图", "标成旧结果", str(st))
        fill(t.locator("#fcLevel"), "0.95")
    with section(ui, items, ["F0833", "F0834", "F0846"], "趋势回归"):
        d2 = D.forecast(DD)
        import_csv(ui, d2["path"], "G3-月度")
        t = _page(ui, "G3-月度", "regression")
        items.check(value(t.locator("#fcCol")) == "产量", ["F0832", "H264"], "选“月、产量”的数据集", "默认选“产量”（不选“月”）", value(t.locator("#fcCol")))
        select_by_text(t.locator("#fcCol"), "产量", exact=True)
        t.locator("#fcTrend").select_option("linear")
        fill(t.locator("#fcPeriod"), "12")
        fill(t.locator("#fcH"), "3")
        msg, out = _run(t)
        ui.shot("趋势回归", full_page=True)
        dump_dom(ui, out, "趋势回归")
        y = d2["y"]
        ref = R.trend_season_reg(y, 12)
        kv = kv_table(out, "指标", "数值")
        items.check(has_num(kv.get("R²", ""), ref["r2"], 0.002), ["F0833", "F0834", "F0846"], "线性趋势 + 周期 12 的季节项",
                    f"R² = {ref['r2']:.4f}（numpy 最小二乘）", kv.get("R²"))
        n = len(y)
        tt = n + 1
        xrow = np.array([1, tt] + [float((tt - 1) % 12 == s) for s in range(1, 12)])
        yhat = float(xrow @ ref["beta"])
        ft = _fc_table(out)
        items.check(len(ft) > 1 and close(first_num(ft[1][1]), yhat, 0.001), "F0846", "看第 1 期预测值", f"{yhat:.3f}（自己算）",
                    str(ft[1] if len(ft) > 1 else ft))
        t.locator("#fcTrend").select_option("quadratic")
        msg, out = _run(t)
        items.check(not is_err(msg), "F0834", "趋势选二次", "出结果", msg_text(msg)[:100])
        t.locator("#fcTrend").select_option("none")
        fill(t.locator("#fcPeriod"), "1")
        msg, _ = _run(t)
        mt = msg_text(msg)
        items.check(is_err(msg) and no_raw_error(mt) is None, "F0846", "季节周期填 1", "拦下（最少 2）并用中文说明", mt[:160])
        fill(t.locator("#fcPeriod"), "12")


def test_g3_forecast_hw_gm(ui, items):
    """指数平滑（自动 / 手动平滑系数 / 乘法季节）和灰色模型 GM(1,1)（发展系数、预测值与教材算法一致，精度等级和检查项一致）；MAPE 在数据接近 0 时要提醒"""
    d2 = D.forecast(DD)
    import_csv(ui, d2["path"], "G3-月度2")
    t = _page(ui, "G3-月度2", "holt_winters")
    select_by_text(t.locator("#fcCol"), "产量", exact=True)
    with section(ui, items, ["F0840", "F0841", "F0842", "F0843", "F0844", "F0845", "F0846", "H266"], "指数平滑"):
        t.locator("#fcHwTrend").select_option("1")
        t.locator("#fcSeasonal").select_option("add")
        t.locator("#fcSeasonal").dispatch_event("change")
        fill(t.locator("#fcPeriod"), "12")
        msg, out = _run(t)
        ui.shot("HW-自动", full_page=True)
        dump_dom(ui, out, "HW-自动")
        kv = kv_table(out, "指标", "数值")
        sd = first_num(kv.get("残差标准差", ""))
        items.check(sd is not None and sd < 1.6, ["F0840", "F0841", "H266"], "Holt-Winters 加法季节（真实噪声 σ = 1）",
                    "残差标准差不明显偏大（< 1.6）", kv.get("残差标准差"))
        det = t.locator("summary", has_text="手动固定平滑系数")
        click(det.first)
        fill(t.locator("#fc_alpha"), "0.3")
        fill(t.locator("#fc_beta"), "0.05")
        fill(t.locator("#fc_gamma"), "0.2")
        msg, out = _run(t)
        prm = table_by_head(out, "参数", "估计值") or []
        fixed = [r for r in prm[1:] if "固定" in r[0]]
        items.check(len(fixed) == 3 and has_num(" ".join(r[1] for r in fixed), 0.3, 0, 1e-6), ["F0842", "F0843", "F0844", "F0845"],
                    "α = 0.3、β = 0.05、γ = 0.2 手动固定", "参数表三项标“（固定）”，值就是填的", str(prm))
        fill(t.locator("#fc_alpha"), "1.5")
        msg, _ = _run(t)
        mt = msg_text(msg)
        items.check(is_err(msg) and no_raw_error(mt) is None, "F0843", "α 填 1.5", "拦下并用中文说明范围（0–1）", mt[:160])
        for i in ("#fc_alpha", "#fc_beta", "#fc_gamma"):
            fill(t.locator(i), "")
        t.locator("#fcSeasonal").select_option("mul")
        msg, out = _run(t)
        items.check(not is_err(msg), "F0841", "季节选乘法", "出结果", msg_text(msg)[:100])
        t.locator("#fcSeasonal").select_option("none")
        t.locator("#fcSeasonal").dispatch_event("change")
        items.check(not t.locator("#fcPeriod").is_visible(), "F0846", "季节选“无季节”", "季节周期框隐藏", "")
        t.locator("#fcHwTrend").select_option("0")
        msg, out = _run(t)
        items.check(not is_err(msg) and re.search("简单指数平滑", out.inner_text()) is not None, "F0840", "趋势选“无趋势（简单指数平滑）”",
                    "结果写简单指数平滑", out.inner_text()[:150])
    with section(ui, items, ["F0833", "H256"], "GM(1,1)"):
        g = D.gm(DD)
        import_csv(ui, g["path"], "G3-灰色")
        t = _page(ui, "G3-灰色", "gm11")
        items.check(not t.locator("#fcLevel").is_visible(), "F0833", "模型选 GM(1,1)", "隐藏预测区间置信水平（GM(1,1) 没有区间）", "")
        select_by_text(t.locator("#fcCol"), "y", exact=True)
        fill(t.locator("#fcH"), "3")
        msg, out = _run(t)
        ui.shot("GM11", full_page=True)
        dump_dom(ui, out, "GM11")
        ref = R.gm11(g["y"], 3)
        ft = _fc_table(out)
        got = [first_num(r[1]) for r in ft[1:]]
        items.check(len(got) == 3 and all(close(a, b, 0.002) for a, b in zip(got, ref["forecast"])), "F0833",
                    "教材例题 2.874、3.278、3.337、3.390、3.679，向后 3 期", f"预测值 {np.round(ref['forecast'], 4).tolist()}（自己算）", str(got))
        prm = table_by_head(out, "参数", "估计值") or []
        items.check(has_num(" ".join(r[1] for r in prm[1:]), ref["a"], 0.005, 1e-4), "F0833", "看发展系数 a",
                    f"a = {ref['a']:.5f}", str(prm))
        kv = kv_table(out, "指标", "数值")
        grade = kv.get("精度等级", "")
        ok_ratio = kv.get("级比检验通过比例", "")
        C = first_num(kv.get("后验差比 C", ""))
        good = "一级" in grade or "好" in grade
        items.check(not (good and (C is None or C > 0.35)), "H256", "看精度等级和后验差比",
                    "评“一级（好）”时后验差比 C ≤ 0.35", f"等级 {grade}，C = {C}，级比通过 {ok_ratio}")
    with section(ui, items, ["H258"], "接近 0 的数据看 MAPE"):
        rng = np.random.default_rng(8)
        z = np.round(rng.normal(0, 0.5, 60), 4)
        p = D._write(DD / "g3_接近零.csv", ["序号", "残量"], [[i + 1, f"{v:.4f}"] for i, v in enumerate(z)])
        import_csv(ui, p, "G3-接近零")
        t = _page(ui, "G3-接近零", "arima")
        select_by_text(t.locator("#fcCol"), "残量", exact=True)
        msg, out = _run(t)
        txt = out.inner_text()
        items.check(re.search(r"MAPE[^。]*(没有意义|不可靠|不适用|接近 ?0|很大)|接近 ?0[^。]*MAPE", txt) is not None, "H258",
                    "数据在 0 上下波动时看 MAPE", "提醒 MAPE 在数据接近 0 时没有意义", re.findall(r"[^。\n]*MAPE[^。\n]*", txt)[:3])


@pytest.mark.parametrize("lang", ["en"], indirect=True)
def test_g3_forecast_english(ui, items, lang):
    """英文界面：预测页（ARIMA 结果）没有残留中文"""
    d = D.ar_series(DD)
    import_csv(ui, d["path"], "G3-AR-en")
    ui.page.evaluate("goPage('forecast')")
    t = tab(ui)
    pick_ds(t.locator("#fcDs"), "G3-AR-en")
    t.locator("#fcDs").dispatch_event("change")
    _model(t, "arima")
    msg, out = _run(t)
    ui.shot("英文-预测", full_page=True)
    allow = ("G3",)
    tl = text_leaks(t, allow)
    items.check(not tl, "F0851", "英文界面做 ARIMA，看整页文字", "没有中文", str(tl[:12]))
    al = attr_leaks(t, allow)
    items.check(not al, "F0851", "英文界面看 aria-label / title / placeholder", "没有中文", str(al[:12]))
    ol = option_leaks(t)
    items.check(not ol, "F0833", "英文界面看下拉选项", "没有中文", str(ol[:12]))
    fill(t.locator("#fcLevel"), "1")
    msg, _ = _run(t)
    mt = msg_text(msg)
    items.check(is_err(msg) and not re.search(r"[\u4e00-\u9fff]", mt), "F0848", "英文界面置信水平填 1", "英文报错", mt[:160])
