# -*- coding: utf-8 -*-
"""
Analyses added in version 1.2.0 in response to peer review (Tables 6 and S32-S40).

  collinearity()            VIF and condition numbers for models (1)-(6)                        Table S32
  urban_investigation()     suppression versus informal-settlement explanations of urban share   Table S33
  regularised()             ridge, elastic net and a parsimonious OLS specification              Table S34
  imputation_diagnostics()  convergence (Gelman-Rubin R-hat across chains) and bound checks      Table S36
  mnar_delta()              delta-adjustment sensitivity to data missing not at random           Table S37
  measurement_agreement()   PCA versus equal-weight versions of every composite                  Table S38
  reference_years()         country-level reference years and API cross-validation               Tables S35, S39
  temporal_sensitivity()    does temporal dispersion of inputs change the main estimates?        Table S39
  extensibility_demo()      adding an indicator through configuration only                       Table 6

All functions take the results dictionary returned by core.run_analysis() and are deterministic (fixed seeds).
"""
from __future__ import annotations

import warnings

import numpy as np
import pandas as pd
from scipy import stats

from . import core

MAIN = core.MAIN_SPECS


# -----------------------------------------------------------------------------------------------------------
# helpers
# -----------------------------------------------------------------------------------------------------------
def constructs_from(B, spec):
    """Rebuild the analysis constructs from one completed dataset B (mirrors make() in core.stage3_constructs)."""
    out = pd.DataFrame(index=B.index)
    for name, sp in spec.items():
        out[name] = ((B[sp["vars"]] - sp["mu"]) / sp["sd"] * np.array(sp["sign"])).values @ sp["load"]
    out["X1"] = (B["ND_E"] + B["ND_S"] + B["ND_AC"]) / 3
    out["X1_EXP"] = B["ND_E"]
    out["X1_CHRI"] = B["CH_E"] + B["CH_S"] - B["CH_AC"]
    out["X1_TEMP"] = B["TEMPANOM"]
    for v in ["ND_E", "ND_S", "ND_AC", "TEMPANOM", "TREELOSS", "SPEI", "RELIG"]:
        out[v] = B[v]
    out["M1"] = B["POV"]
    out["M2"] = B["lnHW"]
    for v in ["lnGDP", "lnHEPC", "URBAN", "FSCH", "FLFP", "AGEDEP", "lnHW"]:
        out[v] = B[v]
    out["Y"] = B["SDG3PI"]
    for c in B.columns:
        if c.startswith("DIM_"):
            out[c] = B[c]
    out["M2_PRESSURE"] = B["lnDALY_HW"]
    return out


def impute_all(base, cols, m=20, max_iter=50, seed0=100):
    """The 20 completed datasets of core.stage3_constructs (same seeds), returned before construct building."""
    from sklearn.experimental import enable_iterative_imputer  # noqa: F401
    from sklearn.impute import IterativeImputer
    from sklearn.linear_model import BayesianRidge
    out = []
    for j in range(m):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            imp = IterativeImputer(estimator=BayesianRidge(), max_iter=max_iter, sample_posterior=True,
                                   random_state=seed0 + j)
            Bm = pd.DataFrame(imp.fit_transform(base[cols]), index=base.index, columns=cols)
        out.append(Bm.where(base[cols].isna(), base[cols]))
    return out


def _std(df):
    return (df - df.mean()) / df.std(ddof=1)


# -----------------------------------------------------------------------------------------------------------
# R2: collinearity, urbanisation, regularisation
# -----------------------------------------------------------------------------------------------------------
def collinearity(R):
    from statsmodels.stats.outliers_influence import variance_inflation_factor
    mi = R["C"]["mi"]
    rows = []
    for name, xs in MAIN.items():
        vmax, kap, vlist = [], [], []
        for df in mi:
            X = _std(df[xs])
            Xc = np.column_stack([np.ones(len(X)), X.values])
            v = [variance_inflation_factor(Xc, i) for i in range(1, Xc.shape[1])]
            vlist.append(v)
            vmax.append(max(v))
            Xs = Xc / np.linalg.norm(Xc, axis=0)                      # Belsley scaling: unit-length columns
            sv = np.linalg.svd(Xs, compute_uv=False)
            kap.append(sv.max() / sv.min())
        vbar = pd.Series(np.mean(vlist, axis=0), index=xs)
        rows.append({"Model": name, "Predictors": len(xs), "Residual df": len(mi[0]) - len(xs) - 1,
                     "Max VIF": float(np.mean(vmax)), "Variable with max VIF": core.LABEL.get(vbar.idxmax(), vbar.idxmax()),
                     "Mean VIF": float(vbar.mean()), "Condition number": float(np.mean(kap))})
    return pd.DataFrame(rows)


def urban_investigation(R, slum=None):
    """Is the negative urban coefficient suppression by X2 or an informal-settlement (slum) penalty?"""
    mi, K0 = R["C"]["mi"], R["C"]["K0"]
    Z = ["lnGDP", "GOV", "FSCH"]
    corr = {"r(urban, SDG3-PI)": K0["URBAN"].corr(K0["Y"]), "r(urban, X₂)": K0["URBAN"].corr(K0["X2"]),
            "r(urban, ln GDP pc)": K0["URBAN"].corr(K0["lnGDP"]), "r(urban, governance)": K0["URBAN"].corr(K0["GOV"])}
    specs = {"(a) Urban share alone": ["URBAN"],
             "(b) Model (2) without X₂": ["M1", "X1", "lnHEPC", "URBAN"] + Z,
             "(c) Model (2)": core.CORE + Z,
             "(d) Model (2) without urban share": ["M1", "X2", "X1", "lnHEPC"] + Z}
    rows = []
    for lab, xs in specs.items():
        t, r2, n = core.pool(mi, "Y", xs)
        rows.append({"Specification": lab, "n": n,
                     "β urban (s.e.)": f"{t.loc['URBAN','beta']:.3f} ({t.loc['URBAN','se']:.3f})" if "URBAN" in xs else "–",
                     "p urban": t.loc["URBAN", "p"] if "URBAN" in xs else np.nan,
                     "β X₂ (s.e.)": f"{t.loc['X2','beta']:.3f} ({t.loc['X2','se']:.3f})" if "X2" in xs else "–",
                     "Adj. R²": r2})
    if slum is not None:
        dfs = [df.assign(SLUM=slum.reindex(df.index), SLUMPOP=slum.reindex(df.index) * df["URBAN"] / 100) for df in mi]
        for lab, xs in {"(e) Model (2) + slum share of urban population": core.CORE + Z + ["SLUM"],
                        "(f) Model (2), urban share replaced by non-slum urban share":
                            ["M1", "X2", "X1", "lnHEPC", "NONSLUM"] + Z}.items():
            dd = [df.assign(NONSLUM=df["URBAN"] * (1 - df["SLUM"] / 100)) for df in dfs]
            t, r2, n = core.pool(dd, "Y", xs)
            key = "URBAN" if "URBAN" in xs else "NONSLUM"
            row = {"Specification": lab, "n": n, "β urban (s.e.)": f"{t.loc[key,'beta']:.3f} ({t.loc[key,'se']:.3f})",
                   "p urban": t.loc[key, "p"], "β X₂ (s.e.)": f"{t.loc['X2','beta']:.3f} ({t.loc['X2','se']:.3f})",
                   "Adj. R²": r2}
            if "SLUM" in xs:
                row["β slum (s.e.)"] = f"{t.loc['SLUM','beta']:.3f} ({t.loc['SLUM','se']:.3f})"
                row["p slum"] = t.loc["SLUM", "p"]
            rows.append(row)
    return pd.DataFrame(rows), corr


def regularised(R, models=("(2) + structural controls Z", "(6) + cultural constructs")):
    """Ridge and elastic net (cross-validated, refitted in each imputation and averaged) and a parsimonious OLS."""
    from sklearn.linear_model import ElasticNetCV, RidgeCV
    from sklearn.model_selection import KFold
    mi = R["C"]["mi"]
    out = {}
    for mname in models:
        xs = MAIN[mname]
        ols, _, _ = core.pool(mi, "Y", xs)
        rb, eb, sel, alphas, l1s = [], [], [], [], []
        for j, df in enumerate(mi):
            X, y = _std(df[xs]).values, _std(df[["Y"]]).values.ravel()
            r = RidgeCV(alphas=np.logspace(-3, 3, 61)).fit(X, y)                    # efficient leave-one-out CV
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                e = ElasticNetCV(l1_ratio=[.1, .3, .5, .7, .9, 1.0], alphas=100,
                                 cv=KFold(5, shuffle=True, random_state=j), max_iter=50000).fit(X, y)
            rb.append(r.coef_); eb.append(e.coef_); sel.append(np.abs(e.coef_) > 1e-8)
            alphas.append(r.alpha_); l1s.append(e.l1_ratio_)
        out[mname] = pd.DataFrame({"OLS β": ols.loc[xs, "beta"].values, "OLS p": ols.loc[xs, "p"].values,
                                   "Ridge β": np.mean(rb, 0), "Elastic net β": np.mean(eb, 0),
                                   "Selected by elastic net (% of imputations)": 100 * np.mean(sel, 0)},
                                  index=[core.LABEL.get(x, x) for x in xs])
        out[mname].attrs = {"ridge alpha (median)": float(np.median(alphas)), "EN l1 ratio (median)": float(np.median(l1s))}
    pars = ["X2", "X1", "GOV", "FSCH"]
    t, r2, n = core.pool(mi, "Y", pars)
    out["parsimonious"] = (t.loc[pars].rename(index=lambda x: core.LABEL.get(x, x)), r2, n)
    return out


# -----------------------------------------------------------------------------------------------------------
# R2: imputation diagnostics and MNAR sensitivity
# -----------------------------------------------------------------------------------------------------------
BOUNDS = {"POLLFUEL": (0, 100), "UNSAFE_WATER": (0, 100), "UNSAFE_SAN": (0, 100), "POV": (0, 100), "POU": (0, 100),
          "URBAN": (0, 100), "FLFP": (0, 100), "SIGI": (0, 100), "DHSDEC": (0, 100), "SDG561": (0, 100),
          "CHILDMAR": (0, 100), "VACCONF": (0, 100), "TRUSTDOC": (0, 100), "WATERCOLL": (0, 100),
          "GOVEFF": (-2.5, 2.5), "POLSTAB": (-2.5, 2.5), "CORRUPT": (-2.5, 2.5), "ND_E": (0, 1), "ND_S": (0, 1),
          "ND_AC": (0, 1), "CH_E": (0, 100), "CH_S": (0, 100), "CH_AC": (0, 100), "EXCL_EPR": (0, 1),
          "ETHFRAC": (0, 1), "FSCH": (0, 20), "SDG3PI": (0, 100), "DIM_MATERNAL": (0, 100), "DIM_CHILD": (0, 100),
          "DIM_COMMUNICABLE": (0, 100), "DIM_UHC": (0, 100), "TREELOSS": (0, 100)}


def imputation_diagnostics(R, chains=20, checkpoints=(10, 20, 30, 40, 50)):
    """Gelman-Rubin potential scale reduction across the 20 chains, using the mean of the imputed cells of each
    variable at iterations 30, 40 and 50 (the second half of the run), plus logical-bound checks."""
    from sklearn.experimental import enable_iterative_imputer  # noqa: F401
    from sklearn.impute import IterativeImputer
    from sklearn.linear_model import BayesianRidge
    C = R["C"]
    base, cols = C["base"], C["cols"]
    miss = base[cols].isna()
    mvars = [c for c in cols if miss[c].any()]
    trace = {v: np.zeros((chains, len(checkpoints))) for v in mvars}
    for j in range(chains):
        for k, it in enumerate(checkpoints):
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                imp = IterativeImputer(estimator=BayesianRidge(), max_iter=it, sample_posterior=True, random_state=100 + j)
                Bm = pd.DataFrame(imp.fit_transform(base[cols]), index=base.index, columns=cols)
            for v in mvars:
                trace[v][j, k] = Bm.loc[miss[v], v].mean()
    rows = []
    for v in mvars:
        x = trace[v][:, -3:]                                     # second half: iterations 30, 40, 50
        n = x.shape[1]
        W = x.var(axis=1, ddof=1).mean()
        Bv = n * x.mean(axis=1).var(ddof=1)
        rhat = np.sqrt(((n - 1) / n * W + Bv / n) / W) if W > 0 else np.nan
        drift = abs(trace[v][:, -1].mean() - trace[v][:, 1].mean()) / (base[v].std() or 1)
        rows.append({"Variable": v, "Imputed cells": int(miss[v].sum()), "R-hat": rhat,
                     "Drift of chain mean, iter. 20→50 (SD units)": drift})
    conv = pd.DataFrame(rows).sort_values("R-hat", ascending=False)
    # bound checks on the 20 completed datasets actually used
    Bs = impute_all(base, cols)
    brow = []
    for v, (lo, hi) in BOUNDS.items():
        if v not in cols or not miss[v].any():
            continue
        vals = np.concatenate([B.loc[miss[v], v].values for B in Bs])
        olo, ohi = base[v].min(), base[v].max()
        brow.append({"Variable": v, "Imputed values (20 × cells)": len(vals), "Logical bounds": f"{lo}–{hi}",
                     "Outside logical bounds": int(((vals < lo) | (vals > hi)).sum()),
                     "Outside observed range": int(((vals < olo) | (vals > ohi)).sum())})
    return conv, pd.DataFrame(brow), Bs


def _clip(B):
    B = B.copy()
    for v, (lo, hi) in BOUNDS.items():
        if v in B:
            B[v] = B[v].clip(lo, hi)
    return B


def _key_estimates(mis):
    t, r2, _ = core.pool(mis, "Y", core.CORE + core.ZS)
    pts = pd.DataFrame([core._effects(core._system(_std(df[["X1", "X2", "M1", "M2", "Y"] + core.ZMED])))
                        for df in mis]).mean()
    t6, _, _ = core.pool(mis, "Y", core.MAIN_SPECS["(6) + cultural constructs"])
    return {"β X₂ (model 2)": t.loc["X2", "beta"], "p X₂": t.loc["X2", "p"], "β governance": t.loc["GOV", "beta"],
            "β X₂ (model 6)": t6.loc["X2", "beta"], "β C-A (model 6)": t6.loc["C_A", "beta"],
            "β urban share": t.loc["URBAN", "beta"], "a₂₂ X₂ → M₂": pts["path a22"], "b₂ M₂ → Y": pts["path b2"],
            "IE₂ capacity pathway": pts["IE₂ capacity pathway"], "X₂ direct association": pts["X₂ direct association (c′₂)"]}


def mnar_delta(R, Bs, deltas=(-0.5, -0.25, 0.25, 0.5)):
    """Delta adjustment (van Buuren 2018): imputed cells are shifted by delta x observed SD towards worse (delta < 0)
    or better (delta > 0) conditions; 'worse' is the direction negatively associated with observed SDG3-PI.
    A directional scenario shifts fragile, low-performing countries towards worse and island states towards
    better values, the pattern most consistent with the observed missingness."""
    C = R["C"]
    base, cols, spec = C["base"], C["cols"], C["spec"]
    miss = base[cols].isna()
    yobs = base["SDG3PI"]
    sd = base[cols].std()
    good = pd.Series({v: np.sign(base[[v, "SDG3PI"]].corr().iloc[0, 1]) if v != "SDG3PI" else 1.0 for v in cols}).fillna(1.0)
    islands = ["Cabo Verde", "Comoros", "Mauritius", "São Tomé and Príncipe", "Seychelles"]
    low = yobs[yobs <= yobs.median()].index
    rows = []
    sc = {"MAR (main analysis)": None}
    sc.update({f"δ = {d:+.2f} SD (all imputed cells)": d for d in deltas})
    sc["Directional: fragile −0.5 SD, islands +0.5 SD"] = "dir"
    sc["Imputed values clipped to logical bounds"] = "clip"
    for lab, d in sc.items():
        mis = []
        for B in Bs:
            Bd = B.copy()
            if d == "clip":
                Bd = _clip(Bd)
            elif d == "dir":
                for v in cols:
                    rows_low = miss.index[miss[v] & miss.index.isin(low)]
                    rows_isl = miss.index[miss[v] & miss.index.isin(islands)]
                    Bd.loc[rows_low, v] -= 0.5 * sd[v] * good[v]
                    Bd.loc[rows_isl, v] += 0.5 * sd[v] * good[v]
            elif d is not None:
                for v in cols:
                    Bd.loc[miss[v], v] += d * sd[v] * good[v]
            mis.append(constructs_from(Bd, spec))
        rows.append({"Scenario": lab, **_key_estimates(mis)})
    return pd.DataFrame(rows)


# -----------------------------------------------------------------------------------------------------------
# R1.7: measurement agreement for every composite construct
# -----------------------------------------------------------------------------------------------------------
def measurement_agreement(R):
    C = R["C"]
    B0, spec, K0 = C["B0"], C["spec"], C["K0"]
    rows = []

    def rankshift(a, b):
        return int(np.abs(a.rank() - b.rank()).max())

    for name in ["X2", "GOV", "C_A", "C_B", "C_C", "C_D"]:
        sp = spec[name]
        Zs = (B0[sp["vars"]] - sp["mu"]) / sp["sd"] * np.array(sp["sign"])
        pca = K0[name]
        eq = Zs.mean(axis=1)
        loo = [np.corrcoef(pca, Zs.drop(columns=v).mean(axis=1))[0, 1] for v in sp["vars"]] if len(sp["vars"]) > 2 else [np.nan]
        rows.append({"Construct": core.BLOCK_LABEL[name], "Indicators": len(sp["vars"]),
                     "r (PCA vs equal-weight z-mean)": np.corrcoef(pca, eq)[0, 1],
                     "Spearman ρ": stats.spearmanr(pca, eq).statistic, "Largest rank shift": rankshift(pca, eq),
                     "Lowest r, leaving one indicator out": np.nanmin(loo)})
    # alternative definitions with conceptual (not only weighting) differences
    alt = [("X₂ without ambient PM2.5 (household WASH and fuel only)", K0["X2"],
            ((B0[["UNSAFE_WATER", "UNSAFE_SAN", "POLLFUEL"]] - B0[["UNSAFE_WATER", "UNSAFE_SAN", "POLLFUEL"]].mean())
             / B0[["UNSAFE_WATER", "UNSAFE_SAN", "POLLFUEL"]].std()).mean(axis=1)),
           ("Governance: government effectiveness only", K0["GOV"], B0["GOVEFF"]),
           ("C-A: SIGI only", K0["C_A"], B0["SIGI"]),
           ("C-C: vaccine confidence only", K0["C_C"], B0["VACCONF"]),
           ("X₁: ND-GAIN composite vs CHRI composite", K0["X1"], K0["X1_CHRI"]),
           ("X₁: ND-GAIN exposure vs CHRI exposure", B0["ND_E"], B0["CH_E"])]
    arows = [{"Comparison": lab, "r": np.corrcoef(a, b)[0, 1], "Spearman ρ": stats.spearmanr(a, b).statistic,
              "Largest rank shift": rankshift(a, b)} for lab, a, b in alt]
    # consequence for the main model: X2 equal-weight version in model (2)
    mi = C["mi"]
    eqs = []
    for B, df in zip(impute_all(C["base"], C["cols"]), mi):
        sp = spec["X2"]
        eqs.append(df.assign(X2=((B[sp["vars"]] - sp["mu"]) / sp["sd"] * np.array(sp["sign"])).mean(axis=1)))
    t, _, _ = core.pool(eqs, "Y", core.CORE + core.ZS)
    return pd.DataFrame(rows), pd.DataFrame(arows), float(t.loc["X2", "beta"]), float(t.loc["X2", "p"])


# -----------------------------------------------------------------------------------------------------------
# R2: reference years, API cross-validation and temporal dispersion
# -----------------------------------------------------------------------------------------------------------
ISO3 = {"Angola": "AGO", "Benin": "BEN", "Botswana": "BWA", "Burkina Faso": "BFA", "Burundi": "BDI", "Cabo Verde": "CPV",
        "Cameroon": "CMR", "Central African Republic": "CAF", "Chad": "TCD", "Comoros": "COM", "Congo, Dem. Rep.": "COD",
        "Congo, Rep.": "COG", "Côte d'Ivoire": "CIV", "Equatorial Guinea": "GNQ", "Eritrea": "ERI", "Eswatini": "SWZ",
        "Ethiopia": "ETH", "Gabon": "GAB", "Gambia, The": "GMB", "Ghana": "GHA", "Guinea": "GIN", "Guinea-Bissau": "GNB",
        "Kenya": "KEN", "Lesotho": "LSO", "Liberia": "LBR", "Madagascar": "MDG", "Malawi": "MWI", "Mali": "MLI",
        "Mauritania": "MRT", "Mauritius": "MUS", "Mozambique": "MOZ", "Namibia": "NAM", "Niger": "NER", "Nigeria": "NGA",
        "Rwanda": "RWA", "São Tomé and Príncipe": "STP", "Senegal": "SEN", "Seychelles": "SYC", "Sierra Leone": "SLE",
        "Somalia": "SOM", "South Africa": "ZAF", "South Sudan": "SSD", "Sudan": "SDN", "Tanzania": "TZA", "Togo": "TGO",
        "Uganda": "UGA", "Zambia": "ZMB", "Zimbabwe": "ZWE"}
WDI_MAP = {  # WDI series (World Bank Indicators API, source 2): (workbook code, factor to workbook units, label)
    "SH.STA.BRTC.ZS": ("SBA", 1, "Skilled birth attendance (%)"),
    "SH.STA.STNT.ZS": ("STUNT", 1, "Stunting (%)"),
    "SH.FPL.SATM.ZS": ("FP", 1, "FP demand satisfied, modern (%)"),
    "SI.POV.DDAY": ("POV", 1, "Poverty, $3.00 a day (%)"),
    "SP.M18.2024.FE.ZS": ("CHILDMAR", 1, "Child marriage, by 18 (%)"),
    "SH.MED.PHYS.ZS": ("PHYS", 10, "Physicians per 10,000"),
    "SH.MED.NUMW.P3": ("NURSE", 10, "Nurses and midwives per 10,000"),
    "EN.POP.SLUM.UR.ZS": ("SLUM", 1, "Urban population in slums (%)"),
}


def read_wdi(path):
    """Parse the compact extract of the API response: 'SERIES ISO3 YEAR VALUE|...' (latest non-missing year)."""
    recs = []
    for item in open(path, encoding="utf-8").read().strip().strip("|").split("|"):
        s, iso, yr, val = item.split()
        recs.append({"series": s if s.count(".") >= 2 else s, "iso3": iso, "year": int(yr), "value": float(val)})
    df = pd.DataFrame(recs)
    full = {k.split(".", 1)[1]: k for k in WDI_MAP}           # extract drops the topic prefix (e.g. 'SH.')
    df["series"] = df["series"].map(lambda s: full.get(s, s))
    return df


def reference_years(R, wdi_path, tol_abs=1.0, tol_rel=0.05):
    """Country-level reference years for eight survey- or registry-based inputs and a cross-validation of the
    workbook values against the latest value published by the World Bank Indicators API."""
    d = R["d"]
    w = read_wdi(wdi_path)
    inv = {v: k for k, v in ISO3.items()}
    w["country"] = w["iso3"].map(inv)
    rows, years = [], {}
    for s, (code, fac, lab) in WDI_MAP.items():
        sub = w[w.series == s].set_index("country")
        yr = sub["year"].reindex(d.index)
        years[code] = yr
        if code == "SLUM":
            continue
        wb = d[code]
        api = sub["value"].reindex(d.index) * fac
        both = wb.notna() & api.notna()
        diff = (wb - api).abs()
        match = both & (diff <= np.maximum(tol_abs, tol_rel * api.abs()))
        rows.append({"Indicator": lab, "WDI series": s, "Countries with API value": int(api.notna().sum()),
                     "Workbook value = latest API value": int(match.sum()),
                     "Workbook value differs (older vintage)": int((both & ~match).sum()),
                     "Latest year, median (range)": f"{int(yr.median())} ({int(yr.min())}–{int(yr.max())})",
                     "Countries with latest value before 2015": int((yr < 2015).sum())})
    Y = pd.DataFrame(years)
    return pd.DataFrame(rows), Y


def temporal_sensitivity(R, Y, cutoff=2015):
    """Re-estimate model (2) and the mediation point estimates (a) adding the mean age of survey-based inputs as a
    covariate and (b) excluding countries whose survey-based inputs predate the cutoff."""
    mi = R["C"]["mi"]
    surv = Y[["SBA", "STUNT", "FP", "POV", "CHILDMAR"]]
    age = 2024 - surv.mean(axis=1)
    old = surv.lt(cutoff).any(axis=1)
    rows = []
    t, r2, n = core.pool(mi, "Y", core.CORE + core.ZS)
    rows.append({"Specification": "Model (2), all countries", "n": n, "β X₂": t.loc["X2", "beta"], "p X₂": t.loc["X2", "p"],
                 "β governance": t.loc["GOV", "beta"], "β data age": np.nan, "p data age": np.nan, "Adj. R²": r2})
    dd = [df.assign(AGE=age.reindex(df.index).fillna(age.median())) for df in mi]
    t, r2, n = core.pool(dd, "Y", core.CORE + core.ZS + ["AGE"])
    rows.append({"Specification": "Model (2) + mean age of survey-based inputs", "n": n, "β X₂": t.loc["X2", "beta"],
                 "p X₂": t.loc["X2", "p"], "β governance": t.loc["GOV", "beta"], "β data age": t.loc["AGE", "beta"],
                 "p data age": t.loc["AGE", "p"], "Adj. R²": r2})
    keep = old.index[~old.reindex(old.index).fillna(False)]
    sub = [df.loc[df.index.isin(keep)] for df in mi]
    t, r2, n = core.pool(sub, "Y", core.CORE + core.ZS)
    rows.append({"Specification": f"Model (2), excluding countries with any survey input before {cutoff}", "n": n,
                 "β X₂": t.loc["X2", "beta"], "p X₂": t.loc["X2", "p"], "β governance": t.loc["GOV", "beta"],
                 "β data age": np.nan, "p data age": np.nan, "Adj. R²": r2})
    med = []
    for lab, dfs in [("all countries", mi), (f"excluding pre-{cutoff} inputs", sub)]:
        pts = pd.DataFrame([core._effects(core._system(_std(df[["X1", "X2", "M1", "M2", "Y"] + core.ZMED])))
                            for df in dfs]).mean()
        med.append({"Sample": lab, "a₂₂": pts["path a22"], "b₂": pts["path b2"], "IE₂": pts["IE₂ capacity pathway"],
                    "c′₂": pts["X₂ direct association (c′₂)"]})
    info = {"countries with any survey input before cutoff": int(old.sum()),
            "names": ", ".join(sorted(old[old].index)), "r(data age, SDG3-PI)": float(age.corr(R["C"]["K0"]["Y"]))}
    return pd.DataFrame(rows), pd.DataFrame(med), info


# -----------------------------------------------------------------------------------------------------------
# R1.3 / R2: extensibility through configuration only
# -----------------------------------------------------------------------------------------------------------
def extensibility_demo(R):
    """Add MCV1 (measles first dose, in the workbook but unused) to the child-health dimension by editing the
    configuration dictionaries only (DIMS, DIRECTION, TARGETS, LABEL, UNITS), rerun the index engine and compare."""
    d = R["d"]
    saved = {k: dict(getattr(core, k)) for k in ["DIMS", "DIRECTION", "TARGETS", "LABEL", "UNITS"]}
    try:
        core.DIMS["Child health"] = core.DIMS["Child health"] + ["MCV1"]
        core.DIRECTION["MCV1"] = 1
        core.TARGETS["MCV1"] = (90, "IA2030 (90%)")
        core.LABEL["MCV1"] = "MCV1 coverage"
        core.UNITS["MCV1"] = "%"
        D2 = core.stage2_index(d)[0]
    finally:
        for k, v in saved.items():
            getattr(core, k).clear(); getattr(core, k).update(v)
    D = R["D"]
    rho = stats.spearmanr(D["SDG3-PI"], D2["SDG3-PI"]).statistic
    shift = int(np.abs(D["SDG3-PI"].rank(ascending=False) - D2["SDG3-PI"].rank(ascending=False)).max())
    return {"indicators": 15, "Spearman rho with main index": float(rho), "largest rank shift": shift,
            "configuration entries changed": 5, "analysis code changed": 0}


WDI_SERIES_MAP = {  # modelled annual series: (workbook code, factor, label)
    "SH.STA.MMRT": ("MMR", 1, "Maternal mortality ratio"), "SH.DYN.MORT": ("U5MR", 1, "Under-5 mortality"),
    "SH.DYN.NMRT": ("NMR", 1, "Neonatal mortality"), "SH.IMM.IDPT": ("DTP3", 1, "DTP3 coverage"),
    "SP.ADO.TFRT": ("ABR", 1, "Adolescent birth rate"), "SH.XPD.OOPC.CH.ZS": ("OOP", 1, "Out-of-pocket share"),
    "SH.H2O.BASW.ZS": ("WATER_B", 1, "At least basic drinking water"),
    "SH.STA.SMSS.ZS": ("SAN_SM", 1, "Safely managed sanitation"), "EG.CFT.ACCS.ZS": ("CLEANFUEL", 1, "Clean cooking fuels"),
}


def api_cross_validation(R, series_csvs, tol_abs=1.0, tol_rel=0.05):
    """Identify the reference year of each workbook cell: the most recent year (2006-2025) whose value in the
    World Bank Indicators API equals the workbook value within tolerance (5% or 1 unit; 0.2 per 10,000 for
    workforce densities).  Cells with no matching year came from another release or a non-WDI source."""
    d = R["d"]
    s = pd.concat([pd.read_csv(p) for p in series_csvs], ignore_index=True).dropna(subset=["series"])
    inv = {v: k for k, v in ISO3.items()}
    s["country"] = s["iso3"].map(inv)
    allmap = {**{k: v for k, v in WDI_MAP.items() if v[0] != "SLUM"}, **WDI_SERIES_MAP}
    rows, years, latest = [], {}, {}
    for ser, (code, fac, lab) in allmap.items():
        sub = s[s.series == ser]
        ta = 0.2 if code in ("PHYS", "NURSE") else tol_abs
        yr = pd.Series(np.nan, index=d.index)
        ly = sub.groupby("country")["year"].max().reindex(d.index)
        for c in d.index:
            wb = d.loc[c, code]
            cs = sub[sub.country == c].sort_values("year", ascending=False)
            if pd.isna(wb) or cs.empty:
                continue
            ok = cs[(cs.value * fac - wb).abs() <= max(ta, tol_rel * abs(wb))]
            if len(ok):
                yr[c] = ok.year.iloc[0]
        years[code], latest[code] = yr, ly
        m = yr.dropna()
        nwb = int(d[code].notna().sum())
        rows.append({"Indicator": lab, "WDI series": ser, "Countries with workbook value": nwb,
                     "Countries with API series": int(sub.country.nunique()),
                     "Matched to an API year": int(m.size),
                     "Matched year, median (range)": (f"{int(m.median())} ({int(m.min())}–{int(m.max())})" if m.size else "–"),
                     "Matched year before 2015": int((m < 2015).sum()),
                     "Workbook value = latest API year": int((m == ly.reindex(m.index)).sum()),
                     "Unmatched": nwb - int(m.size)})
    return pd.DataFrame(rows), pd.DataFrame(years), pd.DataFrame(latest)


# -----------------------------------------------------------------------------------------------------------
# Tables for the revision (Table 6, Tables S32-S43)
# -----------------------------------------------------------------------------------------------------------
GATHER = [
    ("Objectives and funding", 1, "Define the indicators, populations and time periods for which estimates were made", "Sections 1, 2.2; Table 2"),
    ("", 2, "List the funding sources for the work", "Funding statement"),
    ("Data inputs", 3, "Describe how the data were identified and how the data were accessed", "Section 2.3; Tables S1, S3, S41"),
    ("", 4, "Specify the inclusion and exclusion criteria; identify all ad hoc exclusions", "Section 2.3; Table S2"),
    ("", 5, "Provide information on all included data sources and their main characteristics", "Tables S3, S35, S36, S41"),
    ("", 6, "Identify and describe any categories of input data that have potentially important biases", "Sections 3.1, 4.1, 4.7; Table S3"),
    ("", 7, "Describe and give sources for any other data inputs", "Table S3; data dictionary in the repository"),
    ("", 8, "Provide all data inputs in a file format from which data can be efficiently extracted", "Data availability; repository data/"),
    ("Data analysis", 9, "Provide a conceptual overview of the data analysis method", "Sections 2.1-2.2; Figs. 1-2"),
    ("", 10, "Provide a detailed description of all steps of the analysis, including mathematical formulae", "Sections 2.3-2.6; Eqs. (1)-(2); Tables S4-S7"),
    ("", 11, "Describe how candidate models were evaluated and how the final model(s) were selected", "Sections 2.6, 3.5; Tables S19, S32-S34"),
    ("", 12, "Provide the results of an evaluation of model performance and of relevant sensitivity analyses", "Sections 3.2, 3.5, 3.7; Tables S9, S21-S24, S28-S29, S37-S40"),
    ("", 13, "Describe methods for calculating uncertainty of the estimates", "Sections 2.4, 2.6 (Rubin's rules; nested bootstrap)"),
    ("", 14, "State how analytic or statistical source code used to generate estimates can be accessed", "Data availability"),
    ("Results and discussion", 15, "Provide published estimates in a file format from which data can be efficiently extracted", "Repository outputs/ (CSV, results.json)"),
    ("", 16, "Report a quantitative measure of the uncertainty of the estimates", "Tables 4-5; Fig. 3b; Tables S9, S25"),
    ("", 17, "Interpret results in light of existing evidence", "Section 4"),
    ("", 18, "Discuss limitations of the estimates", "Section 4.7"),
]

COMPARE = [
    ("Primary output", "Country index and dashboards (trend and level ratings)", "Modelled indicator estimates and an SDG index with uncertainty intervals", "Country index plus scale-decomposed inequality, spatial clusters and association modules"),
    ("Missing data", "Countries with insufficient data are not ranked or are flagged", "Gaps filled by statistical modelling across locations and years", "Multiple imputation (m = 20); every estimate pooled with Rubin's rules"),
    ("Cell-level provenance shown to users", "Source and year documented per indicator", "Input sources documented in a source catalogue; outputs are modelled", "Observed, structural zero or imputed status for every cell (Fig. 3a); reference year per cell (Table S36)"),
    ("Uncertainty carried into rankings and models", "Not reported for ranks", "Uncertainty intervals for estimates", "Imputation and sampling uncertainty in every coefficient and indirect association"),
    ("Inequality across nested scales", "Regional averages", "Location-level estimates", "Between- and within-region Theil decomposition for two partitions"),
    ("Alternative measures run in parallel", "Independent statistical audit of the index", "Not a standard output", "Alternative weights, aggregations, climate indices, mediators and composites as standard modules"),
    ("Re-running by users", "Methods and data published", "Methods and code published for many components", "One command regenerates every table, figure and quoted number from open code and data"),
    ("Main decision use", "Benchmarking progress across countries", "Global and national burden and target attainment", "Locating shortfalls and their scale, testing levers and identifying peer countries for policy learning"),
]


def _fmt(x, d=2):
    return core._f(x, d)


def revision_tables(R, REV, tests=None):
    T = {}
    ext = REV["ext"]
    coll = REV["coll"]
    xv = REV["xval"]
    conv, bounds = REV["conv"], REV["bounds"]
    sch = R["schema"].set_index("Rule")
    n_cells = int(xv["Countries with workbook value"].sum()); n_match = int(xv["Matched to an API year"].sum())
    t = tests or {}
    rows = [
        ("Data completeness and provenance", "Cell-level status of 2,496 analysis cells", "97.7% observed, 3 structural zeros, 54 imputed (2.2%)", "Section 3.1; Fig. 3a"),
        ("Schema validation (ingestion)", "Rules S1-S4: structure, type, logical range, coverage of 56 declared fields",
         f"S1 and S2 passed; S3 {int(sch.loc['S3','Failures'])} out-of-range values; S4 {int(sch.loc['S4','Failures'])} fields above the missing-data limit",
         "Section 3.7; Table S41"),
        ("Cross-validation against custodian API", f"Workbook values compared with the World Bank Indicators API for {len(xv)} indicators",
         f"{n_match} of {n_cells} cells ({100 * n_match / n_cells:.1f}%) matched a published value; reference year assigned to each matched cell",
         "Section 3.1; Tables S35-S36"),
        ("Imputation diagnostics", "Gelman-Rubin R-hat across 20 chains; logical-bound checks; delta-adjusted MNAR scenarios",
         f"R-hat < 1.1 for {int((conv['R-hat'] < 1.1).sum())} of {len(conv)} imputed variables (max {conv['R-hat'].max():.2f}); "
         f"doubling iterations changed β X₂ from {REV['mnar'].iloc[0, 1]:.3f} to {REV['iter100']['β X₂']:.3f}; "
         f"{int(bounds['Outside logical bounds'].sum())} of {int(bounds['Imputed values (20 × cells)'].sum())} imputed values outside "
         f"bounds (clipping left model (2) unchanged and moved β X₂ in model (6) from {REV['mnar'].iloc[0]['β X₂ (model 6)']:.3f} to {REV['mnar'].iloc[-1]['β X₂ (model 6)']:.3f}); MNAR scenarios moved β X₂ within {REV['mnar'].iloc[:, 1].min():.3f} to {REV['mnar'].iloc[:, 1].max():.3f}",
         "Section 3.1; Tables S37-S38"),
        ("Index robustness", "Three alternative weightings and aggregations", "ρ ≥ 0.990; largest rank shift 7", "Section 3.2; Table S9"),
        ("Internal validity", "Collinearity diagnostics, regularised and parsimonious models, alternative composites",
         f"Max VIF {coll['Max VIF'].max():.1f}; condition number ≤ {coll['Condition number'].max():.1f}; X₂ and governance retained in every elastic-net fit",
         "Section 3.5; Tables S32-S34, S39"),
        ("Software testing", "Unit and integration tests (pytest) with line coverage",
         (f"{t.get('passed','–')} of {t.get('n','–')} tests passed; {t.get('cov','–')}% line coverage of the analysis library" if t else "–"),
         "Repository tests/"),
        ("Error handling", "Structural failures raise SchemaError and stop the run; value problems are logged, not silently changed",
         "Four injected faults (duplicate country, missing field, out-of-range and non-numeric values) detected by tests", "Repository tests/"),
        ("Extensibility", "Add MCV1 to the child-health dimension through configuration only",
         f"{ext['configuration entries changed']} configuration entries, no analysis code changed; ρ = {ext['Spearman rho with main index']:.3f} with the main index (largest rank shift {ext['largest rank shift']})",
         "Section 3.7"),
        ("Reproducibility", "Clean-copy rerun compared with the original outputs", "All tables, figures and quoted numbers regenerated identically", "Section 3.7"),
        ("Usability with decision-makers", "Not assessed in this study", "Planned (think-aloud testing with ministry analysts)", "Section 4.7"),
    ]
    T["Table 6"] = ("Table 6", "System evaluation: criteria, methods and results",
                    pd.DataFrame(rows, columns=["Criterion", "Method", "Result", "Where reported"]),
                    "Note: ρ, Spearman rank correlation; VIF, variance inflation factor; MNAR, missing not at random; API, application programming interface.", False)
    c = coll.copy()
    for k in ["Max VIF", "Mean VIF", "Condition number"]:
        c[k] = c[k].map(lambda v: f"{v:.2f}")
    T["Table S32"] = ("Table S32", "Collinearity diagnostics for the six SDG3-PI specifications (means over 20 imputations)", c,
                      "Note: Condition number of the standardised design matrix with unit-length columns (Belsley et al.); values below 10 indicate weak dependencies and values above 30 strong dependencies.", False)
    u = REV["urban"].copy()
    for k in ["p urban", "Adj. R²", "p slum"]:
        if k in u:
            u[k] = u[k].map(lambda v: "–" if pd.isna(v) else f"{v:.3f}")
    u = u.fillna("–")
    uc = REV["urban_corr"]
    T["Table S33"] = ("Table S33", "Why is urban share negatively associated with SDG3-PI? Suppression and informal-settlement checks", u,
                      "Note: Pooled standardised OLS with HC3 errors (20 imputations). Bivariate correlations: " +
                      "; ".join(f"{k} = {v:.2f}" for k, v in uc.items()) +
                      ". Slum share = urban population living in slums (UN-Habitat via World Bank, 2022); four countries with an identical regional fill value were set to missing (n = 44).", False)
    rg = []
    for m in ["(2) + structural controls Z", "(6) + cultural constructs"]:
        df = REV["reg"][m].copy()
        for i, r in df.iterrows():
            rg.append({"Model": m, "Variable": i, "OLS β": _fmt(r["OLS β"], 3), "OLS p": _fmt(r["OLS p"], 3),
                       "Ridge β": _fmt(r["Ridge β"], 3), "Elastic net β": _fmt(r["Elastic net β"], 3),
                       "Selected by elastic net (% of imputations)": f"{r['Selected by elastic net (% of imputations)']:.0f}"})
    pt, pr2, pn = REV["reg"]["parsimonious"]
    for i, r in pt.iterrows():
        rg.append({"Model": f"Parsimonious OLS (adj. R² = {pr2:.3f})", "Variable": i, "OLS β": _fmt(r["beta"], 3),
                   "OLS p": _fmt(r["p"], 3), "Ridge β": "–", "Elastic net β": "–", "Selected by elastic net (% of imputations)": "–"})
    T["Table S34"] = ("Table S34", "Regularised and parsimonious specifications of the SDG3-PI model", pd.DataFrame(rg),
                      "Note: Ridge penalty chosen by leave-one-out cross-validation and elastic net by five-fold cross-validation over l1 ratios 0.1-1.0, both refitted in each of the 20 imputed datasets and averaged. All variables standardised.", True)
    T["Table S35"] = ("Table S35", "Reference years and cross-validation of workbook values against the World Bank Indicators API", xv,
                      "Note: A workbook value is matched when an API value for the same country lies within 5% or 1 unit (0.2 per 10,000 for workforce densities); the most recent such year is recorded as the cell's reference year. Unmatched cells were taken from another custodian release or a non-WDI source (for example JMP or UN DESA estimates). API accessed 23 December 2026.", True)
    yr = REV["years_ref"].copy()
    yr.insert(0, "Country", yr.index)
    yr = yr.reset_index(drop=True)
    for col in yr.columns[1:]:
        yr[col] = yr[col].map(lambda v: "–" if pd.isna(v) else str(int(v)))
    T["Table S36"] = ("Table S36", "Country-level reference years of 16 inputs (matched year, else latest API year)", yr,
                      "Note: – no API value. Codes as in Table S1.", True)
    cv = conv.copy()
    for col in [c for c in cv.columns if c not in ("Variable", "Imputed cells")]:
        cv[col] = cv[col].map(lambda v: f"{v:.3f}")
    T["Table S37"] = ("Table S37", "Convergence of the chained-equation imputation and logical-bound checks", cv,
                      f"Note: R-hat is the Gelman-Rubin potential scale reduction factor across 20 chains for the mean of the imputed cells (iterations 30, 40 and 50); values below 1.1 indicate convergence. With three checkpoints per chain the within-chain variance is estimated from few points, so values for variables with a single imputed cell are imprecise; re-imputing with 100 instead of 50 iterations gave β X₂ = {REV['iter100']['β X₂']:.3f} and β governance = {REV['iter100']['β governance']:.3f} in model (2) (main analysis −0.584 and 0.451). Bound checks in the second part of the table.", False)
    T["Table S37b"] = ("Table S37 (continued)", "Imputed values outside logical bounds or the observed range", bounds, "", False)
    mn = REV["mnar"].copy()
    for k in mn.columns[1:]:
        mn[k] = mn[k].map(lambda v: f"{v:.3f}")
    T["Table S38"] = ("Table S38", "Sensitivity of key estimates to data missing not at random (delta adjustment)", mn,
                      "Note: Imputed cells shifted by δ standard deviations of the observed values towards worse (δ < 0) or better (δ > 0) conditions; worse = direction negatively correlated with observed SDG3-PI. Mediation entries are point estimates averaged over imputations.", True)
    ma, alt, b_eq, p_eq = REV["meas"]
    m1 = ma.copy()
    for k in m1.columns[2:]:
        m1[k] = m1[k].map(lambda v: f"{v:.3f}" if isinstance(v, float) else v)
    T["Table S39"] = ("Table S39", "Measurement agreement of composite constructs: principal-component versus equal-weight versions and alternative definitions", m1,
                      f"Note: Using the equal-weight version of X₂ in model (2) gives β = {b_eq:.3f} (p = {p_eq:.3f}). Alternative definitions in the second part of the table.", False)
    a1 = alt.copy()
    for k in ["r", "Spearman ρ"]:
        a1[k] = a1[k].map(lambda v: f"{v:.3f}")
    T["Table S39b"] = ("Table S39 (continued)", "Agreement between alternative definitions of the same construct", a1, "", False)
    ts, tm, ti = REV["temporal"]
    ts = ts.copy()
    for k in ts.columns[2:]:
        ts[k] = ts[k].map(lambda v: "–" if pd.isna(v) else f"{v:.3f}")
    T["Table S40"] = ("Table S40", "Sensitivity of the main estimates to the temporal dispersion of inputs", ts,
                      f"Note: Data age = 2024 minus the mean reference year of five survey-based inputs (skilled birth attendance, stunting, family-planning demand satisfied, poverty and child marriage); r with SDG3-PI = {ti['r(data age, SDG3-PI)']:.2f}. Excluded countries ({ti['countries with any survey input before cutoff']}): {ti['names']}. Mediation point estimates (all countries / excluding): a₂₂ {tm.iloc[0]['a₂₂']:.3f} / {tm.iloc[1]['a₂₂']:.3f}; b₂ {tm.iloc[0]['b₂']:.3f} / {tm.iloc[1]['b₂']:.3f}; IE₂ {tm.iloc[0]['IE₂']:.3f} / {tm.iloc[1]['IE₂']:.3f}; c′₂ {tm.iloc[0]['c′₂']:.3f} / {tm.iloc[1]['c′₂']:.3f}.", True)
    from .schema import data_dictionary
    T["Table S41"] = ("Table S41", "Schema validation report (rules S1-S4) and data dictionary of declared fields",
                      R["schema"], "Note: The data dictionary (unit, bounds, custodian and reference period of all 56 declared fields) is in the second part of the table and in data/data_dictionary.csv.", True)
    dd = data_dictionary().fillna("–")
    T["Table S41b"] = ("Table S41 (continued)", "Data dictionary: declared fields, units, bounds, custodians and reference periods", dd, "", True)
    T["Table S42"] = ("Table S42", "GATHER checklist (Guidelines for Accurate and Transparent Health Estimates Reporting)",
                      pd.DataFrame(GATHER, columns=["Section", "Item", "Checklist item", "Where reported"]),
                      "Note: Checklist from Stevens et al. (2016).", False)
    T["Table S43"] = ("Table S43", "How the pipeline differs from established SDG monitoring products",
                      pd.DataFrame(COMPARE, columns=["Feature", "SDG Index and Dashboards", "GBD health-related SDG estimates", "This pipeline"]),
                      "Note: Summary of published documentation; the products serve different purposes and the comparison concerns design features, not quality.", True)
    return T


def run_all(R, data_dir):
    """Run every revision analysis on the cached results and the API extracts in data/."""
    from pathlib import Path
    data_dir = Path(data_dir)
    REV = {"coll": collinearity(R)}
    REV["xval"], REV["years_match"], REV["years_latest"] = api_cross_validation(
        R, [data_dir / "wdi_series_batch1.csv", data_dir / "wdi_series_batch2.csv"])
    w = read_wdi(data_dir / "wdi_latest_survey_indicators.txt")
    w["country"] = w.iso3.map({v: k for k, v in ISO3.items()})
    sl = w[w.series == "EN.POP.SLUM.UR.ZS"].set_index("country")["value"]
    sl[sl.round(4) == 48.6859] = np.nan      # identical regional fill value (Eritrea, Mauritius, Seychelles, Somalia)
    REV["slum"] = sl
    REV["urban"], REV["urban_corr"] = urban_investigation(R, slum=sl)
    REV["reg"] = regularised(R)
    REV["years_ref"] = REV["years_match"].combine_first(REV["years_latest"])
    REV["temporal"] = temporal_sensitivity(R, REV["years_ref"])
    REV["ext"] = extensibility_demo(R)
    REV["conv"], REV["bounds"], Bs = imputation_diagnostics(R)
    REV["mnar"] = mnar_delta(R, Bs)
    C = R["C"]
    mi100 = [constructs_from(B, C["spec"]) for B in impute_all(C["base"], C["cols"], max_iter=100)]
    t, _, _ = core.pool(mi100, "Y", core.CORE + core.ZS)
    REV["iter100"] = {"β X₂": float(t.loc["X2", "beta"]), "β governance": float(t.loc["GOV", "beta"]),
                      "β urban": float(t.loc["URBAN", "beta"])}
    REV["meas"] = measurement_agreement(R)
    return REV
