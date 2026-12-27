"""g1 · 全局部件：侧栏每个入口、模块默认收起和记住展开状态、工具箱、左下角的深浅色和密码锁、跳到正文、顶栏“项目文件”“帮助”菜单、语言切换、
推荐下一步、命令面板（⌘K / Ctrl+K）、快捷键清单、深浅色、检查更新、隐私与联网、新手引导；第一次打开时的弹窗。

覆盖：功能清单 F0001–F0043、F0064、F0066–F0080；历史问题 H306、H309、H310、H312、H319、H320、H326、H327、H329。
"""
from __future__ import annotations

import json
import re
import shutil
import tempfile
from pathlib import Path

import pytest
from playwright.sync_api import expect

from conftest import Console, OUT, Ui, _attach, _update_prompt, login
from g1_support import G1_OUT, api, crumb, download, g1rec, g1_val400_final, h_overflow, in_viewport, overlap, row, untested, visible_tab_id  # noqa: F401
from helpers import cjk_leaks, side

# 侧栏入口：清单行号 → (data-tab, 应打开的分页, 顶栏上该写的页面名)
NAV = [
    ("F0002", "home", "tab-home", "首页"), ("F0002", "now", "tab-now", "当前项目"), ("F0004", "data", "tab-data", "数据"), ("F0005", "causal", "tab-causal", "因果数据集"),
    ("F0007", "method", "tab-method", "方法设计"), ("F0008", "nn", "tab-nn", "神经网络结构"), ("F0009", "explain", "tab-explain", "可解释性设计"),
    ("F0010", "knowledge", "tab-knowledge", "文献知识库"), ("F0011", "cc", "tab-cc", "质量控制图"), ("F0012", "opt", "tab-opt", "优化设计"),
    ("F0014", "sim", "tab-sim", "单条路径与 ARL"), ("F0014", "sweep", "tab-sweep", "校准与偏移扫描"), ("F0014", "cmp", "tab-cmp", "多图对比与故障定位"), ("F0016", "cases", "tab-cases", "真实数据集"), ("F0017", "analysis", "tab-analysis", "统计分析"),
    ("F0018", "msa", "tab-msa", "多元与测量"), ("F0019", "alarm", "tab-alarm", "可解释报警"), ("F0020", "forecast", "tab-forecast", "预测"),
    ("F0022", "project", "tab-project", "导出项目"), ("F0023", "paper", "tab-paper", "论文初稿"), ("F0024", "report", "tab-report", "报告与项目"),
    ("F0025", "diagram", "tab-diagram", "绘图|流程图"), ("F0027", "flow", "tab-flow", "一键流程"), ("F0028", "ai", "tab-ai", "AI 助手"),
    ("F0029", "notebook", "tab-notebook", "研究笔记本"), ("F0030", "profile", "tab-profile", "我的偏好"), ("F0031", "help", "tab-help", "教程"),
    ("F0032", "guide", "tab-guide", "使用指南"),
]
MODHEAD = [("F0003", "data", "数据中心"), ("F0006", "method", "方法设计"), ("F0013", "sim", "仿真实验"), ("F0015", "empirical", "案例应用"), ("F0021", "export", "项目导出"), ("F0026", "tools", "工具箱")]


def _mod_state(ui, mid):
    """侧栏一个模块现在的样子：(aria-expanded, 里面的按钮看不看得见)。"""
    mod = ui.page.locator(f".navmod[data-mod='{mid}']")
    return mod.locator(".modhead").get_attribute("aria-expanded"), mod.locator(".modbody button[data-tab]").first.is_visible()


def _reload(ui):
    ui.page.reload()
    ui.page.get_by_role("navigation").wait_for()
    ui.page.wait_for_timeout(300)


def test_sidebar_every_entry(ui):
    """侧栏每个入口逐个点：打开对应页面、顶栏写对页面名、入口标成“当前页”；模块默认收起，能展开收起并记住；跳到正文"""
    page = ui.page
    opened = [m for _, m, _ in MODHEAD if _mod_state(ui, m)[0] == "true"]
    row(ui, "F0003", "第一次打开时的侧栏", "六个模块都收着（当前在首页）", opened == [], f"展开着的：{opened}", ui.shot("侧栏-刚打开"))
    for fid, key, tab_id, title in NAV:
        how = side(ui, key)
        if how is None:
            row(ui, fid, f"侧栏点“{title}”", f"打开 {tab_id}", False, "侧栏里没有这个按钮")
            continue
        page.wait_for_timeout(250)
        got, cr = visible_tab_id(ui), crumb(ui)
        cur = page.locator(f".sidebar button[data-tab='{key}'][aria-current='page']").count()
        ok = got == tab_id and re.search(title, cr) is not None and cur >= 1
        row(ui, fid, f"侧栏点“{title}”（{how}）", f"打开 {tab_id}，顶栏写“{title}”，入口标为当前页", ok, f"打开 {got}，顶栏“{cr}”，aria-current={cur}")
    ui.shot("侧栏-最后一页")
    # 仿真实验三页各有一项：在扫描页时点“单条路径与 ARL”，打开的就是单条路径页
    side(ui, "sweep")
    side(ui, "sim")
    page.wait_for_timeout(300)
    row(ui, "F0014", "先开“校准与偏移扫描”，再从侧栏点“单条路径与 ARL”", "打开单条路径页（tab-sim），页面顶部没有分页标签",
        visible_tab_id(ui) == "tab-sim" and not page.locator("#tab-sim .arltabs").count(), visible_tab_id(ui))
    # 工具箱是菜单里的一个普通模块；侧栏最下面只剩深浅色开关
    tools = [t.strip() for t in page.locator(".navmod[data-mod='tools'] .modbody button").all_inner_texts()]
    foot = page.locator(".uxtoolrow button").evaluate_all("els => els.map(e => e.id)")
    row(ui, "F0026", "侧栏“工具箱”", "菜单里的一个模块，列出 6 页；最下面一行只有深浅色开关",
        tools == ["一键流程", "AI 助手", "研究笔记本", "我的偏好", "教程", "使用指南"] and foot == ["uxThemeBtn"], f"工具箱：{tools}；最下面：{foot}")
    # 模块标题：展开 → 刷新还开着 → 收起 → 刷新还收着
    side(ui, "home")
    page.evaluate("() => localStorage.removeItem('spc-nav-open')")      # 上面逐页点的时候点开过各个模块：从头来
    _reload(ui)
    for fid, mid, name in MODHEAD:
        head = page.locator(f".navmod[data-mod='{mid}'] .modhead")
        s0 = _mod_state(ui, mid)
        head.click()
        s1 = _mod_state(ui, mid)
        _reload(ui)
        s2 = _mod_state(ui, mid)
        head.click()
        s3 = _mod_state(ui, mid)
        _reload(ui)
        s4 = _mod_state(ui, mid)
        ok = (s0, s1, s2, s3, s4) == (("false", False), ("true", True), ("true", True), ("false", False), ("false", False))
        row(ui, fid, f"点侧栏模块标题“{name}”两次（每次点完都刷新）", "原来收着；点开，刷新后还开着；再点收起，刷新后还收着", ok,
            f"原来={s0} 点开={s1} 刷新={s2} 收起={s3} 刷新={s4}")
    # 当前页所在的模块自动展开，离开后收回去；自己点开的不收
    page.evaluate("() => { localStorage.removeItem('spc-nav-open'); localStorage.setItem('spc-nav-collapsed', JSON.stringify({ sim: true })); }")
    _reload(ui)
    row(ui, "F0003", "浏览器里还留着旧版本的记录（spc-nav-collapsed）时打开", "不当真：模块照样都收着", all(_mod_state(ui, m)[0] == "false" for _, m, _ in MODHEAD), "")
    page.locator("#homeModules .modidx").first.click()       # 从首页打开数据页：侧栏没有点过任何模块
    page.wait_for_timeout(300)
    in_data = _mod_state(ui, "data")
    page.locator(".navmod[data-mod='method'] .modhead").click()
    page.locator("#crumbHome").click()
    page.wait_for_timeout(300)
    row(ui, "F0003", "从首页打开“数据”页，再自己点开“方法设计”，然后回首页", "在数据页时数据中心自动展开；回首页后它收回去，自己点开的方法设计还开着",
        in_data == ("true", True) and _mod_state(ui, "data") == ("false", False) and _mod_state(ui, "method") == ("true", True),
        f"数据页时={in_data}；回首页后 数据中心={_mod_state(ui, 'data')} 方法设计={_mod_state(ui, 'method')}", ui.shot("侧栏-记住点开的"))
    # F0001 跳到正文：键盘 Tab 第一个是它，按 Enter 后焦点到正文
    page.goto(ui.console.base + "/#data")
    page.reload()   # 只改 # 不会重新加载；刷新后焦点从页面开头算起（按 Tab 的第一个才是“跳到正文”）
    page.get_by_role("navigation").wait_for()
    page.wait_for_timeout(800)
    page.evaluate("() => document.activeElement && document.activeElement.blur()")
    page.keyboard.press("Tab")
    first = page.evaluate("() => (document.activeElement.textContent || '').trim()")
    page.keyboard.press("Enter")
    focus = page.evaluate("() => document.activeElement && document.activeElement.id")
    row(ui, "F0001", "页面上按 Tab，再按 Enter", "第一个焦点是“跳到正文”，按下后焦点在正文区（#main），页面不变",
        first == "跳到正文" and focus == "main" and visible_tab_id(ui) == "tab-data", f"第一个焦点“{first}”，按下后焦点 #{focus}，当前页 {visible_tab_id(ui)}")
    # H319：只做本地、不做账号：没有账号和登录入口；左下角只有“密码锁”一项（锁这台电脑上的软件，不是账号）
    acc = [x.inner_text() for x in page.locator(".sidebar, .topbar").get_by_text(re.compile("账号|登录")).all() if x.is_visible()]
    lock = page.locator(".sidefoot button")
    row(ui, "H319", "侧栏和顶栏", "没有账号、登录的入口；左下角只有一个按钮“密码锁”，写着“未设置”",
        not acc and lock.count() == 1 and "密码锁" in lock.first.inner_text() and page.locator("#lockState").inner_text().strip() == "未设置",
        f"账号类文字：{acc}；左下角：{lock.all_inner_texts()}")
    # H320：帮助入口重复（教程 / 使用指南 / 分步教程）——记录现状
    helps = [t.strip() for t in page.locator(".sidebar .navmod[data-mod='tools'] .modbody button").all_text_contents()] + \
            [t.strip() for t in page.locator("#helpMenu [role=menuitem]").all_text_contents()]
    ui.note(f"H320 现状：侧栏工具和帮助菜单里的帮助类入口：{helps}")
    row(ui, "H320", "帮助类入口", "（记录）教程、使用指南、分步教程三个入口分别去哪里", True,
        f"侧栏工具箱：{[h for h in helps if h in ('教程', '使用指南')]}；帮助菜单：{[t.strip() for t in page.locator('#helpMenu [role=menuitem]').all_text_contents()]}")


@pytest.mark.parametrize("theme", ["light", "dark"])
@pytest.mark.parametrize("size", [(1360, 852), (1600, 1000)], ids=["1360x852", "1600x1000"])
def test_lock_button_opens_password_form(ui, size, theme):
    """左下角“密码锁”：点了打开“我的偏好”，设置密码的表单整块在窗口里、没被挡住（两种窗口大小 × 深浅色）"""
    page = ui.page
    page.set_viewport_size({"width": size[0], "height": size[1]})
    for _ in range(2):
        if page.evaluate("() => document.documentElement.dataset.theme || 'light'") != theme:
            page.locator("#uxThemeBtn").click()
    side(ui, "cc")                       # 从别的页面点，不是从首页
    btn = page.locator("#acctBtn")
    label = btn.inner_text()
    row(ui, "H319", "左下角的“密码锁”", "看得见，写“密码锁 · 未设置”", btn.is_visible() and in_viewport(btn) and "密码锁" in label and "未设置" in label,
        label.replace("\n", " / "), ui.shot("密码锁按钮"))
    btn.click()
    expect(page.locator("#tab-profile")).to_be_visible()
    expect(page.locator("#acNew1")).to_be_visible()
    page.wait_for_timeout(1800)          # 这一页打开后还会重画一遍，等位置稳定
    got = page.evaluate("""() => ['#accountBox h2', '#acNew1', '#acNew2', '#accountBox button.primary'].map(q => {
        const e = document.querySelector(q); if (!e) return q + '：没有';
        const r = e.getBoundingClientRect(), t = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
        if (r.top < 0 || r.bottom > innerHeight || r.left < 0 || r.right > innerWidth) return q + `：不在窗口里（上 ${Math.round(r.top)} 下 ${Math.round(r.bottom)}）`;
        return t && (e === t || e.contains(t) || t.contains(e)) && t.closest('#accountBox') ? '' : q + '：被挡住了'; }).filter(Boolean)""")
    row(ui, "H319", f"点“密码锁”（{size[0]}×{size[1]}，{theme}）", "停在密码锁这一块：标题、两个密码框和“设置密码”按钮都在窗口里，没被挡住", not got, "；".join(got),
        ui.shot(f"密码锁设置-{size[0]}-{theme}"))
    ui.check(page.evaluate("() => document.documentElement.dataset.theme || 'light'") == theme, f"界面不是 {theme}")


def test_topbar_menus(ui):
    """顶栏：项目文件菜单（保存 / 打开 / 项目导出页）、帮助菜单（使用指南 / 新手引导 / 分步教程 / 检查更新 / 隐私与联网）、推荐下一步"""
    page = ui.page
    pm, pb = page.locator("#projMenu"), page.locator("#projMenuBtn")
    pb.click()
    row(ui, "F0034", "点“项目文件”", "弹出菜单（保存项目 / 打开项目 / 项目导出页…），按钮 aria-expanded=true",
        pm.is_visible() and pb.get_attribute("aria-expanded") == "true", f"菜单可见={pm.is_visible()}，aria-expanded={pb.get_attribute('aria-expanded')}")
    shot = ui.shot("项目文件菜单")
    menu_box, btn_box = pm.bounding_box(), pb.bounding_box()
    if menu_box and btn_box:
        right_in = menu_box["x"] + menu_box["width"] <= page.viewport_size["width"] + 1
        near = abs(menu_box["y"] - (btn_box["y"] + btn_box["height"])) < 24
        row(ui, "H312", "“项目文件”菜单的位置", "贴在按钮下面、不伸出窗口右边", right_in and near, f"菜单 {menu_box}，按钮 {btn_box}", shot)
    page.keyboard.press("Escape")
    page.wait_for_timeout(200)
    row(ui, "F0034", "菜单打开时按 Esc", "菜单收起", not pm.is_visible(), f"可见={pm.is_visible()}")
    pb.click()
    page.locator("#homeTitle").click(position={"x": 4, "y": 4})   # 标题很宽，正中间被菜单盖着：点最左边
    row(ui, "F0034", "菜单打开时点页面别处", "菜单收起", not pm.is_visible(), f"可见={pm.is_visible()}")
    # 前面的用例在同一个控制台里留下了很多没保存的数据集（内存最多 30 份）：先删掉这些 E2E 留下的，
    # 否则“打开刚保存的项目”会因为放不下被拒绝（那是控制台按设计的保护，不是这里要测的）
    st, j = api(ui, "GET", "/api/data/list")
    for d in j.get("datasets", []):
        if str(d.get("name", "")).startswith("E2E") and not d.get("saved"):
            api(ui, "POST", "/api/data/delete", {"dataset": d["id"]})
    page.reload()
    page.get_by_role("navigation").wait_for()
    # 保存项目
    pb.click()
    p = download(ui, lambda: page.locator("#topProjSave").click(), "保存项目")
    ok = False
    info = "没有下载"
    if p:
        try:
            j = json.loads(p.read_text(encoding="utf-8"))
            ok = isinstance(j, dict) and "datasets" in j
            info = f"{p.name}，键：{list(j)[:10]}"
        except ValueError:
            info = f"{p.name} 不是 JSON"
    note = page.get_by_text(re.compile("已保存项目"))
    row(ui, "F0035", "项目文件 → 保存项目", "下载一个项目文件（JSON，含数据集），右下角提示“已保存项目”", ok and note.count() > 0, info + f"；提示 {note.count()} 条")
    # 打开项目：选刚存的文件
    pb.click()
    try:
        with page.expect_file_chooser(timeout=8000) as fc:
            page.locator("#topProjOpen").click()
        fc.value.set_files(str(p)) if p else None
        msg = page.get_by_text(re.compile("已打开项目"))
        msg.first.wait_for(timeout=20000)
        row(ui, "F0036", "项目文件 → 打开项目，选刚保存的文件", "提示“已打开项目：放回 N 份数据集”", True, msg.first.inner_text()[:120])
    except Exception as e:   # noqa: BLE001
        row(ui, "F0036", "项目文件 → 打开项目，选刚保存的文件", "弹出选文件框，打开后提示“已打开项目”", False, str(e)[:200])
    # 打开一个不是项目文件的东西
    bad = OUT / "inputs" / "不是项目.json"
    bad.parent.mkdir(parents=True, exist_ok=True)
    bad.write_text('{"hello": 1}', encoding="utf-8")
    pb.click()
    try:
        with page.expect_file_chooser(timeout=8000) as fc:
            page.locator("#topProjOpen").click()
        fc.value.set_files(str(bad))
        page.wait_for_timeout(2500)
        txt = page.locator("#floatStack, .save-notice, .msg.err").all_inner_texts()
        joined = " ".join(txt)
        human = bool(re.search(r"[\u4e00-\u9fff]", joined)) and not re.search(r"Traceback|KeyError|TypeError|Exception", joined)
        row(ui, ["F0036", "H322"], "打开一个不是项目文件的 JSON", "说清楚“不是项目文件”，不露英文异常", human and joined.strip() != "", joined[:200] or "没有任何提示")
    except Exception as e:   # noqa: BLE001
        row(ui, "F0036", "打开一个不是项目文件的 JSON", "给出中文提示", False, str(e)[:200])
    ui.shot("打开坏项目文件后")
    pb.click()
    page.locator("#projMenu [data-goto='project']").click()
    row(ui, "F0037", "项目文件 → 项目导出页…", "打开“导出项目”页", visible_tab_id(ui) == "tab-project", visible_tab_id(ui))

    # 帮助菜单
    hb, hm = page.locator("#helpMenuBtn"), page.locator("#helpMenu")
    hb.click()
    items = [t.strip() for t in hm.get_by_role("menuitem").all_text_contents()]
    row(ui, "F0038", "点“帮助”", "菜单里有 使用指南、重新看新手引导、分步教程、检查更新、隐私与联网",
        hm.is_visible() and all(x in items for x in ("使用指南", "重新看新手引导", "分步教程", "检查更新", "隐私与联网")), f"{items}")
    ui.shot("帮助菜单")
    hm.get_by_role("menuitem", name="使用指南").click()
    row(ui, "F0039", "帮助 → 使用指南", "打开使用指南页", visible_tab_id(ui) == "tab-guide", visible_tab_id(ui))
    hb.click()
    hm.get_by_role("menuitem", name="分步教程").click()
    row(ui, "F0041", "帮助 → 分步教程", "打开教程页", visible_tab_id(ui) == "tab-help", visible_tab_id(ui))
    # 隐私与联网
    hb.click()
    hm.get_by_role("menuitem", name="隐私与联网").click()
    pmod = page.locator("#privacyModal")
    body = page.locator("#privacyBody")
    t = ""
    try:
        expect(body.locator("h3").first).to_be_visible(timeout=10000)
        t = body.inner_text()
    except AssertionError:
        t = body.inner_text() if body.count() else ""
    shot = ui.shot("隐私与联网")
    row(ui, "F0064", "帮助 → 隐私与联网", "弹窗列出每处联网：连到哪里、发送什么、什么时候、怎么关掉；写明自动检查更新的状态",
        pmod.is_visible() and "连到哪里" in t and "怎么关掉" in t and "自动检查更新" in t, t[:200], shot)
    row(ui, "F0072", "第一次打开时弹“要自动检查更新吗？”，点“不用，我自己检查”（每个用例的通用步骤）", "隐私说明里写“自动检查更新：已关闭”",
        "已关闭" in t, re.search(r"自动检查更新：.*", t).group(0) if re.search(r"自动检查更新：.*", t) else t[-80:])
    page.locator("#privacyModal [aria-label='关闭']").click()
    row(ui, "F0064", "点隐私弹窗的 ×", "弹窗关掉", not pmod.is_visible(), f"可见={pmod.is_visible()}")
    # 检查更新（会连 GitHub；结果是有新版 / 已是最新 / 没有发布 / 连不上，都要说人话）
    hb.click()
    hm.get_by_role("menuitem", name="检查更新").click()
    umod = page.locator("#updModal")
    ub = page.locator("#updBody")
    try:
        expect(ub.locator("#updAuto")).to_be_attached(timeout=30000)
    except AssertionError:
        pass
    ut = ""
    for _ in range(90):   # 等“正在检查……”换成结果（连 GitHub 可能要十几秒）
        ut = ub.inner_text() if ub.count() else ""
        if "正在检查" not in ut:
            break
        page.wait_for_timeout(500)
    shot = ui.shot("检查更新")
    human = not re.search(r"Traceback|Error:|HTTPError|urlopen", ut)
    row(ui, "F0069", "帮助 → 检查更新", "弹窗写当前版本和检查结果（有新版 / 已是最新 / 还没发布 / 连不上，都是中文）",
        umod.is_visible() and "当前版本" in ut and human, ut[:240], shot)
    link = ub.get_by_role("link", name=re.compile("打开发布页"))
    if link.count():
        href = link.get_attribute("href") or ""
        row(ui, "F0073", "检查更新弹窗里的“打开发布页（下载新版安装包）”", "链接指向本项目在 GitHub 的发布页，新窗口打开",
            "github.com" in href and link.get_attribute("target") == "_blank", href)
    else:
        untested(ui, "F0073", "“打开发布页”链接", f"这次检查的结果里没有这个链接（只在“有新版本 / 已是最新”时出现）；结果：{ut[:80]}")
    cb = ub.locator("#updAuto")
    if cb.count():
        before = cb.is_checked()
        cb.click()
        page.wait_for_timeout(500)
        st, j = api(ui, "GET", "/api/privacy")
        row(ui, "F0074", "勾“自动检查更新”", "服务器记成已打开（隐私说明接口 update_auto=true）", cb.is_checked() != before and j.get("update_auto") is (not before),
            f"勾选={cb.is_checked()}，服务器 update_auto={j.get('update_auto')}")
        cb.click()
        page.wait_for_timeout(500)
        st, j = api(ui, "GET", "/api/privacy")
        row(ui, "F0074", "再取消勾选", "服务器记成已关闭", j.get("update_auto") is False, f"update_auto={j.get('update_auto')}")
        again = ub.get_by_role("button", name="重新检查")
        again.click()
        page.wait_for_timeout(300)
        try:
            expect(ub.locator("#updAuto")).to_be_attached(timeout=30000)
            row(ui, "F0075", "点“重新检查”", "重新显示检查结果", "当前版本" in ub.inner_text(), ub.inner_text()[:120])
        except AssertionError:
            row(ui, "F0075", "点“重新检查”", "重新显示检查结果", False, ub.inner_text()[:120])
    else:
        row(ui, ["F0074", "F0075"], "检查更新弹窗里的开关和“重新检查”", "有", False, "没出现（检查结果没回来）")
    badge = page.locator("#updBadge")
    if badge.count():
        badge.click()
        row(ui, "F0076", "顶栏“有新版本”按钮", "点开显示发布说明", umod.is_visible(), "")
    else:
        untested(ui, "F0076", "顶栏“有新版本”按钮", "只在 GitHub 上有比当前更新的发布版本时出现；这次没有出现")
    page.keyboard.press("Escape")
    page.wait_for_timeout(200)
    row(ui, "F0069", "检查更新弹窗里按 Esc", "弹窗关掉", not umod.is_visible(), f"可见={umod.is_visible()}")

    # 推荐下一步：1600 宽默认打开；按钮能收起、展开；点建议能跳
    nb, npn = page.locator("#nextBtn"), page.locator("#nextPanel")
    page.locator("#crumbHome").click()
    open0 = npn.is_visible()
    nb.click()
    closed = not npn.is_visible()
    nb.click()
    reopened = npn.is_visible()
    row(ui, "F0043", "点“推荐下一步”两次（1600 px 宽）", "默认打开；第一次收起，第二次展开", open0 and closed and reopened, f"默认={open0} 收起={closed} 展开={reopened}")
    items = [t.split("\n")[0].strip() for t in npn.locator(".nextitem").all_inner_texts()]
    row(ui, "F0043", "首页的推荐下一步", "列出“载入示例数据”“一键 ARL 对比”“看‘界面怎么用’教程”", items[:3] == ["载入示例数据", "一键 ARL 对比", "看“界面怎么用”教程"], f"{items}")
    npn.locator(".nextitem").filter(has_text="一键 ARL 对比").click()
    page.wait_for_timeout(800)
    row(ui, "F0043", "点推荐“一键 ARL 对比”", "打开“校准与偏移扫描”页并滚到“运行”按钮", visible_tab_id(ui) == "tab-sweep" and in_viewport(page.locator("#swRun")),
        f"{visible_tab_id(ui)}，按钮在屏幕上={in_viewport(page.locator('#swRun')) if page.locator('#swRun').count() else '无此按钮'}")
    side(ui, "data")
    items = [t.split("\n")[0].strip() for t in npn.locator(".nextitem").all_inner_texts()]
    row(ui, "F0043", "数据页的推荐下一步", "跟着换成数据页的建议（画控制图 / 做数据体检 / 多元控制图）", "画控制图" in items, f"{items}")
    side(ui, "causal")
    items = [t.split("\n")[0].strip() for t in npn.locator(".nextitem").all_inner_texts()]
    row(ui, "F0043", "因果数据集页的推荐下一步", "换成因果页的建议（拿去做多图对比 / 可解释报警 / 去数据页导出）", any("多图对比" in x for x in items), f"{items}")
    shot = ui.shot("推荐下一步-因果页")
    # H310：推荐下一步打开时中间一栏不挤：页面标题一行放得下
    for w in (1600, 1480):
        page.set_viewport_size({"width": w, "height": 900})
        page.wait_for_timeout(300)
        if not npn.is_visible():
            nb.click()
        h1 = page.locator("#tab-causal .pagehead h1")
        lines = h1.evaluate("e => Math.round(e.getBoundingClientRect().height / parseFloat(getComputedStyle(e).lineHeight || 20))")
        main_w = page.locator("#main").evaluate("e => Math.round(e.getBoundingClientRect().width)")
        cr_lines = page.locator(".crumb").evaluate("e => Math.round(e.getBoundingClientRect().height)")
        row(ui, "H310", f"{w}px、推荐下一步打开：因果数据集页", "页面标题一行、正文区宽度 ≥ 700 px、顶栏面包屑一行",
            lines <= 1 and main_w >= 700 and cr_lines <= 40, f"标题 {lines} 行，正文区 {main_w} px，面包屑高 {cr_lines} px", ui.shot(f"推荐下一步-{w}"))
    page.set_viewport_size({"width": 1600, "height": 1000})
    # 窄窗口：推荐下一步是浮层，Esc 关
    page.set_viewport_size({"width": 1000, "height": 900})
    page.wait_for_timeout(300)
    if not npn.is_visible():
        nb.click()
    vis = npn.is_visible()
    page.keyboard.press("Escape")
    page.wait_for_timeout(200)
    row(ui, "F0043", "1000 px 宽：打开推荐下一步后按 Esc", "能打开，按 Esc 收起（窄窗口时是浮层）", vis and not npn.is_visible(), f"打开={vis}，Esc 后可见={npn.is_visible()}")
    page.set_viewport_size({"width": 1600, "height": 1000})


def test_palette_theme_keys(ui):
    """命令面板（按钮和 Ctrl+K）：搜页面、数据集、操作，回车打开；快捷键清单 ?；深色 / 浅色；分析记录按钮"""
    page = ui.page
    page.locator("#uxSearchBtn").click()
    inp = page.locator(".uxpal input.uxpalin")
    row(ui, "F0078", "点顶栏“搜索”", "打开命令面板，输入框有焦点", inp.is_visible() and inp.evaluate("e => e === document.activeElement"),
        f"可见={inp.is_visible()}")
    ph = inp.get_attribute("placeholder")
    row(ui, "F0077", "命令面板输入框", "提示“搜索页面、方法、数据集或操作…”", ph == "搜索页面、方法、数据集或操作…", ph or "")
    inp.fill("因果")
    page.wait_for_timeout(200)
    first = page.locator(".uxpallist .uxpalrow").first.inner_text().split("\n")[0]
    row(ui, "F0077", "命令面板里输入“因果”", "第一条是“因果数据集”页", "因果数据集" in first, first)
    page.keyboard.press("Enter")
    page.wait_for_timeout(300)
    row(ui, "F0077", "按 Enter", "打开因果数据集页、面板关掉", visible_tab_id(ui) == "tab-causal" and not inp.is_visible(), visible_tab_id(ui))
    # Ctrl+K、方向键、数据集
    page.keyboard.press("Control+k")
    row(ui, "F0077", "按 Ctrl+K", "打开命令面板", inp.is_visible(), f"可见={inp.is_visible()}")
    inp.fill("轴径")
    page.wait_for_timeout(200)
    rows = page.locator(".uxpallist .uxpalrow")
    kinds = [r.split("\n")[-1] for r in rows.all_inner_texts()]
    row(ui, "F0077", "搜“轴径”", "找到示例数据集“轴径”（类别：数据集）", "数据集" in kinds, f"{rows.all_inner_texts()[:3]}")
    if "数据集" in kinds:
        rows.nth(kinds.index("数据集")).click()
        page.wait_for_timeout(600)
        hd = page.locator("#dsPreview h2").first.inner_text() if page.locator("#dsPreview h2").count() else ""
        row(ui, "F0077", "点数据集“轴径”", "打开数据页并预览这份数据", visible_tab_id(ui) == "tab-data" and "轴径" in hd, f"{visible_tab_id(ui)} 预览：{hd}")
    page.keyboard.press("Control+k")
    inp.fill("zzzz不存在的东西")
    page.wait_for_timeout(200)
    none = page.locator(".uxpalnone").count()
    row(ui, "F0077", "搜一个不存在的词", "显示“没有找到匹配的项目”", none == 1, f"{none}")
    page.keyboard.press("Escape")
    row(ui, "F0077", "按 Esc", "命令面板关掉", not inp.is_visible(), "")
    page.keyboard.press("Control+k")
    inp.fill("深色")
    page.keyboard.press("Enter")
    page.wait_for_timeout(200)
    th = page.evaluate("() => document.documentElement.dataset.theme")
    row(ui, "F0077", "命令面板里执行“外观：深色”", "界面换成深色", th == "dark", th)
    shot = ui.shot("深色")
    # H316：深色模式下白字配浅底
    bad = page.evaluate("""() => { const lum = c => { const m = c.match(/\\d+(\\.\\d+)?/g); if (!m) return null; const [r,g,b] = m.map(Number);
        const f = v => { v /= 255; return v <= 0.03928 ? v/12.92 : Math.pow((v+0.055)/1.055, 2.4); }; return 0.2126*f(r)+0.7152*f(g)+0.0722*f(b); };
      const bgOf = e => { for (let n = e; n; n = n.parentElement) { const c = getComputedStyle(n).backgroundColor; const a = c.match(/rgba?\\(([^)]+)\\)/); if (a) { const p = a[1].split(',').map(Number); if (p.length < 4 || p[3] > 0.5) return c; } } return 'rgb(0,0,0)'; };
      const out = []; const w = document.createTreeWalker(document.querySelector('main section.tab:not(.hidden)') || document.body, NodeFilter.SHOW_TEXT);
      while (w.nextNode()) { const p = w.currentNode.parentElement; const t = (w.currentNode.nodeValue||'').trim(); if (!t || !p) continue;
        const r = p.getBoundingClientRect(); if (!r.width || !r.height) continue; const st = getComputedStyle(p); if (st.visibility === 'hidden') continue;
        const L1 = lum(st.color), L2 = lum(bgOf(p)); if (L1 === null || L2 === null) continue;
        const cr = (Math.max(L1,L2)+0.05)/(Math.min(L1,L2)+0.05); if (cr < 3) out.push(t.slice(0,30) + ' (' + cr.toFixed(1) + ')'); }
      return out.slice(0, 15); }""")
    row(ui, "H316", "深色模式：数据页可见文字的对比度", "所有文字对比度 ≥ 3:1（白字不配浅底）", not bad, f"对比度不够：{bad}", shot)
    page.locator("#uxThemeBtn").click()
    th2 = page.evaluate("() => document.documentElement.dataset.theme")
    row(ui, "F0080", "点侧栏底部深浅色按钮", "深色 → 浅色", th2 == "light", th2)
    page.locator("#uxThemeBtn").click()
    page.reload()
    page.get_by_role("navigation").wait_for()
    th3 = page.evaluate("() => document.documentElement.dataset.theme")
    row(ui, "F0080", "再点一次后刷新", "记住深色", th3 == "dark", th3)
    page.locator("#uxThemeBtn").click()
    # 快捷键清单
    page.locator("#crumbHome").click()
    page.keyboard.press("Shift+Slash")
    keys = page.locator(".uxkeys")
    vis = keys.is_visible()
    shot = ui.shot("快捷键清单")
    row(ui, "F0077", "按 ?", "弹出快捷键清单（居中）", vis, "", shot)
    page.keyboard.press("Escape")
    row(ui, "F0077", "快捷键清单里按 Esc", "关掉", not keys.is_visible(), "")
    # 分析记录按钮
    page.locator("#uxLogBtn").click()
    page.wait_for_timeout(300)
    panel = page.get_by_role("dialog", name=re.compile("分析记录"))
    vis = panel.count() > 0 and panel.first.is_visible()
    if not vis:
        vis = page.get_by_text("还没有记录").first.is_visible() if page.get_by_text("还没有记录").count() else False
    row(ui, "F0079", "点顶栏“分析记录”", "打开分析记录面板（没有记录时说怎么加）", vis, "", ui.shot("分析记录-空"))
    page.keyboard.press("Escape")


def _fresh(browser, tmpname: str, init: str = ""):
    """一个全新的控制台（新的数据目录）和不带任何本地记录的浏览器：看第一次打开时的弹窗。"""
    home = Path(tempfile.mkdtemp(prefix="spc-e2e-g1-fresh-"))
    c = Console(home, OUT / f"server-{tmpname}.log")
    c.start()
    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, accept_downloads=True, locale="zh-CN")
    if init:
        ctx.add_init_script(init)
    page = ctx.new_page()
    ui = Ui(page, ctx, c, "zh", tmpname)
    _attach(ui, page)
    return ui, c, home


def _finish(ui, c, home, nodeid):
    ui.shot("结束")
    G1_OUT.mkdir(parents=True, exist_ok=True)
    (G1_OUT / f"{ui.name}.json").write_text(json.dumps({"nodeid": nodeid, "name": ui.name, "lang": "zh", "rows": ui.__dict__.get("_g1rows", []),
        "checks": ui.checks, "problems": ui.problems, "shots": ui.shots, "notes": ui.notes, "dialogs": ui.dialogs}, ensure_ascii=False, indent=1), encoding="utf-8")
    ui.ctx.close()
    c.stop()
    shutil.rmtree(home, ignore_errors=True)
    bad = ui.checks + [f"[{p['kind']}] {p['text'][:300]}" for p in ui.problems]
    if bad:
        pytest.fail("\n".join(bad), pytrace=False)


def test_first_run_tour_and_update_ask(browser):
    """全新安装第一次打开：新手引导自动出现、和“要自动检查更新吗？”不互相盖住；引导逐步走完；选“自动检查”；帮助 → 重新看新手引导、跳过"""
    ui, c, home = _fresh(browser, "test_first_run_tour_and_update_ask")
    page = ui.page
    try:
        login(ui)
        tour = page.locator("#tourRoot")
        try:
            tour.wait_for(state="visible", timeout=8000)
        except Exception:   # noqa: BLE001
            pass
        row(ui, "F0068", "全新安装第一次打开", "自动出现新手引导第 1 步“欢迎使用 SPC 科研控制台”", tour.count() > 0 and "欢迎" in (page.locator("#tourTitle").inner_text() if page.locator("#tourTitle").count() else ""),
            page.locator("#tourTitle").inner_text() if page.locator("#tourTitle").count() else "没有引导")
        ask = page.get_by_role("dialog", name=re.compile("要自动检查更新吗"))
        try:
            ask.wait_for(state="visible", timeout=8000)
        except Exception:   # noqa: BLE001
            pass
        shot = ui.shot("第一次打开-引导和更新询问")
        if ask.count() and ask.is_visible() and page.locator(".tour-card, #tourRoot [role=dialog], #tourRoot .tourcard").count():
            card = page.locator("#tourRoot").locator("xpath=.//*[@id='tourTitle']/..").first
            ov = overlap(card, ask.locator(".dp-modal-box"))
            row(ui, "H326", "第一次打开时新手引导和“要自动检查更新吗？”同时出现", "两个弹层不互相盖住（或一个等另一个结束再出）", ov < 4,
                f"相交面积 {ov:.0f} px²", shot)
        else:
            row(ui, "H326", "第一次打开时的两个弹层", "不互相盖住", True, f"更新询问可见={ask.count() and ask.is_visible()}；引导可见={tour.count() > 0}", shot)
        # 先回答更新询问：隐私说明、再“自动检查”（引导卡片若挡住询问的按钮，记下来，走完引导后再回答）
        def answer_ask():
            if ask.count() and ask.is_visible():
                ask.get_by_role("button", name="隐私与联网说明").click()
                pm = page.locator("#privacyModal")
                try:
                    expect(pm.locator("h3").first).to_be_visible(timeout=10000)
                except AssertionError:
                    pass
                t = page.locator("#privacyBody").inner_text()
                row(ui, "F0070", "“要自动检查更新吗？”里点“隐私与联网说明”", "打开隐私说明，写“自动检查更新：还没有决定（不会自动连）”", "还没有决定" in t, t[-80:], ui.shot("更新询问-隐私说明"))
                pm.locator("[aria-label='关闭']").click()
                still = ask.is_visible()
                row(ui, "F0070", "关掉隐私说明", "回到“要自动检查更新吗？”（询问还在，没被一起关掉）", still, f"询问可见={still}")
                if still:
                    ask.get_by_role("button", name="自动检查（每天最多一次）").click()
                    page.wait_for_timeout(1500)
                    st, j = api(ui, "GET", "/api/privacy")
                    row(ui, "F0071", "点“自动检查（每天最多一次）”", "询问关掉；服务器记成自动检查已打开", not ask.is_visible() and j.get("update_auto") is True,
                        f"询问可见={ask.is_visible()}，update_auto={j.get('update_auto')}")
            else:
                row(ui, ["F0070", "F0071"], "第一次打开约 4 秒后", "弹出“要自动检查更新吗？”", False, "没弹出")

        pending = False
        if ask.count() and ask.is_visible():
            try:
                ask.get_by_role("button", name="隐私与联网说明").click(timeout=4000)
                page.locator("#privacyModal [aria-label='关闭']").click()
            except Exception as e:   # noqa: BLE001
                pending = True
                row(ui, "H326", "引导和更新询问同时出现时，点询问里的“隐私与联网说明”", "能点（询问不被引导遮住）", False,
                    f"点不到：{str(e).splitlines()[0][:160]}", ui.shot("更新询问被引导遮住"))
        # 更新询问等引导结束后才出（int3-B13，H326 允许“一个等另一个结束再出”）：引导开着、询问还没出时，走完引导再回答
        if not pending and not (ask.count() and ask.is_visible()) and tour.count() and tour.is_visible():
            pending = True
        if not pending:
            answer_ask()
        # 走完引导：下一步 / 上一步 / 方向键 / 完成
        if tour.count():
            titles = []
            nx = page.locator("#tourNext")
            nx.click()        # 开始
            page.wait_for_timeout(800)
            titles.append(page.locator("#tourTitle").inner_text())
            page.locator("#tourPrev").click()
            page.wait_for_timeout(500)
            back = page.locator("#tourTitle").inner_text()
            row(ui, "F0067", "引导第 2 步点“上一步”", "回到第 1 步“欢迎…”", "欢迎" in back, back)
            page.keyboard.press("ArrowRight")
            page.wait_for_timeout(800)
            row(ui, "F0068", "按 → 键", "到第 2 步“1 数据中心”，数据页打开", "数据中心" in page.locator("#tourTitle").inner_text() and visible_tab_id(ui) == "tab-data",
                f"{page.locator('#tourTitle').inner_text()} / {visible_tab_id(ui)}")
            seen = []
            for k in range(20):
                if not page.locator("#tourNext").count():
                    break
                label = page.locator("#tourNext").inner_text().strip()
                ttl = page.locator("#tourTitle").inner_text()
                seen.append((ttl, visible_tab_id(ui)))
                if k in (2, 4, 6):
                    ui.shot(f"引导-{k}-{ttl[:8]}")
                page.locator("#tourNext").click()
                page.wait_for_timeout(1800 if k in (3, 5) else 700)
                if label == "完成":
                    break
            done = page.evaluate("() => localStorage.getItem('spc-tour-done')")
            row(ui, "F0068", "一路点“下一步”到“完成”", "每一步换到对应页面，最后引导关掉、记成看过", tour.count() == 0 or not tour.is_visible(),
                f"走过：{seen}；spc-tour-done={done}")
            # 示例 X̄-R 图在引导里画出来了吗
            row(ui, "F0068", "引导里“示例：一张 X̄-R 控制图”这一步", "质量控制图页画出了示例图", page.locator("#ccOut svg").count() > 0, f"#ccOut 里 svg {page.locator('#ccOut svg').count()} 个")
        if pending:
            try:
                ask.wait_for(state="visible", timeout=10000)
            except Exception:   # noqa: BLE001
                pass
            answer_ask()
        # 帮助 → 重新看新手引导 → 跳过
        page.locator("#helpMenuBtn").click()
        page.locator("#tourReplay").click()
        page.wait_for_timeout(600)
        again = page.locator("#tourRoot").count() > 0 and page.locator("#tourRoot").is_visible()
        row(ui, "F0040", "帮助 → 重新看新手引导", "引导从第 1 步重新出现", again and "欢迎" in page.locator("#tourTitle").inner_text(), "")
        if again:
            page.locator("#tourSkip").click()
            page.wait_for_timeout(300)
            row(ui, "F0066", "点“跳过引导”", "引导关掉", page.locator("#tourRoot").count() == 0 or not page.locator("#tourRoot").is_visible(), "")
        page.reload()
        page.get_by_role("navigation").wait_for()
        page.wait_for_timeout(1500)
        row(ui, "F0066", "跳过后刷新", "不再自动出现引导", page.locator("#tourRoot").count() == 0 or not page.locator("#tourRoot").is_visible(), "")
    finally:
        _finish(ui, c, home, "tests_e2e/test_g1_global.py::test_first_run_tour_and_update_ask")


def test_language_switch_global(ui):
    """语言切换：英文界面的顶栏菜单、命令面板、浮层文字；切回中文后各页都回中文；刷新保持"""
    page = ui.page
    page.locator("#langBtn").click()
    page.wait_for_timeout(400)
    row(ui, "F0042", "点“English”", "界面换成英文，按钮变成“中文”", (page.locator("#langBtn").text_content() or "").strip() == "中文",
        page.locator("#langBtn").text_content())
    page.locator("#projMenuBtn").click()
    m1 = [t.strip() for t in page.locator("#projMenu [role=menuitem]").all_text_contents()]
    page.keyboard.press("Escape")
    page.locator("#helpMenuBtn").click()
    m2 = [t.strip() for t in page.locator("#helpMenu [role=menuitem]").all_text_contents()]
    shot = ui.shot("英文-帮助菜单")
    page.keyboard.press("Escape")
    cjk = [x for x in m1 + m2 if re.search(r"[\u4e00-\u9fff]", x)]
    row(ui, ["F0042", "H306"], "英文界面：项目文件、帮助菜单", "菜单项都是英文", not cjk, f"项目文件：{m1}；帮助：{m2}", shot)
    page.keyboard.press("Control+k")
    page.wait_for_timeout(200)
    pal = page.locator(".uxpal")
    leaks = cjk_leaks(pal)
    ph = page.locator(".uxpal input").get_attribute("placeholder") or ""
    shot = ui.shot("英文-命令面板")
    row(ui, "H306", "英文界面：命令面板", "分组名、页面名、操作名、提示文字都是英文（数据集名称除外）",
        not [x for x in leaks if not re.search(r"示例|内置|NIST", x)] and not re.search(r"[\u4e00-\u9fff]", ph), f"中文：{leaks[:12]}；placeholder：{ph}", shot)
    page.keyboard.press("Escape")
    page.keyboard.press("Shift+Slash")
    lk = cjk_leaks(page.locator(".uxkeys"))
    row(ui, "H306", "英文界面：快捷键清单", "全是英文", not lk, f"{lk[:10]}", ui.shot("英文-快捷键"))
    page.keyboard.press("Escape")
    # 推荐下一步
    lk = cjk_leaks(page.locator("#nextPanel"))
    row(ui, "H306", "英文界面：推荐下一步", "全是英文", not lk, f"{lk[:10]}")
    # 隐私
    page.locator("#helpMenuBtn").click()
    page.locator("#privacyMenuItem").click()
    page.wait_for_timeout(1200)
    lk = cjk_leaks(page.locator("#privacyModal"))
    row(ui, "H306", "英文界面：隐私与联网弹窗", "全是英文", not lk, f"{lk[:10]}", ui.shot("英文-隐私"))
    page.keyboard.press("Escape")
    page.locator("#helpMenuBtn").click()
    page.locator("#updMenuItem").click()
    try:
        expect(page.locator("#updAuto")).to_be_attached(timeout=30000)
    except AssertionError:
        pass
    lk = cjk_leaks(page.locator("#updModal"))
    row(ui, "H306", "英文界面：检查更新弹窗", "全是英文", not lk, f"{lk[:10]}", ui.shot("英文-检查更新"))
    page.keyboard.press("Escape")
    # 切回中文：顶栏和侧栏回到中文
    page.locator("#langBtn").click()
    page.wait_for_timeout(400)
    side = page.locator(".sidebar").inner_text()
    row(ui, "H306", "切回中文", "侧栏又是“数据中心 / 方法设计 …”", "数据中心" in side and "方法设计" in side and "Data Center" not in side, side[:80])
    page.locator("#helpMenuBtn").click()
    m3 = [t.strip() for t in page.locator("#helpMenu [role=menuitem]").all_text_contents()]
    page.keyboard.press("Escape")
    row(ui, "H306", "切回中文后的帮助菜单", "菜单项又是中文", all(re.search(r"[\u4e00-\u9fff]", x) for x in m3), f"{m3}")
