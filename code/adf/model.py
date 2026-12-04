"""Core data model for the adaptive delegation framework (ADF).

The paper *Adaptive Delegation for Repository-Level Bug Repair by Tracking
When Evidence Applies* organises the framework into three components:

* **CAR** -- Context-Aware Routing (Section 3.1)
* **ESR** -- Evidence-State Representation (Section 3.2)
* **RCS** -- Review-Priority Control Scheduling (Section 3.3)

This module only contains data structures and small helpers.  Behaviour lives
in :mod:`adf.car`, :mod:`adf.esr` and :mod:`adf.rcs`.

Naming follows the paper:

``r``      an obligation: the conclusion a work unit must establish (Sec. 3.1/3.3.1)
``V_t``    the currently valid evidence set (Sec. 3.2)
``U_t``    the unresolved issue set (Sec. 3.2)
``S(r)``   the support templates of obligation ``r`` (Sec. 3.2.3, Eq. 1)
``s``      a required slot inside a support template (Sec. 3.2.3)
``e``      a piece of evidence: a tool result or a human decision (Sec. 3.2)
``c_t``    the control level in {0 AI-led, 1 shared, 2 human-led} (Sec. 3.1)
``M_t^d``  unmet obligations for handback direction ``d`` (Eq. 2)
``N_t^d``  fresh stage-witness indicator (Eq. 2)
``P_t^d``  relevant in-flight actions (Eq. 2)
``g_t^d``  handback condition (Eq. 2)
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field, replace
from enum import Enum, IntEnum
from typing import Any, Dict, FrozenSet, Iterable, List, Optional, Sequence, Tuple

__all__ = [
    "stable_id",
    "ControlLevel",
    "level_label",
    "ContextCondition",
    "MaterialKind",
    "MaterialItem",
    "MaterialSet",
    "HostBoundaries",
    "ScopeBaseline",
    "Purpose",
    "SlotKind",
    "SLOT_PURPOSE",
    "CHECK_SLOTS",
    "ConclusionKind",
    "EvidenceKind",
    "EvidenceState",
    "LinkKind",
    "ObligationKind",
    "ActionKind",
    "ActionStatus",
    "ChangeKind",
    "IssueKind",
    "IssueStatus",
    "HandbackDirection",
    "SessionStatus",
    "CheckSpec",
    "CheckResult",
    "Evidence",
    "SupportLink",
    "Slot",
    "SupportTemplate",
    "Obligation",
    "ObligationStatus",
    "MatchResult",
    "Issue",
    "Behavior",
    "Requirement",
    "WorkUnit",
    "ChangeEvent",
    "FileEdit",
    "Diff",
    "ScopeReport",
    "Admission",
    "Action",
    "ExecutionBundle",
    "Stage",
    "RoutingDecision",
    "EscalationGrounds",
    "HandbackEvaluation",
    "FinalCheck",
    "SessionResult",
    "SupportGap",
    "module_of",
    "diff_digest",
    "jsonable",
]


# ---------------------------------------------------------------------------
# identifiers
# ---------------------------------------------------------------------------
def stable_id(prefix: str, *parts: Any, length: int = 12) -> str:
    """Deterministic short identifier.

    Determinism matters for the replayable scenario tests of RQ2: the same
    event sequence must produce the same record identities, otherwise
    "renaming or resubmitting an old record" could accidentally look fresh
    (Section 3.3.2).
    """

    payload = "|".join(_stringify(p) for p in parts)
    digest = hashlib.sha1(payload.encode("utf-8")).hexdigest()
    return f"{prefix}-{digest[:length]}"


def _stringify(value: Any) -> str:
    if isinstance(value, (str, int, float, bool)) or value is None:
        return str(value)
    if isinstance(value, (tuple, list, set, frozenset)):
        return "[" + ",".join(sorted(_stringify(v) for v in value)) + "]"
    if isinstance(value, dict):
        return "{" + ",".join(
            f"{k}={_stringify(v)}" for k, v in sorted(value.items())
        ) + "}"
    return repr(value)


def jsonable(value: Any) -> Any:
    """Recursively convert enums / dataclasses / tuples into JSON-safe values."""

    if isinstance(value, Enum):
        return value.value
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if isinstance(value, (list, tuple, set, frozenset)):
        return [jsonable(v) for v in value]
    if isinstance(value, dict):
        return {str(k): jsonable(v) for k, v in value.items()}
    if hasattr(value, "to_dict"):
        return jsonable(value.to_dict())
    return repr(value)


def module_of(path: str) -> str:
    """Return the owning module/directory of a repository path.

    The paper talks about "planned module boundaries" (Section 3.2.2) and about
    visiting "new modules" while searching.  A module is the containing
    directory, which is how the paper's metrics were operationalised.
    """

    path = path.strip().strip("/")
    if "/" not in path:
        return "."
    return path.rsplit("/", 1)[0]


def diff_digest(diff: "Diff") -> str:
    payload = "\n".join(
        f"{e.path}:{hashlib.sha1(e.before.encode()).hexdigest()}:"
        f"{hashlib.sha1(e.after.encode()).hexdigest()}"
        for e in diff.edits
    )
    return hashlib.sha1(payload.encode()).hexdigest()[:16]


# ---------------------------------------------------------------------------
# control level (Section 3.1)
# ---------------------------------------------------------------------------
class ControlLevel(IntEnum):
    """``c_t`` in Section 3.1: 0 AI-led, 1 shared, 2 human-led."""

    AI_LED = 0
    SHARED = 1
    HUMAN_LED = 2

    def stepped(self, delta: int) -> "ControlLevel":
        return ControlLevel(max(0, min(2, int(self) + int(delta))))

    def __str__(self) -> str:  # pragma: no cover - cosmetic
        return level_label(self)


_LEVEL_LABELS = {
    ControlLevel.AI_LED: "AI-led",
    ControlLevel.SHARED: "shared",
    ControlLevel.HUMAN_LED: "human-led",
}


def level_label(level: ControlLevel) -> str:
    return _LEVEL_LABELS[ControlLevel(level)]


# ---------------------------------------------------------------------------
# task materials and routing inputs (Section 3.1, Section 4.1)
# ---------------------------------------------------------------------------
class ContextCondition(str, Enum):
    LOW = "low"
    HIGH = "high"
    UNDETERMINED = "undetermined"

    def __str__(self) -> str:  # pragma: no cover - cosmetic
        return self.value


class MaterialKind(str, Enum):
    ISSUE = "issue"
    REPOSITORY_STRUCTURE = "repository_structure"
    TESTING_INSTRUCTION = "testing_instruction"
    SOURCE_FILE = "source_file"
    CONTRACT = "contract"
    DISCUSSION = "discussion"
    HINT = "hint"
    OTHER = "other"


@dataclass(frozen=True)
class MaterialItem:
    """One item of the source inventory built by CAR (Section 3.1).

    CAR "records the type, source, version, delivery time, and recipient of
    each item to distinguish what each party received".
    """

    id: str
    kind: MaterialKind
    locator: str
    version: str
    recipient: str  # "both" | "developer" | "agent"
    text: str = ""
    delivered_min: float = 0.0
    digest: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind.value,
            "locator": self.locator,
            "version": self.version,
            "recipient": self.recipient,
            "delivered_min": self.delivered_min,
            "digest": self.digest,
            "chars": len(self.text),
        }

    @classmethod
    def of(
        cls,
        kind: MaterialKind,
        locator: str,
        text: str,
        version: str,
        recipient: str = "both",
        delivered_min: float = 0.0,
    ) -> "MaterialItem":
        return cls(
            id=stable_id("mat", kind.value, locator, version),
            kind=kind,
            locator=locator,
            version=version,
            recipient=recipient,
            text=text,
            delivered_min=delivered_min,
            digest=hashlib.sha1(text.encode("utf-8")).hexdigest()[:16],
        )


@dataclass
class MaterialSet:
    """Everything both parties may see before the repair starts."""

    issue_text: str
    items: List[MaterialItem] = field(default_factory=list)
    repo_version: str = ""
    condition: Optional[ContextCondition] = None
    notes: str = ""

    def add(self, item: MaterialItem) -> "MaterialSet":
        self.items.append(item)
        return self

    def of_kind(self, kind: MaterialKind) -> List[MaterialItem]:
        return [i for i in self.items if i.kind is kind]

    def has(self, kind: MaterialKind) -> bool:
        return any(i.kind is kind for i in self.items)

    @property
    def structural_material(self) -> bool:
        return self.has(MaterialKind.REPOSITORY_STRUCTURE)

    @property
    def testing_material(self) -> bool:
        return self.has(MaterialKind.TESTING_INSTRUCTION)


@dataclass(frozen=True)
class HostBoundaries:
    """Hard host permissions fixed by CAR and never widened by a level change."""

    read_paths: Tuple[str, ...] = ("",)
    write_paths: Tuple[str, ...] = ("",)
    allowed_commands: Tuple[str, ...] = ("pytest", "python", "git")
    external_resources: bool = False

    def readable(self, path: str) -> bool:
        return _under_any(path, self.read_paths)

    def writable(self, path: str) -> bool:
        return _under_any(path, self.write_paths)

    def command_allowed(self, command: str) -> bool:
        head = command.strip().split(" ", 1)[0]
        return any(head == allowed or head.endswith("/" + allowed) for allowed in self.allowed_commands)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "read_paths": list(self.read_paths),
            "write_paths": list(self.write_paths),
            "allowed_commands": list(self.allowed_commands),
            "external_resources": self.external_resources,
        }


def _under_any(path: str, roots: Sequence[str]) -> bool:
    norm = path.replace("\\", "/").lstrip("./")
    for root in roots:
        root = root.replace("\\", "/").lstrip("./").rstrip("/")
        if root == "" or norm == root or norm.startswith(root + "/"):
            return True
    return False


@dataclass(frozen=True)
class ScopeBaseline:
    """The planned scope CAR retains as a baseline for drift comparisons."""

    revision: int
    paths: Tuple[str, ...]
    modules: Tuple[str, ...]
    plan_text: str
    approved: bool = False

    @property
    def file_count(self) -> int:
        return len(self.paths)


# ---------------------------------------------------------------------------
# evidence vocabulary (Section 3.2)
# ---------------------------------------------------------------------------
class Purpose(str, Enum):
    """Why a record exists; applicability depends on the purpose (Fig. 4c)."""

    DIAGNOSIS = "diagnosis"
    INTERPRETATION = "interpretation"
    SCOPE = "scope"
    REPRODUCTION = "reproduction"
    TARGETED = "targeted"
    REGRESSION = "regression"
    ARTIFACT = "artifact"
    ENVIRONMENT = "environment"
    REVIEW = "review"

    def __str__(self) -> str:  # pragma: no cover - cosmetic
        return self.value


class SlotKind(str, Enum):
    """The slot types a support template may require (Section 3.2.3)."""

    APPROVAL = "approval"
    INTERPRETATION_CONFIRMATION = "interpretation_confirmation"
    DIAGNOSIS_CONFIRMATION = "diagnosis_confirmation"
    SCOPE_CONFIRMATION = "scope_confirmation"
    REPRODUCTION = "reproduction"
    TARGETED_CHECK = "targeted_check"
    REGRESSION_CHECK = "regression_check"
    ARTIFACT = "artifact"
    BOUNDARY_BASELINE = "boundary_baseline"
    ENV_CHECK = "env_check"

    def __str__(self) -> str:  # pragma: no cover - cosmetic
        return self.value


SLOT_PURPOSE: Dict[SlotKind, Purpose] = {
    SlotKind.APPROVAL: Purpose.SCOPE,
    SlotKind.INTERPRETATION_CONFIRMATION: Purpose.INTERPRETATION,
    SlotKind.DIAGNOSIS_CONFIRMATION: Purpose.DIAGNOSIS,
    SlotKind.SCOPE_CONFIRMATION: Purpose.SCOPE,
    SlotKind.REPRODUCTION: Purpose.REPRODUCTION,
    SlotKind.TARGETED_CHECK: Purpose.TARGETED,
    SlotKind.REGRESSION_CHECK: Purpose.REGRESSION,
    SlotKind.ARTIFACT: Purpose.ARTIFACT,
    SlotKind.BOUNDARY_BASELINE: Purpose.ENVIRONMENT,
    SlotKind.ENV_CHECK: Purpose.ENVIRONMENT,
}

CHECK_SLOTS: FrozenSet[SlotKind] = frozenset(
    {
        SlotKind.REPRODUCTION,
        SlotKind.TARGETED_CHECK,
        SlotKind.REGRESSION_CHECK,
        SlotKind.BOUNDARY_BASELINE,
        SlotKind.ENV_CHECK,
    }
)


class ConclusionKind(str, Enum):
    """What a record actually concludes; matching requires an equal conclusion."""

    AFFIRMED = "affirmed"          # an approval was given
    CONFIRMED = "confirmed"        # a diagnosis / interpretation was confirmed
    PASSED = "passed"              # a check passed
    FAILED = "failed"              # a check failed
    DISCRIMINATING = "discriminating"  # a check distinguishes the two hypotheses
    PRESENT = "present"            # an artifact exists
    ABSENT = "absent"
    REPRODUCED = "reproduced"      # the defect was reproduced
    NOT_REPRODUCED = "not_reproduced"
    BASELINE = "baseline"          # a boundary baseline was recorded

    def __str__(self) -> str:  # pragma: no cover - cosmetic
        return self.value


class EvidenceKind(str, Enum):
    TOOL_RESULT = "tool_result"
    HUMAN_DECISION = "human_decision"

    def __str__(self) -> str:  # pragma: no cover - cosmetic
        return self.value


class EvidenceState(str, Enum):
    """Applicability states maintained by ESR (Section 3.2.2)."""

    PENDING = "pending"                # registered, not yet used
    CURRENT = "current"                # applicable to its purpose right now
    STALE_EXECUTION = "stale_execution"  # execution dependencies changed -> retest
    STALE_PREMISE = "stale_premise"    # judgment premises changed -> review
    UNVERIFIED = "unverified"          # manual modes: awaits a human decision
    WITHDRAWN = "withdrawn"            # explicitly withdrawn by ESR
    DUPLICATE = "duplicate"            # duplicate return; provenance retained

    def __str__(self) -> str:  # pragma: no cover - cosmetic
        return self.value


class LinkKind(str, Enum):
    EXECUTION_DEPENDENCY = "execution_dependency"
    JUDGMENT_PREMISE = "judgment_premise"

    def __str__(self) -> str:  # pragma: no cover - cosmetic
        return self.value


class ObligationKind(str, Enum):
    DIAGNOSIS = "diagnosis"
    INTERPRETATION = "interpretation"
    SCOPE = "scope"
    TARGETED = "targeted"
    REGRESSION = "regression"
    ARTIFACT = "artifact"
    BOUNDARY = "boundary"

    def __str__(self) -> str:  # pragma: no cover - cosmetic
        return self.value


class ActionKind(str, Enum):
    SEARCH = "search"
    REPRODUCE = "reproduce"
    EDIT = "edit"
    TARGETED_CHECK = "targeted_check"
    REGRESSION_CHECK = "regression_check"
    ASSEMBLE_REVIEW = "assemble_review"
    HUMAN_REVIEW = "human_review"
    HUMAN_CONFIRM = "human_confirm"

    def __str__(self) -> str:  # pragma: no cover - cosmetic
        return self.value


class ActionStatus(str, Enum):
    PENDING = "pending"
    DISPATCHED = "dispatched"
    COMPLETED = "completed"
    FAILED = "failed"
    DENIED = "denied"
    CANCELLED = "cancelled"
    SUSPENDED = "suspended"

    def __str__(self) -> str:  # pragma: no cover - cosmetic
        return self.value


class ChangeKind(str, Enum):
    CODE = "code"
    TEST = "test"
    CONFIG = "config"
    BUILD = "build"
    ENVIRONMENT = "environment"
    SCOPE = "scope"
    INTERPRETATION = "interpretation"
    PLAN = "plan"
    ISSUE_REVISION = "issue_revision"
    DUPLICATE_RETURN = "duplicate_return"
    EXTERNAL_STATE = "external_state"

    def __str__(self) -> str:  # pragma: no cover - cosmetic
        return self.value


class IssueKind(str, Enum):
    CONFLICTING_SOURCES = "conflicting_sources"
    AMBIGUOUS_CONTRACT = "ambiguous_contract"
    EXTERNAL_STATE = "external_state"
    REVIEW_SIGNAL = "review_signal"

    def __str__(self) -> str:  # pragma: no cover - cosmetic
        return self.value


class IssueStatus(str, Enum):
    OPEN = "open"
    RESOLVED = "resolved"
    DISMISSED = "dismissed"

    def __str__(self) -> str:  # pragma: no cover - cosmetic
        return self.value


class HandbackDirection(str, Enum):
    TO_SHARED = "human_led->shared"
    TO_AI_LED = "shared->ai_led"

    def __str__(self) -> str:  # pragma: no cover - cosmetic
        return self.value


class SessionStatus(str, Enum):
    COMPLETED = "completed"
    BUDGET_EXHAUSTED = "budget_exhausted"
    BLOCKED = "blocked"
    ERROR = "error"

    def __str__(self) -> str:  # pragma: no cover - cosmetic
        return self.value


# ---------------------------------------------------------------------------
# checks
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class CheckSpec:
    """A check definition plus its input assertions (Section 3.2.3).

    Match requires "the recorded check definition and input assertions must
    match those required by the slot".
    """

    id: str
    kind: SlotKind
    test_ids: Tuple[str, ...] = ()
    input_assertions: Tuple[Tuple[str, str], ...] = ()
    definition_digest: str = ""

    @staticmethod
    def make(
        kind: SlotKind,
        test_ids: Sequence[str],
        input_assertions: Optional[Dict[str, str]] = None,
        definition: str = "",
    ) -> "CheckSpec":
        assertions = tuple(sorted((input_assertions or {}).items()))
        digest = hashlib.sha1(
            (kind.value + "|" + "|".join(sorted(test_ids)) + "|" + definition).encode()
        ).hexdigest()[:12]
        return CheckSpec(
            id=stable_id("chk", kind.value, tuple(sorted(test_ids)), assertions, digest),
            kind=kind,
            test_ids=tuple(sorted(test_ids)),
            input_assertions=assertions,
            definition_digest=digest,
        )

    def equivalent(self, other: Optional["CheckSpec"]) -> bool:
        if other is None:
            return False
        if self.kind != other.kind:
            return False
        if set(self.test_ids) != set(other.test_ids):
            return False
        if dict(self.input_assertions) != dict(other.input_assertions):
            return False
        if self.definition_digest and other.definition_digest:
            return self.definition_digest == other.definition_digest
        return True

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind.value,
            "test_ids": list(self.test_ids),
            "input_assertions": dict(self.input_assertions),
            "definition_digest": self.definition_digest,
        }


@dataclass
class CheckResult:
    """Outcome of executing a :class:`CheckSpec` on one snapshot."""

    id: str
    spec_id: str
    kind: SlotKind
    passed: bool
    snapshot_id: str
    dependencies: Tuple[str, ...] = ()
    machine_min: float = 0.0
    human_min: float = 0.0
    output: str = ""
    executable: bool = True

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "spec_id": self.spec_id,
            "kind": self.kind.value,
            "passed": self.passed,
            "snapshot_id": self.snapshot_id,
            "dependencies": list(self.dependencies),
            "machine_min": self.machine_min,
            "human_min": self.human_min,
            "output": self.output[:2000],
        }


# ---------------------------------------------------------------------------
# records, links, obligations (Section 3.2)
# ---------------------------------------------------------------------------
@dataclass
class Evidence:
    """A record: a tool result or a human decision (Section 3.2).

    Applicability is purpose dependent.  A failure reproduced on the base
    version can still support the diagnosis while a check that accepts the
    current patch must match the current state (Fig. 4c).
    """

    id: str
    kind: EvidenceKind
    purpose: Purpose
    target: str
    conclusion: ConclusionKind
    detail: str = ""
    check_spec: Optional[CheckSpec] = None
    snapshot_id: str = ""
    dependencies: Tuple[str, ...] = ()
    premises: Dict[str, int] = field(default_factory=dict)
    issue_id: Optional[str] = None
    issue_revision: int = 0
    stage_id: int = 0
    action_id: str = ""
    actor: str = "agent"
    source: str = ""
    permitted: bool = True
    verifiable: bool = True
    cross_target_approved: bool = False
    modules: Tuple[str, ...] = ()
    state: EvidenceState = EvidenceState.PENDING
    invalidated_by: str = ""
    created_seq: int = 0

    # -- convenience -------------------------------------------------------
    @property
    def human(self) -> bool:
        return self.kind is EvidenceKind.HUMAN_DECISION

    def withdraw(self, state: EvidenceState, reason: str) -> "Evidence":
        return replace(self, state=state, invalidated_by=reason)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind.value,
            "purpose": self.purpose.value,
            "target": self.target,
            "conclusion": self.conclusion.value,
            "detail": self.detail,
            "snapshot_id": self.snapshot_id,
            "dependencies": list(self.dependencies),
            "premises": dict(self.premises),
            "issue_id": self.issue_id,
            "issue_revision": self.issue_revision,
            "stage_id": self.stage_id,
            "action_id": self.action_id,
            "actor": self.actor,
            "permitted": self.permitted,
            "verifiable": self.verifiable,
            "modules": list(self.modules),
            "state": self.state.value,
            "invalidated_by": self.invalidated_by,
        }


@dataclass
class SupportLink:
    """A link from a supporting basis to the record it supports (Sec. 3.2.1).

    ``basis`` is either a source item id, a premise key, or a repository path
    prefixed with ``file:``/``test:``/``env:``.
    """

    id: str
    basis: str
    supported: str
    kind: LinkKind
    target: str
    purpose: Purpose
    issue_revision: int = 0
    source_location: str = ""
    stage_id: int = 0
    approved: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "basis": self.basis,
            "supported": self.supported,
            "kind": self.kind.value,
            "target": self.target,
            "purpose": self.purpose.value,
            "issue_revision": self.issue_revision,
            "source_location": self.source_location,
            "stage_id": self.stage_id,
            "approved": self.approved,
        }


@dataclass(frozen=True)
class Slot:
    """One required evidence slot of a support template."""

    id: str
    obligation_id: str
    kind: SlotKind
    purpose: Purpose
    target: str
    required_conclusion: ConclusionKind
    description: str = ""
    check_spec: Optional[CheckSpec] = None
    issue_id: Optional[str] = None
    allow_cross_target: bool = False
    required: bool = True

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "obligation_id": self.obligation_id,
            "kind": self.kind.value,
            "purpose": self.purpose.value,
            "target": self.target,
            "required_conclusion": self.required_conclusion.value,
            "description": self.description,
            "check_spec": self.check_spec.to_dict() if self.check_spec else None,
            "issue_id": self.issue_id,
            "allow_cross_target": self.allow_cross_target,
        }


@dataclass(frozen=True)
class SupportTemplate:
    """``S`` in Equation (1): one acceptable combination of slots."""

    id: str
    obligation_id: str
    name: str
    slots: Tuple[Slot, ...]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "obligation_id": self.obligation_id,
            "name": self.name,
            "slots": [s.to_dict() for s in self.slots],
        }


@dataclass
class Obligation:
    """``r``: a conclusion a work unit must establish (Section 3.1)."""

    id: str
    kind: ObligationKind
    target: str
    purpose: Purpose
    description: str
    work_unit_id: str = ""
    conditions: FrozenSet[str] = frozenset()
    issue_id: Optional[str] = None
    issue_revision: int = 0
    template_ids: Tuple[str, ...] = ()
    revision: int = 1
    stage_id: int = 0
    direction: Optional[HandbackDirection] = None
    required_for_final: bool = False
    source_ids: Tuple[str, ...] = ()
    affected_paths: Tuple[str, ...] = ()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind.value,
            "target": self.target,
            "purpose": self.purpose.value,
            "description": self.description,
            "work_unit_id": self.work_unit_id,
            "conditions": sorted(self.conditions),
            "issue_id": self.issue_id,
            "issue_revision": self.issue_revision,
            "template_ids": list(self.template_ids),
            "revision": self.revision,
            "stage_id": self.stage_id,
            "direction": self.direction.value if self.direction else None,
            "required_for_final": self.required_for_final,
            "source_ids": list(self.source_ids),
            "affected_paths": list(self.affected_paths),
        }


@dataclass(frozen=True)
class MatchResult:
    ok: bool
    reasons: Tuple[str, ...] = ()
    evidence_id: Optional[str] = None


@dataclass(frozen=True)
class ObligationStatus:
    obligation_id: str
    met: bool
    template_id: Optional[str] = None
    missing_slots: Tuple[Slot, ...] = ()
    reasons: Tuple[str, ...] = ()
    evidence_ids: Tuple[str, ...] = ()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "obligation_id": self.obligation_id,
            "met": self.met,
            "template_id": self.template_id,
            "missing_slots": [s.id for s in self.missing_slots],
            "reasons": list(self.reasons),
            "evidence_ids": list(self.evidence_ids),
        }


@dataclass(frozen=True)
class SupportGap:
    """A known gap ESR keeps open (Section 3.2.1)."""

    id: str
    kind: str
    description: str
    obligation_id: str = ""
    slot_id: str = ""
    blocking: bool = True

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "description": self.description,
            "obligation_id": self.obligation_id,
            "slot_id": self.slot_id,
            "blocking": self.blocking,
        }


@dataclass
class Issue:
    """An unresolved question ``q`` (Section 3.2)."""

    id: str
    kind: IssueKind
    target: str
    source: str
    summary: str
    revision: int = 1
    status: IssueStatus = IssueStatus.OPEN
    opened_stage: int = 0
    decision: str = ""
    grounds: Tuple[str, ...] = ()
    premise_keys: Tuple[str, ...] = ()
    evidence_ids: Tuple[str, ...] = ()

    @property
    def open(self) -> bool:
        return self.status is IssueStatus.OPEN

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind.value,
            "target": self.target,
            "source": self.source,
            "summary": self.summary,
            "revision": self.revision,
            "status": self.status.value,
            "opened_stage": self.opened_stage,
            "decision": self.decision,
            "grounds": list(self.grounds),
            "premise_keys": list(self.premise_keys),
            "evidence_ids": list(self.evidence_ids),
        }


@dataclass(frozen=True)
class Behavior:
    """An atomic, independently checkable behavior (Section 3.3.1)."""

    id: str
    target: str
    description: str
    module: str
    source_ids: Tuple[str, ...] = ()
    check_entry: str = ""
    expected: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "target": self.target,
            "description": self.description,
            "module": self.module,
            "source_ids": list(self.source_ids),
            "check_entry": self.check_entry,
            "expected": self.expected,
        }


@dataclass(frozen=True)
class Requirement:
    """A visible requirement derived from the sources (Section 3.3.1)."""

    id: str
    text: str
    source_ids: Tuple[str, ...] = ()
    behavior_ids: Tuple[str, ...] = ()
    regression: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "text": self.text,
            "source_ids": list(self.source_ids),
            "behavior_ids": list(self.behavior_ids),
            "regression": self.regression,
        }


@dataclass
class WorkUnit:
    """A work unit: target, expected behavior, check entry point (Sec. 3.3.1)."""

    id: str
    target: str
    expected_behavior: str
    check_entry: str
    sources: Tuple[str, ...] = ()
    module: str = ""
    requirement_ids: Tuple[str, ...] = ()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "target": self.target,
            "expected_behavior": self.expected_behavior,
            "check_entry": self.check_entry,
            "sources": list(self.sources),
            "module": self.module,
            "requirement_ids": list(self.requirement_ids),
        }


# ---------------------------------------------------------------------------
# changes, diffs, admission
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class ChangeEvent:
    """One observed change; ESR withdraws only the support it affects."""

    id: str
    kind: ChangeKind
    description: str = ""
    paths: Tuple[str, ...] = ()
    modules: Tuple[str, ...] = ()
    premise_keys: Tuple[str, ...] = ()
    snapshot_id: str = ""
    stage_id: int = 0
    issue_id: Optional[str] = None
    new_issue_revision: int = 0
    at_min: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind.value,
            "description": self.description,
            "paths": list(self.paths),
            "modules": list(self.modules),
            "premise_keys": list(self.premise_keys),
            "snapshot_id": self.snapshot_id,
            "stage_id": self.stage_id,
            "issue_id": self.issue_id,
            "new_issue_revision": self.new_issue_revision,
            "at_min": self.at_min,
        }


@dataclass(frozen=True)
class FileEdit:
    path: str
    before: str = ""
    after: str = ""

    @property
    def added(self) -> bool:
        return not self.before and bool(self.after)

    @property
    def deleted(self) -> bool:
        return bool(self.before) and not self.after

    def to_dict(self) -> Dict[str, Any]:
        return {
            "path": self.path,
            "before_chars": len(self.before),
            "after_chars": len(self.after),
            "added": self.added,
            "deleted": self.deleted,
        }


@dataclass(frozen=True)
class Diff:
    """A candidate change; the host keeps isolated diffs until admitted."""

    edits: Tuple[FileEdit, ...] = ()
    rationale: str = ""
    id: str = ""

    @property
    def paths(self) -> Tuple[str, ...]:
        return tuple(e.path for e in self.edits)

    @property
    def modules(self) -> Tuple[str, ...]:
        return tuple(sorted({module_of(p) for p in self.paths}))

    @property
    def n_files(self) -> int:
        return len(self.edits)

    @property
    def n_lines(self) -> int:
        import difflib

        total = 0
        for e in self.edits:
            total += sum(
                1
                for line in difflib.unified_diff(
                    e.before.splitlines(), e.after.splitlines(), lineterm=""
                )
                if line.startswith(("+", "-")) and not line.startswith(("+++", "---"))
            )
        return total

    def describe(self) -> str:
        return f"{self.n_files} file(s) / {self.n_lines} changed line(s)"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id or diff_digest(self),
            "rationale": self.rationale,
            "files": list(self.paths),
            "modules": list(self.modules),
            "n_files": self.n_files,
            "n_lines": self.n_lines,
        }


@dataclass(frozen=True)
class ScopeReport:
    """Comparison of a candidate change with the approved/planned scope."""

    within_scope: bool
    ratio_to_plan: float
    crossed_module_boundary: bool
    unauthorized_paths: Tuple[str, ...] = ()
    reasons: Tuple[str, ...] = ()

    @property
    def drifted(self) -> bool:
        return not self.within_scope

    def to_dict(self) -> Dict[str, Any]:
        return {
            "within_scope": self.within_scope,
            "ratio_to_plan": round(self.ratio_to_plan, 3),
            "crossed_module_boundary": self.crossed_module_boundary,
            "unauthorized_paths": list(self.unauthorized_paths),
            "reasons": list(self.reasons),
        }


@dataclass(frozen=True)
class Admission:
    """The host's decision on a proposed diff (Algorithm 1 line 5)."""

    admitted: bool
    diff_id: str
    reasons: Tuple[str, ...] = ()
    requires_review: bool = False
    disputed_issue_ids: Tuple[str, ...] = ()
    approval_ids: Tuple[str, ...] = ()
    snapshot_id: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "admitted": self.admitted,
            "diff_id": self.diff_id,
            "reasons": list(self.reasons),
            "requires_review": self.requires_review,
            "disputed_issue_ids": list(self.disputed_issue_ids),
            "approval_ids": list(self.approval_ids),
            "snapshot_id": self.snapshot_id,
        }


# ---------------------------------------------------------------------------
# actions and bundles (Section 3.3.3)
# ---------------------------------------------------------------------------
@dataclass
class Action:
    """A schedulable action with prerequisites (Section 3.3.3, Table 1)."""

    id: str
    kind: ActionKind
    target: str
    purpose: Purpose
    obligation_id: str = ""
    slot_id: str = ""
    executor: str = "agent"  # "agent" | "developer" | "host"
    params: Dict[str, Any] = field(default_factory=dict)
    prerequisites: Tuple[str, ...] = ()
    launch_snapshot: str = ""
    stage_id: int = 0
    human_min: float = 0.0
    machine_min: float = 0.0
    status: ActionStatus = ActionStatus.PENDING
    started_at: float = 0.0
    completed_at: float = 0.0
    detail: str = ""

    @property
    def rollback_free(self) -> bool:
        return self.kind in (ActionKind.SEARCH, ActionKind.REPRODUCE, ActionKind.TARGETED_CHECK,
                             ActionKind.REGRESSION_CHECK, ActionKind.ASSEMBLE_REVIEW)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind.value,
            "target": self.target,
            "purpose": self.purpose.value,
            "obligation_id": self.obligation_id,
            "slot_id": self.slot_id,
            "executor": self.executor,
            "params": jsonable(self.params),
            "prerequisites": list(self.prerequisites),
            "launch_snapshot": self.launch_snapshot,
            "stage_id": self.stage_id,
            "human_min": self.human_min,
            "machine_min": self.machine_min,
            "status": self.status.value,
        }


@dataclass(frozen=True)
class ExecutionBundle:
    """A candidate execution bundle ``B`` for goal ``z_t`` (Eq. 3)."""

    id: str
    goal: str
    target: str
    purpose: Purpose
    actions: Tuple[Action, ...]
    input_assertions: Tuple[Tuple[str, str], ...] = ()
    conditions: FrozenSet[str] = frozenset()
    acceptance: str = ""
    estimated: bool = True

    @property
    def human_min(self) -> float:
        return sum(a.human_min for a in self.actions)

    @property
    def machine_min(self) -> float:
        return sum(a.machine_min for a in self.actions)

    def cost(self, lam: float) -> float:
        return self.human_min + lam * self.machine_min

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "goal": self.goal,
            "target": self.target,
            "purpose": self.purpose.value,
            "actions": [a.to_dict() for a in self.actions],
            "estimated": self.estimated,
            "human_min": round(self.human_min, 2),
            "machine_min": round(self.machine_min, 2),
        }


# ---------------------------------------------------------------------------
# stages and control (Section 3.3.2)
# ---------------------------------------------------------------------------
@dataclass
class Stage:
    """Initialization and every control-level change start a new stage."""

    index: int
    entry_level: ControlLevel
    reason: str
    started_at: float = 0.0
    started_seq: int = 0
    ended_at: Optional[float] = None
    exit_level: Optional[ControlLevel] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "index": self.index,
            "entry_level": int(self.entry_level),
            "reason": self.reason,
            "started_at": self.started_at,
            "started_seq": self.started_seq,
            "ended_at": self.ended_at,
            "exit_level": int(self.exit_level) if self.exit_level is not None else None,
        }


@dataclass(frozen=True)
class RoutingDecision:
    """Everything CAR hands to RCS (Section 3.1)."""

    level: ControlLevel
    condition: ContextCondition
    inventory: Tuple[MaterialItem, ...]
    boundaries: HostBoundaries
    repo_version: str
    scope_baseline: Optional[ScopeBaseline]
    issues: Tuple[Issue, ...] = ()
    notes: Tuple[str, ...] = ()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "level": int(self.level),
            "level_label": level_label(self.level),
            "condition": self.condition.value,
            "inventory": [i.to_dict() for i in self.inventory],
            "boundaries": self.boundaries.to_dict(),
            "repo_version": self.repo_version,
            "scope_baseline": (
                {
                    "revision": self.scope_baseline.revision,
                    "paths": list(self.scope_baseline.paths),
                    "modules": list(self.scope_baseline.modules),
                    "plan_text": self.scope_baseline.plan_text,
                }
                if self.scope_baseline
                else None
            ),
            "issues": [i.to_dict() for i in self.issues],
            "notes": list(self.notes),
        }


@dataclass(frozen=True)
class EscalationGrounds:
    """Why control may rise (Section 3.3.2).

    Shared control escalates to human-led control only if the developer
    confirms that the diagnosis must be reconstructed or the executable scope
    redefined.
    """

    reconstruct_diagnosis: bool = False
    redefine_scope: bool = False
    reasons: Tuple[str, ...] = ()
    issue_ids: Tuple[str, ...] = ()
    signal_ids: Tuple[str, ...] = ()

    def sufficient(self) -> bool:
        return bool(self.reconstruct_diagnosis or self.redefine_scope)


@dataclass(frozen=True)
class HandbackEvaluation:
    """The outcome of Equation (2) for one handback direction."""

    direction: HandbackDirection
    allowed: bool
    level_before: ControlLevel
    level_after: ControlLevel
    obligation_ids: Tuple[str, ...] = ()
    unmet_obligation_ids: Tuple[str, ...] = ()
    unresolved_issue_ids: Tuple[str, ...] = ()
    in_flight_action_ids: Tuple[str, ...] = ()
    fresh_witness: bool = False
    witness_ids: Tuple[str, ...] = ()
    reasons: Tuple[str, ...] = ()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "direction": self.direction.value,
            "allowed": self.allowed,
            "level_before": int(self.level_before),
            "level_after": int(self.level_after),
            "obligation_ids": list(self.obligation_ids),
            "unmet_obligation_ids": list(self.unmet_obligation_ids),
            "unresolved_issue_ids": list(self.unresolved_issue_ids),
            "in_flight_action_ids": list(self.in_flight_action_ids),
            "fresh_witness": self.fresh_witness,
            "witness_ids": list(self.witness_ids),
            "reasons": list(self.reasons),
        }


@dataclass(frozen=True)
class FinalCheck:
    """Result of testing whether the task can pass final verification."""

    ready: bool
    obligation_ids: Tuple[str, ...] = ()
    unmet_obligation_ids: Tuple[str, ...] = ()
    unresolved_issue_ids: Tuple[str, ...] = ()
    in_flight_action_ids: Tuple[str, ...] = ()
    impact_scope: Tuple[str, ...] = ()
    reasons: Tuple[str, ...] = ()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "ready": self.ready,
            "obligation_ids": list(self.obligation_ids),
            "unmet_obligation_ids": list(self.unmet_obligation_ids),
            "unresolved_issue_ids": list(self.unresolved_issue_ids),
            "in_flight_action_ids": list(self.in_flight_action_ids),
            "impact_scope": list(self.impact_scope),
            "reasons": list(self.reasons),
        }


@dataclass
class SessionResult:
    """The output of one repair session (Algorithm 1 output)."""

    session_id: str
    task_id: str
    status: SessionStatus
    patch: Optional[Diff] = None
    success: Optional[bool] = None
    final_level: ControlLevel = ControlLevel.AI_LED
    levels_used: Tuple[ControlLevel, ...] = ()
    stage_count: int = 0
    obligations_total: int = 0
    obligations_met: int = 0
    unmet_obligation_ids: Tuple[str, ...] = ()
    pending_evidence_ids: Tuple[str, ...] = ()
    handbacks: int = 0
    escalations: int = 0
    active_dev_min: float = 0.0
    machine_min: float = 0.0
    end_to_end_min: float = 0.0
    tokens: int = 0
    cost_usd: float = 0.0
    stop_reason: str = ""
    notes: Tuple[str, ...] = ()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "session_id": self.session_id,
            "task_id": self.task_id,
            "status": self.status.value,
            "success": self.success,
            "patch": self.patch.to_dict() if self.patch else None,
            "final_level": int(self.final_level),
            "levels_used": [int(v) for v in self.levels_used],
            "stage_count": self.stage_count,
            "obligations_total": self.obligations_total,
            "obligations_met": self.obligations_met,
            "unmet_obligation_ids": list(self.unmet_obligation_ids),
            "pending_evidence_ids": list(self.pending_evidence_ids),
            "handbacks": self.handbacks,
            "escalations": self.escalations,
            "active_dev_min": round(self.active_dev_min, 3),
            "machine_min": round(self.machine_min, 3),
            "end_to_end_min": round(self.end_to_end_min, 3),
            "tokens": self.tokens,
            "cost_usd": round(self.cost_usd, 4),
            "stop_reason": self.stop_reason,
            "notes": list(self.notes),
        }
