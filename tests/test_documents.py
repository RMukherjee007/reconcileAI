"""WP3 observations checked against the source bytes, separate from retrieval ranking."""

import io
import unittest
from dataclasses import replace
from unittest.mock import patch

import pymupdf
from PIL import Image, ImageFilter

from backend.documents import Artifact, extract
from backend.evidence import Evidence
from simulator.reference import jan
from tests.test_finance import GRANT, e, view


def doc(text, ref="D", source="merchant", **kw):
    return Artifact(
        "case",
        ref,
        1,
        jan(2),
        2,
        source,
        text.encode() if isinstance(text, str) else text,
        issuer="shop",
        series="FY26",
        **kw,
    )


def packet(*docs, **kw):
    return Evidence(docs, GRANT, jan(8), 100, **kw)


def render(text, *, locked=False, scan=False):
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=430, height=120)
        page.insert_text((10, 70), text, fontsize=24)
        if scan:
            return page.get_pixmap(dpi=180).tobytes("png")
        if locked:
            return pdf.tobytes(
                encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="test", user_pw="test"
            )
        return pdf.tobytes()


class DocumentCases(unittest.TestCase):
    def test_DOC_01(self):
        buf = io.BytesIO()
        with Image.open(io.BytesIO(render("Invoice A123", scan=True))) as im:
            im.filter(ImageFilter.GaussianBlur(9)).save(buf, "PNG")
        with patch("backend.documents.ocr", return_value="Invoice A123"):
            result = extract(doc(buf.getvalue(), mime="image/png"))
        self.assertIn("clearer_copy", result.requests)
        self.assertTrue(result.claims[0].uncertain)

    def test_DOC_02(self):
        result = extract(doc(render("Invoice secret", locked=True), mime="application/pdf"))
        self.assertEqual(
            (result.status, result.requests, result.claims),
            ("inaccessible", ["authorized_readable_copy"], []),
        )

    def test_DOC_03(self):
        p = packet(doc(b"%PDF-1.7\nbroken", mime="application/pdf"), doc("Txn P INR 5", "ok"))
        self.assertIn(p.files["D"].status, {"parser_failed", "corrupt"})
        self.assertEqual({c.span.ref for c in p.claims}, {"ok"})

    def test_DOC_04(self):
        r = extract(doc("Txn P INR 300", handwritten=True))
        self.assertIn("verify_transcription", r.requests)
        self.assertTrue(r.claims and all(c.uncertain for c in r.claims))

    def test_DOC_05(self):
        a = doc(
            "Parcel नहीं मिला",
            source="customer",
            language="hi-en",
            translation="Parcel not received",
        )
        p = packet(a)
        claim = p.claims[0]
        self.assertTrue(p.verify(claim, [a], GRANT))
        self.assertEqual(
            (claim.span.text, claim.span.translation), ("Parcel नहीं मिला", "Parcel not received")
        )

    def test_DOC_06(self):
        ledger = view(e("T123", "capture", 1_000_000, day=1))
        image = doc(render("Txn T123 INR 10000.00", scan=True), mime="image/png")
        with patch("backend.documents.ocr", return_value="Txn T123 INR 100000.00"):
            p = packet(image, ledger=ledger)
        self.assertEqual(p.conflicts[0]["claim"]["value"], "INR 10000000")
        self.assertTrue(p.conflicts[0]["claim"]["uncertain"])
        self.assertEqual(ledger["legs"][0]["captured"], 1_000_000)
        self.assertIn("ledger_mismatch", p.files["D"].issues)

    def test_DOC_07(self):
        a = doc("Txn A INR 100")
        p = packet(a, replace(a, ref="second", source="customer"))
        self.assertEqual(p.contents, {a.checksum: ["D", "second"]})
        self.assertEqual(p.claims, packet(a).claims)

    def test_DOC_08(self):
        a = doc("Invoice A123\nOrder O4\nINR 100")
        b = replace(a, ref="copy", version=2, data=a.data.replace(b"100", b"190"))
        conflict = packet(a, b).conflicts[0]
        self.assertTrue(conflict["near_duplicate"])
        self.assertEqual(conflict["field"], "amount")
        self.assertEqual([conflict[k]["span"]["version"] for k in ("left", "right")], [1, 2])

    def test_DOC_09(self):
        r = extract(doc(render("Invoice A", scan=True), mime="image/png", suspected_edit=True))
        self.assertIn("original_source", r.requests)
        self.assertIn("authenticity_unverified", r.issues)

    def test_DOC_10(self):
        p = packet(doc("Invoice\nOrder O2\nINR 100"))
        self.assertEqual(
            p.candidates, [{"ref": "D", "match": "O2", "reason": "order", "verified": False}]
        )
        self.assertIn("confirm_order_link", p.files["D"].requests)

    def test_DOC_11(self):
        p = packet(doc("Invoice A Customer B"), customer="A")
        self.assertIn("identity_discrepancy", p.files["D"].issues)
        self.assertFalse(any(e.relation == "customer" for e in p.graph().edges.values()))

    def test_DOC_12(self):
        a, b = doc("Txn P settled"), doc("Txn P failed", "B")
        p = packet(a, b)
        self.assertEqual({p.conflicts[0][k]["span"]["ref"] for k in ("left", "right")}, {"D", "B"})
        self.assertTrue(all(p.verify(c, [a, b], GRANT) for c in p.claims))

    def test_DOC_13(self):
        a = doc("Invoice X INR 2")
        p = packet(a, replace(a, issuer="other", ref="B", data=b"Invoice X INR 3"))
        self.assertEqual(len({c.value for c in p.claims if c.kind == "invoice"}), 2)
        self.assertFalse(p.conflicts)

    def test_DOC_14(self):
        a = doc("Txn A INR 20.00 Txn B USD 10.25")
        p = packet(a)
        amounts = [(c.subject, c.value, c.span.text) for c in p.claims if c.kind == "amount"]
        self.assertEqual(amounts, [("A", "INR 2000", "INR 20.00"), ("B", "USD 1025", "USD 10.25")])

    def test_DOC_15(self):
        p = packet(doc("Txn missing"), ledger=view())
        self.assertEqual(p.unresolved, [{"ref": "D", "transaction": "missing"}])
        self.assertIn("match_transaction", p.files["D"].requests)

    def test_DOC_16(self):
        ledger = view(
            e("T1", "capture", 400, source="processor"),
            e("hp", "coverage", day=8, state="complete", source="processor"),
        )
        p = packet(doc("Txn T1 INR 5"), ledger=ledger)
        pair = p.conflicts[0]
        self.assertEqual(
            (pair["ledger"]["source"], pair["ledger"]["value"]), ("processor", "INR 400")
        )
        self.assertEqual(
            (pair["claim"]["span"]["source"], pair["claim"]["value"]), ("merchant", "INR 500")
        )

    def test_DOC_17(self):
        p = packet(doc(""))
        self.assertEqual((p.files["D"].status, p.claims, p.graph().nodes), ("empty", [], set()))

    def test_DOC_18(self):
        r = extract(doc("Summer sale. Shop now!"))
        self.assertEqual((r.status, r.claims, r.issues), ("irrelevant", [], ["irrelevant"]))

    def test_DOC_19(self):
        a = doc("Invoice P")
        b = replace(a, version=2, sequence=3, recorded=jan(3), withdrawn=True, data=b"")
        old, new = packet(a), packet(b, a)
        self.assertEqual(old.invalidated(new), ["D"])
        self.assertFalse(old.verify(old.claims[0], [a, b], GRANT))
        self.assertFalse(new.claims)

    def test_DOC_20(self):
        r = extract(doc("Invoice A Page 1 of 2 INR 100"))
        self.assertIn("missing_pages", r.issues)
        self.assertTrue(next(c for c in r.claims if c.kind == "amount").uncertain)

    def test_DOC_21(self):
        heading = "Line Item Amount\n"
        r = extract(
            doc(heading + "Line L1 INR 100\f" + heading + "Line L1 INR 100\nLine L2 INR 300")
        )
        self.assertEqual([(c.subject, c.span.page) for c in r.claims], [("L1", 1), ("L2", 2)])

    def test_DOC_22(self):
        a = doc("Txn A EUR 1,200")
        r = extract(a)
        self.assertIn("confirm_locale", r.requests)
        self.assertFalse(any(c.kind == "amount" for c in r.claims))
        self.assertEqual(extract(replace(a, locale="en_US")).claims[-1].value, "EUR 120000")
        self.assertEqual(extract(replace(a, locale="de_DE")).claims[-1].value, "EUR 120")

    def test_DOC_23(self):
        a = doc("Invoice A")
        p = packet(a)
        self.assertFalse(p.verify(p.claims[0], [replace(a, data=b"Invoice B")], GRANT))
        self.assertEqual(p.reextract, {"D"})

    def test_DOC_24(self):
        a = doc("Item never arrived", source="customer")
        b = doc("> Item never arrived", "quoted", original_sender="customer")
        p = packet(a, b)
        self.assertEqual(p.claims, packet(a).claims)
        self.assertEqual({c.span.source for c in p.files["quoted"].claims}, {"customer"})

    def test_DOC_25(self):
        r = extract(doc(b"Invoice X", mime="audio/wav"))
        self.assertEqual((r.status, r.claims), ("unsupported", []))

    def test_selectable_pdf_and_native_ocr(self):
        for scan, method, mime in [(False, "pdf", "application/pdf"), (True, "ocr", "image/png")]:
            a = doc(render("Invoice A123 INR 1000.00", scan=scan), mime=mime)
            p = packet(a)
            self.assertIn(("INR 100000", method), [(c.value, c.span.method) for c in p.claims])
            self.assertTrue(all(p.verify(c, [a], GRANT) for c in p.claims))

    def test_dates_keep_original_offsets(self):
        p = packet(doc("Order A 2026-01-02T04:30:00+05:30"))
        c = next(c for c in p.claims if c.kind == "date")
        self.assertEqual(
            (c.value, c.span.text), ("2026-01-01T23:00:00+00:00", "2026-01-02T04:30:00+05:30")
        )

    def test_reversed_receipt_fields(self):
        a = doc(
            "issuer | 2026-01-03 | X-9 | Invoice\nledger | 2026-01-03 | T7 | Settled Capture INR 10.00"
        )
        claims = extract(a).claims
        self.assertEqual(
            [(c.kind, c.span.text) for c in claims if c.kind in {"transaction", "invoice"}],
            [("invoice", "X-9"), ("transaction", "T7")],
        )
        self.assertEqual(next(c.subject for c in claims if c.kind == "amount"), "T7")

    def test_review_demo(self):
        from simulator.evidence import example

        demo = example()
        self.assertEqual(demo["changed_fields"], {"receipt": ["amount"], "copy": ["removed"]})
        self.assertEqual(demo["unrefunded_minor"], 3500000)
        self.assertFalse(demo["remaining_conflicts"])
        self.assertEqual(demo["graph_sources"], ["CB", "P", "R", "R2", "V"])

    def test_permissions_and_revisions(self):
        a = doc("Txn X INR 14")
        future = replace(a, version=2, recorded=jan(10), sequence=9, data=b"Txn X INR 24")
        self.assertEqual(packet(a, future).active, {"D": a})
        self.assertFalse(packet(a, replace(future, withdrawn=True, data=b"")).active)
        with self.assertRaises(ValueError):
            packet(a, replace(a, data=b"Txn Y"))
        with self.assertRaises(PermissionError):
            Evidence([a], replace(GRANT, revoked=True), jan(8), 100)

    def test_reject_unusable_input(self):
        self.assertEqual(extract(doc(b"%PDF-1.4")).status, "mime_mismatch")
        self.assertEqual(extract(doc("\f" * 33)).status, "oversize")
        self.assertEqual(extract(doc("Txn P 2026-01-01T10:00:00")).requests, ["confirm_timezone"])

    def test_similar_transactions_with_different_keys(self):
        a = doc("Invoice A1\nOrder test-1234\nTxn T1 INR 100")
        b = doc("Invoice A1\nOrder test-1234\nTxn T2 INR 110", "second")
        self.assertFalse(packet(a, b).conflicts)
