"""From the value of the benefits to an indicative premium, plus sensitivities.

    premium = value of the benefits x (1 + insurer loading)

The value uses best-estimate assumptions; the loading stands in for the
insurer's expenses, capital and profit. Real insurer pricing is more involved
(see the README); this is an indicative estimate, not a quote.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

import pandas as pd

from buyout.assumptions import Curves, Mortality, decimal_year
from buyout.config import Basis
from buyout.valuation import Valuation, value_pensioners

# (label, changes to the base basis). Each is valued in full, not approximated.
SENSITIVITIES = [
    ("Gilt yields -0.5%", {"discount_margin": -0.005}),
    ("Gilt yields +0.5%", {"discount_margin": +0.005}),
    ("RPI inflation +0.5%", {"inflation_shift": +0.005}),
    ("RPI inflation -0.5%", {"inflation_shift": -0.005}),
    ("RPI-CPI gap 0.8% (not 1.0%)", {"rpi_cpi_gap": 0.008}),
    ("RPI-CPI gap 1.2% (not 1.0%)", {"rpi_cpi_gap": 0.012}),
    ("Base mortality 80% of ONS (not 90%)", {"mortality_scale": 0.80}),
    ("Base mortality 100% of ONS (not 90%)", {"mortality_scale": 1.00}),
    ("Improvements 2.0% a year (not 1.5%)", {"improvement_rate": 0.020}),
    ("Improvements 1.0% a year (not 1.5%)", {"improvement_rate": 0.010}),
    ("Proportion married +10 points", {"married_male": 0.90, "married_female": 0.80}),
]


@dataclass
class Price:
    valuation: Valuation
    basis: Basis

    @property
    def value(self) -> float:
        return self.valuation.total

    @property
    def loading(self) -> float:
        return self.value * self.basis.insurer_loading

    @property
    def premium(self) -> float:
        return self.value + self.loading


def price(membership: pd.DataFrame, basis: Basis, mortality: Mortality, curves: Curves) -> Price:
    return Price(value_pensioners(membership, basis, mortality, curves), basis)


def run_sensitivities(
    membership: pd.DataFrame, base: Price, mortality: Mortality, curves: Curves
) -> pd.DataFrame:
    """Premium under each changed assumption, and the change from the base."""
    year = decimal_year(curves.date)
    rows = [{
        "scenario": "Base",
        "premium": base.premium,
        "change": 0.0,
        "change_pct": 0.0,
        "life_expectancy_65_male": mortality.life_expectancy("M", 65, year, base.basis),
        "life_expectancy_65_female": mortality.life_expectancy("F", 65, year, base.basis),
    }]
    for label, changes in SENSITIVITIES:
        basis = replace(base.basis, **changes)
        result = price(membership, basis, mortality, curves)
        rows.append({
            "scenario": label,
            "premium": result.premium,
            "change": result.premium - base.premium,
            "change_pct": result.premium / base.premium - 1,
            "life_expectancy_65_male": mortality.life_expectancy("M", 65, year, basis),
            "life_expectancy_65_female": mortality.life_expectancy("F", 65, year, basis),
        })
    return pd.DataFrame(rows)


def duration(sensitivities: pd.DataFrame, shift: float = 0.005) -> float:
    """Interest-rate duration: % fall in value per 1% rise in yields.

    Taken from the +/-0.5% yield scenarios (a "central difference").
    """
    s = sensitivities.set_index("scenario")["premium"]
    return float((s["Gilt yields -0.5%"] - s["Gilt yields +0.5%"]) / (2 * shift * s["Base"]))
