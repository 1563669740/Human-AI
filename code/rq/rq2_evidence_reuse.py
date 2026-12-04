"""RQ2 -- Deciding which evidence remains applicable during repair.

Question: compared with other methods, does ESR more accurately retain evidence
that still supports current judgments or verification, and does it reduce
active developer time over the entire repair?

The analysis has four parts, mirroring Section 4.4:

1. **Repair outcomes** per evidence-update method (full ESR, module
   deactivation, dependency tracking + manual review, manual updates).  This
   reproduces the shape of Table 3 and, on held-out tasks, Table 4.
2. **Review signals**: precision and recall of the four signals against
   prespecified annotations, excluding unclassifiable windows.
3. **Evidence-to-judgment links**: required links covered before and after the
   developer checks, the error proportion among listed links, coverage of
   judgment-premise links, requirements marked unmet despite sufficient
   support, and the developer check time.
4. **Applicability decisions**: false deactivation / false retention for full
   ESR and module-level deactivation, with the bounds implied by indeterminate
   records.
5. **Scenario tests**: incremental updating versus recomputation from all
   records, the missing-verification-item configuration, and the three removed
   rules (see :mod:`experiments.scenarios`).

Input formats (JSONL, one object per line)
------------------------------------------
``signals.jsonl``
    ``{"window_id", "signal", "requires_review" (true/false/null), "detected"}``
``links.jsonl``
    ``{"link_id", "category" ("general"|"premise"), "required", "listed_by_model",
    "listed_after_checks", "correct_after_checks"}``
    plus optional rows ``{"kind": "supported_marked_unmet"}``
``record_applicability.jsonl``
    ``{"record_id", "method", "truth" ("valid"|"invalid"|"indeterminate"),
    "decision" ("retained"|"deactivated")}``
``process.jsonl``
    ``{"session_id", "premise_invalidated", "execution_conditions_valid"}``
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from .report import ensure_dir, fmt, markdown_table, write_csv, write_json, write_markdown
from .stats import load_rows, mean_of

__all__ = [
    "ESR_METHODS",
    "METHOD_LABELS",
    "analyze_sessions",
    "analyze_signals",
    "analyze_links",
    "analyze_record_applicability",
    "analyze_process",
    "run_scenario_tests",
    "analyze",
    "main",
]

ESR_METHODS = (
    "rq2_full_esr",
    "rq2_module_deactivation",
    "rq2_dependency_manual",
    "rq2_manual_updates",
)

METHOD_LABELS = {
    "rq2_full_esr": "Full ESR",
    "rq2_module_deactivation": "Module deactivation",
    "rq2_dependency_manual": "Dependency tracking + manual review",
    "rq2_manual_updates": "Manual updates",
    "full_esr": "Full ESR",
    "module_deactivation": "Module deactivation",
    "dependency_manual": "Dependency tracking + manual review",
    "manual_updates": "Manual updates",
}


# ---------------------------------------------------------------------------
# 1. repair outcomes
# ---------------------------------------------------------------------------
def analyze_sessions(rows: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    usable = [r for r in rows if r.get("method") in ESR_METHODS and r.get("success") is not None]
    table: List[Dict[str, Any]] = []
    reference = None
    for method in ESR_METHODS:
        subset = [r for r in usable if r.get("method") == method]
        sessions = len(subset)
        successes = sum(1 for r in subset if r.get("success"))
        rate = 100.0 * successes / sessions if sessions else 0.0
        time = mean_of(subset, "active_dev_min")
        machine = mean_of(subset, "machine_min")
        record = {
            "method": method,
            "label": METHOD_LABELS[method],
            "sessions": sessions,
            "successes": successes,
            "success_pct": rate,
            "mean_active_dev_min": time,
            "mean_machine_min": machine,
        }
        if method == "rq2_full_esr":
            reference = record
        table.append(record)
    if reference is not None:
        for record in table:
            if record["method"] == "rq2_full_esr":
                record["success_gain_pp"] = 0.0
                record["time_saved_min"] = 0.0
            else:
                record["success_gain_pp"] = round(record["success_pct"] - reference["success_pct"], 2)
                record["time_saved_min"] = round(reference["mean_active_dev_min"] - record["mean_active_dev_min"], 2)
    held_out: Dict[str, Any] = {}
    for dataset in ("live", "verified"):
        subset = [r for r in usable if str(r.get("dataset", "")).lower() == dataset]
        if not subset:
            continue
        per_method = {}
        for method in ("rq2_full_esr", "rq2_dependency_manual"):
            group = [r for r in subset if r.get("method") == method]
            if not group:
                continue
            successes = sum(1 for r in group if r.get("success"))
            per_method[method] = {
                "sessions": len(group),
                "successes": successes,
                "success_pct": 100.0 * successes / len(group) if group else 0.0,
                "mean_active_dev_min": mean_of(group, "active_dev_min"),
            }
        if len(per_method) == 2:
            full = per_method["rq2_full_esr"]
            control = per_method["rq2_dependency_manual"]
            held_out[dataset] = {
                "full_esr": full,
                "control": control,
                "success_gain_pp": round(full["success_pct"] - control["success_pct"], 2),
                "time_saved_min": round(control["mean_active_dev_min"] - full["mean_active_dev_min"], 2),
            }
    return {"table": table, "held_out": held_out}


# ---------------------------------------------------------------------------
# 2. review signals
# ---------------------------------------------------------------------------
def analyze_signals(rows: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    if not rows:
        return {"available": False, "reason": "no signal annotations supplied"}
    by_signal: Dict[str, Dict[str, int]] = {}
    unclassifiable = 0
    for row in rows:
        answer = row.get("requires_review")
        if answer is None or str(answer).lower() in ("", "none", "null"):
            unclassifiable += 1
            continue
        requires = bool(answer)
        detected = bool(row.get("detected"))
        signal = str(row.get("signal", "unknown"))
        stats = by_signal.setdefault(signal, {"tp": 0, "fp": 0, "fn": 0, "tn": 0})
        if requires and detected:
            stats["tp"] += 1
        elif requires and not detected:
            stats["fn"] += 1
        elif not requires and detected:
            stats["fp"] += 1
        else:
            stats["tn"] += 1
    table: List[Dict[str, Any]] = []
    total = {"tp": 0, "fp": 0, "fn": 0, "tn": 0}
    for signal, stats in sorted(by_signal.items()):
        for key in total:
            total[key] += stats[key]
        precision = stats["tp"] / (stats["tp"] + stats["fp"]) if (stats["tp"] + stats["fp"]) else 0.0
        recall = stats["tp"] / (stats["tp"] + stats["fn"]) if (stats["tp"] + stats["fn"]) else 0.0
        table.append(
            {
                "signal": signal,
                "windows": sum(stats.values()),
                "true_positives": stats["tp"],
                "false_positives": stats["fp"],
                "false_negatives": stats["fn"],
                "precision_pct": 100.0 * precision,
                "recall_pct": 100.0 * recall,
            }
        )
    precision = total["tp"] / (total["tp"] + total["fp"]) if (total["tp"] + total["fp"]) else 0.0
    recall = total["tp"] / (total["tp"] + total["fn"]) if (total["tp"] + total["fn"]) else 0.0
    return {
        "available": True,
        "windows": sum(total.values()),
        "unclassifiable_windows": unclassifiable,
        "overall_precision_pct": 100.0 * precision,
        "overall_recall_pct": 100.0 * recall,
        "precision_range_pct": (
            [min(r["precision_pct"] for r in table), max(r["precision_pct"] for r in table)] if table else []
        ),
        "recall_range_pct": (
            [min(r["recall_pct"] for r in table), max(r["recall_pct"] for r in table)] if table else []
        ),
        "by_signal": table,
    }


# ---------------------------------------------------------------------------
# 3. evidence links
# ---------------------------------------------------------------------------
def analyze_links(rows: Sequence[Dict[str, Any]], *, check_minutes: Optional[float] = None) -> Dict[str, Any]:
    if not rows:
        return {"available": False, "reason": "no link annotations supplied"}
    required = [r for r in rows if bool(r.get("required")) and r.get("kind") != "supported_marked_unmet"]
    premise = [r for r in required if str(r.get("category", "")).lower() == "premise"]
    listed_model = [r for r in rows if bool(r.get("listed_by_model"))]
    listed_after = [r for r in rows if bool(r.get("listed_after_checks"))]
    covered_model = [r for r in required if bool(r.get("listed_by_model"))]
    covered_after = [r for r in required if bool(r.get("listed_after_checks"))]
    errors_model = [r for r in listed_model if not bool(r.get("correct_after_checks", True))]
    errors_after = [r for r in listed_after if not bool(r.get("correct_after_checks", True))]

    def pct(numerator: int, denominator: int) -> float:
        return 100.0 * numerator / denominator if denominator else 0.0

    premise_model = [r for r in premise if bool(r.get("listed_by_model"))]
    premise_after = [r for r in premise if bool(r.get("listed_after_checks"))]
    unmet_rows = [r for r in rows if r.get("kind") == "supported_marked_unmet"]
    return {
        "available": True,
        "required_links": len(required),
        "covered_by_model": len(covered_model),
        "covered_after_checks": len(covered_after),
        "coverage_model_pct": pct(len(covered_model), len(required)),
        "coverage_after_pct": pct(len(covered_after), len(required)),
        "listed_by_model": len(listed_model),
        "listed_after_checks": len(listed_after),
        "errors_among_model_links_pct": pct(len(errors_model), len(listed_model)),
        "errors_among_checked_links_pct": pct(len(errors_after), len(listed_after)),
        "premise_links": len(premise),
        "premise_covered_model_pct": pct(len(premise_model), len(premise)),
        "premise_covered_after_pct": pct(len(premise_after), len(premise)),
        "supported_requirements_marked_unmet": len(unmet_rows),
        "developer_check_minutes_per_session": check_minutes,
    }


# ---------------------------------------------------------------------------
# 4. applicability decisions
# ---------------------------------------------------------------------------
def analyze_record_applicability(rows: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    if not rows:
        return {"available": False, "reason": "no sampled records supplied"}
    methods = sorted({str(r.get("method")) for r in rows})
    output: Dict[str, Any] = {"available": True, "methods": {}}
    for method in methods:
        subset = [r for r in rows if str(r.get("method")) == method]
        valid = [r for r in subset if r.get("truth") == "valid"]
        invalid = [r for r in subset if r.get("truth") == "invalid"]
        indeterminate = [r for r in subset if r.get("truth") == "indeterminate"]
        deactivated = [r for r in subset if r.get("decision") == "deactivated"]
        retained = [r for r in subset if r.get("decision") == "retained"]
        false_deact = [r for r in valid if r.get("decision") == "deactivated"]
        false_retain = [r for r in invalid if r.get("decision") == "retained"]
        indet_deact = [r for r in indeterminate if r.get("decision") == "deactivated"]
        indet_retain = [r for r in indeterminate if r.get("decision") == "retained"]

        def pct(numerator: int, denominator: int) -> float:
            return 100.0 * numerator / denominator if denominator else 0.0

        output["methods"][method] = {
            "records": len(subset),
            "valid": len(valid),
            "invalid": len(invalid),
            "indeterminate": len(indeterminate),
            "false_deactivation": len(false_deact),
            "false_deactivation_pct": pct(len(false_deact), len(valid)),
            "false_deactivation_upper_pct": pct(
                len(false_deact) + len(indet_deact), len(valid) + len(indeterminate)
            ),
            "false_retention": len(false_retain),
            "false_retention_pct": pct(len(false_retain), len(invalid)),
            "false_retention_upper_pct": pct(
                len(false_retain) + len(indet_retain), len(invalid) + len(indeterminate)
            ),
            "retained": len(retained),
            "deactivated": len(deactivated),
        }
    return output


def analyze_process(rows: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    if not rows:
        return {"available": False, "reason": "no process annotations supplied"}
    sessions = len(rows)
    premise_invalidated = [r for r in rows if bool(r.get("premise_invalidated"))]
    execution_valid = [r for r in premise_invalidated if bool(r.get("execution_conditions_valid"))]
    return {
        "available": True,
        "sessions": sessions,
        "premise_invalidated_sessions": len(premise_invalidated),
        "premise_invalidated_with_valid_execution": len(execution_valid),
        "note": "premise changes that execution-condition tracking alone would miss",
    }


# ---------------------------------------------------------------------------
# 5. scenarios
# ---------------------------------------------------------------------------
def run_scenario_tests(max_depth: int = 6) -> Dict[str, Any]:
    try:
        from experiments.scenarios import run_scenarios

        return run_scenarios(max_depth=max_depth)
    except Exception as exc:  # pragma: no cover - defensive
        return {"available": False, "reason": str(exc)}


# ---------------------------------------------------------------------------
# orchestration
# ---------------------------------------------------------------------------
def _session_markdown(result: Dict[str, Any]) -> str:
    rows = [
        [
            entry["label"],
            entry["sessions"],
            f"{entry['successes']} ({fmt(entry['success_pct'], 1)})",
            fmt(entry["mean_active_dev_min"], 1),
            fmt(entry.get("success_gain_pp", 0.0), 1),
            fmt(entry.get("time_saved_min", 0.0), 1),
        ]
        for entry in result["table"]
    ]
    return markdown_table(
        ["Update method", "Sessions", "Success n (%)", "Time (min)", "Gain (pp)", "Time saved (min)"],
        rows,
    )


def analyze(
    rows: Sequence[Dict[str, Any]],
    *,
    signal_rows: Sequence[Dict[str, Any]] = (),
    link_rows: Sequence[Dict[str, Any]] = (),
    record_rows: Sequence[Dict[str, Any]] = (),
    process_rows: Sequence[Dict[str, Any]] = (),
    check_minutes: Optional[float] = None,
    run_scenarios: bool = True,
    max_depth: int = 6,
    out_dir: Optional[str | Path] = None,
) -> Dict[str, Any]:
    sessions = analyze_sessions(rows)
    signals = analyze_signals(signal_rows)
    links = analyze_links(link_rows, check_minutes=check_minutes)
    records = analyze_record_applicability(record_rows)
    process = analyze_process(process_rows)
    scenarios = run_scenario_tests(max_depth) if run_scenarios else {"available": False, "reason": "skipped"}
    payload = {
        "question": "RQ2 evidence reuse",
        "sessions": sessions,
        "signals": signals,
        "links": links,
        "records": records,
        "process": process,
        "scenarios": scenarios,
    }
    if out_dir is not None:
        directory = ensure_dir(out_dir)
        write_csv(directory / "rq2_sessions.csv", sessions["table"])
        write_json(directory / "rq2_signals.json", signals)
        write_json(directory / "rq2_links.json", links)
        write_json(directory / "rq2_records.json", records)
        write_json(directory / "rq2_process.json", process)
        write_json(directory / "rq2_scenarios.json", scenarios)
        write_json(directory / "rq2_summary.json", payload)
        sections = [("Repair outcomes by evidence-update method", _session_markdown(sessions))]
        if signals.get("available"):
            sections.append(
                (
                    "Review signals",
                    f"Windows: {signals['windows']} (excluded as unclassifiable: "
                    f"{signals['unclassifiable_windows']}).\n\n"
                    f"Precision {fmt(signals['overall_precision_pct'])}%, "
                    f"recall {fmt(signals['overall_recall_pct'])}%.",
                )
            )
        if links.get("available"):
            sections.append(
                (
                    "Evidence-to-judgment links",
                    f"Required links covered: {fmt(links['coverage_model_pct'])}% by the model, "
                    f"{fmt(links['coverage_after_pct'])}% after developer checks; "
                    f"errors {fmt(links['errors_among_model_links_pct'])}% -> "
                    f"{fmt(links['errors_among_checked_links_pct'])}%.",
                )
            )
        if records.get("available"):
            rows_md = []
            for method, stats in records["methods"].items():
                rows_md.append(
                    [
                        METHOD_LABELS.get(method, method),
                        stats["valid"],
                        f"{stats['false_deactivation']} ({fmt(stats['false_deactivation_pct'])}%)",
                        stats["invalid"],
                        f"{stats['false_retention']} ({fmt(stats['false_retention_pct'])}%)",
                    ]
                )
            sections.append(
                (
                    "Applicability decisions",
                    markdown_table(
                        ["Method", "Applicable", "False deactivation", "Invalid", "False retention"], rows_md
                    ),
                )
            )
        if scenarios.get("available", True) and "rule_removal" in scenarios:
            lines = []
            for name, info in scenarios["rule_removal"]["configs"].items():
                lines.append(
                    f"- {name}: shortest erroneous handback "
                    f"{info['shortest_erroneous_length']} event(s)"
                )
            sections.append(("Rule-removal scenarios", "\n".join(lines)))
        write_markdown(directory / "rq2_report.md", "RQ2 -- Evidence reuse", sections)
    return payload


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="RQ2: which evidence remains applicable")
    parser.add_argument("--sessions", required=True, help="sessions.jsonl")
    parser.add_argument("--signals", default=None, help="signal annotations JSONL")
    parser.add_argument("--links", default=None, help="link annotations JSONL")
    parser.add_argument("--records", default=None, help="sampled record annotations JSONL")
    parser.add_argument("--process", default=None, help="process annotations JSONL")
    parser.add_argument("--check-minutes", type=float, default=None, help="developer minutes per session for link checks")
    parser.add_argument("--no-scenarios", action="store_true", help="skip the scenario enumeration")
    parser.add_argument("--max-depth", type=int, default=6)
    parser.add_argument("--out", default="results/rq2")
    args = parser.parse_args(argv)

    from experiments.runner import load_session_records

    rows = [record.to_dict() for record in load_session_records(args.sessions)]
    payload = analyze(
        rows,
        signal_rows=load_rows(args.signals) if args.signals else (),
        link_rows=load_rows(args.links) if args.links else (),
        record_rows=load_rows(args.records) if args.records else (),
        process_rows=load_rows(args.process) if args.process else (),
        check_minutes=args.check_minutes,
        run_scenarios=not args.no_scenarios,
        max_depth=args.max_depth,
        out_dir=args.out,
    )
    print(json.dumps({"question": payload["question"], "sessions": len(rows)}, indent=2))
    print(f"wrote results to {args.out}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
