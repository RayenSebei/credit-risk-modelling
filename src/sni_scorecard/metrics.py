"""Discrimination, stability and dependence metrics."""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy import stats
from sklearn.metrics import roc_auc_score, brier_score_loss, log_loss

from .config import SEED


def ks_stat(y, p):
    y, p = np.asarray(y), np.asarray(p)
    return float(stats.ks_2samp(p[y == 1], p[y == 0]).statistic)


def perf(y, p) -> dict:
    auc = roc_auc_score(y, p)
    return {"AUC": auc, "Gini": 2 * auc - 1, "KS": ks_stat(y, p),
            "Brier": brier_score_loss(y, p), "LogLoss": log_loss(y, np.clip(p, 1e-9, 1 - 1e-9)),
            "n": int(len(y)), "defaults": int(np.sum(y)), "DR": float(np.mean(y)), "mean_PD": float(np.mean(p))}


def bootstrap_auc(y, p, n_boot=2000, seed=SEED, groups=None):
    """Stratified CLUSTER bootstrap CI of AUC / Gini.

    The sampling unit is the client (`groups`): all observations of a drawn client are kept together.
    Clients with and without a default are resampled separately. Without `groups`, each row is a unit.
    """
    rng = np.random.default_rng(seed)
    y, p = np.asarray(y), np.asarray(p)
    groups = np.arange(len(y)) if groups is None else np.asarray(groups)
    members = pd.Series(np.arange(len(y))).groupby(groups).apply(lambda s: s.to_numpy()).tolist()
    pos = [m for m in members if y[m].any()]
    neg = [m for m in members if not y[m].any()]
    a = []
    for _ in range(n_boot):
        i = np.concatenate([pos[j] for j in rng.integers(0, len(pos), len(pos))] +
                           [neg[j] for j in rng.integers(0, len(neg), len(neg))])
        a.append(roc_auc_score(y[i], p[i]))
    lo, hi = np.percentile(a, [2.5, 97.5])
    return {"AUC_lo": lo, "AUC_hi": hi, "Gini_lo": 2 * lo - 1, "Gini_hi": 2 * hi - 1}


def psi(expected, actual, bins=10, edges=None):
    """Population Stability Index on quantile bins of the reference sample."""
    expected, actual = np.asarray(expected, float), np.asarray(actual, float)
    if edges is None:
        edges = np.unique(np.quantile(expected, np.linspace(0, 1, bins + 1)[1:-1]))
    e = np.bincount(np.searchsorted(edges, expected, side="left"), minlength=len(edges) + 1) / len(expected)
    a = np.bincount(np.searchsorted(edges, actual, side="left"), minlength=len(edges) + 1) / len(actual)
    e, a = np.clip(e, 1e-4, None), np.clip(a, 1e-4, None)
    return float(np.sum((a - e) * np.log(a / e)))


def cramers_v(a, b):
    ct = pd.crosstab(a, b)
    chi2 = stats.chi2_contingency(ct, correction=False)[0]
    n = ct.values.sum()
    r, k = ct.shape
    if min(r, k) < 2:
        return 0.0
    phi2 = max(0.0, chi2 / n - (r - 1) * (k - 1) / (n - 1))             # Bergsma small-sample correction
    rc, kc = r - (r - 1) ** 2 / (n - 1), k - (k - 1) ** 2 / (n - 1)
    return float(np.sqrt(phi2 / (min(rc, kc) - 1)))
