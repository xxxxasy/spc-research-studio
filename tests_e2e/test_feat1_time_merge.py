"""数据中心“按时间合并几份数据”：两台记录仪的时区不同、其中一台的钟快了 2 分钟，按 1 分钟区间取平均合成一份。

甲：本地时间 +08:00，每 20 秒一个读数（temp、press），30 行；
乙：本地时间 −05:00，每 30 秒一个读数（temp、flow），20 行，钟快 2 分钟（记录的时间 = 真实时间 + 2 分钟）。
两份都从 UTC 2026-01-03 00:00 前后开始，真实时间完全重叠。导入两个 CSV → 打开合并工具 → 两份各选数据集、
填时区，乙填钟差 2 分钟和列名后缀 _B → 1 分钟区间、平均值 → 合并。
检查：提示里的行数 = 10（测试自己按 UTC 秒数整除 60 分的区间）；新数据集预览表每个区间的时间（UTC，区间起点）、
temp、press、temp_B、flow_B 和两列“有效读数个数”与 numpy 在测试里自己算的一致；报告里两份各读了几行；原来两份不变。
中文、英文界面各一遍。
"""
from __future__ import annotations

import calendar
import csv
import re
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest
from playwright.sync_api import expect

from conftest import OUT
from helpers import click, find_table, ds_option, select_by_text, tab, table_rows
from test_01_import import _import

EN = {"打开合并工具": "Open the merge tool", "选一份数据": "Dataset", "这份数据的时区": "Time zone of this dataset",
      "钟快了多少（慢了填负数）": "Clock fast by (negative if slow)", "钟差单位": "Offset unit", "列名后缀": "Column suffix",
      "合并方式": "How to merge", "区间长度": "Bin length", "区间单位": "Bin unit", "区间里取": "Value per bin",
      "新数据集名称（可不填）": "New dataset name (optional)", "按时间合并": "Merge by time"}
T0 = calendar.timegm((2026, 1, 3, 0, 0, 0, 0, 0, 0))     # UTC 2026-01-03 00:00:00 的秒数


def L(lang, zh):
    return EN.get(zh, zh) if lang == "en" else zh


def _write(path, header, rows):
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def _make(dir_, lang, seed):
    rng = np.random.default_rng(seed)
    # 甲：真实 UTC 秒 0, 20, …, 580；写成 +08:00 的本地时间
    ta = np.arange(30) * 20.0
    temp_a = np.round(50 + rng.standard_normal(30), 3)
    press_a = np.round(2 + 0.1 * rng.standard_normal(30), 4)
    tz8 = timezone(timedelta(hours=8))
    rows_a = [[(datetime.fromtimestamp(T0 + t, timezone.utc).astimezone(tz8)).strftime("%Y-%m-%d %H:%M:%S"), a, b]
              for t, a, b in zip(ta, temp_a, press_a)]
    # 乙：真实 UTC 秒 10, 40, …, 580；钟快 2 分钟，写成 −05:00 的本地时间
    tb = 10 + np.arange(20) * 30.0
    temp_b = np.round(49 + rng.standard_normal(20), 3)
    flow_b = np.round(10 + rng.standard_normal(20), 3)
    tzm5 = timezone(timedelta(hours=-5))
    rows_b = [[(datetime.fromtimestamp(T0 + t + 120, timezone.utc).astimezone(tzm5)).strftime("%Y/%m/%d %H:%M:%S"), a, b]
              for t, a, b in zip(tb, temp_b, flow_b)]
    pa, pb = dir_ / f"feat1_merge_a_{lang}.csv", dir_ / f"feat1_merge_b_{lang}.csv"
    _write(pa, ["time", "temp", "press"], rows_a)
    _write(pb, ["timestamp", "temp", "flow"], rows_b)
    # 期望：1 分钟区间（UTC 整分，区间含起点不含终点），每个区间的平均值和读数个数
    lo, hi = min(ta.min(), tb.min()), max(ta.max(), tb.max())
    nb = int(hi // 60) - int(lo // 60) + 1
    exp = {"time": [datetime.fromtimestamp(T0 + 60 * k, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") for k in range(nb)]}
    ka, kb = (ta // 60).astype(int), (tb // 60).astype(int)
    exp["temp"] = [temp_a[ka == k].mean() for k in range(nb)]
    exp["press"] = [press_a[ka == k].mean() for k in range(nb)]
    exp["temp_B"] = [temp_b[kb == k].mean() for k in range(nb)]
    exp["flow_B"] = [flow_b[kb == k].mean() for k in range(nb)]
    exp["cnt_a"] = [int((ka == k).sum()) for k in range(nb)]
    exp["cnt_b"] = [int((kb == k).sum()) for k in range(nb)]
    return pa, pb, exp, nb


def _fill_input(ui, scope, lang, ds_name, tz, fast=None, suffix=None):
    select_by_text(scope.get_by_label(L(lang, "选一份数据"), exact=True), ds_option(ds_name))
    scope.get_by_label(L(lang, "这份数据的时区"), exact=True).fill(tz)
    if fast is not None:
        scope.get_by_label(L(lang, "钟快了多少（慢了填负数）"), exact=True).fill(str(fast))
        scope.get_by_label(L(lang, "钟差单位"), exact=True).select_option(value="min")
    if suffix is not None:
        scope.get_by_label(L(lang, "列名后缀"), exact=True).fill(suffix)


@pytest.mark.parametrize("lang", ["zh", "en"], indirect=True)
def test_merge_two_loggers_by_time(ui, lang):
    """两份不同时区、钟差不同的数据按 1 分钟区间合并：行数、时间、每个区间的平均值和读数个数与 numpy 一致"""
    d = OUT / "inputs"
    d.mkdir(parents=True, exist_ok=True)
    pa, pb, exp, nb = _make(d, lang, 11 if lang == "zh" else 12)
    na, nbn = f"E2E-合并甲-{lang}", f"E2E-合并乙-{lang}"
    _import(ui, pa, na)
    ui.page.keyboard.press("Escape")
    _import(ui, pb, nbn)
    ui.page.keyboard.press("Escape")
    t = tab(ui)
    box = t.locator("#tmPanel")
    summ = box.get_by_text(L(lang, "打开合并工具"), exact=True)
    summ.scroll_into_view_if_needed()
    summ.click()
    first, second = box.locator("fieldset.tm-in").nth(0), box.locator("fieldset.tm-in").nth(1)
    expect(second).to_be_visible(timeout=10000)
    _fill_input(ui, first, lang, na, "+08:00")
    _fill_input(ui, second, lang, nbn, "-05:00", fast=2, suffix="_B")
    # 时间列自动认出来：甲是 time，乙是 timestamp
    ui.check(first.locator("select[id^=tmTime]").input_value() == "time", "甲的时间列应自动选 time")
    ui.check(second.locator("select[id^=tmTime]").input_value() == "timestamp", "乙的时间列应自动选 timestamp")
    box.get_by_label(L(lang, "合并方式"), exact=True).select_option(value="bin")
    box.get_by_label(L(lang, "区间长度"), exact=True).fill("1")
    box.get_by_label(L(lang, "区间单位"), exact=True).select_option(value="min")
    box.get_by_label(L(lang, "区间里取"), exact=True).select_option(value="mean")
    out_name = f"E2E-合并结果-{lang}"
    box.get_by_label(L(lang, "新数据集名称（可不填）"), exact=True).fill(out_name)
    ui.shot("合并设置", full_page=True)
    click(box.get_by_role("button", name=L(lang, "按时间合并"), exact=True))
    msg = box.locator("#tmMsg")
    expect(msg).to_contain_text(out_name, timeout=30000)
    txt = msg.inner_text()
    ui.check("err" not in (msg.get_attribute("class") or ""), f"合并报错：{txt}")
    ui.check(re.search(rf"\b{nb}\b", txt) is not None, f"提示里应写合并成 {nb} 行：{txt}")
    ui.shot("合并报告", full_page=True)

    # 报告：两份各读了几行（甲 30、乙 20），时间都读出来了
    rep = box.locator("#tmReport")
    rows = table_rows(find_table(rep, "时区" if lang == "zh" else "Time zone"))
    body = {r[0]: r for r in rows[1:]}
    ui.check(na in body and body[na][1] == "30" and body[na][2] == "0", f"报告里甲应读 30 行、0 行读不出：{body.get(na)}")
    ui.check(nbn in body and body[nbn][1] == "20" and body[nbn][2] == "0", f"报告里乙应读 20 行、0 行读不出：{body.get(nbn)}")
    miss = {r[0]: r[1] for r in table_rows(find_table(rep, "缺失率" if lang == "zh" else "Missing"))[1:]}
    ui.check(miss.get("temp_B") == "0.0%", f"temp_B 的缺失率应为 0.0%（每个区间都有乙的读数）：{miss}")

    # 新数据集的预览表：每个区间一行
    pv = ui.page.locator("#dsPreview")
    expect(pv.locator("h2", has_text=out_name)).to_be_visible(timeout=20000)
    tbl = pv.locator(".dpx-table")
    expect(tbl).to_be_visible(timeout=20000)
    grid = table_rows(tbl)
    head = [re.sub(r"\s*[↕▲▼]\s*$", "", h) for h in grid[0]]
    data = grid[1:]
    ui.check(len(data) == nb, f"新数据集应有 {nb} 行，预览表有 {len(data)} 行")
    col = {h: i for i, h in enumerate(head)}
    cnt_a = next((h for h in head if h.startswith(na) and h != na), None)
    cnt_b = next((h for h in head if h.startswith(nbn) and h != nbn), None)
    tcol = "时间" if lang == "zh" else "time"
    for need in (tcol, "temp", "press", "temp_B", "flow_B"):
        ui.check(need in col, f"预览表里没有列 {need}：{head}")
    ui.check(cnt_a is not None and cnt_b is not None, f"预览表里应有两份数据各自的“有效读数个数”列：{head}")
    if all(n in col for n in (tcol, "temp", "press", "temp_B", "flow_B")) and cnt_a and cnt_b:
        for k, r in enumerate(data[:nb]):
            ui.check(r[col[tcol]] == exp["time"][k], f"第 {k + 1} 行时间 {r[col[tcol]]}，应为 {exp['time'][k]}")
            for name in ("temp", "press", "temp_B", "flow_B"):
                v = float(r[col[name]])
                ui.check(abs(v - exp[name][k]) < 1e-4, f"第 {k + 1} 行 {name} = {v}，numpy 算得 {exp[name][k]:.6f}")
            ui.check(float(r[col[cnt_a]]) == exp["cnt_a"][k], f"第 {k + 1} 行甲的读数个数 {r[col[cnt_a]]}，应为 {exp['cnt_a'][k]}")
            ui.check(float(r[col[cnt_b]]) == exp["cnt_b"][k], f"第 {k + 1} 行乙的读数个数 {r[col[cnt_b]]}，应为 {exp['cnt_b'][k]}")

    # 原来的两份还在，行数不变
    lst = t.locator("#dsList")
    ui.check(lst.locator("tr").filter(has_text=na).filter(has_text="30").count() >= 1, "原来的甲（30 行）应还在列表里")
    ui.check(lst.locator("tr").filter(has_text=nbn).filter(has_text="20").count() >= 1, "原来的乙（20 行）应还在列表里")
    if lang == "en":
        from helpers import cjk_leaks
        leaks = [x for x in cjk_leaks(box) if "E2E" not in x and "合并" not in x]
        ui.check(not leaks, f"英文界面的“按时间合并”里还有中文：{leaks[:8]}")
