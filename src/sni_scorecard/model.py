"""PD scorecard: binning -> IV filter -> dependence filter -> logistic regression -> calibration -> score grid."""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy import optimize
from sklearn.linear_model import LogisticRegression
import statsmodels.api as sm

from .binning import VarBinner
from .config import SEED
from .features import CAT_VARS, NUM_VARS, Preprocessor


def _make_resampler(kind, seed):
    from imblearn.over_sampling import SMOTE
    from imblearn.under_sampling import RandomUnderSampler
    from imblearn.pipeline import Pipeline
    if kind == "smote":
        return SMOTE(sampling_strategy=0.5, k_neighbors=5, random_state=seed)
    if kind == "under":
        return RandomUnderSampler(sampling_strategy=0.5, random_state=seed)
    if kind == "both":        # over-sample minority to 10% of majority, then under-sample majority to 50%
        return Pipeline([("o", SMOTE(sampling_strategy=0.1, k_neighbors=5, random_state=seed)),
                         ("u", RandomUnderSampler(sampling_strategy=0.5, random_state=seed))])
    return None


class PDScorecard:
    """Logistic-regression PD scorecard on Weight-of-Evidence variables.

    Convention: WoE = ln(%bad / %good), so a riskier bin has a larger WoE and every retained
    coefficient must be positive. All fitted quantities (imputation values, bin edges, WoE,
    selected variables, coefficients) are learned on the training data passed to `fit` only.

    Parameters
    ----------
    iv_min, iv_max : information-value window for candidate variables.
    corr_max       : |Spearman rho| between two WoE variables above which the lower-IV one is dropped.
    max_vars, p_max: maximum number of predictors (events-per-variable rule) and p-value threshold
                     used in the backward elimination.
    resample       : 'none' | 'smote' | 'under' | 'both' (applied to the training data only; the
                     intercept is prior-corrected afterwards).
    shrink         : factor applied to the coefficients (cross-validated calibration slope).
    min_bad, max_bins, min_gap : binning constraints (minimum defaults per bin, maximum number of
                     bins, minimum WoE gap between neighbouring bins).
    """

    def __init__(self, num_vars=NUM_VARS, cat_vars=CAT_VARS, iv_min=0.02, iv_max=0.8,
                 corr_max=0.60, max_vars=6, p_max=0.10, top_k=15, resample="none",
                 C=1.0, seed=SEED, forced_vars=None, excluded_vars=None,
                 min_bad=2, max_bins=5, min_gap=0.0, shrink=1.0):
        self.num_vars, self.cat_vars = list(num_vars), list(cat_vars)
        self.iv_min, self.iv_max, self.corr_max = iv_min, iv_max, corr_max
        self.max_vars, self.p_max, self.top_k = max_vars, p_max, top_k
        self.resample, self.C, self.seed = resample, C, seed
        self.forced_vars = forced_vars or []
        self.excluded_vars = set(excluded_vars or [])
        self.min_bad, self.max_bins, self.min_gap = min_bad, max_bins, min_gap
        self.shrink = shrink            # calibration-slope shrinkage of the coefficients (1.0 = none)

    # -- WoE matrix ---------------------------------------------------------
    def woe_matrix(self, Xp, cols=None):
        cols = cols or list(self.binners_)
        return pd.DataFrame({v: self.binners_[v].transform(Xp[v]).values for v in cols}, index=Xp.index)

    @staticmethod
    def _logit(W, y):
        """Unpenalised maximum likelihood (selection and p-values). Returns None if it does not converge."""
        Xc = sm.add_constant(W, has_constant="add")
        for kw in ({"maxiter": 200}, {"method": "bfgs", "maxiter": 1000}):
            try:
                res = sm.Logit(y, Xc).fit(disp=0, **kw)
            except (np.linalg.LinAlgError, ValueError):
                continue
            if res.mle_retvals.get("converged", False):
                return res
        return None

    # -- fit ----------------------------------------------------------------
    def fit(self, X: pd.DataFrame, y):
        X = X.reset_index(drop=True)
        y = np.asarray(y).astype(int)
        self.prior_ = float(y.mean())
        self.prep_ = Preprocessor(self.num_vars).fit(X)
        Xp = self.prep_.transform(X)
        min_n = max(25, int(0.01 * len(y)))
        self.binners_ = {}
        for v in self.num_vars:
            if v in self.excluded_vars:
                continue
            self.binners_[v] = VarBinner(v, "num", min_n=min_n, min_bad=self.min_bad, max_bins=self.max_bins, min_gap=self.min_gap).fit(Xp[v], y)
        for v in self.cat_vars:
            if v in self.excluded_vars:
                continue
            self.binners_[v] = VarBinner(v, "cat", min_n=max(min_n, 30), min_bad=self.min_bad, max_bins=self.max_bins, min_gap=self.min_gap).fit(Xp[v], y)
        self.iv_ = (pd.DataFrame({"variable": list(self.binners_), "iv": [b.iv for b in self.binners_.values()],
                                  "n_bins": [len(b.bins_) for b in self.binners_.values()]})
                    .sort_values("iv", ascending=False).reset_index(drop=True))
        W = self.woe_matrix(Xp)
        # --- selection step 1 : information value window
        log = {v: "" for v in self.binners_}
        for v in self.excluded_vars:
            log[v] = "Excluded by design"
        for v in self.binners_:
            iv = self.binners_[v].iv
            if iv < self.iv_min:
                log[v] = f"Rejected : IV {iv:.3f} < {self.iv_min}"
            elif iv > self.iv_max:
                log[v] = f"Rejected : IV {iv:.2f} > {self.iv_max} (too good to be true)"
        cand = [v for v in self.iv_["variable"] if self.iv_min <= self.binners_[v].iv <= self.iv_max]
        for v in cand[self.top_k:]:
            log[v] = f"Rejected : outside top-{self.top_k} by IV"
        cand = list(dict.fromkeys(self.forced_vars + cand[: self.top_k]))
        # --- selection step 2 : dependence between variables (Spearman on WoE)
        corr = W[cand].corr(method="spearman").abs()
        keep = []
        self.dropped_corr_ = []
        for v in cand:
            clash = [k for k in keep if corr.loc[v, k] >= self.corr_max and v not in self.forced_vars]
            if clash:
                self.dropped_corr_.append((v, clash[0], float(corr.loc[v, clash[0]])))
                log[v] = f"Rejected : dependent on '{clash[0]}' (|rho| = {corr.loc[v, clash[0]]:.2f})"
            else:
                keep.append(v)
        # --- selection step 3 : backward elimination (sign + p-value + max variables)
        sel = list(keep)
        while sel:
            res = self._logit(W[sel], y)
            if res is None:
                log[sel[-1]] = "Rejected : model did not converge"; sel.remove(sel[-1]); continue
            coef, pv = res.params.drop("const"), res.pvalues.drop("const")
            wrong = [v for v in sel if coef[v] <= 0 and v not in self.forced_vars]
            if wrong:
                w = min(wrong, key=lambda v: res.tvalues[v])
                log[w] = "Rejected : wrong coefficient sign (multicollinearity)"; sel.remove(w); continue
            worst = pv.drop(self.forced_vars, errors="ignore")
            if len(sel) > self.max_vars or (len(worst) and worst.max() > self.p_max):
                w = worst.idxmax()
                log[w] = (f"Rejected : p-value {pv[w]:.2f} > {self.p_max}" if pv[w] > self.p_max
                          else f"Rejected : exceeds max {self.max_vars} variables (EPV rule)")
                sel.remove(w); continue
            break
        for v in sel:
            log[v] = "SELECTED"
        self.selection_log_ = (self.iv_.assign(decision=self.iv_["variable"].map(log)))
        self.selected_ = sel
        self.reference_fit_ = self._logit(W[sel], y) if sel else None     # un-resampled MLE (p-values)
        # --- final estimator (possibly on resampled training data)
        Xs, ys = W[sel].values, y
        rs = _make_resampler(self.resample, self.seed)
        if rs is not None and len(sel):
            Xs, ys = rs.fit_resample(Xs, ys)
        self.lr_ = LogisticRegression(C=self.C, solver="lbfgs", max_iter=2000).fit(Xs, ys)   # L2 penalty
        if int(self.lr_.n_iter_[0]) >= self.lr_.max_iter:
            raise RuntimeError("Penalised logistic regression did not converge.")
        if rs is not None:                                               # prior (prevalence) correction
            ps = ys.mean()
            self.lr_.intercept_ = self.lr_.intercept_ - np.log((ps / (1 - ps)) / (self.prior_ / (1 - self.prior_)))
        self.resampled_dist_ = (int(len(ys)), int(np.sum(ys)), float(np.mean(ys)))
        # --- calibration in-the-large : mean PD on train = observed default rate
        self._calibrate(W[sel].values)
        return self

    def _calibrate(self, Z):
        """Shrink coefficients (optional) then shift the intercept so that mean PD on the training data = observed default rate."""
        coef = self.lr_.coef_.ravel() * self.shrink
        z = Z @ coef + self.lr_.intercept_[0]
        f = lambda s: np.mean(1 / (1 + np.exp(-(z + s)))) - self.prior_
        self.shift_ = float(optimize.brentq(f, -8, 8))
        self.intercept_ = float(self.lr_.intercept_[0] + self.shift_)
        self.coef_ = pd.Series(coef, index=self.selected_)

    # -- predict ------------------------------------------------------------
    def woe(self, X):
        Xp = self.prep_.transform(X.reset_index(drop=True))
        return self.woe_matrix(Xp, self.selected_)

    def logit(self, X):
        return self.woe(X).values @ self.coef_.values + self.intercept_

    def predict_pd(self, X):
        return 1 / (1 + np.exp(-self.logit(X)))

    # -- scorecard ----------------------------------------------------------
    def scorecard(self, base_score=600, base_odds=50, pdo=20):
        """Points per bin :  Score = A - B*logit(PD),  B = PDO/ln2,  A = base - B*ln(base_odds)."""
        self.B_ = pdo / np.log(2)
        self.A_ = base_score - self.B_ * np.log(base_odds)
        n = len(self.selected_)
        rows = []
        for v in self.selected_:
            t = self.binners_[v].table()
            t["coef"] = self.coef_[v]
            t["points"] = np.round(-self.B_ * (self.coef_[v] * t["woe"] + self.intercept_ / n) + self.A_ / n).astype(int)
            rows.append(t)
        self.card_ = pd.concat(rows, ignore_index=True)
        return self.card_

    def score(self, X):
        W = self.woe(X)
        n = len(self.selected_)
        pts = np.zeros(len(W))
        for v in self.selected_:
            b = self.binners_[v]
            t = self.card_[self.card_["variable"] == v]["points"].values
            Xp = self.prep_.transform(X.reset_index(drop=True))
            i = b.bin_index(Xp[v]).values
            if b.kind == "cat":                 # unseen level -> bin of 'Other' if any, else the mean points
                fallback = t[b.map_["Other"]] if "Other" in b.map_ else np.round(t.mean())
                pts += np.where(i >= 0, t[np.clip(i, 0, None)], fallback)
            else:
                neutral = np.round(-self.B_ * self.intercept_ / n + self.A_ / n)
                pts += np.where(i >= 0, t[np.clip(i, 0, None)], neutral)
        return pts

    def pd_from_score(self, s):
        return 1 / (1 + np.exp((np.asarray(s) - self.A_) / self.B_))
