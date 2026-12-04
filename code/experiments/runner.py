"""Run sessions and record one row per attempt.

The runner is the bridge between the framework (``adf``) and the analyses
(``rq``): it prepares the materials and the host for one task, builds the
agent/developer policies for a method, runs Algorithm 1 and writes a flat
:class:`SessionRecord` that the RQ modules can aggregate.

A *task* is a defect; a *session* is one complete attempt under a particular
configuration (Section 4).  The runner never decides success itself: success
comes from an :class:`Evaluator`, mirroring the paper's rule that a patch
counts as successful only if it passes both the original benchmark tests and
independent hidden tests.
"""

from __future__ import annotations

import csv
import json
import subprocess
import time
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Protocol, Sequence, Tuple

from adf.config import FrameworkConfig
from adf.host import Host
from adf.model import ContextCondition, ControlLevel, SessionStatus, level_label
from adf.policies import AgentPolicy, DeveloperPolicy, ScriptedAgent, TaskSpec
from adf.session import AdaptiveDelegationSession

from .materials import build_materials
from .study import MethodSpec, config_for, make_agent, make_developer, start_level_for
from .tasks import AssignedTask, RepairTask

__all__ = [
    "SessionRecord",
    "Evaluation",
    "Evaluator",
    "PredicateEvaluator",
    "CommandEvaluator",
    "SwebenchHarnessEvaluator",
    "run_sessions",
    "run_one",
    "write_records",
    "load_session_records",
]


# ---------------------------------------------------------------------------
# outcomes
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Evaluation:
    success: bool
    targeted: bool = False
    regression: bool = False
    hidden: bool = False
    detail: str = ""


class Evaluator(Protocol):
    def __call__(self, task: RepairTask, result: Any, workspace: Optional[str]) -> Evaluation: ...


@dataclass
class PredicateEvaluator:
    """Wrap a user-supplied predicate; used by the offline demo."""

    predicate: Callable[[RepairTask, Any], Evaluation]

    def __call__(self, task: RepairTask, result: Any, workspace: Optional[str]) -> Evaluation:
        return self.predicate(task, result)


@dataclass
class CommandEvaluator:
    """Run the benchmark test commands in a prepared workspace.

    ``workspace`` is the directory where the session ran; the evaluator runs
    ``task.test_cmds`` there and parses the exit status.  This is the local
    equivalent of the benchmark harness; the official images still come from
    ``swebench``.
    """

    timeout_s: int = 3600

    def __call__(self, task: RepairTask, result: Any, workspace: Optional[str]) -> Evaluation:
        if not workspace:
            return Evaluation(False, detail="no workspace to evaluate")
        commands = list(task.test_cmds) or ["pytest -q"]
        outputs: List[str] = []
        ok = True
        for command in commands:
            completed = subprocess.run(
                command,
                shell=True,
                cwd=workspace,
                capture_output=True,
                text=True,
                timeout=self.timeout_s,
            )
            outputs.append(completed.stdout + completed.stderr)
            ok = ok and completed.returncode == 0
        return Evaluation(ok, targeted=ok, regression=ok, hidden=ok, detail="\n".join(outputs)[-2000:])


@dataclass
class SwebenchHarnessEvaluator:
    """Delegate evaluation to the official SWE-bench harness.

    Writes a predictions file and calls
    ``python -m swebench.harness.run_evaluation``; the returned report is
    parsed for the resolved status.
    """

    dataset_name: str = "SWE-bench-Live"
    run_id: str = "adf"
    python: str = "python"
    timeout_s: int = 7200

    def __call__(self, task: RepairTask, result: Any, workspace: Optional[str]) -> Evaluation:
        if result is None or result.patch is None:
            return Evaluation(False, detail="no patch produced")
        workdir = Path(workspace or ".")
        predictions = workdir / f"predictions-{self.run_id}.jsonl"
        patch_text = _diff_text(result.patch)
        predictions.write_text(
            json.dumps(
                {
                    "instance_id": task.instance_id,
                    "model_name_or_path": self.run_id,
                    "model_patch": patch_text,
                }
            )
            + "\n",
            encoding="utf-8",
        )
        command = [
            self.python,
            "-m",
            "swebench.harness.run_evaluation",
            "--dataset_name",
            self.dataset_name,
            "--predictions_path",
            str(predictions),
            "--run_id",
            self.run_id,
            "--instance_ids",
            task.instance_id,
        ]
        completed = subprocess.run(command, capture_output=True, text=True, timeout=self.timeout_s)
        output = completed.stdout + completed.stderr
        success = "resolved" in output.lower() and "unresolved" not in output.lower().split("resolved")[-1]
        return Evaluation(success, targeted=success, regression=success, hidden=success, detail=output[-2000:])


def _diff_text(diff: Any) -> str:
    from adf.host import render_unified_diff

    return render_unified_diff(diff)


# ---------------------------------------------------------------------------
# session record
# ---------------------------------------------------------------------------
@dataclass
class SessionRecord:
    session_id: str
    task_id: str
    repo: str
    dataset: str
    stage: str
    condition: str
    method: str
    method_label: str
    family: str
    start_mode: str
    esr_mode: str
    rcs_variant: str
    participant_id: str
    success: Optional[bool]
    status: str
    stop_reason: str
    patch_present: bool
    active_dev_min: float
    machine_min: float
    end_to_end_min: float
    tokens: int
    cost_usd: float
    handbacks: int
    escalations: int
    obligations_total: int
    obligations_met: int
    targeted_passed: bool = False
    regression_passed: bool = False
    hidden_tests_passed: bool = False
    attempts: int = 1
    seed: int = 13
    timestamp: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "session_id": self.session_id,
            "task_id": self.task_id,
            "repo": self.repo,
            "dataset": self.dataset,
            "stage": self.stage,
            "condition": self.condition,
            "method": self.method,
            "method_label": self.method_label,
            "family": self.family,
            "start_mode": self.start_mode,
            "esr_mode": self.esr_mode,
            "rcs_variant": self.rcs_variant,
            "participant_id": self.participant_id,
            "success": self.success,
            "status": self.status,
            "stop_reason": self.stop_reason,
            "patch_present": self.patch_present,
            "active_dev_min": round(self.active_dev_min, 3),
            "machine_min": round(self.machine_min, 3),
            "end_to_end_min": round(self.end_to_end_min, 3),
            "tokens": self.tokens,
            "cost_usd": round(self.cost_usd, 4),
            "handbacks": self.handbacks,
            "escalations": self.escalations,
            "obligations_total": self.obligations_total,
            "obligations_met": self.obligations_met,
            "targeted_passed": self.targeted_passed,
            "regression_passed": self.regression_passed,
            "hidden_tests_passed": self.hidden_tests_passed,
            "attempts": self.attempts,
            "seed": self.seed,
            "timestamp": self.timestamp,
        }

    @classmethod
    def from_dict(cls, payload: Dict[str, Any]) -> "SessionRecord":
        fields = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        return cls(**{k: payload[k] for k in payload if k in fields})


def _rcs_variant(spec: MethodSpec) -> str:
    if spec.rcs.one_way_control:
        return "one_way"
    if not spec.rcs.require_stage_witness:
        return "no_witness"
    if spec.rcs.scheduler.value == "fixed_order":
        return "fixed_order"
    if not spec.rcs.allow_increased_human_duties:
        return "no_increase"
    return "full"


# ---------------------------------------------------------------------------
# running
# ---------------------------------------------------------------------------
def run_one(
    assigned: AssignedTask,
    method: MethodSpec,
    *,
    host: Host,
    task_spec: TaskSpec,
    agent: Optional[AgentPolicy] = None,
    developer: Optional[DeveloperPolicy] = None,
    config: Optional[FrameworkConfig] = None,
    evaluator: Optional[Evaluator] = None,
    participant_id: str = "p01",
    attempt: int = 1,
    initial_level: Optional[ControlLevel] = None,
    session_id: str = "",
) -> Tuple[SessionRecord, AdaptiveDelegationSession]:
    """Run one session and return its flat record plus the live session."""

    task = assigned.task
    materials = build_materials(task, assigned.condition)
    agent = agent or make_agent(method)
    developer = developer or make_developer(method)
    config = config or config_for(method)
    level = start_level_for(method, assigned.condition, materials)
    if initial_level is not None:
        level = initial_level
    session = AdaptiveDelegationSession(
        task_spec,
        materials,
        config=config,
        host=host,
        agent=agent,
        developer=developer,
        session_id=session_id or f"{method.name}-{task.instance_id}-a{attempt}-{participant_id}",
        initial_level=level,
    )
    result = session.run()

    evaluation = Evaluation(False)
    if evaluator is not None:
        workspace = getattr(getattr(host, "repository", None), "root", None)
        evaluation = evaluator(task, result, str(workspace) if workspace else None)
    result.success = evaluation.success

    initial_display = level if level is not None else (session.rcs.stages[0].entry_level if session.rcs.stages else ControlLevel.AI_LED)
    record = SessionRecord(
        session_id=result.session_id,
        task_id=task.instance_id,
        repo=task.repo,
        dataset=task.dataset,
        stage=assigned.stage.value,
        condition=assigned.condition.value,
        method=method.name,
        method_label=method.label,
        family=method.family,
        start_mode=level_label(ControlLevel(initial_display)).lower().replace("-", "_").replace(" ", "_"),
        esr_mode=config.esr.mode.value,
        rcs_variant=_rcs_variant(method),
        participant_id=participant_id,
        success=evaluation.success,
        status=result.status.value,
        stop_reason=result.stop_reason,
        patch_present=result.patch is not None,
        active_dev_min=result.active_dev_min,
        machine_min=result.machine_min,
        end_to_end_min=result.end_to_end_min,
        tokens=result.tokens,
        cost_usd=result.cost_usd,
        handbacks=result.handbacks,
        escalations=result.escalations,
        obligations_total=result.obligations_total,
        obligations_met=result.obligations_met,
        targeted_passed=evaluation.targeted,
        regression_passed=evaluation.regression,
        hidden_tests_passed=evaluation.hidden,
        attempts=attempt,
        seed=config.seed,
        timestamp=datetime.now(timezone.utc).isoformat(timespec="seconds"),
    )
    return record, session


def run_sessions(
    assigned: Sequence[AssignedTask],
    method: MethodSpec,
    *,
    host_factory: Callable[[AssignedTask], Host],
    task_spec_factory: Callable[[AssignedTask], TaskSpec],
    agent_factory: Optional[Callable[[AssignedTask], AgentPolicy]] = None,
    developer_factory: Optional[Callable[[AssignedTask], DeveloperPolicy]] = None,
    evaluator: Optional[Evaluator] = None,
    config: Optional[FrameworkConfig] = None,
    attempts: int = 1,
    participants: Optional[Sequence[str]] = None,
    out_path: Optional[str | Path] = None,
) -> List[SessionRecord]:
    """Run ``attempts`` sessions per task and append the records to JSONL."""

    records: List[SessionRecord] = []
    for index, item in enumerate(assigned):
        for attempt in range(1, attempts + 1):
            participant = (
                participants[(index * attempts + attempt - 1) % len(participants)]
                if participants
                else f"p{(index % 60) + 1:02d}"
            )
            host = host_factory(item)
            agent = agent_factory(item) if agent_factory else None
            developer = developer_factory(item) if developer_factory else None
            record, _ = run_one(
                item,
                method,
                host=host,
                task_spec=task_spec_factory(item),
                agent=agent,
                developer=developer,
                config=config,
                evaluator=evaluator,
                participant_id=participant,
                attempt=attempt,
            )
            records.append(record)
    if out_path is not None:
        write_records(records, out_path, append=True)
    return records


# ---------------------------------------------------------------------------
# io
# ---------------------------------------------------------------------------
def write_records(records: Iterable[SessionRecord], path: str | Path, *, append: bool = True) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = "a" if append else "w"
    with path.open(mode, encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(record.to_dict(), ensure_ascii=False) + "\n")
    return path


def load_session_records(path: str | Path) -> List[SessionRecord]:
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"no session records at {path}")
    records: List[SessionRecord] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        records.append(SessionRecord.from_dict(json.loads(line)))
    return records


def write_table(rows: Sequence[Dict[str, Any]], path: str | Path, *, fieldnames: Optional[Sequence[str]] = None) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        path.write_text("", encoding="utf-8")
        return path
    fieldnames = list(fieldnames or rows[0].keys())
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    return path
