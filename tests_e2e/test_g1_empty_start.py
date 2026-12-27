"""g1 · 第一次打开时没有数据：数据集列表是空的，每一页都能打开、说清下一步，点一下就能用示例看到图。

别的用例开始前公共夹具会把示例数据全部载入；这里每个用例先把示例全部移除、刷新页面，回到“没有数据”的样子。
会话里别的用例可能留下自己导入的数据集：一起从列表里删掉（只在测试用的临时文件夹里）。
"""
from __future__ import annotations

import re

import pytest
from playwright.sync_api import expect

from g1_support import api, g1rec, g1_val400_final, go_page, row, visible_tab_id  # noqa: F401
from helpers import cjk_leaks, wait_done

RAW_ERRORS = re.compile(r"找不到这个数据集|undefined|\bnull\b|NaN|Traceback|服务器返回 \d|Error:")
NO_DATA = re.compile(r"还没有数据")
CMP_TAB = "多图对比与故障定位"
# 页面、计算按钮、报错的位置、结果区、一键试用要载入的那份示例（名称里的一段）
PAGES = [
    ("cc", "#ccRun", "#ccMsg", "#ccOut", "轴径"),
    ("analysis", "#anRun", "#anMsg", "#anOut", "轴径"),
    ("msa", "#msaRun", "#msaMsg", "#msaOut", "带历史故障记录"),
    ("forecast", "#fcRun", "#fcMsg", "#fcOut", "月度产量"),
    ("alarm", "#alRun", "#alMsg", "#alOut", "带历史故障记录"),
    ("cmp", "#cmpRun", "#cmpMsg", "#cmpOut", "三变量过程"),
    ("flow", "#flowRun", "#flowMsg", "#flowOut", "均值偏移"),
]


def _names(ui):
    st, j = api(ui, "GET", "/api/data/list")
    assert st == 200, j
    return [d["name"] for d in j["datasets"]]


def _empty(ui):
    """移除全部示例，删掉别的用例留下的数据集，刷新页面。"""
    st, j = api(ui, "POST", "/api/data/examples/hide_all", {})
    assert st == 200, j
    for d in j["datasets"]:
        st, r = api(ui, "POST", "/api/data/delete", {"dataset": d["id"]})
        assert st == 200, r
    assert _names(ui) == []
    ui.page.reload()
    ui.page.get_by_role("navigation").wait_for(state="visible")
    ui.page.wait_for_load_state("networkidle")


def _open(ui, key):
    if key == "cmp":
        go_page(ui, "cmp", CMP_TAB)
        expect(ui.page.locator("#tab-cmp")).to_be_visible()
        ui.page.locator("#cmpMode").select_option("labeled")
    else:
        go_page(ui, key)
        expect(ui.page.locator(f"#tab-{key}")).to_be_visible()


@pytest.mark.parametrize("key,btn,msg,out,sample", PAGES, ids=[p[0] for p in PAGES])
def test_page_without_data(ui, key, btn, msg, out, sample):
    """没有数据时打开一页：空状态写“还没有数据”；直接点计算说清下一步；点“用内置数据试一下”只载入一份示例并出图"""
    page = ui.page
    _empty(ui)
    _open(ui, key)
    tab = page.locator(f"#tab-{key}")
    box = tab.locator(".uxempty")
    expect(box).to_be_visible()
    text = box.inner_text()
    shot = ui.shot(f"{key}-没有数据")
    row(ui, "F0084", f"{key}：没有数据时打开", "写“还没有数据”，有“导入我的数据”和“用内置数据试一下”两个按钮",
        "还没有数据" in text and "导入我的数据" in text and "用内置数据试一下" in text, text.replace("\n", " / "), shot)
    bad = RAW_ERRORS.search(tab.inner_text())
    row(ui, "F0084", f"{key}：页面文字", "没有原始报错", bad is None, bad.group(0) if bad else "")

    # 直接点计算按钮：说清下一步，不把空编号发给后端
    page.locator(btn).scroll_into_view_if_needed()
    page.locator(btn).click()
    expect(page.locator(msg)).to_contain_text(NO_DATA)
    m = page.locator(msg).inner_text()
    row(ui, "F0084", f"{key}：没有数据时点计算", "提示先导入一份，或用示例；没有原始报错", "导入" in m and not RAW_ERRORS.search(m), m,
        ui.shot(f"{key}-没有数据时点计算"))

    # 点“用内置数据试一下”：只载入这一份，出图
    box.get_by_role("button", name="用内置数据试一下").click()
    fig = page.locator(f"{out} svg")
    try:
        expect(fig.first).to_be_visible(timeout=120000)
        wait_done(page.locator(btn), 120)
        ok = True
    except AssertionError:
        ok = False
    names = _names(ui)
    shot = ui.shot(f"{key}-示例结果")
    row(ui, "F0084", f"{key}：点“用内置数据试一下”", "画出图", ok, f"图 {fig.count()} 张；提示：{page.locator(msg).text_content()}", shot)
    row(ui, "F0084", f"{key}：载入的示例", f"只载入“{sample}”这一份", len(names) == 1 and sample in names[0], f"{names}", shot)
    row(ui, "F0084", f"{key}：出结果后", "空状态不再显示", not box.is_visible(), "")


def test_run_example_button(ui):
    """没有数据时点页面顶部的“运行示例”，也只载入一份示例并出图"""
    page = ui.page
    _empty(ui)
    go_page(ui, "cc")
    box = page.locator("#tab-cc details.explainer")
    if not box.evaluate("d => d.open"):
        box.locator("summary").click()
    box.get_by_role("button", name=re.compile("^运行示例")).first.click()
    expect(page.locator("#ccOut svg").first).to_be_visible(timeout=60000)
    names = _names(ui)
    row(ui, "F0084", "质量控制图页点“运行示例”", "载入轴径并画出 X̄-R 图", len(names) == 1 and "轴径" in names[0], f"{names}", ui.shot("运行示例"))


def test_data_page_without_data(ui):
    """数据页没有数据时：最上面两个按钮（导入文件、载入示例数据），没有空表；载入、移除示例都立刻生效；重启后仍然是空的"""
    page = ui.page
    _empty(ui)
    go_page(ui, "data")
    card = page.locator("#dpEmpty")
    expect(card).to_be_visible()
    shot = ui.shot("数据页-没有数据", full_page=True)
    row(ui, "F0157", "没有数据时打开数据页", "写“还没有数据”和两个按钮；空的列表不显示",
        "还没有数据" in card.inner_text() and card.get_by_role("button").count() == 2 and not page.locator("#dpList").is_visible(),
        card.inner_text().replace("\n", " / "), shot)
    bad = RAW_ERRORS.search(page.locator("#tab-data").inner_text())
    row(ui, "F0157", "数据页文字", "没有原始报错", bad is None, bad.group(0) if bad else "")

    card.get_by_role("button", name="导入文件").click()
    expect(page.locator("#importModal")).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.locator("#importModal")).to_be_hidden()

    card.get_by_role("button", name="载入示例数据").click()
    grp = page.locator("#dsExamples")
    expect(grp).to_be_visible(timeout=60000)
    expect(card).to_be_hidden()
    n = len(_names(ui))
    row(ui, "F0161", "点“载入示例数据”", "示例出现在列表里，单独一组", n >= 7 and f"（{n}）" in grp.locator("summary").inner_text(), f"{n} 份", ui.shot("数据页-载入示例"))

    grp.get_by_role("button", name="移除全部示例").click()
    expect(card).to_be_visible()
    row(ui, "F0160", "点“移除全部示例”", "列表又空了，回到两个按钮", _names(ui) == [], f"{_names(ui)}", ui.shot("数据页-移除示例"))


def test_empty_pages_english(ui):
    """英文界面、没有数据：空状态和提示都是英文"""
    page = ui.page
    _empty(ui)
    page.locator("#langBtn").click()
    page.wait_for_timeout(500)
    go_page(ui, "data")
    leaks = cjk_leaks(page.locator("#dpEmpty")) + cjk_leaks(page.locator("#tab-data .pagehead"))
    row(ui, "H306", "英文界面：没有数据的数据页", "没有中文残留", not leaks, f"{leaks[:8]}", ui.shot("英文-数据页"))
    for key, btn, msg, _, _ in PAGES:
        _open_en(ui, key)
        page.locator(btn).click()
        expect(page.locator(msg)).to_contain_text("No data yet")
        leaks = cjk_leaks(page.locator(f"#tab-{key} .uxempty")) + cjk_leaks(page.locator(msg))
        row(ui, "H306", f"英文界面：没有数据的 {key} 页", "空状态和提示没有中文", not leaks, f"{leaks[:8]}", ui.shot(f"英文-{key}"))
    assert visible_tab_id(ui) == "tab-flow"
    page.locator("#langBtn").click()


def _open_en(ui, key):
    if key == "cmp":
        go_page(ui, "sim")
        ui.page.locator("main > section.tab:not(.hidden)").get_by_role("tab").nth(2).click()
        expect(ui.page.locator("#tab-cmp")).to_be_visible()
        ui.page.locator("#cmpMode").select_option("labeled")
    else:
        go_page(ui, key)
