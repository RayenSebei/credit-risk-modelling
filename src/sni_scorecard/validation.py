"""Validation helpers: grouped split, repeated grouped cross-validation, out-of-time validation, calibration."""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy import stats
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import GroupShuffleSplit, StratifiedGroupKFold
import statsmodels.api as sm

from .config import SEED
from .metrics import bootstrap_auc, ks_stat, perf


# ---------------------------------------------------------------------------------------------
# Splitting
# ---------------------------------------------------------------------------------------------
def grouped_split(df, y_col="target", group_col="code_client", test_size=0.30, seed=SEED, tries=500):
    """70/30 split by client: a client never appears in both sets.

    Among `tries` candidate seeds, the one whose default rate and size are closest between train and
    test is kept (balance criterion only, never model performance). Requires >= 7 defaults in test.
    """
    best = None
    for s in range(seed, seed + tries):
        tr, te = next(GroupShuffleSplit(n_splits=1, test_size=test_size, random_state=s).split(df, groups=df[group_col]))
        gap = abs(df.iloc[tr][y_col].mean() - df.iloc[te][y_col].mean()) + abs(len(te) / len(df) - test_size)
        if df.iloc[te][y_col].sum() >= 7 and (best is None or gap < best[0]):
            best = (gap, tr, te, s)
    return best[1], best[2], best[3]


# ---------------------------------------------------------------------------------------------
# Calibration
# ---------------------------------------------------------------------------------------------
def wilson_interval(k, n, z=1.96):
    """Wilson score interval for a binomial proportion (robust when k is very small)."""
    k, n = np.asarray(k, float), np.asarray(n, float)
    with np.errstate(invalid="ignore", divide="ignore"):
        p = k / n
        den = 1 + z**2 / n
        centre = (p + z**2 / (2 * n)) / den
        half = z * np.sqrt(p * (1 - p) / n + z**2 / (4 * n**2)) / den
    return np.clip(centre - half, 0, 1), np.clip(centre + half, 0, 1)


def calibration_slope(y, p):
    """Slope and intercept of logit(y) ~ logit(p). Ideal values: slope 1, intercept 0.

    Returns (slope, intercept, (ci_low, ci_high)) for the slope.
    """
    p = np.clip(np.asarray(p, float), 1e-6, 1 - 1e-6)
    fit = sm.Logit(np.asarray(y), sm.add_constant(np.log(p / (1 - p)))).fit(disp=0)
    ci = fit.conf_int()[1]
    return float(fit.params[1]), float(fit.params[0]), (float(ci[0]), float(ci[1]))


def calibration_table(y, p, q=5):
    """Observed vs predicted default rate by PD quantile, with the Hosmer-Lemeshow statistic."""
    df = pd.DataFrame({"y": np.asarray(y), "p": np.asarray(p)})
    df["bin"] = pd.qcut(df.p.rank(method="first"), q, labels=False)
    t = df.groupby("bin").agg(n=("y", "size"), defaults=("y", "sum"), observed=("y", "mean"), predicted=("p", "mean"))
    hl = float((((t.defaults - t.n * t.predicted) ** 2) / (t.n * t.predicted * (1 - t.predicted))).sum())
    return t, hl, float(1 - stats.chi2.cdf(hl, q - 2))


# ---------------------------------------------------------------------------------------------
# Cross-validation
# ---------------------------------------------------------------------------------------------
def cv_oof(X, y, groups, make_model, n_splits=5, repeats=5, seed=SEED):
    """Repeated stratified GROUP k-fold.

    Binning, selection and the model are re-fitted inside every fold. Returns
    (per-repeat AUC / Gini / KS / calibration slope, out-of-fold PDs of the last repeat).
    """
    X = X.reset_index(drop=True)
    y, groups = np.asarray(y), np.asarray(groups)
    rows, last = [], None
    for r in range(repeats):
        oof = np.zeros(len(y))
        for tr, te in StratifiedGroupKFold(n_splits=n_splits, shuffle=True, random_state=seed + r).split(X, y, groups):
            oof[te] = make_model().fit(X.iloc[tr], y[tr]).predict_pd(X.iloc[te])
        auc = roc_auc_score(y, oof)
        rows.append({"repeat": r, "AUC": auc, "Gini": 2 * auc - 1, "KS": ks_stat(y, oof),
                     "slope": calibration_slope(y, oof)[0]})
        last = oof
    return pd.DataFrame(rows), last


def estimate_shrinkage(make_model, X, y, groups, repeats=6, lo=0.4, hi=1.0, seed=SEED):
    """Cross-validated calibration slope, clipped to [lo, hi], used to shrink the coefficients.

    `make_model(shrink)` must return an un-fitted PDScorecard.
    """
    res, _ = cv_oof(X, y, groups, lambda: make_model(1.0), repeats=repeats, seed=seed)
    slope = float(res["slope"].mean())
    return slope, float(np.clip(slope, lo, hi))


def nested_cv_oof(X, y, groups, make_model, n_splits=5, repeats=10, inner_repeats=2, seed=SEED):
    """Repeated grouped CV in which the shrinkage factor is re-estimated inside every outer training fold.

    `make_model(shrink)` returns an un-fitted PDScorecard. The validation fold is never used to choose
    anything. Returns (per-repeat metrics, raw PDs, shrunk PDs); the PD arrays have one row per repeat.
    """
    X = X.reset_index(drop=True)
    y, groups = np.asarray(y), np.asarray(groups)
    raw, shr = np.zeros((repeats, len(y))), np.zeros((repeats, len(y)))
    rows = []
    for r in range(repeats):
        factors = []
        for tr, te in StratifiedGroupKFold(n_splits=n_splits, shuffle=True, random_state=seed + r).split(X, y, groups):
            Xtr = X.iloc[tr].reset_index(drop=True)
            _, k = estimate_shrinkage(make_model, Xtr, y[tr], groups[tr], repeats=inner_repeats, seed=seed + 100)
            factors.append(k)
            raw[r, te] = make_model(1.0).fit(Xtr, y[tr]).predict_pd(X.iloc[te])
            shr[r, te] = make_model(k).fit(Xtr, y[tr]).predict_pd(X.iloc[te])
        row = {"repeat": r, "shrink_mean": float(np.mean(factors))}
        for name, p in (("raw", raw[r]), ("shrunk", shr[r])):
            auc = roc_auc_score(y, p)
            row.update({f"AUC_{name}": auc, f"KS_{name}": ks_stat(y, p), f"slope_{name}": calibration_slope(y, p)[0],
                        f"HL_p_{name}": calibration_table(y, p)[2]})
        rows.append(row)
    return pd.DataFrame(rows), raw, shr


def select_config(X, y, groups, make_model, grid_gap=(0.0, 0.15, 0.30), grid_vars=(3, 4, 5), repeats=6, seed=SEED):
    """Choose (min_gap, max_vars) by grouped CV on the data passed in only.

    `make_model(min_gap, max_vars, shrink)` returns an un-fitted PDScorecard.
    """
    rows = []
    for g in grid_gap:
        for k in grid_vars:
            res, _ = cv_oof(X, y, groups, lambda: make_model(g, k, 1.0), repeats=repeats, seed=seed)
            rows.append({"min_gap": g, "max_vars": k, "AUC": res["AUC"].mean()})
    tab = pd.DataFrame(rows)
    best = tab.sort_values(["AUC", "max_vars"], ascending=[False, True]).iloc[0]
    return float(best.min_gap), int(best.max_vars), tab


# ---------------------------------------------------------------------------------------------
# Out-of-time validation
# ---------------------------------------------------------------------------------------------
def oot_validation(X, y, groups, years, make_model, train_years, test_year, n_boot=2000, seed=SEED):
    """Train on earlier annual cohorts and test on a later one (no look-ahead).

    The shrinkage factor is estimated by cross-validation on the training cohorts only.
    """
    years = np.asarray(years)
    X = X.reset_index(drop=True)
    y, groups = np.asarray(y), np.asarray(groups)
    tr, te = np.isin(years, train_years), years == test_year
    Xtr, Xte = X[tr].reset_index(drop=True), X[te].reset_index(drop=True)
    slope, shrink = estimate_shrinkage(make_model, Xtr, y[tr], groups[tr], seed=seed)
    model = make_model(shrink).fit(Xtr, y[tr])
    p = model.predict_pd(Xte)
    seen = np.isin(groups[te], groups[tr])
    out = {"train_years": list(train_years), "test_year": test_year, "n_train": int(tr.sum()), "defaults_train": int(y[tr].sum()),
           "n_test": int(te.sum()), "defaults_test": int(y[te].sum()), "cv_slope_train": slope, "shrink": shrink,
           "selected": model.selected_, "mean_pd_test": float(p.mean()), "observed_dr_test": float(y[te].mean()),
           **{k: v for k, v in perf(y[te], p).items() if k in ("AUC", "Gini", "KS", "Brier")}, **bootstrap_auc(y[te], p, n_boot, seed, groups=groups[te])}
    if y[te][~seen].sum() > 0:                       # clients never seen in the training cohorts
        out.update({"n_test_unseen": int((~seen).sum()), "defaults_test_unseen": int(y[te][~seen].sum()),
                    "AUC_unseen": float(roc_auc_score(y[te][~seen], p[~seen]))})
    return out, model, p
