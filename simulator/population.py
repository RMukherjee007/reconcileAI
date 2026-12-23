"""Build a deterministic offline dataset, with world truth written before observations."""

import argparse
import hashlib
import json
import random
import tempfile
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from pathlib import Path

from backend.domain import Kind, Observation

VERSION = "population-v1"
SPLITS = (("train", 60), ("validation", 15), ("calibration", 10), ("test", 15))
FAULTS = (
    "normal",
    "late_scan",
    "wrong_zone",
    "missing_receipt",
    "invoice_reuse",
    "duplicate_notice",
    "missing_scan",
    "partial_history",
    "conflicting_message",
)
DEFAULT = Path("data/generated/population-v1")


def encode(row):
    return json.dumps(row, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n"


def rows(path):
    with path.open(encoding="utf-8") as file:
        for line in file:
            yield json.loads(line)


def write(path, records):
    with path.open("x", encoding="utf-8", newline="\n") as file:
        for record in records:
            file.write(encode(record))


def checksum(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def ident(rng):
    return f"{rng.getrandbits(96):024x}"


def worlds(root, seed, scale):
    """At scale 10 each cohort block has 10 customers, 100 orders and 4 disputes."""
    rng = random.Random(seed)
    with (
        (root / "transactions.jsonl").open("x") as tx,
        (root / "answers.jsonl").open("x") as labels,
    ):
        counter = 0
        for period, (split, percent) in enumerate(SPLITS):
            start = datetime(2026, 1, 1, tzinfo=UTC) + timedelta(days=period * 60)
            blocks = percent * scale // 2
            merchants = [ident(rng) for _ in range(blocks)]
            customers = [ident(rng) for _ in range(blocks * 10)]
            buyers = customers * 10
            rng.shuffle(buyers)
            # Guarantee representation of every merchant, then vary merchant frequency.
            sellers = merchants + rng.choices(merchants, k=len(buyers) - len(merchants))
            rng.shuffle(sellers)
            disputes = set(rng.sample(range(len(buyers)), blocks * 4))
            for i, (customer, merchant) in enumerate(zip(buyers, sellers, strict=True)):
                date = start + timedelta(hours=rng.randrange(40 * 24))
                amount = rng.randrange(100, 95000) * 100
                order = {
                    "transaction_id": ident(rng),
                    "customer_id": customer,
                    "merchant_id": merchant,
                    "purchased": date.isoformat(),
                    "amount_minor": amount,
                    "case_id": ident(rng) if i in disputes else None,
                }
                tx.write(encode(order))
                if i not in disputes:
                    continue
                fault = FAULTS[counter % len(FAULTS)]
                counter += 1
                refund = rng.choice([0, amount // 4, amount // 2])
                if fault == "duplicate_notice":
                    refund = amount // 4
                destination = f"zone-{rng.randrange(1, 9999)}"
                # Label against evidence available seven days after purchase. This oracle
                # never calls the investigator, sufficiency engine or monetary reducer.
                action = {
                    "wrong_zone": "escalate",
                    "invoice_reuse": "escalate",
                    "normal": "ready_for_human_review",
                    "duplicate_notice": "ready_for_human_review",
                }.get(fault, "request_evidence")
                labels.write(
                    encode(
                        {
                            **order,
                            "split": split,
                            "fault": fault,
                            "received_by_buyer": fault != "wrong_zone"
                            and (
                                fault not in ("missing_scan", "late_scan")
                                or bool(rng.getrandbits(1))
                            ),
                            "refund_minor": refund,
                            "expected_disposition": action,
                            "expected_unrefunded": None
                            if fault == "partial_history"
                            else amount - refund,
                            "destination": destination,
                            "invoice": ident(rng),
                            "cutoff": (date + timedelta(days=7)).isoformat(),
                        }
                    )
                )


def schedule(world):
    """Emit source events with a separate recording clock and controlled faults."""
    date = datetime.fromisoformat(world["purchased"])
    fault = world["fault"]
    destination = world["destination"]
    payment = world["transaction_id"]
    planned = []

    def add(ref, kind, source, day, value, amount=None, parent=None, delay=0):
        occurrence = date + timedelta(days=day)
        planned.append(
            Observation(
                world["case_id"],
                ref,
                kind,
                source,
                occurrence,
                occurrence + timedelta(days=delay),
                1,
                value,
                amount,
                parent,
            )
        )

    add("O", Kind.ORDER, "orders", 0, destination)
    add("P", Kind.CAPTURE, "ledger", 0, payment, world["amount_minor"])
    add("I", Kind.INVOICE, "issuer", 0, world["invoice"])
    if world["refund_minor"]:
        add("R", Kind.REFUND, "ledger", 2, "refund-" + payment, world["refund_minor"], payment)
        if fault == "duplicate_notice":
            add(
                "R2",
                Kind.REFUND,
                "ledger",
                2,
                "refund-" + payment,
                world["refund_minor"],
                payment,
                1,
            )
    if fault != "missing_scan":
        zone = "other-zone" if fault == "wrong_zone" else destination
        add("S", Kind.DELIVERY, "carrier", 4, zone, delay=6 if fault == "late_scan" else 0)
        if fault in ("normal", "duplicate_notice", "partial_history", "invoice_reuse"):
            add("V", Kind.RECEIPT, "carrier", 4, "verified", parent="S")
    add("C", Kind.COMPLAINT, "customer", 6, "item_not_received")
    add(
        "M",
        Kind.MERCHANT,
        "merchant",
        6,
        "not_shipped" if fault == "conflicting_message" else "delivered",
    )
    if fault == "invoice_reuse":
        add("L", Kind.REUSE, "approved_aggregate", 6, "overlap", parent="I")
    for day in (7, 10):
        add(
            f"H{day}",
            Kind.COVERAGE,
            "ledger",
            day,
            "partial" if fault == "partial_history" else "complete",
        )
    for sequence, record in enumerate(sorted(planned, key=lambda r: r.recorded), 1):
        yield {
            **asdict(record),
            "sequence": sequence,
            "occurred": record.occurred.isoformat(),
            "recorded": record.recorded.isoformat(),
        }


def decode(row):
    return Observation(
        **{
            **row,
            "kind": Kind(row["kind"]),
            "occurred": datetime.fromisoformat(row["occurred"]),
            "recorded": datetime.fromisoformat(row["recorded"]),
        }
    )


def documents(observations, seed):
    """Render only observable spans. Do not pass truth, split or faults into templates."""
    rng = random.Random(f"text/{seed}")
    for row in observations:
        item = decode(row)
        if item.kind in (Kind.REUSE, Kind.COVERAGE):
            continue
        amount = (
            ""
            if item.amount_minor is None
            else f" INR {item.amount_minor // 100}.{item.amount_minor % 100:02d}"
        )
        if item.kind == Kind.COMPLAINT:
            text = rng.choice(["My parcel never arrived.", "I have not received this order."])
        elif item.kind == Kind.MERCHANT:
            text = (
                "The item has not shipped."
                if item.value == "not_shipped"
                else "Our records show delivery."
            )
        else:
            label = item.kind.value.replace("_", " ").title()
            text = rng.choice([f"{label} {item.value}{amount}", f"{item.value} | {label}{amount}"])
        yield {
            "case_id": item.case_id,
            "ref": item.ref,
            "version": 1,
            "body": f"{item.source} | {item.occurred.date()} | {text}",
        }


def build(output=DEFAULT, seed=42, scale=10):
    if type(scale) is not int or scale <= 0 or scale % 2:
        raise ValueError("Scale must be a positive even integer")
    output = Path(output)
    output.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as directory:
        root = Path(directory) / "dataset"
        root.mkdir(mode=0o700)
        worlds(root, seed, scale)
        write(
            root / "observations.jsonl",
            (row for case in rows(root / "answers.jsonl") for row in schedule(case)),
        )
        write(root / "documents.jsonl", documents(rows(root / "observations.jsonl"), seed))
        files = {
            path.name: {"sha256": checksum(path), "count": sum(1 for _ in rows(path))}
            for path in sorted(root.glob("*.jsonl"))
        }
        manifest = {
            "dataset": VERSION,
            "schema": "observations-v1",
            "seed": seed,
            "scale": scale,
            "splits": dict(SPLITS),
            "generator_sha256": checksum(Path(__file__)),
            "lineage": {
                "observations": "source schedule",
                "documents": "observations",
                "answers": "offline world",
                "transactions": "offline world",
            },
            "files": files,
        }
        (root / "manifest.json").write_text(encode(manifest))
        if output.exists():
            if (output / "manifest.json").read_text() != encode(manifest) or any(
                checksum(output / name) != info["sha256"] for name, info in files.items()
            ):
                raise FileExistsError("Different dataset exists. Supply a fresh output path.")
        else:
            root.rename(output)
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    print(json.dumps(build(args.output, args.seed), indent=2))
