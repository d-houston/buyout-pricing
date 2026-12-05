# Buy-in / buy-out pricing estimator

[![tests](https://github.com/d-houston/buyout-pricing/actions/workflows/tests.yml/badge.svg)](https://github.com/d-houston/buyout-pricing/actions/workflows/tests.yml)
![Python](https://img.shields.io/badge/python-3.11%2B-blue)

An indicative estimate of what an insurer might charge to take on a UK
defined benefit scheme's pensioners: projecting each member's pension,
tranche by tranche, allowing for survival, spouse's pensions and statutory
increases, and discounting at gilt yields. Built entirely from public data.

> **An indicative estimate, not an insurer's quote.** All membership data is
> synthetic. The method is textbook actuarial maths, built from scratch with
> public data. No employer's tools, data, assumptions or client information
> were used.

## The problem

When a pension scheme insures its pensioners through a buy-in or buy-out,
the price depends on four things: how long members live, how their pensions
increase, what spouse's pensions are payable, and interest rates. UK
pensions are split into **tranches** with different statutory increase
rules, so each has to be valued separately. This project does that from
member-level data and shows how sensitive the price is to each assumption.

## What it does

1. **Downloads public data:** ONS life tables, ONS RPI/CPI/CPIH history and
   the Bank of England's gilt and implied-inflation curves.
2. **Values each pensioner, tranche by tranche**, year by year: pension x
   increases x probability of payment, discounted at gilt yields.
3. **Prices it:** value plus an insurer loading for expenses and profit.
4. **Tests the sensitivities:** 11 changed assumptions, each fully revalued.
5. **Reports:** Excel workbook (summary, by tranche, sensitivities, cash
   flows, member values, exclusions, assumptions) and a cash-flow chart.

## Results

Sample scheme: 620 synthetic pensioners, £20.5m a year of pension, priced on
the Bank of England curves for 3 December 2026.

| | |
|---|---|
| Value of benefits | £247.0m |
| Insurer loading (2%) | £4.9m |
| **Indicative premium** | **£251.9m** |
| Average annuity factor | 12.0 |
| Interest-rate duration | 10.2 years |
| Life expectancy at 65 (male / female) | 21.9 / 24.5 years |

![Expected pension payments by year and tranche](docs/cashflows.png)

### By tranche

| Tranche | Increase in payment | Pension | Value | Annuity factor |
|---|---|---|---|---|
| Pre-88 GMP | Nil | £1.58m | £11.0m | 7.0 |
| Post-88 GMP | CPI, 0% to 3% | £2.78m | £27.3m | 9.8 |
| Pre-97 excess | Fixed 3% (scheme rules; assumed) | £6.82m | £59.9m | 8.8 |
| Post-97 excess | RPI, 0% to 5% | £3.63m | £52.2m | 14.4 |
| Post-05 excess | RPI, 0% to 2.5% | £5.72m | £96.5m | 16.9 |

Annuity factors differ partly because of the increase rules and partly
because of *who* holds each tranche: the older tranches belong to older
members with fewer years of payments ahead.

### Sensitivities

| Scenario | Change in premium |
|---|---|
| Gilt yields -0.5% / +0.5% | +5.3% / -4.9% |
| Base mortality 80% / 100% of ONS (base 90%) | +4.1% / -3.6% |
| Improvements 2.0% / 1.0% a year (base 1.5%) | +2.7% / -2.5% |
| RPI inflation +0.5% / -0.5% | +1.2% / -1.5% |
| Proportion married +10 points | +1.1% |
| RPI-CPI gap 0.8% / 1.2% (base 1.0%) | 0.0% / 0.0% |

- **Interest rates dominate:** a 1% change in gilt yields moves the price by
  about 10% (the duration).
- **Inflation is lopsided because of the caps.** With RPI around 3.2%, the
  post-05 tranche is already at its 2.5% cap and post-88 GMP reaches its 3%
  cap after 2030, so higher inflation adds little but lower inflation cuts
  increases straight away.
- **The RPI-CPI gap barely matters here:** only post-88 GMP is CPI-linked,
  and the gap only applies until RPI reform in 2030.

## Method and assumptions

All assumptions are in [`buyout/config.py`](buyout/config.py) and are
illustrative, not market pricing.

| Assumption | Basis | Source |
|---|---|---|
| Base mortality | 90% of ONS 2022-24 national life table (scheme members live longer than the population); extended from 100 to 120 with a Gompertz fit | ONS |
| Future improvements | Death rates fall 1.5% a year from 2023 | Simple stand-in for the CMI model |
| Discount rate | Bank of England nominal gilt spot curve (continuously compounded), flat beyond 40 years | Bank of England |
| RPI | Bank of England implied inflation spot curve | Bank of England |
| CPI | RPI less 1.0% until RPI reform (Feb 2030), then RPI | 1.0% = ONS average RPI-CPI gap since 2011; CPIH-CPI averages about 0 |
| Spouse's pension | 50%; 80% of men and 70% of women have a spouse; husbands 3 years older | Proportion-married approach |
| Insurer loading | 2% of the value | Illustrative |

**GMP before GMP age.** For pensioners below GMP age (65 men, 60 women) the
GMP is not increased until GMP age. From GMP age the GMP in payment is the
**GMP @ GMP age** from the data, increasing under the GMP rules from then on.
GMP equalisation and Barber rectification are assumed to have been done
already.

**Simplifications:**
- member and spouse lifetimes are independent;
- increases are applied in full on each anniversary of the calculation date;
- caps and floors are applied to *expected* inflation, ignoring the extra
  cost of a cap or floor when inflation is uncertain (an option-pricing
  refinement);
- payments are made mid-year, as a stand-in for monthly payments;
- the sample's tranche split is illustrative (pension shared out by service
  in each period; GMP is 40% of contracted-out pension).

**Not in an insurer's real price:** capital requirements (Solvency UK), the
actual assets backing the liabilities, reinsurance, detailed scheme-specific
mortality (postcode, pension size), expenses by member, and market
competition.

## Data

| Data | Where | Licence / reuse |
|---|---|---|
| ONS National life tables, UK | [`assumptions/ons_mortality.csv`](assumptions/ons_mortality.csv) (tidied) | Open Government Licence v3.0 |
| ONS RPI, CPI, CPIH 12-month rates | [`assumptions/ons_inflation_history.csv`](assumptions/ons_inflation_history.csv) | Open Government Licence v3.0 |
| Bank of England yield curves | Downloaded locally by `python -m buyout.data`; **not in this repo** | Bank of England terms (not redistributed) |
| Membership | [`examples/membership_sample.csv`](examples/membership_sample.csv): synthetic, from the [pension-data-quality](https://github.com/d-houston/pension-data-quality) generator, plus tranche columns | Synthetic |

Contains public sector information licensed under the Open Government Licence v3.0.

The membership file uses the same format as the
[pension-data-quality](https://github.com/d-houston/pension-data-quality)
project, so the two fit together: **check and clean the data, then price
it.** Tranche columns: `pre88_gmp`, `post88_gmp`, `pre97_excess`,
`post97_excess`, `post05_excess` (adding up to `annual_pension`), plus
`pre88_gmp_at_gmp_age` and `post88_gmp_at_gmp_age`.

## How to run it

Requires Python 3.11+.

```bash
python -m venv .venv
.venv\Scripts\activate            # Windows (macOS/Linux: source .venv/bin/activate)
pip install -r requirements.txt

python -m buyout.data             # download ONS and Bank of England data
python -m buyout                  # price the sample pensioners -> output/
python -m buyout --membership my_file.csv --out results
pytest                            # run the tests
```

Without the Bank of England download, `python -m buyout` still runs on flat
illustrative curves (4.5% gilts, 3.0% RPI) and says so in the report.

## Project structure

```
buyout/
├── config.py       every assumption, tranche dates and increase rules
├── data.py         downloads and tidies ONS and Bank of England data
├── sample.py       tranche split and GMP @ GMP age for the synthetic sample
├── assumptions.py  survival probabilities, discount factors, RPI and CPI
├── valuation.py    the engine: values each pensioner by tranche
├── pricing.py      premium, sensitivities, duration
├── report.py       Excel report and chart
└── __main__.py     runs it all
tests/              22 pytest tests, including hand-checked values
```

## Testing

The engine is checked against answers worked out independently:
- with no deaths before 120, the value equals a simple discounted sum;
- a full pensioner (tranches, spouse, improvements) matches a plain
  year-by-year loop to 9 significant figures;
- the GMP stays flat until GMP age and then pays the GMP @ GMP age amount;
- ONS life expectancy at 65 is reproduced (18.7 men, 21.2 women).

## What I'd do next

- **Deferred members:** revaluation to retirement by tranche (GMP at fixed
  rate, excess at CPI capped at 5% or 2.5%), then payment from retirement.
- Price the caps and floors on inflation properly (option pricing).
- A guarantee period, and pensions paid monthly rather than mid-year.
- Read insurer-style data templates directly.
