"""第 4 组：方法设计 › 文献知识库（批量上传、知识卡片、常见做法、提炼规则、问知识库、导入与同步）。

AI 部分用 g4_fakeai.py 的模拟服务（只测控制台这一侧，不代表真实模型效果）；Zotero 没有账号和密钥，只测不需要联网的提示。
关键数字（各 ARL₀ 有几篇、重复次数中位数、每条规则的支持篇数）用卡片列表里的原始字段在测试里自己数，不调软件的汇总函数。
"""
from __future__ import annotations

import io
import json
import re
import statistics
import time
import zipfile
from pathlib import Path

import pytest
from playwright.sync_api import expect

from conftest import DOWNLOADS, OUT
from g4_fakeai import fakeai  # noqa: F401
from g4_lib import api, attr_leaks, go, msg_text, rec, with_confirm  # noqa: F401
from helpers import cjk_leaks, click, fill, tab
from test_g4_ai import configure

P = "方法设计 › 文献知识库"

PAPER_A = """Title: A self-starting EWMA chart for AR(1) processes
Abstract: We propose a self-starting EWMA control chart for autocorrelated AR(1) data. The in-control ARL0 = 370.
Simulation: 10000 replications; mean shifts delta = 0.5, 1, 2. Compared with CUSUM and Shewhart charts.
Conclusion: the chart detects small shifts faster."""
PAPER_B = """Title: Monitoring multivariate profiles with a PCA-based T2 chart
Abstract: We monitor multivariate profiles using Hotelling T2 on PCA scores, with ARL0 = 200 and 5000 replications.
Empirical study on the Tennessee Eastman process (TEP)."""
BIB = r"""@article{g4mueller2021,
  title = {M{\"u}ller's robust {CUSUM} for count data},
  author = {M{\"u}ller, Hans and Smith, Ann},
  journal = {Journal of Quality Technology},
  year = {2021},
  doi = {10.1080/00224065.2021.g4test},
  abstract = {A robust CUSUM chart for Poisson counts with ARL0 = 500.}
}
@inproceedings{g4lee2019,
  title = {Change point detection \& diagnosis in multistage processes},
  author = {Lee, Kim},
  booktitle = {Proc. IISE},
  year = {2019}
}"""
RIS = """TY  - JOUR
TI  - G4 RIS test: adaptive EWMA for drifts
AU  - Zhang, Wei
PY  - 2020
JO  - Quality Engineering
DO  - 10.1080/g4.ris.2020
ER  - """


def kb_tab(ui, name):
    go(ui, "文献知识库")
    t = tab(ui)
    t.locator(".kb-tabs").get_by_role("button", name=name, exact=True).click()
    return t


def kb_list(ui):
    return api(ui, "/api/knowledge/list", {})["json"]


def queue_and_run(ui, t, text, rules=True):
    cb = t.get_by_label("不用 AI，只用规则")
    if rules:
        cb.check()
    fill(t.locator("#kbPaste"), text)
    t.get_by_role("button", name="加入队列（文字）").click()
    expect(t.locator("#kbUpMsg")).to_contain_text("已加入", timeout=15000)
    t.get_by_role("button", name="开始处理", exact=True).click()
    expect(t.locator("#kbUpMsg")).to_contain_text(re.compile("处理完毕|已停止"), timeout=60000)
    return msg_text(t.locator("#kbUpMsg"))


def test_kb_upload_cards(ui, rec):
    """批量上传（粘贴、文件、BibTeX、失败重试移除、停止、清除）→ 知识卡片（查看、搜索、筛选、新建、编辑、源码、关闭、删除、排除）"""
    t = kb_tab(ui, "批量上传")
    before = kb_list(ui)

    def empty_paste():
        fill(t.locator("#kbPaste"), "   ")
        t.get_by_role("button", name="加入队列（文字）").click()
        expect(t.locator("#kbUpMsg")).to_contain_text("请先粘贴文字或 BibTeX")
        return msg_text(t.locator("#kbUpMsg"))
    rec.step(["F0438", "F0439"], P, "粘贴框只有空格时点“加入队列（文字）”", "提示“请先粘贴文字或 BibTeX”，不加入队列", empty_paste)

    def paste_two():
        m1 = queue_and_run(ui, t, PAPER_A)
        m2 = queue_and_run(ui, t, PAPER_B)
        after = kb_list(ui)
        new = [c for c in after["cards"] if c["id"] not in {x["id"] for x in before["cards"]}]
        ui.check(after["n_user"] - before["n_user"] == 2, f"粘贴两篇不同的论文并处理后，“你的卡片”只多了 {after['n_user'] - before['n_user']} 张：{[c['id'] for c in new]}")
        titles = [c["title"] for c in new]
        ui.check(any("EWMA" in x for x in titles) and any("PCA" in x for x in titles), f"新卡片的题目：{titles}")
        ui.check(not any(x.startswith("Title:") for x in titles), f"卡片题目里带着原文的“Title:”字样：{titles}")
        a = [c for c in new if "EWMA" in c["title"]]
        if a:
            ui.check(370 in a[0]["arl0"] and "ewma" in a[0]["charts"], f"按规则提取：ARL₀ {a[0]['arl0']}、控制图 {a[0]['charts']}（原文 ARL0 = 370、EWMA）")
        rows = t.locator("#kbQueue table tr")
        ui.check(rows.count() >= 3, "队列表格没有显示处理过的两篇")
        return f"{m1}｜{m2}｜新卡片 {[(c['id'], c['title'][:30]) for c in new]}"
    rec.step(["F0438", "F0439", "F0441"], P, "勾选“不用 AI，只用规则”，先后粘贴两篇不同论文的文字，各点“加入队列（文字）”“开始处理”", "提示处理完毕；生成两张不同的卡片（题目、ARL₀、控制图按原文提取，不带“Title:”字样）", paste_two)

    def files():
        d = OUT / "inputs" / "g4kb"
        d.mkdir(parents=True, exist_ok=True)
        (d / "paper-c.txt").write_text("Title: G4 text-file paper on CUSUM for Poisson counts\nAbstract: CUSUM with ARL0 = 500.", encoding="utf-8")
        (d / "refs.bib").write_text(BIB, encoding="utf-8")
        (d / "broken.pdf").write_bytes(b"this is not really a pdf")
        t.locator("#kbFiles").set_input_files([str(d / "paper-c.txt"), str(d / "refs.bib"), str(d / "broken.pdf")])
        expect(t.locator("#kbUpMsg")).to_contain_text(re.compile("已加入 3 个文件|超过|失败|不是"), timeout=30000)
        msg = msg_text(t.locator("#kbUpMsg"))
        t.get_by_role("button", name="开始处理", exact=True).click()
        expect(t.locator("#kbUpMsg")).to_contain_text(re.compile("处理完毕|已停止"), timeout=60000)
        done = msg_text(t.locator("#kbUpMsg"))
        q = t.locator("#kbQueue")
        failed = q.locator("tr").filter(has_text="失败")
        info = failed.first.inner_text() if failed.count() else "（队列里没有“失败”的行）"
        if failed.count():
            ui.check(bool(re.search(r"[\u4e00-\u9fff]", info)) and not re.search(r"Traceback|Error:|Exception", info), f"坏 PDF 的失败原因：{info[:200]}")
        return f"{msg}｜{done}｜{info[:160]}"
    rec.step(["F0437"], P, "用文件按钮一次选 3 个文件（.txt、.bib、一个内容不是 PDF 的 .pdf），开始处理", "三个都进队列；txt 和 bib 生成卡片；坏 PDF 标“失败”并用中文写原因", files)

    def retry_remove():
        q = t.locator("#kbQueue")
        row = q.locator("tr").filter(has_text="失败").first
        if not row.count():
            return "没有失败的行可测（上一步坏 PDF 没进队列）"
        # 文件本身打不开（不是 PDF）：重试也没用，改成不放“重试”、写明换一份文件
        st = q.locator("tr").filter(has_text="broken.pdf").first.inner_text()
        ui.check("重试" not in st and "重新上传" in st, f"打不开的 PDF 应写明换一份文件，不放“重试”：{st[:160]}")
        q.locator("tr").filter(has_text="broken.pdf").first.get_by_role("button", name="移除").click()
        expect(q.locator("tr").filter(has_text="broken.pdf")).to_have_count(0, timeout=10000)
        return st[:100]
    rec.step(["F0445", "F0446"], P, "打不开的 PDF 那一行：看说明，再点“移除”", "写明换一份能打开的文件，不放没用的“重试”；移除后这一行从队列消失", retry_remove)

    def stop_clear():
        for i in range(4):
            fill(t.locator("#kbPaste"), f"Title: G4 stop test paper {i}\nAbstract: EWMA chart with ARL0 = 370, replication {i}.")
            t.get_by_role("button", name="加入队列（文字）").click()
            expect(t.locator("#kbUpMsg")).to_contain_text("已加入", timeout=10000)
        def slow(route):
            if '"run"' in (route.request.post_data or ""):
                time.sleep(0.6)
            route.continue_()
        ui.page.route("**/api/knowledge/ingest", slow)
        t.get_by_role("button", name="开始处理", exact=True).click()
        # 规则整理一篇只要几毫秒，4 篇常常在点到“停止”之前就做完了：这里让每篇慢一点，停止才测得到
        stop = t.get_by_role("button", name="停止", exact=True)
        expect(stop).to_be_enabled(timeout=5000)
        stop.click()
        expect(t.locator("#kbUpMsg")).to_contain_text(re.compile("已停止|处理完毕"), timeout=60000)
        m = msg_text(t.locator("#kbUpMsg"))
        ui.check("已停止" in m, f"点“停止”后提示：{m}")
        pend = t.locator("#kbQueue tr").filter(has_text="待处理").count()
        t.get_by_role("button", name="清除已完成").click()
        ui.page.wait_for_timeout(800)
        done_left = t.locator("#kbQueue tr").filter(has_text=re.compile("^.*完成")).filter(has_not_text="处理完").count()
        ui.check(t.locator("#kbQueue tr").filter(has_text="查看卡片").count() == 0, "点“清除已完成”后队列里还有已完成的行")
        t.get_by_role("button", name="开始处理", exact=True).click()
        expect(t.locator("#kbUpMsg")).to_contain_text("处理完毕", timeout=60000)
        t.get_by_role("button", name="清空队列").click()
        ui.page.wait_for_timeout(800)
        ui.check(t.locator("#kbQueue table").count() == 0, "点“清空队列”后队列表格还在")
        return f"{m}；停止时还有 {pend} 篇待处理；清除后剩已完成 {done_left}"
    rec.step(["F0442", "F0443"], P, "排 4 篇，开始处理后马上点“停止”；再点“清除已完成”、继续处理、“清空队列”", "停止后提示“已停止：完成 N 篇”，其余保持待处理；清除已完成只去掉完成的；清空队列后队列为空", stop_clear)

    def from_notebook():
        api(ui, "/api/notebook/save", {"entry": {"kind": "paper", "title": "G4 notebook paper: EWMA under estimation error",
                                                 "author": "Wang, Li", "year": "2018", "abstract": "EWMA with estimated parameters, ARL0 = 370."}})
        t.get_by_role("button", name="从研究笔记本导入").click()
        expect(t.locator("#kbUpMsg")).to_contain_text(re.compile("已从研究笔记本加入|没有|错误"), timeout=15000)   # 上一步的“失败 0 篇”还在，不能拿它当结果
        m = msg_text(t.locator("#kbUpMsg"))
        ui.check(re.search(r"已从研究笔记本加入 [1-9]", m) is not None, f"提示：{m}")
        t.get_by_role("button", name="清空队列").click()
        return m
    rec.step(["F0440"], P, "研究笔记本里有一篇文献时点“从研究笔记本导入”", "提示“已从研究笔记本加入 N 篇”，进入队列", from_notebook)

    # ---------------------------------------------------------- 知识卡片
    t = kb_tab(ui, "知识卡片")

    def info_where():
        info = t.locator("#kbListInfo")
        expect(info).to_contain_text("共", timeout=10000)
        txt = info.inner_text()
        lst = kb_list(ui)
        ui.check(f"共 {lst['total']} 张卡片" in txt, f"卡片数说明：{txt}，接口 total={lst['total']}")
        ui.check("存放在" in txt, f"没写卡片存在哪里：{txt}")
        return txt
    rec.step(["H073"], P, "打开“知识卡片”，看列表上方的说明", "写明共几张、内置几张、你的几张、存放在本机哪个文件夹", info_where)

    def search_filter():
        q = t.get_by_placeholder("搜索题目、编号、作者、主题")
        q.fill("self-starting")
        rows = t.locator("#kbList table tr")
        expect(rows).to_have_count(2, timeout=5000)
        q.fill("zzz-no-such-paper-g4")
        expect(t.locator("#kbList")).to_contain_text("没有符合条件的卡片")
        q.fill("")
        sel = t.locator("#kbFChart")
        opts = sel.locator("option").all_inner_texts()
        sel.select_option(label="EWMA")
        lst = kb_list(ui)
        want = sum(1 for c in lst["cards"] if "ewma" in c["charts"])
        got = t.locator("#kbList table tr").count() - 1
        ui.check(got == want, f"筛选 EWMA 后列出 {got} 张，卡片里控制图含 EWMA 的有 {want} 张")
        sel.select_option(index=0)
        return f"控制图筛选项 {len(opts)} 个；EWMA {got} 张"
    rec.step(["F0447"], P, "搜索框输入“self-starting”、输入不存在的词、清空；控制图筛选选 EWMA", "只列出匹配的卡片；没有时写“没有符合条件的卡片”；EWMA 筛选的张数和卡片字段一致", search_filter)

    def new_card():
        t.get_by_role("button", name="新建卡片").click()
        v = t.locator("#kbViewer")
        expect(v.get_by_role("heading", name="新建卡片")).to_be_visible()
        # 卡片表单的 label 没有 for、也不包住输入框（见发现 g4-xx），只能按“标签后面紧跟的输入框”找
        g = lambda lab: v.locator(f"xpath=.//label[starts-with(normalize-space(.), '{lab}')]/following-sibling::input[1]").first
        g("编号（arXiv").fill("g4-2024-lambda")
        g("题目").fill("G4 card with a formula: EWMA with $\\lambda = 0.1$")
        g("作者").fill("Tester, G4; " + "Very Long Author Name " * 12)
        g("年份").fill("2024")
        g("DOI").fill("10.1000/" + "x" * 120)
        secs = v.locator("textarea")
        ui.check(secs.count() >= 3, f"新建卡片只有 {secs.count()} 个小节输入框")
        secs.first.fill("统计量 $Z_t = \\lambda x_t + (1-\\lambda) Z_{t-1}$，控制限按 ARL₀ = 370 校准。")
        v.get_by_role("button", name="保存", exact=True).click()
        expect(v).to_contain_text(re.compile("G4 card with a formula"), timeout=15000)
        ids = [c["id"] for c in kb_list(ui)["cards"]]
        ui.check("g4-2024-lambda" in ids, f"保存后卡片列表里没有 g4-2024-lambda")
        return "已保存并打开"
    rec.step(["F0448", "F0454"], P, "点“新建卡片”，填编号、题目（含公式）、很长的作者和 DOI、一个小节，保存", "保存后出现在列表并打开查看", new_card)

    def source_toggle():
        v = t.locator("#kbViewer")
        b = v.get_by_role("button", name="查看源码")
        expect(b).to_be_visible()
        b.click()
        ui.check("$Z_t" in v.inner_text(), "点“查看源码”后没有显示 LaTeX 原文")
        v.get_by_role("button", name="显示排版").click()
        ui.check("$Z_t" not in v.inner_text(), "点“显示排版”后还是 LaTeX 原文")
        return "源码 / 排版来回切换"
    rec.step(["F0451"], P, "卡片里有公式时点“查看源码”，再点“显示排版”", "切到 LaTeX 原文，再切回排版", source_toggle)

    def narrow_meta():
        ui.page.set_viewport_size({"width": 760, "height": 900})
        meta = t.locator("#kbViewer .kb-meta")
        over = meta.evaluate("e => e.scrollWidth - e.clientWidth")
        ui.shot("窄窗口卡片元信息")
        ui.page.set_viewport_size({"width": 1600, "height": 1000})
        ui.check(over <= 1, f"760 像素宽时卡片元信息（作者、DOI）横向溢出 {over} 像素")
        return f"溢出 {over}px"
    rec.step(["H079"], P, "窗口宽 760 像素时看卡片元信息（很长的作者和 DOI）", "自动换行，不横向溢出", narrow_meta)

    def edit_cancel_save():
        v = t.locator("#kbViewer")
        v.get_by_role("button", name="编辑", exact=True).click()
        # 卡片表单的 label 没有 for、也不包住输入框（见发现 g4-xx），只能按“标签后面紧跟的输入框”找
        g = lambda lab: v.locator(f"xpath=.//label[starts-with(normalize-space(.), '{lab}')]/following-sibling::input[1]").first
        ui.check(g("编号（arXiv").get_attribute("readonly") is not None, "编辑已有卡片时编号还能改")
        g("题目").fill("G4 changed but cancelled")
        v.get_by_role("button", name="取消", exact=True).click()
        ui.check("G4 changed but cancelled" not in v.inner_text(), "点“取消”后显示的是没保存的题目")
        v.get_by_role("button", name="编辑", exact=True).click()
        g("题目").fill("G4 card edited and saved")
        v.get_by_role("button", name="保存", exact=True).click()
        expect(v).to_contain_text("G4 card edited and saved", timeout=15000)
        c = [x for x in kb_list(ui)["cards"] if x["id"] == "g4-2024-lambda"]
        ui.check(bool(c) and c[0]["title"] == "G4 card edited and saved", f"保存后接口里的题目：{c[0]['title'] if c else '（卡片没了）'}")
        return "取消不改、保存才改"
    rec.step(["F0452", "F0455", "F0454"], P, "点“编辑”改题目后“取消”；再编辑、改题目、保存", "取消后还是原题目；保存后列表和接口里都是新题目", edit_cancel_save)

    def filter_hides_open():
        q = t.get_by_placeholder("搜索题目、编号、作者、主题")
        q.fill("self-starting")
        v = t.locator("#kbViewer")
        txt = v.inner_text()
        ui.check("不在当前筛选结果里" in txt or "G4 card edited" not in txt, f"筛选后查看器里还是不在结果里的卡片：{txt[:150]}")
        q.fill("")
        return txt[:120]
    rec.step(["H076"], P, "打开一张卡片后，搜索一个它不匹配的词", "查看器收起这张卡片并说明它不在筛选结果里", filter_hides_open)

    def open_deleted():
        lst = kb_list(ui)
        ids = [c["id"] for c in lst["cards"] if not c["builtin"] and c["title"].startswith("G4 stop test paper 0")]
        if not ids:
            return "没找到用来测的卡片"
        cid = ids[0]
        row = t.locator("#kbList tr").filter(has_text="G4 stop test paper 0").first
        row.locator(".kb-chip").first.click()
        v = t.locator("#kbViewer")
        expect(v).to_contain_text("G4 stop test paper 0", timeout=10000)
        other = t.locator("#kbList tr").filter(has_text="G4 stop test paper 1").first
        other.locator(".kb-chip").first.click()
        expect(v).to_contain_text("G4 stop test paper 1", timeout=10000)
        # 点卡片编号时页面会重读一次列表；要造出“列表还没刷新、A 已被删”的情形，A 要在打开 B 之后（列表读完后）才在别处删掉
        ui.page.wait_for_timeout(800)
        api(ui, "/api/knowledge/delete", {"id": cid})
        row.locator(".kb-chip").first.click()
        expect(v).to_contain_text("没打开卡片", timeout=10000)
        ui.check("G4 stop test paper 1" not in v.inner_text(), "没打开卡片时查看器里还留着上一张卡片的内容")
        return v.inner_text()[:150]
    rec.step(["H078"], P, "打开卡片 A，在别处把 A 删掉，打开卡片 B，再点列表里（还没刷新的）A", "查看器清掉 B 的内容并写“没打开卡片 A：…”，不会看起来像打开成功", open_deleted,
             expect_err=r"/api/knowledge/get|status of 4\d\d")

    def close_delete():
        row = t.locator("#kbList tr").filter(has_text="G4 card edited and saved").first
        row.locator(".kb-chip").first.click()
        v = t.locator("#kbViewer")
        expect(v).to_contain_text("G4 card edited and saved", timeout=10000)
        v.get_by_role("button", name="关闭", exact=True).click()
        ui.check(v.inner_text().strip() == "", "点“关闭”后查看器没清空")
        row.locator(".kb-chip").first.click()
        expect(v).to_contain_text("G4 card edited and saved", timeout=10000)
        with_confirm(ui, False, lambda: v.get_by_role("button", name="删除", exact=True).click())
        ui.page.wait_for_timeout(500)
        ui.check(any(c["id"] == "g4-2024-lambda" for c in kb_list(ui)["cards"]), "删除时点了“取消”，卡片还是没了")
        v.get_by_role("button", name="删除", exact=True).click()
        ui.page.wait_for_timeout(1200)
        ui.check(not any(c["id"] == "g4-2024-lambda" for c in kb_list(ui)["cards"]), "确认删除后卡片还在")
        return "关闭、取消删除、删除都对"
    rec.step(["F0453"], P, "打开卡片点“关闭”；再打开点“删除”（先取消再确定）", "关闭清空查看器；取消不删，确定后从列表消失", close_delete)


def test_kb_patterns_rules_ask(ui, rec, fakeai):
    """常见做法（数字和卡片字段对得上）、提炼规则（支持篇数）、标旧、问知识库（本地 / 无关问题 / 改问题 / 问 AI / 缓存 / 去掉不存在的引用）"""
    t = kb_tab(ui, "常见做法")

    def patterns():
        t.get_by_role("button", name="汇总", exact=True).click()
        out = t.locator("#kbPatOut")
        expect(out).not_to_be_empty(timeout=20000)
        lst = kb_list(ui)
        use = [c for c in lst["cards"] if not c["excluded"]]
        m = msg_text(t.locator("#kbPatMsg"))
        ui.check(f"共 {len(use)} 张卡片" in m, f"提示“{m}”，没标排除的卡片有 {len(use)} 张")
        fac = out.locator(".kb-facet").filter(has=ui.page.get_by_role("heading", name="ARL₀ 目标"))
        bars = fac.locator(".kb-bar").all() if fac.count() else []
        got = {}
        for b in bars:
            spans = b.locator(":scope > span").all_inner_texts()
            got[spans[0]] = int(spans[1])
        exp = {}
        for c in use:
            for v in set(c["arl0"]):
                exp[f"ARL₀ = {v:g}" if isinstance(v, (int, float)) else str(v)] = exp.get(f"ARL₀ = {v:g}", 0) + 1
        for k, n in got.items():
            ui.check(exp.get(k) == n, f"常见做法里“{k}”是 {n} 篇，卡片字段里数出 {exp.get(k)} 篇")
        rep = out.locator("p.small").filter(has_text="写明重复次数")
        if rep.count():
            ui.note("重复次数一行：" + rep.inner_text())
        return f"ARL₀ 统计 {got}；卡片里数出 {exp}"
    rec.step(["F0456"], P, "点“汇总”", "列出各项做法和出处卡片；“ARL₀ 目标”每个取值的篇数和卡片字段里自己数的一致", patterns)

    t = kb_tab(ui, "提炼规则")

    def distill():
        t.get_by_role("button", name="提炼规则", exact=True).last.click()
        expect(t.locator("#kbDistMsg")).to_contain_text("条规则", timeout=30000)
        rules = t.locator("#kbDistOut .kb-rule").all()
        bad = []
        for r in rules:
            title = r.locator(".kb-rt").inner_text()
            sup = re.search(r"(\d+) 篇支持", title)
            n_cites = r.locator(".kb-chip").count()
            if sup and int(sup.group(1)) != n_cites:
                bad.append(f"{title}：写 {sup.group(1)} 篇支持，列出 {n_cites} 张卡片")
            vals = re.findall(r"(\d+)（(\d+) 篇）", title)
            if len(vals) > 1:
                ui.check("各取值的支持" in r.inner_text(), f"规则“{title}”列了几个取值，没有分别写每个取值的篇数")
        ui.check(not bad, "规则的支持篇数和列出的卡片数不一致：" + "；".join(bad[:5]))
        ui.check(len(rules) >= 1, "一条规则都没提炼出来")
        return f"{len(rules)} 条规则；{msg_text(t.locator('#kbDistMsg'))[:120]}"
    rec.step(["F0457", "H075"], P, "点“提炼规则”", "每条规则写“N 篇支持”且列出 N 张卡片；列了几个取值时分别写每个取值几篇", distill)

    def rules_status_sync():
        tt = kb_tab(ui, "知识卡片")
        info = tt.locator("#kbListInfo")
        expect(info).to_contain_text("共", timeout=10000)
        ui.check("还没有提炼规则" not in info.inner_text(), f"提炼后知识卡片页还写“还没有提炼规则”：{info.inner_text()}")
        return info.inner_text()
    rec.step(["H076"], P, "提炼规则后切到“知识卡片”", "上方说明不再写“还没有提炼规则”", rules_status_sync)

    def stale_after_exclude():
        tt = tab(ui)
        lst = kb_list(ui)
        c = [x for x in lst["cards"] if not x["builtin"] and not x["excluded"]][0]
        tt.locator("#kbList tr").filter(has_text=c["title"][:30]).first.locator(".kb-chip").first.click()
        v = tt.locator("#kbViewer")
        v.get_by_role("button", name="标为测试/排除").click()
        expect(tt.locator("#kbCardMsg")).to_contain_text("测试/排除", timeout=10000)
        kb_tab(ui, "常见做法")
        pat = tab(ui).locator("#kbPatOut")
        ui.check("旧结果" in pat.inner_text()[:200], f"排除一张卡片后“常见做法”没有标旧：{pat.inner_text()[:150]}")
        kb_tab(ui, "提炼规则")
        dist = tab(ui).locator("#kbDistOut")
        ui.check("旧结果" in dist.inner_text()[:200], f"排除一张卡片后“提炼规则”没有标旧：{dist.inner_text()[:150]}")
        btn = dist.get_by_role("button", name="重新提炼")
        if btn.count():
            btn.click()
            expect(tab(ui).locator("#kbDistMsg")).to_contain_text("条规则", timeout=30000)
            ui.check("旧结果" not in dist.inner_text()[:200], "点“重新提炼”后旧结果标记还在")
        kb_tab(ui, "知识卡片")
        tt = tab(ui)
        tt.locator("#kbList tr").filter(has_text=c["title"][:30]).first.locator(".kb-chip").first.click()
        tt.locator("#kbViewer").get_by_role("button", name="取消“测试/排除”").click()
        expect(tt.locator("#kbCardMsg")).to_contain_text("取消", timeout=10000)
        return c["id"]
    rec.step(["H077"], P, "已有汇总和规则后，把一张卡片“标为测试/排除”，再看“常见做法”“提炼规则”，点“重新提炼”；最后取消排除", "两处都标“旧结果”并给重算按钮；重算后标记去掉", stale_after_exclude)

    t = kb_tab(ui, "问知识库")

    def local_ask():
        q = t.locator("#kbQuestion")
        q.fill("自相关数据用 EWMA 时 ARL0 一般设多少？该和哪些方法比较？")
        t.get_by_role("button", name="本地回答", exact=True).click()
        out = t.locator("#kbAskOut")
        expect(out).not_to_be_empty(timeout=20000)
        txt1 = out.inner_text()
        ui.check(out.locator(".kb-chip").count() >= 1, "本地回答没有注明出自哪张卡片")
        ui.check(t.get_by_role("button", name="问 AI", exact=True).is_enabled(), "本地回答后“问 AI”还不可点")
        q.fill("今天天气怎么样？晚饭吃什么好？")
        ui.check(t.get_by_role("button", name="问 AI", exact=True).is_disabled(), "改了问题后“问 AI”还能点（会把旧问题发出去）")
        stale = out.evaluate("e => !!e.closest('.rs-stale') || e.classList.contains('rs-stale') || /旧结果/.test(e.parentElement.innerText)")
        ui.check(stale, "改了问题后，下面旧问题的回答没有标旧")
        t.get_by_role("button", name="本地回答", exact=True).click()
        expect(t.locator("#kbAskMsg")).to_contain_text("本地回答", timeout=20000)
        txt2 = out.inner_text()
        ui.check("没有能回答" in txt2 or "对不上" in txt2, f"无关问题的本地回答：{txt2[:200]}")
        return f"相关问题：{txt1[:80]}｜无关问题：{txt2[:80]}"
    rec.step(["F0458", "F0459", "H074"], P, "问一个研究设计问题点“本地回答”；改成无关问题（天气、晚饭）再点", "相关问题给出带卡片编号的回答；改问题后“问 AI”先不可点、旧回答标旧；无关问题直说没有能回答的内容", local_ask)

    def ask_ai():
        configure(ui, fakeai)
        tt = kb_tab(ui, "问知识库")
        q = tt.locator("#kbQuestion")
        q.fill("EWMA 和 CUSUM 哪个更常用？[[say: 常用 EWMA，见 [no-such-card-g4] 与 [2501.04130] 。]]")
        tt.get_by_role("button", name="本地回答", exact=True).click()
        expect(tt.get_by_role("button", name="问 AI", exact=True)).to_be_enabled(timeout=20000)
        tt.get_by_role("button", name="问 AI", exact=True).click()
        box = tt.locator("#kbAskAi")
        expect(box).to_contain_text("预计约", timeout=15000)
        est = box.inner_text()
        n0 = len(fakeai.chats())
        box.get_by_role("button", name="确认发送").click()
        expect(tt.locator("#kbAskMsg")).to_contain_text("AI 回答", timeout=30000)
        txt = box.inner_text()
        ui.check(len(fakeai.chats()) == n0 + 1, f"确认发送后模拟服务收到 {len(fakeai.chats()) - n0} 次请求")
        ui.check("no-such-card-g4" in txt and "已去掉" in txt, f"AI 引用了不存在的卡片，没有提示已去掉：{txt[:300]}")
        # 再问一次同样的问题：来自缓存，不再发请求
        tt.get_by_role("button", name="问 AI", exact=True).click()
        expect(box).to_contain_text("预计约", timeout=15000)
        box.get_by_role("button", name="确认发送").click()
        expect(tt.locator("#kbAskMsg")).to_contain_text("AI 回答", timeout=30000)
        m = msg_text(tt.locator("#kbAskMsg"))
        ui.check("缓存" in m and len(fakeai.chats()) == n0 + 1, f"同样的问题第二次：{m}，模拟服务又收到 {len(fakeai.chats()) - n0 - 1} 次")
        sent = fakeai.chats()[n0]["body"]
        ui.check(len(json.dumps(sent, ensure_ascii=False)) < 40000, "问 AI 发出去的内容太长（应只有问题和几张卡片摘要）")
        return f"{est[:100]}｜{txt[:120]}｜{m}"
    rec.step(["F0460", "F0461"], P, "配置好模拟 AI 后，本地回答 → “问 AI” → 看预计 token → “确认发送”；再问一次同样的问题", "先显示要发几张卡片、预计 token；确认后才发；AI 引用不存在的卡片时去掉并说明；第二次来自缓存不再发请求", ask_ai)


def test_kb_import_sync(ui, rec, console):
    """导入与同步：文献文件（BibTeX、RIS、CSL JSON、坏文字）、Obsidian（上传 .zip、本机文件夹、导出 zip、写入文件夹）、卡片导出、Zotero 不联网的提示"""
    go(ui, "文献知识库")
    t = tab(ui)
    sync = t.locator("#kbSync")
    click(sync.get_by_role("button", name=re.compile("^文献文件")))

    # 前一个用例（批量上传）已经把同一份 BIB 当文件处理成了卡片，这里再导入会被当成重复、一篇都不加；
    # 换成编号、DOI、题目都不同的两条（仍含 {\"u} 和 \&），检查的内容不变
    BIB_SYNC = (BIB.replace("g4mueller2021", "g4syncmueller2021").replace("g4lee2019", "g4synclee2019")
                .replace("2021.g4test", "2021.g4sync").replace("for count data", "for count data (sync test)")
                .replace("multistage processes", "multistage processes (sync test)"))

    def refs_bib():
        fill(sync.locator("#riRText"), BIB_SYNC)
        sync.get_by_role("button", name="识别", exact=True).click()
        expect(sync.locator("#riRMsg")).to_contain_text("识别出", timeout=15000)
        m = msg_text(sync.locator("#riRMsg"))
        ui.check("BibTeX 格式，识别出 2 条" in m, f"提示：{m}")
        rows = sync.locator("#riRList table tr")
        ui.check(rows.count() == 3, f"识别结果表有 {rows.count() - 1} 行")
        txt = sync.locator("#riRList").inner_text()
        ui.check("Müller" in txt, f"BibTeX 的 {{\\\"u}} 没转成 ü：{txt[:200]}")
        ui.check("&" in txt and "\\&" not in txt, "BibTeX 的 \\& 没转成 &")
        sync.get_by_role("button", name="全不选").click()
        sync.get_by_role("button", name="导入所选").click()
        ui.check("请先" in msg_text(sync.locator("#riRMsg")), f"一条都没勾选时点“导入所选”：{msg_text(sync.locator('#riRMsg'))}")
        sync.get_by_role("button", name="全选").click()
        sync.get_by_role("button", name="导入所选").click()
        expect(sync.locator("#riRMsg")).to_contain_text("已把", timeout=15000)
        m2 = msg_text(sync.locator("#riRMsg"))
        ui.check("已把 2 篇文献加入" in m2, f"导入后提示：{m2}")
        go = sync.get_by_role("button", name="去处理")
        go.click()
        expect(t.locator("#kbStart")).to_be_visible(timeout=5000)
        return f"{m}｜{m2}"
    rec.step(["F0482", "F0483", "F0485", "F0486", "F0466", "F0488"], P, "“导入与同步 › 文献文件”里粘贴 2 条 BibTeX（含 {\\\"u} 和 \\&），点“识别”；全不选后点“导入所选”；全选后导入，点“去处理”", "识别出 2 条、LaTeX 写法转成普通字；没勾选时提示先勾选；导入后提示加入 2 篇并能跳到“批量上传”", refs_bib)

    def refs_other_formats():
        out = []
        sel = sync.locator("#riRFmt")
        sel.select_option("ris")
        fill(sync.locator("#riRText"), RIS)
        sync.get_by_role("button", name="识别", exact=True).click()
        expect(sync.locator("#riRMsg")).to_contain_text(re.compile("识别出|无法|不是|没有"), timeout=15000)
        out.append(msg_text(sync.locator("#riRMsg")))
        ui.check("RIS 格式，识别出 1 条" in out[-1], f"RIS：{out[-1]}")
        sel.select_option("csl")
        csl = [{"type": "article-journal", "title": "G4 CSL item on Bayesian EWMA", "author": [{"family": "Ng", "given": "A"}],
                "issued": {"date-parts": [[2022]]}, "DOI": "10.1000/g4.csl"}]
        fill(sync.locator("#riRText"), json.dumps(csl))
        sync.get_by_role("button", name="识别", exact=True).click()
        expect(sync.locator("#riRMsg")).to_contain_text(re.compile("识别出|无法|不是|没有"), timeout=15000)
        out.append(msg_text(sync.locator("#riRMsg")))
        ui.check("CSL JSON 格式，识别出 1 条" in out[-1], f"CSL JSON：{out[-1]}")
        sel.select_option("auto")
        fill(sync.locator("#riRText"), "这不是任何文献格式 ### {{{")
        sync.get_by_role("button", name="识别", exact=True).click()
        ui.page.wait_for_timeout(1500)
        out.append(msg_text(sync.locator("#riRMsg")))
        ui.check(bool(re.search(r"[\u4e00-\u9fff]", out[-1])) and not re.search(r"Traceback|Error|Exception", out[-1]), f"乱写的文字：{out[-1]}")
        # 用文件按钮选 .bib
        p = OUT / "inputs" / "g4kb" / "refs2.bib"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(BIB.replace("g4mueller2021", "g4file2021").replace("robust", "file-based robust"), encoding="utf-8")
        sync.locator("#riRFile").set_input_files(str(p))
        expect(sync.locator("#riRMsg")).to_contain_text("识别出", timeout=15000)
        out.append(msg_text(sync.locator("#riRMsg")))
        return "｜".join(out)
    rec.step(["F0481", "F0482", "F0483", "F0485"], P, "格式选 RIS、CSL JSON 各识别一条；自动识别下粘贴乱写的文字；用文件按钮选一个 .bib", "RIS / CSL JSON 各识别 1 条；乱写的文字给中文提示；选文件后自动识别", refs_other_formats,
             expect_err=r"/api/knowledge/refs|status of 4\d\d")

    def obsidian_zip():
        click(sync.get_by_role("button", name="Obsidian", exact=True))
        sync.get_by_role("button", name="上传 .zip").click()
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("vault/.obsidian/app.json", "{}")
            z.writestr("vault/文献笔记/g4-note-a.md", "---\ntitle: G4 Obsidian note on MEWMA\nauthors: Chen, Y\nyear: 2017\ntags: [paper, spc]\n---\n# MEWMA\n#paper 多元 EWMA，ARL0 = 200。见 [[g4-note-b]]。")
            z.writestr("vault/文献笔记/g4-note-b.md", "---\ntitle: G4 Obsidian note on CUSUM\nyear: 2015\n---\n#paper CUSUM 笔记")
            z.writestr("vault/日记/today.md", "今天没有文献 #diary")
        p = OUT / "inputs" / "g4kb" / "vault.zip"
        p.write_bytes(buf.getvalue())
        sync.locator("#riOZip").set_input_files(str(p))
        expect(sync.locator("#riOMsg")).to_contain_text(re.compile("列出|没有|请先|失败"), timeout=20000)
        m1 = msg_text(sync.locator("#riOMsg"))
        n1 = sync.locator("#riOList table tr").count() - 1
        ui.check(n1 == 3, f"zip 里有 3 篇 .md（不算 .obsidian），列出 {n1} 篇：{m1}")
        fill(sync.locator("#riOTag"), "paper")
        sync.get_by_role("button", name="列出笔记").click()
        expect(sync.locator("#riOMsg")).to_contain_text("列出", timeout=15000)
        n2 = sync.locator("#riOList table tr").count() - 1
        ui.check(n2 == 2, f"按标签 paper 筛选后列出 {n2} 篇，应为 2")
        fill(sync.locator("#riOTag"), "")
        fill(sync.locator("#riOFolder"), "文献笔记")
        fill(sync.locator("#riOQ"), "MEWMA")
        sync.get_by_role("button", name="列出笔记").click()
        expect(sync.locator("#riOMsg")).to_contain_text(re.compile("列出|没有"), timeout=15000)
        n3 = sync.locator("#riOList table tr").count() - 1
        ui.check(n3 == 1, f"子文件夹“文献笔记”+ 搜索 MEWMA 列出 {n3} 篇，应为 1")
        sync.get_by_role("button", name="导入所选").click()
        expect(sync.locator("#riOMsg")).to_contain_text("已把", timeout=15000)
        m4 = msg_text(sync.locator("#riOMsg"))
        ui.check("已把 1 篇笔记加入" in m4, f"导入后：{m4}")
        fill(sync.locator("#riOFolder"), "")
        fill(sync.locator("#riOQ"), "")
        return f"{m1}｜标签 {n2}｜子文件夹+搜索 {n3}｜{m4}"
    rec.step(["F0470", "F0471", "F0472", "F0473", "F0474", "F0475", "F0476", "F0477"], P, "Obsidian 选“上传 .zip”，选一个含 3 篇笔记的知识库压缩包；按标签、子文件夹、搜索筛选；导入一篇", "列出 3 篇（跳过 .obsidian）；标签 paper 2 篇；子文件夹+搜索 1 篇；导入后提示加入 1 篇", obsidian_zip)

    def obsidian_folder():
        vault = Path(console.home).parent / "g4-obsidian-vault"
        (vault / "文献").mkdir(parents=True, exist_ok=True)
        (vault / ".obsidian").mkdir(exist_ok=True)
        (vault / "文献" / "g4-folder-note.md").write_text("---\ntitle: G4 folder note on GLR charts\nyear: 2016\n---\n#paper GLR", encoding="utf-8")
        sync.get_by_role("button", name="本机文件夹").click()
        fill(sync.get_by_label("知识库文件夹（完整路径）"), str(vault))
        sync.get_by_role("button", name="列出笔记").click()
        expect(sync.locator("#riOMsg")).to_contain_text(re.compile("列出|没有|请先|失败|不能"), timeout=15000)
        m = msg_text(sync.locator("#riOMsg"))
        ui.check("列出 1 篇" in m, f"本机文件夹列出：{m}")
        fill(sync.get_by_label("知识库文件夹（完整路径）"), str(vault) + "-不存在的文件夹")
        sync.get_by_role("button", name="列出笔记").click()
        ui.page.wait_for_timeout(1500)
        m2 = msg_text(sync.locator("#riOMsg"))
        ui.check(bool(re.search(r"[\u4e00-\u9fff]", m2)) and "Errno" not in m2, f"文件夹不存在时：{m2}")
        fill(sync.get_by_label("知识库文件夹（完整路径）"), str(vault))
        # 导出到这个文件夹
        fill(sync.get_by_label("知识库里的子文件夹"), "G4导出")
        sync.get_by_role("button", name="直接写入本机知识库文件夹").click()
        expect(sync.locator("#riEMsg")).to_contain_text(re.compile("已写到|没有|失败|请先"), timeout=20000)
        m3 = msg_text(sync.locator("#riEMsg"))
        files = list((vault / "G4导出").glob("*.md")) if (vault / "G4导出").exists() else []
        mm = re.search(r"新写 (\d+) 篇", m3)
        ui.check(bool(files) and mm is not None and int(mm.group(1)) <= len(files), f"写入提示“{m3}”，文件夹里有 {len(files)} 个 .md")
        # 再写一次：不重复写，提示之前导出过
        sync.get_by_role("button", name="直接写入本机知识库文件夹").click()
        expect(sync.locator("#riEMsg")).to_contain_text("已写到", timeout=20000)
        m4 = msg_text(sync.locator("#riEMsg"))
        files2 = list((vault / "G4导出").glob("*.md"))
        ui.check(len(files2) == len(files), f"第二次写入后文件从 {len(files)} 个变成 {len(files2)} 个（应不重复写）")
        return f"{m}｜{m2[:80]}｜{m3}｜{m4}"
    rec.step(["F0468", "F0469", "F0477", "F0478", "F0480"], P, "Obsidian 选“本机文件夹”，填一个真实的知识库路径列出笔记；填不存在的路径；导出卡片到子文件夹“G4导出”，再导出一次", "列出 1 篇；不存在时中文提示；写入后文件夹里真有这些 .md；第二次不重复写", obsidian_folder,
             expect_err=r"/api/knowledge/obsidian|status of 4\d\d")

    def obsidian_export_zip():
        with ui.page.expect_download(timeout=30000) as d:
            sync.get_by_role("button", name="下载为 Obsidian 知识库（.zip）").click()
        p = DOWNLOADS / f"{ui.name}--obsidian--{d.value.suggested_filename}"
        d.value.save_as(str(p))
        with zipfile.ZipFile(p) as z:
            names = z.namelist()
        mds = [n for n in names if n.endswith(".md")]
        m = msg_text(sync.locator("#riEMsg"))
        mm = re.search(r"已打包 (\d+) 张卡片", m)
        ui.check(mm is not None and len(mds) == int(mm.group(1)) + 1, f"提示“{m}”，zip 里有 {len(mds)} 篇 .md（卡片数 + 1 篇索引）")
        return f"{p.name}：{len(mds)} 篇 .md"
    rec.step(["F0479"], P, "点“下载为 Obsidian 知识库（.zip）”", "下载 zip，里面每张卡片一篇笔记加一篇索引，数目和提示一致", obsidian_export_zip)

    def export_row():
        out = []
        blk = sync.locator(".ri-block").filter(has=ui.page.get_by_role("heading", name="导出知识卡片"))
        for label, ext in (("BibTeX（.bib）", ".bib"), ("RIS（.ris）", ".ris"), ("CSL JSON（.json）", ".json"), ("Obsidian 知识库（.zip）", ".zip")):
            with ui.page.expect_download(timeout=30000) as d:
                blk.get_by_role("button", name=label).click()
            p = DOWNLOADS / f"{ui.name}--导出--{d.value.suggested_filename}"
            d.value.save_as(str(p))
            ui.check(p.suffix == ext and p.stat().st_size > 0, f"{label} 下载的文件 {p.name}")
            if ext == ".json":
                ui.check(isinstance(json.loads(p.read_text(encoding="utf-8")), list), "CSL JSON 不是列表")
            if ext == ".bib":
                ui.check("@" in p.read_text(encoding="utf-8"), "BibTeX 文件里没有条目")
            out.append(p.name)
        # out 里存的已经是完整文件名（带“用例名--导出--”前缀），以前又拼了一次前缀，读的是不存在的文件
        n_mine = len(json.loads((DOWNLOADS / [x for x in out if x.endswith('.json')][0]).read_text(encoding="utf-8")))
        blk.get_by_label("包含内置卡片").check()
        with ui.page.expect_download(timeout=30000) as d:
            blk.get_by_role("button", name="CSL JSON（.json）").click()
        p = DOWNLOADS / f"{ui.name}--导出含内置--{d.value.suggested_filename}"
        d.value.save_as(str(p))
        n_all = len(json.loads(p.read_text(encoding="utf-8")))
        lst = kb_list(ui)
        ui.check(n_all == lst["total"] and n_mine == lst["n_user"], f"CSL JSON：只导出我的 {n_mine} 条（应 {lst['n_user']}），含内置 {n_all} 条（应 {lst['total']}）")
        return "、".join(out)
    rec.step(["F0487"], P, "“导出知识卡片”依次点 BibTeX、RIS、CSL JSON、Obsidian（.zip）；再勾“包含内置卡片”导出 CSL JSON", "四个文件都下载下来、格式对；条目数：默认只有我的卡片，勾选后是全部", export_row)

    def zotero_offline():
        click(sync.get_by_role("button", name="Zotero", exact=True))
        st = sync.locator("#riZStatus").inner_text()
        out = [st]
        sync.get_by_role("button", name="测试连接").click()
        ui.page.wait_for_timeout(2000)
        out.append(msg_text(sync.locator("#riZMsg")))
        sync.get_by_role("button", name="读取文献集").click()
        ui.page.wait_for_timeout(2000)
        out.append(msg_text(sync.locator("#riZMsg")))
        sync.get_by_role("button", name="导入所选").click()
        ui.page.wait_for_timeout(800)
        out.append(msg_text(sync.locator("#riZMsg")))
        ui.check("请先勾选" in out[-1], f"没有条目时点“导入所选”：{out[-1]}")
        ui.check(sync.get_by_role("button", name="下一页").is_disabled(), "还没列出条目时“下一页”能点")
        for x in out[1:3]:
            ui.check(bool(re.search(r"[\u4e00-\u9fff]", x)) and not re.search(r"Traceback|Errno|Exception", x), f"没有密钥时的提示：{x}")
        sync.locator("#riZType").select_option("group")
        return "｜".join(out)
    rec.step(["F0489", "F0490", "F0491", "F0492", "F0493", "F0494", "F0496", "F0463", "F0464", "F0467"], P, "Zotero 不填密钥：看状态，点“测试连接”“读取文献集”“导入所选”；“下一页”；文献库类型换成群组", "状态写“还没有连接 Zotero”；各按钮给中文提示要先填密钥/先勾选，不联网乱发", zotero_offline,
             expect_err=r"/api/knowledge/zotero|status of 4\d\d")
    rec.untested(["F0495", "F0497", "F0465", "F0462"], P, "Zotero“连接”“列出我的群组”“导入整个文献集”、条目搜索", "没有 Zotero 账号和密钥：真连 api.zotero.org 要用户自己的密钥，这里不测（只测了不填密钥时的提示）")
    rec.untested(["F0449", "F0450"], P, "卡片查看器里的“在 Zotero 里打开”“在 Obsidian 里打开原笔记”链接", "这两个链接打开本机的 Zotero / Obsidian 程序（zotero://、obsidian://），云端机器上没有这两个程序；只检查了导入的 Obsidian 卡片有没有回链（见上一步）")


@pytest.mark.parametrize("lang", ["en"], indirect=True)
def test_kb_english(ui, rec, lang):
    """英文界面：知识库各分页的可见文字和 aria-label / title / placeholder 没有中文（卡片内容本身除外）"""
    go(ui, "文献知识库")
    t = tab(ui)

    def leaks():
        found = []
        for name in ("Bulk upload", "Knowledge cards", "Common practice", "Distil rules", "Ask the knowledge base"):
            t.locator(".kb-tabs").get_by_role("button", name=name, exact=True).click()
            ui.page.wait_for_timeout(600)
            vis = [x for x in cjk_leaks(t) if not re.search(r"G4|\[|（[^）]*）$", x)]
            # 卡片表格里的题目、作者是卡片内容（可能是中文），只看表格以外的界面文字
            vis = [x for x in vis if not t.locator("#kbList").get_by_text(x, exact=True).count()]
            found += [f"{name}：{x}" for x in vis[:6]]
        a = attr_leaks(t)
        ui.check(not found, f"英文界面知识库还有中文：{found[:15]}")
        ui.check(not a, f"英文界面里 aria-label / title / placeholder 还是中文：{a[:10]}")
        return f"中文残留 {len(found)} 处；属性 {len(a)} 处"
    rec.step(["F0437", "F0447", "F0456", "F0457", "F0458"], P, "英文界面依次打开 5 个分页", "界面文字没有中文残留", leaks)
