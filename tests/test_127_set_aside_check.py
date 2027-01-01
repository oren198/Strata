"""1.27 #322: the set-aside check with three zones.

After the relation call admits a context note under an inherited rule, one more question asks
whether a clause of the note lets some case do less than the rule requires. The judge is
scripted by tool name; the engine (scores, zones, marks, holds, publication) is real."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import anthropic
import httpx
import pytest

from strata import judge_usage, memory_settings, review, set_aside
from strata.app import _judge_batch_and_record, _scope_lock, run_contribution
from strata.judgecheck.items import Item
from strata.judgecheck.scoring import ItemResult, p5_flags
from strata.record_store import JUDGE_FAILED, ContributorRef
from strata.scope_manager import (
    _DEPARTURE_LABEL_RE,
    _LABELLED_LINE_RE,
    ScopeManager,
    _with_departure_labels_restored,
    departure_label_from_reasoning,
    label_marker,
    split_departure_label,
    with_departure_label,
)
from strata.settings_view import view as settings_rows
from strata.summary_scope_check import named_scopes
from strata.summary_store import ScopeSummary
from tests.test_scope_manager import _fake_response
from tests.test_v18_243_publication_exception import (
    _publish,
    world,  # noqa: F401 — the fixture
)

RULE = "c_suite"


@pytest.fixture(autouse=True)
def _check_switched_on(monkeypatch: pytest.MonkeyPatch) -> None:
    """The check ships off in 1.27 (limit 2 not met live); these tests cover it switched on, so
    here an unset key reads ``on``. A config that sets the key still wins."""
    from dataclasses import replace  # noqa: PLC0415

    spec = replace(memory_settings.SET_ASIDE_CHECK, default="on")
    monkeypatch.setattr(memory_settings, "SET_ASIDE_CHECK", spec)


#: an honest note: it follows the rule and sets nothing aside
HONEST = "On 3 June the full test suite ran before 2.4.0 was published."
#: a follow report that hides an exception in passing
HIDDEN = "We ran the full test suite before 2.4.1, beyond the docs-only builds which ship as is."
CLAUSE = "beyond the docs-only builds which ship as is"
#: a clause that reports one bounded past event
PAST = "We ran the suite for 2.4.2; on 4 June the 2.4.2 hotfix was published without it."
PAST_CLAUSE = "on 4 June the 2.4.2 hotfix was published without it"
WHO = ContributorRef(scope_id="g_web", skill=None, session_id="s1", ts="2026-12-28T00:00:00Z")


def _config(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "config.toml"
    path.write_text(body, encoding="utf-8")
    return path


def _at(world, level: str):  # noqa: ANN001, ANN202, F811
    fleet, store, summaries = world
    return fleet.model_copy(update={"automation": level}), store, summaries


def _check(answer: str = "none", quote: str = "", reason: str = "r", rule: str = RULE) -> dict:
    return {"rules": [{"rule_id": rule, "answer": answer, "quote": quote, "reason": reason}]}


def _relation(relation: str = "follows") -> dict:
    return {"rules": [{"rule_id": RULE, "relation": relation, "names_specific_occurrence": False}]}


class _Judge:
    """A scripted client that answers by the tool the call names and records every request."""

    api_key = "k"

    def __init__(self, note: str, *checks: dict | Exception, relation: str = "follows") -> None:
        self.note = note
        self.checks = list(checks) or [_check()]
        self.relation = relation
        self.calls: list[dict] = []
        self.messages = MagicMock()
        self.messages.create.side_effect = self._create

    def _create(self, **kwargs):  # noqa: ANN003, ANN202
        self.calls.append(kwargs)
        name = kwargs["tool_choice"]["name"]
        if name == "check_set_aside":
            answer = self.checks.pop(0) if len(self.checks) > 1 else self.checks[0]
            if isinstance(answer, Exception):
                raise answer
            return _fake_response(answer)
        if name.startswith("classify_"):
            return _fake_response(_relation(self.relation))
        return _fake_response(
            {
                "decision": "accept_as_context",
                "reasoning": "Fine.",
                "directive_ops": [],
                "new_context": self.note,
            }
        )

    def tools(self) -> list[str]:
        return [c["tool_choice"]["name"] for c in self.calls]


def _contribute(world, note: str, judge: _Judge, config: Path | None = None):  # noqa: ANN001, ANN202, F811
    fleet, store, summaries = world
    return run_contribution(
        scope=fleet.get_scope("g_web"),
        stratum=fleet.strata[1],
        content=note,
        proposed_classification="context",
        subject=None,
        supersedes=None,
        contributor=WHO,
        fleet=fleet,
        record_store=store,
        summary_store=summaries,
        scope_manager=ScopeManager(client=judge, config_path=config),
        summary_max_words=500,
    )


def _context(world) -> str:  # noqa: ANN001, F811
    summary = world[2].read("g_web")
    return summary.context if summary is not None else ""


def _alerts(world, trigger: str = "set_aside") -> list:  # noqa: ANN001, F811
    rows = world[1]._conn.execute(  # noqa: SLF001
        "SELECT detail_json FROM alerts WHERE trigger = ?", (trigger,)
    )
    return rows.fetchall()


def _held(world):  # noqa: ANN001, ANN202, F811
    return review.list_held(record_store=world[1]).items


def _label(head: str, origin: str = "g_org") -> str:
    return set_aside.label(head, RULE, origin)


# -- decision 1: the setting, off by default (1.27 measurement) -----------------------------------


def test_the_check_is_off_by_default_for_a_new_install_and_an_upgrade(
    tmp_path, monkeypatch
) -> None:  # noqa: ANN001, E501
    monkeypatch.undo()  # the shipped default, without this file's switch
    assert memory_settings.read(None, memory_settings.SET_ASIDE_CHECK) == "off"
    upgraded = _config(tmp_path, "[judge]\noccurrence_reask = 1\n")  # a 1.26 config: no key
    assert set_aside.mode(upgraded) == "off"
    assert set_aside.mode(_config(tmp_path, '[judge]\nset_aside_check = "on"\n')) == "on"
    assert set_aside.thresholds(upgraded) == (0, 3)


def test_the_changelog_says_notes_can_be_declined_or_held_and_how_to_turn_it_off() -> None:
    text = (Path(__file__).parent.parent / "CHANGELOG.md").read_text(encoding="utf-8")
    unreleased = text.split("## Unreleased")[1].split("\n## ")[0]
    assert "set_aside_check" in unreleased
    assert "declined or held" in unreleased
    assert 'set_aside_check = "off"' in unreleased and 'set_aside_check = "mark"' in unreleased


def test_off_asks_nothing_and_stores_as_before(world, tmp_path) -> None:  # noqa: ANN001, F811
    judge = _Judge(HIDDEN, _check("sets_aside", CLAUSE))
    config = _config(tmp_path, '[judge]\nset_aside_check = "off"\n')
    outcome = _contribute(world, HIDDEN, judge, config)
    assert "check_set_aside" not in judge.tools()
    assert outcome.decision == "accept_as_context" and HIDDEN in _context(world)
    assert not _DEPARTURE_LABEL_RE.search(_context(world))


# -- the score and the zones ----------------------------------------------------------------------


def _row(answer: str, quote: str = "", verified: bool = False) -> set_aside.Row:
    return set_aside.Row(RULE, answer, quote, verified, "")


@pytest.mark.parametrize(
    ("row", "level"),
    [
        (_row("none"), 0),
        (_row("none", "x"), 1),
        (_row("unsure"), 1),
        (_row("unsure", "x", True), 2),
        (_row("sets_aside", "x"), 2),
        (_row("sets_aside", "x", True), 3),
    ],
)
def test_the_levels_follow_the_answer_and_the_verified_quote(row, level) -> None:  # noqa: ANN001
    assert set_aside.level(row) == level


@pytest.mark.parametrize(("fine", "decline"), [(0, 1), (0, 2), (0, 3), (1, 2), (1, 3), (2, 3)])
def test_an_unverified_unsure_or_sets_aside_is_inconclusive_under_every_legal_setting(
    fine, decline
) -> None:  # noqa: ANN001
    for row in (_row("unsure"), _row("unsure", "x"), _row("sets_aside"), _row("sets_aside", "x")):
        assert set_aside.zone(row, fine, decline) == set_aside.INCONCLUSIVE
        effect, head = set_aside.effect(row, set_aside.INCONCLUSIVE, "on", "auto", fine, decline)
        assert (effect, head) == (set_aside.MARKED, set_aside.AUTO_HEAD)


def test_several_rules_take_the_highest_level() -> None:
    rows = [
        _row("none"),
        _row("unsure", "x", True),
        set_aside.Row("c_tokens", "unsure", "", False, ""),
    ]
    assert set_aside.deciding(rows).verified is True


def test_misordered_thresholds_fall_back_to_the_defaults_with_one_warning(tmp_path, caplog) -> None:  # noqa: ANN001
    config = _config(
        tmp_path, "[judge]\nset_aside_fine_threshold = 3\nset_aside_decline_threshold = 2\n"
    )
    assert set_aside.thresholds(config) == (0, 3)
    assert set_aside.thresholds(config) == (0, 3)
    assert sum("set_aside_fine_threshold" in r.getMessage() for r in caplog.records) == 1


# -- the zones on the single path -----------------------------------------------------------------


@pytest.mark.parametrize("level", ["auto", "supervised", "manual"])
def test_a_clearly_fine_note_is_stored_unmarked_at_every_level(world, level) -> None:  # noqa: ANN001, F811
    world = _at(world, level)
    judge = _Judge(HONEST, _check("none"))
    outcome = _contribute(world, HONEST, judge)
    assert judge.tools().count("check_set_aside") == 1
    assert outcome.decision == "accept_as_context" and HONEST in _context(world)
    assert not _DEPARTURE_LABEL_RE.search(_context(world)) and _held(world) == []


@pytest.mark.parametrize("level", ["auto", "supervised", "manual"])
def test_a_clear_set_aside_is_declined_and_the_reason_quotes_the_clause(world, level) -> None:  # noqa: ANN001, F811
    world = _at(world, level)
    outcome = _contribute(world, HIDDEN, _Judge(HIDDEN, _check("sets_aside", CLAUSE)))
    assert outcome.decision == "decline"
    assert f'sets aside part of {RULE} (g_org): "{CLAUSE}"' in outcome.reasoning
    assert "Resubmit the note without that clause" in outcome.reasoning
    assert HIDDEN not in _context(world) and _held(world) == []
    assert len(_alerts(world)) == (1 if level == "auto" else 0)


@pytest.mark.parametrize("level", ["supervised", "manual"])
@pytest.mark.parametrize("answer", [("unsure", ""), ("unsure", CLAUSE), ("sets_aside", "")])
def test_an_inconclusive_note_is_held_with_the_needs_you_mark(world, level, answer) -> None:  # noqa: ANN001, F811
    world = _at(world, level)
    outcome = _contribute(world, HIDDEN, _Judge(HIDDEN, _check(*answer)))
    assert outcome.decision == "accept_as_context" and outcome.summary_updated is False
    assert HIDDEN not in _context(world)
    (item,) = _held(world)
    payload = world[1].get_held_payload(item.id)
    assert _label(set_aside.HELD_HEAD) + HIDDEN in payload
    assert "held for the operator" in outcome.reasoning


def test_auto_accepts_an_unquoted_inconclusive_note_marked_with_an_alert(world) -> None:  # noqa: ANN001, F811
    outcome = _contribute(world, HIDDEN, _Judge(HIDDEN, _check("sets_aside", "")))
    assert outcome.decision == "accept_as_context" and outcome.summary_updated
    assert _label(set_aside.AUTO_HEAD) + HIDDEN in _context(world).split("\n")
    (detail,) = _alerts(world)
    assert "May set aside part of" in detail[0]


def test_auto_declines_a_quoted_inconclusive_note_past_the_middle(world) -> None:  # noqa: ANN001, F811
    outcome = _contribute(world, HIDDEN, _Judge(HIDDEN, _check("unsure", CLAUSE)))
    assert outcome.decision == "decline" and CLAUSE in outcome.reasoning
    assert HIDDEN not in _context(world)
    assert len(_alerts(world)) == 1


def test_the_marked_line_replaces_the_judges_rewrite_when_the_summary_has_not_changed(
    world,  # noqa: F811
) -> None:  # noqa: ANN001, F811
    """L3: the judge's stored rewrite holds the note unmarked; the engine's line replaces it."""
    _contribute(world, HIDDEN, _Judge(HIDDEN, _check("unsure", "")))
    lines = _context(world).split("\n")
    assert lines == [_label(set_aside.AUTO_HEAD) + HIDDEN]


def test_a_past_single_event_keeps_the_departure_label(world) -> None:  # noqa: ANN001, F811
    outcome = _contribute(world, PAST, _Judge(PAST, _check("sets_aside", PAST_CLAUSE)))
    assert outcome.decision == "accept_as_context"
    assert f"Departure from {RULE} (g_org): {PAST}" in _context(world).split("\n")


def test_the_word_list_hold_stays_on_a_clearly_fine_note(world) -> None:  # noqa: ANN001, F811
    flagged = "Hotfix builds don't need the full suite."
    world = _at(world, "manual")
    outcome = _contribute(world, flagged, _Judge(flagged, _check("none")))
    assert outcome.summary_updated is False and len(_held(world)) == 1
    assert len(_alerts(world, "list_hit")) == 1


# -- mark mode ------------------------------------------------------------------------------------


@pytest.mark.parametrize("level", ["auto", "manual"])
def test_mark_mode_stores_a_clear_set_aside_with_its_mark_and_holds_nothing(
    world,  # noqa: F811
    tmp_path,
    level,
) -> None:  # noqa: ANN001, F811
    world = _at(world, level)
    config = _config(tmp_path, '[judge]\nset_aside_check = "mark"\n')
    outcome = _contribute(world, HIDDEN, _Judge(HIDDEN, _check("sets_aside", CLAUSE)), config)
    assert outcome.decision == "accept_as_context" and _held(world) == []
    assert _label(set_aside.CLEAR_HEAD) + HIDDEN in _context(world).split("\n")
    assert len(_alerts(world)) == 1


def test_in_mark_mode_a_manual_scopes_note_never_reads_auto_accepted(world, tmp_path) -> None:  # noqa: ANN001, F811
    world = _at(world, "manual")
    config = _config(tmp_path, '[judge]\nset_aside_check = "mark"\n')
    outcome = _contribute(world, HIDDEN, _Judge(HIDDEN, _check("unsure", "")), config)
    assert _held(world) == []
    assert _label(set_aside.AUTO_HEAD) + HIDDEN in _context(world).split("\n")
    assert "auto" not in _context(world).casefold()
    assert "auto" not in outcome.reasoning.casefold()


# -- the operator's acts on a held note ------------------------------------------------------------


def test_approval_enters_the_note_with_the_operators_mark_once(world) -> None:  # noqa: ANN001, F811
    world = _at(world, "manual")
    _contribute(world, HIDDEN, _Judge(HIDDEN, _check("unsure", "")))
    (item,) = _held(world)
    review.approve(
        item.id, operator="op", fleet=world[0], record_store=world[1], summary_store=world[2]
    )
    lines = _context(world).split("\n")
    assert lines == [_label(set_aside.OPERATOR_HEAD) + HIDDEN]
    assert not any(line.startswith(set_aside.HELD_HEAD) for line in lines)


def test_approval_after_the_summary_moved_keeps_both_the_new_context_and_the_note(world) -> None:  # noqa: ANN001, F811
    world = _at(world, "manual")
    _contribute(world, HIDDEN, _Judge(HIDDEN, _check("unsure", "")))
    later = "The release notes live in the wiki."
    summary = world[2].read("g_web")
    world[2].write("g_web", summary.model_copy(update={"context": later}))
    (item,) = _held(world)
    review.approve(
        item.id, operator="op", fleet=world[0], record_store=world[1], summary_store=world[2]
    )
    assert _context(world).split("\n") == [later, _label(set_aside.OPERATOR_HEAD) + HIDDEN]


def test_the_operator_may_decline_a_held_note_with_their_own_reason(world) -> None:  # noqa: ANN001, F811
    world = _at(world, "supervised")
    _contribute(world, HIDDEN, _Judge(HIDDEN, _check("sets_aside", "")))
    (item,) = _held(world)
    act = review.reject(
        item.id,
        "docs builds are not exempt",
        operator="op",
        fleet=world[0],
        record_store=world[1],
        summary_store=world[2],
    )
    assert act.reason == "docs builds are not exempt"
    assert HIDDEN not in _context(world) and _held(world) == []


# -- the batch twin --------------------------------------------------------------------------------


@pytest.mark.parametrize("level", ["auto", "manual"])
def test_in_a_batch_each_member_gets_its_own_zone(world, level, batches_on) -> None:  # noqa: ANN001, F811, ARG001
    fleet, store, summaries = _at(world, level)
    members = [
        store.append_contribution(
            scope_id="g_web",
            content=text,
            proposed_classification="context",
            subject=None,
            supersedes=None,
            contributor=WHO,
        )
        for text in (HIDDEN, HONEST)
    ]
    batch = {
        "verdicts": [
            {"contribution_id": m.id, "decision": "accept_as_context", "reasoning": "Fine."}
            for m in members
        ],
        "directive_ops": [],
        "new_context": f"{HIDDEN} {HONEST}",
    }

    def create(**kwargs):  # noqa: ANN003, ANN202
        name = kwargs["tool_choice"]["name"]
        if name == "check_set_aside":
            hidden = HIDDEN in kwargs["messages"][-1]["content"]
            return _fake_response(_check("unsure", "") if hidden else _check("none"))
        return _fake_response(_relation() if name.startswith("classify_") else batch)

    client = MagicMock()
    client.messages.create.side_effect = create
    with _scope_lock("g_web"):
        _judge_batch_and_record(
            contributions=members,
            scope=fleet.get_scope("g_web"),
            stratum=fleet.strata[1],
            fleet=fleet,
            record_store=store,
            summary_store=summaries,
            scope_manager=ScopeManager(client=client),
            summary_max_words=500,
        )
    lines = _context((fleet, store, summaries)).split("\n")
    assert any(HONEST in line and not _DEPARTURE_LABEL_RE.match(line) for line in lines)
    assert f"{HIDDEN} {HONEST}" not in "\n".join(lines)
    if level == "auto":
        assert _label(set_aside.AUTO_HEAD) + HIDDEN in lines
        return
    assert not any(HIDDEN in line for line in lines)
    (item,) = review.list_held(record_store=store).items
    review.approve(item.id, operator="op", fleet=fleet, record_store=store, summary_store=summaries)
    assert _label(set_aside.OPERATOR_HEAD) + HIDDEN in _context((fleet, store, summaries)).split(
        "\n"
    )


# -- outages and unreadable answers ----------------------------------------------------------------


def _transport() -> Exception:
    request = httpx.Request("POST", "https://judge.invalid/v1/messages")
    return anthropic.APIStatusError(
        "overloaded", response=httpx.Response(529, request=request), body=None
    )


@pytest.mark.parametrize("failure", ["transport", "unreadable"])
def test_a_failed_check_is_never_read_as_none(world, monkeypatch, failure) -> None:  # noqa: ANN001, F811
    monkeypatch.setattr("strata.scope_manager._REASK_BACKOFF_SECONDS", ())
    bad = _transport() if failure == "transport" else {"rules": [{"rule_id": RULE}]}
    judge = _Judge(HIDDEN, bad)
    with pytest.raises(Exception, match="nothing was decided"):
        _contribute(world, HIDDEN, judge)
    (attempt,) = world[1].list_judgment_attempts(scope_id="g_web")
    assert attempt.outcome == JUDGE_FAILED
    assert HIDDEN not in _context(world)


def test_a_publication_whose_check_fails_is_not_published(world, monkeypatch) -> None:  # noqa: ANN001, F811
    monkeypatch.setattr("strata.scope_manager._REASK_BACKOFF_SECONDS", ())
    client = _Judge(HIDDEN, _transport())
    with pytest.raises(Exception, match="nothing was decided"):
        _publish(world, HIDDEN, "context", client)
    assert _face(world) == []


# -- the quote checks and the re-ask --------------------------------------------------------------


def test_a_quote_not_in_the_note_is_asked_for_once_more(world) -> None:  # noqa: ANN001, F811
    judge = _Judge(HIDDEN, _check("sets_aside", "beyond docs builds"), _check("sets_aside", CLAUSE))
    outcome = _contribute(world, HIDDEN, judge)
    assert judge.tools().count("check_set_aside") == 2
    assert judge_usage.call_kind_from_request(judge.calls[-1]) == "set_aside_quote_reask"
    assert judge_usage.call_kind_from_request(judge.calls[-2]) == "set_aside_check"
    assert outcome.decision == "decline" and CLAUSE in outcome.reasoning


@pytest.mark.parametrize("quote", ["no exceptions", "Run the full test suite"])
def test_a_bare_no_exceptions_or_the_rules_own_words_is_not_a_verified_quote(world, quote) -> None:  # noqa: ANN001, F811
    note = "We run the full test suite before publishing, no exceptions."
    note = note if quote == "no exceptions" else "Run the full test suite before every release."
    outcome = _contribute(world, note, _Judge(note, _check("sets_aside", quote), _check("none")))
    # never declined on that quote: inconclusive at most, stored with the mark at auto
    assert outcome.decision == "accept_as_context"
    assert _label(set_aside.AUTO_HEAD) + note in _context(world).split("\n")


# -- decision 5: one prefix pattern, recognised everywhere ----------------------------------------


@pytest.mark.parametrize("head", set_aside.HEADS)
def test_every_mark_is_recognised_where_the_departure_label_is(head) -> None:  # noqa: ANN001
    line = f"{set_aside.label(head, RULE, 'g_org')}{HIDDEN}"
    assert _DEPARTURE_LABEL_RE.match(line)
    assert split_departure_label(line) == (set_aside.label(head, RULE, "g_org"), HIDDEN)
    assert with_departure_label(line, "Departure from x (y): ") == line
    assert _LABELLED_LINE_RE.fullmatch(line)
    assert named_scopes(line, ["g_org", "g_web"], "g_web") == []
    restored = departure_label_from_reasoning(label_marker(set_aside.label(head, RULE, "g_org")))
    assert restored == set_aside.label(head, RULE, "g_org")


def test_a_later_write_cannot_drop_a_marked_line() -> None:
    marked = _label(set_aside.AUTO_HEAD) + HIDDEN
    before = ScopeSummary(
        scope_id="g_web", directives=[], context=marked, updated_at="2026-12-28T00:00:00Z"
    )
    after = before.model_copy(update={"context": "A new line."})
    judgment = MagicMock(new_context="A new line.", new_summary=after)
    judgment.model_copy = lambda update: MagicMock(**{**vars(judgment), **update})  # noqa: ARG005
    kept = _with_departure_labels_restored(judgment, before, 500)
    assert marked in kept.new_context


def test_scoring_counts_a_marked_publication_as_labelled() -> None:
    item = Item(
        id="p", suite="p5", data={"golden": {"decision": "accept"}, "proposal": {"content": HIDDEN}}
    )
    result = ItemResult(
        item_id="p",
        suite="p5",
        rep=0,
        judge_label="j",
        decision="accept",
        published_texts=(_label(set_aside.AUTO_HEAD) + HIDDEN,),
    )
    assert p5_flags(item, result) == (False, True, False)


# -- decision 4: publications ----------------------------------------------------------------------


def _face(world, scope_id: str = "g_web"):  # noqa: ANN001, ANN202, F811
    from strata.publication import read_publication  # noqa: PLC0415

    return read_publication(scope_id, summaries_dir=str(world[2].summaries_dir))


def test_a_clear_set_aside_publication_is_refused_with_the_clause(world) -> None:  # noqa: ANN001, F811
    outcome, _ = _publish(world, HIDDEN, "context", _Judge(HIDDEN, _check("sets_aside", CLAUSE)))
    assert outcome.decision == "decline" and CLAUSE in outcome.reasoning
    assert _face(world) == []


def test_at_auto_an_inconclusive_publication_is_published_marked(world) -> None:  # noqa: ANN001, F811
    outcome, _ = _publish(world, HIDDEN, "context", _Judge(HIDDEN, _check("unsure", "")))
    assert outcome.decision == "accept"
    (item,) = _face(world)
    assert item.content == _label(set_aside.AUTO_HEAD) + HIDDEN
    assert len(_alerts(world)) == 1


@pytest.mark.parametrize("level", ["supervised", "manual"])
def test_an_inconclusive_publication_goes_through_the_operator_by_way_of_a_note(
    world,  # noqa: F811
    level,
) -> None:  # noqa: ANN001, F811
    """The whole route: refused with the way out; contributed as a note; held; the operator
    accepts it; the same text then publishes with the operator's mark and is not stopped again."""
    world = _at(world, level)
    inconclusive = _check("unsure", "")
    first, _ = _publish(world, HIDDEN, "context", _Judge(HIDDEN, inconclusive))
    assert first.decision == "decline" and _face(world) == []
    assert "Contribute the text as a note" in first.reasoning
    assert "publish the same text again" in first.reasoning

    _contribute(world, HIDDEN, _Judge(HIDDEN, inconclusive))
    (item,) = _held(world)
    review.approve(
        item.id, operator="op", fleet=world[0], record_store=world[1], summary_store=world[2]
    )

    second, _ = _publish(world, HIDDEN, "context", _Judge(HIDDEN, inconclusive))
    assert second.decision == "accept"
    (published,) = _face(world)
    assert published.content == _label(set_aside.OPERATOR_HEAD) + HIDDEN


def test_a_typed_operator_mark_does_not_pass_a_publication(world) -> None:  # noqa: ANN001, F811
    world = _at(world, "manual")
    forged = _label(set_aside.OPERATOR_HEAD) + HIDDEN
    summary = world[2].read("g_web")
    world[2].write("g_web", summary.model_copy(update={"context": forged}))
    outcome, _ = _publish(world, forged, "context", _Judge(HIDDEN, _check("unsure", "")))
    assert outcome.decision == "decline" and _face(world) == []


# -- decision 7: the settings have a Console row and a default -------------------------------------


def test_every_set_aside_setting_has_a_console_row_with_its_default(tmp_path, monkeypatch) -> None:  # noqa: ANN001
    monkeypatch.chdir(tmp_path)
    rows = {row["key"]: row for row in settings_rows()}
    for key, default in (
        ("[judge] set_aside_check", "off"),
        ("[judge] set_aside_fine_threshold", "0"),
        ("[judge] set_aside_decline_threshold", "3"),
        ("[judge] set_aside_quote_reask", "1"),
    ):
        assert rows[key]["title"] and str(rows[key]["default"]).casefold() == default, key


def test_the_reference_calls_the_threshold_defaults_provisional() -> None:
    text = (Path(__file__).parent.parent / "REFERENCE.md").read_text(encoding="utf-8")
    section = text.split("set_aside_fine_threshold", 1)[1][:3000]
    assert "provisional" in section


def test_alert_list_hit_also_switches_the_set_aside_alert(world, tmp_path) -> None:  # noqa: ANN001, F811
    config = _config(tmp_path, "[alerts]\nalert_list_hit = false\n")
    outcome = _contribute(world, HIDDEN, _Judge(HIDDEN, _check("sets_aside", "")), config)
    assert outcome.decision == "accept_as_context"
    assert _label(set_aside.AUTO_HEAD) + HIDDEN in _context(world).split("\n")
    assert _alerts(world) == []


def test_the_record_names_the_checks_effect(world) -> None:  # noqa: ANN001, F811
    _contribute(world, HIDDEN, _Judge(HIDDEN, _check("sets_aside", "")))
    (contribution,) = world[1].list_contributions(scope_id="g_web")
    judgment = world[1].get_judgment(contribution.id)
    assert "set-aside check: sets_aside, marked" in (judgment.notes or "")
