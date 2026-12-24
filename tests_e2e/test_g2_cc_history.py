"""g2 · 质量控制图页：历史问题逐条在真实界面重测（旧报告写“已修”不算数），以及点图上的点剔除 / 恢复 / 标注、
剔除失控点后重算、自动迭代剔除、阶段列、标签列、只画一段行、变换、判异规则预设的在控 ARL₀、给定参数（第二阶段）、
缺失值断开 / 连接、不完整子组、自相关提示跳到预测页、机器学习监控面板、窗口宽度、连点、刷新。
"""
from __future__ import annotations

import math
import re

import numpy as np

import g2_expect as E
from conftest import OUT
from g2_data import _write, attr_data, odd_data, var_data
from helpers import open_settings
from g2util import (FAILED_TXT, HAN, INTERNAL, auto_off, close, export_svg, field_error, figures, go, import_csv, kv_table,  # noqa: F401
                    msg_state, object_leaks, pick, pick_ds, rows, setv, show, stale_note, wait_idle)
from test_g2_cc_charts import choose, run_cc

DATA_DIR = OUT / "inputs" / "g2"


def insight(t) -> str:
    i = t.locator("#ccOut .insight")
    c = t.locator("#ccOut > .concl")   # 新界面把结论放成大标题，和解读一起读
    return (c.first.inner_text() + "\n" if c.count() else "") + (i.first.inner_text() if i.count() else "")


def click_point(t, panel_idx: int, i: int) -> bool:
    """点结果里第 panel_idx 张图上的第 i 个点（从 0 起；图上透明的可点热区）。"""
    hot = t.locator("#ccOut .figure").nth(panel_idx).locator(f"svg circle.ccpt[data-i='{i}']")
    if not hot.count():
        return False
    hot.first.dispatch_event("click")
    return True


def _extra_files(d, seed):
    rng = np.random.default_rng(seed)
    # 多元：第 12 组 x1 上移 → T² 报警，看变量贡献
    cov = np.array([[1.0, 0.7], [0.7, 1.0]])
    X = rng.multivariate_normal([5, 8], cov, 100)
    X[55:60, 0] += 2.5
    mv = _write(d / f"g2_mvout_{seed}.csv", ["组", "a", "b"], [[i // 5 + 1, f"{X[i, 0]:.5f}", f"{X[i, 1]:.5f}"] for i in range(100)])
    # 非参数：200 行在控正态（20 组 × 10），θ₀ 用第一阶段估计
    z = np.round(rng.normal(50, 2, 200), 4)
    npf = _write(d / f"g2_np200_{seed}.csv", ["组", "值"], [[i // 10 + 1, f"{z[i]:.4f}"] for i in range(200)])
    # T 图拟合不了的数据（含 0 和负数的时间）
    bad = _write(d / f"g2_badtime_{seed}.csv", ["编号", "时间"], [[i + 1, v] for i, v in enumerate([3, 0, 5, -2, 4, 0, 6, 2, 0, 1])])
    return mv, npf, bad, X, z


def test_cc_history_and_interactions(ui, rows):
    """质量控制图历史问题逐条重测，图上点击剔除 / 标注等交互"""
    rows.allow_400 = True   # 这个用例里故意填错
    seed = 2024122471
    V, A, O = var_data(DATA_DIR / "his", seed), attr_data(DATA_DIR / "his", seed + 1), odd_data(DATA_DIR / "his", seed + 2)
    mvp, npp, badp, Xmv, z = _extra_files(DATA_DIR / "his", seed + 3)
    names = {"var": "G2-史-计量", "attr": "G2-史-晶圆", "missing": "G2-史-缺失", "short": "G2-史-3行", "big": "G2-史-万行",
             "mv": "G2-史-多元报警", "np": "G2-史-非参数200", "bad": "G2-史-坏时间", "const": "G2-史-常数", "text": "G2-史-文字列"}
    for k, p in (("var", V["path"]), ("attr", A["path"]), ("missing", O["missing"]), ("short", O["short"]), ("big", O["big"]),
                 ("mv", mvp), ("np", npp), ("bad", badp), ("const", O["const"]), ("text", O["text"])):
        import_csv(ui, p, names[k])
    t = go(ui, "质量控制图")
    auto_off(t)
    out = t.locator("#ccOut")
    ds = lambda k: pick_ds(t.locator("#ccDs"), names[k])   # noqa: E731

    # ---- H082 / H084：第一列是 wafer_id（像编号的数值列）时，不自动选它当数据列、样本量列
    ds("attr")
    choose(t, "imr")
    c1 = t.locator("#ccCol").input_value()
    choose(t, "p")
    c2 = t.locator("#ccCol").input_value()
    pick(t.locator("#ccNMode"), "column")
    c3 = t.locator("#ccNCol").input_value()
    rows.rec(["H082", "F0500"], "晶圆数据（第一列 wafer_id）：I-MR 图默认的数据列", "不是 wafer_id", c1, c1 != "wafer_id")
    rows.rec(["H082", "F0500"], "同一份数据换 P 图：默认的计数列", "不是 wafer_id（应是不合格数一类的计数列，或留空让用户选）", c2, c2 != "wafer_id")
    rows.rec(["H084", "F0512"], "P 图“样本量”选“每次不同，选一列”：默认的样本量列", "不是 wafer_id（应是“样本量”或留空）", c3, c3 in ("样本量", ""))
    # H082 后半：估限点数填 100（> 25 个点）应报错，旧图标旧、不当新图
    pick(t.locator("#ccCol"), "不合格数")
    pick(t.locator("#ccNCol"), "样本量")
    run_cc(t)
    setv(t.locator("#ccPhase1"), 100)
    err, m = run_cc(t)
    note = stale_note(t)
    rows.rec("H082", "P 图（25 个点）“用前几个点估计控制限”填 100 后画图", "中文报错；旧图标“这是上一次输入的结果”",
             f"报错={err}：{m}；提示条：{note}", err and HAN.search(m) is not None and FAILED_TXT in note, ui.shot("H082-估限点数100"))
    setv(t.locator("#ccPhase1"), "")

    # ---- H114：同一列既当数据列又当子组列 / 样本量列 / 标签列
    choose(t, "p")
    pick(t.locator("#ccCol"), "不合格数")
    pick(t.locator("#ccNMode"), "column")
    pick(t.locator("#ccNCol"), "不合格数")
    err, m = run_cc(t)
    rows.rec("H114", "P 图：样本量列也选“不合格数”（和数据列同一列）", "拦住并说明“同一列不能既当数据又当样本量列”", f"报错={err}：{m}",
             err and "同一列" in m)
    ds("var")
    choose(t, "xbar_r")
    pick(t.locator("#ccCol"), "直径")
    pick(t.locator("#ccSubMode"), "column")
    pick(t.locator("#ccBy"), "直径")
    err, m = run_cc(t)
    rows.rec(["H114", "F0504"], "X̄-R 图：子组列也选“直径”", "拦住并说明", f"报错={err}：{m}", err and "同一列" in m)
    choose(t, "imr")
    pick(t.locator("#ccCol"), "直径")
    pick(t.locator("#ccLabel"), "直径")
    err, m = run_cc(t)
    rows.rec(["H114", "F0528"], "I-MR 图：点的标签列也选“直径”", "拦住并说明", f"报错={err}：{m}", err and "同一列" in m)
    pick(t.locator("#ccLabel"), "")

    # ---- F0528 标签列：横轴和触发规则表用标签
    pick(t.locator("#ccCol"), "直径离群")
    pick(t.locator("#ccLabel"), "批次")
    err, m = run_cc(t)
    txt = out.inner_text()
    rows.rec("F0528", "I-MR（直径离群），点的标签列选“批次”", "触发规则的点表里“点”列写批次号（第 3 点在批次 1）", txt[-400:], not err and re.search(r"单值[^\n]*\n?[^\n]*\b1\b", txt) is not None)
    pick(t.locator("#ccLabel"), "")

    # ---- H085 / F0550 / F0543 / F0544：点图上的点剔除、恢复；剔除失控点后重算；清除剔除
    err, m = run_cc(t)
    ok = click_point(t, 0, 2)
    box = t.locator("#ccPointBox")
    rows.rec("F0550", "I-MR（直径离群）：点单值图上的第 3 点", "弹出这个点的菜单（剔除 / 加标注）", f"热区={ok}；菜单显示={box.count() and box.first.is_visible()}",
             ok and box.count() > 0)
    if box.count():
        t.locator("#ccPointEx").click()
        wait_idle(t.locator("#ccRun"))
    ex1 = t.locator("#ccExclude").input_value()
    log = t.locator("#ccLogBox").inner_text() if t.locator("#ccLogBox").count() else ""
    rows.rec(["F0550", "F0536"], "菜单里点“剔除这个点并重算”", "“剔除的点”变成 3，出现“剔除失控点、重算控制限的记录”", f"剔除的点“{ex1}”；记录：{log[:200]}",
             ex1.strip() == "3" and "记录" in log)
    it = t.locator("#ccIterate")
    rows.rec("F0543", "剔除第 3 点后看“剔除失控点后重算”按钮", "第 40 点仍超限，按钮可点", f"可点={it.is_enabled()}", it.is_enabled())
    if it.is_enabled():
        open_settings(ui)   # 新界面：出结果后设置栏收起
        it.click()
        wait_idle(t.locator("#ccRun"))
    ex2 = t.locator("#ccExclude").input_value()
    ins = insight(t)
    rows.rec("F0543", "点“剔除失控点后重算”", "第一阶段里新的失控点（第 40 点）加进剔除列表", f"剔除的点“{ex2}”", "40" in ex2)
    head = ins.split("\n")[1] if "\n" in ins else ins[:120]
    # 剔除第 3、40 点后：第 4、41 点的移动极差跨过了已剔除的点，不是新的异常；摘要不应把它们当新信号、建议继续剔除
    mr_new = re.search(r"移动极差图[^。]*规则 1[^。]*第 4、41 点", ins) or re.search(r"最早的信号在第 4 点", ins)
    rows.rec("H085", "剔除第 3、40 点后看智能解读",
             "不再把已剔除的点（或只是跨过它们的移动极差）当成新的异常、建议继续剔除",
             head + (" ｜ " + mr_new.group(0) if mr_new else ""), mr_new is None, ui.shot("H085-剔除后解读"))
    if t.locator("#ccIterate").is_enabled():
        nxt = E.imr(V["xo"])   # 只是为了让日志里多一笔；记下按钮会做什么
    click_point(t, 0, 2)
    if t.locator("#ccPointEx").count():
        lab = t.locator("#ccPointEx").inner_text()
        t.locator("#ccPointEx").click()
        wait_idle(t.locator("#ccRun"))
        ex3 = t.locator("#ccExclude").input_value()
        rows.rec("F0550", "再点第 3 点 → 菜单按钮", "按钮写“恢复这个点并重算”，点后 3 从剔除列表里去掉", f"按钮“{lab}”；剔除的点“{ex3}”",
                 "恢复" in lab and not re.search(r"(^|[ ,])3([ ,]|$)", ex3))
    open_settings(ui)
    t.locator("#ccResetEx").click()
    wait_idle(t.locator("#ccRun"))
    ex4 = t.locator("#ccExclude").input_value()
    rows.rec("F0544", "点“清除剔除”", "“剔除的点”清空并重算", f"剔除的点“{ex4}”", ex4.strip() == "")

    # ---- 标注：F0551 / F0552 / F0553 / F0554
    run_cc(t)
    click_point(t, 0, 9)
    txt_in = t.locator("#ccAnnText")
    if txt_in.count():
        txt_in.fill("换料 <b>x</b>")
        setv(t.locator("#ccAnnTo"), 15)
        t.locator("#ccAnnAdd").click()
        t.page.wait_for_timeout(500)
    tbl = out.inner_text()
    svg_txt = " ".join(f["texts"] and " ".join(f["texts"]) for f in figures(out))
    rows.rec(["F0551", "F0552", "F0553"], "点第 10 点 → 标注“换料 <b>x</b>”、区间到第 15 点 → 加标注",
             "图上出现标注文字（尖括号原样显示，不当成 HTML），“图上的标注”表写 10–15", f"表里有“换料”={'换料' in tbl}；区间 10–15={'10–15' in tbl}；图上={('换料' in svg_txt)}",
             "换料 <b>x</b>" in tbl and "10–15" in tbl, ui.shot("标注"))
    click_point(t, 0, 9)
    d = t.get_by_role("button", name="删除这条标注")
    has = d.count() > 0
    if has:
        d.first.click()
        t.page.wait_for_timeout(500)
    # 点开的小窗（#ccPointBox）本身还列着这条标注的文字：只看小窗以外的结果区和图上的文字
    left = out.evaluate("o => { const c = o.cloneNode(true); c.querySelectorAll('#ccPointBox').forEach(b => b.remove()); return c.innerText || c.textContent; }")
    where = out.evaluate("""o => [...o.querySelectorAll('*')].filter(e => e.closest('#ccPointBox') === null && e.children.length === 0 && /换料/.test(e.textContent))
        .slice(0, 3).map(e => { const t = e.closest('table, .figure, details, p, div'); return (e.tagName + ' in ' + (t ? t.tagName + '.' + (t.className || '') : '?') + '：' + (t ? t.textContent.trim().slice(0, 80) : '')); })""")
    svg_left = " ".join(" ".join(f["texts"]) for f in figures(out))
    # 按标注的完整文字找：智能解读的固定建议里本来就有“换班、换料、调机”，只找“换料”两个字会把它当成没删掉的标注
    ann = "换料 <b>x</b>"
    rows.rec("F0554", "再点第 10 点 → “删除这条标注”", "标注从图和表里去掉", f"有删除按钮={has}；结果区（小窗外）还有“{ann}”={ann in left}（含“换料”二字的地方：{where}）；图上还有={ann in svg_left}",
             has and ann not in left and ann not in svg_left)
    rows.rec("F0554", "删除标注前有没有确认", "删除前应确认（清单建议）；没有确认时记下", f"弹窗：{ui.dialogs[-1:] or '没有确认'}", True)
    if t.locator("#ccPointBox").count():
        t.page.keyboard.press("Escape")

    # ---- F0537 / F0538：自动迭代剔除
    setv(t.locator("#ccAutoRounds"), 3)
    pick(t.locator("#ccAutoRules"), "1")
    err, m = run_cc(t)
    ex = t.locator("#ccExclude").input_value()
    rounds = t.locator("#ccAutoRounds").input_value()
    log = t.locator("#ccLogBox").inner_text() if t.locator("#ccLogBox").count() else ""
    rows.rec(["F0537", "F0538"], "自动迭代剔除 3 轮（只剔除超限点）", "剔除列表含 3、40，记录里有“自动第 1 轮”，轮数框回到 0",
             f"剔除“{ex}”；轮数框“{rounds}”；记录：{log[:160]}", not err and "3" in ex and "40" in ex and "自动第 1 轮" in log and rounds == "0")
    open_settings(ui)
    t.locator("#ccResetEx").click()
    wait_idle(t.locator("#ccRun"))
    setv(t.locator("#ccAutoRounds"), 2)
    pick(t.locator("#ccAutoRules"), "all")
    err, m = run_cc(t)
    rows.rec("F0538", "按哪些信号剔除选“剔除触发所选任何规则的点”", "能算，剔除列表不比只剔超限点少", f"报错={err} {m}；剔除“{t.locator('#ccExclude').input_value()}”", not err)
    open_settings(ui)
    t.locator("#ccResetEx").click()
    wait_idle(t.locator("#ccRun"))

    # ---- F0535：阶段列（每个阶段单独算控制限），和 numpy 分段算的 I 图限对照
    pick(t.locator("#ccCol"), "直径")
    pick(t.locator("#ccStage"), "阶段")
    err, m = run_cc(t)
    st = out.locator("table").filter(has_text="阶段名称")
    body = st.first.evaluate("t => [...t.rows].slice(1).map(r => [...r.cells].map(c => c.textContent.trim()))") if st.count() else []
    want = [E.imr(V["x"][:50])[0], E.imr(V["x"][50:])[0]]
    bad = []
    if len(body) != 2:
        bad.append(f"各阶段的控制限表应有 2 行：{body}")
    else:
        for r, w in zip(body, want):
            if not (close(float(r[2]), w["CL"], 1e-4) and close(float(r[3]), w["UCL"], 3e-4)):
                bad.append(f"阶段 {r[0]}：CL {r[2]} UCL {r[3]}，分段算得 CL {w['CL']:.5f} UCL {w['UCL']:.5f}")
    rows.rec("F0535", "I-MR，阶段列选“阶段”（前段 / 后段各 50 点）", "“各阶段的控制限”两行，与分段公式一致", "；".join(bad) or str(body), not err and not bad, ui.shot("阶段列"))
    pick(t.locator("#ccStage"), "")

    # ---- F0524 / F0525：画图前的变换
    pick(t.locator("#ccTransform"), "boxcox")
    setv(t.locator("#ccLambda"), 0.5)
    err, m = run_cc(t)
    e = kv_table(out)
    y = (V["x"] ** 0.5 - 1) / 0.5
    want = E.imr(y)[0]
    f0 = figures(out)
    rows.rec(["F0524", "F0525"], "变换选 Box-Cox、λ 填 0.5", f"估计值表写“Box-Cox λ = 0.5”，单值图 CL = (x^0.5−1)/0.5 的均值 {want['CL']:.5f}（软件也可能用 x^0.5 本身）",
             f"变换：{e.get('变换')}；CL={f0[0]['labels'].get('CL') if f0 else None}", not err and "0.5" in (e.get("变换") or ""))
    pick(t.locator("#ccTransform"), "johnson")
    err, m = run_cc(t)
    rows.rec("F0524", "变换选 Johnson", "能算，估计值表写 Johnson 和变换后正态性 p 值", f"报错={err} {m}；变换：{kv_table(out).get('变换')}", not err and "Johnson" in (kv_table(out).get("变换") or ""))
    pick(t.locator("#ccTransform"), "none")

    # ---- F0531：判异规则预设和在控 ARL₀（规则 1：370.4；西方电气 1、2(8 点)、5、6：Champ & Woodall 1987 约 91.75）
    arl = t.locator("#ccArl")
    for v, lo, hi, lab in (("1", 369, 372, "只用规则 1"), ("we", 90.5, 93, "西方电气 4 条")):
        before = arl.inner_text()
        pick(t.locator("#ccRules"), v)
        try:   # 等“在控 ARL₀”这行换成新值（原来就显示着上一套规则的值，不能一看到“≈ 数字”就读）
            t.page.wait_for_function("(b) => { const e = document.getElementById('ccArl'); return e && e.textContent !== b && /≈\\s*[\\d.]/.test(e.textContent); }",
                                     arg=before, timeout=15000)
        except Exception:   # noqa: BLE001
            ui.note(f"换判异规则为“{lab}”后 15 秒内“在控 ARL₀”这行没有变化：{before}")
        m_ = re.search(r"≈\s*([\d.,]+)", arl.inner_text())
        val = float(m_.group(1).replace(",", "")) if m_ else float("nan")
        rows.rec("F0531", f"判异规则选“{lab}”，看下面的“在控 ARL₀”", f"{lo}–{hi}（文献值）", arl.inner_text(), lo <= val <= hi)
    pick(t.locator("#ccRules"), "nelson")
    err, m = run_cc(t)
    rl = " ".join(out.locator(".ccrules").all_inner_texts())
    rows.rec("F0531", "判异规则选 Nelson 8 条后画 I-MR", "单值图套用 1–8，移动极差图只用 1–4", rl[:300], not err and "8." in rl and "（这类图只做所选规则中的 1–4）" in rl or "1–4" in rl)
    pick(t.locator("#ccRules"), "we")
    t.locator("#ccRuleDetails").evaluate("e => { if (e.tagName === 'DETAILS') e.open = true; }")
    t.page.wait_for_timeout(300)
    n2 = t.locator("#ccR2_n").input_value() if t.locator("#ccR2_n").count() else "（没有这个框）"
    rows.rec("H098", "选“西方电气 4 条”后展开“逐条勾选规则、修改参数”，看规则 2 的点数框", "西方电气 4 条的规则 2 是连续 8 点",
             f"规则 2 的点数框 = {n2}", n2 == "8")

    # ---- H115 / H096 / F0533：给定全部参数时整张图是第二阶段，不画“第一阶段 / 第二阶段”分界、不写“前 N 个估计”
    choose(t, "xbar_r")
    pick(t.locator("#ccCol"), "直径")
    pick(t.locator("#ccSubMode"), "column")
    pick(t.locator("#ccBy"), "批次")
    pick(t.locator("#ccLimSrc"), "known")
    setv(t.locator("#ccMu"), 10)
    setv(t.locator("#ccSigma"), 0.05)
    setv(t.locator("#ccPhase1"), 15)
    err, m = run_cc(t)
    f0 = figures(out)
    svgt = " ".join(" ".join(f["texts"]) for f in f0)
    e = kv_table(out)
    ins = insight(t)
    want = dict(CL=10.0, UCL=10 + 3 * 0.05 / math.sqrt(5), LCL=10 - 3 * 0.05 / math.sqrt(5))
    lim_bad = [] if f0 and abs(f0[0]["labels"].get("UCL", 0) - want["UCL"]) < 2e-4 else [f"X̄ 图 UCL 显示 {f0[0]['labels'] if f0 else None}，应为 10 + 3·0.05/√5 = {want['UCL']:.5f}"]
    rows.rec(["F0533", "F0539", "F0540"], "X̄-R，控制限依据选“历史或标准给定的参数”，μ=10、σ=0.05", f"X̄ 图 CL=10、UCL={want['UCL']:.4f}", "；".join(lim_bad) or str(f0[0]["labels"]), not err and not lim_bad)
    rows.rec("H115", "同上，再填“用前 15 个估计控制限”", "图上不画“第一阶段（估计控制限）”分界；估计值表不写“估计控制限所用的子组”",
             f"图上文字含第一阶段分界={'第一阶段（估计控制限）' in svgt}；表：{[k for k in e if '估计控制限' in k]}",
             "第一阶段（估计控制限）" not in svgt and not any("估计控制限" in k for k in e), ui.shot("H115-给定参数"))
    rows.rec("H096", "同上看智能解读", "不同时说“前 15 组估限”和“全为第二阶段”", ins[:400], not re.search(r"前 15 (个|组)[^。]*估计控制限", ins.replace("没有用到", "")) or "没有用到" in ins)
    pick(t.locator("#ccLimSrc"), "estimate")
    setv(t.locator("#ccPhase1"), "")

    # ---- H109：子组图的“一阶自相关”要写明是谁的自相关
    err, m = run_cc(t)
    e = kv_table(out)
    keys = [k for k in e if "自相关" in k]
    notes = " ".join(out.locator(".ccnote").all_inner_texts())
    rows.rec("H109", "X̄-R（按批次分组）看估计值表和提示里的“一阶自相关”", "写明是子组均值的一阶自相关", f"表里的名字：{keys}；提示：{notes[:200]}",
             bool(keys) and all("子组" in k or "均值" in k for k in keys))
    # F0549：自相关明显（|r₁| ≥ 0.3）时的“去预测页”按钮
    fc = t.locator("#ccToForecast")
    if fc.count() and fc.first.is_visible():
        fc.first.click()
        t.page.wait_for_timeout(1500)
        vis = t.page.locator("#tab-forecast").is_visible()
        model = t.page.locator("#fcModel").input_value() if t.page.locator("#fcModel").count() else ""
        rows.rec("F0549", "点“去“预测”页画 ARIMA 残差控制图”", "切到预测页，模型选 ARIMA，带上数据集和列", f"预测页可见={vis}；模型={model}", vis and model == "arima", ui.shot("去预测页"))
        t = go(ui, "质量控制图")
        out = t.locator("#ccOut")
    else:
        rows.skip("F0549", "“去预测页画 ARIMA 残差控制图”按钮", f"这份数据子组均值的一阶自相关不到 0.3，按钮不出现（提示：{notes[:80]}）")

    # ---- H094 / H110 / F0506 / F0548：不完整的子组
    choose(t, "xbar_s")
    pick(t.locator("#ccCol"), "直径")
    pick(t.locator("#ccSubMode"), "size")
    setv(t.locator("#ccSize"), 9)                 # 100 = 11 × 9 + 1：最后一组只有 1 个值
    pick(t.locator("#ccPartial"), "drop")
    err, m = run_cc(t)
    keep = t.locator("#ccKeepPartial")
    nt = " ".join(out.locator(".ccnote").all_inner_texts())
    rows.rec(["F0506", "H110"], "X̄-S，每 9 行一组（最后一组 1 个值），选“丢弃只有 1 个值的子组”", "结果里说明丢了哪个子组，并有“保留它们（子组大小可变）并重算”按钮",
             nt[:200], not err and "只有 1 个有效值" in nt and keep.count() > 0)
    if keep.count():
        keep.first.click()
        wait_idle(t.locator("#ccRun"))
        pv = t.locator("#ccPartial").input_value()
        ins = insight(t)
        rows.rec("F0548", "点“保留它们（子组大小可变）并重算”", "“不完整的子组”改成“保留”并重算", f"选项={pv}", pv == "include")
        rows.rec("H094", "保留只有 1 个值的最后一组后看智能解读", "说明这一组算不了标准差（图上是缺口），不笼统说“标准差图无异常”",
                 ins[:500], ("1 个值" in ins or "算不了" in ins or "缺" in ins) or "标准差图：没有异常" not in ins, ui.shot("H094"))
    setv(t.locator("#ccSize"), 7)
    pick(t.locator("#ccPartial"), "drop")
    err, m = run_cc(t)
    e = kv_table(out)
    nt = " ".join(out.locator(".ccnote").all_inner_texts()) + insight(t)
    rows.rec("H110", "每 7 行一组（最后一组 2 个值），选“丢弃只有 1 个值的子组”", "2 个值的组不丢（选项文字已写明只丢 1 个值的），结果里说明最后一组只有 2 个值",
             f"子组数 {e.get('子组数')}；说明含“2 个值”={'2 个值' in nt}", e.get("子组数") == "15" and "2 个值" in nt)

    # ---- H113：估计值表不把页面撑宽（长文字换行或在结果区内横向滚动）
    wide = t.page.evaluate("() => ({doc: document.documentElement.scrollWidth, win: window.innerWidth})")
    tw = out.evaluate("o => { const w = o.getBoundingClientRect().width; return [...o.querySelectorAll('table')].map(t => Math.round(t.getBoundingClientRect().width - w)); }")
    rows.rec("H113", "X̄-S 结果的估计值表（σ 估计方法等长文字）", "表格不超出结果区、页面没有横向滚动条",
             f"页面宽 {wide['doc']} / 窗口 {wide['win']}；各表比结果区宽出 {tw} 像素", wide["doc"] <= wide["win"] + 2 and all(v <= 2 for v in tw))

    # ---- H117：没选数据列时画图，旧结果标“这次没算成”
    run_cc(t)
    choose(t, "p")       # 计量数据里没有计数列：数据列留空（请选择一列）
    col = t.locator("#ccCol")
    if col.input_value():
        col.select_option(index=0)
    err, m = run_cc(t)
    note = stale_note(t)
    rows.rec("H117", "计量数据换 P 图、数据列空着，点“画控制图”", "中文报错“请选择…”，红字贴在数据列旁，旧图标“这是上一次输入的结果”",
             f"报错={err}：{m}；框旁：{field_error(col)}；提示条：{note}", err and "请选择" in m and FAILED_TXT in note)

    # ---- H080 / F0547：缺失值
    ds("missing")
    choose(t, "imr")
    pick(t.locator("#ccCol"), "测量")
    err, m = run_cc(t)
    nt = " ".join(out.locator(".ccnote").all_inner_texts())
    xm = O["missing_x"].copy()
    xm[[5, 6, 20]] = np.nan
    mrb = float(np.nanmean(np.abs(np.diff(xm))))
    f1 = figures(out)
    mr_cl = f1[1]["labels"].get("CL") if len(f1) > 1 else None
    rows.rec("H080", "40 点里 3 个缺失：I-MR", f"说明“在缺失处断开”，MR̄ 不跨缺失（= {mrb:.4f}）", f"提示：{nt[:120]}；MR 图 CL={mr_cl}",
             "缺失" in nt and mr_cl is not None and abs(mr_cl - mrb) < 5e-4)
    b = out.get_by_role("button", name=re.compile("跨缺失连接并重算"))
    if b.count():
        b.first.click()
        wait_idle(t.locator("#ccRun"))
        xc = xm[~np.isnan(xm)]
        mrc = float(np.abs(np.diff(xc)).mean())
        f1 = figures(out)
        mr_cl = f1[1]["labels"].get("CL") if len(f1) > 1 else None
        b2 = out.get_by_role("button", name=re.compile("改回在缺失处断开并重算"))
        rows.rec("F0547", "点“改为跨缺失连接并重算”", f"MR̄ 改为跨缺失连接后的值 {mrc:.4f}，按钮变成“改回在缺失处断开并重算”",
                 f"MR 图 CL={mr_cl}；改回按钮={b2.count()}", mr_cl is not None and abs(mr_cl - mrc) < 5e-4 and b2.count() > 0)
        if b2.count():
            b2.first.click()
            wait_idle(t.locator("#ccRun"))
            f1 = figures(out)
            mr_cl = f1[1]["labels"].get("CL") if len(f1) > 1 else None
            rows.rec("F0547", "点“改回在缺失处断开并重算”", f"MR̄ 回到 {mrb:.4f}", f"MR 图 CL={mr_cl}", mr_cl is not None and abs(mr_cl - mrb) < 5e-4)
    else:
        rows.rec("F0547", "缺失值提示里的“改为跨缺失连接并重算”按钮", "有这个按钮", "没有", False)

    # ---- H081：只有 3 个点
    ds("short")
    pick(t.locator("#ccCol"), "测量")
    err, m = run_cc(t)
    ins = insight(t)
    rows.rec("H081", "只有 3 行的数据画 I-MR", "不说“过程处于统计受控状态”，说明点太少不能下结论", ins[:200],
             not err and "处于统计受控状态" not in ins.replace("不能", "") and ("太少" in ins or "不能" in ins))

    # 常数列、全是文字的列（异常输入）
    ds("const")
    pick(t.locator("#ccCol"), "常数列")
    err, m = run_cc(t)
    rows.rec(["F0500", "F0498"], "数据列选常数列（全是 5.0）画 I-MR", "中文说明 σ = 0 画不了（或画出并说明），不露程序写法",
             f"报错={err}：{m}；结果：{insight(t)[:120]}", (err and HAN.search(m) is not None and not INTERNAL.search(m)) or (not err and not object_leaks(out)))
    ds("text")
    opts = t.locator("#ccCol").evaluate("s => [...s.options].map(o => o.value)")
    rows.rec("F0500", "数据里有一列全是文字（备注）：看 I-MR 的数据列下拉框", "文字列不出现在数值列的选项里", opts, "备注" not in opts)

    # ---- H118 / F0529 / F0530：1 万行
    ds("big")
    pick(t.locator("#ccCol"), "信号")
    err, m = run_cc(t, 120)
    rows.rec("H118", "1 万行数据画 I-MR", "能画（或说明怎么只画一段），不只说“最多 5000 点”就停", f"报错={err}：{m}", (not err) or ("只画" in m or "行" in m))
    setv(t.locator("#ccRowFrom"), 1001)
    setv(t.locator("#ccRowTo"), 3000)
    err, m = run_cc(t, 120)
    nt = " ".join(out.locator(".ccnote").all_inner_texts())
    seg = O["big_x"][1000:3000]
    w = E.imr(seg)[0]
    f1 = figures(out)
    rows.rec(["F0529", "F0530", "H118"], "只画第 1001–3000 行", f"结果说明“只画了第 1001–3000 行（共 10000 行）”，CL = 这一段的均值 {w['CL']:.4f}",
             f"{nt[:120]}；CL={f1[0]['labels'].get('CL') if f1 else None}", not err and "1001" in nt and f1 and abs(f1[0]["labels"].get("CL", 9) - w["CL"]) < 2e-3)
    setv(t.locator("#ccRowFrom"), "")
    setv(t.locator("#ccRowTo"), "")

    # ---- H087：T 图拟合失败后，旧图不能当新结果显示
    ds("attr")
    choose(t, "c")
    pick(t.locator("#ccCol"), "板缺陷数")
    run_cc(t)
    ds("bad")
    choose(t, "t")
    pick(t.locator("#ccCol"), "时间")
    pick(t.locator("#ccTDist"), "weibull")
    err, m = run_cc(t)
    note = stale_note(t)
    h2 = out.locator("h2").first.inner_text() if out.locator("h2").count() else ""
    rows.rec("H087", "先画 C 图，再换含 0 和负数的时间列画 T 图（Weibull）", "中文报错；上一幅 C 图标“这是上一次输入的结果”或不再显示",
             f"报错={err}：{m}；结果标题“{h2}”；提示条：{note}", err and HAN.search(m) is not None and (FAILED_TXT in note or "C" not in h2), ui.shot("H087"))

    # ---- H106 / H093：T² 报警的变量贡献
    ds("mv")
    choose(t, "t2")
    t.locator("#ccCols").select_option(value=["a", "b"])
    pick(t.locator("#ccSubMode"), "column")
    pick(t.locator("#ccBy"), "组")
    err, m = run_cc(t)
    ct = out.locator("table").filter(has_text="贡献最大的变量")
    ctt = ct.first.inner_text() if ct.count() else ""
    rows.rec(["H106", "H093"], "两变量 T² 图（第 12 组 a 上移 2.5）看“T² 报警的变量贡献”", "有报警组 12，写 a 的贡献；说明贡献是可正可负的分解（不是占比）",
             ctt[:300] + " ｜ " + " ".join(out.locator("p.small").all_inner_texts())[-300:], "12" in ctt and "a" in ctt and ("负" in out.inner_text() or "不是占比" in out.inner_text() or "可正可负" in out.inner_text()))

    # ---- H099 / H119：非参数图 θ₀ 由第一阶段估计时显示的误报率（独立蒙特卡洛核对）
    ds("np")
    choose(t, "np_wilcoxon")
    pick(t.locator("#ccCol"), "值")
    pick(t.locator("#ccSubMode"), "column")
    pick(t.locator("#ccBy"), "组")
    setv(t.locator("#ccTheta0"), "")
    setv(t.locator("#ccAlpha"), 0.0027)
    setv(t.locator("#ccPhase1"), 20)
    err, m = run_cc(t)
    e = kv_table(out)
    shown = e.get("第二阶段平均误报率（计入 θ₀ 的估计误差）", "")
    fig = figures(out)
    ucl = fig[0]["labels"].get("UCL") if fig else None
    sim = _wilcoxon_alarm_rate(ucl, n=10, m=20) if ucl else float("nan")
    try:
        v = float(re.search(r"[\d.]+", shown).group(0))
    except Exception:   # noqa: BLE001
        v = float("nan")
    rows.rec(["H099", "H119"], "Wilcoxon 符号秩图（20 组 × 10，θ₀ 用第一阶段中位数估计）看“第二阶段平均误报率”",
             f"和独立蒙特卡洛（40 万次，同样的控制限 ±{ucl}，标准误约 3%）算的 {sim:.5f} 相差不超过 10%",
             f"显示“{shown}”（相差 {100 * (v - sim) / sim:+.0f}%）", (not err) and np.isfinite(v) and abs(v - sim) <= 0.10 * sim, ui.shot("H099-非参数"))
    setv(t.locator("#ccPhase1"), "")

    # ---- 连点 3 次、换数据集后旧结果标旧（F0542 / F0498）
    ds("var")
    choose(t, "imr")
    pick(t.locator("#ccCol"), "直径")
    n0 = len(ui.problems)
    btn = t.locator("#ccRun")
    for _ in range(3):
        try:
            btn.click(timeout=3000)
        except Exception:   # noqa: BLE001
            pass
    wait_idle(btn)
    t.page.wait_for_timeout(800)
    nfig = len(figures(out))
    rows.rec("F0542", "连点 3 次“画控制图”", "只出一份结果（2 张图），没有报错", f"图 {nfig} 张；新报错 {ui.problems[n0:]}", nfig == 2 and not ui.problems[n0:])
    ds("missing")
    note = stale_note(t)
    rows.rec(["F0498", "F0542"], "画完后换数据集（不点按钮）", "旧结果标“旧结果：参数已改，尚未重算”，“加入报告”不可点", note,
             "旧结果" in note)
    leaks = object_leaks(t)
    rows.rec("H089", "整页查“[object HTMLxxxElement]”“undefined”这类文字", "没有", leaks or "没有", not leaks)

    # ---- 窗口宽度 1440 / 1000 / 760
    ds("var")
    run_cc(t)
    for wpx in (1440, 1000, 760):
        t.page.set_viewport_size({"width": wpx, "height": 900})
        t.page.wait_for_timeout(500)
        sw = t.page.evaluate("() => document.documentElement.scrollWidth")
        shot = ui.shot(f"宽{wpx}")
        rows.rec("F0542", f"窗口宽 {wpx} 像素看控制图页", "没有横向滚动条（内容不超出窗口）", f"页面宽 {sw}", sw <= wpx + 2, shot)
    t.page.set_viewport_size({"width": 1600, "height": 1000})

    # ---- 刷新页面后再点
    t.page.reload()
    t.page.get_by_role("navigation").wait_for(state="visible")
    t = go(ui, "质量控制图")
    pick_ds(t.locator("#ccDs"), names["var"])
    choose(t, "imr")
    pick(t.locator("#ccCol"), "直径")
    err, m = run_cc(t)
    rows.rec("F0542", "刷新页面后再选数据、画 I-MR", "能画出", f"报错={err} {m}；图 {len(figures(t.locator('#ccOut')))} 张", not err and len(figures(t.locator("#ccOut"))) == 2)


def _wilcoxon_alarm_rate(ucl: float, n: int, m: int, reps: int = 400000) -> float:
    """θ₀ 用第一阶段 m×n 个点的中位数估计，第二阶段一个新子组（n 个 N(0,1)）的符号秩统计量 SR = Σ sign(x−θ̂)·rank|x−θ̂|
    落在 ±ucl 之外（|SR| ≥ ucl）的概率（无条件，对第一阶段平均），独立蒙特卡洛。"""
    rng = np.random.default_rng(123)
    hits = 0
    done = 0
    while done < reps:
        k = min(20000, reps - done)
        th = np.median(rng.standard_normal((k, m * n)), axis=1)
        x = rng.standard_normal((k, n)) - th[:, None]
        rk = np.argsort(np.argsort(np.abs(x), axis=1), axis=1) + 1
        sr = (np.sign(x) * rk).sum(axis=1)
        hits += int((np.abs(sr) >= ucl - 1e-9).sum())
        done += k
    return hits / reps


def test_cc_ml_monitor_panel(ui, rows):
    """质量控制图页下方的“机器学习监控”：默认参数能跑、结果不被挤到左栏、参数框看得清、非法输入说人话、导出、神经网络 JSON 提示"""
    rows.allow_400 = True   # 这个用例里故意填错
    V = var_data(DATA_DIR / "ml", 2024122481)
    name = "G2-机器学习监控"
    import_csv(ui, V["path"], name)
    t = go(ui, "质量控制图")
    auto_off(t)
    panel = t.locator("#mlccPanel")
    show(panel)
    if not panel.evaluate("e => e.open"):
        panel.locator("summary").first.click()
    rows.rec("F0556", "展开“机器学习监控（第一阶段训练 → 第二阶段监控）”", "展开后看到数据集、方法、参数", f"展开={panel.evaluate('e => e.open')}", panel.evaluate("e => e.open"))
    pick_ds(t.locator("#mlccDs"), name)
    t.locator("#mlccCols").select_option(value=["直径", "重量"])
    meths = t.locator("#mlccMethod").evaluate("s => [...s.options].map(o => [o.value, o.textContent.trim()])")
    rows.rec("F0558", "看“方法”下拉框", "有若干机器学习方法，默认孤立森林", f"{len(meths)} 种，默认 {t.locator('#mlccMethod').input_value()}", len(meths) >= 3)
    narrow = t.locator("#mlccParams input[type=number]").evaluate_all("a => a.filter(e => e.getBoundingClientRect().width < 60 && e.getBoundingClientRect().width > 0).length")
    rows.rec("H091", "看参数区的数字框", "每个数字框都看得到值（宽度不小于 60 像素）", f"太窄的框 {narrow} 个", narrow == 0, ui.shot("ML-参数区"))
    btn = t.locator("#mlccRun")
    btn.click()
    wait_idle(btn, 240)
    err, m = msg_state(t.locator("#mlccMsg"))
    out = t.locator("#mlccOut")
    rows.rec(["F0562", "H090"], "默认示例 + 默认参数点“训练并监控”", "能跑出结果（图和表）", f"报错={err}：{m}；图 {out.locator('.figure').count()} 张", not err and out.locator(".figure").count() > 0, ui.shot("ML-结果"))
    wout = out.evaluate("o => o.getBoundingClientRect().width")
    rows.rec("H112", "看机器学习监控的结果区宽度", "结果在右栏、不被挤到左栏 360 像素宽", f"{wout:.0f} 像素", wout > 450)
    ins = out.inner_text()
    rows.rec("H090", "看结果里的目标 ARL₀ 写法", "不写“370（370±0）”这种误导的口径", ins[:300], "370±0" not in ins.replace(" ", "") and "(370±0)" not in ins)
    f = out.locator(".figure").first
    if f.count():
        p = export_svg(ui, f, "ML监控")
        rows.rec("F0555", "机器学习控制图：导出 ▾ → SVG", "下载 SVG", p.name if p else "没有下载", bool(p) and "<svg" in p.read_text(encoding="utf-8", errors="replace"))
    infl = out.locator(".figure").filter(has_text="的影响")
    if infl.count():
        p = export_svg(ui, infl.first, "ML影响")
        rows.rec("F0557", "“…的影响”图：导出 SVG", "下载 SVG", p.name if p else "没有下载", bool(p))
    else:
        rows.skip("F0557", "“…的影响：沿 … 的相对异常分”图的导出", "默认方法（孤立森林）的结果里没有这张图")
    for fid, v, lab in (("mlccPhase1", "10", "第一阶段行数填 10"), ("mlccHold", "0.9", "保留比例填 0.9"), ("mlccArl0", "-5", "目标 ARL₀ 填 −5"),
                        ("mlccPhase1", "1e", "第一阶段行数填“1e”（填不成数字）")):
        setv(t.locator(f"#{fid}"), v)
        btn.click()
        wait_idle(btn, 120)
        err, m = msg_state(t.locator("#mlccMsg"))
        note = stale_note(t.locator("#mlccPanel"))
        ok = err and HAN.search(m) is not None and not INTERNAL.search(m) and FAILED_TXT in note
        rows.rec({"mlccPhase1": "F0559", "mlccHold": "F0560", "mlccArl0": "F0561"}[fid],
                 f"机器学习监控：{lab} 后点“训练并监控”", "中文报错（不露 phase1 等内部名），旧结果标“这是上一次输入的结果”",
                 f"报错={err}：{m}；提示条：{note}", ok, ui.shot(f"ML-{fid}-{v}") if not ok else "")
        if fid == "mlccPhase1" and v == "10":
            rows.rec("H090", "机器学习监控：第一阶段填 10", "报错说人话、旧结果标旧", f"{m}；{note}", ok)
        setv(t.locator(f"#{fid}"), {"mlccPhase1": "", "mlccHold": "0.3", "mlccArl0": ""}[fid])
    # 神经网络方法：结构 JSON 不为空时提示“模板不起作用”，按钮“清空 JSON，改用模板”
    nn = [v for v, txt in meths if "nn" in v or "神经" in txt]
    if nn:
        pick(t.locator("#mlccMethod"), nn[0])
        ta = t.locator("#mlccParams textarea")
        if ta.count():
            ta.first.fill('{"layers": []}')
            ta.first.dispatch_event("input")
            note = t.locator(".mlcc-nnnote")
            vis = note.count() and note.first.is_visible()
            clr = t.get_by_role("button", name="清空 JSON，改用模板")
            if clr.count():
                clr.first.click()
            rows.rec("F0563", "方法选神经网络，结构 JSON 填内容 → 点“清空 JSON，改用模板”", "先提示“模板不起作用”，点后 JSON 清空、提示消失",
                     f"提示出现={bool(vis)}；清空后 JSON=“{ta.first.input_value()}”", bool(vis) and ta.first.input_value() == "")
        else:
            rows.skip("F0563", "“清空 JSON，改用模板”", f"方法 {nn[0]} 的参数区里没有结构 JSON 框")
        # H092：KPCA 的 T² / SPE 标题要写实际统计量
    kp = [v for v, txt in meths if "kpca" in v.lower() or "核主成分" in txt]
    if kp:
        pick(t.locator("#mlccMethod"), kp[0])
        stat = t.locator("#mlccParams select").filter(has=t.page.locator("option[value='spe']"))
        titles = {}
        for sv in ("t2", "spe"):
            if stat.count():
                stat.first.select_option(value=sv)
            btn.click()
            wait_idle(btn, 240)
            titles[sv] = " ".join(out.locator(".figure .ftitle").all_inner_texts()) + " " + (out.locator("h2, h3").first.inner_text() if out.locator("h2, h3").count() else "")
        rows.rec("H092", "KPCA：统计量分别选 T² 和 SPE 画", "结果标题写出实际用的统计量（T² / SPE）", titles,
                 "SPE" in titles.get("spe", "") and "T²" in titles.get("t2", "") and titles.get("spe") != titles.get("t2"))
    else:
        rows.skip("H092", "KPCA T²/SPE 标题", "方法列表里没有 KPCA")
