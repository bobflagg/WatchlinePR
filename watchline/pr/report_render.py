"""Render the self-contained HTML report (Jinja2, inline CSS, no scripts)."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import re

from jinja2 import Environment, FileSystemLoader, select_autoescape
from markupsafe import Markup, escape

from watchline.pr.analysis import Analysis
from watchline.pr.ledger import Ledger
from watchline.pr.report_facts import (building_rows, cluster_view, confidence, data_dates, flagged_lots, link_map_svg, queries_used,
                                       scope_sentence)
from watchline.pr.levels import LEVEL_LABELS
from watchline.pr.rubric import Verdict

TEMPLATES = Path(__file__).parent / "templates"
LEVEL_SCALE = [(n, LEVEL_LABELS[n]) for n in (1, 2, 3, 4)]
FLAG_NAMES = {"llc": "Buildings whose latest deed owner is an LLC", "hdfc_plus_llc": "Buildings whose latest deed owner is an HDFC together with an LLC"}


_URL = re.compile(r"https?://[^\s<>\"']+")
_TAIL = re.compile(r"(?:[).,;:]|&#39;|&#34;)+$")


def linkify(text) -> Markup:
    """Escape the text and turn each https address in it into a link that opens in a new tab."""
    def link(m: re.Match) -> str:
        url = m.group(0)
        tail = _TAIL.search(url)
        url, rest = (url[:tail.start()], url[tail.start():]) if tail else (url, "")
        return f'<a href="{url}" target="_blank" rel="noopener noreferrer">{url}</a>{rest}'

    return Markup(_URL.sub(link, str(escape(text))))


def render_html(a: Analysis, verdict: Verdict, ledger: Ledger, reasons: list[dict], unconfirmed: list[dict], dropped: list[dict],
                today: str | None = None) -> str:
    env = Environment(loader=FileSystemLoader(TEMPLATES), autoescape=select_autoescape(["html", "j2"]))
    env.filters["linkify"] = linkify
    items = ledger.items
    return env.get_template("report.html.j2").render(
        portfolio_id=a.portfolio.portfolio_id, ad=a.scope.ad, date=today or date.today().isoformat(),
        scope_sentence=scope_sentence(a), verdict=verdict, level_scale=LEVEL_SCALE, confidence=confidence(verdict),
        flags=[(FLAG_NAMES.get(k, k), rows) for k, rows in flagged_lots(a).items() if rows],
        reasons=reasons, unconfirmed=unconfirmed, dropped=dropped, link_map=link_map_svg(a), buildings=building_rows(a, "core" if a.levels else "all"), context_buildings=building_rows(a, "context") if a.levels else [],
        answers=[i for i in items if i.kind == "human_answer"], merges=[i for i in items if i.kind == "merge" and i.made_by == "human"],
        dates=list(data_dates(ledger).items()), sources=sorted({i.source.split(":")[0] for i in items if i.kind not in ("context", "check", "human_answer") and i.source}),
        evidence=items, queries=queries_used(ledger),
    )
