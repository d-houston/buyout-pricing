"""Download and tidy the public data the estimator uses.

    python -m buyout.data            # download (if not already there) and prepare
    python -m buyout.data --refresh  # download the latest files again

Sources
-------
* ONS, National life tables: UK. Death rates by age and sex.
  Open Government Licence v3.0, so the tidied table is included in this repo
  (assumptions/ons_mortality.csv).
* Bank of England, UK yield curves. Spot rates on UK government bonds (gilts)
  and implied inflation. The Bank's terms don't clearly allow republishing
  the data, so it is downloaded by whoever runs the project and kept locally
  (data/yield_curves.csv, not committed).
"""

from __future__ import annotations

import argparse
import urllib.request
import zipfile
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

ONS_URL = (
    "https://www.ons.gov.uk/file?uri=/peoplepopulationandcommunity/birthsdeathsandmarriages/"
    "lifeexpectancies/datasets/nationallifetablesunitedkingdomreferencetables/current/nltuk198020223.xlsx"
)
BOE_URL = "https://www.bankofengland.co.uk/-/media/boe/files/statistics/yield-curves/latest-yield-curve-data.zip"

ONS_PERIOD = "2022-2024"  # the latest three-year table in the file
MAX_AGE = 120             # nobody is assumed to live beyond this

RAW = Path("data/raw")
MORTALITY_CSV = Path("assumptions/ons_mortality.csv")
CURVES_CSV = Path("data/yield_curves.csv")


def download(url: str, dest: Path, refresh: bool = False) -> Path:
    if dest.exists() and not refresh:
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(request, timeout=60) as response:
        dest.write_bytes(response.read())
    print(f"Downloaded {dest} ({dest.stat().st_size / 1e6:.1f} MB)")
    return dest


# ---------------------------------------------------------------------------
# Mortality
# ---------------------------------------------------------------------------

def read_ons_mortality(xlsx: Path, period: str = ONS_PERIOD) -> pd.DataFrame:
    """Return age, male_qx, female_qx for ages 0-100 from one ONS sheet.

    qx is the probability that someone aged exactly x dies before x+1.
    The sheet has males in columns A-F and females in columns H-M.
    """
    raw = pd.read_excel(xlsx, sheet_name=period, header=None)
    header_row = raw.index[raw.iloc[:, 0].astype(str).str.strip().eq("age")][0]
    body = raw.iloc[header_row + 1:]
    table = pd.DataFrame({
        "age": pd.to_numeric(body.iloc[:, 0], errors="coerce"),
        "male_qx": pd.to_numeric(body.iloc[:, 2], errors="coerce"),
        "female_qx": pd.to_numeric(body.iloc[:, 9], errors="coerce"),
    }).dropna()
    table["age"] = table["age"].astype(int)
    return table.reset_index(drop=True)


def extend_to_max_age(table: pd.DataFrame, fit_from: int = 85) -> pd.DataFrame:
    """Extend death rates from 100 to MAX_AGE.

    Above about 85, the force of mortality grows roughly exponentially with
    age (Gompertz's law), so log(mu) is close to a straight line. Fit that
    line to ages 85-100 and continue it. At MAX_AGE everyone dies (qx = 1).
    """
    last_age = int(table["age"].max())
    extra_ages = np.arange(last_age + 1, MAX_AGE + 1)
    extended = {"age": extra_ages}
    fit = table[table["age"] >= fit_from]
    for column in ("male_qx", "female_qx"):
        mu = -np.log(1 - fit[column])                   # force of mortality from qx
        slope, intercept = np.polyfit(fit["age"], np.log(mu), 1)
        q = 1 - np.exp(-np.exp(intercept + slope * extra_ages))
        q[-1] = 1.0
        extended[column] = q
    return pd.concat([table, pd.DataFrame(extended)], ignore_index=True)


# ---------------------------------------------------------------------------
# Yield curves
# ---------------------------------------------------------------------------

def read_boe_spot_curve(xlsx: Path) -> pd.Series:
    """Latest day's spot curve from a Bank of England file: maturity (years) -> rate.

    The '4. spot curve' sheet has maturities across a 'years:' row and one
    row per business day underneath. Rates are in percent.
    """
    raw = pd.read_excel(xlsx, sheet_name="4. spot curve", header=None)
    header_row = raw.index[raw.iloc[:, 0].astype(str).str.strip().eq("years:")][0]
    maturities = pd.to_numeric(raw.iloc[header_row, 1:], errors="coerce")
    # Column A mixes text labels with real dates; keep only the dates
    dates = raw.iloc[:, 0].map(lambda v: pd.Timestamp(v) if isinstance(v, (pd.Timestamp, datetime)) else pd.NaT)
    values = raw.iloc[:, 1:].apply(pd.to_numeric, errors="coerce")
    days = dates.notna() & values.notna().any(axis=1)
    latest = days[days].index[-1]
    curve = pd.Series(values.loc[latest].to_numpy() / 100, index=maturities.to_numpy())
    curve = curve[curve.notna() & curve.index.notna()]
    curve.index.name = "maturity"
    curve.name = dates[latest].date().isoformat()
    return curve


def prepare_curves(folder: Path) -> pd.DataFrame:
    """Nominal gilt and implied inflation spot curves for the same (latest) day."""
    nominal = read_boe_spot_curve(folder / "GLC Nominal daily data current month.xlsx")
    inflation = read_boe_spot_curve(folder / "GLC Inflation daily data current month.xlsx")
    if nominal.name != inflation.name:
        raise ValueError(f"Curves are for different dates: {nominal.name} vs {inflation.name}")
    curves = pd.concat([nominal.rename("nominal_spot"), inflation.rename("inflation_spot")], axis=1)
    curves.insert(0, "curve_date", nominal.name)
    return curves.sort_index().reset_index()


# ---------------------------------------------------------------------------
# Inflation history (RPI, CPI, CPIH)
# ---------------------------------------------------------------------------

# ONS time series IDs: 12-month rate of each index
ONS_INFLATION_SERIES = {"rpi": "czbh", "cpi": "d7g7", "cpih": "l55o"}
ONS_SERIES_URL = "https://www.ons.gov.uk/generator?format=csv&uri=/economy/inflationandpriceindices/timeseries/{id}/mm23"
INFLATION_CSV = Path("assumptions/ons_inflation_history.csv")


def read_ons_monthly_series(csv: Path) -> pd.Series:
    """Monthly values from an ONS time-series CSV (rows like '2026 OCT', '3.6').

    The file also holds annual and quarterly rows and some header lines;
    only the monthly rows are kept.
    """
    raw = pd.read_csv(csv, header=None, names=["period", "value"], dtype=str)
    monthly = raw[raw["period"].str.fullmatch(r"\d{4} [A-Z]{3}", na=False)]
    dates = pd.to_datetime(monthly["period"], format="%Y %b")
    return pd.Series(pd.to_numeric(monthly["value"]).to_numpy() / 100, index=dates)


def prepare_inflation_history(folder: Path) -> pd.DataFrame:
    """RPI, CPI and CPIH 12-month rates by month, side by side."""
    series = {name: read_ons_monthly_series(folder / f"{name}_annual_rate.csv")
              for name in ONS_INFLATION_SERIES}
    history = pd.DataFrame(series).dropna()
    history.index.name = "month"
    return history.reset_index()


# ---------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(description="Download and prepare the ONS and Bank of England data.")
    parser.add_argument("--refresh", action="store_true", help="download the files again even if present")
    args = parser.parse_args()

    ons = download(ONS_URL, RAW / "ons_national_life_tables.xlsx", args.refresh)
    mortality = extend_to_max_age(read_ons_mortality(ons))
    MORTALITY_CSV.parent.mkdir(parents=True, exist_ok=True)
    mortality.to_csv(MORTALITY_CSV, index=False, float_format="%.6f")
    print(f"Mortality: ONS {ONS_PERIOD}, ages 0-{MAX_AGE} -> {MORTALITY_CSV}")

    boe_zip = download(BOE_URL, RAW / "boe_latest_yield_curves.zip", args.refresh)
    with zipfile.ZipFile(boe_zip) as archive:
        archive.extractall(RAW / "boe")
    curves = prepare_curves(RAW / "boe")
    curves.to_csv(CURVES_CSV, index=False, float_format="%.6f")
    print(f"Yield curves: Bank of England, {curves['curve_date'].iloc[0]} -> {CURVES_CSV}")

    for name, series_id in ONS_INFLATION_SERIES.items():
        download(ONS_SERIES_URL.format(id=series_id), RAW / "ons_inflation" / f"{name}_annual_rate.csv", args.refresh)
    history = prepare_inflation_history(RAW / "ons_inflation")
    history.to_csv(INFLATION_CSV, index=False, float_format="%.4f", date_format="%Y-%m")
    print(f"Inflation history: ONS RPI/CPI/CPIH, {history['month'].min():%b %Y} to "
          f"{history['month'].max():%b %Y} -> {INFLATION_CSV}")


if __name__ == "__main__":
    main()
