# Portfolio coherence report: plan

Status: planning (no code yet). Last updated 2026-12-20.

## Purpose
Given one Watchline portfolio and one Assembly District (AD), investigate in detail
whether the portfolio's buildings in that district are run as one operation, and
produce an easy-to-review HTML report. Readers: organizers and the Assemblymember's office.

## Why
Watchline portfolios are built mostly from address-based links, which can be weak or
misleading. Example: portfolio 17790-1 (134 lots) is a network of ~40 separate HDFCs
managed from one nonprofit's office, not one landlord. A report should say so plainly.

## Decisions so far
- Architecture: hybrid. Deterministic LangGraph pipeline gathers evidence; the LLM only
  resolves ambiguities, explains, and writes. Deep Agents may be used for an optional
  web-research subagent.
- Scope v1: one portfolio at a time (portfolio ID + AD).
- Output: HTML report, no further review after generation.
- Data access: read-only connections to Neo4j (justfix KG) and two Postgres databases. No writes.
  - `JUSTFIX_DATABASE_URL`: nycdb tables (HPD, ACRIS, PLUTO, DOF).
  - `WATCHLINE_DATABASE_URL`: the portfolio build tables (`wow_edges`, `watchline_edges`, `watchline_portfolios`, `landlords_with_connections`) and the provenance tables (`watchline_deed_nodes`, `watchline_company_nodes`, `watchline_curated_nodes`).
  - Both URLs are in `.env` (git-ignored). Never print or commit them. The app opens each connection with `default_transaction_read_only=on`.
- Human-in-the-loop inside the app (LangGraph interrupt + checkpointer). Bob answers
  pause prompts.
- Rubric thresholds: drafted together after reviewing the test cases
  (see specs/test-cases.md).

## Pipeline (draft)
1. Scope: portfolio lots in the AD (AD from PLUTO, pluto_latest_districts_25a.assem_dist;
   the graph's Lot nodes have no AD property).
2. Evidence collectors (plain queries, no LLM):
   - Graph links among the portfolio's landlord nodes, by edge type and weight.
   - HPD registrations: corporate owner, head officer/officers, agent, site manager,
     business addresses.
   - Deeds: latest grantee per lot, same-day sibling LLCs, shared "c/o" parties,
     deeds that contradict the landlord grouping.
   - ACRIS mortgages/agreements: shared loans, lenders, party address history.
     (Signatory names are not in the open data.)
   - Owner-type flags: HDFC, nonprofit-managed, HDFC + LLC co-grantee, individual.
3. Rubric over the ledger: strong / medium / weak links plus negative flags.
4. LLM steps: name/entity resolution, interpretation of anomalies, optional web
   research, report writing.
5. Verifier: every sentence in the report must cite an evidence-ledger item.
   Unsupported claims are dropped. The verdict comes from the rubric, not free text.
6. HTML report.

## Pause points (human-in-the-loop)
Pause and ask Bob one specific question, with evidence attached, when:
- two names might be the same person
- evidence contradicts itself (e.g. landlord group vs latest deed)
- ownership structure is unclear (e.g. HDFC alongside an LLC)
- confidence is below threshold
The report records which choices a person made.

## Report outline
- Verdict with confidence label (plain, hedged wording: "appears to be run as one
  operation" / "a network of separate owners" / "can't tell").
- Short reasons; link map; building table for the AD; "what we couldn't confirm" box;
  appendix with sources and queries.
- Names entities and officers as they appear on public registrations. No individuals'
  home addresses or other personal detail.

## Why the Watchline DB is needed
Graph edges give a type and weight but not the reason. The provenance tables say which deed joined two landlords (`watchline_deed_nodes`), which shared corporation (`watchline_company_nodes`) and which hand-verified entry (`watchline_curated_nodes`), so the evidence collector can cite the deed or company behind a strong edge. `watchline_edges` also keeps every edge type per pair, which the graph reduces to one.

## Known data gotchas (learned 2026-12-20)
- HPD `contactdescription = 'HDFC'` is unreliable (35 vs ~876 name-matched HDFC owner
  registrations in the Bronx). Match on names / DOF exemptions instead.
- A shared business address can be a management office, not an owner
  (2751 Grand Concourse = Fordham Bedford Housing Corp; 66 Mineola Ave = Royal Blue
  Property Management).
- Watchline and WoW portfolio IDs overlap (e.g. 12250-1 exists in both, as different groups).
- An HDFC grantee is not automatically a non-lead: ~94 Bronx-area lots show HDFC + a named
  LLC on the deed, which may be a preservation/tax-credit structure with private partners.
- Landlord groupings can be stale after a sale; compare against the latest deed.
- ACRIS tables are large: filter legals by borough/block/lot first, then fetch parties by
  `documentid IN (...)`; joins time out.

## Open items
- Third test case: a clean single-owner portfolio, ideally in or near AD 86.
- Rubric thresholds.
- Evidence-ledger format and LangGraph state/nodes (specs/).
- HTML report template.
