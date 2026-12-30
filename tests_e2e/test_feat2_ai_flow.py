"""feat2-ai：在网页的 AI 助手里用模拟服务走一遍多步流程（一句话 → 报告草稿），看步骤列表、停止按钮和用量显示。

AI 用 feat2_fakeai.py 的模拟服务（127.0.0.1 上的 OpenAI 兼容接口）：它每次请求只调一个控制台功能，
参数从前面的功能结果文字里取，共 10 步再作答，即 11 次请求；每次回答报输入 120、输出 30 token。
**这里测的是控制台这一侧（功能真的执行、步骤列表、停止、用量），不代表任何真实模型的效果。**

期望值都按模拟服务的脚本和它自己的请求记录算（不调软件的函数）：
- 11 次请求 → 输入 11 × 120 = 1,320 token、输出 11 × 30 = 330 token；
- 每问上限（请求 24 次、功能调用 40 次）是这次改的值，写在界面的用量说明里；
- 停止：模拟服务每次先等 2 秒；它收到第 3 次请求时点“停止”，这时已经做完 2 步。
"""
from __future__ import annotations

import json
import re
import time

from playwright.sync_api import expect

from feat2_fakeai import FLOW, TITLES, flowai  # noqa: F401 —— 夹具
from g4_lib import api_get, go
from helpers import fill, select_by_text

MODEL = "fake-flow-model"


def _configure(ui, fake):
    t = go(ui, "AI 助手")
    select_by_text(t.get_by_label("服务", exact=True), "其他 OpenAI 兼容接口")
    fill(t.get_by_label("接口地址", exact=True), fake.base)
    fill(t.locator("#aiModel"), MODEL)
    fill(t.get_by_label("API 密钥", exact=True), "sk-e2e-fake-key-feat2")
    t.get_by_role("button", name="保存设置", exact=True).click()
    expect(t.locator("#aiMsg")).not_to_have_text(re.compile(r"^\s*$|正在保存"), timeout=15000)
    t.get_by_role("button", name="新对话", exact=True).click()
    # AI 在页面上做事时会切到别的页：一直认 AI 助手页本身（不认“当前显示的页”）
    return ui.page.locator("#tab-ai")


def _usage_row(ui, t, differ_from=None):
    """展开“AI 用量记录”，读本模型那一行（调用次数、输入、输出 token）；没有时为 (0, 0, 0)。
    给了 differ_from 时等到表重新读回、和它不同为止（最多 15 秒），免得读到展开前留下的旧表。"""
    u = t.locator("#aiUsage")
    if u.get_attribute("open") is not None:
        u.locator("summary").click()
    u.locator("summary").click()
    expect(t.locator("#aiUsageSum")).not_to_be_empty(timeout=10000)
    if not t.locator("#aiUsageOn").is_checked():      # 别的用例可能关了记录：打开（这是网页上的开关）
        t.locator("#aiUsageOn").check()
        expect(t.locator("#aiUsageMsg")).not_to_have_text(re.compile(r"^\s*$"), timeout=10000)
    t0 = time.time()
    while True:
        tbl = t.locator("#aiUsageSum table")
        row = None
        if tbl.count():
            rows = tbl.evaluate("t => [...t.rows].map(r => [...r.cells].map(c => c.textContent.trim()))")
            row = next((r for r in rows if r and r[0] == MODEL), None)
        val = (int(row[1]), int(row[2].replace(",", "")), int(row[3].replace(",", ""))) if row else (0, 0, 0)
        if differ_from is None or val != differ_from or time.time() - t0 > 15:
            return val
        ui.page.wait_for_timeout(300)
        u.locator("summary").click()
        u.locator("summary").click()


def _send(t, text):
    fill(t.locator("#aiInput"), text)
    t.get_by_role("button", name="发送", exact=True).click()


def _step_rows(bubble):
    return bubble.locator("details").evaluate_all(
        "ds => ds.map(d => [...d.querySelector('summary').children].map(c => c.textContent.trim()))")


def test_ai_multistep_flow_steps_usage_and_stop(ui, flowai):
    """AI 助手：一句话走完 10 步（造数据 → 体检 → 选方法 → 统一校准并比较 → 解释报警 → 报告草稿），步骤列表、用量显示、停止"""
    t = _configure(ui, flowai)
    before = _usage_row(ui, t)
    n0 = len(flowai.chats())
    log = t.locator("#aiLog")
    nb = log.locator(".bubble.ai").count()

    # ---- 1. 完整流程
    _send(t, "[[flow]] 用因果链模板造一份带故障的数据和一份无故障的参考数据，体检后选两张多元图，"
             "用参考数据统一校准到 ARL₀ = 200 比较，解释第一次报警，最后写报告草稿")
    expect(log.locator(".bubble.ai")).to_have_count(nb + 1, timeout=10000)
    b = log.locator(".bubble.ai").last
    # 在页面上做的步骤要切页、填表、点运行，比后台算多花一些时间
    expect(b).not_to_have_text(re.compile("正在思考和计算"), timeout=600000)
    go(ui, "AI 助手")        # 做页面工具时切走了：回到 AI 助手页看完整回答
    ui.shot("完整流程-回答")
    txt = b.inner_text()
    ui.check("流程做完了" in txt, f"回答里没有模拟模型的结束语：{txt[:300]}")
    ui.check("继续" not in txt.split("调用了")[0], f"没到上限，回答里却提示“继续”：{txt[:300]}")
    sent = flowai.chats()[n0:]
    ui.check(len(sent) == len(FLOW) + 1, f"模拟服务应收到 {len(FLOW) + 1} 次请求（10 步 + 作答），实际 {len(sent)}")
    # 步骤列表：页面工具（因果模拟 ×2、数据体检、多图对比、可解释报警、报告草稿）一步一行（.pageline，做不了的写明在后台算），
    # 其余 4 步（加载工具组、因果模板、网络模板、查看控制图库）照旧列输入和结果；合起来 10 步
    page_titles = ["因果模拟", "因果模拟", "数据体检", "多图对比", "可解释报警", "报告草稿"]
    other_titles = [t for t in TITLES if t not in page_titles]
    plines = b.locator(".pagesteps .pageline")
    ui.check(plines.count() == len(page_titles), f"页面上做的步骤应有 {len(page_titles)} 行，实际 {plines.count()}")
    pl_txt = [x.strip() for x in plines.all_inner_texts()]
    ui.check(all(x.startswith("✓") for x in pl_txt), f"有没做成的页面步骤：{pl_txt}")
    ui.check("因果数据集" in pl_txt[0] and "E2E-feat2-链式评价" in pl_txt[0], f"第一步页面行：{pl_txt[:1]}")
    ui.check("后台算" in pl_txt[-1], f"报告草稿页面上做不了，应写明在后台算：{pl_txt[-1:]}")
    head = b.locator(".stepshead").inner_text() if b.locator(".stepshead").count() else ""
    ui.check(head.startswith(f"调用了 {len(other_titles)} 次控制台功能"), f"步骤列表的标题是“{head}”")
    rows = b.locator(".steps > details.step").evaluate_all(
        "ds => ds.map(d => [...d.querySelector('summary').children].map(c => c.textContent.trim()))")
    ui.check([r[1] for r in rows] == other_titles, f"步骤标题：{[r[1] for r in rows]}，应为 {other_titles}")
    ui.check(all(r[2] == "已算完" for r in rows), f"有没算完的步骤：{[r for r in rows if r[2] != '已算完']}")
    # 点开“多图对比”这一步的技术细节：输入里是开放给 AI 的设置，结果里确实按它们算了
    det = plines.nth(3).locator("details")
    det.locator("summary").click()
    pres = det.locator("pre").all_inner_texts()
    ui.check(len(pres) == 2, f"“多图对比”一步点开后应有输入和结果两段，实际 {len(pres)}")
    if len(pres) == 2:
        inp = json.loads(pres[0])
        out = pres[1]
        ui.check(inp.get("calibration") == "reference" and inp.get("block") == 5 and inp.get("loc_method") == "marginal"
                 and (inp.get("drift") or {}).get("time_constant") == 200, f"多图对比的输入：{pres[0][:400]}")
        ui.check(bool(re.search(r'"calibration":\s*"reference"', out)) and bool(re.search(r'"block":\s*5(\.0)?[,\s]', out))
                 and "平均块长 5" in out and "时间常数 200 个点" in out,
                 f"多图对比的结果里没写明参考数据校准 / 块长 5 / 时间常数 200：{out[:600]}")
        # 后一步用的是前一步的结果：比较用的数据集 id = 第一次因果模拟造出来的数据集
        ids = re.findall(r'"id":\s*"(d\d+)"', plines.nth(0).locator("details").evaluate(
            "d => d.querySelectorAll('pre')[1] ? d.querySelectorAll('pre')[1].textContent : ''"))
        ui.check(bool(ids) and inp.get("dataset") == ids[0], f"比较用的数据集 {inp.get('dataset')}，第一次因果模拟造的是 {ids}")
    det.locator("summary").click()
    ui.shot("完整流程-步骤")
    # 新数据集真的生成了（服务端的数据集列表）
    names = [d["name"] for d in api_get(ui, "/api/data/list")["json"]["datasets"]]
    ui.check("E2E-feat2-链式评价" in names and "E2E-feat2-链式参考" in names, f"数据集列表里没有 AI 造的两份数据：{names}")
    # 这一问的用量：11 次请求、1,320 / 330 token，上限 24 / 40
    use = b.locator(".aiturnuse")
    ui.check(use.count() == 1, "回答下面没有这一问的用量说明")
    if use.count():
        u = use.inner_text()
        exp = (f"这一问：请求模型 {len(sent)} 次（每问上限 24 次），调用控制台功能 {len(FLOW)} 次（上限 40 次）；"
               f"输入 {len(sent) * 120:,} token，输出 {len(sent) * 30:,} token。")
        ui.check(u == exp, f"用量说明是“{u}”，应为“{exp}”")
    # “AI 用量记录”表也加了这 11 次
    after = _usage_row(ui, t, differ_from=before)
    d = tuple(a - c for a, c in zip(after, before))
    ui.check(d == (len(sent), len(sent) * 120, len(sent) * 30), f"用量表里 {MODEL} 增加了 {d}，应为 {(len(sent), len(sent) * 120, len(sent) * 30)}")

    # ---- 2. 停止：模拟服务每次先等 2 秒；收到第 3 次请求时点“停止”
    n1 = len(flowai.chats())
    nb = log.locator(".bubble.ai").count()
    q = "[[flow]] [[pause: 2]] 慢慢做同样的流程"
    _send(t, q)
    stop = t.get_by_role("button", name="停止", exact=True)
    expect(stop).to_be_visible(timeout=10000)
    ui.check(t.get_by_role("button", name="发送", exact=True).is_disabled(), "等回答时“发送”还能点")
    t0 = time.time()
    while len(flowai.chats()) - n1 < 3 and time.time() - t0 < 60:
        ui.page.wait_for_timeout(100)
    ui.check(len(flowai.chats()) - n1 == 3, f"60 秒内模拟服务只收到 {len(flowai.chats()) - n1} 次请求")
    stop.click()
    b = log.locator(".bubble.ai").last
    expect(log.locator(".bubble.ai")).to_have_count(nb + 1, timeout=10000)
    expect(b).to_contain_text("已停止，这一问没有答完", timeout=10000)
    t_stop = time.time()
    ui.shot("停止之后")
    head = b.locator(".stepshead").inner_text() if b.locator(".stepshead").count() else ""
    ui.check(head.startswith("调用了 2 次控制台功能"), f"停止后步骤列表的标题是“{head}”，应列出已做完的 2 步")
    rows = _step_rows(b)
    ui.check([r[1] for r in rows] == TITLES[:2], f"停止后的步骤：{rows}")
    use = b.locator(".aiturnuse")
    u = use.inner_text() if use.count() else ""
    ui.check(u.startswith("这一问：请求模型 3 次（每问上限 24 次），调用控制台功能 2 次（上限 40 次）；输入 240 token，输出 60 token")
             and "其中 1 次没拿到 token 数" in u, f"停止后的用量说明：“{u}”")
    ui.check(t.locator("#aiInput").input_value() == q, "停止后问题没有放回输入框")
    expect(t.get_by_role("button", name="发送", exact=True)).to_be_enabled(timeout=5000)
    ui.check(not stop.is_visible(), "停止后“停止”按钮还在")
    ui.page.wait_for_timeout(6000)       # 在途的那次回答（2 秒后）回来后不应再发新的请求
    extra = len(flowai.chats()) - n1
    ui.check(extra == 3, f"停止后 {time.time() - t_stop:.0f} 秒内模拟服务又收到了请求：共 {extra} 次（应仍为 3）")
    # 停止后再问一句普通问题：对话仍能接着用（停下的那一问已撤回）
    nb = log.locator(".bubble.ai").count()
    _send(t, "停下以后还能问吗")
    expect(log.locator(".bubble.ai")).to_have_count(nb + 1, timeout=10000)
    b = log.locator(".bubble.ai").last
    expect(b).not_to_have_text(re.compile("正在思考和计算"), timeout=30000)
    ui.check("流程" in b.inner_text() or "模拟模型" in b.inner_text(), f"停止后再问，回答：{b.inner_text()[:200]}")
