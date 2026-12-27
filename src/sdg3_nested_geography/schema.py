# -*- coding: utf-8 -*-
"""
Schema validation and metadata governance for the ingestion layer (added in version 1.2.0).

Every workbook field used by the pipeline is declared here with its type, unit, logical bounds, maximum number
of missing countries and custodian.  `validate_workbook()` runs four families of rules before any analysis:

  S1  structure   required columns present, country identifiers unique, expected country set
  S2  type        every declared field is numeric after coercion (non-numeric cells are reported, not dropped)
  S3  range       values inside logical bounds (e.g. 0-100 for percentages, -2.5 to +2.5 for WGI estimates)
  S4  coverage    missing countries per field not above the declared maximum (10, as for the imputation model)

Structural failures (S1, or a declared field missing) raise `SchemaError` and stop the run, because no later step
can repair them.  Type, range and coverage problems are logged as rows of the validation report with the action
taken, so that the run is auditable rather than silently "cleaned".
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

import numpy as np
import pandas as pd


class SchemaError(ValueError):
    """Raised when the input cannot be analysed (missing columns, duplicated or unexpected countries)."""


@dataclass(frozen=True)
class Field:
    code: str
    unit: str
    lo: Optional[float] = None
    hi: Optional[float] = None
    max_missing: int = 10
    custodian: str = ""
    reference: str = ""          # reference period of the custodian release used
    notes: str = ""


PCT = "%"
# fmt: off
FIELDS = [
    Field("MMR", "per 100,000 live births", 0, 3000, 10, "WHO/UNICEF/UNFPA/World Bank/UN DESA (MMEIG)", "2023 (2025 release)"),
    Field("SBA", PCT, 0, 100, 0, "UNICEF/WHO joint database (DHS, MICS)", "survey year varies (see Table S35)"),
    Field("ABR", "per 1,000 women 15-19", 0, 300, 10, "UN DESA World Population Prospects", "2023-2024 estimates"),
    Field("FP", PCT, 0, 100, 10, "UN DESA / UNFPA (DHS, MICS)", "survey year varies (see Table S35)"),
    Field("U5MR", "per 1,000 live births", 0, 400, 10, "UN IGME", "2024 (2025 report)"),
    Field("NMR", "per 1,000 live births", 0, 100, 10, "UN IGME", "2024 (2025 report)"),
    Field("DTP3", PCT, 0, 100, 0, "WHO/UNICEF WUENIC", "2024 (2025 revision)"),
    Field("STUNT", PCT, 0, 100, 0, "UNICEF/WHO/World Bank JME", "survey year varies (see Table S35)"),
    Field("HIV", "per 1,000 uninfected", 0, 50, 10, "UNAIDS", "2023-2024 estimates"),
    Field("TB", "per 100,000", 0, 2000, 10, "WHO Global TB Report", "2023"),
    Field("MAL_INC", "per 1,000 at risk", 0, 1000, 10, "WHO World Malaria Report 2024", "2023"),
    Field("MAL_MORT", "per 100,000", 0, 500, 10, "WHO World Malaria Report 2024", "2023"),
    Field("SCI", "index 0-100", 0, 100, 10, "WHO/World Bank UHC monitoring", "2021"),
    Field("OOP", PCT, 0, 100, 2, "WHO Global Health Expenditure Database", "2021-2022"),
    Field("WATER_B", PCT, 0, 100, 0, "WHO/UNICEF JMP", "2022"),
    Field("SAN_SM", PCT, 0, 100, 10, "WHO/UNICEF JMP", "2022"),
    Field("CLEANFUEL", PCT, 0, 100, 0, "WHO Household Energy Database / Tracking SDG 7", "2022"),
    Field("PM25", "µg/m³", 0, 200, 10, "WHO / GBD via WDI", "2019-2020"),
    Field("TREELOSS", PCT, 0, 100, 2, "Global Forest Watch", "2000-2025 cumulative"),
    Field("TEMPANOM", "°C", -3, 5, 10, "Our World in Data (Copernicus ERA5)", "recent annual"),
    Field("SPEI", "index", -5, 5, 10, "World Bank CCKP", "recent annual"),
    Field("ND_E", "score 0-1", 0, 1, 10, "ND-GAIN", "latest release (2022 data)"),
    Field("ND_S", "score 0-1", 0, 1, 10, "ND-GAIN", "latest release (2022 data)"),
    Field("ND_AC", "score 0-1", 0, 1, 10, "ND-GAIN", "latest release (2022 data)"),
    Field("CH_E", "band 0-100", 0, 100, 10, "World Bank CHRI", "2024 release"),
    Field("CH_S", "band 0-100", 0, 100, 10, "World Bank CHRI", "2024 release"),
    Field("CH_AC", "band 0-100", 0, 100, 10, "World Bank CHRI", "2024 release"),
    Field("CMNN_DALY", "DALYs per 100,000", 0, 200000, 10, "IHME GBD", "2021"),
    Field("WASH_DEATHS", "deaths (count)", 0, None, 10, "WHO GHO (SDG 3.9.2)", "2019"),
    Field("GDPPC", "int$ PPP", 0, None, 10, "IMF WEO (via Worldometer)", "2025 estimate"),
    Field("POV", PCT, 0, 100, 10, "World Bank PIP", "survey year varies (see Table S35)"),
    Field("POU_A", PCT, 0, 100, 10, "FAO", "2021-2023 average"),
    Field("URBAN", PCT, 0, 100, 0, "UN WPP / WDI", "2023-2024"),
    Field("POP_M", "millions", 0, None, 10, "UN WPP", "2024"),
    Field("FSCH", "years", 0, 20, 10, "UNDP HDR 2025", "2023"),
    Field("FLFP", PCT, 0, 100, 2, "ILO modelled estimates", "2023-2024"),
    Field("AGEDEP", PCT, 0, 150, 2, "UN WPP", "2023-2024"),
    Field("GOVEFF", "WGI estimate", -2.5, 2.5, 10, "Worldwide Governance Indicators", "2023"),
    Field("POLSTAB", "WGI estimate", -2.5, 2.5, 10, "Worldwide Governance Indicators", "2023"),
    Field("CORRUPT", "WGI estimate", -2.5, 2.5, 10, "Worldwide Governance Indicators", "2023"),
    Field("HEPC", "current US$", 0, None, 10, "WHO GHED / WDI", "2021-2022"),
    Field("PHYS", "per 10,000", 0, 200, 10, "WHO NHWA / WDI", "2022-2023 (see Table S35)"),
    Field("NURSE", "per 10,000", 0, 300, 10, "WHO NHWA / WDI", "2022-2023 (see Table S35)"),
    Field("SIGI", "score 0-100", 0, 100, 10, "OECD SIGI", "2023"),
    Field("DHSDEC", PCT, 0, 100, 10, "DHS (via World Bank Gender Data Portal)", "survey year varies"),
    Field("SDG561", PCT, 0, 100, 10, "UNFPA (DHS)", "survey year varies"),
    Field("CHILDMAR", PCT, 0, 100, 10, "UNICEF (DHS, MICS)", "survey year varies (see Table S35)"),
    Field("TRUST", "index", None, None, 10, "Afrobarometer", "Round 9 (2021-2023)"),
    Field("EXCL_EPR", "% of population", 0, 100, 10, "Ethnic Power Relations", "2021"),
    Field("EXCL_VDEM", "index", None, None, 10, "V-Dem", "2023-2024"),
    Field("ETHFRAC", "index 0-1", 0, 1, 10, "HIEF", "2013 (last year of series)"),
    Field("VACCONF", PCT, 0, 100, 10, "Wellcome Global Monitor", "2018"),
    Field("TRUSTDOC", PCT, 0, 100, 10, "Wellcome Global Monitor / Ipsos", "2018-2023"),
    Field("RELIG", "index", None, None, 10, "Pew Research Center", "2025 report"),
    Field("KINSHIP", "index", None, None, 10, "Giuliano and Nunn (2018)", "ancestral (time-invariant)"),
    Field("WATERCOLL", PCT, 0, 100, 10, "WHO/UNICEF JMP", "2022 (2023 report)"),
]
# fmt: on
FIELD = {f.code: f for f in FIELDS}


def validate_workbook(d: pd.DataFrame, expected_countries=None) -> pd.DataFrame:
    """Run rules S1-S4 on the coded country-by-field frame (after column mapping). Returns the validation report.

    Raises SchemaError on structural failures."""
    rows = []

    def log(rule, check, n_checked, n_fail, detail, action):
        rows.append({"Rule": rule, "Check": check, "Cells or items checked": n_checked, "Failures": n_fail,
                     "Detail": detail, "Action": action})

    # S1 structure
    if d.index.duplicated().any():
        dup = sorted(set(d.index[d.index.duplicated()]))
        raise SchemaError(f"duplicated country identifiers: {dup}")
    missing_cols = [f.code for f in FIELDS if f.code not in d.columns]
    if missing_cols:
        raise SchemaError(f"declared fields missing from the input: {missing_cols}")
    log("S1", "Declared fields present", len(FIELDS), 0, "", "Run continues")
    if expected_countries is not None:
        extra = sorted(set(d.index) - set(expected_countries))
        absent = sorted(set(expected_countries) - set(d.index))
        if absent:
            raise SchemaError(f"expected countries absent: {absent}")
        log("S1", "Country set equals the declared sample", len(expected_countries), len(extra),
            ", ".join(extra), "Extra rows excluded" if extra else "Run continues")
    # S2 type
    n_bad = 0
    for f in FIELDS:
        col = d[f.code]
        bad = col.notna() & pd.to_numeric(col, errors="coerce").isna()
        n_bad += int(bad.sum())
    log("S2", "Numeric after coercion", int(d[[f.code for f in FIELDS]].notna().sum().sum()), n_bad, "",
        "Non-numeric cells set to missing and reported" if n_bad else "None needed")
    # S3 range
    n_cells, fails = 0, []
    for f in FIELDS:
        x = pd.to_numeric(d[f.code], errors="coerce")
        n_cells += int(x.notna().sum())
        lo = -np.inf if f.lo is None else f.lo
        hi = np.inf if f.hi is None else f.hi
        out = x[(x < lo) | (x > hi)]
        fails += [f"{f.code}: {c} = {v:g}" for c, v in out.items()]
    log("S3", "Values inside logical bounds", n_cells, len(fails), "; ".join(fails[:10]),
        "Flagged for correction at source" if fails else "None needed")
    # S4 coverage
    over = []
    for f in FIELDS:
        nmiss = int(pd.to_numeric(d[f.code], errors="coerce").isna().sum())
        if nmiss > f.max_missing:
            over.append(f"{f.code}: {nmiss} missing (max {f.max_missing})")
    log("S4", "Missing countries within declared maximum", len(FIELDS), len(over), "; ".join(over),
        "Reported; gaps above the limit block the run only if the field enters the index" if over else "None needed")
    return pd.DataFrame(rows)


def data_dictionary() -> pd.DataFrame:
    """Machine-readable metadata for every declared field (exported as data/data_dictionary.csv)."""
    return pd.DataFrame([{"Code": f.code, "Unit": f.unit, "Lower bound": f.lo, "Upper bound": f.hi,
                          "Max missing": f.max_missing, "Custodian": f.custodian, "Reference period": f.reference}
                         for f in FIELDS])
