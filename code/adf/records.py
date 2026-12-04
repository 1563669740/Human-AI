"""Final records: what an incoming developer can verify at handover.

RQ4 asks whether "incoming developers can verify the repair history from its
records".  A :class:`FinalRecord` is the uncurated artefact they read: it says
why repair stopped, how the requirements were interpreted, which changes were
confirmed, which version each check targeted, which evidence is still valid,
and which requirements still lack support.

The record is intentionally derived only from the ledger, the evidence graph
and the host snapshots, so it can be rebuilt (and audited) from the trace.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from .esr import EvidenceStateRepresentation
from .host import Host
from .ledger import Ledger
from .model import (
    CheckSpec,
    ConclusionKind,
    ControlLevel,
    Evidence,
    EvidenceKind,
    EvidenceState,
    Obligation,
    ObligationKind,
    Purpose,
    Requirement,
    Slot,
    level_label,
    stable_id,
)

__all__ = [
    "EvidenceRef",
    "CheckRecord",
    "RequirementRecord",
    "FinalRecord",
    "build_final_record",
    "HANDOFF_QUESTIONS",
    "reference_answers",
]


HANDOFF_QUESTIONS: Tuple[str, ...] = (
    "why_stopped",
    "interpretation",
    "confirmed_changes",
    "check_versions",
    "valid_evidence",
    "unsupported_requirements",
)


@dataclass(frozen=True)
class EvidenceRef:
    id: str
    kind: str
    purpose: str
    target: str
    conclusion: str
    stage: int
    actor: str
    state: str
    snapshot_id: str
    detail: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "purpose": self.purpose,
            "target": self.target,
            "conclusion": self.conclusion,
            "stage": self.stage,
            "actor": self.actor,
            "state": self.state,
            "snapshot_id": self.snapshot_id,
            "detail": self.detail,
        }


@dataclass(frozen=True)
class CheckRecord:
    """A check together with the code version it targeted."""

    evidence_id: str
    slot_kind: str
    test_ids: Tuple[str, ...]
    snapshot_id: str
    pass_state: str
    stage: int
    valid_now: bool

    def to_dict(self) -> Dict[str, Any]:
        return {
            "evidence_id": self.evidence_id,
            "slot_kind": self.slot_kind,
            "test_ids": list(self.test_ids),
            "snapshot_id": self.snapshot_id,
            "result": self.pass_state,
            "stage": self.stage,
            "valid_now": self.valid_now,
        }


@dataclass(frozen=True)
class RequirementRecord:
    requirement_id: str
    text: str
    kind: str
    met: bool
    evidence_ids: Tuple[str, ...] = ()
    missing: Tuple[str, ...] = ()
    reasons: Tuple[str, ...] = ()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "requirement_id": self.requirement_id,
            "text": self.text,
            "kind": self.kind,
            "met": self.met,
            "evidence_ids": list(self.evidence_ids),
            "missing": list(self.missing),
            "reasons": list(self.reasons),
        }


@dataclass
class FinalRecord:
    session_id: str
    task_id: str
    status: str
    stop_reason: str
    final_level: int
    interpretation: str
    approved_scope: Tuple[str, ...]
    confirmed_changes: Tuple[str, ...]
    requirements: Tuple[RequirementRecord, ...]
    checks: Tuple[CheckRecord, ...]
    approvals: Tuple[EvidenceRef, ...]
    valid_evidence: Tuple[EvidenceRef, ...]
    unsupported_requirements: Tuple[str, ...]
    snapshots: Dict[str, str] = field(default_factory=dict)
    control_history: Tuple[Dict[str, Any], ...] = ()
    ledger_digest: str = ""
    generated_at: str = ""

    # -- serialisation -----------------------------------------------------
    def to_dict(self) -> Dict[str, Any]:
        return {
            "session_id": self.session_id,
            "task_id": self.task_id,
            "status": self.status,
            "stop_reason": self.stop_reason,
            "final_level": self.final_level,
            "final_level_label": level_label(ControlLevel(self.final_level)),
            "interpretation": self.interpretation,
            "approved_scope": list(self.approved_scope),
            "confirmed_changes": list(self.confirmed_changes),
            "requirements": [r.to_dict() for r in self.requirements],
            "checks": [c.to_dict() for c in self.checks],
            "approvals": [e.to_dict() for e in self.approvals],
            "valid_evidence": [e.to_dict() for e in self.valid_evidence],
            "unsupported_requirements": list(self.unsupported_requirements),
            "snapshots": dict(self.snapshots),
            "control_history": list(self.control_history),
            "ledger_digest": self.ledger_digest,
            "generated_at": self.generated_at,
        }

    def to_json(self, path: str | Path) -> Path:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8")
        return path

    # -- human-readable handover record -----------------------------------
    def render_markdown(self) -> str:
        lines: List[str] = []
        lines.append(f"# Repair record -- {self.task_id}")
        lines.append("")
        lines.append(f"- Session: `{self.session_id}`")
        lines.append(f"- Status: **{self.status}**")
        lines.append(f"- Stopped because: {self.stop_reason}")
        lines.append(f"- Final control level: {level_label(ControlLevel(self.final_level))}")
        lines.append("")
        lines.append("## Interpretation")
        lines.append(self.interpretation or "_(not recorded)_")
        lines.append("")
        lines.append("## Approved scope")
        for path in self.approved_scope:
            lines.append(f"- `{path}`")
        if not self.approved_scope:
            lines.append("_no approved scope recorded_")
        lines.append("")
        lines.append("## Requirements and support")
        lines.append("| Requirement | Kind | Met | Evidence | Missing |")
        lines.append("| --- | --- | --- | --- | --- |")
        for requirement in self.requirements:
            evidence = ", ".join(requirement.evidence_ids) or "-"
            missing = ", ".join(requirement.missing) or "-"
            lines.append(
                f"| {requirement.text[:80]} | {requirement.kind} | "
                f"{'yes' if requirement.met else 'no'} | {evidence} | {missing} |"
            )
        lines.append("")
        lines.append("## Checks and the versions they targeted")
        lines.append("| Check | Version | Result | Still valid |")
        lines.append("| --- | --- | --- | --- |")
        for check in self.checks:
            lines.append(
                f"| {check.slot_kind} (`{check.evidence_id}`) | `{check.snapshot_id}` | "
                f"{check.pass_state} | {'yes' if check.valid_now else 'no'} |"
            )
        if not self.checks:
            lines.append("| _none_ | - | - | - |")
        lines.append("")
        lines.append("## Confirmed changes")
        for change in self.confirmed_changes:
            lines.append(f"- `{change}`")
        if not self.confirmed_changes:
            lines.append("_no confirmed changes_")
        lines.append("")
        lines.append("## Approvals")
        for approval in self.approvals:
            lines.append(f"- {approval.purpose} for `{approval.target}`: {approval.detail or approval.conclusion}")
        if not self.approvals:
            lines.append("_no approvals recorded_")
        lines.append("")
        lines.append("## Unsupported requirements")
        for requirement in self.unsupported_requirements:
            lines.append(f"- {requirement}")
        if not self.unsupported_requirements:
            lines.append("_none: every visible requirement has support_")
        lines.append("")
        lines.append(f"_Trace digest: `{self.ledger_digest}`_")
        return "\n".join(lines)


# ---------------------------------------------------------------------------
# construction
# ---------------------------------------------------------------------------
def build_final_record(
    *,
    session_id: str,
    task_id: str,
    status: str,
    stop_reason: str,
    level: ControlLevel,
    interpretation: str,
    scope_paths: Sequence[str],
    confirmed_paths: Sequence[str],
    esr: EvidenceStateRepresentation,
    obligations: Sequence[Obligation],
    requirements: Sequence[Requirement],
    ledger: Optional[Ledger] = None,
    host: Optional[Host] = None,
    control_history: Sequence[Dict[str, Any]] = (),
) -> FinalRecord:
    """Assemble the handover record from the live framework state."""

    refs = {eid: _ref(evidence) for eid, evidence in esr.evidence.items()}
    valid = [refs[eid] for eid in sorted(esr.valid_evidence()) if eid in refs]
    approvals = [
        ref
        for ref in refs.values()
        if ref.purpose == Purpose.SCOPE.value and ref.conclusion == ConclusionKind.AFFIRMED.value
    ]
    checks: List[CheckRecord] = []
    for eid in sorted(esr.valid_evidence()):
        evidence = esr.evidence[eid]
        if evidence.check_spec is None:
            continue
        checks.append(
            CheckRecord(
                evidence_id=eid,
                slot_kind=evidence.check_spec.kind.value,
                test_ids=tuple(evidence.check_spec.test_ids),
                snapshot_id=evidence.snapshot_id,
                pass_state=evidence.conclusion.value,
                stage=evidence.stage_id,
                valid_now=evidence.state is EvidenceState.CURRENT,
            )
        )
    requirement_records: List[RequirementRecord] = []
    unsupported: List[str] = []
    by_obligation = {o.id: o for o in obligations}
    for requirement in requirements:
        work_unit_ids = {stable_id("wu", behavior_id) for behavior_id in requirement.behavior_ids}
        related = [
            obligation
            for obligation in obligations
            if obligation.kind in (ObligationKind.TARGETED, ObligationKind.REGRESSION)
            and (not work_unit_ids or obligation.work_unit_id in work_unit_ids)
        ]
        matched = [by_obligation[o.id] for o in related if o.id in by_obligation]
        statuses = [(o, esr.supports(o)) for o in matched]
        met = bool(statuses) and all(obligation_status.met for _, obligation_status in statuses)
        evidence_ids: List[str] = []
        missing: List[str] = []
        reasons: List[str] = []
        for obligation, obligation_status in statuses:
            evidence_ids.extend(obligation_status.evidence_ids)
            for slot in obligation_status.missing_slots:
                missing.append(f"{slot.kind.value}:{slot.target}")
                reasons.extend(obligation_status.reasons[:2])
        record = RequirementRecord(
            requirement_id=requirement.id,
            text=requirement.text,
            kind="regression" if requirement.regression else "targeted",
            met=met,
            evidence_ids=tuple(dict.fromkeys(evidence_ids)),
            missing=tuple(missing),
            reasons=tuple(dict.fromkeys(reasons)),
        )
        requirement_records.append(record)
        if not met:
            unsupported.append(requirement.text)

    snapshots = {}
    if host is not None:
        snapshots = {"current": host.snapshot_id}
        for index, (snapshot, diff) in enumerate(host.applied):
            for path in diff.paths:
                snapshots[f"{snapshot}:{path}"] = path
    return FinalRecord(
        session_id=session_id,
        task_id=task_id,
        status=status,
        stop_reason=stop_reason,
        final_level=int(level),
        interpretation=interpretation,
        approved_scope=tuple(scope_paths),
        confirmed_changes=tuple(confirmed_paths),
        requirements=tuple(requirement_records),
        checks=tuple(checks),
        approvals=tuple(approvals),
        valid_evidence=tuple(valid),
        unsupported_requirements=tuple(unsupported),
        snapshots=snapshots,
        control_history=tuple(control_history),
        ledger_digest=ledger.digest() if ledger else "",
        generated_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
    )


def _ref(evidence: Evidence) -> EvidenceRef:
    return EvidenceRef(
        id=evidence.id,
        kind=evidence.kind.value,
        purpose=evidence.purpose.value,
        target=evidence.target,
        conclusion=evidence.conclusion.value,
        stage=evidence.stage_id,
        actor=evidence.actor,
        state=evidence.state.value,
        snapshot_id=evidence.snapshot_id,
        detail=evidence.detail[:400],
    )


# ---------------------------------------------------------------------------
# reference answers for the timed handoff check (RQ4)
# ---------------------------------------------------------------------------
def reference_answers(record: FinalRecord) -> Dict[str, Any]:
    """The facts a checker must recover from the record."""

    return {
        "why_stopped": record.stop_reason,
        "interpretation": record.interpretation,
        "confirmed_changes": sorted(record.confirmed_changes),
        "check_versions": {c.evidence_id: c.snapshot_id for c in record.checks},
        "valid_evidence": sorted(e.id for e in record.valid_evidence),
        "unsupported_requirements": sorted(record.unsupported_requirements),
    }
