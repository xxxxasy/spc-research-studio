"""“问 AI”接 Claude（Anthropic 接口）：用会核对 thinking 块的模拟 Claude 服务（claude_fakeai.py）在真实浏览器里走一遍。

用户 12-30 用真实密钥、模型 claude-opus-5-6，在首页“问 AI”里点“这个控制台能帮我做哪些研究？”，连续两次 HTTP 400
（thinking 块绑定在别的对话上）。原因：同一段对话里工具清单和系统提示在变（按用过的工具组加载、到上限时改系统提示）。
这里覆盖：首页两个推荐问题、中途加载工具组、连续多问、换页面再问、到上限后“继续”、停止后再问、重开控制台接回对话、
AI 在页面上操作（单条路径页）；另外截图核对“问 AI”窗口顶部在窄窗口里不再重叠。

模拟服务不是真的模型：回答由问题里的指令决定（见 spc-lab/tests/claude_binding_fake.py）。真实 Claude 服务没有测。
"""
from __future__ import annotations

import json
import re

from playwright.sync_api import expect

from claude_fakeai import claude  # noqa: F401 —— 夹具
from conftest import login
from g2util import go, show
from helpers import fill, select_by_text

MODEL = "claude-opus-5-6"
KEY = "sk-ant-e2e-fake-key-claude"


def _configure(ui, srv):
    t = go(ui, "AI 助手")
    select_by_text(t.locator("#aiProvider"), "Claude（Anthropic）")
    fill(show(t.locator("#aiBase")), srv.base)
    fill(t.locator("#aiModel"), MODEL)
    fill(t.get_by_label("API 密钥", exact=True), KEY)
    t.get_by_role("button", name="保存设置", exact=True).click()
    expect(t.locator("#aiMsg")).not_to_have_text(re.compile(r"^\s*$|正在保存"), timeout=15000)
    t.get_by_role("button", name="新对话", exact=True).click()


def _open_dock(ui, page_name):
    go(ui, page_name)
    fab = ui.page.locator("#dockFab")
    if fab.is_visible():
        fab.click()
    expect(ui.page.locator("#dock")).to_be_visible()


def _ask(ui, text=None, chip=None, timeout=60000):
    log = ui.page.locator("#dockLog")
    n0 = log.locator(".bubble.ai").count()
    if chip:
        ui.page.locator("#dockChips").get_by_role("button", name=chip, exact=True).click()
    else:
        fill(ui.page.locator("#dockInput"), text)
        ui.page.locator("#dockSend").click()
    expect(log.locator(".bubble.ai")).to_have_count(n0 + 1, timeout=timeout)
    expect(ui.page.locator("#dockSend")).to_be_enabled(timeout=timeout)
    last = log.locator(".bubble.ai").last
    return last.inner_text(), "err" in (last.get_attribute("class") or "")


def _no_errors(ui, srv, what):
    ui.check(srv.fake.errors == [], f"{what}：模拟 Claude 服务拒绝了请求：{srv.fake.errors[:1]}")


def _frozen(ui, srv, what):
    reqs = srv.fake.requests
    sysk = lambda r: "".join(b.get("text", "") for b in r.get("system") or []) if isinstance(r.get("system"), list) else r.get("system")
    tk = lambda r: sorted(json.dumps(t, ensure_ascii=False, sort_keys=True) for t in r.get("tools") or [])
    bad = [i for i, r in enumerate(reqs[1:], 1) if sysk(r) != sysk(reqs[0]) or tk(r) != tk(reqs[0])]
    ui.check(not bad, f"{what}：同一段对话里系统提示或工具变了（第 {bad[:3]} 次请求）")


def test_claude_dock_conversation(ui, claude):  # noqa: F811
    srv = claude
    _configure(ui, srv)
    srv.fake.requests.clear(); srv.fake.errors.clear()

    # 首页两个推荐问题（第一个默认剧本：先加载工具组，再调用组里的工具）
    _open_dock(ui, "首页")
    txt, err = _ask(ui, chip="这个控制台能帮我做哪些研究？")
    ui.check(not err and "模拟 Claude 的回答" in txt, f"首页第一个推荐问题应正常回答：{txt[:300]}")
    ui.check(any("load_tool_group" in json.dumps(r["messages"][-2:], ensure_ascii=False) for r in srv.fake.requests),
             "模型应在这一问里加载了工具组")
    ui.shot("首页第一个推荐问题")
    txt, err = _ask(ui, chip="研究可解释 SPC，应该从哪一页开始？")
    ui.check(not err, f"首页第二个推荐问题应正常回答：{txt[:300]}")
    _no_errors(ui, srv, "首页两个推荐问题")

    # 连续多问
    txt, err = _ask(ui, '看看数据 [[script: [[{"name": "list_datasets", "args": {}}], [{"name": "help_search", "args": {"query": "EWMA"}}]]]]')
    ui.check(not err, f"连续第三问：{txt[:300]}")
    txt, err = _ask(ui, "[[say: 好的，我知道了]]")
    ui.check(not err and "好的，我知道了" in txt, f"连续第四问：{txt[:300]}")
    ui.check(getattr(srv.fake, "streamed", 0) >= 4, f"控制台接 Claude 时应流式读取回答（流式请求 {getattr(srv.fake, 'streamed', 0)} 次）")

    # 回答写到长度上限：前两次回答写到一半就断（其中的功能调用没写完），控制台应自动接着写，不执行没写完的调用
    n0 = len(srv.fake.requests)
    txt, err = _ask(ui, "[[cut: 2]] [[say: 全部写完了。]] 写一份很长的说明")
    ui.check(not err and "长回答第 1 段" in txt and "长回答第 2 段" in txt and "全部写完了" in txt,
             f"写到长度上限后应自动接着写完：{txt[:400]}")
    ui.check("接着写了 2 次" in txt, f"回答下面应说明自动接着写了几次：{txt[-300:]}")
    ui.check(len(srv.fake.requests) - n0 == 3, f"这一问应请求 3 次（两次断了接着写），实际 {len(srv.fake.requests) - n0} 次")
    ui.check("写到一半" not in ui.page.locator("#dockLog").last.inner_text(), "没写完的功能调用不应执行")
    ui.shot("写到长度上限后自动接着写")

    # 换页面再问（另一页的推荐问题和页面工具不同）
    _open_dock(ui, "质量控制图")
    txt, err = _ask(ui, '[[script: [[{"name": "list_custom_methods", "args": {}}]]]] 换到控制图页再问')
    ui.check(not err, f"换页面再问：{txt[:300]}")

    # AI 在页面上操作：单条路径页（run_path_demo 在页面上填参数、点运行）
    # 先查参数（对话开头只有简短目录），再在页面上操作
    txt, err = _ask(ui, '[[script: [[{"name": "describe_tools", "args": {"names": ["run_path_demo"]}}], '
                        '[{"name": "run_path_demo", "args": {"fault": {"type": "mean_shift", "delta": 1}}}]]]] 画一条路径',
                    timeout=180000)
    ui.check(not err, f"AI 在页面上操作：{txt[:300]}")
    steps = ui.page.locator("#dockLog").last.inner_text()
    ui.check("查看功能参数" in steps, f"回答下面应列出“查看功能参数”这一步：{steps[-400:]}")
    ui.shot("AI 在页面上操作之后")
    _no_errors(ui, srv, "多问、换页、在页面上操作")
    _frozen(ui, srv, "多问、换页、在页面上操作")

    # 停止后再问
    _open_dock(ui, "首页")
    n0 = len(srv.fake.requests)
    fill(ui.page.locator("#dockInput"), "[[sleep: 6]] [[say: 慢慢回答]]")
    ui.page.locator("#dockSend").click()
    expect(ui.page.locator("#dockStop")).to_be_visible(timeout=10000)
    ui.page.wait_for_timeout(1500)
    ui.page.locator("#dockStop").click()
    expect(ui.page.locator("#dockSend")).to_be_enabled(timeout=30000)
    ui.page.wait_for_timeout(6000)     # 停止后服务晚到的回答不混进对话
    txt, err = _ask(ui, "[[say: 停止之后再问]]")
    ui.check(not err and "停止之后再问" in txt, f"停止后再问：{txt[:300]}")
    _no_errors(ui, srv, "停止后再问")
    ui.check(len(srv.fake.requests) > n0, "停止后再问应发出了请求")

    # 到上限后“继续”：剧本一直调用功能，每问最多请求 80 次，到上限时不让调用、请模型总结；再发“继续”接着做
    many = [[{"name": "help_search", "args": {"query": f"q{i}"}}] for i in range(3)]
    n_before = len(srv.fake.requests)
    txt, err = _ask(ui, "一直查 [[loop: 90]]", timeout=600000)
    ui.check(len(srv.fake.requests) - n_before == 80, f"每问最多请求 80 次，实际 {len(srv.fake.requests) - n_before} 次")
    ui.check(not err and "继续" in txt, f"到上限时应说明可以发“继续”：{txt[:400]}")
    txt, err = _ask(ui, "继续 [[script: " + json.dumps(many[:2]) + "]]", timeout=240000)
    ui.check(not err, f"到上限后“继续”：{txt[:300]}")
    _no_errors(ui, srv, "到上限后继续")
    _frozen(ui, srv, "整段对话")

    # 重开控制台：对话从本机记录接回（密钥只在内存里，要重新填一次），接着问
    n_req = len(srv.fake.requests)
    ui.console.restart()
    login(ui)
    _configure_keep(ui, srv)
    _open_dock(ui, "首页")
    txt, err = _ask(ui, "[[say: 重开之后接着问]]")
    ui.check(not err and "重开之后接着问" in txt, f"重开控制台后接着问：{txt[:300]}")
    last = srv.fake.requests[-1]["messages"]
    ui.check(len(last) > 4, f"重开后应接着原来的对话（这次请求带了 {len(last)} 条消息）")
    _no_errors(ui, srv, "重开控制台接回对话")
    ui.check(len(srv.fake.requests) > n_req, "重开后应发出了请求")
    ui.shot("重开控制台后接着问")


def _configure_keep(ui, srv):
    """重开后重新填密钥（不点“新对话”，保留接回的对话）。"""
    t = go(ui, "AI 助手")
    select_by_text(t.locator("#aiProvider"), "Claude（Anthropic）")
    fill(show(t.locator("#aiBase")), srv.base)
    fill(t.locator("#aiModel"), MODEL)
    fill(t.get_by_label("API 密钥", exact=True), KEY)
    t.get_by_role("button", name="保存设置", exact=True).click()
    expect(t.locator("#aiMsg")).not_to_have_text(re.compile(r"^\s*$|正在保存"), timeout=15000)


def _boxes_overlap(a, b):
    return a and b and not (a["x"] + a["width"] <= b["x"] or b["x"] + b["width"] <= a["x"]
                            or a["y"] + a["height"] <= b["y"] or b["y"] + b["height"] <= a["y"])


def test_dock_header_does_not_overlap(ui, claude):  # noqa: F811
    """“问 AI”窗口顶部：标题、“测试连接”、“已连接：…”和下面的说明在窄窗口、长错误时不压在一起。"""
    srv = claude
    _configure(ui, srv)
    page = ui.page
    for w, h in ((1280, 800), (900, 640), (700, 640)):
        page.set_viewport_size({"width": w, "height": h})
        _open_dock(ui, "首页")
        page.locator("#dockTestBtn").click()
        expect(page.locator("#dockTestOut")).to_contain_text("已连接", timeout=20000)
        # 对话里放几条很长的报错，把窗口撑满
        page.evaluate("""() => { const log = document.getElementById('dockLog');
            for (let i = 0; i < 3; i++) { const d = document.createElement('div'); d.className = 'bubble ai err';
              d.textContent = '请求被拒绝（HTTP 400）：' + 'x'.repeat(600); log.append(d); } }""")
        ids = ["dockTitle", "dockTestBtn", "dockTestOut", "dockClose", "dockCtx", "dockChips", "dockLog", "dockInput"]
        boxes = {i: page.locator("#" + i).bounding_box() for i in ids}
        pairs = [("dockTitle", "dockTestBtn"), ("dockTitle", "dockTestOut"), ("dockTestBtn", "dockTestOut"),
                 ("dockTestOut", "dockCtx"), ("dockTestBtn", "dockCtx"), ("dockTitle", "dockCtx"), ("dockCtx", "dockChips"),
                 ("dockChips", "dockLog"), ("dockLog", "dockInput"), ("dockTitle", "dockClose"), ("dockTestOut", "dockClose")]
        bad = [p for p in pairs if _boxes_overlap(boxes[p[0]], boxes[p[1]])]
        ui.check(not bad, f"窗口 {w}×{h}：“问 AI”里这些部分压在一起：{bad}")
        title_h = boxes["dockTitle"]["height"] if boxes["dockTitle"] else 0
        ui.check(title_h < 40, f"窗口 {w}×{h}：标题“问 AI · 首页”应在一行里（高 {title_h:.0f}px）")
        ui.shot(f"问AI窗口顶部-{w}x{h}")
        page.evaluate("() => document.querySelectorAll('#dockLog .bubble.err').forEach(n => n.remove())")
    page.set_viewport_size({"width": 1280, "height": 800})
