"""g1 组（数据中心 › 数据、数据中心 › 因果数据集、全局部件、首页）验收用例的公用小工具。

一、怎样把用例结果对应到功能清单行和历史问题
  每个用例里，一步操作做完就调用 row(ui, ids, 步骤, 应有, ok, 实际)：
    ids   功能清单行号（F0001…）或历史问题编号（H001…），可以几个一起；
    ok    True / False / None（None = 没测，实际一栏写原因）。
  ok 为 False 时同时记一条软检查（用例最后报“有问题”）；这一步之后浏览器里新冒出来的报错（控制台 error / warning、
  未捕获异常、网络 4xx/5xx）也记到这一行上，这一行也算“有问题”。
  每个用例结束时把这些行写到  <E2E_OUT>/g1/<用例名>.json （随结果分支推回来），
  汇总脚本 tools/g1_collect.py 据此生成 验收行-g1.json 和 页面结果-g1.md。

二、模拟的 AI 服务（不调任何付费接口）
  FakeLLM：本机起一个 OpenAI 兼容的假服务（/v1/chat/completions、/v1/models），回复由规则决定：
    - 问题里有“请删除数据集「名称」”：先调 list_datasets 工具拿编号，再调 request_delete_datasets 提出删除请求，
      最后回一句话（看网页会不会弹确认框、不确认就不删）；
    - 其他问题：回“模拟回复：收到第 N 个问题”，并写明请求里有没有带页面信息；
  所有收到的请求记在 FakeLLM.received 里，用例可以检查控制台发了什么给 AI。
"""
from __future__ import annotations

import csv
import io
import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Union

import pytest
from playwright.sync_api import Locator, expect

from conftest import DOWNLOADS, OUT

G1_OUT = OUT / "g1"


# ---------------------------------------------------------------------------- 结果行
def _ids(ids: Union[str, Iterable[str]]) -> List[str]:
    return [ids] if isinstance(ids, str) else list(ids)


def row(ui, ids, step: str, want: str, ok: Optional[bool], actual: str = "", shot: Optional[str] = None) -> Optional[bool]:
    """记一行验收结果（见文件开头说明）。返回 ok。"""
    rows = ui.__dict__.setdefault("_g1rows", [])
    mark = ui.__dict__.get("_g1mark", 0)
    _move_validation_400(ui, mark)
    mark = ui.__dict__.get("_g1mark", mark)
    new = ui.problems[mark:]
    ui._g1mark = len(ui.problems)
    status = "没测" if ok is None else ("通过" if ok and not new else "有问题")
    if ok is not None and not actual:
        actual = "与应有结果一致" if ok else "不一致"
    if new and ok is not None:
        actual += "；这一步浏览器里有报错：" + " | ".join(f"[{p['kind']}] {p['text'][:300]}" for p in new[:5])
    rows.append({"ids": _ids(ids), "step": step, "want": want, "actual": actual, "status": status,
                 "shot": shot or (ui.shots[-1] if ui.shots else ""), "t": time.strftime("%H:%M:%S")})
    if ok is False:
        ui.check(False, f"[{','.join(_ids(ids))}] {step}：应为 {want}；实际 {actual}")
    return ok


_VAL400 = re.compile(r'^400 \S+ (\S+) .*"error"\s*:\s*"[^"]*[\u4e00-\u9fff]')


def _move_validation_400(ui, mark: int) -> None:
    """服务端按设计对非法输入回 400 + 中文 error（界面上的提示由用例逐条核对）：这类网络记录和浏览器为它打的
    “Failed to load resource … 400”控制台行挪到 allowed，不算浏览器报错。其他 4xx / 5xx 照旧算。
    两条记录到达的先后不定：只见到控制台行时稍等一下网络记录；见过的地址记在 ui 上，后到的控制台行也认。"""
    urls = ui.__dict__.setdefault("_val400_urls", set())
    for attempt in range(2):
        for p in ui.problems:
            m = _VAL400.search(p.get("text", "")) if p["kind"] == "http" else None
            if m:
                urls.add(m.group(1).split("?")[0])
        lone = [p for p in ui.problems[mark:] if p["kind"] == "console-error" and "status of 400" in p.get("text", "")
                and not any(u in p["text"] for u in urls)]
        if not lone or attempt:
            break
        try:
            ui.page.wait_for_timeout(400)
        except Exception:   # noqa: BLE001
            break
    if not urls:
        return
    keep, moved, n_before = [], [], 0
    for k, p in enumerate(ui.problems):
        t = p.get("text", "")
        if (p["kind"] == "http" and _VAL400.search(t)) or (p["kind"] == "console-error" and "status of 400" in t and any(u in t for u in urls)):
            moved.append(dict(p, reason="故意填错：服务端回 400 并给中文提示（提示内容由用例核对）"))
            n_before += k < mark
        else:
            keep.append(p)
    if moved:
        ui.problems[:] = keep
        ui.allowed_seen.extend(moved)
        ui._g1mark = max(0, mark - n_before)


@pytest.fixture(autouse=True)
def g1_val400_final(request):
    """用例最后一步之后、ui 夹具收尾检查之前，再挪一次最后一个 row 之后发生的预期 400。
    只对用了公共 ui 夹具的用例生效（有的用例用自己新开的控制台，不能替它多开一个 ui）。"""
    if "ui" not in request.fixturenames:
        yield
        return
    u = request.getfixturevalue("ui")   # 在这里取 ui：ui 先建好，这个夹具的收尾就排在 ui 收尾之前
    yield
    _move_validation_400(u, u.__dict__.get("_g1mark", 0))


def go_page(ui, page_key: str, sub_tab: Optional[str] = None) -> None:
    """换页：像用户一样点侧栏（以前用 page.goto('#xx') 只改地址栏的 # 部分，页面不会跟着换）。
    sub_tab：ARL 实验页顶部的分页名（如“ARL₀ 校准与偏移扫描”）。"""
    key = "sim" if page_key in ("sweep", "cmp") else page_key
    open_page(ui, key)
    ui.page.wait_for_timeout(300)
    if sub_tab:
        t = ui.page.locator("main > section.tab:not(.hidden)").get_by_role("tab", name=sub_tab)
        if not t.count():
            t = ui.page.get_by_role("tab", name=sub_tab)
        t.first.click()
        ui.page.wait_for_timeout(300)


def untested(ui, ids, step: str, why: str) -> None:
    row(ui, ids, step, "—", None, why)


@pytest.fixture(autouse=True)
def g1rec(request):
    """用例结束时把记下的行写成 JSON（不管用例通过与否）。"""
    yield
    u = getattr(request.node, "_ui", None)
    if u is None:
        return
    G1_OUT.mkdir(parents=True, exist_ok=True)
    data = {"nodeid": request.node.nodeid, "name": u.name, "lang": u.lang, "rows": u.__dict__.get("_g1rows", []),
            "checks": u.checks, "problems": u.problems, "shots": u.shots, "notes": u.notes, "dialogs": u.dialogs}
    (G1_OUT / f"{u.name}.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


# ---------------------------------------------------------------------------- 页面导航（g1 用）
def crumb(ui) -> str:
    return (ui.page.locator("#crumb").text_content() or "").strip()


def visible_tab_id(ui) -> str:
    return ui.page.evaluate("() => { const s = document.querySelector('main > section.tab:not(.hidden)'); return s ? s.id : ''; }")


def side_button(ui, page_key: str) -> Locator:
    """侧栏里某一页的按钮（模块里的按钮或底部工具图标），按 data-tab 找，返回看得见的那个。"""
    return ui.page.locator(f".sidebar button[data-tab='{page_key}']:visible").first


def open_page(ui, page_key: str) -> None:
    """像用户一样从侧栏打开一页：模块收起时先展开、在“更多”里时先点“更多”、工具箱在底部图标行。"""
    page = ui.page
    vis = page.locator(f".sidebar button[data-tab='{page_key}']:visible")
    if not vis.count():
        mod = page.locator(f".navmod:has(button[data-tab='{page_key}'])").first
        if mod.count():
            head = mod.locator(".modhead")
            if head.get_attribute("aria-expanded") == "false":
                head.click()
            more = mod.locator("button.navmore")
            if more.count() and more.get_attribute("aria-expanded") == "false" and not vis.count():
                more.click()
    vis.first.click()


def in_viewport(loc: Locator) -> bool:
    return bool(loc.evaluate("""e => { const r = e.getBoundingClientRect();
        return r.width > 0 && r.height > 0 && r.bottom > 0 && r.top < innerHeight && r.right > 0 && r.left < innerWidth; }"""))


def overlap(a: Locator, b: Locator) -> float:
    """两个元素可见矩形相交的面积（像素²）。"""
    ra, rb = a.bounding_box(), b.bounding_box()
    if not ra or not rb:
        return 0.0
    w = min(ra["x"] + ra["width"], rb["x"] + rb["width"]) - max(ra["x"], rb["x"])
    h = min(ra["y"] + ra["height"], rb["y"] + rb["height"]) - max(ra["y"], rb["y"])
    return max(0.0, w) * max(0.0, h)


def h_overflow(ui) -> int:
    """页面有没有横向溢出（文档宽度比窗口宽多少像素）。"""
    return int(ui.page.evaluate("() => document.documentElement.scrollWidth - innerWidth"))


def offscreen(ui, selector: str) -> List[str]:
    """selector 匹配的可见元素里，有哪些伸出了窗口右边或左边（返回它们的文字）。"""
    return ui.page.evaluate("""sel => [...document.querySelectorAll(sel)].filter(e => {
        const r = e.getBoundingClientRect(); const st = getComputedStyle(e);
        if (!r.width || st.display === 'none' || st.visibility === 'hidden') return false;
        return r.right > innerWidth + 1 || r.left < -1; }).map(e => (e.textContent || e.getAttribute('aria-label') || e.id || '').trim().slice(0, 40))""", selector)


def api(ui, method: str, url: str, body: Any = None):
    """用页面同一个登录状态直接调接口（只用来准备数据或读真值；界面上的检查都通过点页面做）。"""
    r = ui.page.request.fetch(ui.console.base + url, method=method,
                              headers={"Content-Type": "application/json"} if body is not None else None,
                              data=json.dumps(body) if body is not None else None)
    try:
        j = r.json()
    except Exception:   # noqa: BLE001
        j = {"_text": r.text()[:500]}
    return r.status, j


def wait_text(loc: Locator, pattern, timeout: float = 20) -> str:
    """等到元素文字匹配 pattern（字符串或正则），返回文字；超时返回最后的文字。"""
    rx = re.compile(pattern) if isinstance(pattern, str) else pattern
    end = time.time() + timeout
    t = ""
    while time.time() < end:
        try:
            t = loc.inner_text(timeout=2000)
        except Exception:   # noqa: BLE001
            t = ""
        if rx.search(t or ""):
            return t
        time.sleep(0.25)
    return t


def download(ui, do_click, label: str, timeout: int = 60000) -> Optional[Path]:
    try:
        with ui.page.expect_download(timeout=timeout) as d:
            do_click()
        dl = d.value
    except Exception as e:   # noqa: BLE001
        ui.note(f"{label}：没有下载：{str(e)[:200]}")
        return None
    path = DOWNLOADS / f"{ui.name}--{label}--{dl.suggested_filename}"
    dl.save_as(str(path))
    return path


def read_csv_text(path: Path) -> List[Dict[str, str]]:
    return list(csv.DictReader(io.StringIO(path.read_text(encoding="utf-8-sig"))))


def data_row(ui, name: str) -> Locator:
    """数据页“数据集”列表里名字正好是 name 的那一行。"""
    return ui.page.locator("#dsList tr").filter(has=ui.page.locator("td", has_text=re.compile("^" + re.escape(name) + "$"))).first


def export_dataset_csv(ui, name: str, label: str) -> Optional[Path]:
    """在数据页数据集列表里点这一行的“导出 CSV”，返回下载的文件。"""
    page = ui.page
    if page.locator("#importModal").is_visible():   # 导入成功后导入框还开着（要看提示），挡着列表：先像用户一样关掉
        page.keyboard.press("Escape")
    if not page.locator("#tab-data").is_visible():
        page.locator(".sidebar button[data-tab='data']:visible").first.click()
        expect(page.locator("#tab-data")).to_be_visible()
    r = data_row(ui, name)
    try:
        r.wait_for(timeout=15000)
    except Exception:   # noqa: BLE001
        ui.note(f"数据集列表里没有“{name}”")
        return None
    btn = r.get_by_role("button", name=re.compile("^(导出 CSV|Export CSV)$"))
    return download(ui, lambda: btn.click(), label)


# ---------------------------------------------------------------------------- 模拟的 AI 服务
class FakeLLM:
    def __init__(self):
        self.received: List[Dict[str, Any]] = []
        self.n_user = 0
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, obj, code=200):
                data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                self._send({"object": "list", "data": [{"id": "fake-model", "object": "model"}]})

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                try:
                    body = json.loads(self.rfile.read(n) or b"{}")
                except ValueError:
                    body = {}
                outer.received.append(body)
                self._send(outer.reply(body))

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.port}/v1"

    def close(self):
        self.srv.shutdown()

    @staticmethod
    def _text(m) -> str:
        c = m.get("content")
        if isinstance(c, list):
            return "".join(x.get("text", "") for x in c if isinstance(x, dict))
        return c or ""

    def reply(self, body: Dict[str, Any]) -> Dict[str, Any]:
        msgs = body.get("messages") or []
        users = [i for i, m in enumerate(msgs) if m.get("role") == "user"]
        last_u = users[-1] if users else -1
        utext = self._text(msgs[last_u]) if users else ""
        after = msgs[last_u + 1:] if users else []
        tools = {(t.get("function") or {}).get("name") for t in body.get("tools") or []}
        m = re.search(r"请删除数据集「(.+?)」", utext)
        if m and "request_delete_datasets" in tools:
            target = m.group(1)
            tool_msgs = [x for x in after if x.get("role") == "tool"]
            if not tool_msgs:
                return self._call("c1", "list_datasets", {})
            if len(tool_msgs) == 1:
                ids = re.findall(r'"id":\s*"([^"]+)",\s*"name":\s*"' + re.escape(target) + '"', tool_msgs[0].get("content") or "")
                if not ids:   # 字段顺序不同的情况
                    for blob in re.findall(r"\{[^{}]*\}", tool_msgs[0].get("content") or ""):
                        if f'"{target}"' in blob:
                            ids += re.findall(r'"id":\s*"([^"]+)"', blob)
                return self._call("c2", "request_delete_datasets", {"datasets": ids[:1] or ["不存在"], "reason": "模拟：用户要求删除"})
            return self._msg("模拟回复：已提出删除请求，请在确认框里确认；我不能替你确认。")
        self.n_user += 1
        has_ctx = "页面信息" in utext or "页提问" in utext
        if not body.get("tools") and ("analysis" in utext or "rule_based" in utext):   # “AI 增强解读”的请求
            return self._msg("模拟解读：这是模拟的 AI 增强解读，只用于测试。")
        return self._msg(f"模拟回复：收到第 {self.n_user} 个问题。" + ("请求里带了页面信息。" if has_ctx else "请求里没有页面信息。"))

    @staticmethod
    def _msg(text):
        return {"id": "x", "object": "chat.completion", "created": 0, "model": "fake-model",
                "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": text}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}}

    @staticmethod
    def _call(cid, name, args):
        return {"id": "x", "object": "chat.completion", "created": 0, "model": "fake-model",
                "choices": [{"index": 0, "finish_reason": "tool_calls", "message": {"role": "assistant", "content": "",
                             "tool_calls": [{"id": cid, "type": "function", "function": {"name": name, "arguments": json.dumps(args, ensure_ascii=False)}}]}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}}


def use_fake_llm(ui, fake: FakeLLM) -> Dict[str, Any]:
    """把控制台的 AI 服务设成本机假服务（LM Studio 类型，本机地址不需要密钥）。"""
    st, j = api(ui, "POST", "/api/ai/config", {"provider": "lmstudio", "base_url": fake.base, "model": "fake-model"})
    assert st == 200, f"设置模拟 AI 服务失败：{st} {j}"
    return j


# ---------------------------------------------------------------------------- 图的“导出 ▾”菜单
def png_info(path: Path) -> Dict[str, Any]:
    """读 PNG 文件头：宽、高、pHYs 里的 dpi（独立解析，不调软件的函数）。"""
    import struct
    b = path.read_bytes()
    if b[:8] != b"\x89PNG\r\n\x1a\n":
        return {"png": False}
    w, h = struct.unpack(">II", b[16:24])
    dpi = None
    i = 8
    while i < len(b) - 12:
        n = struct.unpack(">I", b[i:i + 4])[0]
        typ = b[i + 4:i + 8]
        if typ == b"pHYs":
            px, py, unit = struct.unpack(">IIB", b[i + 8:i + 17])
            dpi = round(px * 0.0254) if unit == 1 else None
        i += 12 + n
    return {"png": True, "w": w, "h": h, "dpi": dpi}


def export_figure(ui, fig: Locator, what: str, label: str) -> Optional[Path]:
    """点图标题旁的“导出 ▾”，选 what（SVG / PNG · 300 dpi / PNG · 600 dpi / PDF · 300 dpi），返回下载的文件。"""
    btn = fig.locator(".ftitle").get_by_role("button", name=re.compile(r"^(导出|Export) ▾$"))
    if not btn.count():
        ui.note(f"{label}：图上没有“导出 ▾”按钮")
        return None
    btn.first.scroll_into_view_if_needed()
    ui.page.wait_for_timeout(400)          # 菜单遇到页面滚动会自己关上：等滚动事件过去再点
    item = ui.page.get_by_role("menuitem", name=re.compile("^" + re.escape(what)))
    for _ in range(3):
        btn.first.click()
        try:
            item.first.wait_for(state="visible", timeout=3000)
            break
        except Exception:   # noqa: BLE001
            ui.page.wait_for_timeout(400)
    if not item.first.is_visible():
        ui.__dict__["_menu_fail"] = True
    return download(ui, lambda: item.first.click(), label)


def check_export(ui, ids, fig: Locator, fig_name: str, label: str) -> None:
    """一张图导出 SVG、PNG（300 dpi）各一次，检查文件真的能用。"""
    ui.__dict__["_menu_fail"] = False
    p = export_figure(ui, fig, "SVG", label + "-svg")
    ok, info = False, "没有下载"
    if not p and ui.__dict__.get("_menu_fail"):
        untested(ui, ids, f"图「{fig_name}」导出 ▾ → SVG", "脚本三次点“导出 ▾”都没看到菜单（同一张图的 PNG 见下一行），不算软件问题")
    else:
        if p:
            t = p.read_text(encoding="utf-8", errors="replace")
            ok = "<svg" in t[:400] and t.rstrip().endswith("</svg>") and len(t) > 500
            info = f"{p.name}，{len(t)} 字符，开头 {t[:40]!r}"
        row(ui, ids, f"图「{fig_name}」导出 ▾ → SVG", "下载一个完整的 SVG 文件", ok, info)
    p = export_figure(ui, fig, "PNG · 300 dpi", label + "-png")
    ok, info = False, "没有下载"
    if p:
        pi = png_info(p)
        ok = pi.get("png") and (pi.get("dpi") in (299, 300, 301)) and pi.get("w", 0) >= 600
        info = f"{p.name}：{pi}"
    row(ui, ids, f"图「{fig_name}」导出 ▾ → PNG · 300 dpi", "下载 PNG，文件里记的分辨率是 300 dpi，宽度 ≥ 600 像素", ok, info)
