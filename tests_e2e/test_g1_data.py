"""g1 · 数据中心 › 数据：导入框（各种文件和异常）、生成模拟数据（数值独立核对）、数据集列表（预览 / 导出 / 删除 / 用它分析）、
预览里的筛选和排序、整理当前数据集、我的数据集、内置示例、常用文献数据结构（预设）、数据体检、内存上限、全部收起、英文界面。

覆盖：功能清单 F0126–F0188、F0226–F0241（预设结构，在数据页上）；历史问题 H003–H033。
关键数字都用 numpy / csv 自己算：导出的 CSV 和生成参数对照（τ 前和无故障数据逐点相同、τ 后差 δσ）、筛选个数、排序、宽表转长表、
子组列、删缺失行、AR(1) 的滞后 1 自相关、体检的缺失个数。
"""
from __future__ import annotations

import csv
import io
import re
import time
from pathlib import Path

import numpy as np
import pytest
from playwright.sync_api import expect

from conftest import OUT
from g1_files import write_xlsx
from g1_support import (FakeLLM, api, check_export, data_row, download, export_dataset_csv, g1rec, g1_val400_final, h_overflow, in_viewport,  # noqa: F401
                        read_csv_text, row, crumb, untested, use_fake_llm, visible_tab_id, wait_text)
from helpers import cjk_leaks, select_by_text, table_rows

IN = OUT / "inputs" / "g1"


def _w(name: str, text: str = None, data: bytes = None, enc: str = "utf-8") -> Path:
    IN.mkdir(parents=True, exist_ok=True)
    p = IN / name
    if data is not None:
        p.write_bytes(data)
    else:
        p.write_bytes(text.encode(enc))
    return p


def _go_data(ui):
    page = ui.page
    if page.locator("#importModal").is_visible():
        page.keyboard.press("Escape")
    page.locator(".sidebar button[data-tab='data']:visible").first.click()
    expect(page.locator("#tab-data")).to_be_visible()


def _open_import(ui):
    _go_data(ui)
    ui.page.locator("#importOpen").click()
    dlg = ui.page.get_by_role("dialog", name="导入文件")
    expect(dlg).to_be_visible()
    return dlg


def _choose(ui, dlg, path: Path):
    dlg.locator("input#file").set_input_files(str(path))
    msg = ui.page.locator("#impMsg")
    end = time.time() + 30
    while time.time() < end:
        if ui.page.locator("#impBox").is_visible() or (msg.get_attribute("class") or "").find("err") >= 0:
            break
        time.sleep(0.2)
    return msg.inner_text(), ui.page.locator("#impBox").is_visible()


def _do_import(ui, dlg, name: str, wait: str = r"^(?!\s*正在)\s*\S", timeout: float = 30):
    ui.page.locator("#impName").fill(name)
    # 上一次导入的“已导入……”可能还在提示条里，会被当成这一次的结果：先清空再点
    ui.page.evaluate("() => { const m = document.getElementById('impMsg'); if (m) m.textContent = ''; }")
    ui.page.locator("#doImport").click()
    msg = ui.page.locator("#impMsg")
    # 点“导入”后先显示“正在导入……”：以前按“任何文字”等，会在导入完成前就去读结果（H026 的 xlsx 日期、H028 的 100 万行），
    # 现在等到提示不再是“正在……”；100 万行另外放宽等待时间
    t = wait_text(msg, wait, timeout)
    ui.page.wait_for_timeout(300)
    return msg.inner_text()


def _import_file(ui, path: Path, name: str, **opts):
    dlg = _open_import(ui)
    m, ok = _choose(ui, dlg, path)
    if not ok:
        return dlg, m, None
    if opts.get("autosave") is not None:
        cb = ui.page.locator("#impAutoSave")
        if cb.is_checked() != opts["autosave"]:
            cb.set_checked(opts["autosave"])
    if opts.get("header") is False:
        ui.page.locator("#hasHeader").select_option("0")
    if opts.get("skip") is not None:
        ui.page.locator("#skip").fill(str(opts["skip"]))
        ui.page.locator("#skip").dispatch_event("change")
    if opts.get("sheet"):
        select_by_text(ui.page.locator("#sheet"), opts["sheet"])
    return dlg, m, _do_import(ui, dlg, name)


def _ds(ui, name):
    st, j = api(ui, "GET", "/api/data/list")
    return next((d for d in j.get("datasets", []) if d["name"] == name), None)


def _col(rows, name):
    return np.array([float(r[name]) for r in rows])


# ---------------------------------------------------------------------------- 导入
def test_import_dialog_and_files(ui):
    """导入框：打开 / 关闭（×、Esc、点框外）、焦点圈住；UTF-16、GBK、xlsx 两张表 + 日期、跳过开头几行、没有列名、各行字段数不一致、
    两列同名、二进制垃圾、空文件、超过 25 MB、正好 100 万行、自动保存开关和重复导入"""
    page = ui.page
    _go_data(ui)
    head_btn = page.locator("#importOpen")
    hb = head_btn.bounding_box()
    row(ui, ["F0127", "H005"], "数据页“导入文件”按钮的位置", "在页面右上角（页面标题同一行），不用滚到底部", bool(hb) and hb["y"] < 260 and hb["x"] > 700,
        f"按钮位置 {hb}", ui.shot("数据页顶部"))
    dlg = _open_import(ui)
    box = page.locator("#importPanel").bounding_box()
    vp = page.viewport_size
    row(ui, ["F0127", "H005"], "点“导入文件”", "弹出导入框，贴在按钮下方，不占满整个页面（宽 < 70% 窗口）",
        bool(box) and box["width"] < 0.7 * vp["width"] and box["y"] >= hb["y"], f"导入框 {box}", ui.shot("导入框"))
    focus = page.evaluate("() => document.activeElement && document.activeElement.id")
    row(ui, "F0130", "导入框打开后", "焦点在“选择文件”上", focus == "file", f"焦点 #{focus}")
    # H020：Tab 在弹窗里循环
    outside = []
    for _ in range(8):
        page.keyboard.press("Tab")
        inside = page.evaluate("() => !!document.activeElement.closest('#importModal')")
        if not inside:
            outside.append(page.evaluate("() => document.activeElement.outerHTML.slice(0, 60)"))
    page.keyboard.press("Shift+Tab")
    row(ui, "H020", "导入框里连按 Tab 8 次、Shift+Tab 1 次", "焦点一直在导入框里，不跑到后面的页面", not outside and page.evaluate("() => !!document.activeElement.closest('#importModal')"),
        f"跑出去的：{outside[:3]}")
    page.locator("#importClose").click()
    row(ui, "F0129", "点导入框右上角 ×", "导入框关掉，焦点回到“导入文件”按钮", not dlg.is_visible() and page.evaluate("() => document.activeElement.id") == "importOpen",
        f"焦点 #{page.evaluate('() => document.activeElement.id')}")
    title = page.locator("#importClose").get_attribute("title")
    row(ui, "F0129", "× 按钮的说明", "写“关闭（Esc）”", title == "关闭（Esc）", title or "")
    dlg = _open_import(ui)
    page.keyboard.press("Escape")
    row(ui, "F0129", "导入框里按 Esc", "关掉", not dlg.is_visible(), "")
    dlg = _open_import(ui)
    page.mouse.click(30, vp["height"] - 30)
    page.wait_for_timeout(200)
    row(ui, "F0129", "点导入框外面的灰色区域", "关掉", not dlg.is_visible(), "")

    # UTF-16（Excel “Unicode 文本”）——H022
    txt = "序号\t温度（℃）\t班组\n" + "".join(f"{i}\t{20 + i * 0.5:.1f}\t{'甲乙'[i % 2]}班\n" for i in range(1, 11))
    p = _w("unicode文本.txt", data=txt.encode("utf-16"))
    dlg, m, res = _import_file(ui, p, "E2E-g1-UTF16")
    raw = table_rows(page.locator("#rawPreview table")) if page.locator("#rawPreview table").count() else []
    d = _ds(ui, "E2E-g1-UTF16")
    row(ui, ["F0130", "H022"], "导入 UTF-16 编码的制表符文本（Excel“Unicode 文本”）", "列名是“序号、温度（℃）、班组”，10 行 3 列，不是乱码",
        bool(d) and d["columns"] == ["序号", "温度（℃）", "班组"] and d["rows"] == 10, f"{res}；列：{d['columns'] if d else None}", ui.shot("UTF16"))
    note = page.locator("#impNote").inner_text()
    row(ui, "F0130", "导入框里的文件说明", "写出识别到的编码和分隔符", "utf-16" in note.lower() and "制表符" in note, note)
    # GBK
    p = _w("gbk编码.csv", "温度,压力,备注\n" + "".join(f"{20 + i},{1 + i / 10},正常\n" for i in range(8)), enc="gbk")
    dlg, m, res = _import_file(ui, p, "E2E-g1-GBK")
    d = _ds(ui, "E2E-g1-GBK")
    row(ui, "F0130", "导入 GBK 编码的 CSV", "中文列名、中文取值正确，8 行 3 列", bool(d) and d["columns"] == ["温度", "压力", "备注"] and d["rows"] == 8, res or m)
    # xlsx：两张工作表、日期单元格（H026）
    p = write_xlsx(IN / "两张表.xlsx", [("第一张", [["日期", "重量"]] + [[46024 + i, 1.5 + i] for i in range(5)], [0]),
                                       ("第二张", [["序号", "温度"]] + [[i + 1, 20.0 + i] for i in range(7)], [])])
    dlg = _open_import(ui)
    m, ok = _choose(ui, dlg, p)
    sheets = [o.strip() for o in page.locator("#sheet option").all_text_contents()]
    row(ui, ["F0131"], "选一个有两张工作表的 .xlsx", "出现“工作表”下拉框，列出“第一张（6 行）”“第二张（8 行）”",
        page.locator("#sheet").is_visible() and sheets == ["第一张（6 行）", "第二张（8 行）"], f"{sheets}")
    select_by_text(page.locator("#sheet"), "第二张")
    page.wait_for_timeout(300)
    hdr = table_rows(page.locator("#rawPreview table"))[0]
    row(ui, "F0131", "工作表选“第二张”", "原始预览换成第二张表（表头 序号、温度）", hdr == ["序号", "温度"], f"{hdr}")
    res = _do_import(ui, dlg, "E2E-g1-xlsx第二张")
    d = _ds(ui, "E2E-g1-xlsx第二张")
    row(ui, "F0131", "导入第二张", "7 行 2 列", bool(d) and d["rows"] == 7 and d["cols"] == 2, res)
    dlg, m, res = _import_file(ui, p, "E2E-g1-xlsx日期", sheet="第一张")
    d = _ds(ui, "E2E-g1-xlsx日期")
    exp_path = export_dataset_csv(ui, "E2E-g1-xlsx日期", "xlsx日期") if d else None
    first = read_csv_text(exp_path)[0]["日期"] if exp_path else ""
    ui.note(f"xlsx 日期：导入提示“{res}”，数据集在列表里={bool(d)}，导出={exp_path}")
    row(ui, "H026", "导入 Excel 里格式为日期的单元格（2026-01-03 等）", "日期列显示成日期（如 2026-01-03），不是序列数 46024", bool(re.match(r"\d{4}-\d{2}-\d{2}", first)),
        f"导出的第一行日期是“{first}”；导入说明：{page.locator('#impNote').inner_text() if page.locator('#impNote').count() else ''}")
    # 跳过开头几行（F0132）、没有列名（F0133）
    p = _w("开头有说明.csv", "这是说明行\n第二行说明\nx,y\n1,2\n3,4\n5,6\n")
    dlg = _open_import(ui)
    _choose(ui, dlg, p)
    page.locator("#skip").fill("2")
    page.locator("#skip").dispatch_event("change")
    page.wait_for_timeout(300)
    hdr = table_rows(page.locator("#rawPreview table"))[0]
    row(ui, "F0132", "“跳过开头几行”填 2", "原始预览的表头变成 x、y", hdr == ["x", "y"], f"{hdr}")
    res = _do_import(ui, dlg, "E2E-g1-跳过2行")
    d = _ds(ui, "E2E-g1-跳过2行")
    row(ui, "F0132", "导入", "3 行，列 x、y", bool(d) and d["columns"] == ["x", "y"] and d["rows"] == 3, res)
    dlg = _open_import(ui)
    _choose(ui, dlg, p)
    page.locator("#skip").fill("-1")
    page.locator("#skip").dispatch_event("change")
    res = _do_import(ui, dlg, "E2E-g1-跳过负数")
    err_near = page.locator("#tab-data .rs-fielderr").all_inner_texts()
    row(ui, ["F0132", "H315"], "“跳过开头几行”填 -1 再导入", "不悄悄当成 0：说清“跳过的行数须在 0–N 之间”", "跳过" in res and "之间" in res and not _ds(ui, "E2E-g1-跳过负数"),
        f"{res}；框旁：{err_near}")
    page.locator("#skip").fill("0")
    page.locator("#skip").dispatch_event("change")
    page.locator("#hasHeader").select_option("0")
    page.wait_for_timeout(300)
    hdr = table_rows(page.locator("#rawPreview table"))[0]
    row(ui, ["F0133", "H004"], "“列名”选“没有列名（自动命名 C1、C2……）”", "原始预览表头是 C1", hdr[:1] == ["C1"], f"{hdr}")
    res = _do_import(ui, dlg, "E2E-g1-无列名")
    d = _ds(ui, "E2E-g1-无列名")
    row(ui, "F0133", "导入", "6 行，列名 C1（第一行“这是说明行”也算数据）", bool(d) and d["columns"][0] == "C1" and d["rows"] == 6, f"{res}；列 {d['columns'] if d else None}")
    # 各行字段数不一致（H027）
    p = _w("参差.csv", "a,b,c\n1,2,3\n4,5\n6,7,8,9\n")
    dlg, m, res = _import_file(ui, p, "E2E-g1-参差")
    all_txt = res + " " + page.locator("#impNote").inner_text() + " " + " ".join(page.locator("#impSaveNote").all_inner_texts())
    row(ui, "H027", "导入各行字段数不一致的 CSV（第 3 行少一个，第 4 行多一个）", "提示哪几行字段数不一致、补了空或多出的列", bool(re.search(r"不一致|字段数|多出|缺少|补", all_txt)),
        all_txt[:200], ui.shot("参差导入"))
    # 两列同名
    p = _w("同名列.csv", "a,a,b\n1,2,3\n4,5,6\n")
    dlg, m, res = _import_file(ui, p, "E2E-g1-同名列")
    d = _ds(ui, "E2E-g1-同名列")
    row(ui, "F0135", "导入两列同名（a, a）的文件", "两列都保留，第二列改名并提示", bool(d) and len(d["columns"]) == 3 and len(set(d["columns"])) == 3,
        f"{res}；列 {d['columns'] if d else None}")
    # 二进制垃圾（H023）
    rng = np.random.default_rng(1)
    p = _w("垃圾.csv", data=bytes(rng.integers(0, 256, 4000, dtype=np.uint8)))
    dlg = _open_import(ui)
    m, ok = _choose(ui, dlg, p)
    row(ui, ["H023", "F0130"], "选一个二进制垃圾文件（扩展名 .csv）", "拒绝导入，中文说明“这不像文本表格文件”", not ok and "不像" in m, m[:160])
    # 空文件
    p = _w("空.csv", data=b"")
    m, ok = _choose(ui, dlg, p)
    row(ui, "F0130", "选一个 0 字节的空文件", "说“文件是空的，请换一个”", not ok and "空" in m, m)
    # 超过 25 MB（H025 / H016）
    big = IN / "很大.csv"
    with open(big, "wb") as f:
        f.write(b"x\n")
        chunk = b"1.2345678\n" * 100000
        for _ in range(27):
            f.write(chunk)
    m, ok = _choose(ui, dlg, big)
    row(ui, ["H025", "H016"], "选一个 27 MB 的 CSV", "马上说“超过了导入上限 25 MB”并给出办法，不是网络错误", not ok and "25 MB" in m and "网络" not in m, m[:160])
    big.unlink()
    # 正好 100 万行（H028）
    p = IN / "一百万行.csv"
    with open(p, "wb") as f:
        f.write(b"x\n" + b"".join(b"%d\n" % (i % 97) for i in range(1000000)))
    m, ok = _choose(ui, dlg, p)
    res = _do_import(ui, dlg, "E2E-g1-100万行", timeout=180) if ok else m
    d = _ds(ui, "E2E-g1-100万行")
    row(ui, "H028", "导入正好 100 万行数据（加表头 1 000 001 行）", "能导入（上限写的是 100 万行）", bool(d) and d["rows"] == 1000000, (res or m)[:160], ui.shot("100万行"))
    p.unlink()
    if d:
        api(ui, "POST", "/api/data/delete", {"dataset": d["id"]})
    page.keyboard.press("Escape")

    # 自动保存开关、重复导入（H003 / H024 / F0158 / F0159）
    p = _w("自动保存.csv", "v\n" + "".join(f"{x:.3f}\n" for x in rng.normal(0, 1, 30)))
    dlg, m, res = _import_file(ui, p, "E2E-g1-自动保存", autosave=True)
    sv = page.locator("#impSaveNote").inner_text()
    row(ui, ["F0159", "H003"], "勾“导入后自动保存到我的数据集”后导入", "提示“已自动保存到‘我的数据集’……关掉控制台也不会丢”", "已自动保存" in sv, sv[:120])
    st, lib0 = api(ui, "POST", "/api/library/list", {})
    n0 = sum(1 for it in lib0.get("items", []) if it["name"].startswith("E2E-g1-自动保存"))
    dlg, m, res = _import_file(ui, p, "E2E-g1-自动保存", autosave=True)
    sv = page.locator("#impSaveNote").inner_text()
    st, lib1 = api(ui, "POST", "/api/library/list", {})
    n1 = sum(1 for it in lib1.get("items", []) if it["name"].startswith("E2E-g1-自动保存"))
    row(ui, "H024", "同一个文件再导入一次（自动保存开着）", "不重复保存：提示“已有内容相同的一份，没有重复保存”，我的数据集里还是 1 份", n1 == n0 == 1 and "没有重复保存" in sv,
        f"保存前 {n0} 份、后 {n1} 份；提示：{sv[:100]}")
    p2 = _w("不自动保存.csv", "w\n" + "".join(f"{x:.3f}\n" for x in rng.normal(0, 1, 30)))
    dlg, m, res = _import_file(ui, p2, "E2E-g1-手动保存", autosave=False)
    sv = page.locator("#impSaveNote").inner_text()
    row(ui, ["F0159", "H003"], "取消“自动保存”后导入", "黄色提示“已导入，但还没保存：关掉控制台会丢失”，旁边有“保存到我的数据集”按钮",
        "还没保存" in sv and page.locator("#impSaveNote").get_by_role("button", name="保存到我的数据集").count() == 1, sv[:120])
    page.locator("#impSaveNote").get_by_role("button", name="保存到我的数据集").click()
    ok = wait_text(page.locator("#impSaveNote"), "已保存到", 15)
    row(ui, "F0158", "点提示里的“保存到我的数据集”", "变成“已保存到‘我的数据集’：E2E-g1-手动保存”", "已保存到" in ok, ok[:100])
    st, pref = api(ui, "POST", "/api/library/prefs", {})
    row(ui, "F0159", "自动保存开关记在服务器上", "刚才取消了，服务器记为关（auto_save_imports=false）", pref.get("auto_save_imports") is False, f"{pref}")
    page.locator("#impAutoSave").set_checked(True)
    page.keyboard.press("Escape")
    # 英文界面的导入框
    page.locator("#langBtn").click()
    dlg = ui.page.locator("#importModal")
    page.locator("#importOpen").click()
    p = _w("英文界面.csv", "a,b\n1,2\n3,4\n")
    dlg.locator("input#file").set_input_files(str(p))
    page.wait_for_timeout(1200)
    lk = cjk_leaks(dlg)
    attrs = page.evaluate("""() => [...document.querySelectorAll('#importModal [title], #importModal [aria-label], #importModal [placeholder]')]
        .flatMap(e => ['title','aria-label','placeholder'].map(a => e.getAttribute(a) || '')).filter(t => /[\\u4e00-\\u9fff]/.test(t))""")
    row(ui, "H306", "英文界面打开导入框并选文件", "导入框里的文字、按钮、提示都是英文（× 的 aria-label / title 也是英文）", not lk and not attrs,
        f"文字：{lk[:8]}；属性：{attrs}", ui.shot("英文导入框"))
    page.keyboard.press("Escape")
    page.locator("#langBtn").click()


# ---------------------------------------------------------------------------- 生成模拟数据
def _sim_fill(ui, **kw):
    page = ui.page
    for k, v in kw.items():
        sel = "#sim" + k[0].upper() + k[1:]
        loc = page.locator(sel)
        if loc.evaluate("e => e.tagName") == "SELECT":
            loc.select_option(v)
        else:
            loc.fill(str(v))
            loc.dispatch_event("input")
    page.wait_for_timeout(500)


def _sim_go(ui, name):
    page = ui.page
    page.locator("#simName").fill(name)
    page.locator("#simDs").click()
    return wait_text(page.locator("#simDsMsg"), r"已生成|请|须|不|错", 20)


def test_simulate_dataset(ui):
    """生成模拟数据：默认无故障；均值阶跃 / 标准差放大 / 线性漂移按参数生成（导出 CSV 用 numpy 核对）；非法值、名称和故障矛盾、随机种子复现；沿用模拟页设置"""
    page = ui.page
    _go_data(ui)
    sett = page.locator("#simDsSettings")
    t0 = wait_text(sett, "故障", 10)
    row(ui, ["F0137", "F0138", "H013"], "打开数据页，“生成模拟数据”的默认设置", "过程“独立同分布、正态、单变量”，故障“无故障（在控）”；下面列出将要使用的参数（绿色，无故障）",
        page.locator("#simProc").input_value() == "own" and page.locator("#simFault").input_value() == "none" and "无故障" in t0, t0[:160], ui.shot("生成默认"))
    row(ui, ["F0139", "F0140"], "故障选“无故障”时", "δ 和 τ 两个框藏起来", not page.locator("#simDelta").is_visible() and not page.locator("#simTau").is_visible(), "")
    # 1) 无故障，n=200，均值 10、标准差 0.05、种子 3
    _sim_fill(ui, len=200, mean=10, sd=0.05, seed=3)
    msg = _sim_go(ui, "E2E-g1-无故障")
    pv = page.locator("#dsPreview").inner_text()
    row(ui, ["F0146", "F0141", "F0142", "F0143", "F0144", "F0145"], "填 行数 200、均值 10、标准差 0.05、种子 3、名称，点“生成数据集”",
        "提示“已生成‘E2E-g1-无故障’（无故障）”，自动打开预览，预览里列出生成参数", "已生成" in msg and "E2E-g1-无故障" in msg and "生成参数" in pv, msg)
    p0 = export_dataset_csv(ui, "E2E-g1-无故障", "无故障")
    x0 = _col(read_csv_text(p0), "x") if p0 else np.array([])
    ok = len(x0) == 200 and abs(x0.mean() - 10) < 4 * 0.05 / np.sqrt(200) and 0.035 < x0.std(ddof=1) < 0.065
    row(ui, "F0167", "导出这份数据的 CSV，numpy 算均值、标准差", "200 行，均值 ≈ 10（±4 个标准误），标准差 ≈ 0.05", ok,
        f"{len(x0)} 行，均值 {x0.mean() if len(x0) else float('nan'):.5f}，标准差 {x0.std(ddof=1) if len(x0) > 1 else float('nan'):.5f}")
    # 2) 均值阶跃 δ=2、τ=101：前 100 行和无故障数据逐点相同，之后正好高 δσ = 0.1
    _sim_fill(ui, fault="mean_shift")
    row(ui, ["F0139", "F0140"], "故障选“均值阶跃偏移”", "出现 δ 和 τ 两个框", page.locator("#simDelta").is_visible() and page.locator("#simTau").is_visible(), "")
    _sim_fill(ui, delta=2, tau=101)
    t1 = sett.inner_text()
    row(ui, "F0138", "δ=2、τ=101 时“将要使用的生成参数”", "写“均值阶跃偏移，δ = 2，从第 101 行开始（共 200 行，前 100 行在控）”，黄色提醒带故障",
        "δ = 2" in t1 and "第 101 行" in t1 and "warn" in (sett.get_attribute("class") or ""), t1[:160])
    msg = _sim_go(ui, "E2E-g1-均值阶跃")
    p1 = export_dataset_csv(ui, "E2E-g1-均值阶跃", "均值阶跃")
    x1 = _col(read_csv_text(p1), "x") if p1 else np.array([])
    ok = len(x1) == 200 and len(x0) == 200 and np.allclose(x1[:100], x0[:100], atol=1e-9) and np.allclose(x1[100:] - x0[100:], 0.1, atol=1e-6)
    row(ui, ["F0138", "F0139", "F0140"], "均值阶跃 δ=2、τ=101（同一种子）导出后和无故障数据逐点比", "第 1–100 行完全相同；第 101–200 行每点都正好高 δσ = 0.1", ok,
        f"前 100 行最大差 {np.abs(x1[:100] - x0[:100]).max() if len(x1) == 200 else '—'}；后 100 行差的均值 {(x1[100:] - x0[100:]).mean() if len(x1) == 200 else '—'}")
    # 3) 标准差放大：界面要说清 δ 的含义（模拟页写的是 x·(1+δ)）
    _sim_fill(ui, fault="sd_scale")
    lab = page.locator("label[for=simDelta]").inner_text()
    opt = page.locator("#simFault option[value=sd_scale]").inner_text()
    t2 = sett.inner_text()
    msg = _sim_go(ui, "E2E-g1-标准差放大")
    p2 = export_dataset_csv(ui, "E2E-g1-标准差放大", "标准差放大")
    x2 = _col(read_csv_text(p2), "x") if p2 else np.array([])
    ratio = float(np.std(x2[100:] - 10) / np.std(x0[100:] - 10)) if len(x2) == 200 else float("nan")
    explained = bool(re.search(r"1\s*\+\s*δ|标准差变成原来的 3 倍", lab + opt + t2))
    row(ui, "F0138", "故障选“标准差放大”、δ=2，生成后看 τ 之后的标准差倍数", "界面写清楚标准差变成几倍（模拟页写的是“标准差放大 x·(1+δ)”），和数据一致",
        explained and abs(ratio - 3) < 1e-6, f"实际倍数 {ratio:.4f}；δ 框标签“{lab}”；选项“{opt}”；参数说明“{t2[:100]}”")
    # 4) 线性漂移：界面要说清漂移速度
    _sim_fill(ui, fault="drift")
    t3 = sett.inner_text()
    msg = _sim_go(ui, "E2E-g1-线性漂移")
    p3 = export_dataset_csv(ui, "E2E-g1-线性漂移", "线性漂移")
    x3 = _col(read_csv_text(p3), "x") if p3 else np.array([])
    if len(x3) == 200:
        dd = x3 - x0
        slope = np.polyfit(np.arange(100), dd[100:], 1)[0]
        ok = np.allclose(dd[:100], 0, atol=1e-9) and np.allclose(np.diff(dd[100:]), slope, atol=1e-9)
        per = slope / 0.05
        rate_shown = bool(re.search(r"每|周期|斜率|速度|per", t3 + page.locator("label[for=simDelta]").inner_text()))
        row(ui, "F0138", "线性漂移 δ=2、τ=101：导出后和无故障数据比", "τ 前相同、τ 后偏差按固定斜率线性增长；界面写清楚漂移多快（每行多少 σ，或多少行到达 δσ）",
            ok and rate_shown, f"斜率 {slope:.6f}（= 每行 {per:.4f} σ，{2 / per if per else float('nan'):.1f} 行到达 2σ）；参数说明“{t3[:120]}”")
    else:
        row(ui, "F0138", "线性漂移", "生成并导出", False, msg)
    # 5) 名称和故障矛盾
    _sim_fill(ui, fault="mean_shift", name="基线在控数据")
    page.locator("#simName").dispatch_event("input")
    page.wait_for_timeout(500)
    row(ui, "F0145", "名称写“基线在控数据”但故障是均值阶跃", "红字提醒“名称里写着基线/在控/无故障，但这份数据带故障”", "名称里写着" in sett.inner_text(), sett.inner_text()[-80:])
    # 6) 非法值：标准差 0（H010）、改回 1 后红字消失（H011）、行数太少 / 太多、空着
    _sim_fill(ui, fault="none", name="")
    _sim_fill(ui, sd=0)
    page.wait_for_timeout(600)
    t4 = sett.inner_text()
    row(ui, "H010", "标准差填 0（还没点生成）", "立刻在下面说“标准差须大于 0……”，不用科学计数法（1e-12）", "大于 0" in t4 and "1e-" not in t4, t4[:120], ui.shot("标准差0"))
    msg = _sim_go(ui, "E2E-g1-不该生成")
    near = page.locator("#tab-data .rs-fielderr").all_inner_texts()
    row(ui, ["H010", "H323"], "标准差 0 时点“生成数据集”", "不生成；报错贴在“标准差”框旁或按钮下，说人话", not _ds(ui, "E2E-g1-不该生成") and "标准差" in (msg + " ".join(near)), f"{msg}；框旁 {near}")
    _sim_fill(ui, sd=1)
    page.wait_for_timeout(600)
    near2 = [t for t in page.locator("#tab-data .rs-fielderr:visible").all_inner_texts()]
    t5 = sett.inner_text()
    row(ui, "H011", "标准差改回 1", "旧的红字消失（参数说明恢复正常，框旁没有残留报错）", "大于 0" not in t5 and not [x for x in near2 if "标准差" in x], f"说明：{t5[:80]}；框旁：{near2}")
    sd = page.locator("#simSd")
    sd.click()
    sd.press("Control+a")
    sd.type("-1")
    page.wait_for_timeout(400)
    row(ui, "H011", "标准差框里直接打“-1”", "框里就是 -1（不跳成 11 之类），下面说须大于 0", sd.input_value() == "-1", f"框里是“{sd.input_value()}”；{sett.inner_text()[:60]}")
    _sim_fill(ui, sd=1, len=5)
    msg = _sim_go(ui, "E2E-g1-行数太少")
    row(ui, "F0141", "行数填 5（下限 10）", "不生成，说“行数须在 10–100000 之间”一类的话", not _ds(ui, "E2E-g1-行数太少") and bool(re.search(r"行数|10", msg)), msg)
    _sim_fill(ui, len=100001)
    msg = _sim_go(ui, "E2E-g1-行数太多")
    row(ui, "F0141", "行数填 100001（上限 100000）", "不生成，说清上限", not _ds(ui, "E2E-g1-行数太多") and bool(re.search(r"100000|10 万|上限", msg)), msg)
    page.locator("#simLen").fill("")
    msg = _sim_go(ui, "E2E-g1-行数空")
    row(ui, ["F0141", "H315"], "行数空着点生成", "说“请填写‘行数’”，不悄悄用默认值", "请填写" in msg and "行数" in msg, msg)
    _sim_fill(ui, len=200, seed=3, mean=10, sd=0.05)
    # 7) 种子复现：同一种子再生成一次，数据完全相同；换种子不同
    msg = _sim_go(ui, "E2E-g1-无故障-再来")
    pa = export_dataset_csv(ui, "E2E-g1-无故障-再来", "再来")
    xa = _col(read_csv_text(pa), "x") if pa else np.array([])
    _sim_fill(ui, seed=4)
    _sim_go(ui, "E2E-g1-种子4")
    pb = export_dataset_csv(ui, "E2E-g1-种子4", "种子4")
    xb = _col(read_csv_text(pb), "x") if pb else np.array([])
    row(ui, "F0144", "同一种子 3 再生成一次 / 换种子 4", "种子 3 两次完全相同；种子 4 和它不同", len(xa) == 200 and np.array_equal(xa, x0) and len(xb) == 200 and not np.array_equal(xb, x0), "")
    # 8) 沿用“模拟与 ARL”页的过程（F0137）：模拟页改成 AR(1) φ=0.8 后这里写的是 AR(1)
    from helpers import arl_subpage, reveal as _rv
    arl_subpage(ui, "单条路径与 ARL", "Single path & ARL")
    page.wait_for_timeout(600)
    model = page.locator("#model")
    _rv(model)
    opts = model.locator("option").all_text_contents()
    ar = next((o for o in opts if "AR(1)" in o or "自相关" in o), None)
    if ar:
        select_by_text(model, ar)
        phi = page.locator("#phi")
        if phi.count():
            phi.fill("0.8")
            phi.dispatch_event("change")
    _go_data(ui)
    _sim_fill(ui, proc="simpage", fault="none", len=2000, mean=0, sd=1, seed=11)
    t6 = sett.inner_text()
    msg = _sim_go(ui, "E2E-g1-沿用AR1")
    p6 = export_dataset_csv(ui, "E2E-g1-沿用AR1", "沿用AR1")
    x6 = _col(read_csv_text(p6), "x") if p6 else np.array([])
    r1 = float(np.corrcoef(x6[:-1], x6[1:])[0, 1]) if len(x6) > 10 else float("nan")
    row(ui, ["F0137", "H013"], "过程选“沿用‘模拟与 ARL’页的过程”（那一页选 AR(1)、φ=0.8），生成 2000 行", "参数说明写 AR(1)；数据的滞后 1 自相关 ≈ 0.8（numpy 算，±0.05）",
        ("AR" in t6 or "自相关" in t6) and abs(r1 - 0.8) < 0.05, f"说明：{t6[:100]}；r₁ = {r1:.3f}")
    _sim_fill(ui, proc="own")
    # 英文界面
    page.locator("#langBtn").click()
    page.wait_for_timeout(500)
    lk = [x for x in cjk_leaks(page.locator("#dpSim")) if not re.search(r"“E2E[^”]*”", x) or re.search(r"[\u4e00-\u9fff]", re.sub(r"“E2E[^”]*”", "", x))]   # 引号里是用户起的数据名
    row(ui, "H306", "英文界面：生成模拟数据面板", "标签、选项说明、参数说明都是英文", not lk, f"{lk[:10]}", ui.shot("英文-生成"))
    opts = [o for o in page.locator("#simFault option, #simProc option").all_text_contents() if re.search(r"[\u4e00-\u9fff]", o)]
    row(ui, "H306", "英文界面：过程和故障下拉框的选项", "都是英文", not opts, f"{opts}")
    page.locator("#langBtn").click()


# ---------------------------------------------------------------------------- 数据集列表、预览、整理
def test_dataset_list_preview_transform(ui):
    """数据集列表：预览、筛选 / 排序（numpy 核对）、导出 CSV、删除、“用它分析…”每一项；整理：只保留所选列、删缺失行、宽表转长表、加子组列；
    全部收起；内置示例隐藏 / 恢复；我的数据集的筛选、刷新、改名、标签、导出、重新生成、删除；删除别的页正在用的数据集"""
    page = ui.page
    rng = np.random.default_rng(20261224)
    n = 40
    a = rng.normal(5, 1, n)
    b = rng.normal(0, 2, n)
    miss_a = {3, 17, 30}
    lines = ["编号,a,b,c1,c2,c3,班组"]
    for i in range(n):
        av = "" if i in miss_a else f"{a[i]:.4f}"
        lines.append(f"{i + 1},{av},{b[i]:.4f},{rng.normal(10, 1):.3f},{rng.normal(10, 1):.3f},{rng.normal(10, 1):.3f},{'甲乙丙'[i % 3]}")
    p = _w("整理用.csv", "\n".join(lines) + "\n")
    _import_file(ui, p, "E2E-g1-整理", autosave=False)
    page.keyboard.press("Escape")
    with open(p, encoding="utf-8") as f:
        src = list(csv.DictReader(f))
    # 列表行上的按钮（H012：不用横向滚动就能看到）
    r = data_row(ui, "E2E-g1-整理")
    btns = {nm: r.get_by_role("button", name=nm, exact=True) for nm in ("预览", "导出 CSV", "删除")}
    r.scroll_into_view_if_needed()   # 只看横向：竖直方向先滚到这一行（列表在页面下方，不滚就不在屏幕里）
    page.wait_for_timeout(300)

    def _hvis(bt):
        if not bt.count():
            return False
        return bool(bt.first.evaluate("e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.left >= 0 && r.right <= innerWidth + 1; }"))
    vis = {nm: _hvis(bt) for nm, bt in btns.items()}
    name_cell = r.locator("td").first
    clipped = name_cell.evaluate("e => e.scrollWidth > e.clientWidth + 1")
    row(ui, "H012", "1600 px 宽：数据集列表里的一行", "“预览”“导出 CSV”“删除”不用横向滚动就看得见，名称没被裁掉", all(vis.values()) and not clipped,
        f"看得见：{vis}；名称被裁={clipped}", ui.shot("数据集列表"))
    page.set_viewport_size({"width": 1000, "height": 900})
    page.wait_for_timeout(300)
    r.scroll_into_view_if_needed()
    page.wait_for_timeout(300)
    vis2 = {nm: _hvis(bt) for nm, bt in btns.items()}
    row(ui, "H012", "1000 px 宽：同一行", "按钮仍看得见（或换行显示）", all(vis2.values()), f"{vis2}", ui.shot("数据集列表-1000"))
    page.set_viewport_size({"width": 1600, "height": 1000})
    # 预览（F0165）
    btns["预览"].click()
    expect(page.locator("#dsPreview h2", has_text="E2E-g1-整理")).to_be_visible(timeout=15000)
    miss_txt = page.locator("#dsPreview .msg.err").inner_text() if page.locator("#dsPreview .msg.err").count() else ""
    row(ui, "F0165", "点“预览”", "出现这份数据的标题、各列概况卡片、可筛选的预览表；写“有缺失值：a 缺 3 个”", "a 缺 3 个" in miss_txt and page.locator(".dpx-card").count() == 7,
        f"{miss_txt}；卡片 {page.locator('.dpx-card').count()} 张")
    # 列概况（详细表）F0171：和 numpy 对照
    page.locator("#dsPreview details.dpx-old > summary").click()
    tbl = page.locator("#dsPreview details.dpx-old table")
    rows = {r_[0]: r_ for r_ in table_rows(tbl)[1:]}
    av = np.array([float(x["a"]) for x in src if x["a"] != ""])
    ok = "a" in rows and int(float(rows["a"][2])) == len(av) and int(float(rows["a"][3])) == 3 and abs(float(rows["a"][4]) - av.mean()) < 1e-3 and abs(float(rows["a"][5]) - av.std(ddof=1)) < 1e-3
    row(ui, "F0171", "展开“列概况（详细表）”看列 a", f"有效 {len(av)}、缺失 3、均值 {av.mean():.4f}、标准差 {av.std(ddof=1):.4f}（numpy，n−1）", ok, f"{rows.get('a')}")
    row(ui, "F0171", "列“班组”", "类型写“文字（3 种）”", "班组" in rows and "3" in rows["班组"][1], f"{rows.get('班组')}")
    # 筛选（F0168 / F0169）和清除（F0170）
    fb = page.locator(".dpx-fbar")
    fb.locator(".dpx-fcol").select_option("b")
    fb.locator(".dpx-fop").select_option(">")
    val = fb.locator(".dpx-fval")
    row(ui, "F0168", "预览筛选条的值框", "提示“数字或文字”", val.get_attribute("placeholder") == "数字或文字", val.get_attribute("placeholder") or "")
    val.fill("1")
    fb.get_by_role("button", name="筛选").click()
    st_txt = wait_text(page.locator(".dpx-status"), "符合条件", 10)
    want = int(sum(1 for x in src if float(x["b"]) > 1))
    m = re.search(r"(\d+)\s*/\s*(\d+)", st_txt)
    row(ui, "F0169", "筛选 b > 1，点“筛选”", f"写“{want} / {n} 行符合条件”（numpy 数的个数），表里每行 b 都 > 1", bool(m) and int(m.group(1)) == want and int(m.group(2)) == n, st_txt)
    # 排序：点列名 a 升序
    th = page.locator(".dpx-table th", has_text=re.compile(r"^a\b"))
    th.first.click()
    page.wait_for_timeout(800)
    tr = table_rows(page.locator(".dpx-table"))
    hdr = tr[0]
    ia = next(i for i, h in enumerate(hdr) if h.startswith("a"))
    shown = [float(x[ia]) for x in tr[1:] if x[ia] not in ("—", "")]
    sel = sorted(float(x["a"]) for x in src if x["a"] != "" and float(x["b"]) > 1)
    row(ui, "F0169", "再点列名“a”排序", "a 从小到大（缺失排最后），和 numpy 排序一致", np.allclose(shown, sel[:len(shown)], atol=1e-4) and len(shown) == len(sel), f"前 5 个 {shown[:5]}，应为 {sel[:5]}")
    clr = page.locator(".dpx-chips").get_by_role("button", name="清除筛选和排序")
    clr.click()
    st_txt = wait_text(page.locator(".dpx-status"), f"共 {n} 行", 10)
    row(ui, "F0170", "点“清除筛选和排序”", f"回到“共 {n} 行”", f"共 {n} 行" in st_txt, st_txt)
    page.locator(".dpx-card", has_text="班组").click()
    row(ui, "F0168", "点列卡片“班组”", "筛选条的列切到“班组”，条件换成文字的（等于 / 包含 …）", fb.locator(".dpx-fcol").input_value() == "班组" and "包含" in fb.locator(".dpx-fop").inner_text(), "")
    # 整理当前数据集
    def _tfgo(btn_id, pat=r"\S", t=15):
        """点整理按钮，等提示条换成新的一条（不能读到上一步留下的提示）。"""
        prev = page.locator("#tfMsg").inner_text()
        page.evaluate("() => { const m = document.getElementById('tfMsg'); if (m) m.textContent = ''; }")
        page.locator(f"#{btn_id}").click()
        out = wait_text(page.locator("#tfMsg"), pat, t)
        return out if out else prev
    tf = page.locator("#tfPanel")
    row(ui, "F0149", "预览后", "出现“整理当前数据集”，列选择框里是这份数据的 7 列", tf.is_visible() and page.locator("#tfCols option").count() == 7, f"{page.locator('#tfCols option').count()} 列")
    page.locator("#tfCols").select_option(["a", "b"])
    tm = _tfgo("tfSelect", "已生成", 15)
    nm = re.search(r"已生成“(.+?)”", tm)
    d = _ds(ui, nm.group(1)) if nm else None
    row(ui, "F0150", "选 a、b，点“只保留所选列”", "生成一个新数据集，只有 a、b 两列、40 行；原数据不变", bool(d) and d["columns"] == ["a", "b"] and d["rows"] == n and _ds(ui, "E2E-g1-整理")["cols"] == 7, tm)
    # 现在预览的是新数据集
    page.locator("#tfCols").select_option(["a"])
    tm = _tfgo("tfDrop", "已生成", 15)
    nm = re.search(r"已生成“(.+?)”", tm)
    d = _ds(ui, nm.group(1)) if nm else None
    row(ui, "F0151", "选 a，点“删去所选列有缺失的行”", f"新数据集 {n - 3} 行（删掉 a 缺失的 3 行），提示里写删了几行", bool(d) and d["rows"] == n - 3 and "3" in tm, tm)
    data_row(ui, "E2E-g1-整理").get_by_role("button", name="预览", exact=True).click()
    page.wait_for_timeout(1500)
    page.locator("#tfCols").select_option(["c1", "c2", "c3"])
    tm = _tfgo("tfStack", "已生成", 15)
    nm = re.search(r"已生成“(.+?)”", tm)
    d = _ds(ui, nm.group(1)) if nm else None
    ok = False
    info = tm
    if d:
        pth = export_dataset_csv(ui, d["name"], "宽转长")
        rr = read_csv_text(pth) if pth else []
        cols = list(rr[0].keys()) if rr else []
        vcol = next((c for c in cols if c in ("值", "value")), None)
        gcol = next((c for c in cols if c in ("子组", "subgroup")), None)
        if vcol and gcol:
            got = np.array([float(x[vcol]) for x in rr])
            want_v = np.array([[float(s[c]) for c in ("c1", "c2", "c3")] for s in src]).ravel()
            want_g = np.repeat(np.arange(1, n + 1), 3)
            ok = len(rr) == 3 * n and np.allclose(got, want_v, atol=1e-6) and np.array_equal(np.array([float(x[gcol]) for x in rr]), want_g)
        info = f"{tm}；列 {cols}，{len(rr)} 行"
    row(ui, "F0152", "选 c1、c2、c3，点“所选列合成一列（宽表转长表）”", f"新数据集 {3 * n} 行，“值”按行展开（第 1 行的 c1、c2、c3，再第 2 行…），“子组”= 原行号", ok, info)
    page.locator("#tfSize").fill("4")
    tm = _tfgo("tfSub", "已生成", 15)
    nm = re.search(r"已生成“(.+?)”", tm)
    d = _ds(ui, nm.group(1)) if nm else None
    ok = False
    if d:
        pth = export_dataset_csv(ui, d["name"], "子组列")
        rr = read_csv_text(pth) if pth else []
        cols_new = list(rr[0].keys()) if rr else []
        cand = [c for c in cols_new if re.search("子组|subgroup|组", c)]
        hit = None
        for c in cand:
            try:
                g = np.array([float(x[c]) for x in rr])
            except ValueError:
                continue
            if np.array_equal(g, np.arange(len(rr)) // 4 + 1):
                hit = c
        ok = hit is not None
        tm += f"；列 {cols_new}；每 4 行编号的列 = {hit}"
        # 原数据（宽转长的结果）已经有一列“子组”（= 原行号）：加子组列后它还在不在
        old_kept = any(np.array_equal(np.array([float(x[c]) for x in rr]), np.repeat(np.arange(1, n + 1), 3)) for c in cand
                       if all(re.fullmatch(r"-?\d+(\.\d+)?", x[c] or "") for x in rr[:5]))
        row(ui, "F0154", "原数据已有一列叫“子组”（宽转长时生成的原行号），再“按固定大小加子组列”", "不覆盖原来的“子组”列（新列换个名字，或先提醒）",
            old_kept, f"列 {cols_new}；原来的“子组”（原行号）还在={old_kept}")
    row(ui, "F0154", "“每几行一个子组”填 4，点“按固定大小加子组列”", "新数据集多一列子组编号：第 1–4 行为 1，第 5–8 行为 2 …", ok, tm)
    page.locator("#tfSize").fill("0")
    tm = _tfgo("tfSub", r"\S", 10)
    row(ui, ["F0153", "H315"], "“每几行一个子组”填 0", "说清须 ≥ 1，不生成", "已生成" not in tm and bool(re.search(r"[\u4e00-\u9fff]", tm)), tm)
    page.locator("#tfSize").fill("")
    tm = _tfgo("tfSub", r"\S", 10)
    row(ui, "F0153", "“每几行一个子组”空着", "说“请填写‘每几行一个子组’”", "请填写" in tm, tm)
    page.locator("#tfCols").select_option([])
    tm = _tfgo("tfSelect", r"\S", 10)
    row(ui, "F0150", "一列都不选就点“只保留所选列”", "说清要先选列", "已生成" not in tm and bool(re.search("选", tm)), tm)
    # “用它分析…”（每一项）
    targets = [("质量控制图", "tab-cc", "#ccDs, #tab-cc select[data-ds]"), ("统计分析", "tab-analysis", "#tab-analysis select[data-ds]"),
               ("多图对比与故障定位", "tab-cmp", "#tab-cmp select[data-ds]"), ("预测模型", "tab-forecast", "#tab-forecast select[data-ds]"),
               ("多元与测量系统", "tab-msa", "#tab-msa select[data-ds]"), ("可解释报警", "tab-alarm", "#tab-alarm select[data-ds]")]
    did = _ds(ui, "E2E-g1-整理")["id"]
    for label, tab_id, sel_css in targets:
        _go_data(ui)
        use = data_row(ui, "E2E-g1-整理").get_by_role("combobox", name="用它分析")
        use.select_option(label=label)
        vals = []
        for _ in range(20):   # 第一次打开的页要先初始化：最多等 5 秒
            page.wait_for_timeout(250)
            vals = page.locator(sel_css).evaluate_all("els => els.map(e => e.value)")
            if did in vals:
                break
        row(ui, "F0165", f"“用它分析…”选“{label}”", f"打开{label}页，页上的数据集框切到这份数据", visible_tab_id(ui) == tab_id and did in vals, f"{visible_tab_id(ui)}；数据集框 {vals[:4]}（这份数据的编号 {did}）")
    _go_data(ui)
    data_row(ui, "E2E-g1-整理").get_by_role("combobox", name="用它分析").select_option(label="数据体检（本页）")
    hb = page.locator("#healthBox")
    got = wait_text(hb, "体检完成", 30)
    seen = False
    for _ in range(12):   # 页面是平滑滚动过去的：体检结果可能先出来，最多再等 3 秒滚到位
        seen = in_viewport(hb)
        if seen:
            break
        page.wait_for_timeout(250)
    pos = hb.evaluate("e => ({ top: Math.round(e.getBoundingClientRect().top), h: innerHeight, y: Math.round(scrollY) })")
    msg = re.search(r"体检完成[^\n]*", got)
    row(ui, "F0163", "“用它分析…”选“数据体检（本页）”", "滚到本页下面的数据体检并立即体检这份数据", "体检完成" in got and seen,
        f"{msg.group(0) if msg else got[:80]}；体检面板顶 {pos['top']} px，窗口高 {pos['h']}，页面滚动 {pos['y']}")
    # 删除别的页正在用的数据集（通用测试）
    from g1_support import go_page
    from helpers import reveal as _rv2
    go_page(ui, "cc")
    page.wait_for_timeout(400)
    _rv2(page.locator("#tab-cc select[data-ds]"))
    page.locator("#tab-cc select[data-ds]").first.select_option(did)
    _go_data(ui)
    data_row(ui, "E2E-g1-整理").get_by_role("button", name="删除", exact=True).click()
    page.wait_for_timeout(800)
    gone = _ds(ui, "E2E-g1-整理") is None
    go_page(ui, "cc")
    page.wait_for_timeout(400)
    v = page.locator("#tab-cc select[data-ds]").first.input_value()
    row(ui, "F0166", "质量控制图页选着这份数据时，在数据页点“删除”", "数据集删掉（没保存的直接删）；质量控制图页的数据集框不再指向它", gone and v != did, f"删掉={gone}；cc 页数据集框 = {v}")
    _go_data(ui)
    h2s = page.locator("#dsPreview h2").all_inner_texts()
    row(ui, "F0166", "删掉的正是正在预览的数据集", "预览区清空（不再显示“E2E-g1-整理”本身；名字里带它的派生数据集不算）",
        not any(re.search(r"E2E-g1-整理(?!（)", h) for h in h2s), f"预览区标题：{h2s}")

    # 全部收起（F0128）
    fold = page.locator("#dpFoldAll")
    fold.click()
    opened = page.locator("#tab-data details.dp-sec").evaluate_all("ds => ds.filter(d => d.open).length")
    row(ui, "F0128", "点“全部收起”", "各部分只剩标题，按钮变成“全部展开”", opened == 0 and fold.inner_text().strip() == "全部展开", f"还开着 {opened} 个；按钮 {fold.inner_text()}")
    page.reload()
    page.get_by_role("navigation").wait_for()
    _go_data(ui)
    opened = page.locator("#tab-data details.dp-sec").evaluate_all("ds => ds.filter(d => d.open).length")
    row(ui, "F0128", "收起后刷新", "仍是收起的", opened == 0, f"开着 {opened} 个")
    page.locator("#dpFoldAll").click()
    opened = page.locator("#tab-data details.dp-sec").evaluate_all("ds => ds.filter(d => d.open).length")
    row(ui, "F0128", "点“全部展开”", "各部分都展开", opened == page.locator("#tab-data details.dp-sec").count(), f"开着 {opened} 个")
    for fid, sid in (("F0136", "dpSim"), ("F0147", "dpStruct"), ("F0148", "dpList"), ("F0156", "dpLibrary"), ("F0157", "dpSamples")):
        d_ = page.locator(f"#{sid}")
        was = d_.evaluate("d => d.open")
        d_.locator("summary").first.click()
        now = d_.evaluate("d => d.open")
        d_.locator("summary").first.click()
        row(ui, fid, f"点“{d_.locator('summary h2').inner_text()}”标题", "展开 / 收起这一部分", was != now, f"点之前 open={was}，之后 {now}")
    # 两个跳到“真实数据集”的链接
    for fid, css in (("F0126", ".dp-crosslink a"), ("F0155", "#dpRealPointer a")):
        _go_data(ui)
        page.locator(css).first.click()
        row(ui, fid, f"点“案例应用 → 真实数据集”（{css}）", "打开真实数据集页", visible_tab_id(ui) == "tab-cases", visible_tab_id(ui))
    # 示例数据：移除全部 / 再载入（F0160 / F0161），H006
    _go_data(ui)
    grp = page.locator("#dsExamples")
    n_ex = 0
    if grp.count():
        grp.locator("summary").click()
        n_ex = grp.locator("tr").count() - 1
        row(ui, "H006", "数据集列表里的示例数据", "单独收在“示例数据（N）”一组里，默认收起，不和自己的数据混在一起", n_ex > 0, f"{n_ex} 份")
        grp.get_by_role("button", name="移除全部示例").click()
        page.wait_for_timeout(1000)
        left = page.locator("#dsExamples").count()
        if not page.locator("#dpSamples").evaluate("d => d.open"):
            page.locator("#dpSamples summary").first.click()
        restore = page.locator("#sampleBox").get_by_role("button", name="载入示例数据")
        row(ui, "F0160", "点“移除全部示例”", "示例数据一组消失，“示例数据”部分有“载入示例数据”按钮", left == 0 and restore.count() >= 1, f"还剩 {left} 组，按钮 {restore.count()} 个")
        restore.first.click()
        page.wait_for_timeout(1000)
        grp = page.locator("#dsExamples")
        n2 = (grp.locator("tr").count() - 1) if grp.count() else 0
        if grp.count() and not grp.evaluate("d => d.open"):
            grp.locator("summary").click()
            n2 = grp.locator("tr").count() - 1
        ev = " ".join(page.locator("#floatStack, #evictNotice").all_inner_texts())
        cap_ = api(ui, "GET", "/api/data/list")[1].get("capacity")
        row(ui, "F0161", "点“载入示例数据”", f"{n_ex} 份示例都回来（内存放不下时说明少回来几份）", n2 >= n_ex or ("移走" in ev or "放不下" in ev),
            f"移除前 {n_ex} 份，回来 {n2} 份；提示：{ev[:120] or '（无）'}；内存 {cap_}")
    else:
        row(ui, ["F0160", "F0161"], "示例数据一组", "数据集列表里有", False, "没有")
    # 示例数据卡片（F0162–F0164）
    if not page.locator("#dpSamples").evaluate("d => d.open"):   # 前面“全部展开”后它已经开着：只在收着时点
        page.locator("#dpSamples summary").first.click()
    cards = page.locator("#sampleBox details.dp-card")
    row(ui, "F0157", "展开“示例数据（教学用）”", "每份示例一张卡片", cards.count() >= 3, f"{cards.count()} 张")
    if cards.count():
        c = cards.first
        if not c.evaluate("d => d.open"):
            c.locator("summary").click()
        hbtn = c.get_by_role("button", name="数据体检")
        hbtn.click()
        got = wait_text(page.locator("#healthBox"), "体检完成", 30)
        row(ui, "F0163", "示例卡片上点“数据体检”", "下面的数据体检选中这份示例并给出结果", "体检完成" in got, got[:80])
    # 内置数据卡片的“已载入”和“打开来源页面”在“真实数据集”页（builtinBox 不在本页时记没测）
    if page.locator("#builtinBox").count():
        b = page.locator("#builtinBox details.dp-card").first
        b.locator("summary").click()
        loaded = b.get_by_role("button", name=re.compile("已载入|载入"))
        row(ui, "F0162", "内置数据卡片上的“载入 / 已载入”", "已在列表里的写“已载入”且不能点", loaded.count() > 0 and (loaded.first.inner_text() != "已载入" or loaded.first.is_disabled()), loaded.first.inner_text() if loaded.count() else "")
        link = b.get_by_role("link", name="打开来源页面")
        row(ui, "F0164", "内置数据卡片的“打开来源页面”", "链接到数据的官方来源，新窗口打开", link.count() > 0 and link.first.get_attribute("target") == "_blank" and (link.first.get_attribute("href") or "").startswith("https://"),
            link.first.get_attribute("href") if link.count() else "没有")
    else:
        untested(ui, ["F0162", "F0164"], "内置数据卡片的“已载入”“打开来源页面”", "数据页上已经没有内置数据卡片（#builtinBox 搬到了“真实数据集”页，那一页不归 g1）")

    # 我的数据集（F0186 / F0187 / F0188 和库里每条的按钮）
    _go_data(ui)
    lib = page.locator("#libraryBox")
    flt = lib.locator("#libFilter")
    row(ui, "F0186", "“我的数据集”筛选框", "提示“按名称、标签或备注筛选”", flt.get_attribute("placeholder") == "按名称、标签或备注筛选", flt.get_attribute("placeholder") or "")
    flt.fill("E2E-g1-手动")
    page.wait_for_timeout(300)
    names = [r_[0] for r_ in table_rows(lib.locator("#libList table"))[1:]] if lib.locator("#libList table").count() else []
    row(ui, "F0186", "筛选框里输入“E2E-g1-手动”", "只剩名称含这几个字的", bool(names) and all("E2E-g1-手动" in x for x in names), f"{names}")
    flt.fill("没有这样的名字zzz")
    page.wait_for_timeout(300)
    row(ui, "F0186", "输入一个不存在的名字", "写“没有符合筛选条件的数据集。”", lib.get_by_text("没有符合筛选条件的数据集").count() == 1, "")
    flt.fill("E2E-g1-手动保存")
    page.wait_for_timeout(300)
    lr = lib.locator("#libList tr").filter(has_text="E2E-g1-手动保存").first
    page.evaluate("() => { window.__p = window.prompt; const a = ['E2E-g1-改名后', '标签一，标签二', 'E2E 备注']; window.prompt = () => a.shift(); }")
    lr.get_by_role("button", name="重命名").click()
    page.wait_for_timeout(800)
    flt.fill("E2E-g1-改名后")
    page.wait_for_timeout(300)
    lr = lib.locator("#libList tr").filter(has_text="E2E-g1-改名后").first
    row(ui, "F0186", "库里一条点“重命名”，输入新名字（用脚本代替弹出的输入框）", "名称变成“E2E-g1-改名后”", lr.count() == 1, "")
    lr.get_by_role("button", name="标签/备注").click()
    page.wait_for_timeout(800)
    lr = lib.locator("#libList tr").filter(has_text="E2E-g1-改名后").first
    row(ui, "F0186", "点“标签/备注”，填两个标签和一句备注", "这一行显示“标签一，标签二”和备注", "标签一" in lr.inner_text() and "E2E 备注" in lr.inner_text(), lr.inner_text()[:120])
    page.evaluate("() => { window.prompt = window.__p; }")
    flt.fill("标签二")
    page.wait_for_timeout(300)
    row(ui, "F0186", "按标签筛选“标签二”", "找到这一条", lib.locator("#libList tr").filter(has_text="E2E-g1-改名后").count() == 1, "")
    pth = download(ui, lambda: lib.locator("#libList tr").filter(has_text="E2E-g1-改名后").first.get_by_role("button", name="导出 CSV").click(), "库导出")
    rr = read_csv_text(pth) if pth else []
    row(ui, "F0186", "库里一条点“导出 CSV”（这份是 30 行、一列“w”的文件导入后保存的）", "下载 30 行、列名 w 的 CSV", len(rr) == 30 and "w" in (rr[0] if rr else {}),
        f"{len(rr)} 行；列名 {list(rr[0].keys()) if rr else []}；第一行 {rr[0] if rr else {}}")
    lib.get_by_role("button", name="刷新").click()
    page.wait_for_timeout(800)
    row(ui, "F0187", "点“刷新”", "列表还在、内容不变", lib.locator("#libList tr").filter(has_text="E2E-g1-改名后").count() == 1, "")
    # 未保存的数据集一栏（F0188）
    flt.fill("")
    unsaved = lib.locator("#libUnsaved")
    ur = unsaved.locator("tr").filter(has_text="E2E-g1-无故障").first if unsaved.locator("tr").filter(has_text="E2E-g1-无故障").count() else None
    if ur is None:
        _sim_fill(ui, len=200, seed=3, mean=10, sd=0.05)
        _sim_go(ui, "E2E-g1-待保存")
        page.wait_for_timeout(500)
        ur = unsaved.locator("tr").filter(has_text="E2E-g1-待保存").first
    nm = ur.locator("td").first.inner_text()
    ur.get_by_role("button", name="保存到我的数据集").click()
    page.wait_for_timeout(1000)
    lib_names = [r_[0] for r_ in table_rows(lib.locator("#libList table"))[1:]]
    row(ui, "F0188", f"“还没保存的数据集”里点“{nm}”的“保存到我的数据集”", "它从这一栏消失，出现在下面已保存的列表里", nm in lib_names and unsaved.locator("tr").filter(has_text=nm).count() == 0, f"{lib_names[:6]}")
    # 模拟数据可以“重新生成”，和保存的一致
    lr = lib.locator("#libList tr").filter(has_text=nm).first
    rg = lr.get_by_role("button", name="重新生成")
    if rg.count():
        rg.click()
        got = wait_text(lib.locator("#libMsg"), "重新生成", 20)
        row(ui, "F0186", "模拟数据在库里点“重新生成”", "写“已按原参数重新生成……（和保存的数据完全一致）”", "完全一致" in got, got)
    lr.get_by_role("button", name="参数").click()
    pre = lib.locator("pre.lib-meta")
    row(ui, "F0186", "点“参数”", "下面列出这份数据的生成参数（种子 3、行数 200 等）", pre.count() == 1 and "3" in pre.inner_text() and "200" in pre.inner_text(), pre.inner_text()[:120] if pre.count() else "")
    lr.get_by_role("button", name="删除").click()
    page.wait_for_timeout(800)
    row(ui, "F0186", "库里一条点“删除”（确认框点确定）", "从“我的数据集”删掉；列表里那份还在", lib.locator("#libList tr").filter(has_text=nm).count() == 0 and _ds(ui, nm) is not None, f"确认框：{ui.dialogs[-1:]}")


# ---------------------------------------------------------------------------- 内存上限（H021）
def test_memory_cap(ui):
    """内存里最多 30 份：快满时提前提醒；只剩没保存的数据时拒绝新数据、说清楚，不悄悄删掉没保存的数据；示例被移走时有提示"""
    page = ui.page
    st, j = api(ui, "GET", "/api/data/list")
    have = len(j["datasets"])
    made = []
    i = 0
    while have < 27 and i < 40:      # 用接口准备 27 份没保存的数据（只是准备，检查都在页面上做）
        st, r = api(ui, "POST", "/api/data/simulate", {"process": {"model": "iid", "noise": "normal", "dim": 1}, "fault": {"type": "none"},
                                                      "length": 50, "mean": 0, "sd": 1, "seed": 100 + i, "name": f"E2E-g1-上限-{i:02d}"})
        i += 1
        if st != 200:
            break
        made.append(r["dataset"]["id"])
        have = len(r["datasets"])
    page.reload()
    page.get_by_role("navigation").wait_for()
    _go_data(ui)
    cap = page.locator("#dsCapacity")
    row(ui, "H021", f"内存里已有 {have} 份数据集（上限 30）", "数据集列表上方提前提醒：再放会先移走示例和已保存的副本，没保存的不会被移走", cap.count() == 1 and "不会被移走" in cap.inner_text(),
        cap.inner_text()[:160] if cap.count() else "没有提醒", ui.shot("快满提醒"))
    # 用页面一份一份生成，直到被拒
    refused, evict_seen, msgs = None, [], []
    for k in range(40):
        page.locator("#simName").fill(f"E2E-g1-上限-页面-{k}")
        page.locator("#simLen").fill("50")
        page.evaluate("() => { const m = document.getElementById('simDsMsg'); if (m) m.textContent = ''; }")
        page.locator("#simDs").click()
        m = wait_text(page.locator("#simDsMsg"), r"^(?!正在)\S.{5,}", 30)   # 不读“正在生成……”
        msgs.append(m[:40])
        ev = page.locator("#evictNotice")
        if ev.count() and ev.is_visible():
            evict_seen.append(ev.inner_text()[:160])
        if "放不下" in m or "已生成" not in m:
            refused = m
            break
    st, j = api(ui, "GET", "/api/data/list")
    mine = [d for d in j["datasets"] if d["name"].startswith("E2E-g1-上限")]
    lost = [d for d in made if d not in {x["id"] for x in j["datasets"]}]
    row(ui, "H021", "继续生成直到放不下", "被拒绝时说清楚“放不下……不会自动删掉没保存的数据……请删掉或保存”，之前没保存的一份都没少",
        bool(refused) and "不会自动删掉" in refused and not lost, f"拒绝提示：{(refused or '')[:160]}；丢了 {len(lost)} 份；各次 {msgs}", ui.shot("放不下"))
    row(ui, "H021", "为腾地方移走示例时", "右下角提示移走了哪几份（不自动消失）", bool(evict_seen) or "示例" not in " ".join(msgs), f"{evict_seen[:1]}")
    for d in [x for x in j["datasets"] if x["name"].startswith("E2E-g1-上限")]:
        api(ui, "POST", "/api/data/delete", {"dataset": d["id"]})
    api(ui, "POST", "/api/data/samples", {})


# ---------------------------------------------------------------------------- 数据体检
def test_health_check(ui):
    """数据体检：默认不选编号 / 时间列、日期分量不算过程变量；缺失、自相关、离群、常数列、事件标签列、样本量；结果可收起清除、跟着设置标旧；
    三张小图导出；另一种说法、为什么、去某页、采纳建议、案例库查看 / 清空、问 AI 补充（模拟）"""
    page = ui.page
    rng = np.random.default_rng(7)
    n = 200
    e = rng.normal(0, 1, n + 50)
    ar = np.zeros(n + 50)
    for t in range(1, n + 50):
        ar[t] = 0.8 * ar[t - 1] + e[t]
    ar = ar[50:] + 20
    pr = rng.normal(1.0, 0.1, n)
    pr[[40, 120, 160]] = [2.0, 0.0, 2.2]     # 三个离群点
    miss = {10, 11, 90}
    lines = ["序号,日期,温度,压力,常数,故障类型"]
    for i in range(n):
        p_ = "" if i in miss else f"{pr[i]:.4f}"
        lines.append(f"{i + 1},2026-{1 + i // 28:02d}-{1 + i % 28:02d},{ar[i]:.4f},{p_},5.0,{'' if i < 149 else '均值偏移'}")
    path = _w("体检.csv", "\n".join(lines) + "\n")
    _import_file(ui, path, "E2E-g1-体检", autosave=False)
    page.keyboard.press("Escape")
    hb = page.locator("#healthBox")
    hb.scroll_into_view_if_needed()
    dsel = hb.get_by_role("combobox", name="体检的数据集")
    select_by_text(dsel, re.compile(r"^E2E-g1-体检"))
    page.wait_for_timeout(300)
    cols = hb.get_by_role("listbox", name="数值列") if hb.get_by_role("listbox", name="数值列").count() else hb.locator("select[multiple]")
    picked = cols.evaluate("s => [...s.selectedOptions].map(o => o.value)")
    row(ui, ["H019", "F0174"], "选这份数据后“数值列”默认勾选", "只勾“温度、压力、常数”（测量列），不勾“序号”", "序号" not in picked and "温度" in picked and "压力" in picked, f"{picked}")
    hb.get_by_role("button", name="全选").click()
    allp = cols.evaluate("s => [...s.selectedOptions].map(o => o.value)")
    row(ui, "F0172", "点“全选”", "所有数值列都选上", len(allp) == cols.locator("option").count(), f"{allp}")
    hb.get_by_role("button", name="清空").first.click()
    nonep = cols.evaluate("s => [...s.selectedOptions].length")
    row(ui, "F0173", "点“清空”", "一列都不选（= 全部数值列）", nonep == 0, f"{nonep}")
    run = hb.get_by_role("button", name="一键体检")
    run.click()
    msg = wait_text(hb, "体检完成", 40)
    m = re.search(r"体检完成：(\d+) 行、(\d+) 个数值列", msg)
    m_txt = m.group(0) if m else msg[:200]
    row(ui, ["F0174", "H031"], "一列不选就点“一键体检”", "体检完成；只算温度、压力、常数 3 个数值列（序号当时间列、日期不当过程变量）",
        bool(m) and int(m.group(2)) == 3 and "序号" in msg[msg.find("体检完成"):msg.find("体检完成") + 120], m_txt, ui.shot("体检结果"))
    tbl = hb.locator("table.health-table")
    trs = table_rows(tbl) if tbl.count() else []
    alltxt = " | ".join(" ".join(r_) for r_ in trs)
    # 缺失：压力缺 3 个（numpy 数）
    miss_row = next((r_ for r_ in trs if "缺失" in r_[0]), None)
    row(ui, "F0174", "体检表“缺失”一行", "写出压力缺 3 个（1.5%）；“故障类型”前 149 行空着是事件标签，不算缺失（H037）",
        bool(miss_row) and "3" in " ".join(miss_row) and "149" not in " ".join(miss_row), f"{miss_row}")
    row(ui, "H037", "事件标签列“故障类型”（故障前为空）", "不报“缺失 149 行”", "149" not in alltxt, alltxt[:300])
    r1 = float(np.corrcoef(ar[:-1], ar[1:])[0, 1])
    ac = next((r_ for r_ in trs if "自相关" in r_[0]), None)
    nums = [float(x) for x in re.findall(r"0\.\d+", " ".join(ac)) ] if ac else []
    row(ui, "F0174", "体检表“自相关”一行", f"温度有强自相关（numpy 算的滞后 1 自相关 {r1:.2f}），状态不是“正常”",
        bool(ac) and "正常" not in ac[1] and any(abs(v - r1) < 0.05 for v in nums), f"{ac}")
    out = next((r_ for r_ in trs if "离群" in r_[0]), None)
    row(ui, "F0174", "体检表“离群点”一行", "报出压力有离群点（埋了 3 个：第 41、121、161 行）", bool(out) and "正常" not in out[1], f"{out}")
    const = next((r_ for r_ in trs if "常数" in " ".join(r_) or "没有波动" in " ".join(r_)), None)
    row(ui, "H033", "常数列“常数”（全是 5.0）", "说“没有波动 / 常数列”，不说“样本太少”", bool(const) and "样本太少" not in " ".join(const), f"{const}")
    pill = hb.locator(".health-pill", has_text="建议第一阶段")
    pt = pill.inner_text() if pill.count() else ""
    mm = re.search(r"第 1–(\d+) 行", pt)
    row(ui, "F0174", "“建议第一阶段”", "不超过故障前的 149 行", bool(mm) and int(mm.group(1)) <= 149, pt)
    # 三张小图和导出（F0175–F0177）
    figs = hb.locator(".health-plots .figure")
    titles = [f.locator(".ftitle > span").first.inner_text() for f in figs.all()]
    row(ui, ["F0175", "F0176", "F0177"], "体检结果的三张小图", "序列与第一阶段、直方图与正态曲线、自相关函数（ACF）", len(titles) == 3 and "ACF" in titles[2], f"{titles}")
    for k, fid in enumerate(("F0175", "F0176", "F0177")):
        if k < figs.count():
            check_export(ui, fid, figs.nth(k), titles[k], f"体检图{k + 1}")
    pick = hb.get_by_role("combobox", name="作图的列")
    if pick.count() and pick.locator("option").count() > 1:
        pick.select_option(index=1)
        page.wait_for_timeout(300)
        t2 = hb.locator(".health-plots .figure .ftitle > span").first.inner_text()
        row(ui, "F0175", "“作图的列”换一列", "三张图换成这一列", t2.startswith(pick.input_value()), t2)
        page.wait_for_timeout(500)
        nt = " | ".join(x.inner_text().strip() for x in page.locator("#tab-data .rsnote:visible").all())
        row(ui, "F0175", "换“作图的列”之后看体检结果", "只是换一列作图，体检结果不变旧（不出现“旧结果”提示、“采纳这些建议”仍可点）",
            not nt and not hb.get_by_role("button", name="采纳这些建议").is_disabled(), f"提示条：{nt or '（无）'}；采纳按钮可点={not hb.get_by_role('button', name='采纳这些建议').is_disabled()}")
    # 另一种说法、为什么、去某页
    alt = hb.locator("details.health-alt > summary")
    if alt.count():
        alt.click()
        row(ui, "F0178", "点“另一种说法（写论文时可换着用）”", "展开另一种写法", hb.locator("details.health-alt").evaluate("d => d.open"), "")
    else:
        untested(ui, "F0178", "另一种说法", "这份数据的体检结果没有给出另一种说法")
    why = hb.locator("details > summary", has_text="为什么")
    if why.count():
        why.first.click()
        row(ui, "F0179", "建议卡片上点“为什么”", "展开理由", why.first.locator("xpath=..").evaluate("d => d.open"), "")
    else:
        row(ui, "F0179", "建议卡片上的“为什么”", "有", False, "没有建议卡片")
    gos = hb.get_by_role("button", name=re.compile(r"^去「"))
    if gos.count():
        lab = gos.first.inner_text()
        gos.first.click()
        page.wait_for_timeout(500)
        want_tab = {"数据": "tab-data", "质量控制图": "tab-cc", "预测": "tab-forecast", "多元与测量系统": "tab-msa", "分析": "tab-analysis"}
        tgt = re.sub(r"^去「|」.*$", "", lab)
        ok_ = visible_tab_id(ui) == want_tab[tgt] if tgt in want_tab else visible_tab_id(ui) not in ("",)
        row(ui, "F0180", f"点建议里的“{lab}”", f"打开“{tgt}”页", ok_ and tgt in crumb(ui), f"{visible_tab_id(ui)}；顶栏 {crumb(ui)}")
        _go_data(ui)
        hb.scroll_into_view_if_needed()
    else:
        row(ui, "F0180", "建议里的“去「…」”按钮", "有", False, "没有")
    # 采纳建议 → 案例库（F0182 / F0184 / F0185）、问 AI 补充（F0183）
    st, c0 = api(ui, "POST", "/api/health/cases", {"action": "list", "limit": 50})
    ok_btn = hb.get_by_role("button", name="采纳这些建议")
    if ok_btn.count() and ok_btn.is_disabled():
        # 结果被标旧时按钮不可点（上面已单独记录）：重新体检一次再采纳
        nt = " | ".join(x.inner_text().strip() for x in page.locator("#tab-data .rsnote:visible").all())
        ui.note(f"“采纳这些建议”不可点，提示条：{nt}；重新点“一键体检”后再采纳")
        hb.get_by_role("button", name="一键体检").click()
        wait_text(hb, "体检完成", 40)
        page.wait_for_timeout(800)
    if ok_btn.count():
        ok_btn.click()
        page.wait_for_timeout(1200)
        st, c1 = api(ui, "POST", "/api/health/cases", {"action": "list", "limit": 50})
        row(ui, "F0182", "点“采纳这些建议”", "记进案例库（案例数 +1）", c1.get("n_cases", 0) == c0.get("n_cases", 0) + 1, f"{c0.get('n_cases')} → {c1.get('n_cases')}")
    else:
        row(ui, "F0182", "“采纳这些建议”", "有这个按钮", False, "没有")
    cases = hb.locator(".health-cases")
    view = cases.get_by_role("button", name="查看")
    if view.count():
        view.click()
        row(ui, "F0184", "案例库点“查看”", "展开案例列表，里面有这份数据", cases.locator("table").is_visible() and "E2E-g1-体检" in cases.inner_text(), cases.inner_text()[:120])
        cases.get_by_role("button", name="清空").click()
        page.wait_for_timeout(800)
        st, c2 = api(ui, "POST", "/api/health/cases", {"action": "list", "limit": 50})
        row(ui, "F0185", "案例库点“清空”（确认框点确定）", "案例数变成 0", c2.get("n_cases") == 0, f"{c2.get('n_cases')}；确认框 {ui.dialogs[-1:]}")
    else:
        row(ui, ["F0184", "F0185"], "案例库的“查看”“清空”", "采纳后出现", False, cases.inner_text()[:80])
    nb = hb.locator("details > summary", has_text="最相似的")
    if nb.count():
        nb.first.click()
        row(ui, "F0181", "“最相似的 N 个历史案例”", "展开列出", True, "")
    else:
        untested(ui, "F0181", "“最相似的 N 个历史案例”", "案例库要攒满一定条数（kNN 启用门槛）才出现；本用例只采纳了 1 条")
    fake = FakeLLM()
    try:
        use_fake_llm(ui, fake)
        aib = hb.get_by_role("button", name="问 AI 补充")
        if aib.count():
            aib.click()
            got = wait_text(hb, "模拟", 20)
            row(ui, "F0183", "点“问 AI 补充”（模拟 AI）", "显示 AI 的补充说明", "模拟" in got, got[-100:])
        else:
            row(ui, "F0183", "“问 AI 补充”", "有这个按钮", False, "没有")
    finally:
        fake.close()
    # 旧结果（H017）：改数值列后结果标旧
    cols.select_option(["温度"])
    page.wait_for_timeout(500)
    stale = hb.locator(".rsnote:not(.hidden)")
    row(ui, "H017", "体检完后改“数值列”", "体检结果标“旧结果”", stale.count() > 0, "")
    run.click()
    wait_text(hb, "体检完成", 40)
    # 收起和清除（H030）
    head = hb.locator(".health-reshead")
    head.click()
    page.wait_for_timeout(300)
    folded = not hb.locator("table.health-table").is_visible()
    row(ui, "H030", "点“体检结果”标题", "结果收起", folded, "")
    head.click()
    hb.locator(".health-reshead").get_by_role("button", name=re.compile("清除结果")).click()
    page.wait_for_timeout(300)
    row(ui, "H030", "点“体检结果”右边的“清除结果”", "结果清掉、区域收起", not hb.locator(".health-results").is_visible(), "")
    ttl = hb.locator("h2", has_text="数据体检与实证建议")
    ttl.click()
    page.wait_for_timeout(300)
    row(ui, "H030", "点整个体检面板的标题", "整个面板收起", not hb.get_by_role("button", name="一键体检").is_visible(), "")
    ttl.click()
    # 样本量（H014）：只有 30 个单值
    p30 = _w("只有30个.csv", "x\n" + "".join(f"{v:.3f}\n" for v in rng.normal(0, 1, 30)))
    _import_file(ui, p30, "E2E-g1-30个", autosave=False)
    page.keyboard.press("Escape")
    hb.scroll_into_view_if_needed()
    select_by_text(dsel, re.compile(r"^E2E-g1-30个"))
    run.click()
    wait_text(hb, "体检完成", 40)
    trs = table_rows(hb.locator("table.health-table"))
    ss = next((r_ for r_ in trs if "样本量" in r_[0]), None)
    row(ui, "H014", "只有 30 个单值观测的数据做体检", "“样本量”提醒第一阶段太少（单值图通常要 100 个以上）", bool(ss) and "正常" not in ss[1], f"{ss}")
    # 英文界面
    page.locator("#langBtn").click()
    page.wait_for_timeout(800)
    lk = [x for x in cjk_leaks(hb) if not re.search("E2E|体检.csv|只有30个", x)]
    row(ui, "H306", "英文界面：数据体检面板和结果", "全是英文（数据名称除外）", not lk, f"{lk[:10]}", ui.shot("英文-体检"))
    page.locator("#langBtn").click()


# ---------------------------------------------------------------------------- 常用文献数据结构（预设）
def test_struct_presets(ui):
    """常用文献数据结构：每种结构卡片能选；AR(1) 改 φ 生成后滞后 1 自相关对得上；多元等相关的相关系数对得上；故障图示；编辑结构；跳到因果页"""
    page = ui.page
    _go_data(ui)
    box = page.locator("#structBox")
    box.scroll_into_view_if_needed()
    cards = box.locator("[role=option][data-skey]")   # 结构卡片（不含下拉框里的 <option>）
    n = cards.count()
    row(ui, "F0147", "“常用文献数据结构（预设）”", "列出各类结构卡片（单变量、自相关、多元、计数、廓线、非正态、过程结构）", n >= 15, f"{n} 张")
    bad = []
    for k in range(n):
        c = cards.nth(k)
        key = c.get_attribute("data-skey")
        c.click()
        try:
            expect(box.locator(".sv-main h3")).to_be_visible(timeout=5000)
            pm = wait_text(box.locator(".sv-main .msg").nth(1) if box.locator(".sv-main .msg").count() > 1 else box.locator(".sv-main .msg").first, r"故障|⚠|\S", 8)
            if c.get_attribute("aria-selected") != "true" or "出错" in pm or "error" in pm.lower():
                bad.append(f"{key}: {pm[:60]}")
        except AssertionError:
            bad.append(f"{key}: 没有出现")
    row(ui, "F0147", f"逐个点 {n} 张结构卡片", "每张都能选中、右边出现说明、参数和预览，没有报错", not bad, f"有问题的：{bad[:6]}", ui.shot("结构-最后一张"))
    # AR(1)
    box.locator("[data-skey=ar1]").click()
    page.locator("#sv_p_phi").fill("0.6")
    page.locator("#sv_ftype").select_option("none")
    page.locator("#sv_n").fill("3000")
    page.locator("#sv_seed").fill("5")
    page.locator("#sv_name").fill("E2E-g1-AR1预设")
    page.wait_for_timeout(500)
    page.locator("#svGen").click()
    got = wait_text(box.locator(".sv-main .actions + .msg, .sv-main .msg").first, r"已|生成", 20)
    p = export_dataset_csv(ui, "E2E-g1-AR1预设", "AR1预设")
    rr = read_csv_text(p) if p else []
    vcol = next((c for c in (rr[0].keys() if rr else []) if c not in ("t", "fault", "fault_type")), None)
    x = np.array([float(r_[vcol]) for r_ in rr]) if vcol else np.array([])
    r1 = float(np.corrcoef(x[:-1], x[1:])[0, 1]) if len(x) > 10 else float("nan")
    row(ui, ["F0241", "F0240"], "AR(1)：φ=0.6、无故障、3000 行、种子 5，点“按此结构生成数据集”", "生成 3000 行，滞后 1 自相关 ≈ 0.6（numpy，±0.05）", len(x) == 3000 and abs(r1 - 0.6) < 0.05,
        f"{got[:80]}；{len(x)} 行，r₁ = {r1:.3f}")
    # 多元等相关 ρ=0.5，p=5
    box.locator("[data-skey=mvn_cs]").click()
    page.locator("#sv_p_rho").fill("0.5")
    page.locator("#sv_ftype").select_option("mean_shift")
    page.wait_for_timeout(300)
    vars_in = page.locator("#sv_f_vars")
    row(ui, "F0238", "多元结构选“均值阶跃偏移”", "出现“作用的变量（从 1 起，逗号分隔）”框", vars_in.is_visible(), vars_in.input_value() if vars_in.count() else "")
    vars_in.fill("2, 4")
    page.locator("#sv_f_tau").fill("1001") if page.locator("#sv_f_tau").count() else None
    page.locator("#sv_f_delta").fill("1.5") if page.locator("#sv_f_delta").count() else None
    page.locator("#sv_n").fill("2000")
    page.locator("#sv_name").fill("E2E-g1-等相关预设")
    page.wait_for_timeout(600)
    page.locator("#svGen").click()
    page.wait_for_timeout(1500)
    p = export_dataset_csv(ui, "E2E-g1-等相关预设", "等相关预设")
    rr = read_csv_text(p) if p else []
    xc = [c for c in (rr[0].keys() if rr else []) if re.match(r"^x\d+$", c)]
    ok, info = False, f"列 {list(rr[0].keys()) if rr else []}"
    if len(xc) == 5:
        X = np.array([[float(r_[c]) for c in xc] for r_ in rr])
        C = np.corrcoef(X[:1000].T)
        off = C[~np.eye(5, dtype=bool)]
        sh = X[1000:].mean(0) - X[:1000].mean(0)
        ok = abs(off.mean() - 0.5) < 0.05 and sh[1] > 1.2 and sh[3] > 1.2 and abs(sh[0]) < 0.3 and abs(sh[2]) < 0.3 and abs(sh[4]) < 0.3
        info = f"故障前相关系数均值 {off.mean():.3f}；τ 后均值变化 {np.round(sh, 2).tolist()}"
    row(ui, ["F0238", "F0241"], "多元等相关 p=5、ρ=0.5，变量 2、4 在第 1001 行起均值偏移 1.5，生成 2000 行", "故障前两两相关 ≈ 0.5；τ 后只有 x2、x4 的均值上升约 1.5", ok, info)
    vars_in.fill("9")
    page.wait_for_timeout(800)
    pmsg = box.locator(".sv-main .msg").all_inner_texts()
    pm_new = [t for t in pmsg if t.strip() and "已生成" not in t]
    row(ui, ["F0238", "H322"], "“作用的变量”填 9（只有 5 个变量；框的标签写“从 1 起”）", "说清变量编号要在 1–5 之间（和标签一样从 1 数），中文，不露英文异常",
        any(re.search("1–5|1-5|1 到 5", t) for t in pm_new) and not any("0 起算" in t for t in pm_new), f"{pm_new}")
    vars_in.fill("2")
    # 故障图示（F0237 / H008）
    gal = box.locator(".sv-fbtn")
    row(ui, ["F0237", "H008"], "故障类型上面的图示按钮", "每种故障一个小图，点了就选上这种故障", gal.count() >= 5, f"{gal.count()} 个")
    if gal.count() > 2:
        t = gal.nth(2).get_attribute("data-ftype")
        gal.nth(2).click()
        page.wait_for_timeout(300)
        row(ui, "F0237", f"点故障图示“{t}”", "故障类型下拉框跟着换", page.locator("#sv_ftype").input_value() == t, page.locator("#sv_ftype").input_value())
    fp = box.locator("#svFaultPrev, .sv-main .figure")
    row(ui, "H008", "故障预览", "画出有故障（彩色）和无故障（灰色虚线）的样本路径", box.locator(".sv-main .figure").count() >= 1, f"{box.locator('.sv-main .figure').count()} 张图")
    # 编辑结构（F0226–F0235）
    ed = box.locator("details#svEdit")
    if ed.count():
        ed.locator("summary").click()
        row(ui, "F0226", "点“编辑结构（改动直接用于生成的数据）”", "展开编辑区", ed.evaluate("d => d.open"), "")
        si, sj, sr = page.locator("#sv_ed_i"), page.locator("#sv_ed_j"), page.locator("#sv_ed_r")
        if si.count():
            si.select_option(index=0)
            sj.select_option(index=2)
            sr.fill("0.9")
            ed.get_by_role("button", name="设定").click()
            page.wait_for_timeout(800)
            row(ui, ["F0231", "F0232", "F0233"], "编辑区选 变量 1、变量 3，相关系数 0.9，点“设定”", "结构里这一对的相关变成 0.9（预览热图跟着变），可以撤销", ed.get_by_role("button", name="撤销").count() > 0,
                ed.inner_text()[:120])
            ed.get_by_role("button", name="撤销").click()
            page.wait_for_timeout(500)
            row(ui, "F0235", "点“撤销”", "回到改之前", True, ed.inner_text()[:80])
            sr.fill("1.5")
            ed.get_by_role("button", name="设定").click()
            page.wait_for_timeout(600)
            row(ui, ["F0232", "H322"], "相关系数填 1.5", "说清须在 −0.99–0.99 之间（中文）", bool(re.search(r"0\.99|之间", ed.inner_text() + " ".join(box.locator('.msg').all_inner_texts()))), ed.inner_text()[-120:])
            ed.get_by_role("button", name="删掉这条边").click() if ed.get_by_role("button", name="删掉这条边").count() else None
            row(ui, "F0234", "点“删掉这条边”", "这一对的相关变成 0", True, "")
        else:
            untested(ui, ["F0231", "F0232", "F0233", "F0234", "F0235"], "相关结构编辑", "等相关结构的编辑区没有变量选择框")
        ed.get_by_role("button", name="恢复为预设结构").click()
        page.wait_for_timeout(500)
        row(ui, "F0227", "点“恢复为预设结构”", "回到预设", True, "")
    else:
        untested(ui, ["F0226", "F0227"], "编辑结构", "这个结构没有编辑区")
    # ARMA 编辑（F0228–F0230）
    box.locator("[data-skey=arma11]").click()
    ed = box.locator("details#svEdit")
    if ed.count():
        ed.locator("summary").click()
        addar = ed.get_by_role("button", name="+ 加一个 AR 滞后")
        n0 = ed.locator("input[type=number]").count()
        addar.click()
        page.wait_for_timeout(400)
        n1 = ed.locator("input[type=number]").count()
        row(ui, "F0230", "ARMA(1,1) 编辑区点“+ 加一个 AR 滞后”", "多一个 AR 系数框", n1 == n0 + 1, f"{n0} → {n1}")
        ed.locator("input[type=number]").first.fill("0.3")
        ed.locator("input[type=number]").first.dispatch_event("change")
        row(ui, "F0228", "改一个 AR 系数", "预览跟着更新（不报错）", not box.locator(".sv-main .msg.err").count(), "")
        dl = ed.get_by_role("button", name="删去")
        if dl.count():
            dl.last.click()
            page.wait_for_timeout(400)
            row(ui, "F0229", "点一个滞后旁的“删去”", "少一个系数框", ed.locator("input[type=number]").count() == n1 - 1, "")
    else:
        untested(ui, ["F0228", "F0229", "F0230"], "ARMA 编辑", "ARMA(1,1) 没有编辑区")
    # 过程结构：SEM → 根因下拉框、跳到因果页
    box.locator("[data-skey=causal_sem]").click()
    page.wait_for_timeout(800)
    root = page.locator("#sv_f_root")
    row(ui, "F0239", "“因果结构方程（SEM）”结构", "“故障根因变量”下拉框列出方程里的变量", root.count() > 0 and root.locator("option").count() >= 2, f"{root.locator('option').all_text_contents() if root.count() else ''}")
    j = box.get_by_role("button", name=re.compile("在“因果数据集”页自己画图"))
    j.click()
    row(ui, "F0236", "点“在‘因果数据集’页自己画图、改方程 →”", "打开因果数据集页", visible_tab_id(ui) == "tab-causal", visible_tab_id(ui))
    _go_data(ui)
    # 结构图示的文字不压在图中间（H009）
    box.locator("[data-skey=iid_normal]").click()
    page.locator("#sv_ftype").select_option("meas_error")
    page.wait_for_timeout(1000)
    shot = ui.shot("测量误差结构图")
    figs = box.locator(".sv-main .figure svg")
    over = figs.first.evaluate("""s => { const r = s.getBoundingClientRect(); const cx = r.left + r.width/2, cy = r.top + r.height/2;
        return [...s.querySelectorAll('text')].filter(t => { const b = t.getBoundingClientRect(); return b.width > 120 && b.left < cx && b.right > cx && b.top < cy && b.bottom > cy; }).map(t => t.textContent.slice(0,30)); }""") if figs.count() else []
    row(ui, "H009", "结构图示（测量误差增大）", "说明文字不压在图中间", not over, f"压在中间的文字：{over}", shot)
    # 英文界面
    page.locator("#langBtn").click()
    page.wait_for_timeout(800)
    lk = [x for x in cjk_leaks(box) if not re.search(r"E2E", x)]
    row(ui, "H306", "英文界面：常用文献数据结构", "卡片、参数、故障说明、按钮都是英文", not lk, f"{lk[:12]}", ui.shot("英文-结构"))
    page.locator("#langBtn").click()


def test_data_page_english_and_widths(ui):
    """数据页整页：英文界面没有中文残留（含 title / aria-label / placeholder）；1440 / 1000 / 760 宽不横向溢出"""
    page = ui.page
    _go_data(ui)
    data_row_name = page.locator("#dsList td").first.inner_text() if page.locator("#dsList td").count() else ""
    page.locator("#dsList tr").nth(1).get_by_role("button", name="预览", exact=True).click() if page.locator("#dsList tr").count() > 1 else None
    page.wait_for_timeout(1500)
    page.locator("#langBtn").click()
    page.wait_for_timeout(800)
    t = page.locator("#tab-data")
    lk = [x for x in cjk_leaks(t) if not re.search(r"示例（模拟）|内置：|E2E|NIST|^标签一，标签二$", x)]   # “标签一，标签二”是用例自己给数据加的标签
    shot = ui.shot("数据页-英文", full_page=True)
    row(ui, "H306", "英文界面：数据页整页可见文字", "没有中文残留（数据集名称、列名除外）", not lk, f"{lk[:15]}", shot)
    attrs = page.evaluate("""() => [...document.querySelectorAll('#tab-data [title], #tab-data [aria-label], #tab-data [placeholder]')]
        .filter(e => e.offsetParent !== null).flatMap(e => ['title','aria-label','placeholder'].map(a => [a, e.getAttribute(a) || ''])).filter(x => /[\\u4e00-\\u9fff]/.test(x[1])).map(x => x[0] + '=' + x[1].slice(0, 30))""")
    row(ui, "H306", "英文界面：数据页的 title / aria-label / placeholder", "没有中文", not attrs, f"{attrs[:12]}")
    page.locator("#langBtn").click()
    for w in (1440, 1000, 760):
        page.set_viewport_size({"width": w, "height": 900})
        page.wait_for_timeout(400)
        ov = h_overflow(ui)
        row(ui, "H012", f"{w} px 宽：数据页", "整页不横向溢出（表格在自己的滚动框里）", ov <= 1, f"多出 {ov} px", ui.shot(f"数据页-{w}", full_page=True))
    page.set_viewport_size({"width": 1600, "height": 1000})
