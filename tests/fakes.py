"""Offline stand-ins for the database runners: they answer from a fixture file."""

import json
from pathlib import Path

from watchline.pr import queries

FIXTURES = Path(__file__).parent / "fixtures"


def load_fixture(name: str) -> dict:
    return json.loads((FIXTURES / f"{name}.json").read_text())


def fake_cypher(fixture: dict):
    answers = {
        queries.PORTFOLIO_LOTS.id: fixture["lots"],
        queries.PORTFOLIO_LANDLORDS.id: fixture["landlords"],
        queries.PORTFOLIO_EDGES.id: fixture["edges"],
        queries.PORTFOLIO_DEEDS.id: fixture.get("deeds", []),
    }

    def run(query, params):
        if query.id == queries.ADDRESS_USAGE.id:
            return [r for r in fixture.get("hubs", []) if r["pre"] in set(params["prefixes"])]
        if query.id == queries.DOS_BY_NAMEKEY.id:
            return [r for r in fixture.get("dos", []) if r["nameKey"] in set(params["keys"])]
        assert params["portfolio_id"] == fixture["portfolio_id"]
        return answers[query.id]

    return run


def fake_sql(fixture: dict):
    answers = {
        queries.LOT_ASSEMBLY_DISTRICT.id: fixture["pluto"],
        queries.LOT_HPD_CONTACTS.id: fixture.get("hpd", []),
    }

    def run(query, params):
        if query.id == queries.ACRIS_SHARED_DOCS.id:
            return fixture.get("acris_docs", [])
        if query.id == queries.HPD_LITIGATION.id:
            return [r for r in fixture.get("litigation", []) if r["bbl"] in set(params["bbls"])]
        if query.id == queries.HPD_PERSON_FOOTPRINT.id:
            wanted_names = set(params["names"])
            return [r for r in fixture.get("footprints", []) if r["name"] in wanted_names]
        if query.id == queries.HPD_MANAGER_FOOTPRINT.id:
            wanted_names = set(params["names"])
            return [r for r in fixture.get("manager_footprints", []) if r["name"] in wanted_names]
        if query.id == queries.ACRIS_DOC_DATES.id:
            wanted_docs = set(params["documentids"])
            return [r for r in fixture.get("doc_dates", []) if r["documentid"] in wanted_docs]
        if query.id == queries.ACRIS_PARTIES.id:
            wanted_docs = set(params["documentids"])
            return [r for r in fixture.get("acris_parties", []) if r["documentid"] in wanted_docs]
        wanted = set(params["bbls"])
        return [r for r in answers[query.id] if r["bbl"] in wanted]

    return run


def fake_watchline_sql(fixture: dict):
    """Answers the provenance queries from the fixture's prov_deeds and prov_curated sections."""

    def run(query, params):
        wanted = set(params["nodeids"])
        section = {queries.PROVENANCE_DEEDS.id: "prov_deeds", queries.PROVENANCE_CURATED.id: "prov_curated",
                   queries.PROVENANCE_COMPANY.id: "prov_company", queries.PROVENANCE_SPLINK.id: "prov_splink"}[query.id]
        return [r for r in fixture.get(section, []) if r["nodeid"] in wanted]

    return run
