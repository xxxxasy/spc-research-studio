"""量“问 AI”接 Claude 时每次请求发出去多少内容（改之前 / 改之后用同一段对话比较）。

没有真实密钥，量不到 Claude 实际计的 token 数。这里量的是请求体本身：
- 每次请求里系统提示、工具清单、对话消息各多少字（JSON 序列化后的字符数，和发出去的内容一致）；
- 估算 token：中日韩文字（含全角标点）每字按 1 个 token，其余字符每 3.3 个按 1 个 token。这只是粗估，
  真实数以 Claude 返回的 usage 为准（用户用自己的密钥时，控制台“AI 用量记录”里有每次的输入 token）。
- 按缓存计价的折算：同一段对话里，前一次请求已经发过的开头部分按缓存读取价（基础价的 0.1 倍）、
  其余按缓存写入价（1.25 倍）。不同模型的缓存价比例不同，这里只用来比较两种做法，不是账单。

用法：python3 claude_token_measure.py [标签]
同一段对话（5 问）由模拟 Claude 服务按剧本回答；改之后的版本里，AI 用到参数多的功能前先查一次参数（多一次请求）。
"""
from __future__ import annotations

import json
import os
import re
import sys
import tempfile
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from claude_binding_fake import FakeClaude, FakeHTTPError  # noqa: E402

CJK = re.compile(r"[\u2e80-\u9fff\uf900-\ufaff\uff00-\uffef\u3000-\u303f]")


def est_tokens(s: str) -> int:
    n = len(CJK.findall(s))
    return int(round(n + (len(s) - n) / 3.3))


def conversation(describe: bool, ds: str):
    """同一段对话的 5 问。describe=True：用参数多的功能前先查参数（改之后的版本才有 describe_tools）。"""
    def q(text, steps):
        return text + " [[script: " + json.dumps(steps, ensure_ascii=False) + "]]"
    d = (lambda names: [[{"name": "describe_tools", "args": {"names": names}}]]) if describe else (lambda names: [])
    return [
        ("home", q("这个控制台能帮我做哪些研究？", [[{"name": "list_custom_methods", "args": {}}]])),
        ("cc", q(f"给数据集 {ds} 的 x 列画 EWMA 图，λ 取 0.1",
                 [[{"name": "list_datasets", "args": {}}]] + d(["control_chart"]) +
                 [[{"name": "control_chart", "args": {"dataset": ds, "column": "x", "chart": "ewma", "lam": 0.1}}]])),
        ("analysis", q(f"算一下 {ds} 的 x 列的过程能力，规格 -3 到 3",
                       d(["capability_analysis"]) +
                       [[{"name": "capability_analysis", "args": {"dataset": ds, "column": "x", "lsl": -3, "usl": 3}}]])),
        ("sim", q("演示一下均值偏移 1σ 时 EWMA 多快报警",
                  d(["run_path_demo"]) +
                  [[{"name": "run_path_demo", "args": {"fault": {"type": "mean_shift", "delta": 1}}}]])),
        ("home", "[[say: 好的，谢谢]]"),
    ]


def measure(label: str, describe: bool, check: bool = True, drive: bool = True):
    from spc_lab.studio import assistant as A, page_drive
    from spc_lab.studio.store import STORE
    tmp = tempfile.mkdtemp()
    env = {k: v for k, v in os.environ.items() if not k.endswith("_API_KEY")}
    env["SPC_LAB_HOME"] = tmp
    with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(page_drive, "OPEN_WAIT", 0.01, create=True):
        A.SETTINGS.__init__(); A.CONV.reset(); A.CONV.history_loaded = True; STORE.clear()
        fake = FakeClaude(check=check)

        def transport(url, headers, body, timeout):
            try:
                return fake.call(body)
            except FakeHTTPError as e:
                raise A._http_error(e.code, e.body) from None
        orig = A._transport
        A._transport = transport
        try:
            A.configure({"provider": "anthropic", "model": "claude-opus-5-6", "api_key": "sk-ant-measure-0123456789"})
            ok, out = A.run_tool("simulate_dataset", {"length": 100})
            ds = json.loads(out)["dataset"]["id"] if ok and "dataset" in json.loads(out) else STORE.list()[0]["id"]
            for page, text in conversation(describe, ds):
                A.chat({"message": text, "context": {"page": page, "page_title": page}, "drive": drive})
        finally:
            A._transport = orig
    rows = []
    prev = ""
    for i, b in enumerate(fake.requests):
        sys_s = json.dumps(b.get("system"), ensure_ascii=False)
        tools_s = json.dumps(b.get("tools"), ensure_ascii=False)
        msgs_s = json.dumps(b.get("messages"), ensure_ascii=False)
        whole = sys_s + tools_s + msgs_s
        t = est_tokens(whole)
        # 缓存折算：和上一次请求相同的开头按读取价，其余按写入价（粗略：按字符前缀比较）
        k = 0
        while k < min(len(prev), len(whole)) and prev[k] == whole[k]:
            k += 1
        cached = est_tokens(whole[:k])
        billed = cached * 0.1 + (t - cached) * 1.25
        rows.append({"i": i + 1, "system_chars": len(sys_s), "tools_chars": len(tools_s), "messages_chars": len(msgs_s),
                     "est_tokens": t, "cached_est": cached, "billed_equiv": round(billed)})
        prev = whole
    return {"label": label, "requests": len(rows), "first": rows[0] if rows else None,
            "total_est_tokens": sum(r["est_tokens"] for r in rows),
            "total_billed_equiv": round(sum(r["billed_equiv"] for r in rows)),
            "errors": list(fake.errors), "rows": rows}


if __name__ == "__main__":
    label = sys.argv[1] if len(sys.argv) > 1 else "当前"
    describe = "--describe" in sys.argv
    check = "--no-check" not in sys.argv
    r = measure(label, describe, check)
    print(json.dumps(r, ensure_ascii=False, indent=1))
