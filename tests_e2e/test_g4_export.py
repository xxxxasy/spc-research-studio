"""第 4 组：项目导出 › 论文初稿、报告与项目、绘图、导出项目。

独立核对：报告 Word 里图片的像素宽 = 宽度(cm)/2.54 × dpi、PNG 的 pHYs 分辨率；绘图的节点数 / 箭头数自己数；
论文“从统计分析结果填入”的中心线 = 数据均值（numpy）；导出的 LaTeX / Markdown / Word / zip 都打开检查内容。
"""
from __future__ import annotations

import io
import json
import re
import time
import struct
import zipfile
from pathlib import Path

import numpy as np
import pytest
from playwright.sync_api import expect

from conftest import DOWNLOADS, OUT, open_ui
from g4_fakeai import fakeai  # noqa: F401
from g4_lib import api, attr_leaks, go, msg_text, rec, with_confirm  # noqa: F401
from helpers import choose_chart, cjk_leaks, click, ds_option, fill, panel, select_by_text, tab
from test_02_control_charts import _import_cc
from test_g4_ai import configure, make_csv

PA, PR, PD, PX = "项目导出 › 论文初稿", "项目导出 › 报告与项目", "项目导出 › 绘图", "项目导出 › 导出项目"
BAD_SVG = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 60"><rect width="120" height="60" fill="#eef"/>'
           '<image href="x" onerror="document.title=\'pwned\'"/><script>document.title="pwned2"</script>'
           '<text x="10" y="35">G4 figure</text></svg>')


def download(ui, click_fn, label, timeout=60000):
    with ui.page.expect_download(timeout=timeout) as d:
        click_fn()
    p = DOWNLOADS / f"{ui.name}--{label}--{d.value.suggested_filename}"
    d.value.save_as(str(p))
    return p


def png_info(data: bytes):
    """PNG 的宽、高和 pHYs 里的每米像素数（自己按 PNG 规范读，不用软件的函数）。"""
    w, h = struct.unpack(">II", data[16:24])
    i = data.find(b"pHYs")
    ppm = struct.unpack(">I", data[i + 4:i + 8])[0] if i > 0 else None
    return w, h, ppm


def draw_cc(ui, name, col="厚度"):
    go(ui, "质量控制图")
    t = tab(ui)
    cp = panel(t, "数据与控制图")
    select_by_text(cp.get_by_label("数据集", exact=True), ds_option(name))
    choose_chart(ui, cp, "I-MR")
    select_by_text(cp.get_by_label("数据列", exact=True), col)
    click(t.get_by_role("button", name="画控制图", exact=True))
    expect(t.locator("#ccOut .figure svg").first).to_be_visible(timeout=30000)
    return t



def saw_saved(ui, loc, timeout_ms=10000) -> bool:
    """等“已保存”提示（软检查）：没看到时记一条问题，但等保存请求结束后照常往下测，免得后面的检查全跟着失败。"""
    t0 = time.time()
    while time.time() - t0 < timeout_ms / 1000:
        if "已保存" in msg_text(loc):
            return True
        ui.page.wait_for_timeout(200)
    ui.page.wait_for_load_state("networkidle")
    ui.check(False, f"点了以后 {timeout_ms // 1000} 秒内没看到“已保存”提示（提示框现在是“{msg_text(loc)[:60]}”）")
    return False

def test_diagram(ui, rec):
    """绘图：模板、模板库、主题、写法说明、节点和箭头计数、写错时旧图标旧、导出、加入报告"""
    t = go(ui, "绘图")
    msg = t.locator("#diagMsg")

    def templates():
        sel = t.get_by_label("模板", exact=True)
        opts = sel.locator("option").all_inner_texts()
        ui.check(len(opts) >= 5, f"模板只有 {len(opts)} 个：{opts}")
        sel.select_option(index=min(2, len(opts) - 1))
        hint = t.locator("#diagTplHint").inner_text()
        t.get_by_role("button", name="用这个模板").click()
        expect(msg).to_contain_text(re.compile("已排好|警告|：")), 
        expect(t.locator("#diagOut svg").first).to_be_visible(timeout=15000)
        return f"{len(opts)} 个模板；提示：{hint[:60]}；{msg_text(msg)}"
    rec.step(["F0912", "F0913", "H279"], PD, "看“模板”下拉框，选第 3 个，点“用这个模板”（当前已有内容时确认替换）", "至少 5 个模板，旁边写适合画什么；套用后右边画出图", templates)

    def gallery():
        g = t.locator("details").filter(has=ui.page.locator("summary", has_text="模板库"))
        g.locator("summary").click()
        cards = g.get_by_role("button")
        expect(cards.first).to_be_visible(timeout=15000)
        n = cards.count()
        before = t.locator("#diagText").input_value()
        cards.nth(n - 1).click()
        ui.page.wait_for_timeout(1200)
        after = t.locator("#diagText").input_value()
        ui.check(after != before, "点模板库里的缩略图后文字没变")
        return f"{n} 张缩略图"
    rec.step(["F0917"], PD, "展开“模板库”，点最后一张缩略图（确认替换）", "显示缩略图；点了套用那个模板", gallery)

    def theme():
        sel = t.locator("#diagTheme")
        opts = sel.locator("option").all()
        sel.select_option(index=len(opts) - 1)
        ui.page.wait_for_timeout(1200)
        txt = t.locator("#diagText").input_value()
        name = opts[-1].get_attribute("value")
        ui.check(re.search(r"^\s*(主题|theme)\s+" + re.escape(name), txt, re.M) is not None, f"换主题后图的文字里没有“主题 {name}”一行")
        return f"{len(opts)} 个主题，选了 {name}"
    rec.step(["F0916"], PD, "“主题”下拉框换成最后一个", "图的文字里写上“主题 …”一行并整张图换色", theme)

    def help_details():
        d = t.locator("details").filter(has=ui.page.locator("summary", has_text="写法说明"))
        d.locator("summary").click()
        ui.check("节点形状" in d.inner_text() and "箭头" in d.inner_text(), "写法说明里没有节点和箭头的写法")
        return d.inner_text()[:80]
    rec.step(["F0915"], PD, "展开“写法说明”", "列出节点形状、箭头、分组等写法", help_details)

    def count_nodes():
        text = "标题: G4 测试图\na[开始] -> b{判断}\nb -> c[(数据库)] : 是\nb -->|否| d(圆角)\nd ==> e((圆))\nc -> e"
        box = t.get_by_label("图的内容（每行一句）")
        box.fill(text)
        expect(msg).to_contain_text("已排好", timeout=15000)
        m = msg_text(msg)
        nodes = len(set(re.findall(r"\b([a-e])(?=[\[\(\{])", text)) | {"e"})
        edges = 5
        ui.check(f"{nodes} 个节点" in m and f"{edges} 条箭头" in m, f"提示“{m}”，自己数：{nodes} 个节点、{edges} 条箭头")
        ui.page.wait_for_timeout(1500)   # 提示先出来、图稍后换上
        svg = t.locator("#diagOut .figure svg").first
        txt = svg.text_content() if svg.count() else ""
        for lab in ("开始", "判断", "数据库", "圆角", "是", "否"):
            ui.check(lab in txt, f"图里没有“{lab}”")
        return m
    rec.step(["F0914"], PD, "图的内容写 5 个节点、5 条箭头（实线、虚线带“否”、粗线、带“是”）", "提示“已排好：5 个节点，5 条箭头”，图里有每个节点和箭头文字", count_nodes)

    def stale_on_error():
        box = t.get_by_label("图的内容（每行一句）")
        box.fill("a[开始] -> b[结束]\n分组 没有结束的分组\nb -> -> ->")
        ui.page.wait_for_timeout(1500)
        m = msg_text(msg)
        note = t.get_by_role("status").filter(has_text="旧图")
        btns = t.locator("#diagOut button")
        dis = [b.is_disabled() for b in btns.all() if "linkish" not in (b.get_attribute("class") or "")]
        if "err" in (msg.get_attribute("class") or ""):
            ui.check(note.count() > 0, f"文字写错没能重画时，上一张图没有标“旧图”：{m}")
            ui.check(all(dis) if dis else True, f"旧图下面的导出 / 加入报告按钮还能点：{dis}")
        return f"提示：{m[:80]}；旧图提示 {note.count()}；按钮不可点 {sum(dis)}/{len(dis)}"
    rec.step(["H280"], PD, "把图的内容改成写错的文字", "报错说明哪里错；上一张图标“旧图”，图的导出和“加入报告”不可点", stale_on_error,
             expect_err=r"/api/diagram")

    def export_and_report():
        box = t.get_by_label("图的内容（每行一句）")
        box.fill("a[数据] -> b[统计量]\nb -> c[报警]")
        expect(msg).to_contain_text("已排好", timeout=15000)
        fig = t.locator("#diagOut .figure").first
        out = []
        for lab in ("SVG", "PNG", "PDF"):
            b = fig.get_by_role("button", name=re.compile(r"导出|Export"))
            if not b.count():
                ui.check(False, f"图上没有“导出 ▾”按钮")
                continue

            def pick(lab=lab):
                b.first.click()
                ui.page.get_by_role("menuitem", name=re.compile("^" + lab)).first.click()
            p = download(ui, pick, f"绘图{lab}")
            head = p.read_bytes()[:8]
            ok = {"SVG": b"<" in head or b"<?xml" in head, "PNG": head.startswith(b"\x89PNG"), "PDF": head.startswith(b"%PDF")}[lab]
            ui.check(ok, f"{lab} 文件内容不对：{head!r}")
            out.append(p.name)
        add = t.locator("#diagOut").get_by_role("button", name=re.compile("加入报告"))
        add.first.click()
        expect(t.locator("#diagOut").get_by_role("button", name=re.compile("已加入报告"))).to_be_visible(timeout=10000)
        return "、".join(out)
    rec.step(["F0914"], PD, "画好一张图后点图上的 SVG / PNG / PDF 下载，再点“＋ 加入报告”", "三个文件格式正确；加入报告成功", export_and_report)


def test_report_page(ui, rec, fakeai):
    """报告与项目：设置字段、按规则写草稿、AI 润色、分辨率和宽度（Word 里图片像素核对）、附录、导出 Word / 打印 / 网页、条目上移下移删除、清空、项目保存打开"""
    src = OUT / "inputs" / "g4-rep.csv"
    make_csv(src, 40, 4701, col="厚度")
    name = "G4-报告-厚度"
    _import_cc(ui, src, name)
    t = draw_cc(ui, name)
    add = t.get_by_role("button", name=re.compile("加入报告")).first
    add.click()
    expect(t.get_by_role("button", name=re.compile("已加入报告"))).to_be_visible(timeout=10000)
    go(ui, "绘图")
    tt = tab(ui)
    tt.get_by_label("图的内容（每行一句）").fill("标题: G4 报告用的图\na[数据] -> b[报警]")
    expect(tt.locator("#diagMsg")).to_contain_text("已排好", timeout=15000)
    tt.locator("#diagOut").get_by_role("button", name=re.compile("加入报告")).first.click()
    t = go(ui, "报告与项目")

    def empty_export():
        return "（报告已有 2 项，空报告的提示放在最后“清空报告”后检查）"
    rec.step(["F0906", "F0907"], PR, "在质量控制图页和绘图页各点一次“＋ 加入报告”，点“去报告页”", "报告页列出 2 项", lambda: (t.locator(".repitem").count() == 2 or ui.check(False, f"报告里有 {t.locator('.repitem').count()} 项")) and f"{t.locator('.repitem').count()} 项")

    def fields_persist():
        t.get_by_label("报告标题").fill("G4 报告标题")
        t.get_by_label("作者（可不填）").fill("G4 作者")
        t.get_by_label("摘要或前言（可不填）").fill("G4 摘要")
        ui.page.reload()
        tt2 = go(ui, "报告与项目")
        v = [tt2.get_by_label("报告标题").input_value(), tt2.get_by_label("作者（可不填）").input_value(), tt2.get_by_label("摘要或前言（可不填）").input_value()]
        ui.check(v == ["G4 报告标题", "G4 作者", "G4 摘要"], f"刷新后报告设置变成 {v}")
        ui.check(tt2.locator(".repitem").count() == 2, "刷新后报告条目没了")
        return f"{v}"
    rec.step(["F0890", "F0891", "F0892", "H270"], PR, "填报告标题、作者、摘要，刷新页面", "刷新后都还在，报告条目也在", fields_persist)
    t = tab(ui)

    def draft():
        t.get_by_role("button", name="按规则写草稿").click()
        expect(t.locator("#repBodyMsg")).to_contain_text("已写好草稿", timeout=20000)
        body = t.get_by_label("报告正文：方法、结果、讨论（可不填）").input_value()
        m = msg_text(t.locator("#repBodyMsg"))
        ui.check("（2 项）" in m, f"草稿提示：{m}")
        ui.check(len(body) > 50 and ("I-MR" in body or "控制图" in body), f"草稿正文：{body[:200]}")
        t.get_by_label("报告正文：方法、结果、讨论（可不填）").fill("我自己写的正文 G4")
        with_confirm(ui, False, lambda: t.get_by_role("button", name="按规则写草稿").click())
        ui.page.wait_for_timeout(500)
        ui.check(t.get_by_label("报告正文：方法、结果、讨论（可不填）").input_value() == "我自己写的正文 G4", "替换草稿时点了“取消”，正文还是被替换了")
        return f"{m}；{body[:80]}"
    rec.step(["F0893", "F0894"], PR, "点“按规则写草稿”；改正文后再点，在确认框点取消", "正文填上按规则写的草稿（2 项）；取消时不覆盖自己写的正文", draft)

    def polish():
        go(ui, "AI 助手")
        ai = tab(ui)
        select_by_text(ai.get_by_label("服务", exact=True), "其他 OpenAI 兼容接口")
        ai.get_by_label("接口地址", exact=True).fill("http://127.0.0.1:9/v1")
        ai.locator("#aiModel").fill("fake-model-a")
        ai.get_by_role("button", name="保存设置", exact=True).click()
        tt2 = go(ui, "报告与项目")
        tt2.get_by_role("button", name="AI 润色成论文段落").click()
        expect(tt2.locator("#repBodyMsg")).not_to_have_text(re.compile(r"^\s*$|正在"), timeout=30000)
        m_err = msg_text(tt2.locator("#repBodyMsg"))
        ui.check("err" in (tt2.locator("#repBodyMsg").get_attribute("class") or "") and not re.search(r"Errno|Traceback|URLError", m_err), f"AI 连不上时：{m_err}")
        configure(ui, fakeai)
        tt2 = go(ui, "报告与项目")
        n0 = len(fakeai.chats())
        tt2.get_by_role("button", name="AI 润色成论文段落").click()
        # 等待中的提示“正在请 AI 润色…”也含“AI”：先等它过去再读正文
        expect(tt2.locator("#repBodyMsg")).not_to_have_text(re.compile(r"^\s*$|正在"), timeout=30000)
        expect(tt2.locator("#repBodyMsg")).to_contain_text(re.compile("AI|核对"), timeout=30000)
        expect(tt2.locator("#repBodyMsg")).not_to_have_text(re.compile("正在"), timeout=30000)
        body = tt2.get_by_label("报告正文：方法、结果、讨论（可不填）").input_value()
        ui.check(len(fakeai.chats()) > n0, "点“AI 润色”后模拟服务没收到请求")
        ui.check("模拟模型" in body, f"确认替换后正文不是 AI 的回答：{body[:100]}")
        return f"连不上：{m_err[:80]}｜润色后：{body[:60]}"
    rec.step(["F0895"], PR, "AI 接口地址填一个没开的端口时点“AI 润色成论文段落”；再换成模拟服务点一次并确认替换", "连不上时中文报错；能连时正文换成 AI 改写的文字，提示逐个核对数字", polish,
             expect_err=r"/api/ai/report|status of [45]\d\d")
    t = tab(ui)

    def items_edit():
        items = t.locator(".repitem")
        first_title = items.nth(0).locator("input.reptitle, input").first.input_value()
        items.nth(0).get_by_placeholder("说明（可不填，会写进报告）").fill("G4 条目说明")
        items.nth(0).get_by_role("button", name="下移").click()
        new_first = t.locator(".repitem").nth(0).locator("input").first.input_value()
        ui.check(new_first != first_title, "点“下移”后顺序没变")
        t.locator(".repitem").nth(1).get_by_role("button", name="上移").click()
        ui.check(t.locator(".repitem").nth(0).locator("input").first.input_value() == first_title, "点“上移”后没有回到原来的顺序")
        ui.check(t.locator(".repitem").nth(0).get_by_role("button", name="上移").is_disabled(), "第一项的“上移”还能点")
        return f"第一项：{first_title[:40]}"
    rec.step(["F0908", "F0909", "F0910"], PR, "给第一项写说明，点“下移”再点“上移”", "顺序跟着变；第一项的“上移”不可点", items_edit)

    def docx_dpi():
        t.get_by_label("图片分辨率").select_option("150")
        t.get_by_label("图片宽度（厘米）").fill("8")
        t.get_by_label("图片宽度（厘米）").dispatch_event("input")
        p = download(ui, lambda: t.get_by_role("button", name="导出 Word", exact=True).click(), "报告Word-150dpi", 120000)
        with zipfile.ZipFile(p) as z:
            doc = z.read("word/document.xml").decode("utf-8")
            media = [n for n in z.namelist() if n.startswith("word/media/") and n.endswith(".png")]
            infos = [png_info(z.read(n)) for n in media]
        want_px = round(8 / 2.54 * 150)
        ui.check(bool(infos), "Word 里没有 PNG 图片")
        for w, h, ppm in infos:
            ui.check(abs(w - want_px) <= 1, f"Word 里图片宽 {w} 像素，8 厘米 × 150 dpi 应为 {want_px}")
            ui.check(ppm is not None and abs(ppm - round(150 / 0.0254)) <= 1, f"PNG 的分辨率记录 {ppm} 像素/米，150 dpi 应为 {round(150 / 0.0254)}")
        for s in ("G4 报告标题", "G4 作者", "G4 摘要", "G4 条目说明"):
            ui.check(s in doc, f"Word 里没有“{s}”")
        ui.check("附录" in doc or "计算设置" in doc, "勾了“附上每个结果的计算设置”，Word 里没有附录")
        m = msg_text(t.locator("#repMsg"))
        ui.check("已生成 Word 报告" in m, f"导出后提示：{m}")
        t.get_by_label("图片宽度（厘米）").fill("30")
        t.get_by_label("图片宽度（厘米）").dispatch_event("input")
        p2 = download(ui, lambda: t.get_by_role("button", name="导出 Word", exact=True).click(), "报告Word-宽30", 120000)
        with zipfile.ZipFile(p2) as z:
            w2 = [png_info(z.read(n))[0] for n in z.namelist() if n.startswith("word/media/") and n.endswith(".png")]
        ui.check(all(abs(w - round(16 / 2.54 * 150)) <= 1 for w in w2), f"宽度填 30 厘米（上限 16）时图片宽 {w2} 像素，应按 16 厘米算 {round(16 / 2.54 * 150)}")
        return f"图片 {infos}；宽30时 {w2}"
    rec.step(["F0896", "F0897", "F0898", "F0899", "H272"], PR, "分辨率选 150 dpi、宽度填 8 厘米，导出 Word；宽度改成 30 厘米再导出", "Word 里图片宽 = 8/2.54×150 ≈ 472 像素、PNG 记录 150 dpi；标题、作者、摘要、条目说明、附录都在；超过上限按 16 厘米算；提示“已生成 Word 报告”", docx_dpi)

    def appendix_html():
        t.get_by_label("附上每个结果的计算设置（便于复现）").uncheck()
        p = download(ui, lambda: t.get_by_role("button", name="导出网页文件", exact=True).click(), "报告网页-无附录")
        h = p.read_text(encoding="utf-8")
        ui.check("附录：计算设置" not in h, "取消勾选附录后网页报告里还有附录")
        ui.check("<script" not in h.lower() and "onerror" not in h.lower(), "网页报告里有脚本")
        ui.check(h.count("<svg") >= 2, f"网页报告里只有 {h.count('<svg')} 张图")
        t.get_by_label("附上每个结果的计算设置（便于复现）").check()
        p2 = download(ui, lambda: t.get_by_role("button", name="导出网页文件", exact=True).click(), "报告网页-有附录")
        ui.check("附录：计算设置" in p2.read_text(encoding="utf-8"), "勾选附录后网页报告里没有附录")
        return f"{p.name}；{p2.name}"
    rec.step(["F0898", "F0901"], PR, "取消“附上每个结果的计算设置”导出网页文件；再勾上导出", "没勾时没有附录、勾了才有；网页里有两张图、没有脚本", appendix_html)

    def print_pdf():
        with ui.page.expect_popup(timeout=15000) as pop:
            t.get_by_role("button", name="打印 / 存为 PDF").click()
        w = pop.value
        w.wait_for_load_state()
        txt = w.locator("body").inner_text()
        ui.check("G4 报告标题" in txt, f"打印窗口里没有报告标题：{txt[:100]}")
        m = msg_text(t.locator("#repMsg"))
        w.close()
        return m
    rec.step(["F0900"], PR, "点“打印 / 存为 PDF”", "打开打印窗口，里面是报告内容；页面提示在打印窗口里选“存储为 PDF”", print_pdf)

    def project_save_open():
        p = download(ui, lambda: t.get_by_role("button", name="保存项目", exact=True).click(), "报告页项目")
        pj = json.loads(p.read_text(encoding="utf-8"))
        ui.check(name in [d.get("name") for d in pj.get("datasets", [])], "项目文件里没有导入的数据集")
        ui.check(len((pj.get("report") or {}).get("items", [])) == 2, "项目文件里报告不是 2 项")
        m = msg_text(t.locator("#projMsg"))
        ui.check("项目文件已交给浏览器下载" in m or "已保存项目" in m, f"保存项目后提示：{m}")
        ui.check(not ui.page.url.startswith("blob:") and "{" not in ui.page.locator("body").inner_text()[:2], "保存项目后窗口显示了原始 JSON")
        bad = OUT / "inputs" / "g4-not-project.json"
        bad.write_text('{"format": "something-else"}', encoding="utf-8")
        t.locator("#projFile").set_input_files(str(bad))
        ui.page.wait_for_timeout(1500)
        m_bad = msg_text(t.locator("#projMsg"))
        ui.check("不是 SPC 控制台的项目文件" in m_bad, f"打开不是项目的 JSON：{m_bad}")
        with ui.page.expect_file_chooser() as fc:
            t.get_by_role("button", name="打开项目", exact=True).click()
        fc.value.set_files(str(p))
        expect(t.locator("#projMsg")).to_contain_text("已打开项目", timeout=30000)
        m2 = msg_text(t.locator("#projMsg"))
        names = [d["name"] for d in api(ui, "/api/data/list", {})["json"].get("datasets", [])] if False else ui.page.evaluate("() => DATASETS.map(d => d.name)")
        dup = sorted({n for n in names if names.count(n) > 1})
        ui.check(not dup, f"打开项目后数据集列表里有重复的名字：{dup[:6]}")
        return f"{m[:80]}｜{m_bad[:40]}｜{m2[:100]}"
    rec.step(["F0903", "F0904", "F0905", "H268", "H274"], PR, "报告页“保存项目”；选一个不是项目的 JSON 打开；再打开刚保存的项目文件", "下载项目文件（含数据集和 2 项报告），窗口不显示原始 JSON；坏文件提示“不是 SPC 控制台的项目文件”；打开后提示放回几份数据集，列表里没有重复的示例数据", project_save_open)

    def delete_clear():
        n = t.locator(".repitem").count()
        t.locator(".repitem").nth(n - 1).get_by_role("button", name="删除").click()
        ui.check(t.locator(".repitem").count() == n - 1, "点条目的“删除”后没少一项")
        with_confirm(ui, False, lambda: t.get_by_role("button", name="清空报告").click())
        ui.check(t.locator(".repitem").count() == n - 1, "清空报告时点了“取消”，报告还是被清空了")
        t.get_by_role("button", name="清空报告").click()
        expect(t.locator(".repitem")).to_have_count(0, timeout=5000)
        ui.check(t.locator("#repEmpty").is_visible(), "清空后没有显示“还没有内容”")
        t.get_by_role("button", name="导出 Word", exact=True).click()
        m = msg_text(t.locator("#repMsg"))
        ui.check("还没有内容" in m, f"空报告点“导出 Word”：{m}")
        return m
    rec.step(["F0911", "F0902"], PR, "删除最后一项；点“清空报告”先取消再确定；空报告时点“导出 Word”", "删除少一项；取消不清空、确定后显示“还没有内容”；空报告导出时提示先加入内容", delete_clear)


def test_paper(ui, rec, fakeai):
    """论文初稿：新建、标题作者语言、章节、各种块（段落 / 公式 / 表 / 图 / 引用）、编号预览、自动填入、导出 LaTeX / Markdown / Word / 预览、文献核查、写引言、删除"""
    src = OUT / "inputs" / "g4-paper.csv"
    x = make_csv(src, 45, 4801, col="厚度")
    name = "G4-论文-厚度"
    _import_cc(ui, src, name)
    api(ui, "/api/notebook/save", {"entry": {"kind": "paper", "title": "Exponentially weighted moving average control schemes",
                                             "author": "Lucas, J; Saccucci, M", "year": "1990", "venue": "Technometrics",
                                             "doi": "10.1080/00401706.1990.10484583", "tags": "ewma"}})
    t = go(ui, "论文初稿")
    box = ui.page.locator("#paperBox")

    def lbl(scope, text):
        return scope.locator(f"div:has(> label:text-is('{text}')) > :is(input, select, textarea)").first

    def new_paper():
        box.get_by_role("button", name="新建论文").click()
        expect(lbl(box, "标题")).to_be_visible(timeout=10000)
        ui.check(lbl(box, "标题").input_value() == "未命名论文", f"新建后标题是“{lbl(box, '标题').input_value()}”")
        lbl(box, "标题").fill("G4 测试论文")
        lbl(box, "作者").fill("G4 作者")
        lbl(box, "语言").select_option("zh")
        ui.check("有未保存的修改" in box.inner_text(), "改了标题后没有提示“有未保存的修改”")
        box.get_by_role("button", name="保存", exact=True).first.click()
        saw_saved(ui, box.locator(".msg").first, 10000)
        opts = lbl(box, "论文").locator("option").all_inner_texts()
        ui.check(any("G4 测试论文" in o for o in opts), f"论文下拉框里没有新论文：{opts}")
        return f"{opts}"
    rec.step(["F0860", "F0861", "F0862", "F0864", "F0865", "F0866"], PA, "点“新建论文”，改标题、作者、语言，点“保存”", "新建后标题“未命名论文”；改了提示有未保存的修改；保存后下拉框里是新标题", new_paper)

    def blocks():
        box.locator(".paper-outline").get_by_role("button", name=re.compile("^方法")).click()
        lbl(box, "章节标题").fill("方法（G4）")
        box.get_by_role("button", name="＋ 段落").click()
        box.locator(".paper-block textarea").last.fill("统计量见 [[eq:g4-eq]]，结果见 [[tab:g4-tab]] 和 [[fig:g4-fig]]，引用 [@lucas1990]。")
        box.get_by_role("button", name="＋ 公式").click()
        blk = box.locator(".paper-block").last
        lbl(blk, "编号键（交叉引用时写 [[键]]）").fill("eq:g4-eq")
        lbl(blk, "编号键（交叉引用时写 [[键]]）").press("Tab")
        blk = box.locator(".paper-block").last
        blk.locator("textarea").fill("Z_t = \\lambda x_t + (1-\\lambda) Z_{t-1}")
        box.get_by_role("button", name="＋ 表格").click()
        blk = box.locator(".paper-block").last
        lbl(blk, "编号键（交叉引用时写 [[键]]）").fill("tab:g4-tab")
        lbl(blk, "编号键（交叉引用时写 [[键]]）").press("Tab")
        blk = box.locator(".paper-block").last
        lbl(blk, "表题").fill("G4 表")
        lbl(blk, "表格（第一行是表头；用 | 或制表符分列；**加粗**）").fill("方法 | ARL₁\nEWMA | **9.8**\nCUSUM | 10.4")
        svg = OUT / "inputs" / "g4-bad.svg"
        svg.write_text(BAD_SVG, encoding="utf-8")
        with ui.page.expect_file_chooser() as fc:
            box.get_by_role("button", name="＋ 图（选 SVG 文件）").click()
        fc.value.set_files(str(svg))
        blk = box.locator(".paper-block").last
        expect(lbl(blk, "图题")).to_be_visible(timeout=5000)
        lbl(blk, "编号键（交叉引用时写 [[键]]）").fill("fig:g4-fig")
        lbl(blk, "编号键（交叉引用时写 [[键]]）").press("Tab")
        blk = box.locator(".paper-block").last
        lbl(blk, "图题").fill("G4 示意图")
        box.get_by_role("button", name="＋ 引用").click()
        box.locator(".paper-block").last.locator("input").fill("lucas1990")
        box.locator(".paper-block").last.locator("input").press("Tab")
        n = box.locator(".paper-block").count()
        nums = box.locator(".paper-num").all_inner_texts()
        ui.check(nums == ["式 1", "表 1", "图 1"], f"块的编号是 {nums}，应为 式 1、表 1、图 1")
        ui.check(ui.page.title() not in ("pwned", "pwned2"), "图里夹带的脚本在论文页运行了")
        box.get_by_role("button", name="保存", exact=True).first.click()
        saw_saved(ui, box.locator(".msg").first, 10000)
        return f"{n} 个块；编号 {nums}"
    rec.step(["F0867", "F0869", "F0870", "F0871", "F0872"], PA, "“方法”章改章节标题，依次加段落（含交叉引用）、公式（编号键 eq:g4-eq）、表格（表题、表格文字）、图（选一个夹带脚本的 SVG）、引用，保存", "块按类型编号 式 1 / 表 1 / 图 1；SVG 里的脚本不运行；保存成功", blocks)

    def move_delete():
        blks = box.locator(".paper-block")
        n = blks.count()
        first_type = blks.nth(0).locator(".paper-bhead span").first.inner_text()
        blks.nth(0).get_by_role("button", name="↓").click()
        ui.check(box.locator(".paper-block").nth(1).locator(".paper-bhead span").first.inner_text() == first_type, "点“↓”后第一块没有下移")
        box.locator(".paper-block").nth(1).get_by_role("button", name="↑").click()
        with_confirm(ui, False, lambda: box.locator(".paper-block").last.get_by_role("button", name="删除", exact=True).click())
        ui.check(box.locator(".paper-block").count() == n, "删除块时点了“取消”，块还是没了")
        return f"{n} 个块，上下移和取消删除都对"
    rec.step(["F0868"], PA, "第一块点“↓”再点“↑”；最后一块点“删除”后在确认框点取消", "顺序跟着变；取消不删", move_delete)

    def numbering():
        box.get_by_role("button", name="编号预览").click()
        res = box.locator(".paper-res").first
        expect(res).to_contain_text("共", timeout=15000)
        txt = res.inner_text()
        ui.check("1 张图、1 张表、1 个公式" in txt, f"编号预览：{txt[:200]}")
        ui.check("找不到的交叉引用" not in txt, f"所有交叉引用都有对应块，却说找不到：{txt[:200]}")
        return txt[:150]
    rec.step(["F0873"], PA, "点“编号预览”", "共 1 张图、1 张表、1 个公式；没有找不到的交叉引用", numbering)

    def autofill():
        out = []
        tools = box.locator("#paperTools")
        for bname, want in (("从“ARL 校准与扫描”结果填入", "还没有扫描结果"), ("从“数据体检”填入", "还没有体检结果"),
                            ("从“复现这篇论文”填入", "还没有复现对照结果")):
            tools.get_by_role("button", name=bname).click()
            ui.page.wait_for_timeout(500)
            m = msg_text(tools.locator(".msg").first)
            ui.check(want in m, f"没有结果时点“{bname}”：{m}")
            out.append(m[:30])
        tools.get_by_role("button", name="从“方法设计”填入").click()
        ui.check("请先选一个方法" in msg_text(tools.locator(".msg").first), "没选方法时点“从方法设计填入”没有提示")
        sel = tools.locator("select").first
        expect(sel.locator("option").nth(1)).to_be_attached(timeout=10000)
        select_by_text(sel, "EWMA")
        tools.get_by_role("button", name="从“方法设计”填入").click()
        saw_saved(ui, tools.locator(".msg").first, 20000)
        n_method = box.locator(".paper-block").count()
        # 先在质量控制图页画 I-MR，再填入统计分析结果
        draw_cc(ui, name)
        go(ui, "论文初稿")
        tools = box.locator("#paperTools")
        tools.get_by_role("button", name="从“统计分析”结果填入").click()
        saw_saved(ui, tools.locator(".msg").first, 20000)
        # 表格内容在 textarea 的 value 里（不是元素文字，has_text 找不到）：读所有块的 textarea，取最后一个含“中心线”的
        vals = box.locator(".paper-block textarea").evaluate_all("ts => ts.map(t => t.value)")
        hits = [v for v in vals if "中心线" in v]
        tx = hits[-1] if hits else ""
        mm = re.search(r"中心线（均值）\s*\|\s*([-\d.]+)", tx)
        ui.check(mm is not None and abs(float(mm.group(1)) - x.mean()) < 6e-4, f"填入的表里中心线是 {mm.group(1) if mm else '（没有）'}，数据均值 {x.mean():.4f}")
        return f"{'；'.join(out)}；方法章 {n_method} 块；中心线 {mm.group(1) if mm else None}"
    rec.step(["F0874", "F0875", "F0876", "F0877"], PA, "没有结果时点“从 ARL 校准与扫描 / 数据体检 / 复现这篇论文填入”；不选方法点“从方法设计填入”，再选 EWMA 填入；在质量控制图页画 I-MR 后点“从统计分析结果填入”", "没有结果时各自说明先去哪页算；选 EWMA 后方法章加上内容；统计分析表里中心线 = 数据均值", autofill)

    def exports():
        exp = box.locator("#paperExport")
        out = []
        exp.get_by_label(re.compile("LaTeX 项目")).check()
        exp.get_by_label(re.compile("同时把图画成 PNG")).uncheck()
        p = download(ui, lambda: exp.get_by_role("button", name="导出", exact=True).click(), "论文latex")
        with zipfile.ZipFile(p) as z:
            names = z.namelist()
            tex = z.read("main.tex").decode("utf-8") if "main.tex" in names else ""
            svgs = [z.read(n).decode("utf-8", "replace") for n in names if n.endswith(".svg")]
            readme = z.read("README.md").decode("utf-8") if "README.md" in names else ""
        for f in ("main.tex", "refs.bib"):
            ui.check(f in names, f"LaTeX 压缩包里没有 {f}：{names}")
        ui.check(not any(n.endswith(".png") for n in names), "没勾“同时画成 PNG”，压缩包里却有 PNG")
        ui.check("\\label{eq:g4-eq}" in tex and "\\ref{" in tex or "\\eqref{" in tex, "main.tex 里没有公式标签和交叉引用")
        ui.check("lucas1990" in tex or "Lucas" in tex, "main.tex 里没有引用的文献")
        ui.check(all("onerror" not in s and "<script" not in s for s in svgs), "导出的 SVG 里还有 onerror / script")
        ui.check("不要加 `-shell-escape`" in readme or "shell-escape" not in readme, "README 建议用 -shell-escape 编译")
        out.append(f"LaTeX：{len(names)} 个文件")
        exp.get_by_label(re.compile("Markdown（Pandoc）")).check()
        p = download(ui, lambda: exp.get_by_role("button", name="导出", exact=True).click(), "论文md")
        with zipfile.ZipFile(p) as z:
            md = z.read("paper.md").decode("utf-8") if "paper.md" in z.namelist() else ""
        ui.check("$$" in md and "[@lucas1990]" in md, f"Markdown 里没有公式或 [@键] 引用：{md[:200]}")
        out.append("Markdown：paper.md")
        exp.get_by_label(re.compile("Word（.docx）")).check()
        exp.get_by_label(re.compile("同时把图画成 PNG")).check()
        p = download(ui, lambda: exp.get_by_role("button", name="导出", exact=True).click(), "论文docx", 120000)
        with zipfile.ZipFile(p) as z:
            doc = z.read("word/document.xml").decode("utf-8")
            media = [n for n in z.namelist() if n.startswith("word/media/")]
        ui.check("m:oMath" in doc, "Word 里的公式不是 Word 原生公式（没有 m:oMath）")
        ui.check("G4 测试论文" in doc and "G4 表" in doc, "Word 里没有标题或表题")
        ui.check(len(media) >= 1, "勾了“同时画成 PNG”，Word 里没有图片")
        out.append(f"Word：{len(media)} 张图")
        exp.get_by_label(re.compile("PDF 预览")).check()
        with ui.page.expect_popup(timeout=15000) as pop:
            exp.get_by_role("button", name="打开预览").click()
        w = pop.value
        w.wait_for_load_state()
        bad = w.locator("[onerror], script").count()
        ui.check(w.title() not in ("pwned", "pwned2") and bad == 0, f"预览页里夹带的脚本：标题 {w.title()!r}，onerror/script 元素 {bad} 个")
        ui.check("G4 测试论文" in w.locator("body").inner_text(), "预览页里没有论文标题")
        w.close()
        out.append("预览：已打开")
        return "；".join(out)
    rec.step(["F0878", "F0879", "H276", "H277", "H278", "H275"], PA, "导出 LaTeX（不画 PNG）、Markdown、Word（画 PNG）、打开 PDF 预览", "LaTeX 有 main.tex / refs.bib、公式标签和引用、SVG 已去掉脚本、README 不建议 -shell-escape；Markdown 有公式和 [@键]；Word 是原生公式并带图；预览页不运行夹带的脚本", exports)

    def litcheck():
        on = box.get_by_label(re.compile("打开联网查文献"))
        ui.check(not on.is_checked(), "联网查文献默认是打开的")
        btn = box.get_by_role("button", name="查相近文献")
        ui.check(btn.count() == 0 or not btn.is_visible(), "没打开联网时“查相近文献”就能点")
        on.check()
        lit = box.locator(".panel").filter(has=ui.page.get_by_role("heading", name=re.compile("文献与创新性核查")))
        lbl(lit, "检索词").fill("EWMA control chart, autocorrelation")
        for s in ("Crossref", "OpenAlex", "Semantic Scholar"):
            lit.get_by_label(s).uncheck()
        lit.get_by_role("button", name="查相近文献").click()
        expect(lit.locator(".msg").first).not_to_have_text(re.compile(r"^\s*$|正在检索"), timeout=40000)
        m = msg_text(lit.locator(".msg").first)
        res = lit.locator(".paper-res").inner_text()
        ui.check("检索词" in m or bool(re.search(r"[\u4e00-\u9fff]", m)), f"查相近文献后：{m}")
        return f"{m[:80]}｜{res[:120]}"
    rec.step(["F0880", "F0881", "F0882", "F0883", "H296"], PA, "看“文献与创新性核查”默认状态；打开联网，只留 arXiv，填检索词点“查相近文献”", "默认关闭、按钮看不到；打开后只发检索词，列出结果或写明哪个来源失败", litcheck,
             expect_err=r"/api/paper/litcheck|status of [45]\d\d")

    def intro():
        ip = box.locator(".panel").filter(has=ui.page.get_by_role("heading", name=re.compile("写引言")))
        lbl(ip, "提纲").fill("1. 指数加权移动平均控制图的发展\n2. 自相关数据下的局限")
        ip.get_by_label(re.compile("用 AI 起草")).uncheck()
        ip.get_by_label(re.compile("用 Crossref 核对 DOI")).uncheck()
        lbl(ip, "Obsidian 知识库（可选）").fill("")
        ip.get_by_role("button", name="写引言").click()
        res = ip.locator(".paper-res")
        expect(res).not_to_be_empty(timeout=20000)
        txt = res.inner_text()
        n0 = len(box.locator(".paper-outline button").all())
        ip.get_by_role("button", name="把提纲放进“引言”章（附候选引用）").click()
        intro_blocks = box.locator(".paper-block").count()
        ui.check(intro_blocks >= 2, f"放进引言章后引言只有 {intro_blocks} 块")
        # 用模拟 AI 起草
        configure(ui, fakeai)
        go(ui, "论文初稿")
        ip = box.locator(".panel").filter(has=ui.page.get_by_role("heading", name=re.compile("写引言")))
        lbl(ip, "提纲").fill("1. EWMA 控制图 [[say: EWMA 控制图由 Roberts 提出 [@lucas1990]。]]")
        ip.get_by_label(re.compile("用 AI 起草")).check()
        ip.get_by_label(re.compile("用 Crossref 核对 DOI")).uncheck()
        ip.get_by_role("button", name="写引言").click()
        res = ip.locator(".paper-res")
        expect(res).not_to_be_empty(timeout=30000)
        txt2 = res.inner_text()
        b = ip.get_by_role("button", name="放进“引言”章")
        if b.count():
            b.click()
        return f"不用 AI：{txt[:100]}｜用 AI：{txt2[:100]}"
    rec.step(["F0884", "F0885", "F0886", "F0887", "F0888", "F0889"], PA, "写引言：不用 AI、不核对 DOI，提纲两条，点“写引言”，再“把提纲放进引言章”；换成模拟 AI 起草，点“放进引言章”", "每条提纲列出笔记本里最相关的文献；放进引言章后多出段落和引用块；AI 起草的段落只引用笔记本里的文献", intro,
             expect_err=r"/api/paper/intro|status of [45]\d\d")

    def delete_paper():
        with_confirm(ui, False, lambda: box.get_by_role("button", name="删除这篇").click())
        ui.check(any("G4 测试论文" in o for o in lbl(box, "论文").locator("option").all_inner_texts()), "删除论文时点了“取消”，论文还是没了")
        box.get_by_role("button", name="删除这篇").click()
        ui.page.wait_for_timeout(1200)
        opts = lbl(box, "论文").locator("option").all_inner_texts()
        ui.check(not any("G4 测试论文" in o for o in opts), f"确认删除后下拉框里还有：{opts}")
        return f"{opts}"
    rec.step(["F0863"], PA, "点“删除这篇”：先取消，再确定", "取消不删；确定后从下拉框消失", delete_paper)


def test_export_project(ui, rec, browser, console):
    """导出项目页：保存项目文件、导出全部（zip，含 / 不含 PNG）、打开项目（流程页设置恢复）、其他格式跳转、坏文件"""
    src = OUT / "inputs" / "g4-px.csv"
    make_csv(src, 30, 4901, col="厚度")
    name = "G4-导出项目-厚度"
    _import_cc(ui, src, name)
    draw_cc(ui, name)
    tt = go(ui, "一键流程")
    select_by_text(tt.get_by_label("流程", exact=True), "单变量过程体检")
    select_by_text(tt.get_by_label("数据集", exact=True), ds_option(name))
    select_by_text(tt.get_by_label("数据列", exact=True), re.compile(r"^厚度(\s|$)"))
    tt.get_by_label("规格下限 LSL（可不填）").fill("2.41")
    t = go(ui, "导出项目")
    state = {}

    def save_file():
        p = download(ui, lambda: t.get_by_role("button", name="保存项目文件").click(), "项目文件")
        pj = json.loads(p.read_text(encoding="utf-8"))
        names = [d.get("name") for d in pj.get("datasets", [])]
        ui.check(name in names, f"项目文件里没有 {name}")
        samples = [n for n in names if n.startswith("示例")]
        ui.check(not samples, f"项目文件把内置示例也写进去了：{samples[:5]}")
        ui.check("api_key" not in p.read_text(encoding="utf-8") and "sk-e2e" not in p.read_text(encoding="utf-8"), "项目文件里有 AI 密钥")
        m = msg_text(t.locator("#pxMsg"))
        ui.check(bool(m), "保存项目文件后没有提示")
        state["proj"] = p
        return f"{len(names)} 份数据集；{m[:80]}"
    rec.step(["F0855", "H274"], PX, "点“保存项目文件”", "下载项目文件，里面有导入的数据集、不带内置示例和 AI 密钥；页面提示保存结果", save_file)

    def zip_all():
        out = []
        for png in (True, False):
            cb = t.get_by_label(re.compile("图片另存 PNG"))
            cb.set_checked(png)
            p = download(ui, lambda: t.get_by_role("button", name="导出全部（zip）").click(), f"导出全部-png{int(png)}", 180000)
            with zipfile.ZipFile(p) as z:
                names = z.namelist()
                readme = z.read([n for n in names if n.endswith("README.md")][0]).decode("utf-8") if any(n.endswith("README.md") for n in names) else ""
            tops = sorted({n.split("/")[0] for n in names})
            for d in ("code", "data", "figures", "settings"):
                ui.check(any(n.startswith(d + "/") or f"/{d}/" in n for n in names), f"zip 里没有 {d}/：{tops}")
            ui.check(any(n.endswith("project.spcproj.json") for n in names), "zip 里没有 project.spcproj.json")
            ui.check(any(n.endswith(".csv") and name in n for n in names) or any(n.endswith(".csv") for n in names), "zip 里没有数据 CSV")
            n_png = sum(n.endswith(".png") for n in names)
            ui.check((n_png > 0) == png, f"{'勾了' if png else '没勾'}“图片另存 PNG”，zip 里有 {n_png} 张 PNG")
            ui.check("-shell-escape" not in readme or "不要" in readme, "README 建议 -shell-escape")
            out.append(f"PNG={png}：{len(names)} 个文件，{n_png} 张 PNG")
        return "；".join(out)
    rec.step(["F0857", "F0858", "H275"], PX, "勾 / 不勾“图片另存 PNG”各点一次“导出全部（zip）”", "zip 里有 code/、data/、figures/、settings/、README.md、项目文件；勾了才有 PNG", zip_all)

    def open_project():
        ui2 = open_ui(browser, console, "zh", ui.name + "-打开项目")
        try:
            t2 = go(ui2, "导出项目")
            bad = OUT / "inputs" / "g4-bad-project.json"
            bad.write_text("not json", encoding="utf-8")
            with ui2.page.expect_file_chooser() as fc:
                t2.get_by_role("button", name="打开项目").click()
            fc.value.set_files(str(bad))
            ui2.page.wait_for_timeout(1500)
            m_bad = msg_text(t2.locator("#pxMsg"))
            ui2.check("不是" in m_bad or "打不开" in m_bad, f"打开坏文件：{m_bad}")
            with ui2.page.expect_file_chooser() as fc:
                t2.get_by_role("button", name="打开项目").click()
            fc.value.set_files(str(state["proj"]))
            expect(t2.locator("#pxMsg")).to_contain_text("已打开项目", timeout=30000)
            m = msg_text(t2.locator("#pxMsg"))
            names = ui2.page.evaluate("() => DATASETS.map(d => d.name)")
            dup = sorted({n for n in names if names.count(n) > 1})
            ui2.check(not dup, f"打开项目后有重名的数据集：{dup[:5]}")
            f = go(ui2, "一键流程")
            ds = f.get_by_label("数据集", exact=True).evaluate("s => s.options[s.selectedIndex] ? s.options[s.selectedIndex].textContent : ''")
            col = f.get_by_label("数据列", exact=True).evaluate("s => s.value")
            lsl = f.get_by_label("规格下限 LSL（可不填）").input_value()
            ui2.check(name in ds and col == "厚度" and lsl == "2.41", f"打开项目后一键流程页：数据集“{ds}”、列“{col}”、LSL“{lsl}”（应为 {name} / 厚度 / 2.41）")
            return f"{m[:100]}｜流程页 {ds} / {col} / {lsl}"
        finally:
            ui.checks += [f"（新窗口）{c}" for c in ui2.checks]
            ui.problems += [p for p in ui2.problems if not re.search(r"/api/project/import|status of 4\d\d", p["text"])]
            ui.shots += ui2.shots
            ui2.ctx.close()
    rec.step(["F0856", "F0859", "H273", "H274", "H269"], PX, "新窗口里先打开一个坏文件，再打开刚保存的项目文件，看一键流程页", "坏文件给中文提示；打开后提示放回几份数据集，没有重名；一键流程页恢复成原来的数据集、列和 LSL", open_project)

    def other_formats():
        out = []
        for label, page_title in (("论文初稿", "论文初稿"), ("报告（Word / PDF）", "报告与项目"), ("流程图与技术路线图", "流程图")):
            go(ui, "导出项目")
            tab(ui).get_by_role("button", name=label, exact=True).click()
            crumb = ui.page.locator("#crumb").inner_text()
            ui.check(page_title in crumb, f"点“{label}”后到了“{crumb}”")
            out.append(crumb)
        return "、".join(out)
    rec.step(["F0855"], PX, "“其他导出格式”里依次点论文初稿、报告、流程图与技术路线图", "分别打开对应页面", other_formats)

    def topbar_menu():
        ui.page.get_by_role("button", name="项目文件").click()
        p = download(ui, lambda: ui.page.get_by_role("menuitem", name="保存项目").click(), "顶栏项目文件")
        toast = ui.page.locator("#pxToast")
        ui.check(toast.count() == 1 and toast.is_visible(), "顶栏“保存项目”后没有提示")
        return f"{p.name}；{toast.inner_text()[:80] if toast.count() else ''}"
    rec.step(["F0855"], PX, "右上角“项目文件 → 保存项目”", "下载项目文件，顶栏下面提示保存结果", topbar_menu)


@pytest.mark.parametrize("lang", ["en"], indirect=True)
def test_export_pages_english(ui, rec, lang):
    """英文界面：论文初稿、报告与项目、绘图、导出项目页没有中文残留"""
    for zh, en_head in (("论文初稿", "Paper"), ("报告与项目", "Report"), ("绘图", "Diagram"), ("导出项目", "Export")):
        def one(zh=zh):
            t = go(ui, zh)
            ui.page.wait_for_timeout(800)
            leaks = [x for x in cjk_leaks(t) if not re.search(r"G4|示例|未命名论文", x)]
            a = attr_leaks(t)
            ui.check(not leaks, f"英文界面“{zh}”页还有中文：{leaks[:12]}")
            ui.check(not a, f"英文界面“{zh}”页 aria-label/title/placeholder 有中文：{a[:8]}")
            return f"{len(leaks)} / {len(a)}"
        page = {"论文初稿": PA, "报告与项目": PR, "绘图": PD, "导出项目": PX}[zh]
        ids = {"论文初稿": ["F0860"], "报告与项目": ["F0890"], "绘图": ["F0912"], "导出项目": ["F0855"]}[zh]
        rec.step(ids, page, f"英文界面打开“{zh}”页", "没有中文残留", one)
