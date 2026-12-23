"""Metrics preserve missing denominators and use case-family resampling."""

import math
import random
from collections import defaultdict
from itertools import groupby
from statistics import mean, pvariance


def ratio(n, d):
    return n / d if d else None


def prf(tp, fp, fn):
    return {
        "support": tp + fn,
        "predicted": tp + fp,
        "precision": ratio(tp, tp + fp),
        "recall": ratio(tp, tp + fn),
        "f1": ratio(2 * tp, 2 * tp + fp + fn),
    }


def binary(y, p, threshold=0.5):
    if len(y) != len(p) or any(v not in (0, 1) for v in y) or any(not 0 <= s <= 1 for s in p):
        raise ValueError("Invalid labels or probabilities")
    n = len(y)
    pos = sum(y)
    neg = n - pos
    pairs = sorted(zip(p, y), reverse=True)
    ap = auc = tp = fp = 0
    for score, batch in groupby(pairs, key=lambda t: t[0]):
        labels = [v for _, v in batch]
        a = sum(labels)
        b = len(labels) - a
        auc += b * (tp + a / 2)
        tp += a
        fp += b
        ap += a * tp / (tp + fp)
    tp = sum(int(s >= threshold and v == 1) for s, v in pairs)
    fp = sum(int(s >= threshold and v == 0) for s, v in pairs)
    classes = [prf(neg - fp, pos - tp, fp), prf(tp, fp, pos - tp)]
    fs = [c["f1"] for c in classes if c["f1"] is not None]
    buckets = []
    gap = 0
    for k in range(10):
        group = [(s, v) for s, v in pairs if min(9, int(10 * s)) == k]
        count = len(group)
        gap += abs(sum(s - v for s, v in group))
        buckets.append(
            dict(
                lower=k / 10,
                n=count,
                probability=ratio(sum(s for s, _ in group), count),
                frequency=ratio(sum(v for _, v in group), count),
            )
        )
    high = [(s >= 0.5) != bool(v) for s, v in pairs if max(s, 1 - s) >= 0.9]
    return dict(
        n=n,
        positive=pos,
        negative=neg,
        threshold=threshold,
        classes=classes,
        macro_f1=mean(fs) if fs else None,
        pr_auc=ratio(ap, pos) if neg else None,
        roc_auc=ratio(auc, pos * neg),
        brier=ratio(sum((s - v) ** 2 for s, v in pairs), n),
        ece=ratio(gap, n),
        bins=buckets,
        high_confidence=dict(n=len(high), wrong=sum(high), error=ratio(sum(high), len(high))),
    )


def selective(truth, pred):
    if len(truth) != len(pred):
        raise ValueError("Unpaired predictions")
    selected = [(y, s) for y, s in zip(truth, pred) if s is not None]
    return dict(
        n=len(truth),
        recommended=len(selected),
        coverage=ratio(len(selected), len(truth)),
        selective_accuracy=ratio(sum(v == s for v, s in selected), len(selected)),
        missed_abstentions=sum(v is None for v, _ in selected),
        unnecessary_abstentions=sum(v is not None and s is None for v, s in zip(truth, pred)),
    )


def paired(groups, left, right, seed=42, draws=1000):
    families = defaultdict(list)
    for g, a, b in zip(groups, left, right, strict=True):
        families[g].append(a - b)
    units = [(sum(values), len(values)) for values in families.values()]
    diff = mean(a - b for a, b in zip(left, right)) if units else None
    lo = hi = None
    if len(units) >= 2:
        rng = random.Random(seed)
        samples = []
        for _ in range(draws):
            sample = rng.choices(units, k=len(units))
            samples.append(sum(x for x, _ in sample) / sum(n for _, n in sample))
        samples.sort()
        lo, hi = samples[int(0.025 * draws)], samples[math.ceil(0.975 * draws) - 1]
    return dict(n=len(left), families=len(units), difference=diff, lower=lo, upper=hi)


def choose(baseline, candidate, interval, minimum=0.02, coverage_loss=0.02, cost_ratio=1.25):
    return (
        candidate["name"]
        if (
            interval["lower"] is not None
            and interval["lower"] > minimum
            and candidate["coverage"] >= baseline["coverage"] - coverage_loss
            and candidate["cost"] <= baseline["cost"] * cost_ratio
            and candidate["unsupported"] <= baseline["unsupported"]
        )
        else baseline["name"]
    )


def stability(trials):
    cases = list(zip(*trials, strict=True))
    varying = [i for i, row in enumerate(cases) if len(set(row)) > 1]
    return dict(
        n=len(cases),
        disagreements=len(varying),
        unstable_rows=varying,
        agreement=ratio(len(cases) - len(varying), len(cases)),
        variance_by_row=[pvariance(row) for row in cases],
    )


def drift(early, late, tolerance=0.05):
    if early is None or late is None:
        return dict(delta=None, review=True)
    return dict(delta=late - early, review=late - early > tolerance)


def latency(times):
    times = sorted(times)
    return {
        f"p{q}": times[math.ceil(len(times) * q / 100) - 1] if times else None for q in [50, 95, 99]
    }
