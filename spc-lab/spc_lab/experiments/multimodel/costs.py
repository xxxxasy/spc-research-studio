"""花费：按官网单价（美元 / 百万 token，写在 benchmark/multimodel/models.json）算每次调用的花费、
发请求前的保守上限、以及 --dry-run 用的低 / 高估算。

- 单价只来自 models.json（每个模型记了官网网址和读取日期），代码里不写价格。
- Anthropic 的 input_tokens 不含缓存读写；ai_usage.extract 记的“输入”是总输入（含缓存），这里按
  普通输入 = 总输入 − 缓存读 − 缓存写 分开计价。
- Claude Haiku 5.5 一次请求的提示超过 100,000 token 时整次按长上下文单价计（官网 Pricing 页）。
- DeepSeek 的单价分高峰和低谷（低谷为一半）：花费按调用时刻计；预算闸门一律按高峰价（偏保守）。
"""
from __future__ import annotations

import json
import time
from typing import Any, Dict, Optional, Tuple

ANTHROPIC_TOOL_SYSTEM = 300   # 官网：带工具时 API 自动加的工具系统提示，Opus 5.6 / Haiku 5.5 约 285–286 token，取 300


# ====================================================================== 单价
def _tier(price: Dict[str, Any], prompt_tokens: int) -> Dict[str, Any]:
    lc = price.get("long_context")
    if lc and prompt_tokens > int(lc.get("threshold", 10 ** 12)):
        return {**price, **{k: v for k, v in lc.items() if k != "threshold"}}
    return price


def is_peak(price: Dict[str, Any], when: Optional[float] = None) -> bool:
    """DeepSeek 的高峰时段（UTC，周一到周五）；没有分时价的模型返回 True（按标价）。"""
    hours = price.get("peak_utc")
    if not hours:
        return True
    t = time.gmtime(time.time() if when is None else when)
    if price.get("peak_weekdays_only", True) and t.tm_wday >= 5:
        return False
    return any(a <= t.tm_hour < b for a, b in hours)


def call_cost(usage: Dict[str, Any], price: Dict[str, Any], when: Optional[float] = None,
              force_peak: bool = False) -> float:
    """一次调用的花费（美元）。usage 是 ai_usage.extract 的结果。"""
    inp = int(usage.get("input_tokens") or 0)
    out = int(usage.get("output_tokens") or 0)
    cr = int(usage.get("cache_read_tokens") or 0)
    cw = int(usage.get("cache_write_tokens") or 0)
    p = _tier(price, inp)
    plain = max(0, inp - cr - cw)
    c = plain * p["input"] + out * p["output"] + cr * p.get("cache_read", p["input"]) + cw * p.get("cache_write", p["input"])
    if not force_peak and not is_peak(price, when):
        c *= float(price.get("offpeak_factor", 1.0))
    return c / 1e6


def uncached_cost(usage: Dict[str, Any], price: Dict[str, Any]) -> float:
    """同样的 token 如果不用缓存（全部按普通输入价）要花多少：论文里“有缓存 / 无缓存”两种花费都能从一次运行算出。"""
    return call_cost({"input_tokens": usage.get("input_tokens"), "output_tokens": usage.get("output_tokens")},
                     price, force_peak=True)


# ====================================================================== token 粗估（没有官方离线分词器时用）
FAMILY = {   # (每个中日韩字符的 token 数, 每个 token 平均多少个其他字符)：(低, 高)
    "claude": ((1.0, 1.6), (3.0, 2.4)),
    "other": ((0.6, 1.0), (4.0, 3.0)),
}


def _cjk(c: str) -> bool:
    o = ord(c)
    return 0x2E80 <= o <= 0x9FFF or 0xF900 <= o <= 0xFAFF or 0xFF00 <= o <= 0xFFEF or 0x3000 <= o <= 0x303F


def estimate_tokens(text: str, family: str = "other") -> Tuple[int, int]:
    cjk = sum(1 for c in text if _cjk(c))
    other = len(text) - cjk
    (cl, ch), (al, ah) = FAMILY.get(family, FAMILY["other"])
    return int(cjk * cl + other / al), int(cjk * ch + other / ah) + 1


def call_upper_cost(body: Dict[str, Any], kind: str, cfg: Dict[str, Any]) -> float:
    """发请求前的保守上限：输入按请求体全文的高估 token 数、按“普通输入价和缓存写入价里较高的”计，
    输出按这次允许的最大输出（请求里的 max_tokens，或 models.json 的 max_output_tokens），一律按高峰价。"""
    price = cfg["prices"]
    text = json.dumps(body, ensure_ascii=False)
    _, hi = estimate_tokens(text, cfg.get("tokenizer_family", "other"))
    if kind == "anthropic" and body.get("tools"):
        hi += ANTHROPIC_TOOL_SYSTEM
    out = int(body.get("max_tokens") or cfg.get("max_output_tokens") or 32000)
    p = _tier(price, hi)
    pin = max(p["input"], p.get("cache_write", p["input"]))
    return (hi * pin + out * p["output"]) / 1e6


# ====================================================================== 运行前的低 / 高估算（--dry-run）
def task_estimate(cfg: Dict[str, Any], arm: str, prompt_text: str, overhead_text: str) -> Dict[str, Tuple[float, float]]:
    """一题一次的 token 和花费（低, 高）。

    A 臂：一次调用；输入 = 系统提示 + 题目（+ CSV 数据）；输出取 models.json 的 out_A [低, 高]（含思考 token）。
    B / C 臂：rounds [低, 高] 轮；每轮输入 = 固定开销（系统提示 + 功能说明）+ 题目 + 前面各轮的输出和工具结果；
    每轮输出 out_B，每次工具结果 result_tokens。用缓存的服务按“每轮读上一轮的前缀、写新增部分”计
    （低：功能说明已被上一题缓存；高：每题从头写入）。"""
    fam = cfg.get("tokenizer_family", "other")
    price = cfg["prices"]
    est = cfg["estimate"]
    p_lo, p_hi = estimate_tokens(prompt_text, fam)
    out: Dict[str, Tuple[float, float]] = {}
    if arm == "A":
        o_lo, o_hi = est["out_A"]
        out["input"] = (p_lo, p_hi)
        out["output"] = (o_lo, o_hi)
        c_lo = call_cost({"input_tokens": p_lo, "output_tokens": o_lo}, price, force_peak=True)
        c_hi = call_cost({"input_tokens": p_hi, "output_tokens": o_hi}, price, force_peak=True)
        out["cost"] = (c_lo, c_hi)
        out["calls"] = (1, 1)
        return out
    oh_lo, oh_hi = estimate_tokens(overhead_text, fam)
    if cfg.get("kind") == "anthropic":
        oh_lo += ANTHROPIC_TOOL_SYSTEM - 15
        oh_hi += ANTHROPIC_TOOL_SYSTEM
    res = []
    for case, (o0, p0, r_n, o_r, t_r) in enumerate([(oh_lo, p_lo, est["rounds"][0], est["out_B"][0], est["result_tokens"][0]),
                                                    (oh_hi, p_hi, est["rounds"][1], est["out_B"][1], est["result_tokens"][1])]):
        ctx = []
        c = o0 + p0
        for k in range(int(r_n)):
            ctx.append(c)
            c += o_r + t_r
        total_in = sum(ctx)
        total_out = o_r * int(r_n)
        if cfg.get("cache"):
            writes = ctx[-1] - (o0 if case == 0 else 0)
            reads = sum(ctx[:-1]) + (o0 if case == 0 else 0)
            cost = call_cost({"input_tokens": writes + reads, "output_tokens": total_out, "cache_read_tokens": reads,
                              "cache_write_tokens": writes}, price, force_peak=True)
        else:
            cost = call_cost({"input_tokens": total_in, "output_tokens": total_out}, price, force_peak=True)
        res.append((total_in, total_out, cost, int(r_n)))
    out["input"] = (res[0][0], res[1][0])
    out["output"] = (res[0][1], res[1][1])
    out["cost"] = (res[0][2], res[1][2])
    out["calls"] = (res[0][3], res[1][3])
    return out
