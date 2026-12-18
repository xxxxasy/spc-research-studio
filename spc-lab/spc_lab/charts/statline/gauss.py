"""Gaussian log-likelihood-ratio helpers.

In-control model: x ~ N(0, I_p) (data standardised with known Phase-I
parameters).  For an alternative N(mu, S) the log LR against N(0, I) is
    llr(x) = c + a'x - 1/2 x'(S^-1 - I)x,
which is linear in the feature vector  phi(x) = [x, x_i^2, x_i x_j (i<j), 1].
So the llr of H alternatives for R replications is one matrix product
phi (R, d) @ A.T (d, H).
"""
from __future__ import annotations
import numpy as np


def feature_dim(p: int) -> int:
    return p + p + p * (p - 1) // 2 + 1


def triu_idx(p: int):
    return np.triu_indices(p, k=1)


def features(X: np.ndarray) -> np.ndarray:
    """X (R, p) -> phi (R, d)."""
    R, p = X.shape
    iu = triu_idx(p)
    cross = X[:, iu[0]] * X[:, iu[1]]
    return np.concatenate([X, X * X, cross, np.ones((R, 1))], axis=1)


def llr_coef(mu: np.ndarray, S: np.ndarray) -> np.ndarray:
    """Coefficient vector (d,) of log N(x; mu, S) - log N(x; 0, I)."""
    p = len(mu)
    Si = np.linalg.inv(S)
    sign, logdet = np.linalg.slogdet(S)
    if sign <= 0:
        raise ValueError("covariance not positive definite")
    a = Si @ mu
    c = -0.5 * logdet - 0.5 * mu @ Si @ mu
    Q = Si - np.eye(p)
    iu = triu_idx(p)
    diag = -0.5 * np.diag(Q)
    cross = -Q[iu]
    return np.concatenate([a, diag, cross, [c]])


def make_pd(S: np.ndarray, floor: float = 0.2) -> np.ndarray:
    S = 0.5 * (S + S.T)
    w, V = np.linalg.eigh(S)
    return (V * np.maximum(w, floor)) @ V.T
