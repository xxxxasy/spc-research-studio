"""英文界面逐页扫描：切到英文，逐页打开侧栏里的每一页（ARL 实验的三个分页分开算），展开主要的折叠区，
能用内置示例数据很快算出结果的页就算一次，再收集看得见的文字、title / aria-label / placeholder 和下拉选项里还露着的中文。

每页一个用例（名字里带页面编号），每页整页截图；扫到的全部文字写进 _out/feat4_i18n/<页面>.json，便于逐条修。
只报事实：有中文字的片段算“漏译”，没有中文字、但带全角标点（、，（）：；＋。）的片段算“全角标点”，两类分开记。

合理例外（不算漏译，原样显示是对的），每条写了理由：
- 内置示例 / 内置实测数据集的名字：数据集名是数据本身，不翻译（i18n.js 开头写明）；
- 示例数据里的取值（“带历史故障记录的过程”里的故障名）：是数据里的字符串；
- 右上角语言切换按钮“中文”：英文界面里切回中文的按钮本来就写中文；英文说明里提到这个按钮时照实写“中文”；
- 仓库里真实的中文文件名（docs/使用手册.md、启动控制台.command 等）和 Actions 工作流的真实名字：照实写用户才找得到；
- 文本框、可编辑区里的内容（用户输入）、AI 对话气泡（.bubble / .aitext，模型回复的原文不翻译）。
  标了 data-noi18n 的元素照样扫：图注、结论条这类地方是软件自己按语言写的，不归 i18n.js 翻，最容易漏。
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Dict, List

import pytest

from conftest import OUT
from helpers import arl_subpage, select_by_text, tab

ROOT = Path(__file__).resolve().parent.parent
SAMPLES_PY = ROOT / "spc-lab" / "spc_lab" / "studio" / "samples.py"
SCAN_DIR = OUT / "feat4_i18n"

IDEO = re.compile(r"[\u4e00-\u9fff]")
# 全角标点：顿号、句号、全角括号 / 冒号 / 逗号 / 分号 / 加号等（中文的弯引号 “ ” 英文里也用，不算）
PUNCT = re.compile(r"[\u3001\u3002\u3008-\u3011\uff01-\uff0f\uff1a-\uff20\uff3b-\uff40\uff5b-\uff5e]")


def _dataset_names() -> List[str]:
    """内置示例和内置实测数据集的名字（从 samples.py 的源码里读出来：这是数据名，不是软件的计算）。"""
    src = SAMPLES_PY.read_text(encoding="utf-8")
    names = set(re.findall(r'"((?:示例（模拟）|内置)：[^"]+)"', src))
    return sorted(names, key=len, reverse=True)


DATA_NAMES = _dataset_names()
# 示例数据里的取值（“带历史故障记录的过程”的 fault_log 列）
DATA_VALUES = ["冷却水不足", "进料泵磨损", "纯度传感器漂移"]
ALLOW_EXACT = {"中文": "语言切换按钮：英文界面里切回中文的按钮写“中文”"}
# 英文句子里照实写出来的中文名字（去掉后再看还有没有中文）
ALLOW_PATTERNS = [
    (r"(?<![\u4e00-\u9fff])中文(?![\u4e00-\u9fff])", "说明文字里提到右上角的“中文”按钮：按钮上写的就是“中文”"),
    (r"安装 SPC 科研控制台\.command|[^\s“”\"()（）=]*[\u4e00-\u9fff][^\s“”\"()（）]*\.(?:md|command|bat)\b",
     "仓库里真实的文件名（文件名本身是中文），照实写用户才找得到"),
    (r"桌面安装包（Mac / Windows）", "GitHub Actions 里安装包工作流的真实名字（Actions 页面上显示的就是这几个字）"),
]

COLLECT_JS = r"""s => {
  const IDEO = /[\u4e00-\u9fff]/, PUNCT = /[\u3001\u3002\u3008-\u3011\uff01-\uff0f\uff1a-\uff20\uff3b-\uff40\uff5b-\uff5e]/;
  const SKIP = 'script,style,textarea,select,option,[contenteditable=""],[contenteditable=true],.bubble,.aitext';
  const where = n => {
    const sec = n.closest('details, .panel, .figure, table, .insight, [id]');
    let h = '';
    if (sec) { const hh = sec.querySelector('h2, h3, summary, caption, figcaption'); h = (hh ? hh.textContent : '').trim().slice(0, 60); }
    const idn = n.closest('[id]'); return (idn ? '#' + idn.id : '') + (h ? ' / ' + h : '');
  };
  const vis = p => { const st = getComputedStyle(p); const r = p.getBoundingClientRect();
    return !(st.display === 'none' || st.visibility === 'hidden' || (r.width === 0 && r.height === 0)); };
  const text = [], seen = new Set();
  const w = document.createTreeWalker(s, NodeFilter.SHOW_TEXT);
  while (w.nextNode()) {
    const n = w.currentNode, p = n.parentElement; const t = (n.nodeValue || '').trim();
    if (!t || !p || p.closest(SKIP) || !vis(p)) continue;
    if (!IDEO.test(t) && !PUNCT.test(t)) continue;
    const k = t + '|' + (p.closest('svg') ? 'svg' : '');
    if (seen.has(k)) continue; seen.add(k);
    text.push({ t: t.slice(0, 300), svg: !!p.closest('svg'), where: where(p) });
  }
  const attrs = [];
  s.querySelectorAll('[aria-label],[title],[placeholder]').forEach(e => {
    if (e.closest('.bubble,.aitext')) return;
    if (e.tagName !== 'INPUT' && e.tagName !== 'TEXTAREA' && e.tagName !== 'SELECT' && !vis(e)) return;
    if (e.closest('.hidden')) return;
    for (const a of ['aria-label', 'title', 'placeholder']) { const v = e.getAttribute(a);
      if (v && IDEO.test(v) && !seen.has('@' + v)) { seen.add('@' + v); attrs.push({ t: a + '=' + v.slice(0, 200), where: where(e) }); } }
  });
  const opts = [];
  [...s.querySelectorAll('select')].filter(x => x.offsetParent !== null && !x.closest('.hidden')).forEach(x => {
    [...x.options].forEach(o => { const t = (o.textContent || '').trim();
      if (IDEO.test(t) && !seen.has('#' + t)) { seen.add('#' + t); opts.push({ t: t.slice(0, 200), where: (x.id ? '#' + x.id : '') + (x.dataset.ds !== undefined ? ' [数据集下拉框]' : '') }); } });
  });
  return { text, attrs, opts };
}"""

# 展开页面里的折叠区：<details> 打开；收起的面板（pu-collapsed）点它自己的展开按钮
EXPAND_JS = r"""s => {
  let n = 0;
  s.querySelectorAll('details:not([open])').forEach(d => { if (!d.closest('.hidden')) { d.open = true; n++; } });
  s.querySelectorAll('.pu-collapsed').forEach(p => { if (p._pu && p._pu.toggle) { p._pu.toggle.click(); n++; } });
  return n; }"""


# 版式量一下（只记录，不判通过与否；要改样式的交给界面线程）：面包屑有没有被截断，数据体检表“状态”列的字有没有在词中间折行
LAYOUT_JS = r"""() => {
  const c = document.querySelector('.crumb'), b = document.getElementById('crumb');
  const out = { crumb: c ? { text: c.textContent.trim(), truncated: [c, ...c.children].some(e => e.scrollWidth > e.clientWidth + 1), pageTruncated: !!b && (b.scrollWidth > b.clientWidth + 1 || b.scrollHeight > b.clientHeight + 1), scrollWidth: b ? b.scrollWidth : 0, clientWidth: b ? b.clientWidth : 0, compact: !!c.closest('.tb-compact') } : null, status: [] };
  document.querySelectorAll('main > section.tab:not(.hidden) table').forEach(t => {
    const head = [...(t.rows[0] ? t.rows[0].cells : [])].map(x => x.textContent.trim());
    const k = head.findIndex(h => /^(Status|状态)$/.test(h)); if (k < 0) return;
    [...t.rows].slice(1).forEach(r => { const td = r.cells[k]; if (!td) return;
      const rg = document.createRange(); rg.selectNodeContents(td);
      const lines = new Set([...rg.getClientRects()].filter(x => x.width > 0).map(x => Math.round(x.top)));
      out.status.push({ text: td.textContent.trim(), lines: lines.size, whiteSpace: getComputedStyle(td).whiteSpace, cls: td.className, width: Math.round(td.getBoundingClientRect().width) }); });
  });
  return out; }"""


def _strip_allowed(t: str, why: list = None) -> str:
    out = t
    for nm in DATA_NAMES + DATA_VALUES:
        if nm in out:
            out = out.replace(nm, "")
            if why is not None and "内置示例数据集名或示例数据里的取值" not in why:
                why.append("内置示例数据集名或示例数据里的取值")
    for rx, reason in ALLOW_PATTERNS:
        new = re.sub(rx, "", out)
        if new != out:
            out = new
            if why is not None:
                why.append(reason)
    return out


def classify(found: Dict[str, list]) -> Dict[str, list]:
    """把扫到的片段分成：漏译（有中文字）、全角标点（没有中文字，但有全角标点）、合理例外。"""
    res = {"leaks": [], "punct": [], "allowed": []}
    for kind in ("text", "attrs", "opts"):
        for it in found[kind]:
            t = it["t"]
            raw = t.split("=", 1)[1] if kind == "attrs" else t
            if raw.strip() in ALLOW_EXACT:
                res["allowed"].append({**it, "kind": kind, "why": ALLOW_EXACT[raw.strip()]})
                continue
            why: list = []
            rest = _strip_allowed(raw, why)
            if kind == "opts" and "[数据集下拉框]" in it.get("where", "") and not IDEO.search(re.sub(r"[（(]\d+\s*行[)）]", "", rest)):
                res["allowed"].append({**it, "kind": kind, "why": "数据集下拉框里的数据集名（数据本身）"})
                continue
            if IDEO.search(rest):
                res["leaks"].append({**it, "kind": kind})
            elif rest != raw and not PUNCT.search(rest):
                res["allowed"].append({**it, "kind": kind, "why": "；".join(why)})
            elif kind == "text" and PUNCT.search(rest):
                res["punct"].append({**it, "kind": kind})
            elif rest != raw:
                res["allowed"].append({**it, "kind": kind, "why": "；".join(why)})
    return res


# ---------------------------------------------------------------------------- 逐页操作
def _go(ui, key: str) -> None:
    if key in ("sim", "sweep", "cmp"):
        name = {"sim": ("单条路径与 ARL", "Single path & ARL"), "sweep": ("ARL₀ 校准与偏移扫描", "ARL₀ calibration & shift sweep"),
                "cmp": ("多图对比与故障定位", "Chart comparison & fault localization")}[key]
        arl_subpage(ui, *name)
    else:
        # 侧栏里看得见的那个入口（工具箱的几页在侧栏下方另有一组按钮，导航里的同名按钮是藏起来的）
        b = ui.page.locator(f'aside button[data-tab="{key}"]:visible')
        if not b.count():
            mod = ui.page.locator(f'#mainNav button[data-tab="{key}"]').locator("xpath=ancestor::div[contains(concat(' ', @class, ' '), ' navmod ')][1]")
            mod.locator(".modhead").first.click()   # 模块收起着：先点模块标题展开
        b.first.click()
    ui.page.wait_for_function(f"() => {{ const s = document.getElementById('tab-{key}'); return s && !s.classList.contains('hidden'); }}")
    ui.page.wait_for_load_state("networkidle")
    time.sleep(0.5)


def _pick(ui, sel_id: str, pattern: str) -> None:
    t = tab(ui)
    sel = t.locator("#" + sel_id)
    select_by_text(sel, re.compile(pattern))
    sel.dispatch_event("change")
    time.sleep(0.3)


def _wait(b, timeout: float) -> None:
    """计算按钮先变成不可点（计算中），再恢复可点（算完）。算完后设置栏可能自动收起、按钮看不见，所以只看能不能点。"""
    t0 = time.time()
    while time.time() - t0 < 3 and b.first.is_enabled():
        time.sleep(0.1)
    while not b.first.is_enabled():
        if time.time() - t0 > timeout:
            raise AssertionError(f"{timeout} 秒内没算完")
        time.sleep(0.3)


def _run(ui, btn_id: str, timeout: float = 120) -> str:
    t = tab(ui)
    b = t.locator("#" + btn_id)
    try:
        b.first.scroll_into_view_if_needed(timeout=5000)
        b.first.click(timeout=10000)
        _wait(b, timeout)
        ui.page.wait_for_load_state("networkidle")
        time.sleep(0.8)
        return "已运行"
    except Exception as e:   # noqa: BLE001
        return f"运行没完成：{str(e)[:200]}"


def _health(ui) -> str:
    t = tab(ui)
    b = t.get_by_role("button", name=re.compile(r"^(Check the data|一键体检)$")).first
    box = b.locator("xpath=ancestor::*[.//select][1]")
    select_by_text(box.locator("select").first, re.compile("三变量|three-variable", re.I))
    box.locator("select").first.dispatch_event("change")
    time.sleep(0.5)
    b.click()
    _wait(b, 120)
    time.sleep(1.0)
    return "已运行（数据体检：三变量示例）"


def _msa(ui) -> str:
    """多元与测量：默认是 Hotelling T²，选三变量示例数据的 temperature、pressure、flow 三列。"""
    _pick(ui, "msaDs", "三变量|three-variable")
    t = tab(ui)
    t.locator("#msaCols").select_option(["temperature", "pressure", "flow"])
    t.locator("#msaCols").dispatch_event("change")
    return _run(ui, "msaRun", 90)


def _cmp(ui) -> str:
    t = tab(ui)
    t.locator("#cmpPrec").select_option("fast")
    t.locator("#cmpDeltas").fill("1")
    return _run(ui, "cmpRun", 300)


# 页面编号、侧栏 data-tab、显示名、跑一个结果的步骤（None = 只打开、展开、扫描；长时间计算的页不跑）
PAGES = [
    ("01", "home", "首页 Home", None),
    ("02", "data", "数据 Data", _health),
    ("03", "causal", "因果数据集 Causal datasets", lambda ui: _run(ui, "causalParse", 60)),
    ("04", "method", "定义统计量 / 复现论文 Method design", None),
    ("05", "nn", "神经网络结构 Neural network structure", None),
    ("06", "explain", "可解释性设计 Interpretability by design", lambda ui: _run(ui, "xplCheckBtn", 90)),
    ("07", "knowledge", "文献知识库 Literature knowledge base", None),
    ("08", "cc", "质量控制图 Control charts", lambda ui: (_pick(ui, "ccDs", "轴径|[Ss]haft"), _run(ui, "ccRun", 90))[1]),
    ("09", "opt", "优化设计 Optimal design", lambda ui: _run(ui, "optRun", 180)),
    ("10", "sim", "ARL 实验·单条路径与 ARL", lambda ui: _run(ui, "runPath", 60)),
    ("11", "sweep", "ARL 实验·ARL₀ 校准与偏移扫描（不跑：蒙特卡洛耗时长）", None),
    ("12", "cmp", "ARL 实验·多图对比与故障定位", _cmp),
    ("13", "cases", "真实数据集 Real datasets", None),
    ("14", "analysis", "分析 Statistical analysis", lambda ui: (_pick(ui, "anDs", "轴径|[Ss]haft"), _run(ui, "anRun", 90))[1]),
    ("15", "msa", "多元与测量 Multivariate & MSA", _msa),
    ("16", "alarm", "可解释报警 Explainable alarms", lambda ui: (_pick(ui, "alDs", "三变量|three-variable"), _run(ui, "alRun", 120))[1]),
    ("17", "forecast", "预测 Forecasting", lambda ui: (_pick(ui, "fcDs", "月度产量|[Mm]onthly"), _run(ui, "fcRun", 90))[1]),
    ("18", "project", "导出项目 Export project", None),
    ("19", "paper", "论文初稿 Paper draft", None),
    ("20", "report", "报告与项目 Report & project", None),
    ("21", "diagram", "绘图 Diagrams", None),
    ("22", "flow", "一键流程 One-click workflow", lambda ui: _run(ui, "flowRun", 120)),
    ("23", "ai", "AI 助手 AI assistant", None),
    ("24", "notebook", "研究笔记本 Research notebook", None),
    ("25", "profile", "研究档案 Research profile", None),
    ("26", "help", "教程 Tutorials", None),
    ("27", "guide", "使用指南 User guide", None),
]


@pytest.mark.parametrize("lang", ["en"], indirect=True)
@pytest.mark.parametrize("no,key,title,step", PAGES, ids=[f"{p[0]}-{p[1]}" for p in PAGES])
def test_feat4_i18n_scan(ui, lang, no, key, title, step):
    """英文界面逐页扫描：看得见的文字、属性、下拉选项里有没有露出中文"""
    _go(ui, key)
    t = ui.page.locator(f"#tab-{key}")
    opened = t.evaluate(EXPAND_JS)
    ran = "不跑（只打开、展开、扫描）"
    if step is not None:
        try:
            ran = step(ui)
        except Exception as e:   # noqa: BLE001
            ran = f"运行没完成：{str(e)[:200]}"
        opened += t.evaluate(EXPAND_JS)   # 结果区里的折叠区
        time.sleep(0.5)
    # 页面本身 + 顶栏（面包屑）+ 侧栏
    found = t.evaluate(COLLECT_JS)
    top = ui.page.locator("header.topbar").evaluate(COLLECT_JS)
    for k in found:
        found[k] += [dict(x, where="顶栏 " + x["where"]) for x in top[k]]
    if key == "home":
        side = ui.page.locator("aside").first.evaluate(COLLECT_JS)
        for k in found:
            found[k] += [dict(x, where="侧栏 " + x["where"]) for x in side[k]]
    res = classify(found)
    layout = ui.page.evaluate(LAYOUT_JS)
    res["layout"] = layout
    shot = ui.shot(f"{no}-{key}-英文", full_page=True)
    SCAN_DIR.mkdir(parents=True, exist_ok=True)
    (SCAN_DIR / f"{no}-{key}.json").write_text(json.dumps(
        {"page": key, "no": no, "title": title, "ran": ran, "expanded": opened, "screenshot": shot,
         "n_leaks": len(res["leaks"]), "n_punct": len(res["punct"]), "n_allowed": len(res["allowed"]), **res},
        ensure_ascii=False, indent=1), encoding="utf-8")
    ui.note(f"{title}：{ran}；展开 {opened} 处；漏译 {len(res['leaks'])}，全角标点 {len(res['punct'])}，例外 {len(res['allowed'])}")
    if ran.startswith("运行没完成"):
        ui.note("这一页的示例计算没跑完，只扫了打开时的文字：" + ran)
    cr = (layout or {}).get("crumb") or {}
    ui.check(not cr.get("pageTruncated"), f"{title} 顶栏里的当前页名被截断（需要 {cr.get('scrollWidth')} 像素，只给了 {cr.get('clientWidth')} 像素）")
    ui.check(not res["leaks"], f"{title} 英文界面露出中文 {len(res['leaks'])} 处："
             + "；".join(f"[{x['kind']}] {x['t'][:80]}（{x['where']}）" for x in res["leaks"][:25]))
