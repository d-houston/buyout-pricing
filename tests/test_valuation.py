"""The valuation engine, checked against results that can be worked out by hand."""

from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from buyout.assumptions import Curves, Mortality, decimal_year
from buyout.config import INCREASES, MAX_AGE, TRANCHES, Basis, Increase
from buyout.pricing import duration, price, run_sensitivities
from buyout.valuation import increase_index, projected_payments, select_pensioners, value_pensioners

DATE = pd.Timestamp("2026-12-01")
CURVES = Curves.flat(DATE, nominal=0.045, inflation=0.03)
T = pd.Timestamp


@pytest.fixture(scope="module")
def mortality():
    return Mortality.from_csv()


def pensioner(**changes) -> dict:
    record = {
        "member_id": "P1", "sex": "M", "status": "pensioner",
        "date_of_birth": T("1950-06-15"), "date_joined": T("1980-01-01"),
        "date_left": T("2015-06-15"), "date_retired": T("2015-06-15"),
        "annual_pension": 10_000.0,
        "pre88_gmp": 0.0, "post88_gmp": 0.0, "pre97_excess": 10_000.0,
        "post97_excess": 0.0, "post05_excess": 0.0,
        "pre88_gmp_at_gmp_age": np.nan, "post88_gmp_at_gmp_age": np.nan,
    }
    record.update(changes)
    return record


def frame(*records) -> pd.DataFrame:
    return pd.DataFrame(list(records))


def test_with_no_deaths_until_120_the_value_is_a_simple_annuity_certain(mortality):
    # Nobody dies before 120 and no spouse: value = sum of discounted payments
    basis = Basis(mortality_scale=0.0, married_male=0.0)
    flat = {t: Increase(fixed=0.0) for t in TRANCHES}
    member = pensioner()
    age = (DATE - member["date_of_birth"]).days / 365.25
    # qx = 1 at age 120 means death between 120 and 121: full payments until
    # that year, then half a year's payment (mid-year death on average)
    last_year = MAX_AGE - int(np.floor(age))
    expected = sum(10_000 * np.exp(-0.045 * (k + 0.5)) * (1.0 if k < last_year else 0.5)
                   for k in range(last_year + 1))
    result = value_pensioners(frame(member), basis, mortality, CURVES, flat)
    assert result.total == pytest.approx(expected, rel=1e-9)


def test_engine_matches_a_plain_year_by_year_loop(mortality):
    basis = Basis()
    member = pensioner(sex="F", pre97_excess=6_000.0, post97_excess=4_000.0)
    result = value_pensioners(frame(member), basis, mortality, CURVES)

    year = decimal_year(DATE)
    age = (DATE - member["date_of_birth"]).days / 365.25
    spouse_age = age + basis.spouse_age_gap

    def q(sex, a, k):
        i = min(int(np.floor(a + k)), MAX_AGE)
        if i >= MAX_AGE:
            return 1.0
        improvement = (1 - basis.improvement_rate) ** max(year + k - basis.mortality_base_year, 0)
        return min(basis.mortality_scale * mortality.qx[sex][i] * improvement, 1.0)

    index = {t: increase_index(INCREASES[t], CURVES, basis) for t in TRANCHES}
    alive, spouse_alive, value = 1.0, 1.0, 0.0
    for k in range(MAX_AGE + 1):
        alive_next = alive * (1 - q("F", age, k))
        spouse_next = spouse_alive * (1 - q("M", spouse_age, k))
        member_weight = (alive + alive_next) / 2
        spouse_weight = (basis.spouse_fraction * basis.married_female
                         * (spouse_alive * (1 - alive) + spouse_next * (1 - alive_next)) / 2)
        payment = sum(member[t] * index[t][k] for t in TRANCHES)
        value += payment * (member_weight + spouse_weight) * np.exp(-0.045 * (k + 0.5))
        alive, spouse_alive = alive_next, spouse_next

    assert result.total == pytest.approx(value, rel=1e-9)


def test_spouses_pension_adds_value(mortality):
    single = value_pensioners(frame(pensioner()), Basis(married_male=0.0), mortality, CURVES).total
    married = value_pensioners(frame(pensioner()), Basis(married_male=1.0), mortality, CURVES).total
    assert married > single


def test_increases_respect_their_caps_and_floors():
    capped = increase_index(Increase(index="rpi", floor=0.0, cap=0.025), CURVES, Basis(), years=5)
    assert np.diff(capped) / capped[:-1] == pytest.approx(np.full(4, 0.025))  # 3% RPI capped at 2.5%
    floored = increase_index(Increase(index="rpi", floor=0.0, cap=0.05), CURVES,
                             Basis(inflation_shift=-0.05), years=5)
    assert floored == pytest.approx(np.ones(5))  # negative inflation floored at 0%


def test_gmp_is_flat_until_gmp_age_then_paid_at_the_gmp_age_amount():
    index = np.array([1.0, 1.03, 1.0609, 1.092727, 1.12550881])
    payments = projected_payments([100.0], index, start_year=[2], amount_from_start=[150.0])[0]
    assert payments == pytest.approx([100, 100, 150, 150 * 1.03, 150 * 1.0609])


def test_pensioner_below_gmp_age_gets_no_gmp_increases_before_it(mortality):
    # A man aged 62: his GMP isn't increased for the 3 years until GMP age 65
    gmp = pensioner(date_of_birth=T("1964-06-15"), pre97_excess=0.0, post88_gmp=10_000.0,
                    post88_gmp_at_gmp_age=10_000.0)
    # The same £10,000 with the same increase rule, but increasing from now
    same_rule = {**INCREASES, "post97_excess": INCREASES["post88_gmp"]}
    increasing_now = {**gmp, "post88_gmp": 0.0, "post97_excess": 10_000.0}
    # And a GMP that steps up to £12,000 at GMP age (revaluation)
    stepping_up = {**gmp, "post88_gmp_at_gmp_age": 12_000.0}

    def value(record):
        return value_pensioners(frame(record), Basis(), mortality, CURVES, same_rule).total

    assert value(gmp) < value(increasing_now)
    assert value(gmp) < value(stepping_up)


def test_records_that_cannot_be_valued_are_excluded_with_a_reason():
    records = frame(
        pensioner(member_id="OK"),
        pensioner(member_id="NO_DOB", date_of_birth=pd.NaT),
        pensioner(member_id="BAD_SUM", annual_pension=9_000.0),
        pensioner(member_id="NO_GMP_AT_AGE", date_of_birth=T("1964-06-15"), pre97_excess=9_000.0,
                  post88_gmp=1_000.0),
    )
    kept, excluded = select_pensioners(records, DATE)
    assert kept["member_id"].tolist() == ["OK"]
    reasons = dict(zip(excluded["member_id"], excluded["reason"]))
    assert "date of birth" in reasons["NO_DOB"]
    assert "add up" in reasons["BAD_SUM"]
    assert "post88_gmp_at_gmp_age" in reasons["NO_GMP_AT_AGE"]


def test_premium_adds_the_loading_and_sensitivities_move_the_right_way(mortality):
    members = frame(pensioner(), pensioner(member_id="P2", sex="F", date_of_birth=T("1958-03-01")))
    base = price(members, Basis(), mortality, CURVES)
    assert base.premium == pytest.approx(base.value * 1.02)
    table = run_sensitivities(members, base, mortality, CURVES).set_index("scenario")["change"]
    assert table["Gilt yields -0.5%"] > 0 > table["Gilt yields +0.5%"]
    assert table["Base mortality 80% of ONS (not 90%)"] > 0
    assert table["Improvements 2.0% a year (not 1.5%)"] > 0
    assert 0 < duration(run_sensitivities(members, base, mortality, CURVES)) < 20


def test_sample_file_values_every_pensioner(mortality):
    dates = ["date_of_birth", "date_joined", "date_left", "date_retired"]
    sample = pd.read_csv("examples/membership_sample.csv", parse_dates=dates)
    result = value_pensioners(sample, Basis(), mortality, CURVES)
    assert len(result.excluded) == 0
    assert len(result.members) == sample["status"].eq("pensioner").sum()
    assert (result.members["annuity_factor"] > 0).all()
