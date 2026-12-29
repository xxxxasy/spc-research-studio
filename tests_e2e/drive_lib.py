"""AI 操作页面（其余各页）验收用例的公共工具。

drive(ui, console, tool, args)：按本机 AI 程序的方式（MCP 协议，spc_lab.studio.mcp_server）调用一个页面工具，
控制台窗口（就是测试里的这个浏览器页面）取走动作、切页、填参数、点运行。返回 {"ok", "text", "line"}：
text 是交给 AI 的全文（第一行是给用户看的那句话，然后是默认值、提醒、结果 JSON）。
AI 助手页里的对话走的是同一个 run_on_page，第 4 组 test_g4_ai_drives_pages.py 已经从对话测过一遍。

核对时请同时看页面（输入框里的值、页面上画出的图或表、页面上的数字）和 text 里的那句话、结果 JSON，三者要一致。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from g4_lib import api

ROOT = Path(__file__).resolve().parents[1]


def agent_on(ui, on: bool = True):
    r = api(ui, "/api/agent/enable", {"on": on, "remember": False})
    assert r.get("status") == 200, f"打不开本机 AI 程序开关：{r}"
    return r["json"]


def mcp(console, msgs, timeout=900):
    env = dict(os.environ, SPC_LAB_HOME=str(console.home), PYTHONPATH=str(ROOT / "spc-lab"))
    p = subprocess.run([sys.executable, "-m", "spc_lab.studio.mcp_server"], input="".join(json.dumps(m) + "\n" for m in msgs),
                       capture_output=True, text=True, env=env, timeout=timeout)
    return [json.loads(x) for x in p.stdout.splitlines() if x.strip()]


def drive(ui, console, tool, args, timeout=900):
    """调用一个页面工具；返回 {"ok": 是否成功, "text": 全文, "line": 第一行（给用户看的那句话）}。"""
    r = mcp(console, [{"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": args}}],
            timeout=timeout)
    assert r, "本机工具接口没有回应"
    res = r[0]["result"]
    text = res["content"][0]["text"]
    return {"ok": not res.get("isError"), "text": text, "line": text.split("\n")[0]}


def tools_list(console):
    r = mcp(console, [{"jsonrpc": "2.0", "id": 1, "method": "tools/list"}])
    return [t["name"] for t in r[0]["result"]["tools"]]


def visible_tab(ui):
    return ui.page.evaluate("() => { const s = document.querySelector('main > section.tab:not(.hidden)'); return s ? s.id : ''; }")


def val(ui, sel):
    return ui.page.locator(sel).input_value()


def result_json(text):
    """text 里“结果（JSON）：”后面的 JSON（截短过的也尽量读出来；读不出返回 None）。"""
    i = text.find("结果（JSON）：")
    if i < 0:
        return None
    try:
        return json.loads(text[i + len("结果（JSON）："):].strip())
    except ValueError:
        return None
