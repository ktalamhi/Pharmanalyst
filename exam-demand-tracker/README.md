# Exam Demand Tracker

Weekly YouTube search-demand tracking for the MedPrepPrime and ExamPrepPrime exam lists.
It collects three data sources into SQLite and writes one self-contained HTML report.

| Source | What it tells you | Real numbers? | Cost |
|---|---|---|---|
| **Google Trends, YouTube Search property** | 5-year weekly interest per exam, year-over-year change, recent momentum, seasonality | Relative index (0–100), comparable within a brand group | Free (unofficial endpoint) or SerpApi |
| **YouTube autocomplete** | Phrases YouTube suggests for each seed, and which are **new** since last week | No volumes; YouTube's own ranking | Free |
| **YouTube Analytics API (your channels)** | Search terms that brought viewers to your videos, by exam, vs the prior 28 days | **Yes**: YouTube's real views and watch time | Free (OAuth) |

## Setup (Windows)

```powershell
cd exam-demand-tracker
py -m venv .venv
.venv\Scripts\activate
pip install -e ".[analytics]"
```

Edit `config/keywords.yaml` to set exams, trend terms, autocomplete seeds and regexes.

### YouTube Analytics (once per channel)
1. In Google Cloud Console, create a project and enable the **YouTube Analytics API**.
2. Under **APIs & Services → OAuth consent screen**, set the app to External, add yourself as a test user,
   then under **Credentials** create an OAuth client ID of type **Desktop app**.
3. Save the JSON as `secrets/client_secret.json`.
4. Run `python -m exam_demand analytics --channel mpp`. A browser opens: sign in and pick the
   **MedPrepPrime** channel (the brand account). The token is saved to `secrets/token_mpp.json`.
   Repeat for `epp` after uncommenting it in the config.

`secrets/`, `data/`, `reports/` and `logs/` are git-ignored.

## Run

```powershell
python -m exam_demand trends          # Google Trends (both groups)
python -m exam_demand autocomplete    # YouTube autocomplete snapshot
python -m exam_demand analytics       # your channels' search terms
python -m exam_demand report          # reports/exam-demand-YYYY-MM-DD.html + reports/latest.html
python -m exam_demand all             # everything, then the report
```

Exit code is 1 if any source failed. The report is still written from whatever data exists.

### Weekly schedule
```powershell
schtasks /Create /SC WEEKLY /D MON /ST 06:17 /TN "ExamDemandTracker" ^
  /TR "\"C:\path\to\exam-demand-tracker\scripts\run_weekly.bat\""
```
Logs go to `logs/run.log`.

## How the Trends numbers work

Google Trends scales every request of up to five terms so that its own peak is 100. To compare
12 exams, each batch carries the group's **anchor** term (`nclex` for MPP, `epa 608` for EPP), and
the batches are rescaled so the anchor lines up, then the whole group is rescaled to peak = 100.
Values are integers before rescaling, so a term far smaller than the anchor rounds to 0 in most
weeks. The report flags such terms as **low res**. If that happens, move small terms to their
own group with a smaller anchor.

- **Relative demand**: mean of the last 12 months on the group scale.
- **Year over year**: last 365 days vs the 365 before (needs 2 full years of data).
- **Last 8 wk vs same 8 wk last yr**: seasonally fair momentum.
- **Seasonality**: each month's average as a % of the exam's best month. Publish 4–6 weeks before the peak.

### Backends
- `web` (default): the JSON endpoints behind trends.google.com, the same calls pytrends made.
  It is free but rate-limited: the app waits `pause_seconds` between batches and backs off on HTTP 429.
- `serpapi`: set `SERPAPI_KEY` in the environment. With `backend: auto`, SerpApi is used only if the web call fails.
- The official **Google Trends API** (alpha) can be added as a third backend once access is granted.
  It only needs an `interest_over_time(terms, geo, timeframe, prop)` method.

## Tests
```powershell
pip install -e ".[dev]"
pytest
```
All network calls are stubbed in tests.
