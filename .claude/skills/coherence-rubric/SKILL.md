---
name: coherence-rubric
description: DRAFT rubric for judging whether a Watchline portfolio is coherent (run as one operation, one owner, or a network of separate owners) from an evidence ledger. Use when scoring a portfolio, designing the rubric node, or interpreting test cases. Thresholds are not final.
---

# Coherence rubric (draft; thresholds TBD with Bob)

Status: structure only. Do NOT invent numeric thresholds. Bob and Claude set them together after Bob fills in his conclusions in `specs/test-cases.md`. Calibrate against those cases.

## Verdict labels (plain, hedged)
1. "Appears to be run as one operation": common management/operator evidence.
2. "Appears to have one owner": common ownership evidence (rarer, needs a deed or officer source).
3. "A network of separate owners": separate entities, no shared control (for example HDFCs run from one office).
4. "Can't tell": mixed or thin evidence. Always allowed, never penalized.
Operator and owner are separate questions. Report both when they differ.

## Evidence tiers
Strong (each independent of the portfolio build):
- Same HPD HeadOfficer/IndividualOwner person across entities, with the same business address.
- Same-day deeds between sibling LLCs or to one grantee from related grantors (restructuring).
- Same managing agent and site manager across buildings, at one office address.
- Shared mortgage or consolidation documents across entities (ACRIS).
Medium:
- Shared business address that is not a known management or agent office.
- CONNECTED_BY_DEED / SPLINK / COMPANY edges whose provenance row checks out.
- Name matches that survive spelling-variant merging.
Weak:
- Address-only or name-only graph edges, especially on a shared agent or mail-drop address.
- Same neighborhood or same era of purchase.

## Negative flags (lower confidence or change the verdict)
- HDFC, nonprofit, supportive-housing or City/lender owner: pushes toward "network of separate owners".
- HDFC + LLC co-grantee: unclear structure, so pause for a human.
- Latest deed contradicts the landlord grouping.
- Management address that many unrelated owners use.
- Portfolio was split by Louvain (over 300 buildings) or links come only from Splink/company edges.
- Evidence older than the thresholds allow (for example 2007 deeds only).

## Rules
- One edge in the graph is never enough: it is a lead, not a finding.
- Count independent evidence sources, not edges. Five address edges to one agent office = one weak source.
- Every rubric input and score is an evidence-ledger item the report can cite.
- Confidence below the (TBD) threshold triggers a pause prompt.
