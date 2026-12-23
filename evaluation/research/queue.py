"""Offline ranking from intake features and directed, historical purchase messages."""

from statistics import mean
from time import perf_counter

from .metrics import binary, drift, paired, ratio
from .population import fit_scope, point_in_time, route, vector


def imputation(data):
    return [
        mean(values) if (values := [x for x in col if x is not None]) else 0
        for col in zip(*data, strict=True)
    ]


def apply(values, fill):
    return [v if v is not None else f for v, f in zip(values, fill, strict=True)] + [
        int(v is None) for v in values
    ]


def links(packet, limit):
    seen = {"merchant": 0, "buyer": 0}
    for kind, when, amount in packet.history:
        point_in_time(when, packet.cutoff)
        if seen[kind] < limit:
            seen[kind] += 1
            yield kind, amount / 50000


def neural(name, x, y, packets, seed):
    import torch
    from torch import nn
    from torch_geometric.nn import GATConv, HeteroConv, SAGEConv

    torch.manual_seed(seed)

    class Net(nn.Module):
        def __init__(self):
            super().__init__()
            self.base = nn.Linear(x["train"].shape[1], 16)
            self.history = nn.Linear(2, 16)
            if name == "heterogeneous":
                self.graph = HeteroConv(
                    {(s, "prior", "case"): SAGEConv((16, 16), 16) for s in ("buyer", "merchant")},
                    aggr="mean",
                )
            elif name == "gat":
                self.graph = GATConv((16, 16), 16, add_self_loops=False)
            else:
                self.graph = SAGEConv((16, 16), 16)
            self.out = nn.Linear(32, 1)

        def forward(self, data):
            features, source, edges = data
            base = self.base(features).relu()
            messages = {k: self.history(v).relu() for k, v in source.items()}
            if name == "heterogeneous":
                graph = self.graph(
                    {**messages, "case": base}, {(k, "prior", "case"): e for k, e in edges.items()}
                )["case"]
            else:
                both = torch.cat([messages["buyer"], messages["merchant"]])
                shift = torch.tensor([[len(messages["buyer"])], [0]])
                edge = torch.cat([edges["buyer"], edges["merchant"] + shift], dim=1)
                graph = self.graph((both, base), edge)
            return self.out(torch.cat([base, graph.relu()], dim=1)).squeeze(1)

    def batch(part, limit=8):
        source = {"merchant": [], "buyer": []}
        edges = {k: [] for k in source}
        for i, packet in enumerate(packets[part]):
            for kind, amount in links(packet, limit):
                edges[kind].append([len(source[kind]), i])
                source[kind].append([amount, float(kind == "buyer")])
        return (
            torch.tensor(x[part], dtype=torch.float32),
            {k: torch.tensor(v, dtype=torch.float32).reshape(-1, 2) for k, v in source.items()},
            {k: torch.tensor(v, dtype=torch.long).reshape(-1, 2).T for k, v in edges.items()},
        )

    model = Net()
    optim = torch.optim.AdamW(model.parameters(), lr=0.01)
    training = batch("train")
    for _ in range(30):
        optim.zero_grad()
        loss = nn.functional.binary_cross_entropy_with_logits(
            model(training), torch.tensor(y["train"], dtype=torch.float32)
        )
        loss.backward()
        optim.step()
    model.eval()

    @torch.no_grad()
    def predict(split, limit=8):
        return model(batch(split, limit)).sigmoid().tolist()

    return predict


def capacity(labels, scores, priority, slots=None):
    slots = slots or max(1, len(labels) // 5)
    ranked = sorted(range(len(scores)), key=lambda i: (-scores[i], -priority[i], i))
    delays = [idx // slots for idx, i in enumerate(ranked) if labels[i] == 1]
    return {
        "slots": slots,
        "recall": ratio(delays.count(0), len(delays)),
        "positive_delay_batches": mean(delays) if delays else None,
    }


def evaluate(packets, truth, ids, partition, seeds):
    import numpy as np
    from sklearn.ensemble import RandomForestClassifier
    from sklearn.linear_model import LogisticRegression
    from sklearn.preprocessing import StandardScaler
    from xgboost import XGBClassifier

    valid = {
        part: [i for i in ids[part] if truth[i] is not None]
        for part in ("train", "validation", "calibration", "test")
    }
    for role, part in (
        ("model", "train"),
        ("transform", "train"),
        ("calibration", "calibration"),
        ("selection", "validation"),
    ):
        fit_scope(role, valid[part], partition)
    cases = {s: [packets[i] for i in keys] for s, keys in valid.items()}
    y = {s: [truth[i] for i in keys] for s, keys in valid.items()}
    fill = imputation([vector(p.features) for p in cases["train"]])
    raw = {s: [apply(vector(p.features), fill) for p in group] for s, group in cases.items()}
    scaler = StandardScaler().fit(raw["train"])
    x = {s: scaler.transform(data) for s, data in raw.items()}
    test = cases["test"]
    # Rank intake ages at one common scheduling instant. Each case uses its own intake snapshot.
    from datetime import datetime

    latest = max(datetime.fromisoformat(p.cutoff) for p in test)
    ages = [
        (latest - datetime.fromisoformat(p.cutoff)).total_seconds() / 3600 + p.features["age_hours"]
        for p in test
    ]
    x["paired"] = scaler.transform([apply(vector(p.paired_features), fill) for p in test])
    cases["paired"] = test
    y["paired"] = y["test"]
    targets = y["test"]
    result = {
        "age_fallback": capacity(targets, ages, ages),
        "models": {},
        "indeterminate_excluded": len(ids["test"]) - len(test),
        "unseen_type": {
            "type": "digital",
            "priority": route("digital", 0.99),
            "action": "human_review",
        },
    }
    models = result["models"]
    known = {p.seller for p in cases["train"]}
    dates = sorted(range(len(test)), key=lambda i: test[i].cutoff)
    slices = {
        "cold_merchant": [i for i, p in enumerate(test) if p.seller not in known],
        "no_buyer_history": [i for i, p in enumerate(test) if not p.features["buyer_history"]],
        "returning": [i for i, p in enumerate(test) if p.features["buyer_history"]],
        "early": dates[: len(test) // 2],
        "late": dates[len(test) // 2 :],
    }
    losses = {}
    scores = {}
    for name in ("logistic", "random_forest", "xgboost", "sage", "gat", "heterogeneous"):
        started = perf_counter()
        replicates = []
        for seed in seeds:
            classic = {
                "logistic": LogisticRegression(max_iter=500, random_state=seed),
                "random_forest": RandomForestClassifier(
                    n_estimators=80, min_samples_leaf=6, random_state=seed, n_jobs=1
                ),
                "xgboost": XGBClassifier(n_estimators=45, max_depth=3, n_jobs=1, random_state=seed),
            }
            if name in classic:
                clf = classic[name].fit(x["train"], y["train"])

                def predict(part, limit=8, model=clf):
                    return model.predict_proba(x[part])[:, 1].tolist()
            else:
                predict = neural(name, x, y, cases, seed)
            replicates.append(predict)

        def probabilities(part, limit=8):
            return np.mean([fn(part, limit) for fn in replicates], axis=0)

        # Fix a raw decision threshold on the earlier validation period.
        val = probabilities("validation").tolist()
        raw_threshold = max(
            [0.35, 0.5, 0.65], key=lambda t: binary(y["validation"], val, t)["macro_f1"]
        )
        calibration = LogisticRegression().fit(
            probabilities("calibration")[:, None], y["calibration"]
        )

        def calibrated(part, limit=8):
            return calibration.predict_proba(probabilities(part, limit)[:, None])[:, 1].tolist()

        threshold = float(calibration.predict_proba([[raw_threshold]])[0, 1])
        prob = calibrated("test")
        if not np.allclose(prob, calibrated("paired"), rtol=0, atol=1e-7):
            raise ValueError("Counterfactual prediction changed")
        scores[name] = prob
        losses[name] = [(v - s) ** 2 for v, s in zip(targets, prob)]
        metric = binary(targets, prob, threshold)
        metric["validation_threshold"] = raw_threshold
        metric["ranking"] = capacity(targets, prob, ages)
        metric["uncalibrated_brier"] = binary(targets, probabilities("test").tolist())["brier"]
        metric["seed_pr_auc"] = [binary(targets, fn("test"))["pr_auc"] for fn in replicates]
        metric["slices"] = {}
        for group, idx in slices.items():
            report = binary([targets[i] for i in idx], [prob[i] for i in idx], threshold)
            metric["slices"][group] = {
                k: report[k] for k in ("n", "positive", "pr_auc", "macro_f1", "brier")
            }
        metric["drift"] = drift(*(metric["slices"][s]["brier"] for s in ("early", "late")))
        if name not in classic:
            full = calibrated("test", 10**6)
            metric["hub_sensitivity"] = {
                "cap_per_relation": 8,
                "unbounded_pr_auc": binary(targets, full)["pr_auc"],
                "mean_absolute_change": mean(abs(a - b) for a, b in zip(prob, full)),
                "hubs": sum(p.features["seller_history"] > 8 for p in test),
            }
        metric["runtime_seconds"] = perf_counter() - started
        models[name] = metric
    result["sage_minus_forest_ap"] = paired_ap(
        targets, [p.family for p in test], scores["sage"], scores["random_forest"]
    )
    result["paired_brier_gain_over_logistic"] = {
        k: paired([p.family for p in test], losses["logistic"], v)
        for k, v in losses.items()
        if k != "logistic"
    }
    # Repeat transforms after varying excluded metadata, including a sequential ID.
    renamed = scaler.transform(
        [
            apply(
                vector({**p.features, "case_id": str(i), "name": "B", "reputation": "high"}), fill
            )
            for i, p in enumerate(test)
        ]
    )
    if not np.array_equal(renamed, x["test"]):
        raise ValueError("Identifier or reputation shortcut")
    result["counterfactuals"] = {
        "n": len(test),
        "feature_changes": 0,
        "models_checked": len(models),
        "attributes": ["name", "case_id", "reputation"],
    }
    result["deployment"] = "withheld"
    return result


def paired_ap(labels, families, a, b, draws=1000):
    import random
    from collections import defaultdict

    groups = defaultdict(list)
    for i, f in enumerate(families):
        groups[f].append(i)
    units = list(groups.values())
    rng = random.Random(42)
    differences = []
    for _ in range(draws):
        indices = [i for unit in rng.choices(units, k=len(units)) for i in unit]
        sample = [labels[i] for i in indices]
        if len(set(sample)) != 2:
            continue
        left, right = (binary(sample, [model[i] for i in indices])["pr_auc"] for model in (a, b))
        differences.append(left - right)
    differences.sort()
    return dict(
        n=len(labels),
        families=len(units),
        valid_draws=len(differences),
        difference=binary(labels, a)["pr_auc"] - binary(labels, b)["pr_auc"]
        if differences
        else None,
        lower=differences[int(len(differences) * 0.025)] if differences else None,
        upper=differences[int(len(differences) * 0.975)] if differences else None,
    )
