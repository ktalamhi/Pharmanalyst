from datetime import date, timedelta
from pathlib import Path

import pytest

from exam_demand import analysis
from exam_demand.config import load_config

CONFIG = Path(__file__).resolve().parents[1] / "config" / "keywords.yaml"


def series(start, weeks, fn):
    return [((start + timedelta(weeks=i)).isoformat(), fn(start + timedelta(weeks=i)), False)
            for i in range(weeks)]


def test_summary_yoy_momentum_seasonality():
    start = date(2021, 12, 5)
    # Flat 10 in year 1, 20 in year 2+ (doubling), with a June spike every year.
    def fn(d):
        base = 10 if d <= date(2024, 12, 1) else 20
        return base * 3 if d.month == 6 else base
    pts = series(start, 52 * 4 + 1, fn)
    pts.append(("2025-12-07", 999, True))  # partial point must be ignored
    s = analysis.summarize(pts)
    assert s.peak_months[0] == "Jun"
    assert s.seasonality[5] == pytest.approx(100)
    assert s.yoy == pytest.approx(1.0, abs=0.05)
    assert s.momentum == pytest.approx(1.0, abs=0.05)
    assert 999 not in s.values
    assert s.zero_share == 0


def test_summary_short_history_has_no_yoy():
    pts = series(date(2025, 1, 5), 40, lambda d: 5)
    s = analysis.summarize(pts)
    assert s.yoy is None and s.level == 5


def test_summary_empty_and_zeros():
    assert analysis.summarize([]).level is None
    s = analysis.summarize(series(date(2024, 1, 7), 10, lambda d: 0))
    assert s.zero_share == 1 and s.peak_months == []


def test_new_suggestions():
    assert analysis.new_suggestions({"a", "b"}, None) == []
    assert analysis.new_suggestions({"a", "b", "c"}, {"a"}) == ["b", "c"]


@pytest.mark.parametrize("term,expected", [
    ("nclex pn practice questions", "mpp/NCLEX-PN"),
    ("NCLEX-PN 2026", "mpp/NCLEX-PN"),
    ("nclex rn pharmacology", "mpp/NCLEX-RN"),
    ("nclex questions", "mpp/NCLEX-RN"),
    ("lvn exam", "mpp/NCLEX-PN"),
    ("cna skills test", "mpp/CNA"),
    ("nnaap practice", "mpp/CNA"),
    ("nha phlebotomy exam", "mpp/CPT (Phlebotomy)"),
    ("mpje review", "mpp/MPJE"),
    ("pharmacy technician exam", "mpp/PTCB"),
    ("nremt practice test", "mpp/EMT"),
    ("naplex calculations", "mpp/NAPLEX"),
    ("ccma practice test", "mpp/CMA/CCMA"),
    ("arrt registry review", "mpp/ARRT"),
    ("ecg interpretation", "mpp/EKG"),
    ("tmc exam review", "mpp/RT (TMC)"),
    ("epa 608 core", "epp/EPA 608"),
    ("journeyman electrician exam", "epp/Journeyman Electrician"),
    ("real estate exam", "epp/Real Estate"),
    ("how to bake bread", None),
])
def test_classify_default_config(term, expected):
    assert load_config(CONFIG).classify_term(term) == expected


def test_aggregate_terms_sums_across_videos():
    cfg = load_config(CONFIG)
    rows = [("NCLEX ", 10, 30.0), ("nclex", 5, 10.0), ("ptcb", 3, 6.0)]
    out = analysis.aggregate_terms(rows, cfg.classify_term)
    assert out["nclex"]["views"] == 15 and out["nclex"]["exam"] == "mpp/NCLEX-RN"
    assert out["ptcb"]["minutes"] == 6.0
