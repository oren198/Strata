"""Every file path that contains an id is built by one helper that keeps it inside the intended
directory (subfolders allowed: a scope called ``a/b`` works today), and nothing is created when the
path would leave it. A scope called ``operator`` or ``operator-tools`` is named as a scope.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from strata import locks
from strata.fleet_changes import Actor
from strata.operator import _operator_layer_path, _write_operator_layer
from strata.publication import _publication_path, _write_publication
from strata.scope_manager import _inherited_hold_note
from strata.session_state import SessionStateStore
from strata.summary_store import ScopeSummary, SummaryStore

ESCAPES = ["../x", "a/../../x", "/abs/x", "../../etc/passwd", "a/../..", "x\x00y"]
FINE = ["a/b", "team a", "team.a", "équipe", "operator", "operator-tools", "x.pub"]


def _tree(root: Path) -> set[str]:
    return {str(p.relative_to(root)) for p in root.rglob("*")}


def _summary(scope_id: str) -> ScopeSummary:
    return ScopeSummary(
        scope_id=scope_id, directives=[], context="c", updated_at="2026-12-12T00:00:00+00:00"
    )


@pytest.mark.parametrize("bad", ESCAPES)
def test_the_summary_path_refuses_what_leaves_the_directory_and_creates_nothing(
    tmp_path: Path, bad: str
) -> None:
    root = tmp_path / "summaries"
    store = SummaryStore(str(root))
    before = _tree(tmp_path)
    with pytest.raises(ValueError):  # noqa: PT011
        store.path_for(bad)
    with pytest.raises(ValueError):  # noqa: PT011
        store.write(bad, _summary(bad))
    assert _tree(tmp_path) == before


@pytest.mark.parametrize("bad", ESCAPES)
def test_the_publication_path_refuses_what_leaves_the_directory(tmp_path: Path, bad: str) -> None:
    root = tmp_path / "summaries"
    root.mkdir()
    before = _tree(tmp_path)
    with pytest.raises(ValueError):  # noqa: PT011
        _publication_path(str(root), bad)
    with pytest.raises(ValueError):  # noqa: PT011
        _write_publication(bad, [], summaries_dir=str(root))
    assert _tree(tmp_path) == before


@pytest.mark.parametrize("bad", ESCAPES)
def test_the_operator_layer_path_refuses_what_leaves_its_directory(
    tmp_path: Path, bad: str
) -> None:
    root = tmp_path / "summaries"
    root.mkdir()
    before = _tree(tmp_path)
    with pytest.raises(ValueError):  # noqa: PT011
        _operator_layer_path(str(root), bad)
    with pytest.raises(ValueError):  # noqa: PT011
        _write_operator_layer(bad, [], summaries_dir=str(root))
    assert _tree(tmp_path) == before


@pytest.mark.parametrize("bad", ESCAPES)
def test_the_session_paths_refuse_what_leaves_the_directory(tmp_path: Path, bad: str) -> None:
    store = SessionStateStore(str(tmp_path / "sessions"))
    before = _tree(tmp_path)
    for build in (store.path_for, store.lock_path_for, store._next_archive_path):  # noqa: SLF001
        with pytest.raises(ValueError):  # noqa: PT011
            build(bad)
    assert _tree(tmp_path) == before


@pytest.mark.parametrize("bad", ESCAPES)
def test_the_lock_file_path_stays_inside_the_lock_directory(
    tmp_path: Path, bad: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(locks, "_lock_dir", tmp_path / ".locks")
    path = locks._lock_file_path(bad, "summary")  # noqa: SLF001
    assert path.parent == tmp_path / ".locks"


def test_a_summary_may_not_land_in_the_operators_folder(tmp_path: Path) -> None:
    store = SummaryStore(str(tmp_path / "summaries"))
    with pytest.raises(ValueError, match="operator"):
        store.path_for("operator/g_root")


@pytest.mark.parametrize("fine", FINE)
def test_ids_that_work_today_keep_working_in_every_builder(tmp_path: Path, fine: str) -> None:
    root = tmp_path / "summaries"
    store = SummaryStore(str(root))
    store.write(fine, _summary(fine))
    assert store.read(fine) is not None
    assert store.path_for(fine) == root / f"{fine}.md"
    assert _publication_path(str(root), fine) == root / f"{fine}.pub.md"
    assert _operator_layer_path(str(root), fine) == root / "operator" / f"{fine}.md"
    sessions = SessionStateStore(str(tmp_path / "sessions"))
    assert sessions.path_for(fine) == tmp_path / "sessions" / f"{fine}.json"


# -- who "operator" names ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("origin", "owner"),
    [
        ("operator, g_root", "the operator"),
        ("operator", "operator"),
        ("operator-tools", "operator-tools"),
        ("operators", "operators"),
        ("g_arch", "g_arch"),
    ],
)
def test_only_the_operators_own_origin_form_is_named_the_operator(origin: str, owner: str) -> None:
    assert f"is {owner}'s to make" in _inherited_hold_note("c_1", origin)


def test_the_position_of_a_scope_called_operator_is_never_the_operators() -> None:
    assert Actor(None).position == "operator"
    assert Actor("operator").position == "scope:operator"
    assert Actor("g_root").position == "g_root"
    assert Actor("scope:x").position == "scope:scope:x"
