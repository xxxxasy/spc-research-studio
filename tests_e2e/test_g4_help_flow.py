"""第 4 组：工具箱 › 教程、工具箱 › 使用指南、工具箱 › 一键流程。

一键流程用自己导入的数据跑“单变量过程体检”：I 图 CL / UCL / LCL 按教科书公式（σ = MR̄ / 1.128）、
过程能力 Cp / Cpk / Pp / Ppk 按定义（组内 σ = MR̄ / d₂，整体 σ = 样本标准差）用 numpy 自己算，和页面对照。
"""
from __future__ import annotations

import json
import re

import numpy as np
import pytest
from playwright.sync_api import expect

from conftest import OUT
from g4_lib import attr_leaks, go, msg_text, rec, with_confirm  # noqa: F401
from helpers import cjk_leaks, ds_option, select_by_text
from test_02_control_charts import _import_cc, read_figures
from test_g4_ai import make_csv

PH, PG, PF = "工具箱 › 教程", "工具箱 › 使用指南", "工具箱 › 一键流程"


def test_help_tutorials(ui, rec):
    """教程页：目录按钮跳到对应教程、每个“打开……”按钮打开对应页面、各模块入门引导（上一步 / 下一步 / 完成 / 不再提示 / 重新开启）、常见问题"""
    t = go(ui, "教程")
    body = t.locator("#helpBody")
    expect(body.locator(".helpcard").first).to_be_visible(timeout=10000)

    def toc():
        btns = body.locator(".helptoc button")
        n = btns.count()
        cards = body.locator(".helpcard[id^='help-']").filter(has_not=ui.page.locator("#help-guides")).count()
        bad = []
        for i in range(n):
            b = btns.nth(i)
            label = b.inner_text().strip()
            b.click()
            ui.page.wait_for_timeout(700)
            title = re.sub(r"^\d+\.\s*", "", label)
            card = body.locator(".helpcard").filter(has=ui.page.get_by_role("heading", name=re.compile(re.escape(title)))).first
            top = card.evaluate("e => e.getBoundingClientRect().top")
            if not (-5 <= top <= 400):
                bad.append(f"{label}（卡片顶在 {top:.0f}px）")
        ui.check(not bad, "点目录后没滚到对应教程：" + "；".join(bad[:5]))
        return f"{n} 个目录按钮，{cards} 张教程卡片"
    rec.step(["F1038"], PH, "依次点教程页顶部目录里的每个按钮", "页面滚到对应教程卡片", toc)

    def open_buttons():
        n = body.locator(".helpcard button.primary").count()
        bad, seen = [], []
        for i in range(n):
            go(ui, "教程")
            b = tab_body(ui).locator(".helpcard button.primary").nth(i)
            label = b.inner_text().strip()
            m = re.match(r"^打开“(.+)”$", label)
            if not m:
                bad.append(f"按钮文字“{label}”")
                continue
            b.click()
            ui.page.wait_for_timeout(500)
            cur = ui.page.locator("main > section.tab:not(.hidden)").get_attribute("id")
            crumb = ui.page.locator("#crumb").inner_text()
            seen.append(f"{m.group(1)}→{cur}")
            if cur == "tab-help" or m.group(1) not in crumb and crumb not in m.group(1):
                bad.append(f"“{label}”打开了 {cur}（面包屑 {crumb}）")
        ui.check(not bad, "“打开……”按钮不对：" + "；".join(bad[:6]))
        return "；".join(seen)
    rec.step(["F1039"], PH, "依次点每个教程下面的“打开“某页””按钮", "打开对应的页面（面包屑和按钮上写的页名一致）", open_buttons)

    def guides():
        go(ui, "教程")
        card = tab_body(ui).locator("#help-guides")
        b = card.get_by_role("button", name="打开并演示引导")
        n = b.count()
        out = []
        for i in range(n):
            go(ui, "教程")
            tab_body(ui).locator("#help-guides").get_by_role("button", name="打开并演示引导").nth(i).click()
            cm = ui.page.get_by_role("region").filter(has=ui.page.locator(".coachtext"))
            expect(cm).to_be_visible(timeout=5000)
            steps = re.search(r"1 / (\d+)", cm.inner_text())
            k = int(steps.group(1)) if steps else 1
            for s in range(1, k):
                cm.get_by_role("button", name="下一步").click()
                expect(cm).to_contain_text(f"{s + 1} / {k}")
            if k > 1:
                cm.get_by_role("button", name="上一步").click()
                expect(cm).to_contain_text(f"{k - 1} / {k}")
                cm.get_by_role("button", name="下一步").click()
            cm.get_by_role("button", name="完成").click()
            expect(cm).to_be_hidden()
            out.append(f"引导 {i + 1}：{k} 步")
        ui.check(n >= 4, f"只有 {n} 个模块入门引导")
        return "；".join(out)
    rec.step(["F1033", "F1034", "F1036"], PH, "“各模块入门引导”里依次点“打开并演示引导”，下一步到最后、上一步、再下一步、完成", "跳到该模块页并显示引导卡片（1 / N）；上一步 / 下一步换页；完成后关闭", guides)

    def dont_show():
        go(ui, "教程")
        tab_body(ui).locator("#help-guides").get_by_role("button", name="打开并演示引导").first.click()
        cm = ui.page.get_by_role("region").filter(has=ui.page.locator(".coachtext"))
        expect(cm).to_be_visible(timeout=5000)
        cm.get_by_role("button", name="不再提示").click()
        expect(cm).to_be_hidden()
        ui.page.evaluate("() => localStorage.setItem('spc-guide-seen', '{}')")
        go(ui, "AI 助手")
        go(ui, "数据")
        ui.page.wait_for_timeout(500)
        shown = ui.page.get_by_role("region").filter(has=ui.page.locator(".coachtext")).count()
        ui.check(shown == 0, "选了“不再提示”后打开模块页还是弹出了引导")
        go(ui, "教程")
        tog = tab_body(ui).locator("#guideToggle")
        ui.note(f"选了不再提示后，教程页按钮写的是“{tog.inner_text()}”")
        tog.click()
        expect(tog).to_contain_text("引导会再次弹出")
        go(ui, "数据")
        ui.page.wait_for_timeout(500)
        shown2 = ui.page.get_by_role("region").filter(has=ui.page.locator(".coachtext")).count()
        ui.check(shown2 == 1, "点“重新开启自动引导”后第一次打开数据页没有弹出引导")
        if shown2:
            ui.page.get_by_role("region").filter(has=ui.page.locator(".coachtext")).get_by_role("button", name="关闭").click()
        return f"不再提示后弹出 {shown} 个；重新开启后 {shown2} 个"
    rec.step(["F1035", "F1037"], PH, "在引导卡片上点“不再提示”，再打开模块页；回教程页点“重新开启自动引导”后再打开数据页", "不再提示后不弹；重新开启后第一次打开又弹出", dont_show)

    def faq():
        go(ui, "教程")
        txt = tab_body(ui).locator(".helpfaq").inner_text()
        ui.check("不要自己在浏览器里输入 127.0.0.1" in txt or "127.0.0.1" not in txt, "常见问题让用户自己在浏览器里打开 127.0.0.1:8765")
        ui.check("我的数据集" in txt, "常见问题没有说明“我的数据集”会保存")
        ui.check("关掉就没了" not in txt, "常见问题还写着“关掉就没了”，和“我的数据集”自动保存矛盾")
        return txt[:200]
    rec.step(["H301"], PH, "读教程页底部的“常见问题”", "不让用户手动输入 127.0.0.1:8765；写明存进“我的数据集”的数据下次还在；没有“关掉就没了”", faq)


def tab_body(ui):
    return ui.page.locator("#helpBody")


def test_user_guide(ui, rec):
    """使用指南页：目录、筛选标题、点目录跳到章节"""
    t = go(ui, "使用指南")
    box = t.locator("#guideBox")

    def toc_filter():
        toc = box.get_by_role("navigation", name="目录")
        expect(toc).to_be_visible(timeout=15000)
        links = toc.get_by_role("link")
        n = links.count()
        ui.check(n >= 10, f"目录只有 {n} 条")
        f = toc.get_by_role("searchbox", name="筛选标题")
        f.fill("数据")
        vis = [x for x in links.all() if x.is_visible()]
        ui.check(0 < len(vis) < n and all("数据" in x.inner_text() for x in vis), f"筛选“数据”后显示 {len(vis)} 条：{[x.inner_text() for x in vis][:5]}")
        target = vis[min(2, len(vis) - 1)]
        name = target.inner_text().strip()
        target.click()
        ui.page.wait_for_timeout(1200)
        h = box.locator(".guide-h").filter(has_text=name).first
        top = h.evaluate("e => e.getBoundingClientRect().top")
        ui.check(-5 <= top <= 450, f"点目录“{name}”后章节标题在 {top:.0f}px（没滚到）")
        f.fill("没有这个标题zzz")
        vis2 = [x for x in links.all() if x.is_visible()]
        ui.check(len(vis2) == 0, f"筛选不存在的词还显示 {len(vis2)} 条")
        f.fill("")
        return f"{n} 条；筛选“数据”{len(vis)} 条；跳到“{name}”"
    rec.step(["F1040"], PG, "使用指南页：看目录，在“筛选标题”里输入“数据”，点其中一条；再输入不存在的词", "只显示含“数据”的标题；点了滚到那一节；不存在时一条都不显示", toc_filter)


def flow_page(ui):
    t = go(ui, "一键流程")
    return t


def test_flow(ui, rec):
    """一键流程：内置流程、换数据集和列、运行（数字和 numpy 对照）、换数据集后结果标旧、字段保留、默认列、h=0、存成自己的流程、删除"""
    src = OUT / "inputs" / f"g4-flow-{ui.lang}.csv"
    x = make_csv(src, 50, 4601, col="厚度")
    name = f"G4-流程-厚度-{ui.lang}"
    _import_cc(ui, src, name)
    src2 = OUT / "inputs" / f"g4-flow2-{ui.lang}.csv"
    make_csv(src2, 40, 4602, col="厚度")
    name2 = f"G4-流程-另一份-{ui.lang}"
    _import_cc(ui, src2, name2)
    t = flow_page(ui)

    def templates():
        opts = t.get_by_label("流程", exact=True).locator("option").all_inner_texts()
        for want in ("单变量过程体检", "子组数据过程体检", "多元过程监控 + 报警解释", "试验数据分析", "预测 + 残差监控"):
            ui.check(want in opts, f"流程下拉框里没有“{want}”：{opts}")
        select_by_text(t.get_by_label("流程", exact=True), "单变量过程体检")
        desc = t.locator("#flowDesc").inner_text()
        ds = t.get_by_label("数据集", exact=True)
        cur = ds.evaluate("s => s.options[s.selectedIndex] ? s.options[s.selectedIndex].textContent : ''")
        ui.check("均值偏移" in cur, f"选“单变量过程体检”后没有自动选示例数据，数据集是“{cur}”")
        return f"{len(opts)} 个流程；说明：{desc[:60]}；数据集：{cur}"
    rec.step(["F0918"], PF, "看“流程”下拉框，选“单变量过程体检”", "有 5 个内置流程；显示流程说明并自动选好示例数据", templates)

    def run_uni():
        select_by_text(t.get_by_label("数据集", exact=True), ds_option(name))
        select_by_text(t.get_by_label("数据列", exact=True), re.compile(r"^厚度(\s|$)"))
        t.get_by_label("规格下限 LSL（可不填）").fill("2.40")
        t.get_by_label("规格上限 USL（可不填）").fill("2.62")
        t.get_by_role("button", name="运行流程").click()
        expect(t.locator("#flowMsg")).to_contain_text("流程跑完了", timeout=90000)
        out = t.locator("#flowOut")
        steps = out.locator(".flowstep").count()
        ui.check(steps == 3, f"填了规格限应跑 3 步，结果里有 {steps} 步")
        mrbar = np.abs(np.diff(x)).mean()
        sw, so, mu = mrbar / 1.128, x.std(ddof=1), x.mean()
        figs = read_figures(out.locator("#flowStep2"))
        if figs:
            lab = figs[0]["labels"]
            for k, v in (("CL", mu), ("UCL", mu + 3 * sw), ("LCL", mu - 3 * sw)):
                ui.check(k in lab and abs(lab[k] - v) <= 0.003 * 3 * sw + 2e-4, f"I 图 {k} 显示 {lab.get(k)}，教科书公式 {v:.5f}")
        else:
            ui.check(False, "第 2 步（I-MR 控制图）没有图")
        cap = out.locator("#flowStep3 table").first
        rows = {r[0]: r for r in cap.evaluate("t => [...t.rows].map(r => [...r.cells].map(c => c.textContent.trim()))")} if cap.count() else {}
        lsl, usl = 2.40, 2.62
        exp = {"Cp / Pp": ((usl - lsl) / (6 * sw), (usl - lsl) / (6 * so)),
               "Cpk / Ppk": (min(usl - mu, mu - lsl) / (3 * sw), min(usl - mu, mu - lsl) / (3 * so))}
        for k, (cw, co) in exp.items():
            if k not in rows:
                ui.check(False, f"过程能力表里没有“{k}”一行：{list(rows)}")
                continue
            gw, go_ = float(rows[k][1]), float(rows[k][2])
            ui.check(abs(gw - cw) <= 0.0015, f"{k} 组内显示 {gw}，按 σ=MR̄/1.128 算得 {cw:.4f}")
            ui.check(abs(go_ - co) <= 0.0015, f"{k} 整体显示 {go_}，按样本标准差算得 {co:.4f}")
        summ = out.locator("ol.flowsum").inner_text()
        return f"{steps} 步；{summ[:150]}"
    rec.step(["F0919", "F0920"], PF, "数据集换成自己导入的那份、数据列选“厚度”、填 LSL 2.40 / USL 2.62，点“运行流程”", "依次跑 3 步；I 图 CL/UCL/LCL、Cp/Cpk/Pp/Ppk 和 numpy 按教科书公式算的一致", run_uni)

    def stale_after_change():
        select_by_text(t.get_by_label("数据集", exact=True), ds_option(name2))
        ui.page.wait_for_timeout(600)
        out = t.locator("#flowOut")
        stale = out.evaluate("o => o.classList.contains('rs-stale') || !!o.closest('.rs-stale') || parseFloat(getComputedStyle(o).opacity) < 1")
        note = t.get_by_role("status").filter(has_text=re.compile("旧结果"))
        ui.check(stale or note.count() > 0, "换数据集后，右边还是上一次流程的结果，没有标旧")
        add = out.get_by_role("button", name=re.compile("加入报告"))
        if add.count():
            if not add.first.is_disabled():
                add.first.click()
                ui.page.wait_for_timeout(300)
            ui.check("加入报告" not in add.first.inner_text() or add.first.is_disabled(), f"结果标旧后点“加入报告”：按钮写“{add.first.inner_text()}”")
        return f"标旧：{stale}；提示 {note.count()} 处"
    rec.step(["H281"], PF, "跑完流程后把数据集换成另一份", "右边旧结果变灰并写“旧结果”，“加入报告”不能把旧结果收进去", stale_after_change)

    def fields_keep():
        select_by_text(t.get_by_label("数据集", exact=True), ds_option(name))
        t.get_by_label("规格下限 LSL（可不填）").fill("9.97")
        go(ui, "数据")
        tt = flow_page(ui)
        v = tt.get_by_label("规格下限 LSL（可不填）").input_value()
        ui.check(v == "9.97", f"切到别页再回来，规格下限从 9.97 变成了“{v}”")
        return v
    rec.step(["H282"], PF, "规格下限填 9.97，切到数据页再回来", "填的值还在", fields_keep)

    def default_cols():
        select_by_text(t.get_by_label("流程", exact=True), "子组数据过程体检")
        select_by_text(t.get_by_label("数据集", exact=True), ds_option(name))
        col = t.get_by_label("测量值列", exact=True)
        by = t.get_by_label("子组列", exact=True)
        cv = col.evaluate("s => s.value")
        bv = by.evaluate("s => s.value")
        ui.check(cv == "厚度", f"默认列名不在数据里时，测量值列默认选了“{cv}”（应选测量列“厚度”，不选序号）")
        by.select_option(cv)
        t.get_by_role("button", name="运行流程").click()
        expect(t.locator("#flowMsg")).to_contain_text(re.compile("同一列|请"), timeout=10000)
        m = msg_text(t.locator("#flowMsg"))
        ui.check("同一列" in m, f"数据列和子组列选同一列时：{m}")
        return f"测量值列默认 {cv}，子组列默认 {bv}；同列提示：{m[:60]}"
    rec.step(["H283"], PF, "选“子组数据过程体检”，数据集换成只有“序号、厚度”两列的那份；把子组列改成和测量值列相同再运行", "测量值列默认选“厚度”而不是序号；同一列时提示不能既当数据又当子组", default_cols)

    def h_zero():
        select_by_text(t.get_by_label("流程", exact=True), "预测 + 残差监控")
        select_by_text(t.get_by_label("数据集", exact=True), ds_option(name))
        t.get_by_label("预测步数", exact=True).fill("0")
        t.get_by_label("季节周期（无季节填 0）", exact=True).fill("0")
        with ui.page.expect_request(re.compile(r"/api/stats/forecast$"), timeout=30000) as rq:
            t.get_by_role("button", name="运行流程").click()
        body = json.loads(rq.value.post_data or "{}")
        expect(t.locator("#flowMsg")).to_contain_text("流程跑完了", timeout=90000)
        ui.check(body.get("h") == 0, f"预测步数填 0，发出去的请求里 h = {body.get('h')}（应为 0，不能悄悄换成 12）")
        step1 = t.locator("#flowStep1").inner_text()
        return f"h={body.get('h')}；第 1 步：{step1[:100]}"
    rec.step(["H284"], PF, "“预测 + 残差监控”里预测步数填 0 后运行", "请求里 h = 0（填 0 不悄悄变成 12），结果说明清楚", h_zero,
             expect_err=r"/api/stats/forecast|status of 4\d\d")

    def save_recent():
        n0 = t.get_by_label("流程", exact=True).locator("option").count()
        # 起名字用的是 window.prompt：像用户一样直接按“确定”用默认名（conftest 的弹窗处理器不填文字，会当成没起名）
        ui.page.evaluate("() => { window.__g4p = window.prompt; window.prompt = (m, d) => d; }")
        t.get_by_role("button", name="把最近做过的分析存成流程").click()
        ui.page.evaluate("() => { if (window.__g4p) window.prompt = window.__g4p; }")
        expect(t.locator("#flowMsg")).to_contain_text(re.compile("已保存流程|还没有做过"), timeout=10000)
        m = msg_text(t.locator("#flowMsg"))
        ui.check("已保存流程" in m, f"保存流程：{m}")
        sel = t.get_by_label("流程", exact=True)
        ui.check(sel.locator("optgroup").evaluate_all("gs => gs.map(g => g.label)").count("我保存的流程") == 1, "下拉框里没有“我保存的流程”分组")
        keep = t.get_by_label(re.compile("用保存时的数据集"))
        expect(keep).to_be_visible()
        keep.uncheck()
        select_by_text(t.get_by_label("数据集", exact=True), ds_option(name2))
        t.get_by_role("button", name="运行流程").click()
        expect(t.locator("#flowMsg")).to_contain_text("流程跑完了", timeout=90000)
        ui.page.reload()
        tt = flow_page(ui)
        opts = tt.get_by_label("流程", exact=True).locator("option").all_inner_texts()
        ui.check(any(o == "我的流程" for o in opts), f"刷新后保存的流程不见了：{opts}")
        select_by_text(tt.get_by_label("流程", exact=True), "我的流程", exact=True)
        with_confirm(ui, False, lambda: tt.get_by_role("button", name="删除这个流程").click())
        ui.check("我的流程" in tt.get_by_label("流程", exact=True).locator("option").all_inner_texts(), "删除流程时点了“取消”，流程还是没了")
        tt.get_by_role("button", name="删除这个流程").click()
        ui.page.wait_for_timeout(500)
        ui.check("我的流程" not in tt.get_by_label("流程", exact=True).locator("option").all_inner_texts(), "确认删除后流程还在")
        return f"{m}；保存前 {n0} 个选项"
    rec.step(["F0921", "F0922", "F0923"], PF, "点“把最近做过的分析存成流程”（名字用默认的“我的流程”）；取消“用保存时的数据集”换一份数据重放；刷新；删除这个流程（先取消再确定）", "保存后出现在“我保存的流程”；换数据重放能跑完；刷新后还在；取消不删、确定后删掉", save_recent)

    def add_report():
        tt = flow_page(ui)
        select_by_text(tt.get_by_label("流程", exact=True), "单变量过程体检")
        select_by_text(tt.get_by_label("数据集", exact=True), ds_option(name))
        select_by_text(tt.get_by_label("数据列", exact=True), re.compile(r"^厚度(\s|$)"))
        tt.get_by_role("button", name="运行流程").click()
        expect(tt.locator("#flowMsg")).to_contain_text("流程跑完了", timeout=90000)
        add = tt.locator("#flowOut").get_by_role("button", name=re.compile("加入报告"))
        add.first.click()
        expect(tt.locator("#flowOut").get_by_role("button", name=re.compile("已加入报告"))).to_be_visible(timeout=10000)
        return "已加入报告"
    rec.step(["F0920"], PF, "重新跑一次后点结果上方的“＋ 加入报告”", "按钮变成“已加入报告 ✓”", add_report)


@pytest.mark.parametrize("lang", ["en"], indirect=True)
def test_help_flow_english(ui, rec, lang):
    """英文界面：教程、使用指南、一键流程页没有中文残留；教程“Open …”按钮不显示内部页名"""
    def tut():
        t = go(ui, "教程")
        body = t.locator("#helpBody")
        expect(body.locator(".helpcard").first).to_be_visible(timeout=10000)
        # 右上角的切换按钮在英文界面里就写着“中文”，教程要照按钮上的字写
        leaks = [x for x in cjk_leaks(body) if re.search(r"[\u4e00-\u9fff]", x.replace("中文", "").replace("docs/开发者说明.md", ""))]
        a = attr_leaks(t)
        raw = [b for b in body.locator(".helpcard button.primary").all_inner_texts() if re.match(r"^Open [a-z_]+$", b.strip())]
        ui.check(not leaks, f"英文界面教程页还有中文：{leaks[:10]}")
        ui.check(not raw, f"英文界面教程按钮显示的是内部页名：{raw}")
        ui.check(not a, f"英文界面教程页属性有中文：{a[:8]}")
        return f"{len(leaks)} / {len(raw)} / {len(a)}"
    rec.step(["F1038", "F1039", "F1036"], PH, "英文界面打开教程页", "没有中文；“Open …”按钮写的是页面英文名", tut)

    def guide():
        t = go(ui, "使用指南")
        box = t.locator("#guideBox")
        expect(box.get_by_role("navigation")).to_be_visible(timeout=15000)
        note = box.locator("article .msg").first.inner_text() if box.locator("article .msg").count() else ""
        ui.check(bool(re.search("written in Chinese|Chinese only", note)), f"英文界面使用指南没有说明手册是中文写的：{note!r}")
        a = attr_leaks(box.get_by_role("navigation"))
        ui.check(not a, f"目录的属性有中文：{a}")
        return note[:100]
    rec.step(["F1040"], PG, "英文界面打开使用指南", "说明手册是中文写的；目录的筛选框是英文", guide)

    def flow():
        t = go(ui, "一键流程")
        expect(t.locator("#flowPick")).to_be_visible()
        leaks = [x for x in cjk_leaks(t) if not re.search(r"示例|G4", x)]
        opts = [o for o in t.locator("#flowPick option").all_inner_texts() if re.search(r"[\u4e00-\u9fff]", o)]
        a = attr_leaks(t)
        ui.check(not leaks, f"英文界面一键流程页还有中文：{leaks[:10]}")
        ui.check(not opts, f"英文界面流程下拉框还有中文：{opts}")
        ui.check(not a, f"英文界面一键流程属性有中文：{a[:8]}")
        return f"{len(leaks)} / {len(opts)} / {len(a)}"
    rec.step(["F0918", "F0919"], PF, "英文界面打开一键流程", "没有中文残留", flow)
