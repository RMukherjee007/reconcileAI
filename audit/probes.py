"""Read-only diagnostics against synthetic inputs. Run with python -m audit.probes."""

import json
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient

from backend.agent_tools import BoundTools
from backend.api import create_app
from backend.casework import build, perform
from backend.documents import Artifact
from backend.evidence import Evidence
from backend.ledger import report
from backend.reviews import Store
from backend.workflow import Workflow
from evaluation.research.arms import summarize
from simulator.reference import jan
from simulator.review import fixtures, materialize
from tests.test_finance import GRANT, P, R, codes, e, view

CONTROL = "RA-4145"


def ledger_checks():
    def summary(v):
        return dict(disposition=v["disposition"], issues=sorted(codes(v)), legs=v["legs"])

    def lifecycle(void, settle):
        return view(
            e("start", "capture_notice", 1000, day=1, key="N", state="captured"),
            e("void", "capture_notice", 1000, day=void, key="N", state="voided"),
            e("s", "settlement", 300, "N", settle),
        )

    credits = [e(k, "chargeback", 4000000, "P", state="credited") for k in ("A", "B")]
    marker = e("H", "coverage", day=8, state="complete", source="customer")
    return {
        "settlement_after_void": summary(lifecycle(2, 3)),
        "void_after_settlement": summary(lifecycle(3, 2)),
        "two_final_credits": summary(view(P, *credits)),
        "different_coverage_account": summary(view(replace(P, account="other"))),
        "pending_over_capture": summary(view(P, replace(R, state="pending", amount=8000000))),
        "source_authority": summary(
            report(
                [replace(P, source="merchant"), replace(R, source="customer"), marker],
                GRANT,
                jan(8),
                100,
            )
        ),
    }


def artifact_checks():
    docs = [
        Artifact("case", ref, 1, jan(2), i, "issuer", data, issuer=ref, series="2026")
        for i, (ref, data) in enumerate(
            [
                ("First", b"Invoice A101\nINR 100.00\nKitchen appliances in Mumbai"),
                ("Second", b"Invoice A101\nINR 200.00\nBooks and stationery"),
            ],
            1,
        )
    ]
    evidence = Evidence(docs, GRANT, jan(8), 100)
    return [(c["field"], c["near_duplicate"]) for c in evidence.conflicts]


def document_limit():
    source = next(src for case, _, src in fixtures() if case == CONTROL)
    source["updates"] = [
        dict(ref=f"upload-{i}", body="New proof", version=1, withdrawn=False) for i in range(1000)
    ]
    _, papers, *_, cutoff = materialize(CONTROL, source)
    active = build(CONTROL, source, "maya", 1)[0].packet.active
    return dict(total=len(papers), visible=len(active), last_included=papers[-1].ref in active)


def credit_projection():
    source = next(src for case, _, src in fixtures() if case == CONTROL)
    snap, _, events, _ = build(CONTROL, source, "maya", 1)
    for key in ("A", "B"):
        events.append(
            replace(e(key, "chargeback", 4000000, "P", state="credited"), case_id=CONTROL)
        )
    p = snap.packet
    p.ledger = report(events, p.grant, p.cutoff, max(e.sequence for e in events))
    result = Workflow(BoundTools(lambda: snap), "credit").run()
    return dict(
        final_credit=p.ledger["legs"][0]["final_credit"],
        disposition=result["disposition"],
        reasons=result["reasons"],
        amounts={a["kind"]: a["minor"] for a in (result["report"] or {}).get("amounts", [])},
    )


def delivery_checks():
    source = next(src for case, _, src in fixtures() if case == CONTROL)
    out = {}
    s = Store()
    for name, changes in (
        ("future", dict(recorded=jan(12))),
        ("negative", dict(value="not_delivered")),
        ("incomplete", dict(complete=False)),
    ):
        snap, *rest = build(CONTROL, source, "maya", 1)
        rows = tuple(
            replace(row, **changes) if row.kind == "delivery" else row for row in snap.supplement
        )
        frozen = (replace(snap, supplement=rows), *rest)
        result = perform(CONTROL, source, "maya", 1, name, s.journal, lambda: None, frozen=frozen)
        out[name] = dict(
            cutoff=snap.packet.cutoff.isoformat(),
            disposition=result["disposition"],
            gaps=result["gaps"],
            displayed=[row for row in result["timeline"] if row["ref"] == "V1"],
        )
    s.close()
    return out


def metric_check():
    # Simulate a faulty verifier retaining a foreign reference and an invalid version.
    trial = dict(
        raw=1, pre=1, final=1, refs=["wrong"], wrong=False, invalid=False, versions={"wrong": -1}
    )
    row = dict(
        trials=[trial], quality={}, selected=["I"], tokens=10, calls=1, critic_checks=0, ms=1
    )
    metrics = summarize([row], [0])
    return {
        k: metrics[k]
        for k in (
            "selective_accuracy",
            "post_unsupported_rate",
            "citation_precision",
            "citation_recall",
        )
    }


def snapshot_check():
    source = next(src for case, _, src in fixtures() if case == CONTROL)
    snap, *_ = build(CONTROL, source, "maya", 1)
    # Simulate a faulty ledger projection before the workflow snapshots it.
    leg = snap.packet.ledger["legs"][0]
    original = leg["captured"]
    for key in ("captured", "unrefunded"):
        leg[key] += 100
    result = Workflow(BoundTools(lambda: snap), "audit").run()
    return dict(
        input_capture=original,
        projected_capture=leg["captured"],
        execution=result["execution"],
        disposition=result["disposition"],
        reported_captures=[
            a["minor"]
            for a in (result["report"] or {}).get("amounts", [])
            if a["kind"] == "captured"
        ],
    )


def api(store):
    app = create_app(store, tokens={"ing": "ingest", "m": "maya", "n": "noah", "a": "admin"})
    return TestClient(app, raise_server_exceptions=False)


def post(client, case, route, actor="m", **data):
    return client.post(
        f"/api/cases/{case}/{route}", json=data, headers={"Authorization": "Bearer " + actor}
    )


def cycle():
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "case.db"
        store = Store(path)
        statuses = []
        with api(store) as client:
            for rev, kind in enumerate(("submit", "withdraw", "submit")):
                r = post(
                    client,
                    CONTROL,
                    "evidence",
                    "ing",
                    kind=kind,
                    revision=rev,
                    key=f"k{rev}",
                    reason="New proof",
                    body="" if rev == 1 else f"Txn P INR {45000 + rev}",
                    ref="upload-1",
                )
                statuses.append(r.status_code)
                if rev == 0:
                    with store.edit(CONTROL) as d:
                        snap, *_ = build(CONTROL, d["source"], "maya", d["version"])
                        stamp = snap.packet.active["upload-1"].recorded.isoformat()
                        cutoff = snap.packet.cutoff.isoformat()
            with store.edit(CONTROL) as d:
                versions = [u["version"] for u in d["source"]["updates"]]
                tasks = len(d["outbox"])
        store.close()
        try:
            Store(path).close()
            restart = "ok"
        except ValueError as err:
            restart = str(err)
        return dict(
            statuses=statuses,
            cutoff=cutoff,
            recorded=stamp,
            versions=versions,
            pending=tasks,
            restart=restart,
        )


def repeated_advance():
    store = Store()
    with api(store) as client:

        def advance(rev, key):
            return post(
                client,
                CONTROL,
                "evidence",
                "ing",
                revision=rev,
                kind="advance",
                key=key,
                reason="Next snapshot",
            ).json()

        advance(0, "a")
        first = store.investigate(CONTROL, "maya", "first", 2)
        assigned = post(
            client,
            CONTROL,
            "reviews",
            run=first["run"],
            revision=first["revision"],
            action="second_review",
            reason="Second needed",
        ).json()
        newer = advance(assigned["revision"], "b")
        second = (
            dict(first, revision=newer["revision"])
            if newer["version"] == 2
            else store.investigate(CONTROL, "maya", "second", 3)
        )
        decision = post(
            client,
            CONTROL,
            "reviews",
            run=second["run"],
            revision=second["revision"],
            action="accept",
            reason="Current check",
        )
        changed = [
            k
            for k in ("cutoff", "documents", "timeline", "policy", "graph", "observations")
            if first["result"][k] != second["result"][k]
        ]
    store.close()
    return dict(
        assigned_before=assigned["assigned"],
        assigned_after=newer["assigned"],
        changed=changed,
        original_reviewer_accept=decision.status_code,
    )


def review_checks():
    s = Store()
    with api(s) as client:

        def review(case, job, action, actor="m"):
            return post(
                client,
                case,
                "reviews",
                actor,
                run=job["run"],
                revision=job["revision"],
                action=action,
                reason="Review check",
            )

        case = "RA-4122"
        j = post(client, case, "investigations", version=1, key="first").json()
        r = j["result"]
        outcome = review(case, j, "accept")
        policy = dict(
            applied=r["policy"]["applied"],
            effects=[c["effect"] for c in r["report"]["clauses"]],
            cited_fields=[c["kind"] for c in r["report"]["citations"]],
            purchase=r["policy"]["triggers"]["purchase"],
            timeline=[(v["kind"], v["occurred"]) for v in r["timeline"]],
            gaps=r["gaps"],
            disposition=r["disposition"],
            accept=outcome.status_code,
        )
        x = s.investigate("RA-4111", "maya", "first", 1)["result"]
        y = s.investigate("RA-4105", "maya", "first", 1)["result"]
        z = s.investigate("RA-4141", "maya", "first", 1)["result"]
        ui = dict(
            report=[f["reason"] for f in x["report"]["findings"]],
            observations=[f["reason"] for f in x["observations"]],
            refund_rows=[v for v in y["timeline"] if v["ref"] == "R"],
            hub_reasons=z["reasons"],
            hub_graph=z["graph"],
        )
        first = s.investigate(CONTROL, "maya", "first", 1)
        # Inject retrieval degradation without a write to the evidence version.
        with s.edit(CONTROL, write=True) as d:
            d["source"]["fault"] = "vector"
        second = s.investigate(CONTROL, "maya", "second", 1, replay=first["run"])
        runs = [j["result"]["manifest"] for j in (first, second)]
        replay = dict(
            equivalent=second["equivalent"],
            retrieval=[m["retrieval"] for m in runs],
            same_snapshot=runs[0]["snapshot"] == runs[1]["snapshot"],
        )
        assign = review(CONTROL, second, "second_review")
        block = post(client, CONTROL, "restrict/noah", "a", reason="Access revoked")
        latest = dict(second, revision=s.detail(CONTROL, "maya")["revision"])
        routing = dict(
            assign=assign.status_code,
            restrict=block.status_code,
            assigned=s.detail(CONTROL, "maya")["assigned"],
            maya_reopen=review(CONTROL, latest, "reopen").status_code,
            noah_accept=review(CONTROL, latest, "accept", "n").status_code,
        )
    s.close()
    return dict(policy=policy, ui=ui, replay=replay, routing=routing)


if __name__ == "__main__":
    print(
        json.dumps(
            dict(
                ledger=ledger_checks(),
                different_issuers=artifact_checks(),
                document_limit=document_limit(),
                credit_projection=credit_projection(),
                delivery=delivery_checks(),
                invalid_reference_metrics=metric_check(),
                snapshot=snapshot_check(),
                lifecycle=cycle(),
                repeated_advance=repeated_advance(),
                **review_checks(),
            ),
            indent=2,
        )
    )
