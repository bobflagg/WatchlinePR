"""Read-only queries. Each has an id that goes in the ledger and the run's query log.

Cypher takes $portfolio_id. SQL uses psycopg-style %(name)s parameters.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Query:
    id: str
    text: str


PORTFOLIO_LANDLORDS = Query(
    "Q-portfolio-landlords",
    """
MATCH (p:Portfolio {portfolioId: $portfolio_id})<-[:IN_PORTFOLIO]-(l:Landlord)
OPTIONAL MATCH (l)-[:COVERS]->(lot:Lot)-[:IN_PORTFOLIO]->(p)
RETURN l.nodeId AS nodeId, l.name AS name, l.businessAddress AS businessAddress, l.isMasked AS isMasked,
       collect(DISTINCT lot.bbl) AS bbls
ORDER BY nodeId
""",
)

PORTFOLIO_EDGES = Query(
    "Q-portfolio-edges",
    """
MATCH (p:Portfolio {portfolioId: $portfolio_id})<-[:IN_PORTFOLIO]-(a:Landlord)
MATCH (a)-[r]-(b:Landlord)-[:IN_PORTFOLIO]->(p)
WHERE type(r) STARTS WITH 'CONNECTED_BY' AND a.nodeId < b.nodeId
RETURN a.nodeId AS source, b.nodeId AS target, type(r) AS edgeType, r.weight AS weight,
       r.inWow AS inWow, r.inWatchline AS inWatchline
ORDER BY source, target, edgeType
""",
)

PORTFOLIO_LOTS = Query(
    "Q-portfolio-lots",
    """
MATCH (p:Portfolio {portfolioId: $portfolio_id})<-[:IN_PORTFOLIO]-(lot:Lot)
RETURN lot.bbl AS bbl, lot.address AS address, lot.unitsRes AS unitsRes,
       lot.buildingClass AS buildingClass, lot.yearBuilt AS yearBuilt
ORDER BY bbl
""",
)

# Ask PLUTO about EVERY lot of the portfolio. Never pre-filter by unit count: new buildings can have
# no unitsres in PLUTO and would be dropped (this undercounted Case 5 in planning).
LOT_ASSEMBLY_DISTRICT = Query(
    "Q-lot-assembly-district",
    "SELECT bbl, assem_dist FROM pluto_latest_districts_25a WHERE bbl = ANY(%(bbls)s)",
)
PLUTO_VERSION = "PLUTO 25a"

# Every deed of every lot of the portfolio, with its parties. The deeds collector picks the latest per lot.
PORTFOLIO_DEEDS = Query(
    "Q-portfolio-deeds",
    """
MATCH (p:Portfolio {portfolioId: $portfolio_id})<-[:IN_PORTFOLIO]-(lot:Lot)-[:HAS_DEED]->(d:Deed)
OPTIONAL MATCH (d)-[:HAS_GRANTEE]->(g:Grantee)
OPTIONAL MATCH (d)-[:HAS_GRANTOR]->(gr:Grantor)
RETURN lot.bbl AS bbl, d.documentId AS documentId, d.docType AS docType, toString(d.recordedDate) AS recordedDate,
       d.amount AS amount, collect(DISTINCT g.name) AS grantees, collect(DISTINCT gr.name) AS grantors
ORDER BY bbl, recordedDate DESC, documentId
""",
)

# New York Department of State filings by name key (read-only). A name-only match: a lead, never a link.
DOS_BY_NAMEKEY = Query(
    "Q-dos-by-name",
    """
UNWIND $keys AS k
MATCH (d:DosEntity {nameKey: k})
RETURN d.nameKey AS nameKey, d.dosId AS dosId, d.entityType AS entityType, d.jurisdiction AS jurisdiction,
       toString(d.filingDate) AS filingDate, d.processName AS processName, d.processAddress AS processAddress,
       d.processAddressEntities AS processAddressEntities
ORDER BY nameKey, dosId
""",
)

# HPD registration contacts for every lot. Owner-side roles and manager-side roles are split by the collector.
LOT_HPD_CONTACTS = Query(
    "Q-lot-hpd-contacts",
    """
SELECT r.bbl, r.registrationid, r.lastregistrationdate, r.registrationenddate, c.type, c.contactdescription, c.corporationname,
       c.firstname, c.lastname, c.businesshousenumber, c.businessstreetname, c.businessapartment,
       c.businesscity, c.businessstate, c.businesszip
FROM hpd_registrations r JOIN hpd_contacts c USING (registrationid)
WHERE r.bbl = ANY(%(bbls)s)
  AND c.type IN ('CorporateOwner', 'HeadOfficer', 'Officer', 'IndividualOwner', 'JointOwner', 'Agent', 'SiteManager')
ORDER BY r.bbl, r.registrationid, c.type, c.corporationname, c.lastname, c.firstname
""",
)

# HPD housing-maintenance litigation (a government record) for the given lots: who HPD named as respondent. The respondent
# column is free text, comma separated, with typos; the collector splits and normalizes it.
HPD_LITIGATION = Query(
    "Q-hpd-litigation",
    """
SELECT litigationid, bbl, casetype, caseopendate, casestatus, findingofharassment, respondent
FROM hpd_litigations
WHERE bbl = ANY(%(bbls)s) AND respondent IS NOT NULL AND btrim(respondent) <> ''
ORDER BY bbl, caseopendate, litigationid
""",
)

# How many lots each person is registered for as head officer or individual owner, citywide (the reach test in
# specs/rubric-thresholds.md). Names match the collectors' contact_name form (upper case, single spaces); a name with
# punctuation may not match, and a common name can count other people with it, which can only demote a link to level 2.
HPD_PERSON_FOOTPRINT = Query(
    "Q-hpd-person-footprint",
    """
SELECT upper(btrim(regexp_replace(coalesce(c.firstname, '') || ' ' || coalesce(c.lastname, ''), '\\s+', ' ', 'g'))) AS name,
       count(DISTINCT r.bbl) AS lots
FROM hpd_contacts c JOIN hpd_registrations r USING (registrationid)
WHERE c.type IN ('HeadOfficer', 'IndividualOwner')
  AND upper(btrim(regexp_replace(coalesce(c.firstname, '') || ' ' || coalesce(c.lastname, ''), '\\s+', ' ', 'g'))) = ANY(%(names)s)
GROUP BY 1
""",
)

# How many lots each managing agent or site manager is registered for, citywide, by exact normalized name (company if
# present, else first and last name; punctuation removed as names.normalize_name does). Spelling variants are separate
# rows; the reviewer adds up the variants it has merged.
HPD_MANAGER_FOOTPRINT = Query(
    "Q-hpd-manager-footprint",
    """
SELECT btrim(regexp_replace(regexp_replace(upper(coalesce(nullif(btrim(c.corporationname), ''),
         btrim(coalesce(c.firstname, '') || ' ' || coalesce(c.lastname, '')))), '[^A-Z0-9_&/ \\s-]', ' ', 'g'), '\\s+', ' ', 'g')) AS name,
       count(DISTINCT r.bbl) AS lots
FROM hpd_contacts c JOIN hpd_registrations r USING (registrationid)
WHERE c.type IN ('Agent', 'SiteManager')
  AND btrim(regexp_replace(regexp_replace(upper(coalesce(nullif(btrim(c.corporationname), ''),
         btrim(coalesce(c.firstname, '') || ' ' || coalesce(c.lastname, '')))), '[^A-Z0-9_&/ \\s-]', ' ', 'g'), '\\s+', ' ', 'g')) = ANY(%(names)s)
GROUP BY 1
""",
)

# How many Landlord nodes, names and Watchline portfolios use each street address (a prefix from names.street_prefix),
# and how many of those nodes the pipeline marks as masked (shared offices, agents, mail drops). Counts are
# graph-wide, not limited to the run's portfolio.
ADDRESS_USAGE = Query(
    "Q-address-usage",
    """
UNWIND $prefixes AS pre
MATCH (l:Landlord)
WHERE l.businessAddress STARTS WITH pre + ',' OR l.businessAddress STARTS WITH pre + ' '
OPTIONAL MATCH (l)-[:IN_PORTFOLIO]->(p:Portfolio)
RETURN pre, count(DISTINCT l) AS nodes, count(DISTINCT l.name) AS names, count(DISTINCT p) AS portfolios,
       sum(CASE WHEN l.isMasked THEN 1 ELSE 0 END) AS maskedRows
ORDER BY pre
""",
)

# ACRIS documents that cover two or more of the portfolio's lots (a shared loan or agreement), in the document types
# that show financing. Filter legals by bbl first: wide ACRIS joins time out.
ACRIS_FINANCING_DOCTYPES = ("MTGE", "AGMT", "AL&R", "AALR", "ASST", "SAT", "SPRD", "CEMA")
ACRIS_SHARED_DOCS = Query(
    "Q-acris-shared-docs",
    """
WITH l AS (SELECT documentid, bbl FROM real_property_legals WHERE bbl = ANY(%(bbls)s)),
     multi AS (SELECT documentid, array_agg(DISTINCT bbl ORDER BY bbl) AS bbls
               FROM l GROUP BY documentid HAVING count(DISTINCT bbl) >= 2)
SELECT m.documentid, m.doctype, m.docdate, m.docamount, multi.bbls
FROM multi JOIN real_property_master m USING (documentid)
WHERE m.doctype = ANY(%(doctypes)s)
ORDER BY m.docdate NULLS LAST, m.documentid
""",
)

# Party 1 and party 2 of those documents. In a mortgage, agreement or assignment of leases and rents, party 1 is the
# borrower; in an assignment or satisfaction it is the lender, so the collector reads borrowers from the first set only.
ACRIS_PARTIES = Query(
    "Q-acris-parties",
    """
SELECT documentid, partytype, name
FROM real_property_parties
WHERE documentid = ANY(%(documentids)s) AND partytype IN (1, 2)
ORDER BY documentid, partytype, name
""",
)

# Watchline database (WATCHLINE_DATABASE_URL). Provenance of graph edges: which deed document or curated entry put two
# landlord nodes together. There is no provenance table for company or Splink edges (watchline_company_nodes is empty or
# absent), so those edges stay unexplained. Only documents and entries shared by two or more of the portfolio's nodes
# are returned.
PROVENANCE_DEEDS = Query(
    "Q-provenance-deeds",
    """
SELECT documentid, nodeid, built_at FROM watchline_deed_nodes
WHERE documentid IN (
    SELECT documentid FROM watchline_deed_nodes WHERE nodeid = ANY(%(nodeids)s)
    GROUP BY documentid HAVING count(DISTINCT nodeid) >= 2)
  AND nodeid = ANY(%(nodeids)s)
""",
)

PROVENANCE_CURATED = Query(
    "Q-provenance-curated",
    """
SELECT entry_id, label, nodeid, built_at FROM watchline_curated_nodes
WHERE entry_id IN (
    SELECT entry_id FROM watchline_curated_nodes WHERE nodeid = ANY(%(nodeids)s)
    GROUP BY entry_id HAVING count(DISTINCT nodeid) >= 2)
  AND nodeid = ANY(%(nodeids)s)
""",
)

# Corporations that nlr's shared-company pass used to merge landlord owners: which of the portfolio's nodes sit in an owner
# merged through each corporation. Only corporations shared by two or more of the portfolio's nodes are returned.
PROVENANCE_COMPANY = Query(
    "Q-provenance-company",
    """
SELECT corporation, nodeid, owner_id, roles, built_at FROM watchline_company_nodes
WHERE corporation IN (
    SELECT corporation FROM watchline_company_nodes WHERE nodeid = ANY(%(nodeids)s)
    GROUP BY corporation HAVING count(DISTINCT nodeid) >= 2)
  AND nodeid = ANY(%(nodeids)s)
""",
)

# The HPD owner records that Splink treated as one person (nlr base owners), for owners that hold two or more of the portfolio's
# nodes. The business address fields are read only to compare records; they are never shown in a report.
PROVENANCE_SPLINK = Query(
    "Q-provenance-splink",
    """
SELECT owner_id, nodeid, record_id, name, biz_house, biz_street, biz_zip, bbls, sources, unmatched_records, built_at
FROM watchline_splink_nodes
WHERE owner_id IN (
    SELECT owner_id FROM watchline_splink_nodes WHERE nodeid = ANY(%(nodeids)s)
    GROUP BY owner_id HAVING count(DISTINCT nodeid) >= 2)
  AND nodeid = ANY(%(nodeids)s)
""",
)

# The date a deed was signed (ACRIS document date). The graph only holds the recording date.
ACRIS_DOC_DATES = Query(
    "Q-acris-doc-dates",
    "SELECT documentid, docdate FROM real_property_master WHERE documentid = ANY(%(documentids)s) ORDER BY documentid",
)
