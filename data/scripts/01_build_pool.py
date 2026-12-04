"""Step 1 - build the candidate task pool for the 12 Table-2 repositories.

Sources (downloaded into data/_raw from the hf-mirror mirror of Hugging Face):
  * SWE-bench-Live  : splits full / test / verified / lite / 202401..202506
  * SWE-bench Verified : test split (500 instances)

Output: data/pool/task_pool.parquet  (+ task_pool.csv, pool_report.json)
"""
from __future__ import annotations

import glob
import json
from pathlib import Path

import pandas as pd

from common import (RAW, ROOT, LIVE_REPOS, VERIFIED_REPOS, TABLE2, as_list,
                    patch_stats, to_iso, norm_ws, write_json)

# Preference order when the same instance appears in several Live splits.
# Earlier = preferred for field completeness (docker_image / test_cmds).
LIVE_PRIORITY = ["live_full", "live_test", "live_verified", "live_lite"]
OUT_DIR = ROOT / "pool"


def load_live() -> pd.DataFrame:
    frames = []
    order = {name: i for i, name in enumerate(LIVE_PRIORITY)}
    paths = []
    for name in LIVE_PRIORITY:
        p = RAW / f"{name}.parquet"
        if p.exists():
            paths.append((order[name], name, p))
    for p in sorted(RAW.glob("live_20*.parquet")):        # monthly top-ups
        paths.append((len(LIVE_PRIORITY), p.stem, p))
    for rank, name, p in sorted(paths, key=lambda x: x[0]):
        df = pd.read_parquet(p)
        df["_src"] = name
        df["_rank"] = rank
        frames.append(df)
    live = pd.concat(frames, ignore_index=True)
    live["repo"] = live["repo"].astype(str)
    live = live[live["repo"].isin(LIVE_REPOS)].copy()
    live = live.sort_values(["_rank", "instance_id"]).drop_duplicates("instance_id", keep="first")
    live["dataset"] = "SWE-bench-Live"
    live["source_splits"] = live["instance_id"].map(
        pd.concat(frames, ignore_index=True)
        .query("instance_id in @live.instance_id")
        .groupby("instance_id")["_src"].agg(lambda s: "|".join(sorted(set(s))))
    )
    return live


def load_verified() -> pd.DataFrame:
    df = pd.read_parquet(RAW / "verified_test.parquet")
    df["repo"] = df["repo"].astype(str)
    df = df[df["repo"].isin(VERIFIED_REPOS)].copy()
    df["dataset"] = "SWE-bench Verified"
    df["_src"] = "verified_test"
    df["source_splits"] = "verified_test"
    return df


def normalise(df: pd.DataFrame, dataset: str) -> pd.DataFrame:
    rows = []
    for r in df.to_dict("records"):
        patch = r.get("patch") or ""
        f2p, p2p = as_list(r.get("FAIL_TO_PASS")), as_list(r.get("PASS_TO_PASS"))
        ps = norm_ws(r.get("problem_statement") or "")
        st = patch_stats(patch)
        diff = r.get("difficulty")
        if isinstance(diff, dict):
            diff_raw = json.dumps({k: diff.get(k) for k in ("files", "hunks", "lines")})
            d_files, d_lines = diff.get("files"), diff.get("lines")
        else:
            diff_raw = str(diff) if diff is not None else ""
            d_files = d_lines = None
        rows.append({
            "dataset": dataset,
            "instance_id": str(r.get("instance_id")),
            "repo": str(r.get("repo")),
            "base_commit": str(r.get("base_commit") or ""),
            "problem_statement": ps,
            "issue_chars": len(ps),
            "issue_words": len(ps.split()),
            "created_at": to_iso(r.get("created_at")),
            "patch": patch,
            "test_patch": r.get("test_patch") or "",
            "FAIL_TO_PASS": f2p,
            "PASS_TO_PASS": p2p,
            "f2p_count": len(f2p),
            "p2p_count": len(p2p),
            "test_count": len(f2p) + len(p2p),
            "patch_files": st["files"],
            "patch_added": st["added"],
            "patch_removed": st["removed"],
            "patch_lines": st["lines"],
            "patch_paths": st["paths"],
            "difficulty_raw": diff_raw,
            "difficulty_files": d_files,
            "difficulty_lines": d_lines,
            "version": str(r.get("version")) if r.get("version") is not None else None,
            "environment_setup_commit": (str(r["environment_setup_commit"])
                                         if r.get("environment_setup_commit") is not None else None),
            "hints_text": r.get("hints_text"),
            "all_hints_text": r.get("all_hints_text"),
            "issue_numbers": as_list(r.get("issue_numbers")),
            "pull_number": str(r["pull_number"]) if r.get("pull_number") is not None else None,
            "commit_url": r.get("commit_url"),
            "commit_urls": as_list(r.get("commit_urls")),
            "test_cmds": as_list(r.get("test_cmds")),
            "log_parser": r.get("log_parser"),
            "docker_image": r.get("docker_image"),
            "rebuild_cmds": as_list(r.get("rebuild_cmds")),
            "source_splits": r.get("source_splits"),
        })
    out = pd.DataFrame(rows)
    # ---- metadata-level eligibility (Sec. 4.1), execution not verifiable here
    out["elig_issue"] = out.issue_chars >= 100
    out["elig_patch"] = out.patch.str.len() > 0
    out["elig_test_patch"] = out.test_patch.str.len() > 0
    out["elig_f2p"] = out.f2p_count > 0
    out["elig_p2p"] = out.p2p_count > 0
    out["elig_base_commit"] = out.base_commit.str.fullmatch(r"[0-9a-f]{40}")
    out["eligible"] = out[["elig_issue", "elig_patch", "elig_test_patch",
                           "elig_f2p", "elig_base_commit"]].all(axis=1)
    return out


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    live = normalise(load_live(), "SWE-bench-Live")
    ver = normalise(load_verified(), "SWE-bench Verified")
    pool = pd.concat([live, ver], ignore_index=True)

    def dcount(frame, cols):
        return {str("::".join(k) if isinstance(k, tuple) else k): int(v)
                for k, v in frame.groupby(cols).size().items()}

    report = {
        "generated_from": "hf-mirror.com (SWE-bench-Live/SWE-bench-Live, princeton-nlp/SWE-bench_Verified)",
        "pool_rows": int(len(pool)),
        "pool_eligible": int(pool.eligible.sum()),
        "by_dataset": dcount(pool, "dataset"),
        "by_repo": dcount(pool, ["dataset", "repo"]),
        "eligible_by_repo": dcount(pool[pool.eligible], ["dataset", "repo"]),
        "requested_by_repo": {f"{d}::{r}": n for _, _, d, r, n in TABLE2},
        "shortfall_by_repo": {},
        "p2p_missing": int((pool.p2p_count == 0).sum()),
        "created_at_range": [pool.created_at.min(), pool.created_at.max()],
    }
    for _, _, d, r, n in TABLE2:
        have = int(((pool.dataset == d) & (pool.repo == r) & pool.eligible).sum())
        if have < n:
            report["shortfall_by_repo"][f"{d}::{r}"] = {"requested": n, "available": have}

    pool.to_parquet(OUT_DIR / "task_pool.parquet", index=False)
    flat = pool.drop(columns=["patch", "test_patch", "problem_statement", "hints_text",
                              "all_hints_text", "patch_paths", "FAIL_TO_PASS", "PASS_TO_PASS"])
    flat.to_csv(OUT_DIR / "task_pool_summary.csv", index=False, encoding="utf-8-sig")
    write_json(OUT_DIR / "pool_report.json", report)

    print(f"pool rows            : {len(pool)}  (eligible {int(pool.eligible.sum())})")
    print(pool.groupby(['dataset', 'repo']).agg(tasks=('instance_id', 'size'),
                                                eligible=('eligible', 'sum')).to_string())
    print("\nshortfalls vs Table 2:")
    for k, v in report["shortfall_by_repo"].items():
        print(f"  {k:52s} requested={v['requested']:3d} available={v['available']:3d}")


if __name__ == "__main__":
    main()
