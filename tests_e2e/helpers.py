"""像用户一样操作页面的小工具：按可见文字、role、label 找元素；中英文界面共用一套用例。"""
from __future__ import annotations

import re
import time
from typing import Iterable, List, Optional

from playwright.sync_api import Locator, Page, expect
from playwright.sync_api import TimeoutError as PlaywrightTimeout

# ---------------------------------------------------------------------------- 中英文
# 用例里写中文界面上的文字；英文界面用下面这张表（按英文界面上实际该显示的文字写）。
EN = {
    # 侧栏
    "首页": "Home", "数据": "Data", "因果数据集": "Causal datasets", "神经网络结构": "Neural network structure",
    "质量控制图": "Control charts", "导出项目": "Export project",
    "报告与项目": "Report & project",
    # 数据页
    "导入文件": "Import a file", "导入为数据集": "Import as dataset", "数据集名称（可不填）": "Dataset name (optional)",
    "预览": "Preview", "导出 CSV": "Export CSV", "删除": "Delete", "保存到我的数据集": "Save to My datasets",
    "列概况（详细表）": "Column summary (detailed table)", "我的数据集": "My datasets",
    # 控制图页
    "数据集": "Datasets", "关闭": "Close", "控制图": "Chart", "数据列": "Data column", "子组": "Subgroups", "子组大小": "Subgroup size",
    "画控制图": "Draw chart", "平滑系数 λ": "Smoothing constant λ",
    "加入报告": "Add to report",
    "已自动保存到“我的数据集”": "Saved automatically to “My datasets”", "已保存到“我的数据集”": "Saved to “My datasets”",
}


def tr(ui, zh: str) -> str:
    return EN.get(zh, zh) if ui.lang == "en" else zh


# ---------------------------------------------------------------------------- 页面
def side(ui_or_page, key: str) -> Optional[str]:
    """像用户一样从侧栏打开一页（key 是按钮的 data-tab）。模块默认收起：看不见按钮时先点一次模块标题。
    返回是怎么点到的（“直接点”/“先展开模块”）；侧栏里根本没有这个按钮时返回 None，什么都不点。"""
    page = getattr(ui_or_page, "page", ui_or_page)
    btn = page.locator(f".sidebar button[data-tab='{key}']").first
    if not btn.count():
        return None
    how = "直接点"
    if not btn.is_visible():
        page.locator(f".sidebar .navmod:has(button[data-tab='{key}']) .modhead").first.click()
        how = "先展开模块"
        expect(btn).to_be_visible(timeout=5000)
    btn.click()
    return how


def nav(ui, zh: str) -> None:
    """点左侧导航里的一页（按按钮文字；所在模块收起时先展开）。"""
    name = tr(ui, zh)
    # 按文字找（收起的模块里的按钮也算）。先找名字正好相同的（后面可带角标数字），再找开头相同的
    pages = ui.page.locator(".sidebar button[data-tab]")
    btn = pages.filter(has_text=re.compile(r"^\s*" + re.escape(name) + r"\s*\d*\s*$"))
    if not btn.count():
        btn = pages.filter(has_text=re.compile(r"^\s*" + re.escape(name)))
    assert btn.count(), f"侧栏里没有“{name}”"
    side(ui, btn.first.get_attribute("data-tab"))
    expect(tab(ui)).to_be_visible()


def tab(ui) -> Locator:
    """当前显示的那一页（主区域里没有隐藏的 section）。"""
    return ui.page.locator("main > section.tab:not(.hidden)")


def arl_key(name: str) -> str:
    """仿真实验三页的名字（中文或英文）→ 页面编号。"""
    for rx, key in ((r"单条路径|Single path", "sim"), (r"校准|[Cc]alibration", "sweep"), (r"多图对比|[Cc]omparison", "cmp")):
        if re.search(rx, name):
            return key
    raise AssertionError(f"不认识的仿真实验页：{name}")


def arl_subpage(ui, zh_name: str, en_name: str) -> None:
    """打开仿真实验里的一页：单条路径与 ARL / 校准与偏移扫描 / 多图对比与故障定位（侧栏里各有一项；旧名字“ARL₀ 校准与偏移扫描”也认）。"""
    key = arl_key(zh_name)
    assert side(ui, key) is not None, f"侧栏里没有“{zh_name}”"
    expect(ui.page.locator(f"#tab-{key}")).to_be_visible()


def reveal(loc: Locator) -> None:
    """元素在收起的面板或 <details> 里时，像用户一样点面板标题旁的展开按钮（或 summary）把它打开。"""
    try:
        loc.first.wait_for(state="attached", timeout=15000)
    except Exception:   # noqa: BLE001
        return
    for _ in range(5):
        if loc.first.is_visible():
            return
        mark = loc.first.evaluate("""e => {
          let n = e, target = null;
          while (n) {
            if (n.classList && n.classList.contains('pu-collapsed') && n._pu) target = n._pu.toggle;
            else if (n.tagName === 'DETAILS' && !n.open) target = n.querySelector(':scope > summary');
            // 出结果后设置栏自动收起：像用户一样点结果上方的“改设置”
            else if (n.classList && n.classList.contains('formcollapsed') && n.children[0] && n.children[0].contains(e))
              target = [...n.closest('section').querySelectorAll('.setbtn, .uxformtog')].find(b => b.offsetParent) || target;
            n = n.parentElement;
          }
          if (!target) return false;
          target.setAttribute('data-e2e-reveal', '1'); return true; }""")
        if not mark:
            return
        page = loc.page
        t = page.locator("[data-e2e-reveal]").first
        t.click()
        t.evaluate("e => e.removeAttribute('data-e2e-reveal')")


def fill(loc: Locator, value: str) -> None:
    reveal(loc)
    loc.fill(str(value))


def click(loc: Locator) -> None:
    reveal(loc)
    loc.click()


def select_by_text(sel: Locator, text, exact: bool = False) -> str:
    """下拉框里选文字包含（或等于）text 的那一项（text 也可以是正则）；返回选中的选项文字。"""
    reveal(sel)
    expect(sel).to_be_enabled()
    deadline = time.time() + 15
    while True:
        opts = sel.locator("option").all()
        for o in opts:
            t = (o.text_content() or "").strip()
            hit = text.search(t) if isinstance(text, re.Pattern) else ((t == text) if exact else (text in t))
            if hit:
                v = o.get_attribute("value")
                sel.select_option(value=v)
                return t
        if time.time() > deadline:
            names = [(o.text_content() or "").strip() for o in opts]
            raise AssertionError(f"下拉框里没有“{text}”，现有选项：{names[:40]}")
        time.sleep(0.3)


def option_texts(sel: Locator) -> List[str]:
    return [(o.text_content() or "").strip() for o in sel.locator("option").all()]


def table_rows(tbl: Locator) -> List[List[str]]:
    """表格每一行的单元格文字（含表头行）。"""
    return tbl.evaluate("t => [...t.rows].map(r => [...r.cells].map(c => (c.textContent || '').trim()))")


def find_table(scope: Locator, *headers: str) -> Locator:
    """范围内第一张表头里含有全部 headers 的表。"""
    tables = scope.locator("table")
    n = tables.count()
    for i in range(n):
        t = tables.nth(i)
        head = " | ".join(table_rows(t)[0]) if t.locator("tr").count() else ""
        if all(h in head for h in headers):
            return t
    raise AssertionError(f"没找到表头含 {headers} 的表格（共 {n} 张表）")


def num(text: str) -> float:
    """从显示的文字里取第一个数（支持 −、全角负号）。"""
    m = re.search(r"[-−]?\d+(?:\.\d+)?(?:e[-+]?\d+)?", (text or "").replace("−", "-").replace(",", ""))
    if not m:
        raise AssertionError(f"文字里没有数字：{text!r}")
    return float(m.group(0).replace("−", "-"))


def wait_done(btn: Locator, timeout: float = 120) -> None:
    """计算按钮先变成不可点（计算中），再恢复可点（算完）。"""
    t0 = time.time()
    try:
        expect(btn).to_be_disabled(timeout=3000)
    except AssertionError:
        pass   # 很快就算完了
    # 算完有两种样子：按钮恢复可点；或者设置栏自动收起、按钮跟着藏起来（结果上方出现“改设置”）
    folded = btn.page.locator("main > section.tab:not(.hidden) .setbtn[aria-expanded=false]")
    while True:
        if (btn.count() == 0 or not btn.first.is_visible()) and folded.count() and folded.first.is_visible():
            return
        try:      # 按钮可能正好在“看得见”和“能不能点”两次查询之间被收起：短等一下，查不到就重来
            if btn.count() and btn.first.is_visible() and btn.first.is_enabled(timeout=1000):
                return
        except PlaywrightTimeout:
            continue
        if time.time() - t0 > timeout:
            raise AssertionError(f"{timeout} 秒内没算完")
        time.sleep(0.2)


CJK = re.compile(r"[\u4e00-\u9fff]")


def cjk_leaks(scope: Locator, limit: int = 8) -> List[str]:
    """英文界面里还露着中文的可见文字片段（数据本身的中文列名、数据集名除外，由调用方过滤）。"""
    texts = scope.evaluate("""s => {
      const out = []; const w = document.createTreeWalker(s, NodeFilter.SHOW_TEXT);
      while (w.nextNode()) { const n = w.currentNode, p = n.parentElement; const t = (n.nodeValue || '').trim();
        if (!t || !p) continue; const st = getComputedStyle(p); const r = p.getBoundingClientRect();
        if (st.display === 'none' || st.visibility === 'hidden' || r.width === 0 || r.height === 0) continue;
        if (p.closest('select, option, script, style, svg')) continue;
        out.push(t); }
      return out; }""")
    return [t for t in texts if CJK.search(t)][:limit * 10]


def visible_text(loc: Locator) -> str:
    return loc.inner_text()


def ds_option(name: str) -> "re.Pattern":
    """数据集下拉框的选项文字是“名称（N 行）”/“名称 (N rows)”：按名称整段匹配，免得 A 匹配到 A-另一份。"""
    return re.compile("^" + re.escape(name) + r"\s*[（(]")


def panel(scope: Locator, heading: str) -> Locator:
    """范围内标题是 heading 的那个面板（同一页有几个面板都有“数据集”下拉框时用它限定）。"""
    return scope.locator(".panel").filter(has=scope.page.get_by_role("heading", name=heading)).first


def open_settings(ui) -> None:
    """出结果后设置栏会自动收起：像用户一样点结果上方的“改设置”把它打开（没收起就什么都不做）。"""
    b = ui.page.locator("main > section.tab:not(.hidden) .setbtn[aria-expanded=false]")
    if b.count() and b.first.is_visible():
        b.first.click()


def choose_chart(ui, scope: Locator, prefix: str) -> str:
    """质量控制图页的“控制图”是卡片式选择器（原生下拉框藏起来了）：点当前图旁的“更换”→ 搜索 → 点卡片。
    prefix 是图名开头（I-MR、X̄-R、EWMA、CUSUM，中英文界面相同）。返回选中后原生下拉框里的选项文字。"""
    open_settings(ui)
    cur = scope.get_by_role("button", name=re.compile(r"(更换|Change)\s*$"))
    reveal(cur)
    cur.click()
    q = scope.get_by_role("textbox", name=re.compile("选择控制图|Choose a chart"))
    expect(q).to_be_visible()
    q.fill(prefix)
    card = scope.get_by_role("button", name=re.compile(r"^\s*" + re.escape(prefix) + r"(?:\s|图)(?!.*(?:更换|Change)\s*$)"))
    card.first.click()
    expect(q).to_be_hidden()
    sel = scope.get_by_label("控制图" if ui.lang == "zh" else "Chart", exact=True)
    txt = sel.evaluate("s => s.options[s.selectedIndex].textContent")
    assert txt.startswith(prefix), f"想选 {prefix}，实际选中“{txt}”"
    return txt
