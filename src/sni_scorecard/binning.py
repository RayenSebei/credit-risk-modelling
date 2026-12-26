"""Supervised discretisation: monotone binning, Weight of Evidence (WoE) and Information Value (IV)."""
from __future__ import annotations

import numpy as np
import pandas as pd


def _woe_iv(bad, good, B, G):
    k = len(bad)
    pb = (np.asarray(bad) + 0.5) / (B + 0.5 * k)
    pg = (np.asarray(good) + 0.5) / (G + 0.5 * k)
    woe = np.log(pb / pg)
    return woe, float(np.sum((pb - pg) * woe))


class VarBinner:
    """Monotone (numeric) or rate-ordered (categorical) binning with WoE / IV."""

    def __init__(self, name, kind, max_bins=5, min_n=25, min_bad=2, n_init=10, min_gap=0.0):
        self.name, self.kind = name, kind
        self.max_bins, self.min_n, self.min_bad, self.n_init = max_bins, min_n, min_bad, n_init
        self.min_gap = min_gap

    # -- helpers ------------------------------------------------------------
    def _woes(self, bins):
        bad = [b["bad"] for b in bins]
        good = [b["n"] - b["bad"] for b in bins]
        return _woe_iv(bad, good, self.B, self.G)

    @staticmethod
    def _merge(bins, i):
        a, b = bins[i], bins[i + 1]
        m = {"n": a["n"] + b["n"], "bad": a["bad"] + b["bad"]}
        if "lo" in a:
            m["lo"], m["hi"] = a["lo"], b["hi"]
        else:
            m["levels"] = a["levels"] + b["levels"]
        bins[i:i + 2] = [m]

    def _reduce(self, bins, direction):
        """min-size -> monotonicity -> max-bins, all by merging adjacent bins."""
        bins = [dict(b) for b in bins]
        # 1) minimum size / minimum number of bads
        while len(bins) > 1:
            viol = [i for i, b in enumerate(bins) if b["n"] < self.min_n or b["bad"] < self.min_bad]
            if not viol:
                break
            i = min(viol, key=lambda j: bins[j]["n"])
            woe, _ = self._woes(bins)
            cand = [j for j in (i - 1, i) if 0 <= j < len(bins) - 1]       # merge (j, j+1)
            j = min(cand, key=lambda j: abs(woe[j] - woe[j + 1]))
            self._merge(bins, j)
        # 2) monotonicity of the bad rate (numeric only; categorical are rate-sorted)
        if self.kind == "num" and direction != 0:
            while len(bins) > 1:
                rate = [b["bad"] / b["n"] for b in bins]
                v = [i for i in range(len(bins) - 1) if direction * (rate[i + 1] - rate[i]) < 0]
                if not v:
                    break
                self._merge(bins, v[0])
        # 3) merge adjacent bins whose WoE is practically identical (noise, not signal)
        while len(bins) > 1:
            woe, _ = self._woes(bins)
            gaps = np.abs(np.diff(woe))
            if gaps.min() >= self.min_gap:
                break
            self._merge(bins, int(np.argmin(gaps)))
        # 4) maximum number of bins (merge pair with smallest WoE gap = smallest IV loss)
        while len(bins) > self.max_bins:
            woe, _ = self._woes(bins)
            j = int(np.argmin(np.abs(np.diff(woe))))
            self._merge(bins, j)
        return bins

    # -- fit ----------------------------------------------------------------
    def fit(self, x, y):
        x = pd.Series(x).reset_index(drop=True)
        y = np.asarray(y).astype(int)
        self.B, self.G = int(y.sum()), int(len(y) - y.sum())
        self.missing_ = None
        if self.kind == "num":
            # missing values are never imputed: they form their own class (learned on training data only).
            # Below the minimum class size they receive a neutral WoE of 0.
            na = x.isna().values
            if na.sum() >= self.min_n:
                self.missing_ = {"n": int(na.sum()), "bad": int(y[na].sum())}
            x, y = x[~na].reset_index(drop=True), y[~na]
            qs = np.unique(np.quantile(x, np.linspace(0, 1, self.n_init + 1)[1:-1]))
            edges = np.r_[-np.inf, qs, np.inf]
            idx = np.clip(np.searchsorted(edges, x.values, side="left") - 1, 0, len(edges) - 2)
            init = []
            for k in range(len(edges) - 1):
                m = idx == k
                if m.sum():
                    init.append({"lo": edges[k], "hi": edges[k + 1], "n": int(m.sum()), "bad": int(y[m].sum())})
            best = None
            for direction in (+1, -1):
                bins = self._reduce(init, direction)
                _, iv = self._woes(bins)
                if best is None or iv > best[1] + 1e-12:
                    best = (bins, iv)
            self.bins_ = best[0]
        else:
            g = pd.DataFrame({"x": x.astype(str).values, "y": y}).groupby("x")["y"].agg(["size", "sum"])
            rare = g[g["size"] < self.min_n].index.tolist()
            rows = []
            if rare:
                rows.append({"levels": ["Other"] + rare, "n": int(g.loc[rare, "size"].sum()), "bad": int(g.loc[rare, "sum"].sum())})
            for lv, r in g.drop(index=rare).iterrows():
                rows.append({"levels": [lv], "n": int(r["size"]), "bad": int(r["sum"])})
            rows.sort(key=lambda b: (b["bad"] + 0.5) / (b["n"] + 1))
            self.bins_ = self._reduce(rows, 0)
            self.rare_ = rare
        woe, iv = self._woes(self._all_bins())
        self.woe_, self.iv = woe, iv
        # keep the order consistent for the lookup
        if self.kind == "cat":
            self.map_ = {lv: i for i, b in enumerate(self.bins_) for lv in b["levels"]}
            self.default_woe_ = float(woe[self.map_["Other"]]) if "Other" in self.map_ else 0.0
        else:
            self.cuts_ = np.array([b["hi"] for b in self.bins_[:-1]])
        return self

    def _all_bins(self):
        return self.bins_ + ([self.missing_] if self.missing_ else [])

    # -- transform ----------------------------------------------------------
    def bin_index(self, x):
        x = pd.Series(x)
        if self.kind == "num":
            v = x.to_numpy(float)
            i = np.searchsorted(self.cuts_, v, side="left")
            i[np.isnan(v)] = len(self.bins_) if self.missing_ else -1
            return pd.Series(i, index=x.index)
        return x.astype(str).map(self.map_).fillna(-1).astype(int)

    def transform(self, x):
        i = self.bin_index(x)
        if self.kind == "num":
            return pd.Series(np.where(i.values >= 0, self.woe_[np.clip(i.values, 0, None)], 0.0), index=i.index)
        w = np.where(i.values >= 0, self.woe_[np.clip(i.values, 0, None)], self.default_woe_)
        return pd.Series(w, index=i.index)

    # -- reporting ----------------------------------------------------------
    @staticmethod
    def _fmt(v):
        return f"{v:,.3g}" if abs(v) < 1e4 else f"{v:,.0f}"

    def labels(self):
        out = []
        for i, b in enumerate(self.bins_):
            if self.kind == "num":
                lo, hi = b["lo"], b["hi"]
                if np.isinf(lo) and np.isinf(hi):
                    out.append("All")
                elif np.isinf(lo):
                    out.append(f"<= {self._fmt(hi)}")
                elif np.isinf(hi):
                    out.append(f"> {self._fmt(lo)}")
                else:
                    out.append(f"({self._fmt(lo)}, {self._fmt(hi)}]")
            else:
                lv = [l for l in b["levels"] if l != "Other"]
                s = ", ".join(lv)
                out.append(s + (" + rare levels" if "Other" in b["levels"] else ""))
        if self.missing_:
            out.append("Manquant")
        return out

    def table(self):
        t = pd.DataFrame({
            "variable": self.name, "bin": self.labels(),
            "n": [b["n"] for b in self._all_bins()], "bad": [b["bad"] for b in self._all_bins()],
        })
        t["good"] = t["n"] - t["bad"]
        t["pct_obs"] = t["n"] / t["n"].sum()
        t["bad_rate"] = t["bad"] / t["n"]
        t["woe"] = self.woe_
        pb = (t["bad"] + 0.5) / (self.B + 0.5 * len(t))
        pg = (t["good"] + 0.5) / (self.G + 0.5 * len(t))
        t["iv_contrib"] = (pb - pg) * t["woe"]
        return t
