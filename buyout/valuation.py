"""Value pensioners' benefits, tranche by tranche.

For each pensioner and each future year t = 0, 1, 2, ...:

    expected payment = pension x increases to year t
                       x [ P(member alive)
                           + spouse share x P(married) x P(spouse alive and member dead) ]

Payments are assumed to be made in the middle of each year (a standard
stand-in for monthly payments), so survival is averaged over the year and
each payment is discounted from t + 0.5 years.

    value = sum over years of expected payment x discount factor

Each tranche has its own increase rule (see config.INCREASES), so each is
valued separately and the results added up.

GMP for pensioners below GMP age: the GMP stays at its current amount (no
increases) until GMP age. From then the GMP in payment is the GMP @ GMP age
from the data, increasing under the GMP rules.

Simplifications (stated in the README):
* member and spouse lifetimes are independent;
* increases are applied in full on each anniversary of the calculation date;
* the cap and floor on inflation increases are applied to expected inflation,
  ignoring the extra cost of the cap/floor when inflation is uncertain.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from buyout.assumptions import Curves, Mortality, decimal_year
from buyout.config import GMP_AGE, GMP_AT_GMP_AGE, INCREASES, MAX_AGE, TRANCHES, Basis, Increase

YEARS = MAX_AGE + 1  # long enough for anyone to reach MAX_AGE


@dataclass
class Valuation:
    members: pd.DataFrame     # one row per pensioner: value of each tranche and in total
    cashflows: pd.DataFrame   # expected payments in each future year
    excluded: pd.DataFrame    # pensioner records that couldn't be valued, with the reason
    calculation_date: pd.Timestamp

    @property
    def total(self) -> float:
        return float(self.members["value_total"].sum())


def increase_index(rule: Increase, curves: Curves, basis: Basis, years: int = YEARS) -> np.ndarray:
    """Cumulative increases: payment in year t is pension x index[t] (index[0] = 1)."""
    if rule.index is None:
        yearly = np.full(years - 1, rule.fixed)
    else:
        expected = curves.rpi_forward(years - 1, basis) if rule.index == "rpi" else curves.cpi_forward(years - 1, basis)
        yearly = np.clip(expected, rule.floor, rule.cap if rule.cap is not None else np.inf)
    return np.concatenate([[1.0], np.cumprod(1 + yearly)])


def projected_payments(current, index: np.ndarray, start_year=None, amount_from_start=None) -> np.ndarray:
    """Annual pension in each future year (members x years), before survival.

    Normally: current pension x cumulative increases.
    For a GMP not yet at GMP age: the current amount, flat, until the first
    payment after GMP age (start_year); from then, the GMP @ GMP age
    (amount_from_start) with increases from that point on.
    """
    current = np.asarray(current, dtype=float)
    payments = current[:, None] * index[None, :]
    if start_year is None:
        return payments
    years = np.arange(len(index))[None, :]
    start = np.asarray(start_year)[:, None]
    flat_before = np.broadcast_to(current[:, None], payments.shape)
    after = np.asarray(amount_from_start, dtype=float)[:, None] * index[None, :] / index[start]
    return np.where(years < start, flat_before, after)


def select_pensioners(membership: pd.DataFrame, date: pd.Timestamp) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Pensioners that can be valued at this date, and those that can't (with a reason)."""
    pensioners = membership[membership["status"].eq("pensioner")].copy()
    reasons = pd.Series("", index=pensioners.index)
    reasons[pensioners["date_of_birth"].isna()] += "no date of birth; "
    reasons[~pensioners["sex"].isin(["M", "F"])] += "sex not M or F; "
    tranche_total = pensioners[TRANCHES].fillna(0).sum(axis=1)
    reasons[tranche_total <= 0] += "no pension in any tranche; "
    reasons[(tranche_total - pensioners["annual_pension"]).abs() > 0.05] += "tranches don't add up to annual_pension; "
    below_gmp_age = years_to_gmp_age(pensioners, date) > 0
    for gmp, at_gmp_age in GMP_AT_GMP_AGE.items():
        if at_gmp_age not in pensioners:
            pensioners[at_gmp_age] = np.nan
        missing = below_gmp_age & (pensioners[gmp].fillna(0) > 0) & pensioners[at_gmp_age].isna()
        reasons[missing] += f"below GMP age but no {at_gmp_age}; "
    bad = reasons != ""
    excluded = pensioners.loc[bad, ["member_id"]].assign(reason=reasons[bad].str.rstrip("; "))
    return pensioners[~bad], excluded


def years_to_gmp_age(members: pd.DataFrame, date: pd.Timestamp) -> np.ndarray:
    """Years from date until GMP age (negative if already past it)."""
    age = (date - members["date_of_birth"]).dt.days / 365.25
    return (members["sex"].map(GMP_AGE) - age).to_numpy(dtype=float)


def value_pensioners(
    membership: pd.DataFrame,
    basis: Basis,
    mortality: Mortality,
    curves: Curves,
    increases: dict[str, Increase] = INCREASES,
) -> Valuation:
    date = curves.date
    pensioners, excluded = select_pensioners(membership, date)
    start_year = decimal_year(date)
    sex = pensioners["sex"].to_numpy()
    age = ((date - pensioners["date_of_birth"]).dt.days / 365.25).to_numpy()
    is_male = sex == "M"

    # Survival of the member, and of a spouse of the opposite sex
    member_alive = mortality.survival(sex, age, start_year, YEARS, basis)
    spouse_sex = np.where(is_male, "F", "M")
    spouse_age = np.where(is_male, age - basis.spouse_age_gap, age + basis.spouse_age_gap)
    spouse_alive = mortality.survival(spouse_sex, spouse_age, start_year, YEARS, basis)
    married = np.where(is_male, basis.married_male, basis.married_female)

    # Average over each year (payments mid-year), then weight per £1 of pension
    member_weight = (member_alive[:, :-1] + member_alive[:, 1:]) / 2
    widow = spouse_alive * (1 - member_alive)  # spouse alive and member dead
    spouse_weight = (basis.spouse_fraction * married)[:, None] * (widow[:, :-1] + widow[:, 1:]) / 2

    payment_times = np.arange(YEARS) + 0.5
    discount = curves.discount_factor(payment_times, basis)

    # GMP not yet at GMP age: first payment year from which GMP @ GMP age is paid
    to_gmp_age = years_to_gmp_age(pensioners, date)
    gmp_start_year = np.where(to_gmp_age > 0, np.ceil(to_gmp_age - 0.5), 0).astype(int)
    below_gmp_age = to_gmp_age > 0

    values = pd.DataFrame(index=pensioners.index)
    cashflows = {"year": np.arange(1, YEARS + 1)}
    for tranche in TRANCHES:
        pension = pensioners[tranche].fillna(0).to_numpy()
        index = increase_index(increases[tranche], curves, basis)
        if tranche in GMP_AT_GMP_AGE:
            at_gmp_age = pensioners[GMP_AT_GMP_AGE[tranche]].to_numpy(dtype=float)
            from_gmp_age = np.where(below_gmp_age, np.nan_to_num(at_gmp_age), pension)
            increased = projected_payments(pension, index, gmp_start_year, from_gmp_age)
        else:
            increased = projected_payments(pension, index)
        member_pays = increased * member_weight
        spouse_pays = increased * spouse_weight
        values[f"value_{tranche}"] = (member_pays + spouse_pays) @ discount
        cashflows[f"member_{tranche}"] = member_pays.sum(axis=0)
        cashflows[f"spouse_{tranche}"] = spouse_pays.sum(axis=0)

    value_columns = [f"value_{t}" for t in TRANCHES]
    members = pd.concat([pensioners[["member_id", "sex", "annual_pension", *TRANCHES]], values], axis=1)
    members.insert(2, "age", age.round(2))
    members["value_total"] = members[value_columns].sum(axis=1)
    members["annuity_factor"] = members["value_total"] / members["annual_pension"]

    cashflows = pd.DataFrame(cashflows)
    member_cols = [f"member_{t}" for t in TRANCHES]
    spouse_cols = [f"spouse_{t}" for t in TRANCHES]
    cashflows["member_total"] = cashflows[member_cols].sum(axis=1)
    cashflows["spouse_total"] = cashflows[spouse_cols].sum(axis=1)
    cashflows["total"] = cashflows["member_total"] + cashflows["spouse_total"]
    cashflows["discount_factor"] = discount

    return Valuation(members.reset_index(drop=True), cashflows, excluded.reset_index(drop=True), date)
