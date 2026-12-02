import json

from conftest import FakeResponse, FakeSession
from exam_demand.sources.autocomplete import YouTubeAutocomplete, expand_queries, parse_suggestions


def test_parse_plain_json():
    text = json.dumps(["nclex", ["nclex", "nclex rn", "nclex pharmacology", "nclex rn"]])
    assert parse_suggestions(text) == ["nclex", "nclex rn", "nclex pharmacology"]


def test_parse_jsonp_youtube_client():
    body = json.dumps(["ptcb", [["ptcb exam", 0, [512]], ["ptcb practice test", 0, [512]]], {"k": 1}])
    assert parse_suggestions(f"window.google.ac.h({body})") == ["ptcb exam", "ptcb practice test"]


def test_expand_queries():
    q = expand_queries("naplex", True, ["how to pass {seed}", "{seed} vs"])
    assert q[:3] == ["naplex", "how to pass naplex", "naplex vs"]
    assert q[-1] == "naplex z" and len(q) == 3 + 26


def test_collect_ranks(no_sleep):
    def handler(method, url, params):
        assert params["ds"] == "yt"
        return FakeResponse(200, json.dumps([params["q"], [params["q"] + " 2027", params["q"] + " tips"]]))

    client = YouTubeAutocomplete(session=FakeSession(handler), sleep=no_sleep)
    rows = client.collect("cna exam", False, [])
    assert rows == [("cna exam", "cna exam 2027", 1), ("cna exam", "cna exam tips", 2)]
