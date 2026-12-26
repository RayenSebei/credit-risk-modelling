"""Feature engineering (row level) and train-fitted imputation / winsorisation."""
from __future__ import annotations

import numpy as np
import pandas as pd


NUM_VARS = [
    "age_years", "age_relation", "nb_pret", "crd", "engagement", "pnu", "pnu_share",
    "garantie_max", "garantie_cover", "crd_gar", "crd_eng", "maturite", "maturite_depassee",
    "flag_lombard", "dpd_12m", "revenus", "solde_moyen", "solde_arrete",
    "crd_sur_revenu_annuel", "engagement_sur_revenu_annuel", "solde_moyen_sur_revenu",
    "decouvert", "revenus_manquant", "solde_moyen_manquant", "profil_manquant",
    "interdiction_cheque", "tribunal_renseigne", "profession_renseignee",
    "dpd_prev", "late_before", "d_crd_pct", "d_engagement_pct", "has_history",
]
ARREARS_VARS = ["dpd_12m", "dpd_prev", "late_before"]     # payment-history variables (built from the DPD field)
CAT_VARS = [
    "segment", "segmentation_commerciale", "type_revenu", "categorie_sociale",
    "localite", "pays", "nationalite", "etat_civil",
]
BINARY_VARS = ["has_history", "late_before", "maturite_depassee", "decouvert", "revenus_manquant", "solde_moyen_manquant",
               "profil_manquant", "interdiction_cheque", "tribunal_renseigne", "profession_renseignee"]


def engineer(d: pd.DataFrame) -> pd.DataFrame:
    f = pd.DataFrame(index=d.index)
    age = (d["date OBSERVATION"] - d["Date_naissance"]).dt.days / 365.25
    f["age_years"] = age.where((age >= 18) & (age <= 100))          # birth dates in 2020 = errors -> NaN
    f["age_relation"] = d["Age_relation"]                           # relationship tenure (months)
    f["nb_pret"] = d["nb_pret"].clip(upper=5)
    f["crd"] = d["CRD"]
    f["engagement"] = d["Engagement"]
    f["pnu"] = d["PNU"]
    f["pnu_share"] = d["PNU"] / d["Engagement"].where(d["Engagement"] > 0)
    f["garantie_max"] = d["Garantie_max"]
    f["garantie_cover"] = d["Garantie_max"] / d["CRD"].where(d["CRD"] > 0)
    f["crd_gar"] = d["CRD/gar"]
    f["crd_eng"] = d["CRD/eng"]
    f["maturite"] = d["Maturite"]
    f["maturite_depassee"] = (d["Maturite"] <= 0).astype(int)
    f["flag_lombard"] = d["flag_lombard_decouvert"].clip(upper=2)
    f["dpd_12m"] = d["DPD 12M"]
    f["revenus"] = d["Revenus_mensuels"]
    f["solde_moyen"] = d["Solde_moyen"]
    f["solde_arrete"] = d["Solde_arrete"]
    inc = d["Revenus_mensuels"].where(d["Revenus_mensuels"] > 0)
    f["crd_sur_revenu_annuel"] = d["CRD"] / (12 * inc)
    f["engagement_sur_revenu_annuel"] = d["Engagement"] / (12 * inc)
    f["solde_moyen_sur_revenu"] = d["Solde_moyen"] / inc
    f["decouvert"] = (d["Solde_arrete"] < 0).astype(float).where(d["Solde_arrete"].notna())
    f["revenus_manquant"] = d["Revenus_mensuels"].isna().astype(int)
    f["solde_moyen_manquant"] = d["Solde_moyen"].isna().astype(int)
    f["profil_manquant"] = (d["Date_naissance"].isna() & d["Etat civil"].isna()).astype(int)
    f["interdiction_cheque"] = d["Interdiction cheque"].notna().astype(int)
    f["tribunal_renseigne"] = d["Code tribunal"].notna().astype(int)
    f["profession_renseignee"] = d["Profession"].notna().astype(int)
    # categorical : NaN -> explicit 'Missing' level (method adapted to categories)
    f["segment"] = d["Segment"].fillna("Missing")
    f["segmentation_commerciale"] = d["Segmentation commercilale"].fillna("Missing")
    f["type_revenu"] = d["Type de revenu"].fillna("Missing")
    f["categorie_sociale"] = d["Catégorie sociale"].str.extract(r"\((\d+)\)\s*$")[0].fillna("Missing")
    f["localite"] = d["Code localité"].fillna("Missing").str.replace(r"\s+", " ", regex=True).str.strip()
    f["pays"] = d["Pays de domiciliation"].fillna("Missing")
    f["nationalite"] = d["Nationalité"].fillna("Missing")
    f["etat_civil"] = d["Etat civil"].fillna("Missing")
    # ---- panel dynamics : strictly BACKWARD-looking (t-1 and earlier), same client ----------------
    g = d.groupby("code_client")
    prev_ok = (d["obs_year"] - g["obs_year"].shift(1)) == 1                      # previous snapshot is exactly 1 year earlier
    lag = lambda col: g[col].shift(1).where(prev_ok)
    f["has_history"] = prev_ok.astype(int)
    f["dpd_prev"] = lag("DPD 12M")                                              # NaN = no snapshot at t-1
    late = g["DPD 12M"].transform(lambda s: (s > 0).astype(int).cummax().shift(1))
    f["late_before"] = late                                                    # NaN = no earlier snapshot: unknown, not "clean"
    f["d_crd_pct"] = (d["CRD"] / lag("CRD").where(lag("CRD") > 0) - 1).clip(-1, 3)   # no amortisation = risk signal
    f["d_engagement_pct"] = (d["Engagement"] / lag("Engagement").where(lag("Engagement") > 0) - 1).clip(-1, 3)
    f = f.replace([np.inf, -np.inf], np.nan)
    return f


class Preprocessor:
    """Winsorise numeric variables (1%-99%, limits learned on TRAIN). Missing values are kept."""

    def __init__(self, num_vars=NUM_VARS, lo=0.01, hi=0.99):
        self.num_vars, self.lo, self.hi = list(num_vars), lo, hi

    def fit(self, X: pd.DataFrame):
        self.lo_, self.hi_ = {}, {}
        for v in self.num_vars:
            s = X[v]
            if v in BINARY_VARS:
                self.lo_[v], self.hi_[v] = -np.inf, np.inf
            else:
                self.lo_[v] = float(s.quantile(self.lo)) if s.notna().any() else -np.inf
                self.hi_[v] = float(s.quantile(self.hi)) if s.notna().any() else np.inf
        return self

    def transform(self, X: pd.DataFrame) -> pd.DataFrame:
        Z = X.copy()
        for v in self.num_vars:
            Z[v] = Z[v].clip(self.lo_[v], self.hi_[v])
        return Z
