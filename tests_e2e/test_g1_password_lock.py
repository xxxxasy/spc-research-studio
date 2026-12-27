"""g1 · 密码锁的真实流程（用一个一次性的个人文件夹，不影响其他用例）：
设一次密码（看到恢复密钥、勾“已保存”、点完成）→ 存一份数据到“我的数据集” → 重启控制台 →
打开时要求输入密码：输错有提示、进不去；输对进得去，刚才存的数据还在，而且存在硬盘上的文件已经加密。"""
from __future__ import annotations

import re
import tempfile

import pytest
import time
from pathlib import Path

from conftest import OUT, Console, open_ui

PASSWORD = "e2e-密码-Lock-2026"


def _home(ui):
    ui.page.get_by_role("navigation").wait_for(state="visible")


def test_password_lock_set_restart_unlock(request, browser):
    home = Path(tempfile.mkdtemp(prefix="spc-e2e-lock-"))
    c = Console(home, OUT / "server-lock.log")
    c.start()
    ui = open_ui(browser, c, "zh", "test_g1_password_lock")
    request.node._ui = ui
    page = ui.page
    try:
        # 1. 左下角“密码锁 · 未设置”→ 打开设置
        btn = page.locator("#acctBtn")
        ui.check(btn.count() == 1 and "未设置" in btn.inner_text(), f"左下角应有“密码锁 · 未设置”，实际：{btn.all_inner_texts()}")
        btn.click()
        page.locator("#acNew1").wait_for(state="visible", timeout=15000)
        ui.shot("密码锁-设置前")
        # 两次不一样：不设置
        page.locator("#acNew1").fill(PASSWORD)
        page.locator("#acNew2").fill(PASSWORD + "x")
        page.get_by_role("button", name=re.compile("^设置密码")).click()
        ui.check(page.get_by_text("两次输入的密码不一样").count() > 0, "两次密码不一样时应提示“两次输入的密码不一样”")
        page.locator("#acNew2").fill(PASSWORD)
        page.get_by_role("button", name=re.compile("^设置密码")).click()
        page.get_by_text("请保存恢复密钥（只显示这一次）").wait_for(timeout=60000)
        key = page.locator("pre").filter(has_text=re.compile(r"[\w-]{16,}")).last.inner_text().strip()
        ui.check(len(key) >= 16, f"恢复密钥太短或没显示：{key!r}")
        done = page.get_by_role("button", name="完成")
        ui.check(done.is_disabled(), "没勾“我已把恢复密钥保存在安全的地方”时，“完成”应不能点")
        page.get_by_text("我已把恢复密钥保存在安全的地方").click()
        ui.shot("密码锁-恢复密钥")
        done.click()
        page.wait_for_load_state("networkidle")
        _home(ui)
        st = page.locator("#lockState")
        st.wait_for(timeout=15000)
        ui.check(st.inner_text().strip() == "已设置", f"设好后左下角应写“已设置”，实际：{st.inner_text()!r}")

        # 2. 存一份数据到“我的数据集”（走公开接口，和点“保存到我的数据集”相同）
        saved = page.evaluate("""async () => {
            const csrf = (await (await fetch('/api/auth/csrf')).json()).csrf || '';
            const h = {'Content-Type': 'application/json', 'X-CSRF-Token': csrf};
            const r = await fetch('/api/data/samples', {method: 'POST', headers: h, body: '{}'});
            const list = (await (await fetch('/api/data/list')).json()).datasets || [];
            const ds = list[0];
            const s = await fetch('/api/library/save', {method: 'POST', headers: h, body: JSON.stringify({dataset: ds.id, name: '密码锁测试数据'})});
            return {status: s.status, body: await s.text(), n: list.length};
        }""")
        ui.check(saved["status"] == 200, f"存到“我的数据集”失败：{saved}")
        lib = home / "datasets"
        files = [f for f in lib.rglob("*") if f.is_file() and f.suffix in (".csv", ".json")] if lib.exists() else []
        enc = [f.name for f in files if f.read_bytes()[:8] == b"SPCENC1\n"]
        ui.note(f"“我的数据集”文件夹里 {len(files)} 个文件，其中加密的 {len(enc)} 个")
        ui.check(files and len(enc) == len(files), f"设了密码后存的数据文件应全部加密：共 {len(files)} 个，加密 {len(enc)} 个")
        ui.ctx.close()

        # 3. 重启：打开时要先输入密码
        c.restart()
        global ui2_holder
        ui2 = ui2_holder = open_ui_login(browser, c)
        p2 = ui2.page
        try:
            p2.locator("#lPass").wait_for(state="visible", timeout=20000)
            p2.screenshot(path=str(OUT / "screenshots" / "test_g1_password_lock--重启后登录页.png"))
            ui.check(p2.get_by_role("navigation").count() == 0 or not p2.get_by_role("navigation").is_visible(),
                     "设了密码后重启，没输密码不应看到控制台页面")
            p2.locator("#lPass").fill("wrong-password-123")
            p2.locator("#view-login").get_by_role("button", name="登录").click()
            time.sleep(1.5)
            ui.check("/login" in p2.url or p2.locator("#lPass").is_visible(), "输错密码不应进入控制台")
            err = p2.locator("#view-login").inner_text()
            ui.note(f"输错密码后的提示：{err[-120:]!r}")
            p2.locator("#lPass").fill(PASSWORD)
            p2.locator("#view-login").get_by_role("button", name="登录").click()
            p2.get_by_role("navigation").wait_for(state="visible", timeout=60000)
            p2.wait_for_load_state("networkidle")
            names = p2.evaluate("async () => ((await (await fetch('/api/library/list', {method: 'POST', headers: {'Content-Type': 'application/json', 'X-CSRF-Token': (await (await fetch('/api/auth/csrf')).json()).csrf || ''}, body: '{}'})).json()).items || []).map(x => x.name)")
            ui.check("密码锁测试数据" in names, f"输对密码进去后，“我的数据集”里应有刚才存的数据，实际：{names}")
            # 后台载入完成后，数据集列表里也有它（启动时自动放回）
            p2.wait_for_function("async () => { const r = await fetch('/api/startup'); const j = await r.json(); return !j.loading; }", timeout=60000)
            listed = p2.evaluate("async () => ((await (await fetch('/api/data/list')).json()).datasets || []).map(d => d.name)")
            ui.check("密码锁测试数据" in listed, f"登录后数据集列表里应有“密码锁测试数据”（启动时放回），实际：{listed[:10]}")
            p2.screenshot(path=str(OUT / "screenshots" / "test_g1_password_lock--输对密码后.png"))
        finally:
            ui2.ctx.close()
    finally:
        c.stop()
    # 输错密码那一次，登录接口按设计回 401 / 403（浏览器控制台也会记一条“Failed to load resource”）：这是预期的，不算报错
    expected = re.compile(r"/api/auth/login|status of 40[13]")
    bad = ui.problems + [p for p in getattr(ui2_holder, "problems", []) if not expected.search(p.get("text", ""))]
    msgs = []
    if ui.checks:
        msgs.append("检查没通过：\n" + "\n".join(f"  - {x}" for x in ui.checks))
    if bad:
        msgs.append("浏览器里有报错：\n" + "\n".join(f"  [{p['kind']}] {p['text'][:300]}" for p in bad[:20]))
    if msgs:
        pytest.fail("\n".join(msgs), pytrace=False)


ui2_holder = None


def open_ui_login(browser, c):
    """重启后用新的启动令牌打开：设了密码时，令牌只把人带到登录页。"""
    from conftest import _INIT, Ui, _attach
    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN", timezone_id="Asia/Shanghai")
    ctx.add_init_script(_INIT % {"en": "false"})
    ctx.set_default_timeout(20000)
    page = ctx.new_page()
    u = Ui(page, ctx, c, "zh", "test_g1_password_lock-重启")
    _attach(u, page)
    page.goto(c.login_url)
    page.wait_for_load_state("networkidle")
    return u
