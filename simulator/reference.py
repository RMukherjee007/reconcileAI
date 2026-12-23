"""Deterministic synthetic worlds and their observable, source-attributed records."""

from dataclasses import dataclass
from datetime import UTC, datetime
from random import Random

from backend.domain import Kind, Observation

SCENARIOS = ("MIX-01", "MIX-03", "MIX-45")


def jan(day: int) -> datetime:
    return datetime(2026, 1, day, tzinfo=UTC)


@dataclass(frozen=True, slots=True)
class World:
    case_id: str
    destination: str
    scanned_location: str
    scan_arrival: int
    refund_minor: int
    invoice_overlap: bool
    verified_receipt: bool
    # This is never passed into the runtime, even after the scan is uploaded.
    received_by_buyer: bool


def generate(scenario: str, seed: int = 42) -> World:
    if scenario not in SCENARIOS:
        raise ValueError("Unknown scenario")
    rng = Random(f"reference-v1/{scenario}/{seed}")
    case_id = f"C-{rng.getrandbits(64):016x}"
    destination = f"zone-{rng.randrange(10000)}"
    if scenario == "MIX-01":
        return World(case_id, destination, "other-zone", 5, 1_000_000, True, False, False)
    if scenario == "MIX-03":
        return World(case_id, destination, destination, 10, 0, False, False, True)
    return World(case_id, destination, destination, 5, 0, False, True, True)


def render(world: World) -> tuple[Observation, ...]:
    # Commit sequence reflects recording order, independently of occurrence time.
    rows = []

    def emit(ref, kind, source, day, value, *, recorded=None, amount=None, parent=None):
        rows.append(
            Observation(
                world.case_id,
                ref,
                kind,
                source,
                jan(day),
                jan(recorded or day),
                len(rows) + 1,
                value,
                amount,
                parent,
            )
        )

    emit("O1", Kind.ORDER, "orders", 1, world.destination)
    emit("P1", Kind.CAPTURE, "ledger", 1, "payment-1", amount=4_500_000)
    emit("I1", Kind.INVOICE, "issuer", 1, "issuer-1/invoice-1")
    if world.refund_minor:
        emit(
            "R1",
            Kind.REFUND,
            "ledger",
            4,
            "refund-1",
            amount=world.refund_minor,
            parent="payment-1",
        )

    def scan():
        emit("S1", Kind.DELIVERY, "carrier", 5, world.scanned_location, recorded=world.scan_arrival)

    if world.scan_arrival == 5:
        scan()
    if world.verified_receipt:
        emit("V1", Kind.RECEIPT, "carrier", 5, "verified", parent="S1")
    emit("C1", Kind.COMPLAINT, "customer", 7, "item_not_received")
    if world.invoice_overlap:
        emit("M1", Kind.MERCHANT, "merchant", 7, "delivered")
        emit("L1", Kind.REUSE, "approved_aggregate", 7, "overlap", parent="I1")
    emit("H8", Kind.COVERAGE, "ledger", 8, "complete")
    if world.scan_arrival == 10:
        scan()
    emit("H10", Kind.COVERAGE, "ledger", 10, "complete")
    return tuple(rows)
