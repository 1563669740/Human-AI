"""Offline demo of the complete framework.

Runs one repair through Algorithm 1 with the scripted agent/developer, prints
the session summary, writes the trace and the handover record, administers one
timed record check, and runs the RQ2 scenario enumeration at a small depth.

    python scripts/run_demo.py --out runs/demo

Nothing here talks to a real repository or model: the demo exists so the
framework, its trace and its record can be inspected without a benchmark
checkout.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from adf.host import Host, HostBoundaries, ScriptedCheckRunner, VirtualRepository
from adf.model import ContextCondition, SessionStatus
from adf.policies import ScriptedAgent, ScriptedDeveloper, TaskSpec

from experiments.handoff_check import ReferenceAnswerer, record_check_row, run_check
from experiments.materials import build_materials
from experiments.runner import Evaluation, PredicateEvaluator, run_one
from experiments.study import METHODS
from experiments.tasks import AssignedTask, RepairTask, StudyStage

BASE_MODULE = """\"\"\"Value checking helpers.\"\"\"


def check_missing(value):
    \"\"\"Return the value; missing values should be rejected.\"\"\"
    return value
"""

PATCHED_MODULE = """\"\"\"Value checking helpers.\"\"\"


def check_missing(value, *, assume_finite=False):
    \"\"\"Return the value; reject missing values unless the caller assumes finite input.\"\"\"
    if not assume_finite and value is None:
        raise ValueError("missing value")
    return value
"""

TEST_FILE = """from module import check_missing

def test_reject_none():
    try:
        check_missing(None)
    except ValueError:
        return
    raise AssertionError("missing value was accepted")

def test_existing_behavior():
    assert check_missing(3) == 3
"""


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default="runs/demo", help="output directory")
    parser.add_argument("--max-depth", type=int, default=3, help="scenario enumeration depth")
    args = parser.parse_args(argv)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    task = RepairTask(
        instance_id="demo-12018",
        repo="scikit-learn/scikit-learn",
        dataset="demo",
        problem_statement=(
            "OneHotEncoder accepts missing values in object inputs by default instead of "
            "raising. The check must be skipped when assume_finite is enabled."
        ),
        base_commit="0" * 40,
        fail_to_pass=("tests/test_module.py::test_reject_none",),
        pass_to_pass=("tests/test_module.py::test_existing_behavior",),
        test_cmds=("pytest -q tests/test_module.py",),
    )
    assigned = AssignedTask(
        task=task,
        stage=StudyStage.FORMATIVE,
        condition=ContextCondition.LOW,
        pair_id="demo-pair",
        repo="scikit-learn",
    )
    task_spec = TaskSpec(
        task_id=task.instance_id,
        problem_statement=task.problem_statement,
        repo=task.repo,
        base_commit=task.base_commit,
        targeted_checks=task.fail_to_pass,
        regression_checks=task.pass_to_pass,
        hint_files=("module.py",),
    )

    repository = VirtualRepository({"module.py": BASE_MODULE, "tests/test_module.py": TEST_FILE})

    def verdict(spec, snapshot_id):
        code = repository.read("module.py")
        if spec.kind.value == "targeted_check":
            return "raise ValueError" in code
        return "def check_missing" in code

    host = Host(repository, HostBoundaries(), check_runner=ScriptedCheckRunner(verdict))
    agent = ScriptedAgent(fix_fn=lambda path, issue: PATCHED_MODULE)
    developer = ScriptedDeveloper()

    def evaluate(task, result) -> Evaluation:
        return Evaluation(
            success=result.status is SessionStatus.COMPLETED and result.patch is not None,
            targeted=result.status is SessionStatus.COMPLETED,
            regression=result.status is SessionStatus.COMPLETED,
            hidden=result.status is SessionStatus.COMPLETED,
            detail="demo evaluator: the scripted session must finish with a patch",
        )

    session_record, session = run_one(
        assigned,
        METHODS["full_framework"],
        host=host,
        task_spec=task_spec,
        agent=agent,
        developer=developer,
        evaluator=PredicateEvaluator(evaluate),
        participant_id="p01",
    )

    session.ledger.to_jsonl(out / "ledger.jsonl")
    record = session.final_record()
    record.to_json(out / "record.json")
    (out / "record.md").write_text(record.render_markdown(), encoding="utf-8")
    (out / "session.json").write_text(json.dumps(session_record.to_dict(), indent=2), encoding="utf-8")
    (out / "sessions.jsonl").write_text(
        json.dumps(session_record.to_dict(), ensure_ascii=False) + "\n", encoding="utf-8"
    )

    check = run_check(
        record,
        ReferenceAnswerer(),
        dataset="demo",
        method="full_framework",
        checker_id="c01",
        repair_participant_id="p01",
    )
    (out / "record_check.jsonl").write_text(
        json.dumps(record_check_row(check, repair_participant_id="p01", checker_id="c01"), ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    print("=== session ===")
    print(json.dumps(session_record.to_dict(), indent=2))
    print("\n=== control history ===")
    for stage in session.rcs.stages:
        print(f"  stage {stage.index}: {stage.entry_level} ({stage.reason})")
    print("\n=== final record (head) ===")
    print("\n".join(record.render_markdown().splitlines()[:24]))
    print(f"\nrecord check: correct={check.correct} scored={check.scored_time_min:.2f} min")

    from experiments.scenarios import run_scenarios

    scenarios = run_scenarios(max_depth=args.max_depth)
    (out / "scenarios.json").write_text(json.dumps(scenarios, indent=2, default=str), encoding="utf-8")
    print("\n=== RQ2 scenarios ===")
    print(json.dumps({k: scenarios[k] for k in ("sequences", "sequences_with_handback", "mismatches")}, indent=2))
    for name, info in scenarios["rule_removal"]["configs"].items():
        print(f"  {name}: shortest erroneous handback = {info['shortest_erroneous_length']}")

    print(f"\nwrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
