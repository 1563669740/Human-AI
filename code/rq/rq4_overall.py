"""RQ4 -- Performance of the complete framework on held-out tasks.

Question: compared with other methods, does the complete framework achieve
better repair outcomes with less developer time on held-out tasks, and can
incoming developers verify the repair records more efficiently?

Two analyses are implemented.

Repair performance (Section 4.6)
    Success, success counts and mean active developer time for the eight
    methods on SWE-bench-Live and SWE-bench Verified; the success-rate
    difference and developer time saved relative to fixed shared control and
    HULA; and the sensitivity analyses (participant resampling with tasks
    held fixed, adjustment for execution order and prior experience, and the
    subset of participants who took no part in earlier studies).

Record checking (Section 4.6, Table 7)
    Incoming developers answer six questions from the final record within 8
    minutes.  A fully correct answer scores the actual response time; any
    wrong or unfinished answer scores 8 minutes.  ``T*`` is the scored time.
    The comparison uses 20,000 crossed resamples over tasks, original repair
    participants and checkers, and the two primary tests use a one-sided 0.025
    level after Bonferroni correction.

Record-check input format (JSONL)::

    {"check_id", "dataset" ("live"|"verified"), "method" ("framework"|"rehac"),
     "task_id", "repair_participant_id", "checker_id",
     "correct": true, "response_time_min": 3.1,
     "order": 1, "checker_experience_years": 3.0, "naive": true}
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np

from .report import ensure_dir, fmt, markdown_table, write_csv, write_json, write_markdown
from .stats import (
    bonferroni,
    cluster_bootstrap_mean,
    crossed_bootstrap,
    load_rows,
    mean_of,
    ols,
    success_rate,
)

__all__ = [
    "METHODS",
    "METHOD_LABELS",
    "SCORED_TIME_CAP",
    "analyze_methods",
    "primary_comparisons",
    "sensitivity_analyses",
    "analyze_record_checks",
    "analyze",
    "main",
]

METHODS: Tuple[str, ...] = (
    "full_framework",
    "fixed_ai_led",
    "fixed_shared",
    "fixed_human_led",
    "developer_choice",
    "swe_agent",
    "hula",
    "rehac",
)

METHOD_LABELS = {
    "full_framework": "Full framework",
    "fixed_ai_led": "Fixed AI-led",
    "fixed_shared": "Fixed shared",
    "fixed_human_led": "Fixed human-led",
    "developer_choice": "Developer choice",
    "swe_agent": "SWE-agent",
    "hula": "HULA",
    "rehac": "ReHAC",
    "framework": "Full framework",
}

#: "incorrect or incomplete answers scored 8 minutes"
SCORED_TIME_CAP = 8.0


def _method_key(row: Dict[str, Any]) -> str:
    method = str(row.get("method", ""))
    if method == "framework":
        return "full_framework"
    return method


def analyze_methods(rows: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """Success and developer time per dataset and method."""

    datasets = sorted({str(r.get("dataset", "live")).lower() for r in rows})
    output: Dict[str, Any] = {"datasets": {}}
    for dataset in datasets:
        dataset_rows = [r for r in rows if str(r.get("dataset", "live")).lower() == dataset]
        table: List[Dict[str, Any]] = []
        for method in METHODS:
            subset = [r for r in dataset_rows if _method_key(r) == method and r.get("success") is not None]
            successes, total = success_rate(subset)
            if total == 0:
                continue
            table.append(
                {
                    "method": method,
                    "label": METHOD_LABELS[method],
                    "sessions": total,
                    "successes": successes,
                    "success_pct": 100.0 * successes / total,
                    "mean_active_dev_min": mean_of(subset, "active_dev_min"),
                    "mean_machine_min": mean_of(subset, "machine_min"),
                    "mean_end_to_end_min": mean_of(subset, "end_to_end_min"),
                }
            )
        output["datasets"][dataset] = {"table": table}
    return output


def primary_comparisons(methods: Dict[str, Any]) -> Dict[str, Any]:
    """The framework against fixed shared control and HULA, per dataset."""

    output: Dict[str, Any] = {}
    for dataset, payload in methods["datasets"].items():
        table = {entry["method"]: entry for entry in payload["table"]}
        framework = table.get("full_framework")
        if framework is None:
            continue
        comparisons = {}
        for comparator in ("fixed_shared", "hula", "fixed_human_led", "rehac", "fixed_ai_led", "swe_agent"):
            entry = table.get(comparator)
            if entry is None:
                continue
            comparisons[comparator] = {
                "success_diff_pp": round(framework["success_pct"] - entry["success_pct"], 2),
                "time_saved_min": round(entry["mean_active_dev_min"] - framework["mean_active_dev_min"], 2),
            }
        output[dataset] = {
            "framework": framework,
            "comparisons": comparisons,
            "primary": {
                "fixed_shared": comparisons.get("fixed_shared"),
                "hula": comparisons.get("hula"),
            },
        }
    return output


def sensitivity_analyses(rows: Sequence[Dict[str, Any]], *, n_boot: int = 2000) -> Dict[str, Any]:
    """Participant resampling, order/experience adjustment, naive participants."""

    usable = [r for r in rows if _method_key(r) in ("full_framework", "fixed_shared", "hula") and r.get("success") is not None]
    output: Dict[str, Any] = {"available": bool(usable)}
    if not usable:
        return output

    def time_statistic(rows_subset: Sequence[Dict[str, Any]], weights: np.ndarray) -> float:
        framework = [i for i, r in enumerate(rows_subset) if _method_key(r) == "full_framework"]
        comparator = [i for i, r in enumerate(rows_subset) if _method_key(r) == "hula"]
        if not framework or not comparator:
            return 0.0
        w = np.asarray(weights, dtype=float)
        wf = w[framework]
        wc = w[comparator]
        if wf.sum() == 0 or wc.sum() == 0:
            return 0.0
        tf = sum(float(rows_subset[i]["active_dev_min"]) * w[i] for i in framework) / wf.sum()
        tc = sum(float(rows_subset[i]["active_dev_min"]) * w[i] for i in comparator) / wc.sum()
        return float(tc - tf)

    boot = crossed_bootstrap(
        usable,
        time_statistic,
        cluster_keys=("participant_id",),
        n_boot=n_boot,
        seed=29,
        alternative="greater",
    )
    output["participant_resampling"] = {
        "comparison": "HULA minus full framework, developer minutes",
        "estimate": boot.to_dict(),
    }

    # adjustment for execution order and prior experience
    ordered = [r for r in usable if r.get("order") is not None or r.get("experience_years") is not None]
    if ordered:
        y = np.array([float(r["active_dev_min"]) for r in ordered])
        columns = [np.ones(len(ordered)), np.array([1.0 if _method_key(r) == "full_framework" else 0.0 for r in ordered])]
        names = ["intercept", "full_framework"]
        if all(r.get("order") is not None for r in ordered):
            columns.append(np.array([float(r["order"]) for r in ordered]))
            names.append("execution_order")
        if all(r.get("experience_years") is not None for r in ordered):
            columns.append(np.array([float(r["experience_years"]) for r in ordered]))
            names.append("experience_years")
        output["adjusted_model"] = ols(y, np.column_stack(columns), names)

    naive = [r for r in usable if bool(r.get("naive"))]
    if naive:
        output["naive_participants"] = {
            "sessions": len(naive),
            "hula_minus_framework_time_min": round(
                mean_of([r for r in naive if _method_key(r) == "hula"], "active_dev_min")
                - mean_of([r for r in naive if _method_key(r) == "full_framework"], "active_dev_min"),
                2,
            ),
        }
    return output


def _scored_time(row: Dict[str, Any]) -> float:
    if bool(row.get("correct")):
        return float(row.get("response_time_min") or 0.0)
    return SCORED_TIME_CAP


def _accuracy(rows: Sequence[Dict[str, Any]]) -> float:
    usable = [r for r in rows if r.get("correct") is not None]
    return 100.0 * sum(1 for r in usable if bool(r.get("correct"))) / len(usable) if usable else 0.0


def analyze_record_checks(rows: Sequence[Dict[str, Any]], *, n_boot: int = 20000) -> Dict[str, Any]:
    if not rows:
        return {"available": False, "reason": "no record-check observations supplied"}
    datasets = sorted({str(r.get("dataset", "live")).lower() for r in rows})
    output: Dict[str, Any] = {"available": True, "datasets": {}}
    for dataset in datasets:
        subset = [r for r in rows if str(r.get("dataset", "live")).lower() == dataset]
        framework = [r for r in subset if _method_key(r) == "full_framework"]
        comparator = [r for r in subset if _method_key(r) == "rehac"]
        entry: Dict[str, Any] = {
            "checks": len(subset),
            "checkers": len({str(r.get("checker_id")) for r in subset}),
            "tasks": len({str(r.get("task_id")) for r in subset}),
            "framework": {
                "checks": len(framework),
                "accuracy_pct": _accuracy(framework),
            },
            "rehac": {
                "checks": len(comparator),
                "accuracy_pct": _accuracy(comparator),
            },
        }
        entry["accuracy_diff_pp"] = round(entry["framework"]["accuracy_pct"] - entry["rehac"]["accuracy_pct"], 2)

        def scored_statistic(rows_subset: Sequence[Dict[str, Any]], weights: np.ndarray) -> float:
            w = np.asarray(weights, dtype=float)
            framework_idx = [i for i, r in enumerate(rows_subset) if _method_key(r) == "full_framework"]
            rehac_idx = [i for i, r in enumerate(rows_subset) if _method_key(r) == "rehac"]
            if not framework_idx or not rehac_idx:
                return 0.0
            wf = w[framework_idx]
            wr = w[rehac_idx]
            if wf.sum() == 0 or wr.sum() == 0:
                return 0.0
            tf = sum(_scored_time(rows_subset[i]) * w[i] for i in framework_idx) / wf.sum()
            tr = sum(_scored_time(rows_subset[i]) * w[i] for i in rehac_idx) / wr.sum()
            return float(tr - tf)

        boot = crossed_bootstrap(
            subset,
            scored_statistic,
            cluster_keys=("task_id", "repair_participant_id", "checker_id"),
            n_boot=n_boot,
            seed=41,
            alternative="greater",
        )
        entry["scored_time"] = {
            "framework_min": round(
                float(np.mean([_scored_time(r) for r in framework])) if framework else 0.0, 3
            ),
            "rehac_min": round(float(np.mean([_scored_time(r) for r in comparator])) if comparator else 0.0, 3),
            "difference": boot.to_dict(),
        }
        entry["primary_test"] = {
            "test": f"{dataset}: ReHAC scored time minus framework scored time > 0",
            "alpha_one_sided": bonferroni(0.05, 2),
            "p_value": boot.p_one_sided,
            "significant": bool(boot.p_one_sided < bonferroni(0.05, 2)),
        }
        output["datasets"][dataset] = entry
    return output


def analyze(
    rows: Sequence[Dict[str, Any]],
    *,
    check_rows: Sequence[Dict[str, Any]] = (),
    n_boot: int = 20000,
    out_dir: Optional[str | Path] = None,
) -> Dict[str, Any]:
    methods = analyze_methods(rows)
    comparisons = primary_comparisons(methods)
    sensitivity = sensitivity_analyses(rows, n_boot=min(n_boot, 4000))
    checks = analyze_record_checks(check_rows, n_boot=n_boot)
    payload = {
        "question": "RQ4 overall performance",
        "methods": methods,
        "comparisons": comparisons,
        "sensitivity": sensitivity,
        "record_checks": checks,
    }
    if out_dir is not None:
        directory = ensure_dir(out_dir)
        for dataset, payload_ds in methods["datasets"].items():
            write_csv(directory / f"rq4_methods_{dataset}.csv", payload_ds["table"])
        write_json(directory / "rq4_comparisons.json", comparisons)
        write_json(directory / "rq4_sensitivity.json", sensitivity)
        write_json(directory / "rq4_record_checks.json", checks)
        write_json(directory / "rq4_summary.json", payload)
        sections: List[Tuple[str, str]] = []
        for dataset, payload_ds in methods["datasets"].items():
            rows_md = [
                [
                    entry["label"],
                    f"{entry['successes']} ({fmt(entry['success_pct'])})",
                    fmt(entry["mean_active_dev_min"]),
                ]
                for entry in payload_ds["table"]
            ]
            sections.append(
                (
                    f"Repair performance -- {dataset}",
                    markdown_table(["Method", "Success n (%)", "Active dev time (min)"], rows_md),
                )
            )
        if comparisons:
            rows_md = []
            for dataset, payload_ds in comparisons.items():
                for comparator, values in payload_ds["comparisons"].items():
                    rows_md.append(
                        [
                            dataset,
                            METHOD_LABELS.get(comparator, comparator),
                            fmt(values["success_diff_pp"], 1),
                            fmt(values["time_saved_min"], 1),
                        ]
                    )
            sections.append(
                (
                    "Success-rate difference and developer time saved",
                    markdown_table(["Dataset", "Comparator", "Success diff (pp)", "Time saved (min)"], rows_md),
                )
            )
        if checks.get("available"):
            rows_md = []
            for dataset, info in checks["datasets"].items():
                rows_md.append(
                    [
                        dataset,
                        f"{info['framework']['checks']} ({fmt(info['framework']['accuracy_pct'])})",
                        f"{info['rehac']['checks']} ({fmt(info['rehac']['accuracy_pct'])})",
                        fmt(info["scored_time"]["framework_min"], 2),
                        fmt(info["scored_time"]["rehac_min"], 2),
                        fmt(info["scored_time"]["difference"]["point"], 2),
                        fmt(info["primary_test"]["p_value"], 4),
                    ]
                )
            sections.append(
                (
                    "Record checking",
                    markdown_table(
                        ["Dataset", "Framework correct (%)", "ReHAC correct (%)", "T* framework", "T* ReHAC", "Time saved", "p"],
                        rows_md,
                    ),
                )
            )
        write_markdown(directory / "rq4_report.md", "RQ4 -- Overall performance", sections)
    return payload


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="RQ4: overall performance on held-out tasks")
    parser.add_argument("--sessions", required=True)
    parser.add_argument("--record-checks", default=None, help="timed record-check observations JSONL")
    parser.add_argument("--n-boot", type=int, default=20000)
    parser.add_argument("--out", default="results/rq4")
    args = parser.parse_args(argv)

    from experiments.runner import load_session_records

    rows = [record.to_dict() for record in load_session_records(args.sessions)]
    payload = analyze(
        rows,
        check_rows=load_rows(args.record_checks) if args.record_checks else (),
        n_boot=args.n_boot,
        out_dir=args.out,
    )
    print(json.dumps({"question": payload["question"], "sessions": len(rows)}, indent=2))
    print(f"wrote results to {args.out}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
