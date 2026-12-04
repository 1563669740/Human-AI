"""Configuration objects for the adaptive delegation framework.

Every constant below is traceable to the design:

* control levels and the CAR mapping      -- Section 3.1
* review-signal thresholds                -- Section 3.2.2
* Equation (2)/(3) knobs: lambda, costs   -- Section 3.3.2/3.3.3, Table 1
* session budgets                         -- Section 4.2.1
* RQ2 / RQ3 ablations                     -- Section 4.4 / 4.5

The ``HUMAN_*_MIN`` constants are **not** part of Table 1: review and
confirmation are human work whose duration is measured in real sessions.
They exist only so that the offline simulator can advance its clock and are
marked as such.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from enum import Enum
from typing import Dict, Optional, Tuple

from .model import ActionKind, ContextCondition, ControlLevel

__all__ = [
    "ESRMode",
    "SchedulerKind",
    "Budget",
    "SignalThresholds",
    "SchedulingConfig",
    "CarRules",
    "EsrRules",
    "RcsRules",
    "FrameworkConfig",
    "ACTION_COSTS",
    "TEMPLATE_ORDER",
    "TEMPLATE_RANK",
    "HUMAN_REVIEW_MIN",
    "HUMAN_CONFIRM_MIN",
    "ESR_MODE_LABELS",
    "RCS_VARIANT_LABELS",
    "DEFAULT_CONFIG",
]


class ESRMode(str, Enum):
    """How ESR decides whether an earlier record still applies (Section 4.4).

    The three non-full modes are the controls of RQ2:

    ``FULL``                 track execution dependencies *and* judgment
                             premises; update what each record can support.
    ``MODULE_DEACTIVATION``  disable evidence for affected modules; the
                             developer rechecks which records support what.
    ``DEPENDENCY_MANUAL``    automated dependency tracking + manual review of
                             prior judgments (the primary control).
    ``MANUAL_UPDATES``       version and dependency information is supplied to
                             the developer, who updates each record.
    """

    FULL = "full"
    MODULE_DEACTIVATION = "module_deactivation"
    DEPENDENCY_MANUAL = "dependency_manual"
    MANUAL_UPDATES = "manual_updates"

    def __str__(self) -> str:  # pragma: no cover - cosmetic
        return self.value


ESR_MODE_LABELS: Dict[ESRMode, str] = {
    ESRMode.FULL: "Full ESR",
    ESRMode.MODULE_DEACTIVATION: "Module deactivation",
    ESRMode.DEPENDENCY_MANUAL: "Dependency tracking + manual review",
    ESRMode.MANUAL_UPDATES: "Manual updates",
}


class SchedulerKind(str, Enum):
    """RQ3 control: estimated-time scheduling vs a fixed execution order."""

    COST = "cost"
    FIXED_ORDER = "fixed_order"

    def __str__(self) -> str:  # pragma: no cover - cosmetic
        return self.value


# ---------------------------------------------------------------------------
# Table 1: estimated action costs (human minutes, machine minutes)
# ---------------------------------------------------------------------------
ACTION_COSTS: Dict[ActionKind, Tuple[float, float]] = {
    ActionKind.SEARCH: (0.3, 0.2),
    ActionKind.REPRODUCE: (0.7, 1.6),
    ActionKind.EDIT: (1.4, 3.2),
    ActionKind.TARGETED_CHECK: (0.5, 1.1),
    ActionKind.REGRESSION_CHECK: (0.8, 4.6),
    ActionKind.ASSEMBLE_REVIEW: (1.1, 0.6),
}

#: "Ties follow the same order and then a stable identifier."  The order is the
#: order of Table 1; it is also the fallback order when costs cannot be
#: estimated (fewer than 20 calibration records).
TEMPLATE_ORDER: Tuple[ActionKind, ...] = (
    ActionKind.SEARCH,
    ActionKind.REPRODUCE,
    ActionKind.EDIT,
    ActionKind.TARGETED_CHECK,
    ActionKind.REGRESSION_CHECK,
    ActionKind.ASSEMBLE_REVIEW,
)

#: Position of each action kind in the template order; used for ties and for
#: the fallback when costs cannot be estimated.
TEMPLATE_RANK: Dict[ActionKind, int] = {k: i for i, k in enumerate(TEMPLATE_ORDER)}

#: Stand-in durations for human review work, used **only** by the offline
#: simulator.  Real sessions record measured active developer time.
HUMAN_REVIEW_MIN = 1.2
HUMAN_CONFIRM_MIN = 1.5


# ---------------------------------------------------------------------------
# rule bundles
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Budget:
    """Session limits from Section 4.2.1."""

    wall_clock_min: float = 75.0
    model_tokens: int = 120_000
    cost_usd: float = 5.0

    def exhausted(self, *, elapsed_min: float, tokens: int, cost_usd: float) -> Optional[str]:
        if elapsed_min >= self.wall_clock_min:
            return "wall_clock"
        if tokens >= self.model_tokens:
            return "tokens"
        if cost_usd >= self.cost_usd:
            return "cost"
        return None


@dataclass(frozen=True)
class SignalThresholds:
    """The four review signals and their frozen thresholds (Section 3.2.2).

    "The window and module thresholds were set on 24 internal tuning tasks and
    held fixed during evaluation."
    """

    window_actions: int = 8
    new_modules_in_window: int = 4
    hypothesis_rejections: int = 2
    scope_drift_ratio: float = 2.0
    calibrated_on_tasks: int = 24
    #: observations whose expected behavior was sourced must be inconsistent
    #: with the observed behavior to raise the fourth signal
    require_sourced_expectation: bool = True


@dataclass(frozen=True)
class SchedulingConfig:
    """Equation (3) and its fallback rules (Section 3.3.3)."""

    lambda_machine: float = 0.1
    min_calibration_records: int = 20
    #: when any candidate lacks an estimate or has too few calibration
    #: records, the whole group falls back to the template order
    fallback_to_template_order: bool = True


@dataclass(frozen=True)
class CarRules:
    """The CAR mapping frozen before evaluation (Section 3.1/2.2.2)."""

    low_context_level: ControlLevel = ControlLevel.SHARED
    high_context_level: ControlLevel = ControlLevel.AI_LED
    default_level: ControlLevel = ControlLevel.SHARED
    #: high context requires *both* repository structure and testing
    #: instructions; otherwise the condition is undetermined
    high_requires_structure_and_testing: bool = True

    def level_for(self, condition: ContextCondition) -> ControlLevel:
        if condition is ContextCondition.LOW:
            return self.low_context_level
        if condition is ContextCondition.HIGH:
            return self.high_context_level
        return self.default_level


@dataclass(frozen=True)
class EsrRules:
    """ESR behaviour knobs.

    The three boolean rules correspond to the rules the RQ2 scenario tests
    remove one at a time (Section 4.4):

    * withdraw support once its basis becomes invalid
    * check the first return from an action against its launch snapshot and
      the latest issue revision
    * do not count a duplicate return as fresh work of the current stage
    """

    mode: ESRMode = ESRMode.FULL
    withdraw_support_on_invalid_basis: bool = True
    require_launch_snapshot_check: bool = True
    duplicate_return_counts_as_fresh: bool = False
    #: a check slot must be satisfied by a result on the current snapshot
    check_slot_requires_current_snapshot: bool = True
    #: purpose DIAGNOSIS may be supported by a base-version reproduction
    allow_base_version_diagnosis: bool = True


@dataclass(frozen=True)
class RcsRules:
    """RCS rules; the variants are the RQ3 controls (Section 4.5)."""

    #: "One-way control": only increases in human involvement are allowed.
    one_way_control: bool = False
    #: "No stage-completion witness": drop the ``N_t^d`` requirement.
    require_stage_witness: bool = True
    #: "Fixed execution order": do not schedule by estimated time.
    scheduler: SchedulerKind = SchedulerKind.COST
    #: "No increase in human responsibilities": do not assign further
    #: judgment or verification duties to the developer.
    allow_increased_human_duties: bool = True
    #: disputed edits are suspended while review is open
    suspend_disputed_edits: bool = True
    #: "lowering the level by at most one per round"
    max_level_step_per_round: int = 1
    #: fixed modes of RQ4 keep one level for the whole attempt
    allow_level_changes: bool = True
    #: final verification requires the prescribed regression checks
    final_requires_regression: bool = True
    #: an unresolved review issue under AI-led control raises 0 -> 1
    escalate_on_unresolved_issue: bool = True


@dataclass(frozen=True)
class FrameworkConfig:
    """Complete configuration of one framework instance (one method variant)."""

    car: CarRules = field(default_factory=CarRules)
    esr: EsrRules = field(default_factory=EsrRules)
    rcs: RcsRules = field(default_factory=RcsRules)
    budget: Budget = field(default_factory=Budget)
    signals: SignalThresholds = field(default_factory=SignalThresholds)
    scheduling: SchedulingConfig = field(default_factory=SchedulingConfig)
    max_steps: int = 400
    seed: int = 13

    # -- derived -----------------------------------------------------------
    @property
    def esr_mode(self) -> ESRMode:
        return self.esr.mode

    def with_esr_mode(self, mode: ESRMode) -> "FrameworkConfig":
        return replace(self, esr=replace(self.esr, mode=mode))

    def with_rcs(self, **changes) -> "FrameworkConfig":
        return replace(self, rcs=replace(self.rcs, **changes))

    def to_dict(self) -> dict:
        return {
            "car": {
                "low": int(self.car.low_context_level),
                "high": int(self.car.high_context_level),
                "default": int(self.car.default_level),
            },
            "esr": {
                "mode": self.esr.mode.value,
                "withdraw_support_on_invalid_basis": self.esr.withdraw_support_on_invalid_basis,
                "require_launch_snapshot_check": self.esr.require_launch_snapshot_check,
                "duplicate_return_counts_as_fresh": self.esr.duplicate_return_counts_as_fresh,
            },
            "rcs": {
                "one_way_control": self.rcs.one_way_control,
                "require_stage_witness": self.rcs.require_stage_witness,
                "scheduler": self.rcs.scheduler.value,
                "allow_increased_human_duties": self.rcs.allow_increased_human_duties,
            },
            "budget": {
                "wall_clock_min": self.budget.wall_clock_min,
                "model_tokens": self.budget.model_tokens,
                "cost_usd": self.budget.cost_usd,
            },
            "scheduling": {
                "lambda_machine": self.scheduling.lambda_machine,
                "min_calibration_records": self.scheduling.min_calibration_records,
            },
            "signals": {
                "window_actions": self.signals.window_actions,
                "new_modules_in_window": self.signals.new_modules_in_window,
                "hypothesis_rejections": self.signals.hypothesis_rejections,
                "scope_drift_ratio": self.signals.scope_drift_ratio,
            },
            "max_steps": self.max_steps,
            "seed": self.seed,
        }


#: Variant labels used by RQ3 (Figure 6).
RCS_VARIANT_LABELS: Dict[str, str] = {
    "full": "Full framework",
    "one_way": "One-way control",
    "no_witness": "No completion record required for this stage",
    "fixed_order": "Fixed action order",
    "no_increase": "No increase in human control",
}


DEFAULT_CONFIG = FrameworkConfig()
