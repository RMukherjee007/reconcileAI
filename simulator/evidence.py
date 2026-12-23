"""Run a cited receipt discrepancy and reversal trace over the MIX-02 ledger."""

import json
from dataclasses import replace

from backend.documents import Artifact
from backend.entities import node
from backend.evidence import Evidence
from backend.temporal import Grant

from .ledger import mixed_packet
from .reference import jan


def example():
    ledger = mixed_packet()
    case = ledger["case"]
    grant = Grant("reviewer", case)
    receipt = Artifact(
        case,
        "receipt",
        1,
        jan(3),
        3,
        "merchant",
        b"Invoice PH42\nTxn R INR 100000.00",
        issuer="store-7",
        series="2026",
    )
    copy = replace(receipt, ref="copy", sequence=4)
    correction = replace(
        receipt, version=2, recorded=jan(7), sequence=7, data=b"Invoice PH42\nTxn R INR 10000.00"
    )
    withdrawal = replace(copy, version=2, recorded=jan(7), sequence=8, withdrawn=True, data=b"")
    documents = [receipt, copy, correction, withdrawal]
    before = Evidence(documents[:2], grant, jan(8), 4, ledger=ledger)
    after = Evidence(documents, grant, jan(8), 8, ledger=ledger)
    graph = after.graph()
    route = graph.walk(node("dispute", case), "refund")
    return {
        "case": case,
        "cutoff": ledger["cutoff"],
        "ledger_mark": ledger["watermark"],
        "evidence_marks": [before.mark, after.mark],
        "submissions": len(before.files),
        "independent_files": len(before.contents),
        "initial_conflicts": before.conflicts,
        "changed_fields": before.changes(after),
        "remaining_conflicts": after.conflicts,
        "unrefunded_minor": ledger["legs"][0]["unrefunded"],
        "verified_citations": sum(after.verify(c, documents, grant) for c in after.claims),
        "graph_sources": route["sources"],
        "truncated": route["truncated"],
        "manifest": {"documents": after.version, "graph": graph.version},
    }


if __name__ == "__main__":
    print(json.dumps(example(), indent=2, ensure_ascii=False))
