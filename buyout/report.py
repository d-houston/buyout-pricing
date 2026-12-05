"""Excel report and cash-flow chart."""

from __future__ import annotations

from dataclasses import asdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")  # draw to files only, no window
import matplotlib.pyplot as plt
import pandas as pd
from openpyxl.drawing.image import Image
from openpyxl.styles import Font

from buyout.config import INCREASES, TRANCHES
from buyout.pricing import Price, duration

TRANCHE_LABELS = {
    "pre88_gmp": "Pre-88 GMP",
    "post88_gmp": "Post-88 GMP",
    "pre97_excess": "Pre-97 excess",
    "post97_excess": "Post-97 excess",
    "post05_excess": "Post-05 excess",
}
# Categorical palette, slots 1-5 in fixed order (validated reference palette)
TRANCHE_COLOURS = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac"]
INK, INK_SECONDARY, GRID, AXIS = "#191919", "#666666", "#e7e7e7", "#c2c2c2"


def describe_increase(rule) -> str:
    if rule.index is None:
        return "Nil" if rule.fixed == 0 else f"Fixed {rule.fixed:.1%}"
    cap = f", capped at {rule.cap:.1%}" if rule.cap is not None else ""
    return f"{rule.index.upper()}, floor {rule.floor:.0%}{cap}"


def by_tranche(result: Price) -> pd.DataFrame:
    members = result.valuation.members
    table = pd.DataFrame({
        "tranche": [TRANCHE_LABELS[t] for t in TRANCHES],
        "increase_in_payment": [describe_increase(INCREASES[t]) for t in TRANCHES],
        "annual_pension": [members[t].sum() for t in TRANCHES],
        "value": [members[f"value_{t}"].sum() for t in TRANCHES],
    })
    table["annuity_factor"] = table["value"] / table["annual_pension"]
    table["share_of_value"] = table["value"] / table["value"].sum()
    return table


def summary(result: Price, sensitivities: pd.DataFrame, curve_source: str) -> pd.DataFrame:
    members = result.valuation.members
    base = sensitivities.iloc[0]
    rows = [
        ("Calculation date", f"{result.valuation.calculation_date:%d %b %Y}"),
        ("Yield curves", curve_source),
        ("Pensioners valued", len(members)),
        ("Pensioners excluded (see sheet)", len(result.valuation.excluded)),
        ("Annual pension in payment (£)", round(members["annual_pension"].sum())),
        ("Value of benefits (£)", round(result.value)),
        (f"Insurer loading {result.basis.insurer_loading:.0%} (£)", round(result.loading)),
        ("Indicative premium (£)", round(result.premium)),
        ("Average annuity factor", round(result.value / members["annual_pension"].sum(), 2)),
        ("Interest-rate duration (years)", round(duration(sensitivities), 1)),
        ("Life expectancy at 65, male (years)", round(base["life_expectancy_65_male"], 1)),
        ("Life expectancy at 65, female (years)", round(base["life_expectancy_65_female"], 1)),
    ]
    return pd.DataFrame(rows, columns=["item", "value"])


def assumptions_table(result: Price) -> pd.DataFrame:
    rows = [(name, str(value)) for name, value in asdict(result.basis).items()]
    rows += [(f"increase: {TRANCHE_LABELS[t]}", describe_increase(INCREASES[t])) for t in TRANCHES]
    rows += [
        ("source: mortality", "ONS National life tables, UK, 2022-2024 (Open Government Licence v3.0)"),
        ("source: yield curves", "Bank of England UK yield curves (nominal and implied inflation spot)"),
        ("source: RPI-CPI gap", "ONS RPI (CZBH) and CPI (D7G7) 12-month rates, average since 2011"),
    ]
    return pd.DataFrame(rows, columns=["assumption", "value"])


def cashflow_chart(result: Price, path: Path, years: int = 60) -> Path:
    """Stacked area of expected payments (member + spouse) by tranche."""
    cf = result.valuation.cashflows.head(years)
    series = [(cf[f"member_{t}"] + cf[f"spouse_{t}"]) / 1e6 for t in TRANCHES]

    fig, ax = plt.subplots(figsize=(9, 4.8), dpi=150)
    ax.stackplot(cf["year"], series, labels=[TRANCHE_LABELS[t] for t in TRANCHES],
                 colors=TRANCHE_COLOURS, edgecolor="#ffffff", linewidth=1.5)
    ax.set_title("Expected pension payments by year and tranche", loc="left", color=INK, fontsize=12)
    ax.set_xlabel("Years from calculation date", color=INK_SECONDARY)
    ax.set_ylabel("£ million a year", color=INK_SECONDARY)
    ax.set_xlim(1, years)
    ax.set_ylim(0, None)
    ax.grid(axis="y", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(AXIS)
    ax.tick_params(colors=INK_SECONDARY, length=0)
    legend = ax.legend(loc="upper right", frameon=False, fontsize=9, reverse=True)
    for text in legend.get_texts():
        text.set_color(INK_SECONDARY)
    fig.tight_layout()
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, facecolor="#ffffff")
    plt.close(fig)
    return path


def _write_sheet(writer: pd.ExcelWriter, df: pd.DataFrame, name: str, money=(), pct=(), factor=()) -> None:
    df.to_excel(writer, sheet_name=name, index=False)
    ws = writer.sheets[name]
    ws.freeze_panes = "A2"
    for cell in ws[1]:
        cell.font = Font(bold=True)
    for column_cells in ws.columns:
        header = str(column_cells[0].value)
        longest = max(len(str(c.value)) for c in column_cells if c.value is not None)
        ws.column_dimensions[column_cells[0].column_letter].width = min(max(longest + 2, len(header) + 3), 70)
        number_format = ("#,##0" if header in money or header.startswith(("value", "member_", "spouse_"))
                         else "0.0%" if header in pct
                         else "0.00" if header in factor else None)
        if number_format:
            for c in column_cells[1:]:
                c.number_format = number_format


def write_report(result: Price, sensitivities: pd.DataFrame, curve_source: str, out: Path) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    chart = cashflow_chart(result, out / "cashflows.png")
    cf = result.valuation.cashflows.copy()
    cf["present_value"] = cf["total"] * cf["discount_factor"]

    path = out / "buyout_pricing_report.xlsx"
    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        _write_sheet(writer, summary(result, sensitivities, curve_source), "Summary")
        _write_sheet(writer, by_tranche(result), "By tranche",
                     money=("annual_pension",), pct=("share_of_value",), factor=("annuity_factor",))
        _write_sheet(writer, sensitivities, "Sensitivities", money=("premium", "change"),
                     pct=("change_pct",), factor=("life_expectancy_65_male", "life_expectancy_65_female"))
        _write_sheet(writer, cf, "Cash flows", money=("total", "member_total", "spouse_total", "present_value"),
                     factor=("discount_factor",))
        _write_sheet(writer, result.valuation.members, "Members",
                     money=("annual_pension", *TRANCHES), factor=("annuity_factor",))
        _write_sheet(writer, result.valuation.excluded, "Excluded")
        _write_sheet(writer, assumptions_table(result), "Assumptions")
        image = Image(chart)
        image.width, image.height = image.width * 0.55, image.height * 0.55
        writer.sheets["Summary"].add_image(image, "D2")
    return path
