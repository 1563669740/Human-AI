"""Run repair sessions for a stage and a set of methods.

Two modes:

``--demo``
    run the synthetic one-file demo (no checkout, no model);

``--stage mechanism|tuning|formative|heldout_live|heldout_verified``
    load the tasks of that stage from the local parquet copies, run each method
    on them and append one JSONL row per session.  Real runs need a checkout
    per repository (``--workspace-root``, laid out as
    ``<root>/<owner>/<name>``) and, for useful repairs, an LLM agent; the
    scripted agent only exercises the framework.

Examples
--------
    python scripts/run_experiment.py --demo --out runs/demo

    python scripts/run_experiment.py --stage mechanism \
        --methods full_framework,fixed_shared,rq2_module_deactivation \
        --workspace-root /checkouts --attempts 2 --participants 60 \
        --out runs/mechanism

    python scripts/run_experiment.py --stage heldout_live \
        --methods full_framework,hula --agent llm \
        --llm-command "python my_model.py" --out runs/heldout_live
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Callable, List, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from adf.host import CommandCheckRunner, Host, HostBoundaries, ScriptedCheckRunner, WorkspaceRepository, copy_workspace
from adf.policies import LLMAgentPolicy, ScriptedAgent, TaskSpec
from adf.model import ContextCondition, module_of

from experiments.materials import build_materials
from experiments.runner import CommandEvaluator, SessionRecord, load_session_records, run_one, write_records
from experiments.study import METHODS, MethodSpec, config_for, make_developer, start_level_for
from experiments.tasks import AssignedTask, StudyStage, load_stage_tasks


class ShellChat:
    """Turn any command (stdin -> stdout) into a chat callable for the LLM agent."""

    def __init__(self, command: str, timeout_s: int = 600) -> None:
        self.command = command
        self.timeout_s = timeout_s

    def __call__(self, prompt: str) -> str:
        completed = subprocess.run(
            self.command,
            shell=True,
            input=prompt,
            capture_output=True,
            text=True,
            timeout=self.timeout_s,
        )
        if completed.returncode != 0:
            raise RuntimeError(f"model command failed: {completed.stderr[-1000:]}")
        return completed.stdout


def _visible_test_paths(workspace: Path, limit: int = 60) -> List[str]:
    paths: List[str] = []
    for path in workspace.rglob("test_*.py"):
        if ".git" in path.parts:
            continue
        paths.append(str(path.relative_to(workspace)).replace("\\", "/"))
        if len(paths) >= limit:
            break
    return sorted(paths)


def _preselect_files(workspace: Path, task, limit: int = 6) -> Tuple[str, ...]:
    """A cheap keyword search over paths, standing in for the agent's search."""

    words = [
        token
        for token in "".join(ch if ch.isalnum() else " " for ch in task.problem_statement.lower()).split()
        if len(token) >= 5
    ][:10]
    hits: List[str] = []
    for path in workspace.rglob("*.py"):
        if ".git" in path.parts:
            continue
        rel = str(path.relative_to(workspace)).replace("\\", "/")
        if any(word in rel.lower() for word in words):
            hits.append(rel)
            if len(hits) >= limit:
                break
    return tuple(hits)


def _make_host(item: AssignedTask, workspace_root: Path, run_dir: Path, use_commands: bool) -> Host:
    source = workspace_root / item.repo
    if not source.exists():
        raise FileNotFoundError(
            f"no checkout for {item.repo!r} under {workspace_root}; "
            "provide one directory per repository"
        )
    target = run_dir / "workspaces" / f"{item.task.instance_id}-{run_dir.name}"
    copy_workspace(source, target)
    repository = WorkspaceRepository(target)
    boundaries = HostBoundaries()
    runner = CommandCheckRunner(repository, workdir=str(target)) if use_commands else ScriptedCheckRunner(lambda spec, snap: True)
    return Host(repository, boundaries, check_runner=runner)


def _task_spec(item: AssignedTask, workspace_root: Optional[Path], preselect: bool) -> TaskSpec:
    hint_files: Sequence[str] = ()
    if preselect and workspace_root is not None:
        source = workspace_root / item.repo
        if source.exists():
            hint_files = _preselect_files(source, item.task)
    return TaskSpec(
        task_id=item.task.instance_id,
        problem_statement=item.task.problem_statement,
        repo=item.task.repo,
        base_commit=item.task.base_commit,
        targeted_checks=item.task.fail_to_pass,
        regression_checks=item.task.pass_to_pass,
        hint_files=tuple(hint_files),
    )


def _run_demo(out: Path) -> int:
    from scripts.run_demo import main as demo_main

    return demo_main(["--out", str(out)])


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--demo", action="store_true", help="run the synthetic demo instead of a stage")
    parser.add_argument("--stage", default=None, choices=[stage.value for stage in StudyStage])
    parser.add_argument("--methods", default="full_framework", help="comma-separated method names")
    parser.add_argument("--workspace-root", default=None, help="directory with one checkout per repository")
    parser.add_argument("--attempts", type=int, default=1)
    parser.add_argument("--participants", type=int, default=60)
    parser.add_argument("--agent", choices=["scripted", "llm"], default="scripted")
    parser.add_argument("--llm-command", default=None, help="shell command: stdin prompt, stdout answer")
    parser.add_argument("--preselect", action="store_true", help="use a keyword search to seed the agent's visible files")
    parser.add_argument("--run-commands", action="store_true", help="run test commands through the host")
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    if args.demo:
        return _run_demo(out)

    if not args.stage:
        parser.error("--stage or --demo is required")
    if not args.workspace_root and args.agent == "llm":
        parser.error("--workspace-root is required for LLM runs")

    stage = StudyStage(args.stage)
    assigned = load_stage_tasks(stage, seed=13)
    (out / f"tasks-{stage.value}.json").write_text(
        json.dumps([item.to_dict() for item in assigned], indent=2), encoding="utf-8"
    )
    workspace_root = Path(args.workspace_root) if args.workspace_root else None
    participants = [f"p{index:03d}" for index in range(1, args.participants + 1)]
    agent_factory: Callable[[AssignedTask], object]
    if args.agent == "llm":
        if not args.llm_command:
            parser.error("--llm-command is required with --agent llm")
        chat = ShellChat(args.llm_command)
        agent_factory = lambda item: LLMAgentPolicy(chat)
    else:
        agent_factory = lambda item: ScriptedAgent()

    for method_name in [name.strip() for name in args.methods.split(",") if name.strip()]:
        if method_name not in METHODS:
            parser.error(f"unknown method {method_name!r}; known: {', '.join(sorted(METHODS))}")
        method: MethodSpec = METHODS[method_name]
        records: List[SessionRecord] = []
        for index, item in enumerate(assigned):
            for attempt in range(1, args.attempts + 1):
                participant = participants[(index * args.attempts + attempt - 1) % len(participants)]
                if workspace_root is None:
                    raise FileNotFoundError("a workspace root is required for stage runs")
                host = _make_host(item, workspace_root, out, args.run_commands)
                task_spec = _task_spec(item, workspace_root, args.preselect)
                record, _ = run_one(
                    item,
                    method,
                    host=host,
                    task_spec=task_spec,
                    agent=agent_factory(item),
                    config=config_for(method),
                    evaluator=CommandEvaluator() if args.run_commands else None,
                    participant_id=participant,
                    attempt=attempt,
                )
                records.append(record)
        write_records(records, out / "sessions.jsonl", append=True)
        successes = sum(1 for record in records if record.success)
        print(f"{method_name}: {successes}/{len(records)} sessions succeeded")
    print(f"wrote {out / 'sessions.jsonl'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
