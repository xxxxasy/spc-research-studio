"""在 Mac 的独立窗口（WKWebView，和安装后的程序同一种内核）里打开控制台，用真实鼠标事件点侧栏和顶栏的菜单，看有没有反应。

用法：python tools/uishots/webkit_check.py <控制台网址（带 t=令牌）> <输出目录>
只用内置数据。每次点击前后各截一张图；结果写进 webkit.json。页面检查在 Chrome 里做，这里只补“只有 Mac 窗口里才出现”的问题。
"""
import json
import sys
import threading
import time
from pathlib import Path

import webview
from PyObjCTools import AppHelper

URL, OUT = sys.argv[1], Path(sys.argv[2])
OUT.mkdir(parents=True, exist_ok=True)
SIZE = (1360, 880)          # 和 desktop/app.py 的 WINDOW_SIZE 相同
rows, errors = [], []


def on_main(fn, timeout=20):
    done, box = threading.Event(), {}

    def run():
        try:
            box["v"] = fn(done)
        except Exception as e:   # noqa: BLE001
            box["e"] = e
            done.set()
        else:
            if box["v"] != "wait":
                done.set()
    AppHelper.callAfter(run)
    if not done.wait(timeout):
        raise TimeoutError("主线程没有回应")
    if "e" in box:
        raise box["e"]
    return box.get("v")


def native(win):
    from webview.platforms.cocoa import BrowserView
    return BrowserView.instances[win.uid]


def shot(win, name):
    import AppKit
    import WebKit

    def go(done):
        wk = native(win).webview

        def got(img, err):
            try:
                rep = AppKit.NSBitmapImageRep.imageRepWithData_(img.TIFFRepresentation())
                rep.representationUsingType_properties_(AppKit.NSBitmapImageFileTypePNG, {}).writeToFile_atomically_(str(OUT / f"{name}.png"), True)
            finally:
                done.set()
        wk.takeSnapshotWithConfiguration_completionHandler_(WebKit.WKSnapshotConfiguration.alloc().init(), got)
        return "wait"
    on_main(go)


def click(win, x, y):
    """在网页坐标 (x, y) 发一次真实的鼠标按下 / 松开（和手点一样经过 WKWebView）。"""
    import AppKit

    def go(done):
        b = native(win)
        wk, w = b.webview, b.window
        AppKit.NSApp.activateIgnoringOtherApps_(True)
        w.makeKeyAndOrderFront_(None)
        h = wk.bounds().size.height
        p = wk.convertPoint_toView_(AppKit.NSMakePoint(x, y if wk.isFlipped() else h - y), None)
        for kind in (AppKit.NSEventTypeMouseMoved, AppKit.NSEventTypeLeftMouseDown, AppKit.NSEventTypeLeftMouseUp):
            ev = AppKit.NSEvent.mouseEventWithType_location_modifierFlags_timestamp_windowNumber_context_eventNumber_clickCount_pressure_(
                kind, p, 0, AppKit.NSProcessInfo.processInfo().systemUptime(), w.windowNumber(), None, 0, 1, 1.0)
            w.sendEvent_(ev)
    on_main(go)
    time.sleep(.7)


def run_js(win, code):
    """直接交给 WKWebView 执行（pywebview 的 evaluate_js 用 eval，页面的安全策略不允许）。"""
    box = {}

    def go(done):
        def got(v, err):
            box["v"], box["e"] = v, err
            done.set()
        native(win).webview.evaluateJavaScript_completionHandler_(code, got)
        return "wait"
    on_main(go)
    if box.get("e") is not None and "unsupported type" not in str(box["e"]):
        raise RuntimeError(str(box["e"])[:300])
    return box.get("v")


def js(win, code):
    return json.loads(run_js(win, f"JSON.stringify((() => {{ {code} }})())") or "null")


SEEN = """const vis = e => { if (!e) return null; const r = e.getBoundingClientRect(), s = getComputedStyle(e); if (!r.width || s.display === 'none') return null;
  const at = (x, y) => { const t = document.elementFromPoint(x, y); return !!t && (t === e || e.contains(t)); };
  return { box: [r.left, r.top, r.right, r.bottom].map(Math.round), opacity: s.opacity, visibility: s.visibility, bg: s.backgroundColor, color: s.color, z: s.zIndex,
    onTop: [at(r.left + r.width / 2, r.top + 8), at(r.left + r.width / 2, r.top + r.height / 2), at(r.left + r.width / 2, r.bottom - 8)], text: e.innerText.slice(0, 160) }; };"""


def try_menu(win, name, btn, menu, theme):
    r = js(win, f"const b = document.querySelector({json.dumps(btn)}); if (!b) return null; b.scrollIntoView({{ block: 'nearest' }}); const r = b.getBoundingClientRect();"
                " const t = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);"
                " return { x: r.left + r.width / 2, y: r.top + r.height / 2, box: [r.left, r.top, r.right, r.bottom].map(Math.round), hit: !!t && (t === b || b.contains(t)),"
                " over: t ? t.tagName + '.' + (t.className.baseVal ?? t.className) : '', vh: innerHeight, vw: innerWidth, side: document.querySelector('.sidebar').scrollHeight }; ")
    if not r:
        rows.append({"what": name, "theme": theme, "ok": None, "why": "页面上没有这个按钮"})
        return
    run_js(win, "window.__clicks = []; if (!window.__clickLog) { window.__clickLog = 1; for (const k of ['mousedown','mouseup','click']) document.addEventListener(k, e => window.__clicks.push(k + ':' + e.target.tagName + '.' + (e.target.className.baseVal ?? e.target.className) + (e.isTrusted ? '' : ':假')), true); }")
    before = js(win, f"{SEEN} return {{ page: location.hash, theme: document.documentElement.dataset.theme, menu: vis(document.querySelector({json.dumps(menu)})) }};")
    click(win, r["x"], r["y"])
    after = js(win, f"{SEEN} return {{ page: location.hash, theme: document.documentElement.dataset.theme, menu: vis(document.querySelector({json.dumps(menu)})), clicks: window.__clicks, expanded: (document.querySelector({json.dumps(btn)}) || document.body).getAttribute('aria-expanded') }};")
    shot(win, f"wk-{name}-{theme}")
    m = after["menu"]
    rows.append({"what": name, "theme": theme, "button": r, "before": before, "after": after, "ok": bool(m and all(m["onTop"]) and m["opacity"] == "1") or before["page"] != after["page"] or before["theme"] != after["theme"]})
    run_js(win, "document.body.click()")
    time.sleep(.3)


def try_lock(win, theme):
    where = lambda q: js(win, f"const b = document.querySelector({json.dumps(q)}); if (!b || !b.getClientRects().length) return null; b.scrollIntoView({{ block: 'nearest' }}); const r = b.getBoundingClientRect(); return {{ x: r.left + r.width / 2, y: r.top + r.height / 2 }};")   # noqa: E731
    a = where("#acctBtn")
    if not a:
        return {"ok": None, "why": "没有这个按钮"}
    steps = ["点左下角"]
    click(win, a["x"], a["y"])
    m = where(".acctmenu button")
    if m:
        steps.append("弹出菜单，点第一项")
        shot(win, f"wk-lock-menu-{theme}")
        click(win, m["x"], m["y"])
    time.sleep(2.2)
    shot(win, f"wk-lock-{theme}")
    r = js(win, "const e = document.querySelector('#acNew1'), t = document.querySelector('#tab-profile'); const r = e && e.getBoundingClientRect();"
                " return { page: location.hash, shown: !!(t && !t.classList.contains('hidden')), top: r ? Math.round(r.top) : null, bottom: r ? Math.round(r.bottom) : null, vh: innerHeight, scrollY: Math.round(scrollY), full: document.documentElement.scrollHeight }; ")
    return {"ok": bool(r["shown"] and r["top"] is not None and r["top"] > 60 and r["bottom"] < r["vh"]), "steps": steps, "after": r}


def work(win):
    try:
        win.events.loaded.wait(60)
        for _ in range(120):
            if run_js(win, "!!(document.querySelector('#mainNav') && typeof goPage === 'function')"):
                break
            time.sleep(.5)
        run_js(win, "localStorage.setItem('spc-tour-done','true'); localStorage.setItem('spc-guide-seen', JSON.stringify({data:true,method:true,sim:true,empirical:true,export:true})); location.reload()")
        time.sleep(6)
        run_js(win, "document.querySelectorAll('.tourback, .coachwrap').forEach(e => e.remove()); [...document.querySelectorAll('.dp-modal')].forEach(e => e.classList.add('hidden'))")
        for theme in ("dark", "light"):
            run_js(win, f"uxSetTheme('{theme}')")
            run_js(win, "goPage('home'); 0")
            time.sleep(1.2)
            shot(win, f"wk-home-{theme}")
            for name, btn, menu in (("project", "#projMenuBtn", "#projMenu"), ("help", "#helpMenuBtn", "#helpMenu"),
                                    ("theme", "#uxThemeBtn", "#nothing")):
                run_js(win, "goPage('home'); 0")
                time.sleep(.5)
                try:
                    try_menu(win, name, btn, menu, theme)
                except Exception as e:   # noqa: BLE001
                    errors.append(f"{name}-{theme}: {type(e).__name__}: {e}")
            # 左下角（以前“本机使用”，现在“密码锁”）：点一下，再点菜单第一项（如果弹的是菜单），最后设密码的框要在屏幕里
            run_js(win, "goPage('home'); 0")
            time.sleep(.6)
            rows.append({"what": "lock", "theme": theme, **try_lock(win, theme)})
            # 侧栏模块标题：点一下能展开 / 收起
            run_js(win, "goPage('home'); 0")
            time.sleep(.5)
            run_js(win, f"uxSetTheme('{theme}')")
            for mod in ("sim", "export"):
                q = f"const m = document.querySelector('.navmod[data-mod={mod}]'), b = m.querySelector('.modhead'); b.scrollIntoView({{ block: 'nearest' }}); const r = b.getBoundingClientRect(); return {{ x: r.left + 30, y: r.top + r.height / 2, closed: m.classList.contains('collapsed') }};"
                a = js(win, q)
                click(win, a["x"], a["y"])
                b = js(win, q)
                rows.append({"what": f"module-{mod}", "theme": theme, "ok": a["closed"] != b["closed"], "before": a, "after": b})
                shot(win, f"wk-module-{mod}-{theme}")
                click(win, b["x"], b["y"])
    except Exception as e:   # noqa: BLE001
        errors.append(f"{type(e).__name__}: {e}")
    finally:
        (OUT / "webkit.json").write_text(json.dumps({"rows": rows, "errors": errors}, ensure_ascii=False, indent=1), encoding="utf-8")
        for r in rows:
            print("通过" if r["ok"] else "没有" if r["ok"] is None else "有问题", r["what"], r["theme"])
        print("错误", errors)
        win.destroy()


w = webview.create_window("SPC 科研控制台", URL, width=SIZE[0], height=SIZE[1], text_select=True)
webview.start(work, w, private_mode=True)
