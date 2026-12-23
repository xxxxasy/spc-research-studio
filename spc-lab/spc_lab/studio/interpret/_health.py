"""数据体检与实证建议的解读。"""
from __future__ import annotations

from typing import Any, Dict, Optional

from ._common import _B, angles


# ---------------------------------------------------------------- 数据体检与实证建议
_HEALTH_ALT = {"autocorr": "autocorr_false_alarm", "normality": "nonnormal_false_alarm", "outliers": "outlier_phase1",
               "collinearity": "collinear_pca", "discrete": "count_attribute", "change": "change_point",
               "stationarity": "stationary", "phase1": "phase1_estimation"}
_HEALTH_ISSUE = {"autocorr": ("自相关", "autocorrelation"), "normality": ("非正态", "non-normality"),
                 "outliers": ("离群点", "outliers"), "collinearity": ("共线", "collinearity"),
                 "discrete": ("计数 / 离散数据", "count / discrete data"), "change": ("阶段性变化", "a regime change"),
                 "stationarity": ("趋势或不平稳", "trend / non-stationarity"), "missing": ("缺失值", "missing values"),
                 "constant": ("常数列", "constant columns"), "size": ("样本量不足", "a small sample"),
                 "phase1": ("第一阶段偏短", "a short Phase I"), "time": ("时间顺序 / 子组", "time order / subgroups")}


def health(r: Dict[str, Any], advice: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """数据体检的解读：结论（能否直接套用常规控制图）→ 依据（每项检查）→ 另一种说法 → 下一步（来自建议规则）。"""
    b = _B()
    checks = r.get("checks") or []
    bad = [c for c in checks if c["status"] == "bad"]
    warn = [c for c in checks if c["status"] == "warn"]
    level = "bad" if bad else ("warn" if warn else "good")
    issues = [c["key"] for c in bad + warn if c["key"] in _HEALTH_ISSUE]
    if not issues:
        concl = ("数据基本满足常规控制图的假设（观测独立、近似正态、平稳、无明显异常），可以直接进入第一阶段分析。",
                 "The data broadly meet the assumptions of standard control charts (independent, roughly normal, stationary, "
                 "no notable anomalies); you can go straight to Phase I analysis.")
    else:
        zh = "、".join(_HEALTH_ISSUE[k][0] for k in issues[:4])
        en = ", ".join(_HEALTH_ISSUE[k][1] for k in issues[:4])
        if bad:
            concl = (f"发现 {zh}，不宜直接套用独立、正态假设下的常规控制图，先按下面的建议处理。",
                     f"Found {en}; standard charts that assume independent normal data should not be applied as is. "
                     "Follow the recommendations below first.")
        else:
            concl = (f"数据大体可用，但要注意 {zh}。", f"The data are broadly usable, but watch out for {en}.")
    basis = [(True if c["status"] == "ok" else (False if c["status"] == "bad" else None),
              f"{c['name']['zh']}：{c['value']['zh']}", f"{c['name']['en']}: {c['value']['en']}") for c in checks]
    alt_keys = [_HEALTH_ALT[k] for k in issues if k in _HEALTH_ALT]
    recs = (advice or {}).get("rules") or []
    top = [a for a in recs if a.get("priority") == 1][:5] or recs[:3]
    angles(b, concl, basis, alt_keys + ["fair_compare"], [(a["zh"]["title"], a["en"]["title"]) for a in top], level)
    p1 = r.get("phase1") or {}
    n, p = r.get("n_rows"), r.get("dim")
    b.add("findings", f"{n} 行、{p} 个数值列；建议第一阶段为第 1–{p1.get('end')} 行（{p1.get('length')} 个可用观测），其余作为第二阶段。",
          f"{n} rows, {p} numeric columns; suggested Phase I = rows 1–{p1.get('end')} ({p1.get('length')} usable "
          "observations), the rest as Phase II.")
    b.say("findings", "phase1")
    meta = r.get("meta") or {}
    if meta.get("frac_autocorr") and meta.get("frac_changepoint"):
        b.add("cautions", "自相关与阶段性变化会互相“伪装”：均值突变会让 ACF 拖尾，强自相关也会造成假变化点；请结合工艺记录判断。",
              "Autocorrelation and regime changes mimic each other: a mean step makes the ACF decay slowly and strong "
              "autocorrelation creates spurious change points; use process records to decide.")
    if (n or 0) > 2000:
        b.add("cautions", f"样本有 {n} 行，检验对很小的偏离也会显著；状态主要按偏度、峰度、自相关的大小判断。",
              f"With {n} rows tests flag tiny departures; statuses rely mainly on the size of skewness, kurtosis and "
              "autocorrelation.")
    if meta.get("missing_rate"):
        b.add("cautions", "时间序列统计量（ACF、趋势、变化点）在去掉缺失值后计算，缺口两侧被当作相邻时刻。",
              "Time-series statistics (ACF, trend, change points) are computed after dropping missing values, so the "
              "two sides of a gap are treated as adjacent.")
    b.add("cautions", "体检给出的是提示而不是定论：阈值是常用惯例（如 Ljung–Box p < 0.01、条件数 > 30），请结合工艺知识核对。",
          "The check gives hints, not verdicts: thresholds are common conventions (e.g. Ljung–Box p < 0.01, condition "
          "number > 30); confirm with process knowledge.")
    if advice and advice.get("layer_used") == "rules+knn" and advice.get("knn"):
        b.add("findings", f"kNN 元学习器根据 {advice.get('n_cases')} 条历史案例另外推荐了 {len(advice['knn'])} 项（见建议列表中标“案例”的条目）。",
              f"The kNN meta-learner, using {advice.get('n_cases')} saved cases, adds {len(advice['knn'])} more suggestions "
              "(marked 'cases' in the list).")
    return b.out()
