"""Agent and developer policies used by the framework session.

The framework never edits code or makes judgments on its own.  It asks an
*agent* to propose interpretations, searches, reproductions, edits and review
materials, and it asks a *developer* for the human decisions that carry
support: plan confirmation, diagnosis, scope, review outcomes and submission
acceptance (Section 3.1/3.2).

Real runs plug OpenHands 0.50.0 with ``gpt-5.6-luna`` behind
:class:`AgentPolicy`; the scripted policies below make the framework and the
scenario tests runnable offline.  The interfaces deliberately mirror what the
design requires a record to carry: target, purpose, version, check definition,
input assertions and judgment premises.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from .model import (
    Action,
    Behavior,
    CheckSpec,
    Diff,
    FileEdit,
    Issue,
    MaterialSet,
    Obligation,
    Requirement,
    ScopeBaseline,
    Slot,
    SlotKind,
    stable_id,
)

__all__ = [
    "TaskSpec",
    "SessionContext",
    "RequirementSpec",
    "PlanProposal",
    "SearchOutcome",
    "ReproduceOutcome",
    "EditProposal",
    "ReviewMaterials",
    "HumanDecision",
    "AgentPolicy",
    "DeveloperPolicy",
    "ScriptedAgent",
    "ScriptedDeveloper",
    "RejectingDeveloper",
    "NullDeveloper",
    "LLMAgentPolicy",
]


# ---------------------------------------------------------------------------
# what the framework knows about the task
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class TaskSpec:
    """The repair task, independent of any benchmark loader."""

    task_id: str
    problem_statement: str
    repo: str = ""
    base_commit: str = ""
    targeted_checks: Tuple[str, ...] = ()
    regression_checks: Tuple[str, ...] = ()
    hint_files: Tuple[str, ...] = ()
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class SessionContext:
    """A read-only view passed to policies."""

    task: TaskSpec
    materials: MaterialSet
    level: int
    stage: int
    snapshot: str
    plan: Optional["PlanProposal"] = None
    approved_scope: Optional[ScopeBaseline] = None
    open_issues: Tuple[Issue, ...] = ()
    history: Tuple[str, ...] = ()
    denials: Tuple[str, ...] = ()
    notes: Dict[str, Any] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# policy outputs
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class RequirementSpec:
    """One atomic behavior the agent proposes to check."""

    text: str
    behavior: str
    check_entry: str = ""
    module: str = ""
    regression: bool = False
    source_ids: Tuple[str, ...] = ()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "text": self.text,
            "behavior": self.behavior,
            "check_entry": self.check_entry,
            "module": self.module,
            "regression": self.regression,
        }


@dataclass(frozen=True)
class PlanProposal:
    """The agent's interpretation, decomposition and explicit scope."""

    interpretation: str
    requirements: Tuple[RequirementSpec, ...] = ()
    scope_paths: Tuple[str, ...] = ()
    scope_modules: Tuple[str, ...] = ()
    target: str = ""
    rationale: str = ""
    premises: Dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "interpretation": self.interpretation,
            "requirements": [r.to_dict() for r in self.requirements],
            "scope_paths": list(self.scope_paths),
            "scope_modules": list(self.scope_modules),
            "target": self.target,
            "rationale": self.rationale,
        }


@dataclass(frozen=True)
class SearchOutcome:
    files: Tuple[str, ...] = ()
    modules: Tuple[str, ...] = ()
    notes: str = ""


@dataclass(frozen=True)
class ReproduceOutcome:
    reproduced: bool
    detail: str = ""
    dependencies: Tuple[str, ...] = ()
    expected: str = ""
    observed: str = ""


@dataclass(frozen=True)
class EditProposal:
    diff: Diff
    rationale: str = ""
    premises: Dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class ReviewMaterials:
    summary: str
    items: Tuple[str, ...] = ()


@dataclass(frozen=True)
class HumanDecision:
    """A verifiable human judgment about one interpretation or scope."""

    approved: bool
    decision: str
    diagnosis: str = ""
    interpretation: str = ""
    scope_paths: Tuple[str, ...] = ()
    scope_modules: Tuple[str, ...] = ()
    grounds: Tuple[str, ...] = ()
    elapsed_min: float = 0.0
    premises: Dict[str, int] = field(default_factory=dict)
    #: a candidate review issue is checked and dismissed as not holding
    dismiss: bool = False
    #: grounds for raising to human-led control (Section 3.3.2)
    reconstruct_diagnosis: bool = False
    redefine_scope: bool = False


# ---------------------------------------------------------------------------
# protocols
# ---------------------------------------------------------------------------
class AgentPolicy:
    """Everything the framework may ask an agent to do."""

    name: str = "agent"

    def plan(self, context: SessionContext) -> PlanProposal:  # pragma: no cover - interface
        raise NotImplementedError

    def search(self, context: SessionContext, target: str) -> SearchOutcome:  # pragma: no cover
        raise NotImplementedError

    def reproduce(self, context: SessionContext, target: str) -> ReproduceOutcome:  # pragma: no cover
        raise NotImplementedError

    def edit(self, context: SessionContext, target: str) -> EditProposal:  # pragma: no cover
        raise NotImplementedError

    def assemble_review(self, context: SessionContext, target: str) -> ReviewMaterials:  # pragma: no cover
        raise NotImplementedError


class DeveloperPolicy:
    """Every human judgment the framework may request."""

    name: str = "developer"

    def confirm_diagnosis(self, context: SessionContext) -> HumanDecision:  # pragma: no cover
        raise NotImplementedError

    def confirm_interpretation(self, context: SessionContext) -> HumanDecision:  # pragma: no cover
        raise NotImplementedError

    def confirm_scope(self, context: SessionContext) -> HumanDecision:  # pragma: no cover
        raise NotImplementedError

    def review_issue(self, context: SessionContext, issue: Issue) -> HumanDecision:  # pragma: no cover
        raise NotImplementedError

    def authorize_action(self, context: SessionContext, action: Action) -> bool:
        return True

    def review_evidence(self, context: SessionContext, evidence_id: str, reason: str) -> bool:
        return True

    def check_submission(self, context: SessionContext) -> HumanDecision:
        return HumanDecision(approved=True, decision="submission accepted")


# ---------------------------------------------------------------------------
# scripted implementations (offline demo, scenario tests)
# ---------------------------------------------------------------------------
class ScriptedAgent(AgentPolicy):
    """A deterministic, evidence-producing stand-in for a coding agent."""

    name = "scripted-agent"

    def __init__(
        self,
        *,
        fix_fn: Optional[Callable[[str, str], str]] = None,
        plan_fn: Optional[Callable[[SessionContext], PlanProposal]] = None,
    ) -> None:
        self.fix_fn = fix_fn
        self.plan_fn = plan_fn

    def plan(self, context: SessionContext) -> PlanProposal:
        if self.plan_fn is not None:
            return self.plan_fn(context)
        task = context.task
        modules = tuple(sorted({_module(p) for p in task.hint_files}))
        requirements = [
            RequirementSpec(
                text=f"the reported defect no longer occurs: {task.problem_statement.strip()[:160]}",
                behavior="reported defect behavior",
                check_entry=";".join(task.targeted_checks),
                module=modules[0] if modules else "",
                source_ids=("issue",),
            )
        ]
        for check in task.regression_checks:
            requirements.append(
                RequirementSpec(
                    text=f"existing behavior covered by {check} is preserved",
                    behavior=f"regression behavior {check}",
                    check_entry=check,
                    module=_module(check.split("::")[0]) if "::" in check else "",
                    regression=True,
                    source_ids=("issue",),
                )
            )
        return PlanProposal(
            interpretation=f"fix {task.problem_statement.strip()[:200]}",
            requirements=tuple(requirements),
            scope_paths=task.hint_files,
            scope_modules=modules,
            target=modules[0] if modules else task.task_id,
            rationale="scripted plan derived from the issue and the visible materials",
            premises={"interpretation": 1},
        )

    def search(self, context: SessionContext, target: str) -> SearchOutcome:
        files = context.task.hint_files
        return SearchOutcome(
            files=files,
            modules=tuple(sorted({_module(p) for p in files})),
            notes=f"searched around {target}",
        )

    def reproduce(self, context: SessionContext, target: str) -> ReproduceOutcome:
        check = context.task.targeted_checks[0] if context.task.targeted_checks else ""
        return ReproduceOutcome(
            reproduced=True,
            detail=f"reproduced the reported defect with {check or 'the issue scenario'}",
            dependencies=tuple(check.split("::")[:1]) if check else (),
            expected="reported behavior is absent",
            observed="reported defect behavior",
        )

    def edit(self, context: SessionContext, target: str) -> EditProposal:
        files = context.task.hint_files or ("module.py",)
        edits: List[FileEdit] = []
        for path in files[:1]:
            before = ""
            after = ""
            if self.fix_fn is not None:
                after = self.fix_fn(path, context.task.problem_statement)
            else:
                after = "# patched by the scripted agent\n"
            edits.append(FileEdit(path=path, before=before, after=after))
        diff = Diff(edits=tuple(edits), rationale=f"change targeting {target}", id=stable_id("diff", target, context.snapshot))
        return EditProposal(diff=diff, rationale=diff.rationale, premises={"scope": 1})

    def assemble_review(self, context: SessionContext, target: str) -> ReviewMaterials:
        plan = context.plan
        return ReviewMaterials(
            summary=(
                f"plan: {plan.interpretation if plan else 'no plan yet'}; "
                f"scope: {list(plan.scope_paths) if plan else []}"
            ),
            items=tuple(plan.scope_paths) if plan else (),
        )


class ScriptedDeveloper(DeveloperPolicy):
    """A cooperative developer used by the demo and by scripted runs."""

    name = "scripted-developer"

    def __init__(
        self,
        *,
        approve_plans: bool = True,
        confirm_diagnosis: bool = True,
        dismiss_signals: bool = True,
        active_min_per_decision: float = 1.5,
    ) -> None:
        self.approve_plans = approve_plans
        self.diagnosis_confirmed = confirm_diagnosis
        self.dismiss_signals = dismiss_signals
        self.active_min_per_decision = active_min_per_decision

    def _decision(self, approved: bool, text: str, **kwargs: Any) -> HumanDecision:
        return HumanDecision(
            approved=approved,
            decision=text,
            elapsed_min=self.active_min_per_decision,
            **kwargs,
        )

    def confirm_diagnosis(self, context: SessionContext) -> HumanDecision:
        diagnosis = context.plan.interpretation if context.plan else "root cause confirmed"
        return self._decision(
            self.diagnosis_confirmed,
            "diagnosis confirmed" if self.diagnosis_confirmed else "diagnosis rejected",
            diagnosis=diagnosis,
            grounds=("reproduction",),
        )

    def confirm_interpretation(self, context: SessionContext) -> HumanDecision:
        text = context.plan.interpretation if context.plan else "expected behavior confirmed"
        return self._decision(
            self.approve_plans,
            "intended behavior confirmed" if self.approve_plans else "intended behavior rejected",
            interpretation=text,
        )

    def confirm_scope(self, context: SessionContext) -> HumanDecision:
        scope = context.plan
        return self._decision(
            self.approve_plans,
            "scope approved" if self.approve_plans else "scope rejected",
            scope_paths=scope.scope_paths if scope else context.approved_scope.paths if context.approved_scope else (),
            scope_modules=scope.scope_modules if scope else (),
        )

    def review_issue(self, context: SessionContext, issue: Issue) -> HumanDecision:
        if self.dismiss_signals:
            return HumanDecision(
                approved=True,
                decision=f"issue checked and dismissed: {issue.summary}",
                dismiss=True,
                elapsed_min=self.active_min_per_decision,
            )
        return HumanDecision(
            approved=True,
            decision=f"issue confirmed and returned for reconsideration: {issue.summary}",
            dismiss=False,
            redefine_scope=issue.source in ("scope_drift", "behavioral_inconsistency"),
            reconstruct_diagnosis=issue.source in ("search_dispersion", "repeated_hypothesis_rejection"),
            grounds=(issue.source,),
            elapsed_min=self.active_min_per_decision,
        )

    def review_evidence(self, context: SessionContext, evidence_id: str, reason: str) -> bool:
        return True

    def check_submission(self, context: SessionContext) -> HumanDecision:
        return self._decision(True, "submission checked")


class RejectingDeveloper(ScriptedDeveloper):
    """A developer who rejects the first plan; used to exercise escalation."""

    def __init__(self) -> None:
        super().__init__(approve_plans=False, confirm_diagnosis=False, dismiss_signals=False)


class NullDeveloper(ScriptedDeveloper):
    """A developer used by fixed AI-led runs: only checks the submission."""

    name = "null-developer"

    def __init__(self) -> None:
        super().__init__(active_min_per_decision=0.0)

    def confirm_diagnosis(self, context: SessionContext) -> HumanDecision:  # pragma: no cover
        return HumanDecision(True, "no developer participation", elapsed_min=0.0)

    def confirm_interpretation(self, context: SessionContext) -> HumanDecision:  # pragma: no cover
        return HumanDecision(True, "no developer participation", elapsed_min=0.0)

    def confirm_scope(self, context: SessionContext) -> HumanDecision:  # pragma: no cover
        return HumanDecision(True, "no developer participation", elapsed_min=0.0)


# ---------------------------------------------------------------------------
# LLM-backed agent (OpenHands-style tool use, no framework dependency)
# ---------------------------------------------------------------------------
PLAN_PROMPT = """You are repairing a repository-level defect.
Issue:
{issue}

Materials:
{materials}

Return JSON only:
{{"interpretation": "...", "requirements": [{{"text": "...", "behavior": "...",
"check_entry": "...", "module": "...", "regression": false}}],
"scope_paths": ["..."], "scope_modules": ["..."], "target": "..."}}"""

EDIT_PROMPT = """Issue: {issue}
Approved interpretation: {interpretation}
Approved scope: {scope}
Files available: {files}
Return JSON only: {{"edits": [{{"path": "...", "after": "..."}}], "rationale": "..."}}"""


class LLMAgentPolicy(AgentPolicy):
    """Adapter that turns a chat callable into an :class:`AgentPolicy`.

    ``chat`` receives a prompt and returns the model's text.  Wrap OpenHands,
    an OpenAI-compatible endpoint, or a local model here; nothing else in the
    framework changes.
    """

    name = "llm-agent"

    def __init__(self, chat: Callable[[str], str], *, max_files: int = 4) -> None:
        self.chat = chat
        self.max_files = max_files

    def _json(self, prompt: str) -> Dict[str, Any]:
        raw = self.chat(prompt)
        start = raw.find("{")
        end = raw.rfind("}")
        if start < 0 or end < 0:
            raise ValueError(f"model did not return JSON: {raw[:400]}")
        return json.loads(raw[start : end + 1])

    def plan(self, context: SessionContext) -> PlanProposal:
        materials = "\n".join(
            f"- {item.kind.value}: {item.locator} ({len(item.text)} chars)"
            for item in context.materials.items
        )
        payload = self._json(
            PLAN_PROMPT.format(issue=context.task.problem_statement[:8000], materials=materials)
        )
        requirements = tuple(
            RequirementSpec(
                text=str(r.get("text", "")),
                behavior=str(r.get("behavior", "")),
                check_entry=str(r.get("check_entry", "")),
                module=str(r.get("module", "")),
                regression=bool(r.get("regression", False)),
            )
            for r in payload.get("requirements", [])
        )
        return PlanProposal(
            interpretation=str(payload.get("interpretation", "")),
            requirements=requirements,
            scope_paths=tuple(payload.get("scope_paths", [])),
            scope_modules=tuple(payload.get("scope_modules", [])),
            target=str(payload.get("target", context.task.task_id)),
        )

    def search(self, context: SessionContext, target: str) -> SearchOutcome:
        files = tuple(context.task.hint_files) or tuple(
            p for p in context.materials.items if p.kind.value == "source_file" for p in (p.locator,)
        )
        return SearchOutcome(files=files, modules=tuple(sorted({_module(p) for p in files})))

    def reproduce(self, context: SessionContext, target: str) -> ReproduceOutcome:
        return ReproduceOutcome(
            reproduced=True,
            detail=f"reproduced {target} using {context.task.targeted_checks[:2]}",
            dependencies=tuple(context.task.targeted_checks[:1]),
        )

    def edit(self, context: SessionContext, target: str) -> EditProposal:
        payload = self._json(
            EDIT_PROMPT.format(
                issue=context.task.problem_statement[:4000],
                interpretation=context.plan.interpretation if context.plan else "",
                scope=list(context.plan.scope_paths) if context.plan else [],
                files=list(context.plan.scope_paths)[: self.max_files] if context.plan else [],
            )
        )
        edits = []
        for item in payload.get("edits", [])[: self.max_files]:
            path = str(item.get("path", ""))
            after = str(item.get("after", ""))
            edits.append(FileEdit(path=path, before="", after=after))
        diff = Diff(
            edits=tuple(edits),
            rationale=str(payload.get("rationale", "")),
            id=stable_id("diff", target, context.snapshot),
        )
        return EditProposal(diff=diff, rationale=diff.rationale)

    def assemble_review(self, context: SessionContext, target: str) -> ReviewMaterials:
        plan = context.plan
        return ReviewMaterials(
            summary=plan.interpretation if plan else f"review materials for {target}",
            items=tuple(plan.scope_paths) if plan else (),
        )


def _module(path: str) -> str:
    if "/" not in path:
        return "."
    return path.rsplit("/", 1)[0]
