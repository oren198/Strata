"""#321: the operator's third answer to a held weaker note, ``keep_context``.

It is a review act like approve and reject. The last test fails when an act kind the store allows is
not handled by every act reader and writer.
"""

from __future__ import annotations

import re
import sqlite3
import typing
from pathlib import Path

import pytest

from strata import attention_actions, review
from strata.__main__ import main
from strata.migrator import run_migrations
from strata.record_store import REVIEW_ACTIONS, ReviewAct
from tests.weaker_rule_world import OWN, SCOPE, WEAKER, WeakerWorld

CONSOLE = Path(__file__).resolve().parents[1] / "src" / "strata" / "_ui"


def _held(tmp_path: Path, **kwargs: object) -> tuple[WeakerWorld, str]:
    world = WeakerWorld(tmp_path, "manual")
    world.contribute(**kwargs)  # type: ignore[arg-type]
    (item,) = review.list_held(record_store=world.records).items
    return world, item.id


def _state(world: WeakerWorld, item_id: str):  # noqa: ANN202
    states = world.records.list_contribution_states(scope_id=SCOPE)
    return next(s for s in states if s.contribution_id == item_id)


def _dispose(world: WeakerWorld, item_id: str, action: str) -> ReviewAct:
    common = {"operator": "op", "fleet": world.fleet, "record_store": world.records}
    if action == "approve":
        return review.approve(item_id, summary_store=world.summaries, **common)
    if action == "keep_context":
        return review.keep_context(item_id, summary_store=world.summaries, **common)
    return review.reject(item_id, "No.", summary_store=world.summaries, **common)


def test_store_as_a_rule(tmp_path: Path) -> None:
    world, item = _held(tmp_path)

    assert _dispose(world, item, "approve").action == "approve"

    assert world.rules()[item] == WEAKER


def test_store_as_context(tmp_path: Path) -> None:
    world, item = _held(tmp_path)

    assert _dispose(world, item, "keep_context").action == "keep_context"

    assert world.rules() == {world.own: OWN}
    assert "(weaker than inherited c_backup; not a rule)" in world.context()
    assert WEAKER in world.context()
    state = _state(world, item)
    assert state.disposition == "kept_context" and state.accepted
    assert state.decision == "accept_as_directive"  # the verdict stays as the judge gave it
    assert item in [c.id for c in world.records.list_accepted_context_contributions(scope_id=SCOPE)]
    assert review.list_held(record_store=world.records).count == 0
    with pytest.raises(review.ReviewRefusal):
        _dispose(world, item, "approve")


def test_keeping_as_context_leaves_the_replaced_rule(tmp_path: Path) -> None:
    world = WeakerWorld(tmp_path, "manual")
    world.verdict["directive_ops"] = [{"op": "supersede", "id": world.own}, {"op": "append"}]
    world.contribute(supersedes=world.own)
    (held,) = review.list_held(record_store=world.records).items
    assert held.weaker_than["replaces"] == [world.own]

    _dispose(world, held.id, "keep_context")

    assert world.rules() == {world.own: OWN}


def test_decline(tmp_path: Path) -> None:
    world, item = _held(tmp_path)

    assert _dispose(world, item, "reject").action == "reject"

    assert world.rules() == {world.own: OWN} and WEAKER not in world.context()


def test_only_a_weaker_note_can_be_kept_as_context(tmp_path: Path) -> None:
    world = WeakerWorld(tmp_path, "manual")
    world.strength = [{"adds_requirement": False, "weaker_force": False, "only_some_cases": False}]
    world.contribute()
    (item,) = review.list_held(record_store=world.records).items

    with pytest.raises(review.ReviewRefusal):
        _dispose(world, item.id, "keep_context")


def test_the_needs_you_page_offers_it_to_the_operator(tmp_path: Path) -> None:
    assert "held_keep_context" in attention_actions._RUN  # noqa: SLF001


def test_no_agent_tool_keeps_a_note_as_context() -> None:
    server = Path(__file__).resolve().parents[1] / "src" / "strata" / "mcp" / "server.py"
    assert not re.search(r"def strata_\w*keep", server.read_text(encoding="utf-8"))
    assert "keep_context(" not in server.read_text(encoding="utf-8")


def test_the_upgrade_keeps_every_stored_review_row(tmp_path: Path) -> None:
    source = Path(__file__).resolve().parents[1] / "src" / "strata" / "_migrations"
    before = tmp_path / "before"
    before.mkdir()
    for path in sorted(source.glob("*.sql")):
        if path.name < "0054":
            (before / path.name).write_bytes(path.read_bytes())
    db = str(tmp_path / "strata.db")
    run_migrations(db, migrations_dir=before)
    with sqlite3.connect(db) as conn:
        conn.executescript(
            "INSERT INTO contributions (id, scope_id, content, proposed_classification, "
            "contributor_scope_id, contributor_session_id, contributor_ts) "
            "VALUES ('c_1', 'g_web', 'x', 'context', 'g_web', 's', 't');"
            "INSERT INTO judgments (id, contribution_id, decision, judged_by, disposition) "
            "VALUES ('j_1', 'c_1', 'accept_as_context', 'scope-manager', 'approved');"
            "INSERT INTO pending_notices (id, scope_id, contribution_id, judgment_id, "
            "kind, reason) "
            "VALUES ('p_1', 'g_web', 'c_1', 'j_1', 'declined', 'r');"
            "INSERT INTO review_acts (id, item_id, scope_id, action, actor) "
            "VALUES ('ra_2', 'c_1', 'g_web', 'reject', 'op'), "
            "('ra_1', 'c_1', 'g_web', 'approve', 'op');"
        )
        columns = [r[1] for r in conn.execute("PRAGMA table_info(judgments)")]
        read = (
            f"SELECT {', '.join(columns)} FROM judgments",
            "SELECT * FROM pending_notices",
            "SELECT rowid, * FROM review_acts",
        )
        rows = [conn.execute(q).fetchall() for q in read]

    run_migrations(db)

    with sqlite3.connect(db) as conn:
        assert [conn.execute(q).fetchall() for q in read] == rows
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []


def _allowed_by_the_store(tmp_path: Path) -> set[str]:
    db = str(tmp_path / "schema.db")
    run_migrations(db)
    with sqlite3.connect(db) as conn:
        (sql,) = conn.execute("SELECT sql FROM sqlite_master WHERE name = 'review_acts'").fetchone()
    found = re.search(r"action\s+IN\s*\(([^)]*)\)", sql)
    assert found is not None
    return set(re.findall(r"'([^']+)'", found.group(1)))


def test_the_act_kinds_agree(tmp_path: Path) -> None:
    allowed = _allowed_by_the_store(tmp_path)
    typed = set(typing.get_args(typing.get_type_hints(ReviewAct)["action"]))
    assert allowed == set(REVIEW_ACTIONS) == typed


@pytest.mark.parametrize("action", sorted(REVIEW_ACTIONS))
def test_every_reader_and_writer_handles_the_act(tmp_path: Path, action: str) -> None:
    assert action in _allowed_by_the_store(tmp_path)
    spec = REVIEW_ACTIONS[action]
    (tmp_path / "w").mkdir()
    world, item = _held(tmp_path / "w")

    act = world.records.append_review_act(
        item_id=item, scope_id=SCOPE, action=action, actor="op", reason="because"
    )
    if spec.disposition is not None:
        world.records.set_judgment_disposition(item, spec.disposition)

    assert act in world.records.list_review_acts()
    (note,) = [n for n in review.perspective_notes(SCOPE, record_store=world.records)
               if n["status"] != "held"]  # fmt: skip
    assert note["status"] == action and note["text"].startswith(spec.note_label)
    context = [c.id for c in world.records.list_accepted_context_contributions(scope_id=SCOPE)]
    assert (item in context) == (spec.stands_as == "context")
    state = _state(world, item)
    assert state.disposition == (spec.disposition or "held")
    assert state.accepted == (spec.stands_as is not None)
    # the Console's record page labels the disposition and the act
    page = (CONSOLE / "scope-record.jsx").read_text(encoding="utf-8")
    assert spec.disposition is None or re.search(rf"\b{spec.disposition}\b\s*:", page)


def test_the_cli_keeps_a_note_as_context(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    world, item = _held(tmp_path)

    class Stores:
        fleet_config, record_store, summary_store = world.fleet, world.records, world.summaries

        def __enter__(self):  # noqa: ANN204
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

    monkeypatch.setattr("strata.stores.open_embedded_stores", lambda *a, **k: Stores())

    assert main(["operator", "review", "keep-context", item]) == 0

    assert REVIEW_ACTIONS["keep_context"].cli_label in capsys.readouterr().out
    assert _state(world, item).disposition == "kept_context"
