"""Our method: structured Bayesian mixture chart with an online fault library
(cold start from an empty library).  Registered as "bayes_struct".

Hypotheses h: generic structured alternatives (variable subset x change type x
direction/size, sparse prior) + two 'unknown fault' terms + fault-library
entries (each stored pattern at 3 magnitudes).  For each h a Shiryaev-Roberts
statistic  R_h,t = (1 + R_h,t-1) * LR_h(x_t)  is kept; the chart statistic is
log sum_h pi_h R_h,t  and an alarm is raised when it exceeds h.
At the alarm the posterior of each hypothesis is  pi_h R_h,T / sum.

Recursion (parameter `recursion`):
  'cusum' (default): W_h,t = max(0, W_h,t-1 + llr_h(x_t)), statistic
      log sum_h pi_h exp(W_h,t).  Restarts at 0 like a CUSUM, so the in-control
      hazard is roughly constant over time (fair CED comparison).
  'sr': Shiryaev-Roberts, log R_h,t = log(1 + R_h,t-1) + llr_h(x_t).
ARL0 property used by the library experiment: if the prior weights sum to 1,
sum_h pi_h R_h,t - t is a martingale under the in-control model, so the SR
mixture has E_inf[T] >= exp(h) (Pollak 1987) no matter how many library
entries there are, provided weights are renormalised (weighting='normalized').
Because exp(W_h,t) <= R_h,t, the CUSUM mixture with the same h stops later, so
the same lower bound holds for it.

Ranking and credible set: labels (type, variable set) sorted by posterior
probability give the top-k candidates; the smallest set of top labels whose
posterior sums to cred_level (default 0.9) is the credible set.

Diagnosis (median probability model, Barbieri & Berger 2004): type = the
change type with the largest marginal posterior; variables = those whose
marginal inclusion probability given that type exceeds 1/2; 'uncertain' when
the type posterior is below p_min, no variable passes, or the posterior of
the exact answer (type, variable set) is below p_label.  Library entries and
the 'unknown' term are treated as types of their own.

'unknown' terms (both predictable, so the martingale argument still holds):
  * adaptive mean: LR uses an EWMA of the past observations as the mean;
  * global dispersion: N(0, c I).
"""
import numpy as np
from ..base import ControlChart, Diagnosis, register
from ..gauss import features
from ..hypotheses import generic_space, library_entry_components


def _lse(a, axis=-1):
    m = a.max(axis=axis, keepdims=True)
    return (m + np.log(np.exp(a - m).sum(axis=axis, keepdims=True))).squeeze(axis)


@register("bayes_struct")
class BayesSR(ControlChart):
    diagnoses = True

    def __init__(self, p, max_size=2, sparsity=0.5, w_unknown=0.05, lib_mass=0.1, lib_cap=0.5,
                 unk_lam=0.2, unk_var=2.0, p_min=0.5, weighting="normalized", naive_w=0.1,
                 recursion="cusum", p_label=0.0, cred_level=0.9, size_prior="per_subset",
                 mean_sizes=(0.5, 1.0, 2.0), library=None):
        super().__init__(p, max_size=max_size, sparsity=sparsity, w_unknown=w_unknown,
                         lib_mass=lib_mass, p_min=p_min, weighting=weighting, recursion=recursion,
                         size_prior=size_prior, mean_sizes=tuple(mean_sizes))
        self.recursion = recursion
        self.p_label = p_label
        self.cred_level = cred_level
        self.A, self.logw_g, labs = generic_space(p, max_size, sparsity=sparsity,
                                                  mean_sizes=tuple(mean_sizes), size_prior=size_prior)
        self.ulabels = sorted(set(labs), key=lambda l: (l[0], sorted(l[1])))
        lid = {l: i for i, l in enumerate(self.ulabels)}
        self.gl = np.array([lid[l] for l in labs])
        self.w_unknown, self.lib_mass, self.lib_cap = w_unknown, lib_mass, lib_cap
        self.unk_lam, self.unk_var, self.p_min = unk_lam, unk_var, p_min
        self.weighting, self.naive_w = weighting, naive_w
        # shared library: list of dicts {id, mu, S, n}
        self.library = list(library) if library else []

    # ------------------------------------------------------------ library
    def set_library(self, entries):
        self.library = list(entries)

    def _lib_arrays(self):
        """Shared library -> (LA (Kc,d), Llogw (Kc,), Lid (Kc,))."""
        if not self.library:
            return np.zeros((0, self.A.shape[1])), np.zeros(0), np.zeros(0, int)
        LA, Lw, Lid = [], [], []
        ntot = sum(e["n"] for e in self.library)
        mass = self._lib_total_mass(len(self.library))
        for e in self.library:
            C = library_entry_components(e["mu"], e["S"])
            LA.append(C)
            if self.weighting == "normalized":
                Lw += [np.log(mass * e["n"] / ntot / len(C))] * len(C)
            else:   # naive: each entry adds weight naive_w on top of the old prior
                Lw += [np.log(self.naive_w / len(C))] * len(C)
            Lid += [e["id"]] * len(C)
        return np.vstack(LA), np.array(Lw), np.array(Lid)

    def _lib_total_mass(self, K):
        return min(self.lib_cap, self.lib_mass * K) if K > 0 else 0.0

    def generic_log_scale(self):
        if self.weighting == "normalized":
            return np.log(1 - self.w_unknown - self._lib_total_mass(len(self.library)))
        return np.log(1 - self.w_unknown)

    def describe(self):
        return (f"|S|<={self.params['max_size']}, sparsity={self.params['sparsity']}, "
                f"prior={self.params['size_prior']}, mean sizes={self.params['mean_sizes']}, "
                f"w_unk={self.w_unknown}, {len(self.A)} generic comps, lib={len(self.library)}")

    # ---------------------------------------------------------- interface
    def reset(self, R):
        self.LA, self.Lw, self.Lid = self._lib_arrays()
        self.logw = self.logw_g + self.generic_log_scale()
        init = -np.inf if self.recursion == "sr" else 0.0
        self.logR = np.full((R, len(self.A)), init)
        self.logRu = np.full((R, 2), init)
        self.logRl = np.full((R, len(self.LA)), init)
        self.m = np.zeros((R, self.p))
        self.logwu = np.log(self.w_unknown / 2) * np.ones(2)

    def llr_all(self, X):
        """llr of every component for observations X (R, p): (gen, unk, lib)."""
        phi = features(X)
        lg = phi @ self.A.T
        ll = phi @ self.LA.T if len(self.LA) else np.zeros((len(X), 0))
        c = self.unk_var
        lu = np.stack([np.einsum("ij,ij->i", self.m, X) - 0.5 * np.einsum("ij,ij->i", self.m, self.m),
                       -0.5 * self.p * np.log(c) - 0.5 * (1 / c - 1) * np.einsum("ij,ij->i", X, X)], 1)
        return lg, lu, ll

    def update(self, X):
        lg, lu, ll = self.llr_all(X)
        if self.recursion == "sr":
            self.logR = np.logaddexp(0.0, self.logR) + lg
            self.logRu = np.logaddexp(0.0, self.logRu) + lu
            if ll.shape[1]:
                self.logRl = np.logaddexp(0.0, self.logRl) + ll
        else:   # CUSUM: log-domain W, starting at 0 (= log 1)
            self.logR = np.maximum(0.0, self.logR + lg)
            self.logRu = np.maximum(0.0, self.logRu + lu)
            if ll.shape[1]:
                self.logRl = np.maximum(0.0, self.logRl + ll)
        self.m = (1 - self.unk_lam) * self.m + self.unk_lam * X
        parts = [self.logw + self.logR, self.logwu + self.logRu]
        if ll.shape[1]:
            parts.append(self.Lw + self.logRl)
        return _lse(np.concatenate(parts, 1), 1)

    def keep(self, mask):
        self.logR, self.logRu, self.logRl, self.m = (self.logR[mask], self.logRu[mask],
                                                     self.logRl[mask], self.m[mask])

    def posterior(self, i, logR=None, logRu=None, logRl=None):
        """Posterior over labels for replication i: dict label -> prob."""
        logR = self.logR[i] if logR is None else logR
        logRu = self.logRu[i] if logRu is None else logRu
        logRl = self.logRl[i] if logRl is None else logRl
        a = np.concatenate([self.logw + logR, self.logwu + logRu, self.Lw + logRl])
        w = np.exp(a - a.max()); w /= w.sum()
        G = len(self.A)
        pg = np.bincount(self.gl, weights=w[:G], minlength=len(self.ulabels))
        post = {self.ulabels[k]: pg[k] for k in np.nonzero(pg > 1e-6)[0]}
        post[("unknown", frozenset())] = w[G:G + 2].sum()
        for lid in np.unique(self.Lid):
            post[("lib", lid)] = w[G + 2:][self.Lid == lid].sum()
        return post

    def decide(self, post):
        srt = sorted(post.items(), key=lambda kv: -kv[1])
        top = srt[:3]
        ranked = tuple(lab for lab, _ in srt)               # for top-1 / top-3 accuracy
        cum = np.cumsum([pr for _, pr in srt])               # smallest credible set
        ncs = int(np.searchsorted(cum, self.cred_level * cum[-1]) + 1)
        credset = tuple(lab for lab, _ in srt[:ncs])
        # marginal posterior of each 'type' (mean/var/corr/unknown/each lib entry)
        tp = {}
        for lab, pr in post.items():
            t = lab if lab[0] == "lib" else (lab[0],)
            tp[t] = tp.get(t, 0.0) + pr
        t, pt = max(tp.items(), key=lambda kv: kv[1])
        ex = {"top": top, "type_post": tp}
        if pt < self.p_min:
            return Diagnosis("uncertain", frozenset(), pt, extra=ex, ranked=ranked, credset=credset)
        if t[0] == "lib":
            return Diagnosis("lib", frozenset(), pt, lib_id=int(t[1]), extra=ex, ranked=ranked, credset=credset)
        if t[0] == "unknown":
            return Diagnosis("unknown", frozenset(), pt, extra=ex, ranked=ranked, credset=credset)
        incl = np.zeros(self.p)
        for lab, pr in post.items():
            if lab[0] == t[0]:
                for j in lab[1]:
                    incl[j] += pr
        incl /= pt
        vars_ = frozenset(int(j) for j in np.nonzero(incl > 0.5)[0])
        ex["inclusion"] = incl
        if not vars_:
            return Diagnosis("uncertain", frozenset(), pt, extra=ex, ranked=ranked, credset=credset)
        pl = post.get((t[0], vars_), 0.0)        # posterior of the exact answer
        if pl < self.p_label:
            return Diagnosis("uncertain", frozenset(), pl, extra=ex, ranked=ranked, credset=credset)
        return Diagnosis(t[0], vars_, pl, extra=ex, ranked=ranked, credset=credset)

    def diagnose(self, idx):
        return [self.decide(self.posterior(i)) for i in idx]
