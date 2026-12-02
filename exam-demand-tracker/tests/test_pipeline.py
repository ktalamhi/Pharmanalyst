"""Database + CLI commands + report, with all network sources stubbed."""
from datetime import date, timedelta
from pathlib import Path

from exam_demand import cli, db
from exam_demand.config import load_config
from exam_demand.report import render
from exam_demand.sources import yt_analytics

CONFIG = Path(__file__).resolve().parents[1] / "config" / "keywords.yaml"


class StubTrends:
    def interest_over_time(self, terms, geo, timeframe, prop):
        start = date(2021, 12, 5)
        out = {}
        for k, t in enumerate(terms):
            out[t] = [((start + timedelta(weeks=i)).isoformat(),
                       float((k + 1) * 10 + (20 if (start + timedelta(weeks=i)).month == 1 else 0)),
                       i == 260) for i in range(261)]
        return out


class StubAutocomplete:
    calls = 0

    def __init__(self, **_):
        pass

    def collect(self, seed, suffix_letters, templates):
        StubAutocomplete.calls += 1
        extra = [(seed, f"{seed} 2027 changes", 3)] if StubAutocomplete.calls > 50 else []
        return [(seed, f"{seed} practice test", 1), (seed, f"{seed} review", 2)] + extra


def test_collect_and_report(monkeypatch, tmp_path):
    cfg = load_config(CONFIG)
    cfg.trends_pause = 0
    conn = db.connect(":memory:")

    monkeypatch.setattr(cli, "_trends_client", lambda backend: StubTrends())
    monkeypatch.setattr("exam_demand.sources.trends.random.uniform", lambda a, b: 0)
    monkeypatch.setattr("exam_demand.sources.trends.time.sleep", lambda *_: None)
    import exam_demand.sources.trends as tr
    orig = tr.fetch_group
    monkeypatch.setattr(tr, "fetch_group", lambda *a, **k: orig(*a, **{**k, "sleep": lambda *_: None}))
    assert cli.cmd_trends(cfg, conn, None, "web")

    monkeypatch.setattr("exam_demand.sources.autocomplete.YouTubeAutocomplete", StubAutocomplete)
    assert cli.cmd_autocomplete(cfg, conn)
    assert cli.cmd_autocomplete(cfg, conn)  # second run -> "new" suggestions appear

    # Analytics rows, inserted directly as the collector would.
    run_id = db.new_run(conn, "analytics", {"channel": "mpp", "top_videos": 25})
    conn.executemany(
        "INSERT INTO yt_search_terms VALUES (?,?,?,?,?,?,?,?,?)",
        [(run_id, "mpp", "current", "2026-11-02", "2026-11-29", "vid1", "nclex pharmacology", 120, 600),
         (run_id, "mpp", "current", "2026-11-02", "2026-11-29", "vid2", "nclex pharmacology", 30, 90),
         (run_id, "mpp", "current", "2026-11-02", "2026-11-29", "vid2", "cna skills <test>", 50, 100),
         (run_id, "mpp", "previous", "2026-10-05", "2026-11-01", "vid1", "nclex pharmacology", 100, 500)])
    conn.commit()

    html = render(conn, cfg)
    assert "MedPrepPrime" in html and "ExamPrepPrime" in html
    assert "NCLEX-RN" in html and "<svg" in html
    assert "2027 changes" in html                    # new autocomplete suggestion surfaced
    assert "cna skills &lt;test&gt;" in html          # escaped
    assert "150" in html                              # 120 + 30 summed across videos
    assert "Jan" in html

    out = cli.cmd_report(cfg, conn, str(tmp_path / "r.html"))
    assert out.exists() and (tmp_path / "latest.html").exists()


def test_report_with_empty_db():
    cfg = load_config(CONFIG)
    html = render(db.connect(":memory:"), cfg)
    assert "No Trends data yet" in html and "No autocomplete data yet" in html


def test_analytics_periods():
    p = yt_analytics.periods(date(2026, 12, 2))
    assert p["current"] == ("2026-11-02", "2026-11-29")
    assert p["previous"] == ("2026-10-05", "2026-11-01")


def test_analytics_collect_queries():
    class Req:
        def __init__(self, resp):
            self.resp = resp

        def execute(self):
            return self.resp

    class Reports:
        def __init__(self):
            self.queries = []

        def query(self, **kw):
            self.queries.append(kw)
            if kw["dimensions"] == "video":
                return Req({"rows": [["vidA", 500]]})
            assert kw["maxResults"] == 25 and kw["filters"].startswith("insightTrafficSourceType==YT_SEARCH")
            return Req({"rows": [["nclex", 40, 200.0]]})

    class Service:
        def __init__(self):
            self.r = Reports()

        def reports(self):
            return self.r

    svc = Service()
    rows = list(yt_analytics.collect(svc, 5, date(2026, 12, 2)))
    assert ("current", "2026-11-02", "2026-11-29", "", "nclex", 40, 200.0) in rows
    assert ("previous", "2026-10-05", "2026-11-01", "vidA", "nclex", 40, 200.0) in rows
    assert any(q.get("filters", "").endswith(";video==vidA") for q in svc.r.queries)
