# Rubric thresholds

Agreed with Bob 2026-12-21; two HDFC verdicts added 2026-12-22. Calibrated on the cases in `specs/test-cases.md`. Shares are of the portfolio's lots in the report's Assembly District. The `coherence-rubric` skill holds the evidence tiers and wording; this file holds the numbers.

## Verdicts
| Verdict | Rule |
|---|---|
| Appears to have one owner | One owner entity, or one named person as head officer or individual owner across the owner companies, covers at least 80% of the district lots. No HDFC, nonprofit or public owner type on those lots. |
| Appears run as one operation; ownership unconfirmed | No single owner at 80%, but at least 80% of district lots share one managing agent office, plus at least one more independent signal: shared mortgage, same-day sibling deeds, or a verified deed, Splink or company edge. |
| Held by one HDFC | One HDFC (HPD corporate owner, confirmed by the latest deed) holds every district lot, with at least 3 district lots. Checked before the 80% rule. |
| Predominantly held by one HDFC | One HDFC holds at least 80% of the district lots and other owners hold the rest. The detail gives the owner counts. |
| A network of separate owners | HDFC, nonprofit or public owners hold at least 50% of district lots. Add "run from one office" when they share a manager. Lots with other owner types (for example LLC or HDFC + LLC) get their own flag, listed separately. |
| Can't tell | Everything else. |

Order of checks: "appears to have one owner" (no HDFC, nonprofit or public owner types), then "held by one HDFC", then "predominantly held by one HDFC", then the operation and network rows. A single owner always takes precedence over the 80% rule.

Wording for the two HDFC verdicts (Bob, 2026-12-22): the label keeps the word HDFC, because an HDFC is not a private landlord. The detail names the owner entity and its district count (for example 8 of 10), and states any shared head officer and managing agent. It adds that these registrations show shared leadership and management and do not establish personal ownership or unilateral control by an officer. HDFCs with similar names (for example Reclaim HDFC and Reclaim Round II HDFC) are different legal entities and are never merged on name alone; they follow the "names only similar" pause rule in the `coherence-rubric` skill.

## Small districts
With fewer than 3 lots in the district, the verdict is "can't tell", with one exception: a clean single owner. An HDFC owner carries a negative flag, so it is not a clean single owner and the HDFC verdicts need at least 3 district lots. If one owner entity or one named person covers every district lot and there are no negative flags, assert "appears to have one owner" even with only 2 lots (Case 3). The report always states the district count (for example "2 of 5 buildings are in AD 86").

## Pause triggers (ask Bob, with the evidence attached)
- The best verdict is within 10 points of a threshold. Exactly 80% for "predominantly held by one HDFC" counts (Case 7, 8 of 10).
- HDFC + LLC co-grantees on lots that decide the verdict.
- A name alias with no shared record (for example Kenny and Kourosh).
- At least 20% of district lots have a latest deed owner outside the landlord group.
Other merges follow the rules in the `coherence-rubric` skill (automatic when spelling and HPD address match; recorded in the appendix).

## What counts
- Named person: after merging spelling variants. The address does not matter for this link, because management addresses are shared by many unrelated owners.
- Address-only links count as weak, and a postal-address hub (an address used by several possible landlord groups) never counts as ownership evidence on its own.
- Lots outside the district are noted but never count toward a verdict.

## Check against the cases (on paper)
| Case | Share | Verdict |
|---|---|---|
| 1 `40068-1` | District capture 2026-12-22: 57 lots, 23 HPD owner entities, largest United Neighbors 10 of 57 (18%); network share 53 of 57 (93%) | Network of separate owners, run from one nonprofit office; LLC lots flagged |
| 2 `12250-1` | Largest officer share 3 of 8 (38%); agent office 100%; shared mortgage | Appears run as one operation; ownership unconfirmed |
| 3 `67848-1` | One owner entity, 100% (2 lots in AD 86) | Appears to have one owner (small-district exception) |
| 4 `73276-1` | One person, 100% | Appears to have one owner, held through separate companies |
| 5 `9201-1` | One person, 100% | Appears to have one owner |
| 6 `55513-1` | One person, 100% | Appears to have one owner |
| 7 `53561-1` | 10 district lots, 2 HDFCs: Reclaim HDFC 8 (80%), The Wilton HDFC 2; at the 80% boundary, so the review trigger fires | Predominantly held by one HDFC (Bob, 2026-12-22) |
| 8 `51746-1` | 4 district lots, 1 HDFC: Reclaim Round II HDFC 4 of 4 (100%) | Held by one HDFC (Bob, 2026-12-22) |

Re-check these against real collector output once the collectors exist (roadmap step 4).

## Margin (as built, 2026-12-22)
`rubric()` reports `margin` in points: the deciding share minus its threshold (80 for one owner, either HDFC verdict and the agent office; 50 for the network). "Held by one HDFC" is measured against the 80% line of "predominantly held" (Case 8: 20). With fewer than 3 district lots there is no margin. For "can't tell" it is the smallest shortfall among the near misses. The pause check fires at a margin of 10 or less.


## Several owner groups, and outside deed owners (added 2026-12-22, from the 10594-1 review)

- **Uncovered lots.** For the one-owner test, a lot whose latest deed owner is outside the landlord group does not count as covered, even when HPD lists the named person on it. 10594-1: 6 of 9 covered (67%), below 80%, so no "one owner".
- **Deed groups** (`collectors/deed_groups.py`). District lots are tied when their latest deeds share an owner, were filed in one ACRIS submission (same first 13 digits of the document id), or share a seller or co-grantor that is not a city agency or lender. Groups are joined transitively. Each group of two or more lots is a medium-tier ledger item.
- **Verdict "Several separate owner groups with shared management".** Checked after the HDFC and network rules and before the agent-office rule. It applies when the deeds give two or more groups, the largest group covers less than 80% of the district lots, and one named person or agent office is on at least 80% of them. No margin. The detail says a shared officer or manager does not show common ownership, since the person may act as a manager or court-appointed receiver.
- **Pause.** The outside-owner pause is skipped when the verdict is already "Can't tell" or "Several separate owner groups".
- **Report dates.** The lot table shows the date a deed was signed (ACRIS document date) and the date it was recorded.

## Company links (added 2026-12-26)

The Watchline build now has `watchline_company_nodes` (corporation, nodeid), so company edges can be explained. Each pair of the portfolio's nodes that share a corporation becomes one ledger item, checked against the HPD registrations of the two records' own lots:
- **owner**: HPD lists the corporation as a corporate owner on both sides. Medium tier. Counts as an independent signal for "Appears run as one operation; ownership unconfirmed". Never counts toward "one owner" or "several groups".
- **manager**: the corporation is an owner or managing agent on both sides, but not an owner on both. Tier none: this is the shared-manager error nlr's README reports.
- **unverified**: HPD does not show the corporation on either record's lots. Tier none.
- A company edge with no shared-corporation row (a merge chained through a third owner) and every Splink edge stay "unexplained", as before. The watchline_splink_nodes table does not exist yet.

## Splink links and build stamps (added 2026-12-26)

`watchline_splink_nodes` lists the HPD owner records Splink treated as one person (owner_id, nodeid, name, business address fields, shared bbls, HPD contact ids, count of records matching no node).
- One ledger item per owner group that holds two or more of the portfolio's nodes. **confirmed** (medium tier): the records of every node join up by the same name and the same business house, street and ZIP. **partial** or **name_only** (tier none): not enough shared detail, so not evidence. Addresses are compared only; they are never shown in a report.
- A Splink group is NOT an independent signal for "Appears run as one operation": it restates the same HPD officer records the person share already counts. It supports the report text only.
- A company link now takes its basis (owner, mixed, agent, unverified) from the `roles` stored in `watchline_company_nodes`; the HPD name-match is only a fallback for old fixtures.
- Provenance rows carry `built_at`. If the stamps among the tables differ by more than an hour, the report adds a caution to "What we couldn't confirm".
