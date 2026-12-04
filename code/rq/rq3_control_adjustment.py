"""RQ3 -- Adjusting delegation during repair.

Question: compared with allowing only greater human involvement or removing
selected rules, does RCS reduce repair time by adjusting delegation and
scheduling subsequent actions?  Do its rules for requesting developer
intervention and allowing the agent to proceed improve repair success?

Section 4.5 varies only the following RCS rules, holding CAR, ESR, permissions
and budgets fixed:

* one-way control (no handback);
* no stage-completion witness (``N_t^d`` removed);
* fixed execution order instead of estimated-time scheduling;
* no increase in human responsibilities.

The analysis reports success, active developer time, machine runtime and
end-to-end time per variant, plus the sufficiency of the grounds available at
each handback (Table 6) with pre-adjudication agreement and unweighted Cohen's
kappa.

Handback annotation format (JSONL)::

    {"handback_id", "session_id", "direction" ("human_led->shared"|"shared->ai_led"),
     "sufficient" ("sufficient"|"insufficient"|"insufficient_material"),
     "annotator_a", "annotator_b", "used_invalid_record": false}
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .report import ensure_dir, fmt, markdown_table, write_csv, write_json, write_markdown
from .stats import cohens_kappa, load_rows, mean_of

__all__ = [
    "RQ3_METHODS",
    "VARIANT_LABELS",
    "analyze_sessions",
    "analyze_handbacks",
    "analyze",
    "main",
]

RQ3_METHODS = ("rq3_full", "rq3_one_way", "rq3_no_witness", "rq3_fixed_order", "rq3_no_increase")

VARIANT_LABELS = {
    "rq3_full": "Full framework",
    "rq3_one_way": "One-way control",
    "rq3_no_witness": "No completion record required for this stage",
    "rq3_fixed_order": "Fixed action order",
    "rq3_no_increase": "No increase in human control",
    "full": "Full framework",
    "one_way": "One-way control",
    "no_witness": "No completion record required for this stage",
    "fixed_order": "Fixed action order",
    "no_increase": "No increase in human control",
}


def _variant(row: Dict[str, Any]) -> str:
    method = str(row.get("method", ""))
    if method.startswith("rq3_"):
        return method
    return str(row.get("rcs_variant", "full"))


def analyze_sessions(rows: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    usable = [r for r in rows if _variant(r) in RQ3_METHODS and r.get("success") is not None]
    table: List[Dict[str, Any]] = []
    reference: Optional[Dict[str, Any]] = None
    for method in RQ3_METHODS:
        subset = [r for r in usable if _variant(r) == method]
        sessions = len(subset)
        successes = sum(1 for r in subset if r.get("success"))
        record = {
            "variant": method,
            "label": VARIANT_LABELS[method],
            "sessions": sessions,
            "successes": successes,
            "success_pct": 100.0 * successes / sessions if sessions else 0.0,
            "mean_active_dev_min": mean_of(subset, "active_dev_min"),
            "mean_machine_min": mean_of(subset, "machine_min"),
            "mean_end_to_end_min": mean_of(subset, "end_to_end_min"),
            "mean_handbacks": mean_of(subset, "handbacks"),
        }
        if method == "rq3_full":
            reference = record
        table.append(record)
    if reference is not None:
        for record in table:
            record["dev_time_saved_min"] = round(
                record["mean_active_dev_min"] - reference["mean_active_dev_min"], 2
            )
            record["machine_saved_min"] = round(
                reference["mean_machine_min"] - record["mean_machine_min"], 2
            )
            record["end_to_end_saved_min"] = round(
                reference["mean_end_to_end_min"] - record["mean_end_to_end_min"], 2
            )
            record["success_gain_pp"] = round(record["success_pct"] - reference["success_pct"], 2)
    return {"table": table}


def analyze_handbacks(rows: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    if not rows:
        return {"available": False, "reason": "no handback annotations supplied"}
    directions = sorted({str(r.get("direction")) for r in rows})
    per_direction: Dict[str, Any] = {}
    all_a: List[str] = []
    all_b: List[str] = []
    for direction in directions:
        subset = [r for r in rows if str(r.get("direction")) == direction]
        counts = {"sufficient": 0, "insufficient": 0, "insufficient_material": 0}
        for row in subset:
            label = str(row.get("sufficient", ""))
            if label in counts:
                counts[label] += 1
        labels_a = [str(r.get("annotator_a", "")) for r in subset if r.get("annotator_a")]
        labels_b = [str(r.get("annotator_b", "")) for r in subset if r.get("annotator_b")]
        kappa, observed = cohens_kappa(labels_a, labels_b) if labels_a and labels_b else (0.0, 0.0)
        all_a.extend(labels_a)
        all_b.extend(labels_b)
        sessions = {str(r.get("session_id")) for r in subset}
        per_direction[direction] = {
            "events": len(subset),
            "sessions": len(sessions),
            **counts,
            "sufficient_pct": 100.0 * counts["sufficient"] / len(subset) if subset else 0.0,
            "annotator_agreement_pct": 100.0 * observed,
            "kappa": kappa,
            "invalid_record_handbacks": sum(1 for r in subset if bool(r.get("used_invalid_record"))),
        }
    total = len(rows)
    sufficient = sum(1 for r in rows if str(r.get("sufficient")) == "sufficient")
    insufficient = sum(1 for r in rows if str(r.get("sufficient")) == "insufficient")
    insufficient_material = sum(1 for r in rows if str(r.get("sufficient")) == "insufficient_material")
    kappa, observed = cohens_kappa(all_a, all_b) if all_a and all_b else (0.0, 0.0)
    return {
        "available": True,
        "handbacks": total,
        "sessions": len({str(r.get("session_id")) for r in rows}),
        "sufficient": sufficient,
        "insufficient": insufficient,
        "insufficient_material": insufficient_material,
        "sufficient_pct": 100.0 * sufficient / total if total else 0.0,
        "annotator_agreement_pct": 100.0 * observed,
        "kappa": kappa,
        "invalid_record_handbacks": sum(1 for r in rows if bool(r.get("used_invalid_record"))),
        "per_direction": per_direction,
    }


def analyze(rows: Sequence[Dict[str, Any]], *, handback_rows: Sequence[Dict[str, Any]] = (),
            out_dir: Optional[str | Path] = None) -> Dict[str, Any]:
    sessions = analyze_sessions(rows)
    handbacks = analyze_handbacks(handback_rows)
    payload = {"question": "RQ3 adjusting delegation during repair", "sessions": sessions, "handbacks": handbacks}
    if out_dir is not None:
        directory = ensure_dir(out_dir)
        write_csv(directory / "rq3_sessions.csv", sessions["table"])
        write_json(directory / "rq3_handbacks.json", handbacks)
        write_json(directory / "rq3_summary.json", payload)
        rows_md = [
            [
                entry["label"],
                f"{entry['successes']} ({fmt(entry['success_pct'])})",
                fmt(entry["mean_active_dev_min"]),
                fmt(entry["mean_machine_min"]),
                fmt(entry["mean_end_to_end_min"]),
                fmt(entry.get("dev_time_saved_min", 0.0)),
            ]
            for entry in sessions["table"]
        ]
        sections = [
            (
                "Repair success and time by RCS variant",
                markdown_table(
                    ["Variant", "Success n (%)", "Active dev (min)", "Machine (min)", "End-to-end (min)", "Dev saved (min)"],
                    rows_md,
                ),
            )
        ]
        if handbacks.get("available"):
            table_md = []
            for direction, stats in handbacks["per_direction"].items():
                table_md.append(
                    [
                        direction,
                        stats["events"],
                        f"{stats['sufficient']}/{stats['insufficient']}/{stats['insufficient_material']}",
                        f"{fmt(stats['annotator_agreement_pct'])}%",
                        fmt(stats["kappa"], 3),
                    ]
                )
            sections.append(
                (
                    "Sufficiency of handback grounds",
                    markdown_table(
                        ["Direction", "Events", "Sufficient/insufficient/insufficient material", "Agreement", "kappa"],
                        table_md,
                    ),
                )
            )
        write_markdown(directory / "rq3_report.md", "RQ3 -- Adjusting delegation", sections)
    return payload


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="RQ3: adjusting delegation during repair")
    parser.add_argument("--sessions", required=True)
    parser.add_argument("--handbacks", default=None, help="handback annotations JSONL")
    parser.add_argument("--out", default="results/rq3")
    args = parser.parse_args(argv)

    from experiments.runner import load_session_records

    rows = [record.to_dict() for record in load_session_records(args.sessions)]
    payload = analyze(
        rows,
        handback_rows=load_rows(args.handbacks) if args.handbacks else (),
        out_dir=args.out,
    )
    print(json.dumps({"question": payload["question"], "sessions": len(rows)}, indent=2))
    print(f"wrote results to {args.out}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
