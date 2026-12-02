"""Your own channel's YouTube search terms, from the YouTube Analytics API.

This is the only source here that is YouTube's real data rather than an index or
an estimate: the search terms that led viewers to your videos, with views and
watch time. YouTube caps this report at the top 25 terms per query, so we query
the whole channel and then each of the top N videos to widen coverage.

Needs: pip install -e ".[analytics]" and an OAuth Desktop client JSON.
"""
from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

SCOPES = ["https://www.googleapis.com/auth/yt-analytics.readonly"]
SEARCH_FILTER = "insightTrafficSourceType==YT_SEARCH"
DATA_LAG_DAYS = 3  # Analytics data settles 2-3 days behind


def build_service(client_secrets: str, token_path: str):
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build

    creds = None
    token = Path(token_path)
    if token.exists():
        creds = Credentials.from_authorized_user_file(str(token), SCOPES)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file(client_secrets, SCOPES)
            creds = flow.run_local_server(port=0)
        token.parent.mkdir(parents=True, exist_ok=True)
        token.write_text(creds.to_json(), encoding="utf-8")
    return build("youtubeAnalytics", "v2", credentials=creds, cache_discovery=False)


def periods(today: date | None = None, days: int = 28) -> dict[str, tuple[str, str]]:
    """Current and previous windows of `days` days, ending DATA_LAG_DAYS ago."""
    today = today or date.today()
    end = today - timedelta(days=DATA_LAG_DAYS)
    start = end - timedelta(days=days - 1)
    prev_end = start - timedelta(days=1)
    prev_start = prev_end - timedelta(days=days - 1)
    return {"current": (start.isoformat(), end.isoformat()),
            "previous": (prev_start.isoformat(), prev_end.isoformat())}


def search_terms(service, start: str, end: str, video_id: str | None = None) -> list[tuple[str, int, float]]:
    filters = SEARCH_FILTER + (f";video=={video_id}" if video_id else "")
    resp = service.reports().query(
        ids="channel==MINE", startDate=start, endDate=end,
        metrics="views,estimatedMinutesWatched", dimensions="insightTrafficSourceDetail",
        filters=filters, maxResults=25, sort="-views",
    ).execute()
    return [(r[0], int(r[1]), float(r[2])) for r in resp.get("rows") or []]


def top_videos(service, start: str, end: str, n: int) -> list[str]:
    if n <= 0:
        return []
    resp = service.reports().query(
        ids="channel==MINE", startDate=start, endDate=end, metrics="views",
        dimensions="video", maxResults=min(n, 200), sort="-views",
    ).execute()
    return [r[0] for r in resp.get("rows") or []]


def collect(service, top_n: int, today: date | None = None):
    """Yield (period, start, end, video_id, term, views, minutes) rows."""
    for period, (start, end) in periods(today).items():
        for term, views, minutes in search_terms(service, start, end):
            yield period, start, end, "", term, views, minutes
        for vid in top_videos(service, start, end, top_n):
            for term, views, minutes in search_terms(service, start, end, vid):
                yield period, start, end, vid, term, views, minutes
