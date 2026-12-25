"""Why the operator replaced a directive (1.26 S7, #304): optional at the route and at the command
line, required by the Console, and shown in the history of the old and the new directive."""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path
from typing import Any

import pytest

from strata.__main__ import main
from strata.record_store import RecordStore
from strata.settings import get_settings
from tests.test_app_operator_actions import _seed_directive, client  # noqa: F401

NEW = "Unload cold goods at gates 3 and 4."


def _acts(db_path: str | Path, item_id: str) -> list[dict[str, Any]]:
    with RecordStore(str(db_path)) as store:
        return store.list_attention_acts(item_id)


def _rows(db_path: str | Path) -> int:
    with RecordStore(str(db_path)) as store:
        return store._conn.execute("SELECT COUNT(*) FROM attention_acts").fetchone()[0]


@pytest.fixture
def no_room(monkeypatch: pytest.MonkeyPatch) -> None:
    """The record takes everything except the operator's acts."""

    def refuse(*args: Any, **kwargs: Any) -> None:
        raise sqlite3.OperationalError("database or disk is full")

    monkeypatch.setattr(RecordStore, "record_attention_act", refuse)


def _replace(client: Any, directive_id: str, **body: Any) -> dict[str, Any]:  # noqa: F811
    answer = client.post(
        f"/scopes/{client.scope_id}/directives/{directive_id}/supersede",
        json={"content": NEW, "subject": "Gate 3", **body},
    )
    assert answer.status_code == 200, answer.text
    return answer.json()


def test_the_reason_is_kept_for_the_old_and_the_new_directive(client: Any) -> None:  # noqa: F811
    old = _seed_directive(client)
    new = _replace(client, old, reason=" Gate 4 has a cold store now. ")["directive"]["id"]
    [act] = _acts(client.db_path, old)
    assert act == _acts(client.db_path, new)[0]
    assert (
        act["action"],
        act["kind"],
        act["scope_id"],
        act["ids"],
        act["actor"],
        act["reason"],
    ) == (
        "replace_directive",
        "directive",
        client.scope_id,
        [old, new],
        "operator",
        "Gate 4 has a cold store now.",
    )
    for item in (old, new):
        steps = client.get(f"/history/{item}").json()["steps"]
        [step] = [s for s in steps if s["step"] == "operator_action"]
        assert step["action"] == "replace_directive"
        assert step["reason"] == "Gate 4 has a cold store now."


@pytest.mark.parametrize("body", [{}, {"reason": None}, {"reason": "  "}])
def test_a_call_without_a_reason_writes_no_act_and_answers_as_before(
    client: Any,  # noqa: F811
    body: dict[str, Any],
) -> None:
    old = _seed_directive(client)
    answer = _replace(client, old, **body)
    made = answer["directive"]
    assert answer == {
        "scope_id": client.scope_id,
        "superseded_directive_id": old,
        "directive": {**made, "content": NEW, "subject": "Gate 3", "source_scope_id": "operator"},
    }
    assert _rows(client.db_path) == 0
    summary = client.get(f"/scopes/{client.scope_id}/summary").json()
    assert [d["content"] for d in summary["directives"]] == [NEW]


@pytest.mark.parametrize("act", ["supersede", "retire"])
def test_a_directive_that_was_already_replaced_is_refused_with_words(
    client: Any,  # noqa: F811
    act: str,
) -> None:
    """The Console shows these words when its page is out of date."""
    old = _seed_directive(client)
    _replace(client, old)
    answer = client.post(
        f"/scopes/{client.scope_id}/directives/{old}/{act}",
        json={"content": NEW, "reason": "Again."} if act == "supersede" else {"reason": "Again."},
    )
    assert answer.status_code == 404
    assert f"Directive {old!r} not found in scope" in answer.json()["detail"]


def test_a_refused_replacement_keeps_no_reason(client: Any) -> None:  # noqa: F811
    answer = client.post(
        f"/scopes/{client.scope_id}/directives/c_unknown/supersede",
        json={"content": NEW, "reason": "Because."},
    )
    assert answer.status_code == 404
    assert _rows(client.db_path) == 0


def test_a_reason_that_cannot_be_kept_does_not_undo_or_hide_the_replacement(
    client: Any,  # noqa: F811
    no_room: None,
    caplog: pytest.LogCaptureFixture,
) -> None:
    old = _seed_directive(client)
    answer = _replace(client, old, reason="Gate 4 has a cold store now.")
    new = answer["directive"]["id"]
    assert answer["reason_kept"] is False
    assert answer["superseded_directive_id"] == old
    summary = client.get(f"/scopes/{client.scope_id}/summary").json()
    assert [(d["id"], d["content"]) for d in summary["directives"]] == [(new, NEW)]
    assert f"could not keep the reason for replacing {old} with {new}" in caplog.text
    assert "database or disk is full" in caplog.text


def test_without_a_reason_there_is_nothing_that_could_not_be_kept(
    client: Any,  # noqa: F811
    no_room: None,
) -> None:
    assert "reason_kept" not in _replace(client, _seed_directive(client))


@pytest.mark.parametrize("kept", [True, False])
@pytest.mark.parametrize("reason", ["The cold store moved.", None])
@pytest.mark.parametrize("kind", ["c_", "op_"])
def test_the_command_line_takes_the_same_reason_for_both_kinds_of_id(
    client: Any,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    request: pytest.FixtureRequest,
    kind: str,
    reason: str | None,
    kept: bool,
) -> None:
    here = Path(client.db_path).parent
    monkeypatch.chdir(here)
    monkeypatch.setenv("STRATA_FLEET_CONFIG", str(here / "fleet.yaml"))
    monkeypatch.setenv("STRATA_DB_PATH", client.db_path)
    monkeypatch.setenv("STRATA_SUMMARIES_DIR", client.summaries_dir)
    get_settings.cache_clear()
    if kind == "c_":
        old = _seed_directive(client)
    else:
        assert main(["operator", "publish", client.scope_id, "--content", "Use gate 2."]) == 0
        old = re.findall(r"\[(\w+)\]", capsys.readouterr().out)[0]
    assert old.startswith(kind)
    if not kept:
        request.getfixturevalue("no_room")
    given = [] if reason is None else ["--reason", reason]
    assert main(["operator", "supersede", client.scope_id, old, "--content", NEW, *given]) == 0
    said = capsys.readouterr()
    new = re.findall(r"\[(\w+)\]", said.out)[0]
    lost = reason is not None and not kept
    assert ("It is replaced, but the reason could not be kept." in said.err) is lost
    assert new.startswith(kind) and new != old
    acts = [(a["ids"], a["reason"]) for a in _acts(client.db_path, new)]
    assert acts == ([] if reason is None or lost else [([old, new], reason)])
