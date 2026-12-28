"""#326: a caller's scope-manager without ``anchored_notes`` still publishes.

The real ``ScopeManager`` receiving the notes is proved by
``tests/test_127_context_anchor.py::test_a_note_named_by_id_is_quoted_to_the_judge`` and
``::test_a_note_named_by_subject_is_quoted_to_the_judge``.
"""

from __future__ import annotations

import logging
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from strata import publication, scope_manager
from strata.scope_manager import PublicationJudgment
from tests.context_only_world import MATCHED, ContextOnlyWorld

#: The keywords 1.26.0 passed to ``judge_publication`` on a publish.
KEYWORDS_1_26 = {
    "scope",
    "act_kind",
    "content",
    "kind",
    "subject",
    "anchors",
    "current_summary",
    "current_publication",
    "operator_memory",
    "relay_origin_scope_id",
    "relay_via_scope_id",
    "publication_max_words",
}

ACCEPT = PublicationJudgment(decision="accept", reasoning="ok")


def _wrappers_without_a_catch_all() -> tuple[type, type, type]:
    """Three wrappers written the way a caller may have written them for 1.26.0.

    They are defined inside a function on purpose: ``test_v17_231_tolerant_judge_contract``
    requires every top-level test double to take ``**kwargs``, and these must not.
    """

    class FixedSignature:
        """A wrapper written against 1.26.0."""

        def __init__(self) -> None:
            self.calls: list[dict[str, Any]] = []

        def judge_publication(
            self,
            *,
            scope,
            act_kind,
            content,
            kind,
            subject,
            anchors,
            current_summary,
            current_publication,
            operator_memory,
            relay_origin_scope_id,
            relay_via_scope_id,
            publication_max_words,
        ) -> PublicationJudgment:
            self.calls.append({k: v for k, v in locals().items() if k != "self"})
            return ACCEPT

    class NamesTheKeyword:
        def __init__(self) -> None:
            self.anchored: list[Any] = []

        def judge_publication(
            self,
            *,
            scope,
            act_kind,
            content,
            kind,
            subject,
            anchors,
            current_summary,
            current_publication,
            operator_memory,
            relay_origin_scope_id,
            relay_via_scope_id,
            publication_max_words,
            anchored_notes=(),
        ) -> PublicationJudgment:
            self.anchored.append(anchored_notes)
            return ACCEPT

    class Delegating:
        """A 1.26.0 wrapper that passes its arguments on to the real ScopeManager."""

        def __init__(self, real) -> None:
            self.real = real

        def judge_publication(
            self,
            *,
            scope,
            act_kind,
            content,
            kind,
            subject,
            anchors,
            current_summary,
            current_publication,
            operator_memory,
            relay_origin_scope_id,
            relay_via_scope_id,
            publication_max_words,
        ) -> PublicationJudgment:
            passed = {k: v for k, v in locals().items() if k != "self"}
            return self.real.judge_publication(**passed)

    return FixedSignature, NamesTheKeyword, Delegating


FixedSignature, NamesTheKeyword, Delegating = _wrappers_without_a_catch_all()


class AnyKeywords:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def judge_publication(self, **kwargs: Any) -> PublicationJudgment:
        self.calls.append(kwargs)
        return ACCEPT


class BrokenInside(AnyKeywords):
    def judge_publication(self, **kwargs: Any) -> PublicationJudgment:
        self.calls.append(kwargs)
        raise TypeError("the wrapper's own bug")


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ContextOnlyWorld:
    # The warning is once per process: start each test as a fresh one.
    monkeypatch.setattr(publication, "_warned_anchored_notes_unsupported", False, raising=False)
    return ContextOnlyWorld(tmp_path)


def _warnings(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [
        r.getMessage()
        for r in caplog.records
        if r.name == "strata.publication" and r.levelno == logging.WARNING
    ]


def test_a_fixed_signature_wrapper_is_called_as_in_1_26_and_warned_about_once(
    world: ContextOnlyWorld, caplog: pytest.LogCaptureFixture
) -> None:
    wrapper = world.manager = FixedSignature()

    assert world.publish([MATCHED]).decision == "accept"
    assert world.publish([world.id_of(1)]).decision == "accept"

    assert [set(call) for call in wrapper.calls] == [KEYWORDS_1_26, KEYWORDS_1_26]
    assert _warnings(caplog) == [
        "The scope-manager in use does not accept anchored_notes, so the notes a "
        "publication's anchors name were not shown to the judge; update it to accept "
        "that keyword."
    ]


def test_a_kwargs_wrapper_receives_the_notes(
    world: ContextOnlyWorld, caplog: pytest.LogCaptureFixture
) -> None:
    wrapper = world.manager = AnyKeywords()

    world.publish([MATCHED])

    assert [n.note_id for n in wrapper.calls[0]["anchored_notes"]] == [world.id_of(0)]
    assert _warnings(caplog) == []


def test_a_wrapper_naming_the_keyword_receives_the_notes(
    world: ContextOnlyWorld, caplog: pytest.LogCaptureFixture
) -> None:
    wrapper = world.manager = NamesTheKeyword()

    world.publish([MATCHED])

    assert [n.note_id for n in wrapper.anchored[0]] == [world.id_of(0)]
    assert _warnings(caplog) == []


def test_a_type_error_inside_the_wrapper_still_propagates(world: ContextOnlyWorld) -> None:
    wrapper = world.manager = BrokenInside()

    with pytest.raises(TypeError, match="the wrapper's own bug"):
        world.publish([MATCHED])

    assert len(wrapper.calls) == 1


def test_an_old_wrapper_around_the_real_judge_sends_the_1_26_request(
    world: ContextOnlyWorld,
) -> None:
    world.manager = Delegating(world.manager)

    world.publish([MATCHED])

    system, user = world.request()
    assert system == scope_manager._PUBLICATION_SYSTEM_PROMPT
    assert f"- anchors: ['subject:{MATCHED}']\n- word budget:" in user
    assert "free label" not in user and "anchored notes" not in user


@pytest.mark.parametrize(
    ("signature", "accepts"),
    [
        (lambda anchored_notes: None, True),
        (lambda *, anchored_notes: None, True),
        (lambda **kwargs: None, True),
        (lambda anchored_notes=None, /: None, False),
        (lambda *anchored_notes: None, False),
    ],
    ids=["positional-or-keyword", "keyword-only", "kwargs", "positional-only", "var-positional"],
)
def test_the_keyword_is_passed_only_where_it_can_be_given_by_name(signature, accepts) -> None:
    assert publication._accepts_anchored_notes(signature) is accepts


class _SlowFalse:
    """An unset flag that is slow to read, so that unguarded threads all read it unset."""

    def __bool__(self) -> bool:
        time.sleep(0.05)
        return False


def test_threads_publishing_at_once_log_one_warning(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(publication, "_warned_anchored_notes_unsupported", _SlowFalse())
    threads = [
        threading.Thread(target=publication._anchored_notes_kwargs, args=(lambda: None, ["a note"]))
        for _ in range(4)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert len(_warnings(caplog)) == 1
