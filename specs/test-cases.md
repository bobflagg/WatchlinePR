# Test cases for the portfolio coherence report

Three cases to calibrate the rubric. "Draft reading" is Claude's working conclusion from
the 2026-12-20 investigation; Bob's own conclusion goes in the empty line for each.

## Case 1: Watchline 17790-1 (network of separate HDFCs)
- Size: 134 lots, ~4,219 units, 11 landlord nodes; all lots HPD-registered.
- Landlord nodes: Heng Ly (4 nodes; 3 here), Jumelia Abrahamson, Joseph Muriana, and
  others (e.g. Ibsam Martinez, Cheryl Harper, George Perez, Frances Hughes, Demetria
  McLaurin, Chaz Enerio).
- Graph links among the main nodes: CONNECTED_BY_ADDRESS (weight ~2-3); extra company and
  Splink links only between duplicate Heng Ly nodes.
- Shared business address: 2751 Grand Concourse, Bronx = Fordham Bedford Housing
  Corporation (FBHC), a nonprofit housing sponsor/manager. FBHC is registered Agent on the
  sampled registrations (Ibsam Martinez).
- Title (latest deed): 111 lots HDFC-only, 4 HDFC + LLC (Mt. Sharon), 4 LLC-only (Park Gates
  LLC x3, Tiebout Green LLC x1), 10 other (older nonprofit/individual grantees), 2 City/lender,
  3 no deed. ~40 distinct HDFCs; largest holds 10 lots.
- HPD: all registrations in the sample list a corporate owner (CORP, GEN.PART, HDFC, CO-OP).
  The named individuals appear as head officers, not individual owners. One separate
  Heng Ly individual-owner registration (single small building) sits outside the cluster;
  identity unconfirmed, kept out of the cluster.
- Weak points to verify: the 8 LLC/HDFC+LLC lots (~200 units); 3 lots with no deed;
  4580 Park Ave (1998 deed to individuals).
- Draft reading: a network of separately owned HDFC buildings run from one nonprofit's
  office; not one landlord. Not a good "problem landlord" lead as grouped.
- Bob's conclusion: ______

## Case 2: Watchline 12250-1 (private LLC network)
- Size: 42 lots, 17 landlord nodes (~11 distinct names). AD 86 lots: 8 (1841 and 1970-74
  University Ave, 2302 Valentine, 2298 Creston, 2128 Jerome, 2055 Harrison, 208 W Fordham Rd).
- Graph links: 58 edges among the nodes. The 5 strong edges (Splink x3, company x1, deed x1)
  all join duplicate nodes of the same name. ~49 cross-person edges are address-only
  (weight ~2.0-2.5).
- HPD (independent): each owner LLC lists 66 Mineola Ave, Roslyn Heights, NY; officers list
  the same address; Royal Blue Property Management (same address) is Agent on 13 buildings;
  Michael Khakshouri is HeadOfficer on 15. All 8 AD 86 buildings list a Bronx agent at
  174 East 206th St.
- Deeds: 13 Manhattan lots in 10 deeds recorded 2026-03-09/10 to numbered sibling LLCs
  (~$147M in graph amounts) under Khakshouri; Bronx LLCs share naming patterns; two lots
  (different landlords) have grantees "c/o Evan Roberts".
- ACRIS (tested on 2302 Valentine): Valentine Heights LLC and Universal Heights 18 LLC are
  co-borrowers on the same NYCB mortgage/consolidation documents (2007, 2011), both "c/o
  Evan Roberts"; Valentine Heights' address moved from 36 W 37th St (2011) to Roslyn (2018),
  bridging the Manhattan address cluster (Kong, Khomari) to the Mineola group.
- Weak points: 66 Mineola Ave looks like a management address, so officers there may be
  managers, not owners; beneficial owner not established; no outside corroboration found.
- Draft reading: Bronx AD 86 buildings appear to be run as one operation (shared owner
  address, shared agent, shared financing); common ownership not confirmed. Manhattan
  sub-group (Kong) is weaker.
- Bob's conclusion: ______

## Case 3: Watchline 67848-1 (clean single owner)
- Michael Goldstein; 5 Bronx lots, 114 units; 2 lots in AD 86 (1756 Topping Ave, 1895 Grand Concourse), 2 in AD 77, 1 in AD 80.
- All five lots deeded to 34 Lyncrest LLC in July 2022 ($0, from five single-building LLCs: internal restructuring).
- HPD, all five buildings: corporate owner 34 Lyncrest LLC; head officer Michael Goldstein; agent and site manager Marc Katz; all at 3900 12th Ave, Brooklyn.
- One WoW portfolio (1232-1). No HDFC or nonprofit signals.
- Draft reading: one owner entity and one management office; strongly coherent. Only 2 of 5 lots are in AD 86, so this also tests the "portion in the district" wording.
- Bob's conclusion: ______

## Case 4: Watchline 73276-1 (one person, separate LLCs)
- Nicolas Benhammou (graph also has a spelling-variant node, "Benhammov"); 3 Bronx lots, 99 units; 2 in AD 86.
- Latest deeds (2017-2018) go to three different single-building LLCs: 1699 Topping Avenue LLC, 222-226 Echo Place LLC, 3187 Grand Concourse Avenue LLC.
- HPD: Benhammou is head officer of the Topping LLC and the named individual owner at the other two; all list 262 W 38th St, Manhattan.
- One WoW portfolio (72538-1).
- Draft reading: same person and same business address across three LLCs; coherent, with a name-variant duplicate the pipeline must merge.
- Bob's conclusion: ______

## Case 5: Watchline 9201-1 (one officer, many LLCs, shared agent address)
- Arben Mitaj; 5 Bronx lots, 352 units; 2 in AD 86.
- Latest owners: 2072 Anthony LLC, 2180 Walton LLC (owns two lots), 3001 A LLC, Euro-Tech Developers LLC.
- HPD: Mitaj is head officer on every building; agents Eli Fisher or Mayer Kaufman; all at 1245 51st St, Brooklyn. One WoW portfolio (805-1).
- Two lots were bought 2023-08-16 for $7M as a pair; 3001 Grand Concourse was a $0 transfer in 2025 from 3001 LLC.
- Note: several HPD owner names differ from the deed owners (for example 2180 W LLC vs 2180 Walton LLC), so the pipeline has to match names loosely.
- Draft reading: one operator across separate LLCs; coherent, but whether Mitaj owns or only runs the buildings is unconfirmed.
- Bob's conclusion: ______

## Case 6 (optional): Watchline 55513-1 (Kenny Nasab)
- 3 lots, 161 units; 2 in AD 86 (1840 and 1850 Phelan Pl). Two LLCs bought in 2007 ($2.9M, $3.1M and $7.0M); one WoW portfolio (55036-1).
- HPD: Nasab is head officer on all three; the owner LLCs list 75 Cuttermill Rd, Great Neck; Nasab lists 2707 Sedgwick Ave, Bronx (one of the lots).
- Draft reading: coherent, with an owner who also appears to be on site at one of the buildings. Evidence is old, from 2007.
- Bob's conclusion: ______

## What the rubric must separate
- Case 1 vs Case 2: both look "connected" by address; only Case 2 has shared financing,
  sibling-LLC deeds and a private agent.
- Negative flags that should lower coherence: nonprofit management office, many unrelated
  titleholders, latest deed contradicting the landlord group, address-only links.
- Evidence that should raise it: shared mortgage/deed documents, same-day sibling-LLC
  acquisitions, shared agent plus shared owner address, shared c/o parties.

## Suggested evidence fields per case (draft)
graph_edges, hpd_roles, deed_summary, acris_links, owner_type_flags, human_conclusion.
