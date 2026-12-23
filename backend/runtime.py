"""Local application entry point. Callers supply a trusted, case-bound grant."""

import hashlib
import json
import platform
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from .domain import Observation
from .investigations import investigate
from .temporal import Grant, select


def digest(data) -> str:
    encoded = json.dumps(data, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def source_digest() -> str:
    root = Path(__file__).parent
    return digest(
        {
            str(p.relative_to(root.parent)): p.read_text(encoding="utf-8")
            for folder in (root, root.parent / "simulator")
            for p in folder.glob("*.py")
        }
    )


def run(
    records: tuple[Observation, ...],
    case_id: str,
    cutoff: datetime,
    watermark: int,
    grant: Grant,
    *,
    dataset="reference-v1",
    storage="memory",
) -> dict:
    view = select(records, case_id, cutoff, watermark, grant)
    packet = investigate(view)
    packet["manifest"] = {
        "mode": "synthetic_local",
        "dataset": dataset,
        "schema": "observations-v1",
        "storage": storage,
        "python": platform.python_version(),
        "tenant": "synthetic",
        "reconciliation": "case-ledger-v2",
        "rules": "single-parcel-v1",
        "policy": packet["policy"],
        "workflow": "reference-v1",
        "source_digest": source_digest(),
        "input_digest": digest(
            [
                {
                    **asdict(row),
                    "occurred": row.occurred.isoformat(),
                    "recorded": row.recorded.isoformat(),
                }
                for row in view.records
            ]
        ),
        "grant_digest": digest(asdict(grant)),
        "unused": ["graph", "retrieval", "models", "prompts"],
    }
    return packet
