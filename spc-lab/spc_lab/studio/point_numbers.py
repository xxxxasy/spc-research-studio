"""交给 AI 的点号一律从 1 数，并且和页面上写的点号一样。

各分析接口的结果里，有些字段是点的下标（从 0 数），给网页画图、导出和接口之间用；页面上写给人看的点号（label）从 1 数。
同一个点在一份结果里有两种写法，AI 取错了就会差一个点（数据有缺失值、或时间序列模型从第 p + 1 个点起才有残差时差得更多）。
所以结果离开控制台、交给 AI 之前，在这里统一：
- 点自己带着 label 的，只留 label，去掉下标 i；同一张图里别的下标（violations、first_flag）也换成这个点的 label；
- label 不等于“第几个”时（有缺失值，或用户指定了标签列），另写 position_in_chart（图上第几个点，剔除点的参数 exclude
  按它填）或 row（数据第几行）；
- 没有 label 的下标加 1；报警点太多、列表已被省略而查不到 label 时，去掉这个下标，不猜。

经过这里的有：对话里在后台算的（assistant.run_tool）、在页面上做的（assistant.page_result_text）、本机程序 Claude Code /
Codex（page_drive.agent_call，也走前面两个函数）、“AI 解读”按钮（assistant.explain）。接口本身的返回不变，网页、报告和导出不受影响。

每个功能单独列出下标字段：同名字段在别的功能里可能本来就从 1 数（例如 ml_monitor 的 first_alarm），不能一概而论。
"""
from __future__ import annotations

from typing import Any, Dict, FrozenSet, Optional, Tuple

_CC = frozenset({"i", "i2", "first_flag", "violations", "excluded", "gaps", "excluded_new_idx",
                 "start", "end"})       # start、end：分阶段图每一段的起止点（上升 / 下降段里的 start 是标签文字，不动）
# 功能 → (下标字段, 点的 label 不等于“第几个”时另写的字段名；None = 不写)
FIELDS: Dict[str, Tuple[FrozenSet[str], Optional[str]]] = {
    "control_chart": (_CC, "position_in_chart"),
    "run_case_analysis": (_CC, "position_in_chart"),
    "forecast": (_CC, None),
    "multivariate_chart": (frozenset({"i", "flags", "flags_t2", "flags_spe", "first_new_flag", "removed"}), "row"),
    "explain_alarm": (frozenset({"alarm", "first_alarm", "window_start", "change_row", "ci_rows", "rows"}), None),
    "capability_sixpack": (frozenset({"flags", "rule_flags"}), None),
}
# 报警点已经写了 t（数据第几行，从 1 数），下标是多余的
DROP: Dict[str, FrozenSet[str]] = {"interpret_decompose": frozenset({"index"}), "interpret_model": frozenset({"index"})}
# 在工具函数里、长列表被省略之前就换好了的（assistant._t_forecast），run_tool 不再换第二次
DONE_IN_TOOL = frozenset({"forecast"})
# “AI 解读”按钮送来的结果种类 → 同一个功能
EXPLAIN_TOOL = {"control_chart": "control_chart", "forecast": "forecast", "multivariate": "multivariate_chart",
                "alarm": "explain_alarm", "capability": "capability_sixpack"}
# 输入回显和实际设置里的点号是按“从 1 数”填的；规则解读是写好的文字
KEEP = frozenset({"input", "used_settings", "interpretation", "defaults_filled", "defaults_used", "page_request"})


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _number(label: Any) -> Any:
    """label 是整数样子的文字（"150"）时写成数字，其余（日期、批号）原样。"""
    s = str(label)
    return int(s) if s.isascii() and s.isdigit() else label


def _shift(v: Any, names: Dict[int, Any]) -> Any:
    if _is_int(v):
        return names.get(v, v + 1)
    if isinstance(v, list):
        return [_shift(x, names) for x in v]
    if isinstance(v, dict):                 # violations、rule_flags：{规则编号: [点的下标]}
        return {k: (_shift(x, names) if isinstance(x, list) else x) for k, x in v.items()}   # 精简结果里是个数，不动
    return v


def _labels_of(panel: Dict[str, Any]) -> Dict[int, Any]:
    """一张图里报警点的 下标 → label（只看带判异结果的面板）。"""
    out: Dict[int, Any] = {}
    if "violations" in panel:
        for key in ("flagged", "flagged_first_30"):
            for f in panel.get(key) if isinstance(panel.get(key), list) else []:
                if isinstance(f, dict) and _is_int(f.get("i")) and f.get("label") is not None:
                    out[f["i"]] = _number(f["label"])
    return out


def for_ai(tool: str, v: Any) -> Any:
    """返回一份新的结果，点号按上面的规则写。每份结果只能过一次。"""
    fields, other = FIELDS.get(tool, (frozenset(), None))
    drop = DROP.get(tool, frozenset())
    if not fields and not drop:
        return v

    def walk(x: Any) -> Any:
        if isinstance(x, list):
            return [walk(y) for y in x]
        if not isinstance(x, dict):
            return x
        names = _labels_of(x)
        out: Dict[str, Any] = {}
        for k, y in x.items():
            if k in KEEP:
                out[k] = y
            elif k in drop:
                continue
            elif k == "i" and k in fields and _is_int(y) and x.get("label") is not None:
                if other and str(x["label"]) != str(y + 1):
                    out[other] = y + 1
            elif k in ("first_flag", "violations") and k in fields and isinstance(x.get("flagged"), str) \
                    and not (isinstance(y, dict) and all(_is_int(q) for q in y.values())):
                continue                      # flagged 已被省略成一句话
            elif k in fields:
                out[k] = _shift(y, names)
            else:
                out[k] = walk(y)
        return out
    return walk(v)
