"""Evidence ledger: a list of sourced facts. See specs/ledger-and-state.md.

Every report sentence and every rubric input must trace to a ledger item. An item
has no interpretation beyond one plain claim, and always names its source.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, replace

KINDS = {
    "graph_edge", "hpd_role", "deed", "acris_link", "owner_type", "agent_office",
    "address_hub", "ad_scope", "merge", "human_answer", "context", "share", "check", "lead", "dos", "litigation", "rejected",
}
ROLES = {"ownership", "operation", "owner_type", "scope", "context"}
# "none" is for scope and context items, which are not evidence of a link.
TIERS = {"strong", "medium", "weak", "negative", "none"}
MADE_BY = {"collector", "llm", "human"}
# Level scale (specs/rubric-thresholds.md): 1 one recorded owner, 2 one operator, 3 linked by deals, 4 record matching.
LEVELS = {1, 2, 3, 4}
# The kind of party a link points to.
CAPACITIES = {"owner", "operator", "receiver", "financing", "record_match"}
# current: the supporting HPD registrations have not expired. historical: anything else.
STATUSES = {"current", "historical"}
# What a check found. Only items of kind "check" carry one.
OUTCOMES = {"found", "none_found", "not_in_data", "failed", "not_checked"}


class LedgerError(ValueError):
    """An item broke a ledger rule (no source, bad value, LLM item without support)."""


@dataclass(frozen=True)
class LedgerItem:
    id: str
    kind: str
    claim: str
    lots: tuple[str, ...]
    in_ad: tuple[str, ...]
    entities: tuple[str, ...]
    role: str
    tier: str
    source: str
    source_date: str | None
    query_id: str
    made_by: str
    supports: tuple[str, ...]
    level: int | None = None          # level of the link this item supports (1 to 4), if it is a link
    capacity: str | None = None       # kind of party the link points to
    as_of: str | None = None          # latest record date that supports the claim
    status: str | None = None         # current or historical, when the source says
    outcome: str | None = None        # for kind "check" only


class Ledger:
    def __init__(self) -> None:
        self._items: list[LedgerItem] = []

    def add(
        self,
        *,
        kind: str,
        claim: str,
        role: str,
        tier: str,
        source: str,
        query_id: str,
        lots: tuple[str, ...] | list[str] = (),
        in_ad: tuple[str, ...] | list[str] = (),
        entities: tuple[str, ...] | list[str] = (),
        source_date: str | None = None,
        made_by: str = "collector",
        supports: tuple[str, ...] | list[str] = (),
        level: int | None = None,
        capacity: str | None = None,
        as_of: str | None = None,
        status: str | None = None,
        outcome: str | None = None,
    ) -> LedgerItem:
        for name, value, allowed in (
            ("kind", kind, KINDS), ("role", role, ROLES), ("tier", tier, TIERS), ("made_by", made_by, MADE_BY),
        ):
            if value not in allowed:
                raise LedgerError(f"bad {name}: {value!r}")
        for name, value, allowed in (
            ("level", level, LEVELS), ("capacity", capacity, CAPACITIES), ("status", status, STATUSES),
            ("outcome", outcome, OUTCOMES),
        ):
            if value is not None and value not in allowed:
                raise LedgerError(f"bad {name}: {value!r}")
        if (kind == "check") != (outcome is not None):
            raise LedgerError("a check needs an outcome, and only a check has one")
        if not claim.strip():
            raise LedgerError("an item needs a claim")
        if not source.strip():
            raise LedgerError("an item needs a source")
        if not set(in_ad) <= set(lots):
            raise LedgerError("in_ad must be a subset of lots")
        known = {i.id for i in self._items}
        # A researched claim rests on a fetched page (its source), not on other ledger items.
        if made_by == "llm" and not supports and kind not in ("lead", "rejected"):
            raise LedgerError("an LLM item must name the items it rests on")
        missing = [s for s in supports if s not in known]
        if missing:
            raise LedgerError(f"supports unknown items: {missing}")
        item = LedgerItem(
            id=f"E{len(self._items) + 1:03d}", kind=kind, claim=claim.strip(), lots=tuple(lots), in_ad=tuple(in_ad),
            entities=tuple(entities), role=role, tier=tier, source=source, source_date=source_date, query_id=query_id,
            made_by=made_by, supports=tuple(supports), level=level, capacity=capacity, as_of=as_of, status=status,
            outcome=outcome,
        )
        self._items.append(item)
        return item

    def annotate(self, item_id: str, *, level: int, capacity: str) -> LedgerItem:
        """Record the level of the link an item supports (the best, when several links use it) and the kind of party."""
        if level not in LEVELS or capacity not in CAPACITIES:
            raise LedgerError(f"bad level or capacity: {level!r}, {capacity!r}")
        old = self.get(item_id)
        new = replace(old, level=min(level, old.level) if old.level else level, capacity=capacity if not old.level or level <= old.level else old.capacity)
        self._items[self._items.index(old)] = new
        return new

    def reword(self, item_id: str, claim: str, entities: tuple[str, ...]) -> LedgerItem:
        """Replace an item's claim text and entities (a second party named by the same passage joins the first one's item)."""
        old = self.get(item_id)
        new = replace(old, claim=claim, entities=entities)
        self._items[self._items.index(old)] = new
        return new

    @property
    def items(self) -> list[LedgerItem]:
        return list(self._items)

    def get(self, item_id: str) -> LedgerItem:
        for item in self._items:
            if item.id == item_id:
                return item
        raise KeyError(item_id)

    def to_json(self) -> str:
        return json.dumps([asdict(i) for i in self._items], indent=2)
