"""Mortality and yield-curve assumptions, ready for the valuation.

Mortality turns the ONS table into survival probabilities, allowing for the
scheme adjustment and future improvements.

Curves turns the Bank of England spot curves into discount factors and
year-by-year expected inflation.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from buyout.config import MAX_AGE, Basis

MORTALITY_CSV = Path("assumptions/ons_mortality.csv")
CURVES_CSV = Path("data/yield_curves.csv")


def decimal_year(date: pd.Timestamp) -> float:
    """e.g. 3 Dec 2026 -> 2026.92"""
    return date.year + (date.day_of_year - 1) / 365.25


class Mortality:
    def __init__(self, table: pd.DataFrame):
        table = table.sort_values("age")
        if not np.array_equal(table["age"].to_numpy(), np.arange(MAX_AGE + 1)):
            raise ValueError(f"Mortality table must have every age 0-{MAX_AGE}")
        self.qx = {"M": table["male_qx"].to_numpy(), "F": table["female_qx"].to_numpy()}

    @classmethod
    def from_csv(cls, path: Path = MORTALITY_CSV) -> "Mortality":
        return cls(pd.read_csv(path))

    def survival(self, sex, age, start_year: float, years: int, basis: Basis) -> np.ndarray:
        """Probability of being alive t years from now, t = 0..years.

        Returns an array with one row per person and years+1 columns.
        Each year's death rate is the ONS rate for the person's age that year,
        times the scheme adjustment, reduced by the improvement rate for every
        year after the table's base year.
        """
        sex, age = np.asarray(sex), np.asarray(age, dtype=float)
        t = np.arange(years)
        age_index = np.clip(np.floor(age[:, None] + t[None, :]).astype(int), 0, MAX_AGE)
        q_base = np.where(sex[:, None] == "M", self.qx["M"][age_index], self.qx["F"][age_index])
        years_of_improvement = np.clip(start_year + t - basis.mortality_base_year, 0, None)
        q = basis.mortality_scale * q_base * (1 - basis.improvement_rate) ** years_of_improvement
        q = np.where(age_index >= MAX_AGE, 1.0, np.clip(q, 0, 1))
        alive = np.cumprod(1 - q, axis=1)
        return np.hstack([np.ones((len(age), 1)), alive])

    def life_expectancy(self, sex: str, age: float, start_year: float, basis: Basis) -> float:
        """Expected future lifetime in years (allowing for improvements)."""
        alive = self.survival([sex], [age], start_year, MAX_AGE + 1, basis)[0]
        return float(alive[1:].sum() + 0.5)  # +0.5: deaths happen part-way through the year


class Curves:
    """Bank of England spot curves (continuously compounded, by term in years).

    Between published terms, rates are interpolated in a straight line; before
    the first and after the last term they are held flat.
    """

    def __init__(self, date: pd.Timestamp, maturities, nominal, inflation_maturities, inflation):
        self.date = pd.Timestamp(date)
        self._nominal = (np.asarray(maturities, float), np.asarray(nominal, float))
        self._inflation = (np.asarray(inflation_maturities, float), np.asarray(inflation, float))

    @classmethod
    def from_csv(cls, path: Path = CURVES_CSV) -> "Curves":
        table = pd.read_csv(path)
        nominal = table.dropna(subset=["nominal_spot"])
        inflation = table.dropna(subset=["inflation_spot"])
        return cls(table["curve_date"].iloc[0], nominal["maturity"], nominal["nominal_spot"],
                   inflation["maturity"], inflation["inflation_spot"])

    @classmethod
    def flat(cls, date, nominal: float = 0.045, inflation: float = 0.03) -> "Curves":
        """Simple flat curves, for tests or when the Bank's data isn't available."""
        terms = np.array([1.0, 40.0])
        return cls(date, terms, [nominal] * 2, terms, [inflation] * 2)

    def nominal_spot(self, t) -> np.ndarray:
        return np.interp(t, *self._nominal)

    def rpi_spot(self, t) -> np.ndarray:
        return np.interp(t, *self._inflation)

    def discount_factor(self, t, basis: Basis) -> np.ndarray:
        """Value today of £1 paid in t years: exp(-rate x t)."""
        t = np.asarray(t, dtype=float)
        return np.exp(-(self.nominal_spot(t) + basis.discount_margin) * t)

    def rpi_forward(self, years: int, basis: Basis) -> np.ndarray:
        """Expected RPI inflation in each year 1..years (annual rate).

        The spot rate for term t gives the cumulative index exp(rate x t);
        each year's inflation is the ratio of consecutive index values.
        """
        t = np.arange(years + 1, dtype=float)
        log_index = (self.rpi_spot(t) + basis.inflation_shift) * t
        return np.exp(np.diff(log_index)) - 1

    def cpi_forward(self, years: int, basis: Basis) -> np.ndarray:
        """Expected CPI inflation: RPI less the RPI-CPI gap (smaller after RPI reform)."""
        year_end_dates = [self.date + pd.DateOffset(years=k) for k in range(1, years + 1)]
        gap = np.where(pd.DatetimeIndex(year_end_dates) <= basis.rpi_reform_date,
                       basis.rpi_cpi_gap, basis.rpi_cpi_gap_after_reform)
        return self.rpi_forward(years, basis) - gap
