"""Check every ENT fixture against its expected visible associations and dependencies."""

import unittest
from dataclasses import replace

from backend.entities import (
    Edge,
    Graph,
    Identity,
    Use,
    invoice,
    node,
    overlap,
    purchaser,
    resolve,
    tracking,
)
from evaluation.paths import measure
from simulator.reference import jan
from tests.test_documents import packet
from tests.test_finance import GRANT, P, R, view


def edge(start, relation, end, ref="link", **kw):
    return replace(
        Edge("case", ref, 1, 2, jan(2), start, relation, end, "proof-" + ref, jan(1)), **kw
    )


def graph(*links, day=8, mark=100, grant=GRANT):
    nodes = {n for e in links for n in (e.start, e.end)}
    return Graph(nodes, links, grant, jan(day), mark)


class EntityCases(unittest.TestCase):
    def shared(self, field):
        attr = {field: "shared"}
        profiles = [Identity(account, attr, jan(1)) for account in ("a", "b")]
        result = resolve(attr, profiles, jan(2))
        self.assertIsNone(result["actor"])
        self.assertEqual(
            [(m["account"], m["basis"]) for m in result["candidates"]],
            [("a", [field]), ("b", [field])],
        )
        with self.assertRaises(ValueError):
            edge("a", field, "b")

    def test_ENT_01(self):
        self.shared("address")

    def test_ENT_02(self):
        self.shared("instrument")

    def test_ENT_03(self):
        old = Identity("a", {"phone": "old"}, jan(1), jan(3))
        new = Identity("a", {"phone": "new"}, jan(3))
        self.assertTrue(resolve(old.attributes, [old, new], jan(2))["candidates"])
        self.assertFalse(resolve(old.attributes, [old, new], jan(3))["candidates"])
        self.assertTrue(resolve(new.attributes, [old, new], jan(3))["candidates"])

    def test_ENT_04(self):
        self.shared("name")
        att = {"name": "sam", "verified_id": "ID-1"}
        other = Identity("b", {"name": "sam"}, jan(1))
        self.assertEqual(resolve(att, [other, Identity("a", att, jan(1))], jan(2))["actor"], "a")

    def test_ENT_05(self):
        g = graph(
            edge("s1", "owned_by", "m", "p"),
            edge("s2", "owned_by", "m", "q"),
            edge("o1", "store", "s1", "a"),
            edge("o2", "store", "s2", "b"),
        )
        self.assertEqual([g.adj[s][0].end for s in ("s1", "s2")], ["m", "m"])
        self.assertEqual([g.adj[o][0].end for o in ("o1", "o2")], ["s1", "s2"])

    def test_ENT_06(self):
        a = invoice("a", "2026", "1")
        self.assertNotEqual(a, invoice("b", "2026", "1"))
        self.assertNotEqual(a, invoice("a", "2027", "1"))
        with self.assertRaises(ValueError):
            invoice("", "2026", "1")
        self.assertIsNone(
            overlap(
                [
                    Use("case", a, "i", jan(1), 1),
                    Use("other", invoice("b", "2026", "1"), "i", jan(2), 2),
                ],
                a,
                GRANT,
                jan(3),
                3,
            )
        )

    def test_ENT_07(self):
        g = graph(edge("o", "purchaser", "a", "buyer"), edge("o", "recipient", "b", "gift"))
        self.assertEqual(
            {e.relation: e.end for e in g.adj["o"]}, {"purchaser": "a", "recipient": "b"}
        )

    def test_ENT_08(self):
        self.shared("device")

    def test_ENT_09(self):
        identity = Identity("a", {"verified_id": "A"}, jan(2), compromised=True)
        r = resolve(identity.attributes, [identity], jan(3))
        self.assertIsNone(r["actor"])
        self.assertTrue(r["candidates"][0]["compromised"])

    def test_ENT_10(self):
        self.assertNotEqual(purchaser(None, "a"), purchaser(None, "b"))
        self.assertEqual(purchaser("c", "a"), purchaser("c", "b"))

    def test_ENT_11(self):
        g = graph(edge("o1", "invoice", "i", "a"), edge("o2", "invoice", "i", "b"))
        self.assertEqual({e.start for e in g.edges.values() if e.end == "i"}, {"o1", "o2"})

    def test_ENT_12(self):
        g = graph(
            edge("o", "line", "sku", "a"),
            edge("sku", "shipped", "s1", "b"),
            edge("sku", "shipped", "s2", "c", quantity=2),
        )
        hits = g.walk("o", "shipment")
        self.assertEqual(
            [(g.edges[r].end, g.edges[r].quantity) for r in hits["refs"][1:]],
            [("s1", 1), ("s2", 2)],
        )

    def test_ENT_13(self):
        g = graph(edge("new", "replaces", "old"))
        self.assertIn("old", g.walk("new", "replacement")["nodes"])
        self.assertEqual(g.walk("new", "payment")["refs"], [])

    def test_ENT_14(self):
        g = graph(
            edge("d1", "disputes", "l1", "a"),
            edge("d2", "disputes", "l2", "b"),
            edge("order", "line", "l1", "c"),
            edge("order", "line", "l2", "d"),
        )
        self.assertEqual(
            [(x.start, x.end) for x in g.edges.values() if x.relation == "disputes"],
            [("d1", "l1"), ("d2", "l2")],
        )

    def test_ENT_15(self):
        old = edge("order", "paid_by", "wrong")
        fixed = replace(old, version=2, sequence=9, recorded=jan(4), end="right")
        before, after = graph(old, fixed, mark=8), graph(fixed, old)
        self.assertIn("wrong", before.walk("order", "payment")["nodes"])
        self.assertEqual(after.walk("order", "payment")["nodes"], ["order", "right"])
        self.assertEqual(before.invalidated(after, ["link"]), ["link"])

    def test_ENT_16(self):
        links = [edge("hub", "paid_by", str(i), str(i)) for i in range(90)]
        other = edge("hub", "paid_by", "private", "0a", case="foreign")
        g = graph(*links, other, edge("hub", "customer", "unrelated", "0b"))
        r = g.walk("hub", "payment", neighbors=200)
        self.assertTrue(r["truncated"])
        self.assertEqual(len(r["refs"]), 50)
        self.assertFalse({"private", "unrelated"} & set(r["nodes"]))
        self.assertEqual(len(g.walk("hub", "payment", budget=4)["nodes"]), 4)
        self.assertTrue(g.walk("hub", "payment", seconds=0)["truncated"])

    def test_ENT_17(self):
        key = invoice("a", "b", "c")
        uses = [Use("case", key, "local", jan(1), 1), Use("other", key, "secret", jan(2), 2)]
        self.assertEqual(overlap(uses, key, GRANT, jan(3), 3), {"source": "local", "overlap": True})
        denied = replace(GRANT, allow_overlap=False)
        self.assertIsNone(overlap(uses, key, denied, jan(3), 3))
        g = graph(edge("i", "reuse", "signal"), grant=denied)
        self.assertFalse(g.nodes)
        with self.assertRaises(PermissionError):
            g.walk("i", "cross_case")

    def test_ENT_18(self):
        self.assertEqual(
            len({tracking("A", "x", "Q1"), tracking("B", "x", "Q1"), tracking("A", "x", "Q2")}), 3
        )

    def test_ENT_19(self):
        profiles = [
            Identity("a", {"phone": "1"}, jan(1), jan(3)),
            Identity("b", {"phone": "1"}, jan(3)),
        ]
        for day, expected in ((2, "a"), (3, "b")):
            r = resolve({"phone": "1"}, profiles, jan(day))
            self.assertEqual([c["account"] for c in r["candidates"]], [expected])
            self.assertIsNone(r["actor"])

    def test_ENT_20(self):
        a = Identity("a", {"verified_id": "collision"}, jan(1))
        r = resolve(a.attributes, [a, replace(a, account="b")], jan(2))
        self.assertEqual(
            (r["actor"], r["request"], len(r["candidates"])), (None, "disambiguate", 2)
        )

    def test_ENT_21(self):
        g = graph(
            edge("o", "line", "a", "a"),
            edge("o", "line", "b", "b"),
            edge("a", "shipped", "same", "c", source="doc"),
            edge("b", "shipped", "same", "d", source="doc"),
        )
        r = g.walk("o", "shipment")
        self.assertEqual(len(r["refs"]), 4)
        self.assertEqual(r["sources"].count("doc"), 1)

    def test_ENT_22(self):
        r = graph(edge("a", "replaces", "b", "1"), edge("b", "replaces", "a", "2")).walk(
            "a", "replacement"
        )
        self.assertTrue(r["cycle"])
        self.assertEqual(r["nodes"], ["a", "b"])

    def test_ENT_23(self):
        g = Graph({"order"}, [edge("order", "paid_by", "missing")], GRANT, jan(2), 2)
        self.assertFalse(g.edges)
        self.assertEqual(g.repairs, [{"ref": "link", "reason": "missing_endpoint"}])

    def test_ENT_24(self):
        a = edge("o", "paid_by", "p", verified=False)
        b = replace(a, version=2, recorded=jan(4), verified=True)
        prior = graph(a, b, day=3)
        self.assertFalse(prior.edges["link"].verified)
        self.assertFalse(prior.walk("o", "payment")["refs"])
        self.assertEqual(graph(a, b, day=4).walk("o", "payment")["refs"], ["link"])

    def test_ENT_25(self):
        a = Use("case", "key", "local", jan(1), 1)
        b = Use("another", "key", "secret", jan(5), 8)
        self.assertIsNone(overlap([a, b], "key", GRANT, jan(4), 8))
        self.assertIsNone(overlap([a, b], "key", GRANT, jan(5), 7))
        self.assertTrue(overlap([a, b], "key", GRANT, jan(5), 8))
        self.assertIsNone(
            overlap([a, b, replace(b, withdrawn=True, sequence=9)], "key", GRANT, jan(5), 9)
        )

    def test_path_recall(self):
        r = measure()
        self.assertEqual(sum(x["two_hop"]["recall"] for x in r.values()), 2)
        self.assertEqual(sum(x["template"]["recall"] for x in r.values()), 6)

    def test_ledger_projection(self):
        g = packet(ledger=view(P, R)).graph()
        self.assertEqual(g.walk(node("dispute", "case"), "refund")["sources"], ["P", "R"])
