"""feat1 带标签多图对比的新设置（G2 慢漂移补偿、G4/G5 样本外参考数据与块长、G10 误报按故障前后分开、
监控从第一阶段之后重新开始）。

1. 误报前后分开（中文、英文界面各一遍）：一份构造好的数据——第一阶段 100 行随机正态，之后正常段全是 0，
   第 150、250 行（故障前）和第 400、420、440 行（故障后）各放一个 50 的离群点，故障段 301–350 也是 50。
   Shewhart、EWMA、CUSUM 都只在离群点上报警，所以每张图“故障前 2/200、故障后 3/150”是确定的。
2. 样本外参考数据校准（中文）：参考数据是另外两份独立正态的“试验”（工况不同：均值、尺度不同），按各自的均值
   和标准差标准化后都是 N(0,1)；Shewhart（|z| 超限）的控制限应接近 Φ⁻¹(1 − 1/(2·370)) = 3.205。
   同时打开块长 10、慢漂移补偿、重新开始，结果说明和解读里都要写明。
"""
from __future__ import annotations

import csv
import math
import re

import numpy as np
import pytest
from playwright.sync_api import expect

from conftest import OUT
from helpers import (arl_subpage, click, ds_option, fill, find_table, num, reveal, select_by_text, tab, table_rows,
                     wait_done)
from test_01_import import _import

L = {"zh": {"mode": "带故障标签的数据集", "ds": "数据集", "cols": "监控的数值列（可多选）", "lab": "故障标签列",
            "p1": "第一阶段行数（估计参数用）", "calib": "控制限校准", "run": "开始对比", "split": "误报：第一段故障之前 / 之后",
            "chart": "控制图", "before": "故障前误报次数", "after": "故障后误报次数", "sub": "多图对比与故障定位"},
     "en": {"mode": "Dataset with fault labels", "ds": "Datasets", "cols": "Numeric columns to monitor (multiple)",
            "lab": "Fault label column", "p1": "Phase I rows (for estimation)", "calib": "Limit calibration",
            "run": "Compare", "split": "False alarms: before / after the first fault", "chart": "Chart",
            "before": "False alarms before", "after": "False alarms after", "sub": "Multi-chart comparison & fault localization"}}


def _write(path, header, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f); w.writerow(header); w.writerows(rows)


def _outlier_file(path):
    rng = np.random.default_rng(20261224)
    n = 500
    x = np.zeros(n)
    x[:100] = np.round(rng.standard_normal(100), 4)
    lab = np.zeros(n, dtype=int)
    lab[300:350] = 1
    x[300:350] = 50.0
    x[[149, 249, 399, 419, 439]] = 50.0
    _write(path, ["x", "fault"], [[x[i], lab[i]] for i in range(n)])


def _setup(ui, ds_name, phase1=None, lang="zh"):
    l = L[lang]
    arl_subpage(ui, "单条路径与 ARL", "Single path & ARL")
    select_by_text(tab(ui).get_by_label("预设场景" if lang == "zh" else "Preset scenario"), re.compile(r"独立正态 · 均值小偏移|i\.i\.d\. normal · small mean shift"))   # 新界面英文下预设名也译成英文
    arl_subpage(ui, l["sub"], l["sub"])
    t = tab(ui)
    mode = t.locator("#cmpMode")
    mode.select_option(value="labeled")
    select_by_text(t.get_by_label(l["ds"], exact=True), ds_option(ds_name))
    t.get_by_label(l["cols"]).select_option(value="x")
    t.get_by_label(l["lab"]).select_option(value="fault")
    if phase1 is not None:
        fill(t.get_by_label(l["p1"]), str(phase1))
    return t


def _run(ui, t, lang):
    btn = t.get_by_role("button", name=L[lang]["run"], exact=True)
    click(btn)
    wait_done(btn, 400)
    msg = t.locator("#cmpMsg")
    ok = "err" not in (msg.get_attribute("class") or "")
    ui.check(ok, f"对比报错：{msg.inner_text()}")
    return ok


@pytest.mark.parametrize("lang", ["zh", "en"], indirect=True)
def test_false_alarms_split_before_after(ui, lang):
    """误报按第一段故障之前 / 之后分开：表里每张图“故障前 2/200、故障后 3/150”，解读里也分开写"""
    path = OUT / "inputs" / f"feat1_split_{lang}.csv"
    _outlier_file(path)
    name = f"E2E-feat1-误报前后-{lang}"
    _import(ui, path, name)
    ui.page.keyboard.press("Escape")
    t = _setup(ui, name, phase1=100, lang=lang)
    if not _run(ui, t, lang):
        return
    out = t.locator("#cmpOut")
    expect(out.get_by_role("heading", name=L[lang]["split"])).to_be_visible(timeout=30000)
    tbl = find_table(out, L[lang]["chart"], L[lang]["before"], L[lang]["after"])
    rows = table_rows(tbl)
    head = rows[0]
    ib, ia = head.index(L[lang]["before"]), head.index(L[lang]["after"])
    ui.check(len(rows) - 1 == 3, f"误报前后表应有 3 张图，实际 {len(rows) - 1}")
    for r in rows[1:]:
        ui.check(r[ib].replace(" ", "") == "2/200", f"{r[0]}：故障前误报显示“{r[ib]}”，应为 2 / 200（第 150、250 行两个离群点）")
        ui.check(r[ia].replace(" ", "") == "3/150", f"{r[0]}：故障后误报显示“{r[ia]}”，应为 3 / 150（第 400、420、440 行）")
    txt = out.text_content()
    ui.check(("故障前 2 次" in txt) if lang == "zh" else ("2 before" in txt), "解读里没有分开写故障前的误报次数")
    ui.check(("故障后 3 次" in txt) if lang == "zh" else ("3 after" in txt), "解读里没有分开写故障后的误报次数")
    ui.check("301" in txt, "说明里应写第一段故障从第 301 行开始")
    ui.shot("误报前后分开", full_page=True)


def _phi_inv_upper(p):
    lo, hi = 0.0, 10.0
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if 0.5 * math.erfc(mid / math.sqrt(2)) > p:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def test_reference_calibration_block_drift_restart(ui):
    """样本外参考数据校准（别的两个“试验”）+ 块长 + 慢漂移补偿 + 重新开始：控制限和理论值对照，说明和解读写明"""
    rng = np.random.default_rng(99)
    n = 800
    x = np.round(rng.standard_normal(n), 4)
    lab = np.zeros(n, dtype=int); lab[600:700] = 1; x[600:700] += 3
    base = OUT / "inputs"
    _write(base / "feat1_ref_eval.csv", ["x", "fault"], [[x[i], lab[i]] for i in range(n)])
    refs, pooled = [], []
    for k, (m, s) in enumerate(((10.0, 2.0), (-5.0, 0.5))):
        y = np.round(m + s * rng.standard_normal(6000), 4)
        p = base / f"feat1_ref_{k}.csv"
        _write(p, ["x"], [[v] for v in y])
        refs.append(p)
        pooled.append(np.abs((y - y.mean()) / y.std(ddof=1)))     # 每份按自己的均值、标准差标准化
    # Shewhart 没有记忆：按参考数据重抽样时 ARL₀ = 1/P(|z| > h)，P 是参考数据里 |z| 超过 h 的比例。
    # ARL₀ = 370 对应 12000 行里约 32 行超过 h；允许校准的蒙特卡洛误差：h 落在第 50 大和第 20 大的 |z| 之间（ARL₀ 约 240–600）
    zs = np.sort(np.concatenate(pooled))[::-1]
    h_lo, h_hi = float(zs[50]), float(zs[20])
    _import(ui, base / "feat1_ref_eval.csv", "E2E-feat1-评价")
    ui.page.keyboard.press("Escape")
    for k, p in enumerate(refs):
        _import(ui, p, f"E2E-feat1-参考{k + 1}")
        ui.page.keyboard.press("Escape")
    t = _setup(ui, "E2E-feat1-评价", phase1=400)
    select_by_text(t.get_by_label("控制限校准"), "用样本外参考数据重抽样")
    refsel = t.get_by_label(re.compile("^样本外参考数据"))
    expect(refsel).to_be_visible()
    vals = [o.get_attribute("value") for o in refsel.locator("option").all()
            if re.match(r"E2E-feat1-参考\d", (o.text_content() or "").strip())]
    ui.check(len(vals) == 2, f"参考数据下拉框里应有两份参考数据，实际 {len(vals)}")
    refsel.select_option(value=vals)
    blk = t.get_by_label(re.compile("^重抽样平均块长"))
    expect(blk).to_be_visible()
    fill(blk, "10")
    t.get_by_label(re.compile("监控从第一阶段之后重新开始")).check()   # 勾选框的标签文字前有空格，不用 ^
    reveal(t.get_by_label(re.compile("对下面选的列做慢漂移补偿")))
    t.get_by_label(re.compile("对下面选的列做慢漂移补偿")).check()
    t.get_by_label(re.compile("^要补偿的列")).select_option(value="x")
    fill(t.get_by_label("慢基线时间常数（采样点）"), "300")
    ui.shot("参考数据设置", full_page=True)
    if not _run(ui, t, "zh"):
        return
    out = t.locator("#cmpOut")
    expect(out.locator(".figure svg").first).to_be_visible(timeout=30000)
    txt = out.text_content()
    ui.check("样本外参考数据" in txt and "12000 行" in txt, "校准说明里应写明用了样本外参考数据、共 12000 行")
    ui.check("平均块长 10" in txt, "说明里应写平均块长 10")
    ui.check("用了慢漂移补偿：x" in txt, "解读的“检查”里应写明用了慢漂移补偿")
    ui.check("第 401 行（第一阶段之后）重新开始" in txt, "解读里应写明监控从第 401 行重新开始")
    # Shewhart 的控制限（统计量图上的 h=…）和参考数据里 |z| 的上分位数对照（独立计算，见上）；
    # 再和正态理论值 Φ⁻¹(1 − 1/740) = 3.205 粗对照（12000 行时样本分位数的标准误约 0.14）
    figs = out.locator(".figure").filter(has_text="Shewhart")
    if ui.check(figs.count() >= 1, "没有 Shewhart 的统计量图"):
        hs = [float(v) for v in re.findall(r"h=([\d.]+)", figs.first.text_content())]
        ui.check(bool(hs) and h_lo - 0.01 <= hs[0] <= h_hi + 0.01,
                 f"Shewhart 按参考数据校准的 h = {hs}，参考数据 |z| 的上分位数区间 [{h_lo:.3f}, {h_hi:.3f}]")
        want = _phi_inv_upper(1 / (2 * 370))
        ui.check(bool(hs) and abs(hs[0] - want) < 0.45, f"Shewhart 的 h = {hs}，离正态理论值 {want:.3f} 太远")
    ui.shot("参考数据校准结果", full_page=True)
