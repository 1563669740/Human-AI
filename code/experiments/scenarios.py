"""Prespecified scenario tests for evidence updates and handback rules (RQ2).

The design enumerates "different orderings of approvals, verification, version
changes, and other events, including delayed and duplicate returns", with two
configurations: one that supplies all required evidence links and one with an
explicitly missing verification item.  Incremental updating is compared with
recomputation from all records on every event sequence, item by item: which
evidence remains usable, at which stage its originating action started, and
whether the system permits more work to be delegated to the agent.

:class:`ScenarioWorld` drives a small one-file repair through an event sequence
with the real ESR/RCS implementation.  :class:`ReferenceState` is an
independent, plain-data replay of the same events: it never reads ESR state, so
the comparison tests the incremental engine rather than a second copy of it.

Rule-removal tests (Section 4.4) remove, one at a time:

* withdrawal of support after its basis becomes invalid;
* the first-return check against the launch snapshot;
* the rule that a duplicate return is not fresh work of the current stage.

For each configuration the enumeration reports the shortest event sequence on
which handback is granted although the reference says it must not be.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from enum import Enum
from itertools import product
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from adf.config import EsrRules, RcsRules, SchedulingConfig
from adf.esr import EvidenceStateRepresentation, dep_file
from adf.host import Host, HostBoundaries, ScriptedCheckRunner, VirtualRepository
from adf.ledger import Ledger
from adf.model import (
    Behavior,
    CheckSpec,
    ConclusionKind,
    ContextCondition,
    ControlLevel,
    Diff,
    EscalationGrounds,
    Evidence,
    EvidenceKind,
    EvidenceState,
    FileEdit,
    HostBoundaries as _HostBoundaries,  # noqa: F401  (kept for readability)
    Purpose,
    Requirement,
    RoutingDecision,
    ScopeBaseline,
    SlotKind,
    WorkUnit,
    stable_id,
)
from adf.rcs import ReviewPriorityControlScheduling

__all__ = [
    "Event",
    "EVENT_ORDER",
    "ScenarioConfig",
    "ScenarioStep",
    "ScenarioResult",
    "ScenarioWorld",
    "ReferenceState",
    "run_sequence",
    "enumerate_sequences",
    "run_rule_removal_tests",
    "run_scenarios",
]

BASE_FILE = "module.py"
BASE_CODE = "def f(value):\n    return value\n"
PATCHED_CODE = "def f(value):\n    if value is None:\n        raise ValueError('missing value')\n    return value\n"


class Event(str, Enum):
    APPROVE = "approve"
    VERIFY_TARGETED = "verify_targeted"
    VERIFY_REGRESSION = "verify_regression"
    CODE_CHANGE = "code_change"
    DELAYED_RETURN = "delayed_return"
    DUPLICATE_RETURN = "duplicate_return"
    ESCALATE = "escalate"
    HANDBACK = "handback"

    def __str__(self) -> str:  # pragma: no cover - cosmetic
        return self.value


EVENT_ORDER: Tuple[Event, ...] = (
    Event.APPROVE,
    Event.VERIFY_TARGETED,
    Event.VERIFY_REGRESSION,
    Event.CODE_CHANGE,
    Event.DELAYED_RETURN,
    Event.DUPLICATE_RETURN,
    Event.ESCALATE,
)


@dataclass(frozen=True)
class ScenarioConfig:
    name: str
    complete_links: bool = True
    include_boundary_check: bool = False
    #: the scenarios disable the redundant snapshot guard so that support
    #: *maintenance* is what the test exercises (see the module docstring)
    esr_rules: EsrRules = field(
        default_factory=lambda: replace(EsrRules(), check_slot_requires_current_snapshot=False)
    )
    rcs_rules: RcsRules = field(default_factory=RcsRules)


@dataclass
class ScenarioStep:
    event: str
    engine_handback: bool
    reference_handback: bool
    engine_valid: Tuple[str, ...]
    reference_valid: Tuple[str, ...]
    engine_level: int
    reference_level: int
    reasons: Tuple[str, ...] = ()

    @property
    def mismatch(self) -> bool:
        return (
            self.engine_handback != self.reference_handback
            or set(self.engine_valid) != set(self.reference_valid)
            or self.engine_level != self.reference_level
        )

    def to_dict(self) -> Dict[str, object]:
        return {
            "event": self.event,
            "engine_handback": self.engine_handback,
            "reference_handback": self.reference_handback,
            "engine_valid": list(self.engine_valid),
            "reference_valid": list(self.reference_valid),
            "engine_level": self.engine_level,
            "reference_level": self.reference_level,
            "mismatch": self.mismatch,
            "reasons": list(self.reasons),
        }


@dataclass
class ScenarioResult:
    config: str
    events: Tuple[str, ...]
    steps: Tuple[ScenarioStep, ...]
    mismatches: int
    erroneous_handback: bool

    def to_dict(self) -> Dict[str, object]:
        return {
            "config": self.config,
            "events": list(self.events),
            "steps": [s.to_dict() for s in self.steps],
            "mismatches": self.mismatches,
            "erroneous_handback": self.erroneous_handback,
        }


# ---------------------------------------------------------------------------
# reference model: plain data, no ESR
# ---------------------------------------------------------------------------
@dataclass
class ReferenceState:
    """A from-scratch reading of the same event list (ground truth)."""

    level: int = int(ControlLevel.SHARED)
    stage: int = 0
    version: int = 0
    checks: Dict[str, int] = field(default_factory=dict)
    check_stages: Dict[str, int] = field(default_factory=dict)
    artifacts: set = field(default_factory=set)
    approvals: set = field(default_factory=set)
    invalid_evidence: set = field(default_factory=set)

    def clone(self) -> "ReferenceState":
        return ReferenceState(
            level=self.level,
            stage=self.stage,
            version=self.version,
            checks=dict(self.checks),
            check_stages=dict(self.check_stages),
            artifacts=set(self.artifacts),
            approvals=set(self.approvals),
            invalid_evidence=set(self.invalid_evidence),
        )

    def observe(self, event: Event, *, evidence_id: str = "") -> None:
        """Advance the reference state for one event (except handback)."""

        if event is Event.VERIFY_TARGETED:
            self.checks["targeted"] = self.version
            self.check_stages["targeted"] = self.stage
        elif event is Event.VERIFY_REGRESSION:
            self.checks["regression"] = self.version
            self.check_stages["regression"] = self.stage
        elif event is Event.CODE_CHANGE:
            self.version += 1
            self.artifacts.add(self.version)
        elif event is Event.APPROVE:
            self.approvals.add(self.version)
        elif event is Event.DELAYED_RETURN:
            # a return computed before the last change establishes nothing
            self.invalid_evidence.add(evidence_id)
        elif event is Event.ESCALATE:
            self.level = min(int(ControlLevel.HUMAN_LED), self.level + 1)
            self.stage += 1

    def handback_allowed(self) -> bool:
        if self.level != int(ControlLevel.SHARED):
            return False
        if self.version <= 0 or self.version not in self.artifacts:
            return False
        for purpose in ("targeted", "regression"):
            if self.checks.get(purpose) != self.version:
                return False
            if self.check_stages.get(purpose) != self.stage:
                return False
        return True

    def apply_handback(self) -> None:
        if self.handback_allowed():
            self.level -= 1
            self.stage += 1

    def usable_ids(self, esr: EvidenceStateRepresentation, snapshot: str) -> Tuple[str, ...]:
        """Which records are usable, read from the record contents only."""

        usable: List[str] = []
        for evidence in esr.evidence.values():
            if evidence.id in self.invalid_evidence:
                continue
            if evidence.purpose is Purpose.TARGETED:
                if self.checks.get("targeted") != self.version:
                    continue
                if evidence.snapshot_id != snapshot:
                    continue
            elif evidence.purpose is Purpose.REGRESSION:
                if self.checks.get("regression") != self.version:
                    continue
                if evidence.snapshot_id != snapshot:
                    continue
            elif evidence.purpose is Purpose.ARTIFACT:
                if evidence.snapshot_id != snapshot:
                    continue
            elif evidence.purpose is Purpose.SCOPE:
                pass
            elif evidence.purpose is Purpose.REVIEW:
                pass
            else:
                continue
            usable.append(evidence.id)
        return tuple(sorted(usable))


# ---------------------------------------------------------------------------
# the framework world used by a scenario
# ---------------------------------------------------------------------------
class ScenarioWorld:
    """A one-file repair driven through an event sequence."""

    def __init__(self, config: ScenarioConfig) -> None:
        self.config = config
        self.ledger = Ledger(f"scenario-{config.name}")
        self.repo = VirtualRepository({BASE_FILE: BASE_CODE})
        self.host = Host(
            self.repo,
            HostBoundaries(),
            ledger=self.ledger,
            check_runner=ScriptedCheckRunner(lambda spec, snapshot: True),
        )
        self.esr = EvidenceStateRepresentation(config.esr_rules, self.ledger)
        self.esr.set_snapshot(self.host.snapshot_id)
        self.esr.set_stage(0)
        self.rcs = ReviewPriorityControlScheduling(
            config.rcs_rules,
            SchedulingConfig(lambda_machine=0.1),
            self.esr,
            ledger=self.ledger,
        )
        behaviors = [
            Behavior(
                id=stable_id("beh", "targeted"),
                target="module",
                description="reported defect is absent",
                module="module",
                check_entry="test_reported_defect",
                expected="no exception on missing value",
            )
        ]
        if config.include_boundary_check:
            behaviors.append(
                Behavior(
                    id=stable_id("beh", "boundary"),
                    target="module",
                    description="boundary configuration also skips the check",
                    module="module",
                    check_entry="test_boundary_configuration",
                    expected="boundary behavior preserved",
                )
            )
        requirements = [
            Requirement(id=stable_id("req", b.id), text=b.description, behavior_ids=(b.id,)) for b in behaviors
        ]
        work_units = [
            WorkUnit(
                id=stable_id("wu", b.id),
                target=b.target,
                expected_behavior=b.description,
                check_entry=b.check_entry,
                module=b.module,
                requirement_ids=(requirements[index].id,),
            )
            for index, b in enumerate(behaviors)
        ]
        routing = RoutingDecision(
            level=ControlLevel.SHARED,
            condition=ContextCondition.HIGH,
            inventory=(),
            boundaries=HostBoundaries(),
            repo_version="base",
            scope_baseline=ScopeBaseline(1, (BASE_FILE,), ("module",), "fix the reported defect", approved=True),
        )
        self.rcs.bootstrap(routing, requirements=requirements, behaviors=behaviors, work_units=work_units)
        self.rcs.update_impact((BASE_FILE,))
        self.reference = ReferenceState()
        self._changes = 0

    # -- helpers -----------------------------------------------------------
    def _obligation(self, kind: str):
        for obligation in self.rcs.obligations.values():
            if obligation.kind.value == kind:
                return obligation
        raise KeyError(kind)

    def _slot(self, kind: str):
        obligation = self._obligation(kind)
        for template_id in obligation.template_ids:
            template = self.esr.templates.get(template_id)
            if template is not None:
                return template.slots[0]
        raise KeyError(kind)

    def _register_check(self, kind: str) -> Evidence:
        obligation = self._obligation(kind)
        slot = self._slot(kind)
        spec = slot.check_spec or CheckSpec.make(
            SlotKind.TARGETED_CHECK if kind == "targeted" else SlotKind.REGRESSION_CHECK,
            (f"{obligation.target}:{kind}",),
            {"target": obligation.target},
        )
        evidence = Evidence(
            id=stable_id("ev", kind, self.host.snapshot_id, self.rcs.stage.index),
            kind=EvidenceKind.TOOL_RESULT,
            purpose=Purpose.TARGETED if kind == "targeted" else Purpose.REGRESSION,
            target=obligation.target,
            conclusion=ConclusionKind.PASSED,
            detail=f"{kind} check passed",
            check_spec=spec,
            snapshot_id=self.host.snapshot_id,
            dependencies=(dep_file(BASE_FILE),),
            stage_id=self.rcs.stage.index,
            modules=("module",),
        )
        return self.esr.register_evidence(evidence)

    # -- events ------------------------------------------------------------
    def approve(self) -> None:
        evidence = Evidence(
            id=stable_id("ev", "approval", self.host.snapshot_id),
            kind=EvidenceKind.HUMAN_DECISION,
            purpose=Purpose.SCOPE,
            target="module",
            conclusion=ConclusionKind.AFFIRMED,
            detail="scope approved",
            snapshot_id=self.host.snapshot_id,
            premises={"scope": self.rcs.scope_revision},
            stage_id=self.rcs.stage.index,
            actor="developer",
        )
        self.esr.register_evidence(evidence)

    def verify_targeted(self) -> None:
        self._register_check("targeted")

    def verify_regression(self) -> None:
        self._register_check("regression")

    def code_change(self) -> None:
        self._changes += 1
        content = PATCHED_CODE + f"\n# revision {self._changes}\n"
        diff = self.host.propose(
            Diff(
                edits=(FileEdit(BASE_FILE, self.repo.read(BASE_FILE), content),),
                id=stable_id("diff", self.host.snapshot_id, self._changes),
            )
        )
        snapshot, change = self.host.apply(diff, stage_id=self.rcs.stage.index)
        self.esr.set_snapshot(snapshot)
        self.esr.apply_change(change)
        self.rcs.update_impact(diff.paths)
        artifact = Evidence(
            id=stable_id("ev", "artifact", snapshot),
            kind=EvidenceKind.TOOL_RESULT,
            purpose=Purpose.ARTIFACT,
            target="module",
            conclusion=ConclusionKind.PRESENT,
            detail="candidate patch",
            snapshot_id=snapshot,
            dependencies=(dep_file(BASE_FILE),),
            stage_id=self.rcs.stage.index,
            modules=("module",),
        )
        self.esr.register_evidence(artifact)

    def delayed_return(self) -> str:
        """A check launched before the last change returns now.

        The result is stamped with the snapshot that is current *at return*
        time; only the launch-snapshot check catches that it was computed on the
        older version.
        """

        old_version = max(0, self.reference.version - 1)
        obligation = self._obligation("targeted")
        slot = self._slot("targeted")
        spec = slot.check_spec or CheckSpec.make(SlotKind.TARGETED_CHECK, ("test_reported_defect",), {})
        evidence = Evidence(
            id=stable_id("ev", "delayed", self.rcs.stage.index, self.host.snapshot_id),
            kind=EvidenceKind.TOOL_RESULT,
            purpose=Purpose.TARGETED,
            target=obligation.target,
            conclusion=ConclusionKind.PASSED,
            detail=f"delayed return of a check launched on version {old_version}",
            check_spec=spec,
            snapshot_id=self.host.snapshot_id,
            dependencies=(dep_file(BASE_FILE),),
            stage_id=self.rcs.stage.index,
            modules=("module",),
        )
        self.esr.register_evidence(evidence)
        self.esr.check_return(evidence.id, launch_snapshot=f"version-{old_version}")
        return evidence.id

    def duplicate_return(self) -> str:
        """Resubmit the latest targeted record unchanged."""

        latest: Optional[Evidence] = None
        for evidence in self.esr.evidence.values():
            if evidence.purpose is Purpose.TARGETED:
                latest = evidence
        if latest is None:
            return ""
        self.esr.register_evidence(replace(latest))
        return latest.id

    def escalate(self) -> None:
        before = self.rcs.level
        level, reason = self.rcs.escalate(
            grounds=EscalationGrounds(reconstruct_diagnosis=True, reasons=("scenario",)), issues=()
        )
        if level is not before:
            self.rcs.start_stage(level, reason=reason or "scenario escalation")

    def handback(self) -> Tuple[bool, Tuple[str, ...]]:
        evaluation = self.rcs.handback(in_flight=())
        if evaluation.allowed:
            self.rcs.apply_handback(evaluation)
        return evaluation.allowed, evaluation.reasons

    # -- driver ------------------------------------------------------------
    def step(self, event: Event) -> ScenarioStep:
        reference = self.reference.clone()
        reference_decision = False
        if event is Event.HANDBACK:
            reference_decision = reference.handback_allowed()

        if event is Event.APPROVE:
            self.approve()
        elif event is Event.VERIFY_TARGETED:
            self.verify_targeted()
        elif event is Event.VERIFY_REGRESSION:
            self.verify_regression()
        elif event is Event.CODE_CHANGE:
            self.code_change()
        elif event is Event.DELAYED_RETURN:
            evidence_id = self.delayed_return()
            reference.observe(event, evidence_id=evidence_id)
        elif event is Event.DUPLICATE_RETURN:
            self.duplicate_return()
        elif event is Event.ESCALATE:
            self.escalate()
        else:
            reference_decision = reference.handback_allowed()

        if event is Event.HANDBACK:
            allowed, reasons = self.handback()
            if reference_decision:
                reference.apply_handback()
        else:
            allowed, reasons = False, ()
            if event not in (Event.DELAYED_RETURN, Event.HANDBACK):
                reference.observe(event)

        self.reference = reference
        return ScenarioStep(
            event=event.value,
            engine_handback=allowed,
            reference_handback=reference_decision,
            engine_valid=self.esr_valid_ids,
            reference_valid=reference.usable_ids(self.esr, self.host.snapshot_id),
            engine_level=int(self.rcs.level),
            reference_level=int(self.reference.level),
            reasons=tuple(reasons),
        )

    @property
    def esr_valid_ids(self) -> Tuple[str, ...]:
        return tuple(sorted(self.esr.valid_evidence()))


# ---------------------------------------------------------------------------
# enumeration
# ---------------------------------------------------------------------------
def run_sequence(config: ScenarioConfig, events: Sequence[Event]) -> ScenarioResult:
    world = ScenarioWorld(config)
    steps: List[ScenarioStep] = []
    for event in list(events) + [Event.HANDBACK]:
        steps.append(world.step(event))
        if event is Event.HANDBACK:
            break
    mismatches = sum(1 for step in steps if step.mismatch)
    erroneous = any(
        step.event == Event.HANDBACK.value and step.engine_handback and not step.reference_handback
        for step in steps
    )
    return ScenarioResult(
        config=config.name,
        events=tuple(e.value for e in events),
        steps=tuple(steps),
        mismatches=mismatches,
        erroneous_handback=erroneous,
    )


def enumerate_sequences(
    config: ScenarioConfig,
    *,
    max_depth: int = 4,
    stop_on_error: bool = False,
) -> Tuple[List[ScenarioResult], Optional[ScenarioResult]]:
    """Breadth-first enumeration over event sequences of increasing length."""

    results: List[ScenarioResult] = []
    for depth in range(0, max_depth + 1):
        for events in product(EVENT_ORDER, repeat=depth):
            result = run_sequence(config, events)
            results.append(result)
            if result.erroneous_handback and stop_on_error:
                return results, result
    return results, None


def _removal_configs() -> Dict[str, ScenarioConfig]:
    baseline = ScenarioConfig(name="complete")
    return {
        "no_withdrawal": ScenarioConfig(
            name="no_withdrawal",
            esr_rules=replace(baseline.esr_rules, withdraw_support_on_invalid_basis=False),
        ),
        "no_launch_check": ScenarioConfig(
            name="no_launch_check",
            esr_rules=replace(baseline.esr_rules, require_launch_snapshot_check=False),
        ),
        "duplicate_as_fresh": ScenarioConfig(
            name="duplicate_as_fresh",
            esr_rules=replace(baseline.esr_rules, duplicate_return_counts_as_fresh=True),
        ),
    }


def run_rule_removal_tests(max_depth: int = 6) -> Dict[str, object]:
    """Remove one rule at a time and report the shortest erroneous handback."""

    output: Dict[str, object] = {"max_depth": max_depth, "configs": {}}
    for name, config in _removal_configs().items():
        results, shortest = enumerate_sequences(config, max_depth=max_depth, stop_on_error=True)
        granted = [
            r
            for r in results
            if any(s.event == Event.HANDBACK.value and s.engine_handback for s in r.steps)
        ]
        output["configs"][name] = {
            "sequences": len(results),
            "handbacks_granted": len(granted),
            "mismatching_sequences": sum(1 for r in results if r.mismatches),
            "shortest_erroneous_length": len(shortest.events) + 1 if shortest else None,
            "shortest_erroneous_events": list(shortest.events) + [Event.HANDBACK.value] if shortest else None,
        }
    return output


def run_scenarios(max_depth: int = 5) -> Dict[str, object]:
    """The complete RQ2 scenario experiment."""

    baseline = ScenarioConfig(name="complete")
    results, _ = enumerate_sequences(baseline, max_depth=min(max_depth, 4), stop_on_error=False)
    handbacks = [
        r for r in results if any(s.event == Event.HANDBACK.value and s.engine_handback for s in r.steps)
    ]
    output: Dict[str, object] = {
        "max_depth": min(max_depth, 4),
        "sequences": len(results),
        "sequences_with_agreement": sum(1 for r in results if r.mismatches == 0),
        "sequences_with_handback": len(handbacks),
        "mismatches": sum(r.mismatches for r in results),
    }
    missing = ScenarioConfig(name="missing_boundary_check", complete_links=False, include_boundary_check=True)
    missing_results, _ = enumerate_sequences(missing, max_depth=min(max_depth, 3), stop_on_error=False)
    handbacks_missing = [
        True
        for r in missing_results
        for step in r.steps
        if step.event == Event.HANDBACK.value and step.engine_handback
    ]
    output["missing_item"] = {
        "sequences": len(missing_results),
        "handbacks_granted": len(handbacks_missing),
        "all_blocked": not handbacks_missing,
    }
    output["rule_removal"] = run_rule_removal_tests(max_depth=max(4, max_depth))
    return output
