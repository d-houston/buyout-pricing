"""Price the pensioners in a membership file.

    python -m buyout                                   # sample data, latest Bank of England curves
    python -m buyout --membership my_file.csv --out results

Run `python -m buyout.data` first to download the yield curves. Without them,
flat illustrative curves are used (and the report says so).
"""

import argparse
from pathlib import Path

import pandas as pd

from buyout.assumptions import CURVES_CSV, Curves, Mortality
from buyout.config import SAMPLE_DATE, Basis
from buyout.pricing import duration, price, run_sensitivities
from buyout.report import by_tranche, write_report

DATE_COLUMNS = ["date_of_birth", "date_joined", "date_left", "date_retired"]


def main() -> None:
    parser = argparse.ArgumentParser(description="Indicative buy-in / buy-out pricing for pensioners.")
    parser.add_argument("--membership", type=Path, default=Path("examples/membership_sample.csv"))
    parser.add_argument("--curves", type=Path, default=CURVES_CSV)
    parser.add_argument("--out", type=Path, default=Path("output"))
    args = parser.parse_args()

    membership = pd.read_csv(args.membership, parse_dates=DATE_COLUMNS, dtype={"member_id": str})
    if args.curves.exists():
        curves = Curves.from_csv(args.curves)
        curve_source = f"Bank of England spot curves, {curves.date:%d %b %Y}"
    else:
        curves = Curves.flat(SAMPLE_DATE)
        curve_source = "FLAT illustrative curves (4.5% gilts, 3.0% RPI): run python -m buyout.data for real ones"
        print(f"No {args.curves} found: using flat illustrative curves.\n")

    basis, mortality = Basis(), Mortality.from_csv()
    result = price(membership, basis, mortality, curves)
    sensitivities = run_sensitivities(membership, result, mortality, curves)

    members = result.valuation.members
    print(f"Calculation date {curves.date:%d %b %Y} ({curve_source})")
    print(f"Pensioners valued: {len(members):,} (excluded: {len(result.valuation.excluded)})")
    print(f"Annual pension:    £{members['annual_pension'].sum():>14,.0f}")
    print(f"Value of benefits: £{result.value:>14,.0f}")
    print(f"Insurer loading:   £{result.loading:>14,.0f}  ({basis.insurer_loading:.0%})")
    print(f"Premium:           £{result.premium:>14,.0f}")
    print(f"Duration: {duration(sensitivities):.1f} years\n")

    tranches = by_tranche(result)
    print(tranches.to_string(index=False, formatters={
        "annual_pension": "£{:,.0f}".format, "value": "£{:,.0f}".format,
        "annuity_factor": "{:.2f}".format, "share_of_value": "{:.1%}".format}))
    print()
    print(sensitivities[["scenario", "premium", "change_pct"]].to_string(index=False, formatters={
        "premium": "£{:,.0f}".format, "change_pct": "{:+.1%}".format}))

    path = write_report(result, sensitivities, curve_source, args.out)
    print(f"\nReport: {path}\nChart:  {args.out / 'cashflows.png'}")


if __name__ == "__main__":
    main()
