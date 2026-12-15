"""实证分析建议·第二层：本机元学习器（改版方案 7.7）。

不是语言模型，只是经典的 k 近邻（kNN）：
  输入  数据体检得到的元特征（样本量、维数、缺失率、自相关、偏度、条件数……，不含原始数据）；
  输出  过去相似数据集上你采纳过的预处理、规则和控制图，按距离加权投票。
案例存在 $SPC_LAB_HOME/cases.jsonl（默认 ~/.spc-lab/cases.jsonl），每行一个案例：
  {"id", "time", "dataset", "meta": {...}, "rules": [...], "preprocess": [...], "charts": [...], "outcome": "..."}
你在体检页点“采纳这些建议”时追加一条。案例少于 MIN_CASES（10）条时只用规则；满 10 条后 kNN 参与推荐，
并在每条建议上注明来自哪一层。只用 numpy 与标准库，训练就是读文件，毫秒级。

可选的“文献先验”（默认关闭）：set_prior_provider(fn) 注册一个返回先验案例列表的函数（文献知识库用
knowledge.prior_cases）。先验案例带 weight（< 1，投票时乘上）、features（只在这些元特征上算距离）和 prior=True；
案例不足 10 条时单列在 out["prior"]，满 10 条后以低权重并入 kNN。不注册时行为与原来完全一样。
"""
from __future__ import annotations

import json
import math
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np

from . import securestore

MIN_CASES = 10
K = 5
MAX_CASES = 5000
MAX_ITEMS = 40
MAX_NOTE = 500

# 元特征及其尺度（距离按 (a−b)/尺度 计算；尺度固定，不随案例变化，案例少时也稳定）
FEATURES: List[Tuple[str, float, float]] = [  # (名称, 尺度, 上限)
    ("log_n", 0.5, 7.0), ("log_p", 0.3, 3.0), ("missing_rate", 0.05, 1.0), ("outlier_rate", 0.02, 1.0),
    ("max_abs_skew", 1.0, 10.0), ("max_abs_kurt", 3.0, 50.0), ("frac_nonnormal", 0.5, 1.0),
    ("max_abs_r1", 0.25, 1.0), ("frac_autocorr", 0.5, 1.0), ("frac_trend", 0.5, 1.0), ("frac_unit_root", 0.5, 1.0),
    ("frac_changepoint", 0.5, 1.0), ("log_cond", 1.0, 16.0), ("max_abs_corr", 0.3, 1.0),
    ("frac_count", 0.5, 1.0), ("frac_binary", 0.5, 1.0), ("frac_lowres", 0.5, 1.0),
    ("has_label", 1.0, 1.0), ("has_subgroups", 1.0, 1.0), ("phase1_frac", 0.3, 1.0),
]
FEATURE_NAMES = [f[0] for f in FEATURES]

_LOCK = threading.Lock()
_PRIOR_PROVIDER: Optional[Callable[[], List[Dict[str, Any]]]] = None


def set_prior_provider(fn: Optional[Callable[[], List[Dict[str, Any]]]]) -> None:
    """注册（或用 None 取消）文献先验案例的来源。"""
    global _PRIOR_PROVIDER
    _PRIOR_PROVIDER = fn


def prior_cases() -> List[Dict[str, Any]]:
    """注册的先验案例（出错或未注册时为空列表）；只保留格式正确的。"""
    if _PRIOR_PROVIDER is None:
        return []
    try:
        cs = _PRIOR_PROVIDER() or []
    except Exception:  # 先验出问题不影响推荐
        return []
    out = []
    for c in cs[:MAX_CASES]:
        if isinstance(c, dict) and isinstance(c.get("meta"), dict):
            c = dict(c, prior=True)
            try:
                c["weight"] = min(max(float(c.get("weight", 0.3)), 0.0), 1.0)
            except (TypeError, ValueError):
                c["weight"] = 0.3
            out.append(c)
    return out


def _home() -> Path:
    from .resources import user_home   # 当前账号的数据目录（单用户时就是 SPC_LAB_HOME，默认 ~/.spc-lab）
    return user_home()


def cases_path() -> Path:
    return _home() / "cases.jsonl"


def vector(meta: Dict[str, Any]) -> np.ndarray:
    out = []
    for name, scale, cap in FEATURES:
        v = meta.get(name)
        if isinstance(v, bool):
            v = float(v)
        try:
            v = float(v)
        except (TypeError, ValueError):
            v = 0.0
        if not math.isfinite(v):
            v = cap
        out.append(min(max(v, -cap), cap) / scale)
    return np.array(out)


def clean_meta(meta: Any) -> Dict[str, float]:
    """只保留已知的数值元特征（网页传回的 meta 也经过这里，不会存进任意内容）。"""
    if not isinstance(meta, dict):
        return {}
    out: Dict[str, float] = {}
    for name, _, cap in FEATURES + [("n", 1, 1e9), ("p", 1, 1e4)]:
        v = meta.get(name)
        if isinstance(v, bool):
            v = float(v)
        if isinstance(v, (int, float)) and math.isfinite(float(v)):
            out[name] = float(min(max(float(v), -cap), cap))
    return out


def _str_list(v: Any) -> List[str]:
    if not isinstance(v, (list, tuple)):
        return []
    out = []
    for s in v[:MAX_ITEMS]:
        if isinstance(s, str) and 0 < len(s) <= 80:
            out.append(s)
    return list(dict.fromkeys(out))


# ====================================================================== 案例文件
def load_cases() -> List[Dict[str, Any]]:
    p = cases_path()
    if not p.exists():
        return []
    out = []
    with _LOCK:
        try:
            lines = securestore.read_text(p).splitlines()
        except (OSError, UnicodeDecodeError, ValueError):
            return []
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            c = json.loads(line)
        except ValueError:
            continue  # 坏行跳过
        if isinstance(c, dict) and isinstance(c.get("meta"), dict):
            out.append(c)
    return out[-MAX_CASES:]


def add_case(meta: Dict[str, Any], choices: Dict[str, Any], dataset: str = "") -> Dict[str, Any]:
    """追加一条案例：meta 为元特征，choices = {rules, preprocess, charts, outcome}。"""
    m = clean_meta(meta)
    if not m:
        raise ValueError("缺少数据体检的元特征，请先做一次体检")
    if not isinstance(choices, dict):
        raise ValueError("choices 须为对象")
    case = {"id": uuid.uuid4().hex[:10], "time": round(time.time(), 3), "dataset": str(dataset)[:80],
            "meta": m, "rules": _str_list(choices.get("rules")), "preprocess": _str_list(choices.get("preprocess")),
            "charts": _str_list(choices.get("charts")),
            "outcome": str(choices.get("outcome") or "")[:MAX_NOTE]}
    if not (case["rules"] or case["preprocess"] or case["charts"]):
        raise ValueError("没有选中任何建议")
    p = cases_path()
    with _LOCK:
        p.parent.mkdir(parents=True, exist_ok=True)
        securestore.append_text(p, json.dumps(case, ensure_ascii=False) + "\n")   # 登录并加密时整份重新加密
        # 超过上限时只保留最近的 MAX_CASES 条
        try:
            lines = securestore.read_text(p).splitlines()
            if len(lines) > MAX_CASES * 1.2:
                securestore.write_text(p, "\n".join(lines[-MAX_CASES:]) + "\n")
        except OSError:
            pass
    return case


def clear_cases() -> int:
    p = cases_path()
    with _LOCK:
        if not p.exists():
            return 0
        n = sum(1 for line in securestore.read_text(p).splitlines() if line.strip())
        p.unlink()
    return n


def delete_case(case_id: str) -> bool:
    p = cases_path()
    with _LOCK:
        if not p.exists():
            return False
        lines = securestore.read_text(p).splitlines()
        keep = [ln for ln in lines if ln.strip() and f'"id": "{case_id}"' not in ln]
        if len(keep) == len([ln for ln in lines if ln.strip()]):
            return False
        securestore.write_text(p, "\n".join(keep) + ("\n" if keep else ""))
    return True


# ====================================================================== kNN
def neighbours(meta: Dict[str, Any], cases: List[Dict[str, Any]], k: int = K) -> List[Tuple[float, Dict[str, Any]]]:
    if not cases:
        return []
    q = vector(meta)
    X = np.array([vector(c["meta"]) for c in cases])
    d = np.sqrt(np.sum((X - q) ** 2, axis=1))
    for i, c in enumerate(cases):
        feats = c.get("features")
        if feats:   # 只知道部分元特征的案例（文献先验）：在已知特征上算距离，再按特征数放大到同一尺度
            mask = np.array([n in feats for n in FEATURE_NAMES])
            if mask.any():
                d[i] = float(np.sqrt(np.sum((X[i] - q)[mask] ** 2) * len(FEATURE_NAMES) / mask.sum()))
    idx = np.argsort(d, kind="stable")[:k]
    return [(float(d[i]), cases[i]) for i in idx]


def knn_recommend(meta: Dict[str, Any], cases: Optional[List[Dict[str, Any]]] = None, k: int = K
                  ) -> Dict[str, Any]:
    """距离加权投票：权重 w = 1 / (d + 0.5)；score = 该项得票权重 / 总权重（0–1）。"""
    cases = load_cases() if cases is None else cases
    nb = neighbours(meta, cases, k)
    if not nb:
        return {"items": [], "neighbours": []}
    tot = 0.0
    votes: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for d, c in nb:
        w = float(c.get("weight", 1.0)) / (d + 0.5)
        tot += w
        for kind, key in (("rule", "rules"), ("preprocess", "preprocess"), ("chart", "charts")):
            for item in c.get(key, []):
                v = votes.setdefault((kind, item), {"kind": kind, "key": item, "w": 0.0, "votes": 0})
                v["w"] += w
                v["votes"] += 1
    items = []
    for v in votes.values():
        items.append({"kind": v["kind"], "key": v["key"], "score": round(v["w"] / tot, 3), "votes": v["votes"],
                      "layer": "knn"})
    items.sort(key=lambda a: (-a["score"], a["kind"], a["key"]))
    return {"items": items,
            "neighbours": [{"id": c.get("id"), "distance": round(d, 3), "dataset": c.get("dataset", ""),
                            "outcome": c.get("outcome", ""), "time": c.get("time"),
                            **({"prior": True, "cites": c.get("cites", [])} if c.get("prior") else {})}
                           for d, c in nb]}


def recommend(meta: Dict[str, Any], rule_recs: List[Dict[str, Any]], min_cases: int = MIN_CASES, k: int = K,
              labels: Optional[Dict[str, Dict[str, str]]] = None) -> Dict[str, Any]:
    """规则优先；案例 ≥ min_cases 时加入 kNN：
       - 规则建议上标出 knn_support（相似案例中采纳过该规则的加权比例）；
       - kNN 投票 ≥ 0.5、但规则没有给出的项单列出来，layer = "knn"。"""
    cases = load_cases()
    n = len(cases)
    priors = prior_cases()
    out: Dict[str, Any] = {"rules": rule_recs, "knn": [], "neighbours": [], "n_cases": n, "min_cases": min_cases}
    if n < min_cases:
        out["layer_used"] = "rules"
        out["note"] = {"zh": f"案例库里有 {n} 条案例，满 {min_cases} 条后启用 kNN 元学习器；现在只用规则。",
                       "en": f"{n} saved cases; the kNN meta-learner starts at {min_cases}. Rules only for now."}
        if priors:
            pr = knn_recommend(meta, priors, k)
            rule_charts = {c["key"] for a in rule_recs for c in a.get("charts", [])}
            items = []
            for it in pr["items"]:
                if it["score"] < 0.5 or (it["kind"] == "chart" and it["key"] in rule_charts):
                    continue
                lab = (labels or {}).get(it["key"])
                items.append(dict(it, layer="prior", **({"label": lab} if lab else {})))
            out["prior"] = items
            out["prior_neighbours"] = pr["neighbours"]
        return out
    kr = knn_recommend(meta, cases + priors, k)
    support = {(it["kind"], it["key"]): it["score"] for it in kr["items"]}
    rule_ids = {a["id"] for a in rule_recs}
    rule_charts = {c["key"] for a in rule_recs for c in a.get("charts", [])} | \
                  {c["key"] for a in rule_recs for c in a.get("cc_charts", [])}
    for a in rule_recs:
        a["knn_support"] = support.get(("rule", a["id"]), 0.0)
    extra = []
    for it in kr["items"]:
        if it["score"] < 0.5:
            continue
        if (it["kind"] == "rule" and it["key"] in rule_ids) or (it["kind"] == "chart" and it["key"] in rule_charts):
            continue
        lab = (labels or {}).get(it["key"])
        if lab:
            it["label"] = lab
        extra.append(it)
    out.update(knn=extra, neighbours=kr["neighbours"], layer_used="rules+knn",
               all_votes=kr["items"][:30],
               note={"zh": f"已用 {n} 条案例中最相似的 {len(kr['neighbours'])} 条做 kNN 推荐（距离加权投票）。",
                     "en": f"kNN used the {len(kr['neighbours'])} most similar of {n} saved cases (distance-weighted vote)."})
    return out
