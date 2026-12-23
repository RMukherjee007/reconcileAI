"""Build a standalone, offline reviewer form from the frozen, unlabeled packets."""

import json
from pathlib import Path

from backend.runtime import digest

FOLDER = Path(__file__).resolve().parents[1] / "review" / "phase7"


def build():
    data = json.loads((FOLDER / "packets.json").read_text())
    encoded = json.dumps([{**row, "packet_digest": digest(row)} for row in data]).replace(
        "<", "\\u003c"
    )
    template = (Path(__file__).with_name("review_form.html")).read_text()
    (FOLDER / "index.html").write_text(template.replace("/*PACKETS*/[]", encoded))


if __name__ == "__main__":
    build()
