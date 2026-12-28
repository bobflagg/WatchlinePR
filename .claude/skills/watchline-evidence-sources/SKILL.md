---
name: watchline-evidence-sources
description: Where evidence for a Watchline portfolio coherence report comes from (justfix Neo4j KG, nycdb Postgres), how the portfolios and edges are built, and the data gotchas. Use before writing any Cypher or SQL, or when judging a link.
---

# Evidence sources for portfolio coherence

## How the portfolios are built (source: who-owns-what/portfoliograph/README.md)
1. One HPD contact per building -> `wow_landlords`; names and addresses standardized.
2. One Landlord node per distinct name+address (`landlords_with_connections`; `is_masked` marks shared office addresses).
3. Edges between nodes, then connected components; components over 300 buildings are split with Louvain (resolution 0.1). Split siblings are linked.
4. Two portfolio sets: **WoW** (name + address links only) and **Watchline** (name, unmasked address, Splink, company, deed, curated). Portfolio IDs are `<orig_id>-<k>`; the same ID can exist in both sets and mean different groups. Always say which set.

## Edge types (Landlord-Landlord, props: weight, inWow, inWatchline)
| Type | Weight | What it really says |
|---|---|---|
| CONNECTED_BY_NAME | ~1.5 | same name; weak, common names collide |
| CONNECTED_BY_ADDRESS | ~1.0 | same business address; weak. Masked addresses (management offices, agents, mail drops from `data/masked_addresses.csv`) are skipped in Watchline only |
| CONNECTED_BY_SPLINK | 10 | probabilistic match of owners (nlr model); says who OPERATES, not who owns; results vary by run |
| CONNECTED_BY_COMPANY | 10 | owners merged only via a shared corporate co-owner; can be a third-party manager |
| CONNECTED_BY_DEED | 10 | buildings conveyed together on one ACRIS deed (2-25 lots), still held, or restructured since 2005 with <= $100 conveyances. Shows bought together, not still one owner. $0 sales can slip in |
| CONNECTED_BY_CURATION | 100 | hand-verified by a person, with evidence; says operator, not owner |
One edge per pair is used for the graph: curated, else deed, else name, else address, else Splink (company ranks after deed, before name). The KG keeps every type.

## Justfix Neo4j KG (direct connection; credentials in `.env`)
Nodes: Landlord(nodeId,name,businessAddress,isMasked), Lot(bbl,address,unitsRes,buildingClass,assessedTotal,hpdRegistered,yearBuilt), Building(bin), Registration, Contact, Deed(documentId,docType,recordedDate,amount), Grantee/Grantor(name,nameKey,partyKey,mailingAddress,zip), DosEntity (no relationships yet: unusable), Portfolio (renamed from Watchline_Portfolio on 2026-12-27; WoW portfolios and edges were dropped) (portfolioId, origId, landlordNames, relatedPortfoliosBbls).
Rels: COVERS (Landlord->Lot), IN_PORTFOLIO (Landlord and Lot -> Portfolio; renamed from IN_WATCHLINE_PORTFOLIO on 2026-12-27), HAS_DEED, HAS_GRANTEE, HAS_GRANTOR, HAS_BUILDING, HAS_REGISTRATION, HAS_CONTACT, CONNECTED_BY_*.
Gotchas:
- `apoc.meta.schema` fails on this database; get the schema with `CALL db.schema.visualization()`.
- `Deed.recordedDate` may be a date type: compare with `toString()`.
- Lots have NO assembly district. Get AD from Postgres `pluto_latest_districts_25a.assem_dist` (text; bbl is text) and pass BBLs into Cypher.
- Portfolio IDs belong to one build of the portfolio tables. After a rebuild (new masked-address list, new Splink run) the same ID can name a different group: `17790-1` was a 134-lot FBHC-network portfolio in planning and is a 1-lot portfolio now. Record the build date with every test case, and use `scripts/capture_fixtures.py --check` to detect drift.
- Look up the AD of EVERY lot of the portfolio in PLUTO. Never pre-filter by unit count: new buildings can lack `unitsres` in PLUTO and drop out (this undercounted Case 5 at 2; the true count is 3).
- Latest deed = order by `toString(recordedDate)` DESC; take head.

## Postgres (`JUSTFIX_DATABASE_URL`, nycdb)
- Has hpd_registrations, hpd_contacts, hpd_violations, dof_exemptions, pluto_latest, pluto_latest_districts_25a, ACRIS tables.
- Does NOT have wow_*/watchline_* tables or the provenance tables (`watchline_deed_nodes`, `watchline_company_nodes`, `watchline_curated_nodes`). Those are in the Watchline database (`WATCHLINE_DATABASE_URL`, not connected here).
- HPD bbl = `boroid::text || lpad(block::text,5,'0') || lpad(lot::text,4,'0')`. Contact types: CorporateOwner, HeadOfficer, Officer, Agent, IndividualOwner, SiteManager.
- `hpd_contacts.contactdescription='HDFC'` is unreliable. Better HDFC signals: DOF exemption `exname`, owner/grantee name patterns (HDFC, HOUSING DEVELOPMENT FUND), latest deed grantee.
- ACRIS: filter legals by borough/block/lot first, then parties by `documentid IN (...)`; wide joins time out. Open data has parties and mortgages but no signatory names.

## Reading a link
- Name or address edges alone are weak. Shared management/agent addresses are common (see 66 Mineola Ave, 2751 Grand Concourse).
- Splink, company, deed edges show operation or joint purchase, not common ownership. Do not write "owned by" without a deed/officer source.
- HDFC-only portfolios are usually networks of separate nonprofits run from one office, not one landlord. HDFC + LLC co-grantee lots may be private-partner deals; do not exclude them automatically.
- Spelling variants create duplicate Landlord nodes (Benhammou/Benhammov): merge by name before counting.
