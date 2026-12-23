"""Run a synthetic reference investigation without external services."""

import argparse
import json

from backend.runtime import run
from backend.temporal import Grant

from .ledger import mixed_packet
from .reference import SCENARIOS, generate, jan, render


def demo(scenario: str, seed: int = 42) -> dict:
    if scenario == "MIX-02":
        return {"scenario": scenario, "packets": [mixed_packet()]}
    world = generate(scenario, seed)
    rows = render(world)
    grant = Grant("reviewer", world.case_id, allow_overlap=True)
    packets = []
    for day in [8, 10] if scenario == "MIX-03" else [8]:
        cutoff = jan(day)
        watermark = max(row.sequence for row in rows if row.recorded <= cutoff)
        packets.append(run(rows, world.case_id, cutoff, watermark, grant))
    # Reproduction metadata and comparison belong to the offline harness.
    result = {"scenario": scenario, "seed": seed, "packets": packets}
    if len(packets) == 2:
        before, after = packets
        old = {row["ref"] for row in before["timeline"]}
        result["revision"] = {
            "previous_input": before["manifest"]["input_digest"],
            "current_input": after["manifest"]["input_digest"],
            "new_sources": [row["ref"] for row in after["timeline"] if row["ref"] not in old],
            "previous_requests": before["requests"],
            "current_requests": after["requests"],
        }
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenario", choices=(*SCENARIOS, "MIX-02"))
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    print(json.dumps(demo(args.scenario, args.seed), indent=2))


if __name__ == "__main__":
    main()
