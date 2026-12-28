# WatchlinePR

A LangGraph app that investigates ONE Watchline portfolio within an Assembly District and writes an HTML report on how coherent the portfolio is in that district. Readers: organizers and the Assemblymember's office.

## Status and rules
- Code started 2026-12-21 (roadmap step 4, evidence collectors). Write code only for the current roadmap step. Docs go in `docs/`, specs in `specs/`, code in `watchline/pr/`, tests in `tests/`.
- Keep replies short. No walls of text.
- Postgres and Neo4j connections are read-only. Never write to either.
- Bob answers the pause prompts (human-in-the-loop lives inside the LangGraph app). Rubric thresholds are agreed (`specs/rubric-thresholds.md`); changes go through Bob.
- Hedge wording: say "appears", not "is", unless a source confirms it.

## Read first
- `docs/plan.md`: decisions, pipeline, pause points, report outline.
- `specs/tech-stack.md` (decisions made) and `specs/roadmap.md` (ordered steps with exit checks).
- `specs/ledger-and-state.md`: evidence ledger fields, state, node list, pause prompt format (approved).
- `specs/rubric-thresholds.md`: verdict rules, cut-offs and pause triggers.
- `specs/test-cases.md`: the calibration cases (8 portfolios) and Bob's conclusions.
- Skill `watchline-evidence-sources`: data sources, how the portfolios are built, gotchas.

## Data sources
- Neo4j KG (justfix database), direct connection, not MCP. Credentials are in `.env`: `NEO4J_URI`, `NEO4J_USER`, `NEO4J_PASSWORD`, `NEO4J_DATABASE`. Never print or commit them. Open sessions with `default_access_mode=READ` and run queries only in read transactions. It is the experimental portfolio KG, loaded by `/Users/rflagg/code/WatchlineOP` (branch `wow-portfolio-kg`, `scripts/run_wow_kg.py`).
- Postgres `JUSTFIX_DATABASE_URL` (direct connection, not MCP): nycdb tables (HPD, ACRIS, PLUTO, DOF). It does NOT hold the portfolio build tables.
- Postgres `WATCHLINE_DATABASE_URL`: portfolio build and provenance tables (`watchline_edges`, `watchline_deed_nodes`, ...). Read-only. Both URLs are in `.env`; never print or commit them.
- Portfolio construction code: `/Users/rflagg/git-alt/who-owns-what/portfoliograph` (README there is the authority).

## Background: the AD86 map
This reviewer supports the AD86 map, which finds clusters of nearby problem buildings run by one landlord and gives organizers **leads, not determinations**. The reviewer assesses criterion 5 (are the buildings reliably one landlord?) for one Watchline portfolio. Read `docs/ad86-context.md` (short summary) when working on the rubric, wording or report; read `docs/problem.html` only for the worked examples. If it conflicts with `docs/plan.md`, the plan wins.

## Skills
- Project skills (`.claude/skills/`): `watchline-evidence-sources`, `coherence-rubric` (thresholds in `specs/rubric-thresholds.md`), `report-style`, `pipeline-explainer`.
- LangChain plugin skills (`langchain-skills`, install in Claude Code): load `ecosystem-primer` first, then `langgraph-fundamentals`, `langgraph-human-in-the-loop`, `langgraph-persistence`, `langchain-dependencies`. `deep-agents-*` only if we add the web-research subagent.
- `watchline-discovery` and its schema skill are not relevant.
