"""Split each member's pension into the standard UK tranches.

    python -m buyout.sample examples/membership_base.csv examples/membership_sample.csv

The base file is a clean synthetic membership file from the
pension-data-quality project (same columns). This adds one column per
tranche, which add up to annual_pension:

    pre88_gmp, post88_gmp, pre97_excess, post97_excess, post05_excess

Method (illustrative): in a final salary scheme every year of service earns
the same pension, so the pension is shared out in proportion to the service
in each period. For service while contracted out (1978-97), a fixed share
is GMP and the rest is excess.

It then adds GMP @ GMP age (pre88_gmp_at_gmp_age, post88_gmp_at_gmp_age):
the GMP at leaving, revalued at the fixed rate for the leaving date to GMP
age. For pensioners already past GMP age, the GMP now in payment is the GMP @
GMP age plus the actual statutory post-88 GMP increases since then (ONS
inflation history). annual_pension is updated so the tranches still add up.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

from buyout.config import (
    FIXED_RATE_REVALUATION,
    GMP_AGE,
    GMP_AT_GMP_AGE,
    GMP_END,
    GMP_SPLIT,
    GMP_START,
    LPI_CAP_CHANGE,
    SAMPLE_DATE,
    SAMPLE_GMP_SHARE,
    TRANCHES,
)

INFLATION_HISTORY_CSV = Path("assumptions/ons_inflation_history.csv")

FAR_PAST, FAR_FUTURE = pd.Timestamp("1900-01-01"), pd.Timestamp("2100-01-01")

# The service periods, as (start, end)
PERIODS = {
    "before_1978": (FAR_PAST, GMP_START),
    "1978_1988": (GMP_START, GMP_SPLIT),
    "1988_1997": (GMP_SPLIT, GMP_END),
    "1997_2005": (GMP_END, LPI_CAP_CHANGE),
    "from_2005": (LPI_CAP_CHANGE, FAR_FUTURE),
}


def service_in_periods(joined: pd.Series, left: pd.Series) -> pd.DataFrame:
    """Years of service falling in each period, one column per period."""
    years = {}
    for name, (start, end) in PERIODS.items():
        overlap_start = joined.clip(lower=start)
        overlap_end = left.clip(upper=end)
        years[name] = ((overlap_end - overlap_start).dt.days / 365.25).clip(lower=0)
    return pd.DataFrame(years)


def add_tranches(df: pd.DataFrame, gmp_share: float = SAMPLE_GMP_SHARE) -> pd.DataFrame:
    """Return df with tranche columns for members who have a pension."""
    out = df.copy()
    has_pension = out["annual_pension"].notna()
    service = service_in_periods(out.loc[has_pension, "date_joined"], out.loc[has_pension, "date_left"])
    share = service.div(service.sum(axis=1), axis=0)  # share of total service in each period
    pension = out.loc[has_pension, "annual_pension"]

    tranches = pd.DataFrame({
        "pre88_gmp": gmp_share * share["1978_1988"],
        "post88_gmp": gmp_share * share["1988_1997"],
        "pre97_excess": share["before_1978"] + (1 - gmp_share) * (share["1978_1988"] + share["1988_1997"]),
        "post97_excess": share["1997_2005"],
        "post05_excess": share["from_2005"],
    }).mul(pension, axis=0).round(2)

    # Make the pennies add up exactly: put any rounding difference in the
    # largest tranche
    difference = (pension - tranches.sum(axis=1)).round(2)
    largest = tranches.to_numpy().argmax(axis=1)
    for row, column in enumerate(largest):
        tranches.iloc[row, column] += difference.iloc[row]

    for column in TRANCHES:
        out[column] = np.nan
        out.loc[has_pension, column] = tranches[column].round(2)
    return out


def fixed_revaluation_rate(date_left: pd.Timestamp) -> float:
    """Fixed-rate GMP revaluation for someone who left on this date."""
    rate = FIXED_RATE_REVALUATION[0][1]
    for start, period_rate in FIXED_RATE_REVALUATION:
        if date_left >= start:
            rate = period_rate
    return rate


def full_years_between(start: pd.Timestamp, end: pd.Timestamp) -> int:
    if end <= start:
        return 0
    return end.year - start.year - int((end.month, end.day) < (start.month, start.day))


def post88_gmp_increases(history: pd.DataFrame) -> pd.Series:
    """Statutory post-88 GMP increase each April, indexed by year.

    The April increase uses the 12-month inflation rate to the previous
    September: RPI up to April 2010, CPI from April 2011. Capped at 3%, never
    negative.
    """
    september = history[history["month"].dt.month == 9]
    year = september["month"].dt.year.to_numpy() + 1
    rate = np.where(year <= 2010, september["rpi"], september["cpi"])
    return pd.Series(np.clip(rate, 0, 0.03), index=year)


def add_gmp_at_gmp_age(df: pd.DataFrame, history: pd.DataFrame, as_at: pd.Timestamp = SAMPLE_DATE) -> pd.DataFrame:
    """Add GMP @ GMP age columns; bring GMPs already in payment up to date."""
    out = df.copy()
    increases = post88_gmp_increases(history)
    for column in GMP_AT_GMP_AGE.values():
        out[column] = np.nan
    has_gmp = out[list(GMP_AT_GMP_AGE)].fillna(0).sum(axis=1) > 0

    for i in out.index[has_gmp]:
        row = out.loc[i]
        gmp_date = row["date_of_birth"] + pd.DateOffset(years=GMP_AGE[row["sex"]])
        revaluation = (1 + fixed_revaluation_rate(row["date_left"])) ** full_years_between(row["date_left"], gmp_date)
        pre88_at_gmp_age = round(row["pre88_gmp"] * revaluation, 2)
        post88_at_gmp_age = round(row["post88_gmp"] * revaluation, 2)
        out.at[i, "pre88_gmp_at_gmp_age"] = pre88_at_gmp_age
        out.at[i, "post88_gmp_at_gmp_age"] = post88_at_gmp_age

        if row["status"] == "pensioner" and gmp_date <= as_at:
            # GMP in payment: pre-88 gets no increases; post-88 gets each
            # April's statutory increase since GMP age (3% where no data)
            aprils = [y for y in range(gmp_date.year, as_at.year + 1)
                      if gmp_date < pd.Timestamp(year=y, month=4, day=6) <= as_at]
            growth = float(np.prod([1 + increases.get(y, 0.03) for y in aprils]))
            out.at[i, "pre88_gmp"] = pre88_at_gmp_age
            out.at[i, "post88_gmp"] = round(post88_at_gmp_age * growth, 2)
        # Otherwise (not yet at GMP age) the GMP stays at its amount at leaving

    has_pension = out["annual_pension"].notna()
    out.loc[has_pension, "annual_pension"] = out.loc[has_pension, TRANCHES].sum(axis=1).round(2)
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description="Add tranche columns to a membership file.")
    parser.add_argument("base", type=Path, help="membership CSV in pension-data-quality format")
    parser.add_argument("out", type=Path, help="where to write the file with tranches")
    args = parser.parse_args()

    df = pd.read_csv(args.base, parse_dates=["date_of_birth", "date_joined", "date_left", "date_retired"])
    history = pd.read_csv(INFLATION_HISTORY_CSV)
    history["month"] = pd.to_datetime(history["month"], format="%Y-%m")
    with_tranches = add_gmp_at_gmp_age(add_tranches(df), history)
    with_tranches.to_csv(args.out, index=False, date_format="%Y-%m-%d")

    with_pension = with_tranches[with_tranches["annual_pension"].notna()]
    totals = with_pension[TRANCHES].sum()
    summary = pd.DataFrame({
        "total_pension": totals.map("£{:,.0f}".format),
        "share": (totals / totals.sum()).map("{:.1%}".format),
        "members_with_tranche": (with_pension[TRANCHES] > 0).sum(),
    })
    print(f"{len(with_pension):,} members with a pension -> {args.out}\n")
    print(summary.to_string())


if __name__ == "__main__":
    main()
