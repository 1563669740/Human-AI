"""ESR -- Evidence-State Representation (paper Section 3.2).

ESR keeps the applicability of earlier records up to date against the current
obligations.  It receives two kinds of records -- tool events and human
decisions -- and returns

* ``V_t``: the currently valid evidence set,
* ``U_t``: the unresolved issue set, and
* the missing evidence for obligations that are not fully supported.

The decisive modelling choice is that applicability is *purpose dependent*.
A failure reproduced on the base version still supports the diagnosis, while
accepting the current patch requires a result that matches the current state
(Figure 4c).  Consequently :meth:`EvidenceStateRepresentation.match` checks
the target, purpose, issue revision, check definition, execution dependencies,
judgment premises and the *conclusion* separately.

Support templates and Equation (1)::

    V_t |= r  <=>  exists S in S(r): forall s in S: exists e in V_t: Match_t(e, s) = 1
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Dict, FrozenSet, Iterable, List, Optional, Sequence, Set, Tuple

from .config import ESRMode, EsrRules
from .ledger import Ledger
from .model import (
    CHECK_SLOTS,
    SLOT_PURPOSE,
    ChangeEvent,
    ChangeKind,
    ConclusionKind,
    Evidence,
    EvidenceKind,
    EvidenceState,
    Issue,
    IssueStatus,
    LinkKind,
    MatchResult,
    MaterialItem,
    Obligation,
    ObligationStatus,
    Purpose,
    Slot,
    SlotKind,
    SupportGap,
    SupportLink,
    SupportTemplate,
    stable_id,
)

__all__ = [
    "EvidenceStateRepresentation",
    "EvidenceEffect",
    "CURRENT_SNAPSHOT_SLOTS",
    "dep_file",
    "dep_test",
    "dep_module",
    "dep_env",
    "dep_config",
    "dep_premise",
]

#: Slots that require a result on the *current* snapshot.  Reproduction and
#: boundary baselines may be taken before the patch exists (Fig. 4c).
CURRENT_SNAPSHOT_SLOTS: FrozenSet[SlotKind] = frozenset(
    {SlotKind.TARGETED_CHECK, SlotKind.REGRESSION_CHECK}
)


# ---------------------------------------------------------------------------
# dependency-key helpers
# ---------------------------------------------------------------------------
def _key(prefix: str, value: str) -> str:
    return f"{prefix}:{value.strip().replace(chr(92), '/')}"


def dep_file(path: str) -> str:
    return _key("file", path)


def dep_test(test_id: str) -> str:
    return _key("test", test_id)


def dep_module(module: str) -> str:
    return _key("module", module)


def dep_env(name: str) -> str:
    return _key("env", name)


def dep_config(path: str) -> str:
    return _key("config", path)


def dep_premise(premise_key: str) -> str:
    return _key("premise", premise_key)


@dataclass(frozen=True)
class EvidenceEffect:
    """One change in the applicability of a record."""

    evidence_id: str
    old_state: EvidenceState
    new_state: EvidenceState
    reason: str
    basis: str = ""

    @property
    def action_required(self) -> str:
        if self.new_state is EvidenceState.STALE_EXECUTION:
            return "retest"
        if self.new_state is EvidenceState.STALE_PREMISE:
            return "review"
        if self.new_state is EvidenceState.UNVERIFIED:
            return "manual_review"
        if self.new_state is EvidenceState.WITHDRAWN:
            return "withdraw"
        return "none"

    def to_dict(self) -> Dict[str, str]:
        return {
            "evidence_id": self.evidence_id,
            "old_state": self.old_state.value,
            "new_state": self.new_state.value,
            "reason": self.reason,
            "basis": self.basis,
            "action_required": self.action_required,
        }


class EvidenceStateRepresentation:
    """Maintain support links and the applicability of records."""

    def __init__(
        self,
        rules: Optional[EsrRules] = None,
        ledger: Optional[Ledger] = None,
    ) -> None:
        self.rules = rules or EsrRules()
        self.ledger = ledger

        self.sources: Dict[str, MaterialItem] = {}
        self.evidence: Dict[str, Evidence] = {}
        self.links: Dict[str, SupportLink] = {}
        self.templates: Dict[str, SupportTemplate] = {}
        self.obligations: Dict[str, Obligation] = {}
        self.issues: Dict[str, Issue] = {}
        self.gaps: Dict[str, SupportGap] = {}

        #: premise key -> current revision; bumping a revision invalidates every
        #: record whose link points at the old revision
        self.premises: Dict[str, int] = {}
        self.current_snapshot: str = ""
        self.current_stage: int = 0

        # reverse-propagation indexes
        self._by_basis: Dict[str, Set[str]] = {}
        self._by_supported: Dict[str, Set[str]] = {}
        self._by_module: Dict[str, Set[str]] = {}
        self._seen_changes: Set[str] = set()
        self._created = 0

        #: history, kept for the process analysis (RQ2) and for handover records
        self.effects: List[EvidenceEffect] = []

    # ==================================================================
    # registration
    # ==================================================================
    def register_source(self, item: MaterialItem) -> MaterialItem:
        self.sources[item.id] = item
        return item

    def register_evidence(self, evidence: Evidence) -> Evidence:
        """Register a tool result or a human decision and index its links.

        "Links point from a supporting basis to the record it supports,
        distinguish execution dependencies from judgment premises, and carry an
        index for reverse propagation." -- Section 3.2.1

        A resubmitted record keeps its original provenance and stage: "Renaming
        or resubmitting an old record does not make it a fresh witness"
        (Section 3.3.2).  The RQ2 control that removes this rule is modelled by
        ``duplicate_return_counts_as_fresh``.
        """

        existing = self.evidence.get(evidence.id)
        if existing is not None:
            if self.rules.duplicate_return_counts_as_fresh:
                # The RQ2 control: the resubmission is treated as new work of
                # the current stage, so it loses the provenance that would show
                # it belongs to an earlier version.
                if self.ledger is not None:
                    self.ledger.record(
                        "esr.duplicate_treated_as_fresh",
                        actor="ESR",
                        evidence_id=evidence.id,
                        stage=self.current_stage,
                    )
                evidence.stage_id = self.current_stage
                evidence.snapshot_id = self.current_snapshot
                evidence.state = EvidenceState.CURRENT
                evidence.created_seq = existing.created_seq
                self.evidence[evidence.id] = evidence
                return evidence
            if self.ledger is not None:
                self.ledger.record(
                    "esr.duplicate_return_ignored",
                    actor="ESR",
                    evidence_id=evidence.id,
                    note="duplicate returns retain their original provenance and stage",
                )
            return existing

        self._created += 1
        if not evidence.id:
            evidence.id = stable_id(
                "ev",
                evidence.purpose.value,
                evidence.target,
                evidence.check_spec.id if evidence.check_spec else "",
                evidence.stage_id,
                self._created,
            )
        if evidence.created_seq == 0:
            evidence.created_seq = self._created
        if evidence.state is EvidenceState.PENDING:
            evidence.state = EvidenceState.CURRENT
        self.evidence[evidence.id] = evidence

        for dependency in evidence.dependencies:
            basis = _normalise_basis(dependency)
            self._add_link(
                basis=basis,
                supported=evidence.id,
                kind=LinkKind.EXECUTION_DEPENDENCY,
                target=evidence.target,
                purpose=evidence.purpose,
                issue_revision=evidence.issue_revision,
                source_location=evidence.check_spec.id if evidence.check_spec else dependency,
                stage_id=evidence.stage_id,
            )
        for premise_key, revision in evidence.premises.items():
            self.premises.setdefault(premise_key, revision)
            self._add_link(
                basis=dep_premise(premise_key),
                supported=evidence.id,
                kind=LinkKind.JUDGMENT_PREMISE,
                target=evidence.target,
                purpose=evidence.purpose,
                issue_revision=evidence.issue_revision,
                source_location=f"premise:{premise_key}@r{revision}",
                stage_id=evidence.stage_id,
            )
        for module in evidence.modules:
            self._by_module.setdefault(module, set()).add(evidence.id)

        if self.ledger is not None:
            self.ledger.record(
                "esr.evidence_registered",
                actor=evidence.actor,
                evidence=evidence.to_dict(),
                links=[l.id for l in self._links_for_evidence(evidence.id)],
            )
        return evidence

    def link(
        self,
        basis: str,
        supported: str,
        kind: LinkKind,
        *,
        target: str,
        purpose: Purpose,
        issue_revision: int = 0,
        source_location: str = "",
        stage_id: int = 0,
        approved: bool = False,
    ) -> SupportLink:
        """Register an explicit support link (e.g. a source mapped to a slot)."""

        link = self._add_link(
            basis=_normalise_basis(basis),
            supported=supported,
            kind=kind,
            target=target,
            purpose=purpose,
            issue_revision=issue_revision,
            source_location=source_location,
            stage_id=stage_id,
            approved=approved,
        )
        if self.ledger is not None:
            self.ledger.record("esr.link_registered", actor="developer" if approved else "ESR", link=link.to_dict())
        return link

    def approve_link(self, link_id: str, actor: str = "developer") -> SupportLink:
        link = self.links[link_id]
        approved = replace(link, approved=True)
        self.links[link_id] = approved
        if self.ledger is not None:
            self.ledger.record("esr.link_approved", actor=actor, link_id=link_id)
        return approved

    def register_template(self, template: SupportTemplate) -> SupportTemplate:
        self.templates[template.id] = template
        for slot in template.slots:
            self._by_supported.setdefault(slot.id, set())
        return template

    def register_obligation(self, obligation: Obligation) -> Obligation:
        self.obligations[obligation.id] = obligation
        return obligation

    def register_issue(self, issue: Issue) -> Issue:
        self.issues.setdefault(issue.id, issue)
        if self.ledger is not None:
            self.ledger.record("esr.issue_opened", actor="ESR", issue=issue.to_dict())
        return self.issues[issue.id]

    def register_gap(
        self,
        kind: str,
        description: str,
        *,
        obligation_id: str = "",
        slot_id: str = "",
        blocking: bool = True,
    ) -> SupportGap:
        gap = SupportGap(
            id=stable_id("gap", kind, description, obligation_id, slot_id),
            kind=kind,
            description=description,
            obligation_id=obligation_id,
            slot_id=slot_id,
            blocking=blocking,
        )
        self.gaps[gap.id] = gap
        if self.ledger is not None:
            self.ledger.record("esr.gap_registered", actor="ESR", gap=gap.to_dict())
        return gap

    def close_gap(self, gap_id: str, reason: str = "") -> None:
        if gap_id in self.gaps:
            gap = self.gaps.pop(gap_id)
            if self.ledger is not None:
                self.ledger.record("esr.gap_closed", actor="ESR", gap_id=gap_id, gap=gap.to_dict(), reason=reason)

    # ==================================================================
    # premise / issue revision bookkeeping
    # ==================================================================
    def premise_revision(self, key: str) -> int:
        return int(self.premises.get(key, 0))

    def bump_premise(self, key: str, reason: str = "") -> ChangeEvent:
        """Create a new revision of a judgment premise.

        "When a premise underlying issue resolution changes, ESR creates a new
        revision, and the old approval loses its applicability for that
        purpose." -- Section 3.2.2
        """

        self.premises[key] = self.premise_revision(key) or 1
        self.premises[key] += 1
        change = ChangeEvent(
            id=stable_id("chg", "premise", key, self.premises[key]),
            kind=ChangeKind.INTERPRETATION,
            description=f"premise {key!r} revised: {reason}",
            premise_keys=(key,),
        )
        if self.ledger is not None:
            self.ledger.record(
                "esr.premise_revised",
                actor="ESR",
                premise=key,
                revision=self.premises[key],
                reason=reason,
            )
        return change

    def issue_revision(self, issue_id: str) -> int:
        issue = self.issues.get(issue_id)
        return issue.revision if issue else 0

    def advance_issue_revision(self, issue_id: str, reason: str = "") -> int:
        issue = self.issues.get(issue_id)
        if issue is None:
            return 0
        issue.revision += 1
        if self.ledger is not None:
            self.ledger.record(
                "esr.issue_revised",
                actor="ESR",
                issue_id=issue_id,
                revision=issue.revision,
                reason=reason,
            )
        return issue.revision

    def resolve_issue(
        self,
        issue_id: str,
        decision: str,
        evidence_ids: Sequence[str] = (),
        actor: str = "developer",
        dismiss: bool = False,
    ) -> Tuple[bool, Tuple[str, ...]]:
        """Resolve (or dismiss) an issue.

        "Resolution requires a decision and support for the current issue
        revision." -- Section 3.2.2
        """

        issue = self.issues.get(issue_id)
        if issue is None:
            return False, ("unknown issue",)
        reasons: List[str] = []
        if not decision.strip():
            reasons.append("no decision recorded")
        supporting = []
        for eid in evidence_ids:
            e = self.evidence.get(eid)
            if e is None:
                reasons.append(f"unknown evidence {eid}")
                continue
            if e.state is not EvidenceState.CURRENT:
                reasons.append(f"evidence {eid} is {e.state.value}")
                continue
            if e.issue_id == issue_id and e.issue_revision != issue.revision:
                reasons.append(f"evidence {eid} matches revision {e.issue_revision}, issue is r{issue.revision}")
                continue
            supporting.append(eid)
        if not supporting:
            reasons.append("no valid evidence for the current issue revision")
        if reasons:
            if self.ledger is not None:
                self.ledger.record(
                    "esr.issue_resolution_rejected",
                    actor=actor,
                    issue_id=issue_id,
                    decision=decision,
                    reasons=reasons,
                )
            return False, tuple(reasons)

        issue.status = IssueStatus.DISMISSED if dismiss else IssueStatus.RESOLVED
        issue.decision = decision
        issue.grounds = tuple(supporting)
        issue.evidence_ids = tuple(supporting)
        if self.ledger is not None:
            self.ledger.record(
                "esr.issue_closed",
                actor=actor,
                issue=issue.to_dict(),
                grounds=list(supporting),
            )
        return True, ()

    # ==================================================================
    # updates
    # ==================================================================
    def set_snapshot(self, snapshot_id: str) -> None:
        self.current_snapshot = snapshot_id

    def set_stage(self, stage_index: int) -> None:
        self.current_stage = int(stage_index)

    def apply_change(self, change: ChangeEvent) -> List[EvidenceEffect]:
        """Withdraw only the support affected by ``change``.

        "Each update first deduplicates and propagates known changes, then
        checks incoming results. ESR withdraws only the support affected."
        -- Section 3.2.2
        """

        if change.id in self._seen_changes:
            if self.rules.duplicate_return_counts_as_fresh:
                if self.ledger is not None:
                    self.ledger.record(
                        "esr.duplicate_treated_as_fresh",
                        actor="ESR",
                        change=change.to_dict(),
                    )
            else:
                if self.ledger is not None:
                    self.ledger.record(
                        "esr.duplicate_ignored",
                        actor="ESR",
                        change=change.to_dict(),
                        note="duplicate events retain their original provenance and stage",
                    )
                return []
        self._seen_changes.add(change.id)

        if not self.rules.withdraw_support_on_invalid_basis:
            if self.ledger is not None:
                self.ledger.record(
                    "esr.withdrawal_rule_removed",
                    actor="ESR",
                    change=change.to_dict(),
                )
            return []

        mode = self.rules.mode
        if mode is ESRMode.FULL:
            effects = self._apply_full(change)
        elif mode is ESRMode.MODULE_DEACTIVATION:
            effects = self._apply_module_deactivation(change)
        elif mode is ESRMode.DEPENDENCY_MANUAL:
            effects = self._apply_dependency_manual(change)
        else:
            effects = self._apply_manual_updates(change)

        self.effects.extend(effects)
        if self.ledger is not None:
            self.ledger.record(
                "esr.change_applied",
                actor="ESR",
                change=change.to_dict(),
                mode=mode.value,
                effects=[e.to_dict() for e in effects],
            )
        return effects

    def check_return(
        self,
        evidence_id: str,
        *,
        launch_snapshot: str = "",
        issue_id: Optional[str] = None,
    ) -> List[EvidenceEffect]:
        """Check the first return of an action against its launch snapshot.

        "Each round ... checks returns against the action's launch snapshot and
        the current revision; duplicate events retain their original
        provenance and stage." -- Section 3.3.2
        """

        evidence = self.evidence[evidence_id]
        effects: List[EvidenceEffect] = []
        if not self.rules.require_launch_snapshot_check:
            if self.ledger is not None:
                self.ledger.record(
                    "esr.launch_check_removed",
                    actor="ESR",
                    evidence_id=evidence_id,
                    launch_snapshot=launch_snapshot,
                )
            return effects

        if launch_snapshot and evidence.snapshot_id and evidence.snapshot_id != launch_snapshot:
            effects.append(
                self._withdraw(
                    evidence_id,
                    EvidenceState.STALE_EXECUTION,
                    f"return computed on snapshot {evidence.snapshot_id} but launched on {launch_snapshot}",
                )
            )
        target_issue = issue_id or evidence.issue_id
        if target_issue:
            current = self.issue_revision(target_issue)
            if current and evidence.issue_revision and evidence.issue_revision < current:
                effects.append(
                    self._withdraw(
                        evidence_id,
                        EvidenceState.STALE_PREMISE,
                        f"return matches issue revision r{evidence.issue_revision}, current r{current}",
                    )
                )
        return effects

    # -- mode implementations ------------------------------------------
    def _apply_full(self, change: ChangeEvent) -> List[EvidenceEffect]:
        effects: List[EvidenceEffect] = []
        execution_bases = {
            dep_file(p) for p in change.paths
        } | {dep_test(p) for p in change.paths} | {dep_config(p) for p in change.paths}
        if change.snapshot_id:
            execution_bases.add(dep_env("snapshot"))
        premise_bases = {dep_premise(k) for k in change.premise_keys}

        if change.kind in (ChangeKind.CODE, ChangeKind.TEST, ChangeKind.CONFIG, ChangeKind.BUILD):
            for basis in sorted(execution_bases):
                effects.extend(self._withdraw_by_basis(basis, EvidenceState.STALE_EXECUTION, change))
        if change.kind in (ChangeKind.ENVIRONMENT,):
            effects.extend(
                self._withdraw_by_basis(dep_env("python"), EvidenceState.STALE_EXECUTION, change)
            )
        if change.kind in (ChangeKind.SCOPE, ChangeKind.INTERPRETATION, ChangeKind.PLAN):
            for basis in sorted(premise_bases):
                effects.extend(self._withdraw_by_basis(basis, EvidenceState.STALE_PREMISE, change))
            # an approval of the previous scope cannot support the new scope
            effects.extend(self._withdraw_by_purpose(Purpose.SCOPE, EvidenceState.STALE_PREMISE, change))
        if change.kind is ChangeKind.ISSUE_REVISION and change.issue_id:
            effects.extend(self._withdraw_stale_issue_evidence(change.issue_id, change.new_issue_revision))
        return _dedupe_effects(effects)

    def _apply_module_deactivation(self, change: ChangeEvent) -> List[EvidenceEffect]:
        effects: List[EvidenceEffect] = []
        modules = set(change.modules)
        if not modules:
            from .model import module_of

            modules = {module_of(p) for p in change.paths}
        if change.kind in (ChangeKind.SCOPE, ChangeKind.INTERPRETATION, ChangeKind.PLAN):
            # coarse: everything that could depend on the judgment is disabled
            effects.extend(self._withdraw_by_purpose(Purpose.SCOPE, EvidenceState.STALE_PREMISE, change))
            effects.extend(self._withdraw_by_purpose(Purpose.INTERPRETATION, EvidenceState.STALE_PREMISE, change))
            effects.extend(self._withdraw_by_purpose(Purpose.REGRESSION, EvidenceState.STALE_PREMISE, change))
        for module in sorted(modules):
            for eid in sorted(self._by_module.get(module, set())):
                effects.append(
                    self._withdraw(
                        eid,
                        EvidenceState.WITHDRAWN,
                        f"module {module!r} deactivated after {change.kind.value} change; developer must recheck",
                    )
                )
        return _dedupe_effects(effects)

    def _apply_dependency_manual(self, change: ChangeEvent) -> List[EvidenceEffect]:
        """Automated dependency tracking with manual review of prior judgments.

        "Software tracks changes in execution dependencies and flags results for
        retesting; the developer checks whether original behavioral
        requirements or approvals have changed." -- Section 4.4
        """

        effects: List[EvidenceEffect] = []
        execution_kinds = (
            ChangeKind.CODE,
            ChangeKind.TEST,
            ChangeKind.CONFIG,
            ChangeKind.BUILD,
            ChangeKind.ENVIRONMENT,
        )
        if change.kind in execution_kinds:
            effects.extend(self._apply_full(change))

        judgment_kinds = (
            ChangeKind.SCOPE,
            ChangeKind.INTERPRETATION,
            ChangeKind.PLAN,
            ChangeKind.ISSUE_REVISION,
        )
        if change.kind in judgment_kinds:
            affected = self._withdraw_by_purpose(Purpose.SCOPE, EvidenceState.UNVERIFIED, change)
            affected += self._withdraw_by_purpose(Purpose.INTERPRETATION, EvidenceState.UNVERIFIED, change)
            if not affected:
                affected = [
                    self._withdraw(eid, EvidenceState.UNVERIFIED, "manual review of prior judgments required")
                    for eid in sorted(self._current_ids())
                ]
            effects.extend(affected)
            self.register_gap(
                "manual_review",
                "a judgment premise changed; the developer must decide which prior records still apply",
                blocking=False,
            )
        return _dedupe_effects(effects)

    def _apply_manual_updates(self, change: ChangeEvent) -> List[EvidenceEffect]:
        bases = {dep_file(p) for p in change.paths} | {dep_premise(k) for k in change.premise_keys}
        affected: Set[str] = set()
        for basis in bases:
            for link_id in self._by_basis.get(basis, set()):
                link = self.links[link_id]
                affected.add(link.supported)
        if change.kind in (ChangeKind.SCOPE, ChangeKind.INTERPRETATION, ChangeKind.PLAN):
            affected |= set(self._ids_with_purpose(Purpose.SCOPE))
            affected |= set(self._ids_with_purpose(Purpose.INTERPRETATION))
        effects = [
            self._withdraw(
                eid,
                EvidenceState.UNVERIFIED,
                f"{change.kind.value} change; record awaits manual applicability update",
            )
            for eid in sorted(affected)
        ]
        if effects:
            self.register_gap(
                "manual_update",
                "version and dependency information supplied; developer updates each record",
                blocking=False,
            )
        return _dedupe_effects(effects)

    # ==================================================================
    # review of individual records (manual modes and link confirmation)
    # ==================================================================
    def review_evidence(
        self,
        evidence_id: str,
        approved: bool,
        *,
        actor: str = "developer",
        note: str = "",
        approved_links: Sequence[str] = (),
    ) -> Evidence:
        evidence = self.evidence[evidence_id]
        new_state = EvidenceState.CURRENT if approved else EvidenceState.WITHDRAWN
        updated = replace(
            evidence,
            state=new_state,
            invalidated_by="" if approved else (note or "developer rejected the record"),
        )
        self.evidence[evidence_id] = updated
        for link_id in approved_links:
            if link_id in self.links:
                self.approve_link(link_id, actor=actor)
        if self.ledger is not None:
            self.ledger.record(
                "esr.evidence_reviewed",
                actor=actor,
                evidence_id=evidence_id,
                approved=approved,
                note=note,
                state=new_state.value,
            )
        return updated

    # ==================================================================
    # queries: V_t, U_t, support
    # ==================================================================
    def valid_evidence(self) -> FrozenSet[str]:
        """``V_t``: the currently valid evidence set."""

        return frozenset(eid for eid, e in self.evidence.items() if e.state is EvidenceState.CURRENT)

    def unresolved_issues(self) -> Tuple[str, ...]:
        """``U_t``: the unresolved issue set."""

        return tuple(sorted(i.id for i in self.issues.values() if i.open))

    def unresolved_issues_detail(self) -> Tuple[Issue, ...]:
        return tuple(i for i in self.issues.values() if i.open)

    def blocking_gaps(self) -> Tuple[SupportGap, ...]:
        return tuple(g for g in self.gaps.values() if g.blocking)

    def match(self, evidence: Evidence, slot: Slot) -> MatchResult:
        """``Match_t(e, s)`` of Equation (1).

        The evidence must

        * concern the designated target and purpose (cross-target use must have
          been approved),
        * come from a permitted and verifiable source,
        * match the current revision of the issue it concerns,
        * record the same check definition and input assertions for check slots,
        * have been executed on the current state when the purpose requires it,
        * conclude exactly what the slot requires, and
        * have judgment premises that still hold.
        """

        reasons: List[str] = []
        if evidence.state is not EvidenceState.CURRENT:
            reasons.append(f"evidence state is {evidence.state.value}")
        if not evidence.permitted:
            reasons.append("source is not permitted")
        if not evidence.verifiable:
            reasons.append("source is not verifiable")
        if evidence.purpose is not slot.purpose:
            reasons.append(
                f"purpose {evidence.purpose.value} != slot purpose {slot.purpose.value}"
            )
        if evidence.target != slot.target:
            if not (slot.allow_cross_target and evidence.cross_target_approved):
                reasons.append(f"target {evidence.target!r} != slot target {slot.target!r}")

        if slot.issue_id:
            if evidence.issue_id != slot.issue_id:
                reasons.append(f"evidence concerns issue {evidence.issue_id!r}, slot requires {slot.issue_id!r}")
            else:
                current = self.issue_revision(slot.issue_id)
                if current and evidence.issue_revision != current:
                    reasons.append(
                        f"evidence matches issue revision r{evidence.issue_revision}, current r{current}"
                    )

        if slot.kind in CHECK_SLOTS:
            if slot.check_spec is None:
                reasons.append("slot does not specify a check definition")
            elif evidence.check_spec is None:
                reasons.append("evidence does not record a check definition")
            elif not slot.check_spec.equivalent(evidence.check_spec):
                reasons.append("check definition or input assertions differ from the slot")

        if slot.kind in CURRENT_SNAPSHOT_SLOTS and self.rules.check_slot_requires_current_snapshot:
            if evidence.snapshot_id != self.current_snapshot:
                reasons.append(
                    f"check ran on snapshot {evidence.snapshot_id or 'unknown'}, current is "
                    f"{self.current_snapshot or 'unknown'}"
                )

        if evidence.conclusion is not slot.required_conclusion:
            reasons.append(
                f"conclusion {evidence.conclusion.value} != required {slot.required_conclusion.value}"
            )
        if not self._premises_hold(evidence):
            reasons.append("judgment premises no longer hold")

        return MatchResult(ok=not reasons, reasons=tuple(reasons), evidence_id=evidence.id)

    def supports(self, obligation: Obligation) -> ObligationStatus:
        """``V_t |= r``: does some support template of ``r`` match entirely?"""

        valid = [self.evidence[eid] for eid in sorted(self.valid_evidence(), key=lambda i: self.evidence[i].created_seq)]
        templates = [self.templates[tid] for tid in obligation.template_ids if tid in self.templates]
        if not templates:
            return ObligationStatus(
                obligation_id=obligation.id,
                met=False,
                reasons=("obligation has no registered support template",),
            )

        best: Optional[ObligationStatus] = None
        for template in templates:
            missing: List[Slot] = []
            matched: List[str] = []
            reasons: List[str] = []
            for slot in template.slots:
                if not slot.required:
                    continue
                hit = None
                for evidence in reversed(valid):
                    result = self.match(evidence, slot)
                    if result.ok:
                        hit = evidence
                        break
                    if not reasons:
                        reasons.extend(result.reasons)
                if hit is None:
                    missing.append(slot)
                else:
                    matched.append(hit.id)
            if not missing:
                return ObligationStatus(
                    obligation_id=obligation.id,
                    met=True,
                    template_id=template.id,
                    evidence_ids=tuple(matched),
                )
            status = ObligationStatus(
                obligation_id=obligation.id,
                met=False,
                template_id=template.id,
                missing_slots=tuple(missing),
                reasons=tuple(reasons[:4]),
            )
            if best is None or len(status.missing_slots) < len(best.missing_slots):
                best = status
        assert best is not None
        return best

    def supports_all(self, obligations: Sequence[Obligation]) -> Dict[str, ObligationStatus]:
        return {o.id: self.supports(o) for o in obligations}

    def missing_slots(self, obligation: Obligation) -> Tuple[Slot, ...]:
        return self.supports(obligation).missing_slots

    def missing_evidence_gaps(self, obligations: Sequence[Obligation]) -> List[SupportGap]:
        """Identify what evidence is missing for obligations without support."""

        gaps: List[SupportGap] = []
        for obligation in obligations:
            status = self.supports(obligation)
            if status.met:
                continue
            for slot in status.missing_slots:
                gaps.append(
                    SupportGap(
                        id=stable_id("gap", obligation.id, slot.id, "missing"),
                        kind="missing_evidence",
                        description=f"obligation {obligation.id} lacks a {slot.kind.value} for {slot.target}",
                        obligation_id=obligation.id,
                        slot_id=slot.id,
                        blocking=True,
                    )
                )
        return gaps

    # ==================================================================
    # internals
    # ==================================================================
    def _premises_hold(self, evidence: Evidence) -> bool:
        for key, revision in evidence.premises.items():
            if self.premise_revision(key) not in (0, revision):
                return False
        return True

    def _current_ids(self) -> Set[str]:
        return {eid for eid, e in self.evidence.items() if e.state is EvidenceState.CURRENT}

    def _ids_with_purpose(self, purpose: Purpose) -> Set[str]:
        return {eid for eid, e in self.evidence.items() if e.purpose is purpose}

    def _add_link(
        self,
        *,
        basis: str,
        supported: str,
        kind: LinkKind,
        target: str,
        purpose: Purpose,
        issue_revision: int = 0,
        source_location: str = "",
        stage_id: int = 0,
        approved: bool = False,
    ) -> SupportLink:
        link = SupportLink(
            id=stable_id("lnk", basis, supported, kind.value),
            basis=basis,
            supported=supported,
            kind=kind,
            target=target,
            purpose=purpose,
            issue_revision=issue_revision,
            source_location=source_location,
            stage_id=stage_id,
            approved=approved,
        )
        self.links[link.id] = link
        self._by_basis.setdefault(link.basis, set()).add(link.id)
        self._by_supported.setdefault(link.supported, set()).add(link.id)
        return link

    def _links_for_evidence(self, evidence_id: str) -> List[SupportLink]:
        return [self.links[i] for i in sorted(self._by_supported.get(evidence_id, set()))]

    def _withdraw(self, evidence_id: str, state: EvidenceState, reason: str) -> EvidenceEffect:
        evidence = self.evidence[evidence_id]
        old = evidence.state
        if old is state:
            return EvidenceEffect(evidence_id, old, state, reason)
        self.evidence[evidence_id] = replace(evidence, state=state, invalidated_by=reason)
        return EvidenceEffect(evidence_id, old, state, reason)

    def _withdraw_by_basis(
        self,
        basis: str,
        state: EvidenceState,
        change: ChangeEvent,
    ) -> List[EvidenceEffect]:
        effects: List[EvidenceEffect] = []
        for link_id in sorted(self._by_basis.get(basis, set())):
            link = self.links[link_id]
            if link.supported not in self.evidence:
                continue
            effects.append(self._withdraw(link.supported, state, f"{change.description or change.kind.value} ({basis})"))
        return effects

    def _withdraw_by_purpose(self, purpose: Purpose, state: EvidenceState, change: ChangeEvent) -> List[EvidenceEffect]:
        effects: List[EvidenceEffect] = []
        for eid in sorted(self._ids_with_purpose(purpose)):
            effects.append(
                self._withdraw(eid, state, f"{purpose.value} record affected by {change.kind.value}")
            )
        return effects

    def _withdraw_stale_issue_evidence(self, issue_id: str, new_revision: int) -> List[EvidenceEffect]:
        effects: List[EvidenceEffect] = []
        for eid, evidence in self.evidence.items():
            if evidence.issue_id != issue_id:
                continue
            if evidence.issue_revision and evidence.issue_revision < new_revision:
                effects.append(
                    self._withdraw(eid, EvidenceState.STALE_PREMISE, f"issue {issue_id} moved to r{new_revision}")
                )
        return effects


def _normalise_basis(basis: str) -> str:
    if ":" in basis.split("/")[0] and not basis.startswith(("/", ".")):
        prefix = basis.split(":", 1)[0]
        if prefix in {"file", "test", "module", "env", "config", "premise"}:
            return basis
    return dep_file(basis)


def _dedupe_effects(effects: Iterable[EvidenceEffect]) -> List[EvidenceEffect]:
    seen: Set[Tuple[str, EvidenceState]] = set()
    out: List[EvidenceEffect] = []
    for effect in effects:
        key = (effect.evidence_id, effect.new_state)
        if key in seen:
            continue
        seen.add(key)
        out.append(effect)
    return out
