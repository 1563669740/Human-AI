"""The framework session: Algorithm 1 of the paper.

One :class:`AdaptiveDelegationSession` repairs one task.  It wires CAR, ESR,
RCS and the host together and runs the control decision protocol:

1. RCS initialises the level, stage, work units, obligations and queue; ESR
   registers checked templates and links.
2. While the task is unfinished and budget remains:
   3. ESR deduplicates returns, propagates known changes before checking new
      evidence, and retains launch snapshots and stages; the host retains
      isolated diffs.
   4. RCS escalates for review when necessary and suspends disputed edits; a
      level change starts a new stage.
   5. RCS recomputes obligations; the host checks permissions, scope, revision
      and required approvals and writes admitted diffs.
   6. The host updates the post-write snapshot; ESR propagates invalidation and
      updates issues; RCS revises affected obligations and in-flight sets.
   7. RCS checks final verification first; otherwise applies Equation (2),
      lowering the level by at most one.
   8. After a handback RCS starts a new stage and recomputes obligations.
   9. RCS forms a goal and selects an admissible bundle with Equation (3).
   10. Reviews and admissible actions are dispatched as resources allow.
   11. If nothing was dispatched: wait, or record the blockage and end.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from .car import ContextAwareRouting
from .config import FrameworkConfig, ACTION_COSTS
from .esr import (
    EvidenceStateRepresentation,
    dep_file,
    dep_test,
)
from .host import Host
from .ledger import Ledger, TimeAccount
from .model import (
    Action,
    ActionKind,
    Admission,
    Behavior,
    ChangeEvent,
    CheckSpec,
    ConclusionKind,
    ControlLevel,
    Diff,
    EscalationGrounds,
    Evidence,
    EvidenceKind,
    EvidenceState,
    FileEdit,
    HandbackDirection,
    HostBoundaries,
    Issue,
    IssueKind,
    IssueStatus,
    MaterialSet,
    Obligation,
    ObligationKind,
    Purpose,
    Requirement,
    RoutingDecision,
    ScopeBaseline,
    SessionResult,
    SessionStatus,
    Slot,
    SlotKind,
    WorkUnit,
    level_label,
    module_of,
    stable_id,
)
from .policies import (
    AgentPolicy,
    DeveloperPolicy,
    EditProposal,
    HumanDecision,
    PlanProposal,
    RequirementSpec,
    ReviewMaterials,
    SearchOutcome,
    ReproduceOutcome,
    SessionContext,
    TaskSpec,
)
from .rcs import Goal, ReviewPriorityControlScheduling
from .signals import ActionRecord, Observation, ReviewSignalDetector, SignalInput

__all__ = ["AdaptiveDelegationSession", "Outcome"]


@dataclass
class Outcome:
    """What an action produced; applied on the next round (line 3/10)."""

    action_id: str
    evidence: List[Evidence] = field(default_factory=list)
    change: Optional[ChangeEvent] = None
    denial: Optional[Admission] = None
    issue_id: Optional[str] = None
    issue_decision: Optional[str] = None
    dismiss_issue: bool = False
    observations: List[Observation] = field(default_factory=list)
    action_records: List[ActionRecord] = field(default_factory=list)
    notes: str = ""
    human_min: float = 0.0
    machine_min: float = 0.0
    tokens: int = 0
    cost_usd: float = 0.0


class AdaptiveDelegationSession:
    """Run Algorithm 1 for one task."""

    def __init__(
        self,
        task: TaskSpec,
        materials: MaterialSet,
        *,
        config: Optional[FrameworkConfig] = None,
        host: Optional[Host] = None,
        agent: Optional[AgentPolicy] = None,
        developer: Optional[DeveloperPolicy] = None,
        boundaries: Optional[HostBoundaries] = None,
        session_id: str = "",
        initial_level: Optional[ControlLevel] = None,
    ) -> None:
        self.task = task
        self.materials = materials
        self.config = config or FrameworkConfig()
        self.agent = agent
        self.developer = developer
        self.initial_level = initial_level
        self.session_id = session_id or stable_id("sess", task.task_id, self.config.esr.mode.value)

        self.clock = TimeAccount()
        self.ledger = Ledger(self.session_id, self.clock)
        self.car = ContextAwareRouting(self.config.car, self.ledger)
        self.esr = EvidenceStateRepresentation(self.config.esr, self.ledger)
        self.host = host
        self.rcs = ReviewPriorityControlScheduling(
            self.config.rcs,
            self.config.scheduling,
            self.esr,
            ledger=self.ledger,
        )
        self.signals = ReviewSignalDetector(self.config.signals, self.ledger)

        self.routing: Optional[RoutingDecision] = None
        self.plan: Optional[PlanProposal] = None
        self.artifact: Optional[Diff] = None
        self.scope: Optional[ScopeBaseline] = None

        self.in_flight: Dict[str, Action] = {}
        self.queue: List[Action] = []
        self._returns: Dict[str, Outcome] = {}
        self._pending_write: Optional[Tuple[Action, Diff, EditProposal]] = None
        self._search_cache: Dict[str, SearchOutcome] = {}
        self._review_materials: Dict[str, ReviewMaterials] = {}
        self._action_records: List[ActionRecord] = []
        self._observations: List[Observation] = []
        self._denials: List[str] = []
        self._rejections = 0
        self._issued_issues: set[str] = set()
        self._escalation_grounds = EscalationGrounds()
        self._status = SessionStatus.ERROR
        self._stop_reason = "not started"

    # ==================================================================
    # public entry point
    # ==================================================================
    def run(self) -> SessionResult:
        if self.host is None:
            raise ValueError("a Host is required")
        if self.agent is None:
            raise ValueError("an AgentPolicy is required")
        if self.developer is None:
            raise ValueError("a DeveloperPolicy is required")

        self.esr.set_snapshot(self.host.snapshot_id)
        self.routing = self.car.route(
            self.materials,
            requirements=(self.task.problem_statement,),
            plan_paths=self.task.hint_files,
            plan_modules=tuple(sorted({module_of(p) for p in self.task.hint_files})),
            plan_text=self.task.problem_statement[:2000],
            boundaries=self.host.boundaries,
            repair_target=(self.task.hint_files[0] if self.task.hint_files else self.task.task_id),
        )
        if self.initial_level is not None:
            # pinned starting mode (RQ1) or fixed mode (RQ4)
            self.routing = replace(
                self.routing,
                level=ControlLevel(self.initial_level),
                notes=self.routing.notes + (f"initial level pinned to {level_label(ControlLevel(self.initial_level))}",),
            )

        # the agent proposes an interpretation and a decomposition; the
        # developer checks it (Section 3.3.1)
        self.plan = self._propose_plan()
        self.scope = self._scope_from_plan(self.plan, self.routing)
        self.routing = replace(self.routing, scope_baseline=self.scope)
        requirements, behaviors, work_units = self._decompose(self.plan)
        self.rcs.bootstrap(
            self.routing,
            requirements=requirements,
            behaviors=behaviors,
            work_units=work_units,
        )
        for issue in self.routing.issues:
            self.esr.register_issue(issue)
            self._issued_issues.add(issue.id)

        self._loop()
        return self._result()

    # ==================================================================
    # Algorithm 1, line 2
    # ==================================================================
    def _loop(self) -> None:
        while True:
            if len(self.ledger) >= self.config.max_steps:
                self._status = SessionStatus.BLOCKED
                self._stop_reason = "step limit reached"
                break

            budget_reason = self.config.budget.exhausted(
                elapsed_min=self.clock.clock,
                tokens=self.clock.tokens,
                cost_usd=self.clock.cost_usd,
            )
            if budget_reason:
                self._status = SessionStatus.BUDGET_EXHAUSTED
                self._stop_reason = f"budget exhausted: {budget_reason}"
                self.ledger.record("session.budget_exhausted", actor="RCS", reason=budget_reason)
                break

            # line 3: deduplicate returns and propagate known changes before
            # checking new evidence
            self._apply_returns()

            # line 4: escalate for review when necessary; a level change starts
            # a new stage
            self._raise_review_signals()
            self._maybe_escalate()

            # line 5: recompute obligations, then admit and write diffs
            self._write_phase()

            # line 7: final verification first, then handback
            final = self.rcs.final_check(in_flight=self._relevant_in_flight())
            if final.ready:
                self._finish_success(final)
                return

            handback = self.rcs.handback(in_flight=self._relevant_in_flight())
            if handback.allowed:
                self.rcs.apply_handback(handback)
                self.queue.clear()
                continue

            # line 9: select a goal and an admissible bundle
            goal, bundle = self._next_bundle()
            if bundle is None:
                if self._relevant_in_flight():
                    self.clock.wait(1.0)
                    self.ledger.record("session.waiting", actor="RCS", reason="relevant work in flight")
                    continue
                self._status = SessionStatus.BLOCKED
                self._stop_reason = "no admissible action and nothing in flight"
                self.ledger.record(
                    "session.blocked",
                    actor="RCS",
                    reason=self._stop_reason,
                    unmet=[s.obligation_id for s in
                           (self.esr.supports(o) for o in self.rcs.final_obligations()) if not s.met],
                )
                break

            # line 10: dispatch
            dispatched = self._dispatch_bundle(goal, bundle)
            if not dispatched:
                if self._relevant_in_flight():
                    self.clock.wait(1.0)
                    continue
                self._status = SessionStatus.BLOCKED
                self._stop_reason = "bundle contained no admissible action"
                break

    # ==================================================================
    # planning / decomposition
    # ==================================================================
    def _propose_plan(self) -> PlanProposal:
        assert self.routing is not None
        context = self._context()
        plan = self.agent.plan(context)
        human, machine, _ = self.rcs.estimate(ActionKind.SEARCH, "agent")
        self.clock.charge_machine(machine)
        self.ledger.record(
            "agent.plan_proposed",
            actor="agent",
            plan=plan.to_dict(),
            machine_min=machine,
            human_min=human,
        )
        return plan

    def _scope_from_plan(self, plan: PlanProposal, routing: RoutingDecision) -> ScopeBaseline:
        base = routing.scope_baseline
        paths = tuple(plan.scope_paths) or (base.paths if base else ())
        modules = tuple(plan.scope_modules) or tuple(sorted({module_of(p) for p in paths}))
        return ScopeBaseline(
            revision=base.revision if base else 1,
            paths=paths,
            modules=modules,
            plan_text=plan.interpretation or (base.plan_text if base else ""),
            approved=False,
        )

    def _decompose(
        self, plan: PlanProposal
    ) -> Tuple[List[Requirement], List[Behavior], List[WorkUnit]]:
        """Turn the proposed requirement list into behaviors and work units."""

        requirements: List[Requirement] = []
        behaviors: List[Behavior] = []
        work_units: List[WorkUnit] = []
        for index, spec in enumerate(plan.requirements):
            prefix = "reg" if spec.regression else "beh"
            behavior_id = stable_id(prefix, plan.target, index, spec.behavior)
            target = spec.module or plan.target or self.task.task_id
            behavior = Behavior(
                id=behavior_id,
                target=target,
                description=spec.behavior or spec.text,
                module=spec.module or module_of(target),
                source_ids=spec.source_ids or ("issue",),
                check_entry=spec.check_entry,
                expected=spec.behavior,
            )
            requirement = Requirement(
                id=stable_id("req", plan.target, index, spec.text),
                text=spec.text,
                source_ids=behavior.source_ids,
                behavior_ids=(behavior.id,),
                regression=spec.regression,
            )
            work_unit = WorkUnit(
                id=stable_id("wu", behavior.id),
                target=target,
                expected_behavior=behavior.description,
                check_entry=behavior.check_entry,
                sources=behavior.source_ids,
                module=behavior.module,
                requirement_ids=(requirement.id,),
            )
            behaviors.append(behavior)
            requirements.append(requirement)
            work_units.append(work_unit)
        if not behaviors:
            behavior = Behavior(
                id=stable_id("beh", self.task.task_id, "primary"),
                target=self.task.task_id,
                description="the reported defect no longer occurs",
                module=module_of(self.task.hint_files[0]) if self.task.hint_files else ".",
                source_ids=("issue",),
                check_entry=";".join(self.task.targeted_checks),
            )
            behaviors.append(behavior)
            requirements.append(
                Requirement(id=stable_id("req", self.task.task_id, "primary"), text=behavior.description,
                            source_ids=("issue",), behavior_ids=(behavior.id,))
            )
            work_units.append(
                WorkUnit(id=stable_id("wu", behavior.id), target=behavior.target,
                         expected_behavior=behavior.description, check_entry=behavior.check_entry,
                         module=behavior.module, requirement_ids=(requirements[-1].id,))
            )
        return requirements, behaviors, work_units

    # ==================================================================
    # line 3/6: returns and evidence updates
    # ==================================================================
    def _apply_returns(self) -> None:
        if not self._returns:
            return
        for action_id, outcome in list(self._returns.items()):
            action = self.in_flight.pop(action_id, None)
            registered: List[str] = []
            for evidence in outcome.evidence:
                if evidence.stage_id == 0 and action is not None:
                    evidence.stage_id = action.stage_id
                self.esr.register_evidence(evidence)
                registered.append(evidence.id)
                if evidence.kind is EvidenceKind.TOOL_RESULT and evidence.check_spec is not None:
                    effects = self.esr.check_return(
                        evidence.id,
                        launch_snapshot=action.launch_snapshot if action else "",
                        issue_id=evidence.issue_id,
                    )
                    if effects:
                        self.ledger.record(
                            "esr.return_checked",
                            actor="ESR",
                            evidence_id=evidence.id,
                            effects=[e.to_dict() for e in effects],
                        )
            if outcome.issue_id and outcome.issue_decision:
                ok, reasons = self.esr.resolve_issue(
                    outcome.issue_id,
                    outcome.issue_decision,
                    [e.id for e in outcome.evidence],
                    actor="developer",
                    dismiss=outcome.dismiss_issue,
                )
                if not ok:
                    self.ledger.record(
                        "esr.issue_resolution_rejected",
                        actor="ESR",
                        issue_id=outcome.issue_id,
                        reasons=list(reasons),
                    )
            self._action_records.extend(outcome.action_records)
            self._observations.extend(outcome.observations)
            if outcome.denial is not None:
                self._denials.append(outcome.denial.reasons[0] if outcome.denial.reasons else "denied")
            if action is not None:
                self.rcs.record_timing(action.kind, outcome.human_min, outcome.machine_min)
            self.ledger.record(
                "session.return_applied",
                actor="RCS",
                action_id=action_id,
                evidence=registered,
                notes=outcome.notes,
            )
            del self._returns[action_id]

    # ==================================================================
    # line 4: review signals and escalation
    # ==================================================================
    def _raise_review_signals(self) -> None:
        if self.rcs.stage is None:
            return
        state = SignalInput(
            actions=tuple(self._action_records),
            root_cause_stable=self._diagnosis_supported(),
            diagnosis_evidence_ids=self._diagnosis_evidence_ids(),
            hypothesis_rejections=self._rejections,
            current_work_unit=self.plan.target if self.plan else "",
            plan=self.scope,
            proposed_diff=self._pending_write[1] if self._pending_write else None,
            observations=tuple(self._observations),
            stage_index=self.rcs.stage.index,
        )
        for signal in self.signals.detect(state):
            issue_id = stable_id("issue", signal.id)
            if issue_id in self._issued_issues:
                continue
            issue = Issue(
                id=issue_id,
                kind=IssueKind.REVIEW_SIGNAL,
                target=signal.target,
                source=signal.kind,
                summary=signal.summary,
                revision=1,
                status=IssueStatus.OPEN,
                opened_stage=signal.stage_index,
            )
            self.esr.register_issue(issue)
            self._issued_issues.add(issue.id)
            self.ledger.record(
                "esr.issue_opened_from_signal",
                actor="ESR",
                issue=issue.to_dict(),
                signal=signal.to_dict(),
            )

    def _maybe_escalate(self) -> None:
        if self.rcs.stage is None:
            return
        before = self.rcs.level
        issues = self.esr.unresolved_issues()
        signals = tuple(
            s for s in self.ledger.of_kind("signals.raised")
            if s["stage"] == self.rcs.stage.index
        )
        grounds = self._escalation_grounds
        level, reason = self.rcs.escalate(
            grounds=grounds,
            signals=("signal",) if signals else (),
            issues=issues,
        )
        if level is not before and reason:
            self.rcs.start_stage(level, reason=reason)
            self.queue.clear()
            self.ledger.record(
                "session.level_changed",
                actor="RCS",
                level_from=int(before),
                level_to=int(level),
                reason=reason,
            )

    def _scope_drift_open(self) -> bool:
        for issue in self.esr.unresolved_issues_detail():
            if issue.source == "scope_drift":
                return True
        return False

    # ==================================================================
    # line 5/6: admission and write
    # ==================================================================    def _write_phase(self) -> None:
        if self._pending_write is None:
            return
        action, diff, proposal = self._pending_write
        self._pending_write = None
        args = self.rcs.edit_admission_args()
        approvals = list(args.get("approval_ids") or ())
        approval_ready = bool(approvals) or self.rcs.level is ControlLevel.AI_LED
        current_revision = self.rcs.scope_revision
        admission = self.host.admit(
            diff,
            scope=self.rcs.scope,
            scope_revision=current_revision,
            approval_ids=approvals,
            unresolved_issues=self.esr.unresolved_issues(),
            disputed_targets=self.rcs.disputed_targets(),
            issue_revision=current_revision,
            current_issue_revision=current_revision,
            require_approval=not approval_ready,
            level=int(self.rcs.level),
        )
        if not admission.admitted:
            self._denials.append("; ".join(admission.reasons))
            if admission.requires_review and action.params.get("issue_id"):
                pass
            self.ledger.record(
                "session.write_denied",
                actor="host",
                admission=admission.to_dict(),
                action_id=action.id,
            )
            return

        snapshot, change = self.host.apply(diff, stage_id=self.rcs.stage.index if self.rcs.stage else 0)
        self.esr.set_snapshot(snapshot)
        effects = self.esr.apply_change(change)
        self.rcs.update_impact(diff.paths)
        self.artifact = diff
        evidence = Evidence(
            id=stable_id("ev", "artifact", diff.id, snapshot),
            kind=EvidenceKind.TOOL_RESULT,
            purpose=Purpose.ARTIFACT,
            target=self.plan.target if self.plan else self.task.task_id,
            conclusion=ConclusionKind.PRESENT,
            detail=f"candidate patch {diff.id}",
            snapshot_id=snapshot,
            dependencies=tuple(dep_file(p) for p in diff.paths),
            stage_id=self.rcs.stage.index if self.rcs.stage else 0,
            action_id=action.id,
            modules=diff.modules,
        )
        self.esr.register_evidence(evidence)
        self.ledger.record(
            "session.write_applied",
            actor="host",
            diff=diff.to_dict(),
            snapshot=snapshot,
            invalidated=[e.to_dict() for e in effects],
            effects=[e.to_dict() for e in effects],
        )

    # ==================================================================
    # line 9/10: bundles and dispatch
    # ==================================================================
    def _next_bundle(self) -> Tuple[Optional[Goal], Any]:
        if self.queue:
            bundle = self.rcs.select_bundle([self._bundle_from_queue()])
            if bundle is not None and self._admissible(bundle):
                return None, bundle
        goals = self.rcs.review_priority_goals(in_flight=self._relevant_in_flight())
        for goal in goals:
            candidates = self._candidate_bundles(goal)
            if not candidates:
                continue
            bundle = self.rcs.select_bundle(candidates)
            if bundle is not None and bundle.actions and self._admissible(bundle):
                return goal, bundle
        return None, None

    def _admissible(self, bundle: Any) -> bool:
        return any(
            all(self._prereq_ok(prerequisite) for prerequisite in action.prerequisites)
            for action in bundle.actions
        )

    def _bundle_from_queue(self) -> Any:
        from .model import ExecutionBundle

        actions = tuple(self.queue)
        return ExecutionBundle(
            id=stable_id("bundle", "queue", tuple(a.id for a in actions)),
            goal="continue the selected bundle",
            target=actions[0].target,
            purpose=actions[0].purpose,
            actions=actions,
            estimated=True,
        )

    def _candidate_bundles(self, goal: Goal) -> List[Any]:
        artifact_present = self._artifact_current()
        search_done = goal.target in self._search_cache or self._search_done_for(goal.target)
        targeted_done = self._check_exists(Purpose.TARGETED, goal.target)
        approved_scope = self._approval_current() or self.rcs.level is ControlLevel.AI_LED

        primary = self.rcs.bundle_for(
            goal,
            snapshot=self.host.snapshot_id,
            stage_id=self.rcs.stage.index if self.rcs.stage else 0,
            artifact_present=artifact_present,
            search_done=search_done,
            targeted_done=targeted_done,
            approved_scope=approved_scope,
        )
        return [primary]

    def _prereq_failures(self, bundle: Any) -> List[str]:
        return [p for a in bundle.actions for p in a.prerequisites if not self._prereq_ok(p)]

    def _prereq_ok(self, prerequisite: str) -> bool:
        if prerequisite == "approved_scope":
            return self._approval_current() or self.rcs.level is ControlLevel.AI_LED
        if prerequisite == "artifact":
            return self._artifact_current()
        if prerequisite == "target_located":
            return bool(self._search_cache)
        if prerequisite == "review_materials":
            return True
        return True

    def _dispatch_bundle(self, goal: Optional[Goal], bundle: Any) -> bool:
        dispatched = False
        remaining: List[Action] = []
        for index, action in enumerate(bundle.actions):
            if dispatched:
                remaining.extend(bundle.actions[index:])
                break
            if any(not self._prereq_ok(p) for p in action.prerequisites):
                continue
            if self.rcs.level is ControlLevel.HUMAN_LED and action.executor == "agent":
                if not self.developer.authorize_action(self._context(), action):
                    self.ledger.record(
                        "session.action_denied",
                        actor="developer",
                        action_id=action.id,
                        action=action.to_dict(),
                    )
                    self._denials.append(f"developer denied {action.kind.value}")
                    self._status = SessionStatus.BLOCKED
                    self._stop_reason = "developer denied an agent action under human-led control"
                    return False
            self._dispatch(action)
            dispatched = True
        self.queue = remaining
        return dispatched

    def _dispatch(self, action: Action) -> None:
        from .model import ActionStatus

        self.clock.charge_both(action.human_min, action.machine_min)
        action.started_at = self.clock.clock
        action.status = ActionStatus.DISPATCHED
        self.ledger.record(
            "action.dispatched",
            actor=action.executor,
            action=action.to_dict(),
            action_id=action.id,
            stage=action.stage_id,
            level=int(self.rcs.level),
        )
        outcome = self._execute(action)
        action.status = ActionStatus.COMPLETED
        action.completed_at = self.clock.clock
        self.ledger.record(
            "action.completed",
            actor=action.executor,
            action_id=action.id,
            action_kind=action.kind.value,
            notes=outcome.notes,
            outcome_human_min=round(outcome.human_min, 3),
            outcome_machine_min=round(outcome.machine_min, 3),
            stage=action.stage_id,
        )
        self.in_flight[action.id] = action
        self._returns[action.id] = outcome

    def _execute(self, action: Action) -> Outcome:
        context = self._context()
        kind = action.kind
        outcome = Outcome(action_id=action.id)

        if kind is ActionKind.SEARCH:
            result = self.agent.search(context, action.target)
            self._search_cache[action.target] = result
            outcome.notes = result.notes or f"searched {len(result.files)} file(s)"
            outcome.action_records = [
                ActionRecord(
                    action_id=action.id,
                    kind=kind,
                    target=action.target,
                    module=module_of(path),
                    goal_key=f"{action.obligation_id}:{action.slot_id}",
                    at_min=self.clock.clock,
                )
                for path in (result.files or (action.target,))
            ]
            outcome.machine_min = action.machine_min
            return outcome

        if kind is ActionKind.REPRODUCE:
            result: ReproduceOutcome = self.agent.reproduce(context, action.target)
            slot = self._slot(action.slot_id)
            spec = (
                slot.check_spec
                if slot is not None and slot.check_spec is not None
                else CheckSpec.make(SlotKind.REPRODUCTION, result.dependencies, {"target": action.target})
            )
            evidence = Evidence(
                id=stable_id("ev", action.id, "reproduction", self.host.snapshot_id),
                kind=EvidenceKind.TOOL_RESULT,
                purpose=Purpose.REPRODUCTION,
                target=action.target,
                conclusion=ConclusionKind.REPRODUCED if result.reproduced else ConclusionKind.NOT_REPRODUCED,
                detail=result.detail,
                check_spec=spec,
                snapshot_id=self.host.snapshot_id,
                dependencies=tuple(result.dependencies),
                issue_id=action.params.get("issue_id"),
                stage_id=action.stage_id,
                action_id=action.id,
                modules=(module_of(action.target),),
            )
            outcome.evidence.append(evidence)
            if result.expected and result.observed:
                outcome.observations.append(
                    Observation(
                        id=stable_id("obs", action.id),
                        target=action.target,
                        expected=result.expected,
                        observed=result.observed,
                        expected_source="issue",
                        at_min=self.clock.clock,
                    )
                )
            outcome.notes = result.detail
            outcome.machine_min = action.machine_min
            return outcome

        if kind in (ActionKind.TARGETED_CHECK, ActionKind.REGRESSION_CHECK):
            slot = self._slot(action.slot_id)
            purpose = Purpose.TARGETED if kind is ActionKind.TARGETED_CHECK else Purpose.REGRESSION
            slot_kind = SlotKind.TARGETED_CHECK if kind is ActionKind.TARGETED_CHECK else SlotKind.REGRESSION_CHECK
            spec = slot.check_spec if slot is not None and slot.check_spec is not None else CheckSpec.make(
                slot_kind, (f"{action.target}:{kind.value}",), {"target": action.target}
            )
            result = self.host.run_check(spec)
            dependencies = tuple(result.dependencies) or tuple(spec.test_ids)
            impact = tuple(dep_file(p) for p in (self.artifact.paths if self.artifact else self.scope.paths if self.scope else ()))
            evidence = Evidence(
                id=stable_id("ev", action.id, slot_kind.value, result.snapshot_id, result.passed),
                kind=EvidenceKind.TOOL_RESULT,
                purpose=purpose,
                target=action.target,
                conclusion=ConclusionKind.PASSED if result.passed else ConclusionKind.FAILED,
                detail=result.output[:1000],
                check_spec=spec,
                snapshot_id=result.snapshot_id,
                dependencies=dependencies + impact,
                issue_id=action.params.get("issue_id"),
                stage_id=action.stage_id,
                action_id=action.id,
                modules=(module_of(action.target),),
            )
            outcome.evidence.append(evidence)
            if not result.passed:
                self._rejections += 1
            outcome.notes = f"{slot_kind.value} {'passed' if result.passed else 'failed'}"
            outcome.machine_min = result.machine_min or action.machine_min
            outcome.action_records = [
                ActionRecord(
                    action_id=action.id,
                    kind=kind,
                    target=action.target,
                    module=module_of(action.target),
                    goal_key=f"{action.obligation_id}:{action.slot_id}",
                    at_min=self.clock.clock,
                )
            ]
            return outcome

        if kind is ActionKind.EDIT:
            proposal = self.agent.edit(context, action.target)
            diff = self.host.propose(proposal.diff)
            self._pending_write = (action, diff, proposal)
            outcome.notes = f"proposed {diff.describe()}"
            outcome.machine_min = action.machine_min
            outcome.action_records = [
                ActionRecord(
                    action_id=action.id,
                    kind=kind,
                    target=action.target,
                    module=module_of(p),
                    goal_key=f"{action.obligation_id}:{action.slot_id}",
                    at_min=self.clock.clock,
                )
                for p in (diff.paths or (action.target,))
            ]
            return outcome

        if kind is ActionKind.ASSEMBLE_REVIEW:
            materials = self.agent.assemble_review(context, action.target)
            self._review_materials[action.target] = materials
            outcome.notes = materials.summary
            outcome.machine_min = action.machine_min
            outcome.action_records = [
                ActionRecord(
                    action_id=action.id,
                    kind=kind,
                    target=action.target,
                    module=module_of(action.target),
                    goal_key=f"{action.obligation_id}:{action.slot_id}",
                    at_min=self.clock.clock,
                )
            ]
            return outcome

        if kind is ActionKind.HUMAN_REVIEW:
            issue_id = action.params.get("issue_id")
            issue = self.esr.issues.get(issue_id) if issue_id else None
            if issue is None:
                outcome.notes = "no issue to review"
                return outcome
            decision = self.developer.review_issue(context, issue)
            self.clock.charge_human(decision.elapsed_min)
            evidence = self._human_evidence(
                action,
                purpose=Purpose.REVIEW,
                conclusion=ConclusionKind.CONFIRMED,
                detail=decision.decision,
                issue_id=issue.id,
                issue_revision=issue.revision,
            )
            outcome.evidence.append(evidence)
            outcome.issue_id = issue.id
            outcome.issue_decision = decision.decision
            outcome.dismiss_issue = decision.dismiss
            self._record_grounds(decision)
            outcome.human_min = decision.elapsed_min
            outcome.notes = decision.decision
            return outcome

        if kind is ActionKind.HUMAN_CONFIRM:
            slot = self._slot(action.slot_id)
            slot_kind = (
                SlotKind(action.params.get("slot_kind"))
                if action.params.get("slot_kind")
                else (slot.kind if slot else SlotKind.SCOPE_CONFIRMATION)
            )
            if slot_kind in (SlotKind.SCOPE_CONFIRMATION, SlotKind.APPROVAL):
                decision = self.developer.confirm_scope(context)
                self._apply_scope_decision(decision)
                purpose, conclusion = Purpose.SCOPE, ConclusionKind.AFFIRMED
            elif slot_kind is SlotKind.INTERPRETATION_CONFIRMATION:
                decision = self.developer.confirm_interpretation(context)
                purpose, conclusion = Purpose.INTERPRETATION, ConclusionKind.CONFIRMED
            else:
                decision = self.developer.confirm_diagnosis(context)
                purpose, conclusion = Purpose.DIAGNOSIS, ConclusionKind.CONFIRMED
            self.clock.charge_human(decision.elapsed_min)
            evidence = self._human_evidence(
                action,
                purpose=purpose,
                conclusion=conclusion if decision.approved else ConclusionKind.FAILED,
                detail=decision.decision,
                premises={"scope": self.rcs.scope_revision} if purpose is Purpose.SCOPE else {},
            )
            outcome.evidence.append(evidence)
            self._record_grounds(decision)
            outcome.human_min = decision.elapsed_min
            outcome.notes = decision.decision
            if not decision.approved:
                outcome.notes = f"developer rejected: {decision.decision}"
            return outcome

        outcome.notes = f"unsupported action kind {kind}"
        return outcome

    # ==================================================================
    # completion
    # ==================================================================
    def _finish_success(self, final: Any) -> None:
        decision = self.developer.check_submission(self._context())
        self.clock.charge_human(decision.elapsed_min)
        self.ledger.record(
            "session.submission_checked",
            actor="developer",
            approved=decision.approved,
            decision=decision.decision,
            elapsed_min=decision.elapsed_min,
        )
        if decision.approved:
            self._status = SessionStatus.COMPLETED
            self._stop_reason = "final verification passed; developer accepted the submission"
        else:
            self._status = SessionStatus.BLOCKED
            self._stop_reason = f"developer rejected the submission: {decision.decision}"
        self.ledger.record(
            "session.finished",
            actor="RCS",
            status=self._status.value,
            reason=self._stop_reason,
            final=final.to_dict(),
        )

    def _result(self) -> SessionResult:
        obligations = list(self.rcs.obligations.values())
        statuses = [self.esr.supports(o) for o in obligations]
        met = sum(1 for s in statuses if s.met)
        unmet = tuple(s.obligation_id for s in statuses if not s.met)
        return SessionResult(
            session_id=self.session_id,
            task_id=self.task.task_id,
            status=self._status,
            patch=self.artifact,
            success=None,
            final_level=self.rcs.level,
            levels_used=tuple(stage.entry_level for stage in self.rcs.stages),
            stage_count=len(self.rcs.stages),
            obligations_total=len(obligations),
            obligations_met=met,
            unmet_obligation_ids=unmet,
            pending_evidence_ids=tuple(sorted(self.in_flight)),
            handbacks=len(self.rcs.handbacks),
            escalations=len(self.rcs.escalation_log),
            active_dev_min=self.clock.active_dev_min,
            machine_min=self.clock.machine_min,
            end_to_end_min=self.clock.end_to_end_min,
            tokens=self.clock.tokens,
            cost_usd=self.clock.cost_usd,
            stop_reason=self._stop_reason,
            notes=tuple(self._denials[-5:]),
        )

    # ==================================================================
    # handover record (RQ4)
    # ==================================================================
    def final_record(self):
        """Build the record an incoming developer reads at handover."""

        from .records import build_final_record

        confirmed = tuple(self.artifact.paths) if self.artifact else ()
        history = tuple(
            {
                "index": stage.index,
                "entry_level": int(stage.entry_level),
                "exit_level": int(stage.exit_level) if stage.exit_level is not None else None,
                "reason": stage.reason,
            }
            for stage in self.rcs.stages
        )
        return build_final_record(
            session_id=self.session_id,
            task_id=self.task.task_id,
            status=self._status.value,
            stop_reason=self._stop_reason,
            level=self.rcs.level,
            interpretation=self.plan.interpretation if self.plan else "",
            scope_paths=self.rcs.scope.paths if self.rcs.scope else (),
            confirmed_paths=confirmed,
            esr=self.esr,
            obligations=list(self.rcs.obligations.values()),
            requirements=list(self.rcs.requirements),
            ledger=self.ledger,
            host=self.host,
            control_history=history,
        )

    # ==================================================================
    # helpers
    # ==================================================================
    def _context(self) -> SessionContext:
        return SessionContext(
            task=self.task,
            materials=self.materials,
            level=int(self.rcs.level),
            stage=self.rcs.stage.index if self.rcs.stage else 0,
            snapshot=self.host.snapshot_id if self.host else "",
            plan=self.plan,
            approved_scope=self.rcs.scope,
            open_issues=self.esr.unresolved_issues_detail(),
            history=tuple(e["kind"] for e in self.ledger.events[-20:]),
            denials=tuple(self._denials[-3:]),
        )

    def _slot(self, slot_id: str) -> Optional[Slot]:
        for template in self.esr.templates.values():
            for slot in template.slots:
                if slot.id == slot_id:
                    return slot
        return None

    def _human_evidence(
        self,
        action: Action,
        *,
        purpose: Purpose,
        conclusion: ConclusionKind,
        detail: str,
        issue_id: Optional[str] = None,
        issue_revision: int = 0,
        premises: Optional[Dict[str, int]] = None,
    ) -> Evidence:
        return Evidence(
            id=stable_id("ev", action.id, purpose.value, self.clock.clock, conclusion.value),
            kind=EvidenceKind.HUMAN_DECISION,
            purpose=purpose,
            target=action.target,
            conclusion=conclusion,
            detail=detail,
            snapshot_id=self.host.snapshot_id,
            premises=dict(premises or {}),
            issue_id=issue_id,
            issue_revision=issue_revision,
            stage_id=action.stage_id,
            action_id=action.id,
            actor="developer",
            modules=(module_of(action.target),),
        )

    def _record_grounds(self, decision: HumanDecision) -> None:
        if decision.redefine_scope or decision.reconstruct_diagnosis:
            self._escalation_grounds = EscalationGrounds(
                reconstruct_diagnosis=self._escalation_grounds.reconstruct_diagnosis or decision.reconstruct_diagnosis,
                redefine_scope=self._escalation_grounds.redefine_scope or decision.redefine_scope,
                reasons=self._escalation_grounds.reasons + tuple(decision.grounds),
                issue_ids=self.esr.unresolved_issues(),
            )

    def _apply_scope_decision(self, decision: HumanDecision) -> None:
        if not decision.approved or not decision.scope_paths:
            return
        baseline = self.rcs.scope
        new_paths = tuple(decision.scope_paths)
        new_modules = tuple(decision.scope_modules) or tuple(sorted({module_of(p) for p in new_paths}))
        if baseline is not None and (set(new_paths) != set(baseline.paths) or set(new_modules) != set(baseline.modules)):
            self.rcs.scope = ScopeBaseline(
                revision=baseline.revision + 1,
                paths=new_paths,
                modules=new_modules,
                plan_text=decision.interpretation or baseline.plan_text,
                approved=True,
            )
            self.rcs.scope_revision = self.rcs.scope.revision
            change = self.esr.bump_premise("scope", "developer confirmed a revised scope")
            self.esr.apply_change(change)
            self.rcs.rebuild_obligations("scope revised", scope_revision=self.rcs.scope.revision)
        elif baseline is not None:
            self.rcs.scope = replace(baseline, approved=True)

    def _approval_current(self) -> bool:
        for evidence in self.esr.evidence.values():
            if (
                evidence.purpose is Purpose.SCOPE
                and evidence.conclusion is ConclusionKind.AFFIRMED
                and evidence.state is EvidenceState.CURRENT
            ):
                return True
        return False

    def _artifact_current(self) -> bool:
        if self.artifact is None:
            return False
        return self.artifact.n_files > 0

    def _check_exists(self, purpose: Purpose, target: str) -> bool:
        for evidence in self.esr.evidence.values():
            if evidence.purpose is purpose and evidence.target == target and evidence.state is EvidenceState.CURRENT:
                return True
        return False

    def _search_done_for(self, target: str) -> bool:
        return target in self._search_cache

    def _diagnosis_supported(self) -> bool:
        obligation = self.esr.obligations.get(stable_id("obl", "diagnosis"))
        if obligation is None:
            return False
        return self.esr.supports(obligation).met

    def _diagnosis_evidence_ids(self) -> Tuple[str, ...]:
        obligation = self.esr.obligations.get(stable_id("obl", "diagnosis"))
        if obligation is None:
            return ()
        return self.esr.supports(obligation).evidence_ids

    def _relevant_in_flight(self) -> Tuple[str, ...]:
        ids = list(self.in_flight)
        ids.extend(action.id for action in self.queue)
        return tuple(sorted(ids))
