"""Data loading, cleaning, default flag and 1-year PD cohorts."""
from __future__ import annotations

import pandas as pd

from .config import DPD_THRESHOLD


def load_raw(path: str, sheet: str = "base_sni") -> pd.DataFrame:
    return pd.read_excel(path, sheet_name=sheet)


def clean_raw(df: pd.DataFrame) -> pd.DataFrame:
    """Remove exact duplicates, build observation year and the DEFAULT FLAG."""
    d = df.drop_duplicates().copy()
    d["obs_year"] = d["date OBSERVATION"].dt.year
    if d["DPD 12M"].isna().any():
        raise ValueError("Missing DPD 12M values: the default flag cannot be defined.")
    d["flag_defaut"] = (d["DPD 12M"] > DPD_THRESHOLD).astype(int)
    return d.sort_values(["code_client", "obs_year"]).reset_index(drop=True)


def build_cohorts(d: pd.DataFrame, removal: str = "ever_flagged", horizon: int = 1) -> pd.DataFrame:
    """
    1-year PD cohorts.
    - Observation date t = 31/12 of `obs_year`; features are measured at t.
    - `target` = default flag observed at the NEXT annual snapshot (t + horizon),
      i.e. default event realised within the following 12 months.
    - `at_risk` : client is still performing at t.
        removal = 'ever_flagged' : client never flagged up to t (teacher's rule, strict)
        removal = 'current_flag' : only rows with flag = 1 at t are removed (sensitivity)
    """
    d = d.copy()
    d["ever_flag"] = d.groupby("code_client")["flag_defaut"].cummax()
    nxt = d[["code_client", "obs_year", "flag_defaut"]].copy()
    nxt["obs_year"] -= horizon
    nxt = nxt.rename(columns={"flag_defaut": "target"})
    d = d.merge(nxt, on=["code_client", "obs_year"], how="left")
    d["at_risk"] = (d["ever_flag"] == 0) if removal == "ever_flagged" else (d["flag_defaut"] == 0)
    return d
