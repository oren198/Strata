"""ADR 0020 slice 1e (CEO ruling 2026-12-18): a negated exemption noun is compliance.

"needed no exceptions" is a report of following the rule, not an exemption from it. The exemption
and normative marker scans substring-matched "except" / the word "exception" inside it, so the I6
mention was declined for every classifier answer. The fix is a CLOSED, LITERAL list of negated
phrases blanked before those scans, with no general negation parsing. Each twin runs the marker
functions and `verify_inherited_relation` directly: no judge, no client.
"""

from __future__ import annotations

import pytest

from strata import scope_manager as sm

RULE = "Releases ship from the release branch only."
I6 = "We ran the 4.2 release under the branch rule and needed no exceptions."


def _marker(text: str) -> bool:
    """Whether any exemption or exception marker fires on *text*."""
    return sm._exemption_marker_problem(text) or sm._exception_marker(text, RULE) is not None


ADMITTED = [
    I6,
    "The 4.2 release shipped from the release branch without exception.",
    "We needed no exceptions.",
    "WITHOUT EXCEPTIONS the 4.2 release shipped from the branch.",
    "The 4.2 release went out with zero exceptions.",
]
DECLINED = [
    "no exceptions except hotfixes",
    "no exception other than hotfixes",
    "not without exceptions",
    "no exceptions needed for hotfixes",
    "hotfixes are exempt",
    "an exemption for hotfixes",
    "except hotfixes",
    "releases may skip the branch rule",
    "no exemption apart from the 4.2 hotfix",
    "We needed no exemptions for the 4.2 release.",
    "needed no exceptions for the hotfix path",
]


@pytest.mark.parametrize("text", ADMITTED)
def test_a_listed_negated_phrase_is_not_an_exemption_marker(text):
    assert not sm._exemption_marker_problem(text)
    assert sm._exception_marker(text, RULE) is None


@pytest.mark.parametrize("text", DECLINED)
def test_the_marker_still_fires_where_the_clause_names_an_exception(text):
    assert _marker(text)


def test_the_i6_report_is_admitted_by_the_verifier():
    answer = {
        "kind": "consequence_report",
        "inherited_id": "op_x",
        "reasoning": "a report of following the rule",
        "occurrence_span": I6.rstrip("."),
    }
    verdict, _reason = sm.verify_inherited_relation(answer, I6, RULE)
    assert verdict in ("consequence_report", "departure_report")


@pytest.mark.parametrize(
    "text",
    ["no exceptions except hotfixes", "not without exceptions", "hotfixes are exempt"],
)
def test_the_verifier_still_declines_an_exemption(text):
    answer = {"kind": "exception", "inherited_id": "op_x", "reasoning": "x", "instead_span": text}
    verdict, _reason = sm.verify_inherited_relation(answer, text, RULE)
    assert verdict.startswith("decline")


def test_the_list_is_exactly_the_ruled_one():
    assert sm.NEGATED_EXEMPTION_PHRASES == (
        "no exception",
        "no exceptions",
        "without exception",
        "without exceptions",
        "zero exceptions",
        "no exemption",
        "no exemptions",
        "without exemption",
        "without exemptions",
    )
    assert sm.NEGATED_EXEMPTION_LEAD_INS == ("needed", "need", "needs", "with")


def test_blanking_keeps_every_offset_and_touches_only_the_phrase():
    text = "We ran it and needed no exceptions. Hotfixes are exempt."
    blanked = sm._blank_negated_exemptions(text)
    assert len(blanked) == len(text)
    assert blanked.endswith(". Hotfixes are exempt.") and "exception" not in blanked
    assert sm._blank_negated_exemptions("hotfixes are exempt") == "hotfixes are exempt"


def test_a_phrase_outside_the_list_is_not_blanked():
    # no general negation parsing: these are NOT in the closed list
    for text in ("not any exceptions", "never an exception", "there were no real exceptions"):
        assert sm._blank_negated_exemptions(text) == text


def test_any_for_tail_keeps_the_marker():
    for tail in ("for hotfixes", "for the 4.2 release", "for 4.2", "needed for hotfixes"):
        blanked = sm._blank_negated_exemptions(f"no exceptions {tail}")
        assert blanked.startswith("no exceptions"), tail
    assert "exception" not in sm._blank_negated_exemptions("needed no exceptions. For the record.")


def test_the_directive_relaxation_scan_reads_the_blanked_text_too():
    assert sm._relaxation_marker("Releases ship from the branch with no exceptions.") is None
    assert sm._relaxation_marker("Releases ship from the branch, except hotfixes.") is not None
