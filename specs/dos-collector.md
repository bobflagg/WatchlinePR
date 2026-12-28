# DOS collector (design, 2026-12-28)

A collector that looks up New York Department of State (DOS) filings for the companies in a cluster. **Leads only: it never creates or raises a level.** **Built 2026-12-28** (`collectors/dos.py`, `Q-dos-by-name`, fixture section `dos`); tested on fake rows only, not yet on live data.

## What the data is
`DosEntity` nodes in the justfix KG have no relationships, on purpose: a DOS record matches an HPD owner or deed grantee **by name only**, and one name can have several records. Properties: `nameKey`, `name`, `dosId`, `entityType`, `jurisdiction`, `filingDate`, `processName`, `processAddress`, `processCity`, `processState`, `processZip`, `processAddressEntities`.
Checked 2026-12-28: 119,884 distinct name keys, 119,925 records; at most 3 records per key, and 39 keys have more than one.

## Match
- At query time, never as a stored edge. Look up `DosEntity` by `nameKey` for each owner company, deed grantee and managing company on the core buildings.
- Normalize our names the way `nameKey` is built (confirm on a sample before building). Use our `canonical` spellings, so a merged spelling variant is looked up once, and look up each variant too.
- A name-only match is a **lead**. Say "a DOS filing with the same name", never "the DOS record of".

## Outcomes (ledger `check` items, one per name looked up)
| Result | Outcome | Wording |
|---|---|---|
| no record with that key | `none_found` | no DOS filing under this name (no result in the records checked) |
| exactly one record | `found` | one DOS filing has this name |
| two or more records | `found`, ambiguous | N DOS filings share this name; we did not pick one |
| query error | `failed` | the DOS lookup failed, so this is unknown |
| not run | `not_checked` | DOS filings were not checked |

Today the court-and-DOS line is one `not_checked` item. When this collector exists, split it: DOS becomes one of the above, courts stay `not_checked`.

## What goes in the ledger
- Kind `dos`, role `context`, tier `none`, `level` empty. Fields kept: dos id, entity type, jurisdiction, filing date, process name.
- Source "NY Department of State, via the justfix KG (name match)", query id `Q-dos-by-name`, `as_of` = filing date.
- The process address is **compared, not printed** when the process name is an individual (it is often a person's own address; the no-home-address rule stays). Business or lawyer addresses may be printed.

## How it is used
0. **Weak leads (added 2026-12-28, after the first real runs):** (a) companies on the cluster whose DOS filings share a process agent at addresses 20 or more entities use (for example a law firm), and (b) companies filed on the same day. Both appear in "What we couldn't confirm" as name-match leads, never name an attorney or an individual, and change no level. The 10594-1 CAP companies show both (filed 2022-06-27; the same attorney as process agent).
1. **Aliases:** two names that no HPD record connects but whose DOS filings share a process name or process address become a stronger proposal for the alias pause ("possibly the same", reason "DOS filings share a process agent"). Still a pause, never an automatic merge.
2. **Who stands behind a managing company:** a DOS filing for a manager (for example Estate Realty Group Inc) can show a process name that is also on a core owner company. Reported in "What we couldn't confirm" as a lead, in the wording above.
3. **Hub check:** a process address shared by many unrelated companies (a registered-agent office) is a hub, the same rule as for HPD agent offices. Reuse `address_hubs`.
4. **Never:** a level, a party type, or a "same owner" sentence.

## Verifier
- A sentence that uses a DOS lead must cite the `dos` item and contain "DOS filing" or "name match".
- Banned: "registered to", "is the owner", "controls".

## Tests
- Fake `DosEntity` rows in the fixture capture (`dos` section, queried by name key).
- 0, 1 and 2 records for a name, each giving the right outcome.
- A DOS match changes no level on cases 1 to 9.
- Two names with a shared process name produce an alias proposal and pause.
- A shared process address that is a hub gives no proposal.
- An individual process address appears in no report text.

## Open questions
- **D1 (sampled 2026-12-28, 17 company names from cases 1, 4 and 9):** exact `nameKey` match found 7. The misses fall into three kinds.
  - **Street words:** DOS spells them out ("1699 TOPPING AVENUE LLC", we had "AVE"). Our `abbreviation_key` already gives the long form, so look up both the name and its `abbreviation_key`.
  - **HDFCs (tested):** one of six HDFC names matched an expansion: "BURNSIDE HDFC" is "BURNSIDE HOUSING DEVELOPMENT FUND CORPORATION" (a not-for-profit record). The other five, with street words spelled out and with the "CORPORATION", "COMPANY", "CORP" and "HDFC" endings, had no DOS record, and a search for those street names inside HDFC-style records found none. Most HDFCs are not in this DOS data (about 440 HDFC-type records in all), so "none found" is the usual HDFC result. Look up the "HOUSING DEVELOPMENT FUND CORPORATION" and "COMPANY" endings anyway; it is cheap.
  - **Not in DOS data:** "JOEFFI LLC" has no near record. The set (119,925 records, 74% domestic LLCs, about 1,500 not-for-profit and HDFC records) is not every filing, so "none found" means "none in this data".
  Do not expand single letters (E to EAST, W to WEST): DOS uses both forms for the same street and the guess would create false matches.
- **D2 (decided, Bob 2026-12-28): always run the DOS lookup.** No switch. It is read-only. When the KG has no `DosEntity` nodes, or the query fails, the result is a `not_checked` or `failed` check item, and the report says so.
- **D3 (checked 2026-12-28):** `processAddressEntities` is a **number**: how many DOS entities use the same process address, not a list. It gives the hub check without a second query. Of 119,925 records, 86,722 share a process address with another entity, 32,291 share it with 20 or more, and the largest address is used by 64,597 (a registered-agent service). Rule: a process address with `processAddressEntities` of 20 or more is a hub and never supports an alias proposal. Between 2 and 19, it supports a proposal only together with a shared process name. Process name and address are empty on about 170 records each.
