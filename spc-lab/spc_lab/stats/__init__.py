"""统计分析：分布函数、正态性检验、过程能力、假设检验（只依赖 numpy 与标准库）。"""
from ._util import StatsError
from .capability import boxcox, boxcox_lambda, c4, capability, d2, sigma_within, split_subgroups
from .hypothesis import (anova_oneway, fisher_exact, games_howell, levene, welch_anova, mann_whitney, prop_one, prop_two, sign_test, t_one,
                         t_paired, t_two, var_one, var_two, wilcoxon)
from .normality import anderson_darling, describe, normality_report, probability_plot, shapiro_wilk

__all__ = ["StatsError", "boxcox", "boxcox_lambda", "c4", "capability", "d2", "sigma_within", "split_subgroups",
           "anova_oneway", "fisher_exact", "games_howell", "levene", "welch_anova", "mann_whitney", "prop_one", "prop_two", "sign_test", "t_one",
           "t_paired", "t_two", "var_one", "var_two", "wilcoxon", "anderson_darling", "describe",
           "normality_report", "probability_plot", "shapiro_wilk"]
