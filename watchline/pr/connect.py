"""Read-only connections from .env. Credentials are never printed or logged.

Neo4j: NEO4J_URI, NEO4J_USER, NEO4J_PASSWORD, NEO4J_DATABASE.
Postgres: JUSTFIX_DATABASE_URL (nycdb tables), WATCHLINE_DATABASE_URL (portfolio build tables).
"""

from __future__ import annotations

import os
from typing import Any

from watchline.pr import queries


def _env(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise RuntimeError(f"missing in .env: {name}")
    return value


def load_env() -> None:
    from dotenv import load_dotenv

    load_dotenv()


def neo4j_runner():
    """Return run_cypher(query, params) that opens read-only sessions and runs read transactions."""
    from neo4j import READ_ACCESS, GraphDatabase

    driver = GraphDatabase.driver(_env("NEO4J_URI"), auth=(_env("NEO4J_USER"), _env("NEO4J_PASSWORD")))
    database = _env("NEO4J_DATABASE")

    def run(query: queries.Query, params: dict[str, Any]) -> list[dict[str, Any]]:
        with driver.session(database=database, default_access_mode=READ_ACCESS) as session:
            return session.execute_read(lambda tx: [dict(r) for r in tx.run(query.text, **params)])

    run.close = driver.close  # type: ignore[attr-defined]
    return run


def postgres_runner(url_variable: str = "JUSTFIX_DATABASE_URL"):
    """Return run_sql(query, params) on a connection that cannot write."""
    import psycopg
    from psycopg.rows import dict_row

    conn = psycopg.connect(_env(url_variable), options="-c default_transaction_read_only=on", row_factory=dict_row)
    conn.read_only = True

    def run(query: queries.Query, params: dict[str, Any]) -> list[dict[str, Any]]:
        with conn.cursor() as cur:
            cur.execute(query.text, params)
            rows = cur.fetchall()
        conn.rollback()
        return rows

    run.close = conn.close  # type: ignore[attr-defined]
    return run
