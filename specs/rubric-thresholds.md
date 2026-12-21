# Rubric thresholds

Agreed with Bob 2026-12-21, calibrated on the six cases in `specs/test-cases.md`. Shares are of the portfolio's lots in the report's Assembly District. The `coherence-rubric` skill holds the evidence tiers and wording; this file holds the numbers.

## Verdicts
| Verdict | Rule |
|---|---|
| Appears to have one owner | One owner entity, or one named person as head officer or individual owner across the owner companies, covers at least 80% of the district lots. No HDFC, nonprofit or public owner type on those lots. |
| Appears run as one operation; ownership unconfirmed | No single owner at 80%, but at least 80% of district lots share one managing agent office, plus at least one more independent signal: shared mortgage, same-day sibling deeds, or a verified deed, Splink or company edge. |
| A network of separate owners | HDFC, nonprofit or public owners hold at least 50% of district lots. Add "run from one office" when they share a manager. Lots with other owner types (for example LLC or HDFC + LLC) get their own flag, listed separately. |
| Can't tell | Everything else. |

## Small districts
With fewer than 3 lots in the district, the verdict is "can't tell", with one exception: a clean single owner. If one owner entity or one named person covers every district lot and there are no negative flags, assert "appears to have one owner" even with only 2 lots (Case 3). The report always states the district count (for example "2 of 5 buildings are in AD 86").

## Pause triggers (ask Bob, with the evidence attached)
- The best verdict is within 10 points of a threshold.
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
| 1 `17790-1` | HDFC about 83% | Network of separate owners, run from one nonprofit office; 8 LLC lots flagged |
| 2 `12250-1` | Largest officer share 3 of 8 (38%); agent office 100%; shared mortgage | Appears run as one operation; ownership unconfirmed |
| 3 `67848-1` | One owner entity, 100% (2 lots in AD 86) | Appears to have one owner (small-district exception) |
| 4 `73276-1` | One person, 100% | Appears to have one owner, held through separate companies |
| 5 `9201-1` | One person, 100% | Appears to have one owner |
| 6 `55513-1` | One person, 100% | Appears to have one owner |

Re-check these against real collector output once the collectors exist (roadmap step 4).
