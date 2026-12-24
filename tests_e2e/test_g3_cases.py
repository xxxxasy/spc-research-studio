"""g3 组：案例应用 › 真实数据集（内置 NIST / NAB 真实数据卡片、一键案例分析、改设置重新分析、公开数据集目录）。

独立核对：热流计校准系数（NIST e-Handbook 1.4.2.8，仓库 datasets/data 里的原始 CSV）的一键案例用 I-MR 图时，
按第一阶段点数自己用 numpy 算 CL = 均值、UCL / LCL = 均值 ± 2.66·MR̄，和图上标的数一致；NIST 手册给的均值 9.26146 也对得上。
历史问题：H182–H190（H191、H192 是论文实验和写法的问题，不在界面上，记“没测”并写原因）。
"""
from __future__ import annotations

import csv
import re
from pathlib import Path

import numpy as np
import pytest
from playwright.sync_api import expect

import g3_data as D
from conftest import OUT
from g3_ui import (Items, col, go, attr_leaks, close, dump_dom, export_figure, figures, first_num, import_csv, is_err, msg_text, no_raw_error,
                   option_leaks, section, stale_state, text_leaks, value, wait_btn)
from helpers import click, fill, nav, reveal, select_by_text, tab

DD = OUT / "g3_data"
ROOT = Path(__file__).resolve().parents[1]
HEAT = ROOT / "datasets" / "data" / "nist_heat_flow_meter" / "heat_flow_meter.csv"


@pytest.fixture
def items(ui, request):
    it = Items(ui, ui.name)
    yield it
    it.save()


def _page(ui):
    go(ui, "cases")
    t = tab(ui)
    expect(t.locator(".cs-card").first).to_be_visible(timeout=30000)
    return t


def _card(t, key):
    return t.locator(f".cs-card[data-key='{key}']").first


def _limits(scope):
    return scope.evaluate("""o => [...o.querySelectorAll('.figure')].map(f => {
        const t = (f.querySelector('.ftitle') || {}).textContent || '';
        const lab = {};
        f.querySelectorAll('svg text').forEach(s => { const m = (s.textContent || '').match(/^(UCL|LCL|CL)\\s*=\\s*([-−]?[\\d.]+(?:e[-+]?\\d+)?)/);
          if (m) lab[m[1]] = parseFloat(m[2].replace('−', '-')); });
        return { title: t.trim().replace(/^[a-h](?=[^\\x00-\\x7f]|[A-Z])/, ''), labels: lab }; })""")


def _open_case(ui, t, key, timeout=120):
    card = _card(t, key)
    card.scroll_into_view_if_needed()
    btn = card.get_by_role("button", name="用这个数据做案例分析")
    btn.click()
    sm = t.locator("#caseSummary")
    expect(sm.locator("h2")).to_contain_text("案例分析", timeout=timeout * 1000)
    expect(btn).to_be_enabled(timeout=timeout * 1000)
    return sm, t.locator("#caseChartOut")


def _expand(sm) -> bool:
    """概要面板收起时点标题旁的“展开”。返回刚才是不是收起的。"""
    tog = sm.get_by_role("button", name=re.compile(r"^(展开|Expand)$"))
    if tog.count() and tog.first.is_visible():
        tog.first.click()
        return True
    return False


def test_g3_cases_builtin_and_rerun(ui, items):
    """内置真实数据卡片 → 一键案例分析（I-MR 限和 numpy 一致）→ 改设置重新分析（折叠框不收起、标题跟着改、非法输入）→ 约瑟夫森案例的欠离散提示"""
    imp = D.ar_series(DD)
    import_csv(ui, imp["path"], "G3-我导入的真实数据")
    t = _page(ui)
    with section(ui, items, ["F0712", "F0713", "H182", "H183", "H184"], "卡片列表"):
        cards = t.locator(".cs-card")
        n = cards.count()
        heads = t.locator(".cs-group h3").all_inner_texts()
        items.check(any(h.startswith("内置真实数据") for h in heads) and n >= 5, ["H182", "H183"], "打开“真实数据集”页",
                    "有“内置真实数据（NIST / NAB 实测）”组，卡片 ≥ 5 张", f"{n} 张；分组 {heads}")
        mine = t.locator(".cs-group").filter(has_text="我的真实数据").locator(".cs-card")
        items.check(mine.filter(has_text="G3-我导入的真实数据").count() == 1, "H183", "先在数据页导入一份 CSV 再看本页",
                    "“我的真实数据”里有刚导入的数据", mine.all_inner_texts()[:3])
        boxes = cards.evaluate_all("cs => cs.slice(0, 6).map(c => { const r = c.getBoundingClientRect(); return [Math.round(r.left), Math.round(r.top)]; })")
        tops = {}
        for x, y in boxes:
            tops.setdefault(y, []).append(x)
        per_row = max(len(v) for v in tops.values()) if tops else 0
        items.check(per_row >= 2, "H184", "1600 像素宽的窗口里看卡片排法", "一行排 2 张以上（不是一列、右边空白）", f"每行最多 {per_row} 张：{boxes}")
        c = _card(t, "nist_heat_flow_meter")
        how = c.locator("summary", has_text="怎么用（分步做法）")
        how.click()
        items.check(c.locator("ol li").count() >= 2, "F0712", "点卡片上的“怎么用（分步做法）”", "展开分步做法", f"{c.locator('ol li').count()} 步")
        a = c.get_by_role("link", name="来源页面")
        href = a.first.get_attribute("href") if a.count() else ""
        items.check(bool(href) and href.startswith("https://") and a.first.get_attribute("target") == "_blank", "F0713",
                    "看“来源页面”链接", "https 链接、在新窗口打开", href or "没有链接")
        ui.shot("卡片列表", full_page=True)
    with section(ui, items, ["F0714", "H185", "H186"], "一键案例分析"):
        sm, ch = _open_case(ui, t, "nist_heat_flow_meter")
        ui.shot("热流计案例-刚出结果", full_page=True)
        was = _expand(sm)
        items.check(not was, "F0714", "点“用这个数据做案例分析”后看“案例分析：…”概要面板",
                    "概要（数据、第一阶段、控制图、诊断、改设置）直接显示", "概要面板是收起的，只露出标题，要点标题旁的箭头才看得到")
        ui.shot("热流计案例", full_page=True)
        dump_dom(ui, sm, "热流计-概要")
        txt = sm.inner_text()
        m = re.search(r"前 (\d+)\s*个点估计控制限", txt)
        p1 = int(m.group(1)) if m else None
        col = re.search(r"列 (\S+?)[，。]", txt)
        items.check("calibration_factor" in txt and p1, ["F0714", "H186"], "热流计卡片点“用这个数据做案例分析”",
                    "概要写数据集、列 calibration_factor、第一阶段点数", txt[:200])
        with open(HEAT, encoding="utf-8") as f:
            x = np.array([float(r["calibration_factor"]) for r in csv.DictReader(f)])
        items.check(abs(x.mean() - 9.26146) < 5e-5, "F0714", "核对仓库里的原始数据", "均值 = NIST 手册的 9.26146", f"{x.mean():.5f}")
        lim = _limits(ch)
        ifig = next((f for f in lim if f["labels"].get("UCL") and ("单值" in f["title"] or "I " in f["title"] or f["title"].startswith("I"))), None)
        if p1 and ifig:
            ph = x[:p1]
            mr = np.abs(np.diff(ph)).mean()
            exp = {"CL": ph.mean(), "UCL": ph.mean() + 2.66 * mr, "LCL": ph.mean() - 2.66 * mr}
            ok = all(close(ifig["labels"].get(k), v, 0, 2e-4 + 1e-4 * abs(v)) for k, v in exp.items())
            items.check(ok, "F0714", f"看单值图上标的 CL / UCL / LCL（第一阶段 {p1} 点）",
                        "和 numpy 按 x̄ ± 2.66·MR̄ 算的一致", f"图上 {ifig['labels']}；自己算 { {k: round(v, 5) for k, v in exp.items()} }")
        else:
            items.bad("F0714", "读单值图的控制限", "图上标出 CL / UCL / LCL", f"第一阶段 {p1}；图 {lim[:3]}")
        ex = export_figure(ui, ch.locator(".figure").first, fmts=("svg",))
        items.check(not ex["svg"], "F0714", "案例结果第一张图导出 SVG", "下载到 SVG", str(ex))
        nxt = sm.locator(".cs-next button")
        items.check(nxt.count() >= 1, "H185", "看“下一步”按钮", "给出可以接着做的页面（研究方法能接到真实数据）", nxt.all_inner_texts())
    with section(ui, items, ["F0708", "F0709", "F0710", "F0711", "H186", "H187", "H188"], "改设置重新分析"):
        adv = sm.locator("summary", has_text="改设置重新分析")
        adv.first.click()
        col = sm.locator("#csCol")
        opts = [o for o in col.locator("option").all_inner_texts()]
        items.check(all(" · " in o for o in opts) and any(o.startswith("calibration_factor") for o in opts), ["F0708", "H187"],
                    "展开“改设置重新分析”，看数据列下拉", "每列都标出角色（时间、测量…），默认是测量列", str(opts))
        fill(sm.locator("#csPhase1"), "60")
        sm.locator("#csRerun").click()
        expect(sm.locator("#csRerun")).to_be_enabled(timeout=60000)
        sm = t.locator("#caseSummary")
        open_ = sm.locator("details.cs-adv").first.evaluate("d => d.open")
        _expand(sm)
        foc = ui.page.evaluate("document.activeElement && document.activeElement.id")
        items.check(open_ and foc == "csRerun", ["F0710", "F0711", "H188"], "第一阶段改成 60，点“按这些设置重新分析”",
                    "重画后折叠框还开着，焦点回到“重新分析”按钮", f"折叠框 {'开' if open_ else '收起'}，焦点 {foc}")
        items.check(re.search(r"前 60\s*个点估计控制限", sm.inner_text()) is not None, ["F0709", "H186"], "看重新分析后的概要", "写“前 60 个点”（不是上一次的设置）",
                    sm.inner_text()[:200])
        lim = _limits(t.locator("#caseChartOut"))
        ifig = next((f for f in lim if f["labels"].get("UCL")), None)
        ph = x[:60]
        ucl = ph.mean() + 2.66 * np.abs(np.diff(ph)).mean()
        items.check(ifig is not None and close(ifig["labels"].get("UCL"), ucl, 0, 3e-4), "F0710", "看新的 UCL",
                    f"按前 60 点算 {ucl:.5f}", str(ifig))
        fill(sm.locator("#csPhase1"), "1")
        sm.locator("#csRerun").click()
        mm = t.locator("#csRunMsg")
        expect(mm).not_to_be_empty(timeout=30000)
        # 点按钮后先显示“正在分析……”，后端的回答几毫秒后才到：等这句过去再读（以前读到的是“正在分析……”）
        expect(mm).not_to_have_text(re.compile(r"^\s*(正在分析|Analysing)"), timeout=30000)
        mt = msg_text(mm)
        items.check(is_err(mm) and no_raw_error(mt) is None and re.search(r"2|范围", mt), "F0709", "第一阶段点数填 1", "拦下并说明有效范围 2–195", mt[:160])
        st = stale_state(ui, t.locator("#caseChartOut"))
        items.check(st["note"] or st["dim"], "F0709", "被拒后看旧结果", "标成旧结果", str(st))
        sel = t.locator("#csChart")
        select_by_text(sel, "X̄")
        fill(sm.locator("#csPhase1"), "20")
        byopts = [o for o in t.locator("#csBy").locator("option").evaluate_all("os => os.map(o => o.value)")]
        if "calibration_factor" in byopts:
            t.locator("#csBy").select_option("calibration_factor")
            sm.locator("#csRerun").click()
            expect(mm).not_to_be_empty(timeout=30000)
            items.check(is_err(mm) and "同一列" in msg_text(mm), ["H187"], "X̄ 图、子组列也选 calibration_factor（和数据列相同）",
                        "拦下：同一列不能既当数据又当子组", msg_text(mm)[:160])
        else:
            items.ok("H187", "看子组列下拉", "不列出数据列本身", str(byopts))
        ui.shot("重新分析")
    with section(ui, items, ["F0714", "H189"], "约瑟夫森案例"):
        t = _page(ui)
        sm, ch = _open_case(ui, t, "nist_josephson_cryothermometry")
        _expand(sm)
        txt = sm.inner_text() + " " + ch.inner_text()
        is_c = re.search(r"C 图|c 图|C chart", txt) is not None
        items.check(not is_c or re.search("欠离散|不是缺陷计数|方差 / 均值", txt) is not None, "H189", "约瑟夫森结低温计读数点“做案例分析”",
                    "如果画成 C 图，要提示严重欠离散、不像计数数据", txt[:300])
        ui.shot("约瑟夫森", full_page=True)
    with section(ui, items, ["H190"], "EWMA 案例的 ARL₀"):
        t = _page(ui)
        cards = t.locator(".cs-card")
        found = None
        for i in range(cards.count()):
            if "EWMA" in (cards.nth(i).inner_text() or ""):
                found = cards.nth(i).get_attribute("data-key")
                break
        if not found:
            items.skip("H190", "找建议用 EWMA 的内置案例", "卡片里没有写 EWMA 的案例")
        else:
            sm, ch = _open_case(ui, t, found)
            _expand(sm)
            txt = sm.inner_text() + " " + ch.inner_text()
            a0s = sorted({int(round(float(v))) for v in re.findall(r"ARL₀\s*[≈=]\s*([\d.]+)", txt)})
            items.check(len(a0s) <= 1 or max(a0s) - min(a0s) <= 0.02 * max(a0s), "H190", f"“{found}”案例：对照概要和解读里的 ARL₀",
                        "前后是同一个值", str(a0s))
    items.skip("H191", "SKAB 数据上各方法的实际 ARL₀ 与诊断准确率", "论文实验结果（脚本跑出的数字），不是这一页的界面功能")
    items.skip("H192", "案例研究写清是在控制台上怎么做的", "论文写法问题，不是界面功能")


def test_g3_cases_catalog(ui, items):
    """公开数据集目录：展开、分组计数、“载入”仓库里的数据、链接都是 https；“下载到我的电脑”不在 CI 里真下载（要连外网官方源）"""
    t = _page(ui)
    det = t.locator("#dpCatalog")
    with section(ui, items, ["F0707", "F0715", "F0717", "F0718", "F0719"], "公开数据集目录"):
        det.locator("summary").first.click()
        expect(det.locator("#dsCatalog")).to_be_visible()
        sumt = det.locator("#dsCatalogSum").inner_text()
        m = re.search(r"(\d+) 个公开数据集：仓库里 (\d+)、可下载 (\d+)、只给链接 (\d+)", sumt)
        items.check(m is not None and int(m.group(1)) == sum(int(m.group(i)) for i in (2, 3, 4)), "F0707", "点开“公开数据集目录”",
                    "摘要写总数和三类各几个，加起来等于总数", sumt)
        ui.shot("目录", full_page=True)
        load = det.get_by_role("button", name="载入", exact=True)
        if load.count():
            card = load.first.locator("xpath=ancestor::*[contains(@class,'dp-card')][1]")
            title = card.locator(".dp-card-title").first.inner_text() if card.locator(".dp-card-title").count() else ""
            n_loaded = det.get_by_text("已载入", exact=True).count()
            n_ds = ui.page.evaluate("DATASETS.length")
            load.first.click()
            t0 = __import__("time").time()
            while __import__("time").time() - t0 < 60 and det.get_by_text("已载入", exact=True).count() <= n_loaded:
                ui.page.wait_for_timeout(500)
            n_ds2 = ui.page.evaluate("DATASETS.length")
            items.check(det.get_by_text("已载入", exact=True).count() > n_loaded and n_ds2 > n_ds, "F0715", f"点“{title}”的“载入”",
                        "这一行变成“已载入”，数据集列表里多了这份", f"“已载入” {n_loaded} → {det.get_by_text('已载入', exact=True).count()}；数据集 {n_ds} → {n_ds2}")
        else:
            items.skip("F0715", "点“载入”", "目录里没有“已在仓库”可载入的数据（都已载入）")
        links = det.locator("a[href]").evaluate_all("as => as.map(a => a.getAttribute('href'))")
        bad = [h for h in links if not h.startswith("https://")]
        items.check(links and not bad, ["F0718", "F0719"], "看目录里的“下载链接”“来源页面”", "都是 https 链接", f"{len(links)} 个，非 https：{bad[:5]}")
        cp = det.get_by_role("button", name="复制下载命令")
        if cp.count():
            ui.ctx.grant_permissions(["clipboard-read", "clipboard-write"])
            cp.first.click()
            ui.page.wait_for_timeout(500)
            clip = ui.page.evaluate("navigator.clipboard.readText().catch(() => '')")
            items.check(bool(clip) and re.search(r"curl|wget|python|download", clip) is not None, "F0717", "点“复制下载命令”",
                        "剪贴板里是一条下载命令", clip[:160])
        else:
            items.skip("F0717", "复制下载命令", "目录里没有这个按钮")
    items.skip("F0716", "点“下载到我的电脑”", "会从外网官方来源真的下载文件，CI 里不做；本地验收时手动点一次")


@pytest.mark.parametrize("lang", ["en"], indirect=True)
def test_g3_cases_english(ui, items, lang):
    """英文界面：真实数据集页（卡片、案例结果、目录）没有残留中文"""
    go(ui, "cases")
    t = tab(ui)
    expect(t.locator(".cs-card").first).to_be_visible(timeout=30000)
    card = _card(t, "nist_heat_flow_meter")
    card.get_by_role("button", name=re.compile("Run a case study")).click()
    expect(t.locator("#caseSummary h2")).to_contain_text("Case study", timeout=120000)
    t.locator("#dpCatalog summary").first.click()
    ui.shot("英文-真实数据", full_page=True)
    allow = ("G3", "g3_", "Variables:", "序号")   # 别的用例导入的数据（名称、文件名、列名）本身是中文
    tl = text_leaks(t, allow)
    items.check(not tl, "F0714", "英文界面做一次案例分析、展开目录，看整页文字", "没有中文", str(tl[:12]))
    al = attr_leaks(t, ("title=序号", "G3", "g3_"))
    items.check(not al, "F0714", "英文界面看 aria-label / title / placeholder", "没有中文", str(al[:12]))
    ol = option_leaks(t)
    items.check(not ol, "F0708", "英文界面看下拉选项", "没有中文", str(ol[:12]))
