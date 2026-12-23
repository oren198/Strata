"""1.25 A1: "what happened to my note?" answered mechanically on read.

`strata_read_contribution` adds, for an ADMITTED note only, ``admitted_at`` (the judgment's
created_at), ``in_summary`` (from the current summary's lineage: the context's stored
`context_lineage` rows for exactly the current text, or the directive's own id in the
summary) and ``dropped_at`` / ``dropped_by`` (the `condensation_drops` row that records the
note leaving; null while it is still in). A declined or pending note gets none of these keys.

`strata_read_scope_record` and `strata record` take a filter, admitted_not_in_summary, that
keeps only admitted notes no longer in the current summary. The default reads are unchanged.

The notes are made through the real engine path (`run_contribution` with a scripted judge),
so the lineage and the drop row are the ones the engine itself writes."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Literal
from unittest.mock import MagicMock, patch

import pytest
import yaml

from strata.app import run_contribution
from strata.fleet_config import FleetConfig
from strata.lineage import context_hash
from strata.migrator import run_migrations
from strata.record_store import ContributorRef, RecordStore
from strata.scope_manager import ScopeManager
from strata.summary_store import SummaryStore
from tests.test_mcp_server import _load_mcp_module
from tests.test_scope_manager import _fake_response

SCOPE = "g_sv"
BUDGET = 10  # words: small, so the third write is offered the lineage field
NOTE_KEYS = {"admitted_at", "in_summary", "dropped_at", "dropped_by"}

_FLEET = {
    "strata": [{"id": "L0", "name": "executive", "ordinal": 0}],
    "scopes": [{"id": SCOPE, "name": "SV", "stratum_id": "L0"}],
    "edges": [],
}


@pytest.fixture(autouse=True)
def _clear_settings_cache():  # noqa: ANN202
    from strata.settings import get_settings

    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


class World:
    """One scope, a migrated store and a summaries dir, written through the engine."""

    def __init__(self, root: Path) -> None:
        root.mkdir(parents=True, exist_ok=True)
        self.root = root
        self.fleet_path = root / "fleet.yaml"
        self.fleet_path.write_text(yaml.dump(_FLEET), encoding="utf-8")
        self.db_path = str(root / "record.db")
        self.summaries_dir = str(root / "summaries")
        run_migrations(self.db_path)
        self.fleet = FleetConfig.load(self.fleet_path)
        self.store = RecordStore(self.db_path)
        self.summaries = SummaryStore(self.summaries_dir)

    def contribute(
        self,
        content: str,
        answer: dict | Callable[[str], dict],
        *,
        classification: Literal["context", "directive"] = "context",
    ) -> str:
        """Contribute *content*; the scripted judge answers *answer*, or *answer(new_id)* when
        the answer has to name the note being judged (its id exists only once appended)."""

        def respond(**_kwargs: object) -> MagicMock:
            if callable(answer):
                newest = self.store.page_record(scope_id=SCOPE, limit=1).contributions[0].id
                return _fake_response(answer(newest))
            return _fake_response(answer)

        client = MagicMock()
        client.messages.create.side_effect = respond
        outcome = run_contribution(
            scope=self.fleet.get_scope(SCOPE),
            stratum=self.fleet.strata[0],
            content=content,
            proposed_classification=classification,
            subject=None,
            supersedes=None,
            contributor=ContributorRef(
                scope_id=SCOPE, skill=None, session_id="s1", ts="2026-12-20T00:00:00Z"
            ),
            fleet=self.fleet,
            record_store=self.store,
            summary_store=self.summaries,
            scope_manager=ScopeManager(client=client),
            summary_max_words=BUDGET,
        )
        return outcome.contribution_id


def _admit(new_context: str, lineage: list | None = None) -> dict:
    body = {
        "decision": "accept_as_context",
        "reasoning": "A useful note.",
        "directive_ops": [],
        "new_context": new_context,
    }
    if lineage is not None:
        body["context_lineage"] = lineage
    return body


def _decline() -> dict:
    return {
        "decision": "decline",
        "reasoning": "Not memory-worthy.",
        "directive_ops": [],
        "new_context": None,
    }


@pytest.fixture
def notes(tmp_path: Path) -> tuple[World, dict[str, str]]:
    """Three notes: (a) kept, (b) admitted then condensed out, (c) declined, plus (d) pending.

    Write 1 admits (b) as the context's only line (the engine stores the chain base itself).
    Write 2 admits (a) as one appended line (the engine carries the chain). Write 3 is near the
    budget, so the judge reports `context_lineage`; it condenses (b)'s line away and the engine
    writes a `condensation_drops` row for it. Then (c) is declined and (d) is never judged."""
    w = World(tmp_path / "w")
    b = w.contribute("beta one two", _admit("beta one two"))
    a = w.contribute("alpha three four", _admit("beta one two\nalpha three four"))
    e = w.contribute(
        "gamma five six",
        lambda new: _admit(
            "alpha three four\ngamma five six",
            [{"line": 1, "sources": [a]}, {"line": 2, "sources": [new]}],
        ),
    )
    c = w.contribute("delta seven eight", _decline())
    d = w.store.append_contribution(
        scope_id=SCOPE,
        content="epsilon never judged",
        proposed_classification="context",
        subject=None,
        supersedes=None,
        contributor=ContributorRef(
            scope_id=SCOPE, skill=None, session_id="s1", ts="2026-12-20T00:00:00Z"
        ),
    ).id
    return w, {"kept": a, "dropped": b, "third": e, "declined": c, "pending": d}


def _mcp(w: World):  # noqa: ANN202
    mod = _load_mcp_module(w.db_path, w.summaries_dir, str(w.fleet_path))
    mod._record_store = RecordStore(w.db_path)
    mod._summary_store = SummaryStore(w.summaries_dir)
    return mod


async def _read(w: World, contribution_id: str) -> dict:
    mod = _mcp(w)
    with (
        patch.object(mod, "_AGENT_SCOPE", SCOPE),
        patch.object(mod, "_load_fleet", return_value=w.fleet),
    ):
        return await mod.strata_read_contribution(contribution_id)


async def _record(w: World, **kwargs) -> dict:  # noqa: ANN003
    mod = _mcp(w)
    with (
        patch.object(mod, "_AGENT_SCOPE", SCOPE),
        patch.object(mod, "_load_fleet", return_value=w.fleet),
    ):
        return await mod.strata_read_scope_record(SCOPE, **kwargs)


# -- the setup is what the engine wrote ------------------------------------------------------


def test_the_world_is_what_the_engine_wrote(notes) -> None:  # noqa: ANN001
    w, ids = notes
    context = w.summaries.read(SCOPE).context
    assert context == "alpha three four\ngamma five six"
    lineage = w.store.context_lineage_for(SCOPE, context_hash(context))
    assert lineage is not None
    assert [e.sources for e in lineage] == [(ids["kept"],), (ids["third"],)]
    drops = w.store.list_condensation_drops(contribution_id=ids["dropped"])
    assert len(drops) == 1


# -- (a) admitted and still in the summary ---------------------------------------------------


async def test_a_note_still_in_the_summary(notes) -> None:  # noqa: ANN001
    w, ids = notes
    result = await _read(w, ids["kept"])
    judgment = w.store.get_record_entry(ids["kept"]).judgment
    assert result["admitted_at"] == judgment.created_at
    assert result["in_summary"] is True
    assert result["dropped_at"] is None and result["dropped_by"] is None


def _line_drop(w, note_id: str) -> dict:  # noqa: ANN001
    """The newest context-line drop row that names *note_id* (1.25 B3)."""
    rows = w.store.list_context_line_drops(scope_id=SCOPE)
    return [r for r in rows if note_id in r["dropped_ids"]][-1]


# -- (b) admitted, then condensed out --------------------------------------------------------


async def test_a_note_condensed_out_names_its_drop_row(notes) -> None:  # noqa: ANN001
    w, ids = notes
    result = await _read(w, ids["dropped"])
    drop = _line_drop(w, ids["dropped"])
    judgment = w.store.get_record_entry(ids["dropped"]).judgment
    assert result["admitted_at"] == judgment.created_at
    assert result["in_summary"] is False
    assert result["dropped_at"] == drop["created_at"]
    assert result["dropped_by"] == drop["id"]


# -- (c) declined, and pending: none of the keys ---------------------------------------------


async def test_a_declined_note_gets_none_of_the_keys(notes) -> None:  # noqa: ANN001
    w, ids = notes
    assert set(await _read(w, ids["kept"])) >= NOTE_KEYS  # the admitted note beside it has them
    result = await _read(w, ids["declined"])
    assert result["state"]["decision"] == "decline"
    assert NOTE_KEYS.isdisjoint(result)


async def test_a_pending_note_gets_none_of_the_keys(notes) -> None:  # noqa: ANN001
    w, ids = notes
    assert set(await _read(w, ids["dropped"])) >= NOTE_KEYS  # the admitted note beside it has them
    result = await _read(w, ids["pending"])
    assert result["state"]["state"] == "pending"
    assert NOTE_KEYS.isdisjoint(result)


# -- in_summary comes from the lineage, not from the text ------------------------------------


async def test_in_summary_follows_the_lineage_not_the_text(tmp_path: Path) -> None:
    """The third write rewords (a) and says its line rests on (a): the text no longer holds
    (a) verbatim (the engine writes a drop row for it), but the lineage says it is in."""
    w = World(tmp_path / "w")
    first = w.contribute("alpha three four", _admit("alpha three four"))
    w.contribute("beta one two", _admit("alpha three four\nbeta one two"))
    w.contribute(
        "gamma five six",
        lambda new: _admit(
            "alpha 3 4\ngamma five six",
            [{"line": 1, "sources": [first]}, {"line": 2, "sources": [new]}],
        ),
    )
    assert w.store.list_condensation_drops(contribution_id=first)  # the text test fired
    result = await _read(w, first)
    assert result["in_summary"] is True
    assert result["dropped_at"] is None and result["dropped_by"] is None


async def test_no_stored_lineage_for_the_current_text_is_unknown_not_a_guess(
    tmp_path: Path,
) -> None:
    """A two-line rewrite under half the budget is not offered the lineage field, so nothing
    is stored for the current text. The engine cannot say, and the read says null."""
    w = World(tmp_path / "w")
    first = w.contribute("alpha", _admit("alpha"))
    w.contribute("beta", _admit("alpha beta\ngamma"))  # rewrite, 3 words < 5: not offered
    assert w.store.context_lineage_for(SCOPE, context_hash("alpha beta\ngamma")) is None
    result = await _read(w, first)
    assert result["in_summary"] is None
    assert result["dropped_at"] is None and result["dropped_by"] is None


async def test_a_drop_row_from_before_the_note_came_back_is_not_its_leaving(
    tmp_path: Path,
) -> None:
    """(b) is condensed out (drop row at v3), the judge brings it back as a reworded line at v4
    (the lineage names it again), then condenses it out again at v5 with no new drop row (its
    words were already gone). The v3 row does not say when it left, so the read says null."""
    w = World(tmp_path / "w")
    b = w.contribute("beta one two", _admit("beta one two"))
    a = w.contribute("alpha three four", _admit("beta one two\nalpha three four"))
    g = w.contribute(
        "gamma five six",
        lambda new: _admit(
            "alpha three four\ngamma five six",
            [{"line": 1, "sources": [a]}, {"line": 2, "sources": [new]}],
        ),
    )
    (old_drop,) = w.store.list_condensation_drops(contribution_id=b)
    w.contribute(
        "zeta",
        lambda _new: _admit(  # not a plain append, so the judge's lineage is the one stored
            "beta again\nalpha three four\ngamma five six",
            [{"line": 1, "sources": [b]}, {"line": 2, "sources": [a]}, {"line": 3, "sources": [g]}],
        ),
    )
    assert (await _read(w, b))["in_summary"] is True
    w.contribute(
        "delta",
        lambda new: _admit(
            "alpha three four\ngamma five six\ndelta",
            [
                {"line": 1, "sources": [a]},
                {"line": 2, "sources": [g]},
                {"line": 3, "sources": [new]},
            ],
        ),
    )
    assert w.store.list_condensation_drops(contribution_id=b) == [old_drop]  # no new row
    assert w.store.context_lineage_versions_naming(SCOPE, b)[-1] > old_drop.summary_version
    result = await _read(w, b)
    assert result["in_summary"] is False
    newest = _line_drop(w, b)  # the second leaving, not the v3 row
    assert newest["version"] > old_drop.summary_version
    assert result["dropped_by"] == newest["id"] and result["dropped_at"] == newest["created_at"]


# -- a directive: in the summary by its own id, out by its retirement row ---------------------


async def test_a_directive_is_in_by_its_id_and_out_by_its_retirement_row(
    tmp_path: Path,
) -> None:
    """A directive keeps its contribution id in the summary, so that id is its lineage. When
    the operator retires it, the retirement row records it leaving."""
    from strata.operator import operator_retire

    w = World(tmp_path / "w")
    rule = w.contribute(
        "Always run the tests before a merge.",
        {
            "decision": "accept_as_directive",
            "reasoning": "A rule.",
            "directive_ops": [{"op": "append"}],
            "new_context": None,
        },
        classification="directive",
    )
    assert [d.id for d in w.summaries.read(SCOPE).directives] == [rule]
    before = await _read(w, rule)
    assert before["in_summary"] is True
    assert before["dropped_at"] is None and before["dropped_by"] is None

    retirement = operator_retire(
        SCOPE,
        rule,
        "no longer needed",
        fleet=w.fleet,
        record_store=w.store,
        summary_store=w.summaries,
    )
    after = await _read(w, rule)
    assert after["admitted_at"] == before["admitted_at"]
    assert after["in_summary"] is False
    assert after["dropped_at"] == retirement.created_at
    assert after["dropped_by"] == retirement.id
    page = await _record(w, admitted_not_in_summary=True)
    assert [c["id"] for c in page["contributions"]] == [rule]


# -- the record filter -------------------------------------------------------------------------


async def test_the_filter_keeps_only_admitted_notes_no_longer_in_the_summary(notes) -> None:  # noqa: ANN001
    w, ids = notes
    page = await _record(w, admitted_not_in_summary=True)
    assert [c["id"] for c in page["contributions"]] == [ids["dropped"]]
    assert page["page"]["total"] == 1 and page["page"]["next_before_id"] is None
    assert [s["contribution_id"] for s in page["contribution_states"]] == [ids["dropped"]]


def test_the_cli_filter_prints_only_admitted_notes_no_longer_in_the_summary(
    notes,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from strata.__main__ import main

    w, ids = notes
    monkeypatch.chdir(w.root)
    monkeypatch.setenv("STRATA_FLEET_CONFIG", str(w.fleet_path))
    monkeypatch.setenv("STRATA_DB_PATH", w.db_path)
    monkeypatch.setenv("STRATA_SUMMARIES_DIR", w.summaries_dir)
    from strata.settings import get_settings

    get_settings.cache_clear()  # the engine writes above may have cached other paths
    assert main(["record", SCOPE, "--admitted-not-in-summary"]) == 0
    out = capsys.readouterr().out
    assert ids["dropped"] in out
    for other in ("kept", "third", "declined", "pending"):
        assert ids[other] not in out


# -- backward compatibility --------------------------------------------------------------------


async def test_the_old_keys_are_unchanged(notes) -> None:  # noqa: ANN001
    """Every key the read returned before is still there with the same value; only the four
    note keys are new, and only on an admitted note. The default record read is unchanged."""
    w, ids = notes
    entry = w.store.get_record_entry(ids["kept"])
    result = await _read(w, ids["kept"])
    from dataclasses import asdict

    assert set(result) - NOTE_KEYS == {
        "contribution",
        "state",
        "judgment",
        "judgment_attempts",
        "raised_to",
    }
    assert result["contribution"] == asdict(entry.contribution)
    assert result["state"] == asdict(entry.state)
    assert result["judgment"] == asdict(entry.judgment)
    assert result["judgment_attempts"] == []
    assert result["raised_to"] is None

    default = await _record(w)
    explicit_off = await _record(w, admitted_not_in_summary=False)
    assert default == explicit_off
    assert set(default) == {
        "contributions",
        "judgments",
        "judgment_attempts",
        "contribution_states",
        "condensation_drops",
        "claim_carrier_checks",
        "page",
    }
    assert default["page"]["total"] == 5
    assert len(default["contributions"]) == 5


# -- the filter's empty and paged cases (review follow-up) --------------------------------------


async def test_the_filter_on_a_scope_with_nothing_dropped_is_an_empty_page(tmp_path: Path) -> None:
    w = World(tmp_path / "w")
    w.contribute("alpha three four", _admit("alpha three four"))
    page = await _record(w, admitted_not_in_summary=True)
    assert page["contributions"] == []
    assert page["page"]["total"] == 0 and page["page"]["next_before_id"] is None


def test_a_restricted_page_walks_with_the_cursor_and_never_leaks_other_rows(notes) -> None:  # noqa: ANN001
    w, ids = notes
    wanted = {ids["dropped"], ids["declined"]}
    first = w.store.page_record(scope_id=SCOPE, limit=1, only_ids=wanted)
    assert first.total == 2 and len(first.contributions) == 1
    assert first.next_before_id is not None
    second = w.store.page_record(
        scope_id=SCOPE, limit=1, before_id=first.next_before_id, only_ids=wanted
    )
    assert len(second.contributions) == 1 and second.next_before_id is None
    seen = [c.id for c in first.contributions + second.contributions]
    assert set(seen) == wanted and len(seen) == 2
    assert w.store.page_record(scope_id=SCOPE, only_ids=[]).total == 0
