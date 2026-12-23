"""Read an authorized local JSONL ledger export at a pinned cutoff and sequence."""

import argparse
import json
from datetime import datetime
from pathlib import Path

from .events import Fact
from .ledger import report
from .temporal import Grant


def load_export(path: Path):
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            if line.strip():
                payload = json.loads(line)
                sequence = payload.pop("sequence")
                yield Fact.decode(payload, sequence)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--case", required=True)
    parser.add_argument("--cutoff", required=True, type=datetime.fromisoformat)
    parser.add_argument("--mark", required=True, type=int)
    parser.add_argument("--zone", default="UTC")
    parser.add_argument("--line", help="Only return this line's balances and case diagnostics")
    args = parser.parse_args()
    try:
        packet = report(
            load_export(args.file), Grant("reviewer", args.case), args.cutoff, args.mark, args.zone
        )
        if args.line:
            lines = [row for row in packet["lines"] if row["line"] == args.line]
            packet = {
                key: packet[key]
                for key in ("case", "cutoff", "watermark", "disposition", "issues", "unmatched")
            }
            packet["lines"] = lines
    except (KeyError, TypeError, ValueError, OSError) as error:
        parser.error(str(error))
    print(json.dumps(packet, indent=2))


if __name__ == "__main__":
    main()
