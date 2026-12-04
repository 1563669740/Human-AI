"""CAR -- Context-Aware Routing (paper Section 3.1).

CAR runs before the first search.  It uses the software context available to
*both* parties to:

1. set the initial control level ``c0``,
2. record a source inventory (type, source, version, delivery time, recipient),
3. fix the repository version and the host read/write boundaries,
4. retain the known repair target / planned scope as a baseline, and
5. register conflicts between material sources and the repair target as issues.

The mapping from materials to control level is frozen before evaluation:
low context starts under shared control, high context under AI-led control,
and an undetermined condition defaults to shared control.
"""

from __future__ import annotations

from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from .config import CarRules
from .ledger import Ledger
from .model import (
    ContextCondition,
    ControlLevel,
    HostBoundaries,
    Issue,
    IssueKind,
    IssueStatus,
    MaterialItem,
    MaterialKind,
    MaterialSet,
    RoutingDecision,
    ScopeBaseline,
    stable_id,
)

__all__ = ["ContextAwareRouting"]


class ContextAwareRouting:
    """Assign the initial delegation level and the initial scope."""

    def __init__(self, rules: Optional[CarRules] = None, ledger: Optional[Ledger] = None) -> None:
        self.rules = rules or CarRules()
        self.ledger = ledger

    # ------------------------------------------------------------------
    # context classification
    # ------------------------------------------------------------------
    def classify(self, materials: MaterialSet) -> ContextCondition:
        """Basic issue materials alone -> low; plus structure and tests -> high.

        The condition is *undetermined* when the high-context ingredients are
        only partially present, which triggers the shared-control default.
        """

        if materials.condition is not None:
            return materials.condition
        has_structure = materials.structural_material
        has_testing = materials.testing_material
        if self.rules.high_requires_structure_and_testing:
            if has_structure and has_testing:
                return ContextCondition.HIGH
            if not has_structure and not has_testing:
                return ContextCondition.LOW
            return ContextCondition.UNDETERMINED
        if has_structure or has_testing:
            return ContextCondition.HIGH
        return ContextCondition.LOW

    # ------------------------------------------------------------------
    # routing
    # ------------------------------------------------------------------
    def route(
        self,
        materials: MaterialSet,
        *,
        requirements: Sequence[str] = (),
        plan_paths: Sequence[str] = (),
        plan_modules: Sequence[str] = (),
        plan_text: str = "",
        boundaries: Optional[HostBoundaries] = None,
        existing_plan: Optional[ScopeBaseline] = None,
        repair_target: str = "",
    ) -> RoutingDecision:
        """Produce the initial routing decision.

        ``requirements``, ``plan_paths`` and ``plan_text`` are the known repair
        target / planned scope taken *from the source requirements*; CAR records
        them verbatim instead of inventing scope.
        """

        condition = self.classify(materials)
        level = self.rules.level_for(condition)
        boundaries = boundaries or HostBoundaries()
        notes: List[str] = []

        if condition is ContextCondition.UNDETERMINED:
            notes.append(
                "context undetermined: high-context ingredients incomplete, "
                "defaulting to shared control"
            )

        # -- source inventory -------------------------------------------
        inventory = self._inventory(materials)
        if not inventory:
            notes.append("empty material inventory")

        # -- repository version and plan baseline ------------------------
        baseline = existing_plan
        if baseline is None:
            baseline = ScopeBaseline(
                revision=1,
                paths=tuple(plan_paths),
                modules=tuple(plan_modules) or _modules_of(plan_paths),
                plan_text=plan_text or _default_plan_text(requirements),
                approved=False,
            )
            notes.append("scope baseline recorded from the source requirements")

        # -- conflicts registered as issues ------------------------------
        issues = self._detect_conflicts(
            materials,
            repair_target=repair_target,
            baseline=baseline,
        )

        decision = RoutingDecision(
            level=level,
            condition=condition,
            inventory=tuple(inventory),
            boundaries=boundaries,
            repo_version=materials.repo_version,
            scope_baseline=baseline,
            issues=tuple(issues),
            notes=tuple(notes),
        )

        if self.ledger is not None:
            self.ledger.record(
                "car.routed",
                actor="CAR",
                level=int(level),
                level_label=str(level),
                condition=condition.value,
                materials=[i.to_dict() for i in inventory],
                boundaries=boundaries.to_dict(),
                repo_version=materials.repo_version,
                scope_baseline={
                    "revision": baseline.revision,
                    "paths": list(baseline.paths),
                    "modules": list(baseline.modules),
                },
                issues=[i.id for i in issues],
                notes=notes,
            )
        return decision

    # ------------------------------------------------------------------
    # helpers
    # ------------------------------------------------------------------
    def _inventory(self, materials: MaterialSet) -> List[MaterialItem]:
        """Normalise the material set into an inventory of delivered items."""

        items: List[MaterialItem] = []
        seen = set()
        for item in materials.items:
            if item.id in seen:
                continue
            seen.add(item.id)
            items.append(item)
        return items

    def _detect_conflicts(
        self,
        materials: MaterialSet,
        *,
        repair_target: str,
        baseline: ScopeBaseline,
    ) -> List[Issue]:
        """Register source conflicts and unclear expectations as issues.

        "ESR registers conflicts between material sources and the repair
        target as issues, as it does conflicting or unclear behavioral
        expectations." -- Section 3.1
        """

        issues: List[Issue] = []
        contracts: Dict[str, List[MaterialItem]] = {}
        for item in materials.items:
            if item.kind is MaterialKind.CONTRACT:
                contracts.setdefault(item.locator, []).append(item)
        for locator, group in contracts.items():
            digests = {g.digest for g in group if g.digest}
            if len(digests) > 1:
                issues.append(
                    Issue(
                        id=stable_id("issue", "contract-conflict", locator),
                        kind=IssueKind.CONFLICTING_SOURCES,
                        target=repair_target or locator,
                        source=locator,
                        summary=(
                            f"conflicting contract statements for {locator!r}: "
                            f"{len(digests)} distinct versions"
                        ),
                        revision=1,
                        status=IssueStatus.OPEN,
                        premise_keys=(f"contract:{locator}",),
                    )
                )

        structure_items = materials.of_kind(MaterialKind.REPOSITORY_STRUCTURE)
        if structure_items and repair_target:
            structure_text = "\n".join(i.text for i in structure_items)
            if structure_text and repair_target not in structure_text:
                issues.append(
                    Issue(
                        id=stable_id("issue", "target-not-in-structure", repair_target),
                        kind=IssueKind.CONFLICTING_SOURCES,
                        target=repair_target,
                        source=structure_items[0].locator,
                        summary=(
                            f"repair target {repair_target!r} is not mentioned in the "
                            "repository structure material"
                        ),
                        revision=1,
                        status=IssueStatus.OPEN,
                    )
                )

        if not baseline.paths and not baseline.plan_text:
            issues.append(
                Issue(
                    id=stable_id("issue", "empty-scope", repair_target),
                    kind=IssueKind.AMBIGUOUS_CONTRACT,
                    target=repair_target,
                    source="requirements",
                    summary=(
                        "no planned scope could be derived from the sources; "
                        "read-only exploration is permitted but the scope must be "
                        "clear before writing"
                    ),
                    revision=1,
                    status=IssueStatus.OPEN,
                )
            )
        return issues


def _modules_of(paths: Sequence[str]) -> Tuple[str, ...]:
    from .model import module_of

    return tuple(sorted({module_of(p) for p in paths}))


def _default_plan_text(requirements: Sequence[str]) -> str:
    return "\n".join(str(r) for r in requirements)
