"""A disputed refund and a matching receipt against the same frozen ledger and policy."""

import json
from dataclasses import replace

from backend.documents import Artifact
from backend.entities import node
from backend.evidence import Evidence
from backend.phase4 import assess
from backend.policy import Item
from backend.retrieval import Query
from backend.temporal import Grant

from .ledger import mixed_packet
from .reference import jan


def example():
    ledger = mixed_packet()
    case = ledger["case"]
    grant = Grant("reviewer", case)
    order = Item(
        "phone",
        jan(1),
        jan(6),
        "IN",
        "order-1",
        proofs=(("gift_instruction", False, "order-1"),),
        purchase_ref="order-1",
        filing_ref="complaint-1",
    )
    receipt = Artifact(case, "receipt", 1, jan(5), 1, "merchant", b"Txn R settled INR 20000.00")
    correction = replace(
        receipt, version=2, sequence=2, recorded=jan(7), data=b"Txn R settled INR 10000.00"
    )
    query = Query("settled refund amount", "R", ("amount",), node("dispute", case), "refund")
    output = {}
    for label, mark in (("initial", 1), ("corrected", 2)):
        packet = Evidence([receipt, correction], grant, jan(8), mark, ledger=ledger)
        result = assess(
            packet,
            packet.graph(),
            [order],
            query,
            drafts=[("phone", "recommendation", "human_review")],
        )
        output[label] = {
            "clauses": result["policy"]["phone"]["applied"],
            "deadline": result["policy"]["phone"]["deadlines"],
            "requests": result["requests"],
            "comparison": result["comparison"],
            "disposition": result["disposition"],
            "unrefunded_minor": ledger["legs"][0]["unrefunded"],
        }
    return output


if __name__ == "__main__":
    print(json.dumps(example(), indent=2, ensure_ascii=False))
