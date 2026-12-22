"""1.25 B1 (ADR 0021 D2): context lines have ids. ``context_lines`` mirrors the summary file's
context, line by line, with each line's sources (``rests_on``, ``["unknown"]`` where none are
known) and the version the line first appeared (``since_version``). Ids are stable for the life of
a line. A note's ``in_summary`` is decided from these rows."""

from __future__ import annotations

from pathlib import Path

import pytest

from strata.lineage import context_hash
from strata.migrator import run_migrations
from strata.note_status import summary_membership
from strata.record_store import ContributorRef, RecordStore
from strata.summary_store import ScopeSummary, SummaryStore

SCOPE = "g_a"
UNKNOWN = ["unknown"]


class Env:
    def __init__(self, tmp_path: Path, *, sink: bool = True) -> None:
        self.db = str(tmp_path / "r.db")
        run_migrations(self.db)
        self.store = RecordStore(self.db)
        self.summaries = SummaryStore(str(tmp_path / "summaries"))
        if sink:
            self.summaries.attach_snapshots(self.store.snapshot_sink(None))

    def write(self, context: str) -> int:
        return self.summaries.write(
            SCOPE,
            ScopeSummary(
                scope_id=SCOPE, directives=[], context=context, updated_at="2026-12-22T00:00:00Z"
            ),
        ).version

    def note(self, content: str, version: int | None) -> str:
        c = self.store.append_contribution(
            scope_id=SCOPE, content=content, proposed_classification="context", subject=None,
            supersedes=None,
            contributor=ContributorRef(scope_id=SCOPE, skill=None, session_id="s", ts="t"),
        )  # fmt: skip
        self.store.record_judgment(
            contribution_id=c.id, decision="accept_as_context", judged_by="m", notes=""
        )
        with self.store._conn:  # noqa: SLF001 — the version the verdict produced (0013)
            self.store._conn.execute(  # noqa: SLF001
                "UPDATE judgments SET summary_version = ? WHERE contribution_id = ?",
                (version, c.id),
            )
        return c.id

    def rows(self) -> list[tuple[str, str, list[str], int]]:
        return [
            (r.line_id, r.text, r.rests_on, r.since_version)
            for r in self.store.current_context_lines(SCOPE)
        ]

    def in_summary(self, note_id: str) -> bool | None:
        member = summary_membership(SCOPE, record_store=self.store, summary_store=self.summaries)
        return member.in_summary(note_id, "accept_as_context")


@pytest.fixture
def env(tmp_path: Path):  # noqa: ANN201
    e = Env(tmp_path)
    yield e
    e.store.close()


@pytest.mark.parametrize(
    "context", ["one", "one\ntwo", "one\n\n- two\n  three", "same\nsame", "trailing \n\tindented"]
)
def test_the_rows_join_to_the_context_byte_for_byte(env: Env, context: str) -> None:
    env.write(context)
    assert "\n".join(text for _, text, _, _ in env.rows()) == env.summaries.read(SCOPE).context


def test_a_new_line_rests_on_unknown_and_ids_are_stable_across_an_unrelated_write(
    env: Env,
) -> None:
    v1 = env.write("alpha\nbeta")
    first = env.rows()
    assert [r[2] for r in first] == [UNKNOWN, UNKNOWN] and {r[3] for r in first} == {v1}
    assert all(r[0].startswith("l_") for r in first) and first[0][0] != first[1][0]
    v2 = env.write("alpha\ngamma\nbeta")
    second = {r[1]: r for r in env.rows()}
    assert (second["alpha"][0], second["beta"][0]) == (first[0][0], first[1][0])
    assert second["alpha"][3] == v1 and second["gamma"][3] == v2


def test_stored_lineage_replaces_unknown_on_the_current_version(env: Env) -> None:
    v = env.write("alpha\n\nbeta")
    env.store.store_context_lineage(
        SCOPE, context_hash("alpha\n\nbeta"), [(1, ["c_1"]), (2, ["c_2"])], v
    )
    # lineage numbers the NON-BLANK lines; the blank line rests on nothing
    assert [(r[1], r[2]) for r in env.rows()] == [("alpha", ["c_1"]), ("", []), ("beta", ["c_2"])]


def test_an_old_store_is_seeded_lazily_from_the_lineage_of_the_exact_text(tmp_path: Path) -> None:
    e = Env(tmp_path, sink=False)  # a pre-upgrade write: no rows
    v = e.write("alpha\nbeta")
    e.store.store_context_lineage(SCOPE, context_hash("alpha\nbeta"), [(1, ["c_1"])], v)
    assert e.rows() == []
    e.store.sync_context_lines(SCOPE, v, "alpha\nbeta")
    assert [(r[1], r[2]) for r in e.rows()] == [("alpha", ["c_1"]), ("beta", UNKNOWN)]
    e.store.close()


def test_two_seeds_of_one_scope_give_one_row_set(tmp_path: Path) -> None:
    e = Env(tmp_path, sink=False)
    v = e.write("alpha\nbeta")
    other = RecordStore(e.db)
    e.store.sync_context_lines(SCOPE, v, "alpha\nbeta")
    other.sync_context_lines(SCOPE, v, "alpha\nbeta")
    (count,) = e.store._conn.execute("SELECT COUNT(*) FROM context_lines").fetchone()  # noqa: SLF001
    assert count == 2
    other.close()
    e.store.close()


def test_the_first_write_after_upgrade_keeps_the_previous_lines_sources(tmp_path: Path) -> None:
    e = Env(tmp_path, sink=False)
    v1 = e.write("alpha")
    e.store.store_context_lineage(SCOPE, context_hash("alpha"), [(1, ["c_1"])], v1)
    e.summaries.attach_snapshots(e.store.snapshot_sink(None))  # the upgrade
    e.write("alpha\nbeta")
    assert [(r[1], r[2], r[3]) for r in e.rows()] == [
        ("alpha", ["c_1"], v1),
        ("beta", UNKNOWN, v1 + 1),
    ]
    e.store.close()


def test_a_legacy_note_on_a_legacy_line_is_unknown(tmp_path: Path) -> None:
    e = Env(tmp_path, sink=False)
    v = e.write("alpha")
    old = e.note("old", v)
    assert e.in_summary(old) is None
    e.store.close()


def test_a_note_after_the_seed_that_is_condensed_out_is_false(env: Env) -> None:
    env.write("legacy")  # its line stays unknown, since v1
    v2 = env.write("legacy\nnew line")
    note = env.note("new", v2)
    env.store.store_context_lineage(SCOPE, context_hash("legacy\nnew line"), [(2, [note])], v2)
    assert env.in_summary(note) is True
    env.write("legacy")  # condensed out
    assert env.in_summary(note) is False


def test_an_unknown_line_that_could_postdate_the_note_keeps_it_unknown(env: Env) -> None:
    v1 = env.write("alpha")
    note = env.note("n", v1)
    env.write("alpha, reworded")  # a new unknown line, later than the note
    assert env.in_summary(note) is None


def test_only_the_newest_versions_rows_are_kept_and_never_the_current_one_pruned(
    tmp_path: Path,
) -> None:
    cfg = tmp_path / "c.toml"
    cfg.write_text("[memory]\ndelta_history_versions = 1\n", encoding="utf-8")
    e = Env(tmp_path, sink=False)
    e.summaries.attach_snapshots(e.store.snapshot_sink(cfg))
    e.write("a")
    v2 = e.write("a\nb")
    versions = {
        r[0]
        for r in e.store._conn.execute("SELECT version FROM context_lines")  # noqa: SLF001
    }
    assert versions == {v2} and len(e.rows()) == 2
    e.store.close()


def test_every_engine_and_operator_write_path_goes_through_a_sink() -> None:
    """Every place in src that builds a SummaryStore and writes attaches the sink (restore, judge,
    condense, refresh, operator and Console writes all use one of these)."""
    import re  # noqa: PLC0415

    src = Path(__file__).resolve().parents[1] / "src" / "strata"
    for name, builders in (
        ("stores.py", 1), ("mcp/server.py", 1), ("app.py", 1), ("__main__.py", 1),
        ("freshness.py", 1),
    ):  # fmt: skip
        assert len(re.findall(r"attach_snapshots\(", (src / name).read_text())) >= builders, name


def test_sync_inside_an_open_transaction_writes_and_leaves_it_usable(tmp_path: Path) -> None:
    e = Env(tmp_path, sink=False)
    conn = e.store._conn  # noqa: SLF001
    conn.execute(
        "INSERT INTO summary_snapshots (scope_id, version, rendered) VALUES ('g_x', 1, 'r')"
    )
    assert conn.in_transaction
    e.store.sync_context_lines(SCOPE, 2, "a\nc", keep=3)
    assert conn.in_transaction  # the caller's transaction is still its own to commit
    conn.commit()
    other = RecordStore(e.db)
    assert [r.text for r in other.context_lines_at(SCOPE, 2)] == ["a", "c"]
    assert other.get_summary_snapshot("g_x", 1) == "r"
    other.close()
    e.store.close()


def test_a_failing_mirror_never_fails_the_read(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    v = env.write("alpha")
    note = env.note("n", v)
    env.store.store_context_lineage(SCOPE, context_hash("alpha"), [(1, [note])], v)

    def boom(*_a: object, **_k: object) -> None:
        raise RuntimeError("no mirror")

    monkeypatch.setattr(env.store, "sync_context_lines", boom)
    assert env.in_summary(note) is True  # answered from the rows already there
    env.write("something else")  # the rows now describe an older version
    assert env.in_summary(note) is None  # unsure: never a guess
