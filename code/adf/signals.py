"""Review signals: the four situations that warrant human reconsideration.

Section 3.2.2:

* **search dispersion** -- visiting at least 4 new modules in the last 8
  completed actions without a stable root cause;
* **repeated hypothesis rejection** -- rejecting a hypothesis and changing
  action at least 2 times within the current work unit;
* **scope drift** -- proposed edits affecting more than 2 times the number of
  files in a nonempty plan, or crossing a planned module boundary;
* **behavioral inconsistency** -- an observation that conflicts with a sourced
  behavioral expectation.

The window and module thresholds were set on 24 internal tuning tasks and are
held fixed by :class:`adf.config.SignalThresholds`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from .config import SignalThresholds
from .ledger import Ledger
from .model import ActionKind, Diff, ScopeBaseline, module_of, stable_id

__all__ = [
    "ActionRecord",
    "Observation",
    "SignalInput",
    "Signal",
    "ReviewSignalDetector",
]


@dataclass(frozen=True)
class ActionRecord:
    """One completed action, as the detector sees it."""

    action_id: str
    kind: ActionKind
    target: str
    module: str
    goal_key: str = ""
    at_min: float = 0.0
    completed: bool = True

    def to_dict(self) -> Dict[str, object]:
        return {
            "action_id": self.action_id,
            "kind": self.kind.value,
            "target": self.target,
            "module": self.module,
            "goal_key": self.goal_key,
            "at_min": self.at_min,
            "completed": self.completed,
        }


@dataclass(frozen=True)
class Observation:
    """An observed behavior compared with an expectation that has a source."""

    id: str
    target: str
    expected: str
    observed: str
    expected_source: str = ""
    at_min: float = 0.0

    @property
    def inconsistent(self) -> bool:
        return bool(self.expected_source) and _normalise(self.expected) != _normalise(self.observed)


@dataclass
class SignalInput:
    """Everything the detector needs for one round."""

    actions: Tuple[ActionRecord, ...] = ()
    root_cause_stable: bool = False
    diagnosis_evidence_ids: Tuple[str, ...] = ()
    hypothesis_rejections: int = 0
    current_work_unit: str = ""
    plan: Optional[ScopeBaseline] = None
    proposed_diff: Optional[Diff] = None
    observations: Tuple[Observation, ...] = ()
    stage_index: int = 0


@dataclass(frozen=True)
class Signal:
    """A candidate issue raised by the detector; the developer checks it."""

    id: str
    kind: str
    target: str
    summary: str
    details: Tuple[str, ...] = ()
    stage_index: int = 0
    at_min: float = 0.0

    def to_dict(self) -> Dict[str, object]:
        return {
            "id": self.id,
            "kind": self.kind,
            "target": self.target,
            "summary": self.summary,
            "details": list(self.details),
            "stage_index": self.stage_index,
            "at_min": self.at_min,
        }


class ReviewSignalDetector:
    """Apply the four definitions to the current session state."""

    def __init__(
        self,
        thresholds: Optional[SignalThresholds] = None,
        ledger: Optional[Ledger] = None,
    ) -> None:
        self.thresholds = thresholds or SignalThresholds()
        self.ledger = ledger
        self._emitted: set[Tuple[str, str, int]] = set()

    # ------------------------------------------------------------------
    def detect(self, state: SignalInput) -> List[Signal]:
        """Return the signals that hold *and* were not already raised."""

        signals: List[Signal] = []

        dispersion = self._search_dispersion(state)
        if dispersion is not None:
            signals.append(dispersion)

        rejection = self._repeated_rejection(state)
        if rejection is not None:
            signals.append(rejection)

        drift = self._scope_drift(state)
        if drift is not None:
            signals.append(drift)

        inconsistency = self._behavioral_inconsistency(state)
        if inconsistency is not None:
            signals.append(inconsistency)

        fresh: List[Signal] = []
        for signal in signals:
            key = (signal.kind, signal.target, state.stage_index)
            if key in self._emitted:
                continue
            self._emitted.add(key)
            fresh.append(signal)
        if fresh and self.ledger is not None:
            self.ledger.record(
                "signals.raised",
                actor="ESR-signals",
                signals=[s.to_dict() for s in fresh],
                stage=state.stage_index,
            )
        return fresh

    # ------------------------------------------------------------------
    def _search_dispersion(self, state: SignalInput) -> Optional[Signal]:
        if state.root_cause_stable:
            return None
        completed = [a for a in state.actions if a.completed]
        window = completed[-self.thresholds.window_actions :]
        if len(window) < self.thresholds.window_actions:
            return None
        modules = {a.module for a in window}
        if len(modules) < self.thresholds.new_modules_in_window:
            return None
        return Signal(
            id=stable_id("sig", "dispersion", state.stage_index, tuple(sorted(modules))),
            kind="search_dispersion",
            target=state.current_work_unit or (window[-1].target if window else ""),
            summary=(
                f"visited {len(modules)} modules in the last {len(window)} completed actions "
                "without a stable root cause"
            ),
            details=tuple(sorted(modules)),
            stage_index=state.stage_index,
            at_min=window[-1].at_min if window else 0.0,
        )

    def _repeated_rejection(self, state: SignalInput) -> Optional[Signal]:
        if state.hypothesis_rejections < self.thresholds.hypothesis_rejections:
            return None
        return Signal(
            id=stable_id("sig", "rejection", state.stage_index, state.current_work_unit,
                         state.hypothesis_rejections),
            kind="repeated_hypothesis_rejection",
            target=state.current_work_unit or "current work unit",
            summary=(
                f"rejected {state.hypothesis_rejections} hypotheses and changed action in the "
                "current work unit"
            ),
            details=(f"rejections={state.hypothesis_rejections}",),
            stage_index=state.stage_index,
        )

    def _scope_drift(self, state: SignalInput) -> Optional[Signal]:
        diff = state.proposed_diff
        plan = state.plan
        if diff is None or diff.n_files == 0:
            return None
        details: List[str] = []
        if plan is not None and plan.paths:
            ratio = diff.n_files / max(1, plan.file_count)
            if ratio > self.thresholds.scope_drift_ratio:
                details.append(
                    f"{diff.n_files} affected file(s) vs {plan.file_count} planned (> {self.thresholds.scope_drift_ratio}x)"
                )
            planned_modules = set(plan.modules)
            crossed = [m for m in diff.modules if planned_modules and m not in planned_modules]
            if crossed:
                details.append(f"crosses planned module boundary: {crossed}")
        if not details:
            return None
        return Signal(
            id=stable_id("sig", "scope_drift", state.stage_index, tuple(diff.paths)),
            kind="scope_drift",
            target=state.current_work_unit or (plan.paths[0] if plan and plan.paths else ""),
            summary="proposed edits exceed the planned scope",
            details=tuple(details),
            stage_index=state.stage_index,
        )

    def _behavioral_inconsistency(self, state: SignalInput) -> Optional[Signal]:
        conflicts = [
            o
            for o in state.observations
            if o.inconsistent
            and (o.expected_source or not self.thresholds.require_sourced_expectation)
        ]
        if not conflicts:
            return None
        observation = conflicts[-1]
        return Signal(
            id=stable_id("sig", "inconsistency", state.stage_index, observation.id),
            kind="behavioral_inconsistency",
            target=observation.target,
            summary=(
                f"observed behavior {observation.observed!r} conflicts with sourced expectation "
                f"{observation.expected!r}"
            ),
            details=(f"source={observation.expected_source}", f"observation={observation.id}"),
            stage_index=state.stage_index,
            at_min=observation.at_min,
        )


def _normalise(text: str) -> str:
    return " ".join(text.split()).strip().lower()
