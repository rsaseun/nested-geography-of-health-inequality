import pickle
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
DATA = ROOT / "data" / "Study_Data_Sources_updated_v1.xlsx"
CACHE = ROOT / "outputs" / "cache" / "results.pkl"


@pytest.fixture(scope="session")
def R():
    """Cached results of the full run (created by scripts/00_run_analysis.py); stages 1-3 are run if absent."""
    from sdg3_nested_geography import core
    if CACHE.exists():
        return pickle.load(open(CACHE, "rb"))
    d, orig, screen, cmap = core.stage1_clean(DATA)
    D = core.stage2_index(d)[0]
    return dict(d=d, orig=orig, D=D, C=core.stage3_constructs(d, D))


@pytest.fixture(scope="session")
def stage1():
    from sdg3_nested_geography import core
    return core.stage1_clean(DATA)
