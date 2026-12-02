"""Command line: python -m exam_demand <command>."""
from __future__ import annotations

import argparse
import logging
import os
import sys
from datetime import date
from pathlib import Path

from . import db
from .config import Config, load_config

log = logging.getLogger("exam_demand")


def _trends_client(backend: str):
    from .sources.trends import GoogleTrendsWeb, SerpApiTrends
    if backend == "serpapi":
        return SerpApiTrends()
    return GoogleTrendsWeb()


def cmd_trends(cfg: Config, conn, groups: list[str] | None, backend: str | None) -> bool:
    from .sources.trends import fetch_group
    backend = backend or cfg.trends_backend
    ok = True
    for group in cfg.groups:
        if groups and group.key not in groups:
            continue
        order = ["web", "serpapi"] if backend == "auto" else [backend]
        if backend == "auto" and not os.environ.get("SERPAPI_KEY"):
            order = ["web"]
        series, used, last_err = None, None, None
        for b in order:
            try:
                log.info("Trends %s via %s: %d terms", group.key, b, len(group.trend_terms()))
                series = fetch_group(_trends_client(b), group.trend_terms(), group.anchor,
                                     cfg.geo, cfg.timeframe, cfg.property, pause=cfg.trends_pause)
                used = b
                break
            except Exception as e:  # noqa: BLE001 - try the next backend, report at the end
                last_err = e
                log.warning("Trends %s via %s failed: %s", group.key, b, e)
        if series is None:
            log.error("Trends %s: all backends failed (%s)", group.key, last_err)
            ok = False
            continue
        run_id = db.new_run(conn, "trends", {"grp": group.key, "backend": used, "geo": cfg.geo,
                                             "timeframe": cfg.timeframe, "property": cfg.property,
                                             "anchor": group.anchor})
        conn.executemany(
            "INSERT INTO trends_points(run_id, grp, term, date, value, partial) VALUES (?,?,?,?,?,?)",
            [(run_id, group.key, t, d, v, int(p)) for t, pts in series.items() for d, v, p in pts])
        conn.commit()
        log.info("Trends %s: stored run %d", group.key, run_id)
    return ok


def cmd_autocomplete(cfg: Config, conn) -> bool:
    from .sources.autocomplete import YouTubeAutocomplete
    client = YouTubeAutocomplete(hl=cfg.ac_hl, gl=cfg.ac_gl, pause=cfg.ac_pause)
    rows = []
    try:
        for group in cfg.groups:
            for exam in group.exams:
                for seed in exam.seeds:
                    log.info("Autocomplete %s / %s: %s", group.key, exam.name, seed)
                    for q, s, rank in client.collect(seed, cfg.ac_suffix_letters, cfg.ac_templates):
                        rows.append((group.key, exam.name, q, s, rank))
    except Exception as e:  # noqa: BLE001 - a partial snapshot would fake "new" suggestions next run
        log.error("Autocomplete failed, nothing stored: %s", e)
        return False
    run_id = db.new_run(conn, "autocomplete", {"hl": cfg.ac_hl, "gl": cfg.ac_gl})
    conn.executemany("INSERT INTO autocomplete(run_id, grp, exam, query, suggestion, rank) "
                     "VALUES (?,?,?,?,?,?)", [(run_id, *r) for r in rows])
    conn.commit()
    log.info("Autocomplete: stored run %d (%d rows)", run_id, len(rows))
    return True


def cmd_analytics(cfg: Config, conn, channels: list[str] | None) -> bool:
    from .sources import yt_analytics
    ok = True
    for ch in cfg.channels:
        if channels and ch.key not in channels:
            continue
        if not Path(ch.client_secrets).exists():
            log.warning("Analytics %s skipped: %s not found", ch.key, ch.client_secrets)
            continue
        try:
            service = yt_analytics.build_service(ch.client_secrets, ch.token)
            rows = list(yt_analytics.collect(service, ch.top_videos, date.today()))
        except Exception as e:  # noqa: BLE001
            log.error("Analytics %s failed: %s", ch.key, e)
            ok = False
            continue
        run_id = db.new_run(conn, "analytics", {"channel": ch.key, "top_videos": ch.top_videos})
        conn.executemany(
            "INSERT INTO yt_search_terms(run_id, channel, period, start_date, end_date, video_id, "
            "term, views, minutes) VALUES (?,?,?,?,?,?,?,?,?)",
            [(run_id, ch.key, *r) for r in rows])
        conn.commit()
        log.info("Analytics %s: stored run %d (%d rows)", ch.key, run_id, len(rows))
    return ok


def cmd_report(cfg: Config, conn, out: str | None) -> Path:
    from .report import render
    path = Path(out) if out else Path(cfg.report_dir) / f"exam-demand-{date.today().isoformat()}.html"
    path.parent.mkdir(parents=True, exist_ok=True)
    html = render(conn, cfg)
    path.write_text(html, encoding="utf-8")
    (path.parent / "latest.html").write_text(html, encoding="utf-8")
    log.info("Report written: %s", path.resolve())
    return path


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="exam_demand", description=__doc__)
    p.add_argument("--config", default="config/keywords.yaml")
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="cmd", required=True)
    t = sub.add_parser("trends", help="Collect Google Trends interest over time")
    t.add_argument("--group", action="append", help="limit to a group key (repeatable)")
    t.add_argument("--backend", choices=["auto", "web", "serpapi"])
    sub.add_parser("autocomplete", help="Snapshot YouTube autocomplete suggestions")
    a = sub.add_parser("analytics", help="Pull your channels' YouTube search terms (OAuth)")
    a.add_argument("--channel", action="append", help="limit to a channel key (repeatable)")
    r = sub.add_parser("report", help="Write the HTML report")
    r.add_argument("--out")
    sub.add_parser("all", help="trends + autocomplete + analytics, then report")
    args = p.parse_args(argv)

    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    cfg = load_config(args.config)
    conn = db.connect(cfg.db_path)
    ok = True
    if args.cmd == "trends":
        ok = cmd_trends(cfg, conn, args.group, args.backend)
    elif args.cmd == "autocomplete":
        ok = cmd_autocomplete(cfg, conn)
    elif args.cmd == "analytics":
        ok = cmd_analytics(cfg, conn, args.channel)
    elif args.cmd == "report":
        cmd_report(cfg, conn, args.out)
    elif args.cmd == "all":
        ok = cmd_trends(cfg, conn, None, None)
        ok = cmd_autocomplete(cfg, conn) and ok
        ok = cmd_analytics(cfg, conn, None) and ok
        cmd_report(cfg, conn, None)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
