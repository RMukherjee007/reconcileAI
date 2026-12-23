"""Fixed permitted target and forbidden decoy for each WP3 traversal."""

from backend.entities import Edge, Graph
from backend.temporal import Grant
from simulator.reference import jan

PATHS = {
    "payment": ["disputes", "paid_by"],
    "refund": ["payment", "refund", "reversal"],
    "invoice": ["invoice", "reuse"],
    "shipment": ["line", "shipped", "delivery", "source"],
    "replacement": ["replaces", "replaces", "line", "shipped", "delivery"],
    "cross_case": ["disputes", "paid_by", "invoice", "reuse"],
}


def measure():
    report = {}
    for template, route in PATHS.items():
        nodes = [f"local-{i}" for i in range(len(route) + 1)]
        links = [
            Edge("case", str(i), 1, i + 1, jan(1), nodes[i], rel, nodes[i + 1], "proof", jan(1))
            for i, rel in enumerate(route)
        ]
        decoy = Edge(
            "foreign", "private", 1, 1, jan(1), nodes[0], route[0], "foreign", "secret", jan(1)
        )
        graph = Graph(
            [*nodes, "foreign"], [*links, decoy], Grant("reviewer", "case", True), jan(8), 100
        )
        report[template] = {}
        for arm, depth in (("two_hop", 2), ("template", None)):
            result = graph.walk(nodes[0], template, depth=depth)
            if "secret" in result["sources"] or "foreign" in result["nodes"]:
                raise ValueError("out-of-scope traversal")
            report[template][arm] = {k: result[k] for k in ("depth", "elapsed_ms", "truncated")}
            report[template][arm]["recall"] = int(nodes[-1] in result["nodes"])
    return report
