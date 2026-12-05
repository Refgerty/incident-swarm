"""Autonomy ladder and human approval policy (SPEC "policy.py").

Under the "earned" profile a reversible action starts at APPROVAL; each clean
approved success advances a streak and, once the streak reaches
``promote_after``, the action is promoted to AUTO. Under the "first" profile it
starts at AUTO. Either way a failure at AUTO demotes it back to APPROVAL, and
customer-data and irreversible actions never leave APPROVAL.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from typing import Protocol

from .actions import RISK_REVERSIBLE, get_actions
from .model import ActionProposal, GroundTruth

AUTO = "auto"
APPROVAL = "approval"
DENY = "deny"

_LEVELS = (AUTO, APPROVAL, DENY)
_DEFAULT_PROMOTE_AFTER = 3

AUTONOMY_EARNED = "earned"  # reversible actions ask a person until they earn AUTO
AUTONOMY_FIRST = "first"  # reversible actions run at once; a failure at AUTO demotes them
AUTONOMY_PROFILES = (AUTONOMY_EARNED, AUTONOMY_FIRST)


@dataclass(frozen=True)
class LadderEntry:
    """Autonomy state of one action type."""

    level: str
    streak: int = 0
    promotions: int = 0
    demotions: int = 0


@dataclass(frozen=True)
class Ladder:
    """Immutable map from action name to its autonomy state."""

    entries: tuple[tuple[str, LadderEntry], ...]
    promote_after: int = _DEFAULT_PROMOTE_AFTER

    def level_for(self, action: str) -> str:
        for name, entry in self.entries:
            if name == action:
                return entry.level
        return APPROVAL

    def record(self, action: str, level_used: str, success: bool) -> "Ladder":
        spec = get_actions().get(action)
        if spec is not None and spec.risk != RISK_REVERSIBLE:
            return Ladder(entries=self.entries, promote_after=self.promote_after)
        current = self._entry(action)
        updated = _transition(current, level_used, success, self.promote_after)
        entries = dict(self.entries)
        entries[action] = updated
        return Ladder(entries=tuple(sorted(entries.items())), promote_after=self.promote_after)

    def to_json(self) -> str:
        payload = {
            "promote_after": self.promote_after,
            "entries": {
                name: {
                    "level": entry.level,
                    "streak": entry.streak,
                    "promotions": entry.promotions,
                    "demotions": entry.demotions,
                }
                for name, entry in self.entries
            },
        }
        return json.dumps(payload, sort_keys=True)

    @staticmethod
    def from_json(text: str) -> "Ladder":
        data = json.loads(text)
        if not isinstance(data, dict):
            raise ValueError("ladder JSON must be an object")
        promote_after = data.get("promote_after", _DEFAULT_PROMOTE_AFTER)
        if not _is_int(promote_after):
            raise ValueError("promote_after must be an integer")
        raw_entries = data.get("entries", {})
        if not isinstance(raw_entries, dict):
            raise ValueError("entries must be an object")
        entries: list[tuple[str, LadderEntry]] = []
        for name, raw in raw_entries.items():
            if not isinstance(name, str) or not isinstance(raw, dict):
                raise ValueError("each ladder entry must be an object keyed by action name")
            level = raw.get("level", APPROVAL)
            if level not in _LEVELS:
                raise ValueError(f"invalid level for {name!r}: {level!r}")
            counters = tuple(raw.get(key, 0) for key in ("streak", "promotions", "demotions"))
            if not all(_is_int(value) and value >= 0 for value in counters):
                raise ValueError(f"invalid counters for {name!r}")
            entries.append(
                (
                    name,
                    LadderEntry(
                        level=level,
                        streak=counters[0],
                        promotions=counters[1],
                        demotions=counters[2],
                    ),
                )
            )
        return Ladder(entries=tuple(sorted(entries)), promote_after=promote_after)

    def _entry(self, action: str) -> LadderEntry:
        for name, entry in self.entries:
            if name == action:
                return entry
        return LadderEntry(level=APPROVAL)


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _transition(
    entry: LadderEntry, level_used: str, success: bool, promote_after: int
) -> LadderEntry:
    if success:
        if level_used != APPROVAL:
            return entry
        streak = entry.streak + 1
        if streak >= promote_after:
            return LadderEntry(
                level=AUTO,
                streak=0,
                promotions=entry.promotions + 1,
                demotions=entry.demotions,
            )
        return replace(entry, streak=streak)
    if level_used == AUTO:
        return LadderEntry(
            level=APPROVAL,
            streak=0,
            promotions=entry.promotions,
            demotions=entry.demotions + 1,
        )
    return replace(entry, streak=0)


def initial_ladder(promote_after: int = _DEFAULT_PROMOTE_AFTER, start_level: str = APPROVAL) -> Ladder:
    """Fresh ladder: reversible actions at ``start_level``, the rest always at APPROVAL."""
    actions = get_actions()
    entries = tuple(
        (
            name,
            LadderEntry(level=start_level if spec.risk == RISK_REVERSIBLE else APPROVAL),
        )
        for name, spec in sorted(actions.items())
    )
    return Ladder(entries=entries, promote_after=promote_after)


def ladder_for(profile: str, promote_after: int = _DEFAULT_PROMOTE_AFTER) -> Ladder:
    """The starting ladder of an autonomy profile.

    Under both profiles actions that touch customer data or cannot be undone always ask a person;
    canary, verification, rollback, budgets and the kill switch guard everything else.
    """
    if profile == AUTONOMY_EARNED:
        return initial_ladder(promote_after)
    if profile == AUTONOMY_FIRST:
        return initial_ladder(promote_after, start_level=AUTO)
    raise ValueError(
        f"unknown autonomy profile {profile!r}; use one of: {', '.join(AUTONOMY_PROFILES)}"
    )


def decide(ladder: Ladder, action: str) -> str:
    """Policy level for one action: unknown -> DENY, non-reversible -> APPROVAL, else ladder."""
    spec = get_actions().get(action)
    if spec is None:
        return DENY
    if spec.risk != RISK_REVERSIBLE:
        return APPROVAL
    return ladder.level_for(action)


class Approver(Protocol):
    """A human (or simulated human) that answers approval requests.

    ``True`` approves, ``False`` denies, ``None`` means no answer yet (the ticket waits).
    """

    def decide(self, proposal: ActionProposal) -> bool | None:
        ...


@dataclass(frozen=True)
class AlwaysApprove:
    """Approver that grants every request (offline demos and tests)."""

    def decide(self, proposal: ActionProposal) -> bool:
        return True


@dataclass(frozen=True)
class NeverApprove:
    """Approver that denies every request."""

    def decide(self, proposal: ActionProposal) -> bool:
        return False


@dataclass(frozen=True)
class SimulatedHuman:
    """Approves exactly the ground-truth action on ground-truth hosts."""

    truth: GroundTruth

    def decide(self, proposal: ActionProposal) -> bool:
        return proposal.action == self.truth.action and proposal.host in self.truth.hosts
