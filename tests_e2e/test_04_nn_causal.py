"""主流程 d：神经网络编辑器、因果数据设计，以及两者在“多图对比（带故障标签的数据集）”里的使用。

1. 神经网络结构页：选模板“全连接自编码器（MLP-AE）”→ 载入模板 → 检查结构摘要（输入、输出形状，参数个数按
   全连接层 in×out+out 自己算：8→16→4→16，再加自动输出层 16→8，共 428）→ 训练并校准（模拟 AR(1) 过程，快速档）→
   结果里的控制限 h、验证 ARL₀ 在目标 370 的容差内 → “送到模拟页比较”。
2. 因果数据集页：模板“链式”→ 根因变量、故障 → 生成数据集 → 数据页看 fault 标签列：τ 之前全 0、之后全 1。
3. 多图对比与故障定位页：对比方式选“带故障标签的数据集”，选刚生成的数据集、根因那一列、标签列 fault →
   先用 Shewhart / EWMA / CUSUM 比较（应出表、出图）；再加上神经网络控制图比较
   （已知：nn_custom 在带标签比较里会报错，另一条分支在修；这里照实记录）。
"""
from __future__ import annotations

import re

from playwright.sync_api import expect

from helpers import reveal, click, fill, ds_option, arl_subpage, find_table, nav, num, select_by_text, tab, table_rows, wait_done

N, TAU = 1000, 150


def _nn_label(t, text):
    """神经网络页的输入框包在 <label> 里，可访问名称是“标签文字 + 当前值”，按开头匹配。"""
    return t.get_by_label(re.compile("^" + re.escape(text)))


def test_nn_editor_train_calibrate(ui):
    """神经网络编辑器：载入模板、检查结构（参数个数自己算）、训练并校准，ARL₀ 在容差内"""
    nav(ui, "神经网络结构")
    t = tab(ui)
    select_by_text(_nn_label(t, "模板"), "全连接自编码器")
    click(t.get_by_role("button", name="载入模板", exact=True))
    expect(t.get_by_text(re.compile("已载入模板："))).to_be_visible()
    # 结构摘要：输入 (8, 1)、输出 (8, 1)、参数个数
    expect(t.get_by_text(re.compile(r"参数个数："))).to_be_visible(timeout=15000)
    summ = t.locator("#nnSum").inner_text()
    w, p = 8, 1
    dims = [w * p, 16, 4, 16]
    expect_params = sum(a * b + b for a, b in zip(dims, dims[1:])) + (16 * w * p + w * p)
    m = re.search(r"参数个数：\s*([\d,]+)", summ)
    ui.check(m is not None and int(m.group(1).replace(",", "")) == expect_params,
             f"结构摘要“{summ}”里的参数个数应为 {expect_params}（8→16→4→16，输出层 16→8）")
    ui.check("(8, 1)" in summ, f"结构摘要“{summ}”里应有输入/输出形状 (8, 1)")
    errs = t.get_by_text(re.compile("^✗ "))
    ui.check(errs.count() == 0, f"模板结构就报错：{[e.inner_text() for e in errs.all()]}")
    ui.shot("神经网络-结构")
    btn = t.get_by_role("button", name="训练并校准", exact=True)
    expect(btn).to_be_enabled(timeout=15000)
    click(btn)
    wait_done(btn, 400)
    msg = t.locator("#nnTrainMsg")
    ui.check("err" not in (msg.get_attribute("class") or ""), f"训练报错：{msg.inner_text()}")
    res = t.locator("#nnResult")
    expect(res.locator("table").first).to_be_visible(timeout=60000)
    rows = {r[0]: r[1] for r in table_rows(find_table(res, "项目", "数值"))[1:]}
    ui.shot("神经网络-训练结果", full_page=True)
    ui.check(num(rows.get("目标 ARL₀", "0")) == 370, f"目标 ARL₀ 显示 {rows.get('目标 ARL₀')}，应为 370（单变量默认）")
    a_txt = rows.get("验证 ARL₀（± 标准误）", "")
    if ui.check("±" in a_txt, f"结果表里没有“验证 ARL₀（± 标准误）”：{rows}"):
        a, se = num(a_txt), num(a_txt.split("±")[1])
        ui.check(abs(a - 370) <= max(3 * se, 0.1 * 370), f"神经网络图验证 ARL₀ = {a} ± {se}，离目标 370 超出 max(3·SE, 10%)")
    ui.check(num(rows.get("控制限 h", "0")) > 0, f"控制限 h 应为正数：{rows.get('控制限 h')}")
    tm = num(rows.get("训练集上统计量的均值", "nan")) if rows.get("训练集上统计量的均值") else None
    ui.check(tm is not None and 0.5 < tm < 2.0, f"训练集上统计量的均值应约为 1（在控时），实际 {tm}")
    ui.check(res.locator(".figure svg").count() >= 2, "训练结果里应有损失曲线和监控图两张图")


def _make_causal(ui, name):
    nav(ui, "因果数据集")
    t = tab(ui)
    select_by_text(t.get_by_label("模板", exact=True), "链式")
    expect(t.get_by_label(re.compile("^结构方程"))).not_to_have_value("")
    expect(t.get_by_label("根因变量")).to_have_value("x2")   # 模板默认的根因
    fill(t.get_by_label("样本量 n"), str(N))
    fill(t.get_by_label(re.compile(r"^τ（第几个点开始")), str(TAU))
    fill(t.get_by_label("数据集名称（可不填）"), name)
    btn = t.get_by_role("button", name="生成数据集", exact=True)
    click(btn)
    wait_done(btn, 60)
    expect(t.get_by_text(re.compile("已存为数据集「" + re.escape(name)))).to_be_visible(timeout=30000)
    ui.shot("因果数据集-生成")


def test_causal_dataset_and_labeled_compare(ui):
    """因果数据设计生成带故障数据集，标签正确；多图对比带标签模式能用（含神经网络图，已知有问题）"""
    name = "E2E-链式-x2均值偏移"
    _make_causal(ui, name)
    # 数据页看标签列：fault 的均值 = 故障点比例 = (N − τ + 1)/N
    nav(ui, "数据")
    t = tab(ui)
    row = t.locator("#dsList tr").filter(has_text=name).first
    row.get_by_role("button", name="预览", exact=True).click()
    expect(t.get_by_role("heading", name=name, exact=True)).to_be_visible(timeout=20000)
    t.get_by_text("列概况（详细表）", exact=True).click()
    summ = {r[0]: r for r in table_rows(find_table(t, "列", "缺失", "均值"))[1:]}
    for col in ("x1", "x2", "x3", "fault"):
        ui.check(col in summ, f"因果数据集里应有列 {col}，实际：{list(summ)}")
    if "fault" in summ:
        head = table_rows(find_table(t, "列", "缺失", "均值"))[0]
        mean = num(summ["fault"][head.index("均值")])
        want = (N - TAU + 1) / N
        ui.check(abs(mean - want) < 1e-3, f"fault 列均值 {mean}，τ = {TAU} 时应为 {want:.4f}（τ 前全 0、之后全 1）")
    ui.shot("因果数据集-列概况", full_page=True)

    # 多图对比：带故障标签的数据集，先只用 Shewhart / EWMA / CUSUM
    arl_subpage(ui, "单条路径与 ARL", "Single path & ARL")
    select_by_text(tab(ui).get_by_label("预设场景"), "独立正态 · 均值小偏移")
    ok = _labeled_compare(ui, name, "x2", "基础三图")
    ui.check(ok, "带标签多图对比（Shewhart / EWMA / CUSUM）没有出结果")

    # 加上神经网络控制图：在神经网络页训练（快速档）后“送到模拟页比较”
    nav(ui, "神经网络结构")
    t = tab(ui)
    select_by_text(_nn_label(t, "模板"), "全连接自编码器")
    click(t.get_by_role("button", name="载入模板", exact=True))
    btn = t.get_by_role("button", name="训练并校准", exact=True)
    expect(btn).to_be_enabled(timeout=15000)
    click(btn)
    wait_done(btn, 400)
    expect(t.locator("#nnResult table").first).to_be_visible(timeout=60000)
    click(t.get_by_role("button", name="送到模拟页比较", exact=True))
    reveal(tab(ui).locator("#charts > div").first)   # “4. 控制图”面板默认收起：点“展开”看加进来的图
    expect(tab(ui).locator("#charts")).to_be_visible()
    n_rows = tab(ui).locator("#charts > div").count()
    ui.check(n_rows == 4, f"送到模拟页后应有 4 张图（3 张 + 神经网络），实际 {n_rows}")
    ui.shot("送到模拟页")
    ok = _labeled_compare(ui, name, "x2", "含神经网络-蒙特卡洛校准")
    ui.check(ok, "带标签多图对比加上神经网络控制图（nn_custom，蒙特卡洛校准）后没有完整结果")
    # 已知问题（另一条分支在修）：控制限校准改成“从第一阶段数据重抽样（自助法）”时 nn_custom 报错
    ok = _labeled_compare(ui, name, "x2", "含神经网络-自助法校准", calib="从第一阶段数据重抽样（自助法）")
    ui.check(ok, "已知问题：带标签多图对比 + 神经网络控制图 + 自助法校准没有完整结果")


def _labeled_compare(ui, ds_name, col, label, calib="按目标 ARL₀ 蒙特卡洛校准") -> bool:
    arl_subpage(ui, "多图对比与故障定位", "Multi-chart comparison & fault localization")
    t = tab(ui)
    mode = t.locator("select").filter(has=ui.page.locator("option", has_text="带故障标签的数据集"))
    select_by_text(mode, "带故障标签的数据集")
    select_by_text(t.get_by_label("数据集", exact=True), ds_option(ds_name))
    cols = t.get_by_label("监控的数值列（可多选）")
    cols.select_option(value=col)          # 选项文字是“x2 · 测量”这样的“列名 · 角色”
    t.get_by_label("故障标签列").select_option(value="fault")
    select_by_text(t.get_by_label("控制限校准"), calib)
    btn = t.get_by_role("button", name="开始对比", exact=True)
    click(btn)
    wait_done(btn, 400)
    msg = t.locator("#cmpMsg")
    out = t.locator("#cmpOut")
    ui.shot(f"带标签对比-{label}", full_page=True)
    if "err" in (msg.get_attribute("class") or ""):
        ui.check(False, f"带标签对比（{label}）报错：{msg.inner_text()}")
        return False
    failed = out.get_by_text(re.compile("以下控制图没有结果"))
    if failed.count():
        ui.check(False, f"带标签对比（{label}）：{failed.first.locator('xpath=..').inner_text()}")
        return False
    try:
        tbl = find_table(out, "控制图", "检出段数")
    except AssertionError as e:
        ui.check(False, f"带标签对比（{label}）没有结果表：{e}")
        return False
    rows = table_rows(tbl)
    ui.check(len(rows) - 1 >= 3, f"带标签对比（{label}）结果表行数 {len(rows) - 1}")
    long = [r[0][:60] + "…" for r in rows[1:] if len(r[0]) > 60]
    ui.check(not long, f"带标签对比（{label}）：结果表里控制图名称太长、把整张表撑开（像是把结构 JSON 当名字显示了）：{long}")
    ui.check(out.locator(".figure svg").count() >= 1, f"带标签对比（{label}）没有画出统计量图")
    return True
