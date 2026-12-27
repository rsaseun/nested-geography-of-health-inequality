"""Unit and integration tests for the pipeline (run: python -m pytest -q --cov=sdg3_nested_geography)."""
import numpy as np
import pandas as pd
import pytest

from sdg3_nested_geography import core, revision, schema


# ---------------------------------------------------------------- ingestion and schema validation (module 1)
def test_workbook_passes_structural_rules(stage1):
    d, orig, screen, cmap = stage1
    countries = list(core.AFE) + [c for c in sum(core.AU.values(), []) if c not in core.AFE]
    rep = schema.validate_workbook(orig, expected_countries=countries)
    assert set(rep.Rule) == {"S1", "S2", "S3", "S4"}
    assert len(d) == 48 and "Djibouti" not in d.index


def test_schema_rejects_duplicated_country(stage1):
    orig = stage1[1]
    bad = pd.concat([orig, orig.iloc[[0]]])
    with pytest.raises(schema.SchemaError):
        schema.validate_workbook(bad)


def test_schema_rejects_missing_field(stage1):
    with pytest.raises(schema.SchemaError):
        schema.validate_workbook(stage1[1].drop(columns=["MMR"]))


def test_schema_flags_out_of_range_and_non_numeric(stage1):
    bad = stage1[1].copy().astype(object)
    bad.loc["Kenya", "SBA"] = 140.0
    bad.loc["Ghana", "DTP3"] = "n/a"
    rep = schema.validate_workbook(bad).set_index("Rule")
    assert rep.loc["S3", "Failures"] >= 1 and "SBA: Kenya" in rep.loc["S3", "Detail"]
    assert rep.loc["S2", "Failures"] >= 1


def test_schema_rejects_absent_country(stage1):
    with pytest.raises(schema.SchemaError):
        schema.validate_workbook(stage1[1].drop(index="Kenya"), expected_countries=list(stage1[1].index))


def test_structural_zeros_and_exclusions(stage1):
    d = stage1[0]
    assert (d.loc[["Lesotho", "Mauritius", "Seychelles"], "MAL_INC"] == 0).all()


# ---------------------------------------------------------------- index engine (module 4)
def test_scores_bounded_and_oriented(R):
    D = R["D"]
    for dim in core.DIMS:
        assert D[dim].dropna().between(0, 100).all()
    assert D["SDG3-PI"].between(0, 100).all()


def test_geometric_mean_limits_compensation(R):
    D = R["D"]
    assert (D["SDG3-PI"] <= D["SDG3-PI (arithmetic)"] + 1e-9).all()


def test_index_is_deterministic(stage1):
    a = core.stage2_index(stage1[0])[0]
    b = core.stage2_index(stage1[0])[0]
    pd.testing.assert_frame_equal(a, b)


def test_goalpost_formula_monotone(stage1):
    d = stage1[0]
    _, norm, steps, *_ = core.stage2_index(d)
    for v, sgn in core.DIRECTION.items():
        x, s = d[v], norm[v]
        ok = x.notna() & s.between(0.01, 99.99)
        if ok.sum() > 5:
            rho = pd.Series(x[ok]).corr(pd.Series(s[ok]), method="spearman")
            assert rho * sgn > 0.99


# ---------------------------------------------------------------- imputation (module 3)
def test_imputation_never_overwrites_observed(R):
    C = R["C"]
    Bs = revision.impute_all(C["base"], C["cols"], m=2)
    obs = C["base"][C["cols"]].notna()
    for B in Bs:
        assert np.allclose(B[C["cols"]].where(obs).fillna(0), C["base"][C["cols"]].where(obs).fillna(0))


def test_constructs_rebuild_matches_pipeline(R):
    C = R["C"]
    B0 = revision.impute_all(C["base"], C["cols"], m=1)[0]
    rebuilt = revision.constructs_from(B0, C["spec"])
    for v in ["X2", "GOV", "C_A", "M1", "M2", "Y"]:
        assert np.allclose(rebuilt[v], C["mi"][0][v])


# ---------------------------------------------------------------- inequality (module 5)
def test_theil_decomposition_identity():
    rng = np.random.default_rng(1)
    x, w = rng.lognormal(size=60), rng.integers(1, 50, size=60).astype(float)
    g = np.repeat(np.array(["a", "b", "c"]), 20)
    total, between = core.theil_between(x, w, g)
    within = sum((w[g == k] * x[g == k]).sum() / (w * x).sum() * core.wtheil(x[g == k], w[g == k])[0] for k in "abc")
    assert np.isclose(total, between + within)


def test_gini_extremes():
    assert np.isclose(core.wgini(np.ones(10), np.ones(10)), 0.0)
    assert core.wgini(np.r_[np.zeros(9), 1.0], np.ones(10)) > 0.85


# ---------------------------------------------------------------- regression and mediation (modules 7-8)
def test_rubin_pooling_identical_datasets(R):
    df = R["C"]["mi"][0]
    single, _, _ = core.pool([df], "Y", ["X2", "GOV"])
    pooled, _, _ = core.pool([df] * 5, "Y", ["X2", "GOV"])
    assert np.allclose(single["beta"], pooled["beta"])
    assert np.allclose(single["se"], pooled["se"])


def test_mediation_decomposition_identity(R):
    df = core._z(R["C"]["mi"][0][["X1", "X2", "M1", "M2", "Y"] + core.ZMED])
    e = core._effects(core._system(df))
    assert np.isclose(e["X₂ total association"], e["X₂ direct association (c′₂)"] + e["X₂ total indirect association"])


def test_capacity_mediator_contains_no_outcome(R):
    """M2 must not be built from any SDG3-PI component (circularity guard)."""
    assert np.allclose(R["C"]["mi"][0]["M2"], R["C"]["mi"][0]["lnHW"])


# ---------------------------------------------------------------- provenance, extensibility
def test_wdi_parser(tmp_path):
    p = tmp_path / "w.txt"
    p.write_text("STA.BRTC.ZS KEN 2016 70.2|MED.PHYS.ZS KEN 2023 0.289|")
    w = revision.read_wdi(p)
    assert list(w.series) == ["SH.STA.BRTC.ZS", "SH.MED.PHYS.ZS"] and w.year.tolist() == [2016, 2023]


def test_extensibility_through_configuration(R):
    out = revision.extensibility_demo(R)
    assert out["analysis code changed"] == 0 and out["Spearman rho with main index"] > 0.95
    assert "MCV1" not in core.DIRECTION          # configuration restored


# ---------------------------------------------------------------- analytic modules on the real data (integration)
def test_inequality_module(R):
    ineq, comp, au, reg = core.stage4_inequality(R["d"], R["D"])
    assert len(ineq) == 15
    gini = [c for c in ineq.columns if "Gini" in str(c)][0]
    assert ineq[gini].notna().all() and ineq[gini].between(0, 1).all()


def test_spatial_module_small_reference(R):
    SP = core.stage5_spatial(R["C"]["K0"], R["D"], n_ref=5)
    m = SP["moran"].set_index("Variable")
    assert -1 < m.loc["SDG3-PI", "Moran's I"] < 1 and SP["k"] >= 2


def test_mediation_bootstrap_runs(R):
    rng = np.random.default_rng(0)
    out = core._run_mediation(R["C"]["mi"][:2], rng, B=5)
    assert {"IE₂ capacity pathway", "X₂ total association"} <= set(out.Effect)


def test_hbm_module(R):
    H = core.stage8_hbm(R["C"]["mi"][:3], R["d"])
    assert set(H.Type) == {"Uptake", "Mortality"}


def test_collinearity_and_regularisation(R):
    c = revision.collinearity(R)
    assert (c["Max VIF"] >= 1).all() and (c["Condition number"] >= 1).all()
    reg = revision.regularised(R, models=("(2) + structural controls Z",))
    assert reg["(2) + structural controls Z"]["Selected by elastic net (% of imputations)"].between(0, 100).all()


def test_api_cross_validation_and_temporal(R):
    from conftest import ROOT
    xv, ym, yl = revision.api_cross_validation(R, [ROOT / "data" / "wdi_series_batch1.csv", ROOT / "data" / "wdi_series_batch2.csv"])
    assert (xv["Matched to an API year"] <= xv["Countries with workbook value"]).all()
    ts, tm, info = revision.temporal_sensitivity(R, ym.combine_first(yl))
    assert len(ts) == 3 and info["countries with any survey input before cutoff"] >= 0


def test_urban_investigation(R):
    u, corr = revision.urban_investigation(R)
    assert len(u) == 4 and -1 <= corr["r(urban, X₂)"] <= 1


def test_revision_tables_from_cache(R):
    import pickle
    from conftest import ROOT
    p = ROOT / "outputs" / "cache" / "revision.pkl"
    if not p.exists():
        pytest.skip("revision cache not built")
    REV = pickle.load(open(p, "rb"))
    T = revision.revision_tables(R, REV, {"n": 1, "passed": 1, "cov": 1})
    assert "Table 6" in T and all(len(t[2]) > 0 for t in T.values())
