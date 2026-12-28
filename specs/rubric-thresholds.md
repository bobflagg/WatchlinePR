# Level scale for "reliably one landlord"

Agreed with Bob 2026-12-27, replacing the verdict table of 2026-12-21/22 (kept in `specs/archive/rubric-thresholds-v1.md`). Spec only; no code. Module changes are in `specs/module-changes.md`. The `coherence-rubric` skill holds evidence tiers and wording.

## What the reviewer answers
Criterion 5 of the AD86 map is **"tenants face the same party"**, not common ownership. For one map cluster (three core buildings), the reviewer says how well the records connect those buildings to one party, what kind of party it is, and what is unconfirmed. Results are leads, not determinations.

## Unit of review
- Input: portfolio id, Assembly District, and the cluster's **three core buildings (BBLs)**, taken from the map.
- Other buildings of the portfolio are **context**: listed and mapped, never counted toward the level.
- One level per cluster.

## The five levels
| Level | Label | A pair of core buildings is joined at this level when |
|---|---|---|
| 1 | One recorded owner | Their latest deeds go to the same owner entity (spelling variants merged), or the same named person is HPD head officer or individual owner of both owner companies and passes the reach test (see below). An HDFC owner is level 1 with an **HDFC flag** and its own note. |
| 2 | One operator | The same HPD head officer, site manager or managing agent office (not a postal-address hub) is registered for both, or a verified court order appoints one receiver or manager for both. |
| 3 | Linked by deals | Their latest deeds were filed together (same ACRIS submission) or share a seller or co-grantor (not a city agency or lender); a shared mortgage or financing agreement; same-day sibling deeds; a verified deed edge; or a company link with owner basis. |
| 4 | Linked by record matching | Only Splink groups, company links with mixed, agent or unverified basis, or name and address matches connect them. Shown with a weaker label. |
| 5 | Nothing found | No link in the records checked. Not shown on the map. |

**Cluster level = weakest link.** Treat the three core buildings as nodes and join pairs by the rules above. The cluster's level is the best level L such that all three buildings sit in one connected group using links of level L or stronger. (Example: A-B at level 1 and B-C at level 3 gives level 3.)

Levels 1 to 4 are all shown. Levels 1 to 3 pass the "same party" test with increasing weight of detail; level 4 is a lead to verify. Each level has a fixed template sentence.

## Party type
Every result names the kind of party that links the buildings: owner; operator, manager or receiver; financing or transaction link; record match. A person or agent office registered for a very large number of unrelated owners is described as "operator (may be a manager or court-appointed receiver)", never as owner.

## Splink and company links
They are strength markers at every level, not a level of their own.
- Confirmed Splink group (every node joined by same name and same business address) or company link with owner basis: medium tier, counts toward the level.
- Partial or name-only Splink, and company links with mixed, agent or unverified basis: tier none; they can support level 4 only.
- A Splink group does not count again as a second independent signal where HPD officer records already support the level (it restates them).
- The company link's role basis (owner, mixed, agent, unverified) appears in the label.

## Dates
- Every link item carries its own dates: signed and recorded (deeds), registration date and end date (HPD), order dates (court).
- Every claim carries an **as of** date: the latest record that supports it.
- HPD registration with an end date in the future: **current**. Anything else: **historical**, shown as "as of <date>", never "currently".
- A receiver's end date is "not verified" unless a source gives it.

## Rules added while building (2026-12-27)
- People are merged by spelling variant before the reach test, and the largest variant count is used.
- A person link is level 1 only when neither building's latest deed owner is an HDFC, nonprofit, public or HDFC-plus-LLC owner, or outside the landlord group. Otherwise the same link is level 2.
- A person whose citywide count cannot be found uses this portfolio's own lot count, and the ledger records a "not in our data" check.

## Check outcomes (ledger)
Every check records one outcome: **found**, **none found**, **not in our data**, **failed**, **not checked**. "What we couldn't confirm" reports them separately ("no result in the records checked"; "court records were not checked"). Unresolved is never written as a negative. Banned phrasing: "not connected", "unrelated". Allowed: "no link found in the records checked".

## Pause triggers (replace margin-based triggers)
Each pause carries its evidence.
1. **Fragile level**: dropping any one link would lower the cluster's level.
2. HDFC and LLC co-grantees on a core building.
3. A name alias with no shared record (for example Kenny and Kourosh).
4. A core building whose latest deed owner is outside the landlord group.
5. (New) Receiver or manager claim from a source that is not a court order or HPD record (leads only; never raise the level).

## Expected levels on the existing cases (on paper; confirm on real output)
| Case | Expected | Why |
|---|---|---|
| 1 `40068-1` | 2 as built (confirmed, O5) | Cluster (a): two HDFC buildings share a deed owner and the nonprofit Fordham Bedford Housing Corporation is the registered manager of two of the three. The masked-address hub rule applies to agent offices, not to the manager's name (open question O5). |
| 2 `12250-1` | 2 | One Bronx agent office on every AD 86 building; shared mortgage and sibling deeds also give level 3. |
| 3 `67848-1` | 1 | One owner entity. |
| 4 `73276-1` | 1 | One person across three LLCs (subject to O1). |
| 5 `9201-1` | 1 | One person, head officer on all (O1). |
| 6 `55513-1` | 1 | One person (O1). |
| 7 `53561-1` | 1 for the all-Reclaim core; 2 for a core that mixes Reclaim and The Wilton | Same HDFC owner gives level 1. Across two HDFCs the shared head officer and managing agent (Sycamore Birch) are operator links: an HDFC has no person as owner, so an officer link is never level 1 there. HDFC flag both ways. |
| 8 `51746-1` | 1 | One HDFC (Reclaim Round II) holds the lots of the core. HDFC flag and note. |
| 9 `10594-1` CAP cluster | 2 (reach test: Lagowitz 46 > 20) | Shared HPD officer across all; deeds filed together and one financing agreement also give level 3. Label notes common owner unconfirmed. |

## Reach test (decided 2026-12-27; threshold of 20 accepted by Bob 2026-12-28, revisit if a case lands between 15 and 46)
A named-person link is level 1 only if the person is HPD head officer or individual owner on **no more than 20 registered lots** citywide. Above that the same link is level 2 ("operator, may be a manager or receiver"). The count uses current HPD registrations (head officer and individual owner rows).

Why 20: footprints on 2026-12-27 were Lagowitz 46 (the 10594-1 receiver-like case), Goldstein 15, Abrahamson 13 (+1 as individual owner; HDFC case), Nasab 7, Mitaj 6, Muriana 5, Benhammou 2. The only gap is between 15 and 46, and it rests on one receiver example, so Bob should treat 20 as a placeholder and revisit it as cases accumulate. A wrong threshold changes only the wording (owner or operator), not whether the cluster passes.

## Test clusters (decided 2026-12-27: the map's own clusters)
From the map's latest output (`AD86/output/ad86.json`, generated 2026-12-27, violations through 2026-12-24, 21 clusters; `ad86-no-hdfc.json` has 14). Cluster ids now match our portfolio ids. For cases the map lists no cluster for (7 and 8), the map's rule was applied without the district-rate cutoff on the older 2026-12-15 data; recompute those two on current data.
| Case | Core buildings (BBL) | Source |
|---|---|---|
| 1 `40068-1` | 2374 Webster, 2273 Tiebout, 2254 Grand Concourse (2030310034, 2031450028, 2031580015) | map cluster #1, `40068-1 (a)`; clusters (b) (Webster 2382/2406/2416, #2) and (c) (Walton, #6) are extra tests |
| 2 `12250-1` | 1970 University, 2128 Jerome, 2055 Harrison (2028680123, 2031790031, 2032100059) | map cluster #7 |
| 7 `53561-1` | 2242 Valentine, 2321 Tiebout, 314 E 183 St (2031450012, 2031460063, 2031450024) | map rule below the rate (not a map cluster) |
| 8 `51746-1` | 45 and 67 W Tremont, 2010 Grand (2028690034, 2028690040, 2028700016) | map rule below the rate (not a map cluster) |
| 9 `10594-1` | 2322 Grand, 41 W 184 St, 2291 University (2031980020, 2031990001, 2032180064) | map cluster #5; 226 W Tremont is a district lot but context |
| 3, 4, 6 | none: only 2 district lots | regression pairs; the reviewer accepts 2 or 3 core buildings, the map sends 3 |
| 5 `9201-1` | none: 3 lots, not within 400 m | regression only |

## Open questions
- **O5 (decided, Bob 2026-12-27): no filter on named managers.** A managing agent or site manager that is a named company (for example a nonprofit that manages many HDFCs) is level 2, because tenants do face it. The scale is shown in the text instead: "and for at least N lots citywide" (citywide HPD lots, summed over the spelling variants merged in this portfolio). Hub filtering stays for shared postal addresses only. Spelling variants of a manager name (Fordham Bedford Housing Corp / Corporation / typos like Bedgord, Housinf) are merged when the names are alike (ratio 0.9, legal-form words unified, numbers must match) and HPD lists the same business address for both; each merge is a ledger item.
- **O3: persistence (criterion 4)** is out of scope here, but the date fields are meant to feed it.
- **O4 (checked 2026-12-28): cases 7 and 8 are not map clusters.** None of their test buildings is in any cluster of `ad86.json` (2026-12-27, with HDFCs) or `ad86-no-hdfc.json`. They stay as regression cores picked from the 2026-12-15 data (case 7: all Reclaim core, plus the mixed Wilton and Reclaim core; case 8: three HDFC buildings), not as map clusters. To recompute them, run the map with a lower cut for those portfolios; that needs the map's database access, which the reviewer session does not have.
