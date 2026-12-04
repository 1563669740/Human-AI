"""Step 4 - write the task material bundles handed to participants.

low_context : issue report + pre-repair version + environment only
high_context: the same plus repository structure and testing instructions

Held-out ground truth (reference patch, test patch, targeted/regression test
lists, issue discussion) is written to data/heldout/ and never appears in a
material bundle.  A leak check at the end of this script asserts that.
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from common import ROOT, load_task_records, write_json

MAT = ROOT / "materials"
HELD = ROOT / "heldout"
STRUCT = ROOT / "repo_structure"

COLLECTED_AT = "2026-12-04T15:00:00+08:00"

LOW_INSTRUCTIONS = (
    "You receive the bug report and the pre-repair version of the repository. "
    "Locate the cause, agree on the intended behavior with your counterpart, and "
    "produce a patch. You may read the repository and run commands inside the "
    "provided environment. You may not consult the upstream fix, later discussion, "
    "or any evaluation tests."
)


def inventory(task: dict, level: str) -> list[dict]:
    items = [
        {"item": "issue_report", "type": "text", "source": task["dataset"],
         "version": task["task_id"], "recipient": ["developer", "agent"]},
        {"item": "repository_checkout", "type": "code", "source": task["repo"],
         "version": task["base_commit"], "recipient": ["developer", "agent"]},
    ]
    if task.get("docker_image"):
        items.append({"item": "execution_environment", "type": "container",
                      "source": "SWE-bench-Live docker image", "version": task["docker_image"],
                      "recipient": ["developer", "agent"]})
    if level == "high_context":
        items += [
            {"item": "repository_structure", "type": "text", "source": "repository snapshot",
             "version": task["structure_snapshot_commit"], "recipient": ["developer", "agent"]},
            {"item": "testing_instructions", "type": "text", "source": "repository snapshot",
             "version": task["structure_snapshot_commit"], "recipient": ["developer", "agent"]},
        ]
    return items


def testing_instructions(task: dict, struct: dict | None) -> dict:
    style = (struct or {}).get("test_cmd_style", "pytest")
    template = (struct or {}).get("test_cmd_template", "python -m pytest -rA <TEST_ID>")
    cmds = [c for c in task.get("test_cmds") or []]
    samples = (struct or {}).get("test_file_samples", []) or []
    # prefer real test modules over __init__.py / fixture data files
    modules = [s for s in samples
               if s.rsplit("/", 1)[-1].startswith("test_") or s.endswith("_test.py")]
    entry_points = (modules or samples)[:15]
    out = {
        "suite_command": cmds if cmds else [template.replace("<TEST_ID>", "").strip()],
        "single_test_template": template,
        "test_roots": (struct or {}).get("test_roots", []),
        "visible_test_entry_points": entry_points,
        "style_evidence": (struct or {}).get("test_cmd_evidence", []),
        "notes": [
            "Use the repository test configuration as shipped in this version.",
            "Do not modify test files that the issue does not require changing.",
        ],
    }
    return out


def structure_digest(struct: dict) -> dict:
    return {
        "snapshot_commit": struct["snapshot_commit"],
        "files_total": struct["files_total"],
        "python_files": struct["python_files"],
        "top_level": struct["top_level"][:25],
        "packages": struct["packages"][:25],
        "test_roots": struct["test_roots"],
        "test_files": struct["test_files"],
        "language_mix": struct["language_mix"][:8],
        "full_snapshot": f"repo_structure/{struct['repo'].replace('/', '__')}.json",
    }


def main() -> None:
    tasks = load_task_records()
    for sub in ("low_context", "high_context"):
        (MAT / sub).mkdir(parents=True, exist_ok=True)
    HELD.mkdir(parents=True, exist_ok=True)
    index = []

    structs = {}
    for p in STRUCT.glob("*.json"):
        if p.name == "index.json":
            continue
        s = json.loads(p.read_text(encoding="utf-8"))
        structs[s["repo"]] = s

    for t in tasks:
        repo = t["repo"]
        struct = structs.get(repo)
        if struct is None:
            raise RuntimeError(f"missing repository structure for {repo}")
        t2 = dict(t)
        t2["structure_snapshot_commit"] = struct["snapshot_commit"]

        base = {
            "task_id": t["task_id"],
            "dataset": t["dataset"],
            "repo": t["repo"],
            "base_commit": t["base_commit"],
            "created_at": str(t["created_at"]),
            "stage": t["stage"],
            "condition": t["condition"],
            "issue_report": t["problem_statement"],
            "instructions": LOW_INSTRUCTIONS,
            "environment": {"docker_image": t.get("docker_image"),
                            "rebuild_cmds": t.get("rebuild_cmds") or [],
                            "test_commands": t.get("test_cmds") or []},
        }

        low = {**base, "context_level": "low_context",
               "materials_inventory": inventory(t2, "low_context"),
               "materials_delivered_at": COLLECTED_AT}
        write_json(MAT / "low_context" / f"{t['task_id']}.json", low)

        high = {**base, "context_level": "high_context",
                "materials_inventory": inventory(t2, "high_context"),
                "materials_delivered_at": COLLECTED_AT,
                "repository_structure": structure_digest(struct),
                "testing_instructions": testing_instructions(t, struct),
                "pretest_prompt": ("Using the repository structure and testing instructions, "
                                   "locate the modules relevant to this report and the visible test "
                                   "entry points, and explain how the affected interfaces depend on "
                                   "each other before starting the repair.")}
        write_json(MAT / "high_context" / f"{t['task_id']}.json", high)

        held = {
            "task_id": t["task_id"],
            "dataset": t["dataset"],
            "repo": t["repo"],
            "base_commit": t["base_commit"],
            "evaluation_only": True,
            "warning": "Do not show these fields to repair participants before they submit.",
            "reference_patch": t["patch"],
            "test_patch": t["test_patch"],
            "FAIL_TO_PASS": list(t["FAIL_TO_PASS"]),
            "PASS_TO_PASS": list(t["PASS_TO_PASS"]),
            "issue_numbers": list(t.get("issue_numbers") or []),
            "pull_number": t.get("pull_number"),
            "commit_url": t.get("commit_url"),
            "hints_text": t.get("hints_text"),
            "all_hints_text": t.get("all_hints_text"),
            "hidden_test_plan": {
                "targeted_checks": "write independent tests for every behavior the issue names, "
                                   "not only the checks listed in FAIL_TO_PASS",
                "regression_checks": f"{t['p2p_count']} benchmark regression tests are recorded; "
                                     "add checks for the interfaces touched by the reference patch",
                "frozen_before_sessions": True,
            },
        }
        write_json(HELD / f"{t['task_id']}.json", held)

        index.append({"task_id": t["task_id"], "stage": t["stage"], "repo": t["repo"],
                      "condition": t["condition"], "dataset": t["dataset"],
                      "low_material": f"materials/low_context/{t['task_id']}.json",
                      "high_material": f"materials/high_context/{t['task_id']}.json",
                      "heldout": f"heldout/{t['task_id']}.json"})
    pd.DataFrame(index).to_csv(MAT / "index.csv", index=False, encoding="utf-8-sig")

    # ---- leak check -----------------------------------------------------
    forbidden = ("FAIL_TO_PASS", "PASS_TO_PASS", "test_patch", "reference_patch",
                 "hints_text", "test_cmds_only_do_not_show")
    leaks = []
    for p in list((MAT / "low_context").glob("*.json")) + list((MAT / "high_context").glob("*.json")):
        blob = p.read_text(encoding="utf-8")
        hits = [f for f in forbidden if f in blob]
        if hits:
            leaks.append((p.name, hits))
    if leaks:
        raise SystemExit(f"material leak detected: {leaks[:5]}")
    print(f"wrote {len(tasks)} low/high material pairs and {len(tasks)} held-out records; leak check clean")


if __name__ == "__main__":
    main()
