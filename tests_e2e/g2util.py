"""g2 组用例共用的小工具：逐行记录（对应功能清单行号 / 历史问题编号）、导入数据、展开设置、读结果。

逐行记录：每个用例用 `rows` 夹具，rows.rec(编号, 操作步骤, 应有结果, 实际结果, ok) 记一行；
- ok 为 False 时同时记一条软检查（用例最后报“有问题”）；
- ok 为 None 表示“没测”（写原因）；
- 用例结束（不管中途是否出错）都把这些行写到 E2E_OUT/g2-rows/<用例名>.json，并把编号写进 junit 的 user_properties
  （g2_rows、g2_hist），summary.json 里的用例名就能对回清单。
中途抛异常没走到的行不会出现在记录里，汇总时按“没测（用例中途出错）”处理。
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Iterable, List, Optional

import pytest
from playwright.sync_api import Locator, expect

from conftest import OUT, SHOTS
from helpers import nav, tab, tr

ROWS_DIR = OUT / "g2-rows"
FAILED_TXT = "这是上一次输入的结果"
HAN = re.compile(r"[\u4e00-\u9fff]")
# 报错里不该露出的程序内部写法（英文参数名、异常类名、堆栈）
INTERNAL = re.compile(r"Traceback|Error:|Exception|KeyError|ValueError|TypeError|undefined|NaN|\bnull\b|\[object |"
                      r"\b(n_train|phase1|size|lam|bw_scale|alpha|theta0|span|fir|row_from|row_to|size_column|count_column|"
                      r"auto_exclude|limits_from|sigma_by|event_input|g_limits|t_dist|other_after|p0|mu|sigma)\b(?!\s*[=＝])")


class Rows:
    def __init__(self, ui, request):
        self.ui, self.request = ui, request
        self.items: List[dict] = []

    def rec(self, ids, step: str, want: str, got: str, ok: Optional[bool], shot: str = "") -> bool:
        ids = [ids] if isinstance(ids, str) else list(ids)
        status = "没测" if ok is None else ("通过" if ok else "有问题")
        self.items.append({"ids": ids, "step": step, "want": want, "got": str(got)[:1500], "status": status,
                           "shot": shot, "lang": self.ui.lang})
        if ok is False:
            self.ui.check(False, f"[{'、'.join(ids)}] {step}：应 {want}；实际 {str(got)[:600]}")
        return bool(ok)

    def skip(self, ids, step: str, why: str) -> None:
        self.rec(ids, step, "—", f"没测：{why}", None)

    allow_400 = False   # 用例里故意填错时设为 True：服务端按设计回 400 + 中文提示，不算浏览器报错

    def _move_validation_400(self) -> None:
        """把“故意填错 → 服务端回 400、body 里是中文 error”的网络记录，和浏览器为它打的
        “Failed to load resource … 400”控制台行，挪到 allowed（界面上的提示由用例自己逐条检查）。"""
        ui = self.ui
        keep, moved, urls = [], [], set()
        for p in ui.problems:
            t = p.get("text", "")
            if p["kind"] == "http" and t.startswith("400 ") and re.search(r'"error"\s*:\s*"[^"]*[\u4e00-\u9fff]', t):
                moved.append(p)
                urls.add(t.split()[2])
            else:
                keep.append(p)
        keep2 = []
        for p in keep:
            t = p.get("text", "")
            if p["kind"] == "console-error" and "status of 400" in t and any(u in t for u in urls):
                moved.append(p)
            else:
                keep2.append(p)
        if moved:
            ui.problems[:] = keep2
            ui.allowed_seen.extend(dict(p, reason="故意填错：服务端回 400 并给中文提示（提示内容在用例里逐条检查）") for p in moved)
            ui.note(f"故意填错引起的 400 共 {sum(1 for p in moved if p['kind'] == 'http')} 次，已按“预期”记入 allowed")

    def dump(self) -> None:
        if self.allow_400:
            self._move_validation_400()
        ROWS_DIR.mkdir(parents=True, exist_ok=True)
        name = re.sub(r"[^\w\u4e00-\u9fff\[\]-]+", "_", self.request.node.name)
        (ROWS_DIR / f"{name}.json").write_text(json.dumps({"test": self.request.node.nodeid, "rows": self.items},
                                                         ensure_ascii=False, indent=1), encoding="utf-8")
        allids = sorted({i for it in self.items for i in it["ids"]})
        self.request.node.user_properties.append(("g2_rows", ",".join(i for i in allids if i.startswith("F"))))
        self.request.node.user_properties.append(("g2_hist", ",".join(i for i in allids if i.startswith("H"))))


@pytest.fixture
def rows(ui, request):
    r = Rows(ui, request)
    yield r
    r.dump()


# ---------------------------------------------------------------------------- 页面与设置
def open_settings(ui) -> None:
    """界面重做后左侧设置会收起（要先点“改设置”）：看得到这个按钮就点一下；收起的左栏也展开。"""
    page = ui.page
    b = page.get_by_role("button", name=re.compile(r"^\s*(改设置|Edit settings)\s*$"))
    try:
        if b.count() and b.first.is_visible():
            b.first.click()
    except Exception:   # noqa: BLE001
        pass
    tab(ui).evaluate("s => s.querySelectorAll('.grid2.formcollapsed').forEach(g => { if (typeof uxSetForm === 'function') uxSetForm(g, false); else g.classList.remove('formcollapsed'); })")


TAB_KEYS = {"定义统计量 / 复现论文": "method", "质量控制图": "cc", "神经网络结构": "nn", "可解释性设计": "explain", "优化设计": "opt"}


def go(ui, zh: str) -> Locator:
    key = TAB_KEYS.get(zh)
    if key:   # 按侧栏按钮的 data-tab 找（页名里的“/”在 Playwright 的名字正则里会出错；英文界面也能用）
        b = ui.page.locator(f"nav button[data-tab='{key}']")
        if not b.first.is_visible():
            mod = ui.page.locator(f".navmod:has(button[data-tab='{key}'])").first
            if mod.count():
                head = mod.locator(".modhead")
                if head.get_attribute("aria-expanded") == "false":
                    head.click()
                more = mod.locator("button.navmore")
                if more.count() and more.get_attribute("aria-expanded") == "false" and not b.first.is_visible():
                    more.click()
        b.first.click()
        expect(tab(ui)).to_be_visible()
    else:
        nav(ui, zh)
    open_settings(ui)
    return tab(ui)


def show(loc: Locator) -> Locator:
    """把元素所在的收起面板 / <details> / 收起的左栏展开（像用户点“展开”），返回元素本身。"""
    try:
        loc.first.wait_for(state="attached", timeout=15000)
    except Exception:   # noqa: BLE001
        return loc
    for _ in range(6):
        if loc.first.is_visible():
            return loc
        mark = loc.first.evaluate("""e => {
          let n = e, target = null;
          while (n) {
            if (n.classList && n.classList.contains('pu-collapsed') && n._pu) target = n._pu.toggle;
            else if (n.tagName === 'DETAILS' && !n.open) target = n.querySelector(':scope > summary');
            else if (n.classList && n.classList.contains('formcollapsed')) { if (typeof uxSetForm === 'function') uxSetForm(n, false); }
            n = n.parentElement;
          }
          if (!target) return false;
          target.setAttribute('data-g2-reveal', '1'); return true; }""")
        if not mark:
            break
        t = loc.page.locator("[data-g2-reveal]").first
        t.click()
        t.evaluate("e => e.removeAttribute('data-g2-reveal')")
    return loc


def setv(loc: Locator, value) -> None:
    """往输入框里填值。数字框里填不成数字的东西（如“1e”“--”）时，像用户一样逐个按键，浏览器会记成 badInput。"""
    show(loc)
    v = str(value)
    typ = (loc.get_attribute("type") or "").lower()
    if typ == "number" and v not in ("",) and not re.fullmatch(r"[-+]?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?", v):
        loc.fill("")
        loc.click()
        loc.press_sequentially(v)
    else:
        loc.fill(v)
    loc.dispatch_event("change")


def pick(sel: Locator, value: str) -> None:
    show(sel)
    sel.select_option(value=value)


def import_csv(ui, path: Path, name: str) -> None:
    """数据页“导入文件”→ 选文件 → 填名称 → 导入为数据集（和用户操作一样）。"""
    page = ui.page
    nav(ui, "数据")
    tab(ui).get_by_role("button", name=tr(ui, "导入文件")).click()
    dlg = page.get_by_role("dialog", name=tr(ui, "导入文件"))
    dlg.locator("input[type=file]").set_input_files(str(path))
    nm = dlg.get_by_label(tr(ui, "数据集名称（可不填）"))
    show(nm)
    nm.fill(name)
    dlg.get_by_role("button", name=tr(ui, "导入为数据集")).click()
    expect(dlg.get_by_text(re.compile(("已导入“" if ui.lang == "zh" else "Imported “") + re.escape(name)))).to_be_visible(timeout=30000)
    page.keyboard.press("Escape")
    expect(dlg).to_be_hidden()


def ds_value(sel: Locator, name: str) -> str:
    """数据集下拉框里名称为 name 的选项的 value（选项文字是“名称（N 行）”）。"""
    deadline = time.time() + 15
    rx = re.compile("^" + re.escape(name) + r"\s*[（(]")
    while time.time() < deadline:
        for o in sel.locator("option").all():
            if rx.search((o.text_content() or "").strip()):
                return o.get_attribute("value")
        time.sleep(0.3)
    raise AssertionError(f"数据集下拉框里没有“{name}”：{[o.text_content() for o in sel.locator('option').all()][:30]}")


def pick_ds(sel: Locator, name: str) -> None:
    show(sel)
    sel.select_option(value=ds_value(sel, name))


def msg_state(m: Locator) -> tuple:
    """(是不是报错, 文字)。"""
    cls = m.get_attribute("class") or ""
    return ("err" in cls, (m.inner_text() or "").strip())


def wait_idle(btn: Locator, timeout: float = 120) -> None:
    t0 = time.time()
    try:
        expect(btn).to_be_disabled(timeout=1500)
    except AssertionError:
        pass
    expect(btn).to_be_enabled(timeout=int(max(1, timeout - (time.time() - t0)) * 1000))
    btn.page.wait_for_timeout(150)


def figures(out: Locator) -> list:
    """结果区里每张图：标题、图上标出的 CL / UCL / LCL 数字、点的个数。"""
    return out.evaluate("""o => [...o.querySelectorAll('.figure')].filter(f => !f.querySelector('svg[data-plate=dist], svg[data-plate=rules]')).map(f => {
        const t = ((f.querySelector('.ftitle > span') || f.querySelector('.ftitle') || {}).textContent || '').trim();
        const lab = {};
        f.querySelectorAll('svg text').forEach(s => { const m = (s.textContent || '').match(/^(UCL|LCL|CL)=([-−]?[\\d.]+(?:e[-+]?\\d+)?)(\\*?)/);
          if (m) lab[m[1]] = parseFloat(m[2].replace('−', '-')); });
        const texts = [...f.querySelectorAll('svg text')].map(s => (s.textContent || '').trim()).filter(Boolean);
        return { title: t, labels: lab, texts }; })""")


def kv_table(out: Locator, first_head: str = "项目") -> dict:
    """“项目 | 值”表 → 字典。"""
    return out.evaluate("""(o, h) => { const d = {};
        for (const t of o.querySelectorAll('table')) { const hd = t.rows[0] ? [...t.rows[0].cells].map(c => c.textContent.trim()) : [];
          if (hd[0] !== h) continue;
          [...t.rows].slice(1).forEach(r => { if (r.cells.length >= 2) d[r.cells[0].textContent.trim()] = r.cells[1].textContent.trim(); }); }
        return d; }""", first_head)


def stale_note(t: Locator) -> str:
    """结果上方的“旧结果 / 计算中 / 这次没算成”提示（看不见时返回空串）。"""
    n = t.locator(".rsnote:not(.hidden), [role=status].uxstale:not(.hidden)")
    out = []
    for i in range(n.count()):
        if n.nth(i).is_visible():
            out.append(n.nth(i).inner_text().strip())
    return " | ".join(out)


def field_error(loc: Locator) -> str:
    """输入框旁边贴着的红字（aria-invalid 的框后面那条 role=alert）。"""
    return loc.evaluate("""x => { const n = x._rsErr || (x.nextElementSibling && x.nextElementSibling.classList.contains('rs-fielderr') ? x.nextElementSibling : null);
        return (x.getAttribute('aria-invalid') === 'true' ? 'INVALID|' : '') + (n ? n.textContent.trim() : ''); }""")


def object_leaks(scope: Locator) -> List[str]:
    """页面上露出的“[object HTMLxxxElement]”“undefined”“NaN”这类程序写法。"""
    return scope.evaluate("""s => { const out = []; const w = document.createTreeWalker(s, NodeFilter.SHOW_TEXT);
        while (w.nextNode()) { const t = (w.currentNode.nodeValue || '').trim();
          if (/\\[object [A-Za-z]+\\]|\\bundefined\\b|\\bNaN\\b|^null$/.test(t)) out.push(t.slice(0, 80)); }
        return out.slice(0, 10); }""")


def attr_leaks(scope: Locator) -> List[str]:
    """英文界面：可见元素的 aria-label、title、placeholder 里残留的中文。"""
    return scope.evaluate("""s => { const out = [];
        s.querySelectorAll('[aria-label],[title],[placeholder]').forEach(e => {
          const r = e.getBoundingClientRect(); if (!r.width && !r.height) return;
          for (const a of ['aria-label', 'title', 'placeholder']) { const v = e.getAttribute(a);
            if (v && /[\\u4e00-\\u9fff]/.test(v)) out.push(a + '=' + v.slice(0, 60)); } });
        return [...new Set(out)].slice(0, 15); }""")


def text_leaks(scope: Locator, allow: Iterable[str] = ()) -> List[str]:
    """英文界面：可见文字里残留的中文（allow 里的片段，例如数据里的中文列名、数据集名，不算）。"""
    allow = list(allow)
    texts = scope.evaluate("""s => { const out = []; const w = document.createTreeWalker(s, NodeFilter.SHOW_TEXT);
      while (w.nextNode()) { const n = w.currentNode, p = n.parentElement; const t = (n.nodeValue || '').trim();
        if (!t || !p) continue; const st = getComputedStyle(p); const r = p.getBoundingClientRect();
        if (st.display === 'none' || st.visibility === 'hidden' || r.width === 0 || r.height === 0) continue;
        if (p.closest('script, style')) continue;
        if (/[\\u4e00-\\u9fff]/.test(t)) out.push(t.slice(0, 80)); }
      return out; }""")
    bad = []
    for s in texts:
        rest = s
        for a in sorted(allow, key=len, reverse=True):   # 长的先去掉：“间隔天数”不能先被“间隔”拆开
            rest = rest.replace(a, "")
        if HAN.search(rest):
            bad.append(s)
    return list(dict.fromkeys(bad))[:15]


def select_option_texts(scope: Locator) -> List[str]:
    """英文界面：下拉框选项里残留的中文（列名等数据由调用方过滤）。"""
    return scope.evaluate("""s => { const out = []; s.querySelectorAll('select').forEach(sel => {
        const r = sel.getBoundingClientRect(); if (!r.width) return;
        [...sel.options].forEach(o => { if (/[\\u4e00-\\u9fff]/.test(o.textContent)) out.push((sel.id || '?') + ': ' + o.textContent.trim().slice(0, 60)); });
        sel.querySelectorAll('optgroup').forEach(g => { if (/[\\u4e00-\\u9fff]/.test(g.label)) out.push((sel.id || '?') + ' 组: ' + g.label); }); });
      return out.slice(0, 20); }""")


def export_svg(ui, fig: Locator, tag: str) -> Optional[Path]:
    """点图右上角“导出 ▾”→“SVG 矢量图”，返回下载下来的文件（没有导出按钮时返回 None）。"""
    page = ui.page
    btn = fig.get_by_role("button", name=re.compile(r"^(导出|Export)\s*▾?$"))
    if not btn.count():
        btn = fig.get_by_role("button", name="SVG")
        if not btn.count():
            return None
        with page.expect_download(timeout=20000) as dl:
            btn.first.click()
    else:
        # 菜单遇到页面滚动会自己关上（figstyle.js 的 scroll 监听）：先滚到位、等滚动事件过去再点，没打开就再点一次
        btn.first.scroll_into_view_if_needed()
        page.wait_for_timeout(400)
        item = page.get_by_role("menuitem", name=re.compile(r"^SVG"))
        for _ in range(3):
            btn.first.click()
            try:
                item.first.wait_for(state="visible", timeout=3000)
                break
            except Exception:   # noqa: BLE001
                page.wait_for_timeout(400)
        with page.expect_download(timeout=20000) as dl:
            item.first.click()
    d = dl.value
    dst = OUT / "downloads" / f"{ui.name}-{tag}-{d.suggested_filename}"
    dst.parent.mkdir(parents=True, exist_ok=True)
    d.save_as(str(dst))
    return dst


def shot_el(ui, loc: Locator, label: str) -> str:
    ui._shot_no += 1
    safe = re.sub(r"[^\w\u4e00-\u9fff.-]+", "_", f"{ui.name}--{ui._shot_no:02d}-{label}")[:150] + ".png"
    try:
        loc.screenshot(path=str(SHOTS / safe))
        ui.shots.append(safe)
    except Exception as e:   # noqa: BLE001
        ui.notes.append(f"截图 {label} 失败：{e}")
    return safe


def close(a: float, b: float, rel: float = 0.003, abs_: float = 1e-4) -> bool:
    return abs(a - b) <= max(abs_, rel * max(abs(a), abs(b)))


def auto_off(t: Locator) -> None:
    """关掉“自动重算”（像用户点掉勾），免得改一个框就自动重算、和测试点的按钮抢。"""
    cb = t.get_by_label(re.compile(r"^(自动重算|Auto-recalculate)$"))
    try:
        if cb.count() and cb.first.is_checked():
            show(cb)
            cb.first.uncheck()
    except Exception:   # noqa: BLE001
        pass


# ---------------------------------------------------------------------------- 模拟的 AI 服务（不调任何付费接口）
class FakeAI:
    """测试进程里起一个本机的 OpenAI 兼容接口（/v1/models、/v1/chat/completions），回复由用例指定。
    控制台的 AI 设置里选“其他 OpenAI 兼容接口”、接口地址填 http://127.0.0.1:端口/v1，就会把请求发到这里。"""

    def __init__(self):
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        me = self
        self.calls: List[dict] = []
        self.replies: List[object] = []      # 依次用掉；用完后一直用 default
        self.default: object = "{}"

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, obj):
                b = json.dumps(obj, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

            def do_GET(self):
                me.calls.append({"method": "GET", "path": self.path})
                self._send(200, {"object": "list", "data": [{"id": "fake-model", "object": "model"}]})

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                try:
                    body = json.loads(self.rfile.read(n) or b"{}")
                except Exception:   # noqa: BLE001
                    body = {}
                me.calls.append({"method": "POST", "path": self.path, "body": body})
                r = me.replies.pop(0) if me.replies else me.default
                txt = r(body) if callable(r) else r
                if not isinstance(txt, str):
                    txt = json.dumps(txt, ensure_ascii=False)
                self._send(200, {"id": "fake", "object": "chat.completion", "model": "fake-model", "created": 0,
                                 "choices": [{"index": 0, "message": {"role": "assistant", "content": txt}, "finish_reason": "stop"}],
                                 "usage": {"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150}})

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/v1"

    def chats(self) -> List[dict]:
        return [c for c in self.calls if c["method"] == "POST"]

    def close(self):
        self.srv.shutdown()


def configure_fake_ai(ui, fake: FakeAI) -> dict:
    """把控制台的 AI 设成本机模拟服务。接口地址这个框在“AI 助手”页（别的组测），这里直接调设置接口，等同用户在那里填好。"""
    base = ui.console.base
    r = ui.page.request.post(base + "/api/ai/configure", data=json.dumps({"provider": "custom", "base_url": fake.base_url, "model": "fake-model"}),
                             headers={"Content-Type": "application/json", "Origin": base})
    assert r.ok, f"设置模拟 AI 失败：{r.status} {r.text()[:300]}"
    return r.json()
