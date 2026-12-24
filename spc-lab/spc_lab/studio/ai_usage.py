"""AI 调用的用量记录：每次真正发给 AI 服务的请求记一行（模型、输入 / 输出 token、估算花费、用时、属于哪个任务），
可以给每次调用标“对 / 错”，导出成 CSV。用来回答“这件事花了多少 token、多少钱、答得对不对”。

- 只记数字和标签，不记提问和回答的内容。保存在本机个人数据目录（默认 ~/.spc-lab/ai_usage.jsonl），
  经 securestore 读写：权限 600；设置了密码时和其他个人数据一样加密。在线演示模式下什么都不写。
- token 数取自 AI 服务回复里的用量字段（Anthropic usage、OpenAI usage、Gemini usageMetadata、Bedrock usage），
  服务没有给出时记为空，不估算。
- 花费 = token 数 × 你填的单价（美元 / 百万 token）。软件不内置价格（各家价格常变），没填单价时花费为空。
- 任务编号：调用控制台接口时在请求里带上 ai_task_id（例如对比实验的题号），这一请求里的所有 AI 调用都记在它名下；
  不带时记为空，“用途”一栏记接口路径（例如 /api/ai/chat），方便按功能汇总。
"""
from __future__ import annotations

import contextlib
import contextvars
import csv
import io
import json
import math
import re
import secrets
import threading
import time
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

from . import demo, securestore
from .api import InputError

FILE_NAME = "ai_usage.jsonl"
MARKS_NAME = "ai_usage_marks.json"     # 对 / 错标记和备注（单独存，追加记录的文件不用改写）
PRICES_NAME = "ai_prices.json"         # 单价和开关
MAX_ROWS = 200_000                     # 超过就丢最旧的
TASK_RE = re.compile(r"^[\w.\-:/ \u4e00-\u9fff]{1,80}$")

CSV_COLUMNS = ["call_id", "time", "task_id", "purpose", "provider", "model", "input_tokens", "output_tokens",
               "cache_read_tokens", "cache_write_tokens", "reasoning_tokens", "total_tokens", "latency_s",
               "ok", "stop", "error", "price_in_per_mtok", "price_out_per_mtok", "est_cost_usd", "correct", "note"]

_LOCK = threading.Lock()
_SCOPE: contextvars.ContextVar = contextvars.ContextVar("spc_ai_usage_scope", default=None)


def _home() -> Path:
    from .resources import user_home
    return user_home()


def usage_file() -> Path:
    return _home() / FILE_NAME


def _marks_file() -> Path:
    return _home() / MARKS_NAME


def _prices_file() -> Path:
    return _home() / PRICES_NAME


# ====================================================================== 当前请求属于哪个任务
def clean_task_id(v: Any) -> Optional[str]:
    if v is None or v == "":
        return None
    if not isinstance(v, str) or not TASK_RE.match(v.strip()):
        raise InputError("任务编号 ai_task_id 只能用 1–80 个字母、数字、汉字、空格和 . _ - : /")
    return v.strip()


@contextlib.contextmanager
def scope(purpose: str, task_id: Optional[str] = None) -> Iterator[None]:
    """在这段代码里发出的 AI 请求都记为这个用途 / 任务（内层的 scope 覆盖外层）。"""
    tok = _SCOPE.set({"purpose": str(purpose or "")[:120], "task_id": task_id})
    try:
        yield
    finally:
        _SCOPE.reset(tok)


def current() -> Dict[str, Any]:
    return dict(_SCOPE.get() or {"purpose": "", "task_id": None})


# ====================================================================== 从回复里取 token 数
def _int(v: Any) -> Optional[int]:
    if isinstance(v, bool) or v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return int(f) if math.isfinite(f) and f >= 0 else None


def extract(kind: str, r: Any) -> Dict[str, Optional[int]]:
    """按接口格式取用量；kind 为 ai_providers 里的 anthropic / gemini / bedrock / openai_compat 等。"""
    out: Dict[str, Optional[int]] = {"input_tokens": None, "output_tokens": None, "cache_read_tokens": None,
                                     "cache_write_tokens": None, "reasoning_tokens": None}
    if not isinstance(r, dict):
        return out
    if kind == "anthropic":
        u = r.get("usage") if isinstance(r.get("usage"), dict) else {}
        cr, cw = _int(u.get("cache_read_input_tokens")), _int(u.get("cache_creation_input_tokens"))
        base = _int(u.get("input_tokens"))
        # Anthropic 的 input_tokens 不含缓存读写部分；这里的“输入”记总输入，缓存部分另列
        out.update(input_tokens=None if base is None else base + (cr or 0) + (cw or 0),
                   output_tokens=_int(u.get("output_tokens")), cache_read_tokens=cr, cache_write_tokens=cw)
    elif kind == "gemini":
        u = r.get("usageMetadata") if isinstance(r.get("usageMetadata"), dict) else {}
        th = _int(u.get("thoughtsTokenCount"))
        cand = _int(u.get("candidatesTokenCount"))
        out.update(input_tokens=_int(u.get("promptTokenCount")),
                   output_tokens=None if cand is None and th is None else (cand or 0) + (th or 0),
                   cache_read_tokens=_int(u.get("cachedContentTokenCount")), reasoning_tokens=th)
    elif kind == "bedrock":
        u = r.get("usage") if isinstance(r.get("usage"), dict) else {}
        cr, cw = _int(u.get("cacheReadInputTokens")), _int(u.get("cacheWriteInputTokens"))
        base = _int(u.get("inputTokens"))     # Converse 的 inputTokens 也不含缓存读写部分
        out.update(input_tokens=None if base is None else base + (cr or 0) + (cw or 0),
                   output_tokens=_int(u.get("outputTokens")), cache_read_tokens=cr, cache_write_tokens=cw)
    else:   # OpenAI chat/completions 及兼容接口（含 Azure、Ollama）
        u = r.get("usage") if isinstance(r.get("usage"), dict) else {}
        pd = u.get("prompt_tokens_details") if isinstance(u.get("prompt_tokens_details"), dict) else {}
        cd = u.get("completion_tokens_details") if isinstance(u.get("completion_tokens_details"), dict) else {}
        inp, outp = _int(u.get("prompt_tokens")), _int(u.get("completion_tokens"))
        if inp is None and outp is None and kind == "ollama":   # Ollama 原生字段
            inp, outp = _int(r.get("prompt_eval_count")), _int(r.get("eval_count"))
        cached = _int(pd.get("cached_tokens"))
        if cached is None:   # DeepSeek 用 prompt_cache_hit_tokens 报缓存命中（https://api-docs.deepseek.com/guides/kv_cache）
            cached = _int(u.get("prompt_cache_hit_tokens"))
        out.update(input_tokens=inp, output_tokens=outp, cache_read_tokens=cached,
                   reasoning_tokens=_int(cd.get("reasoning_tokens")))
    return out


def stop_of(kind: str, r: Any) -> Optional[str]:
    """回复里的结束原因（原样记下，例如 end_turn、tool_use、stop、length、MAX_TOKENS）。"""
    if not isinstance(r, dict):
        return None
    if kind == "anthropic":
        v = r.get("stop_reason")
    elif kind == "gemini":
        c = r.get("candidates")
        v = c[0].get("finishReason") if isinstance(c, list) and c and isinstance(c[0], dict) else None
    elif kind == "bedrock":
        v = r.get("stopReason")
    else:
        c = r.get("choices")
        v = c[0].get("finish_reason") if isinstance(c, list) and c and isinstance(c[0], dict) else None
    return str(v)[:40] if v is not None else None


# ====================================================================== 单价与开关
def _read_prices() -> Dict[str, Any]:
    f = _prices_file()
    d: Any = {}
    if f.exists():
        try:
            d = securestore.read_json(f)
        except (OSError, ValueError):
            d = {}
    if not isinstance(d, dict):
        d = {}
    models = d.get("models") if isinstance(d.get("models"), dict) else {}
    return {"enabled": d.get("enabled") is not False, "models": models}


def _price_of(model: str, prices: Dict[str, Any]) -> Optional[Dict[str, float]]:
    """按模型名找单价：先找完全相同的，再找最长的前缀（例如填 "gpt-5" 对 "gpt-5-2026-01-01" 也有效）。"""
    models = prices.get("models") or {}
    if model in models:
        return models[model]
    best = None
    for k in models:
        if k and model.startswith(k) and (best is None or len(k) > len(best)):
            best = k
    return models[best] if best is not None else None


def cost(row: Dict[str, Any], price: Optional[Dict[str, float]]) -> Optional[float]:
    """估算花费（美元）。缓存读 / 写的 token 有单价时按各自单价，没填时按普通输入价。"""
    if not price or row.get("input_tokens") is None and row.get("output_tokens") is None:
        return None
    pin, pout = price.get("input"), price.get("output")
    if pin is None or pout is None:
        return None
    cr, cw = row.get("cache_read_tokens") or 0, row.get("cache_write_tokens") or 0
    plain = max(0, (row.get("input_tokens") or 0) - cr - cw)
    c = plain * pin + (row.get("output_tokens") or 0) * pout
    c += cr * price.get("cache_read", pin) + cw * price.get("cache_write", pin)
    return round(c / 1e6, 8)


def _clean_price(v: Any, what: str) -> Optional[float]:
    if v is None or v == "":
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        raise InputError(f"{what} 须为数字（美元 / 百万 token）") from None
    if not math.isfinite(f) or f < 0 or f > 10_000:
        raise InputError(f"{what} 须在 0 到 10000 之间（美元 / 百万 token）")
    return f


# ====================================================================== 记录
def record(provider: str, kind: str, model: str, response: Any = None, *, latency_s: Optional[float] = None,
           ok: bool = True, error: str = "", stop: Optional[str] = None, usage: Optional[Dict[str, Any]] = None,
           purpose: Optional[str] = None, task_id: Optional[str] = None) -> Optional[str]:
    """记一次 AI 调用，返回编号；关闭记录或在线演示时不记，返回 None。出错不影响调用本身。"""
    if demo.enabled():
        return None
    try:
        prices = _read_prices()
        if not prices["enabled"]:
            return None
        cur = current()
        u = dict(usage) if usage is not None else extract(kind, response)
        row: Dict[str, Any] = {
            "call_id": time.strftime("%Y%m%d%H%M%S") + "-" + secrets.token_hex(3),
            "time": time.strftime("%Y-%m-%d %H:%M:%S"),
            "task_id": task_id if task_id is not None else cur.get("task_id"),
            "purpose": purpose if purpose is not None else cur.get("purpose", ""),
            "provider": provider, "model": model, **{k: u.get(k) for k in
                                                     ("input_tokens", "output_tokens", "cache_read_tokens",
                                                      "cache_write_tokens", "reasoning_tokens")},
            "latency_s": None if latency_s is None else round(float(latency_s), 3),
            "ok": bool(ok), "stop": stop, "error": str(error or "")[:200],
        }
        with _LOCK:
            securestore.append_text(usage_file(), json.dumps(row, ensure_ascii=False) + "\n")
        return row["call_id"]
    except Exception:   # 记录失败（磁盘满、加密数据还没登录等）不影响 AI 调用
        return None


def _read_rows() -> List[Dict[str, Any]]:
    f = usage_file()
    if not f.exists():
        return []
    try:
        text = securestore.read_text(f)
    except (OSError, ValueError):
        return []
    rows = []
    for line in text.splitlines():
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if isinstance(r, dict) and r.get("call_id"):
            rows.append(r)
    if len(rows) > MAX_ROWS:
        rows = rows[-MAX_ROWS:]
        securestore.write_text(f, "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    return rows


def _read_marks() -> Dict[str, Any]:
    f = _marks_file()
    if not f.exists():
        return {}
    try:
        d = securestore.read_json(f)
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def rows(task_id: Optional[str] = None) -> List[Dict[str, Any]]:
    """全部记录（加上对 / 错标记、单价和估算花费），按时间先后。"""
    prices = _read_prices()
    marks = _read_marks()
    out = []
    for r in _read_rows():
        if task_id is not None and r.get("task_id") != task_id:
            continue
        p = _price_of(r.get("model") or "", prices)
        m = marks.get(r["call_id"]) or marks.get("task:" + str(r.get("task_id"))) or {}
        tot = None if r.get("input_tokens") is None and r.get("output_tokens") is None else \
            (r.get("input_tokens") or 0) + (r.get("output_tokens") or 0)
        out.append({**r, "total_tokens": tot, "price_in_per_mtok": (p or {}).get("input"),
                    "price_out_per_mtok": (p or {}).get("output"), "est_cost_usd": cost(r, p),
                    "correct": m.get("correct"), "note": m.get("note", "")})
    return out


def summary(rs: List[Dict[str, Any]]) -> Dict[str, Any]:
    """按模型和按任务汇总调用次数、token 和花费。"""
    def agg(key: str) -> List[Dict[str, Any]]:
        g: Dict[str, Dict[str, Any]] = {}
        for r in rs:
            k = str(r.get(key) or "")
            a = g.setdefault(k, {key: k, "calls": 0, "failed": 0, "input_tokens": 0, "output_tokens": 0,
                                 "est_cost_usd": 0.0, "cost_missing": 0, "correct": 0, "wrong": 0})
            a["calls"] += 1
            a["failed"] += 0 if r.get("ok") else 1
            a["input_tokens"] += r.get("input_tokens") or 0
            a["output_tokens"] += r.get("output_tokens") or 0
            if r.get("est_cost_usd") is None:
                a["cost_missing"] += 1
            else:
                a["est_cost_usd"] = round(a["est_cost_usd"] + r["est_cost_usd"], 8)
            a["correct"] += 1 if r.get("correct") is True else 0
            a["wrong"] += 1 if r.get("correct") is False else 0
        return sorted(g.values(), key=lambda a: -a["calls"])
    return {"calls": len(rs), "by_model": agg("model"), "by_task": agg("task_id")}


def to_csv(rs: List[Dict[str, Any]]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(CSV_COLUMNS)
    for r in rs:
        vals = []
        for c in CSV_COLUMNS:
            v = r.get(c)
            vals.append("" if v is None else ("true" if v is True else "false" if v is False else v))
        w.writerow(vals)
    return buf.getvalue()


# ====================================================================== 接口
def usage_api(req: Dict[str, Any]) -> Dict[str, Any]:
    """POST /api/ai/usage {action}：
    - list {task_id?, limit?}：记录（最新的在后）和汇总；
    - export {task_id?}：CSV 文本 {filename, csv}；
    - mark {call_id 或 task_id, correct: true / false / null, note?}：标对 / 错（task_id 标在整个任务上）；
    - prices：查看单价；set_prices {models: {模型名: {input, output, cache_read?, cache_write?}}}（美元 / 百万 token，
      整份替换）；set {enabled}：开关记录；
    - clear {confirm: true}：删除全部记录和标记。"""
    action = req.get("action") or "list"
    if action in ("list", "export"):
        tid = clean_task_id(req.get("task_id"))
        rs = rows(tid)
        if action == "export":
            return {"filename": "ai_usage" + (f"_{re.sub(r'[^0-9A-Za-z_.-]+', '_', tid)}" if tid else "") + ".csv",
                    "csv": to_csv(rs), "rows": len(rs)}
        try:
            limit = int(req.get("limit") or 200)
        except (TypeError, ValueError):
            raise InputError("limit 须为整数") from None
        limit = max(1, min(limit, 5000))
        p = _read_prices()
        return {"enabled": p["enabled"] and not demo.enabled(), "demo": demo.enabled(), "rows": rs[-limit:],
                "total_rows": len(rs), "summary": summary(rs), "priced_models": sorted(p["models"])}
    if action == "mark":
        c = req.get("correct")
        if c not in (True, False, None):
            raise InputError("correct 须为 true、false 或 null")
        note = req.get("note") or ""
        if not isinstance(note, str) or len(note) > 500:
            raise InputError("备注须为 500 字以内的文字")
        if req.get("call_id"):
            key = str(req["call_id"])
            if not any(r["call_id"] == key for r in _read_rows()):
                raise InputError("没有这次调用的记录")
        else:
            tid = clean_task_id(req.get("task_id"))
            if not tid:
                raise InputError("请给出 call_id 或 task_id")
            key = "task:" + tid
        if demo.enabled():
            raise InputError("在线演示不保存任何记录")
        with _LOCK:
            m = _read_marks()
            if c is None and not note:
                m.pop(key, None)
            else:
                m[key] = {"correct": c, "note": note}
            securestore.write_json(_marks_file(), m)
        return {"ok": True, "key": key}
    if action == "prices":
        return _read_prices()
    if action in ("set_prices", "set"):
        if demo.enabled():
            raise InputError("在线演示不保存任何设置")
        with _LOCK:
            p = _read_prices()
            if action == "set":
                if not isinstance(req.get("enabled"), bool):
                    raise InputError("请选择记录还是不记录 AI 用量")
                p["enabled"] = req["enabled"]
            else:
                models = req.get("models")
                if not isinstance(models, dict) or len(models) > 200:
                    raise InputError("models 须为 {模型名: {input, output}} 的对象（最多 200 个）")
                clean: Dict[str, Dict[str, float]] = {}
                for name, v in models.items():
                    if not isinstance(name, str) or not 0 < len(name) <= 120 or not isinstance(v, dict):
                        raise InputError("每个模型须写成 模型名: {input: 输入单价, output: 输出单价}")
                    d = {k: _clean_price(v.get(k), f"{name} 的 {k}") for k in ("input", "output", "cache_read", "cache_write")}
                    if d["input"] is None or d["output"] is None:
                        raise InputError(f"{name} 须同时填输入和输出单价")
                    clean[name] = {k: x for k, x in d.items() if x is not None}
                p["models"] = clean
            securestore.write_json(_prices_file(), p)
        return _read_prices()
    if action == "clear":
        if req.get("confirm") is not True:
            raise InputError("删除全部 AI 用量记录需要先确认")
        with _LOCK:
            for f in (usage_file(), _marks_file()):
                if f.exists():
                    f.unlink()
        return {"ok": True}
    raise InputError("不认识的操作")


ROUTES = {"/api/ai/usage": usage_api}
