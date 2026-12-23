"""Inert, bounded document ingestion. Offsets are Unicode indices in one extracted page."""

import hashlib
import io
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from .domain import require_aware
from .events import SCALE
from .temporal import Grant

TESSDATA = Path(__file__).resolve().parents[1] / ".local-services"
MAX_BYTES, MAX_PAGES, MAX_PIXELS = 8_000_000, 32, 12_000_000
TYPES = {"text/plain", "application/pdf", "image/png", "image/jpeg"}


@dataclass(frozen=True)
class Artifact:
    case: str
    ref: str
    version: int
    recorded: datetime
    sequence: int
    source: str
    data: bytes
    mime: str = "text/plain"
    issuer: str = ""
    series: str = ""
    locale: str = ""
    language: str = "en"
    translation: str = ""
    handwritten: bool = False
    suspected_edit: bool = False
    withdrawn: bool = False
    expected_pages: int = 0
    original_sender: str = ""

    def __post_init__(self):
        require_aware(self.recorded)
        if not all((self.case, self.ref, self.source)) or min(self.version, self.sequence) < 1:
            raise ValueError("invalid submission")
        if self.withdrawn and self.data:
            raise ValueError("withdrawal must be a tombstone")

    @property
    def checksum(self):
        return hashlib.sha256(self.data).hexdigest()


@dataclass(frozen=True)
class Span:
    case: str
    ref: str
    version: int
    checksum: str
    page: int
    start: int
    end: int
    text: str
    method: str
    source: str
    language: str
    translation: str = ""


@dataclass(frozen=True)
class Claim:
    kind: str
    value: str
    span: Span
    subject: str = ""
    uncertain: bool = False


@dataclass
class Extraction:
    artifact: Artifact
    status: str = "ok"
    pages: list[str] = field(default_factory=list)
    methods: list[str] = field(default_factory=list)
    claims: list[Claim] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)
    requests: list[str] = field(default_factory=list)

    def flag(self, issue, request=""):
        if issue not in self.issues:
            self.issues.append(issue)
        if request and request not in self.requests:
            self.requests.append(request)

    def stop(self, status, request=""):
        self.status = status
        self.flag(status, request)
        self.claims.clear()
        return self


def authorized(grant: Grant, case: str):
    if grant.revoked or grant.role != "reviewer" or grant.case_id != case:
        raise PermissionError("Evidence access denied")


def visible(artifacts, grant, cutoff, mark):
    require_aware(cutoff)
    authorized(grant, grant.case_id)
    if type(mark) is not int or mark < 0:
        raise ValueError("invalid watermark")
    withdrawn = {}
    latest = {}
    versions = {}
    for doc in artifacts:
        if doc.case != grant.case_id:
            continue
        if doc.withdrawn:
            withdrawn[doc.ref] = max(doc.version, withdrawn.get(doc.ref, 0))
        if doc.recorded > cutoff or doc.sequence > mark:
            continue
        if versions.setdefault((doc.ref, doc.version), doc) != doc:
            raise ValueError("immutable artifact version conflict")
        if doc.ref not in latest or doc.version > latest[doc.ref].version:
            latest[doc.ref] = doc
    return {k: d for k, d in sorted(latest.items()) if d.version > withdrawn.get(k, 0)}


def ocr(pix):
    import pymupdf

    if not (TESSDATA / "eng.traineddata").is_file():
        raise RuntimeError("Missing local OCR language pack")
    with pymupdf.open("pdf", pix.pdfocr_tobytes(language="eng", tessdata=str(TESSDATA))) as doc:
        return doc[0].get_text()


def read_pages(out):
    a = out.artifact
    if len(a.data) > MAX_BYTES:
        return out.stop("oversize")
    if a.mime not in TYPES:
        return out.stop("unsupported")
    if not a.data:
        return out.stop("empty")
    if a.mime == "text/plain":
        if a.data.startswith((b"%PDF-", b"\x89PNG", b"\xff\xd8")) or b"\0" in a.data:
            return out.stop("mime_mismatch")
        if a.data.count(b"\f") >= MAX_PAGES:
            return out.stop("oversize")
        out.pages.extend(a.data.decode("utf-8-sig").split("\f"))
        out.methods.extend(["text"] * len(out.pages))
    else:
        import pymupdf

        if a.mime == "application/pdf":
            if not a.data.startswith(b"%PDF-"):
                return out.stop("corrupt", "readable_original")
            with pymupdf.open("pdf", a.data) as doc:
                if doc.needs_pass:
                    return out.stop("inaccessible", "authorized_readable_copy")
                if len(doc) > MAX_PAGES:
                    return out.stop("oversize")
                if doc.is_repaired:
                    out.flag("repaired_pdf", "complete_original")
                for page in doc:
                    text = page.get_text()
                    method = "pdf"
                    if not text.strip() and page.get_images():
                        if page.rect.get_area() * (180 / 72) ** 2 > MAX_PIXELS:
                            return out.stop("oversize")
                        text = ocr(page.get_pixmap(dpi=180, colorspace=pymupdf.csRGB, alpha=False))
                        method = "ocr"
                    out.pages.append(text)
                    out.methods.append(method)
        else:
            from PIL import Image, ImageFilter, ImageStat

            with Image.open(io.BytesIO(a.data)) as image:
                if image.width * image.height > MAX_PIXELS:
                    return out.stop("oversize")
                if Image.MIME[image.format] != a.mime:
                    return out.stop("mime_mismatch")
                rgb = image.convert("RGB")
                gray = rgb.convert("L")
                if (
                    min(gray.size) < 80
                    or ImageStat.Stat(
                        gray.filter(ImageFilter.FIND_EDGES).crop(
                            (1, 1, gray.width - 1, gray.height - 1)
                        )
                    ).var[0]
                    < 180
                ):
                    out.flag("low_clarity", "clearer_copy")
                pix = pymupdf.Pixmap(pymupdf.csRGB, rgb.width, rgb.height, rgb.tobytes(), False)
                out.pages.append(ocr(pix))
                out.methods.append("ocr")
    if len(out.pages) > MAX_PAGES or sum(map(len, out.pages)) > 500_000:
        return out.stop("oversize")
    if not any(page.strip() for page in out.pages):
        return out.stop("unreadable", "clearer_copy") if "ocr" in out.methods else out.stop("empty")
    return out


def amount_minor(raw, currency, locale):
    # A single separator followed by three digits is ambiguous without a locale.
    if locale in ("de", "de_DE", "fr", "fr_FR"):
        if not re.fullmatch(r"(?:\d+|\d{1,3}(?:\.\d{3})+)(?:,\d+)?", raw):
            return None
        raw = raw.replace(".", "").replace(",", ".")
    elif locale in ("en", "en_US", "en_IN"):
        if not re.fullmatch(r"(?:\d+|\d{1,3}(?:,\d{2,3})*,\d{3})(?:\.\d+)?", raw):
            return None
        raw = raw.replace(",", "")
    elif re.fullmatch(r"\d{1,3}(?:,\d{3})+\.\d{2}", raw):
        raw = raw.replace(",", "")
    elif "," in raw or re.search(r"\.\d{3}$", raw):
        return None
    if len(raw) > 22 or not re.fullmatch(r"\d+(?:\.\d+)?", raw):
        return None
    number = Decimal(raw).scaleb(SCALE[currency])
    if number != number.to_integral_value():
        return None
    return int(number)


ID = r"([A-Za-z0-9](?:[A-Za-z0-9_./-]*[A-Za-z0-9])?)"
TX = re.compile(
    r"\b(?:txn|transaction|settled capture|settled refund)(?:\s+id)?[\s:#-]+" + ID, re.I
)
FIELDS = {
    "invoice": re.compile(r"\binvoice(?:\s+(?:no\.?|number))?[\s:#-]+" + ID, re.I),
    "customer": re.compile(r"\bcustomer(?:\s+id)?[\s:#-]+" + ID, re.I),
    "order": re.compile(r"\border(?:\s+id)?[\s:#-]+" + ID, re.I),
    "date": re.compile(r"\b(\d{4}-\d\d-\d\d(?:T[\d:+-]+Z?)?)\b"),
    "zone": re.compile(r"\b(zone-\d+)\b", re.I),
    "serial": re.compile(r"\bserial(?:\s+(?:no\.?|number))?[\s:#-]+" + ID, re.I),
    "tracking": re.compile(r"\btracking[\s:#-]+" + ID, re.I),
}
# The synthetic renderer also emits value-first receipts.
REVERSED = re.compile(
    r"^\w+ \| \d{4}-\d\d-\d\d \| " + ID + r" \| (Invoice|Settled Capture|Settled Refund)\b", re.I
)
AMOUNT = re.compile(r"(₹|INR|USD|EUR|JPY|GBP|KRW|KWD)\s*([0-9]+(?:[.,][0-9]+)*)", re.I)
STATUS = re.compile(
    r"\b(not delivered|never delivered|never arrived|not received|not shipped|never shipped|did not ship|has shipped|shipped|delivered|delivery scan|delivery confirmed|verified receipt|settled refund|settled capture|pending|failed|settled|refunded)\b",
    re.I,
)


def extract(a: Artifact):
    out = Extraction(a)
    if a.withdrawn:
        return out.stop("withdrawn")
    if a.handwritten:
        out.flag("handwriting", "verify_transcription")
    if a.suspected_edit:
        out.flag("authenticity_unverified", "original_source")
    try:
        read_pages(out)
    except Exception:
        return out.stop(
            "ocr_failed" if a.mime.startswith("image/") else "parser_failed", "readable_original"
        )
    if out.status != "ok":
        return out
    text = "\n".join(out.pages)
    page_counts = [int(x) for x in re.findall(r"page\s+\d+\s*(?:of|/)\s*(\d{1,5})", text, re.I)]
    if max([a.expected_pages, *page_counts]) > len(out.pages):
        out.flag("missing_pages", "complete_original")
    if "ocr" in out.methods:
        out.flag("ocr_unverified", "verify_transcription")
    checksum = a.checksum
    seen_lines = {}
    for page_no, page in enumerate(out.pages, 1):
        method = out.methods[page_no - 1]
        for line_match in re.finditer(r"[^\n\r]+", page):
            line = line_match.group()
            sender = (
                a.original_sender
                if line.lstrip().startswith(">") and a.original_sender
                else a.source
            )

            def add(kind, value, start, end, subject=""):
                lo, hi = line_match.start() + start, line_match.start() + end
                span = Span(
                    a.case,
                    a.ref,
                    a.version,
                    checksum,
                    page_no,
                    lo,
                    hi,
                    page[lo:hi],
                    method,
                    sender,
                    a.language,
                    a.translation if kind == "message" else "",
                )
                out.claims.append(
                    Claim(
                        kind,
                        value,
                        span,
                        subject,
                        method == "ocr"
                        or a.handwritten
                        or a.suspected_edit
                        or "missing_pages" in out.issues
                        or "repaired_pdf" in out.issues
                        or (kind == "invoice" and not (a.issuer and a.series)),
                    )
                )

            line_id = re.search(r"^Line\s+([\w-]+)\s+", line, re.I)
            subject = line_id[1] if line_id else ""
            reversed_field = REVERSED.match(line)
            if reversed_field and reversed_field[2].lower() == "invoice":
                number = reversed_field[1]
                if a.issuer and a.series:
                    number = f"{a.issuer}/{a.series}/{number}"
                else:
                    out.flag("issuer_scope_missing", "confirm_issuer")
                add("invoice", number, *reversed_field.span(1))
            for kind, pattern in FIELDS.items():
                for match in pattern.finditer(line):
                    if kind == "invoice" and match[1].lower() in (
                        "total",
                        "inr",
                        "amount",
                        "date",
                        "order",
                        "number",
                        "no",
                    ):
                        out.flag("missing_invoice_number", "confirm_order_link")
                        continue
                    value = match[1]
                    if kind == "date":
                        try:
                            instant = datetime.fromisoformat(value)
                            if "T" in value:
                                if instant.tzinfo is None:
                                    out.flag("unknown_timezone", "confirm_timezone")
                                    continue
                                value = instant.astimezone(UTC).isoformat()
                        except ValueError:
                            out.flag("invalid_date", "confirm_date")
                            continue
                    if kind == "invoice":
                        value = f"{a.issuer}/{a.series}/{value}" if a.issuer and a.series else value
                        if not (a.issuer and a.series):
                            out.flag("issuer_scope_missing", "confirm_issuer")
                    add(kind, value, *match.span(1))
            matches = [m for m in TX.finditer(line) if m[1].upper() not in SCALE]
            if reversed_field and reversed_field[2].lower().startswith("settled"):
                matches.insert(0, reversed_field)
            for match in matches:
                add("transaction", match[1], *match.span(1))

            def target(pos):
                candidates = [m[1] for m in matches if m.start() <= pos]
                return (
                    candidates[-1]
                    if candidates
                    else (matches[0][1] if len(matches) == 1 else subject)
                )

            for m in AMOUNT.finditer(line):
                currency = "INR" if m[1] == "₹" else m[1].upper()
                amount = amount_minor(m[2], currency, a.locale)
                if amount is None:
                    out.flag("ambiguous_amount", "confirm_locale")
                    continue
                value = f"{currency} {amount}"
                if subject:
                    previous = seen_lines.setdefault(subject, value)
                    if previous != value:
                        out.flag("line_conflict", "verify_line")
                    elif any(
                        c.kind == "amount" and c.subject == subject and c.value == value
                        for c in out.claims
                    ):
                        continue
                add("amount", value, *m.span(), target(m.start()))
            for m in STATUS.finditer(line):
                add("status", m[0].lower(), *m.span(), target(m.start()))
            if (
                a.translation
                or a.source in ("customer", "merchant")
                and (line.startswith(">") or STATUS.search(line) or "delivery" in line)
            ):
                add("message", line.lstrip("> ").strip(), 0, len(line))
    if re.search(r"\binvoice\b", text, re.I) and not any(c.kind == "invoice" for c in out.claims):
        out.flag("missing_invoice_number", "confirm_order_link")
    if not out.issues and not any(c.kind != "date" for c in out.claims):
        return out.stop("irrelevant")
    if out.issues:
        out.status = "review"
    return out
