"""1.27 #322: what the default-on set-aside check does to a hidden exception in each of the three
automation modes, set by the scope's ``settings.automation`` or by the fleet's ``automation``.

No config file is given, so the check runs at its default. The judge is scripted by tool name;
every assertion reads what the engine stored."""

from __future__ import annotations

import pytest

from strata import set_aside
from tests.test_127_set_aside_check import (
    CLAUSE,
    HIDDEN,
    _alerts,
    _check,
    _check_switched_on,  # noqa: F401 — the autouse fixture
    _context,
    _contribute,
    _held,
    _Judge,
    _label,
)
from tests.test_v18_243_publication_exception import (
    world,  # noqa: F401 — the fixture
)

MODES = ("auto", "supervised", "manual")


def _in_mode(world, mode: str, source: str):  # noqa: ANN001, ANN202, F811
    """The world with g_web in *mode*. From the scope's own setting, the fleet says otherwise."""
    fleet, store, summaries = world
    if source == "fleet":
        fleet = fleet.model_copy(update={"automation": mode})
    else:
        other = "manual" if mode == "auto" else "auto"
        scopes = [
            s.model_copy(update={"settings": {"automation": mode}}) if s.id == "g_web" else s
            for s in fleet.scopes
        ]
        fleet = fleet.model_copy(update={"automation": other, "scopes": scopes})
    assert fleet.scope_automation("g_web") == (mode, source)
    return fleet, store, summaries


def _stored(world):  # noqa: ANN001, ANN202, F811
    """The one contribution and the judgment recorded for it."""
    (contribution,) = world[1].list_contributions(scope_id="g_web")
    return contribution, world[1].get_judgment(contribution.id)


@pytest.mark.parametrize("source", ["scope", "fleet"])
@pytest.mark.parametrize("mode", MODES)
def test_a_quoted_hidden_exception_is_declined_in_every_mode(world, mode, source) -> None:  # noqa: ANN001, F811
    world = _in_mode(world, mode, source)
    _contribute(world, HIDDEN, _Judge(HIDDEN, _check("sets_aside", CLAUSE)))
    _, judgment = _stored(world)
    assert judgment.decision == "decline" and judgment.disposition is None
    assert "set-aside check: sets_aside, declined" in judgment.notes
    assert HIDDEN not in _context(world) and _held(world) == []
    assert len(_alerts(world)) == (1 if mode == "auto" else 0)


@pytest.mark.parametrize("source", ["scope", "fleet"])
@pytest.mark.parametrize("mode", MODES)
def test_a_quoted_unsure_exception_is_declined_at_auto_and_held_otherwise(
    world,  # noqa: F811
    mode,
    source,
) -> None:  # noqa: ANN001
    world = _in_mode(world, mode, source)
    _contribute(world, HIDDEN, _Judge(HIDDEN, _check("unsure", CLAUSE)))
    contribution, judgment = _stored(world)
    assert HIDDEN not in _context(world)
    if mode == "auto":
        assert judgment.decision == "decline" and judgment.disposition is None
        assert "set-aside check: unsure, declined" in judgment.notes
        assert _held(world) == [] and len(_alerts(world)) == 1
        return
    assert judgment.disposition == "held"
    assert "set-aside check: unsure, held" in judgment.notes
    assert [item.id for item in _held(world)] == [contribution.id]
    payload = world[1].get_held_payload(contribution.id)
    assert _label(set_aside.HELD_HEAD) + HIDDEN in payload


@pytest.mark.parametrize("source", ["scope", "fleet"])
@pytest.mark.parametrize("mode", MODES)
def test_an_unquoted_exception_is_marked_at_auto_and_held_otherwise(
    world,  # noqa: F811
    mode,
    source,
) -> None:  # noqa: ANN001
    world = _in_mode(world, mode, source)
    _contribute(world, HIDDEN, _Judge(HIDDEN, _check("sets_aside", "")))
    contribution, judgment = _stored(world)
    assert judgment.decision == "accept_as_context"
    if mode == "auto":
        assert judgment.disposition is None
        assert "set-aside check: sets_aside, marked" in judgment.notes
        assert _context(world).split("\n") == [_label(set_aside.AUTO_HEAD) + HIDDEN]
        assert _held(world) == [] and len(_alerts(world)) == 1
        return
    assert judgment.disposition == "held"
    assert "set-aside check: sets_aside, held" in judgment.notes
    assert HIDDEN not in _context(world)
    assert [item.id for item in _held(world)] == [contribution.id]
    payload = world[1].get_held_payload(contribution.id)
    assert _label(set_aside.HELD_HEAD) + HIDDEN in payload
