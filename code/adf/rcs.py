"""RCS -- Review-Priority Control Scheduling (paper Section 3.3).

RCS receives the initial configuration and boundaries from CAR and establishes
work units and obligations.  During repair it uses the state returned by ESR to
schedule review or retesting before dispatching further work, raises human
control when review is needed, and returns control to the agent one level at a
time once issues are resolved and stage requirements are met.

Pieces implemented here:

* stage obligations derived from source requirements      (Section 3.3.1)
* control-level adjustment and handback, Equation (2)      (Section 3.3.2)
* scheduling by estimated time, Equation (3), Table 1      (Section 3.3.3)
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from .config import (
    ACTION_COSTS,
    HUMAN_CONFIRM_MIN,
    HUMAN_REVIEW_MIN,
    RcsRules,
    SchedulerKind,
    SchedulingConfig,
    TEMPLATE_RANK,
)
from .esr import EvidenceStateRepresentation
from .ledger import Ledger
from .model import (
    Action,
    ActionKind,
    Admission,
    Behavior,
    ConclusionKind,
    ControlLevel,
    EscalationGrounds,
    EvidenceKind,
    EvidenceState,
    ExecutionBundle,
    FileEdit,
    FinalCheck,
    HandbackDirection,
    HandbackEvaluation,
    Issue,
    IssueKind,
    IssueStatus,
    Obligation,
    ObligationKind,
    Purpose,
    Requirement,
    RoutingDecision,
    ScopeBaseline,
    SessionStatus,
    Slot,
    SlotKind,
    Stage,
    SupportTemplate,
    WorkUnit,
    level_label,
    stable_id,
)

__all__ = [
    "ReviewPriorityControlScheduling",
    "Goal",
    "ACTION_TEMPLATES",
    "ACTION_EXECUTOR",
]


#: The action templates Algorithm 1 expects as input.  A support-template slot
#: selects one of these sequences.
ACTION_TEMPLATES: Dict[SlotKind, Tuple[ActionKind, ...]] = {
    SlotKind.REPRODUCTION: (ActionKind.SEARCH, ActionKind.REPRODUCE),
    SlotKind.DIAGNOSIS_CONFIRMATION: (ActionKind.ASSEMBLE_REVIEW, ActionKind.HUMAN_CONFIRM),
    SlotKind.BOUNDARY_BASELINE: (ActionKind.SEARCH, ActionKind.TARGETED_CHECK),
    SlotKind.INTERPRETATION_CONFIRMATION: (ActionKind.ASSEMBLE_REVIEW, ActionKind.HUMAN_CONFIRM),
    SlotKind.SCOPE_CONFIRMATION: (ActionKind.ASSEMBLE_REVIEW, ActionKind.HUMAN_CONFIRM),
    SlotKind.APPROVAL: (ActionKind.ASSEMBLE_REVIEW, ActionKind.HUMAN_CONFIRM),
    SlotKind.ARTIFACT: (ActionKind.SEARCH, ActionKind.EDIT),
    SlotKind.TARGETED_CHECK: (ActionKind.EDIT, ActionKind.TARGETED_CHECK),
    SlotKind.REGRESSION_CHECK: (ActionKind.REGRESSION_CHECK,),
    SlotKind.ENV_CHECK: (ActionKind.SEARCH, ActionKind.REGRESSION_CHECK),
}

ACTION_EXECUTOR: Dict[ActionKind, str] = {
    ActionKind.SEARCH: "agent",
    ActionKind.REPRODUCE: "agent",
    ActionKind.EDIT: "agent",
    ActionKind.TARGETED_CHECK: "host",
    ActionKind.REGRESSION_CHECK: "host",
    ActionKind.ASSEMBLE_REVIEW: "agent",
    ActionKind.HUMAN_REVIEW: "developer",
    ActionKind.HUMAN_CONFIRM: "developer",
}


@dataclass(frozen=True)
class Goal:
    """``z_t``: the goal the scheduler works on in this round."""

    id: str
    description: str
    target: str
    purpose: Purpose
    obligation_id: str = ""
    slot_id: str = ""
    slot_kind: Optional[SlotKind] = None
    issue_id: Optional[str] = None
    priority: int = 2  # 0 = unresolved issues, 1 = handback work, 2 = repair


class ReviewPriorityControlScheduling:
    """Decide what to do next and which control level applies."""

    def __init__(
        self,
        rules: RcsRules,
        scheduling: SchedulingConfig,
        esr: EvidenceStateRepresentation,
        *,
        ledger: Optional[Ledger] = None,
    ) -> None:
        self.rules = rules
        self.scheduling = scheduling
        self.esr = esr
        self.ledger = ledger

        self.level: ControlLevel = ControlLevel.AI_LED
        self.stages: List[Stage] = []
        self.stage: Optional[Stage] = None

        self.requirements: List[Requirement] = []
        self.behaviors: List[Behavior] = []
        self.work_units: List[WorkUnit] = []
        self.obligations: Dict[str, Obligation] = {}
        self.obligation_history: Dict[str, List[int]] = {}

        self.routing: Optional[RoutingDecision] = None
        self.scope: Optional[ScopeBaseline] = None
        self.scope_revision: int = 0
        self.impact_paths: List[str] = []

        #: action-kind -> observed complete timing records (human, machine)
        self.calibration: Dict[ActionKind, List[Tuple[float, float]]] = {}
        self.handbacks: List[HandbackEvaluation] = []
        self.escalation_log: List[Dict[str, object]] = []

    # ==================================================================
    # initialization (Algorithm 1, line 1)
    # ==================================================================
    def bootstrap(
        self,
        routing: RoutingDecision,
        *,
        requirements: Sequence[Requirement] = (),
        behaviors: Sequence[Behavior] = (),
        work_units: Sequence[WorkUnit] = (),
    ) -> Stage:
        """Create the initial stage, obligations and support templates."""

        self.routing = routing
        self.scope = routing.scope_baseline
        self.scope_revision = routing.scope_baseline.revision if routing.scope_baseline else 0
        self.requirements = list(requirements)
        self.behaviors = list(behaviors)
        self.work_units = list(work_units)
        if not self.work_units:
            self.work_units = [
                WorkUnit(
                    id=stable_id("wu", b.id),
                    target=b.target,
                    expected_behavior=b.description,
                    check_entry=b.check_entry,
                    module=b.module,
                )
                for b in self.behaviors
            ]

        self.level = routing.level
        stage = self.start_stage(routing.level, reason="initialization")
        self._create_core_obligations()
        for issue in routing.issues:
            self.esr.register_issue(issue)
        return stage

    def start_stage(self, level: ControlLevel, reason: str = "") -> Stage:
        """Initialization and every control-level change start a new stage."""

        index = len(self.stages)
        stage = Stage(
            index=index,
            entry_level=level,
            reason=reason,
            started_at=self.ledger.clock.clock if self.ledger else 0.0,
            started_seq=len(self.ledger) + 1 if self.ledger else 0,
        )
        if self.stage is not None:
            self.stage.ended_at = self.ledger.clock.clock if self.ledger else 0.0
            self.stage.exit_level = level
        self.stages.append(stage)
        self.stage = stage
        self.level = level
        self.esr.set_stage(index)
        if self.ledger is not None:
            self.ledger.set_control(stage.index, int(level))
            self.ledger.record(
                "rcs.stage_started",
                actor="RCS",
                stage=stage.to_dict(),
                reason=reason,
            )
        return stage

    def _create_core_obligations(self) -> None:
        """Decompose visible requirements into atomic obligations (Sec. 3.3.1)."""

        # one obligation per behavior that must be checked
        for behavior in self.behaviors:
            kind = ObligationKind.REGRESSION if behavior.id.startswith("reg-") else ObligationKind.TARGETED
            obligation = Obligation(
                id=stable_id("obl", kind.value, behavior.id),
                kind=kind,
                target=behavior.target,
                purpose=Purpose.REGRESSION if kind is ObligationKind.REGRESSION else Purpose.TARGETED,
                description=behavior.description,
                work_unit_id=stable_id("wu", behavior.id),
                template_ids=(),
                stage_id=self.stage.index if self.stage else 0,
                required_for_final=True,
                source_ids=behavior.source_ids,
                affected_paths=(behavior.module,),
            )
            slot_kind = SlotKind.REGRESSION_CHECK if kind is ObligationKind.REGRESSION else SlotKind.TARGETED_CHECK
            from .model import CheckSpec

            spec = CheckSpec.make(
                slot_kind,
                behavior.check_entry.split(";") if behavior.check_entry else (),
                {"behavior": behavior.description},
                definition=behavior.expected,
            )
            template = self._template_with_single_slot(
                obligation,
                slot_kind,
                description=behavior.description,
                check_spec=spec,
            )
            self._register(obligation, template)

        # artifact: the agreed deliverable of a stage (Section 3.3.2)
        artifact = Obligation(
            id=stable_id("obl", "artifact"),
            kind=ObligationKind.ARTIFACT,
            target=self._primary_target(),
            purpose=Purpose.ARTIFACT,
            description="the planned artifact of the current stage",
            template_ids=(),
            stage_id=self.stage.index if self.stage else 0,
            required_for_final=True,
        )
        artifact_slot = Slot(
            id=stable_id("slot", artifact.id, "artifact"),
            obligation_id=artifact.id,
            kind=SlotKind.ARTIFACT,
            purpose=Purpose.ARTIFACT,
            target=artifact.target,
            required_conclusion=ConclusionKind.PRESENT,
            description="a candidate patch exists inside the approved scope",
        )
        self._register(artifact, SupportTemplate(
            id=stable_id("tpl", artifact.id, "present"),
            obligation_id=artifact.id,
            name="artifact present",
            slots=(artifact_slot,),
        ))

        # diagnosis: confirmed by the developer or supported by a reproduction
        diagnosis = Obligation(
            id=stable_id("obl", "diagnosis"),
            kind=ObligationKind.DIAGNOSIS,
            target=self._primary_target(),
            purpose=Purpose.DIAGNOSIS,
            description="root cause of the reported defect",
            template_ids=(),
            stage_id=self.stage.index if self.stage else 0,
        )
        diag_human = Slot(
            id=stable_id("slot", diagnosis.id, "human"),
            obligation_id=diagnosis.id,
            kind=SlotKind.DIAGNOSIS_CONFIRMATION,
            purpose=Purpose.DIAGNOSIS,
            target=diagnosis.target,
            required_conclusion=ConclusionKind.CONFIRMED,
            description="developer confirms the cause",
        )
        diag_repro = Slot(
            id=stable_id("slot", diagnosis.id, "repro"),
            obligation_id=diagnosis.id,
            kind=SlotKind.REPRODUCTION,
            purpose=Purpose.REPRODUCTION,
            target=diagnosis.target,
            required_conclusion=ConclusionKind.REPRODUCED,
            description="the defect is reproduced on the base revision",
        )
        self.esr.register_template(SupportTemplate(
            id=stable_id("tpl", diagnosis.id, "human"),
            obligation_id=diagnosis.id,
            name="developer confirms the diagnosis",
            slots=(diag_human,),
        ))
        self.esr.register_template(SupportTemplate(
            id=stable_id("tpl", diagnosis.id, "repro"),
            obligation_id=diagnosis.id,
            name="reproduction supports the diagnosis",
            slots=(diag_repro,),
        ))
        self.esr.register_obligation(diagnosis)
        self.obligations[diagnosis.id] = replace(diagnosis, template_ids=(
            stable_id("tpl", diagnosis.id, "human"),
            stable_id("tpl", diagnosis.id, "repro"),
        ))

        # intended behavior
        interpretation = Obligation(
            id=stable_id("obl", "interpretation"),
            kind=ObligationKind.INTERPRETATION,
            target=self._primary_target(),
            purpose=Purpose.INTERPRETATION,
            description="intended behavior under the reported conditions",
            template_ids=(),
            stage_id=self.stage.index if self.stage else 0,
        )
        interp_slot = Slot(
            id=stable_id("slot", interpretation.id, "human"),
            obligation_id=interpretation.id,
            kind=SlotKind.INTERPRETATION_CONFIRMATION,
            purpose=Purpose.INTERPRETATION,
            target=interpretation.target,
            required_conclusion=ConclusionKind.CONFIRMED,
            description="developer states which behavior may change and which must be preserved",
        )
        self._register(interpretation, SupportTemplate(
            id=stable_id("tpl", interpretation.id, "human"),
            obligation_id=interpretation.id,
            name="developer confirms intended behavior",
            slots=(interp_slot,),
        ))

        # approved scope
        scope = Obligation(
            id=stable_id("obl", "scope"),
            kind=ObligationKind.SCOPE,
            target=self._primary_target(),
            purpose=Purpose.SCOPE,
            description="the scope of changes the developer authorized",
            template_ids=(),
            stage_id=self.stage.index if self.stage else 0,
        )
        scope_slot = Slot(
            id=stable_id("slot", scope.id, "approval"),
            obligation_id=scope.id,
            kind=SlotKind.APPROVAL,
            purpose=Purpose.SCOPE,
            target=scope.target,
            required_conclusion=ConclusionKind.AFFIRMED,
            description="developer approved the plan or scope",
        )
        self._register(scope, SupportTemplate(
            id=stable_id("tpl", scope.id, "approval"),
            obligation_id=scope.id,
            name="developer approves the plan",
            slots=(scope_slot,),
        ))

    def _template_with_single_slot(
        self,
        obligation: Obligation,
        slot_kind: SlotKind,
        *,
        description: str = "",
        check_spec=None,
    ) -> SupportTemplate:
        from .model import CheckSpec  # local import to avoid a cycle at module load

        slot = Slot(
            id=stable_id("slot", obligation.id, slot_kind.value),
            obligation_id=obligation.id,
            kind=slot_kind,
            purpose=obligation.purpose,
            target=obligation.target,
            required_conclusion=ConclusionKind.PASSED,
            description=description,
            check_spec=check_spec,
        )
        return SupportTemplate(
            id=stable_id("tpl", obligation.id, slot_kind.value),
            obligation_id=obligation.id,
            name=f"passing {slot_kind.value} for {obligation.target}",
            slots=(slot,),
        )

    def _register(self, obligation: Obligation, template: SupportTemplate) -> None:
        self.esr.register_template(template)
        stored = replace(obligation, template_ids=(template.id,))
        self.esr.register_obligation(stored)
        self.obligations[stored.id] = stored
        self.obligation_history.setdefault(stored.id, [stored.revision])

    def _primary_target(self) -> str:
        if self.behaviors:
            return self.behaviors[0].target
        if self.work_units:
            return self.work_units[0].target
        if self.requirements:
            return self.requirements[0].id
        return "task"

    # ==================================================================
    # obligations for a stage and for handback (Section 3.3.1/3.3.2)
    # ==================================================================
    def final_obligations(self) -> List[Obligation]:
        """Obligations checked for final verification.

        "Final verification requires evidence that the current targeted checks
        and the prescribed regression checks within the actual impact scope
        have passed." -- Section 3.3.1
        """

        out: List[Obligation] = []
        for obligation in self.obligations.values():
            if obligation.kind is ObligationKind.ARTIFACT:
                out.append(obligation)
            elif obligation.kind is ObligationKind.TARGETED:
                out.append(obligation)
            elif obligation.kind is ObligationKind.REGRESSION and self.rules.final_requires_regression:
                if self._in_impact_scope(obligation):
                    out.append(obligation)
        return out

    def handback_obligations(self, direction: HandbackDirection) -> List[Obligation]:
        """``R_t^d``: what must hold before control returns to the agent."""

        if direction is HandbackDirection.TO_SHARED:
            # explain the diagnosis and expected behavior, and specify the
            # scope of the next executable step
            wanted = (ObligationKind.DIAGNOSIS, ObligationKind.INTERPRETATION, ObligationKind.SCOPE)
        else:
            # the agreed artifact plus current targeted and regression checks
            wanted = (ObligationKind.ARTIFACT, ObligationKind.TARGETED, ObligationKind.REGRESSION)
        result = []
        for obligation in self.obligations.values():
            if obligation.kind not in wanted:
                continue
            if obligation.kind is ObligationKind.REGRESSION and not self.rules.final_requires_regression:
                continue
            result.append(obligation)
        return result

    def stage_requirements(self, level: Optional[ControlLevel] = None) -> List[Obligation]:
        """The duties the current stage assigns before edits may proceed.

        "Under shared control, the developer confirms the direction before the
        first edit and whenever the scope changes. Under human-led control, the
        developer determines the diagnosis and boundaries." -- Section 3.1
        """

        level = self.level if level is None else level
        if level is ControlLevel.HUMAN_LED:
            wanted = (ObligationKind.DIAGNOSIS, ObligationKind.INTERPRETATION, ObligationKind.SCOPE)
        elif level is ControlLevel.SHARED:
            wanted = (ObligationKind.INTERPRETATION, ObligationKind.SCOPE)
        else:
            return []
        return [o for o in self.obligations.values() if o.kind in wanted]

    def rebuild_obligations(self, reason: str, *, scope_revision: Optional[int] = None) -> List[Obligation]:
        """Rebuild affected obligations when the plan/scope/interpretation changes.

        "RCS rebuilds affected obligations, retains old revisions, and submits
        the new obligations to ESR for matching." -- Section 3.3.1
        """

        if scope_revision is not None:
            self.scope_revision = scope_revision
        rebuilt: List[Obligation] = []
        for obligation_id, obligation in list(self.obligations.items()):
            if obligation.kind in (
                ObligationKind.SCOPE,
                ObligationKind.INTERPRETATION,
                ObligationKind.TARGETED,
                ObligationKind.REGRESSION,
                ObligationKind.ARTIFACT,
            ):
                updated = replace(obligation, revision=obligation.revision + 1, stage_id=self.stage.index if self.stage else 0)
                self.obligations[obligation_id] = updated
                self.esr.register_obligation(updated)
                self.obligation_history.setdefault(obligation_id, []).append(updated.revision)
                rebuilt.append(updated)
        if self.ledger is not None:
            self.ledger.record(
                "rcs.obligations_rebuilt",
                actor="RCS",
                reason=reason,
                obligations=[o.id for o in rebuilt],
                scope_revision=self.scope_revision,
            )
        return rebuilt

    def update_impact(self, paths: Sequence[str]) -> None:
        for path in paths:
            if path not in self.impact_paths:
                self.impact_paths.append(path)
        # regression obligations are prescribed for the actual impact scope
        modules = {_module(path) for path in self.impact_paths}
        covered = {
            o.target
            for o in self.obligations.values()
            if o.kind is ObligationKind.REGRESSION
        }
        for module in sorted(modules):
            if module in covered:
                continue
            obligation_id = stable_id("obl", "regression", module)
            if obligation_id in self.obligations:
                continue
            self._ensure_regression_obligation(module)

    def _ensure_regression_obligation(self, module: str) -> Obligation:
        from .model import CheckSpec

        obligation = Obligation(
            id=stable_id("obl", "regression", module),
            kind=ObligationKind.REGRESSION,
            target=module,
            purpose=Purpose.REGRESSION,
            description=f"behavior in module {module!r} that must not be broken",
            template_ids=(),
            stage_id=self.stage.index if self.stage else 0,
            required_for_final=True,
            affected_paths=(module,),
        )
        spec = CheckSpec.make(SlotKind.REGRESSION_CHECK, (f"{module}:regression",), {"module": module})
        template = self._template_with_single_slot(
            obligation,
            SlotKind.REGRESSION_CHECK,
            description=f"prescribed regression checks for {module}",
            check_spec=spec,
        )
        self._register(obligation, template)
        return self.obligations[obligation.id]

    def _in_impact_scope(self, obligation: Obligation) -> bool:
        if not self.impact_paths:
            return True
        modules = {_module(p) for p in self.impact_paths}
        return any(m in modules or any(m.startswith(other) for other in obligation.affected_paths) for m in modules) or not obligation.affected_paths

    # ==================================================================
    # control level (Section 3.3.2)
    # ==================================================================
    def escalate(
        self,
        *,
        grounds: Optional[EscalationGrounds] = None,
        signals: Sequence[str] = (),
        issues: Sequence[str] = (),
    ) -> Tuple[ControlLevel, str]:
        """Raise human control when review is needed.

        An unresolved review issue under AI-led control raises the level from
        0 to shared control (1).  Shared control escalates to human-led control
        (2) only if the developer confirms that the diagnosis must be
        reconstructed or the executable scope redefined.
        """

        grounds = grounds or EscalationGrounds()
        before = self.level

        if not self.rules.allow_level_changes:
            if self.ledger is not None:
                self.ledger.record(
                    "rcs.escalation_blocked",
                    actor="RCS",
                    level=int(before),
                    reason="control level is fixed for this method",
                    issues=list(issues),
                    signals=list(signals),
                )
            return before, "fixed_level"

        if not self.rules.allow_increased_human_duties:
            # RQ3 control: developers handle review issues within their current
            # role; the system does not assign further duties to them.
            if self.ledger is not None:
                self.ledger.record(
                    "rcs.escalation_blocked",
                    actor="RCS",
                    level=int(before),
                    reason="no increase in human responsibilities",
                    issues=list(issues),
                    signals=list(signals),
                )
            return before, "no_increase_in_human_duties"

        if self.level is ControlLevel.AI_LED and (issues or signals) and self.rules.escalate_on_unresolved_issue:
            self.level = ControlLevel.SHARED
        elif (
            self.level is ControlLevel.SHARED
            and grounds.sufficient()
        ):
            self.level = ControlLevel.HUMAN_LED

        reason = ""
        if self.level is not before:
            reason = "review_required" if self.level is ControlLevel.SHARED else "diagnosis_or_scope_must_be_reconstructed"
            self.escalation_log.append(
                {
                    "from": int(before),
                    "to": int(self.level),
                    "grounds": grounds.reasons,
                    "signals": tuple(signals),
                    "issues": tuple(issues),
                }
            )
            if self.ledger is not None:
                self.ledger.record(
                    "rcs.level_raised",
                    actor="RCS",
                    level_from=int(before),
                    level_to=int(self.level),
                    reason=reason,
                    grounds=grounds.reasons,
                    signals=list(signals),
                    issues=list(issues),
                )
        return self.level, reason

    def handback(self, *, in_flight: Sequence[str] = ()) -> HandbackEvaluation:
        """Apply Equation (2) for the current level's handback direction."""

        level_before = self.level
        if level_before is ControlLevel.AI_LED:
            return HandbackEvaluation(
                direction=HandbackDirection.TO_AI_LED,
                allowed=False,
                level_before=level_before,
                level_after=level_before,
                reasons=("AI-led control has no lower level to return to",),
            )

        direction = (
            HandbackDirection.TO_SHARED
            if level_before is ControlLevel.HUMAN_LED
            else HandbackDirection.TO_AI_LED
        )
        obligations = self.handback_obligations(direction)
        unresolved = self.esr.unresolved_issues()
        unmet = [o for o in obligations if not self.esr.supports(o).met]
        fresh, witness_ids = self._fresh_witness(direction)
        in_flight_ids = tuple(sorted(in_flight))

        reasons: List[str] = []
        if unresolved:
            reasons.append(f"{len(unresolved)} unresolved issue(s)")
        if unmet:
            reasons.append(f"{len(unmet)} unmet handback obligation(s)")
        if not fresh and self.rules.require_stage_witness:
            reasons.append("no fresh stage witness of completed stage work")
        if in_flight_ids:
            reasons.append(f"{len(in_flight_ids)} relevant action(s) in flight")
        if self.rules.one_way_control:
            reasons.append("one-way control: no further work may return to the agent")
        if not self.rules.allow_level_changes:
            reasons.append("control level is fixed for this method")

        allowed = (
            not unresolved
            and not unmet
            and (fresh or not self.rules.require_stage_witness)
            and not in_flight_ids
            and not self.rules.one_way_control
            and self.rules.allow_level_changes
        )
        step = max(1, int(self.rules.max_level_step_per_round))
        level_after = level_before.stepped(-step) if allowed else level_before
        evaluation = HandbackEvaluation(
            direction=direction,
            allowed=allowed,
            level_before=level_before,
            level_after=level_after,
            obligation_ids=tuple(o.id for o in obligations),
            unmet_obligation_ids=tuple(o.id for o in unmet),
            unresolved_issue_ids=tuple(unresolved),
            in_flight_action_ids=in_flight_ids,
            fresh_witness=fresh,
            witness_ids=tuple(witness_ids),
            reasons=tuple(reasons),
        )
        if self.ledger is not None:
            self.ledger.record("rcs.handback_checked", actor="RCS", evaluation=evaluation.to_dict())
        if allowed:
            self.handbacks.append(evaluation)
        return evaluation

    def apply_handback(self, evaluation: HandbackEvaluation) -> Stage:
        """Start a new stage after a successful handback."""

        if not evaluation.allowed:
            raise ValueError("cannot apply a handback that Equation (2) rejected")
        stage = self.start_stage(
            evaluation.level_after,
            reason=f"handback {evaluation.direction.value}",
        )
        if self.ledger is not None:
            self.ledger.record(
                "rcs.handback_applied",
                actor="RCS",
                direction=evaluation.direction.value,
                level_from=int(evaluation.level_before),
                level_to=int(evaluation.level_after),
                witness_ids=list(evaluation.witness_ids),
                obligation_ids=list(evaluation.obligation_ids),
            )
        return stage

    def _fresh_witness(self, direction: HandbackDirection) -> Tuple[bool, List[str]]:
        """``N_t^d``: work actually completed after entering the current stage.

        * human-led -> shared: a human diagnosis or scope confirmation from the
          current stage, with supporting evidence;
        * shared -> AI-led: the planned artifact of the stage plus targeted and
          regression checks that depend on it.
        """

        if self.stage is None:
            return False, []
        stage_index = self.stage.index
        witness: List[str] = []
        if direction is HandbackDirection.TO_SHARED:
            for eid, evidence in self.esr.evidence.items():
                if evidence.stage_id != stage_index:
                    continue
                if evidence.state is not EvidenceState.CURRENT:
                    continue
                if not evidence.human:
                    continue
                if evidence.purpose in (Purpose.DIAGNOSIS, Purpose.INTERPRETATION, Purpose.SCOPE):
                    if evidence.conclusion in (ConclusionKind.CONFIRMED, ConclusionKind.AFFIRMED):
                        witness.append(eid)
            return bool(witness), witness

        artifact = [
            eid
            for eid, evidence in self.esr.evidence.items()
            if evidence.stage_id == stage_index
            and evidence.purpose is Purpose.ARTIFACT
            and evidence.conclusion is ConclusionKind.PRESENT
            and evidence.state is EvidenceState.CURRENT
        ]
        targeted = [
            eid
            for eid, evidence in self.esr.evidence.items()
            if evidence.stage_id == stage_index
            and evidence.purpose in (Purpose.TARGETED, Purpose.REGRESSION)
            and evidence.conclusion is ConclusionKind.PASSED
            and evidence.state is EvidenceState.CURRENT
            and evidence.snapshot_id == self.esr.current_snapshot
        ]
        has_regression = any(
            self.esr.evidence[eid].purpose is Purpose.REGRESSION for eid in targeted
        )
        ok = bool(artifact) and bool(targeted) and (has_regression or not self.rules.final_requires_regression)
        return ok, artifact + targeted

    # ==================================================================
    # final verification (Algorithm 1, line 7)
    # ==================================================================
    def final_check(self, *, in_flight: Sequence[str] = ()) -> FinalCheck:
        obligations = self.final_obligations()
        statuses = [self.esr.supports(o) for o in obligations]
        unmet = [s.obligation_id for s in statuses if not s.met]
        unresolved = list(self.esr.unresolved_issues())
        blocking_gaps = list(self.esr.blocking_gaps())
        in_flight_ids = tuple(sorted(in_flight))
        reasons: List[str] = []
        if unmet:
            reasons.append(f"{len(unmet)} unmet final obligation(s)")
        if unresolved:
            reasons.append(f"{len(unresolved)} unresolved issue(s)")
        if in_flight_ids:
            reasons.append(f"{len(in_flight_ids)} action(s) in flight")
        if blocking_gaps:
            reasons.append(f"{len(blocking_gaps)} blocking support gap(s)")
        ready = not unmet and not unresolved and not in_flight_ids and not blocking_gaps
        check = FinalCheck(
            ready=ready,
            obligation_ids=tuple(o.id for o in obligations),
            unmet_obligation_ids=tuple(unmet),
            unresolved_issue_ids=tuple(unresolved),
            in_flight_action_ids=in_flight_ids,
            impact_scope=tuple(self.impact_paths),
            reasons=tuple(reasons),
        )
        if self.ledger is not None:
            self.ledger.record("rcs.final_check", actor="RCS", result=check.to_dict())
        return check

    # ==================================================================
    # goals and scheduling (Section 3.3.3)
    # ==================================================================
    def review_priority_goals(self, *, in_flight: Sequence[str] = ()) -> List[Goal]:
        """Order of work: disputes first, handback work next, repair last."""

        goals: List[Goal] = []
        for issue in self.esr.unresolved_issues_detail():
            goals.append(
                Goal(
                    id=stable_id("goal", "issue", issue.id, issue.revision),
                    description=f"resolve review issue: {issue.summary}",
                    target=issue.target,
                    purpose=Purpose.DIAGNOSIS,
                    issue_id=issue.id,
                    priority=0,
                )
            )
        # stage duties come before any repair work: a shared or human-led stage
        # requires the developer's confirmation before the first edit
        for obligation in self.stage_requirements():
            status = self.esr.supports(obligation)
            if status.met:
                continue
            for slot in status.missing_slots:
                goals.append(
                    Goal(
                        id=stable_id("goal", "stage", obligation.id, slot.id),
                        description=f"stage duty: {slot.description or slot.kind.value}",
                        target=slot.target,
                        purpose=slot.purpose,
                        obligation_id=obligation.id,
                        slot_id=slot.id,
                        slot_kind=slot.kind,
                        priority=1,
                    )
                )
        if self.level is not ControlLevel.AI_LED:
            direction = (
                HandbackDirection.TO_SHARED
                if self.level is ControlLevel.HUMAN_LED
                else HandbackDirection.TO_AI_LED
            )
            for obligation in self.handback_obligations(direction):
                status = self.esr.supports(obligation)
                if status.met:
                    continue
                for slot in status.missing_slots:
                    goals.append(
                        Goal(
                            id=stable_id("goal", "handback", obligation.id, slot.id),
                            description=f"handback work: {slot.description or slot.kind.value}",
                            target=slot.target,
                            purpose=slot.purpose,
                            obligation_id=obligation.id,
                            slot_id=slot.id,
                            slot_kind=slot.kind,
                            priority=1,
                        )
                    )
        for obligation in self.final_obligations():
            status = self.esr.supports(obligation)
            if status.met:
                continue
            for slot in status.missing_slots:
                goals.append(
                    Goal(
                        id=stable_id("goal", "repair", obligation.id, slot.id),
                        description=f"repair requirement: {slot.description or slot.kind.value}",
                        target=slot.target,
                        purpose=slot.purpose,
                        obligation_id=obligation.id,
                        slot_id=slot.id,
                        slot_kind=slot.kind,
                        priority=2,
                    )
                )
        goals.sort(key=lambda g: (g.priority, g.id))
        return goals

    def bundle_for(
        self,
        goal: Goal,
        *,
        snapshot: str,
        stage_id: int,
        artifact_present: bool = False,
        search_done: bool = False,
        targeted_done: bool = False,
        approved_scope: bool = True,
    ) -> ExecutionBundle:
        """Build the execution bundle for one goal and estimate its cost."""

        slot_kind = goal.slot_kind
        actions: List[Action] = []
        if slot_kind is None:
            sequence: Tuple[ActionKind, ...] = (ActionKind.HUMAN_REVIEW,)
        else:
            sequence = ACTION_TEMPLATES.get(slot_kind, (ActionKind.SEARCH, ActionKind.EDIT))

        for kind in sequence:
            if kind is ActionKind.SEARCH and search_done:
                continue
            if kind is ActionKind.EDIT and artifact_present:
                if slot_kind is SlotKind.TARGETED_CHECK:
                    continue  # the check can run on the existing artifact
            if kind is ActionKind.TARGETED_CHECK and targeted_done:
                continue
            executor = self._executor_for(kind, goal)
            human_min, machine_min, estimated = self.estimate(kind, executor)
            action = Action(
                id=stable_id("act", goal.id, kind.value, snapshot),
                kind=kind,
                target=goal.target,
                purpose=goal.purpose,
                obligation_id=goal.obligation_id,
                slot_id=goal.slot_id,
                executor=executor,
                params={
                    "issue_id": goal.issue_id,
                    "slot_kind": slot_kind.value if slot_kind else "",
                    "approved_scope": approved_scope,
                },
                prerequisites=self._prerequisites(
                    kind,
                    approved_scope=approved_scope,
                    artifact_present=artifact_present,
                    search_done=search_done,
                ),
                launch_snapshot=snapshot,
                stage_id=stage_id,
                human_min=human_min,
                machine_min=machine_min,
            )
            actions.append(action)

        bundle = ExecutionBundle(
            id=stable_id("bundle", goal.id, tuple(a.kind.value for a in actions), snapshot),
            goal=goal.description,
            target=goal.target,
            purpose=goal.purpose,
            actions=tuple(actions),
            input_assertions=tuple(sorted({("scope_revision", str(self.scope_revision))})),
            conditions=frozenset({slot_kind.value if slot_kind else "review"}),
            acceptance=f"obligation {goal.obligation_id} gains a matching {slot_kind.value if slot_kind else 'decision'}",
            estimated=all(a.executor == "developer" or self._has_estimate(a.kind) for a in actions),
        )
        if self.ledger is not None:
            self.ledger.record(
                "rcs.bundle_built",
                actor="RCS",
                goal=goal.description,
                bundle=bundle.to_dict(),
            )
        return bundle

    def select_bundle(self, bundles: Sequence[ExecutionBundle]) -> Optional[ExecutionBundle]:
        """Equation (3): lowest total estimated human + weighted machine time."""

        if not bundles:
            return None
        if self.rules.scheduler is SchedulerKind.FIXED_ORDER:
            chosen = min(bundles, key=self._template_key)
            if self.ledger is not None:
                self.ledger.record("rcs.bundle_selected", actor="RCS", rule="fixed_order", bundle_id=chosen.id)
            return chosen

        lam = self.scheduling.lambda_machine
        if self.scheduling.fallback_to_template_order and any(not b.estimated for b in bundles):
            chosen = min(bundles, key=self._template_key)
            if self.ledger is not None:
                self.ledger.record(
                    "rcs.bundle_selected",
                    actor="RCS",
                    rule="template_order_fallback",
                    bundle_id=chosen.id,
                    reason="a candidate lacks a cost estimate or has fewer than "
                    f"{self.scheduling.min_calibration_records} calibration records",
                )
            return chosen
        chosen = min(bundles, key=lambda b: (round(b.cost(lam), 6), self._template_key(b), b.id))
        if self.ledger is not None:
            self.ledger.record(
                "rcs.bundle_selected",
                actor="RCS",
                rule="estimated_cost",
                bundle_id=chosen.id,
                cost=round(chosen.cost(lam), 3),
                lambda_machine=lam,
            )
        return chosen

    def _template_key(self, bundle: ExecutionBundle) -> Tuple[int, ...]:
        return tuple(TEMPLATE_RANK.get(a.kind, 99) for a in bundle.actions) + (0,)

    def _executor_for(self, kind: ActionKind, goal: Goal) -> str:
        if kind is ActionKind.HUMAN_REVIEW:
            return "developer"
        if kind is ActionKind.HUMAN_CONFIRM:
            return "developer"
        return ACTION_EXECUTOR.get(kind, "agent")

    def _prerequisites(
        self,
        kind: ActionKind,
        *,
        approved_scope: bool,
        artifact_present: bool,
        search_done: bool,
    ) -> Tuple[str, ...]:
        if kind is ActionKind.EDIT:
            return ("approved_scope",) if not approved_scope else ()
        if kind in (ActionKind.TARGETED_CHECK, ActionKind.REGRESSION_CHECK):
            return ("artifact",) if not artifact_present else ()
        if kind is ActionKind.REPRODUCE:
            return ("target_located",) if not search_done else ()
        if kind is ActionKind.HUMAN_CONFIRM:
            return ("review_materials",)
        return ()

    # -- cost model --------------------------------------------------------
    def estimate(self, kind: ActionKind, executor: str = "agent") -> Tuple[float, float, bool]:
        """Estimated human and machine minutes for one action.

        Estimates are the mean of complete timing records; with fewer than
        ``min_calibration_records`` records the group falls back to Table 1.
        """

        if executor == "developer" and kind not in ACTION_COSTS:
            human = HUMAN_CONFIRM_MIN if kind is ActionKind.HUMAN_CONFIRM else HUMAN_REVIEW_MIN
            return human, 0.0, True
        records = self.calibration.get(kind, [])
        if len(records) >= self.scheduling.min_calibration_records:
            human = sum(r[0] for r in records) / len(records)
            machine = sum(r[1] for r in records) / len(records)
            return human, machine, True
        human, machine = ACTION_COSTS.get(kind, (0.5, 0.5))
        return human, machine, False

    def _has_estimate(self, kind: ActionKind) -> bool:
        return len(self.calibration.get(kind, [])) >= self.scheduling.min_calibration_records

    def record_timing(self, kind: ActionKind, human_min: float, machine_min: float) -> None:
        """Keep the complete timing records used for the cost estimates."""

        self.calibration.setdefault(kind, []).append((max(0.0, human_min), max(0.0, machine_min)))

    # ==================================================================
    # admission helpers (Algorithm 1, line 5)
    # ==================================================================
    def edit_admission_args(self) -> Dict[str, object]:
        """Context the host needs to admit an edit (scope, revision, approvals)."""

        approvals = [
            evidence
            for evidence in self.esr.evidence.values()
            if evidence.purpose is Purpose.SCOPE
            and evidence.conclusion is ConclusionKind.AFFIRMED
            and evidence.state is EvidenceState.CURRENT
        ]
        return {
            "scope": self.scope,
            "scope_revision": self.scope_revision,
            "approval_ids": tuple(e.id for e in approvals),
            "unresolved_issues": self.esr.unresolved_issues(),
        }

    def disputed_targets(self) -> Tuple[str, ...]:
        """Targets whose edits rely on a disputed judgment and must pause."""

        if not self.rules.suspend_disputed_edits:
            return ()
        return tuple(sorted({issue.target for issue in self.esr.unresolved_issues_detail()}))

    # ==================================================================
    # misc
    # ==================================================================
    def obligations_snapshot(self) -> Dict[str, object]:
        statuses = {o.id: self.esr.supports(o).to_dict() for o in self.obligations.values()}
        return {
            "level": int(self.level),
            "stage": self.stage.to_dict() if self.stage else None,
            "obligations": {oid: o.to_dict() for oid, o in self.obligations.items()},
            "statuses": statuses,
            "unresolved_issues": list(self.esr.unresolved_issues()),
            "impact_paths": list(self.impact_paths),
        }


def _module(path: str) -> str:
    from .model import module_of

    return module_of(path)
