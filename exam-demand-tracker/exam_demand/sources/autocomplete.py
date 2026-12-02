"""YouTube search autocomplete: the phrases YouTube suggests as people type.

Suggestions carry no volume, but YouTube only suggests phrases with real search
activity, and the order is YouTube's own ranking. Tracked weekly, new suggestions
show demand that is starting to appear.
"""
from __future__ import annotations

import json
import string
import time

from ..http import make_session, request_with_backoff

URL = "https://suggestqueries.google.com/complete/search"


def parse_suggestions(text: str) -> list[str]:
    """Handle the plain JSON (client=firefox) and JSONP (client=youtube) formats."""
    text = text.strip()
    if not text.startswith("["):
        start, end = text.find("("), text.rfind(")")
        if start < 0 or end < 0:
            raise ValueError(f"Unrecognized autocomplete response: {text[:120]!r}")
        text = text[start + 1:end]
    data = json.loads(text)
    out = []
    for item in data[1]:
        s = item[0] if isinstance(item, list) else item
        if isinstance(s, str) and s not in out:
            out.append(s)
    return out


def expand_queries(seed: str, suffix_letters: bool, templates: list[str]) -> list[str]:
    queries = [seed]
    queries += [t.format(seed=seed) for t in templates]
    if suffix_letters:
        queries += [f"{seed} {c}" for c in string.ascii_lowercase]
    return list(dict.fromkeys(queries))


class YouTubeAutocomplete:
    def __init__(self, session=None, hl: str = "en", gl: str = "us", pause: float = 1.0,
                 sleep=time.sleep):
        self.session = session or make_session()
        self.hl, self.gl, self.pause, self.sleep = hl, gl, pause, sleep

    def suggest(self, query: str) -> list[str]:
        resp = request_with_backoff(
            self.session, "GET", URL,
            params={"client": "firefox", "ds": "yt", "q": query, "hl": self.hl, "gl": self.gl},
            base_delay=10, sleep=self.sleep)
        return parse_suggestions(resp.text)

    def collect(self, seed: str, suffix_letters: bool, templates: list[str]) -> list[tuple[str, str, int]]:
        """Return (query, suggestion, rank) rows for every expansion of a seed."""
        rows = []
        for i, q in enumerate(expand_queries(seed, suffix_letters, templates)):
            if i:
                self.sleep(self.pause)
            for rank, s in enumerate(self.suggest(q), start=1):
                rows.append((q, s, rank))
        return rows
