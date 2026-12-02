"""Turn stored series into planning numbers. Pure functions, no I/O."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from statistics import mean

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


@dataclass
class TrendSummary:
    level: float | None          # mean of last 365 days (group-comparable 0-100 scale)
    yoy: float | None            # last 365 days vs the 365 before, as a fraction
    momentum: float | None       # last 56 days vs the same 56 days a year earlier
    seasonality: list[float | None]   # 12 values, each month's mean as % of the peak month
    peak_months: list[str]
    zero_share: float            # share of points that are 0 (low-resolution warning)
    values: list[float]          # complete points, oldest first, for sparklines


def _complete(points):
    return [(date.fromisoformat(d), v) for d, v, partial in points if not partial]


def _window_mean(pts, start: date, end: date) -> float | None:
    vals = [v for d, v in pts if start < d <= end]
    return mean(vals) if vals else None


def _ratio(a: float | None, b: float | None) -> float | None:
    if a is None or b is None or b <= 0:
        return None
    return a / b - 1


def summarize(points: list[tuple[str, float, bool]]) -> TrendSummary:
    pts = _complete(points)
    if not pts:
        return TrendSummary(None, None, None, [None] * 12, [], 1.0, [])
    last = pts[-1][0]
    year = timedelta(days=365)
    level = _window_mean(pts, last - year, last)
    prior = _window_mean(pts, last - 2 * year, last - year)
    # Requires a full prior year of data, else YoY is meaningless.
    yoy = _ratio(level, prior) if pts[0][0] <= last - 2 * year + timedelta(days=14) else None
    recent = _window_mean(pts, last - timedelta(days=56), last)
    year_ago = _window_mean(pts, last - timedelta(days=364 + 56), last - timedelta(days=364))
    momentum = _ratio(recent, year_ago)

    by_month: dict[int, list[float]] = {}
    for d, v in pts:
        by_month.setdefault(d.month, []).append(v)
    month_means = [mean(by_month[m]) if m in by_month else None for m in range(1, 13)]
    top = max((m for m in month_means if m is not None), default=0)
    seasonality = [None if m is None else (100 * m / top if top else 0.0) for m in month_means]
    ranked = sorted((i for i, m in enumerate(month_means) if m is not None),
                    key=lambda i: month_means[i], reverse=True)
    peak_months = [MONTHS[i] for i in ranked[:2]] if top else []

    zero_share = sum(1 for _, v in pts if v == 0) / len(pts)
    return TrendSummary(level, yoy, momentum, seasonality, peak_months, zero_share,
                        [v for _, v in pts])


def new_suggestions(current: set[str], previous: set[str] | None) -> list[str]:
    if previous is None:
        return []
    return sorted(current - previous)


def aggregate_terms(rows, classify) -> dict[str, dict]:
    """Sum views per search term across videos; attach the exam it maps to.

    rows: iterables of (term, views, minutes). classify: term -> 'grp/exam' or None.
    """
    out: dict[str, dict] = {}
    for term, views, minutes in rows:
        key = term.strip().lower()
        rec = out.setdefault(key, {"term": key, "views": 0, "minutes": 0.0,
                                   "exam": classify(key) or "Unmapped"})
        rec["views"] += views
        rec["minutes"] += minutes
    return out
