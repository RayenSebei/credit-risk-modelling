"""Unit tests on small synthetic data (the real bank data is not required)."""
import numpy as np
import pandas as pd
import pytest

from sni_scorecard import (PDScorecard, VarBinner, build_cohorts, calibration_slope, clean_raw,
                           grouped_split, psi, wilson_interval)


# ---------------------------------------------------------------------------------------------
# Target and cohorts
# ---------------------------------------------------------------------------------------------
def test_default_flag_threshold_and_duplicates():
    raw = pd.DataFrame({
        "code_client": [1, 1, 2, 3],
        "date OBSERVATION": pd.to_datetime(["2018-12-31", "2018-12-31", "2018-12-31", "2018-12-31"]),
        "DPD 12M": [90, 90, 91, 0],
    })
    d = clean_raw(raw)
    assert len(d) == 3                                              # exact duplicate removed
    assert d.set_index("code_client").flag_defaut.to_dict() == {1: 0, 2: 1, 3: 0}   # strict > 90


def test_cohort_rules():
    rows = []
    for client, flags in {"A": [0, 1, 1, 0], "B": [0, 0, 0, 0]}.items():
        for k, f in enumerate(flags):
            rows.append({"code_client": client, "obs_year": 2018 + k, "flag_defaut": f})
    c = build_cohorts(pd.DataFrame(rows)).set_index(["code_client", "obs_year"])
    # client A defaults in 2019: its 2018 row is at risk with target 1; later rows are removed
    assert c.loc[("A", 2018), "at_risk"] and c.loc[("A", 2018), "target"] == 1
    assert not c.loc[("A", 2019), "at_risk"]
    assert not c.loc[("A", 2020), "at_risk"] and not c.loc[("A", 2021), "at_risk"]     # also after a cure
    # client B never defaults; the last snapshot has no outcome
    assert c.loc[("B", 2019), "target"] == 0 and c.loc[("B", 2019), "at_risk"]
    assert np.isnan(c.loc[("B", 2021), "target"])


# ---------------------------------------------------------------------------------------------
# Binning and scorecard
# ---------------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def synthetic():
    rng = np.random.default_rng(0)
    n = 6000
    X = pd.DataFrame({"x1": rng.normal(size=n), "x2": rng.normal(size=n), "noise": rng.normal(size=n)})
    logit = -3.5 + 1.1 * X.x1 + 0.8 * X.x2
    y = (rng.random(n) < 1 / (1 + np.exp(-logit))).astype(int)
    return X, y


def test_binner_is_monotone_with_positive_iv(synthetic):
    X, y = synthetic
    b = VarBinner("x1", "num", min_gap=0.1).fit(X.x1, y)
    t = b.table()
    assert b.iv > 0.1
    assert t.bad_rate.is_monotonic_increasing and t.woe.is_monotonic_increasing
    assert (t.n >= b.min_n).all() and (t.bad >= b.min_bad).all()


def test_scorecard_calibration_signs_and_scaling(synthetic):
    X, y = synthetic
    m = PDScorecard(num_vars=["x1", "x2", "noise"], cat_vars=[], iv_max=5.0, max_vars=3).fit(X, y)
    assert {"x1", "x2"} <= set(m.selected_) and "noise" not in m.selected_
    assert (m.coef_ > 0).all()                                      # WoE is risk-oriented
    assert m.predict_pd(X).mean() == pytest.approx(y.mean(), rel=1e-3)     # calibration in the large
    m.scorecard(base_score=600, base_odds=50, pdo=20)
    odds = lambda s: (1 - m.pd_from_score(s)) / m.pd_from_score(s)
    assert odds(600) == pytest.approx(50, rel=1e-6)                 # 600 points = 50:1 odds
    assert odds(620) / odds(600) == pytest.approx(2, rel=1e-6)      # +PDO points doubles the odds
    s = m.score(X)
    assert pd.Series(s).corr(pd.Series(m.predict_pd(X)), method="spearman") < -0.95      # higher score = lower PD


def test_shrinkage_keeps_calibration_in_the_large(synthetic):
    X, y = synthetic
    kw = dict(num_vars=["x1", "x2"], cat_vars=[], iv_max=5.0)
    m = PDScorecard(shrink=0.6, **kw).fit(X, y)
    assert m.predict_pd(X).mean() == pytest.approx(y.mean(), rel=1e-3)


# ---------------------------------------------------------------------------------------------
# Validation helpers
# ---------------------------------------------------------------------------------------------
def test_grouped_split_has_no_client_overlap():
    rng = np.random.default_rng(1)
    df = pd.DataFrame({"code_client": rng.integers(0, 800, 3000)})
    df["target"] = (rng.random(len(df)) < 0.05).astype(int)
    tr, te, _ = grouped_split(df, tries=20)
    assert set(df.code_client.iloc[tr]).isdisjoint(df.code_client.iloc[te])
    assert df.target.iloc[te].sum() >= 7


def test_helpers_wilson_slope_psi():
    lo, hi = wilson_interval(3, 100)
    assert lo < 0.03 < hi and 0 <= lo and hi <= 1
    rng = np.random.default_rng(2)
    p = rng.uniform(0.01, 0.3, 20000)
    y = (rng.random(20000) < p).astype(int)
    assert calibration_slope(y, p)[0] == pytest.approx(1.0, abs=0.1)       # well-calibrated -> slope ~ 1
    x = rng.normal(size=5000)
    assert psi(x, x) == pytest.approx(0, abs=1e-6) and psi(x, x + 2) > 0.25
