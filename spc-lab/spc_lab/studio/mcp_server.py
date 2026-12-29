"""本机工具接口（MCP，标准输入输出）：让用户自己电脑上的 Claude Code、Codex 等程序，用它们自己的登录（套餐）
调用控制台的功能。页面工具在打开着的控制台窗口里执行：切页、填参数、点运行，图留在控制台页面上（见 page_drive.py）。

- 控制台不读取、不保存这些程序的登录信息；这里只读 ~/.spc-lab/agent-access.json 里的端口和访问令牌，
  这个文件只有用户在“AI 助手”页打开“允许本机 AI 程序操作控制台”后才有，控制台每次启动都会换令牌。
- 只开放 page_drive.AGENT_TOOLS 里的功能：看数据集、画控制图、单条路径演示、生成模拟数据。删除数据、改设置、
  导入插件都不开放。
- 启动方式：桌面版 `<程序> --mcp`；源码运行 `python -m spc_lab.studio.mcp_server`。

协议：每行一个 JSON-RPC 2.0 消息（MCP stdio 传输）。只实现 initialize、tools/list、tools/call、ping。
"""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, Optional

PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
SERVER_INFO = {"name": "spc-console", "title": "SPC 科研控制台", "version": "1"}
INSTRUCTIONS = ("这些工具操作用户电脑上打开着的“SPC 科研控制台”。control_chart、run_path_demo、simulate_dataset 会在控制台页面上"
                "填参数、点运行，图留在页面上。用户说了的参数原样传；没说的不要传，控制台按页面默认值补上，并在结果里列出补了哪些，"
                "请把这些默认值告诉用户。数学上没法算的值（例如 EWMA 的 λ 大于 1）控制台会拒绝运行，请告诉用户原因。"
                "同一时间只让一个 AI 操作页面。")
NOT_OPEN = ("没有连上 SPC 科研控制台：请先打开控制台，在“AI 助手”页打开“允许本机 AI 程序操作控制台”，然后再试。")


def _access_file() -> Path:
    home = os.environ.get("SPC_LAB_HOME") or str(Path.home() / ".spc-lab")
    return Path(home) / "agent-access.json"


def _access() -> Optional[Dict[str, Any]]:
    try:
        d = json.loads(_access_file().read_text("utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(d, dict) or not isinstance(d.get("port"), int) or not isinstance(d.get("token"), str):
        return None
    return d


_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))   # 只连本机，不走系统代理


def _call_console(path: str, body: Dict[str, Any], timeout: float) -> Dict[str, Any]:
    acc = _access()
    if acc is None:
        raise ConnectionError(NOT_OPEN)
    req = urllib.request.Request(f"http://127.0.0.1:{acc['port']}{path}", method="POST",
                                 data=json.dumps(body).encode("utf-8"),
                                 headers={"Content-Type": "application/json", "Authorization": "Bearer " + acc["token"]})
    try:
        with _OPENER.open(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read().decode("utf-8")).get("error")
        except Exception:   # noqa: BLE001
            msg = None
        raise ConnectionError(msg or f"控制台返回 HTTP {e.code}")
    except (urllib.error.URLError, OSError, ValueError):
        raise ConnectionError(NOT_OPEN)


def _fallback_tools():
    """控制台没开时也列出工具（调用时会提示先打开控制台）。"""
    try:
        from . import page_drive
        return page_drive.agent_tools()
    except Exception:   # noqa: BLE001
        return []


def handle(msg: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """处理一条消息；通知（没有 id）返回 None。"""
    mid = msg.get("id")
    method = msg.get("method")
    params = msg.get("params") or {}
    if mid is None:
        return None
    try:
        if method == "initialize":
            want = params.get("protocolVersion")
            ver = want if want in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0]
            result: Dict[str, Any] = {"protocolVersion": ver, "capabilities": {"tools": {"listChanged": False}},
                                      "serverInfo": SERVER_INFO, "instructions": INSTRUCTIONS}
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            try:
                tools = _call_console("/api/agent/tools", {}, 30).get("tools") or []
            except ConnectionError:
                tools = _fallback_tools()
            result = {"tools": tools}
        elif method == "tools/call":
            name = params.get("name")
            args = params.get("arguments") or {}
            try:
                r = _call_console("/api/agent/call", {"tool": name, "args": args}, 20 * 60)
                result = {"content": [{"type": "text", "text": str(r.get("text") or "")}], "isError": not r.get("ok")}
            except ConnectionError as e:
                result = {"content": [{"type": "text", "text": str(e)}], "isError": True}
        else:
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"不支持的方法：{method}"}}
    except Exception as e:   # noqa: BLE001 —— 一条消息出错不让整个接口退出
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32603, "message": str(e)[:500]}}
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def main(stdin=None, stdout=None) -> int:
    if stdin is None and stdout is None:
        for f in (sys.stdin, sys.stdout):   # Windows 上默认编码可能不是 UTF-8
            try:
                f.reconfigure(encoding="utf-8")   # type: ignore[union-attr]
            except Exception:   # noqa: BLE001
                pass
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    if stdin is None or stdout is None:   # 没有标准输入输出（例如双击打开的窗口程序）
        return 2
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            out: Optional[Dict[str, Any]] = {"jsonrpc": "2.0", "id": None,
                                             "error": {"code": -32700, "message": "不是合法的 JSON"}}
        else:
            if isinstance(msg, list):   # 批量消息
                outs = [o for o in (handle(m) for m in msg if isinstance(m, dict)) if o is not None]
                out = outs or None    # type: ignore[assignment]
            elif isinstance(msg, dict):
                out = handle(msg)
            else:
                out = {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "请求格式不对"}}
        if out is not None:
            stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
            stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
