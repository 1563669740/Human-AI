"""Compute pre-adjudication agreement and unweighted Cohen's kappa.

Usage:
    python compute_kappa.py annotation/handback_annotations.csv

The CSV must contain the columns ``handback_event_id``, ``annotator_id`` and
``label``; rows are paired by ``handback_event_id`` and only events labelled by
exactly two annotators are used.
"""
from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

import pandas as pd

LABELS = ["sufficient", "insufficient", "insufficient_material"]


def kappa(pairs: list[tuple[str, str]]) -> dict:
    n = len(pairs)
    if n == 0:
        return {"n": 0, "agreement": None, "kappa": None}
    agree = sum(a == b for a, b in pairs)
    p_o = agree / n
    c1 = Counter(a for a, _ in pairs)
    c2 = Counter(b for _, b in pairs)
    p_e = sum((c1[k] / n) * (c2[k] / n) for k in set(c1) | set(c2))
    return {"n": n, "agreement": round(p_o, 4),
            "kappa": round((p_o - p_e) / (1 - p_e), 4) if p_e < 1 else None}


def main(path: str) -> None:
    df = pd.read_csv(path)
    for col in ("handback_event_id", "annotator_id", "label"):
        if col not in df.columns:
            raise SystemExit(f"missing column: {col}")
    df = df[df.label.isin(LABELS)]
    pairs = []
    for _, g in df.groupby("handback_event_id"):
        labels = g.sort_values("annotator_id").label.tolist()
        if len(labels) == 2:
            pairs.append((labels[0], labels[1]))
    result = kappa(pairs)
    print(f"doubly labelled events : {result['n']}")
    print(f"agreement              : {result['agreement']}")
    print(f"unweighted kappa       : {result['kappa']}")
    if "direction" in df.columns:
        for direction, g in df.groupby("direction"):
            events = []
            for _, gg in g.groupby("handback_event_id"):
                labs = gg.sort_values("annotator_id").label.tolist()
                if len(labs) == 2:
                    events.append((labs[0], labs[1]))
            r = kappa(events)
            print(f"  {direction:18s} n={r['n']:3d} agreement={r['agreement']} kappa={r['kappa']}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    main(sys.argv[1])
