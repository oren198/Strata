"""1.27 ships the set-aside check off (#322: limit 2 of the live measurement was not met).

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
OFF = '[judge]\nset_aside_check = "off"\n'
MARKS = ("Sets aside part of", "May set aside part of", "Needs you:")


def test_the_shipped_default_is_off_for_a_new_install_and_a_1_26_config(tmp_path) -> None:  # noqa: ANN001
    assert memory_settings.SET_ASIDE_CHECK.default == "off"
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
def test_with_no_key_the_judge_sees_the_same_calls_as_with_off(world, tmp_path, level) -> None:  # noqa: ANN001, F811, E501
    unset = _Judge(HIDDEN, _check("sets_aside", CLAUSE))
    _contribute(_at(world, level), HIDDEN, unset, _config(tmp_path, A_1_26_CONFIG))
    off = _Judge(HIDDEN, _check("sets_aside", CLAUSE))
    _contribute(_at(world, level), HIDDEN, off, _config(tmp_path, OFF))
    assert unset.tools() == off.tools()


def test_with_no_key_a_publication_is_not_checked(world) -> None:  # noqa: ANN001, F811
    judge = _Judge(HIDDEN, _check("sets_aside", CLAUSE))
    outcome, _ = _publish(world, HIDDEN, "context", judge)
    assert "check_set_aside" not in judge.tools()
    assert outcome.decision != "decline" and any(HIDDEN in item.content for item in _face(world))
