#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Table S37

Added in version 1.2.0 (revision). Inputs: cached results and revision analyses (outputs/cache/revision.pkl).
Run: python scripts/tables/table_S37_imputation_diagnostics.py   (from the repository root)
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from _bootstrap import load_results, load_revision, save_table  # noqa: E402
from sdg3_nested_geography import revision  # noqa: E402

KEYS = ['Table S37', 'Table S37b']


def build(R, REV, tests):
    T = revision.revision_tables(R, REV, tests)
    return [T[k] for k in KEYS]


def main():
    R = load_results(); REV, tests = load_revision()
    return [save_table(t) for t in build(R, REV, tests)]


if __name__ == "__main__":
    main()
