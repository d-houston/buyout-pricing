"""The tranche split and GMP @ GMP age used to build the sample data."""

import numpy as np
import pandas as pd
import pytest

from buyout.config import TRANCHES
from buyout.sample import (
    add_gmp_at_gmp_age,
    add_tranches,
    fixed_revaluation_rate,
    full_years_between,
    post88_gmp_increases,
)

T = pd.Timestamp


def member(joined, left, pension=12_000.0, **changes):
    record = {"member_id": "X", "sex": "M", "status": "pensioner", "date_of_birth": T("1955-01-01"),
              "date_joined": T(joined), "date_left": T(left), "annual_pension": pension}
    record.update(changes)
    return record


def test_tranches_follow_service_in_each_period_and_add_up():
    df = pd.DataFrame([member("2006-04-06", "2016-04-06"),     # all after 2005
                       member("1975-01-01", "2010-01-01")])    # every period
    out = add_tranches(df, gmp_share=0.4)
    assert out.loc[0, TRANCHES].tolist() == pytest.approx([0, 0, 0, 0, 12_000])
    assert out.loc[1, TRANCHES].gt(0).all()
    assert out[TRANCHES].sum(axis=1).tolist() == pytest.approx(out["annual_pension"].tolist())


def test_fixed_revaluation_rate_depends_on_leaving_date():
    assert fixed_revaluation_rate(T("1990-01-01")) == 0.075
    assert fixed_revaluation_rate(T("2018-06-01")) == 0.035


def test_full_years_between():
    assert full_years_between(T("2020-06-15"), T("2025-06-14")) == 4
    assert full_years_between(T("2020-06-15"), T("2025-06-15")) == 5
    assert full_years_between(T("2025-06-15"), T("2020-06-15")) == 0


def test_post88_gmp_increase_uses_september_rpi_then_cpi_capped_at_3pc():
    history = pd.DataFrame({
        "month": pd.to_datetime(["2009-09-01", "2010-09-01", "2023-09-01"]),
        "rpi": [-0.014, 0.046, 0.089], "cpi": [0.011, 0.031, 0.067], "cpih": [0.0, 0.0, 0.0],
    })
    increases = post88_gmp_increases(history)
    assert increases[2010] == 0.0      # April 2010: RPI (negative), floored at 0
    assert increases[2011] == 0.03     # April 2011: CPI 3.1%, capped at 3%
    assert increases[2024] == 0.03


def test_gmp_at_gmp_age_is_revalued_and_only_paid_from_gmp_age():
    history = pd.DataFrame({"month": pd.to_datetime(["2024-09-01", "2025-09-01"]),
                            "rpi": [0.03, 0.04], "cpi": [0.017, 0.038], "cpih": [0.0, 0.0]})
    young = member("1985-01-01", "2020-01-01", 1_000.0, date_of_birth=T("1965-01-01"),
                   pre88_gmp=0.0, post88_gmp=1_000.0, pre97_excess=0.0, post97_excess=0.0, post05_excess=0.0)
    out = add_gmp_at_gmp_age(pd.DataFrame([young]), history, as_at=T("2026-12-01"))
    # Left 2020 (3.5% fixed rate), GMP age 65 in 2030: 10 full years of revaluation
    assert out.loc[0, "post88_gmp_at_gmp_age"] == pytest.approx(round(1_000 * 1.035 ** 10, 2))
    assert out.loc[0, "post88_gmp"] == 1_000.0   # not yet at GMP age: unchanged
    assert out.loc[0, "pre88_gmp_at_gmp_age"] == 0.0  # no pre-88 GMP, but the column is filled
