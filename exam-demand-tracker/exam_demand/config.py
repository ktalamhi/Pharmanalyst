"""Load and validate keywords.yaml."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml


@dataclass
class Exam:
    name: str
    trend_term: str
    seeds: list[str]
    match: list[re.Pattern]


@dataclass
class Group:
    key: str
    label: str
    anchor: str
    exams: list[Exam]

    def trend_terms(self) -> list[str]:
        """Unique trend terms, anchor first."""
        terms = [self.anchor]
        for exam in self.exams:
            if exam.trend_term not in terms:
                terms.append(exam.trend_term)
        return terms


@dataclass
class Channel:
    key: str
    client_secrets: str
    token: str
    top_videos: int = 25


@dataclass
class Config:
    geo: str
    timeframe: str
    property: str
    db_path: str
    report_dir: str
    groups: list[Group]
    channels: list[Channel]
    trends_backend: str = "auto"
    trends_pause: float = 20.0
    ac_hl: str = "en"
    ac_gl: str = "us"
    ac_suffix_letters: bool = True
    ac_templates: list[str] = field(default_factory=list)
    ac_pause: float = 1.0

    def group(self, key: str) -> Group:
        for g in self.groups:
            if g.key == key:
                return g
        raise KeyError(f"No group '{key}' in config")

    def classify_term(self, term: str) -> str | None:
        """Return 'group/exam' for a YouTube search term, or None."""
        for g in self.groups:
            for exam in g.exams:
                if any(p.search(term) for p in exam.match):
                    return f"{g.key}/{exam.name}"
        return None


def _require(d: dict, key: str, where: str):
    if key not in d or d[key] in (None, ""):
        raise ValueError(f"Missing '{key}' in {where}")
    return d[key]


def load_config(path: str | Path) -> Config:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    prop = raw.get("property", "youtube")
    if prop not in ("youtube", "web"):
        raise ValueError("property must be 'youtube' or 'web'")

    groups = []
    for gkey, g in (_require(raw, "groups", "config") or {}).items():
        exams = []
        for ename, e in _require(g, "exams", f"group {gkey}").items():
            term = _require(e, "trend_term", f"exam {ename}")
            patterns = e.get("match") or [re.escape(term)]
            exams.append(Exam(
                name=ename,
                trend_term=term,
                seeds=e.get("seeds") or [term],
                match=[re.compile(p, re.IGNORECASE) for p in patterns],
            ))
        groups.append(Group(key=gkey, label=g.get("label", gkey),
                            anchor=_require(g, "anchor", f"group {gkey}"), exams=exams))

    channels = [Channel(key=k, client_secrets=_require(c, "client_secrets", f"channel {k}"),
                        token=_require(c, "token", f"channel {k}"),
                        top_videos=int(c.get("top_videos", 25)))
                for k, c in (raw.get("channels") or {}).items()]

    t = raw.get("trends") or {}
    ac = raw.get("autocomplete") or {}
    backend = t.get("backend", "auto")
    if backend not in ("auto", "web", "serpapi"):
        raise ValueError("trends.backend must be auto, web or serpapi")
    return Config(
        geo=raw.get("geo", "US"),
        timeframe=raw.get("timeframe", "today 5-y"),
        property=prop,
        db_path=raw.get("db_path", "data/exam_demand.sqlite"),
        report_dir=raw.get("report_dir", "reports"),
        groups=groups,
        channels=channels,
        trends_backend=backend,
        trends_pause=float(t.get("pause_seconds", 20)),
        ac_hl=ac.get("hl", "en"),
        ac_gl=ac.get("gl", "us"),
        ac_suffix_letters=bool(ac.get("suffix_letters", True)),
        ac_templates=list(ac.get("templates") or []),
        ac_pause=float(ac.get("pause_seconds", 1.0)),
    )
