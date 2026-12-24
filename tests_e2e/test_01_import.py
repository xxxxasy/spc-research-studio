"""主流程 a：导入数据。

像用户一样：数据页 → 右上角“导入文件” → 选 CSV → 看原始预览 → 起名 → “导入为数据集” → 看列概况 →
保存到我的数据集 → 刷新页面还在 → 关掉控制台再打开（重启服务）还在。
四份小文件：正常文件、中文列名、有缺失值、有常数列。列概况里的数字和用 numpy 自己算的对照。
"""
from __future__ import annotations

import re

import pytest
from playwright.sync_api import expect

from conftest import OUT, login
from data_files import make_files, truth
from helpers import click, fill, find_table, nav, num, tab, table_rows, tr


def _dialog(ui):
    return ui.page.get_by_role("dialog", name=tr(ui, "导入文件"))


def _import(ui, path, name, autosave=True):
    page = ui.page
    nav(ui, "数据")
    tab(ui).get_by_role("button", name=tr(ui, "导入文件")).click()
    dlg = _dialog(ui)
    expect(dlg).to_be_visible()
    dlg.locator("input[type=file]").set_input_files(str(path))
    # 选了文件以后导入设置才出现，其中有“导入后自动保存到我的数据集”的勾选框
    auto = dlg.get_by_label(re.compile("导入后自动保存" if ui.lang == "zh" else "Save imports to"))
    expect(auto).to_be_visible()
    if auto.is_checked() != autosave:
        auto.set_checked(autosave)
    # 原始预览：表头就是文件里的列名
    expect(dlg.locator("table").first).to_be_visible()
    head = table_rows(dlg.locator("table").first)[0]
    fill(dlg.get_by_label(tr(ui, "数据集名称（可不填）")), name)
    dlg.get_by_role("button", name=tr(ui, "导入为数据集")).click()
    ok = re.compile(("已导入“" if ui.lang == "zh" else "Imported “") + re.escape(name))
    expect(dlg.get_by_text(ok)).to_be_visible(timeout=30000)
    msg = dlg.get_by_text(ok).inner_text()
    return dlg, head, msg


def _col_summary(ui, name):
    """预览区里“列概况（详细表）”展开后的表：{列名: 行}。"""
    t = tab(ui)
    expect(t.get_by_role("heading", name=name, exact=True)).to_be_visible(timeout=20000)
    det = t.get_by_text(tr(ui, "列概况（详细表）"), exact=True)
    expect(det).to_be_visible(timeout=20000)
    det.click()
    hdr = ("列", "缺失", "均值") if ui.lang == "zh" else ("Column", "Missing", "Mean")
    tbl = find_table(t, *hdr)
    expect(tbl).to_be_visible()
    rows = table_rows(tbl)
    return rows[0], {r[0]: r for r in rows[1:]}


def _cmp_summary(ui, label, head, rows, tru):
    idx = {h: i for i, h in enumerate(head)}
    key = (lambda zh, en: idx.get(zh if ui.lang == "zh" else en))
    i_n, i_miss, i_mean, i_sd, i_min, i_max = (key("有效值", "Valid"), key("缺失", "Missing"), key("均值", "Mean"),
                                               key("标准差", "SD"), key("最小", "Min"), key("最大", "Max"))
    ui.check(None not in (i_n, i_miss, i_mean), f"{label}：列概况表头和预期不同：{head}")
    for col, info in tru["col"].items():
        r = rows.get(col)
        if not ui.check(r is not None, f"{label}：列概况里没有列“{col}”（中文列名是否保留？现有：{list(rows)}）"):
            continue
        if i_n is not None:
            ui.check(num(r[i_n]) == info["n"], f"{label}/{col}：有效值显示 {r[i_n]}，应为 {info['n']}")
        if i_miss is not None:
            ui.check(num(r[i_miss]) == info["missing"], f"{label}/{col}：缺失显示 {r[i_miss]}，应为 {info['missing']}")
        if info["numeric"] and i_mean is not None:
            for k, i in (("mean", i_mean), ("sd", i_sd), ("min", i_min), ("max", i_max)):
                if i is None:
                    continue
                want = info[k]
                try:
                    got = num(r[i])
                except AssertionError:
                    ui.check(False, f"{label}/{col}：{k} 显示“{r[i]}”，应为 {want:.4f}")
                    continue
                ui.check(abs(got - want) <= 6e-5 + 1e-4 * abs(want),
                         f"{label}/{col}：{k} 显示 {r[i]}，numpy 算得 {want:.6f}" + ("（标准差按 n−1）" if k == "sd" else ""))


@pytest.mark.parametrize("lang", ["zh", "en"], indirect=True)
def test_import_csv_files(ui, lang):
    """导入四份 CSV（正常、中文列名、缺失值、常数列），预览、列概况、保存到我的数据集，刷新和重启后还在"""
    files = make_files(OUT / "inputs" / lang, seed=20261224 if lang == "zh" else 20261225)
    names = {}
    for key, path in files.items():
        tru = truth(path)
        name = f"E2E-{lang}-{key}"
        names[key] = name
        autosave = key != "normal"    # 正常文件关掉自动保存，手动点“保存到我的数据集”；其余三份用默认的自动保存
        dlg, head, msg = _import(ui, path, name, autosave=autosave)
        ui.check(head == tru["columns"], f"{key}：导入框原始预览的表头 {head}，文件里是 {tru['columns']}")
        nums = [int(x) for x in re.findall(r"\d+", msg.split("”")[-1])]
        ui.check(nums[:3] == [tru["rows"], tru["cols"], len(tru["numeric"])],
                 f"{key}：导入提示“{msg}”，应为 {tru['rows']} 行、{tru['cols']} 列、数值列 {len(tru['numeric'])} 个")
        if autosave:
            saved = dlg.get_by_text(tr(ui, "已自动保存到“我的数据集”"), exact=False)
            ui.check(saved.count() > 0 and saved.first.is_visible(), f"{key}：没看到“已自动保存到我的数据集”的提示")
        else:
            expect(dlg.get_by_text(re.compile("已导入，但还没保存" if lang == "zh" else "Imported, but not saved yet"))).to_be_visible()
            dlg.get_by_role("button", name=tr(ui, "保存到我的数据集")).click()
            expect(dlg.get_by_text(tr(ui, "已保存到“我的数据集”"), exact=False)).to_be_visible(timeout=15000)
        ui.shot(f"导入-{key}")
        ui.page.keyboard.press("Escape")      # 关闭按钮的无障碍名称在英文界面里仍是中文“关闭”，这里用 Esc 关
        expect(dlg).to_be_hidden()
        head2, rows = _col_summary(ui, name)
        _cmp_summary(ui, key, head2, rows, tru)
        if key == "missing":
            miss_txt = tab(ui).get_by_text(re.compile("有缺失值：" if lang == "zh" else "Missing values: "))
            ui.check(miss_txt.count() > 0, "missing：预览里没有“有缺失值”的提示")
            if miss_txt.count():
                t = miss_txt.first.inner_text()
                ui.check("a" in t and "3" in t and "b" in t and "1" in t, f"missing：缺失提示“{t}”，应为 a 缺 3 个、b 缺 1 个")
        ui.shot(f"预览-{key}", full_page=True)
    if lang == "en":   # 英文界面：数据页上不该还露着中文（数据本身的中文列名、取值除外）
        from helpers import cjk_leaks
        leaks = [x for x in cjk_leaks(tab(ui)) if not any(c in x for c in ("温度", "压力", "班组", "序号", "甲班", "乙班"))]
        ui.check(not leaks, f"英文界面的数据页里还有中文：{leaks[:10]}")

    # 刷新页面：数据集列表和“我的数据集”里都还在
    ui.page.reload()
    ui.page.get_by_role("navigation").wait_for()
    nav(ui, "数据")
    lib = tab(ui).locator("#libraryBox")
    for key, name in names.items():
        expect(tab(ui).locator("#dsList").get_by_text(name, exact=True).first).to_be_visible(timeout=15000)
        ui.check(lib.get_by_text(name, exact=True).count() > 0, f"刷新后“我的数据集”里没有 {name}")
    ui.shot("刷新后")

    # 关掉控制台再打开（同一个数据目录）：我的数据集自动放回
    ui.console.restart()
    login(ui)
    nav(ui, "数据")
    for key, name in names.items():
        ui.check(tab(ui).locator("#libraryBox").get_by_text(name, exact=True).count() > 0, f"重启后“我的数据集”里没有 {name}")
        ui.check(tab(ui).locator("#dsList").get_by_text(name, exact=True).count() > 0, f"重启后数据集列表里没有 {name}（应自动放回）")
    ui.shot("重启后", full_page=True)
