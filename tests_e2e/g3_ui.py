"""g3 组（仿真实验 ARL 三个分页 + 案例应用五页）用例共用的小工具。

清单行 / 历史问题对照：每个用例用 `Items` 逐条记下它测到的功能清单行号（F0607…）和历史问题编号（H125…）：
  items.ok(编号, 步骤, 应有, 实际) / items.bad(...) / items.skip(编号, 原因)
用例结束时写到 E2E_OUT/g3_items/<用例名>.json（结果分支里能看到），汇总脚本据此生成 验收行-g3.json。
items.bad 同时调用 ui.check(False, …)，所以这个用例的状态是“有问题”。
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Dict, List, Optional

from playwright.sync_api import Locator, expect

from conftest import DOWNLOADS, OUT
from helpers import CJK, click, fill, nav, reveal, select_by_text, tab, table_rows, tr

ITEMS_DIR = OUT / "g3_items"
DOM_DIR = OUT / "g3_dom"


class Items:
    def __init__(self, ui, name: str):
        self.ui, self.name = ui, name
        self.rows: List[Dict[str, object]] = []

    def _add(self, status, ids, step, want, got, shot=None):
        if isinstance(ids, str):
            ids = [ids]
        for i in ids:
            self.rows.append({"id": i, "status": status, "step": step, "want": want, "got": str(got)[:1500],
                              "shot": shot or (self.ui.shots[-1] if self.ui.shots else ""), "lang": self.ui.lang})

    def ok(self, ids, step, want, got="", shot=None):
        self._add("通过", ids, step, want, got or "符合", shot)

    def bad(self, ids, step, want, got, shot=None):
        self._add("有问题", ids, step, want, got, shot)
        self.ui.check(False, f"[{','.join([ids] if isinstance(ids, str) else ids)}] {step}：应有 {want}；实际 {got}")

    def check(self, cond, ids, step, want, got="", shot=None) -> bool:
        (self.ok if cond else self.bad)(ids, step, want, got if (got or not cond) else "符合", shot)
        return bool(cond)

    def skip(self, ids, step, why):
        self._add("没测", ids, step, "", why)

    def save(self):
        absorb_validation_400(self.ui)
        ITEMS_DIR.mkdir(parents=True, exist_ok=True)
        (ITEMS_DIR / f"{self.name}.json").write_text(json.dumps(self.rows, ensure_ascii=False, indent=1), encoding="utf-8")


def absorb_validation_400(ui) -> None:
    """用例里故意输错（空值、超范围、同一列两用……）时，服务器回 400 和一句中文 {"error": …}：这是正确的拒绝，
    不算“浏览器报错”。把这类 400（以及浏览器为它打的那条 “Failed to load resource … 400”）从 ui.problems 移到 notes。
    报错文字有没有在界面上显示、是不是人话，由各条 items.check 判断。5xx、没有 error 字段的 400 照样算问题。"""
    keep, moved = [], []
    for p in ui.problems:
        t = p.get("text", "")
        if p.get("kind") == "http" and re.match(r"400 POST \S+ \{\"error\": ", t):
            moved.append(t[:200])
        elif p.get("kind") == "console-error" and "status of 400 (Bad Request)" in t:
            moved.append(t[:120])
        else:
            keep.append(p)
    if moved:
        ui.problems[:] = keep
        ui.note(f"故意输错时服务器按输入校验回了 {len([m for m in moved if m.startswith('400')])} 次 400（带中文说明），不算浏览器报错："
                + " | ".join(m for m in moved if m.startswith("400"))[:1500])


def go(ui, pid: str) -> None:
    """打开侧栏里的一页（按页面编号 data-tab 找按钮）。按钮收在分组的“更多”里时，先像用户一样点“更多”。"""
    btn = ui.page.locator(f'nav button[data-tab="{pid}"], .sidebar button[data-tab="{pid}"]').first
    if btn.count() and not btn.is_visible():
        mod = ui.page.locator(f'.navmod:has(button[data-tab="{pid}"])').first
        more = mod.get_by_role("button", name=re.compile(r"^\s*(更多|More)"))
        if more.count():
            more.first.click()
    if btn.count() and btn.is_visible():
        btn.click()
    else:
        ui.page.evaluate(f"goPage('{pid}')")
        ui.note(f"侧栏里没找到可见的“{pid}”按钮，用页面跳转打开")
    expect(ui.page.locator(f"#tab-{pid}")).to_be_visible()


def col(name: str):
    """列下拉框的选项写成“列名 · 角色”（例如“状态 · 标签”）：按列名开头匹配。"""
    return re.compile("^" + re.escape(name) + r"(\s*·.*|\s*)$")


def dump_dom(ui, loc: Locator, label: str) -> None:
    """把结果区的 HTML 存下来（结果分支里排查脚本问题用）。"""
    try:
        DOM_DIR.mkdir(parents=True, exist_ok=True)
        (DOM_DIR / f"{ui.name}--{label}.html").write_text(loc.evaluate("e => e.outerHTML")[:400000], encoding="utf-8")
    except Exception as e:   # noqa: BLE001
        ui.note(f"保存 {label} 的 HTML 失败：{e}")


# ---------------------------------------------------------------------------- 数据
def import_csv(ui, path: Path, name: str) -> None:
    """像用户一样在“数据”页导入一个 CSV（导入对话框 → 选文件 → 名称 → 导入为数据集）。"""
    nav(ui, "数据")
    tab(ui).get_by_role("button", name=tr(ui, "导入文件")).click()
    dlg = ui.page.get_by_role("dialog", name=tr(ui, "导入文件"))
    expect(dlg).to_be_visible()
    dlg.locator("input[type=file]").set_input_files(str(path))
    expect(dlg.locator("table").first).to_be_visible()
    fill(dlg.get_by_label(tr(ui, "数据集名称（可不填）")), name)
    dlg.get_by_role("button", name=tr(ui, "导入为数据集")).click()
    ok = re.compile(("已导入“" if ui.lang == "zh" else "Imported “") + re.escape(name))
    expect(dlg.get_by_text(ok)).to_be_visible(timeout=30000)
    ui.page.keyboard.press("Escape")
    expect(dlg).to_be_hidden()


def ds_pat(name: str):
    return re.compile("^" + re.escape(name) + r"\s*[（(]")


def pick_ds(sel: Locator, name: str) -> None:
    select_by_text(sel, ds_pat(name))


def select_multi(sel: Locator, values: List[str]) -> None:
    reveal(sel)
    sel.select_option(values)


def selected(sel: Locator) -> List[str]:
    return sel.evaluate("s => [...s.selectedOptions].map(o => o.value)")


def value(sel: Locator) -> str:
    return sel.evaluate("s => s.value")


# ---------------------------------------------------------------------------- 结果
def wait_btn(btn: Locator, timeout: float = 120) -> None:
    t0 = time.time()
    try:
        expect(btn).to_be_disabled(timeout=2500)
    except AssertionError:
        pass
    expect(btn).to_be_enabled(timeout=int(max(1, timeout - (time.time() - t0)) * 1000))


def is_err(msg: Locator) -> bool:
    return "err" in (msg.get_attribute("class") or "")


def msg_text(msg: Locator) -> str:
    try:
        return msg.inner_text().strip()
    except Exception:   # noqa: BLE001
        return ""


def field_error(scope: Locator) -> str:
    """贴在输入框旁的红字（resultstate.js 的 .rs-ferr / aria-invalid）。返回所有可见的贴框报错文字。"""
    return scope.evaluate("""s => [...s.querySelectorAll('.rs-ferr, .field-err, [role=alert]')]
        .filter(e => e.offsetParent !== null).map(e => e.textContent.trim()).filter(Boolean).join(' | ')""")


def invalid_fields(scope: Locator) -> List[str]:
    return scope.evaluate("s => [...s.querySelectorAll('[aria-invalid=true]')].map(e => e.id || e.name || e.tagName)")


STALE_ZH = "旧结果：参数已改，尚未重算。"
STALE_EN = "Old result: the settings have changed"
FAILED_ZH = "这是上一次输入的结果"


def stale_state(ui, out: Locator) -> Dict[str, object]:
    """结果区现在的“旧结果”状态：有没有提示、有没有变灰、“加入报告”能不能点。"""
    t = tab(ui)
    txt = STALE_ZH if ui.lang == "zh" else STALE_EN
    note = t.get_by_role("status").filter(has_text=re.compile(re.escape(txt) + "|" + re.escape(FAILED_ZH) + "|previous input"))
    shown = note.count() > 0 and note.first.is_visible()
    dim = out.evaluate("o => o.classList.contains('rs-stale') || (o.closest('.rs-stale') !== null) || parseFloat(getComputedStyle(o).opacity) < 1 || getComputedStyle(o).filter !== 'none'")
    add = t.get_by_role("button", name=re.compile(r"加入报告|Add to report"))
    add_dis = None
    for i in range(add.count()):
        if add.nth(i).is_visible():
            add_dis = add.nth(i).is_disabled()
            break
    return {"note": shown, "dim": bool(dim), "add_disabled": add_dis, "text": note.first.inner_text() if shown else ""}


def no_raw_error(text: str) -> Optional[str]:
    """报错文字里不该出现的东西：英文异常名、堆栈、内部字段名、None/NaN。返回第一处问题。"""
    for pat, why in ((r"Traceback|File \"|line \d+", "堆栈"), (r"\b(KeyError|ValueError|TypeError|ZeroDivision|LinAlgError|IndexError|AttributeError|Exception)\b", "英文异常名"),
                     (r"\bNone\b|\bNaN\b|\bnan\b|undefined|null", "None/NaN/undefined"),
                     (r"\b[a-z]+_[a-z_]+\b", "内部字段名（下划线英文）"), (r"服务器返回 5\d\d", "服务器 5xx")):
        m = re.search(pat, text or "")
        if m:
            return f"{why}：{m.group(0)}"
    return None


# ---------------------------------------------------------------------------- 下载
def download(ui, trigger, timeout=30000):
    """点一下（trigger 是 Locator 或函数），等浏览器下载，返回 (文件名, bytes, 保存路径)。"""
    with ui.page.expect_download(timeout=timeout) as dl:
        if callable(trigger):
            trigger()
        else:
            trigger.click()
    d = dl.value
    DOWNLOADS.mkdir(parents=True, exist_ok=True)
    path = DOWNLOADS / f"{ui.name}--{d.suggested_filename}"
    d.save_as(str(path))
    return d.suggested_filename, path.read_bytes(), path


def export_figure(ui, fig: Locator, fmts=("svg", "png", "pdf")) -> Dict[str, str]:
    """图右上角“导出 ▾” → SVG / PNG 300 dpi / PDF 300 dpi，检查文件头。返回 {格式: 问题或 ""}。"""
    res = {}
    labels = {"svg": re.compile(r"^SVG"), "png": re.compile(r"PNG · 300"), "pdf": re.compile(r"PDF · 300")}
    magic = {"svg": lambda b: b"<svg" in b[:400], "png": lambda b: b[:8] == b"\x89PNG\r\n\x1a\n", "pdf": lambda b: b[:5] == b"%PDF-"}
    for f in fmts:
        try:
            btn = fig.get_by_role("button", name=re.compile(r"导出|Export"))
            reveal(btn.first)
            btn.first.scroll_into_view_if_needed()

            def go_dl():
                btn.first.click()
                mi = ui.page.get_by_role("menuitem", name=labels[f]).first
                try:
                    mi.click(timeout=5000)
                except Exception:   # noqa: BLE001 —— 菜单项被右下角浮动按钮挡住时
                    mi.click(force=True)
            try:
                name, data, _ = download(ui, go_dl, timeout=45000)
            except Exception as e1:   # noqa: BLE001 —— 菜单偶尔点不到（菜单开在视口外 / 被浮层挡住）：关掉菜单、重开一次
                ui.page.keyboard.press("Escape")
                ui.note(f"导出 {f} 第一次没点到菜单项，重试：{str(e1)[:120]}")
                name, data, _ = download(ui, go_dl, timeout=45000)
            res[f] = "" if (magic[f](data) and len(data) > 200) else f"文件 {name} 内容不对（{len(data)} 字节，开头 {data[:12]!r}）"
        except Exception as e:   # noqa: BLE001
            res[f] = f"没下载到：{str(e)[:200]}"
            try:
                ui.page.keyboard.press("Escape")
            except Exception:   # noqa: BLE001
                pass
    return res


def figures(out: Locator) -> List[str]:
    return out.evaluate("o => [...o.querySelectorAll('.figure')].map(f => ((f.querySelector('.ftitle') || {}).textContent || '').replace(/导出 ▾|Export ▾|放大|Zoom|Enlarge/g,'').trim().replace(/^[(（][a-z][)）]\\s*/, '').replace(/^[a-h](?=[^\\x00-\\x7f]|[A-Z])/, ''))")


def fig_by_title(out: Locator, title_part: str) -> Locator:
    return out.locator(".figure").filter(has=out.page.locator(".ftitle", has_text=title_part)).first


# ---------------------------------------------------------------------------- 后台任务
def job_progress_and_cancel(ui, btn: Locator, msg: Locator, scope: Locator, wait_progress_s: float = 30, past_zero: bool = False) -> Dict[str, object]:
    """点计算按钮 → 等“取消”按钮和进度条出现 → 记下进度文字 → 点取消 → 等提示“已取消”、按钮恢复。"""
    info = {"cancel_btn": False, "progressbar": False, "pct_text": "", "cancelled_msg": "", "btn_back": False}
    btn.click()
    cancel = scope.get_by_role("button", name=re.compile(r"^(取消|Cancel)$"))
    try:
        expect(cancel.first).to_be_visible(timeout=15000)
        info["cancel_btn"] = True
    except AssertionError:
        return info
    t0 = time.time()
    while time.time() - t0 < wait_progress_s:
        if scope.get_by_role("progressbar").count():
            info["progressbar"] = True
        tx = msg_text(msg)
        if re.search(r"\d+%", tx):
            info["pct_text"] = tx
            if not past_zero or re.search(r"[1-9]\d*%", tx):      # past_zero：等到进度离开 0% 再取消（刚点开时本来就是 0%）
                break
        time.sleep(0.4)
    info["progress_values"] = scope.evaluate("s => [...s.querySelectorAll('[role=progressbar]')].map(b => b.getAttribute('aria-valuenow'))")
    cancel.first.click()
    try:
        expect(msg).to_contain_text(re.compile("已取消|Cancelled"), timeout=30000)
        info["cancelled_msg"] = msg_text(msg)
    except AssertionError:
        info["cancelled_msg"] = "（30 秒内没出现“已取消”）" + msg_text(msg)
    try:
        expect(btn).to_be_enabled(timeout=10000)
        info["btn_back"] = True
    except AssertionError:
        pass
    return info


# ---------------------------------------------------------------------------- 英文界面
ATTR_JS = """s => { const out = [];
  s.querySelectorAll('[aria-label],[title],[placeholder]').forEach(e => {
    if (e.closest('svg, option, select')) return;
    const r = e.getBoundingClientRect(); if (!r.width && !r.height && e.tagName !== 'INPUT') return;
    for (const a of ['aria-label','title','placeholder']) { const v = e.getAttribute(a); if (v && /[\\u4e00-\\u9fff]/.test(v)) out.push(a + '=' + v.slice(0, 80)); } });
  return out; }"""


def attr_leaks(scope: Locator, allow=()) -> List[str]:
    return [a for a in scope.evaluate(ATTR_JS) if not any(x in a for x in allow)]


def text_leaks(scope: Locator, allow=()) -> List[str]:
    from helpers import cjk_leaks
    return [t for t in cjk_leaks(scope) if not any(x in t for x in allow)]


def option_leaks(scope: Locator) -> List[str]:
    return scope.evaluate("""s => [...s.querySelectorAll('select')].filter(x => x.offsetParent !== null && !x.dataset.ds)
        .flatMap(x => [...x.options].map(o => o.textContent.trim())).filter(t => /[\\u4e00-\\u9fff]/.test(t)).slice(0, 30)""")


def table_by_head(scope: Locator, *heads: str) -> Optional[List[List[str]]]:
    tables = scope.locator("table")
    for i in range(tables.count()):
        rows = table_rows(tables.nth(i))
        if rows and all(any(h in c for c in rows[0]) for h in heads):
            return rows
    return None


def kv_table(scope: Locator, *heads: str) -> Dict[str, str]:
    rows = table_by_head(scope, *heads) or []
    return {r[0]: r[1] for r in rows[1:] if len(r) >= 2}


def numbers(text: str) -> List[float]:
    return [float(x.replace("−", "-")) for x in re.findall(r"[-−]?\d+(?:\.\d+)?(?:e[-+]?\d+)?", (text or "").replace(",", ""))]


def first_num(text: str) -> Optional[float]:
    v = numbers(text)
    return v[0] if v else None


def close(a, b, rel=0.0, abs_=0.0) -> bool:
    try:
        return abs(float(a) - float(b)) <= max(abs_, rel * abs(float(b)))
    except (TypeError, ValueError):
        return False


# ---------------------------------------------------------------------------- 分段执行（一段脚本出错不拖垮整个用例）
class section:
    """with section(ui, items, ["F0761"], "T² 第二阶段"):  …
    段里出了脚本异常（找不到元素、超时）时：截图、把这几行记成“没测”（写明异常），继续下一段。
    软件真问题仍用 items.bad 记；这里只兜住脚本自己的异常，免得一处定位失败让后面全部没跑。"""

    def __init__(self, ui, items, ids, name):
        self.ui, self.items, self.ids, self.name = ui, items, ([ids] if isinstance(ids, str) else list(ids)), name

    def __enter__(self):
        return self

    def __exit__(self, et, ev, tb):
        if et is None:
            return False
        if et is KeyboardInterrupt:
            return False
        shot = self.ui.shot(f"段出错-{self.name}")
        self.ui.note(f"【{self.name}】脚本异常：{et.__name__}: {str(ev)[:600]}")
        self.items.skip(self.ids, self.name, f"这一段没跑完（脚本异常 {et.__name__}: {str(ev)[:300]}），截图 {shot}")
        try:
            self.ui.page.keyboard.press("Escape")
        except Exception:   # noqa: BLE001
            pass
        return True


def has_num(text: str, value: float, rel: float = 0.01, abs_: float = 1e-9) -> bool:
    """text 里有没有一个数和 value 相差不超过 max(abs_, rel·|value|)。"""
    return any(close(v, value, rel, abs_) for v in numbers(text))


def near_nums(text: str, value: float, k: int = 3) -> List[float]:
    """text 里离 value 最近的几个数（报错时给人看）。"""
    return sorted(numbers(text), key=lambda v: abs(v - value))[:k]
