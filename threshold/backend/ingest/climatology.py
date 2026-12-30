"""Anomalies against a series' own multi-year mean for the same season.

For a value on date d in season s (calendar month or quarter), the baseline
is the mean, over the OTHER years that have a value in season s, of that
year's mean for s (so every year weighs the same however many samples it
has). The anomaly is value - baseline, and only when at least ``min_years``
other years exist; otherwise it is None (never estimated).
"""
from __future__ import annotations

from datetime import date
from typing import Callable, Hashable, Optional, Sequence

MIN_YEARS = 3


def month_of(d: date) -> int:
    return d.month


def quarter_of(d: date) -> int:
    return (d.month - 1) // 3 + 1


def anomalies(
    points: Sequence[tuple[date, float]],
    season: Callable[[date], Hashable],
    min_years: int = MIN_YEARS,
) -> list[Optional[float]]:
    """One anomaly (or None) per input point, in the same order."""
    samples: dict[tuple[Hashable, int], list[float]] = {}
    for d, v in points:
        samples.setdefault((season(d), d.year), []).append(v)
    yearly = {k: sum(v) / len(v) for k, v in samples.items()}
    out: list[Optional[float]] = []
    for d, v in points:
        s = season(d)
        others = [mean for (ss, year), mean in yearly.items() if ss == s and year != d.year]
        out.append(round(v - sum(others) / len(others), 4) if len(others) >= min_years else None)
    return out
