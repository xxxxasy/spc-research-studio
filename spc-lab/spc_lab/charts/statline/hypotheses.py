"""Structured fault-hypothesis space: variable subset x change type x direction/size.

Each component is a Gaussian alternative N(mu, S) with a label
(ftype, frozenset(vars)) and an un-normalised prior weight.
"""
from __future__ import annotations
from itertools import combinations, product
from math import comb
import numpy as np
from .gauss import llr_coef, make_pd


def generic_space(p, max_size=2,
                  mean_sizes=(0.5, 1.0, 2.0),
                  var_ratios=(1.5, 2.5, 4.0),
                  corr_values=(-0.8, -0.4, 0.4, 0.8),
                  sparsity=0.5, type_mass=None, size_prior="per_subset"):
    """Return (A (H,d) llr coefficients, logw (H,), labels list).

    Prior: each change type gets type_mass[type]; within a type a subset S gets
    weight proportional to sparsity**(|S|-1) ("per_subset", original), or to
    sparsity**(|S|-1) / C(p, |S|) ("per_size": the total mass of all subsets of
    size k is proportional to sparsity**(k-1), shared equally within the size;
    a multiplicity-correcting prior in the spirit of Scott & Berger 2010).
    The weight of a subset is split equally over the direction/size grid.
    Weights sum to 1.
    """
    if size_prior not in ("per_subset", "per_size"):
        raise ValueError("size_prior must be 'per_subset' or 'per_size'")
    type_mass = type_mass or {"mean": 1 / 3, "var": 1 / 3, "corr": 1 / 3}
    I = np.eye(p)
    comps = []   # (label, raw_weight_within_type, mu, S, type)

    for k in range(1, max_size + 1):
        for S_ in combinations(range(p), k):
            sw = sparsity ** (k - 1) / (comb(p, k) if size_prior == "per_size" else 1)
            # mean: every sign pattern x size grid
            grid = list(product(product((-1, 1), repeat=k), mean_sizes))
            for signs, d in grid:
                mu = np.zeros(p); mu[list(S_)] = d * np.array(signs)
                comps.append((("mean", frozenset(S_)), sw / len(grid), mu, I, "mean"))
            for r in var_ratios:
                Sg = I.copy(); Sg[list(S_), list(S_)] = r
                comps.append((("var", frozenset(S_)), sw / len(var_ratios), np.zeros(p), Sg, "var"))
    for S_ in combinations(range(p), 2):
        for rho in corr_values:
            Sg = I.copy(); Sg[S_[0], S_[1]] = Sg[S_[1], S_[0]] = rho
            comps.append((("corr", frozenset(S_)), 1 / len(corr_values), np.zeros(p), Sg, "corr"))

    tot = {t: sum(c[1] for c in comps if c[4] == t) for t in type_mass}
    A, logw, labels = [], [], []
    for lab, w, mu, Sg, t in comps:
        A.append(llr_coef(mu, Sg))
        logw.append(np.log(type_mass[t] * w / tot[t]))
        labels.append(lab)
    return np.array(A), np.array(logw), labels


def single_size_space(p, max_size=2, mean_size=1.0, var_ratio=2.5, corr_value=0.6):
    """Finite known list for the multi-hypothesis CUSUM (one size per hypothesis)."""
    A, logw, labels = generic_space(p, max_size, mean_sizes=(mean_size,),
                                    var_ratios=(var_ratio,), corr_values=(-corr_value, corr_value))
    return A, labels


def library_entry_components(mu, S, scales=(0.6, 1.0, 1.5)):
    """A stored fault pattern -> llr coefficients at several magnitudes."""
    p = len(mu)
    out = []
    for c in scales:
        out.append(llr_coef(c * mu, make_pd(np.eye(p) + c * (S - np.eye(p)))))
    return np.array(out)
