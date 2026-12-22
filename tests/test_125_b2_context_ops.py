"""1.25 B2 (ADR 0021 D1): a verdict carries ``context_ops``, never a rewritten context. A line no
op names is untouched byte for byte; an unknown line id gets one re-ask, then the op is dropped."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from strata import context_ops, metrics
from strata.app import _judge_and_record, _judge_batch_and_record, run_contribution
from strata.lineage import context_hash
from strata.record_store import ContributorRef
from strata.scope_manager import (
    ATTRIBUTION_RECHECK_TOOL,
    JUDGE_BATCH_TOOL,
    JUDGE_TOOL,
    RELATION_RECHECK_TOOL,
    ScopeManager,
)
from tests import test_v17_attribution_recheck as attr
from tests import test_v17_relation_recheck as rel
from tests.test_scope_manager import _fake_response
from tests.test_v125_note_status import SCOPE, World

pytestmark = pytest.mark.usefixtures("relation_stub")

CONTEXT = "alpha one\n\n  beta two  \ngamma three"


class Judge:
    """A ScopeManager on a scripted client; each answer sees the call's user text."""

    def __init__(self, world: World, *answers: dict | Callable[[str, str], dict]) -> None:
        self.world = world
        self.answers = list(answers)
        self.calls: list[dict] = []
        client = MagicMock()
        client.messages.create.side_effect = self._respond
        self.manager = ScopeManager(client=client)

    def _respond(self, **kwargs: object) -> MagicMock:
        self.calls.append(kwargs)
        answer = self.answers[min(len(self.calls), len(self.answers)) - 1]
        if callable(answer):
            newest = self.world.store.page_record(scope_id=SCOPE, limit=1).contributions[0].id
            answer = answer(_text(kwargs), newest)
        return _fake_response(answer)

    def contribute(self, content: str, max_words: int = 500) -> str:
        world = self.world
        return run_contribution(
            scope=world.fleet.get_scope(SCOPE),
            stratum=world.fleet.strata[0],
            content=content,
            proposed_classification="context",
            subject=None,
            supersedes=None,
            contributor=ContributorRef(
                scope_id=SCOPE, skill=None, session_id="s1", ts="2026-12-22T00:00:00Z"
            ),
            fleet=world.fleet,
            record_store=world.store,
            summary_store=world.summaries,
            scope_manager=self.manager,
            summary_max_words=max_words,
        ).contribution_id


def _text(kwargs: dict) -> str:
    content = kwargs["messages"][0]["content"]
    return content if isinstance(content, str) else "".join(b.get("text", "") for b in content)


def _admit(*ops: dict, **extra: object) -> dict:
    return {
        "decision": "accept_as_context",
        "reasoning": "A useful note.",
        "directive_ops": [],
        "context_ops": list(ops),
        **extra,
    }


def _seed(world: World) -> dict[str, str]:
    """A three-line context (plus a blank line); returns ``{text: line_id}``."""
    Judge(world, {**_admit(), "context_ops": None, "new_context": CONTEXT}).contribute("seed")
    return {r.text: r.line_id for r in world.store.current_context_lines(SCOPE)}


def _context(world: World) -> str:
    return world.summaries.read(SCOPE).context


def _rows(world: World) -> dict[str, object]:
    return {r.text: r for r in world.store.current_context_lines(SCOPE)}


def _notes(world: World, contribution_id: str) -> str:
    return world.store.get_judgment(contribution_id).notes


@pytest.fixture
def world(tmp_path: Path):  # noqa: ANN201
    w = World(tmp_path)
    w.summaries.attach_snapshots(w.store.snapshot_sink(None))
    yield w
    w.store.close()


@pytest.mark.parametrize("tool", [JUDGE_TOOL, JUDGE_BATCH_TOOL], ids=["single", "batch"])
def test_the_verdict_schema_offers_ops_and_no_rewrite(tool: dict) -> None:
    schema = tool["input_schema"]
    assert "new_context" not in schema["properties"]
    assert "context_sources" not in schema["properties"]
    assert schema["properties"]["context_ops"]["items"]["properties"]["op"]["enum"] == [
        "add",
        "replace",
        "remove",
    ]
    assert "context_ops" in schema["required"]


def test_the_prompt_lists_every_non_blank_line_with_its_id(world: World) -> None:
    ids = _seed(world)
    judge = Judge(world, _admit())
    judge.contribute("another")
    text = _text(judge.calls[0])
    assert "CONTEXT LINES" in text
    for line in ("alpha one", "  beta two  ", "gamma three"):
        assert f"[{ids[line]}] {line}" in text


def test_an_add_leaves_every_other_line_byte_identical(world: World) -> None:
    ids = _seed(world)
    judge = Judge(world, lambda _t, new: _admit({"op": "add", "text": "delta", "rests_on": [new]}))
    note = judge.contribute("delta")
    assert _context(world) == CONTEXT + "\ndelta"
    rows = _rows(world)
    assert rows["delta"].rests_on == [note]
    assert {t: rows[t].line_id for t in ids} == ids


def test_replace_keeps_the_line_id_and_remove_drops_the_line(world: World) -> None:
    ids = _seed(world)
    judge = Judge(
        world,
        lambda _t, new: _admit(
            {"op": "replace", "line_id": ids["  beta two  "], "text": "beta 2", "rests_on": [new]},
            {"op": "remove", "line_id": ids["alpha one"], "reason": "gone"},
        ),
    )
    note = judge.contribute("beta changed")
    assert _context(world) == "beta 2\ngamma three"  # the file trims the leading blank
    rows = _rows(world)
    assert rows["beta 2"].line_id == ids["  beta two  "] and rows["beta 2"].rests_on == [note]
    assert rows["gamma three"].line_id == ids["gamma three"]


def test_a_multi_line_replace_keeps_the_id_on_its_first_line(world: World) -> None:
    ids = _seed(world)
    judge = Judge(
        world,
        lambda _t, new: _admit(
            {"op": "replace", "line_id": ids["gamma three"], "text": "g1\ng2", "rests_on": [new]}
        ),
    )
    note = judge.contribute("gamma split")
    rows = _rows(world)
    assert rows["g1"].line_id == ids["gamma three"] and rows["g2"].line_id != ids["gamma three"]
    assert rows["g1"].rests_on == rows["g2"].rests_on == [note]


@pytest.mark.parametrize("rests_on", [None, [], ["c_not_a_note"]])
def test_an_op_without_known_sources_is_stored_unknown_and_counted(
    world: World, rests_on: list | None
) -> None:
    _seed(world)
    Judge(world, _admit({"op": "add", "text": "delta", "rests_on": rests_on})).contribute("d")
    assert _rows(world)["delta"].rests_on == ["unknown"]
    (event,) = world.store.list_metric_events(kind="context_op_no_sources", scope_id=SCOPE)
    assert event["value"] == 1


def test_an_unknown_line_id_is_asked_once_then_dropped_and_noted(world: World) -> None:
    _seed(world)
    bad = {"op": "remove", "line_id": "l_nope", "reason": "x"}
    judge = Judge(world, _admit(bad, {"op": "add", "text": "delta", "rests_on": []}))
    note = judge.contribute("d")
    assert len(judge.calls) == 2
    reask = str(judge.calls[1]["messages"][-1]["content"])
    assert "Your context_ops name line ids that are not in CONTEXT LINES: l_nope." in reask
    assert _context(world) == CONTEXT + "\ndelta"
    assert "[Dropped context op on unknown line l_nope]" in _notes(world, note)


def test_a_corrected_re_ask_applies_the_corrected_ops(world: World) -> None:
    ids = _seed(world)
    judge = Judge(
        world,
        _admit({"op": "remove", "line_id": "l_nope", "reason": "x"}),
        _admit({"op": "remove", "line_id": ids["alpha one"], "reason": "x"}),
    )
    note = judge.contribute("d")
    assert len(judge.calls) == 2 and "alpha one" not in _context(world)
    assert "Dropped context op" not in _notes(world, note)


def test_no_ops_leaves_the_context_and_its_ids(world: World) -> None:
    ids = _seed(world)
    Judge(world, _admit()).contribute("nothing to add")
    assert _context(world) == CONTEXT
    assert {t: r.line_id for t, r in _rows(world).items()} == ids


def test_a_decline_with_ops_changes_nothing(world: World) -> None:
    _seed(world)
    ops = [{"op": "add", "text": "delta", "rests_on": []}]
    judge = Judge(world, {**_admit(*ops), "decision": "decline"})
    note = judge.contribute("d")
    assert world.store.get_judgment(note).decision == "decline"
    assert _context(world) == CONTEXT


def test_an_old_new_context_answer_is_applied_warned_and_counted(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    _seed(world)
    judge = Judge(world, {**_admit(), "context_ops": None, "new_context": "rewritten"})
    judge.contribute("old shape")
    assert _context(world) == "rewritten"
    assert judge.manager.new_context_fallback_counts == {"applied": 1}
    assert len(world.store.list_metric_events(kind="new_context_fallback", scope_id=SCOPE)) == 2
    assert any("new_context" in r.message for r in caplog.records)


def test_with_both_present_the_ops_win_and_the_rewrite_is_noted(world: World) -> None:
    _seed(world)
    judge = Judge(
        world, _admit({"op": "add", "text": "delta", "rests_on": []}, new_context="rewritten")
    )
    note = judge.contribute("d")
    assert _context(world) == CONTEXT + "\ndelta"
    assert "[Dropped new_context: context_ops was also sent]" in _notes(world, note)


def test_the_output_cap_does_not_depend_on_the_context(tmp_path: Path) -> None:
    caps = []
    for name, lines in (("small", 1), ("large", 200)):
        w = World(tmp_path / name)
        Judge(
            w,
            {
                **_admit(),
                "context_ops": None,
                "new_context": "\n".join(f"w{i}" for i in range(lines)),
            },
        ).contribute("seed", max_words=2000)
        judge = Judge(w, _admit())
        judge.contribute("x", max_words=2000)
        caps.append(judge.calls[0]["max_tokens"])
        w.store.close()
    assert caps[0] == caps[1]


def test_a_batch_applies_one_op_list(world: World) -> None:
    ids = _seed(world)
    note = _newest(world)
    batch = {
        "verdicts": [{"contribution_id": note, "decision": "accept_as_context", "reasoning": "r"}],
        "directive_ops": [],
        "context_ops": [{"op": "remove", "line_id": ids["alpha one"], "reason": "x"}],
    }
    summary = world.summaries.read(SCOPE)
    lines = context_ops.lines_for(summary.context, world.store.current_context_lines(SCOPE))
    block = SimpleNamespace(input=batch)
    judgment = ScopeManager._parse_batch_judgment(  # noqa: SLF001
        scope=world.fleet.get_scope(SCOPE),
        tool_use_block=block,
        current_summary=summary,
        contributions={note: world.store.get_contribution(note)},
        lines=lines,
    )
    assert "alpha one" not in judgment.new_summary.context
    assert [p["line_id"] for p in judgment.context_plan if p["text"] == "gamma three"] == [
        ids["gamma three"]
    ]


def test_a_refresh_on_additions_drops_the_ops(world: World) -> None:
    ids = _seed(world)
    summary = world.summaries.read(SCOPE)
    judgment = ScopeManager._parse_judgment(  # noqa: SLF001
        scope=world.fleet.get_scope(SCOPE),
        tool_use_block=SimpleNamespace(
            input=_admit({"op": "remove", "line_id": ids["alpha one"], "reason": "x"})
        ),
        current_summary=summary,
        new_contribution=world.store.get_contribution(_newest(world)),
        mode="input_change_refresh",
        context_locked=True,
        lines=context_ops.lines_for(summary.context, world.store.current_context_lines(SCOPE)),
    )
    assert judgment.new_context is None and judgment.context_plan is None
    assert judgment.new_summary.context == summary.context


def test_a_recheck_answer_resolves_its_ops_into_the_context() -> None:
    lines = context_ops.lines_for("alpha\nbeta")
    answer = context_ops.resolve(
        {"context_ops": [{"op": "add", "text": "gamma", "rests_on": ["c_1"]}]}, lines
    )
    assert answer["new_context"] == "alpha\nbeta\ngamma"
    assert [p["line_id"] for p in answer[context_ops.PLAN_KEY][:2]] == [x.line_id for x in lines]


def _newest(world: World) -> str:
    return world.store.page_record(scope_id=SCOPE, limit=1).contributions[0].id


def test_removing_the_first_line_trims_the_blank_after_it_and_loses_no_line_id(
    world: World,
) -> None:
    ids = _seed(world)
    Judge(world, _admit({"op": "remove", "line_id": ids["alpha one"], "reason": "x"})).contribute(
        "d"
    )
    # the blank after the removed line goes, and so does the new first line's indent (the
    # summary file trims its context)
    assert _context(world) == "beta two  \ngamma three"
    rows = _rows(world)
    assert rows["beta two  "].line_id == ids["  beta two  "]
    assert rows["gamma three"].line_id == ids["gamma three"]


def test_removing_the_last_line_trims_only_the_trailing_side(world: World) -> None:
    ids = _seed(world)
    Judge(world, _admit({"op": "remove", "line_id": ids["gamma three"], "reason": "x"})).contribute(
        "d"
    )
    assert _context(world) == "alpha one\n\n  beta two"
    assert _rows(world)["  beta two"].line_id == ids["  beta two  "]


def test_a_rests_on_id_not_shown_to_the_judge_is_dropped_and_noted(world: World) -> None:
    _seed(world)
    judge = Judge(
        world,
        lambda _t, new: _admit({"op": "add", "text": "delta", "rests_on": [new, "c_elsewhere"]}),
    )
    note = judge.contribute("d")
    assert _rows(world)["delta"].rests_on == [note]
    assert "[Dropped rests_on ids not shown in this message: c_elsewhere]" in _notes(world, note)
    assert "dropped and noted in the record" in judge.calls[0]["system"][0]["text"]


def test_a_batch_runs_end_to_end(world: World) -> None:
    ids = _seed(world)

    def answer(**kwargs: object) -> MagicMock:
        members = [c.id for c in world.store.page_record(scope_id=SCOPE, limit=2).contributions]
        return _fake_response(
            {
                "verdicts": [
                    {"contribution_id": m, "decision": "accept_as_context", "reasoning": "r"}
                    for m in members
                ],
                "directive_ops": [],
                "context_ops": [
                    {"op": "add", "text": "delta", "rests_on": members},
                    {"op": "remove", "line_id": ids["gamma three"], "reason": "x"},
                ],
            }
        )

    client = MagicMock()
    client.messages.create.side_effect = answer
    members = [_pending(world, "one"), _pending(world, "two")]
    _judge_batch_and_record(
        scope=world.fleet.get_scope(SCOPE),
        stratum=world.fleet.strata[0],
        contributions=[world.store.get_contribution(m) for m in members],
        fleet=world.fleet,
        record_store=world.store,
        summary_store=world.summaries,
        scope_manager=ScopeManager(client=client),
        summary_max_words=500,
    )
    assert _context(world) == "alpha one\n\n  beta two  \ndelta"
    rows = _rows(world)
    assert sorted(rows["delta"].rests_on) == sorted(members)
    assert rows["alpha one"].line_id == ids["alpha one"]


@pytest.mark.parametrize("tool", [ATTRIBUTION_RECHECK_TOOL, RELATION_RECHECK_TOOL])
def test_the_recheck_tools_take_ops(tool: dict) -> None:
    properties = tool["input_schema"]["properties"]
    assert "new_context" not in properties and "context_ops" in properties


def test_the_attribution_re_ask_applies_ops() -> None:
    content = "we decided to only escalate to SEV-1 if error rate exceeds 5%."
    client = MagicMock()
    client.messages.create.side_effect = [
        attr._ordinary_decline("Manufactured attribution: no one spoke, no publication."),
        attr._reask_response(
            ground_kind="first_hand_own",
            span=content,
            context_ops=[{"op": "add", "text": "Escalate above 5%.", "rests_on": []}],
        ),
    ]
    judgment, _ = attr._judge(client, content, "x")
    assert judgment.decision == "accept_as_context"
    assert judgment.new_context == attr.CURRENT_SUMMARY.context + "\nEscalate above 5%."
    assert judgment.context_plan[-1]["changed"] is True
    assert "CONTEXT LINES" in str(client.messages.create.call_args_list[1].kwargs["messages"])


def test_the_relation_re_ask_applies_ops() -> None:
    content = "Alerting now escalates to SEV-1 at or below 300 ms p99 latency."
    client = MagicMock()
    client.messages.create.side_effect = [
        rel._ordinary_decline(rel._decline_reasoning()),
        rel._reask_response(
            relation="tightens",
            tighten_kind="rule",
            kept_span="escalates to SEV-1 at or below 300 ms p99 latency",
            context_ops=[{"op": "add", "text": "Hotfixes need sign-off.", "rests_on": []}],
        ),
    ]
    judgment, _ = rel._judge(client, content, proposed_classification="context")
    assert judgment.decision == "accept_as_context"
    assert judgment.new_context == rel.CURRENT_SUMMARY.context + "\nHotfixes need sign-off."


def test_a_refresh_with_ops_applies_them(world: World) -> None:
    ids = _seed(world)
    summary = world.summaries.read(SCOPE)
    judgment = ScopeManager._parse_judgment(  # noqa: SLF001
        scope=world.fleet.get_scope(SCOPE),
        tool_use_block=SimpleNamespace(
            input=_admit({"op": "remove", "line_id": ids["gamma three"], "reason": "x"})
        ),
        current_summary=summary,
        new_contribution=world.store.get_contribution(_newest(world)),
        mode="input_change_refresh",
        lines=context_ops.lines_for(summary.context, world.store.current_context_lines(SCOPE)),
    )
    assert judgment.new_summary.context == "alpha one\n\n  beta two"


def _pending(world: World, content: str) -> str:
    return world.store.append_contribution(
        scope_id=SCOPE,
        content=content,
        proposed_classification="context",
        subject=None,
        supersedes=None,
        contributor=ContributorRef(
            scope_id=SCOPE, skill=None, session_id="s1", ts="2026-12-22T00:00:00Z"
        ),
    ).id


def test_stats_memory_shows_the_fallback_per_scope_and_day(world: World) -> None:
    def report() -> dict:
        return metrics.memory_report(world.store, since_days=7, scope_id=None, fleet=world.fleet)

    assert report()["new_context_fallback"] == {}
    assert "new_context fallback" in metrics.format_memory_report(report())
    for text in ("one", "two"):
        Judge(world, {**_admit(), "context_ops": None, "new_context": text}).contribute(text)
    day = world.store.list_metric_events(kind="new_context_fallback")[0]["at"][:10]
    assert report()["new_context_fallback"] == {SCOPE: {day: 2}}
    assert f"{SCOPE} {day}: 2" in metrics.format_memory_report(report())
    json.dumps(report()["new_context_fallback"])


def test_lineage_built_from_rests_on_matches_what_the_old_answer_recorded(tmp_path: Path) -> None:
    """The same change said both ways stores the same lineage and the same order check."""
    stored = {}
    for way in ("old", "ops"):
        w = World(tmp_path / way)
        w.summaries.attach_snapshots(w.store.snapshot_sink(None))
        first = Judge(w, {**_admit(), "context_ops": None, "new_context": "one"}).contribute("a")
        second = Judge(w, {**_admit(), "context_ops": None, "new_context": "one\ntwo"}).contribute(
            "b"
        )
        ids = {r.text: r.line_id for r in w.store.current_context_lines(SCOPE)}
        if way == "old":
            answer = lambda _t, new, first=first: {  # noqa: E731
                **_admit(),
                "context_ops": None,
                "new_context": "one\nthree",
                "context_lineage": [
                    {"line": 1, "sources": [first]},
                    {"line": 2, "sources": [new]},
                ],
            }
            third = Judge(w, answer).contribute("c", max_words=4)
        else:
            third = Judge(
                w,
                lambda _t, new, line=ids["two"]: _admit(
                    {"op": "replace", "line_id": line, "text": "three", "rests_on": [new]}
                ),
            ).contribute("c", max_words=4)
        names = {first: "first", second: "second", third: "third"}
        entries = w.store.context_lineage_for(SCOPE, context_hash("one\nthree"))
        measure = w.store.condensation_order_metrics()
        stored[way] = (
            [(e.line, [names[i] for i in e.sources]) for e in entries],
            measure["measured"],
            measure["unmeasured_by_reason"],
        )
        w.store.close()
    assert stored["ops"] == stored["old"]
    assert stored["ops"][0] == [(1, ["first"]), (2, ["third"])]


def _old_judges(answer: dict) -> tuple:
    """A judge object with the 1.24.1 signature (no ``context_lines``) and a wrapper that takes
    any keyword and forwards it there. Built here, not at module level, on purpose: they stand
    for an older judge, which the in-repo "every fake takes **kwargs" scan must not require."""

    class Judge1241:
        """A judge object with the 1.24.1 signature: no ``context_lines``."""

        def __init__(self, answer: dict) -> None:
            client = MagicMock()
            client.messages.create.return_value = _fake_response(answer)
            self.manager = ScopeManager(client=client)
            self.calls = 0

        def judge(self, *, scope, stratum, current_summary, recent_contributions, new_contribution,
                  ancestor_directives=None, summary_max_words=500, entitlement=None,
                  operator_memory=None, current_publication=None, peer_publications=None,
                  parent_publication=None, window_verbatim_tail=0, mode="ordinary",
                  input_changes=None, change_id=None, hop=0, acted_on_target=None,
                  examined_context=None, adopted_proposal=None, lineage_view=None):  # fmt: skip
            self.calls += 1
            kwargs = {k: v for k, v in locals().items() if k not in ("self", "__class__")}
            if not kwargs["window_verbatim_tail"]:
                del kwargs["window_verbatim_tail"]
            return self.manager.judge(**kwargs)

        def judge_batch(self, *, scope, stratum, current_summary, recent_contributions,
                        new_contributions, ancestor_directives=None, summary_max_words=500,
                        entitlement=None, operator_memory=None, current_publication=None,
                        peer_publications=None, parent_publication=None, window_verbatim_tail=0,
                        mode="ordinary", input_changes=None, change_ids=(), hop=0,
                        examined_context=None, adopted_proposals=None,
                        lineage_view=None):  # fmt: skip
            self.calls += 1
            kwargs = {k: v for k, v in locals().items() if k not in ("self", "__class__")}
            if not kwargs["window_verbatim_tail"]:
                del kwargs["window_verbatim_tail"]
            return self.manager.judge_batch(**kwargs)

    class Forwarder:
        """A wrapper that accepts any keyword and hands them all to an older judge."""

        def __init__(self, inner: Judge1241) -> None:
            self.inner = inner

        def judge(self, **kwargs: object) -> object:
            return self.inner.judge(**kwargs)

        def judge_batch(self, **kwargs: object) -> object:
            return self.inner.judge_batch(**kwargs)

    old = Judge1241(answer)
    return old, Forwarder(old)


@pytest.mark.parametrize("wrap", [False, True], ids=["plain", "forwarder"])
@pytest.mark.parametrize("path", ["single", "refresh", "batch"])
def test_a_judge_with_the_old_signature_still_judges(world: World, path: str, wrap: bool) -> None:
    ids = _seed(world)
    note = _pending(world, "delta")
    add = {"op": "add", "text": "delta", "rests_on": [note]}
    answer = _admit(add)
    if path == "batch":
        other = _pending(world, "epsilon")
        answer = {
            "verdicts": [
                {"contribution_id": m, "decision": "accept_as_context", "reasoning": "r"}
                for m in (note, other)
            ],
            "directive_ops": [],
            "context_ops": [add],
        }
    old, forwarder = _old_judges(answer)
    kwargs = {
        "scope": world.fleet.get_scope(SCOPE),
        "stratum": world.fleet.strata[0],
        "fleet": world.fleet,
        "record_store": world.store,
        "summary_store": world.summaries,
        "scope_manager": forwarder if wrap else old,
        "summary_max_words": 500,
    }
    if path == "batch":
        members = [world.store.get_contribution(m) for m in (note, other)]
        _judge_batch_and_record(contributions=members, **kwargs)
    else:
        mode = {"mode": "input_change_refresh"} if path == "refresh" else {}
        _judge_and_record(contribution=world.store.get_contribution(note), **kwargs, **mode)
    assert old.calls == 1
    assert _context(world) == CONTEXT + "\ndelta"
    assert _rows(world)["alpha one"].line_id == ids["alpha one"]
