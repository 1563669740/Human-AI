"""RQ1 -- Choosing the initial mode from task materials.

Question: compared with starting every task in the same mode, does choosing the
initial mode from task materials with CAR improve repair success or reduce
active developer time?

Design (Section 4.3): all groups use ESR to check whether evidence still
supports current judgments and RCS to adjust control under identical rules;
only the initial mode varies.  The low-context shared start and the high-context
AI-led start each pool 120 sessions on 60 tasks; the other starts have 60
sessions within their material condition.

Outputs
-------
``rq1_table.csv`` / ``.md``   success and developer time per (condition, start)
``rq1_contrasts.json``        the two primary contrasts and their difference
``rq1_model.json``            logistic model with task/participant random
                              intercepts and the Wald interaction test
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import numpy as np

from .report import ensure_dir, fmt, markdown_table, write_csv, write_json, write_markdown
from .stats import Estimate, cluster_robust_logit, glmm_logit, mean_difference, rate_difference, wald_test

__all__ = ["RQ1_METHODS", "analyze", "summarize", "contrasts", "fit_interaction_model", "main"]

RQ1_METHODS = ("rq1_car", "rq1_ai_start", "rq1_shared_start", "rq1_human_start")
START_ORDER = ("ai_led", "shared", "human_led")
CONDITIONS = ("low", "high")
CAR_CHOICE = {"low": "shared", "high": "ai_led"}


def _usable(rows: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [
        row
        for row in rows
        if row.get("method") in RQ1_METHODS
        and row.get("condition") in CONDITIONS
        and row.get("start_mode") in START_ORDER
        and row.get("success") is not None
    ]


def _subset(rows: Sequence[Dict[str, Any]], condition: str, start: str) -> List[Dict[str, Any]]:
    return [r for r in rows if r.get("condition") == condition and r.get("start_mode") == start]


def summarize(rows: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Descriptive table per material condition and starting mode."""

    table: List[Dict[str, Any]] = []
    for condition in CONDITIONS:
        for start in START_ORDER:
            subset = _subset(rows, condition, start)
            sessions = len(subset)
            successes = sum(1 for r in subset if r.get("success"))
            times = [float(r["active_dev_min"]) for r in subset if r.get("active_dev_min") is not None]
            machines = [float(r["machine_min"]) for r in subset if r.get("machine_min") is not None]
            end_to_end = [float(r["end_to_end_min"]) for r in subset if r.get("end_to_end_min") is not None]
            table.append(
                {
                    "condition": condition,
                    "start_mode": start,
                    "sessions": sessions,
                    "successes": successes,
                    "success_pct": 100.0 * successes / sessions if sessions else 0.0,
                    "mean_active_dev_min": sum(times) / len(times) if times else 0.0,
                    "mean_machine_min": sum(machines) / len(machines) if machines else 0.0,
                    "mean_end_to_end_min": sum(end_to_end) / len(end_to_end) if end_to_end else 0.0,
                    "car_choice": start == CAR_CHOICE[condition],
                }
            )
    return table


def _pick(rows: Sequence[Dict[str, Any]], condition: str, start: str) -> List[Dict[str, Any]]:
    return _subset(rows, condition, start)


def contrasts(rows: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """The two primary contrasts and the difference-in-differences."""

    low_ai = _pick(rows, "low", "ai_led")
    low_shared = _pick(rows, "low", "shared")
    high_ai = _pick(rows, "high", "ai_led")
    high_shared = _pick(rows, "high", "shared")

    low_rate = rate_difference(low_shared, low_ai)
    high_rate = rate_difference(high_ai, high_shared)
    low_time = mean_difference(low_shared, low_ai, "active_dev_min")
    high_time = mean_difference(high_ai, high_shared, "active_dev_min")

    # (AI - shared) difference across conditions, computed from raw rates
    def rate(subset: Sequence[Dict[str, Any]]) -> float:
        if not subset:
            return 0.0
        return 100.0 * sum(1 for r in subset if r.get("success")) / len(subset)

    did = (rate(high_ai) - rate(high_shared)) - (rate(low_ai) - rate(low_shared))

    result = {
        "low_context": {
            "shared_minus_ai_rate_pp": low_rate.to_dict(),
            "shared_time_saved_min": low_time.to_dict(),
        },
        "high_context": {
            "ai_minus_shared_rate_pp": high_rate.to_dict(),
            "ai_time_saved_min": high_time.to_dict(),
        },
        "difference_in_differences_pp": round(did, 3),
        "car_choice": CAR_CHOICE,
        "note": "success-rate differences are percentage points; positive time saved favours the first group",
    }
    return result


def _design_matrix(rows: Sequence[Dict[str, Any]]) -> tuple:
    """Build the fixed-effect design for the interaction model."""

    usable = [r for r in rows if r.get("success") is not None]
    y = np.array([1.0 if r["success"] else 0.0 for r in usable], dtype=float)
    names: List[str] = ["intercept", "high_context", "ai_start", "human_start"]
    columns: List[np.ndarray] = [
        np.ones(len(usable)),
        np.array([1.0 if r["condition"] == "high" else 0.0 for r in usable]),
        np.array([1.0 if r["start_mode"] == "ai_led" else 0.0 for r in usable]),
        np.array([1.0 if r["start_mode"] == "human_led" else 0.0 for r in usable]),
    ]
    high = columns[1]
    ai = columns[2]
    human = columns[3]
    names.extend(["high_context:ai_start", "high_context:human_start"])
    columns.extend([high * ai, high * human])

    repos = sorted({str(r.get("repo", "")) for r in usable})
    for repo in repos[1:]:
        names.append(f"repo[{repo}]")
        columns.append(np.array([1.0 if str(r.get("repo", "")) == repo else 0.0 for r in usable]))

    if any("difficulty_lines" in r for r in usable):
        difficulty = np.array([float(r.get("difficulty_lines") or 0.0) for r in usable])
        if difficulty.std() > 0:
            difficulty = (difficulty - difficulty.mean()) / difficulty.std()
            names.append("difficulty_z")
            columns.append(difficulty)

    if any("experience_years" in r for r in usable):
        experience = np.array([float(r.get("experience_years") or 0.0) for r in usable])
        if experience.std() > 0:
            experience = (experience - experience.mean()) / experience.std()
            names.append("experience_z")
            columns.append(experience)

    X = np.column_stack(columns)
    return y, X, names, usable


def fit_interaction_model(rows: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """Logistic regression with separate random intercepts for tasks/developers."""

    y, X, names, usable = _design_matrix(rows)
    if len(usable) < 10:
        return {"available": False, "reason": "fewer than 10 sessions"}

    task_codes: Dict[str, int] = {}
    tasks = np.array([task_codes.setdefault(str(r.get("task_id")), len(task_codes)) for r in usable])
    participant_codes: Dict[str, int] = {}
    participants = np.array(
        [participant_codes.setdefault(str(r.get("participant_id")), len(participant_codes)) for r in usable]
    )

    interaction_terms = [name for name in ("high_context:ai_start", "high_context:human_start") if name in names]
    result: Dict[str, Any] = {
        "available": True,
        "n": int(len(usable)),
        "n_tasks": int(tasks.max()) + 1,
        "n_participants": int(participants.max()) + 1,
        "terms": names,
        "interaction_terms": interaction_terms,
    }
    task_labels = [str(r.get("task_id")) for r in usable]
    participant_labels = [str(r.get("participant_id")) for r in usable]
    try:
        model = glmm_logit(
            y,
            X,
            group_names=("task", "participant"),
            groups=(tasks, participants),
            names=names,
        )
        boundary = max(model.variance_components.values()) > 3.0
        if not model.converged or boundary:
            raise RuntimeError(
                "random-intercept model did not converge or a variance component "
                "reached the boundary"
            )
        wald = model.wald(interaction_terms)
        result.update(
            {
                "model": "logistic with task and participant random intercepts (Laplace)",
                "converged": model.converged,
                "variance_components": model.variance_components,
                "loglik": round(model.loglik, 4),
                "coefficients": {name: round(float(b), 4) for name, b in zip(names, model.beta)},
                "wald": wald,
            }
        )
    except Exception as exc:  # pragma: no cover - numerical fallback
        beta, cov, converged = cluster_robust_logit(
            y,
            X,
            clusters=(task_labels, participant_labels),
            names=names,
        )
        indices = [names.index(term) for term in interaction_terms]
        chi2, df, p = wald_test(beta, cov, indices)
        result.update(
            {
                "model": "logistic regression with task- and participant-clustered "
                "robust standard errors (fallback)",
                "converged": converged,
                "coefficients": {name: round(float(b), 4) for name, b in zip(names, beta)},
                "wald": {"chi2": chi2, "df": df, "p": p, "terms": interaction_terms},
                "fallback_reason": str(exc),
            }
        )
    return result


def _table_markdown(table: Sequence[Dict[str, Any]]) -> str:
    rows = []
    for entry in table:
        rows.append(
            [
                entry["condition"],
                entry["start_mode"],
                entry["sessions"],
                entry["successes"],
                fmt(entry["success_pct"], 1),
                fmt(entry["mean_active_dev_min"], 1),
                fmt(entry["mean_machine_min"], 1),
                "yes" if entry["car_choice"] else "",
            ]
        )
    return markdown_table(
        ["Condition", "Start", "Sessions", "Successes", "Success (%)", "Active time (min)", "Machine (min)", "CAR choice"],
        rows,
    )


def analyze(rows: Sequence[Dict[str, Any]], out_dir: Optional[str | Path] = None) -> Dict[str, Any]:
    usable = _usable(rows)
    table = summarize(usable)
    contrast_result = contrasts(usable)
    model = fit_interaction_model(usable)
    payload = {
        "question": "RQ1 initial delegation",
        "sessions": len(usable),
        "table": table,
        "contrasts": contrast_result,
        "model": model,
    }
    if out_dir is not None:
        directory = ensure_dir(out_dir)
        write_csv(directory / "rq1_table.csv", table)
        write_json(directory / "rq1_contrasts.json", contrast_result)
        write_json(directory / "rq1_model.json", model)
        write_json(directory / "rq1_summary.json", payload)
        wald = model.get("wald", {}) if isinstance(model, dict) else {}
        wald_text = (
            f"Wald chi2({wald.get('df')}) = {fmt(wald.get('chi2'), 2)}, p = {fmt(wald.get('p'), 3)}"
            if wald
            else "not available"
        )
        sections = [
            ("Success and active developer time", _table_markdown(table)),
            (
                "Primary contrasts",
                "Low context: shared minus AI-led = "
                f"{fmt(contrast_result['low_context']['shared_minus_ai_rate_pp']['point'], 1)} pp; "
                f"time saved {fmt(contrast_result['low_context']['shared_time_saved_min']['point'], 1)} min.\n\n"
                "High context: AI-led minus shared = "
                f"{fmt(contrast_result['high_context']['ai_minus_shared_rate_pp']['point'], 1)} pp; "
                f"time saved {fmt(contrast_result['high_context']['ai_time_saved_min']['point'], 1)} min.\n\n"
                f"Difference-in-differences: {fmt(contrast_result['difference_in_differences_pp'], 1)} pp.",
            ),
            ("Interaction model", wald_text),
        ]
        write_markdown(directory / "rq1_report.md", "RQ1 -- Initial delegation", sections)
    return payload


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="RQ1: initial delegation from task materials")
    parser.add_argument("--sessions", required=True, help="sessions.jsonl written by the runner")
    parser.add_argument("--out", default="results/rq1", help="output directory")
    args = parser.parse_args(argv)

    from experiments.runner import load_session_records

    records = [record.to_dict() for record in load_session_records(args.sessions)]
    payload = analyze(records, out_dir=args.out)
    print(json.dumps({k: payload[k] for k in ("question", "sessions")}, indent=2))
    print(f"wrote results to {args.out}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
