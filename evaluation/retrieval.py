"""Pre-labelled retrieval experiment. Only the evaluator sees expected relevance."""

import json
from dataclasses import replace
from math import log2
from pathlib import Path

from backend.retrieval import MODES, Search
from simulator.population import checksum
from simulator.retrieval import INPUT, frozen

PARAPHRASES = INPUT.with_name("retrieval-paraphrases-v1.json")
LABELS = Path(__file__).with_name("relevance-v1.json")


def score(found, expected, k):
    wanted = set(expected["required"])
    counter = set(expected["counter"])
    ranks = [i for i, r in enumerate(found, 1) if r in wanted]
    ideal = sum(1 / log2(i + 1) for i in range(1, min(k, len(wanted)) + 1))
    return {
        "recall": len(wanted.intersection(found)) / len(wanted),
        "counter_recall": len(counter.intersection(found)) / len(counter),
        "rr": 1 / ranks[0] if ranks else 0,
        "ndcg": sum(1 / log2(i + 1) for i in ranks) / ideal,
    }


def benchmark(index=None):
    packet, graph, queries, k = frozen()
    if index:
        index.rebuild(packet)
    engine = Search(packet, graph, index)
    expected = json.loads(LABELS.read_text())
    if set(queries) != set(expected):
        raise ValueError("fixture mismatch")
    variants = json.loads(PARAPHRASES.read_text())
    if set(variants) != set(queries):
        raise ValueError("paraphrase mismatch")
    result = {
        "paraphrases": checksum(PARAPHRASES),
        "input": checksum(INPUT),
        "labels": checksum(LABELS),
        "k": k,
        "snapshot": packet.version,
        "modes": {},
    }
    allowed = {f"{a.ref}@{a.version}" for a in packet.active.values()}
    for mode in MODES if index else ("rules", "keyword", "graph"):
        cases = {}
        variants_by_name = {
            **queries,
            **{name + "-plain": replace(q, text=variants[name]) for name, q in queries.items()},
        }
        for name, query in variants_by_name.items():
            run = engine.run(query, mode=mode, k=k)
            spans = [h["claim"]["span"] for h in run["hits"]]
            found = [f"{s['ref']}@{s['version']}" for s in spans]
            if not set(found) <= allowed or len({s["checksum"] for s in spans}) != len(spans):
                raise ValueError("invalid retrieval")
            cases[name] = {
                "hits": found,
                "trace": run["trace"],
                "metrics": score(found, expected[name.removesuffix("-plain")], k),
            }
        summary = {
            key: sum(row["metrics"][key] for row in cases.values()) / len(cases)
            for key in ("recall", "counter_recall", "rr", "ndcg")
        }
        result["modes"][mode] = {"summary": summary, "queries": cases}
    return result


def full_benchmark():
    from qdrant_client import QdrantClient

    from backend.projections import Index, MiniLM

    client = QdrantClient(":memory:")
    try:
        return benchmark(Index(MiniLM(), client))
    finally:
        client.close()
