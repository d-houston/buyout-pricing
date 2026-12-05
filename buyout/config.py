"""Every assumption in one place.

These are illustrative choices for a portfolio project, not market pricing
and not any firm's actual basis. Change them here to see how the price moves.
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

# ---------------------------------------------------------------------------
# Valuation basis
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Basis:
    """The assumptions used to value the benefits.

    Frozen (read-only), so a sensitivity test makes a changed copy with
    dataclasses.replace(basis, ...) and the base basis can't be altered by
    accident.
    """
    # Mortality: ONS 2022-24 national life table, centred on mid-2023
    mortality_scale: float = 0.90        # scheme pensioners live longer than the population
    mortality_base_year: float = 2023.5
    improvement_rate: float = 0.015      # death rates fall 1.5% a year from the base year

    # Spouse's pension (the file doesn't record spouses: "proportion married")
    spouse_fraction: float = 0.50        # spouse gets 50% of the member's pension
    married_male: float = 0.80           # share of male pensioners with a spouse
    married_female: float = 0.70
    spouse_age_gap: float = 3.0          # husbands assumed 3 years older than wives

    # Interest and inflation (Bank of England curves, continuously compounded)
    discount_margin: float = 0.0         # added to gilt yields (e.g. insurer holds corporate bonds)
    inflation_shift: float = 0.0         # added to implied RPI, for sensitivity tests
    rpi_cpi_gap: float = 0.010           # RPI minus CPI until RPI reform (ONS average since 2011)
    rpi_cpi_gap_after_reform: float = 0.0  # RPI aligned with CPIH; CPIH - CPI averages about 0
    rpi_reform_date: pd.Timestamp = pd.Timestamp("2030-02-01")

    # Pricing
    insurer_loading: float = 0.02        # added for expenses and profit (illustrative)


MAX_AGE = 120

# ---------------------------------------------------------------------------
# Benefit tranches (UK defined benefit)
# ---------------------------------------------------------------------------

# Tranche boundaries: pension built up between these dates goes in each tranche
GMP_START = pd.Timestamp("1978-04-06")       # contracting out (and GMPs) began
GMP_SPLIT = pd.Timestamp("1988-04-06")       # pre-88 / post-88 GMP
GMP_END = pd.Timestamp("1997-04-06")         # GMPs stopped accruing; LPI began
LPI_CAP_CHANGE = pd.Timestamp("2005-04-06")  # Pensions Act 2004: LPI cap 5% -> 2.5%

TRANCHES = ["pre88_gmp", "post88_gmp", "pre97_excess", "post97_excess", "post05_excess"]

GMP_AGE = {"M": 65, "F": 60}

# GMP amounts revalued to GMP age. Needed for members who haven't reached
# GMP age: their GMP isn't increased until then, and from GMP age the GMP
# in payment is this amount.
GMP_AT_GMP_AGE = {"pre88_gmp": "pre88_gmp_at_gmp_age", "post88_gmp": "post88_gmp_at_gmp_age"}

# Fixed-rate GMP revaluation, by date of leaving (rate applies to each full
# year from leaving to GMP age). Used to build the synthetic sample.
FIXED_RATE_REVALUATION = [
    (pd.Timestamp("1978-04-06"), 0.0850),
    (pd.Timestamp("1988-04-06"), 0.0750),
    (pd.Timestamp("1993-04-06"), 0.0700),
    (pd.Timestamp("1997-04-06"), 0.0625),
    (pd.Timestamp("2002-04-06"), 0.0450),
    (pd.Timestamp("2007-04-06"), 0.0400),
    (pd.Timestamp("2012-04-06"), 0.0475),
    (pd.Timestamp("2017-04-06"), 0.0350),
]

# Effective date of the synthetic sample membership data
SAMPLE_DATE = pd.Timestamp("2026-12-01")

# For the synthetic sample only: GMP as a share of the scheme pension built
# up while contracted out (1978-97). The rest of that pension is excess.
SAMPLE_GMP_SHARE = 0.40


@dataclass(frozen=True)
class Increase:
    """How a tranche increases each year once in payment.

    Either a fixed rate, or an inflation index ("rpi" or "cpi") limited to
    [floor, cap].
    """
    index: str | None = None
    fixed: float = 0.0
    floor: float = 0.0
    cap: float | None = None


INCREASES = {
    "pre88_gmp": Increase(fixed=0.0),                          # statutory: none
    "post88_gmp": Increase(index="cpi", floor=0.0, cap=0.03),  # statutory: CPI capped at 3%
    "pre97_excess": Increase(fixed=0.03),                      # scheme rules vary: 3% assumed
    "post97_excess": Increase(index="rpi", floor=0.0, cap=0.05),
    "post05_excess": Increase(index="rpi", floor=0.0, cap=0.025),
}
