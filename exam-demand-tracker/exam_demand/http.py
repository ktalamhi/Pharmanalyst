"""Shared HTTP session with backoff for 429 and 5xx responses."""
from __future__ import annotations

import random
import time

import requests

USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")


def make_session() -> requests.Session:
    s = requests.Session()
    s.headers.update({"User-Agent": USER_AGENT, "Accept-Language": "en-US,en;q=0.9"})
    return s


def request_with_backoff(session, method: str, url: str, *, params=None, retries: int = 4,
                         base_delay: float = 30.0, sleep=time.sleep, timeout: float = 30.0):
    """Send a request; on 429/5xx wait base_delay * 2^attempt (+ jitter) and retry."""
    for attempt in range(retries + 1):
        resp = session.request(method, url, params=params, timeout=timeout)
        if resp.status_code == 429 or resp.status_code >= 500:
            if attempt == retries:
                resp.raise_for_status()
            sleep(base_delay * 2 ** attempt + random.uniform(0, 5))
            continue
        resp.raise_for_status()
        return resp
    raise RuntimeError("unreachable")
