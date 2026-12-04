"""Repair tasks and the study design of Table 2.

The design selected 552 tasks from fixed releases of SWE-bench-Live and
SWE-bench Verified, allocated across four stages:

=============  ===============================================  =====
Stage          Repositories (task counts)                       Total
=============  ===============================================  =====
Formative      matplotlib (60), xarray (60)                     120
Internal tune  pylint (24)                                       24
Mechanism      sphinx (60), pdm (60)                            120
Held-out Live  conan (72), python-babel (72), falcon (72)       216
Held-out Ver.  django (24), scikit-learn (24), sympy (12),       72
               pytest (12)
=============  ===============================================  =====

Tasks from the same repository stay in the same stage, and within a stage the
tasks of one repository are paired by test runtime, issue description length
and module size before the material condition is randomised.
"""

from __future__ import annotations

import json
import os
import random
from dataclasses import dataclass, field, replace
from enum import Enum
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from adf.model import ContextCondition, stable_id

__all__ = [
    "StudyStage",
    "StageAllocation",
    "STAGE_ALLOCATION",
    "RepairTask",
    "AssignedTask",
    "default_raw_dir",
    "load_dataset",
    "load_stage_tasks",
    "assign_contexts",
    "stage_summary",
    "REPO_ALIASES",
]


class StudyStage(str, Enum):
    FORMATIVE = "formative"
    TUNING = "tuning"
    MECHANISM = "mechanism"
    HELDOUT_LIVE = "heldout_live"
    HELDOUT_VERIFIED = "heldout_verified"

    def __str__(self) -> str:  # pragma: no cover - cosmetic
        return self.value


@dataclass(frozen=True)
class StageAllocation:
    stage: StudyStage
    dataset: str
    repos: Tuple[Tuple[str, int], ...]

    @property
    def total(self) -> int:
        return sum(count for _, count in self.repos)


STAGE_ALLOCATION: Dict[StudyStage, StageAllocation] = {
    StudyStage.FORMATIVE: StageAllocation(
        StudyStage.FORMATIVE, "live", (("matplotlib", 60), ("xarray", 60))
    ),
    StudyStage.TUNING: StageAllocation(StudyStage.TUNING, "live", (("pylint", 24),)),
    StudyStage.MECHANISM: StageAllocation(
        StudyStage.MECHANISM, "live", (("sphinx", 60), ("pdm", 60))
    ),
    StudyStage.HELDOUT_LIVE: StageAllocation(
        StudyStage.HELDOUT_LIVE,
        "live",
        (("conan", 72), ("python-babel", 72), ("falcon", 72)),
    ),
    StudyStage.HELDOUT_VERIFIED: StageAllocation(
        StudyStage.HELDOUT_VERIFIED,
        "verified",
        (("django", 24), ("scikit-learn", 24), ("sympy", 12), ("pytest", 12)),
    ),
}

#: The repository directory name is compared against these aliases.
REPO_ALIASES: Dict[str, Tuple[str, ...]] = {
    "matplotlib": ("matplotlib",),
    "xarray": ("xarray",),
    "pylint": ("pylint", "astroid"),
    "sphinx": ("sphinx",),
    "pdm": ("pdm",),
    "conan": ("conan", "conan-io"),
    "python-babel": ("babel", "python-babel"),
    "falcon": ("falcon", "falconry"),
    "django": ("django",),
    "scikit-learn": ("scikit-learn", "sklearn"),
    "sympy": ("sympy",),
    "pytest": ("pytest", "pytest-dev"),
}


# ---------------------------------------------------------------------------
# task record
# ---------------------------------------------------------------------------
@dataclass
class RepairTask:
    """One defect to repair; a session is one attempt at it."""

    instance_id: str
    repo: str
    dataset: str
    problem_statement: str
    base_commit: str = ""
    fail_to_pass: Tuple[str, ...] = ()
    pass_to_pass: Tuple[str, ...] = ()
    test_cmds: Tuple[str, ...] = ()
    docker_image: str = ""
    difficulty: Dict[str, Any] = field(default_factory=dict)
    created_at: str = ""
    patch: str = ""
    stage: Optional[StudyStage] = None

    # pairing factors (Section 4.1)
    @property
    def issue_chars(self) -> int:
        return len(self.problem_statement)

    @property
    def difficulty_lines(self) -> int:
        value = self.difficulty.get("lines") if isinstance(self.difficulty, dict) else None
        try:
            return int(value or 0)
        except (TypeError, ValueError):
            return 0

    @property
    def module_size(self) -> int:
        value = self.difficulty.get("files") if isinstance(self.difficulty, dict) else None
        try:
            return int(value or 0)
        except (TypeError, ValueError):
            return 0

    @property
    def repo_name(self) -> str:
        return self.repo.split("/")[-1].lower()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "instance_id": self.instance_id,
            "repo": self.repo,
            "dataset": self.dataset,
            "base_commit": self.base_commit,
            "issue_chars": self.issue_chars,
            "fail_to_pass": list(self.fail_to_pass),
            "pass_to_pass": list(self.pass_to_pass[:20]),
            "test_cmds": list(self.test_cmds),
            "docker_image": self.docker_image,
            "difficulty": dict(self.difficulty),
            "stage": self.stage.value if self.stage else None,
        }


@dataclass(frozen=True)
class AssignedTask:
    """A task together with its stage and material condition."""

    task: RepairTask
    stage: StudyStage
    condition: ContextCondition
    pair_id: str
    repo: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "task": self.task.to_dict(),
            "stage": self.stage.value,
            "condition": self.condition.value,
            "pair_id": self.pair_id,
            "repo": self.repo,
        }


# ---------------------------------------------------------------------------
# loading
# ---------------------------------------------------------------------------
def default_raw_dir() -> Path:
    """``data/_raw`` relative to the repository root."""

    here = Path(__file__).resolve()
    for candidate in (here.parents[2] / "data" / "_raw", here.parents[1] / "data" / "_raw"):
        if candidate.exists():
            return candidate
    return here.parents[2] / "data" / "_raw"


_LIVE_FILES = ("live_lite.parquet", "live_verified.parquet", "live_full_0.parquet", "live_full_1.parquet")
_VERIFIED_FILES = ("verified_test.parquet",)


def load_dataset(
    dataset: str,
    raw_dir: Optional[str | Path] = None,
    *,
    repos: Optional[Sequence[str]] = None,
) -> List[RepairTask]:
    """Load tasks of one benchmark from the local parquet copies.

    ``dataset`` is ``"live"`` or ``"verified"``.  When several live shards are
    present they are concatenated and de-duplicated by ``instance_id``.
    """

    raw_dir = Path(raw_dir) if raw_dir else default_raw_dir()
    files = _LIVE_FILES if dataset == "live" else _VERIFIED_FILES
    frames = []
    for name in files:
        path = raw_dir / name
        if not path.exists():
            continue
        frames.append(_read_parquet(path))
    if not frames:
        raise FileNotFoundError(
            f"no {dataset} parquet found under {raw_dir}; expected one of {files}. "
            "Install pyarrow (see code/requirements.txt) to read parquet files."
        )
    rows: Dict[str, RepairTask] = {}
    for frame in frames:
        for record in frame:
            task = _to_task(record, dataset)
            if task is None:
                continue
            if repos and not _repo_matches(task, repos):
                continue
            rows.setdefault(task.instance_id, task)
    tasks = sorted(rows.values(), key=lambda t: (t.repo_name, t.instance_id))
    return tasks


def _read_parquet(path: Path) -> List[Dict[str, Any]]:
    try:
        import pandas as pd  # type: ignore
    except ImportError as exc:  # pragma: no cover - environment dependent
        raise RuntimeError("pandas is required to load the task files") from exc
    frame = pd.read_parquet(path)
    return frame.to_dict(orient="records")


def _to_task(record: Dict[str, Any], dataset: str) -> Optional[RepairTask]:
    instance_id = str(record.get("instance_id") or "").strip()
    if not instance_id:
        return None
    fail_to_pass = _as_tuple(record.get("FAIL_TO_PASS"))
    pass_to_pass = _as_tuple(record.get("PASS_TO_PASS"))
    difficulty = record.get("difficulty")
    if isinstance(difficulty, str):
        try:
            difficulty = json.loads(difficulty)
        except (TypeError, ValueError):
            difficulty = {}
    if not isinstance(difficulty, dict):
        difficulty = {}
    return RepairTask(
        instance_id=instance_id,
        repo=str(record.get("repo") or ""),
        dataset=dataset,
        problem_statement=str(record.get("problem_statement") or ""),
        base_commit=str(record.get("base_commit") or ""),
        fail_to_pass=fail_to_pass,
        pass_to_pass=pass_to_pass,
        test_cmds=_as_tuple(record.get("test_cmds")),
        docker_image=str(record.get("docker_image") or ""),
        difficulty=difficulty,
        created_at=str(record.get("created_at") or ""),
        patch=str(record.get("patch") or ""),
    )


def _as_tuple(value: Any) -> Tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, (list, tuple)):
        return tuple(str(v) for v in value)
    if isinstance(value, str):
        text = value.strip()
        if text.startswith("["):
            try:
                parsed = json.loads(text)
                if isinstance(parsed, list):
                    return tuple(str(v) for v in parsed)
            except ValueError:
                pass
        return (text,) if text else ()
    return (str(value),)


def _repo_matches(task: RepairTask, repos: Sequence[str]) -> bool:
    name = task.repo_name
    for repo in repos:
        for alias in REPO_ALIASES.get(repo, (repo,)):
            if name == alias or name.startswith(alias):
                return True
    return False


# ---------------------------------------------------------------------------
# stage selection and pairing
# ---------------------------------------------------------------------------
def load_stage_tasks(
    stage: StudyStage,
    *,
    raw_dir: Optional[str | Path] = None,
    seed: int = 13,
) -> List[AssignedTask]:
    """Select the tasks of one stage and assign material conditions."""

    allocation = STAGE_ALLOCATION[stage]
    repos = [repo for repo, _ in allocation.repos]
    pool = load_dataset(allocation.dataset, raw_dir, repos=repos)
    rng = random.Random(seed)
    selected: List[RepairTask] = []
    for repo, count in allocation.repos:
        candidates = [task for task in pool if _repo_matches(task, (repo,))]
        candidates.sort(key=lambda t: (t.difficulty_lines, t.issue_chars, t.instance_id))
        if len(candidates) < count:
            raise ValueError(
                f"{repo}: requested {count} tasks for stage {stage.value}, "
                f"only {len(candidates)} are available in the local dataset"
            )
        chosen = candidates[:count]
        for task in chosen:
            task.stage = stage
        selected.extend(chosen)
        rng.shuffle(chosen)
    return assign_contexts(selected, stage=stage, seed=seed)


def assign_contexts(
    tasks: Sequence[RepairTask],
    *,
    stage: StudyStage,
    seed: int = 13,
) -> List[AssignedTask]:
    """Pair tasks by the three factors and randomise the context condition.

    "Within each repository, tasks were paired by test runtime, issue
    description length, and module size before random assignment to material
    conditions." -- Section 4.1
    """

    rng = random.Random(seed)
    by_repo: Dict[str, List[RepairTask]] = {}
    for task in tasks:
        key = task.repo_name
        by_repo.setdefault(key, []).append(task)
    assigned: List[AssignedTask] = []
    for repo, group in sorted(by_repo.items()):
        group = sorted(group, key=lambda t: (t.difficulty_lines, t.issue_chars, t.module_size, t.instance_id))
        pairs: List[Tuple[RepairTask, ...]] = []
        for index in range(0, len(group), 2):
            pairs.append(tuple(group[index : index + 2]))
        for pair_index, pair in enumerate(pairs):
            pair_id = stable_id("pair", repo, pair_index, *(t.instance_id for t in pair))
            order = list(pair)
            rng.shuffle(order)
            for position, task in enumerate(order):
                condition = ContextCondition.LOW if position == 0 else ContextCondition.HIGH
                assigned.append(
                    AssignedTask(task=task, stage=stage, condition=condition, pair_id=pair_id, repo=repo)
                )
    assigned.sort(key=lambda a: a.task.instance_id)
    return assigned


def stage_summary(assigned: Sequence[AssignedTask]) -> Dict[str, Any]:
    by_repo: Dict[str, int] = {}
    by_condition: Dict[str, int] = {}
    for item in assigned:
        by_repo[item.repo] = by_repo.get(item.repo, 0) + 1
        by_condition[item.condition.value] = by_condition.get(item.condition.value, 0) + 1
    return {
        "total": len(assigned),
        "by_repo": by_repo,
        "by_condition": by_condition,
        "stage": assigned[0].stage.value if assigned else None,
    }
