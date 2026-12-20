# WatchlinePR

Plans and (later) builds a LangGraph app that investigates ONE Watchline portfolio within an Assembly District and writes an HTML report on how coherent the portfolio is in that district. Readers: organizers and the Assemblymember's office.

## Status and rules
- Planning stage. **Write no code until Bob says so.** Docs go in `docs/`, specs in `specs/`, code (later) in `watchline/pr/`.
- Keep replies short. No walls of text.
- Postgres and Neo4j connections are read-only. Never write to either.
- Bob answers the pause prompts (human-in-the-loop lives inside the LangGraph app). Rubric thresholds are drafted with Bob after he reviews `specs/test-cases.md`.
- Do not name individuals' home addresses in any report. Hedge wording: say "appears", not "is", unless a source confirms it.

## Read first
- `docs/plan.md`: decisions, pipeline, pause points, report outline.
- `specs/test-cases.md`: the calibration cases (6 portfolios) and Bob's conclusions.
- Skill `watchline-evidence-sources`: data sources, how the portfolios are built, gotchas.

## Data sources
- Neo4j KG `neo4j-justfix` (MCP). It is the experimental portfolio KG, loaded by `/Users/rflagg/code/WatchlineOP` (branch `wow-portfolio-kg`, `scripts/run_wow_kg.py`). The `watchline-discovery` repo is NOT relevant.
- Postgres `postgres-justfix` (MCP) / `JUSTFIX_DATABASE_URL`: nycdb tables (HPD, ACRIS, PLUTO, DOF). It does NOT hold the portfolio build tables.
- Postgres `WATCHLINE_DATABASE_URL`: portfolio build and provenance tables (`watchline_edges`, `watchline_deed_nodes`, ...). Read-only. Both URLs are in `.env`; never print or commit them.
- Portfolio construction code: `/Users/rflagg/git-alt/who-owns-what/portfoliograph` (README there is the authority).

## Skills
- Project skills (`.claude/skills/`): `watchline-evidence-sources`, `coherence-rubric` (draft, thresholds TBD), `report-style`.
- LangChain plugin skills (`langchain-skills`, install in Claude Code): load `ecosystem-primer` first, then `langgraph-fundamentals`, `langgraph-human-in-the-loop`, `langgraph-persistence`, `langchain-dependencies`. `deep-agents-*` only if we add the web-research subagent.
- `watchline-discovery` and its schema skill are not relevant.
