import json

import pytest

from conftest import FakeResponse, FakeSession, to_ts, weekly_dates
from exam_demand.http import request_with_backoff
from exam_demand.sources import trends


def multiline_payload(terms, rows):
    """rows: list of (date, [values...]); last row partial."""
    timeline = []
    for i, (d, vals) in enumerate(rows):
        item = {"time": to_ts(d), "formattedTime": str(d), "value": vals, "hasData": [True] * len(vals)}
        if i == len(rows) - 1:
            item["isPartial"] = True
        timeline.append(item)
    return ")]}',\n" + json.dumps({"default": {"timelineData": timeline}})


def test_make_batches_anchor_in_every_batch():
    terms = ["a", "b", "c", "d", "e", "f", "g", "a"]
    batches = trends.make_batches(terms, "a")
    assert batches == [["a", "b", "c", "d", "e"], ["a", "f", "g"]]
    assert all(len(b) <= trends.MAX_TERMS for b in batches)


def test_make_batches_anchor_only():
    assert trends.make_batches(["a"], "a") == [["a"]]


def test_normalize_batches_aligns_on_anchor():
    d = ["2024-01-07", "2024-01-14"]
    # Truth: anchor=50, x=100, y=25. Batch 2 was scaled so the anchor reads 100.
    b1 = {"anchor": [(d[0], 50, False), (d[1], 50, False)], "x": [(d[0], 100, False), (d[1], 100, False)]}
    b2 = {"anchor": [(d[0], 100, False), (d[1], 100, False)], "y": [(d[0], 50, False), (d[1], 50, False)]}
    out = trends.normalize_batches([b1, b2], "anchor")
    assert out["x"][0][1] == 100
    assert out["anchor"][0][1] == 50
    assert out["y"][0][1] == 25


def test_normalize_rejects_zero_anchor():
    b = {"anchor": [("2024-01-07", 0, False)], "x": [("2024-01-07", 10, False)]}
    with pytest.raises(ValueError, match="higher-volume anchor"):
        trends.normalize_batches([b], "anchor")


def test_google_trends_web_flow(no_sleep):
    days = weekly_dates(3)
    terms = ["nclex", "ptcb"]

    def handler(method, url, params):
        if url == "https://trends.google.com/":
            return FakeResponse(200, "<html></html>")
        if url.endswith("/explore"):
            req = json.loads(params["req"])
            assert req["property"] == "youtube"
            assert [c["keyword"] for c in req["comparisonItem"]] == terms
            widgets = [{"id": "GEO_MAP"}, {"id": "TIMESERIES", "token": "tok", "request": {"x": 1}}]
            return FakeResponse(200, ")]}'\n" + json.dumps({"widgets": widgets}))
        if url.endswith("/widgetdata/multiline"):
            assert params["token"] == "tok"
            return FakeResponse(200, multiline_payload(terms, [(d, [80, 20]) for d in days]))
        raise AssertionError(url)

    session = FakeSession(handler)
    client = trends.GoogleTrendsWeb(session=session, sleep=no_sleep)
    out = client.interest_over_time(terms, "US", "today 5-y", "youtube")
    assert [v for _, v, _ in out["nclex"]] == [80, 80, 80]
    assert out["ptcb"][0][0] == days[0].isoformat()
    assert out["ptcb"][-1][2] is True  # partial flag kept
    assert [c[0] for c in session.calls] == ["GET", "POST", "GET"]


def test_web_property_sends_empty_string(no_sleep):
    seen = {}

    def handler(method, url, params):
        if url.endswith("/explore"):
            seen["prop"] = json.loads(params["req"])["property"]
            return FakeResponse(200, json.dumps({"widgets": [{"id": "TIMESERIES", "token": "t", "request": {}}]}))
        if url.endswith("/multiline"):
            return FakeResponse(200, multiline_payload(["a"], [(weekly_dates(1)[0], [1])]))
        return FakeResponse(200, "")

    trends.GoogleTrendsWeb(session=FakeSession(handler), sleep=no_sleep).interest_over_time(
        ["a"], "US", "today 5-y", "web")
    assert seen["prop"] == ""


def test_serpapi_parse_and_params(no_sleep):
    d = weekly_dates(2)
    payload = {"interest_over_time": {"timeline_data": [
        {"timestamp": to_ts(d[0]), "values": [{"query": "nclex", "extracted_value": 70},
                                              {"query": "ptcb", "extracted_value": 10}]},
        {"timestamp": to_ts(d[1]), "partial_data": True,
         "values": [{"query": "nclex", "extracted_value": 75}, {"query": "ptcb", "extracted_value": 12}]},
    ]}}

    def handler(method, url, params):
        assert params["gprop"] == "youtube" and params["q"] == "nclex,ptcb"
        return FakeResponse(200, json.dumps(payload))

    client = trends.SerpApiTrends(api_key="k", session=FakeSession(handler), sleep=no_sleep)
    out = client.interest_over_time(["nclex", "ptcb"], "US", "today 5-y", "youtube")
    assert out["ptcb"] == [(d[0].isoformat(), 10.0, False), (d[1].isoformat(), 12.0, True)]


def test_fetch_group_end_to_end(no_sleep):
    class Stub:
        def interest_over_time(self, terms, geo, timeframe, prop):
            truth = {"A": 40, "b": 80, "c": 10, "d": 5, "e": 2, "f": 20}
            peak = max(truth[t] for t in terms)
            return {t: [("2024-01-07", round(truth[t] * 100 / peak), False)] for t in terms}

    out = trends.fetch_group(Stub(), ["A", "b", "c", "d", "e", "f"], "A", "US", "x", "youtube", sleep=no_sleep)
    assert out["b"][0][1] == 100
    assert out["f"][0][1] == pytest.approx(25, abs=0.5)
    assert out["A"][0][1] == pytest.approx(50, abs=0.5)


def test_backoff_retries_429_then_succeeds():
    responses = iter([FakeResponse(429), FakeResponse(503), FakeResponse(200, "ok")])
    waits = []
    session = FakeSession(lambda *a: next(responses))
    resp = request_with_backoff(session, "GET", "u", base_delay=1, sleep=waits.append)
    assert resp.text == "ok" and len(waits) == 2 and waits[1] >= 2


def test_backoff_gives_up():
    import requests
    session = FakeSession(lambda *a: FakeResponse(429))
    with pytest.raises(requests.HTTPError):
        request_with_backoff(session, "GET", "u", retries=2, base_delay=0, sleep=lambda *_: None)
    assert len(session.calls) == 3
