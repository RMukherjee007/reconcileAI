"""Actor-bound, read-only investigation tools. Raw documents stay behind this boundary."""

from copy import deepcopy
from dataclasses import asdict, dataclass, replace
from typing import Callable

from .comparison_inputs import compare_packet
from .documents import authorized
from .entities import Graph, node
from .evidence import Evidence
from .policy import LIBRARY, Item, decide, resolve
from .runtime import digest

TOOLS = ("evidence", "transactions", "graph", "policy", "detector")


class Denied(Exception):
    pass


@dataclass(frozen=True)
class Snapshot:
    actor: str
    revision: str
    packet: Evidence
    graph: Graph
    items: tuple[Item, ...]
    required: tuple = ()
    supplement: tuple = ()
    bindings: tuple = ()
    metadata: tuple = ()
    ranked: tuple = ()
    retrieval: str = "canonical"
    gaps: tuple[str, ...] = ()

    def check(self):
        p = self.packet
        authorized(p.grant, p.grant.case_id)
        if (
            not self.actor
            or not self.revision
            or (self.graph.grant, self.graph.cutoff, self.graph.mark) != (p.grant, p.cutoff, p.mark)
        ):
            raise PermissionError
        for s in (
            *self.required,
            *[r.scope for r in self.supplement],
            *[s for _, s in self.bindings],
        ):
            authorized(p.grant, s.case)

    @property
    def version(self):
        self.check()
        p = self.packet
        return digest(
            [
                self.actor,
                self.revision,
                asdict(p.grant),
                p.version,
                self.graph.version,
                sorted(
                    (r, a.checksum, a.sequence, a.recorded.isoformat(), a.version)
                    for r, a in p.active.items()
                ),
                p.ledger,
                self.ranked,
                self.gaps,
                self.retrieval,
                repr((self.items, self.required, self.supplement, self.bindings, self.metadata)),
                [c.payload() for c in LIBRARY if c.recorded <= p.cutoff],
            ]
        )

    def read(self, name, *, enrich=True):
        self.check()
        p = self.packet
        if name == "transactions":
            ledger = p.ledger
            if not ledger:
                return {"facts": [], "state": "missing"}
            facts = []
            for leg in ledger["legs"]:
                citations = sorted(digest(list(key)) for key in leg["citations"])
                for kind in (
                    "captured",
                    "refunded",
                    "unrefunded",
                    "pending",
                    "open_chargeback",
                    "final_credit",
                    "lost_exposure",
                    "capture_reversed",
                    "refund_reversed",
                    "fees",
                    "requested",
                ):
                    if (
                        kind
                        in (
                            "final_credit",
                            "lost_exposure",
                            "capture_reversed",
                            "refund_reversed",
                            "fees",
                            "requested",
                        )
                        and not leg[kind]
                    ):
                        continue
                    if leg[kind] is None:
                        continue
                    facts.append(
                        {
                            "kind": kind,
                            "minor": leg[kind],
                            "currency": leg["currency"],
                            "leg": digest(leg["leg"]),
                            "citations": citations,
                        }
                    )
            return {"facts": facts, "state": ledger["disposition"]}
        if name == "evidence":
            facts = []
            warnings = set(self.gaps)
            declared = dict(self.metadata)
            for ref, result in p.files.items():
                if result.status not in {"ok", "review"}:
                    warnings.add(result.status)
                warnings.update(result.issues)
                if ref in declared:
                    amounts = {c.value for c in result.claims if c.kind == "amount"}
                    if declared[ref] not in amounts:
                        warnings.add("untrusted_metadata")
            for c in p.claims:
                if not p.verify(c, p.active.values(), p.grant):
                    raise Denied("invalid_span")
                s = c.span
                facts.append(
                    {
                        "id": digest(asdict(c)),
                        "source": digest([s.case, s.ref]),
                        "version": s.version,
                        "page": s.page,
                        "start": s.start,
                        "end": s.end,
                        "kind": c.kind,
                        "speaker": s.source
                        if s.source
                        in {"customer", "merchant", "issuer", "ledger", "carrier", "processor"}
                        else "other",
                        "uncertain": c.uncertain,
                        "required": c.kind in {"amount", "transaction", "status", "invoice"},
                    }
                )
            return {
                "facts": sorted(
                    facts,
                    key=lambda r: (
                        not r["required"],
                        self.ranked.index(r["id"]) if r["id"] in self.ranked else len(self.ranked),
                        r["id"],
                    ),
                ),
                "warnings": sorted(warnings),
            }
        if name == "policy":
            decisions = resolve(LIBRARY, self.items, p.cutoff)
            facts = []
            requests = set()
            for line, d in decisions.items():
                requests.update(d["requests"])
                for key in d["applied"]:
                    clause = d["clauses"][key]
                    facts.append(
                        {
                            "line": digest(line),
                            "ref": key,
                            "topic": clause["topic"],
                            "effect": clause["effect"],
                            "clause": digest(clause),
                            "basis": digest(d["basis"]),
                            "deadline": d["deadlines"].get(key),
                        }
                    )
            return {
                "facts": facts,
                "unresolved": not decisions or bool(requests),
                "requests": sorted(
                    r
                    if r
                    in {
                        "region",
                        "proof:gift_instruction",
                        "applicable_policy",
                        "verify_filing",
                        "verify_purchase",
                    }
                    else "policy_clarification"
                    for r in requests
                ),
            }
        if name == "graph":
            path = self.graph.walk(node("dispute", p.grant.case_id), "invoice")
            return {
                "facts": [
                    {
                        "edge": digest(e),
                        "kind": self.graph.edges[e].relation,
                        "source": digest([p.grant.case_id, self.graph.edges[e].source]),
                    }
                    for e in path["refs"]
                ],
                "truncated": path["truncated"] or bool(self.graph.repairs),
            }
        if name == "detector":
            result = compare_packet(
                p,
                self.graph if enrich else None,
                bindings=dict(self.bindings),
                supplement=[r for r in self.supplement if enrich or r.kind != "reuse"],
                required=self.required,
            )
            return {
                "facts": [
                    {
                        "id": f["id"],
                        "revision": f["revision"],
                        "state": str(f["state"]),
                        "reason": f["reason"],
                        "sources": [digest(x) for x in f["sources"]],
                        "sides": [
                            {
                                "source": digest(side["citation"]),
                                "kind": side["kind"]
                                if side["kind"]
                                in {
                                    "amount",
                                    "status",
                                    "serial",
                                    "location",
                                    "destination",
                                    "delivery",
                                    "dispatch",
                                    "reuse",
                                    "buyer",
                                    "recipient",
                                    "refund",
                                    "complaint",
                                }
                                else "other",
                                "at": side["at"],
                                "anchor": digest(side["anchor"]),
                                "verified": side["verified"],
                                **(
                                    {"minor": side["value"], "currency": side["currency"]}
                                    if side["kind"] == "amount"
                                    else {}
                                ),
                            }
                            for side in f["sides"]
                        ],
                        "contrary": [digest(x) for x in f["considered"]],
                        "explanation": [digest(x["citation"]) for x in f["explanation"]],
                    }
                    for f in result["findings"]
                ],
                "requests": result["requests"],
                "escalate": result["escalate"],
            }
        raise Denied("unknown_tool")


class BoundTools:
    """Only the service constructs this capability. No caller-supplied actor or case."""

    def __init__(self, load: Callable[[], Snapshot], *, cache=None):
        self.load = load
        self.initial = load()
        self.scope = self.initial.version
        self.cache = {} if cache is None else cache
        self.audit = []

    def fresh(self):
        current = self.load()
        if current.version != self.scope:
            raise PermissionError
        return current

    def read(self, name, arguments=None, *, enrich=True):
        arguments = {} if arguments is None else arguments
        if name not in TOOLS:
            self.audit.append({"denied_tool": digest(str(name))})
            raise Denied("unknown_tool")
        if type(arguments) is not dict or set(arguments) - {"limit"}:
            raise Denied("invalid_arguments")
        k = arguments.get("limit", 100)
        if type(k) is not int or not 1 <= k <= 100:
            raise Denied("invalid_arguments")
        current = self.fresh()
        key = (self.scope, name, k, enrich)
        if key not in self.cache:
            data = current.read(name, enrich=enrich)
            self.cache[key] = {
                "scope": self.scope,
                "tool": name,
                "omitted": max(0, len(data["facts"]) - k),
                **data,
                "facts": data["facts"][:k],
            }
        return deepcopy(self.cache[key])


def mcp_server(bound):
    from mcp.server.lowlevel import Server
    from mcp.types import CallToolResult, TextContent, Tool, ToolAnnotations

    server = Server("ReconcileAI")

    @server.list_tools()
    async def listing():
        return [
            Tool(
                name=name,
                description="Read authorized " + name,
                annotations=ToolAnnotations(
                    readOnlyHint=True, destructiveHint=False, openWorldHint=False
                ),
                inputSchema={
                    "type": "object",
                    "properties": {"limit": {"type": "integer", "minimum": 1, "maximum": 100}},
                    "additionalProperties": False,
                },
            )
            for name in TOOLS
        ]

    @server.call_tool(validate_input=False)
    async def invoke(name, arguments):
        try:
            return bound.read(name, arguments)
        except Exception:
            return CallToolResult(
                isError=True, content=[TextContent(type="text", text="unavailable")]
            )

    # Reject unsupported names before the SDK can log raw user-controlled text.
    from mcp.types import CallToolRequest, ServerResult

    dispatch = server.request_handlers[CallToolRequest]

    async def guarded(request):
        if request.params.name not in TOOLS:
            bound.audit.append({"denied_tool": digest(request.params.name)})
            return ServerResult(
                CallToolResult(isError=True, content=[TextContent(type="text", text="unavailable")])
            )
        return await dispatch(request)

    server.request_handlers[CallToolRequest] = guarded
    return server


def scoped(snap):
    p = snap.packet
    rows = tuple(
        r
        for r in snap.supplement
        if r.scope.case == p.grant.case_id
        and r.at <= p.cutoff
        and r.recorded <= p.cutoff
        and r.sequence <= p.mark
        and (r.kind != "reuse" or p.grant.allow_overlap)
    )
    gaps = set(snap.gaps)
    for item in snap.items:
        effect = decide(LIBRARY, item, p.cutoff)["requirements"].get("delivery")
        if effect == "download_receipt":
            gaps.add(effect)
            continue
        if not effect:
            continue
        valid = [
            r
            for r in rows
            if r.scope.line == item.line
            and (not item.purchase_ref or r.scope.order == item.purchase_ref)
            and r.verified
            and r.certain
            and r.complete
            and item.purchase
            and r.at >= item.purchase
        ]
        scopes = {
            r.scope
            for r in valid
            if r.kind == "delivery"
            and r.source == "carrier"
            and r.value
            in (
                ("signed_receipt",)
                if effect == "signed_receipt"
                else ("verified", "verified_receipt", "signed_receipt")
            )
        }

        def proved(scope):
            def values(kind, source):
                return {
                    r.value
                    for r in valid
                    if r.kind == kind and r.source == source and r.scope == scope
                }

            loc = values("location", "carrier")
            if effect == "authorized_recipient":
                return loc & values("gift", "orders") and values("recipient", "carrier") & values(
                    "authorized_recipient", "orders"
                )
            return loc & (values("destination", "orders") | values("redirect", "orders"))

        if not any(proved(s) for s in scopes) or any(
            r.kind == "delivery" and r.value in ("not_delivered", "not_received") for r in valid
        ):
            gaps.add(effect)
    return replace(snap, supplement=rows, gaps=tuple(sorted(gaps)))


def bind_review(review, items, *, revision, query=None, cache=None):
    """Bind the authenticated database session. Re-read the pinned ledger and current access."""
    from .retrieval import Search

    approved = tuple(items)

    def load():
        p, expected = review.snapshot()
        actor = review.conn.execute("SELECT session_user").fetchone()[0]
        graph = review.projection.load(expected, p.grant)
        ranked = ()
        mode = "canonical"
        if query:
            context = Search(p, graph, review.index).run(query, mode="reranked", k=20)
            ranked = tuple(hit["id"] for hit in context["hits"])
            mode = "reranked:" + context["trace"]["query_digest"] + ":" + review.index.model.version
        return scoped(Snapshot(actor, revision, p, graph, approved, ranked=ranked, retrieval=mode))

    return BoundTools(load, cache=cache)
