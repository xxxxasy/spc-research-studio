"""第 4 组验收用例的公共工具：把每一步的结果对应到功能清单行号（F….）和历史问题编号（H…），写进 JSON。

每个用例用 rec 夹具：
    rec.step(["F0942", "H285"], "工具箱 › AI 助手", "怎么点", "应该怎样", fn)
fn 里正常走完、没有 ui.check 失败、没有新的浏览器报错 → 通过；ui.check 失败或抛异常 → 有问题（同时记进 ui.checks，
用例最后照常报“有问题”）；rec.untested([...], 页面, 操作, 原因) 记“没测”。
用例结束时写 E2E_OUT/g4rows/<用例名>.json，并把同样的内容放进 pytest 的 user_properties（junit.xml 里能看到）。

为什么区分“脚本找不到元素”和“软件问题”：fn 抛出的 Playwright 超时会写进“实际”，由人看截图判断；
迭代时脚本问题都修掉，留下的才算软件问题（见 E2E-findings-g4.md）。
"""
from __future__ import annotations

import json
import re
import time
import traceback
from typing import Callable, List, Optional

import pytest

from conftest import OUT

ROWS_DIR = OUT / "g4rows"


class Rec:
    def __init__(self, ui, request):
        self.ui, self.request = ui, request
        self.rows: List[dict] = []
        self.name = ui.name

    # ------------------------------------------------------------ 一步
    def step(self, ids, page: str, action: str, expected: str, fn: Callable[[], Optional[str]],
             shot: bool = True, fatal: bool = False, expect_err: Optional[str] = None) -> bool:
        ui = self.ui
        keep_panels_open(ui)
        n_checks, n_prob = len(ui.checks), len(ui.problems)
        t0 = time.time()
        actual, status, err = "", "通过", ""
        try:
            got = fn()
            actual = str(got) if got is not None else ""
        except Exception as e:   # noqa: BLE001 —— 一步失败不挡后面的步骤
            status = "有问题"
            err = f"{type(e).__name__}: {str(e)[:1500]}"
            ui.checks.append(f"[{'/'.join(ids)}] {action}：出错 {err[:600]}")
        if expect_err:   # 这一步故意触发的报错（例如故意调一个会被拒绝的接口）：不算软件问题
            keep = [p for p in ui.problems[n_prob:] if not re.search(expect_err, p["text"])]
            ui.problems[n_prob:] = keep
        new_checks = ui.checks[n_checks:]
        new_prob = ui.problems[n_prob:]
        if new_checks or new_prob:
            status = "有问题"
        if new_checks:
            actual = (actual + "；" if actual else "") + "；".join(c[:500] for c in new_checks)
        if new_prob:
            actual = (actual + "；" if actual else "") + "浏览器报错：" + " | ".join(f"[{p['kind']}] {p['text'][:300]}" for p in new_prob[:5])
        sname = ui.shot(re.sub(r"\W+", "_", "-".join(ids))[:40] + ("-有问题" if status != "通过" else "")) if (shot or status != "通过") else ""
        self.rows.append({"ids": list(ids), "页面": page, "操作步骤": action, "应有结果": expected,
                          "实际结果": actual or ("和应有结果一致" if status == "通过" else ""), "状态": status,
                          "截图": sname, "错误": err, "耗时s": round(time.time() - t0, 1), "用例": self.name})
        if fatal and status != "通过":
            pytest.fail(f"关键步骤没走通，后面的步骤依赖它：{action}：{actual[:800]}", pytrace=False)
        return status == "通过"

    def untested(self, ids, page: str, action: str, why: str) -> None:
        self.rows.append({"ids": list(ids), "页面": page, "操作步骤": action, "应有结果": "", "实际结果": why,
                          "状态": "没测", "截图": "", "错误": "", "耗时s": 0, "用例": self.name})

    def save(self) -> None:
        ROWS_DIR.mkdir(parents=True, exist_ok=True)
        (ROWS_DIR / f"{self.name}.json").write_text(json.dumps(self.rows, ensure_ascii=False, indent=1), encoding="utf-8")
        for r in self.rows:
            self.request.node.user_properties.append(("+".join(r["ids"]), f"{r['状态']}｜{r['操作步骤'][:80]}"))


@pytest.fixture
def rec(ui, request):
    r = Rec(ui, request)
    keep_panels_open(ui)   # 用例开头（步骤之外的准备动作）也要能点到收起面板里的控件
    yield r
    try:
        r.save()
    except Exception:   # noqa: BLE001
        traceback.print_exc()


# ---------------------------------------------------------------- 收起的面板
_KEEP_OPEN_JS = """() => {
  const openAll = () => document.querySelectorAll('main > section.tab:not(.hidden) .pu-box.pu-collapsed').forEach(b => {
    if (b._pu && typeof b._pu.set === 'function') b._pu.set(true, false); });
  openAll();
  if (window.__g4KeepOpen) return;
  window.__g4KeepOpen = new MutationObserver(() => openAll());
  window.__g4KeepOpen.observe(document.body, {subtree: true, attributes: true, attributeFilter: ['class']});
}"""


def keep_panels_open(ui) -> None:
    """控制台的设置面板默认收起或出结果后自动收起（要点标题旁的箭头展开）；收起 / 展开本身不是第 4 组要测的功能，
    这里像用户点开箭头一样把当前页收起的面板都打开（ctrl.set(true)，不写进本机记忆），并在本页一直保持打开，
    免得每一步都先找展开按钮。刷新页面后下一步开始时会重新挂上。"""
    try:
        ui.page.evaluate(_KEEP_OPEN_JS)
    except Exception:   # noqa: BLE001
        pass


# ---------------------------------------------------------------- 小工具
def msg_text(loc) -> str:
    try:
        return (loc.inner_text() or "").strip()
    except Exception:   # noqa: BLE001
        return ""


def with_confirm(ui, answer: bool, fn):
    """页面里的 window.confirm() 按 answer 回答（conftest 的弹窗处理器总是点“确定”，测“取消”时用这个）。"""
    if answer:
        return fn()
    ui.page.evaluate("() => { window.__g4c = window.confirm; window.confirm = () => false; }")
    try:
        return fn()
    finally:
        ui.page.evaluate("() => { if (window.__g4c) window.confirm = window.__g4c; }")


def dataset_names(ui) -> List[str]:
    """浏览器里当前的数据集列表（页面全局 DATASETS，和侧栏、数据页显示的是同一份）。"""
    return ui.page.evaluate("() => (typeof DATASETS !== 'undefined' ? DATASETS : []).map(d => d.name)")


def dataset_ids(ui) -> dict:
    return ui.page.evaluate("() => Object.fromEntries((typeof DATASETS !== 'undefined' ? DATASETS : []).map(d => [d.name, d.id]))")


def api(ui, path: str, body: dict | None = None):
    """在页面里用同一个登录 Cookie 调接口（只用来准备数据或读状态核对，不代替用户操作）。"""
    return ui.page.evaluate("""async ([p, b]) => { const r = await fetch(p, {method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(b || {})}); const t = await r.text(); try { return {status: r.status, json: JSON.parse(t)}; }
        catch (e) { return {status: r.status, text: t.slice(0, 2000)}; } }""", [path, body or {}])


def api_get(ui, path: str):
    return ui.page.evaluate("""async (p) => { const r = await fetch(p); const t = await r.text();
        try { return {status: r.status, json: JSON.parse(t)}; } catch (e) { return {status: r.status, text: t.slice(0, 2000)}; } }""", path)


CJK = re.compile(r"[\u4e00-\u9fff]")


def attr_leaks(scope) -> List[str]:
    """英文界面里 aria-label / title / placeholder 还是中文的元素（只看可见的）。"""
    return scope.evaluate("""s => { const out = [];
      s.querySelectorAll('[aria-label],[title],[placeholder]').forEach(e => {
        const r = e.getBoundingClientRect(); if (!r.width || !r.height) return;
        for (const a of ['aria-label', 'title', 'placeholder']) { const v = e.getAttribute(a);
          if (v && /[\\u4e00-\\u9fff]/.test(v)) out.push(a + '=' + v.slice(0, 80)); } });
      return out.slice(0, 40); }""")


# ---------------------------------------------------------------- 侧栏导航（工具箱在底部图标行、部分页收在“更多”里）
PAGE_EN = {"一键流程": "One-click flows", "AI 助手": "AI assistant", "研究笔记本": "Research notebook", "研究档案": "Research profile",
           "教程": "Tutorials", "使用指南": "User guide", "文献知识库": "Literature knowledge base", "论文初稿": "Paper draft",
           "报告与项目": "Report & project", "绘图": "Diagrams", "导出项目": "Export project", "数据": "Data",
           "质量控制图": "Control charts", "首页": "Home", "ARL 实验": "ARL experiments", "分析": "Analysis"}


def go(ui, zh: str):
    """打开侧栏里的一页：先找导航里看得见的按钮；收在“更多”里就先点“更多”；工具箱的页在侧栏底部的图标行（按无障碍名称找）。
    返回当前显示的页（main > section.tab:not(.hidden)）。"""
    from playwright.sync_api import expect
    page = ui.page
    names = [zh, PAGE_EN.get(zh, zh)] if ui.lang == "en" else [zh]
    rx = re.compile(r"^\s*(" + "|".join(re.escape(n) for n in names) + r")\s*(\d+\s*)?$")   # “报告与项目”后面可能带条数角标
    nav = page.get_by_role("navigation")
    cur = page.locator("main > section.tab:not(.hidden)")
    for attempt in range(3):
        b = nav.get_by_role("button", name=rx)
        if b.count() and b.first.is_visible():
            b.first.click()
            expect(cur).to_be_visible()
            return cur
        tb = page.get_by_role("toolbar").get_by_role("button", name=rx)
        if tb.count() and tb.first.is_visible():
            tb.first.click()
            expect(cur).to_be_visible()
            return cur
        more = nav.get_by_role("button", name=re.compile(r"^(更多|More)"))
        opened = False
        for i in range(more.count()):
            m = more.nth(i)
            if m.is_visible() and m.get_attribute("aria-expanded") != "true":
                m.click()
                opened = True
        if not opened:
            # 窄窗口：侧栏只列出当前模块的页，先点模块名换过去
            mod = page.evaluate("""names => { const p = Object.keys(PAGE_TITLES).find(k => names.includes(PAGE_TITLES[k])); const m = p && moduleOf(p); return m ? m.name : null; }""", names)
            head = nav.get_by_role("button", name=re.compile(r"^\s*" + re.escape(mod) + r"\s*$")) if mod else None
            if head is not None and head.count() and head.first.is_visible():
                head.first.click()
                continue
            break
    raise AssertionError(f"侧栏里找不到“{'/'.join(names)}”这一页的入口（导航、“更多”和底部图标行都找过了）")
