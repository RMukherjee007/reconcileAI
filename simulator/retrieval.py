"""Frozen observable retrieval inputs. Expected sources live outside this module."""

import json
from pathlib import Path

from backend.documents import Artifact
from backend.entities import Edge, node
from backend.evidence import Evidence
from backend.retrieval import Query
from backend.temporal import Grant

from .reference import jan

INPUT = Path(__file__).resolve().parents[1] / "examples/retrieval-v1.json"


def frozen():
    raw = json.loads(INPUT.read_text())
    case = "retrieval"
    documents = []
    edges = []
    declared = set()
    for sequence, (ref, version, day, source, text, relation, key) in enumerate(raw["records"], 1):
        documents.append(
            Artifact(
                case,
                ref,
                version,
                jan(day),
                sequence,
                source,
                text.encode(),
                issuer="shop",
                series="2026",
            )
        )
        start = node("object", key)
        declared.add(start)
        edges.append(
            Edge(
                case,
                "bound/" + ref,
                version,
                sequence,
                jan(day),
                start,
                relation,
                node("artifact", ref, str(version)),
                ref,
                jan(day),
            )
        )
    packet = Evidence(documents, Grant("reviewer", case), jan(raw["cutoff"]), raw["mark"])
    graph = packet.graph(edges, declared=declared)
    queries = {
        name: Query(text, key, tuple(kinds), node("object", key), route)
        for name, key, text, kinds, route in raw["queries"]
    }
    return packet, graph, queries, raw["k"]
