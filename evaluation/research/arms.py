"""Constrained, one-assertion investigation benchmark. No output can trigger an action."""

import math
import random
import re
import sqlite3
from contextlib import closing
from datetime import datetime
from statistics import mean
from time import perf_counter
from types import SimpleNamespace

from backend.entities import Edge, Graph
from backend.local_report import LocalReport
from backend.retrieval import Query, lexical
from backend.runtime import digest
from backend.temporal import Grant

from .metrics import choose, latency, paired, prf, ratio, selective, stability
from .population import fit_scope, isolate, point_in_time

QUERY = "Check merchant shipment, verified delivery receipt, order destination and invoice reuse."
PROMPT = "Review delivery evidence. Different destinations, invoice reuse or conflicting dispatch require escalation. A conflict, B verified and consistent, C insufficient proof. Choose one letter."
ARMS = "RABCDEF"
CAP = 256
TEMPERATURE = 0.7
ROUTES = {
    "O": ("case", "line"),
    "S": ("O", "shipped"),
    "V": ("S", "delivery"),
    "I": ("case", "invoice"),
    "L": ("I", "reuse"),
}


def graph_links(packet, noisy=False):
    edges = []
    nodes = {"case"}
    for i, d in enumerate(packet.docs):
        ref = d["ref"]
        if ref not in ROUTES:
            continue
        start, kind = ROUTES[ref]
        if noisy and ref == "S":
            start = "unmatched"
        at = datetime.fromisoformat(d["recorded"])
        edges.append(Edge(packet.key, ref, 1, i + 1, at, start, kind, ref, ref, at))
        nodes.add(ref)
    graph = Graph(
        nodes,
        edges,
        Grant("reviewer", packet.key, True),
        datetime.fromisoformat(packet.cutoff),
        len(packet.docs),
    )
    return set(graph.walk("case", "shipment")["sources"] + graph.walk("case", "invoice")["sources"])


def extract(docs):
    facts = {}
    for d in docs:
        body = d["body"].lower()
        if d["source"] in ("orders", "carrier") and (m := re.search(r"zone-\d+", body)):
            facts[d["ref"]] = m[0]
        elif d["source"] == "carrier" and "verified receipt" in body:
            facts[d["ref"]] = "verified"
        elif d["source"] == "merchant":
            if "not shipped" in body:
                facts[d["ref"]] = "not shipped"
            elif "delivery" in body:
                facts[d["ref"]] = "delivered"
        elif d["source"] == "approved_aggregate":
            facts[d["ref"]] = "invoice overlap"
        elif d["source"] == "issuer":
            facts[d["ref"]] = "invoice"
    return facts


def conclusion(facts, complete, detector=True):
    if detector:
        if "L" in facts and "I" in facts:
            return 1, ["I", "L"]
        if "O" in facts and "S" in facts and facts["O"] != facts["S"]:
            return 1, ["O", "S"]
        if facts.get("M") == "not shipped" and "S" in facts:
            return 1, ["M", "S"]
    if (
        complete
        and facts.get("V") == "verified"
        and facts.get("S")
        and facts["S"] == facts.get("O")
        and facts.get("M") == "delivered"
    ):
        return 0, ["O", "S", "V", "M"]
    return None, []


def permitted(packet):
    for d in packet.docs:
        isolate(d)
        point_in_time(d["recorded"], packet.cutoff)
        point_in_time(d["occurred"], packet.cutoff)
    if len({d["ref"] for d in packet.docs}) != len(packet.docs):
        raise ValueError("Ambiguous citation")


def rank(packet, arm, k, vectors, noisy=False, rerank=False):
    permitted(packet)
    docs = {d["ref"]: d for d in packet.docs if d["ref"] not in ("P", "C")}
    if arm == "A":
        return []
    if arm == "R":
        with closing(sqlite3.connect(":memory:")) as db:
            db.execute("CREATE TABLE docs(ref TEXT, source TEXT, recorded TEXT)")
            db.executemany(
                "INSERT INTO docs VALUES(?,?,?)",
                [(r, d["source"], d["recorded"]) for r, d in docs.items()],
            )
            return [
                r[0]
                for r in db.execute(
                    "SELECT ref FROM docs WHERE recorded<=? AND source!='ledger' ORDER BY recorded,ref",
                    (packet.cutoff,),
                )
            ]
    dense = {r: vectors[d["body"]] for r, d in docs.items()}
    records = {
        r: SimpleNamespace(
            kind="", subject="", span=SimpleNamespace(text=d["body"], translation="")
        )
        for r, d in docs.items()
    }
    components = [dense]
    if arm != "B":
        components.append(lexical(Query(QUERY), records))
    scores = {r: 0.0 for r in docs}
    for group in components:
        for j, r in enumerate(sorted(group, key=lambda r: (-group[r], r))):
            scores[r] += 1 / (5 + j)
    if arm in "DEF":
        linked = graph_links(packet, noisy)
        for r in linked:
            scores[r] += 0.11
    if arm in "EF":
        # Prefer later testimony and verified handovers. Older status copies are discounted.
        for j, r in enumerate(sorted(docs, key=lambda r: docs[r]["recorded"])):
            scores[r] += 0.025 * j
            if docs[r]["parent"] in docs:
                scores[r] += 0.07
            if docs[r]["source"] == "ledger":
                scores[r] -= 0.1
    if rerank:
        for r, d in docs.items():
            if "not shipped" in d["body"] or "receipt" in d["body"].lower():
                scores[r] += 0.13
    selected = []
    contents = set()
    for r in sorted(scores, key=lambda r: (-scores[r], r)):
        body = docs[r]["body"]
        if body in contents:
            continue
        contents.add(body)
        selected.append(r)
    return selected[:k]


def relevance(packet):
    refs = {d["ref"] for d in packet.docs}
    required = refs.intersection({"O", "M", "S", "V", "L"})
    if "L" in refs:
        required.add("I")
    # Relative to the non-receipt complaint. Non-dispatch corroborates it.
    facts = extract(packet.docs)
    contrary = set()
    if facts.get("M") == "delivered":
        contrary.add("M")
    if facts.get("S") and facts.get("S") == facts.get("O"):
        contrary.add("S")
        if facts.get("V") == "verified":
            contrary.add("V")
    return required, contrary


def quality(packet, refs):
    required, contrary = relevance(packet)
    ranks = [i for i, r in enumerate(refs, 1) if r in required]
    ideal = sum(1 / math.log2(i + 1) for i in range(1, min(len(required), len(refs)) + 1))
    return {
        "recall": len(ranks) / len(required),
        "counter_recall": len(contrary.intersection(refs)) / len(contrary),
        "mrr": 1 / ranks[0] if ranks else 0,
        "ndcg": sum(1 / math.log2(i + 1) for i in ranks) / ideal if ideal else 0,
    }


def source_priority(packet, k):
    priority = (
        ("L", "I", "O", "S", "V", "M")
        if any(d["source"] == "approved_aggregate" for d in packet.docs)
        else ("O", "S", "V", "M", "I")
    )
    return [r for r in priority if any(d["ref"] == r for d in packet.docs)][:k]


def context(packet, refs):
    index = {d["ref"]: d for d in packet.docs}
    # Remove dates, amounts and identifiers from the language prompt. Equality
    # is preserved within a packet, and only visible destinations receive aliases.
    lines = ["Complaint: parcel missing", "Payment captured"]
    zones = {}

    def alias(match):
        return zones.setdefault(match[0], "area " + str(len(zones) + 1))

    for ref in sorted(refs, key=lambda r: (index[r]["recorded"], r)):
        d = index[ref]
        text = d["body"].split(" | ", 2)[-1]
        text = re.sub(r"zone-\d+", alias, text)
        text = re.sub(r" INR [0-9.]+", "", text)
        text = " ".join(sorted(text.split(" | ")))
        lines.append(d["source"] + " " + text)
    return (
        PROMPT
        + "\nLedger "
        + ("complete" if packet.complete else "partial")
        + "\n"
        + "\n".join(lines)
        + "\nDecision:"
    )


class Generator:
    """Cache next-token distributions, sample three independent constrained decodes."""

    def __init__(self):
        self.model = LocalReport()
        self.memo = {}

    def compute(self, prompts):
        import torch

        pending = sorted(set(prompts) - self.memo.keys(), key=lambda p: (len(p), p))
        tok = self.model.tokenizer
        ids = [self.model.labels[k] for k in "ABC"]
        for i in range(0, len(pending), 12):
            batch = pending[i : i + 12]
            start = perf_counter()
            inputs = tok(batch, add_special_tokens=False, padding=True, return_tensors="pt")
            length = inputs.attention_mask.sum(1)
            if int(length.max()) + 1 > CAP:
                raise ValueError("Context budget")
            with torch.inference_mode():
                out = self.model.lm.model(**inputs, use_cache=False).last_hidden_state
                scores = self.model.lm.lm_head(out[torch.arange(len(batch)), length - 1])[:, ids]
                prob = (scores.float() / TEMPERATURE).softmax(-1).tolist()
            elapsed = (perf_counter() - start) * 1000 / len(batch)
            for prompt, p, n in zip(batch, prob, length):
                self.memo[prompt] = (p, int(n) + 1, elapsed)


def draft(prob, seed, case):
    return random.Random(digest([seed, case])).choices([1, 0, None], weights=prob)[0]


def critique(selected, complete):
    """Check the candidate from the original speaker and text, independently of extract()."""
    statements = {row["ref"]: (row["source"], row["body"].casefold()) for row in selected}

    def contains(ref, speaker, token):
        author, body = statements.get(ref, ("", ""))
        return author == speaker and token in body

    if contains("I", "issuer", "invoice") and contains(
        "L", "approved_aggregate", "another account"
    ):
        return 1
    if not contains("S", "carrier", "delivery scan"):
        return None
    if contains("M", "merchant", "not shipped"):
        return 1
    if not contains("O", "orders", "order"):
        return None
    zones = [re.findall(r"zone-\d+", statements[r][1]) for r in ("S", "O")]
    if not all(len(z) == 1 for z in zones):
        return None
    if zones[0] != zones[1]:
        return 1
    if (
        complete
        and contains("V", "carrier", "verified receipt")
        and contains("M", "merchant", "show delivery")
    ):
        return 0
    return None


def investigate(packet, arm, k, vectors, engine, seeds, variant="ordinary"):
    # The oracle and held-out labels are unavailable here. The full snapshot is used
    # solely by the mandatory final verifier.
    start = perf_counter()
    refs = rank(packet, arm, k, vectors, noisy=variant == "noisy", rerank=variant == "rerank")
    if variant == "synthetic_selection":
        refs = source_priority(packet, k)
    docs = {d["ref"]: d for d in packet.docs}
    selected = [docs[r] for r in refs]
    facts = extract(selected)
    if variant == "lossy":
        facts.pop("S", None)
    check, links = conclusion(facts, packet.complete, variant != "no_detector")
    verified, expected = conclusion(extract(packet.docs), packet.complete)
    token_count = model_ms = 0
    if arm == "R":
        if not packet.policy or (packet.ledger is None and check == 0):
            check = None
        candidates = [check] * len(seeds)
    else:
        prompt = context(packet, refs)
        engine.compute([prompt])
        prob, token_count, model_ms = engine.memo[prompt]
        candidates = [draft(prob, seed, packet.key) for seed in seeds]
    records = []
    for value in candidates:
        # F applies an independent source critique. It can only suppress an assertion.
        proposal = value
        if arm == "F" and value != critique(selected, packet.complete):
            proposal = None
        supported = check == verified and check is not None and set(links) == set(expected)
        cited = links if proposal == check and supported else []
        final = proposal if cited else None
        records.append(
            dict(
                raw=value,
                pre=proposal,
                final=final,
                refs=cited,
                versions={r: docs[r]["version"] for r in cited},
                wrong=value is not None and (value != check or not supported),
                invalid=proposal is not None and not cited,
            )
        )
    return dict(
        selected=refs,
        retrieved_pair=links if check == 1 else [],
        policy=packet.policy if arm == "R" else None,
        ledger_minor=packet.ledger["unrefunded_minor"] if arm == "R" and packet.ledger else None,
        trials=records,
        quality=quality(packet, refs),
        tokens=token_count,
        calls=int(arm != "R"),
        critic_checks=int(arm == "F"),
        ms=model_ms + (perf_counter() - start) * 1000,
    )


def by_conflict(batch, kinds):
    # Offline scorer only. This mapping never reaches the generator or retriever.
    pairs = {
        "wrong_zone": {"O", "S"},
        "invoice_reuse": {"I", "L"},
        "conflicting_message": {"M", "S"},
    }
    output = {}
    for kind, refs in pairs.items():
        correct = extra = miss = 0
        for result, actual in zip(batch, kinds, strict=True):
            for trial in result["trials"]:
                predicted = trial["final"] == 1 and set(trial["refs"]) == refs
                correct += int(predicted and actual == kind)
                extra += int(predicted and actual != kind)
                miss += int(not predicted and actual == kind)
        output[kind] = prf(correct, extra, miss)
    output["benign_false_alarms"] = sum(
        t["final"] == 1
        for case, kind in zip(batch, kinds)
        if kind in ("normal", "duplicate_notice")
        for t in case["trials"]
    )
    return output


def supported_pairs(row, trial, target, packet, kind):
    """Independent evaluation-only registry. Never trust generator verdict flags."""
    if packet is None or trial["final"] is None or trial["final"] != target:
        return 0, False
    expected = {
        "invoice_reuse": {"I", "L"},
        "wrong_zone": {"O", "S"},
        "conflicting_message": {"M", "S"},
        "normal": {"O", "M", "S", "V"},
        "duplicate_notice": {"O", "M", "S", "V"},
    }.get(kind, set())
    sources = {
        "I": "issuer",
        "L": "approved_aggregate",
        "O": "orders",
        "S": "carrier",
        "V": "carrier",
        "M": "merchant",
    }
    docs = {d["ref"]: d for d in packet.docs}
    refs = trial["refs"]
    valid = set()
    for ref in set(refs) & expected & set(row["selected"]):
        d = docs.get(ref)
        if (
            d
            and d["source"] == sources[ref]
            and d["version"] == trial["versions"].get(ref)
            and re.search(
                {
                    "M": r"not shipped" if kind == "conflicting_message" else r"show delivery",
                    "O": r"zone-\d+",
                    "S": r"zone-\d+",
                    "V": "verified receipt",
                    "L": "invoice appears on another account",
                    "I": "invoice",
                }[ref],
                d["body"],
                re.I,
            )
            and max(d["recorded"], d["occurred"]) <= packet.cutoff
        ):
            valid.add(ref)
    if {"O", "S"} <= valid:
        zones = [re.search(r"zone-\d+", docs[k]["body"], re.I)[0] for k in ("O", "S")]
        if (zones[0] != zones[1]) != (kind == "wrong_zone"):
            valid.difference_update({"O", "S"})
    complete = (
        bool(expected)
        and valid == expected
        and len(refs) == len(expected)
        and set(trial["versions"]) == expected
    )
    return len(valid), complete


def summarize(batch, truth, registry=None):
    checks = []
    for i, (case, target) in enumerate(zip(batch, truth, strict=True)):
        packet, kind = registry[i] if registry else (None, None)
        for trial in case["trials"]:
            checks.append(supported_pairs(case, trial, target, packet, kind))
    rows = [r for case in batch for r in case["trials"]]
    targets = [y for y, case in zip(truth, batch) for _ in case["trials"]]
    proposals = sum(r["pre"] is not None for r in rows)
    final = [r["final"] for r in rows]
    final_count = sum(x is not None for x in final)
    pairs = sum(len(r["refs"]) for r in rows)
    alert = prf(
        sum(v == 1 and y == 1 for v, y in zip(final, targets)),
        sum(v == 1 and y != 1 for v, y in zip(final, targets)),
        sum(v != 1 and y == 1 for v, y in zip(final, targets)),
    )
    result = {k: mean(c["quality"][k] for c in batch) for k in batch[0]["quality"]}
    result.update(
        selective(targets, final),
        cases=len(batch),
        alerts=alert,
        raw_unsupported=sum(r["wrong"] for r in rows),
        raw_assertions=sum(r["raw"] is not None for r in rows),
        raw_unsupported_rate=ratio(
            sum(r["wrong"] for r in rows), sum(r["raw"] is not None for r in rows)
        ),
        pre_assertions=proposals,
        pre_unsupported_rate=ratio(sum(r["invalid"] for r in rows), proposals),
        final_assertions=final_count,
        post_unsupported_rate=ratio(
            sum(r["final"] is not None and not ok for r, (_, ok) in zip(rows, checks, strict=True)),
            final_count,
        ),
        citation_pairs=pairs,
        citation_precision=ratio(sum(n for n, _ in checks), pairs),
        citation_recall=ratio(sum(ok for _, ok in checks), final_count),
        evidence_per_case=mean(len(c["selected"]) for c in batch),
        tokens_per_attempt=mean(c["tokens"] for c in batch),
        model_calls_per_attempt=mean(c["calls"] for c in batch),
        critic_checks_per_attempt=mean(c["critic_checks"] for c in batch),
        external_spend=0,
        failed=0,
        retries=0,
        tokens_per_published_assertion=ratio(
            sum(c["tokens"] * len(c["trials"]) for c in batch), final_count
        ),
        latency_ms=latency([c["ms"] for c in batch]),
    )
    result["stability"] = stability(
        [
            [(-1 if c["trials"][j]["raw"] is None else c["trials"][j]["raw"]) for c in batch]
            for j in range(len(batch[0]["trials"]))
        ]
    )
    return result


def evaluate(packets, ids, partition, truth, embedder, seeds, folder):
    import json

    import numpy as np

    fit_scope("selection", ids["validation"], partition)
    engine = Generator()
    tuning = ids["validation"][:36]
    test = ids["test"]
    best = {}
    trials = {}
    for phase, keys in (("validation", tuning), ("test", test)):
        t = perf_counter()
        for key in keys:
            permitted(packets[key])
        bodies = sorted({d["body"] for key in keys for d in packets[key].docs})
        encoded = np.asarray(embedder.encode([QUERY, *bodies]))
        vectors = dict(zip(bodies, (encoded[1:] @ encoded[0]).tolist()))
        index_seconds = perf_counter() - t
        if phase == "validation":
            for arm in ARMS:
                configs = [4] if arm in "RA" else [3, 4, 5]
                trials[arm] = {
                    k: mean(
                        quality(packets[i], rank(packets[i], arm, k, vectors))["recall"]
                        for i in keys
                    )
                    for k in configs
                }
                best[arm] = max(configs, key=lambda k: (trials[arm][k], -k))
            (folder / "selection.json").write_text(
                json.dumps(
                    dict(
                        best=best,
                        objective="validation evidence recall, ties use lower K",
                        scores=trials,
                    ),
                    indent=2,
                )
            )

    def run(arm, k, variant="ordinary"):
        def select(packet):
            if variant == "synthetic_selection":
                return source_priority(packet, k)
            return rank(
                packet, arm, k, vectors, noisy=variant == "noisy", rerank=variant == "rerank"
            )

        if arm != "R":
            engine.compute([context(packets[i], select(packets[i])) for i in test])
        return [investigate(packets[i], arm, k, vectors, engine, seeds, variant) for i in test]

    result = {"test_index_seconds": index_seconds, "tuning": trials, "selected": best}
    y = [truth[i] for i in test]
    families = [packets[i].family for i in test]
    from simulator.population import rows

    from .population import DATA

    selected_ids = set(test)
    oracle = {
        row["case_id"]: row
        for row in rows(DATA / "answers.jsonl")
        if row["case_id"] in selected_ids
    }
    kinds = [oracle[i]["fault"] for i in test]
    registry = [(packets[i], oracle[i]["fault"]) for i in test]
    with (folder / "drafts.jsonl").open("w") as output:
        for study, settings in [("equal", dict.fromkeys(ARMS, 4)), ("tuned", best)]:
            raw = {}
            for arm, k in settings.items():
                batch = run(arm, k)
                print(study, arm, len(engine.memo), "unique prompts", flush=True)
                raw[arm] = batch
                for key, row in zip(test, batch):
                    output.write(
                        json.dumps({"study": study, "case": digest(key), "arm": arm, **row}) + "\n"
                    )
            output.flush()
            # Score serialized rows against the test-only registry in recorded order.
            persisted = {a: [] for a in raw}
            for line in (folder / "drafts.jsonl").read_text().splitlines():
                saved = json.loads(line)
                if saved["study"] != study:
                    continue
                group = persisted[saved["arm"]]
                if saved["case"] != digest(test[len(group)]):
                    raise ValueError("Case mismatch")
                group.append(saved)
            raw = persisted
            summaries = {a: summarize(r, y, registry) for a, r in raw.items()}
            for name, batch in raw.items():
                summaries[name]["matched_pairs"] = by_conflict(batch, kinds)
                summaries[name]["recall_by_category"] = {
                    kind: mean(
                        r["quality"]["recall"] for r, actual in zip(batch, kinds) if actual == kind
                    )
                    for kind in sorted(set(kinds))
                }
            if any(
                r["ledger_minor"] != oracle[i]["expected_unrefunded"]
                for r, i in zip(raw["R"], test)
            ):
                raise ValueError("Reference ledger mismatch")
            intervals = {}
            for a, b in (("E", "D"), ("E", "C"), ("F", "E"), ("E", "R")):

                def recall(name):
                    return [r["quality"]["recall"] for r in raw[name]]

                def supported(name):
                    return [
                        mean(int(t["final"] is not None) for t in r["trials"]) for r in raw[name]
                    ]

                intervals[a + "-" + b] = {
                    "recall": paired(families, recall(a), recall(b)),
                    "coverage": paired(families, supported(a), supported(b)),
                    "counter_recall": paired(
                        families,
                        *[[r["quality"]["counter_recall"] for r in raw[n]] for n in (a, b)],
                    ),
                    "invalid_per_attempt": paired(
                        families,
                        *[
                            [mean(int(t["invalid"]) for t in r["trials"]) for r in raw[n]]
                            for n in (a, b)
                        ],
                    ),
                }
            result[study] = {"arms": summaries, "paired": intervals}
            if study == "equal":

                def option(a):
                    s = summaries[a]
                    return dict(
                        name=a,
                        coverage=s["coverage"],
                        cost=s["latency_ms"]["p95"],
                        unsupported=s["post_unsupported_rate"] or 0,
                    )

                result["retain"] = choose(option("R"), option("E"), intervals["E-R"]["recall"])
        result["diagnostics"] = {}
        for variant in ("noisy", "lossy", "synthetic_selection", "rerank", "no_detector"):
            batch = run("E", 4, variant)
            result["diagnostics"][variant] = summarize(batch, y, registry)
            result["diagnostics"][variant]["matched_pairs"] = by_conflict(batch, kinds)
        # Isolate dropped joins by comparing a corrupted traversal with the unchanged snapshot.
        paths = [(graph_links(packets[i]), graph_links(packets[i], True)) for i in test]
        result["link_audit"] = {
            "cases": len(paths),
            "path_recall": ratio(sum(len(a & b) for a, b in paths), sum(len(a) for a, b in paths)),
            "wrong_edges": sum(len(b - a) for a, b in paths),
        }
    result["unique_prompts"] = len(engine.memo)
    result["physical_tokens"] = sum(n for _, n, _ in engine.memo.values())
    result["physical_batches_ms"] = sum(ms for _, _, ms in engine.memo.values())
    return result
