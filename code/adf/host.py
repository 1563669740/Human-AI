"""The host: permissions, isolated diffs, snapshots and check execution.

The host is deliberately separate from ESR and RCS.  It is the only component
allowed to touch the repository, and it enforces the *hard* permissions CAR
fixed: "Neither a change in control level nor a change in the plan or approved
scope can expand those permissions" (Section 3.1).

It also implements the admission check of Algorithm 1, line 5: permissions,
scope, the issue revision, and the required approvals.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Protocol, Sequence, Tuple

from .ledger import Ledger
from .model import (
    Admission,
    ChangeEvent,
    ChangeKind,
    CheckResult,
    CheckSpec,
    Diff,
    FileEdit,
    HostBoundaries,
    ScopeBaseline,
    ScopeReport,
    SlotKind,
    diff_digest,
    module_of,
    stable_id,
)

__all__ = [
    "Repository",
    "VirtualRepository",
    "WorkspaceRepository",
    "CheckRunner",
    "ScriptedCheckRunner",
    "CommandCheckRunner",
    "Host",
    "SCOPE_DRIFT_RATIO",
]

#: "Scope drift meant that proposed edits affected more than 2 times the number
#: of files in a nonempty plan or crossed a planned module boundary."
SCOPE_DRIFT_RATIO = 2.0


class Repository(Protocol):
    """Minimal read/write view of the code under repair."""

    def read(self, path: str) -> str: ...
    def write(self, path: str, content: str) -> None: ...
    def exists(self, path: str) -> bool: ...
    def list_paths(self) -> Sequence[str]: ...


class VirtualRepository:
    """In-memory repository used by the offline demo and the scenario tests."""

    def __init__(self, files: Optional[Dict[str, str]] = None) -> None:
        self.files: Dict[str, str] = dict(files or {})

    def read(self, path: str) -> str:
        if path not in self.files:
            raise FileNotFoundError(path)
        return self.files[path]

    def write(self, path: str, content: str) -> None:
        self.files[path] = content

    def exists(self, path: str) -> bool:
        return path in self.files

    def list_paths(self) -> Sequence[str]:
        return tuple(sorted(self.files))

    def tree_digest(self) -> str:
        digest = hashlib.sha1()
        for path in sorted(self.files):
            digest.update(path.encode())
            digest.update(b"\0")
            digest.update(self.files[path].encode())
            digest.update(b"\0")
        return digest.hexdigest()[:16]


class WorkspaceRepository:
    """A real checkout on disk (one copy per session)."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)

    def _resolve(self, path: str) -> Path:
        candidate = (self.root / path).resolve()
        if self.root.resolve() not in candidate.parents and candidate != self.root.resolve():
            raise PermissionError(f"path escapes the workspace: {path}")
        return candidate

    def read(self, path: str) -> str:
        return self._resolve(path).read_text(encoding="utf-8", errors="replace")

    def write(self, path: str, content: str) -> None:
        target = self._resolve(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")

    def exists(self, path: str) -> bool:
        return self._resolve(path).exists()

    def list_paths(self) -> Sequence[str]:
        paths = []
        for path in self.root.rglob("*"):
            if path.is_file() and ".git" not in path.parts:
                paths.append(str(path.relative_to(self.root)).replace("\\", "/"))
        return tuple(sorted(paths))

    def tree_digest(self) -> str:
        digest = hashlib.sha1()
        for path in self.list_paths():
            digest.update(path.encode())
            digest.update(b"\0")
            digest.update(self.read(path).encode())
            digest.update(b"\0")
        return digest.hexdigest()[:16]


class CheckRunner(Protocol):
    """Executes a check definition and returns its result."""

    def __call__(self, spec: CheckSpec, snapshot_id: str) -> CheckResult: ...


@dataclass
class ScriptedCheckRunner:
    """Deterministic stand-in for a test runner.

    ``verdict`` receives ``(spec, snapshot_id)`` and returns ``True`` when the
    check passes.  This is what the offline demo and the scenario tests use;
    real sessions plug a :class:`CommandCheckRunner` in instead.
    """

    verdict: Callable[[CheckSpec, str], bool]
    machine_min: float = 0.0

    def __call__(self, spec: CheckSpec, snapshot_id: str) -> CheckResult:
        passed = bool(self.verdict(spec, snapshot_id))
        return CheckResult(
            id=stable_id("res", spec.id, snapshot_id, passed),
            spec_id=spec.id,
            kind=spec.kind,
            passed=passed,
            snapshot_id=snapshot_id,
            dependencies=tuple(spec.test_ids),
            machine_min=self.machine_min,
            output="pass" if passed else "fail",
        )


@dataclass
class CommandCheckRunner:
    """Runs a real command inside the repository and parses its exit status."""

    repository: Repository
    workdir: Optional[str] = None
    timeout_s: int = 1800
    machine_min: float = 0.0

    def __call__(self, spec: CheckSpec, snapshot_id: str) -> CheckResult:
        import time

        command = " ".join(spec.test_ids[0].split(";")) if spec.test_ids else "pytest -q"
        started = time.time()
        try:
            completed = subprocess.run(
                command,
                shell=True,
                cwd=self.workdir,
                capture_output=True,
                text=True,
                timeout=self.timeout_s,
            )
            passed = completed.returncode == 0
            output = (completed.stdout or "") + (completed.stderr or "")
        except subprocess.TimeoutExpired as exc:  # pragma: no cover - environment dependent
            passed = False
            output = f"timeout: {exc}"
        elapsed_min = max(0.0, (time.time() - started) / 60.0)
        return CheckResult(
            id=stable_id("res", spec.id, snapshot_id, passed),
            spec_id=spec.id,
            kind=spec.kind,
            passed=passed,
            snapshot_id=snapshot_id,
            dependencies=tuple(spec.test_ids),
            machine_min=elapsed_min or self.machine_min,
            output=output[-4000:],
        )


class Host:
    """Owns the repository, the snapshot sequence and the isolated diffs."""

    def __init__(
        self,
        repository: Repository,
        boundaries: HostBoundaries,
        *,
        ledger: Optional[Ledger] = None,
        check_runner: Optional[CheckRunner] = None,
    ) -> None:
        self.repository = repository
        self.boundaries = boundaries
        self.ledger = ledger
        self.check_runner = check_runner
        self.snapshot_id: str = repository.tree_digest()  # type: ignore[attr-defined]
        self.isolated: Dict[str, Diff] = {}
        self.applied: List[Tuple[str, Diff]] = []
        self.denied: List[Admission] = []

    # ------------------------------------------------------------------
    # reads
    # ------------------------------------------------------------------
    def read(self, path: str) -> str:
        if not self.boundaries.readable(path):
            raise PermissionError(f"read outside host permissions: {path}")
        return self.repository.read(path)

    def exists(self, path: str) -> bool:
        return self.repository.exists(path)

    def list_paths(self) -> Sequence[str]:
        return self.repository.list_paths()

    def module_tree(self) -> Dict[str, List[str]]:
        """A small repository structure map, the high-context material."""

        tree: Dict[str, List[str]] = {}
        for path in self.repository.list_paths():
            tree.setdefault(module_of(path), []).append(path)
        return {module: sorted(paths) for module, paths in sorted(tree.items())}

    # ------------------------------------------------------------------
    # isolated diffs
    # ------------------------------------------------------------------
    def propose(self, diff: Diff) -> Diff:
        """Keep a candidate change isolated until it is admitted."""

        diff_id = diff.id or diff_digest(diff)
        stored = Diff(edits=diff.edits, rationale=diff.rationale, id=diff_id)
        self.isolated[diff_id] = stored
        if self.ledger is not None:
            self.ledger.record(
                "host.diff_isolated",
                actor="host",
                diff=stored.to_dict(),
                snapshot=self.snapshot_id,
            )
        return stored

    def scope_report(self, diff: Diff, scope: Optional[ScopeBaseline]) -> ScopeReport:
        """Compare a candidate change with the planned scope."""

        reasons: List[str] = []
        unauthorized = [p for p in diff.paths if not self.boundaries.writable(p)]
        if unauthorized:
            reasons.append(f"paths outside the write boundary: {unauthorized}")
        if scope is None or not scope.paths:
            return ScopeReport(
                within_scope=not unauthorized,
                ratio_to_plan=float("inf") if diff.n_files else 0.0,
                crossed_module_boundary=False,
                unauthorized_paths=tuple(unauthorized),
                reasons=tuple(reasons + (["plan is empty: scope must be clear before writing"] if diff.n_files else [])),
            )
        ratio = diff.n_files / max(1, scope.file_count)
        planned_modules = set(scope.modules)
        new_modules = [m for m in diff.modules if planned_modules and m not in planned_modules]
        crossed = bool(new_modules)
        over_ratio = ratio > SCOPE_DRIFT_RATIO
        if over_ratio:
            reasons.append(
                f"change touches {diff.n_files} file(s), more than {SCOPE_DRIFT_RATIO}x the "
                f"{scope.file_count} file(s) in the plan"
            )
        if crossed:
            reasons.append(f"change crosses planned module boundaries: {new_modules}")
        return ScopeReport(
            within_scope=not unauthorized and not over_ratio and not crossed,
            ratio_to_plan=ratio,
            crossed_module_boundary=crossed,
            unauthorized_paths=tuple(unauthorized),
            reasons=tuple(reasons),
        )

    def admit(
        self,
        diff: Diff,
        *,
        scope: Optional[ScopeBaseline],
        scope_revision: int = 0,
        approval_ids: Sequence[str] = (),
        unresolved_issues: Sequence[str] = (),
        disputed_targets: Sequence[str] = (),
        issue_revision: int = 0,
        current_issue_revision: int = 0,
        require_approval: bool = False,
        level: int = 0,
    ) -> Admission:
        """Decide whether a candidate change may be written.

        Checks, in the order of Algorithm 1, line 5: permissions and scope,
        the issue revision, and the required approvals.  A change that relies
        on a disputed judgment is suspended.
        """

        report = self.scope_report(diff, scope)
        reasons = list(report.reasons)
        requires_review = False

        if any(p in disputed_targets for p in diff.paths) or (
            disputed_targets and any(t in " ".join(diff.paths) for t in disputed_targets)
        ):
            requires_review = True
            reasons.append("edits relying on a disputed judgment are suspended until review")

        if current_issue_revision and issue_revision and issue_revision < current_issue_revision:
            requires_review = True
            reasons.append(
                f"change was prepared against issue revision r{issue_revision}, current r{current_issue_revision}"
            )

        if require_approval and not approval_ids:
            requires_review = True
            reasons.append("no current approval covers this write")

        denied_for_permissions = bool(report.unauthorized_paths)
        admitted = (
            not denied_for_permissions
            and report.within_scope
            and not requires_review
            and not unresolved_issues
        )
        if unresolved_issues and report.within_scope:
            reasons.append(f"{len(unresolved_issues)} unresolved issue(s) block edits relying on the plan")

        admission = Admission(
            admitted=admitted,
            diff_id=diff.id,
            reasons=tuple(reasons),
            requires_review=requires_review,
            disputed_issue_ids=tuple(unresolved_issues) if requires_review else (),
            approval_ids=tuple(approval_ids),
            snapshot_id=self.snapshot_id,
        )
        if self.ledger is not None:
            self.ledger.record(
                "host.admission_checked",
                actor="host",
                level=level,
                admission=admission.to_dict(),
                scope=report.to_dict(),
            )
        if not admitted:
            self.denied.append(admission)
        return admission

    def apply(self, diff: Diff, *, stage_id: int = 0) -> Tuple[str, ChangeEvent]:
        """Write an admitted diff and return the new snapshot and change event."""

        paths: List[str] = []
        for edit in diff.edits:
            if not self.boundaries.writable(edit.path):
                raise PermissionError(f"write outside host permissions: {edit.path}")
            self.repository.write(edit.path, edit.after)
            paths.append(edit.path)
        self.applied.append((self.snapshot_id, diff))
        previous = self.snapshot_id
        self.snapshot_id = self.repository.tree_digest()  # type: ignore[attr-defined]
        event = ChangeEvent(
            id=stable_id("chg", "write", diff.id, previous, self.snapshot_id),
            kind=ChangeKind.CODE,
            description=f"applied {diff.describe()}",
            paths=tuple(paths),
            modules=tuple(sorted({module_of(p) for p in paths})),
            snapshot_id=self.snapshot_id,
            stage_id=stage_id,
        )
        if self.ledger is not None:
            self.ledger.record(
                "host.diff_applied",
                actor="host",
                diff=diff.to_dict(),
                snapshot_before=previous,
                snapshot_after=self.snapshot_id,
                stage=stage_id,
            )
        return self.snapshot_id, event

    # ------------------------------------------------------------------
    # checks
    # ------------------------------------------------------------------
    def run_check(self, spec: CheckSpec, snapshot_id: Optional[str] = None) -> CheckResult:
        snapshot_id = snapshot_id or self.snapshot_id
        if self.check_runner is None:
            raise RuntimeError(
                "no check runner configured: supply a ScriptedCheckRunner or a CommandCheckRunner"
            )
        result = self.check_runner(spec, snapshot_id)
        if result.snapshot_id != snapshot_id:
            result = CheckResult(
                id=result.id,
                spec_id=result.spec_id,
                kind=result.kind,
                passed=result.passed,
                snapshot_id=snapshot_id,
                dependencies=result.dependencies,
                machine_min=result.machine_min,
                human_min=result.human_min,
                output=result.output,
                executable=result.executable,
            )
        if self.ledger is not None:
            self.ledger.record(
                "host.check_run",
                actor="host",
                check=result.to_dict(),
            )
        return result

    # ------------------------------------------------------------------
    # export
    # ------------------------------------------------------------------
    def export(self, directory: str | Path) -> Path:
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        for diff_id, diff in self.isolated.items():
            target = directory / f"{diff_id}.diff"
            target.write_text(render_unified_diff(diff), encoding="utf-8")
        return directory


def render_unified_diff(diff: Diff) -> str:
    """Render a candidate change as a unified diff (for the handover record)."""

    import difflib

    chunks: List[str] = []
    for edit in diff.edits:
        chunks.append(f"--- a/{edit.path}\n+++ b/{edit.path}")
        chunks.extend(
            difflib.unified_diff(
                edit.before.splitlines(),
                edit.after.splitlines(),
                fromfile=f"a/{edit.path}",
                tofile=f"b/{edit.path}",
                lineterm="",
            )
        )
    return "\n".join(chunks)


def copy_workspace(source: str | Path, target: str | Path) -> Path:
    """Create an isolated copy of a checkout for one session."""

    target = Path(target)
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(source, target, ignore=shutil.ignore_patterns(".git", "__pycache__", "*.pyc"))
    return target
