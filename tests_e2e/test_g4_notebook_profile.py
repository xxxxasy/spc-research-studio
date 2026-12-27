"""第 4 组：工具箱 › 研究笔记本、工具箱 › 我的偏好。

研究笔记本：研究方案（模板、规格、冻结、历史版本、逐次运行记录审计）、文献卡片（手动、导入、BibTeX、本机 Zotero 提示）、
论文笔记、实验记录、待办、规范要点、备份恢复、Markdown / Obsidian 导出、项目进度。
逐次运行记录审计的受限均值、MCSE、删失率、受限 CED 用 numpy 按定义自己算，和页面表格对照。
我的偏好：第一屏的常用参数（含预填到偏移扫描页）、写作偏好（核对确实附在发给 AI 的内容里）、密码锁；“更多”里的场景、改过的解读、页面顺序记录和开关、导出导入清空。
"""
from __future__ import annotations

import json
import re
import zipfile
from pathlib import Path

import numpy as np
import pytest
from playwright.sync_api import expect

from conftest import DOWNLOADS, OUT
from g4_fakeai import fakeai  # noqa: F401
from g4_lib import api, attr_leaks, go, msg_text, rec, with_confirm  # noqa: F401
from helpers import arl_subpage, cjk_leaks, fill
from test_g4_ai import ask, configure

PN = "工具箱 › 研究笔记本"
PP = "工具箱 › 我的偏好"


def fld(scope, label):
    """笔记本表单的字段：<div><label>文字</label><input></div>（label 没有 for，所以 get_by_label 找不到，见 g4 问题清单）。"""
    return scope.locator(f"div:has(> label:text-is('{label}')) > :is(input, select, textarea)").first


def sub(ui, name):
    box = ui.page.locator("#notebookBox")
    box.locator(".nbtabs").get_by_role("button", name=re.compile(re.escape(name))).click()
    return box


def download(ui, click, label):
    with ui.page.expect_download(timeout=30000) as d:
        click()
    p = DOWNLOADS / f"{ui.name}--{label}--{d.value.suggested_filename}"
    d.value.save_as(str(p))
    return p


def test_notebook(ui, rec, console):
    """研究笔记本：方案 / 文献 / 笔记 / 实验记录 / 待办 / 规范 / 备份 / 导出 / 项目进度"""
    t = go(ui, "研究笔记本")
    box = ui.page.locator("#notebookBox")
    expect(box.locator(".nbtabs")).to_be_visible(timeout=15000)

    def labels_linked():
        sub(ui, "研究方案")
        box.get_by_role("button", name="新建研究方案").click()
        n = box.get_by_label("研究主题").count()
        ui.check(n >= 1, "研究笔记本的表单标签没有和输入框关联（label 没有 for / 不包住输入框），读屏软件和按标签找输入框都找不到“研究主题”")
        return f"get_by_label('研究主题') 找到 {n} 个"
    rec.step(["F0962"], PN, "新建研究方案，按标签“研究主题”找输入框", "标签和输入框关联（无障碍）", labels_linked)

    def plan_template():
        topic = fld(box, "研究主题")
        topic.fill("")
        box.get_by_role("button", name="按模板生成").click()
        ui.page.wait_for_timeout(800)
        empty = msg_text(box.locator(".msg").last)
        topic.fill("自相关过程下的可解释多元控制图（G4）")
        fld(box, "模板路线").select_option(label="通用 SPC 路线")
        box.get_by_role("button", name="按模板生成").click()
        expect(box.get_by_role("heading", name=re.compile("新研究方案"))).to_be_visible(timeout=10000)
        details = box.locator("details").count()
        ui.check(details >= 4, f"生成的方案只有 {details} 个折叠小节")
        ui.check(bool(re.search(r"[\u4e00-\u9fff]", empty)), f"主题为空时点“按模板生成”的提示：{empty!r}")
        return f"空主题：{empty[:80]}｜小节 {details} 个"
    rec.step(["F0961", "F0962", "F0963"], PN, "主题为空点“按模板生成”；填主题、模板路线选“通用 SPC 路线”再生成", "空主题给中文提示；生成后出现方案各小节（模板内容）", plan_template,
             expect_err=r"/api/notebook/template")

    def plan_save_freeze():
        spec = box.locator("details").filter(has=ui.page.locator("summary", has_text="研究规格（冻结前必须填写）"))
        spec.locator("summary").click()
        first = spec.locator("input").first
        first.fill("AR(1) φ=0.5，p=4")
        chk = box.locator("details").filter(has=ui.page.locator("summary", has_text="人工核对"))
        chk.locator("summary").click()
        chk.locator("input[type=checkbox]").first.check()
        fld(box, "主张—证据表（标注原文事实 / 作者报告 / 推导分析 / 研究建议 / 待验证）").fill("主张 1：……【待验证】")
        box.get_by_role("button", name="保存", exact=True).click()
        expect(box.locator("#nbEditMsg")).to_contain_text("已保存", timeout=10000)
        item = box.locator(".nblist .nbitem").filter(has_text="G4").first
        tag = item.inner_text()
        ui.check("草稿" in tag and "待补" in tag, f"列表里方案的标记：{tag}")
        box.get_by_role("button", name="检查并冻结规格").click()
        ui.page.wait_for_timeout(1000)
        m = msg_text(box.locator("#nbEditMsg"))
        issues = box.locator(".nbissues li").count()
        mm = re.search(r"还有 (\d+) 项", m)
        ui.check(mm is not None and int(mm.group(1)) == issues, f"冻结提示“{m}”，下方“规格检查”列了 {issues} 项")
        return f"{tag.replace(chr(10), ' ')}｜{m}"
    rec.step(["F0964", "F0965", "F0966", "F0967", "F0969"], PN, "填一项研究规格、勾一项人工核对、写主张—证据表，保存；点“检查并冻结规格”", "保存后列表里标“草稿 · 待补 N”；信息不全时不冻结，提示的项数和“规格检查”列出的一致", plan_save_freeze)

    def plan_version():
        # 内容没改时软件不加新版本（会写明），所以先改一处内容
        fld(box, "主张—证据表（标注原文事实 / 作者报告 / 推导分析 / 研究建议 / 待验证）").fill("主张 1：……【待验证】；主张 2：补充校准划分")
        fld(box, "本次修改原因").fill("补充了校准划分（G4）")
        box.get_by_role("button", name="保存为新版本").click()
        expect(box.locator("#nbEditMsg")).to_contain_text("已保存", timeout=10000)
        h = box.get_by_role("heading", name=re.compile(r"研究方案 · v2"))
        expect(h).to_be_visible(timeout=10000)
        hist = box.locator("details").filter(has=ui.page.locator("summary", has_text="历史版本"))
        hist.locator("> summary").click()
        txt = hist.inner_text()
        ui.check("v1" in txt, f"历史版本里没有 v1：{txt[:150]}")
        hist.locator("details > summary").first.click()
        return txt[:150]
    rec.step(["F0968", "F0972", "F0973"], PN, "填“本次修改原因”，点“保存为新版本”，展开“历史版本”", "标题变成 v2；历史版本（1）里能展开看 v1 的内容", plan_version)

    def runs_audit():
        rng = np.random.default_rng(44)
        rows = []
        for i in range(30):   # IC：时域 500，删失的 run_length = 500
            rl = int(min(500, rng.geometric(1 / 300)))
            rows.append({"method": "EWMA", "scenario": "基线", "state": "IC", "run_length": rl, "event": rl < 500, "horizon": 500})
        for i in range(20):   # OC：τ = 50
            rl = int(min(300, 30 + rng.geometric(1 / 40)))
            rows.append({"method": "EWMA", "scenario": "偏移1σ", "state": "OC", "tau": 50, "run_length": rl, "event": rl < 300, "horizon": 300})
        data = {"schema": "spc-runs/1", "codeVersion": "g4-test", "environment": "CI", "runs": rows}
        p = OUT / "inputs" / "g4-runs.json"
        p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        bad = OUT / "inputs" / "g4-runs-bad.json"
        bad.write_text("{not json", encoding="utf-8")
        with ui.page.expect_file_chooser() as fc:
            box.get_by_role("button", name="导入逐次运行记录").click()
        fc.value.set_files(str(bad))
        ui.page.wait_for_timeout(1000)
        m_bad = msg_text(box.locator("#nbEditMsg"))
        ui.check("不是 JSON" in m_bad, f"选了坏 JSON 文件时的提示：{m_bad}")
        with ui.page.expect_file_chooser() as fc:
            box.get_by_role("button", name="导入逐次运行记录").click()
        fc.value.set_files(str(p))
        det = box.locator("details").filter(has=ui.page.locator("summary", has_text="逐次运行记录审计")).first
        expect(det).to_be_visible(timeout=10000)
        tbl = det.locator("table")
        cells = tbl.evaluate("t => [...t.rows].map(r => [...r.cells].map(c => c.textContent.trim()))")
        head = cells[0]
        col = {h: i for i, h in enumerate(head)}
        out = []
        for scen, state in (("基线", "IC"), ("偏移1σ", "OC")):
            g = [r for r in rows if r["scenario"] == scen]
            rl = np.array([r["run_length"] for r in g], float)
            mean, mcse = rl.mean(), rl.std(ddof=1) / np.sqrt(len(rl))
            cens = np.mean([not r["event"] for r in g])
            row = [c for c in cells[1:] if c[col["场景"]] == scen]
            if not row:
                ui.check(False, f"审计表里没有场景 {scen}：{cells}")
                continue
            r = row[0]
            got_m = float(r[col["受限均值"]])
            got_se = float(r[col["MCSE"]])
            got_c = float(r[col["删失率"]])
            ui.check(abs(got_m - mean) <= 0.0006 * max(1, abs(mean)) + 0.001, f"{scen} 受限均值 {got_m}，numpy 算得 {mean:.4f}")
            ui.check(abs(got_se - mcse) <= 0.001 * max(1, mcse) + 0.001, f"{scen} MCSE {got_se}，numpy 算得 {mcse:.4f}")
            ui.check(abs(got_c - cens) < 0.0006, f"{scen} 删失率 {got_c}，numpy 算得 {cens:.4f}")
            if state == "OC":
                surv = rl[rl >= 50]
                ced = (surv - 50 + 1).mean()
                got_ced = float(r[col["受限 CED"]])
                ui.check(abs(got_ced - ced) <= 0.0006 * ced + 0.001, f"{scen} 受限 CED {got_ced}，numpy 算得 {ced:.4f}")
                pfa = np.mean([(r2["event"] and r2["run_length"] < 50) for r2 in g])
                ui.check(abs(float(r[col["报警前误报"]]) - pfa) < 0.0006, f"{scen} 报警前误报 {r[col['报警前误报']]}，numpy 算得 {pfa:.4f}")
            out.append(f"{scen}: 均值 {got_m} / numpy {mean:.3f}")
        return "；".join(out)
    rec.step(["F0970", "F0971"], PN, "“导入逐次运行记录”先选一个坏 JSON，再选一份 spc-runs/1 记录（IC 30 条、OC 20 条，τ=50）", "坏文件提示“文件不是 JSON”；审计表的受限均值、MCSE、删失率、受限 CED、报警前误报和 numpy 按定义算的一致", runs_audit)

    def papers():
        b = sub(ui, "文献卡片")
        b.get_by_role("button", name="添加文献").click()
        fld(b, "论文标题").fill("G4 manual paper: Shewhart charts revisited")
        fld(b, "作者").fill("Smith, J; Doe, A")
        fld(b, "年份").fill("2019")
        fld(b, "阅读状态").select_option(label="阅读中")
        fld(b, "期刊 / 会议").fill("Technometrics")
        fld(b, "链接").fill("https://example.org/g4")
        fld(b, "研究方向标签").fill("shewhart, g4tag")
        b.get_by_role("button", name="保存", exact=True).click()
        expect(b.locator("#nbEditMsg")).to_contain_text("已保存", timeout=10000)
        item = b.locator(".nblist .nbitem").filter(has_text="G4 manual paper").first
        sub_txt = item.inner_text()
        ui.check("Smith, J 等" in sub_txt and "2019" in sub_txt and "阅读中" in sub_txt, f"列表里这一条：{sub_txt}")
        q = b.get_by_placeholder("搜索标题、作者、标签……")
        q.fill("g4tag")
        ui.check(b.locator(".nblist .nbitem").count() == 1, f"按标签搜索 g4tag 列出 {b.locator('.nblist .nbitem').count()} 条")
        q.fill("没有这个词zzz")
        ui.check("没有匹配的条目" in b.locator(".nblist").inner_text(), "搜不到时没有提示“没有匹配的条目”")
        q.fill("")
        return sub_txt.replace("\n", " ")
    rec.step(["F0974", "F0975", "F0976", "F0977", "F0978", "F0979", "F0980"], PN, "“文献卡片”添加一篇：标题、两位作者、年份、阅读中、期刊、链接、标签，保存；按标签搜索；搜不存在的词", "列表显示“Smith, J 等 · 2019 · Technometrics”和“阅读中”；搜索只列出匹配项；搜不到写“没有匹配的条目”", papers)

    def import_bib():
        b = box
        bib = OUT / "inputs" / "g4-nb.bib"
        bib.write_text("@article{g4nb1, title={G4 notebook import A}, author={Li, Q}, year={2020}, journal={JQT}}\n"
                       "@article{g4nb2, title={G4 notebook import B}, author={Wu, X}, year={2021}, journal={IISE}}\n", encoding="utf-8")
        with ui.page.expect_file_chooser() as fc:
            b.get_by_role("button", name="导入文献文件").click()
        fc.value.set_files(str(bib))
        expect(b.locator(".msg").filter(has_text="找到")).to_be_visible(timeout=10000)
        m = b.locator(".msg").filter(has_text="找到").first.inner_text()
        ui.check("找到 2" in m and "新增 2" in m, f"导入 2 条 BibTeX：{m}")
        p = download(ui, lambda: b.get_by_role("button", name="导出 BibTeX").click(), "笔记本bib")
        txt = p.read_text(encoding="utf-8")
        ui.check("G4 notebook import A" in txt and "G4 manual paper" in txt, f"导出的 BibTeX 里缺条目：{txt[:300]}")
        return f"{m}｜{p.name}"
    rec.step(["F0960"], PN, "点“导入文献文件”选一个含 2 条的 .bib；再点“导出 BibTeX”", "提示“找到 2：新增 2，更新 0”；导出的 .bib 里有导入的和手动添加的文献", import_bib)

    def zotero_local():
        b = box
        z = b.locator("details").filter(has=ui.page.locator("summary", has_text="从本机 Zotero 读取"))
        z.locator("summary").click()
        z.get_by_role("button", name="读取文献集").click()
        expect(z.locator(".msg")).not_to_have_text(re.compile(r"^\s*$|正在连接"), timeout=20000)
        m = msg_text(z.locator(".msg"))
        ui.check(bool(re.search(r"[\u4e00-\u9fff]", m)) and not re.search(r"Errno|errno|Connection refused|URLError|Traceback", m), f"没开 Zotero 时的提示：{m}")
        return m
    rec.step(["F0990", "F0991"], PN, "展开“从本机 Zotero 读取”，点“读取文献集”（云端机器上没有 Zotero）", "中文说明连不上本机 Zotero、要先打开 Zotero 并允许通信，不露英文 errno", zotero_local,
             expect_err=r"/api/notebook/zotero|status of [45]\d\d")

    def note_and_log():
        b = sub(ui, "论文笔记")
        b.get_by_role("button", name="新建论文笔记").click()
        fld(b, "笔记标题").fill("G4 笔记：第 3 节 数值模拟")
        b.locator("details textarea").first.fill("研究问题：小偏移检测。")
        fld(b, "关联实验与证据").fill("实验记录“G4 EWMA 小偏移”")
        b.get_by_role("button", name="保存", exact=True).click()
        expect(b.locator("#nbEditMsg")).to_contain_text("已保存", timeout=10000)
        b = sub(ui, "实验记录")
        b.get_by_role("button", name="新建实验记录").click()
        fld(b, "实验名称").fill("G4 EWMA 小偏移")
        fld(b, "日期").fill("2026-12-20")
        fld(b, "状态").select_option(label="进行中")
        fld(b, "随机种子").fill("20261224")
        fld(b, "代码版本").fill("abc1234")
        fld(b, "标签").fill("ewma")
        opts = fld(b, "关联研究方案").locator("option").all_inner_texts()
        ui.check(any("G4" in o for o in opts), f"“关联研究方案”下拉框里没有刚建的方案：{opts}")
        fld(b, "关联研究方案").select_option(index=1)
        b.get_by_role("button", name="保存", exact=True).click()
        expect(b.locator("#nbEditMsg")).to_contain_text("已保存", timeout=10000)
        item = b.locator(".nblist .nbitem").filter(has_text="G4 EWMA 小偏移").first.inner_text()
        ui.check("2026-12-20" in item and "进行中" in item, f"实验记录列表这一条：{item}")
        p = download(ui, lambda: b.get_by_role("button", name="导出 Markdown").click(), "实验记录md")
        md = p.read_text(encoding="utf-8")
        ui.check("G4 EWMA 小偏移" in md and "20261224" in md, f"导出的 Markdown：{md[:200]}")
        return f"{item.replace(chr(10), ' ')}｜{p.name}"
    rec.step(["F0981", "F0982", "F0983", "F0984", "F0985", "F0986", "F0987", "F0988", "F0989"], PN, "新建论文笔记（标题、一个小节、关联实验）；新建实验记录（名称、日期、状态、种子、代码版本、标签、关联方案），导出 Markdown", "两条都保存；实验记录列表显示日期和状态；关联方案下拉里有刚建的方案；导出的 Markdown 有名称和种子", note_and_log)

    def delete_entry():
        b = box
        with_confirm(ui, False, lambda: b.get_by_role("button", name="删除", exact=True).click())
        ui.page.wait_for_timeout(500)
        ui.check(b.locator(".nblist .nbitem").filter(has_text="G4 EWMA 小偏移").count() == 1, "删除时点“取消”，这一条还是没了")
        b.get_by_role("button", name="删除", exact=True).click()
        expect(b.locator(".nblist .nbitem").filter(has_text="G4 EWMA 小偏移")).to_have_count(0, timeout=10000)
        return "取消不删，确定后删掉"
    rec.step(["F0998"], PN, "实验记录点“删除”：先取消，再确定", "取消不删；确定后从列表消失", delete_entry)

    def tasks():
        b = sub(ui, "待办")
        fld(b, "内容").fill("")
        b.get_by_role("button", name="添加", exact=True).click()
        ui.page.wait_for_timeout(800)
        m_empty = msg_text(b.locator(".msg").first)
        fld(b, "内容").fill("G4 待办：补充 φ=0.5 的 AR(1) 场景")
        fld(b, "研究阶段").select_option(index=1)
        fld(b, "优先级").select_option(label="优先")
        fld(b, "截止日期（可不填）").fill("2026-01-01")
        b.get_by_role("button", name="添加", exact=True).click()
        row = b.locator(".nbtask").filter(has_text="G4 待办")
        expect(row).to_have_count(1, timeout=10000)
        ui.check("优先" in row.inner_text() and "2026-01-01" in row.inner_text(), f"待办这一行：{row.inner_text()}")
        fld(b, "内容").fill("G4 回车添加的待办")
        fld(b, "内容").press("Enter")
        expect(b.locator(".nbtask").filter(has_text="G4 回车添加的待办")).to_have_count(1, timeout=10000)
        b.locator(".nbtask").filter(has_text="G4 回车添加的待办").locator("input[type=checkbox]").check()
        ui.page.wait_for_timeout(800)
        ui.check("done" in (b.locator(".nbtask").filter(has_text="G4 回车添加的待办").get_attribute("class") or ""), "勾选完成后这一行没有标成已完成")
        b.get_by_role("button", name="清除已完成").click()
        expect(b.locator(".nbtask").filter(has_text="G4 回车添加的待办")).to_have_count(0, timeout=10000)
        b.locator(".nbtask").filter(has_text="G4 待办").get_by_role("button", name="删除").click()
        expect(b.locator(".nbtask").filter(has_text="G4 待办")).to_have_count(0, timeout=10000)
        n0 = b.locator(".nbtask").count()
        b.get_by_role("button", name="加入手稿修改清单 R0–R8").click()
        ui.page.wait_for_timeout(1000)
        n1 = b.locator(".nbtask").count()
        m = msg_text(b.locator("#nbTaskMsg"))
        mm = re.search(r"新增 (\d+)", m)
        ui.check(mm is not None and int(mm.group(1)) == n1 - n0, f"提示“{m}”，待办从 {n0} 条变成 {n1} 条")
        b.get_by_role("button", name="加入手稿修改清单 R0–R8").click()
        ui.page.wait_for_timeout(1000)
        n2 = b.locator(".nbtask").count()
        ui.check(n2 == n1, f"再点一次“加入手稿修改清单”，待办从 {n1} 条变成 {n2} 条（重复加入）")
        return f"空内容：{m_empty}｜清单新增 {n1 - n0}；再点一次后 {n2}"
    # 空内容点“添加”时后端按输入校验回 400（带中文说明“请填写「待办内容」”），属于预期，不算浏览器报错
    rec.step(["F0992", "F0993", "F0994", "F0995", "F0996", "F0997", "F0999"], PN, "待办：空内容点“添加”；填内容/阶段/优先/过期日期添加；回车添加一条并勾完成、清除已完成、删除；点两次“加入手稿修改清单 R0–R8”", "空内容给提示；新待办显示优先和日期；完成的能清除；清单加入 N 条，再点不重复加入", tasks,
             expect_err=r"/api/notebook/save|status of 4\d\d")

    def rules_view():
        b = sub(ui, "规范要点")
        ui.check(b.locator(".nbrule").count() >= 3, f"规范要点只有 {b.locator('.nbrule').count()} 张卡片")
        b.get_by_role("button", name="加入待办").click()
        expect(b.locator(".nbtabs button.on")).to_contain_text("待办", timeout=10000)
        return "跳到待办"
    rec.step(["F1000"], PN, "“规范要点”里点手稿分轮清单下的“加入待办”", "跳到待办页（清单已加入的不重复）", rules_view)

    def backup():
        b = sub(ui, "备份与导出")
        p = download(ui, lambda: b.get_by_role("button", name="导出完整备份（JSON）").click(), "笔记本备份")
        data = json.loads(p.read_text(encoding="utf-8"))
        n = len(data.get("entries", []))
        ui.check(n >= 5, f"备份里只有 {n} 条")
        notice = ui.page.locator("#saveNotice")
        ui.check(notice.count() == 1 and "已交给浏览器下载" in notice.inner_text(), "导出备份后右下角没有保存结果的提示")
        api(ui, "/api/notebook/save", {"entry": {"kind": "task", "text": "G4 恢复前多出来的待办", "stage": "", "priority": "普通"}})
        fld(b, "恢复方式").select_option("replace")
        with ui.page.expect_file_chooser() as fc:
            b.get_by_role("button", name="从备份恢复").click()
        fc.value.set_files(str(p))
        ui.page.wait_for_timeout(1500)
        dl = [d for d in ui.dialogs if "已恢复" in d]
        ui.check(bool(dl), f"恢复后没有“已恢复 N 条”的提示：{ui.dialogs[-3:]}")
        lst = api(ui, "/api/notebook/list", {})["json"]["entries"]
        ui.check(not any("G4 恢复前多出来的待办" in (e.get("text") or "") for e in lst), "“整个替换”后备份之后新加的待办还在")
        bad = OUT / "inputs" / "g4-not-backup.json"
        bad.write_text('{"hello": 1}', encoding="utf-8")
        fld(b, "恢复方式").select_option("merge")
        with ui.page.expect_file_chooser() as fc:
            b.get_by_role("button", name="从备份恢复").click()
        fc.value.set_files(str(bad))
        ui.page.wait_for_timeout(1200)
        # 这一分页里有好几个提示框，第一个不是“从备份恢复”的；读按钮后面紧跟的那个提示框
        m = msg_text(b.get_by_role("button", name="从备份恢复").locator("xpath=../following-sibling::div[contains(concat(' ', @class, ' '), ' msg ')][1]"))
        ui.check(bool(re.search(r"[\u4e00-\u9fff]", m)), f"选了不是备份的 JSON：{m!r}")
        return f"备份 {n} 条；{dl[-1] if dl else ''}；坏文件：{m[:60]}"
    rec.step(["F1001", "F1002", "H300"], PN, "“备份与导出”导出完整备份；另加一条待办后用“整个替换”从这份备份恢复；再用“合并”选一个不是备份的 JSON", "下载 JSON 并在右下角提示保存结果；整个替换后回到备份时的内容；坏文件给中文提示", backup,
             expect_err=r"/api/notebook/import|status of 4\d\d")

    def md_obsidian():
        b = box
        p = download(ui, lambda: b.get_by_role("button", name="全部导出为 Markdown（压缩包）").click(), "笔记本md-zip")
        with zipfile.ZipFile(p) as z:
            mds = [n for n in z.namelist() if n.endswith(".md")]
        ui.check(len(mds) >= 3, f"Markdown 压缩包里只有 {len(mds)} 个 .md")
        vault = Path(console.home).parent / "g4-nb-vault"
        vault.mkdir(exist_ok=True)
        (vault / "SPC研究笔记本").mkdir(exist_ok=True)
        mine = vault / "SPC研究笔记本" / "我自己的笔记.md"
        mine.write_text("我自己写的，不能被覆盖", encoding="utf-8")
        fld(b, "Obsidian 知识库文件夹（完整路径）").fill(str(vault))
        fld(b, "子文件夹").fill("SPC研究笔记本")
        b.get_by_role("button", name="写入 Obsidian 知识库").click()
        okre = re.compile("已写入|写入失败|不能写|不存在|没有权限")   # 左边“备份与恢复”的旧报错（“这不是…备份文件”）不算
        expect(b.locator(".msg").filter(has_text=okre)).to_be_visible(timeout=15000)
        m = b.locator(".msg").filter(has_text=okre).first.inner_text()
        files = list((vault / "SPC研究笔记本").rglob("*.md"))
        mm = re.search(r"已写入 (\d+) 个文件", m)
        ui.check(mm is not None and len(files) >= int(mm.group(1)), f"提示“{m}”，文件夹里有 {len(files)} 个 .md")
        ui.check(mine.read_text(encoding="utf-8") == "我自己写的，不能被覆盖", "写入 Obsidian 时把用户自己的笔记改了")
        return f"{len(mds)} 个 md；{m}"
    rec.step(["F1003", "F1004"], PN, "“全部导出为 Markdown（压缩包）”；填真实的 Obsidian 文件夹和子文件夹，点“写入 Obsidian 知识库”", "zip 里每条一个 .md；写入后文件夹里有这些文件，用户自己的笔记不被改", md_obsidian)

    def project_card():
        name = box.get_by_role("textbox", name="项目名称")
        name.fill("G4 测试项目")
        name.press("Tab")
        expect(box.locator(".nbproject .msg")).to_contain_text("已保存项目进度", timeout=10000)
        sl = box.get_by_role("slider").first
        sl.fill("40")
        sl.dispatch_event("change")
        ui.page.wait_for_timeout(800)
        ui.page.reload()
        go(ui, "研究笔记本")
        expect(box.locator(".nbtabs")).to_be_visible(timeout=15000)
        v = box.get_by_role("textbox", name="项目名称").input_value()
        s = box.get_by_role("slider").first.input_value()
        ui.check(v == "G4 测试项目" and s == "40", f"刷新后项目名“{v}”、第一阶段进度 {s}")
        return f"{v}，{s}%"
    rec.step(["F0960"], PN, "改项目名称、拖第一个阶段进度到 40%，刷新页面", "提示“已保存项目进度”；刷新后还在", project_card)


def test_profile(ui, rec, fakeai):
    """我的偏好：常用参数（预填偏移扫描页）、写作偏好（附在发给 AI 的内容里）、密码锁；“更多”里的场景、改过的解读、页面顺序记录、导出导入清空"""
    t = go(ui, "我的偏好")
    box = ui.page.locator("#tab-profile")
    expect(box.locator("#pfSec-params")).to_be_visible(timeout=15000)

    def form():
        """常用参数表单里现在的值（存过的值就显示在表单里）"""
        return ui.page.evaluate("() => ['pfUni','pfMulti','pfTol','pfGStart','pfGStop','pfGStep','pfReps','pfSeedMode','pfSeed'].map(i => (document.getElementById(i) || {}).value)")

    def open_more():
        if not box.locator("#pfMore").evaluate("d => d.open"):
            box.locator("#pfMore > summary").click()
        expect(box.locator("#pfSec-scenarios")).to_be_visible(timeout=10000)

    def first_screen():
        expect(box.locator("#lockHost #accountBox")).to_be_visible(timeout=15000)
        ys = [box.locator(sel).bounding_box()["y"] for sel in ("#pfSec-params", "#pfSec-style", "#accountBox", "#pfMore")]
        ui.check(ys == sorted(ys), f"从上到下的顺序不对（常用参数、写作偏好、密码锁、更多）：{ys}")
        ui.check(not box.locator("#pfMore").evaluate("d => d.open"), "“更多”一打开页面就是展开的")
        ui.check(not box.locator("#pfSec-scenarios").is_visible(), "“更多”收着时还看得见“场景”")
        ui.check("你最常从" not in box.inner_text(), "页面上还有“你最常从…去…”那句话")
        open_more()
        ui.check(not box.locator("#pfRecording").is_checked(), "“自动记录我常用的页面顺序”默认应该是关着的")
        box.locator("#pfMore > summary").click()
        return "顺序对，“更多”默认收着，自动记录默认关着"
    rec.step(["F1005", "F1032"], PP, "打开“我的偏好”，看第一屏；展开“更多”看自动记录开关", "依次是常用参数、写作偏好、密码锁；其余收在“更多”里；自动记录默认关", first_screen)

    def params():
        sec = box.locator("#pfSec-params")
        sec.get_by_role("button", name="保存常用参数").click()
        m0 = msg_text(box.locator("#pfMsg"))
        sec.get_by_label("目标 ARL₀（单变量）").fill("300")
        sec.get_by_label("目标 ARL₀（多元）").fill("250")
        sec.get_by_label("ARL₀ 相对容差（%）").fill("3")
        sec.get_by_label("δ 起点").fill("0")
        sec.get_by_label("δ 终点").fill("2")
        sec.get_by_label("δ 步长").fill("0.5")
        sec.get_by_label("重复次数").fill("1500")
        sec.get_by_label("随机种子", exact=True).select_option("fixed")
        sec.get_by_label("固定的种子").fill("12345")
        sec.get_by_role("button", name="保存常用参数").click()
        expect(box.locator("#pfMsg")).to_contain_text("已保存常用参数", timeout=10000)
        want = ["300", "250", "3", "0", "2", "0.5", "1500", "fixed", "12345"]
        ui.check(form() == want, f"保存后表单里的值是 {form()}，应为 {want}")
        # 清空一格再保存：只删掉这一项
        sec.get_by_label("ARL₀ 相对容差（%）").fill("")
        with ui.page.expect_response("**/api/profile/delete_item", timeout=10000):
            sec.get_by_role("button", name="保存常用参数").click()
        expect(box.locator("#pfMsg")).to_contain_text("已保存常用参数", timeout=10000)
        saved = ui.page.evaluate("async () => (await post('/api/profile/get', {})).profile.params.map(p => p.key).sort()")
        ui.check(saved == ["replications", "seed_habit", "shift_grid", "target_arl0_multi", "target_arl0_uni"], f"清空容差再保存后存着的是 {saved}")
        return f"空保存：{m0}｜{form()}"
    rec.step(["F1005", "F1006", "F1007", "F1008", "F1009", "F1010", "F1011", "F1012", "F1013", "F1014"], PP, "什么都不填点“保存常用参数”；再填全部常用参数（ARL₀ 300/250、容差 3%、δ 0→2 步长 0.5、重复 1500、固定种子 12345）保存；清空容差再保存", "空保存提示“没有填任何参数”；保存后表单里就是这些值；清空的那一项删掉，其他不变", params)

    def prefill():
        arl_subpage(ui, "ARL₀ 校准与偏移扫描", "Calibration & shift sweep")
        vals = ui.page.evaluate("() => ['swTarget','swStart','swStop','swStep'].map(i => (document.getElementById(i) || {}).value)")
        ui.check(vals == ["300", "0", "2", "0.5"], f"偏移扫描页预填的值（目标 ARL₀、δ 起点、终点、步长）是 {vals}，应为 300 / 0 / 2 / 0.5")
        go(ui, "我的偏好")
        return f"{vals}"
    rec.step(["F1005", "F1008", "F1009", "F1010"], PP, "保存常用参数后打开“校准与偏移扫描”", "还没改过的目标 ARL₀ 和偏移网格预填成存下的值", prefill)

    def scenarios():
        open_more()
        sec = box.locator("#pfSec-scenarios")
        sec.get_by_label("名称", exact=True).fill("G4 场景：AR(1) φ=0.5")
        sec.get_by_label("说明", exact=True).fill("均值偏移 1σ，从第 101 点开始")
        sec.get_by_label(re.compile("附带“单条路径与 ARL”页当前的过程和故障设置")).check()
        sec.get_by_role("button", name="加入场景").click()
        expect(box.locator("#pfMsg")).to_contain_text("已保存场景", timeout=10000)
        row = sec.locator(".pfrow").filter(has_text="G4 场景")
        ui.check(row.count() == 1, "场景没有列出来")
        row.get_by_role("button", name="编辑").click()
        sec.get_by_label("说明", exact=True).fill("改过的说明 G4")
        sec.get_by_role("button", name="保存修改").click()
        expect(box.locator("#pfMsg")).to_contain_text("已保存场景", timeout=10000)
        # 提示条里上一步“加入场景”的“已保存场景”还在，上面的等待会马上通过；再等列表重画出新的说明（最多 10 秒）再判断
        try:
            expect(sec.locator(".pfrow").filter(has_text="改过的说明 G4")).to_have_count(1, timeout=10000)
        except AssertionError:
            pass
        ui.check("改过的说明 G4" in sec.inner_text(), "编辑场景保存后没有更新")
        row = sec.locator(".pfrow").filter(has_text="G4 场景")
        row.get_by_role("button", name="编辑").click()
        sec.get_by_role("button", name="取消修改").click()
        ui.check(sec.get_by_label("名称", exact=True).input_value() == "", "点“取消修改”后表单没清空")
        txt = row.inner_text()
        return txt[:150]
    rec.step(["F1015", "F1016", "F1017", "F1018"], PP, "加入场景（名称、说明、附带模拟页设置）；编辑后保存修改；再编辑后取消修改", "场景列出（含附带的设置）；修改生效；取消修改清空表单", scenarios)

    rec.untested(["F1019"], PP, "“自定义统计量”的备注框", "要先在“方法设计”页保存一个自定义统计量（另一组的页面）；本组没有造这样的数据，只看了没有时的提示")

    def style_to_ai():
        sec = box.locator("#pfSec-style")
        sec.get_by_label("写作风格说明").fill("解读先写一句结论，再列依据（G4）。")
        sec.get_by_role("button", name="加入风格说明").click()
        expect(box.locator("#pfMsg")).to_contain_text("已保存", timeout=10000)
        # 提示条里前面的“已保存场景”也含“已保存”，上面的等待会马上通过；保存后整块会重画（输入框换成新的空框），
        # 要等风格说明出现在列表里再填术语，不然填进去的框随后被换掉，点“加入术语替换”时两个框是空的
        expect(sec.locator(".pfrow").filter(has_text="先写一句结论")).to_have_count(1, timeout=10000)
        sec = box.locator("#pfSec-style")
        sec.get_by_label("术语：原来的说法").fill("失控信号")
        sec.get_by_label("我想用的说法").fill("报警G4")
        sec.get_by_role("button", name="加入术语替换").click()
        expect(sec.locator(".pfrow").filter(has_text="失控信号 → 报警G4")).to_have_count(1, timeout=10000)
        configure(ui, fakeai)
        n0 = len(fakeai.chats())
        ask(ui, "风格测试 [[say: 好]]")
        bodies = [json.dumps(c["body"], ensure_ascii=False) for c in fakeai.chats()[n0:]]
        ui.check(any("报警G4" in b and "失控信号" in b for b in bodies), "“我的偏好”里的术语替换没有附在发给 AI 的内容里")
        ui.check(any("先写一句结论" in b for b in bodies), "“我的偏好”里的写作风格没有附在发给 AI 的内容里")
        go(ui, "我的偏好")
        return f"发给模拟 AI 的 {len(bodies)} 次请求里{'有' if any('报警G4' in b for b in bodies) else '没有'}术语偏好"
    rec.step(["F1020", "F1021", "F1022", "F1023"], PP, "加入写作风格说明和术语替换（失控信号 → 报警G4），再在 AI 助手页提一个问题", "两条都列出；发给（模拟）AI 的内容里带上了这些偏好", style_to_ai)

    def edits():
        open_more()
        sec = box.locator("#pfSec-edits")
        sec.get_by_label("原解读").fill("过程失控：共有 3 处超出控制限。")
        sec.get_by_label("改后的解读").fill("过程有 3 处报警，需查原因。")
        sec.get_by_label("用在哪里（可不填）").fill("质量控制图")
        sec.get_by_role("button", name="加入", exact=True).click()
        expect(sec.locator(".pfrow").filter(has_text="[质量控制图]")).to_have_count(1, timeout=10000)
        sec.locator(".pfrow").filter(has_text="[质量控制图]").get_by_role("button", name="删除").click()
        expect(sec.locator(".pfrow").filter(has_text="[质量控制图]")).to_have_count(0, timeout=10000)
        return "加入、删除都对"
    rec.step(["F1024", "F1025", "F1026", "F1027", "F1028"], PP, "“更多 › 改过的解读”填原解读、改后的解读、用在哪里，点“加入”；再删除", "列出“[质量控制图] 原 → 改”；删除后消失", edits)

    def sequences():
        open_more()
        box.get_by_label(re.compile("自动记录我常用的页面顺序")).check()
        expect(box.locator("#pfMsg")).to_contain_text("已打开自动记录", timeout=10000)
        for pg in ("数据", "质量控制图", "数据", "质量控制图", "数据", "质量控制图", "数据", "质量控制图", "数据", "质量控制图", "首页"):
            go(ui, pg)
        ui.page.wait_for_timeout(1500)
        go(ui, "我的偏好")
        open_more()
        det = box.locator("#pfSeqAll")
        expect(det).to_be_visible(timeout=10000)
        if not det.evaluate("d => d.open"):
            det.locator("summary").click()
        txt = " | ".join(det.locator(".pfrow").all_inner_texts())
        ui.check("质量控制图" in txt and "次" in txt, f"记下的页面顺序里没有数据页和质量控制图页：{txt[:200]}")
        n0 = det.locator(".pfrow").count()
        det.locator(".pfrow").first.get_by_role("button", name="删除").click()
        ui.page.wait_for_timeout(1000)
        det = box.locator("#pfSeqAll")
        if not det.evaluate("d => d.open"):
            det.locator("summary").click()
        n1 = det.locator(".pfrow").count()
        ui.check(n1 == n0 - 1, f"删除一条操作顺序后从 {n0} 条变成 {n1} 条")
        return txt[:150]
    rec.step(["F1029"], PP, "打开自动记录，在数据页和质量控制图页之间来回切 10 次，回到我的偏好的“更多 › 页面顺序记录”，展开“已记下的 N 条”删一条", "列出从哪页去哪页及次数；删除后少一条", sequences)

    def recording():
        open_more()
        cb = box.get_by_label(re.compile("自动记录我常用的页面顺序"))
        cb.uncheck()
        expect(box.locator("#pfMsg")).to_contain_text("已关闭自动记录", timeout=10000)
        ui.check(box.locator("#pfSeqAll .pfrow").count() > 0, "关掉自动记录后，以前记下的次数没了")
        box.get_by_label(re.compile("自动记录我常用的页面顺序")).check()
        expect(box.locator("#pfMsg")).to_contain_text("已打开自动记录", timeout=10000)
        ui.page.reload()
        go(ui, "我的偏好")
        expect(box.locator("#pfMore")).to_be_visible(timeout=15000)
        open_more()
        ui.check(box.locator("#pfRecording").is_checked(), "打开自动记录后刷新页面，又变回关着的了")
        return "关闭 / 打开都有提示；关掉不丢以前的次数；刷新后还是开着的"
    rec.step(["F1032"], PP, "取消勾选“自动记录我常用的页面顺序”，再勾上，刷新页面", "提示已关闭 / 已打开；以前的次数还在；刷新后保持打开", recording)

    def tools():
        open_more()
        sec = box.locator("#pfSec-tools")
        with ui.page.expect_download(timeout=20000) as d:
            sec.get_by_role("button", name="导出偏好（JSON）").click()
        p = DOWNLOADS / f"{ui.name}--偏好--{d.value.suggested_filename}"
        d.value.save_as(str(p))
        exported = json.loads(p.read_text(encoding="utf-8"))
        ui.check("已导出偏好" in msg_text(box.locator("#pfMsg")), f"导出后提示：{msg_text(box.locator('#pfMsg'))}")
        with_confirm(ui, False, lambda: sec.get_by_role("button", name="清空全部偏好").click())
        ui.page.wait_for_timeout(500)
        ui.check(form()[0] == "300", "清空时点了“取消”，偏好还是被清空了")
        sec.get_by_role("button", name="清空全部偏好").click()
        expect(box.locator("#pfMsg")).to_contain_text("已清空我的偏好", timeout=10000)
        ui.check(form()[0] == "" and form()[7] == "", f"清空后常用参数还在：{form()}")
        box.locator("#pfSec-tools select").select_option("merge")
        box.locator("#pfImportFile").set_input_files(str(p))
        expect(box.locator("#pfMsg")).to_contain_text("已导入", timeout=10000)
        ui.check(form()[0] == "300" and form()[7:] == ["fixed", "12345"], f"导入刚导出的文件后常用参数：{form()}")
        bad = OUT / "inputs" / "g4-profile-bad.json"
        bad.write_text("not json at all", encoding="utf-8")
        box.locator("#pfImportFile").set_input_files(str(bad))
        ui.page.wait_for_timeout(1000)
        m = msg_text(box.locator("#pfMsg"))
        ui.check("err" in (box.locator("#pfMsg").get_attribute("class") or "") and re.search(r"[\u4e00-\u9fff]", m), f"导入坏文件：{m}")
        return f"导出 {len(json.dumps(exported))} 字节；坏文件：{m[:60]}"
    rec.step(["F1030", "F1031"], PP, "导出偏好；清空全部偏好（先取消再确定）；用“合并”导入刚导出的文件；再导入一个坏文件", "导出有提示；取消不清空、确定后清空；导入后参数回来；坏文件给中文提示", tools,
             expect_err=r"/api/profile/import|status of 4\d\d")

    def reload_keeps():
        ui.page.reload()
        go(ui, "我的偏好")
        expect(box.locator("#pfSec-params")).to_be_visible(timeout=15000)
        ui.check(form()[0] == "300", f"刷新后常用参数：{form()}")
        return f"{form()}"
    rec.step(["F1005"], PP, "刷新页面再看我的偏好", "保存的内容还在", reload_keeps)


@pytest.mark.parametrize("lang", ["en"], indirect=True)
def test_notebook_profile_english(ui, rec, lang):
    """英文界面：研究笔记本和我的偏好的界面文字、aria-label/title/placeholder 没有中文（用户自己写的内容除外）"""
    def nb():
        go(ui, "研究笔记本")
        box = ui.page.locator("#notebookBox")
        expect(box.locator(".nbtabs")).to_be_visible(timeout=15000)
        found = []
        for b in box.locator(".nbtabs button").all():
            b.click()
            ui.page.wait_for_timeout(400)
            found += [x for x in cjk_leaks(box) if "G4" not in x and re.search(r"[\u4e00-\u9fff]", x.replace("docs/研究规范", ""))][:6]   # docs/研究规范 是仓库里真实的文件夹名
        a = attr_leaks(box)
        ui.check(not found, f"英文界面研究笔记本还有中文：{found[:15]}")
        ui.check(not a, f"英文界面研究笔记本 aria-label/title/placeholder 有中文：{a[:10]}")
        return f"{len(found)} / {len(a)}"
    rec.step(["F0960", "F0992", "F1001"], PN, "英文界面依次打开研究笔记本的 7 个分页", "没有中文残留", nb)

    def pf():
        go(ui, "我的偏好")
        box = ui.page.locator("#tab-profile")
        expect(box.locator("#pfSec-params")).to_be_visible(timeout=15000)
        box.locator("#pfMore > summary").click()
        expect(box.locator("#pfSec-tools")).to_be_visible(timeout=10000)
        found = [x for x in cjk_leaks(box) if "G4" not in x and not re.search(r"\d{4}-\d\d-\d\d", x)]
        a = attr_leaks(box)
        ui.check(not found, f"英文界面我的偏好还有中文：{found[:15]}")
        ui.check(not a, f"英文界面我的偏好 aria-label/title/placeholder 有中文：{a[:10]}")
        return f"{len(found)} / {len(a)}"
    rec.step(["F1005", "F1015", "F1020", "F1030"], PP, "英文界面打开我的偏好", "没有中文残留", pf)
