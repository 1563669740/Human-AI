"""Adaptive delegation framework (ADF) for repository-level bug repair.

Implements the three components of the paper's framework:

* :class:`adf.car.ContextAwareRouting` -- CAR, Section 3.1
* :class:`adf.esr.EvidenceStateRepresentation` -- ESR, Section 3.2
* :class:`adf.rcs.ReviewPriorityControlScheduling` -- RCS, Section 3.3

and the session that executes Algorithm 1:

    from adf import AdaptiveDelegationSession, FrameworkConfig, TaskSpec

    session = AdaptiveDelegationSession(task, materials, config=FrameworkConfig())
    result = session.run()
"""

from .car import ContextAwareRouting
from .config import (
    ACTION_COSTS,
    DEFAULT_CONFIG,
    ESRMode,
    ESR_MODE_LABELS,
    Budget,
    CarRules,
    EsrRules,
    FrameworkConfig,
    RcsRules,
    SchedulerKind,
    SchedulingConfig,
    SignalThresholds,
)
from .esr import EvidenceStateRepresentation
from .host import (
    CommandCheckRunner,
    Host,
    ScriptedCheckRunner,
    VirtualRepository,
    WorkspaceRepository,
)
from .ledger import Ledger, TimeAccount
from .model import (
    Action,
    ActionKind,
    Behavior,
    CheckResult,
    CheckSpec,
    ConclusionKind,
    ControlLevel,
    Diff,
    Evidence,
    EvidenceKind,
    EvidenceState,
    FileEdit,
    HandbackDirection,
    HostBoundaries,
    Issue,
    IssueKind,
    IssueStatus,
    MaterialItem,
    MaterialKind,
    MaterialSet,
    Obligation,
    ObligationKind,
    Purpose,
    Requirement,
    ScopeBaseline,
    SessionResult,
    SessionStatus,
    Slot,
    SlotKind,
    SupportTemplate,
    WorkUnit,
    level_label,
)
from .policies import (
    AgentPolicy,
    DeveloperPolicy,
    HumanDecision,
    LLMAgentPolicy,
    PlanProposal,
    ScriptedAgent,
    ScriptedDeveloper,
    SessionContext,
    TaskSpec,
)
from .rcs import ReviewPriorityControlScheduling
from .records import FinalRecord, build_final_record
from .session import AdaptiveDelegationSession, Outcome
from .signals import Observation, ReviewSignalDetector

__version__ = "1.0.0"

__all__ = [
    "ContextAwareRouting",
    "EvidenceStateRepresentation",
    "ReviewPriorityControlScheduling",
    "AdaptiveDelegationSession",
    "Outcome",
    "FrameworkConfig",
    "Budget",
    "CarRules",
    "EsrRules",
    "RcsRules",
    "SchedulingConfig",
    "SignalThresholds",
    "ESRMode",
    "ESR_MODE_LABELS",
    "SchedulerKind",
    "DEFAULT_CONFIG",
    "ACTION_COSTS",
    "Ledger",
    "TimeAccount",
    "Host",
    "VirtualRepository",
    "WorkspaceRepository",
    "ScriptedCheckRunner",
    "CommandCheckRunner",
    "TaskSpec",
    "SessionContext",
    "AgentPolicy",
    "DeveloperPolicy",
    "ScriptedAgent",
    "ScriptedDeveloper",
    "LLMAgentPolicy",
    "PlanProposal",
    "HumanDecision",
    "Observation",
    "ReviewSignalDetector",
    "FinalRecord",
    "build_final_record",
    "ControlLevel",
    "level_label",
    "Evidence",
    "EvidenceKind",
    "EvidenceState",
    "Issue",
    "IssueKind",
    "IssueStatus",
    "MaterialItem",
    "MaterialKind",
    "MaterialSet",
    "Obligation",
    "ObligationKind",
    "Purpose",
    "Requirement",
    "Behavior",
    "WorkUnit",
    "Slot",
    "SlotKind",
    "SupportTemplate",
    "CheckSpec",
    "CheckResult",
    "ConclusionKind",
    "Diff",
    "FileEdit",
    "Action",
    "ActionKind",
    "ScopeBaseline",
    "HostBoundaries",
    "HandbackDirection",
    "SessionResult",
    "SessionStatus",
]
