"""Step 2 - select the Table-2 task set and create the material-condition pairing.

Implements the design of Section 4.1:
  * per repository, take up to the requested number of eligible tasks
  * pair tasks within a repository on (test count, issue length, module size)
  * randomise which member of a pair goes to the low-context vs high-context group

Because Live exposes no test-runtime field, the number of targeted tests
(FAIL_TO_PASS + PASS_TO_PASS) is used as the runtime proxy and the reference
patch size as the module-size proxy; both proxies and the deviation from the
paper are recorded in data/tasks/selection_report.json.

Outputs: data/tasks/tasks.jsonl, tasks.csv, selection_report.json,
         data/splits/pairing.csv
"""
from __future__ import annotations

import math
import random
from pathlib import Path

import numpy as np
import pandas as pd

from common import ROOT, TABLE2, SEED, write_json

POOL = ROOT / "pool" / "task_pool.parquet"
TASKS_DIR = ROOT / "tasks"
SPLITS = ROOT / "splits"

FEATURES = ["test_count", "issue_chars", "patch_lines"]


def zscore(s: pd.Series) -> pd.Series:
    sd = s.std(ddof=0)
    return (s - s.mean()) / sd if sd and not math.isnan(sd) else s * 0.0


def pair_repo(df: pd.DataFrame, rng: random.Random) -> pd.DataFrame:
    """Nearest-neighbour pairing in standardised (test count, issue length,
    module size) space, then a balanced random assignment of the pair members."""
    df = df.copy()
    for f in FEATURES:
        df[f"z_{f}"] = zscore(df[f].astype(float))
    Z = df[[f"z_{f}" for f in FEATURES]].to_numpy()

    # greedy nearest-neighbour matching, deterministic order by instance_id
    order = list(np.argsort(df.instance_id.to_numpy()))
    unpaired = set(range(len(df)))
    pairs: list[tuple[int, int]] = []
    while len(unpaired) >= 2:
        anchor = next(i for i in order if i in unpaired)
        cand = [j for j in unpaired if j != anchor]
        near = min(cand, key=lambda j: (float(np.linalg.norm(Z[anchor] - Z[j])), df.instance_id.iloc[j]))
        pairs.append((anchor, near))
        unpaired -= {anchor, near}
    leftover = sorted(unpaired)

    # balanced random flip: try several assignments, keep the most balanced
    best, best_score = None, float("inf")
    for _ in range(400):
        flip = [rng.random() < 0.5 for _ in pairs]
        rows = []
        for (a, b), f in zip(pairs, flip):
            rows += [(a, "high_context" if f else "low_context"),
                     (b, "low_context" if f else "high_context")]
        lows = [i for i, c in rows if c == "low_context"]
        highs = [i for i, c in rows if c == "high_context"]
        score = 0.0
        for k in range(len(FEATURES)):
            if len(lows) > 1 and len(highs) > 1:
                score += (Z[lows, k].mean() - Z[highs, k].mean()) ** 2
        if score < best_score:
            best, best_score = rows, score

    cond = {i: c for i, c in best}
    for i in leftover:
        cond[i] = "low_context" if sum(c == "low_context" for c in cond.values()) <= \
            sum(c == "high_context" for c in cond.values()) else "high_context"
    df["condition"] = [cond[i] for i in range(len(df))]
    df["pair_id"] = [f"{df.repo.iloc[0]}::P{i+1:03d}" for i in range(len(df))]
    df["pair_distance"] = np.nan
    for k, (a, b) in enumerate(pairs):
        pid = f"{df.repo.iloc[0]}::P{k+1:03d}"
        df.loc[df.index[[a, b]], "pair_distance"] = round(float(np.linalg.norm(Z[a] - Z[b])), 4)
    return df


def main() -> None:
    TASKS_DIR.mkdir(parents=True, exist_ok=True)
    SPLITS.mkdir(parents=True, exist_ok=True)
    pool = pd.read_parquet(POOL)

    selected, shortfall = [], {}
    for stage, label, dataset, repo, need in TABLE2:
        cand = pool[(pool.dataset == dataset) & (pool.repo == repo) & pool.eligible]
        cand = cand.sort_values("instance_id")
        k = min(need, len(cand))
        if k < need:
            shortfall[f"{dataset}::{repo}"] = {"requested": need, "collected": k,
                                               "reason": "all eligible instances already in the released pool"}
        rng = random.Random(f"{SEED}:{repo}:select")
        picked = cand.sample(n=k, random_state=rng.randint(0, 2**31)).copy()
        picked["stage"] = stage
        picked["stage_label"] = label
        picked["requested_count"] = need
        selected.append(picked)

    tasks = pd.concat(selected, ignore_index=True)
    tasks["task_id"] = tasks.instance_id

    paired = []
    for repo, g in tasks.groupby("repo", sort=True):
        rng = random.Random(f"{SEED}:{repo}:assign")
        paired.append(pair_repo(g, rng))
    tasks = pd.concat(paired, ignore_index=True)

    # balance: unpaired leftovers go to the smaller condition of their stage
    for stage, g in tasks.groupby("stage"):
        unpaired = g[g.condition.isna()]
        if len(unpaired):
            n_low = int((g.condition == "low_context").sum())
            n_high = int((g.condition == "high_context").sum())
            for idx, (_, row) in enumerate(unpaired.iterrows()):
                cond = "low_context" if n_low <= n_high else "high_context"
                tasks.loc[tasks.task_id == row.task_id, "condition"] = cond
                if cond == "low_context":
                    n_low += 1
                else:
                    n_high += 1

    tasks = tasks.sort_values(["stage", "repo", "condition", "task_id"]).reset_index(drop=True)
    tasks["row_index"] = range(1, len(tasks) + 1)

    # ---- balance report -------------------------------------------------
    balance = []
    for (stage, repo, cond), g in tasks.groupby(["stage", "repo", "condition"]):
        row = {"stage": stage, "repo": repo, "condition": cond, "n": len(g)}
        for f in FEATURES:
            row[f"{f}_mean"] = round(float(g[f].astype(float).mean()), 2)
        balance.append(row)
    balance = pd.DataFrame(balance)

    smd = []
    for repo, g in tasks.groupby("repo"):
        if g.condition.nunique() < 2:
            continue
        row = {"repo": repo}
        for f in FEATURES:
            a = g.loc[g.condition == "low_context", f].astype(float)
            b = g.loc[g.condition == "high_context", f].astype(float)
            pooled = math.sqrt((a.var(ddof=1) + b.var(ddof=1)) / 2) if len(a) > 1 and len(b) > 1 else 0.0
            row[f"smd_{f}"] = round(float((a.mean() - b.mean()) / pooled), 3) if pooled else 0.0
        smd.append(row)

    report = {
        "seed": SEED,
        "requested_total": sum(n for *_, n in TABLE2),
        "collected_total": int(len(tasks)),
        "by_stage": {str(k): int(v) for k, v in tasks.groupby("stage").size().items()},
        "by_condition": {str(k): int(v) for k, v in tasks.groupby("condition").size().items()},
        "by_repo_condition": {f"{r}|{c}": int(n) for (r, c), n in
                              tasks.groupby(["repo", "condition"]).size().items()},
        "shortfall": shortfall,
        "pairing": {
            "features": FEATURES,
            "test_runtime_proxy": "FAIL_TO_PASS + PASS_TO_PASS count",
            "module_size_proxy": "reference patch line count (added+removed)",
            "pairs": int(tasks.pair_id.nunique()),
            "complete_pairs": int((tasks.groupby('pair_id').size() == 2).sum()),
            "mean_pair_distance": round(float(tasks.pair_distance.mean()), 4),
            "smd_by_repo": smd,
        },
        "balance": balance.to_dict("records"),
    }
    write_json(TASKS_DIR / "selection_report.json", report)

    # ---- write task records --------------------------------------------
    keep = ["row_index", "task_id", "instance_id", "stage", "stage_label", "dataset", "repo",
            "base_commit", "condition", "pair_id", "pair_distance", "created_at",
            "issue_chars", "issue_words", "test_count", "f2p_count", "p2p_count",
            "patch_files", "patch_lines", "difficulty_raw", "version", "environment_setup_commit",
            "problem_statement", "patch", "test_patch", "FAIL_TO_PASS", "PASS_TO_PASS",
            "hints_text", "all_hints_text", "issue_numbers", "pull_number", "commit_url",
            "test_cmds", "log_parser", "docker_image", "rebuild_cmds", "source_splits",
            "requested_count"]
    recs = tasks[keep].to_dict("records")
    with (TASKS_DIR / "tasks.jsonl").open("w", encoding="utf-8") as fh:
        for r in recs:
            fh.write(pd.io.json.dumps(r, ensure_ascii=False) + "\n")

    summary = tasks.drop(columns=["patch", "test_patch", "problem_statement", "hints_text",
                                  "all_hints_text", "FAIL_TO_PASS", "PASS_TO_PASS"])
    summary.to_csv(TASKS_DIR / "tasks.csv", index=False, encoding="utf-8-sig")
    tasks[["task_id", "stage", "repo", "condition", "pair_id", "pair_distance",
           *FEATURES]].to_csv(SPLITS / "pairing.csv", index=False, encoding="utf-8-sig")

    print(f"collected {len(tasks)} tasks / {sum(n for *_, n in TABLE2)} requested")
    print(tasks.groupby(["stage", "condition"]).size().to_string())
    print("\nshortfall:", shortfall)
    print("\nbalance check (mean features):")
    print(balance.to_string(index=False))


if __name__ == "__main__":
    main()
