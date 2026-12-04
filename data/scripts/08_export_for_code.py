"""Step 8 - export the collected selection in the shape code/experiments expects.

`code/experiments/tasks.py` can only select a stage when a repository has all
requested tasks; with the released data five repositories fall short, so its
`load_stage_tasks` raises.  These exports let the framework consume the
collected selection instead, without touching code/.

Outputs
  data/tasks/tasks_for_code.jsonl   RepairTask fields + stage/condition/pair_id
  data/repo_structure/repo_trees.json
        {repo: {snapshot_commit, tree: {module: [files]}, visible_test_paths,
                test_cmds}}  - feeds experiments.materials.build_materials(
                repo_tree=..., visible_test_paths=...)
"""
from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

import pandas as pd

from common import ROOT, load_task_records, write_json

STRUCT = ROOT / "repo_structure"


def module_tree(structure: dict, max_files: int = 60) -> dict[str, list[str]]:
    """Group the snapshot's Python files by directory -> {module: [file names]}."""
    groups: dict[str, list[str]] = defaultdict(list)
    for path in structure.get("file_tree", []):
        if not path.endswith(".py"):
            continue
        if "/" in path:
            directory, name = path.rsplit("/", 1)
        else:
            directory, name = ".", path
        groups[directory].append(name)
    tree = {}
    for directory, names in groups.items():
        if len(names) < 2 and directory == ".":
            continue
        tree[directory] = sorted(names)[:max_files]
    return tree


def main() -> None:
    tasks = load_task_records()
    out_rows = []
    trees = {}
    for p in sorted(STRUCT.glob("*.json")):
        if p.name == "index.json":
            continue
        s = json.loads(p.read_text(encoding="utf-8"))
        trees[s["repo"]] = {
            "snapshot_commit": s["snapshot_commit"],
            "tree": module_tree(s),
            "visible_test_paths": s.get("test_roots", []),
            "test_cmds": [],
            "test_cmd_style": s.get("test_cmd_style"),
            "test_cmd_template": s.get("test_cmd_template"),
        }

    for t in tasks:
        try:
            difficulty = json.loads(t.get("difficulty_raw") or "{}")
        except Exception:                                             # noqa: BLE001
            difficulty = {"raw": t.get("difficulty_raw")}
        if not isinstance(difficulty, dict) or not difficulty:
            difficulty = {}
        out_rows.append({
            # --- fields of experiments.tasks.RepairTask
            "instance_id": t["task_id"],
            "repo": t["repo"],
            "dataset": "live" if t["dataset"] == "SWE-bench-Live" else "verified",
            "problem_statement": t["problem_statement"],
            "base_commit": t["base_commit"],
            "fail_to_pass": list(t["FAIL_TO_PASS"]),
            "pass_to_pass": list(t["PASS_TO_PASS"]),
            "test_cmds": list(t.get("test_cmds") or []),
            "docker_image": t.get("docker_image") or "",
            "difficulty": difficulty,
            "created_at": str(t.get("created_at") or ""),
            "patch": t["patch"],
            # --- study fields of experiments.tasks.AssignedTask
            "stage": t["stage"],
            "condition": t["condition"],
            "pair_id": t["pair_id"],
            "repo_tree_file": "repo_structure/repo_trees.json",
            "visible_test_paths": trees.get(t["repo"], {}).get("visible_test_paths", []),
            "materials_low": f"materials/low_context/{t['task_id']}.json",
            "materials_high": f"materials/high_context/{t['task_id']}.json",
        })

    with (ROOT / "tasks" / "tasks_for_code.jsonl").open("w", encoding="utf-8") as fh:
        for row in out_rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")

    write_json(STRUCT / "repo_trees.json", trees)
    print(f"wrote tasks_for_code.jsonl ({len(out_rows)} tasks) and repo_trees.json "
          f"({len(trees)} repositories, "
          f"{sum(len(v['tree']) for v in trees.values())} modules)")


if __name__ == "__main__":
    main()
