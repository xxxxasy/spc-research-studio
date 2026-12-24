"""从模型的回答里取出 JSON 答案，按每题的相对容差评分。

规则（与 tasks.json 的 scoring 一致）：每个数值字段 |答案 − 参考| ≤ rel_tol × |参考| 记为对（参考为 0 时用绝对误差 ≤ rel_tol）；
组号列表须与参考完全相同（不计顺序，不能多也不能少）；文字字段（例如“哪个更快”）不分大小写、去掉首尾空白后相同；
全部字段都对，这题才算对。没找到 JSON 或缺字段，这题记错，error_kind 记 no_json / missing_field。
"""
from __future__ import annotations

import json
import math
import re
from typing import Any, Dict, List, Optional, Tuple

EMPTY_WORDS = {"", "无", "没有", "none", "null", "nan", "[]", "empty", "无超限", "无超限点"}


def format_request(fields: List[str], example: Dict[str, Any]) -> str:
    """附在题目后面的答案格式要求（中文）。"""
    ex = json.dumps(example, ensure_ascii=False)
    return ("\n\n【答案格式】请在回答的最后单独给出一个 JSON 对象（可以放在 ```json 代码块里），只包含这些字段："
            + "、".join(fields) + "。数值字段填数字（不要带单位或百分号，不要写成文字），尽量保留 4 位以上有效数字；"
            "组号或观测号字段填整数列表（从 1 数起，没有就填 []）；文字字段填一个词。例如："
            + ex)


def example_for(reference: Dict[str, Any]) -> Dict[str, Any]:
    """格式示例：字段名照抄，值换成占位（不泄露参考答案）。"""
    out: Dict[str, Any] = {}
    for k, v in reference.items():
        if isinstance(v, list):
            out[k] = [1, 2]
        elif isinstance(v, str):
            out[k] = "文字"
        else:
            out[k] = 0.0
    return out


# ====================================================================== 取 JSON
def _objects(text: str) -> List[Dict[str, Any]]:
    """文字里所有能解析的 JSON 对象（代码块里的优先，按出现顺序）。"""
    found: List[Dict[str, Any]] = []
    for m in re.finditer(r"```(?:json|JSON)?\s*(\{.*?\})\s*```", text, flags=re.S):
        try:
            v = json.loads(m.group(1))
            if isinstance(v, dict):
                found.append(v)
        except ValueError:
            pass
    # 再找裸的 {...}：从每个 { 起做括号匹配
    depth, start, in_str, esc = 0, None, False, False
    for i, ch in enumerate(text):
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"' and depth > 0:
            in_str = True
        elif ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}" and depth > 0:
            depth -= 1
            if depth == 0 and start is not None:
                try:
                    v = json.loads(text[start:i + 1])
                    if isinstance(v, dict) and v not in found:
                        found.append(v)
                except ValueError:
                    pass
                start = None
    return found


def _norm_key(k: str) -> str:
    return re.sub(r"[\s_\-]", "", str(k)).lower()


def extract_answer(text: str, fields: List[str]) -> Optional[Dict[str, Any]]:
    """取最后一个包含最多题目字段的 JSON 对象；字段名不分大小写、忽略空格和下划线。"""
    want = {_norm_key(f): f for f in fields}
    best, best_n = None, 0
    for obj in _objects(text or ""):
        cand = {want[_norm_key(k)]: v for k, v in obj.items() if _norm_key(k) in want}
        if len(cand) >= best_n and cand:
            best, best_n = cand, len(cand)
    return best


# ====================================================================== 评分
def _num(v: Any) -> Optional[float]:
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        f = float(v)
    elif isinstance(v, str):
        s = v.strip().replace(",", "").replace("−", "-")
        m = re.fullmatch(r"[-+]?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?", s)
        if not m:
            return None
        f = float(s)
    else:
        return None
    return f if math.isfinite(f) else None


def _int_list(v: Any) -> Optional[List[int]]:
    if v is None:
        return []
    if isinstance(v, str):
        s = v.strip().lower()
        if s in EMPTY_WORDS:
            return []
        parts = [p for p in re.split(r"[\s,，、;；]+", s.strip("[]（）()")) if p]
        v = parts
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        v = [v]
    if not isinstance(v, list):
        return None
    out = []
    for x in v:
        f = _num(x)
        if f is None or abs(f - round(f)) > 1e-9:
            return None
        out.append(int(round(f)))
    return out


def score_field(ref: Any, got: Any, rel_tol: float) -> Tuple[bool, Optional[float]]:
    """返回 (是否正确, 相对误差)；列表和文字字段的相对误差为 None。"""
    if isinstance(ref, list):
        g = _int_list(got)
        return (g is not None and sorted(set(g)) == sorted(set(int(x) for x in ref)) and len(g) == len(set(g))), None
    if isinstance(ref, str):
        return (isinstance(got, str) and got.strip().lower() == ref.strip().lower()), None
    g = _num(got)
    if g is None:
        return False, None
    r = float(ref)
    err = abs(g - r) / abs(r) if r != 0 else abs(g)
    return err <= rel_tol, err


def score(task: Dict[str, Any], reply: str) -> Dict[str, Any]:
    fields = task["answer_fields"]
    ref = task["reference"]
    ans = extract_answer(reply, fields)
    if ans is None:
        return {"correct": False, "answer": None, "field_ok": {}, "rel_err": {}, "error_kind": "no_json"}
    ok: Dict[str, bool] = {}
    errs: Dict[str, Optional[float]] = {}
    for f in fields:
        if f not in ans:
            ok[f] = False
            continue
        ok[f], errs[f] = score_field(ref[f], ans[f], float(task["rel_tol"]))
    missing = [f for f in fields if f not in ans]
    return {"correct": all(ok.values()) and not missing, "answer": ans, "field_ok": ok, "rel_err": errs,
            "error_kind": "missing_field" if missing else ""}
