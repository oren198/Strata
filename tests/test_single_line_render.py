"""Old rows can hold a line break in a label; nothing rendered gains a line (spec 03a, section 3).

Stored rows stay as written. Each renderer is compared with the same input whose labels were put
on one line by hand: the two renderings must be identical, and a value that is already on one
line must come out exactly as it did before.
"""

from __future__ import annotations

import dataclasses

import pytest

import strata.scope_manager as sm
from strata.operator import OperatorItem, _render_operator_layer
from strata.publication import PublishedItem, _render_publication
from strata.record_store import Contribution, ContributorRef, RecentContribution
from strata.summary_store import Directive, ScopeSummary, _render_summary

BAD = "x\ny\r\nz\x85w\u2028v\x00u"
GOOD = "x y z w v u"
TS = "2026-10-04T09:00:00+00:00"


def _directive(label: str) -> Directive:
    return Directive(
        id="c_1",
        content="Ship on Tuesdays.",
        subject=label,
        source_scope_id="g_a",
        source_skill=label,
        created_at=TS,
    )


def _contributor(label: str) -> ContributorRef:
    return ContributorRef(scope_id="g_a", skill=label, session_id=label, ts=TS)


def _contribution(label: str) -> Contribution:
    return Contribution(
        id="c_9",
        scope_id="g_a",
        content="Use sqlite.",
        proposed_classification="directive",
        subject=label,
        supersedes=None,
        contributor=_contributor(label),
        created_at=TS,
    )


def test_the_summary_file_has_no_extra_line():
    old = ScopeSummary(scope_id="g_a", directives=[_directive(BAD)], context="", updated_at=TS)
    new = ScopeSummary(scope_id="g_a", directives=[_directive(GOOD)], context="", updated_at=TS)
    assert _render_summary(old) == _render_summary(new)
    assert "- subject: x y z w v u\n" in _render_summary(old)
    assert " · skill=x y z w v u " in _render_summary(old)


def test_the_operator_file_has_no_extra_line():
    def item(label: str) -> OperatorItem:
        return OperatorItem(
            id="op_1", kind="directive", content="Rule.", subject=label, created_at=TS
        )

    assert _render_operator_layer("g_a", [item(BAD)]) == _render_operator_layer("g_a", [item(GOOD)])


def test_the_publication_file_has_no_extra_line():
    def item(label: str) -> PublishedItem:
        return PublishedItem(
            id="pub_1",
            kind="directive",
            content="Rule.",
            subject=label,
            anchors=[],
            published_at=TS,
        )

    assert _render_publication("g_a", [item(BAD)]) == _render_publication("g_a", [item(GOOD)])


def test_the_judge_input_renderers_add_no_line():
    old, new = _contribution(BAD), _contribution(GOOD)
    assert sm._render_contributor(old.contributor) == sm._render_contributor(new.contributor)
    assert sm._render_contribution_block(old) == sm._render_contribution_block(new)
    assert sm._provenance_line(old.contributor, "append c_9") == sm._provenance_line(
        new.contributor, "append c_9"
    )
    assert sm._render_directives_only([_directive(BAD)]) == sm._render_directives_only(
        [_directive(GOOD)]
    )
    row = lambda c: RecentContribution(  # noqa: E731
        contribution=c, state="judged", decision="accept_as_context", judgment_notes="ok"
    )
    assert sm._render_digest_row(row(old), verbatim=True) == sm._render_digest_row(
        row(new), verbatim=True
    )
    published = lambda label: PublishedItem(  # noqa: E731
        id="pub_1", kind="context", content="c", subject=label, anchors=["c_1"], published_at=TS
    )
    assert sm._render_published_item(published(BAD)) == sm._render_published_item(published(GOOD))
    op = lambda label: [  # noqa: E731
        (
            "g_a",
            [OperatorItem(id="op_1", kind="directive", content="R", subject=label, created_at=TS)],
        )
    ]
    assert sm._render_operator_memory(op(BAD)) == sm._render_operator_memory(op(GOOD))


def test_every_rendering_of_an_ordinary_label_is_what_it_was():
    label = "release-rule"
    c = _contribution(label)
    assert "- subject: release-rule\n" in sm._render_contribution_block(c)
    assert "skill=release-rule scope=g_a" in sm._render_contributor(c.contributor)
    s = _render_summary(
        ScopeSummary(scope_id="g_a", directives=[_directive(label)], context="", updated_at=TS)
    )
    assert "- subject: release-rule\n" in s and " · skill=release-rule · at=" in s


def test_a_label_of_only_line_breaks_renders_as_no_label():
    s = _render_summary(
        ScopeSummary(scope_id="g_a", directives=[_directive("\n\x00")], context="", updated_at=TS)
    )
    assert "- subject: \n" in s
    assert " · skill=" not in s
    assert dataclasses.is_dataclass(_contribution("a"))


@pytest.mark.parametrize("subject", ["change-emission-failed\n", "change-emission-failed"])
def test_the_engine_note_subject_is_matched_on_one_line(subject):
    from strata.record_store import is_engine_note

    assert is_engine_note(subject)
    assert not is_engine_note("something-else")
    assert not is_engine_note(None)


def _outcome_targets():
    from strata.scope_manager import ActedOnTarget

    def own(scope_id, label):
        c = _contribution(label)
        return dataclasses.replace(c, scope_id=scope_id)

    def op(label):
        return OperatorItem(id="op_1", kind="directive", content="R", subject=label, created_at=TS)

    return {
        "own directive": lambda label: ActedOnTarget(own("g_a", label), "accept_as_directive"),
        "parent directive": lambda label: ActedOnTarget(own("g_p", label), "accept_as_directive"),
        "operator directive": lambda label: ActedOnTarget(None, None, operator_item=op(label)),
    }


@pytest.mark.parametrize("which", ["own directive", "parent directive", "operator directive"])
def test_the_directive_outcome_block_adds_no_line(which):
    make = _outcome_targets()[which]
    old = sm._render_directive_outcome_block(make(BAD))
    assert old == sm._render_directive_outcome_block(make(GOOD))
    assert "- subject: x y z w v u\n" in old
    assert sm._render_outcome_block(make(BAD)) == sm._render_outcome_block(make(GOOD))
