# Tech stack

Status: decisions made 2026-12-20; no open items. No code until Bob says so. Pipeline and pause points are in `docs/plan.md`; data facts are in the `watchline-evidence-sources` skill.

## Fixed
- Python 3.13, managed with uv (`pyproject.toml`). Code goes in `watchline/pr/` (created when coding starts).
- LangGraph for the pipeline: StateGraph, `interrupt()` for pauses, a checkpointer so a paused run can resume. LLM only for entity resolution, interpreting anomalies and writing; verdicts come from the rubric.
- Neo4j: direct driver, read-only (`default_access_mode=READ`, read transactions). Variables: `NEO4J_URI`, `NEO4J_USER`, `NEO4J_PASSWORD`, `NEO4J_DATABASE`. Not MCP.
- Postgres: `psycopg`, read-only (`default_transaction_read_only=on`). `JUSTFIX_DATABASE_URL` (nycdb tables), `WATCHLINE_DATABASE_URL` (portfolio build and provenance tables).
- Credentials only in `.env` (git-ignored). Never printed, logged or committed.
- Output: one self-contained HTML file per portfolio (no external scripts), per `report-style`.
- Repo: public (github.com/bobflagg/WatchlinePR). Nothing private goes in it.

## Decided (2026-12-20)
| Choice | Decision | Notes |
|---|---|---|
| LLM and provider | Claude Sonnet via the Anthropic API | Name resolution, anomaly notes, report text, verifier. Revisit Opus for hard entity-resolution calls if Sonnet struggles |
| Checkpointer | SQLite file | Local, writable, never one of the read-only databases; file is git-ignored |
| Pause prompts | Terminal prompt | Shows the evidence as text, one question at a time, and records the answer |
| HTML templating | Jinja2 | Template is its own reviewable file |
| Web research subagent | Skipped in v1 | Report stays tied to ledger evidence; Deep Agents later |
| Run interface | CLI with portfolio ID and AD number | Writes one HTML file per run |
| Linting and types | ruff only | No type checker for now |

## Testing
- The six cases in `specs/test-cases.md` are the fixtures. Record each case's evidence queries and results as files so tests run offline; run live queries only on request.
- Rubric tests: each case yields the verdict Bob wrote. Verifier tests: a report with an uncited sentence must fail.
- No test writes to any database.

## Not in v1
Multiple portfolios per run, a hosted UI, scheduled runs, writing back to the KG.
