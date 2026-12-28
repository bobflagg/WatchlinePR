# Evidence ledger, state and nodes

Approved by Bob 2026-12-21. Decisions: one ledger item per fact (listing its lots); the verifier regenerates an unsupported sentence once, then drops it; pause answers are numbered choices plus an optional note; `ledger.json` is delivered with the report for audit.

Spec only; no code. Thresholds are in `specs/rubric-thresholds.md`, stack in `specs/tech-stack.md`.

## 1. Evidence ledger
The ledger is a list of items. Each item is one fact with its source. The rubric, the report and the verifier use only ledger items. Saved as `ledger.json` next to the HTML, so a reviewer can audit it.

| Field | Meaning |
|---|---|
| `id` | `E001`, `E002`, ... stable within a run |
| `kind` | `graph_edge`, `hpd_role`, `deed`, `acris_link`, `owner_type`, `agent_office`, `address_hub`, `ad_scope`, `merge`, `human_answer`, `share` (a derived count or share of district lots, added 2026-12-22), `check` (the outcome of a lookup, added 2026-12-27) |
| `claim` | One plain sentence, no interpretation ("HPD lists X as head officer of Y LLC at 2302 Valentine Ave") |
| `lots` | BBLs the fact is about; `in_ad` marks which are in the report's district |
| `entities` | Names as they appear in the record, plus the merged entity id if any |
| `role` | `ownership`, `operation`, `owner_type`, `scope`, or `context` |
| `tier` | `strong`, `medium`, `weak`, or `negative` (per the `coherence-rubric` skill); `none` for scope and context items, which are not evidence of a link |
| `source` | System and identifier: HPD registration id, ACRIS document id, graph edge type and weight, PLUTO bbl |
| `source_date` | Date of the record (registration date, deed recorded date), not the query date |
| `query_id` | Points to the logged query that produced it, for the appendix |
| `made_by` | `collector`, `llm`, or `human` (an LLM item must name the items it rests on) |
| `level` | Added 2026-12-27. For a link item: the level (1 to 4) of `specs/rubric-thresholds.md` it supports. Empty on other items. |
| `capacity` | Added 2026-12-27. Kind of party a link points to: `owner`, `operator`, `receiver`, `financing`, `record_match`. |
| `as_of` | Added 2026-12-27. Latest record date that supports the claim (HPD last registration date, deed recorded date). |
| `status` | Added 2026-12-27. `current` when every lot has an unexpired HPD registration behind the claim, `historical` otherwise; empty when the source gives no end date. |
| `outcome` | Added 2026-12-27, `check` items only: `found`, `none_found`, `not_in_data`, `failed`, `not_checked`. A `check` has an outcome and no other kind does. |

Rules: no item without a source; the LLM may add `merge` and interpretation items only with `supports` pointing to other items; human answers are items too, so the report can show who decided what.

## 2. State (what the graph carries)
- Inputs: `portfolio_id`, `ad`, `run_id`, `started_at`.
- Scope: `lots` (bbl, address, units, `in_ad`), `landlords` (nodes, with merged ids).
- `ledger`: list of items above. `query_log`: every query, read-only, with its time.
- Derived: `owner_entities` per district lot, `shares` (owner entity, named person, agent office, owner type), `flags` (for example the 8 LLC lots in Case 1).
- Rubric: `verdict`, `label`, `confidence_margin`, `reasons` (ledger ids).
- `pauses`: list of {trigger, question, evidence ids, choices, answer, answered_at}.
- Output: `draft_sentences` (each with cited ids), `verifier_result`, `html_path`.

## 3. Nodes (in order)
1. `load_portfolio`: graph reads: portfolio lots, landlord nodes, edges with type and weight.
2. `scope_ad`: PLUTO assembly district per lot; sets `in_ad`; ledger `ad_scope`.
3. `collect` (the following run in parallel; plain queries, no LLM): `graph_links`, `hpd_roles`, `deeds`, `acris_links`, `owner_types`, `address_hubs`, `provenance` (Watchline DB: why each strong edge exists).
4. `resolve_entities`: automatic merges (spelling plus matching HPD address); proposes alias merges. Pause trigger: alias with no shared record.
5. `compute_shares`: shares of district lots by owner entity, named person, agent office, owner type; the 20% outside-owner check.
6. `rubric`: verdict from `specs/rubric-thresholds.md`; margin to nearest threshold.
7. `pause_check`: raises any pause (margin under 10 points, HDFC + LLC on deciding lots, alias, 20% outside owners). Uses `interrupt()`; the terminal asks Bob; answer goes in the ledger and the node re-runs `rubric` if needed.
8. `write_report`: LLM writes the sentences in `report-style`, each citing ledger ids.
9. `verify`: every sentence must cite existing items that support it; unsupported sentences are regenerated once, then dropped. Verdict wording must match the rubric label.
10. `render_html`: Jinja2 template; writes `report.html`, `ledger.json`, query log.

## 4. Pause prompt format (terminal)
Shows: the trigger, two or three lines of evidence with ids, the options as numbered choices plus a free-text note, and what each choice would change. One question at a time. The answer, with the note, is recorded and appears in the report appendix.

## 5. Failure handling
- A failed query is retried once; if it still fails, an item `kind=check` with outcome `failed` records it and the report lists it under "what we couldn't confirm". Lookups that return nothing are `none_found` (no deed, no HPD registration); data the source lacks is `not_in_data` (PLUTO has no district). Nothing is written as "not checked" unless the check was never run. As built 2026-12-27: the deed, HPD and district collectors emit `check` items; `failed` and `not_checked` are not emitted yet.
- Missing or stale source data lowers nothing silently; it appears in the box.
- Databases are read-only everywhere; any write attempt is a bug.

## 6. Offline fixtures
Each test case stores its collected rows (graph, HPD, deeds, PLUTO) as files, so tests run the nodes from `resolve_entities` onward without a database.

## 7. As built (2026-12-22)
The graph has three nodes, not ten: `analyze` (steps 1 to 6 above, run by `watchline/pr/analysis.py` as one function with cached queries), `pause_check` (steps 7: one question per visit, looping until none is left) and `finish` (applies the answers, writes `ledger.json` and `verdict.json`). A reviewer decision that changes the numbers (count HDFC + LLC lots as network, treat two names as one) re-runs the analysis with a fresh ledger; answers are stored in the state and written to the ledger as `human_answer` items at the end. `write_report`, `verify` and `render_html` are added after `finish` in step 6 of the roadmap. Run with `uv run python -m watchline.pr PORTFOLIO_ID AD`; resume with `--resume RUN_ID`.
