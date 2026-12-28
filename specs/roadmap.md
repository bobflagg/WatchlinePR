# Roadmap

Each step has an exit check. Do not start code (steps 4 and later) until Bob says so.

1. **Test cases reviewed.** DONE 2026-12-21: the six original cases have Bob's conclusion in `specs/test-cases.md`.
2. **Rubric thresholds.** DONE 2026-12-21: `specs/rubric-thresholds.md`. Each case's rubric result matches Bob's conclusion on paper.
3. **Evidence ledger format and state.** DONE 2026-12-21: `specs/ledger-and-state.md` approved; stack decisions are in `specs/tech-stack.md`.
4. **Evidence collectors.** DONE 2026-12-22 (graph links, HPD roles, deeds, ACRIS, owner types, address hubs, entity resolution, shares, provenance).
   Original scope: Graph links, HPD roles, deeds, ACRIS, owner-type flags, AD scope. Exit: ledgers for the six cases match hand-checked evidence.
5. **Rubric node and pauses.** IN PROGRESS 2026-12-22: `rubric.py` gives the agreed verdict on all eight cases; `pause_check.py` finds the four triggers (Case 7 pauses on the 80% boundary) and records answers. Graph assembled (`graph.py`, `terminal.py`, `__main__.py`); the LangGraph wiring awaits Bob's first run. Exit: the six original cases get Bob's verdict, with pauses on the cases that need one.
6. **Verifier and HTML report.** BUILT 2026-12-22 (`report_writer.py`, `report_verify.py`, `report_facts.py`, `report_render.py`, template); awaits Bob's reading of a real report. Exit: every sentence cites a ledger item; Bob finds the report readable for organizers.
7. **Real run.** One AD 86 portfolio, end to end, with Bob answering pauses. Exit: Bob would hand the report to the Assemblymember's office.

8. **Levels for map clusters.** BUILT 2026-12-28 (not yet run on live data): five-level scale (`levels.py`, `specs/rubric-thresholds.md`), level pauses, level report, `--cluster` and `--map-file`, `--lead`. Exit: Bob runs 10594-1 (cluster) and 40068-1 (a) for real and finds the reports readable. The whole-portfolio verdict remains the default without `--cluster`.
9. **Research phase.** DESIGN: DOS collector (`specs/dos-collector.md`), court dockets, claim checks against source passages, HPD registration history.

Later: more portfolios per run, a web research subagent, a hosted UI.
