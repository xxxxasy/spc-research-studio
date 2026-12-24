"""g3 组：案例应用 › 多元与测量（Hotelling T²、PCA、交叉 / 嵌套量具 R&R、属性一致性、线性与偏倚、类型 1、方差分析）。

关键数字用 g3_ref（numpy + 教科书公式）独立核对：
  T² 控制限（Montgomery 11.3：第二阶段 F 限、第一阶段 Beta 限）、监控段 T² 超限数；PCA 特征值和保留个数；
  量具 R&R 方差分量（AIAG MSA 第 4 版 ANOVA 法，交互 p > 0.25 并入）、ndc；Cg / Cgk（Bosch Booklet 10）；
  线性与偏倚的回归斜率、截距；两因子方差分析的 F；检验员自身一致率、Fleiss κ。
数据集名称故意不含“三变量”“量具”“收率”这类示例数据的名字，免得走示例数据的专用默认列（要测的是按列角色挑默认列，H252）。
"""
from __future__ import annotations

import math
import re

import numpy as np
import pytest
from playwright.sync_api import expect

import g3_data as D
import g3_ref as R
from conftest import OUT
from g3_ui import (Items, col, go, attr_leaks, close, dump_dom, export_figure, fig_by_title, figures, has_num, import_csv, is_err, kv_table,
                   msg_text, near_nums, no_raw_error, option_leaks, pick_ds, section, select_multi, selected, stale_state, table_by_head,
                   text_leaks, value, wait_btn)
from helpers import click, fill, nav, reveal, select_by_text, tab

DD = OUT / "g3_data"


@pytest.fixture
def items(ui, request):
    it = Items(ui, ui.name)
    yield it
    it.save()


def _page(ui, kind, ds):
    go(ui, "msa")
    t = tab(ui)
    k = t.locator("#msaKind")
    reveal(k)
    k.select_option(kind)
    k.dispatch_event("change")
    pick_ds(t.locator("#msaDs"), ds)
    t.locator("#msaDs").dispatch_event("change")
    return t


def _run(t, timeout=120):
    btn = t.locator("#msaRun")
    click(btn)
    wait_btn(btn, timeout)
    return t.locator("#msaMsg"), t.locator("#msaOut")


def _row(rows, pat):
    for r in rows or []:
        if r and re.search(pat, r[0]):
            return r
    return None


# ---------------------------------------------------------------------------- T² 与 PCA
def test_g3_msa_hotelling_pca(ui, items):
    """Hotelling T²（第二阶段 / 第一阶段）与 PCA 监控：控制限、超限数、贡献变量、主成分个数和独立计算一致；默认不选序号列"""
    d = D.mv(DD)
    name = "G3-多元过程"
    import_csv(ui, d["path"], name)
    X = d["X"]
    t = _page(ui, "hotelling", name)
    with section(ui, items, ["F0761", "F0762", "F0763", "H252"], "默认变量列"):
        sc = selected(t.locator("#msaCols"))
        items.check(set(sc) == {"x1", "x2", "x3"}, ["F0763", "H252"], "选一个第一列是“序号”的三变量数据集",
                    "变量列默认只选 x1、x2、x3（不选序号、状态）", str(sc))
        items.check(value(t.locator("#msaKind")) == "hotelling", "F0761", "分析类型选 Hotelling T²", "显示多元设置", "")
    with section(ui, items, ["F0764", "F0765", "F0767", "F0801", "F0802", "H249"], "T² 第二阶段"):
        t.locator("#msaPhase").select_option("phase2")
        t.locator("#msaPhase").dispatch_event("change")
        fill(t.locator("#msaRef"), "300")
        alpha = float(value(t.locator("#msaAlpha")) or 0.0027)
        msg, out = _run(t)
        ui.shot("T2-第二阶段", full_page=True)
        dump_dom(ui, out, "T2-第二阶段")
        kv = kv_table(out, "项目", "数值")
        ucl2 = R.t2_ucl_phase2(3, 300, alpha)
        got = kv.get("第二阶段 UCL（F 分布）", "")
        items.check(has_num(got, ucl2, 0.002), ["F0764", "F0765", "F0767", "F0801"], f"参考 300 行、α = {alpha}，点“开始分析”",
                    f"第二阶段 UCL = p(m+1)(m−1)/(m(m−p))·F = {ucl2:.4f}", got or str(kv)[:300])
        t2, _, _ = R.hotelling_phase2(X[:300], X[300:])
        n_new = int((t2 > ucl2).sum())
        first = int(np.argmax(t2 > ucl2)) + 301 if n_new else None
        g_new = kv.get("监控数据中的报警", "")
        items.check(has_num(g_new, n_new, 0, 0.5), ["F0801", "H249"], "看监控段的报警数",
                    f"监控段 T² > UCL 的点数 = {n_new}（自己算）", g_new)
        g_first = kv.get("监控数据中第一次报警（行）", "")
        items.check(first is not None and has_num(g_first, first, 0, 0.5), ["F0801", "H249"], "看监控段第一次报警的行",
                    f"第 {first} 行（自己算）", g_first)
        txt = out.inner_text()
        # H249：解读里的报警次数和表里一致，“第一次在 …”带单位“行”
        cnts = [int(a or b) for a, b in re.findall(r"(\d+) 次报警|报警 (\d+) 次", txt)]
        tot = numbers_first(kv.get("报警点数", ""))
        items.check(all(c in (n_new, tot, numbers_first(kv.get("参考数据中的报警", ""))) for c in cnts), "H249", "对照解读里的报警次数和表格",
                    "前后一致", f"解读里的次数 {cnts}；表里监控段 {g_new}、全部 {kv.get('报警点数')}")
        m_first = re.search(r"第一次[^，。；]*?(\d{3})(\S?)", txt)
        items.check(not m_first or m_first.group(2) in ("行",) or "行" in txt[m_first.start():m_first.end() + 2], "H249",
                    "看“第一次报警”的写法", "写成“第 N 行”这样带单位", m_first.group(0) if m_first else "（解读里没写第一次报警）")
        top = table_by_head(out, "第一贡献变量") or []
        lead = [r[2] for r in top[1:]]
        share_x2 = sum(1 for v in lead if v == "x2") / max(1, len(lead))
        items.check(len(lead) > 0 and share_x2 >= 0.6, ["F0803"], "看报警点表的“第一贡献变量”（参考段第 150–170 行和第 401 行以后都只有 x2 偏移）",
                    "多数是 x2", f"x2 占 {share_x2:.0%}：{lead[:12]}")
        ex = export_figure(ui, fig_by_title(out, "Hotelling T² 控制图"))
        items.check(not any(ex.values()), "F0802", "“Hotelling T² 控制图”导出 SVG / PNG / PDF", "三个文件都对", str(ex))
        ex = export_figure(ui, fig_by_title(out, "各变量在报警点中的平均贡献份额"), fmts=("svg",))
        items.check(not any(ex.values()), "F0803", "“平均贡献份额”图导出 SVG", "下载到 SVG", str(ex))
    with section(ui, items, ["F0764", "F0766", "F0769", "H246"], "T² 第一阶段"):
        t.locator("#msaPhase").select_option("phase1")
        t.locator("#msaPhase").dispatch_event("change")
        items.check(t.locator("#msaIter").is_visible() and not t.locator("#msaRef").is_visible(), ["F0764", "F0766"],
                    "阶段改成第一阶段", "显示“剔除报警点后重算的轮数”，隐藏参考行数", "")
        msg, out = _run(t)
        kv = kv_table(out, "项目", "数值")
        ucl1 = R.t2_ucl_phase1(3, 500, alpha)
        got = kv.get("第一阶段 UCL（Beta 分布）", "")
        items.check(has_num(got, ucl1, 0.002), "F0764", "第一阶段，用全部 500 行", f"第一阶段 UCL = (m−1)²/m·Beta = {ucl1:.4f}", got)
        n_fl = int((numbers_first(kv.get("报警点数", "")) or 0))
        expect_n = 500 * alpha
        ins = out.locator(".insight").first.inner_text() if out.locator(".insight").count() else out.inner_text()[:600]
        says_ok = re.search(r"可视为受控|处于受控|基本受控", ins)
        items.check(not (n_fl > 2 * expect_n and says_ok), "H246", "第一阶段：数据后 100 行有偏移（超限点远多于预计）",
                    "不写“可视为受控”", f"超限 {n_fl} 个，预计约 {expect_n:.1f} 个；解读：{ins[:200]}")
        reveal(t.locator("#msaIter"))
        fill(t.locator("#msaIter"), "2")
        t.locator("#msaCov").select_option("successive")
        msg, out = _run(t)
        txt = out.inner_text()
        items.check(not is_err(msg) and "迭代剔除的点数" in txt, ["F0766", "F0769"], "剔除轮数 2、协方差选“相邻差分法”",
                    "出结果，表里写迭代剔除的点数", msg_text(msg)[:120] or txt[:200])
        t.locator("#msaCov").select_option("classic")
        fill(t.locator("#msaIter"), "0")
    with section(ui, items, ["F0761", "F0770", "F0771", "F0804", "F0805", "F0806", "H242", "H243", "H245"], "PCA"):
        k = t.locator("#msaKind")
        k.select_option("pca")
        k.dispatch_event("change")
        t.locator("#msaPhase").select_option("phase2")
        t.locator("#msaPhase").dispatch_event("change")
        fill(t.locator("#msaRef"), "300")
        msg, out = _run(t)
        ui.shot("PCA", full_page=True)
        dump_dom(ui, out, "PCA")
        ev = table_by_head(out, "主成分", "特征值", "累计比例") or []
        shown = [numbers_first(r[1]) for r in ev[1:]]
        ref = X[:300]
        e_corr = np.sort(np.linalg.eigvalsh(np.corrcoef(ref, rowvar=False)))[::-1]
        e_cov = np.sort(np.linalg.eigvalsh(np.cov(ref, rowvar=False)))[::-1]
        ok_corr = len(shown) == 3 and all(close(a, b, 0.01, 1e-3) for a, b in zip(shown, e_corr))
        ok_cov = len(shown) == 3 and all(close(a, b, 0.01, 1e-3) for a, b in zip(shown, e_cov))
        items.check(ok_corr or ok_cov, "F0770", "PCA，参考 300 行，看主成分表的特征值",
                    "和参考段相关矩阵（或协方差矩阵）的特征值一致", f"显示 {shown}；相关矩阵 {np.round(e_corr, 4).tolist()}；协方差 {np.round(e_cov, 4).tolist()}")
        e = e_corr if ok_corr or not ok_cov else e_cov
        cum = np.cumsum(e) / e.sum()
        k_exp = min(int(np.argmax(cum >= 0.85 - 1e-12)) + 1, 2)
        m = re.search(r"保留 (\d+) 个主成分", out.inner_text())
        items.check(m is not None and int(m.group(1)) == k_exp, "F0771", "累计方差目标 0.85（默认），主成分数 auto",
                    f"保留 {k_exp} 个（累计 {cum[k_exp - 1]:.2%}，最多 p−1 = 2）", m.group(0) if m else out.inner_text()[:150])
        for ttl, fid in (("主成分 T² 图", "F0804"), ("SPE（平方预测误差）图", "F0805"), ("碎石图", "F0806")):
            ex = export_figure(ui, fig_by_title(out, ttl), fmts=("svg",))
            items.check(not ex["svg"], fid, f"“{ttl}”导出 SVG", "下载到 SVG", str(ex))
        seg = table_by_head(out, "范围", "行数", "任一图超限") or []
        items.check(len(seg) >= 3, "H243", "看超限次数表", "参考段、监控段各一行，写清“任一图”联合口径", str(seg)[:300])
        # H242：目标定得比能达到的还高（p−1 个主成分也到不了）时要说明未达成
        fill(t.locator("#msaVar"), "0.99")
        msg, out = _run(t)
        txt = out.inner_text()
        achieved = cum[1]
        items.check(achieved >= 0.99 or "未达到目标" in txt, "H242", "累计方差目标改成 0.99（2 个主成分只到 "
                    f"{achieved:.2%}）", "写明未达到目标", re.findall(r"[^。]*实际累计[^。]*。", txt)[:1] or txt[:200])
        fill(t.locator("#msaVar"), "0.85")
        fill(t.locator("#msaNc"), "1")
        msg, out = _run(t)
        items.check(re.search(r"保留 1 个主成分", out.inner_text()) is not None, "F0770", "保留主成分数填 1", "保留 1 个主成分",
                    out.inner_text()[:120])
        fill(t.locator("#msaNc"), "5")
        msg, out2 = _run(t)
        mt = msg_text(msg)
        items.check(is_err(msg) and no_raw_error(mt) is None or re.search(r"保留 2 个主成分", out2.inner_text()), "F0770",
                    "保留主成分数填 5（只有 3 个变量）", "拦下并用中文说明，或自动改成最多 2 个并写明", mt[:160] or out2.inner_text()[:160])
        fill(t.locator("#msaNc"), "auto")
    with section(ui, items, ["F0763", "F0768", "H252"], "异常输入：一列、同一列两用、常数列"):
        k = t.locator("#msaKind")
        k.select_option("hotelling")
        k.dispatch_event("change")
        select_multi(t.locator("#msaCols"), ["x1"])
        t.locator("#msaCols").dispatch_event("change")
        msg, _ = _run(t)
        mt = msg_text(msg)
        items.check(is_err(msg) and "2" in mt and no_raw_error(mt) is None, "F0763", "变量列只选 x1 点“开始分析”",
                    "中文提示至少选 2 列", mt[:160])
        select_multi(t.locator("#msaCols"), ["x1", "x2", "x3"])
        t.locator("#msaCols").dispatch_event("change")
        select_by_text(t.locator("#msaLabel"), col("x2"))
        msg, _ = _run(t)
        mt = msg_text(msg)
        items.check(is_err(msg) and no_raw_error(mt) is None, "F0768", "行标签列也选 x2（同时是变量列）", "拦下：同一列不能两用", mt[:160])
        select_by_text(t.locator("#msaLabel"), col("序号"))
        msg, out = _run(t)
        items.check(not is_err(msg), "F0768", "行标签列选“序号”", "出结果，报警点表的“行”写序号", msg_text(msg)[:120])
    with section(ui, items, ["F0762", "F0763"], "常数列"):
        p = D.constant(DD)
        import_csv(ui, p, "G3-常数缺失")
        t = _page(ui, "hotelling", "G3-常数缺失")
        select_multi(t.locator("#msaCols"), ["x", "y"])
        t.locator("#msaCols").dispatch_event("change")
        t.locator("#msaPhase").select_option("phase1")
        t.locator("#msaPhase").dispatch_event("change")
        msg, out = _run(t)
        mt = msg_text(msg)
        items.check(is_err(msg) and no_raw_error(mt) is None, ["F0762", "F0763"], "x 全是 5、y 有缺失，做 T²",
                    "用中文说明常数列没法算（协方差奇异），不露英文异常", mt[:200] or out.inner_text()[:200])
        ui.shot("常数列")


def numbers_first(text):
    from g3_ui import first_num
    return first_num(text or "")


# ---------------------------------------------------------------------------- 量具 R&R
def test_g3_msa_gage(ui, items):
    """交叉 / 嵌套量具 R&R：默认列按角色、方差分量和 ndc 与 AIAG ANOVA 法独立计算一致、公差 0 拦截并标旧、嵌套用交叉数据要提醒"""
    d = D.gage(DD)
    name = "G3-RR研究"
    import_csv(ui, d["path"], name)
    t = _page(ui, "gauge", name)
    ref = R.gage_anova(d["y"])
    with section(ui, items, ["F0772", "F0773", "F0774", "H252"], "默认列"):
        got = (value(t.locator("#msaGy")), value(t.locator("#msaGpart")), value(t.locator("#msaGop")))
        items.check(got == ("测量值", "零件", "操作员"), ["F0772", "F0773", "F0774", "H252"], "选“零件、操作员、测量值”三列的数据集",
                    "测量值列 = 测量值、零件列 = 零件、操作员列 = 操作员，三框互不相同", str(got))
    with section(ui, items, ["F0775", "F0777", "F0778", "F0801", "F0807", "F0808", "F0809", "F0810", "F0811", "F0812", "H247"], "交叉 R&R"):
        select_by_text(t.locator("#msaGy"), col("测量值"))
        select_by_text(t.locator("#msaGpart"), col("零件"))
        select_by_text(t.locator("#msaGop"), col("操作员"))
        fill(t.locator("#msaGtol"), "6")
        msg, out = _run(t)
        ui.shot("RR-交叉", full_page=True)
        dump_dom(ui, out, "RR-交叉")
        comp = table_by_head(out, "来源", "方差分量", "%贡献") or []
        grr = _row(comp, r"R&R")
        rep = _row(comp, r"重复性")
        part = _row(comp, r"零件")
        ok = grr is not None and close(numbers_first(grr[1]), ref["grr"], 0.01, 1e-5) and close(numbers_first(grr[2]), ref["pct_contrib_grr"], 0.01, 0.05)
        items.check(ok, ["F0801", "F0807"], "10 零件 × 3 人 × 3 次，公差 6，点“开始分析”",
                    f"量具 R&R 方差分量 {ref['grr']:.5f}、%贡献 {ref['pct_contrib_grr']:.2f}%（AIAG ANOVA 法自己算，交互 p = {ref['p_int']:.3f}）",
                    str(grr))
        items.check(rep is not None and close(numbers_first(rep[1]), ref["repeat"], 0.01, 1e-5), "F0801", "看重复性方差分量",
                    f"{ref['repeat']:.5f}", str(rep))
        items.check(part is not None and close(numbers_first(part[1]), ref["part"], 0.01, 1e-5), "F0801", "看零件间方差分量",
                    f"{ref['part']:.5f}", str(part))
        pct_tol = 100 * 6 * math.sqrt(ref["grr"]) / 6
        items.check(grr is not None and close(numbers_first(grr[6]), pct_tol, 0.01, 0.05), "F0775", "看量具 R&R 的 %公差",
                    f"6·σ_RR / 公差 = {pct_tol:.2f}%", str(grr))
        m = re.search(r"ndc = (\d+)", out.inner_text())
        items.check(m is not None and int(m.group(1)) == ref["ndc"], "F0801", "看可区分类别数", f"ndc = ⌊√2·σ_零件/σ_RR⌋ = {ref['ndc']}",
                    m.group(0) if m else "没找到 ndc")
        kept = "含交互作用）" in out.inner_text()
        items.check(kept == (ref["p_int"] <= 0.25), ["F0778", "F0808"], "交互作用并入阈值 0.25",
                    f"交互 p = {ref['p_int']:.3f}，{'保留' if ref['p_int'] <= 0.25 else '并入重复性'}", "保留" if kept else "并入")
        if not kept:
            det = out.locator("summary", has_text="含交互作用的完整方差分析表")
            click(det.first)
            items.check(det.first.locator("xpath=..").locator("table").first.is_visible(), "F0808", "点开“含交互作用的完整方差分析表”",
                        "展开后是完整方差分析表", "")
        for ttl, fid in (("变异分量", "F0807"), ("极差（R）图", "F0809"), ("均值（X̄）图", "F0810"),
                         ("各零件的测量值", "F0811"), ("操作员 × 零件交互作用图", "F0812")):
            ex = export_figure(ui, fig_by_title(out, ttl), fmts=("svg",))
            items.check(not ex["svg"], fid, f"“{ttl}”导出 SVG", "下载到 SVG", str(ex))
        # H247：结论只看 %公差判“可以接受”时，%研究变异 / ndc 勉强的那几项不该也打 ✓
        ins = out.locator(".insight").first.inner_text() if out.locator(".insight").count() else ""
        pct_sv = ref["pct_sv_grr"]
        bad_mark = pct_sv > 10 and re.search(r"%研究变异[^\n]*✓", ins)
        items.check(not bad_mark, "H247", "看 R&R 结论", f"%研究变异 {pct_sv:.1f}%（>10% 属勉强）不打 ✓", ins[:300])
        # 研究变异倍数 k = 5.15
        fill(t.locator("#msaGk"), "5.15")
        msg, out = _run(t)
        comp = table_by_head(out, "来源", "方差分量", "%贡献") or []
        grr = _row(comp, r"R&R")
        items.check(grr is not None and close(numbers_first(grr[4]), 5.15 * math.sqrt(ref["grr"]), 0.01, 1e-4), "F0777",
                    "研究变异倍数改成 5.15", f"量具 R&R 的研究变异 = 5.15·σ = {5.15 * math.sqrt(ref['grr']):.4f}", str(grr))
        fill(t.locator("#msaGk"), "6")
        fill(t.locator("#msaGsd"), "1.2")
        msg, out = _run(t)
        items.check(not is_err(msg), "F0776", "历史过程标准差填 1.2", "出结果（按历史标准差算 %过程）", msg_text(msg)[:120])
        fill(t.locator("#msaGsd"), "")
    with section(ui, items, ["F0775", "H244"], "公差 0"):
        fill(t.locator("#msaGtol"), "0")
        msg, out = _run(t)
        st = stale_state(ui, out)
        mt = msg_text(msg)
        items.check(is_err(msg) and no_raw_error(mt) is None, ["F0775", "H244"], "公差改成 0 点“开始分析”", "拦下并用中文说明", mt[:160])
        items.check(st["note"] or st["dim"], "H244", "公差 0 被拒后看右侧旧结果", "旧的 %公差结论标成旧结果（变灰 / 写“这是上一次输入的结果”）", str(st))
        fill(t.locator("#msaGtol"), "6")
    with section(ui, items, ["F0774", "H252"], "同一列两用"):
        select_by_text(t.locator("#msaGop"), col("零件"))
        msg, _ = _run(t)
        mt = msg_text(msg)
        items.check(is_err(msg) and no_raw_error(mt) is None, ["F0774", "H252"], "操作员列也选“零件”", "拦下：零件列和操作员列不能是同一列", mt[:160])
        select_by_text(t.locator("#msaGop"), col("操作员"))
    with section(ui, items, ["F0761", "H248", "H254"], "嵌套 R&R 用交叉数据"):
        k = t.locator("#msaKind")
        k.select_option("gage_nested")
        k.dispatch_event("change")
        items.check("嵌套" in t.locator("#msaGnote").inner_text(), "F0761", "分析类型选嵌套型 R&R", "说明换成嵌套设计的要求",
                    t.locator("#msaGnote").inner_text())
        msg, out = _run(t)
        txt = (msg_text(msg) + " " + out.inner_text())
        items.check(re.search(r"交叉", txt) is not None, "H248", "嵌套型 R&R 用交叉设计的数据（每人都测了全部 10 个零件）",
                    "提醒这像交叉设计、应改用交叉型", txt[:300])
        # H254：真正的嵌套数据（每人测自己的 5 个零件）不该出现“像交叉设计”的提醒
        rng = np.random.default_rng(5)
        rows = []
        for j, op in enumerate("甲乙丙"):
            for i in range(5):
                base = rng.normal(0, 1)
                for _ in range(2):
                    rows.append([f"{op}{i + 1}", op, f"{20 + base + rng.normal(0, 0.2):.4f}"])
        pth = D._write(DD / "g3_嵌套.csv", ["零件", "操作员", "测量值"], rows)
        import_csv(ui, pth, "G3-嵌套RR")
        t = _page(ui, "gage_nested", "G3-嵌套RR")
        msg, out = _run(t)
        txt = msg_text(msg) + " " + out.inner_text()
        items.check(not is_err(msg) and "像交叉" not in txt and "看起来是交叉" not in txt, "H254", "真正的嵌套数据（零件编号 甲1…丙5，每人 5 个，各测 2 次）",
                    "出结果，不提示“像交叉设计”", txt[:300])
        ui.shot("嵌套RR", full_page=True)


# ---------------------------------------------------------------------------- 属性一致性、线性、类型 1、方差分析
def test_g3_msa_attr_linearity_type1_glm(ui, items):
    """属性一致性（一致率、κ、样品太少的提醒）、线性与偏倚、类型 1（Cg / Cgk）、两因子方差分析：数字和独立计算一致"""
    with section(ui, items, ["F0779", "F0780", "F0781", "F0782", "F0783", "F0784", "H251", "H252"], "属性一致性"):
        d = D.attribute(DD)
        import_csv(ui, d["path"], "G3-检验一致")
        t = _page(ui, "attribute", "G3-检验一致")
        got = (value(t.locator("#msaTy")), value(t.locator("#msaTs")), value(t.locator("#msaTa")))
        items.check(got == ("评级", "样品", "检验员"), ["F0779", "F0780", "F0781", "H252"], "选“样品、检验员、评级、标准”的数据集",
                    "评级 / 样品 / 检验员三框默认各是对应列、互不相同", str(got))
        select_by_text(t.locator("#msaTy"), col("评级"))
        select_by_text(t.locator("#msaTs"), col("样品"))
        select_by_text(t.locator("#msaTa"), col("检验员"))
        select_by_text(t.locator("#msaTstd"), col("标准"))
        msg, out = _run(t)
        ui.shot("属性一致性", full_page=True)
        dump_dom(ui, out, "属性一致性")
        txt = out.inner_text()
        Rr = d["R"]
        within = [100 * sum(Rr[(s, a, 0)] == Rr[(s, a, 1)] for s in range(12)) / 12 for a in range(3)]
        items.check(all(has_num(txt, w, 0, 0.051) for w in within), ["F0779", "F0780", "F0781", "F0784"],
                    "看各检验员自身的一致率", f"张 / 李 / 王 = {[round(w, 1) for w in within]}%（自己数）", txt[:300])
        tab_ = np.zeros((12, 2))
        for (s, a, k), v in Rr.items():
            tab_[s, 0 if v == "合格" else 1] += 1
        kap = R.fleiss_kappa(tab_)
        items.check(has_num(txt, kap, 0, 0.0051), "F0782", "看检验员之间的 Fleiss κ（全部 6 次评级）", f"κ = {kap:.3f}（自己算）",
                    str(near_nums(txt, kap)))
        items.check(re.search(r"样品[^。]*(少|不足|太少|偏少)|(少|不足)[^。]*样品", txt) is not None, "H251", "只有 12 个样品时看结论",
                    "提醒样品太少、一致率区间很宽，不轻易评“很好”", (out.locator(".insight").first.inner_text() if out.locator(".insight").count() else txt)[:300])
        t.locator("#msaTord").select_option("1")
        msg, out = _run(t)
        mt = msg_text(msg)
        items.check(is_err(msg) and "数字" in mt and no_raw_error(mt) is None, "F0783", "评级是文字（合格 / 不合格）时，评级类型选“有序”",
                    "拦下并说明有序分析要数字评级", mt[:120] or out.inner_text()[:150])
        # 数字评级（1–3 分）再选有序：应给 Kendall 系数
        rng = np.random.default_rng(12)
        rows = []
        for s_ in range(10):
            truth = 1 + s_ % 3
            for who in ("张", "李", "王"):
                for _ in range(2):
                    v = truth if rng.random() > 0.15 else max(1, min(3, truth + (1 if rng.random() > 0.5 else -1)))
                    rows.append([f"P{s_ + 1:02d}", who, v])
        pth = D._write(DD / "g3_等级评定.csv", ["样品", "检验员", "评级"], rows)
        import_csv(ui, pth, "G3-等级评定")
        t = _page(ui, "attribute", "G3-等级评定")
        select_by_text(t.locator("#msaTy"), col("评级"))
        select_by_text(t.locator("#msaTs"), col("样品"))
        select_by_text(t.locator("#msaTa"), col("检验员"))
        t.locator("#msaTord").select_option("1")
        msg, out = _run(t)
        items.check(not is_err(msg) and "Kendall" in out.inner_text(), "F0783", "数字评级（1–3 分）的数据，评级类型选“有序”", "另给 Kendall 系数",
                    msg_text(msg)[:120] or out.inner_text()[:150])
        t.locator("#msaTord").select_option("0")
        fill(t.locator("#msaTconf"), "1.5")
        msg, _ = _run(t)
        mt = msg_text(msg)
        items.check(is_err(msg) and no_raw_error(mt) is None, "F0784", "一致率置信水平填 1.5", "拦下并用中文说明范围", mt[:160])
        fill(t.locator("#msaTconf"), "0.95")
    with section(ui, items, ["F0785", "F0786", "F0787", "F0788", "H252"], "线性与偏倚"):
        d = D.linearity(DD)
        import_csv(ui, d["path"], "G3-线性研究")
        t = _page(ui, "linearity", "G3-线性研究")
        got = (value(t.locator("#msaLy")), value(t.locator("#msaLref")))
        items.check(got == ("测量值", "参考值"), ["F0785", "F0786", "H252"], "选“零件、参考值、测量值”的数据集",
                    "测量值列 = 测量值、参考值列 = 参考值（不同列）", str(got))
        select_by_text(t.locator("#msaLy"), col("测量值"))
        select_by_text(t.locator("#msaLref"), col("参考值"))
        select_by_text(t.locator("#msaLpart"), col("零件"))
        fill(t.locator("#msaLpv"), "6")
        msg, out = _run(t)
        ui.shot("线性偏倚", full_page=True)
        dump_dom(ui, out, "线性偏倚")
        txt = out.inner_text()
        lf = R.linearity_fit(d["ref"], d["y"])
        items.check(has_num(txt, lf["slope"], 0.01, 2e-4) and has_num(txt, lf["intercept"], 0.01, 2e-4), ["F0785", "F0786", "F0787"],
                    "看偏倚对参考值的回归", f"斜率 {lf['slope']:.5f}、截距 {lf['intercept']:.5f}（numpy 回归）",
                    f"离斜率最近的数 {near_nums(txt, lf['slope'])}；离截距最近 {near_nums(txt, lf['intercept'])}")
        items.check(has_num(txt, lf["avg_bias"], 0.01, 2e-4), "F0785", "看平均偏倚", f"{lf['avg_bias']:.5f}", str(near_nums(txt, lf["avg_bias"])))
        items.check(has_num(txt, 100 * abs(lf["slope"]), 0.01, 0.01), "F0788", "过程变异填 6，看 %线性",
                    f"|斜率|×100 = {100 * abs(lf['slope']):.3f}%（|斜率|·过程变异 / 过程变异）", str(near_nums(txt, 100 * abs(lf["slope"]))))
        select_by_text(t.locator("#msaLref"), col("测量值"))
        msg, _ = _run(t)
        mt = msg_text(msg)
        items.check(is_err(msg) and no_raw_error(mt) is None, ["F0786", "H252"], "参考值列也选“测量值”", "拦下：两列不能相同", mt[:160])
    with section(ui, items, ["F0789", "F0790", "F0791", "F0792", "F0793", "F0794", "F0795", "F0796"], "类型 1 量具研究"):
        d = D.type1(DD)
        import_csv(ui, d["path"], "G3-标准件")
        t = _page(ui, "type1", "G3-标准件")
        items.check(value(t.locator("#msaOy")) == "测量值", "F0789", "选“次序、测量值”的数据集", "测量值列默认是“测量值”（不是次序）",
                    value(t.locator("#msaOy")))
        select_by_text(t.locator("#msaOy"), col("测量值"))
        fill(t.locator("#msaOref"), "10")
        fill(t.locator("#msaOtol"), "0.1")
        msg, out = _run(t)
        ui.shot("类型1", full_page=True)
        dump_dom(ui, out, "类型1")
        txt = out.inner_text()
        c = R.type1_cg(d["y"], 10.0, 0.1)
        items.check(has_num(txt, c["Cg"], 0.005) and has_num(txt, c["Cgk"], 0.005), ["F0789", "F0790", "F0791", "F0795", "F0796"],
                    "参考值 10、公差 0.1、K = 20%、L = 6", f"Cg = {c['Cg']:.3f}、Cgk = {c['Cgk']:.3f}（Bosch 公式自己算）",
                    f"离 Cg 最近 {near_nums(txt, c['Cg'])}；离 Cgk 最近 {near_nums(txt, c['Cgk'])}")
        t.locator("#msaOw").select_option("4")
        msg, out = _run(t)
        c4 = R.type1_cg(d["y"], 10.0, 0.1, L=4)
        items.check(has_num(out.inner_text(), c4["Cg"], 0.005), "F0796", "研究变异倍数 L 选 4", f"Cg = {c4['Cg']:.3f}",
                    str(near_nums(out.inner_text(), c4["Cg"])))
        t.locator("#msaOw").select_option("6")
        fill(t.locator("#msaOtol"), "")
        fill(t.locator("#msaOlsl"), "9.95")
        fill(t.locator("#msaOusl"), "10.05")
        msg, out = _run(t)
        items.check(has_num(out.inner_text(), c["Cg"], 0.005), ["F0792", "F0793"], "公差空着、改填规格下限 9.95 和上限 10.05",
                    f"按公差 0.1 算，Cg 同上 {c['Cg']:.3f}", msg_text(msg)[:100] or str(near_nums(out.inner_text(), c["Cg"])))
        fill(t.locator("#msaOres"), "0.001")
        fill(t.locator("#msaOk"), "15")
        msg, out = _run(t)
        c15 = R.type1_cg(d["y"], 10.0, 0.1, K=15)
        items.check(has_num(out.inner_text(), c15["Cg"], 0.005), ["F0794", "F0795"], "分辨率 0.001、K 改成 15%", f"Cg = {c15['Cg']:.3f}",
                    str(near_nums(out.inner_text(), c15["Cg"])))
        fill(t.locator("#msaOusl"), "9.9")
        msg, _ = _run(t)
        mt = msg_text(msg)
        items.check(is_err(msg) and no_raw_error(mt) is None, ["F0792", "F0793"], "规格上限 9.9 比下限 9.95 还小", "拦下并用中文说明", mt[:160])
    with section(ui, items, ["F0797", "F0798", "F0799", "F0800", "F0813", "F0814", "F0815", "H250"], "方差分析"):
        d = D.glm(DD)
        import_csv(ui, d["path"], "G3-两因子试验")
        t = _page(ui, "glm", "G3-两因子试验")
        items.check(value(t.locator("#msaAy")) == "收率", "F0797", "选“温度、催化剂、收率”的数据集", "响应列默认是“收率”", value(t.locator("#msaAy")))
        select_by_text(t.locator("#msaAy"), col("收率"))
        select_multi(t.locator("#msaAf"), ["温度", "催化剂"])
        t.locator("#msaAint").select_option("two")
        msg, out = _run(t)
        ui.shot("方差分析", full_page=True)
        dump_dom(ui, out, "方差分析")
        ref = R.glm_two_way(d["Y"])
        an = table_by_head(out, "来源", "自由度", "F") or []
        rA, rB = _row(an, r"^温度$"), _row(an, r"^催化剂$")
        rAB = _row(an, r"温度.*催化剂|催化剂.*温度")
        fcol = an[0].index("F") if an else 4
        ok = all(r is not None and close(numbers_first(r[fcol]), ref[k]["F"], 0.005, 1e-3) for r, k in ((rA, "A"), (rB, "B"), (rAB, "AB")))
        items.check(ok, ["F0797", "F0798", "F0799"], "温度 × 催化剂 两两交互，看方差分析表的 F",
                    f"温度 F = {ref['A']['F']:.3f}、催化剂 F = {ref['B']['F']:.3f}、交互 F = {ref['AB']['F']:.3f}（平衡设计自己算）",
                    f"{rA}；{rB}；{rAB}")
        txt = out.inner_text()
        items.check(re.search(r"24|观测|行数|样本量", txt) is not None, "H250", "看结果里有没有写用了多少数据", "写明用了 24 行", txt[:200])
        for ttl, fid in (("主效应图", "F0813"), ("标准化残差与拟合值", "F0815")):
            ex = export_figure(ui, fig_by_title(out, ttl), fmts=("svg",))
            items.check(not ex["svg"], fid, f"“{ttl}”导出 SVG", "下载到 SVG", str(ex))
        tk = out.locator("summary", has_text="Tukey")
        if tk.count():
            det = tk.first.locator("xpath=ancestor::details[1]")
            if not det.evaluate("d => d.open"):
                click(tk.first)
            ui.page.wait_for_timeout(300)
            vis = det.locator("table").evaluate_all("ts => ts.filter(t => t.offsetParent !== null).length")
            items.check(det.evaluate("d => d.open") and vis > 0, "F0814", "点开“温度的 Tukey 两两比较”", "展开后有比较表",
                        f"折叠区 {'开' if det.evaluate('d => d.open') else '关'}，看得见的表 {vis} 张")
        else:
            items.bad("F0814", "找 Tukey 两两比较折叠区", "有", "没有")
        t.locator("#msaAint").select_option("none")
        msg, out = _run(t)
        an = table_by_head(out, "来源", "自由度", "F") or []
        items.check(not any(re.search("×|\\*|:", r[0]) for r in an[1:]), "F0799", "交互作用选“不含交互”", "方差分析表没有交互项", str([r[0] for r in an]))
        fill(t.locator("#msaAalpha"), "0.5")
        msg, _ = _run(t)
        mt = msg_text(msg)
        items.check(is_err(msg) and no_raw_error(mt) is None, "F0800", "显著性水平填 0.5（超过 0.2）", "拦下并用中文说明范围", mt[:160])
        fill(t.locator("#msaAalpha"), "0.05")
        select_multi(t.locator("#msaAf"), ["收率"])
        msg, _ = _run(t)
        mt = msg_text(msg)
        items.check(is_err(msg) and no_raw_error(mt) is None, ["F0798", "H250"], "因子列也选“收率”（同时是响应列）", "拦下：响应列不能当因子", mt[:160])


@pytest.mark.parametrize("lang", ["en"], indirect=True)
def test_g3_msa_english(ui, items, lang):
    """英文界面：多元与测量页（T² 和量具 R&R 结果）没有残留中文"""
    d = D.gage(DD)
    import_csv(ui, d["path"], "G3-RR-en")
    go(ui, "msa")
    t = tab(ui)
    k = t.locator("#msaKind")
    k.select_option("gauge")
    k.dispatch_event("change")
    pick_ds(t.locator("#msaDs"), "G3-RR-en")
    t.locator("#msaDs").dispatch_event("change")
    msg, out = _run(t)
    ui.shot("英文-RR", full_page=True)
    allow = ("G3", "测量值", "零件", "操作员", "甲", "乙", "丙")
    tl = text_leaks(t, allow)
    items.check(not tl, "F0801", "英文界面做交叉 R&R，看整页文字", "没有中文（数据里的中文列名、操作员名除外）", str(tl[:12]))
    al = attr_leaks(t, allow)
    items.check(not al, "F0801", "英文界面看 aria-label / title / placeholder", "没有中文", str(al[:12]))
    ol = [o for o in option_leaks(t) if not any(a in o for a in allow)]
    items.check(not ol, "F0761", "英文界面看下拉选项", "没有中文", str(ol[:12]))
