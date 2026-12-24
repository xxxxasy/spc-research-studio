"""智能解读：根据控制台算出的数字，按固定规则写出中英文两份解读。

不联网、不需要 API 密钥。每份解读包含：
  level     总体判断：good（达标）/ warn（需注意）/ bad（不达标）/ info（中性）
  zh / en   {"headline": 一句话结论, "findings": [主要发现], "checks": [[是否通过, 说明]],
             "cautions": [注意事项], "next": [建议的下一步]}
所有数字都取自计算结果本身，规则里的阈值（例如 Cpk ≥ 1.33）是常用惯例，写在解读里供核对。
"""
from __future__ import annotations

from ._common import (  # noqa: F401
    _B, _f, _p, _pe, ALPHA_DEFAULT, angles, phrase, PHRASES, term_table, TERMS)
from ._basic import (  # noqa: F401
    _cap_grade, arl_estimated, arl_study, capability, hypothesis, normality, path_demo, TEST_EN)
from ._control import (  # noqa: F401
    _ARL_PANEL, _ATTR, _cc_extra, _lbls, _lbls_en, _pareto, _phase1_signals, _RARE, _rule_txt, _run_chart,
    _TEST_MEANING, _TEST_TXT, control_chart)
from ._comparison import (  # noqa: F401
    _compare_labeled, _pct, compare, compare_batch, labeled_winner)
from ._design import (  # noqa: F401
    forecast, optimize)
from ._quality import (  # noqa: F401
    alarm, gauge, glm, multivariate)
from ._health import (  # noqa: F401
    _HEALTH_ALT, _HEALTH_ISSUE, health)


# 结果里带 display / display_en 的解读：英文那份换成英文图名
from ._common import english_names, with_english_names  # noqa: E402,F401
arl_study = with_english_names(arl_study)
arl_estimated = with_english_names(arl_estimated)
path_demo = with_english_names(path_demo)
compare = with_english_names(compare)
compare_batch = with_english_names(compare_batch)
