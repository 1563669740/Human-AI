"""Method registry: the framework, the fixed delegation modes and the RQ controls.

The design compares:

* the complete framework (CAR + full ESR + complete RCS);
* three *fixed* delegation modes that keep one level for the whole attempt
  (AI-led, shared, human-led) -- Section 2.2 and RQ4;
* fixed *starting* modes that may still adjust during repair -- RQ1;
* developer choice;
* three published methods adapted to the same tools and budgets: SWE-agent,
  HULA and ReHAC -- Section 4.2.3;
* module-level controls used by RQ2 and RQ3.

Each entry here is a :class:`MethodSpec`: a starting mode, an ESR mode, an RCS
rule bundle and a developer/agent policy.  The runner turns a spec into a
session; nothing in the framework itself knows which method is running.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from adf.config import (
    CarRules,
    ESRMode,
    EsrRules,
    FrameworkConfig,
    RcsRules,
    SchedulerKind,
)
from adf.model import ContextCondition, ControlLevel, MaterialSet
from adf.policies import (
    AgentPolicy,
    DeveloperPolicy,
    HumanDecision,
    NullDeveloper,
    RejectingDeveloper,
    ScriptedAgent,
    ScriptedDeveloper,
    SessionContext,
)

__all__ = [
    "MethodSpec",
    "METHODS",
    "HulaDeveloper",
    "config_for",
    "start_level_for",
    "make_agent",
    "make_developer",
    "methods_of_family",
    "RQ4_METHODS",
    "RQ1_STARTS",
    "RQ2_MODES",
    "RQ3_VARIANTS",
]


@dataclass(frozen=True)
class MethodSpec:
    name: str
    label: str
    family: str
    start_mode: str = "car"  # car | ai_led | shared | human_led | developer_choice
    fixed_level: bool = False
    esr_mode: ESRMode = ESRMode.FULL
    rcs: RcsRules = field(default_factory=RcsRules)
    developer: str = "cooperative"  # cooperative | submission_only | reviewing | strict
    agent: str = "scripted"
    notes: str = ""

    def to_dict(self) -> Dict[str, object]:
        return {
            "name": self.name,
            "label": self.label,
            "family": self.family,
            "start_mode": self.start_mode,
            "fixed_level": self.fixed_level,
            "esr_mode": self.esr_mode.value,
            "rcs": {
                "one_way_control": self.rcs.one_way_control,
                "require_stage_witness": self.rcs.require_stage_witness,
                "scheduler": self.rcs.scheduler.value,
                "allow_increased_human_duties": self.rcs.allow_increased_human_duties,
                "allow_level_changes": self.rcs.allow_level_changes,
            },
            "developer": self.developer,
            "agent": self.agent,
            "notes": self.notes,
        }


# ---------------------------------------------------------------------------
# RQ3 developer: reviews plans and code, then checks the submission
# ---------------------------------------------------------------------------
class HulaDeveloper(ScriptedDeveloper):
    """HULA-style reviewer: reviews the plan and the generated code."""

    name = "hula-developer"

    def __init__(self) -> None:
        super().__init__(active_min_per_decision=2.0)

    def confirm_scope(self, context: SessionContext) -> HumanDecision:
        decision = super().confirm_scope(context)
        return replace(decision, elapsed_min=2.5)

    def check_submission(self, context: SessionContext) -> HumanDecision:
        return HumanDecision(approved=True, decision="code reviewed and accepted", elapsed_min=2.5)


# ---------------------------------------------------------------------------
# registry
# ---------------------------------------------------------------------------
METHODS: Dict[str, MethodSpec] = {
    # -- complete framework -------------------------------------------------
    "full_framework": MethodSpec(
        name="full_framework",
        label="Full framework",
        family="framework",
        start_mode="car",
        esr_mode=ESRMode.FULL,
        notes="CAR + full ESR + complete RCS (Algorithm 1)",
    ),
    # -- RQ1 starts: only the initial mode varies ---------------------------
    "rq1_car": MethodSpec(
        name="rq1_car",
        label="CAR-selected start",
        family="rq1",
        start_mode="car",
        notes="initial mode chosen from the materials; later adjustments allowed",
    ),
    "rq1_ai_start": MethodSpec(
        name="rq1_ai_start",
        label="AI-led start",
        family="rq1",
        start_mode="ai_led",
    ),
    "rq1_shared_start": MethodSpec(
        name="rq1_shared_start",
        label="Shared-control start",
        family="rq1",
        start_mode="shared",
    ),
    "rq1_human_start": MethodSpec(
        name="rq1_human_start",
        label="Human-led start",
        family="rq1",
        start_mode="human_led",
    ),
    # -- RQ4 fixed modes ----------------------------------------------------
    "fixed_ai_led": MethodSpec(
        name="fixed_ai_led",
        label="Fixed AI-led",
        family="fixed",
        start_mode="ai_led",
        fixed_level=True,
        developer="submission_only",
        notes="developer provides materials, initiates repair, checks the submission",
    ),
    "fixed_shared": MethodSpec(
        name="fixed_shared",
        label="Fixed shared",
        family="fixed",
        start_mode="shared",
        fixed_level=True,
        notes="plan confirmation before the first edit, renewed on scope changes, submission check",
    ),
    "fixed_human_led": MethodSpec(
        name="fixed_human_led",
        label="Fixed human-led",
        family="fixed",
        start_mode="human_led",
        fixed_level=True,
        notes="every agent action requires developer authorization",
    ),
    "developer_choice": MethodSpec(
        name="developer_choice",
        label="Developer choice",
        family="baseline",
        start_mode="developer_choice",
        fixed_level=False,
        notes="developers select the initial mode and subsequent adjustments themselves",
    ),
    # -- published methods adapted to the same tools and budgets ------------
    "swe_agent": MethodSpec(
        name="swe_agent",
        label="SWE-agent",
        family="baseline",
        start_mode="ai_led",
        fixed_level=True,
        esr_mode=ESRMode.DEPENDENCY_MANUAL,
        developer="submission_only",
        notes="autonomous search/edit/test; no ESR or RCS rules (Yang et al., 2024)",
    ),
    "hula": MethodSpec(
        name="hula",
        label="HULA",
        family="baseline",
        start_mode="shared",
        fixed_level=True,
        esr_mode=ESRMode.DEPENDENCY_MANUAL,
        developer="reviewing",
        notes="human review of plans and code (Takerngsaksiri et al., 2025)",
    ),
    "rehac": MethodSpec(
        name="rehac",
        label="ReHAC",
        family="baseline",
        start_mode="car",
        fixed_level=False,
        esr_mode=ESRMode.DEPENDENCY_MANUAL,
        rcs=RcsRules(require_stage_witness=False),
        notes="actor selection from previous actions and observations "
        "(Feng et al., 2024); stage-witness condition removed",
    ),
    # -- RQ2 evidence-reuse controls ---------------------------------------
    "rq2_full_esr": MethodSpec(
        name="rq2_full_esr",
        label="Full ESR",
        family="rq2",
        start_mode="car",
        esr_mode=ESRMode.FULL,
    ),
    "rq2_module_deactivation": MethodSpec(
        name="rq2_module_deactivation",
        label="Module deactivation",
        family="rq2",
        start_mode="car",
        esr_mode=ESRMode.MODULE_DEACTIVATION,
    ),
    "rq2_dependency_manual": MethodSpec(
        name="rq2_dependency_manual",
        label="Dependency tracking + manual review",
        family="rq2",
        start_mode="car",
        esr_mode=ESRMode.DEPENDENCY_MANUAL,
    ),
    "rq2_manual_updates": MethodSpec(
        name="rq2_manual_updates",
        label="Manual updates",
        family="rq2",
        start_mode="car",
        esr_mode=ESRMode.MANUAL_UPDATES,
    ),
    # -- RQ3 RCS controls ---------------------------------------------------
    "rq3_full": MethodSpec(
        name="rq3_full",
        label="Full framework",
        family="rq3",
        start_mode="car",
    ),
    "rq3_one_way": MethodSpec(
        name="rq3_one_way",
        label="One-way control",
        family="rq3",
        start_mode="car",
        rcs=RcsRules(one_way_control=True),
        notes="only increases in human involvement are allowed",
    ),
    "rq3_no_witness": MethodSpec(
        name="rq3_no_witness",
        label="No stage-completion witness",
        family="rq3",
        start_mode="car",
        rcs=RcsRules(require_stage_witness=False),
        notes="N_t^d removed: handback whenever the remaining conditions hold",
    ),
    "rq3_fixed_order": MethodSpec(
        name="rq3_fixed_order",
        label="Fixed action order",
        family="rq3",
        start_mode="car",
        rcs=RcsRules(scheduler=SchedulerKind.FIXED_ORDER),
        notes="review disputes, then handback work, then repair, in a predetermined order",
    ),
    "rq3_no_increase": MethodSpec(
        name="rq3_no_increase",
        label="No increase in human responsibilities",
        family="rq3",
        start_mode="car",
        rcs=RcsRules(allow_increased_human_duties=False),
        notes="developers handle review issues within their current role",
    ),
}

RQ4_METHODS: Tuple[str, ...] = (
    "full_framework",
    "fixed_ai_led",
    "fixed_shared",
    "fixed_human_led",
    "developer_choice",
    "swe_agent",
    "hula",
    "rehac",
)

RQ1_STARTS: Tuple[str, ...] = ("rq1_car", "rq1_ai_start", "rq1_shared_start", "rq1_human_start")

RQ2_MODES: Tuple[str, ...] = (
    "rq2_full_esr",
    "rq2_module_deactivation",
    "rq2_dependency_manual",
    "rq2_manual_updates",
)

RQ3_VARIANTS: Tuple[str, ...] = (
    "rq3_full",
    "rq3_one_way",
    "rq3_no_witness",
    "rq3_fixed_order",
    "rq3_no_increase",
)


def methods_of_family(family: str) -> List[MethodSpec]:
    return [spec for spec in METHODS.values() if spec.family == family]


# ---------------------------------------------------------------------------
# constructing a run
# ---------------------------------------------------------------------------
def config_for(spec: MethodSpec, base: Optional[FrameworkConfig] = None) -> FrameworkConfig:
    """Turn a method spec into a framework configuration."""

    base = base or FrameworkConfig()
    rcs = replace(spec.rcs, allow_level_changes=not spec.fixed_level)
    return replace(
        base,
        esr=replace(base.esr, mode=spec.esr_mode),
        rcs=rcs,
    )


def start_level_for(
    spec: MethodSpec,
    condition: ContextCondition,
    materials: Optional[MaterialSet] = None,
    *,
    chooser: Optional[Callable[[MethodSpec, ContextCondition, Optional[MaterialSet]], ControlLevel]] = None,
) -> Optional[ControlLevel]:
    """The initial control level for a method.

    ``None`` means "let CAR decide"; a value pins the starting mode.
    """

    if chooser is not None:
        return chooser(spec, condition, materials)
    if spec.start_mode == "car":
        return None
    if spec.start_mode == "developer_choice":
        # the developer picks the mode they prefer; the reference choice mirrors
        # the material-based rationale (AI-led with structure and tests, shared
        # otherwise), which is what a developer reading the same materials sees
        return ControlLevel.AI_LED if condition is ContextCondition.HIGH else ControlLevel.SHARED
    return {
        "ai_led": ControlLevel.AI_LED,
        "shared": ControlLevel.SHARED,
        "human_led": ControlLevel.HUMAN_LED,
    }[spec.start_mode]


def make_agent(
    spec: MethodSpec,
    *,
    fix_fn: Optional[Callable[[str, str], str]] = None,
    plan_fn=None,
) -> AgentPolicy:
    return ScriptedAgent(fix_fn=fix_fn, plan_fn=plan_fn)


def make_developer(spec: MethodSpec) -> DeveloperPolicy:
    if spec.developer == "submission_only":
        return NullDeveloper()
    if spec.developer == "reviewing":
        return HulaDeveloper()
    if spec.developer == "strict":
        return RejectingDeveloper()
    return ScriptedDeveloper()
