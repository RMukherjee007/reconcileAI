"""Typed, case-scoped, time-aware relationships. Weak identifiers never unify actors."""

from collections import defaultdict, deque
from dataclasses import asdict, dataclass
from datetime import datetime
from time import monotonic

from .documents import authorized
from .domain import require_aware
from .runtime import digest

WEAK = {"address", "device", "instrument", "phone", "name"}
# Transition tables are keyed by the last traversed relation. None is the root.
ROUTES = {
    "payment": (2, {None: {"disputes", "paid_by", "payment"}, "disputes": {"paid_by", "payment"}}),
    "refund": (
        3,
        {
            None: {"payment", "refund", "chargeback"},
            "payment": {"refund", "chargeback"},
            "refund": {"reversal"},
        },
    ),
    "invoice": (3, {None: {"invoice", "reuse"}, "invoice": {"reuse"}}),
    "shipment": (
        4,
        {
            None: {"line", "shipped"},
            "line": {"shipped"},
            "shipped": {"delivery"},
            "delivery": {"source"},
        },
    ),
    "replacement": (
        5,
        {
            None: {"replaces"},
            "replaces": {"replaces", "line", "shipped"},
            "line": {"shipped"},
            "shipped": {"delivery"},
        },
    ),
    "cross_case": (
        5,
        {
            None: {"disputes", "invoice"},
            "disputes": {"paid_by", "invoice"},
            "paid_by": {"invoice"},
            "invoice": {"reuse"},
        },
    ),
}


def node(kind, *components):
    if not all(components):
        raise ValueError("unscoped identifier")
    return kind + ":" + digest(components)


def invoice(issuer, series, number):
    return node("invoice", issuer, series, number)


def tracking(carrier, code, interval):
    return node("shipment", carrier, code, interval)


def purchaser(customer, order):
    return node("customer", customer) if customer else node("guest", order)


@dataclass(frozen=True)
class Identity:
    account: str
    attributes: dict
    valid_from: datetime
    valid_until: datetime | None = None
    compromised: bool = False
    recorded: datetime | None = None


def resolve(attributes, profiles, at):
    """Return candidates in the caller's authorized profile set, never a transitive merge."""
    require_aware(at)
    matches = []
    for p in profiles:
        if not (
            p.valid_from <= at
            and (not p.recorded or p.recorded <= at)
            and (p.valid_until is None or at < p.valid_until)
        ):
            continue
        common = sorted(
            k
            for k in WEAK | {"verified_id"}
            if attributes.get(k) and p.attributes.get(k) == attributes[k]
        )
        if common:
            matches.append(
                {
                    "account": p.account,
                    "basis": common,
                    "verified": "verified_id" in common and not p.compromised,
                    "compromised": p.compromised,
                }
            )
    strong = [m for m in matches if m["verified"]]
    confirmed = strong[0]["account"] if len(strong) == 1 else None
    return {
        "candidates": matches,
        "actor": confirmed,
        "request": None if confirmed else "disambiguate" if matches else "match_required",
    }


@dataclass(frozen=True)
class Edge:
    case: str
    ref: str
    version: int
    sequence: int
    recorded: datetime
    start: str
    relation: str
    end: str
    source: str
    valid_from: datetime
    valid_until: datetime | None = None
    verified: bool = True
    withdrawn: bool = False
    quantity: int = 1

    def __post_init__(self):
        require_aware(self.recorded)
        require_aware(self.valid_from)
        if self.valid_until:
            require_aware(self.valid_until)
            if self.valid_until <= self.valid_from:
                raise ValueError("invalid validity window")
        if min(self.quantity, self.version, self.sequence) < 1 or not all(
            (self.source, self.case, self.ref, self.relation, self.start, self.end)
        ):
            raise ValueError("invalid provenance")
        if self.relation in WEAK and self.verified:
            raise ValueError("weak identifier cannot verify identity")

    def payload(self):
        return {
            k: (v.isoformat() if isinstance(v, datetime) else v) for k, v in asdict(self).items()
        }

    @classmethod
    def decode(cls, row):
        fields = dict(row)
        for k in ("recorded", "valid_from", "valid_until"):
            if fields.get(k):
                fields[k] = datetime.fromisoformat(fields[k])
        return cls(**fields)


@dataclass(frozen=True)
class Use:
    case: str
    key: str
    ref: str
    recorded: datetime
    sequence: int
    verified: bool = True
    withdrawn: bool = False


def overlap(uses, key, grant, cutoff, mark):
    """Privileged aggregate. Only a local citation and a boolean may leave this function."""
    authorized(grant, grant.case_id)
    if not grant.allow_overlap:
        return None
    current = {}
    for u in sorted(uses, key=lambda u: (u.recorded, u.sequence)):
        if u.recorded <= cutoff and u.sequence <= mark:
            current[u.case, u.ref] = u
    allowed = [u for u in current.values() if u.key == key and u.verified and not u.withdrawn]
    local = next((u for u in allowed if u.case == grant.case_id), None)
    if local and any(u.case != grant.case_id for u in allowed):
        return {"overlap": True, "source": local.ref}
    return None


class Graph:
    def __init__(self, nodes, edges, grant, cutoff, mark):
        authorized(grant, grant.case_id)
        require_aware(cutoff)
        self.grant = grant
        self.repairs = []
        self.edges = {}
        self.adj = defaultdict(list)
        latest = {}
        seen = {}
        for edge in edges:
            if edge.case != grant.case_id or edge.recorded > cutoff or edge.sequence > mark:
                continue
            if seen.setdefault((edge.ref, edge.version), edge) != edge:
                raise ValueError("conflicting edge version")
            if edge.ref not in latest or edge.version > latest[edge.ref].version:
                latest[edge.ref] = edge
        # Only endpoints of eligible relationships enter the searchable graph.
        self.nodes = set()
        for ref, edge in sorted(latest.items()):
            if (
                edge.withdrawn
                or edge.valid_from > cutoff
                or (edge.valid_until and cutoff >= edge.valid_until)
            ):
                continue
            if edge.relation == "reuse" and not grant.allow_overlap:
                continue
            if edge.start not in nodes or edge.end not in nodes:
                self.repairs.append({"ref": ref, "reason": "missing_endpoint"})
                continue
            self.nodes.update((edge.start, edge.end))
            self.edges[ref] = edge
            if edge.verified:
                self.adj[edge.start].append(edge)
        self.version = digest(
            [asdict(grant), cutoff.isoformat(), mark, [e.payload() for e in self.edges.values()]]
        )
        self.cutoff, self.mark = cutoff, mark

    def walk(self, start, template, *, depth=None, neighbors=50, budget=250, seconds=1.0):
        limit, transitions = ROUTES[template]
        if template == "cross_case" and not self.grant.allow_overlap:
            raise PermissionError("aggregate access required")
        limit = min(limit, depth if depth is not None else limit)
        if limit < 1 or neighbors < 1 or budget < 1 or seconds < 0:
            raise ValueError("invalid traversal budget")
        neighbors = min(neighbors, 50)
        budget = min(budget, 250)
        began = monotonic()
        queue = deque([(start, (start,), None)]) if start in self.nodes else deque()
        visited = {start} if queue else set()
        found = []
        cycle = truncated = False
        while queue:
            current, path, previous = queue.popleft()
            relations = transitions.get(previous, ())
            if not relations:
                continue
            allowed = 0
            for edge in self.adj.get(current, ()):
                if monotonic() - began >= min(seconds, 1.0):
                    queue.clear()
                    truncated = True
                    break
                if edge.relation not in relations:
                    continue
                allowed += 1
                if allowed > neighbors or len(path) > limit:
                    truncated = True
                    break
                if edge.end in path:
                    cycle = True
                    continue
                if edge.end not in visited:
                    if len(visited) >= budget:
                        truncated = True
                        continue
                    visited.add(edge.end)
                    queue.append((edge.end, (*path, edge.end), edge.relation))
                found.append(edge)
        return {
            "nodes": sorted(visited),
            "refs": [e.ref for e in found],
            "sources": sorted({e.source for e in found}),
            "cycle": cycle,
            "truncated": truncated,
            "depth": limit,
            "elapsed_ms": (monotonic() - began) * 1000,
        }

    def invalidated(self, new, dependencies):
        if self.grant.case_id != new.grant.case_id:
            raise PermissionError("case mismatch")
        return sorted(ref for ref in dependencies if self.edges.get(ref) != new.edges.get(ref))
