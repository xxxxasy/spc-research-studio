"""g1 · 数据中心 › 因果数据集：模板、方程文本、解析并画图、因果图编辑（加变量、连边、拖小圆点连边、点系数就地改、边和节点编辑框、删除、重新排列）、
故障注入（根因、类型、δ、τ、周期、尖峰概率、过程 / 传感器故障）、实时预览、生成数据集；生成的数据导出 CSV 后用 numpy 独立核对：
回归系数、故障从 τ 开始、只传到下游、传感器故障不传播、滞后路径的开始时刻、标签列。

覆盖：功能清单 F0189–F0225；历史问题 H034–H039，以及英文界面和刷新。
"""
from __future__ import annotations

import re

import numpy as np
from playwright.sync_api import expect

from g1_support import api, check_export, export_dataset_csv, g1rec, g1_val400_final, read_csv_text, row, untested, visible_tab_id, wait_text  # noqa: F401
from helpers import cjk_leaks


def _go(ui):
    ui.page.locator(".sidebar button[data-tab='causal']:visible").first.click()
    expect(ui.page.locator("#tab-causal")).to_be_visible()
    # “模板与结构方程”“因果图”两个面板默认收起：像用户一样点面板标题旁的展开按钮
    from helpers import reveal
    for sel in ("#causalTpl", "#causalGraph"):
        reveal(ui.page.locator(sel))
    tg = ui.page.locator("#tab-causal .pu-toggle[aria-expanded='false']:visible")
    for _ in range(6):
        if not tg.count():
            break
        tg.first.click()
        ui.page.wait_for_timeout(200)
    expect(ui.page.locator("#causalGraph g.cnode").first).to_be_visible(timeout=20000)


def _node_click(ui, name):
    """点图上的一个变量：先把它滚到窗口中间（别被顶栏盖住），点节点本身（圆里的字母也是节点的一部分）。"""
    g = ui.page.locator(f"#causalGraph g.cnode[data-node='{name}']").first
    g.evaluate("e => e.scrollIntoView({block: 'center', inline: 'center'})")
    ui.page.wait_for_timeout(200)
    g.click()


def _nodes(ui):
    return ui.page.locator("#causalGraph g.cnode").evaluate_all("gs => gs.map(g => g.dataset.node)")


def _msg(ui, pat=r"\S", t=15):
    return wait_text(ui.page.locator("#causalMsg"), pat, t)


def _tpl(ui, key):
    page = ui.page
    page.locator("#causalTpl").select_option(key)
    page.wait_for_timeout(1500)


def _ols(y, X):
    X = np.column_stack([np.ones(len(y))] + list(X))
    b, *_ = np.linalg.lstsq(X, y, rcond=None)
    return b


def _gen(ui, name, n=2000, seed=1):
    page = ui.page
    page.locator("#causalN").fill(str(n))
    page.locator("#causalSeed").fill(str(seed))
    page.locator("#causalName").fill(name)
    page.locator("#causalSave").click()
    m = _msg(ui, r"已存为|须|请|不|错", 30)
    p = export_dataset_csv(ui, name, name) if "已存为" in m else None
    if p:
        _go(ui)
    return m, (read_csv_text(p) if p else [])


def test_causal_templates_and_generation(ui):
    """模板逐个选；链式模板生成 2000 行：回归系数 ≈ 0.8、x2 在 τ=150 起均值 +2、只传到 x3/x4、标签列对；传感器故障不传播；带反馈模板的滞后开始时刻"""
    page = ui.page
    _go(ui)
    shot = ui.shot("因果页-打开")
    tpl = page.locator("#causalTpl")
    opts = tpl.locator("option").evaluate_all("os => os.map(o => [o.value, o.textContent])")
    keys = [v for v, _ in opts if v]
    row(ui, ["F0190", "F0191"], "“模板”下拉框", "有 链式、分叉、汇合、带反馈的动态过程、化工过程（CSTR）和“自己写方程”", len(keys) >= 5 and opts[0][0] == "", f"{opts}", shot)
    want_nodes = {"chain": 4, "fork": 4, "collider": 4, "feedback": 3, "chemical": 6}
    for k in keys:
        _tpl(ui, k)
        nn = _nodes(ui)
        kind = page.locator("#causalKind").inner_text()
        txt = page.locator("#causalText").input_value()
        prev = page.locator("#causalPreview .figure").count()
        ok = len(nn) == want_nodes.get(k, len(nn)) and txt.strip() != "" and prev >= 1 and ("动态" in kind) == (k in ("feedback", "chemical"))
        row(ui, ["F0190", "F0209"], f"模板选“{k}”", f"方程填进文本框，图上 {want_nodes.get(k, '?')} 个变量，标出静态 / 动态，右边出实时预览", ok,
            f"变量 {nn}；{kind}；预览图 {prev} 张")
    ui.shot("CSTR模板")
    # 写法说明
    hlp = page.locator("#causalLeft details").filter(has=page.locator("summary", has_text="写法说明")).first
    hlp.locator("summary").click()
    row(ui, "F0194", "点“写法说明”", "展开写法（滞后 [t-k]、函数、噪声分布、最多 30 个变量）", hlp.evaluate("d => d.open") and "滞后" in hlp.inner_text(), hlp.inner_text()[:80])

    # 链式：x1 → x2 → x3 → x4，根因 x2 均值偏移 δ=2、τ=150（模板自带）
    _tpl(ui, "chain")
    root, ft = page.locator("#causalRoot"), page.locator("#causalFtype")
    row(ui, ["F0200", "F0201", "F0202", "F0203"], "链式模板自带的故障", "根因 x2、均值偏移、δ=2、τ=150", root.input_value() == "x2" and ft.input_value() == "mean_shift"
        and page.locator("#causalDelta").input_value() == "2" and page.locator("#causalTau").input_value() == "150",
        f"{root.input_value()} / {ft.input_value()} / {page.locator('#causalDelta').input_value()} / {page.locator('#causalTau').input_value()}")
    order = page.locator("#causalOrder").inner_text()
    row(ui, "F0209", "实时预览上方的说明", "写“生成顺序：x1 → x2 → x3 → x4”和故障标签：根因 x2，受影响 x2、x3、x4（t=150）",
        "x1 → x2 → x3 → x4" in order and "根因 x2" in order and "x1（" not in order, order[:200])
    hl = page.locator("#causalGraph g.cnode[data-node='x2'] text").all_text_contents()
    row(ui, "H034", "因果图上的根因", "x2 标成根因（红）、x3 / x4 标“τ”（受影响），x1 不标", any("根因" in t for t in hl), f"x2 节点文字 {hl}")
    m, rr = _gen(ui, "E2E-g1-链式", n=2000, seed=1)
    row(ui, ["F0210", "F0195", "F0196", "F0197", "F0207", "F0208"], "样本量 2000、种子 1、名称“E2E-g1-链式”，点“生成数据集”",
        "提示“已存为数据集「E2E-g1-链式」（2000 行）……标签列 fault、fault_type、root_cause、affected”", "已存为数据集「E2E-g1-链式」（2000 行）" in m, m[:160])
    if len(rr) == 2000:
        X = {c: np.array([float(r[c]) for r in rr]) for c in ("x1", "x2", "x3", "x4")}
        f = np.array([int(float(r["fault"])) for r in rr])
        step = (np.arange(2000) >= 149).astype(float)
        b2 = _ols(X["x2"], [X["x1"], step])
        b3 = _ols(X["x3"], [X["x2"], step])
        b4 = _ols(X["x4"], [X["x3"], step])
        d1 = X["x1"][149:].mean() - X["x1"][:149].mean()
        ok = abs(b2[1] - 0.8) < 0.06 and abs(b2[2] - 2) < 0.25 and abs(b3[1] - 0.8) < 0.06 and abs(b3[2]) < 0.25 and abs(b4[1] - 0.8) < 0.06 and abs(b4[2]) < 0.25 and abs(d1) < 0.3
        row(ui, ["F0210", "H034"], "导出后用 numpy 做回归（x2 ~ x1 + 阶跃，x3 ~ x2 + 阶跃，x4 ~ x3 + 阶跃）",
            "系数都 ≈ 0.8；x2 在 τ=150 起多出 ≈ 2（δ × 噪声标准差 1）；x3、x4 没有额外阶跃（故障只经 x2 传下去）；x1 不变", ok,
            f"x2: b={b2[1]:.3f} 阶跃={b2[2]:.3f}；x3: b={b3[1]:.3f} 阶跃={b3[2]:.3f}；x4: b={b4[1]:.3f} 阶跃={b4[2]:.3f}；x1 前后均值差 {d1:.3f}")
        lab_ok = np.array_equal(f, step.astype(int)) and all((r["root_cause"] == "x2") == (i >= 149) for i, r in enumerate(rr))
        aff = rr[1500]["affected"]
        row(ui, "F0210", "标签列", "fault：第 1–149 行 0、第 150 行起 1；root_cause 故障后是 x2；affected 列出 x2、x3、x4，不含 x1",
            lab_ok and all(v in aff for v in ("x2", "x3", "x4")) and "x1" not in aff, f"fault 和阶跃一致={np.array_equal(f, step.astype(int))}；affected=“{aff}”；fault_type=“{rr[1500].get('fault_type')}”")
    else:
        row(ui, "F0210", "导出链式数据", "2000 行", False, f"{len(rr)} 行；{m}")
    # 传感器故障：只改 x2 的观测值，x3 不受影响
    page.locator("#causalMode").select_option("sensor")
    page.wait_for_timeout(800)
    order = page.locator("#causalOrder").inner_text()
    row(ui, "F0206", "“故障方式”选“传感器故障”", "说明里写“传感器故障不进入方程，因此不向下游传播”，受影响的只有 x2", "不向下游传播" in order, order[-120:])
    m, rr = _gen(ui, "E2E-g1-链式传感器", n=2000, seed=1)
    if len(rr) == 2000:
        X = {c: np.array([float(r[c]) for r in rr]) for c in ("x2", "x3")}
        d2 = X["x2"][149:].mean() - X["x2"][:149].mean()
        d3 = X["x3"][149:].mean() - X["x3"][:149].mean()
        # 和过程故障用同一种子：x3 应和无故障时一样 → 和过程故障版本相比，x3 少了 0.8×2
        row(ui, "F0206", "传感器故障 δ=2：导出后看 x2、x3 在 τ 前后的均值差", "x2 观测值高出 ≈ 2，x3 均值不变（|差| < 0.35）", abs(d2 - 2) < 0.35 and abs(d3) < 0.35, f"x2 差 {d2:.3f}，x3 差 {d3:.3f}")
    page.locator("#causalMode").select_option("propagate")
    # 漂移 → 周期框；尖峰 → 概率框；方差放大 → δ 的说明换掉
    ft.select_option("drift")
    page.wait_for_timeout(300)
    per_lab = page.locator("#causalPeriodBox label").inner_text()
    row(ui, "F0204", "故障类型选“渐进漂移”", "出现“漂移周期（δ 每过这么多期增加一倍）”框，尖峰概率框藏起来", page.locator("#causalPeriodBox").is_visible() and "漂移周期" in per_lab and not page.locator("#causalProbBox").is_visible(), per_lab)
    ft.select_option("spike")
    page.wait_for_timeout(300)
    row(ui, "F0205", "故障类型选“尖峰”", "出现“尖峰概率”框", page.locator("#causalProbBox").is_visible() and not page.locator("#causalPeriodBox").is_visible(), "")
    page.locator("#causalProb").fill("1.5")
    m, rr = _gen(ui, "E2E-g1-尖峰概率错", n=500)
    row(ui, ["F0205", "H322"], "尖峰概率填 1.5 再生成", "不生成，说“尖峰概率须在 (0, 1] 之间”（中文）", "已存为" not in m and "尖峰概率" in m, m[:120])
    page.locator("#causalProb").fill("0.05")
    ft.select_option("variance_scale")
    page.wait_for_timeout(300)
    dl = page.locator("label[for=causalDelta]").inner_text()
    row(ui, "F0202", "故障类型选“方差放大”", "δ 的说明换成“δ（噪声方差变为 1+δ 倍）”", "1+δ" in dl, dl)
    ft.select_option("mean_shift")
    page.locator("#causalTau").fill("5000")
    m, rr = _gen(ui, "E2E-g1-tau太大", n=1000)
    row(ui, ["F0203", "H322"], "τ 填 5000（样本量 1000）", "不生成，说“τ 须在 1–1000 之间”", "已存为" not in m and "τ" in m and "1000" in m, m[:120])
    page.locator("#causalTau").fill("")
    m, rr = _gen(ui, "E2E-g1-tau空", n=1000)
    near = page.locator("#tab-causal .rs-fielderr").all_inner_texts()
    row(ui, ["F0203", "H315", "H323"], "τ 空着点“生成数据集”", "说“请填写‘τ…’”，贴在 τ 框旁，不悄悄用默认值", "请填写" in (m + " ".join(near)), f"{m[:100]}；框旁 {near}")
    page.locator("#causalTau").fill("150")
    page.locator("#causalN").fill("5")
    m, rr = _gen(ui, "E2E-g1-n太小", n=5)
    row(ui, ["F0196", "H322"], "样本量填 5", "不生成，说清样本量范围", "已存为" not in m and bool(re.search(r"样本量|n ", m)), m[:120])
    page.locator("#causalBurn").fill("-3")
    m, rr = _gen(ui, "E2E-g1-预热负", n=500)
    row(ui, ["F0198", "F0199", "H322"], "预热期填 -3", "不生成，说清预热期须 ≥ 0", "已存为" not in m and "预热" in m, m[:120])
    page.locator("#causalBurn").fill("200")
    burn_t = page.locator("#causalBurn").get_attribute("title")
    row(ui, "F0198", "预热期框的说明", "写“动态模型先丢掉这么多期再保留 n 期……”", bool(burn_t) and "预热" not in burn_t[:0] and "丢掉" in burn_t, burn_t or "")
    root.select_option("")
    page.wait_for_timeout(600)
    order = page.locator("#causalOrder").inner_text()
    row(ui, "F0200", "根因选“（不注入故障）”", "预览说明里不再有故障标签", "故障标签" not in order, order[-80:])
    m, rr = _gen(ui, "E2E-g1-无故障因果", n=300)
    row(ui, "F0210", "不注入故障时生成", "生成成功，fault 列全是 0", "已存为" in m and len(rr) == 300 and all(float(r["fault"]) == 0 for r in rr), m[:100])
    # 带反馈的动态模板：故障在下游的开始时刻按滞后路径
    _tpl(ui, "feedback")
    order = page.locator("#causalOrder").inner_text()
    mm = dict(re.findall(r"(x\d)（t=(\d+)）", order))
    want = {"x2": "150", "x3": "151", "x1": "152"}
    row(ui, "H034", "带反馈模板（x2 → x3 滞后 1，x3 → x1 滞后 1）根因 x2、τ=150", "受影响变量的开始时刻：x2 t=150、x3 t=151、x1 t=152（按方程里的滞后自己推）", mm == want, f"显示 {mm}；全文 {order[-160:]}")
    m, rr = _gen(ui, "E2E-g1-反馈", n=2000, seed=2)
    if len(rr) == 2000:
        X = {c: np.array([float(r[c]) for r in rr]) for c in ("x1", "x2", "x3")}
        # x3 = 0.5*x2[t-1] + 0.4*x3[t-1] + e3：回归核对动态系数
        b = _ols(X["x3"][1:], [X["x2"][:-1], X["x3"][:-1]])
        row(ui, "F0210", "反馈模板生成 2000 行后回归 x3[t] ~ x2[t-1] + x3[t-1]", "系数 ≈ 0.5、0.4（±0.06）", abs(b[1] - 0.5) < 0.06 and abs(b[2] - 0.4) < 0.06, f"{b[1]:.3f}, {b[2]:.3f}")
        aff = {r["affected"] for r in rr[160:170]}
        row(ui, "F0210", "反馈模板的 affected 列", "第 160 行以后列出 x1、x2、x3", any(all(v in a for v in ("x1", "x2", "x3")) for a in aff), f"{aff}")
    # 预览图导出（F0223）、相关矩阵（F0224 / F0225）、因果图导出（F0214）
    pf = page.locator("#causalPreview .figure").first
    t = pf.locator(".ftitle > span").first.inner_text() if pf.count() else ""
    row(ui, "F0223", "实时预览的时间序列图", "标题“各变量时间序列（预览 N 点，种子 …）”", t.startswith("各变量时间序列"), t)
    if pf.count():
        check_export(ui, "F0223", pf, t, "因果预览")
    gf = page.locator("#causalGraph .figure").first
    check_export(ui, "F0214", gf, "因果图", "因果图")
    corr_figs = page.locator("#tab-causal .figure .ftitle > span", has_text=re.compile("相关矩阵")).all_inner_texts()
    tbl = page.locator("#causalPreview table.causal-heat")
    if len(corr_figs) >= 2:
        row(ui, ["F0224", "F0225"], "实时预览里的相关矩阵", "有“故障前的相关矩阵”“故障后的相关矩阵”两张图", True, f"{corr_figs}")
    else:
        # 这两张图在 structviz.js 的结构视图里（不是因果页实时预览）；实时预览里只有一张相关系数表
        untested(ui, ["F0224", "F0225"], "“故障前 / 故障后的相关矩阵”两张图的导出",
                 f"因果页实时预览里只有相关系数表 {tbl.count()} 张；这两张图在数据集的结构视图里（structviz.js），本轮没有走到那里")
    # 刷新后方程和布局还在
    page.reload()
    page.get_by_role("navigation").wait_for()
    _go(ui)
    row(ui, "F0193", "刷新页面", "方程文本和模板选择保留（反馈模板）", "x3[t-1]" in page.locator("#causalText").input_value() and page.locator("#causalTpl").input_value() == "feedback",
        page.locator("#causalTpl").input_value())


def test_causal_graph_editing(ui):
    """因果图编辑：手写方程 Ctrl+Enter、有环报错（H038）、加变量、连边模式连边、拖小圆点连边（H035）、点系数数字就地改（H036）、
    边编辑框、节点编辑框（t 分布）、删边、删变量、重新排列、改动后标旧（H039）；英文界面"""
    page = ui.page
    _go(ui)
    ta = page.locator("#causalText")
    ta.fill("a = e\nb = 0.5*a + e\nc = -0.4*b + e")
    page.keyboard.press("Control+Enter")
    m = _msg(ui, "已解析", 15)
    page.wait_for_timeout(600)
    row(ui, ["F0192", "F0193"], "手写 3 行方程后按 Ctrl+Enter", "解析成功“已解析：3 个变量”，图上 a、b、c；模板变成“（自己写方程）”",
        "3 个变量" in m and sorted(_nodes(ui)) == ["a", "b", "c"] and page.locator("#causalTpl").input_value() == "", f"{m}；{_nodes(ui)}")
    # 有环：a = 0.3*c + e（同期环）→ 解析失败，图和预览不能还当新结果
    ta.fill("a = 0.3*c + e\nb = 0.5*a + e\nc = -0.4*b + e")
    page.locator("#causalParse").click()
    m = _msg(ui, r"环|循环|无环|失败|不", 15)
    page.wait_for_timeout(800)
    stale = page.locator("#tab-causal .rsnote:not(.hidden)").count() > 0 or page.locator("#tab-causal .rs-stale").count() > 0
    exp_vis = page.locator("#causalPreview .fs-expbtn:visible").count()
    shot = ui.shot("有环")
    row(ui, ["H038", "H322"], "写成有同期环的方程（a←c←b←a）点“解析并画图”", "说清“同期关系有环，反馈请用滞后项”（中文）；右边旧的图和预览标成旧结果或收起，导出按钮不能用",
        bool(re.search("环", m)) and (stale or exp_vis == 0), f"提示：{m[:120]}；旧结果标记={stale}；预览区可见导出按钮 {exp_vis} 个", shot)
    ta.fill("a = e\nb = 0.5*a + e\nc = -0.4*b + e")
    page.locator("#causalParse").click()
    _msg(ui, "已解析", 15)
    page.wait_for_timeout(600)
    # H039：改方程文本不解析 → 标旧
    ta.press("End")
    ta.type(" ")
    page.wait_for_timeout(600)
    st1 = page.locator("#tab-causal .rsnote:not(.hidden)").count() > 0 or page.locator("#tab-causal .rs-stale").count() > 0
    row(ui, "H039", "改了方程文本还没点“解析并画图”", "右边的图和预览标“旧结果”", st1, "")
    page.locator("#causalParse").click()
    _msg(ui, "已解析", 15)
    page.wait_for_timeout(600)
    # 加变量（F0211）：多一个只含噪声的变量 x4，自动进入连边模式
    page.locator("#causalAddVar").click()
    page.wait_for_timeout(1200)
    nn = _nodes(ui)
    pressed = page.locator("#causalAddEdge").get_attribute("aria-pressed")
    hint = page.locator("#causalHint").inner_text()
    row(ui, "F0211", "点“＋ 变量”", "图上多一个变量 x4（方程“x4 = e…”），自动进入连边模式（“＋ 因果边”按下）", len(nn) == 4 and pressed == "true" and "x4" in ta.input_value(), f"{nn}；aria-pressed={pressed}；{hint[:60]}")
    # 连边模式：点 c 再点 x4 → x4 = coef*c + e
    new = [x for x in nn if x not in ("a", "b", "c")][0]
    _node_click(ui, "c")
    page.wait_for_timeout(200)
    _node_click(ui, new)
    page.wait_for_timeout(1500)
    txt = ta.input_value()
    row(ui, "F0212", f"连边模式下先点 c、再点 {new}", f"多一条 c → {new} 的边，方程里 {new} 含 c", bool(re.search(rf"^{new}\s*=.*\bc\b", txt, re.M)), txt.replace("\n", " | "))
    page.keyboard.press("Escape")
    page.keyboard.press("Escape")
    row(ui, "F0212", "按 Esc", "退出连边模式", page.locator("#causalAddEdge").get_attribute("aria-pressed") == "false", page.locator("#causalAddEdge").get_attribute("aria-pressed") or "")
    # H035：从 a 右边的小圆点直接拖到 x4 上（一次拖动连一条边）
    h = page.locator("#causalGraph g.chandle[data-handle='a'] circle").bounding_box()
    t = page.locator(f"#causalGraph g.cnode[data-node='{new}'] circle").first.bounding_box()
    if h and t:
        page.mouse.move(h["x"] + h["width"] / 2, h["y"] + h["height"] / 2)
        page.mouse.down()
        for k in range(1, 11):
            page.mouse.move(h["x"] + (t["x"] + t["width"] / 2 - h["x"]) * k / 10, h["y"] + (t["y"] + t["height"] / 2 - h["y"]) * k / 10)
        page.mouse.up()
        page.wait_for_timeout(1500)
    txt = ta.input_value()
    row(ui, "H035", f"按住 a 右边的小圆点拖到 {new} 上松开", f"一次就连上 a → {new}（不用先点“＋ 因果边”）", bool(re.search(rf"^{new}\s*=.*\ba\b", txt, re.M)), txt.replace("\n", " | "), ui.shot("拖小圆点连边"))
    # H036 / F0217：点边上的系数数字就地改
    lab = page.locator("#causalGraph g.clabel[data-edge='a>b>0']")
    lab.dispatch_event("pointerdown")
    page.wait_for_timeout(300)
    inl = page.locator("#causalInline")
    ci = inl.locator("input.ci-coef")
    row(ui, ["H036", "F0217"], "点 a → b 边上的系数“0.5”", "就地弹出小框，系数框里是 0.5，提示“Enter 保存，Esc 取消，↑↓ 每次 ±0.1”",
        inl.is_visible() and ci.input_value() == "0.5" and "Enter 保存" in (ci.get_attribute("title") or ""), f"{ci.input_value() if ci.count() else ''}；{ci.get_attribute('title') if ci.count() else ''}")
    ci.press("ArrowUp")
    ci.press("ArrowUp")
    row(ui, "F0217", "按两次 ↑", "变成 0.7", ci.input_value() == "0.7", ci.input_value())
    ci.press("Enter")
    page.wait_for_timeout(1500)
    row(ui, "F0217", "按 Enter", "方程里 b = 0.7*a + …", bool(re.search(r"^b\s*=\s*0\.7\s*\*\s*a", ta.input_value(), re.M)), ta.input_value().replace("\n", " | "))
    lab = page.locator("#causalGraph g.clabel[data-edge='a>b>0']")
    lab.dispatch_event("pointerdown")
    page.wait_for_timeout(300)
    inl = page.locator("#causalInline")
    inl.locator("input.ci-coef").fill("0")
    inl.locator("input.ci-coef").press("Enter")
    page.wait_for_timeout(300)
    hint = page.locator("#causalHint").inner_text()
    row(ui, ["F0217", "H322"], "系数改成 0 按 Enter", "不改，提示“系数为 0 就没有这条因果边了；要去掉它请点‘删除’”", "系数为 0" in hint and inl.is_visible(), hint)
    inl.locator("input.ci-lag").fill("2")
    inl.locator("input.ci-coef").fill("0.6")
    inl.locator("input.ci-coef").press("Enter")
    page.wait_for_timeout(1500)
    row(ui, "F0218", "就地框里滞后填 2、系数 0.6，Enter", "方程变成 b = 0.6*a[t-2] + …，模型变成动态", bool(re.search(r"0\.6\s*\*\s*a\[t-2\]", ta.input_value())) and "动态" in page.locator("#causalKind").inner_text(),
        ta.input_value().replace("\n", " | "))
    lab = page.locator("#causalGraph g.clabel[data-edge='a>b>2']")
    lab.dispatch_event("pointerdown")
    page.wait_for_timeout(300)
    page.locator("#causalInline").get_by_role("button", name="删除").click()
    page.wait_for_timeout(1500)
    row(ui, "F0219", "就地框里点“删除”", "a → b 这条边没了（b 的方程里不再有 a）", not re.search(r"^b\s*=.*\ba\b", ta.input_value(), re.M), ta.input_value().replace("\n", " | "))
    # 边编辑框（点边的线）F0215 / F0216
    edge = page.locator("#causalGraph g.cedge:not(.clabel)").first
    edge.dispatch_event("pointerdown")
    page.wait_for_timeout(300)
    ed = page.locator("#causalEditor")
    if ed.is_visible() and ed.get_by_role("button", name="应用").count():
        head = ed.locator("b").first.inner_text()
        nums = ed.locator("input[type=number]")
        nums.nth(0).fill("-0.9")
        ed.get_by_role("button", name="应用").click()
        page.wait_for_timeout(1500)
        fr, to = [s.strip() for s in head.split("→")]
        row(ui, "F0215", f"点边 {head} 的线，编辑框里系数改 -0.9，点“应用”", f"方程里 {to} = -0.9*{fr}…", bool(re.search(rf"^{to}\s*=.*-0\.9\s*\*\s*{fr}", ta.input_value(), re.M)), ta.input_value().replace("\n", " | "))
        page.locator("#causalGraph g.cedge:not(.clabel)").first.dispatch_event("pointerdown")
        page.wait_for_timeout(300)
        n_e = page.locator("#causalGraph g.clabel").count()
        page.locator("#causalEditor").get_by_role("button", name="删除这条边").click()
        page.wait_for_timeout(1500)
        row(ui, "F0216", "边编辑框点“删除这条边”", "少一条边", page.locator("#causalGraph g.clabel").count() == n_e - 1, f"{n_e} → {page.locator('#causalGraph g.clabel').count()}")
    else:
        row(ui, ["F0215", "F0216"], "点一条边的线", "弹出边编辑框（系数、滞后、应用、删除这条边）", False, ed.inner_text()[:80] if ed.count() else "")
    # 节点编辑框 F0220–F0222
    page.locator("#causalGraph g.cnode[data-node='c'] circle").first.dispatch_event("pointerdown")
    page.locator("#causalGraph svg").first.dispatch_event("pointerup")
    page.wait_for_timeout(400)
    ed = page.locator("#causalEditor")
    if ed.is_visible() and ed.locator("select").count():
        ed.locator("select").select_option("t")
        df = ed.locator("input[title='t 分布自由度']")
        row(ui, "F0220", "点变量 c，分布选“t 分布”", "出现“自由度”框（提示 t 分布自由度）", df.is_visible(), "")
        df.fill("4")
        ed.locator("input[type=number]").first.fill("2")
        ed.get_by_role("button", name="应用").click()
        page.wait_for_timeout(1500)
        row(ui, "F0221", "噪声标准差 2、t 分布自由度 4，点“应用”", "方程里写成 c ~ t(2, df=4)", bool(re.search(r"c\s*~\s*t\(\s*2(\.0)?\s*,\s*df\s*=\s*4", ta.input_value())), ta.input_value().replace("\n", " | "))
        page.locator(f"#causalGraph g.cnode[data-node='{new}'] circle").first.dispatch_event("pointerdown")
        page.locator("#causalGraph svg").first.dispatch_event("pointerup")
        page.wait_for_timeout(400)
        page.locator("#causalEditor").get_by_role("button", name="删除这个变量").click()
        page.wait_for_timeout(1500)
        row(ui, "F0222", f"点变量 {new}，点“删除这个变量”", f"{new} 和连到它的边都没了", new not in _nodes(ui) and not re.search(rf"^{new}\s*=", ta.input_value(), re.M), f"{_nodes(ui)}")
    else:
        row(ui, ["F0220", "F0221", "F0222"], "点一个变量", "弹出节点编辑框（噪声标准差、分布、应用、删除这个变量）", False, ed.inner_text()[:80] if ed.count() else "没出现")
    # 重新排列 F0213
    before = page.locator("#causalGraph g.cnode circle").evaluate_all("cs => cs.map(c => c.getAttribute('cx') + ',' + c.getAttribute('cy'))")
    a = page.locator("#causalGraph g.cnode[data-node='a'] circle").first.bounding_box()
    if a:
        page.mouse.move(a["x"] + a["width"] / 2, a["y"] + a["height"] / 2)
        page.mouse.down()
        page.mouse.move(a["x"] + 120, a["y"] + 60, steps=8)
        page.mouse.up()
        page.wait_for_timeout(300)
    moved = page.locator("#causalGraph g.cnode circle").evaluate_all("cs => cs.map(c => c.getAttribute('cx') + ',' + c.getAttribute('cy'))")
    page.locator("#causalRelayout").click()
    page.wait_for_timeout(500)
    after = page.locator("#causalGraph g.cnode circle").evaluate_all("cs => cs.map(c => c.getAttribute('cx') + ',' + c.getAttribute('cy'))")
    row(ui, "F0213", "拖动变量 a 后点“重新排列”", "拖动能移动节点；重新排列后回到自动布局", moved != before and after != moved, f"拖前 {before}；拖后 {moved}；重排 {after}")
    # 英文界面
    page.locator("#langBtn").click()
    page.wait_for_timeout(800)
    lk = [x for x in cjk_leaks(page.locator("#tab-causal")) if not re.search(r"E2E", x)]
    attrs = page.evaluate("""() => [...document.querySelectorAll('#tab-causal [title], #tab-causal [aria-label], #tab-causal [placeholder]')]
        .filter(e => e.offsetParent !== null || e.closest('svg')).flatMap(e => ['title','aria-label','placeholder'].map(a => e.getAttribute(a) || '')).filter(t => /[\\u4e00-\\u9fff]/.test(t)).map(t => t.slice(0, 30))""")
    svgt = page.locator("#causalGraph svg title").all_text_contents()
    svgt = [x for x in svgt if re.search(r"[\u4e00-\u9fff]", x)]
    row(ui, "H306", "英文界面：因果数据集页", "标签、按钮、图例、提示、图上节点的悬停说明都是英文", not lk and not attrs and not svgt,
        f"文字 {lk[:10]}；属性 {attrs[:6]}；图上悬停 {svgt[:4]}", ui.shot("因果-英文", full_page=True))
    page.locator("#langBtn").click()
