"""Import one or two independently filled blind-review sheets, retaining conflicts."""

import argparse
import csv
import json
import re
from pathlib import Path

from backend.runtime import digest
from evaluation.research.metrics import selective
from evaluation.research.population import ROOT

CHOICES = {"specialist": 1, "routine": 0, "indeterminate": None}


def revise(labels, changes, predictions, reason):
    """Re-score every frozen comparison against a new version of evaluation-only labels."""
    if (
        not reason.strip()
        or not changes
        or not changes.keys() <= labels.keys()
        or any(y not in (0, 1, None) for y in changes.values())
    ):
        raise ValueError("Invalid correction")
    corrected = {**labels, **changes}
    if corrected == labels:
        raise ValueError("Unchanged labels")
    results = {}
    for name, output in predictions.items():
        if output.keys() != labels.keys():
            raise ValueError("Missing comparison")
        results[name] = selective(list(corrected.values()), [output[k] for k in corrected])
    return {
        "parent": digest(labels),
        "version": digest(corrected),
        "reason": reason,
        "scores": results,
        "labels": corrected,
    }


def import_sheet(packets, path):
    reviews = {}
    reader = None
    seen = set()
    with Path(path).open(newline="", encoding="utf-8-sig") as f:
        rows = csv.DictReader(f, strict=True)
        columns = {
            "case",
            "packet_digest",
            "reviewer",
            "priority",
            "required_refs",
            "counter_refs",
            "reason",
        }
        header = rows.fieldnames or []
        if len(header) != len(columns) or set(header) != columns:
            raise ValueError("Expected the seven unique review template columns")
        for row in rows:
            if None in row or None in row.values():
                raise ValueError(f"Invalid column count on line {rows.line_num}")
            key = row["case"]
            if key not in packets or key in seen or row["packet_digest"] != digest(packets[key]):
                raise ValueError("Duplicate, foreign or changed record")
            seen.add(key)
            if not row["priority"]:
                if any(row[k].strip() for k in columns - {"case", "packet_digest"}):
                    raise ValueError(f"Missing priority for partially filled case {key}")
                continue
            who = row["reviewer"].strip()
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,31}", who) or (
                reader is not None and reader != who
            ):
                raise ValueError("One reviewer per sheet")
            reader = who
            if row["priority"] not in CHOICES or not row["reason"].strip():
                raise ValueError("Invalid review")
            allowed = {d["ref"] for d in packets[key]["evidence"]}
            required = set(row["required_refs"].split())
            counter = set(row["counter_refs"].split())
            if not required or not (counter | required) <= allowed:
                raise ValueError("Invalid citation")
            reviews[key] = (row["priority"], sorted(required), sorted(counter))
    if not reviews:
        raise ValueError("Expected at least one completed review per sheet")
    return reader, reviews


def compare_reviews(packets, sheets):
    if len(sheets) not in (1, 2):
        raise ValueError("Expected one or two sheets")
    if len({x[0].strip().casefold() for x in sheets}) != len(sheets):
        raise ValueError("Reviewer must be independent")
    accepted = {}
    conflicts = []
    double = 0
    for k in packets:
        votes = [entries[k] for _, entries in sheets if k in entries]
        if not votes:
            continue
        if len(votes) == 2:
            double += 1
        if votes[0] != votes[-1]:
            conflicts.append(k)
        else:
            accepted[k] = votes[0]
    return {
        "version": digest(accepted),
        "sample": len(packets),
        "reviewed": len(accepted) + len(conflicts),
        "double_checked": double,
        "single_reviewer": len(accepted) + len(conflicts) - double,
        "disagreements": conflicts,
        "resolved": accepted,
        "ready_for_audit": len(accepted) == len(packets),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sheets", nargs="+", type=Path)
    args = parser.parse_args()
    packets = {p["case"]: p for p in json.loads((ROOT / "review/phase7/packets.json").read_text())}
    try:
        data = compare_reviews(packets, [import_sheet(packets, p) for p in args.sheets])
    except (csv.Error, ValueError) as exc:
        parser.error(str(exc))
    report = ROOT / "reports" / "reviews" / (digest(data) + ".json")
    report.parent.mkdir(exist_ok=True, parents=True)
    if not report.exists():
        report.write_text(json.dumps(data, indent=2))
    print(
        f"Reviewed {data['reviewed']} of {len(packets)}. Conflicts {len(data['disagreements'])}. Saved {report}"
    )


if __name__ == "__main__":
    main()
