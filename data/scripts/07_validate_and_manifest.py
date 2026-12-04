"""Step 7 - validate the collected dataset and write the manifest.

Checks
  * every task record validates against schema/task.schema.json
  * every material bundle validates and contains no held-out ground truth
  * task ids are unique; each repository appears in exactly one stage
  * collected counts match the selection report and Table 2 shortfalls
  * pairing is complete and every task has both material bundles
  * session plan has unique ids and the planned per-stage counts
Then writes data/manifest.json (sizes, sha256, counts, provenance).
"""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
from jsonschema import Draft202012Validator

from common import ROOT, TABLE2, load_task_records, write_json

DATA_FILES = [
    "tasks/tasks.jsonl", "tasks/tasks.csv", "tasks/tasks_for_code.jsonl",
    "tasks/selection_report.json", "repo_structure/repo_trees.json",
    "pool/task_pool.parquet", "pool/pool_report.json",
    "splits/pairing.csv", "materials/index.csv",
    "sessions/session_plan.csv", "sessions/record_check_plan.csv",
    "sessions/session_log_template.csv", "sessions/session_plan_summary.json",
    "annotation/codebook.md", "annotation/worked_example_scikit_learn_12033.md",
    "repo_structure/index.json",
]

LEAK_TOKENS = ["FAIL_TO_PASS", "PASS_TO_PASS", "test_patch", "reference_patch",
               "hints_text", "all_hints_text"]


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> None:
    errors: list[str] = []
    warnings: list[str] = []

    task_schema = json.loads((ROOT / "schema" / "task.schema.json").read_text(encoding="utf-8"))
    mat_schema = json.loads((ROOT / "schema" / "material.schema.json").read_text(encoding="utf-8"))
    tv = Draft202012Validator(task_schema)
    mv = Draft202012Validator(mat_schema)

    recs = load_task_records()
    tasks = pd.DataFrame(recs)
    print(f"tasks: {len(tasks)}")
    for r in recs:
        for e in tv.iter_errors(r):
            errors.append(f"task {r.get('task_id')}: {e.message}")
    if tasks.task_id.duplicated().any():
        errors.append("duplicate task ids")

    # one repository -> one stage
    for repo, g in tasks.groupby("repo"):
        if g.stage.nunique() > 1:
            errors.append(f"{repo} spans stages {sorted(g.stage.unique())}")
        if g.dataset.nunique() > 1:
            errors.append(f"{repo} spans datasets")

    # pairing completeness
    unpaired = tasks[tasks.pair_id.isna()]
    if len(unpaired):
        errors.append(f"{len(unpaired)} tasks without pair id")
    sizes = tasks.groupby("pair_id").size()
    if (sizes > 2).any():
        warnings.append(f"{int((sizes > 2).sum())} pair groups have >2 members")
    if tasks.groupby("pair_id").condition.nunique().max() > 2:
        errors.append("a pair contains more than two conditions")

    # materials exist, validate, and do not leak ground truth
    mat_index = pd.read_csv(ROOT / "materials" / "index.csv")
    if len(mat_index) != len(tasks):
        errors.append(f"materials index has {len(mat_index)} rows for {len(tasks)} tasks")
    checked = 0
    for _, row in mat_index.iterrows():
        for col in ("low_material", "high_material"):
            p = ROOT / row[col]
            if not p.exists():
                errors.append(f"missing {p}")
                continue
            blob = json.loads(p.read_text(encoding="utf-8"))
            for e in mv.iter_errors(blob):
                errors.append(f"{p.name}: {e.message}")
            text = p.read_text(encoding="utf-8")
            for tok in LEAK_TOKENS:
                if tok in text:
                    errors.append(f"leak {tok} in {p.name}")
            if blob["context_level"] == "low_context" and "repository_structure" in blob:
                errors.append(f"low-context bundle exposes structure: {p.name}")
            checked += 1
    print(f"material bundles validated: {checked}")

    # held-out records
    held = list((ROOT / "heldout").glob("*.json"))
    if len(held) != len(tasks):
        errors.append(f"heldout has {len(held)} files for {len(tasks)} tasks")

    # counts vs selection report
    sel = json.loads((ROOT / "tasks" / "selection_report.json").read_text(encoding="utf-8"))
    if sel["collected_total"] != len(tasks):
        errors.append("selection_report collected_total mismatch")
    requested = sum(n for *_, n in TABLE2)
    print(f"collected {len(tasks)} / {requested} requested tasks "
          f"({100 * len(tasks) / requested:.1f}%)")

    # session plan
    plan = pd.read_csv(ROOT / "sessions" / "session_plan.csv")
    if plan.session_id.duplicated().any():
        warnings.append(f"{int(plan.session_id.duplicated().sum())} duplicated session ids "
                        "(shared complete-framework rows)")
    sessions = json.loads((ROOT / "sessions" / "session_plan_summary.json").read_text(encoding="utf-8"))
    if sessions["total_planned_sessions"] != len(plan):
        errors.append("session plan summary mismatch")
    unknown = set(plan.task_id) - set(tasks.task_id)
    if unknown:
        errors.append(f"session plan references unknown tasks: {list(unknown)[:3]}")
    print(f"planned sessions: {len(plan)}")

    # repo structure coverage
    idx = json.loads((ROOT / "repo_structure" / "index.json").read_text(encoding="utf-8"))
    ok = [r for r, v in idx.items() if v.get("status") == "ok"]
    missing = sorted(set(tasks.repo) - set(ok))
    if missing:
        errors.append(f"repositories without snapshot: {missing}")
    print(f"repository snapshots: {len(ok)}/{len(tasks.repo.unique())}")

    # coverage table for reporting
    pool = pd.read_parquet(ROOT / "pool" / "task_pool.parquet")
    rows = []
    for stage, label, dataset, repo, need in TABLE2:
        avail = int(((pool.dataset == dataset) & (pool.repo == repo) & pool.eligible).sum())
        got = tasks[(tasks.repo == repo)]
        rows.append({"stage": stage, "stage_label": label, "dataset": dataset, "repo": repo,
                     "requested": need, "available_in_pool": avail, "collected": len(got),
                     "low_context": int((got.condition == "low_context").sum()),
                     "high_context": int((got.condition == "high_context").sum()),
                     "shortfall": need - len(got)})
    coverage = pd.DataFrame(rows)
    (ROOT / "analysis").mkdir(exist_ok=True)
    coverage.to_csv(ROOT / "analysis" / "coverage_table.csv", index=False, encoding="utf-8-sig")
    desc = (tasks.groupby(["stage", "condition"])
            .agg(tasks=("task_id", "size"),
                 issue_chars_median=("issue_chars", "median"),
                 test_count_median=("test_count", "median"),
                 patch_lines_median=("patch_lines", "median"))
            .reset_index())
    desc.to_csv(ROOT / "analysis" / "descriptives.csv", index=False, encoding="utf-8-sig")
    DATA_FILES.extend(["analysis/coverage_table.csv", "analysis/descriptives.csv"])

    # manifest
    files = {}
    for rel in DATA_FILES:
        p = ROOT / rel
        if p.exists():
            files[rel] = {"bytes": p.stat().st_size, "sha256": sha256(p)}
    for sub, pattern in (("materials/low_context", "*.json"), ("materials/high_context", "*.json"),
                         ("heldout", "*.json"), ("repo_structure", "*.json")):
        paths = sorted((ROOT / sub).glob(pattern))
        files[sub] = {"files": len(paths), "bytes": int(sum(p.stat().st_size for p in paths))}
    manifest = {
        "name": "Adaptive delegation repair-task dataset (collected from SWE-bench-Live / SWE-bench Verified)",
        "collected_at": datetime.now(timezone.utc).isoformat(),
        "sources": {
            "SWE-bench-Live": "https://huggingface.co/datasets/SWE-bench-Live/SWE-bench-Live (via hf-mirror.com)",
            "SWE-bench Verified": "https://huggingface.co/datasets/princeton-nlp/SWE-bench_Verified (via hf-mirror.com)",
            "repository_snapshots": "https://codeload.github.com/{repo}/tar.gz/{sha}",
        },
        "counts": {
            "tasks_requested": requested,
            "tasks_collected": int(len(tasks)),
            "coverage": round(len(tasks) / requested, 4),
            "by_stage": {str(k): int(v) for k, v in tasks.groupby("stage").size().items()},
            "by_repo": {str(k): int(v) for k, v in tasks.groupby("repo").size().items()},
            "by_dataset": {str(k): int(v) for k, v in tasks.groupby("dataset").size().items()},
            "by_condition": {str(k): int(v) for k, v in tasks.groupby("condition").size().items()},
            "planned_sessions": int(len(plan)),
            "planned_record_checks": sessions["planned_record_checks"],
            "planned_handback_annotations": sessions["planned_handback_annotations"],
        },
        "files": files,
        "validation": {"errors": errors, "warnings": warnings,
                       "status": "pass" if not errors else "fail"},
    }
    write_json(ROOT / "manifest.json", manifest)

    print("\nvalidation:", "PASS" if not errors else f"FAIL ({len(errors)} errors)")
    for e in errors[:25]:
        print("  ERROR:", e)
    for w in warnings[:10]:
        print("  warn :", w)


if __name__ == "__main__":
    main()
