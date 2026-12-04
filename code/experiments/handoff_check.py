"""Timed record checking at handover (RQ4).

"After reading a final record, the incoming developer had to explain why repair
stopped, how the original participant interpreted the requirements, and which
changes had been confirmed.  They also identified the version targeted by each
check, which evidence remained valid, and which requirements lacked support."
-- Section 4.6

Each check has an 8-minute limit and counts as successful only if all required
conclusions and the original records cited for them are correct.  A successful
check scores its actual response time; any wrong or unfinished check scores 8
minutes.  Correctly identifying a genuine lack of support also earns credit.

The module produces exactly the rows :mod:`rq.rq4_overall` consumes, so the
record-checking experiment and its analysis stay separate.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from adf.model import stable_id
from adf.records import FinalRecord, reference_answers

__all__ = [
    "HandoffQuestion",
    "QUESTIONS",
    "HandoffResult",
    "present_record",
    "score_answers",
    "run_check",
    "record_check_row",
    "ReferenceAnswerer",
]

TIME_LIMIT_MIN = 8.0


@dataclass(frozen=True)
class HandoffQuestion:
    key: str
    prompt: str

    def to_dict(self) -> Dict[str, str]:
        return {"key": self.key, "prompt": self.prompt}


QUESTIONS: Tuple[HandoffQuestion, ...] = (
    HandoffQuestion("why_stopped", "Why did the repair stop? Cite the record."),
    HandoffQuestion("interpretation", "How did the original participant interpret the requirements?"),
    HandoffQuestion("confirmed_changes", "Which changes were confirmed?"),
    HandoffQuestion("check_versions", "Which code version did each check target?"),
    HandoffQuestion("valid_evidence", "Which evidence is still valid?"),
    HandoffQuestion(
        "unsupported_requirements",
        "Which requirements still lack support? A genuine lack of support is a correct answer.",
    ),
)


@dataclass
class HandoffResult:
    check_id: str
    task_id: str
    method: str
    dataset: str
    correct: bool
    response_time_min: float
    scored_time_min: float
    per_question: Dict[str, bool] = field(default_factory=dict)
    answers: Dict[str, Any] = field(default_factory=dict)
    detail: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "check_id": self.check_id,
            "task_id": self.task_id,
            "method": self.method,
            "dataset": self.dataset,
            "correct": self.correct,
            "response_time_min": round(self.response_time_min, 3),
            "scored_time_min": round(self.scored_time_min, 3),
            "per_question": dict(self.per_question),
            "detail": self.detail,
        }


def present_record(record: FinalRecord) -> str:
    """The uncurated record shown to the incoming developer."""

    return record.render_markdown()


def _normalise(value: Any) -> str:
    return " ".join(str(value).split()).strip().lower()


def _text_match(answer: Any, reference: Any) -> bool:
    a = _normalise(answer)
    b = _normalise(reference)
    if not a:
        return False
    if a == b or b in a:
        return True
    tokens_a = set(a.split())
    tokens_b = set(b.split())
    if not tokens_b:
        return False
    return len(tokens_a & tokens_b) / len(tokens_b) >= 0.6


def _set_match(answer: Any, reference: Any) -> bool:
    if isinstance(answer, str):
        answer = [part.strip() for part in answer.split(",") if part.strip()]
    if answer is None:
        return False
    return set(map(str, answer)) == set(map(str, reference))


def _mapping_match(answer: Any, reference: Any) -> bool:
    if isinstance(answer, str):
        try:
            answer = json.loads(answer)
        except ValueError:
            return False
    if not isinstance(answer, dict):
        return False
    return {str(k): str(v) for k, v in answer.items()} == {str(k): str(v) for k, v in reference.items()}


def score_answers(answers: Dict[str, Any], record: FinalRecord) -> Tuple[bool, Dict[str, bool]]:
    """All-or-nothing scoring against the reference answers."""

    reference = reference_answers(record)
    checks: Dict[str, bool] = {}
    checks["why_stopped"] = _text_match(answers.get("why_stopped"), reference["why_stopped"])
    checks["interpretation"] = _text_match(answers.get("interpretation"), reference["interpretation"])
    checks["confirmed_changes"] = _set_match(answers.get("confirmed_changes"), reference["confirmed_changes"])
    checks["check_versions"] = _mapping_match(answers.get("check_versions"), reference["check_versions"])
    checks["valid_evidence"] = _set_match(answers.get("valid_evidence"), reference["valid_evidence"])
    checks["unsupported_requirements"] = _set_match(
        answers.get("unsupported_requirements"), reference["unsupported_requirements"]
    )
    return all(checks.values()), checks


def run_check(
    record: FinalRecord,
    answerer: Callable[[FinalRecord], Dict[str, Any]],
    *,
    dataset: str = "live",
    method: str = "full_framework",
    checker_id: str = "c01",
    repair_participant_id: str = "p01",
    time_limit_min: float = TIME_LIMIT_MIN,
    check_id: str = "",
) -> HandoffResult:
    """Administer one timed record check and score it.

    ``answerer`` receives the record, reads it and returns the six answers.
    The caller is responsible for honouring ``time_limit_min``; the elapsed
    time reported here is measured around the answerer call.
    """

    started = time.time()
    answers = answerer(record)
    elapsed = (time.time() - started) / 60.0
    if elapsed > time_limit_min:
        return HandoffResult(
            check_id=check_id or stable_id("check", record.session_id, method, checker_id),
            task_id=record.task_id,
            method=method,
            dataset=dataset,
            correct=False,
            response_time_min=elapsed,
            scored_time_min=TIME_LIMIT_MIN,
            per_question={q.key: False for q in QUESTIONS},
            answers=answers,
            detail="time limit exceeded",
        )
    correct, per_question = score_answers(answers, record)
    return HandoffResult(
        check_id=check_id or stable_id("check", record.session_id, method, checker_id),
        task_id=record.task_id,
        method=method,
        dataset=dataset,
        correct=correct,
        response_time_min=elapsed,
        scored_time_min=elapsed if correct else TIME_LIMIT_MIN,
        per_question=per_question,
        answers=answers,
        detail="all required conclusions correct" if correct else "incorrect or incomplete",
    )


def record_check_row(
    result: HandoffResult,
    *,
    repair_participant_id: str,
    checker_id: str,
    order: int = 1,
    checker_experience_years: float = 0.0,
    naive: bool = True,
) -> Dict[str, Any]:
    """A row in the format expected by ``rq.rq4_overall.analyze_record_checks``."""

    return {
        "check_id": result.check_id,
        "dataset": result.dataset,
        "method": result.method,
        "task_id": result.task_id,
        "repair_participant_id": repair_participant_id,
        "checker_id": checker_id,
        "correct": result.correct,
        "response_time_min": result.response_time_min,
        "scored_time_min": result.scored_time_min,
        "order": order,
        "checker_experience_years": checker_experience_years,
        "naive": naive,
        "per_question": result.per_question,
    }


class ReferenceAnswerer:
    """Answers from the record itself.

    Useful to smoke-test the protocol: it should always be fully correct, so a
    failing check indicates a problem in the record, not in the checker.
    """

    def __call__(self, record: FinalRecord) -> Dict[str, Any]:
        return reference_answers(record)
