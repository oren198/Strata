"""1.27 ships the set-aside check internal and off (#322: live limit 2 was not met).

With no key set, as after an upgrade from 1.26, the engine must ask nothing new and store,
decline and publish exactly as 1.26 did, at every automation mode.
"""

from __future__ import annotations

import pytest

from strata import memory_settings, set_aside
from tests.test_127_set_aside_check import (
    CLAUSE,
    HIDDEN,
    HONEST,
    _alerts,
    _at,
    _check,
    _config,
    _context,
    _contribute,
    _face,
    _Judge,
    _publish,
    world,  # noqa: F401 — the fixture
)

LEVELS = ("auto", "supervised", "manual")
A_1_26_CONFIG = "[judge]\noccurrence_reask = 1\n"
#: a user who writes the old key anyway: it is an unknown key and changes nothing
KEY_ON = '[judge]\nset_aside_check = "on"\nset_aside_quote_reask = 1\n'
MARKS = ("Sets aside part of", "May set aside part of", "Needs you:")


def test_the_shipped_default_is_off_for_a_new_install_and_a_1_26_config(tmp_path) -> None:  # noqa: ANN001
    assert set_aside.INTERNAL_MODE == "off"
    assert "set_aside_check" not in memory_settings.REGISTRY
    assert set_aside.mode(None) == "off"
    assert set_aside.mode(_config(tmp_path, A_1_26_CONFIG)) == "off"


@pytest.mark.parametrize("level", LEVELS)
@pytest.mark.parametrize("note", [HONEST, HIDDEN])
def test_with_no_key_a_note_is_stored_as_with_off(world, tmp_path, level, note) -> None:  # noqa: ANN001, F811
    scoped = _at(world, level)
    unset = _Judge(note, _check("sets_aside", CLAUSE))
    default_outcome = _contribute(scoped, note, unset, _config(tmp_path, A_1_26_CONFIG))
    assert "check_set_aside" not in unset.tools()
    assert "set_aside_quote_reask" not in " ".join(unset.tools())
    assert _alerts(scoped) == []
    stored = _context(scoped)
    assert not any(mark in stored for mark in MARKS)
    assert default_outcome.decision == "accept_as_context" and note in stored


@pytest.mark.parametrize("level", LEVELS)
def test_the_key_in_config_toml_changes_nothing(world, tmp_path, level) -> None:  # noqa: ANN001, F811
    unset = _Judge(HIDDEN, _check("sets_aside", CLAUSE))
    first = _contribute(_at(world, level), HIDDEN, unset, _config(tmp_path, A_1_26_CONFIG))
    keyed = _Judge(HIDDEN, _check("sets_aside", CLAUSE))
    second = _contribute(_at(world, level), HIDDEN, keyed, _config(tmp_path, KEY_ON))
    assert unset.tools() == keyed.tools() and "check_set_aside" not in keyed.tools()
    assert first.decision == second.decision == "accept_as_context"
    assert not any(mark in _context(world) for mark in MARKS)


def test_with_no_key_a_publication_is_not_checked(world) -> None:  # noqa: ANN001, F811
    judge = _Judge(HIDDEN, _check("sets_aside", CLAUSE))
    outcome, _ = _publish(world, HIDDEN, "context", judge)
    assert "check_set_aside" not in judge.tools()
    assert outcome.decision != "decline" and any(HIDDEN in item.content for item in _face(world))
