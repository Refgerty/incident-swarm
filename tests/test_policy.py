"""Tests for incident_swarm.policy (SPEC "policy.py")."""

from __future__ import annotations

import json

import pytest

from incident_swarm.actions import RISK_REVERSIBLE, get_actions
from incident_swarm.model import ActionProposal, GroundTruth
from incident_swarm.policy import (
    APPROVAL,
    AUTO,
    DENY,
    AlwaysApprove,
    Ladder,
    LadderEntry,
    NeverApprove,
    SimulatedHuman,
    decide,
    initial_ladder,
)


def _entry(ladder: Ladder, action: str) -> LadderEntry:
    return dict(ladder.entries)[action]


def _proposal(action: str = "renew_cert", host: str = "host-001") -> ActionProposal:
    return ActionProposal(action=action, host=host)


def test_level_constants() -> None:
    assert (AUTO, APPROVAL, DENY) == ("auto", "approval", "deny")


def test_initial_ladder_covers_every_action() -> None:
    ladder = initial_ladder()

    assert ladder.promote_after == 3
    assert [name for name, _ in ladder.entries] == sorted(get_actions())
    for name in get_actions():
        assert ladder.level_for(name) == APPROVAL
        assert _entry(ladder, name).streak == 0
        assert decide(ladder, name) == APPROVAL

    automated = initial_ladder(start_level=AUTO)
    for name, spec in get_actions().items():
        expected = AUTO if spec.risk == RISK_REVERSIBLE else APPROVAL
        assert automated.level_for(name) == expected
        assert decide(automated, name) == expected


def test_decide_denies_unknown_actions() -> None:
    ladder = initial_ladder()
    assert decide(ladder, "launch_missiles") == DENY


def test_decide_keeps_customer_data_and_irreversible_at_approval() -> None:
    ladder = initial_ladder()
    for _ in range(10):
        ladder = ladder.record("restore_customer_volume", APPROVAL, True)
        ladder = ladder.record("reimage_host", APPROVAL, True)

    assert decide(ladder, "restore_customer_volume") == APPROVAL
    assert decide(ladder, "reimage_host") == APPROVAL
    for name in ("restore_customer_volume", "reimage_host"):
        entry = _entry(ladder, name)
        assert entry.level == APPROVAL
        assert entry.promotions == 0
        assert entry.streak == 0


def test_three_approved_successes_promote_to_auto() -> None:
    ladder = initial_ladder()

    first = ladder.record("grow_volume", APPROVAL, True)
    second = first.record("grow_volume", APPROVAL, True)
    third = second.record("grow_volume", APPROVAL, True)

    assert _entry(first, "grow_volume").streak == 1
    assert _entry(second, "grow_volume").streak == 2
    promoted = _entry(third, "grow_volume")
    assert promoted.level == AUTO
    assert promoted.streak == 0
    assert promoted.promotions == 1
    assert decide(third, "grow_volume") == AUTO


def test_failure_at_auto_demotes() -> None:
    ladder = initial_ladder()
    for _ in range(3):
        ladder = ladder.record("set_mtu", APPROVAL, True)
    assert decide(ladder, "set_mtu") == AUTO

    demoted = ladder.record("set_mtu", AUTO, False)

    entry = _entry(demoted, "set_mtu")
    assert entry.level == APPROVAL
    assert entry.streak == 0
    assert entry.demotions == 1
    assert decide(demoted, "set_mtu") == APPROVAL


def test_failure_at_approval_resets_the_streak() -> None:
    ladder = initial_ladder()
    ladder = ladder.record("renew_cert", APPROVAL, True)
    ladder = ladder.record("renew_cert", APPROVAL, True)

    failed = ladder.record("renew_cert", APPROVAL, False)

    entry = _entry(failed, "renew_cert")
    assert entry.level == APPROVAL
    assert entry.streak == 0
    assert entry.demotions == 0
    assert decide(failed, "renew_cert") == APPROVAL


def test_record_returns_a_new_ladder_and_keeps_the_old_one() -> None:
    ladder = initial_ladder()
    before_entries = ladder.entries

    recorded = ladder.record("grow_volume", APPROVAL, True)

    assert recorded is not ladder
    assert ladder.entries == before_entries
    assert _entry(ladder, "grow_volume").streak == 0
    assert _entry(recorded, "grow_volume").streak == 1


def test_json_round_trip() -> None:
    ladder = initial_ladder(promote_after=2)
    ladder = ladder.record("grow_volume", APPROVAL, True)
    ladder = ladder.record("grow_volume", APPROVAL, True)
    ladder = ladder.record("restart_service", AUTO, False)

    text = ladder.to_json()

    assert json.loads(text)["promote_after"] == 2
    assert Ladder.from_json(text) == ladder


def test_from_json_defaults() -> None:
    ladder = Ladder.from_json('{"entries": {"grow_volume": {"level": "auto", "streak": 1}}}')

    assert ladder.promote_after == 3
    assert ladder.level_for("grow_volume") == AUTO
    assert _entry(ladder, "grow_volume") == LadderEntry(level=AUTO, streak=1)


@pytest.mark.parametrize(
    "text",
    [
        '"nope"',
        "{}x",
        '{"entries": 5}',
        '{"entries": {"x": {"level": "sometimes"}}}',
        '{"promote_after": "three"}',
    ],
)
def test_from_json_rejects_malformed_input(text: str) -> None:
    with pytest.raises(ValueError):
        Ladder.from_json(text)


def test_simple_approvers() -> None:
    assert AlwaysApprove().decide(_proposal()) is True
    assert NeverApprove().decide(_proposal()) is False


def test_simulated_human_approves_only_the_truth() -> None:
    truth = GroundTruth(kind="cert_expired", hosts=("host-001", "host-002"), action="renew_cert")
    human = SimulatedHuman(truth=truth)

    assert human.decide(_proposal("renew_cert", "host-001")) is True
    assert human.decide(_proposal("renew_cert", "host-002")) is True
    assert human.decide(_proposal("renew_cert", "host-003")) is False
    assert human.decide(_proposal("restart_service", "host-001")) is False
