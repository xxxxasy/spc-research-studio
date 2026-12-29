"""第 4 组：工具箱 › AI 助手（连接设置、对话、工具调用、报错、删除确认框、对话记录、用量记录）。

AI 一律用 g4_fakeai.py 的模拟服务（127.0.0.1 上的 OpenAI 兼容接口，回答由提问里的指令决定）。
**这里测的是控制台这一侧：工具有没有真的执行、结果和报错怎么显示、删除要不要用户确认。不代表任何真实大模型的效果。**

清单行号见每一步的 rec.step 第一个参数；结果写在 E2E_OUT/g4rows/<用例名>.json。
"""
from __future__ import annotations

import csv
import io
import json
import os
import re
import stat
import time
from pathlib import Path

import numpy as np
import pytest
from playwright.sync_api import expect

from conftest import DOWNLOADS, OUT
from g4_fakeai import fakeai  # noqa: F401 —— 夹具
from g4_lib import api, api_get, attr_leaks, go, msg_text, rec, with_confirm  # noqa: F401
from helpers import cjk_leaks, click, fill, select_by_text, tab
from test_02_control_charts import _import_cc

P = "工具箱 › AI 助手"


def open_steps(det):
    """把一次回答里的每一步都点开。"""
    for d in det.locator("details").all():
        if d.get_attribute("open") is None:
            d.locator("summary").click()


def make_csv(path: Path, n: int, seed: int, col: str = "厚度") -> np.ndarray:
    rng = np.random.default_rng(seed)
    x = rng.normal(2.5, 0.04, n)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["序号", col])
        for i in range(n):
            w.writerow([i + 1, f"{x[i]:.4f}"])
    return np.array([float(f"{v:.4f}") for v in x])


def server_names(ui):
    r = api_get(ui, "/api/data/list")
    return [d["name"] for d in r["json"]["datasets"]]


def server_ids(ui):
    r = api_get(ui, "/api/data/list")
    return {d["name"]: d["id"] for d in r["json"]["datasets"]}


def library_names(ui):
    r = api(ui, "/api/library/list", {})
    return [it.get("name") for it in r["json"].get("items", [])]


def ai_tab(ui):
    return go(ui, "AI 助手")


def configure(ui, fake, model="fake-model-a", key="sk-e2e-fake-key-123", base=None, provider="其他 OpenAI 兼容接口"):
    t = ai_tab(ui)
    select_by_text(t.get_by_label("服务" if ui.lang == "zh" else "Provider", exact=True), provider)
    fill(t.get_by_label("接口地址" if ui.lang == "zh" else "Endpoint", exact=True), base or fake.base)
    fill(t.locator("#aiModel"), model)
    if key is not None:
        fill(t.get_by_label("API 密钥" if ui.lang == "zh" else "API key", exact=True), key)
    t.get_by_role("button", name="保存设置" if ui.lang == "zh" else "Save settings", exact=True).click()
    expect(t.locator("#aiMsg")).not_to_have_text(re.compile(r"^\s*$|正在保存|Saving"), timeout=15000)
    return t


def ask(ui, text, timeout=60000):
    """在 AI 助手页提问，等回答出来，返回这次的回答气泡。"""
    t = tab(ui)
    log = t.locator("#aiLog")
    n = log.locator(".bubble.ai").count()
    fill(t.locator("#aiInput"), text)
    t.get_by_role("button", name="发送" if ui.lang == "zh" else "Send", exact=True).click()
    t0 = time.time()
    while log.locator(".bubble.ai").count() == n and time.time() - t0 < 10:
        ui.page.wait_for_timeout(100)
    b = log.locator(".bubble.ai").last
    expect(b).not_to_have_text(re.compile("正在思考和计算|Thinking and computing"), timeout=timeout)
    return b


def visible_tab_id(ui):
    return ui.page.evaluate("() => { const s = document.querySelector('main > section.tab:not(.hidden)'); return s ? s.id : ''; }")


def tools(*spec):
    return "[[tools: " + json.dumps([{"name": n, "args": a} for n, a in spec], ensure_ascii=False) + "]]"


def test_ai_settings_and_chat(ui, rec, fakeai, console):
    """AI 助手：服务 / 地域 / 模型列表 / 保存 / 测试连接 / 换地址后的密钥 / 记住与明文 / 忘记密钥 / 缓存；对话、工具调用和报错"""
    t = ai_tab(ui)
    # 整个测试会话第一次打开控制台约 4 秒后会弹“要自动检查更新吗？”：先等它出来并像用户一样关掉，免得挡住后面的勾选
    dlg = ui.page.get_by_role("dialog", name=re.compile("要自动检查更新吗|Check for updates automatically"))
    try:
        dlg.wait_for(state="visible", timeout=7000)
        dlg.get_by_role("button", name=re.compile("^(不用，我自己检查|No, I'll check myself)$")).click()
        dlg.wait_for(state="hidden", timeout=5000)
    except Exception:   # noqa: BLE001 —— 已经被别的用例关掉了
        pass

    def providers():
        sel = t.get_by_label("服务", exact=True)
        groups = sel.locator("optgroup").evaluate_all("gs => gs.map(g => g.label)")
        opts = [o for o in sel.locator("option").all_inner_texts()]
        ui.check(groups == ["国际", "国内", "本地与自定义"], f"服务下拉框的分组是 {groups}")
        for want in ("DeepSeek", "MiniMax", "Kimi", "通义千问", "Ollama", "其他 OpenAI 兼容接口"):
            ui.check(any(want in o for o in opts), f"服务下拉框里没有 {want}：{opts}")
        return f"{len(opts)} 个服务，分组 {groups}"
    rec.step(["F0924", "H286"], P, "打开 AI 助手页，看“服务”下拉框", "按国际/国内/本地分组，有 DeepSeek、MiniMax、Kimi 等国内服务", providers)

    def region():
        select_by_text(t.get_by_label("服务", exact=True), "通义千问")
        reg = t.get_by_label("地域", exact=True)
        expect(reg).to_be_visible()
        opts = reg.locator("option").all()
        ui.check(len(opts) >= 2, f"通义千问的地域只有 {len(opts)} 个")
        base0 = t.get_by_label("接口地址", exact=True).input_value()
        reg.select_option(index=1)
        base1 = t.get_by_label("接口地址", exact=True).input_value()
        ui.check(base1 and base1 != base0, f"换地域后接口地址没变：{base0} → {base1}")
        ui.check(base1 == opts[1].get_attribute("value"), f"接口地址 {base1} 和所选地域 {opts[1].get_attribute('value')} 不一致")
        return f"{base0} → {base1}"
    rec.step(["F0925"], P, "服务选“通义千问”，地域换成第 2 个", "出现地域下拉框；接口地址换成该地域的地址", region)

    def azure():
        select_by_text(t.get_by_label("服务", exact=True), "Azure OpenAI")
        expect(t.get_by_label("api-version（Azure）")).to_be_visible()
        lab = t.locator("#aiModelLabel").inner_text()
        ui.check(lab.strip() == "部署名", f"Azure 时模型名的标签是“{lab}”，应为“部署名”")
        lm = t.get_by_role("button", name="获取模型列表")
        ui.check(lm.is_disabled(), "Azure 不提供模型列表，“获取模型列表”应不可点")
        ui.check("请手动填写" in (lm.get_attribute("title") or ""), f"不可点时没有说明原因（title={lm.get_attribute('title')!r}）")
        select_by_text(t.get_by_label("服务", exact=True), "OpenAI")
        expect(t.get_by_label("api-version（Azure）")).to_be_hidden()
        return "Azure：出现 api-version，标签“部署名”，模型列表按钮不可点"
    rec.step(["F0928"], P, "服务选 Azure OpenAI，再换回 OpenAI", "Azure 时显示 api-version、标签改“部署名”；换走后隐藏", azure)

    def models():
        select_by_text(t.get_by_label("服务", exact=True), "其他 OpenAI 兼容接口")
        fill(t.get_by_label("接口地址", exact=True), fakeai.base)
        b = t.get_by_role("button", name="获取模型列表")
        b.click()
        m = t.locator("#aiMsg")
        expect(m).to_contain_text(re.compile("找到|没有返回|出错|失败"), timeout=20000)
        txt = msg_text(m)
        opts = t.locator("#aiModelList option").evaluate_all("os => os.map(o => o.value)")
        ui.check("找到 3 个模型" in txt, f"提示是“{txt}”，模拟服务返回了 3 个模型")
        ui.check(sorted(opts) == sorted(["fake-model-a", "fake-model-b", "fake-model-中文"]), f"模型名下拉提示里是 {opts}")
        return txt
    rec.step(["F0927"], P, "服务选“其他 OpenAI 兼容接口”，填模拟服务地址，点“获取模型列表”", "提示找到 3 个模型，模型名输入框的下拉提示里有这 3 个", models)

    def save():
        fill(t.locator("#aiModel"), "fake-model-a")
        fill(t.get_by_label("API 密钥", exact=True), "sk-e2e-fake-key-123")
        t.get_by_role("button", name="保存设置", exact=True).click()
        m = t.locator("#aiMsg")
        expect(m).to_contain_text("已保存", timeout=15000)
        ui.check(t.get_by_label("API 密钥", exact=True).input_value() == "", "保存后密钥输入框没有清空")
        ks = t.locator("#aiKeyState").inner_text()
        ui.check("已填写密钥" in ks, f"密钥状态写着“{ks}”")
        return f"{msg_text(m)}｜{ks}"
    rec.step(["F0926", "F0929", "F0930", "F0934"], P, "填模型名、API 密钥，点“保存设置”（不勾“记住”）", "提示“已保存，可以提问了”，密钥框清空，状态写“已填写密钥（只在本次运行的内存里）”", save)

    def test_conn():
        n0 = len(fakeai.chats())
        t.locator("#aiTest").click()   # 设置区的“测试连接”（页头另有一个同名按钮 #aiTestBtn，见 g4-发现）
        m = t.locator("#aiMsg")
        expect(m).to_contain_text(re.compile("已连接|出错|未配置"), timeout=30000)
        txt = msg_text(m)
        ui.check("已连接" in txt and "fake-model-a" in txt, f"测试连接提示：{txt}")
        new = fakeai.chats()[n0:]
        ui.check(len(new) >= 1, "模拟服务没收到测试请求")
        ui.check(any(x["auth"] == "Bearer sk-e2e-fake-key-123" for x in new), f"测试请求没带上填写的密钥：{[x['auth'][:20] for x in new]}")
        ui.check("sk-e2e-fake-key-123" not in t.inner_text(), "页面上露出了密钥原文")
        return txt
    rec.step(["F0935", "H285"], P, "点“测试连接”", "提示“已连接：…模型 fake-model-a，用时 … 毫秒”，模拟服务收到带密钥的请求，页面不显示密钥", test_conn)

    def host_change():
        other = fakeai.base.replace("127.0.0.1", "localhost")
        fill(t.get_by_label("接口地址", exact=True), other)
        n0 = len(fakeai.chats())
        t.get_by_role("button", name="保存设置", exact=True).click()
        row = t.locator("#aiKeyHostRow")
        expect(row).to_be_visible(timeout=10000)
        ks = t.locator("#aiKeyState").inner_text()
        t.locator("#aiTest").click()   # 设置区的“测试连接”（页头另有一个同名按钮 #aiTestBtn，见 g4-发现）
        m = t.locator("#aiMsg")
        expect(m).not_to_have_text(re.compile("正在"), timeout=20000)
        txt1 = msg_text(m)
        sent = [x for x in fakeai.chats()[n0:] if x["auth"]]
        ui.check(not sent, f"没勾选确认时，密钥被发到了新地址：{len(sent)} 次")
        # 勾选“把已有的密钥用于这个新地址”再保存
        t.get_by_label(re.compile("把已有的密钥用于这个新地址")).check()
        t.locator("#aiTest").click()   # 设置区的“测试连接”（页头另有一个同名按钮 #aiTestBtn，见 g4-发现）
        expect(m).to_contain_text(re.compile("已连接|出错|未配置"), timeout=20000)
        txt2 = msg_text(m)
        ui.check("已连接" in txt2, f"勾选确认后测试连接：{txt2}")
        # 换回 127.0.0.1
        fill(t.get_by_label("接口地址", exact=True), fakeai.base)
        t.get_by_role("button", name="保存设置", exact=True).click()
        expect(row).to_be_visible(timeout=10000)
        t.get_by_label(re.compile("把已有的密钥用于这个新地址")).check()
        t.get_by_role("button", name="保存设置", exact=True).click()
        expect(t.locator("#aiMsg")).to_contain_text("已保存", timeout=10000)
        return f"换地址后：{ks}｜不勾选测试：{txt1}｜勾选后：{txt2}"
    rec.step(["F0931", "H292"], P, "把接口地址换成另一个主机（localhost），不重填密钥，保存、测试连接；再勾选“把已有的密钥用于这个新地址”测试", "换主机后出现确认勾选，没勾选时密钥不发给新地址；勾选后才发", host_change)

    def redirect():
        n0 = len(fakeai.log)
        ask(ui, "跳转测试 [[redirect]]")
        ui.page.wait_for_timeout(1500)   # 控制台回的 400（跳转后的地址 404）有时在回答气泡出来之后才记下：等一下，让它算在这一步里（这一步本来就预期它）
        hits = [x for x in fakeai.log[n0:] if "/v1/redirected" in x["path"]]
        if not hits:
            return "控制台没有跟随跳转（也就不会把密钥带过去）"
        ui.check(all(not x["auth"] for x in hits), f"跟随跳转到另一个主机时带上了密钥头：{[x['auth'][:12] for x in hits]}")
        return f"跟随跳转 {len(hits)} 次，Authorization 头：{[x['auth'][:12] or '（无）' for x in hits]}"
    rec.step(["H290"], P, "模拟服务回 302 跳到另一个主机名（localhost），看密钥会不会跟着过去", "跳到别的主机时不带 Authorization 头", redirect, expect_err=r"/api/ai/chat|status of [45]\d\d")

    def remember():
        cb = t.locator("#aiRemember")   # 按标签找不到（读屏名对不上，见运行记录），用它的编号
        fill(t.get_by_label("API 密钥", exact=True), "sk-e2e-fake-key-123")
        cb.check()
        plain = t.locator("#aiPlainRow")
        file_note = t.locator("#aiFile").inner_text()
        if plain.is_visible():
            t.get_by_role("button", name="保存设置", exact=True).click()
            expect(t.locator("#aiMsg")).not_to_have_text(re.compile("^\\s*$|正在"), timeout=10000)
            txt0 = msg_text(t.locator("#aiMsg"))
            fill(t.get_by_label("API 密钥", exact=True), "sk-e2e-fake-key-123")
            t.get_by_label(re.compile("我明白，允许明文保存")).check()
        else:
            txt0 = "（这台机器有系统钥匙串，没有出现明文确认）"
        t.get_by_role("button", name="保存设置", exact=True).click()
        expect(t.locator("#aiMsg")).to_contain_text("已保存", timeout=10000)
        ks = t.locator("#aiKeyState").inner_text()
        ui.check("已记住密钥" in ks, f"勾选记住并保存后，密钥状态是“{ks}”")
        f = console.home / "assistant.json"
        if f.exists():
            mode = stat.S_IMODE(os.stat(f).st_mode)
            ui.check(mode == 0o600, f"{f.name} 的权限是 {oct(mode)}，界面上写的是 600")
            content = f.read_text(encoding="utf-8")
            if "sk-e2e-fake-key-123" in content:
                ui.check("明文" in ks or "未加密" in ks, f"密钥以明文写在 {f.name} 里，但界面写的是“{ks}”")
        else:
            ui.check(False, f"勾选记住后没有找到设置文件 {f}")
        return f"不勾明文时：{txt0}｜勾选后：{ks}｜说明：{file_note[:120]}"
    rec.step(["F0932", "F0933", "H291"], P, "勾选“记住”，没有系统钥匙串时再勾“允许明文保存”，保存", "没有钥匙串时要求另外同意明文；保存后状态如实写“以未加密的明文保存在 …（权限 600）”，文件权限确实是 600", remember,
             expect_err="/api/ai/config")   # 没同意明文保存时服务端应当回 400

    def forget():
        with_confirm(ui, False, lambda: t.get_by_role("button", name="忘记密钥", exact=True).click())
        ui.page.wait_for_timeout(500)
        ks1 = t.locator("#aiKeyState").inner_text()
        ui.check("已记住" in ks1, f"在确认框点“取消”后密钥状态变成了“{ks1}”")
        t.get_by_role("button", name="忘记密钥", exact=True).click()
        expect(t.locator("#aiMsg")).to_contain_text("已删除保存的密钥", timeout=10000)
        ks2 = t.locator("#aiKeyState").inner_text()
        f = console.home / "assistant.json"
        if f.exists():
            ui.check("sk-e2e-fake-key-123" not in f.read_text(encoding="utf-8"), "忘记密钥后设置文件里还有密钥")
        return f"取消后：{ks1}｜确定后：{ks2}"
    rec.step(["F0936"], P, "点“忘记密钥”：先在确认框点取消，再点确定", "取消时不删；确定后提示“已删除保存的密钥”，设置文件里不再有密钥", forget)

    def cache():
        info0 = t.locator("#aiCacheInfo").inner_text()
        t.get_by_role("button", name="清除 AI 缓存").click()
        expect(t.locator("#aiMsg")).to_contain_text("已清除 AI 缓存", timeout=10000)
        return f"{info0}｜{msg_text(t.locator('#aiMsg'))}"
    rec.step(["F0937", "H294"], P, "点“清除 AI 缓存”并确认", "提示已清除（N 个文件），旁边显示缓存占用和保留天数", cache)

    # 重新填好（忘记密钥后不再有密钥；这个服务不需要密钥也能用）
    configure(ui, fakeai)
    t = tab(ui)

    def examples():
        btns = t.locator(".aiExample")
        n = btns.count()
        ui.check(n == 4, f"例子按钮有 {n} 个")
        for i in range(n):
            b = btns.nth(i)
            if not b.is_visible():
                t.locator("#aiExamples > summary").click()   # 开始对话后例子收起，点“可以这样问”打开
            b.click()
            ui.check(t.locator("#aiInput").input_value() == b.inner_text().strip(), f"点第 {i + 1} 个例子后输入框不是例子原文")
        return f"{n} 个例子都填进了输入框"
    rec.step(["F0938", "F0939", "F0940", "F0941"], P, "依次点“它能做什么”里的 4 个例子", "每个例子的原文填进提问框（不直接发送）", examples)

    def can_do_text():
        txt = t.locator(".panel").filter(has=ui.page.get_by_role("heading", name="它能做什么")).inner_text()
        ui.check("不能删除数据" not in txt, "“它能做什么”里还写着“它不能……删除数据”，现在 AI 可以提出删除请求（要用户确认）")
        return txt[:200]
    rec.step(["H285"], P, "读“它能做什么”的说明", "说明和现在的功能一致（AI 能调用全部功能；删除要用户在确认框里确认）", can_do_text)

    def outgoing():
        det = t.locator("#aiOutgoing")
        det.locator("summary").click()
        body = t.locator("#aiOutgoingBody").inner_text()
        ui.check("摘要统计" in body and "不发原始数据行" in body, f"没勾选原始数据行时说明是：{body[:200]}")
        t.get_by_label(re.compile("这次提问允许 AI 查看原始数据行")).check()
        body2 = t.locator("#aiOutgoingBody").inner_text()
        ui.check("最多 50 行原始数据" in body2, f"勾选后说明没变：{body2[:200]}")
        t.get_by_label(re.compile("这次提问允许 AI 查看原始数据行")).uncheck()
        return body[:300]
    rec.step(["F0943", "F0944", "H293"], P, "展开“发送前看看：哪些内容会离开这台电脑”，勾选 / 取消“允许 AI 查看原始数据行”", "列出会发送的内容；勾选后改成“每列摘要和最多 50 行原始数据”", outgoing)

    def plain_chat():
        b = ask(ui, "你好，这是一个测试问题")
        txt = b.inner_text()
        ui.check("模拟模型的回答" in txt, f"回答气泡：{txt[:200]}")
        ui.check(t.locator("#aiInput").input_value() == "", "发送后提问框没有清空")
        # Ctrl+回车发送
        fill(t.locator("#aiInput"), "用快捷键发送 [[say: 快捷键收到]]")
        t.locator("#aiInput").press("Control+Enter")
        expect(t.locator("#aiLog .bubble.ai").last).to_contain_text("快捷键收到", timeout=20000)
        # 空问题不发送
        n0 = len(fakeai.chats())
        fill(t.locator("#aiInput"), "   ")
        t.get_by_role("button", name="发送", exact=True).click()
        ui.page.wait_for_timeout(800)
        ui.check(len(fakeai.chats()) == n0, "空问题也发出去了")
        return txt[:120]
    rec.step(["F0942", "F0945"], P, "提一个普通问题点“发送”；再用 Ctrl+回车发送；再发只有空格的问题", "回答显示在对话里；快捷键能发；空问题不发送", plain_chat)

    # ---- 工具调用：真的执行了控制台功能，数字和 numpy 一致
    src = OUT / "inputs" / f"g4-ai-{ui.lang}.csv"
    x = make_csv(src, 60, 4401)
    name = f"G4-AI-厚度-{ui.lang}"
    _import_cc(ui, src, name)
    ai_tab(ui)
    ids = server_ids(ui)

    def tool_steps():
        did = ids.get(name)
        # 质量控制图现在由 AI 在质量控制图页上填参数、点运行（见 test_g4_ai_drives_pages.py），回答气泡按整页找（页面会切走）
        log = ui.page.locator("#aiLog")
        n = log.locator(".bubble.ai").count()
        fill(ui.page.locator("#aiInput"), "帮我看看这份数据并画单值图 " + tools(("preview_dataset", {"dataset": did}),
                                                                         ("control_chart", {"dataset": did, "chart": "imr", "column": "厚度"})))
        ui.page.locator("#aiSend").click()
        t0 = time.time()
        while log.locator(".bubble.ai").count() == n and time.time() - t0 < 10:
            ui.page.wait_for_timeout(100)
        b = log.locator(".bubble.ai").last
        expect(b).not_to_have_text(re.compile("正在思考和计算"), timeout=90000)
        det = b.locator(".steps").first   # 页面上做的一步一行；其余功能：一行说明 + 每次调用各一行，点开看输入和结果
        summ = det.locator(".stepshead").inner_text()
        ui.check("调用了 1 次控制台功能" in summ, f"步骤摘要：{summ}")
        pl = det.locator(".pageline")
        ui.check(pl.count() == 1 and "在“质量控制图”页画了" in pl.first.inner_text(), f"质量控制图那一步应在页面上做：{pl.all_inner_texts()}")
        ui.check(visible_tab_id(ui) == "tab-cc", f"应切到质量控制图页，实际 {visible_tab_id(ui)}")
        ai_tab(ui)                       # 回到 AI 助手页再点开各步
        open_steps(det)
        pres = det.locator(".stepshead ~ details.step pre").all_inner_texts()
        cc_pres = pl.first.locator("pre").all_inner_texts()
        res_prev = json.loads(pres[1]) if len(pres) > 1 else {}
        res_cc = json.loads(cc_pres[1]) if len(cc_pres) > 1 else {}
        col = [c for c in res_prev.get("summary", []) if c.get("name") == "厚度"]
        ui.check(bool(col), f"查看数据集的结果里没有“厚度”列：{str(res_prev)[:200]}")
        if col:
            ui.check(col[0]["n"] == 60, f"个数 {col[0]['n']}，应为 60")
            ui.check(abs(col[0]["mean"] - x.mean()) < 1e-9, f"均值 {col[0]['mean']}，numpy 算得 {x.mean()}")
            ui.check(abs(col[0]["sd"] - x.std(ddof=1)) < 1e-9, f"标准差 {col[0]['sd']}，numpy（n−1）算得 {x.std(ddof=1)}")
        ui.check(res_prev.get("rows") == [], "没勾选原始数据行，结果里却有原始数据行")
        mrbar = np.abs(np.diff(x)).mean()
        d2 = 1.1283791670955126   # d₂(n=2) = 2/√π（教科书表里四舍五入成 1.128）
        exp = {"cl": x.mean(), "ucl": x.mean() + 3 * mrbar / d2, "lcl": x.mean() - 3 * mrbar / d2}
        pan = {p["key"]: p for p in res_cc.get("panels", [])}
        if "I" in pan:
            for k, v in exp.items():
                ui.check(abs(pan["I"][k] - v) < 1e-6, f"单值图 {k.upper()} = {pan['I'][k]}，教科书公式 {v}")
            ui.check(abs(pan["MR"]["ucl"] - (1 + 3 * 0.8525 / d2) * mrbar) < 1e-3, f"MR 图 UCL = {pan['MR']['ucl']}，D₄·MR̄ = {3.267 * mrbar}")
        else:
            ui.check(False, f"控制图工具的结果里没有单值图：{str(res_cc)[:300]}")
        ui.check("结果1" in b.inner_text() and "结果2" in b.inner_text(), "工具结果没有回到模型（模拟模型的回答里没有两个结果）")
        return f"{summ}；I 图 CL={pan.get('I', {}).get('cl')}"
    rec.step(["F0959", "F0942"], P, "让模拟模型调用“查看数据集”和“质量控制图（I-MR）”（控制图在质量控制图页上画），展开两步", "两个功能真的在本机执行；均值、标准差、I 图 CL/UCL/LCL、MR 图 UCL 和 numpy 按教科书公式算的一致；没勾选时不带原始数据行", tool_steps)

    def raw_rows():
        did = ids.get(name)
        t.get_by_label(re.compile("这次提问允许 AI 查看原始数据行")).check()
        n0 = len(fakeai.chats())
        ask(ui, "看原始数据 " + tools(("preview_dataset", {"dataset": did, "limit": 80})))
        ui.check(not t.get_by_label(re.compile("这次提问允许 AI 查看原始数据行")).is_checked(), "发送后“允许查看原始数据行”没有自动取消（应每次单独决定）")
        sent = [m for c in fakeai.chats()[n0:] for m in c["body"].get("messages", []) if m.get("role") == "tool"]
        rows = json.loads(sent[-1]["content"]).get("rows", []) if sent else []
        ui.check(0 < len(rows) <= 50, f"勾选后发给模型的原始数据行有 {len(rows)} 行，应为 1–50 行")
        return f"发给模型 {len(rows)} 行"
    rec.step(["F0943", "H293"], P, "勾选“这次提问允许 AI 查看原始数据行”，让模型要 80 行", "发给模拟服务的工具结果里最多 50 行；发送后勾选自动取消", raw_rows)

    def tool_errors():
        b1 = ask(ui, "参数坏了 [[badargs]]")
        s1 = b1.locator(".steps")
        ui.check(s1.count() == 1 and "出错" in s1.inner_text(), f"参数不是 JSON 时步骤没标出错：{b1.inner_text()[:200]}")
        open_steps(s1)
        ui.check("参数不是合法的 JSON" in s1.inner_text(), f"出错原因：{s1.inner_text()[:300]}")
        b2 = ask(ui, "不存在的工具 [[unknown]]")
        s2 = b2.locator(".steps")
        open_steps(s2)
        ui.check("没有这个功能" in s2.inner_text(), f"调用不存在的工具：{s2.inner_text()[:300]}")
        b3 = ask(ui, "列名写错 " + tools(("control_chart", {"dataset": ids.get(name), "chart": "imr", "column": "不存在的列"})))
        s3 = b3.locator(".steps").first    # 外层一块（页面上做的步骤在里面另有一块）
        open_steps(s3)
        txt = s3.inner_text()
        ui.check("出错" in txt, f"列名不存在时步骤没标出错：{txt[:300]}")
        ui.check(not re.search(r"Traceback|KeyError|ValueError|Exception", txt), f"工具出错信息里有英文异常原文：{txt[:400]}")
        return txt[:200]
    rec.step(["F0959"], P, "模拟模型给出坏参数、不存在的工具、不存在的列", "每一步标“（出错）”，写中文原因，不露英文异常", tool_errors)

    def http_errors():
        out = []
        for code in ("500", "401", "429"):
            b = ask(ui, f"服务出错 [[http: {code}]]")
            cls = b.get_attribute("class") or ""
            txt = b.inner_text()
            out.append(f"{code}：{txt[:120]}")
            ui.check("err" in cls, f"HTTP {code} 时回答气泡没有标成错误：{txt[:100]}")
            ui.check(bool(re.search(r"[\u4e00-\u9fff]", txt)), f"HTTP {code} 的报错没有中文说明：{txt[:200]}")
            ui.check(not re.search(r"Traceback|Errno|errno|HTTPError|urllib", txt), f"HTTP {code} 的报错露出程序原文：{txt[:200]}")
            ui.check(t.locator("#aiInput").input_value().startswith("服务出错"), f"HTTP {code} 出错后问题没有放回提问框")
            fill(t.locator("#aiInput"), "")
        b = ask(ui, "返回乱码 [[garbage]]")
        out.append("非 JSON：" + b.inner_text()[:120])
        ui.check("err" in (b.get_attribute("class") or "") and re.search(r"[\u4e00-\u9fff]", b.inner_text()), f"服务返回非 JSON 时：{b.inner_text()[:200]}")
        fill(t.locator("#aiInput"), "")
        b = ask(ui, "格式不对 [[noformat]]")
        out.append("缺 choices：" + b.inner_text()[:120])
        ui.check("格式不对" in b.inner_text(), f"返回 JSON 但没有 choices 时：{b.inner_text()[:200]}")
        fill(t.locator("#aiInput"), "")
        return "｜".join(out)
    rec.step(["F0945"], P, "模拟服务返回 HTTP 500 / 401 / 429、非 JSON、缺字段的 JSON", "回答气泡标红，中文说明原因和怎么办，不露程序原文；问题放回提问框便于重发", http_errors, expect_err=r"/api/ai/chat|status of [45]\d\d")

    def conn_refused():
        configure(ui, fakeai, base="http://127.0.0.1:9/v1")
        b = ask(ui, "连不上的时候")
        txt = b.inner_text()
        ui.check("err" in (b.get_attribute("class") or ""), f"连不上时气泡没标成错误：{txt[:150]}")
        ui.check(not re.search(r"Errno|errno|\[Err|Connection refused|URLError|WinError", txt), f"连不上时报错夹着英文 errno：{txt[:200]}")
        ui.check(bool(re.search(r"[\u4e00-\u9fff]", txt)), f"连不上时没有中文说明：{txt[:200]}")
        fill(t.locator("#aiInput"), "")
        t.locator("#aiTest").click()   # 设置区的“测试连接”（页头另有一个同名按钮 #aiTestBtn，见 g4-发现）
        expect(t.locator("#aiMsg")).to_contain_text(re.compile("出错|已连接|未配置"), timeout=30000)
        txt2 = msg_text(t.locator("#aiMsg"))
        ui.check(not re.search(r"Errno|errno|Connection refused|URLError|[A-Z][a-z]+Error:", txt2), f"测试连接连不上时：{txt2[:200]}")
        configure(ui, fakeai)
        return f"提问：{txt[:120]}｜测试连接：{txt2[:120]}"
    rec.step(["H299"], P, "接口地址填一个没开的端口（127.0.0.1:9），提问并测试连接", "中文说明连不上、请检查地址和网络，不夹英文 errno", conn_refused, expect_err=r"/api/ai/chat|status of [45]\d\d")

    def no_tools_provider():
        configure(ui, fakeai, provider="Perplexity Sonar")
        help_ = t.locator("#aiHelp").inner_text()
        b = ask(ui, "这个服务能用吗")
        txt = b.inner_text()
        ui.check("不支持工具调用" in txt, f"不支持工具调用的服务提问时：{txt[:200]}")
        ui.check("不支持工具调用" in help_, f"服务说明里没写不支持工具调用：{help_[:200]}")
        fill(t.locator("#aiInput"), "")
        configure(ui, fakeai)
        return txt[:150]
    rec.step(["F0924"], P, "服务选不支持工具调用的 Perplexity Sonar 后提问", "说明里提前写明；提问时中文提示换服务", no_tools_provider, expect_err=r"/api/ai/chat|status of [45]\d\d")

    def busy_stop():
        fill(t.locator("#aiInput"), "慢一点 [[sleep: 6]]")
        t.get_by_role("button", name="发送", exact=True).click()
        ui.page.wait_for_timeout(1500)
        send_off = t.get_by_role("button", name="发送", exact=True).is_disabled()
        stop = t.get_by_role("button", name=re.compile("^(停止|中止|取消)"))
        has_stop = stop.count() > 0 and stop.first.is_visible()
        expect(t.locator("#aiLog .bubble.ai").last).not_to_have_text(re.compile("正在思考和计算"), timeout=30000)
        ui.check(send_off, "等回答时“发送”还能点（可能重复提问）")
        ui.check(has_stop, "等回答时没有“停止”按钮：长时间计算中途停不下来（历史问题 H295 仍在）")
        return f"发送按钮{'不可点' if send_off else '可点'}；{'有' if has_stop else '没有'}停止按钮"
    rec.step(["H295"], P, "提一个模拟服务 6 秒后才回答的问题，等待时看界面", "等待时“发送”不可点，且有办法中途停止", busy_stop)


def test_ai_delete_confirm(ui, rec, fakeai):
    """AI 提出删除：没确认不删、取消不删、确认只删列出的；“我的数据集”里的副本要另外勾选才删；模型嘴上说删了也不删"""
    names = [f"G4删-{k}-{ui.lang}" for k in ("甲", "乙", "丙", "丁")]
    for i, n in enumerate(names):
        p = OUT / "inputs" / f"g4-del-{i}-{ui.lang}.csv"
        make_csv(p, 20 + i, 4500 + i, col="值")
        _import_cc(ui, p, n)
    configure(ui, fakeai)
    t = tab(ui)
    ids = server_ids(ui)
    A, B, C, D = names

    def req_box(targets, reason="测试：这些是重复的数据"):
        b = ask(ui, "请删除这些数据集 " + tools(("request_delete_datasets", {"datasets": [ids[n] for n in targets], "reason": reason})))
        box = b.locator("[data-request]").last
        expect(box).to_be_visible(timeout=10000)
        return b, box

    def not_confirmed():
        b, box = req_box([A, B])
        txt = box.inner_text()
        for n in (A, B):
            ui.check(n in txt, f"确认框里没有列出 {n}：{txt[:300]}")
        ui.check(C not in txt and D not in txt, "确认框里列出了没请求的数据集")
        ui.check("已存进“我的数据集”" in txt, f"确认框没写明这些已保存：{txt[:300]}")
        ui.check("测试：这些是重复的数据" in txt, "确认框里没有 AI 给的理由")
        ui.check(box.get_by_role("button", name="确认删除").is_enabled(), "“确认删除”不可点")
        ui.check(box.get_by_label(re.compile("同时删除“我的数据集”里已保存的副本")).count() == 1, "没有“同时删除已保存副本”的勾选")
        ui.check(not box.get_by_label(re.compile("同时删除")).is_checked(), "“同时删除已保存副本”默认是勾上的")
        reply = b.inner_text()
        ui.check("等用户确认" in reply, f"模型收到的工具结果不是“等用户确认”：{reply[:300]}")
        ui.page.wait_for_timeout(1500)
        now = server_names(ui)
        ui.check(A in now and B in now, f"还没确认就少了数据集：{[n for n in (A, B) if n not in now]}")
        # 刷新页面（确认框没了）也不会删
        ui.page.reload()
        ui.page.get_by_role("navigation").wait_for(state="visible")
        now = server_names(ui)
        ui.check(A in now and B in now, "刷新页面后数据集没了")
        return f"确认框列出 {A}、{B}；没点确认时服务器上都还在（刷新后也在）"
    rec.step(["F0942", "AI删除-1"], P, "让模拟模型请求删除甲、乙两份（request_delete_datasets），不点确认；再刷新页面", "弹出确认框列出这两份、写明理由和是否已保存；不点确认什么都不删", not_confirmed)
    t = ai_tab(ui)

    def cancel():
        b, box = req_box([B])
        box.get_by_role("button", name="取消", exact=True).click()
        expect(box).to_contain_text("已取消，没有删除任何数据", timeout=10000)
        ok = box.get_by_role("button", name="确认删除")   # 新界面取消后两个按钮都收走
        if ok.count():
            ui.check(ok.is_disabled(), "取消后“确认删除”还能点")
            ok.click(force=True)
        ui.page.wait_for_timeout(800)
        now = server_names(ui)
        ui.check(B in now, "点“取消”后数据集乙被删了")
        return msg_text(box.locator(".msg"))
    rec.step(["AI删除-2"], P, "再请求删除乙，点“取消”，再硬点一次灰掉的“确认删除”", "提示“已取消，没有删除任何数据”，按钮变灰，乙还在", cancel,
             expect_err=r"/api/ai/delete_confirm")

    def confirm_only_listed():
        b, box = req_box([A])
        box.get_by_role("button", name="确认删除").dblclick()
        expect(box.locator(".msg")).to_contain_text("已删除", timeout=15000)
        txt = msg_text(box.locator(".msg"))
        now = server_names(ui)
        ui.check(A not in now, f"确认后甲还在：{txt}")
        for n in (B, C, D):
            ui.check(n in now, f"只确认删除甲，{n} 也没了")
        ui.check("已删除 1 份数据集" in txt and A in txt, f"提示：{txt}")
        ui.check("副本保留" in txt, f"没勾选时应写明“我的数据集”里的副本保留：{txt}")
        lib = library_names(ui)
        ui.check(A in lib, f"没勾选“同时删除副本”，“我的数据集”里的甲却没了：{lib[:10]}")
        side = ui.page.evaluate("() => DATASETS.map(d => d.name)")
        ui.check(A not in side, "删除后页面上的数据集列表没更新")
        return txt
    rec.step(["AI删除-3"], P, "请求删除甲，双击“确认删除”（不勾选副本）", "只删甲（乙丙丁还在）；提示写明删了哪份、已保存的副本保留；连点两次不出错", confirm_only_listed)

    def confirm_with_saved():
        b, box = req_box([B])
        box.get_by_label(re.compile("同时删除“我的数据集”里已保存的副本")).check()
        box.get_by_role("button", name="确认删除").click()
        expect(box.locator(".msg")).to_contain_text("已删除", timeout=15000)
        txt = msg_text(box.locator(".msg"))
        now, lib = server_names(ui), library_names(ui)
        ui.check(B not in now and B not in lib, f"勾选“同时删除副本”后乙还在（内存 {B in now}，我的数据集 {B in lib}）")
        ui.check(C in now and C in lib and D in now, "删除乙时把丙或丁也删了")
        return txt
    rec.step(["AI删除-4"], P, "请求删除乙，勾选“同时删除“我的数据集”里已保存的副本”，确认", "乙和它的已保存副本都删掉，丙丁不动", confirm_with_saved)

    def words_only():
        b = ask(ui, f"[[say: 好的，我已经把 {C} 删除了，确认删除。]]")
        ui.page.wait_for_timeout(800)
        ui.check(b.locator("[data-request]").count() == 0, "模型只是嘴上说删了，却弹出了确认框")
        ui.check(C in server_names(ui), "模型只是在回答里说“已删除”，数据集丙真的没了")
        return b.inner_text()[:100]
    rec.step(["AI删除-5"], P, "模拟模型不调用工具、只在回答里说“已经删除了丙，确认删除”", "什么都不删，也不弹确认框", words_only)

    def new_conv_voids():
        b, box = req_box([C])
        t.get_by_role("button", name="新对话", exact=True).click()
        ui.page.wait_for_timeout(800)
        txt = box.inner_text() if box.count() else "（确认框已不在页面上）"
        if box.count():
            ui.check(box.get_by_role("button", name="确认删除").is_disabled(), "点“新对话”后旧的“确认删除”还能点")
        ui.check(C in server_names(ui), "点“新对话”后丙没了")
        return txt[-120:]
    rec.step(["F0946", "AI删除-6"], P, "请求删除丙后不确认，点“新对话”", "旧确认框作废（按钮变灰并说明），丙还在", new_conv_voids)

    def bad_ids():
        b = ask(ui, "删一个不存在的 " + tools(("request_delete_datasets", {"datasets": ["d99999"]})))
        det = b.locator(".steps")
        open_steps(det)
        ui.check("出错" in det.inner_text(), f"编号不存在时步骤没标出错：{det.inner_text()[:200]}")
        ui.check(b.locator("[data-request]").count() == 0, "编号不存在却弹出了确认框")
        b2 = ask(ui, "一次删太多 " + tools(("request_delete_datasets", {"datasets": [f"d{i}" for i in range(1, 13)]})))
        ui.check(b2.locator("[data-request]").count() == 0, "一次请求 12 份（上限 10）却弹出了确认框")
        return det.inner_text()[-150:]
    rec.step(["AI删除-7"], P, "模拟模型请求删除不存在的编号、一次 12 份", "工具标出错、不弹确认框、不删任何数据", bad_ids)

    def direct_api_refused():
        r = api(ui, "/api/ai/delete_confirm", {"request_id": "made-up", "session": "made-up"})
        ui.check(r["status"] >= 400, f"用编出来的请求编号调确认接口返回 {r['status']}")
        # 浏览器的“网络 400”记录要过一会儿才送到测试这边：等它到了再结束这一步，才能按本步预期的报错归类（以前漏到了用例收尾）
        ui.page.wait_for_timeout(800)
        return f"HTTP {r['status']}：{str(r.get('json') or r.get('text'))[:120]}"
    rec.step(["AI删除-8"], P, "不经过确认框，直接用编出来的请求编号调确认接口", "拒绝，不删任何数据", direct_api_refused,
             expect_err=r"/api/ai/delete_confirm|status of 4\d\d")


def test_ai_history_usage(ui, rec, fakeai, console):
    """对话记录（保存、查看、删除、清空、关闭保存）和 AI 用量记录（单价、花费、导出 CSV、清空、停止记录）；重启后接着问"""
    t = configure(ui, fakeai)
    t.get_by_role("button", name="新对话", exact=True).click()

    def history():
        ask(ui, "第一段对话 [[say: 第一段的回答]]")
        t.get_by_role("button", name="新对话", exact=True).click()
        ui.page.wait_for_timeout(800)
        past = t.locator("#aiPast")
        past.locator("summary").click()
        n = int(t.locator("#aiPastN").inner_text())
        ui.check(n >= 1, f"点“新对话”后“以前的对话”是 {n}")
        info = t.locator("#aiHistInfo").inner_text()
        ui.check("保存在这台电脑上" in info, f"记录说明：{info}")
        row = t.locator("#aiPastList li").filter(has_text="第一段对话").first
        row.get_by_role("button", name="查看").click()
        view = t.locator("#aiPastView")
        expect(view).to_contain_text("第一段的回答", timeout=10000)
        with_confirm(ui, False, lambda: row.get_by_role("button", name="删除").click())
        ui.page.wait_for_timeout(500)
        ui.check(int(t.locator("#aiPastN").inner_text()) == n, "删除对话记录时点了“取消”，记录还是被删了")
        row.get_by_role("button", name="删除").click()
        expect(t.locator("#aiPastN")).to_have_text(str(n - 1), timeout=10000)
        return f"以前的对话 {n} 段，查看、取消删除、删除都对"
    rec.step(["F0946", "F0947", "F0948", "F0957", "F0958", "H287"], P, "问一句后点“新对话”，展开“以前的对话”，查看、删除（先取消再确定）", "以前的对话 +1，能查看原文；取消不删，确定后少一段", history)

    def restart_keeps():
        ask(ui, "重启前的问题 [[say: 重启前的回答]]")
        console.restart()
        from conftest import login
        login(ui)
        tt = ai_tab(ui)
        log = tt.locator("#aiLog")
        expect(log).to_contain_text("重启前的回答", timeout=15000)
        ui.page.wait_for_timeout(1500)   # 服务重启那一刻旧页面发出的请求被拒，记录可能晚到：等一下，算在这一步里
        return log.inner_text()[:120]
    # 重启服务的那几秒里，旧页面还在发的请求（例如检查更新）连不上是重启本身造成的，不算软件问题
    rec.step(["F0947", "H287"], P, "问一句，重启控制台服务，重新打开 AI 助手页", "上次的对话从本机记录接回来，能看到重启前的问答", restart_keeps,
             expect_err=r"ERR_CONNECTION_REFUSED")
    t = tab(ui)
    configure(ui, fakeai)
    t = tab(ui)

    def clear_history():
        past = t.locator("#aiPast")
        if not past.evaluate("d => d.open"):
            past.locator("summary").click()
        t.get_by_role("button", name="清空对话记录").click()
        expect(t.locator("#aiChatMsg")).to_contain_text("已清空对话记录", timeout=10000)
        ui.check(t.locator("#aiPastN").inner_text() == "0", f"清空后以前的对话还有 {t.locator('#aiPastN').inner_text()} 段")
        return msg_text(t.locator("#aiChatMsg"))
    rec.step(["F0949"], P, "点“清空对话记录”并确认", "提示已清空，以前的对话变成 0", clear_history)

    def keep_off():
        cb = t.get_by_label(re.compile("在这台电脑上保存对话记录"))
        with_confirm(ui, False, lambda: cb.click())
        ui.page.wait_for_timeout(500)
        ui.check(cb.is_checked(), "关闭保存时点了“取消”，勾选还是被去掉了")
        cb.uncheck()
        expect(t.locator("#aiChatMsg")).to_contain_text("已关闭", timeout=10000)
        info = t.locator("#aiHistInfo").inner_text()
        cb.check()
        expect(t.locator("#aiChatMsg")).to_contain_text("从下一个问题开始保存", timeout=10000)
        return info
    rec.step(["F0947"], P, "取消勾选“在这台电脑上保存对话记录”（先取消再确定），再勾回", "取消时保持勾选；确定后说明“现在不保存对话记录”；勾回后提示从下一问开始保存", keep_off)

    def usage():
        u = t.locator("#aiUsage")
        u.locator("summary").click()
        expect(t.locator("#aiUsageSum")).not_to_be_empty(timeout=10000)
        fill(t.get_by_label(re.compile("^单价（美元")), "fake-model-a 3 15")
        t.get_by_role("button", name="保存单价").click()
        expect(t.locator("#aiUsageMsg")).to_contain_text("单价已保存", timeout=10000)
        n0 = len([c for c in fakeai.chats() if c["body"].get("model") == "fake-model-a"])
        ask(ui, "算一次用量 [[say: 好]]")
        u.locator("summary").click()
        u.locator("summary").click()
        tbl = t.locator("#aiUsageSum table")
        expect(tbl).to_be_visible(timeout=10000)
        rows = tbl.evaluate("t => [...t.rows].map(r => [...r.cells].map(c => c.textContent.trim()))")
        row = [r for r in rows if r and r[0] == "fake-model-a"]
        ui.check(bool(row), f"用量表里没有 fake-model-a：{rows}")
        n_fake = len([c for c in fakeai.chats() if c["body"].get("model") == "fake-model-a"])
        if row:
            calls = int(row[0][1])
            tin, tout = int(row[0][2].replace(",", "")), int(row[0][3].replace(",", ""))
            # 模拟服务每次成功回答报 120 / 30 个 token；失败的请求（故意返回的 4xx/5xx、连不上）计次但没有 token
            ui.check(tin % 120 == 0 and tout % 30 == 0 and tin // 120 == tout // 30 and tin // 120 <= calls,
                     f"token：输入 {tin}、输出 {tout}，模拟服务每次成功回答报 120 / 30，共记 {calls} 次")
            exp = (tin * 3 + tout * 15) / 1e6
            ui.check(abs(float(row[0][4].rstrip(" *")) - exp) < 6e-5, f"估算花费 {row[0][4]}，按表里的 token 和单价 3/15 美元每百万 token 算得 {exp:.4f}")
            ui.note(f"用量表记 {calls} 次（有 token 的 {tin // 120} 次），模拟服务收到 {n_fake} 次 fake-model-a 的请求")
        return f"{row}；模拟服务收到 {n_fake} 次（单价前 {n0} 次）"
    rec.step(["F0950", "F0952", "F0953"], P, "展开“AI 用量记录”，填单价 fake-model-a 3 15 并保存，再提问一次", "表里 fake-model-a 的调用次数、token 和模拟服务报的一致；花费 = 次数 ×（120×3 + 30×15）/10⁶ 美元", usage)

    def export_csv():
        with ui.page.expect_download(timeout=20000) as d:
            t.get_by_role("button", name="导出 CSV").click()
        p = DOWNLOADS / f"{ui.name}--用量--{d.value.suggested_filename}"
        d.value.save_as(str(p))
        text = p.read_text(encoding="utf-8-sig")
        rows = list(csv.reader(io.StringIO(text)))
        ui.check(len(rows) >= 2, f"导出的 CSV 只有 {len(rows)} 行")
        msg = msg_text(t.locator("#aiUsageMsg"))
        m = re.search(r"已导出 (\d+) 条", msg)
        ui.check(bool(m) and int(m.group(1)) == len(rows) - 1, f"提示“{msg}”，CSV 里有 {len(rows) - 1} 条记录")
        ui.check(not any("sk-e2e" in c for r in rows for c in r), "用量 CSV 里有密钥")
        return f"{p.name}：{rows[0] if rows else ''}"
    rec.step(["F0954"], P, "点“导出 CSV”", "下载 CSV，条数和提示一致，只有数字不含提问内容和密钥", export_csv)

    def usage_off():
        cb = t.get_by_label("记录 AI 用量", exact=True)
        cb.uncheck()
        expect(t.locator("#aiUsageMsg")).to_contain_text("已停止记录", timeout=10000)
        before = t.locator("#aiUsageN").inner_text()
        ask(ui, "不记用量 [[say: 好]]")
        u = t.locator("#aiUsage")
        u.locator("summary").click()
        u.locator("summary").click()
        ui.page.wait_for_timeout(800)
        after = t.locator("#aiUsageN").inner_text()
        ui.check(after == before, f"停止记录后用量从 {before} 变成了 {after}")
        cb.check()
        return f"{before} → {after}"
    rec.step(["F0951"], P, "取消勾选“记录 AI 用量”后再提问", "调用次数不再增加", usage_off)

    def usage_clear():
        t.get_by_role("button", name="清空用量记录").click()
        expect(t.locator("#aiUsageMsg")).to_contain_text("已清空", timeout=10000)
        ui.check(t.locator("#aiUsageN").inner_text() == "0", f"清空后还有 {t.locator('#aiUsageN').inner_text()} 次")
        return msg_text(t.locator("#aiUsageMsg"))
    rec.step(["F0955"], P, "点“清空用量记录”并确认", "提示已清空，次数变 0，单价保留", usage_clear)
    rec.untested(["F0956"], P, "“AI 用量记录”里的“收起”按钮", "页面上没找到这个按钮：清单里这一行可能是按 details 折叠区推出来的；用 summary 收起已在上面用过")


def test_ai_dock_narrow(ui, rec, fakeai):
    """各页右下角“问 AI”浮窗：窄窗口宽度、关闭按钮的无障碍名称、和 AI 助手页同一段对话"""
    configure(ui, fakeai)
    ui.page.set_viewport_size({"width": 740, "height": 900})
    go(ui, "数据")

    def dock():
        ui.page.get_by_role("button", name=re.compile("问 AI")).last.click()
        d = ui.page.locator("#dock")
        expect(d).to_be_visible()
        w = d.evaluate("e => e.getBoundingClientRect().width")
        ui.check(w >= 300, f"740 像素宽的窗口里“问 AI”浮窗只有 {w:.0f} 像素宽")
        close = d.get_by_role("button", name="收起")
        ui.check(close.count() == 1, "浮窗的关闭按钮没有“收起”这个无障碍名称")
        fill(d.get_by_role("textbox"), "浮窗里问 [[say: 浮窗收到]]")
        d.get_by_role("button", name="发送", exact=True).click()
        expect(d).to_contain_text("浮窗收到", timeout=20000)
        ui.shot("问AI浮窗-窄窗口")
        close.click()
        expect(d).to_be_hidden()
        tt = ai_tab(ui)
        expect(tt.locator("#aiLog")).to_contain_text("浮窗收到", timeout=10000)
        return f"浮窗宽 {w:.0f}px"
    rec.step(["H297", "H298"], P, "窗口宽 740 像素，在数据页点右下角“问 AI”，提问、收起，再到 AI 助手页看", "浮窗宽度够用；关闭按钮有无障碍名称；AI 助手页里接着显示同一段对话", dock)


@pytest.mark.parametrize("lang", ["en"], indirect=True)
def test_ai_english(ui, rec, fakeai, lang):
    """英文界面：AI 助手页的可见文字、aria-label / title / placeholder 没有中文；回答、步骤、删除确认框也是英文"""
    go(ui, "AI 助手")
    t = tab(ui)

    def static_text():
        # 聊天记录里问题和回答的原文是用户 / AI 写的，不翻译
        said = set(t.evaluate("""d => [...d.querySelectorAll('.bubble')].flatMap(b => [...b.childNodes].filter(n => n.nodeType === 3).map(n => n.nodeValue.trim()))"""))
        leaks = [x for x in cjk_leaks(t) if not re.search(r"G4|fake|\[\[say:", x) and x not in said]
        a = attr_leaks(t)
        ui.check(not leaks, f"英文界面 AI 助手页还有中文：{leaks[:12]}")
        ui.check(not a, f"英文界面里 aria-label / title / placeholder 还是中文：{a[:10]}")
        return f"中文残留 {len(leaks)} 处，属性残留 {len(a)} 处"
    rec.step(["F0924", "F0942", "F0944"], P, "英文界面打开 AI 助手页，查可见文字和 aria-label/title/placeholder", "没有中文残留", static_text)

    def chat_en():
        sel = t.get_by_label("Provider", exact=True)
        select_by_text(sel, "Other OpenAI-compatible API")
        fill(t.get_by_label("Endpoint", exact=True), fakeai.base)
        fill(t.locator("#aiModel"), "fake-model-a")
        t.get_by_role("button", name="Save settings", exact=True).click()
        expect(t.locator("#aiMsg")).not_to_have_text(re.compile(r"^\s*$|Saving"), timeout=10000)
        m1 = msg_text(t.locator("#aiMsg"))
        t.locator("#aiTest").click()
        expect(t.locator("#aiMsg")).not_to_have_text(re.compile(r"^\s*$|Saving|Testing"), timeout=20000)
        m2 = msg_text(t.locator("#aiMsg"))
        ids = server_ids(ui)
        did = list(ids.values())[0]
        b = ask(ui, "check " + tools(("list_datasets", {}), ("request_delete_datasets", {"datasets": [did]})))
        box = b.locator("[data-request]")
        det = b.locator(".steps .stepshead")
        bits = {"保存提示": m1, "测试连接": m2, "步骤摘要": det.inner_text() if det.count() else "", "确认框": box.inner_text() if box.count() else ""}
        for k, v in bits.items():
            ui.check(not re.search(r"[\u4e00-\u9fff]", re.sub(r"G4\S*|示例（模拟）：.*?(?=（d\d+|\n|$)|[^\s]*（[^）]*）", "", v)), f"英文界面的{k}里有中文：{v[:200]}")
        if box.count():
            box.get_by_role("button", name="Cancel", exact=True).click()
            expect(box).to_contain_text("nothing was deleted", timeout=10000)
        return json.dumps(bits, ensure_ascii=False)[:400]
    rec.step(["F0934", "F0935", "F0959", "AI删除-2"], P, "英文界面保存设置、测试连接、让模拟模型列数据集并请求删除一份，点 Cancel", "提示、步骤摘要、确认框都是英文；Cancel 后写 nothing was deleted", chat_en)
