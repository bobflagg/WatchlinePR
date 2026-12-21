---
name: coherence-rubric
description: Rubric for judging whether a Watchline portfolio is coherent (run as one operation, one owner, or a network of separate owners) from an evidence ledger. Use when scoring a portfolio, designing the rubric node, or interpreting test cases. Numbers live in specs/rubric-thresholds.md.
---

# Coherence rubric

Status: thresholds agreed 2026-12-21 and kept in `specs/rubric-thresholds.md`. Use those numbers; do not invent others. Changes go through Bob.

## Verdict labels (plain, hedged)
1. "Appears to be run as one operation": common management/operator evidence.
2. "Appears to have one owner": common ownership evidence (rarer, needs a deed or officer source).
3. "A network of separate owners": separate entities, no shared control (for example HDFCs run from one office).
4. "Can't tell": mixed or thin evidence. Always allowed, never penalized.
Operator and owner are separate questions. Report both when they differ, for example "appears run as one operation; ownership unconfirmed". Only lots in the report's Assembly District count toward the verdict; other lots may be noted as outside the district. (Bob, Cases 1 and 2.)

## Evidence tiers
Strong (each independent of the portfolio build):
- Same HPD HeadOfficer/IndividualOwner person across entities, with the same business address.
- Same-day deeds between sibling LLCs or to one grantee from related grantors (restructuring).
- Same managing agent and site manager across buildings, at one office address.
- The same named person (after merging spelling variants) as head officer or individual owner across the owner companies of the lots in the district: strong evidence of common ownership, as long as that person covers enough of the district lots (80%; see `specs/rubric-thresholds.md`). The address does not matter for this link, because hub addresses are used by many unrelated people. (Bob, Case 5; calibration found Cases 3 and 5 sit on heavily shared management addresses.)
- Shared mortgage or consolidation documents across entities (ACRIS).
Medium:
- A multi-lot deed bought together (for example two lots for $7M on one day) links those lots. (Bob, Case 5.)
- Shared business address that is not a known management or agent office.
- CONNECTED_BY_DEED / SPLINK / COMPANY edges whose provenance row checks out.
- Name matches that survive spelling-variant merging.
Weak:
- Address-only or name-only graph edges, especially on a shared agent or mail-drop address.
- Same neighborhood or same era of purchase.

## Source and age rules
- A head officer who lists one of the buildings as his own address counts for more than one at a distant business address. (Bob, Case 6.)
- Old deeds do not lower confidence when the current HPD registration agrees. (Bob, Case 6.)
- Commercial property-data profiles (for example Pincus Co) and other secondary sources are leads, not evidence. Never repeat their claims in a report without a primary record. An alias they supply (for example Kenny and Kourosh) is a pause, not an automatic merge. (Case 6.)

## Entity merging
Merge automatically when names differ only by spelling and the HPD business address matches (for example Benhammou/Benhammov). Loose company-name matches (for example 2180 W LLC / 2180 Walton LLC) also merge automatically when the HPD address and officer match. (Bob, Case 5.) Do not pause. Record every automatic merge in the report appendix. Pause when names are only similar, or the address is a postal-address hub. (Bob, Case 4.)

## Wording by strength
When strong evidence agrees across independent sources (as in Case 3), state the verdict plainly, link the records, and give the district count (for example "owner is coherent; 2 of 5 buildings are in AD 86"). Hedge in proportion to the evidence, not by habit. (Bob, Case 3.)

## Negative flags (lower confidence or change the verdict)
- HDFC, nonprofit, supportive-housing or City/lender owner: pushes toward "network of separate owners".
- HDFC + LLC co-grantee: unclear structure, so pause for a human.
- Latest deed contradicts the landlord grouping.
- Postal-address hub: an address that several possible landlord groups use (for example 66 Mineola Ave, 2751 Grand Concourse). It is not evidence of one owner on its own; treat it as weak unless other sources agree. (Bob, Case 2.)
- Portfolio was split by Louvain (over 300 buildings) or links come only from Splink/company edges.
- Evidence older than the thresholds allow (for example 2007 deeds only).

## Rules
- One edge in the graph is never enough: it is a lead, not a finding.
- Count independent evidence sources, not edges. Five address edges to one agent office = one weak source.
- Every rubric input and score is an evidence-ledger item the report can cite.
- Confidence below the pause triggers in `specs/rubric-thresholds.md` fire a pause prompt.
