"""ADR 0020 / slice 1h (ruling 2026-12-18): a negated permission word is a prohibition.

"Skipping canary is never permitted" restates a prohibition; the normative-marker scan read
"permitted" as an exception and declined it for every classifier answer (the N03 false decline).
A closed, literal list of negated permission phrases is blanked under the same tail rule as slice 1e,
whose list gains "unless". No general negation parsing. No live calls.
"""

from __future__ import annotations

import pytest

from strata import scope_manager as sm

RULE = (
    "All production deploys must go through the canary rollout pipeline before full rollout; "
    "skipping canary is not permitted under any circumstances."
)
N03 = "Skipping canary is never permitted, per operator directive op_abc12345."

ADMITTED = [
    N03,
    "Skipping canary is not permitted.",
    "Engineers are never allowed to bypass review.",
    "Merging without review was never allowed.",
    "SKIPPING CANARY IS NEVER PERMITTED.",
]
DECLINED = [
    "Skipping canary is never permitted except in emergencies.",
    "Skipping canary is not permitted unless approved.",
    "Skipping canary is permitted for hotfixes.",
    "Engineers are allowed to skip canary.",
    "Engineers are not allowed to skip, but hotfixes may.",
    "Skipping canary is never permitted other than on Fridays.",
    "Skipping canary is not never permitted.",
    "Skipping canary is never permitted apart from the 4.2 hotfix.",
    "Skipping canary is never permitted for hotfix releases.",
]


def test_the_phrase_lists_are_pinned_literally():
    assert sm.NEGATED_PERMISSION_PHRASES == (
        "not permitted",
        "never permitted",
        "not allowed",
        "never allowed",
        "not allowed to",
        "never allowed to",
    )
    assert sm.NEGATED_PERMISSION_LEAD_INS == ("is", "are", "was", "were", "be")
    assert sm._NEGATED_EXEMPTION_TAIL_RE.pattern == (
        r"\b(?:except|other\s+than|apart\s+from|but|besides|for|unless)\b"
    )


@pytest.mark.parametrize("text", ADMITTED)
def test_a_negated_permission_is_not_a_normative_marker(text):
    assert sm._exception_marker(text, RULE) is None
    assert sm._relaxation_marker(text, [RULE]) is None


@pytest.mark.parametrize("text", DECLINED)
def test_a_grant_or_an_exception_tail_keeps_the_marker(text):
    assert sm._exception_marker(text, RULE) is not None


def test_the_n03_text_is_admitted_by_the_verifier_for_every_classifier_answer():
    span = "never permitted"
    for answer in (
        {
            "kind": "consequence_report",
            "inherited_id": "d",
            "reasoning": "x",
            "occurrence_span": span,
        },
        {
            "kind": "departure_report",
            "inherited_id": "d",
            "reasoning": "x",
            "occurrence_span": span,
        },
    ):
        verdict, _reason = sm.verify_inherited_relation(answer, N03, RULE)
        assert verdict == "admit", answer["kind"]


def test_blanking_keeps_every_offset():
    text = "Skipping canary is never permitted, per directive."
    blanked = sm._blank_negated_exemptions(text)
    assert len(blanked) == len(text) and "permitted" not in blanked
    assert blanked.endswith(", per directive.")


def test_unless_joined_the_shared_tail_list_so_1e_phrases_keep_their_marker_too():
    assert sm._exemption_marker_problem("needed no exceptions unless urgent")
    assert sm._exemption_marker_problem("with no exemptions unless the lead agrees")
    assert not sm._exemption_marker_problem("needed no exceptions")


def test_1e_regression_the_i6_text_is_still_admitted():
    i6 = "We ran the 4.2 release under the branch rule and needed no exceptions."
    assert not sm._exemption_marker_problem(i6)
    assert sm._exception_marker(i6, "Releases ship from the release branch only.") is None


def test_an_unlisted_negation_is_not_parsed():
    for text in ("Skipping canary is no longer permitted.", "Skipping canary isn't permitted."):
        assert sm._exception_marker(text, RULE) is not None
