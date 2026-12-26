"""sni_scorecard - 1-year PD scorecard (internal rating system) for retail bank clients."""
from .binning import VarBinner
from .config import DPD_THRESHOLD, SEED
from .data import build_cohorts, clean_raw, load_raw
from .features import ARREARS_VARS, BINARY_VARS, CAT_VARS, NUM_VARS, Preprocessor, engineer
from .diagnostics import (auc_significance, binomial_pvalue, chi2_homogeneity, confusion_at, decision_label,
                          jeffreys_pvalue, ks_two_sample, numeric_summary, bivariate_numeric, stepwise_selection,
                          youden_threshold)
from .metrics import bootstrap_auc, cramers_v, ks_stat, perf, psi
from .model import PDScorecard
from .validation import (calibration_slope, calibration_table, cv_oof, estimate_shrinkage, grouped_split,
                         oot_validation, wilson_interval)

__version__ = "1.1.0"

from .validation import nested_cv_oof, select_config
