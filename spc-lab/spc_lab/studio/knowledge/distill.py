"""汇总成“常见做法”，提炼成规则与给 meta_learner 的文献先验案例（平时不花 token）。"""
from __future__ import annotations

import json
import math
import time

from collections import Counter, OrderedDict
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from .. import securestore
from ._base import DISTILL_VERSION, MIN_SUPPORT, PRIOR_WEIGHT, _LOCK, _atomic_write, distilled_file, safe_id
from .features import CHARTS, DATASETS, DATA_TYPES, FAMILIES, FAULT_TYPES, LIMIT_METHODS, METRICS, PHASE1, SHIFT_UNITS
from .cards import active_cards, all_cards
from .ingest import _sha


# ====================================================================== 汇总成“常见做法”
FACETS = OrderedDict([
    ("charts", ("提出 / 使用的控制图", CHARTS)), ("families", ("方法族", FAMILIES)), ("baselines", ("对比方法", CHARTS)),
    ("arl0", ("ARL₀ 目标", None)), ("limit_style", ("控制限口径", {"arl0": ("按 ARL₀ 校准",), "alpha": ("固定 α / 分位数",)})),
    ("limit_methods", ("控制限怎么定", LIMIT_METHODS)), ("shift_units", ("偏移幅度的单位", SHIFT_UNITS)),
    ("fault_types", ("故障 / 偏移类型", FAULT_TYPES)), ("replications", ("重复次数", None)),
    ("data_type", ("数据类型", {k: (v,) for k, v in DATA_TYPES.items()})),
    ("autocorrelation", ("时间相关性", {"yes": ("考虑自相关",), "no": ("假设观测独立",), "unknown": ("未说明",)})),
    ("datasets", ("实证数据集", DATASETS)), ("phase1", ("第一阶段处理", PHASE1)), ("metrics", ("评价指标", METRICS)),
    ("code_available", ("代码公开", {"yes": ("公开",), "no": ("未公开",), "unknown": ("未说明",)})),
])


def _label(facet: str, value: Any) -> str:
    table = FACETS[facet][1]
    if table and value in table:
        v = table[value]
        return v[0] if isinstance(v, tuple) else str(v)
    if facet == "arl0":
        return f"ARL₀ = {value}"
    return str(value)


def _cards_list(cards: Optional[Dict[str, Dict[str, Any]]]) -> List[Dict[str, Any]]:
    """参与汇总、提炼和问答的卡片：缺省是全部卡片里没标“测试 / 排除”的；传入的卡片也去掉标了排除的。"""
    cs = active_cards() if cards is None else cards
    cl = list(cs.values()) if isinstance(cs, dict) else list(cs)
    return [c for c in cl if not c.get("excluded")]


def patterns(cards: Any = None) -> Dict[str, Any]:
    """跨卡片计数：每个取值有多少篇、是哪几篇（卡片编号）。"""
    cl = _cards_list(cards)
    facets: Dict[str, Any] = OrderedDict()
    for facet, (label, _) in FACETS.items():
        cnt: Dict[Any, List[str]] = OrderedDict()
        for c in cl:
            f = c["features"]
            if facet == "replications":
                vals = [f["replications"]] if f["replications"] else (["unstated"] if f["replications_unstated"] else [])
            else:
                v = f.get(facet)
                vals = v if isinstance(v, list) else ([v] if v not in (None, "") else [])
            for val in dict.fromkeys(vals):
                cnt.setdefault(val, []).append(c["id"])
        items = [{"value": k, "label": ("未说明重复次数" if k == "unstated" else _label(facet, k)),
                  "count": len(v), "cards": v} for k, v in cnt.items()]
        items.sort(key=lambda a: (-a["count"], str(a["value"])))
        facets[facet] = {"label": label, "items": items}
    reps = sorted(c["features"]["replications"] for c in cl if c["features"]["replications"])
    stats = {"replications": ({"n": len(reps), "median": reps[len(reps) // 2], "min": reps[0], "max": reps[-1]}
                              if reps else None)}
    return {"n_cards": len(cl), "card_ids": [c["id"] for c in cl], "facets": facets, "stats": stats,
            "observations": observations(cl)}


def _ids(cs: Iterable[Dict[str, Any]]) -> List[str]:
    return [c["id"] for c in cs]


def _cite(ids: Iterable[str]) -> str:
    return "".join(f"[{i}]" for i in ids)


def observations(cl: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """自动生成的跨论文观察（类似 docs/knowledge/index.md 的“跨论文观察”），每条带卡片编号。"""
    out = []
    arl = [c for c in cl if "arl0" in c["features"]["limit_style"]]
    alp = [c for c in cl if "alpha" in c["features"]["limit_style"] and "arl0" not in c["features"]["limit_style"]]
    if arl and alp:
        out.append({"key": "arl0_vs_alpha", "cards": _ids(arl + alp),
                    "zh": f"按 ARL₀ 定限的论文 {len(arl)} 篇 {_cite(_ids(arl))}，按固定 α / 分位数定限的 {len(alp)} 篇 "
                          f"{_cite(_ids(alp))}；两类“虚警”不可直接比较，比较前应统一校准到同一 ARL₀。",
                    "en": f"{len(arl)} papers set limits by ARL₀ and {len(alp)} by a fixed α / quantile; their false-alarm "
                          "rates are not comparable, so calibrate everything to one ARL₀ before comparing."})
    ds = Counter(d for c in cl for d in c["features"]["datasets"])
    for d, n in ds.most_common():
        if n < MIN_SUPPORT:
            break
        cs = [c for c in cl if d in c["features"]["datasets"]]
        lab = DATASETS[d][0] if d in DATASETS else d
        out.append({"key": f"dataset_{d}", "cards": _ids(cs),
                    "zh": f"{lab} 被 {n} 篇用作实证基准 {_cite(_ids(cs))}；用同一数据集时按文献的训练 / 测试划分，便于对照。",
                    "en": f"{lab} is the empirical benchmark in {n} papers; reuse their train / test split to compare."})
    ind = [c for c in cl if c["features"]["autocorrelation"] == "no"]
    if len(ind) >= MIN_SUPPORT:
        yes = [c for c in cl if c["features"]["autocorrelation"] == "yes"]
        out.append({"key": "independence", "cards": _ids(ind),
                    "zh": f"{len(ind)} 篇明确假设观测时间独立 {_cite(_ids(ind))}"
                          + (f"，考虑自相关的只有 {len(yes)} 篇 {_cite(_ids(yes))}" if yes else "")
                          + "；可以用 AR(1) / VAR(1) 过程检验这些方法在自相关下的 ARL₀ 失真。",
                    "en": f"{len(ind)} papers assume temporally independent observations; test their ARL₀ distortion "
                          "under AR(1) / VAR(1) processes."})
    g2 = [c for c in cl if c["features"]["grid2d"]]
    if len(g2) >= MIN_SUPPORT:
        out.append({"key": "grid2d", "cards": _ids(g2),
                    "zh": f"{len(g2)} 篇把偏移网格做成二维（幅度 × 受影响变量数 / 稀疏度）{_cite(_ids(g2))}。",
                    "en": f"{len(g2)} papers use a 2-D shift grid (magnitude × number of affected variables)."})
    rs = [c for c in cl if set(c["features"]["limit_methods"]) & {"bootstrap", "permutation", "monte_carlo", "conformal"}]
    if len(rs) >= MIN_SUPPORT:
        out.append({"key": "resampling_limits", "cards": _ids(rs),
                    "zh": f"没有闭式分布时，{len(rs)} 篇用重抽样 / 模拟定控制限 {_cite(_ids(rs))}。",
                    "en": f"Without a closed-form null distribution, {len(rs)} papers set limits by resampling / simulation."})
    un = [c for c in cl if c["features"]["replications_unstated"]]
    if len(un) >= MIN_SUPPORT:
        out.append({"key": "replications_unstated", "cards": _ids(un),
                    "zh": f"{len(un)} 篇做了模拟却没有写清重复次数 {_cite(_ids(un))}；自己的论文应写明重复次数和蒙特卡洛标准误。",
                    "en": f"{len(un)} papers with simulations do not state the number of replications; report it and the "
                          "Monte Carlo standard error."})
    loc = [c for c in cl if c["features"]["localisation"]]
    if len(loc) >= MIN_SUPPORT:
        q = [c for c in loc if set(c["features"]["metrics"]) & {"HR@k", "FDR"} and c["features"]["has_simulation"]]
        out.append({"key": "localisation", "cards": _ids(loc),
                    "zh": f"{len(loc)} 篇涉及故障定位 / 根因 {_cite(_ids(loc))}" +
                          (f"，其中在有真值的模拟里定量评价的 {len(q)} 篇 {_cite(_ids(q))}" if q else "，多为定性评价") + "。",
                    "en": f"{len(loc)} papers address fault localisation / root cause; quantitative evaluation needs "
                          "simulations with known ground truth."})
    est = [c for c in cl if "estimation_effect" in c["features"]["phase1"]]
    if len(est) >= MIN_SUPPORT:
        out.append({"key": "estimation_effect", "cards": _ids(est),
                    "zh": f"{len(est)} 篇讨论了第一阶段估计对条件 ARL₀ 的影响 {_cite(_ids(est))}。",
                    "en": f"{len(est)} papers discuss how Phase I estimation shifts the conditional ARL₀."})
    return out


# ====================================================================== 提炼（第一层：规则 + 元学习器先验）
def _meta(m: Dict[str, Any], k: str, d: Any = 0) -> Any:
    v = m.get(k, d)
    return d if v is None else v


CONDITIONS: Dict[str, Tuple[str, Callable[[Dict[str, Any], Dict[str, Any]], bool]]] = {
    "always": ("任何数据", lambda m, r: True),
    "univariate": ("单变量数据", lambda m, r: _meta(m, "p", 1) == 1),
    "multivariate": ("多元数据", lambda m, r: _meta(m, "p", 1) > 1),
    "mv5": ("变量较多（≥ 5）", lambda m, r: _meta(m, "p", 1) >= 5),
    "high_dim": ("变量很多（≥ 10）", lambda m, r: _meta(m, "p", 1) >= 10),
    "autocorr": ("有自相关", lambda m, r: _meta(m, "frac_autocorr") > 0),
    "nonnormal": ("明显非正态", lambda m, r: _meta(m, "frac_nonnormal_bad") > 0),
    "labelled": ("有故障标签", lambda m, r: bool(_meta(m, "has_label")) and _meta(m, "fault_rate") > 0),
    "phase1_short": ("第一阶段偏短", lambda m, r: _meta(m, "phase1_len", 10 ** 9) <
                     (100 if _meta(m, "p", 1) == 1 else max(100, 10 * _meta(m, "p", 1)))),
}
GROUP_OF = {"univariate": "univariate", "multivariate": "multivariate", "high_dim": "multivariate",
            "profile": "multivariate", "multi_stream": "multivariate"}


def _chart_name(k: str) -> str:
    return CHARTS[k][0] if k in CHARTS else k


def _rule(rid: str, category: str, priority: int, cond: str, cards: List[str], zh: Tuple[str, str, str],
          en: Tuple[str, str, str], charts: Optional[List[str]] = None, tags: Optional[List[str]] = None,
          facet: str = "", value: Any = None, value_support: Optional[Dict[str, List[str]]] = None) -> Dict[str, Any]:
    """support 只数真正支持标题这句话的卡片；value_support 给出每个取值各有哪几篇（规则里列了多个取值时）。"""
    cards = list(dict.fromkeys(cards))
    out_vs = {str(k): list(dict.fromkeys(v)) for k, v in (value_support or {}).items()}
    return {"id": rid, "category": category, "priority": priority, "condition": cond,
            "condition_name": CONDITIONS[cond][0], "support": len(cards), "cites": cards, "value_support": out_vs,
            "charts": list(dict.fromkeys(charts or [])), "tags": tags or [], "facet": facet, "value": value,
            "zh": {"title": zh[0], "action": zh[1], "why": zh[2]}, "en": {"title": en[0], "action": en[1], "why": en[2]}}


def derive_rule_specs(cl: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """从卡片推出规则（可序列化的规则说明）；每条至少 MIN_SUPPORT 篇论文支持。"""
    rules: List[Dict[str, Any]] = []
    groups = {"univariate": [c for c in cl if GROUP_OF.get(c["features"]["data_type"]) == "univariate"],
              "multivariate": [c for c in cl if GROUP_OF.get(c["features"]["data_type"]) == "multivariate"]}
    gz = {"univariate": "单变量", "multivariate": "多元"}
    ge = {"univariate": "univariate", "multivariate": "multivariate"}
    for g, cs in groups.items():
        # ARL₀ 目标：每个取值分别计数。只有一个最常用值时标题写它、只数用它的卡片；
        # 几个值并列最常用时（例如 200 和 1000 各 2 篇）标题写“普遍做共同 ARL₀ 校准，常用值 … 或 …”，数用其中任一值的卡片
        cnt = Counter(v for c in cs for v in dict.fromkeys(c["features"]["arl0"]))
        common = [(v, n) for v, n in cnt.most_common() if n >= MIN_SUPPORT]
        if common:
            per = {v: [c["id"] for c in cs if v in c["features"]["arl0"]] for v, _ in common}
            top_n = common[0][1]
            tops = [v for v, n in common if n == top_n]
            sup = [i for v in tops for i in per[v]]
            txt = "、".join(f"{v}（{n} 篇）" for v, n in common)
            if len(tops) == 1:
                tz = f"文献中{gz[g]}比较常用的 ARL₀：{tops[0]}（{top_n} 篇）"
                te = f"Common ARL₀ in {ge[g]} papers: {tops[0]} ({top_n} papers)"
            else:
                tz = (f"文献中{gz[g]}比较普遍做共同 ARL₀ 校准，常用值 "
                      + " 或 ".join(f"{v}（{top_n} 篇）" for v in tops))
                te = (f"{ge[g].capitalize()} papers usually calibrate to a common ARL₀; usual values "
                      + " or ".join(f"{v} ({top_n} papers each)" for v in tops))
            rules.append(_rule(f"kb_arl0_{g}", "limits", 2, g, sup,
                               (tz,
                                f"同类论文的在控 ARL₀ 目标：{txt}。在 ARL₀ 校准页把所有对比方法校准到同一个目标再比较 ARL₁。",
                                "只有在相同 ARL₀ 下比较失控 ARL 才公平；沿用文献常用目标便于和已发表结果对照。"),
                               (te,
                                f"In-control ARL₀ targets used by similar papers: "
                                + ", ".join(f"{v} ({n} papers)" for v, n in common)
                                + ". Calibrate every method to one target on the ARL₀ calibration page before comparing ARL₁.",
                                "Out-of-control ARLs are only comparable at equal ARL₀; reusing the usual target eases "
                                "comparison with published results."),
                               tags=["limits", "kb"], facet="arl0", value=tops, value_support=per))
        # 固定 α 与 ARL₀ 混用
        alp = [c for c in cs if "alpha" in c["features"]["limit_style"] and "arl0" not in c["features"]["limit_style"]]
        arl = [c for c in cs if "arl0" in c["features"]["limit_style"]]
        if len(alp) >= MIN_SUPPORT:
            rules.append(_rule(f"kb_alpha_{g}", "limits", 1, g, [c["id"] for c in alp],
                               ("有些对比方法用固定 α 定限：先统一到同一 ARL₀",
                                f"{len(alp)} 篇同类论文用 99% / 固定 α 或分位数定控制限"
                                + (f"，另有 {len(arl)} 篇按 ARL₀ 校准" if arl else "")
                                + "。把这类方法纳入比较时，在 ARL₀ 校准页重新校准它们的控制限，而不是沿用原文的 α。",
                                "固定 α 的单点虚警率与 ARL₀ 不是同一口径；不统一就比较检测率会高估虚警多的方法。"),
                               ("Some baselines use a fixed α: recalibrate to one ARL₀",
                                f"{len(alp)} similar papers set limits by 99% / fixed α or quantiles. Recalibrate those methods "
                                "on the ARL₀ calibration page instead of keeping the paper's α.",
                                "A per-point α is not an ARL₀; comparing detection rates without aligning them favours "
                                "methods with more false alarms."),
                               tags=["limits", "kb"], facet="limit_style", value="alpha"))
        # 对比方法
        bc = Counter()
        for c in cs:
            for b in dict.fromkeys(c["features"]["baselines"] + c["features"]["charts"]):
                bc[b] += 1
        common_b = [(b, n) for b, n in bc.most_common() if n >= MIN_SUPPORT]
        if common_b:
            keys = [b for b, _ in common_b]
            per_b = {b: [c["id"] for c in cs if b in c["features"]["baselines"] + c["features"]["charts"]] for b in keys[:8]}
            # 标题列出前 4 个方法：只数至少用了其中一个的卡片
            sup = [c["id"] for c in cs if set(c["features"]["baselines"] + c["features"]["charts"]) & set(keys[:4])]
            lib = [CHARTS[b][3] for b in keys if b in CHARTS and CHARTS[b][3]]
            rules.append(_rule(f"kb_baselines_{g}", "charts", 2, g, sup,
                               (f"同类文献常用的对比方法：{'、'.join(_chart_name(b) for b in keys[:4])}",
                                "同类论文最常出现的方法（作为对比或作为被改进的对象）："
                                + "、".join(f"{_chart_name(b)}（{n} 篇）" for b, n in common_b[:8])
                                + "。你的方法至少要与其中的经典方法在同一 ARL₀ 下比较。",
                                "审稿人通常期望看到与本方向公认基准的对比。"),
                               (f"Usual comparison methods in similar papers: {', '.join(_chart_name(b) for b in keys[:4])}",
                                "Methods that recur in similar papers (as baselines or as the method improved upon): "
                                + ", ".join(f"{_chart_name(b)} ({n})" for b, n in common_b[:8])
                                + ". Compare yours with the classical ones at the same ARL₀.",
                                "Reviewers expect comparisons with the accepted benchmarks of the field."),
                               charts=lib, tags=["bench", "kb"], facet="baselines", value=keys, value_support=per_b))
    mv = groups["multivariate"]
    g2 = [c["id"] for c in mv if c["features"]["grid2d"]]
    if len(g2) >= MIN_SUPPORT:
        rules.append(_rule("kb_grid2d", "evaluation", 2, "multivariate", g2,
                           ("偏移网格做成二维：幅度 × 受影响变量数",
                            f"{len(g2)} 篇多元论文同时扫描偏移幅度和受影响的变量数（稀疏度）。在偏移扫描页对每个受影响变量数各扫一条 ARL 曲线，并注明幅度的单位。",
                            "稀疏偏移和全变量偏移下各方法的优劣常常相反，只扫一维会漏掉这一点。"),
                           ("Use a 2-D shift grid: magnitude × number of affected variables",
                            f"{len(g2)} multivariate papers sweep both shift size and the number of affected variables. "
                            "Draw one ARL curve per sparsity level on the shift sweep page and state the unit of δ.",
                            "Rankings often flip between sparse and dense shifts; a 1-D sweep hides this."),
                           tags=["eval", "kb"], facet="grid2d", value=True))
    ds = Counter(d for c in mv for d in c["features"]["datasets"])
    for d, n in ds.most_common():
        if n < MIN_SUPPORT:
            break
        sup = [c["id"] for c in mv if d in c["features"]["datasets"]]
        lab = DATASETS[d][0] if d in DATASETS else d
        rules.append(_rule(f"kb_dataset_{safe_id(d)}", "evaluation", 3, "multivariate", sup,
                           (f"可用的公共实证基准：{lab}",
                            f"{lab} 在 {n} 篇同类论文中用作实证数据。若你的方法适用，可在同一数据集上按文献的划分方式报告结果，便于直接对照。",
                            "公共基准让结果可以和已发表的数字对照；注意文献常常每个故障只有一条测试序列，结果方差未知。"),
                           (f"Public empirical benchmark: {lab}",
                            f"{lab} is used in {n} similar papers. If it fits your method, report results with the same "
                            "split as the literature so numbers are directly comparable.",
                            "Public benchmarks allow direct comparison; note that papers often have a single test run per "
                            "fault, so variance is unknown."),
                           tags=["eval", "kb"], facet="datasets", value=d))
    ind = [c["id"] for c in cl if c["features"]["autocorrelation"] == "no"]
    if len(ind) >= MIN_SUPPORT:
        rules.append(_rule("kb_independence", "preprocess", 1, "autocorr", ind,
                           ("很多新方法假设观测独立：自相关数据上要重新校准",
                            f"知识库里 {len(ind)} 篇论文明确假设观测时间独立。把这些方法用在你的自相关数据上之前，"
                            "在 ARL₀ 校准页用 AR(1) / VAR(1) 过程重新定控制限，或先对时间序列模型的残差监控。",
                            "独立假设下定的控制限在自相关数据上过窄，实际 ARL₀ 会远低于名义值。"),
                           ("Many new methods assume independence: recalibrate on autocorrelated data",
                            f"{len(ind)} papers in the knowledge base assume temporally independent observations. Before "
                            "applying them to your autocorrelated data, recalibrate under an AR(1) / VAR(1) process or "
                            "monitor time-series residuals.",
                            "Limits set under independence are too narrow under autocorrelation, so the actual ARL₀ falls "
                            "well below nominal."),
                           tags=["autocorr", "kb"], facet="autocorrelation", value="no"))
    rs = [c["id"] for c in cl if set(c["features"]["limit_methods"]) & {"bootstrap", "permutation", "monte_carlo", "conformal"}]
    if len(rs) >= MIN_SUPPORT:
        rules.append(_rule("kb_resampling_limits", "limits", 2, "nonnormal", rs,
                           ("非正态时用重抽样 / 模拟定控制限",
                            f"{len(rs)} 篇论文在没有闭式分布时用 bootstrap、置换或蒙特卡洛模拟定控制限。"
                            "数据明显非正态时，在第一阶段数据上用同样的思路（ARL₀ 校准页的模拟校准）定限。",
                            "正态理论的控制限在偏态 / 厚尾下误报偏多；重抽样不依赖分布假设。"),
                           ("Set limits by resampling / simulation under non-normality",
                            f"{len(rs)} papers set limits by bootstrap, permutation or Monte Carlo when no closed form "
                            "exists. Do the same on your Phase I data (simulation calibration on the ARL₀ page).",
                            "Normal-theory limits give extra false alarms under skew or heavy tails; resampling does not "
                            "rely on the distribution."),
                           charts=["kde", "knn"], tags=["nonnormal", "limits", "kb"], facet="limit_methods",
                           value="resampling"))
    loc = [c for c in cl if c["features"]["localisation"]]
    lm = [c["id"] for c in loc if set(c["features"]["metrics"]) & {"HR@k", "FDR"}]
    if len(lm) >= MIN_SUPPORT:
        rules.append(_rule("kb_localisation_metrics", "evaluation", 2, "mv5", lm,
                           ("报警后的定位要定量评价：HR@k / 定位 FDR",
                            f"{len(lm)} 篇定位 / 根因论文用 HR@k 或报告集合的错误发现率（FDR）评价。"
                            "用因果数据集页生成带根因标签的数据，报告 HR@1、HR@3 和定位 FDR。",
                            "真实数据上的根因判断多是定性的；只有带真值的模拟能给出定量指标。"),
                           ("Evaluate localisation quantitatively: HR@k / localisation FDR",
                            f"{len(lm)} localisation / root-cause papers use HR@k or the FDR of the reported set. Generate "
                            "data with root-cause labels on the causal dataset page and report HR@1, HR@3 and FDR.",
                            "Root-cause claims on real data are mostly qualitative; only simulations with ground truth "
                            "give numbers."),
                           tags=["localise", "kb"], facet="metrics", value=["HR@k", "FDR"]))
    est = [c["id"] for c in cl if "estimation_effect" in c["features"]["phase1"]]
    if len(est) >= MIN_SUPPORT:
        rules.append(_rule("kb_estimation_effect", "limits", 2, "phase1_short", est,
                           ("第一阶段偏短：报告条件 ARL₀ 的分布",
                            f"{len(est)} 篇论文指出第一阶段估计会让条件 ARL₀ 偏离目标。重复抽取第一阶段样本、估计参数并校准，"
                            "报告条件 ARL₀ 的中位数和分位数，或用自助法修正控制限。",
                            "小样本估计误差会让每次实际的 ARL₀ 与目标差得很远，只报告平均值会掩盖这一点。"),
                           ("Short Phase I: report the distribution of the conditional ARL₀",
                            f"{len(est)} papers show that Phase I estimation moves the conditional ARL₀ away from target. "
                            "Resample Phase I, re-estimate and recalibrate, and report the median and quantiles of the "
                            "conditional ARL₀, or bootstrap-adjust the limits.",
                            "With small samples the realised ARL₀ can be far from target; an average hides this."),
                           tags=["phase1", "kb"], facet="phase1", value="estimation_effect"))
    reps = [(c["id"], c["features"]["replications"]) for c in cl if c["features"]["replications"]]
    if len(reps) >= MIN_SUPPORT:
        vals = sorted(v for _, v in reps)
        med = vals[len(vals) // 2]
        un = sum(1 for c in cl if c["features"]["replications_unstated"])
        rules.append(_rule("kb_replications", "evaluation", 3, "always", [i for i, _ in reps],
                           (f"模拟重复次数：文献中位数约 {med} 次",
                            f"{len(reps)} 篇写明了重复次数（{vals[0]}–{vals[-1]}，中位数 {med}）"
                            + (f"，另有 {un} 篇没写" if un else "") + "。你的论文写明重复次数，并报告 ARL 的蒙特卡洛标准误。",
                            "重复次数决定 ARL 估计的精度；不写清楚会让读者无法判断差异是否显著。"),
                           (f"Simulation replications: literature median about {med}",
                            f"{len(reps)} papers state replications ({vals[0]}–{vals[-1]}, median {med}). State yours and "
                            "report the Monte Carlo standard error of each ARL.",
                            "Replications set the precision of ARL estimates; without them readers cannot judge "
                            "significance."),
                           tags=["eval", "kb"], facet="replications", value=med))
    mc = Counter(m for c in cl for m in c["features"]["metrics"])
    common_m = [(m, n) for m, n in mc.most_common() if n >= MIN_SUPPORT]
    if common_m:
        sup = [c["id"] for c in cl if set(c["features"]["metrics"]) & {m for m, _ in common_m}]
        per_m = {m: [c["id"] for c in cl if m in c["features"]["metrics"]] for m, _ in common_m}
        rules.append(_rule("kb_metrics", "evaluation", 3, "always", sup,
                           ("文献常用的评价指标",
                            "同类论文报告的指标：" + "、".join(f"{METRICS[m][0]}（{n} 篇）" for m, n in common_m) + "。",
                            "沿用常见指标便于和已发表结果对照。"),
                           ("Evaluation metrics used in the literature",
                            "Metrics reported by similar papers: " + ", ".join(f"{m} ({n})" for m, n in common_m) + ".",
                            "Using the usual metrics eases comparison with published results."),
                           tags=["eval", "kb"], facet="metrics", value=[m for m, _ in common_m], value_support=per_m))
    return rules


def meta_table(cl: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """论文的数据特征 → 推荐的方法族；给 meta_learner 当“文献先验案例”（只含已知的元特征）。"""
    rows = []
    for c in cl:
        f = c["features"]
        if f["data_type"] == "unknown" or not f["library_charts"]:
            continue
        meta: Dict[str, float] = {}
        if f["data_type"] == "univariate":
            meta["log_p"] = 0.0
        elif f["dimension"]:
            meta["log_p"] = round(math.log10(max(1, f["dimension"])), 3)
        if f["autocorrelation"] == "yes":
            meta.update(max_abs_r1=0.6, frac_autocorr=1.0)
        elif f["autocorrelation"] == "no":
            meta.update(max_abs_r1=0.0, frac_autocorr=0.0)
        if f["nonnormal"]:
            meta.update(frac_nonnormal=1.0, max_abs_skew=1.5)
        if not meta:
            continue
        rows.append({"card_id": c["id"], "data_type": f["data_type"], "dimension": f["dimension"],
                     "autocorrelation": f["autocorrelation"], "nonnormal": f["nonnormal"],
                     "families": f["families"], "charts": f["library_charts"], "meta": meta,
                     "features": sorted(meta)})
    return rows


def _fingerprint(cl: List[Dict[str, Any]]) -> str:
    parts = sorted(f"{c['id']}:{c.get('mtime', 0)}:{len(c.get('body', ''))}" for c in cl)
    return _sha(*parts)[:24]


def distill(cards: Any = None, save: bool = True) -> Dict[str, Any]:
    """重新提炼：规则 + 元学习器先验表，存到 $SPC_LAB_HOME/knowledge/distilled.json。"""
    cl = _cards_list(cards)
    pat = patterns(cl)
    out = {"format": "spc-knowledge-distilled", "version": DISTILL_VERSION, "built": time.strftime("%Y-%m-%d %H:%M:%S"),
           "min_support": MIN_SUPPORT, "card_ids": sorted(c["id"] for c in cl), "fingerprint": _fingerprint(cl),
           "rules": derive_rule_specs(cl), "meta_table": meta_table(cl),
           "observations": pat["observations"]}
    if save:
        with _LOCK:
            _atomic_write(distilled_file(), json.dumps(out, ensure_ascii=False, indent=1))
    return out


def load_distilled() -> Optional[Dict[str, Any]]:
    try:
        d = json.loads(securestore.read_text(distilled_file()))
    except (OSError, ValueError):
        return None
    if not isinstance(d, dict) or d.get("format") != "spc-knowledge-distilled" or d.get("version") != DISTILL_VERSION:
        return None
    return d


def distilled_status() -> Dict[str, Any]:
    d = load_distilled()
    if d is None:
        return {"built": None, "stale": True, "n_rules": 0}
    stale = d.get("fingerprint") != _fingerprint(_cards_list(None))
    return {"built": d.get("built"), "stale": stale, "n_rules": len(d.get("rules") or []),
            "n_cards": len(d.get("card_ids") or [])}


def derived_rules(spec: Optional[Dict[str, Any]] = None) -> List[Any]:
    """distilled.json 里的规则 → advice_rules.Rule 对象（多一个 support 属性）。没提炼过返回空列表。"""
    from .. import advice_rules
    d = spec if spec is not None else load_distilled()
    out = []
    for s in (d or {}).get("rules") or []:
        cond = CONDITIONS.get(s.get("condition"))
        if not cond or s.get("support", 0) < MIN_SUPPORT or s.get("category") not in advice_rules.CATEGORIES:
            continue
        text = {"zh": s["zh"], "en": s["en"]}
        r = advice_rules.Rule(s["id"], s["category"], int(s.get("priority", 2)), cond[1],
                              (lambda m, res, _t=text: _t), charts=list(s.get("charts") or []),
                              cites=list(s.get("cites") or []), tags=list(s.get("tags") or []))
        r.support = int(s["support"])
        r.layer = "knowledge"
        out.append(r)
    return out


def evaluate_derived(res: Dict[str, Any], spec: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    """对一份数据体检结果运行提炼出的规则；输出格式与 advice_rules.evaluate 相同（layer = "knowledge"，多 support）。"""
    from .. import advice_rules
    m = res.get("meta") or {}
    titles = advice_rules.chart_titles()
    cards = all_cards()
    order = list(advice_rules.CATEGORIES)
    out = []
    for rule in derived_rules(spec):
        try:
            if not rule.when(m, res):
                continue
            text = rule.text(m, res)
        except (KeyError, TypeError, ValueError, ZeroDivisionError):
            continue
        out.append({"id": rule.id, "category": rule.category,
                    "category_name": {"zh": advice_rules.CATEGORIES[rule.category][0],
                                      "en": advice_rules.CATEGORIES[rule.category][1]},
                    "priority": rule.priority, "layer": "knowledge", "support": rule.support, **text,
                    "charts": [{"key": k, "title": titles.get(k, k)} for k in rule.charts if not titles or k in titles],
                    "cc_charts": [], "pages": [],
                    "cite_ids": list(rule.cites),
                    "cites": [{"id": i, "title": cards[i]["title"], "year": cards[i]["year"]} for i in rule.cites if i in cards],
                    "tags": list(rule.tags)})
    out.sort(key=lambda a: (order.index(a["category"]), a["priority"]))
    return out


def prior_cases() -> List[Dict[str, Any]]:
    """给 meta_learner.set_prior_provider 用：distilled.json 的先验表 → 低权重案例。没提炼过返回空列表。"""
    d = load_distilled()
    out = []
    for row in (d or {}).get("meta_table") or []:
        if not isinstance(row, dict) or not isinstance(row.get("meta"), dict):
            continue
        out.append({"id": f"kb-{row.get('card_id')}", "dataset": f"文献 {row.get('card_id')}", "meta": row["meta"],
                    "features": list(row.get("features") or row["meta"].keys()), "rules": [], "preprocess": [],
                    "charts": list(row.get("charts") or []), "outcome": "", "weight": PRIOR_WEIGHT, "prior": True,
                    "cites": [row.get("card_id")]})
    return out


def enable_meta_prior() -> bool:
    """把文献先验接到本机 kNN 元学习器（meta_learner.set_prior_provider）。"""
    from .. import meta_learner
    if hasattr(meta_learner, "set_prior_provider"):
        meta_learner.set_prior_provider(prior_cases)
        return True
    return False
