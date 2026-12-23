"""Six-label evidence experiment with independent prose controls and mixed documents."""

import random
import re
from statistics import mean
from time import perf_counter

from .metrics import prf
from .population import CATEGORIES, LABELS, ROOT, audit, fit_scope

DESCRIPTIONS = [
    "A payment was captured or charged to the buyer.",
    "A refund was credited or money was returned.",
    "Tracking scan, delivery location or signed parcel receipt.",
    "Customer complaint about a missing order or non-receipt.",
    "Merchant response describing dispatch or shipment.",
    "Other invoice, address or administrative information.",
]
# Authored separately from simulator.population's rendering functions.
CONTROLS = [
    ("Your bank debited the purchase price.", [0]),
    ("The cardholder paid the full amount yesterday.", [0]),
    ("An adjustment in your favour has posted to the original card.", [1]),
    ("We sent the excess charge back to your account.", [1]),
    ("The courier left it with reception at 4 pm.", [2]),
    ("A neighbour signed the handover slip.", [2]),
    ("My doorstep was empty when I got home. Please investigate.", [3]),
    ("I waited all week and nothing arrived.", [3]),
    ("Seller reply — we have yet to give the box to the courier.", [4]),
    ("Store support confirms they shipped on Monday.", [4]),
    ("The billing address has changed.", [5]),
    ("Packing list enclosed for your files.", [5]),
    ("The debit cleared and half the sum came back.", [0, 1]),
    ("I cannot find the box. Tracking shows a handover to reception.", [2, 3]),
    ("Shop response — we dispatched it and have credited the shipping fee.", [1, 4]),
]


def score(labels, predicted):
    if len(labels) != len(predicted):
        raise ValueError("Missing outputs")
    per = {}
    for i, k in enumerate(LABELS):
        a = {j for j, y in enumerate(labels) if i in y}
        b = {j for j, y in enumerate(predicted) if i in y}
        per[k] = prf(len(a & b), len(b - a), len(a - b))
    values = [v["f1"] for v in per.values() if v["f1"] is not None]
    return {"n": len(labels), "per_label": per, "macro_f1": mean(values) if values else None}


def documents(packets, keys):
    rows = []
    for k in keys:
        docs = packets[k].docs
        for doc in docs:
            content = doc["body"].split(" | ", 2)[-1]
            rows.append((content, [CATEGORIES[doc["ref"]]]))
        merchant = next(d for d in docs if d["ref"] == "M")
        rows.append(("My parcel never arrived. " + merchant["body"].split(" | ")[-1], [3, 4]))
    return rows


def train(train_rows, texts, seed):
    import torch
    from transformers import AutoModel, AutoTokenizer

    torch.manual_seed(seed)
    path = str(ROOT / ".local-services/minilm")
    tok = AutoTokenizer.from_pretrained(path, local_files_only=True)
    net = AutoModel.from_pretrained(path, local_files_only=True, use_safetensors=True)
    net.requires_grad_(False)
    net.encoder.layer[-1].requires_grad_(True)
    head = torch.nn.Linear(net.config.hidden_size, len(LABELS))
    optimizer = torch.optim.AdamW(
        [
            {"params": net.encoder.layer[-1].parameters(), "lr": 0.0001},
            {"params": head.parameters(), "lr": 0.004},
        ]
    )

    def encode(sentences):
        x = tok(list(sentences), truncation=True, max_length=64, padding=True, return_tensors="pt")
        hidden = net(**x).last_hidden_state
        mask = x["attention_mask"].unsqueeze(2)
        return head((hidden * mask).sum(1) / mask.sum(1))

    net.train()
    rng = random.Random(seed)
    for _ in range(3):
        rng.shuffle(train_rows)
        for i in range(0, len(train_rows), 32):
            sentences, ys = zip(*train_rows[i : i + 32])
            target = torch.tensor([[float(j in y) for j in range(6)] for y in ys])
            optimizer.zero_grad()
            loss = torch.nn.functional.binary_cross_entropy_with_logits(
                encode(sentences), target, pos_weight=torch.full((6,), 3.0)
            )
            loss.backward()
            optimizer.step()
    net.eval()
    with torch.no_grad():
        return torch.cat(
            [encode(texts[i : i + 64]).sigmoid() for i in range(0, len(texts), 64)]
        ).numpy()


def compare(ordinary, control):
    return {"ordinary": ordinary, "independent": control, "gap": ordinary - control}


def audit_templates(training, controls):
    def signature(text):
        return re.sub(r"[^a-z#]+", " ", re.sub(r"\d+", "#", text.casefold())).strip()

    return audit(
        {
            name: [{"template": signature(text)} for text, _ in rows]
            for name, rows in (("train", training), ("novel", controls))
        },
        ("template",),
    )


def evaluate(packets, ids, partition, embedder, seeds):
    import numpy as np

    fit_scope("model", ids["train"], partition)
    fit_scope("selection", ids["validation"], partition)
    train_rows = documents(packets, ids["train"][:100])
    audit_templates(train_rows, CONTROLS)
    validation = documents(packets, ids["validation"][:30])
    test = documents(packets, ids["test"])
    combined = validation + test + CONTROLS
    texts = list(dict.fromkeys(t for t, _ in combined))
    selection = {t: j for j, t in enumerate(texts)}
    index = [selection[t] for t, _ in combined]
    targets = [y for _, y in combined]
    a, b = len(validation), len(validation) + len(test)
    results = {}

    def measure(name, prob, choices, start):
        matrix = prob[index]

        def predict(t):
            return [list(np.flatnonzero(row >= t)) or [int(row.argmax())] for row in matrix]

        threshold = max(choices, key=lambda t: score(targets[:a], predict(t)[:a])["macro_f1"])
        outputs = predict(threshold)
        regular = score(targets[a:b], outputs[a:b])
        unseen = score(targets[b:], outputs[b:])
        results[name] = {
            "threshold": threshold,
            "regular": regular,
            "unseen_template": unseen,
            "control_gap": compare(regular["macro_f1"], unseen["macro_f1"]),
            "runtime_seconds": perf_counter() - start,
        }

    start = perf_counter()
    vectors = np.array(embedder.encode(texts))
    zero = vectors @ np.array(embedder.encode(DESCRIPTIONS)).T
    measure("zero_shot", zero, [0.3, 0.4, 0.5, 0.6], start)
    start = perf_counter()
    examples = []
    for j in range(6):
        candidates = [t for t, y in train_rows if y == [j]]
        examples.append(np.mean(embedder.encode(candidates[:4]), axis=0))
    prototypes = np.array(examples)
    few = vectors @ (prototypes / np.linalg.norm(prototypes, axis=1, keepdims=True)).T
    measure("four_shot", few, [0.4, 0.5, 0.6, 0.7], start)
    start = perf_counter()
    trained = [train(list(train_rows), texts, s) for s in seeds]
    measure("fine_tuned", np.mean(trained, axis=0), [0.35, 0.5, 0.65], start)
    results["fine_tuned"]["train_documents"] = len(train_rows)
    results["fine_tuned"]["seed_macro_f1"] = [
        score(
            targets[a:b],
            [
                list(np.flatnonzero(v >= results["fine_tuned"]["threshold"])) or [int(v.argmax())]
                for v in mat[index[a:b]]
            ],
        )["macro_f1"]
        for mat in trained
    ]
    return results
