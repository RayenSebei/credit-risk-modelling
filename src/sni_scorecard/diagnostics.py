"""Complementary statistical diagnostics: AUC significance, confusion matrix, Jeffreys test,
stability tests (chi-square, Kolmogorov-Smirnov), alternative stepwise selections and univariate screening."""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy import stats
import statsmodels.api as sm


# ---------------------------------------------------------------------------------------------
# Discrimination
# ---------------------------------------------------------------------------------------------
def auc_significance(y, p) -> dict:
    """One-sided Mann-Whitney test of H0 : AUC = 0.5 against H1 : AUC > 0.5 (defaults score higher than performing clients)."""
    y, p = np.asarray(y), np.asarray(p, float)
    pos, neg = p[y == 1], p[y == 0]
    u = stats.mannwhitneyu(pos, neg, alternative="greater", method="asymptotic")
    auc = float(u.statistic / (len(pos) * len(neg)))
    return {"AUC": auc, "n_defaults": int(len(pos)), "n_performing": int(len(neg)),
            "U": float(u.statistic), "p_value": float(u.pvalue)}


def decision_label(p_value: float) -> str:
    """Reading grid used for the tests of the course (thresholds 1 % and 10 %)."""
    if p_value < 0.01:
        return "significatif (p < 0,01)"
    if p_value < 0.10:
        return "faiblement significatif (0,01 ≤ p < 0,10)"
    return "non significatif (p ≥ 0,10)"


# ---------------------------------------------------------------------------------------------
# Confusion matrix
# ---------------------------------------------------------------------------------------------
def youden_threshold(y, p) -> float:
    """PD threshold maximising sensitivity + specificity - 1 (Youden J)."""
    y, p = np.asarray(y), np.asarray(p, float)
    best, thr = -1.0, None
    for t in np.unique(p):
        flag = p >= t
        j = flag[y == 1].mean() - flag[y == 0].mean()
        if j > best:
            best, thr = j, float(t)
    return thr


def confusion_at(y, p, threshold: float) -> dict:
    """Confusion matrix when every client with PD >= threshold is flagged as 'risky'."""
    y, p = np.asarray(y), np.asarray(p, float)
    flag = p >= threshold
    tp, fp = int(np.sum(flag & (y == 1))), int(np.sum(flag & (y == 0)))
    fn, tn = int(np.sum(~flag & (y == 1))), int(np.sum(~flag & (y == 0)))
    return {"seuil PD": float(threshold), "VP": tp, "FP": fp, "FN": fn, "VN": tn,
            "sensibilité": tp / max(tp + fn, 1), "spécificité": tn / max(tn + fp, 1),
            "précision": tp / max(tp + fp, 1), "% clients signalés": (tp + fp) / len(y)}


# ---------------------------------------------------------------------------------------------
# Calibration by grade
# ---------------------------------------------------------------------------------------------
def jeffreys_pvalue(defaults, n, pd_forecast):
    """Jeffreys test (one-sided). Posterior of the true default rate : Beta(D + 1/2, N - D + 1/2).
    p-value = posterior probability that the true rate is below the forecast PD; a small value means
    that the PD is under-estimated."""
    d, n, q = (np.asarray(v, float) for v in (defaults, n, pd_forecast))
    return stats.beta.cdf(q, d + 0.5, n - d + 0.5)


def binomial_pvalue(defaults, n, pd_forecast):
    return np.array([stats.binomtest(int(k), int(m), float(q), alternative="greater").pvalue if m > 0 else np.nan
                     for k, m, q in zip(defaults, n, pd_forecast)])


# ---------------------------------------------------------------------------------------------
# Population stability tests
# ---------------------------------------------------------------------------------------------
def chi2_homogeneity(a, b, edges) -> dict:
    """Chi-square test of homogeneity of two score distributions on common bins."""
    ia, ib = np.searchsorted(edges, np.asarray(a, float), side="left"), np.searchsorted(edges, np.asarray(b, float), side="left")
    k = len(edges) + 1
    ct = np.vstack([np.bincount(ia, minlength=k), np.bincount(ib, minlength=k)])
    ct = ct[:, ct.sum(axis=0) > 0]
    chi2, p, dof, _ = stats.chi2_contingency(ct)
    return {"chi2": float(chi2), "ddl": int(dof), "p_chi2": float(p)}


def ks_two_sample(a, b) -> dict:
    r = stats.ks_2samp(np.asarray(a, float), np.asarray(b, float))
    return {"KS": float(r.statistic), "p_KS": float(r.pvalue)}


# ---------------------------------------------------------------------------------------------
# Stepwise selection on WoE variables (alternatives to the backward elimination)
# ---------------------------------------------------------------------------------------------
def _fit(W, y, cols):
    try:
        return sm.Logit(y, sm.add_constant(W[cols], has_constant="add")).fit(disp=0, maxiter=200)
    except Exception:
        return None


def stepwise_selection(W: pd.DataFrame, y, candidates, mode="forward", p_enter=0.10, p_remove=0.10, max_vars=5):
    """Forward (mode='forward') or bidirectional (mode='stepwise') selection with positive-sign constraint.

    A variable enters if the likelihood-ratio gain is the largest and its Wald p-value is below p_enter
    with a positive coefficient (WoE is oriented towards risk)."""
    y = np.asarray(y).astype(int)
    sel = []
    while len(sel) < max_vars:
        best = None
        for v in [c for c in candidates if c not in sel]:
            r = _fit(W, y, sel + [v])
            if r is None or r.params[v] <= 0 or r.pvalues[v] > p_enter:
                continue
            if best is None or r.llf > best[1]:
                best = (v, r.llf)
        if best is None:
            break
        sel.append(best[0])
        if mode == "stepwise":
            while len(sel) > 1:
                r = _fit(W, y, sel)
                worst = r.pvalues.drop("const").idxmax()
                if r.pvalues[worst] > p_remove:
                    sel.remove(worst)
                else:
                    break
    r = _fit(W, y, sel) if sel else None
    return sel, (float(r.aic) if r is not None else np.nan)


# ---------------------------------------------------------------------------------------------
# Univariate / bivariate screening
# ---------------------------------------------------------------------------------------------
def numeric_summary(df: pd.DataFrame, cols) -> pd.DataFrame:
    rows = []
    for c in cols:
        s = df[c].astype(float)
        rows.append({"variable": c, "% manquant": 100 * s.isna().mean(), "moyenne": s.mean(), "médiane": s.median(),
                     "écart-type": s.std(), "P1": s.quantile(0.01), "P99": s.quantile(0.99), "min": s.min(), "max": s.max()})
    return pd.DataFrame(rows).set_index("variable")


def bivariate_numeric(df: pd.DataFrame, y, cols) -> pd.DataFrame:
    """Spearman correlation with the default flag and Mann-Whitney test (defaults vs performing)."""
    y = np.asarray(y)
    rows = []
    for c in cols:
        s = df[c].astype(float)
        ok = s.notna().values
        if s[ok].nunique() < 2 or y[ok].sum() < 2:
            continue
        rho, p_rho = stats.spearmanr(s[ok], y[ok])
        rows.append({"variable": c, "rho de Spearman": rho, "p-value": p_rho})
    return pd.DataFrame(rows).set_index("variable")
