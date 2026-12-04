"""Step 5 - session design manifest.

Builds the planned session table implied by the paper's design (Sec. 2.2, 4.3,
4.4, 4.5, 4.6) at the scale of the tasks actually collected in this dataset.
Every row is a *planned* session (status=planned): no human sessions were run
here, so no outcome columns are filled.

Multipliers are preserved verbatim from the paper; the 120 internal tasks
become the __MECH__ collected tasks, the 216/288 held-out Live tasks become
__LIVE__, and the 72 Verified tasks stay at 72.
"""
from __future__ import annotations

import itertools
import math
from collections import defaultdict
from pathlib import Path

import pandas as pd

from common import ROOT, write_json

BUDGET = {"budget_minutes": 75, "budget_tokens": 120_000, "budget_usd": 5}
METHODS = ["full_framework", "fixed_ai_led", "fixed_shared", "fixed_human_led",
           "developer_choice", "swe_agent", "hula", "rehac"]
RQ2_CONFIGS = ["full_esr", "auto_dep_manual_review", "module_deactivation", "manual_record_update"]
RQ3_CONFIGS = ["full_framework", "one_way_control", "no_stage_completion_witness",
               "fixed_action_order", "no_increase_human_control"]
MODES = {"ai_led": 0, "shared": 1, "human_led": 2}


def slug(s: str) -> str:
    return s.replace("_", "-")


class Planner:
    def __init__(self, tasks: pd.DataFrame):
        self.tasks = tasks
        self.rows: list[dict] = []
        self.pools = {"formative": 60, "mechanism": 120, "heldout_live": 180,
                      "heldout_verified": 144}
        self.slot_used = defaultdict(lambda: defaultdict(set))   # stage -> slot -> task ids

    def next_slot(self, pool: str, task_id: str) -> int:
        n = self.pools[pool]
        used = self.slot_used[pool]
        for slot in range(n):
            if task_id not in used[slot]:
                used[slot].add(task_id)
                return slot
        return 0

    def add(self, *, stage, rq, config, task, attempt, condition, mode, method,
            session_id=None, shared_with="", notes=""):
        pool = stage
        sid = session_id or f"{stage}-{slug(rq)}-{slug(config)}-{task.task_id}-a{attempt}"
        self.rows.append({
            "session_id": sid,
            "stage": stage,
            "rq": rq,
            "configuration": config,
            "method": method,
            "initial_mode": mode,
            "condition": condition,
            "dataset": task.dataset,
            "repo": task.repo,
            "task_id": task.task_id,
            "attempt_index": attempt,
            "participant_slot": f"{pool}-P{self.next_slot(pool, task.task_id):03d}",
            "participant_pool": self.pools[pool],
            **BUDGET,
            "status": "planned",
            "shared_with": shared_with,
            "notes": "",
        })
        return sid


def main() -> None:
    tasks = pd.read_json(ROOT / "tasks" / "tasks.jsonl", lines=True)
    out = ROOT / "sessions"
    out.mkdir(parents=True, exist_ok=True)
    planner = Planner(tasks)

    # ---------- formative study: 3 fixed modes x every formative task -------
    form = tasks[tasks.stage == "formative"]
    for mode in ("ai_led", "shared", "human_led"):
        for _, t in form.iterrows():
            planner.add(stage="formative", rq="formative", config=f"fixed_{mode}",
                        task=t, attempt=1, condition=t.condition, mode=mode,
                        method=f"fixed_{mode}",
                        notes="single mode used from start to finish")

    # ---------- internal mechanism stage ------------------------------------
    mech = tasks[tasks.stage == "mechanism"]
    lo = mech[mech.condition == "low_context"]
    hi = mech[mech.condition == "high_context"]

    # RQ1: CAR picks per condition; controls fix the start only
    for _, t in mech.iterrows():
        chosen = "shared" if t.condition == "low_context" else "ai_led"
        sid = planner.add(stage="mechanism", rq="RQ1", config="car", task=t, attempt=1,
                          condition=t.condition, mode=chosen, method="car",
                          notes="initial mode chosen by CAR; later adjustment permitted")
        # the same sessions are the complete-framework sessions reused by RQ2/RQ3
        for rq, cfg in (("RQ2", "full_esr"), ("RQ3", "full_framework")):
            planner.add(stage="mechanism", rq=rq, config=cfg, task=t, attempt=1,
                        condition=t.condition, mode=chosen, method="full_framework",
                        session_id=sid, shared_with="RQ1|RQ2|RQ3")
    for cond_tasks, cond in ((lo, "low_context"), (hi, "high_context")):
        for mode in ("ai_led", "shared", "human_led"):
            attempts = 2 if (mode == "shared" and cond == "low_context") or \
                            (mode == "ai_led" and cond == "high_context") else 1
            for _, t in cond_tasks.iterrows():
                for a in range(1, attempts + 1):
                    planner.add(stage="mechanism", rq="RQ1", config=f"start_{mode}",
                                task=t, attempt=a, condition=cond, mode=mode,
                                method=f"start_{mode}",
                                notes="only the starting mode is fixed; later adjustment allowed")

    # RQ2 internal controls (full_esr reuses the CAR sessions above)
    for cfg in RQ2_CONFIGS[1:]:
        for _, t in mech.iterrows():
            planner.add(stage="mechanism", rq="RQ2", config=cfg, task=t, attempt=1,
                        condition=t.condition,
                        mode="shared" if t.condition == "low_context" else "ai_led",
                        method=cfg, notes="evidence-update rule differs from full ESR")

    # RQ3 rule variants (full_framework reuses the CAR sessions above)
    for cfg in RQ3_CONFIGS[1:]:
        for _, t in mech.iterrows():
            planner.add(stage="mechanism", rq="RQ3", config=cfg, task=t, attempt=1,
                        condition=t.condition,
                        mode="shared" if t.condition == "low_context" else "ai_led",
                        method=cfg, notes="RCS rule removed or replaced")
    # RQ3 handback annotation events: the paper checked 168 handbacks across 96
    # of its 120 complete-framework sessions -> keep the same per-session rate
    n_framework_sessions = len({r["session_id"] for r in planner.rows
                                if r["stage"] == "mechanism" and r["configuration"] == "car"})
    handback_events = round(168 * n_framework_sessions / 120)

    # ---------- held-out sets ----------------------------------------------
    held = tasks[tasks.stage.isin(["heldout_live", "heldout_verified"])]
    for stage in ("heldout_live", "heldout_verified"):
        sub = held[held.stage == stage]
        # RQ2 held-out: full ESR vs primary control, 3 attempts per task
        for cfg in ("full_esr", "auto_dep_manual_review"):
            for _, t in sub.iterrows():
                for a in range(1, 4):
                    planner.add(stage=stage, rq="RQ2-heldout", config=cfg, task=t,
                                attempt=a, condition=t.condition,
                                mode="shared" if t.condition == "low_context" else "ai_led",
                                method=cfg,
                                notes="separate from the RQ4 runs; 3 attempts per task")
        # RQ4: complete framework vs seven reference methods, one attempt each
        for method in METHODS:
            for _, t in sub.iterrows():
                planner.add(stage=stage, rq="RQ4", config=method, task=t, attempt=1,
                            condition=t.condition,
                            mode="shared" if t.condition == "low_context" else "ai_led",
                            method=method,
                            notes="fixed modes stay fixed for the whole repair" if method.startswith("fixed")
                                  else "")

    plan = pd.DataFrame(planner.rows)
    plan.to_csv(out / "session_plan.csv", index=False, encoding="utf-8-sig")

    # ---------- record-check (incoming developer) design -------------------
    checks = []
    for stage, n_checkers in (("heldout_live", 36), ("heldout_verified", 24)):
        sub = held[held.stage == stage]
        for _, t in sub.iterrows():
            for method in ("full_framework", "rehac"):
                checks.append({"check_id": f"{stage}-{method}-{t.task_id}",
                               "stage": stage, "dataset": t.dataset, "task_id": t.task_id,
                               "source_method": method, "checker_pool": n_checkers,
                               "time_limit_minutes": 8, "status": "planned",
                               "questions": "why repair stopped | interpretation of requirements | "
                                            "confirmed changes | version targeted by each check | "
                                            "valid evidence | unsupported requirements"})
    pd.DataFrame(checks).to_csv(out / "record_check_plan.csv", index=False, encoding="utf-8-sig")

    # ---------- empty collection instrument -------------------------------
    log_cols = ["session_id", "stage", "rq", "configuration", "method", "task_id", "condition",
                "participant_id", "started_at", "ended_at", "termination_reason",
                "patch_submitted", "passed_benchmark_tests", "passed_hidden_tests",
                "repair_success", "active_developer_minutes", "machine_runtime_minutes",
                "end_to_end_minutes", "tokens_used", "cost_usd",
                "control_level_changes", "handbacks", "evidence_record_count",
                "annotator_labels", "notes"]
    pd.DataFrame(columns=log_cols).to_csv(out / "session_log_template.csv", index=False,
                                          encoding="utf-8-sig")

    totals = plan.groupby(["stage", "rq"]).size().rename("sessions").reset_index()
    summary = {
        "budget_per_session": BUDGET,
        "total_planned_sessions": int(len(plan)),
        "sessions_by_stage_rq": {f"{r.stage}|{r.rq}": int(r.sessions) for r in totals.itertuples()},
        "unique_session_ids": int(plan.session_id.nunique()),
        "shared_internal_sessions": int((plan.shared_with != "").sum()),
        "planned_record_checks": len(checks),
        "planned_handback_annotations": handback_events,
        "participant_pools": planner.pools,
        "scale_note": ("Multipliers follow the paper; absolute counts scale with the "
                       "collected task pool (formative 89/120, internal 74/120, "
                       "Live held-out 100/216, Verified held-out 72/72)."),
    }
    write_json(out / "session_plan_summary.json", summary)
    plan.groupby(["stage", "rq"]).size().rename("sessions").reset_index().to_csv(
        out / "session_counts.csv", index=False, encoding="utf-8-sig")

    print(plan.groupby(["stage", "rq"]).size().to_string())
    print(f"\ntotal planned sessions: {len(plan)}  (unique ids {plan.session_id.nunique()})")
    print(f"record checks: {len(checks)}  handback annotations planned: {handback_events}")


if __name__ == "__main__":
    main()
