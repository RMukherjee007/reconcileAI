"""Run offline research with immutable inputs, retained failures and aggregate exports."""

import json
import os
import platform
import sys
from datetime import UTC, datetime
from importlib.metadata import version
from time import perf_counter

from backend.projections import MiniLM
from backend.runtime import digest, source_digest
from simulator.population import checksum

from . import arms, queue, text
from .population import FEATURES, ROOT, SEED, freeze, review_sample

SEEDS = [17, 42, 91]


def save(path, obj):
    path.write_text(json.dumps(obj, allow_nan=False, indent=2) + "\n")


def main():
    run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    base = ROOT / "reports/research"
    folder = base / run_id
    folder.mkdir(parents=True, mode=0o700)
    start = perf_counter()
    manifest = {
        "id": run_id,
        "status": "started",
        "dataset_seed": SEED,
        "seeds": SEEDS,
        "platform": platform.platform(),
        "cpu": platform.machine(),
        "python": sys.version.split()[0],
        "lock": checksum(ROOT / "uv.lock"),
        "backend": source_digest(),
        "source": {
            p.name: checksum(p) for p in sorted((ROOT / "evaluation/research").glob("*.py"))
        },
        "packages": {
            k: version(k)
            for k in (
                "torch",
                "torch-geometric",
                "xgboost",
                "scikit-learn",
                "transformers",
                "sentence-transformers",
            )
        },
        "embedding": MiniLM.version,
        "reporter": arms.LocalReport.model,
        "prompt": arms.PROMPT,
        "query": arms.QUERY,
        "temperature": arms.TEMPERATURE,
        "max_tokens": arms.CAP,
        "schema": "synthetic-intake-v2",
        "tenant": "synthetic",
        "access": "one case, approved overlaps, capture plus seven days",
        "selection": {
            "k": 4,
            "tune_k": [3, 4, 5],
            "validation_size": 36,
            "min_gain": 0.02,
            "max_coverage_loss": 0.02,
            "max_cost_ratio": 1.25,
            "queue_capacity": 0.2,
            "drift_brier": 0.05,
        },
        "queue_features": FEATURES,
        "critic": "deterministic independent source check",
        "extraction": "source-bound pattern v1",
        "generator": "one letter constrained per attempt, no retries",
        "external_calls": 0,
        "policy": "IN-GOODS-V1",
        "training_configuration": {
            "threads": 3,
            "graph_epochs": 30,
            "graph_width": 16,
            "graph_learning_rate": 0.01,
            "history_limit": 8,
            "text_epochs": 3,
            "text_batch": 32,
            "text_layers": 1,
            "bootstrap_draws": 1000,
            "bootstrap_seed": 42,
        },
        "experiments": {
            "phase6": "scripted baseline measured separately",
            "database": "in-memory SQLite",
            "vector": "exact cosine",
            "graph": "snapshot-v1",
            "queue": "prior purchases only",
        },
        "training": "offline only",
        "verification": "full visible packet, matching pair and complete ledger for routine",
        "human_review": "pending",
        "release": False,
    }
    save(folder / "manifest.json", manifest)
    try:
        os.environ["HF_HUB_OFFLINE"] = "1"
        import torch

        torch.set_num_threads(3)
        packets, truth, ids, partition, stats = freeze()
        manifest["population"] = stats
        manifest["blind_digest"] = review_sample(ROOT / "review/phase7", packets, ids["blind"])
        manifest["input_manifest"] = digest(
            [(digest(p.key), p.cutoff, digest(p.docs)) for p in packets.values()]
        )
        manifest["weights"] = {
            name: checksum(ROOT / ".local-services" / name / "model.safetensors")
            for name in ("minilm", "smollm")
        }
        save(folder / "manifest.json", manifest)
        print("Frozen inputs", run_id, flush=True)
        results = {}
        results["queue"] = queue.evaluate(packets, truth, ids, partition, SEEDS)
        save(folder / "queue.json", results["queue"])
        print("Queue comparisons completed", flush=True)
        embedder = MiniLM()
        results["text"] = text.evaluate(packets, ids, partition, embedder, SEEDS)
        save(folder / "text.json", results["text"])
        print("Text comparisons completed", flush=True)
        results["investigation"] = arms.evaluate(
            packets, ids, partition, truth, embedder, SEEDS, folder
        )
        save(folder / "investigation.json", results["investigation"])
        manifest.update(
            status="complete",
            seconds=perf_counter() - start,
            outputs={p.name: checksum(p) for p in folder.iterdir() if p.name != "manifest.json"},
        )
        save(folder / "manifest.json", manifest)
        report = {"manifest": manifest, **results}
        save(folder / "latest.tmp", report)
        (folder / "latest.tmp").replace(base / "latest.json")
        print("Results", folder, flush=True)
    except BaseException as e:
        manifest.update(
            status="failed", error_type=type(e).__name__, seconds=perf_counter() - start
        )
        save(folder / "manifest.json", manifest)
        raise


if __name__ == "__main__":
    main()
