# Research phase (design, 2026-12-28)

Confirms or rules out what the analysis leaves open, without treating a lead as evidence. Not built yet.

## Decisions (Bob, 2026-12-28)
- **R1:** a named respondent shared across core buildings in HPD litigation counts as a link at **level 2** ("a party HPD named as responsible for these buildings"). Level 1 stays for the deed owner, the HPD owner company, or a person who passes the reach test.
- **R2:** research runs only with `--research`.
- **R3:** the web agent starts with an **allowlist**.
- **R4:** budget is set per run: 12 searches, 20 fetches, and a token ceiling of 300,000 (input plus output, all research and validation calls). Bob accepted the numbers 2026-12-28; the ceiling is a proposal he can change.
- **R5:** a court order or HPD record the agent finds **can raise a level, only after Bob confirms it at a pause**, never automatically.

## Parts
1. **Primary-record collectors (no model, always run).**
   - `hpd_litigations` by lot: respondent, case type, open and closed dates, status, finding of harassment. Respondent strings are split on commas into names, "ET AL" is dropped, and spelling variants go through `resolved.canonical`. Source: HPD via the justfix Postgres. Names of people appear; no addresses.
   - Later: DOF tax-lien-sale list.
   - Not usable for owner identity: `oca_*` (housing court tables have no party names, only zip codes). `hpd_registrations` looks like a latest-registration snapshot; check for a history table before designing a registration-history specialist.
2. **Web research agent (`--research`).** Claude with search and fetch tools, aimed at gaps the analysis names: who a level-2 person is (owner, manager or receiver), alias pairs, who stands behind a managing company. Every claim carries a URL, a retrieval date and a short source passage (under 15 words of quoted text; the rest paraphrased).
3. **Claim validator** between the agent and the ledger. (a) The passage must appear on the fetched page. (b) A separate model pass, with a different prompt, judges whether the passage supports the claim. Outcomes: supported, unsupported, unresolved. Unsupported and unresolved claims go to the appendix, never into the report text.
4. **Ledger.** Supported claims become `lead` items (role context, tier none) with the URL as source. A lead about a person or manager on a link triggers the fifth pause (`unverified_claim`).

## Source rules
- **Allowlist (draft, Bob edits):** `nycourts.gov` (including eCourts and NYSCEF pages), `nyc.gov`, `ny.gov` (including the Department of State), `data.cityofnewyork.us`. Only these can yield a court order or an HPD record that may raise a level after a pause (R5).
- **Leads only, never raising a level:** news and advocacy sites (for example ProPublica, THE CITY, UNHP), and any other site.
- **Never:** sites that decline the fetch for legal reasons are not worked around; a login or CAPTCHA ends that source.
- A passage that comes from a court order must say what the order does (appoints a receiver, names an administrator); a docket caption alone is a lead.

## Budget (R4)
Search count alone does not bound cost: one fetched page can be large. Per run, defaults Bob can change: **12 searches, 20 page fetches, and a token ceiling** as the backstop. When any cap is reached the run stops researching, keeps what passed validation, and the report says what was not looked at ("not checked: budget reached").
Questions are ranked: (1) a level-2 person or manager with a large citywide footprint, (2) alias pairs, (3) the rest. The first questions get the first searches.

## Outcomes
Each research question records one outcome like the other checks: found, none found in the sources checked, not in our data, failed, not checked. "None found" never means "does not exist".

## Tests
Recorded search and fetch responses (no network in tests). A claim whose passage is not on the page is rejected. A claim from a non-allowlisted site never raises a level. A court-order lead raises a level only after a recorded human answer. Caps stop the run and appear in the report. Rubin-type respondent names appear as level-2 links in the 10594-1 cluster.

## Build order
1. HPD litigation collector and the level-2 respondent link (no model, no web).
2. Claim validator and the lead schema.
3. Research agent behind `--research`, with the budget.
4. Court-docket specialist (eCourts and NYSCEF pages found through the agent).

## Closed (Bob, 2026-12-28)
- **Q1:** the allowlist is right. News sites are searchable, as leads only.
- **Q2:** 12 searches and 20 fetches are right. Token ceiling 300,000 (proposed, adjustable).
- **Q3:** the colleague's court claims (receiver orders, Rubin as guarantor) are research questions, not facts, until a primary source supports them.

## Status
- **2026-12-28:** step 1 built. `collectors/hpd_litigation.py` (query `Q-hpd-litigation`), ledger kind `litigation`, level-2 link `respondent:NAME` in `levels.build_links`, fixture capture section `litigation` (run `scripts/capture_fixtures.py --update`). Tests: `tests/test_litigation.py`. Respondent text is split on commas ("ET AL" dropped, ", LLC" kept); names are exact-normalized and merged through the canonical map. Known weakness: a common person name shared by chance, and building staff named as respondents, would look like a link. Wording stays hedged ("HPD named X as a respondent").
- Idea only, not planned: a `CONNECTED_BY_LITIGATION` edge in the Watchline build. Kept out for now: it would make the reviewer's litigation check circular and the respondent column is unresolved free text.
- **2026-12-28 (rules after the first real run, Bob: "all three"):** (1) a respondent link counts only when the respondent has a case opened in the last 5 years on each of 2 or more core buildings; older ones stay in the ledger as history ("did not count toward the level"). (2) Near-identical spellings are one party: a legal-form difference ("... REALTY" and "... REALTY CORP") or a one-letter typo (`similar_managers`); names with digits only merge on the legal-form rule. (3) A respondent link never counts as a second, supporting link: `levels.relied_on` leaves it out of the fragile test, the reasons and the level text unless it is the only thing holding the level (then the level is fragile and pauses). Tests in `tests/test_litigation.py`; the level tests ignore the recaptured litigation rows.
- **2026-12-28 (7A and the court line):** the "not checked" line now reads "HPD housing litigation was checked. Supreme Court dockets and receivership orders were not, so a court-appointed receiver cannot be ruled in or out". A `7A` case type in `hpd_litigations` (a request for a court-appointed administrator) is recorded as a context item with capacity `receiver`, shown but never counted toward the level; with no 7A case the collector records a none_found check.
- **2026-12-28 (claim validator, step 2):** `watchline/pr/claims.py`: `Claim`, `validate_claims`, `source_class`. Checks in order: https and site class (official allowlist or other); passage (300 characters at most) is on the fetched page and names the entity; a separate model pass judges supported, unsupported or unresolved. Supported claims become `lead` items (made by llm, source "Lead, not verified: URL (official site or other, retrieved DATE)"); everything else becomes a `rejected` item for the appendix. Without a model nothing is accepted. No claim sets a level: raising one on a court order or HPD record, after a pause (R5), comes with the research agent. Ledger rule: an llm-made `lead` or `rejected` item rests on its fetched page, so it needs no `supports`.
