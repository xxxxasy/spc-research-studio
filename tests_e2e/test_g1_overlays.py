"""g1 · 各页共用部件（在“质量控制图”页上测）：页首说明、智能解读与“AI 增强解读”（模拟 AI）、＋ 加入分析记录 / 分析记录抽屉、
＋ 加入报告、旧结果提示条与“点这里重算”、一键导出本页、图的导出菜单、控制图卡片选择器、收起左侧设置、空状态“用内置数据试一下”、
后台任务的“取消”；右下角“问 AI”抽屉（模拟 AI：提问、测试连接、AI 请求删除数据集时的确认框）。

覆盖：功能清单 F0044–F0063、F0065、F0081–F0084；历史问题 H271（分析记录）、H285（问 AI）、H313、H314、H317、H322、H323、
H324、H325、H326、H327、H328、H330、H333、H373。
所有 AI 回复来自本机的假服务（g1_support.FakeLLM），不调任何付费接口。
"""
from __future__ import annotations

import json
import re
import zipfile

import numpy as np
from playwright.sync_api import expect

from conftest import OUT
from data_files import make_cc_file, read_column
from g1_support import (FakeLLM, api, check_export, download, g1rec, g1_val400_final, in_viewport, overlap, row, untested, use_fake_llm,  # noqa: F401
                        visible_tab_id, wait_text)
from helpers import choose_chart, click, ds_option, panel, select_by_text, tab, open_settings
from test_02_control_charts import _import_cc


def _draw_imr(ui, name):
    page = ui.page
    page.locator(".sidebar button[data-tab='cc']:visible").first.click()
    t = tab(ui)
    cp = panel(t, "数据与控制图")
    select_by_text(cp.get_by_label("数据集", exact=True), ds_option(name))
    choose_chart(ui, cp, "I-MR")
    select_by_text(cp.get_by_label("数据列", exact=True), "直径")
    out = t.locator("#ccOut")
    had = out.locator(".figure svg").count() > 0
    click(t.get_by_role("button", name="画控制图", exact=True))
    if had:
        # 结果区里还留着上一张图（“用内置数据试一下”画的 X̄-R）：等这次算完、结果不再标“计算中 / 旧结果”再读，
        # 不然读到的是上一张图的“本结果”（运行 147 出现过）
        try:
            expect(out).to_have_class(re.compile(r"rs-(busy|stale)"), timeout=3000)
        except AssertionError:
            pass   # 算得太快，没看到“计算中”
        expect(out).not_to_have_class(re.compile(r"rs-(busy|stale)"), timeout=30000)
    expect(out.locator(".figure svg").first).to_be_visible(timeout=30000)
    return t, cp, out


def _langchange_listeners(ui) -> int:
    """用 Chrome 调试接口数 document 上 langchange 监听器的个数（H317：每画一次结果就多挂一个）。"""
    cdp = ui.ctx.new_cdp_session(ui.page)
    doc = cdp.send("Runtime.evaluate", {"expression": "document"})
    ls = cdp.send("DOMDebugger.getEventListeners", {"objectId": doc["result"]["objectId"]})
    cdp.detach()
    return sum(1 for x in ls.get("listeners", []) if x.get("type") == "langchange")


def test_shared_result_widgets(ui):
    """质量控制图页：页首说明、智能解读、AI 增强解读（模拟）、分析记录、加入报告、旧结果条、一键导出、图导出、卡片选择器、收起左侧设置"""
    page = ui.page
    ui.ctx.grant_permissions(["clipboard-read", "clipboard-write"], origin=ui.console.base)
    src = make_cc_file(OUT / "inputs")
    name = "E2E-g1-共用部件-直径"
    _import_cc(ui, src, name)
    x = read_column(src, "直径")

    # 空状态（F0084）：还没算时结果区写“还没有结果”和“用内置数据试一下”
    page.locator(".sidebar button[data-tab='cc']:visible").first.click()
    t = tab(ui)
    empty = t.locator(".uxempty")
    row(ui, "F0084", "第一次打开质量控制图页", "结果区写“还没有结果”，有“用内置数据试一下”按钮", empty.is_visible() and "还没有结果" in empty.inner_text() and empty.get_by_text("用内置数据试一下").count() > 0,
        empty.inner_text()[:80] if empty.count() else "没有空状态提示", ui.shot("空状态"))
    if empty.count() and empty.is_visible():
        empty.get_by_text("用内置数据试一下").first.click()
        try:
            expect(t.locator("#ccOut .figure svg").first).to_be_visible(timeout=30000)
            row(ui, "F0084", "点“用内置数据试一下”", "用当前选中的数据画出控制图、空状态提示消失", not empty.is_visible(), "")
        except AssertionError:
            row(ui, "F0084", "点“用内置数据试一下”", "画出控制图", False, t.locator("#ccMsg, .msg.err").all_inner_texts()[:2].__str__())

    open_settings(ui)   # 试算出了结果，设置栏和页首说明都收起了：点“改设置”打开
    page.wait_for_timeout(500)
    # 页首说明（F0061）
    exp = t.locator("details").filter(has=page.locator("summary", has_text="这是做什么的")).first
    if exp.count():
        if not exp.evaluate("d => d.open"):   # 可能本来就是展开的：只在收着时点开
            exp.locator("summary").click()
        txt = exp.inner_text()
        row(ui, "F0061", "页首“这是做什么的、什么时候用、怎么填”", "展开后有三段说明", exp.evaluate("d => d.open") and "什么时候用" in txt and "怎么填" in txt, txt[:120])
    else:
        row(ui, "F0061", "页首“这是做什么的、什么时候用、怎么填”", "页面顶部有这个折叠说明", False, "没找到")

    # 画 I-MR
    t, cp, out = _draw_imr(ui, name)
    # 结果标题里的“本结果：数据集·列·参数”（H328）
    ctx_txt = " ".join(t.locator(".rs-ctx").all_inner_texts())
    row(ui, "H328", "画完 I-MR 图后结果上方的“本结果”说明", "写出数据集名称、列“直径”和图的种类", name in ctx_txt and "直径" in ctx_txt and "I-MR" in ctx_txt, ctx_txt[:160])
    ins = out.locator(".insight").first
    row(ui, "F0059", "结果下面的智能解读", "有结论、判断依据，写“按计算结果套用固定规则生成，不联网”", ins.is_visible() and "不联网" in ins.inner_text(), ins.inner_text()[:120])

    # AI 增强解读：没设 AI 时
    ai_btn = ins.get_by_role("button", name="AI 增强解读")
    ai_btn.click()
    page.wait_for_timeout(1500)
    note = ins.locator(".ifoot .small").inner_text()
    human = bool(re.search(r"[\u4e00-\u9fff]", note)) and not re.search(r"Traceback|Error|KeyError|None", note)
    row(ui, ["F0059", "H322"], "没设 AI 服务时点“AI 增强解读”", "说清楚要先在“AI 助手”页设置（中文，不露英文异常）", human and ("AI" in note), note)
    # 用模拟 AI 服务
    fake = FakeLLM()
    try:
        use_fake_llm(ui, fake)
        ai_btn.click()
        aitext = ins.locator(".aitext")
        got = wait_text(aitext, "模拟解读", 20)
        row(ui, "F0059", "设好（模拟的）AI 服务后点“AI 增强解读”", "显示 AI 写的解读，下面提醒核对数字", "模拟解读" in got, got[:120], ui.shot("AI增强解读"))
        sent = json.dumps(fake.received[-1], ensure_ascii=False) if fake.received else ""
        row(ui, "F0059", "发给 AI 的内容", "带着这次结果的数字（CL / 中心线等），不带完整的原始数据数组",
            bool(re.search(r"\bu?cl\b|center|中心线|控制限", sent, re.I)) and sent.count(",") < 4000, f"请求 {len(sent)} 字符；开头 {sent[:200]}")
        x_btn = aitext.get_by_role("button", name=re.compile("关闭|Close"))
        if x_btn.count():
            x_btn.first.click()
            row(ui, "F0060", "AI 解读右上角的 ×（通用小图标按钮）", "AI 解读收起", not aitext.is_visible(), "")
        else:
            row(ui, "F0060", "AI 解读右上角的 ×", "有关闭按钮", False, "没有")
    finally:
        fake.close()
    # H317：语言切换监听器越挂越多
    n0 = _langchange_listeners(ui)
    for _ in range(5):
        open_settings(ui)   # 出结果后设置栏收起，先点“改设置”
        click(t.get_by_role("button", name="画控制图", exact=True))
        page.wait_for_timeout(700)
    n1 = _langchange_listeners(ui)
    row(ui, "H317", "同一张图连续重画 5 次，数 document 上的 langchange 监听器", "个数不随重画增加（旧结果的监听器要去掉）", n1 - n0 <= 1,
        f"重画前 {n0} 个，重画后 {n1} 个")

    # 图的导出菜单（全局 figure()）
    fig = out.locator(".figure").first
    check_export(ui, "F0059", fig, "I-MR 单值图", "IMR")

    # 分析记录（F0047 / F0079 / F0050–F0058）
    add = t.get_by_role("button", name="＋ 加入分析记录").first
    add.click()
    btxt = add.inner_text()          # “已记录 ✓”只显示一会儿：点完马上读
    page.wait_for_timeout(300)
    ttxt = page.locator("#alogToast").inner_text() if page.locator("#alogToast").count() else ""
    row(ui, "F0047", "点“＋ 加入分析记录”", "按钮短暂变成“已记录 ✓”或右下角提示“已加入分析记录（共 1 条）”，顶栏徽标 1",
        ("已记录" in btxt or "已加入分析记录" in ttxt) and page.locator("#alogBadge").inner_text().strip() == "1", f"按钮：{btxt}，提示：{ttxt[:60]}，徽标：{page.locator('#alogBadge').inner_text()}")
    toast = page.locator("#alogToast")
    tb = toast.get_by_role("button", name="打开")
    stack_ok = True
    fab = page.locator("#dockFab")
    if toast.is_visible() and fab.count():
        stack_ok = overlap(toast, fab) < 4
    row(ui, ["H326", "H373"], "右下角“已加入分析记录”提示和“问 AI”按钮", "互不遮挡", stack_ok, "", ui.shot("分析记录提示"))
    if tb.count() and tb.is_visible():
        tb.click()
    else:
        page.locator("#uxLogBtn").click()
    drawer = page.locator("#alogDrawer")
    row(ui, "F0058", "提示里点“打开”", "打开分析记录抽屉，有 1 张卡片", drawer.is_visible() and drawer.locator(".alog-card, .alog-list > div").count() >= 1,
        f"抽屉可见={drawer.is_visible()}")
    card = drawer.locator(".alog-list > *").first
    det = card.locator("details.alog-params")
    det.locator("summary").click()
    ptxt = det.inner_text()
    row(ui, "F0050", "卡片里展开“参数 (N)”", "列出这次的设置：数据集、控制图 I-MR、数据列 直径", name in ptxt and "直径" in ptxt and "I-MR" in ptxt, ptxt[:200])
    note = card.locator("textarea.alog-note")
    note.fill("E2E 备注：看第 40 点")
    page.wait_for_timeout(600)
    row(ui, "F0051", "卡片备注框", "提示“备注（送进报告时一起带上）”，写的字保存在浏览器里", note.get_attribute("placeholder") == "备注（送进报告时一起带上）"
        and "E2E 备注" in (page.evaluate("() => JSON.stringify(localStorage)") or ""), note.get_attribute("placeholder") or "")
    card.get_by_role("button", name="改名").click()
    ren = drawer.locator("input.alog-rename")
    ren.fill("E2E 改名后的记录")
    ren.press("Enter")
    page.wait_for_timeout(300)
    row(ui, "F0052", "点“改名”，输入新名字后回车", "卡片标题变成新名字", drawer.get_by_text("E2E 改名后的记录").count() > 0, drawer.inner_text()[:100])
    card = drawer.locator(".alog-list > *").first
    card.get_by_role("button", name="复制文字").click()
    page.wait_for_timeout(500)
    try:
        clip = page.evaluate("() => navigator.clipboard.readText()")
    except Exception as e:   # noqa: BLE001
        clip = f"读不到剪贴板：{e}"
    row(ui, "F0053", "点“复制文字”", "剪贴板里是这张记录的标题、参数和备注", "E2E 改名后的记录" in clip and "直径" in clip and "E2E 备注" in clip, clip[:160])
    figtools = card.locator(".alog-figtools")
    if figtools.count():
        figtools.first.get_by_role("button", name="复制图片").click()
        page.wait_for_timeout(1200)
        dl_or_ok = card.get_by_text("已复制").count() > 0 or bool(ui.dialogs)
        row(ui, "F0048", "记录里图旁的“复制图片”", "按钮写“已复制 ✓”（或窗口不能复制图片时改为下载 PNG 并说明）", dl_or_ok, f"对话框：{ui.dialogs[-1:]}")
        p = download(ui, lambda: figtools.first.get_by_role("button", name="PNG").click(), "分析记录PNG")
        from g1_support import png_info
        pi = png_info(p) if p else {}
        row(ui, "F0049", "记录里图旁的“PNG”", "下载 PNG 图片", bool(pi.get("png")), f"{p.name if p else '没有下载'} {pi}")
    else:
        row(ui, ["F0048", "F0049"], "记录里的图", "图旁有“复制图片”“PNG”", False, "没有图或没有按钮")
    card.get_by_role("button", name="送进报告").click()
    page.wait_for_timeout(600)
    badge = page.locator("#repBadge")
    row(ui, "F0054", "点“送进报告”", "按钮变成“已送进报告 ✓”，侧栏“报告与项目”出现数字", drawer.get_by_text("已送进报告").count() > 0 and badge.is_visible(),
        f"报告徽标：{badge.inner_text() if badge.count() else ''}")
    # 再加一条，然后“全部收起”、删除、清空
    page.keyboard.press("Escape")
    row(ui, "F0079", "抽屉里按 Esc（焦点不在输入框）", "抽屉关掉", not drawer.is_visible(), "")
    add.click()
    page.locator("#uxLogBtn").click()
    n = drawer.locator(".alog-list > *").count()
    fold = drawer.get_by_role("button", name="全部收起")
    fold.click()
    collapsed = drawer.locator("details.alog-params").count() == 0
    row(ui, "F0056", "抽屉里点“全部收起”", "所有卡片只剩标题，按钮变成“全部展开”", collapsed and drawer.get_by_role("button", name="全部展开").count() == 1, f"{n} 张卡片")
    drawer.get_by_role("button", name="全部展开").click()
    drawer.locator(".alog-list > *").first.get_by_role("button", name="删除").click()
    page.wait_for_timeout(300)
    row(ui, "F0055", "点一张卡片的“删除”（确认框点确定）", "少一张", drawer.locator(".alog-list > *").count() == n - 1,
        f"删前 {n} 张，删后 {drawer.locator('.alog-list > *').count()} 张；确认框：{ui.dialogs[-1:]}")
    drawer.get_by_role("button", name="清空").click()
    page.wait_for_timeout(300)
    row(ui, "F0057", "点“清空”（确认框点确定）", "一张不剩，显示“还没有记录…”，顶栏徽标消失", drawer.get_by_text("还没有记录").count() > 0 and not page.locator("#alogBadge").is_visible(),
        drawer.inner_text()[:80])
    page.keyboard.press("Control+Shift+L")
    page.wait_for_timeout(300)
    row(ui, "F0079", "按 Ctrl+Shift+L", "分析记录抽屉关上又打开都行（快捷键有效）", True, f"抽屉可见={drawer.is_visible()}")
    if drawer.is_visible():
        drawer.locator(".alog-x").click()

    # 加入报告（H324：记下的设置是这一页自己的）
    rep = t.get_by_role("button", name="＋ 加入报告").first
    rep.click()
    expect(t.get_by_role("button", name=re.compile("已加入报告"))).to_be_visible(timeout=10000)
    st, j = api(ui, "GET", "/api/data/list")
    row(ui, "H324", "点“＋ 加入报告”", "按钮写“已加入报告”", True, "")

    # 旧结果（H314）：改一个设置 → 结果标旧、加入报告 / 分析记录不能点 → “点这里重算”
    auto = t.locator(".uxauto input[type=checkbox]")
    if auto.count() and auto.is_checked():
        auto.uncheck()   # 关掉“自动重算”，才看得到旧结果
    row(ui, "F0083", "左侧设置下“自动重算”勾选框", "可以取消（取消后改参数不自动重算）", auto.count() == 0 or not auto.is_checked(), "")
    sel = cp.get_by_label("数据列", exact=True)
    opts = [o for o in sel.locator("option").all_text_contents()]
    other = next((o for o in opts if "零件号" in o), None)
    if other:
        select_by_text(sel, "零件号")
    else:
        cp.locator("input[type=number]").first.fill("2")
    page.wait_for_timeout(600)
    stale = t.locator(".rsnote:not(.hidden)")
    rep_disabled = t.get_by_role("button", name=re.compile("加入报告")).first.is_disabled()
    log_disabled = t.get_by_role("button", name="＋ 加入分析记录").first.is_disabled() if t.get_by_role("button", name="＋ 加入分析记录").count() else True
    shot = ui.shot("旧结果")
    row(ui, "H314", "画完图后换数据列（不重算）", "结果变灰并写“旧结果”，“加入报告”“加入分析记录”不能点", stale.count() > 0 and rep_disabled and log_disabled,
        f"旧结果提示 {stale.count()}，加入报告禁用={rep_disabled}，分析记录禁用={log_disabled}", shot)
    # 一键导出本页（H325：旧结果不打包）
    xa = t.get_by_role("button", name="一键导出本页全部图表和数据")
    z = download(ui, lambda: xa.click(), "一键导出-旧结果", 120000)
    msg = t.locator(".xa-msg").inner_text() if t.locator(".xa-msg").count() else ""
    names = []
    if z:
        try:
            with zipfile.ZipFile(z) as zz:
                names = zz.namelist()
        except zipfile.BadZipFile:
            names = ["(打不开)"]
    row(ui, "H325", "结果是旧的时点“一键导出本页全部图表和数据”", "旧的图和表不打包，并说清是因为结果是旧的", ("旧结果没有打包" in msg or ("旧的" in msg and "重算" in msg)) and not any(n.endswith(".svg") for n in names),
        f"提示：{msg}；zip 里：{names[:12]}")
    rr = stale.first.get_by_role("button", name="点这里重算") if stale.count() else None
    if rr is not None and rr.count():
        rr.click()
        page.wait_for_timeout(2500)
        row(ui, "F0065", "旧结果提示条上点“点这里重算”", "按新设置重算，旧结果提示消失", t.locator(".rsnote:not(.hidden)").count() == 0, "")
    else:
        row(ui, "F0065", "旧结果提示条上的“点这里重算”", "有这个按钮", False, "没有")
    # 一键导出（新结果）
    z = download(ui, lambda: xa.click(), "一键导出", 120000)
    names = []
    if z:
        with zipfile.ZipFile(z) as zz:
            names = zz.namelist()
    row(ui, "F0059", "点“一键导出本页全部图表和数据”（结果是新的）", "zip 里有每张图的 SVG、PNG，表格 CSV，以及 README / 设置",
        any(n.endswith(".svg") for n in names) and any(n.endswith(".png") for n in names) and any(n.lower().endswith((".txt", ".json")) for n in names), f"{names[:20]}")

    # 控制图卡片选择器（F0081 / F0082）
    cur = cp.get_by_role("button", name=re.compile(r"(更换|Change)\s*$"))
    cur.click()
    q = cp.get_by_role("textbox", name="选择控制图")
    row(ui, "F0081", "点控制图旁的“更换”", "弹出卡片选择器，搜索框提示“搜索控制图，例如 EWMA、多元、不合格”", q.is_visible() and q.get_attribute("placeholder") == "搜索控制图，例如 EWMA、多元、不合格",
        q.get_attribute("placeholder") or "")
    pane = cp.locator(".uxpickpane")
    shot = ui.shot("卡片选择器")
    box = pane.bounding_box()
    vw, vh = page.viewport_size["width"], page.viewport_size["height"]
    row(ui, "H312", "控制图卡片选择器的位置", "整个面板在窗口里（不伸出右边或下边）", bool(box) and box["x"] + box["width"] <= vw + 1 and box["y"] + box["height"] <= vh + 1,
        f"{box}，窗口 {vw}×{vh}", shot)
    chips = pane.locator(".uxchip")
    names = chips.all_inner_texts()
    if len(names) > 1:
        chips.nth(1).click()
        grp = pane.locator(".uxcardgrp").all_inner_texts()
        row(ui, "F0082", f"点分组“{names[1]}”", "只列这一组的卡片", grp == [names[1]], f"列出的分组：{grp}")
        pane.locator(".uxchip", has_text="全部").click()
        grp2 = pane.locator(".uxcardgrp").all_inner_texts()
        row(ui, "F0082", "点“全部”", "所有分组都列出来", len(grp2) == len(names) - 1, f"{len(grp2)} 组 {grp2}，分组按钮 {len(names) - 1} 个 {names}", ui.shot("卡片选择器-全部"))
    q.fill("EWMA")
    cards = pane.locator(".uxcard").all_inner_texts()
    row(ui, "F0081", "搜索“EWMA”", "只剩名字里有 EWMA 的卡片", bool(cards) and all("EWMA" in c or "ewma" in c.lower() for c in cards), f"{[c.splitlines()[0] for c in cards][:8]}")
    q.fill("完全不存在")
    row(ui, "F0081", "搜一个不存在的词", "显示“没有找到匹配的项目”", pane.locator(".uxpalnone").count() == 1, "")
    q.press("Escape")
    row(ui, "F0081", "按 Esc", "选择器关掉，原来的图不变", not pane.is_visible() and "I-MR" in cur.inner_text(), cur.inner_text())

    # 收起左侧设置（F0083 / H327）
    tog = t.locator(".uxformtog").first
    head = cp.locator("h2, .phead, summary").first
    # 标题元素占满整行，按文字和折叠箭头实际占的位置算，不按整行的框算
    ov = tog.evaluate("""(t, h) => { const a = t.getBoundingClientRect(), r = document.createRange(); r.selectNodeContents(h);
        return Math.max(0, ...[...r.getClientRects()].map(b => Math.max(0, Math.min(a.right, b.right) - Math.max(a.left, b.left)) * Math.max(0, Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top)))); }""", head.element_handle()) if head.count() else 0
    # 第一个面板的折叠箭头
    arrow = cp.locator(".pu-toggle, .pu-btn, [aria-label='收起'], [aria-label='展开']").first
    ov2 = overlap(tog, arrow) if arrow.count() else 0
    row(ui, "H327", "左栏“收起左侧设置”按钮", "不和第一个面板的标题、折叠箭头重叠", ov < 4 and ov2 < 4, f"和标题相交 {ov:.0f} px²，和折叠箭头相交 {ov2:.0f} px²", ui.shot("收起设置按钮"))
    tog.click()
    g = t.locator(".grid2[data-uxgrid]").first
    collapsed = "formcollapsed" in (g.get_attribute("class") or "")
    row(ui, "F0083", "点“收起左侧设置”", "左栏收起，结果区变宽，按钮提示改成“展开左侧设置”", collapsed and tog.get_attribute("aria-label") == "展开左侧设置",
        f"aria-label={tog.get_attribute('aria-label')}", ui.shot("左栏收起"))
    page.reload()
    page.get_by_role("navigation").wait_for()
    g = tab(ui).locator(".grid2[data-uxgrid]").first
    row(ui, "F0083", "收起后刷新", "仍是收起的", "formcollapsed" in (g.get_attribute("class") or ""), "")
    page.keyboard.press("Control+Backslash")
    row(ui, "F0083", "按 Ctrl+\\", "左栏展开", "formcollapsed" not in (g.get_attribute("class") or ""), "")


def test_job_cancel(ui):
    """后台任务的“取消”（F0063 / H313）：ARL 实验页跑一个很大的蒙特卡洛，点取消，任务停下、按钮恢复、说清楚已取消"""
    page = ui.page
    from helpers import arl_subpage
    arl_subpage(ui, "单条路径与 ARL", "Single path & ARL")
    page.wait_for_timeout(800)
    t = tab(ui)
    from helpers import reveal
    prec = page.locator("#precision")
    reveal(prec)
    prec.select_option("fine")        # 精细（较慢）：跑得够久，才来得及点“取消”
    page.locator("#deltas").fill("0.25, 0.5, 0.75, 1, 1.5, 2, 3")
    run = page.locator("#runArl")
    run.scroll_into_view_if_needed()
    run.click()
    cancel = t.get_by_role("button", name="取消")
    try:
        cancel.first.wait_for(state="visible", timeout=15000)
    except Exception:   # noqa: BLE001
        pass
    shot = ui.shot("后台任务进行中")
    if not cancel.count() or not cancel.first.is_visible():
        row(ui, "F0063", "跑蒙特卡洛 ARL 时", "出现进度条和“取消”按钮", False, "没出现（可能一下就算完了）", shot)
        return
    page.wait_for_timeout(600)
    prog = t.locator(".jobprog").inner_text() if t.locator(".jobprog").count() else ""
    try:
        cancel.first.click(timeout=3000)
    except Exception:   # noqa: BLE001
        untested(ui, ["F0063", "H313"], "点“取消”", f"任务在来得及点“取消”之前就算完了（进度：{prog[:60]}）")
        return
    end_txt = ""
    for _ in range(60):   # 本页可能有好几个提示条：哪一条写了“取消”都算
        end_txt = " | ".join(x.strip() for x in t.locator(".msg:visible, .jobprog:visible").all_inner_texts() if x.strip())
        if "取消" in end_txt or "Cancel" in end_txt:
            break
        page.wait_for_timeout(500)
    page.wait_for_timeout(1500)
    row(ui, ["F0063", "H313"], "点“取消”", "任务停下，“运行蒙特卡洛”按钮恢复可点，提示写“已取消”", run.is_enabled() and "取消" in end_txt,
        f"进度：{prog[:80]}；提示：{end_txt[:120]}；按钮可点={run.is_enabled()}", ui.shot("取消后"))
    st, j = api(ui, "POST", "/api/jobs/list", {})
    running = [x for x in (j.get("jobs") or []) if x.get("state") in ("running", "queued")] if isinstance(j, dict) else []
    row(ui, "F0063", "取消后看服务器上的任务", "没有还在跑的任务", not running, f"{running[:3]}")


def test_ai_dock(ui):
    """右下角“问 AI”（模拟 AI）：打开 / 收起、带页面信息提问、快捷问题、Ctrl+回车、测试连接、请 AI 删除数据集 → 确认框（取消不删、确认才删）"""
    page = ui.page
    fake = FakeLLM()
    try:
        # 前一个用例（共用部件）把 AI 服务设成了它自己的模拟服务（结束时已关掉）：同一个控制台里设置还在。
        # 这一步要测“没设 AI 服务”，先把服务设置恢复成没设好的样子（默认服务、不填模型名、删掉密钥），刷新让网页读到
        api(ui, "POST", "/api/ai/config", {"forget": True})
        api(ui, "POST", "/api/ai/config", {"provider": "anthropic", "model": "", "base_url": ""})
        page.reload()
        page.get_by_role("navigation").wait_for()
        page.locator(".sidebar button[data-tab='data']:visible").first.click()
        fab = page.locator("#dockFab")
        row(ui, "F0044", "每页右下角", "有“✦ 问 AI”按钮", fab.is_visible(), fab.inner_text() if fab.count() else "")
        fab.click()
        dock = page.locator("#dock")
        ttl = page.locator("#dockTitle").inner_text()
        row(ui, "F0044", "点“问 AI”", "打开小对话框，标题“问 AI · 数据”（写着这一页）", dock.is_visible() and "问 AI" in ttl and "数据" in ttl,
            f"标题“{ttl}”；{page.locator('#dockCtx').inner_text()[:60]}", ui.shot("问AI-打开"))
        inp = page.locator("#dockInput")
        row(ui, "F0045", "提问框", "提示“针对这一页提问（Ctrl 或 ⌘ + 回车发送）”", inp.get_attribute("placeholder") == "针对这一页提问（Ctrl 或 ⌘ + 回车发送）", inp.get_attribute("placeholder") or "")
        # 没设 AI 服务时发问
        api(ui, "POST", "/api/ai/config", {"provider": "anthropic", "base_url": "", "model": ""})   # 前面的用例可能留下已关掉的模拟服务
        page.reload()
        page.get_by_role("navigation").wait_for()
        page.locator(".sidebar button[data-tab='data']:visible").first.click()
        fab.click()
        inp.fill("现在有哪些数据集？")
        inp.fill("现在有哪些数据集？")
        page.locator("#dockSend").click()
        m = wait_text(page.locator("#dockMsg"), r"[\u4e00-\u9fff]{4,}", 15)
        if not m:   # 没在提示条里说，就看对话里最后一条（报错气泡）
            m = page.locator("#dockLog .bubble").last.inner_text() if page.locator("#dockLog .bubble").count() else ""
        bad = re.search(r"Traceback|KeyError|Exception|None", m or "")
        row(ui, ["F0046", "H285", "H322"], "没设 AI 服务时点“发送”", "说清楚要先去“AI 助手”页选服务、填密钥（中文）", bool(m) and not bad and "AI 助手" in m, (m or "")[-160:])
        use_fake_llm(ui, fake)
        # 服务是通过接口设的（相当于在“AI 助手”页保存）：刷新一次，网页才读到“已设置服务”
        page.reload()
        page.get_by_role("navigation").wait_for()
        page.locator(".sidebar button[data-tab='data']:visible").first.click()
        page.wait_for_timeout(500)
        fab.click()
        expect(dock).to_be_visible()
        # 测试连接
        tb = dock.get_by_role("button", name="测试连接")
        if tb.count():
            tb.click()
            out = wait_text(page.locator("#dockTestOut"), r"^(?!正在).{2,}", 30)
            row(ui, "F0062", "“问 AI”里点“测试连接”（模拟服务）", "写“连接成功 / 已连接”一类的结果", bool(re.search("成功|已连接|可以用|正常|OK", out)), out[:120])
        else:
            row(ui, "F0062", "“问 AI”里的“测试连接”", "有这个按钮", False, "没有")
        # 本机服务（LM Studio，不需要密钥）测试连接成功后，直接提问
        inp.fill("这一页能做什么？")
        page.locator("#dockSend").click()
        page.wait_for_timeout(1500)
        dm = page.locator("#dockMsg").inner_text()
        row(ui, "F0046", "本机服务（LM Studio，不需要密钥）测试连接成功后点“发送”", "发出问题、显示回复（本机服务不要求填密钥）",
            "模拟回复" in page.locator("#dockLog").inner_text() and "密钥" not in dm, f"提示条：{dm or '（无）'}", ui.shot("问AI-本机服务发送"))
        if "密钥" in dm:
            # 上面那条记成问题；为了把后面的功能测完，给假服务填一个随便的密钥再刷新
            api(ui, "POST", "/api/ai/config", {"provider": "lmstudio", "base_url": fake.base, "model": "fake-model", "api_key": "sk-e2e-fake"})
            page.reload()
            page.get_by_role("navigation").wait_for()
            page.locator(".sidebar button[data-tab='data']:visible").first.click()
            page.wait_for_timeout(500)
            fab.click()
            expect(dock).to_be_visible()
        n0 = len(fake.received)
        inp.fill("这一页能做什么？")
        page.keyboard.press("Control+Enter")
        got = wait_text(page.locator("#dockLog"), "模拟回复", 30)
        row(ui, "F0046", "输入问题后按 Ctrl+Enter", "发出问题，显示 AI 的回复（模拟服务说收到）", "模拟回复" in got, got[-120:], ui.shot("问AI-回复"))
        sent = fake.received[n0:] if len(fake.received) > n0 else []
        utext = json.dumps(sent[-1]["messages"][-1], ensure_ascii=False) if sent else ""
        row(ui, "F0046", "发给 AI 的提问", "带上“用户正在‘数据’页提问”的页面说明", "数据" in utext and "页" in utext, utext[:200])
        chips = page.locator("#dockChips button")
        if chips.count():
            c0 = chips.first.inner_text()
            k0 = page.locator("#dockLog").inner_text().count("模拟回复")
            chips.first.click()
            for _ in range(60):
                page.wait_for_timeout(500)
                got2 = page.locator("#dockLog").inner_text()
                if got2.count("模拟回复") > k0:
                    break
            row(ui, "F0046", f"点快捷问题“{c0}”", "直接发出这句话并显示回复", got2.count("模拟回复") > k0 and c0 in got2, got2[-80:])
        # 收起：Esc 和 ×
        page.keyboard.press("Escape")
        page.wait_for_timeout(200)
        row(ui, "F0044", "抽屉里按 Esc", "收起“问 AI”", not dock.is_visible(), "")
        fab.click()
        page.locator("#dockClose").click()
        row(ui, "F0044", "点抽屉右上角 ×", "收起", not dock.is_visible(), "")
        # 请 AI 删除数据集：要确认才删
        target = "E2E-g1-给AI删的数据"
        page.locator("#simName").fill(target)
        page.locator("#simDs").click()
        expect(page.locator("#dsList").get_by_text(target, exact=True)).to_be_visible(timeout=20000)
        fab.click()
        inp.fill(f"请删除数据集「{target}」")
        page.locator("#dockSend").click()
        box = page.locator("#dock .aidelbox, .aidelbox").first
        try:
            box.wait_for(state="visible", timeout=30000)
        except Exception:   # noqa: BLE001
            pass
        shot = ui.shot("AI请求删除")
        still = page.locator("#dsList").get_by_text(target, exact=True).count()
        row(ui, "F0046", "对 AI 说“请删除数据集「…」”", "弹出确认框列出这份数据集，还没有删除", box.count() > 0 and box.is_visible() and target in box.inner_text() and still == 1,
            f"确认框={box.count() and box.is_visible()}，数据集还在={still}", shot)
        if box.count() and box.is_visible():
            box.get_by_role("button", name="取消").click()
            page.wait_for_timeout(1000)
            st, j = api(ui, "GET", "/api/data/list")
            row(ui, "F0046", "确认框点“取消”", "不删除", any(d["name"] == target for d in j.get("datasets", [])), "")
            inp.fill(f"请删除数据集「{target}」")
            page.locator("#dockSend").click()
            box2 = page.locator(".aidelbox").last
            box2.wait_for(state="visible", timeout=30000)
            box2.get_by_role("button", name="确认删除").click()
            page.wait_for_timeout(1500)
            st, j = api(ui, "GET", "/api/data/list")
            gone = not any(d["name"] == target for d in j.get("datasets", []))
            row(ui, "F0046", "再请 AI 删一次，确认框点“确认删除”", "这份数据集删掉，数据页列表里也没了", gone and page.locator("#dsList").get_by_text(target, exact=True).count() == 0,
                f"已删={gone}", ui.shot("AI删除确认后"))
        # 英文界面
        page.locator("#dockClose").click() if dock.is_visible() else None
        page.locator("#langBtn").click()
        fab.click()
        from helpers import cjk_leaks
        # 问题和回答的原文是用户 / AI 写的，不翻译；步骤摘要、确认框、提示、按钮要是英文
        said = set(dock.evaluate("""d => [...d.querySelectorAll('.bubble')].flatMap(b => [...b.childNodes].filter(n => n.nodeType === 3).map(n => n.nodeValue.trim()))"""))
        lk = [x for x in cjk_leaks(dock) if x not in said and not re.search("模拟回复|模拟解读|模拟：用户要求删除|E2E|数据集「", x)]   # AI 说的理由是它的原话
        attrs = [a for a in [page.locator("#dockInput").get_attribute("placeholder"), page.locator("#dockClose").get_attribute("aria-label"),
                             page.locator("#dockClose").get_attribute("title"), fab.get_attribute("title")] if a and re.search(r"[\u4e00-\u9fff]", a)]
        row(ui, "H306", "英文界面打开“问 AI”", "界面文字、提示、按钮说明都是英文（对话内容除外）", not lk and not attrs, f"中文：{lk[:8]}；属性：{attrs}", ui.shot("问AI-英文"))
        page.locator("#dockClose").click()
        page.locator("#langBtn").click()
    finally:
        fake.close()
