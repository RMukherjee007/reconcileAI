import unittest
from dataclasses import replace

from backend.lifecycle import Event, MissingHistory, Object, replay
from backend.runtime import run
from backend.temporal import Grant
from simulator.reference import generate, jan, render


def chain(*specs):
    events = []
    for item, kind, parent, steps in specs:
        for state, amount in steps:
            pos = len(events) + 1
            events.append(Event(f"event-{pos}", pos, item, kind, state, amount, parent))
    return events


AUTH = ("A", Object.AUTH, None, [("created", 100), ("authorized", 100)])
CAP = (
    "C",
    Object.CAPTURE,
    "A",
    [("created", 80), ("captured", 80), ("partial", 30), ("settled", 50)],
)
REF = ("R", Object.REFUND, "C", [("requested", 25), ("pending", 25), ("settled", 25)])


class LifecycleTests(unittest.TestCase):
    def test_chain_replays_by_position_once(self):
        events = chain(AUTH, CAP, REF)
        book = replay(events[::-1] + [events[-1]])
        self.assertEqual(book["A"].used, 80)
        self.assertEqual(book["C"].booked, 80)
        self.assertEqual(book["C"].used, 25)
        self.assertEqual(book["R"].booked, 25)

    def test_refund_reversal_restores_available_principal(self):
        events = chain(
            AUTH,
            CAP,
            REF,
            ("RR", Object.REFUND_REVERSAL, "R", [("pending", 5), ("settled", 5)]),
            ("CR", Object.CAPTURE_REVERSAL, "C", [("pending", 60), ("settled", 60)]),
        )
        self.assertEqual(replay(events)["C"].used, 80)
        with self.assertRaises(ValueError):
            replay(
                events
                + [
                    Event("r", 14, "r2", Object.REFUND_REVERSAL, "pending", 21, "R"),
                    Event("s", 15, "r2", Object.REFUND_REVERSAL, "settled", 21, "R"),
                ]
            )

    def test_ill_formed_chains(self):
        for invalid in [
            chain(AUTH, ("C", Object.CAPTURE, "A", [("created", 101), ("captured", 101)])),
            chain(AUTH, CAP, ("F", Object.REFUND, "C", [("settled", 50)])),
            chain(AUTH, CAP, REF, ("R", Object.REFUND, "C", [("failed", 25)])),
            chain(
                AUTH,
                CAP,
                REF,
                ("X", Object.CAPTURE_REVERSAL, "C", [("pending", 60), ("settled", 60)]),
            ),
            chain(AUTH, CAP, ("F", Object.REFUND, "A", [("requested", 1)])),
            chain(
                AUTH,
                ("C", Object.CAPTURE, "A", [("created", 50), ("captured", 50), ("settled", 60)]),
            ),
            chain(AUTH, ("A", Object.AUTH, None, [("expired", 100)]), CAP),
            chain(AUTH, CAP, ("C", Object.CAPTURE, "A", [("voided", 80)])),
        ]:
            with self.subTest(chain=invalid), self.assertRaises(ValueError):
                replay(invalid)

    def test_missing_parent_and_collision(self):
        events = chain(AUTH, CAP)
        with self.assertRaises(MissingHistory):
            replay(events[1:])
        with self.assertRaises(MissingHistory):
            replay(chain(CAP))
        with self.assertRaises(ValueError):
            replay([*events, replace(events[-1], amount=90)])

    def test_nonfinancial_review(self):
        book = replay(
            chain(
                AUTH,
                CAP,
                ("CB", Object.CHARGEBACK, "C", [("open", 45), ("under_review", 45), ("lost", 45)]),
                (
                    "D",
                    Object.DISPUTE,
                    None,
                    [
                        (s, 0)
                        for s in (
                            "open",
                            "investigating",
                            "awaiting_evidence",
                            "investigating",
                            "human_review",
                            "closed",
                        )
                    ],
                ),
            )
        )
        self.assertEqual(book["D"].state, "closed")
        self.assertEqual(book["C"].used, 0)

    def test_missing_or_ambiguous_authority(self):
        world = generate("MIX-01")
        grant = Grant("reviewer", world.case_id)
        rows = tuple(r for r in render(world) if r.ref != "M1")
        self.assertIn("merchant_response", run(rows, world.case_id, jan(8), 100, grant)["requests"])
        second = replace(rows[0], ref="O2", value="other-place")
        packet = run(rows + (second,), world.case_id, jan(8), 100, grant)
        self.assertEqual(packet["disposition"], "withhold")

    def test_policy_trigger_and_category(self):
        world = generate("MIX-45")
        for ref, patch, action in (
            ("O1", {"occurred": jan(1).replace(year=2025)}, "escalate"),
            ("C1", {"value": "unrecognized"}, "withhold"),
        ):
            rows = tuple(replace(r, **patch) if r.ref == ref else r for r in render(world))
            self.assertEqual(
                run(rows, world.case_id, jan(8), 100, Grant("reviewer", world.case_id))[
                    "disposition"
                ],
                action,
            )
