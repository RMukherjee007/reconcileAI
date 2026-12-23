"""Join claims to an authorized ledger snapshot and retain independent, resolvable sources."""

from dataclasses import asdict
from difflib import SequenceMatcher
from itertools import combinations

from .documents import Claim, extract, visible
from .entities import Edge, Graph, invoice, node
from .runtime import digest


class Evidence:
    def __init__(self, artifacts, grant, cutoff, mark, *, ledger=None, customer=None):
        self.grant = grant
        self.cutoff = cutoff
        self.mark = mark
        self.active = visible(artifacts, grant, cutoff, mark)
        self.files = {ref: extract(a) for ref, a in self.active.items()}
        self.contents = {}
        self.claims = []
        self.conflicts = []
        self.candidates = []
        self.unresolved = []
        self.reextract = set()
        seen = set()
        entries = {}
        self.ledger = ledger
        if ledger is not None:
            if ledger["case"] != grant.case_id or ledger["cutoff"] != cutoff.isoformat():
                raise PermissionError("incompatible ledger snapshot")
            booked_refs = {tuple(c) for leg in ledger["legs"] for c in leg["citations"]}
            for row in ledger["timeline"]:
                if (row["source"], row["account"], row["ref"]) not in booked_refs or row[
                    "state"
                ] not in ("", "settled"):
                    continue
                if row["kind"] in {"capture", "settlement", "refund"}:
                    entries[row["key"]] = row if row["key"] not in entries else None
        for ref, result in self.files.items():
            a = result.artifact
            self.contents.setdefault(a.checksum, []).append(ref)
            if "missing_invoice_number" in result.issues:
                for c in result.claims:
                    if c.kind in {"order", "transaction"}:
                        self.candidates.append(
                            {"ref": ref, "match": c.value, "reason": c.kind, "verified": False}
                        )
            for c in result.claims:
                origin = (
                    (c.span.source, c.kind, c.value)
                    if c.kind in {"message", "status"}
                    and (c.span.source == "customer" and not c.subject)
                    else (a.checksum, c.kind, c.value, c.subject, c.span.page, c.span.start)
                )
                if origin in seen:
                    continue
                seen.add(origin)
                self.claims.append(c)
                if c.kind == "customer" and customer and c.value != customer:
                    result.flag("identity_discrepancy", "verify_buyer_role")
                if c.kind == "transaction" and ledger is not None and not entries.get(c.value):
                    self.unresolved.append({"ref": ref, "transaction": c.value})
                    result.flag("unknown_transaction", "match_transaction")
                if c.kind != "amount" or not ledger:
                    continue
                target = c.subject
                if not target:
                    keys = {x.value for x in result.claims if x.kind == "transaction"}
                    if len(keys) == 1:
                        target = keys.pop()
                if not entries.get(target):
                    continue
                row = entries[target]
                booked = f"{row['currency']} {row['amount']}"
                if c.value != booked:
                    result.flag("ledger_mismatch", "verify_amount")
                    self.conflicts.append(
                        {
                            "field": "amount",
                            "claim": asdict(c),
                            "ledger": {
                                "value": booked,
                                "source": row["source"],
                                "ref": row["ref"],
                                "state": row["state"] or "settled",
                            },
                        }
                    )
            if result.issues and result.status == "ok":
                result.status = "review"
        self.compare()
        self.version = digest(
            {
                "case": grant.case_id,
                "cutoff": cutoff.isoformat(),
                "mark": mark,
                "overlap": grant.allow_overlap,
                "ledger_mark": ledger["watermark"] if ledger else None,
                "files": [(ref, a.version, a.checksum) for ref, a in self.active.items()],
                "claims": [asdict(c) for c in self.claims],
            }
        )

    def compare(self):
        # Preserve separate submissions, but compare only independent content.
        independent = [self.files[refs[0]] for refs in self.contents.values()]
        for left, right in combinations(independent, 2):
            if not left.claims or not right.claims:
                continue

            def fields(result, kind):
                return {c.value for c in result.claims if c.kind == kind}

            invoices = [fields(result, "invoice") for result in (left, right)]
            if all(invoices) and not invoices[0] & invoices[1]:
                continue
            txs = [fields(result, "transaction") for result in (left, right)]
            common = txs[0] & txs[1]
            if all(txs) and not common:
                continue
            related = bool(common or invoices[0] & invoices[1])
            a, b = (" ".join(item.pages)[:4096] for item in (left, right))
            similar = SequenceMatcher(None, a, b).ratio() >= 0.80
            for x in left.claims:
                if x.kind not in {"amount", "status"}:
                    continue
                for y in right.claims:
                    if y.kind != x.kind or x.value == y.value or x.subject != y.subject:
                        continue
                    if not (related or similar):
                        continue
                    self.conflicts.append(
                        {
                            "field": x.kind,
                            "near_duplicate": similar,
                            "left": asdict(x),
                            "right": asdict(y),
                        }
                    )

    def verify(self, claim: Claim, current, grant):
        current = tuple(current)
        docs = visible(current, grant, self.cutoff, self.mark)
        s = claim.span
        if grant != self.grant or s.case != grant.case_id:
            raise PermissionError("changed access")
        a = docs.get(s.ref)
        if not a or a != self.active.get(s.ref) or a.checksum != s.checksum:
            self.reextract.add(s.ref)
            return False
        if claim not in self.claims or not 1 <= s.page <= len(self.files[s.ref].pages):
            return False
        return self.files[s.ref].pages[s.page - 1][s.start : s.end] == s.text

    def invalidated(self, new):
        if self.grant.case_id != new.grant.case_id:
            raise PermissionError("incompatible snapshots")
        return sorted(
            ref for ref, artifact in self.active.items() if artifact != new.active.get(ref)
        )

    def changes(self, new):
        """Compare revisions without returning withdrawn or superseded values."""
        changes = {}
        for ref in self.invalidated(new):
            if ref not in new.active:
                changes[ref] = ["removed"]
                continue

            def values(file):
                grouped = {}
                for claim in file.claims:
                    grouped.setdefault(claim.kind, set()).add((claim.subject, claim.value))
                return grouped

            a, b = values(self.files[ref]), values(new.files[ref])
            changes[ref] = sorted(k for k in a.keys() | b.keys() if a.get(k) != b.get(k))
        return changes

    def graph(self, extra=(), *, declared=()):
        case = self.grant.case_id
        dispute = node("dispute", case)
        edges = list(extra)
        nodes = {dispute, *declared}
        if self.ledger:
            from datetime import datetime

            kinds = {
                "capture": "payment",
                "settlement": "payment",
                "refund": "refund",
                "refund_reversal": "reversal",
                "chargeback": "chargeback",
            }
            booked = {tuple(c) for leg in self.ledger["legs"] for c in leg["citations"]}
            for row in self.ledger["timeline"]:
                rel = kinds.get(row["kind"])
                if not rel or (row["source"], row["account"], row["ref"]) not in booked:
                    continue
                if row["state"] in ("failed", "cancelled", "pending", "requested"):
                    continue
                when = datetime.fromisoformat(row["recorded"])
                start = (
                    dispute if rel == "payment" else node("posting", row["account"], row["parent"])
                )
                end = node("posting", row["account"], row["key"])
                nodes.add(end)
                edges.append(
                    Edge(
                        case,
                        "posting/" + digest([row["source"], row["account"], row["ref"]]),
                        1,
                        row["sequence"],
                        when,
                        start,
                        rel,
                        end,
                        row["ref"],
                        when,
                    )
                )
        for ref, a in self.active.items():
            if not self.files[ref].claims:
                continue
            document = node("artifact", ref, str(a.version))
            nodes.add(document)
            edges.append(
                Edge(
                    case,
                    "document/" + ref,
                    a.version,
                    a.sequence,
                    a.recorded,
                    dispute,
                    "source",
                    document,
                    ref,
                    a.recorded,
                )
            )
        for c in self.claims:
            s = c.span
            a = self.active[s.ref]
            target = node("claim", digest(asdict(c)))
            nodes.add(target)
            source = node("artifact", s.ref, str(s.version))
            relation = "claim"
            if c.kind == "invoice" and a.issuer and a.series:
                target = invoice(a.issuer, a.series, s.text)
                nodes.add(target)
                source = dispute
                relation = "invoice"
            edges.append(
                Edge(
                    case,
                    "claim/" + digest(asdict(c)),
                    a.version,
                    a.sequence,
                    a.recorded,
                    source,
                    relation,
                    target,
                    s.ref,
                    a.recorded,
                    verified=not c.uncertain,
                )
            )
        return Graph(nodes, edges, self.grant, self.cutoff, self.mark)
