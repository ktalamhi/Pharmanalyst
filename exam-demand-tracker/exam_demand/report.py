"""Render a self-contained HTML report (no external assets) from the database."""
from __future__ import annotations

import json
from datetime import datetime
from html import escape

from . import analysis
from .analysis import MONTHS
from .config import Config
from .db import latest_runs

# Sequential ramps for the seasonality heatmap: one hue (MPP teal), light -> dark.
# Dark mode gets its own steps, from near-surface to bright teal.
RAMP_LIGHT = ("#EEF6F7", "#006D77")
RAMP_DARK = ("#16282C", "#5CC8D2")


def _lerp_hex(a: str, b: str, t: float) -> str:
    t = max(0.0, min(1.0, t))
    ca = [int(a[i:i + 2], 16) for i in (1, 3, 5)]
    cb = [int(b[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * t):02X}" for x, y in zip(ca, cb))


def _pct(x: float | None) -> str:
    if x is None:
        return '<span class="muted">n/a</span>'
    arrow = "▲" if x > 0.005 else "▼" if x < -0.005 else "■"
    return f'<span class="delta">{arrow} {x * 100:+.0f}%</span>'


def _sparkline(values: list[float], label: str) -> str:
    if len(values) < 2:
        return '<span class="muted">no data</span>'
    w, h, pad = 160, 36, 3
    top = max(values) or 1
    n = len(values) - 1
    pts = [(pad + i * (w - 2 * pad) / n, h - pad - v / top * (h - 2 * pad)) for i, v in enumerate(values)]
    path = " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
    lx, ly = pts[-1]
    title = escape(f"{label}: latest {values[-1]:.1f}, 5-yr peak {top:.1f}")
    return (f'<svg class="spark" viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img" '
            f'aria-label="{title}"><title>{title}</title>'
            f'<polyline points="{path}" fill="none" stroke="var(--accent)" stroke-width="2" '
            f'stroke-linejoin="round" stroke-linecap="round"/>'
            f'<circle cx="{lx:.1f}" cy="{ly:.1f}" r="3" fill="var(--accent)" '
            f'stroke="var(--surface)" stroke-width="2"/></svg>')


def _bar(value: float | None, top: float, fmt: str = "{:.1f}") -> str:
    if value is None:
        return '<span class="muted">n/a</span>'
    width = 0 if not top else max(2.0, 100 * value / top)
    return (f'<div class="barcell"><div class="bar" style="width:{width:.1f}%"></div>'
            f'<span class="num">{fmt.format(value)}</span></div>')


def _trends_section(conn, cfg: Config) -> str:
    parts = []
    for group in cfg.groups:
        runs = latest_runs(conn, "trends", grp=group.key)
        if not runs:
            parts.append(f"<h3>{escape(group.label)}</h3><p class='muted'>No Trends data yet. "
                         f"Run <code>python -m exam_demand trends</code>.</p>")
            continue
        run = runs[0]
        meta = json.loads(run["meta"])
        points: dict[str, list] = {}
        for r in conn.execute("SELECT term, date, value, partial FROM trends_points "
                              "WHERE run_id = ? ORDER BY date", (run["id"],)):
            points.setdefault(r["term"], []).append((r["date"], r["value"], bool(r["partial"])))
        summaries = [(e, analysis.summarize(points.get(e.trend_term, []))) for e in group.exams]
        summaries.sort(key=lambda es: es[1].level or -1, reverse=True)
        top = max((s.level or 0 for _, s in summaries), default=0)

        rows = []
        for exam, s in summaries:
            warn = (' <span class="flag" title="Most weeks round to 0 against the anchor; '
                    'treat as low resolution">low res</span>') if s.zero_share > 0.5 else ""
            rows.append(
                f"<tr><th scope='row'>{escape(exam.name)}{warn}"
                f"<div class='term'>“{escape(exam.trend_term)}”</div></th>"
                f"<td>{_bar(s.level, top)}</td><td class='r'>{_pct(s.yoy)}</td>"
                f"<td class='r'>{_pct(s.momentum)}</td>"
                f"<td>{escape(', '.join(s.peak_months)) or '<span class=muted>n/a</span>'}</td>"
                f"<td>{_sparkline(s.values, exam.name)}</td></tr>")

        heat = []
        for exam, s in summaries:
            cells = []
            for i, v in enumerate(s.seasonality):
                if v is None:
                    cells.append("<td class='hm-empty'>–</td>")
                    continue
                t = v / 100
                style = (f"--bg-l:{_lerp_hex(*RAMP_LIGHT, t)};--bg-d:{_lerp_hex(*RAMP_DARK, t)};"
                         f"--fg-l:{'#FFFFFF' if t > 0.6 else '#16232B'};"
                         f"--fg-d:{'#0E1A1D' if t > 0.6 else '#DCE7EA'}")
                tip = escape(f"{exam.name}, {MONTHS[i]}: {v:.0f}% of its peak month")
                cells.append(f"<td style='{style}' title='{tip}'>{v:.0f}</td>")
            heat.append(f"<tr><th scope='row'>{escape(exam.name)}</th>{''.join(cells)}</tr>")

        prop = "YouTube Search" if meta.get("property") == "youtube" else "Google web search"
        parts.append(f"""
<h3>{escape(group.label)}</h3>
<p class="meta">{escape(prop)} · {escape(meta.get('geo', ''))} · {escape(meta.get('timeframe', ''))}
 · anchor “{escape(group.anchor)}” · backend {escape(meta.get('backend', ''))}
 · collected {escape(run['started_at'][:10])}</p>
<div class="scroll"><table class="rank">
<thead><tr><th>Exam</th><th>Relative demand<br><span class="sub">last 12 mo, group peak week = 100</span></th>
<th class="r">Year over year</th><th class="r">Last 8 wk vs<br>same 8 wk last yr</th>
<th>Peak months</th><th>5-year trend</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table></div>
<h4>Seasonality</h4>
<p class="sub">Each exam's average interest by calendar month as a % of its own best month (100 = peak).
Stronger teal = closer to peak. Plan new uploads to go live 4–6 weeks before the dark months.</p>
<div class="scroll"><table class="hm">
<thead><tr><th>Exam</th>{''.join(f'<th>{m}</th>' for m in MONTHS)}</tr></thead>
<tbody>{''.join(heat)}</tbody></table></div>""")
    return "".join(parts)


def _autocomplete_section(conn, cfg: Config) -> str:
    runs = latest_runs(conn, "autocomplete", limit=2)
    if not runs:
        return ("<p class='muted'>No autocomplete data yet. "
                "Run <code>python -m exam_demand autocomplete</code>.</p>")

    def load(run_id):
        out: dict[tuple[str, str], dict[str, int]] = {}
        for r in conn.execute("SELECT grp, exam, suggestion, rank FROM autocomplete WHERE run_id = ?",
                              (run_id,)):
            best = out.setdefault((r["grp"], r["exam"]), {})
            s = r["suggestion"]
            best[s] = min(best.get(s, 99), r["rank"])
        return out

    cur = load(runs[0]["id"])
    prev = load(runs[1]["id"]) if len(runs) > 1 else None
    rows = []
    for group in cfg.groups:
        for exam in group.exams:
            sugg = cur.get((group.key, exam.name), {})
            before = None if prev is None else set(prev.get((group.key, exam.name), {}))
            new = analysis.new_suggestions(set(sugg), before)
            top = [s for s, _ in sorted(sugg.items(), key=lambda kv: (kv[1], kv[0]))][:8]
            new_html = ("<span class='muted'>first run, no baseline</span>" if prev is None else
                        ", ".join(f"<mark>{escape(s)}</mark>" for s in new[:10]) or
                        "<span class='muted'>none</span>")
            more = f" <span class='muted'>+{len(new) - 10} more</span>" if len(new) > 10 else ""
            rows.append(f"<tr><th scope='row'>{escape(group.label)} · {escape(exam.name)}</th>"
                        f"<td class='r'>{len(sugg)}</td><td>{new_html}{more}</td>"
                        f"<td class='small'>{escape(' · '.join(top))}</td></tr>")
    when = runs[0]["started_at"][:10]
    since = f" (new = not suggested on {runs[1]['started_at'][:10]})" if len(runs) > 1 else ""
    return (f"<p class='meta'>Collected {escape(when)}{escape(since)}</p>"
            "<div class='scroll'><table class='ac'><thead><tr><th>Exam</th>"
            "<th class='r'>Distinct suggestions</th><th>New this run</th><th>Top suggestions</th>"
            f"</tr></thead><tbody>{''.join(rows)}</tbody></table></div>")


def _analytics_section(conn, cfg: Config) -> str:
    if not cfg.channels:
        return "<p class='muted'>No channels configured.</p>"
    parts = []
    for ch in cfg.channels:
        runs = latest_runs(conn, "analytics", channel=ch.key)
        if not runs:
            parts.append(f"<h3>{escape(ch.key.upper())}</h3><p class='muted'>No data yet. Run "
                         f"<code>python -m exam_demand analytics --channel {escape(ch.key)}</code>.</p>")
            continue
        run_id = runs[0]["id"]
        rows = conn.execute("SELECT * FROM yt_search_terms WHERE run_id = ?", (run_id,)).fetchall()
        per_video = any(r["video_id"] for r in rows)
        base = [r for r in rows if bool(r["video_id"]) == per_video]
        by_period = {}
        dates = {}
        for p in ("current", "previous"):
            sel = [r for r in base if r["period"] == p]
            by_period[p] = analysis.aggregate_terms(
                ((r["term"], r["views"], r["minutes"]) for r in sel), cfg.classify_term)
            if sel:
                dates[p] = (sel[0]["start_date"], sel[0]["end_date"])
        cur, prev = by_period["current"], by_period["previous"]

        exams: dict[str, list[int]] = {}
        for p, data in (("current", cur), ("previous", prev)):
            for rec in data.values():
                v = exams.setdefault(rec["exam"], [0, 0])
                v[0 if p == "current" else 1] += rec["views"]
        exam_rows = sorted(exams.items(), key=lambda kv: kv[1][0], reverse=True)
        top_views = max((v[0] for _, v in exam_rows), default=0)
        exam_html = "".join(
            f"<tr><th scope='row'>{escape(k.split('/', 1)[-1])}</th><td>{_bar(v[0], top_views, "{:,.0f}")}</td>"
            f"<td class='r'>{_pct(v[0] / v[1] - 1 if v[1] else None)}</td></tr>"
            for k, v in exam_rows)
        term_rows = sorted(cur.values(), key=lambda r: r["views"], reverse=True)[:40]
        term_html = "".join(
            f"<tr><td>{escape(r['term'])}</td><td>{escape(r['exam'].split('/', 1)[-1])}</td>"
            f"<td class='r'>{r['views']:,}</td><td class='r'>{r['minutes'] / max(r['views'], 1):.1f}</td>"
            f"<td class='r'>{_pct(r['views'] / prev[r['term']]['views'] - 1 if r['term'] in prev and prev[r['term']]['views'] else None)}</td></tr>"
            for r in term_rows)
        scope = "summed across your top videos" if per_video else "channel-wide top 25"
        cd = dates.get("current", ("?", "?"))
        pd = dates.get("previous", ("?", "?"))
        parts.append(f"""
<h3>{escape(ch.key.upper())}</h3>
<p class="meta">{escape(cd[0])} to {escape(cd[1])} vs {escape(pd[0])} to {escape(pd[1])} · {scope}</p>
<div class="two">
<div><h4>YouTube search views by exam</h4><div class="scroll"><table class="rank">
<thead><tr><th>Exam</th><th>Views from search</th><th class="r">vs prior 28 d</th></tr></thead>
<tbody>{exam_html}</tbody></table></div></div>
<div><h4>Top search terms</h4><div class="scroll"><table class="terms">
<thead><tr><th>Search term</th><th>Exam</th><th class="r">Views</th><th class="r">Min/view</th>
<th class="r">vs prior</th></tr></thead><tbody>{term_html}</tbody></table></div></div>
</div>""")
    return "".join(parts)


CSS = """
:root{--surface:#FFFFFF;--panel:#F5F8FA;--ink:#16232B;--ink2:#4A5A66;--rule:#DDE4E9;
--accent:#006D77;--navy:#1B3A6B;--bar:#006D77;--mark:#E3F1F2;}
@media (prefers-color-scheme: dark){:root:not([data-theme="light"]){--surface:#0F171B;--panel:#162127;
--ink:#E3ECEF;--ink2:#9FB0B9;--rule:#27353C;--accent:#5CC8D2;--navy:#9DB7E3;--bar:#5CC8D2;--mark:#1D3A3E;}}
:root[data-theme="dark"]{--surface:#0F171B;--panel:#162127;--ink:#E3ECEF;--ink2:#9FB0B9;--rule:#27353C;
--accent:#5CC8D2;--navy:#9DB7E3;--bar:#5CC8D2;--mark:#1D3A3E;}
*{box-sizing:border-box}
body{margin:0;background:var(--surface);color:var(--ink);font:15px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
main{max-width:1180px;margin:0 auto;padding:24px 16px 64px}
h1{color:var(--navy);font-size:26px;margin:0 0 4px}
h2{color:var(--navy);font-size:19px;margin:40px 0 4px;padding-top:16px;border-top:1px solid var(--rule)}
h3{font-size:16px;margin:24px 0 2px}
h4{font-size:14px;margin:20px 0 4px;color:var(--ink2)}
.meta,.sub{color:var(--ink2);font-size:13px;margin:2px 0 8px}
.note{background:var(--panel);border-radius:8px;padding:10px 14px;font-size:13px;color:var(--ink2)}
.muted{color:var(--ink2)}
.scroll{overflow-x:auto}
table{border-collapse:collapse;width:100%;font-size:14px}
th,td{padding:6px 10px;border-bottom:1px solid var(--rule);text-align:left;vertical-align:middle}
thead th{font-size:12px;font-weight:600;color:var(--ink2);border-bottom:1px solid var(--ink2)}
tbody th{font-weight:600;white-space:nowrap}
.r{text-align:right;white-space:nowrap}
.term{font-weight:400;font-size:12px;color:var(--ink2)}
.barcell{display:flex;align-items:center;gap:8px;min-width:160px}
.bar{height:10px;background:var(--bar);border-radius:0 4px 4px 0}
.num{font-variant-numeric:tabular-nums;font-size:13px}
.delta{font-variant-numeric:tabular-nums}
.flag{font-size:11px;font-weight:500;border:1px solid var(--ink2);color:var(--ink2);border-radius:4px;padding:0 4px;margin-left:4px}
.spark{display:block}
.hm td{text-align:center;font-size:12px;font-variant-numeric:tabular-nums;background:var(--bg-l);color:var(--fg-l);border:2px solid var(--surface);min-width:42px}
.hm td.hm-empty{background:none;color:var(--ink2)}
@media (prefers-color-scheme: dark){:root:not([data-theme="light"]) .hm td{background:var(--bg-d);color:var(--fg-d)}}
:root[data-theme="dark"] .hm td{background:var(--bg-d);color:var(--fg-d)}
mark{background:var(--mark);color:var(--ink);border-radius:3px;padding:0 3px}
.small{font-size:12px;color:var(--ink2)}
.two{display:grid;grid-template-columns:1fr 1.4fr;gap:24px}
.two>div{min-width:0}
@media (max-width:820px){.two{grid-template-columns:1fr}}
code{font-size:13px}
"""


def render(conn, cfg: Config) -> str:
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Exam Demand Tracker</title><style>{CSS}</style></head>
<body><main>
<h1>Exam Demand Tracker</h1>
<p class="meta">Generated {escape(now)}</p>
<p class="note">How to read this: Google Trends numbers are a relative index (0–100), not search counts,
and are comparable only within a brand group. Autocomplete shows which phrases YouTube suggests, with no volumes.
Your channel's search terms are YouTube's real data, but only for traffic you already get.</p>
<h2>Search interest over time (Google Trends)</h2>
{_trends_section(conn, cfg)}
<h2>YouTube autocomplete</h2>
{_autocomplete_section(conn, cfg)}
<h2>Your channels: what people searched to find you</h2>
{_analytics_section(conn, cfg)}
</main></body></html>"""
