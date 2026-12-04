"""Task materials: low vs high context, the source inventory, and the quizzes.

Section 4.1:

* the **low-context** group received only basic task materials (the fixed issue
  description from the pre-repair version);
* the **high-context** group also received information about repository
  structure and testing instructions.

Section 3.1: CAR "records the type, source, version, delivery time, and
recipient of each item to distinguish what each party received".

To check whether the extra instructions helped developers understand the
repository, a pretest is administered after the basic materials and a posttest
after initial reading but before the first independent search.  Both ask
participants to locate relevant modules and visible test entry points and to
explain dependencies between interfaces; scores are proportions of correct
answers.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from adf.model import (
    ContextCondition,
    MaterialItem,
    MaterialKind,
    MaterialSet,
    module_of,
)

from .tasks import RepairTask

__all__ = [
    "build_materials",
    "structure_text",
    "testing_text",
    "inventory_table",
    "Question",
    "Quiz",
    "build_quiz",
    "score_quiz",
    "PRETEST",
    "POSTTEST",
]


def build_materials(
    task: RepairTask,
    condition: ContextCondition,
    *,
    repo_tree: Optional[Dict[str, Sequence[str]]] = None,
    test_commands: Optional[Sequence[str]] = None,
    visible_test_paths: Optional[Sequence[str]] = None,
    delivered_min: float = 0.0,
) -> MaterialSet:
    """Construct the material set for one condition.

    The issue description is fixed and always present.  High context adds the
    repository structure map and testing instructions; nothing else differs
    between the two conditions.
    """

    issue_text = task.problem_statement
    materials = MaterialSet(
        issue_text=issue_text,
        repo_version=task.base_commit,
        condition=condition,
        notes=f"{task.instance_id} ({task.repo})",
    )
    materials.add(
        MaterialItem.of(
            MaterialKind.ISSUE,
            f"{task.instance_id}#issue",
            issue_text,
            task.base_commit,
            recipient="both",
            delivered_min=delivered_min,
        )
    )
    if condition is ContextCondition.HIGH:
        tree = dict(repo_tree or _default_tree(task, visible_test_paths))
        materials.add(
            MaterialItem.of(
                MaterialKind.REPOSITORY_STRUCTURE,
                f"{task.instance_id}#structure",
                structure_text(tree),
                task.base_commit,
                recipient="both",
                delivered_min=delivered_min,
            )
        )
        materials.add(
            MaterialItem.of(
                MaterialKind.TESTING_INSTRUCTION,
                f"{task.instance_id}#testing",
                testing_text(
                    test_commands or task.test_cmds,
                    visible_test_paths or _test_paths_from_tree(tree),
                ),
                task.base_commit,
                recipient="both",
                delivered_min=delivered_min,
            )
        )
    return materials


def structure_text(tree: Dict[str, Sequence[str]]) -> str:
    """Render a repository structure map (module -> files)."""

    lines: List[str] = ["Repository structure (module: files)"]
    for module in sorted(tree):
        files = sorted(tree[module])
        preview = ", ".join(files[:12])
        if len(files) > 12:
            preview += f", ... ({len(files)} files)"
        lines.append(f"- {module}: {preview}")
    return "\n".join(lines)


def testing_text(commands: Sequence[str], test_paths: Sequence[str]) -> str:
    """Render the testing instructions handed to the high-context group."""

    lines: List[str] = ["Testing instructions"]
    if commands:
        lines.append("Commands:")
        lines.extend(f"  {command}" for command in commands)
    else:
        lines.append("Commands: pytest -q")
    if test_paths:
        lines.append("Visible test entry points:")
        lines.extend(f"  {path}" for path in sorted(test_paths)[:40])
    return "\n".join(lines)


def inventory_table(materials: MaterialSet) -> List[Dict[str, object]]:
    return [item.to_dict() for item in materials.items]


def _default_tree(
    task: RepairTask,
    visible_test_paths: Optional[Sequence[str]],
) -> Dict[str, List[str]]:
    """A minimal structure map when no checkout is available."""

    tree: Dict[str, List[str]] = {}
    for check in task.fail_to_pass + task.pass_to_pass:
        path = check.split("::")[0]
        if path:
            tree.setdefault(module_of(path), []).append(path)
    for path in visible_test_paths or ():
        tree.setdefault(module_of(path), []).append(path)
    if not tree:
        tree = {".": ["<repository files>"]}
    return {module: sorted(set(files)) for module, files in tree.items()}


def _test_paths_from_tree(tree: Dict[str, Sequence[str]]) -> List[str]:
    paths: List[str] = []
    for files in tree.values():
        for path in files:
            name = path.rsplit("/", 1)[-1]
            if name.startswith("test_") or name.endswith("_test.py") or "/tests/" in path:
                paths.append(path)
    return sorted(set(paths))


# ---------------------------------------------------------------------------
# pretest / posttest
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Question:
    id: str
    prompt: str
    answer_keys: Tuple[str, ...]
    kind: str = "locate"

    def matches(self, answer: str) -> bool:
        text = _normalise(answer)
        if not text:
            return False
        for key in self.answer_keys:
            key_norm = _normalise(key)
            if not key_norm:
                continue
            if key_norm in text or text in key_norm:
                return True
        return False


@dataclass
class Quiz:
    name: str
    questions: Tuple[Question, ...]

    def answers_needed(self) -> List[str]:
        return [q.id for q in self.questions]


PRETEST = "pretest"
POSTTEST = "posttest"


def build_quiz(
    task: RepairTask,
    materials: MaterialSet,
    *,
    name: str = PRETEST,
    visible_test_paths: Optional[Sequence[str]] = None,
) -> Quiz:
    """Build the pretest/posttest questions from the visible materials only."""

    keywords = _keywords(task.problem_statement)
    tree = _tree_from_materials(materials)
    relevant_modules = sorted(
        {
            module
            for module, files in tree.items()
            if any(keyword in (module + " " + " ".join(files)).lower() for keyword in keywords)
        }
    ) or sorted(tree)[:3]
    test_paths = [p for p in (visible_test_paths or _test_paths_from_tree(tree))]
    questions = [
        Question(
            id="modules",
            prompt="Which module(s) are most likely to contain the behavior described by the issue?",
            answer_keys=tuple(relevant_modules),
            kind="locate",
        ),
        Question(
            id="tests",
            prompt="Name a visible test entry point related to the reported behavior.",
            answer_keys=tuple(test_paths[:20]),
            kind="tests",
        ),
        Question(
            id="dependencies",
            prompt="Which interface dependencies does the issue description mention?",
            answer_keys=tuple(keywords[:12]),
            kind="dependencies",
        ),
    ]
    return Quiz(name=name, questions=tuple(questions))


def score_quiz(quiz: Quiz, answers: Dict[str, str]) -> float:
    """Proportion of correct answers (Section 4.1)."""

    if not quiz.questions:
        return 0.0
    correct = 0
    for question in quiz.questions:
        answer = answers.get(question.id, "")
        if question.matches(answer):
            correct += 1
    return correct / len(quiz.questions)


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
_STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "when", "have", "has",
    "not", "are", "was", "were", "will", "would", "should", "could", "into",
    "than", "then", "there", "their", "which", "while", "such", "also", "but",
}


def _keywords(text: str, limit: int = 24) -> List[str]:
    tokens = re.findall(r"[A-Za-z_][A-Za-z0-9_.]{2,}", text.lower())
    seen: List[str] = []
    for token in tokens:
        if token in _STOPWORDS or token in seen:
            continue
        seen.append(token)
    return seen[:limit]


def _normalise(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9_.]+", (text or "").lower()))


def _tree_from_materials(materials: MaterialSet) -> Dict[str, List[str]]:
    tree: Dict[str, List[str]] = {}
    for item in materials.of_kind(MaterialKind.REPOSITORY_STRUCTURE):
        for line in item.text.splitlines():
            stripped = line.strip()
            if not stripped.startswith("- "):
                continue
            body = stripped[2:]
            if ":" not in body:
                continue
            module, files = body.split(":", 1)
            tree[module.strip()] = [f.strip() for f in files.split(",") if f.strip()]
    return tree
