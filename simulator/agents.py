"""One scoped synthetic case, rebuilt from immutable records at each authorization check."""

import json

from backend.agent_tools import BoundTools, Snapshot
from backend.documents import Artifact
from backend.evidence import Evidence
from backend.policy import Item
from backend.temporal import Grant
from backend.workflow import Workflow

from .ledger import mixed_packet
from .reference import jan


def demo():
    ledger = mixed_packet()
    case = ledger["case"]
    a = Artifact(
        case,
        "receipt",
        1,
        jan(5),
        1,
        "merchant",
        b"Invoice A1\nTxn R settled INR 20000.00",
        issuer="shop",
        series="2026",
    )
    item = Item(
        "phone", jan(1), jan(6), "IN", "order", proofs=(("gift_instruction", False, "order"),)
    )
    p = Evidence([a], Grant("reviewer", case), jan(8), 8, ledger=ledger)
    return Snapshot("reviewer-A", "grant-v1", p, p.graph(), (item,))


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--local", action="store_true", help="Use the offline extractive report model"
    )
    args = parser.parse_args()
    provider = None
    if args.local:
        from backend.local_report import LocalReport

        provider = LocalReport()
    result = Workflow(BoundTools(demo), "example", provider=provider).run()
    print(json.dumps(result, indent=2, ensure_ascii=False))
