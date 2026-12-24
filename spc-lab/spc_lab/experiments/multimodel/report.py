"""汇总：按 模型 × 臂、模型 × 臂 × 题目类别 算正确率（95% 区间）、平均 token、平均花费、每答对一题的花费。

两种区间都给：
- Wilson 区间：把每一次作答当成独立的一次（23 题 × 3 次）；
- 按题目整群自助法（cluster bootstrap，2000 次，种子固定）：同一题的 3 次重复不独立，按题重抽更稳妥，论文正文建议用这个。
"""
from __future__ import annotations

import csv
import math
from collections import OrderedDict
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple


def wilson(k: int, n: int, z: float = 1.959964) -> Tuple[Optional[float], Optional[float]]:
    if n <= 0:
        return None, None
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, c - h), min(1.0, c + h)


def cluster_bootstrap(rows: List[Dict[str, Any]], B: int = 2000, seed: int = 20261224) -> Tuple[Optional[float], Optional[float]]:
    import numpy as np
    by_task: Dict[str, List[int]] = OrderedDict()
    for r in rows:
        by_task.setdefault(r["task"], []).append(1 if r["correct"] else 0)
    tasks = list(by_task.values())
    if len(tasks) < 2:
        return None, None
    rng = np.random.default_rng(seed)
    k = np.array([sum(t) for t in tasks], dtype=float)
    n = np.array([len(t) for t in tasks], dtype=float)
    idx = rng.integers(0, len(tasks), size=(B, len(tasks)))
    acc = k[idx].sum(axis=1) / n[idx].sum(axis=1)
    return float(np.quantile(acc, 0.025)), float(np.quantile(acc, 0.975))


def _f(v: Any) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def latest(rows: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """结果文件是只追加的：同一个编号以最后一行为准。"""
    d: Dict[str, Dict[str, Any]] = OrderedDict()
    for r in rows:
        d[r["item_id"]] = r
    return list(d.values())


def read_results(path: Path) -> List[Dict[str, Any]]:
    if not Path(path).is_file():
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def finished(r: Dict[str, Any]) -> bool:
    """这一次作答有结果（答对、答错、没给 JSON、被截断、拒答都算有结果）；网络、预算、密钥等原因没做完的不算。"""
    return r.get("status") == "done"


def _group(rows, keys):
    g: Dict[Tuple, List[Dict[str, Any]]] = OrderedDict()
    for r in rows:
        g.setdefault(tuple(r[k] for k in keys), []).append(r)
    return g


SUMMARY_COLUMNS = ["model_alias", "model", "arm", "category", "n", "correct", "accuracy", "wilson_lo", "wilson_hi",
                   "boot_lo", "boot_hi", "mean_input_tokens", "mean_output_tokens", "mean_calls", "mean_tool_calls",
                   "mean_cost_usd", "mean_cost_uncached_usd", "total_cost_usd", "cost_per_correct_usd",
                   "mean_latency_s", "n_no_json", "n_truncated_or_refused"]


def summarize(rows: List[Dict[str, Any]], by_category: bool = False) -> List[Dict[str, Any]]:
    rows = [dict(r, correct=str(r.get("correct")).lower() == "true") for r in latest(rows) if finished(r)]
    keys = ["model_alias", "model", "arm"] + (["category"] if by_category else [])
    out = []
    for key, rs in _group(rows, keys).items():
        n = len(rs)
        k = sum(1 for r in rs if r["correct"])
        lo, hi = wilson(k, n)
        blo, bhi = cluster_bootstrap(rs)
        cost = sum(_f(r.get("cost_usd")) for r in rs)
        d = dict(zip(keys, key))
        d.setdefault("category", "全部")
        d.update({"n": n, "correct": k, "accuracy": round(k / n, 4) if n else None,
                  "wilson_lo": None if lo is None else round(lo, 4), "wilson_hi": None if hi is None else round(hi, 4),
                  "boot_lo": None if blo is None else round(blo, 4), "boot_hi": None if bhi is None else round(bhi, 4),
                  "mean_input_tokens": round(sum(_f(r.get("input_tokens")) for r in rs) / n, 1),
                  "mean_output_tokens": round(sum(_f(r.get("output_tokens")) for r in rs) / n, 1),
                  "mean_calls": round(sum(_f(r.get("calls")) for r in rs) / n, 2),
                  "mean_tool_calls": round(sum(_f(r.get("tool_calls")) for r in rs) / n, 2),
                  "mean_cost_usd": round(cost / n, 6),
                  "mean_cost_uncached_usd": round(sum(_f(r.get("cost_uncached_usd")) for r in rs) / n, 6),
                  "total_cost_usd": round(cost, 6),
                  "cost_per_correct_usd": round(cost / k, 6) if k else None,
                  "mean_latency_s": round(sum(_f(r.get("latency_s")) for r in rs) / n, 2),
                  "n_no_json": sum(1 for r in rs if r.get("error_kind") in ("no_json", "missing_field")),
                  "n_truncated_or_refused": sum(1 for r in rs if r.get("error_kind") in ("length", "refusal"))})
        out.append(d)
    return out


def write_csv(path: Path, rows: List[Dict[str, Any]], columns: List[str]) -> None:
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=columns, extrasaction="ignore", lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({c: ("" if r.get(c) is None else r.get(c)) for c in columns})


def _pct(v):
    return "—" if v in (None, "") else f"{100 * float(v):.0f}%"


def markdown(overall: List[Dict[str, Any]], cats: List[Dict[str, Any]], meta: Dict[str, Any]) -> str:
    lines = ["# 多模型对比结果汇总", "",
             f"- 生成时间：{meta.get('generated', '')}",
             f"- 模式：{meta.get('mode', '')}（mock = 假的 AI 服务，只用来检查流程，数字没有意义）",
             f"- 已完成 {meta.get('done', 0)} / 计划 {meta.get('planned', 0)} 次作答", "",
             "## 各模型、各臂的正确率", "",
             "| 模型 | 臂 | 作答次数 | 答对 | 正确率 | 95% 区间（按题自助法） | 95% 区间（Wilson） | 平均输入 token | 平均输出 token | 平均花费（美元） | 每答对一题花费 |",
             "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in overall:
        lines.append(f"| {r['model_alias']}（{r['model']}） | {r['arm']} | {r['n']} | {r['correct']} | {_pct(r['accuracy'])} | "
                     f"{_pct(r['boot_lo'])}–{_pct(r['boot_hi'])} | {_pct(r['wilson_lo'])}–{_pct(r['wilson_hi'])} | "
                     f"{r['mean_input_tokens']:.0f} | {r['mean_output_tokens']:.0f} | {r['mean_cost_usd']:.4f} | "
                     f"{'—' if r['cost_per_correct_usd'] is None else format(r['cost_per_correct_usd'], '.4f')} |")
    lines += ["", "## 按题目类别", "", "| 模型 | 臂 | 类别 | 次数 | 正确率 |", "|---|---|---|---|---|"]
    for r in cats:
        lines.append(f"| {r['model_alias']} | {r['arm']} | {r['category']} | {r['n']} | {_pct(r['accuracy'])} |")
    lines += ["", "说明：同一题的 3 次重复不是独立的，正文建议用按题自助法的区间；Wilson 区间把每次作答当独立样本，偏窄。",
              "花费按 models.json 里官网单价计算；“无缓存花费”（summary CSV 的 mean_cost_uncached_usd）是同样的 token 全按普通输入价的花费。"]
    return "\n".join(lines) + "\n"
