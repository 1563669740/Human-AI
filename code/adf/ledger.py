"""Append-only traces, time accounting and provenance lookups.

The protocol requires that "the host retains isolated diffs" (Algorithm 1,
line 3), that "action provenance and the stage in which the action started
establish record identity" (Section 3.2.1), and that ending a session records
"unmet obligations, status and traces" (Algorithm 1, line 19).  The ledger is
the single place where those facts are stored.

Every entry is a JSON-serialisable dict, so a session can be replayed later by
the RQ analyses and inspected by an incoming developer at handover.
"""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence

from .model import jsonable

__all__ = ["TimeAccount", "Ledger"]


class TimeAccount:
    """Simulated clock with separate human and machine accounting.

    The evaluation measures (Section 4.2.4):

    * *active developer time*: reading, thinking, acting, checking records
    * *machine runtime*
    * *end-to-end time*: repair initiation to termination

    Time spent solely waiting is excluded from active developer time but does
    advance the end-to-end clock.
    """

    def __init__(self) -> None:
        self.clock: float = 0.0
        self.active_dev_min: float = 0.0
        self.machine_min: float = 0.0
        self.waiting_min: float = 0.0
        self.tokens: int = 0
        self.cost_usd: float = 0.0

    # -- accounting --------------------------------------------------------
    def charge_human(self, minutes: float, reason: str = "") -> None:
        minutes = max(0.0, float(minutes))
        self.active_dev_min += minutes
        self.clock += minutes

    def charge_machine(self, minutes: float, reason: str = "") -> None:
        minutes = max(0.0, float(minutes))
        self.machine_min += minutes
        self.clock += minutes

    def charge_both(self, human_min: float, machine_min: float) -> None:
        self.charge_human(human_min)
        self.charge_machine(machine_min)

    def wait(self, minutes: float) -> None:
        minutes = max(0.0, float(minutes))
        self.waiting_min += minutes
        self.clock += minutes

    def charge_agent(self, tokens: int = 0, cost_usd: float = 0.0) -> None:
        self.tokens += int(tokens)
        self.cost_usd += float(cost_usd)

    # -- views -------------------------------------------------------------
    @property
    def end_to_end_min(self) -> float:
        return self.clock

    def snapshot(self) -> Dict[str, float]:
        return {
            "active_dev_min": round(self.active_dev_min, 3),
            "machine_min": round(self.machine_min, 3),
            "waiting_min": round(self.waiting_min, 3),
            "end_to_end_min": round(self.end_to_end_min, 3),
            "tokens": self.tokens,
            "cost_usd": round(self.cost_usd, 4),
        }


class Ledger:
    """Ordered trace of everything that happened in one session."""

    def __init__(self, session_id: str, clock: Optional[TimeAccount] = None) -> None:
        self.session_id = session_id
        self.clock = clock or TimeAccount()
        self._events: List[Dict[str, Any]] = []
        self._stage = 0
        self._level = 0
        self._counter = 0

    # -- writing -----------------------------------------------------------
    def set_control(self, stage: int, level: int) -> None:
        self._stage = int(stage)
        self._level = int(level)

    def record(self, kind: str, actor: str = "system", **fields: Any) -> Dict[str, Any]:
        self._counter += 1
        event = {
            "seq": self._counter,
            "session_id": self.session_id,
            "at_min": round(self.clock.clock, 3),
            "stage": self._stage,
            "level": self._level,
            "kind": kind,
            "actor": actor,
            "fields": jsonable(fields),
        }
        self._events.append(event)
        return event

    # -- reading -----------------------------------------------------------
    @property
    def events(self) -> Sequence[Dict[str, Any]]:
        return tuple(self._events)

    def __len__(self) -> int:
        return len(self._events)

    def of_kind(self, *kinds: str) -> List[Dict[str, Any]]:
        wanted = set(kinds)
        return [e for e in self._events if e["kind"] in wanted]

    def last(self, kind: str) -> Optional[Dict[str, Any]]:
        for event in reversed(self._events):
            if event["kind"] == kind:
                return event
        return None

    def fields(self, event: Dict[str, Any]) -> Dict[str, Any]:
        return dict(event.get("fields") or {})

    def stage_of_action(self, action_id: str) -> Optional[int]:
        """A record's stage is the stage in which its action *started*."""

        for event in self._events:
            if event["kind"] in ("action.dispatched", "action.completed"):
                if (event["fields"] or {}).get("action_id") == action_id:
                    return int(event["stage"])
        return None

    def actions(self) -> List[Dict[str, Any]]:
        return self.of_kind("action.dispatched")

    def max_stage(self) -> int:
        return max([int(e["stage"]) for e in self._events], default=0)

    # -- export ------------------------------------------------------------
    def digest(self) -> str:
        blob = json.dumps(self._events, sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]

    def to_jsonl(self, path: str | Path) -> Path:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as handle:
            for event in self._events:
                handle.write(json.dumps(event, ensure_ascii=False) + "\n")
        return path

    @classmethod
    def from_jsonl(cls, path: str | Path) -> "Ledger":
        events = [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]
        session_id = events[0]["session_id"] if events else "unknown"
        ledger = cls(session_id)
        ledger._events = events
        ledger._counter = len(events)
        return ledger

    def summary(self) -> Dict[str, Any]:
        by_kind: Dict[str, int] = {}
        for event in self._events:
            by_kind[event["kind"]] = by_kind.get(event["kind"], 0) + 1
        return {
            "session_id": self.session_id,
            "events": len(self._events),
            "by_kind": by_kind,
            "digest": self.digest(),
            "time": self.clock.snapshot(),
        }
