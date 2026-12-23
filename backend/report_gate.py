"""Restricted output vocabulary. The independent gate rebuilds each assertion."""

from typing import Literal

from pydantic import BaseModel, ConfigDict

from .agent_tools import TOOLS, Denied
from .events import display
from .ledger import Projection
from .runtime import digest


class Draft(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    emphasis: Literal["evidence", "payments"]
    summary: list[str]
    uncertainty: list[str]
    amounts: list[dict]
    citations: list[dict]
    clauses: list[dict]
    findings: list[dict]
    relationships: list[dict]
    omitted: int
    disposition: Literal["escalate", "request_evidence", "ready_for_human_review"]
    # Never display text proposed by a model. Only the fact schema is exportable.
    note: str = ""


def template(branches, context, *, degraded=False, disputed=False):
    evidence = branches["evidence"]
    ledger = branches["transactions"]
    policy = branches["policy"]
    detector = branches["detector"]
    graph = branches.get("graph", {"facts": []})
    uncertainty = set(evidence["warnings"] + policy["requests"] + detector["requests"])
    if not evidence["facts"]:
        uncertainty.add("missing_evidence")
    if not ledger["facts"] or ledger["state"] == "withhold":
        uncertainty.add("incomplete_ledger")
    if ledger["state"] == "escalate":
        uncertainty.add("ledger_review")
    if policy["unresolved"]:
        uncertainty.add("policy_unresolved")
    if any(x["deadline"] and x["deadline"]["timely"] is False for x in policy["facts"]):
        uncertainty.add("late_filing_review")
    if degraded:
        uncertainty.add("graph_unavailable")
    if disputed:
        uncertainty.add("settlement_disagreement")
    if graph.get("truncated"):
        uncertainty.add("graph_truncated")
    omitted = sum(b["omitted"] for b in branches.values()) + max(
        0, len(evidence["facts"]) - context
    )
    if omitted:
        uncertainty.add("context_omitted")
    if (
        detector["escalate"]
        or policy["unresolved"]
        or disputed
        or ledger["state"] == "escalate"
        or "late_filing_review" in uncertainty
        or "verify_account_actor" in uncertainty
    ):
        disposition = "escalate"
    elif uncertainty:
        disposition = "request_evidence"
    else:
        disposition = "ready_for_human_review"
    summary = ["Reviewer action — " + disposition.replace("_", " ")]
    summary.extend("Check — " + r.replace("_", " ") for r in sorted(uncertainty))
    summary.extend("Finding — " + f["reason"].replace("_", " ") for f in detector["facts"])
    summary.extend(
        "Ledger — " + r["kind"].replace("_", " ") + " " + display(r["minor"], r["currency"])
        for r in ledger["facts"]
    )
    summary.extend(
        "Policy — " + c["ref"] + " — " + c["effect"].replace("_", " ") for c in policy["facts"]
    )
    return {
        "summary": summary,
        "emphasis": "evidence",
        "uncertainty": sorted(uncertainty),
        "amounts": ledger["facts"],
        "citations": evidence["facts"][:context],
        "clauses": policy["facts"],
        "findings": detector["facts"],
        "relationships": graph["facts"],
        "omitted": omitted,
        "disposition": disposition,
        "note": "",
    }


def check_result(scope, name, data, canonical):
    if not isinstance(data, dict) or data.get("scope") != scope or data.get("tool") != name:
        raise Denied("scope_error")
    if digest(data) != digest(canonical):
        raise Denied("unsupported_" + name)


def verify(current, branches, draft, context, *, degraded, disputed):
    # Re-resolve the current store, bypassing all tool caches, planner and critic votes.
    expected = {}
    for name in TOOLS:
        if name == "graph" and degraded:
            continue
        if name not in branches:
            raise Denied("missing_required_branch")
        data = current.read(name, enrich=not degraded)
        omitted = max(0, len(data["facts"]) - 100)
        if omitted and name != "evidence":
            raise Denied("incomplete_branch")
        expected[name] = {
            "scope": current.version,
            "tool": name,
            **data,
            "facts": data["facts"][:100],
            "omitted": omitted,
        }
        check_result(current.version, name, branches[name], expected[name])
    safe = template(expected, context, degraded=degraded, disputed=disputed)
    parsed = Draft.model_validate(draft)
    safe["emphasis"] = parsed.emphasis
    if sorted(parsed.summary) != sorted(safe["summary"]):
        raise Denied("unsupported_report")
    safe["summary"] = parsed.summary
    candidate = parsed.model_dump()
    candidate["note"] = ""
    if digest(candidate) != digest(safe):
        raise Denied("unsupported_report")
    # Every displayed source pointer must resolve to the original accessible page.
    p = current.packet
    if p.ledger and (
        not isinstance(p.ledger, Projection) or not p.ledger.verify(p.grant, p.cutoff)
    ):
        raise Denied("inconsistent_ledger")
    for claim in p.claims:
        if not p.verify(claim, p.active.values(), p.grant):
            raise Denied("invalid_span")
    ledger_ids = {
        (r["source"], r["account"], r["ref"]) for r in (p.ledger or {}).get("timeline", [])
    }
    for leg in (p.ledger or {}).get("legs", []):
        if not leg["citations"] or any(tuple(ref) not in ledger_ids for ref in leg["citations"]):
            raise Denied("inconsistent_ledger")
        if (
            leg["unrefunded"] is not None
            and leg["captured"] - leg["capture_reversed"] - leg["refunded"] != leg["unrefunded"]
        ):
            raise Denied("inconsistent_ledger")
    return safe
