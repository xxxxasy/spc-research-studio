"""feat3：AI 工具省略参数时用的“界面默认值”，在真实浏览器里打开页面、不改任何设置时读出来核对。

AI 工具这一层（spc_lab/studio/assistant.py、ai_tools.py）按下面这些值补上模型没给的参数：
- 模拟页（单条路径与 ARL）：随机种子 20261212、目标在控 ARL₀ 370（单变量）、精度“标准”、τ > 1 的口径“条件 CED”、
  机器学习图训练样本重复 1 次；VSI 面板目标 ARL₀ 370.4；
- 质量控制图页：判异规则“西方电气 4 条”（we）；机器学习监控：随机种子 1、自助法路径数 2000、保留比例 0.3。
补充实验 4 写的“控制图页默认只用规则 1”“机器学习监控页种子 0”与页面不符，这里在浏览器里读页面实际显示的值。
只读表单的初始值，不点计算，也不改任何东西。
"""
from __future__ import annotations

import re

from helpers import arl_subpage, tab
from g2util import go, show

SIM = [("随机种子（相同种子结果可复现）", "20261212"), ("τ > 1 时的口径", "conditional"),
       ("机器学习图：训练样本重复次数", "1"), ("目标 ARL₀（定 h）", "370.4")]


def test_g1_feat3_page_defaults(ui):
    """不改设置时各页的默认值：与 AI 工具省略参数时补上的值相同"""
    arl_subpage(ui, "单条路径与 ARL", "Single path & ARL")
    page = ui.page
    for label, want in SIM:
        box = page.get_by_label(label, exact=True)
        got = box.first.input_value() if box.count() else None
        ui.check(got == want, f"模拟页“{label}”：页面显示 {got!r}，AI 工具的默认值是 {want!r}")
    tgt = tab(ui).get_by_label(re.compile(r"^目标在控 ARL₀"))
    got = tgt.first.input_value() if tgt.count() else None
    ui.check(got == "370", f"模拟页“目标在控 ARL₀”（单变量）：页面显示 {got!r}，应为 '370'")
    prec = tab(ui).get_by_label("精度", exact=True)
    got = prec.first.input_value() if prec.count() else None
    ui.check(got == "std", f"模拟页“精度”：页面选的是 {got!r}，应为 'std'（标准：5000 / 5000 / 3000 次）")
    ui.shot("模拟页默认值")

    t = go(ui, "质量控制图")
    rules = t.get_by_label("判异规则", exact=True)
    got = rules.first.input_value() if rules.count() else None
    ui.check(got == "we", f"质量控制图页“判异规则”：页面选的是 {got!r}；AI 工具 control_chart 不给 rules 时用 'we'")
    panel = t.locator("#mlccPanel")
    show(panel)
    if panel.count() and not panel.evaluate("e => e.open"):
        panel.locator("summary").first.click()
    for label, want in (("随机种子", "1"), ("自助法路径数", "2000"), ("其中保留不训练的比例（定控制限用）", "0.3")):
        box = panel.get_by_label(label, exact=True)
        got = box.first.input_value() if box.count() else None
        ui.check(got == want, f"机器学习监控“{label}”：页面显示 {got!r}，AI 工具 ml_monitor 的默认值是 {want!r}")
    ui.shot("质量控制图页默认值")
