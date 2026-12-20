"""Shared plotting style and helpers.

One palette and one set of axis conventions across all five notebooks, so the
figures read as a single report rather than five different ones.
"""

from __future__ import annotations

import matplotlib as mpl
import matplotlib.pyplot as plt
import pandas as pd

from . import config as cfg

# A restrained categorical palette: one accent for the primary series, muted
# supporting tones, and a single warm colour reserved for "bad" states so that
# churn/loss always reads the same way across figures.
PALETTE = {
    "primary": "#2A6F97",
    "secondary": "#61A5C2",
    "muted": "#A9D6E5",
    "accent": "#F4A259",
    "warn": "#BC4749",
    "good": "#5C8001",
    "grey": "#8D99AE",
}

COHORT_COLORS = {
    "First Service Count": PALETTE["primary"],
    "Retained Service Count": PALETTE["good"],
    "Return From Passive Count": PALETTE["accent"],
    "Return From Lost Count": PALETTE["warn"],
}

SEQUENCE = [
    PALETTE["primary"],
    PALETTE["accent"],
    PALETTE["good"],
    PALETTE["warn"],
    PALETTE["secondary"],
    PALETTE["grey"],
    PALETTE["muted"],
]


def set_style() -> None:
    """Apply the project-wide matplotlib defaults. Call once per notebook."""
    mpl.rcParams.update(
        {
            "figure.figsize": (11, 5),
            "figure.dpi": 110,
            "savefig.dpi": 150,
            "savefig.bbox": "tight",
            "font.size": 10.5,
            "axes.titlesize": 13,
            "axes.titleweight": "600",
            "axes.titlelocation": "left",
            "axes.titlepad": 12,
            "axes.labelsize": 10,
            "axes.spines.top": False,
            "axes.spines.right": False,
            "axes.edgecolor": "#CED4DA",
            "axes.grid": True,
            "axes.grid.axis": "y",
            "grid.color": "#E9ECEF",
            "grid.linewidth": 0.8,
            "legend.frameon": False,
            "axes.prop_cycle": mpl.cycler(color=SEQUENCE),
        }
    )


def annotate_covid(ax, label: str = "COVID-19 lockdown") -> None:
    """Shade the Istanbul lockdown months that dominate the 2020 series."""
    ax.axvspan(
        pd.Period("2020-04", "M").ordinal - pd.Period("2019-01", "M").ordinal - 0.5,
        pd.Period("2020-06", "M").ordinal - pd.Period("2019-01", "M").ordinal - 0.5,
        color=PALETTE["warn"],
        alpha=0.07,
        zorder=0,
    )
    ax.text(
        pd.Period("2020-05", "M").ordinal - pd.Period("2019-01", "M").ordinal - 1.0,
        ax.get_ylim()[1] * 0.94,
        label,
        fontsize=8.5,
        color=PALETTE["warn"],
        ha="center",
    )


def save(fig, name: str) -> str:
    """Persist a figure under ``reports/figures`` and return its path."""
    cfg.FIGURES.mkdir(parents=True, exist_ok=True)
    path = cfg.FIGURES / f"{name}.png"
    fig.savefig(path)
    return str(path.relative_to(cfg.PROJECT_ROOT))


def pct_axis(ax) -> None:
    ax.yaxis.set_major_formatter(mpl.ticker.PercentFormatter(xmax=1.0))


def thousands_axis(ax) -> None:
    ax.yaxis.set_major_formatter(
        mpl.ticker.FuncFormatter(lambda v, _: f"{v:,.0f}")
    )
