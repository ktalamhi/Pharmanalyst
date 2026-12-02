import json
from datetime import date, timedelta

import pytest


class FakeResponse:
    def __init__(self, status=200, text=""):
        self.status_code = status
        self.text = text

    def json(self):
        return json.loads(self.text)

    def raise_for_status(self):
        if self.status_code >= 400:
            import requests
            raise requests.HTTPError(f"HTTP {self.status_code}")


class FakeSession:
    """Answers requests from a handler(method, url, params) -> FakeResponse."""

    def __init__(self, handler):
        self.handler = handler
        self.calls = []

    def request(self, method, url, params=None, timeout=None):
        self.calls.append((method, url, params))
        return self.handler(method, url, params)


@pytest.fixture
def no_sleep():
    return lambda *_: None


def weekly_dates(n, start=date(2021, 12, 5)):
    return [(start + timedelta(weeks=i)) for i in range(n)]


def to_ts(d):
    from datetime import datetime, timezone
    return str(int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp()))
