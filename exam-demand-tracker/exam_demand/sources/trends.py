"""Google Trends interest over time, with YouTube Search as the default property.

Two backends share one interface, interest_over_time(terms, geo, timeframe, prop):
  * GoogleTrendsWeb : the JSON endpoints behind trends.google.com (free, unofficial,
                      rate-limited; the same calls pytrends makes).
  * SerpApiTrends   : SerpApi's google_trends engine (paid, stable).
Both return {term: [(iso_date, value, partial), ...]}.

Trends scales each request of up to 5 terms to 0-100 on its own. To compare more
than 5 terms, every batch carries the same anchor term and batches are rescaled so
the anchor lines up (normalize_batches).
"""
from __future__ import annotations

import json
import os
import random
import time
from datetime import datetime, timezone

from ..http import make_session, request_with_backoff

Point = tuple[str, float, bool]
Series = dict[str, list[Point]]

MAX_TERMS = 5


def _iso(ts: str | int) -> str:
    return datetime.fromtimestamp(int(ts), tz=timezone.utc).date().isoformat()


def _strip_xssi(text: str) -> dict:
    """Trends prefixes JSON with )]}' junk; parse from the first brace."""
    i = text.find("{")
    if i < 0:
        raise ValueError(f"No JSON in Trends response: {text[:120]!r}")
    return json.loads(text[i:])


def parse_multiline(data: dict, terms: list[str]) -> Series:
    """Parse widgetdata/multiline JSON into per-term series."""
    out: Series = {t: [] for t in terms}
    for row in data["default"]["timelineData"]:
        date = _iso(row["time"])
        partial = bool(row.get("isPartial", False))
        for term, value in zip(terms, row["value"]):
            out[term].append((date, float(value), partial))
    return out


def parse_serpapi(data: dict, terms: list[str]) -> Series:
    """Parse SerpApi google_trends TIMESERIES JSON into per-term series."""
    if "error" in data:
        raise RuntimeError(f"SerpApi: {data['error']}")
    out: Series = {t: [] for t in terms}
    lookup = {t.lower(): t for t in terms}
    for row in data["interest_over_time"]["timeline_data"]:
        date = _iso(row["timestamp"])
        partial = bool(row.get("partial_data", False))
        for v in row["values"]:
            term = lookup.get(v["query"].lower())
            if term is not None:
                out[term].append((date, float(v.get("extracted_value", 0)), partial))
    return out


class GoogleTrendsWeb:
    BASE = "https://trends.google.com/trends/api"

    def __init__(self, session=None, hl: str = "en-US", tz: int = 300, sleep=time.sleep):
        self.session = session or make_session()
        self.hl, self.tz, self.sleep = hl, tz, sleep
        self._warm = False

    def _warmup(self, geo: str):
        # Trends wants its NID cookie before it answers API calls.
        if not self._warm:
            request_with_backoff(self.session, "GET", "https://trends.google.com/",
                                 params={"geo": geo}, sleep=self.sleep)
            self._warm = True

    def interest_over_time(self, terms: list[str], geo: str, timeframe: str, prop: str) -> Series:
        if not 1 <= len(terms) <= MAX_TERMS:
            raise ValueError(f"1-{MAX_TERMS} terms per request")
        self._warmup(geo)
        req = {
            "comparisonItem": [{"keyword": t, "geo": geo, "time": timeframe} for t in terms],
            "category": 0,
            "property": "" if prop == "web" else prop,
        }
        explore = _strip_xssi(request_with_backoff(
            self.session, "POST", f"{self.BASE}/explore",
            params={"hl": self.hl, "tz": self.tz, "req": json.dumps(req)}, sleep=self.sleep).text)
        widget = next((w for w in explore.get("widgets", []) if w.get("id") == "TIMESERIES"), None)
        if widget is None:
            raise RuntimeError("Trends returned no TIMESERIES widget")
        data = _strip_xssi(request_with_backoff(
            self.session, "GET", f"{self.BASE}/widgetdata/multiline",
            params={"hl": self.hl, "tz": self.tz, "req": json.dumps(widget["request"]),
                    "token": widget["token"]}, sleep=self.sleep).text)
        return parse_multiline(data, terms)


class SerpApiTrends:
    URL = "https://serpapi.com/search.json"

    def __init__(self, api_key: str | None = None, session=None, sleep=time.sleep):
        self.api_key = api_key or os.environ.get("SERPAPI_KEY")
        if not self.api_key:
            raise RuntimeError("SERPAPI_KEY is not set")
        self.session = session or make_session()
        self.sleep = sleep

    def interest_over_time(self, terms: list[str], geo: str, timeframe: str, prop: str) -> Series:
        if not 1 <= len(terms) <= MAX_TERMS:
            raise ValueError(f"1-{MAX_TERMS} terms per request")
        params = {"engine": "google_trends", "q": ",".join(terms), "geo": geo, "date": timeframe,
                  "data_type": "TIMESERIES", "api_key": self.api_key}
        if prop != "web":
            params["gprop"] = prop
        resp = request_with_backoff(self.session, "GET", self.URL, params=params,
                                    base_delay=5, sleep=self.sleep)
        return parse_serpapi(resp.json(), terms)


def make_batches(terms: list[str], anchor: str, size: int = MAX_TERMS) -> list[list[str]]:
    others = [t for t in dict.fromkeys(terms) if t != anchor]
    step = size - 1
    return [[anchor] + others[i:i + step] for i in range(0, len(others), step)] or [[anchor]]


def normalize_batches(results: list[Series], anchor: str) -> Series:
    """Rescale batches so the shared anchor matches batch 0, then scale all to peak 100."""
    ref = sum(v for _, v, _ in results[0][anchor])
    if ref <= 0:
        raise ValueError(f"Anchor '{anchor}' has no data; choose a higher-volume anchor")
    merged: Series = {}
    for res in results:
        total = sum(v for _, v, _ in res[anchor])
        if total <= 0:
            raise ValueError(f"Anchor '{anchor}' is all zero in a batch; cannot align batches")
        scale = ref / total
        for term, pts in res.items():
            if term not in merged:
                merged[term] = [(d, v * scale, p) for d, v, p in pts]
    peak = max((v for pts in merged.values() for _, v, _ in pts), default=0) or 1
    return {t: [(d, round(v * 100 / peak, 3), p) for d, v, p in pts] for t, pts in merged.items()}


def fetch_group(client, terms: list[str], anchor: str, geo: str, timeframe: str, prop: str,
                pause: float = 20.0, sleep=time.sleep) -> Series:
    results = []
    for i, batch in enumerate(make_batches(terms, anchor)):
        if i:
            sleep(pause + random.uniform(0, pause / 2))
        results.append(client.interest_over_time(batch, geo, timeframe, prop))
    return normalize_batches(results, anchor)
