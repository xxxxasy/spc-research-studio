"""Fault-library utilities: estimate a fault pattern from a confirmation window,
decide recurrence vs new fault, update entries."""
from __future__ import annotations
import numpy as np
from scipy import stats
from .gauss import make_pd


def estimate_entry(Xw, z_mean=2.5, z_corr=3.0, alpha_var=0.005):
    """Sparse estimate (mu, S) from m post-alarm observations Xw (m, p).

    Mean: keep coordinates with |mean| > z_mean/sqrt(m).  Variance: keep the
    sample variance when a chi-square test rejects 1.  Correlation: keep r_ij
    when |r_ij| sqrt(m) > z_corr.  Everything else stays at its in-control value.
    """
    m, p = Xw.shape
    mu = Xw.mean(0)
    mu[np.abs(mu) < z_mean / np.sqrt(m)] = 0.0
    C = np.cov(Xw, rowvar=False)
    lo, hi = stats.chi2.ppf([alpha_var / 2, 1 - alpha_var / 2], m - 1) / (m - 1)
    sd = np.ones(p)
    flag_v = (np.diag(C) < lo) | (np.diag(C) > hi)
    sd[flag_v] = np.sqrt(np.diag(C)[flag_v])
    r = C / np.sqrt(np.outer(np.diag(C), np.diag(C)))
    S = np.eye(p)
    flag_c = (np.abs(r) * np.sqrt(m) > z_corr) & ~np.eye(p, dtype=bool)
    S[flag_c] = r[flag_c]
    S = make_pd(S * np.outer(sd, sd))
    return mu, S


def describe_entry(mu, S, tol=1e-9):
    p = len(mu)
    mv = set(np.nonzero(np.abs(mu) > tol)[0].tolist())
    vv = set(np.nonzero(np.abs(np.diag(S) - 1) > 1e-6)[0].tolist())
    off = S - np.diag(np.diag(S))
    cv = set(np.nonzero(np.abs(off).max(1) > 1e-6)[0].tolist())
    types = [t for t, s in (("mean", mv), ("var", vv), ("corr", cv)) if s]
    return "+".join(types) or "none", sorted(mv | vv | cv)


def window_diagnosis(chart, Xw):
    """Bayes-factor posterior over all hypotheses using a whole window of
    fault data (persistent-fault likelihood, no CUSUM restarts)."""
    chart.reset(len(Xw))
    lg, lu, ll = chart.llr_all(Xw)
    post = chart.posterior(0, logR=lg.sum(0), logRu=np.full(2, -np.inf), logRl=ll.sum(0))
    return chart.decide(post)
