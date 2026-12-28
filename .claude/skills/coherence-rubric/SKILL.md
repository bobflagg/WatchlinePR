---
name: coherence-rubric
description: Rubric for judging whether a Watchline portfolio is coherent (run as one operation, one owner, or a network of separate owners) from an evidence ledger. Use when scoring a portfolio, designing the rubric node, or interpreting test cases. Numbers live in specs/rubric-thresholds.md.
---

# Coherence rubric

**Update 2026-12-28:** for a map cluster the reviewer reports a **level**, not the verdicts below: 1 one recorded owner, 2 one operator, 3 linked by deals, 4 linked by record matching, 5 nothing found (not shown). The cluster's level is the best level at which every core building is connected; a person link counts as owner (level 1) only when the person is HPD head officer or individual owner on 20 or fewer lots citywide. Splink and company links are strength markers, never their own level. Unresolved is never written as a negative. Source of truth: `specs/rubric-thresholds.md`. The verdict labels below still describe the whole-portfolio path (no `--cluster`).

Status: thresholds agreed 2026-12-21 and kept in `specs/rubric-thresholds.md`. Use those numbers; do not invent others. Changes go through Bob.

## Verdict labels (plain, hedged)
1. "Appears to be run as one operation": common management/operator evidence.
2. "Appears to have one owner": common ownership evidence (rarer, needs a deed or officer source).
3. "A network of separate owners": separate entities, no shared control (for example HDFCs run from one office).
4. "Held by one HDFC": one HDFC holds every district lot (3 or more). "Predominantly held by one HDFC": one HDFC holds at least 80% and others hold the rest. Both keep the word HDFC, name the district count, and say that shared officers and managers show shared leadership and management, not personal ownership. A single owner is checked before the 80% rule. (Bob, Cases 7 and 8, 2026-12-22.)
5. "Several separate owner groups with shared management": the deeds split the district lots into groups (different latest owners, not recorded together) but one officer or agent covers at least 80%. A person who is head officer of dozens of unrelated companies may be a receiver or professional manager, not an owner. (Bob, 10594-1, 2026-12-22.)
6. "Can't tell": mixed or thin evidence. Always allowed, never penalized.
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
HDFCs whose names share a stem but differ in wording (Reclaim HDFC and Reclaim Round II HDFC) are different legal entities: never merge them on name alone. (Bob, Cases 7 and 8.)

Merge automatically when names differ only by spelling and the HPD business address matches (for example Benhammou/Benhammov). Loose company-name matches (for example 2180 W LLC / 2180 Walton LLC) also merge automatically when the HPD address and officer match. (Bob, Case 5.) Do not pause. Record every automatic merge in the report appendix. Pause when names are only similar, or the address is a postal-address hub. (Bob, Case 4.)

## Wording by strength
When strong evidence agrees across independent sources (as in Case 3), state the verdict plainly, link the records, and give the district count (for example "owner is coherent; 2 of 5 buildings are in AD 86"). Hedge in proportion to the evidence, not by habit. (Bob, Case 3.)

## Negative flags (lower confidence or change the verdict)
- HDFC, nonprofit, supportive-housing or City/lender owner: pushes toward "network of separate owners", or toward the two HDFC verdicts when one HDFC holds every or at least 80% of the district lots.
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
