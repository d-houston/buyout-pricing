"""Mortality, curves and the public-data parsers."""

import numpy as np
import pandas as pd
import pytest

from buyout.assumptions import Curves, Mortality
from buyout.config import MAX_AGE, Basis
from buyout.data import extend_to_max_age, read_ons_monthly_series

DATE = pd.Timestamp("2026-12-01")
NO_ADJUSTMENT = Basis(mortality_scale=1.0, improvement_rate=0.0)


@pytest.fixture(scope="module")
def mortality():
    return Mortality.from_csv()


def test_mortality_table_covers_every_age_and_ends_at_certain_death(mortality):
    for sex in "MF":
        q = mortality.qx[sex]
        assert len(q) == MAX_AGE + 1
        assert ((q > 0) & (q <= 1)).all()
        assert q[-1] == 1.0
        assert (np.diff(q[30:]) > 0).all()  # death rates rise with age after 30


def test_period_life_expectancy_matches_ons(mortality):
    # ONS 2022-24 national life table: about 18.7 (men) and 21.2 (women) at 65
    assert mortality.life_expectancy("M", 65, 2023.5, NO_ADJUSTMENT) == pytest.approx(18.7, abs=0.1)
    assert mortality.life_expectancy("F", 65, 2023.5, NO_ADJUSTMENT) == pytest.approx(21.2, abs=0.1)


def test_lighter_mortality_and_improvements_mean_longer_lives(mortality):
    base = mortality.life_expectancy("M", 65, 2027, Basis())
    assert mortality.life_expectancy("M", 65, 2027, Basis(mortality_scale=0.8)) > base
    assert mortality.life_expectancy("M", 65, 2027, Basis(improvement_rate=0.02)) > base


def test_survival_starts_at_one_and_never_rises(mortality):
    alive = mortality.survival(["M", "F"], [70.3, 85.9], 2027, 60, Basis())
    assert (alive[:, 0] == 1).all()
    assert (np.diff(alive, axis=1) <= 0).all()


def test_extension_beyond_100_is_smooth_and_reaches_one():
    ages = np.arange(0, 101)
    table = pd.DataFrame({"age": ages,
                          "male_qx": 1 - np.exp(-0.00005 * np.exp(0.1 * ages)),
                          "female_qx": 1 - np.exp(-0.00004 * np.exp(0.1 * ages))})
    extended = extend_to_max_age(table)
    assert extended["age"].tolist() == list(range(MAX_AGE + 1))
    assert extended["male_qx"].iloc[-1] == 1.0
    # a perfect Gompertz table should be continued almost exactly
    expected = 1 - np.exp(-0.00005 * np.exp(0.1 * 110))
    assert extended.loc[extended["age"] == 110, "male_qx"].item() == pytest.approx(expected, rel=1e-6)


def test_flat_curve_discount_factor_is_continuously_compounded():
    curves = Curves.flat(DATE, nominal=0.04)
    assert curves.discount_factor(10, Basis()) == pytest.approx(np.exp(-0.4))
    assert curves.discount_factor(10, Basis(discount_margin=0.01)) == pytest.approx(np.exp(-0.5))


def test_cpi_is_rpi_less_the_gap_until_reform_then_less_the_smaller_gap():
    curves = Curves.flat(DATE, inflation=0.03)
    rpi = curves.rpi_forward(10, Basis())
    cpi = curves.cpi_forward(10, Basis(rpi_cpi_gap=0.01, rpi_cpi_gap_after_reform=0.0))
    assert rpi == pytest.approx(np.full(10, np.exp(0.03) - 1))
    assert cpi[:3] == pytest.approx(rpi[:3] - 0.01)   # Dec 2027-29: before Feb 2030
    assert cpi[3:] == pytest.approx(rpi[3:])          # from Dec 2030


def test_ons_series_reader_keeps_only_monthly_rows(tmp_path):
    csv = tmp_path / "cpi.csv"
    csv.write_text('"Title","CPI"\n"CDID","D7G7"\n"2025","3.4"\n"2025 Q3","3.8"\n'
                   '"2025 SEP","3.8"\n"2025 OCT","3.6"\n')
    series = read_ons_monthly_series(csv)
    assert list(series.index) == [pd.Timestamp("2025-09-01"), pd.Timestamp("2025-10-01")]
    assert series.tolist() == pytest.approx([0.038, 0.036])
