"""g3 组：案例应用 › 可解释报警。

数据：三变量相关过程（ρ = 0.5），第 401 行起 x2 偏移 1.5σ；第 150–170 行有一段同样的 x2 偏移记在“状态”列里（历史故障）。
独立核对：变点估计离真实变点 401 不远、近似 95% 范围包含 401；MYT 判 x2 显著；最像的历史故障是“x2偏移”；
单变量 EWMA / CUSUM / Shewhart 的控制限按共同 ARL0 校准——用表里显示的 L / h 自己按马尔可夫链 / 正态公式算 ARL0，应接近目标。
在控窗口（第 311–390 行）应判“无变化”（H260）；报警行超出总行数时提示要说清（H255）；默认列不选序号、故障记录列不能同时当监控列（H259）。
"""
from __future__ import annotations

import re

import numpy as np
import pytest

import g3_data as D
import g3_ref as R
from conftest import OUT
from g3_ui import (Items, attr_leaks, close, dump_dom, export_figure, fig_by_title, figures, first_num, import_csv, is_err, kv_table,
                   msg_text, no_raw_error, numbers, option_leaks, pick_ds, section, select_multi, selected, stale_state, table_by_head,
                   text_leaks, value, wait_btn)
from helpers import click, fill, nav, reveal, select_by_text, tab

DD = OUT / "g3_data"
NAME = "G3-报警过程"


@pytest.fixture
def items(ui, request):
    it = Items(ui, ui.name)
    yield it
    it.save()


def _page(ui, ds=NAME):
    nav(ui, "可解释报警")
    t = tab(ui)
    pick_ds(t.locator("#alDs"), ds)
    t.locator("#alDs").dispatch_event("change")
    return t


def _run(t, timeout=180):
    btn = t.locator("#alRun")
    click(btn)
    wait_btn(btn, timeout)
    return t.locator("#alMsg"), t.locator("#alOut")


def _cols(t, cols):
    select_multi(t.locator("#alCols"), cols)
    t.locator("#alCols").dispatch_event("change")


def test_g3_alarm_multivariate(ui, items):
    """多变量（T²）：变点、变化类型、哪个变量、像哪类旧故障都和数据的真实设定一致；默认列、异常输入、在控窗口不判有变化"""
    d = D.mv(DD)
    import_csv(ui, d["path"], NAME)
    t = _page(ui)
    with section(ui, items, ["F0816", "F0817", "F0824", "H259"], "默认列"):
        sc = selected(t.locator("#alCols"))
        items.check(set(sc) == {"x1", "x2", "x3"}, ["F0817", "H259"], "选第一列是“序号”、最后一列是文字“状态”的数据集",
                    "变量列默认 x1、x2、x3（不选序号）", str(sc))
        items.check(value(t.locator("#alArl0")) == "200", "F0823", "选了 3 个变量时看共同 ARL0", "默认 200（多变量）", value(t.locator("#alArl0")))
    with section(ui, items, ["F0818", "F0819", "F0820", "F0822", "F0824", "F0825", "F0826", "F0827", "F0828", "F0829", "H257"], "T² 报警解释"):
        _cols(t, ["x1", "x2", "x3"])
        fill(t.locator("#alRef"), "300")
        t.locator("#alMethod").select_option("auto")
        fill(t.locator("#alAfter"), "401")
        fill(t.locator("#alAlarm"), "")
        fill(t.locator("#alWindow"), "200")
        select_by_text(t.locator("#alLabel"), "状态", exact=True)
        msg, out = _run(t)
        ui.shot("报警解释-T2", full_page=True)
        dump_dom(ui, out, "报警解释-T2")
        h2 = out.locator("h2").first.inner_text()
        alarm = first_num(h2)
        items.check(not is_err(msg) and alarm is not None and alarm >= 401, ["F0818", "F0819", "F0820", "F0825"],
                    "参考 300 行、方法“自动”、从第 401 行起找、故障记录列“状态”，点“解释报警”", "标题写“第 N 行报警的解释”，N ≥ 401",
                    msg_text(msg)[:120] or h2)
        models = table_by_head(out, "模型", "变点（行）", "证据份额") or []
        step = next((r for r in models[1:] if "阶跃" in r[0] and "波动" not in r[0]), None)
        cp = first_num(step[1]) if step else None
        rng = numbers(step[2]) if step else []
        in_ci = len(rng) >= 2 and rng[0] - 0.5 <= 401 <= rng[1] + 0.5
        items.check(step is not None and cp is not None and abs(cp - 401) <= 15 and in_ci, "F0827",
                    "看“均值阶跃”模型的变点和近似 95% 范围", "变点离真实的 401 不超过 15 行，范围包含 401", str(step))
        share = {r[0]: first_num(r[-1]) for r in models[1:]}
        best = max(share, key=lambda k: share[k] or 0) if share else ""
        items.check("阶跃" in best, ["H257"], "看哪种变化模型的证据份额最大", "均值阶跃（数据就是阶跃）", str(share))
        ins = out.locator(".insight").first.inner_text() if out.locator(".insight").count() else ""
        drift = next((v for k, v in share.items() if "漂移" in k), 0) or 0
        stepv = next((v for k, v in share.items() if "阶跃" in k and "波动" not in k), 0) or 0
        items.check(not (abs(drift - stepv) < 5 and re.search(r"类型是均值阶跃|是均值阶跃", ins)), "H257",
                    "阶跃和漂移证据差不多时看结论", "不硬判“类型是均值阶跃”", f"阶跃 {stepv}%、漂移 {drift}%；{ins[:150]}")
        myt = table_by_head(out, "变量", "条件项", "判断") or []
        sig = [r[0] for r in myt[1:] if re.search("显著|是", r[-1]) and "不" not in r[-1]]
        items.check(sig == ["x2"] or (sig and sig[0] == "x2" and len(sig) == 1), "F0828", "看 MYT 分解的判断", "只有 x2 显著", str(myt))
        sim = table_by_head(out, "历史故障", "相似度") or []
        items.check(len(sim) > 1 and "x2偏移" in sim[1][0], "F0824", "看“像哪类旧故障”", "最像的是“x2偏移”（第 150–170 行那段）", str(sim[:3]))
        for ttl, fid in (("与报警", "F0826"), ("报警前的窗口", "F0827"), ("变点之后各变量的平均偏移", "F0828"), ("变点在哪里", "F0829")):
            ex = export_figure(ui, fig_by_title(out, ttl), fmts=("svg",))
            items.check(not ex["svg"], fid, f"“…{ttl}…”图导出 SVG", "下载到 SVG", str(ex))
        nxt = out.get_by_role("button", name=re.compile("解释下一次报警"))
        if nxt.count():
            lab = nxt.first.inner_text()
            start = first_num(re.sub(r"^[^（(]*", "", lab))
            click(nxt.first)
            wait_btn(t.locator("#alRun"), 180)
            a2 = first_num(out.locator("h2").first.inner_text())
            items.check(a2 is not None and start is not None and a2 >= start and value(t.locator("#alAfter")) == str(int(start)), "F0830",
                        f"点“{lab}”", "从那一行起找下一次报警，“从第几行起”框也改成那一行", f"新报警 {a2}，框里 {value(t.locator('#alAfter'))}")
        else:
            items.skip("F0830", "解释下一次报警", "这次结果里没有“解释下一次报警”按钮（之后没有新的报警段）")
    with section(ui, items, ["F0821", "F0822", "H260"], "在控窗口"):
        fill(t.locator("#alAfter"), "")
        fill(t.locator("#alAlarm"), "390")
        fill(t.locator("#alWindow"), "80")
        msg, out = _run(t)
        models = table_by_head(out, "模型", "变点（行）", "证据份额") or []
        share = {r[0]: first_num(r[-1]) for r in models[1:]}
        best = max(share, key=lambda k: share[k] or 0) if share else ""
        items.check(not is_err(msg) and "无变化" in best, ["F0821", "F0822", "H260"], "直接指定第 390 行、窗口 80（第 311–390 行全是在控数据）",
                    "证据份额最大的是“无变化”", str(share) or msg_text(msg)[:120])
        ui.shot("在控窗口")
    with section(ui, items, ["F0821", "H255"], "报警行超出总行数"):
        fill(t.locator("#alWindow"), "200")
        fill(t.locator("#alAlarm"), "1501")
        msg, _ = _run(t)
        mt = msg_text(msg)
        st = stale_state(ui, out)
        items.check(is_err(msg) and re.search(r"500|总行数|超出|超过|没有这么多", mt) is not None and no_raw_error(mt) is None, ["F0821", "H255"],
                    "报警行填 1501（数据只有 500 行）", "提示超出总行数 500（不是“须在参考数据之后”）", mt[:160])
        items.check(st["note"] or st["dim"], "H255", "失败后看旧结果", "标成旧结果，不恢复正常亮度", str(st))
        fill(t.locator("#alAlarm"), "100")
        msg, _ = _run(t)
        mt = msg_text(msg)
        items.check(is_err(msg) and "参考" in mt and no_raw_error(mt) is None, "F0821", "报警行填 100（在参考数据里）", "提示报警行要在参考数据之后", mt[:160])
        fill(t.locator("#alAlarm"), "")
    with section(ui, items, ["F0817", "F0824", "H259"], "故障记录列同时当监控列"):
        _cols(t, ["x1", "x2", "序号"])
        select_by_text(t.locator("#alLabel"), "序号", exact=True)
        msg, _ = _run(t)
        mt = msg_text(msg)
        items.check(is_err(msg) and no_raw_error(mt) is None, ["F0824", "H259"], "故障记录列选“序号”，监控列也选了“序号”", "拦下并说明", mt[:160])
        _cols(t, [])
        msg, _ = _run(t)
        mt = msg_text(msg)
        items.check(is_err(msg) and no_raw_error(mt) is None, "F0817", "一个监控变量都不选", "提示至少选一个", mt[:160])
    with section(ui, items, ["F0818", "F0822", "F0823"], "非法数字"):
        _cols(t, ["x1", "x2", "x3"])
        select_by_text(t.locator("#alLabel"), "状态", exact=True)
        for fid, sel, bad in (("F0818", "#alRef", "2"), ("F0822", "#alWindow", "3"), ("F0823", "#alArl0", "1")):
            old = value(t.locator(sel))
            fill(t.locator(sel), bad)
            msg, _ = _run(t)
            mt = msg_text(msg)
            items.check(is_err(msg) and no_raw_error(mt) is None, fid, f"{sel} 填 {bad}", "拦下并用中文说明范围", mt[:160])
            fill(t.locator(sel), old)
        fill(t.locator("#alRef"), "")
        msg, _ = _run(t)
        mt = msg_text(msg)
        items.check(is_err(msg) and "请填写" in mt, "F0818", "参考数据行数清空", "提示“请填写…”（不当成 0）", mt[:160])
        fill(t.locator("#alRef"), "300")


def test_g3_alarm_univariate_calibration(ui, items):
    """单变量 Shewhart / EWMA / CUSUM：控制限按共同 ARL0 = 370 校准，用表里的 L / h 自己算 ARL0 接近 370；多变量选单变量方法要提示"""
    d = D.mv(DD)
    import_csv(ui, d["path"], NAME + "-单")
    t = _page(ui, NAME + "-单")
    _cols(t, ["x2"])
    items.check(value(t.locator("#alArl0")) == "370", "F0823", "只选 x2 一个变量", "共同 ARL0 自动换成 370", value(t.locator("#alArl0")))
    fill(t.locator("#alRef"), "300")
    fill(t.locator("#alAfter"), "401")
    exact = {"shewhart": lambda v: R.shewhart_arl(v), "ewma": lambda v: R.ewma_arl_markov(0.2, v, 0.0, 301),
             "cusum": lambda v: R.cusum_arl_markov(0.5, v, 0.0, 201)}
    for m, pat in (("shewhart", r"L\s*=\s*([\d.]+)"), ("ewma", r"L\s*=\s*([\d.]+)"), ("cusum", r"h\s*=\s*([\d.]+)")):
        with section(ui, items, ["F0819", "F0823"], f"{m} 校准"):
            t.locator("#alMethod").select_option(m)
            msg, out = _run(t)
            cal = table_by_head(out, "方法", "参数", "ARL0") or []
            row = next((r for r in cal[1:] if (r[-1] or "").strip() in ("是", "✓", "本次")), None) or next(
                (r for r in cal[1:] if m[:3].lower() in r[0].lower() or {"shewhart": "Shewhart", "ewma": "EWMA", "cusum": "CUSUM"}[m] in r[0]), None)
            mm = re.search(pat, row[1]) if row else None
            v = float(mm.group(1)) if mm else None
            a0 = exact[m](v) if v else None
            items.check(a0 is not None and abs(a0 - 370) <= 0.05 * 370, ["F0819", "F0823"], f"方法选 {m}，看控制限校准表",
                        "用表里的参数自己算的 ARL0 离 370 不超过 5%", f"表里 {row}；自己算 ARL0 = {a0}")
    with section(ui, items, ["F0819"], "多变量选单变量方法"):
        _cols(t, ["x1", "x2"])
        t.locator("#alMethod").select_option("ewma")
        t.locator("#alMethod").dispatch_event("change")
        hint = t.locator("#alHelp").inner_text()
        items.check("只用于单变量" in hint, "F0819", "选了 2 个变量、方法选 EWMA", "提示 EWMA 只用于单变量", hint)
        msg, _ = _run(t)
        mt = msg_text(msg)
        items.check(is_err(msg) and no_raw_error(mt) is None, "F0819", "这时点“解释报警”", "拦下并用中文说明", mt[:160])
    items.skip("H261", "报警页“已知参数”校准与实际用法（估计参数）是否一致", "要做蒙特卡洛模拟才能判断，界面上看不出来；属于算法核对，不在界面验收范围")


@pytest.mark.parametrize("lang", ["en"], indirect=True)
def test_g3_alarm_english(ui, items, lang):
    """英文界面：可解释报警页没有残留中文"""
    d = D.mv(DD)
    import_csv(ui, d["path"], "G3-alarm-en")
    ui.page.evaluate("goPage('alarm')")
    t = tab(ui)
    pick_ds(t.locator("#alDs"), "G3-alarm-en")
    t.locator("#alDs").dispatch_event("change")
    _cols(t, ["x1", "x2", "x3"])
    fill(t.locator("#alRef"), "300")
    fill(t.locator("#alAfter"), "401")
    msg, out = _run(t)
    ui.shot("英文-报警", full_page=True)
    allow = ("G3", "状态", "序号", "正常", "x2偏移")
    tl = text_leaks(t, allow)
    items.check(not tl, "F0825", "英文界面解释报警，看整页文字", "没有中文（数据里的中文除外）", str(tl[:12]))
    al = attr_leaks(t, allow)
    items.check(not al, "F0825", "英文界面看 aria-label / title / placeholder", "没有中文", str(al[:12]))
    ol = [o for o in option_leaks(t) if not any(a in o for a in allow)]
    items.check(not ol, "F0819", "英文界面看下拉选项", "没有中文", str(ol[:12]))
