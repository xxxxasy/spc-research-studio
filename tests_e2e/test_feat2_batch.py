"""feat2-batch：多个试验一起评价——参考数据取其余各试验“第一阶段之后、第一个故障之前”的正常数据（样本外，论文的主方案）
或其余各试验的第一阶段（样本内）；合计表的平均排名；两两配对检验（Wilcoxon 符号秩）；CSV。

构造数据：5 个“试验”，各 500 行，第一阶段 100 行 N(0,1)；第 101–300 行仍正常，但尺度是 1 + 0.25k（第 k 个试验）；
第 301–350 行是故障（均值 +1.5 + 0.5k）；之后回到 N(0,1)。
- 样本外：每个试验的参考数据 = 其余 4 个试验的第 101–300 行（共 800 行），按各自前 100 行的均值、标准差标准化，
  尺度比 1 大，所以 Shewhart 的 h 比“其余试验的第一阶段”（共 400 行、尺度都是 1）明显大。
- 平均排名、本试验的排名、配对检验的 p 都用页面“每个试验的结果”里显示的延迟自己算：名次按“比它小的个数 + 同值的一半 + 1”，
  漏检排在最后；p 用 2ⁿ 种符号组合逐一枚举（双侧，去掉 0，同值取平均名次），不调软件的函数。
"""
from __future__ import annotations

import csv
import itertools
import math
import re

import numpy as np
import pytest
from playwright.sync_api import expect

from conftest import OUT
from helpers import (arl_subpage, click, ds_option, fill, find_table, open_settings, select_by_text, tab, table_rows, wait_done,
                     cjk_leaks)
from test_01_import import _import

L = {"zh": {"sub": "多图对比与故障定位", "preset": "预设场景", "ds": "数据集", "cols": "监控的数值列（可多选）", "lab": "故障标签列",
            "p1": "第一阶段行数（估计参数用）", "calib": "控制限校准", "ref": "用样本外参考数据重抽样",
            "others": "多个试验一起评价时，每个试验的参考数据取自其余各试验", "part": "取其余各试验的哪一段数据",
            "oos": "其余各试验第一阶段之后、第一个故障之前的正常数据（样本外，论文用的）", "p1opt": "其余各试验的第一阶段（样本内）",
            "batch": "一起评价的其他试验", "run": "开始对比", "total": "所有试验合计", "rank": "平均排名", "chart": "控制图",
            "detail": "每个试验的结果", "pairs": "两张图逐段配对比较延迟（Wilcoxon 符号秩检验）", "csv": "下载对比表 CSV"},
     "en": {"sub": "Multi-chart comparison & fault localization", "preset": "Preset scenario", "ds": "Datasets",
            "cols": "Numeric columns to monitor (multiple)", "lab": "Fault label column", "p1": "Phase I rows (for estimation)",
            "calib": "Limit calibration", "ref": "Resample out-of-sample reference data",
            "others": "When several runs are evaluated together, each run's reference data come from the other runs",
            "part": "Which part of the other runs to use",
            "oos": "The other runs' normal data after phase I and before the first fault (out-of-sample, used in the paper)",
            "p1opt": "The other runs' phase I (in-sample)", "batch": "Other runs to evaluate together", "run": "Compare",
            "total": "All runs together", "rank": "Mean rank", "chart": "Chart", "detail": "Results of each run",
            "pairs": "Paired comparison of delays, segment by segment (Wilcoxon signed-rank test)", "csv": "Download comparison CSV"}}


def _write(path, header, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f); w.writerow(header); w.writerows(rows)


def _trials(prefix, k_n=5):
    out = []
    for k in range(k_n):
        rng = np.random.default_rng(700 + k)
        x = rng.standard_normal(500)
        x[100:300] *= 1 + 0.25 * k
        lab = np.zeros(500, dtype=int); lab[300:350] = 1
        x[300:350] += 1.5 + 0.5 * k
        x = np.round(x, 4)
        p = OUT / "inputs" / f"feat2b_{prefix}_{k}.csv"
        _write(p, ["x", "fault"], [[x[i], lab[i]] for i in range(500)])
        out.append((p, x))
    return out


def brute_p(diff):
    d = [v for v in diff if v != 0]
    n = len(d)
    if n == 0:
        return 1.0
    a = [abs(v) for v in d]
    rk = [1 + sum(1 for y in a if y < v) + 0.5 * (sum(1 for y in a if y == v) - 1) for v in a]
    wp = sum(r for r, v in zip(rk, d) if v > 0)
    t = min(wp, sum(rk) - wp)
    le = sum(1 for s in itertools.product((0, 1), repeat=n) if sum(r for r, b in zip(rk, s) if b) <= t + 1e-9)
    return min(1.0, 2 * le / 2 ** n)


def midrank(vals, i):
    x = vals[i]
    return 1 + sum(1 for v in vals if v < x) + 0.5 * (sum(1 for v in vals if v == x) - 1)


def _shown_p(s):
    s = s.strip()
    if s.startswith("<"):
        return 0.0005
    return float(re.search(r"[\d.]+", s).group(0))


def _setup(ui, names, lang, phase1="100"):
    l = L[lang]
    arl_subpage(ui, "单条路径与 ARL", "Single path & ARL")
    select_by_text(tab(ui).get_by_label(l["preset"]), re.compile(r"独立正态 · 均值小偏移|i\.i\.d\. normal · small mean shift"))
    arl_subpage(ui, l["sub"], l["sub"])
    t = tab(ui)
    t.locator("#cmpMode").select_option(value="labeled")
    select_by_text(t.get_by_label(l["ds"], exact=True), ds_option(names[0]))
    t.get_by_label(l["cols"]).select_option(value="x")
    t.get_by_label(l["lab"], exact=True).select_option(value="fault")
    if phase1 is not None:
        fill(t.get_by_label(l["p1"]), phase1)
    select_by_text(t.get_by_label(l["calib"]), l["ref"])
    t.get_by_label(re.compile(re.escape(l["others"]))).check()
    other = t.get_by_label(re.compile("^" + re.escape(l["batch"])))
    want = [re.compile("^" + re.escape(n) + r"\s*[（(]") for n in names[1:]]
    vals = [o.get_attribute("value") for o in other.locator("option").all()
            if any(w.match((o.text_content() or "").strip()) for w in want)]
    ui.check(len(vals) == len(names) - 1, f"“一起评价的其他试验”里应能选到 {len(names) - 1} 个试验，实际 {len(vals)}")
    other.select_option(value=vals)
    return t


def _run(ui, t, lang, expect_error=False):
    btn = t.get_by_role("button", name=L[lang]["run"], exact=True)
    click(btn); wait_done(btn, 900)
    msg = t.locator("#cmpMsg")
    bad = "err" in (msg.get_attribute("class") or "")
    if not expect_error:
        ui.check(not bad, f"对比报错：{msg.inner_text()}")
    return not bad, msg.inner_text()


def _detail(ui, out, lang):
    l = L[lang]
    out.get_by_text(l["detail"], exact=True).click()
    det = table_rows(out.locator("details").filter(has_text=l["detail"]).locator("table").first)
    return det[0], det[1:]


def _check_ranks_and_pairs(ui, out, lang, names):
    """平均排名、本试验的排名、配对检验：用明细里的延迟自己算，和页面上的数字对照。"""
    l = L[lang]
    tot = table_rows(find_table(out, l["chart"], l["rank"]))
    th = tot[0]
    charts = [r[0] for r in tot[1:]]
    ui.check(len(charts) == 3, f"合计表应有 3 张图，实际 {charts}")
    dh, drows = _detail(ui, out, lang)
    i_delay = dh.index("平均延迟" if lang == "zh" else "Mean delay")
    i_rank = dh.index("本试验的排名" if lang == "zh" else "Rank in this run")
    delays = {}
    for r in drows:
        v = r[i_delay]
        delays.setdefault(r[0], {})[r[1]] = math.inf if re.search("漏检|missed", v) else float(v)
        delays[r[0]].setdefault("_rank_" + r[1], float(r[i_rank]))
    ui.check(len(delays) == len(names), f"明细里应有 {len(names)} 个试验，实际 {len(delays)}")
    want_mean = {c: 0.0 for c in charts}
    for run, dv in delays.items():
        vals = [dv[c] for c in charts]
        for i, c in enumerate(charts):
            r_ = midrank(vals, i)
            want_mean[c] += r_ / len(delays)
            ui.check(abs(dv["_rank_" + c] - r_) < 1e-3, f"{run} / {c}：本试验的排名 {dv['_rank_' + c]}，按延迟自己排应为 {r_}")
    for r in tot[1:]:
        shown = float(r[th.index(l["rank"])])
        ui.check(abs(shown - want_mean[r[0]]) < 2e-3, f"{r[0]}：平均排名 {shown}，按明细自己算应为 {want_mean[r[0]]:.4f}")
    ui.check(abs(sum(want_mean.values()) - 6.0) < 1e-6, "三张图的平均排名之和应为 1 + 2 + 3 = 6")
    expect(out.get_by_role("heading", name=l["pairs"])).to_be_visible()
    pt = table_rows(find_table(out, "Holm"))
    ph = pt[0]
    ui.check(len(pt) - 1 == 3, f"配对表应有 3 对，实际 {len(pt) - 1}")
    for r in pt[1:]:
        a, b = r[0], r[1]
        big = 1e7
        diff = [(big if delays[run][b] == math.inf else delays[run][b]) - (big if delays[run][a] == math.inf else delays[run][a])
                for run in delays]
        want = brute_p(diff)
        got = _shown_p(r[ph.index("p")])
        ui.check(abs(got - want) < 6e-4 or (want < 0.001 and got <= 0.001), f"{a} 对 {b}：p = {r[ph.index('p')]}，自己枚举应为 {want:.4f}")
        fa = sum(1 for v in diff if v > 0)
        ia = ph.index("A 更快" if lang == "zh" else "A faster")
        ui.check(r[ia] == str(fa), f"{a} 对 {b}：A 更快 {r[ia]} 段，应为 {fa}")
    return delays


def test_batch_out_of_sample_reference_rank_pairs(ui):
    """样本外参考数据（新选项）：每个试验 800 行参考；平均排名、配对检验和明细自己算的一致；换成第一阶段（样本内）时 h 变小；CSV 有新列"""
    files = _trials("zh")
    names = []
    for k, (p, _) in enumerate(files):
        names.append(f"E2E-feat2-试验{k + 1}")
        _import(ui, p, names[-1])
        ui.page.keyboard.press("Escape")
    l = L["zh"]
    t = _setup(ui, names, "zh")
    part = t.get_by_label(l["part"])
    expect(part).to_be_visible()
    select_by_text(part, l["oos"])
    ui.check(t.get_by_text(re.compile("更接近“没见过的数据”")).count() >= 1, "选项下面应有说明，写明哪个更接近没见过的数据")
    ui.shot("样本外设置", full_page=True)
    ok, _ = _run(ui, t, "zh")
    if not ok:
        return
    out = t.locator("#cmpOut")
    expect(out.get_by_role("heading", name=l["total"])).to_be_visible(timeout=60000)
    txt = out.text_content()
    ui.check("第一阶段之后、故障之前的正常数据校准（样本外）" in txt, "结果开头应写明用其余试验故障前的样本外数据校准")
    ui.check("每个试验的参考数据 800 行" in txt, "每个试验的参考数据应为其余 4 个试验 × 200 行 = 800 行")
    ui.check("按各自第一阶段的均值和协方差" in txt, "解读的“检查”里应写明按各自第一阶段标准化")
    ui.check("平均排名（5 个试验" in txt, "解读里应写平均排名（5 个试验）")
    delays = _check_ranks_and_pairs(ui, out, "zh", names)
    dh, drows = _detail(ui, out, "zh")
    h_oos = {(r[0], r[1]): float(r[dh.index("h")]) for r in drows}
    ui.shot("样本外结果", full_page=True)
    # CSV：每个试验每张图一行（含本试验的排名），另有合计和配对检验两节。出结果后设置栏自动收起，先点“改设置”
    open_settings(ui)
    with ui.page.expect_download(timeout=30000) as dl:
        click(t.get_by_role("button", name=l["csv"]))
    body = open(dl.value.path(), encoding="utf-8-sig").read()
    ui.check("rank_in_run" in body and "mean_rank" in body and "wilcoxon_p" in body and "p_holm" in body,
             "CSV 应有 rank_in_run、mean_rank、wilcoxon_p、p_holm")
    ui.check(body.count("\n") >= 1 + 15 + 3 + 3 + 3, "CSV 行数不够：明细 15 行、合计 3 行、配对 3 行")
    # 换成其余试验的第一阶段（样本内）：参考数据 400 行，Shewhart 的 h 变小（参考数据的尺度都是 1）
    open_settings(ui)
    select_by_text(t.get_by_label(l["part"]), l["p1opt"])
    ok, _ = _run(ui, t, "zh")
    if not ok:
        return
    expect(out.get_by_role("heading", name=l["total"])).to_be_visible(timeout=60000)
    txt = out.text_content()
    ui.check("其余试验的第一阶段校准（样本内）" in txt and "每个试验的参考数据 400 行" in txt, "样本内：应写明用第一阶段、每个试验 400 行")
    dh, drows = _detail(ui, out, "zh")
    sh = [(r[0], float(r[dh.index("h")])) for r in drows if "Shewhart" in r[1]]
    ui.check(len(sh) == 5, f"明细里应有 5 个 Shewhart，实际 {len(sh)}")
    for run, h1 in sh:
        h0 = next(v for (rr, c), v in h_oos.items() if rr == run and "Shewhart" in c)
        ui.check(h1 < h0 - 0.2, f"{run}：样本内的 h = {h1} 应明显小于样本外的 h = {h0}")
    ui.shot("样本内结果", full_page=True)
    # 样本外但第一阶段空着：报错并指向第一阶段
    open_settings(ui)
    select_by_text(t.get_by_label(l["part"]), l["oos"])
    fill(t.get_by_label(l["p1"]), "")
    ok, msg = _run(ui, t, "zh", expect_error=True)
    ui.check(not ok and "第一阶段行数" in msg, f"样本外又没填第一阶段时应报错并说要填第一阶段行数，实际：{msg}")


@pytest.mark.parametrize("lang", ["en"], indirect=True)
def test_batch_out_of_sample_english(ui, lang):
    """英文界面：新选项、合计表的 Mean rank、配对检验表都是英文，数字与明细自己算的一致"""
    files = _trials("en", 4)
    names = []
    for k, (p, _) in enumerate(files):
        names.append(f"E2E-feat2-run{k + 1}")
        _import(ui, p, names[-1])
        ui.page.keyboard.press("Escape")
    l = L["en"]
    t = _setup(ui, names, "en")
    select_by_text(t.get_by_label(l["part"]), l["oos"])
    ok, _ = _run(ui, t, "en")
    if not ok:
        return
    out = t.locator("#cmpOut")
    expect(out.get_by_role("heading", name=l["total"])).to_be_visible(timeout=60000)
    txt = out.text_content()
    ui.check("600 reference rows per run" in txt, "English: each run should use 3 × 200 = 600 reference rows")
    ui.check("out-of-sample" in txt, "English: the summary should say out-of-sample")
    _check_ranks_and_pairs(ui, out, "en", names)
    leaks = [s for s in cjk_leaks(out) if not s.startswith("E2E-feat2")]
    ui.check(not leaks, f"英文界面的结果里还有中文：{leaks[:5]}")
    ui.shot("英文结果", full_page=True)
