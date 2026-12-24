"""g1 · 首页：每张卡片、每个模块按钮、工具箱、最近、统计数字、左上角标题；中英文；三种窗口宽度。

覆盖：功能清单 F0033、F0085–F0125；历史问题 H001、H002（模块引导卡片）、H305（页面跳转顺序）。
每一步的结果用 g1_support.row() 记到 <E2E_OUT>/g1/<用例名>.json（行号 → 状态）。
"""
from __future__ import annotations

import re

import pytest
from playwright.sync_api import expect

from conftest import open_ui
from g1_support import api, crumb, g1rec, g1_val400_final, in_viewport, overlap, row, visible_tab_id, h_overflow, untested  # noqa: F401
from helpers import cjk_leaks

# “全部功能（按类别）”里的卡片（F0086–F0109）：卡片名 → (该打开的页面, 跳过去后该滚到的元素 / 该选中的分析 / 控制图)
# 期望写的是“这张卡片说的功能在哪一页”，按控制台各页的标题判断，不是照抄代码
CATS = [
    ("F0086", "单条路径演示", "tab-sim", {"focus": "runPath"}),
    ("F0087", "蒙特卡洛 ARL 比较", "tab-sim", {"focus": "runArl"}),
    ("F0088", "生成模拟数据集", "tab-data", {"focus": "simDs"}),
    ("F0089", "导入 CSV / Excel", "tab-data", {"focus": "file"}),
    ("F0090", "数据整理", "tab-data", {"focus": "dsList"}),
    ("F0091", "正态性检验", "tab-analysis", {"kind": "normality"}),
    ("F0092", "假设检验", "tab-analysis", {"kind": "test"}),
    ("F0093", "过程能力分析", "tab-analysis", {"kind": "capability"}),
    ("F0094", "控制图库", "tab-sim", {"focus": "charts"}),
    ("F0095", "经典质量控制图", "tab-cc", {"cc": "xbar_r"}),
    ("F0096", "运行图与帕累托图", "tab-cc", {"cc": "run"}),
    ("F0097", "多图对比与故障定位", "tab-cmp", {}),
    ("F0098", "预测模型", "tab-forecast", {}),
    ("F0099", "优化设计控制图", "tab-opt", {}),
    ("F0100", "多元与测量系统", "tab-msa", {}),
    ("F0101", "可解释报警", "tab-alarm", {}),
    ("F0102", "AI 助手", "tab-ai", {}),
    ("F0103", "分步教程", "tab-help", {}),
    ("F0104", "一键流程", "tab-flow", {}),
    ("F0105", "一键报告与项目复现", "tab-report", {}),
    ("F0106", "流程图与技术路线图", "tab-diagram", {}),
    ("F0107", "导出整个项目", "tab-project", {}),
    ("F0108", "使用指南", "tab-guide", {}),
    ("F0109", "研究笔记本", "tab-notebook", {}),
]
# 五个研究模块卡片里的按钮（F0110–F0125）
MODS = [
    ("F0110", "数据中心", "导入 CSV / Excel", "tab-data", {"focus": "importPanel"}),
    ("F0111", "数据中心", "生成模拟数据", "tab-data", {"focus": "simDs"}),
    ("F0112", "数据中心", "设计因果数据集", "tab-causal", {}),
    ("F0113", "方法设计", "定义新统计量", "tab-method", {}),
    ("F0114", "方法设计", "质量控制图", "tab-cc", {}),
    ("F0115", "方法设计", "优化设计", "tab-opt", {}),
    ("F0116", "仿真实验", "模拟与 ARL", "tab-sim", {}),
    ("F0117", "仿真实验", "ARL₀ 校准与偏移扫描", "tab-sweep", {}),
    ("F0118", "仿真实验", "多图对比与故障定位", "tab-cmp", {}),
    ("F0119", "案例应用", "真实数据集", "tab-cases", {}),
    ("F0120", "案例应用", "统计分析", "tab-analysis", {}),
    ("F0121", "案例应用", "可解释报警", "tab-alarm", {}),
    ("F0122", "案例应用", "多元与测量系统", "tab-msa", {}),
    ("F0123", "项目导出", "导出项目", "tab-project", {}),
    ("F0124", "项目导出", "论文初稿", "tab-paper", {}),
    ("F0125", "项目导出", "报告与项目", "tab-report", {}),
]


def _home(ui):
    if ui.page.locator("#importModal").is_visible():   # “导入 CSV / Excel”会打开导入框：先按 Esc 关掉
        ui.page.keyboard.press("Escape")
    ui.page.locator("#crumbHome").click()
    expect(ui.page.locator("#tab-home")).to_be_visible()


def _check_target(ui, ids, label, tab_id, extra):
    page = ui.page
    page.wait_for_timeout(900)   # 卡片点完会平滑滚动到目标元素
    got = visible_tab_id(ui)
    ok = got == tab_id
    actual = f"打开了 {got}（顶栏：{crumb(ui)}）"
    if ok and extra.get("focus"):
        t = page.locator("#" + extra["focus"])
        if not t.count():
            ok, actual = False, actual + f"；页面上没有 #{extra['focus']}"
        else:
            vis = t.first.is_visible() and in_viewport(t.first)
            ok = ok and vis
            actual += "；目标控件" + ("在屏幕上" if vis else "不在屏幕上（没滚到或被收起）")
    if ok and extra.get("kind"):
        v = page.locator("#anKind").input_value()
        ok = v == extra["kind"]
        actual += f"；分析种类 = {v}"
    if ok and extra.get("cc"):
        v = page.locator("#ccChart").input_value()
        ok = v == extra["cc"]
        actual += f"；控制图 = {v}"
    want = f"打开 {tab_id}" + "".join(f"，{k}={v}" for k, v in extra.items())
    row(ui, ids, f"首页点“{label}”", want, ok, actual)


def test_home_cards_and_modules(ui):
    """首页：全部功能卡片、五个模块按钮、工具箱、最近、统计数字、左上角标题和品牌标志都能回到首页"""
    page = ui.page
    _home(ui)
    ui.shot("首页")
    # 统计数字（独立读接口核对：数据集个数、控制图方法个数）
    st, j = api(ui, "GET", "/api/data/list")
    st2, j2 = api(ui, "GET", "/api/methods")
    n_ds = len(j.get("datasets", [])) if st == 200 else None
    n_m = len(j2.get("methods", [])) if st2 == 200 else None
    shown_ds = (page.locator("#statDs").text_content() or "").strip()
    shown_m = (page.locator("#statCharts").text_content() or "").strip()
    row(ui, "F0085", "首页顶部“当前数据集 / 控制图方法”两个数字", f"数据集 {n_ds}、方法 {n_m}（接口里的个数）",
        shown_ds == str(n_ds) and shown_m == str(n_m), f"显示 {shown_ds}、{shown_m}")

    # F0085：全部功能（按类别）折叠区
    det = page.locator("details.allmethods")
    summ = det.locator("summary")
    summ.click()
    row(ui, "F0085", "点“全部功能（按类别）”展开", "展开后能看到各类卡片", det.evaluate("d => d.open") and page.locator("#methodCats .mcard").first.is_visible())
    n_cards = page.locator("#methodCats .mcard").count()
    row(ui, "F0085", "卡片数", f"{len(CATS)} 张（清单 F0086–F0109）", n_cards == len(CATS), f"{n_cards} 张")
    ui.shot("全部功能展开", full_page=True)
    for fid, name, tab_id, extra in CATS:
        _home(ui)
        if not det.evaluate("d => d.open"):
            summ.click()
        card = page.locator("#methodCats .mcard").filter(has=page.locator("b", has_text=re.compile("^" + re.escape(name) + "$"))).first
        if not card.count():
            row(ui, fid, f"首页点“{name}”", f"打开 {tab_id}", False, "首页没有这张卡片")
            continue
        card.scroll_into_view_if_needed()
        card.click()
        _check_target(ui, fid, name, tab_id, extra)
        if fid in ("F0095", "F0096", "F0091"):
            ui.shot(f"卡片-{name}")

    # 五个模块卡片上的按钮
    for fid, mod, name, tab_id, extra in MODS:
        _home(ui)
        card = page.locator("#homeModules .modcard, #homeModules .modidx").filter(has=page.locator(".modcardhead b, h2", has_text=re.compile("^" + re.escape(mod) + "$"))).first
        btn = card.get_by_role("button", name=name, exact=True)
        if not btn.count():
            row(ui, fid, f"首页模块“{mod}”里点“{name}”", f"打开 {tab_id}", False, "没有这个按钮")
            continue
        btn.first.click()
        _check_target(ui, fid, f"{mod} › {name}", tab_id, extra)
        if fid == "F0110":
            ui.shot("模块-导入")
    # 模块顺序（H305：页面跳转顺序乱）：首页五个模块按 1–5 排列，名字与侧栏模块一致
    _home(ui)
    mods = page.locator("#homeModules .modcardhead, #homeModules .modidx > h2").all_inner_texts()
    nums = [re.sub(r"\s+", " ", m).strip() for m in mods]
    side = [re.sub(r"\s+", "", t) for t in page.locator(".navmod .modhead").all_inner_texts()]
    ok = [re.sub(r"^\d\s*", "", n) for n in nums] == ["数据中心", "方法设计", "仿真实验", "案例应用", "项目导出"]
    row(ui, "H305", "首页五个模块的顺序和名字", "1 数据中心 → 2 方法设计 → 3 仿真实验 → 4 案例应用 → 5 项目导出，和侧栏一致",
        ok and all(any(re.sub(r"\s+", "", n) in s for s in side) for n in nums), f"首页：{nums}；侧栏：{side}")

    # 从这里开始（三个快捷入口）
    quick = [("载入示例数据", "tab-data"), ("一键 ARL 对比", "tab-sweep"), ("设计因果数据集", "tab-causal")]
    for name, tab_id in quick:
        _home(ui)
        b = page.locator("#homeQuick button").filter(has_text=name).first
        b.click()
        _check_target(ui, "F0085", f"从这里开始 › {name}", tab_id, {})

    # 工具箱一行
    _home(ui)
    tools = page.locator("#homeTools button")
    names = [t.strip() for t in tools.all_inner_texts()]
    want = {"一键流程": "tab-flow", "AI 助手": "tab-ai", "研究笔记本": "tab-notebook", "研究档案": "tab-profile", "教程": "tab-help", "使用指南": "tab-guide"}
    row(ui, "F0085", "首页“工具箱”一行的按钮", "、".join(want), sorted(names) == sorted(want), f"{names}")
    for nm, tab_id in want.items():
        _home(ui)
        b = page.locator("#homeTools button").filter(has_text=re.compile("^\\s*" + re.escape(nm) + "\\s*$")).first
        if b.count():
            b.click()
            _check_target(ui, "F0085", f"工具箱 › {nm}", tab_id, {})

    # 最近：刚打开过的页面排在最前，点了能去
    _home(ui)
    rec = page.locator("#homeRecent button")
    first = (rec.first.inner_text() if rec.count() else "").strip()
    row(ui, "F0085", "首页“最近”", "最前面是刚打开过的“使用指南”，点了能去", first.startswith("使用指南"), f"最近第一项：{first!r}，共 {rec.count()} 项")
    if rec.count():
        rec.first.click()
        row(ui, "F0085", "点“最近”第一项", "打开 tab-guide", visible_tab_id(ui) == "tab-guide", visible_tab_id(ui))

    # H001 / F0033：左上角“SPC 科研控制台”和品牌标志都回首页
    ui.page.locator("#crumbHome").click()
    row(ui, ["F0033", "H001"], "顶栏左上角点“SPC 科研控制台”", "回到首页", visible_tab_id(ui) == "tab-home", visible_tab_id(ui))
    page.locator(".sidebar button[data-tab='cc']:visible").first.click()
    page.locator("#brandHome").click()
    row(ui, "H001", "点侧栏左上角品牌标志“SPC 科研控制台”", "回到首页", visible_tab_id(ui) == "tab-home", visible_tab_id(ui))
    page.locator(".sidebar button[data-tab='cc']:visible").first.click()
    page.locator("#brandHome").focus()
    page.keyboard.press("Enter")
    row(ui, "H001", "键盘：品牌标志获得焦点后按 Enter", "回到首页（它写了 role=button）", visible_tab_id(ui) == "tab-home", visible_tab_id(ui))
    # 刷新后网址里的 #页面 保留
    page.locator(".sidebar button[data-tab='causal']:visible").first.click()
    page.reload()
    page.get_by_role("navigation").wait_for()
    page.wait_for_timeout(500)
    row(ui, "F0085", "在“因果数据集”页刷新", "还在“因果数据集”页", visible_tab_id(ui) == "tab-causal", visible_tab_id(ui))


@pytest.mark.parametrize("width", [1440, 1000, 760])
def test_home_layout_widths(ui, width):
    """首页在 1440 / 1000 / 760 像素宽时：模块卡片不是一整列（宽屏）、不横向溢出、顶栏按钮不伸出窗口"""
    page = ui.page
    page.set_viewport_size({"width": width, "height": 900})
    page.locator("#crumbHome").click()
    page.wait_for_timeout(400)
    shot = ui.shot(f"首页-{width}", full_page=True)
    tops = page.locator("#homeModules .modcard, #homeModules .modidx").evaluate_all("els => els.map(e => Math.round(e.getBoundingClientRect().top))")
    cols = max((tops.count(t) for t in set(tops)), default=0)
    if width >= 1000:
        row(ui, "H001", f"{width}px：五个模块卡片", "至少两张并排（不是一整列排下来）", cols >= 2, f"同一行最多 {cols} 张；各卡片上沿 {tops}", shot)
    ov = h_overflow(ui)
    row(ui, "H001", f"{width}px：首页横向溢出", "页面不出现横向滚动", ov <= 1, f"多出 {ov} px", shot)
    off = page.evaluate("""() => [...document.querySelectorAll('.topactions > *')].filter(e => { const r = e.getBoundingClientRect();
        return r.width && (r.right > innerWidth + 1); }).map(e => (e.textContent || '').trim().slice(0, 20))""")
    row(ui, ["H329", "H310"], f"{width}px：顶栏按钮", "都在窗口里，没有伸出右边", not off, f"伸出窗口的：{off}", shot)
    # 顶栏按钮之间不互相重叠
    boxes = page.evaluate("""() => [...document.querySelectorAll('.topactions > *')].map(e => { const r = e.getBoundingClientRect();
        return [ (e.textContent||'').trim().slice(0,12), r.left, r.top, r.right, r.bottom, r.width > 0 && getComputedStyle(e).display !== 'none' ]; })""")
    clash = []
    vis = [b for b in boxes if b[5]]
    for i in range(len(vis)):
        for k in range(i + 1, len(vis)):
            a, b = vis[i], vis[k]
            w = min(a[3], b[3]) - max(a[1], b[1])
            h = min(a[4], b[4]) - max(a[2], b[2])
            if w > 2 and h > 2:
                clash.append(f"{a[0]} × {b[0]}")
    row(ui, ["H310", "H312"], f"{width}px：顶栏按钮互不重叠", "没有重叠", not clash, f"重叠：{clash}", shot)


def test_home_english(ui):
    """英文界面：首页卡片、模块、工具箱、最近的文字都是英文；卡片照样能跳到对应页面"""
    page = ui.page
    page.locator("#langBtn").click()
    page.wait_for_timeout(500)
    page.locator("#crumbHome").click()
    page.locator("details.allmethods summary").click()
    shot = ui.shot("首页-英文", full_page=True)
    leaks = cjk_leaks(page.locator("#tab-home"))
    row(ui, ["F0085", "H306"], "英文界面：首页可见文字", "没有中文残留", not leaks, f"还有中文：{leaks[:12]}", shot)
    # 顶栏、侧栏
    # 语言按钮在英文界面写“中文”（切回中文用），这是对的，不算残留
    leaks2 = [x for x in cjk_leaks(page.locator(".topbar")) + cjk_leaks(page.locator(".sidebar")) if x.strip() != "中文"]
    row(ui, "H306", "英文界面：顶栏和侧栏可见文字", "没有中文残留", not leaks2, f"还有中文：{leaks2[:12]}", shot)
    attrs = page.evaluate("""() => [...document.querySelectorAll('.topbar [title], .topbar [aria-label], .sidebar [title], .sidebar [aria-label], #tab-home [title], #tab-home [aria-label], #tab-home [placeholder]')]
        .flatMap(e => ['title','aria-label','placeholder'].map(a => e.getAttribute(a) || '')).filter(t => /[\\u4e00-\\u9fff]/.test(t))""")
    row(ui, "H306", "英文界面：首页、顶栏、侧栏的 title / aria-label / placeholder", "没有中文", not attrs, f"{attrs[:12]}", shot)
    # 英文界面里点一张卡片照样能跳
    card = page.locator("#methodCats .mcard").nth(5)
    card.click()
    page.wait_for_timeout(600)
    row(ui, "F0091", "英文界面：点第 6 张卡片（正态性检验）", "打开统计分析页并选正态性检验",
        visible_tab_id(ui) == "tab-analysis" and page.locator("#anKind").input_value() == "normality",
        f"{visible_tab_id(ui)} / {page.locator('#anKind').input_value()}")
    # 切回中文
    page.locator("#langBtn").click()
    page.wait_for_timeout(500)
    page.locator("#crumbHome").click()
    t = page.locator("#tab-home h3").first.inner_text()
    row(ui, "H306", "英文切回中文", "首页标题又是中文（“从这里开始”）", bool(re.search("从这里开始|最近", t)), t)
    page.reload()
    page.get_by_role("navigation").wait_for()
    t2 = (page.locator("#langBtn").text_content() or "").strip()
    row(ui, "H306", "切回中文后刷新", "仍是中文界面（语言按钮写 English）", t2 == "English", f"语言按钮：{t2}")


def test_module_guide_card(browser, console):
    """H002：第一次打开数据页的“数据中心模块入门”卡片：不盖住第一个面板的标题和折叠箭头，能翻页、关闭、不再提示"""
    from conftest import Ui, _attach, _update_prompt, login   # 不用通用夹具：这里要让引导卡片出现
    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, accept_downloads=True, locale="zh-CN")
    ctx.add_init_script("try{localStorage.setItem('spc-tour-done','true')}catch(e){}")
    page = ctx.new_page()
    ui = Ui(page, ctx, console, "zh", "test_module_guide_card")
    _attach(ui, page)
    _update_prompt(ui)
    try:
        login(ui)
        page.locator(".sidebar button[data-tab='data']:visible").first.click()
        card = page.locator(".coachwrap .coachmark")
        try:
            card.wait_for(state="visible", timeout=8000)
        except Exception:   # noqa: BLE001
            pass
        shot = ui.shot("模块引导-数据")
        if not card.count():
            row(ui, "H002", "第一次打开数据页", "标题下面出现“数据中心模块入门”卡片", False, "没出现", shot)
        else:
            first_panel_head = page.locator("#tab-data details.dp-sec").first.locator("summary")
            ov = overlap(card, first_panel_head)
            row(ui, "H002", "模块引导卡片的位置", "不盖住第一个面板“生成模拟数据”的标题和折叠箭头", ov < 4, f"相交面积 {ov:.0f} px²", shot)
            role = card.get_attribute("role")
            row(ui, "H002", "模块引导卡片的 role", "不是假的模态对话框（role=region 或不写 dialog）", role != "dialog", f"role={role}")
            txt = card.inner_text()
            # 数据页的生成器现在默认用自己的设置（H013），但“过程”里仍有“沿用‘模拟与 ARL’页的过程”这一项，
            # 所以卡片说“或按‘模拟与 ARL’页的设置生成”不算错：只记录文字
            row(ui, "H002", "（记录）卡片第 1 步文字", "说清数据页能导入、能生成模拟数据", "导入" in txt and "生成" in txt, txt[:160])
            card.get_by_role("button", name="下一步").click()
            row(ui, "H002", "卡片上点“下一步”", "显示 2 / 4", "2 / 4" in card.inner_text(), card.inner_text()[:60])
            card.get_by_role("button", name="上一步").click()
            row(ui, "H002", "卡片上点“上一步”", "回到 1 / 4", "1 / 4" in card.inner_text(), card.inner_text()[:60])
            page.keyboard.press("Escape")
            page.wait_for_timeout(300)
            row(ui, "H002", "按 Esc", "卡片关掉", page.locator(".coachwrap").count() == 0, f"还剩 {page.locator('.coachwrap').count()} 张")
            # 因果数据集同属数据中心：不该再弹一次
            page.locator(".sidebar button[data-tab='causal']:visible").first.click()
            page.wait_for_timeout(800)
            row(ui, "H002", "看过数据中心的卡片后再开“因果数据集”", "同一模块不再弹卡片", page.locator(".coachwrap").count() == 0,
                f"卡片 {page.locator('.coachwrap').count()} 张")
            # 方法设计模块：出现后点“不再提示”，以后别的模块也不弹
            page.locator(".sidebar button[data-tab='cc']:visible").first.click()
            c2 = page.locator(".coachwrap .coachmark")
            try:
                c2.wait_for(state="visible", timeout=5000)
                c2.get_by_role("button", name="不再提示").click()
            except Exception:   # noqa: BLE001
                pass
            page.locator(".sidebar button[data-tab='sim']:visible").first.click()
            page.wait_for_timeout(800)
            row(ui, "H002", "点“不再提示”后打开仿真实验模块", "不再弹任何模块卡片", page.locator(".coachwrap").count() == 0, f"{page.locator('.coachwrap').count()} 张")
    finally:
        ui.shot("结束")
        from g1_support import G1_OUT
        import json as _json
        G1_OUT.mkdir(parents=True, exist_ok=True)
        (G1_OUT / f"{ui.name}.json").write_text(_json.dumps({"nodeid": "tests_e2e/test_g1_home.py::test_module_guide_card", "name": ui.name,
            "lang": "zh", "rows": ui.__dict__.get("_g1rows", []), "checks": ui.checks, "problems": ui.problems, "shots": ui.shots,
            "notes": ui.notes, "dialogs": ui.dialogs}, ensure_ascii=False, indent=1), encoding="utf-8")
        ctx.close()
    bad = ui.checks + [f"[{p['kind']}] {p['text'][:300]}" for p in ui.problems]
    if bad:
        pytest.fail("\n".join(bad), pytrace=False)
