"""feat1 其余缺口：G6 多个试验一起做（带标签对比）、G3 旧故障自检和机理大类、G11 第一阶段只用前几行。

1. 多个试验：三份构造好的“试验”（第一阶段 100 行随机正态，之后正常段全是 0，故障前分别放 1、2、3 个离群点、
   故障后各放 1 个，故障段 301–350）。三张单变量图都只在离群点上报警，所以合计表里每张图
   “检出 3/3、故障前 6/600、故障后 3/450”是确定的；每个试验一行的明细也逐个核对。
   再勾“参考数据用其余各试验的第一阶段”跑一遍：说明里写明留一法。
2. 旧故障自检：两列数据，六段历史故障（“阀门”三段只偏第 1 列，“泵”三段只偏第 2 列，各偏 4σ）。
   留一法每段都应判对（6/6），总猜最常见的标签只能对 3 段；按机理大类再自检一次也是 6/6。
3. 第一阶段只用前几行：同一份数据填“前 399 行” 与 另外导入只含前 399 行的数据，T² 的第一阶段 UCL 一样，
   且和按 Beta 分布自己算的 UCL = (m−1)²/m · B(1−α; p/2, (m−p−1)/2) 一致。
"""
from __future__ import annotations

import csv
import math
import re

import numpy as np
from playwright.sync_api import expect

from conftest import OUT
from helpers import (arl_subpage, click, ds_option, fill, find_table, nav, num, reveal, select_by_text, tab, table_rows,
                     wait_done)
from test_01_import import _import


def _write(path, header, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f); w.writerow(header); w.writerows(rows)


def _nav(ui, mod_zh, tab_id):
    """侧栏里的页面按钮（只找看得见的那个）。模块收起时先点模块标题；页面收在模块的“更多”里时点“更多”。"""
    navb = ui.page.get_by_role("navigation")
    btns = navb.locator(f'button[data-tab="{tab_id}"]:visible')
    mod = navb.locator(f'.navmod:has(button[data-tab="{tab_id}"])').first
    if btns.count() == 0 and mod.locator("button.modhead").get_attribute("aria-expanded") == "false":
        mod.locator("button.modhead").click()
    if btns.count() == 0:
        mod.get_by_role("button", name=re.compile(r"^\s*(更多|More)")).click()
    expect(btns.first).to_be_visible(timeout=10000)
    btns.first.click()
    expect(tab(ui)).to_be_visible()


def _imp(ui, path, name):
    _import(ui, path, name)
    ui.page.keyboard.press("Escape")


def test_batch_of_runs_totals(ui):
    """多个试验一起做：合计表“检出 3/3、故障前 6/600、故障后 3/450”，明细逐个核对；留一法参考数据能跑"""
    names = []
    for k in range(3):
        rng = np.random.default_rng(300 + k)
        n = 500
        x = np.zeros(n); x[:100] = np.round(rng.standard_normal(100), 4)
        lab = np.zeros(n, dtype=int); lab[300:350] = 1; x[300:350] = 50.0
        x[[150 + 40 * j for j in range(k + 1)]] = 50.0          # 故障前 k+1 个离群点
        x[420] = 50.0                                            # 故障后 1 个
        p = OUT / "inputs" / f"feat1_batch_{k}.csv"
        _write(p, ["x", "fault"], [[x[i], lab[i]] for i in range(n)])
        names.append(f"E2E-feat1-试验{k + 1}")
        _imp(ui, p, names[-1])
    arl_subpage(ui, "单条路径与 ARL", "Single path & ARL")
    select_by_text(tab(ui).get_by_label("预设场景"), "独立正态 · 均值小偏移")
    arl_subpage(ui, "多图对比与故障定位", "Chart comparison & fault localization")
    t = tab(ui)
    t.locator("#cmpMode").select_option(value="labeled")
    select_by_text(t.get_by_label("数据集", exact=True), ds_option(names[0]))
    t.get_by_label("监控的数值列（可多选）").select_option(value="x")
    t.get_by_label("故障标签列", exact=True).select_option(value="fault")
    fill(t.get_by_label("第一阶段行数（估计参数用）"), "100")
    other = t.get_by_label(re.compile("^一起评价的其他试验"))
    vals = [o.get_attribute("value") for o in other.locator("option").all()
            if re.match(r"E2E-feat1-试验[23]（", (o.text_content() or "").strip())]
    ui.check(len(vals) == 2, f"“一起评价的其他试验”里应能选到试验 2、3，实际 {len(vals)}")
    other.select_option(value=vals)
    btn = t.get_by_role("button", name="开始对比", exact=True)
    click(btn); wait_done(btn, 600)
    msg = t.locator("#cmpMsg")
    if not ui.check("err" not in (msg.get_attribute("class") or ""), f"对比报错：{msg.inner_text()}"):
        return
    out = t.locator("#cmpOut")
    expect(out.get_by_role("heading", name="所有试验合计")).to_be_visible(timeout=30000)
    rows = table_rows(find_table(out, "控制图", "试验数", "检出段数（95% 区间）"))
    head = rows[0]
    ui.check(len(rows) - 1 == 3, f"合计表应有 3 张图，实际 {len(rows) - 1}")
    for r in rows[1:]:
        ui.check(r[head.index("试验数")] == "3", f"{r[0]}：试验数 {r[head.index('试验数')]}，应为 3")
        ui.check(r[head.index("检出段数（95% 区间）")].startswith("3/3"), f"{r[0]}：检出段数 {r[head.index('检出段数（95% 区间）')]}，应为 3/3")
        ui.check(r[head.index("故障前误报（比例）")].replace(" ", "").startswith("6/600"), f"{r[0]}：故障前误报 {r[head.index('故障前误报（比例）')]}，应为 6 / 600（1+2+3 个离群点）")
        ui.check(r[head.index("故障后误报（比例）")].replace(" ", "").startswith("3/450"), f"{r[0]}：故障后误报 {r[head.index('故障后误报（比例）')]}，应为 3 / 450")
    out.get_by_text("每个试验的结果", exact=True).click()
    det = table_rows(out.locator("details").filter(has_text="每个试验的结果").locator("table").first)
    dh = det[0]
    for r in det[1:]:
        k = int(re.search(r"试验(\d)", r[0]).group(1))
        ui.check(r[dh.index("故障前误报")].replace(" ", "") == f"{k}/200", f"{r[0]} / {r[1]}：故障前误报 {r[dh.index('故障前误报')]}，应为 {k} / 200")
    ui.check(len(det) - 1 == 9, f"明细应有 3 个试验 × 3 张图 = 9 行，实际 {len(det) - 1}")
    ui.check("3/3 个试验完成" in out.text_content(), "解读里应写 3/3 个试验完成")
    ui.shot("多个试验合计", full_page=True)
    # 留一法：每个试验的参考数据 = 其余两个试验的前 100 行
    select_by_text(t.get_by_label("控制限校准"), "用样本外参考数据重抽样")
    t.get_by_label(re.compile("多个试验一起评价时，每个试验的参考数据用其余各试验的第一阶段")).check()
    click(btn); wait_done(btn, 600)
    if not ui.check("err" not in (msg.get_attribute("class") or ""), f"留一法对比报错：{msg.inner_text()}"):
        return
    expect(out.get_by_role("heading", name="所有试验合计")).to_be_visible(timeout=30000)
    ui.check("用其余各试验的第一阶段" in out.text_content() or "其余试验的第一阶段" in out.text_content(), "说明里应写明每个试验用其余试验的第一阶段校准")
    ui.shot("多个试验留一法", full_page=True)


def test_alarm_selfcheck_and_groups(ui):
    """旧故障自检：六段历史故障留一法 6/6 判对，总猜最常见的标签 3/6；机理大类层面也 6/6"""
    rng = np.random.default_rng(77)
    n = 1000
    X = np.round(rng.standard_normal((n, 2)), 4)
    lab = ["正常"] * n
    for j, (a, name, col) in enumerate([(300, "阀门", 0), (400, "泵", 1), (500, "阀门", 0), (600, "泵", 1), (700, "阀门", 0), (800, "泵", 1)]):
        X[a:a + 20, col] += 4
        for i in range(a, a + 20):
            lab[i] = name
    X[900:, 0] += 4
    p = OUT / "inputs" / "feat1_alarm.csv"
    _write(p, ["v1", "v2", "记录"], [[X[i, 0], X[i, 1], lab[i]] for i in range(n)])
    _imp(ui, p, "E2E-feat1-旧故障")
    _nav(ui, "案例应用", "alarm")
    t = tab(ui)
    select_by_text(t.get_by_label("数据集", exact=True), ds_option("E2E-feat1-旧故障"))
    t.get_by_label(re.compile("^变量列")).select_option(value=["v1", "v2"])
    fill(t.get_by_label(re.compile("^参考数据行数")), "250")
    fill(t.get_by_label(re.compile("^从第几行起找报警")), "880")      # 解释最后那段没记录的偏移，六段旧故障都不和它重叠
    t.get_by_label(re.compile("^历史故障记录列")).select_option(value="记录")
    chk = t.get_by_label(re.compile("先用已标的旧故障做自检"))
    reveal(chk); chk.check()
    fill(t.get_by_label(re.compile("^机理大类")), "阀门 = 流量问题\n泵 = 振动问题")
    btn = t.get_by_role("button", name="解释报警", exact=True)
    click(btn); wait_done(btn, 300)
    msg = t.locator("#alMsg")
    if not ui.check("err" not in (msg.get_attribute("class") or ""), f"解释报警报错：{msg.inner_text()}"):
        return
    out = t.locator("#alOut")
    for lv in ("标签", "机理大类"):
        h = out.get_by_role("heading", name=f"旧故障自检（按{lv}，留一法）")
        if not ui.check(h.count() == 1, f"没有“旧故障自检（按{lv}）”这一节"):
            continue
        box = h.locator("xpath=..")
        txt = box.text_content()
        ui.check("6 段判对 6 段" in txt, f"按{lv}自检：应为 6 段判对 6 段：{txt[:200]}")
        ui.check("能对 3 段" in txt, f"按{lv}自检：总猜最常见的应只能对 3 段：{txt[:200]}")
        rows = {r[0]: r for r in table_rows(box.locator("table").first)[1:]}
        want = {"阀门": "3", "泵": "3"} if lv == "标签" else {"流量问题": "3", "振动问题": "3"}
        for k, v in want.items():
            ui.check(k in rows and num(rows[k][1]) == int(v) and num(rows[k][2]) == int(v), f"按{lv}自检表里「{k}」应为 3 段、判对 3 段：{rows.get(k)}")
    ui.shot("旧故障自检", full_page=True)


def _beta_upper(a, b, alpha):
    """Beta(a, b) 的上 α 分位数：在细网格上对密度做梯形积分（和软件无关的独立算法）。"""
    x = np.linspace(1e-9, 0.5, 400001)
    lp = (a - 1) * np.log(x) + (b - 1) * np.log1p(-x) - (math.lgamma(a) + math.lgamma(b) - math.lgamma(a + b))
    pdf = np.exp(lp)
    cdf = np.concatenate([[0.0], np.cumsum(0.5 * (pdf[1:] + pdf[:-1]) * np.diff(x))])
    return float(np.interp(1 - alpha, cdf, x))


def test_phase1_only_first_rows(ui):
    """多元与测量 · 第一阶段只用前 399 行：UCL 与截出前 399 行的数据相同，并与 Beta 分布的 UCL 一致"""
    rng = np.random.default_rng(88)
    X = np.round(rng.standard_normal((600, 3)), 4); X[450:, 0] += 3
    _write(OUT / "inputs" / "feat1_p1_all.csv", ["a", "b", "c"], X.tolist())
    _write(OUT / "inputs" / "feat1_p1_cut.csv", ["a", "b", "c"], X[:399].tolist())
    _imp(ui, OUT / "inputs" / "feat1_p1_all.csv", "E2E-feat1-全部600行")
    _imp(ui, OUT / "inputs" / "feat1_p1_cut.csv", "E2E-feat1-前399行")
    _nav(ui, "案例应用", "msa")
    res = {}
    for name, rows in (("E2E-feat1-全部600行", "399"), ("E2E-feat1-前399行", "")):
        t = tab(ui)
        select_by_text(t.get_by_label("数据集", exact=True), ds_option(name))
        t.get_by_label(re.compile("^变量列")).select_option(value=["a", "b", "c"])
        t.get_by_label("阶段", exact=True).select_option(value="phase1")
        box = t.get_by_label(re.compile("^第一阶段只用前几行"))
        expect(box).to_be_visible()
        fill(box, rows)
        btn = t.get_by_role("button", name="开始分析", exact=True)
        click(btn); wait_done(btn, 120)
        tb = table_rows(find_table(t.locator("#msaOut"), "项目", "数值"))
        res[name] = {r[0]: r[1] for r in tb[1:]}
        ui.shot(f"第一阶段-{name}", full_page=True)
    a, b = res["E2E-feat1-全部600行"], res["E2E-feat1-前399行"]
    ui.check(num(a.get("观测数", "0")) == 399 and num(a.get("用于估计参数的行数 m", "0")) == 399, f"只用前 399 行：观测数 / m 显示 {a.get('观测数')} / {a.get('用于估计参数的行数 m')}")
    ui.check(a.get("第一阶段 UCL（Beta 分布）") == b.get("第一阶段 UCL（Beta 分布）"),
             f"填“前 399 行”的 UCL {a.get('第一阶段 UCL（Beta 分布）')} 应和只含前 399 行的数据 {b.get('第一阶段 UCL（Beta 分布）')} 一样")
    m, p, alpha = 399, 3, 0.0027
    want = (m - 1) ** 2 / m * _beta_upper(p / 2, (m - p - 1) / 2, alpha)
    got = num(a.get("第一阶段 UCL（Beta 分布）", "nan"))
    ui.check(abs(got - want) < 2e-3 * want, f"第一阶段 UCL = {got}，按 Beta 分布自己算 {want:.4f}")
    ui.check(a.get("报警点数") == b.get("报警点数"), f"报警点数 {a.get('报警点数')} 与截出数据的 {b.get('报警点数')} 应相同")
