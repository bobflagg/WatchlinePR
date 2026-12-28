# Changes by module for the level scale

Drafted 2026-12-27. Spec only; build order for Bob to decide.

## 0. Prerequisite: Neo4j rename (2026-12-27)
`Watchline_Portfolio` is now `Portfolio`, `IN_WATCHLINE_PORTFOLIO` is now `IN_PORTFOLIO`, and the WOW edges and portfolios are gone **from the Neo4j KG**. The Postgres WOW tables (`wow_edges`, `wow_portfolios` in `watchline_build`) still exist (Bob, 2026-12-28), so `docs/plan.md` line 23 and the probe script stay correct; the reviewer does not read them.
- `queries.py`: 6 Cypher queries (portfolio lots, landlord links, deeds, others). Check the live schema for the property name.
- `.claude/skills/watchline-evidence-sources/SKILL.md` (wow_* lines), (`docs/plan.md` and `scripts/probe_watchline.py` still list the Postgres `wow_*` tables, which still exist, so they need no change).

## 1. Input and flow
| Module | Change |
|---|---|
| `__main__.py` | New argument: the three core BBLs (`--cluster`). Validate that they belong to the portfolio and the AD. |
| `graph.py`, state | Add `cluster` (core BBLs) and `context` lots to state; run id includes the cluster. |
| `collectors/load_portfolio.py`, `scope_ad.py` | Mark each lot `core` or `context`. Still load the whole portfolio for context and provenance. |
| `terminal.py` | New pause prompts (see 4). |

## 2. Collectors (evidence)
| Module | Change |
|---|---|
| `collectors/hpd_roles.py`, `queries.py` | Carry the registration end date (nycdb `hpd_registrations`; verify the column name) so each role is current or historical. Add each person's and agent's HPD footprint (owner companies and lots) for O1 and the hub rule. |
| `collectors/deeds.py`, `deed_groups.py` | Each deed carries signed and recorded dates. Deed groups become level 3 link sources per pair of core buildings. |
| `collectors/provenance.py` | Each link item gets `level`, `capacity` (owner, operator, receiver, financing, record match), `as_of`, `status` (current or historical), and `basis` for company links. Pairs of core buildings, not whole-portfolio groups. |
| `collectors/acris_links.py` | Shared mortgage and financing agreements become level 3 pair links with their own dates. |
| `collectors/address_hubs.py` | Reuse for the hub exclusion at level 2; add large-footprint persons (O1). |
| `collectors/compute_shares.py` | Shares no longer decide anything. Keep counts for flags (HDFC, outside owner, owner types) and context lines. |
| `collectors/resolve_entities.py`, `owner_types.py` | Unchanged apart from carrying the HDFC flag per core building. |
| New: receiver and court checks | Not in this change (research phase). The ledger records "court records: not checked". |

## 3. Ledger
- `ledger.py`: DONE 2026-12-27 (step 2): fields level, capacity, as_of, status, outcome and kind `check`; HPD end date in `LOT_HPD_CONTACTS`; `status` and `as_of` on HPD items; the three "not checked" context items are now checks. `level` and `capacity` are filled by the rubric rewrite.
- `specs/ledger-and-state.md`: update the field table and the failure-handling section.

## 4. Rubric and pauses
| Module | Change |
|---|---|
| `rubric.py`, new `levels.py` | **`levels.py` built 2026-12-27** (`assess_cluster`: pair links by level, weakest link, party type, HDFC flag, fragile test; `analyze(..., cluster=...)` fills `Analysis.levels`; new `collectors/footprints.py` and query `HPD_PERSON_FOOTPRINT`). The old `rubric.py` still runs beside it until the report and pauses switch over. Rewrite. Build the link graph over the three core buildings, find the weakest-link level, set party type and flags. Remove the verdict table, the 80% coverage tests and the margin. The labels become the five levels. |
| `pause_check.py` | Replace margin triggers with the five in the spec; add the "fragile level" test (re-run with each link removed). |
| `graph.py` | Re-run the rubric after a pause answer, as now. |

## 5. Report
| Module | Change |
|---|---|
| `report_facts.py` | Level badge, party type, "as of" lines, the three core buildings in the table (context buildings listed separately), couldn't-confirm section by outcome. The link map shows the core three plus context. |
| `templates/report.html.j2` | New header (level label and one-line detail), outcome groups, current or historical markers. |
| `report_writer.py` | Prompt carries level, party type, flags. Sentences still come from ledger lines. |
| `report_verify.py` | Template sentences per level; banned phrasing ("not connected", "unrelated"); every "currently" needs a current-status item. |

## 6. Tests and docs
- `fixtures.py` and `scripts/capture_fixtures.py`: capture per cluster (`--cluster`); add the HPD end date and footprint sections. Stored fixtures need re-capture.
- `tests/test_rubric.py`, `test_pause_check.py`, `test_provenance.py`, `test_report.py`, `test_graph.py`: rewritten for levels. Cases take the core picks in `specs/rubric-thresholds.md`.
- Docs: `specs/test-cases.md` (add expected levels), `specs/roadmap.md` (new step), `.claude/skills/coherence-rubric/SKILL.md` (labels and the receiver warning move into the party-type rules).

## 7. Suggested order
1. Neo4j rename (small, unblocks everything).
2. Ledger fields, check outcomes, dates (no behaviour change).
3. Level rules and rubric rewrite, with Case 9 and Cases 3, 7, 8 as the first tests.
4. Pauses, then report and verifier.
5. Re-capture fixtures, remaining cases.

## Status (2026-12-28, end of day)
Done: Neo4j rename; ledger fields, check outcomes, dates; `levels.py`; manager spelling merge and citywide manager counts; level pauses (all five triggers: fragile level, HDFC and LLC, alias, outside owner, unverified receiver or manager claim via `--lead`); level report (badge, party, timing, scale, checks by outcome); cluster-specific report (core table, link-map and notes limited to the cluster); banned phrasing and level wording in the verifier; "current" needs a current registration; `level` and `capacity` stored on ledger items; `--cluster`, `--map-file` (reads the map's `ad86.json`), `--lead`; DOS collector (always runs; failed lookup is a check, not an error); legacy tests marked; docs updated.
Not done: court-docket specialist and claim checks against source passages (research phase); re-captured fixtures (`capture_fixtures.py --update` adds `footprints`, `manager_footprints`, `dos`, registration end dates); a real run on live data; cases 7 and 8 stay regression cores (not map clusters, see O4).
