"""Rebuild a fresh cohort, freeze a blind packet and enforce allowlisted runtime features."""

import csv
import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from backend.investigations import investigate
from backend.runtime import digest
from backend.temporal import Grant, select
from simulator.population import build, checksum, decode, rows

ROOT = Path(__file__).resolve().parents[2]
SEED = 7742
DATA = ROOT / "data/generated/research-v2"
PARTS = ("train", "validation", "calibration", "test")
FEATURES = (
    "amount",
    "refund_fraction",
    "buyer_history",
    "seller_history",
    "prior_mean",
    "age_hours",
    "sources",
)
ALLOWED = {"ref", "version", "source", "body", "recorded", "occurred", "parent"}
SPECIALIST = {"invoice_reuse", "wrong_zone", "conflicting_message"}
UNCERTAIN = {"missing_scan", "late_scan", "partial_history", "missing_receipt"}
LABELS = ("payment", "refund", "delivery", "complaint", "merchant response", "other")
CATEGORIES = {"P": 0, "R": 1, "R2": 1, "S": 2, "V": 2, "C": 3, "M": 4, "O": 5, "I": 5, "L": 5}


def isolate(doc):
    if set(doc) != ALLOWED or not all(isinstance(v, (str, int, type(None))) for v in doc.values()):
        raise ValueError("Non-runtime field in index")
    if any(
        x in doc["body"].lower()
        for x in (
            "expected_disposition",
            "answer_key",
            "label=",
            "label:",
            "fault=",
            "expected_action",
            "expected_label",
            "split=",
            "ground_truth",
            "received_by_buyer",
            "expected_unrefunded",
        )
    ):
        raise ValueError("Scoring data in index")
    return doc


def point_in_time(when, cutoff):
    a, b = map(datetime.fromisoformat, [when, cutoff])
    if a.tzinfo is None or b.tzinfo is None or a > b:
        raise ValueError("Future or undated relationship")


def audit(parts, fields):
    seen = {}
    for split, records in parts.items():
        for row in records:
            for field in fields:
                key = (field, row[field])
                if seen.setdefault(key, split) != split:
                    raise ValueError("Overlap in " + field)
    return len(seen)


def grouped(records, fields):
    # Merge transitive connected components, even when a bridge arrives last.
    parents = list(range(len(records)))

    def root(i):
        while parents[i] != i:
            parents[i] = parents[parents[i]]
            i = parents[i]
        return i

    first = {}
    for i, row in enumerate(records):
        for f in fields:
            j = first.setdefault((f, row[f]), i)
            parents[root(i)] = root(j)
    groups = defaultdict(list)
    for i, row in enumerate(records):
        groups[root(i)].append(row)
    return list(groups.values())


def fit_scope(role, ids, partitions):
    expected = {
        "transform": "train",
        "model": "train",
        "selection": "validation",
        "calibration": "calibration",
    }[role]
    if not ids or any(partitions[i] != expected for i in ids):
        raise ValueError("Invalid fit scope. Invalidate run and reserve untouched evaluation data.")


def vector(row):
    return [row[f] for f in FEATURES]


def route(kind, score):
    return score if kind == "physical_delivery" else None


@dataclass
class Packet:
    key: str
    buyer: str
    seller: str
    family: str
    cutoff: str
    docs: list
    history: list
    features: dict
    complete: bool
    ledger: dict | None
    policy: str
    paired_features: dict | None = None


def intake_features(events, history, cutoff, basket):
    personal = [v for name, _, v in history if name == "buyer"]
    booked = {
        o["value"]: o["amount_minor"]
        for o in events
        if o["recorded"] <= cutoff and o["kind"] == "settled_refund"
    }
    amount = next(o["amount_minor"] for o in events if o["ref"] == "P" and o["recorded"] <= cutoff)
    age = (
        datetime.fromisoformat(cutoff)
        - datetime.fromisoformat(next(d["recorded"] for d in basket if d["ref"] == "C"))
    ).total_seconds() / 3600
    features = dict(
        amount=amount / 100,
        refund_fraction=sum(booked.values()) / amount,
        buyer_history=len(personal),
        seller_history=len(history) - len(personal),
        prior_mean=sum(personal) / len(personal) if personal else None,
        age_hours=age,
        sources=len({d["source"] for d in basket if d["source"] != "approved_aggregate"}),
    )
    return features


def freeze(root=DATA):
    manifest = build(root, SEED, 10)
    labels = {r["case_id"]: r for r in rows(root / "answers.jsonl")}
    parts = {k: [r for r in labels.values() if r["split"] == k] for k in PARTS}
    audit(parts, ("customer_id", "merchant_id", "invoice", "case_id", "transaction_id"))
    for left, right in zip(PARTS, PARTS[1:]):
        if max(r["cutoff"] for r in parts[left]) >= min(r["purchased"] for r in parts[right]):
            raise ValueError("Chronological overlap")
    buyers, sellers = defaultdict(list), defaultdict(list)
    for tx in rows(root / "transactions.jsonl"):
        buyers[tx["customer_id"]].append(tx)
        sellers[tx["merchant_id"]].append(tx)
    docs = {(r["case_id"], r["ref"]): r for r in rows(root / "documents.jsonl")}
    events = defaultdict(list)
    for r in rows(root / "observations.jsonl"):
        events[r["case_id"]].append(r)
    packets = {}
    excluded = 0
    for key, r in labels.items():
        cutoff = r["cutoff"]
        basket = []
        complete = False
        for event in events[key]:
            if event["recorded"] > cutoff or event["occurred"] > cutoff:
                excluded += 1
                continue
            ref = event["ref"]
            if ref.startswith("H"):
                complete = event["value"] == "complete"
                continue
            doc = docs.get((key, ref))
            if not doc and ref != "L":
                raise ValueError("Missing source")
            body = doc["body"] if doc else "Approved aggregate | invoice appears on another account"
            # Remove machine-readable identifiers and artificial mismatch marker.
            body = re.sub(
                r"[0-9a-f]{24}", "payment" if event["source"] == "ledger" else "document", body
            )
            if "other-zone" in body:
                original = next(e["value"] for e in events[key] if e["ref"] == "O")
                alternate = "zone-" + str(1 + int(digest(original)[:6], 16) % 9998)
                body = body.replace(
                    "other-zone",
                    alternate
                    if alternate != original
                    else "zone-42"
                    if original != "zone-42"
                    else "zone-41",
                )
            item = isolate(
                dict(
                    ref=ref,
                    source=event["source"],
                    version=1,
                    body=body,
                    recorded=event["recorded"],
                    occurred=event["occurred"],
                    parent=event["parent"],
                )
            )
            point_in_time(item["recorded"], cutoff)
            basket.append(item)
        # Historical messages use settled prior purchases only, independent of the dispute outcome.
        buyer, seller = r["customer_id"], r["merchant_id"]
        history = []
        for relation, prior in (("buyer", buyers[buyer]), ("merchant", sellers[seller])):
            for tx in sorted(prior, key=lambda t: t["purchased"], reverse=True):
                if tx["purchased"] >= r["purchased"]:
                    continue
                point_in_time(tx["purchased"], cutoff)
                history.append((relation, tx["purchased"], tx["amount_minor"] / 100))
        features = intake_features(events[key], history, cutoff, basket)
        paired = intake_features(
            [{**e, "case_id": "alternate", "name": "B", "reputation": "high"} for e in events[key]],
            history,
            cutoff,
            basket,
        )
        visible = select(
            tuple(decode(e) for e in events[key]),
            key,
            datetime.fromisoformat(cutoff),
            max(e["sequence"] for e in events[key] if e["recorded"] <= cutoff),
            Grant("reviewer", key, True),
        )
        reference = investigate(visible)
        packets[key] = Packet(
            key,
            buyer,
            seller,
            buyer,
            cutoff,
            basket,
            history,
            features,
            complete,
            reference["balance"],
            reference["policy"],
        )
        packets[key].paired_features = paired
    # Whole customer families stay together. The sample has no role in tuning or scoring.
    groups = grouped(parts["test"], ("customer_id", "invoice"))
    held = set()
    for group in sorted(groups, key=lambda g: digest([SEED, g[0]["customer_id"]])):
        if len(held) + len(group) <= 100:
            held.update(r["case_id"] for r in group)
    if len(held) != 100:
        raise ValueError("Incomplete review set")
    partitions = {k: ("blind" if k in held else r["split"]) for k, r in labels.items()}
    truth = {
        k: (None if r["fault"] in UNCERTAIN else int(r["fault"] in SPECIALIST))
        for k, r in labels.items()
        if k not in held
    }
    ids = {part: [k for k in packets if partitions[k] == part] for part in (*PARTS, "blind")}
    stats = {
        "manifest": manifest,
        "counts": {part: len(keys) for part, keys in ids.items()},
        "future_events_excluded": excluded,
        "buyers": len(buyers),
        "merchants": len(sellers),
        "holdout_digest": digest(sorted(held)),
        "overlap": {
            field: len(
                {labels[k][field] for k in ids["test"]} & {labels[k][field] for k in ids["train"]}
            )
            for field in ("merchant_id", "customer_id", "invoice")
        },
        "class_counts": {
            part: dict(
                Counter(
                    "indeterminate" if truth[k] is None else "specialist" if truth[k] else "routine"
                    for k in ids[part]
                )
            )
            for part in PARTS
        },
    }
    return packets, truth, ids, partitions, stats


def review_sample(folder, packets, ids):
    folder.mkdir(exist_ok=True, parents=True)
    records = []
    for key in sorted(ids, key=digest):
        p = packets[key]
        records.append(
            {
                "case": digest(key)[:16],
                "cutoff": p.cutoff,
                "ledger_complete": p.complete,
                "evidence": [
                    {k: d[k] for k in ("ref", "source", "recorded", "body", "version")}
                    for d in p.docs
                ],
            }
        )
    path = folder / "packets.json"
    payload = json.dumps(records, indent=2) + "\n"
    if path.exists() and path.read_text() != payload:
        raise ValueError("Blind sample changed")
    path.write_text(payload)
    form = folder / "annotations.csv"
    if not form.exists():
        with form.open("w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(
                [
                    "case",
                    "packet_digest",
                    "reviewer",
                    "priority",
                    "required_refs",
                    "counter_refs",
                    "reason",
                ]
            )
            for row in records:
                writer.writerow([row["case"], digest(row), "", "", "", "", ""])
    return checksum(path)
