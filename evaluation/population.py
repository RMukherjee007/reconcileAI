"""Audit deterministic files and compare the runtime with the independent fixture oracle."""

from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from backend.documents import Artifact
from backend.evidence import Evidence
from backend.lifecycle import Event, Object, replay
from backend.phase4 import assess_observations
from backend.runtime import run
from backend.temporal import Grant
from simulator.population import DEFAULT, FAULTS, SPLITS, build, decode, rows


def verify_lifecycle(tx, refund):
    """Exercise the simulator's normal lifecycle independently of the opening-posting feed."""
    amount = tx["amount_minor"]
    payment = tx["transaction_id"]
    history = []

    def emit(item, kind, parent, value, states):
        for state in states:
            position = len(history) + 1
            history.append(Event(f"{item}-{state}", position, item, kind, state, value, parent))

    emit("auth", Object.AUTH, None, amount, ("created", "authorized"))
    emit(payment, Object.CAPTURE, "auth", amount, ("created", "captured", "settled"))
    if refund:
        emit("refund", Object.REFUND, payment, refund, ("requested", "pending", "settled"))
    capture = replay(history)[payment]
    if capture.booked != amount or capture.used != refund:
        raise ValueError("Invalid synthetic settlement history")


def verify(root=DEFAULT, seed=42, scale=10):
    root = Path(root)
    manifest = build(root, seed, scale)
    labels = {r["case_id"]: r for r in rows(root / "answers.jsonl")}
    buyers, sellers, txs, cases = set(), set(), set(), set()
    issuers = {}
    entities = {}
    chronology = defaultdict(list)
    for tx in rows(root / "transactions.jsonl"):
        verify_lifecycle(tx, labels[tx["case_id"]]["refund_minor"] if tx["case_id"] else 0)
        txs.add(tx["transaction_id"])
        buyers.add(tx["customer_id"])
        sellers.add(tx["merchant_id"])
        if tx["case_id"] is None:
            continue
        cases.add(tx["case_id"])
        issuers[tx["case_id"]] = tx["merchant_id"]
        answer = labels[tx["case_id"]]
        if any(answer[key] != value for key, value in tx.items()):
            raise ValueError("Broken transaction lineage")
        for entity in tx["customer_id"], tx["merchant_id"]:
            if entities.setdefault(entity, answer["split"]) != answer["split"]:
                raise ValueError("Entity crossed split boundary")
        chronology[answer["split"]].extend([tx["purchased"], answer["cutoff"]])
    if (len(txs), len(buyers), len(sellers), len(cases)) != (
        5000 * scale,
        500 * scale,
        50 * scale,
        200 * scale,
    ):
        raise ValueError("Population count mismatch")
    if cases != set(labels):
        raise ValueError("Orphaned labels")
    previous = ""
    for split, _ in SPLITS:
        if min(chronology[split]) <= previous:
            raise ValueError("Overlapping cohort dates")
        previous = max(chronology[split])

    inputs = defaultdict(list)
    allowed_refs = {}
    docs = defaultdict(list)
    outcomes = Counter()
    anchors = 0
    for row in rows(root / "observations.jsonl"):
        observation = decode(row)
        inputs[observation.case_id].append(observation)
        allowed_refs[observation.case_id, observation.ref] = observation
    for doc in rows(root / "documents.jsonl"):
        if (doc["case_id"], doc["ref"]) not in allowed_refs:
            raise ValueError("Orphaned document")
        parent = allowed_refs[doc["case_id"], doc["ref"]]
        docs[parent.case_id].append(
            Artifact(
                parent.case_id,
                parent.ref,
                doc["version"],
                parent.recorded,
                parent.sequence,
                parent.source,
                doc["body"].encode(),
                issuer=issuers[parent.case_id] if parent.source == "issuer" else "",
                series=str(parent.occurred.year) if parent.source == "issuer" else "",
            )
        )
    faults, actions = Counter(), Counter()
    phase4_states = Counter()
    phase4_policies = Counter()
    policy_controls = Counter()
    for case_id, label in labels.items():
        cutoff = datetime.fromisoformat(label["cutoff"])
        stream = tuple(inputs[case_id])
        visible = tuple(row for row in stream if row.recorded <= cutoff)
        watermark = max(row.sequence for row in visible)
        grant = Grant("reviewer", case_id, allow_overlap=True)
        packet = run(stream, case_id, cutoff, watermark, grant, dataset=manifest["dataset"])
        if packet != run(visible, case_id, cutoff, watermark, grant, dataset=manifest["dataset"]):
            raise ValueError("Late evidence changed the historical packet")
        files = docs[case_id]
        evidence = Evidence(files, grant, cutoff, watermark)
        if set(evidence.active) != {
            a.ref for a in files if a.recorded <= cutoff and a.sequence <= watermark
        }:
            raise ValueError("Incorrect document visibility")
        for ref, item in evidence.files.items():
            parent = allowed_refs[case_id, ref]
            if not item.claims:
                raise ValueError(f"Unparsed population document {ref}")
            if parent.source in ("issuer", "ledger"):
                field = "invoice" if parent.source == "issuer" else "transaction"
                if [c.span.text for c in item.claims if c.kind == field] != [parent.value]:
                    raise ValueError(f"Wrong {field} extraction")
            if parent.amount_minor and [c.value for c in item.claims if c.kind == "amount"] != [
                f"INR {parent.amount_minor}"
            ]:
                raise ValueError("Incorrect extracted money")
        outcomes.update(f.status for f in evidence.files.values())
        outcomes["outside_snapshot"] += len(files) - len(evidence.active)
        for claim in evidence.claims:
            if not evidence.verify(claim, files, grant):
                raise ValueError("Unresolvable citation")
            anchors += 1
        if not evidence.claims:
            raise ValueError("No extracted case claims")
        # The renderer provides no gift-instruction proof. Policy must stay conditional.
        analysis = assess_observations(
            stream, files, grant, cutoff, watermark, region="IN", region_ref="synthetic-IN"
        )
        decision = analysis["policy"]["single"]
        phase4_policies[decision["status"]] += 1
        if decision["applied"] or "proof:gift_instruction" not in decision["requests"]:
            raise ValueError("Missing proof bypassed policy gate")
        # Separate interventions, never passed to the original investigation or scorer.
        for gift in (False, True):
            control = assess_observations(
                stream,
                files,
                grant,
                cutoff,
                watermark,
                region="IN",
                region_ref="synthetic-IN",
                proofs=(("gift_instruction", gift, "synthetic-control"),),
            )
            policy = control["policy"]["single"]
            expected = (
                "authorized_recipient"
                if gift
                else (
                    "signed_receipt" if label["purchased"] >= "2026-07-01" else "verified_recipient"
                )
            )
            if policy["status"] != "resolved" or policy["requirements"].get("delivery") != expected:
                raise ValueError("Unexpected policy under controlled gift evidence")
            if analysis["comparison"] != control["comparison"]:
                raise ValueError("Policy controls changed observed facts")
            policy_controls[expected] += 1
        findings = analysis["comparison"]["findings"]
        phase4_states.update(f["state"] for f in findings)
        reasons = {f["reason"] for f in findings}
        if ("verify_reuse" in reasons) != (label["fault"] == "invoice_reuse"):
            raise ValueError("Invalid overlap comparison")
        if ("destination_mismatch" in reasons) != (label["fault"] == "wrong_zone"):
            raise ValueError("Invalid destination comparison")
        balance = packet["balance"]
        if (balance and balance["unrefunded_minor"]) != label["expected_unrefunded"] or packet[
            "disposition"
        ] != label["expected_disposition"]:
            raise ValueError(f"Fixture contract mismatch for {case_id}")
        faults[label["fault"]] += 1
        actions[packet["disposition"]] += 1
    if set(faults) != set(FAULTS):
        raise ValueError("Fault schedule incomplete")
    return {
        "phase4": {
            "policy": dict(phase4_policies),
            "controlled_exceptions": dict(policy_controls),
            "findings": dict(phase4_states),
        },
        "documents": dict(outcomes),
        "verified_spans": anchors,
        "customers": len(buyers),
        "merchants": len(sellers),
        "transactions": len(txs),
        "lifecycle_checks": len(txs),
        "disputes": len(cases),
        "faults": dict(faults),
        "dispositions": dict(actions),
        "splits": dict(Counter(r["split"] for r in labels.values())),
        "manifest": manifest,
    }
