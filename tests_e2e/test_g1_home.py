"""g1 · 首页、当前项目、侧栏的默认样子：两个起点按钮、能拖的示意图、五个模块、全部功能、最近、左上角标题；中英文；四种窗口宽度。

覆盖：功能清单 F0033、F0085–F0125；历史问题 H001、H002（模块引导卡片）、H305（页面跳转顺序）。
首页改版后（固定的一页，不做计算），清单里原来的行按“现在怎么到达同一个功能”来测：
  F0085        首页本身：两个起点按钮、示意图、全部功能；统计数字和工具箱一行已取消，“最近”移到“当前项目”页；
  F0110–F0125  原来模块卡片里的 16 个按钮：每个模块最常用的一页从首页的模块块进，其余从侧栏进。
每一步的结果用 g1_support.row() 记到 <E2E_OUT>/g1/<用例名>.json（行号 → 状态）。
"""
from __future__ import annotations

import re

import pytest
from playwright.sync_api import expect

from conftest import open_ui
from g1_support import api, crumb, g1rec, g1_val400_final, go_page, in_viewport, overlap, row, visible_tab_id, h_overflow, untested  # noqa: F401
from helpers import cjk_leaks, side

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
# 首页五个模块块：点整块打开这个模块最常用的一页
MODS = [
    (["F0111"], "数据中心", "tab-data"),
    (["F0114"], "方法设计", "tab-cc"),
    (["F0117"], "仿真实验", "tab-sweep"),
    (["F0119"], "案例应用", "tab-cases"),
    (["F0123"], "项目导出", "tab-project"),
]
# 原来模块卡片上的其余按钮：现在从侧栏进（先展开模块，再点）
SIDE = [
    ("F0112", "causal", "设计因果数据集"), ("F0113", "method", "定义新统计量"), ("F0115", "opt", "优化设计"),
    ("F0116", "sim", "单条路径与 ARL"), ("F0118", "cmp", "多图对比与故障定位"), ("F0120", "analysis", "统计分析"),
    ("F0121", "alarm", "可解释报警"), ("F0122", "msa", "多元与测量系统"), ("F0124", "paper", "论文初稿"), ("F0125", "report", "报告与项目"),
]
MODULE_NAMES = ["数据中心", "方法设计", "仿真实验", "案例应用", "项目导出"]
COMPUTE = ("/api/compare", "/api/stats/chart")   # 首页打开时不该发的计算请求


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


def _fresh_home(ui):
    """直接在首页重新加载一遍（和刚打开软件一样）。"""
    page = ui.page
    page.goto(ui.console.base + "/#home")
    page.reload()
    page.get_by_role("navigation").wait_for(state="visible")
    page.wait_for_load_state("networkidle")
    expect(page.locator("#tab-home")).to_be_visible()


def _open_modules(ui):
    return ui.page.locator(".sidebar .navmod").evaluate_all(
        "els => els.filter(m => m.querySelector('.modhead').getAttribute('aria-expanded') === 'true').map(m => m.dataset.mod)")


def test_home_opens_without_computing(ui):
    """打开首页：不请求任何计算（/api/compare、/api/stats/chart），内容齐全；侧栏模块全部收起"""
    page = ui.page
    posts = []
    page.on("request", lambda r: posts.append(r.url.replace(ui.console.base, "")) if r.method == "POST" else None)
    _fresh_home(ui)
    page.wait_for_timeout(1500)      # 再等一会儿：以前是空闲时才发请求
    shot = ui.shot("首页", full_page=True)
    bad = [u for u in posts if u.startswith(COMPUTE)]
    row(ui, "F0085", "打开首页", "不发 /api/compare、/api/stats/chart（首页不做计算）", not bad, f"计算请求：{bad}；全部 POST：{posts}", shot)
    h1 = page.locator("#homeTitle").inner_text().strip()
    btns = [t.strip() for t in page.locator("#homeQuick button").all_inner_texts()]
    row(ui, "F0085", "首页最上面", "标题“SPC 科研控制台”，两个按钮：先用示例画一张图、导入我的数据",
        h1 == "SPC 科研控制台" and len(btns) == 2 and btns[0].startswith("先用示例画一张图") and btns[1].startswith("导入我的数据"), f"{h1}；{btns}", shot)
    hero = page.locator("#homeHero svg")
    row(ui, "F0085", "首页的示意控制图", "看得见，下面写明“不是你的数据”", hero.first.is_visible() and "不是你的数据" in page.locator("#homeHero").inner_text(),
        page.locator("#homeHero").inner_text().replace("\n", " / ")[:160], shot)
    row(ui, "F0085", "“全部功能（按类别）”", "默认收起", not page.locator("details.allmethods").evaluate("d => d.open"), "")
    opened = _open_modules(ui)
    row(ui, "F0085", "刚打开时的侧栏", "模块全部收起，只列模块名、首页和当前项目", opened == [], f"展开着的：{opened}", shot)


def test_home_same_with_and_without_data(ui):
    """首页有没有数据都一样；没有数据时点“先用示例画一张图”：载入轴径这份示例，打开质量控制图页并画出图"""
    page = ui.page
    shape = """() => [...document.querySelectorAll('#tab-home > *')].map(e => e.tagName + '#' + e.id + '.' + e.className).concat(
        [document.querySelector('#homeQuick').innerText, document.querySelector('#homeModules').innerText])"""
    _fresh_home(ui)
    with_data = page.evaluate(shape)
    st, j = api(ui, "POST", "/api/data/examples/hide_all", {})
    assert st == 200, j
    for d in j["datasets"]:
        api(ui, "POST", "/api/data/delete", {"dataset": d["id"]})
    _fresh_home(ui)
    shot = ui.shot("首页-没有数据", full_page=True)
    row(ui, "F0085", "没有任何数据时打开首页", "和有数据时是同一页", page.evaluate(shape) == with_data, "", shot)
    page.locator("#homeQuick button").filter(has_text="先用示例画一张图").click()
    expect(page.locator("#tab-cc")).to_be_visible()
    try:
        expect(page.locator("#ccOut svg").first).to_be_visible(timeout=60000)
        drawn = True
    except AssertionError:
        drawn = False
    st, j = api(ui, "GET", "/api/data/list")
    names = [d["name"] for d in j["datasets"]]
    row(ui, "F0085", "首页点“先用示例画一张图”", "打开质量控制图页，只载入“轴径”这份示例，画出控制图",
        drawn and len(names) == 1 and "轴径" in names[0], f"图={drawn}；数据：{names}", ui.shot("示例控制图"))


def test_home_slider(ui):
    """首页示意图的滑杆：拖动后文字和图一起变，数值和独立算出来的一致"""
    page = ui.page
    _fresh_home(ui)
    inp, say = page.locator("#homeDelta"), page.locator("#homeSay")
    bad = page.locator("#homeHero circle.hh-bad")
    path = page.locator("#homeHero path.hh-line")
    t0, d0 = say.inner_text(), path.get_attribute("d")
    row(ui, "F0085", "首页示意图：偏移 1.5σ（默认）", "写第 39 个点报警；图上第一个红点就是它",
        inp.input_value() == "1.5" and "39" in t0 and bad.count() >= 1, f"{inp.input_value()}；{t0}；红点 {bad.count()} 个")
    # 小旗上的字要看得清：字色和红底色的明暗对比至少 4.5 : 1，字不超出底框，也不压住别的点
    flag = page.evaluate("""() => {
      const g = document.querySelector('#homeHero .hh-flag'), t = g.querySelector('text'), r = g.querySelector('rect');
      const c = document.createElement('canvas').getContext('2d', { willReadFrequently: true });
      const lum = v => { c.fillStyle = v; c.fillRect(0, 0, 1, 1); const [a, b, d] = [...c.getImageData(0, 0, 1, 1).data].slice(0, 3).map(x => { x /= 255; return x <= .03928 ? x / 12.92 : ((x + .055) / 1.055) ** 2.4; }); return .2126 * a + .7152 * b + .0722 * d; };
      const x = lum(getComputedStyle(t).fill), y = lum(getComputedStyle(r).fill), tb = t.getBoundingClientRect(), rb = r.getBoundingClientRect();
      const hit = [...document.querySelectorAll('#homeHero circle')].filter(o => { const b = o.getBoundingClientRect(), cx = b.x + b.width / 2, cy = b.y + b.height / 2; return cx > rb.left && cx < rb.right && cy > rb.top && cy < rb.bottom; }).length;
      return { ratio: (Math.max(x, y) + .05) / (Math.min(x, y) + .05), inside: tb.left >= rb.left - 1 && tb.right <= rb.right + 1, hit };
    }""")
    row(ui, "F0085", "示意图上“第 39 点报警”小旗", "字色和底色对比 ≥ 4.5，字在框里，不压住点",
        flag["ratio"] >= 4.5 and flag["inside"] and flag["hit"] == 0, str(flag))
    inp.focus()
    page.keyboard.press("Home")
    t1, d1, n1 = say.inner_text(), path.get_attribute("d"), bad.count()
    shot = ui.shot("示意图-偏移0")
    # 独立核对：3σ 限的单值图，过程正常时平均 1/0.0026998 ≈ 370 个点误报一次
    row(ui, "F0085", "滑杆拖到 0", "写“过程正常”、平均 370 个点误报一次；没有红点；曲线变了",
        inp.input_value() == "0" and "过程正常" in t1 and "370" in t1 and n1 == 0 and d1 != d0, f"{t1}；红点 {n1} 个", shot)
    page.keyboard.press("End")
    t2, d2, n2 = say.inner_text(), path.get_attribute("d"), bad.count()
    # 独立核对：δ = 3 时每个点有一半多一点超限，平均约 2 个点报警；第 31 个点的 z = 0.68，加 3 后超过 3
    row(ui, "F0085", "滑杆拖到 3", "写第 31 个点报警、平均 2.0 个点；红点很多；曲线又变了",
        inp.input_value() == "3" and "31" in t2 and "2.0" in t2 and n2 >= 10 and d2 != d1, f"{t2}；红点 {n2} 个", ui.shot("示意图-偏移3"))


def test_home_cards_and_modules(ui):
    """首页：全部功能卡片、五个模块、两个起点按钮；其余页面从侧栏进；左上角标题和品牌标志都能回到首页"""
    page = ui.page
    _home(ui)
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

    # 五个模块：点整块
    for ids, mod, tab_id in MODS:
        _home(ui)
        b = page.locator("#homeModules .modidx").filter(has=page.locator("b span", has_text=re.compile("^" + re.escape(mod) + "$"))).first
        if not b.count():
            row(ui, ids, f"首页点模块“{mod}”", f"打开 {tab_id}", False, "首页没有这个模块")
            continue
        b.click()
        _check_target(ui, ids, f"模块 {mod}", tab_id, {})
    # 导入：首页的第二个按钮
    _home(ui)
    page.locator("#homeQuick button").filter(has_text="导入我的数据").click()
    _check_target(ui, "F0110", "导入我的数据", "tab-data", {"focus": "importPanel"})
    ui.shot("导入我的数据")
    # 其余页面：从侧栏进
    for fid, key, name in SIDE:
        _home(ui)
        how = side(ui, key)
        page.wait_for_timeout(300)
        row(ui, fid, f"从首页去“{name}”（侧栏）", f"模块收着时先展开，再点，打开 tab-{key}", how is not None and visible_tab_id(ui) == f"tab-{key}",
            f"{how}；{visible_tab_id(ui)}")
    # 模块顺序（H305：页面跳转顺序乱）：首页五个模块按 1–5 排列，名字与侧栏模块一致
    _home(ui)
    nums = [re.sub(r"\s+", "", t) for t in page.locator("#homeModules .modidx > b").all_inner_texts()]
    heads = [re.sub(r"\s+", "", t) for t in page.locator(".navmod .modhead").all_inner_texts()]
    want = [f"{i}{n}" for i, n in enumerate(MODULE_NAMES, 1)]
    row(ui, "H305", "首页五个模块的顺序和名字", "1 数据中心 → 2 方法设计 → 3 仿真实验 → 4 案例应用 → 5 项目导出，和侧栏一致（侧栏最后还有工具箱）",
        nums == want and heads == MODULE_NAMES + ["工具箱"], f"首页：{nums}；侧栏：{heads}")

    # H001 / F0033：左上角“SPC 科研控制台”和品牌标志都回首页
    side(ui, "cc")
    ui.page.locator("#crumbHome").click()
    row(ui, ["F0033", "H001"], "顶栏左上角点“SPC 科研控制台”", "回到首页", visible_tab_id(ui) == "tab-home", visible_tab_id(ui))
    side(ui, "cc")
    page.locator("#brandHome").click()
    row(ui, "H001", "点侧栏左上角品牌标志“SPC 科研控制台”", "回到首页", visible_tab_id(ui) == "tab-home", visible_tab_id(ui))
    side(ui, "cc")
    page.locator("#brandHome").focus()
    page.keyboard.press("Enter")
    row(ui, "H001", "键盘：品牌标志获得焦点后按 Enter", "回到首页（它写了 role=button）", visible_tab_id(ui) == "tab-home", visible_tab_id(ui))
    # 刷新后网址里的 #页面 保留
    page.evaluate("() => localStorage.removeItem('spc-nav-open')")   # 前面从侧栏逐个点开过模块（会记住）：清掉，看没点过时的样子
    go_page(ui, "causal")
    page.reload()
    page.get_by_role("navigation").wait_for()
    page.wait_for_timeout(500)
    opened = _open_modules(ui)
    row(ui, "F0085", "在“因果数据集”页刷新", "还在“因果数据集”页，侧栏只展开它所在的数据中心", visible_tab_id(ui) == "tab-causal" and opened == ["data"],
        f"{visible_tab_id(ui)}；展开着的模块 {opened}")


def test_current_project_page(ui):
    """当前项目：每份数据一张控制图（最多 4 张），图上的“打开”去质量控制图页；最近打开的页面；打开这一页时才画图"""
    page = ui.page
    side(ui, "guide")
    posts = []
    page.on("request", lambda r: posts.append(r.url) if r.method == "POST" and "/api/stats/chart" in r.url else None)
    page.locator("#crumbHome").click()
    page.wait_for_timeout(800)
    before = len(posts)
    st, j = api(ui, "GET", "/api/data/list")
    n = len(j["datasets"])
    side(ui, "now")
    row(ui, "F0085", "侧栏点“当前项目”", "打开当前项目页，顶栏写“当前项目”", visible_tab_id(ui) == "tab-now" and crumb(ui) == "当前项目", f"{visible_tab_id(ui)}；{crumb(ui)}")
    figs = page.locator("#nowPlate .figure")
    try:
        expect(figs.first).to_be_visible(timeout=60000)
    except AssertionError:
        pass
    shot = ui.shot("当前项目", full_page=True)
    lead = page.locator("#nowLead").inner_text()
    row(ui, "F0085", f"当前项目：现在有 {n} 份数据", "说明里写对份数；画出 1–4 张控制图；打开这一页之前没有画",
        str(n) in lead and 1 <= figs.count() <= 4 and before == 0 and len(posts) >= 1, f"{lead}；图 {figs.count()} 张；之前的请求 {before} 次", shot)
    rec = page.locator("#homeRecent button")
    first = (rec.first.inner_text() if rec.count() else "").strip()
    row(ui, "F0085", "当前项目页的“最近打开的页面”", "最前面是刚打开过的“使用指南”", first.startswith("使用指南"), f"第一项：{first!r}，共 {rec.count()} 项")
    if figs.count():
        figs.first.get_by_role("button", name="打开").click()
        page.wait_for_timeout(500)
        row(ui, "F0085", "图上点“打开”", "打开质量控制图页，数据集已选好", visible_tab_id(ui) == "tab-cc" and page.locator("#ccDs").input_value() != "",
            f"{visible_tab_id(ui)}；数据集 {page.locator('#ccDs').input_value()!r}")
        side(ui, "now")
    rec.filter(has_text="使用指南").first.click()
    row(ui, "F0085", "点最近里的“使用指南”", "打开 tab-guide", visible_tab_id(ui) == "tab-guide", visible_tab_id(ui))


def test_current_project_without_data(ui):
    """没有数据时的当前项目：一句话和两个按钮；点“载入示例数据”后就地画出控制图"""
    page = ui.page
    st, j = api(ui, "POST", "/api/data/examples/hide_all", {})
    assert st == 200, j
    for d in j["datasets"]:
        api(ui, "POST", "/api/data/delete", {"dataset": d["id"]})
    _fresh_home(ui)
    side(ui, "now")
    lead = page.locator("#nowLead")
    expect(lead).to_contain_text("还没有数据")
    btns = [t.strip() for t in page.locator("#nowPlate button").all_inner_texts()]
    row(ui, "F0085", "没有数据时打开当前项目", "一句话说明，两个按钮：导入我的数据、载入示例数据", btns == ["导入我的数据", "载入示例数据"], f"{lead.inner_text()}；{btns}", ui.shot("当前项目-没有数据"))
    page.locator("#nowPlate button").filter(has_text="载入示例数据").click()
    figs = page.locator("#nowPlate .figure")
    try:
        expect(figs.first).to_be_visible(timeout=60000)
    except AssertionError:
        pass
    row(ui, "F0085", "点“载入示例数据”", "就地画出控制图（最多 4 张），说明里不再写“还没有数据”", 1 <= figs.count() <= 4 and "还没有数据" not in lead.inner_text(),
        f"图 {figs.count()} 张；{lead.inner_text()}", ui.shot("当前项目-载入示例后", full_page=True))


@pytest.mark.parametrize("width", [1440, 1080, 760, 390])
def test_home_layout_widths(ui, width):
    """首页和当前项目在 1440 / 1080 / 760 / 390 像素宽时：不横向溢出；宽屏五个模块并排，窄窗口一行一个；顶栏按钮不伸出窗口、不重叠"""
    page = ui.page
    page.set_viewport_size({"width": width, "height": 900})
    _fresh_home(ui)
    page.wait_for_timeout(1800)      # 主图第一次出现有一段动画
    shot = ui.shot(f"首页-{width}", full_page=True)
    tops = page.locator("#homeModules .modidx").evaluate_all("els => els.map(e => Math.round(e.getBoundingClientRect().top))")
    cols = max((tops.count(t) for t in set(tops)), default=0)
    want = 5 if width > 1080 else 1
    row(ui, "H001", f"{width}px：五个模块", "五个并排" if want == 5 else "一行一个", len(tops) == 5 and cols == want, f"同一行最多 {cols} 个；上沿 {tops}", shot)
    ov = h_overflow(ui)
    row(ui, "H001", f"{width}px：首页横向溢出", "页面不出现横向滚动", ov <= 1, f"多出 {ov} px", shot)
    hero = page.locator("#homeHero svg").first.bounding_box()
    row(ui, "F0085", f"{width}px：首页示意图", "整张在窗口里", bool(hero) and hero["x"] >= -1 and hero["x"] + hero["width"] <= width + 1, f"{hero}", shot)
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
    side(ui, "now")
    try:
        expect(page.locator("#nowPlate .figure").first).to_be_visible(timeout=60000)
    except AssertionError:
        pass
    ov = h_overflow(ui)
    row(ui, "H001", f"{width}px：当前项目横向溢出", "页面不出现横向滚动", ov <= 1, f"多出 {ov} px", ui.shot(f"当前项目-{width}", full_page=True))


def test_home_english(ui):
    """英文界面：首页、当前项目、侧栏的文字都是英文；卡片照样能跳到对应页面；切回中文后恢复"""
    page = ui.page
    page.locator("#langBtn").click()
    page.wait_for_timeout(500)
    page.locator("#crumbHome").click()
    page.locator("details.allmethods summary").click()
    shot = ui.shot("首页-英文", full_page=True)
    leaks = cjk_leaks(page.locator("#tab-home"))
    row(ui, ["F0085", "H306"], "英文界面：首页可见文字", "没有中文残留", not leaks, f"还有中文：{leaks[:12]}", shot)
    svg = [t for t in page.locator("#tab-home svg text").all_text_contents() if re.search(r"[\u4e00-\u9fff]", t)]
    row(ui, ["F0085", "H306"], "英文界面：首页图里的文字", "没有中文残留", not svg, f"{svg[:12]}", shot)
    # 顶栏、侧栏（模块全部展开后再看）
    for head in page.locator(".sidebar .modhead").all():
        if head.get_attribute("aria-expanded") == "false":
            head.click()
    # 语言按钮在英文界面写“中文”（切回中文用），这是对的，不算残留
    leaks2 = [x for x in cjk_leaks(page.locator(".topbar")) + cjk_leaks(page.locator(".sidebar")) if x.strip() != "中文"]
    row(ui, "H306", "英文界面：顶栏和侧栏可见文字", "没有中文残留", not leaks2, f"还有中文：{leaks2[:12]}", ui.shot("侧栏-英文"))
    attrs = page.evaluate("""() => [...document.querySelectorAll('.topbar [title], .topbar [aria-label], .sidebar [title], .sidebar [aria-label], #tab-home [title], #tab-home [aria-label], #tab-home [placeholder]')]
        .flatMap(e => ['title','aria-label','placeholder'].map(a => e.getAttribute(a) || '')).filter(t => /[\\u4e00-\\u9fff]/.test(t))""")
    row(ui, "H306", "英文界面：首页、顶栏、侧栏的 title / aria-label / placeholder", "没有中文", not attrs, f"{attrs[:12]}", shot)
    # 英文界面里点一张卡片照样能跳
    page.locator("#methodCats .mcard").nth(5).click()
    page.wait_for_timeout(600)
    row(ui, "F0091", "英文界面：点第 6 张卡片（正态性检验）", "打开统计分析页并选正态性检验",
        visible_tab_id(ui) == "tab-analysis" and page.locator("#anKind").input_value() == "normality",
        f"{visible_tab_id(ui)} / {page.locator('#anKind').input_value()}")
    side(ui, "now")
    page.wait_for_timeout(1500)
    leaks3 = cjk_leaks(page.locator("#tab-now .pagehead")) + cjk_leaks(page.locator("#tab-now h3")) + cjk_leaks(page.locator("#homeRecent"))
    row(ui, "H306", "英文界面：当前项目页", "标题、说明、最近打开的页面没有中文（数据名除外）", not leaks3, f"{leaks3[:12]}", ui.shot("当前项目-英文", full_page=True))
    # 切回中文
    page.locator("#langBtn").click()
    page.wait_for_timeout(500)
    page.locator("#crumbHome").click()
    t = page.locator("#homeQuick").inner_text()
    row(ui, "H306", "英文切回中文", "首页按钮又是中文", "先用示例画一张图" in t and "导入我的数据" in t, t.replace("\n", " / "))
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
        side(page, "data")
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
            # 数据页的生成器现在默认用自己的设置（H013），但“过程”里仍有“沿用‘单条路径与 ARL’页的过程”这一项，
            # 所以卡片说“或按‘单条路径与 ARL’页的设置生成”不算错：只记录文字
            row(ui, "H002", "（记录）卡片第 1 步文字", "说清数据页能导入、能生成模拟数据", "导入" in txt and "生成" in txt, txt[:160])
            card.get_by_role("button", name="下一步").click()
            row(ui, "H002", "卡片上点“下一步”", "显示 2 / 4", "2 / 4" in card.inner_text(), card.inner_text()[:60])
            card.get_by_role("button", name="上一步").click()
            row(ui, "H002", "卡片上点“上一步”", "回到 1 / 4", "1 / 4" in card.inner_text(), card.inner_text()[:60])
            page.keyboard.press("Escape")
            page.wait_for_timeout(300)
            row(ui, "H002", "按 Esc", "卡片关掉", page.locator(".coachwrap").count() == 0, f"还剩 {page.locator('.coachwrap').count()} 张")
            # 因果数据集同属数据中心：不该再弹一次
            side(page, "causal")
            page.wait_for_timeout(800)
            row(ui, "H002", "看过数据中心的卡片后再开“因果数据集”", "同一模块不再弹卡片", page.locator(".coachwrap").count() == 0,
                f"卡片 {page.locator('.coachwrap').count()} 张")
            # 方法设计模块：出现后点“不再提示”，以后别的模块也不弹
            side(page, "cc")
            c2 = page.locator(".coachwrap .coachmark")
            try:
                c2.wait_for(state="visible", timeout=5000)
                c2.get_by_role("button", name="不再提示").click()
            except Exception:   # noqa: BLE001
                pass
            side(page, "sim")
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
